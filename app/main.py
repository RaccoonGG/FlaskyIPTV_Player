import logging
import sys
from logging.handlers import RotatingFileHandler

from . import startup   # first of ours: its clock starts the start-up timing
from . import APP_NAME, __version__
from . import config as cfgmod
from .dpi import configure_dpi_awareness


def setup_logging():
    cfgmod.APP_DIR.mkdir(parents=True, exist_ok=True)
    handlers = [RotatingFileHandler(cfgmod.LOG_PATH, maxBytes=1_000_000, backupCount=2, encoding="utf-8")]
    if sys.stderr is not None:  # the windowed .exe has no stderr
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    sys.excepthook = lambda *exc: logging.getLogger("app").critical("unhandled error", exc_info=exc)


def voice_selftest(wav_path: str):
    """Headless: loads the voice engine and transcribes a .wav (16 kHz mono). Result in voice_selftest.json.
    Used to check that the packaged .exe can load the built-in voice engine."""
    import json
    import time
    import traceback
    import wave

    out = {"version": __version__, "ok": False}
    try:
        from .voice import engine
        engine.activate()  # adds the local libraries installed from the built-in engine
        import numpy as np

        from .voice import capture, service  # noqa: F401  (everything must be importable)
        key = "turbo" if engine.model_ready("turbo") else "small"
        t = time.time()
        model, device = engine.load_model(key)
        out.update(model=key, device=device, load_s=round(time.time() - t, 1))
        with wave.open(wav_path) as w:
            audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        t = time.time()
        segs, info = model.transcribe(audio, beam_size=1, vad_filter=True, hotwords=service.HOTWORDS)
        out.update(text=" ".join(s.text.strip() for s in segs), language=info.language,
                   transcribe_s=round(time.time() - t, 1), ok=True)
    except Exception:
        out["error"] = traceback.format_exc()
    (cfgmod.APP_DIR / "voice_selftest.json").write_text(json.dumps(out, ensure_ascii=False, indent=1),
                                                        encoding="utf-8")


def _clean_voice_leftovers():
    """Delete the voice files that the previous session could not remove because it had loaded them (they were
    renamed to ``*.stale``). Runs first, before anything of the voice engine is loaded. Never raises."""
    try:
        from .voice import files as voice_files
        removed = voice_files.cleanup_stale(cfgmod.APP_DIR / "voice")
        if removed:
            logging.getLogger("app").info("removed %d leftover voice file(s) from an earlier session", removed)
    except Exception:
        logging.getLogger("app").debug("could not clean up the voice leftovers", exc_info=True)


def ai_selftest():
    """Headless: every AI provider given a made-up key must answer 'invalid key'
    (checks that the packaged .exe can use its libraries). Result in ai_selftest.json."""
    import json

    from . import ai
    out = {}
    for pid in ai.ORDER:
        if pid == "custom":
            continue
        p = ai.new_provider(pid)
        p.configure("made-up-key-for-testing-0000000000", "", "")
        try:
            p.translate("test", "es-ES")
            out[pid] = "unexpected success"
        except ai.AIError as e:
            out[pid] = f"ok: {e}"
        except Exception as e:
            out[pid] = f"FAILED: {type(e).__name__}: {e}"
    (cfgmod.APP_DIR / "ai_selftest.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    setup_logging()
    # Must run before the first window is created. The packaged build also
    # declares Per-Monitor V2 in its manifest; this covers source execution.
    configure_dpi_awareness()
    logging.getLogger("app").info("%s v%s starting", APP_NAME, __version__)
    startup.log_unpack()
    if "--ai-selftest" in sys.argv:
        ai_selftest()
        return
    if "--voice-selftest" in sys.argv:
        voice_selftest(sys.argv[sys.argv.index("--voice-selftest") + 1])
        return
    from .single_instance import SingleInstance
    guard = SingleInstance()
    # Right after an update the previous version may still be closing: wait for it instead of signalling it.
    if not guard.acquire(wait_seconds=15.0 if "--after-update" in sys.argv else 0.0):
        logging.getLogger("app").info("another instance is running; asked it to show its window")
        return
    try:
        _clean_voice_leftovers()
        from .webwindow import run
        code = run(cfgmod.load(), guard)      # the updater releases the guard before launching the new version
    finally:
        guard.release()
    if code:
        raise SystemExit(code)


if __name__ == "__main__":
    main()
