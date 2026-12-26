"""One request (loop/request.py)."""


def test_a_bare_follow_up_is_checked_against_the_earlier_request():
    from cornet.loop.request import task_with_reply
    assert task_with_reply("Do it", "turn on dark mode", False) == "turn on dark mode (Do it)"
    assert task_with_reply("sí, hazlo", "abre notas", False) == "abre notas (sí, hazlo)"
    assert task_with_reply("act", "explain the page", True) == "explain the page (act)"      # the answer to Cornet's own question
    assert task_with_reply("open Mail", "turn on dark mode", False) == "open Mail"          # a request of its own
    assert task_with_reply("Do it", "", False) == "Do it"
