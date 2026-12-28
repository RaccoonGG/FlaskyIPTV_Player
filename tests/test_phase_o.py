"""Phase O (overlay: lines that are not translated) + the compose gate ("Translate & copy" never types into Dota).

O1  the grey placeholder is delayed (fake clock): fast translations never show one
O2  lines whose "translation" is the original are not drawn on the overlay (History / Live chat keep them)
O3  failed translations are drawn with a "(not translated)" tag
O4  Engine -> real Overlay scenarios for the seven cases of docs/SAFETY_AUDIT.md section 6, plus the failure paths
"""
import ast
import os
import queue
import sys
import threading
import time
import types
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_engine_phase_a import bare_engine  # also installs the platform stubs these modules need
from test_phase_c import make_engine, say, wait_for

from app import config as cfgmod  # noqa: E402
from app import core, i18n  # noqa: E402
from app import overlay as overlay_module  # noqa: E402
from app.core import (Engine, TRANSLATION_FAILED_LANG, effective_compose_mode,  # noqa: E402
                      same_after_translation)
from app.gsi import ChatMessage  # noqa: E402
from app.i18n import t  # noqa: E402
from app.langdetect import Decision  # noqa: E402
from app.overlay import (GRAY, Overlay, nearest_pending_delay, pending_delay_seconds,  # noqa: E402
                         row_is_drawn)

ROOT = Path(__file__).resolve().parents[1]
SEGS = [("Blue: ", "#4FC3F7"), ("… privet", GRAY)]
FINAL = [("Blue: ", "#4FC3F7"), ("hola", "#FFFFFF")]


def row_text(row) -> str:
    return "".join(segment[0] for segment in row["segments"])


class OverlayClock:
    """Stands in for the ``time`` module inside app.overlay, so the tests control every instant."""

    def __init__(self):
        self.now = 5000.0

    def time(self):
        return self.now

    def monotonic(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class OverlayHarness:
    """A real Overlay (no Tk window) driven tick by tick with a fake clock; records what each redraw drew."""

    def __init__(self, test, **cfg):
        self.clock = OverlayClock()
        patcher = mock.patch.object(overlay_module, "time", self.clock)
        patcher.start()
        test.addCleanup(patcher.stop)
        ov = object.__new__(Overlay)
        ov.cfg = {"max_lines": 8, "line_seconds": 12, "show_pending": True, "pending_show_delay_ms": 600, **cfg}
        ov.q = queue.Queue()
        ov.lines = []
        ov.enabled = True
        ov.win = types.SimpleNamespace(after=lambda *_args: None)
        ov._photo = lambda _icon: None
        ov._sync_window_state = lambda: None
        ov._redraw = self._record
        self.ov = ov
        self.frames: list[list[tuple]] = []

    def _record(self):
        self.frames.append([(row["id"], row["pending"], row_text(row)) for row in self.ov.drawn_lines()])

    def tick(self, advance: float = 0.0):
        self.clock.advance(advance)
        self.ov._tick()

    def drawn(self):
        return [(row["id"], row["pending"]) for row in self.ov.drawn_lines()]

    def texts(self):
        return [row_text(row) for row in self.ov.drawn_lines()]

    def ever_drew_anything(self) -> bool:
        return any(frame for frame in self.frames)

    def ever_drew_a_placeholder(self) -> bool:
        return any(pending for frame in self.frames for (_id, pending, _text) in frame)


# --------------------------------------------------------------------------- O1
class PendingDelayHelperTests(unittest.TestCase):
    def test_default_and_edge_values(self):
        on = {"show_pending": True}
        self.assertAlmostEqual(pending_delay_seconds(on), 1.0)
        self.assertEqual(pending_delay_seconds({**on, "pending_show_delay_ms": 0}), 0.0)
        self.assertAlmostEqual(pending_delay_seconds({**on, "pending_show_delay_ms": 250}), 0.25)
        self.assertEqual(pending_delay_seconds({**on, "pending_show_delay_ms": -5}), 0.0)
        self.assertEqual(pending_delay_seconds({**on, "pending_show_delay_ms": 10 ** 9}), 10.0)

    def test_garbage_falls_back_to_the_default(self):
        for bad in ("abc", None, float("nan"), [], {}):
            self.assertAlmostEqual(pending_delay_seconds({"show_pending": True, "pending_show_delay_ms": bad}), 1.0,
                                   msg=repr(bad))

    def test_show_pending_off_means_never_draw_a_placeholder(self):
        self.assertIsNone(pending_delay_seconds({"show_pending": False}))
        self.assertIsNone(pending_delay_seconds({"show_pending": False, "pending_show_delay_ms": 0}))

    def test_menu_value_is_the_nearest_entry_and_never_raises(self):
        self.assertEqual(nearest_pending_delay(600), 600)
        self.assertEqual(nearest_pending_delay(700), 600)
        self.assertEqual(nearest_pending_delay(1400), 1000)
        self.assertEqual(nearest_pending_delay(5), 0)
        self.assertEqual(nearest_pending_delay(10 ** 6), 2000)
        for bad in ("x", None, float("nan")):
            self.assertEqual(nearest_pending_delay(bad), 1000)

    def test_row_is_drawn_rules(self):
        self.assertTrue(row_is_drawn({"pending": False}))
        self.assertTrue(row_is_drawn({"pending": False, "revealed": False}))
        self.assertFalse(row_is_drawn({"pending": True}))
        self.assertFalse(row_is_drawn({"pending": True, "revealed": False}))
        self.assertTrue(row_is_drawn({"pending": True, "revealed": True}))

    def test_defaults_in_the_config_and_old_configs_get_them(self):
        defaults = cfgmod.DEFAULTS["overlay"]
        self.assertIs(defaults["show_pending"], False)                 # 1.2.13: no placeholder unless asked for
        self.assertEqual(defaults["pending_show_delay_ms"], 1000)
        self.assertIs(defaults["show_unchanged"], False)
        merged = cfgmod._merge(cfgmod.DEFAULTS, {"overlay": {"max_lines": 5}})["overlay"]
        self.assertEqual((merged["max_lines"], merged["show_pending"], merged["pending_show_delay_ms"],
                          merged["show_unchanged"]), (5, False, 1000, False))


class OverlayPlaceholderDelayTests(unittest.TestCase):
    def test_a_fast_translation_never_draws_a_placeholder(self):
        h = OverlayHarness(self)
        h.ov.push_pending(1, SEGS)
        h.tick()                                    # the tick that picks the line up: still hidden
        self.assertEqual(h.drawn(), [])
        h.tick(0.3)
        h.ov.complete_pending(1, FINAL)
        h.tick()
        self.assertEqual(h.drawn(), [(1, False)])
        self.assertEqual(h.texts(), ["Blue: hola"])
        self.assertFalse(h.ever_drew_a_placeholder())
        self.assertEqual(len(h.ov.lines), 1)        # one row per id, never a duplicate

    def test_a_slow_translation_shows_the_placeholder_only_after_the_delay(self):
        h = OverlayHarness(self)
        h.ov.push_pending(1, SEGS)
        h.tick()
        h.tick(0.59)
        self.assertEqual(h.drawn(), [])
        h.tick(0.02)                                # 0.61 s after the line was accepted
        self.assertEqual(h.drawn(), [(1, True)])
        self.assertIn("… privet", h.texts()[0])
        h.ov.complete_pending(1, FINAL)
        h.tick(0.5)
        self.assertEqual(h.drawn(), [(1, False)])
        self.assertEqual(len(h.ov.lines), 1)        # replaced in place

    def test_the_delay_counts_from_acceptance_not_from_the_tick_that_picked_it_up(self):
        h = OverlayHarness(self)
        h.ov.push_pending(1, SEGS)
        h.clock.advance(0.5)                        # 0.5 s pass before the 100 ms tick runs
        h.tick()
        self.assertEqual(h.drawn(), [])
        h.tick(0.15)                                # 0.65 s after acceptance (would still be hidden if re-stamped)
        self.assertEqual(h.drawn(), [(1, True)])

    def test_removing_before_the_delay_draws_nothing_at_all(self):
        h = OverlayHarness(self)
        h.ov.push_pending(1, SEGS)
        h.tick()
        h.ov.remove_pending(1)
        h.tick(0.2)
        h.tick(2.0)
        self.assertFalse(h.ever_drew_anything())
        self.assertEqual(h.ov.lines, [])

    def test_removing_after_the_reveal_makes_the_placeholder_disappear(self):
        h = OverlayHarness(self)
        h.ov.push_pending(1, SEGS)
        h.tick(0.7)
        self.assertEqual(h.drawn(), [(1, True)])
        h.ov.remove_pending(1)
        h.tick(0.1)
        self.assertEqual(h.drawn(), [])

    def test_delay_zero_is_the_old_immediate_behaviour(self):
        h = OverlayHarness(self, pending_show_delay_ms=0)
        h.ov.push_pending(1, SEGS)
        h.tick()
        self.assertEqual(h.drawn(), [(1, True)])

    def test_show_pending_off_draws_rows_only_when_they_are_finished(self):
        h = OverlayHarness(self, show_pending=False)
        h.ov.push_pending(1, SEGS)
        h.tick()
        h.tick(5.0)
        self.assertEqual(h.drawn(), [])
        self.assertEqual(len(h.ov.lines), 1)        # still tracked, so its translation can complete it
        h.ov.complete_pending(1, FINAL)
        h.tick()
        self.assertEqual(h.drawn(), [(1, False)])
        self.assertFalse(h.ever_drew_a_placeholder())

    def test_a_placeholder_that_never_completes_still_expires(self):
        h = OverlayHarness(self)
        h.ov.push_pending(1, SEGS)
        h.tick()
        h.tick(0.7)
        self.assertEqual(h.drawn(), [(1, True)])
        h.tick(12.0)
        self.assertEqual(h.ov.lines, [])

    def test_finished_rows_expire_line_seconds_after_completion(self):
        h = OverlayHarness(self)
        h.ov.push_pending(1, SEGS)
        h.tick()
        h.tick(5.0)
        h.ov.complete_pending(1, FINAL)
        h.tick()
        h.tick(11.9)
        self.assertEqual(h.drawn(), [(1, False)])
        h.tick(0.2)
        self.assertEqual(h.ov.lines, [])

    def test_a_hidden_placeholder_never_pushes_a_visible_row_out(self):
        h = OverlayHarness(self, max_lines=2)
        h.ov.push([("first", "#fff")])
        h.ov.push([("second", "#fff")])
        h.tick()
        h.ov.push_pending(3, SEGS)
        h.tick()
        self.assertEqual(h.texts(), ["first", "second"])
        h.ov.remove_pending(3)                      # nothing to translate: nothing was evicted for it
        h.tick(0.1)
        self.assertEqual(h.texts(), ["first", "second"])
        h.ov.push_pending(4, SEGS)
        h.tick()
        h.ov.complete_pending(4, [("third", "#fff")])
        h.tick()
        self.assertEqual(h.texts(), ["second", "third"])   # the oldest goes only when a row actually appears

    def test_completing_an_unknown_or_expired_id_is_ignored_not_appended(self):
        h = OverlayHarness(self)
        h.ov.complete_pending(99, FINAL)
        h.tick()
        self.assertEqual(h.ov.lines, [])

    def test_queue_items_without_a_timestamp_still_work(self):
        h = OverlayHarness(self)
        h.ov.q.put(("line", (21, SEGS, None, True)))      # the pre-1.2.10 four-item form
        h.ov.q.put(("line", (None, [("plain", "#fff")], None, False)))
        h.tick()
        self.assertEqual(h.texts(), ["plain"])            # the placeholder waits for its delay
        h.tick(0.7)
        self.assertEqual(sorted(h.drawn(), key=str), sorted([(None, False), (21, True)], key=str))
        self.assertEqual(sorted(h.texts()), sorted(["plain", "Blue: … privet"]))

    def test_the_real_redraw_skips_hidden_placeholders(self):
        # The harness stubs _redraw; run the real one against a mock canvas to see which rows it draws.
        ov = object.__new__(Overlay)
        ov.canvas = mock.MagicMock()
        ov.canvas.bbox.return_value = (0, 0, 100, 20)
        ov.h = 400
        ov.lines = [
            {"id": 1, "segments": [("finished", "#fff")], "photo": None, "pending": False},
            {"id": 2, "segments": [("hidden placeholder", GRAY)], "photo": None, "pending": True, "revealed": False},
            {"id": 3, "segments": [("shown placeholder", GRAY)], "photo": None, "pending": True, "revealed": True},
        ]
        drawn = []
        ov._draw_line = lambda segments, tag, photo=None: drawn.append(segments[0][0])
        ov._redraw()
        self.assertEqual(sorted(drawn), ["finished", "shown placeholder"])

    def test_the_row_cap_is_a_safety_net(self):
        h = OverlayHarness(self, line_seconds=10 ** 6)
        for i in range(overlay_module.MAX_ROWS + 25):
            h.ov.push_pending(i, SEGS)
        h.tick()
        self.assertEqual(len(h.ov.lines), overlay_module.MAX_ROWS)
        self.assertEqual(h.ov.lines[-1]["id"], overlay_module.MAX_ROWS + 24)


# --------------------------------------------------------------------------- O2 helper
class SameAfterTranslationTests(unittest.TestCase):
    def test_case_spacing_and_punctuation_do_not_count(self):
        self.assertTrue(same_after_translation("gg ez", "GG EZ!"))
        self.assertTrue(same_after_translation("hello   world", "Hello world."))
        self.assertTrue(same_after_translation("¿wp?", "wp"))
        self.assertTrue(same_after_translation("ＧＧ", "gg"))                 # full-width letters (NFKC)
        self.assertTrue(same_after_translation("Straße", "STRASSE"))         # casefold, not lower
        self.assertTrue(same_after_translation("noob\ue0b8", "noob"))        # Dota emoticon glyph

    def test_a_real_translation_or_an_empty_one_is_never_the_same(self):
        self.assertFalse(same_after_translation("privet", "hola"))
        self.assertFalse(same_after_translation("ez", ""))
        self.assertFalse(same_after_translation("qué", "que"))               # accents matter
        self.assertFalse(same_after_translation("!!!", "???"))               # nothing left to compare
        self.assertFalse(same_after_translation("gg wp", "gg wp mid"))


# --------------------------------------------------------------------------- O2 / O3 / O4: engine scenarios
class ScenarioBase(unittest.TestCase):
    def build(self, overlay_cfg=None, **engine_kwargs):
        self.engine = engine = make_engine(**engine_kwargs)
        self.h = OverlayHarness(self, **(overlay_cfg or {}))
        engine.cfg["overlay"] = self.h.ov.cfg           # the same dict the overlay reads
        engine.overlay = self.h.ov
        return engine

    def tearDown(self):
        engine = getattr(self, "engine", None)
        for attr in ("_incoming_workers", "_gemini_batch_workers"):
            pool = getattr(engine, attr, None)
            if pool is not None:
                pool.shutdown(wait=False)

    def wait_queue(self, size, timeout=4.0):
        self.assertTrue(wait_for(lambda: self.h.ov.q.qsize() >= size, timeout=timeout),
                        f"overlay queue never reached {size} items (has {self.h.ov.q.qsize()})")

    def assert_tagged(self, row):
        self.assertEqual(row["segments"][-1], (t("overlay_not_translated"), GRAY))


class OverlayScenarioTests(ScenarioBase):
    """The seven cases of docs/SAFETY_AUDIT.md section 6 and what the player sees in each."""

    # case 7 - a normal foreign line
    def test_normal_line_translated_quickly_is_drawn_once_with_no_placeholder_and_no_tag(self):
        engine = self.build()
        with mock.patch.object(core, "translate_chat", return_value=("hola amigo", "ru")):
            say(engine, "privet druzhok")
            self.wait_queue(2)
        self.h.tick(0.1)
        (row,) = self.h.ov.drawn_lines()
        self.assertFalse(row["pending"])
        self.assertIn("hola amigo", row_text(row))
        self.assertIn("ru: privet druzhok", row_text(row))
        self.assertNotIn(t("overlay_not_translated"), row_text(row))
        self.assertFalse(self.h.ever_drew_a_placeholder())

    def test_normal_line_translated_slowly_shows_the_placeholder_after_the_delay_then_the_translation(self):
        engine = self.build()
        release = threading.Event()

        def slow(text, target):
            release.wait(5)
            return "hola amigo", "ru"

        with mock.patch.object(core, "translate_chat", side_effect=slow):
            say(engine, "privet druzhok")
            self.wait_queue(1)
            self.h.tick(0.3)
            self.assertEqual(self.h.drawn(), [])                         # still inside the delay
            self.h.tick(0.4)
            (row,) = self.h.ov.drawn_lines()
            self.assertTrue(row["pending"])
            self.assertIn("privet druzhok", row_text(row))
            release.set()
            self.wait_queue(1)
            self.h.tick(0.1)
        (row,) = self.h.ov.drawn_lines()
        self.assertFalse(row["pending"])
        self.assertIn("hola amigo", row_text(row))
        self.assertEqual(len(self.h.ov.lines), 1)

    # case 1 - already in my language (decided by the provider)
    def test_line_already_in_the_target_language_is_never_drawn(self):
        engine = self.build()
        with mock.patch.object(core, "translate_chat", return_value=("hola", "es")):
            say(engine, "hola")
            self.wait_queue(2)
        self.h.tick(0.1)
        self.h.tick(2.0)
        self.assertFalse(self.h.ever_drew_anything())
        self.assertEqual(engine.delivered, [])

    # case 2 / 3 - the "translation" is the original (slang, names, unknown language)
    def test_unchanged_text_is_hidden_on_the_overlay_but_kept_in_history_and_live(self):
        engine = self.build()
        with mock.patch.object(core, "translate_chat", return_value=("EZ katka!", "en")):
            say(engine, "ez katka")
            self.wait_queue(2)
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 1))
        self.h.tick(0.1)
        self.h.tick(2.0)
        self.assertFalse(self.h.ever_drew_anything())
        self.assertEqual(self.h.ov.lines, [])
        self.assertEqual(engine.delivered[0]["translated"], "EZ katka!")      # History / Live still get it
        self.assertEqual(engine.delivered[0]["original"], "ez katka")

    def test_unchanged_text_is_shown_when_the_switch_is_on(self):
        engine = self.build({"show_unchanged": True})
        with mock.patch.object(core, "translate_chat", return_value=("ez katka", "en")):
            say(engine, "ez katka")
            self.wait_queue(2)
        self.h.tick(0.1)
        (row,) = self.h.ov.drawn_lines()
        self.assertIn("ez katka", row_text(row))
        self.assertNotIn(t("overlay_not_translated"), row_text(row))       # shown, but it is not a failure

    def test_unchanged_text_with_the_hide_same_language_switch_off_is_still_hidden(self):
        engine = self.build()
        engine.cfg["skip_if_source_is_target"] = False
        with mock.patch.object(core, "translate_chat", return_value=("hola", "es")):
            say(engine, "hola")
            self.wait_queue(2)
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 1))
        self.h.tick(0.1)
        self.assertFalse(self.h.ever_drew_anything())
        self.assertEqual(len(engine.delivered), 1)

    # case 4 - provider error / offline
    def test_provider_failure_is_drawn_with_the_original_and_a_not_translated_tag(self):
        engine = self.build()
        with mock.patch.object(core, "translate_chat", side_effect=RuntimeError("no translator available")):
            say(engine, "privet druzhok")
            self.wait_queue(2)
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 1))
        self.h.tick(0.1)
        (row,) = self.h.ov.drawn_lines()
        self.assertFalse(row["pending"])
        self.assertIn("privet druzhok", row_text(row))
        self.assert_tagged(row)
        self.assertEqual(engine.delivered[0]["error"], "translation failed")  # History / Live know it failed

    def test_a_failed_line_is_shown_even_when_unchanged_lines_are_hidden(self):
        engine = self.build()                               # show_unchanged is off by default
        with mock.patch.object(core, "translate_chat", side_effect=RuntimeError("offline")):
            say(engine, "ez katka")
            self.wait_queue(2)
        self.h.tick(0.1)
        (row,) = self.h.ov.drawn_lines()
        self.assert_tagged(row)

    # case 5 - the translation arrives after the maximum wait
    def test_translation_that_arrives_too_late_is_drawn_original_with_the_tag(self):
        engine = self.build(max_wait=1.0)

        def late(text, target):
            time.sleep(1.25)
            return "hola amigo", "ru"

        with mock.patch.object(core, "translate_chat", side_effect=late):
            say(engine, "privet druzhok")
            self.wait_queue(2, timeout=6)
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 1))
        self.h.tick(0.1)
        (row,) = self.h.ov.drawn_lines()
        self.assertIn("privet druzhok", row_text(row))
        self.assertNotIn("hola amigo", row_text(row))
        self.assert_tagged(row)
        self.assertEqual(engine.delivered[0]["error"], "translation response arrived too late")

    def test_message_too_old_to_translate_carries_an_error(self):
        engine = self.build()
        msg = ChatMessage(text="privet", player_id=1, channel="all", match_id="42")
        result, error = engine._process_incoming_entry((msg, time.monotonic() - 100))
        self.assertEqual(error, "message too old to translate")
        self.assertEqual((result[0], result[2]), (TRANSLATION_FAILED_LANG, "privet"))

    # case 6 - the "messages that are not translated" list; and local detection
    def test_ignore_list_lines_never_reach_the_overlay(self):
        engine = self.build()
        engine.cfg["ignore_messages"] = ["gg"]
        with mock.patch.object(core, "translate_chat") as translate:
            say(engine, "GG")
        self.assertEqual(self.h.ov.q.qsize(), 0)
        translate.assert_not_called()
        self.assertEqual(engine.delivered, [])

    def test_lines_skipped_by_local_detection_never_reach_the_overlay(self):
        engine = self.build()
        engine.langdetect = mock.Mock()
        engine.langdetect.decide.return_value = Decision(True, "target language")
        engine.stats = {"in": 0, "out": 0, "voice": 0, "skipped_local": 0}
        with mock.patch.object(core, "translate_chat") as translate:
            say(engine, "hola a todos, buena partida")
        self.assertEqual(self.h.ov.q.qsize(), 0)
        translate.assert_not_called()
        self.assertEqual(engine.stats["skipped_local"], 1)

    # the other failure paths of _complete_incoming
    def test_translation_queue_full_is_tagged(self):
        engine = self.build()
        engine._incoming_batcher = mock.Mock()
        engine._incoming_batcher.push.return_value = False
        say(engine, "privet druzhok")
        self.wait_queue(2)
        self.h.tick(0.1)
        (row,) = self.h.ov.drawn_lines()
        self.assertIn("privet druzhok", row_text(row))
        self.assert_tagged(row)

    def test_translation_worker_queue_full_is_tagged(self):
        engine = self.build()
        engine._incoming_workers = mock.Mock()
        engine._incoming_workers.submit.return_value = None
        say(engine, "privet druzhok")
        self.wait_queue(2)
        self.h.tick(0.1)
        (row,) = self.h.ov.drawn_lines()
        self.assert_tagged(row)

    def test_dispatch_failure_is_tagged(self):
        engine = self.build()
        with mock.patch.object(Engine, "_route_incoming_batch", side_effect=KeyError("incoming_target_lang")):
            say(engine, "privet druzhok")
            self.wait_queue(2)
        self.h.tick(0.1)
        (row,) = self.h.ov.drawn_lines()
        self.assert_tagged(row)

    def test_successful_rows_never_carry_the_tag(self):
        engine = self.build()
        with mock.patch.object(core, "translate_chat", side_effect=lambda text, target: (f"T:{text}", "ru")):
            for word in ("uno", "dos", "tres"):
                say(engine, word)
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 3))
            self.wait_queue(6)
        self.h.tick(0.1)
        rows = self.h.ov.drawn_lines()
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertNotIn(t("overlay_not_translated"), row_text(row))


class CompleteIncomingDecisionTests(unittest.TestCase):
    """_complete_incoming decides per result what the overlay receives (no threads, mock overlay)."""

    def run_case(self, result, error, text="privet druzhok", overlay_cfg=None):
        engine = bare_engine({"translator_engine": "google", "incoming_target_lang": "es-ES",
                              "overlay": overlay_cfg or {}})
        engine._incoming_order = mock.Mock()
        msg = ChatMessage(text=text, player_id=1, channel="all", match_id="42")
        engine._complete_incoming(7, msg, result, error)
        engine._incoming_order.complete.assert_called_once_with(7, (msg, result, error))   # history always gets it
        return engine.overlay

    def test_result_none_removes_the_pending_row(self):
        overlay = self.run_case(None, None)
        overlay.remove_pending.assert_called_once_with(7)
        overlay.complete_pending.assert_not_called()

    def test_real_translation_is_completed_without_a_tag(self):
        overlay = self.run_case(("ru", "es-ES", "hola amigo", None), None)
        overlay.remove_pending.assert_not_called()
        segments = overlay.complete_pending.call_args.args[1]
        self.assertNotIn((t("overlay_not_translated"), GRAY), segments)

    def test_unchanged_is_removed_unless_the_switch_is_on(self):
        overlay = self.run_case(("en", "es-ES", "Privet Druzhok.", None), None)
        overlay.remove_pending.assert_called_once_with(7)
        overlay.complete_pending.assert_not_called()
        overlay = self.run_case(("en", "es-ES", "Privet Druzhok.", None), None, overlay_cfg={"show_unchanged": True})
        overlay.remove_pending.assert_not_called()
        overlay.complete_pending.assert_called_once()

    def test_an_error_is_tagged_and_never_hidden_even_when_the_text_is_unchanged(self):
        overlay = self.run_case(("?", "es-ES", "privet druzhok", None), "message too old to translate")
        overlay.remove_pending.assert_not_called()
        segments = overlay.complete_pending.call_args.args[1]
        self.assertEqual(segments[-1], (t("overlay_not_translated"), GRAY))
        self.assertIn("privet druzhok", "".join(s[0] for s in segments))

    def test_the_failed_language_sentinel_alone_is_enough_to_tag(self):
        overlay = self.run_case((TRANSLATION_FAILED_LANG, "es-ES", "privet druzhok", None), None)
        segments = overlay.complete_pending.call_args.args[1]
        self.assertEqual(segments[-1], (t("overlay_not_translated"), GRAY))

    def test_the_tag_exists_in_both_languages(self):
        self.assertEqual(i18n.STRINGS["en"]["overlay_not_translated"], "(not translated)")
        self.assertEqual(i18n.STRINGS["es"]["overlay_not_translated"], "(sin traducir)")


class FailureSignallingTests(unittest.TestCase):
    """The producers must say so when no translation was obtained (the overlay tag depends on it)."""

    def setUp(self):
        self.engine = bare_engine({"translator_engine": "google", "incoming_target_lang": "es-ES",
                                   "incoming_max_wait_seconds": 10.0, "show_hero_icons": False,
                                   "skip_if_source_is_target": True})
        self.engine.lang_votes = Counter()
        self.engine.portraits = mock.Mock()
        self.msg = ChatMessage(text="privet", player_id=1, channel="all", match_id="42")

    def test_single_line_success_has_no_error(self):
        with mock.patch.object(core, "translate_chat", return_value=("hola", "ru")):
            result, error = self.engine._process_incoming(self.msg)
        self.assertEqual((result, error), (("ru", "es-ES", "hola", None), None))

    def test_single_line_already_in_the_target_language_is_none_without_error(self):
        with mock.patch.object(core, "translate_chat", return_value=("hola", "es")):
            self.assertEqual(self.engine._process_incoming(self.msg), (None, None))

    def test_single_line_exception_is_an_error_with_the_original_text(self):
        with mock.patch.object(core, "translate_chat", side_effect=RuntimeError("offline")):
            result, error = self.engine._process_incoming(self.msg)
        self.assertEqual(error, "translation failed")
        self.assertEqual(result, (TRANSLATION_FAILED_LANG, "es-ES", "privet", None))

    def test_batch_row_that_every_provider_failed_is_an_error_but_its_neighbours_are_not(self):
        good = ChatMessage(text="uno", player_id=1, channel="all", match_id="42")
        entries = [(0, good, time.monotonic()), (1, self.msg, time.monotonic())]
        rows = [("T:uno", "ru"), ("privet", "?")]
        with mock.patch.object(core, "translate_chat_batch", return_value=rows):
            results = self.engine._process_incoming_batch(entries)
        self.assertEqual(results[0], (("ru", "es-ES", "T:uno", None), None))
        self.assertEqual(results[1], ((TRANSLATION_FAILED_LANG, "es-ES", "privet", None), "translation failed"))


# --------------------------------------------------------------------------- task 4 (Quit button) wiring
class QuitButtonWiringTests(unittest.TestCase):
    def test_strings_exist_in_both_languages(self):
        for key in ("btn_quit", "ov_show_pending", "ov_pending_delay", "ov_delay_now", "ov_show_unchanged",
                    "ov_unchanged_note", "overlay_not_translated"):
            self.assertTrue(i18n.STRINGS["en"][key], key)
            self.assertTrue(i18n.STRINGS["es"][key], key)
        self.assertEqual(i18n.STRINGS["en"]["btn_quit"], "Quit")


# --------------------------------------------------------------------------- task 5: Translate & copy never types
class ComposeGateTests(unittest.TestCase):
    def test_only_the_in_game_box_with_the_option_on_may_send(self):
        table = [("copy", True, "copy"), ("copy", False, "copy"),
                 ("team", True, "team"), ("all", True, "all"),
                 ("team", False, "copy"), ("all", False, "copy"),
                 ("bogus", True, "copy"), ("", True, "copy"), (None, True, "copy"), ("TEAM", True, "copy")]
        for mode, enabled, expected in table:
            self.assertEqual(effective_compose_mode(mode, enabled), expected, (mode, enabled))

    def run_compose(self, cfg, *args):
        engine = bare_engine(cfg)
        record = {"direction": "out", "translated": "hallo"}
        with mock.patch.object(core, "translate_chat", return_value=("hallo", "de")), \
                mock.patch.object(Engine, "_record", return_value=record) as make_record, \
                mock.patch.object(Engine, "_show"):
            engine.compose("hola", *args)
            kind, (draft, mode) = engine.events.get(timeout=3)
        self.assertEqual(kind, "composed")
        make_record.assert_not_called()                  # nothing is in History before it is really sent
        return mode, draft["channel"]

    def test_live_chat_translate_and_copy_is_copy_only_whatever_the_settings(self):
        for enabled in (True, False):
            mode, channel = self.run_compose({"compose_enabled": enabled, "incoming_target_lang": "es-ES"})
            self.assertEqual((mode, channel), ("copy", ""))

    def test_in_game_box_keeps_its_mode_while_write_from_the_game_is_on(self):
        cfg = {"compose_enabled": True, "incoming_target_lang": "es-ES"}
        self.assertEqual(self.run_compose(cfg, "de", "team"), ("team", "team"))
        self.assertEqual(self.run_compose(cfg, "de", "all"), ("all", "all"))
        self.assertEqual(self.run_compose({"incoming_target_lang": "es-ES"}, "de", "team"), ("team", "team"))  # default on

    def test_in_game_box_degrades_to_copy_when_write_from_the_game_is_off(self):
        cfg = {"compose_enabled": False, "incoming_target_lang": "es-ES"}
        self.assertEqual(self.run_compose(cfg, "de", "team"), ("copy", ""))
        self.assertEqual(self.run_compose(cfg, "de", "all"), ("copy", ""))

    def test_the_translation_is_still_echo_guarded_when_degraded(self):
        engine = bare_engine({"compose_enabled": False, "incoming_target_lang": "es-ES"})
        with mock.patch.object(core, "translate_chat", return_value=("hallo", "de")), \
                mock.patch.object(Engine, "_record", return_value={"direction": "out", "translated": "hallo"}), \
                mock.patch.object(Engine, "_show"):
            engine.compose("hola", "de", "team")
            engine.events.get(timeout=3)
        self.assertEqual(engine.stats["out"], 0)         # not sent yet
        self.assertIn("hallo", engine.sent)


class TypingIntoDotaIsPinnedTests(unittest.TestCase):
    """Typing into Dota exists in exactly one place and sits behind the copy-only gate (reviewed list)."""

    @staticmethod
    def calls(name_suffix, only=None):
        found = []
        for path in sorted((ROOT / "app").rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            parents = {}
            for node in ast.walk(tree):
                for child in ast.iter_child_nodes(node):
                    parents[child] = node
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and ast.unparse(node.func).endswith(name_suffix):
                    chain, cur = [], node
                    while cur in parents:
                        cur = parents[cur]
                        if isinstance(cur, ast.FunctionDef):
                            chain.append(cur.name)
                    found.append((path.relative_to(ROOT).as_posix(), tuple(chain), node.lineno))
        return found


    @staticmethod
    def method(name, path="app/program.py"):
        tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
        return next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)

    def test_send_to_dota_chat_is_called_only_from_the_compose_result_handler(self):
        sites = self.calls("send_to_dota_chat")
        self.assertEqual(len(sites), 1, sites)
        path, chain, _line = sites[0]
        self.assertEqual(path, "app/program.py")
        self.assertIn("_composed", chain)
        self.assertEqual([(p, c[-1]) for p, c, _l in self.calls("_composed")], [("app/program.py", "_handle")])

    def test_the_copy_branch_returns_before_anything_can_be_sent(self):
        handler = self.method("_composed")
        gate = next(n for n in ast.walk(handler) if isinstance(n, ast.Call)
                    and ast.unparse(n.func) == "effective_compose_mode")
        copy_branch = next(n for n in handler.body if isinstance(n, ast.If)
                           and ast.unparse(n.test) == "mode == 'copy'")
        send = next(n for n in ast.walk(handler) if isinstance(n, ast.Call)
                    and ast.unparse(n.func).endswith("send_to_dota_chat"))
        self.assertTrue(any(isinstance(n, ast.Return) for n in copy_branch.body))
        self.assertLess(gate.lineno, copy_branch.lineno)
        self.assertLess(copy_branch.lineno, send.lineno)

    def test_the_gate_reads_the_write_from_the_game_option_at_send_time(self):
        self.assertIn("'compose_enabled'", ast.unparse(self.method("_composed")))
        openers = [n for n in ast.walk(ast.parse((ROOT / "app" / "program.py").read_text(encoding="utf-8")))
                   if isinstance(n, ast.FunctionDef) and "compose_open" in ast.unparse(n)
                   and "is_dota_foreground" in ast.unparse(n)]
        self.assertTrue(openers)
        for opener in openers:
            self.assertIn("'compose_enabled'", ast.unparse(opener), opener.name)

    def test_simulated_keys_are_sent_only_from_winkeys(self):
        for suffix in ("keybd_event", ".tap"):
            for path, _chain, line in self.calls(suffix):
                self.assertEqual(path, "app/winkeys.py", f"{path}:{line} sends keys")


if __name__ == "__main__":
    unittest.main()
