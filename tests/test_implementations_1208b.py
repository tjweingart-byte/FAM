"""The second 12.8.26 packet ("implementations II").

1. Made for you: "Cal Football" was read by its words, and the tree's
   "football" is soccer, so five Champions League games were "Related to Cal
   Football". The owner: "A because you listened should only be directly
   adjacent, and a users interests should have priority over the because
   you listened episodes." (Ranking tests in `test_mfy_topics_713.py`.)
2. Pick up where you left off: "just have the title, not the descriptive
   sentences". (`test_packet_1103.py`.)
3. Score cards: "Make it more like google" - "DAL vs SEA", the logos with
   the score between them. The short names come from the provider's own
   catalogue.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import balldontlie_scores as bs  # noqa: E402
import team_logos  # noqa: E402


def test_a_sides_short_name_is_the_catalogues(monkeypatch):
    monkeypatch.setitem(bs.TEAMS, "nfl", (0.0, {
        1: {"full_name": "Dallas Cowboys", "abbreviation": "DAL"},
        2: {"full_name": "Seattle Seahawks", "abbreviation": "sea"},
        3: {"full_name": "Nobody Long", "abbreviation": "TOOLONGNAME"}}))
    assert bs.team_abbreviation("Dallas Cowboys", "nfl") == "DAL"
    assert bs.team_abbreviation("Seattle Seahawks", "nfl") == "SEA"
    # Never a made-up one: not held, wrong league, or not a short name.
    assert bs.team_abbreviation("Seattle Seahawks", "nba") == ""
    assert bs.team_abbreviation("Denver Broncos", "nfl") == ""
    assert bs.team_abbreviation("Nobody Long", "nfl") == ""


def test_every_dressed_card_carries_both_short_names(monkeypatch):
    monkeypatch.setitem(bs.TEAMS, "nfl", (0.0, {
        1: {"full_name": "Dallas Cowboys", "abbreviation": "DAL"}}))
    monkeypatch.setattr(team_logos, "logo_url", lambda *a, **k: "")
    [game] = team_logos.dress([{"league": "NFL", "card": {
        "state": "final", "home": "Seattle Seahawks", "away": "Dallas Cowboys",
        "home_score": 36, "away_score": 10}}], {"NFL": "nfl"})
    assert game["card"]["away_abbr"] == "DAL" and game["card"]["home_abbr"] == ""
