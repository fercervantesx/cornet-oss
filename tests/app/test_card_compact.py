from cornet.app.card import compact


def test_the_card_is_a_strip_only_while_cornet_works_and_nothing_waits_for_an_answer():
    turns = [("user", "fill in the form"), ("tool", "clicked 100, 200")]
    assert compact.is_compact(True, turns)
    assert not compact.is_compact(False, turns)                                           # done: the whole card, to scroll and copy from
    asking = turns + [("assistant", "Allow typing?\n— Enter to approve, Esc to decline")]
    assert not compact.is_compact(True, asking)                                           # a question to answer is never faded or click-through
    assert compact.is_compact(True, asking + [("tool", "typed text")])                    # answered: Cornet carries on


def test_the_strip_shows_the_newest_words_and_the_newest_action_of_this_request_only():
    turns = [("user", "old"), ("assistant", "An old answer."), ("user", "fill in the form"), ("assistant", "I will start with the name."),
             ("tool", "clicked the name field\ntyped Agent Router")]
    assert compact.summary(turns) == ("I will start with the name.", "› typed Agent Router")
    assert compact.summary([("user", "hi")]) == ("Working…", "")
    long = [("user", "x"), ("assistant", "word " * 100)]
    assert len(compact.summary(long)[0]) <= compact.WORDS_KEPT + 2 and compact.summary(long)[0].startswith("…")


def test_a_request_typed_on_the_card_keeps_the_whole_card_while_it_works():
    turns = [("user", "fill in the form"), ("tool", "clicked 100, 200")]
    assert not compact.is_compact(True, turns, written=True)                              # its answer is read on the card, nothing is heard
    assert compact.is_compact(True, turns, written=False)                                 # a spoken one still shrinks to the strip
