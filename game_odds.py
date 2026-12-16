"""Polymarket's prices for today's games, for a sports card before kickoff.

PROBLEMS.md §747, the owner: "We have the poly market data. Let's add the
spread and betting data on those sports previews as well. The spread of each
game works perfectly here."

**What it is.** For a game on today's card that has not started, the
favourite's chance to win, the spread and the total, as Polymarket's markets
price them. Drawn on the card as a forecast ("Polymarket"), never as a fact
about the game, and only while the game is `scheduled`: once it starts the
card is the score (`rule:forecast-beside`, PROBLEMS.md §88 - a price that
moves with the score reads like the score).

**When it is asked** (`rule:sweep-on-demand`). Only on the sports sweep's
clock, from `balldontlie_scores.Signals.collect`, for the games the sweep
just read, never because somebody opened a page; each game at most once per
`ODDS_SECONDS`, and at most `MAX_PER_SWEEP` games a sweep. A page reads
`for_game`, which is memory only.

**Off on staging** (`spend_guard.FORCED["GAME_ODDS"]`) and off by `GAME_ODDS=0`.

**Not verified from the machine this was written on**: Polymarket was not
reachable there. `parse_event` reads the shape of Polymarket's public
`/public-search` events (a game event holding a moneyline market whose two
outcomes are the teams, a "Spread: Team (-3.5)" market and an "O/U 47.5"
market); a market it does not recognise is skipped, never guessed at, and a
game with none says nothing.

**Which event is the game** (review): both nicknames in its title are not
enough. Teams play the same opponent on consecutive days, and some
nickname pairs exist in two leagues (Panthers and Jets in the NFL and the
NHL). So an event is this game's only when its slug names this league and
its date is this game's: the event whose start is nearest the game's, and
no more than a day from it. An event that says neither is not taken - no
odds rather than another game's. And only full-game markets count: a
half's, a quarter's, a period's or an inning's line is skipped.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime, timezone
from typing import Optional

from config import settings

log = logging.getLogger(__name__)

#: A game's prices are asked again after this long (odds move slowly before
#: kickoff; a sweep every fifteen minutes does not need a fresh read).
ODDS_SECONDS = 2 * 3600.0
#: Older than this, a held price is not shown.
ODDS_MAX_AGE = 6 * 3600.0
#: The most games one sweep asks Polymarket about.
MAX_PER_SWEEP = 8

#: `(home, away)` lower-cased full names -> `{"at": when asked, "odds": {...}}`.
#: `odds` is {} when Polymarket had no market for the game - remembered all
#: the same, so it is not asked again before `ODDS_SECONDS`.
ODDS: dict = {}
#: **Failures are on /admin** (`rule:failures-visible`): every request goes
#: through `live_sources._json`, which counts it under Polymarket with the
#: reason a failed one gave (`provider_usage.record`), beside the forecasts'
#: own requests. A second, unread record of the same thing was removed
#: (review).

_TWO_WORD = ("red sox", "white sox", "maple leafs", "blue jays", "trail blazers",
             "blue jackets", "red wings", "golden knights")


def enabled() -> bool:
    return bool(getattr(settings, "game_odds", False)) and bool(settings.polymarket_base)


def nickname(full: str) -> str:
    """"Philadelphia Eagles" -> "Eagles", "Boston Red Sox" -> "Red Sox": the
    word a market names a team by."""
    words = str(full or "").split()
    if len(words) >= 2 and " ".join(words[-2:]).lower() in _TWO_WORD:
        return " ".join(words[-2:])
    return words[-1] if words else ""


def _key(home: str, away: str) -> tuple:
    return (str(home or "").strip().lower(), str(away or "").strip().lower())


def _listed(value) -> list:
    import live_sources

    return live_sources._listed(value)  # noqa: SLF001 - the one reader of Polymarket's lists


def _number(text: str) -> str:
    found = re.search(r"[+-]?\d+(?:\.\d+)?", text or "")
    return found.group(0) if found else ""


#: A market on part of a game, not the whole of it.
_PART_OF_GAME = re.compile(
    r"\b(?:1h|2h|[1-4]q|q[1-4]|1st|2nd|3rd|4th|first|second|third|fourth|half|"
    r"halftime|quarter|period|inning|innings|f5)\b")

#: The slug prefix Polymarket names each swept league by (`balldontlie_scores.
#: SWEPT`). A league missing here is never priced: its events cannot be told
#: from another league's.
SLUG_LEAGUE = {"nfl": "nfl", "nba": "nba", "mlb": "mlb", "nhl": "nhl",
               "wnba": "wnba", "ncaaf": "cfb", "ncaab": "cbb", "epl": "epl",
               "ucl": "ucl", "laliga": "lal", "bundesliga": "bun"}

#: How far an event's date may be from the game's: a US night game's UTC
#: day is the day after its slug's local one.
DAY_SLACK = 1


def moneyline(price: float) -> str:
    """A side's chance as an American moneyline (§913, the owner 12.14.26:
    "The moneyline for each team should be under the logo"): 0.71 ->
    "-245", 0.29 -> "+245", an even 0.5 -> "+100". Polymarket's price is
    the chance itself, so this is a conversion, never a sportsbook's line."""
    p = float(price)
    if not 0.0 < p < 1.0:
        return ""
    if p > 0.5:
        return f"-{round(100 * p / (1 - p))}"
    return f"+{round(100 * (1 - p) / p)}"


def parse_event(event: dict, home: str, away: str) -> dict:
    """`{favourite, win_percent, spread, total}` (each optional) from one
    Polymarket game event; {} when it holds nothing recognisable. Since
    §913 also each side's moneyline (`home_moneyline`, `away_moneyline`),
    the spread's side and points (`spread_side` "home"/"away",
    `spread_points` "-3.5") and the total's number (`total_points`), so a
    card can say them in its own short names."""
    if not isinstance(event, dict):
        return {}
    names = {nickname(home).lower(), nickname(away).lower()} - {""}
    home_nick, away_nick = nickname(home).lower(), nickname(away).lower()

    def side_of(team: str) -> str:
        team = team.lower()
        if home_nick and home_nick in team and not (away_nick and away_nick in team):
            return "home"
        if away_nick and away_nick in team and not (home_nick and home_nick in team):
            return "away"
        return ""
    out: dict = {}
    # **The game's main line, not the first one listed** (§916): Polymarket
    # lists a ladder of spreads (each side at -1.5, -2.5, -3.5) and of
    # totals (O/U 2.5 ... 9.5) for one game, and the first in its list was
    # taken - an NHL card read "O/U 4.5" with the Over at 94%. The line a
    # book would quote is the one the market prices nearest even, so each
    # ladder keeps its rung nearest 50%.
    spreads: list = []   # (distance from even, team said, points)
    totals: list = []    # (distance from even, number)
    for market in event.get("markets") or []:
        if not isinstance(market, dict) or market.get("closed"):
            continue
        question = str(market.get("question") or market.get("groupItemTitle") or "").strip()
        lower = question.lower()
        outcomes = [str(o) for o in _listed(market.get("outcomes"))]
        try:
            prices = [float(p) for p in _listed(market.get("outcomePrices"))]
        except (TypeError, ValueError):
            continue
        if len(outcomes) != 2 or len(prices) != 2 or not all(0.0 < p < 1.0 for p in prices):
            continue
        if _PART_OF_GAME.search(lower):
            # A half's, quarter's, period's or inning's line (review): never
            # the game's.
            continue
        if "spread" in lower:
            team = re.search(r"spread:?\s*(.+?)\s*\(\s*([+-]?\d+(?:\.\d+)?)\s*\)", question, re.I)
            if team:
                # The named team's own price: the outcome that names it, else
                # the first (Polymarket lists the named side first).
                named = nickname(team.group(1)).lower() or team.group(1).lower()
                at = next((i for i, o in enumerate(outcomes) if named in o.lower()), 0)
                spreads.append((abs(prices[at] - 0.5), team.group(1), team.group(2)))
            continue
        if "o/u" in lower or "total" in lower:
            number = _number(question.split(":")[-1])
            if number:
                over = next((i for i, o in enumerate(outcomes) if o.lower().startswith("over")), 0)
                totals.append((abs(prices[over] - 0.5), number))
            continue
        sides = [o.lower() for o in outcomes]
        if "win_percent" not in out and all(any(n in s for n in names) for s in sides):
            best = 0 if prices[0] >= prices[1] else 1
            out["favourite"] = nickname(outcomes[best]) or outcomes[best]
            out["win_percent"] = round(prices[best] * 100)
            for outcome, price in zip(outcomes, prices):
                side = side_of(outcome)
                if side:
                    out[f"{side}_moneyline"] = moneyline(price)
    if spreads:
        _, team, points = min(spreads, key=lambda s: s[0])
        out["spread"] = f"{nickname(team) or team} {points}"
        side = side_of(team)
        if side:
            out["spread_side"], out["spread_points"] = side, points
    if totals:
        _, number = min(totals, key=lambda t: t[0])
        out["total"] = f"O/U {number}"
        out["total_points"] = number
    return out


def _event_day(event: dict) -> Optional[date]:
    """The day an event's game is played: its start time when it carries
    one, else the date in its slug ("nfl-phi-dal-2026-12-07")."""
    for key in ("gameStartTime", "startTime", "eventDate"):
        text = str(event.get(key) or "").strip()
        if text:
            try:
                return datetime.fromisoformat(text.replace("Z", "+00:00")[:25]).date()
            except ValueError:
                try:
                    return date.fromisoformat(text[:10])
                except ValueError:
                    pass
    found = re.search(r"(\d{4}-\d{2}-\d{2})", str(event.get("slug") or ""))
    if found:
        try:
            return date.fromisoformat(found.group(1))
        except ValueError:
            return None
    return None


def _best_event(events: list, home: str, away: str, league: str = "",
                day: str = "") -> Optional[dict]:
    """This game's event: both nicknames in its title, its slug naming
    `league`, and its date nearest `day` (`YYYY-MM-DD`) and within
    `DAY_SLACK`. None when no event says both - never a guess."""
    want = [nickname(home).lower(), nickname(away).lower()]
    prefix = SLUG_LEAGUE.get(str(league or "").lower(), "")
    try:
        on = date.fromisoformat(str(day or "")[:10])
    except ValueError:
        on = None
    if not all(want) or not prefix or on is None:
        return None
    best, gap = None, None
    for event in events or []:
        if not isinstance(event, dict) or event.get("closed"):
            continue
        title = str(event.get("title") or "").lower()
        if not all(w in title for w in want):
            continue
        if not str(event.get("slug") or "").lower().startswith(prefix + "-"):
            continue
        when = _event_day(event)
        if when is None:
            continue
        apart = abs((when - on).days)
        if apart <= DAY_SLACK and (gap is None or apart < gap):
            best, gap = event, apart
    return best


async def refresh(games: list, now: Optional[float] = None) -> int:
    """Ask Polymarket about `games` (`[(home, away, league, day), ...]`:
    full names, the sweep's league key and the UTC day, not started) whose
    prices are older than `ODDS_SECONDS`. Returns how many it asked. Never
    raises: a failure is recorded and the card shows no odds."""
    if not enabled():
        return 0
    import live_sources

    now = time.time() if now is None else now
    asked = 0
    for home, away, league, day in games:
        key = _key(home, away)
        held = ODDS.get(key)
        if held and now - held["at"] < ODDS_SECONDS:
            continue
        if asked >= MAX_PER_SWEEP:
            break
        asked += 1
        try:
            data = await live_sources._json(  # noqa: SLF001 - Polymarket's one reader
                f"{settings.polymarket_base}/public-search", {},
                {"q": f"{nickname(home)} {nickname(away)}", "limit_per_type": 5,
                 "events_status": "active", "keep_closed_markets": 0},
                settings.live_timeout_seconds)
        except Exception as exc:  # noqa: BLE001 - recorded below
            log.info("game odds: Polymarket did not answer for %s vs %s: %s", home, away, exc)
            ODDS[key] = {"at": now, "odds": {}}
            continue
        events = data.get("events") if isinstance(data, dict) else []
        event = _best_event(events or [], home, away, league, day)
        ODDS[key] = {"at": now, "odds": parse_event(event, home, away) if event else {}}
    return asked


def for_game(home: str, away: str, now: Optional[float] = None) -> dict:
    """The held prices for one game, with `as_of` and `source`; {} when none
    or too old. Memory only."""
    now = time.time() if now is None else now
    held = ODDS.get(_key(home, away))
    if not held or not held.get("odds") or now - held["at"] > ODDS_MAX_AGE:
        return {}
    return dict(held["odds"], as_of=round(held["at"], 1), source="Polymarket")
