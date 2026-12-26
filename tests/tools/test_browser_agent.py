import pytest

from cornet.tools import browser, browser_agent


class FakeCLI:
    """Stands in for agent-browser: a table of command -> (worked, output)."""

    def __init__(self, table=None):
        self.table = {("get", "title"): (True, "Hamilton"), ("get", "url"): (True, "https://hamilton.example/x"), ("read",): (True, "Price $1,595")}
        self.table.update(table or {})
        self.seen = []

    def __call__(self, *args, timeout=60, real=None, reader=False):
        self.seen.append(args)
        return self.table.get(args, (True, "✓ Done"))


@pytest.fixture
def cli(monkeypatch):
    fake = FakeCLI()
    monkeypatch.setattr(browser_agent, "call", fake)
    monkeypatch.setattr(browser_agent.time, "sleep", lambda s: None)
    return fake


def test_the_same_tool_calls_work_in_cornets_own_browser(cli):
    cli.table[("snapshot", "-i")] = (True, '- button "Accept all" [ref=e1]\n- link "Specifications" [ref=e2]')
    assert 'Hamilton (https://hamilton.example/x)\n- button "Accept all" [ref=e1]' in browser_agent.run("snapshot", {})
    assert browser_agent.run("click", {"ref": "@e1"}) == "done. The page is now: Hamilton (https://hamilton.example/x)"
    assert ("click", "@e1") in cli.seen
    browser_agent.run("fill", {"ref": "e3", "text": "Ana"}); browser_agent.run("select", {"ref": "e4", "option": "Mexico"}); browser_agent.run("check", {"ref": "e6", "on": False})
    assert ("fill", "@e3", "Ana") in cli.seen and ("select", "@e4", "Mexico", "--by", "label") in cli.seen and ("uncheck", "@e6") in cli.seen
    assert browser_agent.run("text", {}) == "Price $1,595"
    assert "opened https://x.example" in browser_agent.run("open", {"url": "https://x.example"}) and ("tab", "new") in cli.seen and ("open", "https://x.example") in cli.seen


def test_a_ref_that_is_not_from_a_snapshot_is_refused_and_a_failed_command_says_why(cli):
    with pytest.raises(browser.BrowserError, match="not a reference"):
        browser_agent.run("click", {"ref": "r12; rm -rf"})                                     # nothing is passed to the tool that is not a ref
    cli.table[("click", "@e2")] = (False, "✗ Element '@e2' is covered by <div#cover> at its click point. Dismiss or interact with the covering element first.")
    with pytest.raises(browser.BrowserError, match="covered by"):
        browser_agent.run("click", {"ref": "e2"})                                              # the browser's own reason reaches the model


def scripted(monkeypatch, titles, words="Price $1,595"):
    """call() with a page whose title is each of `titles` in turn (the last one for ever)."""
    state = {"n": 0}

    def call(*args, timeout=60, real=None, reader=False):
        if args == ("get", "title"):
            state["n"] += 1
            return True, titles[min(state["n"], len(titles)) - 1]
        return (True, words) if args == ("read",) else (True, "ok")
    monkeypatch.setattr(browser_agent, "call", call)
    monkeypatch.setattr(browser_agent.time, "sleep", lambda s: None)


def test_a_bot_check_gets_a_few_seconds_and_a_wall_is_reported(monkeypatch):
    scripted(monkeypatch, ["Just a moment...", "Just a moment...", "Hamilton Boulton", "Hamilton Boulton"])
    assert browser_agent.settle() == ""                                                          # the check cleared by itself
    scripted(monkeypatch, ["Error Page | eBay"], words="SORRY something went wrong")
    wall = browser_agent.settle()
    assert "refuses automated browsers" in wall and "open_url" in wall and "read_app" in wall    # a wall: the model is told to carry on in the person's own browser, with the screen tools
    scripted(monkeypatch, ["Just a moment..."])
    assert "bot check" in browser_agent.settle() and "open_url" in browser_agent.settle()        # a check that never clears: the same way out


def test_without_chrome_the_browser_is_downloaded_once_and_the_command_tried_again(monkeypatch):
    seen = []
    monkeypatch.setattr(browser_agent, "CHROME", browser_agent.Path("/nonexistent/chrome"))

    def call(*args, timeout=60, real=None, reader=False):
        seen.append(args)
        if args == ("snapshot", "-i"):
            return (False, "✗ No browser installed: run agent-browser install") if seen.count(args) == 1 else (True, "- button")
        return (True, "installed")
    monkeypatch.setattr(browser_agent, "call", call)
    assert browser_agent.need("snapshot", "-i") == "- button" and ("install",) in seen


def test_live_frames_from_the_browsers_stream_reach_the_card_newest_first_and_not_too_often(monkeypatch):
    import asyncio
    import base64
    import json
    import threading

    import websockets.asyncio.server as server

    frames = [b"\xff\xd8frame-%d" % n for n in range(6)]
    port = []

    async def serve():
        async def handler(socket):
            for n, frame in enumerate(frames):
                await socket.send(json.dumps({"type": "frame", "seq": n, "data": base64.b64encode(frame).decode(), "metadata": {}}))
                await asyncio.sleep(0.06)
            await socket.send(json.dumps({"type": "url", "url": "https://x"}))             # other message kinds are ignored
            await asyncio.sleep(0.3)
        async with server.serve(handler, "127.0.0.1", 0) as running:
            port.append(running.sockets[0].getsockname()[1])
            started.set()
            await asyncio.sleep(2.5)

    started = threading.Event()
    threading.Thread(target=lambda: asyncio.run(serve()), daemon=True).start()
    assert started.wait(5)
    got = []
    monkeypatch.setattr(browser_agent, "PREVIEW", got.append)
    monkeypatch.setattr(browser_agent, "FRAME_EVERY", 0.15)
    monkeypatch.setattr(browser_agent, "call", lambda *a, timeout=60: (True, json.dumps({"enabled": True, "port": port[0], "connected": True})))
    stream = browser_agent.Stream()
    stream.touch()
    stream.thread.join(6)
    assert 1 <= len(got) <= 4 and got[0] == frames[0] and all(g in frames for g in got)       # decoded, in order, thinned out to about seven a second
    assert stream.frames == len(got) and not stream.alive()                                    # it ended with the server (a dropped stream falls back to screenshots)


def test_a_refused_site_is_retried_in_a_tab_of_the_persons_own_chrome_that_cornet_owns(monkeypatch):
    seen = []

    def call(*args, timeout=60, real=None, reader=False):
        seen.append((args, browser_agent.ACTIVE[0]))
        if args == ("tab",):
            return True, "  [t1]  - a private bank page\n  [t2]  - Gmail\n→ [t3]  - https://www.ebay.com/sch/x"
        return True, "ok"
    monkeypatch.setattr(browser_agent, "call", call)
    monkeypatch.setattr(browser_agent, "real_available", lambda: True)
    monkeypatch.setattr(browser_agent.time, "sleep", lambda s: None)
    verdicts = iter([" It refuses automation.", ""])                                              # refused in Cornet's own browser, fine in the person's
    monkeypatch.setattr(browser_agent, "settle", lambda: next(verdicts))
    restarted = []
    monkeypatch.setattr(browser_agent.STREAM, "restart", lambda: restarted.append(1))
    browser_agent.ACTIVE[0] = "isolated"
    reply = browser_agent.run("open", {"url": "https://www.ebay.com/sch/x"})
    assert "tab of the person's own Chrome" in reply and "not touched" in reply and browser_agent.ACTIVE[0] == "real" and restarted == [1]
    assert (("tab", "new"), "real") in seen and (("open", "https://www.ebay.com/sch/x"), "real") in seen
    tabs = browser_agent.run("tabs", {})
    assert "ebay" in tabs and "bank" not in tabs and "Gmail" not in tabs                       # the model sees only Cornet's own tab, never theirs
    with pytest.raises(browser.BrowserError, match="only in the tab it opened"):
        browser_agent.run("switch", {"tab": 1})
    browser_agent.release_real()
    assert (("tab", "close"), "real") in seen and browser_agent.ACTIVE[0] == "isolated"        # cleaned up; their tabs are not closed


def test_without_remote_debugging_a_refused_site_stays_with_the_screen_tools_handoff(monkeypatch):
    monkeypatch.setattr(browser_agent, "call", lambda *a, timeout=60, real=None, reader=False: (True, "ok"))
    monkeypatch.setattr(browser_agent, "real_available", lambda: False)
    monkeypatch.setattr(browser_agent, "settle", lambda: browser_agent.WALL)
    browser_agent.ACTIVE[0] = "isolated"
    reply = browser_agent.run("open", {"url": "https://www.ebay.com/sch/x"})
    assert "open_url" in reply and browser_agent.ACTIVE[0] == "isolated"


def test_a_click_on_an_upload_button_in_cornets_own_browser_says_the_person_s_browser_is_needed(monkeypatch):
    from cornet.tools import browser_agent as ba
    answers = {("get", "attr", "@e5", "type"): (True, "button"), ("get", "text", "@e5"): (True, "Upload image"), ("click", "@e5"): (True, "")}
    monkeypatch.setattr(ba, "call", lambda *args, **kw: answers.get(args, (True, "")))
    monkeypatch.setattr(ba, "need", lambda *args, **kw: "")
    monkeypatch.setattr(ba, "page", lambda: "Ditherlab")
    monkeypatch.setattr(ba.ACTIVE, "__getitem__", lambda self, i: "isolated", raising=False) if False else None
    ba.ACTIVE[0] = "isolated"
    assert "file picker" in ba._run("click", {"ref": "e5"}) and "open_url" in ba._run("click", {"ref": "e5"})
    answers[("get", "text", "@e5")] = (True, "Export PNG")
    assert "file picker" not in ba._run("click", {"ref": "e5"})
    answers[("get", "attr", "@e5", "type")] = (True, "file")   # a real file input, whatever its label
    assert "file picker" in ba._run("click", {"ref": "e5"})
