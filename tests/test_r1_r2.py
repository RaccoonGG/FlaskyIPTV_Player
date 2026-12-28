"""v1.2.12: TASKS R1/R2 - lines that need no translation (``judo``, ``kka``, ``hh``, ``gj kka``) on the overlay.

Found by reading and reproducing: a provider that translated but could not name the source language answered
``"?"`` (or ``"unknown"``...), the engine read ``"?"`` as its own "translation failed" marker and drew the unchanged
line with the "(not translated)" tag, whatever "Show lines that need no translation" said. Provider language codes are
now normalised at the provider boundary and again in the engine. The other way such a line reaches the overlay - the
grey placeholder of a slow line that is taken back when the result arrives - is by design (it needs the switch "Show
the original text while translating"); it is now written to app.log so a flash can be told from a finished row.
"""
import os
import random
import string
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_phase_c import say  # also installs the platform stubs these modules need
from test_phase_o import ScenarioBase, row_text

from app import core, translator  # noqa: E402
from app.ai.prompt import parse_batch_reply, parse_reply  # noqa: E402
from app.gsi import ChatMessage  # noqa: E402
from app.i18n import t  # noqa: E402
from app.langcodes import UNKNOWN_LANGUAGE, normalize_source_language  # noqa: E402

LINES = ("judo", "kka", "hh", "gj kka")          # the lines of the report (Live chat showed them untranslated)
# what a provider may answer for such a line: (translation text as a function of the original, language code)
SHAPES = {
    "same text, 'und'": (lambda s: s, "und"),
    "same text, 'auto'": (lambda s: s, "auto"),
    "same text, '?'": (lambda s: s, "?"),
    "same text, 'unknown'": (lambda s: s, "unknown"),
    "same text, 'xx'": (lambda s: s, "xx"),
    "same text, empty code": (lambda s: s, ""),
    "same text, a wrong language (tr)": (lambda s: s, "tr"),
    "case and full stop changed, 'id'": (lambda s: s.capitalize() + ".", "id"),
    "case changed, '?'": (lambda s: s.upper(), "?"),
}


class NormalizeSourceLanguageTests(unittest.TestCase):
    def test_codes_that_mean_not_known_become_und(self):
        for raw in ("?", "??", "???", " ? ", "unknown", " Unknown ", "UNK", "none", "null", "n/a", "xx", "XX", "zxx",
                    "mul", "mis", "undefined", "Undetermined", "not detected", "und", "UND", ""):
            with self.subTest(raw=raw):
                self.assertEqual(normalize_source_language(raw), UNKNOWN_LANGUAGE)

    def test_real_codes_are_kept_and_lower_cased(self):
        for raw, expected in [("ru", "ru"), ("EN", "en"), (" es-419 ", "es-419"), ("zh-CN", "zh-cn"), ("auto", "auto"),
                              ("pt-BR", "pt-br")]:
            with self.subTest(raw=raw):
                self.assertEqual(normalize_source_language(raw), expected)

    def test_missing_values_use_the_default_for_the_caller(self):
        for raw in (None, 5, 1.5, [], {}, b"ru", "", "   "):
            with self.subTest(raw=raw):
                self.assertEqual(normalize_source_language(raw), UNKNOWN_LANGUAGE)
                self.assertEqual(normalize_source_language(raw, empty="auto"), "auto")

    def test_the_failure_marker_can_never_come_out(self):
        rng = random.Random(1212)
        alphabet = string.printable + "?¿？ñрж中"
        for _ in range(3000):
            raw = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 6)))
            self.assertNotEqual(normalize_source_language(raw), core.TRANSLATION_FAILED_LANG, repr(raw))
            self.assertNotEqual(normalize_source_language(raw, empty="auto"), core.TRANSLATION_FAILED_LANG, repr(raw))


class ProviderBoundaryTests(unittest.TestCase):
    def test_single_ai_reply(self):
        self.assertEqual(parse_reply('{"source_language": "?", "translation": "judo"}'), ("judo", "und"))
        self.assertEqual(parse_reply('{"source_language": "Unknown", "translation": "kka"}'), ("kka", "und"))
        self.assertEqual(parse_reply('{"source_language": "RU", "translation": "gg"}'), ("gg", "ru"))
        self.assertEqual(parse_reply('{"translation": "hh"}'), ("hh", "auto"))                 # unchanged behaviour
        self.assertEqual(parse_reply('{"source_language": "", "translation": "hh"}'), ("hh", "auto"))
        self.assertEqual(parse_reply("just text"), ("just text", "auto"))

    def test_batch_ai_reply(self):
        raw = ('{"translations": [{"i": 0, "source_language": "?", "translation": "judo"},'
               ' {"i": 1, "source_language": "unknown", "translation": "kka"},'
               ' {"i": 2, "source_language": "ru", "translation": "hh"},'
               ' {"i": 3, "translation": "gj kka"}, {"i": 4, "source_language": "", "translation": "x"},'
               ' {"i": 5, "source_language": 7, "translation": "y"}]}')
        self.assertEqual(parse_batch_reply(raw), {0: ("judo", "und"), 1: ("kka", "und"), 2: ("hh", "ru"),
                                                  3: ("gj kka", "auto"), 4: ("x", "auto"), 5: ("y", "auto")})

    def test_free_providers_cannot_hand_the_failure_marker_to_the_engine(self):
        for answered, expected in [("?", "und"), ("", "auto"), ("ru", "ru"), ("xx", "und")]:
            with self.subTest(answered=answered):
                text = f"unique line for {answered!r} {time.time()}"
                with mock.patch.object(translator, "PROVIDERS", [("fake", lambda *_a: (text, answered))]), \
                        mock.patch.object(translator, "_cooldown", {}):
                    self.assertEqual(translator.translate(text, "en"), (text, expected))


class BatchContractTests(ScenarioBase):
    """In the batch path "?" still means "every provider failed" - the providers can no longer produce it."""

    def entries(self, engine, text):
        return [(engine._incoming_order.issue(), ChatMessage(text=text, player_id=1, channel="all", match_id="42"),
                 time.monotonic())]

    def test_an_unknown_language_row_is_a_translation_not_a_failure(self):
        engine = self.build()
        with mock.patch.object(core, "translate_chat_batch", return_value=[("judo", "und")]):
            ((result, error),) = engine._process_incoming_batch(self.entries(engine, "judo"))
        self.assertIsNone(error)
        self.assertEqual(result[:3], ("und", engine.cfg["incoming_target_lang"], "judo"))

    def test_the_translators_failure_marker_is_still_a_failure(self):
        engine = self.build()
        with mock.patch.object(core, "translate_chat_batch", return_value=[("judo", core.TRANSLATION_FAILED_LANG)]):
            ((result, error),) = engine._process_incoming_batch(self.entries(engine, "judo"))
        self.assertEqual(error, "translation failed")
        self.assertEqual(result[0], core.TRANSLATION_FAILED_LANG)


class UnchangedLinesStayOffTheOverlayTests(ScenarioBase):
    """TASKS R1: with "Show lines that need no translation" off, none of these ever reaches the overlay."""

    def run_line(self, text, answer, overlay_cfg=None):
        engine = self.build(overlay_cfg)
        with mock.patch.object(core, "translate_chat", return_value=answer):
            say(engine, text)
            self.wait_queue(2)
        self.h.tick(0.1)
        self.h.tick(2.0)
        return engine

    def test_every_answer_shape_for_every_line_of_the_report(self):
        for text in LINES:
            for name, (make, code) in SHAPES.items():
                with self.subTest(line=text, answer=name):
                    self.tearDown()
                    self.run_line(text, (make(text), code))
                    self.assertFalse(self.h.ever_drew_anything(), self.h.frames)
                    self.assertEqual(len(self.engine.delivered), 1)          # History and Live chat keep the row
                    self.assertEqual(self.engine.delivered[0]["original"], text)

    def test_the_same_language_answer_is_dropped_everywhere_as_before(self):
        engine = self.build()
        engine.cfg["skip_if_source_is_target"] = True                           # "Hide messages already in my language"
        target = engine.cfg["incoming_target_lang"]
        with mock.patch.object(core, "translate_chat", return_value=("judo", target)):
            say(engine, "judo")
            self.wait_queue(2)
        self.h.tick(0.1)
        self.h.tick(2.0)
        self.assertFalse(self.h.ever_drew_anything())
        self.assertEqual(engine.delivered, [])                                  # not in Live chat / History either

    def test_with_the_switch_on_they_are_drawn_without_the_failure_tag(self):
        for name, (make, code) in SHAPES.items():
            with self.subTest(answer=name):
                self.tearDown()
                self.run_line("judo", (make("judo"), code), overlay_cfg={"show_unchanged": True})
                (row,) = self.h.ov.drawn_lines()
                self.assertNotIn(t("overlay_not_translated"), row_text(row))
                self.assertFalse(row["pending"])

    def test_a_real_failure_is_still_drawn_with_the_tag(self):
        engine = self.build()
        with mock.patch.object(core, "translate_chat", side_effect=RuntimeError("offline")):
            say(engine, "judo")
            self.wait_queue(2)
        self.h.tick(0.1)
        (row,) = self.h.ov.drawn_lines()
        self.assert_tagged(row)

    def test_a_real_translation_is_still_drawn(self):
        self.run_line("gege rebyata", ("gg guys", "ru"))
        (row,) = self.h.ov.drawn_lines()
        self.assertIn("gg guys", row_text(row))
        self.assertNotIn(t("overlay_not_translated"), row_text(row))


class DecisionTraceTests(ScenarioBase):
    """Reason only - the chat text never goes into app.log."""

    def test_each_outcome_names_its_reason_and_not_the_text(self):
        cases = [("judo", ("judo", "?"), "overlay=removed reason=unchanged detected=und"),
                 ("gege rebyata", ("gg guys", "ru"), "overlay=drawn reason=translated detected=ru"),
                 ("kka", ("kka", "en"), "overlay=removed reason=already-in-target-language")]
        for text, answer, expected in cases:
            with self.subTest(text=text):
                self.tearDown()
                engine = self.build()
                engine.cfg["skip_if_source_is_target"] = True
                if answer[1] == "en":
                    answer = (answer[0], engine.cfg["incoming_target_lang"])
                with self.assertLogs("app.core", level="INFO") as captured, \
                        mock.patch.object(core, "translate_chat", return_value=answer):
                    say(engine, text)
                    self.wait_queue(2)
                joined = "\n".join(captured.output)
                self.assertIn(expected, joined)
                self.assertIn(f"chars={len(text)}", joined)
                for secret in (text, answer[0]):
                    self.assertNotIn(secret, joined)

    def test_a_failure_logs_why(self):
        engine = self.build()
        with self.assertLogs("app.core", level="INFO") as captured, \
                mock.patch.object(core, "translate_chat", side_effect=RuntimeError("offline")):
            say(engine, "judo")
            self.wait_queue(2)
        self.assertTrue(any("overlay=drawn reason=failed (translation failed)" in line for line in captured.output),
                        captured.output)


class PlaceholderFlashLogTests(ScenarioBase):
    """The by-design flash (slow line, "Show the original text while translating" on) leaves a trace in app.log."""

    def slow_unchanged_line(self, overlay_cfg=None):
        engine = self.build(overlay_cfg)
        release = threading.Event()

        def slow(text, target):
            release.wait(5)
            return text, "und"

        with mock.patch.object(core, "translate_chat", side_effect=slow):
            say(engine, "kka")
            self.wait_queue(1)
            self.h.tick(0.7)                                   # past the 0.6 s delay: the grey placeholder is drawn
            release.set()
            self.wait_queue(1)

    def test_a_placeholder_that_was_drawn_and_taken_back_is_logged(self):
        with self.assertLogs("app.overlay", level="INFO") as captured:
            self.slow_unchanged_line()
            self.assertTrue(self.h.ever_drew_a_placeholder() or self.h.drawn() != [])
            self.h.tick(0.1)
        self.assertFalse(self.h.ov.drawn_lines())                # gone again
        joined = "\n".join(captured.output)
        self.assertIn("placeholder was drawn", joined)
        self.assertNotIn("kka", joined)

    def test_a_placeholder_that_was_never_drawn_logs_nothing(self):
        engine = self.build()
        with mock.patch.object(core, "translate_chat", return_value=("kka", "und")), \
                self.assertNoLogs("app.overlay", level="INFO"):
            say(engine, "kka")
            self.wait_queue(2)
            self.h.tick(0.1)
        self.assertFalse(self.h.ever_drew_anything())

    def test_with_the_placeholder_switch_off_nothing_is_ever_drawn_even_when_slow(self):
        self.slow_unchanged_line({"show_pending": False})
        self.h.tick(0.1)
        self.h.tick(3.0)
        self.assertFalse(self.h.ever_drew_anything())


class WiringTests(unittest.TestCase):
    def test_the_engine_normalises_before_it_decides(self):
        import ast
        from pathlib import Path
        source = (Path(__file__).resolve().parents[1] / "app" / "core.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        func = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_process_incoming")
        body = ast.unparse(func)
        self.assertIn("detected = normalize_source_language(detected)", body)
        self.assertLess(body.index("normalize_source_language"), body.index("same = detected"))


if __name__ == "__main__":
    unittest.main()
