from cornet import settings
from cornet.app import legal


def test_agreeing_is_remembered_as_the_version_agreed_to(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "settings.json")
    assert legal.needed(settings.load_settings())
    legal.agree()
    assert not legal.needed(settings.load_settings())
