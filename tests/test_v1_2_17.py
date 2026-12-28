"""v1.2.17: the voice regression report after v1.2.16 (TASKS Phase V), from the user's app.log.

V1  the hover note is gone, with all its code
V2  an app update no longer asks to reinstall the Whisper engine (it is identified by its content, not by the version)
V3  selecting a model that is not installed does not switch: it offers to install it
V4  the encoder really runs once per phrase (1.2.15/1.2.16 compared exact bytes and never hit), no sampling retries,
    a more tolerant confidence limit
V5  switching models does not wait for a model that is still loading
V6  the card shows what is happening: "transcribing", which model on which device, the last phrase / why it was ignored
"""
import ast
import logging
import os
import sys
import tempfile
import threading
import time
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_engine_phase_a  # noqa: F401,E402  (installs the platform stubs the app modules need)
from test_engine_phase_a import bare_engine  # noqa: E402
from test_v1_2_15 import FakeCapture, FakeModel, Rig, FakeService, last_kw, load_service_module  # noqa: E402

from app import core, i18n  # noqa: E402
from app.voice import engine as veng  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------- V4: the encoder runs once
class FasterWhisperLike:
    """The structure of faster-whisper 1.2.x that matters: transcribe() -> detect_language() -> encode(), then
    generate_segments() -> encode() again unless it is handed an encoder_output."""

    def __init__(self):
        self.encodes = 0
        self.used = []

    def encode(self, features):
        self.encodes += 1
        return f"encoded#{self.encodes}"

    def detect_language(self, features, language_detection_segments=1):
        for _ in range(language_detection_segments):
            self.encode(features)
        return "ru", 0.9, []

    def generate_segments(self, features, tokenizer, options, log_progress, encoder_output=None):
        if encoder_output is None:
            encoder_output = self.encode(features)
        self.used.append(encoder_output)
        return iter(["segment"])

    def transcribe(self, audio, language=None, segments_to_detect=1):
        if language is None:
            self.detect_language(audio, segments_to_detect)
        return self.generate_segments(audio, None, None, None, None), "info"


class EncoderReuseTests(unittest.TestCase):
    def test_without_the_reuse_the_window_is_encoded_twice(self):
        model = FasterWhisperLike()
        model.transcribe("audio")
        self.assertEqual(model.encodes, 2)                 # the behaviour that doubled every phrase

    def test_with_the_reuse_it_is_encoded_once_and_that_output_is_transcribed(self):
        model = FasterWhisperLike()
        veng.reuse_encoder_output(model)
        segments, info = model.transcribe("audio")
        self.assertEqual(model.encodes, 1)
        self.assertEqual(model.used, ["encoded#1"])        # the output of the language detection window
        self.assertEqual(list(segments), ["segment"])
        self.assertEqual(info, "info")

    def test_when_the_language_is_given_nothing_is_reused_and_nothing_leaks_from_the_last_call(self):
        model = FasterWhisperLike()
        veng.reuse_encoder_output(model)
        model.transcribe("one")                            # detects, encodes once
        model.transcribe("two", language="ru")             # no detection: must encode its own window
        self.assertEqual(model.encodes, 2)
        self.assertEqual(model.used, ["encoded#1", "encoded#2"])

    def test_only_the_first_window_of_the_detection_is_kept(self):
        model = FasterWhisperLike()
        veng.reuse_encoder_output(model)
        model.transcribe("audio", segments_to_detect=3)    # three windows encoded for the language
        self.assertEqual(model.used, ["encoded#1"])        # the transcription starts at the first window

    def test_an_encoder_output_that_is_passed_in_is_not_replaced(self):
        model = FasterWhisperLike()
        veng.reuse_encoder_output(model)
        model.detect_language("audio")
        list(model.generate_segments("audio", None, None, None, "mine"))
        self.assertEqual(model.used, ["mine"])
        list(model.generate_segments("audio", None, None, None, encoder_output="mine too"))
        self.assertEqual(model.used, ["mine", "mine too"])

    def test_the_remembered_output_is_used_once(self):
        model = FasterWhisperLike()
        veng.reuse_encoder_output(model)
        model.detect_language("audio")
        list(model.generate_segments("audio", None, None, None))
        list(model.generate_segments("audio", None, None, None))   # a later window of the same call: its own encode
        self.assertEqual(model.used, ["encoded#1", "encoded#2"])

    def test_a_failed_detection_leaves_nothing_behind(self):
        class Failing(FasterWhisperLike):
            def detect_language(self, features, language_detection_segments=1):
                self.encode(features)
                raise RuntimeError("out of memory")
        model = Failing()
        veng.reuse_encoder_output(model)
        with self.assertRaises(RuntimeError):
            model.detect_language("audio")
        list(model.generate_segments("audio", None, None, None))
        self.assertEqual(model.encodes, 2)
        self.assertEqual(model.used, ["encoded#2"])        # its own encode: the output of the failed call was dropped

    def test_an_output_left_behind_by_a_call_that_failed_after_the_detection_is_not_used_later(self):
        class FailsAfterDetection(FasterWhisperLike):
            def transcribe(self, audio, language=None, segments_to_detect=1, fail=False):
                if language is None:
                    self.detect_language(audio, segments_to_detect)
                if fail:
                    raise RuntimeError("the feature extraction failed")
                return self.generate_segments(audio, None, None, None, None), "info"
        model = FailsAfterDetection()
        veng.reuse_encoder_output(model)
        with self.assertRaises(RuntimeError):
            model.transcribe("one", fail=True)             # detected (output remembered), never decoded
        model.transcribe("two", language="ru")             # no detection: must encode ITS window
        self.assertEqual(model.used, ["encoded#2"])

    def test_an_encoder_call_outside_the_language_detection_is_never_remembered(self):
        model = FasterWhisperLike()
        veng.reuse_encoder_output(model)
        model.transcribe("a")                              # encoded#1, used by its own generate
        model.encode("stray")                              # encoded#2: not part of any detection
        list(model.generate_segments("b", None, None, None))
        self.assertEqual(model.used[-1], "encoded#3")      # its own encode, not the stray one

    def test_a_model_that_does_not_look_like_faster_whisper_is_refused(self):
        class Other:
            def encode(self, features):
                return features
        with self.assertRaises(AttributeError):
            veng.reuse_encoder_output(Other())

    def test_load_model_enables_it_and_survives_a_model_it_cannot_wrap(self):
        class Whisper(FasterWhisperLike):
            def __init__(self, path, device, compute_type, cpu_threads):
                super().__init__()

        class Plain:
            def __init__(self, path, device, compute_type, cpu_threads):
                pass
        with mock.patch.object(veng, "activate"), \
             mock.patch.dict(sys.modules, {"faster_whisper": types.SimpleNamespace(WhisperModel=Whisper)}):
            model, _device = veng.load_model("small", use_gpu=False)
        model.transcribe("audio")
        self.assertEqual(model.encodes, 1)
        with mock.patch.object(veng, "activate"), \
             mock.patch.dict(sys.modules, {"faster_whisper": types.SimpleNamespace(WhisperModel=Plain)}), \
             self.assertLogs("app.voice.engine", "WARNING") as logs:
            plain, _device = veng.load_model("small", use_gpu=False)
        self.assertIsInstance(plain, Plain)
        self.assertIn("could not enable the encoder reuse", logs.output[0])


def real_faster_whisper_available():
    try:
        import ctranslate2  # noqa: F401
        import faster_whisper  # noqa: F401
        import numpy  # noqa: F401
        import tokenizers  # noqa: F401
    except Exception:
        return False
    return True


@unittest.skipUnless(real_faster_whisper_available(), "faster-whisper 1.2.x is not installed here")
class RealFasterWhisperTests(unittest.TestCase):
    """The REAL faster-whisper transcribe() code on top of a fake CTranslate2 model, counting what it does. This is what
    showed that the exact-byte cache of 1.2.15/1.2.16 could never hit (the second window drops the last mel frame)."""

    @classmethod
    def setUpClass(cls):
        import ctranslate2
        import numpy as np
        import tokenizers
        from faster_whisper import transcribe as fwt
        from faster_whisper.tokenizer import _LANGUAGE_CODES
        from tokenizers import models, pre_tokenizers
        cls.np, cls.fwt, cls.ct2 = np, fwt, ctranslate2
        special = ["<|endoftext|>", "<|startoftranscript|>"] + [f"<|{c}|>" for c in _LANGUAGE_CODES] + [
            "<|translate|>", "<|transcribe|>", "<|startoflm|>", "<|startofprev|>", "<|nospeech|>", "<|notimestamps|>"]
        cls.vocab = {}
        for tok in ["hello", "world"] + special + [f"<|{i * 0.02:.2f}|>" for i in range(1501)]:
            cls.vocab[tok] = len(cls.vocab)
        cls.tokenizer = tokenizers.Tokenizer(models.WordLevel(cls.vocab, unk_token="hello"))
        cls.tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()

    def make(self, score=-0.3):
        test = self

        class Result:
            def __init__(self, score):
                self.sequences_ids = [[test.vocab["hello"], test.vocab["world"]]]
                self.scores, self.no_speech_prob, self.sequences = [score], 0.1, [["x"]]

        class FakeCT2:
            is_multilingual, device, device_index = True, "cpu", [0]

            def __init__(inner):
                inner.encodes, inner.detects, inner.generates = 0, 0, []

            def encode(inner, storage, to_cpu=False):
                inner.encodes += 1
                return test.ct2.StorageView.from_array(test.np.zeros((1, 1500, 4), dtype=test.np.float32))

            def detect_language(inner, enc):
                inner.detects += 1
                return [[("<|en|>", 0.9), ("<|ru|>", 0.05)]]

            def generate(inner, enc, prompts, **kw):
                inner.generates.append(kw.get("sampling_temperature", 0.0))
                return [Result(score)]
        fwt = self.fwt
        m = fwt.WhisperModel.__new__(fwt.WhisperModel)
        m.logger, m.model, m.hf_tokenizer, m.feat_kwargs = logging.getLogger("fw-test"), FakeCT2(), self.tokenizer, {}
        m.feature_extractor = fwt.FeatureExtractor()
        m.input_stride = 2
        m.num_samples_per_token = m.feature_extractor.hop_length * m.input_stride
        m.frames_per_second = m.feature_extractor.sampling_rate // m.feature_extractor.hop_length
        m.tokens_per_second = m.feature_extractor.sampling_rate // m.num_samples_per_token
        m.time_precision, m.max_length = 0.02, 448
        return m

    def run_it(self, model, **extra):
        audio = (self.np.random.RandomState(0).randn(int(16000 * 1.7)) * 0.1).astype(self.np.float32)
        options = dict(beam_size=1, vad_filter=False, condition_on_previous_text=False, hotwords="Dota",
                       no_speech_threshold=0.6, log_prob_threshold=-1.0, compression_ratio_threshold=2.4)
        options.update(extra)
        segments, info = model.transcribe(audio, **options)
        return list(segments), info

    def test_plain_faster_whisper_encodes_every_phrase_twice(self):
        model = self.make()
        self.run_it(model)
        self.assertEqual((model.model.encodes, model.model.detects), (2, 1))

    def test_with_the_reuse_it_encodes_once_and_the_result_is_the_same(self):
        plain, reused = self.make(), self.make()
        veng.reuse_encoder_output(reused)
        plain_segments, plain_info = self.run_it(plain)
        segments, info = self.run_it(reused)
        self.assertEqual((reused.model.encodes, reused.model.detects), (1, 1))
        self.assertEqual([s.text for s in segments], [s.text for s in plain_segments])
        self.assertEqual((info.language, info.language_probability), (plain_info.language,
                                                                      plain_info.language_probability))

    def test_with_the_language_given_there_is_no_detection_and_one_encode(self):
        model = self.make()
        veng.reuse_encoder_output(model)
        self.run_it(model, language="ru")
        self.assertEqual((model.model.encodes, model.model.detects), (1, 0))

    def test_consecutive_phrases_do_not_share_encoder_output(self):
        model = self.make()
        veng.reuse_encoder_output(model)
        self.run_it(model)
        self.run_it(model)
        self.assertEqual(model.model.encodes, 2)

    def test_a_low_confidence_phrase_is_decoded_up_to_six_times_by_default_but_once_with_temperature_zero(self):
        default = self.make(score=-2.0)
        self.run_it(default)
        self.assertEqual(default.model.generates, [0.0, 0.2, 0.4, 0.6, 0.8, 1.0])   # the retries that cost seconds
        once = self.make(score=-2.0)
        self.run_it(once, temperature=0.0)
        self.assertEqual(once.model.generates, [0.0])


# --------------------------------------------------------------------------- V2: the engine is identified by content
class RuntimeIdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.lib = self.base / "voice" / "lib"
        for name, value in (("VOICE_DIR", self.base / "voice"), ("LIB_DIR", self.lib),
                            ("CUDA_DIR", self.base / "voice" / "cuda"), ("MODELS_DIR", self.base / "voice" / "models"),
                            ("DOWNLOADS", self.base / "voice" / "downloads")):
            patcher = mock.patch.object(veng, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(veng, "is_frozen", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        veng._RUNTIME_IDS.clear()
        self.addCleanup(veng._RUNTIME_IDS.clear)
        self.archive = self.base / "engine.zip"
        self.sidecar = self.base / "engine.zip.sha256"
        self.bundled = mock.patch.object(veng, "_bundled_engine_paths", return_value=(self.archive, self.sidecar))
        self.bundled.start()
        self.addCleanup(self.bundled.stop)
        self.write_zip({"ctranslate2/ct2.dll": b"dll-bytes", "faster_whisper/__init__.py": b"# fw"})

    def write_zip(self, members, compression=zipfile.ZIP_DEFLATED, date=(2026, 1, 1, 0, 0, 0)):
        with zipfile.ZipFile(self.archive, "w", compression) as z:
            for name, data in members.items():
                info = zipfile.ZipInfo(name, date_time=date)
                info.compress_type = compression
                z.writestr(info, data)
        veng._RUNTIME_IDS.clear()

    def install_files(self, members=None, marker=None):
        for name, data in (members or {"ctranslate2/ct2.dll": b"dll-bytes", "faster_whisper/__init__.py": b"# fw"}).items():
            target = self.lib / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if marker is not None:
            (self.lib / ".complete").write_text(marker)

    # ----- the id
    def test_the_id_depends_on_the_content_only(self):
        first = veng.runtime_id(self.archive)
        self.assertTrue(first.startswith("rt1-"))
        self.write_zip({"ctranslate2/ct2.dll": b"dll-bytes", "faster_whisper/__init__.py": b"# fw"},
                       compression=zipfile.ZIP_STORED, date=(2027, 5, 6, 7, 8, 10))   # another build of the same runtime
        self.assertEqual(veng.runtime_id(self.archive), first)
        self.write_zip({"faster_whisper/__init__.py": b"# fw", "ctranslate2/ct2.dll": b"dll-bytes"})   # other order
        self.assertEqual(veng.runtime_id(self.archive), first)
        self.write_zip({"ctranslate2/ct2.dll": b"CHANGED", "faster_whisper/__init__.py": b"# fw"})
        self.assertNotEqual(veng.runtime_id(self.archive), first)
        self.write_zip({"ctranslate2/ct2.dll": b"dll-bytes", "faster_whisper/__init__.py": b"# fw",
                        "extra.py": b"x"})
        self.assertNotEqual(veng.runtime_id(self.archive), first)

    def test_directory_entries_do_not_count(self):
        first = veng.runtime_id(self.archive)
        with zipfile.ZipFile(self.archive, "a") as z:
            z.writestr("ctranslate2/", b"")
        veng._RUNTIME_IDS.clear()
        self.assertEqual(veng.runtime_id(self.archive), first)

    def test_no_archive_or_a_broken_one_has_no_id(self):
        self.assertIsNone(veng.runtime_id(self.base / "missing.zip"))
        broken = self.base / "broken.zip"
        broken.write_bytes(b"not a zip")
        self.assertIsNone(veng.runtime_id(broken))
        with mock.patch.object(veng, "_bundled_engine_paths", return_value=None):
            self.assertIsNone(veng.runtime_id())

    def test_the_id_is_computed_once_per_archive(self):
        with mock.patch.object(veng.zipfile, "ZipFile", wraps=veng.zipfile.ZipFile) as opened:
            veng.runtime_id(self.archive)
            veng.runtime_id(self.archive)
        self.assertEqual(opened.call_count, 1)

    # ----- lib_ready
    def test_an_engine_with_the_runtime_id_is_ready_whatever_the_program_version(self):
        self.install_files(marker=veng.runtime_id(self.archive))
        self.assertTrue(veng.lib_ready())
        with mock.patch.object(veng, "__version__", "9.9.9"):          # the program was updated
            self.assertTrue(veng.lib_ready())

    def test_an_engine_of_another_runtime_is_not_ready(self):
        self.install_files(marker="rt1-" + "0" * 32)
        self.assertFalse(veng.lib_ready())

    def test_no_marker_means_not_installed(self):
        self.install_files()
        self.assertFalse(veng.lib_ready())

    def test_an_engine_installed_by_an_older_version_is_accepted_when_its_files_match(self):
        """The user's report: every app update asked for a reinstall because the marker held the version."""
        self.install_files(marker="1.2.15")
        self.assertTrue(veng.lib_ready())
        self.assertEqual((self.lib / ".complete").read_text(), veng.runtime_id(self.archive))   # remembered
        with mock.patch.object(veng, "__version__", "1.2.18"):
            self.assertTrue(veng.lib_ready())

    def test_an_old_marker_with_a_missing_or_changed_file_is_not_accepted(self):
        self.install_files(marker="1.2.15")
        (self.lib / "faster_whisper" / "__init__.py").write_bytes(b"# changed size!")
        self.assertFalse(veng.lib_ready())
        (self.lib / "faster_whisper" / "__init__.py").unlink()
        self.assertFalse(veng.lib_ready())
        self.assertEqual((self.lib / ".complete").read_text(), "1.2.15")      # not rewritten

    def test_without_a_bundled_runtime_the_old_rule_applies(self):
        self.install_files(marker=veng.__version__)
        with mock.patch.object(veng, "_bundled_engine_paths", return_value=None):
            self.assertTrue(veng.lib_ready())
            (self.lib / ".complete").write_text("0.0.1")
            self.assertFalse(veng.lib_ready())

    def test_installing_writes_the_runtime_id_and_survives_an_update(self):
        item = veng.Item("engine", str(self.archive), self.base / "voice" / "downloads" / "engine.zip",
                         self.archive.stat().st_size)
        veng.install("small", lambda *a: None, threading.Event(), use_gpu=False, steps=[("engine", [item])])
        self.assertEqual((self.lib / ".complete").read_text(), veng.runtime_id(self.archive))
        self.assertTrue(veng.component_ready("engine"))
        with mock.patch.object(veng, "__version__", "2.0.0"):
            self.assertTrue(veng.component_ready("engine"))
            self.assertEqual(veng.missing_components("small", use_gpu=False), ["small"])   # only the model is missing

    def test_a_changed_runtime_asks_for_a_reinstall(self):
        self.install_files(marker=veng.runtime_id(self.archive))
        self.write_zip({"ctranslate2/ct2.dll": b"NEW BUILD", "faster_whisper/__init__.py": b"# fw"})
        self.assertFalse(veng.lib_ready())


# --------------------------------------------------------------------------- V4 / V5 / V6: the service
class ServiceBase(unittest.TestCase):
    def setUp(self):
        self.module = load_service_module()
        self.real_worker_function = self.module.VoiceService._worker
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

    def service(self, **kw):
        return self.module.VoiceService(lambda: {"voice_model": "turbo", "voice_use_gpu": False}, lambda *a: None,
                                        self.statuses.append, **kw)


class Seg:
    def __init__(self, text, no_speech=0.1, logprob=-0.3):
        self.text, self.no_speech_prob, self.avg_logprob = text, no_speech, logprob


class TranscribeSettingsTests(ServiceBase):
    def run_with(self, segments, language="en", probability=0.9):
        vs = self.service()
        model = mock.Mock()
        model.transcribe.return_value = (iter(segments), types.SimpleNamespace(
            language=language, language_probability=probability))
        vs.model = model
        return vs._transcribe([0.0] * 16000), model

    def test_it_decodes_once_without_sampling_retries(self):
        _heard, model = self.run_with([Seg("Hello there.")])
        kwargs = model.transcribe.call_args.kwargs
        self.assertEqual(kwargs["temperature"], 0.0)
        self.assertEqual((kwargs["beam_size"], kwargs["vad_filter"], kwargs["condition_on_previous_text"]),
                         (1, True, False))
        self.assertEqual(kwargs["hotwords"], self.module.HOTWORDS)

    def test_the_confidence_limit_is_more_tolerant_than_faster_whispers_own(self):
        self.assertEqual(self.module.MIN_AVG_LOGPROB, -1.3)
        heard, _ = self.run_with([Seg("Это какая жизнь!", logprob=-1.08)], language="ru", probability=0.94)
        self.assertEqual((heard.text, heard.reason), ("Это какая жизнь!", ""))      # the phrase of the 1.2.16 log
        heard, _ = self.run_with([Seg("mumble", logprob=-1.29)])
        self.assertEqual(heard.text, "mumble")
        heard, _ = self.run_with([Seg("mumble", logprob=-1.30)])                     # strictly better than the limit
        self.assertEqual(heard.text, "")
        self.assertIn("logprob -1.30", heard.reason)
        heard, _ = self.run_with([Seg("mumble", no_speech=0.7, logprob=-0.2)])
        self.assertEqual(heard.text, "")


class StopWhileLoadingTests(ServiceBase):
    def test_a_restart_does_not_wait_for_a_model_that_is_still_loading(self):
        service = self.service()
        started, release = threading.Event(), threading.Event()
        model = FakeModel()

        def slow_load(key, use_gpu):
            started.set()
            release.wait(5)
            return model, "cpu"
        with mock.patch.object(self.module.engine, "load_model", side_effect=slow_load):
            service.start()
            self.assertTrue(started.wait(5))
            began = time.monotonic()
            service.stop(wait_load=False)
            self.assertLess(time.monotonic() - began, 1.0)            # does not wait for the load
            release.set()
            service._threads[0].join(5)
        self.assertIsNone(service.model)                              # the late model is dropped by the boot thread
        self.assertEqual(FakeCapture.instances, [])                   # and no capture is ever started
        self.assertNotIn("error", self.statuses)

    def test_waiting_for_the_load_is_still_the_default(self):
        service = self.service()
        started, release = threading.Event(), threading.Event()

        def slow_load(key, use_gpu):
            started.set()
            release.wait(5)
            return FakeModel(), "cpu"
        with mock.patch.object(self.module.engine, "load_model", side_effect=slow_load):
            service.start()
            self.assertTrue(started.wait(5))
            stopper = threading.Thread(target=lambda: service.stop(boot_timeout=5))
            stopper.start()
            time.sleep(0.1)
            self.assertTrue(stopper.is_alive())
            release.set()
            stopper.join(5)
        self.assertFalse(stopper.is_alive())

    def test_a_load_that_fails_after_the_stop_is_not_reported_as_an_error(self):
        service = self.service()
        started, release = threading.Event(), threading.Event()

        def failing_load(key, use_gpu):
            started.set()
            release.wait(5)
            raise OSError("model.bin vanished")
        with mock.patch.object(self.module.engine, "load_model", side_effect=failing_load), \
             self.assertLogs("app.voice.service", "INFO") as logs:
            service.start()
            self.assertTrue(started.wait(5))
            service.stop(wait_load=False)
            release.set()
            service._threads[0].join(5)
        self.assertNotIn("error", self.statuses)
        self.assertEqual(service.error, "")
        self.assertTrue(any("loading the model was abandoned" in line for line in logs.output), logs.output)

    def test_a_stop_that_happens_while_the_capture_is_created_stops_that_capture(self):
        service = self.service()

        class RacingCapture(FakeCapture):
            def start(inner):
                inner.started = True
                service._stop.set()                                   # stop() ran just now and did not see us
        with mock.patch.object(self.module, "ProcessAudioCapture", RacingCapture), \
             mock.patch.object(self.module.engine, "load_model", return_value=(FakeModel(), "cpu")):
            service.start()
            service._threads[0].join(5)
        self.assertTrue(FakeCapture.instances[0].started)
        self.assertTrue(FakeCapture.instances[0].stopped)


class WorkerStatusTests(ServiceBase):
    """The real _worker loop: "transcribing" while a phrase is worked on, then back to what the capture says."""

    def setUp(self):
        super().setUp()
        self.vs = self.service()
        self.vs.device = "cpu"
        patcher = mock.patch.object(self.vs, "_extract", lambda start, end: [0.0] * 16000)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_worker(self, heard_for):
        patcher = mock.patch.object(self.vs, "_transcribe", heard_for)
        patcher.start()
        self.addCleanup(patcher.stop)
        # the class-level patch of _worker is for start(); here the real loop is wanted
        worker = threading.Thread(target=self.real_worker_function, args=(self.vs,), daemon=True)
        self.vs._segments.put_nowait(self.module.Segment(time.monotonic() - 3, time.monotonic() - 1, [2]))
        worker.start()
        deadline = time.monotonic() + 5
        while not self.vs._segments.empty() and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.2)
        self.vs._stop.set()
        worker.join(5)

    def test_it_shows_transcribing_and_goes_back_to_the_capture_state(self):
        self.vs._on_capture_state("capturing")
        self.assertEqual((self.vs._base_status, self.vs.status), ("listening", "listening"))
        seen = []
        patcher = mock.patch.object(self.vs, "_set_status", side_effect=lambda s: seen.append(s))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.run_worker(lambda audio: self.module.Heard("Hello", "en", 0.9, "", "Hello"))
        self.assertEqual(seen[:2], ["transcribing", "listening"])

    def test_the_capture_state_is_remembered_while_transcribing(self):
        self.vs._on_capture_state("waiting")                       # Dota closed
        self.assertEqual(self.vs._base_status, "waiting_dota")
        seen = []
        patcher = mock.patch.object(self.vs, "_set_status", side_effect=lambda s: seen.append(s))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.run_worker(lambda audio: self.module.Heard("", "en", 0.4, "no text", ""))
        self.assertEqual(seen[:2], ["transcribing", "waiting_dota"])

    def test_after_a_stop_the_status_is_not_restored(self):
        self.vs._on_capture_state("capturing")
        seen = []
        patcher = mock.patch.object(self.vs, "_set_status", side_effect=lambda s: seen.append(s))
        patcher.start()
        self.addCleanup(patcher.stop)

        def stopping(audio):
            self.vs._stop.set()
            return self.module.Heard("", "en", 0.4, "no text", "")
        self.run_worker(stopping)
        self.assertEqual(seen, ["transcribing"])

    def test_an_exception_while_transcribing_still_restores_the_status(self):
        self.vs._on_capture_state("capturing")
        seen = []
        patcher = mock.patch.object(self.vs, "_set_status", side_effect=lambda s: seen.append(s))
        patcher.start()
        self.addCleanup(patcher.stop)

        def failing(audio):
            raise RuntimeError("decoder crashed")
        with self.assertLogs("app.voice.service", "ERROR"):
            self.run_worker(failing)
        self.assertEqual(seen[:2], ["transcribing", "listening"])

    def test_ignored_phrases_are_reported_and_a_failing_callback_does_not_stop_the_worker(self):
        got = []

        def callback(*args):
            got.append(args)
            raise RuntimeError("interface closed")
        self.vs.on_ignored = callback
        heard = self.module.Heard("", "zh", 0.72, "the text is not written in 'zh'", "Hulu what")
        with self.assertLogs("app.voice.service", "INFO"):
            self.run_worker(lambda audio: heard)
        self.assertEqual(got, [("zh", 0.72, "the text is not written in 'zh'", "Hulu what")])

    def test_capture_states_are_translated(self):
        for raw, expected in (("capturing", "listening"), ("waiting", "waiting_dota"), ("error", "error"),
                              ("stopped", "stopped")):
            self.vs._on_capture_state(raw)
            self.assertEqual(self.vs._base_status, expected)


# --------------------------------------------------------------------------- V5: the supervisor does not wait for a load
class RecService(FakeService):
    def stop(self, wait_load=True):
        self.log.append(("wait_load", wait_load))
        super().stop(wait_load)


class RecRig(Rig):
    def make(self, on_status):
        service = RecService(f"s{len(self.services) + 1}", self.log, on_status, self.stop_delay)
        service.timeline = self.timeline
        self.services.append(service)
        return service


class SupervisorWaitLoadTests(unittest.TestCase):
    def waits(self, rig):
        return [value for what, value in rig.log if what == "wait_load"]

    def test_a_restart_does_not_wait_for_a_loading_model_but_turning_off_and_a_missing_component_do(self):
        rig = RecRig()
        rig.sync()
        rig.sync(restart=True)
        self.assertEqual(self.waits(rig), [False])
        rig.enabled = False
        rig.sync()
        self.assertEqual(self.waits(rig), [False, True])               # the files must really be free
        rig.enabled = True
        rig.sync()
        rig.ready = False
        rig.sync(restart=True)
        self.assertEqual(self.waits(rig), [False, True, True])         # a component was removed
        rig.ready = True
        rig.sync()
        rig.sup.shutdown()
        self.assertEqual(self.waits(rig), [False, True, True, True])

    def test_a_restart_during_a_slow_load_is_quick_and_the_stop_for_removal_is_not(self):
        class SlowLoading(FakeService):
            def stop(self, wait_load=True):
                self.log.append(("stop-begin", self.name))
                if wait_load:
                    time.sleep(0.4)                                    # the model is still loading
                self.log.append(("stop-end", self.name))

        class SlowRig(Rig):
            def make(self, on_status):
                service = SlowLoading(f"s{len(self.services) + 1}", self.log, on_status)
                self.services.append(service)
                return service

        rig = SlowRig()
        rig.sync()
        began = time.monotonic()
        rig.sync(restart=True)
        self.assertLess(time.monotonic() - began, 0.3)
        self.assertEqual(len(rig.services), 2)
        rig.enabled = False
        began = time.monotonic()
        rig.sync()
        self.assertGreaterEqual(time.monotonic() - began, 0.35)


# --------------------------------------------------------------------------- V6: what the Engine tells the interface
class EngineVoiceInfoTests(unittest.TestCase):
    def setUp(self):
        self.engine = bare_engine({"voice_enabled": True, "voice_model": "turbo", "voice_use_gpu": False})
        self.engine.voice_ready = lambda: True
        self.engine._make_voice_service = lambda on_status: FakeService("s1", [], on_status)
        self.engine._init_voice()
        self.addCleanup(self.engine._voice_sup.shutdown)

    def events(self):
        out = []
        while not self.engine.events.empty():
            out.append(self.engine.events.get_nowait())
        return out

    def test_voice_info_is_the_selected_model_on_the_configured_device_until_the_service_knows(self):
        with mock.patch.object(veng, "device_for", return_value="cpu") as device_for:
            self.assertEqual(self.engine.voice_info(), ("turbo", "cpu"))
        device_for.assert_called_once_with("turbo", False)
        self.engine.sync_voice()
        self.engine.wait_voice_idle(5)
        self.engine.voice.device = "cuda"
        self.assertEqual(self.engine.voice_info(), ("turbo", "cuda"))

    def test_a_heard_phrase_is_remembered_and_the_interface_is_told(self):
        self.engine._is_ignored = lambda key: True                   # stop after the part that is under test
        self.engine.on_voice_text("Какая жесть", "ru", [])
        self.assertEqual(self.engine.voice_last, ("heard", "ru", "Какая жесть", ""))
        self.assertIn(("voice_status", "stopped"), self.events())

    def test_an_ignored_phrase_is_remembered_with_the_reason(self):
        self.engine._on_voice_ignored("zh", 0.72, "the text is not written in 'zh'", "Hulu what")
        self.assertEqual(self.engine.voice_last, ("ignored", "zh", "Hulu what", "the text is not written in 'zh'"))
        self.assertIn(("voice_status", "stopped"), self.events())

    def test_the_last_phrase_is_forgotten_when_a_new_service_loads_or_voice_stops(self):
        for status in ("loading", "stopped", "unavailable"):
            self.engine.voice_last = ("heard", "en", "hi", "")
            self.engine._on_voice_status(status)
            self.assertIsNone(self.engine.voice_last, status)
        for status in ("listening", "transcribing", "waiting_dota", "error"):
            self.engine.voice_last = ("heard", "en", "hi", "")
            self.engine._on_voice_status(status)
            self.assertIsNotNone(self.engine.voice_last, status)

    def test_the_real_factory_hands_the_ignored_callback_to_the_service(self):
        module = load_service_module()
        engine = bare_engine({"voice_model": "small"})
        with mock.patch.object(module, "VoiceService") as service_class:
            core.Engine._make_voice_service(engine, lambda s: None)
        self.assertEqual(service_class.call_args.kwargs["on_ignored"], engine._on_voice_ignored)


# --------------------------------------------------------------------------- V3: a model that is not installed is not selected


# --------------------------------------------------------------------------- V6: the status line


# --------------------------------------------------------------------------- V1: no trace of the hover note
class NoHoverNoteTests(unittest.TestCase):

    def test_no_source_file_mentions_it(self):
        for path in list((ROOT / "app").rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("tooltip", text.lower(), str(path))

    def test_the_readmes_do_not_promise_a_hover_note(self):
        for name in ("README.md", "README.es.md"):
            text = (ROOT / name).read_text(encoding="utf-8").lower()
            self.assertNotIn("hover", text, name)
            self.assertNotIn("pasa el ratón", text, name)


    def test_the_new_strings_exist_in_both_languages(self):
        for key in ("voice_st_transcribing", "voice_device_cpu", "voice_device_cuda", "voice_last_heard",
                    "voice_last_ignored", "voice_model_not_installed"):
            self.assertIn(key, i18n.STRINGS["en"], key)
            self.assertIn(key, i18n.STRINGS["es"], key)


if __name__ == "__main__":
    unittest.main()
