"""Recent conversations kept on this Mac (conversations.py)."""


def test_conversations_are_kept_as_words_listed_newest_first_and_reopened(tmp_path, monkeypatch):
    from cornet import conversations
    monkeypatch.setattr(conversations, "DIR", tmp_path)
    conversations.save("a", [("user", "what is this error?"), ("thought", "hmm"), ("assistant", "A missing bracket.")])
    conversations.save("b", [("user", "only a question")])                     # no answer yet: nothing worth reopening
    assert [c[0] for c in conversations.recent()] == ["a"] and conversations.recent()[0][1] == "what is this error?"
    assert conversations.load("a") == [("user", "what is this error?"), ("assistant", "A missing bracket.")]
    for i in range(conversations.KEEP + 3):
        conversations.save(f"c{i}", [("user", f"q{i}"), ("assistant", "a")])
    assert len(list(tmp_path.glob("*.json"))) == conversations.KEEP            # the oldest are dropped
    conversations.forget()
    assert conversations.recent() == []
