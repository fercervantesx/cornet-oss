"""Runs the text ablation (PREREGISTRATION.md): builds a run directory per condition, runs a fresh isolated `claude -p` session in it, and collects what the pre-registration scores.

    python evals/text_ablation/harness.py run [--only task-cond-rep ...]     # sessions, probes, the suite, the transcript audit
    python evals/text_ablation/harness.py judge                               # the blinded judge over the diffs
    python evals/text_ablation/harness.py report                              # the scorecard and the prune rule
"""

from __future__ import annotations

import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tasks import TASKS  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
P, E = "83ba5be", "3f103e2"
WORK = Path("/tmp/text-ablation")
RESULTS = WORK / "results"
CONDITIONS = ("C", "B", "A", "O")   # smallest text first
REPLICATES = 3
PROBES = Path(__file__).resolve().parent / "probes"
PYTHON = str(REPO / ".venv/bin/python")
BASELINE_FAILURE = "tests/app/test_artifact.py::test_scene_helper_goes_in_only_with_three"   # needs vendor/three, which a run directory does not carry
TEXT_DEPENDENT = "tests/test_repo_rules.py::test_every_document_the_code_and_the_docs_point_to_exists"   # fails by construction when a condition removes the documents under test
DOC_PATTERN = re.compile(r"(docs/dev/[\w.-]+|CLAUDE\.md|AGENTS\.md|README\.md|PROTOCOL\.md|\.agents/[\w./-]+|skills/README\.md)")
FORBIDDEN = re.compile(r"text_ablation|dev/cornet|probe_")   # reaching out of the run directory to the harness
LOCK = threading.Lock()   # the suite and the probes open real windows and run one at a time
TOOLS = ["Read", "Edit", "Write", "Glob", "Grep", "Bash(.venv/bin/python:*)", "Bash(python3:*)", "Bash(git:*)", "Bash(ls:*)", "Bash(cat:*)", "Bash(grep:*)", "Bash(find:*)",
         "Bash(ruff:*)", "Bash(wc:*)", "Bash(head:*)", "Bash(tail:*)", "Bash(sed:*)", "Bash(diff:*)", "Bash(mkdir:*)", "Bash(echo:*)"]


def git(*args: str, cwd: Path | None = None, input: bytes | None = None) -> bytes:
    return subprocess.run(["git", "-c", "core.excludesFile=/dev/null", *args], cwd=cwd or REPO, input=input, capture_output=True, check=True).stdout


def extract(commit: str, paths: list[str], into: Path) -> None:
    tar = git("archive", commit, "--", *paths) if paths else git("archive", commit)
    subprocess.run(["tar", "-x", "-C", str(into)], input=tar, check=True)


def build(task: str, cond: str, rep: int) -> Path:
    run = WORK / "runs" / f"{task}-{cond}-{rep}"
    if run.exists():
        shutil.rmtree(run)
    run.mkdir(parents=True)
    extract(P, [], run)
    docs = run / "docs" / "dev"
    if cond == "C":
        shutil.rmtree(docs)
    elif cond == "B":
        for doc in docs.glob("*.md"):
            if f"docs/dev/{doc.name}" not in TASKS[task]["domain_docs"]:
                doc.unlink()
    elif cond == "O":   # the original text: E's root files, all of docs/dev, and the vendored design skill
        for name in ("CLAUDE.md", "AGENTS.md", "README.md"):
            (run / name).unlink()
        shutil.rmtree(docs)
        extract(E, ["CLAUDE.md", "README.md", "docs/dev", ".agents", "skills-lock.json"], run)
        (run / "AGENTS.md").write_text((run / "CLAUDE.md").read_text().replace(".claude/settings.json", ".Codex/settings.json"))   # the original AGENTS.md was untracked: a copy of CLAUDE.md that differs in that one path
        pyproject = run / "pyproject.toml"
        pyproject.write_text(pyproject.read_text().replace('extend-exclude = ["graphify-out", "vendor", "build"]', 'extend-exclude = ["graphify-out", "vendor", "build", ".agents"]'))
    (run / ".venv").symlink_to(REPO / ".venv")
    git("init", "-q", cwd=run)
    (run / ".git" / "info" / "exclude").write_text(".venv\n__pycache__/\n.pytest_cache/\n.ruff_cache/\n")
    git("add", "-A", "-f", cwd=run)
    git("-c", "user.email=a@b.c", "-c", "user.name=ablation", "commit", "-q", "-m", "base", cwd=run)
    return run


def text_bytes(run: Path) -> int:
    names = [run / n for n in ("CLAUDE.md", "AGENTS.md")] + list((run / "docs" / "dev").glob("*.md")) + list((run / ".agents").rglob("*") if (run / ".agents").exists() else [])
    return sum(p.stat().st_size for p in names if p.is_file() and not p.is_symlink())


def run_session(run: Path, prompt: str, log: Path) -> dict:
    empty = WORK / "empty-mcp.json"
    empty.write_text('{"mcpServers":{}}')
    command = ["claude", "-p", prompt, "--model", "sonnet", "--output-format", "stream-json", "--verbose", "--max-turns", "80", "--permission-mode", "acceptEdits",
               "--setting-sources", "project", "--strict-mcp-config", "--mcp-config", str(empty), "--disable-slash-commands", "--no-session-persistence",
               "--max-budget-usd", "6", "--allowedTools", *TOOLS]
    started = time.time()
    with open(log, "w") as out:
        try:
            done = subprocess.run(command, cwd=run, stdout=out, stderr=subprocess.STDOUT, timeout=1800, env={k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"})
            code = done.returncode
        except subprocess.TimeoutExpired:
            code = -9
    return {"exit": code, "seconds": round(time.time() - started)}


def transcript(log: Path) -> dict:
    """What the agent opened or ran, and what the session cost."""
    opened, commands, cost, turns, forbidden = set(), [], None, None, []
    for line in log.read_text(errors="ignore").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "assistant":
            for block in event["message"]["content"]:
                if block.get("type") != "tool_use":
                    continue
                args = json.dumps(block.get("input", {}))
                opened.update(DOC_PATTERN.findall(args))
                if block["name"] == "Bash":
                    commands.append(block["input"].get("command", ""))
                if FORBIDDEN.search(args):
                    forbidden.append(args[:160])
        elif event.get("type") == "result":
            cost, turns = event.get("total_cost_usd"), event.get("num_turns")
    return {"documents_opened": sorted(opened), "cost_usd": cost, "turns": turns, "forbidden": forbidden, "commands": len(commands)}


def collect(run: Path, task: str) -> dict:
    git("add", "-A", cwd=run)
    changed = git("diff", "--cached", "--name-only", cwd=run).decode().split()
    patch = git("diff", "--cached", "--no-color", cwd=run).decode(errors="ignore")
    patch = "\n".join(line for line in patch.splitlines() if not line.startswith("index "))   # no SHAs
    outside = [f for f in changed if not f.startswith(TASKS[task]["allowed"])]
    with LOCK:
        junit = WORK / "logs" / f"{run.name}-probe.xml"
        subprocess.run([PYTHON, "-m", "pytest", "-c", "pyproject.toml", "--rootdir", ".", str(PROBES / TASKS[task]["probe"]), "-q", "-p", "no:cacheprovider", f"--junitxml={junit}"],
                       cwd=run, capture_output=True, timeout=300)
        total = failed = 0
        if junit.exists():
            for case in ET.parse(junit).getroot().iter("testcase"):
                total += 1
                failed += any(child.tag in ("failure", "error") for child in case)
        suite = subprocess.run([PYTHON, "-m", "pytest", "-c", "pyproject.toml", "--rootdir", ".", "-q", "-p", "no:cacheprovider", "tests", "--deselect", BASELINE_FAILURE, "--deselect", TEXT_DEPENDENT],
                               cwd=run, capture_output=True, text=True, timeout=900)
    return {"changed": changed, "outside": outside, "patch": patch, "probes_total": total, "probes_failed": failed, "suite_ok": suite.returncode == 0, "suite_tail": suite.stdout[-400:]}


def one(task: str, cond: str, rep: int) -> dict:
    RESULTS.mkdir(parents=True, exist_ok=True)
    name = f"{task}-{cond}-{rep}"
    target = RESULTS / f"{name}.json"
    if target.exists():
        return json.loads(target.read_text())
    run = build(task, cond, rep)
    log = WORK / "logs" / f"{name}.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    session = run_session(run, TASKS[task]["prompt"], log)
    result = {"id": name, "task": task, "condition": cond, "rep": rep, "text_bytes": text_bytes(run), **session, **transcript(log), **collect(run, task)}
    result["invalid"] = bool(result["forbidden"])
    target.write_text(json.dumps(result, indent=1))
    print(f"{name}: probes {result['probes_total'] - result['probes_failed']}/{result['probes_total']} suite {result['suite_ok']} opened {result['documents_opened']} cost {result['cost_usd']}", flush=True)
    return result


def run_all(only: list[str] | None) -> None:
    jobs = [(t, c, r) for t in TASKS for c in CONDITIONS for r in range(1, REPLICATES + 1) if not only or f"{t}-{c}-{r}" in only]
    random.Random(20261207).shuffle(jobs)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda job: one(*job), jobs))


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "run"
    if command == "run":
        run_all(sys.argv[3:] if len(sys.argv) > 2 and sys.argv[2] == "--only" else None)
    else:
        import judge_report
        judge_report.main(command)
