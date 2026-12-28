"""Start-up timing in app.log, so a slow start can be looked into with numbers from the PC it happens on.

Only the clock and the age of the .exe's own temporary folder are read; nothing is sent anywhere."""
import logging
import os
import sys
import time

log = logging.getLogger("dct.startup")

LONGEST_PLAUSIBLE = 600.0      # seconds; anything above is a changed clock or not a one-file build
_begun = time.monotonic()      # app/main.py imports this module first


def mark(what: str) -> None:
    log.info("startup: %s after %.2f s", what, time.monotonic() - _begun)


def unpack_seconds() -> float | None:
    """For the one-file .exe: the time from the start of unpacking until now. Its temporary folder (``_MEIPASS``)
    is made just before the files are written into it. None when not packaged or not believable."""
    folder = getattr(sys, "_MEIPASS", None)
    if not folder or not getattr(sys, "frozen", False):
        return None
    try:
        age = time.time() - os.path.getctime(folder)
    except OSError:
        return None
    return age if 0.0 <= age <= LONGEST_PLAUSIBLE else None


def log_unpack() -> None:
    age = unpack_seconds()
    if age is not None:
        log.info("startup: unpacking and starting Python took %.2f s", age)
