"""The two selectable detectors. Both import their native library lazily so a missing/broken install only
disables local detection (fail-open) instead of the app."""
import hashlib
import logging
import threading
from pathlib import Path

from .base import LanguageDetector, Prediction

log = logging.getLogger(__name__)

# Facebook's lid.176.ftz (fastText language identification, 176 languages), CC BY-SA 3.0, shipped unmodified.
FASTTEXT_MODEL_SHA256 = "8f3472cfe8738a7b6099e8e999c3cbfae0dcd15696aac7d7738a8039db603e83"
FASTTEXT_MODEL_BYTES = 938013


class FastTextDetector(LanguageDetector):
    key = "fasttext"
    name = "fastText"

    def __init__(self, model_path: Path, expected_sha256: str = FASTTEXT_MODEL_SHA256):
        data = Path(model_path).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected_sha256:
            raise ValueError("language model file does not match the expected SHA-256")
        import fasttext
        self._model = fasttext.load_model(str(model_path))
        self._lock = threading.Lock()   # the binding is not guaranteed to be thread-safe

    def predict(self, text: str) -> Prediction:
        with self._lock:
            labels, probs = self._model.predict(text.replace("\n", " "), k=1)
        if not labels:
            return Prediction("und", 0.0, False)
        return Prediction(labels[0].replace("__label__", "").lower(), float(probs[0]), True)


class Cld3Detector(LanguageDetector):
    key = "cld3"
    name = "CLD3"

    def __init__(self, *_ignored, **_ignored_kw):
        import gcld3
        self._model = gcld3.NNetLanguageIdentifier(min_num_bytes=0, max_num_bytes=1000)
        self._lock = threading.Lock()

    def predict(self, text: str) -> Prediction:
        with self._lock:
            result = self._model.FindLanguage(text)
        return Prediction((result.language or "und").lower(), float(result.probability), bool(result.is_reliable))


# setting value -> class. Order is the order shown in Settings.
DETECTORS = {"fasttext": FastTextDetector, "cld3": Cld3Detector}
DEFAULT_DETECTOR = "fasttext"


def create_detector(key: str, model_path: Path) -> LanguageDetector:
    """Raises on any problem (missing library, bad model file); the caller treats that as 'unavailable'."""
    cls = DETECTORS.get(key) or DETECTORS[DEFAULT_DETECTOR]
    return cls(model_path)
