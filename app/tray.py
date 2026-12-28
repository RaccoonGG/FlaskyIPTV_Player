"""System-tray support for "minimize to tray when closing (X)".

``TrayIcon`` is a thin wrapper around ``pystray`` (imported lazily, so a missing or broken install only
disables the feature instead of the app). ``CloseToTray`` holds the decision logic without any GUI code,
so it can be unit-tested: the window manager calls ``on_close()`` for the X button, the Quit button calls
``quit_now()`` (never hides to the tray), and the tray menu reports "open"/"exit" through ``handle_event()``
(marshalled to the Tk thread by the owner).
"""
import logging
import sys
import threading
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)


def _load_pystray():
    try:
        import pystray
        return pystray
    except Exception as error:  # ImportError, or a platform backend that cannot start
        log.warning("system tray unavailable: %s", error)
        return None


def _load_image(path: Path):
    from PIL import Image
    try:
        return Image.open(path).convert("RGBA")
    except Exception:
        log.warning("tray icon image %s could not be loaded; using a plain one", path)
        return Image.new("RGBA", (64, 64), (91, 127, 255, 255))


class TrayIcon:
    """The icon is shown only while the window is hidden and removed when it comes back."""

    def __init__(self, title: str, image_path: Path, on_open: Callable[[], None], on_exit: Callable[[], None],
                 open_label: str, exit_label: str, backend=None, image_loader=_load_image):
        self._title = title
        self._image_path = Path(image_path)
        self._on_open = on_open
        self._on_exit = on_exit
        self._open_label = open_label
        self._exit_label = exit_label
        self._backend = backend
        self._backend_loaded = backend is not None
        self._image_loader = image_loader
        self._icon = None
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        if not self._backend_loaded:
            self._backend = _load_pystray()
            self._backend_loaded = True
        return self._backend is not None

    @property
    def visible(self) -> bool:
        return self._icon is not None

    def show(self) -> bool:
        """Create and start the icon (idempotent). False when the tray cannot be used."""
        with self._lock:
            if self._icon is not None:
                return True
            if not self.available:
                return False
            backend = self._backend
            try:
                menu = backend.Menu(
                    # The default item runs on a left click / double click of the icon.
                    backend.MenuItem(self._open_label, lambda icon, item: self._on_open(), default=True),
                    backend.MenuItem(self._exit_label, lambda icon, item: self._on_exit()),
                )
                icon = backend.Icon("DotaChatTranslator", self._image_loader(self._image_path),
                                    self._title, menu)
                icon.run_detached()
            except Exception:
                log.exception("could not create the tray icon")
                return False
            self._icon = icon
            # Windows remembers "show this icon on the taskbar" per executable path; the path is logged so a
            # second entry in that list can be traced to a different location/spelling of the exe.
            log.info("tray icon shown for %s", sys.executable)
            return True

    def hide(self) -> None:
        with self._lock:
            icon, self._icon = self._icon, None
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                log.exception("could not remove the tray icon")

    def notify(self, message: str, title: str | None = None) -> None:
        icon = self._icon
        if icon is None:
            return
        try:
            icon.notify(message, title or self._title)
        except Exception:
            log.info("tray notification not shown")  # not every shell supports balloons


class CloseToTray:
    """Close-button policy: hide to the tray (when enabled and available) or really quit."""

    def __init__(self, cfg: dict, tray, *, hide_window: Callable[[], None], show_window: Callable[[], None],
                 quit_app: Callable[[], None], save_cfg: Callable[[], None], hint_text: str):
        self._cfg = cfg
        self._tray = tray
        self._hide_window = hide_window
        self._show_window = show_window
        self._quit_app = quit_app
        self._save_cfg = save_cfg
        self._hint = hint_text

    def on_close(self) -> str:
        """Returns "tray" when the window was hidden, "quit" when the app is exiting."""
        if self._cfg.get("minimize_to_tray_on_close", True) and self._tray.show():
            self._hide_window()
            if not self._cfg.get("tray_hint_shown", False):
                self._tray.notify(self._hint)
                self._cfg["tray_hint_shown"] = True
                self._save_cfg()
            return "tray"
        self._quit_app()
        return "quit"

    def quit_now(self) -> str:
        """The Quit button: really exit, whatever "minimize to tray on close" says (no tray icon is left behind)."""
        self._tray.hide()
        self._quit_app()
        return "quit"

    def handle_event(self, action: str) -> None:
        if action == "open":
            self._tray.hide()
            self._show_window()
        elif action == "exit":
            self._tray.hide()
            self._quit_app()
