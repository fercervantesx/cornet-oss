"""The files Cornet itself made: where they are, a note for the model so it knows them in the next request, and the small file operations on them (zip, open, show in Finder).

Cornet's own folders are the only place these functions read from, so none of them touches Desktop, Documents or Downloads (which asks the person for permission): what Cornet made it can find, zip and open without asking macOS."""

from __future__ import annotations

import subprocess
import time
import zipfile
from pathlib import Path

from cornet.tools import workshop

SUPPORT = Path.home() / "Library/Application Support/Cornet"
MAX_ZIP_BYTES = 500 * 1024 * 1024
RECENT_HOURS = 24


def roots() -> tuple[Path, ...]:
    return (workshop.ROOT, SUPPORT / "projects")


def within(path: Path) -> bool:
    """Whether `path` is inside one of Cornet's own folders (links and `..` resolved)."""
    try:
        real = path.expanduser().resolve()
    except OSError:
        return False
    return any(real == r.resolve() or r.resolve() in real.parents for r in roots())


def _outputs(now: float) -> list[tuple[float, str, Path, list[Path]]]:
    """(newest time, label, folder, files) for each request folder and each project that made files in the last RECENT_HOURS."""
    found = []
    candidates = []
    if workshop.ROOT.is_dir():
        candidates += [("request", p / "out") for p in workshop.ROOT.iterdir() if p.is_dir()]
    projects = SUPPORT / "projects"
    if projects.is_dir():
        for p in projects.iterdir():
            label = "project"
            try:
                import json
                label = "project: " + json.loads((p / "project.json").read_text(encoding="utf-8")).get("name", "")[:50]
            except (OSError, ValueError):
                pass
            candidates.append((label, p / "work" / "out"))
    for label, out in candidates:
        files = [f for f in out.rglob("*") if f.is_file() and not f.name.startswith(".")] if out.is_dir() else []
        if not files:
            continue
        newest = max(f.stat().st_mtime for f in files)
        if now - newest <= RECENT_HOURS * 3600:
            found.append((newest, label, out, files))
    return sorted(found, key=lambda item: item[0], reverse=True)


def note(now: float | None = None, limit: int = 3) -> str:
    """One short paragraph for the model: where the files Cornet made lately are, so "the files", "them" or "the sounds" are known without searching the person's folders."""
    parts = []
    for _, label, out, files in _outputs(time.time() if now is None else now)[:limit]:
        zips = [f.name for f in files if f.suffix.lower() == ".zip"]
        sample = ", ".join(sorted(f.name for f in files if f.suffix.lower() != ".zip")[:3])
        parts.append(f"{label}: {len(files)} files in {out} (e.g. {sample})" + (f"; zip: {', '.join(zips[:2])}" if zips else ""))
    if not parts:
        return ""
    return ("Files Cornet made recently, which the person means by \"the files\", \"them\" or \"what you made\" unless they say otherwise. Use these paths: do not search their folders. "
            + " | ".join(parts))[:900]


def zip_paths(paths: list[str], name: str, dest: Path) -> Path:
    """One zip file in `dest` holding the given files and folders (all inside Cornet's own folders). Raises ValueError with words for the person when something is not allowed."""
    if not paths:
        raise ValueError("Say which files or folders to zip.")
    stem = "".join(c for c in (name.strip() or "files") if c.isalnum() or c in " -_.")[:60].rstrip(".") or "files"
    stem = stem[:-4] if stem.lower().endswith(".zip") else stem
    items = []
    for raw in paths:
        path = Path(raw).expanduser()
        if not path.exists() or not within(path):
            raise ValueError(f"{raw} is not something Cornet made, so it cannot be zipped here.")
        items.append(path.resolve())
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / f"{stem}.zip"
    n = 1
    while target.exists():
        n += 1
        target = dest / f"{stem}-{n}.zip"
    total = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for item in items:
            files = [item] if item.is_file() else [f for f in sorted(item.rglob("*")) if f.is_file()]
            for f in files:
                if f.resolve() == target.resolve():
                    continue
                total += f.stat().st_size
                if total > MAX_ZIP_BYTES:
                    target.unlink(missing_ok=True)
                    raise ValueError("That is more than 500 MB: zip fewer files.")
                archive.write(f, (f.relative_to(item.parent) if item.is_dir() else Path(f.name)).as_posix())
    return target


def open_path(raw: str, reveal: bool = False) -> str:
    """Opens a file or folder Cornet made with its own app, or shows it in Finder: no Terminal. Returns "" or why not."""
    path = Path(raw).expanduser()
    if not path.exists() or not within(path):
        return f"{raw} is not something Cornet made."
    result = subprocess.run(["open", "-R", str(path)] if reveal else ["open", str(path)], capture_output=True, text=True, timeout=10)
    return "" if result.returncode == 0 else (result.stderr.strip() or "it would not open")[:200]
