"""Projects in the main loop: a big request becomes a project at once, runs step by step on a job thread of its own (loop/jobs.py), and can be stopped, resumed, cancelled and steered."""

from __future__ import annotations

import time

from cornet.error_log import log_exception
from cornet.loop.job_host import JobHost
from cornet.projects import model, report, runner, store, voice
from cornet.projects import voice as project_voice


class ProjectMixin:
    """Start, run and look after projects. The agent runs each step through workflow_agent (loop/workflow_runs.py): fresh context, nothing of the person's touched."""

    def start_project(self, goal: str) -> None:
        project = model.Project(model.new_id(), goal, name=goal.strip().split("\n")[0][:60], created=time.time())
        self.started_from_card = bool(self.state.get("card") and self.ask_ui is not None)
        store.save(project)
        store.journal(project.id, "started", goal=goal[:200])
        self.events.put({"type": "project", "id": project.id, "card": self.started_from_card})

    def resume_projects(self) -> None:
        """At launch: a project that was running when the app quit carries on (a paused one waits for the person to say so)."""
        for project in store.load_all():
            if project.status in ("running", "planning"):
                self.events.put({"type": "project", "id": project.id})

    def run_project(self, event: dict) -> None:
        """Starts the project on a job thread of its own (loop/jobs.py): the loop stays free for the person's own requests."""
        project = store.get(event["id"])
        if project is None or project.status in ("done", "cancelled", "failed"):
            return
        started = self.jobs.start("project", project.id, project.name or project.goal[:60], lambda job: self.project_job(job, project, bool(event.get("card"))))
        if isinstance(started, str):
            self.notify_person(project.name or "Project", f"Not started: {started}.")

    def project_job(self, job, project: model.Project, card: bool) -> None:
        """On the job's thread: the plan and its steps, each a fresh conversation on this job's own agent."""
        job.project, job.card = project, card
        host = job.host = JobHost(self, job, {})
        host.work_fixed = store.folder(project.id) / "work"
        ctx = runner.Context(run_agent=host.run_step, said=lambda: list(host.sink), stopped=job.stop.is_set, notify=self.notify_person, progress=lambda p: self.job_update(job, p), screen_busy=self.screen_busy, uncertain=self.uncertain_actions)
        try:
            project = runner.execute(project, ctx)
        except Exception as problem:
            log_exception("project")
            project.status, project.note = "paused", f"{type(problem).__name__}: {problem}"[:200]
            store.save(project)
        self.project_outcome(project, card)

    @staticmethod
    def uncertain_actions(project_id: str) -> list[str]:
        """Actions of this project that were started and have no outcome (the app quit in the middle of them), said in words for the next step. They are closed in the ledger as "effect unknown" so each is reported once."""
        from cornet.agent import gate, ledger
        found = ledger.unfinished(project_id, acting=gate.ACTIONS)
        for row in found:
            ledger.record("failed", row["tool"], {}, project_id, row["call"], why="interrupted before it finished: effect unknown")
        return [f"{row['tool']} ({', '.join(f'{k}={v}' for k, v in row['about'].items() if k != 'args')})" for row in found]

    def project_outcome(self, project: model.Project, card: bool = False) -> None:
        """Said and shown when a project ends or pauses, with a conclusion on the phone and (when the person is not in the middle of a request) the card or their voice: a quiet notch
        and "ready" must never be all the person gets."""
        lang = self.state["lang"] if self.state["lang"] in ("en", "es") else "en"
        out = store.folder(project.id) / "work" / "out"
        text = report.conclusion(project, out)
        if project.status == "done":
            line = {"en": "The project is finished.", "es": "El proyecto ha terminado."}[lang]
            self.run_on_main(self.reveal, out)
        elif project.status == "paused":
            line = {"en": "The project is paused.", "es": "El proyecto está en pausa."}[lang]
        else:
            line = {"en": "The project stopped.", "es": "El proyecto se detuvo."}[lang]
        self.exchange_notes.append(("(the project you ran for me)", text + f"\nThe files are in {out}."))   # the person's own conversation learns it at their next request
        if self.remote_server is not None and self.remote_server.connected():
            self.remote_server.notify("transcript", role="cornet", text=text)   # the phone gets the whole conclusion as a message
        if self.foreground_requests:   # the person is in the middle of something else: a notification, not a voice over it
            self.notify_person(project.name or "Project", line)
            return
        self.state["said"] = False
        if card and self.ask_ui is not None:
            self.run_on_main(self.ask_ui.show_answer, text, 0.0, True)
        else:
            self.say(line, lang)
        self.drain_speech()

    @staticmethod
    def reveal(folder) -> None:
        from AppKit import NSWorkspace
        from Foundation import NSURL
        NSWorkspace.sharedWorkspace().activateFileViewerSelectingURLs_([NSURL.fileURLWithPath_(str(folder))])

    # --- watching it and steering it ---------------------------------------------------------------------------------------

    def job_push(self, job, title: str, steps: list) -> None:
        if self.remote_server is not None:
            self.remote_server.notify("progress", title=title, steps=steps, feed=list(job.feed[-12:]))

    def job_update(self, job, project: model.Project) -> None:
        """The plan changed (a step began or ended): the phone and the card show it."""
        steps = [{"title": s.title, "status": s.status} for s in project.steps]
        self.job_push(job, project.name or project.goal[:60], steps)
        if job.card and self.ask_ui is not None and project.steps:
            self.run_on_main(self.ask_ui.show_plan, [s.title for s in project.steps], sum(s.status in ("done", "skipped") for s in project.steps))

    def job_activity(self, job, line: str) -> None:
        """One thing a running job just did ("Running Python to…"): kept, sent to the phone, and shown on the card it was started from."""
        job.feed = (job.feed + [line])[-40:]
        project = job.project
        self.job_push(job, project.name if project is not None else job.name, [{"title": s.title, "status": s.status} for s in project.steps] if project is not None else [])
        if job.card and self.ask_ui is not None:
            self.run_on_main(self.ask_ui.show_activity, line)

    def project_job_for(self, name: str = ""):
        """The running project job a message is for: the one named, else the only (or latest) one."""
        running = [j for j in self.jobs.running("project") if j.project is not None]
        named = [j for j in running if name and name.lower() in (j.name or "").lower()]
        return (named or running or [None])[-1]

    def project_steer(self, text: str, name: str = "") -> bool:
        """A message for a running project (from the job sheet on the phone, or "tell the project to…"): kept as guidance for every later step and handed to the running one now."""
        job = self.project_job_for(name)
        if job is None or not text.strip():
            return False
        project = job.project
        project.guidance = (project.guidance + [text.strip()[:500]])[-20:]
        store.save(project)
        store.journal(project.id, "guidance", text=text.strip()[:200])
        if job.host is not None and job.host.cornet is not None:
            job.host.cornet.steer(text.strip())
        return True

    def project_command(self, question: str) -> bool:
        """"resume the project", "cancel the project", "how is the project going": handled here, without the agent."""
        said = project_voice.steer_text(question)
        what = "steer" if said else project_voice.parse(question)
        if what is None or self.state.get("run_policy"):
            return False
        projects = store.load_all()
        project = voice.latest(projects, ("running", "planning", "paused") if what != "status" else model.STATUSES)
        lang = self.state["lang"] if self.state["lang"] in ("en", "es") else "en"
        if what == "steer":
            line = {"en": "Got it, the project will follow that.", "es": "Entendido, el proyecto lo seguirá."}[lang] if self.project_steer(said) else {"en": "No project is running.", "es": "No hay ningún proyecto en marcha."}[lang]
        elif what == "stop":
            line = {"en": "Stopped.", "es": "Detenido."}[lang] if self.jobs.stop() else {"en": "Nothing is running.", "es": "No hay nada en marcha."}[lang]
        elif what == "resume" and project is not None and project.status == "paused":
            self.events.put({"type": "project", "id": project.id})
            line = {"en": "Resuming the project.", "es": "Reanudando el proyecto."}[lang]
        elif what == "cancel" and project is not None:
            running = self.project_job_for(project.name)
            if running is not None and running.project is not None:
                running.project.cancel = True   # the job thread ends it as cancelled when its step stops
                self.jobs.stop(project.id)
            else:
                project.status, project.note = "cancelled", "Cancelled."
                store.save(project)
            line = {"en": "Project cancelled.", "es": "Proyecto cancelado."}[lang]
        else:
            line = voice.status_line(project)
        self.state["said"] = False
        self.say(line, lang)
        self.cornet.note_exchange(question, line)
        self.drain_speech()
        return True
