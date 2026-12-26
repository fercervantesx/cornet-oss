"""Python for the agent, inside a sandbox: `run_python` (agent/toolset/files.py) lands here.

The code runs in a second process of Cornet's own program (tools/pyworker.py) under macOS's `sandbox-exec`: it can read the program's own files and
read and write the request's folder (tools/workshop.py), and nothing else. No network, no other programs, no reading the person's files, no mach services
beyond a few the runtime needs. CPU time, file size and open files are limited, the wall clock kills it, and its environment holds no secrets. The audit hook
in the worker says why a call was refused, in words the model can act on; the sandbox is what actually holds."""

import os
import resource
import signal
import site
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from cornet.tools import workshop

TIMEOUT = 90               # seconds of wall clock
CPU_SECONDS = 60
MAX_OUTPUT = 8000          # characters of what it printed that the model gets
MAX_CODE = 20000           # characters of code
MAX_FOLDER_BYTES = 200_000_000
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
MACH = ("com.apple.system.logger", "com.apple.system.notification_center", "com.apple.cfprefsd.daemon", "com.apple.cfprefsd.agent", "com.apple.logd",
        "com.apple.diagnosticd")


@dataclass
class Result:
    ok: bool
    text: str                          # what it printed, or why it failed: for the model
    files: list[tuple[str, int]]       # what `out/` holds afterwards


def _q(path) -> str:
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def readable() -> list[str]:
    """The program's own files the worker must read: its interpreter and libraries (from a checkout) or the app bundle (frozen)."""
    paths = {sys.prefix, sys.base_prefix, sys.exec_prefix, *site.getsitepackages(), str(Path(os.path.realpath(sys.executable)).parents[1])}
    if getattr(sys, "frozen", False):
        paths.add(str(Path(sys.executable).resolve().parents[1]))   # Cornet.app/Contents
        paths.add(getattr(sys, "_MEIPASS", sys.prefix))
    else:
        paths.add(str(Path(__file__).resolve().parent))   # the worker script itself
    return sorted(p for p in paths if p)


def profile(folder: Path) -> str:
    """The sandbox rules: allow what a program needs, then take away the network, other programs, the person's files and everything outside the folder."""
    real, listed = os.path.realpath(sys.executable), sys.executable
    reads = " ".join(f"(subpath {_q(p)})" for p in [*readable(), folder.resolve()])
    return "\n".join([
        "(version 1)", "(allow default)",
        "(deny network*)", "(deny process-fork)", "(deny process-exec*)", f"(allow process-exec* (literal {_q(real)}) (literal {_q(listed)}))",
        "(deny mach-lookup)", "(allow mach-lookup " + " ".join(f"(global-name {_q(n)})" for n in MACH) + ")",
        "(deny file-write*)", f"(allow file-write* (subpath {_q(folder.resolve())}) (literal \"/dev/null\") (literal \"/dev/dtracehelper\"))",
        '(deny file-read* (subpath "/Users") (subpath "/Volumes") (subpath "/private/var/folders") (subpath "/Library/Keychains") (subpath "/private/etc"))',
        f"(allow file-read* {reads})",
        "(allow file-read-metadata)",   # that a path exists and how big it is (the frozen program checks the folders above its own); listing or reading what is there stays denied
    ])


def command(job: Path) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--py-worker", str(job)]
    return [sys.executable, "-I", str(Path(__file__).with_name("pyworker.py")), str(job)]   # from a checkout: the worker is a plain script (it imports nothing of Cornet)


def _limits() -> None:
    """In the child, before the program starts: a new process group (so the kill reaches everything) and ceilings on CPU, file size and open files."""
    os.setsid()
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (workshop.MAX_FILE_BYTES, workshop.MAX_FILE_BYTES))
    resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def refusal(code: str) -> str | None:
    """Why this code is not run at all (too long), or None."""
    if len(code) > MAX_CODE:
        return f"The code is {len(code)} characters; at most {MAX_CODE}. Split the work into two runs."
    return None


def run(code: str, folder: Path, timeout: float = TIMEOUT) -> Result:
    """Runs `code` with the folder as its working directory. `in/` holds its inputs, it writes its results to `out/`."""
    problem = refusal(code)
    if problem:
        return Result(False, problem, workshop.listing(folder))
    (folder / "tmp").mkdir(exist_ok=True)
    job, rules = folder / "job.py", folder / "job.sb"
    job.write_text(code)
    rules.write_text(profile(folder))
    env = {"PATH": "/usr/bin:/bin", "HOME": str(folder), "TMPDIR": str(folder / "tmp"), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", "LANG": "en_US.UTF-8"}
    try:
        child = subprocess.Popen([SANDBOX_EXEC, "-f", str(rules), *command(job)], cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, preexec_fn=_limits)
    except OSError as problem:
        return Result(False, f"Python could not be started here ({problem}).", workshop.listing(folder))
    try:
        raw, _ = child.communicate(timeout=timeout)
        ended = "" if child.returncode == 0 else f"\n[stopped with exit code {child.returncode}" + (": it ran out of CPU time or memory]" if child.returncode in (-9, -24, 137, 152) else "]")
    except subprocess.TimeoutExpired:
        os.killpg(child.pid, signal.SIGKILL)
        raw, _ = child.communicate()
        ended = f"\n[stopped after {int(timeout)} seconds: it was still running. Make the work smaller, or write results as you go.]"
    text = raw.decode("utf-8", "replace")
    text = (text if len(text) <= MAX_OUTPUT else "[earlier output left out]\n" + text[-MAX_OUTPUT:]) + ended
    for leftover in (job, rules):
        leftover.unlink(missing_ok=True)
    size = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
    if size > MAX_FOLDER_BYTES:
        for p in (folder / "out").rglob("*"):
            if p.is_file():
                p.unlink()
        return Result(False, text + f"\nThe files it wrote were over {MAX_FOLDER_BYTES // 1_000_000} MB together and were removed. Write less.", workshop.listing(folder))
    return Result(child.returncode == 0 and not ended, text.strip() or "(it printed nothing)", workshop.listing(folder))
