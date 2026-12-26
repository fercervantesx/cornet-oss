import json
from cornet.agent import tunables


def test_only_known_keys_inside_their_range_get_through():
    ok = tunables.clean({"LONG_AT": 0.6, "HINT_VAGUE": "Look at the screen and work out the goal.", "RISK_AT": 0.9, "SHORT_AT": 5, "HINT_LONG": "x"})
    assert ok == {"LONG_AT": 0.6, "HINT_VAGUE": "Look at the screen and work out the goal."}   # RISK_AT is not tunable, SHORT_AT is out of range, HINT_LONG is too short


def test_the_file_is_read_only_when_the_variable_names_one(tmp_path, monkeypatch):
    path = tmp_path / "t.json"; path.write_text(json.dumps({"LONG_AT": 0.55}))
    monkeypatch.delenv("CORNET_TUNABLES", raising=False)
    assert tunables.load() == {}
    monkeypatch.setenv("CORNET_TUNABLES", str(path))
    assert tunables.load() == {"LONG_AT": 0.55}
    monkeypatch.setenv("CORNET_TUNABLES", str(tmp_path / "missing.json"))
    assert tunables.load() == {}
