"""Offline benchmark of local language detectors for the "skip translation if already in the target language" stage.

    python tools/bench_langdetect.py                           # bundled synthetic Dota-chat samples
    python tools/bench_langdetect.py --history path/to/history.db   # real chat: compares with the provider's labels
    python tools/bench_langdetect.py --samples my.jsonl --target en --target ru

Only detectors that are installed are run (cld3-py, py3langid, fasttext-predict + a lid.176.ftz model, pycld2,
lingua-language-detector). The decisive metric is the FALSE-SKIP count: messages NOT in the target language that
the detector would have skipped. Coverage (how many target-language messages are safely skipped) is secondary.
"""
import argparse
import json
import re
import sqlite3
import statistics
import sys
import time
import tracemalloc
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SAMPLES = ROOT / "tests" / "fixtures" / "langdetect_samples.jsonl"

# Languages a detector may report that count as the same *target* for skipping purposes
# (Serbian/Croatian/Bosnian are one mutually intelligible language to a detector).
GROUPS = {"sr": {"sr", "hr", "bs", "sh"}, "zh": {"zh", "zh-cn", "zh-tw", "zh-hans", "zh-hant", "zh-latn-never"},
          "no": {"no", "nb", "nn"}, "he": {"he", "iw"}, "id": {"id", "in"}}


def group(code: str) -> set[str]:
    code = code.lower()
    return GROUPS.get(code, {code})


def canonical_target(code: str) -> str:
    """'es-419' -> 'es', 'zh-CN' -> 'zh', 'en-US' -> 'en'."""
    return code.lower().split("-")[0].replace("_", "-") if code.lower() not in ("zh-cn", "zh-tw") else "zh"


@dataclass
class Prediction:
    lang: str            # lower-case code as the detector reports it ('ru-latn' stays distinct from 'ru')
    prob: float          # 0..1
    reliable: bool       # detector's own reliability flag (True when it has none)


class Detector:
    name = "?"

    def predict(self, text: str) -> Prediction:  # pragma: no cover - interface
        raise NotImplementedError


class Cld3(Detector):
    name = "cld3-py"

    def __init__(self):
        import gcld3
        self._model = gcld3.NNetLanguageIdentifier(min_num_bytes=0, max_num_bytes=1000)

    def predict(self, text):
        r = self._model.FindLanguage(text)
        return Prediction((r.language or "und").lower(), float(r.probability), bool(r.is_reliable))


class Py3Langid(Detector):
    name = "py3langid"

    def __init__(self):
        from py3langid.langid import MODEL_FILE, LanguageIdentifier
        self._model = LanguageIdentifier.from_model_file(MODEL_FILE, norm_probs=True)

    def predict(self, text):
        lang, prob = self._model.classify(text)
        return Prediction(lang.lower(), float(prob), True)


class FastText(Detector):
    name = "fastText lid.176.ftz"

    def __init__(self, model_path: str):
        import fasttext
        self._model = fasttext.load_model(model_path)

    def predict(self, text):
        labels, probs = self._model.predict(text.replace("\n", " "), k=1)
        return Prediction(labels[0].replace("__label__", "").lower(), float(probs[0]), True)


class Cld2(Detector):
    name = "pycld2 (CLD2)"

    def __init__(self):
        import pycld2
        self._cld2 = pycld2

    def predict(self, text):
        try:
            reliable, _n, details = self._cld2.detect(text, bestEffort=True)
        except Exception:
            return Prediction("und", 0.0, False)
        code, percent = details[0][1], details[0][2]
        return Prediction("und" if code in ("un", "xx") else code.lower(), percent / 100.0, bool(reliable))


class Lingua(Detector):
    name = "lingua (all languages, high accuracy)"

    def __init__(self):
        from lingua import LanguageDetectorBuilder
        self._model = LanguageDetectorBuilder.from_all_languages().build()

    def predict(self, text):
        values = self._model.compute_language_confidence_values(text)
        if not values:
            return Prediction("und", 0.0, False)
        top = values[0]
        return Prediction(top.language.iso_code_639_1.name.lower(), float(top.value), True)


class LinguaRestricted(Lingua):
    """Lingua used as its authors intend: restricted to the languages that can actually occur in the chat."""
    name = "lingua (restricted to 24 chat languages)"
    CODES = ("EN RU ES PT TR DE UK SR HR BS PL ZH FR IT ID RO BG CS HU AR KO TH NL SV").split()

    def __init__(self):
        from lingua import IsoCode639_1, Language, LanguageDetectorBuilder
        languages = [Language.from_iso_code_639_1(getattr(IsoCode639_1, code)) for code in self.CODES]
        self._model = LanguageDetectorBuilder.from_languages(*languages).build()


def available_detectors(model_path: str | None, only: str | None = None):
    found, skipped = [], {}
    for cls, args in ((Cld3, ()), (Py3Langid, ()), (Cld2, ()), (Lingua, ()), (LinguaRestricted, ())):
        if only and only.lower() not in cls.name.lower():
            continue
        try:
            found.append(cls(*args))
        except Exception as exc:
            skipped[cls.name] = f"{type(exc).__name__}: {str(exc)[:70]}"
    if model_path and (not only or only.lower() in FastText.name.lower()):
        try:
            found.append(FastText(model_path))
        except Exception as exc:
            skipped[FastText.name] = f"{type(exc).__name__}: {str(exc)[:70]}"
    return found, skipped


# --------------------------------------------------------------------------- data
def load_samples(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_history(path: Path):
    """Real chat from the app's history.db.

    The history only stores lines that were actually TRANSLATED (lines the provider found to be in the target
    language are not saved), so every row is a message that needed translation: a detector that would skip it
    makes a FALSE SKIP. ``target`` is the language it was translated into.
    """
    rows = sqlite3.connect(str(path)).execute(
        "select original, src_lang, tgt_lang from messages where direction='in' and original is not null "
        "and tgt_lang is not null and tgt_lang != ''").fetchall()
    return [{"text": t, "lang": canonical_target(src) if src and src != "?" else "und",
             "target": canonical_target(tgt)} for t, src, tgt in rows if t]


def history_report(detectors, samples, threshold_by_name: dict, min_letters: int, min_words: int, show: int):
    """Every skip on a history row is a false skip (the row was translated because it needed it)."""
    print(f"\n##### REAL CHAT (history): {len(samples)} translated incoming messages; any skip below is a FALSE SKIP")
    for det in detectors:
        key = next((k for k in threshold_by_name if k.lower() in det.name.lower()), None)
        thresholds = [float(threshold_by_name[key])] if key else [0.5, 0.7, 0.9, 0.95]
        preds = [det.predict(s["text"]) for s in samples]
        for thr in thresholds:
            skipped = [(s, p) for s, p in zip(samples, preds)
                       if eligible(s["text"], min_letters, min_words) and script_gate(s["text"], s["target"])
                       and p.lang in group(s["target"]) and p.prob >= thr]
            print(f"  {det.name:44s} thr {thr:.2f}: false skips {len(skipped):>4}/{len(samples)}"
                  f" ({len(skipped) / max(1, len(samples)) * 100:.2f}%)")
            for s, p in skipped[:show]:
                print(f"       [{s['lang']} -> {s['target']}] {s['text'][:70]!r} detected {p.lang} {p.prob:.2f}")


# The benchmark measures the rules that ship in the app (app/langdetect/rules.py), not a private copy.
sys.path.insert(0, str(ROOT))
from app.langdetect.rules import CHAT_TERMS, script_gate  # noqa: E402,F401

LETTER = re.compile(r"[^\W\d_]", re.UNICODE)


def letters(text: str) -> int:
    return len(LETTER.findall(text))


def eligible(text: str, min_letters: int, min_words: int) -> bool:
    """Rule R2: short / abbreviation-only messages are never skipped."""
    return letters(text) >= min_letters and len(text.split()) >= min_words


# --------------------------------------------------------------------------- evaluation
def evaluate(detector: Detector, samples, preds, target: str, threshold: float, min_letters: int, min_words: int,
             require_reliable: bool, use_gate: bool = True):
    tgt = group(target)
    tp = fn = fs = 0
    false_skips, mixed_fs, und_skips = [], 0, 0
    positives = negatives = mixed = 0
    for s, p in zip(samples, preds):
        skip = (eligible(s["text"], min_letters, min_words) and (not use_gate or script_gate(s["text"], target))
                and p.lang in tgt and p.prob >= threshold and (p.reliable or not require_reliable))
        lang = s["lang"]
        if lang == "und":
            und_skips += skip
        elif lang == "mixed":
            mixed += 1
            if skip:
                mixed_fs += 1
                false_skips.append((s, p))
        elif group(canonical_target(lang) if lang not in ("ru-Latn", "sr-Cyrl") else lang) & tgt and lang == target:
            positives += 1
            tp += skip
            fn += (not skip)
        else:
            negatives += 1
            if skip:
                fs += 1
                false_skips.append((s, p))
    return dict(positives=positives, negatives=negatives, mixed=mixed, tp=tp, fn=fn, false_skips=fs,
                mixed_false_skips=mixed_fs, coverage=tp / positives if positives else float("nan"),
                false_skip_rate=fs / negatives if negatives else 0.0, und_skips=und_skips, offenders=false_skips)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", type=Path, default=DEFAULT_SAMPLES)
    ap.add_argument("--history", type=Path)
    ap.add_argument("--model", default=None, help="path to lid.176.ftz for the fastText candidate")
    ap.add_argument("--target", action="append", help="target language code (repeatable); default: en ru es pt")
    ap.add_argument("--min-letters", type=int, default=10)
    ap.add_argument("--min-words", type=int, default=2)
    ap.add_argument("--show-offenders", type=int, default=6)
    ap.add_argument("--no-gate", action="store_true", help="disable the script gate (to see its effect)")
    ap.add_argument("--holdout", type=Path, help="second sample file: evaluated with thresholds FROZEN from --freeze")
    ap.add_argument("--freeze", default="fastText=0.95,py3langid=0.6,cld3=0.7",
                    help="name=threshold pairs used for the hold-out (substring of the detector name)")
    ap.add_argument("--only", help="run just this detector (substring of its name) - use one process per detector "
                                   "to get a meaningful memory figure")
    args = ap.parse_args()
    samples = load_history(args.history) if args.history else load_samples(args.samples)
    targets = args.target or ["en", "ru", "es", "pt"]
    frozen_default = dict(item.split("=") for item in args.freeze.split(","))
    import resource
    base_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    t_init = time.perf_counter()
    detectors, skipped = available_detectors(args.model, args.only)
    init_seconds = time.perf_counter() - t_init
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    print(f"[init {init_seconds:.2f}s, process RSS {base_rss:.0f} -> {rss:.0f} MB]")
    print(f"{len(samples)} samples | {Counter(s['lang'] for s in samples).most_common(6)} ...")
    for name, why in skipped.items():
        print(f"  (not run) {name}: {why}")
    if args.history:
        history_report(detectors, samples, frozen_default, args.min_letters, args.min_words, args.show_offenders)
        return {}
    results = {}
    for det in detectors:
        tracemalloc.start()
        t0 = time.perf_counter()
        preds = [det.predict(s["text"]) for s in samples]
        total = time.perf_counter() - t0
        _cur, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        lat = []
        for s in samples[:200]:
            a = time.perf_counter()
            det.predict(s["text"])
            lat.append((time.perf_counter() - a) * 1000)
        results[det.name] = preds
        rss_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
        print(f"\n=== {det.name}: {total / len(samples) * 1000:.3f} ms/msg mean, p95 {sorted(lat)[int(len(lat) * .95)]:.3f} ms, "
              f"process RSS after running {rss_after:.0f} MB (baseline {base_rss:.0f} MB)")
        for target in targets:
            print(f"  target={target}")
            best = None
            for thr in (0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99):
                r = evaluate(det, samples, preds, target, thr, args.min_letters, args.min_words, False, not args.no_gate)
                print(f"    thr {thr:.2f}: false-skips {r['false_skips']:>3}/{r['negatives']} (+{r['mixed_false_skips']} mixed)  "
                      f"coverage {r['coverage'] * 100:5.1f}% ({r['tp']}/{r['positives']})")
                if r["false_skips"] + r["mixed_false_skips"] == 0 and best is None:
                    best = (thr, r)
            if best is None:
                r = evaluate(det, samples, preds, target, 0.99, args.min_letters, args.min_words, False, not args.no_gate)
                print(f"    -> no threshold reaches zero false skips; offenders at 0.99:")
            else:
                print(f"    -> lowest threshold with ZERO false skips: {best[0]:.2f} (coverage {best[1]['coverage'] * 100:.1f}%)")
                r = best[1]
            for s, p in r["offenders"][: args.show_offenders]:
                print(f"       FALSE SKIP [{s['lang']}] {s['text'][:60]!r} -> {p.lang} {p.prob:.2f}")
    if args.holdout:
        frozen = dict(item.split("=") for item in args.freeze.split(","))
        hold = load_samples(args.holdout)
        print(f"\n##### HOLD-OUT ({args.holdout.name}, {len(hold)} samples) with thresholds frozen from the tuning set: {frozen}")
        for det in detectors:
            key = next((k for k in frozen if k.lower() in det.name.lower()), None)
            if key is None:
                continue
            thr = float(frozen[key])
            hold_preds = [det.predict(s["text"]) for s in hold]
            total_fs = 0
            print(f"\n=== {det.name} @ {thr}")
            for target in targets:
                a = evaluate(det, samples, results[det.name], target, thr, args.min_letters, args.min_words, False, not args.no_gate)
                b = evaluate(det, hold, hold_preds, target, thr, args.min_letters, args.min_words, False, not args.no_gate)
                total_fs += b["false_skips"] + b["mixed_false_skips"]
                print(f"  {target:3s} tuning: false skips {a['false_skips'] + a['mixed_false_skips']:>2}, coverage {a['coverage'] * 100:4.0f}% | "
                      f"hold-out: false skips {b['false_skips'] + b['mixed_false_skips']:>2}/{b['negatives'] + b['mixed']}, coverage {b['coverage'] * 100:4.0f}% ({b['tp']}/{b['positives']})")
                for s_, p_ in b["offenders"][: args.show_offenders]:
                    print(f"        FALSE SKIP [{s_['lang']}] {s_['text'][:60]!r} -> {p_.lang} {p_.prob:.2f}")
            print(f"  total hold-out false skips: {total_fs}")
    return results


if __name__ == "__main__":
    sys.exit(0 if main() is not None else 1)
