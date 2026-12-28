"""v2.0.5: two gaps in the pictures next to a speaker, and why the top bar missed.

P1  a tile that cannot be copied (this app's overlay over it) falls back to the copy saved earlier in this game
P2  after the horn, a copy is kept once two copies of that player look the same and are in colour
P3  app.log says once per player and reason why the top bar gave nothing
T1  every colour theme is two clearly different colours, and no two themes look alike

All pictures here are made up by the test: no game artwork and no screenshot is part of the repository.
"""
import itertools
import math
import os
import re
import subprocess
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_engine_phase_a import bare_engine  # noqa: E402  (installs the platform stubs these modules need)
from test_v2_0_3 import CFG, HEROES, FakeArt, Screen, as_png, chat_copy, hero_art, strip, topbar_copy  # noqa: E402
from test_v2_0_4 import OFF, THEMES, _theme  # noqa: E402

from PIL import Image, ImageEnhance  # noqa: E402

from app import core, heromatch, names, portraits, uischema  # noqa: E402
from app.gsi import SLOT_COLORS  # noqa: E402
from app.speakers import KEEP_AFTER_SECONDS, SpeakerReader  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
UNKNOWN = "drow_ranger"     # a hero without a downloaded picture: only a plain copy can show it
SEAT = 2


def marker(slot: int) -> Image.Image:
    return Image.new("RGB", (32, 2), SLOT_COLORS[slot][1])


class Tiles:
    """The top bar as PortraitCache offers it: ``picture`` is what the tile shows now (None: nothing to copy)."""

    def __init__(self, picture=None):
        self.picture, self.last, self.copies, self.asked = picture, None, 0, []

    def get(self, match_id, player_id, cfg=None, fresh_only=False):
        self.asked.append(fresh_only)
        if self.picture is not None:
            self.copies += 1
            self.last = as_png(self.picture)
            return self.last
        return None if fresh_only else self.last


class Hud(Screen):
    """Screen with the top bar's place and the colour strip above a tile."""

    DEFAULT_TOPBAR = portraits.DEFAULT_TOPBAR
    tile_box = staticmethod(portraits.tile_box)

    def __init__(self, line=None, line_slot: int = 7, strip_slot: int | None = SEAT):
        super().__init__(line if line is not None else chat_copy(UNKNOWN), slot=line_slot)
        self.strip_slot = strip_slot

    def capture_marker(self, _player_id, _client, _cfg=None):
        return None if self.strip_slot is None else marker(self.strip_slot)


class Table(unittest.TestCase):
    """One reader, a clock that moves by hand, and an overlay that covers the top bar when told to."""

    def setUp(self):
        self.now = [100.0]
        self.covering = set()
        self.screen = Hud()                                   # the newest chat line is somebody else's
        self.tiles = Tiles(topbar_copy(UNKNOWN))
        self.art = FakeArt()
        self.reader = SpeakerReader(self.tiles, None, screen=self.screen, art=self.art, clock=lambda: self.now[0],
                                    covered=self.covered)

    def covered(self, box):
        if isinstance(box, str):                              # the fake chat line's places
            return box in self.covering
        return "tile" in self.covering

    def resolve(self, cfg=CFG, game=1, hero="", later: float = KEEP_AFTER_SECONDS + 1, seat=SEAT, match="42"):
        self.now[0] += later
        return self.reader.resolve(match, seat, cfg, hero=hero, game=game)

    def known(self, seat=SEAT):
        return self.reader._known[("42", seat)]


class CoveredTileTests(Table):
    def test_the_saved_copy_is_shown_when_the_overlay_covers_the_tile_and_the_chat_line_gives_nothing(self):
        for cfg in (CFG, OFF):
            with self.subTest(cfg=cfg["download_hero_art"]):
                self.setUp()
                first = self.resolve(cfg, game=None).icon
                self.covering = {"tile"}
                self.assertEqual(self.resolve(cfg, game=None).icon, first)
                self.assertEqual(self.tiles.copies, 1)        # nothing is copied from under the overlay

    def test_a_covered_tile_is_never_asked_for_at_all(self):
        self.covering = {"tile"}
        self.assertIsNone(self.resolve().icon)
        self.assertEqual(self.tiles.asked, [])
        self.assertEqual(self.reader.voice_picture("42", SEAT, CFG, 1), None)
        self.assertEqual(self.tiles.asked, [])

    def test_the_chat_line_still_comes_before_the_saved_copy(self):
        self.resolve(OFF, game=None)
        self.covering = {"tile"}
        self.screen.strip = strip(SEAT)                       # now the newest line is this player's
        self.assertEqual(self.resolve(OFF, game=None).icon, portraits.to_png(chat_copy(UNKNOWN)))

    def test_a_saved_copy_that_shows_a_downloaded_picture_keeps_showing_it(self):
        self.tiles.picture = topbar_copy("sven")
        self.assertEqual(self.resolve(game=None).icon, self.art.pictures["sven"])
        self.covering = {"tile"}
        self.assertEqual(self.resolve(game=None).icon, self.art.pictures["sven"])

    def test_a_copy_of_an_earlier_game_is_not_used(self):
        self.resolve(game=1, later=0)
        self.covering = {"tile"}
        self.assertIsNotNone(self.resolve(game=1).icon)
        self.assertIsNone(self.resolve(game=2).icon)          # same match number (bots), a new game

    def test_a_copy_of_this_game_is_dropped_when_heroes_may_change_again(self):
        self.resolve(game=1, later=0)
        self.covering = {"tile"}
        self.assertIsNone(self.resolve(game=None).icon)

    def test_a_copy_made_before_the_horn_still_serves_after_it(self):
        first = self.resolve(game=None).icon
        self.covering = {"tile"}
        self.assertEqual(self.resolve(game=1).icon, first)

    def test_an_old_copy_never_confirms_a_picture(self):
        self.tiles.picture = topbar_copy("sven")
        self.resolve(game=None)
        self.covering = {"tile"}
        self.assertEqual(self.resolve(game=1).icon, self.art.pictures["sven"])
        self.assertFalse(self.known().sure)

    def test_dota_not_in_front_uses_the_saved_copy_and_counts_for_nothing(self):
        first = self.resolve(OFF, later=0).icon
        self.screen.client, self.tiles.picture = None, None
        for _ in range(3):
            self.assertEqual(self.resolve(OFF).icon, first)
        self.assertIsNone(self.known().held)

    def test_a_grey_copy_does_not_replace_a_saved_colour_copy(self):
        colour = self.resolve(OFF, later=0).icon
        self.tiles.picture = topbar_copy(UNKNOWN).convert("L").convert("RGB")     # the hero died
        grey = self.resolve(OFF).icon
        self.assertNotEqual(grey, colour)                     # what the tile shows now, as before
        self.covering = {"tile"}
        self.assertEqual(self.resolve(OFF).icon, colour)

    def test_a_copy_without_the_players_colour_above_it_does_not_replace_a_saved_tile(self):
        tile = self.resolve(OFF, later=0).icon
        self.screen.strip_slot, self.tiles.picture = None, hero_art("tiny")       # some other screen
        self.resolve(OFF)
        self.covering = {"tile"}
        self.assertEqual(self.resolve(OFF).icon, tile)

    def test_without_any_strip_a_copy_is_still_saved(self):
        self.screen.strip_slot = None
        first = self.resolve(OFF, later=0).icon
        self.covering = {"tile"}
        self.assertEqual(self.resolve(OFF).icon, first)

    def test_another_hero_in_the_seat_forgets_the_saved_copy(self):
        self.resolve(OFF, hero="npc_dota_hero_drow_ranger", later=0)
        self.covering = {"tile"}
        self.assertIsNone(self.resolve(OFF, hero="npc_dota_hero_sniper").icon)


class KeptCopyTests(Table):
    def test_two_matching_colour_copies_keep_it_and_nothing_is_copied_again(self):
        for cfg in (CFG, OFF):
            with self.subTest(art=cfg["download_hero_art"]):
                self.setUp()
                self.screen.strip = strip(SEAT)               # the chat line is this player's too
                self.resolve(cfg, later=0)
                self.assertIsNone(self.known().held)
                kept = self.resolve(cfg).icon
                self.assertIsNotNone(self.known().held)
                copies, lines = self.tiles.copies, self.screen.grabs
                self.tiles.picture, self.covering = topbar_copy("tiny"), {"tile"}
                for _ in range(3):
                    self.assertEqual(self.resolve(cfg).icon, kept)
                self.assertEqual((self.tiles.copies, self.screen.grabs), (copies, lines))

    def test_the_first_message_already_has_a_picture(self):
        self.assertIsNotNone(self.resolve(later=0).icon)

    def test_not_before_the_horn(self):
        for _ in range(4):
            self.resolve(game=None)
        self.assertIsNone(self.known().held)
        self.resolve(game=1)                                  # the first copy after the horn is one, not two
        self.assertIsNone(self.known().held)

    def test_two_copies_made_at_nearly_the_same_moment_are_not_enough(self):
        self.resolve(later=0)
        self.resolve(later=KEEP_AFTER_SECONDS - 1)
        self.assertIsNone(self.known().held)
        self.resolve(later=1)                                 # measured from the first of the two
        self.assertIsNotNone(self.known().held)

    def test_grey_copies_are_never_kept(self):
        self.tiles.picture = topbar_copy(UNKNOWN).convert("L").convert("RGB")
        for _ in range(4):
            self.resolve()
        self.assertIsNone(self.known().held)

    def test_a_dead_hero_between_two_colour_copies_changes_nothing(self):
        self.resolve()
        self.tiles.picture = topbar_copy(UNKNOWN).convert("L").convert("RGB")
        self.resolve()
        self.tiles.picture = topbar_copy(UNKNOWN)
        self.resolve()
        self.assertEqual(self.known().held, as_png(topbar_copy(UNKNOWN)))

    def test_copies_that_differ_are_not_kept_until_two_agree(self):
        for name in (UNKNOWN, "sniper", UNKNOWN, "sniper"):     # neither has a downloaded picture
            self.tiles.picture = topbar_copy(name)
            self.resolve()
        self.assertIsNone(self.known().held)
        self.resolve()
        self.assertEqual(self.known().held, as_png(topbar_copy("sniper")))

    def test_the_same_picture_much_darker_does_not_count_as_the_same(self):
        self.resolve()
        self.tiles.picture = ImageEnhance.Brightness(topbar_copy(UNKNOWN)).enhance(0.6)
        self.resolve()
        self.assertIsNone(self.known().held)

    def test_a_tile_without_the_players_colour_above_it_is_not_kept(self):
        for slot in (None, SEAT + 1):
            with self.subTest(slot=slot):
                self.setUp()
                self.screen.strip_slot = slot
                for _ in range(4):
                    self.resolve()
                self.assertIsNone(self.known().held)

    def test_a_new_game_or_a_new_hero_starts_again(self):
        self.resolve()
        self.resolve()
        self.assertIsNotNone(self.known().held)
        self.tiles.picture = topbar_copy("tiny")
        self.assertEqual(self.resolve(OFF, game=2).icon, as_png(topbar_copy("tiny")))
        self.assertIsNone(self.known().held)
        self.resolve(OFF, game=2, hero="npc_dota_hero_drow_ranger")
        self.resolve(OFF, game=2, hero="npc_dota_hero_drow_ranger")
        self.assertIsNotNone(self.known().held)
        self.resolve(OFF, game=2, hero="npc_dota_hero_sniper")
        self.assertIsNone(self.known().held)

    def test_a_copy_that_shows_a_downloaded_picture_is_confirmed_not_kept_as_a_copy(self):
        self.tiles.picture = topbar_copy("sven")
        self.assertEqual(self.resolve().icon, self.art.pictures["sven"])
        self.resolve()
        self.assertEqual((self.known().sure, self.known().held), ("sven", None))

    def test_a_copy_that_only_resembles_a_downloaded_picture_shows_it_and_is_not_kept(self):
        self.tiles.picture = topbar_copy("sven")
        self.resolve(game=None)                               # recognised once
        with mock.patch.object(self.reader.matcher, "identify", return_value=("", 0.75)), \
                mock.patch.object(self.reader.matcher, "resembles", return_value=True):
            for _ in range(3):
                self.assertEqual(self.resolve().icon, self.art.pictures["sven"])
        self.assertIsNone(self.known().held)

    def test_two_chat_lines_keep_the_chat_copy_when_the_tile_is_covered(self):
        self.covering, self.screen.strip = {"tile"}, strip(SEAT)
        for cfg in (CFG, OFF):
            with self.subTest(art=cfg["download_hero_art"]):
                self.reader._known.clear()
                self.resolve(cfg)
                kept = self.resolve(cfg).icon
                self.assertEqual(self.known().held_kind, heromatch.CHAT)
                lines = self.screen.grabs
                self.assertEqual(self.resolve(cfg).icon, kept)
                self.assertEqual(self.screen.grabs, lines)

    def test_a_kept_chat_copy_still_lets_the_tile_be_compared_once(self):
        self.covering, self.screen.strip = {"tile"}, strip(SEAT)
        self.resolve()
        self.resolve()
        self.covering, self.tiles.picture = set(), topbar_copy("sven")
        self.assertEqual(self.resolve().icon, self.art.pictures["sven"])

    def test_a_kept_chat_copy_tries_the_tile_only_until_it_was_copied_once(self):
        self.covering, self.screen.strip = {"tile"}, strip(SEAT)
        self.resolve()
        self.resolve()
        self.covering = set()
        self.resolve()
        copies = self.tiles.copies
        self.resolve()
        self.assertEqual(self.tiles.copies, copies)

    def test_a_kept_top_bar_copy_still_lets_the_chat_line_be_compared_once(self):
        self.resolve()
        self.resolve()
        self.screen.strip, self.screen.portrait = strip(SEAT), chat_copy("lion")
        self.assertEqual(self.resolve().icon, self.art.pictures["lion"])
        self.assertEqual(self.known().sure, "lion")

    def test_that_one_chat_comparison_is_the_only_one(self):
        self.resolve()
        self.resolve()
        self.screen.strip = strip(SEAT)                       # a hero without a picture: nothing to find
        self.resolve()
        lines = self.screen.grabs
        for _ in range(3):
            self.resolve()
        self.assertEqual(self.screen.grabs, lines)

    def test_a_kept_copy_is_compared_again_in_memory_when_more_pictures_arrive(self):
        self.tiles.picture = topbar_copy("sven")
        late = self.art.pictures.pop("sven")                  # still downloading
        self.resolve()
        self.resolve()
        self.assertIsNotNone(self.known().held)
        copies = self.tiles.copies
        self.art.pictures["sven"] = late
        self.assertEqual(self.resolve().icon, late)
        self.assertEqual((self.tiles.copies, self.known().sure), (copies, "sven"))

    def test_switching_pictures_on_compares_the_kept_copy(self):
        self.tiles.picture = topbar_copy("sven")
        self.resolve(OFF)
        self.resolve(OFF)
        self.assertEqual(self.resolve(CFG).icon, self.art.pictures["sven"])

    def test_nothing_is_compared_again_while_the_pictures_are_the_same(self):
        self.resolve()
        self.resolve()
        with mock.patch.object(self.reader.matcher, "identify") as identify:
            self.resolve()
            self.resolve()
        identify.assert_not_called()


class VoicePictureTests(Table):
    def test_a_voice_line_uses_the_kept_copy_then_the_tile_then_the_saved_copy(self):
        self.screen.strip = strip(5)
        self.assertEqual(self.reader.voice_picture("42", SEAT, OFF, 1), as_png(topbar_copy(UNKNOWN)))
        self.covering = {"tile"}
        self.assertEqual(self.reader.voice_picture("42", SEAT, OFF, 1), as_png(topbar_copy(UNKNOWN)))
        self.assertIsNone(self.reader.voice_picture("42", SEAT, OFF, 2))
        self.covering = set()
        self.resolve(OFF)
        self.resolve(OFF)
        self.tiles.picture = topbar_copy("tiny")
        self.assertEqual(self.reader.voice_picture("42", SEAT, OFF, 1), as_png(topbar_copy(UNKNOWN)))
        self.assertIsNone(self.reader.kept_picture("42", SEAT, OFF, 2))

    def test_a_kept_picture_matches_what_the_chat_lines_show(self):
        self.screen.strip = strip(SEAT)
        self.resolve()
        shown = self.resolve().icon
        self.assertEqual(self.reader.kept_picture("42", SEAT, CFG, 1), shown)

    def test_a_wrong_seat_has_no_voice_picture(self):
        for seat in (None, -1, 10, "3"):
            self.assertIsNone(self.reader.voice_picture("42", seat, CFG, 1))

    def test_the_engine_asks_the_speaker_reader(self):
        engine = bare_engine()
        engine.cfg["voice_skip_langs"] = []
        engine.gsi = types.SimpleNamespace(match_id="42", picture_game=3, local_seat=None)
        engine.speakers = mock.Mock()
        engine.speakers.voice_picture.return_value = b"kept"
        with mock.patch.object(core, "translate_chat", return_value=("hi", "ru")), \
                mock.patch.object(core.Engine, "_record", return_value={}) as record, \
                mock.patch.object(core.Engine, "_show"):
            engine.on_voice_text("privet", "ru", [SEAT])
        engine.speakers.voice_picture.assert_called_once_with("42", SEAT, engine.cfg, 3)
        self.assertEqual(record.call_args.kwargs["icon"], b"kept")


class TopBarLogTests(Table):
    def logged(self, *steps, level="INFO"):
        with self.assertLogs("app.speakers", level) as logs:
            for step in steps:
                step()
        return [line for line in logs.output if "top bar, player" in line or "top bar: " in line]

    def reasons(self, setup, cfg=CFG, game=1):
        setup()
        return self.logged(*[lambda: self.resolve(cfg, game=game)] * 3)

    def test_each_reason_is_said_once_per_player(self):
        def covered():
            self.covering = {"tile"}

        def behind():
            self.screen.client, self.tiles.picture = None, None

        def blank():
            self.tiles.picture = None

        def grey():
            self.tiles.picture = topbar_copy(UNKNOWN).convert("L").convert("RGB")

        def bare():
            self.screen.strip_slot = None

        def unknown():
            pass

        for setup, words in ((covered, "overlay is drawn over"), (behind, "not the window in front"),
                             (blank, "blank or dark"), (grey, "grey"), (bare, "no strip in the player's colour"),
                             (unknown, "matches no downloaded picture (best ")):
            with self.subTest(words=words):
                self.setUp()
                lines = self.reasons(lambda: setup())
                self.assertEqual(len(lines), 1, lines)
                self.assertIn(words, lines[0])
                self.assertIn(f"player {SEAT}", lines[0])

    def test_no_downloaded_pictures_yet(self):
        self.art.pictures.clear()
        self.assertIn("no pictures are downloaded yet", self.reasons(lambda: None)[0])

    def test_a_tile_that_shows_another_hero_than_gsi_named(self):
        self.tiles.picture = topbar_copy("sven")
        self.art.get = lambda hero, **_kw: None               # no picture saved for the named hero
        lines = self.logged(lambda: self.resolve(hero="npc_dota_hero_axe"))
        self.assertIn("does not show the hero GSI named", lines[0])

    def test_a_new_reason_is_said_as_well(self):
        self.screen.strip = strip(SEAT)                       # there is a picture either way
        lines = self.logged(lambda: self.resolve(game=None), lambda: self.covering.add("tile"),
                            lambda: self.resolve(game=None), lambda: self.resolve(game=None))
        self.assertEqual(len(lines), 2, lines)

    def test_nothing_is_said_when_the_top_bar_was_enough(self):
        self.tiles.picture = topbar_copy("sven")
        with mock.patch.object(self.reader, "_note_top") as note:
            self.resolve()
        note.assert_not_called()

    def test_nothing_is_said_about_a_grey_or_bare_tile_that_still_showed_a_downloaded_picture(self):
        self.tiles.picture = topbar_copy("sven")
        self.screen.strip_slot = None
        with mock.patch.object(self.reader, "_note_top") as note:
            self.resolve()
        note.assert_not_called()

    def test_another_score_is_not_another_reason(self):
        lines = []
        with self.assertLogs("app.speakers", "INFO") as logs:
            for score in (0.51, 0.62, 0.44):
                with mock.patch.object(self.reader.matcher, "identify", return_value=("", score)):
                    self.resolve(game=None)
        lines = [line for line in logs.output if "matches no downloaded picture" in line]
        self.assertEqual(len(lines), 1, logs.output)

    def test_the_log_names_no_hero(self):
        self.tiles.picture = topbar_copy("sven")
        self.covering = set()
        with self.assertLogs("app.speakers", "INFO") as logs:
            self.resolve()
            self.tiles.picture = topbar_copy(UNKNOWN)
            self.reader._known.clear()
            self.resolve(hero="npc_dota_hero_drow_ranger")
            self.resolve(hero="npc_dota_hero_drow_ranger")
        text = "\n".join(logs.output)
        self.assertIn("kept", text)
        for name in (*HEROES, UNKNOWN):
            self.assertNotIn(name, text)


class PictureHelperTests(unittest.TestCase):
    def test_every_player_colour_is_recognised_in_its_own_strip_only(self):
        for slot in range(10):
            for other in range(10):
                self.assertEqual(names.has_player_colour(marker(slot), other), slot == other, (slot, other))
        for colour in ((40, 40, 40), (0, 0, 0), (250, 250, 250)):
            self.assertFalse(names.has_player_colour(Image.new("RGB", (32, 2), colour), 0))
        self.assertFalse(names.has_player_colour(marker(0), 10))

    def test_most_of_the_strip_must_have_the_colour(self):
        image = Image.new("RGB", (10, 1), (30, 30, 30))
        image.paste(SLOT_COLORS[0][1], (0, 0, 5, 1))
        self.assertFalse(names.has_player_colour(image, 0))
        image.paste(SLOT_COLORS[0][1], (0, 0, 6, 1))
        self.assertTrue(names.has_player_colour(image, 0))

    def test_the_strip_lies_just_above_the_tile_at_every_size(self):
        for height in (720, 768, 900, 1080, 1440, 2160):
            client = (100, 50, height * 16 // 9, height)
            for seat in (0, 4, 5, 9):
                tile = portraits.tile_box(seat, client, portraits.DEFAULT_TOPBAR)
                box = portraits.marker_box(seat, client, portraits.DEFAULT_TOPBAR)
                self.assertTrue(client[1] <= box[1] < box[3] <= tile[1], (height, seat, box, tile))
                self.assertTrue(tile[0] < box[0] < box[2] < tile[2], (height, seat, box, tile))
                self.assertLessEqual(box[3] - client[1], round(3 * height / 1080), height)
        self.assertIsNone(portraits.marker_box(0, (0, 0, 1920, 1080), {**portraits.DEFAULT_TOPBAR, "top": 0}))

    def test_a_drawn_top_bar_is_read_back_through_the_real_functions(self):
        screen = Image.new("RGB", (1920, 1080), (20, 20, 20))
        x0, y0, x1, y1 = portraits.tile_box(SEAT, (0, 0, 1920, 1080), portraits.DEFAULT_TOPBAR)
        screen.paste(SLOT_COLORS[SEAT][1], (x0, 0, x1, 4))
        with mock.patch.object(portraits.ImageGrab, "grab", lambda box, all_screens=True: screen.crop(box)):
            strip_image = portraits.capture_marker(SEAT, (0, 0, 1920, 1080))
        self.assertTrue(names.has_player_colour(strip_image, SEAT))

    def test_the_cache_answers_a_fresh_request_only_with_a_copy_made_now(self):
        cache = portraits.PortraitCache()
        with mock.patch.object(portraits, "capture", return_value=topbar_copy("axe")):
            first = cache.get("1", SEAT)
            self.assertEqual(cache.get("1", SEAT, fresh_only=True), first)
        with mock.patch.object(portraits, "capture", return_value=None):
            self.assertIsNone(cache.get("1", SEAT, fresh_only=True))
            self.assertEqual(cache.get("1", SEAT), first)

    def test_colour_and_sameness(self):
        axe = topbar_copy("axe")
        found = heromatch.fingerprint(axe, heromatch.TOPBAR)
        self.assertTrue(heromatch.same_picture(found, heromatch.fingerprint(axe.copy(), heromatch.TOPBAR)))
        self.assertFalse(heromatch.same_picture(found, heromatch.fingerprint(topbar_copy("bane"), heromatch.TOPBAR)))
        # the level badge is not part of the hero picture
        self.assertTrue(heromatch.same_picture(found, heromatch.fingerprint(topbar_copy("axe", badge=False),
                                                                            heromatch.TOPBAR)))
        self.assertIsNone(heromatch.fingerprint(axe.convert("L").convert("RGB"), heromatch.TOPBAR))
        self.assertIsNone(heromatch.fingerprint(Image.new("RGB", (56, 34), (200, 40, 40)), heromatch.TOPBAR))


def read(name: str) -> str:
    return (ROOT / "app" / "webui" / name).read_text(encoding="utf-8")


def lab(colour: str) -> tuple:
    parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in parts]
    xyz = ((.4124 * r + .3576 * g + .1805 * b) / .95047, .2126 * r + .7152 * g + .0722 * b,
           (.0193 * r + .1192 * g + .9505 * b) / 1.08883)
    fx, fy, fz = (v ** (1 / 3) if v > .008856 else 7.787 * v + 16 / 116 for v in xyz)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def apart(a: str, b: str) -> float:
    """How different two colours look (CIE76: about 2 is just visible)."""
    return math.dist(lab(a), lab(b))


def hue_and_strength(colour: str) -> tuple:
    _l, a, b = lab(colour)
    return math.degrees(math.atan2(b, a)) % 360, math.hypot(a, b)


class TwoColourThemeTests(unittest.TestCase):
    def setUp(self):
        css = read("ui.css")
        self.pairs = {n: (_theme(css, n)["--accent"], _theme(css, n)["--accent2"]) for n in ("dota", *THEMES)}

    def test_each_theme_is_two_clearly_different_colours(self):
        for name, (first, second) in self.pairs.items():
            with self.subTest(name):
                (h1, s1), (h2, s2) = hue_and_strength(first), hue_and_strength(second)
                gap = min(abs(h1 - h2), 360 - abs(h1 - h2))
                self.assertGreaterEqual(apart(first, second), 40)
                self.assertTrue(gap >= 35 or min(s1, s2) < 12, f"one colour: {gap:.0f} degrees apart")

    def test_no_two_themes_look_alike(self):
        for a, b in itertools.combinations(self.pairs, 2):
            with self.subTest(a + " " + b):
                self.assertGreaterEqual(max(apart(x, y) for x, y in zip(self.pairs[a], self.pairs[b])), 30)

    def test_the_pairs_that_were_too_similar_are_far_apart_now(self):
        for a, b in (("ti4", "ti9"), ("ti3", "ti8"), ("ti5", "ti15")):
            first, second = (apart(x, y) for x, y in zip(self.pairs[a], self.pairs[b]))
            self.assertGreaterEqual(max(first, second), 40, (a, b))

    def test_ti10_is_prestige_gold_on_silver(self):
        gold, silver = self.pairs["ti10"]
        hue, strength = hue_and_strength(gold)
        self.assertTrue(70 <= hue <= 95 and strength > 55, (hue, strength))
        self.assertLess(hue_and_strength(silver)[1], 12)

    def test_the_rims_carry_both_colours(self):
        derived = re.search(r'^:root:not\(\[data-accent="dota"\]\) \{(.*?)^\}', read("ui.css"), re.S | re.M).group(1)
        edge = re.search(r"--edge:(.*?);", derived, re.S).group(1)
        self.assertIn("var(--accent)", edge)
        self.assertIn("var(--ember-hot)", edge)


class ThemeDrawingTests(unittest.TestCase):
    def setUp(self):
        self.page, self.css = read("index.html"), read("ui.css")
        self.scene = self.page[self.page.index("<!-- scene:start"):self.page.index("<!-- scene:end")]

    def group(self, theme):
        start = self.scene.index(f'<g class="sc-{theme}">')
        after = re.compile(r'<g class="sc-(dota|ti\d+)">').search(self.scene, start + 10)
        return self.scene[start:after.start() if after else len(self.scene)]

    def test_every_theme_has_its_own_drawing(self):
        drawings = {}
        for theme in uischema.ACCENTS:
            self.assertEqual(self.scene.count(f'<g class="sc-{theme}">'), 1, theme)
            drawings[theme] = self.group(theme)
            self.assertGreater(len(drawings[theme]), 1500, theme)
        self.assertEqual(len(set(drawings.values())), len(drawings))

    def test_only_the_chosen_drawing_is_shown(self):
        for theme in THEMES:
            self.assertIn(f".sc-{theme} {{ display: none; }}", self.css)
        self.assertIn(".sc-dota { display: inline; }", self.css)
        self.assertIn(':root:not([data-accent="dota"]) .sc-dota { display: none; }', self.css)
        shown = set(re.findall(r':root\[data-accent="(ti\d+)"\] \.sc-(ti\d+)', self.css))
        self.assertEqual(shown, {(t, t) for t in THEMES})

    def test_every_colour_class_and_reference_in_the_drawings_exists(self):
        for cls in set(re.findall(r'class="([^"]+)"', self.scene)):
            if cls != "scene-art":
                self.assertRegex(self.css, r"(?m)(^|, )\." + re.escape(cls) + r"[ ,]", cls)
        ids = re.findall(r' id="([^"]+)"', self.page)
        self.assertEqual(len(ids), len(set(ids)))
        for ref in re.findall(r'url\(#([^)]+)\)', self.scene):
            self.assertIn(ref, ids)

    def test_the_drawings_need_nothing_from_outside_and_no_inline_style(self):
        for bad in ("style=", "<style", "<image", "<script", "<text", "<use", "href", "http:", "https:", "data:"):
            self.assertNotIn(bad, self.scene)

    def test_the_page_stays_small(self):
        self.assertLess(len(self.scene.encode()), 180_000)     # parsed on every start

    def test_the_drawing_in_the_page_is_the_generated_one(self):
        check = subprocess.run([sys.executable, str(ROOT / "tools" / "gen_scene.py"), "--check"], capture_output=True)
        self.assertEqual(check.returncode, 0, check.stderr)


class ReadmeContentTests(unittest.TestCase):
    """A README rewrite must not drop facts, name settings that do not exist, or let the two languages drift apart."""

    TEXT = {lang: (Path(__file__).resolve().parents[1] / name).read_text(encoding="utf-8")
            for lang, name in (("en", "README.md"), ("es", "README.es.md"))}
    FACTS = (
        "DotaChatTranslator.exe", "WebView2", "127.0.0.1", "gamestate_integration", "RegisterHotKey", "Ctrl+Enter",
        "Esc", "dota2.exe", "cdn.cloudflare.steamstatic.com", "SHA256SUMS.txt", "Get-FileHash", "53123",
        '"native_titlebar": true', "gemini_batch_workers", "winrt-", "requirements-voice.txt", "build.bat", "config.json",
        "history.db", "glossary.json", "app.log", "hero_art\\", "voice\\", "webview\\", "titlebar.pending", "startup:",
        "provider", "VAC", "MIT", "Silero", "Google", "MyMemory", "Gemini", "Claude", "ChatGPT", "Groq", "DeepSeek",
        "Mistral", "Grok", "OpenRouter", "Ollama", "LM Studio", "fastText", "CLD3", "Turbo", "Small", "NVIDIA", "PyPI",
        "Hugging Face", "Python 3.13", "tools/gen_webui_data.py", "The International", "CSV",
    )
    LABELS = ("sw_dota_style", "sw_hero_art", "sw_read_names", "sw_save_names", "sw_voice", "voice_use_gpu",
              "voice_open_folder", "voice_skip_title", "sw_overlay", "cb_voice_debug", "install", "uninstall", "detect",
              "browse", "test_capture", "ai_get_key", "ai_login_chatgpt", "ai_usage_page", "ai_connect_openrouter",
              "engine", "sec_compose", "sec_langdetect", "gsi_port")

    def test_both_languages_keep_the_facts(self):
        for lang, text in self.TEXT.items():
            missing = [fact for fact in self.FACTS if fact not in text]
            self.assertEqual(missing, [], lang)

    def test_the_settings_are_named_as_the_app_names_them(self):
        from app.i18n import STRINGS
        for lang, text in self.TEXT.items():
            for key in self.LABELS:
                label = STRINGS[lang][key].split(" (")[0]
                self.assertIn(label, text, f"{lang}: {key}")

    def test_the_two_languages_have_the_same_shape(self):
        shape = {}
        for lang, text in self.TEXT.items():
            shape[lang] = (
                [len(m) for m in re.findall(r"^(#{2,3}) ", text, re.M)],
                [name.replace("-es.webp", ".webp") for name in re.findall(r"\((docs/screenshots/[^)]+)\)", text)],
                text.count("<details>"), text.count("</details>"),
                len(re.findall(r"^\|", text, re.M)),
            )
        self.assertEqual(shape["en"][0], shape["es"][0])
        self.assertEqual(shape["en"][1], shape["es"][1])
        self.assertEqual(shape["en"][2], shape["en"][3])
        self.assertEqual(shape["es"][2], shape["es"][3])
        self.assertEqual(shape["es"][2], shape["en"][2] - 1)      # the file map is only in the English one
        self.assertEqual(shape["en"][4], shape["es"][4])

if __name__ == "__main__":
    unittest.main()
