"""§857: a game episode is given both sides, the players each leans on and,
once it starts, the box score.

Brady (12.10): "Surface level, repetitive, and says nothing about injuries,
players to watch, play style". The writer had a game's status, two records
and two last results: a two-team question resolved no player report at all
(`pick_team` answers one team or none), and nothing read a box score.

BALLDONTLIE answers from a stub in its published field names; nothing
reaches the network.
"""
from __future__ import annotations

import asyncio
import dataclasses
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import balldontlie  # noqa: E402
import balldontlie_scores  # noqa: E402
import config  # noqa: E402
import episode_intelligence as ei  # noqa: E402
import live_facts  # noqa: E402
import live_sources  # noqa: E402
import score_guard  # noqa: E402

NUGGETS = {"id": 8, "full_name": "Denver Nuggets", "name": "Nuggets"}
WARRIORS = {"id": 10, "full_name": "Golden State Warriors", "name": "Warriors"}
NBA = balldontlie.LEAGUES["nba"]
NFL = balldontlie.LEAGUES["nfl"]


def use(monkeypatch, **changes):
    changes.setdefault("balldontlie_api_key", "bdl-test-key")
    changes.setdefault("balldontlie_tier", "all-access")
    patched = dataclasses.replace(config.settings, **changes)
    for module in (balldontlie, balldontlie_scores, live_facts, live_sources, ei):
        monkeypatch.setattr(module, "settings", patched)
    return patched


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


def run(coro):
    return asyncio.run(coro)


def stat(pid, first, last, team, minutes, pts, reb=0, ast=0, fgm=0, fga=0, fg3m=0):
    return {"player": {"id": pid, "first_name": first, "last_name": last,
                       "team_id": team["id"]},
            "team": {"id": team["id"]}, "min": minutes, "pts": pts, "reb": reb,
            "ast": ast, "fgm": fgm, "fga": fga, "fg3m": fg3m}


BOX = [
    stat(15, "Nikola", "Jokic", NUGGETS, "34:10", 31, 12, 9, 12, 19, 1),
    stat(27, "Jamal", "Murray", NUGGETS, "33", 6, 3, 5, 2, 13, 0),
    stat(1, "Michael", "Porter Jr.", NUGGETS, "30", 18, 7, 1, 7, 14, 4),
    stat(50, "Bench", "Guy", NUGGETS, "4", 2),
    stat(30, "Stephen", "Curry", WARRIORS, "35", 28, 4, 6, 10, 21, 6),
    stat(22, "Andrew", "Wiggins", WARRIORS, "0", 0),
]


# --------------------------------------------------------------------------
# The lines
# --------------------------------------------------------------------------
def test_key_rows_are_the_busiest_said_in_order_of_points():
    rows = [r for r in BOX if r["team"]["id"] == 8]
    picked = balldontlie.key_rows(NBA, rows, 3)
    assert [r["player"]["last_name"] for r in picked] == ["Jokic", "Porter Jr.", "Murray"]


def test_a_quiet_starter_is_named_beside_the_scorers():
    """Murray's six in 33 minutes is in the box facts: that is how 'a player
    who hasn't done much' gets said at all."""
    said = balldontlie_scores.box_facts(NBA, BOX, [NUGGETS, WARRIORS], live=True)
    text = " ".join(said)
    assert "Jamal Murray has 6 points, 3 rebounds and 5 assists in 33 minutes so far in this game" in text
    assert "making 2 of 13 shots" in text
    assert "Andrew Wiggins" not in text  # no minutes, not named
    assert said[0] == "For the Denver Nuggets, from the box score of this game so far:"


def test_a_box_line_is_never_heard_as_a_score():
    for row in BOX:
        for live in (True, False):
            line = balldontlie.box_line(NBA, row, live)
            assert score_guard.scores_in(line) == [], line


def test_football_lines_say_the_passer_runner_and_receiver():
    chiefs = {"id": 12}
    rows = [
        {"player": {"id": 1, "first_name": "Patrick", "last_name": "Mahomes"},
         "team": chiefs, "passing_attempts": 30, "passing_completions": 21,
         "passing_yards": 245, "passing_touchdowns": 2, "passing_interceptions": 1,
         "rushing_attempts": 4, "rushing_yards": 18},
        {"player": {"id": 2, "first_name": "Isiah", "last_name": "Pacheco"},
         "team": chiefs, "rushing_attempts": 15, "rushing_yards": 71},
        {"player": {"id": 3, "first_name": "Travis", "last_name": "Kelce"},
         "team": chiefs, "receptions": 7, "receiving_yards": 82,
         "receiving_touchdowns": 1},
    ]
    picked = balldontlie.key_rows(NFL, rows, 3)
    assert [r["player"]["last_name"] for r in picked] == ["Mahomes", "Pacheco", "Kelce"]
    live = balldontlie.box_line(NFL, rows[0], True)
    assert live == ("Patrick Mahomes has completed 21 of 30 passes for 245 yards, "
                    "2 touchdowns and 1 interception and run 4 times for 18 yards "
                    "so far in this game.")
    assert balldontlie.box_line(NFL, rows[1], False) == "Isiah Pacheco ran 15 times for 71 yards."
    for row in rows:
        assert score_guard.scores_in(balldontlie.box_line(NFL, row, True)) == []


def test_a_league_with_no_box_score_has_no_lines():
    nhl = balldontlie.LEAGUES["nhl"]
    assert balldontlie.key_rows(nhl, BOX, 3) == []
    assert run(balldontlie_scores.game_box(None, nhl, 1, final=True)) == []


# --------------------------------------------------------------------------
# Meetings this season
# --------------------------------------------------------------------------
def game(gid, home, away, hs, as_, state="final", when="2026-11-03T02:00:00Z"):
    return {"id": gid, "home_team": home, "visitor_team": away,
            "home_team_score": hs, "visitor_team_score": as_,
            "status_state": state, "datetime": when}


def test_this_seasons_meetings_are_said_and_vouched_for():
    rows = [game(1, NUGGETS, WARRIORS, 112, 120),
            game(2, NUGGETS, {"id": 3, "full_name": "Phoenix Suns"}, 100, 90),
            game(9, WARRIORS, NUGGETS, 0, 0, state="scheduled",
                 when="2026-12-11T03:00:00Z")]
    said = balldontlie_scores.meeting_facts(NBA, NUGGETS, WARRIORS, rows, skip_id=9)
    assert len(said) == 1
    assert said[0].startswith("Earlier this season the Golden State Warriors beat "
                              "the Denver Nuggets 120 to 112")


def test_no_meeting_yet_is_said_as_the_schedule_has_it():
    rows = [game(2, NUGGETS, {"id": 3, "full_name": "Phoenix Suns"}, 100, 90)]
    said = balldontlie_scores.meeting_facts(NBA, NUGGETS, WARRIORS, rows)
    assert said == ["The Denver Nuggets and the Golden State Warriors have not "
                    "met yet this season, per the league's schedule."]


# --------------------------------------------------------------------------
# The game report: both sides
# --------------------------------------------------------------------------
def brief(entity, query):
    return SimpleNamespace(live_entity=entity, subject=entity, query=query,
                           live_domain="sports", live_route="", category="")


def test_two_teams_named_resolve_to_a_game_not_to_nothing(wire, monkeypatch):
    use(monkeypatch)
    wire.routes["/nba/v1/teams"] = {"data": [NUGGETS, WARRIORS]}
    source = balldontlie.PlayerReports()
    entity = run(source.resolve(brief("Denver Nuggets, Golden State Warriors",
                                      "Nuggets and Warriors meet tonight NBA")))
    assert entity is not None and entity.id == "nba:game:8-10"
    assert entity.label == "Denver Nuggets and Golden State Warriors"
    # One team named still resolves to its own report.
    entity = run(source.resolve(brief("Denver Nuggets", "Denver Nuggets injuries NBA")))
    assert entity is not None and entity.id == "nba:team:8"


def test_a_game_report_reads_both_sides(wire, monkeypatch):
    use(monkeypatch)
    wire.routes["/nba/v1/teams"] = {"data": [NUGGETS, WARRIORS]}
    last = game(77, NUGGETS, WARRIORS, 112, 120)
    wire.routes["/nba/v1/games"] = {"data": [last]}
    wire.routes["/nba/v1/stats"] = {"data": BOX}
    wire.routes["/nba/v1/player_injuries"] = {"data": [
        {"player": {"id": 27, "first_name": "Jamal", "last_name": "Murray",
                    "team_id": 8}, "status": "Questionable",
         "description": "Hamstring tightness"}]}
    wire.routes["/nba/v1/season_averages"] = lambda p: {"data": [
        {"player_id": p["player_id"], "games_played": 20, "pts": 25.1,
         "reb": 11.0, "ast": 9.2, "fg_pct": 0.58}]}
    source = balldontlie.PlayerReports()
    entity = run(source.resolve(brief("Denver Nuggets, Golden State Warriors",
                                      "Nuggets Warriors NBA")))
    facts = run(source.fetch(entity))
    assert facts is not None and facts.kind == live_facts.PLAYER_REPORT
    text = " ".join(facts.facts)
    assert "Jamal Murray is listed as questionable" in text
    assert "In the Denver Nuggets' last game" in text
    assert "Nikola Jokic had 31 points, 12 rebounds and 9 assists in 34 minutes" in text
    assert "Stephen Curry had 28 points" in text  # the other side too
    assert "Nikola Jokic has averaged 25.1 points" in text
    paths = {p for p, _ in wire.sent}
    assert "/nba/v1/stats" in paths and "/nba/v1/player_injuries" in paths
    box_ask = next(params for p, params in wire.sent if p == "/nba/v1/stats")
    assert box_ask["game_ids[]"] == [77]


def test_a_plan_that_cannot_read_box_scores_never_asks(wire, monkeypatch):
    use(monkeypatch, balldontlie_tier="free")
    assert run(balldontlie_scores.game_box(balldontlie.Client(), NBA, 77, final=True)) == []
    assert wire.sent == []


# --------------------------------------------------------------------------
# The outlines (C), off until measured
# --------------------------------------------------------------------------
def ei_brief(structure, domain="sports", outcome=False):
    b = ei.Brief(query="Nuggets Warriors tonight")
    b.structure, b.live_domain, b.outcome_dependent = structure, domain, outcome
    return b


def test_the_old_outlines_stand_while_sports_depth_is_off(monkeypatch):
    use(monkeypatch, sports_depth=False)
    note = ei.build_structure_note(ei_brief("sports_preview"))
    assert ei.STRUCTURES["sports_preview"] in note
    assert "under way, that is the shape instead" not in note
    live = ei.build_structure_note(ei_brief("breaking", outcome=True))
    assert ei.STRUCTURES["in_progress"] in live


def test_sports_depth_reads_the_player_and_injury_outlines(monkeypatch):
    use(monkeypatch, sports_depth=True)
    note = ei.build_structure_note(ei_brief("sports_preview"))
    assert ei.SPORTS_DEPTH_SHAPES["sports_preview"] in note
    # Injuries last, and only a leading player's (§878, sports-injuries-last).
    assert "one sentence on that absence" in note and "how each team plays" in note
    # The game may already be on: the scoreboard, never the brief, decides.
    assert ei.SPORTS_DEPTH_SHAPES["in_progress"] in note
    assert "who has been quiet" in note
    live = ei.build_structure_note(ei_brief("breaking", outcome=True))
    assert ei.SPORTS_DEPTH_SHAPES["in_progress"] in live
    assert ei.STRUCTURES["in_progress"] not in live


def test_sports_depth_leaves_every_other_question_alone(monkeypatch):
    use(monkeypatch, sports_depth=True)
    election = ei.build_structure_note(ei_brief("breaking", domain="elections", outcome=True))
    assert ei.STRUCTURES["in_progress"] in election
    assert ei.build_structure_note(ei_brief("explainer", domain="")) == \
        ei.build_structure_note(ei_brief("explainer", domain=""))
    assert "scoreboard says this game" not in ei.build_structure_note(ei_brief("explainer", domain=""))


def test_the_research_brief_keeps_a_previews_own_material():
    """A preview's injuries, players and play style live in previews: the
    search may not be told to leave them out (B)."""
    text = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             "episode_intelligence.py")).read()
    assert "**A game that has not\n  finished is the exception**" in text
    assert '"Nuggets Warriors injury report"' in text


def test_sports_depth_is_off_by_default_and_copied_into_env_example(monkeypatch):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assert "\nSPORTS_DEPTH=0\n" in open(os.path.join(root, ".env.example")).read()
    monkeypatch.delenv("SPORTS_DEPTH", raising=False)
    assert config.Settings().sports_depth is False


# --------------------------------------------------------------------------
# What the first writing runs showed (§857)
# --------------------------------------------------------------------------
def test_a_kickoff_time_said_aloud_is_not_a_score():
    """The Patriots-Vikings run lost its opening - the sentence with the
    kickoff - to "score 8-15 is not on the scoreboard"."""
    assert score_guard.scores_in("kickoff at eight-fifteen Eastern on Amazon Prime") == []
    assert score_guard.scores_in("Tonight, at eight-fifteen Eastern, it is settled.") == []
    assert score_guard.scores_in("Tip-off is at 7-30 ET.") == []
    # A record beside a conference's name is still a number held to the scoreboard.
    assert score_guard.scores_in("an 8-15 Eastern Conference team") == [(8, 15)]
    assert score_guard.scores_in("went 10-7 in Pacific Division play") == [(10, 7)]
    assert score_guard.scores_in("the Bills lead 21-14 in the third") == [(21, 14)]


def test_write_py_installs_the_live_providers_the_server_does():
    """Both runs printed "no sports provider is configured": write.py never
    registered what `app.py` registers at startup, so no sports episode
    written there had a scoreboard or a player report."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    text = open(os.path.join(root, "write.py")).read()
    main = text[text.index("async def main"):]
    assert main.index("live_sources.install()") < main.index("plan = plan_episode(")
    assert "plan, \"players\"" in main


def test_a_row_with_no_figures_says_nothing_rather_than_half_a_line():
    row = {"player": {"id": 1, "first_name": "No", "last_name": "Stats"}, "team": {"id": 8},
           "min": "12"}
    assert balldontlie.box_line(NBA, row, True) == ""


def test_a_local_derby_score_is_still_a_score():
    assert score_guard.scores_in("a 2-1 local derby win") == [(2, 1)]
    assert score_guard.scores_in("kickoff at 7-30 local time") == []


def test_the_box_cache_forgets_what_is_past_use(monkeypatch, wire):
    use(monkeypatch)
    balldontlie_scores.BOXES[("nba", 1)] = (0.0, [{"old": True}])
    run(balldontlie_scores.game_box(balldontlie.Client(), NBA, 2, final=True))
    assert ("nba", 1) not in balldontlie_scores.BOXES and ("nba", 2) in balldontlie_scores.BOXES


# --------------------------------------------------------------------------
# The review's findings (§857)
# --------------------------------------------------------------------------


def test_a_box_line_never_vouches_for_a_score():
    """"15 points, 2 rebounds and 3 assists in 9 minutes" paired every two of
    its numbers into a score the guard then let through."""
    line = balldontlie.box_line(NBA, stat(30, "Stephen", "Curry", WARRIORS, "9", 15, 2, 3, 5, 7), True)
    assert score_guard.is_line(line)
    allowed = score_guard._pairs_in_facts([s for s in ["Warriors lead Nuggets 28 to 22.", line]
                                           if not score_guard.is_line(s)])
    allowed |= score_guard._report_pairs([line])
    assert frozenset((15, 9)) not in allowed and frozenset((7, 5)) not in allowed
    assert frozenset((28, 22)) in allowed


def test_every_line_the_scoreboard_writes_is_known_as_a_line():
    said = balldontlie_scores.box_facts(NBA, BOX, [NUGGETS, WARRIORS], live=True)
    said += balldontlie_scores.box_facts(NBA, BOX, [NUGGETS, WARRIORS], live=False)
    rows = [game(1, NUGGETS, WARRIORS, 112, 120)]
    said += balldontlie_scores.meeting_facts(NBA, NUGGETS, WARRIORS, rows)
    chiefs = {"id": 12}
    for row in ({"player": {"first_name": "A", "last_name": "B"}, "team": chiefs,
                 "passing_attempts": 3, "passing_completions": 2, "passing_yards": 9},
                {"player": {"first_name": "A", "last_name": "B"}, "team": chiefs,
                 "rushing_attempts": 3, "rushing_yards": 9},
                {"player": {"first_name": "A", "last_name": "B"}, "team": chiefs,
                 "receptions": 1, "receiving_yards": 9}):
        said += [balldontlie.box_line(NFL, row, True), balldontlie.box_line(NFL, row, False)]
    assert said and all(score_guard.is_line(s) for s in said), \
        [s for s in said if not score_guard.is_line(s)]
    # The game's own sentences are not lines.
    for own in ("Golden State Warriors lead Denver Nuggets 28 to 22.",
                "They are in 5:21 - 2nd Quarter.",
                "The Denver Nuggets have won 12 and lost 9 this season, per the league's standings."):
        assert not score_guard.is_line(own)


def test_a_box_read_during_the_game_is_never_the_finished_games(monkeypatch, wire):
    use(monkeypatch)
    calls = []
    wire.routes["/nba/v1/stats"] = lambda p: calls.append(1) or {"data": BOX}
    client = balldontlie.Client()
    run(balldontlie_scores.game_box(client, NBA, 5, final=False))
    run(balldontlie_scores.game_box(client, NBA, 5, final=False))
    assert len(calls) == 1  # held a minute while live
    run(balldontlie_scores.game_box(client, NBA, 5, final=True))
    assert len(calls) == 2  # read again once final
    run(balldontlie_scores.game_box(client, NBA, 5, final=True))
    assert len(calls) == 2


def test_a_players_question_naming_two_teams_stays_a_players(wire, monkeypatch):
    use(monkeypatch)
    knicks = {"id": 20, "full_name": "New York Knicks", "name": "Knicks"}
    celtics = {"id": 2, "full_name": "Boston Celtics", "name": "Celtics"}
    wire.routes["/nba/v1/teams"] = {"data": [knicks, celtics]}
    source = balldontlie.PlayerReports()
    b = SimpleNamespace(live_entity="Jalen Brunson",
                        subject="Jalen Brunson against the Boston Celtics",
                        query="How did Jalen Brunson of the New York Knicks play against the Boston Celtics NBA",
                        live_domain="sports", live_route="", category="")
    entity = run(source.resolve(b))
    assert entity is None or ":game:" not in entity.id


def test_short_names_place_a_game_only_in_a_named_league(wire, monkeypatch):
    use(monkeypatch)
    nhl = [{"id": 1, "full_name": "Florida Panthers", "name": "Panthers"},
           {"id": 2, "full_name": "New York Rangers", "name": "Rangers"}]
    balldontlie_scores.TEAMS["nhl"] = (9e18, {t["id"]: t for t in nhl})
    source = balldontlie.PlayerReports()
    unplaced = SimpleNamespace(live_entity="Panthers, Rangers", subject="Panthers, Rangers",
                               query="Panthers vs Rangers tonight", live_domain="sports",
                               live_route="", category="")
    entity = run(source.resolve(unplaced))
    assert entity is None or ":game:" not in entity.id
    wire.routes["/nhl/v1/teams"] = {"data": nhl}
    placed = SimpleNamespace(live_entity="Panthers, Rangers", subject="Panthers, Rangers",
                             query="Panthers vs Rangers tonight NHL", live_domain="sports",
                             live_route="", category="")
    entity = run(source.resolve(placed))
    assert entity is not None and entity.id == "nhl:game:1-2"


def test_a_zone_before_a_schools_name_is_a_score():
    assert score_guard.scores_in("Toledo's 31-24 Central Michigan win") == [(31, 24)]
    assert score_guard.scores_in("a 28-21 Eastern Washington win") == [(28, 21)]
    assert score_guard.scores_in("a 3-1 Pacific win") == [(3, 1)]
