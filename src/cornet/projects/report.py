"""What the person is told when a project ends or pauses: a short conclusion with what was made and what was not (shown on the card and the phone, never spoken in full)."""

from __future__ import annotations

from pathlib import Path

from cornet.projects import model


def files_made(out: Path) -> dict[str, int]:
    """{folder: number of files} for what the project made (files directly in out/ are under "")."""
    counts: dict[str, int] = {}
    for path in sorted(out.rglob("*")) if out.is_dir() else []:
        if path.is_file() and not path.name.startswith("."):
            parts = path.relative_to(out).parts
            folder = parts[0] if len(parts) > 1 else ""
            counts[folder] = counts.get(folder, 0) + 1
    return counts


def conclusion(project: model.Project, out: Path | None = None) -> str:
    done = [s for s in project.steps if s.status == "done"]
    skipped = [s for s in project.steps if s.status == "skipped"]
    total = len(project.steps)
    head = {"done": f"Finished: {len(done)} of {total} steps done.", "paused": f"Paused after {len(done)} of {total} steps.", "cancelled": "Cancelled.",
            "failed": "Could not be finished."}.get(project.status, project.note)
    lines = [head]
    if project.status == "paused" and project.note:
        lines.append(project.note)
    if project.status == "done" and done and done[-1].summary:
        lines.append(done[-1].summary)   # the last step checks the whole result: its report is the conclusion
    if skipped:
        lines.append("Could not do: " + "; ".join(s.title for s in skipped) + ".")
    counts = files_made(out) if out is not None else {}
    if counts:
        parts = [f"{name or 'top level'} ({n})" for name, n in counts.items()]
        lines.append(f"{sum(counts.values())} files made: " + ", ".join(parts[:8]) + ("…" if len(parts) > 8 else "") + ". They are in the project's folder on your Mac.")
    if project.status == "paused":
        lines.append("Say \"resume the project\" to carry on.")
    return "\n\n".join(lines)
