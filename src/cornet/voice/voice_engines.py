"""Speaking with a voice chosen in voice_models.py. KokoroVoice runs Kokoro-82M with onnxruntime and Misaki's lexicon (no espeak-ng: it is GPL,
so a word Misaki does not know is dropped from the phonemes instead of being spelled out by another engine). RoutedVoice picks between
the chosen local voice and this Mac's own voice, and falls back to the Mac's on any failure or language the voice lacks."""

from __future__ import annotations

import json
import re
import threading

import numpy as np

from cornet import tracing
from cornet.voice import voice_models

RATE = 24000


class NotReady(RuntimeError):
    """A local voice that is still loading: the chain speaks this sentence."""


GAP = 0.09          # seconds of quiet between sentences
MAX_IDS = 400       # Kokoro takes at most 510 tokens in one go; a long sentence is cut at a comma or space below this


def chunks(text: str, limit: int = 560) -> list[str]:
    """The text cut at sentence ends into pieces of at most `limit` characters (a very long sentence is cut at a space)."""
    pieces: list[str] = []
    current = ""
    for sentence in re.split(r"(?<=[.!?…])\s+", text.strip()):
        while len(sentence) > limit:   # one enormous sentence: cut it at the last space that fits
            cut = sentence.rfind(" ", 0, limit)
            cut = cut if cut > 0 else limit
            sentence, rest = sentence[:cut], sentence[cut:].strip()
            pieces.extend([current] if current else [])
            current = ""
            pieces.append(sentence)
            sentence = rest
        if current and len(current) + 1 + len(sentence) > limit:
            pieces.append(current)
            current = ""
        current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return [p for p in pieces if p.strip()]


def sentences(text: str, g2p, vocab: dict) -> list[list[int]]:
    """The text as token ids, one list per sentence (long sentences cut), so no piece is longer than the model accepts."""
    out: list[list[int]] = []
    for part in re.split(r"(?<=[.!?…])\s+|\n+", text.strip()):
        if not part.strip():
            continue
        phonemes, _ = g2p(part)
        ids = [vocab[c] for c in phonemes if c in vocab]   # a sound the vocabulary lacks is left out
        while len(ids) > MAX_IDS:
            cut = max((i for i, c in enumerate(ids[:MAX_IDS]) if c == vocab.get(" ")), default=MAX_IDS)
            out.append(ids[:cut])
            ids = ids[cut:]
        if ids:
            out.append(ids)
    return out


class KokoroVoice:
    languages = ("en",)

    def __init__(self, voice: voice_models.Voice) -> None:
        self.voice = voice
        self._lock = threading.Lock()
        self._ready = None

    def _load(self):
        if self._ready is None:
            import onnxruntime
            from misaki import en
            folder = voice_models.folder(self.voice)
            vocab = json.loads((folder / "tokenizer.json").read_text())["model"]["vocab"]
            session = onnxruntime.InferenceSession(str(folder / "model.onnx"), providers=["CPUExecutionProvider"])
            styles = np.fromfile(folder / f"{self.voice.voice}.bin", dtype=np.float32).reshape(-1, 1, 256)
            self._ready = (session, vocab, styles, en.G2P(trf=False, british=False, fallback=None))
        return self._ready

    def create(self, text: str, language: str) -> tuple[np.ndarray, int]:
        if language not in self.languages:
            raise RuntimeError("Kokoro speaks English only")
        with self._lock:
            session, vocab, styles, g2p = self._load()
            pieces = []
            for ids in sentences(text, g2p, vocab):
                wav = session.run(None, {"input_ids": np.array([[0] + ids + [0]], dtype=np.int64), "style": styles[min(len(ids), len(styles) - 1)],
                                         "speed": np.array([1.0], dtype=np.float32)})[0].squeeze().astype(np.float32)
                pieces += [wav, np.zeros(int(RATE * GAP), dtype=np.float32)]
        if not pieces:
            return np.zeros(0, dtype=np.float32), RATE
        return np.concatenate(pieces[:-1]), RATE


class ChatterboxVoice:
    """Chatterbox (Resemble AI) through MLX on this Mac's GPU. The model is held in memory only while it is being used: it is unloaded after
    IDLE seconds so its several gigabytes go back to the system. Its two Hugging Face lookups (the model folder and the shared speech tokenizer)
    are answered from the files the chooser downloaded, so nothing is fetched from the network here."""
    IDLE = 600   # seconds unused before the model is let go

    def __init__(self, voice: voice_models.Voice) -> None:
        self.voice, self.languages = voice, voice.languages
        self._model, self._timer, self._warm, self._loading = None, None, False, False
        self._lock = threading.RLock()

    def ready(self) -> bool:
        return self._model is not None and self._warm

    def preload(self) -> None:
        """Load the model and run one short sentence, on a worker thread: the first run compiles the GPU programs and takes tens of seconds, which
        must never happen while someone is waiting to be answered (the voice in the chain speaks until this is done)."""
        with self._lock:
            if self._loading or self.ready():
                return
            self._loading = True

        def work() -> None:
            try:
                with self._lock:
                    self._load()
                    rate = int(getattr(self._model, "sample_rate", 24000))
                    for _ in self._model.generate(text="Ready.", verbose=False, **({"lang_code": "en"} if len(self.languages) > 1 else {})):
                        pass
                    self._warm = True
                    self._schedule_unload()
                tracing.event("local_voice_ready", voice=self.voice.id)
            except Exception as problem:
                tracing.event("local_voice_failed", voice=self.voice.id, reason=f"{type(problem).__name__}: {problem}"[:120])
            finally:
                self._loading = False
        threading.Thread(target=work, daemon=True, name="chatterbox-load").start()

    def _schedule_unload(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(self.IDLE, self.unload)
        self._timer.daemon = True
        self._timer.start()

    def _load(self):
        if self._model is None:
            import huggingface_hub
            local = {"mlx-community/S3TokenizerV2": voice_models.shared_folder() / "S3TokenizerV2"}
            original = huggingface_hub.snapshot_download

            def offline(repo_id, *args, **kwargs):
                found = local.get(str(repo_id))
                if found is None:
                    raise RuntimeError(f"{repo_id} is not available offline")
                return str(found)
            huggingface_hub.snapshot_download = offline
            try:
                from mlx_audio.tts.utils import load_model
                self._model = load_model(str(voice_models.folder(self.voice)))
            finally:
                huggingface_hub.snapshot_download = original
        return self._model

    def unload(self) -> None:
        with self._lock:
            self._model, self._warm = None, False
            try:
                import gc
                import mlx.core as mx
                gc.collect()
                mx.clear_cache()
            except Exception:
                pass

    def create(self, text: str, language: str) -> tuple[np.ndarray, int]:
        if language not in self.languages:
            raise RuntimeError(f"{self.voice.name} does not speak {language!r}")
        if not self.ready():
            self.preload()
            raise NotReady(f"{self.voice.name} is still loading")
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            try:
                model = self._model
                rate = int(getattr(model, "sample_rate", 24000))
                pieces = []
                for piece in chunks(text, 280):
                    extra = {"lang_code": language} if len(self.languages) > 1 else {}
                    audio = [np.array(r.audio, dtype=np.float32).reshape(-1) for r in model.generate(text=piece, verbose=False, **extra)]
                    pieces += [np.concatenate(audio) if audio else np.zeros(0, dtype=np.float32), np.zeros(int(rate * GAP), dtype=np.float32)]
            finally:
                self._schedule_unload()
        return (np.concatenate(pieces[:-1]) if pieces else np.zeros(0, dtype=np.float32)), rate


def make_engine(voice: voice_models.Voice):
    return ChatterboxVoice(voice) if voice.kind == "chatterbox" else KokoroVoice(voice)


class RoutedVoice:
    """Same shape as SystemVoice (create, refresh, prefer, voice_for), so the rest of the app does not care which one speaks."""

    def __init__(self, chain, chosen, make=make_engine) -> None:
        self.chain, self.chosen, self._make = chain, chosen, make
        self._engines: dict[str, object] = {}

    def refresh(self, force: bool = False) -> None:
        self.chain.refresh(force)

    def prefer(self, english: str = "", spanish: str = "") -> None:
        self.chain.prefer(english, spanish)

    def voice_for(self, language: str):
        return self.chain.voice_for(language)

    def engine_for(self, voice: voice_models.Voice, language: str):
        """The local engine to use for this request, or None when the chain should speak (not chosen, not installed, not this language, not runnable)."""
        if voice.kind not in ("kokoro", "chatterbox") or language not in voice.languages or not voice_models.installed(voice) or voice_models.runtime_problem(voice):
            return None
        return self._engines.setdefault(voice.id, self._make(voice))

    def warm(self) -> None:
        """Start loading the chosen local voice (at launch, and when it is chosen), so its first sentence is not the one that waits."""
        chosen = voice_models.BY_ID.get(self.chosen())
        engine = self.engine_for(chosen, chosen.languages[0]) if chosen is not None else None
        if engine is not None and hasattr(engine, "preload"):
            engine.preload()

    def create(self, text: str, language: str):
        chosen = voice_models.BY_ID.get(self.chosen())
        engine = self.engine_for(chosen, language) if chosen is not None else None
        if engine is not None:
            try:
                return engine.create(text, language)
            except NotReady:
                tracing.event("local_voice_loading", voice=chosen.id)
            except Exception as problem:   # never silent: the chain speaks it
                tracing.event("local_voice_failed", voice=chosen.id, reason=f"{type(problem).__name__}: {problem}"[:120])
        return self.chain.create(text, language)
