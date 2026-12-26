"""The voices Cornet can speak with, and how they get onto this Mac. The same idea as speech_models.py, for speaking instead of hearing.

A voice is picked in the first-run guide or Settings > Voice, with a short recorded sample to listen to first (voice_samples/, bundled: the
clips are outputs of the open models themselves). Voices that need files are downloaded then, with a progress bar, into
~/Library/Application Support/Cornet/models/voice/<id>. Kinds: "system" (this Mac's own voices, nothing to download), "kokoro" (Kokoro-82M through onnxruntime, English), "chatterbox" (Resemble AI's Chatterbox through MLX; it needs
a runtime this version does not carry, so it is listed with what it needs and cannot be chosen yet).
Each voice says how much memory it wants: a Mac with less than that is warned before the download, never silently left to stutter.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from cornet.paths import ROOT
from typing import Callable

from cornet.voice import speech_models   # the resumable, checksummed downloader

SUPPORT = Path.home() / "Library/Application Support/Cornet/models/voice"
SAMPLES = ROOT / "voice_samples"
KOKORO = "https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/main"


@dataclass(frozen=True)
class Voice:
    id: str
    name: str
    kind: str                           # system, kokoro, chatterbox
    mb: int                             # download, megabytes (0 when nothing is downloaded)
    note: str                           # one line for the chooser
    languages: tuple[str, ...] = ("en", "es")
    ram_gb: float = 0.0                 # memory the voice needs while it speaks; 0 = nothing worth warning about
    needs_gb: int = 0                   # a Mac with less installed memory than this is warned (comfortable use)
    files: tuple[tuple[str, str, str], ...] = ()   # (url, file name inside the folder, sha256)
    voice: str = ""                     # the voice inside the model (Kokoro)
    samples: tuple[tuple[str, str], ...] = ()      # (language, file in voice_samples/); none for Apple's voices (not ours to ship)
    credit: str = ""


KOKORO_FILES = (
    (f"{KOKORO}/onnx/model.onnx", "model.onnx", "8fbea51ea711f2af382e88c833d9e288c6dc82ce5e98421ea61c058ce21a34cb"),
    (f"{KOKORO}/tokenizer.json", "tokenizer.json", "77a02c8e164413299b4b4c403b14f8e0e1c1b727db4d46a09d6327b861060a34"),
)
# Chatterbox, as Hugging Face repos (mlx-community builds). "@shared/" files are kept once for every voice that uses them and are not linked into a voice's folder.
S3_FILES = (
    ('https://huggingface.co/mlx-community/S3TokenizerV2/resolve/main/config.json', '@shared/S3TokenizerV2/config.json', '8591fcc0eaae8c2bbfc69cf9d439933ecdf2d58cb9be63d00ce88736c4f2aa9d'),
    ('https://huggingface.co/mlx-community/S3TokenizerV2/resolve/main/model.safetensors', '@shared/S3TokenizerV2/model.safetensors', '928726bc1f206a613d36b8f49e297eae9c5593a21bf9b92ddfe2c23f85eb92cc'),
)
TURBO_FILES = (
    ('https://huggingface.co/mlx-community/chatterbox-turbo-4bit/resolve/main/added_tokens.json', 'added_tokens.json', '72e4ab6acb0d9309ac3df4b526ae5fd80a2da5bc5ab7bb02d85096a374f69193'),
    ('https://huggingface.co/mlx-community/chatterbox-turbo-4bit/resolve/main/conds.safetensors', 'conds.safetensors', 'df9ad2c54848027d94cf01f9fc0ed22bc5d3165df6e6a85c903c1124b8a78a4a'),
    ('https://huggingface.co/mlx-community/chatterbox-turbo-4bit/resolve/main/config.json', 'config.json', '8b99a849d4a1bae2576b70f0a4c67bd48faf3f4164b8774d6f12f4cdd2533b7e'),
    ('https://huggingface.co/mlx-community/chatterbox-turbo-4bit/resolve/main/merges.txt', 'merges.txt', '1ce1664773c50f3e0cc8842619a93edc4624525b728b188a9e0be33b7726adc5'),
    ('https://huggingface.co/mlx-community/chatterbox-turbo-4bit/resolve/main/model.safetensors', 'model.safetensors', '59603c7f62272b72d4b1d7870e0bf546b5f88561a367daf6fd6282da997a54a4'),
    ('https://huggingface.co/mlx-community/chatterbox-turbo-4bit/resolve/main/model.safetensors.index.json', 'model.safetensors.index.json', 'e5ef5ca8e996c3ce3fbca268784942d10150628d20bf8ca8608bac02c87cf3ea'),
    ('https://huggingface.co/mlx-community/chatterbox-turbo-4bit/resolve/main/special_tokens_map.json', 'special_tokens_map.json', '92ba8063bf40aa163eadebbfe0de07c2aebe44cf0d4a9e8726580b0781fd2640'),
    ('https://huggingface.co/mlx-community/chatterbox-turbo-4bit/resolve/main/tokenizer_config.json', 'tokenizer_config.json', 'bca16a2ac1ddbd78b8d6228f0031884cc74b6ea54b967d6f6d2ebae9ccde23e6'),
    ('https://huggingface.co/mlx-community/chatterbox-turbo-4bit/resolve/main/vocab.json', 'vocab.json', 'f6bd25a65e4e63ca31360e9fb11c7e4f9a391a78385d640acd814092dd6eee4f'),
)
MULTI_FILES = (
    ('https://huggingface.co/mlx-community/chatterbox-multilingual-v3/resolve/main/config.json', 'config.json', 'b2097a15078624f41fcdaad9fc82f7b91ab0d39771aebc1af1775b0feaafe309'),
    ('https://huggingface.co/mlx-community/chatterbox-multilingual-v3/resolve/main/model.safetensors', 'model.safetensors', 'e702f2c441e040bd360e59a86c85d462539759d665e41cfd1938adadd74187a3'),
    ('https://huggingface.co/mlx-community/chatterbox-multilingual-v3/resolve/main/tokenizer.json', 'tokenizer.json', '69632f47220a788a52ce2661d096453c5655e9bf25289d89a8d832c46ee07dbf'),
    ('https://huggingface.co/mlx-community/chatterbox-fp16/resolve/main/conds.safetensors', 'conds.safetensors', '709e5a7fa80e010a011c8244f553853aed7a49c106fff54008fbd89a0f5a6148'),
)
VOICES = [
    Voice("system", "This Mac's voice", "system", 0, "Apple's voices, installed on your Mac. Works everywhere; Enhanced and Premium ones sound better (Settings > Voice)."),
    Voice("kokoro-heart", "Kokoro: Heart (English)", "kokoro", 330, "Natural, light and quick, runs on this Mac. English only; Spanish uses the voice above.",
          ("en",), 0.8, 8, KOKORO_FILES + ((f"{KOKORO}/voices/af_heart.bin", "af_heart.bin", "d583ccff3cdca2f7fae535cb998ac07e9fcb90f09737b9a41fa2734ec44a8f0b"),),
          "af_heart", (("en", "kokoro-heart-en.wav"),), "Kokoro-82M by hexgrad, Apache-2.0."),
    Voice("kokoro-bella", "Kokoro: Bella (English)", "kokoro", 330, "Natural, light and quick, runs on this Mac. English only; Spanish uses the voice above.",
          ("en",), 0.8, 8, KOKORO_FILES + ((f"{KOKORO}/voices/af_bella.bin", "af_bella.bin", "f69d836209b78eb8c66e75e3cda491e26ea838a3674257e9d4e5703cbaf55c8b"),),
          "af_bella", (("en", "kokoro-bella-en.wav"),), "Kokoro-82M by hexgrad, Apache-2.0."),
    Voice("chatterbox-turbo", "Chatterbox Turbo (English)", "chatterbox", 920, "The most expressive. English only. Heavy: it holds several gigabytes of memory while it speaks.",
          ("en",), 4.7, 16, TURBO_FILES + S3_FILES, "", (("en", "chatterbox-turbo-en.wav"),), "Chatterbox by Resemble AI (MIT); MLX build by mlx-community (Apache-2.0); speech tokenizer from CosyVoice2 by FunAudioLLM (Apache-2.0)."),
    Voice("chatterbox-multi", "Chatterbox (English and Spanish)", "chatterbox", 3200, "The most expressive, in both languages. Heavy: several gigabytes of memory, and about a second of waiting per sentence.",
          ("en", "es"), 6.7, 16, MULTI_FILES + S3_FILES, "", (("en", "chatterbox-multi-en.wav"), ("es", "chatterbox-multi-es.wav")), "Chatterbox by Resemble AI (MIT); MLX build by mlx-community; speech tokenizer from CosyVoice2 by FunAudioLLM (Apache-2.0)."),
]
BY_ID = {v.id: v for v in VOICES}
DEFAULT = "auto"   # the natural voice while the plan has it, else this Mac's


def installed_ram_gb() -> float:
    try:
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2**30
    except (ValueError, OSError):
        return 0.0


def memory_warning(voice: Voice, ram: float | None = None) -> str:
    """A plain warning when this Mac has less memory than the voice is comfortable with, else ''."""
    have = installed_ram_gb() if ram is None else ram
    if not voice.needs_gb or have <= 0 or have >= voice.needs_gb - 0.5:
        return ""
    return (f"This Mac has {have:.0f} GB of memory and this voice wants about {voice.ram_gb:.1f} GB while it speaks, on top of everything else that is open. "
            f"It can make your Mac slow and the speech stutter. {'Kokoro, ' if voice.kind == 'chatterbox' else ''}This Mac's voice uses none of it.")


def runtime_problem(voice: Voice) -> str:
    """Why this build cannot speak with the voice at all ('' when it can)."""
    if voice.kind == "chatterbox":
        import platform
        if platform.machine() != "arm64":
            return "needs a Mac with Apple silicon (an M-series chip)"
        try:
            import mlx_audio   # noqa: F401
            return ""
        except ImportError:
            return "needs the Chatterbox runtime, which this build of Cornet does not include"
    if voice.kind == "kokoro":
        try:
            import misaki.en, onnxruntime, spacy   # noqa: F401, E401
            return ""
        except ImportError:
            return "this version of Cornet is missing Kokoro's runtime"
    return ""


def sample_path(voice: Voice, language: str) -> Path | None:
    for lang, name in voice.samples:
        if lang == language and (SAMPLES / name).exists():
            return SAMPLES / name
    return None


def folder(voice: Voice) -> Path:
    return SUPPORT / voice.id


def shared_folder() -> Path:
    return SUPPORT / "_shared"


def installed(voice: Voice) -> bool:
    if not voice.files:
        return voice.kind == "system"
    shared = all((shared_folder() / n.removeprefix("@shared/")).exists() for _, n, _ in voice.files if n.startswith("@shared/"))
    return shared and (folder(voice) / ".complete").exists()


def remove(voice: Voice) -> None:
    shutil.rmtree(folder(voice), ignore_errors=True)


def download(voice: Voice, on_progress: Callable[[float, str], None] = lambda fraction, text: None,
             cancelled: Callable[[], bool] = lambda: False, opener=None) -> Path:
    """Fetch a voice's files. Blocking; raises speech_models.Cancelled or OSError (disk, network, checksum)."""
    if installed(voice) or not voice.files:
        return folder(voice)
    if (problem := runtime_problem(voice)):
        raise OSError(f"{voice.name} {problem}")
    need = voice.mb / 1000 * 1.3
    if speech_models.free_gb(SUPPORT) < need:
        raise OSError(f"not enough disk space: {voice.name} needs about {need:.1f} GB free")
    target = folder(voice)
    work = target.with_name(target.name + ".work")
    work.mkdir(parents=True, exist_ok=True)
    total_mb = max(voice.mb, 1)
    done_mb = 0.0
    for url, name, sha in voice.files:
        shared_only = name.startswith("@shared/")
        shared = SUPPORT / "_shared" / name.removeprefix("@shared/")   # a file used by several voices is downloaded once
        if not shared.exists():
            def on_bytes(got, total, base=done_mb):
                on_progress(min(0.97, (base + got / 1e6) / total_mb), f"Downloading {voice.name}: {int(base + got / 1e6)} of {total_mb} MB")
            speech_models.fetch(url, shared, on_bytes, cancelled, sha, **({"opener": opener} if opener else {}))
        done_mb += max(shared.stat().st_size / 1e6, 0.001)
        if not shared_only:
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            (work / name).unlink(missing_ok=True)
            os.link(shared, work / name)
    (work / ".complete").write_text("ok")
    shutil.rmtree(target, ignore_errors=True)
    work.rename(target)
    on_progress(1.0, f"{voice.name} is ready.")
    return target
