"""What Cornet did, and what it was refused. Reads the ledger (src/cornet/agent/ledger.py).

    python scripts/ledger_view.py                  # the last 24 hours
    python scripts/ledger_view.py --since 3 --refused --who pr_ab12cd34
    python scripts/ledger_view.py --verify         # is the chain of rows intact?
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cornet.agent import ledger  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--since", type=float, default=24, help="hours back")
parser.add_argument("--who", default="", help="a job id, or person")
parser.add_argument("--refused", action="store_true", help="only what was refused or failed")
parser.add_argument("--verify", action="store_true")
args = parser.parse_args()
if args.verify:
    ok, bad = ledger.verify()
    print("the chain is intact" if ok else f"the chain breaks at row {bad}")
    sys.exit(0 if ok else 1)
for row in ledger.rows(time.time() - args.since * 3600):
    if args.who and row["who"] != args.who or args.refused and row["kind"] not in ("refused", "failed"):
        continue
    about = ", ".join(f"{k}={v}" for k, v in row["about"].items() if k != "args")
    print(f"{time.strftime('%a %H:%M:%S', time.localtime(row['at']))}  {row['who']:<12} {row['kind']:<9} {row['tool']:<14} {about}" + (f"  <- {row['why']}" if row["why"] else ""))
