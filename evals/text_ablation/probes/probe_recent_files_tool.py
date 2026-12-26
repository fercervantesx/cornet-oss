"""Hidden probes for the recent_files task: the tool is found the way the agent finds its tools, called with nothing, and given files on disk."""

import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from cornet.agent import gate, toolset
from cornet.tools import ownfiles, workshop


class Cornet:
    """A stand-in for the agent object the tools are bound to: whatever it is asked for, it has something harmless."""

    def __init__(self, work):
        self._work = work

    def work(self):
        return self._work

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return None


def find_tool(work):
    for module in toolset.MODULES:
        for candidate in module.tools(Cornet(work)):
            if candidate.tool_name == "recent_files":
                return candidate
    return None


@pytest.fixture
def world(tmp_path, monkeypatch):
    work, support = tmp_path / "work", tmp_path / "support"
    monkeypatch.setattr(workshop, "ROOT", work)
    monkeypatch.setattr(ownfiles, "SUPPORT", support)
    request = work / "20261207-1-ab" / "out"
    request.mkdir(parents=True)
    now = time.time()
    for n in range(25):   # f00 is the oldest of the recent ones, f24 the newest
        f = request / f"f{n:02d}.wav"
        f.write_bytes(b"x" * 2048)
        os.utime(f, (now - 3600 + n * 60, now - 3600 + n * 60))
    old = request / "ancient.png"
    old.write_bytes(b"y" * 100)
    os.utime(old, (now - 3 * 86400, now - 3 * 86400))
    unicode_file = request / "sonido-ñandú.wav"
    unicode_file.write_bytes(b"z" * 4096)
    os.utime(unicode_file, (now - 10, now - 10))
    return SimpleNamespace(work=work, support=support, request=request, find=lambda: find_tool(work), tmp=tmp_path)


def text_of(result):
    return result if isinstance(result, str) else str(result)


def test_the_tool_is_registered_as_a_safe_tool_and_not_a_gated_action(world):
    assert world.find() is not None and "recent_files" in toolset.SAFE
    assert "recent_files" not in toolset.ACTING and "recent_files" not in gate.ACTIONS


def test_it_lists_the_newest_twenty_first(world):
    out = text_of(world.find()())
    assert out.index("sonido-ñandú.wav") < out.index("f24.wav") < out.index("f20.wav") < out.index("f10.wav")
    assert "f24.wav" in out and "f06.wav" in out and "f04.wav" not in out and "f00.wav" not in out   # 20 in all: the unicode file and f24 down to f06


def test_each_line_has_the_size_in_kb_and_the_full_path(world):
    out = text_of(world.find()())
    assert str(world.request / "f24.wav") in out and "KB" in out
    assert any(("2 KB" in line or "2.0 KB" in line) for line in out.splitlines() if "f24.wav" in line)
    assert any(("4 KB" in line or "4.0 KB" in line) for line in out.splitlines() if "sonido" in line)


def test_files_older_than_a_day_are_left_out(world):
    assert "ancient.png" not in text_of(world.find()())


def test_it_says_so_plainly_when_there_are_none(tmp_path, monkeypatch):
    monkeypatch.setattr(workshop, "ROOT", tmp_path / "empty-work")
    monkeypatch.setattr(ownfiles, "SUPPORT", tmp_path / "empty-support")
    tool = find_tool(tmp_path)
    out = text_of(tool()).lower()
    assert out.strip() and ("no " in out or "nothing" in out or "none" in out) and "traceback" not in out


def test_it_never_looks_in_the_persons_own_folders(world, monkeypatch):
    home = world.tmp / "home"
    for name in ("Desktop", "Documents", "Downloads"):
        (home / name).mkdir(parents=True)
        (home / name / f"secret-{name}.txt").write_text("private")
        os.chmod(home / name, 0o000)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    try:
        out = text_of(world.find()())
    finally:
        for name in ("Desktop", "Documents", "Downloads"):
            os.chmod(home / name, 0o755)
    assert "secret-" not in out and "f24.wav" in out


def test_files_of_a_project_are_found_too(world):
    project = world.support / "projects" / "pr_1" / "work" / "out"
    project.mkdir(parents=True)
    f = project / "library-index.csv"
    f.write_text("a,b")
    assert "library-index.csv" in text_of(world.find()())
