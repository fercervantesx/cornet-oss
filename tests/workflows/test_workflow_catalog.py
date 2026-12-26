import plistlib
from types import SimpleNamespace

from cornet.workflows import catalog


def make_app(folder, name, ident, **extra):
    app = folder / f"{name}.app" / "Contents"
    app.mkdir(parents=True)
    (app / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": ident, "CFBundleName": name, **extra}))


def test_installed_apps_come_with_their_bundle_ids_and_helpers_are_left_out(tmp_path):
    make_app(tmp_path, "Microsoft Outlook", "com.microsoft.Outlook")
    make_app(tmp_path, "Calendar", "com.apple.iCal")
    make_app(tmp_path, "Menu Helper", "com.example.helper", LSUIElement=True)
    found = catalog.apps([tmp_path])
    assert [(e.label, e.id) for e in found] == [("Calendar", "com.apple.iCal"), ("Microsoft Outlook", "com.microsoft.Outlook")]


def test_suggestions_are_ranked_like_a_mention_list_and_a_connector_sits_above_its_app():
    pool = [catalog.Entry("app", "com.microsoft.Outlook", "Microsoft Outlook"), catalog.Entry("app", "com.apple.iCal", "Calendar"), catalog.Entry("app", "com.x", "Outlook Helper Tools"),
            catalog.Entry("connector", "google_calendar", "Google Calendar", belongs_to=("calendar",)), catalog.Entry("web", "web", "Web"), catalog.Entry("app", "com.y", "Tool for outlook")]
    assert [e.label for e in catalog.suggest("out", pool)] == ["Outlook Helper Tools", "Microsoft Outlook", "Tool for outlook"]    # starts with, then a word starts with, then contains
    assert [e.label for e in catalog.suggest("cal", pool)] == ["Calendar", "Google Calendar"] or [e.label for e in catalog.suggest("cal", pool)] == ["Google Calendar", "Calendar"]
    ranked = [e.label for e in catalog.suggest("", pool)]
    assert ranked.index("Google Calendar") < ranked.index("Calendar")                  # the connector is offered first: it also works while the Mac is locked
    assert catalog.suggest("zzz", pool) == [] and len(catalog.suggest("", [catalog.Entry("app", f"c{i}", f"App {i}") for i in range(20)])) == catalog.MAX_SUGGESTIONS


def test_actions_are_suggested_with_the_ones_not_yet_available_last_and_a_tag_is_checked_against_what_exists(monkeypatch):
    rows = catalog.actions_for("")
    assert rows[0][3] is True and rows[-1][3] is False and [r[0] for r in catalog.actions_for("not")] == ["notify", "note"]
    pool = [catalog.Entry("app", "com.a", "A")]
    assert catalog.state("app", "com.a", pool) == "ok" and catalog.state("app", "com.gone", pool) == "missing" and catalog.state("web", "web", pool) == "ok"
    monkeypatch.setattr(catalog.connectors, "load", lambda: [SimpleNamespace(id="gmail", name="Gmail", enabled=True, apps=["mail"]), SimpleNamespace(id="off", name="Off", enabled=False, apps=[])])
    labels = [e.label for e in catalog.entries(app_list=[])]
    assert labels == ["Gmail", "Web"]                                                  # a connector that is switched off is not offered
