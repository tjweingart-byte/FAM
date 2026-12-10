"""Team logos, the data layer (§819, TEAM_LOGOS.md).

The files are fetched in the background from TheSportsDB, matched to our
teams by name in code, stored by FAM and read only once a person approved
them. No network here: TheSportsDB's answers are recorded shapes and the
badges are drawn with Pillow.
"""
from __future__ import annotations

import asyncio
import io
import os

import pytest
from PIL import Image

import dataclasses

import episode_logos as TL

def _set(monkeypatch, **values):
    """Settings are frozen: the module reads a replaced copy."""
    monkeypatch.setattr(TL, "settings", dataclasses.replace(TL.settings, **values))


def _png(colour=(200, 0, 0, 255), size=512, fmt="PNG") -> bytes:
    out = io.BytesIO()
    im = Image.new("RGBA" if fmt == "PNG" else "RGB", (size, size),
                   colour if fmt == "PNG" else colour[:3])
    im.save(out, fmt)
    return out.getvalue()


def _row(team_id, name, badge=True):
    return {"idTeam": str(team_id), "strTeam": name,
            "strBadge": f"https://r2.thesportsdb.com/badge/{team_id}.png" if badge else ""}


OURS = {
    ("ncaab", "miami hurricanes"): ("Miami Hurricanes",
                                    frozenset({"miami", "miami fl", "miami hurricanes"})),
    ("ncaab", "duke blue devils"): ("Duke Blue Devils",
                                    frozenset({"duke", "duke blue devils"})),
    ("ncaab", "ucf knights"): ("UCF Knights", frozenset({"ucf", "ucf knights"})),
    ("ncaab", "tcu horned frogs"): ("TCU Horned Frogs",
                                    frozenset({"tcu", "tcu horned frogs"})),
    ("ncaaw", "duke blue devils"): ("Duke Blue Devils",
                                    frozenset({"duke", "duke blue devils"})),
}


# ------------------------------------------------------------------ match --

def test_a_school_is_matched_by_one_of_its_names_and_never_a_near_one():
    rows = [_row(1, "Miami"), _row(2, "Miami-Ohio"), _row(3, "Duke"),
            _row(4, "UCF Knights")]
    got = {m.key: m for m in TL.match("ncaab", OURS, rows)}
    assert got["miami hurricanes"].row["strTeam"] == "Miami"
    assert got["duke blue devils"].row["idTeam"] == "3"
    assert got["ucf knights"].row["idTeam"] == "4"
    # Nothing near: TCU is missing, not given somebody else's badge.
    assert got["tcu horned frogs"].status == TL.STATUS_MISSING
    assert got["tcu horned frogs"].row is None


def test_the_womens_league_drops_their_women_suffix_and_only_there():
    got = {m.key: m for m in TL.match("ncaaw", OURS, [_row(9, "Duke Women")])}
    assert got["duke blue devils"].row["idTeam"] == "9"
    # The men's league does not read "Duke Women" as Duke.
    men = {m.key: m for m in TL.match("ncaab", OURS, [_row(9, "Duke Women")])}
    assert men["duke blue devils"].status == TL.STATUS_MISSING


def test_two_rows_for_one_team_or_one_row_for_two_teams_wait_for_a_person():
    twice = [_row(1, "Duke"), _row(2, "Duke Blue Devils")]
    got = {m.key: m for m in TL.match("ncaab", OURS, twice)}
    assert got["duke blue devils"].status == TL.STATUS_AMBIGUOUS
    assert {c["id"] for c in got["duke blue devils"].candidates} == {"1", "2"}
    shared = dict(OURS)
    shared[("ncaab", "miami redhawks")] = ("Miami RedHawks",
                                           frozenset({"miami", "miami redhawks"}))
    got = {m.key: m for m in TL.match("ncaab", shared, [_row(1, "Miami")])}
    assert got["miami hurricanes"].status == TL.STATUS_AMBIGUOUS
    assert got["miami redhawks"].status == TL.STATUS_AMBIGUOUS


def test_and_is_read_as_the_ampersand():
    ours = {("epl", "brighton hove albion"): (
        "Brighton & Hove Albion", frozenset({TL._key("Brighton & Hove Albion")}))}
    got = TL.match("epl", ours, [_row(5, "Brighton and Hove Albion")])
    assert got[0].row["idTeam"] == "5"


def test_our_teams_holds_every_major_league_team_and_every_power_school():
    ours = TL.our_teams()
    per = {}
    for league, _key in ours:
        per[league] = per.get(league, 0) + 1
    assert per["nfl"] == 32 and per["nba"] == 30 and per["mlb"] == 30
    assert per["nhl"] >= 32
    # The 68 power-conference schools, in all three college leagues.
    assert per["ncaaf"] >= 68 and per["ncaab"] >= 68 and per["ncaaw"] >= 68
    # A school's other names are matching names.
    assert "miami fl" in ours[("ncaaf", "miami hurricanes")][1]
    # And TheSportsDB's spelling where no rule reaches.
    assert "philadelphia 76ers" in ours[("nba", "philadelphia sixers")][1]


# ------------------------------------------------------------------ store --

def _put(store, league="nfl", key="new england patriots", colour=(1, 2, 3, 255),
         url="https://r2.thesportsdb.com/badge/1.png"):
    return store.put_file(league, key, "New England Patriots",
                          _row(134920, "New England Patriots"), url,
                          _png(colour), "image/png")


def test_a_stored_logo_is_read_only_after_a_person_approves_it():
    held = TL.store()
    assert _put(held) == TL.STATUS_PENDING
    assert TL.logo_for("nfl", "new england patriots") is None
    assert held.decide("nfl", "new england patriots", "approve") == TL.STATUS_LIVE
    got = TL.logo_for("nfl", "new england patriots")
    assert got and got["crc"]
    assert held.blob("nfl", "new england patriots")[1] == "image/png"


def test_episode_logos_off_reads_nothing(monkeypatch):
    held = TL.store()
    _put(held)
    held.decide("nfl", "new england patriots", "approve")
    _set(monkeypatch, episode_logos=False)
    assert TL.logo_for("nfl", "new england patriots") is None


def test_a_rebrand_waits_beside_the_live_logo():
    held = TL.store()
    _put(held)
    held.decide("nfl", "new england patriots", "approve")
    live = TL.logo_for("nfl", "new england patriots")["crc"]
    # A new file arrives: the live one stays on every card until approved.
    assert _put(held, colour=(9, 9, 9, 255),
                url="https://r2.thesportsdb.com/badge/new.png") == TL.STATUS_LIVE
    row = held.get("nfl", "new england patriots")
    assert row.pending and row.status == TL.STATUS_LIVE
    assert TL.logo_for("nfl", "new england patriots")["crc"] == live
    # Rejected: the live one stays exactly as it was.
    held.decide("nfl", "new england patriots", "reject")
    assert TL.logo_for("nfl", "new england patriots")["crc"] == live
    # Another, approved: it replaces the live one.
    _put(held, colour=(7, 7, 7, 255), url="https://r2.thesportsdb.com/badge/3.png")
    held.decide("nfl", "new england patriots", "approve")
    assert TL.logo_for("nfl", "new england patriots")["crc"] != live
    assert not held.get("nfl", "new england patriots").pending


def test_a_block_takes_a_logo_off_at_once_and_unblock_asks_again():
    held = TL.store()
    _put(held)
    held.decide("nfl", "new england patriots", "approve")
    assert held.decide("nfl", "new england patriots", "block") == TL.STATUS_BLOCKED
    assert TL.logo_for("nfl", "new england patriots") is None
    # Unblocked, it is not shown until approved again.
    assert held.decide("nfl", "new england patriots", "unblock") == TL.STATUS_PENDING
    assert TL.logo_for("nfl", "new england patriots") is None


def test_nothing_to_approve_is_refused():
    held = TL.store()
    held.note(TL.Match("nfl", "x", "X", TL.STATUS_MISSING))
    assert held.decide("nfl", "x", "approve") is None
    assert held.decide("nfl", "nobody", "approve") is None


def test_reading_a_logo_never_creates_the_store(tmp_path):
    assert TL.logo_for("nfl", "new england patriots") is None
    assert not os.path.exists(os.environ["EPISODE_LOGOS_DB"])


def test_the_image_check_takes_transparent_pngs_of_a_usable_size():
    assert TL.check_image(_png()) == ("image/png", "")
    assert TL.check_image(_png(size=40))[1].startswith("too small")
    assert "not a transparent PNG" in TL.check_image(_png(fmt="JPEG"))[1]
    assert TL.check_image(b"<html>")[1] == "not an image"


# ---------------------------------------------------------------- refresh --

@pytest.fixture
def sportsdb(monkeypatch):
    """TheSportsDB, recorded: lists per league id and badges per URL, with
    a count of what was asked."""
    _set(monkeypatch, sportsdb_api_key="test-key")
    state = {"lists": {}, "files": {}, "asked": [], "downloaded": [],
             "search": {}, "searched": []}

    async def fake_list(league_id, timeout):
        state["asked"].append(league_id)
        found = state["lists"].get(league_id)
        if isinstance(found, Exception):
            raise found
        return found or []

    async def fake_download(url, timeout):
        state["downloaded"].append(url)
        return state["files"][url]

    async def fake_lookup(team_id, timeout):
        for rows in state["lists"].values():
            for r in rows if isinstance(rows, list) else ():
                if r["idTeam"] == team_id:
                    return r
        return None

    async def fake_search(said, timeout):
        state["searched"].append(said)
        return state["search"].get(said, [])

    monkeypatch.setattr(TL, "_list", fake_list)
    monkeypatch.setattr(TL, "_download", fake_download)
    monkeypatch.setattr(TL, "_lookup", fake_lookup)
    monkeypatch.setattr(TL, "_search", fake_search)
    monkeypatch.setattr(TL, "our_teams", lambda: OURS)
    return state


def _run(**kw):
    return asyncio.run(TL.refresh(pause=0, **kw))


def test_no_key_fetches_nothing(monkeypatch):
    _set(monkeypatch, sportsdb_api_key="")
    assert _run() == {"ran": False, "why": "no SPORTSDB_API_KEY"}
    assert not os.path.exists(os.environ["EPISODE_LOGOS_DB"])


def test_a_refresh_stores_matches_and_downloads_only_what_changed(sportsdb):
    rows = [_row(1, "Miami"), _row(3, "Duke"), _row(4, "UCF Knights", badge=False)]
    sportsdb["lists"]["4607"] = rows
    for r in rows:
        if r["strBadge"]:
            sportsdb["files"][r["strBadge"]] = _png()
    result = _run(leagues=["ncaab"])
    tally = result["leagues"]["ncaab"]
    assert tally["stored"] == 2 and tally["unusable"] == 1 and tally["missing"] == 1
    held = TL.store()
    assert held.get("ncaab", "miami hurricanes").status == TL.STATUS_PENDING
    assert held.get("ncaab", "ucf knights").status == TL.STATUS_MISSING
    assert "no badge" in held.get("ncaab", "ucf knights").reason
    assert held.get("ncaab", "tcu horned frogs").status == TL.STATUS_MISSING
    # The same addresses next week: nothing downloaded again.
    sportsdb["downloaded"].clear()
    again = _run(leagues=["ncaab"])
    assert sportsdb["downloaded"] == []
    assert again["leagues"]["ncaab"]["unchanged"] == 2
    # A new address for Duke: that one file only.
    rows[1]["strBadge"] = "https://r2.thesportsdb.com/badge/3b.png"
    sportsdb["files"][rows[1]["strBadge"]] = _png((5, 5, 5, 255))
    _run(leagues=["ncaab"])
    assert sportsdb["downloaded"] == [rows[1]["strBadge"]]


def test_a_refresh_never_touches_a_blocked_team(sportsdb):
    row = _row(3, "Duke")
    sportsdb["lists"]["4607"] = [row]
    sportsdb["files"][row["strBadge"]] = _png()
    _run(leagues=["ncaab"])
    held = TL.store()
    held.decide("ncaab", "duke blue devils", "block")
    row["strBadge"] = "https://r2.thesportsdb.com/badge/other.png"
    sportsdb["files"][row["strBadge"]] = _png((1, 1, 1, 255))
    sportsdb["downloaded"].clear()
    _run(leagues=["ncaab"])
    assert sportsdb["downloaded"] == []
    assert held.get("ncaab", "duke blue devils").status == TL.STATUS_BLOCKED


def test_an_unusable_file_is_said_and_never_stored(sportsdb):
    row = _row(3, "Duke")
    sportsdb["lists"]["4607"] = [row]
    sportsdb["files"][row["strBadge"]] = _png(fmt="JPEG")
    _run(leagues=["ncaab"])
    found = TL.store().get("ncaab", "duke blue devils")
    assert found.status == TL.STATUS_MISSING and not found.has_image
    assert "not a transparent PNG" in found.reason


def test_one_league_failing_costs_that_league_only(sportsdb):
    sportsdb["lists"]["4607"] = RuntimeError("HTTP 500 from www.thesportsdb.com/x")
    sportsdb["lists"]["5789"] = [_row(9, "Duke Women")]
    sportsdb["files"][_row(9, "x")["strBadge"]] = _png()
    result = _run(leagues=["ncaab", "ncaaw"])
    assert result["errors"] and result["errors"][0].startswith("ncaab:")
    assert result["leagues"]["ncaaw"]["stored"] == 1
    assert TL.store().last_run()["leagues"]["ncaaw"]["stored"] == 1


def test_a_person_assigns_a_missing_team_and_the_refresh_keeps_it(sportsdb):
    tcu = _row(77, "Texas Christian")
    sportsdb["lists"]["4607"] = [tcu]
    sportsdb["files"][tcu["strBadge"]] = _png()
    _run(leagues=["ncaab"])
    held = TL.store()
    assert held.get("ncaab", "tcu horned frogs").status == TL.STATUS_MISSING
    done = asyncio.run(TL.assign("ncaab", "tcu horned frogs", "77"))
    assert done["ok"] and done["status"] == TL.STATUS_PENDING
    assert held.get("ncaab", "tcu horned frogs").assigned
    _run(leagues=["ncaab"])
    row = held.get("ncaab", "tcu horned frogs")
    assert row.status == TL.STATUS_PENDING and row.sportsdb_id == "77"
    assert not asyncio.run(TL.assign("ncaab", "nobody", "77"))["ok"]


def test_due_after_a_week():
    held = TL.store()
    assert TL.due(held)
    held.remember_run({"ran": True})
    assert not TL.due(held)
    import time

    assert TL.due(held, now=time.time() + TL.REFRESH_DAYS * 86400 + 1)


# ------------------------------------------------------- the deployment --

def test_staging_never_holds_the_key():
    import spend_guard

    assert "SPORTSDB_API_KEY" in spend_guard.PAID_CREDENTIALS


def test_their_hosts_are_counted_as_thesportsdb():
    import provider_usage

    assert provider_usage.provider_for_host("www.thesportsdb.com") == "thesportsdb"
    assert provider_usage.provider_for_host("r2.thesportsdb.com") == "thesportsdb"
    assert "thesportsdb" in provider_usage.PROVIDERS


@pytest.fixture
def client(monkeypatch):
    import app as appmod
    from fastapi.testclient import TestClient

    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "secret")
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    return TestClient(appmod.app)


ADMIN = {"X-Admin-Token": "secret"}


def test_the_admin_endpoints_are_admin_only(client):
    assert client.get("/api/admin/episode-logos").status_code in (401, 404)
    assert client.post("/api/admin/episode-logos/decide",
                       json={"league": "nfl", "key": "x", "action": "approve"}
                       ).status_code in (401, 404)
    ok = client.get("/api/admin/episode-logos", headers=ADMIN)
    assert ok.status_code == 200
    assert ok.json()["health"]["configured"] is False
    assert client.post("/api/admin/episode-logos/run", json={},
                       headers=ADMIN).status_code == 409


def test_a_person_reviews_a_logo_through_the_admin_api(client):
    held = TL.store()
    _put(held)
    rows = client.get("/api/admin/episode-logos", headers=ADMIN).json()["logos"]
    assert rows[0]["status"] == TL.STATUS_PENDING and "image" not in rows[0]
    img = client.get("/api/admin/episode-logos/image",
                     params={"league": "nfl", "key": "new england patriots"},
                     headers=ADMIN)
    assert img.status_code == 200 and img.content.startswith(b"\x89PNG")
    r = client.post("/api/admin/episode-logos/decide", headers=ADMIN,
                    json={"league": "nfl", "key": "new england patriots",
                          "action": "approve"})
    assert r.json()["status"] == TL.STATUS_LIVE
    assert TL.logo_for("nfl", "new england patriots")
    r = client.post("/api/admin/episode-logos/decide", headers=ADMIN,
                    json={"league": "nfl", "key": "nobody", "action": "approve"})
    assert r.status_code == 409


def test_the_review_page_is_served_and_linked_from_admin():
    root = os.path.dirname(TL.__file__)
    page = open(os.path.join(root, "admin_ui", "episode_logos.html")).read()
    assert "/api/admin/episode-logos" in page
    tracker = open(os.path.join(root, "admin_ui", "tracker.html")).read()
    assert 'href="/admin/episode-logos"' in tracker
