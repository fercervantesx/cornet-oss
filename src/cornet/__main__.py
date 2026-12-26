"""`python -m cornet` starts the menu-bar app (`--selftest` checks a built bundle instead, see app/selftest.py).

build.sh copies this file beside the package as PyInstaller's entry script, so it uses absolute imports only."""

import multiprocessing
import sys

if sys.argv[1:2] == ["--py-worker"]:   # the agent's sandboxed Python (tools/pysandbox.py): this program again, without the app
    from cornet.tools.pyworker import main as worker
    worker(sys.argv[2])
    raise SystemExit(0)

from cornet.app.menubar import main  # noqa: E402 (only after the worker check: the app's modules are not needed there)

if __name__ == "__main__":
    multiprocessing.freeze_support()  # frozen app: worker processes must not re-run main()
    main()
