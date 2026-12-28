"""The frame of OUR OWN window, with plain ctypes: kept out of sight until the page is drawn, brought to the front, and
a title bar drawn by the page instead of Windows'.

Rules of this module (docs/SECURITY_BOUNDARIES.md):

* Only the HWND of our own window, as pywebview made it. Never a window of another program.
* No .NET objects. Setting a .NET property from a worker thread froze 2.0.0 (Python's lock was held while Windows
  waited for the window's thread). ctypes releases that lock for the length of a call.
* No hooks. The window subclass receives the messages of the one window it is installed on, and nothing else.
* Focus is never taken while Dota 2 is in front.
"""
import ctypes
import ctypes.wintypes as wt
import logging

from . import winkeys

log = logging.getLogger("dct.window")

user32 = ctypes.WinDLL("user32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
comctl32 = ctypes.WinDLL("comctl32")

DWMWA_CLOAK = 13
WM_NCDESTROY, WM_NCCALCSIZE, WM_NCLBUTTONDOWN, WM_SYSCOMMAND = 0x0082, 0x0083, 0x00A1, 0x0112
WM_START_DRAG = 0x8000 + 0x51                      # WM_APP + n: our private message to our window
HTCAPTION, HTTOP, HTTOPLEFT, HTTOPRIGHT = 2, 12, 13, 14
RESIZE_EDGES = {"top": HTTOP, "topleft": HTTOPLEFT, "topright": HTTOPRIGHT}   # the other edges stay Windows' own
SC_MINIMIZE, SC_MAXIMIZE, SC_CLOSE, SC_RESTORE = 0xF020, 0xF030, 0xF060, 0xF120
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x0001, 0x0002, 0x0004, 0x0010, 0x0020
HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
SM_SWAPBUTTON, SM_CYSIZEFRAME, SM_CXPADDEDBORDER = 23, 33, 92
VK_LBUTTON, VK_RBUTTON = 0x01, 0x02
SUBCLASS_ID = 0x44435446


class NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [("rgrc", wt.RECT * 3), ("lppos", ctypes.c_void_p)]


SUBCLASSPROC = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(
    wt.LPARAM, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, ctypes.c_size_t, ctypes.c_size_t)


def _prototypes() -> None:
    """Argument types, so that 64-bit handles and pointers are never cut to 32 bits."""
    user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
    user32.IsWindowVisible.argtypes = [wt.HWND]
    user32.IsZoomed.argtypes = [wt.HWND]
    user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.SendMessageW.restype = wt.LPARAM
    user32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = wt.SHORT
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    dwmapi.DwmSetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
    dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long


_prototypes()


# ----- out of sight, and in front
def cloak(hwnd: int, on: bool) -> bool:
    """Hides our window from the screen (or shows it again) without telling it: it goes on loading and drawing
    its page. False when Windows would not do it; the window is then simply visible."""
    if not hwnd:
        return False
    try:
        value = wt.BOOL(1 if on else 0)
        return dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_CLOAK, ctypes.byref(value), ctypes.sizeof(value)) == 0
    except (AttributeError, OSError, ctypes.ArgumentError):
        log.warning("could not %s the window", "cloak" if on else "uncloak", exc_info=True)
        return False


def bring_to_front(hwnd: int) -> bool:
    """Puts our window above the others and gives it the keyboard. True when it has the focus."""
    if not hwnd or not user32.IsWindowVisible(hwnd) or winkeys.is_dota_foreground():
        return False
    user32.PeekMessageW(ctypes.byref(wt.MSG()), None, 0, 0, 0)   # a new thread needs a message queue to attach input
    flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)       # above everything ...
    user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)     # ... without staying there
    return winkeys.focus_window(hwnd)


# ----- the title bar drawn by the page
def frame_thickness(hwnd: int) -> int:
    """The height of Windows' sizing border at this window's scale: how far a maximised window reaches off the screen."""
    get_dpi = getattr(user32, "GetDpiForWindow", None)               # Windows 10 1607 and later
    for_dpi = getattr(user32, "GetSystemMetricsForDpi", None)
    if get_dpi is not None and for_dpi is not None:
        dpi = get_dpi(hwnd)
        if dpi:
            return for_dpi(SM_CYSIZEFRAME, dpi) + for_dpi(SM_CXPADDEDBORDER, dpi)
    return user32.GetSystemMetrics(SM_CYSIZEFRAME) + user32.GetSystemMetrics(SM_CXPADDEDBORDER)


def _client_to_top(hwnd, msg, wparam, lparam):
    """WM_NCCALCSIZE: let Windows lay the frame out as usual (left, right and bottom borders), then take the title
    bar back into the page."""
    rect = NCCALCSIZE_PARAMS.from_address(lparam).rgrc[0]
    top = rect.top
    result = comctl32.DefSubclassProc(hwnd, msg, wparam, lparam)
    if result == 0:
        rect.top = top + (frame_thickness(hwnd) if user32.IsZoomed(hwnd) else 0)
    return result


def _start_drag(hwnd: int, hit: int) -> None:
    """On the window's own thread: hand the pressed mouse button to Windows' move/resize loop."""
    if hit != HTCAPTION and (hit not in RESIZE_EDGES.values() or user32.IsZoomed(hwnd)):
        return
    button = VK_RBUTTON if user32.GetSystemMetrics(SM_SWAPBUTTON) else VK_LBUTTON
    if not user32.GetAsyncKeyState(button) & 0x8000:
        return              # already released: a move loop started now would stick to the pointer
    point = wt.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    user32.ReleaseCapture()
    user32.SendMessageW(hwnd, WM_NCLBUTTONDOWN, hit, ((point.y & 0xFFFF) << 16) | (point.x & 0xFFFF))


def _window_proc(hwnd, msg, wparam, lparam, _subclass_id, _data):
    try:
        if msg == WM_NCCALCSIZE and wparam:
            return _client_to_top(hwnd, msg, wparam, lparam)
        if msg == WM_START_DRAG:
            _start_drag(hwnd, int(wparam))
            return 0
        if msg == WM_NCDESTROY:
            comctl32.RemoveWindowSubclass(hwnd, _PROC, SUBCLASS_ID)
    except Exception:
        log.exception("window message %#x", msg)
    return comctl32.DefSubclassProc(hwnd, msg, wparam, lparam)


_PROC = SUBCLASSPROC(_window_proc)          # one for the life of the program: Windows keeps its address


def install(hwnd: int) -> bool:
    """Removes Windows' title bar from our window. Must be called on the window's own thread. False leaves the
    window as it was."""
    if not hwnd:
        return False
    try:
        comctl32.DefSubclassProc.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        comctl32.DefSubclassProc.restype = wt.LPARAM
        comctl32.SetWindowSubclass.argtypes = [wt.HWND, SUBCLASSPROC, ctypes.c_size_t, ctypes.c_size_t]
        comctl32.RemoveWindowSubclass.argtypes = [wt.HWND, SUBCLASSPROC, ctypes.c_size_t]
        if not comctl32.SetWindowSubclass(hwnd, _PROC, SUBCLASS_ID, 0):
            log.warning("could not take over the window frame: keeping the Windows title bar")
            return False
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
        return True
    except (AttributeError, OSError, ctypes.ArgumentError):
        log.warning("could not take over the window frame: keeping the Windows title bar", exc_info=True)
        return False


def command(hwnd: int, op: str, edge: str = "") -> bool:
    """What a button or a drag on the page's title bar asks for. Safe from any thread: the request is only posted to
    the window. Close goes the same way as Windows' own X, so "minimize to tray" still applies."""
    if not hwnd:
        return False
    if op == "minimize":
        message = (WM_SYSCOMMAND, SC_MINIMIZE)
    elif op == "maximize":
        message = (WM_SYSCOMMAND, SC_RESTORE if user32.IsZoomed(hwnd) else SC_MAXIMIZE)
    elif op == "close":
        message = (WM_SYSCOMMAND, SC_CLOSE)
    elif op == "drag":
        message = (WM_START_DRAG, HTCAPTION)
    elif op == "resize" and edge in RESIZE_EDGES:
        message = (WM_START_DRAG, RESIZE_EDGES[edge])
    else:
        return False
    return bool(user32.PostMessageW(hwnd, message[0], message[1], 0))
