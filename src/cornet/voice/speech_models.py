"""The speech models Cornet can hear you with, and how they get onto this Mac.

Nothing here ships inside the app: the person picks one (the first-run guide, Settings > Voice) and it is downloaded then, with a progress
bar, into ~/Library/Application Support/Cornet/models/speech/<id>. The download streams to a ".part" file, resumes after a dropped connection,
checks a SHA-256 where one is known, and only then marks the model complete. A model is "installed" when its folder has a ".complete" file.

Kinds: "whisper" (faster-whisper, files from Hugging Face), "parakeet" (NVIDIA
Parakeet-TDT through sherpa-onnx, one archive from the sherpa-onnx releases on GitHub; CC-BY-4.0, so the licence text names NVIDIA).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tarfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

SUPPORT = Path.home() / "Library/Application Support/Cornet/models/speech"
CHUNK = 1 << 20
TIMEOUT = 30


@dataclass(frozen=True)
class Model:
    id: str
    name: str
    kind: str                   # whisper, parakeet
    mb: int                     # download size, megabytes
    note: str                   # one line for the chooser
    source: str = ""            # Hugging Face repo (whisper) or archive URL (parakeet)
    sha256: str = ""            # of the archive, when pinned
    languages: str = "English and Spanish"
    credit: str = ""            # licence text to show with the choice


MODELS = [
    Model("parakeet-v3", "Parakeet v3 (on this Mac)", "parakeet", 487, "Very accurate and fast, English, Spanish and 23 other languages. Runs on this Mac.",
          source="https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8.tar.bz2",
          languages="25 European languages", credit="Parakeet-TDT 0.6B v3 by NVIDIA, CC-BY-4.0."),
    Model("whisper-small", "Whisper small (on this Mac)", "whisper", 480, "Good, English and Spanish. Runs on this Mac.", source="Systran/faster-whisper-small",
          credit="Whisper by OpenAI, MIT licence."),
    Model("whisper-base", "Whisper base (on this Mac)", "whisper", 145, "Smaller and quicker, less accurate. For small disks.", source="Systran/faster-whisper-base",
          credit="Whisper by OpenAI, MIT licence."),
]
BY_ID = {m.id: m for m in MODELS}
DEFAULT = "whisper-small"


def folder(model: Model) -> Path:
    return SUPPORT / model.id


def installed(model: Model) -> bool:
    return (folder(model) / ".complete").exists()


def free_gb(where: Path | None = None) -> float:
    target = where or SUPPORT
    while not target.exists() and target != target.parent:
        target = target.parent
    return shutil.disk_usage(target).free / 1e9


def remove(model: Model) -> None:
    shutil.rmtree(folder(model), ignore_errors=True)


class Cancelled(Exception):
    pass


def fetch(url: str, dest: Path, on_bytes: Callable[[int, int], None] = lambda got, total: None,
          cancelled: Callable[[], bool] = lambda: False, sha256: str = "", opener=urllib.request.urlopen) -> Path:
    """Download `url` to `dest`, resuming a partial file, and check `sha256` when given. `on_bytes(got, total)` after every chunk."""
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    have = part.stat().st_size if part.exists() else 0
    request = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
    with opener(request, timeout=TIMEOUT) as reply:
        status = getattr(reply, "status", 200)
        if have and status != 206:   # the server ignored the range: start again
            have = 0
        total = have + int(reply.headers.get("Content-Length") or 0)
        with open(part, "ab" if have else "wb") as out:
            got = have
            while True:
                if cancelled():
                    raise Cancelled()
                block = reply.read(CHUNK)
                if not block:
                    break
                out.write(block)
                got += len(block)
                on_bytes(got, max(total, got))
    if total and part.stat().st_size != total:
        raise OSError(f"the download of {dest.name} stopped early ({part.stat().st_size} of {total} bytes): connect and try again, it resumes")
    if sha256:
        digest = hashlib.sha256()
        with open(part, "rb") as check:
            for block in iter(lambda: check.read(CHUNK), b""):
                digest.update(block)
        if digest.hexdigest() != sha256:
            part.unlink(missing_ok=True)
            raise OSError(f"{dest.name} did not match its checksum: it was removed, try again")
    os.replace(part, dest)
    return dest


def _hf_files(repo: str, opener=urllib.request.urlopen) -> list[tuple[str, int, str]]:
    """(file, size, sha256 or "") of a Hugging Face model repo."""
    with opener(f"https://huggingface.co/api/models/{repo}/tree/main?recursive=1", timeout=TIMEOUT) as reply:
        listing = json.load(reply)
    return [(item["path"], int(item.get("size", 0)), (item.get("lfs") or {}).get("oid", "")) for item in listing if item.get("type") == "file"]


def download(model: Model, on_progress: Callable[[float, str], None] = lambda fraction, text: None,
             cancelled: Callable[[], bool] = lambda: False, opener=urllib.request.urlopen) -> Path:
    """Get `model` onto this Mac. `on_progress(fraction 0..1, a short line)`. Blocking; raises Cancelled, OSError (disk, network, checksum)."""
    if installed(model):
        return folder(model)
    need = model.mb / 1000 * 1.3
    if free_gb() < need:
        raise OSError(f"not enough disk space: {model.name} needs about {need:.1f} GB free and there is {free_gb():.1f} GB")
    target = folder(model)
    work = target.with_name(target.name + ".work")
    work.mkdir(parents=True, exist_ok=True)
    label = f"{model.name}"
    if model.kind == "parakeet":
        archive = fetch(model.source, work / "model.tar.bz2",
                        lambda got, total: on_progress(0.95 * got / max(total, 1), f"Downloading {label}: {got // 1_000_000} of {total // 1_000_000} MB"),
                        cancelled, model.sha256, opener)
        on_progress(0.96, "Unpacking…")
        with tarfile.open(archive, "r:bz2") as tar:
            tar.extractall(work / "unpacked", filter="data")
        inner = next((p for p in (work / "unpacked").iterdir() if p.is_dir()), work / "unpacked")
        for item in inner.iterdir():
            shutil.move(str(item), str(work / item.name))
        shutil.rmtree(work / "unpacked", ignore_errors=True)
        archive.unlink(missing_ok=True)
    elif model.kind == "whisper":
        files = _hf_files(model.source, opener)
        total = sum(size for _, size, _ in files) or model.mb * 1_000_000
        done = 0
        for name, size, oid in files:
            if name.startswith(".") or name.endswith(".md"):
                continue
            base = done
            fetch(f"https://huggingface.co/{model.source}/resolve/main/{name}", work / name,
                  lambda got, _t, base=base: on_progress(min(0.99, (base + got) / total), f"Downloading {label}: {(base + got) // 1_000_000} of {total // 1_000_000} MB"),
                  cancelled, oid, opener)
            done += size
    else:
        raise ValueError(f"unknown kind {model.kind!r}")
    (work / ".complete").write_text(model.id)
    shutil.rmtree(target, ignore_errors=True)
    os.replace(work, target)
    on_progress(1.0, "Ready")
    return target


def join_words(tokens, starts, durations) -> list[tuple[str, float, float]]:
    """Word pieces (a piece that begins a word carries a leading space) with their start times and lengths, as whole words."""
    words: list[list] = []
    for piece, start, length in zip(tokens, starts, durations):
        if piece.startswith(" ") or not words:
            words.append([piece.strip(), float(start), float(start) + float(length)])
        else:
            words[-1][0] += piece
            words[-1][2] = float(start) + float(length)
    return [(w, a, b) for w, a, b in words if w]


# --- the models themselves --------------------------------------------------------------------------------------------------------

class Parakeet:
    """NVIDIA Parakeet-TDT through sherpa-onnx: a finished recording in, text out. No streaming."""

    def __init__(self, where: Path, threads: int = 4):
        import sherpa_onnx
        names = {p.name: p for p in where.iterdir()}
        pick = lambda stem: next(str(p) for n, p in names.items() if n.startswith(stem) and n.endswith(".onnx"))
        self.recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=pick("encoder"), decoder=pick("decoder"), joiner=pick("joiner"), tokens=str(where / "tokens.txt"),
            num_threads=threads, sample_rate=16000, feature_dim=128, model_type="nemo_transducer", decoding_method="greedy_search")

    def _decode(self, audio):
        stream = self.recognizer.create_stream()
        stream.accept_waveform(16000, audio)
        self.recognizer.decode_stream(stream)
        return stream.result

    def transcribe(self, audio) -> str:
        return self._decode(audio).text.strip()

    def words(self, audio) -> list[tuple[str, float, float]]:
        """(word, start, end in seconds) for a stretch of 16 kHz audio: the tokens of the result joined into words. This is what lets Parakeet
        stand in for a streaming model in live mode: it is fast enough to be run again on the growing recording several times a second."""
        return join_words(*(lambda r: (r.tokens, r.timestamps, r.durations))(self._decode(audio)))


def load(model_id: str):
    """The local speech engine for an installed model id, or None (not installed, or the engine cannot load)."""
    model = BY_ID.get(model_id)
    if model is None or model.kind != "parakeet" or not installed(model):
        return None
    try:
        return Parakeet(folder(model))
    except Exception:
        return None
