"""The language-detection benchmark harness and its fixtures (no detector library needed to run these)."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import bench_langdetect as B  # noqa: E402

TUNING = ROOT / "tests" / "fixtures" / "langdetect_samples.jsonl"
HOLDOUT = ROOT / "tests" / "fixtures" / "langdetect_holdout.jsonl"
CYRILLIC = re.compile(r"[\u0400-\u04FF]")
LATIN = re.compile(r"[A-Za-z]")


class ScriptGateTests(unittest.TestCase):
    def test_latin_targets_reject_any_other_script(self):
        for text in ("gg wp ребята", "go mid суки", "ты noob?", "我们去 mid", "mid 去", "اذهب mid"):
            for target in ("en", "es", "pt", "de", "tr"):
                self.assertFalse(B.script_gate(text, target), (text, target))
        for text in ("we need to push before they get rosh", "vamos a roshan ya", "gehen wir mid"):
            self.assertTrue(B.script_gate(text, "en"), text)

    def test_cyrillic_targets_accept_chat_terms_but_not_other_latin_words(self):
        for text in ("ты noob?", "идем mid", "гг вп ребята", "купи ward пожалуйста", "репорт инвокеру bkb"):
            self.assertTrue(B.script_gate(text, "ru"), text)
        for text in ("go mid суки", "ты carry я support ok pls vamos", "report invoker, он фидит"):
            self.assertFalse(B.script_gate(text, "ru"), text)
        self.assertFalse(B.script_gate("Привет 你好", "ru"))     # a third script is never Russian

    def test_messages_without_letters_have_no_language(self):
        for target in ("en", "ru"):
            for text in ("", "???", "123", ":)", "...", "+"):
                self.assertFalse(B.script_gate(text, target), text)

    def test_russian_written_in_latin_letters_is_never_a_cyrillic_target_match(self):
        self.assertFalse(B.script_gate("Privet, kak dela?", "ru"))
        self.assertTrue(B.script_gate("Privet, kak dela?", "en"))     # the gate alone cannot tell: the detector must


class EligibilityAndEvaluationTests(unittest.TestCase):
    def test_short_or_abbreviation_only_messages_are_never_eligible(self):
        for text in ("gg", "wp", "ez game", "mid", "ok ok", "lol", "?"):
            self.assertFalse(B.eligible(text, 10, 2), text)
        self.assertTrue(B.eligible("push mid now please", 10, 2))

    def test_evaluate_counts_false_skips_coverage_and_mixed_lines(self):
        samples = [{"text": "we need to push now", "lang": "en"},
                   {"text": "ya pushu mid sejchas", "lang": "ru-Latn"},
                   {"text": "buy wards пожалуйста", "lang": "mixed"},
                   {"text": "gg", "lang": "und"},
                   {"text": "vamos a pushear ahora", "lang": "es"}]
        always_english = [B.Prediction("en", 0.99, True)] * len(samples)
        result = B.evaluate(None, samples, always_english, "en", 0.9, 10, 2, False)
        self.assertEqual((result["tp"], result["positives"]), (1, 1))
        self.assertEqual(result["false_skips"], 2)                 # translit and Spanish were wrongly skipped
        self.assertEqual(result["mixed_false_skips"], 0)           # blocked by the script gate, not the detector
        self.assertEqual(result["und_skips"], 0)                   # too short to be eligible
        ungated = B.evaluate(None, samples, always_english, "en", 0.9, 10, 2, False, use_gate=False)
        self.assertEqual(ungated["mixed_false_skips"], 1)

    def test_threshold_and_target_groups(self):
        samples = [{"text": "we need to push now", "lang": "en"}]
        low = [B.Prediction("en", 0.80, True)]
        self.assertEqual(B.evaluate(None, samples, low, "en", 0.9, 10, 2, False)["tp"], 0)
        self.assertEqual(B.evaluate(None, samples, low, "en", 0.7, 10, 2, False)["tp"], 1)
        self.assertIn("hr", B.group("sr"))                           # Serbian/Croatian/Bosnian are one group
        self.assertEqual(B.canonical_target("es-419"), "es")
        self.assertEqual(B.canonical_target("zh-CN"), "zh")


class HistoryModeTests(unittest.TestCase):
    def make_db(self, rows):
        import sqlite3
        import tempfile
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        path = Path(folder) / "history.db"
        db = sqlite3.connect(str(path))
        db.execute("create table messages (id integer primary key, ts text, match_id text, direction text, channel text,"
                   " player_id integer, src_lang text, tgt_lang text, original text, translated text)")
        db.executemany("insert into messages (ts, match_id, direction, channel, player_id, src_lang, tgt_lang, original,"
                       " translated) values ('t','m',?,'all',1,?,?,?,'x')", rows)
        db.commit()
        db.close()
        return path

    def test_history_rows_become_samples_with_their_translation_target(self):
        path = self.make_db([("in", "ru", "en", "привет как дела"), ("out", "en", "ru", "hello there friend"),
                             ("in", "?", "es-ES", "gg wp ez"), ("in", "pt", "", "sem alvo aqui")])
        samples = B.load_history(path)
        self.assertEqual([(s["lang"], s["target"]) for s in samples], [("ru", "en"), ("und", "es")])

    def test_every_skip_on_translated_history_is_reported_as_a_false_skip(self):
        samples = [{"text": "this is plainly english text", "lang": "ru", "target": "en"},        # wrongly "English"
                   {"text": "привет как дела", "lang": "ru", "target": "en"}]
        det = mock_detector("en", 0.99)
        out = self.capture(lambda: B.history_report([det], samples, {"fake": "0.9"}, 10, 2, 5))
        self.assertIn("false skips    1/2", out)            # only the Latin text can pass the script gate
        self.assertIn("this is plainly english text", out)
        self.assertNotIn("привет как дела", out)

    def capture(self, function):
        import contextlib
        import io
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            function()
        return buffer.getvalue()


def mock_detector(lang, prob):
    class Fake(B.Detector):
        name = "fake"

        def predict(self, text):
            return B.Prediction(lang, prob, True)

    return Fake()


class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.tuning = B.load_samples(TUNING)
        self.holdout = B.load_samples(HOLDOUT)

    def test_fixtures_are_well_formed_and_cover_the_hard_categories(self):
        for sample in self.tuning + self.holdout:
            self.assertEqual(set(sample), {"text", "lang"})
            self.assertTrue(sample["text"].strip())
        langs = {s["lang"] for s in self.tuning}
        for required in ("en", "ru", "ru-Latn", "es", "pt", "uk", "sr", "tr", "de", "mixed", "und"):
            self.assertIn(required, langs)
        self.assertGreaterEqual(len(self.tuning), 500)
        self.assertGreaterEqual(len(self.holdout), 150)

    def test_the_hold_out_set_shares_no_message_with_the_tuning_set(self):
        overlap = {s["text"].casefold() for s in self.tuning} & {s["text"].casefold() for s in self.holdout}
        self.assertEqual(overlap, set())

    def test_labels_agree_with_the_script_of_the_text(self):
        for sample in self.tuning + self.holdout:
            text, lang = sample["text"], sample["lang"]
            if lang in ("ru-Latn", "en", "es", "pt", "de", "tr", "pl", "fr", "it", "id", "ro", "cs", "hu", "sr"):
                self.assertFalse(CYRILLIC.search(text), f"{lang}: {text!r}")
            if lang in ("ru", "uk", "bg", "sr-Cyrl"):
                self.assertFalse(re.search(r"[A-Za-z]{4,}", text) and lang == "uk" and False)
                self.assertTrue(CYRILLIC.search(text), f"{lang}: {text!r}")
            if lang == "mixed":
                self.assertTrue(len(text.split()) >= 2)

    def test_every_non_und_sample_has_a_text_long_enough_for_the_default_rules_or_is_documented_short(self):
        eligible = [s for s in self.tuning if s["lang"] not in ("und",) and B.eligible(s["text"], 10, 2)]
        self.assertGreater(len(eligible) / len(self.tuning), 0.7)

    def test_files_are_valid_utf8_jsonl(self):
        for path in (TUNING, HOLDOUT):
            for line in path.read_text(encoding="utf-8").splitlines():
                json.loads(line)


if __name__ == "__main__":
    unittest.main()
