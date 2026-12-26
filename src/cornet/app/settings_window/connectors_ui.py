"""Settings > Connectors: the outside services (MCP servers) Cornet may use. A row per connector with its on/off switch and Remove; "Add a connector"
asks for a name and an address, an optional access token (kept in the Keychain, never in the list) and the apps it belongs to,
then tries it and says how many tools it offers before saving."""

from __future__ import annotations

import threading

import objc
from AppKit import (NSAlert, NSButton, NSMakeRect, NSObject, NSPopUpButton, NSScrollView, NSSecureTextField, NSSwitch, NSTextField, NSView)
from PyObjCTools import AppHelper

from cornet.tools import connector_catalog, connectors
from cornet.tools import connectors_oauth
from cornet import keys
from cornet import launch

ROW_H = 54
LIST_H = 4 * ROW_H + 2


def summary(c: connectors.Connector) -> str:
    where = c.url or c.command
    apps = f" · with {', '.join(c.apps)}" if c.apps else ""
    return f"{where}{apps}"


def parse_apps(text: str) -> list[str]:
    return [a.strip() for a in text.split(",") if a.strip()]


def test_connection(c: connectors.Connector) -> tuple[int, str]:  # the one place the browser may open to sign in
    """Connect once and count the tools: (count, "") or (0, why not). The connection is closed again; a request opens it when it needs it."""
    hub = connectors.Hub()
    try:
        tools = hub.connect(c, interactive=True)
        reads = sum(1 for t in tools if connectors.effect(t) == "read")
        return len(tools), f"{len(tools)} tools, {reads} that only read."
    except (RuntimeError, ValueError) as problem:
        return 0, str(problem)
    finally:
        hub.stop()


class ConnectorsList(NSObject):
    @objc.python_method
    def build(self, parent, x: float, y: float, width: float, label):
        self.label_factory, self.width = label, width
        self.items: list[connectors.Connector] = []
        self.scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(x, y + 44, width, LIST_H))
        self.scroll.setHasVerticalScroller_(True)
        self.scroll.setBorderType_(1)
        parent.addSubview_(self.scroll)
        self.status = label("", x, y + 4, width - 160, 34, size=11, quiet=True)
        self.status.setMaximumNumberOfLines_(3)
        parent.addSubview_(self.status)
        add = NSButton.alloc().initWithFrame_(NSMakeRect(x + width - 156, y + 8, 156, 26))
        add.setTitle_("Add a connector…")
        add.setTarget_(self)
        add.setAction_("add:")
        parent.addSubview_(add)
        self.reload()
        return LIST_H + 44

    @objc.python_method
    def reload(self, note: str | None = None) -> None:
        self.items = connectors.load()
        document = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, self.width - 18, max(LIST_H - 4, ROW_H * max(1, len(self.items)))))
        total = document.frame().size.height
        for index, c in enumerate(self.items):
            self.add_row(document, index, c, total - (index + 1) * ROW_H)
        if not self.items:
            document.addSubview_(self.label_factory("No connectors yet. Add one to let Cornet use an outside service.", 12, total - 30, self.width - 40, 20, size=12, quiet=True))
        self.scroll.setDocumentView_(document)
        document.scrollPoint_((0, total))
        if note is not None:
            self.status.setStringValue_(note)

    @objc.python_method
    def add_row(self, document, index: int, c: connectors.Connector, y: float) -> None:
        w = self.width - 18
        document.addSubview_(self.label_factory(c.name, 12, y + ROW_H - 21, w - 190, 18, size=13, weight=0.3))
        line = self.label_factory(summary(c), 12, y + 4, w - 190, 28, size=11, quiet=True)
        line.setMaximumNumberOfLines_(2)
        line.setLineBreakMode_(4)
        document.addSubview_(line)
        toggle = NSSwitch.alloc().initWithFrame_(NSMakeRect(w - 58, y + (ROW_H - 22) / 2, 48, 22))
        toggle.setState_(1 if c.enabled else 0)
        toggle.setTag_(index)
        toggle.setTarget_(self)
        toggle.setAction_("toggle:")
        document.addSubview_(toggle)
        remove = NSButton.alloc().initWithFrame_(NSMakeRect(w - 58 - 92, y + (ROW_H - 26) / 2, 86, 26))
        remove.setTitle_("Remove")
        remove.setTag_(index)
        remove.setTarget_(self)
        remove.setAction_("remove:")
        document.addSubview_(remove)

    def toggle_(self, sender) -> None:
        self.items[sender.tag()].enabled = sender.state() == 1
        connectors.save(self.items)

    def remove_(self, sender) -> None:
        c = self.items[sender.tag()]
        c.forget()
        connectors.save([i for i in self.items if i.id != c.id])
        self.reload(f"Removed {c.name}.")

    def add_(self, sender) -> None:
        alert = NSAlert.alloc().init()
        alert.setMessageText_("Add a connector")
        alert.setInformativeText_("Cornet will connect to this address and use the tools it offers. Anything that changes something asks you first. "
                                  "What the service sends back is treated as untrusted text.")
        rows = [("Name", False), ("Address (https://…)", False), ("Access token (optional)", True), ("Works with apps (optional, comma separated)", False)]
        if launch.DEV_PROVIDERS:   # developer builds: a server that does not let Cornet register itself can be given an app made by hand
            rows += [("Developer: OAuth client ID (optional)", False), ("Developer: OAuth client secret (optional)", True)]
        form = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, 360, 30 * (len(rows) + 1)))
        offered = list(connector_catalog.CATALOG)   # the apps Cornet knows how to connect
        pick = NSPopUpButton.alloc().initWithFrame_pullsDown_(NSMakeRect(0, 30 * len(rows) + 2, 360, 24), False)
        pick.addItemsWithTitles_(["Choose an app, or fill in your own below…", *[e.name for e in offered]])
        pick.setTarget_(self)
        pick.setAction_("picked:")
        form.addSubview_(pick)
        self.offered, self.chosen = offered, None
        fields = []
        for row, (title, secure) in enumerate(rows):
            field = (NSSecureTextField if secure else NSTextField).alloc().initWithFrame_(NSMakeRect(0, 30 * (len(rows) - 1 - row) + 2, 360, 24))
            field.setPlaceholderString_(title)
            form.addSubview_(field)
            fields.append(field)
        self.fields = fields
        alert.setAccessoryView_(form)
        alert.addButtonWithTitle_("Test and add")
        alert.addButtonWithTitle_("Cancel")
        if alert.runModal() != 1000:   # NSAlertFirstButtonReturn
            return
        name, address, token, apps, client_id, client_secret = [str(f.stringValue()).strip() for f in fields] + ["", ""][:6 - len(fields)]
        if not name or not address:
            self.status.setStringValue_("A connector needs a name and an address.")
            return
        entry = self.chosen if self.chosen is not None and address == self.chosen.url else None   # the app picked from the list, and not changed since
        c = connectors.Connector(connectors.slug(name, {i.id for i in self.items}), name, url=address, apps=parse_apps(apps) or list(entry.apps if entry else ()),
                                 keywords=list(entry.keywords if entry else ()), note=entry.blurb if entry else "")
        problem = connectors.check_address(address)
        if problem:
            self.status.setStringValue_(problem)
            return
        if token:
            keys.set_key(c.secret_account, token)
        if client_id:
            connectors_oauth.preregister(f"{c.secret_account}-oauth", client_id, client_secret)
        self.status.setStringValue_(f"Connecting to {name}… (a browser window opens if it asks you to sign in)")
        threading.Thread(target=self.run_test, args=(c,), daemon=True, name="connector-test").start()

    def picked_(self, sender) -> None:
        index = sender.indexOfSelectedItem() - 1
        self.chosen = self.offered[index] if index >= 0 else None
        if self.chosen is not None:
            self.fields[0].setStringValue_(self.chosen.name)
            self.fields[1].setStringValue_(self.chosen.url)
            self.fields[3].setStringValue_(", ".join(self.chosen.apps))

    @objc.python_method
    def run_test(self, c: connectors.Connector) -> None:
        count, message = test_connection(c)

        def done() -> None:
            if count:
                connectors.save([*connectors.load(), c])
                self.reload(f"Added {c.name}: {message}")
            else:
                c.forget()
                self.status.setStringValue_(f"Not added. {message}")
                try:
                    from cornet.app.menubar import record_error   # Settings > Troubleshooting shows the last error
                    record_error(message)
                except Exception:
                    pass
        AppHelper.callAfter(done)
