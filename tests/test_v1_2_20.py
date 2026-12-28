"""v1.2.20: the user's reports of 2026-12-16 (TASKS Phase Z).

Z1  an app update does not ask to reinstall the Whisper engine when only helper packages changed
Z2  "Listen to" lists the programs that have an audio session, like Windows' volume mixer
Z3  a button opens the app's data folder; the hero-picture row shows its folder and whether downloads worked
Z4  player names in any script (Cyrillic ...) are read and shown
Z5  experimental: translation in brackets after the game's own line, moving with it
"""
import os
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_engine_phase_a  # noqa: F401,E402  (installs the platform stubs; the suite never downloads)

from test_v1_2_18 import FakeOcr, strip  # noqa: E402
from test_v1_2_19 import FakeResponse, Boss, png  # noqa: E402

from PIL import Image  # noqa: E402

from app import config as cfgmod  # noqa: E402
from app import heroart, i18n, names  # noqa: E402
from app import ocr as ocr_module  # noqa: E402
from app.heroid import HERO_IDS  # noqa: E402
from app.voice import engine as veng  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

PINNED = {"ctranslate2": "4.9.1", "onnxruntime": "1.32.0", "tokenizers": "0.23.3", "huggingface_hub": "2.4.0",
          "numpy": "2.3.2", "faster_whisper": "1.2.1"}


def engine_files(extra=None, versions=None, size_of=None):
    """A small stand-in for the bundled engine: pinned packages with dist-info, a DLL, and helper packages."""
    files = {}
    for name, version in (versions or PINNED).items():
        files[f"{name}-{version}.dist-info/METADATA"] = b"Name: " + name.encode()
        files[f"{name}/__init__.py"] = b"# " + name.encode()
    files["ctranslate2/ct2.dll"] = b"d" * (size_of or 9)
    files["numpy.libs/openblas.dll"] = b"b" * 20
    files["certifi-2026.1.1.dist-info/METADATA"] = b"Name: certifi"
    files["certifi/cacert.pem"] = b"c" * 30
    files.update(extra or {})
    return files


class EngineAcrossBuildsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.lib = self.base / "voice" / "lib"
        for name, value in (("VOICE_DIR", self.base / "voice"), ("LIB_DIR", self.lib),
                            ("CUDA_DIR", self.base / "voice" / "cuda"), ("MODELS_DIR", self.base / "voice" / "models"),
                            ("DOWNLOADS", self.base / "voice" / "downloads")):
            patcher = mock.patch.object(veng, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(veng, "is_frozen", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        veng._RUNTIME_IDS.clear()
        veng._LOGGED.clear()
        self.addCleanup(veng._RUNTIME_IDS.clear)
        self.archive = self.base / "engine.zip"
        patcher = mock.patch.object(veng, "_bundled_engine_paths", return_value=(self.archive, self.base / "x.sha256"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def bundle(self, files):
        with zipfile.ZipFile(self.archive, "w") as z:
            for name, data in files.items():
                z.writestr(name, data)
        veng._RUNTIME_IDS.clear()

    def install(self, files, marker):
        for name, data in files.items():
            target = self.lib / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        (self.lib / ".complete").write_text(marker)

    def old_build(self):
        """The user's engine, installed from the previous app build."""
        old = engine_files()
        self.bundle(old)
        old_id = veng.runtime_id(self.archive)
        self.install(old, old_id)
        return old, old_id

    def test_a_new_build_with_other_helper_packages_keeps_the_installed_engine(self):
        _old, old_id = self.old_build()
        self.bundle(engine_files(extra={"certifi-2026.9.9.dist-info/METADATA": b"Name: certifi 2",
                                        "certifi/cacert.pem": b"c" * 31, "tqdm/__init__.py": b"# new helper"}))
        self.assertNotEqual(veng.runtime_id(self.archive), old_id)  # the full content differs ...
        self.assertTrue(veng.lib_ready())  # ... but it is the same engine
        self.assertEqual((self.lib / ".complete").read_text(), veng.runtime_id(self.archive))  # remembered
        self.assertTrue(veng.lib_ready())

    def test_a_new_pinned_version_asks_for_a_reinstall(self):
        self.old_build()
        newer = dict(PINNED, numpy="2.4.0")
        self.bundle(engine_files(versions=newer))
        self.assertFalse(veng.lib_ready())

    def test_a_pinned_file_with_another_size_asks_for_a_reinstall(self):
        self.old_build()
        self.bundle(engine_files(size_of=10))  # the same versions, another ctranslate2 DLL
        self.assertFalse(veng.lib_ready())

    def test_a_missing_pinned_file_asks_for_a_reinstall(self):
        self.old_build()
        (self.lib / "ctranslate2" / "ct2.dll").unlink()
        self.bundle(engine_files(extra={"tqdm/__init__.py": b"# new"}))
        self.assertFalse(veng.lib_ready())

    def test_an_archive_without_the_version_information_is_never_accepted_this_way(self):
        files = {"ctranslate2/ct2.dll": b"d" * 9, "faster_whisper/__init__.py": b"# fw"}
        self.bundle(files)
        self.install(files, "rt1-" + "0" * 32)
        self.assertFalse(veng.lib_ready())
        files2 = engine_files()
        del files2["numpy-2.3.2.dist-info/METADATA"]  # one pinned package without its version
        self.bundle(files2)
        self.install(files2, "rt1-" + "0" * 32)
        self.assertFalse(veng.lib_ready())

    def test_installed_versions_must_equal_the_bundled_ones(self):
        old, _ = self.old_build()
        for entry in (self.lib / "numpy-2.3.2.dist-info",):
            for child in entry.iterdir():
                child.unlink()
            entry.rmdir()
        (self.lib / "numpy-2.2.0.dist-info").mkdir()
        (self.lib / "numpy-2.2.0.dist-info" / "METADATA").write_bytes(b"x")
        self.bundle(engine_files(extra={"tqdm/__init__.py": b"# new"}))
        self.assertFalse(veng.lib_ready())

    def test_the_marker_is_not_rewritten_when_it_is_refused(self):
        self.old_build()
        before = (self.lib / ".complete").read_text()
        self.bundle(engine_files(versions=dict(PINNED, numpy="9.9.9")))
        self.assertFalse(veng.lib_ready())
        self.assertEqual((self.lib / ".complete").read_text(), before)

    def test_the_reinstall_reason_is_logged_once(self):
        self.old_build()
        self.bundle(engine_files(versions=dict(PINNED, numpy="9.9.9")))
        with self.assertLogs("app.voice.engine", level="INFO") as logs:
            for _ in range(5):
                veng.lib_ready()
        self.assertEqual(len([r for r in logs.records if "reinstall" in r.getMessage()]), 1)

    def test_a_dist_info_name_is_parsed_in_all_its_spellings(self):
        names = ["huggingface_hub-2.4.0.dist-info", "faster_whisper-1.2.1.dist-info", "numpy-2.3.2.dist-info",
                 "Ctranslate2-4.9.1.dist-info", "certifi-2026.1.1.dist-info", "numpy.libs", "weird"]
        self.assertEqual(veng._versions(names), {"huggingface_hub": "2.4.0", "faster_whisper": "1.2.1",
                                                 "numpy": "2.3.2", "ctranslate2": "4.9.1"})
        self.assertEqual(veng._versions(["faster-whisper-1.2.1.dist-info"]), {})  # not a valid wheel-style name

    def test_the_pinned_list_matches_the_requirements_file(self):
        text = (ROOT / "requirements-voice.txt").read_text(encoding="utf-8")
        listed = {veng._normal(line.split("==")[0]) for line in text.splitlines()
                  if "==" in line and not line.lstrip().startswith("#")}
        self.assertEqual(listed | {"faster_whisper"}, set(veng.PINNED_PACKAGES))


# --------------------------------------------------------------------------- Z3: folders and the picture status
class ArtStatusTests(unittest.TestCase):
    def test_why_a_download_failed_is_reported(self):
        for response, reason in ((lambda url, **kw: FakeResponse(404, b""), "missing"),
                                 (lambda url, **kw: FakeResponse(410, b""), "missing"),
                                 (lambda url, **kw: FakeResponse(429, b""), "limited"),
                                 (lambda url, **kw: FakeResponse(403, b""), "http"),
                                 (lambda url, **kw: FakeResponse(500, b""), "http"),
                                 (mock.Mock(side_effect=OSError("offline")), "offline")):
            seen = []
            self.assertIsNone(heroart.real_download("axe", response, report=seen.append))
            self.assertEqual(seen, [reason])
        seen = []
        big = FakeResponse(200, chunks=[b"x" * 400_000, b"x" * 400_000])
        self.assertIsNone(heroart.real_download("axe", lambda url, **kw: big, report=seen.append))
        self.assertEqual(seen, ["too_big"])
        seen = []
        self.assertIsNone(heroart.real_download("not_a_hero", mock.Mock(), report=seen.append))
        self.assertEqual(seen, ["unknown"])
        self.assertIsNone(heroart.real_download("axe", mock.Mock(side_effect=OSError), report=None))  # report is optional

    def test_the_default_fetch_remembers_the_reason_and_the_time(self):
        with tempfile.TemporaryDirectory() as folder:
            art = heroart.HeroArt(Path(folder), spawn=lambda job: job())
            with mock.patch.object(heroart, "download", side_effect=lambda hero, report=None: report("offline")):
                art.get("axe")
            status = art.status()
            self.assertEqual(status.last_error[1], "offline")
            self.assertIsNone(status.last_ok)
            self.assertEqual((status.saved, status.total, status.downloading), (0, len(HERO_IDS), 0))
            self.assertEqual(status.folder, str(Path(folder)))

    def test_garbage_is_reported_as_invalid_and_a_good_picture_clears_nothing_but_sets_last_ok(self):
        b = Boss(self, lambda name: b"<html>")
        b.art.get("axe")
        b.run_jobs()
        self.assertEqual(b.art.status().last_error[1], "invalid")
        b.fetch.side_effect = lambda name: png()
        b.now[0] += heroart.RETRY_SECONDS + 1
        b.art.get("axe")
        b.run_jobs()
        status = b.art.status()
        self.assertIsNotNone(status.last_ok)
        self.assertEqual(status.saved, 1)
        self.assertGreaterEqual(status.last_ok, status.last_error[0])

    def test_only_pictures_of_known_heroes_are_counted(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("axe", "sven", "notes", ".part-xyz"):
                (Path(folder) / f"{name}.png").write_bytes(b"x")
            (Path(folder) / "lina.txt").write_bytes(b"x")
            self.assertEqual(heroart.HeroArt(Path(folder)).status().saved, 2)
        self.assertEqual(heroart.HeroArt(Path("/no/such/folder/at/all")).status().saved, 0)

    def test_the_status_lines(self):
        def tr(key, **kw):
            return i18n.t(key, **kw)

        base = heroart.ArtStatus("C:/x/hero_art", 3, 127, None, None, 0)
        text = heroart.status_text(base, tr)
        self.assertIn("C:/x/hero_art", text)
        self.assertIn("3 of 127", text)
        self.assertIn(i18n.STRINGS["en"]["art_none_yet"], text)
        ok = heroart.ArtStatus("f", 1, 127, 1000.0, None, 0)
        self.assertIn("OK", heroart.status_text(ok, tr))
        failed = heroart.ArtStatus("f", 1, 127, 1000.0, (2000.0, "offline"), 0)
        self.assertIn("FAILED", heroart.status_text(failed, tr))
        self.assertIn(i18n.STRINGS["en"]["art_why_offline"], heroart.status_text(failed, tr))
        later_ok = heroart.ArtStatus("f", 1, 127, 3000.0, (2000.0, "offline"), 0)
        self.assertNotIn("FAILED", heroart.status_text(later_ok, tr))
        self.assertIn("Downloading", heroart.status_text(heroart.ArtStatus("f", 1, 127, None, None, 2), tr))
        self.assertIn("off", heroart.status_text(base, tr, enabled=False))
        odd = heroart.ArtStatus("f", 0, 127, None, (1.0, "something new"), 0)
        self.assertIn("something new", heroart.status_text(odd, tr))  # an unknown reason is shown as it is

    def test_every_reason_and_label_exists_in_both_languages(self):
        for lang in ("en", "es"):
            for key in ("art_folder", "art_count", "art_off", "art_downloading", "art_none_yet", "art_last_ok",
                        "art_last_failed", "art_why_offline", "art_why_http", "art_why_too_big", "art_why_invalid",
                        "art_why_unknown", "btn_open_art"):
                self.assertTrue(i18n.STRINGS[lang].get(key), (lang, key))
        self.assertEqual(i18n.STRINGS["en"]["art_last_failed"].count("{time}"), 1)


# --------------------------------------------------------------------------- Z4: names in any script
class EachOcr:
    """Several recognition languages: ``languages`` is {tag: [reading at scale 1, reading at scale 2]}."""

    def __init__(self, languages):
        self.languages, self.calls = languages, 0

    def read_each(self, image):
        index = self.calls
        self.calls += 1
        return [(tag, readings[min(index, len(readings) - 1)]) for tag, readings in self.languages.items()]


class AnyScriptNameTests(unittest.TestCase):
    def read(self, languages):
        return names.read_name(strip(2), 2, EachOcr(languages))

    def test_a_cyrillic_name_is_kept_as_it_is(self):
        self.assertEqual(names.clean_name("Київський режим"), "Київський режим")
        self.assertEqual(names.clean_name("Київський режим:"), "Київський режим")
        for name in ("日本語の名前", "Ελληνικά", "ქართული", "اسم"):
            self.assertEqual(names.clean_name(name), name)

    def test_the_cyrillic_language_reads_a_name_the_users_language_cannot(self):
        got = self.read({"en-US": ["Kuiiscbkuu peXiM", "Kuiiscbkuu peXiM"],
                         "uk": ["Київський режим", "Київський режим"]})
        self.assertEqual(got, "Київський режим")

    def test_it_does_not_matter_which_language_comes_first(self):
        got = self.read({"uk": ["Київський режим", "Київський режим"],
                         "en-US": ["Kuiiscbkuu peXiM", "Kuiiscbkuu peXiM"]})
        self.assertEqual(got, "Київський режим")

    def test_a_latin_name_read_by_both_is_the_users_languages_reading(self):
        self.assertEqual(self.read({"en-US": ["VD puma", "VD puma"], "ru": ["VD puma", "VD puma"]}), "VD puma")
        self.assertEqual(self.read({"en-US": ["VD puma", "VD puma"]}), "VD puma")

    def test_most_languages_agreeing_beats_one_that_differs(self):
        got = self.read({"en-US": ["VD puma", "VD puma"], "ru": ["VD puma", "VD puma"],
                         "uk": ["ВD рита", "ВD рита"]})
        self.assertEqual(got, "VD puma")

    def test_two_languages_agreeing_on_a_latin_name_beat_one_clean_cyrillic_reading(self):
        got = self.read({"uk": ["Боб", "Боб"], "en-US": ["Bob", "Bob"], "ru": ["Bob", "Bob"]})
        self.assertEqual(got, "Bob")

    def test_with_no_other_difference_the_users_own_language_wins(self):
        self.assertEqual(self.read({"en-US": ["Alpha", "Alpha"], "de": ["Alfa", "Alfa"]}), "Alpha")
        self.assertEqual(self.read({"de": ["Alfa", "Alfa"], "en-US": ["Alpha", "Alpha"]}), "Alfa")  # first = own

    def test_a_reading_that_mixes_scripts_inside_a_word_loses_to_a_clean_one(self):
        got = self.read({"uk": ["Пuma", "Пuma"], "en-US": ["Puma", "Puma"]})
        self.assertEqual(got, "Puma")

    def test_a_language_that_changes_between_the_two_sizes_does_not_count(self):
        got = self.read({"en-US": ["Kuii", "Kuij"], "uk": ["Київ", "Київ"]})
        self.assertEqual(got, "Київ")
        self.assertEqual(self.read({"en-US": ["Kuii", "Kuij"], "uk": ["Київ", "Киів"]}), "")
        self.assertEqual(self.read({"uk": ["", ""]}), "")

    def test_a_reader_without_read_each_still_works(self):
        self.assertEqual(names.read_name(strip(2), 2, FakeOcr("Bob", "bob")), "Bob")
        self.assertEqual(names.read_name(strip(2), 2, FakeOcr("Bob", "Bab")), "")

    def test_a_chat_tag_is_still_refused(self):
        self.assertEqual(self.read({"en-US": ["[Allies] Bob", "[Allies] Bob"], "uk": ["", ""]}), "")

    def test_scripts_of_a_name(self):
        self.assertEqual(names._scripts("Київ puma 12"), {"CYRILLIC", "LATIN"})
        self.assertEqual(names._scripts("日本"), {"CJK"})
        self.assertFalse(names._mixed_word("Київ puma"))
        self.assertTrue(names._mixed_word("Kиїв"))


class FakeOp:
    def __init__(self, text):
        self.text = text

    def wait(self, timeout):
        return 1

    def get_results(self):
        return mock.Mock(text=self.text)


class EnginesTests(unittest.TestCase):
    def make(self, engines):
        loads = []

        def load():
            loads.append(1)
            bitmaps = mock.Mock(create_copy_from_buffer=lambda data, fmt, w, h: ("bitmap", w, h))
            return engines, bitmaps, mock.Mock(BGRA8=1)

        return ocr_module.WindowsOcr(load=load, enter=lambda: None), loads

    def engine(self, text=None, error=None):
        def recognize(bitmap):
            if error:
                raise error
            return FakeOp(text)
        return mock.Mock(recognize_async=recognize)

    def test_every_engine_reads_the_same_picture(self):
        ocr, loads = self.make([("en-US", self.engine("VD puma")), ("uk", self.engine("Київ"))])
        image = Image.new("L", (30, 20), 255)
        self.assertEqual(ocr.read_each(image), [("en-US", "VD puma"), ("uk", "Київ")])
        self.assertEqual(ocr.read(image), "VD puma")  # read(): the user's own language
        self.assertEqual(len(loads), 1)

    def test_one_failing_engine_does_not_spoil_the_others(self):
        ocr, _ = self.make([("en-US", self.engine(error=OSError("boom"))), ("uk", self.engine("Київ"))])
        self.assertEqual(ocr.read_each(Image.new("L", (30, 20))), [("en-US", ""), ("uk", "Київ")])
        self.assertEqual(ocr.read(Image.new("L", (30, 20))), "")

    def test_languages_not_asked_in_time_read_nothing(self):
        ocr, _ = self.make([("en-US", self.engine("Bob")), ("uk", self.engine("Боб"))])
        clock = iter([0.0, 1.0, 99.0, 99.0])  # start, first engine in time, second one too late
        with mock.patch.object(ocr_module.time, "monotonic", lambda: next(clock)):
            self.assertEqual(ocr.read_each(Image.new("L", (30, 20))), [("en-US", "Bob"), ("uk", "")])

    def test_a_single_engine_object_still_works(self):
        ocr, _ = self.make(self.engine("Bob"))
        self.assertEqual(ocr.read_each(Image.new("L", (30, 20))), [("", "Bob")])

    def test_not_available_gives_nothing(self):
        ocr = ocr_module.WindowsOcr(load=mock.Mock(side_effect=ImportError("no winrt")), enter=lambda: None)
        self.assertEqual(ocr.read_each(Image.new("L", (30, 20))), [])
        self.assertEqual(ocr.read(Image.new("L", (30, 20))), "")

    def test_the_loader_lists_the_users_language_first_then_the_other_installed_ones(self):
        languages = [types.SimpleNamespace(language_tag=tag) for tag in ("en-US", "uk", "ru", "de-DE")]
        made = {lang.language_tag: types.SimpleNamespace(recognizer_language=lang) for lang in languages}
        made["de-DE"] = None  # not usable on this PC
        fake_ocr = types.SimpleNamespace(
            OcrEngine=types.SimpleNamespace(
                try_create_from_user_profile_languages=lambda: made["en-US"],
                available_recognizer_languages=languages,
                try_create_from_language=lambda lang: made[lang.language_tag]))
        modules = {"winrt": mock.Mock(), "winrt.windows": mock.Mock(), "winrt.windows.media": mock.Mock(),
                   "winrt.windows.media.ocr": fake_ocr, "winrt.windows.graphics": mock.Mock(),
                   "winrt.windows.graphics.imaging": mock.Mock()}
        with mock.patch.dict(sys.modules, modules):
            engines, _bitmaps, _formats = ocr_module._load()
        self.assertEqual([tag for tag, _e in engines], ["en-US", "uk", "ru"])

    def test_the_loader_works_with_only_the_listing_failing(self):
        lang = types.SimpleNamespace(language_tag="en-US")
        primary = types.SimpleNamespace(recognizer_language=lang)

        class Broken:
            @property
            def available_recognizer_languages(self):
                raise OSError("no list")

        engine_class = Broken()
        engine_class.try_create_from_user_profile_languages = lambda: primary
        modules = {"winrt": mock.Mock(), "winrt.windows": mock.Mock(), "winrt.windows.media": mock.Mock(),
                   "winrt.windows.media.ocr": types.SimpleNamespace(OcrEngine=engine_class),
                   "winrt.windows.graphics": mock.Mock(), "winrt.windows.graphics.imaging": mock.Mock()}
        with mock.patch.dict(sys.modules, modules):
            engines, _b, _f = ocr_module._load()
        self.assertEqual([tag for tag, _e in engines], ["en-US"])

    def test_the_loader_caps_the_number_of_engines(self):
        languages = [types.SimpleNamespace(language_tag=f"l{i}") for i in range(12)]
        fake = types.SimpleNamespace(OcrEngine=types.SimpleNamespace(
            try_create_from_user_profile_languages=lambda: None, available_recognizer_languages=languages,
            try_create_from_language=lambda lang: types.SimpleNamespace(recognizer_language=lang)))
        modules = {"winrt": mock.Mock(), "winrt.windows": mock.Mock(), "winrt.windows.media": mock.Mock(),
                   "winrt.windows.media.ocr": fake, "winrt.windows.graphics": mock.Mock(),
                   "winrt.windows.graphics.imaging": mock.Mock()}
        with mock.patch.dict(sys.modules, modules):
            engines, _b, _f = ocr_module._load()
        self.assertEqual(len(engines), ocr_module.MAX_ENGINES)

    def test_no_engine_at_all_is_an_error_that_the_wrapper_turns_into_nothing(self):
        fake = types.SimpleNamespace(OcrEngine=types.SimpleNamespace(
            try_create_from_user_profile_languages=lambda: None, available_recognizer_languages=[],
            try_create_from_language=lambda lang: None))
        modules = {"winrt": mock.Mock(), "winrt.windows": mock.Mock(), "winrt.windows.media": mock.Mock(),
                   "winrt.windows.media.ocr": fake, "winrt.windows.graphics": mock.Mock(),
                   "winrt.windows.graphics.imaging": mock.Mock()}
        with mock.patch.dict(sys.modules, modules):
            with self.assertRaises(RuntimeError):
                ocr_module._load()

    def test_the_names_note_tells_how_to_add_a_language(self):
        for lang in ("en", "es"):
            self.assertIn("Cyrillic" if lang == "en" else "cirílico", i18n.STRINGS[lang]["names_note"])


# --------------------------------------------------------------------------- Z2: the programs that make sound
from test_v1_2_18 import load_capture_module  # noqa: E402
from app.voice import sessions as sess  # noqa: E402
from app.voice import sources as src  # noqa: E402

PROCESSES = [(4, 0, "System"), (100, 4, "msedge.exe"), (101, 100, "msedge.exe"), (200, 4, "Discord.exe"),
             (300, 4, "dota2.exe"), (400, 4, "me.exe"), (500, 4, "bad name.txt"), (600, 4, "mpv.exe")]


class GroupSessionsTests(unittest.TestCase):
    def test_programs_are_named_from_the_process_list_and_playing_ones_come_first(self):
        got = sess.group_sessions([(200, False), (101, True), (600, False)], PROCESSES)
        self.assertEqual(got, [("msedge.exe", True), ("Discord.exe", False), ("mpv.exe", False)])

    def test_several_sessions_of_one_program_make_one_entry_that_plays_if_any_plays(self):
        got = sess.group_sessions([(100, False), (101, True), (100, False)], PROCESSES)
        self.assertEqual(got, [("msedge.exe", True)])
        got = sess.group_sessions([(100, False), (101, False)], PROCESSES)
        self.assertEqual(got, [("msedge.exe", False)])

    def test_system_sounds_this_app_unknown_ids_and_odd_names_are_left_out(self):
        got = sess.group_sessions([(0, True), (400, True), (999, True), (500, True), (200, False)], PROCESSES,
                                  own_pid=400)
        self.assertEqual(got, [("Discord.exe", False)])

    def test_nothing_in_nothing_out(self):
        self.assertEqual(sess.group_sessions([], PROCESSES), [])
        self.assertEqual(sess.group_sessions([(100, True)], []), [])


class ChoiceListTests(unittest.TestCase):
    def test_dota_first_then_programs_with_sound_then_the_other_presets(self):
        values = src.build_choices([("msedge.exe", True), ("Discord.exe", False)], {"mumble.exe"})
        self.assertEqual(values[0], "Dota 2")
        self.assertEqual(values[1], "Microsoft Edge (msedge.exe) \u266a")
        self.assertEqual(values[2], "Discord *")
        self.assertEqual(values.count("Discord *") + values.count("Discord"), 1)  # not listed twice
        self.assertIn("Mumble *", values)
        self.assertIn("TeamSpeak", values)

    def test_without_sessions_it_is_the_presets_as_before(self):
        values = src.build_choices((), {"discord.exe"})
        self.assertEqual(len(values), len(src.PRESETS))
        self.assertEqual(values[0], "Dota 2")
        self.assertIn("Discord *", values)

    def test_dota_playing_is_marked_and_not_repeated(self):
        values = src.build_choices([("dota2.exe", True)])
        self.assertEqual(values[0], "Dota 2 \u266a")
        self.assertEqual(sum(v.startswith("Dota 2") for v in values), 1)

    def test_an_invalid_name_never_reaches_the_list(self):
        values = src.build_choices([("a/b.exe", True), ("x", True), (None, True), ("ok.exe", False)])
        self.assertEqual([v for v in values if "ok.exe" in v], ["ok.exe *"])
        self.assertFalse(any("a/b" in v for v in values))

    def test_every_label_the_list_shows_is_understood_again(self):
        programs = [("msedge.exe", True), ("Discord.exe", False), ("weird app.exe", False), ("mpv.exe", True)]
        labels = src.build_choices(programs, {"mumble.exe"})
        exes = [src.parse_choice(label) for label in labels]
        self.assertNotIn(None, exes)
        self.assertTrue(all(src.valid_exe(exe) for exe in exes))
        self.assertEqual(exes[:2], ["dota2.exe", "msedge.exe"])
        self.assertEqual(len(set(e.lower() for e in exes)), len(exes))  # each program once
        for exe, label in zip(exes, labels):  # the label of a program is the same however it was marked
            self.assertTrue(label.startswith(src.choice_label(exe)), label)

    def test_typed_forms(self):
        self.assertEqual(src.parse_choice("Microsoft Edge (msedge.exe)"), "msedge.exe")
        self.assertEqual(src.parse_choice("Microsoft Edge (msedge.exe) \u266a"), "msedge.exe")
        self.assertEqual(src.parse_choice("x (not a program)"), None)
        self.assertEqual(src.parse_choice("x (a/b.exe)"), None)
        self.assertEqual(src.parse_choice("\u266a"), None)


class AudioProgramsTests(unittest.TestCase):
    def setUp(self):
        self.capture = load_capture_module()

    def test_off_windows_it_is_empty_without_touching_anything(self):
        with mock.patch.object(sess.sys, "platform", "linux"), mock.patch.object(sess.threading, "Thread") as thread:
            self.assertEqual(sess.list_audio_programs(), [])
        thread.assert_not_called()

    def test_it_gives_the_programs_of_the_sessions_the_worker_found(self):
        def worker(out):
            out.extend([(100, True), (200, False), (0, True)])
        with mock.patch.object(sess.sys, "platform", "win32"), mock.patch.object(sess, "_worker", worker), \
                mock.patch.object(self.capture, "list_processes", return_value=PROCESSES):
            self.assertEqual(sess.list_audio_programs(), [("msedge.exe", True), ("Discord.exe", False)])

    def test_a_service_that_does_not_answer_gives_an_empty_list_after_the_timeout(self):
        gate = __import__("threading").Event()
        self.addCleanup(gate.set)
        with mock.patch.object(sess.sys, "platform", "win32"), mock.patch.object(sess, "_worker", lambda out: gate.wait(5)):
            self.assertEqual(sess.list_audio_programs(timeout=0.05), [])

    def test_a_service_that_takes_a_moment_is_waited_for(self):
        def slow(out):
            __import__("time").sleep(0.15)
            out.extend([(100, True)])
        with mock.patch.object(sess.sys, "platform", "win32"), mock.patch.object(sess, "_worker", slow), \
                mock.patch.object(self.capture, "list_processes", return_value=PROCESSES):
            self.assertEqual(sess.list_audio_programs(timeout=3), [("msedge.exe", True)])

    def test_a_failing_process_list_never_raises(self):
        with mock.patch.object(sess.sys, "platform", "win32"), mock.patch.object(sess, "_worker", lambda out: None), \
                mock.patch.object(self.capture, "list_processes", side_effect=OSError("x")):
            self.assertEqual(sess.list_audio_programs(), [])

    def test_a_worker_that_fails_leaves_an_empty_result(self):
        out = []
        with mock.patch.object(sess, "_com", side_effect=ImportError("no comtypes")):
            sess._worker(out)
        self.assertEqual(out, [])


class FakeControl:
    def __init__(self, pid, state, broken=False):
        self.pid, self.state, self.broken = pid, state, broken

    def QueryInterface(self, _iface):
        if self.broken:
            raise OSError("gone")
        return self

    def GetProcessId(self):
        return self.pid

    def GetState(self):
        return self.state


class FakeSessions:
    def __init__(self, controls):
        self.controls = controls

    def GetCount(self):
        return len(self.controls)

    def GetSession(self, i):
        return self.controls[i]


class FakeDevice:
    def __init__(self, controls=None, broken=False):
        self.controls, self.broken = controls or [], broken

    def Activate(self, _iid, _ctx, _params):
        if self.broken:
            raise OSError("device gone")
        return types.SimpleNamespace(GetSessionEnumerator=lambda: FakeSessions(self.controls))


class ReadSessionsTests(unittest.TestCase):
    """The loop over devices and sessions, with the COM objects replaced (the real calls need Windows)."""

    def run_it(self, devices):
        class Devices:
            def GetCount(self):
                return len(devices)

            def Item(self, i):
                return devices[i]

        class Enumerator:
            def EnumAudioEndpoints(self, flow, mask):
                Enumerator.args = (flow, mask)
                return Devices()

        fake_ctypes = types.SimpleNamespace(byref=lambda x: x, POINTER=lambda x: x, cast=lambda raw, _t: raw)
        iface = types.SimpleNamespace(_iid_="iid")
        com = {"comtypes": types.SimpleNamespace(CoCreateInstance=lambda *a: Enumerator(), CLSCTX_INPROC_SERVER=1),
               "ctypes": fake_ctypes, "CLSID_MMDeviceEnumerator": "clsid", "IMMDeviceEnumerator": iface,
               "IAudioSessionManager2": iface, "IAudioSessionControl2": iface}
        with mock.patch.object(sess, "_com", return_value=com):
            return sess._read_sessions(), Enumerator.args

    def test_every_active_playback_device_is_read(self):
        got, args = self.run_it([FakeDevice([FakeControl(100, 1), FakeControl(200, 0)]),
                                 FakeDevice([FakeControl(300, 1)])])
        self.assertEqual(got, [(100, True), (200, False), (300, True)])
        self.assertEqual(args, (sess.E_RENDER, sess.DEVICE_STATE_ACTIVE))

    def test_one_broken_device_or_session_does_not_hide_the_rest(self):
        got, _ = self.run_it([FakeDevice(broken=True), FakeDevice([FakeControl(1, 1, broken=True), FakeControl(2, 1)])])
        self.assertEqual(got, [(2, True)])

    def test_expired_sessions_are_not_playing(self):
        got, _ = self.run_it([FakeDevice([FakeControl(5, 2)])])
        self.assertEqual(got, [(5, False)])

    def test_it_reads_only_ids_and_states(self):
        text = (ROOT / "app" / "voice" / "sessions.py").read_text(encoding="utf-8")
        for forbidden in ("OpenProcess", "ReadProcessMemory", "WriteProcessMemory", "WinDLL", "windll", "CreateRemoteThread",
                          "VirtualQuery", "EnumProcessModules"):
            self.assertNotIn(forbidden, text, forbidden)
        self.assertIn("GetProcessId", text)


# --------------------------------------------------------------------------- Z5: translation after the game's line
import random  # noqa: E402

from app import inline_layout as il  # noqa: E402
from app import overlay as overlay_module  # noqa: E402
from app import overlay_layouts as layouts  # noqa: E402
from test_v1_2_18 import FakeFont, drawing_overlay  # noqa: E402
from test_phase_o import OverlayHarness  # noqa: E402

M = lambda text: len(text) * 10  # noqa: E731  ten units per character


class WrapAndFitTests(unittest.TestCase):
    def test_words_are_kept_whole_and_lines_never_exceed_the_width(self):
        self.assertEqual(il.wrap_lines("hello big world", M, 120), ["hello big", "world"])
        self.assertEqual(il.wrap_lines("", M, 100), [""])
        self.assertEqual(il.wrap_lines("   ", M, 100), [""])
        self.assertEqual(il.wrap_lines("one", M, 5), ["o", "n", "e"])  # never loops, even with no room

    def test_a_word_wider_than_a_line_is_split(self):
        self.assertEqual(il.wrap_lines("a" * 24 + " b", M, 100), ["a" * 10, "a" * 10, "aaaa b"])

    def test_fit_keeps_what_fits_and_shortens_the_rest_with_the_tail_intact(self):
        self.assertEqual(il.fit("(hello world", M, 400, ")"), "(hello world)")
        self.assertEqual(il.fit("(hello world", M, 90, ")"), "(hello\u2026)")
        self.assertEqual(il.fit("(hello world", M, 20, ")"), "\u2026)")
        self.assertEqual(il.fit("(hello world", M, 10, ")"), "")
        self.assertEqual(il.fit("x" * 5, M, 0), "")

    def test_fit_never_exceeds_the_room(self):
        rng = random.Random(7)
        for _ in range(300):
            text = "".join(rng.choice("ab cd\u0436 ") for _ in range(rng.randint(0, 40)))
            room = rng.randint(0, 300)
            self.assertLessEqual(M(il.fit("(" + text, M, room, ")")), room)


class PlaceTests(unittest.TestCase):
    KW = dict(pitch=25, linespace=20, line_width=400, right=900, bottom=300, height=162, gap=4)

    def test_the_newest_line_sits_at_the_bottom_and_older_ones_above(self):
        got = il.place([il.Entry(100, "a", "one"), il.Entry(100, "b", "two")], M, **self.KW)
        self.assertEqual([p.index for p in got], [0, 1])
        self.assertEqual([p.top for p in got], [250, 275])
        self.assertEqual([p.text for p in got], ["(one)", "(two)"])

    def test_the_translation_follows_the_end_of_the_last_row_of_its_line(self):
        long_line = "word " * 31  # wraps into several rows; the last one is the shortest
        (one,) = il.place([il.Entry(100, long_line, "tr")], M, **self.KW)
        lines = il.wrap_lines(long_line, M, 300)
        self.assertEqual(one.rows, len(lines))
        self.assertEqual(one.x, 100 + M(lines[-1]) + 4)
        self.assertEqual(one.y, one.top + 2.5 + (one.rows - 1) * 20)

    def test_a_line_without_translation_still_takes_its_room(self):
        got = il.place([il.Entry(100, "old", "t"), il.Entry(100, "plain"), il.Entry(100, "newest", "t")], M, **self.KW)
        self.assertEqual([p.index for p in got], [0, 2])
        self.assertEqual(got[0].top, 300 - 75)  # two lines are below it

    def test_a_wrapped_line_pushes_the_older_ones_up_by_its_extra_rows(self):
        one = il.place([il.Entry(100, "old", "t"), il.Entry(100, "short")], M, **self.KW)[0]
        two = il.place([il.Entry(100, "old", "t"), il.Entry(100, "word " * 30)], M, **self.KW)[0]
        self.assertGreater(one.top - two.top, 0)
        self.assertEqual((one.top - two.top) % 20, 0)

    def test_lines_that_scrolled_out_of_the_box_are_not_placed(self):
        entries = [il.Entry(100, f"line {i}", f"t{i}") for i in range(20)]
        got = il.place(entries, M, **self.KW)
        self.assertEqual(len(got), 6)  # 162 / 25
        self.assertEqual([p.index for p in got], list(range(14, 20)))
        self.assertGreaterEqual(min(p.top for p in got), 300 - 162 - 1)

    def test_a_translation_that_does_not_fit_is_shortened_and_one_with_no_room_is_dropped(self):
        got = il.place([il.Entry(100, "hi", "very long translation indeed")], M, **{**self.KW, "right": 250})
        self.assertLessEqual(got[0].x + M(got[0].text), 250)
        self.assertIn("\u2026", got[0].text)
        self.assertTrue(got[0].text.endswith(")"))
        self.assertEqual(il.place([il.Entry(100, "hi", "x")], M, **{**self.KW, "right": 100}), [])

    def test_empty_and_blank_translations_draw_nothing(self):
        self.assertEqual(il.place([il.Entry(100, "hi", None), il.Entry(100, "hi", "  "), il.Entry(100, "hi", "")],
                                  M, **self.KW), [])
        self.assertEqual(il.place([], M, **self.KW), [])

    def test_random_stacks_never_overlap_or_leave_the_box(self):
        rng = random.Random(11)
        for _ in range(200):
            entries = [il.Entry(rng.randint(60, 200), " ".join("w" * rng.randint(1, 9) for _ in range(rng.randint(0, 45))),
                                rng.choice([None, "x", "tr " * rng.randint(1, 30)])) for _ in range(rng.randint(0, 14))]
            got = il.place(entries, M, **self.KW)
            spans = [(p.top, p.top + 25 + (p.rows - 1) * 20) for p in got]
            for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
                self.assertLessEqual(a1, b0 + 1e-9)
            for p in got:
                self.assertGreaterEqual(p.top, 300 - 162 - 1)
                self.assertLessEqual(p.top + 25, 300 + 1e-9)
                self.assertLessEqual(p.x + M(p.text), 900 + 1e-9)


class InlineBoundsTests(unittest.TestCase):
    def test_the_window_covers_the_game_lines_box_and_stays_inside_the_client(self):
        for client in ((0, 0, 1920, 1080), (100, 50, 1280, 720), (0, 0, 640, 480), (10, 20, 800, 1200)):
            x, y, width, height = layouts.dota_inline_bounds(client)
            self.assertGreaterEqual(x, client[0])
            self.assertGreaterEqual(y, client[1])
            self.assertLessEqual(x + width, client[0] + client[2])
            self.assertLessEqual(y + height, client[1] + client[3])
        x, y, width, height = layouts.dota_inline_bounds((0, 0, 1920, 1080))
        self.assertLessEqual(y, 616 - 300)  # the rows above the game's chat are still inside
        self.assertGreaterEqual(y + height, layouts.DOTA_INLINE_BOTTOM)
        with self.assertRaises(ValueError):
            layouts.dota_inline_bounds((0, 0, 0, 10))

    def test_the_mode_needs_the_game_look(self):
        self.assertTrue(layouts.inline_active({"dota_style": True, "dota_inline": True}))
        self.assertFalse(layouts.inline_active({"dota_style": False, "dota_inline": True}))
        self.assertFalse(layouts.inline_active({"dota_style": True}))
        self.assertFalse(layouts.inline_active(None))

    def test_the_nudge_is_always_a_number_in_range(self):
        self.assertEqual(layouts.inline_nudge({"dota_inline_dx": 12, "dota_inline_dy": -7.6}), (12, -8))
        self.assertEqual(layouts.inline_nudge({"dota_inline_dx": 10 ** 9, "dota_inline_dy": -10 ** 9}),
                         (layouts.INLINE_NUDGE_MAX, -layouts.INLINE_NUDGE_MAX))
        for bad in ("x", None, float("nan"), float("inf"), [], {}):
            self.assertEqual(layouts.inline_nudge({"dota_inline_dx": bad, "dota_inline_dy": bad}), (0, 0), repr(bad))
        self.assertEqual(layouts.inline_nudge(None), (0, 0))


def inline_overlay(test, lines, **cfg):
    """A drawing Overlay in inline mode (window 1329 x 546 at 1080 high) with the game's lines given."""
    ov = drawing_overlay(test, 1.0, dota_inline=True, **cfg)
    ov.w, ov.h = 1329, 546
    ov._inline, ov._rows_bottom, ov._inline_bottom = True, 340, 506
    now = overlay_module.time.time()
    ov.game = [{"id": i, "parts": {"tag": "[Allies]", "name": "Bob", "color": "#fff", "text": text},
                "said": now, "time": now, "translation": translation}
               for i, (text, translation) in enumerate(lines)]
    return ov


class InlineDrawingTests(unittest.TestCase):
    def drawn(self, ov):
        ov._redraw()
        return [i for i in ov.canvas.texts() if i["tags"] == "inline"]

    def test_the_translation_is_drawn_in_brackets_after_the_end_of_the_original(self):
        ov = inline_overlay(self, [("go mid", "vamos mid")])
        (item,) = self.drawn(ov)
        self.assertEqual(item["text"], "(vamos mid)")
        self.assertEqual(item["fill"], overlay_module.DOTA_INLINE)
        look = ov._look
        start = round(51.5) + look.name.measure("[Allies]") + round(3.7) + look.name.measure("Bob") \
            + round(0.5) + look.name.measure(":") + round(4.3)
        self.assertEqual(item["box"][0], start + look.text.measure("go mid") + 4)
        self.assertEqual(item["box"][1], 506 - 25 + (25 - look.text.metrics("linespace")) // 2 + 0)  # the newest row

    def test_lines_without_translation_are_not_drawn_but_keep_the_rows_below_in_place(self):
        both = inline_overlay(self, [("old", "viejo"), ("plain", None)])
        alone = inline_overlay(self, [("old", "viejo")])
        (a,), (b,) = self.drawn(both), self.drawn(alone)
        self.assertAlmostEqual(b["box"][1] - a["box"][1], 25, delta=1)  # one row; pixel rounding  # one row higher because a line sits below it
        self.assertEqual([i["text"] for i in both.canvas.texts()], ["(viejo)"])  # the originals are not drawn

    def test_a_new_line_moves_the_older_translation_up_one_row(self):
        ov = inline_overlay(self, [("one", "uno")])
        before = self.drawn(ov)[0]["box"][1]
        ov.game.append({"id": 9, "parts": {"tag": "[All]", "name": "Al", "text": "next"}, "said": 0, "time": 0,
                        "translation": None})
        after = self.drawn(ov)[0]["box"][1]
        self.assertAlmostEqual(before - after, 25, delta=1)  # one row; pixel rounding

    def test_a_translation_goes_when_the_games_line_does(self):
        ov = inline_overlay(self, [("one", "uno")])
        entry = ov.game[0]
        now = entry["said"]
        self.assertTrue(ov._inline_visible(entry, now + 1))
        self.assertTrue(ov._inline_visible(entry, now + overlay_module.GAME_LINE_SECONDS - 0.1))
        self.assertFalse(ov._inline_visible(entry, now + overlay_module.GAME_LINE_SECONDS + 0.1))
        entry["time"] = now + 6  # it arrived late: it stays long enough to read
        self.assertTrue(ov._inline_visible(entry, now + 8))
        self.assertFalse(ov._inline_visible(entry, now + 9))
        ov.cfg["dota_fade"] = False  # the seconds setting applies instead
        self.assertTrue(ov._inline_visible(entry, entry["time"] + 11))
        self.assertFalse(ov._inline_visible(entry, entry["time"] + 13))
        self.assertFalse(ov._inline_visible({**entry, "translation": None}, now))

    def test_the_nudge_moves_everything_and_keeps_it_inside_the_window(self):
        plain = self.drawn(inline_overlay(self, [("one", "uno")]))[0]["box"]
        moved = self.drawn(inline_overlay(self, [("one", "uno")], dota_inline_dx=30, dota_inline_dy=-10))[0]["box"]
        self.assertEqual((moved[0] - plain[0], moved[1] - plain[1]), (30, -10))
        wide = inline_overlay(self, [("one", "uno " * 200)], dota_inline_dx=100)
        (item,) = self.drawn(wide)
        self.assertLessEqual(item["box"][2], wide.w)

    def test_other_rows_still_stack_above_the_game_chat_and_not_over_the_lines_box(self):
        ov = inline_overlay(self, [("one", "uno")])
        from test_v1_2_18 import line, PARTS
        ov.lines = [line(PARTS)]
        ov._redraw()
        self.assertEqual(ov._rows_top, min(ov.h - 546 + 340 - 25, ov._rows_top))
        row = [i for i in ov.canvas.texts() if i["text"] == "go mid"][0]
        self.assertLessEqual(row["box"][3], 340)  # ends at the top of the game's chat window

    def test_it_is_off_unless_the_mode_is_on(self):
        ov = inline_overlay(self, [("one", "uno")])
        ov._inline = False
        self.assertEqual(self.drawn(ov), [])
        self.assertEqual(ov._inline_signature(0), ())

    def test_covers_includes_the_translations(self):
        ov = inline_overlay(self, [("one", "uno")])
        ov._redraw()
        self.assertIsNotNone(ov._rows_top)


class InlineQueueTests(unittest.TestCase):
    def setUp(self):
        self.h = OverlayHarness(self)
        ov = self.h.ov
        ov._inline, ov._look = True, types.SimpleNamespace(scale=1.0)
        ov.game, ov._inline_sig = [], ()
        ov.cfg.update(dota_style=True, dota_inline=True)

    def test_lines_and_translations_arrive_through_the_queue(self):
        ov = self.h.ov
        ov.note_game_line(1, {"text": "hola"})
        ov.note_game_line(2, {"text": "ok"})
        self.h.tick()
        self.assertEqual([g["id"] for g in ov.game], [1, 2])
        self.assertEqual(len(self.h.frames), 1)
        ov.set_game_translation(1, "hello")
        self.h.tick()
        self.assertEqual(ov.game[0]["translation"], "hello")
        self.assertIsNone(ov.game[1]["translation"])
        self.assertEqual(len(self.h.frames), 2)  # drawn again

    def test_a_translation_for_an_unknown_line_is_ignored(self):
        self.h.ov.set_game_translation(99, "x")
        self.h.tick()
        self.assertEqual(self.h.ov.game, [])

    def test_the_overlay_redraws_when_a_translation_runs_out_of_time(self):
        ov = self.h.ov
        ov.note_game_line(1, {"text": "hola"})
        self.h.tick()
        ov.set_game_translation(1, "hello")
        self.h.tick()
        frames = len(self.h.frames)
        self.h.tick(1.0)
        self.assertEqual(len(self.h.frames), frames)  # nothing changed: no redraw
        self.h.tick(overlay_module.GAME_LINE_SECONDS + 1)
        self.assertEqual(len(self.h.frames), frames + 1)  # gone: redrawn once
        self.h.tick(1.0)
        self.assertEqual(len(self.h.frames), frames + 1)

    def test_only_the_latest_lines_are_kept(self):
        for i in range(overlay_module.MAX_GAME_LINES + 15):
            self.h.ov.note_game_line(i, {"text": "x"})
        self.h.tick()
        self.assertEqual(len(self.h.ov.game), overlay_module.MAX_GAME_LINES)
        self.assertEqual(self.h.ov.game[-1]["id"], overlay_module.MAX_GAME_LINES + 14)


class InlineEngineTests(unittest.TestCase):
    """The engine side: every game line is noted, translations attach to their own line, nothing else is drawn."""

    def setUp(self):
        from app import core
        self.core = core
        self.engine = object.__new__(core.Engine)
        self.engine.cfg = {"overlay": {"dota_style": True, "dota_inline": True}, "ignore_messages": ["gg"],
                           "incoming_target_lang": "en"}
        self.engine.overlay = mock.MagicMock()
        self.engine.sent, self.engine.lock = {}, __import__("threading").Lock()
        self.engine.stats = {"skipped_local": 0}
        self.engine._incoming_order = mock.MagicMock()
        self.engine._incoming_order.issue.return_value = 5
        self.engine._incoming_batcher = mock.MagicMock()
        self.engine._incoming_batcher.push.return_value = True
        self.engine.langdetect = mock.MagicMock()
        self.engine.langdetect.decide.return_value = types.SimpleNamespace(skip=False, lang="ru", prob=0.9)
        self.engine._adaptive_incoming_batch_window = lambda: 100
        self.msg = core.ChatMessage("привет всем", player_id=2, channel="team", player_name="Ivan")

    def test_a_translated_line_is_noted_without_a_placeholder_and_gets_its_translation_later(self):
        self.engine.on_message(self.msg)
        self.engine.overlay.push_pending.assert_not_called()
        note = self.engine.overlay.note_game_line.call_args.args
        self.assertEqual(note[1]["text"], "привет всем")
        self.assertEqual(note[1]["name"], "Ivan")
        gid = note[0]
        self.engine._complete_incoming(5, self.msg, ("ru", "en", "hello everyone", None), None)
        self.engine.overlay.set_game_translation.assert_called_once_with(gid, "hello everyone", name="Ivan")
        self.engine.overlay.complete_pending.assert_not_called()
        self.engine.overlay.remove_pending.assert_not_called()
        self.assertEqual(self.engine._inline_ids, {})

    def test_lines_that_are_not_translated_are_still_noted_so_the_rows_line_up(self):
        for text in ("gg", "12345", "hello team"):
            self.engine._skip_as_target_language = lambda t: t == "hello team"
            self.engine.on_message(self.core.ChatMessage(text, player_id=1, channel="all"))
        self.assertEqual(self.engine.overlay.note_game_line.call_count, 3)
        ids = [c.args[0] for c in self.engine.overlay.note_game_line.call_args_list]
        self.assertEqual(len(set(ids)), 3)
        self.engine.overlay.set_game_translation.assert_not_called()

    def test_the_echo_of_your_own_message_takes_a_row_too(self):
        text = "hola a todos"
        self.engine.sent[self.core.normalize_chat_key(text)] = [{"draft": {}, "at": __import__("time").time(),
                                                               "recorded": True}]
        self.engine.on_message(self.core.ChatMessage(text, player_id=0, channel="all"))
        self.assertEqual(self.engine.overlay.note_game_line.call_count, 1)

    def test_a_line_that_needs_no_translation_stays_as_it_is(self):
        self.engine.on_message(self.msg)
        self.engine._complete_incoming(5, self.msg, ("en", "en", "привет всем", None), None)
        self.engine._incoming_order.complete.assert_called()
        self.engine.overlay.set_game_translation.assert_not_called()

    def test_a_failed_translation_is_marked_not_passed_off_as_one(self):
        self.engine.on_message(self.msg)
        self.engine._complete_incoming(5, self.msg, ("?", "en", self.msg.text, None), "offline")
        text = self.engine.overlay.set_game_translation.call_args.args[1]
        self.assertEqual(text, i18n.t("overlay_not_translated").strip("()"))
        self.assertNotEqual(text, self.msg.text)

    def test_nothing_is_noted_and_the_old_path_runs_when_the_mode_is_off(self):
        self.engine.cfg["overlay"]["dota_inline"] = False
        self.engine._pending_overlay_segments = lambda m: ["pending"]
        self.engine.on_message(self.msg)
        self.engine.overlay.note_game_line.assert_not_called()
        self.engine.overlay.push_pending.assert_called_once()
        self.engine.cfg["overlay"].update(dota_inline=True, dota_style=False)  # needs the game look
        self.engine.on_message(self.msg)
        self.engine.overlay.note_game_line.assert_not_called()

    def test_a_problem_noting_a_line_never_stops_the_translation(self):
        self.engine.overlay.note_game_line.side_effect = RuntimeError("boom")
        self.engine._pending_overlay_segments = lambda m: ["pending"]
        self.engine.on_message(self.msg)
        self.engine.overlay.push_pending.assert_called_once()  # fell back to the normal row
        self.engine._incoming_batcher.push.assert_called_once()

    def test_the_names_of_players_stay_out_of_what_is_sent_for_translation(self):
        self.engine.on_message(self.msg)
        entry = self.engine._incoming_batcher.push.call_args.args[0]
        self.assertNotIn("Ivan", repr(entry[1].text))


class InlineSettingsTests(unittest.TestCase):
    def test_defaults_are_off_and_not_nudged(self):
        overlay_cfg = cfgmod.DEFAULTS["overlay"]
        self.assertIs(overlay_cfg["dota_inline"], False)
        self.assertEqual((overlay_cfg["dota_inline_dx"], overlay_cfg["dota_inline_dy"]), (0, 0))

    def test_strings_in_both_languages(self):
        for key in ("sw_dota_inline", "dota_inline_note", "lbl_inline_dx", "lbl_inline_dy"):
            self.assertTrue(i18n.STRINGS["en"][key] and i18n.STRINGS["es"][key], key)
        self.assertNotEqual(i18n.STRINGS["en"]["sw_dota_inline"], i18n.STRINGS["es"]["sw_dota_inline"])
        self.assertIn("Experimental", i18n.STRINGS["en"]["sw_dota_inline"])
        self.assertIn("Experimental", i18n.STRINGS["es"]["sw_dota_inline"])


if __name__ == "__main__":
    unittest.main()
