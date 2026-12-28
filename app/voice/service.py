"""Voice service: dota2.exe capture → voice detector (Silero VAD) → Whisper → text.

Everything spoken in the game's audio is transcribed (voice chat and also hero lines);
the Dota announcer and the phrases Whisper invents from noise or silence are discarded.
"""
import collections
import ctypes
import gc
import logging
import queue
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, NamedTuple

from . import engine
from .capture import SAMPLE_RATE, ProcessAudioCapture

log = logging.getLogger(__name__)

MAX_SEGMENT = 15.0  # s: longer phrases are cut
MIN_AVG_LOGPROB = -1.3  # a segment whose average log-probability is below this is not trusted. faster-whisper's own limit
#                         is -1.0, which threw away correct short phrases (-1.08 in the 1.2.16 log); see the retries below
LOAD_RETRY_DELAY = 3.0  # s: a model that was downloaded a moment ago can still be locked by the antivirus scan
MAX_QUEUE_AGE = 45.0  # s: a phrase that waited longer than this for the voice model is dropped - the interface is
#                         better off with timely lines than with a backlog that grows without end (slow CPU + Turbo)

HOTWORDS = ("Dota, Roshan, Aegis, carry, support, mid, top, bot, offlane, BKB, Blink, smoke, ward, sentry, "
            "gank, push, TP, buyback, Рошан, керри, мид, варды, смок, ганк, пуш, 肉山, 辅助, 中路, 插眼")

# Phrases Whisper "invents" from silence or noise (YouTube subtitles) and the Dota announcer
_HALLUCINATIONS = re.compile(
    r"(thanks? (you )?for watching|subtitles? by|amara\.org|like and subscribe|please subscribe|"
    r"субтитры|редактор субтитров|продолжение следует|спасибо за просмотр|подписывайтесь|"
    r"字幕|请不吝点赞|订阅|感谢观看|gracias por ver|suscr[ií]bete|sous-titres|untertitel)", re.I)
_ANNOUNCER = re.compile(
    r"^(first blood|double kill|triple kill|ultra kill|rampage|killing spree|dominating|mega kill|unstoppable|"
    r"wicked sick|monster kill|godlike|beyond godlike|holy shit|ownage|the battle begins|"
    r"(the )?(radiant|dire)( victory|'s .* (is|are) under attack)?|roshan has been (slain|killed)|"
    r"aegis (denied|stolen)|.*has (fallen|been destroyed))[.!]*$", re.I)


_SERBO_CROATIAN = r"[\u0400-\u04ffA-Za-z\u00c0-\u024f]"  # Cyrillic or Latin (with c, s, z, d with a mark)

_SCRIPTS = {  # expected alphabet according to the language Whisper detects
    "ru": r"[Ѐ-ӿ]", "uk": r"[Ѐ-ӿ]", "bg": r"[Ѐ-ӿ]", "kk": r"[Ѐ-ӿ]",
    "zh": r"[一-鿿]", "ja": r"[぀-ヿ一-鿿]", "ko": r"[가-힯]",
    "th": r"[฀-๿]", "ar": r"[؀-ۿ]", "fa": r"[؀-ۿ]", "el": r"[Ͱ-Ͽ]",
    "he": r"[֐-׿]",
    # Serbian is written in both alphabets (Whisper usually answers in Cyrillic for 'sr', in Latin for 'hr'/'bs');
    # Macedonian and Belarusian are Cyrillic
    "sr": _SERBO_CROATIAN, "hr": _SERBO_CROATIAN, "bs": _SERBO_CROATIAN,
    "mk": r"[\u0400-\u04ff]", "be": r"[\u0400-\u04ff]",
}

# Whisper spreads its guess over languages that are (almost) the same one: Serbian speech came back as 'sr' 0.41,
# 'hr' 0.45, 'bs' 0.43, each under the 0.50 limit although together they were close to certain (1.2.24 log).
# The probabilities of such a family are added up before the limit is applied.
_FAMILIES = (("sr", "hr", "bs"), ("no", "nn"), ("id", "ms"))


class Heard(NamedTuple):
    """What the voice model made of one phrase. ``text`` is empty when it is not worth translating, and ``reason``
    says why (it goes to app.log: a phrase that silently disappears cannot be diagnosed)."""
    text: str
    language: str
    probability: float
    reason: str
    heard: str  # what was recognised before it was rejected


def is_stale(segment_end: float, now: float, limit: float = MAX_QUEUE_AGE) -> bool:
    """Has a phrase waited so long for the voice model that translating it now would be pointless?"""
    return now - segment_end > limit


def merge_language(language: str, probability: float, all_probs) -> tuple[str, float]:
    """The language Whisper named and how sure it is, counting the near-identical languages of its family together
    (``all_probs``: faster-whisper's ``all_language_probs``, pairs of code and probability; None when it has none).
    Only a family member is lifted; a language outside every family keeps its own number. Never raises."""
    family = next((f for f in _FAMILIES if language in f), None)
    if family is None or not all_probs:
        return language, probability
    try:
        found = {str(code): float(value) for code, value in all_probs}
    except (TypeError, ValueError):
        return language, probability
    total = sum(max(0.0, found.get(code, 0.0)) for code in family if code != language) + max(0.0, probability)
    return language, min(1.0, total)


def reject_reason(text: str, language: str, probability: float) -> str:
    """Why a transcript is not worth translating ('' = keep it)."""
    if len(re.sub(r"[\W_]+", "", text)) < 2:
        return "no text"
    if _HALLUCINATIONS.search(text):
        return "known Whisper hallucination"
    if _ANNOUNCER.match(text):
        return "announcer / game sound"
    if probability < 0.5:
        return f"language confidence {probability:.2f} is below 0.50"
    if not script_matches(text, language):
        return f"the text is not written in '{language}'"
    return ""


def script_matches(text: str, lang: str) -> bool:
    """Discards incoherent outputs (e.g. 'Spanish' written in Cyrillic)."""
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return False
    pattern = _SCRIPTS.get(lang)
    if pattern:
        ok = sum(1 for ch in letters if re.match(pattern, ch))
    else:  # languages with a Latin alphabet
        ok = sum(1 for ch in letters if ch.isascii() or "À" <= ch <= "ɏ")
    return ok / len(letters) >= 0.6


@dataclass
class Segment:
    start: float
    end: float
    speakers: list[int] = field(default_factory=list)


class VoiceService:
    def _from_dota(self) -> bool:
        """False while a debug source (Discord, ...) is chosen: what it says is not written to the log file."""
        return str(self.get_cfg().get("voice_process") or "dota2.exe").lower() == "dota2.exe"

    def __init__(self, get_cfg: Callable[[], dict], on_text: Callable[[str, str, list[int]], None],
                 on_status: Callable[[str], None], on_ignored: Callable[[str, float, str, str], None] | None = None):
        self.get_cfg, self.on_text, self.on_status = get_cfg, on_text, on_status
        self.on_ignored = on_ignored  # (language, language probability, reason, what was heard) of a dropped phrase
        self._base_status = "stopped"  # the capture's state; "transcribing" is shown on top of it while a phrase is worked on
        self._audio: collections.deque = collections.deque()  # (t_inicio, t_fin, bytes)
        self._audio_lock = threading.Lock()
        self._segments: queue.Queue = queue.Queue(maxsize=20)
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._capture: ProcessAudioCapture | None = None
        self.model = None
        self.device = ""
        self.status = "stopped"
        self.error = ""  # why the last start failed (shown next to the "error" status)

    # ---------- ciclo de vida ----------
    def start(self):
        self._stop.clear()
        t = threading.Thread(target=self._boot, name="voice-boot", daemon=True)
        t.start()
        self._threads = [t]

    def stop(self, join_timeout: float = 3.0, boot_timeout: float = 45.0, wait_load: bool = True):
        """Stops the capture and the threads and releases the model. Blocks (call it off the GUI thread).

        A model that is still loading cannot be interrupted. With ``wait_load`` the boot thread gets ``boot_timeout``
        to finish (needed before its files are deleted); without it (a restart, where another service starts right
        away) stop() does not wait: when the load ends the boot thread sees the stop request, drops the model and
        never starts a capture."""
        self._stop.set()
        if self._capture:
            self._capture.stop()
        for t in list(self._threads):
            t.join((boot_timeout if wait_load else 0.0) if t.name == "voice-boot" else join_timeout)
        self.model = None  # frees the VRAM / RAM and the model files
        gc.collect()
        self._set_status("stopped")

    def _set_status(self, s: str):
        self.status = s
        try:
            self.on_status(s)
        except Exception:
            pass

    def _boot(self):
        cfg = self.get_cfg()
        key = cfg.get("voice_model", "turbo")
        self._set_status("loading")
        try:
            try:
                model, device = engine.load_model(key, use_gpu=bool(cfg.get("voice_use_gpu", True)))
            except Exception as first:
                if self._stop.is_set():
                    raise
                log.warning("could not load the voice model (%s: %s); trying once more in %.0f s",
                            type(first).__name__, first, LOAD_RETRY_DELAY)
                if self._stop.wait(LOAD_RETRY_DELAY):
                    return
                model, device = engine.load_model(key, use_gpu=bool(cfg.get("voice_use_gpu", True)))
            if self._stop.is_set():  # stopped while the model was loading (settings changed): drop it
                del model
                gc.collect()
                return
            self.model, self.device = model, device
            if device == "cuda":  # warm-up: the first transcription on the GPU takes longer. Not on the CPU: it
                import numpy as np  # would run a whole 30 s window through the encoder (tens of seconds, turbo)
                started = time.monotonic()
                list(self.model.transcribe(np.zeros(16000, dtype=np.float32), beam_size=1)[0])
                log.info("voice warm-up on the GPU took %.1f s", time.monotonic() - started)
        except Exception as ex:
            if self._stop.is_set():  # the user changed something while it was loading: not an error to report
                log.info("voice: loading the model was abandoned (%s: %s)", type(ex).__name__, ex)
                self.model = None
                return
            log.exception("could not load the voice model")
            self.error = f"{type(ex).__name__}: {ex}"[:300]
            self.model = None
            self._set_status("error")
            return
        self.error = ""
        if self._stop.is_set():
            self.model = None
            return
        self._capture = ProcessAudioCapture(cfg.get("voice_process") or "dota2.exe", self._on_audio,
                                            self._on_capture_state)
        self._capture.start()
        for target, name in ((self._worker, "voice-whisper"), (self._vad_loop, "voice-segmenter")):
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self._threads.append(t)
        if self._stop.is_set():  # stop() ran while the capture was being created and did not see it
            self._capture.stop()

    def _on_capture_state(self, s: str):
        self._base_status = {"capturing": "listening", "waiting": "waiting_dota"}.get(s, s)
        self._set_status(self._base_status)

    # ---------- audio ----------
    def _on_audio(self, chunk: bytes, t_end: float):
        dur = len(chunk) / 2 / SAMPLE_RATE
        with self._audio_lock:
            self._audio.append((t_end - dur, t_end, chunk))
            while self._audio and self._audio[0][1] < t_end - 40:  # 40 s are kept
                self._audio.popleft()

    def _extract(self, start: float, end: float):
        import numpy as np
        with self._audio_lock:
            parts = [(s, e, b) for s, e, b in self._audio if e > start and s < end]
        if not parts:
            return None
        out = []
        for s, e, b in parts:
            a = np.frombuffer(b, dtype=np.int16)
            i0 = max(0, int((start - s) * SAMPLE_RATE))
            i1 = min(len(a), int((end - s) * SAMPLE_RATE))
            if i1 > i0:
                out.append(a[i0:i1])
        return (np.concatenate(out).astype(np.float32) / 32768.0) if out else None

    # ---------- segmentation by voice detector ----------
    def _vad_loop(self):
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        opts = VadOptions(min_silence_duration_ms=600, speech_pad_ms=250, min_speech_duration_ms=300)
        consumed = time.monotonic()
        while not self._stop.wait(0.5):
            now = time.monotonic()
            start = max(consumed, now - MAX_SEGMENT - 2)
            audio = self._extract(start, now)
            if audio is None or len(audio) < SAMPLE_RATE:
                continue
            ts = get_speech_timestamps(audio, opts)
            for t in ts:
                s, e = start + t["start"] / SAMPLE_RATE, start + t["end"] / SAMPLE_RATE
                finished = e < now - 0.7
                too_long = (now - s) > MAX_SEGMENT
                if finished or too_long:
                    self._queue(Segment(s, e if finished else now))
                    consumed = e if finished else now
            if not ts:
                consumed = max(consumed, now - 1.0)

    def _queue(self, seg: Segment):
        if seg.end - seg.start < 0.4:
            return
        try:
            self._segments.put_nowait(seg)
        except queue.Full:
            log.warning("voice queue full; dropping a segment")

    # ---------- transcription ----------
    def _worker(self):
        try:  # low priority: the game comes first
            k32 = ctypes.windll.kernel32
            k32.SetThreadPriority(k32.GetCurrentThread(), -1)  # THREAD_PRIORITY_BELOW_NORMAL
        except Exception:
            pass
        while not self._stop.is_set():
            try:
                seg = self._segments.get(timeout=0.5)
            except queue.Empty:
                continue
            if is_stale(seg.end, time.monotonic()):
                log.info("voice: skipped a phrase that waited %.0f s for the %s model on the %s (too slow to keep up)",
                         time.monotonic() - seg.end, self.get_cfg().get("voice_model", "?"), self.device)
                continue
            time.sleep(max(0.0, seg.end - time.monotonic() + 0.05))  # so the audio of the end is already there
            audio = self._extract(seg.start, seg.end)
            if audio is None or len(audio) < SAMPLE_RATE * 0.3:
                continue
            try:
                began = time.monotonic()
                self._set_status("transcribing")
                try:
                    heard = self._transcribe(audio)
                finally:
                    if not self._stop.is_set():
                        self._set_status(self._base_status)
                text, lang = heard.text, heard.language
                spent = time.monotonic() - began
                if spent > 3.0:  # slower than a person speaks: the CPU is too slow for this model
                    log.info("voice: %.1f s of audio took %.1f s to transcribe on %s", len(audio) / SAMPLE_RATE,
                             spent, self.device)
            except Exception:
                log.exception("error transcribing voice")
                continue
            if text:
                if self._from_dota():
                    log.info("voice (%s, players %s): %s", lang, seg.speakers, text)
                else:  # somebody else's conversation (debug source): its words stay out of the log file
                    log.info("voice (%s): %d characters from another program", lang, len(text))
                self.on_text(text, lang, seg.speakers)
            elif heard.heard or heard.reason != "no text":
                log.info("voice (%s, %.2f) ignored - %s: %s", lang, heard.probability, heard.reason,
                         (heard.heard or "(nothing recognised)") if self._from_dota() else "(not logged)")
                if self.on_ignored:
                    try:
                        self.on_ignored(lang, heard.probability, heard.reason, heard.heard)
                    except Exception:
                        log.debug("on_ignored callback failed", exc_info=True)

    def _transcribe(self, audio) -> Heard:
        if self.model is None:
            return Heard("", "", 0.0, "no model", "")
        # temperature=0.0: ONE decoding pass. faster-whisper's default list [0.0, 0.2, ..., 1.0] retries a phrase whose
        # score is below the limit up to 5 more times with random sampling (5 hypotheses each); on a slow CPU that was
        # most of the time of a hard phrase, and the retries do not turn noise into text.
        segments, info = self.model.transcribe(
            audio, beam_size=1, vad_filter=True, condition_on_previous_text=False, temperature=0.0,
            hotwords=HOTWORDS, no_speech_threshold=0.6, log_prob_threshold=-1.0,
            compression_ratio_threshold=2.4)
        seen = list(segments)  # the decoding happens here, while the generator is consumed
        parts = [s.text.strip() for s in seen if s.no_speech_prob < 0.6 and s.avg_logprob > MIN_AVG_LOGPROB]
        text = " ".join(p for p in parts if p).strip()
        heard = " ".join(s.text.strip() for s in seen if s.text.strip())
        language, probability = merge_language(info.language, info.language_probability,
                                               getattr(info, "all_language_probs", None))
        reason = reject_reason(text, language, probability)
        if reason == "no text" and seen and not text:
            reason = "every segment is below the confidence limits (" + "; ".join(
                f"no_speech {s.no_speech_prob:.2f}, logprob {s.avg_logprob:.2f}" for s in seen[:3]) + ")"
        if reason:
            return Heard("", language, probability, reason, heard)
        return Heard(text, language, probability, "", text)
