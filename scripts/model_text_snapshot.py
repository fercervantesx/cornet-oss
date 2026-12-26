"""A fingerprint of everything the model reads that is written in the source: the system prompts, the tools' names, signatures and docstrings, and the decision model's questions and hints.

That text is behaviour: a changed sentence changes what Cornet does. tests/test_repo_rules.py fails when it differs from tests/model_text.json, so a change is always a deliberate act:
    python scripts/model_text_snapshot.py --update     # after changing model-facing text on purpose, and running the evals that cover it
"""

from __future__ import annotations

import ast
import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SNAPSHOT = REPO / "tests" / "model_text.json"
CONSTANT_FILES = ("src/cornet/agent/prompts.py", "src/cornet/agent/intent.py", "src/cornet/agent/choices.py", "src/cornet/agent/alerts.py", "src/cornet/agent/localjev.py")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def constants(path: Path) -> dict[str, str]:
    """Module-level names that hold text for the model: strings, and dicts or tuples made only of strings."""
    found = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            try:
                value = ast.literal_eval(node.value)
            except (ValueError, SyntaxError):
                continue
            texts = [value] if isinstance(value, str) else [x for x in (value.values() if isinstance(value, dict) else value if isinstance(value, (tuple, list)) else []) if isinstance(x, str)]
            for target in targets:
                if isinstance(target, ast.Name) and texts and target.id.isupper():
                    found[f"{path.name}:{target.id}"] = digest(json.dumps(value, sort_keys=True, ensure_ascii=False))
    return found


def tools(path: Path) -> dict[str, str]:
    """Each @tool function: its name, signature and docstring are what the model sees."""
    found = {}
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.FunctionDef) and any((isinstance(d, ast.Name) and d.id == "tool") or (isinstance(d, ast.Attribute) and d.attr == "tool") for d in node.decorator_list):
            signature = ast.unparse(node.args) + " -> " + (ast.unparse(node.returns) if node.returns else "")
            found[f"tool:{node.name}"] = digest(signature + "\n" + (ast.get_docstring(node) or ""))
    return found


def snapshot() -> dict[str, str]:
    out: dict[str, str] = {}
    for name in CONSTANT_FILES:
        out.update(constants(REPO / name))
    for path in sorted((REPO / "src/cornet/agent/toolset").glob("*.py")):
        out.update(tools(path))
    return dict(sorted(out.items()))


if __name__ == "__main__":
    if "--update" in sys.argv:
        SNAPSHOT.write_text(json.dumps(snapshot(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {SNAPSHOT.relative_to(REPO)}: {len(snapshot())} entries")
    else:
        print(json.dumps(snapshot(), indent=1, ensure_ascii=False))
