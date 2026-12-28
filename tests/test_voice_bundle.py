import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import app
from app import config
from app.voice import engine


class VoiceBundleTests(unittest.TestCase):
    def test_gpu_preference_is_independent_of_whisper_model(self):
        with patch.object(engine, "nvidia_available", return_value=True):
            self.assertEqual(engine.device_for("small", use_gpu=True), "cuda")
            self.assertEqual(engine.device_for("turbo", use_gpu=False), "cpu")
        with patch.object(engine, "nvidia_available", return_value=False):
            self.assertEqual(engine.device_for("turbo", use_gpu=True), "cpu")

    def test_plan_includes_nvidia_wheels_only_when_gpu_is_selected_and_available(self):
        fake_wheel = lambda name, version: engine.Item(name, "https://example.invalid/pkg.whl",
                                                        Path("pkg.whl"), 123)
        with patch.object(engine, "lib_ready", return_value=True), \
             patch.object(engine, "model_ready", return_value=True), \
             patch.object(engine, "cuda_ready", return_value=False), \
             patch.object(engine, "nvidia_available", return_value=True), \
             patch.object(engine, "_pypi_wheel", side_effect=fake_wheel) as wheel:
            steps = engine.plan("small", use_gpu=True)
            self.assertEqual([name for name, _items in steps], ["cuda"])
            self.assertEqual(wheel.call_count, len(engine.CUDA_WHEELS))
            wheel.reset_mock()
            self.assertEqual(engine.plan("small", use_gpu=False), [])
            wheel.assert_not_called()

    def test_preflighted_plan_is_reused_by_install(self):
        with tempfile.TemporaryDirectory() as directory:
            downloads = Path(directory) / "downloads"
            with patch.object(engine, "DOWNLOADS", downloads), \
                 patch.object(engine, "plan", side_effect=AssertionError("preflight should be reused")):
                engine.install("small", lambda *_args: None, engine.threading.Event(),
                               use_gpu=False, steps=[])
            self.assertFalse(downloads.exists())

    def test_legacy_voice_device_setting_is_migrated_without_behavior_change(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            config_path = base / "config.json"
            config_path.write_text(json.dumps({"voice_model": "small"}), encoding="utf-8")
            with patch.object(config, "APP_DIR", base), patch.object(config, "CONFIG_PATH", config_path):
                loaded = config.load()
            self.assertFalse(loaded["voice_use_gpu"])

    def test_new_configuration_enables_gpu_acceleration_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            config_path = base / "config.json"
            config_path.write_text("{}", encoding="utf-8")
            with patch.object(config, "APP_DIR", base), patch.object(config, "CONFIG_PATH", config_path):
                loaded = config.load()
            self.assertTrue(loaded["voice_use_gpu"])

    def test_repository_constant_uses_the_user_repository(self):
        self.assertEqual(app.GITHUB_REPO, "Glodar/DotaOverlayTranslator-GSI")

    def test_embedded_voice_zip_is_selected_without_github_requests(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / engine.engine_zip_name()
            archive.write_bytes(b"embedded-voice-package")
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            sidecar = Path(str(archive) + ".sha256")
            sidecar.write_text(f"{digest}  {archive.name}\n", encoding="ascii")
            with patch.dict("os.environ", {"DCT_VOICE_ENGINE_URL": ""}), \
                 patch.object(engine, "_bundled_engine_paths", return_value=(archive, sidecar)), \
                 patch.object(engine.requests, "get", side_effect=AssertionError("network must not be used")):
                item = engine._engine_item()
            self.assertEqual(Path(item.url), archive)
            self.assertEqual(item.sha256, digest)
            self.assertEqual(item.size, archive.stat().st_size)

    def test_embedded_payload_requires_its_sha256_sidecar(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / engine.engine_zip_name()
            archive.write_bytes(b"embedded-voice-package")
            sidecar = Path(str(archive) + ".sha256")
            sidecar.write_text(f"{'0' * 63}  {archive.name}\n", encoding="ascii")
            with self.assertRaises(ValueError):
                engine._read_embedded_sha256(sidecar, archive.name)

    def test_embedded_payload_hash_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "voice.zip"
            archive.write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                engine._verify_sha256(archive, "0" * 64, "engine")

    def test_safe_extractor_rejects_zip_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            archive = base / "malicious.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("../outside.txt", "not allowed")
            with self.assertRaises(ValueError):
                engine._safe_extract_engine_zip(archive, base / "extract")
            self.assertFalse((base / "outside.txt").exists())

    def test_safe_extractor_extracts_normal_package_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            archive = base / "voice.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("faster_whisper/__init__.py", "# test module")
            target = base / "extract"
            engine._safe_extract_engine_zip(archive, target)
            self.assertEqual((target / "faster_whisper/__init__.py").read_text(), "# test module")

    def test_frozen_build_without_embedded_voice_package_fails_closed(self):
        with patch.dict("os.environ", {"DCT_VOICE_ENGINE_URL": ""}), \
             patch.object(engine, "is_frozen", return_value=True), \
             patch.object(engine, "_bundled_engine_paths", return_value=None), \
             patch.object(engine.requests, "get", side_effect=AssertionError("no GitHub fallback")):
            with self.assertRaises(FileNotFoundError):
                engine._engine_item()

    def test_install_copies_verifies_and_extracts_embedded_payload_without_network(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source_zip = base / engine.engine_zip_name()
            with zipfile.ZipFile(source_zip, "w") as z:
                z.writestr("faster_whisper/__init__.py", "# packaged voice runtime")
            digest = hashlib.sha256(source_zip.read_bytes()).hexdigest()
            sidecar = Path(str(source_zip) + ".sha256")
            sidecar.write_text(f"{digest}  {source_zip.name}\n", encoding="ascii")
            item = engine.Item("engine", str(source_zip), base / "downloads" / source_zip.name,
                               source_zip.stat().st_size, digest)
            lib_dir = base / "voice" / "lib"
            with patch.object(engine, "plan", return_value=[("engine", [item])]), \
                 patch.object(engine, "DOWNLOADS", base / "downloads"), \
                 patch.object(engine, "LIB_DIR", lib_dir), \
                 patch.object(engine.requests, "get", side_effect=AssertionError("network must not be used")):
                engine.install("small", lambda *_args: None, engine.threading.Event())
            self.assertEqual((lib_dir / "faster_whisper/__init__.py").read_text(), "# packaged voice runtime")
            self.assertTrue((lib_dir / ".complete").is_file())
            self.assertFalse((base / "downloads").exists())

    def test_install_rejects_modified_embedded_payload_before_extraction(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source_zip = base / engine.engine_zip_name()
            with zipfile.ZipFile(source_zip, "w") as z:
                z.writestr("faster_whisper/__init__.py", "# tampered")
            item = engine.Item("engine", str(source_zip), base / "downloads" / source_zip.name,
                               source_zip.stat().st_size, "0" * 64)
            lib_dir = base / "voice" / "lib"
            with patch.object(engine, "plan", return_value=[("engine", [item])]), \
                 patch.object(engine, "DOWNLOADS", base / "downloads"), \
                 patch.object(engine, "LIB_DIR", lib_dir), \
                 patch.object(engine.requests, "get", side_effect=AssertionError("network must not be used")):
                with self.assertRaises(ValueError):
                    engine.install("small", lambda *_args: None, engine.threading.Event())
            self.assertFalse((lib_dir / ".complete").exists())

    def test_frozen_build_ignores_environment_override(self):
        with patch.dict("os.environ", {"DCT_VOICE_ENGINE_URL": "https://untrusted.invalid/voice.zip"}), \
             patch.object(engine, "is_frozen", return_value=True), \
             patch.object(engine, "_bundled_engine_paths", return_value=None):
            with self.assertRaises(FileNotFoundError):
                engine._engine_item()

    def test_frozen_voice_runtime_marker_must_match_current_app_version(self):
        with tempfile.TemporaryDirectory() as directory:
            lib_dir = Path(directory)
            marker = lib_dir / ".complete"
            with patch.object(engine, "is_frozen", return_value=True), patch.object(engine, "LIB_DIR", lib_dir):
                marker.write_text(app.__version__, encoding="utf-8")
                self.assertTrue(engine.lib_ready())
                marker.write_text("1.2.1", encoding="utf-8")
                self.assertFalse(engine.lib_ready())

    def test_copy_local_payload_honors_cancellation_and_cleans_partial_file(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / "embedded.zip"
            source.write_bytes(b"x" * (3 * 1024 * 1024))
            destination = base / "download" / "embedded.zip"
            cancel = engine.threading.Event()
            calls = 0

            def cancel_after_first_chunk(_count):
                nonlocal calls
                calls += 1
                if calls >= 2:
                    cancel.set()

            item = engine.Item("engine", str(source), destination, source.stat().st_size)
            with self.assertRaises(engine.Cancelled):
                engine._copy_local_item(item, cancel_after_first_chunk, cancel)
            self.assertFalse(destination.exists())
            self.assertFalse(destination.with_suffix(destination.suffix + ".copying").exists())


if __name__ == "__main__":
    unittest.main()
