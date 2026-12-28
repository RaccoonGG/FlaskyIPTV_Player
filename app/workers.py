"""Bounded daemon worker pool for bursty background work.

Unlike ThreadPoolExecutor, daemon workers do not keep the GUI process alive
while a slow translation request is timing out during application shutdown.
"""
from collections import deque
from concurrent.futures import Future
import queue
import threading
import time
from typing import Any, Callable
import logging

log = logging.getLogger(__name__)


class BoundedExecutor:
    """Limit active workers and queued tasks; reject submissions on overload.

    ``max_pending`` is the maximum waiting backlog, in addition to active
    workers. ``submit`` returns a Future, or None when full/closed.
    """

    def __init__(self, max_workers: int = 3, max_pending: int = 64, name: str = "dct-worker"):
        if max_workers < 1 or max_pending < 0:
            raise ValueError("max_workers must be positive and max_pending non-negative")
        self._slots = threading.BoundedSemaphore(max_workers + max_pending)
        self._queue: queue.Queue = queue.Queue(maxsize=max_workers + max_pending)
        self._lock = threading.Lock()
        self._closed = False
        self._threads = []
        for index in range(max_workers):
            worker = threading.Thread(target=self._work, name=f"{name}-{index + 1}", daemon=True)
            worker.start()
            self._threads.append(worker)

    @property
    def backlog(self) -> int:
        """Tasks accepted but not started yet (excludes running ones)."""
        return self._queue.qsize()

    def submit(self, function: Callable[..., Any], /, *args, **kwargs) -> Future | None:
        with self._lock:
            if self._closed or not self._slots.acquire(blocking=False):
                return None
            future = Future()
            try:
                self._queue.put_nowait((future, function, args, kwargs))
            except queue.Full:
                self._slots.release()
                return None
            return future

    def _work(self):
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                future, function, args, kwargs = item
                try:
                    if future.set_running_or_notify_cancel():
                        try:
                            result = function(*args, **kwargs)
                        except BaseException as exc:
                            future.set_exception(exc)
                        else:
                            future.set_result(result)
                finally:
                    self._slots.release()
            finally:
                self._queue.task_done()

    def shutdown(self, wait: bool = False):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if not wait:
                # Cancel work that has not started. Running translations are
                # daemon tasks and can finish or be abandoned with the app.
                while True:
                    try:
                        item = self._queue.get_nowait()
                    except queue.Empty:
                        break
                    try:
                        if item is not None:
                            future = item[0]
                            future.cancel()
                            self._slots.release()
                    finally:
                        self._queue.task_done()

        if wait:
            self._queue.join()  # drain completed work before adding sentinels
        for _ in self._threads:
            self._queue.put(None)
        if wait:
            self._queue.join()
            for thread in self._threads:
                thread.join()


class OrderedResultBuffer:
    """Commit completed work in issue order while allowing concurrent workers.

    A slow translation may finish after newer ones. This buffer prevents the
    overlay, live chat and SQLite history from presenting those newer results
    ahead of earlier GSI messages.

    Two properties keep one bad item from freezing everything behind it:

    * callbacks run **outside** the internal lock (one delivering thread at a
      time, so order is preserved) and may call :meth:`issue`/:meth:`complete`
      without deadlocking; a slow callback no longer blocks ``issue()`` on the
      GSI thread;
    * with ``max_hole_seconds`` set, a sequence that was issued but never
      completed (lost task, exception between ``issue`` and dispatch) is
      abandoned once it has been the head of the queue for that long, so later
      results are delivered. If an abandoned sequence completes afterwards its
      result is still delivered, just out of order, instead of being lost.
    """

    _ABANDONED_KEEP = 512

    def __init__(self, on_result: Callable[[Any], None], *, max_hole_seconds: float | None = None,
                 clock: Callable[[], float] = time.monotonic):
        if max_hole_seconds is not None and max_hole_seconds <= 0:
            raise ValueError("max_hole_seconds must be positive")
        self._on_result = on_result
        self._max_hole = max_hole_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._issued = 0
        self._next = 0
        self._completed: dict[int, Any] = {}
        self._issued_at: dict[int, float] = {}
        self._abandoned: deque[int] = deque(maxlen=self._ABANDONED_KEEP)
        self._late: list[Any] = []
        self._delivering = False
        self._timer: threading.Timer | None = None
        self.abandoned_count = 0

    @property
    def pending(self) -> int:
        """Sequences issued whose result has not been delivered yet."""
        with self._lock:
            return self._issued - self._next

    def issue(self) -> int:
        with self._lock:
            sequence = self._issued
            self._issued += 1
            self._issued_at[sequence] = self._clock()
        return sequence

    def complete(self, sequence: int, result: Any) -> bool:
        """Store a result and deliver all now-contiguous results in order."""
        with self._lock:
            if sequence in self._abandoned:
                self._abandoned.remove(sequence)
                self._late.append(result)  # out-of-order but not lost
                accepted = True
            elif sequence < self._next or sequence >= self._issued or sequence in self._completed:
                return False
            else:
                self._completed[sequence] = result
                self._issued_at.pop(sequence, None)
                accepted = True
        self._drain()
        return accepted

    def sweep(self) -> int:
        """Abandon a stuck head sequence (if ``max_hole_seconds`` elapsed); return how many."""
        with self._lock:
            skipped = self._skip_stale_locked()
        if skipped:
            self._drain()
        return skipped

    # -- internals -------------------------------------------------------
    def _skip_stale_locked(self) -> int:
        if self._max_hole is None:
            return 0
        skipped = 0
        now = self._clock()
        while self._next < self._issued and self._next not in self._completed:
            started = self._issued_at.get(self._next, now)
            if now - started < self._max_hole:
                break
            # Only abandon when something behind it is waiting; an idle tail is not a hole.
            if not any(seq > self._next for seq in self._completed):
                break
            log.warning("ordered buffer: abandoning sequence %d after %.1fs; later results are waiting",
                        self._next, now - started)
            self._abandoned.append(self._next)
            self._issued_at.pop(self._next, None)
            self._next += 1
            self.abandoned_count += 1
            skipped += 1
        return skipped

    def _schedule_sweep_locked(self):
        """Arm a timer for the moment the current hole becomes stale."""
        if self._max_hole is None or self._timer is not None:
            return
        if self._next in self._completed or not self._completed:
            return
        started = self._issued_at.get(self._next)
        if started is None:
            return
        delay = max(0.0, self._max_hole - (self._clock() - started)) + 0.05
        self._timer = threading.Timer(delay, self._on_timer)
        self._timer.daemon = True
        self._timer.start()

    def _on_timer(self):
        with self._lock:
            self._timer = None
        self.sweep()
        with self._lock:
            self._schedule_sweep_locked()

    def _collect_locked(self) -> list[Any]:
        self._skip_stale_locked()
        ready = []
        while self._next in self._completed:
            ready.append(self._completed.pop(self._next))
            self._next += 1
        if self._late:
            ready.extend(self._late)
            self._late = []
        return ready

    def _drain(self):
        """Deliver ready results outside the lock, one delivering thread at a time."""
        while True:
            with self._lock:
                if self._delivering:
                    return  # the active deliverer re-checks before it stops
                ready = self._collect_locked()
                if not ready:
                    self._schedule_sweep_locked()
                    return
                self._delivering = True
            try:
                for item in ready:
                    try:
                        self._on_result(item)
                    except Exception:
                        log.exception("ordered result callback failed")
            finally:
                with self._lock:
                    self._delivering = False


class MicroBatcher:
    """Collect short bursts into bounded batches without blocking the caller.

    ``max_pending`` counts every accepted item until its batch has finished,
    not just items still waiting for the gather timer. This keeps the total
    amount of outstanding chat bounded even when the worker pool is busy.
    The callback is always invoked outside the internal lock.
    """

    def __init__(self, on_batch: Callable[[list[Any]], None], *, batch_window_ms: int = 120,
                 max_batch: int = 8, max_pending: int = 64):
        if batch_window_ms < 0 or max_batch < 1 or max_pending < max_batch:
            raise ValueError("invalid micro-batcher limits")
        self._on_batch = on_batch
        self._window = batch_window_ms / 1000.0
        self._max_batch = max_batch
        self._max_pending = max_pending
        self._items: list[Any] = []
        self._outstanding = 0
        self._timer: threading.Timer | None = None
        self._lock = threading.Lock()
        self._closed = False

    @property
    def pending(self) -> int:
        with self._lock:
            return self._outstanding

    @property
    def window_ms(self) -> int:
        with self._lock:
            return int(round(self._window * 1000))

    def set_window_ms(self, value: int) -> None:
        """Adjust the gather window without changing accepted/in-flight work."""
        new_window = max(0, min(2000, int(value))) / 1000.0
        with self._lock:
            if self._closed or new_window == self._window:
                return
            self._window = new_window
            if self._items and self._timer is not None:
                self._timer.cancel()
                self._timer = threading.Timer(self._window, self.flush)
                self._timer.daemon = True
                self._timer.start()

    def push(self, item: Any) -> bool:
        batch = None
        with self._lock:
            if self._closed or self._outstanding >= self._max_pending:
                return False
            self._items.append(item)
            self._outstanding += 1
            if len(self._items) >= self._max_batch or self._window <= 0:
                # No gather window (engines that do not batch): dispatch now
                # instead of spawning a timer thread per chat line.
                batch = self._take_locked()
            elif self._timer is None:
                self._timer = threading.Timer(self._window, self.flush)
                self._timer.daemon = True
                self._timer.start()
        if batch:
            self._deliver(batch)
        return True

    def _take_locked(self) -> list[Any]:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        batch, self._items = self._items[:self._max_batch], self._items[self._max_batch:]
        return batch

    def flush(self):
        with self._lock:
            if self._closed or not self._items:
                self._timer = None
                return
            batch = self._take_locked()
            # If a batch limit left additional items behind, schedule their
            # next flush rather than waiting for another incoming chat line.
            if self._items:
                self._timer = threading.Timer(self._window, self.flush)
                self._timer.daemon = True
                self._timer.start()
        self._deliver(batch)

    def _deliver(self, batch: list[Any]):
        try:
            self._on_batch(batch)
        except Exception:
            log.exception("micro-batch dispatch failed")
            # The owner is responsible for completing the affected items.
            self.done(len(batch))

    def done(self, count: int):
        with self._lock:
            self._outstanding = max(0, self._outstanding - max(0, int(count)))

    def stop(self, *, flush: bool = False) -> list[Any]:
        """Stop accepting work. Return queued items when not flushing them."""
        batch = None
        with self._lock:
            if self._closed:
                return []
            self._closed = True
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            if flush and self._items:
                batch, self._items = self._items, []
            dropped = [] if batch else self._items
            if not batch:
                self._outstanding = max(0, self._outstanding - len(dropped))
                self._items = []
        if batch:
            self._deliver(batch)
        return dropped
