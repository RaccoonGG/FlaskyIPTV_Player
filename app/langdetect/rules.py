"""Safety rules around a detector. A message is skipped only when ALL of them pass; anything else is translated.

R1 supported target     R2 enough text to judge     R3 script gate (no library)
R4 detector says "the target language" with a conservative probability
"""
import re
import unicodedata
from collections import Counter

from .base import Decision, LanguageDetector, Prediction
from .guard import DetectorTimeout

# Per-detector minimum probability. fastText's probabilities track correctness; CLD3's do not (it is the more
# permissive option, see the Settings explanation), so raising its threshold barely helps.
THRESHOLDS = {"fasttext": 0.95, "cld3": 0.90}
# Optional per-target overrides: {(detector_key, target_base): threshold}. Empty until real chat data asks for one.
TARGET_THRESHOLDS: dict[tuple[str, str], float] = {}
MIN_LETTERS = 10
MIN_WORDS = 2
MAX_CHARS = 1000   # Dota chat lines are far shorter; anything longer is not judged locally (and not fed to a native library)

# Targets that are never skipped locally: the detectors only report "zh" and cannot tell Simplified from
# Traditional, so a skip could leave text in the wrong script.
UNSUPPORTED_TARGETS = {"zh"}

# Detector labels that count as the same language as the target (indistinguishable to a detector).
_GROUPS = {"sr": {"sr", "hr", "bs", "sh"}, "no": {"no", "nb", "nn"}, "he": {"he", "iw"}, "id": {"id", "in"}}

# Script the target language is written in (default: Latin).
_TARGET_SCRIPT = {"ru": "cyrillic", "uk": "cyrillic", "bg": "cyrillic", "be": "cyrillic", "mk": "cyrillic",
                  "kk": "cyrillic", "ar": "arabic", "fa": "arabic", "he": "hebrew", "hi": "devanagari",
                  "ko": "hangul", "th": "thai", "el": "greek", "ja": "japanese"}
# Letters that exist in another Cyrillic language but never in the target: seeing one prevents a skip.
_FOREIGN_CYRILLIC = {"ru": set("іїєґўђћљњџѣ"), "uk": set("ыэёъ"), "bg": set("ыэёіїєґў"), "be": set("ыэёіїєґ")}
# Latin-letter chat/Dota words that are normal inside non-Latin chat ("ты noob?", "купи ward").
CHAT_TERMS = frozenset("mid top bot noob nub carry gank push ult ulti rosh roshan tp bkb ward wards smoke gg wp ez gl "
                       "hf lol afk report feed feeding farm support supp pls plz ok".split())

_SCRIPT_KEYS = (("LATIN", "latin"), ("CYRILLIC", "cyrillic"), ("CJK", "han"), ("HANGUL", "hangul"),
                ("ARABIC", "arabic"), ("THAI", "thai"), ("GREEK", "greek"), ("HEBREW", "hebrew"),
                ("DEVANAGARI", "devanagari"), ("HIRAGANA", "kana"), ("KATAKANA", "kana"))
_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)


def target_base(target: str) -> str:
    return (target or "").lower().replace("_", "-").split("-")[0]


def target_group(target: str) -> set[str]:
    base = target_base(target)
    return set(_GROUPS.get(base, {base}))


def _script(char: str):
    if not char.isalpha():
        return None
    name = unicodedata.name(char, "")
    for key, script in _SCRIPT_KEYS:
        if key in name:
            return script
    return "other"


def script_gate(text: str, target: str) -> bool:
    """Rule-based safety gate (no library): Latin targets reject any non-Latin letter; other scripts need their
    own script only (known chat terms in Latin letters are ignored); a letter that belongs to a *different*
    Cyrillic language blocks the skip."""
    base = target_base(target)
    required = _TARGET_SCRIPT.get(base, "latin")
    if required != "latin":
        text = re.sub(r"[A-Za-z]+", lambda m: "" if m.group(0).lower() in CHAT_TERMS else m.group(0), text)
    counts = Counter(filter(None, (_script(c) for c in text)))
    if not counts:
        return False
    if required == "cyrillic":
        if set(counts) != {"cyrillic"}:
            return False
        return not (set(text.lower()) & _FOREIGN_CYRILLIC.get(base, set()))
    if required == "japanese":
        return set(counts) <= {"kana", "han"} and "kana" in counts
    return set(counts) == {required}


def eligible(text: str, min_letters: int = MIN_LETTERS, min_words: int = MIN_WORDS) -> bool:
    return len(_LETTER.findall(text)) >= min_letters and len(text.split()) >= min_words


def threshold_for(detector_key: str, target: str) -> float:
    return TARGET_THRESHOLDS.get((detector_key, target_base(target)), THRESHOLDS.get(detector_key, 0.95))


def decide(text: str, target: str, detector: LanguageDetector | None) -> Decision:
    """Should this message be skipped because it is already in ``target``?"""
    base = target_base(target)
    if not base or base in UNSUPPORTED_TARGETS:
        return Decision(False, "unsupported-target")
    if detector is None:
        return Decision(False, "unavailable")
    if len(text) > MAX_CHARS:
        return Decision(False, "too-long")
    if not eligible(text):
        return Decision(False, "too-short")
    if not script_gate(text, target):
        return Decision(False, "script")
    try:
        prediction: Prediction = detector.predict(text)
    except DetectorTimeout:
        return Decision(False, "timeout")
    except Exception:
        return Decision(False, "error")
    if prediction.lang not in target_group(target):
        return Decision(False, "other-language", prediction.lang, prediction.prob)
    if prediction.prob < threshold_for(detector.key, target):
        return Decision(False, "low-confidence", prediction.lang, prediction.prob)
    return Decision(True, "target-language", prediction.lang, prediction.prob)
