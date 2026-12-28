"""v1.2.19: clean hero pictures downloaded once from Valve's web image server, kept in the app's own folder.

H1  only our own hero list names a picture; one fixed https host; no redirects; size limits
H2  what is stored is a small PNG made here (decoded and re-encoded), written atomically
H3  cache behaviour: disk reuse, failures retried later, no stampede, bad files replaced
H4  the speaker's icon: the clean picture when GSI named the hero and it is here, else the crop
H5  the switch, the strings, the reviewed host list, and the suite never touches the network
"""
import io
import os
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_engine_phase_a  # noqa: E402,F401  (installs the platform stubs; the suite never downloads)
from test_safety_inventory import REVIEWED_HOSTS  # noqa: E402
from test_v1_2_18 import FakeOcr, FakeScreen, strip  # noqa: E402

from PIL import Image  # noqa: E402

from app import config as cfgmod  # noqa: E402
from app import heroart, i18n  # noqa: E402
from app.heroart import HOST, HeroArt, hero_file_name, normalise  # noqa: E402

download = heroart.real_download  # the suite replaces heroart.download with a stub that returns nothing
from app.speakers import SpeakerReader  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def png(size=(256, 144), mode="RGBA", colour=(200, 30, 30, 255), fmt="PNG") -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, colour).save(out, format=fmt)
    return out.getvalue()


class FakeResponse:
    def __init__(self, status=200, body=b"", chunks=None):
        self.status_code, self._chunks = status, chunks or [body]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_content(self, size):
        yield from self._chunks


class NamesAndLimitsTests(unittest.TestCase):
    def test_only_heroes_in_our_own_list_name_a_picture(self):
        for given, expected in (("nevermore", "nevermore"), ("npc_dota_hero_axe", "axe"), ("Pudge", "pudge"),
                                ("pudge_persona1", "pudge"), (" sven ", "sven")):
            self.assertEqual(hero_file_name(given), expected, given)
        for bad in ("", None, "../../etc/passwd", "axe/../x", "axe.png", "axe?x=1", "not_a_hero", "http://evil/x",
                    "a" * 80, "axe\x00", 5):
            self.assertIsNone(hero_file_name(bad), repr(bad))

    def test_download_asks_the_fixed_host_once_without_redirects(self):
        seen = []

        def get(url, **kw):
            seen.append((url, kw))
            return FakeResponse(200, png())

        self.assertEqual(download("nevermore", get), png())
        (url, kw), = seen
        self.assertEqual(url, f"https://{HOST}/apps/dota2/images/dota_react/heroes/nevermore.png")
        self.assertIs(kw["allow_redirects"], False)
        self.assertLessEqual(kw["timeout"], 10)
        self.assertNotIn("cookies", kw)
        self.assertEqual(set(kw["headers"]), {"User-Agent"})  # nothing about the user

    def test_nothing_is_requested_for_an_unknown_hero(self):
        get = mock.Mock()
        self.assertIsNone(download("../x", get))
        get.assert_not_called()

    def test_redirects_errors_and_failures_give_nothing(self):
        for status in (301, 302, 403, 404, 500):
            self.assertIsNone(download("axe", lambda url, **kw: FakeResponse(status, png())), status)
        self.assertIsNone(download("axe", mock.Mock(side_effect=OSError("offline"))))

    def test_a_download_over_the_limit_is_cut_off(self):
        sent = []

        def endless():
            while True:
                sent.append(1)
                yield b"x" * 100_000

        response = FakeResponse(200)
        response.iter_content = lambda size: endless()
        self.assertIsNone(download("axe", lambda url, **kw: response))
        self.assertLessEqual(len(sent), heroart.MAX_DOWNLOAD_BYTES // 100_000 + 2)


class NormaliseTests(unittest.TestCase):
    def test_a_good_picture_becomes_a_small_png_made_here(self):
        out = normalise(png())
        picture = Image.open(io.BytesIO(out))
        self.assertEqual((picture.format, picture.size, picture.mode), ("PNG", heroart.STORED_SIZE, "RGBA"))
        self.assertEqual(picture.getpixel((5, 5)), (200, 30, 30, 255))
        self.assertLess(len(out), heroart.MAX_CACHED_BYTES)

    def test_other_formats_and_odd_sizes_are_refused(self):
        self.assertIsNone(normalise(png(fmt="JPEG", mode="RGB", colour=(1, 2, 3))))
        self.assertIsNone(normalise(png(fmt="GIF", mode="P", colour=0)))
        self.assertIsNone(normalise(b""))
        self.assertIsNone(normalise(None))
        self.assertIsNone(normalise(b"<html>not a picture</html>"))
        self.assertIsNone(normalise(png(size=(16, 9))))
        self.assertIsNone(normalise(png(size=(heroart.MAX_SIDE + 1, 64))))
        self.assertIsNone(normalise(png(size=(heroart.MIN_SIDE - 1, 64))))
        self.assertIsNotNone(normalise(png(size=(heroart.MIN_SIDE, heroart.MIN_SIDE))))
        self.assertIsNotNone(normalise(png(size=(heroart.MAX_SIDE, 64))))

    def test_truncated_or_oversized_data_is_refused(self):
        self.assertIsNone(normalise(png()[:60]))
        self.assertIsNone(normalise(png() + b"\0" * heroart.MAX_DOWNLOAD_BYTES))

    def test_text_hidden_after_the_picture_is_not_kept(self):
        marker = b"SECRET-TEXT-CHUNK"
        data = png()
        data = data[:-12] + b"\x00\x00\x00\x11tEXt" + marker.ljust(17, b"\0")[:17] + b"\0\0\0\0" + data[-12:]
        out = normalise(data)
        self.assertIsNotNone(out)
        self.assertNotIn(marker, out)


class Boss:
    """A HeroArt on a temporary folder whose 'worker threads' run right away."""

    def __init__(self, test, fetch):
        self.dir = tempfile.TemporaryDirectory()
        test.addCleanup(self.dir.cleanup)
        self.folder = Path(self.dir.name) / "hero_art"
        self.now = [1000.0]
        self.fetch = mock.Mock(side_effect=fetch)
        self.jobs = []
        self.art = HeroArt(self.folder, fetch=self.fetch, clock=lambda: self.now[0], spawn=lambda job: self.jobs.append(job))

    def run_jobs(self):
        jobs, self.jobs = self.jobs, []
        for job in jobs:
            job()


class CacheTests(unittest.TestCase):
    def test_first_use_starts_a_download_and_the_picture_appears_afterwards(self):
        b = Boss(self, lambda name: png())
        self.assertIsNone(b.art.get("nevermore"))
        self.assertEqual(len(b.jobs), 1)
        b.run_jobs()
        got = b.art.get("nevermore")
        self.assertEqual(Image.open(io.BytesIO(got)).size, heroart.STORED_SIZE)
        self.assertEqual(sorted(p.name for p in b.folder.iterdir()), ["nevermore.png"])  # no temp file left
        b.fetch.assert_called_once_with("nevermore")

    def test_a_new_run_reads_the_folder_and_downloads_nothing(self):
        b = Boss(self, lambda name: png())
        b.art.get("axe")
        b.run_jobs()
        again = HeroArt(b.folder, fetch=mock.Mock(), spawn=lambda job: b.jobs.append(job))
        self.assertEqual(again.get("axe"), b.art.get("axe"))
        again._fetch.assert_not_called()
        self.assertEqual(b.jobs, [])

    def test_one_download_per_hero_at_a_time_and_a_cap_on_the_rest(self):
        b = Boss(self, lambda name: png())
        for _ in range(5):
            b.art.get("axe")
        self.assertEqual(len(b.jobs), 1)
        for hero in ("sven", "lina", "puck", "tiny"):
            b.art.get(hero)
        self.assertEqual(len(b.jobs), heroart.MAX_AT_ONCE)
        b.run_jobs()
        b.art.get("tiny")
        self.assertEqual(len(b.jobs), 1)  # a slot is free again

    def test_failure_is_retried_only_after_the_wait(self):
        b = Boss(self, lambda name: None)
        b.art.get("axe")
        b.run_jobs()
        b.art.get("axe")
        self.assertEqual(b.jobs, [])
        b.now[0] += heroart.RETRY_SECONDS - 1
        b.art.get("axe")
        self.assertEqual(b.jobs, [])
        b.now[0] += 2
        b.art.get("axe")
        self.assertEqual(len(b.jobs), 1)
        b.fetch.side_effect = lambda name: png()
        b.run_jobs()
        self.assertIsNotNone(b.art.get("axe"))

    def test_a_download_that_raises_is_a_failure_not_a_crash(self):
        b = Boss(self, lambda name: (_ for _ in ()).throw(RuntimeError("boom")))
        b.art.get("axe")
        b.run_jobs()
        self.assertIsNone(b.art.get("axe"))
        self.assertEqual(b.art._pending, set())

    def test_garbage_from_the_server_is_never_stored(self):
        for junk in (b"<html>", b"\x89PNG\r\n\x1a\nxx", png(fmt="JPEG", mode="RGB", colour=(1, 2, 3)), b""):
            b = Boss(self, lambda name, junk=junk: junk)
            b.art.get("axe")
            b.run_jobs()
            self.assertIsNone(b.art.get("axe"))
            self.assertFalse(b.folder.exists() and any(b.folder.iterdir()))

    def test_download_off_never_fetches_but_still_serves_what_is_here(self):
        b = Boss(self, lambda name: png())
        self.assertIsNone(b.art.get("axe", download_missing=False))
        self.assertEqual(b.jobs, [])
        b.art.get("axe")
        b.run_jobs()
        self.assertIsNotNone(b.art.get("axe", download_missing=False))

    def test_a_damaged_or_oversized_file_in_the_folder_is_replaced(self):
        b = Boss(self, lambda name: png())
        b.folder.mkdir(parents=True)
        (b.folder / "axe.png").write_bytes(b"not a png at all")
        (b.folder / "sven.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * (heroart.MAX_CACHED_BYTES + 10))
        (b.folder / "lina.png").write_bytes(png()[:50])
        for hero in ("axe", "sven", "lina"):
            self.assertIsNone(b.art.get(hero))
        self.assertEqual(len(b.jobs), 3)
        self.assertEqual(sorted(p.name for p in b.folder.iterdir() if p.name != "sven.png"), [])
        b.run_jobs()
        for hero in ("axe", "sven", "lina"):
            self.assertEqual(Image.open(io.BytesIO(b.art.get(hero))).size, heroart.STORED_SIZE)

    def test_a_valid_but_wrong_kind_or_too_big_file_in_the_folder_is_not_served(self):
        import random
        b = Boss(self, lambda name: png())
        b.folder.mkdir(parents=True)
        rng = random.Random(1)
        noise = Image.frombytes("RGBA", (300, 300), bytes(rng.randrange(256) for _ in range(300 * 300 * 4)))
        big = io.BytesIO()
        noise.save(big, format="PNG")
        self.assertGreater(len(big.getvalue()), heroart.MAX_CACHED_BYTES)
        (b.folder / "axe.png").write_bytes(big.getvalue())
        (b.folder / "sven.png").write_bytes(png(fmt="JPEG", mode="RGB", colour=(1, 2, 3)))
        shrunk = b.art.get("axe")            # 1.2.23: a bigger picture put here by hand is made small, not refused
        self.assertIsNotNone(shrunk)
        self.assertLessEqual(len(shrunk), heroart.MAX_CACHED_BYTES)
        self.assertEqual((b.folder / "axe.png").read_bytes(), shrunk)
        self.assertEqual(Image.open(io.BytesIO(shrunk)).size, heroart.STORED_SIZE)
        self.assertIsNone(b.art.get("sven"))   # a JPEG with a .png name is still refused (and fetched again)
        self.assertEqual(len(b.jobs), 1)

    def test_a_folder_that_cannot_be_written_still_serves_the_picture_this_run(self):
        b = Boss(self, lambda name: png())
        b.art.folder = Path(b.dir.name) / "a_file"
        b.art.folder.write_bytes(b"x")  # a file where the folder should be
        b.art.get("axe")
        b.run_jobs()
        self.assertIsNotNone(b.art.get("axe"))

    def test_a_job_that_cannot_start_does_not_stay_pending(self):
        b = Boss(self, lambda name: png())
        b.art._spawn = mock.Mock(side_effect=RuntimeError("no threads"))
        self.assertIsNone(b.art.get("axe"))
        self.assertEqual(b.art._pending, set())

    def test_the_default_worker_is_a_short_lived_thread(self):
        done = threading.Event()
        with tempfile.TemporaryDirectory() as folder:
            art = HeroArt(Path(folder), fetch=lambda name: (done.set(), png())[1])
            art.get("axe")
            self.assertTrue(done.wait(5))
            for _ in range(100):
                if art.get("axe", download_missing=False):
                    break
                threading.Event().wait(0.05)
            self.assertIsNotNone(art.get("axe", download_missing=False))
            self.assertTrue(all(not t.name == "hero-art" or t.daemon for t in threading.enumerate()))

    def test_the_default_fetch_is_looked_up_when_used(self):
        with tempfile.TemporaryDirectory() as folder:
            art = HeroArt(Path(folder), spawn=lambda job: job())
            with mock.patch.object(heroart, "download", return_value=png()) as fake:
                art.get("axe")
            self.assertEqual(fake.call_args.args, ("axe",))
            self.assertIsNotNone(art.get("axe", download_missing=False))


class SpeakerIconTests(unittest.TestCase):
    def setUp(self):
        self.screen = FakeScreen()
        self.screen.strip = strip(2)
        self.cache = mock.Mock()
        self.cache.get.return_value = b"crop"
        self.art = mock.Mock()
        self.art.get.return_value = b"clean"
        self.reader = SpeakerReader(self.cache, FakeOcr("Bob"), screen=self.screen, art=self.art)
        self.cfg = {"show_hero_icons": True, "read_speaker_names": False}

    def icon(self, **kw):
        return self.reader.resolve("42", 2, self.cfg, **kw).icon

    def test_the_clean_picture_is_used_when_gsi_named_the_hero_and_it_is_here(self):
        self.assertEqual(self.icon(hero="axe"), b"clean")
        self.art.get.assert_called_once_with("axe", download_missing=True)
        self.cache.get.assert_not_called()  # the screen is not even looked at

    def test_otherwise_the_top_bar_crop_is_the_icon(self):
        self.art.get.return_value = None  # not downloaded yet
        self.assertEqual(self.icon(hero="axe"), b"crop")
        self.art.get.reset_mock()
        self.assertEqual(self.icon(), b"crop")  # GSI named no hero
        self.art.get.assert_not_called()

    def test_with_the_switch_off_nothing_is_fetched_or_used(self):
        self.cfg["download_hero_art"] = False
        self.assertEqual(self.icon(hero="axe"), b"crop")
        self.art.get.assert_not_called()

    def test_without_icons_there_is_no_picture_at_all(self):
        self.cfg["show_hero_icons"] = False
        self.assertIsNone(self.icon(hero="axe"))
        self.art.get.assert_not_called()

    def test_a_reader_without_art_behaves_as_before(self):
        reader = SpeakerReader(self.cache, FakeOcr("Bob"), screen=self.screen)
        self.assertEqual(reader.resolve("42", 2, self.cfg, hero="axe").icon, b"crop")

    def test_the_hero_and_name_stay_exactly_what_gsi_said(self):
        speaker = self.reader.resolve("42", 2, self.cfg, hero="axe", name="Real")
        self.assertEqual((speaker.hero, speaker.name), ("axe", "Real"))


class WiringAndSafetyTests(unittest.TestCase):
    def test_the_host_is_reviewed_and_only_heroart_names_it(self):
        self.assertIn(HOST, REVIEWED_HOSTS)
        users = [p.name for p in sorted((ROOT / "app").rglob("*.py")) if HOST in p.read_text(encoding="utf-8")]
        self.assertEqual(users, ["heroart.py", "i18n.py"])  # i18n: the settings note tells the user which host
        self.assertEqual(re.findall(r"https?://[^/\"' ]+", (ROOT / "app" / "heroart.py").read_text(encoding="utf-8")),
                         [f"https://{HOST}"])

    def test_the_download_sends_nothing_about_the_user(self):
        text = (ROOT / "app" / "heroart.py").read_text(encoding="utf-8")
        for word in ("cfg", "token", "match_id", "player", "cookies", "auth", "key"):
            self.assertNotRegex(re.sub(r"#.*|\"\"\".*?\"\"\"", "", text, flags=re.S), rf"\b{word}\b", word)

    def test_the_cache_folder_is_the_apps_own_never_the_game_folder(self):
        core = (ROOT / "app" / "core.py").read_text(encoding="utf-8")
        self.assertIn("HeroArt(cfgmod.HERO_ART_DIR)", core)
        self.assertEqual(cfgmod.HERO_ART_DIR, cfgmod.APP_DIR / "hero_art")
        self.assertNotIn("dota_dir", (ROOT / "app" / "heroart.py").read_text(encoding="utf-8"))

    def test_default_and_strings(self):
        self.assertIs(cfgmod.DEFAULTS["download_hero_art"], True)
        for lang in ("en", "es"):
            for key in ("sw_hero_art", "hero_art_note"):
                self.assertTrue(i18n.STRINGS[lang].get(key), (lang, key))


    def test_the_suite_stub_keeps_tests_off_the_network(self):
        # test_engine_phase_a replaces heroart.download for the whole run
        self.assertIsNone(heroart.download("axe"))


if __name__ == "__main__":
    unittest.main()
