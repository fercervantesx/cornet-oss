"""One bounded improvement run, reviewed by a person like a PR. It never edits the app: it writes a report and a candidate overrides file.

    .venv/bin/python evals/improve.py [--rounds 3] [--runs 2] [--tasks id ...]

Round 0 scores the app as it is on the dev tasks. Each round then shows a model the failures and the fenced tunables (tunables.py: a few
hint texts and thresholds of intent.py, nothing else), takes its proposed overrides, runs the dev tasks in the VM with them and keeps the best
by (passes, then fewer model calls). At the end the best candidate and the baseline both run on the held-out tasks, which were never shown to
the proposer; a candidate that is not better there is reported as overfit. Cost is capped by --rounds and --runs.
Needs the eval VM up with the launcher at /tmp/k2.command (see the traps in evals/run.py) and the `claude` CLI for proposals."""

import json, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent)); sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
import run
from cornet.agent import tunables

HERE = Path(__file__).parent


def score(rows) -> tuple[int, int]:
    valid = [r for _, r in rows if not r.get("invalid")]
    return sum(r["pass"] for r in valid), -sum(r.get("calls", 0) for r in valid)


def evaluate(tasks, overrides: dict, runs: int):
    """Runs `tasks` in the VM with these overrides installed and the app restarted."""
    run.vm("cat > /tmp/tunables.json", stdin=json.dumps(overrides))
    run.vm("echo CORNET_TUNABLES=/tmp/tunables.json > /tmp/cornet-variant.env" if overrides else ": > /tmp/cornet-variant.env")
    run.restart_cornet()
    rows = []
    for task in tasks:
        for i in range(runs):
            rows.append((task["id"], run.run_task(task, i)))
    return rows


def digest(rows) -> str:
    lines = []
    for task_id, r in rows:
        if not r.get("invalid") and not r["pass"]:
            lines.append(f'- {task_id}: {r["error"] or r["answer"][:200]} (actions {r["actions"]}, {r.get("calls", 0)} model calls)')
    return "\n".join(lines) or "(no failures)"


def propose(failures: str, current: dict) -> dict:
    prompt = ("You tune a voice assistant that controls a Mac. You may change ONLY these settings and return JSON with just the keys you change.\n"
              f"Texts (<= {tunables.MAX_TEXT} chars; hints added to the agent's instructions): {', '.join(tunables.TEXTS)}.\n"
              f"Numbers and their allowed ranges: {json.dumps(tunables.NUMBERS)}.\n"
              "Current defaults are in intent.py (HINT_VAGUE, HINT_LONG, HINT_SHORT, LONG_AT, SHORT_AT, HINT_AT, the vague threshold).\n"
              f"Current overrides: {json.dumps(current)}\nFailures on the dev tasks:\n{failures}\n"
              "Change as little as possible, aimed at the failures. Reply with a JSON object only.")
    out = subprocess.run(["claude", "-p", prompt, "--model", "opus"], capture_output=True, text=True, timeout=300).stdout
    try:
        return tunables.clean(json.loads(out[out.index("{"):out.rindex("}") + 1]))
    except Exception:
        return {}


if __name__ == "__main__":
    args = sys.argv[1:]
    rounds = int(args[args.index("--rounds") + 1]) if "--rounds" in args else 3
    runs = int(args[args.index("--runs") + 1]) if "--runs" in args else 2
    by_id = {t["id"]: t for t in run.TASKS}
    chosen = [by_id[a] for a in args if a in by_id]
    dev = chosen or [t for t in run.TASKS if t.get("split") == "dev"]
    hold = [t for t in run.TASKS if t.get("split") == "holdout"]
    run.serve_fixtures()
    report = [f"# Improvement run {time.strftime('%Y-%m-%d %H:%M')}", f"dev tasks: {[t['id'] for t in dev]}, runs each: {runs}"]
    best, best_rows = {}, evaluate(dev, {}, runs)
    base_score = score(best_rows)
    report.append(f"baseline (dev): {base_score[0]} passed, {-base_score[1]} model calls")
    for n in range(1, rounds + 1):
        candidate = {**best, **propose(digest(best_rows), best)}
        if candidate == best:
            report.append(f"round {n}: no change proposed"); continue
        rows = evaluate(dev, candidate, runs)
        got = score(rows)
        report.append(f"round {n}: {json.dumps(candidate)}\n  -> {got[0]} passed, {-got[1]} calls ({'kept' if got > score(best_rows) else 'dropped'})")
        if got > score(best_rows):
            best, best_rows = candidate, rows
    if best:
        base_h, cand_h = score(evaluate(hold, {}, runs)), score(evaluate(hold, best, runs))
        report.append(f"held-out: baseline {base_h[0]} passed / {-base_h[1]} calls; candidate {cand_h[0]} passed / {-cand_h[1]} calls "
                      f"-> {'better, review the diff' if cand_h > base_h else 'NOT better: overfit, do not apply'}")
        (HERE / "candidate-tunables.json").write_text(json.dumps(best, indent=1, ensure_ascii=False))
        report.append("candidate written to evals/candidate-tunables.json; apply by hand to intent.py defaults after review")
    else:
        report.append("no candidate beat the baseline")
    run.vm(": > /tmp/cornet-variant.env"); run.restart_cornet()
    (HERE / "improve-report.md").write_text("\n".join(report) + "\n")
    print("\n".join(report))
