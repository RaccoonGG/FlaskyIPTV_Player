"""v1.2.13: the grey "original text while translating" placeholder is off by default, its delay is 1 s.

A row is drawn only when its translation has arrived, so a line that turns out to need none is never drawn at all.
The option stays in Settings -> Overlay. The configuration is saved whole, so an install that still holds the old
defaults (on, 600 ms) is moved once; a value the user changed is kept.
"""
import copy
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_phase_c import say  # also installs the platform stubs these modules need
from test_phase_o import ScenarioBase, row_text

from app import config as cfgmod  # noqa: E402
from app import core  # noqa: E402
from app.i18n import t  # noqa: E402
from app.overlay import (PENDING_DELAY_CHOICES_MS, PENDING_DELAY_MS_DEFAULT, nearest_pending_delay,  # noqa: E402
                         pending_delay_seconds)

ROOT = Path(__file__).resolve().parents[1]
OLD = {"show_pending": True, "pending_show_delay_ms": 600}      # the 1.2.10 - 1.2.12 defaults


class DefaultsTests(unittest.TestCase):
    def test_new_defaults(self):
        overlay = cfgmod.DEFAULTS["overlay"]
        self.assertIs(overlay["show_pending"], False)
        self.assertEqual(overlay["pending_show_delay_ms"], 1000)
        self.assertEqual(PENDING_DELAY_MS_DEFAULT, 1000)
        self.assertIs(cfgmod.DEFAULTS["overlay_pending_defaults_migrated"], False)

    def test_without_any_setting_no_placeholder_is_ever_drawn(self):
        self.assertIsNone(pending_delay_seconds({}))
        self.assertIsNone(pending_delay_seconds({"pending_show_delay_ms": 0}))
        self.assertIsNone(pending_delay_seconds(cfgmod.DEFAULTS["overlay"]))

    def test_the_option_is_still_there_and_one_second_is_its_default_delay(self):
        self.assertEqual(pending_delay_seconds({"show_pending": True}), 1.0)
        self.assertIn(1000, PENDING_DELAY_CHOICES_MS)
        self.assertEqual(nearest_pending_delay(None), 1000)
        self.assertEqual(nearest_pending_delay(1000), 1000)


class PageDefaultsTests(unittest.TestCase):
    def test_the_settings_page_follows_the_same_defaults(self):
        from test_v1_2_27 import make_api
        engine, backend, _api = make_api()
        engine.cfg = cfgmod._merge(cfgmod.DEFAULTS, {})    # what load() hands the window on a new install
        shown = backend.settings()
        self.assertIs(shown["show_pending"], False)
        self.assertEqual(shown["pending_delay_ms"], PENDING_DELAY_MS_DEFAULT)


class MigrationTests(unittest.TestCase):
    def test_untouched_old_defaults_move_to_the_new_ones_once(self):
        saved = {"overlay": {**OLD, "max_lines": 5}}
        self.assertTrue(cfgmod.migrate_pending_defaults(saved))
        self.assertEqual((saved["overlay"]["show_pending"], saved["overlay"]["pending_show_delay_ms"]), (False, 1000))
        self.assertEqual(saved["overlay"]["max_lines"], 5)
        self.assertIs(saved["overlay_pending_defaults_migrated"], True)

    def test_a_second_run_never_overrides_a_choice_made_afterwards(self):
        saved = {"overlay": dict(OLD), "overlay_pending_defaults_migrated": True}   # the user switched it back on
        self.assertFalse(cfgmod.migrate_pending_defaults(saved))
        self.assertEqual(saved["overlay"], OLD)

    def test_a_value_the_user_changed_is_kept(self):
        for overlay in ({"show_pending": True, "pending_show_delay_ms": 300},
                        {"show_pending": True, "pending_show_delay_ms": 2000},
                        {"show_pending": True, "pending_show_delay_ms": 0},
                        {"show_pending": False, "pending_show_delay_ms": 600},
                        {"show_pending": False, "pending_show_delay_ms": 1000},
                        {"show_pending": True},                      # not something 1.2.10-1.2.12 wrote
                        {"pending_show_delay_ms": 600},
                        {"show_pending": 1, "pending_show_delay_ms": 600},
                        {"show_pending": "true", "pending_show_delay_ms": 600},
                        {"show_pending": True, "pending_show_delay_ms": True},
                        {"show_pending": True, "pending_show_delay_ms": "600"}):
            with self.subTest(overlay=overlay):
                saved = {"overlay": copy.deepcopy(overlay)}
                self.assertFalse(cfgmod.migrate_pending_defaults(saved))
                self.assertEqual(saved["overlay"], overlay)
                self.assertIs(saved["overlay_pending_defaults_migrated"], True)

    def test_a_hand_edited_float_of_the_old_default_counts_as_the_old_default(self):
        saved = {"overlay": {"show_pending": True, "pending_show_delay_ms": 600.0}}
        self.assertTrue(cfgmod.migrate_pending_defaults(saved))

    def test_garbage_never_raises(self):
        for saved in ({}, {"overlay": None}, {"overlay": []}, {"overlay": "x"}, {"overlay": 5}, {"overlay": {}},
                      {"overlay_pending_defaults_migrated": None}):
            with self.subTest(saved=saved):
                self.assertFalse(cfgmod.migrate_pending_defaults(copy.deepcopy(saved)))


class LoadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        patches = [mock.patch.object(cfgmod, "APP_DIR", self.dir),
                   mock.patch.object(cfgmod, "CONFIG_PATH", self.dir / "config.json")]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, data):
        (self.dir / "config.json").write_text(json.dumps(data), encoding="utf-8")

    def test_a_1_2_12_install_with_the_old_defaults_gets_the_new_ones_and_keeps_everything_else(self):
        self.write({"overlay": {**OLD, "max_lines": 5, "font_size": 15, "show_unchanged": True},
                    "incoming_target_lang": "de"})
        cfg = cfgmod.load()
        self.assertEqual((cfg["overlay"]["show_pending"], cfg["overlay"]["pending_show_delay_ms"]), (False, 1000))
        self.assertEqual((cfg["overlay"]["max_lines"], cfg["overlay"]["font_size"], cfg["overlay"]["show_unchanged"]),
                         (5, 15, True))
        self.assertEqual(cfg["incoming_target_lang"], "de")
        self.assertIs(cfg["overlay_pending_defaults_migrated"], True)

    def test_switching_it_on_again_survives_the_next_start(self):
        self.write({"overlay": dict(OLD)})
        cfg = cfgmod.load()
        cfg["overlay"].update(OLD)                       # the user turns the placeholder back on at 0.6 s
        cfgmod.save(cfg)
        again = cfgmod.load()
        self.assertEqual((again["overlay"]["show_pending"], again["overlay"]["pending_show_delay_ms"]), (True, 600))

    def test_a_tweaked_install_is_left_alone(self):
        self.write({"overlay": {"show_pending": True, "pending_show_delay_ms": 2000}})
        cfg = cfgmod.load()
        self.assertEqual((cfg["overlay"]["show_pending"], cfg["overlay"]["pending_show_delay_ms"]), (True, 2000))

    def test_a_fresh_install_and_an_old_config_without_the_keys_get_the_new_defaults(self):
        cfg = cfgmod.load()                               # no config.json yet
        self.assertEqual((cfg["overlay"]["show_pending"], cfg["overlay"]["pending_show_delay_ms"]), (False, 1000))
        self.write({"overlay": {"max_lines": 6}})         # written before the keys existed
        cfg = cfgmod.load()
        self.assertEqual((cfg["overlay"]["show_pending"], cfg["overlay"]["pending_show_delay_ms"]), (False, 1000))
        self.assertEqual(cfg["overlay"]["max_lines"], 6)

    def test_a_broken_config_file_still_loads(self):
        (self.dir / "config.json").write_text("{not json", encoding="utf-8")
        cfg = cfgmod.load()
        self.assertIs(cfg["overlay"]["show_pending"], False)


class DefaultBehaviourOnTheOverlayTests(ScenarioBase):
    """The real Overlay logic with the shipped defaults and a fake clock."""

    DEFAULT_OVERLAY = {k: v for k, v in cfgmod.DEFAULTS["overlay"].items()}

    def slow_line(self, text, answer, overlay_cfg=None):
        engine = self.build(self.DEFAULT_OVERLAY if overlay_cfg is None else overlay_cfg)
        release = threading.Event()

        def slow(_text, _target):
            release.wait(5)
            return answer

        patcher = mock.patch.object(core, "translate_chat", side_effect=slow)
        patcher.start()
        self.addCleanup(patcher.stop)
        say(engine, text)
        self.wait_queue(1)
        return engine, release

    def test_a_slow_line_is_not_drawn_while_it_is_being_translated(self):
        _engine, release = self.slow_line("gege rebyata", ("gg guys", "ru"))
        for _ in range(8):
            self.h.tick(1.0)                               # eight seconds of waiting: still nothing on the overlay
        self.assertFalse(self.h.ever_drew_anything(), self.h.frames)
        release.set()
        self.wait_queue(1)
        self.h.tick(0.1)
        (row,) = self.h.ov.drawn_lines()                   # drawn when - and only when - the translation arrived
        self.assertIn("gg guys", row_text(row))
        self.assertFalse(row["pending"])

    def test_a_slow_line_that_needs_no_translation_is_never_drawn(self):
        with self.assertNoLogs("app.overlay", level="INFO"):
            _engine, release = self.slow_line("kka", ("kka", "und"))
            self.h.tick(3.0)
            release.set()
            self.wait_queue(1)
            self.h.tick(0.1)
            self.h.tick(3.0)
        self.assertFalse(self.h.ever_drew_anything(), self.h.frames)

    def test_a_failure_is_still_drawn_marked(self):
        engine = self.build(self.DEFAULT_OVERLAY)
        with mock.patch.object(core, "translate_chat", side_effect=RuntimeError("offline")):
            say(engine, "kka")
            self.wait_queue(2)
        self.h.tick(0.1)
        (row,) = self.h.ov.drawn_lines()
        self.assert_tagged(row)

    def test_with_the_option_on_the_placeholder_appears_after_one_second_not_before(self):
        _engine, release = self.slow_line("kka", ("kka", "und"),
                                          overlay_cfg={**self.DEFAULT_OVERLAY, "show_pending": True})
        self.h.tick(0.9)
        self.assertFalse(self.h.ever_drew_anything(), self.h.frames)
        self.h.tick(0.2)                                   # 1.1 s: past the default delay
        (row,) = self.h.ov.drawn_lines()
        self.assertTrue(row["pending"])
        release.set()
        self.wait_queue(1)
        self.h.tick(0.1)
        self.assertEqual(self.h.ov.drawn_lines(), [])      # unchanged line: the placeholder is taken back

    def test_the_old_600_ms_setting_still_works_when_chosen(self):
        _engine, release = self.slow_line("gege rebyata", ("gg guys", "ru"),
                                          overlay_cfg={"show_pending": True, "pending_show_delay_ms": 600})
        self.h.tick(0.7)
        self.assertEqual(len(self.h.ov.drawn_lines()), 1)
        release.set()
        self.wait_queue(1)
        self.h.tick(0.1)
        (row,) = self.h.ov.drawn_lines()
        self.assertIn("gg guys", row_text(row))


class StringsTests(unittest.TestCase):
    def test_the_option_keeps_its_labels(self):
        for key in ("ov_show_pending", "ov_pending_delay", "ov_delay_now"):
            self.assertTrue(t(key) and t(key) != key, key)


if __name__ == "__main__":
    unittest.main()
