"""Services with an OpenAI-compatible API (/v1/chat/completions): ChatGPT, Groq, DeepSeek, Mistral,
Grok (xAI), OpenRouter and local servers (Ollama, LM Studio...). A single HTTP client for all of them.

The model is chosen automatically among those the key allows (or typed by hand in Settings).
Low reasoning effort and JSON output are requested; if a service/model does not support one of those
parameters, it is removed and remembered.
"""
import json
import logging
import re
import threading

from ..lazyreq import LazyRequests, LazySession

from .base import Provider
from .prompt import AIError, parse_reply, system_prompt, user_prompt

log = logging.getLogger(__name__)
requests = LazyRequests()  # the real module is imported on first use (app/lazyreq.py)

PRESETS = {
    "openai": dict(label="ChatGPT (OpenAI)", base="https://api.openai.com/v1",
                   key_page="https://platform.openai.com/api-keys", hint="gpt-…-mini",
                   prefer=[r"^gpt-\d+(\.\d+)?-mini$", r"^gpt-\d+(\.\d+)?-nano$", r"^gpt-\d+(\.\d+)?$"],
                   reasoning=r"^(gpt-[5-9]|o\d)"),
    "groq": dict(label="Groq (very fast · free plan)", base="https://api.groq.com/openai/v1",
                 key_page="https://console.groq.com/keys", hint="openai/gpt-oss-120b",
                 prefer=[r"^openai/gpt-oss-120b$", r"^openai/gpt-oss-20b$", r"gpt-oss", r"^llama"],
                 reasoning=r"gpt-oss|qwen3|deepseek-r1"),
    # DeepSeek retired the deepseek-chat / deepseek-reasoner names on 2026-07-24. Current models are
    # deepseek-flash and deepseek-v4-pro, and thinking mode is ON by default (slow for chat), so the
    # request switches it off explicitly. Base URL as in the official quick start (no /v1 needed).
    "deepseek": dict(label="DeepSeek", base="https://api.deepseek.com",
                     key_page="https://platform.deepseek.com/api_keys", hint="deepseek-flash",
                     prefer=[r"^deepseek-flash$", r"^deepseek-v\d+(\.\d+)?-flash$", r"flash"],
                     default="deepseek-flash", reasoning=None,
                     extra={"thinking": {"type": "disabled"}}),
    "mistral": dict(label="Mistral", base="https://api.mistral.ai/v1",
                    key_page="https://console.mistral.ai/api-keys", hint="mistral-small-latest",
                    prefer=[r"^mistral-small-latest$", r"^mistral-medium-latest$", r"small"], reasoning=None),
    "xai": dict(label="Grok (xAI)", base="https://api.x.ai/v1", key_page="https://console.x.ai",
                hint="grok-…-fast", prefer=[r"^grok.*fast", r"^grok.*mini", r"^grok"], reasoning=r"mini"),
    "openrouter": dict(label="OpenRouter (hundreds of models)", base="https://openrouter.ai/api/v1",
                       key_page="https://openrouter.ai/keys", hint="openrouter/auto · openai/gpt-…-mini",
                       prefer=[], default="openrouter/auto", reasoning=None),
    "custom": dict(label="Own / local server (Ollama, LM Studio…)", base="http://127.0.0.1:11434/v1",
                   key_page="", hint="model name (e.g. qwen3:8b)", prefer=[], reasoning=None,
                   needs_key=False, has_base_url=True),
}

_SKIP = re.compile(r"audio|realtime|transcribe|tts|whisper|embed|image|dall-e|moderation|search|guard|vision|codex",
                   re.I)


def _version(model_id: str) -> tuple:
    return tuple(float(n) for n in re.findall(r"\d+(?:\.\d+)?", model_id)[:3]) or (0.0,)


class OpenAICompat(Provider):
    def __init__(self, preset_id: str):
        super().__init__()
        p = PRESETS[preset_id]
        self.id, self.label, self.key_page, self.model_hint = preset_id, p["label"], p["key_page"], p["hint"]
        self.default_base_url = p["base"]
        self.needs_key = p.get("needs_key", True)
        self.has_base_url = p.get("has_base_url", False)
        self._prefer, self._default = p["prefer"], p.get("default", "")
        self._reasoning = re.compile(p["reasoning"]) if p.get("reasoning") else None
        self._extra: dict = dict(p.get("extra") or {})   # provider-specific body fields (droppable on a 400)
        self._session = LazySession()
        self._lock = threading.Lock()
        self._chosen: dict[tuple, str] = {}
        self._unsupported: dict[str, set] = {}  # model → parameters the service does not support

    def _headers(self):
        h = {"Content-Type": "application/json"}
        if self.key:
            h["Authorization"] = f"Bearer {self.key}"
        return h

    def resolved_model(self) -> str:
        if self.model:
            return self.model
        cache_key = (self.key, self.base_url)
        with self._lock:
            if cache_key in self._chosen:
                return self._chosen[cache_key]
        if self._default and not self._prefer:
            return self._default
        try:
            # Model discovery is an additional raw HTTP request outside the
            # translation-operation governor. Do not use its quota headers as
            # if they described the later translation POST.
            r = self._session.get(f"{self.base_url}/models", headers=self._headers(), timeout=(3, 10))
        except requests.RequestException as e:
            self.transport_failed()  # no connection: don't retry every chat line, but tolerate one lost call
            raise AIError(f"no connection to {self.label}") from e
        if r.status_code in (400, 401, 403):  # xAI answers 400 to a bad key
            self.pause(600)
            raise AIError(f"{self.label} API key is invalid")
        if r.status_code >= 400:
            raise AIError(f"{self.label} did not return the model list ({r.status_code}); type one in Settings")
        ids = [m.get("id", "") for m in r.json().get("data", []) if m.get("id")]
        ids = [i for i in ids if not _SKIP.search(i)]
        best = ""
        for pattern in self._prefer:
            matches = [i for i in ids if re.search(pattern, i)]
            if matches:
                best = max(matches, key=_version)
                break
        best = best or self._default or (ids[0] if ids else "")
        if not best:
            raise AIError(f"{self.label}: no models available; type one in Settings")
        log.info("%s: model chosen %s", self.label, best)
        with self._lock:
            self._chosen[cache_key] = best
        return best

    def translate(self, text, target, context=None):
        model = self.resolved_model()
        unsupported = self._unsupported.setdefault(model, set())
        body = {"model": model, "messages": [{"role": "system", "content": system_prompt(target)},
                                             {"role": "user", "content": user_prompt(text, context)}]}
        if "response_format" not in unsupported:
            body["response_format"] = {"type": "json_object"}
        for name, value in self._extra.items():
            if name not in unsupported:
                body[name] = value
        if self._reasoning and self._reasoning.search(model) and "reasoning_effort" not in unsupported:
            body["reasoning_effort"] = "low"
        for _attempt in range(3):  # remove parameters the service does not support
            try:
                # a local server takes a while to load the model the first time
                r = self._session.post(f"{self.base_url}/chat/completions", headers=self._headers(),
                                       data=json.dumps(body), timeout=(3, 60 if self.has_base_url else 10))
                if self.id == "openai":
                    self.capture_rate_limit_headers(r.headers, "openai")
            except requests.RequestException as e:
                self.transport_failed()
                raise AIError(f"no connection to {self.label}") from e
            self.transport_ok()
            if r.status_code == 400:
                msg = r.text.lower()
                droppable = ("reasoning_effort", "response_format", *self._extra)
                dropped = next((p for p in droppable if p in body and p in msg), None)
                if dropped:
                    log.info("%s/%s does not support '%s'; sending without it", self.label, model, dropped)
                    unsupported.add(dropped)
                    body.pop(dropped)
                    continue
            break
        if r.status_code in (401, 403):
            self.pause(600)
            raise AIError(f"{self.label} API key is invalid or lacks permission")
        if r.status_code == 402:  # DeepSeek: insufficient balance
            self.pause(600)
            raise AIError(f"{self.label}: insufficient balance or payment required")
        if r.status_code == 404:
            raise AIError(f"{self.label}: model not found ({model})")
        if r.status_code == 429:
            self.pause_for_response(r, fallback=60)
            raise AIError(f"{self.label}: usage limit reached", rate_limited=True)
        if r.status_code >= 400:
            raise AIError(f"{self.label} rejected the request ({r.status_code}): {r.text[:200]}")
        try:
            raw = r.json()["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise AIError(f"unusable response from {self.label}") from e
        return parse_reply(raw)


def openrouter_login(cancel=None) -> str:
    """'Connect with OpenRouter': browser login (OpenRouter's official OAuth PKCE) that returns a
    key of the user's own, revocable at openrouter.ai/keys."""
    from .oauth import LoopbackLogin, pkce_pair
    verifier, challenge = pkce_pair()
    srv = LoopbackLogin("/callback", ports=(3000, 0), host_name="localhost")
    srv.open("https://openrouter.ai/auth?" + requests.compat.urlencode(
        {"callback_url": srv.redirect_uri, "code_challenge": challenge, "code_challenge_method": "S256"}))
    got = srv.wait(cancel)
    if not got.get("code"):
        raise AIError("the OpenRouter connection was not completed")
    try:
        r = requests.post("https://openrouter.ai/api/v1/auth/keys", timeout=20,
                          json={"code": got["code"], "code_verifier": verifier, "code_challenge_method": "S256"})
    except requests.RequestException as e:
        raise AIError("no connection to OpenRouter") from e
    if r.status_code >= 400 or not r.json().get("key"):
        raise AIError(f"OpenRouter did not return the key ({r.status_code})")
    return r.json()["key"]
