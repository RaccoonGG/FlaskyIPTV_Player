import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


class GSIReplayToolTests(unittest.TestCase):
    def test_replay_outputs_only_new_chat_with_gsi_metadata(self):
        fixture = ROOT / "tests" / "fixtures" / "gsi_spectator_payloads.jsonl"
        result = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "replay_gsi.py"), str(fixture)],
            cwd=ROOT, text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual([row["message"] for row in rows], ["need ward", "go rosh"])
        self.assertEqual(rows[0]["player_name"], "RadiantTwo")
        self.assertEqual(rows[0]["hero_name"], "crystal_maiden")
        self.assertEqual(rows[0]["metadata_confidence"], "direct")
        self.assertEqual(rows[1]["player_name"], "DireOne")
        self.assertEqual(rows[1]["hero_name"], "axe")
        self.assertEqual(rows[1]["metadata_confidence"], "direct")

    def test_replay_tool_reports_malformed_jsonl(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            payload = Path(tmp) / "bad.jsonl"
            payload.write_text('{broken\n', encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "replay_gsi.py"), str(payload)],
                cwd=ROOT, text=True, capture_output=True, timeout=10,
            )
        self.assertEqual(result.returncode, 2)
        self.assertIn("invalid JSON", result.stderr)


if __name__ == "__main__":
    unittest.main()
