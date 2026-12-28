"""The thread that owns the Tk side of the program (the overlay, the typing box and the calibrator).

The window the user sees is a web view, which must run on the main thread, so Tk runs on a thread of its own.
Tk may only be touched from that thread: everyone else hands it work with ``call`` (waits for the result) or
``post`` (does not wait)."""
import logging
import queue
import threading
from concurrent.futures import Future

log = logging.getLogger(__name__)

PUMP_MS = 30


class TkRunner:
    """Create it on the Tk thread, with that thread's root."""

    def __init__(self, root, pump_ms: int = PUMP_MS):
        self.root = root
        self._pump_ms = pump_ms
        self._jobs: queue.Queue = queue.Queue()
        self._ident = threading.get_ident()
        self._lock = threading.Lock()      # closing and queueing must not cross: no job may be left waiting
        self._closed = False
        self._tick = None

    def on_own_thread(self) -> bool:
        return threading.get_ident() == self._ident

    def post(self, fn, *args) -> bool:
        with self._lock:
            if self._closed:
                return False
            self._jobs.put((None, fn, args))
            return True

    def call(self, fn, *args, timeout: float = 15.0):
        """``fn(*args)`` on the Tk thread; its result, or its exception, comes back to the caller."""
        if self.on_own_thread():
            return fn(*args)
        future: Future = Future()
        with self._lock:
            if self._closed:
                raise RuntimeError("the program is closing")
            self._jobs.put((future, fn, args))
        return future.result(timeout)

    def start(self, tick=None):
        """Begins serving jobs (and ``tick()``) from the Tk loop; call on the Tk thread before ``mainloop``."""
        self._tick = tick
        self.root.after(self._pump_ms, self._pump)

    def run_pending(self):
        while True:
            try:
                future, fn, args = self._jobs.get_nowait()
            except queue.Empty:
                return
            if future is not None and not future.set_running_or_notify_cancel():
                continue
            try:
                result = fn(*args)
            except BaseException as ex:     # hand it to the waiting thread; a posted job only logs
                if future is None:
                    log.exception("error in a job for the Tk thread")
                else:
                    future.set_exception(ex)
                if not isinstance(ex, Exception):
                    raise
            else:
                if future is not None:
                    future.set_result(result)

    def _pump(self):
        if self._closed:
            return
        try:
            self.run_pending()
            if self._tick is not None and not self._closed:
                self._tick()
        except Exception:
            log.exception("error on the Tk thread")
        finally:
            if not self._closed:
                self.root.after(self._pump_ms, self._pump)

    def close(self):
        """No more jobs: anyone still waiting is told the program is closing."""
        with self._lock:
            self._closed = True
        while True:
            try:
                future, _fn, _args = self._jobs.get_nowait()
            except queue.Empty:
                return
            if future is not None and future.set_running_or_notify_cancel():
                future.set_exception(RuntimeError("the program is closing"))
