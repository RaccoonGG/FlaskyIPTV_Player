"""Local (offline) language detection used to skip translating messages that are already in the target language.

Order of decisions in ``Engine.on_message``: own-message echo -> the user's "messages that are not translated" list
-> this package -> the translation provider. Anything uncertain is translated; every failure is fail-open.
"""
from .base import Decision, LanguageDetector, Prediction
from .detectors import DETECTORS, Cld3Detector, FastTextDetector, create_detector
from .filter import LocalLanguageFilter
from .rules import decide, script_gate, target_group

__all__ = ["Decision", "LanguageDetector", "Prediction", "DETECTORS", "Cld3Detector", "FastTextDetector",
           "create_detector", "LocalLanguageFilter", "decide", "script_gate", "target_group"]
