"""Replay recorded Game State Integration payloads without launching Dota.

Input is JSONL: one captured GSI POST body per line. The first payload primes
GSI's event de-duplicator, exactly as it does when the application starts.
This tool only parses files and never connects to or inspects the Dota process.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.gsi import GSIServer  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("payloads", type=Path, help="JSONL file containing recorded GSI POST bodies")
    args = parser.parse_args()
    if not args.payloads.is_file():
        parser.error(f"file not found: {args.payloads}")

    messages = []
    receiver = GSIServer(0, messages.append)
    try:
        with args.payloads.open("r", encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError as exc:
                    print(f"line {line_number}: invalid JSON: {exc}", file=sys.stderr)
                    return 2
                try:
                    receiver.handle(payload)
                except (TypeError, ValueError) as exc:
                    print(f"line {line_number}: invalid GSI payload: {exc}", file=sys.stderr)
                    return 2
        for item in messages:
            print(json.dumps({
                "match_id": item.match_id,
                "game_slot": item.player_id,
                "player_name": item.player_name,
                "hero_name": item.hero_name,
                "metadata_confidence": item.metadata_confidence,
                "channel": item.channel,
                "message": item.text,
            }, ensure_ascii=False))
    finally:
        receiver.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
