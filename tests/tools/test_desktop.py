import json
import subprocess

import pytest

from cornet.tools.desktop import Desktop, DesktopError, find_binary, outcome


class Fake:
    """Stands in for subprocess.run: returns canned stdout and remembers what was asked."""

    def __init__(self, envelope=None, stdout=None, raises=None):
        self.stdout = stdout if stdout is not None else json.dumps(envelope)
        self.raises, self.calls, self.overlay = raises, [], False

    def __call__(self, command, **kwargs):
        self.calls.append(command)
        if self.raises:
            raise self.raises
        if "--surface" in command and not self.overlay:   # no sheet, alert or popover is open
            return subprocess.CompletedProcess(command, 1, stdout='{"ok": false, "error": {"code": "WINDOW_NOT_FOUND", "message": "none"}}', stderr="")
        return subprocess.CompletedProcess(command, 0, stdout=self.stdout, stderr="")


SNAPSHOT = {"ok": True, "data": {
    "app": "Notes", "snapshot_id": "s1", "ref_count": 3, "complete": True, "window": {"title": "All Notes"},
    "tree": {"role": "window", "children": [
        {"role": "group", "children": [   # a bare container: it should not appear on a line of its own
            {"role": "button", "name": "New Note", "ref_id": "@s1:e1", "states": ["enabled"],
             "native_id": {"kind": "x", "value": "y"}, "available_actions": ["Click"]},
            {"role": "textfield", "name": "Search", "value": "meeting notes", "ref_id": "@s1:e2"},
            {"role": "statictext", "name": "3 notes"},
        ]}]}}}


def test_a_snapshot_becomes_short_readable_text():
    fake = Fake(SNAPSHOT)
    desk = Desktop(binary="/x/agent-desktop", run=fake)
    text = desk.snapshot(app="Notes")
    assert text.splitlines()[0] == 'Notes, window "All Notes" (snapshot s1, 3 controls)'
    assert '@s1:e1 button "New Note" [enabled]' in text
    assert '@s1:e2 textfield "Search" = "meeting notes"' in text
    assert 'statictext "3 notes"' in text and "native_id" not in text and "available_actions" not in text
    assert ["snapshot", "--compact", "--max-depth", "24", "-i", "--app", "Notes"] in [c[1:] for c in fake.calls]   # interactive controls only, by default


def test_a_snapshot_remembers_control_names_for_confirmations():
    desk = Desktop(binary="/x/agent-desktop", run=Fake(SNAPSHOT))
    desk.snapshot()
    assert desk.describe("@s1:e1") == "button 'New Note'"
    assert desk.describe("@s1:e9") == "@s1:e9"   # unknown refs are shown as they are


def test_a_long_tree_is_cut_with_a_hint_on_how_to_narrow_it():
    many = {"role": "window", "children": [{"role": "button", "name": f"b{i}", "ref_id": f"@s:e{i}"} for i in range(500)]}
    desk = Desktop(binary="/x", run=Fake({"ok": True, "data": {"app": "Big", "snapshot_id": "s", "ref_count": 500, "tree": many}}))
    text = desk.snapshot()
    assert len(text.splitlines()) < 310 and "more controls" in text and "region" in text and "scroll_to" in text


def test_find_lists_only_controls_that_can_be_acted_on_with_their_positions():
    matches = [{"ref_id": None, "role": "window", "bounds": {"x": 0, "y": 0, "width": 9, "height": 9}},
               {"ref_id": "@s2:e7", "role": "button", "name": "Sound", "bounds": {"x": 580, "y": 850.5, "width": 215, "height": 32}}]
    desk = Desktop(binary="/x", run=Fake({"ok": True, "data": {"matches": matches, "snapshot_id": "s2"}}))
    text = desk.find(text="Sound")
    assert '@s2:e7 button "Sound"  at x 580, y 850, 215 by 32' in text and "window" not in text
    assert desk.describe("@s2:e7") == "button 'Sound'"
    assert Desktop(binary="/x", run=Fake({"ok": True, "data": {"matches": [], "snapshot_id": "s"}})).find(name="zzz") == "no controls matched"


def test_bounds_come_back_as_numbers_in_screen_points():
    box = {"ok": True, "data": {"value": {"x": 10, "y": 20.5, "width": 30, "height": 40}}}
    desk = Desktop(binary="/x", run=Fake(box))
    assert desk.bounds("@s:e1") == (10.0, 20.5, 30.0, 40.0)


def test_an_error_says_whether_repeating_is_safe():
    stale = {"ok": False, "error": {"code": "STALE_REF", "message": "ref no longer matches", "suggestion": "snapshot again",
                                    "disposition": {"delivery": "not_delivered", "retry": "safe"}}}
    with pytest.raises(DesktopError) as caught:
        Desktop(binary="/x", run=Fake(stale)).click("@s:e1")
    assert caught.value.code == "STALE_REF" and caught.value.retry_safe is True and "snapshot again" in str(caught.value)
    landed = {"ok": False, "error": {"code": "TIMEOUT", "message": "slow", "disposition": {"delivery": "delivered_unverified", "retry": "unsafe"}}}
    with pytest.raises(DesktopError) as caught:
        Desktop(binary="/x", run=Fake(landed)).click("@s:e1")
    assert caught.value.retry_safe is False and caught.value.delivery == "delivered_unverified"


def test_a_successful_action_that_was_not_verified_tells_the_model_to_look():
    result = {"ok": True, "data": {"disposition": {"delivery": "delivered_unverified", "retry": "unsafe"}}}
    assert "not verified" in Desktop(binary="/x", run=Fake(result)).click("@s:e1")
    assert outcome({"disposition": {"delivery": "delivered"}}) == "done" and outcome({}) == "done"


def test_a_missing_tool_a_timeout_and_garbage_output_are_reported_not_crashed_on():
    with pytest.raises(DesktopError, match="UNAVAILABLE"):
        Desktop(binary="").call("status")   # an empty path means not installed
    slow = Fake(raises=subprocess.TimeoutExpired("agent-desktop", 1))
    with pytest.raises(DesktopError) as caught:
        Desktop(binary="/x", run=slow).call("snapshot", timeout=1)
    assert caught.value.code == "TIMEOUT" and caught.value.retry_safe is False   # it may have acted before timing out
    with pytest.raises(DesktopError, match="BAD_OUTPUT"):
        Desktop(binary="/x", run=Fake(stdout="not json")).call("status")


def test_the_arguments_for_each_action_are_exact():
    fake = Fake({"ok": True, "data": {}})
    desk = Desktop(binary="/bin/ad", run=fake)
    desk.click("@s:e1")
    desk.type_text("@s:e2", "hola ñ")
    desk.press("cmd+s")
    desk.scroll("@s:e3", "up", 5)
    assert [c[1:] for c in fake.calls] == [["click", "@s:e1"], ["type", "@s:e2", "hola ñ"], ["press", "cmd+s"],
                                           ["scroll", "@s:e3", "--direction", "up", "--amount", "5"]]


def test_the_binary_is_found_in_the_vendor_folder_when_it_has_been_fetched():
    path = find_binary()
    assert path is None or path.endswith("agent-desktop")


def test_a_sheet_in_front_of_the_window_is_listed_after_its_controls():
    sheet = {"ok": True, "data": {"app": "TextEdit", "snapshot_id": "s9", "ref_count": 2, "window": {"title": "Save"}, "tree": {"role": "sheet", "children": [
        {"role": "button", "name": "Save", "ref_id": "@s9:e1", "states": ["default"]}, {"role": "button", "name": "Cancel", "ref_id": "@s9:e2"}]}}}
    fake = Fake(sheet); fake.overlay = True
    text = Desktop(binary="/x", run=fake).snapshot(app="TextEdit")
    assert "A sheet is open" in text and '@s9:e1 button "Save"' in text and "Return" in text


def test_a_slider_is_set_by_reference_and_value():
    fake = Fake({"ok": True, "data": {"ref": "@s:e1", "verified": True}})
    Desktop(binary="/x", run=fake).set_value("@s:e1", "0.8")
    assert fake.calls[-1][1:] == ["set-value", "@s:e1", "0.8"]


def test_exact_text_and_a_menu_outline_come_from_the_accessibility_tree():
    from cornet.tools.desktop import Desktop
    desk = Desktop(binary="unused")
    page = {"app": "Chrome", "snapshot_id": "s1", "tree": {"role": "window", "children": [
        {"role": "heading", "name": "Volume (iOS)"}, {"role": "statictext", "name": "29.838K"},
        {"role": "statictext", "name": "29.838K"}, {"role": "image", "name": "chart"},
        {"role": "textfield", "name": "Search", "value": "vercel"}, {"role": "group", "name": "layout only"}]}}
    menus = {"app": "Chrome", "tree": {"role": "menu", "children": [
        {"role": "menuitem", "name": "Apple", "children": [{"role": "menu", "children": [{"role": "menuitem", "name": "About This Mac"}]}]},
        {"role": "menuitem", "name": "File", "children": [{"role": "menu", "children": [
            {"role": "menuitem", "name": "New Tab"}, {"role": "menuitem"}, {"role": "menuitem", "name": "Print…"}]}]}]}}
    desk.call = lambda *args: menus if "menubar" in args else page
    assert desk.text() == "Chrome text (snapshot s1)\nVolume (iOS)\n29.838K\nSearch: vercel"      # numbers exactly; no pictures or layout
    assert desk.outline() == "File: New Tab, Print…"                                              # the Apple menu is left out


def test_a_web_page_list_skips_wrappers_shows_the_visible_part_first_and_reads_the_right_window():
    from cornet.tools.desktop import Desktop
    desk = Desktop(binary="unused")
    windows = [{"id": "w-bar", "accessible": False, "visible": True, "bounds": {"width": 1728, "height": 124}},
               {"id": "w-tiny", "accessible": True, "visible": True, "bounds": {"width": 1728, "height": 41}},
               {"id": "w-page", "accessible": True, "visible": True, "is_focused": True, "bounds": {"width": 1728, "height": 1084}}]
    desk.call = lambda *args: windows
    assert desk.front_window("Chrome") == "w-page"                                   # not the toolbar or the helper strip
    windows[2]["is_focused"] = False
    assert desk.front_window("Chrome") == "w-page"                                   # else the largest readable one

    def link(n, name, off=False):
        return {"ref_id": f"@s:e{n}", "role": "link", "name": name, "states": ["offscreen"] if off else []}
    tree = {"role": "window", "children": [{"role": "group", "children": [          # an unnamed wrapper around everything
        link(1, "Home"), {"role": "group", "children": [link(2, "Below 1", True), link(3, "Pricing"), link(4, "Below 2", True)]}]}]}
    text = desk.render({"app": "Chrome", "tree": tree, "snapshot_id": "s"}, max_lines=2)
    lines = text.splitlines()
    assert "group" not in text                                                       # the wrappers cost no lines
    assert any("Home" in l for l in lines) and any("Pricing" in l for l in lines)    # what is on screen is kept...
    assert not any("Below 1" in l for l in lines) and "outside the visible area" in lines[-1]   # ...before what is not
