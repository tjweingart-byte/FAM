"""§978, Packet 4: a take that does not sound like its episode is read again."""
from __future__ import annotations

import asyncio
import dataclasses
import time

import numpy as np
import pytest

import pipeline as P
import take_gate
import tts
from audio_utils import PaceController, pcm_duration
from pipeline import GenerationStats

RATE = 24000
TEXT = "The river carried the boats down past the old mill and the crowd cheered again."


def tone(hz: float, seconds: float = 4.0) -> np.ndarray:
    """Speech enough for the measuring: a buzzy tone, on for .3 s, off for .05."""
    t = np.arange(int(seconds * RATE)) / RATE
    x = sum(np.sin(2 * np.pi * hz * k * t) / k for k in (1, 2, 3)) * .2
    return (x * ((t % .35) < .3)).astype(np.float32)


def pcm(x: np.ndarray) -> bytes:
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()


def judged(*hz, gate=None, **kw):
    gate = gate or take_gate.Gate()
    for h in hz:
        last = gate.judge(pcm(tone(h)), RATE, TEXT, **kw)
        gate.accept(last)
    return last


# --- one take ----------------------------------------------------------------

def test_the_first_take_has_nothing_to_differ_from():
    assert judged(120).faults == {}


def test_a_take_at_another_pitch_fails_and_one_near_it_does_not():
    assert judged(120, 128).faults == {}
    assert judged(120, 122, 145).faults["pitch"] == pytest.approx(3.1, abs=.3)


def test_pace_fails_only_past_what_levelling_brings_back():
    slow, usual = pcm(tone(120, 5.0)), pcm(tone(120, 4.2))
    for levelled, fails in ((0.0, True), (0.15, False)):
        gate = take_gate.Gate(levelled=levelled)
        gate.accept(gate.judge(usual, RATE, TEXT))
        assert ("pace" in gate.judge(slow, RATE, TEXT).faults) is fails


def test_a_short_take_is_not_judged_on_pitch_or_pace_nor_counted():
    gate = take_gate.Gate()
    gate.accept(gate.judge(pcm(tone(200, 1.2)), RATE, "Not yet."))
    assert not gate.pitches and not gate.paces
    gate.accept(gate.judge(pcm(tone(120)), RATE, TEXT))
    assert gate.judge(pcm(tone(200, 1.2)), RATE, "Not yet.").faults == {}


def test_a_stray_sound_after_the_speech_is_junk():
    x = np.concatenate((tone(120), np.zeros(int(.6 * RATE), np.float32), tone(120, .2)))
    assert judged(120).faults == {}
    assert take_gate.Gate().judge(pcm(x), RATE, TEXT).faults["junk"] == ["end"]


def test_a_brief_last_or_first_sentence_is_not_junk():
    """"It did, twice." - found on review: a good take would be read three times."""
    brief, gap = tone(120, .25), np.zeros(int(.5 * RATE), np.float32)
    ends, opens = np.concatenate((tone(120), gap, brief)), np.concatenate((brief, gap, tone(120)))
    assert take_gate.junk(ends, RATE, TEXT + " Twice.") == []
    assert take_gate.junk(opens, RATE, "No. " + TEXT) == []
    assert take_gate.junk(opens, RATE, TEXT + " Twice.") == ["start"]


def test_the_voice_is_not_downloaded_again_for_the_recogniser():
    """Its step in the image comes after the weights', which stays as it was."""
    docker = open("Dockerfile.voice").read()
    assert docker.index("ARG VOICE_TRANSCRIBER") > docker.index("weights.py --bake /opt/hf")
    assert "VOICE_TRANSCRIBER" not in open("voice_worker/weights.py").read()


def test_a_suspected_pop_is_counted_and_fails_nothing(monkeypatch):
    monkeypatch.setattr(take_gate, "take", lambda x, rate, text: {"speech_seconds": 3, "pops": [.4, 1.2]})
    gate = take_gate.Gate()
    one = gate.judge(pcm(tone(120)), RATE, TEXT)
    gate.accept(one)
    assert one.faults == {} and gate.summary()["pops"] == 2


def test_silence_and_nothing_are_judged_without_raising():
    for nothing in (b"\0\0" * RATE, b"\0\0" * 10):
        take_gate.Gate().judge(nothing, RATE, TEXT)


# --- the words ---------------------------------------------------------------

@pytest.mark.parametrize("text,heard,wrong", [
    ("The bank filed for bankruptcy in 2008.", "the bank filed for bankruptcy in 2008", {}),
    ("The bank filed for bankruptcy in 2008.", "The bank filed for bankruptcy in two thousand eight.", {}),
    ("The bank filed for bankruptcy.", "The bank filed.", {"missing": ["for bankruptcy"]}),
    ("The bank filed for bankruptcy.", "The bank filed the bank filed for bankruptcy.",
     {"repeated": ["the bank filed"]}),
    ("The bank filed for bankruptcy.", "The bank filed for elephants.",
     {"swapped": [["bankruptcy", "elephants"]]}),
    ("Two and a half seconds clear.", "2.5 seconds clear.", {}),
    # A name the recogniser spells its own way, a joined word, a small word.
    ("They beat Sagapolutele in the final.", "They beat Sega Paul Lutely in the final.", {}),
    ("It was a layup at the buzzer.", "It was a lay up at the buzzer.", {}),
    ("It is on the table.", "It's on table.", {}),
])
def test_what_counts_as_wrong_words(text, heard, wrong):
    assert take_gate.word_faults(text, heard) == wrong


def test_wrong_words_weigh_more_than_any_difference_in_tone():
    words = take_gate.Judged(faults={"words": {"missing": ["bank"]}})
    tone_ = take_gate.Judged(faults={"pitch": 4.0, "pace": .4, "junk": ["end"]})
    assert tone_.cost < words.cost


# --- an episode --------------------------------------------------------------

class Voice:
    name, sample_rate, keeps_audio, levels_pace, takes_ask = "test", RATE, True, False, True

    def __init__(self, pitches, transcripts=(), old=False, slow=0.0):
        self.pitches, self.transcripts = list(pitches), list(transcripts)
        self.old, self.slow, self.asks = old, slow, []

    async def synth(self, text, wpm, voice=None, ask=None, **kw):
        self.asks.append(dict(ask) if ask else ask)
        if self.slow:
            await asyncio.sleep(self.slow)
        if ask and not self.old:
            if ask.get("seed") is not None:
                ask["seed_used"] = ask["seed"]
            if self.transcripts:
                ask["transcript"] = self.transcripts.pop(0)
        hz = self.pitches.pop(0)
        if isinstance(hz, Exception):
            raise hz
        return pcm(tone(hz))


def speak(monkeypatch, voice, ahead=True, sentences=4, played=0.0, **more) -> tuple:
    monkeypatch.setattr(P, "settings", dataclasses.replace(
        P.settings, **{"voice_gate": "ahead", **more}))
    noted = []
    monkeypatch.setattr(P.pipeline_errors, "record", lambda *a, **k: noted.append(a))

    async def quiet(*a, **k):
        return None

    monkeypatch.setattr(P.voice_schedule, "wait_for_quiet", quiet)

    async def episode():
        pipe = P.PodcastPipeline(engine=voice, cache=None)
        pipe.ahead = ahead
        monkeypatch.setattr(pipe, "_ahead_wait", quiet)
        stats, pace = GenerationStats(), PaceController(
            target_seconds=300, total_words=60, sample_rate=RATE)
        stats.episode_key = "k1"
        out = []
        for n in range(sentences):
            if n and played:
                stats.started_at = time.perf_counter() - stats.first_audio_at - played
            async for piece in pipe._speak_one(TEXT, pace, stats):
                out.append(piece)
        return out, stats

    out, stats = asyncio.run(asyncio.wait_for(episode(), 30))
    return out, stats, noted


def test_off_the_voice_is_asked_exactly_as_before(monkeypatch):
    voice = Voice([120, 200, 120, 200])
    _, stats, _ = speak(monkeypatch, voice, voice_gate="off")
    assert voice.asks == [None] * 4 and stats.gate is None
    assert all(set(s) == {"at", "sentences", "text"} for s in stats.sent)


def test_a_take_that_does_not_match_is_read_again_and_the_better_kept(monkeypatch):
    voice = Voice([120, 122, 170, 121, 119])
    out, stats, noted = speak(monkeypatch, voice)
    assert stats.gate.summary() == {
        "takes": 4, "failed": 1, "retakes": 1, "kept_failing": 0, "unheard": 4, "pops": 0,
        "retake_seconds": 4.0, "kinds": {"pitch": 1}}
    assert pcm(tone(121)) in out and pcm(tone(170)) not in out and not noted
    assert stats.sent[2]["gate"]["tries"] == 1 and stats.sent[2]["seed"]
    assert "gate" not in stats.sent[3]
    # The card made the discarded take too, so the ledger is charged for it.
    assert stats.voiced_seconds - stats.audio_seconds == pytest.approx(4.0)


def test_twice_at_most_then_the_nearest_is_used_and_the_episode_flagged_once(monkeypatch):
    voice = Voice([120, 170, 150, 160, 180, 190, 200])
    out, stats, noted = speak(monkeypatch, voice, sentences=3)
    assert stats.gate.retakes == 4 and stats.gate.kept_failing == 2
    assert pcm(tone(150)) in out and len(noted) == 1
    seeds = [a["seed"] for a in voice.asks if a["seed"] is not None]
    assert len(set(seeds[:2])) == 2                 # each retake is another draw


def test_no_retake_ever_costs_a_listener_silence(monkeypatch):
    # The first take, and one whose listener has nothing in hand, stand.
    voice = Voice([120, 170, 170])
    _, stats, _ = speak(monkeypatch, voice, ahead=False, sentences=3, played=30.0, voice_gate="all")
    assert stats.gate.failed == 1 and stats.gate.retakes == 0
    # With minutes in hand the same take is read again.
    voice = Voice([120, 120, 170, 121])
    _, stats, _ = speak(monkeypatch, voice, ahead=False, sentences=3, voice_gate="all")
    assert stats.gate.retakes == 1


def test_ahead_means_no_listener_is_there(monkeypatch):
    voice = Voice([120, 170, 170])
    _, stats, _ = speak(monkeypatch, voice, ahead=False, sentences=3)
    assert stats.gate is None and voice.asks == [None] * 3


def test_a_sentence_the_voice_skipped_is_read_again(monkeypatch):
    voice = Voice([120, 120, 120], [TEXT, TEXT.split("mill")[0], TEXT])
    _, stats, _ = speak(monkeypatch, voice, sentences=2)
    assert stats.gate.kinds == {"words": 1} and stats.gate.retakes == 1
    assert stats.gate.kept_failing == stats.gate.unheard == 0


def test_a_worker_from_before_the_seed_is_asked_once(monkeypatch):
    voice = Voice([120, 170, 170, 170, 170], old=True)
    _, stats, _ = speak(monkeypatch, voice)
    assert len(voice.asks) == 5 and stats.gate.stuck


def test_a_retake_that_fails_leaves_the_take_there_is(monkeypatch):
    # The last: after two takes that disagree, matching either is a match.
    voice = Voice([120, 170, RuntimeError("gone"), 120, 120])
    out, stats, _ = speak(monkeypatch, voice)
    assert pcm(tone(170)) in out and stats.sentences == 4


def test_one_seed_for_the_whole_episode_and_the_same_one_next_time(monkeypatch):
    seeds = []
    for _ in range(2):
        voice = Voice([120] * 3)
        _, stats, _ = speak(monkeypatch, voice, ahead=False, sentences=3, voice_gate="off",
                            voice_seed="episode")
        assert len({a["seed"] for a in voice.asks}) == 1
        assert [s["seed"] for s in stats.sent] == [stats.seed] * 3
        seeds.append(stats.seed)
    assert seeds[0] == seeds[1]


# --- the wire ----------------------------------------------------------------

def test_the_worker_reads_from_the_seed_and_says_so(monkeypatch):
    from voice_worker import synth as worker

    asked = []

    class Engine:
        sample_rate = RATE

        async def synth(self, text, wpm=0.0, voice=None, **kw):
            asked.append(kw)
            return pcm(tone(120, .5))

    monkeypatch.setattr(worker, "ChatterboxEngine", Engine)
    monkeypatch.setattr(worker, "preflight", lambda: (True, ""))
    monkeypatch.delenv("VOICE_TRANSCRIBER", raising=False)
    reply = asyncio.run(worker.synthesise({"text": "Hi.", "seed": 0, "transcribe": True}))
    assert asked[0]["ask"]["seed"] == reply["seed"] == 0
    assert "VOICE_TRANSCRIBER" in reply["transcript_error"] and "transcript" not in reply
    plain = asyncio.run(worker.synthesise({"text": "Hi."}))
    assert asked[1] == {} and "seed" not in plain and "transcript_error" not in plain
    with pytest.raises(worker.WorkerError):
        asyncio.run(worker.synthesise({"text": "Hi.", "seed": "abc"}))


def test_the_asked_seed_is_the_one_drawn_and_a_worker_retake_is_another(monkeypatch, tmp_path):
    from test_retake_652 import OPENING, _card, _seconds_for

    calls, _ = _card(monkeypatch, tmp_path, {0: _seconds_for(8, 2.0), 1: _seconds_for(8, 1.0)})
    ask = {"seed": 77}
    asyncio.run(tts.ChatterboxEngine().synth(OPENING, 150.0, ask=ask))
    assert ask["seed_used"] == 77 and calls.seeds[0] == 77 and calls.seeds[1] != 77


def test_the_app_sends_the_ask_and_reads_what_came_back(monkeypatch):
    import base64

    import remote_voice as R

    sent = []

    async def speak_(self, payload, config, endpoint):
        sent.append(payload)
        return {"audio": base64.b64encode(pcm(tone(120, .3))).decode(), "sample_rate": RATE,
                "format": "pcm_s16le", "seed": payload.get("seed"), "transcript": "Hello."}

    class Endpoint:
        url, rung, transport = "http://pod.example", "x", "http"

    async def endpoint(self, config):
        return Endpoint()

    monkeypatch.setattr(R.RemoteChatterboxEngine, "_speak", speak_)
    monkeypatch.setattr(R.RemoteChatterboxEngine, "_endpoint", endpoint)
    engine = R.RemoteChatterboxEngine()
    ask = {"seed": 0, "transcribe": True}
    asyncio.run(engine.synth("Hello.", 150.0, ask=ask))
    assert sent[0]["seed"] == 0 and sent[0]["transcribe"] is True
    assert ask["seed_used"] == 0 and ask["transcript"] == "Hello."
    asyncio.run(engine.synth("Hello.", 150.0))
    assert "seed" not in sent[1] and "transcribe" not in sent[1]


def test_everything_is_off_until_asked_for():
    from config import Settings

    s = Settings()
    assert (s.voice_gate, s.voice_seed, s.voice_gate_retakes) == ("off", "words", 2)


def test_the_card_can_ask_for_calmer_draws_and_no_wilder_ones(monkeypatch):
    import expression_trial as T

    asked = []

    async def say(text, voice, generation):
        asked.append(generation)
        return pcm(tone(120)), RATE

    monkeypatch.setattr(T, "_say", say)
    monkeypatch.setattr(T, "voice_for", lambda v="": "")
    made = asyncio.run(T.take("rates", temperature=.6))
    assert asked[0]["temperature"] == .6 and not made["today"]
    assert "temperature" not in asyncio.run(T.take("rates"))["generation"]
    with pytest.raises(T.TrialError, match="0.5 to 0.8"):
        asyncio.run(T.take("rates", temperature=1.2))


def test_a_take_is_written_down_with_silence_round_it(monkeypatch):
    from voice_worker import transcribe

    given = []
    monkeypatch.setitem(transcribe._LOADED, "asr",
                        lambda audio, **kw: given.append(audio) or {"text": " Hello. "})
    assert transcribe.write_down(pcm(tone(120, 1.0)), RATE) == "Hello."
    raw = given[0]["raw"]
    assert len(raw) == pytest.approx(1.8 * transcribe.RATE, abs=20)
    assert not raw[:6000].any() and raw[7000:9000].any()
