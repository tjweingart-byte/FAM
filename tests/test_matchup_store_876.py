"""The matchup pages' figures kept in MongoDB Atlas (§876).

The owner, 12.11: "this information should be loaded into the backend
database (mongoDB atlas), and can be pulled from there". A fake collection
stands in for Atlas; nothing here reaches a network."""
from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

import balldontlie
import balldontlie_scores as bs
import matchup
import matchup_store

ROOT = Path(__file__).resolve().parent.parent

NBA_PLAYERS = [{"id": 1, "first_name": "Nikola", "last_name": "Jokic", "position": "C",
                "jersey_number": "15", "team": {"id": 8}}]
NBA_AVG = [{"player": {"id": 1}, "stats": {"pts": 29.1, "reb": 12.0, "ast": 10.1, "gp": 20}}]
NBA_TEAM = {"team": {"id": 8}, "stats": {"pts": 120.0}}


class _Client:
    def __init__(self):
        self.asked = []

    def spare(self):
        return 500

    async def get(self, league, kind, path, params, timeout=4.0):
        self.asked.append(path)
        if path == "standings":
            return {"data": [{"team": {"id": 8}, "wins": 12, "losses": 9},
                             {"team": {"id": 10}, "wins": 12, "losses": 10}]}
        if path == "players/active":
            return {"data": NBA_PLAYERS}
        if path == "season_averages/general":
            return {"data": NBA_AVG}
        if path == "team_season_averages/general":
            return {"data": [NBA_TEAM]}
        return {"data": []}


class _Cursor(list):
    def limit(self, n):
        return _Cursor(self[:n])


class _Collection:
    """What `matchup_store` asks of a pymongo collection."""

    def __init__(self):
        self.docs: dict = {}
        self.indexes = []
        self.finds = 0

    def replace_one(self, where, doc, upsert=False):
        self.docs[where["_id"]] = dict(doc)

    def create_index(self, *a, **k):
        self.indexes.append((a, k))

    def find(self, query):
        self.finds += 1

        def match(doc):
            for field, want in query.items():
                have = doc.get(field)
                if isinstance(want, dict) and "$gt" in want:
                    if not (have is not None and have > want["$gt"]):
                        return False
                elif isinstance(want, dict) and "$in" in want:
                    if have not in want["$in"]:
                        return False
                elif have != want:
                    return False
            return True
        return _Cursor(d for d in self.docs.values() if match(d))


@pytest.fixture()
def atlas(monkeypatch):
    for name, value in (("TEAMS_HELD", {}), ("GAMES", {}), ("PITCHERS", {}),
                        ("NFL_DEFENSE", {}), ("_GAMES_KEPT", {}), ("_STANDINGS_KEPT", {})):
        monkeypatch.setattr(matchup, name, value)
    monkeypatch.setattr(bs, "STANDINGS", {})
    monkeypatch.setattr(bs, "TEAMS", {})
    monkeypatch.setattr(matchup, "enabled", lambda: True)
    collection = _Collection()
    monkeypatch.setattr(matchup_store, "THREADED", False)
    matchup_store.reset()
    matchup_store.use({"matchup": collection})
    yield collection
    matchup_store.reset()


def _forget(monkeypatch):
    """A redeploy: memory empty, Atlas as it was."""
    for name, value in (("TEAMS_HELD", {}), ("GAMES", {}), ("PITCHERS", {}),
                        ("NFL_DEFENSE", {}), ("_GAMES_KEPT", {}), ("_STANDINGS_KEPT", {})):
        monkeypatch.setattr(matchup, name, value)
    monkeypatch.setattr(bs, "STANDINGS", {})


GSW = {"id": 10, "full_name": "Golden State Warriors", "abbreviation": "GSW"}
DEN = {"id": 8, "full_name": "Denver Nuggets", "abbreviation": "DEN"}


def _read_both():
    league = balldontlie.LEAGUES["nba"]
    asyncio.run(matchup.refresh(_Client(), league, [(GSW, DEN, 77, True, False)]))
    return matchup_store.flush()


def test_ids_that_key_the_figures_come_back_as_numbers():
    held = {"season": 2025, "games": {401: {7: {"sacks": 1.5}}}, "pair": ("a", 2),
            "at": datetime(2026, 12, 11, tzinfo=timezone.utc)}
    assert matchup_store.unpack(matchup_store.pack(held)) == held
    with pytest.raises(TypeError):
        matchup_store.pack({"x": object()})


def test_a_redeploy_keeps_the_pages(atlas, monkeypatch):
    """Read once, then a restart: the page comes back from Atlas, records
    and abbreviations included, with no request to the provider."""
    assert _read_both() > 0
    kinds = {d["kind"] for d in atlas.docs.values()}
    assert {"team", "game", "standings"} <= kinds
    before = matchup.for_game("Golden State Warriors", "Denver Nuggets")
    assert before["sections"]
    _forget(monkeypatch)
    assert matchup.for_game("Golden State Warriors", "Denver Nuggets") == {}
    assert matchup.restore_from_store() > 0
    after = matchup.for_game("Golden State Warriors", "Denver Nuggets")
    assert after["sections"] == before["sections"]
    assert after["home_record"] == before["home_record"] and after["home_abbr"] == "GSW"
    assert atlas.indexes, "the TTL index is asked for"


def test_every_document_expires_and_an_expired_one_is_not_restored(atlas, monkeypatch):
    _read_both()
    for doc in atlas.docs.values():
        assert doc["expires"] > datetime.now(timezone.utc)
        assert set(doc) >= {"_id", "kind", "key", "body", "at", "expires"}
    _forget(monkeypatch)
    later = time.time() + matchup.MAX_AGE + 60
    assert matchup.restore(matchup_store.load_all(now=later), now=later) == 0


def test_a_game_is_written_when_it_changes_not_every_sweep(atlas):
    league = balldontlie.LEAGUES["nba"]
    for _ in range(3):
        asyncio.run(matchup.refresh(_Client(), league, [(GSW, DEN, 77, True, False)], read=False))
    assert matchup_store.flush() == 1
    asyncio.run(matchup.refresh(_Client(), league, [(GSW, DEN, 77, False, True)], read=False))
    assert matchup_store.flush() == 1, "the final is written again"


def test_a_page_memory_does_not_hold_asks_atlas_for_its_pairing(atlas, monkeypatch):
    from fastapi.testclient import TestClient

    import app as appmod

    _read_both()
    _forget(monkeypatch)
    page = TestClient(appmod.app).get("/api/v1/live/matchup", params={
        "home": "Golden State Warriors", "away": "Denver Nuggets"}).json()
    assert page["why"] == "" and page["sections"] and page["home_abbr"] == "GSW"
    # Once a minute a pairing: a page that keeps missing never hammers Atlas.
    asked = atlas.finds
    assert matchup_store.load_pair("Golden State Warriors", "Denver Nuggets") == []
    assert atlas.finds == asked


def test_memory_s_newer_copy_wins(atlas):
    _read_both()
    key = ("nba", 10)
    matchup.TEAMS_HELD[key] = {"at": time.time() + 10, "side": {"mine": True}}
    matchup.restore_from_store()
    assert matchup.TEAMS_HELD[key]["side"] == {"mine": True}


def test_off_wherever_the_archive_is_not_on_atlas(monkeypatch):
    import dataclasses

    import config

    matchup_store.reset()
    monkeypatch.setattr(matchup_store, "settings", dataclasses.replace(
        config.settings, archive_backend="sqlite", matchup_stats=True, matchup_store=True))
    ok, why = matchup_store.diagnose()
    assert not ok and "memory" in why
    assert not matchup_store.active()
    matchup_store.save("team", ("nba", 1), {"at": 1.0}, 1.0)
    assert matchup_store.report()["queued"] == 0 and matchup_store.report()["backend"] == "off"


def test_staging_never_reaches_it_and_the_setting_is_copied():
    import spend_guard

    assert spend_guard.FORCED["MATCHUP_STORE"] == "0"
    env = (ROOT / ".env.example").read_text()
    assert re.search(r"^MATCHUP_STORE=1$", env, re.M)
    assert 'os.environ.get("MATCHUP_STORE", "1")' in (ROOT / "config.py").read_text()


def test_health_says_where_the_figures_are_kept(atlas):
    _read_both()
    store = matchup.report()["store"]
    assert store["backend"] == "atlas" and store["written"] > 0 and store["queued"] == 0
    src = (ROOT / "app.py").read_text()
    assert "asyncio.to_thread(_matchup.restore_from_store)" in src
    assert "timeout=matchup_store.PAIR_SECONDS" in src
