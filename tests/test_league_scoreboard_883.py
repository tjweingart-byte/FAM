"""§883: the scoreboard is asked for a named team or a named league.

The owner (12.12), after the score guard removed every article score from the
eval's sports episodes: "always look up the scoreboard for a named team or
league". A league named by its own name routes to the scoreboard and resolves
to the league's latest results and the top of its table; a team's lookup
carries its earlier finals too; the guard reads a table as a season, not a
game. No network: `live_sources._json` is stubbed as in `test_scores_277`.
"""
from __future__ import annotations

import asyncio
import dataclasses
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import balldontlie  # noqa: E402
import balldontlie_scores as bs  # noqa: E402
import config  # noqa: E402
import live_facts  # noqa: E402
import live_route  # noqa: E402
import live_sources  # noqa: E402
import score_guard  # noqa: E402
import story_sources  # noqa: E402

NOW = datetime.now(timezone.utc)
COWBOYS = {"id": 9, "full_name": "Dallas Cowboys", "name": "Cowboys"}
SEAHAWKS = {"id": 28, "full_name": "Seattle Seahawks", "name": "Seahawks"}
LIONS = {"id": 11, "full_name": "Detroit Lions", "name": "Lions"}
GIANTS = {"id": 19, "full_name": "New York Giants", "name": "Giants"}


def use(monkeypatch, **changes):
    changes.setdefault("balldontlie_api_key", "bdl-key")
    changes.setdefault("balldontlie_tier", "goat")
    patched = dataclasses.replace(config.settings, **changes)
    for module in (balldontlie, bs, live_sources, story_sources):
        monkeypatch.setattr(module, "settings", patched)
    return patched


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    for name in ("TEAMS", "STANDINGS", "SCHEDULES", "CARDS", "SWEPT_AT", "FAILURES"):
        monkeypatch.setattr(bs, name, {})


@pytest.fixture
def wire(monkeypatch):
    sent: list = []
    routes: dict = {}

    async def fake_json(url, headers, params, timeout):
        path = url.split("api.balldontlie.io", 1)[1]
        sent.append((path, dict(params)))
        answer = routes.get(path)
        if callable(answer):
            answer = answer(params)
        return answer if answer is not None else {"data": []}

    monkeypatch.setattr(live_sources, "_json", fake_json)
    return SimpleNamespace(sent=sent, routes=routes)


def game(gid, home, away, hs, as_, days_ago, state="final"):
    return {"id": gid, "home_team": home, "visitor_team": away,
            "home_team_score": hs, "visitor_team_score": as_,
            "status_state": state,
            "date": (NOW - timedelta(days=days_ago)).isoformat()}


def brief(text, entity=""):
    return SimpleNamespace(live_entity=entity, subject=text, query=text,
                           live_domain="sports", live_route="", category="",
                           named_slot="")


def run(coro):
    return asyncio.run(coro)


# --------------------------------------------------------------------------
# Routing a named league
# --------------------------------------------------------------------------
@pytest.mark.parametrize("text,league", [
    ("The NFL's biggest storylines this week", "nfl"),
    ("What is happening with the Premier League title race", "epl"),
    ("What's going on in the NBA this week", "nba"),
    ("What's new in college football this week", "ncaaf"),
    ("What's happening in the Champions League", "ucl"),
])
def test_a_league_named_by_its_own_name_is_found(text, league):
    assert live_route.leagues_in(text)[:1] == [league]


@pytest.mark.parametrize("text", [
    "shooting some basketball after work", "golf tips for beginners",
    "What's new with the Faroe Islands football league", "a deeply nested loop",
    "how to play hockey"])
def test_a_sport_word_alone_is_not_a_league(text):
    assert live_route.leagues_in(text) == []


def test_a_named_league_routes_to_the_scoreboard(monkeypatch):
    monkeypatch.setattr(live_route, "_can_serve", lambda domain: domain == "sports")
    b = SimpleNamespace(live_domain="", query="What's happening in the Champions League",
                        live_entity="", subject="")
    domain, why = live_route.route(b)
    assert domain == "sports" and "ucl" in why


def test_the_route_still_only_asks(monkeypatch):
    monkeypatch.setattr(live_route, "_can_serve", lambda domain: True)
    b = SimpleNamespace(live_domain="", query="The NFL this week", live_entity="",
                        subject="", live_route="", live_route_why="")
    live_route.apply(b)
    assert b.live_route == "sports" and b.live_domain == ""


# --------------------------------------------------------------------------
# A league's latest results and table
# --------------------------------------------------------------------------
def test_a_named_league_resolves_to_its_results_and_table(wire, monkeypatch):
    use(monkeypatch)
    wire.routes["/nfl/v1/teams"] = {"data": [COWBOYS, SEAHAWKS, LIONS, GIANTS]}
    wire.routes["/nfl/v1/games"] = {"data": [
        game(1, SEAHAWKS, COWBOYS, 36, 10, 4),
        game(2, LIONS, GIANTS, 24, 24, 5),
        game(3, GIANTS, LIONS, 0, 0, 0, state="in_progress"),
    ]}
    wire.routes["/nfl/v1/standings"] = {"data": [
        {"team": LIONS, "wins": 11, "losses": 2, "playoff_seed": 1},
        {"team": COWBOYS, "wins": 5, "losses": 8}]}
    source = bs.ScoreBoard()
    entity = run(source.resolve(brief("The NFL's biggest storylines this week")))
    assert entity is not None and entity.id == "nfl:league"
    facts = run(source.fetch(entity))
    assert facts.status == live_facts.FINAL
    assert facts.facts[0] == "The NFL's latest results, from its scoreboard."
    said = " ".join(facts.facts)
    assert "Seattle Seahawks beat Dallas Cowboys 36 to 10" in said
    assert "Detroit Lions and New York Giants drew 24 to 24" in said
    # A game under way is never a result.
    assert "0 to 0" not in said
    assert "The Detroit Lions have won 11 and lost 2" in said
    # Only the table's rows that carry a place.
    assert "Dallas Cowboys have won 5" not in said
    # The week asked by date, in one request.
    asked = [q for p, q in wire.sent if p == "/nfl/v1/games"]
    assert asked and len(asked[-1]["dates[]"]) == bs.RECENT_DAYS + 1


def test_the_guard_vouches_for_a_league_result_and_nothing_else(wire, monkeypatch):
    use(monkeypatch)
    wire.routes["/nfl/v1/teams"] = {"data": [COWBOYS, SEAHAWKS]}
    wire.routes["/nfl/v1/games"] = {"data": [game(1, SEAHAWKS, COWBOYS, 36, 10, 4)]}
    source = bs.ScoreBoard()
    facts = run(source.fetch(run(source.resolve(brief("the NFL this week")))))
    plan = SimpleNamespace(
        brief=SimpleNamespace(live_domain="sports"), players=None,
        live=live_facts.LiveLookup("sports", live_facts.FACTS, facts=facts))
    guard = score_guard.ScoreGuard(plan)
    assert guard.why_not("Seattle beat Dallas thirty-six to ten on Monday night.") == ""
    assert guard.why_not("Dallas lost 31-10 to Seattle.") != ""


@pytest.mark.parametrize("zone", ["America/New_York", "Asia/Kolkata", "America/Sao_Paulo", "UTC"])
def test_the_day_and_the_start_time_vouch_for_no_score(zone):
    """§996: "36 to 10 on Saturday 19 December at 19:31 EST" let "31-10" and
    "36-19" through, and failed the test above one minute in every hour."""
    from zoneinfo import ZoneInfo

    for minute in range(60):
        at = datetime(2026, 12, 19, 23, minute, tzinfo=timezone.utc)
        when = at.astimezone(ZoneInfo(zone)).strftime("on %A %d %B at %H:%M %Z")
        for said, pair in ((f"Seattle Seahawks beat Dallas Cowboys 36 to 10 {when}.", (36, 10)),
                           (f"Their last game: the Cowboys lost to the Seahawks 36 to 10 {when}.", (36, 10)),
                           (f"The Cowboys have won 5 and lost 8. It starts {when}.", (5, 8))):
            assert score_guard._pairs_in_facts([said]) == {frozenset(pair)}, said
    assert score_guard._pairs_in_facts(
        ["The Lions beat the Bears 24 to 17 on December 5 at 1:05 PM."]) == {frozenset((24, 17))}


def test_a_league_with_nothing_finished_and_no_table_says_nothing(wire, monkeypatch):
    use(monkeypatch)
    wire.routes["/nfl/v1/teams"] = {"data": [COWBOYS]}
    source = bs.ScoreBoard()
    entity = run(source.resolve(brief("NFL news")))
    assert run(source.fetch(entity)) is None


def test_a_team_named_with_its_league_is_still_the_team(wire, monkeypatch):
    use(monkeypatch)
    wire.routes["/nfl/v1/teams"] = {"data": [COWBOYS, SEAHAWKS]}
    wire.routes["/nfl/v1/games"] = {"data": [game(1, SEAHAWKS, COWBOYS, 36, 10, 0)]}
    entity = run(bs.ScoreBoard().resolve(brief("the Dallas Cowboys in the NFL")))
    assert entity is not None and entity.id == "nfl:game:1"


def test_a_tournament_is_cut_to_the_week(wire, monkeypatch):
    use(monkeypatch)
    league = balldontlie.LEAGUES["fifa"]
    rows = [{"id": 1, "date": (NOW - timedelta(days=2)).isoformat()},
            {"id": 2, "date": (NOW - timedelta(days=30)).isoformat()},
            {"id": 3, "date": (NOW + timedelta(days=2)).isoformat()}]
    wire.routes["/fifa/worldcup/v1/matches"] = {"data": rows}
    got = run(bs.league_recent(bs.ScoreBoard().client, league))
    assert [r["id"] for r in got] == [1]


# --------------------------------------------------------------------------
# A team's earlier finals
# --------------------------------------------------------------------------
def test_a_team_carries_its_finals_before_the_last():
    league = balldontlie.LEAGUES["nfl"]
    rows = [game(1, SEAHAWKS, COWBOYS, 36, 10, 4), game(2, COWBOYS, LIONS, 20, 17, 11),
            game(3, GIANTS, COWBOYS, 14, 27, 18), game(4, COWBOYS, SEAHAWKS, 3, 6, 25),
            game(5, COWBOYS, GIANTS, 9, 9, 32)]
    rows.sort(key=bs.start_of)
    said = bs.earlier_finals(league, COWBOYS, rows)
    assert len(said) == bs.EARLIER_FINALS
    assert said[0].startswith("Before that, Dallas Cowboys beat Detroit Lions 20 to 17")
    assert not any("36 to 10" in s for s in said)  # the last one is schedule_facts'


# --------------------------------------------------------------------------
# A table is a season, not a game
# --------------------------------------------------------------------------
@pytest.mark.parametrize("sentence", [
    "Arsenal lead the Premier League, and on Saturday Liverpool drew at Leeds.",
    "Arsenal sit top of the Premier League, six points clear of Liverpool.",
    "Neither result touches the top of the table.",
    "Arsenal lead the table by six points.",
])
def test_a_table_place_is_not_a_game_state(sentence):
    plan = SimpleNamespace(brief=SimpleNamespace(live_domain="sports"),
                           live=None, players=None)
    assert score_guard.ScoreGuard(plan).why_not(sentence) == ""


@pytest.mark.parametrize("sentence", [
    "The Yankees scored twice in the top of the ninth.",
    "Arsenal lead Chelsea 2-1.",
])
def test_a_game_state_is_still_held_to_the_scoreboard(sentence):
    plan = SimpleNamespace(brief=SimpleNamespace(live_domain="sports"),
                           live=None, players=None)
    assert score_guard.ScoreGuard(plan).why_not(sentence) != ""


def test_a_named_league_never_shadows_a_team_placed_in_another(wire, monkeypatch):
    """§883 review: the first named league with no team of it used to answer
    at once, before the roster's league found the team the question named."""
    use(monkeypatch)
    wire.routes["/nba/v1/teams"] = {"data": [{"id": 1, "full_name": "Boston Celtics",
                                              "name": "Celtics"}]}
    wire.routes["/nfl/v1/teams"] = {"data": [COWBOYS, SEAHAWKS]}
    wire.routes["/nfl/v1/games"] = {"data": [game(1, SEAHAWKS, COWBOYS, 36, 10, 0)]}
    entity = run(bs.ScoreBoard().resolve(
        brief("the NBA, and the Dallas Cowboys", entity="Dallas Cowboys")))
    assert entity is not None and entity.id == "nfl:game:1"


def test_the_league_roundup_is_a_moving_set(wire, monkeypatch):
    use(monkeypatch)
    wire.routes["/nfl/v1/teams"] = {"data": [COWBOYS, SEAHAWKS]}
    wire.routes["/nfl/v1/games"] = {"data": [game(1, SEAHAWKS, COWBOYS, 36, 10, 4)]}
    source = bs.ScoreBoard()
    facts = run(source.fetch(run(source.resolve(brief("the NFL this week")))))
    assert facts.status == live_facts.FINAL and facts.moving
