"""v1.2.21: the user's requests of 2026-12-17 (TASKS Phase AA).

AA1  a speaker's name, once learned, is reused for that player without reading the screen again
AA2  History also shows (and stores, switchable) the player's name next to the colour
AA3  the inline look uses the numbers measured on real screenshots
"""
import os
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_engine_phase_a  # noqa: F401,E402  (installs the platform stubs)

from test_phase_o import OverlayHarness  # noqa: E402
from test_v1_2_14 import FakeTree, saved  # noqa: E402
from test_v1_2_18 import FakeOcr, FakeScreen, strip  # noqa: E402

from app import config as cfgmod  # noqa: E402
from app import core, i18n, overlay_layouts as ol  # noqa: E402
from app.history import COLUMNS, History  # noqa: E402
from app.speakers import (MAX_NAME_TRIES, MAX_TOTAL_TRIES, RETRY_SECONDS, UNKNOWN_MATCH_SECONDS,  # noqa: E402
                          SpeakerReader)

ROOT = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------- AA1: the name cache
class NameCacheTests(unittest.TestCase):
    def setUp(self):
        self.screen = FakeScreen()
        self.screen.strip = strip(2)          # yellow is the seat that speaks
        self.cache = mock.Mock()
        self.cache.get.return_value = b"crop"
        self.ocr = FakeOcr("abdulXK1")
        self.now = [100.0]
        self.reader = SpeakerReader(self.cache, self.ocr, screen=self.screen, clock=lambda: self.now[0])
        # pictures off: every look at the screen counted below is one made to read a name
        self.cfg = {"show_hero_icons": False, "read_speaker_names": True}

    def resolve(self, match="42", player=2, **kw):
        return self.reader.resolve(match, player, self.cfg, **kw)

    def test_a_learned_name_is_used_next_time_without_reading_the_screen(self):
        self.assertEqual(self.resolve().name, "abdulXK1")
        grabs, reads = len(self.screen.grabs), len(self.ocr.seen)
        for _ in range(5):
            self.assertEqual(self.resolve(hero="sven").name, "abdulXK1")
        self.assertEqual((len(self.screen.grabs), len(self.ocr.seen)), (grabs, reads))

    def test_the_name_belongs_to_that_seat_of_that_match_only(self):
        self.resolve()
        self.screen.strip = strip(3)
        self.ocr.answers = ["Other"]
        self.assertEqual(self.resolve(player=3).name, "Other")
        self.assertEqual(self.resolve().name, "abdulXK1")
        self.screen.strip = strip(2)
        self.ocr.answers, self.ocr.seen = ["NextMatch"], []
        self.assertEqual(self.resolve(match="43").name, "NextMatch")

    def test_cached_name_reads_nothing(self):
        self.assertEqual(self.reader.cached_name("42", 2), "")
        self.resolve()
        grabs = len(self.screen.grabs)
        self.assertEqual(self.reader.cached_name("42", 2), "abdulXK1")
        self.assertEqual(self.reader.cached_name("42", 3), "")
        self.assertEqual(self.reader.cached_name("43", 2), "")
        self.assertEqual(self.reader.cached_name("42", None), "")
        self.assertEqual(self.reader.cached_name("42", "2"), "")
        self.assertEqual(len(self.screen.grabs), grabs)

    def test_a_name_that_could_not_be_read_is_tried_again_later_but_not_on_every_line(self):
        self.ocr.answers = [""]
        for _ in range(MAX_NAME_TRIES + 3):
            self.resolve()
        tries = len(self.screen.grabs)
        self.assertEqual(tries, MAX_NAME_TRIES)
        self.now[0] += RETRY_SECONDS - 1
        self.resolve()
        self.assertEqual(len(self.screen.grabs), tries)           # too soon
        self.now[0] += 2
        self.ocr.answers = ["Late Name"]
        self.assertEqual(self.resolve().name, "Late Name")         # a later retry finds it
        self.assertEqual(len(self.screen.grabs), tries + 1)
        self.assertEqual(self.resolve().name, "Late Name")
        self.assertEqual(len(self.screen.grabs), tries + 1)        # and it is kept

    def test_retries_stop_after_the_total_cap(self):
        self.ocr.answers = [""]
        for _ in range(MAX_TOTAL_TRIES * 3):
            self.now[0] += RETRY_SECONDS + 1
            self.resolve()
        self.assertEqual(len(self.screen.grabs), MAX_TOTAL_TRIES)

    def test_another_hero_in_the_seat_means_another_player(self):
        self.assertEqual(self.resolve(hero="sven").name, "abdulXK1")
        self.assertEqual(self.resolve(hero="sven").name, "abdulXK1")
        self.ocr.answers, self.ocr.seen = ["NewGuy"], []
        self.assertEqual(self.resolve(hero="axe").name, "NewGuy")
        self.assertEqual(self.reader.cached_name("42", 2), "NewGuy")

    def test_a_new_player_in_the_seat_gets_fresh_tries_at_once(self):
        self.ocr.answers = [""]
        for _ in range(MAX_NAME_TRIES + 1):
            self.resolve(hero="sven")
        used = len(self.screen.grabs)
        self.assertEqual(used, MAX_NAME_TRIES)          # exhausted, and too soon for a retry
        self.ocr.answers = ["Fresh"]
        self.assertEqual(self.resolve(hero="axe").name, "Fresh")   # another hero: tried straight away
        self.assertEqual(len(self.screen.grabs), used + 1)

    def test_a_seat_without_a_hero_yet_keeps_its_name_when_the_hero_arrives(self):
        self.resolve()
        grabs = len(self.screen.grabs)
        self.assertEqual(self.resolve(hero="sven").name, "abdulXK1")
        self.assertEqual(len(self.screen.grabs), grabs)

    def test_a_match_without_a_number_keeps_a_name_for_half_an_hour(self):
        self.resolve(match="")
        self.now[0] += UNKNOWN_MATCH_SECONDS - 5
        self.assertEqual(self.reader.cached_name("", 2), "abdulXK1")
        self.assertEqual(self.reader.cached_name("0", 2), "")      # a different key altogether
        self.now[0] += 10
        self.assertEqual(self.reader.cached_name("", 2), "")

    def test_the_name_the_game_sends_wins_and_is_not_overwritten(self):
        self.assertEqual(self.resolve(name="Real").name, "Real")
        self.assertEqual(self.screen.grabs, [])


class EngineUsesLearnedNameTests(unittest.TestCase):
    def setUp(self):
        self.engine = object.__new__(core.Engine)
        self.engine.cfg = {"overlay": {"dota_style": True, "dota_inline": True}}
        self.engine.overlay = mock.MagicMock()
        self.engine.speakers = mock.Mock()
        self.engine.speakers.cached_name.return_value = "abdulXK1"

    def note(self, **kw):
        msg = core.ChatMessage("hi", player_id=2, channel="all", match_id="42", **kw)
        self.engine._note_game_line(msg)
        return self.engine.overlay.note_game_line.call_args.args[1]["name"]

    def test_the_learned_name_sizes_the_inline_row(self):
        self.assertEqual(self.note(), "abdulXK1")
        self.engine.speakers.cached_name.assert_called_with("42", 2)

    def test_the_name_from_the_game_comes_first_then_the_hero_then_the_colour(self):
        self.assertEqual(self.note(player_name="GSIName"), "GSIName")
        self.engine.speakers.cached_name.return_value = ""
        self.assertEqual(self.note(hero_name="npc_dota_hero_sven"), core.hero_display("npc_dota_hero_sven"))
        self.assertEqual(self.note(), i18n.t(core.SLOT_COLORS[2][0]))

    def test_a_failing_lookup_falls_back_and_never_raises(self):
        self.engine.speakers.cached_name.side_effect = RuntimeError("boom")
        self.assertEqual(self.note(), i18n.t(core.SLOT_COLORS[2][0]))


# --------------------------------------------------------------------------- AA2: the name in History
class HistoryNameTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "history.db"

    def open_history(self):
        """Track every SQLite connection so Windows can remove the temp DB at teardown."""
        hist = History(self.path)
        self.addCleanup(hist.close)
        return hist

    def add(self, hist, name="abdulXK1", text="hola", **kw):
        return hist.add(match_id="42", direction="in", channel="all", player_id=2, src_lang="es", tgt_lang="en",
                        original=text, translated="hello", player_name=name, **kw)

    def test_the_name_is_stored_next_to_the_colour_and_read_back(self):
        hist = self.open_history()
        rec = self.add(hist)
        self.assertEqual(rec["player_name"], "abdulXK1")
        row = hist.query()[0]
        self.assertEqual((row["player_id"], row["player_name"]), (2, "abdulXK1"))
        self.assertEqual(self.add(hist, name=None)["player_name"], "")   # no name: empty, not "None"

    def test_an_old_database_gets_the_column_and_keeps_its_rows(self):
        db = sqlite3.connect(self.path)
        db.executescript("""CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, match_id TEXT,
            direction TEXT NOT NULL, channel TEXT, player_id INTEGER, src_lang TEXT, tgt_lang TEXT,
            original TEXT NOT NULL, translated TEXT, icon BLOB);
            INSERT INTO messages (ts, match_id, direction, channel, player_id, original, translated)
            VALUES ('2026-12-01T10:00:00', '7', 'in', 'all', 1, 'old', 'viejo');""")
        db.commit()
        db.close()
        hist = self.open_history()
        self.assertEqual(hist.query()[0]["original"], "old")
        self.assertIn(hist.query()[0]["player_name"], (None, ""))
        self.add(hist)
        self.assertEqual(hist.query(search="abdul")[0]["player_name"], "abdulXK1")
        self.open_history()  # opening it a second time does not fail on the existing column

    def test_search_finds_a_player_by_name(self):
        hist = self.open_history()
        self.add(hist, name="abdulXK1", text="one")
        self.add(hist, name="VD puma", text="two")
        self.assertEqual([r["original"] for r in hist.query(search="puma")], ["two"])
        self.assertEqual([r["original"] for r in hist.query(search="abdul")], ["one"])
        self.assertEqual(len(hist.query(search="zzz")), 0)

    def test_csv_has_the_name_column_right_after_the_player_number(self):
        self.assertEqual(COLUMNS.index("player_name"), COLUMNS.index("player_id") + 1)
        hist = self.open_history()
        self.add(hist, name="Київський режим")
        out = Path(self.dir.name) / "out.csv"
        hist.export_csv(str(out), hist.query())
        text = out.read_text(encoding="utf-8-sig")
        self.assertIn("player_name", text.splitlines()[0])
        self.assertIn("Київський режим", text)

    def test_close_releases_the_database_file_for_deletion(self):
        hist = self.open_history()
        self.assertTrue(self.path.exists())
        hist.close()
        self.path.unlink()
        self.assertFalse(self.path.exists())

    def test_hero_and_confidence_are_still_never_columns(self):
        for banned in ("hero_name", "hero", "metadata_confidence"):
            self.assertNotIn(banned, COLUMNS)
        conn = sqlite3.connect(self.path)
        self.open_history()
        names = {r[1] for r in conn.execute("PRAGMA table_info(messages)")}
        conn.close()
        self.assertFalse({"hero_name", "hero", "metadata_confidence"} & names)


class EngineRecordsNameTests(unittest.TestCase):
    def setUp(self):
        self.engine = object.__new__(core.Engine)
        self.engine.cfg = {"save_history": True}
        self.engine.history = mock.Mock()
        self.engine.history.add.side_effect = lambda **kw: dict(kw, id=1)

    def record(self, name="abdulXK1"):
        return self.engine._record("in", "42", "all", 2, "es", "en", "hola", "hello", player_name=name)

    def stored(self):
        return self.engine.history.add.call_args.kwargs["player_name"]

    def test_the_name_is_saved_by_default(self):
        self.assertEqual(self.record()["player_name"], "abdulXK1")
        self.assertEqual(self.stored(), "abdulXK1")
        self.assertTrue(cfgmod.DEFAULTS["save_player_names"] is True)

    def test_the_switch_off_keeps_the_name_out_of_the_database(self):
        self.engine.cfg["save_player_names"] = False
        self.record()
        self.assertEqual(self.stored(), "")

    def test_history_off_saves_nothing_at_all(self):
        self.engine.cfg["save_history"] = False
        rec = self.record()
        self.engine.history.add.assert_not_called()
        self.assertNotIn("id", rec)

    def test_the_hero_never_reaches_the_database(self):
        self.record()
        self.assertEqual(set(self.engine.history.add.call_args.kwargs) & {"hero_name", "hero", "metadata_confidence"}, set())

    def test_an_incoming_line_passes_the_name_and_still_shows_it_live(self):
        eng = self.engine
        eng.lock = __import__("threading").Lock()
        eng.stats = {"in": 0}
        eng._show = mock.Mock()
        msg = core.ChatMessage("hola", player_id=2, channel="all", match_id="42", player_name="abdulXK1",
                               hero_name="sven")
        eng._deliver_incoming((msg, ("es", "en", "hello", None), None))
        self.assertEqual(self.stored(), "abdulXK1")
        shown = eng._show.call_args.args[0]
        self.assertEqual((shown["player_name"], shown["hero_name"]), ("abdulXK1", "sven"))
        eng.cfg["save_player_names"] = False
        eng._deliver_incoming((msg, ("es", "en", "hello", None), None))
        self.assertEqual(self.stored(), "")
        self.assertEqual(eng._show.call_args.args[0]["player_name"], "abdulXK1")  # still on screen


# --------------------------------------------------------------------------- AA3: measured numbers
class CalibrationTests(unittest.TestCase):
    def test_the_numbers_measured_on_the_screenshots(self):
        self.assertEqual(ol.DOTA_INLINE_BOTTOM, 761.0)
        self.assertEqual(ol.DOTA_INLINE_ROW_UNITS, 25.0)
        self.assertAlmostEqual(ol.DOTA_CHAT_LEFT + ol.DOTA_INLINE_TEXT_LEFT, -317.5)   # where "[Allies]" starts
        # newest row's portrait top: bottom - row 25 + 1 (portrait 24 high) ~ 737 units down (master 735.75)
        self.assertAlmostEqual(ol.DOTA_INLINE_BOTTOM - ol.DOTA_INLINE_ROW_UNITS, 736.0, delta=1.0)

    def test_the_game_look_uses_the_measured_row_pitch_and_untagged_indent(self):
        from app import overlay as overlay_module
        self.assertEqual(overlay_module.DOTA_ROW_UNITS, 25.0)   # 1080p and 4K screenshots; master says 25.5
        self.assertEqual(ol.DOTA_INLINE_UNTAGGED_INDENT, 4.0)   # x 646 (all chat name) vs x 642 (tag) at 1080p
        self.assertEqual(ol.DOTA_CHAT_LEFT, -369)


class InlineNameUpdateTests(unittest.TestCase):
    def setUp(self):
        self.h = OverlayHarness(self)
        ov = self.h.ov
        ov._inline, ov._look = True, types.SimpleNamespace(scale=1.0)
        ov.game, ov._inline_sig = [], ()
        ov.cfg.update(dota_style=True, dota_inline=True)

    def test_the_translation_carries_the_name_found_in_the_meantime(self):
        ov = self.h.ov
        ov.note_game_line(1, {"text": "hola", "name": "Yellow", "tag": "[All]"})
        self.h.tick()
        ov.set_game_translation(1, "hello", name="abdulXK1")
        self.h.tick()
        self.assertEqual(ov.game[0]["parts"]["name"], "abdulXK1")
        self.assertEqual(ov.game[0]["parts"]["tag"], "[All]")
        self.assertEqual(ov.game[0]["translation"], "hello")

    def test_without_a_name_the_old_one_stays(self):
        ov = self.h.ov
        ov.note_game_line(1, {"text": "hola", "name": "Yellow"})
        self.h.tick()
        ov.set_game_translation(1, "hello")
        ov.set_game_translation(1, "hello", name="")
        self.h.tick()
        self.assertEqual(ov.game[0]["parts"]["name"], "Yellow")


if __name__ == "__main__":
    unittest.main()
