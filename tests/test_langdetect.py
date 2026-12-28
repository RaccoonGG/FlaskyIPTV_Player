"""Local language detection: rules, detector selection, engine ordering (ignore list first), packaging."""
import hashlib
import importlib.util
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_engine_phase_a import bare_engine  # noqa: E402  (also installs the platform stubs)

from app import config as cfgmod  # noqa: E402
from app.gsi import ChatMessage  # noqa: E402
from app.langdetect import (DETECTORS, Decision, LocalLanguageFilter, Prediction, create_detector, decide,  # noqa: E402
                            script_gate, target_group)
from app.langdetect import rules  # noqa: E402
from app.langdetect.base import LanguageDetector  # noqa: E402
from app.langdetect.detectors import FASTTEXT_MODEL_SHA256  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "assets" / "lid.176.ftz"
HAVE_FASTTEXT = importlib.util.find_spec("fasttext") is not None and MODEL.is_file()
HAVE_CLD3 = importlib.util.find_spec("gcld3") is not None


class Fake(LanguageDetector):
    def __init__(self, lang="en", prob=0.99, key="fasttext", raises=False):
        self.key, self.name = key, key
        self.lang, self.prob, self.raises, self.calls = lang, prob, raises, 0

    def predict(self, text):
        self.calls += 1
        if self.raises:
            raise RuntimeError("model exploded")
        return Prediction(self.lang, self.prob)


LONG_EN = "we need to push before they get rosh"


class DecideRulesTests(unittest.TestCase):
    def test_confident_target_language_is_skipped(self):
        decision = decide(LONG_EN, "en", Fake("en", 0.99))
        self.assertEqual((decision.skip, decision.reason, decision.lang), (True, "target-language", "en"))

    def test_every_other_outcome_translates_and_says_why(self):
        cases = [
            ("low-confidence", decide(LONG_EN, "en", Fake("en", 0.94))),
            ("other-language", decide(LONG_EN, "en", Fake("fr", 0.99))),
            ("too-short", decide("gg wp", "en", Fake("en", 0.99))),
            ("too-short", decide("push", "en", Fake("en", 0.99))),
            ("script", decide("идем на рошана сейчас", "en", Fake("en", 0.99))),
            ("unavailable", decide(LONG_EN, "en", None)),
            ("error", decide(LONG_EN, "en", Fake(raises=True))),
            ("unsupported-target", decide(LONG_EN, "zh-CN", Fake("zh", 0.99))),
            ("unsupported-target", decide(LONG_EN, "zh-TW", Fake("zh", 0.99))),
            ("unsupported-target", decide(LONG_EN, "", Fake("en", 0.99))),
        ]
        for reason, decision in cases:
            self.assertFalse(decision.skip, reason)
            self.assertEqual(decision.reason, reason)

    def test_the_detector_is_not_even_called_when_a_cheap_rule_already_decides(self):
        for text, target in (("gg", "en"), ("идем на рошана сейчас", "en"), (LONG_EN, "zh-CN")):
            detector = Fake("en", 0.99)
            self.assertFalse(decide(text, target, detector).skip)
            self.assertEqual(detector.calls, 0, text)

    def test_target_is_the_selected_language_not_english(self):
        # Spanish target + Spanish message is skipped; the same Spanish message with an English target is not.
        spanish = "vamos a pushear la torre ahora mismo"
        self.assertTrue(decide(spanish, "es-ES", Fake("es", 0.99)).skip)
        self.assertTrue(decide(spanish, "es-419", Fake("es", 0.99)).skip)
        self.assertFalse(decide(spanish, "en", Fake("es", 0.99)).skip)
        self.assertFalse(decide(LONG_EN, "es-ES", Fake("en", 0.99)).skip)
        russian = "идем на рошана прямо сейчас"
        self.assertTrue(decide(russian, "ru", Fake("ru", 0.99)).skip)
        self.assertFalse(decide(russian, "en", Fake("ru", 0.99)).skip)
        self.assertFalse(decide(russian, "uk", Fake("ru", 0.99)).skip)
        self.assertFalse(decide("Privet, kak dela? idem na rosha", "ru", Fake("ru", 0.99)).skip)   # Latin: not Russian

    def test_close_languages_are_grouped_only_where_they_are_indistinguishable(self):
        self.assertEqual(target_group("sr"), {"sr", "hr", "bs", "sh"})
        self.assertTrue(decide("idemo na rosana sada odmah", "sr", Fake("hr", 0.99)).skip)
        self.assertEqual(target_group("es-419"), {"es"})
        self.assertEqual(target_group("id"), {"id", "in"})
        self.assertFalse(decide("saya pergi ke mid sekarang juga", "id", Fake("ms", 0.99)).skip)   # not merged

    def test_thresholds_are_per_detector_and_can_be_overridden_per_target(self):
        text = LONG_EN
        self.assertFalse(decide(text, "en", Fake("en", 0.92, key="fasttext")).skip)
        self.assertTrue(decide(text, "en", Fake("en", 0.92, key="cld3")).skip)
        with mock.patch.dict(rules.TARGET_THRESHOLDS, {("cld3", "en"): 0.97}):
            self.assertFalse(decide(text, "en", Fake("en", 0.92, key="cld3")).skip)
        self.assertEqual(rules.THRESHOLDS["fasttext"], 0.95)


class ScriptGateTests(unittest.TestCase):
    def test_latin_targets_reject_any_other_script(self):
        for text in ("gg wp ребята", "go mid суки", "ты noob?", "我们去 mid", "اذهب mid", "go mid ほげ"):
            for target in ("en", "es", "pt", "de", "tr", "sr"):
                self.assertFalse(script_gate(text, target), (text, target))
        self.assertTrue(script_gate("vamos a roshan ya", "es"))

    def test_cyrillic_targets_accept_chat_terms_but_nothing_else_latin(self):
        for text in ("ты noob?", "идем mid", "купи ward пожалуйста", "репорт инвокеру bkb"):
            self.assertTrue(script_gate(text, "ru"), text)
        for text in ("go mid суки", "ты carry я support vamos", "Привет 你好"):
            self.assertFalse(script_gate(text, "ru"), text)

    def test_letters_of_another_cyrillic_language_block_the_skip(self):
        self.assertFalse(script_gate("привіт як справи їжак", "ru"))       # Ukrainian letters
        self.assertFalse(script_gate("привет как дела ёжик ыы", "uk"))     # Russian letters
        self.assertTrue(script_gate("привіт як справи", "uk"))
        self.assertTrue(script_gate("привет как дела", "ru"))

    def test_non_latin_targets_need_their_own_script(self):
        self.assertTrue(script_gate("안녕하세요 여러분", "ko"))
        self.assertTrue(script_gate("สวัสดีทุกคน", "th"))
        self.assertTrue(script_gate("مرحبا بالجميع", "ar"))
        self.assertTrue(script_gate("שלום לכולם", "he"))
        self.assertTrue(script_gate("नमस्ते दोस्तों", "hi"))
        self.assertTrue(script_gate("γεια σας όλοι", "el"))
        self.assertTrue(script_gate("こんにちは みなさん", "ja"))
        self.assertFalse(script_gate("我们去中路吧", "ja"))                # Han only could be Chinese
        self.assertFalse(script_gate("안녕하세요", "ja"))
        self.assertTrue(script_gate("مرحبا بكم", "fa"))                    # Arabic script is shared by ar/fa
        self.assertFalse(script_gate("hello everybody", "ko"))

    def test_text_without_letters_never_passes(self):
        for target in ("en", "ru", "ko"):
            for text in ("", "???", "123", ":)", "..."):
                self.assertFalse(script_gate(text, target), text)


class FilterTests(unittest.TestCase):
    def make(self, cfg=None, factory=None):
        self.cfg = {"skip_local_detection": True, "local_detector": "fasttext", **(cfg or {})}
        self.created = []

        def default_factory(key, path):
            detector = Fake("en", 0.99, key=key)
            self.created.append(key)
            return detector

        return LocalLanguageFilter(lambda: self.cfg, Path("model"), factory=factory or default_factory)

    def test_disabled_setting_means_no_detector_is_even_loaded(self):
        flt = self.make({"skip_local_detection": False})
        flt.prepare(background=False)
        self.assertEqual(flt.status, ("", "off", ""))
        self.assertEqual(flt.decide(LONG_EN, "en"), Decision(False, "disabled"))
        self.assertEqual(self.created, [])

    def test_ready_detector_skips_target_language(self):
        flt = self.make()
        flt.prepare(background=False)
        self.assertEqual(flt.status, ("fasttext", "ready", ""))
        self.assertTrue(flt.decide(LONG_EN, "en").skip)

    def test_before_loading_finishes_everything_is_translated(self):
        gate = threading.Event()

        def slow(key, path):
            gate.wait(3)
            return Fake()

        flt = self.make(factory=slow)
        flt.prepare()                                   # background load
        self.assertEqual(flt.status[1], "loading")
        self.assertEqual(flt.decide(LONG_EN, "en").reason, "unavailable")
        gate.set()
        deadline = time.monotonic() + 3
        while flt.status[1] != "ready" and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(flt.decide(LONG_EN, "en").skip)

    def test_a_broken_detector_fails_open_and_reports_why(self):
        def broken(key, path):
            raise ImportError("no module named fasttext")

        flt = self.make(factory=broken)
        flt.prepare(background=False)
        key, state, error = flt.status
        self.assertEqual((key, state), ("fasttext", "unavailable"))
        self.assertIn("ImportError", error)
        self.assertFalse(flt.decide(LONG_EN, "en").skip)

    def test_changing_the_detector_setting_loads_the_other_one(self):
        flt = self.make()
        flt.prepare(background=False)
        self.cfg["local_detector"] = "cld3"
        flt.prepare(background=False)
        self.assertEqual(self.created, ["fasttext", "cld3"])
        self.assertEqual(flt.status[:2], ("cld3", "ready"))
        flt.prepare(background=False)                  # unchanged: nothing is reloaded
        self.assertEqual(self.created, ["fasttext", "cld3"])

    def test_unknown_detector_name_falls_back_to_fasttext(self):
        flt = self.make({"local_detector": "nonsense"})
        flt.prepare(background=False)
        self.assertEqual(flt.status[:2], ("fasttext", "ready"))

    def test_a_load_that_finishes_after_the_selection_changed_is_discarded(self):
        release = threading.Event()
        order = []

        def factory(key, path):
            if key == "fasttext":
                release.wait(3)
            order.append(key)
            return Fake(key=key)

        flt = self.make(factory=factory)
        flt.prepare()                                   # fasttext is slow
        self.cfg["local_detector"] = "cld3"
        flt.prepare()                                   # cld3 loads fast
        deadline = time.monotonic() + 3
        while flt.status[1] != "ready" and time.monotonic() < deadline:
            time.sleep(0.01)
        release.set()
        time.sleep(0.1)
        self.assertEqual(flt.status[:2], ("cld3", "ready"))      # the late fastText result did not overwrite it

    def test_decide_never_raises(self):
        flt = self.make()
        flt.prepare(background=False)
        with mock.patch("app.langdetect.filter.decide", side_effect=RuntimeError("boom")):
            self.assertEqual(flt.decide(LONG_EN, "en").reason, "error")


class EngineOrderTests(unittest.TestCase):
    """The user's 'messages that are not translated' list is applied first; local detection comes second."""

    def engine(self, detector, **cfg):
        engine = bare_engine({"ignore_messages": ["gg", "no translar esto"], "incoming_target_lang": "en",
                              "skip_local_detection": True, "local_detector": "fasttext", **cfg})
        engine.langdetect = LocalLanguageFilter(lambda: engine.cfg, Path("model"), factory=lambda k, p: detector)
        engine.langdetect.prepare(background=False)
        return engine

    def say(self, engine, text):
        engine.on_message(ChatMessage(text=text, player_id=1, channel="all", match_id="42"))

    def test_ignored_messages_never_reach_the_detector_or_the_pipeline(self):
        detector = Fake("en", 0.99)
        engine = self.engine(detector)
        for text in ("gg", "GG", " gg ", "no translar esto"):
            self.say(engine, text)
        self.assertEqual(detector.calls, 0)
        engine._incoming_order.issue.assert_not_called()
        self.assertEqual(engine.stats["skipped_local"], 0)       # ignoring is not counted as a saved request

    def test_an_ignored_message_stays_ignored_even_if_the_detector_would_translate_it(self):
        detector = Fake("fr", 0.99)                               # would say "not English" -> translate
        engine = self.engine(detector, ignore_messages=["push mid now please"])
        self.say(engine, "push mid now please")
        engine._incoming_order.issue.assert_not_called()           # the list wins
        self.assertEqual(detector.calls, 0)

    def test_target_language_messages_are_skipped_without_a_request_or_a_pending_row(self):
        detector = Fake("en", 0.99)
        engine = self.engine(detector)
        self.say(engine, LONG_EN)
        engine._incoming_order.issue.assert_not_called()
        engine.overlay.push_pending.assert_not_called()
        engine._incoming_batcher.push.assert_not_called()
        self.assertEqual(engine.stats["skipped_local"], 1)
        self.assertEqual(detector.calls, 1)

    def test_other_languages_and_uncertain_lines_go_to_the_translator(self):
        engine = self.engine(Fake("en", 0.80))                     # not confident enough
        self.say(engine, LONG_EN)
        self.say(engine, "идем на рошана прямо сейчас")           # blocked by the script gate
        self.assertEqual(engine._incoming_order.issue.call_count, 2)
        self.assertEqual(engine.stats["skipped_local"], 0)

    def test_target_follows_the_selected_language(self):
        engine = self.engine(Fake("es", 0.99), incoming_target_lang="es-ES")
        self.say(engine, "vamos a pushear la torre ahora mismo")
        engine._incoming_order.issue.assert_not_called()
        engine = self.engine(Fake("es", 0.99), incoming_target_lang="en")
        self.say(engine, "vamos a pushear la torre ahora mismo")
        engine._incoming_order.issue.assert_called_once()

    def test_setting_off_translates_everything(self):
        detector = Fake("en", 0.99)
        engine = self.engine(detector, skip_local_detection=False)
        self.say(engine, LONG_EN)
        engine._incoming_order.issue.assert_called_once()
        self.assertEqual(detector.calls, 0)

    def test_chinese_targets_are_never_skipped_locally(self):
        engine = self.engine(Fake("zh", 0.99), incoming_target_lang="zh-CN")
        self.say(engine, "我们需要在肉山之前推塔")
        engine._incoming_order.issue.assert_called_once()

    def test_a_crashing_detector_fails_open(self):
        engine = self.engine(Fake(raises=True))
        self.say(engine, LONG_EN)
        engine._incoming_order.issue.assert_called_once()

    def test_voice_transcripts_respect_the_ignore_list_too(self):
        engine = self.engine(Fake("en", 0.99))
        engine._record = mock.Mock()
        engine.on_voice_text("gg", "en", [1])
        engine._record.assert_not_called()

    def test_source_order_in_on_message_is_ignore_list_then_local_detection(self):
        source = (ROOT / "app" / "core.py").read_text(encoding="utf-8")
        start = source.index("    def on_message(self, msg: ChatMessage):")
        body = source[start:source.index("    def _is_ignored", start)]
        self.assertLess(body.index("self._is_ignored(key)"), body.index("self._skip_as_target_language("))
        self.assertLess(body.index("self._skip_as_target_language("), body.index("_incoming_order.issue()"))


@unittest.skipUnless(HAVE_FASTTEXT, "needs fasttext-predict and assets/lid.176.ftz")
class RealFastTextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = create_detector("fasttext", MODEL)

    def test_model_file_is_the_published_one(self):
        data = MODEL.read_bytes()
        self.assertEqual(len(data), 938013)
        self.assertEqual(hashlib.sha256(data).hexdigest(), FASTTEXT_MODEL_SHA256)

    def test_a_tampered_model_is_refused(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "lid.176.ftz"
            path.write_bytes(MODEL.read_bytes() + b"x")
            with self.assertRaises(ValueError):
                create_detector("fasttext", path)

    def test_basic_predictions(self):
        self.assertEqual(self.detector.predict("we need to push before they get roshan").lang, "en")
        self.assertEqual(self.detector.predict("идем на рошана прямо сейчас").lang, "ru")
        self.assertEqual(self.detector.predict("vamos a la torre ahora").lang, "es")

    def test_translit_and_foreign_lines_are_not_skipped_for_an_english_target(self):
        for text in ("Privet, kak dela?", "Poydem na roshana", "ty chto delaesh", "idi mid noob", "ya afk 2 min",
                     "kupi varda pls", "ya pushu mid ty gank top", "ty carry ya support"):
            self.assertFalse(decide(text, "en", self.detector).skip, text)

    def test_shipped_policy_on_the_benchmark_sets(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import bench_langdetect as B
        sets = {name: B.load_samples(path) for name, path in
                (("tuning", B.DEFAULT_SAMPLES), ("holdout", ROOT / "tests" / "fixtures" / "langdetect_holdout.jsonl"))}
        targets = ["en", "es", "pt", "ru", "de", "tr", "uk", "pl", "fr", "sr"]
        for name, data in sets.items():
            false_skips = covered = positives = 0
            for sample in data:
                for target in targets:
                    lang = sample["lang"]
                    if lang == "und":
                        continue
                    skipped = decide(sample["text"], target, self.detector).skip
                    if lang == target:
                        positives += 1
                        covered += skipped
                    elif skipped and not (target == "sr" and lang == "sr-Cyrl"):
                        false_skips += 1
            self.assertLessEqual(false_skips, 1 if name == "tuning" else 0, name)
            self.assertGreater(covered / positives, 0.30, name)


@unittest.skipUnless(HAVE_FASTTEXT and HAVE_CLD3, "needs both detector libraries")
class DetectorsDifferOnTranslitTests(unittest.TestCase):
    """Documents the user-visible difference the Settings explanation promises."""

    def test_cld3_skips_english_looking_translit_that_fasttext_translates(self):
        fasttext, cld3 = create_detector("fasttext", MODEL), create_detector("cld3", MODEL)
        text = "ty carry ya support"
        self.assertFalse(decide(text, "en", fasttext).skip)
        self.assertTrue(decide(text, "en", cld3).skip)


class PackagingAndSettingsTests(unittest.TestCase):
    def test_both_detectors_are_selectable_and_fasttext_is_the_default(self):
        self.assertEqual(list(DETECTORS), ["fasttext", "cld3"])
        self.assertIs(cfgmod.DEFAULTS["skip_local_detection"], True)
        self.assertEqual(cfgmod.DEFAULTS["local_detector"], "fasttext")

    def test_dependencies_assets_and_notices_are_declared_and_bundled(self):
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("fasttext-predict>=0.9.2.4", requirements)
        self.assertIn("cld3-py>=3.1.0", requirements)
        build = (ROOT / "tools" / "build_exe.py").read_text(encoding="utf-8")
        for needle in ("lid.176.ftz", "THIRD_PARTY_NOTICES.md", '"fasttext"', '"gcld3"'):
            self.assertIn(needle, build)
        self.assertEqual(hashlib.sha256((ROOT / "assets" / "lid.176.ftz").read_bytes()).hexdigest(),
                         FASTTEXT_MODEL_SHA256)
        notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        for needle in ("CC BY-SA 3.0", "lid.176.ftz", FASTTEXT_MODEL_SHA256, "Joulin", "Apache"):
            self.assertIn(needle, notices)


    def test_explanations_name_both_detectors_and_the_tradeoff_in_both_languages(self):
        from app import i18n
        for lang in ("en", "es"):
            table = i18n.STRINGS[lang]
            self.assertIn("ty carry ya support", table["ld_help_fasttext"])
            self.assertIn("ty carry ya support", table["ld_help_cld3"])
            self.assertIn("fastText", table["ld_fasttext"])
            self.assertIn("CLD3", table["ld_cld3"])
        self.assertIn("recommended", i18n.STRINGS["en"]["ld_fasttext"])
        self.assertIn("recomendado", i18n.STRINGS["es"]["ld_fasttext"])
        self.assertIn("always applied first", i18n.STRINGS["en"]["ld_desc"])
        self.assertIn("zh-CN", i18n.STRINGS["en"]["ld_note"])


if __name__ == "__main__":
    unittest.main()
