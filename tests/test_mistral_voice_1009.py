"""Mistral reading an admin's own plays (PROBLEMS.md §1009): off by default,
admins only, nothing kept, a ceiling, and FAM's own voice when it fails.
No key and no network: Mistral is a stand-in here."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import wave

import httpx
import pytest
from fastapi.testclient import TestClient

import app as appmod
import mistral_voice
import metering
import provider_usage
import tts
import voice_bank
from accounts import Listener
from cache import SqliteScriptCache as ScriptCache
from pipeline import GenerationStats, PodcastPipeline
from script_generator import plan_episode

URL = "/api/admin/voice/hosted"
LINES = ["The tide turned at noon and the harbour emptied within the hour.",
         "Boats that had floated all morning settled on the mud, one after another.",
         "By evening the water was back, and nobody on the quay looked up."]


class Fam(tts.TTSEngine):
    """The production voice, as far as this needs one."""
    name, keeps_audio, levels_pace, sample_rate = "remote", True, True, 24000

    def __init__(self):
        self.read = []

    async def synth(self, text, wpm, voice=None):
        self.read.append((text, voice))
        return b"\x01\x00" * int(self.sample_rate * len(text.split()) / 2.5)


def _spoken(words, rate=24000, channels=1):
    """What Mistral answers: a WAV inside JSON."""
    out = io.BytesIO()
    with wave.open(out, "wb") as sound:
        sound.setparams((channels, 2, rate, 0, "NONE", ""))
        sound.writeframes(b"\x02\x00" * channels * int(rate * words / 2.7))
    return json.dumps({"audio_data": base64.b64encode(out.getvalue()).decode()}).encode()


@pytest.fixture
def mistral(monkeypatch, tmp_path):
    """Mistral switched on, answering; `.sent` is what it was asked."""
    class Stand:
        sent, fail = [], None

        def answer(self, request):
            body = json.loads(request.content)
            self.sent.append((body, dict(request.headers)))
            if self.fail is not None:
                status = self.fail(len(self.sent)) if callable(self.fail) else self.fail
                if status:
                    return httpx.Response(status, json={"message": "no"})
            return httpx.Response(200, content=_spoken(len(body["input"].split())))

    stand = Stand()
    stand.sent = []
    real = httpx.AsyncClient
    monkeypatch.setattr(mistral_voice.httpx, "AsyncClient",
                        lambda **k: real(transport=httpx.MockTransport(stand.answer), **k))
    monkeypatch.setenv("MISTRAL_API_KEY", "test-key")
    object.__setattr__(mistral_voice.settings, "mistral_voice", True)
    provider_usage.reset(provider_usage.UsageStore(str(tmp_path / "usage.db")))
    mistral_voice._SPENT.clear()
    mistral_voice._RECENT.clear()
    yield stand
    object.__setattr__(mistral_voice.settings, "mistral_voice", False)
    provider_usage.reset()
    mistral_voice._SPENT.clear()
    mistral_voice._RECENT.clear()


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


# --- the switch ---------------------------------------------------------------

def test_off_by_default_and_then_nothing_is_chosen(monkeypatch):
    from config import Settings

    monkeypatch.delenv("MISTRAL_VOICE", raising=False)
    assert Settings().mistral_voice is False
    monkeypatch.setenv("MISTRAL_API_KEY", "x")
    assert not mistral_voice.ready()[0]
    assert mistral_voice.engine_for("sky", Fam()) is None


def test_on_without_a_key_changes_nothing(mistral, monkeypatch):
    monkeypatch.delenv("MISTRAL_API_KEY")
    assert mistral_voice.engine_for("sky", Fam()) is None
    assert "MISTRAL_API_KEY" in mistral_voice.ready()[1]


# --- who hears it -------------------------------------------------------------

@pytest.mark.parametrize("admin", [True, False])
def test_only_an_admin_who_chose_it_is_read_to_by_it(mistral, monkeypatch, admin):
    monkeypatch.setattr(appmod, "_admin_accounts", lambda: {"boss"} if admin else {"somebody"})
    voice_bank.bank().choose_hosted("boss", "sky")

    class Req:
        class state:
            listener = Listener(user_id="boss", email="boss@example.com")

    class Pipe:
        engine, voice = Fam(), "remote:ellie"

    try:
        got = run(appmod._hosted_voice(Req, "boss", Pipe, "tides"))
        assert (got is not None) is admin
        if admin:
            assert got.instead is Pipe.engine and got.instead_voice == "remote:ellie"
            voice_bank.bank().choose_hosted("boss", "")
            assert run(appmod._hosted_voice(Req, "boss", Pipe, "tides")) is None
    finally:
        voice_bank.bank().choose_hosted("boss", "")


def test_a_request_cannot_name_it(mistral):
    """`voice=mistral:sky` from a browser is never this engine."""
    assert not isinstance(tts.engine_for_voice("mistral:sky"), mistral_voice.MistralEngine)
    assert mistral_voice.MistralEngine not in tts.production_engines()


def test_deleting_an_account_forgets_the_choice():
    voice_bank.bank().choose_hosted("gone", "howard")
    voice_bank.bank().forget("gone")
    assert voice_bank.bank().hosted_choice("gone") == ""


# --- an episode ---------------------------------------------------------------

class Writer:
    client = None

    def __init__(self, lines=LINES):
        self.lines = lines

    async def stream_sentences(self, plan, notes=None, **_):
        for line in self.lines:
            yield line


def episode(tmp_path, engine, query="why harbours empty at low tide", lines=LINES):
    cache = ScriptCache(path=str(tmp_path / "scripts.db"))
    pipe = PodcastPipeline(generator=Writer(lines), engine=engine, cache=cache,
                           voice="mistral:sky")
    stats = GenerationStats()

    async def go():
        return b"".join([c async for c in pipe.stream_pcm(plan_episode(query, 1), stats)])

    return run(go()), stats, cache


def test_it_reads_the_episode_and_nothing_it_says_is_kept(mistral, tmp_path):
    fam = Fam()
    pcm, stats, cache = episode(tmp_path, mistral_voice.MistralEngine("sky", fam, "remote:ellie", "boss", "tides"))
    assert pcm and stats.sentences == 3 and not fam.read
    body, headers = mistral.sent[0]
    assert body["voice_id"] == mistral_voice.VOICES["sky"]["id"] and body["model"] == "voxtral-mini-tts-3-1"
    assert headers["authorization"] == "Bearer test-key" and headers["host"] == "api.mistral.ai"
    assert " ".join(b["input"] for b, _ in mistral.sent) == " ".join(LINES)
    assert stats.audio != "kept" and not cache.audio_voices(stats.episode_key)
    assert cache.voice_of(stats.episode_key) in ("", None)
    sent = sum(len(b["input"]) for b, _ in mistral.sent)
    assert stats.usage.voice_cost == pytest.approx(sent * 13 / 1e6)
    cost = metering.price_of(stats.usage)
    assert cost.voice and not cost.gpu_marginal and cost.total >= round(cost.voice, 6)
    assert mistral_voice.spent_today() == pytest.approx(stats.usage.voice_cost)
    assert mistral_voice.recent("boss")[0]["asked"] == "tides" and not mistral_voice.recent("other")


def test_a_failure_part_way_hands_the_rest_to_fams_voice(mistral, tmp_path):
    mistral.fail = lambda n: 0 if n == 1 else 402
    fam = Fam()
    pcm, stats, _ = episode(tmp_path, mistral_voice.MistralEngine("sky", fam, "remote:ellie", "boss", "tides"))
    assert stats.sentences == 3 and fam.read and {v for _, v in fam.read} == {"remote:ellie"}
    assert LINES[-1].split()[-1] in fam.read[-1][0]
    assert "402" in mistral_voice.recent("boss")[0]["why"]
    # Once is enough: it is not asked again in this episode.
    assert len(mistral.sent) == 2


def test_the_ceiling_is_taken_before_anything_is_sent(mistral, monkeypatch, tmp_path):
    monkeypatch.setitem(mistral_voice._SPENT, mistral_voice._day(), 0.99999)
    fam = Fam()
    _, stats, _ = episode(tmp_path, mistral_voice.MistralEngine("sky", fam, None))
    assert not mistral.sent and fam.read and stats.sentences == 3


def test_what_was_spent_outlives_a_restart(mistral):
    run(mistral_voice.say(LINES[0], "sky"))
    before = mistral_voice.spent_today()
    mistral_voice._SPENT.clear()
    assert before > 0 and mistral_voice.spent_today() == pytest.approx(before)


def test_an_answer_that_was_refused_costs_nothing(mistral):
    mistral.fail = 503
    with pytest.raises(mistral_voice.MistralError):
        run(mistral_voice.say(LINES[0], "sky"))
    assert len(mistral.sent) == 2 and mistral_voice.spent_today() == 0


def test_no_word_is_read_as_an_instruction(mistral):
    run(mistral_voice.say("He [emotion=sad] said [pause] it was over by noon today.", "howard"))
    assert not set("[]") & set(mistral.sent[0][0]["input"])


def test_names_go_as_written_and_come_back_respelled_for_fam(mistral, monkeypatch):
    import pronunciation

    monkeypatch.setattr(pronunciation, "respell", lambda t: t.replace("harbour", "HAR-ber"))
    fam = Fam()
    engine = mistral_voice.MistralEngine("sky", fam)
    assert not engine.respells
    mistral.fail = 401
    run(engine.synth(LINES[0], 160))
    assert "harbour" in mistral.sent[0][0]["input"] and "HAR-ber" in fam.read[0][0]


@pytest.mark.parametrize("answer", [
    b"not json", b'{"audio_data": "AAAA"}', b"{}", {"rate": 44100}, {"channels": 2}])
def test_sound_that_is_not_fams_shape_is_refused(answer):
    content = _spoken(9, **answer) if isinstance(answer, dict) else answer
    with pytest.raises(mistral_voice.MistralError):
        mistral_voice._samples(httpx.Response(200, content=content))


# --- the page -----------------------------------------------------------------

@pytest.fixture
def admin(monkeypatch):
    who = Listener(user_id="boss", email="boss@example.com")
    monkeypatch.setattr(appmod, "_require_admin", lambda request: None)
    monkeypatch.setattr(appmod, "_admin_listener", lambda request: who)
    yield TestClient(appmod.app)
    voice_bank.bank().choose_hosted("boss", "")


def test_the_page_says_it_is_off(admin):
    seen = admin.get(URL).json()
    assert not seen["ready"] and "MISTRAL_VOICE=1" in seen["why"] and seen["chosen"] == ""
    assert admin.post(URL, json={"voice": "sky"}).status_code == 400


def test_choosing_asks_mistral_first(admin, mistral):
    mistral.fail = 401
    refused = admin.post(URL, json={"voice": "sky"})
    assert refused.status_code == 502 and admin.get(URL).json()["chosen"] == ""
    mistral.fail = None
    assert admin.post(URL, json={"voice": "sky"}).json()["chosen"] == "sky"
    assert admin.post(URL, json={"voice": "nobody"}).status_code == 400
    assert admin.post(URL, json={"voice": ""}).json()["chosen"] == ""


def test_it_is_an_admins_page():
    assert TestClient(appmod.app).get(URL).status_code == 404
    assert TestClient(appmod.app).post(URL, json={"voice": "sky"}).status_code == 404


# --- a play, end to end --------------------------------------------------------

def test_a_play_is_read_by_mistral_for_the_admin_and_by_fam_for_everybody_else(mistral, monkeypatch):
    woken, fam = [], Fam()
    monkeypatch.setattr(appmod, "engine_for_voice", lambda voice: fam)
    monkeypatch.setattr(appmod, "_wake_remote_voice", lambda **k: woken.append(k))
    monkeypatch.setattr(appmod, "_allowed_admin", lambda who: who is not None and who.user_id == boss)
    boss = ""

    def play(client, **more):
        mistral.sent.clear(), fam.read.clear(), woken.clear()
        answer = client.get("/api/audio", params={"q": "why is the sky blue", "minutes": 1,
                                                  "fmt": "pcm", "surface": "search", **more})
        assert answer.status_code == 200 and len(answer.content) > 24000
        return answer

    admin, other = TestClient(appmod.app), TestClient(appmod.app)
    boss = _listener_id(admin)
    try:
        for client in (admin, other):
            voice_bank.bank().choose_hosted(_listener_id(client), "sky")
        read = play(admin)
        assert mistral.sent and not fam.read and not woken
        assert read.headers["X-FAM-Keepable"] == "0" and read.headers["X-Sample-Rate"] == "24000"
        play(other)
        assert fam.read and not mistral.sent and woken
        for kept_home in ({"private": 1}, {"review": 1}):
            play(admin, **kept_home)
            assert fam.read and not mistral.sent, kept_home
    finally:
        for client in (admin, other):
            voice_bank.bank().choose_hosted(_listener_id(client), "")


def _listener_id(client) -> str:
    return client.get("/api/auth/me").json()["user_id"]
