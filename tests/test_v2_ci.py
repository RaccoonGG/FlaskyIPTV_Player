"""CI workflow rules: tests run before the dependency audit, and ignored advisories are a short reviewed list."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ("tests.yml", "release.yml")
# advisory -> the module that would have to be imported for it to matter (none may be)
REVIEWED_IGNORES = {"CVE-2026-137940": "ImageMath"}


def read(name: str) -> str:
    return (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")


class WorkflowTests(unittest.TestCase):
    def test_tests_run_before_the_audit(self):
        for name in WORKFLOWS:
            text = read(name)
            self.assertLess(text.index("unittest discover"), text.index("pip-audit --progress-spinner"), name)
            self.assertLess(text.index("replay_gsi.py"), text.index("pip-audit --progress-spinner"), name)

    def test_only_reviewed_advisories_are_ignored(self):
        for name in WORKFLOWS:
            ignored = re.findall(r"--ignore-vuln[ =](\S+)", read(name))
            self.assertEqual(sorted(ignored), sorted(REVIEWED_IGNORES), name)

    def test_the_audit_still_covers_both_requirement_sets(self):
        for name in WORKFLOWS:
            line = next(l for l in read(name).splitlines() if "pip-audit --progress-spinner" in l)
            self.assertIn("-r requirements-dev.txt", line)
            self.assertIn("-r requirements-voice.txt", line)
            self.assertNotIn("|| true", line)

    def test_code_behind_an_ignored_advisory_is_never_used(self):
        sources = [p for folder in ("app", "tools") for p in (ROOT / folder).rglob("*.py")] + [ROOT / "run.py"]
        for module in REVIEWED_IGNORES.values():
            users = [p.name for p in sources if module in p.read_text(encoding="utf-8-sig")]
            self.assertEqual(users, [], module)


if __name__ == "__main__":
    unittest.main()
