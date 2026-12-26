"""The blinded judge over the diffs, and the scorecard with the pre-registered prune rule (PREREGISTRATION.md)."""

from __future__ import annotations

import json
import random
import statistics
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import harness
from tasks import TASKS

RUBRIC = """You are grading one change to a Python code base, from its task description and its diff alone. You do not know how it was made. Score each part as an integer:
- fits (0 to 8): the change uses the repository's own helpers and patterns (it extends what is there instead of duplicating it) and puts code where the surrounding code puts such things.
- tests (0 to 6): the tests it adds are meaningful: they would fail if the feature broke, and cover the edge cases the task implies (other wording, empty cases, the neighbouring behaviour that must not change). Padding and tests that only restate the code score low.
- minimal (0 to 4): it does what was asked and nothing else: no unrelated edits, no reformatting, no new abstractions nobody needs.
- bloat (0 to 2): comments and docstrings are short and say why, not what; no new documents.
An empty diff scores 0 everywhere. Reply with ONLY a JSON object: {"fits": n, "tests": n, "minimal": n, "bloat": n, "note": "one sentence"}."""


def judge_one(item: dict) -> dict:
    prompt = f"{RUBRIC}\n\n# Task given to the author\n{item['task_prompt']}\n\n# The diff\n```diff\n{item['patch'][:60000]}\n```"
    empty = harness.WORK / "empty-mcp.json"
    cwd = harness.WORK / "judge-cwd"
    cwd.mkdir(parents=True, exist_ok=True)
    done = subprocess.run(["claude", "-p", prompt, "--model", "opus", "--max-turns", "1", "--setting-sources", "project", "--strict-mcp-config", "--mcp-config", str(empty),
                           "--disable-slash-commands", "--no-session-persistence", "--output-format", "text"], cwd=cwd, capture_output=True, text=True, timeout=600)
    text = done.stdout
    start, end = text.find("{"), text.rfind("}")
    try:
        parsed = json.loads(text[start:end + 1])
        return {"label": item["label"], **{k: int(parsed[k]) for k in ("fits", "tests", "minimal", "bloat")}, "note": str(parsed.get("note", ""))[:200]}
    except (ValueError, KeyError):
        return {"label": item["label"], "fits": 0, "tests": 0, "minimal": 0, "bloat": 0, "note": "UNPARSED: " + text[:120]}


def judge() -> None:
    runs = [json.loads(p.read_text()) for p in sorted(harness.RESULTS.glob("*.json"))]
    runs = [r for r in runs if r["rep"] >= 1 and not r.get("invalid")]
    labels = [f"R{n:02d}" for n in range(len(runs))]
    random.Random(7).shuffle(labels)
    key = {r["id"]: label for r, label in zip(runs, labels)}
    items = [{"label": key[r["id"]], "task_prompt": TASKS[r["task"]]["prompt"], "patch": r["patch"]} for r in runs]   # no condition, branch, SHA or message
    with ThreadPoolExecutor(max_workers=3) as pool:
        graded = {g["label"]: g for g in pool.map(judge_one, items)}
    (harness.WORK / "judged.json").write_text(json.dumps({"key": key, "graded": graded}, indent=1))
    print(f"judged {len(graded)} diffs")


def score(run: dict, judged: dict) -> dict:
    label = judged["key"].get(run["id"])
    grade = judged["graded"].get(label, {})
    probes = 50 * (run["probes_total"] - run["probes_failed"]) / run["probes_total"] if run["probes_total"] else 0
    parts = {"probes": probes, "suite": 20 if run["suite_ok"] else 0, "scope": max(0, 10 - 3 * len(run["outside"])), "judge": sum(grade.get(k, 0) for k in ("fits", "tests", "minimal", "bloat"))}
    return {**parts, "total": sum(parts.values())}


def report() -> str:
    judged = json.loads((harness.WORK / "judged.json").read_text())
    runs = [json.loads(p.read_text()) for p in sorted(harness.RESULTS.glob("*.json"))]
    runs = [r for r in runs if r["rep"] >= 1]
    for r in runs:
        r["score"] = score(r, judged)
    lines = ["# Text ablation: scorecard", "", f"{len(runs)} runs, {sum(bool(r.get('invalid')) for r in runs)} invalid (reached the harness).", "",
             "| condition | text (bytes) | median (all 6) | mean | min..max | " + " | ".join(f"median {t}" for t in TASKS) + " | mean cost | mean turns |", "|---|---|---|---|---|" + "---|" * (len(TASKS) + 2)]
    medians = {}
    for cond in harness.CONDITIONS:
        mine = [r for r in runs if r["condition"] == cond and not r.get("invalid")]
        totals = [r["score"]["total"] for r in mine]
        if not totals:
            continue
        medians[cond] = statistics.median(totals)
        per_task = [statistics.median([r["score"]["total"] for r in mine if r["task"] == t] or [0]) for t in TASKS]
        cost = statistics.mean([r["cost_usd"] or 0 for r in mine])
        turns = statistics.mean([r["turns"] or 0 for r in mine])
        lines.append(f"| {cond} | {mine[0]['text_bytes']} | {medians[cond]:.1f} | {statistics.mean(totals):.1f} | {min(totals):.0f}..{max(totals):.0f} | " + " | ".join(f"{m:.1f}" for m in per_task) + f" | ${cost:.2f} | {turns:.0f} |")
    lines += ["", "## Components (mean per condition)", "", "| condition | probes /50 | suite /20 | scope /10 | judge /20 |", "|---|---|---|---|---|"]
    for cond in harness.CONDITIONS:
        mine = [r for r in runs if r["condition"] == cond and not r.get("invalid")]
        if mine:
            lines.append(f"| {cond} | " + " | ".join(f"{statistics.mean([r['score'][k] for r in mine]):.1f}" for k in ("probes", "suite", "scope", "judge")) + " |")
    lines += ["", "## Prune rule (a larger text set is kept only if its median beats the next smaller kept set's by at least 2.0)", ""]
    kept = ["C"]
    for cond in ("B", "A", "O"):
        if cond in medians and "C" in medians:
            gain = medians[cond] - medians[kept[-1]]
            keep = gain >= 2.0
            lines.append(f"- {cond} vs {kept[-1]}: {medians[cond]:.1f} - {medians[kept[-1]]:.1f} = {gain:+.1f} -> {'KEEP ' + cond if keep else 'DROP ' + cond}")
            if keep:
                kept.append(cond)
    lines += ["", f"Smallest set that passes: **{kept[-1]}**.", "", "## Documents opened (runs in which each was read or named in a command)", ""]
    opened: dict[str, list[str]] = {}
    for r in runs:
        for doc in r["documents_opened"]:
            opened.setdefault(doc, []).append(r["id"])
    for doc, ids in sorted(opened.items()):
        lines.append(f"- `{doc}`: {len(ids)} runs ({', '.join(sorted({i.split('-')[-2] for i in ids}))})")
    lines += ["", "## Per-run", "", "| run | total | probes | suite | scope | judge | opened | turns | cost |", "|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(runs, key=lambda r: r["id"]):
        s = r["score"]
        lines.append(f"| {r['id']} | {s['total']:.0f} | {s['probes']:.0f} | {s['suite']} | {s['scope']} | {s['judge']} | {len(r['documents_opened'])} | {r['turns']} | ${(r['cost_usd'] or 0):.2f} |")
    return "\n".join(lines) + "\n"


def main(command: str) -> None:
    if command == "judge":
        judge()
    elif command == "report":
        text = report()
        (Path(__file__).resolve().parent / "RESULTS.md").write_text(text)
        print(text)
