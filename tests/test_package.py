"""Checks over the whole package."""

import pytest


def test_no_module_uses_a_name_it_never_defines():
    # A removed helper still called from a lambda only fails when that code path runs (fresh_jpeg once ended every turn that acted).
    pytest.importorskip("pyflakes")
    import io
    from pathlib import Path
    from pyflakes.api import check
    from pyflakes.reporter import Reporter
    out = io.StringIO()
    repo = Path(__file__).resolve().parents[1]   # this file is tests/test_package.py
    for path in sorted([*(repo / "src").rglob("*.py"),
                        *(repo / name for name in ("scripts/layout_check.py", "scripts/remote_cli.py", "evals/scenarios.py"))]):
        check(path.read_text(), str(path.relative_to(repo)), Reporter(out, out))
    assert "undefined name" not in out.getvalue(), out.getvalue()


def test_ruff_finds_nothing():
    # The rules are in pyproject.toml; the same check runs after every edit Claude Code makes (.claude/settings.json).
    import shutil
    import subprocess
    import sys
    from pathlib import Path
    repo = Path(__file__).resolve().parents[1]
    ruff = Path(sys.executable).parent / "ruff"
    ruff = str(ruff) if ruff.exists() else shutil.which("ruff")
    if ruff is None:
        pytest.skip("ruff is not installed (uv sync installs it)")
    done = subprocess.run([ruff, "check", "--quiet", "--output-format", "concise", "."], cwd=repo, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_no_module_is_too_long_and_test_files_have_unique_names():
    # a module that grows past 600 lines is split by responsibility, not by size; pytest imports tests by base name.
    from collections import Counter
    from pathlib import Path
    repo = Path(__file__).resolve().parents[1]
    long = {str(p.relative_to(repo)): n for p in (repo / "src").rglob("*.py") if (n := len(p.read_text().splitlines())) > 600}
    assert not long, long
    names = Counter(p.name for p in (repo / "tests").rglob("test_*.py"))
    assert all(count == 1 for count in names.values()), [name for name, count in names.items() if count > 1]
