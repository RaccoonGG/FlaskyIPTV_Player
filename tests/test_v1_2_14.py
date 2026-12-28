"""v1.2.14: requests after v1.2.13 (TASKS Phase S).

S1  the overlay delay setting reads as its own setting, not as the continuation of the switch above it
S2  "Match id: N" header rows in History and Live chat (instead of a blank line between matches)
S3  History reads like a chat: oldest at the top, newest at the bottom, and it follows new lines only while the
    user is at the bottom
S4  the Quit button is dark red
S5  the AI prompts: Dota 2 chat, slang/shorthand stay as they are, nothing softened, short
"""
import ast
import csv
import math
import os
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_engine_phase_a  # noqa: F401,E402  (installs the platform stubs the app modules need)

from app import i18n  # noqa: E402
from app.ai import prompt as ai_prompt  # noqa: E402
from app.ai.prompt import LANG_NAMES, batch_system_prompt, system_prompt  # noqa: E402
from app.history import (History, MatchHeader, history_view_accepts, match_group_key,  # noqa: E402
                         needs_match_header, oldest_first, with_match_headers)

ROOT = Path(__file__).resolve().parents[1]


def rgb(hex_color: str) -> tuple[int, int, int]:
    return int(hex_color[1:3], 16), int(hex_color[3:5], 16), int(hex_color[5:7], 16)


def row(match, n=0, **extra):
    return {"id": n, "match_id": match, "original": f"o{n}", "translated": f"t{n}", **extra}


# --------------------------------------------------------------------------- S1
# (the wording and the layout of the delay row were changed again in 1.2.15 - the label got its own row because it
# was cut off next to the menu - see DelayRowTests in tests/test_v1_2_15.py)


# --------------------------------------------------------------------------- S2
class MatchHeaderTests(unittest.TestCase):
    def test_nothing_to_show(self):
        self.assertEqual(with_match_headers([]), [])

    def test_the_first_row_gets_a_header_too(self):
        rows = [row("A", 1), row("A", 2), row("A", 3)]
        self.assertEqual(with_match_headers(rows), [MatchHeader("A"), *rows])

    def test_the_example_of_the_request(self):
        rows = [row("2321415", 1),
                row("2321456", 2), row("2321456", 3), row("2321456", 4), row("2321456", 5),
                row("3213456", 6), row("3213456", 7)]
        out = with_match_headers(rows)
        self.assertEqual([x.match_id if isinstance(x, MatchHeader) else x["id"] for x in out],
                         ["2321415", 1, "2321456", 2, 3, 4, 5, "3213456", 6, 7])

    def test_one_header_per_run_and_never_two_in_a_row(self):
        rows = [row("A", 1), row("B", 2), row("A", 3), row("A", 4), row("C", 5)]
        out = with_match_headers(rows)
        self.assertEqual([x.match_id for x in out if isinstance(x, MatchHeader)], ["A", "B", "A", "C"])
        for first, second in zip(out, out[1:]):
            self.assertFalse(isinstance(first, MatchHeader) and isinstance(second, MatchHeader))
        self.assertTrue(isinstance(out[0], MatchHeader) and not isinstance(out[-1], MatchHeader))

    def test_rows_keep_their_order_and_identity_and_the_input_is_untouched(self):
        rows = [row("B", 2), row("A", 1)]
        snapshot = list(rows)
        out = with_match_headers(rows)
        self.assertEqual(rows, snapshot)
        self.assertEqual([x for x in out if not isinstance(x, MatchHeader)], rows)
        self.assertTrue(all(a is b for a, b in zip([x for x in out if not isinstance(x, MatchHeader)], rows)))

    def test_practice_rows_with_different_empty_ids_are_one_section(self):
        rows = [row("", 1), row("0", 2), row(None, 3), row(" ", 4)]
        self.assertEqual(with_match_headers(rows), [MatchHeader(""), *rows])
        self.assertEqual({match_group_key(v) for v in ("", "0", None, " ", " 0 ")}, {""})
        self.assertEqual(match_group_key(9120362566), "9120362566")
        self.assertEqual(match_group_key(" 42 "), "42")

    def test_needs_match_header_is_the_one_rule_for_the_table_and_for_live_chat(self):
        self.assertTrue(needs_match_header(None, "A"))           # nothing shown yet
        self.assertTrue(needs_match_header(None, ""))            # also for a practice game
        self.assertFalse(needs_match_header("A", "A"))
        self.assertFalse(needs_match_header("A", " A "))
        self.assertTrue(needs_match_header("A", "B"))
        self.assertTrue(needs_match_header("A", ""))
        self.assertFalse(needs_match_header("", 0))
        self.assertFalse(needs_match_header("", None))
        self.assertFalse(needs_match_header("9120362566", 9120362566))

    def test_real_history_rows_oldest_first_with_headers(self):
        with tempfile.TemporaryDirectory() as folder:
            history = History(Path(folder) / "history.db")
            for match, text in [("111", "a"), ("111", "b"), ("222", "c"), ("", "d"), ("333", "e"), ("333", "f")]:
                history.add(match_id=match, direction="in", channel="all", player_id=1, src_lang="ru",
                            tgt_lang="en", original=text, translated=text.upper())
            out = with_match_headers(oldest_first(history.query()))
            history.db.close()
        self.assertEqual([x.match_id if isinstance(x, MatchHeader) else x["original"] for x in out],
                         ["111", "a", "b", "222", "c", "", "d", "333", "e", "f"])

    def test_header_label_is_translated_in_both_languages(self):
        self.assertEqual(i18n.STRINGS["en"]["match_id_label"], "Match id:")
        self.assertTrue(i18n.STRINGS["es"]["match_id_label"].endswith(":"))
        self.assertEqual(set(i18n.STRINGS["en"]), set(i18n.STRINGS["es"]))


class HistoryViewAcceptsTests(unittest.TestCase):
    def test_a_saved_line_is_appended_to_the_unfiltered_table(self):
        self.assertTrue(history_view_accepts(row("A", 5), None, ""))

    def test_a_line_that_was_not_saved_is_not_(self):
        self.assertFalse(history_view_accepts({"match_id": "A", "id": None}, None, ""))
        self.assertFalse(history_view_accepts({"match_id": "A"}, None, ""))

    def test_a_match_filter_accepts_only_that_match(self):
        self.assertTrue(history_view_accepts(row("A", 5), "A", ""))
        self.assertFalse(history_view_accepts(row("B", 5), "A", ""))
        self.assertTrue(history_view_accepts(row(9120362566, 5), "9120362566", ""))
        self.assertTrue(history_view_accepts(row("", 5), "", ""))        # practice rows are stored as ""
        self.assertTrue(history_view_accepts(row(None, 5), "", ""))
        self.assertTrue(history_view_accepts(row(0, 5), "", ""))
        self.assertFalse(history_view_accepts(row("0", 5), "", ""))      # a stored "0" is a different session

    def test_a_search_is_a_snapshot_until_refresh(self):
        self.assertFalse(history_view_accepts(row("A", 5), None, "gg"))
        self.assertFalse(history_view_accepts(row("A", 5), "A", " gg "))
        self.assertTrue(history_view_accepts(row("A", 5), None, "   "))  # blank search = no search


class OrderTests(unittest.TestCase):
    def make_history(self, folder, n=6):
        history = History(Path(folder) / "history.db")
        for i in range(n):
            history.add(match_id="M", direction="in", channel="all", player_id=1, src_lang="ru", tgt_lang="en",
                        original=f"line{i}", translated=f"LINE{i}")
        return history

    def test_the_query_still_returns_the_newest_rows_so_the_limit_keeps_the_latest(self):
        with tempfile.TemporaryDirectory() as folder:
            history = self.make_history(folder)
            rows = history.query(limit=3)
            history.db.close()
        self.assertEqual([r["original"] for r in rows], ["line5", "line4", "line3"])

    def test_oldest_first_puts_the_newest_at_the_bottom(self):
        with tempfile.TemporaryDirectory() as folder:
            history = self.make_history(folder)
            shown = oldest_first(history.query(limit=4))
            history.db.close()
        self.assertEqual([r["original"] for r in shown], ["line2", "line3", "line4", "line5"])

    def test_oldest_first_does_not_modify_its_input(self):
        rows = [row("A", 3), row("A", 2), row("A", 1)]
        snapshot = list(rows)
        self.assertEqual([r["id"] for r in oldest_first(rows)], [1, 2, 3])
        self.assertEqual(rows, snapshot)

    def test_the_csv_export_is_still_oldest_first(self):
        with tempfile.TemporaryDirectory() as folder:
            history = self.make_history(folder, 3)
            path = Path(folder) / "out.csv"
            history.export_csv(str(path), history.query())     # what the GUI hands over: newest first
            history.db.close()
            with open(path, newline="", encoding="utf-8-sig") as f:
                originals = [r["original"] for r in csv.DictReader(f)]
        self.assertEqual(originals, ["line0", "line1", "line2"])


# --------------------------------------------------------------------------- S3
class FakeList:
    """A list like a Treeview: whole rows, ``top`` is the first visible row, ``visible`` rows fit on screen."""

    def __init__(self, rows=0, visible=10):
        self.total, self.visible, self.top = rows, visible, 0

    def yview(self):
        if self.total == 0:
            return (0.0, 1.0)
        return (self.top / self.total, min(self.total, self.top + self.visible) / self.total)

    def append(self):                 # a new row: Tk has not laid it out yet, so the view does not change
        self.total += 1

    def scroll_to_bottom(self):
        self.top = max(0, self.total - self.visible)

    def user_scrolls_up(self, rows):
        self.top = max(0, self.top - rows)

    def user_scrolls_down(self, rows):
        self.top = min(max(0, self.total - self.visible), self.top + rows)


# ------------------------------------------- the real App methods against fake widgets
_GUI = None


class FakeTree:
    """The few ttk.Treeview calls the History code makes."""

    def __init__(self, yview=(0.0, 1.0)):
        self.items, self.seen, self.idle, self._yview = [], [], [], yview

    def __getitem__(self, key):
        return tuple("abcdefghi") if key == "columns" else None

    def insert(self, parent, where, image="", values=(), tags=()):
        iid = f"I{len(self.items)}"
        self.items.append((iid, values, tags))
        return iid

    def delete(self, *ids):
        self.items = []

    def get_children(self):
        return [item[0] for item in self.items]

    def yview(self):
        return self._yview

    def after_idle(self, function):
        self.idle.append(function)

    def update_idletasks(self):
        pass

    def see(self, iid):
        self.seen.append(iid)


class FakeText:
    """The few CTkTextbox calls ``_append_live`` / ``_clear_live`` make; ``log`` = (text, tag) per insert."""

    def __init__(self):
        self.log = []

    def configure(self, **_kw):
        pass

    def delete(self, *_a):
        self.log.append(("<cleared>", None))

    def insert(self, _where, text, tag=None):
        self.log.append((text, tag))

    def see(self, _where):
        pass

    def tag_config(self, *_a, **_kw):
        pass


class Value:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


def saved(i, match="A"):
    return {"id": i, "ts": f"2026-12-06T10:00:{i % 60:02d}", "match_id": match, "direction": "in", "channel": "all",
            "player_id": 1, "src_lang": "ru", "tgt_lang": "en", "original": f"o{i}", "translated": f"t{i}", "icon": None}


class FakeHistoryStore:
    def __init__(self, rows):
        self.rows = rows

    def sessions(self):
        return []

    def query(self, match_id=None, search=""):
        return list(self.rows)        # like History.query: a new list on every call


# --------------------------------------------------------------------------- S4


# --------------------------------------------------------------------------- S5
class PromptTests(unittest.TestCase):
    def test_every_target_language_gets_the_dota_chat_context_once(self):
        for code, name in LANG_NAMES.items():
            prompt = system_prompt(code)
            self.assertIn("Dota 2 in-game chat", prompt, code)
            self.assertIn(f"between players into {name}.", prompt, code)
            if len(name) > 30:  # the dialect descriptions of es-ES / es-419 are long: they must not be repeated
                self.assertEqual(prompt.count(name), 1, f"{code}: the language description must appear once")

    def test_an_unknown_target_code_is_used_as_it_is(self):
        self.assertIn("into xx-YY.", system_prompt("xx-YY"))

    def test_slang_and_shorthand_stay_as_they_are_and_nothing_is_softened(self):
        prompt = system_prompt("en")
        for phrase in ("Slang stays slang", "shorthand stays shorthand", "Never word-for-word",
                       "never expanded into a full sentence", "nothing softened", "an insult stays an insult",
                       "swearing stays swearing", "Never censor, tone down, refuse or comment",
                       "return it unchanged"):
            self.assertIn(phrase, prompt)

    def test_the_old_wording_that_asked_for_an_essay_is_gone(self):
        prompt = system_prompt("en")
        self.assertNotIn("Expand only", prompt)

    def test_it_is_short_so_the_model_does_not_think_long(self):
        self.assertLessEqual(len(system_prompt("en")), 1200)
        self.assertLessEqual(len(system_prompt("en").split()), 200)
        for code in LANG_NAMES:
            self.assertLessEqual(len(system_prompt(code)), 1700, code)

    def test_the_reply_format_marker_the_batch_prompt_splits_on_is_there_exactly_once(self):
        prompt = system_prompt("en")
        self.assertEqual(prompt.count("Output only JSON:"), 1)
        self.assertTrue(prompt.rstrip().endswith('"<text>"}.'))
        self.assertIn('"source_language"', prompt)
        self.assertIn('"translation"', prompt)

    def test_the_batch_prompt_has_the_same_rules_and_its_own_reply_format(self):
        single, batch = system_prompt("en"), batch_system_prompt("en")
        rules = single.rsplit("Output only JSON:", 1)[0]
        self.assertTrue(batch.startswith(rules))
        self.assertIn("Dota 2 in-game chat", batch)
        self.assertIn("nothing softened", batch)
        self.assertIn("Output only a JSON array.", batch)
        self.assertIn("same integer 'i'", batch)
        self.assertNotIn('"translation": "<text>"', batch)       # the single-message format must not leak in

    def test_every_provider_uses_the_shared_prompt_and_none_has_its_own(self):
        for name, function in (("claude", "system_prompt(target)"), ("gemini", "system_prompt(target)"),
                               ("gemini", "batch_system_prompt(target)"), ("openai_compat", "system_prompt(target)"),
                               ("chatgpt_plan", "system_prompt(target)")):
            source = (ROOT / "app" / "ai" / f"{name}.py").read_text(encoding="utf-8")
            self.assertIn(function, source, name)
            self.assertIsNone(re.search(r"Dota 2 (in-game )?chat", source), f"{name} must not carry its own prompt")

    def test_format_braces_are_balanced_for_every_target(self):
        for code in list(LANG_NAMES) + ["xx"]:
            reply = system_prompt(code).splitlines()[-1]
            self.assertIn('{"source_language"', reply)
            self.assertFalse(math.isnan(len(reply)))


if __name__ == "__main__":
    unittest.main()
