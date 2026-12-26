"""The host a job runs its steps in: the same mixins as the voice loop, so a step goes through the same process() and the same tools, but with its own agent, its own per-turn state, its own stop
signal and its own output. Whatever the host does not define is the voice loop's (the notifier, the phone, the model profile, the main thread): `__getattr__` hands it over.

A step is a fresh conversation on the job's own agent, so the person's conversation, their card and their Esc are never touched (they used to be swapped out and back).

Shared on purpose: the approval slot (`pending`), the notifier, the phone, the speech queue. Not yet separated: tracing is one global folder, so a job's events land in whichever request folder
is current. A job never clicks or types while the person is using the Mac (`gate.workflow_refusal`, `policy["screen_busy"]`); the person's Esc stops only their own request."""

from __future__ import annotations

from cornet.loop.actions import ActionsMixin
from cornet.loop.approvals import ApprovalsMixin
from cornet.loop.jobs import Job
from cornet.loop.pointing import PointingMixin
from cornet.loop.request import RequestMixin
from cornet.loop.speaking import guess_language, strip_markdown
from cornet.loop.workshop import WorkshopMixin


class JobHost(PointingMixin, ActionsMixin, ApprovalsMixin, RequestMixin, WorkshopMixin):
    ask_ui = None   # a job never uses the person's card

    def __init__(self, parent, job: Job, policy: dict) -> None:
        self.parent, self.job = parent, job
        self.interrupt = job.stop
        self.sink: list[str] = []   # what the agent said in the step now running: the step's report
        self.cornet = None
        self.built_for = None
        self.alert_seen: dict = {}
        self.state = {**parent.state, "card": False, "silent": True, "remote_on": False, "call": False, "said": False, "run_policy": policy, "just_asked": False,
                      "alert_choices": None, "last_task": "", "last_turn": None, "live_done": None, "trail": None}

    def __getattr__(self, name: str):
        if name == "parent":
            raise AttributeError(name)
        return getattr(self.parent, name)

    # --- what a step does instead of speaking: it is collected, shown in the job's feed, never spoken or put on the person's card ---

    def say(self, text: str, language: str = "") -> None:
        if text.strip():
            self.state["said"] = True
            self.sink.append(strip_markdown(text))

    def card_text(self, text: str) -> None:
        self.sink.append(strip_markdown(text, keep_structure=True))

    def doing(self, line: str) -> None:
        self.parent.job_activity(self.job, line)

    def status(self, text: str) -> None:
        pass

    def caption(self, text: str) -> None:
        pass

    def react(self, emoji: str) -> None:
        pass

    def thinking(self, delta: str) -> None:
        pass

    def progress(self, steps: list, done: int) -> None:
        pass

    def drain_speech(self) -> None:
        pass

    def answer_is_spoken(self) -> bool:
        return False

    def send_to_phone(self, jpeg: bytes) -> None:
        pass

    # --- one step ---

    def run_step(self, request: str, screen: bool, policy: dict) -> None:
        """One step of the job: a fresh conversation on this job's agent, through process() as an unattended run."""
        from cornet.loop.capture import capture
        from cornet.loop.workflow_runs import blank_capture
        self.sink.clear()
        if self.cornet is not None:
            self.cornet.agent.messages.clear()   # this job's own agent: nothing of the person's is touched
        self.state.update(run_policy=policy, silent=True, card=False, said=False, forced=self.settings.get("language", "auto"), lang=guess_language(request), just_asked=False)
        self.process(request, capture if screen else blank_capture, self.settings, screenshot=False)
