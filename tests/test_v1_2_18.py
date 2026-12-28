"""v1.2.18: the game-like overlay look, and who is speaking.

L1  hero pictures read from the user's own Dota files and recognised in the chat line / top bar
L2  the speaker's name read from the coloured name in the chat line (only when sure)
L3  the overlay drawn like the game's chat: typeface, place, layout, fading with the game's line
L4  the engine fills in hero and name for display only (never translated, never saved)
"""
import io
import json
import os
import random
import struct
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_engine_phase_a import bare_engine  # noqa: E402  (installs the platform stubs these modules need)
from test_phase_c import make_engine, say, wait_for  # noqa: E402
from test_phase_o import FINAL, SEGS, OverlayHarness  # noqa: E402

from PIL import Image, ImageDraw  # noqa: E402

from app import config as cfgmod  # noqa: E402
from app import core, heroid, i18n, names, portraits  # noqa: E402
from app import ocr as ocr_module  # noqa: E402
from app import overlay as overlay_module  # noqa: E402
from app.gsi import SLOT_COLORS, ChatMessage  # noqa: E402
from app.heroid import base_hero, hero_display  # noqa: E402
from app.overlay import GRAY, Overlay, Row  # noqa: E402
from app.overlay_layouts import dota_bounds  # noqa: E402
from app.speakers import MAX_NAME_TRIES, UNKNOWN_MATCH_SECONDS, SpeakerReader  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def rgb(colour: str) -> tuple[int, int, int]:
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


class TempDir(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)


# --------------------------------------------------------------------------- L1
class HeroNameTests(unittest.TestCase):
    def test_persona_and_event_variants_count_as_the_hero(self):
        for variant, hero in (("pudge", "pudge"), ("pudge_persona1", "pudge"), ("npc_dota_hero_axe", "axe"),
                              ("antimage_female", "antimage"), ("dragon_knight_persona1", "dragon_knight"),
                              ("brandnew_persona2", "brandnew"), ("", "")):
            self.assertEqual(base_hero(variant), hero, variant)

    def test_display_names(self):
        self.assertEqual(hero_display("nevermore"), "Shadow Fiend")
        self.assertEqual(hero_display("queenofpain"), "Queen of Pain")
        self.assertEqual(hero_display("keeper_of_the_light"), "Keeper of the Light")
        self.assertEqual(hero_display("npc_dota_hero_crystal_maiden"), "Crystal Maiden")
        self.assertEqual(hero_display("some_new_hero"), "Some New Hero")
        self.assertEqual(hero_display(""), "")

    def test_the_list_matches_the_heroes_the_glossary_knows(self):
        glossary = json.loads((ROOT / "app" / "glossary.json").read_text(encoding="utf-8"))
        known = set(glossary["latin"].values())
        shown = {hero_display(hero) for hero in heroid.HERO_IDS}
        self.assertEqual(shown - known, {"Muerta"})  # left out of the glossary on purpose (a Spanish word)
        self.assertEqual(len(shown), len(heroid.HERO_IDS))


HEROES = ("axe", "lina", "pudge", "sven", "tiny", "zuus")


# --------------------------------------------------------------------------- L2
def strip(player_id: int, name_at=(70, 130), extra=()) -> Image.Image:
    """A picture like the newest chat line: white tag, coloured name, white message."""
    image = Image.new("RGB", (330, 24), (30, 34, 40))
    draw = ImageDraw.Draw(image)
    draw.rectangle((6, 6, 60, 17), fill=(251, 230, 185))
    colour = rgb(SLOT_COLORS[player_id][1])
    for x in range(name_at[0], name_at[1], 7):  # "letters"
        draw.rectangle((x, 6, x + 4, 17), fill=colour)
    draw.rectangle((name_at[1] + 8, 6, 320, 17), fill=(250, 234, 201))
    for box, slot in extra:
        draw.rectangle(box, fill=rgb(SLOT_COLORS[slot][1]))
    return image


class FakeOcr:
    def __init__(self, *answers):
        self.answers, self.seen = list(answers), []

    def read(self, image):
        self.seen.append(image)
        return self.answers[min(len(self.seen) - 1, len(self.answers) - 1)]


class NameReadingTests(unittest.TestCase):
    def test_each_player_colour_is_recognised_and_greys_are_not(self):
        for slot, (_key, colour) in enumerate(SLOT_COLORS):
            self.assertEqual(names.pixel_slot(*rgb(colour)), slot)
        for colour in ((250, 250, 250), (0, 0, 0), (120, 118, 122)):
            self.assertIsNone(names.pixel_slot(*colour))

    def test_the_line_belongs_to_the_player_whose_colour_leads(self):
        for player in range(10):
            counts = names.colour_counts(strip(player))
            self.assertTrue(names.belongs_to(counts, player), (player, counts))
            self.assertFalse(names.belongs_to(counts, (player + 1) % 10))
        self.assertFalse(names.belongs_to([0] * 10, 0))
        self.assertFalse(names.belongs_to([50] * 10, 11))

    def test_counts_are_comparable_at_other_window_sizes(self):
        big = strip(0).resize((660, 48), Image.NEAREST)
        small, scaled = names.colour_counts(strip(0))[0], names.colour_counts(big, 2.0)[0]
        self.assertAlmostEqual(scaled, small, delta=small * 0.2)

    def test_only_the_name_is_cut_out(self):
        image = strip(0, extra=[((2, 2, 3, 3), 0), ((250, 6, 254, 17), 0)])  # a speck, and something far right
        mask = names.name_mask(image, 0)
        self.assertEqual(mask.mode, "L")
        self.assertTrue(55 <= mask.width <= 64, mask.width)
        self.assertEqual(mask.getpixel((1, 1)), 0)
        self.assertIsNone(names.name_mask(image, 5))
        self.assertIsNone(names.name_mask(image, 12))

    def test_a_name_is_accepted_only_when_two_readings_agree(self):
        self.assertEqual(names.read_name(strip(0), 0, FakeOcr("Puck Fan", "puck fan")), "Puck Fan")
        self.assertEqual(names.read_name(strip(0), 0, FakeOcr("Puck Fan:", "Puck  Fan")), "Puck Fan")
        self.assertEqual(names.read_name(strip(0), 0, FakeOcr("Puck Fan", "Fuck Pan")), "")
        self.assertEqual(names.read_name(strip(0), 0, FakeOcr("", "")), "")
        ocr = FakeOcr("x")
        self.assertEqual(names.read_name(strip(0), 3, ocr), "")
        self.assertEqual(ocr.seen, [])  # no name of that colour: nothing is read

    def test_what_is_not_a_name(self):
        for bad in ("", "a", "x" * 40, "[All] someone", "[allies] x", "..--..", None):
            self.assertEqual(names.clean_name(bad), "", repr(bad))
        self.assertEqual(names.clean_name("  Иван\n Петров: "), "Иван Петров")


class FakeOperation:
    def __init__(self, text, status=1):
        self.text, self.status = text, status

    def wait(self, _timeout):
        return self.status

    def get_results(self):
        return types.SimpleNamespace(text=self.text)


class OcrTests(unittest.TestCase):
    def make(self, operation=None, error=None):
        self.loads, self.entered = [], []

        def load():
            self.loads.append(1)
            if error:
                raise error
            engine = types.SimpleNamespace(recognize_async=lambda bitmap: operation)
            bitmaps = types.SimpleNamespace(create_copy_from_buffer=lambda data, fmt, w, h: (len(data), w, h))
            return engine, bitmaps, types.SimpleNamespace(BGRA8=1)

        return ocr_module.WindowsOcr(load=load, enter=lambda: self.entered.append(threading.get_ident()))

    def test_reads_text_and_loads_once(self):
        ocr = self.make(FakeOperation("Bob"))
        image = Image.new("L", (30, 20), 255)
        self.assertEqual((ocr.read(image), ocr.read(image)), ("Bob", "Bob"))
        self.assertEqual((len(self.loads), len(self.entered)), (1, 1))
        other = threading.Thread(target=ocr.read, args=(image,))
        other.start()
        other.join(5)
        self.assertEqual((len(self.loads), len(self.entered)), (1, 2))  # each thread joins COM itself

    def test_missing_packages_are_reported_once_and_never_raise(self):
        ocr = self.make(error=ImportError("no winrt"))
        with self.assertLogs("app.ocr", "WARNING") as logs:
            self.assertEqual(ocr.read(Image.new("L", (30, 20))), "")
        self.assertEqual(ocr.read(Image.new("L", (30, 20))), "")
        self.assertEqual((len(self.loads), len(logs.output)), (1, 1))

    def test_unfinished_or_failing_recognition_is_empty(self):
        self.assertEqual(self.make(FakeOperation("late", status=0)).read(Image.new("L", (30, 20))), "")
        broken = FakeOperation("x")
        broken.get_results = mock.Mock(side_effect=OSError("boom"))
        self.assertEqual(self.make(broken).read(Image.new("L", (30, 20))), "")

    def test_installed_never_raises(self):
        self.assertIn(ocr_module.installed(), (True, False))
        with mock.patch.object(ocr_module.importlib.util, "find_spec", side_effect=ImportError):
            self.assertFalse(ocr_module.installed())


class CaptureGeometryTests(unittest.TestCase):
    CLIENT = (0, 0, 1920, 1080)

    def test_name_strip_at_1080p(self):
        left, top, right, bottom = portraits.name_strip_box(self.CLIENT)
        self.assertEqual((left, top, bottom - top), (637.5, 735.75, 24.0))
        self.assertEqual(right - left, portraits.NAME_STRIP_WIDTH)

    def test_name_strip_scales_with_height_and_follows_the_window(self):
        base = portraits.name_strip_box(self.CLIENT)
        moved = portraits.name_strip_box((100, 50, 2560, 1440))
        s = 1440 / 1080
        self.assertAlmostEqual(moved[0], 100 + 1280 + (base[0] - 960) * s)
        self.assertAlmostEqual(moved[1], 50 + base[1] * s)

    def test_grab_reports_where_the_box_is_and_survives_a_failure(self):
        with mock.patch.object(portraits.ImageGrab, "grab",
                               side_effect=lambda area, all_screens: Image.new("RGBA", (area[2] - area[0],
                                                                                        area[3] - area[1]))) as grab:
            picture, inside = portraits.grab((100.5, 200.25, 140.5, 224.25), 8)
        self.assertEqual(grab.call_args[0][0], (92, 192, 150, 234))
        self.assertEqual((picture.mode, inside), ("RGB", (8.5, 8.25, 48.5, 32.25)))
        with mock.patch.object(portraits.ImageGrab, "grab", side_effect=OSError):
            self.assertIsNone(portraits.grab((0, 0, 10, 10)))

    def test_only_a_usable_dota_window_in_front_is_looked_at(self):
        for hwnd, client, expected in ((None, None, None), (5, (0, 0, 1920, 1080), (0, 0, 1920, 1080)),
                                       (5, (0, 0, 320, 200), None), (5, None, None)):
            with mock.patch.object(portraits, "_dota_hwnd", return_value=hwnd) as find, \
                    mock.patch.object(portraits, "_client_rect", return_value=client):
                self.assertEqual(portraits.foreground_client(), expected)
            find.assert_called_once_with(require_foreground=True)


class FakeScreen:
    def __init__(self, client=(0, 0, 1920, 1080)):
        self.client, self.strip, self.grabs = client, None, []
        self.portrait = Image.new("RGB", (40, 24))     # flat: nothing that looks like a portrait

    def foreground_client(self):
        return self.client

    def name_strip_box(self, _client):
        return "strip"

    def chat_portrait_box(self, _client):
        return "portrait"

    def grab_chat_line(self, client):
        self.grabs.append("line")
        return self.portrait, self.strip

    def looks_like_a_picture(self, img):
        return portraits.looks_like_a_picture(img)

    def grab(self, box, slack=0):
        self.grabs.append(box)
        return self.strip, box


class SpeakerTests(unittest.TestCase):
    def setUp(self):
        self.screen = FakeScreen()
        self.screen.strip = strip(2)
        self.cache = mock.Mock()
        self.cache.get.return_value = b"crop"
        self.ocr = FakeOcr("Bob")
        self.now = [100.0]
        self.covered: set = set()
        self.reader = SpeakerReader(self.cache, self.ocr, screen=self.screen,
                                    covered=lambda box: box in self.covered, clock=lambda: self.now[0])
        self.cfg = {"show_hero_icons": True, "read_speaker_names": True}

    def resolve(self, player=2, **kw):
        return self.reader.resolve("42", player, self.cfg, **kw)

    def test_the_new_chat_line_gives_the_name_and_the_icon_is_the_plain_crop(self):
        speaker = self.resolve()
        self.assertEqual((speaker.hero, speaker.name, speaker.icon), ("", "Bob", b"crop"))
        self.cache.get.assert_called_once_with("42", 2, None, fresh_only=True)

    def test_somebody_elses_newest_line_gives_no_name(self):
        self.screen.strip = strip(7)
        speaker = self.resolve()
        self.assertEqual((speaker.hero, speaker.name), ("", ""))
        self.assertEqual(self.ocr.seen, [])

    def test_other_players_lines_do_not_use_up_the_tries(self):
        self.screen.strip = strip(7)
        for _ in range(MAX_NAME_TRIES + 2):
            self.assertEqual(self.resolve().name, "")
        self.screen.strip = strip(2)
        self.assertEqual(self.resolve().name, "Bob")

    def test_our_own_overlay_in_the_way_is_not_read(self):
        self.covered = {"strip"}
        speaker = self.resolve()
        self.assertEqual(speaker.name, "")
        self.assertEqual(self.screen.grabs, [])

    def test_what_the_game_said_wins_and_is_not_looked_up(self):
        speaker = self.resolve(hero="sven", name="Real Name")
        self.assertEqual((speaker.hero, speaker.name), ("sven", "Real Name"))
        self.assertEqual(self.ocr.seen, [])            # no name is read
        self.cfg["show_hero_icons"] = False
        self.screen.grabs.clear()
        self.resolve(hero="sven", name="Real Name")
        self.assertEqual(self.screen.grabs, [])        # and without pictures the screen is not looked at

    def test_the_hero_is_only_ever_what_the_game_said(self):
        self.assertEqual(self.resolve().hero, "")
        self.assertEqual(self.resolve(hero="axe").hero, "axe")

    def test_switches(self):
        self.cfg = {"show_hero_icons": False, "read_speaker_names": True}
        speaker = self.resolve()
        self.assertEqual((speaker.hero, speaker.name, speaker.icon), ("", "Bob", None))
        self.cfg = {"show_hero_icons": True, "read_speaker_names": False}
        speaker = self.resolve(player=3)
        self.assertEqual((speaker.name, speaker.icon), ("", b"crop"))
        self.assertEqual(self.screen.grabs, ["strip"])           # a name alone; the picture came from the top bar
        self.cache.get.return_value = None                       # no top bar to copy: now the chat line is
        self.resolve(player=3)
        self.assertEqual(self.screen.grabs, ["strip", "line"])
        self.cfg = {"show_hero_icons": False, "read_speaker_names": False}
        self.resolve(player=4)
        self.assertEqual(len(self.screen.grabs), 2)              # both off: the screen is not looked at

    def test_nothing_is_captured_when_dota_is_not_in_front(self):
        self.screen.client = None
        speaker = self.resolve()
        self.assertEqual((speaker.hero, speaker.name, speaker.icon), ("", "", b"crop"))
        self.assertEqual(self.screen.grabs, [])

    def test_no_or_odd_player_number(self):
        for player in (None, -1, 10, "3"):
            speaker = self.resolve(player=player, hero="axe", name="n")
            self.assertEqual((speaker.hero, speaker.name, speaker.icon), ("axe", "n", None))
        self.assertEqual(self.screen.grabs, [])

    def test_a_name_is_remembered(self):
        self.cfg["show_hero_icons"] = False
        self.resolve()
        grabs = len(self.screen.grabs)
        self.assertEqual(self.resolve().name, "Bob")
        self.assertEqual(len(self.screen.grabs), grabs)  # nothing to look for

    def test_an_unreadable_name_is_not_tried_on_every_line(self):
        self.ocr.answers = [""]
        for _ in range(MAX_NAME_TRIES + 3):
            self.resolve()
        self.assertEqual(len(self.ocr.seen), MAX_NAME_TRIES * len(names.READ_SCALES))

    def test_without_a_match_number_memory_is_short(self):
        self.reader.resolve("0", 2, self.cfg)
        self.ocr.answers = ["Alice"]
        self.assertEqual(self.reader.resolve("0", 2, self.cfg).name, "Bob")
        self.now[0] += 61
        self.assertEqual(self.reader.resolve("0", 2, self.cfg).name, "Bob")  # v1.2.21: kept half an hour
        self.now[0] += UNKNOWN_MATCH_SECONDS
        self.assertEqual(self.reader.resolve("0", 2, self.cfg).name, "Alice")

    def test_matches_do_not_share_memory(self):
        self.resolve()
        self.screen.strip = strip(7)
        self.assertEqual(self.reader.resolve("43", 2, self.cfg).name, "")

    def test_a_failure_returns_what_the_game_said(self):
        self.screen.grab = self.screen.grab_chat_line = mock.Mock(side_effect=RuntimeError("boom"))
        with self.assertLogs("app.speakers", "WARNING"):
            speaker = self.resolve(hero="", name="")
        self.assertEqual((speaker.hero, speaker.name, speaker.icon), ("", "", b"crop"))


class DotaBoundsTests(unittest.TestCase):
    def test_above_the_chat_at_1080p_and_scaled(self):
        self.assertEqual(dota_bounds((0, 0, 1920, 1080)), (591, 276, 1000, 340))
        x, y, width, height = dota_bounds((-2560, 100, 2560, 1440))
        self.assertEqual((x, width, height), (-2560 + 788, 1333, 453))
        self.assertEqual(y + height, 100 + 821)

    def test_small_windows_stay_inside_and_bad_ones_raise(self):
        for client in ((0, 0, 640, 480), (10, 20, 800, 1200)):
            x, y, width, height = dota_bounds(client)
            self.assertGreaterEqual(x, client[0])
            self.assertGreaterEqual(y, client[1])
            self.assertLessEqual(x + width, client[0] + client[2])
            self.assertLessEqual(y + height, client[1] + client[3])
        with self.assertRaises(ValueError):
            dota_bounds((0, 0, 0, 10))

    def test_the_bottom_stays_above_the_chat_window(self):
        for height in (720, 1080, 2160):
            _x, y, _w, h = dota_bounds((0, 0, height * 16 // 9, height))
            self.assertLess(y + h, 620.25 * height / 1080)


# --------------------------------------------------------------------------- L3: drawing
class FakeFont:
    def __init__(self, family="Segoe UI", size=13, weight="normal", slant="roman"):
        self.family, self.size, self.weight, self.slant = family, abs(int(size)), weight, slant

    def actual(self, _key):
        return self.family

    def metrics(self, _key):
        return round(self.size * 1.3)

    def measure(self, text):
        return round(len(text) * self.size * 0.5)


class FakeCanvas:
    """Enough of tk.Canvas for the drawing code, with a simple text metric."""

    def __init__(self):
        self.items: list[dict] = []

    def _add(self, kind, box, tags, **extra):
        self.items.append({"kind": kind, "box": list(box), "tags": tags, **extra})
        return len(self.items)

    def create_text(self, x, y, text="", fill="", font=None, anchor="nw", width=0, tags=""):
        wide, lines = font.measure(text), 1
        if width and wide > width:
            lines, wide = -(-wide // width), width
        return self._add("text", (x, y, x + wide, y + lines * font.metrics("linespace")), tags, text=text,
                         fill=fill, font=font, width=width)

    def create_image(self, x, y, image=None, anchor="nw", tags=""):
        return self._add("image", (x, y, x + image.width(), y + image.height()), tags)

    def create_rectangle(self, x0, y0, x1, y1, outline="", tags=""):
        return self._add("rectangle", (x0, y0, x1, y1), tags, outline=outline)

    def bbox(self, what):
        boxes = [i["box"] for n, i in enumerate(self.items, 1) if i and (n == what or i["tags"] == what)]
        if not boxes:
            return None
        return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                max(b[3] for b in boxes))

    def find_withtag(self, tag):
        return [n for n, i in enumerate(self.items, 1) if i and i["tags"] == tag]

    def type(self, item):
        return self.items[item - 1]["kind"]

    def delete(self, what):
        self.items = [] if what == "all" else [None if i and i["tags"] == what else i for i in self.items]

    def move(self, tag, dx, dy):
        for item in self.items:
            if item and item["tags"] == tag:
                box = item["box"]
                item["box"] = [box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy]

    def texts(self, shadows=False):
        return [i for i in self.items if i and i["kind"] == "text"
                and (shadows or i["fill"] != overlay_module.SHADOW)]


class FakePhoto:
    def __init__(self, image, master=None):
        self.image = image

    def width(self):
        return self.image.width

    def height(self):
        return self.image.height


def fake_fonts(test):
    patcher = mock.patch.object(overlay_module, "tkfont", types.SimpleNamespace(Font=FakeFont))
    patcher.start()
    test.addCleanup(patcher.stop)


def drawing_overlay(test, scale=1.0, **cfg):
    fake_fonts(test)
    ov = object.__new__(Overlay)
    ov.cfg = {"max_lines": 8, "line_seconds": 12, "dota_style": True, **cfg}
    ov.lines, ov.canvas = [], FakeCanvas()
    ov.w, ov.h = round(1000 * scale), round(340 * scale)
    ov._look_key = None
    ov._set_look(scale)
    return ov


def line(parts, photo=None, pending=False):
    segments = Row([(f"{parts.get('name')}: ", "#fff"), (parts.get("text", ""), "#fff")], parts)
    return {"id": 1, "segments": segments, "photo": photo, "icon": None, "pending": pending, "revealed": True}


PARTS = {"tag": "[Allies]", "name": "Bob", "color": "#3375FF", "text": "go mid", "original": "идём мид"}


class GameLookDrawingTests(unittest.TestCase):
    def test_one_line_like_the_game(self):
        ov = drawing_overlay(self)
        ov.lines = [line(PARTS, photo=FakePhoto(Image.new("RGB", (40, 24))))]
        ov._redraw()
        texts = ov.canvas.texts()
        self.assertEqual([i["text"] for i in texts], ["[Allies]", "Bob", ":", "go mid", "(идём мид)"])
        self.assertEqual([i["fill"] for i in texts],
                         [overlay_module.DOTA_TAG, "#3375FF", overlay_module.DOTA_BODY, overlay_module.DOTA_BODY,
                          overlay_module.DOTA_ORIGINAL])
        lefts = [i["box"][0] for i in texts]
        self.assertEqual(lefts, sorted(lefts))  # one row, left to right
        self.assertEqual(len({i["box"][1] for i in texts}), 1)
        self.assertEqual(lefts[0], round(6.25) + round(44.6))
        image = next(i for i in ov.canvas.items if i and i["kind"] == "image")
        self.assertEqual(image["box"][0], round(6.25))
        self.assertEqual(texts[0]["font"].family, overlay_module.DOTA_FONT)
        self.assertEqual(texts[0]["font"].size, 18)  # names a touch larger than the 17 px message
        self.assertEqual(texts[3]["font"].size, 17)
        # sits at the bottom of the box, one line pitch high
        self.assertEqual(ov._rows_top, ov.h - 25)

    def test_every_text_has_a_hard_shadow_underneath_and_no_outline(self):
        ov = drawing_overlay(self)
        ov.lines = [line(PARTS)]
        ov._redraw()
        everything = [i for i in ov.canvas.texts(shadows=True) if i["text"] == "go mid"]
        self.assertEqual([i["fill"] for i in everything],
                         [overlay_module.SHADOW, overlay_module.SHADOW, overlay_module.DOTA_BODY])
        front = everything[-1]["box"]
        for shadow in everything[:-1]:
            self.assertGreater(shadow["box"][0], front[0])
            self.assertGreater(shadow["box"][1], front[1])

    def test_long_original_and_note_go_below_under_the_message_start(self):
        ov = drawing_overlay(self)
        ov.lines = [line({**PARTS, "original": "о" * 120, "note": "(not translated)"})]
        ov._redraw()
        by_text = {i["text"]: i for i in ov.canvas.texts()}
        message, original = by_text["go mid"], by_text["(" + "о" * 120 + ")"]
        self.assertGreater(original["box"][1], message["box"][1])
        self.assertEqual(original["box"][0], by_text["[Allies]"]["box"][0])
        self.assertGreaterEqual(by_text["(not translated)"]["box"][1], original["box"][1])
        self.assertEqual(by_text["(not translated)"]["fill"], GRAY)

    def test_long_message_wraps_inside_the_window_and_rows_do_not_overlap(self):
        ov = drawing_overlay(self)
        ov.lines = [line(PARTS), line({**PARTS, "original": "", "text": "word " * 80}), line(PARTS)]
        ov._redraw()
        for item in ov.canvas.texts():
            self.assertLessEqual(item["box"][2], ov.w)
        rows = sorted((ov.canvas.bbox(f"L{i}") for i in range(3)), key=lambda box: box[1])
        for upper, lower in zip(rows, rows[1:]):
            self.assertLess(upper[1], lower[1])
            self.assertLessEqual(upper[3], lower[1] + 4)  # (shadow / glyph box of the pitch above)
        self.assertGreaterEqual(rows[0][1], 0)

    def test_what_does_not_fit_is_left_out(self):
        ov = drawing_overlay(self, max_lines=40)
        ov.lines = [line(PARTS) for _ in range(30)]
        ov._redraw()
        self.assertGreaterEqual(min(i["box"][1] for i in ov.canvas.texts()), 0)
        self.assertLess(len(ov.canvas.texts()), 30 * 5)

    def test_pending_is_italic_and_scaled_heights_scale_the_fonts(self):
        ov = drawing_overlay(self, scale=2.0)
        ov.lines = [line({**PARTS, "original": "", "pending": True}, pending=True)]
        ov._redraw()
        message = ov.canvas.texts()[-1]
        self.assertEqual((message["font"].slant, message["font"].size), ("italic", 35))

    def test_rows_without_parts_and_the_classic_look_use_the_old_drawing(self):
        ov = drawing_overlay(self)
        ov.font, ov.small = FakeFont(size=13), FakeFont(size=10)
        ov.lines = [{"id": 1, "segments": [("Blue: ", "#3375FF"), ("hi", "#FFFFFF")], "photo": None,
                     "icon": None, "pending": False}]
        ov._redraw()
        self.assertEqual({i["text"] for i in ov.canvas.items if i and i["fill"] == "#FFFFFF"}, {"hi"})
        ov._set_look(None)
        ov.lines = [line(PARTS)]
        ov._redraw()
        self.assertNotIn("[Allies]", [i["text"] for i in ov.canvas.texts()])

    def test_covers_only_what_is_drawn_and_visible(self):
        ov = drawing_overlay(self)
        ov._last_bounds, ov._visible = (591, 276, ov.w, ov.h), True
        box = (600.0, 595.0, 640.0, 610.0)
        self.assertFalse(ov.covers(box))  # nothing drawn
        ov.lines = [line(PARTS)]
        ov._redraw()
        self.assertTrue(ov.covers(box))
        self.assertFalse(ov.covers((600.0, 735.0, 640.0, 760.0)))  # the game's chat line, below
        self.assertFalse(ov.covers((600.0, 300.0, 640.0, 320.0)))  # above the drawn rows
        ov._visible = False
        self.assertFalse(ov.covers(box))


class GameLookSetupTests(unittest.TestCase):
    def overlay(self, **cfg):
        fake_fonts(self)
        ov = object.__new__(Overlay)
        ov.cfg = {"x_frac": 0.01, "y_frac": 0.52, "width_frac": 0.38, "position_preset": "custom",
                  "follow_dota_window": True, "font_family": "Segoe UI", "font_size": 13, "dota_style": True, **cfg}
        ov.lines = [{"icon": b"icon", "photo": "old"}]
        ov._last_bounds, ov._look_key, ov._dirty = None, None, False
        ov._photo = lambda icon: f"photo:{bool(ov._look)}"
        ov.win = mock.Mock()
        ov.win.winfo_screenwidth.return_value = 1920
        ov.win.winfo_screenheight.return_value = 1080
        ov.canvas = mock.Mock()
        return ov

    def test_the_game_look_places_itself_above_the_chat_and_back(self):
        ov = self.overlay()
        ov._layout((0, 0, 1920, 1080))
        self.assertEqual(ov._last_bounds, (591, 276, 1000, 340))
        self.assertEqual((ov._look.scale, ov._look.text.family, ov.lines[0]["photo"]), (1.0, "Segoe UI", "photo:True"))
        self.assertTrue(ov._dirty)
        ov.cfg["dota_style"] = False
        ov._layout((0, 0, 1920, 1080))
        # the same look, now at the font size of the settings, where the overlay settings put it
        self.assertAlmostEqual(ov._look.scale, 13 * 96 / 72 / overlay_module.DOTA_FONT_UNITS)
        self.assertEqual(ov.lines[0]["photo"], "photo:True")
        self.assertEqual(ov._last_bounds[2], int(1920 * 0.38))

    def test_without_a_dota_window_the_screen_is_used(self):
        ov = self.overlay()
        ov._layout()
        self.assertEqual(ov._last_bounds, (591, 276, 1000, 340))

    def test_the_font_is_a_system_font_and_nothing_is_read_from_the_game(self):
        ov = self.overlay()
        ov._layout()
        self.assertEqual({ov._look.name.family, ov._look.text.family, ov._look.light.family},
                         {overlay_module.DOTA_FONT})
        self.assertEqual(overlay_module.DOTA_FONT, "Segoe UI")
        self.assertFalse(hasattr(overlay_module, "gamefont"))
        self.assertFalse(hasattr(Overlay, "set_dota_dir"))

    def test_portraits_get_the_games_shape(self):
        ov = drawing_overlay(self)
        ov.win = None
        buffer = io.BytesIO()
        Image.new("RGB", (128, 72), (1, 2, 3)).save(buffer, format="PNG")
        with mock.patch.object(overlay_module.ImageTk, "PhotoImage", FakePhoto):
            photo = ov._photo(buffer.getvalue())
            self.assertEqual(photo.image.size, (40, 24))
            self.assertIsNone(ov._photo(b"not a picture"))
        self.assertIsNone(ov._photo(None))


# --------------------------------------------------------------------------- L3: timing
class GameLookTimingTests(unittest.TestCase):
    def harness(self, **cfg):
        h = OverlayHarness(self, dota_style=True, dota_fade=True, show_pending=False, **cfg)
        return h

    def test_a_line_goes_when_the_games_line_does(self):
        h = self.harness()
        h.ov.push_pending(1, SEGS)
        h.tick()
        h.clock.advance(1.0)
        h.ov.complete_pending(1, FINAL)
        h.tick()
        h.tick(5.8)  # 6.8 s after it was said
        self.assertEqual(h.drawn(), [(1, False)])
        h.tick(0.3)
        self.assertEqual(h.drawn(), [])

    def test_a_late_translation_stays_long_enough_to_read(self):
        h = self.harness()
        h.ov.push_pending(1, SEGS)
        h.tick()
        h.tick(9.0)  # the game's line is long gone
        h.ov.complete_pending(1, FINAL)
        h.tick()
        self.assertEqual(h.drawn(), [(1, False)])
        h.tick(2.4)
        self.assertEqual(h.drawn(), [(1, False)])
        h.tick(0.2)
        self.assertEqual(h.drawn(), [])

    def test_a_placeholder_goes_with_the_games_line_and_the_result_still_arrives(self):
        h = OverlayHarness(self, dota_style=True, dota_fade=True, show_pending=True)
        h.ov.push_pending(1, SEGS)
        h.tick()
        h.tick(0.7)
        self.assertEqual(h.drawn(), [(1, True)])
        h.tick(6.4)
        self.assertEqual(h.drawn(), [])
        h.ov.complete_pending(1, FINAL)
        h.tick()
        self.assertEqual(h.drawn(), [(1, False)])

    def test_something_that_never_completes_is_dropped_in_the_end(self):
        h = self.harness()
        h.ov.push_pending(1, SEGS)
        h.tick()
        h.tick(59.0)
        self.assertEqual(len(h.ov.lines), 1)
        h.tick(2.0)
        self.assertEqual(h.ov.lines, [])

    def test_voice_and_preview_rows_keep_their_own_time(self):
        h = self.harness()
        h.ov.push(Row(FINAL, {"own_time": True}))
        h.tick()
        h.tick(11.0)
        self.assertEqual(len(h.drawn()), 1)
        h.tick(1.5)
        self.assertEqual(h.drawn(), [])

    def test_with_fading_off_the_seconds_setting_applies(self):
        h = OverlayHarness(self, dota_style=True, dota_fade=False)
        h.ov.push(Row(FINAL, {}))
        h.tick()
        h.tick(11.0)
        self.assertEqual(len(h.drawn()), 1)

    def test_a_translation_slower_than_the_row_time_is_still_shown(self):
        h = OverlayHarness(self, show_pending=False, line_seconds=4)
        h.ov.push_pending(1, SEGS)
        h.tick()
        h.tick(6.0)
        h.ov.complete_pending(1, FINAL)
        h.tick()
        self.assertEqual(h.drawn(), [(1, False)])
        h.tick(4.1)
        self.assertEqual(h.drawn(), [])


# --------------------------------------------------------------------------- L4
class SpeakerInTheEngineTests(unittest.TestCase):
    def setUp(self):
        i18n.set_lang("en")
        self.addCleanup(i18n.set_lang, "en")

    def tearDown(self):
        for attr in ("_incoming_workers", "_gemini_batch_workers"):
            pool = getattr(getattr(self, "engine", None), attr, None)
            if pool:
                pool.shutdown(wait=False)

    def speaker(self, hero="nevermore", name="Zed"):
        return types.SimpleNamespace(resolve=mock.Mock(
            return_value=types.SimpleNamespace(icon=b"i", hero=hero, name=name)))

    def test_hero_and_name_are_shown_but_never_translated_and_only_the_name_is_saved(self):
        self.engine = engine = make_engine()
        engine.cfg["show_hero_icons"] = True
        engine.speakers = self.speaker()
        saved = []
        engine._record = lambda *a, **kw: saved.append((a, kw)) or {"translated": a[7]}
        with mock.patch.object(core, "translate_chat", side_effect=lambda text, target: ("hola", "ru")) as translate:
            say(engine, "privet")
            self.assertTrue(wait_for(lambda: engine.delivered))
        self.assertEqual(translate.call_args, mock.call("privet", "es-ES"))
        # v1.2.21: the NAME goes to History (switchable) as its own field; the hero never does
        self.assertEqual(saved[0][1]["player_name"], "Zed")
        self.assertNotIn("Zed", repr(saved[0][0]))
        self.assertNotIn("nevermore", repr(saved))
        self.assertEqual((engine.delivered[0]["player_name"], engine.delivered[0]["hero_name"]), ("Zed", "nevermore"))
        _seq, segments = engine.overlay.complete_pending.call_args[0]
        self.assertEqual(segments.parts["name"], "Zed")
        self.assertIn("Zed · Shadow Fiend", segments[0][0])

    def test_nothing_is_looked_at_with_both_switches_off(self):
        engine = bare_engine({"show_hero_icons": False, "read_speaker_names": False})
        engine.speakers = self.speaker()
        self.assertIsNone(engine._speaker(ChatMessage(text="x", player_id=1)))
        engine.speakers.resolve.assert_not_called()

    def test_a_failure_to_recognise_never_stops_the_translation(self):
        engine = bare_engine({"incoming_target_lang": "es-ES"})
        engine.speakers = types.SimpleNamespace(resolve=mock.Mock(side_effect=RuntimeError("boom")))
        engine.lang_votes = {}
        with mock.patch.object(core, "translate_chat", return_value=("hola", "es")), \
                self.assertLogs("app.core", "ERROR"):
            self.assertEqual(engine._process_incoming(ChatMessage(text="x", player_id=1)), (None, None))

    def test_a_batch_looks_at_the_newest_line_first(self):
        engine = bare_engine({"incoming_target_lang": "es-ES", "incoming_max_wait_seconds": 10.0,
                              "skip_if_source_is_target": True})
        engine.lang_votes = core.Counter()
        order = []
        engine._speaker = lambda msg: order.append(msg.text)
        entries = [(i, ChatMessage(text=t, player_id=1), time.monotonic()) for i, t in enumerate(("a", "b", "c"))]
        with mock.patch.object(core, "translate_chat_batch", return_value=[("A", "ru"), ("B", "ru"), ("C", "ru")]):
            results = engine._process_incoming_batch(entries)
        self.assertEqual(order, ["c", "b", "a"])
        self.assertEqual([r[0][2] for r in results], ["A", "B", "C"])

    def rows(self, **cfg):
        engine = bare_engine({"show_original": True, **cfg})
        return engine

    def test_row_parts(self):
        engine = self.rows()
        base = {"player_id": 3, "channel": "team", "original": "идём", "translated": "go", "src_lang": "ru",
                "tgt_lang": "en"}
        row = engine._overlay_segments({**base, "direction": "in", "hero_name": "zuus"})
        self.assertEqual(row, [("[Allies] Yellow · Zeus: ", "#F3F00B"), ("go", "#FFFFFF"), ("ru: идём", GRAY)])
        self.assertEqual(row.parts, {"tag": "[Allies]", "name": "Zeus", "color": "#F3F00B", "text": "go",
                                     "original": "идём", "own_time": False})
        named = engine._overlay_segments({**base, "direction": "in", "hero_name": "zuus", "player_name": "Ann",
                                          "metadata_confidence": "fallback"})
        self.assertEqual(named.parts["name"], f"Ann · {i18n.t('metadata_fallback')}")
        mine = engine._overlay_segments({**base, "direction": "out", "player_id": None, "channel": "all"})
        self.assertEqual((mine.parts["tag"], mine.parts["name"], mine.parts["own_time"]), ("[All]", "You → en", False))
        voice = engine._overlay_segments({**base, "direction": "voice", "channel": "", "speakers": []})
        self.assertEqual((voice.parts["tag"], voice.parts["own_time"]), ("🎤", True))
        engine.cfg["show_original"] = False
        self.assertEqual(engine._overlay_segments({**base, "direction": "in"}).parts["original"], "")

    def test_placeholder_and_not_translated_rows_keep_their_parts(self):
        engine = self.rows(incoming_target_lang="en", overlay={})
        msg = ChatMessage(text="privet", player_id=0, channel="all")
        pending = engine._pending_overlay_segments(msg)
        self.assertEqual((pending.parts["text"], pending.parts["pending"], pending[0][0]),
                         ("… privet", True, "[All] Blue: "))
        engine._complete_incoming(0, msg, ("?", "en", "privet", None), "offline")
        _seq, segments = engine.overlay.complete_pending.call_args[0]
        self.assertEqual(segments.parts["note"], "(not translated)")
        self.assertEqual(segments[-1], ("(not translated)", GRAY))

    def test_preview_shows_the_parts_and_reads_nothing(self):
        engine = self.rows(show_hero_icons=True)
        engine.preview_overlay()
        calls = engine.overlay.push.call_args_list
        self.assertEqual(len(calls), 2)
        for call in calls:
            self.assertTrue(call.args[0].parts["own_time"])
            self.assertTrue(call.args[0].parts["original"])
            self.assertNotIn("icon", call.kwargs)

    def test_apply_does_not_hand_the_game_folder_to_the_overlay(self):
        engine = bare_engine({"overlay": {"dota_style": True}, "overlay_enabled": True, "show_hero_icons": True})
        engine.dota_dir = Path("game/dota")
        with mock.patch("app.translator.configure"), mock.patch("app.ai.decrypt_key", return_value=""):
            engine.apply()
        self.assertFalse(hasattr(engine.overlay, "set_dota_dir") and engine.overlay.set_dota_dir.called)
        self.assertFalse(hasattr(engine, "hero_library"))


class SettingsTests(unittest.TestCase):
    def test_new_settings_default_to_the_cautious_choice(self):
        self.assertIs(cfgmod.DEFAULTS["overlay"]["dota_style"], False)
        self.assertIs(cfgmod.DEFAULTS["overlay"]["dota_fade"], True)
        self.assertNotIn("identify_heroes", cfgmod.DEFAULTS)  # no recognition from the game's files
        self.assertIs(cfgmod.DEFAULTS["read_speaker_names"], False)

    def test_an_old_config_gets_them(self):
        merged = cfgmod._merge(cfgmod.DEFAULTS, {"overlay": {"font_size": 15}})
        self.assertEqual((merged["overlay"]["dota_style"], merged["overlay"]["font_size"]), (False, 15))

    def test_every_new_string_is_in_both_languages(self):
        for key in ("sec_dota_look", "sw_dota_style", "dota_style_note", "sw_dota_fade", "dota_fade_note",
                    "sw_read_names", "names_note", "names_unavailable"):
            self.assertTrue(i18n.STRINGS["en"][key], key)
            self.assertTrue(i18n.STRINGS["es"][key], key)
            self.assertNotEqual(i18n.STRINGS["en"][key], i18n.STRINGS["es"][key], key)


# --------------------------------------------------------------------------- V: voice listen source (developer debug)
def load_capture_module():
    import ctypes
    if hasattr(ctypes, "WinDLL"):
        from app.voice import capture
        return capture
    with mock.patch.object(ctypes, "WinDLL", mock.MagicMock(), create=True):
        from app.voice import capture
    return capture


class VoiceSourceNameTests(unittest.TestCase):
    def test_dota_comes_first_and_steam_exe_is_not_a_choice(self):
        from app.voice import sources
        self.assertEqual(sources.PRESETS[0], ("Dota 2", "dota2.exe"))
        exes = [exe.lower() for _name, exe in sources.PRESETS]
        self.assertNotIn("steam.exe", exes)  # its process tree contains Dota itself
        self.assertEqual(len(exes), len(set(exes)))

    def test_what_counts_as_a_program_name(self):
        from app.voice.sources import valid_exe
        for good in ("Discord.exe", "ts3client_win64.exe", "My App (x64).exe", "a.EXE"):
            self.assertTrue(valid_exe(good), good)
        for bad in ("", " Discord.exe", "Discord", "C:\\x\\d.exe", "../d.exe", "a/b.exe", "1234", "x" * 80 + ".exe",
                    ".exe", "d.exe ", None, 5, "d.exe; calc", "a\nb.exe"):
            self.assertFalse(valid_exe(bad), repr(bad))

    def test_choices_typed_or_picked(self):
        from app.voice.sources import app_name, choice_label, parse_choice
        self.assertEqual(parse_choice("Discord"), "Discord.exe")
        self.assertEqual(parse_choice("  discord canary "), "DiscordCanary.exe")
        self.assertEqual(parse_choice("Discord *"), "Discord.exe")
        self.assertEqual(parse_choice("steamwebhelper.exe"), "steamwebhelper.exe")
        self.assertEqual(parse_choice("obs64.exe"), "obs64.exe")
        for bad in ("", "nothing", "C:\\a.exe", None, "123", "evil.exe && x"):
            self.assertIsNone(parse_choice(bad), repr(bad))
        self.assertEqual(app_name("DISCORD.EXE"), "Discord")
        self.assertEqual(app_name("obs64.exe"), "obs64.exe")
        self.assertEqual(choice_label("Discord.exe", {"discord.exe"}), "Discord *")
        self.assertEqual(choice_label("Discord.exe", {"other.exe"}), "Discord")


class RootProcessTests(unittest.TestCase):
    def setUp(self):
        self.capture = load_capture_module()

    def test_the_topmost_process_of_that_name_is_taken(self):
        processes = [(1, 0, "explorer.exe"), (10, 1, "Discord.exe"), (11, 10, "Discord.exe"), (12, 11, "Discord.exe"),
                     (13, 10, "other.exe")]
        self.assertEqual(self.capture.root_pid(processes, "discord.exe"), 10)

    def test_without_a_parent_listed_and_with_nothing_running(self):
        self.assertEqual(self.capture.root_pid([(5, 99, "a.exe")], "a.exe"), 5)
        self.assertIsNone(self.capture.root_pid([(5, 0, "a.exe")], "b.exe"))
        self.assertIsNone(self.capture.root_pid([], "a.exe"))

    def test_separate_trees_pick_the_biggest_then_the_lowest(self):
        processes = [(20, 1, "x.exe"), (21, 20, "x.exe"), (30, 1, "x.exe"), (40, 1, "x.exe"), (41, 40, "x.exe")]
        self.assertEqual(self.capture.root_pid(processes, "x.exe"), 20)  # 20 and 40 tie on size: lowest pid
        self.assertEqual(self.capture.root_pid(processes[2:3], "x.exe"), 30)

    def test_a_process_that_names_itself_as_parent_does_not_loop(self):
        self.assertEqual(self.capture.root_pid([(7, 7, "x.exe"), (8, 7, "x.exe"), (9, 8, "x.exe")], "x.exe"), 7)
        self.assertEqual(self.capture.root_pid([(7, 8, "x.exe"), (8, 7, "x.exe")], "x.exe"), 7)

    def test_a_parent_with_a_higher_pid_is_still_the_root(self):
        self.assertEqual(self.capture.root_pid([(50, 1, "x.exe"), (9, 50, "x.exe"), (8, 9, "x.exe")], "x.exe"), 50)

    def test_a_loop_of_parents_ends(self):
        self.assertEqual(self.capture.root_pid([(20, 21, "x.exe"), (21, 20, "x.exe"), (5, 21, "x.exe")], "x.exe"), 20)

    def test_dota_is_not_inside_the_steam_voice_tree(self):
        processes = [(1, 0, "steam.exe"), (2, 1, "steamwebhelper.exe"), (3, 2, "steamwebhelper.exe"),
                     (4, 1, "dota2.exe")]
        self.assertEqual(self.capture.root_pid(processes, "steamwebhelper.exe"), 2)
        self.assertEqual(self.capture.root_pid(processes, "dota2.exe"), 4)

    def test_the_lookup_still_enumerates_names_only(self):
        source = (ROOT / "app" / "voice" / "capture.py").read_text(encoding="utf-8")
        for banned in ("OpenProcess", "GetExitCodeProcess", "ReadProcessMemory", "Module32"):
            self.assertNotIn(banned, source)


class VoiceSourceEngineTests(unittest.TestCase):
    def engine(self, **cfg):
        engine = bare_engine({"voice_enabled": True, **cfg})
        engine.voice_source = "dota2.exe"
        engine.sync_voice = mock.Mock()
        return engine

    def test_it_starts_on_dota_2_every_time(self):
        engine = bare_engine({"voice_enabled": False})
        core.Engine._init_voice(engine)
        self.addCleanup(engine._voice_sup.shutdown)
        self.assertEqual(engine.voice_source, "dota2.exe")
        self.assertNotIn("voice_process", cfgmod.DEFAULTS)

    def test_a_saved_voice_process_is_dropped_on_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"voice_process": "Discord.exe", "voice_model": "small"}), encoding="utf-8")
            with mock.patch.object(cfgmod, "CONFIG_PATH", path), mock.patch.object(cfgmod, "APP_DIR", Path(tmp)):
                loaded = cfgmod.load()
        self.assertNotIn("voice_process", loaded)
        self.assertEqual(loaded["voice_model"], "small")

    def test_choosing_restarts_voice_when_it_is_on_and_saves_nothing(self):
        engine = self.engine()
        with mock.patch.object(cfgmod, "save") as save:
            self.assertTrue(engine.set_voice_source("Discord.exe"))
        save.assert_not_called()
        self.assertEqual(engine.voice_source, "Discord.exe")
        engine.sync_voice.assert_called_once_with(restart=True)
        self.assertNotIn("voice_process", engine.cfg)

    def test_same_choice_or_voice_off_does_not_restart(self):
        engine = self.engine()
        self.assertTrue(engine.set_voice_source("DOTA2.EXE"))
        engine.sync_voice.assert_not_called()
        off = self.engine(voice_enabled=False)
        self.assertTrue(off.set_voice_source("Discord.exe"))
        off.sync_voice.assert_not_called()
        self.assertEqual(off.voice_source, "Discord.exe")

    def test_not_a_program_is_refused(self):
        engine = self.engine()
        for bad in ("", "C:\\x.exe", "1234", "a b", None, 5):
            self.assertFalse(engine.set_voice_source(bad), repr(bad))
        self.assertEqual(engine.voice_source, "dota2.exe")
        engine.sync_voice.assert_not_called()

    def test_the_service_gets_the_source_and_the_settings_are_not_touched(self):
        module = load_capture_module()  # makes app.voice importable here
        from app.voice import service
        engine = self.engine(voice_model="small")
        engine.voice_source = "Discord.exe"
        with mock.patch.object(service, "VoiceService") as service_class:
            core.Engine._make_voice_service(engine, lambda _s: None)
        get_cfg = service_class.call_args.args[0]
        self.assertEqual(get_cfg()["voice_process"], "Discord.exe")
        self.assertEqual(get_cfg()["voice_model"], "small")
        self.assertNotIn("voice_process", engine.cfg)
        engine.voice_source = "dota2.exe"  # an already running service keeps what it was started with
        self.assertEqual(get_cfg()["voice_process"], "Discord.exe")

    def phrase(self, source):
        engine = bare_engine({"voice_skip_langs": [], "incoming_target_lang": "en", "skip_if_source_is_target": True,
                              "show_hero_icons": False, "save_history": True, "show_original": True})
        engine.voice_source = source
        engine._is_ignored = lambda _key: False
        engine.history = mock.Mock()
        engine.history.add.side_effect = lambda **kw: {**kw, "ts": "2026-01-01T00:00:00"}
        engine._show = mock.Mock()
        with mock.patch.object(core, "translate_chat", return_value=("hello", "ru")):
            engine.on_voice_text("privet", "ru", [])
        return engine

    def test_another_programs_voice_is_shown_but_not_saved(self):
        engine = self.phrase("Discord.exe")
        engine.history.add.assert_not_called()
        rec = engine._show.call_args.args[0]
        self.assertEqual((rec["voice_app"], rec["translated"]), ("Discord", "hello"))
        row = engine._overlay_segments(rec)
        self.assertEqual(row.parts["name"], "Voice · Discord")
        self.assertTrue(row.parts["own_time"])
        self.assertTrue(row[0][0].startswith("🎤 Voice · Discord"))

    def test_dota_voice_is_saved_as_before(self):
        engine = self.phrase("dota2.exe")
        engine.history.add.assert_called_once()
        self.assertNotIn("voice_app", engine._show.call_args.args[0])


# --------------------------------------------------------------------------- other programs' speech stays out of the log
from test_v1_2_16 import WorkerTests as _WorkerTests  # noqa: E402


class OtherSourceLogTests(_WorkerTests):
    """The real worker loop, with a debug source (Discord) chosen."""
    test_a_phrase_that_waited_too_long_is_skipped_and_logged = None
    test_a_fresh_phrase_is_transcribed_and_delivered = None
    test_a_rejected_phrase_is_logged_with_the_reason_and_what_was_heard = None
    test_silence_does_not_fill_the_log = None

    def setUp(self):
        super().setUp()
        self.discord = {"voice_model": "turbo", "voice_process": "Discord.exe"}
        self.vs.get_cfg = lambda: self.discord

    def test_what_another_program_says_is_not_written_to_the_log(self):
        fresh = self.module.Segment(time.monotonic() - 3, time.monotonic() - 1, [])
        with self.assertLogs("app.voice.service", "INFO") as logs:
            self.run_worker([fresh], lambda: self.module.Heard("secret plan", "en", 0.9, "", "secret plan"))
        self.assertEqual(self.texts, [("secret plan", "en", [])])  # still translated
        self.assertNotIn("secret plan", "\n".join(logs.output))
        self.assertTrue(any("11 characters from another program" in line for line in logs.output), logs.output)

    def test_a_dropped_phrase_of_another_program_is_not_logged_either(self):
        fresh = self.module.Segment(time.monotonic() - 3, time.monotonic() - 1, [])
        heard = self.module.Heard("", "zh", 0.72, "the text is not written in 'zh'", "private words")
        with self.assertLogs("app.voice.service", "INFO") as logs:
            self.run_worker([fresh], lambda: heard)
        self.assertNotIn("private words", "\n".join(logs.output))

    def test_dota_speech_is_logged_as_before(self):
        self.discord = {"voice_model": "turbo"}
        self.assertTrue(self.vs._from_dota())
        self.discord = {"voice_model": "turbo", "voice_process": "DOTA2.EXE"}
        self.assertTrue(self.vs._from_dota())
        self.discord = {"voice_process": "Discord.exe"}
        self.assertFalse(self.vs._from_dota())


class CaptureLogLabelTests(unittest.TestCase):
    def test_only_dotas_name_is_written_to_the_log(self):
        capture = load_capture_module()
        for exe, label in (("dota2.exe", "dota2.exe"), ("Dota2.exe", "Dota2.exe"), ("Discord.exe", "another program"),
                           ("steamwebhelper.exe", "another program")):
            self.assertEqual(capture.ProcessAudioCapture(exe, lambda *a: None)._label, label, exe)


class OverlayClockTests(unittest.TestCase):
    def test_a_drawing_failure_does_not_stop_the_clock(self):
        ov = object.__new__(Overlay)
        ov.q, ov.lines, ov._dirty = __import__("queue").Queue(), [], True
        ov.cfg = {"line_seconds": 12, "max_lines": 8}
        ov._redraw = mock.Mock(side_effect=RuntimeError("boom"))
        ov._sync_window_state = mock.Mock()
        ov.win = mock.Mock()
        with self.assertLogs("app.overlay", "ERROR"):
            ov._tick()
        ov.win.after.assert_called_once_with(100, ov._tick)


if __name__ == "__main__":
    unittest.main()
