"""Owns the selected detector: loads it off the UI thread, switches when the setting changes, never raises."""
import logging
import threading
from pathlib import Path
from typing import Callable

from .base import Decision, LanguageDetector
from .detectors import DEFAULT_DETECTOR, DETECTORS, create_detector
from .guard import DEFAULT_TIMEOUT, GuardedDetector
from .rules import decide

log = logging.getLogger(__name__)


class LocalLanguageFilter:
    def __init__(self, get_cfg: Callable[[], dict], model_path: Path, factory=create_detector,
                 timeout: float = DEFAULT_TIMEOUT):
        self._get_cfg = get_cfg
        self._model_path = Path(model_path)
        self._factory = factory
        self._timeout = timeout
        self._lock = threading.Lock()
        self._wanted: str | None = None      # detector key currently selected in the settings
        self._detector: LanguageDetector | None = None
        self._state = "off"                  # off | loading | ready | unavailable
        self._error = ""
        self._generation = 0                 # invalidates a load that finished after the selection changed

    # ---- configuration ----
    def _selection(self) -> str | None:
        cfg = self._get_cfg()
        if not cfg.get("skip_local_detection", True):
            return None
        key = cfg.get("local_detector", DEFAULT_DETECTOR)
        return key if key in DETECTORS else DEFAULT_DETECTOR

    def prepare(self, background: bool = True) -> None:
        """Make the detector match the settings (idempotent; called whenever settings are applied)."""
        wanted = self._selection()
        with self._lock:
            if wanted == self._wanted and (wanted is None or self._state in ("loading", "ready", "unavailable")):
                return
            self._wanted = wanted
            self._generation += 1
            generation = self._generation
            old, self._detector, self._error = self._detector, None, ""
            self._state = "off" if wanted is None else "loading"
        if old is not None:
            old.close()  # stop its helper thread (a thread stuck in a native call is a daemon and just stays)
        if wanted is None:
            return
        if background:
            threading.Thread(target=self._load, args=(wanted, generation), name="dct-langdetect", daemon=True).start()
        else:
            self._load(wanted, generation)

    def _load(self, key: str, generation: int) -> None:
        try:
            detector = GuardedDetector(self._factory(key, self._model_path), self._timeout)
            state, error = "ready", ""
        except Exception as exc:  # missing library, bad model, anything: translate everything instead
            detector, state, error = None, "unavailable", f"{type(exc).__name__}: {exc}"
            log.warning("local language detection (%s) unavailable: %s", key, error)
        with self._lock:
            if generation != self._generation:
                if detector is not None:
                    detector.close()
                return  # the selection changed while loading
            self._detector, self._state, self._error = detector, state, error
        if state == "ready":
            log.info("local language detection ready (%s)", key)

    # ---- use ----
    @property
    def status(self) -> tuple[str, str, str]:
        """(selected detector key or '', state, error text)"""
        with self._lock:
            if self._state == "ready" and getattr(self._detector, "stuck", False):
                return (self._wanted or "", "unavailable", "the detector stopped responding; translating without it")
            return (self._wanted or "", self._state, self._error)

    def decide(self, text: str, target: str) -> Decision:
        """Never raises; anything unexpected means 'translate'."""
        try:
            with self._lock:
                wanted, detector, state = self._wanted, self._detector, self._state
            if wanted is None or state == "off":
                return Decision(False, "disabled")
            return decide(text, target, detector)
        except Exception:
            log.exception("local language detection failed")
            return Decision(False, "error")
