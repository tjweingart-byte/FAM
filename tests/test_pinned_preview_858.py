"""§858: tonight's Warriors-Nuggets preview, hand-written and pinned.

The owner, 12.10: "Write a script for the warriors nuggets preview tonight
in here, and have it ... be generated in the app when someone clicks on it.
This is a one time thing but should be used for this game". A game card's
question is the story composer's, worded anew each refresh, so the words
are found by the names a question holds, inside `pipeline.key_for`, until
tip-off - never after, and never for a follow-up.
"""
from __future__ import annotations

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import house_episodes as house  # noqa: E402
import pipeline  # noqa: E402
import score_guard  # noqa: E402
from script_generator import plan_episode  # noqa: E402

EP = house.WARRIORS_NUGGETS_1210
BEFORE = EP.until - 3600
AFTER = EP.until + 1


def test_any_wording_naming_both_teams_is_pinned_before_tip_off():
    for q in ("Nuggets vs Warriors tonight", "Golden State Warriors host the Denver Nuggets: what to watch",
              "how Jokic and the Nuggets match up with the Warriors' small lineup",
              "warriors nuggets preview"):
        assert house.pinned(q, now=BEFORE) is EP, q


def test_one_team_a_follow_up_or_after_tip_off_is_not():
    assert house.pinned("Warriors injury news", now=BEFORE) is None
    assert house.pinned("Nuggets Warriors", context="the Jokic part", now=BEFORE) is None
    assert house.pinned("Nuggets Warriors tonight", now=AFTER) is None
    assert house.pinned("Denverite warriors", now=BEFORE) is None  # whole words only
    # The review's (§857): common words and other questions about the two.
    for q in ("chicken curry recipe in Denver", "curry chicken nuggets",
              "Hawaii Warriors vs Denver Pioneers", "Denver Broncos vs Golden State",
              "Jokic vs Curry career comparison",
              "Who won the Warriors Nuggets game on October 26",
              "Warriors Nuggets trade rumors"):
        assert house.pinned(q, now=BEFORE) is None, q


def test_the_key_a_tap_finds_is_the_pinned_episodes(monkeypatch):
    monkeypatch.setattr(house, "pinned",
                        lambda q, c="", now=None: EP if "nuggets" in q.lower() and not c else None)
    mine = asyncio.run(pipeline.key_for(plan_episode(EP.query, EP.minutes)))
    tap = asyncio.run(pipeline.key_for(plan_episode("Nuggets and Warriors meet tonight", 1.5)))
    assert tap == mine == pipeline.plain_key_for(plan_episode("Denver Nuggets at Warriors", 5))
    other = asyncio.run(pipeline.key_for(plan_episode("Lakers and Jazz tonight", 1.5)))
    assert other != mine


def test_it_is_put_until_tip_off_and_never_after():
    class Cache:
        def __init__(self):
            self.rows = {}

        def get(self, key):
            return None

        def put(self, key, sentences, ttl, query, *a, **k):
            self.rows[query] = ttl

    cache = Cache()
    asyncio.run(house.ensure_pinned(cache, now=BEFORE))
    assert cache.rows == {EP.query: 3600}
    cache = Cache()
    asyncio.run(house.ensure_pinned(cache, now=AFTER))
    assert cache.rows == {}
    # The website's three are put as before, never this one.
    cache = Cache()
    asyncio.run(house.ensure(cache, now=BEFORE))
    assert EP.query not in cache.rows and house.WHAT_IS_FAM.query in cache.rows


def test_the_script_says_no_score_a_guard_would_question_and_no_result():
    text = " ".join(EP.sentences)
    # The short cut (§861) says October's win as a margin, not a score.
    assert score_guard.scores_in(text) == []
    for banned in ("will win", "should win", "expect them to win", "healthy"):
        assert banned not in text.lower()


def test_the_short_cut_is_about_a_minute_and_replaces_the_long_one(tmp_path):
    """The owner heard the first cut at 2:30 and asked for 1:00-1:15 (§861):
    at the heard pace (441 words in 150 s) that is 176-220 words. The key is
    unchanged (same query, same minutes), so the boot after a deploy finds
    the long script under it, puts the short one over it, and the cache
    archives the old row with its audio."""
    words = len(" ".join(EP.sentences).split())
    assert 176 <= words <= 220, words
    assert EP.minutes == 3.0  # the pinned key, unchanged
    import dataclasses
    import time

    from cache import SqliteScriptCache

    # Real clocks: the cache reads them, so the pin is moved past today.
    ep = dataclasses.replace(EP, until=time.time() + 3600)
    cache = SqliteScriptCache(str(tmp_path / "scripts.db"))
    key = asyncio.run(pipeline.key_for(plan_episode(EP.query, EP.minutes)))
    cache.put(key, ["The long cut."], 3600, EP.query)
    out = asyncio.run(house.ensure(cache, episodes=(ep,)))
    assert out == {EP.query: "written"}
    assert list(cache.get(key)) == list(EP.sentences)


def test_the_preview_is_spoken_in_filip_s_voice(tmp_path, monkeypatch):
    """The owner, 12.10: "it should be in Filip's voice" (§863). A row put
    before in another voice is switched, whether its words changed or not,
    and the next play voices it afresh (audio is kept per voice)."""
    import dataclasses
    import time

    import voice_bank
    from cache import SqliteScriptCache

    monkeypatch.setattr(voice_bank, "catalogue", lambda: [
        voice_bank.BankVoice("nova", "Nova"),
        voice_bank.BankVoice("filip-warm", "Filip")])
    assert voice_bank.find("filip") == "filip-warm"
    assert voice_bank.find("Filip-warm") == "filip-warm"
    assert voice_bank.find("nobody") == ""
    assert EP.voice == "filip"

    ep = dataclasses.replace(EP, until=time.time() + 3600)
    key = asyncio.run(pipeline.key_for(plan_episode(EP.query, EP.minutes)))
    # The long cut, in another voice: re-written, and in Filip's.
    cache = SqliteScriptCache(str(tmp_path / "a.db"))
    cache.put(key, ["The long cut."], 3600, EP.query, voice="nova")
    assert asyncio.run(house.ensure(cache, episodes=(ep,))) == {EP.query: "written"}
    assert cache.voice_of(key) == "filip-warm"
    # These words already, in another voice: only the voice changes.
    cache = SqliteScriptCache(str(tmp_path / "b.db"))
    cache.put(key, list(EP.sentences), 3600, EP.query, voice="nova")
    assert asyncio.run(house.ensure(cache, episodes=(ep,))) == {EP.query: "revoiced"}
    assert cache.voice_of(key) == "filip-warm"
    assert asyncio.run(house.ensure(cache, episodes=(ep,))) == {EP.query: "kept"}


def test_a_voice_the_bank_lacks_draws_one(tmp_path, monkeypatch):
    import dataclasses
    import time

    import voice_bank
    from cache import SqliteScriptCache

    monkeypatch.setattr(voice_bank, "catalogue", lambda: [voice_bank.BankVoice("nova", "Nova")])
    ep = dataclasses.replace(EP, until=time.time() + 3600)
    cache = SqliteScriptCache(str(tmp_path / "c.db"))
    assert asyncio.run(house.ensure(cache, episodes=(ep,))) == {EP.query: "written"}
    key = asyncio.run(pipeline.key_for(plan_episode(EP.query, EP.minutes)))
    assert cache.voice_of(key) == "nova"


def test_a_search_landing_on_the_preview_hears_filip(monkeypatch):
    """A search that picked no voice plays the house's named voice (§863),
    as a game card's tap does; one that picked a voice keeps it."""
    import app
    import voice_bank

    monkeypatch.setattr(voice_bank, "catalogue", lambda: [
        voice_bank.BankVoice("nova", "Nova"), voice_bank.BankVoice("filip-warm", "Filip")])
    monkeypatch.setattr(app, "_voice_engine", lambda: "remote")
    monkeypatch.setattr(app, "_chosen_voice", lambda user: "nova")
    monkeypatch.setattr(house, "pinned", lambda q, c="", now=None: EP)
    plan = plan_episode("warriors nuggets tonight", 3.0)
    assert app._episode_voice("u", "search", plan, "", False) == "remote:filip-warm"
    assert app._episode_voice("u", "search", plan, "remote:nova", True) == "remote:nova"


def test_a_share_of_the_game_names_the_short_cut(tmp_path, monkeypatch):
    """The owner, 12.10: "when I send the episode it is still the 2 minute
    30 second version" (§864). A share of a question pinned to the preview
    names the copy kept now - even when the sender sends an older copy's id
    or the link already named one - so the link, sent again, plays it."""
    import dataclasses
    import time

    import app
    import topics
    from cache import SqliteScriptCache

    cache = SqliteScriptCache(str(tmp_path / "s.db"))
    monkeypatch.setattr(app, "SCRIPT_CACHE", cache)
    ep = dataclasses.replace(EP, until=time.time() + 3600)
    monkeypatch.setattr(house, "pinned", lambda q, c="", now=None: ep)
    key = asyncio.run(pipeline.key_for(plan_episode(EP.query, EP.minutes)))
    cache.put(key, ["The long cut."], 3600, EP.query, sourced_at=time.time() - 600)
    old = f"{key}.{int(cache.sourced_at(key))}"
    asyncio.run(house.ensure(cache, episodes=(ep,)))
    now_id = f"{key}.{int(cache.sourced_at(key))}"
    assert now_id != old
    q = topics.game_query({"away": "Denver Nuggets", "home": "Golden State Warriors",
                           "state": "scheduled"}, "NBA")
    for sent in ("", old, now_id):
        assert app._shared_episode(q, 3, sent, "u") == now_id


def test_audio_voiced_from_other_words_is_never_played(tmp_path):
    """The owner, 12.10: a sent preview played 2:30 (§868). The row held the
    short cut's words but the long cut's audio was still filed under its key
    in that voice, and was played for it. Audio whose words are not the
    script's is not this episode's: not offered, not played, voiced again."""
    import cache as cache_mod
    from cache import MemoryScriptCache, SqliteScriptCache

    pcm = b"\x01\x00" * 24000
    for cache in (SqliteScriptCache(str(tmp_path / "a.db")), MemoryScriptCache()):
        cache.put("k" * 64, list(EP.sentences), 3600, EP.query, voice="filip")
        # Kept beside the row (SQLite reports it unkept), but never played.
        cache.put_audio("k" * 64, "filip", 24000, pcm,
                        ["Stephen Curry plays at home tonight at Chase Center at ten o'clock Eastern."],
                        [0.0])
        assert not cache.has_audio("k" * 64, "filip", 24000)
        assert cache.get_audio("k" * 64, "filip", 24000) is None
        # Its own words, or the first of them (a voice that ended early): played.
        assert cache.put_audio("k" * 64, "filip", 24000, pcm, list(EP.sentences[:2]), [0.0, 1.0])
        assert cache.has_audio("k" * 64, "filip", 24000)
        assert cache.get_audio("k" * 64, "filip", 24000) is not None
    assert cache_mod._other_words('["a b"]', "") is False


def test_the_long_cut_s_audio_is_refused_though_it_opens_the_same(tmp_path):
    """The owner, 12.11: still 2:30 after §868 (§869). The check read the
    first 80 characters, and both cuts open "Stephen Curry plays at home
    tonight for the first time since he tore his right oblique" - so the long
    cut's audio passed as the short one's. The whole text is compared."""
    from cache import MemoryScriptCache, SqliteScriptCache

    long_cut = [EP.sentences[0].rstrip(".") + " at Chase Center at ten o'clock"
                " Eastern, seven Pacific.", "Denver comes in at 12 and 9."]
    assert long_cut[0][:80] == EP.sentences[0][:80]
    pcm = b"\x01\x00" * 24000
    for cache in (SqliteScriptCache(str(tmp_path / "b.db")), MemoryScriptCache()):
        cache.put("k" * 64, list(EP.sentences), 3600, EP.query, voice="filip")
        cache.put_audio("k" * 64, "filip", 24000, pcm, long_cut, [0.0, 1.0])
        assert not cache.has_audio("k" * 64, "filip", 24000)
        assert cache.get_audio("k" * 64, "filip", 24000) is None
        cache.put_audio("k" * 64, "filip", 24000, pcm, list(EP.sentences),
                        [float(i) for i in range(len(EP.sentences))])
        assert cache.has_audio("k" * 64, "filip", 24000)


def test_a_send_names_the_copy_the_sender_is_hearing(tmp_path, monkeypatch):
    """The owner, 12.10 (§868): "Every time an episode is sent it should be
    the version someone is listening to at that time." An id in the sender's
    own history is sent whatever question it was kept under; one they never
    heard is not."""
    import time

    import app
    from cache import SqliteScriptCache

    cache = SqliteScriptCache(str(tmp_path / "h.db"))
    monkeypatch.setattr(app, "SCRIPT_CACHE", cache)
    monkeypatch.setattr(house, "pinned", lambda q, c="", now=None: None)
    cache.put("a" * 64, ["The episode they heard."], 3600, "some other wording",
              sourced_at=time.time() - 60)
    heard = f"{'a' * 64}.{int(cache.sourced_at('a' * 64))}"
    history = {"me": [{"episode": heard, "query": "some other wording"}]}
    monkeypatch.setattr(app.SAVED, "history", lambda user, limit=50: history.get(user, []))
    assert app._shared_episode("what the card asked", 3, heard, "me") == heard
    assert app._shared_episode("what the card asked", 3, heard, "stranger") == ""
