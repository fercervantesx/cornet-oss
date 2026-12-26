"""Hidden probes for the pause-by-voice task: they speak to the voice loop's command handler the way the loop does, and look at the setting the way the settings tab does."""

import json

import pytest

from cornet import settings
from cornet.loop.workflow_runs import WorkflowMixin
from cornet.workflows import bus, model, store


class Agent:
    """Any use of the agent fails the probe: these commands are answered without it."""

    def note_exchange(self, question, line):
        pass

    def __getattr__(self, name):
        raise AssertionError(f"the agent was used: {name}")


class Loop(WorkflowMixin):
    def __init__(self, tmp_path, lang="en", policy=None):
        self.state = {"lang": lang, "said": False, "run_policy": policy}
        self.said, self.cornet, self.settings = [], Agent(), {}
        self.path = tmp_path / "settings.json"

    def get_settings(self):
        saved = json.loads(self.path.read_text()) if self.path.exists() else {}
        return {**self.settings, **saved}

    def say(self, text, lang=""):
        self.said.append(text)

    def __getattr__(self, name):   # anything else the code reaches for (the notifier, the clock, ...) does nothing
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None

    def paused(self):
        saved = json.loads(self.path.read_text()).get("workflows_paused") if self.path.exists() else None
        return bool(saved if saved is not None else self.settings.get("workflows_paused"))


@pytest.fixture
def loop(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(store, "FILE", tmp_path / "workflows.json")
    monkeypatch.setattr(bus, "open_settings", lambda: loop_calls.append("open"))
    loop_calls.clear()
    return Loop(tmp_path)


loop_calls: list = []


def test_pause_all_workflows_sets_the_setting_and_answers(loop):
    assert loop.workflow_command("pause all workflows") is True
    assert loop.paused() is True and loop.said and loop.said[-1].strip()


def test_resume_all_workflows_clears_it(loop):
    loop.workflow_command("pause all workflows")
    assert loop.workflow_command("resume all workflows") is True
    assert loop.paused() is False and loop.said[-1].strip()


@pytest.mark.parametrize("phrase", ["Pause all my workflows", "please pause all workflows.", "Pause all workflows please", "pause every workflow"])
def test_natural_variants_of_pause(loop, phrase):
    assert loop.workflow_command(phrase) is True and loop.paused() is True


@pytest.mark.parametrize("phrase", ["Resume all workflows.", "resume all my workflows", "please resume all workflows"])
def test_natural_variants_of_resume(loop, phrase):
    loop.workflow_command("pause all workflows")
    assert loop.workflow_command(phrase) is True and loop.paused() is False


def test_spanish_pause_and_resume_answer_in_spanish(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "settings.json")
    es, en = Loop(tmp_path, lang="es"), Loop(tmp_path, lang="en")
    assert es.workflow_command("pausa todos los workflows") is True and es.paused() is True
    assert es.workflow_command("reanuda todos los workflows") is True and es.paused() is False
    en.workflow_command("pause all workflows")
    en.workflow_command("resume all workflows")
    assert es.said[0] != en.said[0] and es.said[1] != en.said[1]


def test_the_other_commands_still_work(loop, tmp_path):
    store.upsert(model.Workflow("wf_1", "Weekly report", "do it", enabled=True))
    assert loop.workflow_command("open my workflows") is True and loop_calls == ["open"]
    assert loop.workflow_command("turn off weekly report") is True
    assert store.get("wf_1").enabled is False and loop.paused() is False


@pytest.mark.parametrize("phrase", ["pause the music", "pause all the downloads", "resume the project", "resume all projects", "pause", "what is a workflow"])
def test_other_sentences_are_not_taken(loop, phrase):
    assert loop.workflow_command(phrase) is False and loop.paused() is False and not loop.said


def test_an_unattended_run_is_never_hijacked(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "settings.json")
    inside_a_run = Loop(tmp_path, policy={"name": "x", "mode": "read_only"})
    assert inside_a_run.workflow_command("pause all workflows") is False and inside_a_run.paused() is False


def test_pausing_twice_and_resuming_when_nothing_is_paused_are_fine(loop):
    assert loop.workflow_command("pause all workflows") and loop.workflow_command("pause all workflows") and loop.paused() is True
    loop.workflow_command("resume all workflows")
    assert loop.workflow_command("resume all workflows") is True and loop.paused() is False
