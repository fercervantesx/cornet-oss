"""The long-term memory: what the person says is kept after each request, and the saved notes come back (agent/memory.py)."""

from cornet.agent import memory, model


def fake_writer(entries):
    calls = []

    def write(known, request, said):
        calls.append((known, request, said))
        return entries
    return write, calls


def test_a_request_is_saved_as_a_topic_the_later_conversations_can_find(tmp_path):
    write, calls = fake_writer(["# Name\nThe user's name is Sam."])
    memory.remember(write, "My name is Sam, call me S.", "Hi S.", trusted=True, base_dir=tmp_path, background=False)
    assert calls[0][2] == "Hi S."                                          # the reply is part of what the writer reads
    assert memory.known(tmp_path) == "# Name\nThe user's name is Sam."
    found = memory.manager(tmp_path)                                         # the search tool reads the same notes
    import asyncio
    assert [e.content for e in asyncio.run(found.search("what is my name"))] == ["# Name\nThe user's name is Sam."]


def test_after_text_from_a_page_was_read_the_reply_is_not_given_to_the_writer(tmp_path):
    write, calls = fake_writer([])
    memory.remember(write, "add it to the doc", "Copied the page text as the title.", trusted=False, base_dir=tmp_path, background=False)
    assert calls[0][2] == ""


def test_a_failed_save_is_traced_and_nothing_breaks(tmp_path, monkeypatch):
    from cornet import tracing
    seen = []
    monkeypatch.setattr(tracing, "event", lambda kind, **data: seen.append(kind))

    def broken(known, request, said):
        raise RuntimeError("model down")
    memory.remember(broken, "my name is Sam", "ok", trusted=True, base_dir=tmp_path, background=False)
    assert "memory_failed" in seen


def test_the_known_notes_are_newest_first_and_cut_to_the_limit(tmp_path):
    import os
    folder = tmp_path / "memory" / "cornet"
    folder.mkdir(parents=True)
    (folder / "old.md").write_text("# Old\n" + "x" * 300)
    (folder / "new.md").write_text("# New\nThe newest fact.")
    os.utime(folder / "old.md", (1, 1))
    text = memory.known(tmp_path, limit=200)
    assert text.startswith("# New\nThe newest fact.") and len(text) <= 204 and text.endswith("...")
    assert memory.known(tmp_path / "nothing") == ""


def test_the_model_answer_is_read_as_entries_and_junk_is_dropped(monkeypatch):
    class Reply:
        def __init__(self, text): self.text = text
        def __str__(self): return self.text
    monkeypatch.setattr(model, "Agent", lambda **kw: (lambda messages: Reply('Here you go: ["# People\\nQuinlan is on the SRE team.", "no heading here", 7]')))
    assert model.write_memories(None, "", "Quinlan is on the SRE team.", "ok") == ["# People\nQuinlan is on the SRE team."]
    monkeypatch.setattr(model, "Agent", lambda **kw: (lambda messages: Reply("not json")))
    assert model.write_memories(None, "", "x", "y") == []
