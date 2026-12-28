"""v2.0.0: the program behind the window (app/program.py, app/uithread.py) with a fake engine, tray and Windows."""
import ctypes
import os
import http.client
import json
import queue
import sys
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# app/dota.py and app/winkeys.py need Windows modules to import; every use of them is faked below anyway.
if sys.platform != "win32" and "winreg" not in sys.modules:
    winreg_stub = types.ModuleType("winreg")
    winreg_stub.HKEY_CURRENT_USER, winreg_stub.HKEY_LOCAL_MACHINE = 0, 1
    sys.modules["winreg"] = winreg_stub
if hasattr(ctypes, "WinDLL"):
    from app import program as programmod  # noqa: E402
else:
    with mock.patch.object(ctypes, "WinDLL", mock.MagicMock(), create=True), \
            mock.patch.object(ctypes, "windll", mock.MagicMock(), create=True):
        from app import program as programmod  # noqa: E402
from app import uithread  # noqa: E402
from app.gsi import GSIServer  # noqa: E402


class FakeKeys:
    def __init__(self):
        self.sets, self.stopped, self.refused = [], 0, []

    def set(self, hotkeys):
        self.sets.append(hotkeys)
        return list(self.refused)

    def stop(self):
        self.stopped += 1


class FakeWinkeys:
    def __init__(self):
        self.hotkeys = FakeKeys()
        self.hwnd, self.foreground, self.ending, self.sends = 4321, True, False, []
        self.send_result = True

    def parse(self, text):
        return text

    def dota_hwnd(self):
        return self.hwnd

    def is_dota_foreground(self):
        return self.foreground

    def session_ending(self):
        return self.ending

    def send_to_dota_chat(self, to_all, hwnd, press_enter=True):
        self.sends.append((to_all, hwnd, press_enter))
        return self.send_result


class FakeRoot:
    def __init__(self):
        self.clip, self.timers, self.updates = None, [], 0

    def after(self, ms, fn=None):
        self.timers.append((ms, fn))

    def clipboard_get(self):
        if self.clip is None:
            raise RuntimeError("empty")
        return self.clip

    def clipboard_clear(self):
        self.clip = None

    def clipboard_append(self, text):
        self.clip = (self.clip or "") + text

    def update(self):
        self.updates += 1


class FakeRunner:
    """Runs everything at once, on the calling thread."""

    def __init__(self):
        self.root, self.tick = FakeRoot(), None

    def call(self, fn, *args, timeout=15.0):
        return fn(*args)

    def post(self, fn, *args):
        fn(*args)
        return True

    def start(self, tick=None):
        self.tick = tick


class FakeGsi:
    def __init__(self, calls):
        self.calls, self.fail_start = calls, False

    def stop(self):
        self.calls.append("gsi.stop")

    def start(self):
        self.calls.append("gsi.start")
        if self.fail_start:
            raise OSError("in use")


class FakeEngine:
    def __init__(self, root, cfg):
        self.cfg, self.events, self.calls = cfg, queue.Queue(), []
        self.gsi = FakeGsi(self.calls)
        self.overlay = object()

    def start(self):
        self.calls.append("start")

    def shutdown(self):
        self.calls.append("shutdown")

    def set(self, path, value):
        self.calls.append(("set", path, value))
        self.cfg[path] = value

    def sync_hero_art(self):
        self.calls.append("art")

    def confirm_sent(self, draft):
        self.calls.append(("confirm_sent", draft["translated"]))


class FakeTray:
    def __init__(self, title, image, on_open, on_exit, open_label, exit_label):
        self.on_open, self.on_exit, self.shown, self.hidden, self.notes = on_open, on_exit, 0, 0, []
        self.works = True

    def show(self):
        self.shown += 1
        return self.works

    def hide(self):
        self.hidden += 1

    def notify(self, text):
        self.notes.append(text)


class FakeBox:
    def __init__(self, root, engine):
        self.opened, self.destroyed = [], False

    def open(self, mode):
        self.opened.append(mode)

    def destroy(self):
        self.destroyed = True


class FakeCalibrator:
    made = 0

    def __init__(self, root, engine):
        FakeCalibrator.made += 1
        self.alive, self.shows = True, 0

    def exists(self):
        return self.alive

    def show(self):
        self.shows += 1

    def destroy(self):
        self.alive = False


class FakeWindow:
    def __init__(self):
        self.calls = []

    def show_front(self):
        self.calls.append("show")

    def hide(self):
        self.calls.append("hide")

    def destroy(self):
        self.calls.append("destroy")

    def pick_folder(self):
        return "C:/picked"

    def save_path(self, name):
        return "C:/out/" + name


class FakeGuard:
    def __init__(self):
        self.calls = []

    def release(self):
        self.calls.append("release")

    def retake(self):
        self.calls.append("retake")


def make_cfg(**kw):
    cfg = {"ui_lang": "en", "gsi_port": 3000, "compose_enabled": True, "compose_autosend": True,
           "compose_hotkey_team": "ctrl+enter", "compose_hotkey_all": "ctrl+shift+enter", "check_updates": True,
           "minimize_to_tray_on_close": True, "tray_hint_shown": False, "skip_version": "", "outgoing_lang": "auto"}
    cfg.update(kw)
    return cfg


class ProgramCase(unittest.TestCase):
    def setUp(self):
        self.win = FakeWinkeys()
        self.updater = mock.Mock()
        self.updater.is_frozen.return_value = True
        self.spawned, self.sleeps = [], []
        for name, value in (("winkeys", self.win), ("updater", self.updater), ("webbrowser", mock.Mock()),
                            ("set_lang", mock.Mock()), ("cfgmod", mock.Mock())):
            patcher = mock.patch.object(programmod, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        FakeCalibrator.made = 0

    def build(self, **cfg):
        self.guard = FakeGuard()
        self.p = programmod.Program(
            make_cfg(**cfg), engine_factory=FakeEngine, tray_factory=FakeTray, box_factory=FakeBox,
            calibrator_factory=FakeCalibrator, guard=self.guard, spawn=lambda fn, name: self.spawned.append((name, fn)),
            sleep=self.sleeps.append)
        self.runner = FakeRunner()
        self.p.start(self.runner)
        self.p.window = FakeWindow()
        return self.p

    def event(self, kind, data):
        self.p.engine.events.put((kind, data))
        self.runner.tick()

    def page(self):
        """What the page would receive now."""
        return self.p.api.poll()

    def run_spawned(self):
        while self.spawned:
            self.spawned.pop(0)[1]()


class StartAndStopTests(ProgramCase):
    def test_start_builds_everything_and_registers_both_hotkeys(self):
        p = self.build()
        self.assertEqual(p.engine.calls[0], "start")
        self.assertEqual(sorted(self.win.hotkeys.sets[-1]), ["all", "team"])
        self.assertIs(p.backend.events, p.page)
        self.assertIsNotNone(self.runner.tick)
        self.assertEqual([ms for ms, _ in self.runner.root.timers], [8000, 2500])

    def test_no_hotkeys_when_writing_from_the_game_is_off(self):
        self.build(compose_enabled=False)
        self.assertEqual(self.win.hotkeys.sets[-1], {})

    def test_no_update_check_when_it_is_off(self):
        self.build(check_updates=False)
        self.assertEqual([ms for ms, _ in self.runner.root.timers], [8000])

    def test_a_refused_hotkey_reaches_the_settings_page(self):
        self.win.hotkeys.refused = ["team (ctrl+enter)"]
        p = self.build()
        state = p.backend._hotkeys_state()
        self.assertFalse(state["ok"])
        self.assertIn("ctrl+enter", state["text"])

    def test_a_busy_port_is_passed_to_the_caller(self):
        class Busy(FakeEngine):
            def start(self):
                raise OSError("in use")
        p = programmod.Program(make_cfg(), engine_factory=Busy, tray_factory=FakeTray, box_factory=FakeBox)
        with self.assertRaises(OSError):
            p.start(FakeRunner())

    def test_shutdown_stops_everything_once(self):
        p = self.build()
        box, tray, engine = p.box, p.tray, p.engine
        p._open_calibrator()
        calibrator = p.calibrator
        p.shutdown()
        p.shutdown()
        self.assertEqual(engine.calls.count("shutdown"), 1)
        self.assertEqual(self.win.hotkeys.stopped, 2)   # stopping the hotkeys twice is harmless
        self.assertGreaterEqual(tray.hidden, 1)
        self.assertTrue(box.destroyed)
        self.assertFalse(calibrator.alive)

    def test_the_engine_stops_outside_the_tk_job_after_what_is_visible_is_gone(self):
        p = self.build()
        inside, seen = [], {}
        self.runner.call = lambda fn, *a, **k: (inside.append(1), fn(*a), inside.pop())[1]
        tray, box = p.tray, p.box
        p.engine.shutdown = lambda: seen.update(inside_tk_job=bool(inside), tray_hidden=tray.hidden > 0,
                                                box_destroyed=box.destroyed, guard=list(self.guard.calls),
                                                calls=list(p.engine.calls))
        p.shutdown()
        self.assertEqual(seen["inside_tk_job"], False)     # it may take longer than a Tk job is waited for
        self.assertTrue(seen["tray_hidden"] and seen["box_destroyed"])
        self.assertEqual(seen["guard"], ["release"])       # a new launch is not turned away while voice lets go
        self.assertIn("gsi.stop", seen["calls"])

    def test_the_engine_is_stopped_even_when_the_tk_side_is_already_gone(self):
        p = self.build()
        self.runner.call = mock.Mock(side_effect=RuntimeError("the program is closing"))
        p.shutdown()
        self.assertEqual(p.engine.calls.count("shutdown"), 1)

    def test_an_engine_that_fails_to_stop_does_not_stop_the_exit(self):
        p = self.build()
        p.engine.shutdown = mock.Mock(side_effect=OSError("boom"))
        with self.assertLogs("app.program", "ERROR"):
            p.shutdown()

    def test_events_are_left_alone_once_the_windows_are_gone(self):
        p = self.build()
        p.shutdown()
        p.window.calls.clear()
        self.event("tray", "open")
        self.assertEqual(p.window.calls, [])

    def test_a_second_stop_returns_only_after_the_first_has_finished(self):
        p = self.build()
        entered, finish, done = threading.Event(), threading.Event(), []

        def slow():
            entered.set()
            finish.wait(5)
            done.append("first")
        p.engine.shutdown = slow
        first = threading.Thread(target=p._stop_engine)
        first.start()
        self.assertTrue(entered.wait(2))
        second = threading.Thread(target=lambda: (p._stop_engine(), done.append("second")))
        second.start()
        second.join(0.2)
        self.assertTrue(second.is_alive(), "it must wait")
        finish.set()
        first.join(2)
        second.join(2)
        self.assertEqual(done, ["first", "second"])

    def test_shutdown_before_start_does_nothing(self):
        programmod.Program(make_cfg()).shutdown()

    def test_release_drops_every_tk_holder(self):
        p = self.build()
        overlay = p.engine.overlay = mock.Mock()
        p.release()
        overlay.release.assert_called_once_with()
        self.assertIs(p.engine.overlay, overlay)    # late translations from worker threads still reach an object
        self.assertIsNone(p.box)
        self.assertIsNone(p.calibrator)

    def test_a_released_overlay_holds_no_tk_object_and_ignores_late_calls(self):
        from app.overlay import Overlay
        overlay = Overlay.__new__(Overlay)          # the Tk side of __init__ cannot run without a display
        overlay.q = queue.Queue()
        tk_object = object()
        overlay.win = overlay.canvas = overlay.font = overlay.small = overlay._look = tk_object
        overlay.lines, overlay.game = [{"photo": tk_object}], [{"id": 1}]
        overlay._visible, overlay._rows_top, overlay._last_bounds = True, 0, (0, 0, 10, 10)
        overlay.release()
        self.assertNotIn(tk_object, list(vars(overlay).values()))
        self.assertEqual((overlay.lines, overlay.game), ([], []))
        overlay.push([("late", "#ffffff")])
        overlay.push_pending(1, [("x", "#ffffff")])
        overlay.set_enabled(False)
        overlay.apply_cfg({})
        self.assertFalse(overlay.covers((1, 1, 2, 2)))


class MessageTests(ProgramCase):
    REC = {"translated": "привет", "tgt_lang": "ru", "original": "hi", "direction": "out"}

    def test_a_record_reaches_the_live_page(self):
        self.build()
        self.event("record", {"direction": "in", "original": "gg", "translated": "gg", "player_id": 1})
        lines = self.page()
        self.assertEqual([line["text"] for line in lines], ["gg"])
        self.assertEqual(self.page(), [])

    def test_copy_fills_the_clipboard_and_tells_the_page(self):
        self.build()
        self.event("composed", (dict(self.REC), "copy"))
        self.assertEqual(self.runner.root.clip, "привет")
        self.assertEqual(self.page(), [{"composed": True, "copy": True, "copied": True, "translation": "привет",
                                        "tgt": "ru"}])
        self.assertEqual(self.win.sends, [])

    def test_an_empty_translation_is_not_copied(self):
        self.build()
        self.runner.root.clip = "keep me"
        self.event("composed", ({"translated": ""}, "copy"))
        self.assertEqual(self.runner.root.clip, "keep me")
        self.assertFalse(self.page()[0]["copied"])

    def test_the_box_types_into_dota_and_puts_the_clipboard_back(self):
        p = self.build()
        self.runner.root.clip = "before"
        self.event("composed", (dict(self.REC), "all"))
        self.assertEqual(self.runner.root.clip, "привет")
        self.run_spawned()
        self.assertEqual(self.win.sends, [(True, 4321, True)])
        self.assertEqual(self.sleeps, [programmod.CLIPBOARD_SETTLE_SECONDS])
        self.runner.tick()
        self.assertEqual(self.runner.root.clip, "before")
        self.assertIn(("confirm_sent", "привет"), p.engine.calls)
        self.assertEqual(self.page(), [{"compose_result": "sent"}])

    def test_paste_only_does_not_show_it_as_sent(self):
        p = self.build(compose_autosend=False)
        self.event("composed", (dict(self.REC), "team"))
        self.run_spawned()
        self.runner.tick()
        self.assertEqual(self.win.sends, [(False, 4321, False)])
        self.assertNotIn(("confirm_sent", "привет"), p.engine.calls)

    def test_something_copied_meanwhile_is_not_overwritten(self):
        self.build()
        self.runner.root.clip = "before"
        self.event("composed", (dict(self.REC), "team"))
        self.runner.root.clip = "the user's new copy"
        self.run_spawned()
        self.runner.tick()
        self.assertEqual(self.runner.root.clip, "the user's new copy")

    def test_an_empty_clipboard_stays_empty_afterwards(self):
        self.build()
        self.event("composed", (dict(self.REC), "team"))
        self.run_spawned()
        self.runner.tick()
        self.assertIsNone(self.runner.root.clip)

    def test_without_the_dota_window_nothing_is_typed_and_the_text_stays(self):
        self.build()
        self.win.hwnd = 0
        self.event("composed", (dict(self.REC), "team"))
        self.assertEqual(self.spawned, [])
        self.assertEqual(self.runner.root.clip, "привет")
        self.assertEqual(self.page(), [{"compose_result": "not_sent"}])

    def test_a_failed_send_says_so_and_keeps_the_text(self):
        p = self.build()
        self.runner.root.clip = "before"
        self.win.send_to_dota_chat = mock.Mock(side_effect=RuntimeError("no"))
        self.event("composed", (dict(self.REC), "team"))
        self.run_spawned()
        self.runner.tick()
        self.assertEqual(self.runner.root.clip, "привет")
        self.assertEqual(self.sleeps, [])
        self.assertNotIn(("confirm_sent", "привет"), p.engine.calls)
        self.assertEqual(self.page(), [{"compose_result": "not_sent"}])

    def test_turned_off_while_translating_only_copies(self):
        p = self.build()
        p.cfg["compose_enabled"] = False
        self.event("composed", (dict(self.REC), "team"))
        self.assertEqual(self.spawned, [])
        self.assertTrue(self.page()[0]["copy"])

    def test_the_hotkey_opens_the_box_only_over_dota(self):
        p = self.build()
        callbacks = {name: cb for name, (_combo, cb) in self.win.hotkeys.sets[-1].items()}
        self.win.foreground = False
        callbacks["team"]()
        self.runner.tick()
        self.assertEqual(p.box.opened, [])
        self.win.foreground = True
        callbacks["all"]()
        self.runner.tick()
        self.assertEqual(p.box.opened, ["all"])
        p.cfg["compose_enabled"] = False
        callbacks["team"]()
        self.runner.tick()
        self.assertEqual(p.box.opened, ["all"])

    def test_one_bad_event_does_not_stop_the_rest(self):
        self.build()
        with self.assertLogs("app.program", "ERROR"):
            self.p.engine.events.put(("composed", "not a pair"))
            self.event("record", {"direction": "in", "original": "gg", "translated": "gg"})
        self.assertEqual(len(self.page()), 1)

    def test_a_tick_takes_a_limited_number_of_events(self):
        self.build()
        for _ in range(programmod.EVENTS_PER_TICK + 5):
            self.p.engine.events.put(("voice_status", None))
        self.runner.tick()
        self.assertEqual(self.p.engine.events.qsize(), 5)

    def test_the_backlog_for_a_sleeping_page_keeps_the_newest(self):
        page = programmod.PageQueue(3)
        for i in range(5):
            page.put(i)
        self.assertEqual([page.get_nowait() for _ in range(3)], [2, 3, 4])
        with self.assertRaises(queue.Empty):
            page.get_nowait()


class WindowTests(ProgramCase):
    def test_closing_goes_to_the_tray_and_says_so_once(self):
        p = self.build()
        self.assertFalse(p.closing())
        self.assertFalse(p.closing())
        self.assertEqual(p.window.calls, ["hide", "hide"])
        self.assertEqual(len(p.tray.notes), 1)
        self.assertFalse(p.quitting.is_set())

    def test_closing_quits_when_the_tray_is_off_without_destroying_again(self):
        p = self.build(minimize_to_tray_on_close=False)
        self.assertTrue(p.closing())
        self.assertEqual(p.window.calls, [])
        self.assertTrue(p.quitting.is_set())
        self.assertTrue(p.closing())

    def test_closing_quits_when_there_is_no_tray(self):
        p = self.build()
        p.tray.works = False
        self.assertTrue(p.closing())

    def test_windows_shutting_down_is_never_held_up(self):
        p = self.build()
        self.win.ending = True
        self.assertTrue(p.closing())
        self.assertEqual((p.tray.shown, p.window.calls), (0, []))

    def test_an_error_while_closing_lets_the_window_close(self):
        p = self.build()
        p.close_policy.on_close = mock.Mock(side_effect=RuntimeError("x"))
        with self.assertLogs("app.program", "ERROR"):
            self.assertTrue(p.closing())

    def test_tray_open_and_exit(self):
        p = self.build()
        p.tray.on_open()
        self.runner.tick()
        self.assertEqual(p.window.calls, ["show"])
        p.tray.on_exit()
        self.runner.tick()
        self.assertEqual(p.window.calls, ["show", "destroy"])
        self.assertTrue(p.closing(), "a quit that was asked for must not go to the tray")

    def test_the_quit_button_ignores_the_tray_setting(self):
        p = self.build()
        self.assertTrue(p.api.action("quit", {})["ok"])
        self.assertEqual(p.window.calls, ["destroy"])

    def test_the_calibrator_is_opened_once_while_it_exists(self):
        p = self.build()
        p.calibrate()
        p.calibrate()
        self.assertEqual((FakeCalibrator.made, p.calibrator.shows), (1, 1))
        p.calibrator.alive = False
        p.calibrate()
        self.assertEqual(FakeCalibrator.made, 2)

    def test_folders_are_made_and_opened_by_name(self):
        p = self.build()
        programmod.cfgmod.APP_DIR = mock.MagicMock()
        with mock.patch.object(programmod.os, "startfile", create=True) as opened:
            self.assertTrue(p.open_folder("data"))
            programmod.cfgmod.APP_DIR.mkdir.assert_called_once_with(parents=True, exist_ok=True)
            opened.side_effect = OSError("no")
            self.assertFalse(p.open_folder("data"))

    def test_only_https_addresses_are_opened(self):
        p = self.build()
        self.assertTrue(p.open_url("https://example.invalid/x"))
        for bad in ("http://example.invalid", "file:///c:/x.exe", "C:\\x.exe", "", None):
            self.assertFalse(p.open_url(bad), bad)
        self.assertEqual(programmod.webbrowser.open.call_count, 1)

    def test_copy_dialogs_and_dota(self):
        p = self.build()
        self.assertTrue(p.copy("abc"))
        self.assertEqual(self.runner.root.clip, "abc")
        self.assertEqual(p.pick_folder(), "C:/picked")
        self.assertEqual(p.save_csv_path("h.csv"), "C:/out/h.csv")
        self.assertTrue(p.dota_window_open())
        self.win.hwnd = 0
        self.assertFalse(p.dota_window_open())
        p.window = None
        self.assertIsNone(p.pick_folder())
        self.assertIsNone(p.save_csv_path("h.csv"))
        p.show_window()                       # no window yet: nothing happens


class UpdateTests(ProgramCase):
    def info(self, version="2.1.0"):
        return types.SimpleNamespace(version=version, notes="n", page_url="https://example.invalid/r")

    def test_the_check_at_start_offers_a_new_version(self):
        p = self.build()
        self.updater.check_latest.return_value = self.info()
        self.updater.can_self_update.return_value = True
        self.runner.root.timers[-1][1]()
        self.run_spawned()
        self.assertEqual(self.page(), [{"update_available": {"ok": True, "state": "available", "version": "2.1.0",
                                                            "notes": "n", "can_self_update": True}}])
        self.assertIsNotNone(p._update)

    def test_a_skipped_version_is_not_offered_at_start(self):
        p = self.build(skip_version="2.1.0")
        self.updater.check_latest.return_value = self.info()
        p._check_at_start()
        self.assertEqual(self.page(), [])

    def test_a_failed_check_at_start_is_silent(self):
        p = self.build()
        self.updater.check_latest.side_effect = OSError("offline")
        p._check_at_start()
        self.assertEqual(self.page(), [])

    def test_check_now(self):
        p = self.build()
        self.updater.check_latest.return_value = None
        self.assertEqual(p.update_check(True), {"ok": True, "state": "latest"})
        self.updater.check_latest.side_effect = OSError("offline")
        self.assertEqual(p.update_check(True), {"ok": False, "error": "offline"})

    def test_skip_is_saved(self):
        p = self.build()
        p.update_skip("2.1.0")
        self.assertIn(("set", "skip_version", "2.1.0"), p.engine.calls)

    def test_install_without_an_offer_does_nothing(self):
        self.assertEqual(self.build().update_install(), {"ok": False})

    def test_a_copy_that_cannot_update_itself_opens_the_page(self):
        p = self.build()
        p._update = self.info()
        self.updater.can_self_update.return_value = False
        self.assertTrue(p.update_install()["dialog"])
        programmod.webbrowser.open.assert_called_once_with("https://example.invalid/r")
        self.updater.is_frozen.return_value = False
        self.assertEqual(p.update_install(), {"ok": True})
        self.updater.download.assert_not_called()

    def test_download_install_and_restart(self):
        p = self.build()
        p._update = self.info()
        self.updater.can_self_update.return_value = True

        def download(info, progress):
            for fraction in (0.0, 0.001, 0.5, 0.5, 1.0):
                progress(fraction)
            return Path("new.exe")
        self.updater.download.side_effect = download
        order = []
        self.updater.install_and_restart.side_effect = lambda path: order.append(
            ("install", path, list(self.guard.calls), "gsi.stop" in p.engine.calls))
        self.assertEqual(p.update_install(), {"ok": True})
        self.assertEqual(p.update_install(), {"ok": True})            # a second click does not download twice
        self.assertEqual(len(self.spawned), 1)
        self.run_spawned()
        self.assertEqual(order, [("install", Path("new.exe"), ["release"], True)])
        self.assertEqual(self.page(), [{"update_progress": 0}, {"update_progress": 50}, {"update_progress": 100},
                                       {"update_restarting": True}])
        self.assertEqual(p.window.calls, ["destroy"])
        p.shutdown()
        self.assertEqual(p.engine.calls.count("shutdown"), 1)

    def test_a_failed_download_keeps_the_program_running(self):
        p = self.build()
        p._update = self.info()
        self.updater.can_self_update.return_value = True
        self.updater.download.side_effect = ValueError("SHA-256 mismatch")
        p.update_install()
        self.run_spawned()
        self.assertEqual(self.page(), [{"update_failed": "SHA-256 mismatch"}])
        self.assertNotIn("shutdown", p.engine.calls)
        self.assertEqual(self.guard.calls, [])
        self.assertEqual(p.window.calls, [])
        programmod.webbrowser.open.assert_called_once()
        p.update_install()                                              # it can be tried again
        self.assertEqual(len(self.spawned), 1)

    def test_a_failed_swap_takes_the_single_instance_name_back(self):
        p = self.build()
        p._update = self.info()
        self.updater.can_self_update.return_value = True
        self.updater.install_and_restart.side_effect = OSError("locked")
        p.update_install()
        self.run_spawned()
        self.assertEqual(self.guard.calls, ["release", "retake"])
        self.assertEqual(p.window.calls, [])
        self.assertEqual([c for c in p.engine.calls if str(c).startswith(("gsi", "shutdown"))],
                         ["gsi.stop", "gsi.start"])     # still running and listening, not shut down
        self.event("tray", "open")                      # and its events are still handled
        self.assertEqual(p.window.calls, ["show"])

    def test_a_failed_swap_survives_a_port_that_cannot_be_taken_back(self):
        p = self.build()
        p._update = self.info()
        self.updater.can_self_update.return_value = True
        self.updater.install_and_restart.side_effect = OSError("locked")
        p.engine.gsi.fail_start = True
        p.update_install()
        with self.assertLogs("app.program", "ERROR"):
            self.run_spawned()
        self.assertEqual(self.page()[-1], {"update_failed": "locked"})
        p.update_install()                              # it can be tried again
        self.assertEqual(len(self.spawned), 1)


class GsiRestartTests(unittest.TestCase):
    def test_the_game_is_heard_again_after_the_port_was_given_up_and_taken_back(self):
        """What a failed update does with the real receiver: stop, then start on the same port."""
        server = GSIServer(0, lambda *a: None, token="secret")
        server.start()
        self.addCleanup(server.stop)
        port = server.port

        def post():
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            try:
                conn.request("POST", "/", json.dumps({"auth": {"token": "secret"}}),
                             {"Content-Type": "application/json"})
                return conn.getresponse().status
            finally:
                conn.close()
        server.stop()                  # before any request: a served one can hold the port for a minute on Linux
        with self.assertRaises(OSError):
            post()
        server.start()
        self.assertEqual((server.port, post()), (port, 200))


class TkRunnerTests(unittest.TestCase):
    def test_on_its_own_thread_a_call_runs_at_once(self):
        runner = uithread.TkRunner(FakeRoot())
        self.assertEqual(runner.call(lambda a, b: a + b, 2, 3), 5)

    def serve(self):
        """A runner whose "Tk thread" is a helper thread that pumps until the test ends."""
        made, stop = queue.Queue(), threading.Event()

        def run():
            runner = uithread.TkRunner(FakeRoot())
            made.put(runner)
            while not stop.wait(0.002):
                runner.run_pending()
        thread = threading.Thread(target=run)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(stop.set)
        return made.get(timeout=2)

    def test_a_call_from_elsewhere_runs_on_the_tk_thread(self):
        runner = self.serve()
        self.assertNotEqual(runner.call(threading.get_ident, timeout=2), threading.get_ident())
        with self.assertRaises(KeyError):
            runner.call({}.__getitem__, "x", timeout=2)

    def test_a_failing_posted_job_is_logged_and_the_next_still_runs(self):
        runner = uithread.TkRunner(FakeRoot())
        done = []
        runner.post({}.__getitem__, "x")
        runner.post(done.append, 1)
        with self.assertLogs("app.uithread", "ERROR"):
            runner.run_pending()
        self.assertEqual(done, [1])

    def test_the_pump_keeps_going_after_an_error_and_stops_when_closed(self):
        root = FakeRoot()
        runner = uithread.TkRunner(root)
        runner.start(mock.Mock(side_effect=RuntimeError("tick")))
        with self.assertLogs("app.uithread", "ERROR"):
            root.timers.pop()[1]()
        self.assertEqual(len(root.timers), 1)
        runner.close()
        root.timers.pop()[1]()
        self.assertEqual(root.timers, [])

    def test_closing_frees_whoever_waits(self):
        runner = uithread.TkRunner(FakeRoot())       # nobody pumps it
        result = []

        def ask():
            try:
                runner.call(int, timeout=5)
            except RuntimeError as ex:
                result.append(str(ex))
        asker = threading.Thread(target=ask)
        asker.start()
        while runner._jobs.empty():
            pass
        runner.close()
        asker.join(2)
        self.assertEqual(result, ["the program is closing"])
        self.assertFalse(runner.post(int))
        other = []
        t = threading.Thread(target=lambda: other.append(self.assertRaises(RuntimeError, runner.call, int)))
        t.start()
        t.join(2)
        self.assertEqual(len(other), 1)


if __name__ == "__main__":
    unittest.main()
