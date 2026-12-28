"""v2.0.3: what the player reported after 2.0.2.

N1  a translated message is listed only once it was really sent (Enter pressed by the app, or seen in Dota's chat)
N2  the picture next to a speaker: the newest chat line, then the top bar, shown as the downloaded picture when the
    copy clearly matches one
N3  "Show" shows the saved API key (only on the click); clicking empty space no longer re-saves the accent colour
N4  Bex & Bogg is a known hero

All pictures here are made up by the test: no game artwork and no screenshot is part of the repository.
"""
import io
import json
import os
import random
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_engine_phase_a import bare_engine  # noqa: E402  (installs the platform stubs these modules need)
from test_v1_2_27 import NODE, make_api  # noqa: E402
from test_v1_2_30_parity import page  # noqa: E402

from PIL import Image, ImageDraw, ImageEnhance  # noqa: E402

from app import core, heroid, heromatch, names, portraits, translator, uiapi, uischema  # noqa: E402
from app.gsi import SLOT_COLORS, ChatMessage, GSIServer  # noqa: E402
from app.heroart import HeroArt  # noqa: E402
from app.speakers import SpeakerReader  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HEROES = ("axe", "bane", "lina", "lion", "luna", "puck", "sven", "tiny")


# --------------------------------------------------------------------------- made-up pictures
def hero_art(name: str, size=(128, 72)) -> Image.Image:
    """Coloured blocks, always the same for one name and unlike every other name's."""
    rnd = random.Random(name)
    picture = Image.new("RGB", size, tuple(rnd.randrange(40, 200) for _ in range(3)))
    draw = ImageDraw.Draw(picture)
    for _ in range(40):
        x, y = rnd.randrange(size[0]), rnd.randrange(size[1])
        w, h = rnd.randrange(8, size[0] // 2), rnd.randrange(8, size[1] // 2)
        draw.rectangle((x, y, x + w, y + h), fill=tuple(rnd.randrange(256) for _ in range(3)))
    return picture


def as_png(picture: Image.Image) -> bytes:
    out = io.BytesIO()
    picture.save(out, format="PNG")
    return out.getvalue()


def chat_copy(name: str) -> Image.Image:
    return hero_art(name).resize((38, 21), Image.BICUBIC)


def topbar_copy(name: str, badge: bool = True) -> Image.Image:
    art = hero_art(name)
    left, top, right, bottom = heromatch._TOPBAR_PART
    tile = art.resize((58, 34), Image.BICUBIC, box=(left * 128, top * 72, right * 128, bottom * 72))
    draw = ImageDraw.Draw(tile)
    draw.rectangle((0, 0, 57, 1), fill=(51, 117, 255))           # the player-colour strip
    if badge:
        draw.ellipse((0, 20, 20, 34), fill=(200, 170, 60))       # a level badge over the lower left corner
    return tile


class FakeArt:
    """What HeroMatcher and SpeakerReader use of app/heroart.py."""

    def __init__(self, heroes=HEROES):
        self.pictures = {name: as_png(hero_art(name)) for name in heroes}
        self.stamp = dict.fromkeys(self.pictures, 1)
        self.asked = []

    def saved(self):
        return [(name, self.stamp[name]) for name in self.pictures]

    def picture(self, name):
        return self.pictures.get(name)

    def get(self, hero, *, download_missing=True):
        self.asked.append(hero)
        return self.pictures.get(hero)


def strip(slot: int) -> Image.Image:
    """A name strip whose "name" is in this player's colour, with the black shadow real chat text has."""
    image = Image.new("RGB", (330, 24), (30, 30, 30))
    draw = ImageDraw.Draw(image)
    colour = SLOT_COLORS[slot][1]
    for x in range(10, 60, 7):
        draw.rectangle((x + 1, 7, x + 4, 19), fill=(0, 0, 0))
        draw.rectangle((x, 6, x + 3, 18), fill=colour)
    return image


class Screen:
    def __init__(self, portrait: Image.Image, slot: int = 2):
        self.portrait, self.strip, self.client, self.grabs = portrait, strip(slot), (0, 0, 1920, 1080), 0

    def foreground_client(self):
        return self.client

    def name_strip_box(self, _client):
        return "strip"

    def chat_portrait_box(self, _client):
        return "portrait"

    def grab_chat_line(self, _client):
        self.grabs += 1
        return self.portrait, self.strip

    def looks_like_a_picture(self, img):
        return portraits.looks_like_a_picture(img)

    def grab(self, box, slack=0):
        return self.strip, box


class Cache:
    def __init__(self, crop=None):
        self.crop = crop

    def get(self, *_a, **_kw):
        return self.crop


def speaker_reader(screen, art, crop=None):
    return SpeakerReader(Cache(crop), None, screen=screen, art=art)


CFG = {"show_hero_icons": True, "download_hero_art": True, "read_speaker_names": False}


# --------------------------------------------------------------------------- N1
class SentMessageTests(unittest.TestCase):
    def setUp(self):
        self.engine = bare_engine()
        self.engine.cfg["compose_enabled"] = True
        self.engine.gsi = types.SimpleNamespace(match_id="42", local_seat=0)
        self.records = []
        for patcher in (mock.patch.object(core.Engine, "_record", self.record),
                        mock.patch.object(core.Engine, "_show"),
                        mock.patch.object(core.Engine, "show_sent_on_overlay")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.drawn = core.Engine.show_sent_on_overlay

    def record(self, *args, **_kw):
        rec = dict(zip(("direction", "match_id", "channel", "player_id", "src_lang", "tgt_lang", "original",
                        "translated"), args))
        self.records.append(rec)
        return rec

    def compose(self, text="hola", translated="hello", mode="copy"):
        with mock.patch.object(core, "translate_chat", return_value=(translated, "es")):
            self.engine.compose(text, "en", mode)
            kind, (draft, asked) = self.engine.events.get(timeout=3)
        self.assertEqual((kind, asked), ("composed", mode))
        return draft

    def say(self, text="hello", player=0, channel="all", match="42"):
        self.engine.on_message(ChatMessage(text=text, player_id=player, channel=channel, match_id=match))

    def test_copying_a_translation_lists_and_counts_nothing(self):
        self.compose()
        self.assertEqual((self.records, self.engine.stats["out"]), ([], 0))
        self.drawn.assert_not_called()

    def test_the_echo_lists_it_once_with_the_channel_it_was_said_in(self):
        self.compose()
        self.say(channel="team")
        self.assertEqual(len(self.records), 1)
        rec = self.records[0]
        self.assertEqual((rec["direction"], rec["channel"], rec["original"], rec["translated"], rec["player_id"]),
                         ("out", "team", "hola", "hello", None))
        self.assertEqual(self.engine.stats["out"], 1)
        self.drawn.assert_not_called()                      # pasted by hand: Dota shows the line itself
        self.engine._incoming_order.issue.assert_not_called()   # and it is not translated back
        self.assertEqual(self.engine.sent, {})

    def test_the_apps_own_enter_lists_it_and_the_echo_adds_nothing(self):
        draft = self.compose(mode="team")
        self.engine.confirm_sent(draft)
        self.assertEqual([(r["channel"], r["match_id"]) for r in self.records], [("team", "42")])
        self.drawn.assert_called_once()
        self.say(channel="team")
        self.assertEqual((len(self.records), self.engine.stats["out"]), (1, 1))
        self.engine._incoming_order.issue.assert_not_called()

    def test_an_echo_that_arrives_before_the_confirmation_counts_once(self):
        draft = self.compose(mode="all")
        self.say()
        self.engine.confirm_sent(draft)
        self.assertEqual((len(self.records), self.engine.stats["out"]), (1, 1))
        self.drawn.assert_called_once()                     # written in the in-game box: drawn on the overlay

    def test_another_player_saying_the_same_words_does_not_send_your_draft(self):
        self.compose()
        self.say(player=3)
        self.assertEqual(self.records, [])
        self.engine._incoming_order.issue.assert_called_once()   # their line is translated as usual
        self.say(player=0)
        self.assertEqual(len(self.records), 1)

    def test_without_a_known_seat_the_text_decides(self):
        self.engine.gsi.local_seat = None
        self.compose()
        self.say(player=7)
        self.assertEqual(len(self.records), 1)

    def test_how_long_a_message_is_waited_for(self):
        now = time.time()
        with mock.patch.object(core.time, "time", return_value=now):
            self.compose(translated="copied")
            draft = self.compose(translated="entered", mode="team")
            self.engine.confirm_sent(draft)
        with mock.patch.object(core.time, "time", return_value=now + core.ECHO_SECONDS + 1):
            self.say("entered")                             # too late: it is an ordinary line by now
            self.engine._incoming_order.issue.assert_called_once()
            self.say("copied")                              # a copy may be pasted much later
        self.assertEqual([r["translated"] for r in self.records], ["entered", "copied"])
        with mock.patch.object(core.time, "time", return_value=now):
            self.compose(translated="forgotten")
        with mock.patch.object(core.time, "time", return_value=now + core.COPY_ECHO_SECONDS + 1):
            self.say("forgotten")
        self.assertEqual(len(self.records), 2)

    def test_translating_the_same_text_again_replaces_the_unsent_draft(self):
        self.compose(text="uno")
        self.compose(text="dos")
        self.assertEqual(sum(map(len, self.engine.sent.values())), 1)
        self.say()
        self.assertEqual([r["original"] for r in self.records], ["dos"])
        self.say()                                          # a second time: a line like any other
        self.assertEqual(len(self.records), 1)

    def test_the_same_message_sent_twice_is_listed_twice(self):
        first = self.compose(mode="team")
        self.engine.confirm_sent(first)
        second = self.compose(mode="team")
        self.engine.confirm_sent(second)
        self.say(channel="team")
        self.say(channel="team")
        self.assertEqual((len(self.records), self.engine.stats["out"]), (2, 2))
        self.engine._incoming_order.issue.assert_not_called()

    def test_the_wait_list_is_bounded_and_drops_the_oldest(self):
        for n in range(core.MAX_AWAITING_ECHO + 3):
            self.engine._await_echo({"translated": f"m{n}"})
        self.assertEqual(sum(map(len, self.engine.sent.values())), core.MAX_AWAITING_ECHO)
        self.assertNotIn("m0", self.engine.sent)
        self.assertIn(f"m{core.MAX_AWAITING_ECHO + 2}", self.engine.sent)


class LocalSeatTests(unittest.TestCase):
    def setUp(self):
        self.gsi = GSIServer(0, lambda _m: None)

    def handle(self, player=None, match="1"):
        payload = {"map": {"matchid": match}}
        if player is not None:
            payload["player"] = player
        self.gsi.handle(payload)
        return self.gsi.local_seat

    def test_player_mode_gives_your_seat(self):
        self.assertEqual(self.handle({"team_name": "radiant", "team_slot": 2}), 2)
        self.assertEqual(self.handle({"team_name": "dire", "team_slot": 2}), 7)
        self.assertEqual(self.handle(), 7)                  # a payload without the section changes nothing

    def test_a_new_match_forgets_it(self):
        self.handle({"team_name": "radiant", "team_slot": 1})
        self.assertIsNone(self.handle(match="2"))

    def test_spectators_and_guesses_give_none(self):
        self.assertIsNone(self.handle({"team2": {"player0": {"name": "x"}}}))
        self.assertIsNone(self.handle({"player_slot": 4}))  # not Dota's own seat number: not relied upon


# --------------------------------------------------------------------------- N2
class SavedPicturesTests(unittest.TestCase):
    def test_only_hero_files_are_listed_and_reading_never_downloads(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "axe.png").write_bytes(as_png(hero_art("axe")))
            (folder / "notes.txt").write_text("x")
            (folder / "Not A Hero.png").write_bytes(b"x")
            fetch = mock.Mock()
            art = HeroArt(folder, fetch=fetch, spawn=lambda job: job())
            self.assertEqual([name for name, _stamp in art.saved()], ["axe"])
            self.assertTrue(art.picture("axe").startswith(b"\x89PNG"))
            self.assertIsNone(art.picture("bane"))
            self.assertIsNone(art.picture("../axe"))
            fetch.assert_not_called()
        self.assertEqual(HeroArt(Path("/no/such/folder")).saved(), [])


class MatcherTests(unittest.TestCase):
    def setUp(self):
        self.art = FakeArt()
        self.matcher = heromatch.HeroMatcher(self.art)

    def test_every_hero_is_found_in_a_chat_line_and_in_the_top_bar(self):
        for name in HEROES:
            self.assertEqual(self.matcher.identify(chat_copy(name), heromatch.CHAT)[0], name)
            self.assertEqual(self.matcher.identify(topbar_copy(name), heromatch.TOPBAR)[0], name)

    def test_a_darker_or_smaller_copy_still_matches(self):
        dim = ImageEnhance.Brightness(chat_copy("lina")).enhance(0.55)
        self.assertEqual(self.matcher.identify(dim, heromatch.CHAT)[0], "lina")
        small = chat_copy("lina").resize((22, 12), Image.BICUBIC)
        self.assertEqual(self.matcher.identify(small, heromatch.CHAT)[0], "lina")

    def test_a_hero_without_a_saved_picture_matches_nothing(self):
        hero, score = self.matcher.identify(chat_copy("somebody_new"), heromatch.CHAT)
        self.assertEqual(hero, "")
        self.assertLess(score, heromatch.MIN_SCORE)

    def test_two_pictures_that_look_alike_are_not_guessed_between(self):
        self.art.pictures["axe_twin"], self.art.stamp["axe_twin"] = self.art.pictures["axe"], 1
        self.assertEqual(self.matcher.identify(chat_copy("axe"), heromatch.CHAT)[0], "")

    def test_a_flat_copy_and_an_empty_folder_match_nothing(self):
        self.assertEqual(self.matcher.identify(Image.new("RGB", (38, 21), (90, 90, 90)), heromatch.CHAT), ("", 0.0))
        self.assertEqual(heromatch.HeroMatcher(FakeArt(())).identify(chat_copy("axe"), heromatch.CHAT)[0], "")

    def test_a_replaced_picture_is_read_again(self):
        self.assertEqual(self.matcher.identify(chat_copy("axe"), heromatch.CHAT)[0], "axe")
        self.art.pictures["axe"], self.art.stamp["axe"] = as_png(hero_art("other")), 2
        self.assertEqual(self.matcher.identify(chat_copy("axe"), heromatch.CHAT)[0], "")

    def test_an_unreadable_file_is_skipped(self):
        self.art.pictures["broken"], self.art.stamp["broken"] = b"not a picture", 1
        self.assertEqual(self.matcher.identify(chat_copy("sven"), heromatch.CHAT)[0], "sven")

    def test_resembles_is_looser_than_identify_but_not_blind(self):
        noise = Image.effect_noise((38, 21), 90).convert("RGB")
        faded = Image.blend(chat_copy("puck"), noise, 0.45)
        score = heromatch.similarity(heromatch.vector(faded, heromatch.CHAT),
                                     heromatch.vector(hero_art("puck"), heromatch.CHAT))
        self.assertEqual(self.matcher.resembles(faded, heromatch.CHAT, "puck"), score >= heromatch.KEEP_SCORE)
        self.assertFalse(self.matcher.resembles(chat_copy("puck"), heromatch.CHAT, "tiny"))
        self.assertFalse(self.matcher.resembles(chat_copy("puck"), heromatch.CHAT, "missing"))


class SpeakerPictureTests(unittest.TestCase):
    def test_a_recognised_chat_line_shows_the_downloaded_picture(self):
        art = FakeArt()
        reader = speaker_reader(Screen(chat_copy("lion")), art)
        self.assertEqual(reader.resolve("1", 2, CFG).icon, art.pictures["lion"])

    def test_with_downloads_off_the_screen_copy_is_shown(self):
        art, screen = FakeArt(), Screen(chat_copy("lion"))
        reader = speaker_reader(screen, art)
        off = dict(CFG, download_hero_art=False)
        self.assertEqual(reader.resolve("1", 2, off).icon, portraits.to_png(screen.portrait))
        # switched off after a match: the recognised picture is not shown either
        reader.resolve("1", 2, CFG)
        screen.strip = strip(7)                             # somebody else's line is the newest now
        self.assertEqual(reader.resolve("1", 2, off).icon, portraits.to_png(screen.portrait))
        self.assertEqual(reader.resolve("1", 2, CFG).icon, art.pictures["lion"])

    def test_an_unrecognised_portrait_is_shown_as_copied(self):
        screen = Screen(chat_copy("somebody_new"))
        self.assertEqual(speaker_reader(screen, FakeArt()).resolve("1", 2, CFG).icon,
                         portraits.to_png(screen.portrait))

    def test_somebody_elses_line_falls_back_to_the_top_bar_and_that_is_compared_too(self):
        art = FakeArt()
        reader = speaker_reader(Screen(chat_copy("lion"), slot=7), art, crop=as_png(topbar_copy("luna")))
        self.assertEqual(reader.resolve("1", 2, CFG).icon, art.pictures["luna"])
        unknown = as_png(topbar_copy("somebody_new"))
        reader = speaker_reader(Screen(chat_copy("lion"), slot=7), art, crop=unknown)
        self.assertEqual(reader.resolve("1", 2, CFG).icon, unknown)

    def test_a_hero_named_by_gsi_needs_no_screen_copy(self):
        art, screen = FakeArt(), Screen(chat_copy("lion"))
        speaker = speaker_reader(screen, art).resolve("1", 2, CFG, hero="sven")
        self.assertEqual((speaker.icon, screen.grabs), (art.pictures["sven"], 0))

    def test_a_named_hero_without_a_saved_picture_uses_the_chat_line(self):
        screen = Screen(chat_copy("somebody_new"))
        self.assertEqual(speaker_reader(screen, FakeArt()).resolve("1", 2, CFG, hero="bex").icon,
                         portraits.to_png(screen.portrait))

    def test_a_recognised_player_keeps_the_picture_when_the_line_gets_fainter(self):
        art, screen = FakeArt(), Screen(chat_copy("tiny"))   # game=None: heroes can still change
        reader = speaker_reader(screen, art)
        reader.resolve("1", 2, CFG, game=None)
        reader.matcher.identify = mock.Mock(return_value=("", 0.75))
        reader.matcher.resembles = mock.Mock(return_value=True)
        self.assertEqual(reader.resolve("1", 2, CFG, game=None).icon, art.pictures["tiny"])
        reader.matcher.resembles.return_value = False       # a different picture: do not keep showing the old hero
        screen.portrait = chat_copy("somebody_new")
        self.assertEqual(reader.resolve("1", 2, CFG, game=None).icon, portraits.to_png(screen.portrait))

    def test_a_failing_comparison_still_shows_the_copy(self):
        screen = Screen(chat_copy("lion"))
        reader = speaker_reader(screen, FakeArt())
        reader.matcher.identify = mock.Mock(side_effect=RuntimeError("boom"))
        self.assertEqual(reader.resolve("1", 2, CFG).icon, portraits.to_png(screen.portrait))

    def test_why_there_is_no_picture_is_logged_once_without_names(self):
        screen = Screen(chat_copy("lion"))
        screen.client = None
        reader = speaker_reader(screen, FakeArt())
        with self.assertLogs("app.speakers", "INFO") as logs:
            reader.resolve("1", 2, CFG, name="SecretName")
            reader.resolve("1", 2, CFG, name="SecretName")
        self.assertEqual(len(logs.output), 1)
        self.assertIn("not the window in front", logs.output[0])
        self.assertNotIn("SecretName", logs.output[0])


class ChatLineGeometryTests(unittest.TestCase):
    def test_one_grab_gives_the_hero_picture_inside_the_frame_and_the_name_strip(self):
        for client in ((0, 0, 1920, 1080), (100, 50, 2560, 1440), (0, 0, 3440, 1440), (0, 0, 1280, 720)):
            screen = Image.new("RGB", (client[0] + client[2], client[1] + client[3]), (0, 0, 0))
            draw = ImageDraw.Draw(screen)
            art = [round(v) for v in portraits.units_box(client, *portraits.CHAT_ART)]
            strip_box = [round(v) for v in portraits.name_strip_box(client)]
            draw.rectangle((art[0], art[1], art[2] - 1, art[3] - 1), fill=(0, 200, 0))
            draw.rectangle((strip_box[0], strip_box[1], strip_box[2] - 1, strip_box[3] - 1), fill=(0, 0, 200))
            grabbed = mock.Mock(side_effect=lambda box, slack=0, s=screen: (
                s.crop(tuple(int(v) for v in box)), tuple(v - int(box[i % 2]) for i, v in enumerate(box))))
            with mock.patch.object(portraits, "grab", grabbed):
                portrait, strip_image = portraits.grab_chat_line(client)
            self.assertEqual(grabbed.call_count, 1, client)
            middle = portrait.getpixel((portrait.width // 2, portrait.height // 2))
            self.assertEqual(middle, (0, 200, 0), client)
            self.assertGreaterEqual(portrait.width, 38)
            self.assertEqual(strip_image.getpixel((strip_image.width // 2, strip_image.height // 2)), (0, 0, 200), client)

    def test_nothing_is_returned_when_the_screen_cannot_be_copied(self):
        with mock.patch.object(portraits, "grab", return_value=None):
            self.assertIsNone(portraits.grab_chat_line((0, 0, 1920, 1080)))


class NameColourTests(unittest.TestCase):
    """With the chat closed the line has no background: parts of the map are close to some player colours."""

    def test_the_name_colour_counts_only_beside_the_text_shadow(self):
        olive = tuple(int(SLOT_COLORS[6][1][i:i + 2], 16) for i in (1, 3, 5))
        grass = Image.new("RGB", (330, 24), olive)          # a patch of ground in exactly that colour
        self.assertFalse(names.belongs_to(names.colour_counts(grass), 6))
        image = grass.copy()
        image.paste(strip(0).crop((0, 0, 80, 24)), (0, 0))  # a blue name over it
        self.assertTrue(names.belongs_to(names.colour_counts(image), 0))
        self.assertFalse(names.belongs_to(names.colour_counts(image), 6))

    def test_a_dim_likeness_of_a_colour_does_not_count(self):
        red, green, blue = (int(SLOT_COLORS[2][1][i:i + 2], 16) for i in (1, 3, 5))
        image = strip(2)
        draw = ImageDraw.Draw(image)
        for x in range(10, 60, 7):
            draw.rectangle((x, 6, x + 3, 18), fill=(int(red * 0.75), int(green * 0.75), int(blue * 0.75)))
        self.assertFalse(names.belongs_to(names.colour_counts(image), 2))

    def test_the_name_mask_leaves_out_loose_pixels_of_the_same_colour(self):
        colour = SLOT_COLORS[1][1]
        image = Image.new("RGB", (330, 24), (30, 30, 30))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, 80, 23), fill=(120, 120, 120))       # the game world: not as dark as a shadow ...
        draw.rectangle((20, 4, 60, 18), fill=colour)               # ... with a patch of the same colour, left of the name
        name = strip(1).crop((0, 0, 80, 24))
        image.paste(name, (150, 0))
        mask = names.name_mask(image, 1)
        self.assertIsNotNone(mask)
        alone = names.name_mask(strip(1), 1)
        self.assertEqual((mask.size, mask.tobytes()), (alone.size, alone.tobytes()))


# --------------------------------------------------------------------------- N3
class ShowKeyTests(unittest.TestCase):
    def reveal(self, engine_id="gemini", blob="BLOB", key="sk-real"):
        engine, backend, api = make_api()
        engine.cfg["translator_engine"] = engine_id
        engine.cfg["ai_keys_enc"] = {engine_id: blob}
        with mock.patch("app.ai.decrypt_key", return_value=key) as decrypt:
            out = api.action("ai_key_reveal", {})
        return out, decrypt, backend, api

    def test_the_saved_key_comes_only_from_the_click(self):
        out, decrypt, backend, api = self.reveal()
        self.assertEqual(out, {"ok": True, "key": "sk-real", "provider": "gemini"})
        decrypt.assert_called_once_with("BLOB")
        self.assertEqual(backend.settings()["api_key"], uischema.MASK)
        self.assertNotIn("sk-real", json.dumps(api.get_state()))

    def test_sign_in_tokens_and_services_without_a_key_give_nothing(self):
        for engine_id, blob in (("chatgpt", "TOKENS"), ("google", "x"), ("gemini", "")):
            out, decrypt, _, _ = self.reveal(engine_id, blob)
            self.assertEqual(out, {"ok": False}, engine_id)
            decrypt.assert_not_called()

    def test_a_key_that_cannot_be_read_says_so(self):
        out, _, _, _ = self.reveal(key="")
        self.assertEqual(out, {"ok": False, "error": uiapi.classic_t("en")("ai_key_unreadable")})

    def test_the_key_is_not_logged(self):
        with self.assertLogs("app", "DEBUG") as logs:
            self.reveal()
            core.log.debug("marker")
        self.assertNotIn("sk-real", "\n".join(logs.output))


# the key box and its button, and a program that knows one saved key
KEY_PAGE = r"""
  const box = { dataset: { input: "api_key" }, value: "\u2022".repeat(8), type: "password" };
  const button = { textContent: "Show" };
  view.querySelector = (q) => (q === '[data-input="api_key"]' ? box : q === '[data-act="reveal"]' ? button : null);
  S.cfg.api_key = box.value; S.cfg.translator_engine = "gemini"; S.cfg.ui_lang = "en";
  let saved = "sk-saved";
  bridge.action = async (n, a) => { log.push([n, a]); return n === "ai_key_reveal" ? { ok: true, key: saved, provider: "gemini" } : { ok: true }; };
  const look = () => [box.type, box.value, button.textContent];
"""


@unittest.skipUnless(NODE, "node is not installed")
class ShowKeyPageTests(unittest.TestCase):
    def test_show_then_hide(self):
        out = page(KEY_PAGE + """const seen = [];
          await T.ACTIONS.reveal(); seen.push(look());
          await T.ACTIONS.reveal(); seen.push(look(), S.shown);
          return { seen, asked: log.filter((c) => c[0] === "ai_key_reveal").length };""")
        self.assertEqual(out, {"seen": [["text", "sk-saved", "Hide"], ["password", "\u2022" * 8, "Show"], None],
                               "asked": 1})

    def test_typed_text_that_is_not_saved_yet_is_shown_and_kept(self):
        out = page(KEY_PAGE + """box.value = "sk-typ"; box.dataset.dirty = "1"; const seen = [];
          await T.ACTIONS.reveal(); seen.push(look());
          await T.ACTIONS.reveal(); seen.push(look());
          return seen;""")
        self.assertEqual(out, [["text", "sk-typ", "Hide"], ["password", "sk-typ", "Show"]])

    def test_show_waits_for_a_key_that_is_being_saved(self):
        out = page(KEY_PAGE + """S.cfg.api_key = ""; let finish;
          bridge.set = (k, v) => new Promise((done) => { finish = () => { saved = v; done({ ok: true }); }; });
          const saving = T.onChange({ target: { dataset: { input: "api_key" }, value: "sk-new" } });
          const shown = T.ACTIONS.reveal(); await new Promise((r) => setTimeout(r, 5));
          const early = log.filter((c) => c[0] === "ai_key_reveal").length;
          S.cfg.api_key = "\\u2022".repeat(8); finish(); await saving; await shown;
          S.meta = { engines: [], ai: { gemini: { needs_key: true } } };
          return { early, redrawn: T.PANELS.engine().includes('type="text" data-input="api_key" value="sk-new"') };""")
        self.assertEqual(out, {"early": 0, "redrawn": True})

    def test_hiding_before_the_answer_arrives_shows_nothing(self):
        out = page(KEY_PAGE + """let answer;
          bridge.action = (n) => (n === "ai_key_reveal" ? new Promise((done) => { answer = done; }) : Promise.resolve({ ok: true }));
          const first = T.ACTIONS.reveal(); await new Promise((r) => setTimeout(r, 5));
          await T.ACTIONS.reveal();
          answer({ ok: true, key: "sk-late", provider: "gemini" }); await first;
          return [look(), S.shown];""")
        self.assertEqual(out, [["password", "\u2022" * 8, "Show"], None])

    def test_a_refusal_hides_again_and_says_why(self):
        out = page(KEY_PAGE + """bridge.action = async () => ({ ok: false, error: "no way" });
          await T.ACTIONS.reveal();
          return [look(), S.reveal, toastBox.textContent];""")
        self.assertEqual(out, [["password", "\u2022" * 8, "Show"], False, "no way"])

    def test_the_shown_key_is_not_saved_again_and_an_edit_is(self):
        out = page(KEY_PAGE + """await T.ACTIONS.reveal(); log.length = 0;
          await T.onChange({ target: box });
          const untouched = log.filter((c) => c[0] === "set").length;
          box.value = "sk-edited"; await T.onChange({ target: box });
          return { untouched, sets: log.filter((c) => c[0] === "set") };""")
        self.assertEqual(out, {"untouched": 0, "sets": [["set", "api_key", "sk-edited"]]})

    def test_another_service_or_page_forgets_the_shown_key(self):
        out = page(KEY_PAGE + """await T.ACTIONS.reveal();
          const html = () => T.PANELS.engine();
          S.meta = { engines: [], ai: { gemini: { needs_key: true }, groq: { needs_key: true } } };
          const before = html().includes("sk-saved");
          S.cfg.translator_engine = "groq"; const other = html().includes("sk-saved");
          S.cfg.translator_engine = "gemini";
          await T.onChange({ target: { dataset: { select: "translator_engine" }, value: "groq" } });
          const changed = [S.reveal, S.shown];
          S.cfg.translator_engine = "gemini"; await T.ACTIONS.reveal();
          view.querySelectorAll = () => []; T.setDom((q) => els[q] || (els[q] = node()), view);
          globalThis.document = { documentElement: { dataset: {}, classList: classes() }, activeElement: null }; S.page = "about"; T.enter();
          return { before, other, changed, left: [S.reveal, S.shown] };""")
        self.assertEqual(out, {"before": True, "other": False, "changed": [False, None], "left": [False, None]})

    def test_pressing_show_keeps_the_focus_in_the_box(self):
        out = page(KEY_PAGE + """let held = 0;
          const press = (match) => T.onWindowDown({ button: 0, detail: 1, preventDefault: () => held++,
            target: { closest: (q) => (q === match ? {} : null) } });
          press('[data-act="reveal"]'); const reveal = held;
          press('[data-act="test"]');
          return [reveal, held];""")
        self.assertEqual(out, [1, 1])

    def test_a_click_on_nothing_saves_nothing(self):
        # <html> carries data-accent for the colours: a click that hit no control used to "choose" that colour again
        out = page("""const root = { dataset: { accent: "dota" }, classList: classes() };
          const target = { closest: (q) => (q.split(",").some((s) => s === "[data-accent]") ? root : null) };
          await T.onClick({ target });
          return log;""")
        self.assertEqual(out, [])


# --------------------------------------------------------------------------- N4
class NewHeroTests(unittest.TestCase):
    def test_bex_and_bogg_is_known(self):
        self.assertIn("bex", heroid.HERO_IDS)
        self.assertEqual(heroid.hero_display("npc_dota_hero_bex"), "Bex & Bogg")

    def test_the_names_are_kept_as_written(self):
        for text, kept in (("gank bex and bogg", "Bex & Bogg"), ("Bex & Bogg top", "Bex & Bogg"),
                           ("bex mid", "Bex"), ("bogg ult", "Bogg")):
            _prepared, terms = translator._apply_glossary(text, "latin")
            self.assertIn(kept, terms, text)


if __name__ == "__main__":
    unittest.main()
