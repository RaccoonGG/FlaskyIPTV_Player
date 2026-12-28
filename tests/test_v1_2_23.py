"""v1.2.23: the user's requests of 2026-12-18 (TASKS Phase AB).

AB1  the three 1080p screenshots: untagged all chat in inline mode, measured row pitch
AB2  every start fetches the hero pictures that are not saved yet (fallback on demand stays)
AB3  a hero newer than our list is learned from GSI's exact form
AB4  one "open app data folder" button, not two
"""
import io
import os
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_engine_phase_a  # noqa: F401,E402  (installs the platform stubs)

from PIL import Image  # noqa: E402

from app import config as cfgmod, core, heroart, i18n, overlay as overlay_module, overlay_layouts as ol  # noqa: E402
from app.heroart import HeroArt, hero_file_name, learnable_name  # noqa: E402
from app.heroid import HERO_IDS  # noqa: E402
from test_v1_2_20 import inline_overlay  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
download = heroart.real_download            # test_engine_phase_a replaces heroart.download by a stub


def png(size=(64, 36)):
    out = io.BytesIO()
    Image.new("RGB", size, (10, 20, 30)).save(out, format="PNG")
    return out.getvalue()


class Rig:
    """A HeroArt on a temp folder; the 'worker threads' are collected and run by hand."""

    def __init__(self, test, fetch=None, present=()):
        self.dir = tempfile.TemporaryDirectory()
        test.addCleanup(self.dir.cleanup)
        self.folder = Path(self.dir.name) / "hero_art"
        self.now = [1000.0]
        self.fetch = mock.Mock(side_effect=fetch or (lambda name: png()))
        self.jobs = []
        self.art = HeroArt(self.folder, fetch=self.fetch, clock=lambda: self.now[0],
                           spawn=lambda job: self.jobs.append(job))
        for name in present:
            self.art._store(name, heroart.normalise(png()))
        self.sleeps = []

    def run_jobs(self):
        jobs, self.jobs = self.jobs, []
        for job in jobs:
            job()

    def sweep(self, enabled=lambda: True):
        started = self.art.sync_all(enabled=enabled, sleep=self.sleeps.append)
        self.run_jobs()
        return started

    def on_disk(self):
        return sorted(p.stem for p in self.folder.glob("*.png"))


# --------------------------------------------------------------------------- AB2: the start-up pass
class SweepTests(unittest.TestCase):
    def test_every_missing_hero_is_fetched_once_and_saved(self):
        r = Rig(self)
        self.assertTrue(r.sweep())
        self.assertEqual(r.on_disk(), sorted(HERO_IDS))
        self.assertEqual(r.fetch.call_count, len(HERO_IDS))
        self.assertEqual(sorted(c.args[0] for c in r.fetch.call_args_list), sorted(HERO_IDS))
        self.assertEqual(r.art.status().saved, len(HERO_IDS))
        self.assertEqual(list(r.folder.glob(".part-*")), [])           # no temp file left

    def test_a_run_with_everything_present_fetches_nothing(self):
        r = Rig(self, present=HERO_IDS)
        r.sweep()
        r.fetch.assert_not_called()
        self.assertEqual(r.sleeps, [])

    def test_only_the_missing_ones_are_fetched(self):
        have = sorted(HERO_IDS)[:-3]
        r = Rig(self, present=have)
        r.sweep()
        self.assertEqual(sorted(c.args[0] for c in r.fetch.call_args_list), sorted(HERO_IDS)[-3:])

    def test_a_damaged_file_counts_as_missing(self):
        r = Rig(self, present=HERO_IDS)
        (r.folder / "axe.png").write_bytes(b"garbage")
        r.sweep()
        r.fetch.assert_called_once_with("axe")
        self.assertTrue((r.folder / "axe.png").read_bytes().startswith(b"\x89PNG"))

    def test_the_limits_are_gentle_but_not_slow(self):
        self.assertTrue(0.05 <= heroart.SWEEP_PAUSE <= 0.5)               # 127 pictures: 6 to 60 s in the background
        self.assertTrue(2 <= heroart.SWEEP_MAX_FAILURES <= 5)
        self.assertTrue(1 <= heroart.SWEEP_TRIES <= 3)
        self.assertTrue(8 <= heroart.MAX_LEARNED <= 32)
        self.assertLessEqual(heroart.MAX_AT_ONCE, 3)

    def test_the_pass_is_gentle_between_pictures(self):
        r = Rig(self, present=sorted(HERO_IDS)[:-4])
        r.sweep()
        self.assertEqual(r.sleeps, [heroart.SWEEP_PAUSE] * 4)

    def test_it_stops_after_repeated_failures_instead_of_timing_out_125_times(self):
        r = Rig(self, fetch=lambda name: None)
        r.sweep()
        self.assertEqual(r.fetch.call_count, heroart.SWEEP_MAX_FAILURES * heroart.SWEEP_TRIES)
        self.assertEqual(r.on_disk(), [])
        self.assertIsNotNone(r.art.status().last_error)

    def test_one_failure_in_the_middle_does_not_end_the_pass(self):
        def fetch(name):
            return None if name == "axe" else png()
        r = Rig(self, fetch=fetch)
        r.sweep()
        self.assertEqual(r.on_disk(), sorted(HERO_IDS - {"axe"}))
        self.assertEqual(r.fetch.call_count, len(HERO_IDS) + 1)          # axe was tried twice

    def test_failures_must_be_in_a_row(self):
        bad = set(sorted(HERO_IDS)[::2])          # every other hero fails: never three in a row
        r = Rig(self, fetch=lambda name: None if name in bad else png())
        r.sweep()
        self.assertEqual(r.fetch.call_count, len(HERO_IDS) + len(bad))   # each failing hero was tried twice

    def test_switching_the_download_off_stops_the_pass(self):
        r = Rig(self)
        state = {"on": True, "n": 0}

        def enabled():
            state["n"] += 1
            return state["n"] <= 5
        r.sweep(enabled)
        self.assertEqual(r.fetch.call_count, 5)

    def test_only_one_pass_runs_at_a_time(self):
        r = Rig(self)
        self.assertTrue(r.art.sync_all(sleep=r.sleeps.append))
        self.assertFalse(r.art.sync_all(sleep=r.sleeps.append))
        self.assertTrue(r.art.status().syncing)
        r.run_jobs()
        self.assertFalse(r.art.status().syncing)
        self.assertTrue(r.art.sync_all(sleep=r.sleeps.append))      # and a later pass is fine

    def test_a_pass_that_cannot_start_does_not_stay_marked_as_running(self):
        r = Rig(self)
        r.art._spawn = mock.Mock(side_effect=RuntimeError("no threads"))
        self.assertFalse(r.art.sync_all())
        self.assertFalse(r.art.status().syncing)

    def test_a_crash_inside_the_pass_is_contained(self):
        r = Rig(self)
        r.art._from_disk = mock.Mock(side_effect=RuntimeError("boom"))
        r.sweep()
        self.assertFalse(r.art.status().syncing)

    def test_the_pass_does_not_keep_every_picture_in_memory(self):
        r = Rig(self)
        r.sweep()
        self.assertEqual(r.art._memory, {})
        self.assertIsNotNone(r.art.get("axe"))          # but a later get reads it from disk
        self.assertIn("axe", r.art._memory)

    def test_a_hero_the_fallback_is_already_fetching_is_left_to_it(self):
        r = Rig(self)
        r.art.get("axe")                                 # fallback job queued, not run yet
        r.art.sync_all(sleep=r.sleeps.append)
        pending_fallback = r.jobs[0]
        sweep_job = r.jobs[1]
        sweep_job()                                      # the pass runs while the fallback job is pending
        self.assertNotIn("axe", [c.args[0] for c in r.fetch.call_args_list])
        pending_fallback()
        self.assertEqual(sum(1 for c in r.fetch.call_args_list if c.args[0] == "axe"), 1)

    def test_the_status_says_it_is_downloading_during_the_pass(self):
        r = Rig(self)
        r.art.sync_all(sleep=r.sleeps.append)
        text = heroart.status_text(r.art.status(), lambda key, **kw: key)
        self.assertIn("art_downloading", text)

    def test_the_fallback_still_fetches_the_hero_gsi_names(self):
        r = Rig(self)
        self.assertIsNone(r.art.get("npc_dota_hero_axe"))
        r.run_jobs()
        self.assertIsNotNone(r.art.get("axe"))
        r.fetch.assert_called_once_with("axe")

    def test_the_real_thread_pass_finishes(self):
        calls = []

        def fetch(name):
            calls.append(name)
            return png()
        with tempfile.TemporaryDirectory() as folder:
            art = HeroArt(Path(folder) / "art", fetch=fetch)
            done = threading.Event()
            self.assertTrue(art.sync_all(sleep=lambda s: None))
            for _ in range(200):
                if not art.status().syncing:
                    done.set()
                    break
                threading.Event().wait(0.05)
            self.assertTrue(done.is_set())
            self.assertEqual(len(calls), len(HERO_IDS))


# --------------------------------------------------------------------------- AB3: a hero newer than our list
class NewHeroTests(unittest.TestCase):
    def test_only_gsis_exact_form_can_be_learned(self):
        self.assertEqual(learnable_name("npc_dota_hero_newguy"), "newguy")
        self.assertEqual(learnable_name(" npc_dota_hero_brand_new_hero "), "brand_new_hero")
        self.assertEqual(learnable_name("npc_dota_hero_newguy_persona1"), "newguy")
        for bad in ("newguy", "npc_dota_hero_", "npc_dota_hero_A", "npc_dota_hero_Axe", "npc_dota_hero_axe",
                    "npc_dota_hero_../x", "npc_dota_hero_x/y", "npc_dota_hero_a", "npc_dota_hero_" + "a" * 60,
                    "npc_dota_hero_ax e", "npc_dota_hero_axe.png", "npc_dota_hero_x\x00", "http://evil/x", "",
                    None, 5, b"npc_dota_hero_zz"):
            self.assertIsNone(learnable_name(bad), repr(bad))

    def test_the_strict_list_check_is_unchanged(self):
        self.assertIsNone(hero_file_name("npc_dota_hero_newguy"))
        self.assertIsNone(hero_file_name("not_a_hero"))

    def test_download_asks_for_a_learned_hero_only_when_it_was_learned(self):
        get = mock.Mock()
        self.assertIsNone(download("newguy", get))
        get.assert_not_called()
        get = mock.Mock(side_effect=OSError("offline"))
        self.assertIsNone(download("newguy", get, extra=("newguy",)))
        self.assertIn("/heroes/newguy.png", get.call_args.args[0])
        self.assertTrue(get.call_args.args[0].startswith("https://" + heroart.HOST + "/"))
        self.assertFalse(get.call_args.kwargs["allow_redirects"])
        get = mock.Mock()
        self.assertIsNone(download("../x", get, extra=("../x",)))       # the pattern still applies
        get.assert_not_called()

    def test_gsi_naming_a_new_hero_fetches_it_and_later_runs_reuse_the_file(self):
        r = Rig(self)
        self.assertIsNone(r.art.get("npc_dota_hero_newguy"))
        self.assertEqual(len(r.jobs), 1)
        r.run_jobs()
        r.fetch.assert_called_once_with("newguy")
        self.assertIsNotNone(r.art.get("npc_dota_hero_newguy"))
        self.assertEqual(r.on_disk(), ["newguy"])
        status = r.art.status()
        self.assertEqual((status.saved, status.total, status.extra), (0, len(HERO_IDS), 1))   # one more hero than our list
        again = HeroArt(r.folder, fetch=mock.Mock(), spawn=lambda job: r.jobs.append(job))
        self.assertIsNotNone(again.get("npc_dota_hero_newguy"))
        again._fetch.assert_not_called()

    def test_the_default_fetch_passes_the_learned_names_on(self):
        with tempfile.TemporaryDirectory() as folder:
            art = HeroArt(Path(folder), spawn=lambda job: None)
            art.get("npc_dota_hero_newguy")
            seen = {}

            def fake(hero, get=None, report=None, extra=(), note=None):
                seen["extra"] = tuple(extra)
                return None
            with mock.patch.object(heroart, "download", fake):
                art._fetch("newguy")
            self.assertEqual(seen["extra"], ("newguy",))

    def test_a_run_learns_only_a_bounded_number(self):
        r = Rig(self)
        for i in range(heroart.MAX_LEARNED + 10):
            r.art.get(f"npc_dota_hero_zz{i:03d}", download_missing=False)
        self.assertEqual(len(r.art._learned), heroart.MAX_LEARNED)
        self.assertEqual(r.jobs, [])

    def test_download_off_learns_but_never_fetches(self):
        r = Rig(self)
        self.assertIsNone(r.art.get("npc_dota_hero_newguy", download_missing=False))
        self.assertEqual(r.jobs, [])

    def test_a_junk_png_in_the_folder_is_not_counted_as_a_hero(self):
        r = Rig(self, present=["axe"])
        (r.folder / "notes.png").write_bytes(b"x")
        (r.folder / "good_one.png").write_bytes(heroart.normalise(png()))
        status = r.art.status()
        self.assertEqual((status.saved, status.extra, status.total), (1, 1, len(HERO_IDS)))


# --------------------------------------------------------------------------- AB2: engine and GUI wiring
class EngineHookTests(unittest.TestCase):
    def engine(self, art):
        eng = object.__new__(core.Engine)
        eng.cfg = {"download_hero_art": True}
        eng.speakers = mock.Mock(art=art)
        return eng

    def test_it_starts_one_pass_with_a_switch_check(self):
        art = mock.Mock()
        art.sync_all.return_value = True
        eng = self.engine(art)
        self.assertTrue(eng.sync_hero_art())
        enabled = art.sync_all.call_args.kwargs["enabled"]
        self.assertTrue(enabled())
        eng.cfg["download_hero_art"] = False
        self.assertFalse(enabled())

    def test_with_the_switch_off_nothing_starts(self):
        art = mock.Mock()
        eng = self.engine(art)
        eng.cfg["download_hero_art"] = False
        self.assertFalse(eng.sync_hero_art())
        art.sync_all.assert_not_called()

    def test_no_reader_or_a_failing_pass_is_harmless(self):
        eng = self.engine(None)
        self.assertFalse(eng.sync_hero_art())
        art = mock.Mock()
        art.sync_all.side_effect = RuntimeError("boom")
        self.assertFalse(self.engine(art).sync_hero_art())
        bare = object.__new__(core.Engine)
        bare.cfg = {}
        self.assertFalse(bare.sync_hero_art())

    def test_turning_the_switch_on_fetches_at_once(self):
        eng = self.engine(mock.Mock())
        eng.overlay = mock.Mock(active_resolution_key=None)
        eng.apply = mock.Mock()
        eng.sync_hero_art = mock.Mock()
        with mock.patch.object(cfgmod, "save"):
            eng.set("download_hero_art", True)
            eng.sync_hero_art.assert_called_once_with()
            eng.sync_hero_art.reset_mock()
            eng.set("download_hero_art", False)
            eng.set("show_original", True)
            eng.sync_hero_art.assert_not_called()


# --------------------------------------------------------------------------- AB4: one folder button


# --------------------------------------------------------------------------- AB1: the screenshots
class ScreenshotNumbersTests(unittest.TestCase):
    """1920x1080 screenshots, 1 unit = 1 pixel: portrait box x 597..636, newest row top 736, rows 25 apart, the
    '[Allies]' bracket at x 642, an all-chat name at x 646."""

    def test_the_numbers(self):
        centre = 960
        self.assertEqual(centre + ol.DOTA_CHAT_LEFT + 6.25, 597.25)          # portrait left edge (597)
        self.assertEqual(ol.DOTA_INLINE_BOTTOM - ol.DOTA_INLINE_ROW_UNITS, 736.0)
        self.assertEqual(overlay_module.DOTA_ROW_UNITS, ol.DOTA_INLINE_ROW_UNITS)
        tag_x = centre + ol.DOTA_CHAT_LEFT + ol.DOTA_INLINE_TEXT_LEFT
        self.assertAlmostEqual(tag_x, 642.5, delta=0.6)
        self.assertAlmostEqual(tag_x + ol.DOTA_INLINE_UNTAGGED_INDENT, 646.5, delta=0.6)

    def test_all_chat_has_no_tag_in_the_inline_estimate_and_team_chat_has_one(self):
        eng = object.__new__(core.Engine)
        eng.cfg = {"overlay": {"dota_style": True, "dota_inline": True}}
        eng.overlay = mock.MagicMock()
        eng.speakers = mock.Mock()
        eng.speakers.cached_name.return_value = ""
        for channel, expected in (("all", ""), ("team", f"[{i18n.t('ch_team')}]"), ("spectator", "")):
            eng.overlay.reset_mock()
            eng._note_game_line(core.ChatMessage("hi", player_id=1, channel=channel, match_id="1"))
            self.assertEqual(eng.overlay.note_game_line.call_args.args[1]["tag"], expected, channel)

    def test_an_untagged_line_starts_four_units_right_of_where_a_tag_would(self):
        def start_of_translation(tag):
            ov = inline_overlay(self, [("go mid", "vamos mid")])
            ov.game[0]["parts"]["tag"] = tag
            ov._redraw()
            (item,) = [i for i in ov.canvas.texts() if i["tags"] == "inline"]
            return item["box"][0], ov._look
        x_all, look = start_of_translation("")
        expected = round(51.5) + round(4.0) + look.name.measure("Bob") + round(0.5) + look.name.measure(":") \
            + round(4.3) + look.text.measure("go mid") + 4
        self.assertEqual(x_all, expected)
        x_team, _ = start_of_translation("[Allies]")
        self.assertEqual(x_team - x_all, look.name.measure("[Allies]") + round(3.7) - round(4.0))


# --------------------------------------------------------------------------- AB5: smoother scrolling


if __name__ == "__main__":
    unittest.main()
