"""§865: a game card opens its matchup page - records, the betting line,
season leaders and team stats - read from memory, filled on the sweep's
clock. Shapes are BALLDONTLIE's published specs (www.balldontlie.io/openapi).
"""
import asyncio
import re
from pathlib import Path

import pytest

import balldontlie
import balldontlie_scores as bs
import matchup

ROOT = Path(__file__).resolve().parent.parent


def _read(name):
    return (ROOT / name).read_text()


def _p(pid, first, last, num, pos="G"):
    return {"id": pid, "first_name": first, "last_name": last, "jersey_number": num,
            "position": pos}


NBA_PLAYERS = [_p(1, "Jamal", "Murray", "27"), _p(2, "Nikola", "Jokic", "15", "C"),
               _p(3, "Call", "Up", "9")]
NBA_AVG = [
    {"player": {"id": 1}, "stats": {"gp": 20, "pts": 26.1, "reb": 4.0, "ast": 6.0,
                                    "fg_pct": 0.506, "ft_pct": 0.893, "tov": 2.0, "min": 35.0}},
    {"player": {"id": 2}, "stats": {"gp": 21, "pts": 25.0, "reb": 11.2, "ast": 9.0,
                                    "dreb": 9.0, "oreb": 2.2, "tov": 3.5, "min": 36.9}},
    # One game, 40 points: never the team's scorer.
    {"player": {"id": 3}, "stats": {"gp": 1, "pts": 40.0, "reb": 1, "ast": 1}},
]
NBA_TEAM = {"team": {"id": 8}, "stats": {"gp": 21, "pts": 118.2, "plus_minus": 3.0,
                                         "fg_pct": 0.472, "reb": 44.5, "ast": 29.6,
                                         "blk": 5.1, "stl": 9.7}}


def test_nba_leaders_and_team_figures():
    side = matchup.nba_side(NBA_PLAYERS, NBA_AVG, NBA_TEAM)
    lead = side["leaders"]
    assert lead["pts"]["name"] == "J. Murray" and lead["pts"]["value"] == "26.1"
    assert lead["pts"]["number"] == "27"
    assert lead["pts"]["sub"] == "50.6 FG%, 89.3 FT%"
    assert lead["reb"]["name"] == "N. Jokic" and lead["reb"]["sub"] == "9.0 DRPG, 2.2 ORPG"
    assert lead["ast"]["sub"] == "3.5 TOPG, 36.9 MPG"
    stats = side["stats"]
    assert stats["pts"] == 118.2
    assert stats["opp_pts"] == pytest.approx(115.2), "points against is points less plus-minus"
    assert stats["fg_pct"] == pytest.approx(47.2)


def test_basketball_totals_become_averages():
    rows = [{"player": _p(5, "A", "B", "3"), "games_played": 10, "min": 300,
             "pts": 200, "reb": 50, "ast": 40, "turnover": 20, "fg_pct": 45.0, "ft_pct": 80.0}]
    side = matchup.basketball_side(rows, {"games_played": 10, "pts": 800, "reb": 400,
                                          "ast": 150, "blk": 30, "stl": 60, "fg_pct": 0.45})
    assert side["leaders"]["pts"]["value"] == "20.0"
    assert side["stats"]["pts"] == 80.0 and side["stats"]["fg_pct"] == pytest.approx(45.0)


def test_football_leaders_and_points_from_standings():
    qb = {"player": dict(_p(10, "Kyler", "Murray", "1", ""), position_abbreviation="QB"),
          "passing_yards": 1022, "passing_completions": 100, "passing_attempts": 154,
          "passing_touchdowns": 5, "passing_interceptions": 3}
    rb = {"player": dict(_p(11, "Aaron", "Jones", "33", ""), position_abbreviation="RB"),
          "rushing_yards": 647, "rushing_attempts": 154, "rushing_touchdowns": 5}
    side = matchup.football_side([qb, rb], {"total_offensive_yards_per_game": 340.5},
                                 {"wins": 9, "losses": 3, "ties": 0,
                                  "points_for": 300, "points_against": 240})
    assert side["leaders"]["pass"]["sub"] == "100/154, 5 TD, 3 INT"
    assert side["leaders"]["pass"]["value"] == "1,022" and side["leaders"]["pass"]["pos"] == "QB"
    assert side["leaders"]["rush"]["sub"] == "154 CAR, 5 TD"
    assert side["stats"]["pts"] == 25.0 and side["stats"]["opp_pts"] == 20.0


def test_soccer_ranked_from_match_rows():
    matches = [{"id": 1, "status_state": "final", "home_team_id": 7, "away_team_id": 9,
                "home_score": 2, "away_score": 0},
               {"id": 2, "status_state": "final", "home_team_id": 9, "away_team_id": 7,
                "home_score": 1, "away_score": 1}]
    rows = [{"match_id": 1, "player_id": 70, "team_id": 7, "goals": 2, "assists": 0, "appearances": 1, "shirt_number": 7},
            {"match_id": 2, "player_id": 70, "team_id": 7, "goals": 1, "assists": 0, "appearances": 1},
            {"match_id": 2, "player_id": 71, "team_id": 7, "goals": 0, "assists": 1, "appearances": 1},
            {"match_id": 2, "player_id": 90, "team_id": 9, "goals": 1, "assists": 0, "appearances": 1}]
    roster = [{"player": {"id": 70, "first_name": "Nicolas", "last_name": "Ibanez"},
               "jersey_number": "7", "position_abbreviation": "F"},
              {"player": {"id": 71, "first_name": "Carlos", "last_name": "Rodriguez"},
               "jersey_number": "19", "position_abbreviation": "M"}]
    team_rows = [{"match_id": 1, "team_id": 7, "possession_pct": 54, "saves": 3},
                 {"match_id": 1, "team_id": 9, "shots_on_target": 4},
                 {"match_id": 2, "team_id": 7, "possession_pct": 50, "saves": 2},
                 {"match_id": 2, "team_id": 9, "shots_on_target": 3}]
    side = matchup.soccer_side(7, matches, rows, roster, team_rows)
    assert side["ranked"]["goals"][0]["name"] == "N. Ibanez"
    assert side["ranked"]["goals"][0]["value"] == "3" and side["ranked"]["goals"][0]["sub"] == "2 APP"
    assert side["ranked"]["assists"][0]["number"] == "19"
    assert side["stats"]["gf"] == 1.5 and side["stats"]["ga"] == 0.5 and side["stats"]["clean"] == 1.0
    assert side["stats"]["poss"] == 52.0
    assert side["stats"]["save_pct"] == pytest.approx(100.0 * 5 / 7)


def test_nhl_figures_and_leaders_cut_to_the_team():
    pairs = [{"name": "power_play_percentage", "value": 0.273},
             {"name": "shots_for_per_game", "value": 28.8}]
    leaders = {"points": [
        {"player": {"first_name": "Lane", "last_name": "Hutson", "teams": [{"id": 4}]}, "value": 28},
        {"player": {"first_name": "Other", "last_name": "Team", "teams": [{"id": 5}]}, "value": 40}]}
    side = matchup.nhl_side(4, pairs, {"games_played": 28, "goals_for": 104, "goals_against": 99}, leaders)
    assert side["stats"]["pp_pct"] == pytest.approx(27.3)
    assert side["stats"]["gf"] == pytest.approx(104 / 28)
    assert side["leaders"]["points"]["name"] == "L. Hutson"


def test_records_by_league():
    assert matchup.record_of("nba", {"wins": 12, "losses": 9}) == "12-9"
    assert matchup.record_of("nhl", {"wins": 15, "losses": 13, "ot_losses": 0}) == "15-13-0"
    assert matchup.record_of("nfl", {"wins": 9, "losses": 3, "ties": 1}) == "9-3-1"
    assert matchup.record_of("epl", {"wins": 8, "draws": 6, "losses": 4}) == "8-6-4"
    assert matchup.record_of("nba", None) == ""


def test_sections_leave_out_what_neither_side_has():
    home = {"leaders": {"pts": {"name": "A"}}, "stats": {"pts": 110.0}}
    away = {"leaders": {}, "stats": {"pts": 90.0, "fg_pct": 45.0}}
    out = matchup.sections("nba", home, away)
    kinds = [s["kind"] for s in out]
    assert kinds == ["leaders", "bars"]
    assert [r["label"] for r in out[0]["rows"]] == ["Points"]
    bars = {r["label"]: r for r in out[1]["rows"]}
    assert bars["Points"]["home_share"] == 55.0
    assert bars["Field goal %"]["home"] == "" and bars["Field goal %"]["away"] == "45.0%"
    assert "Rebounds" not in bars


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


def test_refresh_reads_on_the_sweep_and_the_page_reads_memory(monkeypatch):
    monkeypatch.setattr(matchup, "TEAMS_HELD", {})
    monkeypatch.setattr(matchup, "GAMES", {})
    monkeypatch.setattr(bs, "STANDINGS", {})
    monkeypatch.setattr(matchup, "enabled", lambda: True)
    league = balldontlie.LEAGUES["nba"]
    home = {"id": 10, "full_name": "Golden State Warriors"}
    away = {"id": 8, "full_name": "Denver Nuggets"}
    client = _Client()
    now = 1_000_000.0
    assert asyncio.run(matchup.refresh(client, league, [(home, away)], spare=client.spare,
                                       now=now)) == 2
    asked = len(client.asked)
    assert asyncio.run(matchup.refresh(client, league, [(home, away)], now=now + 60)) == 0
    assert len(client.asked) == asked, "asked again inside the window"
    page = matchup.for_game("Golden State Warriors", "Denver Nuggets", now=now + 60)
    assert page["home_record"] == "12-10" and page["away_record"] == "12-9"
    assert page["sections"][0]["rows"][0]["away"]["name"] == "J. Murray"
    old = matchup.for_game("Golden State Warriors", "Denver Nuggets", now=now + matchup.MAX_AGE + 1)
    assert old["sections"] == [], "old figures are withheld, never shown as current"
    assert matchup.for_game("Nobody", "Else") == {}


def test_refresh_stops_before_the_listeners_reserve(monkeypatch):
    monkeypatch.setattr(matchup, "TEAMS_HELD", {})
    monkeypatch.setattr(matchup, "GAMES", {})
    monkeypatch.setattr(bs, "STANDINGS", {})
    monkeypatch.setattr(matchup, "enabled", lambda: True)
    league = balldontlie.LEAGUES["nba"]
    client = _Client()
    games = [({"id": 10, "full_name": "A B"}, {"id": 8, "full_name": "C D"})]
    assert asyncio.run(matchup.refresh(client, league, games, spare=lambda: 11, reserve=10)) == 0
    assert client.asked == [], "not even the standings once the minute is short"


def test_a_final_is_read_after_every_game_still_to_come(monkeypatch):
    """§875: "its teams were read before it started" (§866) held only while
    the server had been up since; after a redeploy every final's page stayed
    "aren't in yet". Finals are read now, after the games to come."""
    monkeypatch.setattr(matchup, "TEAMS_HELD", {})
    monkeypatch.setattr(matchup, "GAMES", {})
    monkeypatch.setattr(bs, "STANDINGS", {})
    monkeypatch.setattr(matchup, "enabled", lambda: True)
    read = []

    async def reads(client, league, team_id, standings):
        read.append(team_id)
        return {"leaders": {}}

    monkeypatch.setattr(matchup, "_read_team", reads)
    league = balldontlie.LEAGUES["nba"]
    final = ({"id": 1, "full_name": "Toronto Raptors"}, {"id": 2, "full_name": "Milwaukee Bucks"},
             7, False, True)
    coming = ({"id": 10, "full_name": "Golden State Warriors"},
              {"id": 8, "full_name": "Denver Nuggets"}, 8, True, False)
    assert asyncio.run(matchup.refresh(_Client(), league, [final, coming])) == 4
    assert read == [10, 8, 1, 2]


def test_off_on_staging_and_by_setting():
    import spend_guard

    assert spend_guard.FORCED["MATCHUP_STATS"] == "0"
    assert "MATCHUP_STATS=1" in _read(".env.example")
    assert 'os.environ.get("MATCHUP_STATS", "1")' in _read("config.py")


def test_the_page_never_asks_a_provider():
    src = _read("app.py")
    body = src[src.index('@app.get("/api/live/matchup")'):]
    body = body[:body.index("\n@app.")]
    assert "matchup_mod.for_game" in body and "game_odds.for_game" in body
    assert "refresh(" not in body and "client" not in body
    sweep = _read("balldontlie_scores.py")
    assert "await _ask_matchups(self.client, league, rows, catalogue, read=False)" in sweep
    # Started in `finally`, so a sweep its ceiling cancels has still started
    # them (§874; tests/test_story_sources.py runs that sweep).
    tail = sweep[sweep.index("            finally:\n                # Every held card's games"):]
    assert tail.index("_start_page_reads(self.client, pages, may)") < 120


def test_a_game_card_opens_its_page_and_a_price_still_asks():
    html = _read("static/index.html")
    ask = html[html.index("function askLiveCard(topicId){"):]
    ask = ask[:ask.index("\n  }\n")]
    assert "openMatchup(topicId)" in ask and "showActionSheet" in ask
    assert 'id="screen-matchup"' in html
    draw = html[html.index("function drawMatchup(t, d){"):]
    draw = draw[:draw.index("\n  // \"Kansas City Chiefs\"")]
    # The betting line only before the game (`rule:forecast-beside`).
    assert 'c.state === "scheduled" ? ((d && d.odds) || c.odds) : null' in draw
    assert re.search(r"startBankTopic\(", draw), "its one button plays the game's episode"


# ---- Baseball (§866) -------------------------------------------------------
def _mlb(pid, first, last, jersey, pos, **stats):
    return dict({"player": {"id": pid, "first_name": first, "last_name": last,
                            "jersey": jersey, "position": pos}}, **stats)


MLB_ROWS = [
    _mlb(1, "Aaron", "Judge", "99", "RF", batting_gp=150, batting_ab=540, batting_h=175,
         batting_avg=0.324, batting_hr=52, batting_rbi=130),
    _mlb(2, "Juan", "Soto", "22", "LF", batting_gp=150, batting_ab=560, batting_h=170,
         batting_avg=0.304, batting_hr=40, batting_rbi=110),
    # Ten at-bats at .500: never the batting champion.
    _mlb(3, "Call", "Up", "70", "C", batting_gp=4, batting_ab=10, batting_h=5, batting_avg=0.5),
    _mlb(4, "Gerrit", "Cole", "45", "SP", pitching_gp=30, pitching_w=14, pitching_l=6,
         pitching_era=2.91, pitching_ip=182.1),
    # One inning, no runs: never the ERA leader.
    _mlb(5, "Mop", "Up", "61", "RP", pitching_gp=1, pitching_w=0, pitching_l=0,
         pitching_era=0.0, pitching_ip=1.0),
]


def test_mlb_leaders_need_to_qualify():
    side = matchup.mlb_side(MLB_ROWS, {"gp": 160, "batting_avg": 0.256, "batting_hr": 230,
                                       "batting_ops": 0.781, "pitching_era": 3.70,
                                       "pitching_whip": 1.21},
                            {"wins": 94, "losses": 66, "runs_scored": 800, "runs_allowed": 640})
    lead = side["leaders"]
    assert lead["avg"]["name"] == "A. Judge" and lead["avg"]["value"] == ".324"
    assert lead["avg"]["sub"] == "175 H, 540 AB" and lead["avg"]["number"] == "99"
    assert lead["hr"]["value"] == "52" and lead["hr"]["sub"] == ".324 AVG, 130 RBI"
    assert lead["era"]["name"] == "G. Cole" and lead["era"]["value"] == "2.91"
    assert lead["era"]["sub"] == "14-6, 182.1 IP"
    assert lead["rbi"]["value"] == "130"
    assert side["stats"]["runs"] == 5.0 and side["stats"]["runs_against"] == 4.0
    assert side["staff"][4] == {"w": 14, "l": 6, "era": 2.91, "ip": 182.1}


def test_starting_pitchers_lead_the_page_with_era_and_record(monkeypatch):
    monkeypatch.setattr(matchup, "PITCHERS", {})
    lineups = [
        {"game_id": 77, "team": {"id": 10}, "is_probable_pitcher": True,
         "player": {"id": 4, "first_name": "Gerrit", "last_name": "Cole", "jersey": "45"}},
        {"game_id": 77, "team": {"id": 20}, "is_probable_pitcher": True,
         "player": {"id": 9, "first_name": "First", "last_name": "Start"}},
        {"game_id": 77, "team": {"id": 10}, "is_probable_pitcher": False,
         "player": {"id": 1, "first_name": "Aaron", "last_name": "Judge"}},
    ]
    found = matchup.probable_pitchers(lineups)
    assert set(found[77]) == {10, 20}
    home = matchup.mlb_side(MLB_ROWS, None, None)
    out = matchup.sections("mlb", home, {}, {"home": found[77][10], "away": found[77][20]})
    first = out[0]
    assert first["title"] == "Starting pitchers"
    row = first["rows"][0]
    assert row["home"]["value"] == "2.91" and row["home"]["sub"] == "14-6 record"
    assert row["away"]["name"] == "F. Start" and row["away"]["sub"] == "", "a first start: the name alone"
    assert [s["title"] for s in out][:2] == ["Starting pitchers", "Season leaders"]


class _MlbClient(_Client):
    async def get(self, league, kind, path, params, timeout=4.0):
        self.asked.append(path)
        if path == "lineups":
            return {"data": [{"game_id": 77, "team": {"id": 10}, "is_probable_pitcher": True,
                              "player": {"id": 4, "first_name": "Gerrit", "last_name": "Cole"}}]}
        if path == "season_stats":
            return {"data": MLB_ROWS}
        if path == "standings":
            return {"data": [{"team": {"id": 10}, "wins": 94, "losses": 66}]}
        return {"data": []}


def test_starters_are_asked_before_the_game_and_not_too_often(monkeypatch):
    for name, value in (("TEAMS_HELD", {}), ("GAMES", {}), ("PITCHERS", {})):
        monkeypatch.setattr(matchup, name, value)
    monkeypatch.setattr(bs, "STANDINGS", {})
    monkeypatch.setattr(matchup, "enabled", lambda: True)
    league = balldontlie.LEAGUES["mlb"]
    home = {"id": 10, "full_name": "New York Yankees"}
    away = {"id": 20, "full_name": "Boston Red Sox"}
    client = _MlbClient()
    now = 2_000_000.0
    asyncio.run(matchup.refresh(client, league, [(home, away, 77, True)], spare=client.spare, now=now))
    assert client.asked.count("lineups") == 1
    asyncio.run(matchup.refresh(client, league, [(home, away, 77, True)], now=now + 60))
    assert client.asked.count("lineups") == 1, "one starter missing: not asked again inside 30 minutes"
    asyncio.run(matchup.refresh(client, league, [(home, away, 77, True)],
                                now=now + matchup.PITCHERS_SECONDS))
    assert client.asked.count("lineups") == 2
    asyncio.run(matchup.refresh(client, league, [(home, away, 77, False)],
                                now=now + 3 * matchup.PITCHERS_SECONDS))
    assert client.asked.count("lineups") == 2, "never once the game has started"
    page = matchup.for_game("New York Yankees", "Boston Red Sox", now=now + 60)
    assert page["sections"][0]["rows"][0]["home"]["name"] == "G. Cole"


class _SoccerClient(_Client):
    async def get(self, league, kind, path, params, timeout=4.0):
        self.asked.append(path)
        if path == "matches":
            return {"data": [{"id": 1, "status_state": "final", "home_team_id": 7,
                              "away_team_id": 9, "home_score": 2, "away_score": 0}]}
        if path == "player_match_stats":
            return {"data": [{"match_id": 1, "player_id": 70, "team_id": 7, "goals": 2,
                              "assists": 0, "appearances": 1}]}
        if path == "rosters":
            return {"data": [{"player": {"id": 70, "first_name": "Nico", "last_name": "Ibanez"},
                              "jersey_number": "7", "position_abbreviation": "F"}]}
        return {"data": []}


def test_a_soccer_team_is_read_end_to_end(monkeypatch):
    monkeypatch.setattr(matchup, "TEAMS_HELD", {})
    monkeypatch.setattr(matchup, "GAMES", {})
    monkeypatch.setattr(bs, "STANDINGS", {})
    monkeypatch.setattr(matchup, "enabled", lambda: True)
    league = balldontlie.LEAGUES["epl"]
    side = asyncio.run(matchup._read_team(_SoccerClient(), league, 7, {}))
    assert side["ranked"]["goals"][0]["name"] == "N. Ibanez"
    assert side["stats"]["gf"] == 2.0


# ---- The audit's fixes (§866) ---------------------------------------------
def test_postseason_rows_never_reach_a_leader_or_a_starter():
    playoff = _mlb(4, "Gerrit", "Cole", "45", "SP", postseason=True, pitching_gp=2,
                   pitching_w=0, pitching_l=1, pitching_era=6.0, pitching_ip=9.0)
    side = matchup.mlb_side(MLB_ROWS + [playoff], {"gp": 160}, None)
    assert side["staff"][4]["era"] == 2.91 and side["leaders"]["era"]["value"] == "2.91"
    rows = [{"player": {"id": 1, "first_name": "A", "last_name": "B"}, "receiving_yards": 900},
            {"player": {"id": 2, "first_name": "C", "last_name": "D"}, "receiving_yards": 1500,
             "season_type": 3}]
    assert matchup.football_side(rows, None, None)["leaders"]["rec"]["name"] == "A. B"


def test_basketball_totals_are_decided_once_for_the_whole_answer():
    star = {"player": {"id": 1, "first_name": "Star", "last_name": "One"},
            "games_played": 5, "min": 360, "pts": 92}
    bench = {"player": {"id": 2, "first_name": "Bench", "last_name": "Two"},
             "games_played": 3, "min": 50, "pts": 22}
    team = {"games_played": 2, "pts": 155, "reb": 70, "ast": 40}
    side = matchup.basketball_side([star, bench], team)
    assert side["leaders"]["pts"]["name"] == "S. One" and side["leaders"]["pts"]["value"] == "18.4"
    assert side["stats"]["pts"] == 77.5, "a two-game team total is not an average"


def test_a_series_page_shows_the_game_the_card_means(monkeypatch):
    for name, value in (("TEAMS_HELD", {}), ("GAMES", {}), ("PITCHERS", {})):
        monkeypatch.setattr(matchup, name, value)
    monkeypatch.setattr(bs, "STANDINGS", {})
    monkeypatch.setattr(matchup, "enabled", lambda: True)
    league = balldontlie.LEAGUES["mlb"]
    home = {"id": 10, "full_name": "New York Yankees"}
    away = {"id": 20, "full_name": "Boston Red Sox"}
    now = 2_000_000.0
    games = [(home, away, 1, False, True, now - 86400),
             (home, away, 2, True, False, now + 3600),
             (home, away, 3, True, False, now + 86400)]
    monkeypatch.setattr(matchup, "TEAM_SECONDS", 1e12)
    for tid in (10, 20):
        matchup.TEAMS_HELD[("mlb", tid)] = {"at": now, "side": {}}
    matchup.PITCHERS[2] = {"at": now, "found": {10: {"name": "Today", "value": "3.00"}}}
    asyncio.run(matchup.refresh(_Client(), league, games, now=now))
    page = matchup.for_game("New York Yankees", "Boston Red Sox", now=now)
    assert page["sections"][0]["title"] == "Starting pitchers"
    assert page["sections"][0]["rows"][0]["home"]["name"] == "Today"


def test_the_page_reads_have_a_budget_of_their_own_and_say_failures():
    sweep = _read("balldontlie_scores.py")
    assert "await asyncio.wait_for(each(), timeout=matchup.SWEEP_SECONDS)" in sweep
    assert "matchup pages FAILING" in sweep
    assert matchup.REQUESTS["nhl"] >= 4 and matchup.REQUESTS["soccer"] >= 3 + matchup.soccer_pages(40) + 2
    assert matchup.soccer_pages(40) * 100 >= 40 * matchup.SOCCER_ROWS_PER_MATCH


def test_the_page_promises_figures_only_when_they_will_come():
    src = _read("app.py")
    body = src[src.index('@app.get("/api/live/matchup")'):]
    assert '"pending" if found.get("league") else "unseen"' in body
    html = _read("static/index.html")
    draw = html[html.index("function drawMatchup(t, d){"):]
    draw = draw[:draw.index("\n  // \"Kansas City Chiefs\"")]
    assert 'd.why === "pending"' in draw
    assert 'var over = !scored && (c.state === "live" || c.state === "final");' in draw
    opener = html[html.index("function openMatchup(topicId){"):]
    assert "r.ok ? r.json() : { sections: [], failed: true }" in opener[:900]


# ---- The iPhone's matchup page (§867) ---------------------------------------
def _swift_keys(struct: str) -> set:
    api = _read("ios/FAM/FAM/API.swift")
    body = api[api.index(f"struct {struct}: Decodable"):]
    body = body[:body.index("\n}\n")]
    keys = set()
    for line in re.findall(r"enum CodingKeys: String, CodingKey \{(.*?)\}", body, re.S):
        keys |= {k.strip() for k in re.sub(r"\bcase\b", ",", line).split(",") if k.strip()}
    return {re.sub(r"(?<!^)([A-Z])", r"_\1", k).lower() for k in keys}


def test_the_iphone_decodes_what_the_page_sends(monkeypatch):
    from fastapi.testclient import TestClient

    import app as appmod

    for name, value in (("TEAMS_HELD", {}), ("GAMES", {}), ("PITCHERS", {})):
        monkeypatch.setattr(matchup, name, value)
    monkeypatch.setattr(bs, "STANDINGS", {})
    monkeypatch.setattr(matchup, "enabled", lambda: True)
    league = balldontlie.LEAGUES["nba"]
    home = {"id": 10, "full_name": "Golden State Warriors"}
    away = {"id": 8, "full_name": "Denver Nuggets"}
    asyncio.run(matchup.refresh(_Client(), league, [(home, away)], spare=lambda: 500))
    page = TestClient(appmod.app).get("/api/v1/live/matchup", params={
        "home": "Golden State Warriors", "away": "Denver Nuggets"}).json()
    assert _swift_keys("MatchupPage") <= set(page), _swift_keys("MatchupPage") - set(page)
    kinds = {s["kind"]: s for s in page["sections"]}
    assert {"leaders", "bars"} <= set(kinds)
    section_keys = set().union(*(set(s) for s in page["sections"]))
    # The ranked kind's sides and the goalie table's columns are pinned below.
    assert _swift_keys("MatchupSection") - {"home", "away", "columns"} <= section_keys
    row_keys = set().union(*(set(r) for s in page["sections"] for r in s.get("rows", [])))
    assert _swift_keys("MatchupRow") - {"home_fill", "away_fill", "side", "person", "cells"} <= row_keys
    # Hockey's goaltenders (§871): the table's keys, from `sections`.
    goalie = {"person": kinds["leaders"]["rows"][0]["away"], "cells": ["24", "13-8-2", "2.61", ".912", "2"]}
    table = matchup.sections("nhl", {"goalies": [goalie]}, {})
    table = next(s for s in table if s["kind"] == "table")
    assert "columns" in _swift_keys("MatchupSection") and "columns" in table
    assert {"side", "person", "cells"} <= _swift_keys("MatchupRow") <= set(table["rows"][0]) | row_keys | {"home_fill", "away_fill"}
    person = kinds["leaders"]["rows"][0]["away"]
    assert _swift_keys("MatchupPerson") == set(person)
    # The ranked kind (soccer) and a percentage's fills, from `sections`.
    soccer = matchup.sections("soccer", {"ranked": {"goals": [person]}, "stats": {"poss": 55.0}},
                              {"stats": {"poss": 45.0}})
    assert {"home", "away"} <= set(next(s for s in soccer if s["kind"] == "ranked"))
    pct = [r for s in soccer if s["kind"] == "bars" for r in s["rows"] if r["kind"] == "pct"]
    assert pct and {"home_fill", "away_fill"} <= set(pct[0])
    # An unseen game still answers every field the app reads.
    empty = TestClient(appmod.app).get("/api/v1/live/matchup", params={"home": "A", "away": "B"}).json()
    assert empty["sections"] == [] and empty["why"] == "unseen"


def test_a_game_card_on_the_iphone_opens_its_page():
    live = _read("ios/FAM/FAM/Views/LiveCards.swift")
    ask = live[live.index("struct AskBeforePlaying: ViewModifier {"):]
    assert "MatchupView(tile: ask.tile, play: { model.play($0, fromMatchup: true) })" in ask
    assert "!card.home.isEmpty && !card.away.isEmpty" in ask
    assert 'Button("Hear an episode about \\(ask.subject)")' in ask, "a price keeps its popup"
    view = _read("ios/FAM/FAM/Views/MatchupView.swift")
    assert 'model.api.matchup(home: card.home, away: card.away)' in view
    # The betting line only before the game (`rule:forecast-beside`).
    assert 'guard card.state == "scheduled" else { return nil }' in view
    assert '$0.why == "pending"' in view
    for words in ("Hear the preview", "Hear the game so far", "Hear how it ended"):
        assert words in view


def test_the_iphone_page_ships_in_build_23():
    project = _read("ios/FAM/project.yml")
    assert int(re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"', project).group(1)) >= 23
    contract = _read("releases/contracts/ios-1.0.0.json")
    assert '"/api/live/matchup"' in contract, "build 23 names the matchup page"


# ---- NFL sacks and tackles, hockey's goaltenders (§871) ---------------------
def _nfl_row(gid, team_id, pid, sacks=0, tackles=0, solo=0, tfl=0):
    return {"game": {"id": gid}, "team": {"id": team_id},
            "player": {"id": pid, "first_name": "P", "last_name": f"Player{pid}", "jersey_number": str(pid)},
            "defensive_sacks": sacks, "total_tackles": tackles, "solo_tackles": solo,
            "tackles_for_loss": tfl}


def test_nfl_defense_is_summed_and_shown_only_when_every_game_is_in():
    held = {"games": {
        1: matchup.nfl_game_lines([_nfl_row(1, 7, 55, 1.5, 6, 4, 2), _nfl_row(1, 7, 54, 0, 9, 7),
                                   _nfl_row(1, 9, 99, 3, 12)], 7),
        2: matchup.nfl_game_lines([_nfl_row(2, 7, 55, 1, 5, 3, 1), _nfl_row(2, 7, 54, 0, 8, 6)], 7)}}
    assert 99 not in held["games"][1], "the other side's players are cut"
    assert matchup.nfl_defense_leaders(held, [1, 2, 3]) == {}, "a part season is never printed"
    lead = matchup.nfl_defense_leaders(held, [1, 2])
    assert lead["sacks"]["name"] == "P. Player55" and lead["sacks"]["value"] == "2.5"
    assert lead["sacks"]["sub"] == "3 TFL"
    assert lead["tackles"]["name"] == "P. Player54" and lead["tackles"]["value"] == "17"
    assert lead["tackles"]["sub"] == "13 solo"


class _NflClient(_Client):
    def __init__(self, finished):
        super().__init__()
        self.finished = finished

    async def get(self, league, kind, path, params, timeout=4.0):
        self.asked.append((path, tuple(params.get("game_ids[]") or ())))
        if path == "games":
            return {"data": [{"id": g, "status": "Final", "status_state": "final", "postseason": False}
                             for g in self.finished]}
        if path == "stats":
            gid = params["game_ids[]"][0]
            return {"data": [_nfl_row(gid, 7, 55, 1, 4)]}
        return {"data": []}


def test_nfl_defense_reads_a_game_once_a_few_at_a_time(monkeypatch):
    monkeypatch.setattr(matchup, "NFL_DEFENSE", {})
    monkeypatch.setattr(bs, "status_of", lambda row: "final")
    league = balldontlie.LEAGUES["nfl"]
    client = _NflClient(list(range(1, 7)))
    leaders, complete = asyncio.run(matchup._nfl_defense(client, league, 7, 2026))
    assert not complete and leaders == {}
    assert len([a for a in client.asked if a[0] == "stats"]) == matchup.NFL_GAMES_PER_READ
    leaders, complete = asyncio.run(matchup._nfl_defense(client, league, 7, 2026))
    assert complete and leaders["sacks"]["value"] == "6" and leaders["tackles"]["value"] == "24"
    read = [a[1][0] for a in client.asked if a[0] == "stats"]
    assert sorted(read) == list(range(1, 7)), "every game read once, none twice"
    assert matchup.LEADERS["nfl"][2][-2:] == (("sacks", "Sacks"), ("tackles", "Tackles"))


def test_a_partial_defense_is_asked_again_within_the_hour(monkeypatch):
    monkeypatch.setattr(matchup, "GAMES", {})
    monkeypatch.setattr(bs, "STANDINGS", {})
    monkeypatch.setattr(matchup, "enabled", lambda: True)
    now = 5_000_000.0
    monkeypatch.setattr(matchup, "TEAMS_HELD", {
        ("nfl", 7): {"at": now - 2 * 3600, "side": {"leaders": {}, "partial": True}},
        ("nfl", 9): {"at": now - 2 * 3600, "side": {"leaders": {}}}})
    asked = []

    async def fake_read(client, league, team_id, standings):
        asked.append(team_id)
        return {"leaders": {}}

    monkeypatch.setattr(matchup, "_read_team", fake_read)
    league = balldontlie.LEAGUES["nfl"]
    games = [({"id": 7, "full_name": "Kansas City Chiefs"}, {"id": 9, "full_name": "Buffalo Bills"})]
    asyncio.run(matchup.refresh(_Client(), league, games, now=now))
    assert asked == [7], "the partial side is read again; the whole one waits its six hours"


def test_a_goaltender_line_and_the_table():
    pairs = [{"name": "games_played", "value": 24}, {"name": "games_started", "value": 23},
             {"name": "wins", "value": 13}, {"name": "losses", "value": 8},
             {"name": "ot_losses", "value": 2}, {"name": "goals_against_average", "value": 2.614},
             {"name": "save_pct", "value": 0.9123}, {"name": "shutouts", "value": 2}]
    keeper = {"id": 1, "first_name": "Jeremy", "last_name": "Swayman", "sweater_number": 1,
              "position_code": "G"}
    line = matchup.goalie_line(keeper, pairs)
    assert line["cells"] == ["24", "13-8-2", "2.61", ".912", "2"] and line["starts"] == 23
    assert line["person"]["name"] == "J. Swayman" and line["person"]["number"] == "1"
    assert matchup.goalie_line(keeper, [{"name": "games_played", "value": 0}]) is None
    out = matchup.sections("nhl", {"goalies": [{"person": line["person"], "cells": line["cells"]}]},
                           {"goalies": [{"person": line["person"], "cells": line["cells"]}]})
    table = next(s for s in out if s["kind"] == "table")
    assert table["title"] == "Goaltenders" and table["columns"] == list(matchup.GOALIE_COLUMNS)
    assert [r["side"] for r in table["rows"]] == ["away", "home"], "away first, as the page reads"


class _NhlClient(_Client):
    async def get(self, league, kind, path, params, timeout=4.0):
        self.asked.append(path)
        if path == "players":
            return {"data": [{"id": 1, "first_name": "A", "last_name": "Starter", "position_code": "G"},
                             {"id": 2, "first_name": "B", "last_name": "Backup", "position_code": "G"},
                             {"id": 3, "first_name": "C", "last_name": "Skater", "position_code": "C"}]}
        if path == "players/1/season_stats":
            return {"data": [{"name": "games_played", "value": 30}, {"name": "games_started", "value": 29}]}
        if path == "players/2/season_stats":
            return {"data": [{"name": "games_played", "value": 6}, {"name": "games_started", "value": 4}]}
        return {"data": []}


def test_goalies_are_read_for_a_hockey_side_most_starts_first():
    client = _NhlClient()
    lines = asyncio.run(matchup._nhl_goalies(client, balldontlie.LEAGUES["nhl"], 5, 2026))
    assert [g["person"]["name"] for g in lines] == ["A. Starter", "B. Backup"]
    assert "players/3/season_stats" not in client.asked, "a skater is never asked about"


def test_the_goalie_table_is_drawn_on_the_web_and_the_iphone():
    html = _read("static/index.html")
    draw = html[html.index("function drawMatchup(t, d){"):]
    assert 's.kind === "table"' in draw[:draw.index("\n  // \"Kansas City Chiefs\"")]
    view = _read("ios/FAM/FAM/Views/MatchupView.swift")
    assert 'case "table" where !section.rows.isEmpty:' in view and "struct GoalieTable" in view


# ---- The page reads after the sweep (§872) ---------------------------------
def test_the_sweep_remembers_its_games_and_reads_their_pages_after_it(monkeypatch):
    """Production's first sweep after a deploy timed out at its twelve
    seconds, so the page reads that ran last inside it never ran and every
    page said its figures would never come. The sweep now remembers which
    teams each game is without a request, and the reads run after it."""
    for name, value in (("TEAMS_HELD", {}), ("GAMES", {}), ("PITCHERS", {})):
        monkeypatch.setattr(matchup, name, value)
    monkeypatch.setattr(bs, "STANDINGS", {})
    monkeypatch.setattr(matchup, "enabled", lambda: True)
    monkeypatch.setattr(bs, "PAGE_READS", None)
    league = balldontlie.LEAGUES["nba"]
    client = _Client()
    home = {"id": 10, "full_name": "Golden State Warriors"}
    away = {"id": 8, "full_name": "Denver Nuggets"}
    monkeypatch.setattr(bs, "sides", lambda row, catalogue: (home, away))
    monkeypatch.setattr(bs, "status_of", lambda row: "scheduled")
    monkeypatch.setattr(bs, "start_of", lambda row: None)
    pages = [("nba", league, [{"id": 1}], {})]

    async def sweep_then_wait():
        await bs._ask_matchups(client, league, [{"id": 1}], {}, read=False)
        assert client.asked == [], "remembering a game asks nothing"
        page = matchup.for_game("Golden State Warriors", "Denver Nuggets")
        assert page["league"] == "nba" and page["sections"] == []
        task = bs._start_page_reads(client, pages)
        assert bs._start_page_reads(client, pages) is None, "never two at once"
        await task

    asyncio.run(sweep_then_wait())
    assert "players/active" in client.asked
    assert matchup.for_game("Golden State Warriors", "Denver Nuggets")["sections"]


def test_a_remembered_game_is_pending_not_unseen(monkeypatch):
    from fastapi.testclient import TestClient

    import app as appmod

    for name, value in (("TEAMS_HELD", {}), ("GAMES", {}), ("PITCHERS", {})):
        monkeypatch.setattr(matchup, name, value)
    monkeypatch.setattr(matchup, "enabled", lambda: True)
    league = balldontlie.LEAGUES["nba"]
    home = {"id": 10, "full_name": "Golden State Warriors"}
    away = {"id": 8, "full_name": "Denver Nuggets"}
    asyncio.run(matchup.refresh(_Client(), league, [(home, away)], read=False))
    page = TestClient(appmod.app).get("/api/v1/live/matchup", params={
        "home": "Golden State Warriors", "away": "Denver Nuggets"}).json()
    assert page["why"] == "pending" and page["sections"] == []



def test_a_price_names_a_side_by_its_abbreviation_and_a_narrow_page_stacks():
    """Production's spread is "Nuggets -1.5" (`game_odds`, a nickname); on
    a narrow phone that pushed the Total off the page and the header's
    names out of it (§872)."""
    html = _read("static/index.html")
    draw = html[html.index("function drawMatchup(t, d){"):]
    draw = draw[:draw.index("\n  // \"Kansas City Chiefs\"")]
    assert "priced(odds.spread)" in draw and "priced(odds.favourite)" in draw
    css = html[html.index("/* A narrow page (§872)"):]
    css = css[:css.index("\n  }\n")]
    assert "@container (max-width: 380px)" in css and "flex-direction:column" in css
    assert html.index(".mu-empty{") < html.index("/* A narrow page (§872)"), "after the rules it narrows"
    assert "#muBody{ container-type:inline-size; }" in html
    assert "grid-template-columns:repeat(3, minmax(0,1fr))" in html
    view = _read("ios/FAM/FAM/Views/MatchupView.swift")
    assert "let s = priced(raw, card)" in view and 'return "\\(priced(f, card)) \\(p)%"' in view


# ---- §874: production's pages stayed "aren't in yet" -------------------------
def test_a_pending_page_still_names_its_sides_by_abbreviation(monkeypatch):
    """NBA's team catalogue is never held, so the page's "DEN" came only
    with the season read; the game row's own abbreviation is kept with the
    game when it is remembered."""
    for name, value in (("TEAMS_HELD", {}), ("GAMES", {}), ("PITCHERS", {})):
        monkeypatch.setattr(matchup, name, value)
    monkeypatch.setattr(bs, "TEAMS", {})
    monkeypatch.setattr(matchup, "enabled", lambda: True)
    league = balldontlie.LEAGUES["nba"]
    home = {"id": 10, "full_name": "Golden State Warriors", "abbreviation": "GSW"}
    away = {"id": 8, "full_name": "Denver Nuggets", "abbreviation": "den"}
    asyncio.run(matchup.refresh(_Client(), league, [(home, away)], read=False))
    page = matchup.for_game("Golden State Warriors", "Denver Nuggets")
    assert page["home_abbr"] == "GSW" and page["away_abbr"] == "DEN"


def test_health_says_how_the_page_reads_went(monkeypatch):
    for name, value in (("TEAMS_HELD", {}), ("GAMES", {}), ("PITCHERS", {}),
                        ("LAST_READS", {})):
        monkeypatch.setattr(matchup, name, value)
    monkeypatch.setattr(bs, "STANDINGS", {})
    monkeypatch.setattr(matchup, "enabled", lambda: True)
    monkeypatch.setattr(bs, "PAGE_READS", None)
    league = balldontlie.LEAGUES["nba"]
    client = _Client()
    home = {"id": 10, "full_name": "Golden State Warriors"}
    away = {"id": 8, "full_name": "Denver Nuggets"}
    monkeypatch.setattr(bs, "sides", lambda row, catalogue: (home, away))
    monkeypatch.setattr(bs, "status_of", lambda row: "scheduled")
    monkeypatch.setattr(bs, "start_of", lambda row: None)

    async def go():
        await bs._start_page_reads(client, [("nba", league, [{"id": 1}], {})])

    asyncio.run(go())
    said = matchup.report()
    assert said["games_remembered"] == 1 and said["teams_held"] == 2
    assert said["last_reads"]["outcome"] == "done"
    assert said["last_reads"]["leagues"] == ["nba"] and said["last_reads"]["teams_read"] == 2
    assert '"matchup": _matchup_report(),' in _read("app.py")


def test_a_side_is_its_logo_over_its_full_name_on_both_clients():
    """§875, the owner: "The full names of the teams should always be
    visible" - a live game's clock had squeezed them to "D / E / ...". The
    name wraps between words; the middle column's width is fixed."""
    view = _read("ios/FAM/FAM/Views/MatchupView.swift")
    side = view[view.index("private func side(name: String, logo: String, record: String)"):]
    side = side[:side.index("\n    }\n")]
    assert "TeamMark(name: name, logo: logo, size: 44)" in side and "Text(name)" in side
    assert ".lineLimit(3)" in side and ".fixedSize(horizontal: false, vertical: true)" in side
    assert "middle(card)\n                .frame(width: middleWidth)" in view
    assert ".layoutPriority(1)" not in view[view.index("private func header("):view.index("private func shortName(")]
    html = _read("static/index.html")
    assert "grid-template-columns:minmax(0,1fr) 118px minmax(0,1fr)" in html
    assert "'<div class=\"mu-who\"><b>' + escapeHtml(name) + '</b>'" in html
    css = html[html.index(".mu-who b{"):]
    assert "nowrap" not in css[:css.index("}")]


def test_the_reads_cover_every_held_card_pros_first(monkeypatch):
    """§875: a league whose games have all ended is not swept again, so a
    sweep cut off between its card and its pages left them "not available"
    for good. The reads take every held card, the pro leagues first."""
    today = bs.datetime.now(bs.timezone.utc).date().isoformat()
    long_ago = "2020-01-01"
    monkeypatch.setattr(bs, "CARDS", {
        "ncaab": {today: (0.0, [{"id": 3}])},
        "nhl": {today: (0.0, [{"id": 2}])},
        "nba": {today: (0.0, [{"id": 1}]), long_ago: (0.0, [{"id": 9}])},
        "ncaaw": {today: (0.0, [{"id": 4}])},
    })
    held = bs._held_pages()
    assert [k for k, *_ in held] == ["nba", "nhl", "ncaab"], "card-only ncaaw is left out"
    assert held[0][2] == [{"id": 1}], "only the days either side of today"


def test_college_totals_beside_minutes_a_game_are_never_drawn_as_averages():
    """§878, the owner's UCR-Cal page: points, rebounds and assists were
    season totals, minutes a game, and the page drew 124.0 "Avg. per game"."""
    duckett = {"player": _p(1, "T", "Duckett", "1"), "games_played": 8, "min": 31.2,
               "pts": 124, "reb": 30, "ast": 20, "turnover": 15, "fg_pct": 49.4, "ft_pct": 82.4}
    tillman = {"player": _p(8, "T", "Parrish-Tillman", "8"), "games_played": 8, "min": 29.4,
               "pts": 70, "reb": 56, "ast": 9, "turnover": 10}
    rice = {"player": _p(33, "A", "Rice", "33"), "games_played": 8, "min": 27.0,
            "pts": 60, "reb": 20, "ast": 36, "turnover": 19}
    side = matchup.basketball_side([duckett, tillman, rice], None)
    lead = side["leaders"]
    assert lead["pts"]["value"] == "15.5"
    assert lead["reb"]["value"] == "7.0" and lead["reb"]["sub"] == "29.4 MPG"
    assert lead["ast"]["value"] == "4.5" and lead["ast"]["sub"] == "2.4 TOPG"


def test_a_lone_total_line_is_told_apart_by_its_whole_numbers():
    early = {"player": _p(2, "J", "Ross", "2"), "games_played": 2, "min": 30.0,
             "pts": 31, "reb": 9, "ast": 7}
    assert balldontlie.basketball_counts_are_totals([early])
    averaged = dict(early, pts=15.5, reb=4.5, ast=3.5)
    assert not balldontlie.basketball_counts_are_totals([averaged])


def test_a_figure_nobody_averages_is_withheld_not_drawn():
    assert not balldontlie.basketball_plausible_per_game({"pts": 124.0})
    assert balldontlie.basketball_plausible_per_game({"pts": 30.1, "reb": None})


def test_an_episode_never_says_a_season_total_as_an_average():
    league = next(l for l in balldontlie.LEAGUES.values() if l.stats == "basketball")
    stats = {"games_played": 8, "min": 31.2, "pts": 124, "reb": 30, "ast": 20, "fg_pct": 0.494}
    line = balldontlie.basketball_lines(league, "Tyler Duckett", stats, "2026-27", True)[0]
    assert "15.5 points" in line and "124" not in line


def test_a_team_total_with_no_games_to_divide_by_is_left_out():
    """§878: college team totals are divided by games played; without a
    count, or above what any side averages, the bar is not drawn."""
    rows = [{"player": _p(1, "A", "B", "1"), "games_played": 8, "min": 30.0,
             "pts": 124, "reb": 30, "ast": 20}]
    side = matchup.basketball_side(rows, {"pts": 600, "reb": 280, "fg_pct": 0.47})
    assert side["stats"]["pts"] == 75.0, "the players' games stand in for the team's"
    side = matchup.basketball_side([], {"pts": 600, "reb": 280, "fg_pct": 0.47})
    assert "pts" not in side["stats"] and "reb" not in side["stats"]
    assert side["stats"]["fg_pct"] == pytest.approx(47.0)
    side = matchup.basketball_side([], {"games_played": 1, "pts": 600})
    assert "pts" not in side["stats"], "600 points a game is a total"


def test_nfl_team_season_stats_sends_team_ids_as_an_array():
    """§890: the NFL's `team_season_stats` answered 400 "team_ids must be an
    array (use team_ids[]=value)" for every team on the first real sweep -
    §865 had guessed `team_ids` from the spec."""
    sent = []

    class _Nfl(_Client):
        async def get(self, league, kind, path, params, timeout=4.0):
            sent.append((path, dict(params)))
            return {"data": []}

    league = balldontlie.LEAGUES["nfl"]
    asyncio.run(matchup._read_team(_Nfl(), league, 26, {}))  # noqa: SLF001
    stats = [p for path, p in sent if path == "team_season_stats"]
    assert stats, "the NFL team row is asked"
    for params in stats:
        assert params.get("team_ids[]") == [26]
        assert "team_ids" not in params


# ---- Hockey's season from its box scores (§893) ---------------------------
def _box(gid, team, pid, first, last, pos="C", **kw):
    return dict({"game": {"id": gid}, "team": {"id": team}, "position": pos,
                 "player": {"id": pid, "first_name": first, "last_name": last,
                            "position_code": pos, "sweater_number": pid}}, **kw)


def _hockey_rows():
    return [
        _box(1, 4, 10, "David", "Pastrnak", "R", goals=2, assists=1, points=3,
             power_play_goals=1, shots_on_goal=6, plus_minus=1),
        _box(1, 4, 11, "Brad", "Marchand", "L", goals=0, assists=2, points=2,
             shots_on_goal=2, plus_minus=-1),
        _box(1, 4, 30, "Jeremy", "Swayman", "G", saves=30, shots_against=31, goals_against=1,
             time_on_ice="60:00", decision="W", starter=True),
        _box(1, 4, 31, "Joonas", "Korpisalo", "G", saves=None, shots_against=None,
             goals_against=None, time_on_ice=None, decision=None, starter=False),
        _box(2, 4, 10, "David", "Pastrnak", "R", goals=1, assists=0, points=1,
             power_play_goals=0, shots_on_goal=4, plus_minus=0),
        _box(2, 4, 11, "Brad", "Marchand", "L", goals=0, assists=3, points=3,
             shots_on_goal=1, plus_minus=-2),
        _box(2, 4, 31, "Joonas", "Korpisalo", "G", saves=20, shots_against=20, goals_against=0,
             time_on_ice="60:00", decision="W", starter=True),
        _box(2, 7, 99, "Other", "Team", "C", goals=5, assists=5, points=10),
    ]


def test_hockey_leaders_and_goalies_are_summed_from_box_scores():
    held = {"season": 2026, "games": matchup.nhl_game_lines(_hockey_rows(), 4)}
    assert 99 not in held["games"][2], "another team's player is never counted"
    side = matchup.nhl_box_side(held, [1, 2])
    assert side["leaders"]["points"]["name"] == "B. Marchand" and side["leaders"]["points"]["value"] == "5"
    assert side["leaders"]["goals"]["name"] == "D. Pastrnak" and side["leaders"]["goals"]["value"] == "3"
    assert side["leaders"]["assists"]["value"] == "5"
    # ESPN's sub-lines (§912), and the sweater number and position.
    assert side["leaders"]["points"]["sub"] == "0 G, 5 A"
    assert side["leaders"]["goals"]["sub"] == "1 PPG, 10 S"
    assert side["leaders"]["assists"]["sub"] == "-3 +/-", "power-play assists only from the season line"
    assert side["leaders"]["goals"]["number"] == "10" and side["leaders"]["goals"]["pos"] == "R"
    # Each played one game; the one dressed but unused is not counted.
    swayman = next(g for g in side["goalies"] if g["person"]["name"] == "J. Swayman")
    assert swayman["cells"] == ["1", "1-0-0", "1.00", ".968", "0"]
    korpi = next(g for g in side["goalies"] if g["person"]["name"] == "J. Korpisalo")
    assert korpi["cells"] == ["1", "1-0-0", "0.00", "1.000", "1"], "a lone clean win is a shutout"
    assert side["goalie_season"]["30"] == {"gp": 1, "sv": pytest.approx(30 / 31)}
    assert matchup.nhl_box_side(held, [1, 2, 3]) == {}, "never part of a season as the season"


class _HockeyBoxClient(_Client):
    async def get(self, league, kind, path, params, timeout=4.0):
        self.asked.append((path, dict(params)))
        if path == "games":
            return {"data": [{"id": g, "season": 2026, "status_state": "final"} for g in (1, 2)]
                    + [{"id": 3, "season": 2026, "status_state": "scheduled"}]}
        if path == "box_scores":
            return {"data": [r for r in _hockey_rows() if r["game"]["id"] in params["game_ids[]"]]}
        return {"data": []}


def test_hockey_box_scores_are_read_once_a_game(monkeypatch):
    import balldontlie_scores as bs

    monkeypatch.setattr(matchup, "NHL_BOX", {})
    monkeypatch.setattr(bs, "SCHEDULES", {})
    league = balldontlie.LEAGUES["nhl"]
    client = _HockeyBoxClient()
    side, complete = asyncio.run(matchup._nhl_box(client, league, 4, 2026))
    assert complete and side["leaders"]["points"]["name"] == "B. Marchand"
    asked = [p for p, _ in client.asked if p == "box_scores"]
    assert len(asked) == 1, "both games in one request"
    params = next(q for p, q in client.asked if p == "box_scores")
    assert params["game_ids[]"] == [1, 2] and params["team_ids[]"] == [4]
    client.asked.clear()
    asyncio.run(matchup._nhl_box(client, league, 4, 2026))
    assert not [p for p, _ in client.asked if p == "box_scores"], "a game is read once, ever"


def test_the_starting_goalies_lead_a_hockey_page(monkeypatch):
    found = matchup.nhl_starters(_hockey_rows() + [
        _box(1, 7, 70, "Frederik", "Andersen", "G", starter=True, saves=27, shots_against=31)])
    assert found[1][4]["last_name"] == "Swayman" and found[1][7]["last_name"] == "Andersen"
    assert found[2] == {4: _hockey_rows()[6]["player"]}, "skaters and backups are never starters"
    home = {"goalie_season": {"30": {"gp": 24, "sv": 0.9123}}}
    out = matchup.sections("nhl", home, {}, goalies={"home": found[1][4], "away": found[1][7]})
    first = out[0]
    assert first["title"] == "Starting goalies"
    assert first["rows"][0]["home"]["value"] == ".912" and first["rows"][0]["home"]["sub"] == "24 GP"
    assert first["rows"][0]["away"]["value"] == "—", "a goalie the sums lack is his name alone"


def matchup_store_mod():
    import matchup_store
    return matchup_store


def test_a_failed_hockey_box_read_waits_the_six_hours(monkeypatch):
    import balldontlie_scores as bs

    monkeypatch.setattr(matchup, "NHL_BOX", {})
    monkeypatch.setattr(bs, "SCHEDULES", {})

    class C(_Client):
        async def get(self, league, kind, path, params, timeout=4.0):
            if path == "box_scores":
                raise RuntimeError("refused")
            return await _HockeyBoxClient().get(league, kind, path, params, timeout)

    side = asyncio.run(matchup._read_team(C(), balldontlie.LEAGUES["nhl"], 4, {}))
    assert not side.get("partial"), "a refused read is not retried hourly"


def test_hockey_starting_goalies_are_asked_only_once_a_game_is_on(monkeypatch):
    import balldontlie_scores as bs

    for name, value in (("TEAMS_HELD", {}), ("GAMES", {}), ("NHL_STARTERS", {}), ("NHL_BOX", {})):
        monkeypatch.setattr(matchup, name, value)
    monkeypatch.setattr(bs, "SCHEDULES", {})
    monkeypatch.setattr(matchup_store_mod(), "save", lambda *a, **k: None)
    league = balldontlie.LEAGUES["nhl"]

    class C(_Client):
        async def get(self, league, kind, path, params, timeout=4.0):
            self.asked.append((path, dict(params)))
            if path == "box_scores" and "team_ids[]" not in params:
                return {"data": [_box(5, 1, 30, "A", "Home", "G", starter=True),
                                 _box(5, 2, 31, "B", "Away", "G", starter=True)]}
            return {"data": []}

    home, away = {"id": 1, "full_name": "Boston Bruins"}, {"id": 2, "full_name": "Carolina Hurricanes"}
    client = C()
    asyncio.run(matchup.refresh(client, league, [(home, away, 6, True, False)], read=True))
    assert not [p for p, q in client.asked if p == "box_scores" and "team_ids[]" not in q], \
        "nothing names a starter before the puck drops"
    asyncio.run(matchup.refresh(client, league, [(home, away, 5, False, True)], read=True))
    assert matchup.NHL_STARTERS[5]["found"][1]["last_name"] == "Home"


# ---- Hockey's leaders as ESPN prints them (§912) ---------------------------
def _season_pairs(**kw):
    return [{"name": k, "value": v} for k, v in kw.items()]


def test_hockey_leaders_take_their_own_season_line():
    held = {"season": 2026, "games": matchup.nhl_game_lines(_hockey_rows(), 4)}
    box = matchup.nhl_box_side(held, [1, 2])
    assert box["leader_whos"]["points"]["id"] == 11 and box["leader_whos"]["goals"]["gp"] == 2
    seasons = {
        11: matchup.skater_season(_season_pairs(gamesPlayed=2, goals=0, assists=5, points=5,
                                                powerPlayGoals=0, powerPlayPoints=2, shots=3,
                                                plusMinus=-3)),
        # Traded in: his line carries another club's games and is not used.
        10: matchup.skater_season(_season_pairs(gamesPlayed=30, goals=16, assists=7, points=23,
                                                powerPlayGoals=7, powerPlayPoints=9, shots=108,
                                                plusMinus=2)),
    }
    out = matchup.nhl_official_leaders(box, seasons)
    assert out["assists"]["sub"] == "2 PPA, -3 +/-"
    assert out["points"]["sub"] == "0 G, 5 A"
    assert out["goals"]["value"] == "3" and out["goals"]["sub"] == "1 PPG, 10 S"


def test_hockey_season_pairs_read_in_either_spelling():
    line = matchup.skater_season(_season_pairs(games_played=34, power_play_points=17,
                                               plus_minus=2, shots=51))
    assert line["gp"] == 34 and line["ppp"] == 17 and line["pm"] == 2 and line["s"] == 51
    assert line["ppg"] is None


def test_a_hockey_box_kept_before_its_sub_lines_is_read_again(monkeypatch):
    import balldontlie_scores as bs

    monkeypatch.setattr(bs, "SCHEDULES", {})
    old = matchup.nhl_game_lines(_hockey_rows(), 4)
    for lines in old.values():
        for line in lines.values():
            for k in ("ppg", "s", "pm"):
                line.pop(k, None)
    monkeypatch.setattr(matchup, "NHL_BOX", {("nhl", 4): {"season": 2026, "games": old}})
    side = matchup.nhl_box_side(matchup.NHL_BOX[("nhl", 4)], [1, 2])
    assert side["leaders"]["goals"]["sub"] == "", "never a sum short of its games"
    client = _HockeyBoxClient()
    side, complete = asyncio.run(matchup._nhl_box(client, balldontlie.LEAGUES["nhl"], 4, 2026))
    assert [p for p, _ in client.asked if p == "box_scores"], "the old games are read again"
    assert complete and side["leaders"]["goals"]["sub"] == "1 PPG, 10 S"


def test_a_hockey_team_read_asks_its_leaders_season_lines(monkeypatch):
    import balldontlie_scores as bs

    monkeypatch.setattr(matchup, "NHL_BOX", {})
    monkeypatch.setattr(matchup, "NHL_LEADERS", {})
    monkeypatch.setattr(bs, "SCHEDULES", {})

    class C(_HockeyBoxClient):
        async def get(self, league, kind, path, params, timeout=4.0):
            if path == "players/11/season_stats":
                self.asked.append((path, dict(params)))
                return {"data": _season_pairs(gamesPlayed=2, goals=0, assists=5, points=5,
                                              powerPlayGoals=0, powerPlayPoints=1, shots=3,
                                              plusMinus=-3)}
            return await super().get(league, kind, path, params, timeout)

    client = C()
    side = asyncio.run(matchup._read_team(client, balldontlie.LEAGUES["nhl"], 4, {}))
    asked = [p for p, _ in client.asked if p.endswith("/season_stats") and p.startswith("players/")]
    assert sorted(set(asked)) == ["players/10/season_stats", "players/11/season_stats"]
    assert len(asked) == len(set(asked)), "one request a player"
    assert side["leaders"]["assists"]["sub"] == "1 PPA, -3 +/-"
    out = matchup.sections("nhl", side, {})
    leaders = next(x for x in out if x["kind"] == "leaders")
    assert [r["label"] for r in leaders["rows"]] == ["Points", "Goals", "Assists"]
