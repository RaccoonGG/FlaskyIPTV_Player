"""Windows' own text recognition (Windows.Media.Ocr): runs on this PC, sends nothing anywhere.

Optional: it needs the small ``winrt-*`` packages (see requirements.txt). Without them, on an older Windows or
with no recognition language installed, ``read`` returns "" and speakers are shown by hero or colour.
"""
from __future__ import annotations

import importlib.util
import logging
import threading
import time

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 3.0
TOTAL_SECONDS = 6.0  # all the languages together, for one picture: a hung engine cannot hold a chat line up
_COMPLETED = 1  # Windows.Foundation.AsyncStatus.Completed


MAX_ENGINES = 6  # the user's own language first, then the other installed recognition languages


def _tag(engine) -> str:
    try:
        return str(engine.recognizer_language.language_tag)
    except Exception:
        return ""


def _load():
    """([(language tag, engine), ...], SoftwareBitmap, BitmapPixelFormat); raises when recognition is not available.

    The first engine is the one for the user's Windows languages. Every other recognition language that is installed
    on this PC follows, so a name in another script (Cyrillic, Greek ...) is read when its language is installed."""
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine

    engines = []
    primary = OcrEngine.try_create_from_user_profile_languages()
    if primary is not None:
        engines.append((_tag(primary), primary))
    try:
        for language in OcrEngine.available_recognizer_languages:
            if len(engines) >= MAX_ENGINES:
                break
            tag = str(language.language_tag)
            if any(tag == known for known, _e in engines):
                continue
            engine = OcrEngine.try_create_from_language(language)
            if engine is not None:
                engines.append((tag, engine))
    except Exception as ex:  # the user's own language is enough to go on with
        log.debug("could not list the other recognition languages (%s)", type(ex).__name__)
    if not engines:
        raise RuntimeError("no text-recognition language is installed for your Windows languages")
    log.info("text recognition languages: %s", ", ".join(tag or "?" for tag, _e in engines))
    return engines, SoftwareBitmap, BitmapPixelFormat


def _enter_apartment() -> None:
    """WinRT calls need COM on the calling thread; a thread that already has another kind keeps it."""
    try:
        from winrt.runtime import ApartmentType, init_apartment
        init_apartment(ApartmentType.MULTI_THREADED)
    except (ImportError, OSError):
        pass


def installed() -> bool:
    """Are the packages there? Cheap, and safe on the interface thread (it does not start COM)."""
    try:
        return importlib.util.find_spec("winrt.windows.media.ocr") is not None
    except (ImportError, ValueError):
        return False


class WindowsOcr:
    def __init__(self, load=_load, enter=_enter_apartment):
        self._load, self._enter = load, enter
        self._lock = threading.Lock()
        self._parts = None
        self._failed = False
        self._thread = threading.local()

    def _get(self):
        if not getattr(self._thread, "ready", False):
            self._enter()
            self._thread.ready = True
        with self._lock:
            if self._parts is None and not self._failed:
                try:
                    self._parts = self._load()
                except Exception as ex:
                    self._failed = True
                    log.warning("Windows text recognition is not available (%s: %s); speaker names are not read",
                                type(ex).__name__, ex)
            return self._parts

    def _engines(self):
        parts = self._get()
        if parts is None:
            return None, None, []
        engines, bitmap_class, formats = parts
        if not isinstance(engines, list):  # a single engine
            engines = [("", engines)]
        return bitmap_class, formats, engines

    @staticmethod
    def _recognise(engine, bitmap) -> str:
        operation = engine.recognize_async(bitmap)
        if int(operation.wait(TIMEOUT_SECONDS)) != _COMPLETED:
            log.debug("text recognition did not finish")
            return ""
        return str(operation.get_results().text or "")

    def read_each(self, image) -> list[tuple[str, str]]:
        """What each installed recognition language reads in a PIL image: [(language tag, text), ...], the user's own
        language first. An engine that fails gives "". Never raises."""
        bitmap_class, formats, engines = self._engines()
        if not engines:
            return []
        try:
            data = image.convert("RGBA").tobytes("raw", "BGRA")
            bitmap = bitmap_class.create_copy_from_buffer(data, formats.BGRA8, image.width, image.height)
        except Exception:
            log.debug("text recognition failed", exc_info=True)
            return [(tag, "") for tag, _e in engines]
        out = []
        deadline = time.monotonic() + TOTAL_SECONDS
        for tag, engine in engines:
            if time.monotonic() > deadline:
                out.append((tag, ""))  # out of time: the languages not asked yet read nothing
                continue
            try:
                out.append((tag, self._recognise(engine, bitmap)))
            except Exception:
                log.debug("text recognition failed", exc_info=True)
                out.append((tag, ""))
        return out

    def read(self, image) -> str:
        """The text in a PIL image as the user's own language reads it, or "" (never raises)."""
        each = self.read_each(image)
        return each[0][1] if each else ""
