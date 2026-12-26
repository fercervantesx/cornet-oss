from cornet.app.workflow_editor import editor
from cornet.workflows import model, store


def test_the_form_fits_and_gives_back_what_it_was_given(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "FILE", tmp_path / "w.json")
    w = model.Workflow("wf_1", "Morning", "Open @[app:com.microsoft.Outlook|Outlook] #[notify]", days=[0, 2], times=["07:00", "12:30"], policy="read_only", late_ok_min=360)
    e = editor.Editor.alloc().init().build(w, lambda saved: None)
    assert e.fits, e.used
    read = e.read()
    assert (read.days, read.times, read.policy, read.late_ok_min, read.instructions) == ([0, 2], ["07:00", "12:30"], "read_only", 360, w.instructions)
    assert "Outlook" in e.may.stringValue() and "1 finishing step" in e.may.stringValue()
    e.window.close()


def test_times_are_cleaned_and_a_bad_one_is_reported():
    assert editor.parse_times("7:00, 12:30;07:00") == ["07:00", "12:30"]
    w = model.Workflow("wf_2", "x", "go", times=editor.parse_times("25:00"))
    assert model.problems(w)


def test_a_workflow_with_no_name_is_not_saved():
    e = editor.Editor.alloc().init().build(None, lambda saved: (_ for _ in ()).throw(AssertionError("saved")))
    e.field.load("do something")
    assert e.commit(False) is False and "name" in e.problems.stringValue().lower()
    e.window.close()
