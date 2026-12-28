"""v1.2.24: the user's report on 1.2.23 (2026-12-19): the start-up picture pass stopped at 51 of 137.

AC1  the pass survives a throttling server: backoff, 'missing' heroes skipped, real reasons shown
AC2  Retry button, manual download guide, list of missing pictures, pictures put in by hand
AC3  the window thread is not made to wait: the folder count is cached, per-second lookups are reused
AC4  the card says what the pictures are for (and that the top-bar crop is still the fallback)
"""
import email.message
import http.cookiejar
import io
import os
import sys
import urllib.request
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_engine_phase_a  # noqa: F401,E402  (installs the platform stubs)

from PIL import Image  # noqa: E402

from app import core, heroart, i18n  # noqa: E402
from app.heroid import HERO_IDS  # noqa: E402
from test_v1_2_23 import Rig, png  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ALL = sorted(HERO_IDS)


def failing(rig, reasons):
    """A fetch that fails the way ``reasons[hero]`` says (a reason string) and works for every other hero."""
    def fetch(name):
        reason = reasons.get(name)
        if reason is None:
            return png()
        rig.art._note_reason(reason)
        rig.art._note_detail({"limited": "HTTP 429", "missing": "HTTP 404", "http": "HTTP 403"}.get(reason, "OSError"))
        return None
    return fetch


# --------------------------------------------------------------------------- AC1: a throttled or partial server
class ThrottledServerTests(unittest.TestCase):
    def rig(self, reasons):
        holder = {}
        rig = Rig(self, fetch=lambda name: holder["fetch"](name))
        holder["fetch"] = failing(rig, reasons)
        return rig

    def test_the_pace_is_gentler_than_1_2_23(self):
        self.assertGreaterEqual(heroart.SWEEP_PAUSE, 0.3)
        self.assertLessEqual(heroart.SWEEP_PAUSE, 0.5)
        self.assertGreaterEqual(heroart.SWEEP_BACKOFF, 2.0)

    def test_a_server_that_throttles_gets_time_and_then_the_pass_ends_with_the_reason(self):
        r = self.rig({hero: "limited" for hero in ALL[41:]})       # fine for 41 pictures, then HTTP 429
        r.sweep()
        self.assertEqual(r.on_disk(), ALL[:41])
        waits = [w for w in r.sleeps if w != heroart.SWEEP_PAUSE]
        self.assertEqual(waits, [heroart.SWEEP_BACKOFF * 5] * 3)    # 15 s before each hero's second try
        tried = [c.args[0] for c in r.fetch.call_args_list]
        self.assertEqual([tried.count(hero) for hero in ALL[41:45]], [2, 2, 2, 0])      # two tries each, three heroes
        status = r.art.status()
        self.assertEqual(status.last_error[1], "limited")
        self.assertEqual(status.detail, f"{ALL[43]}: HTTP 429")
        self.assertEqual((status.saved, status.total), (41, len(HERO_IDS)))
        text = heroart.status_text(status, lambda key, **kw: f"{key}:{kw.get('why', '')}")
        self.assertIn("art_why_limited", text)
        self.assertIn("HTTP 429", text)

    def test_other_failures_back_off_by_their_count(self):
        r = self.rig({hero: "http" for hero in ALL})
        r.sweep()
        back, pause = heroart.SWEEP_BACKOFF, heroart.SWEEP_PAUSE
        self.assertEqual(r.sleeps, [back, pause, back, pause, back])      # 3 heroes, 2 tries each, then it stops
        self.assertEqual(r.fetch.call_count, 6)

    def test_a_pause_after_a_throttle_lets_the_server_recover(self):
        recovered = {"n": 0}

        def fetch(name):
            recovered["n"] += 1
            if recovered["n"] == 1:
                r.art._note_reason("limited")
                return None
            return png()
        r = Rig(self, fetch=fetch)
        r.sweep()
        self.assertEqual(r.on_disk(), ALL)                         # the same hero again after each wait: no holes
        self.assertEqual(r.fetch.call_count, len(HERO_IDS) + 1)
        self.assertEqual(len(r.art._failed), 0)

    def test_heroes_the_server_does_not_have_are_skipped_not_fatal(self):
        r = self.rig({hero: "missing" for hero in ALL[5:20]})       # 15 in a row that do not exist
        r.sweep()
        self.assertEqual(r.on_disk(), sorted(set(ALL) - set(ALL[5:20])))
        self.assertEqual(r.fetch.call_count, len(HERO_IDS))

    def test_the_summary_is_logged(self):
        r = self.rig({ALL[3]: "missing", **{hero: "limited" for hero in ALL[10:]}})
        with self.assertLogs("app.heroart", level="INFO") as logged:
            r.sweep()
        joined = "\n".join(logged.output)
        self.assertIn(f"download failed ({ALL[10]}: HTTP 429)", joined)
        self.assertIn("1 not on the server", joined)
        self.assertIn("stopped after repeated failures (", joined)

    def test_a_failure_in_the_status_carries_the_hero_and_the_code(self):
        r = Rig(self, fetch=lambda name: None)
        r.art._fetch = r.art._default_fetch
        seen = {}

        def fake(hero, get=None, report=None, extra=(), note=None):
            note("HTTP 403")
            report("http")
            seen["get"] = get
            return None
        with mock.patch.object(heroart, "download", fake):
            r.art.get("axe")
            r.run_jobs()
        self.assertEqual(r.art.status().detail, "axe: HTTP 403")
        self.assertEqual(r.art.last_error[1], "http")
        self.assertEqual(seen["get"].__self__.__class__.__name__, "Session")

    def test_the_connection_is_reused_and_keeps_no_cookies(self):
        import requests
        with tempfile.TemporaryDirectory() as folder:
            art = HeroArtFor(folder)
            first = art._get()
            self.assertIs(art._get().__self__, first.__self__)
            self.assertIsInstance(first.__self__, requests.Session)
            for jar, kept in ((first.__self__.cookies, 0), (http.cookiejar.CookieJar(), 1)):   # the second is the control
                message = email.message.Message()
                message["Set-Cookie"] = "session=abc; Path=/"
                response = mock.Mock()
                response.info.return_value = message
                jar.extract_cookies(response, urllib.request.Request(f"https://{heroart.HOST}/x.png"))
                self.assertEqual(len(jar), kept)
            first.__self__.close()


def HeroArtFor(folder):
    return heroart.HeroArt(Path(folder) / "art", spawn=lambda job: None)


# --------------------------------------------------------------------------- AC2: retry, manual download
class RetryAndManualTests(unittest.TestCase):
    def test_retry_forgets_failures_and_starts_a_new_pass(self):
        r = Rig(self, fetch=lambda name: None)
        r.art.get("axe")
        r.run_jobs()                                                 # fallback failed: now waiting for RETRY_SECONDS
        r.art.get("axe")
        self.assertEqual(r.jobs, [])
        r.fetch.side_effect = lambda name: png()
        self.assertTrue(r.art.retry(sleep=r.sleeps.append))
        self.assertIsNone(r.art.last_error)
        self.assertEqual(r.art.status().detail, "")
        r.run_jobs()
        self.assertEqual(r.on_disk(), ALL)

    def test_retry_ends_the_wait_of_a_hero_that_failed_before(self):
        r = Rig(self, fetch=lambda name: None)
        r.art.get("axe")
        r.run_jobs()
        r.art.get("axe")
        self.assertEqual(r.jobs, [])                                 # still waiting for RETRY_SECONDS
        r.art.retry(enabled=lambda: False, sleep=r.sleeps.append)    # the pass itself fetches nothing
        r.art.get("axe")
        self.assertEqual(len(r.jobs), 2)                             # the pass itself + axe: the cooldown was cleared

    def test_a_huge_file_in_the_folder_is_removed_without_being_read(self):
        r = Rig(self, present=[hero for hero in ALL if hero != "axe"])
        target = r.folder / "axe.png"
        target.write_bytes(heroart._PNG + b"\0" * (heroart.MANUAL_MAX_BYTES + 10))
        with mock.patch.object(Path, "read_bytes", return_value=b"") as reader:
            self.assertIsNone(r.art._from_disk("axe"))
        reader.assert_not_called()
        self.assertFalse(target.exists())

    def test_retry_during_a_pass_changes_nothing(self):
        r = Rig(self)
        self.assertTrue(r.art.sync_all(sleep=r.sleeps.append))
        r.art.last_error = (1.0, "http")
        self.assertFalse(r.art.retry(sleep=r.sleeps.append))
        self.assertEqual(r.art.last_error, (1.0, "http"))            # not wiped by a refused retry

    def test_missing_lists_what_has_no_file_yet(self):
        r = Rig(self, present=ALL[:100])
        self.assertEqual(r.art.missing(), ALL[100:])
        self.assertEqual(Rig(self).art.missing(), ALL)               # no folder at all

    def test_a_picture_saved_by_hand_is_used_and_never_fetched(self):
        r = Rig(self, present=[hero for hero in ALL if hero != "axe"])
        original = io.BytesIO()
        Image.new("RGB", (256, 144), (200, 10, 10)).save(original, format="PNG")       # the browser's "save as"
        (r.folder / "axe.png").write_bytes(original.getvalue())
        r.sweep()
        r.fetch.assert_not_called()
        self.assertEqual(r.art.missing(), [])
        self.assertIsNotNone(r.art.get("axe"))

    def test_a_big_original_is_shrunk_to_our_size(self):
        import random
        r = Rig(self, present=[hero for hero in ALL if hero != "axe"])
        rng = random.Random(2)
        big = io.BytesIO()
        Image.frombytes("RGBA", (400, 225), bytes(rng.randrange(256) for _ in range(400 * 225 * 4))).save(big, format="PNG")
        self.assertGreater(len(big.getvalue()), heroart.MAX_CACHED_BYTES)
        (r.folder / "axe.png").write_bytes(big.getvalue())
        r.sweep()
        r.fetch.assert_not_called()
        stored = (r.folder / "axe.png").read_bytes()
        self.assertLessEqual(len(stored), heroart.MAX_CACHED_BYTES)
        self.assertEqual(Image.open(io.BytesIO(stored)).size, heroart.STORED_SIZE)

    def test_things_that_are_not_pictures_are_not_adopted(self):
        r = Rig(self, present=[hero for hero in ALL if hero not in ("axe", "sven", "bane")])
        (r.folder / "axe.png").write_bytes(b"not a picture" * 50_000)            # too big
        (r.folder / "sven.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 300_000)  # a PNG header and junk
        (r.folder / "bane.png").write_bytes(b"")
        r.sweep()
        self.assertEqual(sorted(c.args[0] for c in r.fetch.call_args_list), ["axe", "bane", "sven"])

    def test_a_present_picture_is_not_decoded_again_at_every_start(self):
        r = Rig(self, present=ALL)
        with mock.patch.object(r.art, "_from_disk", wraps=r.art._from_disk) as decode:
            r.sweep()
        decode.assert_not_called()
        r.fetch.assert_not_called()

    def test_a_truncated_file_is_caught_when_it_is_used_and_fetched_next_time(self):
        r = Rig(self, present=ALL)
        good = (r.folder / "axe.png").read_bytes()
        (r.folder / "axe.png").write_bytes(good[:60])
        self.assertIsNone(r.art.get("axe", download_missing=False))
        self.assertFalse((r.folder / "axe.png").exists())
        r.sweep()
        r.fetch.assert_called_once_with("axe")


class EngineRetryTests(unittest.TestCase):
    def engine(self, art, on=True):
        eng = object.__new__(core.Engine)
        eng.cfg = {"download_hero_art": on}
        eng.speakers = types.SimpleNamespace(art=art)
        return eng

    def test_the_four_answers(self):
        art = mock.Mock()
        eng = self.engine(art)
        art.retry.return_value = True
        self.assertEqual(eng.retry_hero_art(), "started")
        self.assertTrue(art.retry.call_args.kwargs["enabled"]())
        art.retry.return_value = False
        self.assertEqual(eng.retry_hero_art(), "busy")
        art.retry.side_effect = RuntimeError("x")
        self.assertEqual(eng.retry_hero_art(), "error")
        self.assertEqual(self.engine(art, on=False).retry_hero_art(), "off")
        self.assertEqual(self.engine(None).retry_hero_art(), "off")

    def test_the_missing_list_is_made_of_the_one_reviewed_address(self):
        art = mock.Mock()
        art.missing.return_value = ["axe", "sven"]
        urls = self.engine(art).missing_hero_art()
        self.assertEqual(urls, [f"https://{heroart.HOST}/apps/dota2/images/dota_react/heroes/axe.png",
                                f"https://{heroart.HOST}/apps/dota2/images/dota_react/heroes/sven.png"])
        self.assertEqual(self.engine(None).missing_hero_art(), [])
        art.missing.side_effect = OSError("x")
        self.assertEqual(self.engine(art).missing_hero_art(), [])


# --------------------------------------------------------------------------- AC4: what the pictures are for
class WhatItIsForTests(unittest.TestCase):
    def test_the_note_says_where_they_are_used_and_what_is_used_without_them(self):
        en = i18n.STRINGS["en"]["hero_art_note"].lower()
        es = i18n.STRINGS["es"]["hero_art_note"].lower()
        for text, words in ((en, ("next to the speaker", "overlay", "top bar", "gsi", "no dota file")),
                            (es, ("junto al nombre", "overlay", "barra superior", "gsi", "ningún archivo de dota"))):
            for word in words:
                self.assertIn(word, text)

    def test_without_a_picture_the_speaker_still_gets_the_top_bar_crop(self):
        from app import speakers
        cache = mock.Mock()
        cache.get.return_value = b"crop"
        art = mock.Mock()
        art.get.return_value = None
        reader = speakers.SpeakerReader(cache, ocr=mock.Mock(), screen=mock.Mock(), art=art)
        with mock.patch.object(reader, "_look"):
            result = reader.resolve("m1", 3, {"show_hero_icons": True, "download_hero_art": True}, hero="npc_dota_hero_axe")
        self.assertEqual(result.icon, b"crop")
        art.get.return_value = b"clean"
        cache.get.reset_mock()
        with mock.patch.object(reader, "_look"):
            result = reader.resolve("m1", 3, {"show_hero_icons": True, "download_hero_art": True}, hero="npc_dota_hero_axe")
        self.assertEqual(result.icon, b"clean")
        cache.get.assert_not_called()                                 # with the picture no screen capture is needed


# --------------------------------------------------------------------------- AC3: nothing slow on the window thread
class StatusCacheTests(unittest.TestCase):
    def test_the_folder_is_counted_once_per_interval_and_after_a_save(self):
        r = Rig(self, present=ALL[:3])
        with mock.patch.object(r.art, "_count", wraps=r.art._count) as count:
            for _ in range(5):
                r.art.status()
            self.assertEqual(count.call_count, 1)
            r.now[0] += heroart.STATUS_TTL + 0.1
            r.art.status()
            self.assertEqual(count.call_count, 2)
            r.art._store("axe", heroart.normalise(png()))
            self.assertEqual(r.art.status().saved, 4)                 # a save is seen at once
            self.assertEqual(count.call_count, 3)

    def test_a_clock_that_goes_backwards_does_not_freeze_the_count(self):
        r = Rig(self, present=ALL[:1])
        r.art.status()
        r.now[0] -= 500
        with mock.patch.object(r.art, "_count", wraps=r.art._count) as count:
            r.art.status()
        self.assertEqual(count.call_count, 1)

    def test_files_that_are_not_ours_are_opened_only_when_they_change(self):
        r = Rig(self, present=ALL[:1])
        (r.folder / "newhero.png").write_bytes(heroart.normalise(png()))
        with mock.patch.object(r.art, "_looks_like_png", wraps=r.art._looks_like_png) as looked:
            for _ in range(4):
                r.now[0] += heroart.STATUS_TTL + 1
                self.assertEqual(r.art.status().extra, 1)
            self.assertEqual(looked.call_count, 1)
            (r.folder / "newhero.png").write_bytes(b"junk, but a different size")
            r.now[0] += heroart.STATUS_TTL + 1
            self.assertEqual(r.art.status().extra, 0)
            self.assertEqual(looked.call_count, 2)

    def test_the_count_ignores_other_files_and_upper_case_names(self):
        r = Rig(self, present=ALL[:2])
        (r.folder / "readme.txt").write_text("x")
        (r.folder / "Sven.PNG").write_bytes(heroart.normalise(png()))
        (r.folder / ".part-abc.png").write_bytes(b"x")
        status = r.art.status()
        self.assertEqual((status.saved, status.extra), (3, 0))


if __name__ == "__main__":
    unittest.main()


# --------------------------------------------------------------------------- start-up and per-tick costs
class StartupCostTests(unittest.TestCase):
    def test_the_claude_sdk_is_not_loaded_until_claude_is_used(self):
        import subprocess
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import app.ai; "
                "print('anthropic' in sys.modules)")
        out = subprocess.run([sys.executable, "-I", "-c", code, str(ROOT)], capture_output=True, text=True,
                             cwd=tempfile.gettempdir(), timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "False")

    def test_it_is_loaded_on_first_use_and_the_errors_still_match(self):
        from app.ai import claude
        fake = types.ModuleType("anthropic")

        class Boom(Exception):
            pass
        fake.Anthropic = mock.Mock(return_value="client")
        fake.Timeout = mock.Mock(return_value="timeout")
        fake.BadRequestError = Boom
        with mock.patch.dict(sys.modules, {"anthropic": fake}):
            self.assertIs(claude.anthropic.BadRequestError, Boom)
            provider = claude.Claude()
            provider.key = "k"
            self.assertEqual(provider._get_client(), "client")
            fake.Anthropic.assert_called_once()

    def test_the_source_has_no_module_level_import_of_the_sdk(self):
        source = (ROOT / "app" / "ai" / "claude.py").read_text(encoding="utf-8")
        self.assertNotRegex(source, r"(?m)^import anthropic")
        self.assertIn("from __future__ import annotations", source)


class OverlayFontTests(unittest.TestCase):
    def test_fonts_are_made_when_they_change_not_every_tick(self):
        from test_v1_2_18 import FakeFont, GameLookSetupTests
        made = []

        class Counting(FakeFont):
            def __init__(self, *args, **kwargs):
                made.append(kwargs)
                super().__init__(*args, **kwargs)
        ov = GameLookSetupTests.overlay(self)
        with mock.patch.object(core_overlay, "tkfont", types.SimpleNamespace(Font=Counting)):
            ov._layout((0, 0, 1920, 1080))
            first = len(made)
            for _ in range(20):                                        # 20 ticks of the window check
                ov._layout((0, 0, 1920, 1080))
            self.assertEqual(len(made), first)
            ov.cfg["font_size"] = 16                                   # the setting changed: new fonts
            ov._layout((0, 0, 1920, 1080))
            self.assertEqual(len(made), first + 2)
            self.assertEqual((ov.font.size, ov.small.size), (16, 13))
            ov.cfg["font_family"] = "Arial"
            ov._layout((0, 0, 1920, 1080))
            self.assertEqual((ov.font.family, ov.small.family), ("Arial", "Arial"))


from app import overlay as core_overlay  # noqa: E402
