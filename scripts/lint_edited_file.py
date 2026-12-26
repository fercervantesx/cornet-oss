"""Claude Code hook (PostToolUse on Edit, Write, MultiEdit; see .claude/settings.json): lints the Python file that was just edited.

Reads the hook's JSON on stdin, takes the edited file, and if it is a .py file in this repository runs `ruff check` on it (the rules
are in pyproject.toml) and checks that a module under src/ stays under MAX_LINES lines. Findings go to stderr with exit status 2,
which Claude Code shows to Claude so it fixes them; a clean file, or any other file, exits 0. Needs only the standard library and
ruff (from .venv, else from PATH); if ruff is missing it says so and lets the edit stand.

    echo '{"tool_input": {"file_path": "src/cornet/settings.py"}}' | python3 scripts/lint_edited_file.py
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MAX_LINES = 600   # split a module that grows past this, by responsibility (tests/test_package.py enforces it)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    tool_input = payload.get("tool_input") or {}
    name = tool_input.get("file_path") or (payload.get("tool_response") or {}).get("filePath")
    if not name:
        return 0
    path = Path(name)
    path = (path if path.is_absolute() else REPO / path).resolve()
    if path.suffix != ".py" or not path.exists() or REPO not in path.parents:
        return 0
    ruff = REPO / ".venv" / "bin" / "ruff"
    ruff = str(ruff) if ruff.exists() else shutil.which("ruff")
    problems = []
    if ruff is None:
        print("lint hook: ruff is not installed (uv sync installs it); the file was not checked", file=sys.stderr)
    else:
        done = subprocess.run([ruff, "check", "--quiet", "--output-format", "concise", str(path)], cwd=REPO,
                              capture_output=True, text=True)
        if done.returncode:
            problems.append((done.stdout + done.stderr).strip())
    lines = len(path.read_text(errors="replace").splitlines())
    if (REPO / "src") in path.parents and lines > MAX_LINES:
        problems.append(f"{path.relative_to(REPO)} has {lines} lines (more than {MAX_LINES}): split it by responsibility")
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
