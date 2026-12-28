"""v1.2.27: the window interface prototype (app/webui + app/uiapi.py + tools/webui_prototype.py).

AF1  the web files cannot reach the network or run foreign code (CSP, no remote URLs, no inline script/style)
AF2  both languages carry every string, every key the page uses exists, every action it fires is handled
AF3  the pure helpers of the page (escaping, routing, sliders, language lookup) behave
AF4  UiApi exposes three-plus-one methods and validates every value; the engine adapter maps settings correctly,
     never hands out a key, only copies messages (never types into Dota), opens only named folders
AF5  the launcher uses the local file, no local server, and no engine
"""
import ast
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import uiapi  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "app" / "webui"
NODE = shutil.which("node")
JS_FILES = ("classic.js", "schema.js", "i18n.js", "bridge.js", "ui.js")    # in the order the page loads them
ALL_WEB = ("index.html", "ui.css") + JS_FILES


def read(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def node_eval(code: str):
    """Loads the three scripts into a bare context (no window, no document) and returns JSON of `code`."""
    runner = r"""
const vm = require('vm'), fs = require('fs'), path = require('path');
const dir = process.argv[1], code = process.argv[2];
const ctx = vm.createContext({ console, setTimeout, clearTimeout, setInterval, URLSearchParams });
for (const f of ['classic.js', 'schema.js', 'i18n.js', 'bridge.js', 'ui.js']) vm.runInContext(fs.readFileSync(path.join(dir, f), 'utf8'), ctx, { filename: f });
Promise.resolve(vm.runInContext('(async () => (' + code + '))()', ctx)).then(v => { process.stdout.write(JSON.stringify(v === undefined ? null : v) + '\n', () => process.exit(0)); },
  e => { console.error(String(e && e.stack || e)); process.exit(2); });
"""
    # node writes UTF-8; "text=True" alone would decode with the Windows code page (cp1252) and fail on Spanish text
    out = subprocess.run([NODE, "-e", runner, str(WEB), code], capture_output=True, encoding="utf-8", errors="replace", timeout=60)
    if out.returncode or not (out.stdout or "").strip():
        raise AssertionError(out.stderr or "node printed nothing")
    return json.loads(out.stdout.strip().splitlines()[-1])


class WebSafetyTests(unittest.TestCase):
    def test_the_page_has_a_closed_content_security_policy(self):
        html = read("index.html")
        match = re.search(r'http-equiv="Content-Security-Policy"\s+content="([^"]+)"', html)
        self.assertIsNotNone(match)
        policy = dict(part.strip().split(" ", 1) for part in match.group(1).split(";") if part.strip())
        self.assertEqual(policy["default-src"], "'none'")
        self.assertEqual(policy["connect-src"], "'none'")
        self.assertEqual(policy["base-uri"], "'none'")
        self.assertEqual(policy["form-action"], "'none'")
        for directive in ("script-src", "style-src", "img-src"):
            self.assertNotIn("unsafe-inline", policy[directive])
            self.assertNotIn("unsafe-eval", policy[directive])
            self.assertNotRegex(policy[directive], r"https?:|\*")

    def test_no_remote_addresses_and_no_network_or_dynamic_code_apis(self):
        for name in ALL_WEB:
            text = read(name)
            for match in re.finditer(r"https?://([A-Za-z0-9._\-]+)", text):
                host = match.group(1)
                # the only address in the files is the mock answer of "copy the missing list" (text, never loaded)
                # (and the XML namespace inside an inline data: image, which is a name and not an address)
                self.assertTrue((name == "bridge.js" and host == "cdn.cloudflare.steamstatic.com")
                                or (name == "ui.css" and host == "www.w3.org"), (name, host))
            self.assertNotRegex(text, r"@import|url\(\s*[\"']?https?:", name)
        for name in JS_FILES:
            text = read(name)
            for banned in ("fetch(", "XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon", "eval(", "new Function",
                           "importScripts", "import(", "document.write", "window.open", "target=\"_blank\""):
                self.assertNotIn(banned, text, f"{name}: {banned}")

    def test_no_inline_scripts_styles_or_event_attributes(self):
        html = read("index.html")
        self.assertNotRegex(html, r"<script(?![^>]*\bsrc=)[^>]*>", "inline script")
        self.assertNotRegex(html, r"<style", "inline style block")
        for name in ("index.html", "ui.js"):
            text = read(name)
            self.assertNotRegex(text, r"\sstyle=\s*[\"\\`]", f"{name}: inline style attribute")
            self.assertNotRegex(text, r"\son[a-z]+=\s*[\"']", f"{name}: inline event handler")
        for src in re.findall(r'<(?:script|link)[^>]+(?:src|href)="([^"]+)"', html):
            self.assertFalse(re.match(r"^[a-z]+:", src), src)

    def test_only_local_files_are_loaded_and_nothing_is_bundled_from_valve_or_the_master(self):
        top = sorted(p.name for p in WEB.iterdir() if p.is_file())
        self.assertEqual(top, sorted(ALL_WEB))
        folders = [p.name for p in WEB.iterdir() if p.is_dir()]
        self.assertEqual(folders, ["img"])
        self.assertEqual(sorted(p.name for p in (WEB / "img").iterdir()), ["empty.svg", "logo.png"])

    def test_svg_files_are_plain_pictures_without_scripts_or_outside_references(self):
        import xml.etree.ElementTree as ET
        for path in sorted((WEB / "img").glob("*.svg")):
            text = path.read_text(encoding="utf-8")
            root = ET.fromstring(text)                                   # well-formed
            self.assertTrue(root.tag.endswith("}svg"), path.name)
            for banned in ("<script", "foreignObject", "<image", "<use", "<iframe", "<a ", "xlink:href", "javascript:", "data:", "@import", "<style"):
                self.assertNotIn(banned, text, f"{path.name}: {banned}")
            self.assertNotRegex(text, r"\son[a-z]+\s*=", path.name)
            for host in re.findall(r"https?://([A-Za-z0-9.\-]+)", text):
                self.assertEqual(host, "www.w3.org", path.name)           # only the XML namespace name
            for ref in re.findall(r"url\(([^)]*)\)", text):
                self.assertTrue(ref.startswith("#"), (path.name, ref))    # gradients and filters of the file itself

    def test_css_and_page_only_reference_their_own_files(self):
        css = read("ui.css")
        for ref in re.findall(r"url\(\s*[\"']?([^\"')]+)", css):
            self.assertTrue(ref.startswith("data:image/svg+xml") or re.fullmatch(r"img/[a-z\-]+\.svg", ref), ref)
        for name in ("ui.css", "ui.js", "index.html"):
            for ref in re.findall(r"""(?:src|href)=\\?["']?(img/[^"'\\> ]+)""", read(name)) + re.findall(r'url\("(img/[^"]+)"\)', read(name)):
                self.assertTrue((WEB / ref).is_file(), (name, ref))
        self.assertIn('src="img/logo.png"', read("index.html"))
        self.assertIn('class="scene"', read("index.html"))

    def test_animations_never_keep_an_opacity_effect_after_they_finish(self):
        # a finished "both"/"forwards" opacity animation on an ancestor of a backdrop-filter panel can leave the panel half faded
        css = read("ui.css")
        for rule in re.findall(r"animation\s*:[^;}]*", css):
            self.assertNotRegex(rule, r"\b(both|forwards)\b", rule)
        self.assertGreaterEqual(css.count("backwards"), 3)

    def test_glass_has_a_fallback_and_every_theme_defines_its_own_accent(self):
        css = read("ui.css")
        self.assertIn("@media (prefers-reduced-transparency: reduce)", css)
        self.assertIn("@supports not (backdrop-filter: blur(1px))", css)
        for accent in uiapi.ACCENTS:
            self.assertRegex(css, r'\[data-accent="%s"\]\s*\{[^}]*--accent:\s*#[0-9a-f]{6};[^}]*--accent-ink' % accent)
        self.assertEqual(uiapi.ACCENTS[0], "dota")                         # gold + Dota red is the default theme
        self.assertIn('data-accent="dota"', read("index.html"))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_every_script_parses(self):
        for name in JS_FILES:
            result = subprocess.run([NODE, "--check", str(WEB / name)], capture_output=True, encoding="utf-8", errors="replace")
            self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(NODE, "node is not installed")
class WebLanguageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.strings = node_eval("I18N.STR")

    def test_both_languages_have_the_same_keys_and_placeholders(self):
        en, es = self.strings["en"], self.strings["es"]
        self.assertEqual(sorted(set(en) ^ set(es)), [])
        for key in en:
            self.assertEqual(sorted(re.findall(r"\{(\w+)\}", en[key])), sorted(re.findall(r"\{(\w+)\}", es[key])), key)
            self.assertTrue(en[key].strip() and es[key].strip(), key)

    def test_every_key_the_page_uses_exists(self):
        js = read("ui.js")
        used = set(re.findall(r"""\bt\(\s*["']([a-z0-9_]+)["']""", js))
        self.assertGreater(len(used), 80)
        prefixed = {k for k in used if k.endswith("_")}          # t("nav_" + page), t("tab_" + tab) ...
        self.assertEqual(prefixed, {"nav_", "tab_", "density_", "ld_help_"})
        families = node_eval("({nav: ['home', 'live', 'history', 'settings', 'about'], tab: SCHEMA.tabs, "
                             "density: ['compact', 'comfortable'], ld_help: ['fasttext', 'cld3']})")
        used -= prefixed
        used |= {f"{prefix}_{name}" for prefix, names in families.items() for name in names}
        used |= set(node_eval("SCHEMA.settings.map((s) => s.label).concat(SCHEMA.settings.filter((s) => s.note).map((s) => s.note))"))
        for lang in ("en", "es"):   # the page's own texts first, then the classic window's
            known = set(node_eval(f"Object.keys(I18N.STR.{lang}).concat(Object.keys(CLASSIC.{lang}))"))
            self.assertEqual(sorted(used - known), [], lang)

    def test_every_action_in_the_markup_is_handled_and_every_bridge_action_is_known_to_python(self):
        js = read("ui.js")
        fired = set(re.findall(r'data-act="([a-z_]+)"', js))
        handled = set(re.findall(r"^\s{4}(?:async )?([a-z_]+)\([a-z]*\)", js, re.M))
        self.assertEqual(sorted(fired - handled), [])
        bridge_actions = set()
        for call in re.findall(r"(?:bridge\.action|hostCall)\(([^,()]*(?:\?[^,()]*)?)[,)]", js):
            bridge_actions |= set(re.findall(r'"([a-z_]+)"', call))
        self.assertGreater(len(bridge_actions), 20, bridge_actions)
        for name in sorted(bridge_actions):
            self.assertTrue(callable(getattr(uiapi.EngineBackend, "_act_" + name, None)), name)

    def test_every_setting_key_the_page_writes_is_a_setting_python_accepts(self):
        js = read("ui.js")
        written = set(re.findall(r'data-(?:switch|seg|input|select|range|num)="([a-z_]+)"', js))
        written |= set(re.findall(r'setKey\("([a-z_]+)"', js))
        self.assertTrue(written)
        written |= set(node_eval("SCHEMA.settings.map((s) => s.key)"))     # the settings pages are drawn from the schema
        self.assertGreater(len(written), 50)
        self.assertEqual(sorted(written - set(uiapi.SETTINGS)), [])

    def test_the_providers_and_voice_options_of_the_page_match_python(self):
        from app import ai, uischema
        schema = node_eval("SCHEMA")
        self.assertEqual(schema["engines"], ["google", *ai.ORDER])
        model = next(s for s in schema["settings"] if s["key"] == "voice_model")
        self.assertEqual([o[0] for o in model["options"]], list(uischema.VOICE_MODELS))
        accent = next(s for s in schema["settings"] if s["key"] == "accent")
        self.assertEqual(schema["accents"], list(uiapi.ACCENTS))
        self.assertEqual(accent["kind"], "swatch")
        for name in schema["accents"]:
            self.assertIn(f'[data-accent="{name}"]', read("ui.css"))
        self.assertTrue(all(code and label for code, label in schema["voiceLanguages"]))

    def test_make_translates_fills_placeholders_and_falls_back_to_english(self):
        self.assertEqual(node_eval('I18N.make(() => "en")("version", {v: "9.9"})'), self.strings["en"]["version"].replace("{v}", "9.9"))
        self.assertEqual(node_eval('I18N.make(() => "es")("saved")'), self.strings["es"]["saved"])
        self.assertEqual(node_eval('I18N.make(() => "xx")("saved")'), self.strings["en"]["saved"])
        self.assertEqual(node_eval('I18N.make(() => "en")("no_such_key_here")'), "no_such_key_here")


@unittest.skipUnless(NODE, "node is not installed")
class WebHelperTests(unittest.TestCase):
    def test_esc_neutralises_markup(self):
        self.assertEqual(node_eval('ui._test.esc(`<img src=x onerror="a()">&\'`)'),
                         "&lt;img src=x onerror=&quot;a()&quot;&gt;&amp;&#39;")
        self.assertEqual(node_eval("ui._test.esc(12)"), "12")

    def test_hash_routing(self):
        parse = "ui._test.parseHash"
        self.assertEqual(node_eval(f'{parse}("#settings/voice")'), {"page": "settings", "tab": "voice"})
        self.assertEqual(node_eval(f'{parse}("#history")'), {"page": "history", "tab": "general"})
        self.assertEqual(node_eval(f'{parse}("#nonsense/<x>")'), {"page": "home", "tab": "general"})
        self.assertEqual(node_eval(f'{parse}("#settings/<script>")'), {"page": "settings", "tab": "general"})
        self.assertEqual(node_eval(f'{parse}("")'), {"page": "home", "tab": "general"})
        self.assertEqual(node_eval(f"{parse}(undefined)"), {"page": "home", "tab": "general"})

    def test_slider_fill_and_clamp(self):
        self.assertEqual(node_eval("[ui._test.fillPercent(50, 0, 100), ui._test.fillPercent(-5, 0, 100), "
                                   "ui._test.fillPercent(500, 0, 100), ui._test.fillPercent(3, 5, 5)]"), [50, 0, 100, 0])
        self.assertEqual(node_eval("[ui._test.clamp(9, 0, 5), ui._test.clamp(-9, 0, 5), ui._test.clamp(3, 0, 5)]"), [5, 0, 3])

    def test_bridge_without_the_app_is_a_mock_and_ready_returns_at_once(self):
        self.assertTrue(node_eval("bridge.isMock()"))
        self.assertEqual(node_eval("bridge.ready().then(() => 'ready')"), "ready")
        self.assertEqual(node_eval("bridge.poll()"), [])
        state = node_eval("bridge.getState()")
        self.assertIn("cfg", state)
        self.assertEqual(node_eval('bridge.set("accent", "ti12").then(() => bridge.getState()).then(s => s.cfg.accent)'), "ti12")
        self.assertEqual(node_eval('bridge.action("art_retry").then(r => r.result)'), "started")

    def test_inside_the_app_ready_waits_for_the_python_object(self):
        waits = ("(() => { let listeners = 0; globalThis.location = { search: '?app=1' }; "
                 "globalThis.addEventListener = (n, f) => { listeners++; setTimeout(() => { "
                 "globalThis.pywebview = { api: { get_state: async () => ({}) } }; f(); }, 5); }; "
                 "return bridge.ready().then(() => listeners); })()")
        self.assertEqual(node_eval(waits), 1)
        already = ("(() => { let listeners = 0; globalThis.location = { search: '?app=1' }; "
                   "globalThis.addEventListener = () => { listeners++; }; "
                   "globalThis.pywebview = { api: { get_state: async () => ({}) } }; "
                   "return bridge.ready().then(() => listeners); })()")
        self.assertEqual(node_eval(already), 0)
        plain = ("(() => { let listeners = 0; globalThis.location = { search: '?x=app=1', hash: '#settings/voice', protocol: 'file:' }; "
                 "globalThis.addEventListener = () => { listeners++; }; return bridge.ready().then(() => listeners); })()")
        self.assertEqual(node_eval(plain), 0)

    def test_the_launcher_flag_is_the_fragment_or_a_served_page(self):
        def waits(location):
            return node_eval("(() => { let n = 0; globalThis.location = %s; globalThis.addEventListener = (e, f) => { n++; setTimeout(() => { "
                             "globalThis.pywebview = { api: { get_state: 1 } }; f(); }, 5); }; "
                             "return bridge.ready().then(() => n); })()" % location)
        self.assertEqual(waits("{ hash: '#app', protocol: 'file:' }"), 1)
        self.assertEqual(waits("{ hash: '#app/x', protocol: 'file:' }"), 1)
        self.assertEqual(waits("{ hash: '', protocol: 'http:' }"), 1)             # a page served over http
        self.assertEqual(waits("{ hash: '#application', protocol: 'file:' }"), 0)
        self.assertEqual(waits("{ hash: '#live', protocol: 'file:', search: '' }"), 0)
        self.assertEqual(node_eval("ui._test.parseHash('#app')"), {"page": "home", "tab": "general"})

    def test_only_a_translate_and_copy_line_goes_to_the_clipboard(self):
        code = ("(() => { const calls = []; ui._test.S.page = 'history'; globalThis.pywebview = { api: { "
                "poll: async () => [{composed: true, copy: true, translation: 'hola'}, {name:'A', mine: false, translation: 'x', text:'y'}, "
                "{composed: true, copy: true, translation: ''}, {composed: true, copy: false, translation: 'typed'}], "
                "action: async (n, a) => (calls.push([n, a]), {ok: true}) } }; "
                "return ui._test.pollChat().then(() => ({calls, feed: ui._test.S.feed.length})); })()")
        result = node_eval(code)
        self.assertEqual(result, {"calls": [["copy", {"text": "hola"}]], "feed": 1})

    def test_only_the_newest_line_is_marked_fresh_so_old_lines_do_not_replay_their_animation(self):
        code = ("(() => { ui._test.S.page = 'history'; "
                "ui.onChat({name: 'A', text: '1', translation: '1'}); ui.onChat({name: 'B', text: '2', translation: '2'}); "
                "return ui._test.S.feed.map((m) => m.fresh); })()")
        self.assertEqual(node_eval(code), [False, True])
        css, js = read("ui.css"), read("ui.js")
        self.assertRegex(css, r"\.view\.still > \*, \.view\.still \.msg \{ animation: none; \}")
        self.assertRegex(css, r"\.view\.still \.msg\.fresh \{ animation:")
        self.assertIn('view.classList.add("still")', js)
        self.assertIn('view.classList.remove("still")', js)

    def test_bridge_inside_the_app_calls_the_python_object(self):
        code = ("(() => { const calls = []; "
                "globalThis.pywebview = { api: { get_state: async () => ({cfg: {}, status: {}}), "
                "set: async (k, v) => (calls.push(['set', k, v]), {ok: true}), "
                "action: async (n, a) => (calls.push(['action', n, a]), {ok: true}), poll: async () => [1] } }; "
                "return bridge.set('accent', 'amber').then(() => bridge.action('send', {text: 'x'})).then(() => bridge.poll())"
                ".then(p => ({calls, p, mock: bridge.isMock()})); })()")
        self.assertEqual(node_eval(code), {"calls": [["set", "accent", "amber"], ["action", "send", {"text": "x"}]],
                                            "p": [1], "mock": False})


class BrandAssetTests(unittest.TestCase):
    """The logo is the project owner's own artwork (the Cyrillic A / Я icon, black, gold and crimson)."""
    BRAND = ROOT / "assets" / "brand"

    def _warm_and_red(self, im):
        px = im.convert("RGB").resize((64, 64)).getdata()
        gold = sum(1 for r, g, b in px if r > 190 and g > 150 and b < 150)
        red = sum(1 for r, g, b in px if r > 150 and g < 70 and b < 90)
        return gold, red

    def test_master_png_is_1024_square_with_transparent_corners_and_both_colours(self):
        from PIL import Image
        im = Image.open(self.BRAND / "icon_master.png").convert("RGBA")
        self.assertEqual(im.size, (1024, 1024))
        for corner in ((0, 0), (1023, 0), (0, 1023), (1023, 1023)):
            self.assertEqual(im.getpixel(corner)[3], 0)
        self.assertEqual(im.getpixel((512, 512))[3], 255)
        gold, red = self._warm_and_red(im)
        self.assertGreater(gold, 120, gold)
        self.assertGreater(red, 120, red)

    def test_the_classic_icon_png_and_the_page_logo_are_the_master_at_smaller_sizes(self):
        from PIL import Image, ImageChops
        master = Image.open(self.BRAND / "icon_master.png").convert("RGBA")
        for path, size in ((ROOT / "assets" / "icon.png", 512), (WEB / "img" / "logo.png", 256)):
            im = Image.open(path).convert("RGBA")
            self.assertEqual(im.size, (size, size), path.name)
            diff = ImageChops.difference(im, master.resize((size, size), Image.LANCZOS)).convert("L")
            self.assertLess(sum(diff.getdata()) / (size * size), 2.0, path.name)

    def test_icon_ico_has_every_windows_size_and_the_same_colours(self):
        from PIL import Image
        ico = Image.open(ROOT / "assets" / "icon.ico")
        self.assertEqual(ico.info["sizes"], {(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)})
        ico.size = (256, 256)
        gold, red = self._warm_and_red(ico.convert("RGBA"))
        self.assertGreater(gold, 120)
        self.assertGreater(red, 120)

    def test_the_old_gold_assets_are_gone_and_the_readme_names_the_source_of_the_art(self):
        for gone in ("logo.svg", "icon_gold.png", "icon_gold.ico"):
            self.assertFalse((self.BRAND / gone).exists(), gone)
        readme = (self.BRAND / "README.md").read_text(encoding="utf-8")
        self.assertIn("project owner", readme)
        self.assertIn("Nothing here comes from Valve", readme)


class FakeArtStatus:
    saved, total, extra, syncing, downloading, last_error = 70, 76, 2, False, 1, (1.0, "axe: HTTP 429")


class FakeEngine:
    def __init__(self):
        self.cfg = {"ui_lang": "en", "translator_engine": "gemini", "ai_keys_enc": {"gemini": "BLOB"}, "outgoing_lang": "es",
                    "outgoing_fallback_lang": "ru", "gsi_token": "TOKEN-SECRET", "voice_skip_langs": ["en"],
                    "overlay": {"font_size": 13, "dota_inline": False}, "webui": {}, "dota_dir": "C:/dota"}
        self.calls, self.events = [], queue.Queue()
        self.dota_dir = "C:/dota"
        self.voice_source = "dota2.exe"
        self.speakers = types.SimpleNamespace(art=types.SimpleNamespace(status=lambda: FakeArtStatus()))

    def set(self, path, value):
        self.calls.append(("set", path, value))
        node = self.cfg
        keys = path.split(".")
        for k in keys[:-1]:
            node = node.setdefault(k, {})
        node[keys[-1]] = value

    def set_dota_dir(self, folder):
        self.calls.append(("dota_dir", folder))
        return folder.startswith("C:/")

    def set_voice_source(self, exe):
        self.calls.append(("voice_source", exe))
        self.voice_source = exe
        return True

    def retry_hero_art(self):
        return "started"

    def missing_hero_art(self):
        return ["https://x/a.png", "https://x/b.png"]

    def gsi_installed(self):
        return True

    def install_gsi(self):
        self.calls.append(("install_gsi",))

    def preview_overlay(self):
        self.calls.append(("preview",))

    def compose(self, text, lang=None, mode="copy"):
        self.calls.append(("compose", text, mode))

    def apply(self):
        self.calls.append(("apply",))


def make_api(**kw):
    engine = FakeEngine()
    backend = uiapi.EngineBackend(engine, version="1.2.27", **kw)
    return engine, backend, uiapi.UiApi(backend)


class UiApiSurfaceAndValidationTests(unittest.TestCase):
    def test_the_page_can_only_call_the_four_public_methods(self):
        _, _, api = make_api()
        public = {n for n in dir(api) if not n.startswith("_")}
        self.assertEqual(public, {"get_state", "set", "action", "poll"})
        self.assertFalse(hasattr(api, "engine") or hasattr(api, "backend"))

    def test_unknown_or_malformed_settings_are_refused_and_change_nothing(self):
        engine, _, api = make_api()
        for key, value in (("gsi_token", "x"), ("__class__", 1), ("overlay.font_size", 5), (None, 1), (5, 1), ("accent", "pink"),
                           ("overlay_width", True), ("overlay_width", 14), ("overlay_width", 71), ("overlay_font", "13"),
                           ("overlay_font", 13.5), ("overlay_font", 8), ("save_history", "yes"), ("save_history", 1),
                           ("incoming_target_lang", "english!"), ("incoming_target_lang", 5), ("voice_skip_langs", "en"),
                           ("voice_skip_langs", ["en", 7]), ("voice_skip_langs", ["x" * 9]), ("voice_skip_langs", ["en"] * 61),
                           ("translator_engine", "bing"), ("voice_model", "gigantic"), ("voice_source", "C:/evil.exe"),
                           ("ui_lang", "fr"), ("dota_folder", "x" * 401), ("dota_dir", "C:/x"), ("api_key", "a\x00b"),
                           ("api_key", "k" * 601), ("ai_base_url", "file:///etc/passwd"), ("ai_base_url", "ftp://host"),
                           ("inline_dx", 201), ("inline_dx", True), ("inline_dx", None)):
            result = api.set(key, value)
            self.assertFalse(result["ok"], (key, value))
            self.assertNotEqual(result["error"], "failed", (key, value))      # refused up front, not by crashing
        self.assertEqual(engine.calls, [])

    def test_valid_values_are_accepted_and_normalised(self):
        engine, _, api = make_api()
        self.assertTrue(api.set("overlay_font", 16.0)["ok"])
        self.assertTrue(api.set("overlay_width", 45)["ok"])
        self.assertTrue(api.set("voice_skip_langs", ["EN", "sr", "pt-BR"])["ok"])
        self.assertEqual(engine.calls, [("set", "overlay.font_size", 16), ("set", "overlay.width_frac", 0.45),
                                        ("set", "voice_skip_langs", ["en", "sr", "pt-br"])])
        self.assertIsInstance(engine.calls[0][2], int)

    def test_action_arguments_are_checked(self):
        _, _, api = make_api()
        self.assertFalse(api.action("nope")["ok"])
        self.assertFalse(api.action(5)["ok"])
        self.assertFalse(api.action("send", "text")["ok"])
        self.assertFalse(api.action("send", {"text": "  "})["ok"])
        self.assertFalse(api.action("send", {"text": "x" * 2001})["ok"])
        self.assertFalse(api.action("send", {"text": ["a"]})["ok"])

    def test_a_failing_backend_never_raises_into_the_page(self):
        backend = mock.Mock()
        backend.settings.side_effect = RuntimeError("boom")
        backend.set.side_effect = RuntimeError("boom")
        backend.action.side_effect = RuntimeError("boom")
        backend.drain.side_effect = RuntimeError("boom")
        api = uiapi.UiApi(backend)
        with self.assertLogs("dct.uiapi", level="ERROR"):
            self.assertEqual(api.set("accent", "ti12"), {"ok": False, "error": "failed"})
            self.assertEqual(api.action("send", {"text": "x"}), {"ok": False, "error": "failed"})
        self.assertEqual(api.poll(), [])
        with self.assertRaises(RuntimeError):      # reading state is the one call allowed to surface a real bug
            api.get_state()

    def test_the_module_has_no_network_process_or_window_imports(self):
        tree = ast.parse((ROOT / "app" / "uiapi.py").read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0] or "." + "".join(a.name for a in node.names))
        self.assertEqual(imported & {"webview", "socket", "subprocess", "requests", "urllib", "http", "ssl", "os",
                                     "ctypes", "webbrowser", "multiprocessing", "tkinter"}, set())
        text = (ROOT / "app" / "uiapi.py").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"https?://")
        self.assertNotIn("os.startfile", text)

    def test_the_dota_folder_is_only_handed_to_the_engine_never_opened_here(self):
        text = (ROOT / "app" / "uiapi.py").read_text(encoding="utf-8")
        tree = ast.parse(text)
        imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertEqual(imported & {"pathlib", "glob", "shutil", "io", "tempfile", "fnmatch", "zipfile"}, set())
        calls = {ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
        self.assertEqual({c for c in calls if re.search(r"(^|\.)(open|read_text|read_bytes|write_text|write_bytes|listdir|scandir|walk|"
                                                       r"exists|is_dir|is_file|iterdir|rglob|glob|remove|unlink|rmdir|mkdir)$", c)}, set())
        # two ways in (the typed folder and the "Browse" button), both handed straight to the engine
        self.assertEqual(sorted(ast.unparse(n.func) for n in ast.walk(tree)
                                if isinstance(n, ast.Call) and ast.unparse(n.func).endswith("set_dota_dir")),
                         ["eng.set_dota_dir", "self.engine.set_dota_dir"])


class EngineBackendTests(unittest.TestCase):
    def test_state_maps_the_engine_to_the_page_keys(self):
        _, _, api = make_api()
        state = api.get_state()
        cfg, status = state["cfg"], state["status"]
        self.assertEqual((cfg["translator_engine"], cfg["ui_lang"], cfg["overlay_font"], cfg["outgoing_lang"]), ("gemini", "en", 13, "es"))
        self.assertEqual((cfg["accent"], cfg["density"]), ("dota", "compact"))
        self.assertEqual((cfg["voice_source"], cfg["voice_skip_langs"], cfg["dota_folder"]), ("dota2.exe", ["en"], "C:/dota"))
        self.assertEqual(status["art"], {"saved": 70, "total": 76, "extra": 2, "running": True, "reason": "axe: HTTP 429"})
        self.assertEqual((status["gsi"], status["version"]), (True, "1.2.27"))
        self.assertTrue(set(cfg) <= set(uiapi.SETTINGS))

    def test_the_status_action_is_the_status_of_the_state_without_settings(self):
        _, _, api = make_api()
        answer = api.action("status")
        self.assertEqual(set(answer), {"ok", "status"})
        self.assertEqual(set(answer["status"]), set(api.get_state()["status"]))

    def test_the_state_never_contains_a_key_or_the_gsi_token(self):
        _, _, api = make_api()
        text = json.dumps(api.get_state(), ensure_ascii=False)
        self.assertNotIn("BLOB", text)
        self.assertNotIn("TOKEN-SECRET", text)
        self.assertEqual(api.get_state()["cfg"]["api_key"], uiapi.MASK)

    def test_no_stored_key_means_an_empty_field_and_the_free_service_has_none(self):
        engine, _, api = make_api()
        engine.cfg["ai_keys_enc"] = {}
        self.assertEqual(api.get_state()["cfg"]["api_key"], "")
        engine.cfg["translator_engine"] = "google"
        self.assertEqual(api.get_state()["cfg"]["translator_engine"], "google")
        self.assertEqual(api.get_state()["cfg"]["api_key"], "")

    def test_choosing_the_service_asks_the_page_to_redraw(self):
        engine, _, api = make_api()
        self.assertEqual(api.set("translator_engine", "google"), {"ok": True, "refresh": True})
        self.assertEqual(engine.calls, [("set", "translator_engine", "google")])

    def test_a_typed_key_is_encrypted_saved_and_applied_but_the_mask_changes_nothing(self):
        engine, _, api = make_api()
        with mock.patch("app.ai.encrypt_key", side_effect=lambda k: "ENC:" + k) as enc:
            self.assertTrue(api.set("api_key", uiapi.MASK)["ok"])
            enc.assert_not_called()
            self.assertEqual(engine.calls, [])
            self.assertTrue(api.set("api_key", "  my-key \n")["ok"])
            enc.assert_called_once_with("my-key")
        self.assertEqual(engine.cfg["ai_keys_enc"]["gemini"], "ENC:my-key")
        # Engine.set saves and reconfigures the translator
        self.assertEqual([c[:2] for c in engine.calls], [("set", "ai_keys_enc")])

    def test_chatgpt_and_the_free_service_take_no_typed_key(self):
        engine, _, api = make_api()
        for engine_id in ("chatgpt", "google"):
            engine.cfg["translator_engine"] = engine_id
            before = json.dumps(engine.cfg["ai_keys_enc"])
            with mock.patch("app.ai.encrypt_key", side_effect=lambda k: "ENC:" + k) as enc:
                result = api.set("api_key", "abc")
            self.assertFalse(result["ok"], engine_id)
            self.assertNotEqual(result["error"], "failed")
            enc.assert_not_called()
            self.assertEqual(engine.calls, [])
            self.assertEqual(json.dumps(engine.cfg["ai_keys_enc"]), before)

    def test_dota_folder_is_checked_by_the_engine_and_the_voice_source_is_a_program_name(self):
        engine, _, api = make_api()
        self.assertFalse(api.set("dota_folder", "")["ok"])
        self.assertFalse(api.set("dota_folder", "D:/nothing")["ok"])
        self.assertTrue(api.set("dota_folder", "C:/Games/dota 2 beta")["ok"])
        self.assertTrue(api.set("voice_source", "msedge.exe")["ok"])
        self.assertIn(("voice_source", "msedge.exe"), engine.calls)
        self.assertEqual(api.get_state()["cfg"]["voice_source"], "msedge.exe")

    def test_inline_mode_needs_the_game_like_look_as_in_the_classic_window(self):
        engine, _, api = make_api()
        self.assertFalse(api.set("dota_inline", True)["ok"])
        self.assertEqual(engine.calls, [])
        engine.cfg["overlay"]["dota_style"] = True
        self.assertTrue(api.set("dota_inline", True)["ok"])
        self.assertTrue(api.set("dota_inline", False)["ok"])
        self.assertEqual(engine.calls, [("set", "overlay.dota_inline", True), ("set", "overlay.dota_inline", False)])

    def test_outgoing_language_and_the_window_choices_map_to_their_config_places(self):
        engine, _, api = make_api()
        api.set("outgoing_lang", "pt")
        api.set("accent", "ti12")
        self.assertEqual([c[1:] for c in engine.calls], [("outgoing_lang", "pt"), ("webui.accent", "ti12")])
        self.assertEqual(api.get_state()["cfg"]["accent"], "ti12")

    def test_auto_outgoing_language_and_its_fallback_are_separate_settings(self):
        engine, _, api = make_api()
        engine.cfg["outgoing_lang"] = "auto"
        cfg = api.get_state()["cfg"]
        self.assertEqual((cfg["outgoing_lang"], cfg["outgoing_fallback_lang"]), ("auto", "ru"))

    def test_send_only_translates_and_copies_whatever_channel_the_page_asks_for(self):
        engine, _, api = make_api()
        for channel in ("all", "allies", "team", "../x"):
            self.assertTrue(api.action("send", {"text": " hola ", "channel": channel})["ok"])
        self.assertEqual({c[2] for c in engine.calls if c[0] == "compose"}, {"copy"})
        self.assertEqual({c[1] for c in engine.calls if c[0] == "compose"}, {"hola"})
        source = (ROOT / "app" / "uiapi.py").read_text(encoding="utf-8")
        self.assertNotRegex(source, r"mode=[\"'](?:team|all)[\"']")

    def test_open_folder_takes_a_name_never_a_path(self):
        opened = []
        _, _, api = make_api(open_folder=lambda which: opened.append(which) or True)
        self.assertTrue(api.action("open_folder", {"which": "art"})["ok"])
        self.assertTrue(api.action("open_folder", {"which": "data"})["ok"])
        self.assertTrue(api.action("open_folder", {})["ok"])                       # default: the pictures
        for bad in ("C:/Windows", "..", "", None, 3, ["art"], "x", "ART", "art/"):
            self.assertFalse(api.action("open_folder", {"which": bad})["ok"], bad)
        self.assertEqual(opened, ["art", "data", "art"])
        self.assertFalse(make_api()[2].action("open_folder", {"which": "art"})["ok"])   # no opener handed in

    def test_copy_needs_the_launchers_function_and_a_sane_text(self):
        copied = []
        _, _, api = make_api(copy=lambda text: copied.append(text) or True)
        self.assertTrue(api.action("copy", {"text": "abc"})["ok"])
        self.assertFalse(api.action("copy", {"text": 5})["ok"])
        self.assertFalse(api.action("copy", {"text": "x" * 50001})["ok"])
        self.assertEqual(copied, ["abc"])
        self.assertFalse(make_api()[2].action("copy", {"text": "abc"})["ok"])

    def test_art_actions_and_overlay_actions_run_through_the_engine(self):
        ran = []
        engine, _, api = make_api(run_on_ui=lambda fn: ran.append(fn.__name__) or fn())
        self.assertEqual(api.action("art_retry")["result"], "started")
        self.assertEqual(api.action("art_missing")["text"], "https://x/a.png\nhttps://x/b.png")
        self.assertTrue(api.action("preview_overlay")["ok"])
        self.assertTrue(api.action("gsi_install")["ok"])
        self.assertEqual(ran, ["preview_overlay", "install_gsi"])

    def test_gsi_install_failure_is_reported_not_raised(self):
        engine, _, api = make_api()
        engine.install_gsi = mock.Mock(side_effect=PermissionError("denied"))
        self.assertEqual(api.action("gsi_install"), {"ok": False, "error": "denied", "dialog": True})

    def test_provider_test_uses_a_separate_provider_instance_and_reports_errors(self):
        engine, _, api = make_api()
        provider = mock.Mock()
        provider.translate.return_value = ("Hola", "en")
        provider.resolved_model.return_value = "model-x"
        with mock.patch("app.ai.new_provider", return_value=provider) as new, mock.patch("app.ai.decrypt_key", return_value="K"):
            answer = api.action("test_provider")
            self.assertTrue(answer["ok"])
            self.assertIn("model-x", answer["text"])
            self.assertIn("Hola", answer["text"])
            new.assert_called_once_with("gemini")
            provider.configure.assert_called_once_with("K", "", "")
            provider.translate.side_effect = TimeoutError("slow")
            answer = api.action("test_provider")
            self.assertFalse(answer["ok"])
            self.assertIn("slow", answer["text"])
        engine.cfg["translator_engine"] = "google"
        self.assertTrue(api.action("test_provider")["ok"])

    def test_status_survives_a_broken_picture_store(self):
        engine, _, api = make_api()
        engine.speakers = None
        engine.gsi_installed = mock.Mock(side_effect=OSError)
        status = api.get_state()["status"]
        self.assertEqual((status["gsi"], status["art"]["total"]), (False, 0))


class ChatFeedTests(unittest.TestCase):
    REC = {"direction": "in", "channel": "team", "player_id": 3, "player_name": "Glodar", "src_lang": "ru",
           "original": "привет", "translated": "hi", "ts": "2026-12-20T21:14:05", "hero_name": "pudge", "icon": b"png"}

    def test_a_record_becomes_a_live_line_without_the_hero(self):
        line = uiapi.chat_line(self.REC)
        self.assertEqual({k: line[k] for k in ("name", "channel", "text", "translation", "lang", "time", "mine")},
                         {"name": "Glodar", "channel": "allies", "text": "привет", "translation": "hi", "lang": "ru",
                          "time": "21:14", "mine": False})
        self.assertRegex(line["color"], r"^#[0-9A-Fa-f]{6}$")
        self.assertNotIn("pudge", json.dumps(line))
        self.assertEqual(set(line), {"name", "color", "channel", "text", "translation", "lang", "tgt", "time", "date", "mine",
                                     "dir", "match", "icon", "saved", "slot"})
        self.assertEqual(line["icon"], "data:image/png;base64,cG5n")      # the small portrait History already keeps
        self.assertEqual(line["date"], "2026-12-20")

    def test_unknown_speakers_own_lines_and_odd_records(self):
        self.assertEqual(uiapi.chat_line({**self.REC, "player_name": "", "player_id": 4})["name"], "Orange")   # the seat colour
        self.assertEqual(uiapi.chat_line({**self.REC, "player_name": "", "player_id": None})["name"], "?")
        mine = uiapi.chat_line({"direction": "out", "channel": "", "tgt_lang": "es", "original": "a", "translated": "b", "ts": ""})
        self.assertEqual((mine["name"], mine["mine"], mine["channel"], mine["time"], mine["lang"]), ("You", True, "", "", "??"))
        self.assertEqual(uiapi.chat_line({"direction": "voice", "player_id": None})["name"], "Voice")
        self.assertEqual(uiapi.chat_line({"direction": "in", "player_id": 99, "channel": "all"})["name"], "?")

    def test_poll_drains_records_and_composed_and_ignores_other_events(self):
        engine, _, api = make_api()
        engine.events.put(("record", self.REC))
        engine.events.put(("voice_status", "running"))
        engine.events.put(("composed", ({**self.REC, "direction": "out"}, "copy")))
        engine.events.put(("composed", ({**self.REC, "direction": "out"}, "team")))
        lines = api.poll()
        self.assertEqual([x.get("composed", False) for x in lines], [False, True, True])   # an answer is not a line
        self.assertEqual([x.get("copy") for x in lines], [None, True, False])   # the in-game box types its own lines
        self.assertEqual(api.poll(), [])

    def test_a_burst_is_handed_over_in_pieces_and_nothing_is_lost(self):
        engine, _, api = make_api()
        for i in range(250):
            engine.events.put(("record", {**self.REC, "original": str(i)}))
        first, second = api.poll(), api.poll()
        self.assertEqual((len(first), len(second), len(api.poll())), (200, 50, 0))
        self.assertEqual([m["text"] for m in first + second], [str(i) for i in range(250)])


if __name__ == "__main__":
    unittest.main()
