"""v2.0.0: the launcher (app/webwindow.py), the two Tk helpers and what the page does with the program's messages."""
import ctypes
import os
import queue
import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# app/dota.py and app/winkeys.py need Windows modules to import; every use of them is faked below anyway.
if sys.platform != "win32" and "winreg" not in sys.modules:
    winreg_stub = types.ModuleType("winreg")
    winreg_stub.HKEY_CURRENT_USER, winreg_stub.HKEY_LOCAL_MACHINE = 0, 1
    sys.modules["winreg"] = winreg_stub
if hasattr(ctypes, "WinDLL"):
    from app import calibrator, composebox, webwindow  # noqa: E402
    from app import program as programmod  # noqa: E402
else:
    with mock.patch.object(ctypes, "WinDLL", mock.MagicMock(), create=True), \
            mock.patch.object(ctypes, "windll", mock.MagicMock(), create=True):
        from app import calibrator, composebox, webwindow  # noqa: E402
        from app import program as programmod  # noqa: E402
from app import i18n, portraits, uiapi  # noqa: E402
from test_v1_2_27 import NODE, FakeEngine, node_eval  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class PageUrlTests(unittest.TestCase):
    def test_file_addresses(self):
        self.assertEqual(webwindow.page_url("C:\\Apps\\Dota Translator\\index.html"),
                         "file:///C:/Apps/Dota%20Translator/index.html#app")
        self.assertEqual(webwindow.page_url("\\\\server\\share\\index.html"), "file://server/share/index.html#app")
        self.assertEqual(webwindow.page_url("/opt/a#b/index.html"), "file:///opt/a%23b/index.html#app")

    def test_the_page_it_opens_exists(self):
        self.assertTrue((ROOT / "app" / "webui" / "index.html").is_file())


class FakeEvent:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self


class FakeWebWindow:
    def __init__(self):
        self.events = types.SimpleNamespace(**{n: FakeEvent() for n in
                                               ("closing", "before_show", "shown", "before_load", "loaded", "minimized", "maximized", "restored")})
        self.calls, self.found, self.native_handle_reads = [], None, []
        self.native = types.SimpleNamespace(
            Handle=types.SimpleNamespace(ToInt64=lambda: self.native_handle_reads.append(True) or 99)
        )

    def __setattr__(self, name, value):
        if name == "on_top":
            self.calls.append(("on_top", value))
        object.__setattr__(self, name, value)

    def show(self):
        self.calls.append("show")

    def hide(self):
        self.calls.append("hide")

    def restore(self):
        self.calls.append("restore")

    def maximize(self):
        self.calls.append("maximize")

    def destroy(self):
        self.calls.append("destroy")

    def create_file_dialog(self, kind, **kw):
        self.calls.append(("dialog", kind, kw))
        return self.found


class FakeWebview:
    FileDialog = types.SimpleNamespace(FOLDER="folder", SAVE="save")

    def __init__(self):
        self.window, self.created, self.started = FakeWebWindow(), None, None

    def create_window(self, title, **kw):
        self.created = (title, kw)
        return self.window

    def start(self, **kw):
        self.started = kw


class MainWindowTests(unittest.TestCase):
    def setUp(self):
        self.web = FakeWebview()
        self.main = webwindow.MainWindow(self.web.window, self.web)

    def test_nothing_is_asked_of_a_window_that_is_not_there_yet(self):
        self.main.show_front()
        self.assertEqual(self.web.window.calls, [])

    def test_shown_event_only_marks_visibility_and_does_not_touch_winforms_from_its_worker(self):
        self.main.on_shown()
        self.assertTrue(self.main.shown.is_set())
        self.assertEqual(self.web.window.calls, [])
        self.assertEqual(self.web.window.native_handle_reads, [])

    def front(self):
        self.web.window.calls.clear()
        self.main.show_front()
        return [c for c in self.web.window.calls if isinstance(c, str)]

    def test_show_restores_only_what_was_minimised(self):
        self.main.on_shown()
        self.assertEqual(self.front(), ["show"])
        self.main.on_minimized()
        self.assertEqual(self.front(), ["show", "restore"])
        self.main.on_restored()
        self.assertEqual(self.front(), ["show"])

    def test_a_maximised_window_comes_back_maximised(self):
        self.main.on_shown()
        self.main.on_maximized()
        self.main.on_minimized()
        self.assertEqual(self.front(), ["show", "restore", "maximize"])
        self.main.on_maximized()
        self.assertEqual(self.front(), ["show"])

    def test_a_window_that_fails_is_only_logged(self):
        self.main.on_shown()
        self.web.window.show = mock.Mock(side_effect=RuntimeError("gone"))
        with self.assertLogs("dct.window", "WARNING"):
            self.main.show_front()

    def test_file_dialogs(self):
        self.assertIsNone(self.main.pick_folder())                  # cancelled
        self.web.window.found = ("C:\\Games\\dota",)
        self.assertEqual(self.main.pick_folder(), "C:\\Games\\dota")
        self.web.window.found = "C:\\x.csv"
        self.assertEqual(self.main.save_path("chat.csv"), "C:\\x.csv")
        self.assertEqual(self.web.window.calls[-1],
                         ("dialog", "save", {"save_filename": "chat.csv", "file_types": ("CSV (*.csv)",)}))

    def test_the_window_is_built_on_the_local_page_and_edge_only(self):
        program = types.SimpleNamespace(api=object(), closing=lambda: True, window=None)
        webwindow.show_window(program, self.web)
        title, kw = self.web.created
        self.assertTrue(title.startswith("Dota Chat Translator"))
        self.assertTrue(kw["url"].startswith("file:") and kw["url"].endswith("app/webui/index.html#app"))
        self.assertIs(kw["js_api"], program.api)
        self.assertEqual(self.web.window.events.closing.handlers, [program.closing])
        self.assertEqual(self.web.started["gui"], "edgechromium")
        self.assertFalse(self.web.started["debug"])
        self.assertNotIn("http_server", self.web.started)
        self.assertIsInstance(program.window, webwindow.MainWindow)

    def test_a_missing_page_is_an_error_not_a_blank_window(self):
        with self.assertRaises(FileNotFoundError):
            webwindow.show_window(types.SimpleNamespace(), self.web, index=str(ROOT / "nowhere.html"))


class FakeProgram:
    def __init__(self, fail=None):
        self.cfg, self.fail, self.calls = {"gsi_port": 3000}, fail, []
        self.engine = types.SimpleNamespace(events=queue.Queue())
        self.api, self.window = object(), None

    def start(self, runner):
        self.calls.append(("start", threading.current_thread().name))
        if self.fail:
            raise self.fail
        runner.start()                      # as Program.start does, last

    def release(self):
        self.calls.append(("release", threading.current_thread().name))

    def shutdown(self):
        self.calls.append(("shutdown",))

    def closing(self):
        return True


class FakeTkRoot:
    def __init__(self):
        self.jobs, self.done, self.destroyed_on = [], threading.Event(), None

    def after(self, _ms, fn):
        self.jobs.append(fn)

    def mainloop(self):
        while not self.done.is_set():
            jobs, self.jobs = self.jobs, []
            for job in jobs:
                job()
            self.done.wait(0.002)

    def quit(self):
        self.done.set()

    def destroy(self):
        self.destroyed_on = threading.current_thread().name


class Guard:
    def __init__(self):
        self.listener = None

    def listen(self, fn):
        self.listener = fn


class RunTests(unittest.TestCase):
    def setUp(self):
        self.errors = mock.patch.object(webwindow, "_show_error").start()
        self.ask = mock.patch.object(webwindow, "_ask_webview2").start()
        self.addCleanup(mock.patch.stopall)
        self.web, self.guard = FakeWebview(), Guard()

    def run_app(self, program, loader=None):
        self.root = FakeTkRoot()
        self.thread = webwindow.TkThread(program, make_root=lambda: self.root, show_error=self.errors)
        code = webwindow.run(program.cfg, self.guard, program=program, tk_thread=self.thread,
                             loader=loader or (lambda: (self.web, "edgechromium")))
        self.assertFalse(self.thread._thread.is_alive(), "the Tk thread must be gone")
        return code

    def test_a_normal_run(self):
        program = FakeProgram()
        self.assertEqual(self.run_app(program), 0)
        self.assertIsNotNone(self.web.started)
        self.assertEqual([c[0] for c in program.calls], ["start", "shutdown", "release"])
        self.assertEqual({c[1] for c in program.calls if len(c) > 1}, {"tk"})
        self.assertEqual(self.root.destroyed_on, "tk")
        self.guard.listener()                                      # another launch asks the window to show
        self.assertEqual(program.engine.events.get_nowait(), ("tray", "open"))
        self.errors.assert_not_called()

    def test_without_webview2_no_window_is_opened(self):
        program = FakeProgram()
        self.assertEqual(self.run_app(program, lambda: (self.web, "mshtml")), 1)
        self.assertIsNone(self.web.created)
        self.ask.assert_called_once_with(self.root)
        self.assertIn(("shutdown",), program.calls)

    def test_a_window_library_that_does_not_load_is_told(self):
        def broken():
            raise ImportError("no .NET")
        with self.assertLogs("dct.window", "ERROR"):
            self.assertEqual(self.run_app(FakeProgram(), broken), 1)
        self.assertIn("no .NET", self.errors.call_args.args[1])
        self.ask.assert_not_called()

    def test_a_window_that_fails_to_open_is_told(self):
        self.web.start = mock.Mock(side_effect=RuntimeError("boom"))
        with self.assertLogs("dct.window", "ERROR"):
            self.assertEqual(self.run_app(FakeProgram()), 1)
        self.assertIn("boom", self.errors.call_args.args[1])

    def test_a_busy_port_is_told_once_and_ends_the_program(self):
        program = FakeProgram(fail=OSError("in use"))
        with self.assertLogs("dct.window", "ERROR"):
            self.assertEqual(self.run_app(program), 1)
        self.assertIsNone(self.web.created)
        self.errors.assert_called_once()
        self.assertIn("3000", self.errors.call_args.args[1])
        self.assertEqual(self.root.destroyed_on, "tk")

    def test_a_busy_port_does_not_leave_the_program_hanging_with_the_real_program(self):
        """The Tk side never serves jobs after a failed start: closing must not wait for one to time out."""
        engine = mock.Mock()
        engine.start.side_effect = OSError("in use")
        program = programmod.Program({"gsi_port": 3000, "ui_lang": "en"}, engine_factory=lambda root, cfg: engine)
        began = time.monotonic()
        with self.assertLogs("dct.window", "ERROR"), mock.patch.object(programmod, "set_lang"):
            self.assertEqual(self.run_app(program), 1)
        self.assertLess(time.monotonic() - began, 5)
        engine.shutdown.assert_called_once()

    def test_no_tk_at_all(self):
        def make_root():
            raise RuntimeError("no display")
        program = FakeProgram()
        thread = webwindow.TkThread(program, make_root=make_root)
        with self.assertLogs("dct.window", "ERROR"):
            code = webwindow.run(program.cfg, self.guard, program=program, tk_thread=thread,
                                 loader=lambda: (self.web, "edgechromium"))
        self.assertEqual(code, 1)
        self.assertEqual(program.calls, [("shutdown",)])

    def test_the_webview2_question_exists_in_both_languages(self):
        for lang in ("en", "es"):
            self.assertIn("WebView2", i18n.STRINGS[lang]["err_webview2"])
            self.assertIn("{err}", i18n.STRINGS[lang]["err_window"])
            self.assertIn("{path}", i18n.STRINGS[lang]["err_window"])


class ComposeBoxTests(unittest.TestCase):
    def test_the_language_choice_round_trips(self):
        for code in ("auto", "ru", "es"):
            self.assertEqual(composebox.chosen_language(composebox.language_choice(code)), code)

    def box(self, text, choice):
        box = composebox.ComposeBox.__new__(composebox.ComposeBox)
        box.engine, box.mode, box.win = mock.Mock(), "all", mock.Mock()
        box.entry, box.v_lang = mock.Mock(), mock.Mock()
        box.entry.get.return_value, box.v_lang.get.return_value = text, choice
        return box

    def test_enter_sends_what_was_typed(self):
        with mock.patch.object(composebox, "winkeys") as keys:
            box = self.box("  hello  ", composebox.language_choice("ru"))
            box._submit()
        box.engine.compose.assert_called_once_with("hello", "ru", "all")
        box.win.withdraw.assert_called_once()
        keys.focus_window.assert_called_once_with(keys.dota_hwnd())

    def test_the_team_language_is_left_to_the_engine(self):
        with mock.patch.object(composebox, "winkeys"):
            box = self.box("hi", composebox.language_choice("auto"))
            box._submit()
        box.engine.compose.assert_called_once_with("hi", None, "all")

    def test_an_empty_box_only_closes(self):
        with mock.patch.object(composebox, "winkeys"):
            box = self.box("   ", composebox.language_choice("auto"))
            box._submit()
        box.engine.compose.assert_not_called()
        box.win.withdraw.assert_called_once()


class CalibrationRuleTests(unittest.TestCase):
    def test_only_changes_are_saved(self):
        values = dict(portraits.DEFAULT_TOPBAR)
        self.assertEqual(calibrator.changed_from_default(values), {})
        key = next(iter(values))
        values[key] += 1
        self.assertEqual(calibrator.changed_from_default(values), {key: values[key]})

    def test_bottom_stays_below_top(self):
        values = {"top": 20, "bottom": 22}
        self.assertTrue(calibrator.keep_minimum_height(values))
        self.assertEqual(values["bottom"], 26)
        self.assertFalse(calibrator.keep_minimum_height(values))


class ProgramQueueTests(unittest.TestCase):
    def backend(self, events):
        return uiapi.EngineBackend(FakeEngine(), events=events)

    def test_page_messages_and_lines_come_from_the_program_queue(self):
        mine = queue.Queue()
        backend = self.backend(mine)
        backend.engine.events.put(("record", {"original": "not for the page"}))
        mine.put(("record", {"original": "gg", "direction": "in"}))
        mine.put(("page", {"compose_result": "sent"}))
        out = backend.drain()
        self.assertEqual(out[0]["text"], "gg")
        self.assertEqual(out[1:], [{"compose_result": "sent"}])
        self.assertEqual(backend.engine.events.qsize(), 1)

    def test_start_hotkeys_asks_the_program(self):
        host = types.SimpleNamespace(apply_hotkeys=lambda: ["x (ctrl+enter)"])
        backend = uiapi.EngineBackend(FakeEngine(), host=host)
        backend.start_hotkeys()
        self.assertFalse(backend._hotkeys_state()["ok"])


@unittest.skipUnless(NODE, "node is not installed")
class PageMessageTests(unittest.TestCase):
    def poll(self, messages, extra="null"):
        code = """await (async () => {
          const api = root => root;
          bridge.poll = async () => (%s);
          const calls = [];
          bridge.action = async (name, args) => { calls.push([name, args]); return { ok: true }; };
          const S = ui._test.S; S.cfg.ui_lang = "en"; S.feed = [];
          await ui._test.pollChat();
          return { compose: S.compose, update: S.updateMsg || "", feed: S.feed.length, calls, extra: %s };
        })()""" % (messages, extra)
        return node_eval(code)

    def test_a_copy_the_program_made_is_not_copied_again(self):
        r = self.poll('[{ composed: true, copy: true, copied: true, translation: "привет", tgt: "ru" }]')
        self.assertEqual(r["compose"]["tone"], "green")
        self.assertIn("привет", r["compose"]["text"])
        self.assertEqual(r["calls"], [])
        self.assertEqual(r["feed"], 0)

    def test_a_copy_that_failed_says_so(self):
        r = self.poll('[{ composed: true, copy: true, copied: false, translation: "abc", tgt: "ru" }]')
        self.assertEqual(r["compose"]["tone"], "red")
        self.assertIn("abc", r["compose"]["text"])

    def test_sent_and_not_sent_from_the_game(self):
        sent = self.poll('[{ compose_result: "sent" }]')["compose"]
        self.assertEqual((sent["tone"], sent["text"]), ("green", i18n.STRINGS["en"]["compose_sent"]))
        not_sent = self.poll('[{ compose_result: "not_sent" }]')["compose"]
        self.assertEqual((not_sent["tone"], not_sent["text"]), ("yellow", i18n.STRINGS["en"]["compose_send_not_sent"]))

    def test_download_progress_and_restart_are_shown(self):
        self.assertIn("40", self.poll("[{ update_progress: 40 }]")["update"])
        self.assertIn("0", self.poll("[{ update_progress: 0 }]")["update"])
        self.assertEqual(self.poll("[{ update_restarting: true }]")["update"], i18n.STRINGS["en"]["update_restarting"])

    def test_messages_never_become_chat_lines(self):
        r = self.poll('[{ update_available: { version: "9.0.0", notes: "", can_self_update: true } }, '
                      '{ update_failed: "x" }, { compose_result: "sent" }, '
                      '{ name: "Axe", text: "gg", translation: "gg", lang: "en" }]')
        self.assertEqual(r["feed"], 1)

    def test_the_app_window_waits_for_the_program_however_long_it_takes(self):
        r = node_eval("""await (async () => {
          location = { hash: "#app", protocol: "file:", search: "" };
          addEventListener = () => {};
          let waits = 0;
          const real = setTimeout;
          setTimeout = (fn) => { waits += 1; if (waits === 120) pywebview = { api: { get_state: () => 1 } }; return real(fn, 0); };
          await bridge.ready();
          return { waits, mock: bridge.isMock() };
        })()""")
        self.assertEqual(r, {"waits": 120, "mock": False})

    def test_a_plain_file_stays_on_the_sample_data(self):
        r = node_eval("""await (async () => {
          location = { hash: "", protocol: "file:", search: "" };
          await bridge.ready();
          return bridge.isMock();
        })()""")
        self.assertTrue(r)


if __name__ == "__main__":
    unittest.main()
