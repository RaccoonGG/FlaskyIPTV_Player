import ctypes
import os
import sys
import types
import unittest
from unittest.mock import patch

from app.dpi import configure_dpi_awareness


class DpiAwarenessTests(unittest.TestCase):
    def test_non_windows_platform_is_a_noop(self):
        with patch("app.dpi.os.name", "posix"):
            self.assertFalse(configure_dpi_awareness())

    def test_prefers_per_monitor_v2_context(self):
        calls = []
        user32 = types.SimpleNamespace(
            SetProcessDpiAwarenessContext=lambda context: calls.append(context) or 1,
        )
        with patch("app.dpi.os.name", "nt"), patch("app.dpi.ctypes.windll",
                types.SimpleNamespace(user32=user32), create=True):
            self.assertTrue(configure_dpi_awareness())
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].value, ctypes.c_size_t(-4).value)

    def test_falls_back_to_shcore_per_monitor_awareness(self):
        class User32:
            def SetProcessDpiAwarenessContext(self, _context):
                return 0

            def GetThreadDpiAwarenessContext(self):
                return 0

            def GetAwarenessFromDpiAwarenessContext(self, _context):
                return 0

            def SetProcessDPIAware(self):
                return 0

        shcore = types.SimpleNamespace(SetProcessDpiAwareness=lambda _value: 0)
        with patch("app.dpi.os.name", "nt"), patch("app.dpi.ctypes.windll",
                types.SimpleNamespace(user32=User32(), shcore=shcore), create=True):
            self.assertTrue(configure_dpi_awareness())

    def test_packaged_manifest_declares_per_monitor_v2(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        manifest = (root / "assets" / "app.manifest").read_text(encoding="utf-8")
        build = (root / "tools" / "build_exe.py").read_text(encoding="utf-8")
        self.assertIn("PerMonitorV2", manifest)
        self.assertIn('"--manifest"', build)


if __name__ == "__main__":
    unittest.main()
