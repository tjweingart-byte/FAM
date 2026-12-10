"""Team logos left out (§845): the owner, 12.10: "I'm not sure if all the
logos have come through here ... Make sure nothing is left out."

Two causes. The provider's catalogue names a college side with its mascot
("Abilene Christian Wildcats") where TheSportsDB names the school alone, so
every catalogue school was `missing`; and a club relegated since the seed
is in the league below, so its league's list no longer holds it. Recorded
shapes only: no key, no network.
"""
from __future__ import annotations

import asyncio
import dataclasses
import io

import pytest
from PIL import Image

import episode_logos as TL


def _row(team_id, name, league="", sport="Basketball"):
    return {"idTeam": str(team_id), "strTeam": name, "strLeague": league,
            "strSport": sport,
            "strBadge": f"https://r2.thesportsdb.com/badge/{team_id}.png"}


def _ours(league, *names, power=()):
    out = {}
    for name in names:
        out[(league, TL._key(name))] = (name, frozenset({TL._key(name)}))
    for name, aliases in power:
        out[(league, TL._key(name))] = (
            name, frozenset({TL._key(name), *(TL._key(a) for a in aliases)}))
    return out


def _by_key(league, ours, rows):
    return {m.key: m for m in TL.match(league, ours, rows)}


# ------------------------------------------------------- a school's mascot --

def test_a_catalogue_school_is_found_by_its_name_less_its_mascot():
    rows = [_row(1, "Abilene Christian"), _row(2, "Texas Southern"),
            _row(3, "Texas"), _row(4, "Alabama A and M"), _row(5, "St Johns")]
    ours = _ours("ncaab", "Abilene Christian Wildcats", "Texas Southern Tigers",
                 "Alabama A&M Bulldogs", "St. John's Red Storm")
    got = _by_key("ncaab", ours, rows)
    assert got[TL._key("Abilene Christian Wildcats")].row["idTeam"] == "1"
    assert got[TL._key("Abilene Christian Wildcats")].how == "school"
    # The fewest words dropped: Texas Southern, never Texas.
    assert got[TL._key("Texas Southern Tigers")].row["idTeam"] == "2"
    assert got[TL._key("Alabama A&M Bulldogs")].row["idTeam"] == "4"
    assert got[TL._key("St. John's Red Storm")].row["idTeam"] == "5"


def test_a_two_word_mascot_is_dropped_but_never_three():
    rows = [_row(1, "Southern Miss", sport="American Football"),
            _row(2, "Delaware", sport="American Football")]
    ours = _ours("ncaaf", "Southern Miss Golden Eagles", "Delaware Fightin Blue Hens")
    got = _by_key("ncaaf", ours, rows)
    assert got[TL._key("Southern Miss Golden Eagles")].row["idTeam"] == "1"
    assert got[TL._key("Delaware Fightin Blue Hens")].status == TL.STATUS_MISSING


def test_a_school_match_never_takes_a_row_another_team_is_named_outright():
    # Miami (FL) is "miami" by name; Miami (OH)'s "Miami RedHawks" less its
    # mascot is also "miami" - it is never given Miami (FL)'s badge.
    rows = [_row(1, "Miami"), _row(2, "Texas Women")]
    ours = _ours("ncaab", "Miami RedHawks",
                 power=[("Miami Hurricanes", ("Miami", "Miami (FL)"))])
    got = _by_key("ncaab", ours, rows)
    assert got["miami hurricanes"].row["idTeam"] == "1"
    assert got["miami redhawks"].status == TL.STATUS_MISSING
    assert got["miami redhawks"].row is None
    # TCU's other name, "Texas Christian", is never Texas.
    women = _ours("ncaaw", power=[("TCU Horned Frogs", ("TCU", "Texas Christian")),
                                  ("Texas Longhorns", ("Texas",))])
    got = _by_key("ncaaw", women, rows)
    assert got["texas longhorns"].row["idTeam"] == "2"
    assert got["tcu horned frogs"].status == TL.STATUS_MISSING


def test_two_sides_reaching_one_school_wait_unless_one_dropped_fewer_words():
    rows = [_row(1, "Southern")]
    ours = _ours("ncaab", "Southern Jaguars", "Southern Arkansas Muleriders")
    got = _by_key("ncaab", ours, rows)
    assert got["southern jaguars"].row["idTeam"] == "1"
    assert got[TL._key("Southern Arkansas Muleriders")].status == TL.STATUS_AMBIGUOUS
    level = _ours("ncaab", "Southern Jaguars", "Southern Tigers")
    got = _by_key("ncaab", level, rows)
    assert got["southern jaguars"].status == TL.STATUS_AMBIGUOUS
    assert got["southern tigers"].status == TL.STATUS_AMBIGUOUS


def test_a_pro_team_is_never_matched_by_dropping_words():
    rows = [_row(1, "Los Angeles", sport="Basketball")]
    got = _by_key("nba", _ours("nba", "Los Angeles Lakers"), rows)
    assert got["los angeles lakers"].status == TL.STATUS_MISSING


# ---------------------------------------------------------- the name search --

def test_a_relegated_club_is_its_first_team_in_the_league_below():
    rows = [_row(133636, "West Ham United", "English League Championship", "Soccer"),
            _row(140196, "West Ham United U21", "_No League Soccer", "Soccer"),
            _row(140229, "West Ham Women", "English Womens Super League", "Soccer")]
    names = frozenset({TL._key("West Ham United")})
    hits = TL.pick_searched("epl", "West Ham United", names, rows)
    assert [r["idTeam"] for r in hits] == ["133636"]


def test_a_club_is_found_by_any_of_its_names():
    rows = [_row(133655, "Wolfsburg", "German 2. Bundesliga", "Soccer"),
            _row(138352, "Wolfsburg II", "_No League Soccer", "Soccer")]
    names = frozenset({TL._key("VfL Wolfsburg")})
    hits = TL.pick_searched("bundesliga", "VfL Wolfsburg", names, rows)
    assert [r["idTeam"] for r in hits] == ["133655"]


def test_a_defunct_team_or_another_sport_is_never_taken():
    rows = [_row(136445, "Connecticut Sun", "_Defunct Basketball Teams"),
            _row(9, "Connecticut Sun", "Some League", "Soccer")]
    names = frozenset({TL._key("Connecticut Sun")})
    assert TL.pick_searched("wnba", "Connecticut Sun", names, rows) == []


def test_a_womens_side_listed_outside_the_league_is_found_for_the_womens_league_only():
    rows = [_row(151868, "TCU Women", "_No League Basketball")]
    names = frozenset({"tcu", "texas christian", "tcu horned frogs"})
    assert [r["idTeam"] for r in TL.pick_searched("ncaaw", "TCU Horned Frogs", names, rows)] \
        == ["151868"]
    assert TL.pick_searched("ncaab", "TCU Horned Frogs", names, rows) == []
    assert TL._searched("ncaaw", "TCU Horned Frogs", names)[0] == "tcu Women"


def test_only_seeded_schools_are_searched_never_the_catalogues_opponents():
    assert TL._worth_searching("epl", frozenset({"burnley"}))
    assert TL._worth_searching("ncaaw", frozenset({"tcu", "tcu horned frogs"}))
    assert not TL._worth_searching("ncaab", frozenset({"grand valley state lakers"}))


# ------------------------------------------------------------- the refresh --

def _png() -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", (512, 512), (200, 0, 0, 255)).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def sportsdb(monkeypatch):
    monkeypatch.setattr(TL, "settings", dataclasses.replace(
        TL.settings, sportsdb_api_key="test-key"))
    state = {"lists": {}, "search": {}, "searched": [], "looked_up": []}

    async def fake_list(league_id, timeout):
        return state["lists"].get(league_id, [])

    async def fake_search(said, timeout):
        state["searched"].append(said)
        return state["search"].get(said, [])

    async def fake_lookup(team_id, timeout):
        state["looked_up"].append(team_id)
        for rows in state["search"].values():
            for r in rows:
                if r["idTeam"] == team_id:
                    return r
        return None

    async def fake_download(url, timeout):
        return _png()

    monkeypatch.setattr(TL, "_list", fake_list)
    monkeypatch.setattr(TL, "_search", fake_search)
    monkeypatch.setattr(TL, "_lookup", fake_lookup)
    monkeypatch.setattr(TL, "_download", fake_download)
    return state


def test_a_refresh_stores_a_relegated_clubs_badge_and_remembers_a_miss(sportsdb, monkeypatch):
    ours = _ours("epl", "Arsenal", "West Ham United", "Burnley")
    monkeypatch.setattr(TL, "our_teams", lambda: ours)
    sportsdb["lists"]["4328"] = [_row(1, "Arsenal", "English Premier League", "Soccer")]
    sportsdb["search"]["West Ham United"] = [
        _row(133636, "West Ham United", "English League Championship", "Soccer")]
    result = asyncio.run(TL.refresh(["epl"], pause=0))
    tally = result["leagues"]["epl"]
    assert tally["stored"] == 2 and tally["searched"] == 2 and tally["missing"] == 1
    held = TL.store()
    west_ham = held.get("epl", "west ham united")
    assert west_ham.status == TL.STATUS_PENDING and west_ham.sportsdb_id == "133636"
    burnley = held.get("epl", "burnley")
    assert burnley.status == TL.STATUS_MISSING and burnley.reason == TL.SEARCHED_NONE
    # Next week: the miss is not searched again for a month, and the club
    # already held is not searched at all.
    sportsdb["searched"].clear()
    again = asyncio.run(TL.refresh(["epl"], pause=0))
    assert sportsdb["searched"] == []
    assert again["leagues"]["epl"]["searched"] == 0


def test_a_team_assigned_by_hand_outside_its_list_keeps_its_logo(sportsdb, monkeypatch):
    ours = _ours("epl", "Burnley")
    monkeypatch.setattr(TL, "our_teams", lambda: ours)
    sportsdb["search"]["Other"] = [
        _row(133623, "Burnley", "English League Championship", "Soccer")]
    held = TL.store()
    done = asyncio.run(TL.assign("epl", "burnley", "133623"))
    assert done["ok"]
    sportsdb["looked_up"].clear()
    asyncio.run(TL.refresh(["epl"], pause=0))
    assert sportsdb["looked_up"] == ["133623"]
    assert held.get("epl", "burnley").status == TL.STATUS_PENDING
    assert held.get("epl", "burnley").reason == ""
