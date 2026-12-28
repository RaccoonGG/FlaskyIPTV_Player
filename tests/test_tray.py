"""Minimize to tray on close (X): icon wrapper and the close policy."""
import json
import threading
import unittest
from pathlib import Path
from unittest import mock

from app import config as cfgmod
from app import tray as tray_module
from app.tray import CloseToTray, TrayIcon

ROOT = Path(__file__).resolve().parents[1]


class FakeBackend:
    """Stand-in for the pystray module."""

    created = []

    class MenuItem:
        def __init__(self, text, action, default=False):
            self.text, self.action, self.default = text, action, default

    class Menu:
        def __init__(self, *items):
            self.items = items

    class Icon:
        def __init__(self, name, image, title, menu):
            self.name, self.image, self.title, self.menu = name, image, title, menu
            self.started = self.stopped = False
            self.notifications = []
            FakeBackend.created.append(self)

        def run_detached(self):
            self.started = True

        def stop(self):
            self.stopped = True

        def notify(self, message, title=None):
            self.notifications.append((message, title))


def make_tray(backend=FakeBackend, **overrides):
    FakeBackend.created = []
    opened, exited = [], []
    tray = TrayIcon("App", ROOT / "assets" / "icon.png", lambda: opened.append(1), lambda: exited.append(1),
                    "Open", "Exit", backend=backend, image_loader=lambda path: f"image:{path.name}", **overrides)
    return tray, opened, exited


class TrayIconTests(unittest.TestCase):
    def test_show_creates_one_icon_with_open_as_default_and_exit(self):
        tray, opened, exited = make_tray()
        self.assertTrue(tray.show())
        self.assertTrue(tray.show())                                   # idempotent
        self.assertEqual(len(FakeBackend.created), 1)
        icon = FakeBackend.created[0]
        self.assertTrue(icon.started)
        self.assertEqual(icon.title, "App")
        self.assertEqual(icon.image, "image:icon.png")
        open_item, exit_item = icon.menu.items
        self.assertEqual((open_item.text, open_item.default), ("Open", True))
        self.assertEqual((exit_item.text, exit_item.default), ("Exit", False))
        open_item.action(icon, open_item)
        exit_item.action(icon, exit_item)
        self.assertEqual((opened, exited), ([1], [1]))
        self.assertTrue(tray.visible)

    def test_hide_removes_the_icon_and_show_can_create_it_again(self):
        tray, *_ = make_tray()
        tray.show()
        first = FakeBackend.created[0]
        tray.hide()
        tray.hide()                                                    # harmless twice
        self.assertTrue(first.stopped)
        self.assertFalse(tray.visible)
        tray.show()
        self.assertEqual(len(FakeBackend.created), 2)

    def test_notify_goes_to_the_icon_and_is_ignored_without_one(self):
        tray, *_ = make_tray()
        tray.notify("nobody home")                                     # no icon: no error
        tray.show()
        tray.notify("hello")
        tray.notify("hello", "Title")
        self.assertEqual(FakeBackend.created[0].notifications, [("hello", "App"), ("hello", "Title")])

    def test_missing_backend_disables_the_tray_instead_of_crashing(self):
        tray = TrayIcon("App", ROOT / "assets" / "icon.png", lambda: None, lambda: None, "Open", "Exit")
        with mock.patch.object(tray_module, "_load_pystray", return_value=None):
            self.assertFalse(tray.available)
            self.assertFalse(tray.show())
            self.assertFalse(tray.visible)

    def test_a_backend_that_fails_to_start_is_reported_as_unavailable(self):
        class Broken(FakeBackend):
            class Icon(FakeBackend.Icon):
                def run_detached(self):
                    raise OSError("no shell")

        tray, *_ = make_tray(Broken)
        self.assertFalse(tray.show())
        self.assertFalse(tray.visible)

    def test_stop_errors_never_propagate(self):
        class Fussy(FakeBackend):
            class Icon(FakeBackend.Icon):
                def stop(self):
                    raise RuntimeError("already gone")

                def notify(self, *args, **kwargs):
                    raise RuntimeError("no balloons")

        tray, *_ = make_tray(Fussy)
        tray.show()
        tray.notify("x")
        tray.hide()

    def test_show_hide_from_several_threads_keeps_a_single_icon(self):
        tray, *_ = make_tray()
        threads = [threading.Thread(target=tray.show) for _ in range(8)]
        [t.start() for t in threads]
        [t.join(3) for t in threads]
        self.assertEqual(len(FakeBackend.created), 1)

    def test_real_icon_image_exists_and_loads(self):
        image = tray_module._load_image(ROOT / "assets" / "icon.png")
        self.assertEqual(image.mode, "RGBA")
        broken = tray_module._load_image(ROOT / "assets" / "does-not-exist.png")   # plain fallback
        self.assertEqual(broken.size, (64, 64))


class CloseToTrayTests(unittest.TestCase):
    def build(self, cfg=None, tray_ok=True):
        self.calls = []
        self.tray = mock.Mock()
        self.tray.show.return_value = tray_ok
        self.cfg = {} if cfg is None else cfg
        self.policy = CloseToTray(
            self.cfg, self.tray,
            hide_window=lambda: self.calls.append("hide"), show_window=lambda: self.calls.append("show"),
            quit_app=lambda: self.calls.append("quit"), save_cfg=lambda: self.calls.append("save"),
            hint_text="still running")
        return self.policy

    def test_enabled_by_default_closing_hides_the_window_to_the_tray(self):
        self.build()
        self.assertEqual(self.policy.on_close(), "tray")
        self.assertEqual(self.calls, ["hide", "save"])
        self.tray.notify.assert_called_once_with("still running")

    def test_the_hint_balloon_is_shown_only_once(self):
        self.build()
        self.policy.on_close()
        self.policy.on_close()
        self.assertEqual(self.tray.notify.call_count, 1)
        self.assertTrue(self.cfg["tray_hint_shown"])
        self.assertEqual(self.calls.count("save"), 1)

    def test_disabled_setting_exits_without_touching_the_tray(self):
        self.build({"minimize_to_tray_on_close": False})
        self.assertEqual(self.policy.on_close(), "quit")
        self.assertEqual(self.calls, ["quit"])
        self.tray.show.assert_not_called()

    def test_unavailable_tray_falls_back_to_exiting_so_the_window_is_never_lost(self):
        self.build(tray_ok=False)
        self.assertEqual(self.policy.on_close(), "quit")
        self.assertEqual(self.calls, ["quit"])
        self.tray.notify.assert_not_called()

    def test_tray_open_restores_the_window_and_removes_the_icon(self):
        self.build()
        self.policy.on_close()
        self.calls.clear()
        self.policy.handle_event("open")
        self.tray.hide.assert_called_once()
        self.assertEqual(self.calls, ["show"])

    def test_tray_exit_removes_the_icon_and_quits(self):
        self.build()
        self.policy.on_close()
        self.calls.clear()
        self.policy.handle_event("exit")
        self.tray.hide.assert_called_once()
        self.assertEqual(self.calls, ["quit"])

    def test_unknown_events_are_ignored(self):
        self.build()
        self.policy.handle_event("bogus")
        self.assertEqual(self.calls, [])
        self.tray.hide.assert_not_called()

    # ---- the Quit button (under the X): always exits, never hides to the tray ----
    def test_quit_now_exits_even_though_minimize_to_tray_is_on(self):
        self.build()                                   # minimize_to_tray_on_close defaults to on, tray available
        self.assertEqual(self.policy.quit_now(), "quit")
        self.assertEqual(self.calls, ["quit"])         # never "hide", never the hint balloon, nothing saved
        self.tray.show.assert_not_called()
        self.tray.notify.assert_not_called()
        self.tray.hide.assert_called_once()            # and no icon is left behind

    def test_quit_now_does_not_depend_on_the_setting_or_on_tray_availability(self):
        for cfg, tray_ok in (({"minimize_to_tray_on_close": False}, True),
                             ({"minimize_to_tray_on_close": True}, False),
                             ({"minimize_to_tray_on_close": False}, False)):
            self.build(cfg, tray_ok=tray_ok)
            self.assertEqual(self.policy.quit_now(), "quit")
            self.assertEqual(self.calls, ["quit"])

    def test_quit_now_after_the_window_was_hidden_removes_the_icon_and_quits(self):
        self.build()
        self.policy.on_close()                         # X: window hidden, icon shown
        self.calls.clear()
        self.tray.hide.reset_mock()
        self.assertEqual(self.policy.quit_now(), "quit")
        self.tray.hide.assert_called_once()
        self.assertEqual(self.calls, ["quit"])

    def test_the_x_button_still_hides_to_the_tray_after_the_quit_button_exists(self):
        self.build()
        self.assertEqual(self.policy.on_close(), "tray")   # unchanged behaviour of X


class SettingAndStringsTests(unittest.TestCase):
    def test_default_is_enabled_and_the_hint_is_not_yet_shown(self):
        self.assertIs(cfgmod.DEFAULTS["minimize_to_tray_on_close"], True)
        self.assertIs(cfgmod.DEFAULTS["tray_hint_shown"], False)

    def test_strings_exist_in_both_languages(self):
        from app import i18n
        for key in ("sw_tray_on_close", "tray_open", "tray_exit", "tray_hint"):
            self.assertTrue(i18n.STRINGS["en"][key], key)
            self.assertTrue(i18n.STRINGS["es"][key], key)
        self.assertIn("tray", i18n.STRINGS["en"]["sw_tray_on_close"].lower())
        self.assertIn("bandeja", i18n.STRINGS["es"]["sw_tray_on_close"].lower())


if __name__ == "__main__":
    unittest.main()
