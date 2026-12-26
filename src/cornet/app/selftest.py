"""`Cornet --selftest`: proves the packaged, signed app can do what it needs, without a person in the loop.

Run it on the built bundle (`build/app/dist/Cornet.app/Contents/MacOS/Cornet --selftest`). It exercises what a hardened,
signed build can lose and a source run never shows: bundled fonts and libraries, the Keychain, the microphone, the screen,
Accessibility, the macOS voice, Whisper and the voice-activity model. Speech goes through
the voice and back through Whisper, so a pass means the whole spoken path works. Prints one line per check; exits 1 on a failure.
"""

from __future__ import annotations

import sys
import threading
import traceback

import numpy as np

CHECKS: list = []


def check(fn):
    CHECKS.append(fn)
    return fn


@check
def sherpa():
    """The Parakeet engine can load inside the signed bundle (its native libraries are collected and allowed to run)."""
    import sherpa_onnx
    if not hasattr(sherpa_onnx.OfflineRecognizer, "from_transducer"):
        raise RuntimeError("sherpa-onnx is present but has no transducer recogniser")
    return f"sherpa-onnx {sherpa_onnx.__version__}"


@check
def kokoro_runtime():
    """The local English voice's text side works inside the bundle: Misaki and spaCy load and turn words and numbers into phonemes (no espeak)."""
    from misaki import en
    phonemes, _ = en.G2P(trf=False, british=False, fallback=None)("Opened Calculator, 3 clips at 2.5 times.")
    if "k" not in phonemes or len(phonemes) < 20:
        raise RuntimeError(f"unexpected phonemes: {phonemes!r}")
    import onnxruntime
    return f"misaki + onnxruntime {onnxruntime.__version__}"


@check
def mlx_runtime():
    """Chatterbox's runtime works inside the bundle: MLX finds its GPU programs (mlx.metallib) and runs one, and mlx-audio imports (Apple silicon only)."""
    import platform
    if platform.machine() != "arm64":
        return "skipped: not Apple silicon"
    import mlx.core as mx
    value = float((mx.ones(8) * 2).sum())
    if value != 16.0:
        raise RuntimeError(f"the GPU gave {value}, not 16")
    from mlx_audio.tts.utils import load_model   # noqa: F401
    return f"mlx {mx.default_device()}"


@check
def chatterbox_voice():
    """When the Chatterbox Turbo voice has been downloaded on this Mac, it loads and speaks inside the bundle (skipped when it has not been)."""
    import numpy as np
    from cornet.voice import voice_engines
    from cornet.voice import voice_models
    v = voice_models.BY_ID["chatterbox-turbo"]
    if not voice_models.installed(v) or voice_models.runtime_problem(v):
        return "skipped: not downloaded here"
    engine = voice_engines.ChatterboxVoice(v)
    engine.preload()
    import time
    end = time.time() + 150
    while not engine.ready() and time.time() < end:
        time.sleep(1)
    if not engine.ready():
        raise RuntimeError("the voice did not load in 150 s")
    wav, rate = engine.create("Done. The Reports folder now exists on the Desktop.", "en")
    if len(wav) / rate < 1.5 or float(np.abs(wav).max()) < 0.05:
        raise RuntimeError(f"unexpected audio: {len(wav) / rate:.1f} s, peak {float(np.abs(wav).max()):.2f}")
    return f"{len(wav) / rate:.1f} s at {rate} Hz"


@check
def cua_driver():
    """The Cua Driver library loads inside the signed, hardened app and answers a read-only call (background clicks, tools/cua_input.py)."""
    from cornet.tools import cua_input
    if not cua_input.available():
        raise RuntimeError("the cua_driver package is not in the bundle")
    ok, answer = cua_input.call("get_cursor_position", {})
    if not ok or "x" not in answer:
        raise RuntimeError(f"the driver did not answer: {answer}")
    return f"cursor at {answer['x']},{answer['y']}"


@check
def fonts():
    from cornet.app import fonts as f
    for name, font in (("serif", f.serif(17)), ("sans", f.sans(13))):
        if "Geist" not in str(font.fontName()):
            raise RuntimeError(f"{name} is {font.fontName()}, not Geist")
    return f"{f.serif(17).fontName()}, {f.sans(13).fontName()}"


@check
def keychain():
    from cornet import keys
    keys.set_key("selftest", "value-1")
    try:
        if keys.read_key("selftest") != "value-1":
            raise RuntimeError("read back a different value")
    finally:
        keys.delete_key("selftest")
    if keys.read_key("selftest") is not None:
        raise RuntimeError("the test item was not removed")
    return "write, read, delete"


@check
def login_item():
    from cornet.app import login_item as li
    return f"status {li.status()}"


@check
def accessibility():
    from ApplicationServices import AXIsProcessTrusted
    from cornet.tools.desktop import Desktop
    tool = Desktop()
    if not AXIsProcessTrusted():
        raise RuntimeError("Accessibility is not granted to this app")
    if not tool.available():
        raise RuntimeError("the agent-desktop tool was not found in the bundle")
    return f"trusted; {tool.permissions().get('accessibility', {}).get('state')}"


@check
def local_engine():
    import subprocess

    from cornet.agent import local_model
    path = local_model.binary()
    if path is None:
        raise RuntimeError("the local model engine (llama-server) was not found in the bundle")
    out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=20)   # fails if its libraries do not load
    if out.returncode:
        raise RuntimeError("llama-server would not start: " + out.stderr.strip()[-200:])
    return (out.stdout + out.stderr).strip().splitlines()[0]


@check
def screen():
    from cornet.loop import capture
    image, monitor = capture.capture()
    return f"{image.size[0]}x{image.size[1]} from monitor {monitor['index']}"


@check
def browser_driver():
    # The tool that drives Cornet's own browser (tools/browser_agent.py) is carried inside the app: it must be found, and run under the hardened runtime.
    import subprocess

    from cornet.tools import browser_agent
    binary = browser_agent.find_binary()
    if binary is None:
        raise RuntimeError("agent-browser is not in the app")
    done = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=30)
    if done.returncode != 0 or "agent-browser" not in done.stdout:
        raise RuntimeError(f"agent-browser did not start: {(done.stderr or done.stdout)[:120]}")
    return done.stdout.strip()


@check
def python_sandbox():
    """The agent's sandboxed Python runs inside this bundle, writes only its own folder and has no network (tools/pysandbox.py)."""
    import tempfile
    from pathlib import Path
    from cornet.tools import pysandbox, workshop
    with tempfile.TemporaryDirectory() as root:
        folder = workshop.new_folder(Path(root))
        done = pysandbox.run("import numpy, PIL.Image, vtracer, socket\nopen('out/a.txt','w').write('x')\n"
                             "try:\n    socket.create_connection(('93.184.216.34', 80), 2); print('NETWORK')\nexcept Exception:\n    print('no network')\n", folder, timeout=40)
        if not done.ok or "no network" not in done.text or done.files != [("out/a.txt", 1)]:
            raise RuntimeError(f"it ran badly: {done.text[:160]}")
        return "ran numpy, Pillow and vtracer, wrote its folder, found no network"


@check
def microphone():
    # The way the app opens it (the device's own rate, resampled later): some microphones, a webcam's for one, cannot be opened at 16 kHz.
    import time

    from cornet.voice.audio_devices import open_input
    heard = []
    stream, rate = open_input(None, lambda data, frames, when, status: heard.append(len(data)))
    for _ in range(20):   # the first audio can take a moment to arrive
        if sum(heard):
            break
        time.sleep(0.1)
    stream.stop()
    stream.close()
    if not sum(heard):
        raise RuntimeError("the microphone opened but gave no audio")
    return f"opened the default input at {rate} Hz ({sum(heard)} samples)"


SPOKEN = {}


@check
def voice():
    from cornet.voice.system_voice import SystemVoice
    samples, rate = SystemVoice().create("Hello, this is a test of the Cornet voice.", "en")
    if len(samples) < rate // 2:
        raise RuntimeError("the voice returned almost no audio")
    SPOKEN["audio"], SPOKEN["rate"] = samples, rate
    return f"{len(samples) / rate:.1f} s at {rate} Hz"


@check
def whisper_hears_the_voice():
    from faster_whisper import WhisperModel
    from cornet.voice.audio_devices import resample
    audio = SPOKEN.get("audio")
    if audio is None:
        raise RuntimeError("no speech to transcribe (the voice check failed)")
    model = WhisperModel("base", device="cpu", compute_type="int8")
    segments, _ = model.transcribe(resample(np.asarray(audio, dtype=np.float32), SPOKEN["rate"]), language="en")
    text = " ".join(s.text for s in segments).strip().lower()
    if "test" not in text:
        raise RuntimeError(f"Whisper heard {text!r}")
    return f"heard: {text!r}"


@check
def voice_detector_finds_the_end():
    from cornet.voice.endpoint import Endpointer
    from cornet.voice.audio_devices import resample
    audio = SPOKEN.get("audio")
    if audio is None:
        raise RuntimeError("no speech to detect (the voice check failed)")
    speech = resample(np.asarray(audio, dtype=np.float32), SPOKEN["rate"])
    pcm = (np.concatenate([speech, np.zeros(16000 * 3, dtype=np.float32)]) * 32767).astype("<i2").tobytes()
    ep, found = Endpointer(silence_end=1.0), None
    for i in range(0, len(pcm), 3200):   # 100 ms chunks, as the phone sends them
        found = ep.feed(pcm[i:i + 3200])
        if found is not None:
            break
    if found is None:
        raise RuntimeError("the end of the utterance was not detected")
    return f"utterance of {len(found) / 16000:.1f} s"


def run_all(results: list) -> None:
    for fn in CHECKS:
        name = fn.__name__.replace("_", " ")
        try:
            results.append((name, True, fn()))
        except Exception as problem:
            results.append((name, False, f"{type(problem).__name__}: {problem}"))
            traceback.print_exc(file=sys.stderr)


def main() -> int:
    from AppKit import NSApplication
    from PyObjCTools import AppHelper
    NSApplication.sharedApplication()
    results: list = []

    def work():
        run_all(results)
        AppHelper.callAfter(AppHelper.stopEventLoop)

    threading.Thread(target=work, daemon=True).start()
    AppHelper.runConsoleEventLoop(installInterrupt=False)   # the speech synthesizer needs the main run loop to be turning
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)} of {len(results)} checks passed")
    return 1 if failed else 0
