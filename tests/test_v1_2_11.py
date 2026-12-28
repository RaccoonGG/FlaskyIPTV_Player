"""v1.2.11: feedback from a real 1.2.10 session.

W   labels wider than their card were cropped on both sides (Home "Connection" card, Settings notes)
H   History: one blank line between rows of different matches (replaced in 1.2.14 by "Match id" header rows, see tests/test_v1_2_14.py)
C   "Translate & copy" (and any message that was not really sent) is never drawn on the overlay
U   the update restart keeps the spelling of the exe path (Windows files the "show icon" choice under the path)
"""
import ast
import logging
import math
import os
import queue
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_engine_phase_a import bare_engine  # also installs the platform stubs these modules need
from test_phase_o import OverlayHarness
from test_tray import FakeBackend, make_tray

from app import core, updater  # noqa: E402
from app.core import Engine  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------- W


# --------------------------------------------------------------------------- H
# (the blank line between matches of 1.2.11 became the "Match id" header rows of 1.2.14: tests/test_v1_2_14.py)


# --------------------------------------------------------------------------- C
def composed_engine(overlay=None):
    engine = bare_engine({"compose_enabled": True, "incoming_target_lang": "es-ES", "show_original": True})
    if overlay is not None:
        engine.overlay = overlay
    engine._record = lambda direction, match, channel, pid, src, tgt, original, translated, icon=None, player_name="": {
        "direction": direction, "channel": channel, "src_lang": src, "tgt_lang": tgt, "original": original,
        "translated": translated, "icon": icon}
    return engine


def run_compose(engine, text, lang, mode):
    """Run Engine.compose and wait until its worker thread has delivered the record to the interface."""
    with mock.patch.object(core, "translate_chat", return_value=(f"T:{text}", "en")):
        engine.compose(text, lang, mode)
        seen = []
        deadline = time.time() + 4
        while "composed" not in [kind for kind, _data in seen] and time.time() < deadline:
            try:
                seen.append(engine.events.get(timeout=0.2))
            except queue.Empty:
                pass
    composed = next(item for item in seen if item[0] == "composed")
    return composed[1][0], [kind for kind, _data in seen]


class ComposeOverlayTests(unittest.TestCase):
    def test_translate_and_copy_never_draws_anything_on_the_overlay(self):
        engine = composed_engine()
        rec, kinds = run_compose(engine, "poydem", "ru", "copy")
        self.assertEqual(kinds, ["composed"])                  # nothing in History / Live chat before it is sent
        engine.overlay.push.assert_not_called()
        self.assertEqual(rec["channel"], "")

    def test_the_in_game_box_does_not_draw_before_the_message_was_sent_either(self):
        for mode in ("team", "all"):
            with self.subTest(mode=mode):
                engine = composed_engine()
                rec, kinds = run_compose(engine, "gg", "ru", mode)
                self.assertEqual(kinds, ["composed"])
                engine.overlay.push.assert_not_called()
                self.assertEqual(rec["channel"], mode)

    def test_write_from_the_game_off_degrades_to_copy_and_stays_off_the_overlay(self):
        engine = composed_engine()
        engine.cfg["compose_enabled"] = False
        rec, _kinds = run_compose(engine, "gg", "ru", "team")
        engine.overlay.push.assert_not_called()
        self.assertEqual(rec["channel"], "")

    def test_a_message_that_was_really_sent_is_drawn_once(self):
        engine = composed_engine()
        rec, _kinds = run_compose(engine, "gg", "ru", "team")
        self.assertTrue(engine.show_sent_on_overlay(rec))
        engine.overlay.push.assert_called_once()
        segments = engine.overlay.push.call_args.args[0]
        self.assertIn("T:gg", "".join(text for text, _color in segments))

    def test_only_sent_messages_of_yours_qualify(self):
        engine = composed_engine()
        base = {"direction": "out", "channel": "team", "tgt_lang": "ru", "translated": "x", "original": "y",
                "src_lang": "en"}
        for rec in (None, {}, {**base, "channel": ""}, {**base, "channel": "bogus"}, {**base, "direction": "in"},
                    {**base, "direction": "voice"}, {**base, "direction": "test"}):
            with self.subTest(rec=rec):
                self.assertFalse(engine.show_sent_on_overlay(rec))
        engine.overlay.push.assert_not_called()
        self.assertTrue(engine.show_sent_on_overlay(base))
        self.assertTrue(engine.show_sent_on_overlay({**base, "channel": "all"}))

    def test_an_overlay_error_is_contained(self):
        engine = composed_engine()
        engine.overlay.push.side_effect = RuntimeError("overlay gone")
        base = {"direction": "out", "channel": "all", "tgt_lang": "ru", "translated": "x", "original": "y",
                "src_lang": "en"}
        with self.assertLogs("app.core", level="ERROR"):
            self.assertFalse(engine.show_sent_on_overlay(base))

    def test_real_overlay_copy_draws_nothing_and_a_sent_message_draws_one_row(self):
        harness = OverlayHarness(self)
        engine = composed_engine(overlay=harness.ov)
        rec, _kinds = run_compose(engine, "davai pognali", "ru", "copy")
        self.assertEqual(harness.ov.q.qsize(), 0)
        harness.tick()
        self.assertEqual(harness.texts(), [])
        self.assertFalse(harness.ever_drew_anything())

        rec, _kinds = run_compose(engine, "gg wp", "ru", "all")
        self.assertEqual(harness.ov.q.qsize(), 0)                  # still nothing before it is sent
        self.assertTrue(engine.show_sent_on_overlay(rec))
        harness.tick()
        self.assertEqual(len(harness.texts()), 1)
        self.assertIn("T:gg wp", harness.texts()[0])


    def test_compose_does_not_draw_on_the_overlay_before_the_message_was_sent(self):
        compose = ast.unparse(next(n for n in ast.walk(ast.parse((ROOT / "app" / "core.py").read_text("utf-8")))
                                   if isinstance(n, ast.FunctionDef) and n.name == "compose"))
        self.assertNotIn("self._record(", compose)       # a draft is not a sent message
        self.assertNotIn("self._show(", compose)

    def test_the_overlay_is_pushed_from_nowhere_else_for_your_own_messages(self):
        # The only remaining overlay.push callers: the preview, show_sent_on_overlay and _show (incoming/voice).
        tree = ast.parse((ROOT / "app" / "core.py").read_text("utf-8"))
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        owners = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and ast.unparse(node.func) == "self.overlay.push":
                cur = node
                while cur in parents:
                    cur = parents[cur]
                    if isinstance(cur, ast.FunctionDef):
                        owners.add(cur.name)
                        break
        self.assertEqual(owners, {"preview_overlay", "show_sent_on_overlay", "_show"})


# --------------------------------------------------------------------------- U
class LaunchPathTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()

    def make_exe(self, folder: Path, content=b"old"):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "DotaChatTranslator.exe"
        path.write_bytes(content)
        return path

    def link_to(self, target: Path, link: Path):
        try:
            os.symlink(target, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")

    def test_a_different_spelling_of_the_same_file_is_kept(self):
        real = self.make_exe(self.root / "real")
        self.link_to(self.root / "real", self.root / "link")
        started = self.root / "link" / "DotaChatTranslator.exe"
        with mock.patch.object(sys, "executable", str(started)):
            self.assertEqual(updater.launch_path(real.resolve()), started)

    def test_the_same_spelling_changes_nothing(self):
        exe = self.make_exe(self.root / "app")
        with mock.patch.object(sys, "executable", str(exe)):
            self.assertEqual(updater.launch_path(exe.resolve()), exe.resolve())

    def test_another_file_or_a_missing_file_falls_back_to_the_resolved_path(self):
        exe = self.make_exe(self.root / "app")
        other = self.make_exe(self.root / "elsewhere")
        for executable in (str(other), str(self.root / "gone" / "DotaChatTranslator.exe"), "", "\0bad"):
            with self.subTest(executable=executable), mock.patch.object(sys, "executable", executable):
                self.assertEqual(updater.launch_path(exe.resolve()), exe.resolve())

    def run_install(self, started_spelling: Path, real_exe: Path):
        new_exe = real_exe.with_name("DotaChatTranslator.new.exe")
        new_exe.write_bytes(b"new")
        with mock.patch.object(sys, "executable", str(started_spelling)), \
                mock.patch.object(subprocess, "DETACHED_PROCESS", 8, create=True), \
                mock.patch.object(subprocess, "CREATE_NEW_PROCESS_GROUP", 512, create=True), \
                mock.patch.object(subprocess, "Popen") as popen:
            updater.install_and_restart(new_exe)
        return popen

    def test_the_restart_uses_the_spelling_the_program_was_started_with(self):
        real = self.make_exe(self.root / "real")
        self.link_to(self.root / "real", self.root / "link")
        started = self.root / "link" / "DotaChatTranslator.exe"
        popen = self.run_install(started, real)
        self.assertEqual(popen.call_args.args[0], [str(started), "--after-update"])
        self.assertEqual(real.read_bytes(), b"new")                         # the swap itself is unchanged
        self.assertEqual((real.parent / "DotaChatTranslator.old.exe").read_bytes(), b"old")
        self.assertEqual(popen.call_args.kwargs["cwd"], str(real.parent))

    def test_an_ordinary_install_restarts_the_resolved_exe_as_before(self):
        real = self.make_exe(self.root / "plain")
        popen = self.run_install(real, real)
        self.assertEqual(popen.call_args.args[0], [str(real.resolve()), "--after-update"])
        self.assertEqual(real.read_bytes(), b"new")


class TrayLogTests(unittest.TestCase):
    def test_the_exe_path_behind_the_tray_icon_is_logged(self):
        tray, _opened, _exited = make_tray(FakeBackend)
        with self.assertLogs("app.tray", level=logging.INFO) as captured:
            self.assertTrue(tray.show())
        self.assertTrue(any(sys.executable in line for line in captured.output), captured.output)


class VersionTests(unittest.TestCase):
    def test_the_version_was_bumped(self):
        from app import __version__
        self.assertGreaterEqual(tuple(int(part) for part in __version__.split(".")), (1, 2, 11))


if __name__ == "__main__":
    unittest.main()
