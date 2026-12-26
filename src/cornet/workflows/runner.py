"""Running one workflow, unattended. Everything it needs from the app comes in through `Context`, so the decisions (locked, in use, over the daily limit, failed, changed) are tested without a Mac.

What it does, in order: check the text, decide whether to run now (locked screen, the person is using the Mac, daily limit, paused), build the request for the agent (the words, plus a note saying
nobody is there and what it may use), run it under its own policy, then deliver the result through the `#` steps and write the run to History."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from cornet.agent.prompts import WORKFLOW_NOTE
from cornet.workflows import catalog, outputs as out, store, syntax
from cornet.workflows.model import Workflow

IDLE_SECONDS = 120        # the person used the Mac this recently: a run that needs the screen waits
POSTPONE_SECONDS = 900


@dataclass
class Context:
    run_agent: Callable[[str, bool, dict], None]    # (request, needs the screen, policy): runs it through process() and returns when it is over
    said: Callable[[], list[str]]                   # what the agent said during the run (the sink)
    sinks: out.Sinks
    locked: Callable[[], bool]
    idle: Callable[[], float]
    stopped: Callable[[], bool]
    paused: Callable[[], bool] = lambda: False
    now: Callable[[], float] = time.time
    state: Callable = catalog.state                 # (kind, id) -> "ok" | "missing" | "excluded"
    label: Callable = catalog.label_of              # (kind, id) -> the current name
    path: Path | None = None                        # workflows.json (tests)
    runs: Path | None = None                        # run history folder (tests)
    alert: Callable[[str, str], None] = lambda title, body: None   # tells the person something about a run that did not happen (a Mac notification)
    screen_busy: Callable[[], bool] = lambda: False  # the person is using the screen: a step must not click or type over them


def request_for(workflow: Workflow, parsed: syntax.Parsed, ctx: Context, preview: bool) -> tuple[str, dict]:
    uses = syntax.uses(parsed)
    names = [ctx.label("app", a) or a for a in uses["apps"]] + [ctx.label("connector", c) or c for c in uses["connectors"]] + (["web search and pages"] if uses["web"] else [])
    steps = syntax.outputs(parsed)
    when = time.strftime("%A %-d %B %Y, %-I:%M %p %Z", time.localtime(ctx.now()))
    note = WORKFLOW_NOTE.format(name=workflow.name, when=when, allowed=", ".join(names) or "nothing but your own knowledge",
                                outputs="show it to the person" if preview else out.words(steps))
    policy = {"name": workflow.name, "mode": "read_only" if preview else workflow.policy, "apps": [ctx.label("app", a) or a for a in uses["apps"]], "bundle_ids": uses["apps"],
              "connectors": uses["connectors"], "connector_names": [ctx.label("connector", c) or c for c in uses["connectors"]], "web": uses["web"], "screen": uses["screen"], "wait_min": workflow.ask_timeout_min, "job": workflow.id, "screen_busy": ctx.screen_busy}
    return syntax.prompt_text(parsed) + note, policy


def execute(workflow: Workflow, trigger: str, ctx: Context, preview: bool = False) -> dict:
    """One run. Returns the record that was written to History: {"status": done | failed | stopped | waiting | postponed | skipped | missed, ...}."""
    started = ctx.now()
    record: dict = {"workflow": workflow.id, "name": workflow.name, "trigger": trigger, "started": started, "preview": preview, "status": "failed", "result": "", "outputs": []}
    parsed = syntax.parse(workflow.instructions)
    problems = [p for p in syntax.validate(parsed, ctx.state) if p.level == "error"]

    def finish(status: str, **more) -> dict:
        record.update(status=status, **more)
        record["ended"] = ctx.now()
        store.record_run(workflow.id, record, ctx.runs, now=started)
        current = store.get(workflow.id, ctx.path)
        if current is not None and not preview:
            current.last_run = {"at": started, "status": status, "summary": out.short(record["result"] or record.get("why", ""), 90), "hash": record.get("hash", current.last_run.get("hash", ""))}
            store.upsert(current, ctx.path)
        return record

    if problems:
        ctx.alert(workflow.name, "Did not run: " + problems[0].message)
        return finish("failed", why=" ".join(p.message for p in problems))
    if trigger == "schedule" and ctx.paused():
        return finish("skipped", why="workflows are paused")
    if trigger == "schedule" and store.runs_today(workflow.id, ctx.runs, now=started) >= workflow.max_runs_day:
        return finish("skipped", why="the daily limit of runs was reached")
    uses = syntax.uses(parsed)
    if uses["screen"] and ctx.locked():
        if workflow.run_on_unlock:
            ctx.alert(workflow.name, "Unlock your Mac to run this workflow.")
            return finish("waiting", why="the Mac is locked: it runs when you unlock it")
        return finish("missed", why="the Mac was locked")
    if uses["screen"] and trigger == "schedule" and ctx.idle() < IDLE_SECONDS:
        ctx.alert(workflow.name, "You are using the Mac: it will run in 15 minutes.")
        return finish("postponed", why="the person was using the Mac", retry_in=POSTPONE_SECONDS)
    request, policy = request_for(workflow, parsed, ctx, preview)
    error = ""
    try:
        ctx.run_agent(request, uses["screen"], policy)
    except Exception as problem:
        error = f"{type(problem).__name__}: {problem}"[:200]
    result = " ".join(s.strip() for s in ctx.said() if s.strip()).strip()
    status = "failed" if error else "stopped" if ctx.stopped() else "done" if result else "failed"
    record.update(result=result, error=error, hash=hashlib.sha256(result.encode()).hexdigest()[:16], policy=policy["mode"])
    steps = syntax.outputs(parsed)
    changed = record["hash"] != workflow.last_run.get("hash", "")
    if preview:
        pass
    elif status == "done" and workflow.only_if_changed and not changed:
        record["outputs"] = [{"name": s["name"], "status": "skipped", "note": "the result did not change"} for s in steps]
    elif status != "stopped":
        record["outputs"] = out.deliver(steps, workflow.name, result or error.split(": ", 1)[-1] or "Nothing came back.", status == "done", ctx.sinks, now=started)
    return finish(status)
