"""PROBLEMS.md §982 (Packet 7): a new recording is checked and heard cloned
before it is a voice, never without the speaker's permission, and never kept."""
import asyncio
import base64
import io
import wave
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

import app as appmod
import expression_trial
import reference_takes
import tts
import voice_bank

RATE = 48000
YES = {"consent": "yes", "commercial_use": "yes", "synthetic_voice_cleared": "yes"}
ROOT = Path(__file__).resolve().parents[1]


def speech(seconds=14.0, swing=5.0, gain=0.25):
    """A voice-like buzz whose pitch swings, beating like syllables."""
    t = np.arange(int(RATE * seconds)) / RATE
    hz = 140 * 2 ** (swing * np.sin(2 * np.pi * 0.7 * t) / 12)
    phase = 2 * np.pi * np.cumsum(hz) / RATE
    x = sum(np.sin(phase * k) / k for k in (1, 2, 3)) / 1.8
    x = x * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t)) * gain
    x[t % 2 > 1.7] = 0        # a beat at each full stop
    return x + quiet(seconds)


def quiet(seconds):
    return np.random.default_rng(1).normal(0, 0.0002, int(RATE * seconds))


def wav(x, width=2, channels=1):
    x = np.repeat(np.clip(x, -1, 1), channels)
    raw = ((x * (2 ** 31 - 1)).astype("<i4").view("u1").reshape(-1, 4)[:, 4 - width:].tobytes())
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(channels), f.setsampwidth(width), f.setframerate(RATE)
        f.writeframes(raw)
    return out.getvalue()


def test_a_take_is_trimmed_at_both_ends_and_otherwise_left_alone():
    said = speech()
    kept, clipped = reference_takes.tidy(wav(np.concatenate([quiet(2), said, quiet(3)])))
    x, rate = reference_takes.pcm_of(kept)
    assert rate == RATE and clipped == 0
    assert 13.7 <= len(x) / rate <= 14.3
    assert abs(np.max(np.abs(x)) - np.max(np.abs(said))) < 0.01   # not levelled
    # What is added to the bank is byte for byte what was heard.
    assert voice_bank.prepare_upload(kept) == (kept, None)
    assert reference_takes.check(kept)["listen_for"] == []


@pytest.mark.parametrize("width,channels", [(3, 1), (2, 2), (3, 2)])
def test_the_files_recorders_write_are_read(width, channels):
    if width == 3:
        pytest.importorskip("av")
    kept, _ = reference_takes.tidy(wav(speech(), width, channels))
    with wave.open(io.BytesIO(kept)) as f:
        assert (f.getsampwidth(), f.getnchannels()) == (2, 1)


@pytest.mark.parametrize("x,said", [
    (speech(9), "fast"),
    (speech(19), "slowly"),
    (speech(gain=6), "too loud"),
    (np.concatenate([speech(6), quiet(1.2), speech(7)]), "a pause of"),
    (speech() + 50 * quiet(14), "the room"),
    (speech() + 15 * quiet(14), "the room"),
    (np.concatenate([speech(6.5, gain=0.1), speech(7.5, gain=0.4)]), "starts quieter"),
    (speech(swing=0.5), "flat in the first six seconds"),
])
def test_each_fault_in_the_brief_is_named(x, said):
    kept, clipped = reference_takes.tidy(wav(x))
    assert any(said in line for line in reference_takes.check(kept, clipped)["listen_for"])


@pytest.mark.parametrize("bad", [b"", b"not audio", wav(quiet(5) * 0), wav(speech(1))])
def test_what_cannot_be_a_voice_is_refused(bad):
    with pytest.raises(voice_bank.VoiceBankError):
        reference_takes.tidy(bad)


# --- hearing it cloned ---------------------------------------------------------

@pytest.fixture
def bank(tmp_path, monkeypatch):
    monkeypatch.setenv("FAM_VOICES_DIR", str(tmp_path / "voices"))
    held = voice_bank.VoiceBank(str(tmp_path / "bank.db"))
    voice_bank.reset(held)
    yield held
    voice_bank.reset(None)


@pytest.fixture
def take():
    return reference_takes.tidy(wav(speech()))[0]


def test_a_recording_is_never_cloned_without_permission(bank, take):
    for missing in YES:
        with pytest.raises(voice_bank.VoiceBankError):
            with voice_bank.trying(take, dict(YES, **{missing: "no"})):
                pass


def test_the_voice_machine_is_sent_the_take_being_tried_and_not_the_house_voice(bank, take):
    from remote_voice import RemoteChatterboxEngine as Remote

    bank.add("arthur", "Arthur", take, YES)
    config = Remote.config()
    with voice_bank.trying(take, dict(YES, speaker="A Name")) as slug:
        first = Remote._payload("Hello.", config, slug)
        assert first["voice"] == slug and first["voice_sha"] and "reference" not in first
        again = Remote._payload("Hello.", config, slug, with_recording=True)
        assert base64.b64decode(again["reference"]) == take
        assert again["rights"] == YES                     # the name stays here
        assert tts.ChatterboxEngine.reference_for(slug).read_bytes() == take
        assert not voice_bank.known(slug)
    # Gone with the call: no row, no catalogue entry, no draw.
    assert [v.slug for v in voice_bank.catalogue()] == ["arthur"]
    assert Remote._payload("Hello.", config, slug)["voice"] == "arthur"
    with pytest.raises(expression_trial.TrialError):
        expression_trial.voice_for(slug)


def test_two_admins_trying_at_once_each_hear_their_own(bank, take):
    other = reference_takes.tidy(wav(speech(swing=3)))[0]

    async def one(audio):
        with voice_bank.trying(audio, YES) as slug:
            await asyncio.sleep(0.01)
            return voice_bank._tried(slug)[0]

    async def both():
        return await asyncio.gather(one(take), one(other))

    assert asyncio.run(both()) == [take, other]


# --- the page --------------------------------------------------------------------

def test_only_an_admin_may_check_or_hear_a_take(bank, take, monkeypatch):
    client = TestClient(appmod.app)
    body = {"audio": base64.b64encode(take).decode()}
    assert client.post("/api/admin/voice/recording", json=body).status_code == 404
    monkeypatch.setattr(appmod, "_require_admin", lambda request: None)
    made = client.post("/api/admin/voice/recording", json=body).json()
    assert made["listen_for"] == [] and base64.b64decode(made["audio"])[:4] == b"RIFF"
    assert client.post("/api/admin/voice/recording", json={"audio": "bm8="}).status_code == 400

    said = []

    async def say(text, voice, generation, ask=None):
        said.append((voice, voice_bank._tried(voice) is not None))
        return (speech(4) * 32767).astype("<i2").tobytes(), RATE

    monkeypatch.setattr(expression_trial, "_say", say)
    hear = {"passage": "race", "wording": "voiced", **body}
    refused = client.post("/api/admin/voice/expression", json=hear)
    assert refused.status_code == 400 and "consent" in refused.text and not said
    heard = client.post("/api/admin/voice/expression", json=dict(hear, rights=YES)).json()
    assert heard["audio"].startswith("data:audio/wav") and "arc" in heard["numbers"]
    assert said and all(v.startswith("trying-") and tried for v, tried in said)
    assert bank.voices() == []


def test_the_page_and_the_brief_carry_the_script_word_for_word():
    for name in ("admin_ui/tracker.html", "docs/REFERENCE_VOICE.md"):
        assert reference_takes.SCRIPT in " ".join(
            (ROOT / name).read_text(encoding="utf-8").replace("\n> ", " ").split())
