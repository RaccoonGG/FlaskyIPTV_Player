"""v1.2.25: the user's voice log (2026-12-19): Serbian speech was heard and transcribed but dropped, because Whisper
split its language guess over sr / hr / bs ('sr' 0.41, 'hr' 0.45, 'bs' 0.43 ...), each below the 0.50 limit.

AD1  the probabilities of a family of near-identical languages are added up before the limit is applied
AD2  a Serbian phrase in either alphabet passes the script check
"""
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_v1_2_16 import Seg, load_service_module  # noqa: E402


def probs(**values):
    return [(code, value) for code, value in values.items()]


class MergeLanguageTests(unittest.TestCase):
    def setUp(self):
        self.service = load_service_module()
        self.merge = self.service.merge_language

    def test_the_serbian_log_lines_are_lifted_over_the_limit(self):
        # the shapes of the 1.2.24 log: the top guess alone is 0.33-0.45, the family is most of the mass
        for language, top, rest in (("bs", 0.45, {"sr": 0.30, "hr": 0.15}), ("sr", 0.41, {"hr": 0.30, "bs": 0.17}),
                                    ("hr", 0.33, {"sr": 0.30, "bs": 0.25}), ("bs", 0.43, {"hr": 0.30, "sr": 0.12})):
            all_probs = probs(en=0.02, **{language: top}, **rest)
            lang, value = self.merge(language, top, all_probs)
            self.assertEqual(lang, language)
            self.assertGreater(value, 0.5, (language, value))
            self.assertEqual(self.service.reject_reason("Ovo je test rečenica", lang, value), "")

    def test_the_language_itself_is_counted_once(self):
        _, value = self.merge("hr", 0.45, probs(hr=0.45, sr=0.20, bs=0.05))
        self.assertAlmostEqual(value, 0.70)

    def test_the_total_never_exceeds_one(self):
        _, value = self.merge("sr", 0.6, probs(sr=0.6, hr=0.5, bs=0.5))
        self.assertEqual(value, 1.0)

    def test_a_family_that_is_not_sure_stays_rejected(self):
        _, value = self.merge("hr", 0.30, probs(hr=0.30, sr=0.10, bs=0.05, en=0.4))
        self.assertAlmostEqual(value, 0.45)
        self.assertIn("below 0.50", self.service.reject_reason("Ovo je test", "hr", value))

    def test_other_languages_are_not_lifted_by_a_family(self):
        self.assertEqual(self.merge("en", 0.37, probs(en=0.37, sr=0.3, hr=0.2)), ("en", 0.37))
        self.assertEqual(self.merge("el", 0.5, probs(el=0.5, sr=0.3, hr=0.2)), ("el", 0.5))

    def test_the_other_pairs(self):
        self.assertAlmostEqual(self.merge("nn", 0.3, probs(nn=0.3, no=0.6))[1], 0.9)
        self.assertAlmostEqual(self.merge("ms", 0.3, probs(ms=0.3, id=0.55))[1], 0.85)
        self.assertEqual(self.merge("no", 0.3, probs(no=0.3, sv=0.5))[1], 0.3)         # sv is not in the family

    def test_without_the_table_or_with_a_bad_one_nothing_changes(self):
        for table in (None, [], "oops", [("sr", "x")], [1, 2], 5):
            self.assertEqual(self.merge("sr", 0.41, table), ("sr", 0.41), table)

    def test_a_dict_like_table_with_negative_noise_is_safe(self):
        self.assertAlmostEqual(self.merge("sr", 0.4, probs(sr=0.4, hr=-0.5, bs=0.0))[1], 0.4)


class ScriptTests(unittest.TestCase):
    def setUp(self):
        self.service = load_service_module()

    def test_serbian_in_both_alphabets_and_the_neighbours(self):
        ok = self.service.script_matches
        for lang in ("sr", "hr", "bs"):
            self.assertTrue(ok("Ovo je rečenica sa č, ć, š, ž i đ", lang), lang)
            self.assertTrue(ok("Ово је реченица на српском", lang), lang)
        self.assertTrue(ok("Ова е македонска реченица", "mk"))
        self.assertTrue(ok("Гэта беларуская фраза", "be"))

    def test_the_marked_letters_of_the_latin_alphabet_count(self):
        for lang in ("sr", "hr", "bs"):
            self.assertTrue(self.service.script_matches("\u010d\u0107\u0161\u017e\u0111 \u010d\u0107\u0161\u017e", lang), lang)

    def test_a_wrong_alphabet_is_still_refused(self):
        ok = self.service.script_matches
        self.assertFalse(ok("こんにちは世界", "sr"))
        self.assertFalse(ok("Hello there my friend", "mk"))     # Latin text cannot be Macedonian
        self.assertFalse(ok("Привет как дела", "en"))           # unchanged: Latin languages stay Latin


class TranscribeFamilyTests(unittest.TestCase):
    def setUp(self):
        self.service = load_service_module()
        self.vs = self.service.VoiceService(lambda: {}, lambda *a: None, lambda s: None)

    def run_with(self, segments, language, probability, table):
        model = mock.Mock()
        info = types.SimpleNamespace(language=language, language_probability=probability)
        if table is not ...:
            info.all_language_probs = table
        model.transcribe.return_value = (iter(segments), info)
        self.vs.model = model
        return self.vs._transcribe([0.0] * 16000)

    def test_serbian_that_was_dropped_before_is_kept_now(self):
        heard = self.run_with([Seg("Hajde da idemo na mid.")], "bs", 0.43, probs(bs=0.43, sr=0.30, hr=0.12))
        self.assertEqual((heard.text, heard.reason), ("Hajde da idemo na mid.", ""))
        self.assertEqual(heard.language, "bs")
        self.assertAlmostEqual(heard.probability, 0.85)          # the log and the ignored-callback see the merged value

    def test_serbian_cyrillic_under_sr_is_kept(self):
        heard = self.run_with([Seg("Хајде да идемо на мид.")], "sr", 0.41, probs(sr=0.41, hr=0.3, bs=0.2))
        self.assertEqual((heard.text, heard.reason), ("Хајде да идемо на мид.", ""))

    def test_a_phrase_that_is_still_rejected_reports_the_merged_number(self):
        heard = self.run_with([Seg("Hajde da idemo na mid.")], "hr", 0.30, probs(hr=0.30, sr=0.10, bs=0.05))
        self.assertEqual(heard.reason, "language confidence 0.45 is below 0.50")
        self.assertAlmostEqual(heard.probability, 0.45)

    def test_a_missing_table_behaves_as_before(self):
        heard = self.run_with([Seg("Hajde da idemo na mid.")], "hr", 0.45, ...)
        self.assertEqual(heard.reason, "language confidence 0.45 is below 0.50")

    def test_cyrillic_text_under_a_latin_language_is_still_refused(self):
        heard = self.run_with([Seg("Привет как дела")], "en", 0.9, probs(en=0.9))
        self.assertEqual(heard.reason, "the text is not written in 'en'")

    def test_the_real_faster_whisper_info_has_the_field_we_read(self):
        try:
            import dataclasses
            import faster_whisper.transcribe as transcribe
        except Exception:
            self.skipTest("faster-whisper is not installed here")
        self.assertIn("all_language_probs", [f.name for f in dataclasses.fields(transcribe.TranscriptionInfo)])


class LazyRequestsTests(unittest.TestCase):
    """AD3: ``requests`` is imported when first used (a background thread), not before the window is drawn."""

    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def test_importing_the_network_modules_does_not_import_requests(self):
        import subprocess
        code = ("import sys, app.translator, app.updater, app.ai, app.voice.engine\n"
                "print(sorted(m for m in ('requests', 'urllib3') if m in sys.modules))")
        out = subprocess.run([sys.executable, "-c", code], cwd=self.ROOT, capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "[]", out.stderr[-500:])

    def test_the_stand_in_is_the_real_module_when_used(self):
        import requests
        from app.lazyreq import LazyRequests
        lazy = LazyRequests()
        self.assertIs(lazy.RequestException, requests.RequestException)
        self.assertIs(lazy.Response, requests.Response)
        self.assertIs(lazy.get, requests.get)
        with self.assertRaises(AttributeError):
            lazy.no_such_thing

    def test_patching_the_stand_in_works_like_patching_the_module(self):
        from app.lazyreq import LazyRequests
        lazy = LazyRequests()
        with mock.patch.object(lazy, "get", return_value="fake") as get:
            self.assertEqual(lazy.get("http://x"), "fake")
        get.assert_called_once()
        import requests
        self.assertIs(lazy.get, requests.get)          # restored

    def test_the_session_is_made_once_on_first_use_with_its_headers(self):
        from app.lazyreq import LazySession
        import requests
        made = []
        real = requests.Session

        def counting(*args, **kwargs):
            made.append(1)
            return real(*args, **kwargs)

        with mock.patch.object(requests, "Session", counting):
            session = LazySession({"User-Agent": "Mozilla/5.0"})
            self.assertEqual(made, [])                                # nothing yet
            self.assertEqual(session.headers["User-Agent"], "Mozilla/5.0")
            session.get, session.post, session.headers                # noqa: B018  (more uses)
            self.assertEqual(made, [1])

    def test_the_session_is_made_once_even_when_threads_race(self):
        import threading
        import requests
        from app.lazyreq import LazySession
        made = []
        real = requests.Session

        def slow(*args, **kwargs):
            made.append(1)
            import time
            time.sleep(0.05)
            return real(*args, **kwargs)

        with mock.patch.object(requests, "Session", slow):
            session = LazySession()
            threads = [threading.Thread(target=lambda: session.headers) for _ in range(6)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(made, [1])

    def test_sessions_do_not_share_state(self):
        from app.lazyreq import LazySession
        one, two = LazySession({"X": "1"}), LazySession()
        self.assertEqual(one.headers["X"], "1")
        self.assertNotIn("X", two.headers)

    def test_the_headers_are_copied_not_shared(self):
        from app.lazyreq import LazySession
        given = {"X": "1"}
        session = LazySession(given)
        given["X"] = "changed"
        self.assertEqual(session.headers["X"], "1")

    def test_session_methods_can_be_patched_per_instance(self):
        from app.lazyreq import LazySession
        one, two = LazySession(), LazySession()
        with mock.patch.object(one, "post", return_value="fake"):
            self.assertEqual(one.post("u"), "fake")
            self.assertIsNot(two.post, one.post)

    def test_providers_and_translator_use_the_stand_ins(self):
        from app import translator
        from app.ai import PROVIDERS
        from app.lazyreq import LazySession
        self.assertIsInstance(translator._session, LazySession)
        for name in ("chatgpt", "gemini"):
            self.assertIsInstance(PROVIDERS[name]._session, LazySession, name)

    def test_no_module_imports_requests_at_the_top_and_the_packager_can_still_see_it(self):
        import ast
        import glob
        offenders = []
        for path in glob.glob(os.path.join(self.ROOT, "app", "**", "*.py"), recursive=True):
            tree = ast.parse(open(path, encoding="utf-8-sig").read())
            for node in tree.body:                                   # top level statements only
                if isinstance(node, ast.Import) and any(a.name.split(".")[0] == "requests" for a in node.names):
                    offenders.append(os.path.relpath(path, self.ROOT))
        self.assertEqual(offenders, [])
        source = open(os.path.join(self.ROOT, "app", "lazyreq.py"), encoding="utf-8").read()
        self.assertGreaterEqual(source.count("import requests as real"), 2)   # a plain statement the packager reads


if __name__ == "__main__":
    unittest.main()
