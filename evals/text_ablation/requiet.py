"""Re-measures the repository suite on every run's final state, one after the other with nothing else running (the first measure ran beside three live sessions, and several tests read the real window list or the screen).
It keeps the full list of failing tests, and stops waiting once pytest has printed its summary line (the process can hang on exit)."""

import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness  # noqa: E402


def measure(run: Path) -> tuple[bool, list[str], str]:
    process = subprocess.Popen([harness.PYTHON, "-m", "pytest", "-c", "pyproject.toml", "--rootdir", ".", "-q", "-p", "no:cacheprovider", "tests", "--deselect", harness.BASELINE_FAILURE,
                                "--deselect", harness.TEXT_DEPENDENT], cwd=run, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    lines, summary, started = [], "", time.time()
    for line in process.stdout:
        lines.append(line)
        if re.search(r"\d+ (passed|failed)", line) and " in " in line:
            summary = line.strip()
            break
        if time.time() - started > 900:
            break
    os.killpg(process.pid, signal.SIGKILL)
    failed = [m.group(1) for line in lines if (m := re.match(r"(?:FAILED|ERROR) (\S+)", line))]
    return bool(summary) and not failed and "failed" not in summary and "error" not in summary, failed, summary


if __name__ == "__main__":
    for path in sorted(harness.RESULTS.glob("*.json")):
        result = json.loads(path.read_text())
        if result["rep"] < 1 or "suite_failures" in result:
            continue
        ok, failed, summary = measure(harness.WORK / "runs" / result["id"])
        result.setdefault("suite_ok_first", result["suite_ok"])
        result["suite_ok"], result["suite_failures"], result["suite_tail"] = ok, failed, summary
        path.write_text(json.dumps(result, indent=1))
        print(result["id"], "first:", result["suite_ok_first"], "quiet:", ok, failed, flush=True)
