"""Free translation using Google Translate's public endpoint (no API key),
with language correction by script and a Dota slang glossary."""
import collections
import json
import logging
import re
import threading
import time

from .lazyreq import LazyRequests, LazySession

from .config import USER_GLOSSARY_PATH, resource_path
from .ai.rate import AdaptiveRequestGovernor
from .langcodes import normalize_source_language

log = logging.getLogger(__name__)

requests = LazyRequests()
_session = LazySession({"User-Agent": "Mozilla/5.0"})  # the real Session is made on first use
_cache: dict[tuple[str, str, str], tuple[str, str]] = {}
_lock = threading.Lock()
_parallel = threading.Semaphore(3)  # large bursts cause "429 Too Many Requests"
_cooldown: dict[str, float] = {}  # provider → time until which it is not used
COOLDOWN_S = 120
_PROVIDER_GOVERNORS: dict[str, AdaptiveRequestGovernor] = {}
_PROVIDER_GOVERNORS_LOCK = threading.Lock()
_PROVIDER_CONFIG_FINGERPRINT: tuple[str, str, str, str] | None = None
_PROVIDER_RATE_WAIT_SECONDS = 1.5


_PROVIDER_CEILING = 0  # optional user-configured translation operations per minute (0 = none)
_PROVIDER_MAX_CONCURRENT = 3


def _provider_governor(engine: str) -> AdaptiveRequestGovernor:
    """One governor per provider.

    Concurrency is bounded at three for every provider (the worker pools are the real limit: three
    single-line workers, up to three Gemini batch workers). It used to be 1 for Gemini/Claude/OpenAI,
    which made simultaneous chat lines wait 1.5 s and then silently fall back to Google whenever a
    request took longer than that. Provider quota hints are merged conservatively (see rate.py), so
    parallel requests no longer need to be serialised to apply them.
    """
    with _PROVIDER_GOVERNORS_LOCK:
        governor = _PROVIDER_GOVERNORS.get(engine)
        if governor is None:
            governor = AdaptiveRequestGovernor(max_concurrent=_PROVIDER_MAX_CONCURRENT)
            governor.set_ceiling(_PROVIDER_CEILING)
            _PROVIDER_GOVERNORS[engine] = governor
        return governor


def provider_ready(engine: str) -> bool:
    """True when the provider is configured and not in a cooldown pause."""
    from .ai import PROVIDERS
    provider = PROVIDERS.get(engine)
    return provider is not None and bool(provider.available)


def provider_learned_operation_budget(engine: str) -> int | None:
    """Return the learned translation-operation ceiling, or None before a 429."""
    with _PROVIDER_GOVERNORS_LOCK:
        governor = _PROVIDER_GOVERNORS.get(engine)
    return governor.learned_budget if governor is not None else None


def _is_rate_limit_error(error: BaseException) -> bool:
    """True only for a real rate-limit answer, never from message wording."""
    if getattr(error, "rate_limited", False) is True:
        return True
    for holder in (error, getattr(error, "response", None)):
        if getattr(holder, "status_code", None) == 429:
            return True
    return False


def _call_provider(engine: str, provider, operation):
    """Run one provider call through its adaptive, bounded request budget."""
    from .ai.prompt import AIError

    governor = _provider_governor(engine)
    if not governor.acquire(timeout=_PROVIDER_RATE_WAIT_SECONDS):
        raise AIError(f"{provider.label}: request budget busy; using Google fallback")
    try:
        result = operation()
    except Exception as error:
        if _is_rate_limit_error(error):
            learned = governor.note_rate_limited()
            log.warning("%s rate limit observed; adaptive budget reduced to %d translation operation(s)/minute",
                        provider.label, learned)
        raise
    else:
        governor.note_success()
        return result
    finally:
        take_observation = getattr(provider, "take_quota_observation", None)
        if callable(take_observation):
            try:
                observation = take_observation()
                if observation is not None:
                    governor.observe_provider_quota(*observation)
                    log.debug("%s supplied a request-quota hint: %d remaining, reset in %.2fs",
                              provider.label, observation[0], observation[1])
            except Exception:
                log.exception("could not apply %s quota response headers", provider.label)
        governor.release()


# ---- Free providers (no API key). Each returns (translation, detected_language) or raises an exception.
def _google_gtx(text, target, source):
    r = _session.get("https://translate.googleapis.com/translate_a/single", timeout=6,
                     params={"client": "gtx", "sl": source, "tl": target, "dt": "t", "q": text})
    r.raise_for_status()
    data = r.json()
    out = "".join(seg[0] for seg in (data[0] or []) if seg and seg[0])
    detected = data[2] if len(data) > 2 and isinstance(data[2], str) else source
    return out, detected


def _google_dict(text, target, source):
    r = _session.get("https://clients5.google.com/translate_a/t", timeout=6,
                     params={"client": "dict-chrome-ex", "sl": source, "tl": target, "q": text})
    r.raise_for_status()
    data = r.json()
    first = data[0] if isinstance(data, list) and data else data
    if isinstance(first, list):  # [["translation", "ru"]]
        return first[0], (first[1] if len(first) > 1 and isinstance(first[1], str) else source)
    if isinstance(first, str):  # ["translation"] when the source language is given
        return first, source
    raise ValueError(f"unexpected response: {str(data)[:100]}")


def _mymemory(text, target, source):
    src = source if source != "auto" else "Autodetect"
    r = _session.get("https://api.mymemory.translated.net/get", timeout=8,
                     params={"q": text, "langpair": f"{src}|{target}"})
    r.raise_for_status()
    data = r.json()
    if data.get("responseStatus") not in (200, "200") or data.get("quotaFinished"):
        raise ValueError(data.get("responseDetails") or "MyMemory error")
    detected = source
    if source == "auto":
        detected = str((data.get("responseData") or {}).get("detectedLanguage") or "auto").split("-")[0]
    return data["responseData"]["translatedText"], detected


PROVIDERS = [("google", _google_gtx), ("google-dict", _google_dict), ("mymemory", _mymemory)]


def _service_code(lang: str) -> str:
    """Google and MyMemory have only one Spanish: the variants (es-ES, es-419) are only distinguished by Gemini."""
    return "es" if lang.startswith("es-") else lang


def translate(text: str, target: str, source: str = "auto") -> tuple[str, str]:
    target, source = _service_code(target), _service_code(source)
    """Returns (translated_text, detected_language). Tries the providers in order;
    if one fails (e.g. 429), it sets it aside for a few minutes and uses the next."""
    key = (text, target, source)
    with _lock:
        if key in _cache:
            return _cache[key]
    last_err: Exception | None = None
    now = time.time()
    candidates = [p for p in PROVIDERS if _cooldown.get(p[0], 0) < now] or PROVIDERS
    with _parallel:
        for name, fn in candidates:
            try:
                out, detected = fn(text, target, source)
                if not out:
                    raise ValueError("empty translation")
                break
            except Exception as e:
                last_err = e
                _cooldown[name] = time.time() + COOLDOWN_S
                log.warning("provider %s failed (%s); trying the next one", name, e)
        else:
            raise RuntimeError(f"no translator available: {last_err}")
    # "?" is the app's own "translation failed" marker: a provider that cannot name the source language must not use it
    result = (out, normalize_source_language(detected, empty=source or "auto"))
    with _lock:
        if len(_cache) > 5000:
            _cache.clear()
        _cache[key] = result
    return result


_SCRIPT_HINTS = [  # (unicode range, language to force)
    ((0x0400, 0x04FF), "ru"),
    ((0x4E00, 0x9FFF), "zh-CN"),
    ((0xAC00, 0xD7AF), "ko"),
    ((0x0E00, 0x0E7F), "th"),
    ((0x0600, 0x06FF), "ar"),
    ((0x0370, 0x03FF), "el"),
]


_NO_SPACES = {"zh", "ja", "th"}  # languages without spaces between words: no word boundaries


def _compile(key: str, lang: str) -> re.Pattern:
    """'вард*' = any word that starts with 'вард'; otherwise a whole word/phrase."""
    stem = key.endswith("*")
    body = re.escape(key[:-1] if stem else key) + (r"\w*" if stem else "")
    if lang in _NO_SPACES:
        return re.compile(body, re.I)
    return re.compile(rf"(?<!\w){body}(?!\w)", re.I)


def _load_glossary() -> tuple[dict, dict]:
    """Glossary tables:
      "<lang>"         terms that are PROTECTED (not translated, kept as the Dota term)
      "<lang>_expand"  abbreviations that are EXPANDED before translating (xq → porque, щас → сейчас)
    <lang> is "ru", "zh", "latin" (any language with a Latin alphabet)…"""
    tables: dict[str, dict] = {}
    for path in (resource_path("app/glossary.json"), USER_GLOSSARY_PATH):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        for name, table in data.items():
            if not name.startswith("_") and isinstance(table, dict):
                # a hand-edited file must not break translating: text only, and no empty term (it matches everywhere)
                tables.setdefault(name, {}).update(
                    (term, to) for term, to in table.items() if term.rstrip("*") and isinstance(to, str))
    # The full English name is also an entry ('blink dagger' → 'Blink Dagger'), so that it is
    # recognised whole before its parts ('blink', 'dagger') and does not come out duplicated.
    latin = tables.setdefault("latin", {})
    for table_name, table in list(tables.items()):
        if table_name.endswith("_expand"):
            continue
        for value in list(table.values()):  # only proper names ('Blink Dagger'), not phrases ('are feeding')
            if " " in value and value[0].isupper() and value.lower() not in latin:
                latin[value.lower()] = value
    protect, expand = {}, {}
    for name, table in tables.items():
        lang = name.removesuffix("_expand")
        # longest first (and at equal length, exact before stem) so that "мидас" wins over "мид*"
        items = sorted(table.items(), key=lambda kv: (-len(kv[0].rstrip("*")), kv[0].endswith("*")))
        compiled = [(_compile(k, lang), v) for k, v in items]
        (expand if name.endswith("_expand") else protect)[lang] = compiled
    return protect, expand


_TABLES: tuple[dict, dict] | None = None
_tables_lock = threading.Lock()


def _glossary() -> tuple[dict, dict]:
    """(protected terms, expansions). Compiled when the first line needs them, not at every start of the program."""
    global _TABLES
    if _TABLES is None:
        with _tables_lock:
            if _TABLES is None:
                _TABLES = _load_glossary()
    return _TABLES


def _inline_ok(term: str) -> bool:
    """Acronyms ('BKB', 'TP', 'HP'): Google keeps them inside the sentence, so they go in as they are (no opaque
    marker) and Google can build the sentence naturally. Multi-word names are NOT reliable
    ('Void Spirit' ended up as 'Espíritu del Vacío'), so those stay protected with a marker."""
    return term.isupper() and len(term) <= 5


def _apply_glossary(text: str, lang: str) -> tuple[str, list[str]]:
    """Expands abbreviations; names and acronyms go into the sentence as they are and the rest of the slang
    is replaced by {n} markers that Google does not translate."""
    key = lang.split("-")[0]
    protect, expand = _glossary()
    for rx, repl in expand.get(key, []):
        text = rx.sub(repl, text)
    terms: list[str] = []
    inline: list[str] = []

    def sub(repl):
        def f(_m):
            if _inline_ok(repl):  # internal marker (no other rule touches it); the name is put in at the end
                inline.append(repl)
                return f" {len(inline) - 1} "
            terms.append(repl)
            return f" {{{len(terms) - 1}}} "
        return f

    for rx, repl in protect.get(key, []):
        text = rx.sub(sub(repl), text)
    text = re.sub("(\\d+)", lambda m: inline[int(m.group(1))], text)
    return re.sub(r"\s+", " ", text).strip(), terms


def _restore(text: str, terms: list[str]) -> str:
    for i, t in enumerate(terms):
        text = re.sub(rf"\{{\s*{i}\s*\}}", t, text)
    return re.sub(r"\s+([,.!?])", r"\1", text)


_BROKEN = re.compile(r"\{\s*\d+\s*\}")


_ENGINE = {"name": "google"}
_CONTEXT: collections.deque = collections.deque(maxlen=6)  # latest messages (context for the AI)
_AI_CACHE: dict[tuple[str, str, str], tuple[str, str]] = {}
_context_lock = threading.Lock()


def configure(engine: str = "google", key: str = "", model: str = "", base_url: str = "",
              rate_wait_seconds: float = 1.5, max_ops_per_minute: int = 0, prefetch: bool = False):
    """Configure provider credentials and reset learned limits for changed settings.

    No provider quota is guessed. A rolling budget is learned only after an
    actual rate-limit response; server Retry-After cooldowns remain in force.
    """
    global _PROVIDER_RATE_WAIT_SECONDS, _PROVIDER_CONFIG_FINGERPRINT, _PROVIDER_CEILING
    from .ai import PROVIDERS
    selected_engine = engine if engine in PROVIDERS else "google"
    _ENGINE["name"] = selected_engine
    _PROVIDER_RATE_WAIT_SECONDS = max(0.0, min(10.0, float(rate_wait_seconds)))
    # Settings screens call configure/apply often. Preserve learned budgets
    # unless the provider, credential, model, or endpoint actually changes.
    import hashlib
    fingerprint = (selected_engine, hashlib.sha256(key.encode("utf-8")).hexdigest(),
                   model.strip(), base_url.strip().rstrip("/"))
    try:
        ceiling = max(0, min(100000, int(max_ops_per_minute or 0)))
    except (TypeError, ValueError):
        ceiling = 0
    with _PROVIDER_GOVERNORS_LOCK:
        if fingerprint != _PROVIDER_CONFIG_FINGERPRINT:
            _PROVIDER_GOVERNORS.clear()
            _PROVIDER_CONFIG_FINGERPRINT = fingerprint
        _PROVIDER_CEILING = ceiling
        for governor in _PROVIDER_GOVERNORS.values():
            governor.set_ceiling(ceiling)
    for pid, provider in PROVIDERS.items():
        if pid == _ENGINE["name"]:
            provider.configure(key, model, base_url)
        else:
            provider.configure("", "", "")
    if prefetch:
        active = PROVIDERS.get(_ENGINE["name"])
        if active is not None and active.available:
            # Warm-ups such as Gemini's model discovery must not run inside the first chat translation.
            threading.Thread(target=_prefetch_provider, args=(active,), name="dct-prefetch", daemon=True).start()


def _prefetch_provider(provider) -> None:
    try:
        provider.prefetch()
    except Exception as error:
        log.info("%s warm-up skipped: %s", getattr(provider, "label", "provider"), error)


_INVISIBLE = re.compile("[​‌‍⁠﻿]")


def translate_chat(text: str, target: str) -> tuple[str, str]:
    """Translates a Dota chat message. With an AI provider active, the AI (natural, understands Dota slang
    and the context); if there is none or it fails, Google Translate with the glossary.
    Without invisible characters (Google sometimes inserts them)."""
    out, lang = _translate_chat(text, target)
    return _clean_output(out), lang


def translate_chat_google_only(text: str, target: str) -> tuple[str, str]:
    """Translate with the free Google path only (used when the AI provider is busy or paused)."""
    with _context_lock:
        _CONTEXT.append(text)
    out, lang = _translate_chat_google(text, target)
    return _clean_output(out), lang


def translate_chat_batch(texts: list[str], target: str, deadline: float | None = None) -> list[tuple[str, str]]:
    """Translate a short burst while preserving the one-result-per-line contract.

    Gemini supports a native JSON batch request. Other providers keep using
    the existing single-message path, so batching never changes the behavior
    or output contract of the other configured providers.
    """
    if not texts:
        return []

    from .ai import PROVIDERS
    engine = _ENGINE["name"]
    provider = PROVIDERS.get(engine)
    if engine != "gemini" or provider is None or not provider.available:
        return [translate_chat(text, target) for text in texts]

    keys = [(engine, text, target) for text in texts]
    results: list[tuple[str, str] | None] = [None] * len(texts)
    missing_indices = []
    with _lock:
        for index, key in enumerate(keys):
            cached = _AI_CACHE.get(key)
            if cached is None:
                missing_indices.append(index)
            else:
                results[index] = cached

    if missing_indices:
        batch_texts = [texts[index] for index in missing_indices]
        with _context_lock:
            context = list(_CONTEXT)
        try:
            batch_results = _call_provider(
                engine, provider,
                lambda: provider.translate_batch(batch_texts, target, context, deadline=deadline)
            )
            if len(batch_results) != len(batch_texts):
                raise ValueError("Gemini returned a different number of batch results")
        except Exception:
            log.exception("failed to translate the batch with Gemini; using the single-line translator")
            batch_results = [None] * len(batch_texts)

        for local_index, original_index in enumerate(missing_indices):
            result = batch_results[local_index]
            if not result or not result[0]:
                # A malformed/omitted row falls back independently. Do not
                # guess by array position or shift another line's translation.
                try:
                    result = _translate_chat_google(texts[original_index], target)
                except Exception:
                    log.exception("Google fallback failed for a partial Gemini batch")
                    result = (texts[original_index], "?")
            out, detected = _clean_output(result[0]), result[1] or "auto"
            results[original_index] = (out, detected)

        with _lock:
            for index in missing_indices:
                if results[index] is not None:
                    if len(_AI_CACHE) > 2000:
                        _AI_CACHE.clear()
                    _AI_CACHE[keys[index]] = results[index]

    # Every newly observed chat line enters context once, in GSI arrival order.
    with _context_lock:
        _CONTEXT.extend(texts)

    return [(_clean_output(item[0]), item[1]) if item else (text, "?")
            for item, text in zip(results, texts)]


def _clean_output(out: str) -> str:
    return re.sub(r" {2,}", " ", _INVISIBLE.sub("", str(out))).strip()


def _translate_chat(text: str, target: str) -> tuple[str, str]:
    engine = _ENGINE["name"]
    if engine != "google":
        from .ai import PROVIDERS, AIError
        provider = PROVIDERS[engine]
        key = (engine, text, target)
        with _lock:
            cached = _AI_CACHE.get(key)
        if cached is not None:
            return cached
        if provider.available:
            try:
                # No glossary: the AI already knows Dota slang and the hints can mislead it.
                # The glossary is only for Google (no key, failure or no quota).
                t0 = time.time()
                with _context_lock:
                    context = list(_CONTEXT)
                out = _call_provider(engine, provider, lambda: provider.translate(text, target, context))
                log.info("%s translated in %.2fs", provider.label, time.time() - t0)
                with _context_lock:
                    _CONTEXT.append(text)
                with _lock:
                    if len(_AI_CACHE) > 2000:
                        _AI_CACHE.clear()
                    _AI_CACHE[key] = out
                return out
            except AIError as e:
                log.warning("%s; using Google Translate", e)
            except Exception:
                log.exception("unexpected error with %s; using Google Translate", provider.label)
    with _context_lock:
        _CONTEXT.append(text)
    return _translate_chat_google(text, target)


def _translate_chat_google(text: str, target: str) -> tuple[str, str]:
    """Translation designed for Dota chat: fixes auto-detection on short
    messages (e.g. 'иди мид нуб' → Russian, not Tajik) and protects game terms."""
    lang = next((hint for (lo, hi), hint in _SCRIPT_HINTS if any(lo <= ord(c) <= hi for c in text)), None)
    if lang:
        prepared, terms = _apply_glossary(text, lang)
        out = _restore(translate(prepared, target, source=lang)[0], terms)
        if _BROKEN.search(out):
            out = translate(text, target, source=lang)[0]
        return out, lang
    prepared, terms = _apply_glossary(text, "latin")
    if not terms and prepared != text:  # only expansions happened
        return translate(prepared, target)
    if terms:
        out, detected = translate(prepared, target)
        out = _restore(out, terms)
        if not _BROKEN.search(out):
            return out, detected
    return translate(text, target)
