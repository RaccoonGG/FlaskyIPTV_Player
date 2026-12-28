"""Global hotkeys via RegisterHotKey and explicit key events via keybd_event.

There is NO keyboard hook: Windows only notifies the app when the registered combination is pressed;
all other keys (Alt, Shift, abilities...) never pass through the app and reach the game untouched.
(The 'keyboard' library used before intercepted ALL keys and left Alt stuck.)

The combinations are held only while Dota 2 is the foreground window, so Ctrl+Enter keeps working in every
other program. Focus is noticed by asking for the foreground window a few times a second (no WinEvent or
any other hook). Applying new hotkeys still tries them once even when Dota is not in front, so a
combination another program already uses is reported at once.
"""
import ctypes
import ctypes.wintypes as wt
import logging
import threading
import time
from typing import Callable

log = logging.getLogger(__name__)
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WM_HOTKEY, WM_QUIT, WM_APP = 0x0312, 0x0012, 0x8000
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
VK_SHIFT, VK_CONTROL, VK_MENU, VK_RETURN, VK_LWIN, VK_RWIN = 0x10, 0x11, 0x12, 0x0D, 0x5B, 0x5C
KEYEVENTF_KEYUP = 0x2

_MODS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "win": MOD_WIN}
_NAMED = {"enter": 0x0D, "return": 0x0D, "space": 0x20, "tab": 0x09, "insert": 0x2D, "home": 0x24, "end": 0x23,
          "pageup": 0x21, "pagedown": 0x22, "pause": 0x13, **{f"f{i}": 0x6F + i for i in range(1, 25)}}


def parse(hotkey: str) -> tuple[int, int]:
    """'ctrl+shift+enter' → (MOD_CONTROL|MOD_SHIFT, VK_RETURN). ValueError if it cannot be parsed."""
    parts = [p for p in hotkey.lower().replace(" ", "").split("+") if p]
    if not parts:
        raise ValueError("empty hotkey")
    *mods, key = parts
    flags = 0
    for m in mods:
        if m not in _MODS:
            raise ValueError(f"unknown modifier: {m}")
        flags |= _MODS[m]
    if key in _NAMED:
        vk = _NAMED[key]
    elif len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    else:
        raise ValueError(f"unknown key: {key}")
    return flags, vk


_APPLY, _FOCUS = 1, 2                  # wParam of our WM_APP: new hotkeys / Dota gained or lost focus
FOCUS_POLL_SECONDS = 0.2


class GlobalHotkeys:
    """Registers hotkeys with RegisterHotKey on its own thread with its message loop."""

    def __init__(self):
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._applied = threading.Event()   # set once the hotkey thread has tried the latest set
        self._armed = False                 # the hotkey thread's view: Dota is in front, keys are wanted
        self._tid = 0
        self._wanted: dict[int, tuple[int, int]] = {}
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._lock = threading.Lock()
        self._set_lock = threading.Lock()   # ``set`` can be called from several threads: one hotkey thread only
        self.failed: list[str] = []  # hotkeys Windows refused to register (already used by another program)
        self._names: dict[int, str] = {}

    def set(self, hotkeys: dict[str, tuple[str, Callable[[], None]]]) -> list[str]:
        """{name: ('ctrl+enter', callback)}. Replaces the hotkeys; returns those Windows refused."""
        with self._set_lock:
            return self._set(hotkeys)

    def _set(self, hotkeys: dict) -> list[str]:
        wanted, callbacks, names = {}, {}, {}
        for i, (name, (combo, cb)) in enumerate(hotkeys.items(), start=1):
            try:
                wanted[i] = parse(combo)
                callbacks[i], names[i] = cb, f"{name} ({combo})"
            except ValueError as e:
                log.warning("invalid hotkey %s: %s", combo, e)
        with self._lock:
            self._wanted, self._callbacks, self._names = wanted, callbacks, names
        if self._thread is None:
            if not wanted:                       # nothing to hold: start no thread for it
                self.failed = []
                return []
            ready = threading.Event()
            self._stop = stop = threading.Event()
            self._thread = threading.Thread(target=self._loop, args=(ready,), name="hotkeys", daemon=True)
            self._thread.start()
            ready.wait(3)
            threading.Thread(target=self._watch_focus, args=(stop,), name="hotkeys-focus", daemon=True).start()
        else:
            self._applied.clear()
            if user32.PostThreadMessageW(self._tid, WM_APP, _APPLY, 0):   # register on its own thread
                self._applied.wait(2)
        return list(self.failed)

    def stop(self):
        with self._set_lock:
            self._stop.set()
            if self._tid:
                user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            self._thread = None

    def _should_hold(self) -> bool:
        with self._lock:
            wanted = bool(self._wanted)
        return wanted and is_dota_foreground()

    def _watch_focus(self, stop: threading.Event):
        """Tells the hotkey thread when what it should be doing changes (level, not edge: nothing is missed)."""
        while not stop.wait(FOCUS_POLL_SECONDS):
            try:
                if self._should_hold() != self._armed and not stop.is_set():
                    user32.PostThreadMessageW(self._tid, WM_APP, _FOCUS, 0)
            except Exception:
                log.exception("hotkey focus check failed")

    def _release(self, registered: set):
        for hid in list(registered):
            user32.UnregisterHotKey(None, hid)
        registered.clear()

    def _register_all(self, registered: set):
        self._release(registered)
        with self._lock:
            wanted, names = dict(self._wanted), dict(self._names)
        failed = []
        for hid, (mods, vk) in wanted.items():
            if user32.RegisterHotKey(None, hid, mods | MOD_NOREPEAT, vk):
                registered.add(hid)
            else:
                failed.append(names[hid])
        for name in failed:
            if name not in self.failed:          # once, not at every return to the game
                log.warning("Windows refused to register the hotkey %s (is another program using it?)", name)
        self.failed = failed

    def _apply(self, registered: set):
        """New hotkeys: try them all (reports conflicts wherever the user is), keep them only for Dota."""
        hold = self._should_hold()
        self._register_all(registered)
        if not hold:
            self._release(registered)
        self._armed = hold

    def _refocus(self, registered: set):
        hold = self._should_hold()
        if hold == self._armed:
            return
        if hold:
            self._register_all(registered)
        else:
            self._release(registered)
        self._armed = hold

    def _loop(self, ready: threading.Event):
        self._tid = kernel32.GetCurrentThreadId()
        registered: set = set()
        msg = wt.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # creates the thread's message queue
        self._apply(registered)
        ready.set()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                if not is_dota_foreground():                   # focus moved since the key was queued
                    self._refocus(registered)
                    continue
                with self._lock:
                    cb = self._callbacks.get(msg.wParam)
                if cb:
                    try:
                        cb()
                    except Exception:
                        log.exception("error in a hotkey")
            elif msg.message == WM_APP:
                if msg.wParam == _APPLY:
                    self._apply(registered)
                    self._applied.set()
                else:
                    self._refocus(registered)
        self._release(registered)


# ---------------- sending keys (only when you send a message) ----------------
def _down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def wait_modifiers_released(timeout: float = 2.0) -> bool:
    """Wait for Ctrl/Shift/Alt/Win to be released; report timeout explicitly."""
    t0 = time.monotonic()
    modifiers = (VK_CONTROL, VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN)
    while time.monotonic() - t0 < timeout and any(_down(v) for v in modifiers):
        time.sleep(0.02)
    return not any(_down(v) for v in modifiers)


def tap(*vks: int):
    """Presses and releases a combination (tap(VK_CONTROL, ord('V')))."""
    for vk in vks:
        user32.keybd_event(vk, user32.MapVirtualKeyW(vk, 0), 0, 0)
        time.sleep(0.01)
    for vk in reversed(vks):
        user32.keybd_event(vk, user32.MapVirtualKeyW(vk, 0), KEYEVENTF_KEYUP, 0)
        time.sleep(0.01)


def focus_window(hwnd: int) -> bool:
    """Brings a window to the front and confirms that Windows gave it focus."""
    if not hwnd:
        return False
    fg = user32.GetForegroundWindow()
    fg_tid = user32.GetWindowThreadProcessId(fg, None)
    my_tid = kernel32.GetCurrentThreadId()
    attached = fg_tid and fg_tid != my_tid and user32.AttachThreadInput(my_tid, fg_tid, True)
    try:
        user32.ShowWindow(hwnd, 5)  # SW_SHOW
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
        time.sleep(0.05)
        return user32.GetForegroundWindow() == hwnd
    finally:
        if attached:
            user32.AttachThreadInput(my_tid, fg_tid, False)


SM_SHUTTINGDOWN = 0x2000


def session_ending() -> bool:
    """True while Windows is shutting down or signing the user out."""
    return bool(user32.GetSystemMetrics(SM_SHUTTINGDOWN))


def dota_hwnd() -> int:
    return user32.FindWindowW(None, "Dota 2") or 0


def is_dota_foreground(hwnd: int | None = None) -> bool:
    """True only when the foreground window is Dota 2 (optionally this exact HWND)."""
    fg = user32.GetForegroundWindow()
    if not fg or (hwnd and fg != hwnd):
        return False
    title = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(fg, title, len(title))
    return title.value.strip().lower() == "dota 2"        # exactly: not a browser tab about Dota 2


def send_to_dota_chat(all_chat: bool, hwnd: int, press_enter: bool = True) -> bool:
    """Paste into Dota only while its exact window is foreground; never steal focus to send."""
    if not hwnd or not is_dota_foreground(hwnd):
        log.warning("not sending translated chat: Dota 2 is not the foreground window")
        return False
    if not wait_modifiers_released(timeout=1.5) or not is_dota_foreground(hwnd):
        log.warning("not sending translated chat: modifiers held or Dota lost focus")
        return False

    # The compose box returns focus to Dota before translation starts. Do not
    # call focus_window here: during a slow translation the user may have
    # deliberately Alt-Tabbed to another app.
    if all_chat:
        tap(VK_SHIFT, VK_RETURN)
    else:
        tap(VK_RETURN)
    time.sleep(0.18)
    if not is_dota_foreground(hwnd):
        log.warning("not pasting translated chat: Dota lost focus")
        return False
    tap(VK_CONTROL, ord("V"))
    if press_enter:
        time.sleep(0.12)
        if not is_dota_foreground(hwnd):
            log.warning("not sending translated chat: Dota lost focus before Enter")
            return False
        tap(VK_RETURN)
    return True


hotkeys = GlobalHotkeys()
