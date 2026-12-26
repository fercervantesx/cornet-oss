from cornet.agent import skills

TEXT = """---
name: Demo
apps: Pages, Numbers
version: 2
verified: eval demo   # why it is true
---
Export is under File > Export To.
Second line.
"""


def test_a_skill_is_read_from_front_matter_and_needs_apps_name_and_body():
    s = skills.parse(TEXT)
    assert s.name == "Demo" and s.apps == ("Pages", "Numbers") and s.version == 2 and s.verified == "eval demo"
    assert s.body == "Export is under File > Export To. Second line."
    assert skills.parse("no front matter") is None
    assert skills.parse("---\nname: x\n---\nbody") is None            # no apps
    assert skills.parse("---\nname: x\napps: A\n---\n") is None        # no body


def test_a_skill_is_shown_only_for_its_app_and_never_more_than_two_and_the_built_ins_load():
    pages = skills.parse(TEXT)
    assert "Export is under" in skills.note("pages", [pages]) and skills.note("Keynote", [pages]) == "" and skills.note(None, [pages]) == ""
    many = [skills.Skill(f"s{i}", f"s{i}", ("A",), f"body {i}") for i in range(5)]
    assert skills.note("A", many).count("Note about A") == skills.MAX_LOADED
    names = {s.name for s in skills.load([(skills.ROOT / "skills", "built-in")])}
    assert {"TextEdit plain text", "Finder keys"} <= names
    assert "Format > Make Plain Text" in skills.note("TextEdit", skills.load([(skills.ROOT / "skills", "built-in")]))


def test_a_body_is_cut_at_the_limit():
    assert len(skills.parse("---\nname: x\napps: A\n---\n" + "a " * 2000).body) <= skills.MAX_BODY


def test_a_person_can_turn_a_skill_off(monkeypatch):
    from cornet.agent import skills
    found = skills.parse("---\nname: Pages export\napps: Pages\nversion: 1\nverified: eval demo\n---\nExport is under File > Export To.\n", "user", "pages")
    assert "Export is under" in skills.note("Pages", [found])
    monkeypatch.setattr(skills, "disabled", lambda: frozenset({"pages"}))
    assert skills.note("Pages", [found]) == ""


def test_the_skills_list_has_the_built_in_skills_then_the_persons_own_and_no_catalog():
    from types import SimpleNamespace
    from cornet.app.settings_window.skills_ui import build_rows
    built, own = SimpleNamespace(id="a", name="A", apps=("A",), body="x"), SimpleNamespace(id="b", name="B", apps=("B",), body="y")
    rows = build_rows([built], [own], {"b"})
    assert [(r["id"], r["tag"], r["on"]) for r in rows] == [("a", "Built in", True), ("b", "Yours", False)] and not any("action" in r for r in rows)
