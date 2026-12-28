"""v1.2.30: fixes found while reviewing the window interface.

AI1  settings are changed and saved under one lock: the window calls in from several threads
AI2  the voice component sizes are measured once and remembered until something can have changed them
AI3  the page: status refresh without a full state, nothing while hidden; only the window's own messages are copied to
     the clipboard; changing the interface language reads the state again
AI4  the demo window answers the same actions; language names in the schema
AI5  no page shows an unfilled {placeholder}; the message box and the History tools stay in reach while lines scroll
"""
import json
import os
import re
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_engine_phase_a import bare_engine  # noqa: E402  (installs the platform stubs app.core needs)
from test_v1_2_27 import NODE, FakeEngine, make_api, node_eval, read  # noqa: E402

from app import config as cfgmod  # noqa: E402
from app import uiapi, uischema, voicejobs  # noqa: E402
from app.i18n import STRINGS as CLASSIC_STR  # noqa: E402
from app.voice.engine import MODEL_NEEDS  # noqa: E402


def temp_config(test):
    folder = tempfile.TemporaryDirectory()
    test.addCleanup(folder.cleanup)
    path = Path(folder.name)
    for name, value in (("APP_DIR", path), ("CONFIG_PATH", path / "config.json")):
        patcher = mock.patch.object(cfgmod, name, value)
        patcher.start()
        test.addCleanup(patcher.stop)
    return path / "config.json"


def held_by_me() -> bool:
    return cfgmod.LOCK._is_owned()


class SaveLockTests(unittest.TestCase):
    def test_a_save_waits_until_a_change_in_progress_is_finished(self):
        target = temp_config(self)
        done = threading.Event()
        with cfgmod.LOCK:
            worker = threading.Thread(target=lambda: (cfgmod.save({"a": 1}), done.set()), daemon=True)
            worker.start()
            self.assertFalse(done.wait(0.15))
            self.assertFalse(target.exists())
        self.assertTrue(done.wait(3))
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"a": 1})

    def test_many_threads_changing_and_saving_leave_a_whole_file(self):
        target = temp_config(self)
        cfg, errors = {"keys": {}}, []

        def work(n):
            try:
                for i in range(40):
                    with cfgmod.LOCK:
                        cfg["keys"][f"{n}-{i}"] = i
                        cfgmod.save(cfg)
            except Exception as exc:     # pragma: no cover - this is what the test is about
                errors.append(repr(exc))

        threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(errors, [])
        self.assertEqual(len(json.loads(target.read_text(encoding="utf-8"))["keys"]), 320)

    def engine(self):
        engine = bare_engine({"overlay": {}, "voice_enabled": False, "download_hero_art": False})
        engine.apply = mock.Mock(side_effect=lambda: seen.append(("apply", held_by_me())))
        engine.sync_voice = mock.Mock(side_effect=lambda **kw: seen.append(("voice", held_by_me())))
        engine.sync_hero_art = mock.Mock(side_effect=lambda: seen.append(("art", held_by_me())))
        seen = []
        return engine, seen

    def test_engine_set_saves_under_the_lock_and_starts_services_outside_it(self):
        engine, seen = self.engine()
        with mock.patch.object(cfgmod, "save", side_effect=lambda c: seen.append(("save", held_by_me()))):
            engine.set("voice_enabled", True)
            engine.set("download_hero_art", True)
        self.assertEqual(seen, [("save", True), ("apply", True), ("voice", False), ("save", True), ("apply", True), ("art", False)])
        self.assertFalse(held_by_me())

    def test_the_rotating_sign_in_token_is_saved_under_the_lock(self):
        engine, seen = self.engine()
        with mock.patch.object(cfgmod, "save", side_effect=lambda c: seen.append(("save", held_by_me()))), \
                mock.patch("app.ai.encrypt_key", side_effect=lambda v: "ENC"):
            engine._save_chatgpt_session("{}")
        self.assertEqual(seen, [("save", True)])
        self.assertEqual(engine.cfg["ai_keys_enc"], {"chatgpt": "ENC"})


class WatchedKeys(dict):
    """Records whether the settings lock was held when a key was written."""

    def __init__(self, *a):
        super().__init__(*a)
        self.writes = []

    def __setitem__(self, key, value):
        self.writes.append((key, held_by_me()))
        super().__setitem__(key, value)


class SecretWritesAreLockedTests(unittest.TestCase):
    def test_typed_key_and_sign_out_write_under_the_lock(self):
        engine, backend, api = make_api(spawn=lambda fn, name: None)
        keys = WatchedKeys({"gemini": "BLOB"})
        engine.cfg["ai_keys_enc"] = keys
        with mock.patch("app.ai.encrypt_key", side_effect=lambda v: "ENC:" + v):
            self.assertTrue(api.set("api_key", "  secret  ")["ok"])
            with mock.patch.object(backend, "_ai_session", return_value={}):
                self.assertEqual(api.action("ai_logout", {}), {"ok": True})
        self.assertEqual(keys.writes, [("gemini", True), ("chatgpt", True)])
        self.assertEqual(keys["gemini"], "ENC:secret")
        self.assertFalse(held_by_me())

    def test_a_finished_sign_in_writes_under_the_lock(self):
        jobs = []
        engine, backend, api = make_api(spawn=lambda fn, name: jobs.append(fn))
        engine.cfg.update({"translator_engine": "openrouter", "ai_keys_enc": WatchedKeys()})
        with mock.patch("app.ai.openrouter_login", return_value="tok"), \
                mock.patch("app.ai.encrypt_key", side_effect=lambda v: "ENC:" + v), \
                mock.patch.object(backend, "_ai_session", return_value={}):
            self.assertEqual(api.action("ai_login", {}), {"ok": True})
            jobs[0]()
        self.assertEqual(engine.cfg["ai_keys_enc"].writes, [("openrouter", True)])
        self.assertEqual(engine.cfg["ai_keys_enc"]["openrouter"], "ENC:tok")


class ComponentCacheTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        _, self.backend, _ = make_api(clock=lambda: self.now)
        self.backend._jobs = types.SimpleNamespace(finished=0)
        self.asked = []
        self.veng = types.SimpleNamespace(component_info=lambda c: self.asked.append(c) or c.upper())

    def passes(self, phase="idle") -> int:
        self.backend._components(self.veng, phase)
        return len(self.asked) // len(voicejobs.COMPONENTS)

    def test_sizes_are_measured_once_until_they_can_have_changed(self):
        self.assertEqual(self.passes(), 1)
        self.assertEqual(self.backend._components(self.veng, "idle"), {c: c.upper() for c in voicejobs.COMPONENTS})
        self.assertEqual(self.passes(), 1)
        self.now += uiapi.VOICE_INFO_SECONDS - 0.1
        self.assertEqual(self.passes(), 1)
        self.now += 0.1
        self.assertEqual(self.passes(), 2)                  # old enough: files may have been removed by hand
        self.assertEqual(self.passes("downloading"), 3)     # a job moved on
        self.backend._jobs.finished = 1
        self.assertEqual(self.passes("downloading"), 4)     # a job ended
        self.assertEqual(self.passes("downloading"), 4)


class FinishedCounterTests(unittest.TestCase):
    def jobs(self, install=None, remove=None):
        class Cancelled(Exception):
            pass

        def do_install(*a, **kw):
            if install == "fail":
                raise OSError("disk full")
            if install == "cancel":
                raise Cancelled()

        def do_remove(component):
            if remove == "fail":
                raise OSError("in use")
            return types.SimpleNamespace(left=[])

        veng = types.SimpleNamespace(Cancelled=Cancelled, MODELS={}, install=do_install, remove_component=do_remove,
                                     component_info=lambda c: types.SimpleNamespace(size_mb=5), plan_component=lambda c: [("engine", [])],
                                     device_for=lambda *a: "cpu")
        engine = types.SimpleNamespace(cfg={}, set=mock.Mock(), sync_voice=mock.Mock(), wait_voice_idle=mock.Mock())
        return voicejobs.VoiceJobs(engine, veng, lambda key, **kw: key, spawn=lambda fn, name: fn())

    def test_every_ended_install_and_removal_counts_also_failed_and_cancelled_ones(self):
        for install, remove in ((None, None), ("fail", "fail"), ("cancel", None)):
            with self.subTest(install=install):
                jobs = self.jobs(install, remove)
                self.assertTrue(jobs.install("engine"))
                self.assertTrue(jobs.confirm(True))
                self.assertEqual(jobs.finished, 1)
                self.assertTrue(jobs.uninstall("cuda"))
                self.assertTrue(jobs.confirm(True))
                self.assertEqual(jobs.finished, 2)
                self.assertFalse(jobs.busy())

    def test_a_declined_question_does_not_count(self):
        jobs = self.jobs()
        jobs.install("engine")
        jobs.confirm(False)
        self.assertEqual(jobs.finished, 0)


class StatusAndCopyTests(unittest.TestCase):
    def test_the_status_action_returns_the_status_alone(self):
        _, backend, api = make_api()
        out = api.action("status", {})
        self.assertEqual(sorted(out), ["ok", "status"])
        self.assertEqual(sorted(out["status"]), sorted(api.get_state()["status"]))
        self.assertNotIn("BLOB", json.dumps(out))

    def test_only_messages_written_in_the_window_ask_for_the_clipboard(self):
        engine, _, api = make_api()
        rec = {"direction": "out", "original": "hola", "translated": "hi", "channel": "team"}
        engine.events.put(("composed", (rec, "copy")))
        engine.events.put(("composed", (rec, "team")))
        engine.events.put(("record", rec))
        out = api.poll()
        self.assertEqual([line.get("copy", False) for line in out], [True, False, False])
        self.assertEqual([line.get("composed", False) for line in out], [True, True, False])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_page_copies_exactly_those(self):
        code = ("(async () => { const copied = []; globalThis.pywebview = { api: { "
                "poll: async () => [{composed: true, translation: 'ingame', copy: false}, {composed: true, translation: '', copy: true}, {translation: 'other'}, {composed: true, translation: 'mine', copy: true}], "
                "action: async (n, a) => { if (n === 'copy') copied.push(a.text); return {ok: true}; } } }; "
                "await ui.pollChat(); clearTimeout(ui._test.S.composeTimer); return {copied, lines: ui._test.S.feed.length}; })()")
        self.assertEqual(node_eval(code), {"copied": ["mine"], "lines": 1})

    @unittest.skipUnless(NODE, "node is not installed")
    def test_no_status_requests_while_the_window_is_hidden(self):
        code = ("(async () => { const asked = []; globalThis.pywebview = { api: { action: async (n) => (asked.push(n), {ok: true}) } }; "
                "globalThis.document = { hidden: true }; await ui._test.refreshStatus(); const hidden = asked.length; "
                "globalThis.document = { hidden: false }; await ui._test.refreshStatus(); return {hidden, asked}; })()")
        self.assertEqual(node_eval(code), {"hidden": 0, "asked": ["status"]})

    @unittest.skipUnless(NODE, "node is not installed")
    def test_changing_the_interface_language_reads_the_state_again(self):
        code = ("(async () => { const calls = []; globalThis.pywebview = { api: { set: async (k, v) => (calls.push(['set', k, v]), {ok: true}), "
                "get_state: async () => (calls.push(['get_state']), {cfg: {ui_lang: 'es'}, status: {}}) } }; "
                "const pick = (key, value) => Promise.resolve(ui._test.onChange({target: {dataset: {select: key}, value}})).catch(() => {}); "
                "await pick('ui_lang', 'es'); const lang = calls.length; await pick('outgoing_lang', 'ru'); return {lang, calls}; })()")
        out = node_eval(code)
        self.assertEqual(out["calls"][:2], [["set", "ui_lang", "es"], ["get_state"]])
        self.assertEqual(out["calls"][2:], [["set", "outgoing_lang", "ru"]])      # other choices do not


class DemoAndSchemaTests(unittest.TestCase):


    def test_interface_languages_start_with_english_and_voice_names_have_no_region(self):
        schema = uischema.public_schema()
        ui_lang = next(s for s in schema["settings"] if s["key"] == "ui_lang")
        self.assertEqual([code for code, _ in ui_lang["options"]], ["en", "es"])
        codes = [code for code, _ in schema["voiceLanguages"]]
        self.assertEqual(len(codes), len(set(codes)))
        for _, name in schema["voiceLanguages"]:
            self.assertNotIn("(", name)


class PlaceholderTests(unittest.TestCase):
    def test_the_voice_figures_are_the_engine_ones_and_fill_the_classic_text(self):
        needs = uischema.public_schema()["voiceNeeds"]
        self.assertEqual(needs, {"turbo_vram": f"{MODEL_NEEDS['turbo'][0]:g}", "turbo_ram": f"{MODEL_NEEDS['turbo'][1]:g}",
                                 "small_vram": f"{MODEL_NEEDS['small'][0]:g}", "small_ram": f"{MODEL_NEEDS['small'][1]:g}"})
        for lang in ("en", "es"):
            wanted = set(re.findall(r"\{(\w+)\}", CLASSIC_STR[lang]["voice_requirements"]))
            self.assertTrue(wanted and wanted <= set(needs), wanted)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_every_text_with_a_placeholder_is_given_its_values(self):
        texts = node_eval("({en: Object.assign({}, CLASSIC.en, I18N.STR.en), es: Object.assign({}, CLASSIC.es, I18N.STR.es)})")
        needs = set(uischema.public_schema()["voiceNeeds"])
        calls = re.findall(r"""\bt\(\s*"([a-z0-9_]+)"\s*(\)|,\s*SCHEMA\.voiceNeeds|,\s*\{[^{}]*\})""", read("ui.js"))
        self.assertGreater(len(calls), 80)
        for key, args in calls:
            for lang in ("en", "es"):
                wanted = set(re.findall(r"\{(\w+)\}", texts[lang].get(key, "")))
                given = needs if "voiceNeeds" in args else set(re.findall(r"[{,]\s*(\w+)", args[1:]))
                self.assertEqual(wanted - given, set(), (lang, key, args))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_no_settings_tab_shows_a_brace_placeholder(self):
        code = ("(() => { ui._test.S.cfg = Object.assign({}, ...SCHEMA.settings.map((s) => ({[s.key]: s.default}))); "
                "ui._test.S.meta = {engines: [], ai: {}}; return SCHEMA.tabs.map((tab) => ui._test.renderTab(tab)).join(''); })()")
        for lang_html in (node_eval(code),):
            self.assertEqual(re.findall(r"\{[a-z_]+\}", lang_html), [])


class PinnedToolsTests(unittest.TestCase):
    def test_a_browser_is_told_not_to_translate_other_players_chat_by_itself(self):
        self.assertRegex(read("index.html"), r'<html[^>]*\btranslate="no"')

    def test_the_message_box_and_the_history_tools_stay_in_reach(self):
        # since 2.0.2 the page does not scroll on Live and History: only the list does, between them
        css = read("ui.css")
        self.assertRegex(css, r"\.view\.split \{[^}]*display: flex; flex-direction: column")
        self.assertRegex(css, r"\.view\.split > \* \{ flex: none; \}")
        self.assertRegex(css, r"\.view > \.pane \{[^}]*flex: 1 1 0; min-height: \d+px")
        self.assertRegex(css, r"\n\.feed \{[^}]*height: 100%; overflow-y: auto")
        self.assertIn('view.classList.toggle("split", S.page === "live" || S.page === "history")', read("ui.js"))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_answer_of_a_sent_message_is_inside_the_pinned_box(self):
        html = node_eval("(() => { ui._test.S.page = 'live'; const v = {innerHTML: ''}; return ui._test.S.compose && ui._test.renderLive(); })()")
        box = html[html.index('<div class="compose">'):]
        self.assertEqual(box.count("<div"), box.count("</div>"))
        for part in ('id="composeText"', 'data-act="send"', 'id="composeStatus"'):
            self.assertIn(part, box)
        self.assertTrue(box.rstrip().endswith("</p></div>"))


class SignInSaveOrderTests(unittest.TestCase):
    """Engine.set holds the settings lock while it configures the provider (which takes the provider's lock).
    Saving a renewed token takes the settings lock, so it must happen with the provider's lock already released."""

    def renew(self, status, answer):
        from app.ai import chatgpt_plan
        provider = chatgpt_plan.ChatGPTPlan()
        provider.creds = {"access_token": "old", "expires_at": 0, "refresh_token": "rt", "client_id": "c"}
        locked = []
        response = mock.Mock(status_code=status)
        response.json.return_value = answer
        with mock.patch.object(chatgpt_plan, "SAVE_HOOK", lambda _creds: locked.append(provider._lock.locked())), \
                mock.patch.object(provider._session, "post", return_value=response):
            try:
                provider._access_token()
            except chatgpt_plan.NeedsLogin:
                pass
        return locked

    def test_a_renewed_token_is_saved_outside_the_provider_lock(self):
        self.assertEqual(self.renew(200, {"access_token": "new", "expires_in": 3600}), [False])

    def test_an_expired_session_is_recorded_outside_the_provider_lock(self):
        self.assertEqual(self.renew(400, {"error": "invalid_grant"}), [False])


class DetectDotaFolderTests(unittest.TestCase):
    def engine(self):
        from app import core
        engine = core.Engine.__new__(core.Engine)
        engine.dota_dir, engine.saved = None, []
        engine.set = lambda path, value: engine.saved.append((path, value))
        return engine

    def test_a_found_folder_is_used_and_saved(self):
        with tempfile.TemporaryDirectory() as root:
            game = Path(root) / "dota 2 beta" / "game" / "dota"
            (game / "cfg").mkdir(parents=True)
            engine = self.engine()
            with mock.patch("app.dota.find_dota_dir", return_value=game):
                self.assertTrue(engine.detect_dota_dir())
            self.assertEqual(engine.dota_dir, game)
            self.assertEqual(engine.saved, [("dota_dir", str(game))])

    def test_nothing_found_changes_nothing(self):
        engine = self.engine()
        engine.dota_dir = Path("chosen-by-hand")
        with mock.patch("app.dota.find_dota_dir", return_value=None):
            self.assertFalse(engine.detect_dota_dir())
        self.assertEqual((engine.dota_dir, engine.saved), (Path("chosen-by-hand"), []))


if __name__ == "__main__":
    unittest.main()
