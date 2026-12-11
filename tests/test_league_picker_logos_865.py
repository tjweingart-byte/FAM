"""§865: Explore's league picker wears the leagues' own marks.

The owner, 12.11, over the picker's lettered squares: "This should have
actual league logos". `/api/explore/live` carries `league_marks` - each
picker league whose mark is approved on Team logos (§842) - and both
clients draw it in the square, keeping the lettering only where a mark is
not approved or fails to load. No network.
"""
from __future__ import annotations

from pathlib import Path

import team_logos as T
import topics

ROOT = Path(__file__).resolve().parent.parent
INDEX = (ROOT / "static" / "index.html").read_text()
SWIFT = (ROOT / "ios" / "FAM" / "FAM" / "Views" / "LiveCards.swift").read_text()
API = (ROOT / "ios" / "FAM" / "FAM" / "API.swift").read_text()


def test_only_approved_marks_are_sent(monkeypatch):
    approved = {"nfl": "/api/logo/leagues/nfl.png?v=1", "ucl": "/api/logo/leagues/ucl.png?v=2"}
    monkeypatch.setattr(T, "league_logo", lambda key: approved.get(key, ""))
    monkeypatch.setattr(T, "mark_ground", lambda key: "dark" if key == "ucl" else "light")
    marks = T.filter_marks(topics.SPORT_FILTER_LEAGUES)
    assert marks == {"nfl": {"logo": approved["nfl"], "ground": "light"},
                     "ucl": {"logo": approved["ucl"], "ground": "dark"}}


def test_every_picker_league_has_a_mark_to_approve():
    assert topics.SPORT_FILTER_LEAGUES <= set(T.LEAGUE_MARKS)


def test_the_rails_carry_the_marks(monkeypatch):
    from fastapi.testclient import TestClient

    import app as A

    monkeypatch.setattr(T, "filter_marks", lambda keys: {"nba": {"logo": "/x.png", "ground": "light"}})
    body = TestClient(A.app).get("/api/explore/live").json()
    assert body["league_marks"] == {"nba": {"logo": "/x.png", "ground": "light"}}


def test_web_draws_the_mark_and_falls_back_to_lettering():
    block = INDEX[INDEX.index("function openSportsFilter"):INDEX.index("function placeSportsFilter")]
    assert "liveRails.league_marks" in block
    assert 'onerror="sportsMarkFailed(this)"' in block
    assert "teamLogoSrc(logo)" in block
    assert "function sportsMarkFailed" in INDEX


def test_phone_draws_the_mark_and_falls_back_to_lettering():
    assert "leagueMarks" in API and "struct LeagueMark" in API
    assert "marks: page?.leagueMarks" in SWIFT
    assert "struct LeagueSquareMark" in SWIFT
    assert "failed = true" in SWIFT[SWIFT.index("struct LeagueSquareMark"):]
