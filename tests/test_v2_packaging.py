"""2.0.0 packaging: the window page ships inside the EXE and the removed window's toolkit does not come back."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


class PackagingTests(unittest.TestCase):
    def test_the_page_is_added_to_the_exe_where_the_window_looks_for_it(self):
        self.assertIn('"--add-data", f"{ROOT / \'app\' / \'webui\'};app/webui"', read("tools/build_exe.py"))
        self.assertIn('resource_path("app/webui/index.html")', read("app/webwindow.py"))

    def test_every_file_the_page_loads_is_inside_that_folder(self):
        page = ROOT / "app" / "webui"
        refs = re.findall(r'(?:src|href)="([^"#]+)"', read("app/webui/index.html"))
        refs += re.findall(r'url\(["\']?([^"\')#]+)', read("app/webui/ui.css"))
        refs = [r for r in refs if not r.startswith("data:")]
        self.assertGreater(len(refs), 5)
        for ref in refs:
            self.assertNotRegex(ref, r"^(https?:|//|\.\.)", "the page loads nothing from outside its folder")
            self.assertTrue((page / ref).is_file(), ref)

    def test_the_old_window_toolkit_is_gone_from_requirements_build_and_code(self):
        for name in ("requirements.txt", "requirements-dev.txt", "tools/build_exe.py"):
            self.assertNotIn("customtkinter", read(name), name)
        for path in (ROOT / "app").rglob("*.py"):
            self.assertNotRegex(path.read_text(encoding="utf-8-sig"), r"(?m)^\s*(import|from) customtkinter", path.name)

    def test_the_window_library_is_pinned_and_installed_on_windows_only(self):
        lines = read("requirements.txt").splitlines()
        self.assertIn('pywebview==6.2.1; sys_platform == "win32"', lines)
        self.assertTrue([ln for ln in lines if ln.startswith("pythonnet>=")])

    def test_the_version_is_2(self):
        self.assertRegex(read("app/__init__.py"), r'__version__ = "2\.\d+\.\d+"')


if __name__ == "__main__":
    unittest.main()
