"""errors.log: the whole traceback of a failure, kept for Settings > Troubleshooting and the support bundle (the menu and the phone
show only the error's message)."""

import traceback
from datetime import datetime
from pathlib import Path


ERROR_LOG = Path.home() / "Library/Application Support/Cornet/errors.log"
ERROR_LOG_LIMIT = 1_000_000


def log_exception(where: str) -> None:
    # The menu and the phone show an error's name and message only. This keeps the whole traceback of the exception
    # being handled, so "IndexError: list index out of range" can be traced to the line that raised it.
    try:
        ERROR_LOG.parent.mkdir(parents=True, exist_ok=True)
        if ERROR_LOG.exists() and ERROR_LOG.stat().st_size > ERROR_LOG_LIMIT:
            ERROR_LOG.replace(ERROR_LOG.with_name(ERROR_LOG.name + ".old"))
        with ERROR_LOG.open("a") as f:
            f.write(f"--- {datetime.now():%Y-%m-%d %H:%M:%S}  {where}\n{traceback.format_exc()}\n")
    except OSError:
        pass   # logging a failure must never cause another
