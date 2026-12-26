"""The Settings window's layout: no control overlaps another, none falls outside its tab or past the margins, and no text or
button title needs more room than it has, in every tab of both a release and a developer build (layout_check.py does the
measuring, in its own process because the tab list is fixed when settings_window is imported)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("AppKit")
from AppKit import NSApplication

HERE = Path(__file__).resolve().parents[2]   # the repository root (this file is tests/app/...)


@pytest.mark.parametrize("build", ["--release", "--dev"])
def test_no_tab_has_overlapping_outside_or_clipped_controls(build):
    result = subprocess.run([sys.executable, str(HERE / "scripts" / "layout_check.py"), build], cwd=HERE, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]
    report = json.loads(result.stdout)
    problems = {tab: found for tab, found in report.items() if found}
    assert not problems, json.dumps(problems, indent=1)
    assert ("Developer" in report) == (build == "--dev")


def test_tabs_open_by_name_and_every_setting_is_still_saved(tmp_path, monkeypatch):
    from cornet import settings
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "settings.json")
    NSApplication.sharedApplication()
    from cornet import launch
    from cornet.app.settings_window import core, tab_model, tab_remote, window
    for module in (core, tab_model, tab_remote):   # every module whose code reads the Keychain key
        monkeypatch.setattr(module, "get_key", lambda name: None)
    w = window.SettingsWindow.alloc().init()
    for name in ("Permissions", "Model"):   # what the first-run guide and the app open
        w.show(name)
        shown = [i for i, panel in enumerate(w.panels) if not panel.isHidden()]
        assert [core.CATEGORIES[i] for i in shown] == [name]
        assert core.ROWS[w.table.selectedRow()] == (name, False)
    assert len(w.panels) == len(core.CATEGORIES)
    assert all(not header or not w.tableView_shouldSelectRow_(w.table, row)
               for row, (_, header) in enumerate(core.ROWS))   # section headers are not tabs
    w.saveSettings_(None)
    saved = json.loads((tmp_path / "settings.json").read_text())
    expected = {"provider", "model_id", "mic", "web_access", "scripting", "coding_sessions", "memory", "keep_history",
                "output", "approval_mode", "plan_steps", "language", "talk_key", "request_key", "answer_timeout", "silence_end",
                "talk_mode", "pointer_trail", "excluded_apps", "voice_en", "voice_es",
                "remote_enabled", "keep_awake", "away_phone", "away_phone_after", "remote_port"}
    if launch.DEV_PROVIDERS:
        expected |= {"live_commands", "fastpath", "intent_check", "intent_ask", "verifier", "live_engine"}
    assert expected <= set(saved)
    for key in expected & set(settings.DEFAULTS):   # nothing touched: what is saved is still the default
        if key not in ("provider", "model_id", "mic", "output", "excluded_apps", "voice_en", "voice_es", "remote_port"):
            assert saved[key] == settings.DEFAULTS[key], key
    core.as_menu_bar_app()


def test_the_old_two_checkboxes_become_one_approval_level():
    from cornet import settings
    assert settings.approval_mode({"approval_mode": "bypass"}) == "bypass" and settings.approval_mode({}) == "ask"
    assert settings.approval_mode({"approval_mode": "nonsense"}) == "ask"
    import json, tempfile, pathlib
    for legacy, expected in (({"skip_approvals": True, "ask_every_action": True}, "bypass"), ({"ask_every_action": True}, "ask"), ({}, "ask")):
        path = pathlib.Path(tempfile.mkdtemp()) / "settings.json"
        path.write_text(json.dumps({"provider": "local", "model_id": "x", **legacy}))
        original, settings.SETTINGS = settings.SETTINGS, path
        try:
            assert settings.load_settings()["approval_mode"] == expected
        finally:
            settings.SETTINGS = original
