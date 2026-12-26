"""Speaking a sentence, markdown taken out of it, and the language of typed text (loop/speaking.py)."""

from cornet.loop.speaking import strip_markdown


def test_strip_markdown_leaves_speakable_text():
    assert strip_markdown("**Click** the _Save_ button.") == "Click the Save button."
    assert strip_markdown("- first item\n- second item") == "first item second item"
    assert strip_markdown("See [the guide](http://x.y).") == "See the guide."


def test_strip_markdown_headings_and_quotes():
    assert strip_markdown("## Steps\n1. open\n2. save") == "Steps open save"
    assert strip_markdown("> quoted advice") == "quoted advice"


def test_strip_markdown_keeps_inline_comparisons():
    # A > or # inside a sentence is real content, not markdown, and must survive for speech.
    assert strip_markdown("It is 3 > 2, ok?") == "It is 3 > 2, ok?"
    assert strip_markdown("Use item #3.") == "Use item #3."


def test_typed_text_gets_a_language_without_a_recording():
    from cornet.loop.speaking import guess_language
    assert guess_language("open Spotify and play something") == "en"
    assert guess_language("¿Puedes abrir Spotify?") == "es"            # Spanish punctuation
    assert guess_language("abre la pantalla de ajustes") == "es"      # no accents, but Spanish words
    assert guess_language("hola") == "es"
    assert guess_language("play the song on the screen") == "en"       # shares the word "the" with nothing Spanish
    assert guess_language("") == "en" and guess_language("12345") == "en"


def test_shown_text_keeps_its_lists_and_paragraphs_but_spoken_text_is_flattened():
    from cornet.loop.speaking import strip_markdown
    answer = "# Steps\n\nFirst, **open** Settings:\n\n1. Click General\n2. Pick a voice\n- or use `Voice`\n\n\n\nDone."
    shown = strip_markdown(answer, keep_structure=True)
    assert shown == "Steps\n\nFirst, open Settings:\n\n1. Click General\n2. Pick a voice\n- or use Voice\n\nDone."
    spoken = strip_markdown(answer)
    assert "\n" not in spoken and "1." not in spoken and "**" not in spoken   # a speech engine would read those out


def test_speak_always_calls_on_start_so_a_waiting_pointer_never_hangs(monkeypatch):
    from cornet.loop import speaking
    from cornet.loop import state
    started = []
    state.INTERRUPT.set()
    try:
        speaking.speak("hello there", object(), "en", lambda page: None, lambda: started.append(1))   # stopped before it began
        speaking.speak("", object(), "en", lambda page: None, lambda: started.append(2))             # nothing to say
    finally:
        state.INTERRUPT.clear()
    assert started == [1, 2]

    class Broken:
        def create(self, text, lang):
            raise RuntimeError("no voice")
    try:
        speaking.speak("hello", Broken(), "en", lambda page: None, lambda: started.append(3))
    except RuntimeError:
        pass
    assert started[-1] == 3                      # even when the voice fails, the start is announced
