"""2.0.0 start-up: what is left out of the EXE, what is put off until first use, and the timing lines."""
import ast
import ctypes
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from app import startup, translator

# app/webwindow.py needs Windows modules to import (through winkeys and dota); nothing of them is used here.
if sys.platform != "win32" and "winreg" not in sys.modules:
    _winreg = types.ModuleType("winreg")
    _winreg.HKEY_CURRENT_USER, _winreg.HKEY_LOCAL_MACHINE = 0, 1
    sys.modules["winreg"] = _winreg
if hasattr(ctypes, "WinDLL"):
    from app import webwindow
else:
    with mock.patch.object(ctypes, "WinDLL", mock.MagicMock(), create=True), \
            mock.patch.object(ctypes, "windll", mock.MagicMock(), create=True):
        from app import webwindow

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "tools" / "pyi_hooks" / "hook-_tkinter.py"


def load_hook(info):
    """The hook file with PyInstaller's Tcl/Tk information replaced (PyInstaller is not needed to run the tests)."""
    fakes = {name: types.ModuleType(name) for name in
             ("PyInstaller", "PyInstaller.utils", "PyInstaller.utils.hooks", "PyInstaller.utils.hooks.tcl_tk")}
    fakes["PyInstaller.utils.hooks.tcl_tk"].tcltk_info = info
    with mock.patch.dict(sys.modules, fakes):
        spec = importlib.util.spec_from_file_location("hook_tkinter", HOOK)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def entry(name):
    return (name, "C:/python/tcl/" + name, "DATA")


def tcl_info(names, tcl_missing=False, tk_missing=False):
    return types.SimpleNamespace(data_files=[entry(n) for n in names], tcl_data_missing=tcl_missing,
                                 tk_data_missing=tk_missing, tcl_data_dir="tcl", tk_data_dir="tk")


DROPPED = ["_tcl_data/tzdata/Europe/Belgrade", "_tcl_data\\tzdata\\UTC", "_tcl_data/msgs/sr.msg",
           "_tk_data/msgs/es.msg", "_tk_data/images/logo64.gif"]
KEPT = ["_tcl_data/init.tcl", "_tcl_data/clock.tcl", "_tcl_data/encoding/cp1251.enc", "_tcl_data/msgs.tcl",
        "_tk_data/tk.tcl", "_tk_data/ttk/ttk.tcl", "tcl8/8.5/msgcat-1.6.1.tm"]


class TclTkHookTests(unittest.TestCase):
    def test_only_the_unused_folders_are_left_out(self):
        added = []
        hook = load_hook(tcl_info(DROPPED + KEPT))
        hook.hook(types.SimpleNamespace(add_datas=added.extend))
        self.assertEqual([name for name, _src, _kind in added], KEPT)

    def test_a_build_without_tcl_or_tk_data_still_stops(self):
        for info in (tcl_info(KEPT, tcl_missing=True), tcl_info(KEPT, tk_missing=True)):
            with self.assertRaises(SystemExit):
                load_hook(info).hook(types.SimpleNamespace(add_datas=lambda entries: self.fail("nothing to add")))

    def test_an_older_pyinstaller_without_the_missing_flags_still_builds(self):
        added = []
        info = types.SimpleNamespace(data_files=[entry(n) for n in DROPPED + KEPT])
        load_hook(info).hook(types.SimpleNamespace(add_datas=added.extend))
        self.assertEqual([name for name, _src, _kind in added], KEPT)

    def test_the_build_uses_the_hook_and_leaves_the_pillow_parts_out(self):
        build = (ROOT / "tools" / "build_exe.py").read_text(encoding="utf-8")
        self.assertIn('"--additional-hooks-dir", str(ROOT / "tools" / "pyi_hooks")', build)
        excluded = next(node.value for node in ast.parse(build).body if isinstance(node, ast.Assign)
                        and node.targets[0].id == "EXCLUDE")
        names = ast.literal_eval(excluded)
        self.assertIn("PIL._avif", names)
        self.assertIn("PIL._imagingft", names)


class LeftOutPillowPartsTests(unittest.TestCase):
    def test_the_program_uses_neither_avif_nor_pillow_text(self):
        for path in (ROOT / "app").rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
                if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "PIL":
                    used = [a.name for a in node.names] + [node.module]
                elif isinstance(node, ast.Import):
                    used = [a.name for a in node.names if a.name.split(".")[0] == "PIL"]
                else:
                    continue
                for name in used:
                    self.assertNotRegex(name, r"ImageFont|ImageDraw|_avif|_imagingft|Avif", f"{path.name}: {name}")

    @unittest.skipIf(importlib.util.find_spec("PIL") is None, "Pillow is not installed")
    def test_pictures_still_work_without_them(self):
        code = (
            "import io, sys\n"
            "sys.modules['PIL._avif'] = sys.modules['PIL._imagingft'] = None\n"      # import raises ImportError
            "from PIL import Image, ImageGrab, ImageOps, ImageStat\n"      # ImageTk needs a display's tkinter
            "im = Image.new('RGBA', (16, 16), 'red')\n"
            "for kind in ('PNG', 'ICO'):\n"
            "    buf = io.BytesIO(); im.save(buf, kind); buf.seek(0)\n"
            "    assert Image.open(buf).convert('RGBA').size == (16, 16)\n"
            "Image.init()\n"
            "assert ImageOps.expand(im, 2).size == (20, 20)\n"
            "assert ImageStat.Stat(im.convert('L')).mean[0] > 0\n"
            "print('ok')\n")
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.stdout.strip(), "ok", done.stderr)


class LazyGlossaryTests(unittest.TestCase):
    def setUp(self):
        before = translator._TABLES
        self.addCleanup(setattr, translator, "_TABLES", before)
        translator._TABLES = None

    def test_importing_the_translator_compiles_nothing(self):
        done = subprocess.run([sys.executable, "-c", "from app import translator; print(translator._TABLES)"],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.stdout.strip(), "None", done.stderr)

    def test_the_first_line_compiles_it_once_even_from_many_threads(self):
        calls = []
        real = translator._load_glossary

        def slow():
            calls.append(1)
            time.sleep(0.05)
            return real()

        results = []
        with mock.patch.object(translator, "_load_glossary", slow):
            threads = [threading.Thread(target=lambda: results.append(translator._glossary())) for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(10)
            translator._apply_glossary("gg wp", "en")
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(results), 8)
        self.assertTrue(all(r is results[0] for r in results))
        protect, expand = results[0]
        self.assertTrue(protect and expand, "the shipped glossary was read")

    def _with_user_glossary(self, content):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "glossary.json"
        path.write_text(content, encoding="utf-8")
        translator._TABLES = None
        with mock.patch.object(translator, "USER_GLOSSARY_PATH", path):
            return translator._glossary()

    def test_a_broken_hand_edited_file_leaves_the_shipped_terms_working(self):
        shipped = self._with_user_glossary("{}")
        count = sum(map(len, shipped[0].values())) + sum(map(len, shipped[1].values()))
        for content in ("not json", "[1, 2]", '"text"', '{"latin": [1]}',
                        '{"latin": {"abc": 5, "": "x", "*": "y", "def": null}}'):
            with self.subTest(content=content):
                protect, expand = self._with_user_glossary(content)
                self.assertEqual(sum(map(len, protect.values())) + sum(map(len, expand.values())), count)

    def test_the_users_own_terms_are_still_added(self):
        protect, _expand = self._with_user_glossary(json.dumps({"latin": {"zzyzx": "Zzyzx", "bad": 3}}))
        self.assertIn("Zzyzx", [to for _rx, to in protect["latin"]])
        self.assertEqual(translator._apply_glossary("go zzyzx now", "latin")[1], ["Zzyzx"])


class TimingTests(unittest.TestCase):
    def _age(self, folder, frozen=True, now=None):
        with mock.patch.object(startup.sys, "_MEIPASS", folder, create=True), \
                mock.patch.object(startup.sys, "frozen", frozen, create=True):
            if now is None:
                return startup.unpack_seconds()
            with mock.patch.object(startup.time, "time", lambda: now):
                return startup.unpack_seconds()

    def test_the_unpack_time_is_the_age_of_the_exe_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            made = os.path.getctime(folder)
            self.assertAlmostEqual(self._age(folder, now=made + 2.5), 2.5, places=3)
            self.assertIsNone(self._age(folder, now=made - 30), "the clock went back")
            self.assertIsNone(self._age(folder, now=made + 3600), "not a one-file start")
            self.assertIsNone(self._age(folder, frozen=False), "running from source")
        self.assertIsNone(self._age(folder), "no such folder")

    def test_from_source_nothing_is_reported(self):
        self.assertIsNone(startup.unpack_seconds())
        with self.assertNoLogs("dct.startup"):
            startup.log_unpack()

    def test_lines_name_the_step_and_the_seconds(self):
        with self.assertLogs("dct.startup", "INFO") as logs:
            startup.mark("window shown")
            with mock.patch.object(startup, "unpack_seconds", lambda: 1.25):
                startup.log_unpack()
        self.assertRegex(logs.output[0], r"startup: window shown after \d+\.\d\d s$")
        self.assertIn("unpacking and starting Python took 1.25 s", logs.output[1])

    def test_the_window_reports_when_it_appears_navigation_completes_and_the_page_is_loaded(self):
        main = webwindow.MainWindow(mock.MagicMock(), mock.MagicMock())
        with mock.patch.object(webwindow.startup, "mark") as mark:
            main.on_shown()
            main.on_before_load()
            main.on_loaded()
        self.assertEqual([c.args[0] for c in mark.call_args_list],
                         ["window shown", "page navigation completed", "page loaded"])

    def test_the_window_events_are_wired(self):
        window = mock.MagicMock()
        shown, before_load, loaded = window.events.shown, window.events.before_load, window.events.loaded
        main = webwindow.MainWindow(window, mock.MagicMock())
        main.attach(lambda: True)
        shown.__iadd__.assert_called_once_with(main.on_shown)
        before_load.__iadd__.assert_called_once_with(main.on_before_load)
        loaded.__iadd__.assert_called_once_with(main.on_loaded)

    def test_engine_and_window_library_are_timed(self):
        root, program = mock.MagicMock(), mock.MagicMock()
        thread = webwindow.TkThread(program, make_root=lambda: root, show_error=mock.MagicMock())
        with mock.patch.object(webwindow, "TkRunner"), mock.patch.object(webwindow.startup, "mark") as mark:
            thread.start()
            thread.stop()
            self.assertEqual([c.args[0] for c in mark.call_args_list], ["engine ready"])
            mark.reset_mock()
            done = types.SimpleNamespace(start=lambda: None, stop=lambda: None, ready=threading.Event(),
                                         error=OSError("port"), runner=None)
            done.ready.set()
            webwindow.run({}, mock.MagicMock(), program=program, tk_thread=done, loader=lambda: (None, None))
            self.assertEqual([c.args[0] for c in mark.call_args_list], ["window library loaded"])

    def test_a_start_reports_the_unpack_time(self):
        from app import main as launcher
        with mock.patch.object(launcher, "setup_logging"), mock.patch.object(launcher, "configure_dpi_awareness"), \
                mock.patch.object(launcher, "ai_selftest"), mock.patch.object(launcher.sys, "argv", ["x", "--ai-selftest"]), \
                mock.patch.object(launcher.startup, "log_unpack") as report:
            launcher.main()
        report.assert_called_once_with()

    def test_the_clock_starts_before_the_rest_of_the_program_is_imported(self):
        tree = ast.parse((ROOT / "app" / "main.py").read_text(encoding="utf-8-sig"))
        first = next(node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.level)
        self.assertEqual([a.name for a in first.names], ["startup"])


if __name__ == "__main__":
    unittest.main()
