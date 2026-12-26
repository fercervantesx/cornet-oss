import threading
import time
from types import SimpleNamespace

from cornet.loop import jobs
from cornet.loop.job_host import JobHost
from cornet.loop.project_runs import ProjectMixin
from cornet.loop.request import foreground
from cornet.projects import model, store, voice


class Loop(ProjectMixin):
    foreground_requests = 0

    def __init__(self):
        self.state = {"lang": "en", "card": False, "said": False, "run_policy": None}
        self.settings = {"language": "auto"}
        self.events, self.told, self.said, self.exchange_notes = [], [], [], []
        self.remote_server, self.ask_ui = None, None
        self.jobs = jobs.JobManager()
        self.screen_busy = lambda: False

    def notify_person(self, title, body):
        self.told.append((title, body))

    def say(self, text, lang=""):
        self.said.append(text)

    def drain_speech(self):
        pass

    def run_on_main(self, fn, *args):
        return fn(*args)


def wait_for(check, seconds=3.0):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


def test_a_project_runs_on_its_own_thread_gets_steered_and_leaves_a_note_for_the_persons_conversation(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DIR", tmp_path)
    monkeypatch.setattr(ProjectMixin, "reveal", staticmethod(lambda folder: None))
    gate_open, seen = threading.Event(), []
    replies = ['[{"title": "Make", "brief": "make it"}, {"title": "Check", "brief": "check it"}]', "DONE: made 3 files", "DONE: all fine"]

    def fake_step(self, request, screen, policy):
        seen.append((threading.current_thread().name, request, bool(self.cornet)))
        self.sink.clear()
        if len(seen) == 2:
            gate_open.wait(3)   # the first real step waits, so the person can steer it
        self.sink.append(replies.pop(0))
    monkeypatch.setattr(JobHost, "run_step", fake_step)
    loop = Loop()
    project = model.Project("pr_1", "make a whole library of sounds", name="Sounds", created=1.0)
    store.save(project)
    loop.run_project({"id": "pr_1"})
    assert wait_for(lambda: len(seen) == 2) and seen[0][0] == "job-pr_1"                                  # on the job's own thread
    assert loop.project_steer("make them shorter") and store.get("pr_1").guidance == ["make them shorter"]
    gate_open.set()
    assert wait_for(lambda: not loop.jobs.running())
    done = store.get("pr_1")
    assert done.status == "done" and "make them shorter" in seen[2][1]                                      # the later step was told
    assert loop.exchange_notes and "files" in loop.exchange_notes[0][1] and loop.said == ["The project is finished."]


def test_cancelling_a_running_project_ends_it_as_cancelled_not_paused(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DIR", tmp_path)
    monkeypatch.setattr(ProjectMixin, "reveal", staticmethod(lambda folder: None))
    entered = threading.Event()

    def slow_step(self, request, screen, policy):
        self.sink.clear()
        if "JSON array" in request:
            self.sink.append('[{"title": "One", "brief": "x"}, {"title": "Two", "brief": "y"}]')
            return
        entered.set()
        self.job.stop.wait(3)
    monkeypatch.setattr(JobHost, "run_step", slow_step)
    loop = Loop()
    loop.cornet = SimpleNamespace(note_exchange=lambda q, a: None)
    store.save(model.Project("pr_2", "g", name="G", created=1.0))
    loop.run_project({"id": "pr_2"})
    assert entered.wait(3)
    loop.state["lang"] = "en"
    assert loop.project_command("cancel the project") is True
    assert wait_for(lambda: not loop.jobs.running()) and store.get("pr_2").status == "cancelled"


def test_the_persons_own_requests_are_counted_and_a_jobs_are_not():
    class Host:
        foreground_requests = 0

        @foreground
        def process(self, seen):
            seen.append(self.foreground_requests)

    person, job, seen = Host(), Host(), []
    job.parent = object()
    person.process(seen)
    job.process(seen)
    assert seen == [1, 0] and person.foreground_requests == 0


def test_stop_and_steer_are_understood_by_voice():
    assert voice.parse("stop the project") == "stop" and voice.parse("pause my job") == "stop" and voice.parse("stop") is None
    assert voice.steer_text("tell the project to make them shorter") == "make them shorter" and voice.steer_text("for the project, no drones") == "no drones" and voice.steer_text("open Mail") is None
