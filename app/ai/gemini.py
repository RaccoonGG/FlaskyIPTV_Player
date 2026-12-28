"""Gemini (Google AI Studio). Free key: https://aistudio.google.com/apikey

The model is not hard-coded: the API is asked which models the key allows and the most recent stable
Flash-Lite is chosen (the fastest, with the most generous free limit).
"""
import json
import logging
import re
import threading
import time

from ..lazyreq import LazyRequests, LazySession

from .base import Provider
from .prompt import (SCHEMA, AIError, batch_system_prompt, batch_user_prompt,
                     parse_batch_reply, parse_reply, system_prompt, user_prompt)

log = logging.getLogger(__name__)
requests = LazyRequests()  # the real module is imported on first use (app/lazyreq.py)
API = "https://generativelanguage.googleapis.com/v1beta"

_SCHEMA = {"type": "OBJECT", "properties": {"source_language": {"type": "STRING"}, "translation": {"type": "STRING"}},
           "required": list(SCHEMA["required"])}
_BATCH_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "i": {"type": "INTEGER"},
            "source_language": {"type": "STRING"},
            "translation": {"type": "STRING"},
        },
        "required": ["i", "source_language", "translation"],
    },
}
_SAFETY = [{"category": c, "threshold": "BLOCK_NONE"} for c in (
    "HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_HATE_SPEECH", "HARM_CATEGORY_SEXUALLY_EXPLICIT",
    "HARM_CATEGORY_DANGEROUS_CONTENT")]
# Network budget. A chat line is useless after the message deadline (10 s by default), so a request must
# fail fast enough to leave room for one retry. The old (3, 15) batch timeout outlived the deadline: a
# single lost call kept a worker busy for 15 s and every later line was shown untranslated.
CONNECT_TIMEOUT = 3.0
BATCH_READ_TIMEOUT = 8.0
SINGLE_READ_TIMEOUT = 12.0
MIN_ATTEMPT_SECONDS = 1.0
_VERSION_RX = re.compile(r"gemini-(\d+(?:\.\d+)?)")
_BAD = ("image", "tts", "audio", "live", "embedding", "vision", "thinking", "native", "computer", "robotics", "learnlm")


def _score(name: str) -> tuple:
    """Prefer the most recent stable Flash-Lite; then stable Flash; 'preview' models last."""
    n = name.lower()
    m = _VERSION_RX.search(n)
    version = float(m.group(1)) if m else 0.0
    kind = 2 if "flash-lite" in n else (1 if "flash" in n else 0)
    stable = 0 if ("preview" in n or "exp" in n) else 1
    return (stable, kind, version)


class Gemini(Provider):
    id = "gemini"
    label = "Gemini (Google)"
    key_page = "https://aistudio.google.com/apikey"
    model_hint = "gemini-…-flash-lite"

    def __init__(self):
        super().__init__()
        self._chosen: dict[str, str] = {}
        self._session = LazySession()
        self._lock = threading.Lock()
        self._no_thinking_config: set[str] = set()  # models that rejected our thinkingConfig

    def _headers(self):
        return {"x-goog-api-key": self.key, "Content-Type": "application/json"}

    def resolved_model(self) -> str:
        if self.model:
            return self.model
        with self._lock:
            if self.key in self._chosen:
                return self._chosen[self.key]
        try:
            r = self._session.get(f"{API}/models", headers=self._headers(), params={"pageSize": 200}, timeout=(3, 10))
        except requests.RequestException as e:
            self.pause(30)
            raise AIError("no connection to Gemini") from e
        if r.status_code in (400, 401, 403):
            self.pause(600)  # do not retry on every message with a bad key
            raise AIError("invalid Gemini API key")
        if r.status_code >= 400:
            raise AIError(f"Gemini did not return the model list ({r.status_code})")
        names = [m["name"].split("/", 1)[-1] for m in r.json().get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", [])]
        names = [n for n in names if n.startswith("gemini") and not any(b in n for b in _BAD)]
        if not names:
            raise AIError("the key has no access to any Gemini text model")
        best = max(names, key=_score)
        log.info("Gemini: model chosen %s (of %d available)", best, len(names))
        with self._lock:
            self._chosen[self.key] = best
        return best

    def prefetch(self) -> None:
        """Discover the model ahead of the first chat line (cached per key)."""
        if self.key:
            self.resolved_model()

    def _post_json(self, url: str, body: dict, *, read_timeout: float, deadline: float | None = None):
        """POST with a deadline-aware timeout and (with a deadline) one retry.

        Only a transport failure - no HTTP answer at all - is retried; any status code is returned to the
        caller untouched, so a 429 or 5xx is never repeated. The provider is paused only after
        ``FAILURES_BEFORE_PAUSE`` consecutive failed calls: one lost call in several is normal and must
        not switch Gemini off for 30 s.
        """
        data = json.dumps(body)
        attempts = 2 if deadline is not None else 1
        last_error = None
        for attempt in range(attempts):
            connect, read = CONNECT_TIMEOUT, read_timeout
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining < MIN_ATTEMPT_SECONDS:
                    break
                connect = min(connect, max(0.5, remaining * 0.25))
                read = min(read, max(MIN_ATTEMPT_SECONDS, remaining * (0.45 if attempt == 0 else 0.75)))
            try:
                response = self._session.post(url, headers=self._headers(), data=data, timeout=(connect, read))
            except requests.RequestException as exc:
                last_error = exc
                continue
            self.transport_ok()
            return response
        if last_error is None:
            raise AIError("Gemini: no time left for the request")
        self.transport_failed()
        raise AIError("no connection to Gemini") from last_error

    @staticmethod
    def _thinking_config(model: str) -> dict | None:
        """Keep reasoning off/minimal for chat lines.

        Gemini 2.5 Flash(-Lite) think dynamically by default and Gemini 3.x Flash defaults to MEDIUM
        thinking; thinking tokens count against ``maxOutputTokens`` and add seconds of latency. 2.5 takes a
        token budget (0 = off), 3.x takes a level. Models that reject the field are remembered.
        """
        name = (model or "").lower()
        if re.search(r"gemini-2\.5-flash", name):
            return {"thinkingBudget": 0}
        if re.search(r"gemini-3(?:\.\d+)?-flash", name):
            return {"thinkingLevel": "MINIMAL"}
        return None

    def _generate(self, model: str, body: dict, *, read_timeout: float, deadline: float | None = None):
        url = f"{API}/models/{model}:generateContent"
        config = None if model in self._no_thinking_config else self._thinking_config(model)
        if config:
            body["generationConfig"]["thinkingConfig"] = config
        response = self._post_json(url, body, read_timeout=read_timeout, deadline=deadline)
        if config and response.status_code == 400 and "thinking" in (response.text or "").lower():
            log.info("Gemini %s does not accept thinkingConfig; sending without it", model)
            self._no_thinking_config.add(model)
            body["generationConfig"].pop("thinkingConfig", None)
            response = self._post_json(url, body, read_timeout=read_timeout, deadline=deadline)
        return response

    def _raise_for_status(self, response) -> None:
        if response.status_code == 429:
            self.pause_for_response(response, fallback=90)
            raise AIError("Gemini: usage limit reached", rate_limited=True)
        text = response.text or ""
        if response.status_code in (401, 403) or (response.status_code == 400 and "API_KEY_INVALID" in text):
            self.pause(600)  # a rejected key will keep being rejected: stop asking for every chat line
            raise AIError(f"Gemini rejected the API key or permission ({response.status_code})")
        if response.status_code == 400:
            if not self.model:  # the chosen model may have disappeared
                with self._lock:
                    self._chosen.pop(self.key, None)
            raise AIError(f"Gemini rejected the request ({response.status_code}): {text[:200]}")
        if response.status_code >= 400:
            raise AIError(f"Gemini error ({response.status_code})")

    def translate(self, text, target, context=None):
        model = self.resolved_model()
        body = {
            "systemInstruction": {"parts": [{"text": system_prompt(target)}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt(text, context)}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 512,
                                 "responseMimeType": "application/json", "responseSchema": _SCHEMA},
            "safetySettings": _SAFETY,
        }
        r = self._generate(model, body, read_timeout=SINGLE_READ_TIMEOUT)
        self._raise_for_status(r)
        data = r.json()
        try:
            raw = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError, TypeError) as e:
            reason = (data.get("promptFeedback") or {}).get("blockReason") or \
                (data.get("candidates") or [{}])[0].get("finishReason")
            raise AIError(f"unusable Gemini response ({reason or e})") from e
        return parse_reply(raw)

    def translate_batch(self, texts: list[str], target: str, context=None,
                        deadline: float | None = None) -> list[tuple[str, str]]:
        """Translate multiple independent chat lines with one Gemini request.

        The returned list always has the same length and order as ``texts``.
        Empty entries represent omitted/invalid model rows so the caller can
        safely fall back for those lines without shifting another player's
        translation onto them.
        """
        if not texts:
            return []
        if len(texts) > 8:
            raise ValueError("Gemini batch is limited to 8 messages")
        if sum(len(str(text)) for text in texts) > 3000:
            raise ValueError("Gemini batch exceeds the safe text budget; use individual requests")
        model = self.resolved_model()
        body = {
            "systemInstruction": {"parts": [{"text": batch_system_prompt(target)}]},
            "contents": [{"role": "user", "parts": [{"text": batch_user_prompt(texts, context)}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": min(4096, 512 * len(texts)),
                                 "responseMimeType": "application/json", "responseSchema": _BATCH_SCHEMA},
            "safetySettings": _SAFETY,
        }
        response = self._generate(model, body, read_timeout=BATCH_READ_TIMEOUT, deadline=deadline)
        self._raise_for_status(response)
        data = None
        try:
            data = response.json()
            raw = "".join(part.get("text", "") for part in data["candidates"][0]["content"]["parts"])
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            reason = (data.get("promptFeedback") or {}).get("blockReason") if isinstance(data, dict) else None
            raise AIError(f"unusable Gemini batch response ({reason or exc})") from exc
        parsed = parse_batch_reply(raw)
        # Never infer by array position. Missing indexes deliberately remain
        # empty and are handled by the translator's per-line fallback.
        return [parsed.get(index, ("", "auto")) for index in range(len(texts))]
