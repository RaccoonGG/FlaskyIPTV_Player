"""The code base is written in English: comments, docstrings, log/error messages and UI fallbacks.

Spanish is allowed only as *data*: the Spanish interface table (STRINGS["es"]), native language names, the
translation prompt's dialect examples, Whisper hallucination filters and glossary examples. Anything else
containing Spanish punctuation/accents fails this test, so untranslated messages cannot creep back in.
"""
import io
import re
import tokenize
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPANISH_MARKS = re.compile(r"[áéíóúñ¿¡ÁÉÍÓÚÑ]")
# (file, text that may legitimately appear) - native names, examples and filters, not code language.
ALLOWED = {
    "app/i18n.py": ("Español", "Español (España)", "Español (Latinoamérica)"),
    "app/ai/prompt.py": ("tío", "chaval", "flipar", "currarse", "ustedes", "agarrar", "chévere", "pana",
                         "farmear", "vosotros"),
    "app/voice/service.py": ("suscr[ií]bete", "gracias por ver"),
    "app/translator.py": ("Espíritu del Vacío",),
}
SKIP_DIRS = {"__pycache__"}


def python_files():
    for folder in ("app", "tools"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            if not SKIP_DIRS & set(path.parts):
                yield path
    yield ROOT / "run.py"


def spanish_locale_lines(path: Path) -> range:
    """Line range of STRINGS['es'] in i18n.py (the Spanish interface table is data)."""
    if path.name != "i18n.py":
        return range(0)
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    start = next(i for i, line in enumerate(lines, 1) if line.startswith('    "es": {'))
    end = next(i for i, line in enumerate(lines, 1) if line.startswith('    "en": {'))
    return range(start, end)


class EnglishSourceTests(unittest.TestCase):
    def test_no_spanish_in_comments_strings_or_docstrings(self):
        offenders = []
        for path in python_files():
            relative = path.relative_to(ROOT).as_posix()
            locale = spanish_locale_lines(path)
            source = path.read_text(encoding="utf-8-sig")
            for token in tokenize.generate_tokens(io.StringIO(source).readline):
                if token.type not in (tokenize.STRING, tokenize.COMMENT, getattr(tokenize, "FSTRING_MIDDLE", -1)):
                    continue
                line = token.start[0]
                if line in locale or not SPANISH_MARKS.search(token.string):
                    continue
                allowed = ALLOWED.get(relative, ())
                remaining = token.string
                for phrase in sorted(allowed, key=len, reverse=True):
                    remaining = remaining.replace(phrase, "")
                if SPANISH_MARKS.search(remaining):
                    offenders.append(f"{relative}:{line}: {token.string[:90]!r}")
        self.assertEqual(offenders, [], "Spanish text outside the Spanish locale table:\n" + "\n".join(offenders))

    def test_the_spanish_locale_table_is_still_present_and_complete(self):
        from app import i18n
        self.assertEqual(set(i18n.STRINGS["es"]), set(i18n.STRINGS["en"]),
                         "every interface string needs both an English and a Spanish entry")

    def test_every_translated_key_is_formatted_with_the_same_placeholders(self):
        from app import i18n
        placeholder = re.compile(r"\{(\w+)")
        for key, english in i18n.STRINGS["en"].items():
            self.assertEqual(sorted(placeholder.findall(english)),
                             sorted(placeholder.findall(i18n.STRINGS["es"][key])), key)


class ProviderTextLocalisationTests(unittest.TestCase):
    def test_provider_labels_and_hints_follow_the_ui_language(self):
        from app import i18n
        self.addCleanup(i18n.set_lang, "en")
        i18n.set_lang("en")
        self.assertEqual(i18n.provider_text("label", "groq", "x"), "Groq (very fast · free plan)")
        self.assertEqual(i18n.provider_text("hint", "custom", "x"), "model name (e.g. qwen3:8b)")
        i18n.set_lang("es")
        self.assertEqual(i18n.provider_text("label", "groq", "x"), "Groq (muy rápido · plan gratuito)")
        self.assertEqual(i18n.provider_text("hint", "custom", "x"), "nombre del modelo (p. ej. qwen3:8b)")
        self.assertEqual(i18n.provider_text("label", "claude", "Claude (Anthropic)"), "Claude (Anthropic)")  # fallback

    def test_every_localised_provider_text_matches_the_provider_definition(self):
        from app import i18n
        from app.ai.openai_compat import PRESETS
        for pid in ("groq", "openrouter", "custom"):
            self.assertEqual(i18n.STRINGS["en"][f"engine_label_{pid}"], PRESETS[pid]["label"])
        self.assertEqual(i18n.STRINGS["en"]["engine_hint_custom"], PRESETS["custom"]["hint"])


if __name__ == "__main__":
    unittest.main()
