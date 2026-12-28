"""v1.2.30: behaviour the window interface was missing compared with the classic window, found by comparing the two
line by line. One test per fix, plus the drawing of long chat lists.

AI6  the message box: one line per typed message, the answer only copies it, and it says whether copying worked
AI7  chat lines say who spoke the way the classic window does; History never names a hero
AI8  settings and buttons answer like the classic ones (keys, hotkeys, integration, portraits, ignore list)
AI9  the page: redraws keep what is being typed, one click never answers two questions, the keyboard works
AI10 long chat lists are drawn cheaply and look the same
AI11 the lists keep following the newest line, and stay put while older lines are read
"""
import json
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_engine_phase_a import bare_engine  # noqa: E402,F401  (installs the platform stubs app.core needs)
from test_v1_2_27 import NODE, make_api, node_eval, read  # noqa: E402
from test_v1_2_29 import make_api as make_history_api  # noqa: E402

from app import uiapi, uischema  # noqa: E402

MASK = uischema.MASK

REC = {"id": 7, "direction": "in", "channel": "team", "player_id": 3, "player_name": "Glodar", "src_lang": "ru",
       "tgt_lang": "en", "original": "привет", "translated": "hi", "ts": "2026-12-20T21:14:05", "hero_name": "pudge"}


class ComposedMessageTests(unittest.TestCase):
    OUT = {**REC, "direction": "out", "channel": "", "tgt_lang": "es", "translated": "hola"}

    def poll(self, mode, enabled=True):
        engine, _, api = make_api()
        engine.cfg["compose_enabled"] = enabled
        engine.events.put(("composed", (self.OUT, mode)))       # the engine sends these two, in this order
        engine.events.put(("record", self.OUT))
        return api.poll()

    def test_a_typed_message_is_one_line_and_one_answer(self):
        out = self.poll("copy")
        self.assertEqual([bool(m.get("composed")) for m in out], [True, False])
        self.assertEqual(out[0], {"composed": True, "copy": True, "translation": "hola", "tgt": "es"})

    def test_the_answer_is_copied_unless_the_game_box_types_it(self):
        self.assertFalse(self.poll("team")[0]["copy"])
        self.assertTrue(self.poll("team", enabled=False)[0]["copy"])      # writing from the game is off: copy only


class SpeakerLabelTests(unittest.TestCase):
    def name(self, live=False, lang="en", **kw):
        return uiapi.chat_line({**REC, **kw}, uiapi.classic_t(lang), live=live)["name"]

    def test_own_lines_are_named_in_the_window_language(self):
        line = uiapi.chat_line({**REC, "direction": "out"}, uiapi.classic_t("es"))
        self.assertEqual((line["name"], line["color"]), ("Tú", "#e8643c"))
        engine, _, api = make_api()
        engine.cfg["ui_lang"] = "es"
        engine.events.put(("record", {**REC, "direction": "out"}))
        self.assertEqual(api.poll()[0]["name"], "Tú")

    def test_voice_lines_name_the_seat_the_program_and_the_other_speakers(self):
        self.assertEqual(self.name(direction="voice", player_id=None), "Voice")
        self.assertEqual(self.name(direction="voice", voice_app="discord.exe", speakers=[1, 2, 3]), "Voice · discord.exe +2")
        self.assertEqual(self.name(direction="voice", speakers=[3]), self.name(player_name=""))   # the seat colour

    def test_the_live_list_adds_the_hero_and_the_estimate_note_but_history_never_does(self):
        note = uiapi.classic_t("en")("metadata_fallback")
        live = self.name(live=True, metadata_confidence="fallback")
        self.assertEqual(live, f"Glodar · Pudge · {note}")
        self.assertEqual(self.name(live=False, metadata_confidence="fallback"), "Glodar")
        engine, _, api = make_history_api()
        engine.history.rows[0]["metadata_confidence"] = "fallback"
        self.assertEqual([r["name"] for r in api.action("history", {})["rows"]], ["Old", "New"])

    def test_the_live_poll_is_the_live_form(self):
        engine, _, api = make_api()
        engine.events.put(("record", REC))
        self.assertEqual(api.poll()[0]["name"], "Glodar · Pudge")

    def test_channel_chip_and_saved_mark(self):
        line = uiapi.chat_line
        self.assertEqual([line({**REC, "channel": c})["channel"] for c in ("team", "allies", "all", "", None)],
                         ["allies", "allies", "all", "", ""])
        self.assertTrue(line(REC)["saved"])
        self.assertFalse(line({**REC, "id": None})["saved"])      # History is off, or a test line


class SettingsParityTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("app.ai.encrypt_key", lambda value: "ENC:" + value if value else "")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_an_emptied_key_field_removes_the_key(self):
        engine, backend, api = make_api()
        self.assertEqual(backend.settings()["api_key"], MASK)
        out = api.set("api_key", "")
        self.assertTrue(out["ok"] and out["refresh"])
        self.assertEqual(engine.cfg["ai_keys_enc"]["gemini"], "")
        self.assertEqual(backend.settings()["api_key"], "")

    def test_a_new_key_is_stored_and_never_read_back(self):
        engine, backend, api = make_api()
        self.assertTrue(api.set("api_key", "  sk-new  ")["refresh"])
        self.assertEqual(engine.cfg["ai_keys_enc"]["gemini"], "ENC:sk-new")
        self.assertEqual(backend.settings()["api_key"], MASK)

    def test_the_mask_is_never_stored_as_a_key(self):
        engine, _, api = make_api()
        api.set("api_key", MASK)
        self.assertFalse(api.set("api_key", MASK + "x")["ok"])
        self.assertEqual(engine.cfg["ai_keys_enc"]["gemini"], "BLOB")
        self.assertEqual(engine.calls, [])

    def test_the_sign_in_message_is_dropped_with_its_service(self):
        _, backend, api = make_api()
        backend._ai.state, backend._ai.text = "fail", "no"
        api.set("translator_engine", "google")
        self.assertEqual((backend._ai.state, backend._ai.text), ("idle", ""))
        backend._ai.state, backend._ai.text = "waiting", "open the browser"
        api.set("translator_engine", "gemini")
        self.assertEqual(backend._ai.state, "waiting")            # a running sign-in is still running

    def test_switching_writing_from_the_game_registers_or_releases_the_keys_at_once(self):
        host = mock.Mock()
        host.apply_hotkeys.return_value = []
        engine, _, api = make_api(host=host)
        self.assertEqual(api.set("compose_enabled", False), {"ok": True, "refresh": True})
        self.assertEqual(api.set("compose_enabled", True), {"ok": True, "refresh": True})
        self.assertEqual(host.apply_hotkeys.call_count, 2)
        self.assertTrue(engine.cfg["compose_enabled"])

    def test_the_switch_works_without_a_program_around_the_page(self):
        _, _, api = make_api()
        self.assertEqual(api.set("compose_enabled", True), {"ok": True, "refresh": True})

    def test_a_bad_hotkey_is_named(self):
        host = mock.Mock()
        host.parse_hotkey.side_effect = ValueError("unknown key")      # what Windows' own reading of the text says
        engine, _, api = make_api(host=host)
        out = api.action("hotkeys_apply", {"team": "ctrl+nothing", "all": "ctrl+shift+y"})
        self.assertEqual(out, {"ok": False, "text": "✗ ctrl+nothing: unknown key"})
        self.assertEqual(engine.calls, [])
        host.apply_hotkeys.assert_not_called()

    def test_integration_messages_stay_until_read(self):
        engine, _, api = make_api()
        self.assertEqual(api.action("gsi_install", {}),
                         {"ok": True, "text": uiapi.classic_t("en")("installed_ok"), "dialog": True})

        def refuse():
            raise PermissionError("access denied")
        engine.uninstall_gsi = refuse
        self.assertEqual(api.action("gsi_uninstall", {}), {"ok": False, "error": "access denied", "dialog": True})

    def test_history_sends_each_portrait_once(self):
        engine, _, api = make_history_api()
        engine.history.rows = engine.history.rows * 40
        out = api.action("history", {})
        self.assertEqual(len(out["icons"]), 1)
        self.assertEqual({r["icon"] for r in out["rows"]}, {0})

    def test_a_long_ignore_list_from_the_classic_window_is_accepted(self):
        engine, _, api = make_api()
        words = ", ".join(f"w{i}" for i in range(300))
        self.assertTrue(api.set("ignore_messages", words)["ok"])
        self.assertEqual(len(engine.cfg["ignore_messages"]), 300)
        self.assertFalse(api.set("ignore_messages", ", ".join(f"w{i}" for i in range(uischema.MAX_IGNORED + 1)))["ok"])

    def test_changing_the_language_says_a_restart_is_needed(self):
        self.assertEqual(next(s for s in uischema.SETTINGS_LIST if s["key"] == "ui_lang")["note"], "restart_note")


# A page without a browser: just enough of the document for the functions under test.
FAKES = r"""
  const T = ui._test, S = T.S, log = [];
  const classes = () => { const set = new Set(); return { add: (c) => set.add(c), remove: (c) => set.delete(c),
    toggle: (c, on) => (on ? set.add(c) : set.delete(c)), contains: (c) => set.has(c), list: () => [...set] }; };
  const node = (extra) => { let html = ""; const n = Object.assign({ dataset: {}, classList: classes(), children: [],
    querySelectorAll: () => [], querySelector: () => null, contains: () => false, scrollTop: 0, scrollHeight: 0, clientHeight: 0,
    insertAdjacentHTML(_w, h) { html += h; this.children.push(node()); } }, extra || {});
    Object.defineProperty(n, "innerHTML", { get: () => html, set: (v) => { html = v; n.writes = (n.writes || 0) + 1; if (n.onWrite) n.onWrite(); } });
    return n; };
  const toastBox = node(), view = node(), els = { "#toast": toastBox };
  T.setDom((q) => els[q] || null, view);
  bridge.set = async (k, v) => { log.push(["set", k, v]); return { ok: true }; };
  bridge.action = async (n, a) => { log.push([n, a]); return { ok: true }; };
"""


def page(body: str):
    return node_eval("(async () => {" + FAKES + body + "})()")


@unittest.skipUnless(NODE, "node is not installed")
class ChatPageTests(unittest.TestCase):
    def test_a_new_live_line_redraws_the_list_only(self):
        out = page("""const feed = node(); view.querySelector = (q) => (q === "#feed" ? feed : null);
          S.page = "live"; S.draft = "half typed";
          T.addChat({ name: "A", text: "one", translation: "uno" });
          return { feed: feed.innerHTML.includes("uno"), view: view.writes || 0, draft: S.draft };""")
        self.assertEqual(out, {"feed": True, "view": 0, "draft": "half typed"})

    def test_a_long_list_is_marked_and_a_short_one_is_not(self):
        out = page("""const feed = node(); view.querySelector = (q) => (q === "#feed" ? feed : null); S.page = "live";
          const seen = [];
          for (let i = 1; i <= 101; i++) { T.addChat({ name: "A", text: "x" + i }); if (i >= 100) seen.push(feed.classList.contains("long")); }
          S.feed = []; T.addChat({ name: "A", text: "again" }); seen.push(feed.classList.contains("long"));
          S.history = Array.from({ length: 101 }, () => T.history.toLine({ text: "h" }, false, "")); S.historyLoaded = true;
          seen.push(T.history.renderHistory().includes('class="feed long" id="hfeed"'));
          S.history.length = 100; seen.push(T.history.renderHistory().includes('class="feed" id="hfeed"'));
          return seen;""")
        self.assertEqual(out, [False, True, False, True, True])

    def test_a_line_added_to_history_continues_the_list_without_redrawing_it(self):
        out = page("""const feed = node(); view.querySelector = (q) => (q === "#hfeed" ? feed : null); S.page = "history";
          const line = (n) => T.history.toLine({ name: "P", text: "t" + n, date: "2026-12-20", match: "5" }, false, "");
          S.history = [line(1)]; S.historyLoaded = true;
          T.appendHistory(line(2), false);
          const h = feed.innerHTML;
          return { writes: feed.writes || 0, header: h.includes("day"), index: h.includes('data-i="1"'), n: S.history.length };""")
        self.assertEqual(out, {"writes": 0, "header": False, "index": True, "n": 2})

    def test_history_takes_only_saved_lines_that_match_what_is_shown(self):
        out = page("""const ok = (o) => T.historyAccepts(Object.assign({ saved: true, match: "5" }, o));
          const r = [ok({}), ok({ saved: false })];
          S.search = "x"; r.push(ok({})); S.search = "";
          S.match = "5"; r.push(ok({}), ok({ match: "6" }));
          S.match = "0"; r.push(ok({ match: "" }), ok({}));
          return r;""")
        self.assertEqual(out, [True, False, False, True, False, True, False])

    def test_a_line_without_a_channel_has_no_chip(self):
        out = page("""const h = T.history, html = (c) => h.msgHtml(h.toLine({ name: "V", channel: c }, false, ""));
          return ["", "allies", "all"].map((c) => html(c).includes('class="chan'));""")
        self.assertEqual(out, [False, True, True])

    def test_portraits_sent_once_are_put_back_on_their_lines(self):
        out = page("""S.page = "home";
          bridge.action = async () => ({ rows: [{ icon: 0, text: "a" }, { icon: "", text: "b" }, { icon: 0, text: "c" }], icons: ["data:image/png;base64,AAAA"] });
          await T.history.loadHistory();
          return S.history.map((m) => m.icon);""")
        self.assertEqual(out, ["data:image/png;base64,AAAA", "", "data:image/png;base64,AAAA"])

    def test_the_answer_says_so_when_it_could_not_be_copied(self):
        out = page("""globalThis.document = { createElement: () => ({ select() {}, remove() {} }), body: { appendChild() {} }, execCommand: () => false };
          bridge.isMock = () => false;
          bridge.action = async () => ({ ok: false });
          bridge.poll = async () => [{ composed: true, copy: true, translation: "hola", tgt: "es" }];
          await ui.pollChat(); const bad = [S.compose.tone, S.compose.text, S.compose.busy, S.feed.length];
          bridge.action = async () => ({ ok: true });
          await ui.pollChat(); const good = [S.compose.tone, S.compose.text.includes("hola")];
          bridge.poll = async () => [{ composed: true, copy: false, translation: "typed in game", tgt: "es" }];
          await ui.pollChat();
          return { bad, good, untouched: !S.compose.text.includes("typed in game"), want: T.t("copy_failed") + " hola" };""")
        self.assertEqual(out["bad"], ["red", out["want"], False, 0])
        self.assertEqual(out["good"], ["green", True])
        self.assertTrue(out["untouched"])

    def test_the_keyboard_opens_a_history_line(self):
        out = page("""S.page = "history"; S.history = [T.history.toLine({ text: "a" }, false, ""), T.history.toLine({ text: "b" }, false, "")];
          const box = node(); view.querySelector = (q) => (q === "#detail" ? box : null);
          const msg = node({ dataset: { i: "1" } }); msg.classList.add("msg"); msg.closest = () => msg;
          let stopped = 0; T.onKey({ key: "Enter", target: msg, preventDefault: () => stopped++ });
          return { sel: S.sel, stopped, marked: msg.classList.contains("sel"), shown: box.innerHTML.includes("b") };""")
        self.assertEqual(out, {"sel": 1, "stopped": 1, "marked": True, "shown": True})


@unittest.skipUnless(NODE, "node is not installed")
class FieldAndDialogTests(unittest.TestCase):
    def test_the_key_field_never_saves_the_mask_and_an_emptied_field_removes_the_key(self):
        out = page("""const M = "\\u2022".repeat(8), field = (value) => ({ dataset: { input: "api_key" }, value });
          S.cfg.api_key = M;
          await T.onChange({ target: field(M) });
          const quiet = !toastBox.textContent;          // leaving the saved key alone says nothing
          const mixed = field(M + "x"); await T.onChange({ target: mixed });
          await T.onChange({ target: field("") });
          S.cfg.api_key = ""; await T.onChange({ target: field("  ") });
          return { log, restored: mixed.value === M, quiet };""")
        self.assertEqual(out["log"], [["set", "api_key", ""]])
        self.assertTrue(out["restored"] and out["quiet"])

    def test_focusing_the_saved_key_selects_it_and_the_program_field_offers_the_whole_list(self):
        out = page("""let selected = 0;
          T.onFocusIn({ target: { dataset: { input: "api_key" }, value: "\\u2022".repeat(8), select: () => selected++ } });
          const source = { dataset: { source: "" }, value: "discord.exe" };
          T.onFocusIn({ target: source }); const emptied = source.value;
          T.onFocusOut({ target: source });
          return { selected, emptied, back: source.value, log };""")
        self.assertEqual(out, {"selected": 1, "emptied": "", "back": "discord.exe", "log": []})

    def test_text_put_back_by_a_redraw_is_still_saved_when_the_field_is_left(self):
        out = page("""const el = { dataset: { input: "ai_model", dirty: "1" }, value: "m-1" };
          await T.onFocusOut({ target: el });
          return log;""")
        self.assertEqual(out, [["set", "ai_model", "m-1"]])

    def test_a_redraw_does_not_save_half_typed_text(self):
        # Chrome reports "changed" for a focused field that a redraw removes
        out = page("""const panel = node({ dataset: { panel: "langdetect" } });
          panel.onWrite = () => T.onChange({ target: { dataset: { input: "ai_model", dirty: "1" }, value: "ha" } });
          view.querySelectorAll = (q) => (q === "[data-panel]" ? [panel] : []);
          T.ACTIONS.reveal();
          return { writes: panel.writes, log };""")
        self.assertEqual(out, {"writes": 1, "log": []})

    def test_panels_just_drawn_are_not_drawn_a_second_time(self):
        # a second drawing would drop the focus of a field inside the panel
        out = page("""const panel = node({ dataset: { panel: "langdetect" } });
          view.querySelectorAll = (q) => (q === "[data-panel]" ? [panel] : []);
          S.page = "settings"; S.status.ld = { text: "ready" };
          await T.onChange({ target: { dataset: { select: "local_detector" }, value: "cld3" } });
          T.ACTIONS.reveal();
          return { page: (view.writes || 0) > 0, panel: panel.writes || 0 };""")
        self.assertEqual(out, {"page": True, "panel": 0})

    def test_a_redraw_puts_back_the_focus_the_caret_and_the_typed_text(self):
        out = page("""const order = [];
          const old = { dataset: { dirty: "1" }, value: "typed", selectionStart: 2, selectionEnd: 3, id: "", getAttribute: (a) => (a === "data-input" ? "ai_model" : null) };
          globalThis.document = { activeElement: old };
          view.contains = (el) => el === old;
          const next = { dataset: {}, set value(v) { order.push("value:" + v); }, focus: () => order.push("focus"), setSelectionRange: (a, b) => order.push("caret:" + a + "-" + b) };
          view.querySelector = (q) => (q === '[data-input="ai_model"]' ? next : null);
          T.holdFocus()();
          return { order, dirty: next.dataset.dirty };""")
        self.assertEqual(out, {"order": ["focus", "value:typed", "caret:2-3"], "dirty": "1"})

    def test_a_second_question_waits_for_the_first_and_no_has_the_focus(self):
        out = page("""const shown = []; let close = null;
          const no = { focus: () => shown.push("focus-no") };
          const dlg = { showModal: () => shown.push("open"), querySelector: () => no, returnValue: "",
            addEventListener: (_n, f) => { close = f; }, removeEventListener: () => {} };
          els["#dlg"] = dlg; const body = node(), foot = node(); els["#dlgBody"] = body; els["#dlgFoot"] = foot;
          const tick = () => new Promise((r) => setTimeout(r, 5));
          const a = T.confirmBox("first?"), b = T.confirmBox("second?");
          await tick(); const before = shown.filter((x) => x === "open").length;
          const focusOnNo = /data-dlg="no" data-focus/.test(foot.innerHTML);
          dlg.returnValue = "yes"; close(); await tick();
          const after = shown.filter((x) => x === "open").length, second = body.innerHTML.includes("second?");
          dlg.returnValue = ""; close();
          return { before, after, second, focusOnNo, answers: [await a, await b] };""")
        self.assertEqual(out, {"before": 1, "after": 2, "second": True, "focusOnNo": True, "answers": [True, False]})

    def test_quiet_actions_say_nothing_and_marked_answers_open_a_dialog(self):
        out = page("""const dlg = { showModal: () => log.push(["dialog"]), addEventListener() {}, removeEventListener() {} };
          els["#dlg"] = dlg; els["#dlgBody"] = node(); els["#dlgFoot"] = node();
          T.say({ ok: true }, ""); const quiet = toastBox.textContent || "";
          T.say({ ok: true, text: "done" }); const toast = toastBox.textContent;
          T.say({ ok: false, error: "denied", dialog: true });
          await new Promise((r) => setTimeout(r, 5));
          return { quiet, toast, dialogs: log.length, text: els["#dlgBody"].innerHTML.includes("denied") };""")
        self.assertEqual(out, {"quiet": "", "toast": "done", "dialogs": 1, "text": True})

    def test_the_engine_panel_shows_the_test_result_over_the_sign_in_text_and_no_key_placeholder(self):
        out = page("""S.cfg.translator_engine = "gemini"; S.meta = { engines: [], ai: { gemini: { needs_key: true } } };
          S.status.ai = { login: "fail", text: "sign-in text" };
          const a = T.PANELS.engine(); S.aiMsg = { text: "test result", tone: "green" };
          const b = T.PANELS.engine();
          return { a: a.includes("sign-in text"), b: [b.includes("test result"), b.includes("sign-in text")],
            key: /<input[^>]*data-input="api_key"[^>]*>/.exec(a)[0].includes("placeholder") };""")
        self.assertEqual(out, {"a": True, "b": [True, False], "key": False})

    def test_a_refused_hotkey_is_red(self):
        out = page("""S.cfg.compose_enabled = true; S.status.hotkeys = { ok: true, text: "fine" };
          const good = T.PANELS.hotkeys().includes("t-green"); S.hkMsg = "✗ bad"; S.hkBad = true;
          return [good, T.PANELS.hotkeys().includes("t-red")];""")
        self.assertEqual(out, [True, True])

    def test_the_trial_page_never_keeps_a_typed_key(self):
        out = node_eval(
            "(async () => { let saved = ''; globalThis.localStorage = { getItem: () => null, setItem: (k, v) => { saved = v; } };"
            " await bridge.set('api_key', 'sk-very-secret'); return saved; })()")
        self.assertIn('"api_key":""', out)
        self.assertNotIn("sk-very-secret", out)


@unittest.skipUnless(NODE, "node is not installed")
class ScrollTests(unittest.TestCase):
    def test_nothing_scrolls_slowly(self):
        # a scroll that is still moving answers "not at the bottom" to the next line, and the list stops following
        css = read("ui.css")
        self.assertNotIn("scroll-behavior: smooth", css)

    def test_a_burst_of_lines_keeps_following_the_newest_one(self):
        out = page("""const feed = node(); view.querySelector = (q) => (q === "#feed" ? feed : null); S.page = "live";
          feed.clientHeight = 500; const gaps = []; let drawn = 0;
          feed.onWrite = () => { drawn = S.feed.length; };               // the list grows when it is drawn, not before
          Object.defineProperty(feed, "scrollHeight", { get: () => 500 + 98 * drawn });
          let top = 0; Object.defineProperty(feed, "scrollTop", { get: () => top, set: (v) => { top = Math.min(v, feed.scrollHeight - 500); } });
          for (let i = 0; i < 5; i++) { T.addChat({ text: "x" + i }); gaps.push(feed.scrollHeight - feed.scrollTop - 500); }
          return gaps;""")
        self.assertEqual(out, [0, 0, 0, 0, 0])

    def test_the_line_being_read_stays_where_it_is_when_the_oldest_one_is_dropped(self):
        # 200 lines of 50 pixels in a list that starts at the top of its frame; the reader is 1000 pixels down
        out = page("""S.page = "live"; const feed = node(); feed.clientHeight = 500;
          S.feed = Array.from({ length: 200 }, (_, i) => T.history.toLine({ text: "x" + i }, false, ""));
          let top = 1000; Object.defineProperty(feed, "scrollTop", { get: () => top, set: (v) => { top = v; } });
          Object.defineProperty(feed, "scrollHeight", { get: () => 10000 });
          feed.getBoundingClientRect = () => ({ top: 0 });
          feed.querySelectorAll = (q) => (q === ".msg" ? S.feed.map((m, i) => ({ text: m.text, getBoundingClientRect: () => ({ top: i * 50 - top, bottom: i * 50 - top + 50 }) })) : []);
          view.querySelector = (q) => (q === "#feed" ? feed : null);
          const seen = () => feed.querySelectorAll(".msg").find((r) => r.getBoundingClientRect().bottom > 0).text;
          const before = seen(); T.addChat({ text: "new" });
          return { before, after: seen(), top };""")
        self.assertEqual(out, {"before": "x20", "after": "x20", "top": 950})


class LongListStyleTests(unittest.TestCase):
    def test_long_lists_keep_the_blur_and_skip_rows_that_are_off_screen(self):
        css = read("ui.css")
        scrolled = re.search(r"^\.feed \{([^}]*)\}", css, re.M).group(1)
        self.assertNotIn("background", scrolled)       # nothing is painted over the scrolling list itself
        self.assertNotIn("backdrop-filter", scrolled)
        self.assertRegex(css, r"\.group, \.compose, \.pane \{[^}]*backdrop-filter: var\(--blur\)")   # the frame stays blurred
        self.assertRegex(css, r"#hfeed\.long \.msg \{[^}]*content-visibility: auto;[^}]*contain-intrinsic-size:")
        self.assertNotIn(".feed.long .msg", css)        # the Live list is measured to hold the reader's place: never skipped

    def test_the_plain_panels_setting_covers_long_lists_too(self):
        rules = [ln for ln in read("ui.css").splitlines() if "var(--glass-solid)" in ln and ".side, .group" in ln]
        self.assertEqual(len(rules), 2)
        self.assertTrue(all(".pane" in ln for ln in rules))


if __name__ == "__main__":
    unittest.main()
