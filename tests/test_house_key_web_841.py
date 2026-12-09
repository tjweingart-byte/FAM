"""The website kept playing an old "What Is FAM" after a new one was voiced
(PROBLEMS.md §841).

`house_episodes.ensure` records each house episode's key in `KEYS`, and the
website read the key from there. Since §795 `ensure` runs only on the
worker, so the process serving the website never had a key, fell back to
the title, found the link it had already made and never re-pointed it. The
key is now computed in any process (`house_episodes.key_of`), by the same
line a tap computes it with (`pipeline.plain_key_for`).
"""
from __future__ import annotations

import asyncio
import dataclasses
import time

from fastapi.testclient import TestClient

import app as appmod
import house_episodes
import pipeline
from script_generator import plan_episode
from tests.test_website_732 import _setting, site  # noqa: F401 - the fixture


def test_the_plain_key_is_the_key_a_tap_finds():
    for ep in house_episodes.EPISODES:
        plan = plan_episode(ep.query, ep.minutes)
        assert pipeline.plain_key_for(plan) == asyncio.run(pipeline.key_for(plan))


def test_the_key_is_known_where_ensure_never_ran(site):  # noqa: F811
    shares, store = site
    asyncio.run(house_episodes.ensure(store))
    recorded = dict(house_episodes.KEYS)
    house_episodes.KEYS.clear()
    for ep in house_episodes.EPISODES:
        assert house_episodes.key_of(ep) == recorded[ep.query]


def test_a_model_named_key_is_not_guessed(monkeypatch):
    house_episodes.KEYS.clear()
    monkeypatch.setattr(pipeline, "settings",
                        dataclasses.replace(pipeline.settings, cache_semantic_key=True))
    assert house_episodes.key_of(house_episodes.WHAT_IS_FAM) == ""


def test_the_web_process_moves_the_link_to_the_new_words_once_voiced(site, monkeypatch):  # noqa: F811
    # As production runs it: the worker puts the words, the web process
    # serves the page and has never run `ensure`.
    shares, store = site
    ep = house_episodes.WHAT_IS_FAM
    asyncio.run(house_episodes.ensure(store))
    key = house_episodes.KEYS[ep.query]
    store.put_audio(key, "v", 24000, b"\0\0" * 2400, list(ep.sentences), [0.0])
    _setting(monkeypatch, "What Is FAM")
    c = TestClient(appmod.app)
    first = c.get("/api/waitlist/episodes").json()["episodes"][0]

    # The worker puts new words, and they are voiced.
    new = dataclasses.replace(ep, sentences=("New words one.", "New words two."))
    monkeypatch.setattr(house_episodes, "EPISODES", (new,))
    time.sleep(1.1)  # an episode's id is its key and the second it was sourced
    assert asyncio.run(house_episodes.ensure(store)) == {"what is FAM": "written"}
    store.put_audio(key, "v", 24000, b"\0\0" * 2400, list(new.sentences), [0.0, 1.0])

    house_episodes.KEYS.clear()  # the web process never ran `ensure`
    appmod._WEBSITE_MEMO.clear()
    after = c.get("/api/waitlist/episodes").json()["episodes"][0]
    assert after["id"] == first["id"], "the same link"
    assert after["episode"] != first["episode"]
    assert store.get(store.resolve_episode(after["episode"]), current=False) == list(new.sentences)
