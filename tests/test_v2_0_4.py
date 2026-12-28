"""2.0.4: top bar first and a picture recognised once is kept; muting a player; the chat style on a custom overlay."""
import json
import re
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from test_engine_phase_a import bare_engine          # first: it sets up the Windows stubs
from app import config, core, portraits, uischema
from app.core import Engine
from app.gsi import SLOT_COLORS, ChatMessage, GSIServer
from app.players import Players
from test_v1_2_27 import NODE, make_api, node_eval, read
from test_v1_2_30_parity import page
from test_v2_0_3 import CFG, FakeArt, Screen, chat_copy, speaker_reader, topbar_copy

OFF = {**CFG, "download_hero_art": False}
PLAYING = "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS"


def png(picture) -> bytes:
    return portraits.to_png(picture)


class TopBarFirstTests(unittest.TestCase):
    def reader(self, line="lion", crop="sven", **kw):
        self.art, self.screen = FakeArt(), Screen(chat_copy(line))
        self.crop = png(topbar_copy(crop)) if crop else None
        return speaker_reader(self.screen, self.art, crop=self.crop, **kw)

    def test_a_top_bar_match_wins_and_the_chat_line_is_not_copied(self):
        speaker = self.reader(line="lion", crop="sven").resolve("1", 2, CFG)
        self.assertEqual(speaker.icon, self.art.pictures["sven"])      # the seat says whose tile it is
        self.assertEqual(self.screen.grabs, 0)

    def test_no_top_bar_match_uses_the_chat_line_and_its_downloaded_picture(self):
        speaker = self.reader(line="lion", crop="somebody_new").resolve("1", 2, CFG)
        self.assertEqual((speaker.icon, self.screen.grabs), (self.art.pictures["lion"], 1))

    def test_nothing_recognised_shows_the_chat_copy_before_the_top_bar_copy(self):
        reader = self.reader(line="somebody_new", crop="somebody_else")
        self.assertEqual(reader.resolve("1", 2, CFG).icon, png(self.screen.portrait))

    def test_nothing_recognised_and_no_readable_line_shows_the_top_bar_copy(self):
        reader = self.reader(line="lion", crop="somebody_new")
        self.screen.strip = Screen(chat_copy("lion"), slot=7).strip      # somebody else's line is the newest
        self.assertEqual(reader.resolve("1", 2, CFG).icon, self.crop)

    def test_downloads_off_the_top_bar_is_used_and_the_line_is_not_copied(self):
        reader = self.reader()
        self.assertEqual((reader.resolve("1", 2, OFF).icon, self.screen.grabs), (self.crop, 0))

    def test_downloads_off_without_a_top_bar_copy_the_line_is_used(self):
        reader = self.reader(crop=None)
        self.assertEqual(reader.resolve("1", 2, OFF).icon, png(self.screen.portrait))

    def test_a_top_bar_under_our_own_overlay_is_not_copied(self):
        reader = self.reader()
        self.screen.DEFAULT_TOPBAR, self.screen.tile_box = {}, lambda *_a: "tile"
        reader.covered = lambda box: box == "tile"
        reader.cache.get = mock.Mock(return_value=self.crop)
        self.assertEqual(reader.resolve("1", 2, OFF).icon, png(self.screen.portrait))
        reader.cache.get.assert_not_called()

    def test_the_hero_gsi_names_beats_a_different_top_bar_match(self):
        reader = self.reader(line="somebody_new", crop="sven")
        speaker = reader.resolve("1", 2, CFG, hero="bex")               # no saved picture for the named hero
        self.assertEqual(speaker.icon, png(self.screen.portrait))

    def test_a_top_bar_match_beats_the_picture_remembered_from_a_chat_line(self):
        reader = self.reader(line="lion", crop=None)                       # game=None: nothing is confirmed yet
        self.assertEqual(reader.resolve("1", 2, CFG, game=None).icon, self.art.pictures["lion"])
        reader.cache.crop = png(topbar_copy("sven"))
        self.assertEqual(reader.resolve("1", 2, CFG, game=None).icon, self.art.pictures["sven"])

    def test_downloads_off_a_new_top_bar_copy_beats_the_remembered_chat_copy(self):
        reader = self.reader(line="lion", crop=None)
        self.assertEqual(reader.resolve("1", 2, OFF).icon, png(self.screen.portrait))
        reader.cache.crop = png(topbar_copy("sven"))
        self.assertEqual(reader.resolve("1", 2, OFF).icon, reader.cache.crop)


class MatchOnceTests(unittest.TestCase):
    def setUp(self):
        self.art, self.screen = FakeArt(), Screen(chat_copy("lion"))
        self.reader = speaker_reader(self.screen, self.art, crop=png(topbar_copy("sven")))
        self.reader.cache.get = mock.Mock(return_value=png(topbar_copy("sven")))
        self.identify = mock.Mock(wraps=self.reader.matcher.identify)
        self.reader.matcher.identify = self.identify

    def resolve(self, game=1, cfg=CFG, **kw):
        return self.reader.resolve("1", 2, cfg, game=game, **kw).icon

    def test_once_recognised_nothing_is_copied_or_compared_again(self):
        first = self.resolve()
        self.reader.cache.get.reset_mock(), self.identify.reset_mock()
        self.reader.cache.get.return_value = png(topbar_copy("tiny"))     # whatever the screen shows later
        for _ in range(3):
            self.assertEqual(self.resolve(), first)
        self.assertEqual((self.reader.cache.get.call_count, self.identify.call_count, self.screen.grabs), (0, 0, 0))

    def test_a_chat_line_match_is_kept_too(self):
        self.reader.cache.get.return_value = png(topbar_copy("somebody_new"))   # an event game's top bar
        self.assertEqual(self.resolve(), self.art.pictures["lion"])
        self.screen.client = None
        self.reader.cache.get.reset_mock()
        self.assertEqual(self.resolve(), self.art.pictures["lion"])
        self.reader.cache.get.assert_not_called()
        self.assertEqual(self.screen.grabs, 1)

    def test_before_the_horn_every_line_is_compared(self):
        self.assertEqual(self.resolve(game=None), self.art.pictures["sven"])
        self.reader.cache.get.return_value = png(topbar_copy("tiny"))           # team mates swapped heroes
        self.assertEqual(self.resolve(game=None), self.art.pictures["tiny"])

    def test_a_new_game_forgets_what_was_kept(self):
        self.resolve(game=1)
        self.reader.cache.get.return_value = png(topbar_copy("tiny"))
        self.assertEqual(self.resolve(game=2), self.art.pictures["tiny"])

    def test_a_copy_that_only_still_looks_alike_is_not_kept(self):
        self.reader.matcher.identify = mock.Mock(return_value=("", 0.7))
        known = self.reader._remembered("1", 2)
        known.top = "sven"
        self.reader.matcher.resembles = mock.Mock(return_value=True)
        self.assertEqual(self.resolve(), self.art.pictures["sven"])
        self.assertEqual(known.sure, "")

    def test_the_switch_off_ignores_what_was_kept(self):
        self.resolve()
        self.assertEqual(self.resolve(cfg=OFF), png(topbar_copy("sven")))       # the plain copy again

    def test_another_hero_named_by_gsi_drops_the_kept_picture(self):
        self.resolve(hero="sven")
        self.assertEqual(self.resolve(hero="tiny"), self.art.pictures["tiny"])

    def test_a_picture_that_only_resembles_the_hero_is_not_confirmed(self):
        reader = speaker_reader(Screen(chat_copy("lion")), FakeArt())
        reader.matcher = mock.Mock()
        reader.matcher.identify.return_value = ("lion", 0.9)
        reader.resolve("1", 2, CFG, game=None)                              # seen clearly while heroes can still change
        reader.matcher.identify.return_value = ("", 0.0)
        reader.matcher.resembles.return_value = True                       # now only a faint copy of it
        self.assertEqual(reader.resolve("1", 2, CFG, game=1).icon, reader.art.pictures["lion"])
        self.assertIsNone(reader.kept_picture("1", 2, CFG, 1))

    def test_a_line_showing_another_hero_than_gsi_names_is_not_confirmed(self):
        reader = speaker_reader(Screen(chat_copy("lion")), FakeArt())
        reader.resolve("1", 2, CFG, hero="bex", game=1)                     # no saved picture for bex
        self.assertIsNone(reader.kept_picture("1", 2, CFG, 1))

    def test_nothing_is_confirmed_before_the_heroes_are_fixed(self):
        reader = speaker_reader(Screen(chat_copy("lion")), FakeArt())
        with self.assertLogs(level="INFO") as logs:
            reader.resolve("1", 2, CFG, game=None)
        self.assertFalse([m for m in logs.output if "confirmed" in m])


class PictureGameTests(unittest.TestCase):
    def setUp(self):
        self.gsi = GSIServer(0, lambda _m: None)

    def send(self, state, match="7", hero=None):
        payload = {"map": {"matchid": match, "game_state": "DOTA_GAMERULES_STATE_" + state}}
        if hero:
            payload |= {"player": {"team_name": "radiant", "player_slot": 0}, "hero": {"name": "npc_dota_hero_" + hero}}
        self.gsi.handle(payload)
        return self.gsi.picture_game

    def test_heroes_are_fixed_only_once_the_game_runs(self):
        self.assertIsNone(GSIServer(0, None).picture_game)
        for state in ("HERO_SELECTION", "STRATEGY_TIME", "PRE_GAME"):
            self.assertIsNone(self.send(state), state)
        self.assertIsNotNone(self.send("GAME_IN_PROGRESS"))
        self.assertIsNotNone(self.send("POST_GAME"))

    def test_one_game_number_for_the_whole_picking_phase(self):
        self.send("HERO_SELECTION")
        number = self.gsi.game_no
        for state in ("HERO_SELECTION", "STRATEGY_TIME", "PRE_GAME", "PRE_GAME", "GAME_IN_PROGRESS"):
            self.send(state)
        self.assertEqual(self.gsi.game_no, number)

    def test_every_new_game_has_its_own_number_even_without_a_match_number(self):
        self.send("HERO_SELECTION", match="0")
        first = self.send("GAME_IN_PROGRESS", match="0")
        self.send("HERO_SELECTION", match="0")
        self.assertNotEqual(self.send("GAME_IN_PROGRESS", match="0"), first)

    def test_a_match_joined_while_it_runs_is_another_game(self):
        first = self.send("GAME_IN_PROGRESS", match="1")
        self.assertNotEqual(self.send("GAME_IN_PROGRESS", match="2"), first)

    def test_your_hero_changing_means_heroes_are_not_fixed_in_this_game(self):
        with mock.patch("app.gsi._player_seat", return_value=(0, "direct")):
            self.assertIsNotNone(self.send("GAME_IN_PROGRESS", hero="axe"))
            self.assertIsNotNone(self.send("GAME_IN_PROGRESS", hero="axe"))
            self.assertIsNone(self.send("GAME_IN_PROGRESS", hero="lion"))       # All Random Deathmatch
            self.assertIsNone(self.send("GAME_IN_PROGRESS", hero="lion"))
            self.send("HERO_SELECTION", match="8")
            self.assertIsNotNone(self.send("GAME_IN_PROGRESS", match="8", hero="lion"))

    def test_the_engine_tells_the_reader_which_game_it_is(self):
        engine = bare_engine()
        engine.gsi = types.SimpleNamespace(picture_game=5, match_id="1", local_seat=None)
        engine.speakers = mock.Mock()
        engine.speakers.resolve.return_value = types.SimpleNamespace(hero="", name="", icon=None)
        engine._speaker(line("hello"))
        self.assertEqual(engine.speakers.resolve.call_args.kwargs["game"], 5)


def line(text, player=1, match="42", **kw):
    return ChatMessage(text=text, player_id=player, channel="team", match_id=match, **kw)


class PlayersTests(unittest.TestCase):
    def test_only_the_ten_player_numbers_can_be_muted(self):
        players = Players()
        for bad in (-1, 10, None, True, "1", 1.0):
            with self.assertRaises(ValueError, msg=repr(bad)):
                players.mute("1", bad, True)
            self.assertFalse(players.is_muted("1", bad))

    def test_a_mute_belongs_to_one_match(self):
        players = Players()
        players.mute("1", 3, True)
        self.assertEqual((players.is_muted("1", 3), players.muted("1")), (True, [3]))
        self.assertEqual((players.is_muted("2", 3), players.muted("2")), (False, []))
        self.assertTrue(players.is_muted("1", 3))           # a late line of the old match does not clear anything
        players.mute("2", 4, True)
        self.assertEqual((players.muted("2"), players.muted("1")), ([4], []))
        players.mute("2", 4, False)
        self.assertEqual(players.muted("2"), [])

    def test_a_mute_set_before_the_match_number_is_known_goes_to_that_match(self):
        players = Players()
        players.mute("", 5, True)
        self.assertTrue(players.is_muted("99", 5))
        self.assertFalse(players.is_muted("100", 5))

    def test_names_are_kept_per_match(self):
        players = Players()
        players.saw("1", 2, "Bob")
        players.saw("1", 2, "")
        players.saw("1", 30, "Nobody")
        self.assertEqual((players.name("1", 2), players.name("2", 2), players.name("1", 3)), ("Bob", "", ""))


class MutedPlayerTests(unittest.TestCase):
    def setUp(self):
        self.engine = bare_engine()
        self.engine.set_muted(1, True)

    def test_nothing_happens_with_a_muted_players_line(self):
        self.engine.speakers = mock.Mock()
        self.engine.on_message(line("privet"))
        self.engine._incoming_order.issue.assert_not_called()
        self.engine._incoming_batcher.push.assert_not_called()
        self.assertEqual(self.engine.overlay.method_calls, [])
        self.assertEqual(self.engine.speakers.method_calls, [])
        self.assertTrue(self.engine.events.empty())

    def test_other_players_and_the_next_match_are_translated(self):
        self.engine.on_message(line("privet", player=2))
        self.engine.gsi.match_id = "43"
        self.engine.on_message(line("privet", player=1, match="43"))
        self.assertEqual(self.engine._incoming_batcher.push.call_count, 2)

    def test_unmuting_brings_the_player_back(self):
        self.engine.set_muted(1, False)
        self.engine.on_message(line("privet"))
        self.assertEqual(self.engine._incoming_batcher.push.call_count, 1)

    def test_your_own_sent_message_is_still_listed_if_your_number_is_muted(self):
        self.engine._take_echo = mock.Mock(return_value=True)
        self.engine.on_message(line("privet"))
        self.engine._take_echo.assert_called_once()

    def test_the_inline_mode_does_not_count_a_line_dota_does_not_draw(self):
        self.engine._note_game_line = mock.Mock(return_value=None)
        self.engine.on_message(line("privet"))
        self.engine._note_game_line.assert_not_called()
        self.engine.on_message(line("privet", player=2))
        self.engine._note_game_line.assert_called_once()

    def test_muted_while_translating_the_line_is_neither_drawn_nor_kept(self):
        self.engine._complete_incoming(7, line("privet"), ("ru", "en", "hi", None), None)
        self.engine.overlay.remove_pending.assert_called_once_with(7)
        self.engine.overlay.complete_pending.assert_not_called()
        self.engine._incoming_order.complete.assert_called_once_with(7, (mock.ANY, None, None))

    def test_muted_before_delivery_nothing_is_recorded(self):
        with mock.patch.object(Engine, "_record") as record, mock.patch.object(Engine, "_show") as show:
            self.engine._deliver_incoming((line("privet"), ("ru", "en", "hi", None), None))
        record.assert_not_called(), show.assert_not_called()

    def test_voice_of_muted_players_only_is_skipped(self):
        self.engine.cfg["voice_skip_langs"] = []
        with mock.patch.object(core, "translate_chat", return_value=("hi", "ru")) as translate, \
                mock.patch.object(Engine, "_record", return_value={}), mock.patch.object(Engine, "_show") as show:
            self.engine.portraits = mock.Mock()
            self.engine.on_voice_text("privet", "ru", [1])
            translate.assert_not_called(), show.assert_not_called()
            self.engine.on_voice_text("privet", "ru", [1, 2])     # somebody else was talking too
            self.assertEqual(show.call_count, 1)

    def test_the_player_bar(self):
        self.engine.gsi.local_seat = 0
        self.engine.on_message(line("privet", player=2, player_name="Bob"))
        bar = self.engine.player_bar()
        self.assertEqual(len(bar), 10)
        self.assertEqual(bar[0], {"muted": False, "you": True, "name": ""})
        self.assertEqual(bar[1], {"muted": True, "you": False, "name": ""})
        self.assertEqual(bar[2], {"muted": False, "you": False, "name": "Bob"})

    def test_a_voice_line_uses_a_confirmed_hero_picture(self):
        self.engine.cfg["voice_skip_langs"] = []
        self.engine.gsi.picture_game = 3
        self.engine.speakers = mock.Mock()
        self.engine.speakers.voice_picture.return_value = b"art"
        self.engine.portraits = mock.Mock()
        with mock.patch.object(core, "translate_chat", return_value=("hi", "ru")), \
                mock.patch.object(Engine, "_record", return_value={}) as record, mock.patch.object(Engine, "_show"):
            self.engine.on_voice_text("privet", "ru", [2])
        self.assertEqual(record.call_args.kwargs["icon"], b"art")
        self.engine.portraits.get.assert_not_called()


class KeptPictureTests(unittest.TestCase):
    def test_only_for_the_same_game_and_with_pictures_on(self):
        art = FakeArt()
        reader = speaker_reader(Screen(chat_copy("lion")), art, crop=png(topbar_copy("sven")))
        reader.resolve("1", 2, CFG, game=4)
        self.assertEqual(reader.kept_picture("1", 2, CFG, 4), art.pictures["sven"])
        for match, seat, cfg, game in (("1", 2, CFG, 5), ("1", 2, CFG, None), ("1", 2, OFF, 4), ("1", 3, CFG, 4),
                                       ("2", 2, CFG, 4)):
            self.assertIsNone(reader.kept_picture(match, seat, cfg, game), (match, seat, game))


class MuteButtonApiTests(unittest.TestCase):
    def setUp(self):
        self.engine, _, self.api = make_api()
        self.muted = []
        self.engine.set_muted = lambda seat, muted: self.muted.append((seat, muted))
        self.engine.player_bar = lambda: [{"muted": i == 3, "you": i == 0, "name": "Bob" if i == 1 else ""}
                                          for i in range(10)]

    def test_the_status_lists_the_ten_players_by_colour(self):
        players = self.api.get_state()["status"]["players"]
        self.assertEqual([p["color"] for p in players], [color for _key, color in SLOT_COLORS])
        self.assertEqual((players[0]["label"], players[0]["you"], players[1]["name"], players[3]["muted"]),
                         ("Blue", True, "Bob", True))

    def test_muting(self):
        out = self.api.action("mute", {"seat": 3, "muted": True})
        self.assertEqual((out["ok"], len(out["status"]["players"]), self.muted), (True, 10, [(3, True)]))
        for args in ({}, {"seat": 10, "muted": True}, {"seat": "3", "muted": True}, {"seat": True, "muted": True},
                     {"seat": 3, "muted": "yes"}, {"seat": 3}):
            self.assertFalse(self.api.action("mute", args)["ok"], args)
        self.assertEqual(len(self.muted), 1)


PLAYERS_JS = """const list = Array.from({ length: 10 }, (_, i) => ({ color: "#10000" + i, label: "C" + i, name: i === 1 ? "<Bo>" : "", muted: i === 3, you: i === 0 }));
  S.status = Object.assign(S.status, { players: list }); S.page = "live";
"""


@unittest.skipUnless(NODE, "node is not installed")
class MuteBarPageTests(unittest.TestCase):
    def test_ten_players_in_two_teams_at_the_top_of_live(self):
        out = page(PLAYERS_JS + """const html = T.renderLive();
          return { buttons: (html.match(/data-act="mute"/g) || []).length, first: html.indexOf('id="mutebar"') < html.indexOf('id="feed"'),
            teams: html.indexOf("Radiant") < html.indexOf("Dire"), muted: (html.match(/aria-pressed="true"/g) || []).length,
            disabled: (html.match(/ disabled/g) || []).length, name: html.includes("&lt;Bo&gt;") && !html.includes("<Bo>") };""")
        self.assertEqual(out, {"buttons": 10, "first": True, "teams": True, "muted": 1, "disabled": 1, "name": True})

    def test_no_bar_without_players(self):
        out = page("""S.page = "live"; S.status.players = []; return T.renderLive().includes("data-act=\\"mute\\"");""")
        self.assertFalse(out)

    def test_a_click_asks_the_program_and_redraws_the_bar_only(self):
        out = page(PLAYERS_JS + """const bar = node(); view.querySelector = (q) => (q === "#mutebar" ? bar : null);
          bridge.action = async (n, a) => { log.push([n, a]); list[a.seat].muted = a.muted; return { ok: true, status: { players: list } }; };
          const click = async (seat, pressed) => { const el = { dataset: { act: "mute", seat: String(seat) }, getAttribute: () => pressed, classList: classes() };
            await T.onClick({ target: { closest: (q) => (q === "[data-win]" ? null : el) } }); };
          await click(5, "false"); await click(3, "true");
          return { log, writes: bar.writes, view: view.writes || 0, on: (bar.innerHTML.match(/aria-pressed="true"/g) || []).length };""")
        self.assertEqual(out["log"], [["mute", {"seat": 5, "muted": True}], ["mute", {"seat": 3, "muted": False}]])
        self.assertEqual((out["writes"], out["view"], out["on"]), (2, 0, 1))

    def test_an_unchanged_bar_is_not_redrawn_by_the_status_tick(self):
        out = page(PLAYERS_JS + """const bar = node(); view.querySelector = (q) => (q === "#mutebar" ? bar : null);
          els["#gsiPill"] = node(); els["#gsiText"] = node();
          T.renderLive(); ui.onStatus({}); const same = bar.writes || 0;
          list[2].muted = true; ui.onStatus({ players: list });
          return [same, bar.writes || 0];""")
        self.assertEqual(out, [0, 1])


class CustomOverlayStyleTests(unittest.TestCase):
    """With "snap to Dota's chat" off, the rows look the same and follow the overlay settings."""

    def overlay(self):
        from test_v1_2_18 import GameLookSetupTests
        return GameLookSetupTests.overlay(self, dota_style=False)

    def test_size_and_font_follow_the_settings(self):
        ov = self.overlay()
        ov._layout((0, 0, 1920, 1080))
        small = ov._look.scale
        ov.cfg.update(font_size=20, font_family="Verdana", width_frac=0.3)
        ov._layout((0, 0, 1920, 1080))
        self.assertAlmostEqual(ov._look.scale / small, 20 / 13)
        self.assertEqual(ov._last_bounds[2], int(1920 * 0.3))
        self.assertEqual({ov._look.name.family, ov._look.text.family, ov._look.light.family}, {"Verdana"})

    def test_the_screens_own_dpi_sizes_the_font(self):
        from app import overlay as overlay_module
        ov = self.overlay()
        ov.win.winfo_fpixels = mock.Mock(return_value=26.0)
        ov._layout((0, 0, 1920, 1080))
        self.assertAlmostEqual(ov._look.scale, 26.0 / overlay_module.DOTA_FONT_UNITS)
        ov.win.winfo_fpixels.assert_called_with("13p")


class LongNameTests(unittest.TestCase):
    def test_a_name_too_wide_for_the_overlay_is_cut_with_an_ellipsis(self):
        from app.overlay import Overlay
        font = types.SimpleNamespace(measure=lambda text: 10 * len(text))
        self.assertEqual(Overlay._fitted("short", font, 100), "short")
        self.assertEqual(Overlay._fitted("a very long name", font, 60), "a ver…")
        self.assertEqual(Overlay._fitted("abc", font, 1), "a…")

    def test_a_row_on_a_narrow_overlay_draws_the_trimmed_name_inside_it(self):
        from test_v1_2_18 import drawing_overlay
        ov = drawing_overlay(self)
        ov.w = 200
        ov._draw_dota_row({"name": "An extraordinarily long player name", "text": "hi"}, "L0", None, ov._look)
        names = [i for i in ov.canvas.items if i["kind"] == "text" and i["text"].startswith("An ")]
        self.assertTrue(names)
        for item in names:
            self.assertTrue(item["text"].endswith("…"), item["text"])
            self.assertLessEqual(item["box"][2], ov.w)


# --------------------------------------------------------------------------- colour themes
THEMES = [n for n in uischema.ACCENTS if n != "dota"]


def _theme(css, name):
    body = re.search(r':root\[data-accent="%s"\]\s*\{([^}]*)\}' % name, css).group(1)
    return dict(re.findall(r"(--[a-z0-9-]+):\s*(#[0-9a-f]{6})", body))


def _contrast(a, b):
    def luminance(colour):
        parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b_ = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in parts]
        return .2126 * r + .7152 * g + .0722 * b_
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + .05) / (low + .05)


class ThemeTests(unittest.TestCase):
    def test_one_theme_for_each_international_plus_the_default(self):
        self.assertEqual(uischema.ACCENTS[0], "dota")
        self.assertEqual(THEMES, [f"ti{n}" for n in (2, 3, 4, 5, 8, 9, 10, 11, 12, 13, 14, 15)])

    def test_each_theme_has_its_colours_a_shade_and_a_swatch_and_reads_well(self):
        css = read("ui.css")
        for name in THEMES:
            with self.subTest(name):
                theme = _theme(css, name)
                self.assertEqual(set(theme), {"--accent", "--accent-ink", "--accent2", "--ember-hot", "--shade"})
                self.assertGreaterEqual(_contrast(theme["--accent"], theme["--accent-ink"]), 4.5)     # main buttons
                self.assertGreaterEqual(_contrast(theme["--accent2"], "#fff0ea"), 4.5)                # Quit
                self.assertIn(f'.swatch[data-accent="{name}"] {{ background-image: linear-gradient(135deg, '
                              f'{theme["--accent"]} 50%, {theme["--accent2"]} 50%); }}', css)
                self.assertIn(f'["{name}", "{theme["--accent"]}"]', read("ui.js"))
        self.assertEqual(len({_theme(css, n)["--accent"] for n in THEMES}), len(THEMES))
        self.assertEqual(len({_theme(css, n)["--shade"] for n in THEMES}), len(THEMES))

    def test_the_default_theme_keeps_its_old_colours(self):
        root = re.search(r"^:root \{(.*?)^\}", read("ui.css"), re.S | re.M).group(1)
        for token in ("--accent: #dcb46a", "--accent2: #c31b39", "--ember-hot: #f0412c", "--bg: #100f0f", "--panel: #160e0f",
                      "--shade: #170c0d", "--dialog: #261617", "--toast: #221214", "--well: #0c0607", "--option: #1c1314",
                      "--night-a: #1d1c1b", "--night-d: #140a0b", "--quit-a: #b32a3c", "--quit-hover-a: #cc3346"):
            self.assertIn(token + ";", root)

    def test_every_variable_a_theme_derives_has_a_default(self):
        css = read("ui.css")
        root = re.search(r"^:root \{(.*?)^\}", css, re.S | re.M).group(1)
        derived = re.search(r'^:root:not\(\[data-accent="dota"\]\) \{(.*?)^\}', css, re.S | re.M).group(1)
        names = re.findall(r"(--[a-z0-9-]+):", derived)
        self.assertGreater(len(names), 20)
        for name in names:
            self.assertRegex(root, re.escape(name) + r":")

    def test_no_surface_is_left_with_the_default_themes_colour(self):
        css = read("ui.css")
        rules = css[css.index("\n* { box-sizing"):]
        for literal in ("#170c0d", "#1d1c1b", "#140a0b", "#0b0304", "#0d0304", "#b32a3c", "#2a1c14", "#1c1314", "#191213",
                        "rgba(12,6,7", "rgba(34,18,20", "rgba(38,22,23", "rgba(22,14,15"):
            self.assertNotIn(literal, rules)

    def test_every_surface_colour_is_derived_for_the_other_themes(self):
        css = read("ui.css")
        surfaces = css[css.index("/* the surfaces."):css.index("--quit-hover-glow: #")] + "--quit-hover-glow: --panel: --bg: --glass-solid:"
        derived = re.search(r'^:root:not\(\[data-accent="dota"\]\) \{(.*?)^\}', css, re.S | re.M).group(1)
        names = set(re.findall(r"(--[a-z0-9-]+):", surfaces)) - {"--shade"}
        self.assertGreater(len(names), 20)
        self.assertEqual(names - set(re.findall(r"(--[a-z0-9-]+):", derived)), set())

    def test_names_in_both_languages(self):
        out = node_eval("""['en', 'es'].map((ui) => SCHEMA.accents.map((n) => I18N.make(() => ui)('theme_' + n)))""")
        for names in out:
            self.assertEqual(len(set(names)), len(uischema.ACCENTS))
            self.assertFalse([n for n in names if n.startswith("theme_")], names)

    def test_old_saved_colours_move_to_their_successor(self):
        for old, new in (("gold", "ti5"), ("crimson", "ti11"), ("teal", "ti12")):
            saved = {"webui": {"accent": old, "density": "compact"}}
            self.assertTrue(config.migrate_accent(saved))
            self.assertEqual(saved["webui"], {"accent": new, "density": "compact"})
            self.assertIn(new, uischema.ACCENTS)
        for saved in ({}, {"webui": None}, {"webui": "gold"}, {"webui": {}}, {"webui": {"accent": "dota"}},
                      {"webui": {"accent": "ti9"}}, {"webui": {"accent": ["gold"]}}, {"webui": {"accent": 5}}):
            before = repr(saved)
            self.assertFalse(config.migrate_accent(saved))
            self.assertEqual(repr(saved), before)

    def test_load_migrates_the_saved_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text(json.dumps({"webui": {"accent": "teal"}}), encoding="utf-8")
            with mock.patch.object(config, "APP_DIR", Path(folder)), mock.patch.object(config, "CONFIG_PATH", path):
                self.assertEqual(config.load()["webui"]["accent"], "ti12")

    def test_an_old_name_can_no_longer_be_set(self):
        api = make_api()[2]
        self.assertFalse(api.set("accent", "gold")["ok"])
        self.assertTrue(api.set("accent", "ti5")["ok"])


@unittest.skipUnless(NODE, "node is not installed")
class ThemePageTests(unittest.TestCase):
    def test_the_row_offers_every_theme_by_name_and_marks_the_chosen_one(self):
        out = page("""S.cfg.accent = "ti11"; S.page = "settings"; S.tab = "general";
          const html = T.renderTab("general"); const swatches = html.match(/<button class="swatch"[^>]*>/g) || [];
          return { n: swatches.length, pressed: swatches.filter((s) => s.includes('aria-pressed="true"')),
            title: swatches.every((s) => / title="(Dota|TI\\d+ )/.test(s)), label: (html.match(/theme-name">([^<]*)</) || [])[1] };""")
        self.assertEqual((out["n"], out["title"], out["label"]), (13, True, "TI11 · Red lava"))
        self.assertEqual(len(out["pressed"]), 1)
        self.assertIn('data-accent="ti11"', out["pressed"][0])

    def test_a_click_changes_the_colours_and_the_name(self):
        out = page("""const label = node(); view.querySelector = (q) => (q === ".theme-name" ? label : null);
          globalThis.document = { documentElement: { dataset: {} } };
          const el = { dataset: { accent: "ti3" }, setAttribute: () => 0, classList: classes() };
          await T.onClick({ target: { closest: (q) => (q === "[data-win]" ? null : el) } });
          return { label: label.textContent, root: document.documentElement.dataset.accent, log };""")
        self.assertEqual((out["label"], out["root"]), ("TI3 · Green", "ti3"))
        self.assertEqual(out["log"][-1][-2:], ["accent", "ti3"])


if __name__ == "__main__":
    unittest.main()
