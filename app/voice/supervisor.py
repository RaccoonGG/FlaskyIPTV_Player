"""Runs the voice service for the Engine (GUI-free, no Windows APIs: unit-tested with fake services).

Why this exists: switching the model or the GPU checkbox used to stop the old service in a background thread while
the new one was already starting. The old service then fired its late "stopped" into the same status callback (the
"Voice turned off" note appeared although voice was never turned off, and could even outlive the new "listening"),
and the new audio capture started while the old one was still being released.

Rules:
- One service at a time. A restart waits until the old service has stopped completely, then starts the new one.
- Only the CURRENT service can report a status. Whatever a retired service says is dropped.
- "stopped" is announced only when the user turned voice off. A restart announces "loading" and a service that cannot
  run (a component was uninstalled) announces "unavailable".
- Calls are coalesced: the settings are read when the worker gets to them, so a quick sequence of changes ends in
  the state of the last one.
"""
import logging
import threading
from typing import Callable

log = logging.getLogger(__name__)


class VoiceSupervisor:
    def __init__(self, make_service: Callable[[Callable[[str], None]], object], enabled: Callable[[], bool],
                 ready: Callable[[], bool], announce: Callable[[str], None]):
        """``make_service(on_status)`` returns an object with ``start()`` and a blocking ``stop(wait_load=True)``.
        ``enabled()`` is the user's switch, ``ready()`` says whether every needed component is installed,
        ``announce(status)`` publishes a status to the interface."""
        self._make, self._enabled, self._ready, self._announce = make_service, enabled, ready, announce
        self._flags = threading.Lock()   # guards the three fields below
        self._dirty = False
        self._restart = False
        self._worker: threading.Thread | None = None
        self._ctl = threading.Lock()     # held while a service is being stopped or started
        self._idle = threading.Event()
        self._idle.set()
        self._service = None
        self._shutdown = False

    @property
    def service(self):
        return self._service

    # ---------- public ----------
    def sync(self, restart: bool = False) -> None:
        """Make the running service match the settings (``restart``: a setting it depends on changed). Never blocks."""
        with self._flags:
            if self._shutdown:
                return
            self._dirty = True
            self._restart = self._restart or restart
            self._idle.clear()
            if self._worker is not None and self._worker.is_alive():
                return  # it will see the flags when it finishes the current step
            self._worker = threading.Thread(target=self._run, name="voice-supervisor", daemon=True)
            self._worker.start()

    def wait_idle(self, timeout: float | None = None) -> bool:
        """Blocks until every requested change has been carried out (the old service is completely stopped)."""
        return self._idle.wait(timeout)

    def shutdown(self, timeout: float = 5.0) -> None:
        """Stops the service for good (the app is closing). Does not wait longer than ``timeout`` for a switch that is
        in progress: the threads are daemons and end with the process."""
        with self._flags:
            self._shutdown = True
        if not self._ctl.acquire(timeout=timeout):
            return
        try:
            service, self._service = self._service, None
            if service is not None:
                try:
                    service.stop()
                except Exception:
                    log.exception("error stopping the voice service")
        finally:
            self._ctl.release()

    # ---------- worker ----------
    def _run(self) -> None:
        while True:
            with self._flags:
                if not self._dirty or self._shutdown:
                    self._worker = None
                    self._idle.set()
                    return
                self._dirty, restart, self._restart = False, self._restart, False
            try:
                self._apply(restart)
            except Exception:
                log.exception("error changing the voice service")

    def _apply(self, restart: bool) -> None:
        with self._ctl:
            if self._shutdown:
                return
            enabled = bool(self._enabled())
            want = enabled and bool(self._ready())
            old = self._service
            if old is not None and (restart or not want):
                log.info("voice: stopping the service (%s)",
                         "restart" if want else ("turned off" if not enabled else "a needed component is missing"))
                if restart and want:
                    self._announce("loading")  # right away: stopping the old service can take a few seconds
                self._service = None           # from now on nothing it says is published
                try:
                    # A restart starts another service right away, so a model that is still loading is not waited for
                    # (it drops itself when it is done); when voice is turned off or a component is removed the files
                    # must really be free, so then the load is waited for.
                    old.stop(wait_load=not (restart and want))
                except Exception:
                    log.exception("error stopping the voice service")
                if not want:
                    self._announce("stopped" if not enabled else "unavailable")
            if want and self._service is None and not self._shutdown:
                log.info("voice: starting the service")
                self._start_new()
            elif enabled and not want and self._service is None:
                log.info("voice: is on but not starting - a needed component is not installed")

    def _start_new(self) -> None:
        holder: list = []

        def on_status(status: str) -> None:
            if holder and holder[0] is self._service:
                self._announce(status)

        service = self._make(on_status)
        holder.append(service)
        self._service = service
        service.start()
