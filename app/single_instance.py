"""Single running instance: a second launch asks the first one to show its window.

The first process creates a named, auto-reset Windows event in the per-session ``Local\\`` namespace. A later
launch finds it already existing, signals it and exits; the running instance (possibly hidden in the system
tray) is woken by a small listener thread and shows its window. Only a handful of kernel32 calls on the
app's own event are used (CreateEventW / SetEvent / WaitForSingleObject / CloseHandle); no other process is
opened or inspected.

Any problem creating the event fails open: the app simply starts as it did before this guard existed.
"""
import ctypes
import logging
import threading
import time
from typing import Callable

log = logging.getLogger(__name__)

DEFAULT_NAME = "Local\\DotaChatTranslator.SingleInstance.v1"
ERROR_ALREADY_EXISTS = 183
RETRY_SECONDS = 0.2
LISTEN_POLL_MS = 500


class _Win32Events:
    """The few kernel32 functions needed, with explicit signatures (64-bit safe)."""

    def __init__(self):
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]
        k32.CreateEventW.restype = ctypes.c_void_p
        k32.SetEvent.argtypes = [ctypes.c_void_p]
        k32.SetEvent.restype = ctypes.c_int
        k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k32.WaitForSingleObject.restype = ctypes.c_uint32
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.CloseHandle.restype = ctypes.c_int
        self._k32 = k32

    def create(self, name: str):
        """(handle or None, True when the named event already existed)."""
        ctypes.set_last_error(0)
        handle = self._k32.CreateEventW(None, False, False, name)
        return (handle or None), ctypes.get_last_error() == ERROR_ALREADY_EXISTS

    def signal(self, handle) -> bool:
        return bool(self._k32.SetEvent(handle))

    def wait(self, handle, milliseconds: int) -> bool:
        return self._k32.WaitForSingleObject(handle, milliseconds) == 0  # WAIT_OBJECT_0

    def close(self, handle) -> None:
        self._k32.CloseHandle(handle)


class SingleInstance:
    def __init__(self, name: str = DEFAULT_NAME, api=None, sleep=time.sleep, clock=time.monotonic):
        self._name = name
        self._api = api
        self._sleep = sleep
        self._clock = clock
        self._handle = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._on_show: Callable[[], None] | None = None

    def _events(self):
        if self._api is None:
            self._api = _Win32Events()
        return self._api

    def acquire(self, wait_seconds: float = 0.0) -> bool:
        """True: this process is the running instance. False: another one exists and was asked to show itself.

        ``wait_seconds`` is used right after an update: the previous version is still closing, so keep
        trying instead of signalling it.
        """
        try:
            api = self._events()
            deadline = self._clock() + max(0.0, wait_seconds)
            while True:
                handle, existed = api.create(self._name)
                if handle is None:
                    log.warning("single-instance guard unavailable (could not create the event); continuing")
                    return True
                if not existed:
                    self._handle = handle
                    return True
                api.close(handle)  # a lingering handle would keep a closing instance's event alive
                if self._clock() >= deadline:
                    break
                self._sleep(RETRY_SECONDS)
            handle, _existed = api.create(self._name)
            if handle is not None:
                api.signal(handle)
                api.close(handle)
            return False
        except Exception:
            log.exception("single-instance guard failed; continuing without it")
            return True

    def listen(self, on_show: Callable[[], None]) -> None:
        """Call ``on_show`` (on a helper thread) whenever another launch asks this instance to show itself."""
        if self._handle is None or self._thread is not None:
            return
        handle, api = self._handle, self._api
        self._on_show = on_show
        self._stop = stop = threading.Event()      # a fresh one: ``release`` leaves the old one set

        def run():
            while not stop.is_set():
                try:
                    if api.wait(handle, LISTEN_POLL_MS) and not stop.is_set():
                        on_show()
                except Exception:
                    log.exception("single-instance listener error")
                    stop.wait(1.0)

        self._thread = threading.Thread(target=run, name="dct-single-instance", daemon=True)
        self._thread.start()

    def retake(self) -> bool:
        """After ``release``: takes the name again and goes on listening (an update that did not happen)."""
        if not self.acquire():
            return False
        if self._on_show is not None:
            self.listen(self._on_show)
        return True

    def release(self) -> None:
        """Give the name back (idempotent). Must be called before an update launches the new version."""
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        handle, self._handle = self._handle, None
        if handle is not None:
            try:
                self._api.close(handle)
            except Exception:
                log.exception("could not close the single-instance event")
