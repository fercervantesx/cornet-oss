"""One project run: plan it once, then do its steps one at a time, each with a fresh agent context, saving after every change so a restart carries on where it was.

Pure, like workflows/runner.py: everything it touches (the agent, the clock, the stop signal, notifying the person) comes in through `Context`, so it is tested without a Mac."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Callable

from cornet.agent.prompts import PROJECT_PLAN, PROJECT_STEP
from cornet.projects import model, store

MAX_STEPS = 12
MAX_ATTEMPTS = 2        # a step that is blocked is tried once more with the reason, then skipped
STALL = 3               # steps in a row that did not finish: the project pauses and says so
CEILING_HOURS = 12      # a runaway ceiling, not a limit on work (Stop is the limit)
OPEN_POLICY = {"mode": "ask_phone", "open": True, "apps": [], "bundle_ids": [], "connectors": [], "connector_names": [], "web": True, "screen": True, "wait_min": 15}


@dataclass
class Context:
    run_agent: Callable[[str, bool, dict], None]    # (request, uses_screen, policy): one agent run with a fresh context
    said: Callable[[], list]                         # what the agent said in the run that just ended
    stopped: Callable[[], bool]                      # Stop, Esc or the talk key
    notify: Callable[[str, str], None]               # a notification (and the phone) for the person
    uncertain: Callable[[str], list[str]] = lambda project_id: []   # actions started before an interruption whose result is unknown (the ledger)
    screen_busy: Callable[[], bool] = lambda: False   # the person is using the screen: a step must not click or type
    progress: Callable[[model.Project], None] = lambda project: None   # told after every change (the phone and the card show it)
    now: Callable[[], float] = time.time
    root: object = None                              # the projects folder (tests)


def parse_plan(text: str) -> list[dict]:
    """The steps in the planner's reply: the first JSON array in it, each with a title. [] when there is none."""
    match = re.search(r"\[.*\]", text, re.DOTALL)
    if not match:
        return []
    try:
        items = json.loads(match.group(0))
    except ValueError:
        return []
    return [{"title": str(i["title"]).strip()[:120], "brief": str(i.get("brief", "")).strip()[:1500]} for i in items if isinstance(i, dict) and str(i.get("title", "")).strip()][:MAX_STEPS]


def result_of(said: list) -> tuple[str, str]:
    """("DONE" or "BLOCKED" or "", the rest) from the last thing the step said."""
    for line in reversed([str(s).strip() for s in said]):   # the last thing it said that starts with the verdict (a step may say more after, or before)
        match = re.match(r"^\W*(DONE|BLOCKED)\W*:?\s*(.*)$", line, re.DOTALL | re.IGNORECASE)
        if match:
            return match.group(1).upper(), match.group(2).strip()[:600]
    return "", (str(said[-1]).strip()[:600] if said else "")


def halt(project: model.Project, note: str) -> None:
    """Stopped: paused (it can be resumed), or cancelled when the person said to drop it."""
    project.status, project.note = ("cancelled", "Cancelled.") if project.cancel else ("paused", note)


def brief_for(project: model.Project, step: model.Step, uncertain: list[str] | tuple = ()) -> str:
    plan = "\n".join(f"{'✓' if s.status == 'done' else '→' if s.id == step.id else '-'} {s.id}. {s.title}" for s in project.steps)
    done = "\n".join(f"{s.id}. {s.summary}" for s in project.steps if s.summary and s.status in ("done", "skipped"))[-2500:] or "(nothing yet)"
    guidance = ("\nWhat the person has told you since you started (follow it; where it differs from the plan, it wins):\n" + "\n".join(f"- {g}" for g in project.guidance) + "\n") if project.guidance else ""
    unknown = ("\nThese actions were started before an interruption and nobody knows whether they finished. Look at the current state before you repeat any of them:\n" + "\n".join(f"- {u}" for u in uncertain) + "\n") if uncertain else ""
    return PROJECT_STEP.format(goal=project.goal, plan=plan, guidance=guidance, uncertain=unknown, done=done, n=step.id, total=len(project.steps), title=step.title, brief=step.brief or step.title)


def execute(project: model.Project, ctx: Context) -> model.Project:
    """Runs the project to its end, a pause or a failure, and returns it (also saved). Calling it again on a paused project carries on."""
    def save(what: str, **fields) -> None:
        store.save(project, ctx.root)
        store.journal(project.id, what, ctx.root, **fields)
        ctx.progress(project)

    started = ctx.now()
    project.status = "running"
    if not project.steps:
        ctx.run_agent(project.goal + PROJECT_PLAN, False, {**OPEN_POLICY, "name": project.name or project.goal[:60], "job": project.id, "screen_busy": ctx.screen_busy})
        planned = parse_plan("\n".join(map(str, ctx.said())))
        if ctx.stopped():
            halt(project, "Stopped while planning.")
            save("paused")
            return project
        if not planned:   # a plan that did not come back as a list: the whole goal is one step, which is still a run
            planned = [{"title": project.goal[:80], "brief": project.goal}]
        project.steps = [model.Step(i + 1, p["title"], p["brief"]) for i, p in enumerate(planned)]
        save("planned", steps=len(project.steps))
    misses = 0
    for step in project.steps:
        if step.status in ("done", "skipped"):
            continue
        while step.status not in ("done", "skipped"):
            if ctx.stopped():
                halt(project, f"Stopped at step {step.id} of {len(project.steps)}.")
                save("paused", step=step.id)
                return project
            if ctx.now() - started > CEILING_HOURS * 3600:
                halt(project, f"Paused after {CEILING_HOURS} hours.")
                save("ceiling")
                return project
            step.status, step.attempts = "running", step.attempts + 1
            save("step_start", step=step.id, attempt=step.attempts)
            ctx.run_agent(brief_for(project, step, ctx.uncertain(project.id)), False, {**OPEN_POLICY, "name": project.name or project.goal[:60], "job": project.id, "screen_busy": ctx.screen_busy})   # no screenshots: Python, files and the web (a step that watched the screen judged itself by unrelated windows)
            verdict, text = result_of(ctx.said())
            if ctx.stopped() and verdict != "DONE":   # a step that finished before Stop was pressed counts; one that was cut short is run again
                step.status = "pending"
                halt(project, f"Stopped at step {step.id} of {len(project.steps)}.")
                save("paused", step=step.id)
                return project
            if verdict == "DONE":
                step.status, step.summary, misses = "done", text, 0
            else:
                misses += 1
                step.summary = (f"Blocked: {text}" if text else "No result.")
                step.status = "skipped" if step.attempts >= MAX_ATTEMPTS else "pending"
            save("step_end", step=step.id, verdict=verdict or "none")
            if misses >= STALL:
                project.status, project.note = "paused", f"{STALL} steps in a row did not finish; it needs a look. {step.summary}"[:300]
                save("stalled")
                ctx.notify(project.name or "Project", project.note)
                return project
    done = [s for s in project.steps if s.status == "done"]
    project.status, project.finished = ("done" if done else "failed"), ctx.now()
    project.summary = "\n".join(f"{s.id}. {s.title}: {s.summary}" for s in project.steps)
    project.note = f"{len(done)} of {len(project.steps)} steps done." + ("" if len(done) == len(project.steps) else " The rest could not be finished: see the summary.")
    save("finished")
    ctx.notify(project.name or "Project finished", project.note)
    return project
