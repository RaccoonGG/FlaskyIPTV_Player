"""v1.2.29: the window interface prototype, round 3 (app/webui, app/uiapi.py).

AH1  Dota theme: two colours (gold --accent, Dota red --accent2) in every accent theme; the fissure is drawn in the
     page itself (tools/gen_scene.py), with no picture file and no script
AH2  Quit button: two clicks in the page, one `quit` action in the API that only calls what the launcher handed in
AH3  chat spacing: compact (default) / comfortable, stored as a validated setting, applied by the page and the CSS
AH4  History page: `history` action (bounded, searched, oldest first), rendered with the same rows as Live
"""
import importlib.util
import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_v1_2_27 import NODE, ROOT, WEB, FakeEngine, node_eval, read  # noqa: E402

from app import uiapi  # noqa: E402


def make_api(**kw):
    engine = FakeEngine()
    engine.history = FakeHistory()
    backend = uiapi.EngineBackend(engine, version="1.2.29", **kw)
    return engine, backend, uiapi.UiApi(backend)


class FakeHistory:
    """Newest first, like History.query; remembers how it was asked."""

    def __init__(self):
        self.asked = []
        self.fail = False
        self.rows = [{"direction": "in", "channel": "team", "player_id": 3, "player_name": "New", "src_lang": "ru",
                      "original": "2", "translated": "b", "ts": "2026-12-20T21:15:00", "icon": b"png", "hero_name": "axe"},
                     {"direction": "in", "channel": "all", "player_id": 1, "player_name": "Old", "src_lang": "es",
                      "original": "1", "translated": "a", "ts": "2026-12-19T09:05:00", "icon": b"png", "hero_name": "axe"}]

    def query(self, match_id=None, search="", limit=2000):
        self.asked.append((search, limit))
        if self.fail:
            raise RuntimeError("db is locked")
        return list(self.rows)


class ThemeTests(unittest.TestCase):
    def test_every_accent_theme_has_both_colours_and_dota_is_the_default(self):
        css = read("ui.css")
        for accent in uiapi.ACCENTS:
            block = re.search(r':root\[data-accent="%s"\]\s*\{([^}]*)\}' % accent, css).group(1)
            for token in ("--accent:", "--accent-ink:", "--accent2:", "--ember-hot:"):
                self.assertIn(token, block, (accent, token))
        self.assertEqual(uiapi.ACCENTS, ("dota", "ti2", "ti3", "ti4", "ti5", "ti8", "ti9", "ti10", "ti11", "ti12", "ti13", "ti14", "ti15"))
        self.assertEqual(uiapi.DEFAULT_PREFS["accent"], "dota")
        root_block = re.search(r"^:root \{(.*?)^\}", css, re.S | re.M).group(1)
        self.assertRegex(root_block, r"--accent:\s*#dcb46a")          # the gold of the icon
        self.assertRegex(root_block, r"--accent2:\s*#c31b39")         # the crimson of the icon

    def test_red_is_used_where_the_theme_needs_it(self):
        css = read("ui.css")
        self.assertRegex(css, r"--ember:\s*var\(--accent2\)")                 # "ember" is the theme's red
        for rule in (r"\.scene \{[^}]*var\(--ember\)", r"\.nav-item\[aria-current=\"page\"\] \{[^}]*var\(--ember\)",
                     r"\.progress i \{[^}]*var\(--ember\)", r"\.f-ember \{ fill: var\(--ember\)", r"\.s-ember \{ stop-color: var\(--ember\)"):
            self.assertRegex(css, rule)
        for rule in (r"--edge:[^;]*var\(--accent\)", r"\.tab\[aria-selected=\"true\"\]::after \{[^}]*var\(--accent-hi\)"):   # gold rims
            self.assertRegex(css, rule)
        self.assertRegex(css, r'\.swatch\[data-accent="dota"\] \{ background-image: linear-gradient\(135deg, #dcb46a 50%, #c31b39 50%\)')
        self.assertIn('["dota", "#c31b39"]', read("ui.js"))

    def test_the_fissure_is_drawn_in_the_page_and_cannot_get_in_the_way(self):
        html = read("index.html")
        scene = re.search(r'<div class="scene" aria-hidden="true">\s*<!-- scene:start[^\n]*-->(.*?)<!-- scene:end -->', html, re.S)
        self.assertIsNotNone(scene)
        art = scene.group(1)
        self.assertIn('preserveAspectRatio="xMidYMid slice"', art)
        for forbidden in (r"<script", r"<image", r"<foreignObject", r"<a[\s>]", r"<use", r"\son\w+=", r"\bstyle=", r"href", r"data:", r"http"):
            self.assertNotRegex(art, forbidden)
        self.assertTrue(all(ref.startswith("#sc-") for ref in re.findall(r"url\(([^)]*)\)", art)))
        self.assertRegex(read("ui.css"), r"\.scene \{[^}]*pointer-events: none")
        self.assertEqual(sorted(p.name for p in (WEB / "img").iterdir()), ["empty.svg", "logo.png"])     # no background pictures

    def test_the_drawing_in_the_page_is_what_the_tool_draws(self):
        spec = importlib.util.spec_from_file_location("gen_scene", ROOT / "tools" / "gen_scene.py")
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        html = read("index.html")                       # read_text: also right after a CRLF checkout
        self.assertEqual(tool.render(html), html)
        self.assertEqual(tool.build(), tool.build())    # seeded: the same drawing every run

    def test_every_class_the_drawing_uses_has_a_colour_in_the_stylesheet(self):
        html, css = read("index.html"), read("ui.css")
        art = html.split("<!-- scene:start", 1)[1].split("<!-- scene:end -->", 1)[0]
        for name in sorted(set(re.findall(r'class="([^"]+)"', art))):
            self.assertRegex(css, r"\.%s\s*\{" % re.escape(name))

    def test_the_logo_is_the_png_in_the_sidebar_and_in_about(self):
        self.assertIn('src="img/logo.png"', read("index.html"))
        self.assertIn('<img src="img/logo.png" alt="">', read("ui.js"))
        self.assertNotIn("logo.svg", read("index.html") + read("ui.js") + read("ui.css"))


class QuitTests(unittest.TestCase):
    def test_the_page_has_a_quit_button_that_is_red_and_fires_the_quit_action(self):
        html = read("index.html")
        self.assertRegex(html, r'<button class="btn quit" id="quitBtn" type="button" data-act="quit"></button>')
        self.assertRegex(read("ui.css"), r"\.btn\.quit \{[^}]*var\(--quit-a\)[^}]*\}")
        self.assertRegex(read("ui.css"), r"--quit-a: #b32a3c;")                              # red in the default theme, like the classic Quit
        self.assertRegex(read("ui.css"), r"\.btn\.quit\.armed \{")
        self.assertIn("quit", read("ui.js"))
        for key in ("btn_quit", "quit_again", "quit_failed"):
            self.assertIn(key + ":", read("i18n.js"))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_first_click_only_arms_second_click_asks_the_program(self):
        code = ("(async () => { const calls = []; globalThis.pywebview = { api: { action: async (n, a) => (calls.push([n, a]), {ok: true}) } }; "
                "const q = ui._test.ACTIONS.quit; const S = ui._test.S; "
                "const first = await q(); const armed = S.quitArmed; const callsAfterFirst = calls.length; "
                "const second = await q(); ui._test.disarmQuit(); "
                "return {first, armed, callsAfterFirst, second, calls}; })()")
        self.assertEqual(node_eval(code), {"first": "armed", "armed": True, "callsAfterFirst": 0, "second": "quit", "calls": [["quit", {}]]})

    @unittest.skipUnless(NODE, "node is not installed")
    def test_when_the_program_cannot_quit_the_button_is_disarmed_again(self):
        code = ("(async () => { globalThis.pywebview = { api: { action: async () => ({ok: false}) } }; "
                "const q = ui._test.ACTIONS.quit; await q(); const r = await q(); "
                "const again = await q(); ui._test.disarmQuit(); return {r, armedAgain: again}; })()")
        self.assertEqual(node_eval(code), {"r": "failed", "armedAgain": "armed"})

    @unittest.skipUnless(NODE, "node is not installed")
    def test_a_plain_browser_tab_reports_that_it_cannot_quit(self):
        code = ("(async () => { const q = ui._test.ACTIONS.quit; await q(); const r = await q(); ui._test.disarmQuit(); return r; })()")
        self.assertEqual(node_eval(code), "failed")        # the mock bridge answers ok:false

    @unittest.skipUnless(NODE, "node is not installed")
    def test_a_throwing_bridge_counts_as_failed(self):
        code = ("(async () => { globalThis.pywebview = { api: { action: async () => { throw new Error('gone'); } } }; "
                "const q = ui._test.ACTIONS.quit; await q(); const r = await q(); ui._test.disarmQuit(); return r; })()")
        self.assertEqual(node_eval(code), "failed")

    def test_api_quit_calls_the_handed_in_function_exactly_once(self):
        calls = []
        _, _, api = make_api(quit_app=lambda: calls.append(1))
        self.assertEqual(api.action("quit", {}), {"ok": True})
        self.assertEqual(calls, [1])
        self.assertEqual(api.action("quit", {"evil": "x"}), {"ok": True})     # arguments are ignored
        self.assertEqual(calls, [1, 1])

    def test_api_quit_without_a_handler_does_nothing(self):
        _, _, api = make_api()
        self.assertEqual(api.action("quit", {}), {"ok": False, "error": "unavailable"})

    def test_a_failing_quit_handler_is_reported_not_raised(self):
        def boom():
            raise OSError("no")
        _, _, api = make_api(quit_app=boom)
        self.assertEqual(api.action("quit", {}), {"ok": False, "error": "failed"})


class DensityTests(unittest.TestCase):
    def test_density_is_a_validated_setting_that_defaults_to_compact(self):
        self.assertEqual(uiapi.DENSITIES, ("compact", "comfortable"))
        self.assertEqual(uiapi.DEFAULT_PREFS["density"], "compact")
        engine, backend, api = make_api()
        self.assertEqual(api.get_state()["cfg"]["density"], "compact")
        self.assertTrue(api.set("density", "comfortable")["ok"])
        self.assertIn(("set", "webui.density", "comfortable"), engine.calls)
        self.assertEqual(api.get_state()["cfg"]["density"], "comfortable")
        for bad in ("roomy", "", None, 1, True, ["compact"]):
            self.assertFalse(api.set("density", bad)["ok"], bad)
        self.assertEqual(api.get_state()["cfg"]["density"], "comfortable")


    def test_the_page_starts_compact_and_both_modes_exist_in_the_css(self):
        self.assertIn('data-density="compact"', read("index.html"))
        css = read("ui.css")
        self.assertRegex(css, r':root\[data-density="compact"\] \.msg \{[^}]*padding: 3px 10px')
        self.assertRegex(css, r':root\[data-density="compact"\] \.body \{[^}]*display: grid')
        self.assertNotIn('data-density="comfortable"', css)           # comfortable is simply the base look
        js = read("ui.js")
        self.assertIn('const DENSITIES = ["compact", "comfortable"];', js)
        self.assertIn('S.cfg.density === "comfortable" ? "comfortable" : "compact"', js)

    def test_compact_rows_are_clearly_shorter_than_comfortable_ones(self):
        css = read("ui.css")
        base_pad = int(re.search(r"\.msg \{[^}]*padding: (\d+)px", css).group(1))
        compact_pad = int(re.search(r':root\[data-density="compact"\] \.msg \{[^}]*padding: (\d+)px', css).group(1))
        base_avatar = int(re.search(r"\.avatar \{[^}]*width: (\d+)px", css).group(1))
        compact_avatar = int(re.search(r':root\[data-density="compact"\] \.avatar \{[^}]*width: (\d+)px', css).group(1))
        self.assertLessEqual(compact_pad * 2, base_pad)
        self.assertLess(compact_avatar, base_avatar)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_density_buttons_are_shown_on_live_history_and_settings(self):
        js = read("ui.js")
        self.assertRegex(js, r'S\.page === "live" \? `<button[^`]*data-act="live_clear"[^`]*` \+ densitySeg\(\)')
        self.assertIn('S.page === "history" ? densitySeg()', js)
        self.assertRegex(js, r'case "seg": return row\(title, esc\(t\("density_d"\)\), densitySeg\(\)\)')
        self.assertEqual(node_eval("ui._test.t('density_compact') + '|' + ui._test.t('density_comfortable')"), "Compact|Comfortable")
        self.assertEqual(node_eval("(ui._test.S.cfg.ui_lang = 'es', ui._test.t('density_compact'))"), "Compacto")


class HistoryApiTests(unittest.TestCase):
    def test_history_rows_come_oldest_first_without_the_hero_name(self):
        engine, _, api = make_api()
        out = api.action("history", {})
        rows, icons = out["rows"], out["icons"]
        self.assertEqual([r["text"] for r in rows], ["1", "2"])
        self.assertEqual([r["date"] for r in rows], ["2026-12-19", "2026-12-20"])
        self.assertEqual([r["time"] for r in rows], ["09:05", "21:15"])
        self.assertNotIn("axe", json.dumps(rows))                       # the hero's name is never handed to the page
        self.assertTrue(all(icons[r["icon"]].startswith("data:image/png;base64,") for r in rows))   # the saved portrait, inline
        self.assertEqual(engine.history.asked, [("", 2000)])

    def test_limit_and_search_are_bounded_and_cleaned(self):
        engine, _, api = make_api()
        for args in ({"limit": 0}, {"limit": 10 ** 9}, {"limit": "x"}, {"limit": True}, {"limit": 12.5}, {"limit": -5},
                     {"search": "  hola  "}, {"search": "x" * 500}, {"search": 5}, {"search": "a\x00b"}, {"search": None}):
            api.action("history", args)
        self.assertEqual(engine.history.asked, [
            ("", 1), ("", 3000), ("", 2000), ("", 2000), ("", 2000), ("", 1),
            ("hola", 2000), ("x" * 100, 2000), ("", 2000), ("", 2000), ("", 2000)])

    def test_a_failing_database_gives_an_empty_page_not_an_error(self):
        engine, _, api = make_api()
        engine.history.fail = True
        self.assertEqual(api.action("history", {}), {"rows": [], "icons": []})

    def test_history_args_are_part_of_the_page_surface_only_through_the_action(self):
        _, _, api = make_api()
        self.assertEqual(sorted(n for n in dir(api) if not n.startswith("_")), ["action", "get_state", "poll", "set"])


    def test_the_history_action_is_one_the_page_fires_and_the_mock_answers(self):
        self.assertIn('action("history"', read("ui.js"))
        self.assertIn('name === "history"', read("bridge.js"))


@unittest.skipUnless(NODE, "node is not installed")
class HistoryPageTests(unittest.TestCase):
    def test_lines_are_turned_into_plain_text_fields(self):
        code = ("ui._test.history.toLine({name: null, color: '', text: 5, translation: undefined, lang: '', time: '', date: null}, true, '12:00')")
        self.assertEqual(node_eval(code), {"fresh": True, "name": "?", "color": "#8b929c", "channel": "", "text": "5",
                                           "translation": "", "lang": "??", "time": "12:00", "date": "", "tgt": "",
                                           "dir": "in", "match": "", "icon": "", "mine": False, "saved": False, "slot": ""})

    def test_markup_escapes_every_dynamic_text_and_the_avatar_letter_is_a_whole_character(self):
        code = ("(() => { const h = ui._test.history; "
                "const evil = h.msgHtml(h.toLine({name: '<img src=x onerror=alert(1)>', text: '<b>', translation: '<u>x</u>', lang: 'ru', color: '#fff\"><i>'}, false, '')); "
                "const emoji = h.msgHtml(h.toLine({name: '\\ud83d\\ude00 Bob', text: 't', translation: 't'}, false, '')); "
                "return {evil, avatar: emoji.match(/class=\"avatar\"[^>]*>([^<]*)</)[1], initial: h.initial('')}; })()")
        out = node_eval(code)
        self.assertNotIn("<img", out["evil"])
        self.assertNotIn("<b>", out["evil"])
        self.assertNotIn("<i>", out["evil"])
        self.assertNotIn("<u>", out["evil"])
        self.assertIn("&lt;u&gt;x&lt;/u&gt;", out["evil"])
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", out["evil"])
        self.assertEqual(out["avatar"], "\U0001F600")
        self.assertEqual(out["initial"], "?")

    def test_history_page_states_loading_empty_and_rows_with_one_header_per_day(self):
        code = ("(() => { const h = ui._test.history, S = ui._test.S; "
                "S.historyLoaded = false; const loading = h.renderHistory(); "
                "S.historyLoaded = true; S.history = []; const empty = h.renderHistory(); "
                "S.history = [{date:'2026-12-19'}, {date:'2026-12-19'}, {date:'2026-12-20'}, {date:''}].map((d, i) => h.toLine({name: 'P' + i, text: 'x', translation: 'y', date: d.date}, false, '')); "
                "const rows = h.renderHistory(); "
                "return {loading, empty, days: (rows.match(/class=\"day\"/g) || []).length, msgs: (rows.match(/<article class=\"msg\"/g) || []).length, fresh: rows.includes('msg fresh'), "
                "order: [...rows.matchAll(/class=\"day\">([^<]*)</g)].map(m => m[1])}; })()")
        out = node_eval(code)
        self.assertIn("Loading", out["loading"])
        self.assertNotIn("msg", out["loading"])
        self.assertIn("Saved chat lines appear here", out["empty"])
        self.assertEqual((out["days"], out["msgs"], out["fresh"]), (2, 4, False))
        self.assertEqual(out["order"], ["2026-12-19", "2026-12-20"])

    def test_loading_asks_for_2000_lines_with_the_search_text(self):
        code = ("(async () => { const calls = []; const S = ui._test.S; S.search = 'roshan'; "
                "globalThis.pywebview = { api: { action: async (n, a) => (calls.push([n, a]), {rows: [{name: 'A', text: 'x', translation: 'y', date: '2026-12-20'}, null, 5, 'junk']}) } }; "
                "await ui._test.history.loadHistory(); return {calls, loaded: S.historyLoaded, n: S.history.length}; })()")
        out = node_eval(code)
        self.assertEqual(out["calls"], [["history", {"limit": 2000, "search": "roshan", "match": None}]])
        self.assertTrue(out["loaded"])
        self.assertEqual(out["n"], 1)                     # null, numbers and strings in the list are skipped

    def test_a_failed_or_odd_answer_gives_an_empty_loaded_page(self):
        for api in ("async () => { throw new Error('x'); }", "async () => null", "async () => ({rows: 'nope'})", "async () => ({})"):
            code = ("(async () => { const S = ui._test.S; globalThis.pywebview = { api: { action: %s } }; "
                    "S.historyLoaded = false; await ui._test.history.loadHistory(); return [S.historyLoaded, S.history.length]; })()" % api)
            self.assertEqual(node_eval(code), [True, 0], api)

    def test_an_older_slow_answer_never_replaces_a_newer_one(self):
        code = ("(async () => { const S = ui._test.S; let n = 0; "
                "globalThis.pywebview = { api: { action: (name, a) => new Promise((res) => { const mine = ++n; "
                "setTimeout(() => res({rows: [{name: 'call' + mine, text: 't', translation: 't'}]}), mine === 1 ? 60 : 5); }) } }; "
                "const slow = ui._test.history.loadHistory(); const fast = ui._test.history.loadHistory(); await Promise.all([slow, fast]); "
                "return S.history.map(m => m.name); })()")
        self.assertEqual(node_eval(code), ["call2"])

    def test_history_is_read_again_every_time_the_page_is_opened(self):
        # enter() ends in render(), which needs a document: the call is allowed to throw after it has started the read
        code = ("(async () => { const calls = []; globalThis.pywebview = { api: { action: async (n, a) => (calls.push(n), {rows: []}) } }; "
                "const S = ui._test.S; S.historyLoaded = true; "
                "S.page = 'live'; try { ui._test.enter(); } catch (e) {} const live = [calls.length, S.historyLoaded]; "
                "S.page = 'history'; try { ui._test.enter(); } catch (e) {} const history = [calls.length, S.historyLoaded]; "
                "return {live, history}; })()")
        self.assertEqual(node_eval(code), {"live": [0, True], "history": [2, False]})     # the lines and the match list
        self.assertIn("enter();", read("ui.js").split("root.addEventListener(\"hashchange\"")[1])


class LiveMarkupTests(unittest.TestCase):
    def test_live_and_history_share_one_row_builder(self):
        js = read("ui.js")
        self.assertEqual(js.count("<article class=\"msg"), 1)
        self.assertIn("rowsHtml(S.feed)", js)
        self.assertIn("rowsHtml(S.history, true)", js)
        self.assertIn("out += msgHtml(m, ", js)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_row_has_a_body_wrapper_for_the_compact_grid(self):
        code = "(() => { const h = ui._test.history; return h.msgHtml(h.toLine({name: 'A', text: 'o', translation: 't'}, false, '')); })()"
        html = node_eval(code)
        self.assertRegex(html, r'<div class="body"><div class="who">.*</div><div class="tr">t</div><div class="orig">o</div></div><div class="meta">')


if __name__ == "__main__":
    unittest.main()
