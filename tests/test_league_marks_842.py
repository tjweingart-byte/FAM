"""§842: a league's mark waits on the Team logos page like a team's badge.

The owner, 12.9.26: "The new logos for leagues haven't been showing up in
the database. I go into team logos to approve them. Make sure they are
popping up if we don't have them."

Pinned: the refresh reads every league in `team_logos.LEAGUE_MARKS` by its
id into the review store under `episode_logos.MARKS`; a badge waits as
pending, a league with none is listed missing; nothing is drawn until a
person approves; an approved mark is served from `/api/logo/leagues/`; the
old unapproved copies are never served; a person can assign a league by
TheSportsDB's league id; the background job reads unseen marks at once
without putting the teams' weekly refresh off. No network.
"""
from __future__ import annotations

import asyncio
import dataclasses
import io
import time

import pytest
from PIL import Image

import episode_logos as E
import team_logos as T


def _png(colour=(10, 30, 90, 255), size=512) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", (size, size), colour).save(out, "PNG")
    return out.getvalue()


def _badge(league_id):
    return f"https://r2.thesportsdb.com/images/media/league/badge/{league_id}.png"


@pytest.fixture
def sportsdb(monkeypatch):
    """TheSportsDB's league lookups, recorded: every league has a badge
    unless `state["none"]` names it."""
    monkeypatch.setattr(E, "settings", dataclasses.replace(E.settings, sportsdb_api_key="k"))
    state = {"none": set(), "asked": [], "downloaded": []}

    async def fake_league(league_id, timeout):
        state["asked"].append(league_id)
        if league_id in state["none"]:
            return None
        return {"idTeam": league_id, "strTeam": f"League {league_id}",
                "strBadge": _badge(league_id)}

    async def fake_download(url, timeout):
        state["downloaded"].append(url)
        return _png()

    monkeypatch.setattr(E, "_lookup_league", fake_league)
    monkeypatch.setattr(E, "_download", fake_download)
    return state


def _run(**kw):
    return asyncio.run(E.refresh(pause=0, **kw))


def test_every_league_is_listed_for_approval_and_none_is_drawn_yet(sportsdb):
    sportsdb["none"].add(T.LEAGUE_MARKS["mls"][0])
    result = _run(leagues=[E.MARKS])
    tally = result["leagues"][E.MARKS]
    assert tally["teams"] == len(T.LEAGUE_MARKS)
    assert tally["stored"] == len(T.LEAGUE_MARKS) - 1 and tally["missing"] == 1
    held = E.store()
    rows = {r.key: r for r in held.all(league=E.MARKS)}
    assert set(rows) == set(T.LEAGUE_MARKS)
    assert rows["nfl"].status == E.STATUS_PENDING and rows["nfl"].name == "NFL"
    assert rows["nfl"].sportsdb_id == "4391"
    assert rows["mls"].status == E.STATUS_MISSING
    assert "no league" in rows["mls"].reason
    # Waiting is not shown: the circle keeps its drawing.
    assert T.league_logo("nfl") == ""
    assert T.label_logo("NFL") == ("nfl", "")


def test_approving_a_mark_draws_it_and_the_address_serves_it(sportsdb):
    _run(leagues=[E.MARKS])
    held = E.store()
    assert held.decide(E.MARKS, "nba", "approve") == E.STATUS_LIVE
    url = T.league_logo("nba")
    assert url.startswith("/api/logo/leagues/nba.png?v=")
    tree = {"worlds": [{"id": "sports", "label": "Sports",
                        "subtopics": [{"label": "NBA", "more": []}]}]}
    sub = T.dress_follow_tree(tree)["worlds"][0]["subtopics"][0]
    assert sub["logo"] == url and sub["logo_ground"] == "light"

    from fastapi.testclient import TestClient

    import app as appmod

    with TestClient(appmod.app) as client:
        assert client.get(url + "&size=small").status_code == 200
        # Waiting marks are never served.
        assert client.get("/api/logo/leagues/nfl.png").status_code == 404


def test_the_marks_fetched_before_approval_are_never_served(monkeypatch):
    monkeypatch.setitem(T._states(), "league-nfl", ("found", "abc", 0.0))
    assert T.image("league-nfl") is None
    assert "league_marks" not in T.describe()


def test_a_second_refresh_downloads_nothing_new_and_a_block_holds(sportsdb):
    _run(leagues=[E.MARKS])
    held = E.store()
    held.decide(E.MARKS, "ufc", "block")
    before = len(sportsdb["downloaded"])
    result = _run(leagues=[E.MARKS])
    assert len(sportsdb["downloaded"]) == before
    assert result["leagues"][E.MARKS]["stored"] == 0
    assert held.get(E.MARKS, "ufc").status == E.STATUS_BLOCKED
    # A block also survives TheSportsDB losing the league.
    sportsdb["none"].add(T.LEAGUE_MARKS["ufc"][0])
    _run(leagues=[E.MARKS])
    assert held.get(E.MARKS, "ufc").status == E.STATUS_BLOCKED


def test_a_person_assigns_a_league_by_its_id(sportsdb):
    sportsdb["none"].add(T.LEAGUE_MARKS["pga"][0])
    _run(leagues=[E.MARKS])
    held = E.store()
    assert held.get(E.MARKS, "pga").status == E.STATUS_MISSING
    done = asyncio.run(E.assign(E.MARKS, "pga", "9999"))
    assert done["ok"] and done["status"] == E.STATUS_PENDING
    row = held.get(E.MARKS, "pga")
    assert row.assigned and row.sportsdb_id == "9999"
    # The refresh asks for the assigned id from then on.
    sportsdb["asked"].clear()
    _run(leagues=[E.MARKS])
    assert "9999" in sportsdb["asked"]
    assert not asyncio.run(E.assign(E.MARKS, "cricketball", "1"))["ok"]


def test_unseen_marks_are_read_at_once_without_putting_the_teams_off(sportsdb):
    held = E.store()
    held.remember_run({"ran": True, "leagues": {"nfl": {}}})
    assert not E.due(held)
    assert E.marks_unseen(held)
    _run(leagues=[E.MARKS], held=held)
    assert not E.marks_unseen(held)
    # The marks' run is the last one, but the teams' week runs from theirs.
    assert set(held.last_run()["leagues"]) == {E.MARKS}
    assert not E.due(held, now=time.time() + 86400)
    assert E.due(held, now=time.time() + E.REFRESH_DAYS * 86400 + 1)


def test_the_page_and_its_endpoints_offer_the_leagues(monkeypatch):
    import pathlib

    import app as appmod
    from fastapi.testclient import TestClient

    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "secret")
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    client = TestClient(appmod.app)
    got = client.get("/api/admin/episode-logos", headers={"X-Admin-Token": "secret"}).json()
    assert E.MARKS in got["leagues"]
    page = (pathlib.Path(E.__file__).parent / "admin_ui" / "episode_logos.html").read_text()
    assert 'TheSportsDB league id' in page


def test_every_league_has_a_name_on_the_page():
    assert set(T.MARK_NAMES) == set(T.LEAGUE_MARKS)
