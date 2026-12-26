"""The folder one request works in: pictures made for it, files it reads and writes (`in/`, `out/`), kept a week.

Everything the agent makes (generate_image, run_python) lands here and nowhere else: the paths it names are checked to stay inside, so a name from a web page or
a model can never reach the rest of the disk."""

import secrets
import shutil
import time
from pathlib import Path

ROOT = Path.home() / "Library/Application Support/Cornet/work"
KEEP, DAYS = 30, 7          # folders kept: the newest this many, and none older than this many days
MAX_FILE_BYTES = 64_000_000  # one file: what the sandbox may write and what is delivered
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def prune(root: Path = ROOT, keep: int = KEEP, days: int = DAYS, now: float | None = None) -> None:
    """Old request folders go: all but the newest `keep`, and any older than `days`."""
    now = time.time() if now is None else now
    folders = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True) if root.is_dir() else []
    for index, folder in enumerate(folders):
        if index >= keep or now - folder.stat().st_mtime > days * 86400:
            shutil.rmtree(folder, ignore_errors=True)


def new_folder(root: Path = ROOT, now: float | None = None) -> Path:
    """A fresh folder for one request, with `in/` and `out/` inside."""
    prune(root, keep=KEEP - 1, now=now)   # room for the new one
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    folder = root / f"{stamp}-{secrets.token_hex(2)}"
    (folder / "in").mkdir(parents=True)
    (folder / "out").mkdir()
    return folder


def inside(folder: Path, name: str) -> Path | None:
    """The file `name` names, when it is inside `folder` (and is a real file there), else None. `..`, absolute paths and links out are all refused."""
    if not name or "\x00" in name:
        return None
    path = (folder / name).resolve()
    try:
        path.relative_to(folder.resolve())
    except ValueError:
        return None
    return path if path.is_file() else None


def unique(folder: Path, stem: str, suffix: str) -> Path:
    """`out/<stem>-1.png`, `-2`, ...: a name nothing has taken."""
    out = folder / "out"
    n = 1
    while (out / f"{stem}-{n}{suffix}").exists():
        n += 1
    return out / f"{stem}-{n}{suffix}"


def listing(folder: Path) -> list[tuple[str, int]]:
    """What is in `out/`: (name relative to the folder, size), for the model to see what a run made."""
    return sorted((str(p.relative_to(folder)), p.stat().st_size) for p in (folder / "out").rglob("*") if p.is_file())


PLACES = ("Desktop", "Downloads", "Documents", "Pictures")   # where the person's own files may be copied in from: the places they keep things they work on
FILE_TYPES = {*IMAGE_TYPES, ".gif", ".svg", ".pdf", ".txt", ".md", ".csv", ".json"}
MAX_IN_BYTES = 16_000_000
MAX_DOWNLOAD_BYTES = 8_000_000


class NotBrought(ValueError):
    """Why a file cannot be brought in, in words for the model."""


def bring_from_disk(folder: Path, source: str, home: Path | None = None) -> Path:
    """Copies one of the person's own files (from Desktop, Downloads, Documents or Pictures) into `in/`. Anything else is refused."""
    home = (home or Path.home()).resolve()
    path = Path(source).expanduser()
    path = (home / path).resolve() if not path.is_absolute() else path.resolve()
    if not any(path.is_relative_to(home / place) for place in PLACES):
        raise NotBrought(f"Only files in {', '.join(PLACES)} can be brought in (not {source!r}). Ask the person where it is if you cannot tell.")
    if not path.is_file() or path.suffix.lower() not in FILE_TYPES:
        raise NotBrought(f"{source!r} is not a file of a kind that can be brought in ({', '.join(sorted(FILE_TYPES))}).")
    if path.stat().st_size > MAX_IN_BYTES:
        raise NotBrought(f"{path.name} is over {MAX_IN_BYTES // 1_000_000} MB.")
    target = folder / "in" / path.name
    n = 1
    while target.exists():
        n += 1
        target = folder / "in" / f"{path.stem}-{n}{path.suffix}"
    target.write_bytes(path.read_bytes())
    return target


def save_download(folder: Path, data: bytes, content_type: str, name_hint: str = "web") -> Path:
    """Saves a picture fetched from the web into `in/`. Only pictures, and only up to a size."""
    kind = content_type.split(";")[0].strip().lower()
    suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}.get(kind)
    if suffix is None:
        raise NotBrought(f"That address is not a picture ({kind or 'unknown type'}). Use the address of the image file itself.")
    if len(data) > MAX_DOWNLOAD_BYTES:
        raise NotBrought(f"That picture is over {MAX_DOWNLOAD_BYTES // 1_000_000} MB.")
    stem = "".join(c if c.isalnum() else "-" for c in name_hint)[:24].strip("-") or "web"
    target = folder / "in" / f"{stem}{suffix}"
    n = 1
    while target.exists():
        n += 1
        target = folder / "in" / f"{stem}-{n}{suffix}"
    target.write_bytes(data)
    return target


def newest_download(home: Path | None = None, within: float = 900, now: float | None = None) -> Path:
    """The file that arrived in Downloads most recently (within `within` seconds, not one still being written): what the person's browser just saved."""
    home = (home or Path.home()).resolve()
    now = time.time() if now is None else now
    fresh = [p for p in (home / "Downloads").glob("*") if p.is_file() and p.suffix.lower() in FILE_TYPES and 0 <= now - p.stat().st_mtime <= within]
    if not fresh:
        raise NotBrought(f"Nothing new has arrived in Downloads in the last {int(within // 60)} minutes (a download in progress ends in .crdownload or .download until it is done). Check the download finished.")
    return max(fresh, key=lambda p: p.stat().st_mtime)
