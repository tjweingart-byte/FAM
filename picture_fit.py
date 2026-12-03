"""How well the pictures served fit what their episodes were filed under
(PROBLEMS.md §749).

The categorisation audit (§209) measures how often the writer's category is
placed and agrees with the composer's; nothing measured the picture. The
picture audit found tiles and the player drawing different pictures for one
episode, tiles with no picture, and the picture path naming a subject other
than the episode's category - every one of which reached the owner as a
screenshot, never as a number. This is the number.

Every picture a surface serves is counted by:

* `surface` - `tile` (a rail or View more card), `player` (the card behind
  the player's title), `spread` (a repeat moved or blanked on one screen);
* `kind` - `own` (its node's own picture), `borrowed` (an ancestor's or a
  facet's), `none` (nothing drawn), and for `spread`, `moved` / `blanked`;
* `placed` - whether the episode's category was known (written, composed,
  or on the live track) rather than the picture read off the words;
* `overruled` - the picture is off the category's own branch (§282's named
  subject, or a word match on another branch);
* `keeps` - for the player opened from a tile: whether the tile's picture
  was on the written episode's branch (`yes`) or the player took another
  (`no`).

Counted in memory and added to `categories.db` at most every
`FLUSH_SECONDS` - a browse page draws dozens of tiles and must not write
per tile. `report` reads it back; `tools/categories_report.py --pictures`
prints it. A log: nothing ranks on it, and a wipe of the tree empties it.
Never raises.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Optional

log = logging.getLogger(__name__)

#: How often the counts in memory are added to the store.
FLUSH_SECONDS = 600.0

_LOCK = threading.Lock()
_COUNTS: dict[tuple, int] = {}
_FLUSHED_AT = time.monotonic()


def kind_of(found: Optional[dict]) -> str:
    """`own`, `borrowed` or `none` for a picker's answer."""
    if not found or not (found.get("url") or found.get("thumb")):
        return "none"
    return "borrowed" if found.get("fallback") else "own"


def note(surface: str, found: Optional[dict], category: str = "",
         shown: str = "", keeps: Optional[bool] = None) -> None:
    """Count one picture served on `surface`. `category` is the node the
    episode is filed under, when known; `keeps` the player's answer about
    the tile's picture (`thumbnails.on_branch`). Never raises."""
    try:
        found = found or {}
        category = category or found.get("category", "") or ""
        node = found.get("node", "") or ""
        overruled = False
        if category and node:
            import thumbnails

            overruled = not thumbnails.on_branch(node, category)
        placed = bool(category) or bool(found.get("placed"))
        mark = "" if keeps is None else ("yes" if keeps else "no")
        bump(surface, kind_of(found), placed, overruled, mark)
    except Exception:  # noqa: BLE001 - a count, never a picture
        log.exception("picture_fit: could not count a picture")


def bump(surface: str, kind: str, placed: bool = False,
         overruled: bool = False, keeps: str = "", n: int = 1) -> None:
    """Count `n` serves of one shape, and flush when due. Never raises."""
    try:
        key = (surface, kind, bool(placed), bool(overruled), keeps or "")
        with _LOCK:
            _COUNTS[key] = _COUNTS.get(key, 0) + int(n)
            due = time.monotonic() - _FLUSHED_AT >= FLUSH_SECONDS
        if due:
            flush()
    except Exception:  # noqa: BLE001
        log.exception("picture_fit: could not count")


def flush() -> int:
    """Add what is counted in memory to the store; how many serves. Never
    raises - a failed write keeps the counts for the next flush."""
    global _COUNTS, _FLUSHED_AT
    with _LOCK:
        counts, _COUNTS = _COUNTS, {}
        _FLUSHED_AT = time.monotonic()
    if not counts:
        return 0
    try:
        import topics

        if topics.category_tree().note_pictures(counts):
            return sum(counts.values())
    except Exception:  # noqa: BLE001
        log.exception("picture_fit: could not flush")
    with _LOCK:
        for key, n in counts.items():
            _COUNTS[key] = _COUNTS.get(key, 0) + n
    return 0


def pending() -> dict:
    """What is counted and not yet flushed. For tests and the report."""
    with _LOCK:
        return dict(_COUNTS)


def reset() -> None:
    global _COUNTS, _FLUSHED_AT
    with _LOCK:
        _COUNTS = {}
        _FLUSHED_AT = time.monotonic()


def _rate(part: int, whole: int) -> Optional[float]:
    return round(part / whole, 3) if whole else None


def report(since: float = 0.0) -> dict:
    """Per surface: how many pictures were served, and the share own,
    borrowed and none; placed and overruled; for the player, how often the
    tile's picture was kept or given up. Flushes first. Rates are None, not
    0, with nothing to measure."""
    flush()
    try:
        import topics

        rows = topics.category_tree().picture_rows(since)
    except Exception:  # noqa: BLE001
        log.exception("picture_fit: could not read")
        rows = []
    out: dict[str, dict] = {}
    for row in rows:
        s = out.setdefault(row["surface"], {
            "served": 0, "own": 0, "borrowed": 0, "none": 0, "moved": 0,
            "blanked": 0, "placed": 0, "overruled": 0, "kept": 0,
            "switched": 0})
        n = int(row["n"] or 0)
        s["served"] += n
        if row["kind"] in s:
            s[row["kind"]] += n
        if row["placed"]:
            s["placed"] += n
        if row["overruled"]:
            s["overruled"] += n
        if row["keeps"] == "yes":
            s["kept"] += n
        elif row["keeps"] == "no":
            s["switched"] += n
    for s in out.values():
        served = s["served"]
        s["rates"] = {k: _rate(s[k], served)
                      for k in ("own", "borrowed", "none", "placed",
                                "overruled")}
        asked = s["kept"] + s["switched"]
        s["rates"]["switched"] = _rate(s["switched"], asked)
    return out
