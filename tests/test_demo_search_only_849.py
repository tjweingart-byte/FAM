"""In a table demo only a search makes an episode (PROBLEMS.md §849).

The owner, 12.10: "none of the episodes that come up should generate audio,
and the RunPod worker should not be touched until the episode is searched.
The trending episodes should be cached episodes that are clickable and
don't newly hit RunPod. If there aren't enough of those that's ok, and
there can be dummy episodes."
"""
from __future__ import annotations

import os
import pathlib
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import daily_edition
from tests.test_table_demo_847 import TOPICS, WEB, _start
from tests.test_waitlist import world  # noqa: F401 (fixture)

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _woken(world, monkeypatch):
    calls = []
    monkeypatch.setattr(world, "_wake_remote_voice",
                        lambda force=False: calls.append(force))
    return calls


def test_arriving_and_browsing_never_wake_the_voice(world, monkeypatch):
    calls = _woken(world, monkeypatch)
    client, _ = _start(world)
    assert client.get("/api/auth/me", headers=WEB).json()["demo"]
    assert client.get("/api/myfam", headers=WEB).status_code == 200
    assert client.get("/api/mixes", headers=WEB).status_code == 200
    assert calls == []


def test_every_demo_tile_says_whether_it_would_play(world):
    client, _ = _start(world)
    feed = client.get("/api/myfam", headers=WEB).json()
    tiles = [t for s in feed["sections"] for t in s["topics"]]
    assert tiles and all("playable" in t for t in tiles)
    # Nothing has been voiced in this world, so nothing is offered to play.
    assert not any(t["playable"] for t in tiles)


def test_a_tile_with_no_kept_audio_is_refused_before_the_voice(world, monkeypatch):
    calls = _woken(world, monkeypatch)
    client, _ = _start(world)
    feed = client.get("/api/myfam", headers=WEB).json()
    tile = next(s for s in feed["sections"] if s["key"] == "from_history")["topics"][0]
    r = client.get("/api/audio", params={"q": tile["query"], "minutes": 1, "fmt": "pcm",
                                         "surface": "myfam", "topic_id": tile["id"]},
                   headers=WEB)
    assert r.status_code == 403 and r.headers.get("X-FAM-Refused-By") == "demo"
    assert world.DEMO_GATE_MESSAGE in r.text
    # A playlist's episode is the same: a list on a screen.
    r = client.get("/api/audio", params={"q": TOPICS[1], "minutes": 1, "fmt": "pcm",
                                         "surface": "dailyfam"}, headers=WEB)
    assert r.status_code == 403 and r.headers.get("X-FAM-Refused-By") == "demo"
    assert calls == []


def test_a_search_is_the_one_thing_that_speaks(world, monkeypatch):
    calls = _woken(world, monkeypatch)
    client, _ = _start(world)
    r = client.get("/api/audio", params={"q": "why is sourdough sour", "minutes": 1,
                                         "fmt": "pcm", "surface": "search"}, headers=WEB)
    assert r.status_code == 200, (r.status_code, r.text[:200])
    assert calls == [True]


def test_the_gate_reads_what_was_asked_not_what_it_was_called(world, monkeypatch):
    class Req:  # the fields the gate reads
        class state:
            class listener:
                demo = True
                user_id = "d1"
    searched = []
    monkeypatch.setattr(world.ACCOUNTS, "demo_searched", lambda user: bool(searched))
    gated = world._demo_play_gated
    assert not gated(Req, "search", "", "", False)
    assert gated(Req, "myfam", "int-nvidia", "", False)
    assert gated(Req, "search", "int-nvidia", "", False)  # a tile called a search
    assert gated(Req, "dailyfam", "", "", False)
    assert gated(Req, "explore", "", "", True)  # a replay: kept audio or nothing
    # Go Deeper: only once this demo has searched.
    assert gated(Req, "other", "", "the episode above", False)
    searched.append(1)
    assert not gated(Req, "other", "", "the episode above", False)
    Req.state.listener.demo = False
    assert not gated(Req, "myfam", "int-nvidia", "", False)


def test_go_deeper_waits_for_the_search(world, monkeypatch):
    """A Go Deeper under a kept Trending tile would write and speak with no
    search (the §849 review); it is refused until the demo has searched."""
    calls = _woken(world, monkeypatch)
    client, _ = _start(world)
    deeper = {"q": "what happens next", "minutes": 1, "fmt": "pcm",
              "surface": "other", "context": "an episode that was playing"}
    r = client.get("/api/audio", params=deeper, headers=WEB)
    assert r.status_code == 403 and r.headers.get("X-FAM-Refused-By") == "demo"
    assert calls == []
    assert client.get("/api/audio", params={"q": "why is sourdough sour", "minutes": 1,
                                            "fmt": "pcm", "surface": "search"},
                      headers=WEB).status_code == 200
    assert client.get("/api/audio", params=deeper, headers=WEB).status_code == 200


def test_nothing_is_warmed_for_a_demo(world, monkeypatch):
    warmed = []
    monkeypatch.setattr(world.prefetch, "schedule_cycle",
                        lambda *a, **k: warmed.append(a[0]))
    client, _ = _start(world)
    assert client.get("/api/myfam", headers=WEB).status_code == 200
    assert warmed == []


def test_a_demo_playlist_is_never_written_ahead(world, monkeypatch):
    scheduled = []
    monkeypatch.setattr(daily_edition, "schedule_mix",
                        lambda *a, **k: scheduled.append("mix"))
    monkeypatch.setattr(daily_edition, "schedule_open",
                        lambda *a, **k: scheduled.append("open"))
    monkeypatch.setattr(daily_edition, "NEVER_AHEAD", world.ACCOUNTS.demo_ids)
    client, _ = _start(world)
    user = client.get("/api/auth/me").json()["user_id"]
    mix = world.MIXES.list_for_user(user)[0]
    world._write_mix_ahead(mix)
    assert world._write_mix_on_open(mix) is False
    assert scheduled == []
    assert daily_edition.is_active(mix) is False
    assert daily_edition.subjects(world.MIXES, include_dormant=True) == [] or all(
        mix.id not in row.get("mixes", []) for row in
        daily_edition.subjects(world.MIXES, include_dormant=True))


def test_the_clients_refuse_the_tap_themselves():
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert "if(isDemoSession()) return t.playable !== true;" in page
    assert page.count("playRefused(") >= 5
    model = (ROOT / "ios/FAM/FAM/AppModel.swift").read_text(encoding="utf-8")
    assert model.count("isDemo && ") >= 2 and "demoOnlySearch" in model
    assert "case card, league, cardTitle, cardAngle, logos, playable" in (
        ROOT / "ios/FAM/FAM/API.swift").read_text(encoding="utf-8")
