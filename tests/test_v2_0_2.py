"""v2.0.2: how the window appears (hidden until drawn, then in front), our own title bar with its way back to the
Windows one, and what the page does with both."""
import ast
import os
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from test_v2_window import FakeWebview, programmod, webwindow  # noqa: E402  (imports the app with Windows faked)
from test_v1_2_27 import NODE, FakeEngine  # noqa: E402
from test_v1_2_30_parity import page  # noqa: E402
from app import i18n, uiapi, uischema  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class FakeFrame:
    """Stands for app/winframe.py: records the order of what is asked of Windows."""

    def __init__(self, *, installs=True, cloaks=True):
        self.log, self.installs, self.cloaks = [], installs, cloaks

    def install(self, hwnd):
        self.log.append(("install", hwnd))
        return self.installs

    def cloak(self, hwnd, on):
        self.log.append(("cloak", hwnd, on))
        return self.cloaks

    def bring_to_front(self, hwnd):
        self.log.append(("front", hwnd))
        return True

    def command(self, hwnd, op, edge=""):
        self.log.append(("command", hwnd, op, edge))
        return True


class FakeTimer:
    made: list = []

    def __init__(self, seconds, fn):
        self.seconds, self.fn, self.started, self.cancelled, self.daemon = seconds, fn, False, False, False
        FakeTimer.made.append(self)

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True


class FakeGuard:
    def __init__(self, log, unfinished=False):
        self.log, self._unfinished = log, unfinished

    def unfinished(self):
        return self._unfinished

    def begin(self):
        self.log.append(("begin",))

    def done(self):
        self.log.append(("done",))


def make_window(*, own=True, frame=None, **kw):
    FakeTimer.made = []
    web = FakeWebview()
    frame = frame or FakeFrame()
    spawned = []
    main = webwindow.MainWindow(web.window, web, own_title_bar=own, guard=FakeGuard(frame.log), frame=frame,
                                timer=FakeTimer, spawn=lambda fn, name: spawned.append(fn), **kw)
    return main, frame, web, spawned


def fronts(frame):
    return [x for x in frame.log if x[0] == "front"]


class BeforeShowTests(unittest.TestCase):
    def test_the_frame_is_marked_then_taken_then_the_window_is_hidden(self):
        main, frame, web, _ = make_window()
        main.attach(lambda: True)
        self.assertIn(main.on_before_show, web.window.events.before_show.handlers)
        main.on_before_show()
        self.assertEqual(frame.log, [("begin",), ("install", 99), ("cloak", 99, True)])
        self.assertTrue(main.framed)
        self.assertEqual(main.info(), {"custom_titlebar": True, "maximized": False})

    def test_with_the_windows_title_bar_it_is_only_hidden(self):
        main, frame, _, _ = make_window(own=False)
        main.on_before_show()
        self.assertEqual(frame.log, [("cloak", 99, True)])
        self.assertFalse(main.framed)

    def test_a_frame_that_cannot_be_taken_leaves_no_marker(self):
        main, frame, _, _ = make_window(frame=FakeFrame(installs=False))
        main.on_before_show()
        self.assertEqual(frame.log, [("begin",), ("install", 99), ("done",), ("cloak", 99, True)])
        self.assertFalse(main.framed)

    def test_no_handle_leaves_the_window_alone(self):
        main, frame, web, _ = make_window()
        web.window.native = None
        with self.assertLogs("dct.window", "WARNING"):
            main.on_before_show()
        self.assertEqual(frame.log, [])
        main.on_shown()
        self.assertEqual(FakeTimer.made, [])          # nothing is hidden, so there is nothing to wait for


class RevealTests(unittest.TestCase):
    def test_hidden_until_the_page_says_it_is_drawn(self):
        main, frame, _, _ = make_window()
        main.on_before_show()
        main.on_shown()
        timer = FakeTimer.made[0]
        self.assertEqual((timer.seconds, timer.started, timer.daemon), (webwindow.REVEAL_TIMEOUT, True, True))
        self.assertEqual(fronts(frame), [])
        self.assertNotIn(("cloak", 99, False), frame.log)
        frame.log.clear()
        main.page_ready()
        self.assertEqual(frame.log, [("done",), ("cloak", 99, False), ("front", 99)])
        self.assertTrue(timer.cancelled)

    def test_a_page_that_never_answers_is_shown_by_the_clock(self):
        main, frame, _, _ = make_window()
        main.on_before_show()
        main.on_shown()
        frame.log.clear()
        with self.assertLogs("dct.window", "WARNING"):
            FakeTimer.made[0].fn()
        self.assertEqual(frame.log, [("cloak", 99, False), ("front", 99)])     # no ("done",): the marker stays
        self.assertTrue(main.stuck)
        main.page_ready()                              # only slow after all
        self.assertFalse(main.stuck)
        self.assertEqual(frame.log[-1], ("done",))

    def test_a_clock_that_fires_too_late_to_be_cancelled_changes_nothing(self):
        main, frame, _, _ = make_window()
        main.on_before_show()
        main.on_shown()
        main.page_ready()
        frame.log.clear()
        FakeTimer.made[0].fn()
        self.assertEqual((frame.log, main.stuck), ([], False))

    def test_it_happens_once(self):
        main, frame, _, _ = make_window()
        main.on_before_show()
        main.on_shown()
        main.page_ready()
        frame.log.clear()
        self.assertFalse(main.reveal())
        main.page_ready()
        self.assertEqual(frame.log, [("done",)])

    def test_a_page_quicker_than_the_shown_event(self):
        main, frame, _, _ = make_window()
        main.on_before_show()
        main.page_ready()
        self.assertEqual(fronts(frame), [])            # not on screen yet: there is nothing to focus
        main.on_shown()
        self.assertEqual(fronts(frame), [("front", 99)])
        self.assertEqual(FakeTimer.made, [])

    def test_when_windows_will_not_hide_it_it_is_only_brought_forward(self):
        main, frame, _, _ = make_window(frame=FakeFrame(cloaks=False))
        main.on_before_show()
        frame.log.clear()
        main.on_shown()
        self.assertEqual(frame.log, [("front", 99)])
        self.assertEqual(FakeTimer.made, [])

    def test_show_from_the_tray_brings_a_hidden_or_covered_window_forward(self):
        main, frame, web, spawned = make_window()
        main.on_before_show()
        main.on_shown()
        frame.log.clear()
        main.show_front()                              # asked for while still hidden
        self.assertEqual(web.window.calls[-1], "show")
        self.assertEqual(frame.log, [])                # not on the caller's thread
        spawned.pop()()
        self.assertEqual(frame.log, [("cloak", 99, False), ("front", 99)])
        frame.log.clear()
        main.show_front()
        spawned.pop()()
        self.assertEqual(frame.log, [("front", 99)])


class TitleBarCommandTests(unittest.TestCase):
    def test_commands_and_maximise_messages_need_our_bar(self):
        told = []
        main, frame, _, _ = make_window(own=False, on_maximize=told.append)
        main.on_before_show()
        self.assertFalse(main.command("minimize"))
        main.on_maximized()
        main.on_restored()
        self.assertEqual(told, [])
        self.assertNotIn("command", [x[0] for x in frame.log])

    def test_with_our_bar(self):
        told = []
        main, frame, _, _ = make_window(on_maximize=told.append)
        main.on_before_show()
        self.assertTrue(main.command("resize", "top"))
        self.assertEqual(frame.log[-1], ("command", 99, "resize", "top"))
        main.on_maximized()
        self.assertEqual(main.info(), {"custom_titlebar": True, "maximized": True})
        main.on_restored()
        self.assertEqual(told, [True, False])


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "sub" / "titlebar.pending"
        self.guard = webwindow.TitleBarGuard(self.path)

    def test_the_marker(self):
        self.assertFalse(self.guard.unfinished())
        self.guard.begin()
        self.assertTrue(self.guard.unfinished())
        self.guard.done()
        self.guard.done()
        self.assertFalse(self.guard.unfinished())

    def test_a_folder_that_cannot_be_written_is_only_logged(self):
        with mock.patch.object(Path, "write_text", side_effect=OSError("full")), self.assertLogs("dct.window", "WARNING"):
            self.guard.begin()
        with mock.patch.object(Path, "unlink", side_effect=OSError("busy")), self.assertLogs("dct.window", "WARNING"):
            self.guard.done()

    def program(self, cfg):
        self.saved = []
        return types.SimpleNamespace(cfg=cfg, runner=types.SimpleNamespace(call=lambda fn, *a: fn(*a)),
                                     engine=types.SimpleNamespace(set=lambda k, v: self.saved.append((k, v))))

    def test_a_first_start_uses_our_bar(self):
        for cfg in ({}, {"webui": None}, {"webui": {"native_titlebar": False}}):
            self.assertTrue(webwindow._own_title_bar(self.program(cfg), self.guard))
        self.assertEqual(self.saved, [])

    def test_the_setting_is_respected(self):
        self.assertFalse(webwindow._own_title_bar(self.program({"webui": {"native_titlebar": True}}), self.guard))
        self.assertEqual(self.saved, [])

    def test_a_start_that_never_drew_the_page_falls_back_and_remembers(self):
        self.guard.begin()
        with self.assertLogs("dct.window", "WARNING"):
            self.assertFalse(webwindow._own_title_bar(self.program({}), self.guard))
        self.assertEqual(self.saved, [("webui.native_titlebar", True)])
        self.assertFalse(self.guard.unfinished())

    def test_if_that_cannot_be_saved_the_marker_stays(self):
        self.guard.begin()
        program = self.program({})
        program.engine.set = mock.Mock(side_effect=OSError("read only"))
        with self.assertLogs("dct.window", "WARNING"):
            self.assertFalse(webwindow._own_title_bar(program, self.guard))
        self.assertTrue(self.guard.unfinished())

    def test_a_normally_closed_window_leaves_no_marker_and_a_failed_one_does(self):
        class Web(FakeWebview):
            def __init__(self, fail):
                super().__init__()
                self.fail = fail

            def start(self, **kw):
                for handler in self.window.events.before_show.handlers:
                    handler()
                if self.fail:
                    raise RuntimeError("died")

        program = types.SimpleNamespace(api=object(), closing=lambda: True, window=None, cfg={})
        with mock.patch.object(webwindow.winframe, "install", return_value=True), \
                mock.patch.object(webwindow.winframe, "cloak", return_value=True):
            webwindow.show_window(program, Web(False), marker=self.path)
            self.assertFalse(self.path.exists())
            with self.assertRaises(RuntimeError):
                webwindow.show_window(program, Web(True), marker=self.path)
        self.assertTrue(self.path.exists())

    def test_closing_a_window_whose_page_never_drew_keeps_the_marker(self):
        class Web(FakeWebview):
            def start(self, **kw):
                for handler in self.window.events.before_show.handlers + self.window.events.shown.handlers:
                    handler()
                FakeTimer.made[-1].fn()                  # eight seconds pass, then the user closes it

        program = types.SimpleNamespace(api=object(), closing=lambda: True, window=None, cfg={})
        real = webwindow.MainWindow
        FakeTimer.made = []
        with mock.patch.object(webwindow, "MainWindow", lambda *a, **kw: real(*a, timer=FakeTimer, **kw)), \
                mock.patch.object(webwindow.winframe, "install", return_value=True), \
                mock.patch.object(webwindow.winframe, "cloak", return_value=True), \
                mock.patch.object(webwindow.winframe, "bring_to_front", return_value=True), \
                self.assertLogs("dct.window", "WARNING"):
            webwindow.show_window(program, Web(), marker=self.path)
        self.assertTrue(self.path.exists())


class ProgramAndApiTests(unittest.TestCase):
    def test_the_program_answers_without_a_window(self):
        program = programmod.Program.__new__(programmod.Program)
        program.window = None
        self.assertEqual(program.window_info(), {"custom_titlebar": False, "maximized": False})
        self.assertFalse(program.window_command("minimize"))
        self.assertFalse(program.page_ready())

    def test_the_program_passes_both_on(self):
        program = programmod.Program.__new__(programmod.Program)
        program.window = mock.Mock(info=mock.Mock(return_value={"custom_titlebar": True, "maximized": False}),
                                   command=mock.Mock(return_value=True))
        self.assertTrue(program.window_info()["custom_titlebar"])
        self.assertTrue(program.window_command("resize", "top"))
        program.window.command.assert_called_once_with("resize", "top")
        self.assertTrue(program.page_ready())
        program.window.page_ready.assert_called_once_with()

    def api(self, host=None):
        backend = uiapi.EngineBackend(FakeEngine(), host=host)
        return uiapi.UiApi(backend)

    def host(self):
        self.asked = []
        return types.SimpleNamespace(
            window_info=lambda: {"custom_titlebar": True, "maximized": True},
            window_command=lambda op, edge="": self.asked.append((op, edge)) or True,
            page_ready=lambda: self.asked.append("ready") or True)

    def test_the_page_can_only_ask_for_the_listed_window_operations(self):
        api = self.api(self.host())
        for op in uiapi.WINDOW_OPS:
            self.assertEqual(api.action("window", {"op": op}), {"ok": True})
        self.assertEqual(api.action("window", {"op": "resize", "edge": "topleft"}), {"ok": True})
        self.assertEqual(self.asked[-1], ("resize", "topleft"))
        count = len(self.asked)
        for bad in ({}, {"op": "move"}, {"op": "destroy"}, {"op": "drag", "edge": 5}, {"op": ["drag"]}):
            self.assertFalse(api.action("window", bad)["ok"], bad)
        self.assertEqual(len(self.asked), count)

    def test_ready_and_window_state_reach_the_page(self):
        api = self.api(self.host())
        self.assertEqual(api.action("ui_ready", {}), {"ok": True})
        self.assertEqual(self.asked, ["ready"])
        self.assertEqual(api.get_state()["meta"]["window"], {"custom_titlebar": True, "maximized": True})

    def test_without_a_window_nothing_breaks(self):
        api = self.api()
        self.assertEqual(api.get_state()["meta"]["window"], {"custom_titlebar": False, "maximized": False})
        self.assertFalse(api.action("window", {"op": "minimize"})["ok"])
        self.assertFalse(api.action("ui_ready", {})["ok"])

    def test_the_title_bar_setting(self):
        self.assertIs(uischema.WEBUI_DEFAULTS["native_titlebar"], False)
        api = self.api()
        self.assertTrue(api.set("native_titlebar", True)["ok"])
        self.assertIs(api._backend.engine.cfg["webui"]["native_titlebar"], True)
        self.assertFalse(api.set("native_titlebar", "yes")["ok"])
        text = (ROOT / "app" / "webui" / "i18n.js").read_text(encoding="utf-8")   # the page's words: every language
        for key in ("native_titlebar:", "native_titlebar_d:", "win_minimize:", "win_maximize:", "win_restore:",
                    "win_close:"):
            self.assertEqual(text.count(key), len(i18n.STRINGS), key)


@unittest.skipUnless(NODE, "node is not installed")
class TitleBarPageTests(unittest.TestCase):
    # a press on an element: `has` lists the selectors its closest() finds
    PRESS = """const press = (has, extra) => { const ev = Object.assign({ button: 0, detail: 1, prevented: false,
        preventDefault() { this.prevented = true; },
        target: { closest: (sel) => (sel in has ? { dataset: has[sel] } : null) } }, extra || {}); return ev; };
      const tick = () => new Promise((r) => setTimeout(r, 0));"""

    def test_presses_on_the_bar(self):
        out = page(self.PRESS + """
          const got = [];
          const run = async (has, extra) => { log.length = 0; const ev = press(has, extra); T.onWindowDown(ev); await tick();
            got.push([log.slice(), ev.prevented]); };
          await run({ "[data-drag]": {} });
          await run({ "[data-drag]": {} }, { detail: 2 });
          await run({ "[data-edge]": { edge: "topright" } });
          await run({ "[data-win]": { win: "close" } });
          await run({ "[data-drag]": {} }, { button: 2 });
          await run({});
          return got;""")
        self.assertEqual(out, [
            [[["window", {"op": "drag"}]], True],
            [[["window", {"op": "maximize"}]], True],
            [[["window", {"op": "resize", "edge": "topright"}]], True],
            [[], True],
            [[], False],
            [[], False],
        ])

    def test_the_buttons(self):
        out = page(self.PRESS + """
          for (const op of ["minimize", "maximize", "close"]) T.onClick(press({ "[data-win]": { win: op } }));
          await tick();
          return log;""")
        self.assertEqual(out, [["window", {"op": "minimize"}], ["window", {"op": "maximize"}], ["window", {"op": "close"}]])

    def test_the_bar_follows_what_the_program_says(self):
        out = page("""
          const set = classes();
          const button = (op) => ({ dataset: { win: op }, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; } });
          const buttons = ["minimize", "maximize", "close"].map(button), ver = {};
          document = { documentElement: { classList: set }, querySelectorAll: () => buttons };
          els["#tbVer"] = ver; S.cfg.ui_lang = "en"; S.status.version = "9.9.9"; S.meta = {};
          const seen = () => [set.list().sort(), buttons.map((b) => b.title || ""), ver.textContent || ""];
          const out = [];
          T.paintWindow(); out.push(seen());
          S.meta.window = { custom_titlebar: true, maximized: false }; T.paintWindow(); out.push(seen());
          const handled = T.programMessage({ window_maximized: true }); out.push(seen());
          out.push([handled, S.meta.window]);
          return out;""")
        self.assertEqual(out[0], [[], ["", "", ""], ""])
        self.assertEqual(out[1], [["framed"], [i18n_js("en", k) for k in ("win_minimize", "win_maximize", "win_close")],
                                  "v9.9.9"])
        self.assertEqual(out[2][0], ["framed", "maximized"])
        self.assertEqual(out[2][1][1], i18n_js("en", "win_restore"))
        self.assertEqual(out[3], [True, {"custom_titlebar": True, "maximized": True}])

    def test_drawn_is_said_once_even_without_animation_frames(self):
        out = page("""
          let frames = 0;
          document = { images: [{ decode: () => Promise.reject(new Error("broken picture")) }, {}] };
          await T.announceReady();
          await new Promise((r) => setTimeout(r, 200));
          const quiet = log.slice();
          log.length = 0; requestAnimationFrame = (f) => { frames++; setTimeout(f, 0); };
          await T.announceReady();
          await new Promise((r) => setTimeout(r, 200));
          return { quiet, both: log, frames };""")
        self.assertEqual(out, {"quiet": [["ui_ready", {}]], "both": [["ui_ready", {}]], "frames": 2})

    def test_a_picture_that_never_loads_does_not_hold_the_window_back(self):
        out = page("""
          document = { images: [{ decode: () => new Promise(() => {}) }] };
          const t0 = Date.now(); await T.announceReady();
          await new Promise((r) => setTimeout(r, 200));
          return { said: log, quick: Date.now() - t0 < 4000 };""")
        self.assertEqual(out, {"said": [["ui_ready", {}]], "quick": True})

    def test_the_lists_scroll_inside_their_frame(self):
        out = page("""
          const feed = node(), hfeed = node();
          view.querySelector = (q) => ({ "#feed": feed, "#hfeed": hfeed }[q] || null);
          return ["live", "history", "settings", "home"].map((p) => { S.page = p; const s = T.scroller();
            return s === feed ? "feed" : s === hfeed ? "hfeed" : s === view ? "view" : "?"; });""")
        self.assertEqual(out, ["feed", "hfeed", "view", "view"])
        html = page("""S.history = []; S.historyLoaded = true;
          return [T.renderLive(), T.history.renderHistory()];""")
        self.assertIn('<div class="pane"><div class="feed" id="feed">', html[0])
        self.assertIn('<div class="pane"><div class="feed" id="hfeed">', html[1])


def i18n_js(lang: str, key: str) -> str:
    """A string of the page, read from i18n.js (English comes first there)."""
    text = (ROOT / "app" / "webui" / "i18n.js").read_text(encoding="utf-8")
    return re.findall(r'\b%s: "([^"]*)"' % key, text)[("en", "es").index(lang)]


class StyleTests(unittest.TestCase):
    css = (ROOT / "app" / "webui" / "ui.css").read_text(encoding="utf-8")

    def test_the_bar_takes_room_only_when_it_is_ours(self):
        self.assertIn("--bar: 0px", self.css)
        self.assertRegex(self.css, r":root\.framed \{[^}]*--bar: 34px")
        self.assertRegex(self.css, r"\.titlebar[^{]*\{[^}]*display: none")

    def test_scroll_bars_can_be_seen(self):
        self.assertRegex(self.css, r"::-webkit-scrollbar \{[^}]*width: 11px")
        self.assertIn("color-scheme: dark", self.css)


class NoDotNetPropertyTests(unittest.TestCase):
    """Setting a property of the .NET window from a worker thread froze 2.0.0."""

    def test_nothing_is_assigned_on_the_window_or_its_native_form(self):
        bad = []
        for path in sorted((ROOT / "app").rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for target in targets:
                        if not isinstance(target, ast.Attribute):
                            continue
                        owner = target.value
                        name = getattr(owner, "attr", getattr(owner, "id", ""))
                        if target.attr == "on_top" or name in ("native", "window"):
                            bad.append(f"{path.name}:{node.lineno}")
        self.assertEqual(bad, [])

    def test_the_form_is_only_asked_for_its_handle(self):
        uses = []
        for path in sorted((ROOT / "app").rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Attribute) and node.attr == "native":
                    uses.append(path.name)
        self.assertEqual(uses, ["webwindow.py"])


if __name__ == "__main__":
    unittest.main()
