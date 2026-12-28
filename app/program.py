"""The program behind the window: the engine, the typing box, the hotkeys, the tray, updates, and the things only
the program (never the web page) may do. It is also the ``host`` of app/uiapi.py.

Threads: ``start``, ``_tick`` and everything that touches Tk run on the Tk thread (app/uithread.py); the host
functions are called from the web view's worker threads; ``closing`` from the window's own thread."""
import collections
import gc
import logging
import os
import queue
import threading
import time
import webbrowser

from . import APP_NAME, __version__
from . import config as cfgmod
from . import updater, winkeys
from .core import Engine, effective_compose_mode
from .i18n import set_lang, t
from .tray import CloseToTray, TrayIcon
from .uiapi import EngineBackend, UiApi

log = logging.getLogger(__name__)

EVENTS_PER_TICK = 200
PAGE_BACKLOG = 2000            # lines kept for a page that is not asking (hidden window); the oldest go first
HERO_ART_DELAY_MS = 8000       # fetch missing hero pictures a while after start-up, not during it
UPDATE_CHECK_DELAY_MS = 2500
CLIPBOARD_SETTLE_SECONDS = 0.4  # Dota reads the clipboard when Ctrl+V is processed


class PageQueue:
    """What is waiting for the page: the newest ``size`` items."""

    def __init__(self, size: int = PAGE_BACKLOG):
        self._items: collections.deque = collections.deque(maxlen=size)

    def put(self, item):
        self._items.append(item)

    def get_nowait(self):
        try:
            return self._items.popleft()
        except IndexError:
            raise queue.Empty from None


def _spawn(fn, name: str):
    threading.Thread(target=fn, name=name, daemon=True).start()


def _compose_box(root, engine):
    from .composebox import ComposeBox
    return ComposeBox(root, engine)


def _calibrator(root, engine):
    from .calibrator import PortraitCalibrator
    return PortraitCalibrator(root, engine)


class Program:
    def __init__(self, cfg: dict, *, engine_factory=Engine, tray_factory=TrayIcon, box_factory=_compose_box,
                 calibrator_factory=_calibrator, guard=None, spawn=_spawn, sleep=time.sleep):
        self.cfg = cfg
        self.guard = guard                  # single instance; released before an update is installed
        self.window = None                  # app/webwindow.py, once it exists
        self.page = PageQueue()
        self.engine = self.runner = self.backend = self.api = None
        self.box = self.calibrator = self.tray = self.close_policy = None
        self.quitting = threading.Event()
        self._engine_factory, self._tray_factory = engine_factory, tray_factory
        self._box_factory, self._calibrator_factory = box_factory, calibrator_factory
        self._spawn, self._sleep = spawn, sleep
        self._closing_thread = None
        self._engine_lock = threading.Lock()
        self._engine_down = False
        self._ui_closed = False
        self._update = None                 # the release last offered to the page
        self._update_lock = threading.Lock()
        self._downloading = False

    # ----- start and stop (Tk thread)
    def start(self, runner):
        """Builds everything but the window. ``OSError``: the GSI port is taken."""
        set_lang(self.cfg["ui_lang"])
        self.runner = runner
        root = runner.root
        self.engine = self._engine_factory(root, self.cfg)
        self.engine.start()
        self.box = self._box_factory(root, self.engine)
        events = self.engine.events
        self.tray = self._tray_factory(APP_NAME, cfgmod.resource_path("assets/icon.png"),
                                       on_open=lambda: events.put(("tray", "open")),
                                       on_exit=lambda: events.put(("tray", "exit")),
                                       open_label=t("tray_open"), exit_label=t("tray_exit"))
        self.close_policy = CloseToTray(self.cfg, self.tray, hide_window=self._hide_window,
                                        show_window=self.show_window, quit_app=self._quit_from_policy,
                                        save_cfg=lambda: cfgmod.save(self.cfg), hint_text=t("tray_hint"))
        self.backend = EngineBackend(self.engine, run_on_ui=runner.call, host=self, version=__version__,
                                     events=self.page)
        self.api = UiApi(self.backend)
        self.backend.start_hotkeys()
        updater.cleanup_old()
        root.after(HERO_ART_DELAY_MS, self.engine.sync_hero_art)
        if self.cfg.get("check_updates", True):
            root.after(UPDATE_CHECK_DELAY_MS, lambda: self._spawn(self._check_at_start, "update-check"))
        runner.start(self._tick)

    def shutdown(self):
        """After the window has closed (any thread). Safe to call twice.

        What the user can see goes first. The engine is then stopped on the calling thread: stopping the voice
        service may wait for a model that is still loading, far longer than a job for the Tk thread may take."""
        self.quitting.set()
        if self.runner is None:
            return
        try:
            self.runner.call(self._close_ui)
        except RuntimeError:
            pass                            # the Tk side never started or has already ended
        except Exception:
            log.exception("error while closing")
        try:
            self._free_for_successor()      # a new launch must not be turned away while voice is still letting go
            self._stop_engine()
        except Exception:
            log.exception("error while closing")

    def _close_ui(self):
        self._ui_closed = True
        winkeys.hotkeys.stop()
        if self.tray is not None:
            self.tray.hide()                # never leave a ghost icon behind
        for part in (self.calibrator, self.box):
            if part is not None:
                try:
                    part.destroy()
                except Exception:
                    log.debug("could not close a window", exc_info=True)
        self.calibrator = self.box = None
        gc.collect()                        # their Tk objects are freed here, on the Tk thread

    def _free_for_successor(self):
        """Gives up what only one instance can hold: the GSI port and the single-instance name."""
        gsi = getattr(self.engine, "gsi", None)
        if gsi is not None:
            gsi.stop()
        if self.guard is not None:
            self.guard.release()

    def _take_back(self):
        """Undoes ``_free_for_successor``: the successor did not start, so this instance carries on."""
        if self.guard is not None:
            self.guard.retake()
        try:
            self.engine.gsi.start()
        except Exception:
            log.exception("could not listen for the game again")

    def release(self):
        """Lets go of everything that holds a Tk object, so that it is freed on the Tk thread (the caller's)."""
        overlay = getattr(self.engine, "overlay", None)
        if overlay is not None:
            overlay.release()               # the engine keeps the object itself: late translations still call it
        self.box = self.calibrator = None

    def _stop_engine(self):
        with self._engine_lock:             # a second caller returns only when the first one has finished
            if self._engine_down or self.engine is None:
                return
            self._engine_down = True
            self.engine.shutdown()

    # ----- the event loop (Tk thread)
    def _tick(self):
        if self._ui_closed:
            return
        for _ in range(EVENTS_PER_TICK):
            try:
                kind, data = self.engine.events.get_nowait()
            except queue.Empty:
                return
            try:
                self._handle(kind, data)
            except Exception:
                log.exception("error handling a %s event", kind)

    def _handle(self, kind: str, data):
        if kind == "record":
            self.page.put(("record", data))
        elif kind == "compose_open":
            if self.box is not None:
                self.box.open(data)
        elif kind == "composed":
            self._composed(data)
        elif kind == "compose_send_result":
            self._sent(*data)
        elif kind == "tray":
            self.close_policy.handle_event(data)
        # "voice_status": the page asks for the status itself

    def _to_page(self, message: dict):
        self.page.put(("page", message))

    # ----- your own message
    def _composed(self, data):
        rec, mode = data
        # Typing into Dota needs the in-game box AND the "Write from the game" switch (checked again here: it may
        # have been turned off while the translation ran). Everything else only fills the clipboard.
        mode = effective_compose_mode(mode, bool(self.cfg.get("compose_enabled", True)))
        translated = rec.get("translated", "")
        lang = rec.get("tgt_lang") or ""
        if mode == "copy":
            ok = bool(translated) and self._set_clipboard(translated)
            self._to_page({"composed": True, "copy": True, "copied": ok, "translation": translated, "tgt": lang})
            return
        previous = self._get_clipboard()
        # From the in-game box: paste only if Dota is still there. Otherwise the translation stays on the
        # clipboard, so it can be pasted by hand instead of being typed into another program.
        hwnd = winkeys.dota_hwnd() if translated and self._set_clipboard(translated) else 0
        if not hwnd:
            self._to_page({"compose_result": "not_sent"})
            return
        autosend = bool(self.cfg.get("compose_autosend", True))

        def send():
            try:
                sent = winkeys.send_to_dota_chat(mode == "all", hwnd, press_enter=autosend)
            except Exception:
                log.exception("could not paste translated chat into Dota")
                sent = False
            if sent:
                self._sleep(CLIPBOARD_SETTLE_SECONDS)
            self.engine.events.put(("compose_send_result", (sent, previous, translated, rec, autosend)))
        self._spawn(send, "dota-chat-send")

    def _sent(self, sent, previous, translated, rec, submitted):
        if sent:
            self._restore_clipboard(previous, expected=translated)
            if submitted:          # Enter was pressed in Dota: only now is it a message of yours in the game
                self.engine.confirm_sent(rec)    # listed and drawn; a paste-only one waits for Dota to report it
        self._to_page({"compose_result": "sent" if sent else "not_sent"})

    def _get_clipboard(self) -> str | None:
        try:
            return self.runner.root.clipboard_get()
        except Exception:          # empty, or not text
            return None

    def _set_clipboard(self, text: str) -> bool:
        root = self.runner.root
        try:
            root.clipboard_clear()
            root.clipboard_append(text)
            root.update()          # ready even if a window loses the focus right away
            return True
        except Exception:
            log.warning("could not write to the clipboard", exc_info=True)
            return False

    def _restore_clipboard(self, previous: str | None, expected: str):
        """Puts the old plain text back, only if the clipboard still holds our translation."""
        root = self.runner.root
        try:
            if root.clipboard_get() != expected:
                return
            root.clipboard_clear()
            if previous is not None:
                root.clipboard_append(previous)
            root.update()
        except Exception:
            log.debug("could not restore the clipboard", exc_info=True)

    # ----- hotkeys
    def apply_hotkeys(self) -> list[str]:
        if not self.cfg.get("compose_enabled", True):
            return winkeys.hotkeys.set({})
        return winkeys.hotkeys.set({
            "team": (self.cfg.get("compose_hotkey_team", "ctrl+enter"), lambda: self._hotkey("team")),
            "all": (self.cfg.get("compose_hotkey_all", "ctrl+shift+enter"), lambda: self._hotkey("all")),
        })

    def _hotkey(self, mode: str):
        # The keys are only held while Dota is focused; checked again because focus may just have moved.
        if self.cfg.get("compose_enabled", True) and winkeys.is_dota_foreground():
            self.engine.events.put(("compose_open", mode))

    def parse_hotkey(self, text: str):
        return winkeys.parse(text)

    def dota_window_open(self) -> bool:
        return bool(winkeys.dota_hwnd())

    # ----- the window
    def show_window(self):
        if self.window is not None:
            self.window.show_front()

    def _hide_window(self):
        if self.window is not None:
            self.window.hide()

    def closing(self) -> bool:
        """The window is about to close (X button, or ``destroy``). False keeps it open (it went to the tray)."""
        if self.quitting.is_set() or winkeys.session_ending():   # never hold up a Windows shutdown or sign-out
            return True
        self._closing_thread = threading.get_ident()
        try:
            return self.close_policy.on_close() == "quit"
        except Exception:
            log.exception("error while closing the window")
            return True
        finally:
            self._closing_thread = None

    def _quit_from_policy(self):
        self.quitting.set()
        # Inside ``closing`` the window is already on its way out; destroying it there would re-enter.
        if self.window is not None and self._closing_thread != threading.get_ident():
            self.window.destroy()

    def quit_app(self):
        """The Quit button: really exit, whatever "minimize to tray on close" says."""
        self.runner.post(self.close_policy.quit_now)

    # ----- the page's title bar
    def window_info(self) -> dict:
        if self.window is None:
            return {"custom_titlebar": False, "maximized": False}
        return self.window.info()

    def window_command(self, op: str, edge: str = "") -> bool:
        return self.window is not None and self.window.command(op, edge)

    def page_ready(self) -> bool:
        if self.window is None:
            return False
        self.window.page_ready()
        return True

    # ----- things the page asks for
    def open_folder(self, which: str) -> bool:
        from .voice import engine as veng
        folder = {"data": cfgmod.APP_DIR, "voice": veng.VOICE_DIR, "art": cfgmod.HERO_ART_DIR}[which]
        try:
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(str(folder))
            return True
        except (OSError, AttributeError):
            log.warning("could not open the folder %s", folder, exc_info=True)
            return False

    def copy(self, text: str) -> bool:
        return bool(self.runner.call(self._set_clipboard, text))

    def open_url(self, url: str) -> bool:
        return isinstance(url, str) and url.startswith("https://") and bool(webbrowser.open(url))

    def pick_folder(self) -> str | None:
        return self.window.pick_folder() if self.window is not None else None

    def save_csv_path(self, name: str) -> str | None:
        return self.window.save_path(name) if self.window is not None else None

    def calibrate(self):
        self.runner.post(self._open_calibrator)

    def _open_calibrator(self):
        if self.calibrator is not None and self.calibrator.exists():
            self.calibrator.show()
        else:
            self.calibrator = self._calibrator_factory(self.runner.root, self.engine)

    # ----- updates
    @staticmethod
    def _offer(info) -> dict:
        return {"ok": True, "state": "available", "version": info.version, "notes": info.notes,
                "can_self_update": updater.can_self_update(info)}

    def _check_at_start(self):
        try:
            info = updater.check_latest()
        except Exception as ex:
            log.warning("could not check for updates: %s", ex)
            return
        if info is not None and info.version != self.cfg.get("skip_version"):
            self._update = info
            self._to_page({"update_available": self._offer(info)})

    def update_check(self, manual: bool) -> dict:
        try:
            info = updater.check_latest()
        except Exception as ex:
            log.warning("could not check for updates: %s", ex)
            return {"ok": False, "error": str(ex)}
        if info is None:
            return {"ok": True, "state": "latest"}
        self._update = info
        return self._offer(info)

    def update_skip(self, version: str):
        self.engine.set("skip_version", version)

    def update_install(self) -> dict:
        info = self._update
        if info is None:
            return {"ok": False}
        if not updater.can_self_update(info):
            webbrowser.open(info.page_url)
            if updater.is_frozen():
                return {"ok": True, "text": t("update_manual"), "dialog": True}
            return {"ok": True}
        with self._update_lock:
            if self._downloading:
                return {"ok": True}
            self._downloading = True
        self._spawn(lambda: self._download_and_install(info), "update-download")
        return {"ok": True}

    def _download_and_install(self, info):
        shown = [-1]

        def progress(fraction: float):
            percent = int(fraction * 100)
            if percent != shown[0]:
                shown[0] = percent
                self._to_page({"update_progress": percent})
        released = False
        try:
            path = updater.download(info, progress=progress)
            self._to_page({"update_restarting": True})
            self._sleep(0.5)                # let the page show it
            released = True
            self._free_for_successor()      # before the new version starts: it needs both
            updater.install_and_restart(path)
        except Exception as ex:
            log.exception("error installing the update")
            if released:
                self._take_back()
            self._to_page({"update_failed": str(ex)})
            webbrowser.open(info.page_url)
            self._downloading = False
            return
        self.quit_app()
