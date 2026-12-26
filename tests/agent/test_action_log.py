from cornet.agent.gate import log_entry

LONG = "Check the latest traces and figure out why cornet could not deal with the Final Cut Pro alert and kept repeating the same message. Explain the cause."


def test_the_action_log_says_a_typed_message_is_longer_than_what_it_shows():
    entry = log_entry("type_text", {"text": LONG})
    assert f"{len(LONG)} characters" in entry and "first 70 shown" in entry and entry.endswith('"')   # a judge once read the cut as the whole message and failed a message that was sent in full
    short = log_entry("type_text", {"text": "hello"})
    assert short == 'type_text 5 characters: "hello"'
    assert log_entry("type_into", {"ref": "@s1:e4", "text": "x" * 100}).endswith("into @s1:e4")
    assert log_entry("click", {"x": 1, "y": 2}) == 'click {"x": 1, "y": 2}'


def test_the_judges_get_the_full_text_that_was_typed():
    from types import SimpleNamespace as NS
    from cornet.agent.verify import VerifyMixin
    me = NS(action_log=[log_entry("type_text", {"text": LONG}), "press_key {}"], typed_log=[LONG], work_log=[])
    text = VerifyMixin.plain_actions(me)
    assert f'Text typed, in full: "{LONG}"' in text
