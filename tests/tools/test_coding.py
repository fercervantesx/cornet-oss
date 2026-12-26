import io
import json
import types

from cornet.tools import coding


def test_a_project_name_means_one_folder_under_the_allowed_roots(tmp_path):
    for name in ("imprtr", "cornet", "cornet-api", "cornet-web", ".hidden"):
        (tmp_path / name).mkdir()
    assert coding.resolve_project("imprtr", [tmp_path]) == (tmp_path / "imprtr", [])
    assert coding.resolve_project("IMPRTR", [tmp_path])[0] == tmp_path / "imprtr"           # case does not matter
    assert coding.resolve_project("cornet", [tmp_path])[0] == tmp_path / "cornet"            # the exact name beats the ones that contain it
    assert coding.resolve_project("api", [tmp_path])[0] == tmp_path / "cornet-api"           # a part of a name, when only one has it
    folder, options = coding.resolve_project("corn", [tmp_path])
    assert folder is None and options == ["cornet", "cornet-api", "cornet-web"]               # ambiguous: the options, not a guess
    assert coding.resolve_project("../etc", [tmp_path]) == (None, []) and coding.resolve_project(".hidden", [tmp_path]) == (None, [])
    assert coding.resolve_project("nothing", [tmp_path]) == (None, [])


def test_the_command_never_skips_permissions_and_the_environment_is_clean(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    monkeypatch.setenv("FIREWORKS_API_KEY", "secret")
    coding._PATH[:] = ["/usr/bin:/opt/x/bin"]
    cmd = coding.command("install it", "abc")
    assert cmd[1:3] == ["-p", "install it"] and "--session-id" in cmd and "--permission-mode" in cmd and cmd[cmd.index("--permission-mode") + 1] == "manual"
    assert not any("bypass" in part or "dangerously" in part for part in cmd)
    env = coding.environment()
    assert set(env) == {"HOME", "PATH", "LANG", "USER", "TMPDIR"} and env["PATH"] == "/usr/bin:/opt/x/bin"


def test_the_summary_is_the_last_result_and_errors_say_so():
    ok = [json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Building"}]}}),
          json.dumps({"type": "result", "result": "Installed imprtr on the phone.", "total_cost_usd": 0.42, "is_error": False})]
    assert coding.summarise(ok) == "Installed imprtr on the phone. (it cost about $0.42)"
    bad = [json.dumps({"type": "result", "result": "gradle failed", "is_error": True})]
    assert coding.summarise(bad) == "the coding session failed: gradle failed"
    assert coding.summarise(["not json", json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Half way"}]}})]) == "Half way"
    assert coding.summarise([]) == "the coding session ended without a result"


class FakeProcess:
    def __init__(self, lines):
        self.stdout = io.StringIO("".join(lines))
        self.terminated = False

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0


def test_a_session_is_armed_while_it_runs_and_disarmed_after(tmp_path):
    events = []
    out = [json.dumps({"type": "result", "result": "done", "is_error": False})]
    summary = coding.run(tmp_path, "do it", arm=lambda req: events.append(("arm", req)), disarm=lambda sid: events.append(("disarm", sid)),
                         popen=lambda cmd, **kw: FakeProcess([line + "\n" for line in out]))
    assert summary == "done"
    assert events[0][0] == "arm" and events[0][1]["permissions"] is True and events[0][1]["project"] == tmp_path.name
    assert events[1] == ("disarm", events[0][1]["session_id"])


def test_a_session_can_be_stopped_and_one_that_cannot_start_says_so(tmp_path):
    process = types.SimpleNamespace(stdout=iter(()), terminated=False)
    process.terminate = lambda: setattr(process, "terminated", True)
    process.wait = lambda timeout=None: 0

    class Silent:   # a session that prints nothing and never ends
        def __iter__(self):
            import time
            while not process.terminated:
                time.sleep(0.05)
            return iter(())

    process.stdout = Silent()
    disarmed = []
    text = coding.run(tmp_path, "x", arm=lambda r: None, disarm=disarmed.append, cancelled=lambda: True, popen=lambda *a, **k: process)
    assert "stopped by the user" in text and process.terminated and len(disarmed) == 1

    def refuse(*a, **k):
        raise OSError("no such file")
    assert coding.run(tmp_path, "x", arm=lambda r: None, disarm=disarmed.append, popen=refuse).startswith("could not start Claude Code")


def test_a_coding_session_always_asks_and_its_confirmation_can_be_worded():
    from cornet.loop import approvals
    from cornet.agent import sensitive
    why = sensitive.reason("code_task", {"project": "imprtr", "task": "install the app on my phone with adb"})
    assert why and "imprtr" in why and "install the app" in why
    for lang in ("en", "es"):
        text = approvals.describe({"action": "code_task", "input": {"project": "imprtr", "task": "install it"}}, lang)
        assert "imprtr" in text and "{" not in text
