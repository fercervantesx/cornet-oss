"""Workflows for VoiceLoop (voice_loop.py): the clock that starts them, and the run itself on a job thread. A run is a request that nobody is at the Mac for: it has its own agent
(the person's conversation is never touched), its own policy (what it may use, how approvals go), and says nothing aloud or on the card: what it says is collected and delivered by the
workflow's own `#` steps (workflows/runner.py)."""

import threading

from PIL import Image

from cornet.app.notify import Notifier
from cornet.error_log import log_exception
from cornet.loop.job_host import JobHost
from cornet.loop.jobs import JobManager
from cornet.tools import screenstate
from cornet.workflows import bus, catalog, outputs, runner, scheduler, store, voice

RUN_SECONDS = 4 * 3600   # a run still going after four hours is stopped, as by Esc: a ceiling against a loop, not a limit on work (Stop is the limit)
SCREEN_QUIET = 10   # seconds without input before a job may use the screen
BLANK_MONITOR = {"left": 0, "top": 0, "width": 64, "height": 64, "scale": 1, "index": 1}


def blank_capture():
    """For a workflow that uses no app: the model gets a small empty picture each round, and nothing of the screen."""
    return Image.new("RGB", (64, 64), (255, 255, 255)), dict(BLANK_MONITOR)


class WorkflowMixin:
    """The clock and the run."""

    notifier: Notifier | None = None

    def start_workflows(self) -> None:
        from cornet.agent import ledger
        ledger.prune()   # rows older than ledger.KEEP_DAYS go
        self.notifier = Notifier(self.notices, self.run_on_main)
        clock = scheduler.Scheduler(self.events.put, self.workflow_missed, screenstate.screen_locked, lambda: bool(self.get_settings().get("workflows_paused")))
        clock.start()
        self.workflow_clock = clock
        self.jobs = JobManager(self.job_changed)
        bus.post, bus.notifier, bus.stop_jobs = self.events.put, self.notifier, lambda: self.jobs.stop()   # the windows reach the loop through these (workflows/bus.py)

    def screen_busy(self) -> bool:
        """Whether the person is using the screen: their own request is running, or they touched the keyboard or mouse in the last few seconds. A job does not click or type then."""
        return self.foreground_requests > 0 or screenstate.idle_seconds() < SCREEN_QUIET

    def workflow_command(self, question: str) -> bool:
        """"Open my workflows", "run the morning meetings", "turn off weekly report": done here, without the agent (workflows/voice.py). True when it was one of those."""
        if self.state.get("run_policy"):
            return False
        command = voice.parse(question)
        if command is None:
            return False
        lang = self.state["lang"] if self.state["lang"] in ("en", "es") else "en"
        name = command.workflow.name if command.workflow else ""
        if command.what == "open" or command.what == "on":
            (bus.open_settings or (lambda: None))()
            line = {"open": {"en": "Here are your workflows.", "es": "Aquí están tus workflows."}, "on": {"en": f"Turn {name} on in the Workflows window.", "es": f"Activa {name} en la ventana de Workflows."}}[command.what][lang]
        elif command.what == "run":
            bus.run(command.workflow.id, "voice")
            line = {"en": f"Running {name}.", "es": f"Ejecutando {name}."}[lang]
        else:
            command.workflow.enabled = False
            store.upsert(command.workflow)
            line = {"en": f"{name} is off.", "es": f"{name} está desactivado."}[lang]
        self.state["said"] = False
        self.say(line, lang)
        self.cornet.note_exchange(question, line)
        self.drain_speech()
        return True

    def workflow_missed(self, workflow, when) -> None:
        """A scheduled time that passed while the Mac was off or asleep for longer than the workflow allows: said once, recorded."""
        store.record_run(workflow.id, {"workflow": workflow.id, "name": workflow.name, "trigger": "schedule", "started": when.timestamp(), "status": "missed", "why": "the Mac was off or asleep", "result": "", "outputs": []})
        self.notify_person(workflow.name, "Missed: the Mac was off or asleep at the scheduled time.")

    def workflow_context(self, host, job) -> runner.Context:
        def phone(title: str, body: str) -> bool:
            if self.remote_server is None or not self.remote_server.connected():
                return False
            self.remote_server.notify("notice", id=f"workflow-{abs(hash(title + body)) % 10**8}", text=f"{title}: {body}", ask=False)
            return True

        def copy(text: str) -> None:
            def put() -> None:
                from AppKit import NSPasteboard, NSPasteboardTypeString
                board = NSPasteboard.generalPasteboard()
                board.clearContents()
                board.setString_forType_(text, NSPasteboardTypeString)
            self.run_on_main(put)

        sinks = outputs.Sinks(notify=self.notify_person, phone=phone, copy=copy, speak=lambda text: self.speech.put(text, self.speech_language(""), threading.Event()))
        return runner.Context(run_agent=host.run_step, said=lambda: list(host.sink), sinks=sinks, locked=screenstate.screen_locked, idle=screenstate.idle_seconds,
                              stopped=job.stop.is_set, paused=lambda: bool(self.get_settings().get("workflows_paused")), alert=self.notify_person, screen_busy=self.screen_busy)

    def run_workflow(self, event: dict) -> None:
        """One workflow, started by the clock, by the person, or by their voice: it runs on a job thread of its own (loop/jobs.py), so the loop stays free."""
        workflow = store.get(event["id"])
        if workflow is None:
            return
        started = self.jobs.start("workflow", workflow.id, workflow.name, lambda job: self.workflow_job(job, workflow, event))
        if isinstance(started, str):
            self.notify_person(workflow.name, f"Not started: {started}.")
            if event.get("done") is not None:
                event["done"].put({"status": "skipped", "why": started, "result": ""})

    def workflow_job(self, job, workflow, event: dict) -> None:
        """On the job's thread: the run, with its own agent and its own stop."""
        host = job.host = JobHost(self, job, {})
        timer = threading.Timer(RUN_SECONDS, job.stop.set)
        timer.daemon = True
        timer.start()
        try:
            record = runner.execute(workflow, event.get("trigger", "manual"), self.workflow_context(host, job), preview=bool(event.get("preview")))
        except Exception as problem:
            log_exception("workflow")
            record = {"status": "failed", "why": f"{type(problem).__name__}: {problem}"[:200]}
        finally:
            timer.cancel()
        if record.get("status") == "postponed":
            scheduler.retry_later(self.events.put, workflow.id, record.get("retry_in", runner.POSTPONE_SECONDS))
        done = event.get("done")
        if done is not None:
            done.put(record)

    def job_changed(self, jobs: list) -> None:
        """The jobs running changed: the notch and the phone show the work, or that it is over."""
        if jobs:
            self.status("working: " + (jobs[0].name if len(jobs) == 1 else f"{len(jobs)} jobs"))
        else:
            self.status("working-end")


__all__ = ["WorkflowMixin", "catalog"]
