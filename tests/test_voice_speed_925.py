"""§925 (episode quality plan, P2.5): a bank voice's own playback speed,
built and off until the owner has heard it."""
import types

import numpy as np
import pytest
from fastapi.testclient import TestClient

import app as appmod
import episode_length
import pace_level
import pipeline

RATE = 24000
ADMIN = {"X-Admin-Token": "secret"}
PROPOSED = {"ellie-scottish": 1.22, "sinco-aussie": 0.87}


def tone(seconds=2.0, hz=220.0):
    t = np.arange(int(RATE * seconds)) / RATE
    return (np.sin(2 * np.pi * hz * t) * 12000).astype("<i2").tobytes()


def pitch(pcm):
    x = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    spectrum = np.abs(np.fft.rfft(x))
    return np.fft.rfftfreq(len(x), 1 / RATE)[int(np.argmax(spectrum))]


def cfg(live):
    base = dict(episode_length.config())
    base["voice_speed"] = live
    base["voice_speed_proposed"] = PROPOSED
    return base


def test_it_ships_the_slower_voices_quicker_and_sinco_as_voiced():
    """§973: ellie at 1.22 is on, sinco at 0.87 did not sound good and stays
    as voiced. §985: the other three at 1.12, the clip the owner chose."""
    shipped = episode_length.config()
    assert shipped["voice_speed"] == {"ellie-scottish": 1.22, "tom-south-african": 1.12,
                                      "filip-english": 1.12, "arthur-english": 1.12}
    assert shipped["voice_speed_proposed"] == shipped["voice_speed"]
    assert episode_length.voice_speed("ellie-scottish") == 1.22
    assert episode_length.voice_speed("remote:ellie-scottish") == 1.22
    assert episode_length.voice_speed("sinco-aussie") == 1.0
    assert episode_length.voice_speed("sinco-aussie", proposed=True) == 1.0


def test_voice_ids_and_unlisted_voices():
    c = cfg(PROPOSED)
    assert episode_length.voice_speed("remote:ellie-scottish", c) == 1.22
    assert episode_length.voice_speed("Sinco-Aussie", c) == 0.87
    assert episode_length.voice_speed("arthur-english", c) == 1.0
    assert episode_length.voice_speed("", c) == 1.0


def test_a_chunk_for_ellie_is_shorter_at_the_same_pitch():
    pcm = tone()
    leveller = pace_level.PaceLeveller(enabled=False)
    out = leveller.level(pcm, RATE, "words " * 20, 1.22)
    assert len(out) / len(pcm) == pytest.approx(1 / 1.22, rel=0.03)
    assert pitch(out) == pytest.approx(pitch(pcm), rel=0.02)


def test_an_unlisted_voice_is_byte_for_byte_unchanged():
    pcm = tone()
    leveller = pace_level.PaceLeveller(enabled=False)
    assert leveller.level(pcm, RATE, "words " * 20, 1.0) == pcm


def test_levelling_and_voice_speed_make_one_stretch(monkeypatch):
    calls = []
    monkeypatch.setattr(pace_level, "stretch",
                        lambda pcm, rate, speed: calls.append(speed) or pcm)
    monkeypatch.setattr(pace_level, "rate", lambda pcm, rate, text: 10.0)
    leveller = pace_level.PaceLeveller(enabled=True, most=0.15, deadband=0.0)
    leveller.rates = [11.0, 11.0]            # this chunk is slow: level 1.1
    leveller.level(b"\0\0" * 10, RATE, "x", 1.22)
    assert calls == [pytest.approx(1.342)]   # 1.1 x 1.22, one pass, inside the range
    calls.clear()
    leveller = pace_level.PaceLeveller(enabled=True, most=0.15, deadband=0.0)
    leveller.rates = [8.0, 8.0]              # this chunk is fast: level 0.85
    leveller.level(b"\0\0" * 10, RATE, "x", 0.87)
    assert calls == [pytest.approx(0.75)]    # 0.85 x 0.87 = 0.74, clamped


def test_the_pipeline_asks_for_the_speaking_voice(monkeypatch):
    on, off = cfg(PROPOSED), cfg({})        # built before config is patched
    monkeypatch.setattr(episode_length, "config", lambda: on)
    host = types.SimpleNamespace(voice="")
    stats = types.SimpleNamespace(voice="remote:ellie-scottish")
    assert pipeline.PodcastPipeline._voice_speed(host, stats) == 1.22
    monkeypatch.setattr(episode_length, "config", lambda: off)
    assert pipeline.PodcastPipeline._voice_speed(host, stats) == 1.0


def test_admin_lists_the_proposed_speeds(monkeypatch):
    proposed = cfg({})                       # built before config is patched
    proposed["voice_speed_proposed"] = PROPOSED
    monkeypatch.setattr(episode_length, "config", lambda: proposed)
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "secret")
    client = TestClient(appmod.app)
    assert client.get("/api/admin/voice/speed").status_code == 404
    got = client.get("/api/admin/voice/speed", headers=ADMIN).json()
    assert {v["voice"]: (v["proposed"], v["live"]) for v in got["voices"]} == {
        "ellie-scottish": (1.22, 1.0), "sinco-aussie": (0.87, 1.0)}
    assert "Jalen Hurts" in got["sentences"]
