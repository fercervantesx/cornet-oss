import threading
from types import SimpleNamespace

from cornet.agent.gate import workflow_refusal
from cornet.loop import approvals
from cornet.loop.state import INTERRUPT

POLICY = {"name": "Morning", "mode": "ask_phone", "apps": ["Outlook"], "connectors": ["gmail"], "connector_names": ["Gmail"], "web": False, "screen": True, "wait_min": 0.002}


def test_a_run_may_use_only_what_its_tags_name():
    refuse = lambda name, args=None, front="Outlook", act=True: workflow_refusal(POLICY, name, args or {}, front, act)   # noqa: E731
    assert refuse("click") is None and refuse("type_text") is None                                    # the tagged app is in front
    assert "not one of this workflow's apps" in refuse("click", front="Safari")
    assert refuse("open_app", {"name": "outlook"}) is None and "may use only Outlook" in refuse("open_app", {"name": "Mail"})
    assert "not given the web" in refuse("web_search", act=False) and "not given the web" in refuse("browser_open", act=False)
    assert refuse("use_connector", {"name": "Gmail"}, act=False) is None and "that connector" in refuse("use_connector", {"name": "Notion"}, act=False)
    assert "Nobody can answer" in refuse("ask_user", act=False) and "Not allowed in an unattended workflow" in refuse("add_memory", act=False) and refuse("say", act=False) is None
    assert "cannot use the screen" in workflow_refusal({**POLICY, "screen": False, "apps": []}, "click", {}, "Outlook", True)
    assert workflow_refusal({**POLICY, "web": True}, "web_search", {}, None, False) is None


class Fake(approvals.ApprovalsMixin):
    interrupt = INTERRUPT

    def __init__(self, mode="auto", policy=None, phone=False):
        self.state = {"lang": "en", "run_policy": policy}
        self.settings, self.pending, self.asked, self.sent, self.told = {"approval_mode": mode}, {}, [], [], []
        self.ask_ui = SimpleNamespace(show_confirm=lambda *a: self.asked.append(a), dismiss=lambda: None)
        self.run_on_main = lambda fn, *a: fn(*a)
        self.remote_server = SimpleNamespace(connected=lambda: phone, notify=lambda kind, **f: self.sent.append((kind, f)))
        self.notifier = SimpleNamespace(post=lambda title, body: self.told.append((title, body)))

    def get_settings(self):
        return self.settings


def test_a_runs_own_policy_beats_the_global_approval_mode():
    assert Fake("bypass", None).approvals_bypassed() is True and Fake("auto", None).approvals_bypassed() is False
    assert Fake("bypass", {**POLICY, "mode": "ask_phone"}).approvals_bypassed() is False        # a workflow asks even when the person's setting is to never ask
    assert Fake("auto", {**POLICY, "mode": "never_ask"}).approvals_bypassed() is True


def test_in_a_run_read_only_declines_at_once_and_others_ask_where_the_person_can_answer_and_no_answer_is_a_no():
    reasons = [{"action": "press_key", "input": {"key": "enter", "modifiers": []}}]
    read_only = Fake(policy={**POLICY, "mode": "read_only"})
    assert read_only.confirm(reasons) is False and read_only.asked == [] and read_only.told == []
    silent = Fake(policy=POLICY)
    assert silent.confirm(reasons) is False and silent.told and "Needs your OK" in silent.told[0][1] and silent.asked        # asked on the card and by notification; the wait ran out
    online = Fake(policy=POLICY, phone=True)
    threading.Timer(0.05, lambda: (online.pending["waiter"].update(yes=True), online.pending["waiter"]["event"].set())).start()
    assert online.confirm(reasons) is True and online.sent[0][0] == "confirm_request" and "Morning" in online.sent[0][1]["text"]


def test_python_and_the_browser_work_on_a_locked_mac_and_python_needs_no_app_in_a_run(monkeypatch):
    from cornet.agent import gate
    assert "run_python" not in gate.NEEDS_SCREEN and "browser_click" not in gate.NEEDS_SCREEN and {"click", "type_text", "press_key", "open_app"} <= gate.NEEDS_SCREEN
    assert gate.workflow_refusal({"screen": False, "web": False}, "run_python", {}, None, True) is None
    assert gate.workflow_refusal({"screen": False, "web": False}, "click", {}, None, True)             # a click still needs a tagged app


def test_an_unattended_run_has_no_step_cap():
    from cornet.agent import usage
    run = type("U", (), {"run_policy": {"name": "x"}, "calls_used": lambda self: 999})()
    assert usage.UsageMixin.over_budget(run) is False


def test_a_job_does_not_click_or_type_while_the_person_is_using_the_screen():
    from cornet.agent import gate
    busy = {"on": True}
    policy = {"open": True, "screen": True, "screen_busy": lambda: busy["on"]}
    assert "using the screen" in gate.workflow_refusal(policy, "click", {}, "Finder", True)
    assert gate.workflow_refusal(policy, "run_python", {}, None, True) is None and gate.workflow_refusal(policy, "web_search", {}, None, False) is None   # headless work goes on
    busy["on"] = False
    assert gate.workflow_refusal(policy, "click", {}, "Finder", True) is None
