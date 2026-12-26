from cornet.workflows import model, voice

ITEMS = [model.Workflow("wf_1", "Morning meetings"), model.Workflow("wf_2", "Weekly report")]


def test_open_run_and_off_are_understood_by_saved_name():
    assert voice.parse("open my workflows", ITEMS).what == "open"
    assert (c := voice.parse("Run the morning meetings workflow.", ITEMS)) and (c.what, c.workflow.id) == ("run", "wf_1")
    assert (c := voice.parse("turn off weekly report", ITEMS)) and (c.what, c.workflow.id) == ("off", "wf_2")
    assert (c := voice.parse("enable morning meetings", ITEMS)) and c.what == "on"


def test_a_run_request_that_names_no_saved_workflow_is_left_to_the_agent():
    assert voice.parse("run the tests", ITEMS) is None and voice.parse("start the car", ITEMS) is None and voice.parse("stop", ITEMS) is None
