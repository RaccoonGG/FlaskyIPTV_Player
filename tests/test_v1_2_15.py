"""v1.2.15: requests after v1.2.14 (TASKS Phase T).

T1  the delay setting of Settings -> Overlay is not cut off any more (its own row)
T2  voice: turbo and small work with or without the GPU, in any order; options changes restart the service in order
T3  the "Voice turned off" note appears only when the user turns voice off
T4  separate Install / Uninstall for the Whisper engine, the NVIDIA libraries, the Turbo model and the Small model
T5  reinstalling after an uninstall works without restarting the app (files Windows keeps locked are renamed aside)
T6  buttons that open the voice folder and the folder where the app's config is saved
"""
import ast
import ctypes
import gc
import os
import re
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

from app import core, i18n  # noqa: E402
from app.voice import engine as veng  # noqa: E402
from app.voice import files  # noqa: E402
from app.voice.supervisor import VoiceSupervisor  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class Locked:
    """Pretend Windows keeps some files locked (a DLL this process has loaded): they cannot be deleted or opened for
    writing, but they can be renamed - exactly what Windows does. The lock follows the FILE (its inode), so a renamed
    file stays locked and a new file written under the old name is not."""

    def __init__(self, *paths):
        self.paths = [Path(p) for p in paths]

    def is_locked(self, path) -> bool:
        path = Path(str(path))
        return path.exists() and path.stat().st_ino in self.inodes

    def __enter__(self):
        real_unlink, real_open = Path.unlink, open
        self.inodes = {p.stat().st_ino for p in self.paths if p.exists()}

        def unlink(path, *a, **k):
            if self.is_locked(path):
                raise PermissionError(13, "Access is denied", str(path))
            return real_unlink(path, *a, **k)

        def opener(file, mode="r", *a, **k):
            if "w" in mode and self.is_locked(file):
                raise PermissionError(13, "Access is denied", str(file))
            return real_open(file, mode, *a, **k)

        real_replace = os.replace

        def replace(src, dst, *a, **k):          # renaming a file over a locked one fails on Windows too
            if self.is_locked(dst):
                raise PermissionError(13, "Access is denied", str(dst))
            return real_replace(src, dst, *a, **k)

        self._patches = [mock.patch.object(Path, "unlink", unlink), mock.patch("builtins.open", opener),
                         mock.patch("os.replace", replace)]
        for patch in self._patches:
            patch.start()
        return self

    def __exit__(self, *exc):
        for patch in reversed(self._patches):
            patch.stop()


# --------------------------------------------------------------------------- T5: files that Windows keeps locked
class FilesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "lib"
        (self.root / "sub").mkdir(parents=True)

    def test_a_normal_file_is_deleted(self):
        target = self.root / "a.txt"
        target.write_text("a")
        files.free_path(target)
        self.assertFalse(target.exists())
        files.free_path(target)  # already gone: fine

    def test_a_file_in_use_is_renamed_out_of_the_way(self):
        target = self.root / "ct2.dll"
        target.write_text("old")
        with Locked(target):
            files.free_path(target)
        self.assertFalse(target.exists())                     # the name is free for a new file
        self.assertEqual((self.root / "ct2.dll.1.stale").read_text(), "old")

    def test_several_locked_copies_get_different_stale_names(self):
        target = self.root / "ct2.dll"
        for text in ("one", "two"):
            target.write_text(text)
            with Locked(target):
                files.free_path(target)
        self.assertEqual(sorted(p.name for p in self.root.glob("*.stale")), ["ct2.dll.1.stale", "ct2.dll.2.stale"])

    def test_when_even_the_rename_fails_the_error_says_what_to_do(self):
        target = self.root / "ct2.dll"
        target.write_text("old")
        with Locked(target), mock.patch.object(files.os, "replace", side_effect=PermissionError("no")):
            with self.assertRaises(PermissionError) as raised:
                files.free_path(target)
        self.assertIn("Restart the app", str(raised.exception))

    def test_remove_tree_deletes_everything_it_can_and_reports_the_rest(self):
        (self.root / "a.txt").write_text("a")
        (self.root / "sub" / "ct2.dll").write_text("x")
        (self.root / ".complete").write_text("1.2.15")
        with Locked(self.root / "sub" / "ct2.dll"):
            left = files.remove_tree(self.root)
        self.assertEqual([p.name for p in left], ["ct2.dll.1.stale"])
        self.assertEqual(sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*")),
                         ["sub", "sub/ct2.dll.1.stale"])

    def test_remove_tree_removes_the_complete_marker_first(self):
        """If the removal is interrupted half way (crash, power cut) the component must not look installed."""
        (self.root / ".complete").write_text("x")
        (self.root / "a.txt").write_text("a")
        (self.root / "sub" / "b.txt").write_text("b")
        with mock.patch.object(files, "free_path", side_effect=RuntimeError("interrupted")):
            with self.assertRaises(RuntimeError):
                files.remove_tree(self.root)
        self.assertFalse((self.root / ".complete").exists())
        self.assertTrue((self.root / "a.txt").exists())

    def test_remove_tree_of_a_missing_folder_is_a_noop(self):
        self.assertEqual(files.remove_tree(self.root / "nope"), [])

    def test_a_folder_without_leftovers_disappears_completely(self):
        (self.root / "a.txt").write_text("a")
        self.assertEqual(files.remove_tree(self.root), [])
        self.assertFalse(self.root.exists())

    def test_cleanup_stale_deletes_only_stale_files_and_empty_folders(self):
        (self.root / "sub" / "ct2.dll.1.stale").write_text("x")
        (self.root / "keep.py").write_text("k")
        (self.root / "empty").mkdir()
        self.assertEqual(files.cleanup_stale(self.root), 1)
        self.assertTrue((self.root / "keep.py").exists())
        self.assertFalse((self.root / "sub").exists())
        self.assertFalse((self.root / "empty").exists())
        self.assertTrue(self.root.exists())

    def test_cleanup_stale_keeps_a_stale_file_that_is_still_in_use_and_never_raises(self):
        (self.root / "ct2.dll.1.stale").write_text("x")
        with Locked(self.root / "ct2.dll.1.stale"):
            self.assertEqual(files.cleanup_stale(self.root), 0)
        self.assertEqual(files.cleanup_stale(self.root / "missing"), 0)

    def test_folder_size(self):
        (self.root / "a.bin").write_bytes(b"x" * 1000)
        (self.root / "sub" / "b.bin").write_bytes(b"y" * 500)
        self.assertEqual(files.folder_size_bytes(self.root), 1500)
        self.assertEqual(files.folder_size_bytes(self.root / "nope"), 0)


class ReinstallAfterUninstallTests(unittest.TestCase):
    """The user's report: "installation failed, permission denied, after I uninstalled it - I had to restart the app"."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.dirs = {"VOICE_DIR": self.base / "voice", "LIB_DIR": self.base / "voice" / "lib",
                     "CUDA_DIR": self.base / "voice" / "cuda", "MODELS_DIR": self.base / "voice" / "models",
                     "DOWNLOADS": self.base / "voice" / "downloads"}
        for name, path in self.dirs.items():
            patcher = mock.patch.object(veng, name, path)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, value in (("is_frozen", True), ("nvidia_available", True)):
            patcher = mock.patch.object(veng, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.zip_path = self.base / "engine.zip"
        self.write_engine_zip("# engine v1")

    def write_engine_zip(self, text):
        with zipfile.ZipFile(self.zip_path, "w") as z:
            z.writestr("ctranslate2/ctranslate2.dll", text)
            z.writestr("faster_whisper/__init__.py", text)

    def engine_steps(self):
        item = veng.Item("engine", str(self.zip_path), self.dirs["DOWNLOADS"] / "engine.zip", self.zip_path.stat().st_size)
        return [("engine", [item])]

    def install_engine(self):
        veng.install("small", lambda *_a: None, threading.Event(), use_gpu=False, steps=self.engine_steps())

    def test_reinstalling_the_engine_over_a_dll_this_session_has_loaded_works(self):
        self.install_engine()
        dll = self.dirs["LIB_DIR"] / "ctranslate2" / "ctranslate2.dll"
        self.assertTrue(veng.component_ready("engine"))
        with Locked(dll):                                       # the voice service loaded it
            result = veng.remove_component("engine")
            self.assertFalse(veng.component_ready("engine"))
            self.assertEqual([p.name for p in result.left], ["ctranslate2.dll.1.stale"])
            self.write_engine_zip("# engine v2")
            self.install_engine()                                # used to fail: PermissionError
        self.assertEqual(dll.read_text(), "# engine v2")
        self.assertTrue(veng.component_ready("engine"))
        self.assertTrue((dll.parent / "ctranslate2.dll.1.stale").exists())

    def test_the_leftovers_go_away_at_the_next_start(self):
        self.install_engine()
        with Locked(self.dirs["LIB_DIR"] / "ctranslate2" / "ctranslate2.dll"):
            veng.remove_component("engine")
        self.assertEqual(veng.cleanup_stale(), 1)
        self.assertFalse(self.dirs["LIB_DIR"].exists())

    def test_reinstalling_the_nvidia_libraries_over_loaded_dlls_works(self):
        wheel = self.base / "nvidia_cublas.whl"
        with zipfile.ZipFile(wheel, "w") as z:
            z.writestr("nvidia/cublas/bin/cublas64_12.dll", "cublas v1")
        item = veng.Item("nvidia-cublas-cu12", str(wheel), wheel, wheel.stat().st_size)
        cuda = self.dirs["CUDA_DIR"]
        cuda.mkdir(parents=True)
        (cuda / "cublas64_12.dll").write_text("loaded copy")
        with Locked(cuda / "cublas64_12.dll"):
            veng._finish_step("cuda", [item], "small")
        self.assertEqual((cuda / "cublas64_12.dll").read_text(), "cublas v1")
        self.assertTrue((cuda / ".complete").exists())

    def test_extracting_over_a_locked_dll_directly_renames_it_aside(self):
        dest = self.dirs["LIB_DIR"]
        (dest / "ctranslate2").mkdir(parents=True)
        dll = dest / "ctranslate2" / "ctranslate2.dll"
        dll.write_text("loaded")
        with Locked(dll):
            veng._safe_extract_engine_zip(self.zip_path, dest)
        self.assertEqual(dll.read_text(), "# engine v1")
        self.assertEqual((dest / "ctranslate2" / "ctranslate2.dll.1.stale").read_text(), "loaded")

    def test_copying_the_bundled_runtime_over_a_locked_file_works(self):
        item = veng.Item("engine", str(self.zip_path), self.dirs["DOWNLOADS"] / "engine.zip", 1)
        item.dest.parent.mkdir(parents=True)
        item.dest.write_text("previous copy")
        with Locked(item.dest):
            veng._copy_local_item(item, lambda n: None, threading.Event())
        self.assertEqual(item.dest.read_bytes(), self.zip_path.read_bytes())
        self.assertFalse(item.dest.with_suffix(".zip.copying").exists())

    def test_a_model_removed_and_installed_again(self):
        model = self.dirs["MODELS_DIR"] / "small"
        model.mkdir(parents=True)
        (model / "model.bin").write_bytes(b"w" * 10)
        (model / ".complete").write_text("repo")
        self.assertTrue(veng.component_ready("small"))
        veng.remove_component("small")
        self.assertFalse(veng.component_ready("small"))
        self.assertFalse(model.exists())
        # downloading it again: the files are written to the same place
        model.mkdir(parents=True)
        (model / "model.bin").write_bytes(b"w" * 10)
        veng._finish_step("model", [], "small")
        self.assertTrue(veng.component_ready("small"))

    def test_a_locked_model_file_does_not_block_the_next_download(self):
        item = veng.Item("small/model.bin", "https://example.invalid/model.bin",
                         self.dirs["MODELS_DIR"] / "small" / "model.bin", 5)
        item.dest.parent.mkdir(parents=True)
        item.dest.write_bytes(b"old!!")
        part = item.dest.with_suffix(item.dest.suffix + ".part")

        class Response:
            status_code = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def raise_for_status(self):
                pass

            def iter_content(self, chunk_size):
                yield b"new!!"
        with Locked(item.dest), mock.patch.object(veng.requests, "get", return_value=Response()):
            veng._download(item, lambda n: None, threading.Event())
        self.assertEqual(item.dest.read_bytes(), b"new!!")
        self.assertFalse(part.exists())


# --------------------------------------------------------------------------- T4: components
class ComponentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        for name, path in (("VOICE_DIR", base / "voice"), ("LIB_DIR", base / "voice" / "lib"),
                           ("CUDA_DIR", base / "voice" / "cuda"), ("MODELS_DIR", base / "voice" / "models")):
            patcher = mock.patch.object(veng, name, path)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.frozen = mock.patch.object(veng, "is_frozen", return_value=True)
        self.frozen.start()
        self.addCleanup(self.frozen.stop)
        self.driver = mock.patch.object(veng, "nvidia_available", return_value=True)
        self.driver.start()
        self.addCleanup(self.driver.stop)

    def install_fake(self, component, size=1000):
        folder = veng.component_dir(component)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "data.bin").write_bytes(b"x" * size)
        marker = {"engine": __import__("app").__version__}.get(component, "x")
        (folder / ".complete").write_text(marker)

    def test_the_four_components(self):
        self.assertEqual(veng.COMPONENTS, ("engine", "cuda", "turbo", "small"))
        self.assertEqual(set(veng.COMPONENTS) - {"engine", "cuda"}, set(veng.MODELS))

    def test_each_component_has_its_own_folder_and_unknown_ones_are_rejected(self):
        self.assertEqual(veng.component_dir("engine"), veng.LIB_DIR)
        self.assertEqual(veng.component_dir("cuda"), veng.CUDA_DIR)
        self.assertEqual(veng.component_dir("turbo"), veng.MODELS_DIR / "turbo")
        self.assertEqual(veng.component_dir("small"), veng.MODELS_DIR / "small")
        for call in (veng.component_dir, veng.component_ready, veng.component_info, veng.remove_component,
                     veng.plan_component):
            with self.assertRaises(ValueError):
                call("medium")

    def test_ready_is_per_component(self):
        self.assertFalse(any(veng.component_ready(c) for c in veng.COMPONENTS))
        self.install_fake("small")
        self.assertTrue(veng.component_ready("small"))
        self.assertFalse(veng.component_ready("turbo"))
        self.install_fake("engine")
        self.assertTrue(veng.component_ready("engine"))
        self.install_fake("cuda")
        self.assertTrue(veng.component_ready("cuda"))

    def test_info_has_the_size_and_whether_it_can_be_installed(self):
        self.install_fake("turbo", size=3_000_000)
        info = veng.component_info("turbo")
        self.assertEqual((info.ready, info.size_mb, info.available), (True, 3, True))
        self.assertEqual(veng.component_info("small").size_mb, 0)
        self.driver.stop()
        with mock.patch.object(veng, "nvidia_available", return_value=False):
            self.assertFalse(veng.component_info("cuda").available)
            self.assertTrue(veng.component_info("turbo").available)
        self.driver.start()

    def test_missing_components_follow_the_selected_model_and_device(self):
        self.assertEqual(veng.missing_components("small", use_gpu=False), ["engine", "small"])
        self.assertEqual(veng.missing_components("turbo", use_gpu=True), ["engine", "cuda", "turbo"])
        self.install_fake("engine")
        self.install_fake("turbo")
        self.assertEqual(veng.missing_components("turbo", use_gpu=False), [])
        self.assertEqual(veng.missing_components("turbo", use_gpu=True), ["cuda"])
        self.assertEqual(veng.missing_components("small", use_gpu=False), ["small"])
        with mock.patch.object(veng, "nvidia_available", return_value=False):   # no driver: CPU is used
            self.assertEqual(veng.missing_components("turbo", use_gpu=True), [])

    def test_ready_agrees_with_missing_components(self):
        for key in ("turbo", "small"):
            for gpu in (True, False):
                self.assertEqual(veng.ready(key, gpu), veng.missing_components(key, gpu) == [], (key, gpu))
        for component in veng.COMPONENTS:
            self.install_fake(component)
        for key in ("turbo", "small"):
            for gpu in (True, False):
                self.assertTrue(veng.ready(key, gpu))

    def test_removing_one_component_leaves_the_others(self):
        for component in veng.COMPONENTS:
            self.install_fake(component, 2_000_000)
        result = veng.remove_component("turbo")
        self.assertEqual((result.component, result.freed_mb, result.left), ("turbo", 2, []))
        self.assertFalse(veng.component_ready("turbo"))
        self.assertFalse(veng.component_dir("turbo").exists())
        for other in ("engine", "cuda", "small"):
            self.assertTrue(veng.component_ready(other), other)

    def test_removing_something_that_is_not_there_is_harmless(self):
        result = veng.remove_component("small")
        self.assertEqual((result.freed_mb, result.left), (0, []))

    def test_plan_component_is_empty_when_installed_and_has_one_step_otherwise(self):
        engine_item = veng.Item("engine", "x.zip", Path("x.zip"), 1)
        wheel = lambda name, version: veng.Item(name, "https://example.invalid/w.whl", Path("w.whl"), 5)
        files_of = lambda key: [veng.Item(f"{key}/model.bin", "https://example.invalid/m", Path("m"), 7)]
        with mock.patch.object(veng, "_engine_item", return_value=engine_item), \
             mock.patch.object(veng, "_pypi_wheel", side_effect=wheel) as pypi, \
             mock.patch.object(veng, "_model_items", side_effect=files_of) as models:
            self.assertEqual(veng.plan_component("engine"), [("engine", [engine_item])])
            self.assertEqual([s for s, _ in veng.plan_component("cuda")], ["cuda"])
            self.assertEqual(pypi.call_count, len(veng.CUDA_WHEELS))
            self.assertEqual([s for s, _ in veng.plan_component("turbo")], ["model"])
            self.assertEqual(veng.plan_component("small")[0][1][0].label, "small/model.bin")
            self.assertEqual(models.call_args_list, [mock.call("turbo"), mock.call("small")])
            for component in veng.COMPONENTS:
                self.install_fake(component)
            pypi.reset_mock()
            models.reset_mock()
            for component in veng.COMPONENTS:
                self.assertEqual(veng.plan_component(component), [], component)
            pypi.assert_not_called()
            models.assert_not_called()

    def test_installing_a_model_alone_writes_only_its_marker(self):
        veng.component_dir("small").mkdir(parents=True)     # the download created the folder
        veng._finish_step("model", [], "small")
        self.assertTrue(veng.component_ready("small"))
        self.assertFalse(veng.component_ready("turbo"))
        self.assertFalse(veng.component_ready("engine"))

    def test_the_cpu_uses_two_threads_for_every_model(self):
        # 1.2.15 tried 6 threads for Turbo: 15 s per phrase instead of 28 s, still unusable, so it is 2 again (T2 of 1.2.16)
        self.assertEqual(veng.CPU_THREADS, 2)
        self.assertFalse(hasattr(veng, "cpu_threads_for"))

    def test_load_model_uses_two_threads_unless_told_otherwise(self):
        captured = {}

        class FakeWhisper:
            encode = staticmethod(lambda features: features)

            def __init__(self, path, device, compute_type, cpu_threads):
                captured.update(path=path, device=device, compute_type=compute_type, cpu_threads=cpu_threads)
        fake_module = types.SimpleNamespace(WhisperModel=FakeWhisper)
        for key in ("turbo", "small"):
            with mock.patch.object(veng, "activate"), mock.patch.dict(sys.modules, {"faster_whisper": fake_module}):
                model, device = veng.load_model(key, use_gpu=False)
            self.assertEqual((device, captured["device"], captured["compute_type"], captured["cpu_threads"]),
                             ("cpu", "cpu", "int8", 2), key)
            self.assertIsInstance(model, FakeWhisper)
        with mock.patch.object(veng, "activate"), mock.patch.dict(sys.modules, {"faster_whisper": fake_module}):
            veng.load_model("small", cpu_threads=3, use_gpu=False)
        self.assertEqual(captured["cpu_threads"], 3)                          # an explicit value wins


# --------------------------------------------------------------------------- T2 / T3: the supervisor
class FakeService:
    """Behaves like VoiceService: reports its own statuses, and says "stopped" late, when stop() finishes."""

    def __init__(self, name, log, on_status, stop_delay=0.0, fail_stop=False):
        self.name, self.log, self.on_status, self.stop_delay, self.fail_stop = name, log, on_status, stop_delay, fail_stop
        self.error = ""
        self.timeline = None

    def start(self):
        self.log.append(("start", self.name))
        self.on_status("loading")
        self.on_status("listening")

    def stop(self, wait_load=True):
        self.log.append(("stop-begin", self.name))
        if self.timeline is not None:
            self.timeline.append(("stop-begin", self.name))
        time.sleep(self.stop_delay)
        self.log.append(("stop-end", self.name))
        self.on_status("stopped")          # the late note that used to reach the interface
        if self.fail_stop:
            raise RuntimeError("stop failed")


class Rig:
    def __init__(self, enabled=True, ready=True, stop_delay=0.0, fail_make_once=False):
        self.enabled, self.ready, self.stop_delay = enabled, ready, stop_delay
        self.fail_make_once = fail_make_once
        self.log, self.announced, self.services, self.timeline = [], [], [], []
        self.sup = VoiceSupervisor(self.make, lambda: self.enabled, lambda: self.ready, self.announce)

    def announce(self, status):
        self.announced.append(status)
        self.timeline.append(("announce", status))

    def make(self, on_status):
        if self.fail_make_once:
            self.fail_make_once = False
            raise RuntimeError("cannot create the service")
        service = FakeService(f"s{len(self.services) + 1}", self.log, on_status, self.stop_delay)
        service.timeline = self.timeline
        self.services.append(service)
        return service

    def sync(self, restart=False, timeout=10):
        self.sup.sync(restart)
        assert self.sup.wait_idle(timeout), "the supervisor did not finish"

    def never_two_at_once(self):
        active = set()
        for what, name in self.log:
            if what == "start":
                assert not active, f"{name} started while {active} was still running"
                active.add(name)
            elif what == "stop-end":
                active.discard(name)
        return True


class SupervisorTests(unittest.TestCase):
    def test_it_starts_a_service_when_enabled_and_ready(self):
        rig = Rig()
        rig.sync()
        self.assertEqual(rig.log, [("start", "s1")])
        self.assertIs(rig.sup.service, rig.services[0])
        self.assertEqual(rig.announced, ["loading", "listening"])

    def test_it_does_nothing_when_voice_is_off_or_not_installed(self):
        for enabled, ready in ((False, True), (True, False), (False, False)):
            rig = Rig(enabled=enabled, ready=ready)
            rig.sync()
            self.assertEqual((rig.log, rig.announced, rig.sup.service), ([], [], None), (enabled, ready))

    def test_syncing_again_without_a_change_keeps_the_same_service(self):
        rig = Rig()
        rig.sync()
        rig.sync()
        rig.sync()
        self.assertEqual(len(rig.services), 1)

    def test_a_restart_stops_the_old_service_completely_before_the_new_one_starts(self):
        rig = Rig(stop_delay=0.15)
        rig.sync()
        rig.sync(restart=True)
        self.assertEqual(rig.log, [("start", "s1"), ("stop-begin", "s1"), ("stop-end", "s1"), ("start", "s2")])
        self.assertIs(rig.sup.service, rig.services[1])

    def test_loading_is_shown_before_the_old_service_has_finished_stopping(self):
        rig = Rig(stop_delay=0.1)
        rig.sync()
        rig.timeline.clear()
        rig.sync(restart=True)
        # stopping the old service takes a while: the interface says "loading" right away, never "turned off"
        self.assertEqual(rig.timeline[0], ("announce", "loading"))
        self.assertLess(rig.timeline.index(("announce", "loading")), rig.timeline.index(("stop-begin", "s1")))

    def test_a_restart_never_says_the_voice_was_turned_off(self):
        rig = Rig(stop_delay=0.05)
        rig.sync()
        rig.announced.clear()
        rig.sync(restart=True)
        self.assertNotIn("stopped", rig.announced)             # the note the user complained about
        self.assertNotIn("unavailable", rig.announced)
        self.assertEqual(rig.announced[0], "loading")          # shown right away, while the old one still stops
        self.assertEqual(rig.announced[-1], "listening")

    def test_switching_options_many_times_never_shows_stopped(self):
        rig = Rig()
        rig.sync()
        rig.announced.clear()
        for _ in range(6):                                      # turbo > small > turbo > ... or the GPU checkbox
            rig.sync(restart=True)
        self.assertNotIn("stopped", rig.announced)
        self.assertTrue(rig.never_two_at_once())
        self.assertEqual(rig.announced[-1], "listening")

    def test_what_a_retired_service_says_is_ignored(self):
        rig = Rig()
        rig.sync()
        old = rig.services[0]
        rig.sync(restart=True)
        rig.announced.clear()
        old.on_status("stopped")
        old.on_status("error")
        old.on_status("listening")
        self.assertEqual(rig.announced, [])
        rig.services[1].on_status("waiting_dota")              # the current one is still heard
        self.assertEqual(rig.announced, ["waiting_dota"])

    def test_turning_voice_off_announces_stopped_exactly_once(self):
        rig = Rig(stop_delay=0.05)
        rig.sync()
        rig.announced.clear()
        rig.enabled = False
        rig.sync()
        self.assertEqual(rig.announced, ["stopped"])
        self.assertIsNone(rig.sup.service)
        rig.sync()                                              # nothing changes any more
        self.assertEqual(rig.announced, ["stopped"])

    def test_turning_it_on_again_starts_a_new_service(self):
        rig = Rig()
        rig.sync()
        rig.enabled = False
        rig.sync()
        rig.enabled = True
        rig.sync()
        self.assertEqual([name for what, name in rig.log if what == "start"], ["s1", "s2"])
        self.assertTrue(rig.never_two_at_once())

    def test_a_component_that_disappears_announces_unavailable_not_stopped(self):
        rig = Rig()
        rig.sync()
        rig.announced.clear()
        rig.ready = False                                       # a model was uninstalled while voice stays enabled
        rig.sync(restart=True)
        self.assertEqual(rig.announced, ["unavailable"])
        self.assertIsNone(rig.sup.service)
        rig.ready = True
        rig.sync()                                              # installed again: it starts by itself
        self.assertIsNotNone(rig.sup.service)

    def test_a_burst_of_changes_ends_in_a_consistent_state_without_overlap(self):
        rig = Rig(stop_delay=0.05)
        rig.sync()
        for _ in range(8):
            rig.sup.sync(restart=True)
        self.assertTrue(rig.sup.wait_idle(10))
        self.assertTrue(rig.never_two_at_once())
        self.assertLessEqual(len(rig.services), 4)              # the burst was coalesced, not played back one by one
        running = [s for s in rig.services if ("stop-end", s.name) not in rig.log]
        self.assertEqual(running, [rig.sup.service])

    def test_changes_from_several_threads_are_serialised(self):
        rig = Rig(stop_delay=0.01)
        rig.sync()
        threads = [threading.Thread(target=lambda: [rig.sup.sync(restart=True) for _ in range(5)]) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertTrue(rig.sup.wait_idle(10))
        self.assertTrue(rig.never_two_at_once())
        self.assertIsNotNone(rig.sup.service)

    def test_the_settings_are_read_when_the_worker_gets_to_them(self):
        rig = Rig(stop_delay=0.1)
        rig.sync()
        rig.sup.sync(restart=True)                              # slow: the old service takes 0.1 s to stop
        rig.enabled = False                                     # ... and meanwhile the user turns voice off
        rig.sup.sync()
        self.assertTrue(rig.sup.wait_idle(10))
        self.assertIsNone(rig.sup.service)                      # no service was started for the state that is gone
        self.assertEqual(len(rig.services), 1)

    def test_wait_idle_waits_for_the_stop_to_finish(self):
        rig = Rig(stop_delay=0.3)
        rig.sync()
        rig.enabled = False
        rig.sup.sync()
        self.assertFalse(rig.sup.wait_idle(0.01))
        self.assertTrue(rig.sup.wait_idle(10))
        self.assertIn(("stop-end", "s1"), rig.log)

    def test_a_service_that_cannot_be_created_does_not_kill_the_supervisor(self):
        rig = Rig(fail_make_once=True)
        rig.sync()
        self.assertIsNone(rig.sup.service)
        rig.sync()
        self.assertIsNotNone(rig.sup.service)

    def test_a_stop_that_raises_does_not_prevent_the_next_start(self):
        rig = Rig()
        rig.sync()
        rig.services[0].fail_stop = True
        rig.sync(restart=True)
        self.assertEqual(len(rig.services), 2)
        self.assertIs(rig.sup.service, rig.services[1])

    def test_shutdown_stops_the_service_and_nothing_starts_afterwards(self):
        rig = Rig()
        rig.sync()
        rig.sup.shutdown()
        self.assertIn(("stop-end", "s1"), rig.log)
        self.assertIsNone(rig.sup.service)
        rig.sup.sync(restart=True)
        time.sleep(0.05)
        self.assertEqual(len(rig.services), 1)

    def test_shutdown_does_not_wait_forever_for_a_stuck_switch(self):
        rig = Rig(stop_delay=0.6)
        rig.sync()
        rig.enabled = False
        rig.sup.sync()                                          # the worker is busy stopping for 0.6 s
        time.sleep(0.05)
        began = time.monotonic()
        rig.sup.shutdown(timeout=0.1)
        self.assertLess(time.monotonic() - began, 0.5)
        self.assertTrue(rig.sup.wait_idle(10))


# --------------------------------------------------------------------------- T2: the service itself
def load_service_module():
    """app.voice.service needs Windows' ctypes.WinDLL when it is imported (capture.py): stub it where it is missing."""
    if hasattr(ctypes, "WinDLL"):
        from app.voice import service
        return service
    with mock.patch.object(ctypes, "WinDLL", mock.MagicMock(), create=True):
        from app.voice import service
    return service


class FakeCapture:
    instances = []

    def __init__(self, exe, on_audio, on_state):
        self.exe, self.started, self.stopped = exe, False, False
        FakeCapture.instances.append(self)

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


class FakeModel:
    def __init__(self):
        self.calls = []

    def transcribe(self, audio, **kwargs):
        self.calls.append(kwargs)
        return iter([]), None


class VoiceServiceTests(unittest.TestCase):
    def setUp(self):
        self.service_module = load_service_module()
        FakeCapture.instances = []
        self.statuses = []
        self.cfg = {"voice_model": "small", "voice_use_gpu": False, "voice_process": "dota2.exe"}
        for name in ("_worker", "_vad_loop"):                  # the audio threads are not under test here
            patcher = mock.patch.object(self.service_module.VoiceService, name, lambda self: None)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(self.service_module, "ProcessAudioCapture", FakeCapture)
        patcher.start()
        self.addCleanup(patcher.stop)
        fake_numpy = types.SimpleNamespace(zeros=lambda n, dtype=None: [0.0] * n, float32=float)
        patcher = mock.patch.dict(sys.modules, {"numpy": fake_numpy})
        patcher.start()
        self.addCleanup(patcher.stop)

    def make(self):
        return self.service_module.VoiceService(lambda: self.cfg, lambda *a: None, self.statuses.append)

    def test_a_started_service_loads_the_model_and_starts_the_capture(self):
        model = FakeModel()
        service = self.make()
        with mock.patch.object(self.service_module.engine, "load_model", return_value=(model, "cpu")) as load:
            service.start()
            service._threads[0].join(5)
        load.assert_called_once_with("small", use_gpu=False)
        self.assertIs(service.model, model)
        self.assertEqual(self.statuses[0], "loading")
        self.assertTrue(FakeCapture.instances[0].started)
        self.assertEqual(service.error, "")
        service.stop()

    def test_the_cpu_does_not_run_the_warm_up_but_the_gpu_does(self):
        for device, warm in (("cpu", 0), ("cuda", 1)):
            model = FakeModel()
            service = self.make()
            with mock.patch.object(self.service_module.engine, "load_model", return_value=(model, device)):
                service.start()
                service._threads[0].join(5)
            self.assertEqual(len(model.calls), warm, device)
            service.stop()

    def test_a_failed_load_reports_error_with_the_reason(self):
        service = self.make()
        with mock.patch.object(self.service_module.engine, "load_model", side_effect=OSError("model.bin is missing")):
            service.start()
            service._threads[0].join(5)
        self.assertEqual(self.statuses[-1], "error")
        self.assertIn("model.bin is missing", service.error)
        self.assertIn("OSError", service.error)
        self.assertIsNone(service.model)
        self.assertEqual(FakeCapture.instances, [])
        service.stop()

    def test_a_model_that_finishes_loading_after_stop_is_dropped_and_nothing_starts(self):
        release, loaded = threading.Event(), threading.Event()
        model = FakeModel()

        def slow_load(key, use_gpu):
            loaded.set()
            release.wait(5)
            return model, "cpu"
        service = self.make()
        with mock.patch.object(self.service_module.engine, "load_model", side_effect=slow_load):
            service.start()
            self.assertTrue(loaded.wait(5))
            stopper = threading.Thread(target=lambda: service.stop(boot_timeout=5))
            stopper.start()
            time.sleep(0.05)
            self.assertTrue(stopper.is_alive())               # stop waits for the load to end ...
            release.set()
            stopper.join(5)
        self.assertFalse(stopper.is_alive())
        self.assertIsNone(service.model)                       # ... and then nothing keeps the model
        self.assertEqual(FakeCapture.instances, [])           # the capture was never started
        self.assertEqual(self.statuses[-1], "stopped")

    def test_stop_gives_up_waiting_for_a_load_that_never_ends(self):
        release = threading.Event()
        service = self.make()
        with mock.patch.object(self.service_module.engine, "load_model",
                               side_effect=lambda key, use_gpu: (release.wait(5), (FakeModel(), "cpu"))[1]):
            service.start()
            began = time.monotonic()
            service.stop(boot_timeout=0.1)
            self.assertLess(time.monotonic() - began, 2)
            release.set()
            service._threads[0].join(5)
        self.assertIsNone(service.model)                       # the late model was dropped too

    def test_stop_releases_the_model_and_the_capture(self):
        service = self.make()
        with mock.patch.object(self.service_module.engine, "load_model", return_value=(FakeModel(), "cpu")):
            service.start()
            service._threads[0].join(5)
        service.stop()
        self.assertIsNone(service.model)
        self.assertTrue(FakeCapture.instances[0].stopped)


class SlowTranscriptionLogTests(unittest.TestCase):
    def test_slow_transcriptions_are_logged_with_the_device(self):
        source = (ROOT / "app" / "voice" / "service.py").read_text(encoding="utf-8")
        self.assertIn("took %.1f s to transcribe on %s", source)
        self.assertIn("spent > 3.0", source)


# --------------------------------------------------------------------------- Engine wiring
class EngineVoiceWiringTests(unittest.TestCase):
    def setUp(self):
        self.engine = bare_engine({"voice_enabled": True, "voice_model": "small", "voice_use_gpu": False})
        self.log = []
        self.engine.voice_ready = lambda: True
        self.engine._make_voice_service = lambda on_status: FakeService(f"s{len(self.log)}", self.log, on_status)
        self.engine._init_voice()
        patcher = mock.patch.object(core.cfgmod, "save")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.engine.apply = lambda: None

    def statuses(self):
        out = []
        while not self.engine.events.empty():
            kind, data = self.engine.events.get_nowait()
            if kind == "voice_status":
                out.append(data)
        return out

    def settle(self):
        self.assertTrue(self.engine.wait_voice_idle(10))

    def test_the_engine_starts_the_service_through_the_supervisor(self):
        self.engine.sync_voice()
        self.settle()
        self.assertIsNotNone(self.engine.voice)
        self.assertEqual(self.engine.voice_status, "listening")

    def test_changing_model_or_gpu_through_set_restarts_without_the_turned_off_note(self):
        self.engine.sync_voice()
        self.settle()
        self.statuses()
        for path, value in (("voice_model", "turbo"), ("voice_use_gpu", True), ("voice_model", "small"),
                            ("voice_use_gpu", False)):
            self.engine.set(path, value)
            self.settle()
        seen = self.statuses()
        self.assertNotIn("stopped", seen)
        self.assertEqual(seen[-1], "listening")
        self.assertEqual(len([e for e in self.log if e[0] == "start"]), 5)        # 1 first + 4 restarts
        self.assertTrue(all(self.log[i][0] != "start" or i == 0 or self.log[i - 1][0] == "stop-end"
                            for i in range(len(self.log))))

    def test_unticking_voice_translation_is_the_only_thing_that_shows_the_note(self):
        self.engine.sync_voice()
        self.settle()
        self.statuses()
        self.engine.set("voice_enabled", False)
        self.settle()
        self.assertEqual(self.statuses(), ["stopped"])
        self.assertEqual(self.engine.voice_status, "stopped")
        self.assertIsNone(self.engine.voice)

    def test_ticking_it_again_starts_voice(self):
        self.engine.set("voice_enabled", True)
        self.settle()
        self.assertIsNotNone(self.engine.voice)

    def test_the_error_reason_of_the_current_service_is_available(self):
        self.engine.sync_voice()
        self.settle()
        self.assertEqual(self.engine.voice_error(), "")
        self.engine.voice.error = "OSError: model.bin is missing"
        self.assertEqual(self.engine.voice_error(), "OSError: model.bin is missing")
        self.engine._voice_sup.shutdown()
        self.assertEqual(self.engine.voice_error(), "")

    def test_shutdown_stops_the_service(self):
        self.engine.sync_voice()
        self.settle()
        self.engine.gsi = mock.Mock()
        self.engine._incoming_batcher = mock.Mock()
        self.engine._incoming_workers = mock.Mock()
        self.engine._gemini_batch_workers = mock.Mock()
        self.engine.shutdown()
        self.assertIn(("stop-end", "s0"), self.log)
        self.assertIsNone(self.engine.voice)

    def test_a_bare_engine_without_voice_has_no_service(self):
        self.assertIsNone(bare_engine({}).voice)

    def test_the_constructor_wires_the_supervisor(self):
        init = ast.unparse(next(n for n in ast.walk(ast.parse((ROOT / "app" / "core.py").read_text(encoding="utf-8")))
                                if isinstance(n, ast.FunctionDef) and n.name == "__init__"))
        self.assertIn("self._init_voice()", init)
        wiring = ast.unparse(next(n for n in ast.walk(ast.parse((ROOT / "app" / "core.py").read_text(encoding="utf-8")))
                                  if isinstance(n, ast.FunctionDef) and n.name == "_init_voice"))
        self.assertIn("VoiceSupervisor(self._make_voice_service", wiring)
        self.assertIn("self.voice_ready, self._on_voice_status", wiring)


# --------------------------------------------------------------------------- T1: the delay row
class DelayRowTests(unittest.TestCase):
    def test_the_english_wording_is_the_one_that_was_asked_for(self):
        self.assertEqual(i18n.STRINGS["en"]["ov_pending_delay"],
                         'Time before "…" placeholder appears (if the translation takes longer than)')

    def test_the_spanish_wording(self):
        text = i18n.STRINGS["es"]["ov_pending_delay"]
        self.assertTrue(text.startswith("Tiempo antes de que aparezca el marcador «…»"))
        self.assertTrue(text.endswith("(si la traducción tarda más de)"))


# --------------------------------------------------------------------------- GUI methods with fake widgets


def last_kw(widget, key, default=None):
    for call in reversed(widget.configure.call_args_list):
        if key in call.kwargs:
            return call.kwargs[key]
    return default


# --------------------------------------------------------------------------- wiring checks
class WiringTests(unittest.TestCase):


    def test_the_leftover_cleanup_works_and_never_raises(self):
        from app import main as app_main
        with tempfile.TemporaryDirectory() as tmp:
            voice = Path(tmp) / "voice" / "lib"
            voice.mkdir(parents=True)
            (voice / "x.dll.1.stale").write_text("x")
            with mock.patch.object(app_main.cfgmod, "APP_DIR", Path(tmp)):
                app_main._clean_voice_leftovers()
            self.assertFalse((voice / "x.dll.1.stale").exists())
            with mock.patch.object(app_main.cfgmod, "APP_DIR", None):       # nonsense: must not raise
                app_main._clean_voice_leftovers()

    def test_new_strings_exist_in_both_languages_with_the_same_placeholders(self):
        keys = [k for k in i18n.STRINGS["en"] if k.startswith("voice_") or k in ("open_data", "open_folder_failed")]
        self.assertGreater(len(keys), 40)
        for key in keys:
            self.assertIn(key, i18n.STRINGS["es"], key)
            self.assertEqual(sorted(re.findall(r"\{(\w+)\}", i18n.STRINGS["en"][key])),
                             sorted(re.findall(r"\{(\w+)\}", i18n.STRINGS["es"][key])), key)
        for gone in ("voice_install", "voice_remove", "voice_confirm_remove"):
            self.assertNotIn(gone, i18n.STRINGS["en"])
            self.assertNotIn(gone, i18n.STRINGS["es"])


    def test_the_only_dynamic_voice_status_keys_are_defined(self):
        for status in ("loading", "listening", "waiting_dota", "error", "stopped", "unavailable"):
            self.assertIn(f"voice_st_{status}", i18n.STRINGS["en"], status)


if __name__ == "__main__":
    unittest.main()
