"""The bake-off (PROBLEMS.md §986): hosted voices in a listening test, and
nowhere else. No key and no network here: each provider is a small stand-in
that answers in the shape its documents give."""
from __future__ import annotations

import ast
import base64
import json
import re
import struct
from collections import Counter
from itertools import combinations
from pathlib import Path

import httpx
import numpy as np
import pytest

from tools.bakeoff import corpus, fam_voice, measure, panel, report, run
from tools.bakeoff import voices as V

ROOT = Path(__file__).resolve().parents[1]
ARMS = ["A0", "A3", "A4", "A5"]


# --- it cannot reach a listener -----------------------------------------------

def _app_files():
    return [p for p in ROOT.glob("*.py")] + [
        p for d in ("agents", "voice_worker") for p in (ROOT / d).rglob("*.py")]


def test_nothing_the_app_runs_imports_it_or_names_a_hosted_voice():
    """`mistral_voice.py` alone may (§1009): admins only, off by default, and
    `tests/test_mistral_voice_1009.py` holds it to that."""
    for path in _app_files():
        hosts = [c.host for c in V.HOSTED.values()
                 if not (path.name == "mistral_voice.py" and c.host == V.Voxtral.host)]
        text = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(text)):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import) else
                     [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            assert not any("bakeoff" in n for n in names), path
        assert not [h for h in hosts if h in text], path


@pytest.mark.parametrize("name", ["RENDER", "RENDER_SERVICE_ID"])
def test_a_deployed_service_never_asks_a_hosted_voice(monkeypatch, tmp_path, name):
    monkeypatch.setenv(name, "x")
    for arm in V.HOSTED:
        with pytest.raises(SystemExit, match="never asked from a deployed service"):
            run.voice(arm, tmp_path)
    assert run.voice("A0", tmp_path).arm == "A0"


# --- the words ----------------------------------------------------------------

def test_every_voice_is_sent_the_same_words_with_no_figure_or_symbol():
    items = corpus.load()
    assert len([i for i in items if i.get("torture")]) == 40
    assert len({i["id"] for i in items}) == len(items)
    for item in items:
        assert not re.search(r"[\d$%&]", corpus.spoken(item)), item["id"]


def test_the_switches_reach_settings_held_from_before_config_was_reloaded(monkeypatch):
    """What CI met and one machine did not: another test had reloaded `config`,
    so the settings everything held were of a class it no longer named."""
    import config

    monkeypatch.setattr(config, "Settings", type("Settings", (), {"__module__": "config"}))
    with corpus.switched(voice_chunking="thought"):
        assert config.settings.voice_chunking == "thought"


def test_a_figure_left_over_is_refused_not_sent(monkeypatch):
    import spoken_text

    monkeypatch.setattr(spoken_text, "speakable", lambda t: t)
    with pytest.raises(corpus.NotSpeakable):
        corpus.spoken({"id": "x", "sections": ["It rose 4%."]})


def test_the_switches_are_put_back_even_after_a_failure():
    from config import settings

    before = settings.voice_chunking
    with pytest.raises(ValueError):
        with corpus.switched(voice_chunking="thought"):
            assert settings.voice_chunking == "thought"
            raise ValueError
    assert settings.voice_chunking == before


def test_only_what_fam_wrote_ahead_is_frozen(monkeypatch):
    import topics
    import voice_ahead

    script = ["The market rose today because rates fell again."] * 20
    rows = [{"key": "asked", "title": "Asked by somebody", "category": "business", "author": "u1"},
            {"key": "ours", "title": "Ours", "category": "business", "author": ""},
            {"key": "ours", "title": "Ours", "category": "business", "author": ""}]
    monkeypatch.setattr(voice_ahead, "candidates", lambda store, n: rows)
    monkeypatch.setattr(topics, "facet_of", lambda t: t)

    class Store:
        script = staticmethod(lambda key: script)
        sections = staticmethod(lambda key: [0, 10])
    found = corpus.freeze(Store())
    assert [i["title"] for i in found if i["kind"] == "markets"] == ["Ours"]
    assert len(found[0]["sections"]) == 2
    assert " ".join(found[0]["sections"]) == " ".join(script)


# --- the providers ------------------------------------------------------------

def _wav(seconds=0.5, rate=24000, streamed=False):
    x = (np.sin(np.arange(int(seconds * rate)) / 20) * 9000).astype("<i2").tobytes()
    data = V.wav_bytes(x, rate)
    if streamed:                       # the length was not known when it began
        data = data[:40] + struct.pack("<I", 0xFFFFFFFF) + data[44:]
    return x, data


def _client(answer, seen):
    def handle(request):
        seen.append(request)
        return answer(request)
    return httpx.Client(transport=httpx.MockTransport(handle))


def _events(rows):
    return httpx.Response(200, text="".join(f"data: {json.dumps(r)}\n\n" for r in rows))


def test_fish_is_sent_the_text_as_it_is_and_costs_nothing_on_the_free_model():
    pcm, wav = _wav(streamed=True)
    seen = []
    take = V.Fish({"ellie": "v1"}, client=_client(lambda r: httpx.Response(200, content=wav), seen)
                  ).say("Caf\u00e9 one.", "ellie")
    body = json.loads(seen[0].content)
    assert (take.pcm, take.rate, take.error, take.cost_usd) == (pcm, 24000, "", 0.0)
    assert take.billed == len("Caf\u00e9 one.".encode())          # bytes, not characters
    assert seen[0].headers["model"] == "s3-pro-free"
    assert body["normalize"] is False and body["text"] == "Caf\u00e9 one."
    assert V.Fish(model="s3-pro").estimate("a" * 1_000_000) == 15.0


def test_mistral_is_read_from_its_stream():
    pcm, wav = _wav(streamed=True)
    half = len(wav) // 2
    seen = []
    take = V.Voxtral(client=_client(lambda r: _events([
        {"type": "speech.audio.delta", "audio_data": base64.b64encode(p).decode()}
        for p in (wav[:half], wav[half:])] + [{"type": "speech.audio.done", "usage": {}}]), seen)
        ).say("One.", "sinco")
    assert take.pcm == pcm and len(take.arrivals) == 2 and not take.error
    assert json.loads(seen[0].content)["voice_id"] == "voice_3147"


def test_alibabas_own_count_is_the_bill_and_its_last_one_only():
    pcm, wav = _wav()
    take = V.Qwen(client=_client(lambda r: _events([
        {"output": {"audio": {"data": base64.b64encode(wav).decode()}}, "usage": {"characters": 3}},
        {"output": {"finish_reason": "stop"}, "usage": {"characters": 9}}]), [])).say("One two.", "ellie")
    assert (take.pcm, take.billed, take.billed_from) == (pcm, 9, "reported")
    assert take.cost_usd == pytest.approx(9 * 30 / 1e6)


def test_elevenlabs_is_cut_at_its_limit_between_sections_and_loses_no_word():
    pcm, _ = _wav()
    seen = []

    def answer(r):                     # its stream has raw samples and no WAV
        ok = r.url.params["output_format"] == "pcm_24000"
        return httpx.Response(200, content=pcm) if ok else httpx.Response(422)
    text = "\n\n".join(["A sentence of words. " * 45] * 4).strip()
    take = V.ElevenLabs({"ellie": "v"}, client=_client(answer, seen)).say(text, "ellie")
    sent = [json.loads(r.content)["inputs"][0]["text"] for r in seen]
    assert len(sent) == 2 and all(len(s) <= 2000 for s in sent)
    assert " ".join(sent).split() == text.split()
    assert take.pcm == pcm * 2 and take.requests == 2
    assert seen[0].headers["xi-api-key"] and "authorization" not in seen[0].headers


def test_a_refusal_is_a_result_and_a_limit_is_waited_for(monkeypatch):
    monkeypatch.setattr(V.time, "sleep", lambda s: None)
    _, wav = _wav()
    refused = V.Voxtral(client=_client(lambda r: httpx.Response(400, text="no such voice"), []))
    take = refused.say("One.", "ellie")
    assert "no such voice" in take.error and take.cost_usd == 0 and not take.pcm
    answers = iter([httpx.Response(429), httpx.Response(200, content=wav)])
    take = V.Fish({"ellie": "v"}, client=_client(lambda r: next(answers), [])).say("One.", "ellie")
    assert not take.error and take.requests == 2 and take.billed == 4


def test_a_voice_nobody_chose_is_not_asked():
    seen = []
    assert "no voice chosen" in V.Fish(client=_client(lambda r: None, seen)).say("One.", "ellie").error
    assert not seen


def test_float_and_stereo_wavs_are_read():
    x = np.array([0.0, 0.5, -0.5, 1.0], "<f4")
    head = b"RIFF\0\0\0\0WAVEfmt " + struct.pack("<IHHIIHH", 16, 3, 2, 24000, 192000, 8, 32)
    pcm, rate = V.read_wav(head + b"data" + struct.pack("<I", 0) + x.tobytes())
    assert rate == 24000 and np.frombuffer(pcm, "<i2").tolist() == [8191, 8191]
    with pytest.raises(V.VoiceError):
        V.read_wav(b"ID3 not a wav")


# --- spending -----------------------------------------------------------------

def test_nothing_is_sent_without_a_ceiling_and_nothing_over_it(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(V.Hosted, "say", lambda *a, **k: pytest.fail("sent"))
    assert run.main(["--dir", str(tmp_path), "make"]) == 0
    assert "Nothing was sent" in capsys.readouterr().out
    assert run.main(["--dir", str(tmp_path), "make", "A5", "--spend", "0.01"]) == 1
    assert not (tmp_path / "takes").exists()


def test_a_take_already_made_is_not_paid_for_twice_and_a_failed_one_is_tried_again(monkeypatch, tmp_path):
    asked = []

    def say(self, text, part, run=1):
        asked.append(text)
        bad = len(asked) == 2
        return V.Take(pcm=b"" if bad else b"\0\0" * 2400, error="broke" if bad else "", requests=1)
    monkeypatch.setattr(V.Hosted, "say", say)
    argv = ["--dir", str(tmp_path), "make", "A3", "--spend", "9", "--episodes", "3", "--runs", "1", "--no-hard"]
    run.main(argv)
    assert len(asked) == 3
    run.main(argv)
    assert len(asked) == 4 and asked[3] == asked[1]


def test_a_voice_is_frozen_once_it_has_read_anything(tmp_path):
    run.main(["--dir", str(tmp_path), "choose", "A4", "a", "b"])
    assert json.loads((tmp_path / "voices.json").read_text()) == {"A4": {"ellie": "a", "sinco": "b"}}
    (tmp_path / "takes" / "A4").mkdir(parents=True)
    with pytest.raises(SystemExit, match="frozen"):
        run.main(["--dir", str(tmp_path), "choose", "A4", "c", "d"])


# --- FAM's own ----------------------------------------------------------------

class _Voice:
    name, sample_rate = "chatterbox", 24000
    takes_ask = False

    def __init__(self):
        self.asked = []

    async def synth(self, text, wpm, voice=None, **kw):
        self.asked.append((text, voice))
        t = np.arange(int(24000 * max(.4, len(text) / 16)))
        return (np.sin(2 * np.pi * 150 * t / 24000) * 8000).astype("<i2").tobytes()


def test_fams_voice_goes_through_the_path_an_episode_takes(monkeypatch):
    import voice_ahead

    async def free(engine):
        return None
    monkeypatch.setattr(voice_ahead, "wait_for_the_active_worker", free)
    item = corpus.house()[1]
    said = {}
    for arm in fam_voice.ARMS:
        engine = _Voice()
        # A0 is as served, a thought at a time since §1002; held here to the old
        # cut, so that fewer calls still shows A1's switches are really on.
        with corpus.switched(**({"voice_chunking": "sentence"} if arm == "A0" else {})):
            take = fam_voice.Fam(arm, engine).speak(item)
        assert not take.error, take.error
        assert {v for _, v in engine.asked} == {"sinco-aussie"}
        assert take.seconds > 20 and take.first_ms > 0 and take.arrivals
        said[arm] = [t for t, _ in engine.asked]
    # Every word, none cut by the clock; and the packets are really on.
    assert len(" ".join(said["A0"]).split()) == pytest.approx(len(corpus.spoken(item).split()), abs=12)
    assert len(said["A1"]) < len(said["A0"])


def test_fams_voice_is_refused_where_only_the_tone_would_play():
    assert "production's shell" in fam_voice.Fam("A0").speak(corpus.house()[0]).error


# --- the measurements ---------------------------------------------------------

def _heard(text):
    return [(" " + w, i * .4, i * .4 + .3) for i, w in enumerate(text.split())]


def test_a_word_that_sounds_the_same_is_not_a_mistake():
    item = {"id": "x", "sections": ["The crash handed him fourth."]}
    r = measure.said_right(item, corpus.spoken(item), _heard("The crash handed him forth."))
    assert not r["wrong"] and r["key"] == 1


def test_figures_are_judged_however_the_recogniser_writes_them():
    item = {"id": "x", "sections": ["Shares of Nvidia fell 2.7% to $4.2 billion, as Powell spoke in May."]}
    text = corpus.spoken(item)
    for wrote in ("Shares of Envidia fell 2.7% to $4.2 billion, as Powell spoke in May.",
                  "Shares of Envidia fell two point seven percent to four point two billion dollars, "
                  "as Powell spoke in May."):
        r = measure.said_right(item, text, _heard(wrote))
        assert (r["wer"], r["key_wrong"], r["cut"]) == (0, 0, False), wrote
    r = measure.said_right(item, text, _heard("Shares of Envidia fell 7.2% to $4.2 billion, as Powell spoke in May."))
    assert r["wrong"] == ["two point seven percent"]


def test_a_number_the_recogniser_wrote_in_pieces_is_one_number():
    item = {"id": "x", "sections": ["The Dow lost 1,031 points at 8:30 p.m., and it earned $1.05 a share, up from $0.35."]}
    heard = [(w, 0, 0) for w in (" The", " Dow", " lost", " 1", ",031", " points", " at", " 8", ".30pm,", " and",
                                 " it", " earned", " $1", ".05", " a", " share,", " up", " from", " $0", ".35.")]
    assert measure.said_right(item, corpus.spoken(item), heard)["wrong"] == []


def test_an_ending_cut_off_is_caught_and_a_misheard_name_is_not_one():
    item = {"id": "x", "sections": ["The race ended early because the rain came and nobody could see Verstappen."]}
    text = corpus.spoken(item)
    assert measure.said_right(item, text, _heard("The race ended early because the rain came and"))["cut"]
    assert measure.said_right(item, text, _heard(text.replace(" Verstappen.", "")))["cut"]
    for misheard in ("could see for stopping", "could seafood stop in"):
        assert not measure.said_right(item, text, _heard(
            text.replace("could see Verstappen", misheard)))["cut"], misheard


def test_an_ending_the_recogniser_skipped_is_listened_to_again():
    """The first real run: Whisper dropped the last line of a long take that
    said it, and a sound voice failed the gate."""
    text = "The brakes fade on the long hill. Steroids blunt inflammation. They are disarming different messengers."
    said = text.split()
    half = [(" " + w, n, n + 1) for n, w in enumerate(said[:9])]
    tail = [(" " + w, n + 5, n + 6) for n, w in enumerate(said[7:])]
    x = np.zeros(17 * 100)
    whole = measure.ending_again(x, 100, text, half, lambda *_: tail)
    assert [w.strip() for w, _, _ in whole] == said
    # An ending that is not there the second time either was cut.
    assert measure.ending_again(x, 100, text, half, lambda *_: tail[:2]) == half
    assert measure.ending_again(x, 100, text, half, lambda *_: []) == half


def test_a_telephone_number_and_an_accent_are_the_recognisers_spelling():
    asked = measure.words("Call two zero two, five five five, zero one four three")
    assert measure.words("Call 202 555 0143") == measure.words("Call (202) 555-0143") == asked
    assert measure.words("Swi\u0105tek") == ["swiatek"]


def test_a_stall_is_what_a_listener_would_have_waited():
    second = 48000
    assert measure.stall([[500, second], [1200, 2 * second]], 24000) == 0
    assert measure.stall([[500, second], [4000, 2 * second]], 24000) == pytest.approx(2.2)


def test_a_gate_nobody_measured_never_passes():
    item = {"id": "x", "kind": "sports", "sections": []}
    take = {"requests": 1, "cost_usd": 0.0}
    found = {"seconds": 60, "first_ms": 300, "speed": 4, "stall": 0, "level_db": -20, "wpm": 150,
             "level_drift": 1, "pitch_drift": 1, "pace_drift": .1, "jumps": 0}
    card = measure.summary([{"item": item, "take": take, "found": found}])
    assert card["gates"]["nothing cut off"] == card["gates"]["names and figures"] == "not measured"
    assert card["gates"]["keeps ahead of the listener"] == "pass"


# --- the blind page -----------------------------------------------------------

def _blind(tmp_path):
    episodes = [f"e{n}" for n in range(6)]

    def made(arm, episode, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"clip")
    page = panel.blind(tmp_path / "blind", ARMS, episodes, made, seed=5)
    html = page.read_text(encoding="utf-8")
    data = json.JSONDecoder().raw_decode(html[html.index("const D=") + 8:])[0]
    return page, data, json.loads((tmp_path / "blind-key.json").read_text())


def test_the_page_never_says_which_voice_is_which(tmp_path):
    page, data, key = _blind(tmp_path)
    text = page.read_text(encoding="utf-8").lower()
    for word in ("chatterbox", "qwen", "voxtral", "mistral", "fish", "eleven", "ellie", "sinco"):
        assert word not in text
    assert not re.search(r"\ba[0-5]\b", text)
    assert set(data) == {"test", "ages", "seats", "clips"}
    assert sorted(p.name for p in page.parent.iterdir()) == ["clips", "index.html"]
    # Clip numbers do not run voice by voice.
    assert [key["clips"][str(n)][0] for n in range(24)] != sorted(key["clips"][str(n)][0] for n in range(24))


def test_every_listener_hears_every_pairing_on_six_different_episodes(tmp_path):
    _, data, key = _blind(tmp_path)
    who, sides, met = lambda n: key["clips"][str(n)], Counter(), Counter()
    assert len(data["seats"]) == panel.SEATS
    for seat in data["seats"]:
        assert all(who(l)[1] == who(r)[1] for l, r in seat)
        assert len({who(l)[1] for l, _ in seat}) == 6
        assert {frozenset((who(l)[0], who(r)[0])) for l, r in seat} == {frozenset(c) for c in combinations(ARMS, 2)}
        for l, r in seat:
            sides[who(l)[0], who(r)[0]] += 1
            met[frozenset((who(l)[0], who(r)[0])), who(l)[1]] += 1
    assert set(sides.values()) == {12}           # as often on the left as the right
    assert set(met.values()) == {4}


def _code(data, seat, choose, age=2, notes=""):
    votes = "".join(f"{l:02}{r:02}{choose(l, r)}43" for l, r in data["seats"][seat])
    body = f"FAM1.{data['test']}.{seat}.{age}.{votes}.{notes}"
    return f"{body}.{panel.checksum(body)}"


def test_codes_come_back_as_votes_and_a_broken_one_is_named(tmp_path):
    _, data, key = _blind(tmp_path)
    good = _code(data, 3, lambda l, r: "a", notes=base64.urlsafe_b64encode(
        json.dumps(["too \u201cflat\u201d"] + [""] * 5).encode()).decode().rstrip("="))
    listeners, problems = panel.read_codes(
        f"Hi! {good} thanks\n{good}\n{good[:-9]}\nhello\n{good.replace('43', '55', 1)}\n", key)
    assert len(listeners) == 1 and len(problems) == 3        # pasted twice counts once
    vote = listeners[0]["votes"][0]
    assert listeners[0]["age"] == "45 to 75" and vote["said"] == "too \u201cflat\u201d"
    assert vote["winner"] == vote["arms"][0] and vote["scores"] == [4, 3]


# --- the rule -----------------------------------------------------------------

def _people(tmp_path, n, likes, young=5):
    """`n` listeners who prefer whichever arm is first in `likes`."""
    _, data, key = _blind(tmp_path)
    def choose(l, r):
        a, b = key["clips"][str(l)][0], key["clips"][str(r)][0]
        return "a" if likes.index(a) < likes.index(b) else "b"
    text = "\n".join(_code(data, s, choose, age=1 if s < young else 2) for s in range(n))
    listeners, problems = panel.read_codes(text, key)
    assert not problems
    return listeners


PASS = {"gates": {"nothing cut off": "pass", "names and figures": "pass"}}
MONTHLY = {"A0": 420, "A3": 60, "A4": 70, "A5": 190}


def test_twelve_of_fifteen_is_a_winner_and_eleven_is_a_tie():
    assert report.two_sided(12, 15) == pytest.approx(0.035, abs=0.001)
    assert report.two_sided(11, 15) > 0.05


def test_a_dearer_voice_must_clearly_win(tmp_path):
    cards = {a: PASS for a in ARMS}
    people = _people(tmp_path, 15, ["A5", "A4", "A3", "A0"])
    assert report.decide(cards, people, MONTHLY)["pick"] == "A5"
    for p in people[:8]:                                     # eight now prefer the cheap one
        for v in p["votes"]:
            if "A3" in v["arms"]:
                v["winner"] = "A3"
    assert report.decide(cards, people, MONTHLY)["pick"] == "A3"


def test_a_failed_or_unmeasured_gate_and_a_loss_to_fam_both_drop_a_voice(tmp_path):
    people = _people(tmp_path, 15, ["A5", "A0", "A4", "A3"])
    cards = {**{a: PASS for a in ARMS}, "A5": {"gates": {"nothing cut off": "not measured"}}}
    got = report.decide(cards, people, MONTHLY)
    assert got["pick"] == "A0" and set(got["out"]) == {"A3", "A4", "A5"}


def test_too_few_listeners_recommends_nothing(tmp_path):
    cards = {a: PASS for a in ARMS}
    assert report.decide(cards, _people(tmp_path, 14, ARMS), MONTHLY)["pick"] is None
    assert report.decide(cards, _people(tmp_path, 15, ARMS, young=10), MONTHLY)["pick"] is None


def test_the_ranking_has_the_right_order_and_an_interval(tmp_path):
    likes = ["A4", "A0", "A5", "A3"]
    rank = report.ranking(_people(tmp_path, 15, likes), ARMS, again=100)
    assert sorted(rank, key=lambda a: -rank[a][0]) == likes
    assert all(lo <= mid <= hi for mid, lo, hi in rank.values())


def test_the_takes_leave_production_in_pieces(monkeypatch, tmp_path, capsys):
    """Never the whole set in the memory of the machine serving listeners (§994)."""
    import io
    import zipfile

    import audio_store

    store = audio_store.MemoryAudioStore()
    monkeypatch.setattr(audio_store, "get_store", lambda: store)
    with pytest.raises(SystemExit, match="Nothing has been made"):
        run.main(["--dir", str(tmp_path), "ship"])
    (tmp_path / "corpus.json").write_text("[]")
    made = {"corpus.json"}
    for arm in fam_voice.ARMS:
        (tmp_path / "takes" / arm).mkdir(parents=True)
        for n in range(4):
            (tmp_path / "takes" / arm / f"e{n}-r1.wav").write_bytes(bytes([n]) * 400)
            made.add(f"takes/{arm}/e{n}-r1.wav")
    monkeypatch.setattr(run, "PIECE", 1000)
    assert run.main(["--dir", str(tmp_path), "ship"]) == 0
    packed = [zipfile.ZipFile(io.BytesIO(data)) for data, _ in store.objects.values()]
    assert len(packed) == 4 and all(name.startswith(audio_store.RECENT) for name in store.objects)
    assert all(sum(i.file_size for i in z.infolist()) <= 1000 for z in packed)
    assert sorted(n for z in packed for n in z.namelist()) == sorted(made)
    assert capsys.readouterr().out.count("memory://") == 4
