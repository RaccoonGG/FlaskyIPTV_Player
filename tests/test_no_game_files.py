"""Guard (1.2.18): the app never reads or changes Dota's own files.

The only things this app does inside Dota's folder are what app/dota.py does: write (and later remove) its one GSI
cfg file under ``game/dota/cfg/gamestate_integration/``. Game assets (``pak01_*.vpk`` archives, fonts, textures,
panorama files, replays, ...) are never opened. Incoming data comes through GSI only; screen pixels and the OS are
the only other sources, and they are listed in docs/SAFETY_AUDIT.md.

This test is the pinned list: adding a module that touches the game folder needs a review and an update of the
list below, not an edit of the forbidden words.
"""
import re
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"

# Modules that may know where Dota is installed (to put / remove the one GSI cfg file, or to ask the user for it).
# uiapi.py (1.2.27, reviewed): the new window's "Dota folder" setting; it only hands the text to Engine.set_dota_dir
# and never opens, lists or reads a path itself (pinned by tests/test_v1_2_27.py).
MAY_USE_THE_GAME_FOLDER = {"core.py", "dota.py", "config.py", "uiapi.py"}

FORBIDDEN = (
    r"pak01", r"\.vpk\b", r"\bvpk\b", r"panorama", r"radiance", r"AddFontResource", r"\.vtex", r"vtex_c",
    r"\bsteamapps\b.*\.(?:vpk|otf|ttf|bin|dat)", r"\.dem\b", r"npc_heroes", r"game[/\\]dota[/\\](?!cfg)",
)


def sources():
    for path in sorted(APP.rglob("*.py")):
        yield path, path.read_text(encoding="utf-8")


def code_only(text: str) -> str:
    """Without comments, so a sentence like 'nothing is read from the game files' is not flagged."""
    return "\n".join(line.split("#", 1)[0] for line in text.split("\n"))


class NoGameFileTests(unittest.TestCase):
    def test_no_module_names_a_game_asset(self):
        for path, text in sources():
            if path.name == "dota.py":
                continue  # finds the install through Steam's library list and writes the cfg file
            for pattern in FORBIDDEN:
                for line in code_only(text).split("\n"):
                    stripped = line.strip()
                    if stripped.startswith(('"""', "'''")) or stripped.startswith(("*", "-")):
                        continue
                    self.assertIsNone(re.search(pattern, line, re.I), f"{path.name}: {line.strip()}")

    def test_only_the_known_modules_know_the_game_folder(self):
        for path, text in sources():
            if path.name in MAY_USE_THE_GAME_FOLDER:
                continue
            self.assertNotRegex(code_only(text), r"dota_dir|find_dota_dir|\.dota_dir", path.name)

    def test_dota_py_only_handles_the_gsi_cfg_file(self):
        text = (APP / "dota.py").read_text(encoding="utf-8")
        for pattern in (r"pak01", r"\.vpk", r"panorama", r"\.otf", r"\.dem\b"):
            self.assertIsNone(re.search(pattern, text, re.I), pattern)
        # every path built from the game folder goes through cfg_path() or the old cfg file names
        self.assertIn('"cfg" / "gamestate_integration"', text)

    def test_nothing_in_the_app_opens_a_file_from_the_game_folder_but_dota_py(self):
        for path, text in sources():
            if path.name == "dota.py":
                continue
            for line in code_only(text).split("\n"):
                if re.search(r"dota_dir", line) and re.search(r"open\(|read_bytes|read_text|write_|\.unlink|rglob|iterdir|listdir",
                                                              line):
                    self.fail(f"{path.name}: {line.strip()}")

    def test_the_removed_readers_stay_removed(self):
        for name in ("gamefont.py",):
            self.assertFalse((APP / name).exists(), name)
        from app import heroid
        self.assertFalse(hasattr(heroid, "HeroLibrary"))
        self.assertFalse(hasattr(heroid, "read_portraits"))


if __name__ == "__main__":
    unittest.main()
