from cornet.app import notch


def test_the_stopwatch_reads_minutes_and_after_an_hour_hours():
    assert [notch.clock_text(s) for s in (0, 7, 187, 3729)] == ["0:00", "0:07", "3:07", "1:02:09"]


def test_a_job_keeps_the_notch_while_its_steps_come_and_go_and_stop_is_the_only_click():
    n = notch.Notch()
    stopped = []
    n.on_stop = lambda: stopped.append(1)
    n.update("working: Morning meetings")
    assert n.state == "working" and n.job_goal == "Morning meetings" and n.view.stop_rect is not None and not n.panel.ignoresMouseEvents()
    for inner in ("thinking", "speaking", "ready"):
        n.update(inner)                                   # the agent's own statuses inside the job
        assert n.state == "working"
    n.caption("Reading the calendar")
    assert n.caption_text == "" and n.label.stringValue() == "Working"             # a running job shows only its state: no goal, no step
    n.view.mouseDown_(None)
    assert stopped == [1]
    n.update("working-end")
    assert n.job_started is None and n.view.stop_rect is None and n.panel.ignoresMouseEvents()
    n.update("thinking")
    assert n.state == "thinking" and n.view.stop_rect is None                      # no job: back to the normal states
    n.update("ready")


def test_a_screen_without_a_notch_gets_a_glass_capsule_not_a_black_shape(monkeypatch):
    from AppKit import NSScreen
    screen = NSScreen.screens()[0]
    monkeypatch.setattr(notch, "notch_geometry", lambda s: (s.frame().origin.x + s.frame().size.width / 2, notch.VIRTUAL_W, notch.VIRTUAL_H, False))
    monkeypatch.setattr(notch, "screen_under_cursor", lambda: screen)   # never read the real pointer
    n = notch.Notch(screen)
    try:
        n.update("working: Morning meetings")
        assert n.shape.isHidden() and not n.capsule.isHidden()
        assert n.label.superview() is n.surface and n.clock.superview() is n.surface        # on the glass, where it keeps them legible
        stop = n.view.stop_rect
        assert n.capsule_top - notch.CAPSULE_H <= stop.origin.y and stop.origin.y + stop.size.height <= n.capsule_top   # on the capsule's row
        n.update("working-end")
        assert n.view.stop_rect is None and n.panel.ignoresMouseEvents()
    finally:
        n.timer.invalidate()
        n.panel.orderOut_(None)


def test_the_black_shape_keeps_one_outline_so_the_spring_can_morph_it():
    from Quartz import CGPathGetBoundingBox
    rest, wide = notch.notch_path(185, 32, 8, 0), notch.notch_path(385, 60, 20, notch.SHOULDER)
    assert CGPathGetBoundingBox(rest).size.width == 185                              # at rest: exactly the notch, no flare
    assert CGPathGetBoundingBox(wide).size.width == 385 + 2 * notch.SHOULDER          # open: the top corners curve out into the edge
