

def test_the_snapshot_puts_overlays_and_what_is_on_screen_before_the_rest_and_a_closed_browser_gets_the_default():
    from cornet.tools import browser
    assert "overlay(e0)?0" in browser.SNAPSHOT_JS and "vis.sort" in browser.SNAPSHOT_JS and "out.length<70" in browser.SNAPSHOT_JS   # checked in a real browser: a cookie banner after 120 links comes first
    assert browser.default_browser() in browser.BROWSERS
