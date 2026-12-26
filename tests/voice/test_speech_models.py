import hashlib
import io
import tarfile
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from cornet.voice import speech_models as sm


def serve(files: dict[str, bytes], honour_range: bool = True):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            data = files[self.path]
            start = 0
            if honour_range and self.headers.get("Range", "").startswith("bytes="):
                start = int(self.headers["Range"][6:].split("-")[0] or 0)
            self.send_response(206 if start else 200)
            self.send_header("Content-Length", str(len(data) - start))
            self.end_headers()
            self.wfile.write(data[start:])

        def log_message(self, *a):
            pass
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


def test_a_download_reports_progress_checks_its_hash_and_resumes_after_a_break(tmp_path):
    data = bytes(range(256)) * 5000                      # 1.28 MB
    server, base = serve({"/f": data})
    seen = []
    out = sm.fetch(base + "/f", tmp_path / "f.bin", lambda got, total: seen.append((got, total)), sha256=hashlib.sha256(data).hexdigest())
    assert out.read_bytes() == data and seen[-1] == (len(data), len(data)) and not (tmp_path / "f.bin.part").exists()
    # a break: half the file is already there as .part, and the rest is asked for with a Range
    (tmp_path / "g.bin.part").write_bytes(data[:600_000])
    assert sm.fetch(base + "/f", tmp_path / "g.bin", sha256=hashlib.sha256(data).hexdigest()).read_bytes() == data
    # a server that ignores Range starts the file again instead of corrupting it
    server2, base2 = serve({"/f": data}, honour_range=False)
    (tmp_path / "h.bin.part").write_bytes(data[:600_000])
    assert sm.fetch(base2 + "/f", tmp_path / "h.bin").read_bytes() == data
    with pytest.raises(OSError, match="checksum"):
        sm.fetch(base + "/f", tmp_path / "bad.bin", sha256="0" * 64)
    assert not (tmp_path / "bad.bin").exists()
    with pytest.raises(sm.Cancelled):
        sm.fetch(base + "/f", tmp_path / "c.bin", cancelled=lambda: True)


def test_a_parakeet_archive_is_downloaded_unpacked_and_marked_complete(tmp_path, monkeypatch):
    monkeypatch.setattr(sm, "SUPPORT", tmp_path / "speech")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:bz2") as tar:
        for name, content in (("pk/encoder.int8.onnx", b"e"), ("pk/decoder.int8.onnx", b"d"), ("pk/joiner.int8.onnx", b"j"), ("pk/tokens.txt", b"t")):
            info = tarfile.TarInfo(name)
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    data = buf.getvalue()
    server, base = serve({"/pk.tar.bz2": data})
    model = replace(sm.BY_ID["parakeet-v3"], source=base + "/pk.tar.bz2", sha256=hashlib.sha256(data).hexdigest(), mb=1)
    steps = []
    assert not sm.installed(model)
    sm.download(model, lambda fraction, text: steps.append((fraction, text)))
    assert sm.installed(model) and sorted(p.name for p in sm.folder(model).iterdir()) == [".complete", "decoder.int8.onnx", "encoder.int8.onnx", "joiner.int8.onnx", "tokens.txt"]
    assert steps[-1] == (1.0, "Ready") and all(a <= b for (a, _), (b, _) in zip(steps, steps[1:]))
    assert sm.download(model) == sm.folder(model)               # already installed: nothing to do
    sm.remove(model)
    assert not sm.installed(model)


def test_there_must_be_room_for_the_model(tmp_path, monkeypatch):
    monkeypatch.setattr(sm, "SUPPORT", tmp_path / "speech")
    monkeypatch.setattr(sm, "free_gb", lambda where=None: 0.1)
    with pytest.raises(OSError, match="not enough disk space"):
        sm.download(sm.BY_ID["parakeet-v3"])


def test_word_pieces_are_joined_into_words_with_their_times():
    pieces = [" He", "y", " G", "ren", "ade", ",", " how"]
    starts = [0.64, 0.96, 1.12, 1.36, 1.52, 1.76, 1.84]
    lengths = [0.32, 0.16, 0.24, 0.16, 0.16, 0.08, 0.08]
    words = sm.join_words(pieces, starts, lengths)
    assert [w for w, _, _ in words] == ["Hey", "Grenade,", "how"]
    assert words[0][1:] == (0.64, pytest.approx(1.12)) and words[1][1] == 1.12 and words[1][2] == pytest.approx(1.84)
    assert sm.join_words([], [], []) == []


def test_every_speech_model_is_one_that_runs_on_this_mac_and_the_default_is_listed():
    assert {m.kind for m in sm.MODELS} == {"whisper", "parakeet"} and sm.DEFAULT in sm.BY_ID
