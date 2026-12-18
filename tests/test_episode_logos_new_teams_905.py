"""New teams' logos reach the review page (§905). The owner, 12.14: "make
sure that I can approve or deny new logos in the admin page".

Two gaps. A school outside the power four was known to the matcher by one
name, so "UConn Huskies" never met TheSportsDB's "Connecticut" and never
reached /admin/episode-logos to approve. And a team added to FAM waited up
to a week for the next refresh before its badge was listed. Recorded
shapes only: no key, no network.
"""
from __future__ import annotations

import asyncio
import time

import pytest

import college_conferences as CC
import episode_logos as TL
from tests.test_episode_logos_819 import OURS, _png, _row, sportsdb  # noqa: F401


def _match(league, *names):
    rows = [_row(i, n) for i, n in enumerate(names, 1)]
    return {m.key: m for m in TL.match(league, TL.our_teams(), rows)}


def test_every_school_is_known_by_every_name_the_table_holds():
    ours = TL.our_teams()
    for school in CC.all_schools():
        for league in CC.leagues_of_school(school):
            key = TL._key(CC.full_name(school))
            assert (league, key) in ours, (league, school)
    uconn = ours[("ncaab", TL._key("UConn Huskies"))][1]
    assert {"uconn", "connecticut", "connecticut huskies"} <= uconn
    sdsu = ours[("ncaaf", TL._key("San Diego State Aztecs"))][1]
    assert {"san diego state", "san diego st", "sdsu"} <= sdsu


@pytest.mark.parametrize("league,ours,theirs", [
    ("ncaab", "UConn Huskies", "Connecticut"),
    ("ncaab", "Saint Mary's Gaels", "St Marys CA"),
    ("ncaab", "Miami (OH) RedHawks", "Miami-Ohio"),
    ("ncaaf", "App State Mountaineers", "Appalachian State"),
    ("ncaaf", "Saint Francis Red Flash", "Saint Francis (PA)"),
    ("ncaaf", "LIU Sharks", "Long Island"),
])
def test_a_school_meets_theirs_by_another_of_its_names(league, ours, theirs):
    got = _match(league, theirs)[TL._key(ours)]
    assert got.status == "" and got.row["strTeam"] == theirs


def test_another_name_never_lands_one_schools_logo_on_another():
    got = _match("ncaab", "Miami-Ohio", "Miami (FL)")
    assert got[TL._key("Miami (OH) RedHawks")].row["strTeam"] == "Miami-Ohio"
    assert got[TL._key("Miami Hurricanes")].row["strTeam"] == "Miami (FL)"


def test_a_team_with_no_row_is_read_now_not_in_a_week(sportsdb, monkeypatch):  # noqa: F811
    held = TL.store()
    assert TL.teams_unseen(held) == []          # no team run yet: `due` decides
    duke = _row(3, "Duke")
    sportsdb["lists"]["4607"] = [duke]
    sportsdb["lists"]["5789"] = [_row(9, "Duke Women")]
    sportsdb["files"][duke["strBadge"]] = sportsdb["files"][_row(9, "x")["strBadge"]] = _png()
    asyncio.run(TL.refresh(["ncaab", "ncaaw"], pause=0))
    assert TL.teams_unseen(held) == []
    # A school added to FAM: its league is read again, at once.
    grown = {**OURS, ("ncaab", "san diego state aztecs"): (
        "San Diego State Aztecs", frozenset({"san diego state", "san diego state aztecs"}))}
    monkeypatch.setattr(TL, "our_teams", lambda: grown)
    assert TL.teams_unseen(held) == ["ncaab"]
    sdsu = _row(50, "San Diego State")
    sportsdb["lists"]["4607"].append(sdsu)
    sportsdb["files"][sdsu["strBadge"]] = _png()
    week = TL.store().last_team_run()["at"]
    asyncio.run(TL.refresh(TL.teams_unseen(held), pause=0, catch_up=True))
    # Waiting on the review page for a yes or a no.
    assert held.get("ncaab", "san diego state aztecs").status == TL.STATUS_PENDING
    assert TL.teams_unseen(held) == []
    # The catch-up never puts the weekly refresh off.
    assert held.last_team_run()["at"] == week
    assert TL.due(held, now=week + TL.REFRESH_DAYS * 86400 + 1)
    # A new logo is approved or rejected like any other.
    assert held.decide("ncaab", "san diego state aztecs", "reject") == TL.STATUS_REJECTED
    assert held.decide("ncaab", "san diego state aztecs", "approve") == TL.STATUS_LIVE


def test_the_background_job_reads_new_teams(monkeypatch):
    calls = []

    async def fake_refresh(leagues=None, **kw):
        calls.append((leagues, kw.get("catch_up")))
        raise asyncio.CancelledError

    class Held:
        pass

    monkeypatch.setattr(TL, "configured", lambda: (True, ""))
    monkeypatch.setattr(TL, "store", lambda: Held())
    monkeypatch.setattr(TL, "due", lambda held: False)
    monkeypatch.setattr(TL, "marks_unseen", lambda held: False)
    monkeypatch.setattr(TL, "teams_unseen", lambda held: ["ncaaf"])
    monkeypatch.setattr(TL, "refresh", fake_refresh)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(TL.run_forever(first=0, every=0))
    assert calls == [(["ncaaf"], True)]


def test_the_admin_menu_counts_what_waits(sportsdb):  # noqa: F811
    assert TL.waiting_count() == 0          # no store: 0, and none made
    rows = [_row(1, "Miami"), _row(3, "Duke")]
    sportsdb["lists"]["4607"] = rows
    for r in rows:
        sportsdb["files"][r["strBadge"]] = _png()
    asyncio.run(TL.refresh(["ncaab"], pause=0))
    held = TL.store()
    assert TL.waiting_count() == 2 == len(held.waiting("ncaab"))
    held.decide("ncaab", "duke blue devils", "approve")
    held.decide("ncaab", "miami hurricanes", "block")
    assert TL.waiting_count() == 0
    # A new file beside a live logo waits too.
    rows[1]["strBadge"] = "https://r2.thesportsdb.com/badge/3b.png"
    sportsdb["files"][rows[1]["strBadge"]] = _png((5, 5, 5, 255))
    asyncio.run(TL.refresh(["ncaab"], pause=0))
    assert TL.waiting_count() == 1


def test_the_tracker_draws_the_count_beside_team_logos():
    from pathlib import Path

    page = (Path(__file__).resolve().parent.parent / "admin_ui" / "tracker.html").read_text()
    assert 'href="/admin/episode-logos">Team logos <span id="logosWaiting"' in page
    assert "drawLogosWaiting(s.logos_waiting)" in page
    app_src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
    assert 'snap["logos_waiting"]' in app_src
