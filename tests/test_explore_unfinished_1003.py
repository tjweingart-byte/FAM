"""An episode left part way in Explore is in Recently listened (§1003)."""
import asyncio
import time
from pathlib import Path

import pytest

import app as appmod
import saved as saved_mod

ROOT = Path(__file__).resolve().parent.parent
INDEX = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
IOS = ROOT / "ios" / "FAM" / "FAM"


@pytest.fixture
def store(tmp_path):
    return saved_mod.SavedStore(str(tmp_path / "saved.db"))


def _left(store, now=0.0):
    return [r["query"] for r in store.left_unlisted("u", now=now)]


def test_only_what_the_history_does_not_hold(store):
    store.note_progress("u", "explore one", 1.5, 40, title="One", duration=90, episode="a@1")
    store.note_listen("u", "tile", 1.5, "myfam", episode="b@1")
    store.note_progress("u", "tile", 1.5, 40, episode="b@1")
    store.note_progress("other", "theirs", 1.5, 40, episode="c@1")
    store.note_progress("u", "no episode named", 1.5, 40)
    rows = store.left_unlisted("u")
    assert [(r["query"], r["surface"], r["seconds"], r["duration"], r["title"]) for r in rows] == [
        ("explore one", "explore", 40.0, 90.0, "One")]
    # The history itself is as it was: other readers of it see no Explore.
    assert [r["query"] for r in store.history("u")] == ["tile"]


def test_another_episode_of_the_same_question_is_its_own_row(store):
    store.note_listen("u", "q", 1.5, "myfam", episode="k@1")
    store.note_progress("u", "q", 1.5, 40, episode="k@2")
    assert _left(store) == ["q"]


def test_it_leaves_once_finished_and_after_two_weeks(store):
    store.note_progress("u", "q", 1.5, 40, duration=90, episode="k@1")
    assert _left(store) == ["q"]
    assert _left(store, now=time.time() + 15 * 86400) == []
    store.note_progress("u", "q", 1.5, 90, duration=90, episode="k@1")
    assert _left(store) == []


def test_explore_is_still_refused_by_the_history(store):
    assert store.note_listen("u", "q", 1.5, "explore", episode="k@1") is False


@pytest.fixture
def route(store, monkeypatch):
    kept = {"a@1": "a", "b@1": "b", "gone_down@1": "gone_down"}

    class Cache:
        pinned = []

        def resolve_episode(self, episode):
            return kept.get(episode, "")

        def keep_until(self, key, until):
            self.pinned.append(key)
            return True

    cache = Cache()
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", cache)
    monkeypatch.setattr(appmod, "SAVED", store)
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_require_account", lambda request: "u")
    monkeypatch.setattr(appmod, "_listener", lambda request: "u")
    monkeypatch.setattr(appmod, "_remembers", lambda request: True)
    monkeypatch.setattr(appmod, "_episode_removed", lambda user, query, minutes: query == "taken down")
    monkeypatch.setattr(appmod, "parse_episode_id", lambda e: (e.partition("@")[0], 1))
    monkeypatch.setattr(appmod.EVENTS, "note_progress", lambda *a, **k: None)
    monkeypatch.setattr(appmod.episode_quality, "note_listen", lambda *a, **k: None)
    return cache


def test_the_route_adds_what_can_still_be_played(store, route):
    now = time.time()
    store.note_listen("u", "tile", 1.5, "myfam", at=now - 100, episode="b@1")
    store.note_progress("u", "explore one", 1.5, 40, at=now - 50, episode="a@1")
    store.note_progress("u", "not kept", 1.5, 40, at=now - 40, episode="z@1")
    store.note_progress("u", "taken down", 1.5, 40, at=now - 30, episode="gone_down@1")
    read = lambda surface: [r["query"] for r in asyncio.run(
        appmod.history_read(None, surface=surface))["items"]]
    assert read("") == ["explore one", "tile"]   # newest first, the two together
    assert read("myfam") == ["tile"]
    assert read("dailyfam") == []


def test_a_place_keeps_its_episode(route):
    def left_at(seconds):
        route.pinned.clear()
        asyncio.run(appmod.progress_write(appmod.ProgressRequest(
            query="explore one", minutes=1.5, seconds=seconds, episode="a@1"), None))
        return list(route.pinned)

    assert left_at(40) == ["a"]
    assert left_at(5) == []        # barely begun: no place, nothing to keep


def test_both_apps_replay_it_unwritten():
    play = INDEX.split("  function playHistory(", 1)[1].split("\n  }\n", 1)[0]
    assert 'cachedOnly: item.surface === "explore"' in play
    assert 'cachedOnly: h.surface === "explore"' in INDEX     # swiped into the queue
    swift = (IOS / "YourFAM.swift").read_text(encoding="utf-8")
    made = swift.split("func historyEpisode(", 1)[1].split("\n    }\n", 1)[0]
    assert 'ep.cachedOnly = item.surface == "explore"' in made
    for src in (INDEX, (IOS / "Views" / "Shelves.swift").read_text(encoding="utf-8")):
        assert "Explore & more" in src
