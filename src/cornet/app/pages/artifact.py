"""Pages Cornet writes to show you something: a diagram, a 3D model, a small interactive prototype.

The model writes one self-contained HTML page. It is untrusted code (it may have been steered by text Cornet read), so it is shown
only in a window that cannot reach out: the page carries a Content-Security-Policy that blocks every network request, form and frame,
the window drops every navigation, and the page's own storage is not kept. wrap() applies the policy; the window (artifact_window.py)
does the rest. three.js is added when the page uses it, so a page never needs to fetch anything.
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path
from cornet.paths import ROOT

from cornet.app.pages import page_style

MAX_BYTES = 400_000
FOLDER = Path.home() / "Library/Application Support/Cornet/pages"
KEEP = 30   # saved pages kept; the oldest go

CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:; "
       "font-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'; frame-src 'none'; object-src 'none'")


class ArtifactError(ValueError):
    pass


def three_source() -> str | None:
    """three.js, from the app bundle or the development vendor folder."""
    base = Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "frozen", False) else ROOT / "vendor"
    for candidate in (base / "three" / "three.min.js", ROOT / "vendor" / "three" / "three.min.js"):
        if candidate.exists():
            return candidate.read_text(errors="replace")
    return None


# Collects what a page's script gets wrong, so the model can be told (loop/actions.py show_page reads window.__cornet_errors).
ERROR_PROBE = ("window.__cornet_errors=[];addEventListener('error',function(e){__cornet_errors.push(e.message+' (line '+e.lineno+')')});"
               "var __ce=console.error;console.error=function(){__cornet_errors.push([].join.call(arguments,' '));__ce.apply(console,arguments)};"
               "addEventListener('unhandledrejection',function(e){__cornet_errors.push(String(e.reason))});")


def scene_source(name: str = "scene.js") -> str:
    """A script of Cornet's own that goes in after three.js: the small 3D helper (scene.js), or the welcome window's room (welcome_scene.js)."""
    return (Path(__file__).resolve().parent / name if not getattr(sys, "frozen", False)
            else Path(getattr(sys, "_MEIPASS", "")) / "three" / name).read_text()


# Things a page could use to leave or to change its own rules: removed, whatever the model wrote.
STRIPPED = [re.compile(r"<meta[^>]+http-equiv\s*=\s*[\"']?(?:content-security-policy|refresh)[^>]*>", re.IGNORECASE),
            re.compile(r"<base\b[^>]*>", re.IGNORECASE),
            re.compile(r"<(?:iframe|frame|object|embed)\b[^>]*>.*?</(?:iframe|frame|object|embed)>", re.IGNORECASE | re.DOTALL),
            re.compile(r"<(?:iframe|frame|object|embed)\b[^>]*/?>", re.IGNORECASE),
            re.compile(r"<script\b[^>]*\bsrc\s*=[^>]*>\s*</script>", re.IGNORECASE),
            re.compile(r"<link\b[^>]*rel\s*=\s*[\"']?(?:stylesheet|preload|prefetch|modulepreload)[^>]*>", re.IGNORECASE)]


def wrap(html: str, title: str = "") -> str:
    """The page made safe to show: policy first, outside things removed, three.js added when the page says THREE."""
    if not html or not html.strip():
        raise ArtifactError("the page is empty")
    if len(html.encode("utf-8")) > MAX_BYTES:
        raise ArtifactError(f"the page is too big ({len(html) // 1000} KB): make it smaller and simpler")
    for pattern in STRIPPED:
        html = pattern.sub("", html)
    uses_three = bool(re.search(r"\bTHREE\b", html))
    library = three_source() if uses_three else None
    head_add = (f'<meta http-equiv="Content-Security-Policy" content="{CSP}"><meta charset="utf-8">'
                f'<meta name="viewport" content="width=device-width,initial-scale=1"><script>{ERROR_PROBE}</script><style id="cornet-base">{page_style.stylesheet()}</style>')
    if library:
        head_add += "<script>" + (library + "\n" + scene_source()).replace("</script", "<\\/script") + "</script>"
    if re.search(r"<head\b[^>]*>", html, re.IGNORECASE):
        html = re.sub(r"(<head\b[^>]*>)", lambda m: m.group(1) + head_add, html, count=1, flags=re.IGNORECASE)
    elif re.search(r"<html\b[^>]*>", html, re.IGNORECASE):
        html = re.sub(r"(<html\b[^>]*>)", lambda m: m.group(1) + f"<head>{head_add}</head>", html, count=1, flags=re.IGNORECASE)
    else:
        safe_title = re.sub(r"[<>&\"]", "", title)[:80]
        html = f"<!doctype html><html><head>{head_add}<title>{safe_title}</title></head><body>{html}</body></html>"
    return html


def slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40] or "page"


def save(html: str, title: str, folder: Path | None = None) -> Path:
    """Keeps the page (already wrapped) so it can be opened again; the oldest pages beyond KEEP are removed."""
    folder = folder or FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{slug(title)}.html"
    path.write_text(html, encoding="utf-8")
    for old in sorted(folder.glob("*.html"))[:-KEEP]:
        old.unlink(missing_ok=True)
    return path


def _title_of(html: str, fallback: str) -> str:
    found = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    return " ".join(found.group(1).split())[:80] if found and found.group(1).strip() else fallback


def recent(limit: int = 10, folder: Path | None = None) -> list[tuple[str, str, float]]:
    """(file name, title, when saved) of the pages kept, newest first."""
    folder = folder or FOLDER
    found = []
    for path in sorted(folder.glob("*.html"), reverse=True)[:limit] if folder.exists() else []:
        try:
            found.append((path.name, _title_of(path.read_text(encoding="utf-8", errors="replace")[:60_000], path.stem), path.stat().st_mtime))
        except OSError:
            continue
    return found


def load(name: str, folder: Path | None = None) -> tuple[str, str] | None:
    """(title, the wrapped page) for a kept page, or None. The name is a file name only: nothing outside the pages folder is read."""
    folder = folder or FOLDER
    if name != Path(name).name or not name.endswith(".html"):
        return None
    try:
        html = (folder / name).read_text(encoding="utf-8")
    except OSError:
        return None
    return _title_of(html, Path(name).stem), html
