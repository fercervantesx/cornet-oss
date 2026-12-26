# Contributing

Thanks for helping. Bugs, ideas and pull requests are all welcome.

## Report a bug

Open an issue with what you did, what you expected and what happened, plus your macOS version and Cornet's version (Finder > Cornet.app > Get Info). The menu bar item "Send Diagnostics…" writes a zip to your Desktop with recent logs and versions, your home folder and keys taken out. Nothing is sent anywhere; attach it if you can.

Security problems go through a private report instead: see [SECURITY.md](SECURITY.md).

## Send a change

1. Set up as in the README (`uv sync` and the fetch scripts), then run Cornet from source with `.venv/bin/python -m cornet`.
2. Read [AGENTS.md](AGENTS.md): it lists what the checks cannot decide (for example, the text the model sees is behaviour: change it only on purpose and update its snapshot with `python scripts/model_text_snapshot.py --update`).
3. Keep the change small and focused, and add or update a test for it. Tests run on a real Mac session, so patch anything that reads the screen, the window list or the mouse.
4. `.venv/bin/python -m pytest -q` must pass. It runs ruff, pyflakes and the repository rules.
5. Open the pull request with what changed and why, and how you checked it.

Contributions are accepted under [CLA.md](CLA.md); opening a pull request means you agree to it. The project is licensed under the [AGPL-3.0](LICENSE).

## Conduct

Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).
