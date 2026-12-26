"""The structured answers Cornet can send to the phone (PROTOCOL.md: `ui`), checked here before they leave the Mac.

The shape is json-render's: {"root": "id", "elements": {"id": {"type": ..., "props": {...}, "children": ["id", ...]}}}. The phone draws it from a fixed catalog
(Cornet-remote/src/ui/catalog.ts, which must list the same components and props): a spec is data, never code, and the only thing a person can tap is a link.
Anything outside the catalog is refused with a sentence the model can act on."""

from urllib.parse import urlsplit

MAX_ELEMENTS = 60
MAX_DEPTH = 6
MAX_TEXT = 400
MAX_COLUMNS, MAX_ROWS = 8, 30
TONES = ("good", "warn", "bad", "neutral")

# type -> prop -> kind. "text" is a short string, "tone" one of TONES, "int" a small whole number, "url" an https address.
CATALOG: dict[str, dict[str, str]] = {
    "Card": {"title": "text", "subtitle": "text"},
    "Stack": {"direction": "direction", "gap": "int"},
    "Heading": {"text": "text", "level": "int"},
    "Text": {"text": "text", "muted": "bool"},
    "Metric": {"label": "text", "value": "text", "note": "text"},
    "Table": {"columns": "columns", "rows": "rows"},
    "Badge": {"text": "text", "tone": "tone"},
    "Link": {"text": "text", "url": "url"},
}
CONTAINERS = ("Card", "Stack")   # the only elements with children
REQUIRED = {"Heading": ("text",), "Text": ("text",), "Metric": ("label", "value"), "Table": ("columns", "rows"), "Badge": ("text",), "Link": ("text", "url")}


class BadSpec(ValueError):
    """Why a spec cannot be shown, in words for the model."""


def _prop(kind: str, name: str, value) -> None:
    if kind == "text" and not (isinstance(value, str) and len(value) <= MAX_TEXT):
        raise BadSpec(f"{name} must be text of at most {MAX_TEXT} characters")
    elif kind == "int" and not (isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 24):
        raise BadSpec(f"{name} must be a whole number from 0 to 24")
    elif kind == "bool" and not isinstance(value, bool):
        raise BadSpec(f"{name} must be true or false")
    elif kind == "tone" and value not in TONES:
        raise BadSpec(f"{name} must be one of {', '.join(TONES)}")
    elif kind == "direction" and value not in ("row", "column"):
        raise BadSpec(f"{name} must be row or column")
    elif kind == "url":
        parts = urlsplit(value) if isinstance(value, str) and len(value) <= 600 else None
        if parts is None or parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise BadSpec(f"{name} must be a plain https address")
    elif kind == "columns":
        if not (isinstance(value, list) and 1 <= len(value) <= MAX_COLUMNS and all(isinstance(c, str) and len(c) <= 60 for c in value)):
            raise BadSpec(f"columns must be 1 to {MAX_COLUMNS} short texts")
    elif kind == "rows":
        if not (isinstance(value, list) and len(value) <= MAX_ROWS and all(isinstance(r, list) and all(isinstance(c, str) and len(c) <= 120 for c in r) for r in value)):
            raise BadSpec(f"rows must be at most {MAX_ROWS} lists of short texts")


def validate(spec) -> dict:
    """The spec itself when it is inside the catalog, else BadSpec. Nothing is repaired: a refusal says what to change."""
    if not isinstance(spec, dict) or not isinstance(spec.get("elements"), dict) or not isinstance(spec.get("root"), str):
        raise BadSpec('a spec is {"root": "id", "elements": {"id": {"type": ..., "props": {...}, "children": [...]}}}')
    elements, root = spec["elements"], spec["root"]
    if root not in elements or not 1 <= len(elements) <= MAX_ELEMENTS:
        raise BadSpec(f"root must name an element, and there can be 1 to {MAX_ELEMENTS} elements")
    for name, element in elements.items():
        if not isinstance(element, dict) or element.get("type") not in CATALOG:
            raise BadSpec(f"{name}: type must be one of {', '.join(CATALOG)}")
        kind, props, children = element["type"], element.get("props") or {}, element.get("children") or []
        if not isinstance(props, dict) or set(props) - set(CATALOG[kind]):
            raise BadSpec(f"{name}: {kind} takes only {', '.join(CATALOG[kind])}")
        for missing in (m for m in REQUIRED.get(kind, ()) if m not in props):
            raise BadSpec(f"{name}: {kind} needs {missing}")
        for prop, value in props.items():
            _prop(CATALOG[kind][prop], f"{name}.{prop}", value)
        if children and (kind not in CONTAINERS or not isinstance(children, list) or any(c not in elements for c in children)):
            raise BadSpec(f"{name}: only Card and Stack have children, and each must name an element")
    seen: set[str] = set()

    def walk(name: str, depth: int) -> None:
        if depth > MAX_DEPTH or name in seen:
            raise BadSpec(f"nesting is at most {MAX_DEPTH} deep and an element appears once")
        seen.add(name)
        for child in elements[name].get("children") or []:
            walk(child, depth + 1)
    walk(root, 1)
    return spec
