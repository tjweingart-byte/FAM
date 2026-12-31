"""The scoreboard, from BALLDONTLIE, for every league it covers (§277).

This is FAM's only sports provider (§277, §280, at the owner's direction):
the game a question is about, its state and score, both teams' records and
places in the standings, their last and next games, a Formula 1 weekend, a UFC
card - and the myFAM sweep that puts today's games on tiles with a live score
(`Signals`). Player figures and injury reports are `balldontlie.PlayerReports`
(§275); both share one account's client (`balldontlie.shared_client`).

The rules are the scoreboard's (§88, §259):

* **The status is the provider's, mapped at the boundary.** Every BALLDONTLIE
  game carries `status_state`, a normalised lifecycle (`scheduled`,
  `in_progress`, `final`, `postponed` ...) that maps onto FAM's closed
  vocabulary; anything else is `unknown`, and `unknown` says nothing.
* **A stuck feed is not believed** - "live" long past a game's length, or
  "not started" hours after its start, reads as `unknown` (`believable`).
* **The game is the provider's own row**, found from the teams the question
  names in the league's own catalogue; no row in the window is no game, never
  the nearest one.
* **The sentences are the scoreboard's shape**, word for word, because
  ScoreGuard reads them: "X lead Y 21 to 14.", "X beat Y 24 to 17.",
  "X and Y are level at 1 goals each."

Written from BALLDONTLIE's OpenAPI specs (see `balldontlie.py`); **never run
against the live API from this repository**.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

import balldontlie
import live_facts
import live_route
import named_slots
from balldontlie import LEAGUES, League, RateLimited, TierRefused
from config import settings
from live_facts import Entity, LiveFacts, LiveSource

log = logging.getLogger(__name__)

NAME = "BALLDONTLIE scores"


# --------------------------------------------------------------------------
# How each league's games are shaped
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Shape:
    #: `games` or `matches`.
    path: str
    #: Query parameter names: the dates, the teams and the season.
    dates: str = "dates[]"
    teams: str = "team_ids[]"
    seasons: str = "seasons[]"
    #: Whether `seasons` takes a list or one value.
    season_list: bool = True
    #: What a score is called aloud.
    unit: str = "points"
    #: How long one game can plausibly run, start to finish, in hours.
    max_live_hours: float = 4.5
    #: How the period is said: quarter, half, inning, period or ''.
    period: str = "quarter"


_SOCCER = Shape("matches", dates="dates", teams="team_ids", seasons="season",
                season_list=False, unit="goals", max_live_hours=3.0, period="")

SHAPES = {
    "nba": Shape("games"),
    "wnba": Shape("games"),
    "ncaab": Shape("games", period="half"),
    "ncaaw": Shape("games"),
    # Quarters, like college football (12.14.26, the owner over a live
    # Bills-Packers card with no clock: "can we add quarter and time to
    # the NFL tiles?"): blank, a live NFL card had nothing under its score.
    "nfl": Shape("games", max_live_hours=5.0),
    "ncaaf": Shape("games", max_live_hours=5.0),
    "mlb": Shape("games", unit="runs", max_live_hours=6.0, period="inning"),
    "cbb": Shape("games", unit="runs", max_live_hours=6.0, period="inning"),
    "nhl": Shape("games", dates="dates", seasons="seasons", unit="goals",
                 period="period"),
    "epl": _SOCCER, "laliga": _SOCCER, "seriea": _SOCCER,
    "bundesliga": _SOCCER, "ligue1": _SOCCER, "ucl": _SOCCER, "mls": _SOCCER,
    "fifa": Shape("matches", dates="", teams="team_ids[]", seasons="seasons[]",
                  unit="goals", max_live_hours=3.5, period=""),
}

#: Leagues with a race weekend or a fight card rather than games.
EVENT_LEAGUES = ("f1", "mma")

#: How long a game may still say "not started" after its start (§259).
STUCK_SCHEDULED_HOURS = 4.0

#: The game the question means is in this window around now, in UTC days.
WINDOW_DAYS = (-1, 0, 1)

_STATE = {
    "scheduled": live_facts.SCHEDULED,
    "in_progress": live_facts.IN_PROGRESS,
    "final": live_facts.FINAL,
}
#: States that are not a game being played or finished, said as what they are.
_OFF = {"postponed": "postponed", "canceled": "cancelled",
        "cancelled": "cancelled", "suspended": "suspended",
        "abandoned": "abandoned", "delayed": "delayed"}


# --------------------------------------------------------------------------
# Reading a row
# --------------------------------------------------------------------------
def raw_state(row: dict) -> str:
    state = (row or {}).get("status_state")
    if isinstance(state, dict):
        state = state.get("state") or state.get("name") or state.get("value")
    return str(state or "").strip().lower()


def status_of(row: dict) -> str:
    """The game's status in FAM's closed vocabulary - only from the
    provider's own normalised state; anything else is `unknown`."""
    return _STATE.get(raw_state(row), live_facts.UNKNOWN)


def start_of(row: dict) -> Optional[datetime]:
    """When it starts, as an aware UTC datetime, or None when unreadable.
    A date with no time is not a start time."""
    for key in ("datetime", "start_time_utc", "date"):
        text = str((row or {}).get(key) or "").strip()
        if not text or "T" not in text:
            continue
        try:
            when = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            continue
        return when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    return None


def believable(status: str, row: dict, shape: Shape,
               now: Optional[datetime] = None) -> str:
    """A stuck scoreboard reads as `unknown` (§259)."""
    now = now or datetime.now(timezone.utc)
    start = start_of(row)
    if start is None:
        return status
    if status == live_facts.IN_PROGRESS and now - start > timedelta(hours=shape.max_live_hours):
        return live_facts.UNKNOWN
    if status == live_facts.SCHEDULED and now - start > timedelta(hours=STUCK_SCHEDULED_HOURS):
        return live_facts.UNKNOWN
    return status


def sides(row: dict, teams: Optional[dict] = None) -> tuple:
    """`(home, away)` team dicts, whatever the league calls them. Soccer
    rows carry ids only, so their names come from the league's catalogue."""
    row = row or {}
    home = row.get("home_team")
    away = row.get("visitor_team") or row.get("away_team")
    if not isinstance(home, dict) and row.get("home_team_id") is not None:
        home = (teams or {}).get(row["home_team_id"], {"id": row["home_team_id"]})
    if not isinstance(away, dict) and row.get("away_team_id") is not None:
        away = (teams or {}).get(row["away_team_id"], {"id": row["away_team_id"]})
    return (home if isinstance(home, dict) else {}), (away if isinstance(away, dict) else {})


def team_said(team: dict) -> str:
    for key in ("full_name", "display_name", "name"):
        value = str((team or {}).get(key) or "").strip()
        if value:
            return value
    return ""


def game_tags(league: League, home: str, away: str) -> tuple:
    """A game card's tags: the words of its two sides and its league, read
    against the tree within the sports field (§187) and within the league
    BALLDONTLIE says it is (§895). "Alabama State Hornets" also holds the
    Charlotte Hornets' nickname; a men's college basketball game is never
    filed under the NBA for it."""
    import story_sources
    import topics

    tags = story_sources._in_field(  # noqa: SLF001
        story_sources._tags(f"{home} {away} {league.label}", "sports"),  # noqa: SLF001
        "sports")
    try:
        node = topics.league_node((league.label,) + tuple(league.words))
    except Exception:  # noqa: BLE001 - a tag is ranking sugar, never the card
        log.exception("could not place the %s league in the tree", league.key)
        return tags
    return topics.within_league(tags, node)


def team_abbreviation(name: str, league: str) -> str:
    """A side's short name as the provider's own catalogue gives it ("DAL"),
    for the score card's "DAL vs SEA" (12.8.26 packet, after Google's). ""
    when the catalogue is not held or has none. Memory only."""
    import followable_teams

    key = followable_teams.key_of(name)
    if not key or not league:
        return ""
    for team in ((TEAMS.get(league) or (0.0, {}))[1] or {}).values():
        if followable_teams.key_of(team_said(team)) != key:
            continue
        for field in ("abbreviation", "abbr", "short_name"):
            value = str((team or {}).get(field) or "").strip()
            if value and len(value) <= 5:
                return value.upper()
        return ""
    return ""


def score_of(row: dict) -> tuple:
    row = row or {}
    pairs = (("home_team_score", "visitor_team_score"),
             ("home_score", "away_score"))
    for h, a in pairs:
        if row.get(h) is not None and row.get(a) is not None:
            return _int(row[h]), _int(row[a])
    home = (row.get("home_team_data") or {}).get("runs")
    away = (row.get("away_team_data") or {}).get("runs")
    if home is not None and away is not None:
        return _int(home), _int(away)
    return None, None


def _int(value) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _provider_detail(row: dict) -> str:
    """Where the game stands in the provider's own words: its detail field."""
    detail = str(row.get("period_detail") or row.get("status_detail")
                 or "").strip()
    if detail and not re.fullmatch(r"(?i)(in progress|live|in_progress)", detail):
        return detail
    return ""


def _status_said(row: dict) -> str:
    """A `status` that names a part of the game, read only when the row
    gives no period ("2nd Quarter", "Halftime", "End of 3rd") - never one
    that is only a state word or a start time."""
    # The NFL's game row has no period or clock of its own (its published
    # spec: `status`, `status_state` and the quarters' points; the clock is
    # only in play-by-play), so its `status` is where the quarter is said.
    status = str(row.get("status") or "").strip()
    if status and len(status) <= 28 and re.search(
            r"(?i)\b(qtr|quarter|half|halftime|period|\d?OT|overtime|inning|end of|Q[1-4])\b",
            status):
        return status
    return ""


def _period(row: dict) -> Optional[int]:
    """The part of the game under way, as the provider numbers it."""
    return _int(row.get("period"))


#: How many parts a game has before overtime, where the count is the rule.
_REGULATION = {"quarter": 4, "half": 2}


def _overtime(period: int, shape: Shape) -> int:
    """Which overtime a period is (1, 2 ...), else 0: a quarter past the
    fourth or a half past the second is overtime, never a "5th Quarter"."""
    regulation = _REGULATION.get(shape.period)
    return period - regulation if regulation and period > regulation else 0


#: A clock field or status that says the game is at half time (§952):
#: BALLDONTLIE's NBA row at the break is `period` 2, `time` "Half", status
#: "Halftime" - read as a clock it became "the 2nd quarter, Half left", and an
#: episode put the half-time score "halfway through the second half".
_HALFTIME = re.compile(r"(?i)^\s*(?:half|half-?time|half time|ht)\s*$")
#: A clock that has run out, or a status naming the end of a part: the part
#: is over and the next has not started.
_RAN_OUT = re.compile(r"^\s*(?:0?0?:00(?:\.0+)?|0?0\.0+|0|end)\s*$", re.I)
_END_OF = re.compile(r"(?i)\bend of\b")


def _clock_field(row: dict) -> str:
    return str(row.get("time_remaining") or row.get("time")
               or row.get("display_clock") or "").strip()


def at_break(row: dict) -> str:
    """"halftime" or "end" when the provider's own fields say the game is
    between parts, else "" (§952). Halftime from the clock field or the
    status; the end of a part from a run-out clock, an intermission flag or a
    status saying "End of"."""
    row = row or {}
    clock = _clock_field(row)
    status = str(row.get("status") or "").strip()
    detail = _provider_detail(row)
    if (_HALFTIME.match(clock) or _HALFTIME.match(status)
            or _HALFTIME.match(detail)):
        return "halftime"
    if (row.get("in_intermission") or _RAN_OUT.match(clock)
            or (len(status) <= 28 and _END_OF.search(status))
            or _END_OF.search(detail)):
        return "end"
    return ""


def game_time(row: dict, shape: Shape) -> str:
    """The moment of the game a score belongs to, as a phrase that follows
    "the score" (§952): "at halftime", "at the end of the 3rd quarter", "with
    5:21 left in the 2nd quarter", "in the 7th inning"; a provider's own
    words where no part can be read in them ("at ..."). "" when the
    provider does not say -
    the writer then names no period, as ScoreGuard requires.

    Only the provider's fields, and only a real time is a clock: a word in
    the clock field ("Half", "Final") is never said as time left."""
    row = row or {}
    brk = at_break(row)
    if brk == "halftime":
        return "at halftime"
    detail = _provider_detail(row)
    if detail:
        return _time_in_words(detail, brk)
    period = _period(row)
    if not (period and shape.period):
        status = _status_said(row)
        return _time_in_words(status, brk) if status else ""
    said = f"the {_ordinal(period)} {shape.period}"
    extra = _overtime(period, shape)
    if extra:
        said = "overtime" if extra == 1 else f"the {_ordinal(extra)} overtime"
    if row.get("in_intermission") and shape.period == "period":
        return f"in the intermission after {said}"
    if brk == "end":
        return f"at the end of {said}"
    clock = _CLOCK.search(_clock_field(row))
    if clock and shape.period != "inning":
        return f"with {clock.group()} left in {said}"
    return f"in {said}"


_PART_UNITS = {"qtr": "quarter", "quarter": "quarter", "half": "half",
               "period": "period", "per": "period", "inning": "inning",
               "inn": "inning"}


def _time_in_words(text: str, brk: str) -> str:
    """A provider's own words for where a game stands ("14:58 - 1st Half",
    "End of 2nd Period", "Q3 0:12", "8:41 - 2nd Quarter") as `game_time`'s
    phrase; its words as given ("at ...") when no part can be read."""
    part = ""
    m = re.search(r"(?i)\b(\d+)(?:st|nd|rd|th)\s+(qtr|quarter|half|period|per|inning|inn)\b",
                  text)
    q = re.search(r"\bQ([1-4])\b", text)
    if m:
        part = f"the {_ordinal(int(m.group(1)))} {_PART_UNITS[m.group(2).lower()]}"
    elif q:
        part = f"the {_ordinal(int(q.group(1)))} quarter"
    elif re.search(r"(?i)\b(?:OT|overtime)\b", text):
        part = "overtime"
    if not part:
        return f"at {text}"
    if brk == "end":
        return f"at the end of {part}"
    clock = _CLOCK.search(text)
    if clock and "inning" not in part:
        return f"with {clock.group()} left in {part}"
    return f"in {part}"


def where_shown(row: dict, shape: Shape) -> str:
    """Where a game under way stands, as a card prints it: one form for
    every league (the owner, 12.3.26: "The time in the Lakers game should be
    displayed the same way as it is in the cal game ... Just say 2nd
    quarter"). The provider's own detail when it gives one ("14:58 - 1st
    Half"), else the same shape built from its period and clock: "5:21 - 2nd
    Quarter", "2nd Quarter". `game_time` is the spoken sentence's."""
    row = row or {}
    detail = _provider_detail(row)
    if detail:
        return detail
    if at_break(row) == "halftime":
        return "Halftime"
    period = _period(row)
    if not (period and shape.period):
        return _status_said(row)
    said = f"{_ordinal(period)} {shape.period.capitalize()}"
    extra = _overtime(period, shape)
    if extra:
        said = "OT" if extra == 1 else f"{extra}OT"
    if at_break(row) == "end":
        return f"End of {said}"
    # Only the clock itself: a provider's "Q2 5:21" would say the quarter
    # twice, and a word in the field ("Half", "Final") is not a time.
    clock = re.search(r"\d{1,2}:\d{2}(?:\.\d)?|\d{1,2}\.\d", str(
        row.get("time_remaining") or row.get("time")
        or row.get("display_clock") or ""))
    return f"{clock.group()} - {said}" if clock and shape.period != "inning" else said


def game_facts(league: League, row: dict, status: str,
               teams: Optional[dict] = None) -> list:
    """One game as the scoreboard's sentences (the shapes ScoreGuard reads)."""
    shape = SHAPES[league.key]
    home_t, away_t = sides(row, teams)
    home = team_said(home_t) or "the home side"
    away = team_said(away_t) or "the away side"
    hs, as_ = score_of(row)
    said: list = []
    if hs is not None and as_ is not None and status in (
            live_facts.IN_PROGRESS, live_facts.FINAL):
        first, second, lead, trail = home, away, hs, as_
        if as_ > hs:
            first, second, lead, trail = away, home, as_, hs
        if lead == trail:
            said.append(f"{home} and {away} are level at {lead} {shape.unit} each.")
        elif status == live_facts.FINAL:
            said.append(f"{first} beat {second} {lead} to {trail}.")
        else:
            said.append(f"{first} lead {second} {lead} to {trail}.")
    if status == live_facts.IN_PROGRESS:
        # The score and the moment it belongs to, in one sentence (§952):
        # never a score here and a clock there for the writer to pair up.
        when = game_time(row, shape)
        if when and hs is not None and as_ is not None:
            said.append(f"The score of {max(hs, as_)} to {min(hs, as_)} is the "
                        f"score {when}, which is where the game stands now.")
        elif when:
            said.append(f"The game stands {when}.")
    elif status == live_facts.SCHEDULED:
        when = _when(start_of(row))
        said.append(f"{home} and {away} have not started yet."
                    + (f" It starts {when}." if when else ""))
    elif status == live_facts.UNKNOWN:
        off = _OFF.get(raw_state(row))
        if off:
            said.append(f"The {league.label} lists the game between {home} "
                        f"and {away} as {off}, so there is no result to give.")
        else:
            said.append(f"The scoreboard does not say whether {home} and "
                        f"{away} have started, are playing or have finished, "
                        "so there is no score or period to give.")
    return said


#: What a game's parts are called aloud, per league (§880) - "quarters" for
#: an NBA game, never "periods". Separate from `Shape.period`, which is how a
#: live clock is read (the NFL's is blank there, but it plays quarters).
TERMS = {
    "nba": "quarters", "wnba": "quarters", "ncaaw": "quarters",
    "nfl": "quarters", "ncaaf": "quarters",
    "ncaab": "halves",
    "nhl": "periods",
    "mlb": "innings", "cbb": "innings",
    "epl": "halves", "laliga": "halves", "seriea": "halves",
    "bundesliga": "halves", "ligue1": "halves", "ucl": "halves",
    "mls": "halves", "fifa": "halves",
}

_SINGULAR = {"quarters": "quarter", "halves": "half", "periods": "period",
             "innings": "inning"}

#: The term line's own shape: `score_guard` reads the league's word back
#: from it, so the two never disagree.
TERM_LINE = "{label} games are played in {term}; call them {term}, never anything else."

_WORDS = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth",
          6: "sixth", 7: "seventh", 8: "eighth", 9: "ninth"}


def period_points(row: dict, status: str = "") -> list:
    """`[(suffix, home, away, overtime), ...]`: each finished part's own
    points, from the provider's per-part fields - `home_q1`..`home_q4`,
    `home_ot1`..; the visitor's as `visitor_` (or `away_`). BALLDONTLIE's NBA
    rows carry them (its docs, read 12.12); another league's, where present,
    are read the same way, and a league without them gives nothing - never a
    guess (§880).

    Only parts with both sides' figures, and only up to the first gap. Under
    way, the part the live clock is in (`period`) and any after it are left
    out: the provider's running figure for it is not the end of anything."""
    row = row or {}
    away_prefix = "visitor" if any(str(k).startswith("visitor_") for k in row) else "away"
    current = _int(row.get("period")) if status == live_facts.IN_PROGRESS else None
    if status == live_facts.IN_PROGRESS and not current:
        return []           # under way, and where it is is not known
    out = []
    keys = [(f"q{n}", n, False) for n in range(1, 5)] + \
           [(f"ot{n}", 4 + n, True) for n in range(1, 10)]
    for suffix, order, overtime in keys:
        home = _int(row.get(f"home_{suffix}"))
        away = _int(row.get(f"{away_prefix}_{suffix}"))
        if home is None or away is None:
            break
        if current is not None and order >= current:
            break
        out.append((suffix, home, away, overtime))
    return out


def flow_facts(league: League, row: dict, status: str,
               teams: Optional[dict] = None) -> list:
    """How a game under way or finished went, by the scoreboard (§880): the
    score at the end of each finished part, who was ahead at each, and the
    league's word for its parts. Built in code from the provider's figures,
    never from an article, so the writer's account of who led when has
    something settled to agree with - the Warriors-Nuggets episode said
    Denver "had led for much of the night ... through three periods" of a
    game Golden State led at the end of every quarter.

    Each break is its own sentence, starting "At the end of", which
    `score_guard.is_line` reads as a line: it vouches for the pair it states,
    and its period names are never taken for where a game stands now."""
    said: list = []
    term = TERMS.get(league.key, "")
    if term:
        line = TERM_LINE.format(label=league.label, term=term)
        said.append(line[:1].upper() + line[1:])
    if status not in (live_facts.IN_PROGRESS, live_facts.FINAL):
        return said
    parts = period_points(row, status)
    if not parts:
        return said
    home_t, away_t = sides(row, teams)
    home = team_said(home_t) or "the home side"
    away = team_said(away_t) or "the away side"
    unit = SHAPES[league.key].unit if league.key in SHAPES else "points"
    one = _SINGULAR.get(term, "quarter")
    h = a = 0
    leaders = []
    for suffix, hp, ap, overtime in parts:
        h, a = h + hp, a + ap
        if overtime:
            n = int(suffix[2:])
            when = "overtime" if n == 1 else f"the {_WORDS.get(n, _ordinal(n))} overtime"
        else:
            n = int(suffix[1:])
            when = f"the {_WORDS.get(n, _ordinal(n))} {one}"
        if h == a:
            said.append(f"At the end of {when}, {home} and {away} were level "
                        f"at {h} {unit} each.")
            leaders.append("")
        else:
            first, second, lead, trail = (home, away, h, a) if h > a else (away, home, a, h)
            said.append(f"At the end of {when}, {first} led {second} {lead} to {trail}.")
            leaders.append(first)
    if len(leaders) >= 2 and all(leaders) and len(set(leaders)) == 1:
        side = leaders[0]
        other = away if side == home else home
        so_far = " so far" if status == live_facts.IN_PROGRESS else ""
        said.append(f"At the end of every {one}{so_far}, {side} were ahead; "
                    f"{other} did not lead at the end of any.")
    said.append(f"The scoreboard gives the score only at the end of each {one}: "
                "who led inside one is not known from it.")
    return said


def live_line(league: League, row: dict, teams: Optional[dict] = None) -> tuple:
    """`(status, line)` for a tile, in the tiles' one format: "Live ·
    Chiefs 21–14 Bills · 5:21 - 3rd Quarter", "Final · ...", "Starts 20:15 UTC".
    Unknown gives no line. The start is held in UTC because one line is kept
    for everybody and read back (`score_card`); nobody is ever shown it that
    way - `shown_line` puts it on their clock on the way out."""
    shape = SHAPES[league.key]
    status = believable(status_of(row), row, shape)
    home_t, away_t = sides(row, teams)
    home, away = team_said(home_t), team_said(away_t)
    if status == live_facts.UNKNOWN or not (home and away):
        return live_facts.UNKNOWN, ""
    if status == live_facts.SCHEDULED:
        start = start_of(row)
        return status, (f"Starts {start:%H:%M} UTC" if start else "Today")
    hs, as_ = score_of(row)
    score = f"{home} {hs}–{as_} {away}" if hs is not None and as_ is not None \
        else f"{home} v {away}"
    if status == live_facts.FINAL:
        return status, f"Final · {score}"
    where = where_shown(row, shape)
    return status, "Live · " + score + (f" · {where}" if where else "")


_STARTS = re.compile(r"Starts (\d{2}:\d{2}) UTC")


def start_at(starts_utc: str, now: float) -> Optional[float]:
    """A held "HH:MM" UTC as a time: today's, or tomorrow's when today's
    has passed by more than a few hours (an evening game in the Americas
    starts after UTC midnight)."""
    found = re.fullmatch(r"(\d{2}):(\d{2})", str(starts_utc or ""))
    if not found:
        return None
    day = datetime.fromtimestamp(now, tz=timezone.utc).replace(
        hour=int(found.group(1)), minute=int(found.group(2)), second=0, microsecond=0)
    at = day.timestamp()
    return at + 86400 if at < now - 6 * 3600 else at


def shown_line(line: str, now: Optional[float] = None,
               at: Optional[float] = None) -> str:
    """A held `live_line` as a listener reads it (§1027, the owner 12.31: "I
    never want to see anything displayed in UTC"): "Starts 8:00 PM" on the
    clock in force, the weekday before it when that is not today there. `at`
    is the game's own start where the caller holds it. Any other line comes
    back as it is."""
    import listener_clock

    start = _STARTS.fullmatch(str(line or "").strip())
    if not start:
        return line
    now = time.time() if now is None else now
    at = start_at(start.group(1), now) if at is None else at
    when = datetime.fromtimestamp(at, tz=timezone.utc)
    zone = listener_clock.zone()
    today = when.astimezone(zone).date() == datetime.fromtimestamp(now, tz=zone).date()
    return "Starts " + ("" if today else listener_clock.say(when, "%a") + " ") \
        + listener_clock.clock(when)


def score_card(line: str, title: str = "") -> dict:
    """A score strip's card, read back off `live_line` - the one format that
    function writes (§720, the owner 11.29: "Can we display live scores?",
    with Google's score cards). `{state, home, away, home_score,
    away_score, detail, starts_utc}`; {} for anything it did not write.
    A scheduled line names no teams, so they come from a "Home vs Away"
    title when the tile has one (`Signals._signal`'s subject), else stay
    "" and the card shows the title. Never a figure the line does not hold."""
    line = str(line or "").strip()
    home, sep, away = str(title or "").partition(" vs ")
    names = (home.strip(), away.strip()) if sep else ("", "")
    card = {"home": names[0], "away": names[1], "home_score": None,
            "away_score": None, "detail": "", "clock": "", "starts_utc": ""}
    start = _STARTS.fullmatch(line)
    if start or line == "Today":
        return dict(card, state="scheduled", starts_utc=start.group(1) if start else "")
    head, _, rest = line.partition(" \u00b7 ")
    state = {"Live": "live", "Final": "final"}.get(head)
    if not state or not rest:
        return {}
    shown, _, detail = rest.partition(" \u00b7 ")
    scored = re.fullmatch(r"(.+?) (\d+)\u2013(\d+) (.+)", shown)
    if scored:
        card.update(home=scored.group(1), away=scored.group(4),
                    home_score=int(scored.group(2)), away_score=int(scored.group(3)))
    else:
        bare = re.fullmatch(r"(.+?) v (.+)", shown)
        if not bare:
            return {}
        card.update(home=bare.group(1), away=bare.group(2))
    detail = detail if state == "live" else ""
    return dict(card, state=state, detail=detail, clock=short_clock(detail))


_CLOCK = re.compile(r"\d{1,2}:\d{2}(?:\.\d)?|\d{1,2}\.\d")
_PART = {"quarter": "Q", "qtr": "Q", "half": "H", "period": "P", "per": "P"}


def short_clock(detail: str) -> str:
    """Where a live game stands, short enough for a card's one line (§913,
    the owner 12.14.26, building option 4 of six thinner game cards: "when
    the game is live it should replace the start Time with just 'Q2:
    10:53'"). The part of the game first, then its clock: "5:21 - 2nd
    Quarter" -> "Q2 5:21", "14:58 - 1st Half" -> "H1 14:58", "End of 2nd
    Period" -> "End P2", "Halftime" -> "Half". Overtime, innings and a
    provider's own short form ("Q3 0:12") pass through as they are. Read off
    `detail`, never a second source; `detail` stays for installed clients."""
    clock, words = "", []
    for part in re.split(r"\s+[-\u2013\u2014\u00b7]\s+", str(detail or "").strip()):
        part = part.strip()
        if not part:
            continue
        if _CLOCK.fullmatch(part):
            clock = part
        else:
            words.append(part)
    where = " ".join(words)
    end = where.lower().startswith("end of ")
    if end:
        where = where[7:].strip()
    ordinal = re.fullmatch(r"(\d+)(?:st|nd|rd|th)\s+(\w+)", where, re.I)
    if ordinal and ordinal.group(2).lower() in _PART:
        where = _PART[ordinal.group(2).lower()] + ordinal.group(1)
    elif ordinal and ordinal.group(2).lower() == "inning":
        where = ordinal.group(1) + where[len(ordinal.group(1)):].split()[0] + " Inn"
    elif where.lower() in ("halftime", "half time", "half-time"):
        where = "Half"
    head = ("End " if end and where else "") + where
    return " ".join(bit for bit in (head, clock) if bit)


def _when(at: Optional[datetime]) -> str:
    """On the listener's clock ([listener-clock]), never the server's."""
    if at is None:
        return ""
    import listener_clock

    return listener_clock.say(at, "on %A %d %B at %H:%M %Z")


def _season_param(shape: Shape, season: int) -> dict:
    return {shape.seasons: [season] if shape.season_list else season}


# --------------------------------------------------------------------------
# Standings and schedules, read once and shared
# --------------------------------------------------------------------------
#: league -> (fetched at, {team id: team row}). A catalogue changes once a year.
TEAMS: dict = {}
TEAMS_SECONDS = 86400.0
#: league -> (fetched at, {team id: standings row})
STANDINGS: dict = {}
STANDINGS_SECONDS = 3 * 3600.0
#: (league, team id) -> (fetched at, rows)
SCHEDULES: dict = {}
SCHEDULE_SECONDS = 1800.0
#: league -> {UTC date: (fetched at, rows)}: the sweep's cards (`Signals`),
#: read by the lookup before it spends a request of its own.
CARDS: dict = {}
#: league -> {UTC date: (fetched at, rows)}: **the week to come** (§853,
#: the owner 12.10: "it should show every teams next game within the
#: week"), `CARDS`' shape. Read inside a sweep already running, at most
#: once every `WEEK_SECONDS` a league, never by a page
#: (`rule:sweep-on-demand`); Explore's sport filter reads it for the games
#: past tomorrow. Kept apart from `CARDS`, whose days say what `Signals.due`
#: still has to read.
WEEK: dict = {}
#: When each league's week was last asked for, read or not.
WEEK_AT: dict = {}
WEEK_SECONDS = 86400.0
#: After a read that failed, how long before the week is asked for again.
WEEK_RETRY_SECONDS = 3600.0
#: How many days ahead of today the week reaches.
WEEK_DAYS = 7
#: Pages of a week read before stopping: a college-basketball week runs
#: to several hundred games.
WEEK_PAGES = 10
#: How old a swept card may be and still answer a lookup (§281): a row is
#: stamped with the sweep's time, and the freshness check withholds a score
#: older than `live_facts.MAX_AGE_SECONDS["sports"]`, so a card older than
#: that less a margin for the episode's own seconds is asked again instead.
CARD_REUSE_SECONDS = live_facts.MAX_AGE_SECONDS["sports"] - 20.0
#: How long one lookup's window is reused (§281): `resolve` reads it and
#: `fetch` reads it again a second later - one request, not two.
WINDOW_REUSE_SECONDS = 15.0
#: Pages of a schedule or a tournament read before stopping (§281): a
#: baseball team's season and a World Cup run past one page of a hundred.
PAGES = 3


#: Pages of a league's team catalogue read (§746): four hundred teams.
TEAM_PAGES = 4


async def _pages(client, league: League, kind: str, path: str,
                 params: dict, pages: int = PAGES) -> list:
    """Every row, following `next_cursor` up to `PAGES` (§281)."""
    rows: list = []
    cursor = None
    for _ in range(pages):
        asked = dict(params, cursor=cursor) if cursor else dict(params)
        data = await client.get(league, kind, path, asked)
        rows += [r for r in (data or {}).get("data") or [] if isinstance(r, dict)]
        cursor = ((data or {}).get("meta") or {}).get("next_cursor")
        if not cursor:
            break
    return rows


async def league_week(client, league: League, clock: Optional[float] = None,
                      season_rows: Optional[list] = None) -> None:
    """The league's games from tomorrow to `WEEK_DAYS` days out, into
    `WEEK` (§853). One read a league a day (`WEEK_SECONDS`), whatever it
    said; a read that raised is tried again after `WEEK_RETRY_SECONDS` and
    keeps what was held. Tomorrow is asked again here on purpose: the
    provider files a game under its own (US) date and the card under its UTC
    start, so tomorrow evening's game is the day after's in `WEEK` and in
    nobody's `CARDS` yet (§739). A tournament with no date filter is cut
    from the season rows its sweep already read (`season_rows`), at no
    request."""
    clock = time.time() if clock is None else clock
    last = WEEK_AT.get(league.key)
    if last is not None and clock - last < WEEK_SECONDS:
        return
    shape = SHAPES[league.key]
    today = datetime.fromtimestamp(clock, tz=timezone.utc).date()
    days = [(today + timedelta(days=n)).isoformat() for n in range(1, WEEK_DAYS + 1)]
    WEEK_AT[league.key] = clock
    try:
        if shape.dates:
            rows = await _pages(client, league, "games", shape.path,
                                {"per_page": 100, shape.dates: days}, pages=WEEK_PAGES)
        else:
            rows = list(season_rows or ())
    except Exception:
        WEEK_AT[league.key] = clock - WEEK_SECONDS + WEEK_RETRY_SECONDS
        raise
    kept: dict = {}
    last_day = (today + timedelta(days=WEEK_DAYS + 1)).isoformat()
    for row in rows:
        day = _day_of(row)
        if today.isoformat() < day <= last_day:
            kept.setdefault(day, (clock, []))[1].append(row)
    WEEK[league.key] = kept


async def league_teams(client, league: League) -> dict:
    store = TEAMS
    held = store.get(league.key)
    if held and time.time() - held[0] < TEAMS_SECONDS:
        return held[1]
    params: dict = {"per_page": 100}
    if SHAPES.get(league.key) is _SOCCER:
        params["season"] = balldontlie.season_for(league)
    # Every page (§746): college basketball has some 360 teams.
    rows = {r.get("id"): r for r in await _pages(client, league, "teams", "teams",
                                                 params, pages=TEAM_PAGES)
            if isinstance(r, dict) and r.get("id") is not None}
    store[league.key] = (time.time(), rows)
    return rows


#: `{league key: (read at, [(rank, team name as said)])}`: the latest AP
#: poll (§769), read at most once every `RANKINGS_SECONDS`; a failed read
#: is remembered as long, so a league without the endpoint costs one
#: request a day.
RANKINGS: dict = {}
RANKINGS_SECONDS = 86400.0
#: Pages of a season's polls read: every week of two polls of twenty-five.
RANKING_PAGES = 10


def _poll_rows(rows: list) -> list:
    """`[(rank, name)]` for the newest week of the AP poll in `rows`, 1 to
    25 in order. The AP's when a row names its poll, any poll's when none
    does; a row without a rank or a team is skipped. [] when nothing reads
    as a poll - never a guessed order."""
    def poll(row):
        return str(row.get("poll") or row.get("poll_name") or row.get("type") or "").lower()

    named = [r for r in rows if poll(r)]
    ap = [r for r in named if re.search(r"\bap\b|associated press", poll(r))]
    pool = ap or ([] if named else rows)
    if named and not ap:
        # Another poll only (the playoff committee's, the coaches'): the
        # first one named, whole.
        first = poll(named[0])
        pool = [r for r in named if poll(r) == first]

    def when(row):
        return (_int(row.get("season")) or 0, 1 if row.get("postseason") else 0,
                _int(row.get("week")) or 0)

    if not pool:
        return []
    newest = max(when(r) for r in pool)
    out: dict = {}
    for row in pool:
        if when(row) != newest:
            continue
        rank = _int(row.get("rank"))
        team = row.get("team")
        name = team_said(team) if isinstance(team, dict) else str(team or "").strip()
        if rank and 1 <= rank <= 25 and name:
            out.setdefault(rank, name)
    return sorted(out.items())


async def league_rankings(client, league: League) -> list:
    """The league's latest AP poll (§769), `[(rank, name)]`. Held a day,
    whatever the read said."""
    held = RANKINGS.get(league.key)
    if held and time.time() - held[0] < RANKINGS_SECONDS:
        return held[1]
    kept = held[1] if held else []
    RANKINGS[league.key] = (time.time(), kept)
    rows = await _pages(client, league, "rankings", "rankings",
                        {"per_page": 100, "season": balldontlie.season_for(league)},
                        pages=RANKING_PAGES)
    found = _poll_rows(rows)
    if found:
        RANKINGS[league.key] = (time.time(), found)
    return found or kept


def top25(key: str) -> list:
    """The held poll for a league, `[(rank, name)]`; [] when none was read.
    Memory only."""
    return list((RANKINGS.get(key) or (0.0, []))[1])


async def league_standings(client, league: League) -> dict:
    held = STANDINGS.get(league.key)
    if held and time.time() - held[0] < STANDINGS_SECONDS:
        return held[1]
    season = balldontlie.season_for(league)
    if league.key == "fifa":
        path, params = "group_standings", {"seasons[]": [season]}
    elif league.key == "ncaaf":
        # Its table needs a conference id the teams do not carry.
        return {}
    else:
        path, params = "standings", {"season": season}
    data = await client.get(league, "standings", path, params)
    rows = {}
    for row in (data or {}).get("data") or []:
        team = (row or {}).get("team") or {}
        if isinstance(team, dict) and team.get("id") is not None:
            rows[team["id"]] = row
    STANDINGS[league.key] = (time.time(), rows)
    return rows


async def team_schedule(client, league: League, team_id,
                        max_age: float = SCHEDULE_SECONDS) -> list:
    """A team's season, every page (§281). `max_age` is how old a held copy
    may be: a game's state read off it must be as fresh as a score is."""
    key = (league.key, team_id)
    held = SCHEDULES.get(key)
    if held and time.time() - held[0] < min(max_age, SCHEDULE_SECONDS):
        return held[1]
    shape = SHAPES[league.key]
    params = {shape.teams: [team_id], "per_page": 100}
    params.update(_season_param(shape, balldontlie.season_for(league)))
    rows = await _pages(client, league, "games", shape.path, params)
    rows.sort(key=lambda r: start_of(r) or datetime.max.replace(tzinfo=timezone.utc))
    SCHEDULES[key] = (time.time(), rows)
    return rows


#: (league, game id) -> (fetched at, rows, read final): a game's per-player
#: rows (§857).
BOXES: dict = {}
#: A game under way is read again after this; a finished one keeps its box.
LIVE_BOX_SECONDS = 60.0
FINAL_BOX_SECONDS = 6 * 3600.0
#: Players named per side from a game under way.
LIVE_BOX_PLAYERS = 5


async def game_box(client, league: League, game_id, final: bool) -> list:
    """A game's per-player rows, every page (§857). Empty for a league with
    no box score here (`balldontlie.BOX_PATHS`) or a plan that cannot read
    one - never an error a game's other facts pay for."""
    path = balldontlie.BOX_PATHS.get(league.key)
    if not path or game_id is None:
        return []
    key = (league.key, game_id)
    held = BOXES.get(key)
    # A box read while the game was on is never a finished game's: a final
    # read takes only a box that was itself read final.
    if held and (held[2] or not final) and time.time() - held[0] < (
            FINAL_BOX_SECONDS if final else LIVE_BOX_SECONDS):
        return held[1]
    params = {f"game_ids{league.lists}": [game_id], "per_page": 100}
    try:
        rows = await _pages(client, league, "box", path, params, pages=2)
    except TierRefused:
        return []
    now = time.time()
    # Kept no longer than a finished game's box is useful: the map is a
    # process global, and every game ever read would otherwise stay in it.
    for old in [k for k, held in BOXES.items() if now - held[0] > FINAL_BOX_SECONDS]:
        BOXES.pop(old, None)
    BOXES[key] = (now, rows, bool(final))
    return rows


def box_facts(league: League, rows: list, teams: list, live: bool,
              count: int = LIVE_BOX_PLAYERS) -> list:
    """Each side's busiest players in this game, as the box score has them.

    Said for a game under way or finished, beside its score: who is
    carrying it, and - because the busiest are named whatever they scored -
    who has been quiet. Never a season figure: those are the player report's."""
    said: list = []
    for team in teams:
        tid = team.get("id")
        name = team_said(team)
        mine = [r for r in rows if balldontlie.box_team_id(r) == tid]
        lines = [balldontlie.box_line(league, r, live)
                 for r in balldontlie.key_rows(league, mine, count)]
        lines = [line for line in lines if line]
        if not lines:
            continue
        said.append(f"For the {name}, from the box score"
                    + (" of this game so far:" if live else " of this game:"))
        said += lines
    return said


def meeting_facts(league: League, home: dict, away: dict, rows: list,
                  skip_id=None, teams: Optional[dict] = None) -> list:
    """This season's earlier games between the two, off one's schedule (§857)."""
    hid, aid = home.get("id"), away.get("id")
    if hid is None or aid is None:
        return []
    said = []
    for row in rows:
        if row.get("id") == skip_id or status_of(row) != live_facts.FINAL:
            continue
        h, a = sides(row, teams)
        if {h.get("id"), a.get("id")} != {hid, aid}:
            continue
        hs, as_ = score_of(row)
        if hs is None or as_ is None:
            continue
        won, lost = (h, a) if hs > as_ else (a, h)
        when = _when(start_of(row))
        if hs == as_:
            said.append(f"Earlier this season the {team_said(h)} and the "
                        f"{team_said(a)} tied {hs} each"
                        f"{(' ' + when) if when else ''}.")
        else:
            said.append(f"Earlier this season the {team_said(won)} beat the "
                        f"{team_said(lost)} {max(hs, as_)} to {min(hs, as_)}"
                        f"{(' ' + when) if when else ''}.")
    if not said:
        return [f"The {team_said(home)} and the {team_said(away)} have not "
                "met yet this season, per the league's schedule."] if rows else []
    return said


def standing_facts(league: League, team: dict, row: Optional[dict]) -> list:
    """A team's record and place, as the league's own table has them."""
    if not row:
        return []
    name = team_said(team) or team_said(row.get("team") or {})
    if not name:
        return []
    wins = _int(row.get("wins", row.get("won")))
    losses = _int(row.get("losses", row.get("lost")))
    if wins is None or losses is None:
        return []
    extra = []
    for key, word in (("ties", "tied"), ("draws", "drawn"), ("drawn", "drawn"),
                      ("ot_losses", "lost in overtime")):
        value = _int(row.get(key))
        if value:
            extra.append(f"{value} {word}")
    said = [f"The {name} have won {wins} and lost {losses}"
            + (f", with {' and '.join(extra)}" if extra else "")
            + " this season, per the league's standings."]
    place = ""
    if row.get("rank") is not None:
        group = str(row.get("group_name") or league.label)
        place = f"{_ordinal(_int(row['rank']) or 0)} in the {group}"
        if row.get("points") is not None:
            place += f" with {_int(row['points'])} points"
    elif row.get("position") is not None and isinstance(row.get("group"), dict):
        place = (f"{_ordinal(_int(row['position']) or 0)} in "
                 f"{row['group'].get('name', 'their group')}"
                 + (f" with {_int(row['points'])} points"
                    if row.get("points") is not None else ""))
    elif row.get("division_rank") is not None and row.get("division_name"):
        place = f"{_ordinal(_int(row['division_rank']) or 0)} in the {row['division_name']}"
    elif row.get("conference_rank") is not None:
        conference = str((row.get("team") or {}).get("conference") or "").strip()
        conference = {"East": "Eastern", "West": "Western"}.get(conference, conference)
        if conference:
            place = (f"{_ordinal(_int(row['conference_rank']) or 0)} in the "
                     f"{conference} Conference")
    elif row.get("points") is not None and row.get("division_name"):
        place = f"on {_int(row['points'])} points in the {row['division_name']}"
    elif row.get("playoff_seed") is not None:
        place = f"seeded {_ordinal(_int(row['playoff_seed']) or 0)}"
    if place:
        said.append(f"The {name} are {place}.")
    return said


def schedule_facts(league: League, team: dict, rows: list, skip_id=None,
                   teams: Optional[dict] = None,
                   now: Optional[datetime] = None) -> list:
    """Its last finished game and its next one, off its own schedule."""
    now = now or datetime.now(timezone.utc)
    name = team_said(team)
    tid = team.get("id")
    if not name or tid is None:
        return []
    finals, upcoming = [], []
    for row in rows:
        if row.get("id") == skip_id:
            continue
        home, away = sides(row, teams)
        if tid not in (home.get("id"), away.get("id")):
            continue
        status = status_of(row)
        if status == live_facts.FINAL:
            finals.append(row)
        elif status == live_facts.SCHEDULED and (start_of(row) or now) >= now - timedelta(hours=6):
            upcoming.append(row)
    said = []
    if finals:
        row = finals[-1]
        home, away = sides(row, teams)
        mine_home = home.get("id") == tid
        other = team_said(away if mine_home else home)
        hs, as_ = score_of(row)
        when = _when(start_of(row))
        if other and hs is not None and as_ is not None:
            mine, theirs = (hs, as_) if mine_home else (as_, hs)
            if mine > theirs:
                said.append(f"Their last game: the {name} beat the {other} "
                            f"{mine} to {theirs}{(' ' + when) if when else ''}.")
            elif mine < theirs:
                said.append(f"Their last game: the {name} lost to the {other} "
                            f"{theirs} to {mine}{(' ' + when) if when else ''}.")
            else:
                said.append(f"Their last game: the {name} and the {other} tied "
                            f"{mine} each{(' ' + when) if when else ''}.")
    if upcoming:
        row = upcoming[0]
        home, away = sides(row, teams)
        other = team_said(away if home.get("id") == tid else home)
        when = _when(start_of(row))
        if other:
            said.append(f"Their next game has not been played yet: the {name} "
                        f"play the {other}{(' ' + when) if when else ''}.")
    return said


#: A named league's lookup (the owner 12.12): its finals of the last week,
#: the newest `RECENT_FINALS`, and the first `TABLE_TOP` of its table.
RECENT_DAYS = 7
RECENT_FINALS = 12
TABLE_TOP = 4
#: A team's finals said beside its last one (`earlier_finals`).
EARLIER_FINALS = 3


async def league_recent(client, league: League,
                        now: Optional[datetime] = None) -> list:
    """The league's games of the last `RECENT_DAYS` days and today: one
    request where the league filters by date, else its season's pages cut to
    the week. Asked on demand, by a listener's question
    (`rule:sweep-on-demand`)."""
    shape = SHAPES[league.key]
    now = now or datetime.now(timezone.utc)
    if shape.dates:
        days = [(now.date() - timedelta(days=d)).isoformat()
                for d in range(RECENT_DAYS, -1, -1)]
        data = await client.get(league, "games", shape.path,
                                {"per_page": 100, shape.dates: days})
        return [r for r in (data or {}).get("data") or [] if isinstance(r, dict)]
    rows = await _pages(client, league, "games", shape.path,
                        dict(_season_param(shape, balldontlie.season_for(league)),
                             per_page=100))
    return [r for r in rows if start_of(r) and timedelta(0) <= now - start_of(r)
            <= timedelta(days=RECENT_DAYS)]


def _final_said(league: League, row: dict, teams: Optional[dict]) -> str:
    """One finished game in the scoreboard's own shape, with its day."""
    home_t, away_t = sides(row, teams)
    home, away = team_said(home_t), team_said(away_t)
    hs, as_ = score_of(row)
    if not (home and away) or hs is None or as_ is None:
        return ""
    when = _when(start_of(row))
    tail = f" {when}" if when else ""
    if hs == as_:
        return f"{home} and {away} drew {hs} to {as_}{tail}."
    first, second, a, b = (home, away, hs, as_) if hs > as_ else (away, home, as_, hs)
    return f"{first} beat {second} {a} to {b}{tail}."


def recent_results(league: League, rows: list, teams: Optional[dict] = None) -> list:
    """The finished games among `rows`, newest first, at most
    `RECENT_FINALS`: never a game the feed cannot vouch is over."""
    shape = SHAPES[league.key]
    finals = [r for r in rows if start_of(r)
              and believable(status_of(r), r, shape) == live_facts.FINAL]
    finals.sort(key=start_of, reverse=True)
    said = [_final_said(league, r, teams) for r in finals[:RECENT_FINALS]]
    return [s for s in said if s]


def table_top(league: League, table: dict) -> list:
    """The first `TABLE_TOP` of the league's table, each as `standing_facts`
    says a team: only rows that carry their own place."""
    def place(row):
        for key in ("rank", "position", "conference_rank", "playoff_seed"):
            value = _int((row or {}).get(key))
            if value:
                return value
        return None

    ranked = sorted(((place(r), r) for r in (table or {}).values() if place(r)),
                    key=lambda pr: pr[0])
    said: list = []
    for _, row in ranked[:TABLE_TOP]:
        said += standing_facts(league, row.get("team") or {}, row)
    return said


def earlier_finals(league: League, team: dict, rows: list, skip_id=None,
                   teams: Optional[dict] = None) -> list:
    """Up to `EARLIER_FINALS` of a team's finished games before its last one
    (which `schedule_facts` says), newest first: what an episode about the
    team's last fortnight may say."""
    tid = team.get("id")
    if tid is None:
        return []
    finals = [r for r in rows if r.get("id") != skip_id and start_of(r)
              and status_of(r) == live_facts.FINAL
              and tid in [t.get("id") for t in sides(r, teams)]]
    finals.sort(key=start_of, reverse=True)
    said = [_final_said(league, r, teams) for r in finals[1:1 + EARLIER_FINALS]]
    return [f"Before that, {s}" for s in said if s]


# --------------------------------------------------------------------------
# The live source
# --------------------------------------------------------------------------
class ScoreBoard(LiveSource):
    """The game a sports question is about, from BALLDONTLIE (§277)."""

    name = NAME
    domain = "sports"
    cost_per_call = 0.0
    delayed_seconds = 0.0
    #: A game is found, then fetched with its standings and schedules beside
    #: it: several requests, each paced, so its own clock.
    timeout_seconds = 3.5

    def __init__(self, client=None) -> None:
        self.client = client or balldontlie.Client()
        #: entity key -> (league key, kind, payload)
        self._rows: dict = {}
        #: (league, days, team ids) -> (read at, rows): one lookup's window,
        #: read by `resolve` and again by `fetch` (§281).
        self._windows: dict = {}

    def diagnose(self) -> tuple[bool, str]:
        if not settings.balldontlie_api_key:
            return False, "BALLDONTLIE_API_KEY is not set"
        problem = getattr(self.client, "problem", lambda: "")()
        said = (f"BALLDONTLIE_API_KEY present, plan "
                f"{settings.balldontlie_tier}: games for "
                f"{len(SHAPES)} leagues, Formula 1 and UFC (not verified "
                "from this machine)")
        return True, said + (f"; ACCOUNT REFUSED: {problem}" if problem else "")

    async def verify(self) -> tuple[bool, str]:
        try:
            data = await self.client.get(LEAGUES["nba"], "teams", "teams", {})
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"
        count = len((data or {}).get("data") or [])
        return count > 0, f"BALLDONTLIE answered with {count} NBA teams"

    # ---- finding the game ---------------------------------------------------
    async def resolve(self, brief) -> Optional[Entity]:
        entity = live_route.entity_of(brief)
        context = " ".join(filter(None, [live_route.context_of(brief),
                                         str(getattr(brief, "category", "") or "")]))
        slot = named_slots.by_key(getattr(brief, "named_slot", "") or "")
        named = balldontlie.leagues_named(context)
        roster = [lg for lg, _ in live_route.teams_in(context)]
        if slot is not None:
            named = [slot.league.lower()] + [k for k in named if k != slot.league.lower()]
        if named and named[0] in EVENT_LEAGUES:
            return await (self._resolve_race() if named[0] == "f1"
                          else self._resolve_card())
        leagues = [k for k in dict.fromkeys(named + roster) if k in SHAPES]
        if not leagues:
            # Nothing named: the leagues an unplaced name is searched in.
            leagues = [k for k in balldontlie.search_order() if k in SHAPES][
                :max(1, int(settings.balldontlie_max_searches))]
        league_only = None
        for key in leagues:
            league = LEAGUES[key]
            try:
                catalogue = await league_teams(self.client, league)
            except TierRefused:
                continue
            found = teams_named(list(catalogue.values()), context, entity,
                                nicknames=key in named or key in roster)
            if not found and slot is None:
                if key in named and league_only is None:
                    # A league named and no team of it (the owner 12.12:
                    # "always look up the scoreboard for a named team or
                    # league"): its latest results and the top of its table -
                    # once no other league placed a team (§883 review).
                    league_only = key
                continue
            row = await self._find_game(league, found, slot, catalogue)
            if row is not None:
                home, away = sides(row, catalogue)
                entity_ = Entity(domain="sports", provider=self.name,
                                 id=f"{key}:game:{row.get('id')}",
                                 label=f"{team_said(away)} at {team_said(home)}",
                                 starts_at=start_of(row))
                self._rows[entity_.key] = (key, "game", {
                    "row": row, "teams": [t.get("id") for t in found]
                    or [home.get("id"), away.get("id")]})
                return entity_
        if league_only is not None:
            entity_ = Entity(domain="sports", provider=self.name,
                             id=f"{league_only}:league", label=LEAGUES[league_only].label)
            self._rows[entity_.key] = (league_only, "league", {})
            return entity_
        return None

    async def _window(self, league: League, team_ids: list) -> list:
        """The games in `WINDOW_DAYS`, the sweep's card first."""
        return (await self._window_read(league, team_ids))[0]

    async def _window_read(self, league: League, team_ids: list) -> tuple:
        """`(rows, read at)`: a row off the sweep's card is as old as the
        sweep (§135), so the freshness check that withholds a stale score
        reads the sweep's time, never this moment."""
        shape = SHAPES[league.key]
        today = datetime.now(timezone.utc).date()
        days = [(today + timedelta(days=d)).isoformat() for d in WINDOW_DAYS]
        held = CARDS.get(league.key, {})
        # §281: only a card a score off it would still be fresh from - it
        # was ten minutes, and from two to ten every game on it was withheld.
        cards = [(at, rows) for d in days for at, rows in [held.get(d, (0, []))]
                 if time.time() - at < CARD_REUSE_SECONDS]
        swept = [r for _, rows in cards for r in rows]
        if team_ids and swept and any(_has_team(r, team_ids) for r in swept):
            return swept, min(at for at, rows in cards if rows)
        key = (league.key, tuple(days), tuple(sorted(team_ids or [])))
        for asked in (key, key[:2] + ((),)):
            # This lookup's own window, or an unfiltered one, read seconds ago.
            at, rows = self._windows.get(asked, (0.0, []))
            if time.time() - at < WINDOW_REUSE_SECONDS:
                return rows, at
        params: dict = {"per_page": 100}
        if shape.dates:
            params[shape.dates] = days
        else:
            params.update(_season_param(shape, balldontlie.season_for(league)))
        if team_ids:
            params[shape.teams] = team_ids
        if shape.dates:
            data = await self.client.get(league, "games", shape.path, params)
            rows = [r for r in (data or {}).get("data") or [] if isinstance(r, dict)]
        else:
            # A tournament has no date filter: its season, every page (§281).
            rows = await _pages(self.client, league, "games", shape.path, params)
            now = datetime.now(timezone.utc)
            rows = [r for r in rows if start_of(r) and abs(
                (start_of(r) - now).total_seconds()) < 2 * 86400]
        at = time.time()
        self._windows = {k: v for k, v in self._windows.items()
                         if at - v[0] < WINDOW_REUSE_SECONDS}
        self._windows[key] = (at, rows)
        return rows, at

    async def _find_game(self, league: League, teams: list, slot,
                         catalogue: dict) -> Optional[dict]:
        ids = [t.get("id") for t in teams]
        rows = await self._window(league, ids)
        if len(ids) >= 2:
            # Two teams named is one game: theirs, or none (§880). It fell
            # back to any game either played, so "how the Nuggets-Warriors
            # game ended", asked two days after it (outside the window),
            # resolved to the Warriors' next game against Cleveland, still
            # to start - and ScoreGuard then removed true sentences about a
            # final as being about a game "scheduled".
            rows = [r for r in rows if all(_has_team(r, [i], catalogue) for i in ids)]
            if not rows:
                schedule = await team_schedule(self.client, league, ids[0])
                now = datetime.now(timezone.utc)
                rows = [r for r in schedule if start_of(r)
                        and abs((start_of(r) - now).total_seconds()) < 7 * 86400
                        and all(_has_team(r, [i], catalogue) for i in ids)]
        elif ids:
            rows = [r for r in rows if _has_team(r, ids, catalogue)]
        if slot is not None:
            # A named slot names a game by when it starts; none in the slot
            # is none (§259), never the nearest.
            rows = [r for r in rows if named_slots.in_slot(slot, start_of(r))]
        if not rows and len(ids) == 1:
            schedule = await team_schedule(self.client, league, ids[0])
            now = datetime.now(timezone.utc)
            near = [r for r in schedule if start_of(r)
                    and abs((start_of(r) - now).total_seconds()) < 7 * 86400]
            if slot is not None:
                # §281: the week's schedule is held to the slot too - the
                # afternoon game is not Sunday Night Football.
                near = [r for r in near if named_slots.in_slot(slot, start_of(r))]
            rows = near
        return pick_game(rows)

    async def _resolve_race(self) -> Optional[Entity]:
        league = LEAGUES["f1"]
        data = await self.client.get(league, "games", "events",
                                     {"season": balldontlie.season_for(league),
                                      "per_page": 100})
        events = [r for r in (data or {}).get("data") or [] if isinstance(r, dict)]
        event = pick_event(events, "start_date", "end_date")
        if event is None:
            return None
        entity = Entity(domain="sports", provider=self.name,
                        id=f"f1:event:{event.get('id')}", label=str(event.get("name") or ""))
        self._rows[entity.key] = ("f1", "race", {"row": event})
        return entity

    async def _resolve_card(self) -> Optional[Entity]:
        league = LEAGUES["mma"]
        data = await self.client.get(league, "games", "events",
                                     {"year": datetime.now(timezone.utc).year,
                                      "per_page": 100})
        events = [r for r in (data or {}).get("data") or [] if isinstance(r, dict)
                  and "ufc" in str((r.get("league") or {}).get("abbreviation")
                                   or (r.get("league") or {}).get("name")
                                   or r.get("name") or "").lower()]
        event = pick_event(events, "date", "date")
        if event is None:
            return None
        entity = Entity(domain="sports", provider=self.name,
                        id=f"mma:event:{event.get('id')}", label=str(event.get("name") or ""))
        self._rows[entity.key] = ("mma", "card", {"row": event})
        return entity

    # ---- what is true about it ---------------------------------------------
    async def fetch(self, entity: Entity) -> Optional[LiveFacts]:
        held = self._rows.get(entity.key)
        if held is None:
            return None
        key, kind, payload = held
        league = LEAGUES[key]
        if kind == "race":
            return await self._race_facts(league, payload["row"], entity)
        if kind == "card":
            return await self._card_facts(league, payload["row"], entity)
        if kind == "league":
            return await self._league_facts(league, entity)
        catalogue = (TEAMS.get(key) or (0, {}))[1]
        game_id = payload["row"].get("id")
        rows, read_at = await self._window_read(
            league, [i for i in payload["teams"] if i is not None])
        row = next((r for r in rows if r.get("id") == game_id), None)
        if row is None:
            # Out of the window now: its own team's schedule has it.
            for team_id in payload["teams"]:
                if team_id is None:
                    continue
                # §281: as fresh as a score must be, and stamped with when
                # it was actually read - a held schedule is up to half an
                # hour old, and "now" would let a stale state pass as current.
                schedule = await team_schedule(self.client, league, team_id,
                                               max_age=CARD_REUSE_SECONDS)
                row = next((r for r in schedule if r.get("id") == game_id), None)
                if row is not None:
                    read_at = (SCHEDULES.get((key, team_id)) or (time.time(),))[0]
                    break
        if row is None:
            return None
        status = believable(status_of(row), row, SHAPES[key])
        said = game_facts(league, row, status, catalogue)
        # How the game went, as the scoreboard counts it, and what its parts
        # are called (§880): the settled account the writer opens from.
        said += flow_facts(league, row, status, catalogue)
        said += await self._seasons(league, row, catalogue)
        if status in (live_facts.IN_PROGRESS, live_facts.FINAL):
            said += await self._box(league, row, catalogue, status)
        if not said:
            return None
        return LiveFacts(domain="sports", source=self.name,
                         as_of=datetime.fromtimestamp(read_at, tz=timezone.utc),
                         facts=said, status=status, entity=entity)

    async def _league_facts(self, league: League,
                            entity: Entity) -> Optional[LiveFacts]:
        """A named league's results of the last `RECENT_DAYS`, newest first,
        and the top of its table: the scores an episode about the league may
        say, so the score guard has something to hold them to."""
        catalogue = (TEAMS.get(league.key) or (0, {}))[1]
        rows = await league_recent(self.client, league)
        read_at = time.time()
        said = recent_results(league, rows, catalogue)
        try:
            table = await asyncio.wait_for(
                league_standings(self.client, league), timeout=2.0)
        except Exception as exc:  # noqa: BLE001 - the results stand
            log.info("live facts: no standings for %s: %s", league.key, exc)
            table = {}
        said += table_top(league, table)
        if not said:
            return None
        lead = (f"The {league.label}'s latest results, from its scoreboard."
                if any(" beat " in s or " drew " in s for s in said)
                else f"The top of the {league.label} table, from its standings.")
        return LiveFacts(domain="sports", source=self.name,
                         as_of=datetime.fromtimestamp(read_at, tz=timezone.utc),
                         facts=[lead] + said,
                         status=live_facts.FINAL, entity=entity, moving=True)

    async def _seasons(self, league: League, row: dict, catalogue: dict) -> list:
        """Both teams' records, places, and last and next games beside the
        game. Never costs the game its facts: what cannot be read in time is
        left out, and the log says so."""
        home, away = sides(row, catalogue)
        teams = [t for t in (home, away) if t.get("id") is not None]

        async def one(team):
            table, schedule = await asyncio.gather(
                league_standings(self.client, league),
                team_schedule(self.client, league, team["id"]),
                return_exceptions=True)
            out = []
            if isinstance(table, dict):
                out += standing_facts(league, team, table.get(team["id"]))
            if isinstance(schedule, list):
                out += schedule_facts(league, team, schedule, skip_id=row.get("id"),
                                      teams=catalogue)
                out += earlier_finals(league, team, schedule, skip_id=row.get("id"),
                                      teams=catalogue)
                if team is teams[0] and len(teams) == 2:
                    out += meeting_facts(league, home, away, schedule,
                                         skip_id=row.get("id"), teams=catalogue)
            return out
        try:
            parts = await asyncio.wait_for(
                asyncio.gather(*(one(t) for t in teams)), timeout=2.0)
        except Exception as exc:  # noqa: BLE001 - the game's facts stand
            log.info("live facts: no season facts for %s: %s", league.key, exc)
            return []
        return list(dict.fromkeys(s for part in parts for s in part))

    async def _box(self, league: League, row: dict, catalogue: dict,
                   status: str) -> list:
        """Who is carrying a game under way or finished (§857). Never costs
        the game its score: what cannot be read in time is left out."""
        if league.key not in balldontlie.BOX_PATHS:
            return []
        teams = [t for t in sides(row, catalogue) if t.get("id") is not None]
        try:
            rows = await asyncio.wait_for(
                game_box(self.client, league, row.get("id"),
                         final=status == live_facts.FINAL), timeout=2.0)
        except Exception as exc:  # noqa: BLE001 - the game's facts stand
            log.info("live facts: no box score for %s: %s", league.key, exc)
            return []
        return box_facts(league, rows, teams, live=status == live_facts.IN_PROGRESS)

    async def _race_facts(self, league: League, event: dict,
                          entity: Entity) -> Optional[LiveFacts]:
        data = await self.client.get(league, "games", "events",
                                     {"event_ids[]": [event.get("id")]})
        event = next((r for r in (data or {}).get("data") or []
                      if r.get("id") == event.get("id")), event)
        status = status_of(event)
        name = str(event.get("name") or "the Grand Prix")
        circuit = (event.get("circuit") or {}).get("name") or event.get("location") or ""
        said = []
        if status == live_facts.SCHEDULED:
            said.append(f"The {name} weekend has not started yet"
                        + (f"; it runs from {_date_only(event.get('start_date'))} "
                           f"to {_date_only(event.get('end_date'))}" if event.get("start_date") else "")
                        + (f" at {circuit}" if circuit else "") + ".")
        elif status == live_facts.IN_PROGRESS:
            said.append(f"The {name} weekend is under way" +
                        (f" at {circuit}" if circuit else "") + ".")
        elif status == live_facts.FINAL:
            said.append(f"The {name} has finished.")
            podium = await self._podium(league, event)
            if podium:
                said.append("The podium: " + ", ".join(
                    f"{_ordinal(i + 1)} {d}" for i, d in enumerate(podium)) + ".")
        else:
            said.append(f"The scoreboard does not say where the {name} weekend stands.")
        return LiveFacts(domain="sports", source=self.name,
                         as_of=datetime.now(timezone.utc), facts=said,
                         status=status, entity=entity)

    async def _podium(self, league: League, event: dict) -> list:
        try:
            data = await self.client.get(league, "sessions", "sessions",
                                         {"event_ids[]": [event.get("id")], "type": "Race"})
            session = next((s for s in (data or {}).get("data") or []
                            if str(s.get("type") or "").lower() == "race"), None)
            if session is None:
                return []
            data = await self.client.get(league, "sessions", "session_results",
                                         {"session_ids[]": [session.get("id")]})
        except TierRefused:
            return []
        rows = sorted((r for r in (data or {}).get("data") or []
                       if _int(r.get("position"))), key=lambda r: _int(r["position"]))
        return [balldontlie.full_name(r.get("driver") or {}) for r in rows[:3]]

    async def _card_facts(self, league: League, event: dict,
                          entity: Entity) -> Optional[LiveFacts]:
        data = await self.client.get(league, "games", "fights",
                                     {"event_ids[]": [event.get("id")], "per_page": 100})
        fights = [f for f in (data or {}).get("data") or [] if isinstance(f, dict)]
        status = status_of(event)
        name = str(event.get("name") or "the card")
        said = []
        if status == live_facts.SCHEDULED:
            when = _when(start_of({"datetime": event.get("main_card_start_time")}))
            said.append(f"{name} has not started yet."
                        + (f" The main card starts {when}." if when else ""))
        elif status == live_facts.IN_PROGRESS:
            said.append(f"{name} is under way.")
        elif status == live_facts.FINAL:
            said.append(f"{name} has finished.")
        else:
            said.append(f"The scoreboard does not say where {name} stands.")
        main = next((f for f in fights if f.get("is_main_event")), None)
        if main:
            f1, f2 = main.get("fighter1") or {}, main.get("fighter2") or {}
            weight = (main.get("weight_class") or {}).get("name") or ""
            said.append(f"The main event is {f1.get('name')} against {f2.get('name')}"
                        + (f" at {weight}" if weight else "") + ".")
            winner = main.get("winner") or {}
            if status_of(main) == live_facts.FINAL and winner.get("id"):
                loser = f2 if winner.get("id") == f1.get("id") else f1
                how = str(main.get("result_method") or "").strip()
                rnd = _int(main.get("result_round"))
                said.append(f"{winner.get('name')} beat {loser.get('name')}"
                            + (f" by {how.lower()}" if how else "")
                            + (f" in round {rnd}" if rnd else "") + ".")
        return LiveFacts(domain="sports", source=self.name,
                         as_of=datetime.now(timezone.utc), facts=said,
                         status=status, entity=entity)


def _day_of(row: dict) -> str:
    """The UTC day a row is played on, `YYYY-MM-DD`."""
    start = start_of(row)
    if start is not None:
        return start.astimezone(timezone.utc).date().isoformat()
    return str((row or {}).get("date") or (row or {}).get("game_date") or "")[:10]


def _date_only(value) -> str:
    return balldontlie._date_said(str(value or "")[:10])  # noqa: SLF001


def _has_team(row: dict, ids: list, catalogue: Optional[dict] = None) -> bool:
    home, away = sides(row, catalogue)
    return home.get("id") in ids or away.get("id") in ids


def teams_named(teams: list, context: str, entity: str,
                nicknames: bool = False, one: bool = True) -> list:
    """The teams the wording names: a full name anywhere; a short name
    ("Chiefs") only when the league is already placed - by its own name or a
    rostered team - or it is the whole entity. Two at most.

    **Never a nickname inside a school's name, nor one two schools of
    this league share** (§1024): "Louisville Cardinals" in an NFL draft question
    is not Arizona, and "Tigers" in college football is LSU no more than
    Clemson. `one=False` asks only whether any team at all is named."""
    import college_conferences as cc

    found = []
    folded = balldontlie._fold(context)  # noqa: SLF001
    outside, schools, shared = folded, set(), set()
    if one:
        outside = balldontlie._fold(cc.without_schools(context))  # noqa: SLF001
        schools = {s for _a, _b, s in cc.school_spans(cc.words_in(context)) if s}
        shared = balldontlie.shared_short_names(teams)
    for team in teams:
        full = str(team.get("full_name") or team.get("display_name") or "").strip()
        short = str(team.get("name") or team.get("short_name") or "").strip()
        nick = balldontlie._fold(short)  # noqa: SLF001
        if full and (balldontlie._fold(full) in folded  # noqa: SLF001
                     or (schools and cc.school_of(full) in schools)):
            found.append(team)
        elif short and nick not in shared and (
                (nick == balldontlie._fold(entity)  # noqa: SLF001
                 and not balldontlie._a_schools_name(full, short, context))  # noqa: SLF001
                or (nicknames and len(short) > 3 and nick in outside)):
            found.append(team)
    unique = list({t.get("id"): t for t in found}.values())
    return unique[:2]


def pick_game(rows: list, now: Optional[datetime] = None) -> Optional[dict]:
    """Under way first, then today's, then the latest finished, then the
    next to start. One row, or None."""
    now = now or datetime.now(timezone.utc)
    if not rows:
        return None
    live = [r for r in rows if status_of(r) == live_facts.IN_PROGRESS]
    if live:
        return live[0]
    finals = [r for r in rows if status_of(r) == live_facts.FINAL and start_of(r)]
    upcoming = [r for r in rows if status_of(r) == live_facts.SCHEDULED and start_of(r)
                and start_of(r) >= now - timedelta(hours=STUCK_SCHEDULED_HOURS)]
    today = [r for r in finals + upcoming if start_of(r).date() == now.date()]
    if today:
        return sorted(today, key=start_of)[-1]
    if finals:
        return max(finals, key=start_of)
    if upcoming:
        return min(upcoming, key=start_of)
    return rows[0] if len(rows) == 1 else None


def pick_event(events: list, start_key: str, end_key: str,
               now: Optional[datetime] = None) -> Optional[dict]:
    """An event under way, else the next within ten days, else the last
    within three."""
    now = now or datetime.now(timezone.utc)
    live = [e for e in events if status_of(e) == live_facts.IN_PROGRESS]
    if live:
        return live[0]

    def day(e, key):
        try:
            return datetime.fromisoformat(str(e.get(key) or "")[:10]).replace(
                tzinfo=timezone.utc)
        except ValueError:
            return None
    upcoming = [e for e in events if status_of(e) == live_facts.SCHEDULED and day(e, start_key)
                and now - timedelta(days=1) <= day(e, start_key) <= now + timedelta(days=10)]
    if upcoming:
        return min(upcoming, key=lambda e: day(e, start_key))
    done = [e for e in events if status_of(e) == live_facts.FINAL and day(e, end_key)
            and day(e, end_key) >= now - timedelta(days=3)]
    if done:
        return max(done, key=lambda e: day(e, end_key))
    return None


# --------------------------------------------------------------------------
# The myFAM sweep: today's games on tiles, with the score
# --------------------------------------------------------------------------
#: The leagues the sweep follows (§191's list, in BALLDONTLIE's leagues).
SWEPT = ("nfl", "ncaaf", "nba", "ncaab", "ncaaw", "wnba", "mlb", "nhl", "ucl",
         "epl", "laliga", "bundesliga", "fifa")
#: The swept leagues whose team catalogue is read too, though their games
#: carry the teams' names (§746): what the team search offers.
CATALOGUED = frozenset({"wnba", "ncaab", "ncaaf", "ncaaw"})
#: Swept for its card alone (§769, the owner: "NCAAW(Womens basketball)"):
#: a followed team's or a followed league's games are read off the card,
#: and none of its games is offered to the story pool - three hundred
#: women's college games a night would take the pool's places from
#: everything else ("Get the random college basketball games out of here").
CARD_ONLY = frozenset({"ncaaw"})
#: The leagues with a weekly poll (§769): its latest week is read once a
#: day inside a sweep already running, for the team search's Top 25.
RANKED = frozenset({"ncaaf", "ncaab", "ncaaw"})
#: When each league was last swept, and its last failure.
SWEPT_AT: dict = {}
FAILURES: dict = {}
#: Requests the sweep leaves in the plan's minute for listeners (§281): it
#: stops before a question would no longer fit, never after.
SWEEP_RESERVE = 10


def sweeps_on_plan(tier: Optional[str] = None) -> bool:
    """Whether the plan can carry the myFAM sweep at all (§281). Free is five
    requests a minute - one listener's question - so on Free games are looked
    up on demand only, and the sweep never spends a listener's minute."""
    tier = tier or settings.balldontlie_tier
    return balldontlie.PER_MINUTE.get(tier, 5) > SWEEP_RESERVE


def sweepable(key: str) -> bool:
    """Whether the sweep may follow this league at all: paced by the
    plan's minute (§281)."""
    return sweeps_on_plan()


def watching(rows: list, now: float, shape: Optional[Shape] = None) -> bool:
    """A held card with a game under way, about to start, or started in the
    last few hours and not yet final (§191). A game "under way" longer than
    one can run is a stuck scoreboard (`believable`, §259), not a game on:
    read raw, one stuck NHL row kept the league swept every quarter hour
    around the clock (§718)."""
    when = datetime.fromtimestamp(now, tz=timezone.utc)
    for row in rows or ():
        status = believable(status_of(row), row, shape or Shape("games"), when)
        if status == live_facts.IN_PROGRESS:
            return True
        start = start_of(row)
        if status == live_facts.SCHEDULED and start is not None:
            at = start.timestamp()
            if at - 900.0 <= now and at >= now - 6 * 3600:
                return True
    return False


def _keep_finals(league: League, rows: list, catalogue: dict, source: str) -> None:
    """The finished games in one league's sweep, to the history archive
    (§315). Only a **final**: a score mid-game is a moment, not history.
    Never raises."""
    try:
        import history_archive

        kept = []
        for row in rows:
            if status_of(row) != live_facts.FINAL:
                continue
            lines = game_facts(league, row, live_facts.FINAL, catalogue)
            home, away = sides(row, catalogue)
            if not lines or row.get("id") is None:
                continue
            day = _day_of(row) or datetime.now(timezone.utc).date().isoformat()
            kept.append(history_archive.swept_game(
                league.key, league.label, row.get("id"), day, lines, source,
                start_of(row) or datetime.now(timezone.utc),
                team_said(home) or "the home side",
                team_said(away) or "the away side"))
        history_archive.keep_swept(kept)
    except Exception as exc:  # noqa: BLE001 - the archive never costs a sweep
        log.warning("sweep finals were not archived: %s", exc)


def _keep_readings(league: League, rows: list, catalogue: dict, source: str,
                   now: datetime) -> None:
    """Every game under way or finished in one league's sweep, as readings
    of Consuela's series (§397): scores through a game are a series, each
    kept with the sweep's time; a final is one reading, kept at the first
    sweep that saw it. `history_archive.keep_readings` decides whether
    Consuela runs and the provider is approved. Never raises."""
    try:
        import history_archive

        records = []
        for row in rows:
            status = status_of(row)
            if status not in (live_facts.IN_PROGRESS, live_facts.FINAL):
                continue
            lines = game_facts(league, row, status, catalogue)
            home, away = sides(row, catalogue)
            if not lines or row.get("id") is None:
                continue
            records.append({
                "domain": "sports", "status": status, "source": source,
                "subject": f"{team_said(home) or 'the home side'} vs "
                           f"{team_said(away) or 'the away side'}",
                "as_of": now.isoformat(),
                "lines": [f"{league.label}: " + " ".join(lines)],
                # One final per game, whenever it is first seen.
                "reading_id": (history_archive.url_id(
                    f"final:{source}:{league.key}:{row.get('id')}")
                    if status == live_facts.FINAL else "")})
        history_archive.keep_readings(
            [r for r in map(history_archive.reading_from, records) if r is not None])
    except Exception as exc:  # noqa: BLE001 - the archive never costs a sweep
        log.warning("sweep scores were not kept as readings: %s", exc)


#: Each swept league's team catalogue as its last sweep read it, for the
#: odds pass between sweeps (§917): it names the sides of a held row.
ODDS_CATALOGUE: dict = {}
#: How far ahead of its start a held game's prices are kept fresh (§917).
ODDS_AHEAD_SECONDS = 24 * 3600.0
#: The odds pass running between sweeps, if one is (§917).
ODDS_PASS: Optional[asyncio.Task] = None


def odds_due(now: float) -> dict:
    """`{league: rows}` - the held day cards' games not yet started, starting
    within `ODDS_AHEAD_SECONDS`, whose prices are missing or older than
    `game_odds.ODDS_SECONDS` (§917).

    **Prices are kept fresh until the start, not only while a sweep runs.**
    A league's day card is read once, just after UTC midnight, and again
    only while one of its games is on (`rule:sweep-on-demand`); its prices
    were asked only inside that read and are shown for `ODDS_MAX_AGE`. So
    from about 06:00 UTC until the night's first game no pregame card had
    a line (the owner 12.16.26, a Leafs-Wild card at 17:00 with none). The
    rows are the held card's - no BALLDONTLIE request; only Polymarket is
    asked, at most once a game every `ODDS_SECONDS`, and only for a game
    on today's card that has not started: there is something to see."""
    import game_odds

    if not game_odds.enabled():
        return {}
    out: dict = {}
    for key in SWEPT:
        if key in CARD_ONLY:
            continue
        rows = []
        for _, (_, held) in sorted((CARDS.get(key) or {}).items()):
            for row in held or ():
                if status_of(row) != live_facts.SCHEDULED:
                    continue
                start = start_of(row)
                if start is None or not 0 < start.timestamp() - now <= ODDS_AHEAD_SECONDS:
                    continue
                home, away = sides(row, ODDS_CATALOGUE.get(key, {}))
                held_at = (game_odds.ODDS.get(game_odds._key(  # noqa: SLF001
                    team_said(home), team_said(away))) or {}).get("at")
                if held_at is not None and now - held_at < game_odds.ODDS_SECONDS:
                    continue
                rows.append(row)
        if rows:
            out[key] = rows
    return out


def start_odds_pass(now: float) -> bool:
    """The odds pass for `odds_due` games, in a task of its own, on the
    sports sweep's tick (§917). Never two at once; never raises. True when
    one was started."""
    global ODDS_PASS
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False  # asked outside the sweep's loop: nothing to schedule on
    try:
        if ODDS_PASS is not None and not ODDS_PASS.done():
            return False
        due = odds_due(now)
        if not due:
            return False

        async def run():
            for key, rows in due.items():
                await _ask_odds(key, rows, ODDS_CATALOGUE.get(key, {}))

        ODDS_PASS = loop.create_task(run())
        return True
    except Exception:  # noqa: BLE001 - a card's extra line, never the sweep's
        log.exception("game odds: the pass between sweeps did not start")
        return False


async def _ask_odds(league: str, rows: list, catalogue: dict) -> None:
    """`game_odds.refresh` for the swept games that have not started (§747).
    Never raises: odds are a card's extra line, never worth a sweep."""
    try:
        import game_odds

        if catalogue:
            ODDS_CATALOGUE[league] = catalogue
        games = []
        for row in rows:
            if status_of(row) != live_facts.SCHEDULED:
                continue
            home, away = sides(row, catalogue)
            home, away = team_said(home), team_said(away)
            day = _day_of(row)
            # The league and the day say which event is this game (review):
            # teams meet on consecutive days, and nicknames repeat across
            # leagues.
            if home and away and day:
                games.append((home, away, league, day))
        if games:
            await game_odds.refresh(games)
    except Exception:  # noqa: BLE001 - said, and the sweep carries on
        log.exception("game odds: could not ask about the swept games")


#: The matchup pages' reads running after a sweep (§872), one at a time: a
#: sweep that finds them still going leaves them to it.
PAGE_READS: Optional[asyncio.Task] = None


#: The order the pages' reads take the leagues (§875): the leagues most
#: listened to first, so a run that ends on its clock has read them; college
#: basketball's hundred-odd games a night come after every pro league.
PAGE_ORDER = ("nba", "nfl", "nhl", "mlb", "wnba", "epl", "ucl", "laliga",
              "bundesliga", "fifa", "ncaaf", "ncaab", "ncaaw")


def _held_pages() -> list:
    """Every league's games on the cards held now (§875): `(key, league,
    rows, catalogue)` for each league whose pages have figures, today and
    the days either side, in `PAGE_ORDER`. Memory only. A sweep reads only
    the leagues due, and a league whose games have all ended is not due
    again - so its games, finals included, were never remembered or read
    after a redeploy or a sweep cut off between its card and its pages."""
    import matchup

    today = datetime.now(timezone.utc).date()
    near = {(today + timedelta(days=d)).isoformat() for d in (-1, 0, 1)}
    out = []
    for key in sorted(CARDS, key=lambda k: (PAGE_ORDER.index(k) if k in PAGE_ORDER
                                            else len(PAGE_ORDER), k)):
        if key in CARD_ONLY or key not in LEAGUES or not matchup.kind_of(key):
            continue
        rows = [row for day, (_at, day_rows) in sorted((CARDS.get(key) or {}).items())
                if day in near for row in day_rows or ()]
        if rows:
            catalogue = (TEAMS.get(key) or (0.0, {}))[1] or {}
            out.append((key, LEAGUES[key], rows, catalogue))
    return out


def _start_page_reads(client, pages: list, may=None) -> Optional[asyncio.Task]:
    """Read the matchup pages after a sweep, in a task of its own, under
    `matchup.SWEEP_SECONDS`; never two at once. Every held card's games are
    remembered first, then read (§875): this sweep's `pages`, then every
    other league's held card. Each read still stops before the listeners'
    reserve (`matchup.refresh`)."""
    global PAGE_READS
    if PAGE_READS is not None and not PAGE_READS.done():
        return None
    import matchup

    held = _held_pages()
    known = {entry[0] for entry in held}
    order = held + [entry for entry in pages if entry[0] not in known]

    async def read():
        run = {"started": time.time(), "ended": None, "outcome": "running",
               "leagues": [], "teams_read": 0}
        matchup.LAST_READS.clear()
        matchup.LAST_READS.update(run)

        async def each():
            # Which teams each game is, for every page, before any request.
            for key, league, rows, catalogue in order:
                await _ask_matchups(client, league, rows, catalogue, read=False)
            for key, league, rows, catalogue in order:
                if may is not None and not may(key):
                    matchup.LAST_READS["outcome"] = f"stopped before {key}: the minute is kept"
                    return
                matchup.LAST_READS["leagues"].append(key)
                matchup.LAST_READS["teams_read"] += await _ask_matchups(
                    client, league, rows, catalogue) or 0
            matchup.LAST_READS["outcome"] = "done"
        try:
            await asyncio.wait_for(each(), timeout=matchup.SWEEP_SECONDS)
        except asyncio.TimeoutError:
            matchup.LAST_READS["outcome"] = f"ran out of {matchup.SWEEP_SECONDS:.0f}s"
            log.info("matchup: the page reads' %.0fs ran out; the rest is read "
                     "next sweep", matchup.SWEEP_SECONDS)
        except Exception as exc:  # noqa: BLE001 - said in health
            matchup.LAST_READS["outcome"] = f"{type(exc).__name__}: {exc}"
            log.exception("matchup: the page reads failed")
        finally:
            matchup.LAST_READS["ended"] = time.time()

    PAGE_READS = asyncio.get_running_loop().create_task(read())
    return PAGE_READS


async def _ask_matchups(client, league: League, rows: list, catalogue: dict,
                        read: bool = True) -> int:
    """`matchup.refresh` for the swept games (§865). A final is remembered
    for its page but never read for: its teams were read before it started
    (§866). `read=False` only remembers which teams each game is (§872).
    Never raises: a page's figures are never worth a sweep."""
    try:
        import matchup

        if not matchup.kind_of(league.key):
            return
        games = []
        for row in rows:
            home, away = sides(row, catalogue)
            if team_said(home) and team_said(away):
                status = status_of(row)
                start = start_of(row)
                games.append((home, away, row.get("id"),
                              status == live_facts.SCHEDULED,
                              status == live_facts.FINAL,
                              start.timestamp() if start else None))
        if games:
            return await matchup.refresh(client, league, games,
                                         spare=getattr(client, "spare", None),
                                         reserve=SWEEP_RESERVE, read=read)
    except Exception:  # noqa: BLE001 - said, and the sweep carries on
        log.exception("matchup: could not read the swept games' figures")
    return 0


def make_signals():
    """`Signals` is built lazily: `stories` imports `story_sources`, which
    names this class in its registry."""
    import stories
    import story_sources

    class Signals(stories.StorySource):
        """Today's games in the followed leagues, with the score (§277,
        §280: the only sports sweep). §709, at the owner's direction: a
        league is swept every `STORIES_SPORTS_INTERVAL_SECONDS` while one of
        its games is on or about to start, whoever is looking, and not at
        all otherwise - its card is read once a UTC day to know what is on.
        §191's "only if somebody drew myFAM recently" and §562's
        finals-followers exception are gone: a full NFL Sunday was swept
        22 times because nobody happened to be on the page."""

        name = "BALLDONTLIE"
        domain = stories.SPORTS
        cost_per_refresh = 0.0
        max_signals = 24
        STRENGTH = {live_facts.IN_PROGRESS: 1.0, live_facts.SCHEDULED: 0.8,
                    live_facts.FINAL: 0.55}

        def __init__(self, client=None) -> None:
            self.client = client or balldontlie.shared_client()

        def diagnose(self) -> tuple[bool, str]:
            import live_sources

            if not settings.balldontlie_api_key:
                return False, "BALLDONTLIE_API_KEY is not set, so sports stories are off"
            if live_sources.configured().get("sports") != "balldontlie":
                return False, ("sports are on another provider "
                               f"({live_sources.configured().get('sports') or 'none'})")
            if not any(sweepable(k) for k in SWEPT):
                return False, (f"BALLDONTLIE's {settings.balldontlie_tier} plan "
                               f"allows {balldontlie.PER_MINUTE.get(settings.balldontlie_tier, 5)}"
                               " requests a minute, one listener's question: the "
                               "myFAM sweep is off and games are looked up on "
                               "demand only")
            failing = "; ".join(f"{k} FAILING ({w})" for k, w in FAILURES.items())
            import matchup

            # A matchup page's reads (§866), which keep a record of their
            # own (`TEAMS_HELD`), so a failing one is said here, on /admin.
            pages = "; ".join(f"{k} matchup pages FAILING ({w})"
                              for k, w in matchup.FAILURES.items())
            failing = "; ".join(x for x in (failing, pages) if x)
            problem = getattr(self.client, "problem", lambda: "")()
            beyond = [k for k in SWEPT if not balldontlie.plan_reaches(k, "games")]
            return True, ("BALLDONTLIE_API_KEY present, following "
                          f"{', '.join(k for k in SWEPT if k not in beyond)} "
                          "while a game is on; not verified from this machine"
                          + (f"; not swept on the {settings.balldontlie_tier} "
                             f"plan: {', '.join(beyond)}" if beyond else "")
                          + (f"; {failing}" if failing else "")
                          + (f"; ACCOUNT REFUSED: {problem}" if problem else ""))

        async def verify(self) -> tuple[bool, str]:
            return await ScoreBoard(self.client).verify()

        def due(self, key: str, now: float) -> list:
            today = datetime.fromtimestamp(now, tz=timezone.utc).date()
            # **Tomorrow's UTC date too** (§739): the provider files a game
            # under its own (US) date, and the card files it under its UTC
            # start. A 7:30 PM Pacific tip-off is 03:30 UTC tomorrow, so with
            # today and yesterday asked, every evening game in the West - and
            # every game from 7 PM Eastern in winter - was read and thrown
            # away until UTC midnight: the Lakers were never on the card.
            days = [today.isoformat(), (today - timedelta(days=1)).isoformat(),
                    (today + timedelta(days=1)).isoformat()]
            held = CARDS.get(key, {})
            if today.isoformat() in held and not any(
                    watching(held.get(d, (0, []))[1], now, SHAPES.get(key))
                    for d in days):
                return []
            last = SWEPT_AT.get(key)
            if last is not None and now - last < 0.9 * float(
                    settings.stories_sports_interval_seconds):
                return []
            return days

        def idle(self, now: float) -> str:
            # Today's pregame prices, kept fresh between reads (§917): asked
            # on this tick whether or not the scores are.
            start_odds_pass(now)
            if not any(sweepable(k) for k in SWEPT):
                return (f"BALLDONTLIE's {settings.balldontlie_tier} plan cannot "
                        "carry the sweep; sports are looked up on demand")
            if not any(self.due(k, now) for k in SWEPT):
                return "nothing to watch: no followed league has a game on"
            return ""

        async def collect(self, limit: int) -> list:
            if not any(sweepable(k) for k in SWEPT):
                return []
            clock = time.time()
            # §281: a league the plan cannot reach (the World Cup below GOAT)
            # is never asked, and is not a failure.
            due = {k: self.due(k, clock) for k in SWEPT if sweepable(k)
                   and balldontlie.plan_reaches(k, "games")}
            due = {k: d for k, d in due.items() if d}

            async def card(key, days):
                league = LEAGUES[key]
                shape = SHAPES[key]
                params: dict = {"per_page": 100}
                if shape.dates:
                    params[shape.dates] = days
                    # Every page (§739): three days of college basketball
                    # run past one page of a hundred, and a cut card loses
                    # whichever games the provider listed last.
                    rows = await _pages(self.client, league, "games", shape.path,
                                        params)
                else:
                    params.update(_season_param(shape, balldontlie.season_for(league)))
                    rows = await _pages(self.client, league, "games", shape.path,
                                        params)
                if not shape.dates:
                    # A tournament's whole season was just read: its week
                    # (§853) is cut from it later, at no request of its own.
                    seasons[key] = rows
                    # A tournament has no date filter: its days, from the rows.
                    rows = [r for r in rows if start_of(r) and abs(
                        (start_of(r) - datetime.now(timezone.utc)).total_seconds())
                        < 36 * 3600]
                held = CARDS.setdefault(key, {})
                for day in days:
                    held[day] = (clock, [r for r in rows if _day_of(r) == day])
                catalogue = {}
                if shape is _SOCCER or not shape.dates:
                    catalogue = await league_teams(self.client, league)
                elif key in CATALOGUED:
                    # The WNBA's and the colleges' teams, so a listener can
                    # find and follow any of them (§746): read at most once
                    # a day (`TEAMS_SECONDS`), inside a sweep already running,
                    # and never at the cost of the sweep.
                    try:
                        await league_teams(self.client, league)
                    except Exception as exc:  # noqa: BLE001
                        log.info("stories: BALLDONTLIE %s teams not read: %s", key, exc)
                if key in RANKED and balldontlie.plan_reaches(key, "rankings"):
                    # The week's poll (§769), as the catalogue above: once
                    # a day, and never at the cost of the sweep.
                    try:
                        await league_rankings(self.client, league)
                    except Exception as exc:  # noqa: BLE001
                        log.info("stories: BALLDONTLIE %s rankings not read: %s", key, exc)
                return league, rows, catalogue

            out, failures = [], []
            seasons: dict = {}
            swept: list = []
            pages: list = []
            # §281: one league at a time, never all at once - twelve requests
            # in one burst spent a plan's minute and every listener's lookup
            # in it. The sweep stops while a question still fits in the
            # minute; a league not reached is due again next time.
            spare = getattr(self.client, "spare", None)
            # §290: per league, where a `Router` decides whose allowance it is.
            may = getattr(self.client, "sweep_may", None)
            stopped: Optional[RateLimited] = None
            # The pages' reads run in a task of their own (§872), started in
            # `finally` (§874): production's sweep runs past the stories'
            # twelve-second ceiling, and `wait_for` cancels it mid-loop - a
            # start after the loop was never reached, so every game was
            # remembered as coming and none was ever read. A task created
            # here outlives the cancelled sweep. A minute the sweep ran out
            # of stops each read at the listeners' reserve (`matchup.refresh`).
            try:
                for key, days in due.items():
                    if (not may(key)) if may is not None else (
                            spare is not None and spare() <= SWEEP_RESERVE):
                        stopped = RateLimited(
                            f"sweep stopped before {key}: the minute's last "
                            f"{SWEEP_RESERVE} requests are kept for listeners")
                        log.info("stories: BALLDONTLIE %s", stopped)
                        break
                    SWEPT_AT[key] = clock
                    try:
                        result = await card(key, days)
                    except RateLimited as exc:
                        log.info("stories: BALLDONTLIE sweep stopped at %s: %s", key, exc)
                        SWEPT_AT.pop(key, None)
                        stopped = exc
                        break
                    except TierRefused as exc:
                        # The plan's answer, not a fault (§281).
                        log.info("stories: BALLDONTLIE %s not swept: %s", key, exc)
                        FAILURES.pop(key, None)
                        continue
                    except Exception as exc:  # noqa: BLE001 - said below
                        failures.append((key, exc))
                        FAILURES[key] = f"{type(exc).__name__}: {exc}"
                        continue
                    FAILURES.pop(key, None)
                    league, rows, catalogue = result
                    swept.append(key)
                    now = datetime.now(timezone.utc)
                    for row in () if key in CARD_ONLY else rows:
                        signal = self._signal(league, row, catalogue, now)
                        if signal is not None:
                            out.append(signal)
                    # Every final the sweep saw, for the history archive (§315):
                    # no request of its own, never awaited. Named by the provider
                    # that answered, BALLDONTLIE's alone since §418 (the archive
                    # still refuses API-Sports' by name, §397).
                    source = self.name
                    if key in CARD_ONLY:
                        # Its card is all that is kept (§769): no archive rows,
                        # no score series and no odds for three hundred games
                        # a night nobody is offered.
                        continue
                    _keep_finals(league, rows, catalogue, source)
                    # Every score the sweep saw, as Consuela's series (§397).
                    _keep_readings(league, rows, catalogue, source, now)
                    # Polymarket's prices for the games not yet started (§747),
                    # on this sweep's clock and never a listener's.
                    await _ask_odds(league.key, rows, catalogue)
                    # Its games' matchup pages (§865): which teams each game is,
                    # now and with no request, so a page says its figures are
                    # coming even if the sweep runs out of time later (§872).
                    await _ask_matchups(self.client, league, rows, catalogue, read=False)
                    pages.append((key, league, rows, catalogue))
                # **The week to come** (§853), after every day card: once a day a
                # league (`league_week`), one league at a time, and only while
                # the minute holds the week's pages and listeners' reserve both -
                # never at the cost of the sweep or of a question.
                for key in swept if stopped is None else ():
                    if WEEK_AT.get(key) is not None and clock - WEEK_AT[key] < WEEK_SECONDS:
                        continue
                    if (not may(key)) if may is not None else (
                            spare is not None
                            and spare() <= SWEEP_RESERVE + (WEEK_PAGES if key not in seasons else 0)):
                        log.info("stories: BALLDONTLIE weeks stopped before %s: the "
                                 "minute is kept for listeners", key)
                        break
                    try:
                        await league_week(self.client, LEAGUES[key], clock, seasons.get(key))
                    except RateLimited as exc:
                        log.info("stories: BALLDONTLIE weeks stopped at %s: %s", key, exc)
                        break
                    except Exception as exc:  # noqa: BLE001 - a week never costs the sweep
                        log.info("stories: BALLDONTLIE %s week not read: %s", key, exc)
            finally:
                # Every held card's games, not only this sweep's (§875).
                _start_page_reads(self.client, pages, may)
            for key, exc in failures:
                log.warning("stories: BALLDONTLIE %s failed: %s", key, exc)
            if failures and not out:
                raise failures[0][1]
            if stopped is not None and not out:
                # A sweep the minute stopped is an outage, never an empty
                # card (§89): a day with no games is not what was read.
                raise stopped
            out.sort(key=lambda s: (-s.strength, s.subject))
            return out[:limit]

        def _signal(self, league, row, catalogue, now):
            import listener_clock

            status, line = live_line(league, row, catalogue)
            if status == live_facts.UNKNOWN or not line:
                return None
            home, away = sides(row, catalogue)
            home, away = team_said(home), team_said(away)
            # On the edition's clock, never UTC (§1027): the composer writes
            # a title and an angle for everybody from these words.
            stamp = listener_clock.house(now.timestamp())
            start = start_of(row)
            starts_at = start.timestamp() if start else 0.0
            with listener_clock.server():
                starts = shown_line(line, now.timestamp(), starts_at or None)
            said = {
                live_facts.IN_PROGRESS: f"is under way right now: {line} (as of {stamp})",
                live_facts.SCHEDULED: f"is on today's card and has not started ({starts})",
                live_facts.FINAL: f"has finished: {line}",
            }[status]
            return stories.Signal(
                subject=f"{home} vs {away}",
                observation=(f"this {league.label} game {said}. The score is "
                             "shown to the listener beside the tile and "
                             "updates on its own; keep it out of the title, "
                             "the angle and the query."),
                domain=self.domain, source=self.name,
                tags=game_tags(league, home, away),
                strength=round(self.STRENGTH.get(status, 0.5), 3),
                as_of=now, outcome_pending=status != live_facts.FINAL,
                live_line=line, live_status=status, starts_at=starts_at,
                minor_league=False)

    return Signals
