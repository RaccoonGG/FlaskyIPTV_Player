"""v2.0.0 parity checks: what the classic window showed in columns is still readable in the new one."""
import unittest

from app import uiapi
from tests.test_v1_2_27 import NODE, node_eval

REC = {"id": 7, "direction": "in", "channel": "team", "player_id": 0, "player_name": "Inneskof", "src_lang": "ru",
       "tgt_lang": "en", "original": "a", "translated": "b", "ts": "2026-12-20T17:10:05", "match_id": "91"}


class DetailColumnTests(unittest.TestCase):
    def test_a_line_carries_the_colour_word_even_when_it_has_a_name(self):
        line = uiapi.chat_line(REC)
        self.assertEqual((line["name"], line["slot"]), ("Inneskof", "Blue"))

    def test_no_colour_word_for_my_own_lines_or_unknown_seats(self):
        self.assertEqual(uiapi.chat_line(dict(REC, direction="out"))["slot"], "")
        self.assertEqual(uiapi.chat_line(dict(REC, player_id=None))["slot"], "")
        self.assertEqual(uiapi.chat_line(dict(REC, player_id=99))["slot"], "")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_history_detail_names_type_channel_colour_and_date(self):
        heads = node_eval("""(() => { const T = ui._test, out = [];
          let box = {innerHTML: ""}; T.setDom(() => null, {querySelector: (q) => q === "#detail" ? box : null});
          for (const extra of [{dir: "in"}, {dir: "out", slot: ""}, {dir: "voice", channel: ""}]) {
            T.S.history = [T.history.toLine(Object.assign({name: "Inneskof", slot: "Blue", channel: "allies", date: "2026-12-20", time: "17:10"}, extra))];
            T.S.sel = 0; out.push(T.history.renderHistory().match(/<div class="pl note">([^<]*)<\\/div>/)[1]); }
          return out; })()""")
        self.assertEqual(heads[0], "Received · Allies · Blue · 2026-12-20 17:10")
        self.assertEqual(heads[1], "Sent · Allies · 2026-12-20 17:10")
        self.assertEqual(heads[2], "🎤 Voice · Blue · 2026-12-20 17:10")


if __name__ == "__main__":
    unittest.main()
