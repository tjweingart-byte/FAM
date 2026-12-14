"""A game's matchup page: both sides' records, season leaders and team stats.

PROBLEMS.md §865, the owner 12.11.26, after the deck of ten ways a game tile
could ask before it plays: "Build option 9. This should have the teams
records, the odds and the betting line of the game, and it should have player
stats underneath", with screenshots of a basketball, football, soccer and
hockey game page. A tap on a game card opens this page (`screen-matchup`);
its one play button is the old popup's question.

**What it holds, per side** (`Side`): the record from the league's own
standings, each season-leader category's best player with a line of
supporting figures, and the team's season figures. Nothing is spoken from
it: it is a page, never evidence (an episode asks its own providers,
`rule:live-facts`).

**When it is asked** (`rule:sweep-on-demand`). Only on the sports sweep's
clock, from `balldontlie_scores.Signals.collect`, beside the odds, for the
games the sweep just read; each team at most once per `TEAM_SECONDS`,
and only while the minute holds the listeners' reserve and the team's
requests (`REQUESTS`). A page reads `for_game`, which is memory only.
Off on staging (`spend_guard.FORCED["MATCHUP_STATS"]`) and by
`MATCHUP_STATS=0`.

**Shapes** are BALLDONTLIE's published OpenAPI specs (www.balldontlie.io/
openapi/<league>.yml, read 12.11.26), not answers from the API: this
machine holds no key. Every reader takes what it recognises and leaves
the rest out, so a field that is not where the spec says costs a blank,
never a wrong number. Hockey's team figures are named by the spec's team
leader types; their season-stats names were not published.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Optional

from config import settings

log = logging.getLogger(__name__)

#: A team's figures are asked again after this long: season numbers move
#: once a game.
TEAM_SECONDS = 6 * 3600.0
#: Older than this, held figures are not shown.
MAX_AGE = 36 * 3600.0
#: A failed read is tried again after this.
RETRY_SECONDS = 3600.0
#: The most teams of one league a run of the page reads takes (§875: 30,
#: a night's NBA slate, since the reads run apart from the sweep).
MAX_TEAMS_PER_SWEEP = 30
#: Leaders shown per side in a ranked list (soccer's top scorers).
RANKED = 3

#: (league, team id) -> {"at": when read, "side": dict}. `side` is {} when
#: the read failed; kept so it is not asked again before `RETRY_SECONDS`.
TEAMS_HELD: dict = {}
#: (home, away) lower-cased names -> {(league, game id): {"league",
#: "home_id", "away_id", "game_id", "starts", "final", "at"}}: which teams a
#: card's game is, from the sweep that saw it. A pairing can be several
#: games - a baseball series is three days running, and two clubs can meet
#: in a league and a cup the same week - so each is kept and `for_game`
#: picks the one the card means (`_this_game`).
GAMES: dict = {}
#: league -> (read at, {stat type: rows}): hockey's league-wide leader lists.
NHL_LEADERS: dict = {}
#: **The NFL's defence** (§871): the provider's season rows carry no sacks
#: or tackles, only its per-game rows do, so they are summed here a game at
#: a time and kept: (league, team id) -> {"season", "games": {game id:
#: {player id: {"player", "sacks", "tackles", "solo", "tfl"}}}}. A game is
#: read once, ever; a sweep reads at most `NFL_GAMES_PER_READ` new ones, and
#: the leaders are shown only once every finished game is in - a sum over
#: part of a season is never printed as the season's.
NFL_DEFENSE: dict = {}
NFL_GAMES_PER_READ = 4
#: A hockey side's goaltenders read for the table (§871), most starts first.
NHL_GOALIES = 3
#: **Hockey's season from its box scores** (§893): the leader lists and the
#: goalies' `season_stats` were read by guessed names and came back empty on
#: production, while the box score's fields are the spec's own. (league,
#: team id) -> {"season", "games": {game id: {player id: line}}}. A game is
#: read once, ever, `NHL_GAMES_PER_REQUEST` to a request (about twenty rows
#: a side a game; two pages in case both sides come back), at most
#: `NHL_BOX_REQUESTS` reads of them a sweep; the leaders and
#: the goalie table are drawn from it only once every finished game is in.
NHL_BOX: dict = {}
NHL_GAMES_PER_REQUEST = 4
NHL_BOX_REQUESTS = 2
#: **Hockey's starting goalies** (§893): game id -> {"at", "found": {team id:
#: player}}. The box score marks the starter (`starter`), so a game is asked
#: only once it is under way or over, at most every `PITCHERS_SECONDS`
#: until both are named; nothing names one before the puck drops (the
#: projected lineups say their order "does not confirm the starting goalie").
NHL_STARTERS: dict = {}
NHL_STARTER_GAMES = 5

#: Requests one team costs, roughly, by how its league is read: the sweep
#: stops before a team the minute cannot hold.
#: The worst case, counted from `_read_team` (an audit found hockey's three
#: leader lists left out). Soccer: 3 match pages, `soccer_pages(40)`, the
#: team rows and the roster.
REQUESTS = {"nba": 4, "basketball": 3, "nfl": 4 + 2 * NFL_GAMES_PER_READ, "ncaaf": 3,
            "soccer": 19, "nhl": 4 + 1 + NHL_GOALIES + 1 + 2 * NHL_BOX_REQUESTS + 3,
            "mlb": 3}
#: How long the page reads after a sweep may run (§872): in a task of their
#: own since the sweep's twelve-second ceiling left them nothing on
#: production. What was read before it ran out is kept; the rest is read
#: next sweep. Each request still stops before the listeners' reserve.
#: 240s since §875: every held card's games, finals too, in one run.
SWEEP_SECONDS = 240.0
#: league -> the last read that failed, for /admin (`rule:failures-visible`).
FAILURES: dict = {}
#: Baseball's starting pitchers (§866): game id -> {"at", "found": {team id:
#: player}}. The provider lists a game's probable pitchers one to two hours
#: before the first pitch, so a game without them is asked again after
#: `PITCHERS_SECONDS`, never more often, and only before it starts.
PITCHERS: dict = {}
PITCHERS_SECONDS = 1800.0
#: The most of a card's games one lineups read asks about.
PITCHER_GAMES = 15


#: The last run of the pages' reads after a sweep (§874), for
#: `/api/health`: when it started and ended, how it ended, which leagues it
#: reached and how many teams it read.
LAST_READS: dict = {}


# --------------------------------------------------------------------------
# Kept in Atlas (§876, `matchup_store`): written behind memory, read back
# at boot and for a page whose game memory does not hold.
# --------------------------------------------------------------------------
#: (league, game id) -> (what was written, when): a game is written when it
#: is new or changes, and at most hourly otherwise - not 200 games a sweep.
_GAMES_KEPT: dict = {}
_STANDINGS_KEPT: dict = {}
GAME_REWRITE_SECONDS = 3600.0


def _keep(kind: str, key, body, at: float) -> None:
    try:
        import matchup_store

        matchup_store.save(kind, key, body, at)
    except Exception:  # noqa: BLE001 - keeping is never the page's cost
        log.exception("matchup: could not keep %s %r", kind, key)


def _keep_game(league: str, game_id, entry: dict, home: str, away: str, now: float) -> None:
    said = {k: v for k, v in entry.items() if k != "at"}
    last = _GAMES_KEPT.get((league, game_id))
    if last and last[0] == said and now - last[1] < GAME_REWRITE_SECONDS:
        return
    _GAMES_KEPT[(league, game_id)] = (said, now)
    try:
        import matchup_store

        matchup_store.save("game", (league, game_id), dict(entry, names=[home, away]),
                           now, pair=(home, away))
    except Exception:  # noqa: BLE001
        log.exception("matchup: could not keep game %r", game_id)


def restore(found: list, now: Optional[float] = None) -> int:
    """Put kept figures back in memory: `(kind, key, body, at)` rows from
    `matchup_store`. Memory's own newer copy always wins; nothing past
    `MAX_AGE` (but the NFL's and hockey's season sums) comes back. Returns how many."""
    import balldontlie_scores as bs

    now = time.time() if now is None else now
    put = 0
    for kind, key, body, at in found:
        try:
            if kind not in ("nfl", "nhl") and now - at > MAX_AGE:
                continue
            if kind == "team":
                key = tuple(key)
                if (TEAMS_HELD.get(key) or {}).get("at", 0.0) >= at:
                    continue
                TEAMS_HELD[key] = body
            elif kind == "game":
                key = tuple(key)
                names = body.pop("names", None) or []
                if len(names) != 2:
                    continue
                held = GAMES.setdefault(_key(*names), {})
                if (held.get(key) or {}).get("at", 0.0) >= at:
                    continue
                held[key] = body
                _GAMES_KEPT[key] = ({k: v for k, v in body.items() if k != "at"}, at)
            elif kind == "pitchers":
                if (PITCHERS.get(key) or {}).get("at", 0.0) >= at:
                    continue
                PITCHERS[key] = body
            elif kind in ("nfl", "nhl"):
                key = tuple(key)
                into = NFL_DEFENSE if kind == "nfl" else NHL_BOX
                mine = into.get(key)
                if mine and len(mine.get("games") or {}) >= len(body.get("games") or {}):
                    continue
                into[key] = body
            elif kind == "goalies":
                if (NHL_STARTERS.get(key) or {}).get("at", 0.0) >= at:
                    continue
                NHL_STARTERS[key] = body
            elif kind == "standings":
                if (bs.STANDINGS.get(key) or (0.0, {}))[0] >= at:
                    continue
                bs.STANDINGS[key] = (at, body)
                _STANDINGS_KEPT[key] = at
            else:
                continue
            put += 1
        except Exception:  # noqa: BLE001 - one bad row is skipped
            log.exception("matchup: could not restore %s %r", kind, key)
    return put


def restore_from_store() -> int:
    """The boot's one read (in a thread): every kept figure still current."""
    import matchup_store

    if not matchup_store.active():
        return 0
    matchup_store.ensure_indexes()
    put = restore(matchup_store.load_all())
    log.info("matchup: %d kept figures restored from Atlas", put)
    return put


def restore_pair(home: str, away: str) -> int:
    """A page whose game memory does not hold: that pairing, from Atlas."""
    import matchup_store

    if not matchup_store.active():
        return 0
    return restore(matchup_store.load_pair(home, away))


def _store_report() -> dict:
    try:
        import matchup_store

        return matchup_store.report()
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}


def report() -> dict:
    """What `/api/health` says about the matchup pages (§874,
    `rule:failures-visible`): whether they are on, how many games are
    remembered and how many teams' figures are held, the last read run, and
    each league's last failed read. Memory only."""
    games = sum(len(v) for v in GAMES.values())
    return {"enabled": enabled(), "games_remembered": games,
            "teams_held": len([1 for v in TEAMS_HELD.values() if v.get("side")]),
            "last_reads": dict(LAST_READS), "failures": dict(FAILURES),
            "store": _store_report()}


def enabled() -> bool:
    return bool(getattr(settings, "matchup_stats", True))


def _row_abbr(team: dict) -> str:
    """A game row's team's short name ("DEN"), as `team_abbreviation` reads
    a catalogue's; "" when it has none."""
    for field in ("abbreviation", "abbr", "short_name"):
        value = str((team or {}).get(field) or "").strip()
        if value and len(value) <= 5:
            return value.upper()
    return ""


def _key(home: str, away: str) -> tuple:
    return (str(home or "").strip().lower(), str(away or "").strip().lower())


def kind_of(league_key: str) -> str:
    """How a league's matchup is read, or "" for one with no page figures."""
    if league_key == "nba":
        return "nba"
    if league_key in ("wnba", "ncaab", "ncaaw"):
        return "basketball"
    if league_key in ("nfl", "ncaaf"):
        return league_key
    if league_key == "nhl":
        return "nhl"
    if league_key == "mlb":
        return "mlb"
    import balldontlie_scores

    shape = balldontlie_scores.SHAPES.get(league_key)
    if shape is not None and shape is balldontlie_scores._SOCCER:  # noqa: SLF001
        return "soccer"
    return ""


# --------------------------------------------------------------------------
# Numbers and names
# --------------------------------------------------------------------------
def _num(value) -> Optional[float]:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _fmt(value: Optional[float], places: int = 1) -> str:
    if value is None:
        return ""
    if places == 0:
        return f"{int(round(value)):,}"
    return f"{value:.{places}f}"


def _pct(value) -> Optional[float]:
    """A share as a percentage: 0.472 and 47.2 are both 47.2."""
    v = _num(value)
    if v is None:
        return None
    return v * 100.0 if v <= 1.0 else v


def short_name(player: dict) -> str:
    """"Jamal Murray" -> "J. Murray"; a one-word name stays whole."""
    player = player or {}
    first = str(player.get("first_name") or "").strip()
    last = str(player.get("last_name") or "").strip()
    if not (first or last):
        full = str(player.get("full_name") or player.get("display_name")
                   or player.get("short_name") or player.get("name") or "").strip()
        parts = full.split()
        if len(parts) < 2:
            return full
        first, last = parts[0], " ".join(parts[1:])
    if not first:
        return last
    if not last:
        return first
    return f"{first[0]}. {last}"


def _person(player: dict, value: str, sub: str = "", number=None, pos=None) -> dict:
    player = player or {}
    number = number if number not in (None, "") else (
        player.get("jersey_number") if player.get("jersey_number") not in (None, "")
        else player.get("sweater_number"))
    pos = pos or player.get("position_abbreviation") or player.get("position") \
        or player.get("position_code") or ""
    return {"name": short_name(player), "number": "" if number in (None, "") else str(number),
            "pos": str(pos or "")[:3], "value": value, "sub": sub}


def record_of(league_key: str, row: Optional[dict]) -> str:
    """A side's record as the league's table has it: "12-9", "9-3-1"
    (a tie), "15-13-0" (hockey's overtime losses), "8-6-4" (soccer's
    wins, draws, losses)."""
    if not row:
        return ""
    w = _num(row.get("wins", row.get("won")))
    l = _num(row.get("losses", row.get("lost")))  # noqa: E741
    if w is None or l is None:
        return ""
    w, l = int(w), int(l)  # noqa: E741
    if league_key == "nhl":
        return f"{w}-{l}-{int(_num(row.get('ot_losses')) or 0)}"
    draws = _num(row.get("draws", row.get("drawn")))
    if draws is not None and kind_of(league_key) == "soccer":
        return f"{w}-{int(draws)}-{l}"
    ties = _num(row.get("ties"))
    return f"{w}-{l}-{int(ties)}" if ties else f"{w}-{l}"


def regular_only(rows: list) -> list:
    """The regular season's rows where a provider sends postseason ones
    too, as `balldontlie._regular` reads them."""
    return [r for r in rows if isinstance(r, dict) and not r.get("postseason")
            and str(r.get("season_type") or "").lower() not in ("postseason", "3")]


def _best(rows: list, key, at_least: float = 0.0) -> Optional[dict]:
    scored = [(key(r), r) for r in rows]
    scored = [(v, r) for v, r in scored if v is not None and v > at_least]
    if not scored:
        return None
    return max(scored, key=lambda p: p[0])[1]


# --------------------------------------------------------------------------
# Each league's reader: a `side` dict from BALLDONTLIE's rows
# --------------------------------------------------------------------------
def nba_side(players: list, averages: list, team: Optional[dict]) -> dict:
    """The NBA: active roster, `season_averages/general` (type base) and
    `team_season_averages/general`. A leader must have played at least
    two fifths of the team's games, so a one-game call-up is never the
    team's scorer."""
    roster = {p.get("id"): p for p in players if isinstance(p, dict)}
    rows = []
    for a in averages:
        if not isinstance(a, dict):
            continue
        pid = (a.get("player") or {}).get("id")
        if pid not in roster:
            continue
        rows.append((dict(roster[pid], **{k: v for k, v in (a.get("player") or {}).items()
                                          if v not in (None, "")}), a.get("stats") or {}))
    stats = (team or {}).get("stats") or {}
    team_gp = _num(stats.get("gp")) or max((_num(s.get("gp")) or 0 for _, s in rows), default=0)
    floor = 0.4 * team_gp
    rows = [(p, s) for p, s in rows if (_num(s.get("gp")) or 0) >= floor]
    leaders = {}

    def lead(cat, field, sub):
        found = _best(rows, lambda r: _num(r[1].get(field)))
        if found:
            p, s = found
            leaders[cat] = _person(p, _fmt(_num(s.get(field))), sub(s))

    lead("pts", "pts", lambda s: ", ".join(x for x in (
        f"{_fmt(_pct(s.get('fg_pct')))} FG%" if _pct(s.get("fg_pct")) is not None else "",
        f"{_fmt(_pct(s.get('ft_pct')))} FT%" if _pct(s.get("ft_pct")) is not None else "") if x))
    lead("reb", "reb", lambda s: ", ".join(x for x in (
        f"{_fmt(_num(s.get('dreb')))} DRPG" if _num(s.get("dreb")) is not None else "",
        f"{_fmt(_num(s.get('oreb')))} ORPG" if _num(s.get("oreb")) is not None else "") if x))
    lead("ast", "ast", lambda s: ", ".join(x for x in (
        f"{_fmt(_num(s.get('tov')))} TOPG" if _num(s.get("tov")) is not None else "",
        f"{_fmt(_num(s.get('min')))} MPG" if _num(s.get("min")) is not None else "") if x))
    out = {}
    pts, pm = _num(stats.get("pts")), _num(stats.get("plus_minus"))
    for key, value in (("pts", pts), ("opp_pts", pts - pm if pts is not None and pm is not None else None),
                       ("fg_pct", _pct(stats.get("fg_pct"))), ("reb", _num(stats.get("reb"))),
                       ("ast", _num(stats.get("ast"))), ("blk", _num(stats.get("blk"))),
                       ("stl", _num(stats.get("stl")))):
        if value is not None:
            out[key] = value
    return {"leaders": leaders, "stats": out}


#: What no basketball side averages a game: above it, a team figure is a
#: season total and is left out (§878).
TEAM_PER_GAME_CEILING = {"pts": 150.0, "reb": 75.0, "ast": 45.0, "blk": 20.0, "stl": 25.0}


def basketball_side(players: list, team: Optional[dict]) -> dict:
    """The WNBA and the colleges: `player_season_stats` and
    `team_season_stats` by team. Averages or totals is told apart as
    `balldontlie.basketball_lines` does (`basketball_counts_are_totals`),
    and a leader nobody could average is withheld (§878)."""
    import balldontlie

    rows = []
    for r in players:
        if not isinstance(r, dict):
            continue
        gp = _num(r.get("games_played")) or 0
        if gp <= 0:
            continue
        rows.append((r.get("player") or {}, gp, r))
    # Averages or totals, decided once for the whole answer (a bench
    # player's 50 season minutes are not an average), and minutes apart
    # from the counts: college basketball sends minutes a game beside
    # season totals (§878).
    totals = balldontlie.basketball_counts_are_totals([r for _, _, r in rows])
    minutes_totals = balldontlie.basketball_minutes_are_totals([r for _, _, r in rows])
    rows = [(p, gp, gp if totals else 1.0, r) for p, gp, r in rows]
    team_gp = max((gp for _, gp, _, _ in rows), default=0)
    rows = [x for x in rows if x[1] >= 0.4 * team_gp]
    leaders = {}

    def lead(cat, field, sub):
        found = _best(rows, lambda x: (_num(x[3].get(field)) or 0) / x[2] if _num(x[3].get(field)) is not None else None)
        if found:
            p, _, per, r = found
            value = _num(r.get(field)) / per
            if not balldontlie.basketball_plausible_per_game({field: value}):
                return  # a total is never drawn under "Avg. per game" (§878)
            leaders[cat] = _person(p, _fmt(value), sub(r, per))

    lead("pts", "pts", lambda r, per: ", ".join(x for x in (
        f"{_fmt(_pct(r.get('fg_pct')))} FG%" if _pct(r.get("fg_pct")) is not None else "",
        f"{_fmt(_pct(r.get('ft_pct')))} FT%" if _pct(r.get("ft_pct")) is not None else "") if x))
    lead("reb", "reb", lambda r, per: (
        f"{_fmt(_num(r.get('min')) / ((_num(r.get('games_played')) or 1) if minutes_totals else 1.0))} MPG"
        if _num(r.get("min")) is not None else ""))
    lead("ast", "ast", lambda r, per: (f"{_fmt((_num(r.get('turnover')) or 0) / per)} TOPG"
                                       if _num(r.get("turnover")) is not None else ""))
    out = {}
    if team:
        gp = _num(team.get("games_played")) or team_gp
        # The players' answer decides; alone, no team averages 130 points.
        team_totals = totals if rows else (_num(team.get("pts")) or 0) > 130
        # Totals with no count of games to divide by are left out, never
        # drawn as a game's figures (§878).
        per = (gp if gp else None) if team_totals else 1.0
        for key, field in (("pts", "pts"), ("reb", "reb"), ("ast", "ast"),
                           ("blk", "blk"), ("stl", "stl")):
            v = _num(team.get(field))
            if v is not None and per and v / per <= TEAM_PER_GAME_CEILING[key]:
                out[key] = v / per
        if _pct(team.get("fg_pct")) is not None:
            out["fg_pct"] = _pct(team.get("fg_pct"))
    return {"leaders": leaders, "stats": out}


def football_side(players: list, team: Optional[dict], standing: Optional[dict]) -> dict:
    """The NFL (`season_stats` by team) and college football
    (`player_season_stats` by team): season totals, the regular season's."""
    rows = regular_only(players)
    n = lambda r, k: _num(r.get(k))  # noqa: E731
    leaders = {}

    def lead(cat, field, sub):
        found = _best(rows, lambda r: n(r, field))
        if found:
            leaders[cat] = _person(found.get("player") or {}, _fmt(n(found, field), 0), sub(found))

    lead("pass", "passing_yards", lambda r: (
        f"{_fmt(n(r, 'passing_completions'), 0)}/{_fmt(n(r, 'passing_attempts'), 0)}, "
        f"{_fmt(n(r, 'passing_touchdowns') or 0, 0)} TD, {_fmt(n(r, 'passing_interceptions') or 0, 0)} INT"
        if n(r, "passing_attempts") else ""))
    lead("rush", "rushing_yards", lambda r: (
        f"{_fmt(n(r, 'rushing_attempts'), 0)} CAR, {_fmt(n(r, 'rushing_touchdowns') or 0, 0)} TD"
        if n(r, "rushing_attempts") else ""))
    lead("rec", "receiving_yards", lambda r: (
        f"{_fmt(n(r, 'receptions'), 0)} REC, {_fmt(n(r, 'receiving_touchdowns') or 0, 0)} TD"
        if n(r, "receptions") else ""))
    # College rows carry the defence; the NFL's season rows do not.
    lead("sacks", "sacks", lambda r: "")
    lead("tackles", "total_tackles", lambda r: "")
    out = {}
    if standing:
        gp = sum(_num(standing.get(k)) or 0 for k in ("wins", "losses", "ties"))
        pf, pa = _num(standing.get("points_for")), _num(standing.get("points_against"))
        if gp and pf is not None:
            out["pts"] = pf / gp
        if gp and pa is not None:
            out["opp_pts"] = pa / gp
    if team:
        for key, field in (("yds", "total_offensive_yards_per_game"),
                           ("pass_yds", "passing_yards_per_game"),
                           ("rush_yds", "rushing_yards_per_game")):
            v = _num(team.get(field))
            if v is not None:
                out[key] = v
        if "pts" not in out and _num(team.get("total_points_per_game")) is not None:
            out["pts"] = _num(team.get("total_points_per_game"))
    return {"leaders": leaders, "stats": out}


def nfl_defense_leaders(held: dict, finished: list) -> dict:
    """Sacks and tackles leaders from the summed games, or {} while any
    finished game is still unread (§871)."""
    games = (held or {}).get("games") or {}
    if not finished or any(g not in games for g in finished):
        return {}
    totals: dict = {}
    for gid in finished:
        for pid, line in (games.get(gid) or {}).items():
            t = totals.setdefault(pid, {"player": line.get("player") or {}, "sacks": 0.0,
                                        "tackles": 0.0, "solo": 0.0, "tfl": 0.0})
            for k in ("sacks", "tackles", "solo", "tfl"):
                t[k] += line.get(k) or 0.0
    rows = list(totals.values())
    out = {}
    best = _best(rows, lambda r: r["sacks"] or None)
    if best:
        out["sacks"] = _person(best["player"], _fmt(best["sacks"], 1 if best["sacks"] % 1 else 0),
                               f"{_fmt(best['tfl'], 0)} TFL" if best["tfl"] else "")
    best = _best(rows, lambda r: r["tackles"] or None)
    if best:
        out["tackles"] = _person(best["player"], _fmt(best["tackles"], 0),
                                 f"{_fmt(best['solo'], 0)} solo" if best["solo"] else "")
    return out


def nfl_game_lines(rows: list, team_id) -> dict:
    """One game's per-player rows (`/nfl/v1/stats`) cut to `team_id`'s
    players: their sacks and tackles."""
    out = {}
    for r in rows or []:
        if not isinstance(r, dict) or (r.get("team") or {}).get("id") != team_id:
            continue
        player = r.get("player") or {}
        if player.get("id") is None:
            continue
        sacks, tackles = _num(r.get("defensive_sacks")), _num(r.get("total_tackles"))
        if not sacks and not tackles:
            continue
        out[player["id"]] = {"player": player, "sacks": sacks or 0.0, "tackles": tackles or 0.0,
                             "solo": _num(r.get("solo_tackles")) or 0.0,
                             "tfl": _num(r.get("tackles_for_loss")) or 0.0}
    return out


async def _nfl_defense(client, league, team_id, season) -> dict:
    """Read the team's finished regular-season games not yet summed, at
    most `NFL_GAMES_PER_READ`; returns (leaders once all are in, whether
    all are in)."""
    import balldontlie_scores as bs
    import live_facts

    held = NFL_DEFENSE.get((league.key, team_id))
    if not held or held.get("season") != season:
        held = NFL_DEFENSE[(league.key, team_id)] = {"season": season, "games": {}}
    games = await bs._pages(client, league, "games", "games",  # noqa: SLF001
                            {"team_ids[]": [team_id], "seasons[]": [season],
                             "season_types[]": [2], "per_page": 100}, pages=1)
    finished = [g.get("id") for g in games if isinstance(g, dict) and g.get("id") is not None
                and not g.get("postseason") and bs.status_of(g) == live_facts.FINAL]
    new = [g for g in finished if g not in held["games"]][:NFL_GAMES_PER_READ]
    for gid in new:
        rows = await bs._pages(client, league, "box", "stats",  # noqa: SLF001
                               {"game_ids[]": [gid], "per_page": 100}, pages=2)
        held["games"][gid] = nfl_game_lines(rows, team_id)
    return nfl_defense_leaders(held, finished), all(g in held["games"] for g in finished)


def soccer_side(team_id, matches: list, player_rows: list, roster: list,
                team_rows: list) -> dict:
    """A soccer side: its finished matches this season (`matches`), every
    player's line in them (`player_match_stats`, summed), its roster for
    names (`rosters`) and both sides' match figures (`team_match_stats`)."""
    import balldontlie_scores as bs
    import live_facts

    finished = []
    for m in matches:
        if not isinstance(m, dict) or bs.status_of(m) != live_facts.FINAL:
            continue
        hs, as_ = bs.score_of(m)
        if hs is None or as_ is None:
            continue
        home = m.get("home_team_id") == team_id
        if not home and m.get("away_team_id") != team_id:
            continue
        finished.append((m.get("id"), hs if home else as_, as_ if home else hs))
    ids = {mid for mid, _, _ in finished}
    out: dict = {}
    if finished:
        games = len(finished)
        gf = sum(f for _, f, _ in finished) / games
        ga = sum(a for _, _, a in finished) / games
        out.update(gf=gf, ga=ga, gd=gf - ga, clean=float(sum(1 for _, _, a in finished if a == 0)))
    people = {}
    for r in roster:
        if isinstance(r, dict) and isinstance(r.get("player"), dict):
            people[r["player"].get("id")] = r
    totals: dict = {}
    for r in player_rows:
        if not isinstance(r, dict) or r.get("team_id") != team_id or r.get("match_id") not in ids:
            continue
        t = totals.setdefault(r.get("player_id"), {"goals": 0, "assists": 0, "apps": 0, "shirt": None})
        t["goals"] += int(_num(r.get("goals")) or 0)
        t["assists"] += int(_num(r.get("assists")) or 0)
        if (_num(r.get("appearances")) or 0) > 0 or (_num(r.get("minutes_played")) or 0) > 0:
            t["apps"] += 1
        if r.get("shirt_number") is not None:
            t["shirt"] = r.get("shirt_number")
    ranked = {}
    for cat, field in (("goals", "goals"), ("assists", "assists")):
        best = sorted(((pid, t) for pid, t in totals.items() if t[field] > 0 and pid in people),
                      key=lambda p: (-p[1][field], p[1]["apps"]))[:RANKED]
        ranked[cat] = [_person(people[pid]["player"], str(t[field]), f"{t['apps']} APP",
                               number=people[pid].get("jersey_number") or t["shirt"],
                               pos=people[pid].get("position_abbreviation") or people[pid].get("position"))
                       for pid, t in best]
    mine = [r for r in team_rows if isinstance(r, dict) and r.get("team_id") == team_id
            and r.get("match_id") in ids]
    theirs = {r.get("match_id"): r for r in team_rows if isinstance(r, dict)
              and r.get("team_id") != team_id and r.get("match_id") in ids}
    poss = [_num(r.get("possession_pct")) for r in mine if _num(r.get("possession_pct")) is not None]
    if poss:
        out["poss"] = sum(poss) / len(poss)
    saves = sum(_num(r.get("saves")) or 0 for r in mine)
    faced = sum(_num((theirs.get(r.get("match_id")) or {}).get("shots_on_target")) or 0 for r in mine)
    if faced:
        out["save_pct"] = 100.0 * saves / faced
    return {"ranked": {k: v for k, v in ranked.items() if v}, "stats": out}


#: Hockey's team figures by the spec's team-leader type names, normalised.
NHL_TEAM = (("goalsforpergame", "gf"), ("goalsagainstpergame", "ga"),
            ("shotsforpergame", "shots"), ("shotsagainstpergame", "shots_against"),
            ("powerplaypercentage", "pp_pct"), ("penaltykillpercentage", "pk_pct"),
            ("faceoffwinpercentage", "fo_pct"))


def _norm(name) -> str:
    return re.sub(r"[^a-z]", "", str(name or "").lower())


def nhl_side(team_id, pairs: list, standing: Optional[dict], leaders: dict) -> dict:
    """Hockey: the team's `season_stats` (name and value pairs), its
    standing, and the league's leader lists (`player_stats/leaders`) cut to
    this team's players - read once a day for the whole league."""
    values = {_norm(p.get("name")): _num(p.get("value")) for p in pairs or []
              if isinstance(p, dict) and _num(p.get("value")) is not None}
    out = {}
    for name, key in NHL_TEAM:
        if values.get(name) is not None:
            v = values[name]
            out[key] = v * 100.0 if key.endswith("_pct") and v <= 1.0 else v
    if standing:
        gp = _num(standing.get("games_played"))
        if gp:
            for key, field in (("gf", "goals_for"), ("ga", "goals_against")):
                if key not in out and _num(standing.get(field)) is not None:
                    out[key] = _num(standing.get(field)) / gp

    def on_team(row) -> bool:
        teams = ((row or {}).get("player") or {}).get("teams") or []
        current = [t for t in teams if isinstance(t, dict)]
        if not current:
            return False
        # The player's team this season: the entry with the latest `season`
        # (the spec's team carries one), else the last listed (§893).
        dated = [t for t in current if _num(t.get("season")) is not None]
        latest = max(dated, key=lambda t: _num(t.get("season"))) if dated else current[-1]
        return latest.get("id") == team_id

    picked = {}
    for cat in ("points", "goals", "assists"):
        rows = [r for r in leaders.get(cat) or [] if on_team(r)]
        best = _best(rows, lambda r: _num(r.get("value")))
        if best:
            picked[cat] = _person(best.get("player") or {}, _fmt(_num(best.get("value")), 0))
    return {"leaders": picked, "stats": out}


#: A goaltender's season figures as the provider names them (the leader
#: types of `player_stats/leaders`), each with the other spellings read.
GOALIE_STATS = {"gp": ("gamesplayed",), "gs": ("gamesstarted",), "w": ("wins",),
                "l": ("losses",), "otl": ("otlosses", "overtimelosses"),
                "gaa": ("goalsagainstaverage", "gaa"), "sv": ("savepct", "savepctg", "savepercentage"),
                "so": ("shutouts",)}


def goalie_line(player: dict, pairs: list) -> Optional[dict]:
    """One goaltender's row for the table from his `season_stats` pairs;
    None for one who has not played."""
    values = {_norm(p.get("name")): _num(p.get("value")) for p in pairs or []
              if isinstance(p, dict) and _num(p.get("value")) is not None}
    got = {k: next((values[n] for n in names if values.get(n) is not None), None)
           for k, names in GOALIE_STATS.items()}
    if not got["gp"]:
        return None
    sv = got["sv"]
    if sv is not None and sv > 1.0:
        sv = sv / 100.0
    record = "-".join(_fmt(got[k] or 0, 0) for k in ("w", "l", "otl")) if got["w"] is not None else ""
    return {"person": _person(player, "", "", pos="G"),
            "starts": got["gs"] if got["gs"] is not None else got["gp"],
            "cells": [_fmt(got["gp"], 0), record or "\u2014",
                      _fmt(got["gaa"], 2) if got["gaa"] is not None else "\u2014",
                      f"{sv:.3f}".lstrip("0") if sv is not None else "\u2014",
                      _fmt(got["so"], 0) if got["so"] is not None else "\u2014"]}


async def _nhl_goalies(client, league, team_id, season) -> list:
    import balldontlie_scores as bs

    players = await bs._pages(client, league, "players", "players",  # noqa: SLF001
                              {"team_ids[]": [team_id], "seasons[]": [season], "per_page": 100},
                              pages=1)
    goalies = [p for p in players if isinstance(p, dict) and p.get("id") is not None
               and str(p.get("position_code") or p.get("position") or "").upper().startswith("G")]
    lines = []
    for g in goalies[:NHL_GOALIES]:
        data = await client.get(league, "season", f"players/{g['id']}/season_stats",
                                {"season": season})
        line = goalie_line(g, (data or {}).get("data") or [])
        if line:
            lines.append(line)
    lines.sort(key=lambda x: -(x["starts"] or 0))
    return [{"person": x["person"], "cells": x["cells"]} for x in lines[:2]]


def nhl_game_lines(rows: list, team_id) -> dict:
    """One or more games' `box_scores` rows cut to `team_id`: {game id:
    {player id: line}} - a skater's goals and assists, a goalie's saves,
    shots against, goals against, minutes, decision and whether he started."""
    import balldontlie

    out: dict = {}
    for r in rows or []:
        if not isinstance(r, dict) or balldontlie.box_team_id(r) != team_id:
            continue
        player = r.get("player") or {}
        gid = (r.get("game") or {}).get("id") if isinstance(r.get("game"), dict) else r.get("game_id")
        if player.get("id") is None or gid is None:
            continue
        pos = str(r.get("position") or player.get("position_code") or "").upper()
        goalie = pos.startswith("G")
        kept = {k: player.get(k) for k in ("id", "first_name", "last_name", "full_name",
                                            "sweater_number", "position_code")}
        if kept.get("sweater_number") in (None, "") and r.get("sweater_number") not in (None, ""):
            kept["sweater_number"] = r.get("sweater_number")
        if not kept.get("position_code") and pos:
            kept["position_code"] = pos
        line = {"player": kept,
                "goalie": goalie, "g": _num(r.get("goals")) or 0.0,
                "a": _num(r.get("assists")) or 0.0,
                "p": _num(r.get("points")) if _num(r.get("points")) is not None
                else (_num(r.get("goals")) or 0.0) + (_num(r.get("assists")) or 0.0),
                # ESPN's sub-lines (§910): power-play goals, shots, plus-minus.
                "ppg": _num(r.get("power_play_goals")) or 0.0,
                "s": _num(r.get("shots_on_goal")) or 0.0,
                "pm": _num(r.get("plus_minus")) or 0.0}
        if goalie:
            line.update(saves=_num(r.get("saves")), sa=_num(r.get("shots_against")),
                        ga=_num(r.get("goals_against")),
                        toi=balldontlie._minutes(r.get("time_on_ice")),  # noqa: SLF001
                        decision=str(r.get("decision") or "").upper()[:2],
                        starter=bool(r.get("starter")))
        out.setdefault(gid, {})[player["id"]] = line
    return out


#: A skater's figures the leader rows print, from a box line or a
#: `season_stats` pair (§910). A box game kept before §910 has no "s".
SKATER_FIGURES = ("g", "a", "p", "ppg", "s", "pm")


def _whole(v) -> str:
    return _fmt(v or 0.0, 0)


def nhl_leader(cat: str, player: dict, v: dict) -> dict:
    """One hockey leader row as ESPN prints it (§910): the category's
    figure large, then points "8 G, 32 A", goals "7 PPG, 108 S", assists
    "17 PPA, 2 +/-". A figure the sums lack is left out, never a 0."""
    have = v.get("detail", True)
    if cat == "points":
        value, sub = v["p"], [f"{_whole(v['g'])} G", f"{_whole(v['a'])} A"]
    elif cat == "goals":
        value, sub = v["g"], ([f"{_whole(v['ppg'])} PPG", f"{_whole(v['s'])} S"] if have else [])
    else:
        value, sub = v["a"], []
        if v.get("ppa") is not None:
            sub.append(f"{_whole(v['ppa'])} PPA")
        if have:
            sub.append(f"{_whole(v['pm'])} +/-")
    return _person(player, _whole(value), ", ".join(sub))


#: A skater's `season_stats` pair names, normalised, each with the other
#: spellings read (the leader types' snake case normalises the same).
SKATER_STATS = {"gp": ("gamesplayed",), "g": ("goals",), "a": ("assists",), "p": ("points",),
                "ppg": ("powerplaygoals",), "ppp": ("powerplaypoints",),
                "s": ("shots", "shotsongoal"), "pm": ("plusminus",)}


def skater_season(pairs: list) -> dict:
    """A skater's `players/{id}/season_stats` pairs -> {gp, g, a, p, ppg,
    ppp, s, pm}, each None when not given."""
    values = {_norm(p.get("name")): _num(p.get("value")) for p in pairs or []
              if isinstance(p, dict) and _num(p.get("value")) is not None}
    return {k: next((values[n] for n in names if values.get(n) is not None), None)
            for k, names in SKATER_STATS.items()}


def nhl_official_leaders(box: dict, seasons: dict) -> dict:
    """The box score's leaders with each one's own season line laid over
    (§910): the provider's figures, power-play assists among them. Only
    for a player whose games played match the team's box scores - a
    player traded in carries another club's games in his line."""
    out = dict(box.get("leaders") or {})
    for cat, who in (box.get("leader_whos") or {}).items():
        line = seasons.get(who["id"]) or {}
        if line.get("gp") is None or line["gp"] != who["gp"]:
            continue
        if any(line.get(k) is None for k in ("g", "a", "p")):
            continue
        v = {k: line.get(k) for k in ("g", "a", "p", "ppg", "s", "pm")}
        v["detail"] = all(v[k] is not None for k in ("ppg", "s", "pm"))
        if line.get("ppp") is not None and line.get("ppg") is not None:
            v["ppa"] = line["ppp"] - line["ppg"]
        out[cat] = nhl_leader(cat, who["player"], v)
    return out


async def _nhl_leader_seasons(client, league, box: dict, season) -> dict:
    """Each box leader's own season line, one request a player (at most
    three, usually two: points and assists are often one man)."""
    out = {}
    for who in (box.get("leader_whos") or {}).values():
        if who["id"] in out:
            continue
        data = await client.get(league, "season", f"players/{who['id']}/season_stats",
                                {"season": season})
        out[who["id"]] = skater_season((data or {}).get("data") or [])
    return out


def _goalie_played(line: dict) -> bool:
    return bool(line.get("toi")) or bool(line.get("sa")) or bool(line.get("starter"))


def nhl_box_side(held: dict, finished: list) -> dict:
    """Hockey's leaders, goalie table and goalies' season figures from the
    summed box scores, or {} while any finished game is still unread
    (§893): a sum over part of a season is never printed as the season's."""
    games = (held or {}).get("games") or {}
    if not finished or any(g not in games for g in finished):
        return {}
    skaters: dict = {}
    keepers: dict = {}
    for gid in finished:
        lines = games.get(gid) or {}
        played = [pid for pid, line in lines.items() if line.get("goalie") and _goalie_played(line)]
        for pid, line in lines.items():
            if not line.get("goalie"):
                t = skaters.setdefault(pid, dict({k: 0.0 for k in SKATER_FIGURES},
                                                 player=line.get("player") or {}, gp=0,
                                                 detail=True))
                for k in SKATER_FIGURES:
                    t[k] += line.get(k) or 0.0
                t["detail"] = t["detail"] and "s" in line
                t["gp"] += 1
                continue
            if pid not in played:
                continue
            k = keepers.setdefault(pid, {"player": line.get("player") or {}, "gp": 0, "gs": 0,
                                         "w": 0, "l": 0, "otl": 0, "saves": 0.0, "sa": 0.0,
                                         "ga": 0.0, "toi": 0.0, "so": 0})
            k["gp"] += 1
            k["gs"] += 1 if line.get("starter") else 0
            decision = line.get("decision") or ""
            if decision.startswith("W"):
                k["w"] += 1
            elif decision.startswith("L"):
                k["l"] += 1
            elif decision.startswith("O"):
                k["otl"] += 1
            k["saves"] += line.get("saves") or 0.0
            k["sa"] += line.get("sa") or 0.0
            k["ga"] += line.get("ga") or 0.0
            k["toi"] += line.get("toi") or 0.0
            # A shutout: a win he played alone without a goal against.
            if decision.startswith("W") and not line.get("ga") and len(played) == 1:
                k["so"] += 1
    leaders, leader_whos = {}, {}
    rows = list(skaters.values())
    for cat, field in (("points", "p"), ("goals", "g"), ("assists", "a")):
        best = _best(rows, lambda r, f=field: r[f])
        if best:
            leaders[cat] = nhl_leader(cat, best["player"], best)
            if (best["player"] or {}).get("id") is not None:
                leader_whos[cat] = {"id": best["player"]["id"], "gp": best["gp"],
                                   "player": best["player"]}
    table, season = [], {}
    for k in keepers.values():
        sv = k["saves"] / k["sa"] if k["sa"] else None
        gaa = k["ga"] * 60.0 / k["toi"] if k["toi"] else None
        pid = (k["player"] or {}).get("id")
        season[str(pid)] = {"gp": k["gp"], "sv": sv}
        table.append({"starts": k["gs"] or k["gp"],
                      "person": _person(k["player"], "", "", pos="G"),
                      "cells": [_fmt(k["gp"], 0), f"{k['w']}-{k['l']}-{k['otl']}",
                                _fmt(gaa, 2) if gaa is not None else "\u2014",
                                f"{sv:.3f}".lstrip("0") if sv is not None else "\u2014",
                                _fmt(k["so"], 0)]})
    table.sort(key=lambda x: -(x["starts"] or 0))
    return {"leaders": leaders, "leader_whos": leader_whos,
            "goalies": [{"person": x["person"], "cells": x["cells"]} for x in table[:2]],
            "goalie_season": season}


async def _nhl_box(client, league, team_id, season) -> tuple:
    """Read the team's finished regular-season games not yet summed, at
    most `NHL_BOX_REQUESTS` requests; returns (the side's box figures once
    all are in, whether all are in)."""
    import balldontlie_scores as bs
    import live_facts

    held = NHL_BOX.get((league.key, team_id))
    if not held or held.get("season") != season:
        held = NHL_BOX[(league.key, team_id)] = {"season": season, "games": {}}
    games = await bs.team_schedule(client, league, team_id)
    finished = [g.get("id") for g in games if isinstance(g, dict) and g.get("id") is not None
                and not g.get("postseason") and bs.status_of(g) == live_facts.FINAL
                and (g.get("season") in (None, season))]
    # A game kept before §910 lacks the sub-line figures: read again after
    # every unread one, and the side stays partial (asked hourly) till done.
    stale = [g for g in finished if g in held["games"] and _stale_box(held["games"][g])]
    new = [g for g in finished if g not in held["games"]] + stale
    for n in range(NHL_BOX_REQUESTS):
        chunk = new[n * NHL_GAMES_PER_REQUEST:(n + 1) * NHL_GAMES_PER_REQUEST]
        if not chunk:
            break
        rows = await bs._pages(client, league, "box", "box_scores",  # noqa: SLF001
                               {"game_ids[]": chunk, "team_ids[]": [team_id], "per_page": 100},
                               pages=2)
        lines = nhl_game_lines(rows, team_id)
        for gid in chunk:
            held["games"][gid] = lines.get(gid) or {}
    return nhl_box_side(held, finished), all(g in held["games"] and not _stale_box(held["games"][g])
                                             for g in finished)


def _stale_box(lines: dict) -> bool:
    return any(not line.get("goalie") and "s" not in line for line in (lines or {}).values())


def nhl_starters(rows: list) -> dict:
    """`box_scores` rows -> {game id: {team id: player}}, the starting
    goalies only."""
    import balldontlie

    out: dict = {}
    for r in rows or []:
        if not isinstance(r, dict) or not r.get("starter"):
            continue
        if not str(r.get("position") or (r.get("player") or {}).get("position_code") or "").upper().startswith("G"):
            continue
        gid = (r.get("game") or {}).get("id") if isinstance(r.get("game"), dict) else r.get("game_id")
        team = balldontlie.box_team_id(r)
        if gid is None or team is None or not isinstance(r.get("player"), dict):
            continue
        out.setdefault(gid, {})[team] = r["player"]
    return out


async def _read_goalie_starters(client, league, game_ids: list, now: float) -> None:
    """One box read for the card's games under way or over still missing a
    starting goalie (§893). Never raises past the caller's guard."""
    import balldontlie_scores as bs

    rows = await bs._pages(client, league, "box", "box_scores",  # noqa: SLF001
                           {"game_ids[]": game_ids, "per_page": 100}, pages=3)
    found = nhl_starters(rows)
    for gid in game_ids:
        held = NHL_STARTERS.get(gid) or {}
        NHL_STARTERS[gid] = {"at": now, "found": {**(held.get("found") or {}), **found.get(gid, {})}}
        _keep("goalies", gid, NHL_STARTERS[gid], now)


def goalie_person(player: dict, season: dict) -> dict:
    """A starting goalie as the page draws him: his season save percentage
    large, his games played under it, from his team's box sums. One the
    sums do not have is his name alone."""
    line = (season or {}).get(str(player.get("id"))) or {}
    sv = line.get("sv")
    value = f"{sv:.3f}".lstrip("0") if sv is not None else "\u2014"
    sub = f"{line['gp']} GP" if line.get("gp") else ""
    return _person(player, value, sub, pos="G")


def _avg(value) -> str:
    """A batting average as it is printed: .312, never 0.312."""
    v = _num(value)
    if v is None:
        return ""
    text = f"{v:.3f}"
    return text[1:] if text.startswith("0") else text


def _innings(value) -> float:
    """141.2 innings is 141 and two thirds."""
    v = _num(value) or 0.0
    whole = int(v)
    return whole + round((v - whole) * 10) / 3.0


def mlb_side(rows: list, team: Optional[dict], standing: Optional[dict]) -> dict:
    """Baseball (§866): `season_stats` for the team's players and
    `teams/season_stats`. Batting average needs about 3.1 plate
    appearances a team game (2.7 at-bats stand in for them) and ERA an
    inning a team game, as the leagues' own leader boards do; early in a
    season, when nobody qualifies, half the most anybody has stands in."""
    rows = [r for r in regular_only(rows) if isinstance(r.get("player"), dict)]
    n = lambda r, k: _num(r.get(k))  # noqa: E731
    gp = _num((team or {}).get("gp")) or max((n(r, "batting_gp") or 0 for r in rows), default=0)
    staff = {}
    for r in rows:
        if (n(r, "pitching_gp") or 0) > 0 and r["player"].get("id") is not None:
            staff[r["player"]["id"]] = {"w": int(n(r, "pitching_w") or 0),
                                        "l": int(n(r, "pitching_l") or 0),
                                        "era": n(r, "pitching_era"),
                                        "ip": n(r, "pitching_ip")}

    def qualified(field, need):
        pool = [r for r in rows if (n(r, field) or 0) > 0]
        most = max((n(r, field) for r in pool), default=0)
        floor = need if any(n(r, field) >= need for r in pool) else most / 2.0
        return [r for r in pool if n(r, field) >= floor]

    def person(r, value, sub):
        p = r["player"]
        return _person(p, value, sub, number=p.get("jersey"), pos=p.get("position"))

    leaders = {}
    hitters = qualified("batting_ab", 2.7 * gp) if gp else []
    best = _best(hitters, lambda r: n(r, "batting_avg"))
    if best:
        leaders["avg"] = person(best, _avg(best.get("batting_avg")),
                                f"{_fmt(n(best, 'batting_h') or 0, 0)} H, {_fmt(n(best, 'batting_ab') or 0, 0)} AB")
    best = _best(rows, lambda r: n(r, "batting_hr"))
    if best:
        leaders["hr"] = person(best, _fmt(n(best, "batting_hr"), 0),
                               f"{_avg(best.get('batting_avg'))} AVG, {_fmt(n(best, 'batting_rbi') or 0, 0)} RBI")
    pitchers = [r for r in rows if _innings(r.get("pitching_ip")) > 0]
    most = max((_innings(r.get("pitching_ip")) for r in pitchers), default=0)
    floor = gp if gp and any(_innings(r.get("pitching_ip")) >= gp for r in pitchers) else most / 2.0
    pitchers = [r for r in pitchers if _innings(r.get("pitching_ip")) >= floor
                and n(r, "pitching_era") is not None]
    if pitchers:
        best = min(pitchers, key=lambda r: n(r, "pitching_era"))
        leaders["era"] = person(best, _fmt(n(best, "pitching_era"), 2),
                                f"{int(n(best, 'pitching_w') or 0)}-{int(n(best, 'pitching_l') or 0)}, "
                                f"{_fmt(n(best, 'pitching_ip'), 1)} IP")
    best = _best(rows, lambda r: n(r, "batting_rbi"))
    if best:
        leaders["rbi"] = person(best, _fmt(n(best, "batting_rbi"), 0),
                                f"{_fmt(n(best, 'batting_hr') or 0, 0)} HR, {_avg(best.get('batting_avg'))} AVG")
    out = {}
    if standing:
        games = (_num(standing.get("wins")) or 0) + (_num(standing.get("losses")) or 0)
        for key, field in (("runs", "runs_scored"), ("runs_against", "runs_allowed")):
            if games and _num(standing.get(field)) is not None:
                out[key] = _num(standing.get(field)) / games
    if team:
        for key, field in (("avg", "batting_avg"), ("hr", "batting_hr"), ("ops", "batting_ops"),
                           ("era", "pitching_era"), ("whip", "pitching_whip")):
            if _num(team.get(field)) is not None:
                out[key] = _num(team.get(field))
    return {"leaders": leaders, "stats": out, "staff": staff}


def probable_pitchers(rows: list) -> dict:
    """`lineups` rows -> {game id: {team id: player}}, the starters only."""
    out: dict = {}
    for r in rows:
        if not isinstance(r, dict) or not r.get("is_probable_pitcher"):
            continue
        team = (r.get("team") or {}).get("id") or ((r.get("player") or {}).get("team") or {}).get("id")
        if r.get("game_id") is None or team is None or not isinstance(r.get("player"), dict):
            continue
        out.setdefault(r["game_id"], {})[team] = r["player"]
    return out


def pitcher_person(player: dict, staff: dict) -> dict:
    """A starter as the page draws him: his ERA large, his record under it,
    from his team's season rows. A pitcher the rows do not have (a first
    start) is his name alone."""
    line = (staff or {}).get(player.get("id")) or {}
    era = _fmt(line.get("era"), 2) if line.get("era") is not None else ""
    record = f"{line['w']}-{line['l']}" if line else ""
    sub = f"{record} record" if record else ""
    return _person(player, era or "\u2014", sub, number=player.get("jersey"), pos="SP")


async def _read_pitchers(client, league, game_ids: list, now: float) -> None:
    """One lineups read for the card's games still missing a starter
    (§866). Never raises past the caller's guard."""
    import balldontlie_scores as bs

    rows = await bs._pages(client, league, "season", "lineups",  # noqa: SLF001
                           {"game_ids[]": game_ids, "per_page": 100}, pages=5)
    found = probable_pitchers(rows)
    for gid in game_ids:
        held = PITCHERS.get(gid) or {}
        PITCHERS[gid] = {"at": now, "found": {**(held.get("found") or {}), **found.get(gid, {})}}
        _keep("pitchers", gid, PITCHERS[gid], now)


# --------------------------------------------------------------------------
# Asking BALLDONTLIE, on the sweep's clock
# --------------------------------------------------------------------------
#: The most recent finished matches a soccer side's leaders are summed over
#: (a league season is 38). Both sides' player rows come back, about thirty
#: a match, so the pages asked for are counted from the matches: a cap
#: smaller than that undercounts a scorer with nothing to say so.
SOCCER_MATCHES = 40
SOCCER_ROWS_PER_MATCH = 32


def soccer_pages(matches: int) -> int:
    return -(-matches * SOCCER_ROWS_PER_MATCH // 100) + 1


async def _read_team(client, league, team_id, standings: dict) -> dict:
    import balldontlie
    import balldontlie_scores as bs
    import live_facts

    kind = kind_of(league.key)
    season = balldontlie.season_for(league)
    lists = league.lists
    if kind == "nba":
        players = await bs._pages(client, league, "players", "players/active",  # noqa: SLF001
                                  {"team_ids[]": [team_id], "per_page": 100}, pages=2)
        ids = [p.get("id") for p in players if p.get("id") is not None][:100]
        averages = []
        if ids:
            data = await client.get(league, "season", "season_averages/general",
                                    {"season": season, "season_type": "regular",
                                     "type": "base", "player_ids[]": ids, "per_page": 100})
            averages = [r for r in (data or {}).get("data") or [] if isinstance(r, dict)]
        data = await client.get(league, "season", "team_season_averages/general",
                                {"season": season, "season_type": "regular",
                                 "type": "base", "team_ids[]": [team_id]})
        team = next((r for r in (data or {}).get("data") or [] if isinstance(r, dict)), None)
        return nba_side(players, averages, team)
    if kind == "basketball":
        players = await bs._pages(client, league, "season", "player_season_stats",  # noqa: SLF001
                                  {"season": season, "team_ids[]": [team_id], "per_page": 100},
                                  pages=2)
        data = await client.get(league, "season", "team_season_stats",
                                {"season": season, "team_ids[]": [team_id]})
        rows = [r for r in (data or {}).get("data") or [] if isinstance(r, dict)]
        team = max(rows, key=lambda r: _num(r.get("games_played")) or 0, default=None)
        return basketball_side(players, team)
    if kind in ("nfl", "ncaaf"):
        if kind == "nfl":
            players = await bs._pages(client, league, "season", "season_stats",  # noqa: SLF001
                                      {"season": season, "team_id": team_id,
                                       "season_types[]": [2], "per_page": 100}, pages=2)
            data = await client.get(league, "season", "team_season_stats",
                                    {"season": season, "team_ids[]": [team_id],
                                     "season_types[]": [2]})
        else:
            players = await bs._pages(client, league, "season", "player_season_stats",  # noqa: SLF001
                                      {"season": season, "team_ids[]": [team_id], "per_page": 100},
                                      pages=2)
            data = await client.get(league, "season", "team_season_stats",
                                    {"season": season, "team_ids[]": [team_id]})
        team = next((r for r in (data or {}).get("data") or [] if isinstance(r, dict)), None)
        side = football_side(players, team, standings.get(team_id))
        if kind == "nfl":
            try:
                leaders, complete = await _nfl_defense(client, league, team_id, season)
                side["leaders"].update(leaders)
                # Games still unread: asked again after `RETRY_SECONDS`, not
                # the six hours a whole side waits.
                side["partial"] = not complete
            except balldontlie.RateLimited:
                raise
            except Exception as exc:  # noqa: BLE001 - the defence is two rows, never the page
                log.info("matchup: nfl %s defence not read: %s", team_id, exc)
        return side
    if kind == "soccer":
        shape = bs.SHAPES[league.key]
        params = {f"team_ids{lists}": [team_id], "per_page": 100}
        params.update(bs._season_param(shape, season))  # noqa: SLF001
        matches = await bs._pages(client, league, "games", shape.path, params)  # noqa: SLF001
        done = [m.get("id") for m in matches if isinstance(m, dict) and m.get("id") is not None
                and bs.status_of(m) == live_facts.FINAL][-SOCCER_MATCHES:]
        player_rows, team_rows = [], []
        if done:
            player_rows = await bs._pages(client, league, "season", "player_match_stats",  # noqa: SLF001
                                          {f"match_ids{lists}": done, "per_page": 100},
                                          pages=soccer_pages(len(done)))
            team_rows = await bs._pages(client, league, "season", "team_match_stats",  # noqa: SLF001
                                        {f"match_ids{lists}": done, "per_page": 100}, pages=1)
        data = await client.get(league, "players", "rosters", {"team_id": team_id, "season": season})
        roster = [r for r in (data or {}).get("data") or [] if isinstance(r, dict)]
        return soccer_side(team_id, matches, player_rows, roster, team_rows)
    if kind == "nhl":
        data = await client.get(league, "season", f"teams/{team_id}/season_stats",
                                {"season": season})
        leaders = await _nhl_leaders(client, league, season)
        side = nhl_side(team_id, (data or {}).get("data") or [], standings.get(team_id), leaders)
        box = {}
        try:
            box, complete = await _nhl_box(client, league, team_id, season)
            # Games still unread: asked again after `RETRY_SECONDS`. A read
            # that failed waits the six hours a side does, never hourly.
            side["partial"] = not complete
        except balldontlie.RateLimited:
            raise
        except Exception as exc:  # noqa: BLE001 - the box sums are sections, never the page
            log.info("matchup: nhl %s box scores not read: %s", team_id, exc)
        if box:
            # The box score's own fields win over the guessed names (§893),
            # and each leader's own season line over the sums (§910).
            leaders = box["leaders"]
            if box.get("leader_whos"):
                try:
                    seasons = await _nhl_leader_seasons(client, league, box, season)
                    leaders = nhl_official_leaders(box, seasons)
                except balldontlie.RateLimited:
                    raise
                except Exception as exc:  # noqa: BLE001 - the sums stand without it
                    log.info("matchup: nhl %s leaders' season lines not read: %s", team_id, exc)
            side["leaders"] = {**side["leaders"], **leaders}
            side["goalie_season"] = box["goalie_season"]
            if box["goalies"]:
                side["goalies"] = box["goalies"]
                return side
        try:
            side["goalies"] = await _nhl_goalies(client, league, team_id, season)
        except balldontlie.RateLimited:
            raise
        except Exception as exc:  # noqa: BLE001 - the table is a section, never the page
            log.info("matchup: nhl %s goalies not read: %s", team_id, exc)
        return side
    if kind == "mlb":
        rows = await bs._pages(client, league, "season", "season_stats",  # noqa: SLF001
                               {"season": season, "team_id": team_id,
                                "season_type": "regular", "per_page": 100}, pages=2)
        data = await client.get(league, "season", "teams/season_stats",
                                {"season": season, "team_id": team_id,
                                 "season_type": "regular"})
        team = next((r for r in (data or {}).get("data") or [] if isinstance(r, dict)
                     and not r.get("postseason")), None)
        return mlb_side(rows, team, standings.get(team_id))
    return {}


async def _nhl_leaders(client, league, season) -> dict:
    held = NHL_LEADERS.get(league.key)
    if held and time.time() - held[0] < TEAM_SECONDS:
        return held[1]
    found = {}
    for cat in ("points", "goals", "assists"):
        data = await client.get(league, "season", "player_stats/leaders",
                                {"season": season, "type": cat})
        found[cat] = [r for r in (data or {}).get("data") or [] if isinstance(r, dict)]
    NHL_LEADERS[league.key] = (time.time(), found)
    return found


async def refresh(client, league, games: list, spare=None, reserve: int = 0,
                  now: Optional[float] = None, read: bool = True) -> int:
    """Read the teams of `games` (`(home, away[, game id, scheduled,
    final])`, the teams as dicts) whose
    figures are older than `TEAM_SECONDS`. Remembers which teams each game
    is, for `for_game`. Returns how many teams were read. Stops before a
    team the minute cannot hold (`spare() <= reserve + REQUESTS`), and
    never raises past a `RateLimited` (the sweep's own stop)."""
    import balldontlie
    import balldontlie_scores as bs

    now = time.time() if now is None else now
    kind = kind_of(league.key)
    if not enabled() or not kind:
        return 0
    wanted, starters, finals, goalie_games = [], [], [], []
    for game in games:
        home, away = game[0], game[1]
        game_id = game[2] if len(game) > 2 else None
        scheduled = bool(game[3]) if len(game) > 3 else False
        final = bool(game[4]) if len(game) > 4 else False
        starts = game[5] if len(game) > 5 else None
        hn, an = bs.team_said(home), bs.team_said(away)
        if not (hn and an) or home.get("id") is None or away.get("id") is None:
            continue
        held_games = GAMES.setdefault(_key(hn, an), {})
        held_games[(league.key, game_id)] = {
            "league": league.key, "home_id": home["id"], "away_id": away["id"],
            "game_id": game_id, "starts": starts, "final": final, "at": now,
            # The row's own short names (§874): NBA's catalogue is never
            # held, so a page waiting for its read still says "DEN".
            "home_abbr": _row_abbr(home), "away_abbr": _row_abbr(away)}
        _keep_game(league.key, game_id, held_games[(league.key, game_id)], hn, an, now)
        for old in [k for k, g in held_games.items() if now - g["at"] > MAX_AGE]:
            held_games.pop(old, None)
        if kind == "nhl" and not scheduled and game_id is not None:
            held = NHL_STARTERS.get(game_id) or {}
            if len(held.get("found") or {}) < 2 and now - held.get("at", 0.0) >= PITCHERS_SECONDS:
                goalie_games.append(game_id)
        if kind == "mlb" and scheduled and game_id is not None:
            held = PITCHERS.get(game_id) or {}
            if len(held.get("found") or {}) < 2 and now - held.get("at", 0.0) >= PITCHERS_SECONDS:
                starters.append(game_id)
        # A final's teams are read too, after every game still to come
        # (§875): "read before it started" (§866) held only while the
        # server had been up since then - after a redeploy every final's
        # page stayed empty.
        for team in (home, away):
            held = TEAMS_HELD.get((league.key, team["id"]))
            gap = (TEAM_SECONDS if held and held.get("side") and not held["side"].get("partial")
                   else RETRY_SECONDS)
            if held and now - held["at"] < gap:
                continue
            (finals if final else wanted).append(team["id"])
    wanted = list(dict.fromkeys(wanted + finals))
    if not read:
        # Which teams each game is, and nothing asked (§872).
        return 0
    if starters and (spare is None or spare() > reserve + 5):
        try:
            await _read_pitchers(client, league, starters[:PITCHER_GAMES], now)
        except balldontlie.RateLimited:
            return 0
        except Exception as exc:  # noqa: BLE001 - a starter is a line, never the sweep
            log.info("matchup: %s starting pitchers not read: %s", league.key, exc)
    if goalie_games and (spare is None or spare() > reserve + 5):
        try:
            await _read_goalie_starters(client, league, goalie_games[:NHL_STARTER_GAMES], now)
        except balldontlie.RateLimited:
            return 0
        except Exception as exc:  # noqa: BLE001 - a starter is a line, never the sweep
            log.info("matchup: %s starting goalies not read: %s", league.key, exc)
    if not wanted:
        return 0
    if spare is not None and spare() <= reserve + REQUESTS.get(kind, 3) + 1:
        log.info("matchup: %s not read: the minute is kept for listeners", league.key)
        return 0
    try:
        standings = await bs.league_standings(client, league)
    except Exception as exc:  # noqa: BLE001 - records are a line, never the page
        log.info("matchup: %s standings not read: %s", league.key, exc)
        standings = {}
    table = bs.STANDINGS.get(league.key)
    if table and table[0] > _STANDINGS_KEPT.get(league.key, 0.0):
        _STANDINGS_KEPT[league.key] = table[0]
        _keep("standings", league.key, table[1], table[0])
    read = 0
    for team_id in wanted[:MAX_TEAMS_PER_SWEEP]:
        if spare is not None and spare() <= reserve + REQUESTS.get(kind, 3):
            log.info("matchup: stopped before %s %s: the minute is kept for listeners",
                     league.key, team_id)
            break
        try:
            side = await _read_team(client, league, team_id, standings)
        except balldontlie.RateLimited:
            break
        except Exception as exc:  # noqa: BLE001 - a page's figures never cost the sweep
            log.warning("matchup: %s team %s not read: %s", league.key, team_id, exc)
            FAILURES[league.key] = f"{type(exc).__name__}: {exc}"
            side = {}
        else:
            FAILURES.pop(league.key, None)
        TEAMS_HELD[(league.key, team_id)] = {"at": now, "side": side}
        _keep("team", (league.key, team_id), TEAMS_HELD[(league.key, team_id)], now)
        held = NFL_DEFENSE.get((league.key, team_id))
        if held:
            _keep("nfl", (league.key, team_id), held, now)
        held = NHL_BOX.get((league.key, team_id))
        if held:
            _keep("nhl", (league.key, team_id), held, now)
        read += 1
    return read


# --------------------------------------------------------------------------
# The page, from memory
# --------------------------------------------------------------------------
#: Per kind: the sections the page draws, each a list of (side key, label,
#: how a figure is written).
LEADERS = {
    "nba": ("Season leaders", "Avg. per game",
            (("pts", "Points"), ("reb", "Rebounds"), ("ast", "Assists"))),
    "basketball": ("Season leaders", "Avg. per game",
                   (("pts", "Points"), ("reb", "Rebounds"), ("ast", "Assists"))),
    "nfl": ("Season leaders", "Season totals",
            (("pass", "Passing yards"), ("rush", "Rushing yards"), ("rec", "Receiving yards"),
             ("sacks", "Sacks"), ("tackles", "Tackles"))),
    "ncaaf": ("Season leaders", "Season totals",
              (("pass", "Passing yards"), ("rush", "Rushing yards"), ("rec", "Receiving yards"),
               ("sacks", "Sacks"), ("tackles", "Tackles"))),
    "nhl": ("Scoring leaders", "Season totals",
            (("points", "Points"), ("goals", "Goals"), ("assists", "Assists"))),
    "mlb": ("Season leaders", "This season",
            (("avg", "Batting average"), ("hr", "Home runs"), ("era", "ERA"), ("rbi", "RBI"))),
}
GOALIE_COLUMNS = ("GP", "W-L-OT", "GAA", "SV%", "SO")
RANKED_SECTIONS = {"soccer": (("goals", "Top scorers", "Goals"), ("assists", "Most assists", "Assists"))}
#: (key, label, places, kind): "split" shares one bar between the sides,
#: "pct" fills each side's own bar to its percentage.
TEAM = {
    "nba": (("pts", "Points", 1, "split"), ("opp_pts", "Points against", 1, "split"),
            ("fg_pct", "Field goal %", 1, "pct"), ("reb", "Rebounds", 1, "split"),
            ("ast", "Assists", 1, "split"), ("blk", "Blocks", 1, "split"),
            ("stl", "Steals", 1, "split")),
    "basketball": (("pts", "Points", 1, "split"), ("fg_pct", "Field goal %", 1, "pct"),
                   ("reb", "Rebounds", 1, "split"), ("ast", "Assists", 1, "split"),
                   ("blk", "Blocks", 1, "split"), ("stl", "Steals", 1, "split")),
    "nfl": (("pts", "Points per game", 1, "split"), ("opp_pts", "Points against", 1, "split"),
            ("yds", "Yards per game", 1, "split"), ("pass_yds", "Passing yards", 1, "split"),
            ("rush_yds", "Rushing yards", 1, "split")),
    "soccer": (("gf", "Average goals", 2, "split"), ("ga", "Average goals conceded", 2, "split"),
               ("gd", "Average goal differential", 1, "diff"), ("poss", "Possession", 0, "pct"),
               ("save_pct", "Save percentage", 0, "pct"), ("clean", "Clean sheets", 0, "split")),
    "nhl": (("gf", "Goals for per game", 2, "split"), ("ga", "Goals against per game", 2, "split"),
            ("shots", "Shots per game", 1, "split"), ("shots_against", "Shots against per game", 1, "split"),
            ("pp_pct", "Power play %", 1, "pct"), ("pk_pct", "Penalty kill %", 1, "pct"),
            ("fo_pct", "Faceoff win %", 1, "pct")),
}
TEAM["ncaaf"] = TEAM["nfl"]
TEAM["mlb"] = (("runs", "Runs per game", 2, "split"), ("runs_against", "Runs allowed per game", 2, "split"),
               ("avg", "Batting average", 3, "avg"), ("hr", "Home runs", 0, "split"),
               ("ops", "OPS", 3, "avg"), ("era", "ERA", 2, "split"), ("whip", "WHIP", 2, "split"))


def _shown(value: float, places: int, kind: str) -> str:
    if kind == "avg":
        return _avg(value)
    text = _fmt(value, places)
    if kind == "pct":
        return text + "%"
    if kind == "diff" and value > 0:
        return "+" + text
    return text


def sections(kind: str, home: dict, away: dict, starters: Optional[dict] = None,
             goalies: Optional[dict] = None) -> list:
    """The page's sections from two held sides. A row with neither side's
    figure is left out; a side without one shows a blank, never a 0.
    `starters` is baseball's {"home": player, "away": player} (§866);
    `goalies` is hockey's starting goalies in the same shape (§893)."""
    out = []
    if starters and (starters.get("home") or starters.get("away")):
        row = {"label": "Probable",
               "home": pitcher_person(starters["home"], home.get("staff")) if starters.get("home") else None,
               "away": pitcher_person(starters["away"], away.get("staff")) if starters.get("away") else None}
        out.append({"kind": "leaders", "title": "Starting pitchers", "unit": "ERA \u00b7 record",
                    "rows": [row]})
    if goalies and (goalies.get("home") or goalies.get("away")):
        row = {"label": "Starter",
               "home": goalie_person(goalies["home"], home.get("goalie_season")) if goalies.get("home") else None,
               "away": goalie_person(goalies["away"], away.get("goalie_season")) if goalies.get("away") else None}
        out.append({"kind": "leaders", "title": "Starting goalies", "unit": "SV% \u00b7 games played",
                    "rows": [row]})
    if kind in LEADERS:
        title, unit, cats = LEADERS[kind]
        rows = [{"label": label, "home": (home.get("leaders") or {}).get(cat),
                 "away": (away.get("leaders") or {}).get(cat)} for cat, label in cats]
        rows = [r for r in rows if r["home"] or r["away"]]
        if rows:
            out.append({"kind": "leaders", "title": title, "unit": unit, "rows": rows})
    # Hockey's goaltenders (§871): a table, each side's two with the most
    # starts, away first as the page reads.
    if home.get("goalies") or away.get("goalies"):
        out.append({"kind": "table", "title": "Goaltenders", "columns": list(GOALIE_COLUMNS),
                    "rows": [dict(line, side=side) for side, held in (("away", away), ("home", home))
                             for line in held.get("goalies") or []]})
    for cat, title, unit in RANKED_SECTIONS.get(kind, ()):
        h = (home.get("ranked") or {}).get(cat) or []
        a = (away.get("ranked") or {}).get(cat) or []
        if h or a:
            out.append({"kind": "ranked", "title": title, "unit": unit, "home": h, "away": a})
    rows = []
    for key, label, places, how in TEAM.get(kind, ()):
        hv, av = (home.get("stats") or {}).get(key), (away.get("stats") or {}).get(key)
        if hv is None and av is None:
            continue
        row = {"label": label, "kind": "pct" if how == "pct" else "split",
               "home": _shown(hv, places, how) if hv is not None else "",
               "away": _shown(av, places, how) if av is not None else ""}
        if how == "pct":
            row["home_fill"] = round(max(0.0, min(100.0, hv)), 1) if hv is not None else 0
            row["away_fill"] = round(max(0.0, min(100.0, av)), 1) if av is not None else 0
        else:
            # A differential can be negative: its bar is shared from where
            # the two stand above the lower of them.
            h0, a0 = hv or 0.0, av or 0.0
            if how == "diff":
                base = min(h0, a0, 0.0)
                h0, a0 = h0 - base + 0.1, a0 - base + 0.1
            total = h0 + a0
            row["home_share"] = round(100.0 * h0 / total, 1) if total > 0 else 50.0
        rows.append(row)
    if rows:
        out.append({"kind": "bars", "title": "Team stats", "rows": rows})
    return out


def _starters(game: dict) -> Optional[dict]:
    found = (PITCHERS.get(game.get("game_id")) or {}).get("found") or {}
    if not found:
        return None
    return {"home": found.get(game["home_id"]), "away": found.get(game["away_id"])}


def _goalie_starters(game: dict) -> Optional[dict]:
    found = (NHL_STARTERS.get(game.get("game_id")) or {}).get("found") or {}
    if not found:
        return None
    return {"home": found.get(game["home_id"]), "away": found.get(game["away_id"])}


def _this_game(held: dict, now: float) -> Optional[dict]:
    """Of a pairing's games, the one a card means: one not yet over before
    any final, the nearest to now first; else the latest final."""
    games = list((held or {}).values())
    if not games:
        return None
    open_ = [g for g in games if not g.get("final")]
    if open_:
        return min(open_, key=lambda g: abs((g.get("starts") or now) - now))
    return max(games, key=lambda g: g.get("starts") or g["at"])


def for_game(home: str, away: str, now: Optional[float] = None) -> dict:
    """The held matchup for a card's game: league, each side's record, and
    the page's sections. {} when the sweep has not seen the game. Memory
    only: nothing here asks a provider."""
    import balldontlie_scores as bs

    now = time.time() if now is None else now
    game = _this_game(GAMES.get(_key(home, away)), now)
    if not game:
        return {}
    league = game["league"]
    standings = (bs.STANDINGS.get(league) or (0.0, {}))[1] or {}
    sides, newest = {}, 0.0
    for side, tid in (("home", game["home_id"]), ("away", game["away_id"])):
        held = TEAMS_HELD.get((league, tid)) or {}
        fresh = held.get("side") if held and now - held["at"] <= MAX_AGE else None
        sides[side] = dict(fresh or {}, record=record_of(league, standings.get(tid)))
        if fresh:
            newest = max(newest, held["at"])
    return {"league": league, "kind": kind_of(league),
            "home_record": sides["home"]["record"], "away_record": sides["away"]["record"],
            "home_abbr": bs.team_abbreviation(home, league) or game.get("home_abbr") or "",
            "away_abbr": bs.team_abbreviation(away, league) or game.get("away_abbr") or "",
            "sections": sections(kind_of(league), sides["home"], sides["away"],
                                 _starters(game) if kind_of(league) == "mlb" else None,
                                 _goalie_starters(game) if kind_of(league) == "nhl" else None),
            "as_of": round(newest, 1) if newest else None, "source": "BALLDONTLIE"}
