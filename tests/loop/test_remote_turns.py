

def test_a_message_sent_mid_request_carries_the_earlier_request_so_a_short_reply_still_means_something():
    from cornet.loop.remote_turns import STEER_NOTE, steer_note
    assert steer_note("") == STEER_NOTE
    note = steer_note("Using the canva tools, create a picnic invitation")
    assert "create a picnic invitation" in note and note.endswith("answer to it.)") and "redirecting" in note


def test_a_plain_typed_yes_or_no_answers_a_waiting_approval_and_anything_else_is_a_request():
    from cornet.loop.remote_turns import typed_answer
    assert typed_answer("Yes") is True and typed_answer(" ok! ") is True and typed_answer("Sí") is True
    assert typed_answer("no") is False and typed_answer("Cancel.") is False
    assert typed_answer("yes, and then open Safari") is None and typed_answer("open Canva") is None and typed_answer("") is None
