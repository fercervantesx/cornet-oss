"""Tools for the person's own web browser: its tabs and the page in front, by reference (browser.py does the work)."""

import functools

from strands import tool

from cornet.agent.toolset import common


def tools(cornet) -> list:
    """These tools, bound to one Cornet (agent/core.py): they read and set its state."""
    no_browser = functools.partial(common.no_browser, cornet)

    @tool
    def browser_tabs() -> str:
        """List the open tabs of the user's web browser: window number, tab number, title and address (not their content)."""
        return no_browser() or cornet.browser_fn("tabs", {})

    @tool
    def browser_snapshot() -> str:
        """List what is on the page in the browser's front tab as text: every link, button, field, checkbox and dropdown with a
        reference (such as @e3), its label and its value. Exact, and quicker than reading the screenshot. A drawing surface (canvas)
        is listed as one item: its content is not in the list. Call it again after the page changes."""
        if (problem := no_browser()):
            return problem
        text = cornet.browser_fn("snapshot", {})
        cornet.untrusted = True
        for line in text.splitlines()[1:]:
            ref, _, rest = line.partition(" ")
            cornet.browser_names[ref.lstrip("@")] = rest.split(" = ")[0][:90]
        return text

    @tool
    def browser_text() -> str:
        """The words on the page in the browser's front tab, as plain text (the start of it). Use it to read what a page says."""
        cornet.untrusted = True
        return no_browser() or cornet.browser_fn("text", {})

    @tool
    def browser_open(url: str, new_tab: bool = True) -> str:
        """Open a web address (http or https) in the browser, in a new tab by default, and bring the browser forward. Opens a
        window if there is none. Needs the user's confirmation."""
        if (problem := no_browser()):
            return problem
        return cornet.observed("opened", lambda: cornet.browser_fn("open", {"url": url, "new_tab": new_tab}), key=("browser_open", url, new_tab))

    @tool
    def browser_switch(window: int, tab: int) -> str:
        """Make a tab the front one, using the window and tab numbers from browser_tabs. Needs the user's confirmation."""
        if (problem := no_browser()):
            return problem
        return cornet.observed("switched", lambda: cornet.browser_fn("switch", {"window": window, "tab": tab}), key=("browser_switch", window, tab))

    @tool
    def browser_click(ref: str) -> str:
        """Click a link, button or other item on the page by its reference from browser_snapshot. Exact. Needs the user's confirmation."""
        if (problem := no_browser()):
            return problem
        return cornet.observed("clicked", lambda: cornet.browser_fn("click", {"ref": ref.lstrip("@")}), key=("browser_click", ref))

    @tool
    def browser_fill(ref: str, text: str) -> str:
        """Put text into a field on the page by its reference from browser_snapshot, replacing what was there. Exact: no clicking
        and no typing. Needs the user's confirmation."""
        if (problem := no_browser()):
            return problem
        return cornet.observed("filled", lambda: cornet.browser_fn("fill", {"ref": ref.lstrip("@"), "text": text}), key=("browser_fill", ref, text))

    @tool
    def browser_select(ref: str, option: str) -> str:
        """Choose an option of a native dropdown (a select box) on the page by its reference from browser_snapshot and the option's text. A custom dropdown (a
        button that opens a list) is not one: browser_click it, call browser_snapshot, then browser_click the option. Needs the user's confirmation."""
        if (problem := no_browser()):
            return problem
        return cornet.observed("selected", lambda: cornet.browser_fn("select", {"ref": ref.lstrip("@"), "option": option}), key=("browser_select", ref, option))

    @tool
    def browser_check(ref: str, on: bool = True) -> str:
        """Tick (on=true) or untick a checkbox or radio button on the page by its reference from browser_snapshot. Needs the user's confirmation."""
        if (problem := no_browser()):
            return problem
        return cornet.observed("set", lambda: cornet.browser_fn("check", {"ref": ref.lstrip("@"), "on": on}), key=("browser_check", ref, on))

    return [browser_tabs, browser_snapshot, browser_text, browser_open, browser_switch, browser_click, browser_fill, browser_select, browser_check]
