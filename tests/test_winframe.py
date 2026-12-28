"""v2.0.2: app/winframe.py, the frame of our own window.

The first half runs everywhere against fake Windows libraries. The second half creates a real (never activated) window
and runs only on Windows, which is what CI uses.
"""
import ctypes
import ctypes.wintypes as wt
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if hasattr(ctypes, "WinDLL"):
    from app import winframe
else:
    with mock.patch.object(ctypes, "WinDLL", mock.MagicMock(), create=True):
        from app import winframe

HWND = 0x1234


class Fakes(unittest.TestCase):
    def setUp(self):
        self.user32, self.dwmapi, self.comctl32 = mock.MagicMock(), mock.MagicMock(), mock.MagicMock()
        self.winkeys = mock.MagicMock()
        self.winkeys.is_dota_foreground.return_value = False
        for name, fake in (("user32", self.user32), ("dwmapi", self.dwmapi), ("comctl32", self.comctl32),
                           ("winkeys", self.winkeys)):
            patcher = mock.patch.object(winframe, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.user32.IsZoomed.return_value = 0
        self.user32.IsWindowVisible.return_value = 1
        self.user32.PostMessageW.return_value = 1


class CloakTests(Fakes):
    def test_says_whether_windows_did_it(self):
        self.dwmapi.DwmSetWindowAttribute.return_value = 0
        self.assertTrue(winframe.cloak(HWND, True))
        hwnd, attribute, value, size = self.dwmapi.DwmSetWindowAttribute.call_args.args
        self.assertEqual((hwnd, attribute, value._obj.value, size), (HWND, 13, 1, ctypes.sizeof(wt.BOOL)))
        self.assertTrue(winframe.cloak(HWND, False))
        self.assertEqual(self.dwmapi.DwmSetWindowAttribute.call_args.args[2]._obj.value, 0)
        self.dwmapi.DwmSetWindowAttribute.return_value = -2147024809          # E_INVALIDARG
        self.assertFalse(winframe.cloak(HWND, True))

    def test_no_window_or_no_dwm(self):
        self.assertFalse(winframe.cloak(0, True))
        self.dwmapi.DwmSetWindowAttribute.assert_not_called()
        self.dwmapi.DwmSetWindowAttribute.side_effect = OSError("gone")
        with self.assertLogs("dct.window", "WARNING"):
            self.assertFalse(winframe.cloak(HWND, True))


class FrontTests(Fakes):
    def test_raises_without_staying_on_top_then_takes_the_focus(self):
        order = mock.MagicMock()
        order.attach_mock(self.user32.SetWindowPos, "pos")
        order.attach_mock(self.winkeys.focus_window, "focus")
        self.winkeys.focus_window.return_value = True
        self.assertTrue(winframe.bring_to_front(HWND))
        self.assertEqual([c[0] for c in order.mock_calls], ["pos", "pos", "focus"])
        self.assertEqual([c.args[1] for c in order.mock_calls[:2]], [winframe.HWND_TOPMOST, winframe.HWND_NOTOPMOST])
        flags = winframe.SWP_NOMOVE | winframe.SWP_NOSIZE | winframe.SWP_NOACTIVATE
        self.assertEqual([c.args[6] for c in order.mock_calls[:2]], [flags, flags])
        self.user32.PeekMessageW.assert_called_once()

    def test_leaves_the_game_alone(self):
        self.winkeys.is_dota_foreground.return_value = True
        self.assertFalse(winframe.bring_to_front(HWND))
        self.user32.SetWindowPos.assert_not_called()
        self.winkeys.focus_window.assert_not_called()

    def test_a_hidden_or_missing_window_stays_where_it_is(self):
        self.assertFalse(winframe.bring_to_front(0))
        self.user32.IsWindowVisible.return_value = 0
        self.assertFalse(winframe.bring_to_front(HWND))
        self.user32.SetWindowPos.assert_not_called()


class CommandTests(Fakes):
    def posted(self, op, edge=""):
        self.user32.PostMessageW.reset_mock()
        self.assertTrue(winframe.command(HWND, op, edge))
        return self.user32.PostMessageW.call_args.args

    def test_buttons_are_the_system_commands(self):
        self.assertEqual(self.posted("minimize"), (HWND, 0x112, 0xF020, 0))
        self.assertEqual(self.posted("maximize"), (HWND, 0x112, 0xF030, 0))
        self.assertEqual(self.posted("close"), (HWND, 0x112, 0xF060, 0))
        self.user32.IsZoomed.return_value = 1
        self.assertEqual(self.posted("maximize"), (HWND, 0x112, 0xF120, 0))

    def test_drags_are_handed_to_the_window_thread(self):
        self.assertEqual(self.posted("drag"), (HWND, winframe.WM_START_DRAG, 2, 0))
        for edge, hit in (("top", 12), ("topleft", 13), ("topright", 14)):
            self.assertEqual(self.posted("resize", edge), (HWND, winframe.WM_START_DRAG, hit, 0))

    def test_anything_else_is_ignored(self):
        for op, edge in (("resize", "bottom"), ("resize", ""), ("destroy", ""), ("", "")):
            self.assertFalse(winframe.command(HWND, op, edge), (op, edge))
        self.assertFalse(winframe.command(0, "close"))
        self.user32.PostMessageW.assert_not_called()


class DragTests(Fakes):
    def setUp(self):
        super().setUp()
        self.user32.GetSystemMetrics.return_value = 0       # buttons not swapped
        self.user32.GetAsyncKeyState.return_value = -32768   # pressed

        def cursor(point):
            point._obj.x, point._obj.y = -5, 40
        self.user32.GetCursorPos.side_effect = cursor

    def test_the_pressed_button_goes_to_windows_move_loop(self):
        winframe._start_drag(HWND, winframe.HTCAPTION)
        self.user32.ReleaseCapture.assert_called_once()
        self.assertEqual(self.user32.SendMessageW.call_args.args, (HWND, 0x00A1, 2, (40 << 16) | 0xFFFB))
        self.user32.GetAsyncKeyState.assert_called_with(winframe.VK_LBUTTON)

    def test_swapped_mouse_buttons(self):
        self.user32.GetSystemMetrics.return_value = 1
        winframe._start_drag(HWND, winframe.HTCAPTION)
        self.user32.GetAsyncKeyState.assert_called_with(winframe.VK_RBUTTON)

    def test_a_button_already_released_starts_nothing(self):
        self.user32.GetAsyncKeyState.return_value = 1       # "was pressed since the last call", not down now
        winframe._start_drag(HWND, winframe.HTCAPTION)
        self.user32.SendMessageW.assert_not_called()

    def test_a_maximised_window_moves_but_does_not_resize(self):
        self.user32.IsZoomed.return_value = 1
        winframe._start_drag(HWND, winframe.HTTOP)
        self.user32.SendMessageW.assert_not_called()
        winframe._start_drag(HWND, winframe.HTCAPTION)
        self.user32.SendMessageW.assert_called_once()

    def test_only_known_hit_codes(self):
        winframe._start_drag(HWND, 20)                      # HTCLOSE
        self.user32.SendMessageW.assert_not_called()


class SubclassTests(Fakes):
    def params(self, top):
        params = winframe.NCCALCSIZE_PARAMS()
        params.rgrc[0].left, params.rgrc[0].top, params.rgrc[0].right, params.rgrc[0].bottom = 10, top, 910, 610
        return params

    def calc(self, params, result=0):
        def windows_default(hwnd, msg, wparam, lparam):       # takes the caption and borders off all four sides
            rect = winframe.NCCALCSIZE_PARAMS.from_address(lparam).rgrc[0]
            rect.left, rect.top, rect.right, rect.bottom = rect.left + 8, rect.top + 31, rect.right - 8, rect.bottom - 8
            return result
        self.comctl32.DefSubclassProc.side_effect = windows_default
        out = winframe._window_proc(HWND, winframe.WM_NCCALCSIZE, 1, ctypes.addressof(params), 0, 0)
        self.assertEqual(self.comctl32.DefSubclassProc.call_count, 1)
        self.comctl32.DefSubclassProc.reset_mock()
        rect = params.rgrc[0]
        return out, (rect.left, rect.top, rect.right, rect.bottom)

    def test_only_the_title_bar_is_taken_back(self):
        out, rect = self.calc(self.params(100))
        self.assertEqual((out, rect), (0, (18, 100, 902, 602)))

    def test_a_maximised_window_keeps_its_top_on_the_screen(self):
        self.user32.IsZoomed.return_value = 1
        self.user32.GetDpiForWindow.return_value = 144
        self.user32.GetSystemMetricsForDpi.side_effect = lambda index, dpi: {33: 6, 92: 6}[index]
        _out, rect = self.calc(self.params(-12))
        self.assertEqual(rect[1], 0)

    def test_thickness_without_the_per_monitor_functions(self):
        del self.user32.GetDpiForWindow, self.user32.GetSystemMetricsForDpi
        self.user32.GetSystemMetrics.side_effect = lambda index: {33: 4, 92: 4}[index]
        self.assertEqual(winframe.frame_thickness(HWND), 8)

    def test_a_refusal_by_windows_is_passed_on_unchanged(self):
        out, rect = self.calc(self.params(100), result=0x400)
        self.assertEqual((out, rect[1]), (0x400, 131))

    def test_other_messages_go_to_the_next_procedure(self):
        self.comctl32.DefSubclassProc.return_value = 7
        self.assertEqual(winframe._window_proc(HWND, 0x000F, 1, 2, 0, 0), 7)
        self.comctl32.DefSubclassProc.assert_called_once_with(HWND, 0x000F, 1, 2)
        self.comctl32.RemoveWindowSubclass.assert_not_called()

    def test_leaves_when_the_window_is_destroyed(self):
        winframe._window_proc(HWND, winframe.WM_NCDESTROY, 0, 0, 0, 0)
        self.comctl32.RemoveWindowSubclass.assert_called_once_with(HWND, winframe._PROC, winframe.SUBCLASS_ID)
        self.comctl32.DefSubclassProc.assert_called_once()

    def test_an_error_still_lets_windows_handle_the_message(self):
        self.comctl32.RemoveWindowSubclass.side_effect = OSError("boom")
        self.comctl32.DefSubclassProc.return_value = 5
        with self.assertLogs("dct.window", "ERROR"):
            self.assertEqual(winframe._window_proc(HWND, winframe.WM_NCDESTROY, 0, 0, 0, 0), 5)

    def test_install(self):
        self.comctl32.SetWindowSubclass.return_value = 1
        self.assertTrue(winframe.install(HWND))
        self.comctl32.SetWindowSubclass.assert_called_once_with(HWND, winframe._PROC, winframe.SUBCLASS_ID, 0)
        self.assertTrue(self.user32.SetWindowPos.call_args.args[6] & winframe.SWP_FRAMECHANGED)

    def test_install_failure_keeps_windows_title_bar(self):
        self.assertFalse(winframe.install(0))
        self.comctl32.SetWindowSubclass.return_value = 0
        with self.assertLogs("dct.window", "WARNING"):
            self.assertFalse(winframe.install(HWND))
        self.user32.SetWindowPos.assert_not_called()
        self.comctl32.SetWindowSubclass.side_effect = AttributeError("not exported")
        with self.assertLogs("dct.window", "WARNING"):
            self.assertFalse(winframe.install(HWND))


@unittest.skipUnless(sys.platform == "win32", "needs Windows")
class RealWindowTests(unittest.TestCase):
    """A real window on this thread: proves the prototypes and the frame arithmetic against Windows itself."""

    def setUp(self):
        self.api = ctypes.WinDLL("user32", use_last_error=True)
        create = self.api.CreateWindowExW
        create.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                           ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, ctypes.c_void_p]
        create.restype = wt.HWND
        self.hwnd = create(0, "STATIC", "winframe test", 0x00CF0000, 100, 100, 600, 400, None, None, None, None)
        self.assertTrue(self.hwnd, ctypes.get_last_error())
        for name in ("GetWindowRect", "GetClientRect"):
            getattr(self.api, name).argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
        self.api.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
        self.api.DestroyWindow.argtypes = [wt.HWND]
        self.api.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
        self.api.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
        self.api.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
        self.addCleanup(lambda: self.api.DestroyWindow(self.hwnd))

    def pump(self):
        msg = wt.MSG()
        while self.api.PeekMessageW(ctypes.byref(msg), self.hwnd, 0, 0, 1):
            self.api.DispatchMessageW(ctypes.byref(msg))

    def top_inset(self):
        window, origin = wt.RECT(), wt.POINT(0, 0)
        self.api.GetWindowRect(self.hwnd, ctypes.byref(window))
        self.api.ClientToScreen(self.hwnd, ctypes.byref(origin))
        return origin.y - window.top

    def test_the_title_bar_goes_and_the_window_stays_usable(self):
        before = self.top_inset()
        self.assertGreater(before, 0)
        self.assertTrue(winframe.install(self.hwnd))
        self.assertEqual(self.top_inset(), 0)
        client = wt.RECT()
        self.api.GetClientRect(self.hwnd, ctypes.byref(client))
        self.assertGreater(client.bottom, 0)

    def test_maximised_the_page_starts_at_the_edge_of_the_screen(self):
        self.assertTrue(winframe.install(self.hwnd))
        self.api.ShowWindow(self.hwnd, 3)       # SW_MAXIMIZE
        self.pump()
        window, origin = wt.RECT(), wt.POINT(0, 0)
        self.api.GetWindowRect(self.hwnd, ctypes.byref(window))
        self.api.ClientToScreen(self.hwnd, ctypes.byref(origin))
        self.assertEqual(origin.y - window.top, winframe.frame_thickness(self.hwnd) if window.top < 0 else 0)

    def test_commands_reach_the_window(self):
        self.assertTrue(winframe.install(self.hwnd))
        self.api.ShowWindow(self.hwnd, 4)       # SW_SHOWNOACTIVATE
        self.assertTrue(winframe.command(self.hwnd, "maximize"))
        self.pump()
        self.assertTrue(winframe.user32.IsZoomed(self.hwnd))
        self.assertTrue(winframe.command(self.hwnd, "maximize"))
        self.pump()
        self.assertFalse(winframe.user32.IsZoomed(self.hwnd))
        self.assertTrue(winframe.command(self.hwnd, "drag"))     # no button is down: must not enter a move loop
        self.pump()

    def test_cloak(self):
        self.api.ShowWindow(self.hwnd, 4)
        hidden = winframe.cloak(self.hwnd, True)
        self.assertIsInstance(hidden, bool)      # Server editions without a composited desktop may refuse
        if hidden:
            self.assertTrue(winframe.user32.IsWindowVisible(self.hwnd))
            self.assertTrue(winframe.cloak(self.hwnd, False))

    def test_front_does_not_crash_without_focus_rights(self):
        self.api.ShowWindow(self.hwnd, 4)
        self.assertIsInstance(winframe.bring_to_front(self.hwnd), bool)


if __name__ == "__main__":
    unittest.main()
