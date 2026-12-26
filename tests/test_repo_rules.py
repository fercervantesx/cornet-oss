"""The repository's conventions, as checks. Each one used to be a sentence in CLAUDE.md ; a failing test now says what to do, so nobody has to read the sentence first."""

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
PACKAGE = SRC / "cornet"


def test_no_python_module_sits_in_the_repository_root_and_src_holds_only_the_package_and_num2words():
    # New code goes into the package of its responsibility (src/cornet/<package>/); src/num2words.py stays top-level because Misaki imports it by that name.
    assert not list(REPO.glob("*.py")), [p.name for p in REPO.glob("*.py")]
    assert {p.name for p in SRC.iterdir() if not p.name.startswith((".", "_")) and p.suffix != ".egg-info" and not p.name.endswith(".egg-info")} == {"cornet", "num2words.py"}


def test_every_folder_of_tests_mirrors_a_package_of_the_app_or_the_scripts():
    # tests/agent tests cornet.agent, tests/loop cornet.loop, and so on; tests/scripts tests scripts/.
    packages = {p.name for p in PACKAGE.iterdir() if p.is_dir() and not p.name.startswith("_")} | {"scripts"}
    folders = {p.name for p in (REPO / "tests").iterdir() if p.is_dir() and not p.name.startswith(("_", "."))}
    assert folders <= packages, sorted(folders - packages)


def test_every_settings_tab_is_an_objc_category_and_is_imported_by_the_window():
    # Plain mixins would give methods that are not Objective-C selectors, so a button would do nothing; a tab that window.py never imports adds no methods at all.
    window = (PACKAGE / "app/settings_window/window.py").read_text()
    for path in sorted((PACKAGE / "app/settings_window").glob("tab_*.py")):
        assert "objc.Category(" in path.read_text(), f"{path.name} must be an objc.Category module"
        assert re.search(rf"\b{path.stem}\b", window), f"{path.name} is not imported by settings_window/window.py"


def test_every_card_part_is_an_objc_category_loaded_by_the_overlay():
    overlay = (PACKAGE / "app/card/ask_overlay.py").read_text()
    for path in sorted((PACKAGE / "app/card").glob("*.py")):
        if path.name in ("__init__.py", "ask_overlay.py", "core.py", "style.py", "widgets.py", "compact.py"):
            continue
        assert "objc.Category(" in path.read_text(), f"{path.name} must be an objc.Category module"
        assert re.search(rf"\b{path.stem}\b", overlay), f"{path.name} is not imported by card/ask_overlay.py"


def test_every_acting_tool_is_in_the_gate_and_every_gated_action_is_a_tool():
    # A new tool goes into SAFE or ACTING (toolset.build asserts it); an acting one also into gate.ACTIONS, or it would run without ever asking.
    from cornet.agent import gate
    from cornet.agent.toolset import ACTING, SAFE
    assert set(ACTING) == gate.ACTIONS, sorted(set(ACTING) ^ gate.ACTIONS)
    assert not set(ACTING) & set(SAFE)


def test_files_the_app_ships_are_found_through_paths_root_not_the_modules_own_location():
    allowed = {"src/cornet/paths.py", "src/cornet/tools/pysandbox.py", "src/cornet/app/pages/artifact.py"}   # each has a frozen-build branch beside it
    found = {str(p.relative_to(REPO)) for p in PACKAGE.rglob("*.py") if "__file__" in p.read_text()}
    assert found <= allowed, sorted(found - allowed)


def test_every_data_folder_read_through_paths_root_is_added_to_the_build():
    # New data also needs an --add-data in build.sh, or it is missing from the shipped app (vendor/ is fetched by the build's own scripts).
    build = (REPO / "build.sh").read_text()
    names = {m for p in PACKAGE.rglob("*.py") for m in re.findall(r'ROOT / "([^"]+)"', p.read_text())} - {"vendor"}
    assert all(f'--add-data "{name}:' in build for name in names), sorted(n for n in names if f'--add-data "{n}:' not in build)


def test_the_linter_exceptions_that_predate_it_only_shrink():
    # pyproject.toml per-file-ignores are findings from before the linter: fix one and delete its line; never add one.
    import tomllib
    ignores = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["ruff"]["lint"]["per-file-ignores"]
    assert len(ignores) <= 28, f"{len(ignores)} entries: new code must not add exceptions"
    assert all((REPO / name).exists() for name in ignores), [n for n in ignores if not (REPO / n).exists()]


def test_text_the_model_reads_changes_only_on_purpose():
    # Prompts, tool names, signatures and docstrings, and the decision model's questions are behaviour. A change fails here; after the evals that cover it, run
    # `python scripts/model_text_snapshot.py --update` and commit tests/model_text.json with the change.
    sys.path.insert(0, str(REPO / "scripts"))
    try:
        import model_text_snapshot
    finally:
        sys.path.pop(0)
    expected = json.loads(model_text_snapshot.SNAPSHOT.read_text())
    now = model_text_snapshot.snapshot()
    changed = sorted(k for k in expected.keys() & now.keys() if expected[k] != now[k])
    assert not changed and expected.keys() == now.keys(), {"changed": changed, "added": sorted(now.keys() - expected.keys()), "removed": sorted(expected.keys() - now.keys())}
    assert subprocess.run([sys.executable, str(REPO / "scripts/model_text_snapshot.py")], capture_output=True).returncode == 0


def test_no_module_assigns_the_same_top_level_name_twice():
    # The second assignment silently wins (a copied FILLER set sat twice in loop/recording.py). Overriding on purpose is allowed only where listed.
    on_purpose = {("src/cornet/agent/intent.py", "HINT_AT_FOR")}   # the evals' tunables override it (tunables.py)
    found = set()
    for path in PACKAGE.rglob("*.py"):
        seen: dict[str, int] = {}
        for node in ast.parse(path.read_text()).body:
            names = [t.id for t in node.targets if isinstance(t, ast.Name)] if isinstance(node, ast.Assign) else [node.target.id] if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) else []
            for name in names:
                seen[name] = seen.get(name, 0) + 1
        found |= {(str(path.relative_to(REPO)), name) for name, count in seen.items() if count > 1}
    assert found <= on_purpose, sorted(found - on_purpose)


def test_every_setting_the_code_reads_has_a_default_or_is_listed_as_a_developer_key():
    # settings.DEFAULTS is the list of settings; a key read from nowhere else is a typo or a setting nobody can turn on.
    from cornet import settings
    outside = {"agreed_terms", "trace", "explain_model_id", "browser_tools", "browser", "speech_model"}   # set in the file by hand or by the first-run guide, never in the window
    unknown = set()
    for path in PACKAGE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str) and ast.unparse(node.func.value) in ("settings", "self.settings", "self.get_settings()", "get_settings()")):
                unknown.add(node.args[0].value)
    assert unknown - set(settings.DEFAULTS) <= outside, sorted(unknown - set(settings.DEFAULTS) - outside)


def test_every_document_the_code_and_the_docs_point_to_exists():
    # A pointer to a deleted note sends the reader to nothing.
    missing = []
    for path in [*PACKAGE.rglob("*.py"), *(REPO / "tests").rglob("*.py"), *(REPO / "scripts").glob("*.py"), *(REPO / "docs").rglob("*.md"), REPO / "CLAUDE.md", REPO / "README.md", REPO / "pyproject.toml"]:
        for name in re.findall(r"(?<![\w/-])docs/(?:dev/)?[A-Za-z0-9_.-]+\.md", path.read_text(errors="ignore")):
            if not (REPO / name).exists() and path.parts[-3:-1] != ("docs", "reviews"):
                missing.append((str(path.relative_to(REPO)), name))
    assert not missing, missing
