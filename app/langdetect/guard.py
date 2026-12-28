"""Deadline protection for a detector.

The detector runs inside this process (there is no child process), and ``Engine.on_message`` runs on the GSI
HTTP handler thread. A detector call that never returned would therefore stop Dota's chat from being processed.
``GuardedDetector`` runs every prediction on its own helper thread and waits at most ``timeout`` seconds:

* on time out the caller gets ``DetectorTimeout`` (=> the line is translated normally, fail-open);
* while that call is still stuck, further calls fail immediately instead of queueing (no repeated waiting);
* if the stuck call eventually finishes, detection resumes by itself.

A native crash (segfault) cannot be contained this way; see SAFETY_AUDIT.md for the fuzzing evidence.
"""
import logging
import queue
import threading

from .base import LanguageDetector, Prediction

log = logging.getLogger(__name__)
DEFAULT_TIMEOUT = 0.3   # seconds; a real call takes well under a millisecond


class DetectorTimeout(Exception):
    pass


class _Call:
    __slots__ = ("done", "result", "error", "abandoned")

    def __init__(self):
        self.done = threading.Event()
        self.result: Prediction | None = None
        self.error: BaseException | None = None
        self.abandoned = False


class GuardedDetector(LanguageDetector):
    def __init__(self, inner: LanguageDetector, timeout: float = DEFAULT_TIMEOUT):
        self.key, self.name = inner.key, inner.name
        self._inner = inner
        self._timeout = timeout
        self._requests: queue.SimpleQueue = queue.SimpleQueue()
        self._lock = threading.Lock()
        self._stuck = False
        self.timeouts = 0
        self._thread = threading.Thread(target=self._run, name="dct-langdetect-worker", daemon=True)
        self._thread.start()

    @property
    def stuck(self) -> bool:
        with self._lock:
            return self._stuck

    def _run(self) -> None:
        while True:
            item = self._requests.get()
            if item is None:
                return
            text, call = item
            try:
                call.result = self._inner.predict(text)
            except BaseException as exc:  # noqa: BLE001 - delivered to the caller, never kills the worker
                call.error = exc
            with self._lock:
                call.done.set()
                if call.abandoned:
                    self._stuck = False   # the call that timed out finally returned: detection works again
                    log.info("language detector answered after a timeout; detection resumed")

    def predict(self, text: str) -> Prediction:
        with self._lock:
            if self._stuck:
                raise DetectorTimeout("a previous call is still running")
        call = _Call()
        self._requests.put((text, call))
        if not call.done.wait(self._timeout):
            with self._lock:
                if not call.done.is_set():
                    call.abandoned = True
                    self._stuck = True
                    self.timeouts += 1
                    log.warning("language detector (%s) did not answer within %.2fs; translating without it",
                                self.name, self._timeout)
                    raise DetectorTimeout(f"no answer within {self._timeout:.2f}s")
        if call.error is not None:
            raise call.error
        assert call.result is not None
        return call.result

    def close(self) -> None:
        """Stop the helper thread (a thread stuck in a native call cannot be stopped; it is a daemon)."""
        self._requests.put(None)
