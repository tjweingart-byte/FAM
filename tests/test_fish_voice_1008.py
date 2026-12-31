"""Fish Audio reading an admin's own plays (PROBLEMS.md §1008): off by default,
admins only, nothing kept, a ceiling, and FAM's own voice when it fails.
No key and no network: Fish is a stand-in here."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

import app as appmod
import fish_voice
import metering
import provider_usage
import speech_assembly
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


@pytest.fixture
def fish(monkeypatch, tmp_path):
    """Fish switched on, answering; `.sent` is what it was asked."""
    class Stand:
        sent, fail = [], None

        def answer(self, request):
            body = json.loads(request.content)
            self.sent.append((body, dict(request.headers)))
            if self.fail is not None:
                status = self.fail(len(self.sent)) if callable(self.fail) else self.fail
                if status:
                    return httpx.Response(status, json={"message": "no"})
            words = len(body["text"].split())
            return httpx.Response(200, content=b"\x02\x00" * int(body["sample_rate"] * words / 2.7))

    stand = Stand()
    stand.sent = []
    real = httpx.AsyncClient
    monkeypatch.setattr(fish_voice.httpx, "AsyncClient",
                        lambda **k: real(transport=httpx.MockTransport(stand.answer), **k))
    monkeypatch.setenv("FISH_API_KEY", "test-key")
    object.__setattr__(fish_voice.settings, "fish_voice", True)
    provider_usage.reset(provider_usage.UsageStore(str(tmp_path / "usage.db")))
    fish_voice._SPENT.clear()
    fish_voice._RECENT.clear()
    yield stand
    object.__setattr__(fish_voice.settings, "fish_voice", False)
    provider_usage.reset()
    fish_voice._SPENT.clear()
    fish_voice._RECENT.clear()


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


# --- the switch ---------------------------------------------------------------

def test_off_by_default_and_then_nothing_is_chosen(monkeypatch):
    from config import Settings

    monkeypatch.delenv("FISH_VOICE", raising=False)
    assert Settings().fish_voice is False
    monkeypatch.setenv("FISH_API_KEY", "x")
    assert not fish_voice.ready()[0]
    assert fish_voice.engine_for("rhona", Fam()) is None


def test_on_without_a_key_changes_nothing(fish, monkeypatch):
    monkeypatch.delenv("FISH_API_KEY")
    assert fish_voice.engine_for("rhona", Fam()) is None
    assert "FISH_API_KEY" in fish_voice.ready()[1]


# --- who hears it -------------------------------------------------------------

@pytest.mark.parametrize("admin", [True, False])
def test_only_an_admin_who_chose_it_is_read_to_by_it(fish, monkeypatch, admin):
    monkeypatch.setattr(appmod, "_admin_accounts", lambda: {"boss"} if admin else {"somebody"})
    voice_bank.bank().choose_hosted("boss", "rhona")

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


def test_a_request_cannot_name_it(fish):
    """`voice=fish:rhona` from a browser is never this engine."""
    assert not isinstance(tts.engine_for_voice("fish:rhona"), fish_voice.FishEngine)
    assert fish_voice.FishEngine not in tts.production_engines()


def test_deleting_an_account_forgets_the_choice():
    voice_bank.bank().choose_hosted("gone", "gareth")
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
                           voice="fish:rhona")
    stats = GenerationStats()

    async def go():
        return b"".join([c async for c in pipe.stream_pcm(plan_episode(query, 1), stats)])

    return run(go()), stats, cache


def test_it_reads_the_episode_and_nothing_it_says_is_kept(fish, tmp_path):
    fam = Fam()
    pcm, stats, cache = episode(tmp_path, fish_voice.FishEngine("rhona", fam, "remote:ellie", "boss", "tides"))
    assert pcm and stats.sentences == 3 and not fam.read
    body, headers = fish.sent[0]
    assert body["reference_id"] == fish_voice.VOICES["rhona"]["id"] and headers["model"] == "s3-pro"
    assert " ".join(b["text"] for b, _ in fish.sent) == " ".join(LINES)
    assert stats.audio != "kept" and not cache.audio_voices(stats.episode_key)
    assert cache.voice_of(stats.episode_key) in ("", None)
    sent = sum(len(b["text"].encode()) for b, _ in fish.sent)
    assert stats.usage.voice_cost == pytest.approx(sent * 15 / 1e6)
    cost = metering.price_of(stats.usage)
    assert cost.voice and not cost.gpu_marginal and cost.total >= round(cost.voice, 6)
    assert fish_voice.spent_today() == pytest.approx(stats.usage.voice_cost)
    assert fish_voice.recent("boss")[0]["asked"] == "tides" and not fish_voice.recent("other")


def test_a_failure_part_way_hands_the_rest_to_fams_voice(fish, tmp_path):
    fish.fail = lambda n: 0 if n == 1 else 402
    fam = Fam()
    pcm, stats, _ = episode(tmp_path, fish_voice.FishEngine("rhona", fam, "remote:ellie", "boss", "tides"))
    assert stats.sentences == 3 and fam.read and {v for _, v in fam.read} == {"remote:ellie"}
    assert LINES[-1].split()[-1] in fam.read[-1][0]
    assert "402" in fish_voice.recent("boss")[0]["why"]
    # Once is enough: it is not asked again in this episode.
    assert len(fish.sent) == 2


def test_the_ceiling_is_taken_before_anything_is_sent(fish, monkeypatch, tmp_path):
    monkeypatch.setitem(fish_voice._SPENT, fish_voice._day(), 0.99999)
    fam = Fam()
    _, stats, _ = episode(tmp_path, fish_voice.FishEngine("rhona", fam, None))
    assert not fish.sent and fam.read and stats.sentences == 3


def test_what_was_spent_outlives_a_restart(fish):
    run(fish_voice.say(LINES[0], "rhona"))
    before = fish_voice.spent_today()
    fish_voice._SPENT.clear()
    assert before > 0 and fish_voice.spent_today() == pytest.approx(before)


def test_an_answer_that_was_refused_costs_nothing(fish):
    fish.fail = 503
    with pytest.raises(fish_voice.FishError):
        run(fish_voice.say(LINES[0], "rhona"))
    assert len(fish.sent) == 2 and fish_voice.spent_today() == 0


def test_no_word_is_read_as_an_instruction(fish):
    run(fish_voice.say("He [whispers] said <laugh> it was over by noon today.", "gareth"))
    assert not set("[]<>") & set(fish.sent[0][0]["text"])


def test_names_go_as_written_and_come_back_respelled_for_fam(fish, monkeypatch):
    import pronunciation

    monkeypatch.setattr(pronunciation, "respell", lambda t: t.replace("harbour", "HAR-ber"))
    fam = Fam()
    engine = fish_voice.FishEngine("rhona", fam)
    assert not engine.respells
    fish.fail = 401
    run(engine.synth(LINES[0], 160))
    assert "harbour" in fish.sent[0][0]["text"] and "HAR-ber" in fam.read[0][0]


def test_its_pieces_are_longer_and_fams_are_not():
    many = [f"Line {n} says one plain thing about the harbour and the boats in it." for n in range(20)]
    fams, fishs = speech_assembly.by_thought(many), speech_assembly.by_thought(many, *fish_voice.PIECE)
    assert len(fishs) < len(fams)
    assert max(len(" ".join(g)) for g in fishs) <= fish_voice.PIECE[1]
    assert speech_assembly.ThoughtAssembler().piece == (350, 400)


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
    assert not seen["ready"] and "FISH_VOICE=1" in seen["why"] and seen["chosen"] == ""
    assert admin.post(URL, json={"voice": "rhona"}).status_code == 400


def test_choosing_asks_fish_first(admin, fish):
    fish.fail = 401
    refused = admin.post(URL, json={"voice": "rhona"})
    assert refused.status_code == 502 and admin.get(URL).json()["chosen"] == ""
    fish.fail = None
    assert admin.post(URL, json={"voice": "rhona"}).json()["chosen"] == "rhona"
    assert admin.post(URL, json={"voice": "nobody"}).status_code == 400
    assert admin.post(URL, json={"voice": ""}).json()["chosen"] == ""


def test_it_is_an_admins_page():
    assert TestClient(appmod.app).get(URL).status_code == 404
    assert TestClient(appmod.app).post(URL, json={"voice": "rhona"}).status_code == 404


# --- a play, end to end --------------------------------------------------------

def test_a_play_is_read_by_fish_for_the_admin_and_by_fam_for_everybody_else(fish, monkeypatch):
    woken, fam = [], Fam()
    monkeypatch.setattr(appmod, "engine_for_voice", lambda voice: fam)
    monkeypatch.setattr(appmod, "_wake_remote_voice", lambda **k: woken.append(k))
    monkeypatch.setattr(appmod, "_allowed_admin", lambda who: who is not None and who.user_id == boss)
    boss = ""

    def play(client, **more):
        fish.sent.clear(), fam.read.clear(), woken.clear()
        answer = client.get("/api/audio", params={"q": "why is the sky blue", "minutes": 1,
                                                  "fmt": "pcm", "surface": "search", **more})
        assert answer.status_code == 200 and len(answer.content) > 24000
        return answer

    admin, other = TestClient(appmod.app), TestClient(appmod.app)
    boss = _listener_id(admin)
    try:
        for client in (admin, other):
            voice_bank.bank().choose_hosted(_listener_id(client), "rhona")
        read = play(admin)
        assert fish.sent and not fam.read and not woken
        assert read.headers["X-FAM-Keepable"] == "0" and read.headers["X-Sample-Rate"] == "24000"
        play(other)
        assert fam.read and not fish.sent and woken
        for kept_home in ({"private": 1}, {"review": 1}):
            play(admin, **kept_home)
            assert fam.read and not fish.sent, kept_home
    finally:
        for client in (admin, other):
            voice_bank.bank().choose_hosted(_listener_id(client), "")


def _listener_id(client) -> str:
    return client.get("/api/auth/me").json()["user_id"]
