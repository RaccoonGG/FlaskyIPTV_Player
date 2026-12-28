"""The READMEs: pictures and links exist, anchors resolve, the settings paths name real tabs, the layout names real files."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
READMES = {name: (ROOT / name).read_text(encoding="utf-8") for name in ("README.md", "README.es.md")}
LINK = re.compile(r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(([^)\s]+)\)|(?:href|src)=\"([^\"]+)\"")


def targets(text):
    return [a or b for a, b in LINK.findall(text)]


def slug(heading):
    """GitHub's anchor for a heading: lower case, punctuation dropped (letters with accents stay), spaces to dashes."""
    text = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return text.replace(" ", "-")


def tab_labels(lang):
    source = (ROOT / "app" / "webui" / "i18n.js").read_text(encoding="utf-8")
    found = {}
    for key, value in re.findall(r'\b(tab_\w+): "([^"]+)"', source):
        found.setdefault(key, []).append(value)
    return {values[0 if lang == "en" else 1] for values in found.values()}


class ReadmeTests(unittest.TestCase):
    def test_every_local_link_and_picture_exists(self):
        for name, text in READMES.items():
            for target in targets(text):
                if target.startswith(("http", "#", "../../")):      # "../../releases" is a GitHub page, not a file
                    continue
                self.assertTrue((ROOT / target).is_file(), f"{name}: {target}")

    def test_every_anchor_has_its_heading(self):
        for name, text in READMES.items():
            headings = {slug(h) for h in re.findall(r"^#{1,4} (.+)$", text, re.M)}
            anchors = [t[1:] for t in targets(text) if t.startswith("#")]
            self.assertTrue(anchors, name)
            for anchor in anchors:
                self.assertIn(anchor, headings, f"{name}: #{anchor}")

    def test_no_screenshot_is_left_unused_and_each_language_shows_its_own(self):
        used = {name: {t for t in targets(text) if t.startswith("docs/screenshots/")} for name, text in READMES.items()}
        on_disk = {f"docs/screenshots/{p.name}" for p in (ROOT / "docs" / "screenshots").iterdir()}
        self.assertEqual(on_disk, used["README.md"] | used["README.es.md"])
        self.assertEqual({t.replace(".webp", "-es.webp") for t in used["README.md"]}, used["README.es.md"])

    def test_settings_paths_name_tabs_the_window_has(self):
        game_menus = {"Video", "Vídeo"}                                     # Dota's own settings
        for name, text in READMES.items():
            lang = "es" if ".es." in name else "en"
            word = "Ajustes" if lang == "es" else "Settings"
            tabs = tab_labels(lang)
            self.assertEqual(len(tabs), 6, name)
            starts = [m.end() for m in re.finditer(word + " → ", text)]
            self.assertGreater(len(starts), 8, name)
            allowed = re.compile("(?:" + "|".join(sorted(map(re.escape, tabs | game_menus), key=len, reverse=True)) + r")(?!\w)")
            for at in starts:                       # whatever follows "Settings → " must be one of the window's tabs
                self.assertRegex(text[at:at + 40], "^" + allowed.pattern, f"{name}: {word} → {text[at:at + 30]!r}")

    def test_the_project_layout_names_real_files(self):
        block = READMES["README.md"].split("```\napp/\n", 1)[1].split("```", 1)[0]
        names = re.findall(r"^  (\S+)", block, re.M)
        self.assertIn("webwindow.py", names)
        for entry in names:
            self.assertTrue((ROOT / "app" / entry).exists(), entry)
        self.assertNotIn("gui.py", names)

    def test_both_languages_tell_about_the_new_window_and_its_requirement(self):
        for name, text in READMES.items():
            for needed in ("WebView2", "2.0", "%APPDATA%\\DotaChatTranslator\\", "webview\\"):
                self.assertIn(needed, text, f"{name}: {needed}")


if __name__ == "__main__":
    unittest.main()
