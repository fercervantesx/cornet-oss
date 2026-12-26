"""Models that run on this Mac: Cornet's own, served by the llama.cpp `llama-server` inside the app bundle (MIT), for which no other app is
needed; or one an app on this Mac serves (Ollama, Strata, LM Studio, a llama.cpp server, Jan, vLLM: ENGINES).

llama-server downloads the model (and its image projector) itself from Hugging Face into our own folder, then serves an
OpenAI-style API on a localhost port. Standard library only; the settings window and the agent both use SERVER.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from cornet import keys
from cornet.errors import SettingsNeeded
from cornet.paths import ROOT

HOME = Path.home() / "Library/Application Support/Cornet"
CACHE = HOME / "models"
PIDFILE = HOME / "llama.pid"
LOG = HOME / "llama.log"
CONTEXT = 16384                  # tokens: a few screenshots and the conversation
READY_TIMEOUT = 6 * 3600         # a first start includes the download; a stalled one is noticed by the exit check, not this
OLLAMA_PAGE = "https://ollama.com/download"   # where the first-run guide sends someone who has no model yet
OLLAMA = "http://127.0.0.1:11434"   # Ollama's own server, when it is running: the models it has installed are offered too
STRATA_KEY = "strata"   # the Keychain account of the API key made in the Strata app (only when Strata asks for one)


@dataclass(frozen=True)
class Engine:
    name: str
    base: str = ""       # its default address on this Mac ("" for Cornet's own, and for Strata, whose port changes at each launch)
    page: str = ""       # where to get it ("" when no official page could be confirmed)
    keyed: bool = True   # may ask for an API key (kept in the Keychain under the engine's id)


# The engines that serve a model on this Mac. "llama" is Cornet's own (llama-server in the bundle, a model it downloads); every other one is
# an app the person installs and runs, asked what it serves each time (no restart). Model ids are "<engine>:<name>"; Cornet's own are bare.
ENGINES = {
    "llama": Engine("Cornet built-in", keyed=False),
    "ollama": Engine("Ollama", OLLAMA, OLLAMA_PAGE, keyed=False),
    "strata": Engine("Strata"),
    "lmstudio": Engine("LM Studio", "http://127.0.0.1:1234", "https://lmstudio.ai/download"),
    "llamacpp": Engine("llama.cpp server", "http://127.0.0.1:8080", "https://github.com/ggml-org/llama.cpp"),
    "jan": Engine("Jan", "http://127.0.0.1:1337", "https://jan.ai/download"),
    "vllm": Engine("vLLM", "http://127.0.0.1:8000", "https://docs.vllm.ai/en/latest/getting_started/installation/"),
}
SERVED = ("lmstudio", "llamacpp", "jan", "vllm")   # asked at their address for /v1/models, as any OpenAI-compatible server
NOT_CHAT = re.compile(r"embed|rerank|(^|[/:_-])bge-|(^|[/:_-])e5-|whisper|(^|[/:_-])tts", re.IGNORECASE)   # listed, but not models that chat


@dataclass(frozen=True)
class Model:
    id: str
    name: str
    repo: str      # Hugging Face repo with the GGUF and its projector (images in); empty for an Ollama model
    quant: str
    gb: float      # download size: weights plus projector (the size on disk for an Ollama model)
    engine: str = "llama"   # a key of ENGINES: "llama" (llama-server, downloaded here), or the app that serves it ("ollama", "strata", "lmstudio"...)
    caps: tuple[str, ...] = ()   # what Ollama or Strata says the model can do ("vision", "tools", ...); empty when it did not say


# Vision models only (the agent looks at screenshots) with native tool calling, which the agent needs: Gemma 3 and Qwen 2.5 VL
# were tried and wrote the tool names as text instead of calling them. Q4_0 keeps them small.
CATALOG = [
    Model("gemma-4-e2b", "Gemma 4 E2B", "ggml-org/gemma-4-E2B-it-GGUF", "Q4_0", 3.4),
    Model("gemma-4-e4b", "Gemma 4 E4B", "ggml-org/gemma-4-E4B-it-GGUF", "Q4_0", 5.2),
    Model("gemma-4-12b", "Gemma 4 12B", "ggml-org/gemma-4-12B-it-GGUF", "Q4_0", 7.5),
    Model("gemma-4-26b", "Gemma 4 26B (4B active)", "ggml-org/gemma-4-26B-A4B-it-GGUF", "Q4_0", 15.5),
]
DEFAULT_MODEL = "gemma-4-12b"
BY_ID = {m.id: m for m in CATALOG}


def find(model_id: str) -> Model:
    engine, _, name = model_id.partition(":")
    if engine in ENGINES and engine != "llama" and name:   # a saved choice from the picker: what it is needs no question to the engine
        return Model(model_id, f"{name} ({ENGINES[engine].name})", "", "", 0.0, engine)
    return BY_ID.get(model_id) or BY_ID[DEFAULT_MODEL]


def engine_name(model_id: str) -> str:
    return ENGINES[find(model_id).engine].name


def ollama_tags() -> list[dict]:
    """What Ollama has installed, asked of its server every time (empty when it is not running). Its files are not GGUF, so
    llama-server could not read them: for these models Ollama's server answers, through the same OpenAI-style API."""
    try:
        with urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=1.5) as reply:
            return json.load(reply).get("models", [])
    except (OSError, ValueError):
        return []


def fetch(base: str, path: str, key: str | None = None, timeout: float = 1.5) -> tuple[int, dict]:
    """One GET: (HTTP status, the JSON object) or (0, {}) when nothing answered."""
    request = urllib.request.Request(f"{base}{path}", headers={"authorization": f"Bearer {key}"} if key else {})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            body = json.load(reply)
            return reply.status, body if isinstance(body, dict) else {}
    except urllib.error.HTTPError as problem:
        return problem.code, {}
    except (OSError, ValueError):
        return 0, {}


def strata_ports() -> list[int]:
    """The ports the Strata app is listening on now. Its port is chosen again at each launch and nothing names it, so it is read from Strata's
    own processes (the app's, its engine's): the one that is the app's API is found by asking each (strata_server)."""
    pids = subprocess.run(["pgrep", "-f", "/Strata.app/Contents/"], capture_output=True, text=True).stdout.split()
    if not pids:
        return []
    listening = subprocess.run(["lsof", "-nP", "-a", "-p", ",".join(pids), "-iTCP", "-sTCP:LISTEN", "-Fn"], capture_output=True, text=True).stdout
    return sorted({int(line.rsplit(":", 1)[1]) for line in listening.splitlines() if line.startswith("n") and line.rsplit(":", 1)[1].isdigit()})


def strata_server(key: str | None = None) -> tuple[str, list[dict]] | None:
    """(the address, the models it lists) of Strata's API, or None. Each port Strata listens on is asked for /v1/models with the key: the engine
    inside Strata has a key of its own that changes at each launch, so only the app's API answers this one."""
    for port in strata_ports():
        base = f"http://127.0.0.1:{port}"
        status, body = fetch(base, "/v1/models", key)
        if status == 200 and isinstance(body.get("data"), list):
            return base, [m for m in body["data"] if isinstance(m, dict) and m.get("id") and "alias_of" not in m]
    return None


def strata_models() -> list[Model]:
    """The models Strata's API lists, asked with the key Cornet keeps for it, if any (nothing when Strata is not running, or asks for a key
    Cornet lacks). The API takes the same OpenAI-style requests as any compatible server. Tool calls are assumed; the picture ability is
    what Strata reports."""
    found = strata_server(keys.get_key(STRATA_KEY))
    return [Model(f"strata:{m['id']}", f"{m['id']} (Strata)", "", "", 0.0, "strata",
                  ("completion", "tools") + (("vision",) if "image" in (m.get("architecture") or {}).get("input_modalities", []) else ()))
            for m in (found[1] if found else [])]


def strata_connection() -> tuple[str, str] | None:
    """The address and key ("" when Strata asks for none) to talk to Strata's API now, or None."""
    key = keys.get_key(STRATA_KEY) or ""
    found = strata_server(key)
    return (found[0], key) if found else None


def lmstudio_caps(entry: dict) -> tuple[str, ...]:
    """LM Studio's own list says "vlm" for a model that takes pictures and, in newer versions, "tool_use" among its capabilities."""
    tools = "capabilities" not in entry or "tool_use" in (entry.get("capabilities") or [])
    return ("completion",) + (("vision",) if entry.get("type") == "vlm" else ()) + (("tools",) if tools else ())


def served_models(engine: str) -> list[Model]:
    """What an OpenAI-compatible engine (LM Studio, llama.cpp, Jan, vLLM) lists at its address, with the key Cornet keeps for it (nothing when it
    is not running, or asks for a key Cornet lacks). Models that do not chat (embeddings, rerankers, speech) are left out. LM Studio's own list
    says which take pictures; for the others nothing is said, so they are allowed."""
    found = ENGINES[engine]
    key = keys.get_key(engine)
    if engine == "lmstudio":
        status, body = fetch(found.base, "/api/v0/models", key)
        if status == 200 and isinstance(body.get("data"), list):
            return [Model(f"{engine}:{m['id']}", f"{m['id']} ({found.name})", "", "", 0.0, engine, lmstudio_caps(m))
                    for m in body["data"] if isinstance(m, dict) and m.get("id") and m.get("type") in ("llm", "vlm")]
    status, body = fetch(found.base, "/v1/models", key)
    listed = body.get("data") if status == 200 else None
    return [Model(f"{engine}:{m['id']}", f"{m['id']} ({found.name})", "", "", 0.0, engine)
            for m in listed or [] if isinstance(m, dict) and isinstance(m.get("id"), str) and m["id"] and not NOT_CHAT.search(m["id"])]


def ollama_models() -> list[Model]:
    return [Model(f"ollama:{t['name']}", f"{t['name']} (Ollama)", "", "", t.get("size", 0) / 1e9, "ollama", tuple(t.get("capabilities") or ()))
            for t in ollama_tags()]


def models_of(engine: str) -> list[Model]:
    """The models one engine offers now: Cornet's own catalog, or what the app lists."""
    if engine == "llama":
        return list(CATALOG)
    if engine == "ollama":
        return ollama_models()
    if engine == "strata":
        return strata_models()
    return served_models(engine)


def engine_state(engine: str) -> str:
    """"on" (it answers), "key" (it answers but wants a key Cornet lacks, or not the one kept) or "off" (nothing answers)."""
    if engine == "llama":
        return "on"
    if engine == "ollama":
        return "on" if fetch(OLLAMA, "/api/tags")[0] == 200 else "off"
    if engine == "strata":
        if not strata_ports():
            return "off"
        return "on" if strata_server(keys.get_key(STRATA_KEY)) else "key"
    status = fetch(ENGINES[engine].base, "/v1/models", keys.get_key(engine))[0]
    return "on" if status == 200 else "key" if status in (401, 403) else "off"


def engine_with_key(engine: str, key: str) -> tuple[bool, int | None]:
    """(is it running, how many models its API lists with this key: None when it does not take the key). For the key row of Settings."""
    if engine == "strata":
        if not strata_ports():
            return False, None
        found = strata_server(key)
        return True, len(found[1]) if found else None
    status, body = fetch(ENGINES[engine].base, "/v1/models", key)
    return status != 0, len(body["data"]) if status == 200 and isinstance(body.get("data"), list) else None


def connection(engine: str) -> tuple[str, str] | None:
    """The address and key ("" when it asks for none) to talk to an engine that is not Cornet's own or Ollama now, or None when it does not answer."""
    if engine == "strata":
        return strata_connection()
    key = keys.get_key(engine) or ""
    base = ENGINES[engine].base
    return (base, key) if fetch(base, "/v1/models", key)[0] == 200 else None


def all_models() -> list[Model]:
    """Every engine's models: Cornet's own, then Ollama's, Strata's and the other apps'. A model pulled or loaded in one of them is here the next
    time this is asked, no restart."""
    return CATALOG + ollama_models() + strata_models() + [m for engine in SERVED for m in served_models(engine)]


def installed() -> list[Model]:
    """The models that can answer now, asked fresh: Cornet's own that are fully downloaded, and every one the other engines serve."""
    return [m for m in all_models() if downloaded(m)]


def can_look(model: Model) -> bool:
    """The agent reads the screen and calls its tools, so a model needs both. Ollama, Strata and LM Studio say what a model can do; when an engine does
    not say, it is allowed."""
    return not model.caps or ("vision" in model.caps and "tools" in model.caps)


# --- what this Mac can run ---------------------------------------------------------------------------------------------

def total_ram_gb() -> float:
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9


def free_disk_gb() -> float:
    folder = CACHE if CACHE.exists() else HOME if HOME.exists() else Path.home()
    return shutil.disk_usage(folder).free / 1e9


def fit(model: Model, ram_gb: float | None = None) -> tuple[str, str]:
    """("ok" | "tight" | "no", a sentence for the user). The weights and the context live in memory; macOS lets the GPU use
    about two thirds of it, so that is the budget. Rough on purpose: it warns, it does not forbid."""
    ram = total_ram_gb() if ram_gb is None else ram_gb
    need = model.gb * 1.2 + 1.5
    if need <= ram * 0.65:
        return "ok", f"Fits this Mac ({ram:.0f} GB memory)."
    if need <= ram * 0.85:
        return "tight", f"Needs about {need:.0f} GB of this Mac's {ram:.0f} GB: it will run, but other apps will slow down."
    return "no", f"Needs about {need:.0f} GB of memory and this Mac has {ram:.0f} GB: it will be very slow or fail."


def suggested(ram_gb: float | None = None) -> Model:
    """The model the first-run guide offers: the largest of Cornet's own that fits this Mac well, else the smallest."""
    fits = [m for m in CATALOG if fit(m, ram_gb)[0] == "ok"]
    return max(fits, key=lambda m: m.gb) if fits else min(CATALOG, key=lambda m: m.gb)


def label(model: Model, ram_gb: float | None = None) -> str:
    mark = {"ok": "", "tight": "  (tight on memory)", "no": "  (not enough memory)"}[fit(model, ram_gb)[0]]
    mark += "" if can_look(model) else "  (can't see the screen)"
    if model.engine == "ollama":
        return f"{model.name} - {model.gb:.1f} GB, installed in Ollama{mark}"
    if model.engine != "llama":   # the memory is the engine's, whose size it does not say
        return f"{model.name} - running in {ENGINES[model.engine].name}{mark}"
    return f"{model.name} - {model.gb:.1f} GB download{mark}"


def have_text(model: Model) -> str:
    if model.engine == "llama":
        return "Downloaded."
    return "Installed in Ollama." if model.engine == "ollama" else f"Running in {ENGINES[model.engine].name}."


def downloaded(model: Model) -> bool:
    """True when the weights and the projector are both fully in the cache (a file is only linked in once complete); an Ollama model is installed."""
    if model.engine != "llama":   # served by an app: there when it lists it
        return True
    snapshots = CACHE / f"models--{model.repo.replace('/', '--')}" / "snapshots"
    files = [p.name for p in snapshots.glob("*/*.gguf")] if snapshots.exists() else []
    return any(model.quant in f and "mmproj" not in f for f in files) and any("mmproj" in f for f in files)


def enough_disk(model: Model) -> bool:
    return free_disk_gb() > model.gb + 2


# --- the server ---------------------------------------------------------------------------------------------------------

def binary() -> str | None:
    """llama-server: the copy in the app bundle, the copy fetched for development, or None."""
    here = ROOT
    candidates = [here / "vendor" / "llama" / "llama-server"]
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", ""))
        candidates = [base / "llama" / "llama-server", Path(sys.executable).parent.parent / "Resources" / "llama" / "llama-server"] + candidates
    return next((str(c) for c in candidates if c.exists()), None)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _cache_bytes() -> int:
    return sum(p.stat().st_size for p in CACHE.rglob("*") if p.is_file() and not p.is_symlink()) if CACHE.exists() else 0


def _kill_stale() -> None:
    """A llama-server left behind by a crashed Cornet would hold gigabytes of memory: stop it before starting another."""
    try:
        pid = int(PIDFILE.read_text())
        if "llama-server" in subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True).stdout:
            os.kill(pid, signal.SIGTERM)
    except (OSError, ValueError):
        pass
    PIDFILE.unlink(missing_ok=True)


class Server:
    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.model: Model | None = None
        self.port = 0

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def running(self, model: Model | None = None) -> bool:
        return self.proc is not None and self.proc.poll() is None and (model is None or model == self.model)

    def stop(self) -> None:
        proc, self.proc, self.model = self.proc, None, None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
        PIDFILE.unlink(missing_ok=True)

    def _healthy(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self.url}/health", timeout=2) as reply:
                return reply.status == 200
        except OSError:   # includes 503 while the model is still loading
            return False

    def start(self, model: Model, on_progress=None) -> str:
        """Starts the server for `model`, downloading it first if needed, and returns its address once it answers.
        `on_progress(fraction, phase)` is called about once a second; phase is "downloading" or "loading". Blocks."""
        if self.running(model) and self._healthy():
            return self.url
        path = binary()
        if path is None:
            raise RuntimeError("the local model engine is missing from this copy of Cornet")
        self.stop()
        _kill_stale()
        HOME.mkdir(parents=True, exist_ok=True)
        CACHE.mkdir(parents=True, exist_ok=True)
        self.port, self.model = _free_port(), model
        log = open(LOG, "wb")
        self.proc = subprocess.Popen(
            [path, "-hf", f"{model.repo}:{model.quant}", "--host", "127.0.0.1", "--port", str(self.port),
             "--jinja", "-c", str(CONTEXT), "--no-webui"],
            env={**os.environ, "LLAMA_CACHE": str(CACHE)}, stdout=log, stderr=log, stdin=subprocess.DEVNULL)
        PIDFILE.write_text(str(self.proc.pid))
        start_bytes, deadline = _cache_bytes(), time.time() + READY_TIMEOUT
        while time.time() < deadline:
            if self.proc is None:   # stop() was called meanwhile (the user cancelled)
                raise RuntimeError("cancelled")
            if self.proc.poll() is not None:
                tail = LOG.read_text(errors="replace").strip().splitlines()[-3:]
                self.stop()
                raise RuntimeError("the local model engine stopped: " + " | ".join(tail)[:300])
            if self._healthy():
                return self.url
            if on_progress:
                got = _cache_bytes() - start_bytes
                need = model.gb * 1e9
                on_progress(min(1.0, max(0.0, got / need)), "downloading" if not downloaded(model) else "loading")
            time.sleep(1)
        self.stop()
        raise RuntimeError("the local model did not become ready")

    def ensure(self, model: Model) -> str:
        """For the agent: the address of a ready server, starting it if the model is already on disk (never downloads)."""
        if not downloaded(model):
            raise SettingsNeeded(f"{model.name} is not downloaded yet: choose it in Settings > Model and click Download")
        return self.start(model)


SERVER = Server()
