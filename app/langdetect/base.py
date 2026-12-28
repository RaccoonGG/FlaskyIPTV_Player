from dataclasses import dataclass


@dataclass(frozen=True)
class Prediction:
    lang: str            # lower-case code as the detector reports it ('ru-latn' stays distinct from 'ru')
    prob: float          # 0..1
    reliable: bool = True


@dataclass(frozen=True)
class Decision:
    skip: bool           # True: the message is already in the target language - do not translate it
    reason: str          # why (for logs/tests): target-language | disabled | too-short | too-long | script | low-confidence |
    lang: str = ""       #   other-language | unavailable | timeout | error | unsupported-target
    prob: float = 0.0


class LanguageDetector:
    """A detector returns its single best guess for a text; all safety rules live in ``rules.py``."""

    key = "?"            # setting value, e.g. "fasttext"
    name = "?"

    def predict(self, text: str) -> Prediction:  # pragma: no cover - interface
        raise NotImplementedError
