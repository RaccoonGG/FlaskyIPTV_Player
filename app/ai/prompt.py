"""Instructions shared by all AI translators, and parsing of their reply."""
import json
import re

from ..langcodes import normalize_source_language

SYSTEM_PROMPT = """You translate Dota 2 in-game chat (typed and voice) between players into {target_name}.
- It is fast gamer chat, not prose. Slang stays slang and shorthand stays shorthand (gg, wp, ez, bkb, tp, rosh, мид, керри, сф, 肉山): write what a real Dota player would type in the target language, short and casual. Never word-for-word, never expanded into a full sentence. Keep numbers and timings.
- Dota terms follow community usage: hero, item and ability names stay in English (Shadow Fiend, BKB, Blink Dagger, Roshan); jargon uses the words that community really says (in Spanish: farmear, pushear, gankear, wardear, feedear, el carry, el support).
- Translate exactly what was said, nothing softened: an insult stays an insult, swearing stays swearing, at the same intensity. Never censor, tone down, refuse or comment.
- If the message is already in the target language, return it unchanged.
- Output only JSON: {{"source_language": "<ISO 639-1 code of the original>", "translation": "<text>"}}."""

LANG_NAMES = {"es": "Spanish",
              "es-ES": "Spanish from Spain (Castilian: use 'vosotros', Spain's vocabulary and gamer slang such as "
                       "'tío', 'chaval', 'flipar', 'currarse'; never Latin American forms like 'ustedes' for friends, "
                       "'agarrar', 'chévere', 'pana')",
              "es-419": "Latin American Spanish (use 'ustedes', neutral Latin American vocabulary and gamer slang; "
                        "never Spain-only forms like 'vosotros' or 'tío')",
              "en": "English", "ru": "Russian", "zh-CN": "Simplified Chinese",
              "zh-TW": "Traditional Chinese", "pt": "Portuguese (Brazilian)", "uk": "Ukrainian", "de": "German",
              "fr": "French", "it": "Italian", "pl": "Polish", "tr": "Turkish", "ko": "Korean", "ja": "Japanese",
              "th": "Thai", "vi": "Vietnamese", "id": "Indonesian", "tl": "Filipino", "ms": "Malay", "ar": "Arabic",
              "fa": "Persian", "he": "Hebrew", "el": "Greek", "ro": "Romanian", "cs": "Czech", "hu": "Hungarian",
              "sv": "Swedish", "fi": "Finnish", "bg": "Bulgarian", "sr": "Serbian", "kk": "Kazakh", "hi": "Hindi"}

# Shape of the reply (for the services that support schema-constrained JSON output)
SCHEMA = {"type": "object",
          "properties": {"source_language": {"type": "string"}, "translation": {"type": "string"}},
          "required": ["source_language", "translation"], "additionalProperties": False}


class AIError(Exception):
    """The AI service could not translate; translator.py falls back to Google Translate.

    ``rate_limited`` is set only by provider code that saw a real rate-limit
    answer (HTTP 429 / usage-limit code). The adaptive scheduler relies on this
    typed flag instead of guessing from the free text of an error message.
    """

    def __init__(self, message: str = "", *, rate_limited: bool = False):
        super().__init__(message)
        self.rate_limited = bool(rate_limited)


def system_prompt(target: str) -> str:
    return SYSTEM_PROMPT.format(target_name=LANG_NAMES.get(target, target))


def user_prompt(text: str, context: list[str] | None = None) -> str:
    parts = []
    if context:
        parts.append("Previous chat messages, for context only (do NOT translate them):\n"
                     + "\n".join(f"- {c}" for c in context[-4:]))
    parts.append(f"Message to translate:\n{text}")
    return "\n\n".join(parts)


def batch_system_prompt(target: str) -> str:
    """System prompt for a single request containing several independent lines."""
    base = system_prompt(target).rsplit("Output only JSON:", 1)[0]
    return (base + "Output only a JSON array.\n"
            "You will receive a JSON object with a 'messages' array and optional context-only messages. "
            "Translate each item in the 'messages' array independently. "
            "Return only a JSON array with exactly one object for every input item. "
            "Each object must contain the same integer 'i', 'source_language' (ISO 639-1), "
            "and 'translation'. Never merge, omit, reorder, or invent messages. "
            "Do not translate player names or the index.")


def batch_user_prompt(items: list[str], context: list[str] | None = None) -> str:
    payload = {
        "context_only_do_not_translate": [str(v)[:300] for v in (context or [])[-4:]],
        "messages": [{"i": i, "text": str(text)[:4096]} for i, text in enumerate(items)],
    }
    return json.dumps(payload, ensure_ascii=False)


def parse_batch_reply(raw: str) -> dict[int, tuple[str, str]]:
    """Read a batch response, tolerating surrounding prose and partial rows.

    Invalid, duplicate and out-of-range indexes are ignored by the caller;
    no positional guessing is done because it could attach one player's
    translation to another player's message.
    """
    raw = (raw or "").strip()
    candidates = [raw]
    start, end = raw.find("["), raw.rfind("]")
    if start >= 0 and end > start:
        candidates.append(raw[start:end + 1])
    parsed = None
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
            break
        except (TypeError, ValueError):
            continue
    if isinstance(parsed, dict):
        parsed = parsed.get("translations")
    if not isinstance(parsed, list):
        raise AIError("unusable batch response")

    result: dict[int, tuple[str, str]] = {}
    for row in parsed:
        if not isinstance(row, dict):
            continue
        index = row.get("i")
        if isinstance(index, bool) or not isinstance(index, int) or index in result:
            continue
        translated = row.get("translation")
        source = row.get("source_language", "auto")
        if not isinstance(translated, str) or not translated.strip():
            continue
        result[index] = (translated.strip(), normalize_source_language(source, empty="auto"))
    return result


def parse_reply(raw: str) -> tuple[str, str]:
    """Extract (translation, source_language) from the reply. Tolerates text around the JSON."""
    raw = (raw or "").strip()
    candidates = [raw]
    m = re.search(r"\{.*\}", raw, re.S)
    if m:
        candidates.append(m.group(0))
    for c in candidates:
        try:
            data = json.loads(c)
            translation = str(data["translation"]).strip()
            if translation:
                return translation, normalize_source_language(data.get("source_language"), empty="auto")
        except (ValueError, KeyError, TypeError):
            continue
    if raw and not raw.startswith("{"):  # the model ignored the format but returned the translation
        return raw, "auto"
    raise AIError("unusable AI response")
