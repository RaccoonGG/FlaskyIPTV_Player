"""Hotkeys are held only while Dota 2 is in front (runs anywhere: user32/kernel32 are faked)."""
import ctypes
import ctypes.wintypes as wt
import importlib.util
import queue
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


class FakeUser32:
    """Just enough of user32: a thread message queue, hotkey table and a foreground window with a title."""

    def __init__(self):
        self.messages: queue.Queue = queue.Queue()
        self.title = "Desktop"
        self.held: dict[int, tuple[int, int]] = {}
        self.taken: set[int] = set()           # virtual keys "another program" owns
        self.attempts = 0
        self.ending = False                    # Windows is shutting down / signing out

    def PeekMessageW(self, *_):
        return 0

    def PostThreadMessageW(self, _tid, message, wparam, _lparam):
        self.messages.put((message, wparam))
        return 1

    def GetMessageW(self, ref, *_):
        message, wparam = self.messages.get(timeout=5)
        msg = ref._obj
        msg.message, msg.wParam = message, wparam
        return 0 if message == 0x0012 else 1

    def RegisterHotKey(self, _hwnd, hid, mods, vk):
        self.attempts += 1
        if vk in self.taken:
            return 0
        self.held[hid] = (mods, vk)
        return 1

    def UnregisterHotKey(self, _hwnd, hid):
        self.held.pop(hid, None)
        return 1

    def GetForegroundWindow(self):
        return 77

    def GetSystemMetrics(self, index):
        return 1 if self.ending and index == 0x2000 else 0

    def GetWindowTextW(self, _hwnd, buf, _n):
        buf.value = self.title
        return len(self.title)


def load(user32):
    """A private copy of app/winkeys.py bound to the fake DLLs."""
    kernel32 = mock.Mock()
    kernel32.GetCurrentThreadId.return_value = 1
    dlls = {"user32": user32, "kernel32": kernel32}
    with mock.patch.object(ctypes, "WinDLL", lambda name, **_: dlls[name], create=True):
        spec = importlib.util.spec_from_file_location("winkeys_under_test", ROOT / "app" / "winkeys.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    module.FOCUS_POLL_SECONDS = 0.01
    return module


def wait_for(check, seconds=2.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.005)
    return False


class HotkeyFocusTests(unittest.TestCase):
    def setUp(self):
        self.u = FakeUser32()
        self.w = load(self.u)
        self.hk = self.w.GlobalHotkeys()
        self.fired: list[str] = []
        self.addCleanup(self.hk.stop)

    def keys(self, team="ctrl+enter", all_="ctrl+shift+enter"):
        return {"team": (team, lambda: self.fired.append("team")),
                "all": (all_, lambda: self.fired.append("all"))}

    def test_nothing_is_held_while_another_window_is_in_front(self):
        self.assertEqual(self.hk.set(self.keys()), [])
        time.sleep(0.05)
        self.assertEqual(self.u.held, {})

    def test_taken_when_dota_gets_focus_and_released_when_it_loses_it(self):
        self.hk.set(self.keys())
        for _ in range(3):
            self.u.title = "Dota 2"
            self.assertTrue(wait_for(lambda: len(self.u.held) == 2))
            self.u.title = "Notepad"
            self.assertTrue(wait_for(lambda: not self.u.held))

    def test_a_browser_tab_about_dota_is_not_dota(self):
        self.hk.set(self.keys())
        self.u.title = "Dota 2 Wiki - Mozilla Firefox"
        time.sleep(0.06)
        self.assertEqual(self.u.held, {})
        self.assertFalse(self.w.is_dota_foreground())

    def test_applying_while_dota_is_in_front_keeps_them(self):
        self.u.title = "Dota 2"
        self.hk.set(self.keys())
        self.assertEqual(len(self.u.held), 2)
        self.hk.set(self.keys("ctrl+space", "ctrl+shift+space"))
        self.assertEqual(sorted(vk for _m, vk in self.u.held.values()), [0x20, 0x20])

    def test_a_conflict_is_reported_even_though_dota_is_not_open(self):
        self.u.taken = {0x20}                                             # Space is owned by someone else
        self.assertEqual(self.hk.set(self.keys("ctrl+space")), ["team (ctrl+space)"])
        self.assertEqual(self.u.held, {})                                 # the probe released the other one
        self.assertEqual(self.hk.set(self.keys("ctrl+space")), ["team (ctrl+space)"])   # and on the running thread
        self.assertEqual(self.hk.set(self.keys()), [])

    def test_a_key_that_cannot_be_had_is_not_retried_at_every_poll(self):
        self.u.taken = {0x0D}
        self.u.title = "Dota 2"
        self.hk.set(self.keys())
        before = self.u.attempts
        time.sleep(0.1)                                                   # ~10 polls with focus unchanged
        self.assertEqual(self.u.attempts, before)

    def test_a_repeated_focus_notice_changes_nothing(self):
        self.u.title = "Dota 2"
        self.hk.set(self.keys())
        before = self.u.attempts
        for _ in range(3):
            self.u.messages.put((0x8000, 2))
        time.sleep(0.05)
        self.assertEqual((self.u.attempts, len(self.u.held)), (before, 2))

    def test_leaving_right_after_apply_still_releases(self):
        """The watcher compares with what the hotkey thread holds, so a change between its polls is not lost."""
        self.w.FOCUS_POLL_SECONDS = 0.05
        self.hk.set(self.keys())
        self.u.title = "Dota 2"
        self.hk.set(self.keys())
        self.u.title = "Notepad"
        self.assertTrue(wait_for(lambda: not self.u.held))

    def test_a_press_after_focus_left_is_ignored(self):
        self.u.title = "Dota 2"
        self.w.FOCUS_POLL_SECONDS = 60                                    # only the key press notices
        self.hk.set(self.keys())
        self.u.title = "Notepad"
        self.u.messages.put((0x0312, 1))
        self.assertTrue(wait_for(lambda: not self.u.held))
        self.assertEqual(self.fired, [])
        self.u.title = "Dota 2"
        self.u.messages.put((0x0312, 2))
        self.assertTrue(wait_for(lambda: self.fired == ["all"]))

    def test_turning_the_hotkeys_off_releases_them(self):
        self.u.title = "Dota 2"
        self.hk.set(self.keys())
        self.assertEqual(self.hk.set({}), [])
        self.assertEqual(self.u.held, {})
        time.sleep(0.05)
        self.assertEqual(self.u.held, {})

    def test_off_from_the_start_needs_no_thread(self):
        self.assertEqual(self.hk.set({}), [])
        self.assertIsNone(self.hk._thread)

    def test_stop_releases_and_both_threads_end_then_it_can_start_again(self):
        self.u.title = "Dota 2"
        self.hk.set(self.keys())
        self.hk.stop()
        self.assertTrue(wait_for(lambda: not self.u.held))
        self.assertTrue(wait_for(lambda: not [t for t in threading.enumerate() if t.name.startswith("hotkeys")]))
        self.hk.set(self.keys())
        self.assertTrue(wait_for(lambda: len(self.u.held) == 2))

class SessionAndConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.user32 = FakeUser32()
        self.winkeys = load(self.user32)
        self.keys = self.winkeys.GlobalHotkeys()
        self.addCleanup(self.keys.stop)

    def test_session_ending_follows_windows(self):
        self.assertFalse(self.winkeys.session_ending())
        self.user32.ending = True
        self.assertTrue(self.winkeys.session_ending())

    def test_many_callers_at_once_start_one_hotkey_thread(self):
        started = []
        real = self.keys._loop

        def slow_loop(ready):
            started.append(1)
            time.sleep(0.05)          # a second caller arrives while the first is still starting the thread
            real(ready)
        self.keys._loop = slow_loop
        callers = [threading.Thread(target=self.keys.set, args=({"team": ("ctrl+enter", lambda: None)},))
                   for _ in range(6)]
        for c in callers:
            c.start()
        for c in callers:
            c.join(5)
        self.assertEqual(len(started), 1)


if __name__ == "__main__":
    unittest.main()
