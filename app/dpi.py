"""Enable per-monitor DPI awareness before Tk creates any windows.

This only configures the application's own Windows window-coordinate behavior.
It does not inspect, open, or modify any game process.
"""
from __future__ import annotations

import ctypes
import logging
import os

log = logging.getLogger(__name__)
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)


def configure_dpi_awareness() -> bool:
    """Prefer Per-Monitor V2, then fall back for older supported Windows builds."""
    if os.name != "nt":
        return False

    try:
        user32 = ctypes.windll.user32
    except (AttributeError, OSError):
        return False

    setter = getattr(user32, "SetProcessDpiAwarenessContext", None)
    if setter is not None:
        try:
            if setter(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2):
                return True
            # An executable manifest may have declared DPI awareness already.
            # In that case Windows rejects changing the process context again.
            get_context = getattr(user32, "GetThreadDpiAwarenessContext", None)
            get_awareness = getattr(user32, "GetAwarenessFromDpiAwarenessContext", None)
            if get_context is not None and get_awareness is not None:
                context = get_context()
                if int(get_awareness(context)) == 2:  # DPI_AWARENESS_PER_MONITOR_AWARE
                    return True
        except Exception:
            log.debug("Per-Monitor V2 DPI setup was unavailable", exc_info=True)

    try:
        shcore = ctypes.windll.shcore
        # PROCESS_PER_MONITOR_DPI_AWARE = 2
        result = shcore.SetProcessDpiAwareness(2)
        if int(result) == 0:
            return True
        # E_ACCESSDENIED commonly means awareness was already fixed by manifest.
        if int(result) & 0xFFFFFFFF == 0x80070005:
            return True
    except Exception:
        log.debug("Shcore DPI setup was unavailable", exc_info=True)

    try:
        # Last-resort system-DPI-aware fallback for older Windows versions.
        return bool(user32.SetProcessDPIAware())
    except Exception:
        log.warning("Could not configure Windows DPI awareness", exc_info=True)
        return False
