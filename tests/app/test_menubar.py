"""The menu-bar app (app/menubar.py)."""


def test_logs_rotate_once_past_the_limit(tmp_path):
    from cornet.app import menubar as app
    log = tmp_path / "startup.log"
    log.write_text("x" * 100)
    app.rotate(log, limit=1000)
    assert log.exists() and not (tmp_path / "startup.log.old").exists()   # small: left alone
    log.write_text("y" * 2000)
    app.rotate(log, limit=1000)
    assert not log.exists() and (tmp_path / "startup.log.old").read_text() == "y" * 2000
    log.write_text("z" * 2000)
    app.rotate(log, limit=1000)   # a second rotation replaces the old copy: never more than one generation
    assert (tmp_path / "startup.log.old").read_text() == "z" * 2000
