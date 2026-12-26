import numpy as np
from cornet.voice import voice_engines as E
from cornet.voice import voice_models as M


def test_a_mac_with_little_memory_is_warned_before_a_heavy_voice_and_not_before_a_light_one():
    turbo, kokoro = M.BY_ID["chatterbox-turbo"], M.BY_ID["kokoro-heart"]
    assert "8 GB of memory" in M.memory_warning(turbo, 8) and "stutter" in M.memory_warning(turbo, 8)
    assert M.memory_warning(turbo, 16) == "" and M.memory_warning(turbo, 36) == ""
    assert M.memory_warning(kokoro, 8) == "" and M.memory_warning(M.BY_ID["system"], 4) == ""
    assert "Kokoro" in M.memory_warning(M.BY_ID["chatterbox-multi"], 8)    # it names a lighter local choice


def test_every_voice_with_files_has_a_checksum_and_every_listed_sample_exists():
    for v in M.VOICES:
        assert all(len(sha) == 64 for _, _, sha in v.files), v.id
        for lang, name in v.samples:
            assert (M.SAMPLES / name).exists() and lang in v.languages, (v.id, name)
    assert M.sample_path(M.BY_ID["chatterbox-multi"], "es").name == "chatterbox-multi-es.wav" and M.sample_path(M.BY_ID["system"], "en") is None


def test_chatterbox_needs_apple_silicon_and_its_runtime(monkeypatch):
    import platform, sys
    turbo = M.BY_ID["chatterbox-turbo"]
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    assert "Apple silicon" in M.runtime_problem(turbo)
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    monkeypatch.setitem(sys.modules, "mlx_audio", None)      # not importable
    assert "does not include" in M.runtime_problem(turbo) and M.runtime_problem(M.BY_ID["system"]) == ""


class Chain:
    def __init__(self): self.said = []
    def refresh(self, force=False): pass
    def prefer(self, e="", s=""): pass
    def voice_for(self, l): return None
    def create(self, text, language): self.said.append(("chain", text)); return np.zeros(3, dtype=np.float32), 22050


def test_the_routed_voice_uses_the_chosen_local_voice_only_for_its_language_and_falls_back_on_failure(monkeypatch):
    chain = Chain()
    monkeypatch.setattr(M, "installed", lambda v: True)
    monkeypatch.setattr(M, "runtime_problem", lambda v: "")

    class Engine:
        broken = False
        def __init__(self, voice): pass
        def create(self, text, language):
            if Engine.broken: raise RuntimeError("boom")
            return np.ones(5, dtype=np.float32), 24000
    routed = E.RoutedVoice(chain, lambda: "kokoro-heart", Engine)
    assert routed.create("hi", "en")[1] == 24000 and chain.said == []             # local
    assert routed.create("hola", "es")[1] == 22050 and chain.said[-1][1] == "hola"   # Spanish: the chain
    Engine.broken = True
    assert routed.create("hi", "en")[1] == 22050                                    # failure: the chain, never silence
    assert E.RoutedVoice(chain, lambda: "auto", Engine).create("x", "en")[1] == 22050
    assert E.RoutedVoice(chain, lambda: "system", Engine).create("x", "en")[1] == 22050   # this Mac's own voice: the chain


def test_long_text_is_cut_into_pieces_the_model_accepts():
    vocab = {c: i + 1 for i, c in enumerate("abcdefghij ")}
    ids = E.sentences("aaaa. bbbb! " + "cc " * 400, lambda t: (t.replace(".", "").replace("!", ""), None), vocab)
    assert len(ids) >= 3 and all(len(x) <= E.MAX_IDS for x in ids)
