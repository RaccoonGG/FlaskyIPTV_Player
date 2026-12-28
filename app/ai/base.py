"""Common interface of the AI translators."""
import math
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from .prompt import AIError


def _header_map(headers) -> dict[str, str]:
    """Normalize an HTTP header mapping without depending on its implementation."""
    try:
        return {str(key).strip().lower(): str(value).strip() for key, value in headers.items()}
    except (AttributeError, TypeError, ValueError):
        return {}


def _duration_seconds(value: str) -> float | None:
    """Parse documented compact reset durations such as ``1s`` or ``6m0s``."""
    value = str(value or "").strip().lower()
    if not value:
        return None
    try:
        numeric = float(value)
        return numeric if math.isfinite(numeric) and numeric >= 0 else None
    except ValueError:
        pass
    parts = list(re.finditer(r"(\d+(?:\.\d+)?)(ms|s|m|h)", value))
    if not parts or "".join(part.group(0) for part in parts) != value:
        return None
    factors = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
    seconds = sum(float(part.group(1)) * factors[part.group(2)] for part in parts)
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


def parse_rate_limit_quota(headers, provider: str) -> tuple[int, float] | None:
    """Extract a *request-count* quota and reset delay from documented headers.

    Supported dialects are deliberately narrow: Anthropic's documented
    ``anthropic-ratelimit-requests-*`` headers and OpenAI's documented
    ``x-ratelimit-*-requests`` headers. We do not assume that arbitrary
    OpenAI-compatible services implement the same contract. Token headers are
    intentionally not converted into request counts.
    """
    values = _header_map(headers)
    provider = str(provider or "").lower()
    if provider == "anthropic":
        remaining_key = "anthropic-ratelimit-requests-remaining"
        reset_key = "anthropic-ratelimit-requests-reset"
    elif provider == "openai":
        remaining_key = "x-ratelimit-remaining-requests"
        reset_key = "x-ratelimit-reset-requests"
    else:
        return None

    raw_remaining = values.get(remaining_key)
    raw_reset = values.get(reset_key)
    if raw_remaining is None or raw_reset is None:
        return None
    try:
        remaining_float = float(raw_remaining)
        if not math.isfinite(remaining_float) or remaining_float < 0 or not remaining_float.is_integer():
            return None
        remaining = int(remaining_float)
    except (TypeError, ValueError, OverflowError):
        return None

    if provider == "anthropic":
        try:
            reset_at = datetime.fromisoformat(raw_reset.replace("Z", "+00:00"))
            if reset_at.tzinfo is None:
                reset_at = reset_at.replace(tzinfo=timezone.utc)
            reset_seconds = (reset_at - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return None
    else:
        reset_seconds = _duration_seconds(raw_reset)
        if reset_seconds is None:
            return None

    # Reject expired, nonsensical, or multi-day windows rather than block a
    # provider on a malformed header. Retry-After has its own bounded parser.
    if not math.isfinite(reset_seconds) or reset_seconds <= 0 or reset_seconds > 86400:
        return None
    return remaining, reset_seconds


class Provider:
    id = ""
    label = ""
    key_page = ""            # where to get the key
    needs_key = True
    has_base_url = False     # only 'custom' (own / local server)
    default_base_url = ""
    model_hint = ""          # example for the model field
    oauth = False            # connects by signing in through the browser (no key)

    def __init__(self):
        self.key = ""
        self.model = ""      # empty = choose automatically
        self.base_url = ""
        self.cooldown_until = 0.0
        self._quota_observation: tuple[int, float] | None = None
        self._transport_failures = 0   # consecutive calls that got no HTTP answer at all

    def configure(self, key: str = "", model: str = "", base_url: str = ""):
        self.key, self.model = key.strip(), model.strip()
        self.base_url = (base_url or self.default_base_url).strip().rstrip("/")

    @property
    def available(self) -> bool:
        return (bool(self.key) or not self.needs_key) and time.time() >= self.cooldown_until

    def pause(self, seconds: float):
        self.cooldown_until = time.time() + seconds

    FAILURES_BEFORE_PAUSE = 2

    def transport_ok(self) -> None:
        self._transport_failures = 0

    def transport_failed(self, pause_seconds: float = 30.0) -> bool:
        """Record a call that got no HTTP answer (timeout / connection error).

        One lost call in several is normal and must not switch the provider off, so the cooldown only
        starts after ``FAILURES_BEFORE_PAUSE`` consecutive failures. Returns True when it paused.
        """
        self._transport_failures += 1
        if self._transport_failures >= self.FAILURES_BEFORE_PAUSE:
            self.pause(pause_seconds)
            return True
        return False

    def prefetch(self) -> None:
        """Optional warm-up (e.g. model discovery) run in the background; failures are ignored by the caller."""

    @staticmethod
    def retry_after_seconds(response, fallback: float = 60.0, maximum: float = 300.0) -> float:
        """Respect an HTTP Retry-After hint, with a bounded safe fallback."""
        headers = getattr(response, "headers", {}) or {}
        value = headers.get("Retry-After") or headers.get("retry-after")
        seconds = None
        if value is not None:
            try:
                seconds = float(value)
            except (TypeError, ValueError):
                try:
                    when = parsedate_to_datetime(str(value))
                    if when.tzinfo is None:
                        when = when.replace(tzinfo=timezone.utc)
                    seconds = (when - datetime.now(timezone.utc)).total_seconds()
                except (TypeError, ValueError, OverflowError):
                    seconds = None
        if seconds is None or not math.isfinite(seconds):
            seconds = fallback
        return max(1.0, min(float(maximum), float(seconds)))

    def pause_for_response(self, response, fallback: float = 60.0):
        self.pause(self.retry_after_seconds(response, fallback=fallback))

    def capture_rate_limit_headers(self, headers, provider: str) -> None:
        """Store a validated provider request-quota hint for the scheduler."""
        observation = parse_rate_limit_quota(headers, provider)
        if observation is not None:
            self._quota_observation = observation

    def take_quota_observation(self) -> tuple[int, float] | None:
        """Consume the latest response hint once; callers apply it to the governor."""
        observation, self._quota_observation = self._quota_observation, None
        return observation

    def resolved_model(self) -> str:
        return self.model

    def translate(self, text: str, target: str, context: list[str] | None = None) -> tuple[str, str]:
        raise AIError("not implemented")
