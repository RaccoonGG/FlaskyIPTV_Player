"""Adaptive, per-provider translation-operation pacing.

The application deliberately does not assume a provider's quota. It tracks
wrapped translation operations in a rolling 60-second window and learns a
conservative operation ceiling only after a provider returns a rate-limit
error. This is not a raw HTTP-request counter: first-use model discovery may
perform an additional HTTP request inside one translation operation. The
provider's Retry-After/cooldown remains authoritative.
"""
from collections import deque
import math
import threading
import time


class AdaptiveRequestGovernor:
    """Bound concurrent translation operations and learn a rolling budget.

    Before a provider rate-limit response, operations are bounded only by the
    concurrency semaphore (the app's existing bounded queues still apply).
    After a rate-limit response, the budget is reduced to roughly half of the
    number of translation operations attempted in the preceding minute. A
    clean minute raises that learned budget by one operation, up to
    ``max_learned_budget``. This is not a raw HTTP request quota counter.

    ``acquire`` returns False instead of waiting indefinitely. The caller can
    then use its normal fallback translator and keep the chat line visible.
    """

    def __init__(self, max_concurrent: int = 3, *, window_seconds: float = 60.0,
                 max_learned_budget: int = 120, clock=time.monotonic):
        if max_concurrent < 1 or window_seconds <= 0 or max_learned_budget < 1:
            raise ValueError("invalid request-governor limits")
        self._semaphore = threading.BoundedSemaphore(max_concurrent)
        self._window = float(window_seconds)
        self._max_budget = int(max_learned_budget)
        self._clock = clock
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._calls: deque[float] = deque()
        self._learned_budget: int | None = None
        self._last_limited_at: float | None = None
        self._last_recovery_at: float | None = None
        self._provider_quota_remaining: int | None = None
        self._provider_quota_reset_at: float | None = None
        self._ceiling: int | None = None

    def _prune_locked(self, now: float) -> None:
        cutoff = now - self._window
        while self._calls and self._calls[0] <= cutoff:
            self._calls.popleft()

    @property
    def calls_last_window(self) -> int:
        with self._lock:
            self._prune_locked(self._clock())
            return len(self._calls)

    @property
    def learned_budget(self) -> int | None:
        with self._lock:
            return self._learned_budget

    def set_ceiling(self, operations_per_window: int | None) -> None:
        """Optional user-configured operations-per-window ceiling (``None``/0 = none).

        It is never guessed: it only exists when the user knows their quota and
        enters it. The effective budget is the lower of this and the learned one.
        """
        try:
            value = int(operations_per_window or 0)
        except (TypeError, ValueError):
            value = 0
        with self._condition:
            self._ceiling = value if value >= 1 else None
            self._condition.notify_all()

    @property
    def ceiling(self) -> int | None:
        with self._lock:
            return self._ceiling

    def _effective_budget_locked(self) -> int | None:
        budgets = [b for b in (self._learned_budget, self._ceiling) if b is not None]
        return min(budgets) if budgets else None

    def observe_provider_quota(self, remaining: int, reset_after: float) -> None:
        """Apply a trusted provider request-count hint until its reset time."""
        try:
            remaining = int(remaining)
            reset_after = float(reset_after)
        except (TypeError, ValueError, OverflowError):
            return
        if remaining < 0 or not math.isfinite(reset_after) or not 0 < reset_after <= 86400:
            return
        with self._condition:
            now = self._clock()
            new_reset_at = now + reset_after
            current_reset_at = self._provider_quota_reset_at
            if (self._provider_quota_remaining is not None and current_reset_at is not None
                    and now < current_reset_at and abs(new_reset_at - current_reset_at) <= 1.0):
                # Concurrent responses can arrive out of order within one quota window:
                # keep the most conservative count instead of letting a stale one win.
                remaining = min(remaining, self._provider_quota_remaining)
            self._provider_quota_remaining = remaining
            self._provider_quota_reset_at = new_reset_at
            self._condition.notify_all()

    def acquire(self, timeout: float = 1.5) -> bool:
        """Reserve a request slot; False means backpressure exceeded timeout."""
        timeout = max(0.0, float(timeout))
        deadline = self._clock() + timeout
        if not self._semaphore.acquire(timeout=timeout):
            return False

        keep_reserved = False
        try:
            while True:
                with self._condition:
                    now = self._clock()
                    self._prune_locked(now)
                    if self._provider_quota_reset_at is not None and now >= self._provider_quota_reset_at:
                        self._provider_quota_remaining = None
                        self._provider_quota_reset_at = None
                    quota_remaining = self._provider_quota_remaining
                    if quota_remaining is not None and quota_remaining <= 0:
                        wait_for_quota = max(0.0, (self._provider_quota_reset_at or now) - now)
                        remaining = deadline - now
                        if remaining <= 0 or wait_for_quota > remaining:
                            return False
                        self._condition.wait(timeout=min(wait_for_quota, remaining))
                        continue

                    budget = self._effective_budget_locked()
                    if budget is not None and len(self._calls) >= budget:
                        wait_for_refill = max(0.0, self._calls[0] + self._window - now)
                        remaining = deadline - now
                        if remaining <= 0 or wait_for_refill > remaining:
                            return False
                        self._condition.wait(timeout=min(wait_for_refill, remaining))
                        continue

                    self._calls.append(now)
                    if quota_remaining is not None:
                        self._provider_quota_remaining = max(0, quota_remaining - 1)
                    keep_reserved = True
                    return True
        finally:
            if not keep_reserved:
                self._semaphore.release()

    def release(self) -> None:
        self._semaphore.release()
        with self._condition:
            self._condition.notify_all()

    def note_success(self) -> None:
        """Slowly recover the learned budget after a clean minute."""
        with self._condition:
            if self._learned_budget is None:
                return
            now = self._clock()
            if self._last_limited_at is None:
                return
            anchor = self._last_recovery_at or self._last_limited_at
            if now - anchor >= self._window:
                self._learned_budget = min(self._max_budget, self._learned_budget + 1)
                self._last_recovery_at = now
                self._condition.notify_all()

    def note_rate_limited(self) -> int:
        """Halve the observed rolling rate after a provider signals a limit."""
        with self._condition:
            now = self._clock()
            self._prune_locked(now)
            observed = max(1, len(self._calls))
            reduced = max(1, (observed + 1) // 2)
            if self._learned_budget is not None:
                reduced = min(self._learned_budget, reduced)
            self._learned_budget = reduced
            self._last_limited_at = now
            self._last_recovery_at = now
            self._condition.notify_all()
            return reduced
