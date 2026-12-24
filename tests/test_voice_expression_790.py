"""§790: how much feeling the voice has - a listening trial that changes nothing.

The owner (12.6): "a lot of the time it sounds pretty monotone and there's
not enough excitement in the voices". Chatterbox reads every sentence at its
neutral exaggeration, and nothing let anybody hear it any other way. These
pin the trial, none of which needs a GPU:

* an episode is still spoken with `CHATTERBOX_GENERATION`, to the number;
* a trial may change exaggeration and cfg_weight, inside bounds, and nothing
  else - refused, never clamped;
* the worker echoes the settings it used, so one built before the trial is
  said to be, rather than played as four identical takes with four labels;
* a take is cut, respelled and levelled as an episode is, and kept nowhere;
* the "as written" passages are the house examples, word for word.
"""
from __future__ import annotations

import asyncio
import base64
import pathlib
import sys
import types

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import expression_trial  # noqa: E402
import tts  # noqa: E402
import voice_bank  # noqa: E402
import voice_check  # noqa: E402
from tests.test_voice_drift_176 import _fake_card  # noqa: E402
from tts import ChatterboxEngine  # noqa: E402

PCM = b"\x01\x00" * 2400


def run(coro):
    return asyncio.run(coro)


@pytest.fixture()
def bank(tmp_path):
    held = voice_bank.VoiceBank(str(tmp_path / "voice_bank.db"))
    voice_bank.reset(held)
    yield held
    voice_bank.reset(None)


# --- the settings ------------------------------------------------------------

def test_todays_settings_are_the_ones_the_owner_adopted():
    # §812, the owner 12.8: every voice at "Lively", 0.75 / 0.3; §854, 12.10:
    # eased to 0.7 / 0.35, "a little too excited".
    assert tts.CHATTERBOX_GENERATION == {
        "exaggeration": 0.7, "cfg_weight": 0.35, "temperature": 0.8,
        "repetition_penalty": 1.2, "min_p": 0.05, "top_p": 1.0}
    assert tts.generation_with(None) == tts.CHATTERBOX_GENERATION
    assert tts.generation_with(None) is not tts.CHATTERBOX_GENERATION


def test_a_trial_changes_two_numbers_and_only_inside_bounds():
    made = tts.generation_with({"exaggeration": 0.75, "cfg_weight": 0.3})
    assert made == dict(tts.CHATTERBOX_GENERATION, exaggeration=0.75, cfg_weight=0.3)
    for bad in ({"temperature": 1.0}, {"exaggeration": 3}, {"exaggeration": 0.1},
                {"cfg_weight": -0.1}, {"cfg_weight": "0.3"}, {"exaggeration": True},
                ["exaggeration"]):
        with pytest.raises(ValueError):
            tts.generation_with(bad)
    # Every step the page offers is one the engine takes.
    rows = expression_trial.settings()
    # Today's is 0.7 / 0.35 since §854, a little under "Lively", so Lively is
    # drawn again beside it; the old neutral stays to be heard too.
    assert rows[0]["today"] and [r["id"] for r in rows] == [
        "today", "neutral", "gentle", "warmer", "lively", "most"]
    assert rows[0]["exaggeration"] == tts.CHATTERBOX_GENERATION["exaggeration"]
    for row in rows:
        tts.generation_with({k: row[k] for k in ("exaggeration", "cfg_weight")})
    # More feeling each step, never more cfg: exaggeration speeds a reading up.
    steps = expression_trial.STEPS
    assert [s[2] for s in steps] == sorted(s[2] for s in steps)
    assert [s[3] for s in steps] == sorted((s[3] for s in steps), reverse=True)


def test_the_engine_speaks_a_trial_with_its_settings_and_an_episode_with_todays(
        monkeypatch, tmp_path):
    calls, reference = _fake_card(monkeypatch, tmp_path)
    monkeypatch.setattr(ChatterboxEngine, "reference_for",
                        classmethod(lambda cls, voice, sha="": reference))
    monkeypatch.setattr(ChatterboxEngine, "_gate", None)
    run(ChatterboxEngine().synth("The same words.", 0.0,
                                 generation={"exaggeration": 0.9, "cfg_weight": 0.3}))
    run(ChatterboxEngine().synth("The same words.", 0.0))

    trial, episode = calls.generated
    assert trial[2] == dict(tts.CHATTERBOX_GENERATION, exaggeration=0.9, cfg_weight=0.3)
    assert episode[2] == tts.CHATTERBOX_GENERATION
    # The recording is prepared once per exaggeration, so neither call's
    # conditionals are the other's edited in place.
    assert calls.prepared == [(str(reference), 0.9),
                              (str(reference), tts.CHATTERBOX_GENERATION["exaggeration"])]
    # The same seed: the two takes differ by their settings alone.
    assert calls.seeds[0] == calls.seeds[1]
    with pytest.raises(ValueError):
        run(ChatterboxEngine().synth("x.", 0.0, generation={"temperature": 2}))


# --- the worker --------------------------------------------------------------

class StubEngine:
    asked: list = []
    sample_rate = 24000

    def reference_sha256(self, reference=None):
        return ""

    async def synth(self, text, wpm=0.0, voice=None, **extra):
        StubEngine.asked.append(extra)
        return PCM


@pytest.fixture()
def worker(monkeypatch):
    from voice_worker import synth as module

    StubEngine.asked = []
    monkeypatch.setattr(module, "preflight", lambda: (True, "stub"))
    monkeypatch.setattr(module, "ChatterboxEngine", StubEngine)
    return module


def test_the_worker_uses_a_trials_settings_and_says_so(worker):
    asked = {"exaggeration": 0.75, "cfg_weight": 0.3}
    reply = run(worker.synthesise({"text": "Hello.", "generation": asked}))
    assert StubEngine.asked == [{"generation": asked}]
    assert reply["generation"] == asked and reply["audio"]


def test_an_episodes_chunk_carries_no_settings_either_way(worker):
    reply = run(worker.synthesise({"text": "Hello."}))
    assert StubEngine.asked == [{}] and "generation" not in reply


def test_the_worker_refuses_settings_out_of_bounds(worker):
    for bad in ({"exaggeration": 9}, {"temperature": 0.2}):
        with pytest.raises(worker.WorkerError, match="generation"):
            run(worker.synthesise({"text": "Hello.", "generation": bad}))
    assert StubEngine.asked == []


# --- the app's side of the wire ----------------------------------------------

def _remote(monkeypatch, replies):
    import remote_voice
    from remote_voice import RemoteChatterboxEngine

    sent = []

    async def endpoint(self, config):
        return types.SimpleNamespace(url="https://pod.example", transport="http",
                                     token="")

    async def speak(self, payload, config, endpoint):
        sent.append(payload)
        return replies.pop(0)

    monkeypatch.setattr(RemoteChatterboxEngine, "_endpoint", endpoint)
    monkeypatch.setattr(RemoteChatterboxEngine, "_speak", speak)
    return remote_voice, RemoteChatterboxEngine(), sent


def _audio(**more):
    return dict({"audio": base64.b64encode(PCM).decode(), "sample_rate": 24000,
                 "format": "pcm_s16le"}, **more)


def test_the_remote_engine_sends_a_trials_settings(monkeypatch, bank):
    asked = {"exaggeration": 0.65, "cfg_weight": 0.4}
    _, engine, sent = _remote(monkeypatch, [_audio(generation=asked)])
    assert run(engine.trial("Hello.", None, asked)) == PCM
    assert sent[0]["generation"] == asked and sent[0]["text"] == "Hello."


def test_a_worker_built_before_the_trial_is_said_to_be(monkeypatch, bank):
    """It ignores the field and speaks today's settings: four identical takes
    under four labels would be worse than no trial."""
    remote_voice, engine, _ = _remote(monkeypatch, [_audio()])
    with pytest.raises(remote_voice.RemoteVoiceError, match="before the listening trial"):
        run(engine.trial("Hello.", None, {"exaggeration": 0.9}))


def test_a_workers_refusal_reaches_the_admin_in_its_own_words(monkeypatch, bank):
    remote_voice, engine, _ = _remote(
        monkeypatch, [{"error": "generation: exaggeration must be a number from 0.25 to 1.5"}])
    with pytest.raises(remote_voice.RemoteVoiceError, match="0.25 to 1.5"):
        run(engine.trial("Hello.", None, {"exaggeration": 0.9}))


# --- the trial ---------------------------------------------------------------

def test_the_written_passages_are_the_house_examples_word_for_word():
    for passage in expression_trial.PASSAGES:
        example = (ROOT / "examples" / f"{passage['example']}.txt").read_text()
        for paragraph in passage["written"].split("\n\n"):
            assert paragraph in example, (passage["id"], paragraph[:40])


def test_the_voiced_passages_are_shorter_sentences_and_carry_a_question():
    """What the rewrite is for: no sentence long enough to flatten, the dash
    and the colon gone (both reach the voice as commas), and across the three
    a question in the middle, never at the end."""
    from script_generator import split_sentences

    longest = lambda text: max(len(s.split()) for s in split_sentences(text))  # noqa: E731
    asked = 0
    for passage in expression_trial.PASSAGES:
        written, voiced = passage["written"], passage["voiced"]
        assert longest(voiced) < longest(written), passage["id"]
        assert longest(voiced) <= 30, passage["id"]
        assert " - " not in voiced and ":" not in voiced and "—" not in voiced
        assert not voiced.rstrip().endswith("?")
        asked += voiced.count("?")
    assert asked >= 2


def test_a_take_is_cut_and_spelled_as_an_episode_is(bank):
    said = expression_trial.chunks(expression_trial.text_for("race", "written"))
    # The opening sentence alone, then speech-sized chunks.
    assert said[0].startswith("Max Verstappen won") and said[0].endswith("first lap.")
    assert len(said) >= 3 and all(len(c.split()) <= 60 for c in said)
    # `speakable`: the dash is a comma by the time the voice has it.
    assert " - " not in " ".join(said) and "Hamilton, from pole" in said[0]
    assert expression_trial.chunks("It cost $5 in 1998.") == [
        "It cost five dollars in nineteen ninety-eight."]


def test_what_may_be_asked_for(bank):
    with pytest.raises(expression_trial.TrialError, match="passages"):
        expression_trial.text_for("nothing")
    with pytest.raises(expression_trial.TrialError, match="wording"):
        expression_trial.text_for("race", "shouted")
    with pytest.raises(expression_trial.TrialError, match="characters"):
        expression_trial.text_for(text="word " * 400)
    assert expression_trial.text_for("race", "written", " My own. ") == "My own."
    with pytest.raises(expression_trial.TrialError, match="settings"):
        expression_trial.generation_for("loudest")
    with pytest.raises(expression_trial.TrialError, match="0.25 to 1.5"):
        expression_trial.generation_for(exaggeration=4)
    assert expression_trial.generation_for("lively") == {"exaggeration": 0.75, "cfg_weight": 0.3}
    # One number given: the other stays today's.
    assert expression_trial.generation_for(exaggeration=0.8) == {
        "exaggeration": 0.8, "cfg_weight": tts.CHATTERBOX_GENERATION["cfg_weight"]}
    with pytest.raises(expression_trial.TrialError, match="bank"):
        expression_trial.voice_for("nobody")
    assert expression_trial.voice_for("") == ""          # an empty bank


def test_admin_hears_a_take_and_nothing_is_kept(monkeypatch, bank):
    from fastapi.testclient import TestClient

    import app as appmod

    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "secret")
    said = []

    async def fake(text, voice, generation):
        said.append((text, voice, dict(generation)))
        return PCM, 24000

    monkeypatch.setattr(expression_trial, "_say", fake)
    client = TestClient(appmod.app)
    admin = {"X-Admin-Token": "secret"}
    assert client.get("/api/admin/voice/expression").status_code == 404
    assert client.post("/api/admin/voice/expression", json={"passage": "race"}).status_code == 404

    info = client.get("/api/admin/voice/expression", headers=admin).json()
    assert [p["id"] for p in info["passages"]] == ["race", "collapse", "rates", "canal"]
    assert info["settings"][0]["today"] and info["bounds"]["exaggeration"] == [0.25, 1.5]

    r = client.post("/api/admin/voice/expression", headers=admin,
                    json={"passage": "collapse", "wording": "voiced", "setting": "most"}).json()
    assert r["generation"] == {"exaggeration": 0.9, "cfg_weight": 0.3} and not r["today"]
    assert r["audio"].startswith("data:audio/wav;base64,")
    assert r["chunks"] == len(said) == len(r["sent"]) and r["seconds"] > 0
    assert all(g == {"exaggeration": 0.9, "cfg_weight": 0.3} for _, _, g in said)

    today = client.post("/api/admin/voice/expression", headers=admin,
                        json={"text": "My own words."}).json()
    assert today["today"] and today["sent"] == ["My own words."]

    assert client.post("/api/admin/voice/expression", headers=admin,
                       json={"passage": "race", "exaggeration": 5}).status_code == 400
    assert bank.voice_checks() == [] and bank.pronunciations() == []


def test_with_no_voice_the_trial_says_so(monkeypatch, bank):
    import tts as ttsmod

    monkeypatch.setattr(ttsmod, "build_engine", lambda *a, **k: ttsmod.DebugEngine())
    with pytest.raises(voice_check.VoiceCheckUnavailable, match="placeholder tone"):
        run(expression_trial.take(text="Hello there."))


def test_the_admin_page_has_the_trial():
    page = (ROOT / "admin_ui" / "tracker.html").read_text()
    for needle in ('id="feelForm"', "/api/admin/voice/expression", "How much feeling",
                   "Nothing here changes what listeners hear", "(today)"):
        assert needle in page, needle
