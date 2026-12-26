from types import SimpleNamespace

from cornet.loop.output import OutputMixin
from cornet.loop.state import INTERRUPT


def loop():
    shown, spoken, phone = [], [], []
    me = SimpleNamespace(state={"said": False, "remote_on": False, "card": True, "silent": False, "call": False, "answer_timeout": 5, "card_last": ""},
                         handoff_sink=None, remote_server=SimpleNamespace(notify=lambda *a, **k: phone.append(k)),
                         ask_ui=SimpleNamespace(show_answer=lambda text, *a: shown.append(text)), run_on_main=lambda fn, *a: fn(*a),
                         speech=SimpleNamespace(put=lambda text, *a: spoken.append(text)), speech_language=lambda language: "en")
    me.already_shown = lambda text: OutputMixin.already_shown(me, text)
    return me, shown, spoken, phone


def test_the_card_holds_the_full_answer_once_and_the_sentence_read_aloud_from_it_is_not_added_again():
    INTERRUPT.clear()
    me, shown, spoken, phone = loop()
    full = "To crop this image in Preview:\n\n1. Click the Markup checkbox so the selection tools show.\n2. Choose the Rectangular Selection tool.\n3. Press cmd+K."
    OutputMixin.card_text(me, full)                                                  # a long answer: the full text goes to the card
    first = "To crop this image in Preview:\n\n1. Click the Markup checkbox so the selection tools show."
    OutputMixin.say(me, first, "en")                                                 # its first sentence is read aloud
    assert shown == [full] and spoken == [first]                                     # the card got the full answer, once, and it was still spoken


def test_a_short_answer_that_is_only_spoken_is_still_written_on_the_card():
    INTERRUPT.clear()
    me, shown, spoken, phone = loop()
    OutputMixin.say(me, "Done, it is saved.", "en")
    assert shown == ["Done, it is saved."] and spoken == ["Done, it is saved."]
    OutputMixin.say(me, "Something else entirely.", "en")                            # nothing long on the card: nothing is skipped
    assert len(shown) == 2
