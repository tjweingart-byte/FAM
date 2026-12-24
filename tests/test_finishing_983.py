"""§983, Packet 8: every episode finished to one loudness, off until heard."""
from __future__ import annotations

import asyncio
import dataclasses

import numpy as np
import pytest

import audio_codec
import config
import expression_trial
import finishing
import pipeline as P
from tests.test_voice_seams_976 import RATE, Voice, samples, speak


def voice(seconds=6.0, loud=.3, hz=130.0, seed=1):
    """Speech-like: harmonics, syllables, a pause a sentence, and rumble."""
    t = np.arange(int(seconds * RATE)) / RATE
    x = sum(np.sin(2 * np.pi * hz * k * t + k) / k for k in range(1, 20))
    x *= (.55 + .45 * np.sin(2 * np.pi * 4 * t)) * (t % 3 < 2.6)
    x += .05 * np.sin(2 * np.pi * 30 * t) + np.random.default_rng(seed).normal(0, 1e-3, len(t))
    return (x / np.abs(x).max() * loud * 32767).astype("<i2").tobytes()


def lufs(pcm):
    return finishing.loudness(finishing.blocks(samples(pcm), RATE))


def ffmpeg(pcm):
    """(LUFS, true peak dB) from ffmpeg's own meter."""
    av = pytest.importorskip("av")
    graph = av.filter.Graph()
    source = graph.add_abuffer(sample_rate=RATE, format="s16", layout="mono", time_base=f"1/{RATE}")
    meter, sink = graph.add("ebur128", "peak=true:metadata=1"), graph.add("abuffersink")
    source.link_to(meter), meter.link_to(sink), graph.configure()
    x, seen = np.frombuffer(pcm, "<i2"), {}
    for i in range(0, len(x), 2400):
        frame = av.AudioFrame.from_ndarray(x[None, i: i + 2400].copy(), format="s16", layout="mono")
        frame.sample_rate, frame.pts = RATE, i
        graph.push(frame)
        while True:
            try:
                seen = dict(graph.pull().metadata) or seen
            except (av.error.BlockingIOError, av.error.EOFError):
                break
    return float(seen["lavfi.r128.I"]), 20 * np.log10(float(seen["lavfi.r128.true_peak"]))


def test_the_meter_agrees_with_ffmpegs():
    for pcm in (voice(12), voice(8, .05, 210)):
        said, peak = ffmpeg(pcm)
        assert lufs(pcm) == pytest.approx(said, abs=.15)
        assert finishing.peak_db(samples(pcm)) == pytest.approx(peak, abs=.3)


@pytest.mark.parametrize("louds", [(.1, .1, .1), (.9, .9, .9), (.2, .5, .3, .4, .25)])
def test_an_episode_streamed_clip_by_clip_lands_on_the_target(louds):
    episode = finishing.Finish()
    clips = [voice(4 + n, loud, 120 + 20 * n, n) for n, loud in enumerate(louds)]
    out = [episode.clip(c, RATE) for c in clips]
    assert [len(o) for o in out] == [len(c) for c in clips]        # captions stay true
    whole = b"".join(out)
    assert lufs(whole) == pytest.approx(-16, abs=1)                 # the plan's 1 dB
    assert finishing.peak_db(samples(whole)) <= -1.9
    assert lufs(out[0]) == pytest.approx(-16, abs=.7)               # from the first word


def test_rumble_goes_warmth_comes_and_the_rest_is_left():
    def band(pcm, low, high):
        power, hz = np.abs(np.fft.rfft(samples(pcm))) ** 2, np.fft.rfftfreq(len(pcm) // 2, 1 / RATE)
        return 10 * np.log10(power[(hz >= low) & (hz < high)].sum())

    pcm = voice(6)
    made = {w: finishing.Finish(warmth=w).clip(pcm, RATE) for w in (0.0, 2.5)}
    change = lambda out, *b: (band(out, *b) - band(out, 1000, 4000)) - (band(pcm, *b) - band(pcm, 1000, 4000))  # noqa: E731
    assert change(made[0.0], 20, 40) < -8
    assert 1.0 < change(made[2.5], 100, 180) - change(made[0.0], 100, 180) < 2.6
    assert abs(change(made[0.0], 400, 900)) < .5


def test_what_cannot_be_finished_plays_as_it_came(monkeypatch):
    quiet = bytes(2 * RATE)
    assert finishing.Finish().clip(b"", RATE) == b""
    assert finishing.Finish().clip(quiet, RATE) == quiet
    assert len(finishing.Finish().clip(voice(.05), RATE)) == len(voice(.05))
    monkeypatch.setattr(finishing, "_filtered", lambda *a: 1 / 0)
    assert finishing.Finish().clip(voice(1), RATE) == voice(1)


def test_on_by_default_and_0_is_the_way_back(monkeypatch):
    now = config.Settings()
    assert (now.voice_finish, now.finish_lufs, now.audio_opus_mode) == (True, -16.0, "clear")
    assert now.finish_warmth_db == 0
    plain, before = speak(monkeypatch, voice_finish=False)
    monkeypatch.setattr(finishing, "Finish", lambda: pytest.fail("finished while off"))
    assert speak(monkeypatch, voice_finish=False)[0] == plain and before.finish is None


@pytest.mark.parametrize("seams_on", [False, True])
def test_a_real_episode_is_finished_and_its_captions_do_not_move(monkeypatch, seams_on):
    plain, before = speak(monkeypatch, on=seams_on, voice_finish=False)
    done, stats = speak(monkeypatch, on=seams_on, voice_finish=True)
    assert len(done) == len(plain) and stats.starts == before.starts
    assert abs(lufs(done) + 16) < 1


def test_the_placeholder_tone_is_left_alone(monkeypatch):
    class Tone(Voice):
        levels_pace = False
    assert speak(monkeypatch, engine=Tone(), voice_finish=True)[0] == speak(monkeypatch, engine=Tone())[0]


# --- how it is packed ------------------------------------------------------------

def test_clear_is_a_setting_and_every_player_can_read_it(monkeypatch):
    pytest.importorskip("av")
    pcm = voice(3)
    sizes = {}
    for mode in ("voip", "clear"):
        monkeypatch.setattr(audio_codec, "settings",
                            dataclasses.replace(audio_codec.settings, audio_opus_mode=mode))
        codec, packed = audio_codec.encode(pcm, RATE)
        assert audio_codec.describe()["opus_mode"] == mode
        back = audio_codec.decode(codec, packed, RATE, len(pcm) // 2)
        assert len(back) == len(pcm)
        # In step with the original, so a caption lands on its word.
        a, b = samples(pcm), samples(back)
        lag = max(range(-300, 301), key=lambda d: float(np.dot(a[1000:40000], b[1000 + d: 40000 + d])))
        assert abs(lag) <= 2
        live = audio_codec.OpusStream(RATE)
        assert live.feed(pcm) and audio_codec.stored_packets(packed, len(pcm) // 2, RATE)[0] == live.preskip
        sizes[mode] = len(packed)
    assert sizes["clear"] < 1.4 * sizes["voip"]


# --- /admin's before and after ------------------------------------------------------

def test_the_trial_plays_one_reading_five_ways(monkeypatch):
    async def say(text, voice_, generation, ask=None):
        return voice(4), RATE

    monkeypatch.setattr(expression_trial, "_say", say)
    monkeypatch.setattr(expression_trial, "voice_for", lambda v="": v)

    def hear(finish):
        return asyncio.run(expression_trial.take(passage="race", wording="voiced", finish=finish))

    made = {f: hear(f) for f in expression_trial.FINISHES}
    assert len({m["seconds"] for m in made.values()}) == 1
    assert len({m["audio"] for m in made.values()}) == 5
    assert made["finished"]["lufs"] == pytest.approx(-16, abs=1)
    assert made["louder"]["lufs"] == pytest.approx(-14, abs=1)
    with pytest.raises(expression_trial.TrialError):
        hear("shiny")
    page = open("admin_ui/tracker.html", encoding="utf-8").read()
    assert all(f'["{f}", "' in page for f in expression_trial.FINISHES)
