import threading
import time
from types import SimpleNamespace

from cornet.loop import jobs
from cornet.loop.job_host import JobHost
from cornet.loop.state import INTERRUPT


def wait_for(check, seconds=3.0):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


def test_jobs_run_on_their_own_threads_each_with_its_own_stop_and_one_per_key():
    seen, changes = [], []
    manager = jobs.JobManager(lambda running: changes.append(len(running)))
    release = threading.Event()

    def work(job):
        seen.append(threading.current_thread().name)
        release.wait(3)

    first = manager.start("project", "pr_1", "One", work)
    second = manager.start("workflow", "wf_1", "Two", work)
    assert isinstance(first, jobs.Job) and isinstance(second, jobs.Job)
    assert isinstance(manager.start("project", "pr_1", "One again", work), str)                          # one job per key
    assert wait_for(lambda: len(seen) == 2) and {n for n in seen} == {"job-pr_1", "job-wf_1"}
    assert manager.stop("pr_1") == 1 and first.stop.is_set() and not second.stop.is_set() and not INTERRUPT.is_set()   # the person's Esc is a different signal
    release.set()
    assert wait_for(lambda: not manager.running()) and changes[0] == 1 and changes[-1] == 0


def test_no_more_than_the_limit_run_at_once_and_a_crash_ends_only_that_job():
    manager = jobs.JobManager()
    hold = threading.Event()
    started = [manager.start("project", f"p{i}", "x", lambda job: hold.wait(3)) for i in range(jobs.MAX_JOBS)]
    assert all(isinstance(j, jobs.Job) for j in started) and "already running" in manager.start("project", "extra", "x", lambda job: None)
    hold.set()
    assert wait_for(lambda: not manager.running())
    manager.start("workflow", "boom", "x", lambda job: 1 / 0)
    assert wait_for(lambda: not manager.running()) and isinstance(manager.start("workflow", "after", "x", lambda job: None), jobs.Job)


def parent():
    return SimpleNamespace(state={"lang": "en", "confirm": True, "card": True, "remote_on": True, "said": True, "run_policy": None}, settings={"language": "auto"}, pending={},
                           notifier="the notifier", job_activity=lambda job, line: job.feed.append(line))


def test_a_job_host_has_its_own_state_stop_and_output_and_borrows_the_rest_from_the_loop():
    loop = parent()
    job = jobs.Job("project", "pr_1", "One")
    host = JobHost(loop, job, {"name": "One"})
    host.say("**Hello** there")
    host.doing("Running Python")
    assert host.sink == ["Hello there"] and job.feed == ["Running Python"]                                  # said into the job's report, never spoken or put on the person's card
    assert host.state["card"] is False and host.state["remote_on"] is False and loop.state["card"] is True   # its own state: the person's is untouched
    assert host.interrupt is job.stop and host.interrupt is not INTERRUPT and host.notifier == "the notifier" and host.pending is loop.pending
    job.stop.set()
    assert not INTERRUPT.is_set() and host.interrupt.is_set()


def test_a_job_host_can_reach_everything_process_and_the_agent_callbacks_use():
    """Every `self.<name>` that process() reads is the host's own or the voice loop's: a name that is neither would fail only when a job's first step runs."""
    import ast
    import inspect
    import textwrap

    from cornet.loop.request import RequestMixin
    from cornet.loop.voice_loop import VoiceLoop

    used = {n.attr for n in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(RequestMixin.process)))) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self"}
    init = {n.attr for n in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(VoiceLoop.__init__)))) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self"}
    run = {n.attr for n in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(VoiceLoop.run)))) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self"}
    own = {"parent", "job", "interrupt", "sink", "cornet", "built_for", "alert_seen", "state", "ask_ui"}
    missing = sorted(name for name in used if not hasattr(JobHost, name) and not hasattr(VoiceLoop, name) and name not in init | run | own)
    assert missing == [], missing
