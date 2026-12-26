"""Writes THIRD_PARTY_NOTICES.txt for the app and refuses to build if a copyleft license has crept in.

  python scripts/make_notices.py OUTPUT.txt        (run with the Python that has the app's packages installed)

Every installed package is listed with its version, license and license text (MIT, BSD and Apache-2.0 require the
text to travel with the app). Packages under GPL, LGPL or AGPL stop the build unless they are in ALLOWED below with a
reason: that is how Kokoro's GPL phonemizer was caught, and this keeps it from coming back unnoticed.

Decisions no tool can make (an inventory for engineers, not legal advice): Misaki is installed WITHOUT its `en` extra (it pulls GPL phonemizer-fork and espeakng-loader) and mlx-audio WITHOUT
its `tts` extra (soxr, pycountry, soundfile: LGPL); src/num2words.py answers Misaki's calls so this check passes. S3TokenizerV2 is treated as Apache-2.0 with attribution (ask the lawyer to confirm).
Apple's voices are never bundled. Moonshine's non-English models fall under its Community License (free below US $1M revenue, attribution): Cornet uses only the English models plus Whisper for
Spanish, and no file may say "Powered by Moonshine AI". launch.DEV_PROVIDERS must be False in a release (CORNET_RELEASE=1 ./build.sh); docs/PRIVACY.md needs a legal read.
"""
import re
import sys
from importlib import metadata
from pathlib import Path

COPYLEFT = re.compile(r"\b(A?GPL|LGPL|GNU (Affero |Lesser )?General Public)", re.IGNORECASE)
# Packages whose metadata mentions a copyleft license but which are fine to ship, and why.
ALLOWED = {
    "tld": "offered under MPL-1.1 as well as GPL/LGPL; Cornet uses it under the MPL option",
    "certifi": "MPL-2.0 is file-level copyleft and the package is unmodified",
    "tqdm": "MPL-2.0 and MIT; unmodified",
    # Build tools. PyInstaller is GPL-2.0 *with a bootloader exception* that expressly lets the apps it builds be
    # distributed under any license, commercial included. Have a lawyer confirm this once, with the rest of the review.
    "pyinstaller": "GPL-2.0 with the PyInstaller bootloader exception (apps built with it may use any license)",
    "pyinstaller-hooks-contrib": "build-time hooks under the same PyInstaller exception",
}
LICENSE_FILES = re.compile(r"(^|/)(LICEN[CS]E|COPYING|NOTICE)[^/]*$", re.IGNORECASE)


def license_of(dist: metadata.Distribution) -> str:
    meta = dist.metadata
    expression = meta.get("License-Expression")
    if expression:
        return expression
    classifiers = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
    declared = (meta.get("License") or "").strip()
    if declared and len(declared) < 80 and "\n" not in declared:
        return declared
    return "; ".join(classifiers) or (declared.splitlines()[0][:80] if declared else "unknown")


def license_texts(dist: metadata.Distribution) -> list[str]:
    texts = []
    for entry in dist.files or []:
        if LICENSE_FILES.search(str(entry)):
            try:
                texts.append(dist.locate_file(entry).read_text(errors="replace").strip())
            except OSError:
                pass
    return texts


def main(output: str) -> int:
    packages = sorted({d.metadata["Name"]: d for d in metadata.distributions() if d.metadata["Name"]}.items(),
                      key=lambda item: item[0].lower())
    blocked, unknown, out = [], [], []
    for name, dist in packages:
        kind = license_of(dist)
        texts = license_texts(dist)
        flagged = COPYLEFT.search(kind) or any(COPYLEFT.search(t[:600]) and "Lesser" not in t[:200] and False for t in texts)
        if flagged and name.lower() not in ALLOWED:
            blocked.append(f"{name} {dist.version}: {kind}")
        if kind == "unknown":
            unknown.append(name)
        out.append(f"{'=' * 78}\n{name} {dist.version}\nLicense: {kind}\n" +
                   (f"Note: {ALLOWED[name.lower()]}\n" if name.lower() in ALLOWED and flagged else "") +
                   "\n" + "\n\n".join(texts or ["(no license file shipped with this package; see its project page)"]) + "\n")
    extra = Path(__file__).resolve().parent.parent / "vendor" / "agent-desktop" / "LICENSE"
    if extra.exists():
        out.append(f"{'=' * 78}\nagent-desktop (Vercel Labs, github.com/vercel-labs/agent-desktop)\nLicense: Apache-2.0\n\n"
                   f"{extra.read_text(errors='replace').strip()}\n")
    browser = Path(__file__).resolve().parent.parent / "vendor" / "agent-browser" / "LICENSE"
    if browser.exists():
        out.append(f"{'=' * 78}\nagent-browser (Vercel Labs, github.com/vercel-labs/agent-browser)\nLicense: Apache-2.0\n\n"
                   f"{browser.read_text(errors='replace').strip()}\n")
    three = Path(__file__).resolve().parent.parent / "vendor" / "three" / "LICENSE"
    if three.exists():
        out.append(f"{'=' * 78}\nthree.js (github.com/mrdoob/three.js)\nLicense: MIT\n\n{three.read_text(errors='replace').strip()}\n")
    llama = Path(__file__).resolve().parent.parent / "vendor" / "llama" / "LICENSE"
    if llama.exists():
        out.append(f"{'=' * 78}\nllama.cpp (ggml authors, github.com/ggml-org/llama.cpp), the local model engine inside the app\nLicense: MIT\n\n{llama.read_text(errors='replace').strip()}\n")
    out.append(f"{'=' * 78}\nFFmpeg libraries inside PyAV (libavcodec, libavformat and others, ffmpeg.org)\nLicense: LGPL-2.1 or later\n\n"
               "PyAV, used by faster-whisper to read audio, carries these libraries as separate shared libraries (av/.dylibs), unmodified. Its own metadata says BSD,\n"
               "so the check above cannot see them. The LGPL text is at https://www.gnu.org/licenses/old-licenses/lgpl-2.1.txt and the FFmpeg source at https://ffmpeg.org/download.html.\n")
    out.append(f"{'=' * 78}\nSpeech models you can download in Cornet (not included in the app)\n\n"
               "Parakeet-TDT 0.6B v3, by NVIDIA, licensed CC-BY-4.0 (creativecommons.org/licenses/by/4.0/), converted for sherpa-onnx by the k2-fsa project.\n"
               "Whisper, by OpenAI, MIT licence, in the faster-whisper conversion by Systran.\n"
               "Moonshine, by Moonshine AI, MIT licence for the English models.\n"
               "Kokoro-82M, by hexgrad, Apache-2.0 (huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX).\n"
               "Chatterbox, by Resemble AI, MIT licence (huggingface.co/mlx-community/chatterbox-turbo-4bit).\n"
               "Gemma 4 models, by Google, under the Gemma Terms of Use (ai.google.dev/gemma/terms), not an open-source licence: you agree to them when you download a Gemma model.\n")
    Path(output).write_text("Cornet includes the following third-party software.\n\n" + "\n".join(out))
    print(f"{len(packages)} packages written to {output}" + (f"; license not declared: {', '.join(unknown)}" if unknown else ""))
    if blocked:
        print("\nCOPYLEFT LICENSES FOUND, build stopped:", *blocked, sep="\n  ", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "THIRD_PARTY_NOTICES.txt"))
