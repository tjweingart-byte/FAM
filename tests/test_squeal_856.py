"""§856: a held, sung note after the words is found, retaken, or silenced.

The owner, 12.10: "the voice randomly makes a loud, high pitched noise. It
doesn't show up in the script". Measured in their recordings: ~0.3-0.5 s of
one vowel at 350-400 Hz, twice the narrator's pitch, nearly pure tone. No
GPU and no recording here: speech is a synthetic voice - a harmonic stack
whose pitch wanders, in syllables, with breath noise - and the note is a
steady stack at twice its pitch.
"""
from __future__ import annotations

import contextlib
import dataclasses
import pathlib
import sys
import types

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pace_level  # noqa: E402
import squeal  # noqa: E402
import tts  # noqa: E402
from tts import ChatterboxEngine  # noqa: E402

RATE = 24000
SENTENCE = "Nvidia added to the nerves, and the futures kept sliding all morning."


def _speech(seconds: float, pitch: float = 140.0, seed: int = 0,
            rise_to: float | None = None) -> np.ndarray:
    """A voice-like signal: harmonics of a wandering pitch, cut into
    syllables (~5 a second) with gaps, plus a little breath noise.
    `rise_to` bends the last 0.4 s up to that pitch, a question's rise."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    f0 = pitch * (1 + 0.08 * np.sin(2 * np.pi * 0.7 * t + rng.uniform(0, 6))
                  + 0.04 * np.sin(2 * np.pi * 3.1 * t + rng.uniform(0, 6)))
    if rise_to:
        tail = t > seconds - 0.4
        f0[tail] *= np.linspace(1.0, rise_to / pitch, int(tail.sum()))
    phase = 2 * np.pi * np.cumsum(f0) / RATE
    voice = sum((0.6 / k) * np.sin(k * phase) for k in range(1, 12))
    syllables = np.clip(np.sin(2 * np.pi * 2.5 * t) * 1.4, 0, 1) ** 0.5
    noise = 0.05 * rng.standard_normal(n)
    return (0.25 * voice * syllables + noise * syllables).astype(np.float32)


def _note(seconds: float, pitch: float) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    vibrato = 1 + 0.01 * np.sin(2 * np.pi * 5 * t)
    phase = 2 * np.pi * np.cumsum(pitch * vibrato) / RATE
    stack = sum((0.7 / k) * np.sin(k * phase) for k in range(1, 8))
    return (0.6 * stack).astype(np.float32)


def _pcm(*parts: np.ndarray) -> bytes:
    x = np.concatenate(parts)
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()


def _gap(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * RATE), dtype=np.float32)


def _sung(seed: int = 0, note_seconds: float = 0.45) -> bytes:
    """What the owner heard: a sentence, then the note, then the pause."""
    return _pcm(_speech(4.0, seed=seed), _note(note_seconds, 360.0), _gap(0.4))


def _clean(seed: int = 0) -> bytes:
    return _pcm(_speech(4.0, seed=seed), _gap(0.4))


# -- finding it -------------------------------------------------------------


def test_the_note_after_the_words_is_found_where_it_is():
    found = squeal.find(_sung(), RATE)
    assert found is not None
    assert 3.9 < found.start < 4.1 and 4.35 < found.end < 4.55
    assert 330 < found.pitch < 390
    assert found.pitch / found.speaking >= squeal.PITCH_RATIO


def test_speech_alone_has_none():
    for seed in range(5):
        assert squeal.find(_clean(seed), RATE) is None


def test_a_high_voice_is_not_a_squeal_for_being_high():
    assert squeal.find(_pcm(_speech(4.0, pitch=220.0), _gap(0.3)), RATE) is None
    sung = _pcm(_speech(4.0, pitch=220.0), _note(0.4, 470.0), _gap(0.3))
    assert squeal.find(sung, RATE) is not None


def test_a_questions_rise_is_not_one():
    asked = _pcm(_speech(4.0, pitch=140.0, rise_to=220.0), _gap(0.3))
    assert squeal.find(asked, RATE) is None


def test_a_blip_shorter_than_the_floor_is_not_one():
    assert squeal.find(_sung(note_seconds=0.1), RATE) is None


def test_one_steady_tone_throughout_has_nothing_above_itself():
    """§652's stub model reads as a pure 220 Hz sine: never a squeal."""
    t = np.arange(3 * RATE) / RATE
    assert squeal.find(_pcm((0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)),
                       RATE) is None


def test_silence_and_nonsense_never_raise():
    assert squeal.find(b"", RATE) is None
    assert squeal.find(b"\x00" * 48000, RATE) is None
    assert squeal.find(b"\x01", RATE) is None


def test_silencing_keeps_the_length_and_removes_the_note():
    pcm = _sung()
    found = squeal.find(pcm, RATE)
    quiet = squeal.silence(pcm, RATE, found)
    assert len(quiet) == len(pcm)
    assert squeal.find(quiet, RATE) is None
    # The words before it are untouched.
    cut = int(3.8 * RATE) * 2
    assert quiet[:cut] == pcm[:cut]


# -- on the worker ------------------------------------------------------------


def _card(monkeypatch, tmp_path, takes: list, **changes):
    """A model that reads `takes[i]` (pcm) on its i-th call and records the
    seeds it was given."""
    calls = types.SimpleNamespace(seeds=[], generated=0)

    class Wav:
        def __init__(self, pcm):
            self.samples = np.frombuffer(pcm, "<i2").astype(np.float32) / 32768

        def squeeze(self, axis):
            return self

        def detach(self):
            return self

        def cpu(self):
            return self

        def numpy(self):
            return self.samples

    class Model:
        sr = RATE
        device = "cuda"
        conds = None

        def prepare_conditionals(self, path, exaggeration=0.5):
            self.conds = ("conds", path)

        def generate(self, text, **kwargs):
            take = calls.generated
            calls.generated += 1
            return Wav(takes[take])

    torch = types.ModuleType("torch")
    torch.inference_mode = contextlib.nullcontext
    torch.manual_seed = lambda seed: calls.seeds.append(seed)
    monkeypatch.setitem(sys.modules, "torch", torch)
    reference = tmp_path / "reference_3.wav"
    reference.write_bytes(b"RIFF" + b"\x00" * 64)
    model = Model()
    monkeypatch.setattr(ChatterboxEngine, "_model", classmethod(lambda cls: model))
    monkeypatch.setattr(ChatterboxEngine, "reference_path", staticmethod(lambda: reference))
    monkeypatch.setattr(ChatterboxEngine, "_conds", {})
    monkeypatch.setattr(ChatterboxEngine, "_shas", {})
    monkeypatch.setattr(ChatterboxEngine, "retakes", 0)
    monkeypatch.setattr(ChatterboxEngine, "squeal_retakes", 0)
    monkeypatch.setattr(ChatterboxEngine, "squeals_silenced", 0)
    monkeypatch.setattr(tts, "settings", dataclasses.replace(
        tts.settings, target_wpm=150.0, chatterbox_seeded=True,
        chatterbox_seed_salt="", **changes))
    monkeypatch.setattr(pace_level, "settings", tts.settings)
    return calls, reference


def test_a_sung_reading_is_taken_again_and_the_clean_retake_kept(monkeypatch, tmp_path):
    clean = _clean(seed=1)
    calls, reference = _card(monkeypatch, tmp_path, [_sung(), clean])
    pcm, _ = ChatterboxEngine()._synth_blocking(SENTENCE)
    assert calls.generated == 2
    assert squeal.find(pcm, RATE) is None
    assert ChatterboxEngine.squeal_retakes == 1
    assert ChatterboxEngine.squeals_silenced == 0
    sha = ChatterboxEngine.reference_sha256(reference)
    assert calls.seeds == [tts.chunk_seed(sha, SENTENCE, ""),
                           tts.chunk_seed(sha, SENTENCE, "\nsqueal")]


def test_an_ordinary_reading_is_read_once(monkeypatch, tmp_path):
    calls, _ = _card(monkeypatch, tmp_path, [_clean()])
    ChatterboxEngine()._synth_blocking(SENTENCE)
    assert calls.generated == 1 and ChatterboxEngine.squeal_retakes == 0


def test_when_both_takes_sing_the_shorter_note_is_silenced(monkeypatch, tmp_path):
    first, second = _sung(note_seconds=0.5), _sung(seed=2, note_seconds=0.3)
    calls, _ = _card(monkeypatch, tmp_path, [first, second])
    pcm, _ = ChatterboxEngine()._synth_blocking(SENTENCE)
    assert calls.generated == 2
    assert len(pcm) == len(second)
    assert squeal.find(pcm, RATE) is None
    assert ChatterboxEngine.squeals_silenced == 1


def test_a_retake_said_twice_is_not_swapped_in(monkeypatch, tmp_path):
    """Clean of the note but twice the sentence's length: the first take,
    whose note is then silenced, is the better of two wrong readings."""
    twice = _pcm(_speech(10.0, seed=3), _gap(0.3))
    calls, _ = _card(monkeypatch, tmp_path, [_sung(), twice])
    pcm, _ = ChatterboxEngine()._synth_blocking(SENTENCE)
    assert len(pcm) == len(_sung())
    assert squeal.find(pcm, RATE) is None
    assert ChatterboxEngine.squeals_silenced == 1


def test_the_check_can_be_switched_off(monkeypatch, tmp_path):
    sung = _sung()
    calls, _ = _card(monkeypatch, tmp_path, [sung],
                     chatterbox_squeal_retake=False)
    pcm, _ = ChatterboxEngine()._synth_blocking(SENTENCE)
    assert calls.generated == 1 and len(pcm) == len(sung)
    assert squeal.find(pcm, RATE) is not None


def test_the_setting_is_copied_where_it_is_settled():
    import config

    assert config.settings.chatterbox_squeal_retake is True
    assert "CHATTERBOX_SQUEAL_RETAKE=1" in (ROOT / ".env.example").read_text()


def test_the_worker_reports_its_count():
    text = (ROOT / "voice_worker" / "server.py").read_text()
    assert '"squeal_retakes"' in text and '"squeals_silenced"' in text


def test_a_change_to_the_measure_runs_the_worker_check():
    workflow = (ROOT / ".github" / "workflows" / "voice-worker.yml").read_text()
    assert '"squeal.py"' in workflow
