from AppKit import NSMakeRange, NSView

from cornet.app.workflow_editor.tag_field import TagField
from cornet.workflows import syntax

STORED = "Open @[app:com.microsoft.Outlook|Outlook], list today's meetings \U0001F600 #[send-to-app]"


def field():
    parent = NSView.alloc().initWithFrame_(((0, 0), (500, 200)))
    changes = []
    f = TagField.alloc().init().build(parent, 0, 0, 480, 160, lambda: changes.append(1))
    return f, changes


def test_the_field_shows_a_stored_text_and_gives_back_the_same_text():
    f, changes = field()
    f.load(STORED)
    text, spans, tokens = f.snapshot()
    assert text == "Open @Outlook, list today's meetings \U0001F600 #send-to-app" and [t.id for t in tokens] == ["com.microsoft.Outlook", "send-to-app"]
    assert spans[0][:2] == (5, 13) and f.stored() == STORED and changes


def test_a_backspace_in_a_tag_removes_all_of_it_and_typing_inside_one_is_refused():
    f, _ = field()
    f.load(STORED)
    view = f.view
    assert f.textView_shouldChangeTextInRange_replacementString_(view, NSMakeRange(7, 0), "x") is False                 # inside @Outlook
    assert f.textView_shouldChangeTextInRange_replacementString_(view, NSMakeRange(12, 1), "") is False                  # a delete that touches the tag: done by the field itself
    assert f.snapshot()[0].startswith("Open , list") and [t.kind for t in f.snapshot()[2]] == ["action"]
    assert f.textView_shouldChangeTextInRange_replacementString_(view, NSMakeRange(0, 0), "Now ") is True                # ordinary typing is left to the text view


def test_a_tag_picked_from_a_menu_goes_in_with_a_space_and_pasted_tag_text_stays_plain():
    f, _ = field()
    f.load("List meetings")
    f.view.setSelectedRange_(NSMakeRange(13, 0))
    f.insert(syntax.Token("action", "notify"))
    assert f.stored() == "List meetings #[notify] "
    f.load("")
    assert f.textView_shouldChangeTextInRange_replacementString_(f.view, NSMakeRange(0, 0), "x @[app:a|b]") is True and syntax.escape_paste("@[app:a|b]") == "\\@[app:a|b]"
