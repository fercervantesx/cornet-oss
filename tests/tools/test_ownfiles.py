import os
import time

import pytest

from cornet.agent import orchestrate, request_rules as rules
from cornet.tools import ownfiles, workshop


def made(tmp_path, monkeypatch):
    root = tmp_path / "work"
    folder = root / "20261206-1-ab" / "out"
    folder.mkdir(parents=True)
    for n in ("a.wav", "b.wav"):
        (folder / n).write_bytes(b"x" * 100)
    monkeypatch.setattr(workshop, "ROOT", root)
    monkeypatch.setattr(ownfiles, "SUPPORT", tmp_path)
    return folder


def test_the_note_names_the_recent_files_with_their_paths_and_forgets_old_ones(tmp_path, monkeypatch):
    out = made(tmp_path, monkeypatch)
    text = ownfiles.note()
    assert str(out) in text and "2 files" in text and "a.wav" in text and "do not search their folders" in text
    old = time.time() - 3 * 86400
    for f in out.iterdir():
        os.utime(f, (old, old))
    assert ownfiles.note() == ""


def test_zip_takes_only_cornets_own_files_and_makes_one_file(tmp_path, monkeypatch):
    out = made(tmp_path, monkeypatch)
    made_zip = ownfiles.zip_paths([str(out)], "sounds", out)
    assert made_zip.name == "sounds.zip" and made_zip.stat().st_size > 0
    again = ownfiles.zip_paths([str(out / "a.wav")], "sounds.zip", out)
    assert again.name == "sounds-2.zip"
    outside = tmp_path.parent / "elsewhere.txt"
    outside.write_text("private")
    with pytest.raises(ValueError):
        ownfiles.zip_paths([str(outside)], "x", out)
    assert ownfiles.open_path(str(outside)).endswith("is not something Cornet made.")


def test_a_question_about_the_files_just_made_is_an_action_not_an_explanation():
    assert rules.is_file_followup("Where are them? I don't see anything") and rules.is_file_followup("zip those and upload them")
    kwargs = dict(dev=True, intent_on=True, ask_on=False, asked_before=False, fast_mode="off", key="k", rules=lambda q: False)
    from cornet.agent import intent
    read_as_question = lambda q, r, k: intent.Decision(True, "explain", 0.92, "jev", 5, 0.02, False, ())   # noqa: E731  (what the live service said for "Where are them?")
    assert orchestrate.plan("Where are them? I don't see anything", decide=read_as_question, files_recent=True, **kwargs).explain is False
    assert orchestrate.plan("Where are them? I don't see anything", decide=read_as_question, files_recent=False, **kwargs).explain is True
