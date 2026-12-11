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
