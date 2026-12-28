import tempfile
import unittest
from pathlib import Path

from app import dota

TOKEN = "t0ken_ABCDEFGHIJKLMNOPQRSTUVWX-1234"


class GsiCfgTokenTests(unittest.TestCase):
    def test_cfg_without_token_matches_the_legacy_layout(self):
        text = dota.cfg_content(53123)
        self.assertNotIn('"auth"', text)
        self.assertIn('"uri"        "http://127.0.0.1:53123/"', text)

    def test_cfg_with_token_has_an_auth_section_before_data(self):
        text = dota.cfg_content(53123, TOKEN)
        self.assertIn('"auth"', text)
        self.assertIn(f'"token"  "{TOKEN}"', text)
        self.assertLess(text.index('"auth"'), text.index('"data"'))
        for section in ("provider", "map", "player", "hero", "events"):
            self.assertIn(f'"{section}"', text)

    def test_tokens_that_could_break_the_vdf_file_are_refused(self):
        for bad in ('abc"def' * 4, "short", "x" * 129, 'quote"' + "a" * 20, "new\nline" + "a" * 20, "sp ace" + "a" * 20):
            self.assertFalse(dota.is_valid_token(bad), bad)
            with self.assertRaises(ValueError):
                dota.cfg_content(53123, bad)
        self.assertTrue(dota.is_valid_token(TOKEN))
        self.assertFalse(dota.is_valid_token(None))

    def test_install_and_detection_include_the_token(self):
        with tempfile.TemporaryDirectory() as folder:
            dota_dir = Path(folder) / "dota"
            (dota_dir / "cfg").mkdir(parents=True)
            self.assertFalse(dota.is_installed(dota_dir, 53123, TOKEN))
            dota.install(dota_dir, 53123, TOKEN)
            self.assertTrue(dota.is_installed(dota_dir, 53123, TOKEN))
            # An old cfg (no token) or another token must be detected as outdated and rewritten.
            self.assertFalse(dota.is_installed(dota_dir, 53123, "other_" + TOKEN))
            self.assertFalse(dota.is_installed(dota_dir, 53123, ""))
            dota.install(dota_dir, 53123, "")
            self.assertFalse(dota.is_installed(dota_dir, 53123, TOKEN))


if __name__ == "__main__":
    unittest.main()
