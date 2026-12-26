import urllib.error

import pytest

from cornet.tools import ladder, web


def route(outcome):
    return lambda: outcome


def test_the_ladder_climbs_on_every_failure_but_a_missing_page_and_stops_at_the_first_success():
    ran = []

    def step(name, outcome):
        return name, lambda: (ran.append(name), outcome)[1]
    ok = ladder.Outcome(True, "text")
    outcome, tried = ladder.climb([step("plain", ladder.Outcome(False, kind="blocked")), step("browser", ok), step("never", ok)])
    assert outcome.ok and tried == ["plain", "browser"] and ran == ["plain", "browser"]
    outcome, tried = ladder.climb([step("plain", ladder.Outcome(False, kind="missing")), step("browser", ok)])
    assert not outcome.ok and tried == ["plain"]                                          # it does not exist: no other route will find it
    for kind in ("blocked", "slow", "empty", "error"):
        assert ladder.climb([step("a", ladder.Outcome(False, kind=kind)), step("b", ok)])[0].ok


def test_a_failure_names_the_kind_what_was_tried_and_what_to_do_next():
    text = ladder.failure(ladder.Outcome(False, kind="blocked"), ["a plain fetch", "Cornet's own browser"])
    assert "blocked" in text and "tried: a plain fetch, Cornet's own browser" in text and "web_search" in text and "open_url" in text
    missing = ladder.failure(ladder.Outcome(False, kind="missing"), ["a plain fetch"])
    assert "tried:" not in missing and "Do not guess another address" in missing           # one route: nothing to list
    assert all(kind in ladder.NEXT for kind in ("missing", "blocked", "slow", "empty", "error"))


@pytest.fixture
def public(monkeypatch):
    monkeypatch.setattr(web, "require_public", lambda url: None)


def http_error(code):
    return urllib.error.HTTPError("https://x.example", code, "x", {}, None)


def fake_open(monkeypatch, result):
    class Opener:
        def open(self, request, timeout=0):
            if isinstance(result, Exception):
                raise result
            raise AssertionError("not used")
    monkeypatch.setattr(web, "_opener", Opener())


def test_a_plain_fetch_tells_why_it_failed(public, monkeypatch):
    for error, kind in ((http_error(404), "missing"), (http_error(403), "blocked"), (http_error(429), "blocked"), (http_error(503), "error"), (TimeoutError("timed out"), "slow")):
        fake_open(monkeypatch, error)
        assert web.fetch_plain("https://x.example").kind == kind


def test_read_page_climbs_to_cornets_own_browser_when_the_plain_fetch_is_refused_and_not_when_the_page_is_missing(public, monkeypatch):
    seen = []
    monkeypatch.setattr(web, "browser_reader", lambda url: (seen.append(url), ladder.Outcome(True, "Price $1,595. " * 40))[1])
    monkeypatch.setattr(web, "fetch_plain", lambda url: ladder.Outcome(False, kind="blocked", detail="HTTP 403"))
    page = web.read_page("https://shop.example/watch")
    assert "Price $1,595" in page and "read with Cornet's own browser" in page and seen == ["https://shop.example/watch"]
    monkeypatch.setattr(web, "fetch_plain", lambda url: ladder.Outcome(False, kind="missing", detail="HTTP 404"))
    seen.clear()
    gone = web.read_page("https://shop.example/guessed")
    assert seen == [] and "does not exist" in gone and "Do not guess" in gone              # a guessed address is not searched for in a browser


def test_when_every_route_fails_the_reply_says_what_was_tried_and_what_next(public, monkeypatch):
    monkeypatch.setattr(web, "browser_reader", lambda url: ladder.Outcome(False, kind="blocked", detail="check"))
    monkeypatch.setattr(web, "fetch_plain", lambda url: ladder.Outcome(False, kind="blocked", detail="HTTP 403"))
    text = web.read_page("https://ebay.example/search")
    assert "tried: a plain fetch, Cornet's own browser" in text and "web_search" in text
    monkeypatch.setattr(web, "browser_reader", None)                                       # the browser is off: the plain fetch is the only route
    assert "tried:" not in web.read_page("https://ebay.example/search")


def test_a_link_with_a_user_name_in_it_is_refused_and_a_private_address_still_is(monkeypatch):
    with pytest.raises(web.NotAllowed, match="user name or password"):
        web.require_public("https://trusted.example@evil.example/page")
    assert "private network" in web.read_page("http://127.0.0.1:8080/secret")              # the home network and this Mac stay out of reach, as before
