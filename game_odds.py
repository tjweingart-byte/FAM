"""Polymarket's prices for today's games, for a sports card before kickoff.

PROBLEMS.md §741, the owner: "We have the poly market data. Let's add the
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
"""
from __future__ import annotations

import logging
import re
import time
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
#: The last failure, for /admin (`rule:failures-visible`); "" when none.
LAST_FAILURE = {"at": 0.0, "why": ""}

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


def parse_event(event: dict, home: str, away: str) -> dict:
    """`{favourite, win_percent, spread, total}` (each optional) from one
    Polymarket game event; {} when it holds nothing recognisable."""
    if not isinstance(event, dict):
        return {}
    names = {nickname(home).lower(), nickname(away).lower()} - {""}
    out: dict = {}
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
        if "spread" in lower:
            team = re.search(r"spread:?\s*(.+?)\s*\(\s*([+-]?\d+(?:\.\d+)?)\s*\)", question, re.I)
            if team and "spread" not in out:
                out["spread"] = f"{nickname(team.group(1)) or team.group(1)} {team.group(2)}"
            continue
        if "o/u" in lower or "total" in lower:
            number = _number(question.split(":")[-1])
            if number and "total" not in out:
                out["total"] = f"O/U {number}"
            continue
        sides = [o.lower() for o in outcomes]
        if "win_percent" not in out and all(any(n in s for n in names) for s in sides):
            best = 0 if prices[0] >= prices[1] else 1
            out["favourite"] = nickname(outcomes[best]) or outcomes[best]
            out["win_percent"] = round(prices[best] * 100)
    return out


def _best_event(events: list, home: str, away: str) -> Optional[dict]:
    want = [nickname(home).lower(), nickname(away).lower()]
    if not all(want):
        return None
    for event in events or []:
        if not isinstance(event, dict) or event.get("closed"):
            continue
        title = str(event.get("title") or "").lower()
        if all(w in title for w in want):
            return event
    return None


async def refresh(games: list, now: Optional[float] = None) -> int:
    """Ask Polymarket about `games` (`[(home, away), ...]`, full names, not
    started) whose prices are older than `ODDS_SECONDS`. Returns how many it
    asked. Never raises: a failure is recorded and the card shows no odds."""
    if not enabled():
        return 0
    import live_sources

    now = time.time() if now is None else now
    asked = 0
    for home, away in games:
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
            LAST_FAILURE.update(at=now, why=f"{type(exc).__name__}: {exc}")
            log.info("game odds: Polymarket did not answer for %s vs %s: %s", home, away, exc)
            ODDS[key] = {"at": now, "odds": {}}
            continue
        events = data.get("events") if isinstance(data, dict) else []
        event = _best_event(events or [], home, away)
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
