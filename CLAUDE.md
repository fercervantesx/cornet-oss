# Cornet

A macOS menu-bar voice assistant (Python, PyObjC, Strands Agents). The code is in `src/cornet/`.

Done means `.venv/bin/python -m pytest -q` passes. It runs ruff, pyflakes and the repository rules (`tests/test_repo_rules.py`); a failing rule says what to change.

What the checks cannot decide:

- `agent/` decides, `tools/` acts; the model-facing tool text (`agent/toolset/`) is prompt text. Model-facing text is behaviour: change it only on purpose, then `python scripts/model_text_snapshot.py --update` and say so.
- Do not reformat existing code (no `ruff format`, no import reordering in files you do not otherwise change), and do not add per-file ignores.
- In tests, patch a name in the module whose code reads it, not where it is defined. Tests run on a real Mac session: patch anything that reads the screen, the window list or the mouse, and never leave a real window open.
