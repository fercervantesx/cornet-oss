from cornet.projects import model, report


def test_the_conclusion_says_what_was_done_what_was_not_and_what_was_made(tmp_path):
    (tmp_path / "blips").mkdir()
    (tmp_path / "blips" / "a.wav").write_bytes(b"x")
    (tmp_path / "blips" / "b.wav").write_bytes(b"x")
    (tmp_path / "readme.md").write_text("x")
    p = model.Project("pr_1", "g", status="done", steps=[model.Step(1, "Research", status="done", summary="notes"), model.Step(2, "Make", status="skipped"),
                                                         model.Step(3, "Check", status="done", summary="All 2 sounds pass.")])
    text = report.conclusion(p, tmp_path)
    assert text.startswith("Finished: 2 of 3 steps done.") and "All 2 sounds pass." in text and "Could not do: Make." in text
    assert "3 files made: blips (2), top level (1)" in text
    paused = model.Project("pr_2", "g", status="paused", note="Stopped at step 2 of 3.", steps=[model.Step(1, "a", status="done"), model.Step(2, "b"), model.Step(3, "c")])
    assert "Paused after 1 of 3 steps." in report.conclusion(paused) and "resume the project" in report.conclusion(paused)
