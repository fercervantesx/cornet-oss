from cornet.agent import verbatim

DICTATED = "Ok let\u2019s reply with this:\n\n1. Yes, allow cornet to read alerts any way possible.\n2. If we\u2019re on the allow/skip permissions mode - Cornet should automatically deal with them."
REWRITE = "Yes, let Cornet read alerts any way possible. If we are in the allow/skip permissions mode, Cornet should deal with those permission alerts automatically."
EXACT = "1. Yes, allow cornet to read alerts any way possible.\n2. If we\u2019re on the allow/skip permissions mode - Cornet should automatically deal with them."


def test_the_text_a_person_dictates_inside_their_request_is_found_with_its_numbering():
    assert verbatim.payload(DICTATED) == EXACT
    assert verbatim.payload('type "Meet me at the north entrance at nine, please" into the box') == "Meet me at the north entrance at nine, please"
    for none in ("reply to Ana about the trip", "open Mail", "say hi", "what does this mean:"):
        assert verbatim.payload(none) is None


def test_a_reworded_version_of_what_they_dictated_is_replaced_by_what_they_dictated_and_other_text_is_left_alone():
    assert verbatim.same_message(REWRITE, EXACT)                                   # the rewrite that was typed in the real case
    assert verbatim.exact(REWRITE, EXACT) == EXACT
    assert verbatim.exact(EXACT, EXACT) == EXACT
    assert verbatim.exact("https://example.com/docs", EXACT) == "https://example.com/docs"   # a different thing to type is not touched
    assert verbatim.exact("anything", None) == "anything"


def test_the_model_is_told_the_exact_words_and_both_typing_tools_use_them():
    assert EXACT in verbatim.NOTE.format(EXACT) and "do not rewrite" in verbatim.NOTE
    import inspect
    from cornet.agent.toolset import app_controls, mouse_and_keys
    assert "verbatim.exact(text, cornet.verbatim)" in inspect.getsource(mouse_and_keys) and "verbatim.exact(text, cornet.verbatim)" in inspect.getsource(app_controls)
