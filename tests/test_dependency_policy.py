from pathlib import Path
import re
import unittest


class DependencyPolicyTests(unittest.TestCase):
    def test_direct_security_and_compatibility_floors_do_not_regress(self):
        root = Path(__file__).resolve().parents[1]
        requirements = (root / "requirements.txt").read_text(encoding="utf-8")
        normalized = {re.split(r"(?:===|==|~=|!=|<=|>=|<|>)", line, maxsplit=1)[0].strip().lower(): line.strip().lower()
                      for line in requirements.splitlines()
                      if line.strip() and not line.lstrip().startswith("#")}
        self.assertRegex(normalized["requests"], r"requests>=2\.33\.0$")
        self.assertRegex(normalized["pillow"], r"pillow>=13\.0\.0$")
        self.assertRegex(normalized["comtypes"], r"comtypes>=1\.4\.8$")
        self.assertRegex(normalized["pystray"], r"pystray>=0\.19\.5$")   # system-tray icon

    def test_tray_icon_and_backend_are_bundled_in_the_exe(self):
        root = Path(__file__).resolve().parents[1]
        build = (root / "tools" / "build_exe.py").read_text(encoding="utf-8")
        self.assertIn("icon.png", build)               # the tray image
        self.assertIn("pystray._win32", build)          # the Windows backend is imported dynamically
        self.assertTrue((root / "assets" / "icon.png").is_file())

    def test_vulnerability_audit_is_in_test_and_release_workflows(self):
        root = Path(__file__).resolve().parents[1]
        for workflow in (root / ".github/workflows/tests.yml",
                         root / ".github/workflows/release.yml"):
            source = workflow.read_text(encoding="utf-8")
            self.assertIn("pip-audit", source)
            self.assertIn("requirements-dev.txt", source)
            self.assertIn("requirements-voice.txt", source)

    def test_dependabot_covers_pip_and_github_actions(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / ".github/dependabot.yml").read_text(encoding="utf-8")
        self.assertIn('package-ecosystem: "pip"', source)
        self.assertIn('package-ecosystem: "github-actions"', source)

    def test_release_build_embeds_voice_runtime_before_building_exe(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github/workflows/release.yml").read_text(encoding="utf-8")
        self.assertLess(workflow.index("python tools/build_voice_engine.py"),
                        workflow.index("python tools/build_exe.py"))
        build_source = (root / "tools/build_exe.py").read_text(encoding="utf-8")
        self.assertIn("voice_payload", build_source)
        self.assertIn('"build-voice"', build_source)
        self.assertNotIn("dist/voice-engine-*.zip", workflow)

    def test_voice_engine_no_longer_fetches_archive_from_github(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "app/voice/engine.py").read_text(encoding="utf-8")
        self.assertNotIn("api.github.com/repos", source)
        self.assertIn("_bundled_engine_paths", source)
        self.assertIn("_verify_sha256", source)

    def test_configured_repository_is_not_upstream(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "app/__init__.py").read_text(encoding="utf-8-sig")
        self.assertIn('GITHUB_REPO = "Glodar/DotaOverlayTranslator-GSI"', source)
        self.assertNotIn("Rucerdo/dota-translator", source)


if __name__ == "__main__":
    unittest.main()
