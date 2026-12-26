import pytest

from cornet.remote import ui_spec
from cornet.remote.server import make_event

GOOD = {"root": "c", "elements": {
    "c": {"type": "Card", "props": {"title": "Speedmaster"}, "children": ["m", "t", "b", "l"]},
    "m": {"type": "Metric", "props": {"label": "Cheapest", "value": "$5,052", "note": "eBay, pre-owned"}},
    "t": {"type": "Table", "props": {"columns": ["Seller", "Price"], "rows": [["eBay", "$5,052"], ["Chrono24", "$5,800"]]}},
    "b": {"type": "Badge", "props": {"text": "pre-owned", "tone": "neutral"}},
    "l": {"type": "Link", "props": {"text": "Open listing", "url": "https://www.ebay.com/itm/1"}}}}


def bad(**change):
    spec = {"root": "c", "elements": {"c": {"type": "Card", "props": {"title": "x"}, "children": ["m"]}, "m": {"type": "Text", "props": {"text": "hi"}}}}
    spec["elements"]["m"].update(change)
    return spec


def test_a_spec_inside_the_catalog_is_accepted():
    assert ui_spec.validate(GOOD) is GOOD
    assert make_event("ui", 4, spec=GOOD)["spec"] is GOOD   # the server carries it as one JSON frame


@pytest.mark.parametrize("spec, why", [
    ("not a spec", "a spec is"),
    ({"root": "x", "elements": {}}, "root must name"),
    (bad(type="Image"), "type must be one of"),
    (bad(props={"text": "hi", "onPress": "go"}), "takes only"),
    (bad(props={}), "needs text"),
    (bad(props={"text": "x" * 500}), "at most"),
    ({"root": "c", "elements": {"c": {"type": "Text", "props": {"text": "a"}, "children": ["c"]}}}, "only Card and Stack"),
    ({"root": "c", "elements": {"c": {"type": "Card", "props": {}, "children": ["c"]}}}, "appears once"),
    ({"root": "c", "elements": {"c": {"type": "Link", "props": {"text": "x", "url": "javascript:alert(1)"}}}}, "https"),
    ({"root": "c", "elements": {"c": {"type": "Link", "props": {"text": "x", "url": "http://shop.example"}}}}, "https"),
    ({"root": "c", "elements": {"c": {"type": "Link", "props": {"text": "x", "url": "https://user:pw@shop.example"}}}}, "https"),
    ({"root": "c", "elements": {"c": {"type": "Table", "props": {"columns": ["a"] * 9, "rows": []}}}}, "columns"),
    ({"root": "c", "elements": {"c": {"type": "Badge", "props": {"text": "x", "tone": "pink"}}}}, "tone"),
])
def test_anything_outside_the_catalog_is_refused_with_a_reason(spec, why):
    with pytest.raises(ui_spec.BadSpec, match=why):
        ui_spec.validate(spec)


def test_the_tool_sends_a_checked_spec_to_the_phone_and_says_so_otherwise():
    from types import SimpleNamespace
    from cornet.loop.remote_turns import RemoteMixin
    sent = []
    loop = SimpleNamespace(state={"remote_on": True}, remote_server=SimpleNamespace(notify=lambda kind, **f: sent.append((kind, f))))
    assert RemoteMixin.show_result(loop, GOOD) == "shown on the phone" and sent == [("ui", {"spec": GOOD})]
    assert RemoteMixin.show_result(loop, {"root": "x", "elements": {}}).startswith("not shown:") and len(sent) == 1
    loop.state = {"remote_on": False}
    assert "no phone is connected" in RemoteMixin.show_result(loop, GOOD)
