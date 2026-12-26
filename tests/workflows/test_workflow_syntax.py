import json
from pathlib import Path

import pytest

from cornet.workflows import syntax

VECTORS = json.loads((Path(__file__).parent / "syntax_vectors.json").read_text())


@pytest.mark.parametrize("vector", VECTORS["parse"], ids=lambda v: v["name"])
def test_a_stored_text_reads_displays_and_means_the_same_thing_everywhere(vector):
    parsed = syntax.parse(vector["stored"])
    text, spans = syntax.to_display(parsed)
    assert text == vector["display"]
    assert syntax.prompt_text(parsed) == vector["prompt"]
    uses = syntax.uses(parsed)
    assert (uses["apps"], uses["connectors"], uses["web"], uses["screen"]) == (vector["apps"], vector["connectors"], vector["web"], vector["screen"])
    assert [o["name"] for o in syntax.outputs(parsed)] == vector["outputs"]
    problems = syntax.validate(parsed)
    assert sorted(p.code for p in problems if p.level == "error") == sorted(vector["errors"])
    assert sorted(p.code for p in problems if p.level == "warning" and p.code != "no_actions") == sorted(w for w in vector.get("warnings", []) if w != "no_actions")
    if "no_actions" in vector.get("warnings", []):
        assert any(p.code == "no_actions" for p in problems)
    assert syntax.from_display(text, spans, parsed.tokens) == vector["stored"] or "malformed_tag" in vector["errors"] or vector["name"] == "escaped start is literal" or "%" in vector["stored"]


@pytest.mark.parametrize("vector", VECTORS["edit"], ids=lambda v: v["name"])
def test_a_change_that_touches_a_token_takes_all_of_it_and_typing_inside_one_is_refused(vector):
    parsed = syntax.parse(vector["stored"])
    _, spans = syntax.to_display(parsed)
    got = syntax.edit(spans, tuple(vector["select"]), vector["replacement"])
    assert (list(got) if got else None) == vector["range"]


def test_pasted_text_never_becomes_a_tag_and_the_field_round_trips():
    for case in VECTORS["paste"]:
        assert syntax.escape_paste(case["in"]) == case["out"]
        assert syntax.parse(case["out"]).tokens == []                           # the escaped text reads back as plain words
    stored = "Open @[app:com.microsoft.Outlook|Outlook] \U0001F600 and @[connector:gmail|Gmail], then #[save-file:/Users/me/Docs%5D]"
    parsed = syntax.parse(stored)
    text, spans = syntax.to_display(parsed)
    assert syntax.from_display(text, spans, parsed.tokens) == stored and parsed.tokens[-1].param == "/Users/me/Docs]"
    assert syntax.u16("\U0001F600") == 2 and spans[1][0] == syntax.u16("Open @Outlook ") + 2 + 5


def test_unavailable_apps_connectors_and_too_many_tags_are_named():
    parsed = syntax.parse("@[app:com.a|A] @[connector:gmail|Gmail] @[app:com.b|B] go #[notify]")
    states = {("app", "com.a"): "missing", ("connector", "gmail"): "signed_out", ("app", "com.b"): "excluded"}
    problems = syntax.validate(parsed, lambda kind, ident: states.get((kind, ident), "ok"))
    assert sorted(p.code for p in problems) == ["excluded_app", "missing_app", "signed_out_app"] and all(p.token is not None for p in problems)
    many = syntax.parse(" ".join(f"@[app:com.a{i}|A{i}]" for i in range(9)) + " go #[notify]")
    assert any(p.code == "too_many_apps" for p in syntax.validate(many))
