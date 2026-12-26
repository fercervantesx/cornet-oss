from cornet.agent import recovery
from cornet.agent.core import Cornet


def make(**more):
    return Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                  say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False, **more)


def test_an_answer_that_admits_a_gap_is_told_apart_from_one_that_does_not():
    for gap in ("I could not reach Longines' own site for a price.", "I haven't checked the brand's page yet.", "I couldn't find an art festival poster.",
                "I can't read your email yet.", "The screen shows no results for that."):
        assert recovery.admits_a_gap(gap), gap
    for done in ("Your Sonos Ace Ultra is connected, at 88% battery.", "The cheapest is $3,069.50 with best offer.", "Opened Bluetooth settings.", ""):
        assert not recovery.admits_a_gap(done), done


def test_dead_ends_are_recognised_in_tool_results_of_any_kind():
    for failed in ("not done: turn on 'Allow JavaScript from Apple Events'", "Error: AttributeError - no attribute where", "could not open the page: HTTP Error 403: Forbidden",
                   "Now: StandardWindow \"Page not found - Google Chrome\"", "Unknown ref: e2", "Element '@e2' is covered by <div#cover>"):
        assert recovery.dead_end(failed), failed
    assert not recovery.dead_end("clicked. The screen changed (4% of it). Now: Window \"Mail\"; focus: TextArea")


def test_the_nudge_names_what_failed_and_asks_for_another_way_or_silence():
    text = recovery.nudge(["browser_open: Page not found", "web_search: no results"])
    assert "Page not found" in text and "other reasonable ways" in text and "say nothing new" in text and "guessed address" in text
    assert "{failed}" not in recovery.nudge([])


def test_only_a_failed_route_that_ends_in_an_admission_pokes_and_never_more_than_twice():
    cornet = make()
    cornet.told = ["I could not reach Longines' own site."]
    assert not cornet._should_poke("")                                   # nothing was tried and nothing failed: a plain "I don't know"
    cornet.dead_ends = ["browser_open: Page not found"]
    cornet.told = ["The price search is still unfinished."]
    assert cornet._should_poke("")                                       # the last thing was a failure and nothing worked since: no phrase list needed
    cornet.told, cornet.since_dead_end = ["The cheapest is $1,654."], 1
    assert not cornet._should_poke("The cheapest is $1,654.")           # something worked after the failure and the model answered: no poke
    cornet.since_dead_end = 0
    cornet.told, cornet.since_dead_end = ["I could not reach the official page, but a review gives $2,350."], 2
    assert not cornet._should_poke("")                                   # an admission, but a search worked after the dead end: another route was taken
    cornet.since_dead_end = 0
    cornet.told = ["I could not reach the page."]
    cornet.pokes, cornet.poke_calls, cornet.calls = 1, 3, 3
    assert not cornet._should_poke("")                                   # the first poke made no calls: a second would not either
    cornet.calls = 5
    assert cornet._should_poke("")                                       # it did something: one more try is fair
    cornet.pokes = recovery.MAX_POKES
    assert not cornet._should_poke("")
    cornet.pokes, cornet.asked = 0, True
    assert not cornet._should_poke("")                                   # the person was asked something: nothing more to do alone
    cornet.asked, cornet.dead_ends, cornet.task_calls = False, [], 2
    cornet.told = ["No pude encontrar el precio."]
    assert not cornet._should_poke("")                                   # the weak signal is English only: a Spanish admission with no dead end does not poke
    cornet.told = ["I could not find the price."]
    assert cornet._should_poke("")                                       # ...and an English one after some work does
    cornet.dead_ends = ["browser_open: Page not found"]
    cornet.asked, cornet.poke_enabled = False, False
    assert not cornet._should_poke("")


def test_what_was_said_before_the_poke_is_kept_when_the_poke_finds_nothing(monkeypatch):
    cornet = make()
    cornet.told, cornet.held = ["I could not reach the page."], [("I could not reach the page.", "en")]
    cornet.dead_ends = ["browser_open: Page not found"]
    sent = []
    cornet._resolve = lambda result: result
    cornet._poke(lambda messages: sent.append(messages))
    assert "other reasonable ways" in sent[0][0]["text"] and cornet.pokes == 1
    assert cornet.held == [("I could not reach the page.", "en")]        # no new words: the person still hears the first account


def test_a_missing_page_in_cornets_browser_says_not_to_guess_another_address(monkeypatch):
    from cornet.tools import browser_agent
    monkeypatch.setattr(browser_agent, "call", lambda *a, timeout=60, real=None, reader=False: (True, "Page not found | Longines") if a == ("get", "title") else (True, "Sorry, this page does not exist"))
    monkeypatch.setattr(browser_agent.time, "sleep", lambda s: None)
    note = browser_agent.settle()
    assert "does not exist" in note and "Do not guess" in note and "web_search" in note
