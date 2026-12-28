"""v1.2.16: requests after v1.2.15 (TASKS Phase U), from the user's app.log and screenshot.

U1  Turbo on the CPU: back to 2 threads; the encoder runs once per phrase (it ran twice); phrases that are rejected are
    logged with the reason; phrases that waited too long are skipped
U2  a model that was installed after being selected starts reliably (one retry for a file the antivirus still holds,
    start/stop decisions in app.log)
U3  the Install button says "Installing..." (and "Removing...") while it works
U4  ticking the NVIDIA GPU checkbox without the libraries offers to install them
U5  a note says what is required and what is optional
U6  the VRAM / RAM the models need, in the notes and on hover over the model's button
"""
import ast
import logging
import os
import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_engine_phase_a  # noqa: F401,E402  (installs the platform stubs the app modules need)
from test_v1_2_15 import FakeCapture, FakeModel, Rig, last_kw, load_service_module  # noqa: E402

from app import i18n  # noqa: E402
from app.voice import engine as veng  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------- U1: CPU threads (the encoder reuse moved to test_v1_2_17)
class CpuThreadsTests(unittest.TestCase):
    def test_two_threads_everywhere(self):
        self.assertEqual(veng.CPU_THREADS, 2)

    def test_model_needs_are_sane(self):
        self.assertEqual(set(veng.MODEL_NEEDS), set(veng.MODELS))
        for key, (vram, ram) in veng.MODEL_NEEDS.items():
            self.assertGreater(vram, 0, key)
            self.assertGreater(ram, 0, key)
        self.assertGreater(veng.MODEL_NEEDS["turbo"][0], veng.MODEL_NEEDS["small"][0])
        self.assertGreater(veng.MODEL_NEEDS["turbo"][1], veng.MODEL_NEEDS["small"][1])


# --------------------------------------------------------------------------- U1: why a phrase was dropped
class RejectReasonTests(unittest.TestCase):
    def setUp(self):
        self.service = load_service_module()

    def test_a_normal_phrase_is_kept(self):
        self.assertEqual(self.service.reject_reason("Какая жесть", "ru", 0.9), "")
        self.assertEqual(self.service.reject_reason("Do you like frogs?", "en", 0.61), "")
        self.assertEqual(self.service.reject_reason("胡鑼娃叫爺爺嗎", "zh", 0.5), "")

    def test_each_filter_has_its_own_reason(self):
        r = self.service.reject_reason
        self.assertEqual(r("", "en", 0.9), "no text")
        self.assertEqual(r(" . ", "en", 0.9), "no text")
        self.assertEqual(r("a", "en", 0.9), "no text")
        self.assertEqual(r("Thanks for watching!", "en", 0.9), "known Whisper hallucination")
        self.assertEqual(r("Субтитры сделал DimaTorzok", "ru", 0.9), "known Whisper hallucination")
        self.assertEqual(r("First blood!", "en", 0.9), "announcer / game sound")
        self.assertEqual(r("Hello there", "en", 0.49), "language confidence 0.49 is below 0.50")
        self.assertEqual(r("Hello there", "zh", 0.9), "the text is not written in 'zh'")

    def test_the_confidence_limit_is_exactly_half(self):
        self.assertEqual(self.service.reject_reason("Hello there", "en", 0.5), "")
        self.assertNotEqual(self.service.reject_reason("Hello there", "en", 0.4999), "")


class Seg:
    def __init__(self, text, no_speech=0.1, logprob=-0.3):
        self.text, self.no_speech_prob, self.avg_logprob = text, no_speech, logprob


class TranscribeTests(unittest.TestCase):
    def setUp(self):
        self.service = load_service_module()
        self.vs = self.service.VoiceService(lambda: {}, lambda *a: None, lambda s: None)

    def run_with(self, segments, language="en", probability=0.9):
        model = mock.Mock()
        model.transcribe.return_value = (iter(segments), types.SimpleNamespace(
            language=language, language_probability=probability))
        self.vs.model = model
        return self.vs._transcribe([0.0] * 16000)

    def test_a_confident_phrase(self):
        heard = self.run_with([Seg("Hello there.")])
        self.assertEqual((heard.text, heard.language, heard.reason), ("Hello there.", "en", ""))
        self.assertAlmostEqual(heard.probability, 0.9)

    def test_segments_are_joined(self):
        self.assertEqual(self.run_with([Seg("One."), Seg("Two.")]).text, "One. Two.")

    def test_a_script_mismatch_keeps_what_was_heard_for_the_log(self):
        heard = self.run_with([Seg("Hulu what")], language="zh", probability=0.72)
        self.assertEqual(heard.text, "")
        self.assertEqual(heard.reason, "the text is not written in 'zh'")
        self.assertEqual(heard.heard, "Hulu what")

    def test_segments_below_the_confidence_limits_say_so_with_the_numbers(self):
        heard = self.run_with([Seg("mumble", no_speech=0.85, logprob=-1.4)])
        self.assertEqual(heard.text, "")
        self.assertIn("every segment is below the confidence limits", heard.reason)
        self.assertIn("no_speech 0.85, logprob -1.40", heard.reason)
        self.assertEqual(heard.heard, "mumble")

    def test_silence_is_just_no_text(self):
        heard = self.run_with([], probability=0.4)
        self.assertEqual((heard.text, heard.reason, heard.heard), ("", "no text", ""))

    def test_no_model(self):
        self.vs.model = None
        self.assertEqual(self.vs._transcribe([0.0]).reason, "no model")

    def test_low_language_confidence(self):
        heard = self.run_with([Seg("Hello there")], probability=0.39)
        self.assertEqual(heard.reason, "language confidence 0.39 is below 0.50")


class StaleTests(unittest.TestCase):
    def setUp(self):
        self.service = load_service_module()

    def test_the_limit(self):
        self.assertEqual(self.service.MAX_QUEUE_AGE, 45.0)
        self.assertFalse(self.service.is_stale(100.0, 145.0))
        self.assertTrue(self.service.is_stale(100.0, 145.1))
        self.assertFalse(self.service.is_stale(100.0, 90.0))
        self.assertTrue(self.service.is_stale(100.0, 120.0, limit=10))


class WorkerTests(unittest.TestCase):
    """The real _worker loop with the audio and the transcription replaced."""

    def setUp(self):
        self.module = load_service_module()
        self.texts = []
        self.vs = self.module.VoiceService(lambda: {"voice_model": "turbo"}, lambda *a: self.texts.append(a),
                                           lambda s: None)
        self.vs.device = "cpu"
        self.transcribed = []
        patcher = mock.patch.object(self.vs, "_extract", lambda start, end: [0.0] * 16000)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_worker(self, segments, heard_for):
        def fake_transcribe(audio):
            self.transcribed.append(len(audio))
            return heard_for()
        patcher = mock.patch.object(self.vs, "_transcribe", fake_transcribe)
        patcher.start()
        self.addCleanup(patcher.stop)
        for seg in segments:
            self.vs._segments.put_nowait(seg)
        worker = threading.Thread(target=self.vs._worker, daemon=True)
        worker.start()
        deadline = time.monotonic() + 5
        while not self.vs._segments.empty() and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.15)
        self.vs._stop.set()
        worker.join(5)

    def test_a_phrase_that_waited_too_long_is_skipped_and_logged(self):
        old = self.module.Segment(time.monotonic() - 100, time.monotonic() - 98, [3])
        with self.assertLogs("app.voice.service", "INFO") as logs:
            self.run_worker([old], lambda: self.module.Heard("x", "en", 0.9, "", "x"))
        self.assertEqual(self.transcribed, [])
        self.assertEqual(self.texts, [])
        self.assertTrue(any("skipped a phrase that waited" in line and "turbo" in line and "cpu" in line
                            for line in logs.output), logs.output)

    def test_a_fresh_phrase_is_transcribed_and_delivered(self):
        fresh = self.module.Segment(time.monotonic() - 3, time.monotonic() - 1, [4])
        with self.assertLogs("app.voice.service", "INFO"):
            self.run_worker([fresh], lambda: self.module.Heard("Hello there", "en", 0.9, "", "Hello there"))
        self.assertEqual(self.texts, [("Hello there", "en", [4])])

    def test_a_rejected_phrase_is_logged_with_the_reason_and_what_was_heard(self):
        fresh = self.module.Segment(time.monotonic() - 3, time.monotonic() - 1, [])
        heard = self.module.Heard("", "zh", 0.72, "the text is not written in 'zh'", "Hulu what")
        with self.assertLogs("app.voice.service", "INFO") as logs:
            self.run_worker([fresh], lambda: heard)
        self.assertEqual(self.texts, [])
        self.assertTrue(any("voice (zh, 0.72) ignored - the text is not written in 'zh': Hulu what" in line
                            for line in logs.output), logs.output)

    def test_silence_does_not_fill_the_log(self):
        fresh = self.module.Segment(time.monotonic() - 3, time.monotonic() - 1, [])
        silence = self.module.Heard("", "en", 0.4, "no text", "")
        logger = logging.getLogger("app.voice.service")
        with mock.patch.object(logger, "info") as info:
            self.run_worker([fresh], lambda: silence)
        self.assertEqual([c for c in info.call_args_list if "ignored" in str(c)], [])


# --------------------------------------------------------------------------- U2: start reliably
class LoadRetryTests(unittest.TestCase):
    def setUp(self):
        self.module = load_service_module()
        FakeCapture.instances = []
        self.statuses = []
        for name in ("_worker", "_vad_loop"):
            patcher = mock.patch.object(self.module.VoiceService, name, lambda self: None)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(self.module, "ProcessAudioCapture", FakeCapture)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(self.module, "LOAD_RETRY_DELAY", 0.01)
        patcher.start()
        self.addCleanup(patcher.stop)
        fake_numpy = types.SimpleNamespace(zeros=lambda n, dtype=None: [0.0] * n, float32=float)
        patcher = mock.patch.dict(sys.modules, {"numpy": fake_numpy})
        patcher.start()
        self.addCleanup(patcher.stop)

    def service(self):
        return self.module.VoiceService(lambda: {"voice_model": "turbo", "voice_use_gpu": False}, lambda *a: None,
                                        self.statuses.append)

    def test_a_file_that_is_locked_for_a_moment_is_retried_once(self):
        service = self.service()
        loads = mock.Mock(side_effect=[OSError("Unable to open file 'model.bin'"), (FakeModel(), "cpu")])
        with mock.patch.object(self.module.engine, "load_model", loads), \
             self.assertLogs("app.voice.service", "WARNING") as logs:
            service.start()
            service._threads[0].join(5)
        self.assertEqual(loads.call_count, 2)
        self.assertIsNotNone(service.model)
        self.assertEqual(service.error, "")
        self.assertTrue(FakeCapture.instances[0].started)
        self.assertIn("trying once more", logs.output[0])
        service.stop()

    def test_two_failures_report_the_error_with_the_reason(self):
        service = self.service()
        loads = mock.Mock(side_effect=OSError("Unable to open file 'model.bin'"))
        with mock.patch.object(self.module.engine, "load_model", loads), \
             self.assertLogs("app.voice.service", "WARNING"):
            service.start()
            service._threads[0].join(5)
        self.assertEqual(loads.call_count, 2)                      # exactly one retry, not a loop
        self.assertEqual(self.statuses[-1], "error")
        self.assertIn("Unable to open file", service.error)
        self.assertEqual(FakeCapture.instances, [])
        service.stop()

    def test_a_stop_during_the_wait_ends_the_start_without_a_second_attempt(self):
        service = self.service()
        failed = threading.Event()

        def fail(key, use_gpu):
            failed.set()
            raise OSError("locked")
        loads = mock.Mock(side_effect=fail)
        with mock.patch.object(self.module, "LOAD_RETRY_DELAY", 30), \
             mock.patch.object(self.module.engine, "load_model", loads), \
             self.assertLogs("app.voice.service", "WARNING"):
            service.start()
            self.assertTrue(failed.wait(5))
            began = time.monotonic()
            service.stop(boot_timeout=5)
            self.assertLess(time.monotonic() - began, 3)
        self.assertEqual(loads.call_count, 1)
        self.assertIsNone(service.model)

    def test_a_first_try_that_works_is_not_retried(self):
        service = self.service()
        loads = mock.Mock(return_value=(FakeModel(), "cpu"))
        with mock.patch.object(self.module.engine, "load_model", loads):
            service.start()
            service._threads[0].join(5)
        self.assertEqual(loads.call_count, 1)
        service.stop()


class SupervisorLogTests(unittest.TestCase):
    def test_the_decisions_are_in_the_log(self):
        rig = Rig()
        with self.assertLogs("app.voice.supervisor", "INFO") as logs:
            rig.sync()
            rig.sync(restart=True)
            rig.enabled = False
            rig.sync()
            rig.enabled, rig.ready = True, False
            rig.sync()
            rig.ready = True
            rig.sync()
            rig.ready = False
            rig.sync(restart=True)
        text = "\n".join(logs.output)
        self.assertIn("voice: starting the service", text)
        self.assertIn("voice: stopping the service (restart)", text)
        self.assertIn("voice: stopping the service (turned off)", text)
        self.assertIn("voice: is on but not starting - a needed component is not installed", text)
        self.assertIn("voice: stopping the service (a needed component is missing)", text)
        self.assertEqual(text.count("voice: starting the service"), 3)


class InstallLogTests(unittest.TestCase):
    def test_finishing_a_step_and_removing_a_component_are_logged(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(veng, "MODELS_DIR", Path(tmp) / "models"), \
             mock.patch.object(veng, "is_frozen", return_value=True):
            (Path(tmp) / "models" / "small").mkdir(parents=True)
            with self.assertLogs("app.voice.engine", "INFO") as logs:
                veng._finish_step("model", [], "small")
                veng.remove_component("small")
        text = "\n".join(logs.output)
        self.assertIn("voice install: step 'model' finished (small)", text)
        self.assertIn("voice: removed small", text)


# --------------------------------------------------------------------------- U3-U6: the voice card


class RequirementsNoteTests(unittest.TestCase):
    def test_the_note_is_built_from_the_model_table_in_both_languages(self):
        needs = veng.MODEL_NEEDS
        values = dict(turbo_vram=f"{needs['turbo'][0]:g}", turbo_ram=f"{needs['turbo'][1]:g}",
                      small_vram=f"{needs['small'][0]:g}", small_ram=f"{needs['small'][1]:g}")
        en = i18n.STRINGS["en"]["voice_requirements"].format(**values)
        self.assertIn("Required: the Whisper engine and at least one model (Turbo or Small).", en)
        self.assertIn("Optional: the NVIDIA libraries, only for GPU acceleration.", en)
        self.assertIn("about 2 GB of free VRAM", en)
        self.assertIn("about 1.6 GB of RAM", en)
        self.assertIn("Small needs about 1 GB of VRAM or of RAM", en)
        es = i18n.STRINGS["es"]["voice_requirements"].format(**values)
        self.assertTrue(es.startswith("Obligatorio:"))
        self.assertIn("Opcional:", es)
        self.assertIn("2 GB de VRAM", es)


# --------------------------------------------------------------------------- the hover note itself
class WiringTests(unittest.TestCase):

    def test_new_strings_exist_in_both_languages(self):
        keys = ["voice_btn_installing", "voice_btn_removing", "voice_requirements", "voice_tag_engine",
                "voice_tag_cuda", "voice_tag_turbo", "voice_tag_small", "voice_gpu_needs_libs"]
        for key in keys:
            self.assertIn(key, i18n.STRINGS["en"], key)
            self.assertIn(key, i18n.STRINGS["es"], key)
        self.assertEqual(i18n.STRINGS["en"]["voice_btn_installing"], "Installing…")


if __name__ == "__main__":
    unittest.main()
