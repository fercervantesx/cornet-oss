from cornet.app import permissions


def test_the_reopen_waits_for_this_process_to_end_then_starts_cornet(tmp_path):
    app = tmp_path / "Cornet.app/Contents/MacOS/Cornet"
    command = permissions.relaunch_command(123, True, str(app))[2]
    assert "kill -0 123" in command and command.endswith(f"open {tmp_path.resolve()}/Cornet.app")
    assert permissions.relaunch_command(5, False, "/x/python")[2].endswith("/x/python -m cornet")


def test_a_microphone_that_was_refused_opens_system_settings_instead_of_asking_again(monkeypatch):
    opened, asked = [], []
    monkeypatch.setattr(permissions, "denied", lambda name: name == "microphone")
    monkeypatch.setattr(permissions, "open_settings_pane", opened.append)
    monkeypatch.setattr(permissions, "AVCaptureDevice", type("Fake", (), {"requestAccessForMediaType_completionHandler_": staticmethod(lambda *a: asked.append(a))}))
    permissions._requested_this_launch.discard("microphone")
    permissions.request("microphone")
    assert opened == ["microphone"] and not asked
