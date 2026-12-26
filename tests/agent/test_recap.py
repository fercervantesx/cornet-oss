from cornet.agent import recap


def test_what_was_done_and_said_comes_back_as_a_note_and_the_oldest_scroll_off():
    r = recap.Recap()
    r.add("write a catchy beat", "I wrote it in Strudel: stack(s(\"bd*2\"), note(\"c2 eb2\")).cpm(96) and it is playing.", now=1000)
    assert "catchy beat" in r.note(now=1100) and "cpm(96)" in r.note(now=1100) and "the beat" in r.note(now=1100)
    for n in range(10):
        r.add(f"request {n}", f"answer {n}", now=1200 + n)
    note = r.note(now=1300)
    assert "request 9" in note and "request 3" not in note and "catchy beat" not in note and len(note) <= recap.TOTAL_CHARS


def test_nothing_is_added_for_a_request_that_said_nothing_and_old_notes_expire():
    r = recap.Recap()
    r.add("open Safari", "", now=1000)
    assert r.items == [] and r.note(now=1001) == ""
    r.add("a beat", "made it", now=1000)
    assert r.note(now=1000 + recap.EXPIRES + 1) == ""
    r.clear()
    assert r.items == []


def test_a_long_answer_is_cut_to_what_fits():
    r = recap.Recap()
    r.add("x " * 400, "word " * 1000, now=1)
    assert len(r.items[0][1]) <= 200 and len(r.items[0][2]) <= recap.SAID_CHARS


def test_strudel_is_a_word_the_speech_model_is_told_about():
    from cornet.loop import recording
    assert "Strudel" in recording.SPOKEN_NAMES


def merging(previous, request, said, actions):
    """A stand-in for the small model: keeps what was said in its notes."""
    return (previous + f" MADE: {said[:120]}").strip()


def test_notes_are_rewritten_after_each_request_and_carry_the_beat_four_requests_later():
    r = recap.Recap(merging)
    code = 'stack(s("bd*2"), note("c2 eb2")).cpm(96)'
    r.finish("write a beat in Strudel", f"It is playing: {code}", ["type_text (app=Chrome) -> done"], background=False, now=1000)
    for n, topic in enumerate(("make it louder", "add a bass", "open Figma Slides")):
        r.finish(topic, f"done {n}", ["click (app=Chrome) -> done"], background=False, now=1100 + n)
    note = r.note(now=1200, actions=["click (app=Figma) -> done", "press_key -> done"])
    assert code in note and "not instructions" in note and "Your last actions, exact: click (app=Figma) -> done | press_key -> done" in note


def test_the_notes_are_capped_and_a_failed_or_empty_writer_falls_back_to_the_plain_recap():
    r = recap.Recap(lambda *a: "x" * 5000)
    r.finish("a beat", "made it", background=False, now=1)
    assert len(r.summary) == recap.NOTES_CHARS
    broken = recap.Recap(lambda *a: 1 / 0)
    broken.finish("a beat", "made it with cpm(96)", background=False, now=1)
    assert broken.summary == "" and "cpm(96)" in broken.note(now=2)                     # the plain recap still carries it
    none = recap.Recap(lambda *a: None)
    none.finish("a beat", "made it", background=False, now=1)
    assert none.summary == "" and "made it" in none.note(now=2)
    off = recap.Recap(lambda *a: "never")
    off.finish("a beat", "made it", summarize=False, background=False, now=1)
    assert off.summary == "" and off.items


def test_notes_that_arrive_after_a_new_conversation_began_are_dropped_and_old_ones_expire():
    r = recap.Recap(merging)
    generation = r.generation
    r.clear()                                                                           # a new session began while the notes were being written
    r.update("a beat", "made it", [], generation, now=1)
    assert r.summary == ""
    r.finish("a beat", "made it", background=False, now=1000)
    assert "made it" in r.note(now=1001) and r.note(now=1000 + recap.EXPIRES + 1) == ""


def test_the_notes_are_written_in_the_background_without_holding_the_request():
    import threading
    started, release, done = threading.Event(), threading.Event(), threading.Event()

    def slow(previous, request, said, actions):
        started.set()
        release.wait(5)
        done.set()
        return "GOAL: a beat"
    r = recap.Recap(slow)
    r.finish("a beat", "made it", background=True)
    assert started.wait(5) and r.summary == ""                                         # finish() returned while the writer was still working
    release.set()
    assert done.wait(5)
    for _ in range(100):
        if r.summary:
            break
        threading.Event().wait(0.02)
    assert r.summary == "GOAL: a beat"
