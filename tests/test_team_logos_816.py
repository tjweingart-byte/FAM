"""§816: each team on a score card wears its logo (the owner, 12.8.26:
"Add logos to the scorecards on the app. Each team should have a logo
attached to it"), looked up once on TheSportsDB and served from FAM.

Pinned: a match is exact and in the card's own league (a wrong logo is worse
than initials); a college side is found by its school; nothing a listener
waits on asks the network; without the key nothing is asked at all; a kept
logo is served from FAM's own address and the cards carry it on both
clients.
"""
from __future__ import annotations

import importlib
from pathlib import Path

import pytest

import team_logos as T

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
SWIFT = (ROOT / "ios" / "FAM" / "FAM" / "Views" / "LiveCards.swift").read_text(encoding="utf-8")
API_SWIFT = (ROOT / "ios" / "FAM" / "FAM" / "API.swift").read_text(encoding="utf-8")


def _row(team, league, sport, idt="1"):
    return {"idTeam": idt, "strTeam": team, "strLeague": league, "strSport": sport,
            "strBadge": f"https://r2.thesportsdb.com/images/media/team/badge/{idt}.png"}


# What the search answered for these names on 12.8.26.
MERCYHURST = [_row("Mercyhurst", "NCAA Division 1 Ice Hockey", "Ice Hockey", "148632"),
              _row("Mercyhurst Women", "NCAA Division I Basketball Women", "Basketball", "156817"),
              _row("Mercyhurst", "NCAA Division 1 Football", "American Football", "157082"),
              _row("Mercyhurst", "NCAA Division I Basketball Mens", "Basketball", "151519")]
ARSENAL = [_row("Arsenal Tula", "Russian Football National League", "Soccer", "134553"),
           _row("Arsenal U21", "EFL Trophy", "Soccer", "137301"),
           _row("Arsenal", "English Premier League", "Soccer", "133604")]


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("THUMBNAILS_DB", str(tmp_path / "thumbnails.db"))
    T.forget()
    yield
    T.forget()


def test_a_college_side_is_its_school_in_its_own_sport():
    assert T.pick(MERCYHURST, "Mercyhurst Lakers", "ncaab")["idTeam"] == "151519"
    assert T.pick(MERCYHURST, "Mercyhurst Lakers", "ncaaw")["idTeam"] == "156817"
    assert T.pick(MERCYHURST, "Mercyhurst Lakers", "ncaaf")["idTeam"] == "157082"


def test_the_lakers_of_the_nba_are_never_a_colleges():
    lakers = [_row("Los Angeles Lakers", "NBA", "Basketball", "134867")]
    assert T.pick(MERCYHURST, "Los Angeles Lakers", "nba") is None
    assert T.pick(lakers, "Mercyhurst Lakers", "ncaab") is None
    assert T.pick(lakers, "Los Angeles Lakers", "nba")["idTeam"] == "134867"


def test_a_club_is_its_first_team_in_its_own_league():
    assert T.pick(ARSENAL, "Arsenal", "epl")["idTeam"] == "133604"
    # The Champions League: a first team, never a youth or reserve side.
    assert T.pick(ARSENAL[:2], "Arsenal", "ucl") is None
    assert T.pick(ARSENAL, "Arsenal", "ucl")["idTeam"] == "133604"
    brighton = [_row("Brighton and Hove Albion", "English Premier League", "Soccer", "133619")]
    assert T.pick(brighton, "Brighton & Hove Albion", "epl")["idTeam"] == "133619"


def test_a_school_said_two_ways_and_a_mascot_of_two_words():
    uconn = [_row("Connecticut", "NCAA Division I Basketball Mens", "Basketball", "138703")]
    assert T.pick(uconn, "UConn Huskies", "ncaab")["idTeam"] == "138703"
    bama = [_row("Alabama A and M", "NCAA Division 1", "American Football", "136982"),
            _row("Alabama", "NCAA Division 1", "American Football", "136168")]
    assert T.pick(bama, "Alabama Crimson Tide", "ncaaf")["idTeam"] == "136168"


def test_an_unknown_league_is_never_guessed():
    assert T.pick(ARSENAL, "Arsenal", "mls") is None
    assert T.logo_url("Arsenal", "mls") == ""


def test_a_lookup_keeps_the_logo_and_dress_serves_it(monkeypatch):
    asked = []

    def get(url, json_body=True):
        asked.append(url)
        if json_body:
            return {"search": MERCYHURST}
        return b"\x89PNG fake", "image/png"

    team = T.team_key("ncaab", "Mercyhurst Lakers")
    assert T.lookup(team, "ncaab", "Mercyhurst Lakers", get=get) == "found"
    assert asked[0].startswith(T.BASE + "/search/team/")
    assert asked[-1].endswith("/151519.png/tiny")
    assert T.image(team) == b"\x89PNG fake"
    games = [{"league": "NCAAB", "card": {"home": "Coppin State Eagles", "away": "Mercyhurst Lakers"}}]
    dressed = T.dress(games, {"NCAAB": "ncaab"})
    assert dressed[0]["card"]["away_logo"].startswith(f"/api/team-logo/{team}.png?v=")
    assert dressed[0]["card"]["home_logo"] == ""
    # A copy: the caller's card is not changed.
    assert "away_logo" not in games[0]["card"]


def test_no_match_is_remembered_not_asked_every_time():
    team = T.team_key("nba", "Nowhere Ghosts")
    assert T.lookup(team, "nba", "Nowhere Ghosts", get=lambda url, json_body=True: {"search": []}) == "none"
    state = T._states()[team]
    assert not T._due(state, state[2] + 86400)
    assert T._due(state, state[2] + (T.NONE_DAYS + 1) * 86400)


def test_without_the_key_nothing_is_queued(monkeypatch):
    monkeypatch.setattr(T, "enabled", lambda: False)
    started = []
    monkeypatch.setattr(T, "_start", lambda: started.append(1))
    assert T.logo_url("Los Angeles Lakers", "nba") == ""
    assert started == [] and T._QUEUE.empty()


def test_with_the_key_a_new_team_is_queued_and_the_page_never_waits(monkeypatch):
    monkeypatch.setattr(T, "enabled", lambda: True)
    started = []
    monkeypatch.setattr(T, "_start", lambda: started.append(1))
    assert T.logo_url("Los Angeles Lakers", "nba") == ""
    assert T.logo_url("Los Angeles Lakers", "nba") == ""
    assert T._QUEUE.qsize() == 1 and started
    while not T._QUEUE.empty():
        T._QUEUE.get_nowait()


def test_the_key_is_a_paid_key_staging_never_holds():
    import spend_guard

    assert "SPORTSDB_API_KEY" in spend_guard.PAID_CREDENTIALS


def test_a_kept_logo_is_served_from_fam(monkeypatch):
    from fastapi.testclient import TestClient

    import app as appmod

    team = T.team_key("nba", "Los Angeles Lakers")
    T.lookup(team, "nba", "Los Angeles Lakers",
             get=lambda url, json_body=True: {"search": [_row("Los Angeles Lakers", "NBA", "Basketball", "134867")]}
             if json_body else (b"\x89PNG lakers", "image/png"))
    client = TestClient(appmod.app)
    got = client.get(f"/api/team-logo/{team}.png?v=x")
    assert got.status_code == 200 and got.content == b"\x89PNG lakers"
    assert "immutable" in got.headers["cache-control"]
    assert client.get("/api/team-logo/nba-nobody-here.png").status_code == 404
    assert client.get("/api/team-logo/..%2Fsecrets.png").status_code == 404


def test_both_clients_draw_the_logo_over_the_initials():
    fn = HTML.split("function teamLogoHTML", 1)[1][:700]
    assert 'onerror="this.remove()"' in fn and "logo-on" in fn and "teamBadge(name)" in fn
    assert "c.away_logo" in HTML and "c.home_logo" in HTML
    assert "homeLogo = (try? c.decodeIfPresent(String.self, forKey: .homeLogo))" in API_SWIFT
    assert "func mark(_ name: String, logo: String, size: CGFloat = 18)" in SWIFT
    assert "model.api.picture(logo)" in SWIFT


def test_every_card_the_server_sends_out_is_dressed():
    import inspect

    import topics

    src = inspect.getsource(topics)
    assert '"teams": with_logos(followed_games(interests, now, held_all))' in src
    assert src.count("with_logos(followed_games(interests, now, held_all))") == 2
    assert '"sports": with_logos(sports)' in src
