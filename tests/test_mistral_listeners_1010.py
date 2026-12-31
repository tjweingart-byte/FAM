"""Mistral as the voice everybody hears (PROBLEMS.md §1010): off by default, kept
and replayed as any voice is, FAM's own voice when it fails, listeners told first
(what is private included), and a way back. No key and no network."""
from __future__ import annotations

import asyncio
import time

import httpx
import pytest
from fastapi.testclient import TestClient

import app as appmod
import cache as cache_mod
import consent
import mistral_voice
import provider_usage
import tts
import voice_ahead
import voice_bank
import voice_schedule
import worker_role
from cache import SqliteScriptCache as ScriptCache
from pipeline import GenerationStats, PodcastPipeline
from script_generator import plan_episode
from tests.test_mistral_voice_1009 import LINES, Fam, Writer, _spoken, run


#: What Mistral's filter answers, as it did on 31 December 2026 (§1020).
FILTERED = {"object": "error", "message": "Request blocked by guardrail policy",
            "type": "guardrail_violation", "code": "1920", "raw_status_code": 403,
            "guardrails": [{"moderation_llm_v2": {"action": "block", "categories": {
                "sexual": {"violated": False}, "hate_and_discrimination": {"violated": True},
                "selfharm": {"violated": False}, "jailbreaking": {"violated": False}}}}]}


def switch(monkeypatch, **values):
    # Both: `app` holds another settings object once a test before this one
    # has reloaded `config` and then `app` (§1030).
    for held in (mistral_voice.settings, appmod.settings):
        for name, value in values.items():
            monkeypatch.setitem(held.__dict__, name, value)


@pytest.fixture
def mistral(monkeypatch, tmp_path):
    """Everybody is read to by Mistral, which answers. `.sent` is what it was
    asked, `.fail(n, body)` the status it answers the nth request with."""
    import json

    class Stand:
        def __init__(self):
            self.sent, self.fail, self.refuse = [], None, None

        def answer(self, request):
            body = json.loads(request.content)
            self.sent.append(body)
            if self.refuse and self.refuse in body["input"]:
                return httpx.Response(403, json=FILTERED)
            status = self.fail(len(self.sent), body) if self.fail else 0
            if status:
                return httpx.Response(status, json={"message": "no"})
            return httpx.Response(200, content=_spoken(len(body["input"].split())))

    stand, real = Stand(), httpx.AsyncClient
    monkeypatch.setattr(mistral_voice.httpx, "AsyncClient",
                        lambda **k: real(transport=httpx.MockTransport(stand.answer), **k))
    monkeypatch.setenv("MISTRAL_API_KEY", "test-key")
    monkeypatch.setattr(mistral_voice, "AGAIN_SECONDS", (0.0, 0.0))
    switch(monkeypatch, mistral_listeners=True, mistral_voices="sky,howard")
    provider_usage.reset(provider_usage.UsageStore(str(tmp_path / "usage.db")))
    mistral_voice.reset()
    yield stand
    provider_usage.reset()
    mistral_voice.reset()


@pytest.fixture
def own(monkeypatch):
    """FAM's own voice, set up behind it."""
    fam = Fam()

    class Own(Fam):
        @classmethod
        def available(cls):
            return True

        def __new__(cls):
            return fam

    monkeypatch.setattr(tts, "own_engines", lambda: (Own,))
    return fam


@pytest.fixture
def alone(monkeypatch):
    monkeypatch.setattr(tts, "own_engines", lambda: ())


def play(cache, voice="mistral:sky", query="why harbours empty at low tide", lines=LINES,
         engine=None):
    pipe = PodcastPipeline(generator=Writer(lines), cache=cache, voice=voice,
                           engine=engine or mistral_voice.ListenerVoice())
    stats = GenerationStats()

    async def go():
        return b"".join([c async for c in pipe.stream_pcm(plan_episode(query, 1), stats)])

    return run(go()), stats, pipe


@pytest.fixture
def cache(tmp_path):
    return ScriptCache(path=str(tmp_path / "scripts.db"))


@pytest.fixture
def told(monkeypatch):
    """What /admin's errors were told."""
    said = []
    monkeypatch.setattr(mistral_voice, "_record", lambda what, detail: said.append(f"{what}: {detail}"))
    return said


def only_key(cache):
    return cache.recent(5)[0]["key"]


# --- the switch ---------------------------------------------------------------

def test_off_by_default_and_the_voice_is_the_one_it_was(monkeypatch):
    from config import Settings

    fresh = Settings()
    assert (fresh.mistral_listeners, fresh.mistral_notice) == (False,) * 2
    # The owner, 31 December 2026 (§1014).
    assert fresh.mistral_private is True
    assert (fresh.mistral_ahead_dollars, fresh.mistral_listener_dollars) == (2, 25)
    monkeypatch.setenv("MISTRAL_API_KEY", "x")
    assert not mistral_voice.for_listeners()
    assert tts.production_engines() == tts.own_engines()
    assert voice_bank.catalogue() == voice_bank.own_catalogue()
    assert voice_bank.house_slug() == voice_bank.own_house_slug()
    assert "listeners" not in mistral_voice.status()


def test_on_without_a_key_leaves_fam_its_own_voice(mistral, monkeypatch):
    monkeypatch.delenv("MISTRAL_API_KEY")
    assert tts.production_engines() == tts.own_engines()
    said = mistral_voice.status()["listeners"]
    assert said["on"] is False and "MISTRAL_API_KEY" in said["why"]


def test_on_it_is_the_one_voice_and_its_cast_is_the_bank(mistral, monkeypatch):
    switch(monkeypatch, mistral_voices="Howard, nobody, james")
    assert tts.production_engines() == (mistral_voice.ListenerVoice,)
    assert [v.id for v in tts.list_voices()] == ["mistral:howard", "mistral:james"]
    assert tts.default_voice() == "mistral:howard" and voice_bank.house_slug() == "howard"
    assert voice_bank.random_slug() in ("howard", "james")
    assert mistral_voice.status()["listeners"]["unknown_voices"] == ["nobody"]
    assert tts.engine_report()["selected"] == "mistral" and not tts.engine_report()["interim"]
    # A voice an installed app saved before the change is only an old choice.
    assert not voice_bank.known("remote:arthur-english")
    switch(monkeypatch, mistral_voices=" , ")
    assert mistral_voice.cast() == list(mistral_voice.LISTENERS_HEAR)


def test_unset_the_app_offers_the_owners_ten(mistral, monkeypatch):
    """The owner named them, 31 December 2026 (§1013), in this order."""
    monkeypatch.delenv("MISTRAL_VOICES", raising=False)
    switch(monkeypatch, mistral_voices=type(mistral_voice.settings)().mistral_voices)
    listed = TestClient(appmod.app).get("/api/voices").json()
    assert [v["label"] for v in listed["voices"]] == [
        "Howard (British)", "Harriet (British)", "Oliver, Curious (British)",
        "Oliver, Confident (British)", "Mary (British)", "David (British)",
        "Jane, Confident (British)", "Margaret (American)", "James (American)",
        "Paul, Confident (American)"]
    assert listed["selected"] == listed["default"] == "mistral:howard"


def test_staging_cannot_switch_it_on():
    import spend_guard

    assert spend_guard.FORCED["MISTRAL_LISTENERS"] == "0"
    assert "MISTRAL_API_KEY" in spend_guard.PAID_CREDENTIALS


# --- an episode ---------------------------------------------------------------

def test_an_episode_is_read_kept_and_replayed_for_nothing(mistral, own, cache):
    pcm, stats, _ = play(cache, "mistral:howard")
    assert len(pcm) > 24000 and stats.audio == "kept" and stats.usage.voice_cost > 0
    assert {b["voice_id"] for b in mistral.sent} == {"voice_3147"} and not own.read
    assert cache.audio_voices(only_key(cache)) == ["mistral:howard"]
    asked = len(mistral.sent)
    again, stats, _ = play(cache, "mistral:howard")
    assert abs(len(again) - len(pcm)) < 4800 and len(mistral.sent) == asked
    assert stats.usage.voice_cost == 0


def test_names_are_sent_as_written(mistral, own, cache, monkeypatch):
    monkeypatch.setattr("pipeline.respell", lambda text: text.replace("Siobhan", "shih-VAWN"))
    play(cache, lines=["Siobhan rowed out past the last buoy before dawn."] + LINES)
    assert any("Siobhan" in b["input"] for b in mistral.sent)


def test_a_failure_part_way_is_finished_by_fams_voice_and_not_kept(mistral, own, cache, told):
    mistral.fail = lambda n, body: 402 if n > 1 else 0
    pcm, stats, _ = play(cache)
    assert len(pcm) > 24000 and own.read and stats.audio != "kept"
    assert cache.audio_voices(only_key(cache)) == []
    assert len(told) == 1 and "no credit" in told[0]
    # The next episode does not wait for the same answer...
    asked = len(mistral.sent)
    play(cache, query="who first charted this harbour")
    assert len(mistral.sent) == asked
    # ...and a minute later Mistral reads again.
    mistral_voice._REST["until"], mistral.fail = 0.0, None
    assert play(cache, query="what the tide leaves on the quay")[1].audio == "kept"


def test_too_much_at_once_is_asked_again(mistral, own, cache):
    mistral.fail = lambda n, body: 429 if n in (1, 2) else 0
    assert play(cache)[1].audio == "kept" and not own.read


def test_with_no_spare_the_episode_stops_and_says_so(mistral, alone, cache, told):
    mistral.fail = lambda n, body: 402
    with pytest.raises(Exception, match="credit"):
        play(cache)
    assert "no other voice" in told[0]
    # It is still asked for the next one: there is nothing else to ask.
    mistral.fail = None
    assert play(cache)[1].audio == "kept"


def test_a_retired_voice_is_replaced_and_no_longer_offered(mistral, own, cache):
    mistral.fail = lambda n, body: 404 if body["voice_id"] == "voice_1786" else 0
    pcm, stats, _ = play(cache, "mistral:sky")
    assert len(pcm) > 24000 and not own.read
    assert stats.audio != "kept"      # Howard's reading, never kept as Sky's
    assert mistral_voice.cast() == ["howard"] and not voice_bank.known("sky")


def test_the_days_ceiling_hands_over_to_fams_voice(mistral, own, cache, monkeypatch):
    switch(monkeypatch, mistral_listener_dollars=0.0001)
    pcm, _, _ = play(cache)
    assert len(pcm) > 24000 and own.read and not mistral.sent


def test_an_episode_left_part_way_is_not_paid_for_whole():
    assert mistral_voice.ListenerVoice.shares_workers    # `pipeline._keep_pace`


# --- what was made before, and the way back --------------------------------------

@pytest.fixture
def served(monkeypatch, cache):
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", cache)
    return cache


@pytest.mark.parametrize("before,after", [("remote", True), ("mistral", False)])
def test_audio_made_in_the_voice_before_is_played_not_made_again(
        mistral, own, served, monkeypatch, before, after):
    """Both ways: over to Mistral, and back from it."""
    plan = plan_episode("why harbours empty at low tide", 1)
    old = f"{before}:{'arthur' if after else 'sky'}"
    if after:
        play(served, old, engine=own)
    else:
        play(served, old)
        switch(monkeypatch, mistral_listeners=False)
        monkeypatch.setattr(tts, "production_engines", tts.own_engines)
        monkeypatch.setattr(appmod, "production_engines", tts.own_engines)
    key = only_key(served)
    assert served.audio_voices(key) == [old]
    for where in ("myfam", "share", "search"):
        assert appmod._episode_voice("someone", where, plan, "") == old, where
    assert appmod._ahead_voice(key) == old       # and is not voiced ahead again
    mistral.sent.clear(), own.read.clear()
    engine = mistral_voice.ListenerVoice() if after else own
    pcm, _, _ = play(served, old, engine=engine)
    assert len(pcm) > 24000 and not mistral.sent and not own.read


def test_old_audio_that_is_gone_is_made_again_under_the_new_name(mistral, own, served):
    play(served, "remote:arthur", engine=own)
    key = only_key(served)
    served._conn().execute("DELETE FROM episode_audio")
    _, stats, pipe = play(served, "remote:arthur")
    assert stats.audio == "kept" and served.audio_voices(key) == ["mistral:sky"]


def test_an_episode_given_a_voice_that_left_draws_one_that_is_here(mistral, own, served):
    play(served, "remote:arthur", engine=own)
    key = only_key(served)
    served._conn().execute("DELETE FROM episode_audio")
    drawn = appmod._drawn_slug(key)
    assert drawn in ("sky", "howard") and served.voice_of(key) == drawn


# --- before anyone asks -----------------------------------------------------------

def test_voicing_ahead_has_an_allowance_of_its_own(mistral, own, monkeypatch):
    engine = mistral_voice.ListenerVoice()
    assert voice_ahead.always_on(engine)[0]
    switch(monkeypatch, mistral_ahead_dollars=0)
    ok, why = voice_ahead.always_on(engine)
    assert not ok and "MISTRAL_AHEAD_DOLLARS" in why
    switch(monkeypatch, mistral_ahead_dollars=0.00001)
    token = voice_schedule.CURRENT.set(voice_schedule.VoiceTurn(deadline=1.0, ahead=True))
    try:
        run(engine.synth("The tide turned at noon.", 150, "mistral:sky"))
    finally:
        voice_schedule.CURRENT.reset(token)
    assert mistral_voice.spent_ahead() > 0 and not voice_ahead.always_on(engine)[0]


def test_voicing_ahead_never_falls_back_to_a_gpu(mistral, own):
    mistral.fail = lambda n, body: 500
    token = voice_schedule.CURRENT.set(voice_schedule.VoiceTurn(deadline=1.0, ahead=True))
    try:
        with pytest.raises(mistral_voice.MistralError):
            run(mistral_voice.ListenerVoice().synth("The tide turned.", 150, "mistral:sky"))
    finally:
        voice_schedule.CURRENT.reset(token)
    assert not own.read


def test_fam_and_its_worker_share_one_days_ceiling(mistral, own, cache, monkeypatch):
    """The owner (§1014): $25 in all, not each. The worker writes the same count."""
    run(mistral_voice.say("The tide turned at noon.", "sky"))
    here = mistral_voice.spent_today()
    provider_usage.store().add({}, {(mistral_voice._day(), "voice", f"mistral:{mistral_voice.MODEL}"):
                                    (1, 0, 0, 0, 0, 24.99999, 0)})
    assert mistral_voice.spent_today() == here            # not looked at again yet
    mistral_voice._READ["at"] = time.monotonic() - mistral_voice.SHARED_SECONDS
    assert mistral_voice.spent_today() == pytest.approx(here + 24.99999)
    assert "$25 for Mistral" in mistral_voice.may_voice_ahead()[1]
    mistral.sent.clear()
    pcm, _, _ = play(cache)
    assert len(pcm) > 24000 and own.read and not mistral.sent


def test_a_count_that_cannot_be_read_forgets_nothing(mistral, monkeypatch):
    run(mistral_voice.say("The tide turned at noon.", "sky"))
    here = mistral_voice.spent_today()
    mistral_voice._READ["at"] = time.monotonic() - mistral_voice.SHARED_SECONDS
    monkeypatch.setattr(provider_usage, "store", lambda: 1 / 0)
    assert here > 0 and mistral_voice.spent_today() == here


# --- what is private ----------------------------------------------------------------

def test_a_private_search_keeps_fams_voice_or_is_refused(mistral, own, served, monkeypatch):
    switch(monkeypatch, mistral_private=False)
    woken = []
    monkeypatch.setattr(appmod, "_wake_remote_voice", lambda **k: woken.append(k))
    client = TestClient(appmod.app)

    def ask(**more):
        mistral.sent.clear(), own.read.clear(), woken.clear()
        return client.get("/api/audio", params={"q": "why is the sky blue", "minutes": 1,
                                                "fmt": "pcm", "surface": "search", **more})

    assert ask().status_code == 200 and mistral.sent and not own.read and not woken
    assert ask(q="why is the sea salt", private=1).status_code == 200
    assert own.read and not mistral.sent and woken
    monkeypatch.setattr(tts, "own_engines", lambda: ())
    # What is kept is still played: that sends nothing to anybody.
    play(served, "remote:arthur", query="why is the tide late today", engine=own)
    kept = ask(q="why is the tide late today", private=1)
    assert kept.status_code == 200 and not mistral.sent and not own.read
    refused = ask(q="why is the sea green", private=1)
    assert refused.status_code == 503 and "private" in refused.text.lower() and not mistral.sent
    switch(monkeypatch, mistral_private=True)
    assert ask(q="why is the sea green", private=1).status_code == 200 and mistral.sent


def test_the_replay_of_a_private_search_is_private(mistral, own, served, monkeypatch):
    switch(monkeypatch, mistral_private=False)
    plan = plan_episode("why harbours empty at low tide", 1)
    play(served, engine=own, voice="remote:arthur")
    assert not appmod._not_for_mistral(plan, False)
    served._conn().execute("UPDATE scripts SET origin = ?", (cache_mod.PRIVATE_ORIGIN,))
    assert appmod._not_for_mistral(plan, False)


# --- telling listeners ----------------------------------------------------------------

def test_nothing_is_said_until_the_notice_is_on():
    assert consent.current_version(consent.AI) == consent.VERSION
    assert consent.describe(None)["notice"] == consent.AI_NOTICE
    assert "Mistral" not in appmod.legal_page("privacy", "help@example.com")


@pytest.mark.parametrize("private", [False, True])
def test_the_notice_comes_before_the_switch_and_asks_everybody_again(monkeypatch, private):
    was = {scope: consent.current_version(scope) for scope in (consent.AI, consent.TERMS)}
    yes = {"allowed": True, "version": was[consent.AI], "at": 1.0}
    switch(monkeypatch, mistral_notice=True, mistral_private=private)
    assert not mistral_voice.for_listeners()          # nothing has changed yet
    for scope, version in was.items():
        assert consent.current_version(scope) == version + (2 if private else 1)
    shown = consent.describe(yes)
    assert not shown["given"] and "Mistral reads" in shown["notice"]["body"]
    assert consent.describe_terms({**yes, "version": was[consent.TERMS]})["accepted"] is False
    page = appmod.legal_page("privacy", "help@example.com")
    assert page.count("Mistral") == 2 and appmod.MISTRAL_PRIVACY_UPDATED in page
    for text in (page, shown["notice"]["body"]):
        assert ("never sent a private search" in text) is (not private)
        assert ("private searches and attached files included" in text) is private
        assert "{" not in text.split("<main>")[-1]


def test_switched_on_without_the_notice_the_policy_is_true_anyway(mistral):
    assert "Mistral" in appmod.legal_page("privacy", "") and consent.told_of_mistral() == 2


# --- RunPod gone (§1015) ---------------------------------------------------------------

def test_with_no_voice_of_its_own_fam_asks_runpod_for_nothing(mistral, monkeypatch):
    """Its settings still there, as they are after the endpoint is deleted."""
    switch(monkeypatch, voice_backend="none", runpod_endpoint_id="gone", mistral_private=True)
    for settings in (tts.settings, appmod.settings):
        monkeypatch.setitem(settings.__dict__, "voice_backend", "none")
    assert tts.own_engines() == () and mistral_voice.spare() == (None, None)
    assert tts.production_engines() == (mistral_voice.ListenerVoice,)
    assert "remote" not in tts.engine_report()
    listeners = mistral_voice.status()["listeners"]
    assert listeners["spare"] is False and listeners["spare_wanted"] is False
    page = appmod.legal_page("privacy", "")
    assert "RunPod" not in page and page.count("<tr>") == page.count("</tr>") and "Mistral" in page
    switch(monkeypatch, mistral_listeners=False)
    assert tts.production_engine() is None and tts.engine_report()["interim"]


def test_one_refusal_does_not_stop_a_listener_with_nothing_behind(mistral, alone, cache):
    mistral.fail = lambda n, body: 403 if n == 2 else 0
    assert play(cache)[1].audio == "kept"


# --- Mistral's filter (§1020) ----------------------------------------------------------

REFUSED = LINES[1]


@pytest.fixture
def noted(monkeypatch):
    import pipeline_errors

    rows = []
    monkeypatch.setattr(pipeline_errors, "record", lambda *a, **k: rows.append(a))
    return rows


@pytest.mark.parametrize("lines", (LINES, [LINES[0], f"{LINES[1]}", LINES[2], "And that was that."]))
def test_only_the_refused_line_is_left_out(mistral, alone, cache, noted, lines):
    mistral.refuse = "settled on the mud"
    pcm, stats, _ = play(cache, lines=lines)
    assert pcm and stats.audio == "kept"
    answered = " ".join(b["input"] for b in mistral.sent if mistral.refuse not in b["input"])
    for line in lines:
        assert (line in answered) == (line != REFUSED)
    # The kept script is whole, and each line has its place in the audio.
    assert stats.script == lines and len(stats.starts) == len(lines)
    assert stats.starts == sorted(stats.starts)
    assert stats.starts[1] == pytest.approx(stats.starts[2], abs=0.7)
    said = [r for r in noted if r[1] == "a line was left out of an episode"]
    assert len(said) == 1 and "hate and discrimination" in said[0][2] and "mud" in said[0][2]
    listeners = mistral_voice.status()["listeners"]
    assert listeners["left_out"] == 1 and listeners["failed"] == 0
    # Mistral is well: voicing ahead is not made to wait.
    assert mistral_voice.may_voice_ahead()[0]
    before = len(mistral.sent)
    assert play(cache, lines=lines)[1].audio == "stored" and len(mistral.sent) == before


def test_the_same_words_are_not_asked_twice(mistral, alone):
    mistral.refuse = "mud"
    with pytest.raises(mistral_voice.MistralError) as told:
        run(mistral_voice.say(REFUSED, "sky", (0.0, 0.0)))
    assert told.value.refused == "hate and discrimination" and len(mistral.sent) == 1


def test_with_a_voice_behind_it_that_voice_reads_the_line(mistral, own, cache):
    mistral.refuse = "mud"
    stats = play(cache)[1]
    assert any("mud" in text for text, _ in own.read) and stats.audio != "kept"
    assert mistral_voice.status()["listeners"]["left_out"] == 0


def test_an_episode_all_refused_has_no_speech(mistral, alone, cache, noted):
    mistral.refuse = " "
    pcm, stats, _ = play(cache)
    assert not pcm and stats.sentences == 0 and stats.audio != "kept"


def test_a_private_searchs_words_are_not_noted(mistral, alone, noted):
    import cache as cache_mod_

    mistral.refuse = "mud"
    pipe = PodcastPipeline(generator=Writer(LINES), cache=None, voice="mistral:sky",
                           engine=mistral_voice.ListenerVoice())
    pipe.origin = cache_mod_.PRIVATE_ORIGIN

    async def go():
        return [c async for c in pipe.stream_pcm(plan_episode("my own question", 1), GenerationStats())]

    assert run(go())
    said = [r for r in noted if r[1] == "a line was left out of an episode"]
    assert said and "mud" not in str(said) and "my own question" not in str(said)


# --- /admin and health ------------------------------------------------------------------

def test_the_page_says_who_reads_and_what_is_wrong(mistral, alone, monkeypatch):
    monkeypatch.setattr(appmod, "_require_admin", lambda request: None)
    monkeypatch.setattr(worker_role, "report", lambda: {"worker": {"alive": True, "voice": "remote"}})
    said = TestClient(appmod.app).get("/api/admin/voice/hosted").json()["listeners"]
    assert said["on"] and said["voices"] == ["Sky", "Howard"] and said["worker_differs"]
    assert said["spare"] is False and said["private"] is True and said["notice"] is False


def test_the_worker_says_which_voice_it_speaks_with(monkeypatch, tmp_path):
    monkeypatch.setattr(worker_role, "role", lambda: "web")
    worker_role.reset(worker_role.BeatStore(str(tmp_path / "w.db")))
    try:
        worker_role.store().beat("worker", time.time(), "abc", {"weather": "boom",
                                                                worker_role.VOICE: "remote"})
        said = worker_role.report()["worker"]
        assert said["voice"] == "remote" and said["stopped_loops"] == {"weather": "boom"}
    finally:
        worker_role.reset(None)


def test_every_voice_named_is_one_of_mistrals_shape():
    for slug, voice in mistral_voice.VOICES.items():
        assert slug == voice["name"].lower().replace(", ", "-") and voice["id"] and voice["about"]
