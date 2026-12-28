"""Claude (Anthropic) using the official 'anthropic' SDK. Key: https://console.anthropic.com/settings/keys

- Default model: claude-sonnet-5-5 (speed/quality balance; Anthropic recommends low/medium effort for chat).
  For the lowest cost pick claude-haiku-5-5, or claude-opus-5-5 for the most capability, in Settings.
- Effort 'low' (recommended for chat): Sonnet/Opus 5.5 think adaptively and Opus cannot disable it, so
  effort is what controls depth and latency.
- Guaranteed JSON output with output_config.format (json_schema).
- If a safety filter refuses the message (stop_reason 'refusal'), Opus/Sonnet 5.5 use the server-side
  fallback ('fallbacks': 'default'); if it is still refused, the app goes back to Google.
"""
from __future__ import annotations

import logging
import threading

from .base import Provider
from .prompt import SCHEMA, AIError, parse_reply, system_prompt, user_prompt

log = logging.getLogger(__name__)


class _LazyAnthropic:
    """The SDK takes a while to import (pydantic, httpx, ...): it is loaded the first time Claude is really used, not
    at every start of the app. ``anthropic.X`` below works exactly as before."""

    def __getattr__(self, name):
        import anthropic as sdk
        return getattr(sdk, name)


anthropic = _LazyAnthropic()

MODELS = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]
DEFAULT_MODEL = "claude-sonnet-5-5"
_SERVER_FALLBACK = {"claude-opus-5-5", "claude-sonnet-5-5"}  # Haiku 5.5 has no server-side fallback
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class Claude(Provider):
    id = "claude"
    label = "Claude (Anthropic)"
    key_page = "https://console.anthropic.com/settings/keys"
    model_hint = "claude-sonnet-5-5 · claude-haiku-5-5"

    def __init__(self):
        super().__init__()
        self._client: anthropic.Anthropic | None = None
        self._client_key = ""
        self._lock = threading.Lock()
        self._no_fallback_param = False  # if the account does not support 'fallbacks', do not send it again

    def resolved_model(self) -> str:
        return self.model or DEFAULT_MODEL

    def _get_client(self) -> anthropic.Anthropic:
        with self._lock:
            if self._client is None or self._client_key != self.key:
                # no SDK retries: on failure the app switches to Google at once instead of waiting
                # Fail fast (chat lines are useless after ~10 s). Connect 3 s; read/write/pool 9 s.
                self._client = anthropic.Anthropic(api_key=self.key, max_retries=0,
                                                   timeout=anthropic.Timeout(9.0, connect=3.0))
                self._client_key = self.key
            return self._client

    def _create_with_quota_headers(self, resource, **params):
        """Use the SDK's documented raw-response wrapper to read quota headers."""
        raw_response = resource.with_raw_response.create(**params)
        self.capture_rate_limit_headers(raw_response.headers, "anthropic")
        return raw_response.parse()

    def translate(self, text, target, context=None):
        client = self._get_client()
        model = self.resolved_model()
        output_config = {"format": {"type": "json_schema", "schema": SCHEMA}}
        if model in MODELS:
            output_config["effort"] = "low"
        params = dict(model=model, max_tokens=2048, system=system_prompt(target), output_config=output_config,
                      messages=[{"role": "user", "content": user_prompt(text, context)}])
        try:
            if model in _SERVER_FALLBACK and not self._no_fallback_param:
                try:
                    response = self._create_with_quota_headers(
                        client.beta.messages, betas=[_FALLBACK_BETA], fallbacks="default", **params
                    )
                except anthropic.BadRequestError as e:
                    if "fallback" not in str(e).lower():
                        raise
                    log.info("the account does not support 'fallbacks'; sending without it")
                    self._no_fallback_param = True
                    response = self._create_with_quota_headers(client.messages, **params)
            else:
                response = self._create_with_quota_headers(client.messages, **params)
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
            self.pause(600)
            raise AIError("Claude API key is invalid or lacks permission") from e
        except anthropic.NotFoundError as e:
            raise AIError(f"Claude model not found: {model}") from e
        except anthropic.RateLimitError as e:
            raw_response = getattr(e, "response", None)
            self.capture_rate_limit_headers(getattr(raw_response, "headers", None), "anthropic")
            self.pause_for_response(raw_response, fallback=60)
            raise AIError("Claude: usage limit reached", rate_limited=True) from e
        except anthropic.BadRequestError as e:
            raise AIError(f"Claude rejected the request: {e.message}") from e
        except anthropic.APIStatusError as e:
            raw_response = getattr(e, "response", None)
            self.capture_rate_limit_headers(getattr(raw_response, "headers", None), "anthropic")
            raise AIError(f"Claude error ({e.status_code})") from e
        except anthropic.APIConnectionError as e:  # includes APITimeoutError
            self.transport_failed()
            raise AIError("no connection to Claude") from e
        self.transport_ok()
        if response.stop_reason == "refusal":
            raise AIError("Claude refused to translate this message")
        raw = next((b.text for b in response.content if b.type == "text"), "")
        return parse_reply(raw)
