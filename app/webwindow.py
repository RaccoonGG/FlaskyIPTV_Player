"""The program's window: the page in app/webui, shown by Microsoft Edge WebView2 (through pywebview).

``run`` owns the whole life of the program: the Tk side (overlay, typing box) on a thread of its own, the window on the
main thread. The page is a local file with no server, and without WebView2 the window is not opened at all: pywebview
would otherwise fall back to the old Internet Explorer engine."""
import gc
import logging
import os
import threading
import webbrowser
from urllib.parse import quote

from . import APP_NAME, __version__
from . import config as cfgmod
from . import startup, winframe
from .i18n import t
from .program import Program
from .uithread import TkRunner

log = logging.getLogger("dct.window")

WEBVIEW2_PAGE = "https://developer.microsoft.com/microsoft-edge/webview2/"
RENDERER = "edgechromium"
SIZE, MIN_SIZE = (1180, 780), (920, 600)
BACKGROUND = "#100f0f"       # shown until the page has painted
REVEAL_TIMEOUT = 8.0         # the window is shown by then even if the page never says it is drawn
PENDING_FRAME = "titlebar.pending"   # exists from taking over the title bar until the page is drawn


def page_url(index) -> str:
    """The ``file:`` address of an absolute path to the page, built from the path as typed (not ``resolve()``d: on a mapped
    or substituted drive that would turn D:\\... into a path the web view cannot open). ``#app`` tells the page it runs
    inside the window and has to wait for the Python object."""
    path = os.fspath(index).replace("\\", "/")
    if path.startswith("//"):                 # \\server\share\... -> file://server/share/...
        return "file:" + quote(path, safe="/:") + "#app"
    return "file://" + quote(path if path.startswith("/") else "/" + path, safe="/:") + "#app"


class TkThread:
    """Creates Tk, builds the program on it and serves it until ``stop``."""

    def __init__(self, program, *, make_root=None, show_error=None):
        self.program = program
        self.runner: TkRunner | None = None
        self.error: BaseException | None = None
        self.ready = threading.Event()
        self._make_root = make_root or _make_root
        self._show_error = show_error or _show_error
        self._thread = threading.Thread(target=self._run, name="tk", daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        root = None
        try:
            root = self._make_root()
            runner = TkRunner(root)
            try:
                self.program.start(runner)
            except OSError as ex:
                log.error("could not start: %s", ex)
                self.error = ex
                self._show_error(root, t("err_port", port=self.program.cfg.get("gsi_port")))
            except Exception as ex:
                log.exception("could not start")
                self.error = ex
                self._show_error(root, t("err_window", err=ex, path=cfgmod.LOG_PATH))
            if self.error is None:
                self.runner = runner
                startup.mark("engine ready")
            else:
                runner.close()             # nothing will serve it: a later call must fail at once, not time out
        except BaseException as ex:        # no Tk at all
            log.exception("could not start the Tk side")
            self.error = ex
        finally:
            self.ready.set()
        if root is None:
            return
        try:
            if self.error is None:
                root.mainloop()
        finally:
            if self.runner is not None:
                self.runner.close()
            # Every Tk object must be freed on this thread: one freed elsewhere makes Tcl abort the process.
            self.program.release()
            try:
                root.destroy()
            except Exception:
                log.debug("Tk was already gone", exc_info=True)
            if self.runner is not None:
                self.runner.root = None
            root = runner = None
            gc.collect()

    def stop(self, timeout: float = 10.0):
        if self.runner is not None:
            root = self.runner.root
            if root is not None:
                self.runner.post(root.quit)
            root = None
        self._thread.join(timeout)


def _make_root():
    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    root.report_callback_exception = lambda *exc: log.error("error in a Tk callback", exc_info=exc)
    return root


def _show_error(root, text: str):
    from tkinter import messagebox
    messagebox.showerror(APP_NAME, text, parent=root)


def _ask_webview2(root):
    from tkinter import messagebox
    if messagebox.askyesno(APP_NAME, t("err_webview2"), parent=root):
        webbrowser.open(WEBVIEW2_PAGE)


def load_webview():
    """(pywebview, the engine it would draw with). Imports the .NET runtime, so it takes a moment."""
    import webview
    from webview.guilib import initialize
    return webview, getattr(initialize(RENDERER), "renderer", None)


class TitleBarGuard:
    """A way back from our own title bar: the marker file is written before the window frame is changed and removed
    once the page is drawn (or the window is closed). If it is still there at the next start, that start used the
    frame and never got that far, so the Windows title bar is used instead."""

    def __init__(self, path):
        self.path = path

    def unfinished(self) -> bool:
        try:
            return self.path.exists()
        except OSError:
            return False

    def begin(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(__version__, encoding="utf-8")
        except OSError:
            log.warning("could not write %s", self.path, exc_info=True)

    def done(self):
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            log.warning("could not remove %s", self.path, exc_info=True)


def _spawn(fn, name: str):
    threading.Thread(target=fn, name=name, daemon=True).start()


class MainWindow:
    """What the program does to its window. Events arrive from pywebview; the calls come from the Tk thread and from
    the page's worker threads.

    The window is cloaked before it is first shown and uncloaked when the page says it has drawn itself, so the
    start is not a black box, then a background, then the program."""

    def __init__(self, window, webview, *, own_title_bar=False, guard=None, on_maximize=None, frame=winframe,
                 timer=threading.Timer, spawn=_spawn):
        self.window = window
        self.webview = webview
        self.shown = threading.Event()
        self.hwnd = 0
        self.framed = False                     # our title bar is in place (the page draws it then)
        self.stuck = False                      # the page never said it was drawn: our bar may not be on screen
        self._own_title_bar = own_title_bar
        self._guard = guard
        self._on_maximize = on_maximize
        self._frame, self._make_timer, self._spawn = frame, timer, spawn
        self._minimized = self._maximized = False
        self._cloaked = self._revealed = False
        self._timer = None
        self._lock = threading.Lock()

    def attach(self, on_closing):
        events = self.window.events
        events.closing += on_closing
        events.before_show += self.on_before_show
        events.shown += self.on_shown
        events.before_load += self.on_before_load
        events.loaded += self.on_loaded
        events.minimized += self.on_minimized
        events.maximized += self.on_maximized
        events.restored += self.on_restored

    # ----- events
    def on_before_show(self):
        # pywebview runs this on the window's own thread, after the form exists and before it is shown: the one
        # place where reading its handle and subclassing it are both safe.
        try:
            self.hwnd = int(self.window.native.Handle.ToInt64())
        except Exception:
            log.warning("no window handle: the window is shown as it is", exc_info=True)
            return
        if self._own_title_bar:
            if self._guard is not None:
                self._guard.begin()
            self.framed = self._frame.install(self.hwnd)
            if not self.framed and self._guard is not None:
                self._guard.done()
        self._cloaked = self._frame.cloak(self.hwnd, True)

    def on_before_load(self):
        # pywebview fires this after WebView2 navigation completes and before it injects the JS bridge.
        # Keep this separate from ``loaded`` so app.log can distinguish navigation from bridge injection.
        startup.mark("page navigation completed")

    def on_loaded(self):
        startup.mark("page loaded")

    def on_shown(self):
        # A worker thread. Only plain Win32 calls from here (app/winframe.py), never a .NET property: see 2.0.1.
        startup.mark("window shown")
        self.shown.set()
        with self._lock:
            revealed = self._revealed
            if not revealed and self._cloaked:
                self._timer = self._make_timer(REVEAL_TIMEOUT, self._reveal_late)
                self._timer.daemon = True
                self._timer.start()
                return
        if revealed:                            # the page was quicker than this event
            self._frame.bring_to_front(self.hwnd)
        else:                                   # not cloaked: already visible, only the focus is left to do
            self.reveal()

    def on_minimized(self):
        self._minimized = True

    def on_maximized(self):
        self._minimized, self._maximized = False, True
        self._tell_maximized()

    def on_restored(self):
        self._minimized = self._maximized = False
        self._tell_maximized()

    def _tell_maximized(self):
        if self.framed and self._on_maximize is not None:
            self._on_maximize(self._maximized)

    def _reveal_late(self):
        with self._lock:
            if self._revealed:
                return
            self.stuck = True
        log.warning("the page did not report being drawn within %.0f s: showing the window anyway", REVEAL_TIMEOUT)
        self.reveal()

    # ----- calls
    def page_ready(self):
        """The page has drawn itself: show it."""
        self.stuck = False
        if self._guard is not None:
            self._guard.done()
        self.reveal()

    def reveal(self) -> bool:
        """Uncloaks the window and gives it the focus, once. True when this call was the one that did it."""
        with self._lock:
            if self._revealed:
                return False
            self._revealed = True
            timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()
        was_cloaked = self._cloaked
        if was_cloaked:
            self._cloaked = not self._frame.cloak(self.hwnd, False)
        if self.shown.is_set():
            self._frame.bring_to_front(self.hwnd)
        if was_cloaked:
            startup.mark("window revealed")
        return True

    def info(self) -> dict:
        return {"custom_titlebar": self.framed, "maximized": self._maximized}

    def command(self, op: str, edge: str = "") -> bool:
        """A button or drag of the page's title bar."""
        return bool(self.framed and self._frame.command(self.hwnd, op, edge))

    def show_front(self):
        if not self.shown.is_set():
            return                  # still opening: it comes to the front when it appears
        try:
            self.window.show()
            if self._minimized:
                maximized = self._maximized
                self.window.restore()
                if maximized:
                    self.window.maximize()
        except Exception:
            log.warning("could not show the window", exc_info=True)
            return
        # On a thread of its own: the callers are the Tk thread and the tray, which must not wait for Windows.
        self._spawn(lambda: self.reveal() or self._frame.bring_to_front(self.hwnd), "dct-front")

    def hide(self):
        try:
            self.window.hide()
        except Exception:
            log.warning("could not hide the window", exc_info=True)

    def destroy(self):
        try:
            self.window.destroy()
        except Exception:
            log.warning("could not close the window", exc_info=True)

    def _dialog(self, kind, **kw) -> str | None:
        found = self.window.create_file_dialog(kind, **kw)
        if not found:
            return None
        return found if isinstance(found, str) else str(found[0])

    def pick_folder(self) -> str | None:
        return self._dialog(self.webview.FileDialog.FOLDER)

    def save_path(self, name: str) -> str | None:
        return self._dialog(self.webview.FileDialog.SAVE, save_filename=name, file_types=("CSV (*.csv)",))


def _own_title_bar(program, guard) -> bool:
    """Whether to draw the title bar ourselves this time."""
    webui = (getattr(program, "cfg", None) or {}).get("webui") or {}
    if webui.get("native_titlebar"):
        return False
    if not guard.unfinished():
        return True
    log.warning("the last start with our own title bar did not get to a drawn page: using the Windows title bar "
                "(Settings > General to try again)")
    try:
        program.runner.call(program.engine.set, "webui.native_titlebar", True)     # settings change on the Tk thread
        guard.done()
    except Exception:
        log.warning("could not save the title bar setting", exc_info=True)
    return False


def show_window(program, webview, *, index=None, marker=None):
    """Opens the window and returns when it has been closed."""
    index = index or os.path.abspath(cfgmod.resource_path("app/webui/index.html"))
    if not os.path.isfile(index):
        raise FileNotFoundError(index)
    window = webview.create_window(f"{APP_NAME}  v{__version__}", url=page_url(index), js_api=program.api,
                                   width=SIZE[0], height=SIZE[1], min_size=MIN_SIZE, background_color=BACKGROUND)
    guard = TitleBarGuard(marker or cfgmod.APP_DIR / PENDING_FRAME)
    main = MainWindow(window, webview, own_title_bar=_own_title_bar(program, guard), guard=guard,
                      on_maximize=lambda on: program.page.put(("page", {"window_maximized": on})))
    main.attach(program.closing)
    program.window = main
    # A profile that is kept makes every later start faster than a temporary one.
    webview.start(gui=RENDERER, debug=False, private_mode=False, storage_path=str(cfgmod.APP_DIR / "webview"))
    if not main.stuck:      # closed normally. If the page never drew, the next start uses the Windows title bar
        guard.done()


def run(cfg: dict, guard, *, program=None, tk_thread=None, loader=load_webview) -> int:
    """The whole program; the exit code."""
    program = program or Program(cfg, guard=guard)
    tk_thread = tk_thread or TkThread(program)
    tk_thread.start()
    webview, renderer, problem = None, None, None
    try:
        webview, renderer = loader()              # while the engine starts on the other thread
        startup.mark("window library loaded")
    except Exception as ex:
        log.exception("could not load the window library")
        problem = ex
    tk_thread.ready.wait()
    try:
        if tk_thread.error is not None:
            return 1                              # already told
        runner = tk_thread.runner
        if problem is None and renderer != RENDERER:
            log.error("Microsoft Edge WebView2 is not available (renderer: %s)", renderer)
            runner.call(_ask_webview2, runner.root, timeout=None)
            return 1
        if problem is None:
            try:
                guard.listen(lambda: program.engine.events.put(("tray", "open")))
                show_window(program, webview)
                return 0
            except Exception as ex:
                log.exception("the window failed")
                problem = ex
        runner.call(_show_error, runner.root, t("err_window", err=problem, path=cfgmod.LOG_PATH), timeout=None)
        return 1
    finally:
        program.shutdown()
        tk_thread.stop()
