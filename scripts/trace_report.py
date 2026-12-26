"""Prints one traced request as a timeline: python scripts/trace_report.py [folder]   (default: the newest)."""
import json
import sys
from pathlib import Path

root = Path.home() / "Library/Application Support/Cornet/traces"
folder = Path(sys.argv[1]) if len(sys.argv) > 1 else max(root.iterdir(), key=lambda p: p.name)
print(folder)
start = None
for line in (folder / "events.jsonl").read_text().splitlines():
    e = json.loads(line)
    start = start or e["t"]
    kind = e.pop("kind"); t = e.pop("t") - start
    detail = "  ".join(f"{k}={v!r}" for k, v in e.items())
    print(f"{t:6.1f}s  {kind:12} {detail}")
