"""The one look every page Cornet shows shares: warm paper and ink, Geist, Cornet's blue as the single accent.

wrap() in artifact.py puts this stylesheet in front of the model's own, so a page that uses the variables and classes below looks like
part of Cornet without the model remembering a design system, and a page that ignores them still gets sane defaults for plain HTML.
Geist travels inside the page (a data: font), because pages have no network. Light and dark follow the system.
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path
from cornet.paths import ROOT

FONTS = (("Geist-Regular.ttf", 400), ("Geist-Medium.ttf", 500), ("Geist-SemiBold.ttf", 600))

# Names the prompt tells the model about (agent/prompts.py SYSTEM); a test keeps the two lists honest.
VARIABLES = ("--bg", "--surface", "--ink", "--body", "--muted", "--hairline", "--accent", "--accent-ink",
             "--r-sm", "--r-md", "--r-lg", "--s1", "--s2", "--s3", "--s4", "--s5", "--s6", "--s7", "--s8")
CLASSES = ("page", "stack", "row", "grid", "card", "btn", "primary", "accent", "chip", "muted", "mono", "stage")

CSS = """
:root{color-scheme:light dark;--bg:#faf9f5;--surface:#ffffff;--ink:#171715;--body:#4a4a45;--muted:#6b6b64;--hairline:#e7e5dc;
--accent:#4fbef3;--accent-ink:#0b6fa0;--r-sm:6px;--r-md:10px;--r-lg:16px;
--s1:4px;--s2:8px;--s3:12px;--s4:16px;--s5:24px;--s6:32px;--s7:48px;--s8:64px;
--shadow:0 1px 1px rgb(0 0 0/.03),0 2px 2px rgb(0 0 0/.04),0 8px 16px -4px rgb(0 0 0/.06);--ease:cubic-bezier(.16,1,.3,1)}
@media (prefers-color-scheme:dark){:root{--bg:#11110f;--surface:#1a1a17;--ink:#f4f3ee;--body:#c9c8c0;--muted:#8d8c84;--hairline:#2c2b27;--accent-ink:#7fd0f6;
--shadow:0 1px 1px rgb(0 0 0/.3),0 2px 2px rgb(0 0 0/.3),0 8px 16px -4px rgb(0 0 0/.4)}}
*,*::before,*::after{box-sizing:border-box}
html{background:var(--bg)}
body{margin:0;font:400 15px/1.55 Geist,-apple-system,"SF Pro Text",system-ui,sans-serif;color:var(--body);background:var(--bg);-webkit-font-smoothing:antialiased}
h1,h2,h3,h4{color:var(--ink);font-weight:600;margin:0 0 var(--s3);text-wrap:balance}
h1{font-size:30px;line-height:1.15;letter-spacing:-.035em}h2{font-size:22px;line-height:1.25;letter-spacing:-.025em}
h3{font-size:17px;line-height:1.3;letter-spacing:-.015em}h4{font-size:15px}
p{margin:0 0 var(--s4);max-width:68ch}small,.small{font-size:13px}
a{color:var(--accent-ink);text-underline-offset:3px}
code,kbd,pre,.mono{font:400 13px/1.5 ui-monospace,"SF Mono",Menlo,monospace}
code,kbd{background:color-mix(in srgb,var(--ink) 6%,transparent);padding:1px 5px;border-radius:var(--r-sm)}
pre{background:var(--surface);border:1px solid var(--hairline);border-radius:var(--r-md);padding:var(--s4);overflow:auto}
hr{border:0;border-top:1px solid var(--hairline);margin:var(--s5) 0}
table{border-collapse:collapse;width:100%;font-size:14px}th{font-weight:500;color:var(--ink);text-align:left}
th,td{padding:var(--s2) var(--s3);border-bottom:1px solid var(--hairline)}
button,input,select,textarea{font:inherit;color:var(--ink)}
input,select,textarea{background:var(--surface);border:1px solid var(--hairline);border-radius:var(--r-sm);padding:8px 10px;min-height:36px;max-width:100%}
textarea{min-height:88px}label{display:block;font-size:13px;color:var(--muted);margin-bottom:var(--s1)}
button,.btn{display:inline-flex;align-items:center;gap:var(--s2);min-height:36px;padding:0 14px;border-radius:var(--r-sm);border:1px solid var(--hairline);
background:var(--surface);color:var(--ink);font-weight:500;cursor:pointer;transition:border-color .15s var(--ease),transform .15s var(--ease),background .15s var(--ease)}
button:hover,.btn:hover{border-color:var(--muted)}button:active,.btn:active{transform:scale(.98)}
button.primary,.btn.primary{background:var(--ink);color:var(--bg);border-color:var(--ink)}
button.accent,.btn.accent{background:var(--accent);color:#06222f;border-color:var(--accent)}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
::selection{background:var(--accent);color:#06222f}
.page{max-width:860px;margin:0 auto;padding:var(--s6) var(--s5)}
.stack{display:flex;flex-direction:column;gap:var(--s4)}.row{display:flex;flex-wrap:wrap;align-items:center;gap:var(--s3)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:var(--s4)}
.card{background:var(--surface);border:1px solid var(--hairline);border-radius:var(--r-md);padding:var(--s5);box-shadow:var(--shadow)}
.chip{display:inline-flex;align-items:center;padding:2px 10px;border-radius:999px;border:1px solid var(--hairline);background:var(--surface);font-size:12px;color:var(--body)}
.muted{color:var(--muted)}
.stage{position:relative;width:100%;aspect-ratio:16/10;border-radius:var(--r-lg);overflow:hidden;background:var(--surface);border:1px solid var(--hairline)}
.stage>canvas{display:block;width:100%;height:100%}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{transition:none!important;animation:none!important;scroll-behavior:auto!important}}
"""

_cache: list[str] = []


def _fonts_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", "")) / "fonts"
    return ROOT / "fonts"


def font_face(file: str, family: str, weight: int) -> str:
    path = _fonts_dir() / file
    if not path.exists():
        return ""
    data = base64.b64encode(path.read_bytes()).decode()
    return f"@font-face{{font-family:{family};font-weight:{weight};font-display:swap;src:url(data:font/ttf;base64,{data}) format('truetype')}}"


def font_faces() -> str:
    return "".join(font_face(name, "Geist", weight) for name, weight in FONTS)


def stylesheet() -> str:
    """The whole base stylesheet, ready to put in a <style> element (built once)."""
    if not _cache:
        _cache.append(font_faces() + CSS.replace("\n", ""))
    return _cache[0]
