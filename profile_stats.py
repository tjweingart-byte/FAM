"""yourFAM's two tabs, Listening and Rankings (PROBLEMS.md §727).

The owner's picks from the round-five deck: **Listening** is the ring of
sound - your categories, your #1 subject, minutes, stories heard and your
streak - with a bar per category (L1) that opens one category's subjects
when tapped (L2). **Rankings** is where you stand: among everyone on FAM,
among the people you follow, within each category you listen to, and whose
taste is closest to yours among the people you follow (R2).

Everything here is read off what the stores hold and nothing is invented
(`[op-profile-hub]`, "the hub still invents nothing"):

* a **story** is a heard listen (`heard_listens`, §433) - past its threshold
  or finished, never a tap - counted once per episode, at its latest
  hearing;
* its **category** is the heading of the tags its play was logged with,
  which is the episode's one category (`app._episode_category`, §209), and
  its **subject** the most specific of those tags;
* **minutes** are the audio the player reported advancing (`listen_time`,
  §727), which nothing measured before, so they count from the day it
  shipped and say so (`minutes_since`);
* the **streak** is consecutive days with something heard or listened to,
  UTC days, as `heard_days` keeps them (§639).

Only the listener's **own** page draws this: what somebody has listened to
is theirs (`[op-friend-profile]`). The comparisons read other listeners only
as a count beside one's own, and the people you follow who are in private
mode are left out of every comparison and every match (`[private-mode]`).
No model call, nothing on the generation path.
"""
from __future__ import annotations

import math
import threading
import time
from typing import Iterable, Optional

import topics

#: The tabs' time toggle: a rolling week, a rolling 30 days, everything.
PERIODS: dict[str, Optional[float]] = {
    "week": 7 * 86400.0,
    "month": 30 * 86400.0,
    "all": None,
}
PERIOD_WORDS = {"week": "the last 7 days", "month": "the last 30 days",
                "all": "all time"}
DEFAULT_PERIOD = "month"

#: Subjects shown under one category when it is opened (L2).
SUBJECTS_SHOWN = 4
#: A ranking within a field smaller than this is not a ranking - "top 50%
#: of two listeners" says nothing - so it is sent without a percentile and
#: the page says how few there are.
MIN_FIELD = 3
#: Taste matches shown, and how many followed people are compared at most.
MATCHES_SHOWN = 3
MATCH_CANDIDATES = 60
#: How long the whole-of-FAM tallies are kept before being read again. Not
#: dropped by each new play - that happens every few seconds on a live
#: server - but dropped at once by a wipe or an account deleted
#: (`topics._WIPE_GEN`), so nothing erased is still ranked against.
FIELD_TTL = 300.0

_FIELD_LOCK = threading.Lock()
_FIELD: dict[tuple, tuple[float, dict]] = {}


def period_of(value: str) -> str:
    value = (value or "").strip().lower()
    return value if value in PERIODS else DEFAULT_PERIOD


def since_for(period: str, now: float) -> float:
    span = PERIODS.get(period_of(period))
    return 0.0 if span is None else now - span


def top_percent(mine: float, others: Iterable[float]) -> Optional[int]:
    """"Top N%" for `mine` among itself and `others`: the share of the field
    at or above it, rounded up. None when there is nothing of one's own to
    rank (no listening is never "bottom 100%")."""
    if mine <= 0:
        return None
    others = list(others)
    ahead = sum(1 for o in others if o > mine)
    return max(1, math.ceil(100.0 * (ahead + 1) / (len(others) + 1)))


def _label(tag: str) -> str:
    """What a listener reads for one tag: a facet's word, a node's label,
    else the tag tidied (the same answer as `topics.taste_tree`)."""
    if tag in topics.TAG_LABELS:
        return topics.TAG_LABELS[tag]
    try:
        node = topics.category_tree().get(tag)
    except Exception:  # noqa: BLE001 - a label is never worth a failure
        node = None
    if node is not None and getattr(node, "label", ""):
        return node.label
    return tag.replace("-", " ").title()


def _depth(tag: str) -> int:
    try:
        return len(topics.category_tree().ancestors(tag))
    except Exception:  # noqa: BLE001
        return 0


def file_story(tags: Iterable[str]) -> tuple[str, str]:
    """(category, subject) for one heard story from its logged tags: the
    first tag's heading, and the most specific tag under that heading ("" when
    the story was filed only under the heading itself)."""
    tags = [t for t in tags if t]
    category = ""
    for tag in tags:
        category = topics._root_facet(tag)
        if category:
            break
    if not category:
        return "", ""
    under = [t for t in tags if t != category and topics._root_facet(t) == category]
    if not under:
        return category, ""
    return category, max(under, key=lambda t: (_depth(t), -under.index(t)))


def _filed(store, since: float, user_id: str = "") -> dict[str, list[tuple[str, str]]]:
    """user -> [(category, subject)] for every heard story from `since`."""
    tags = store.played_tags(since, user_id=user_id)
    out: dict[str, list[tuple[str, str]]] = {}
    for user, question in store.heard_questions(since, user_id=user_id):
        out.setdefault(user, []).append(file_story(tags.get((user, question), ())))
    return out


def _field(store, period: str, now: float) -> dict:
    """Every listener's story count, overall and per category, for one
    period - the field the Rankings tab ranks against. Kept `FIELD_TTL` and
    dropped when the log changes, because it reads the whole period's log."""
    gen = topics._WIPE_GEN.get(store.path, 0)
    key = (store.path, gen, period_of(period))
    with _FIELD_LOCK:
        hit = _FIELD.get(key)
        if hit and now - hit[0] < FIELD_TTL:
            return hit[1]
    filed = _filed(store, since_for(period, now))
    totals = {u: len(rows) for u, rows in filed.items()}
    by_category: dict[str, dict[str, int]] = {}
    for user, rows in filed.items():
        for category, _subject in rows:
            if category:
                row = by_category.setdefault(category, {})
                row[user] = row.get(user, 0) + 1
    field = {"totals": totals, "by_category": by_category}
    with _FIELD_LOCK:
        for old in [k for k in _FIELD if k[0] == store.path and k[1] != gen]:
            _FIELD.pop(old, None)
        _FIELD[key] = (now, field)
    return field


def reset() -> None:
    """Forget the kept fields (tests; a wipe changes `_CROWD_GEN`)."""
    with _FIELD_LOCK:
        _FIELD.clear()


def streaks(days: list[int], today: int) -> tuple[int, int]:
    """(current, longest) runs of consecutive days. The current run may end
    yesterday: a streak is not broken until a whole day passes without."""
    if not days:
        return 0, 0
    longest = run = 1
    for a, b in zip(days, days[1:]):
        run = run + 1 if b == a + 1 else 1
        longest = max(longest, run)
    current = 0
    if days[-1] >= today - 1:
        current = 1
        for a, b in zip(reversed(days[:-1]), reversed(days[1:])):
            if b != a + 1:
                break
            current += 1
    return current, longest


def listening(store, user_id: str, period: str, now: Optional[float] = None) -> dict:
    """The Listening tab: minutes, stories, streak, categories, #1 subject."""
    now = time.time() if now is None else now
    period = period_of(period)
    since = since_for(period, now)
    mine = _filed(store, since, user_id=user_id).get(user_id, [])
    counts: dict[str, int] = {}
    subjects: dict[str, dict[str, int]] = {}
    for category, subject in mine:
        if not category:
            continue
        counts[category] = counts.get(category, 0) + 1
        if subject:
            row = subjects.setdefault(category, {})
            row[subject] = row.get(subject, 0) + 1
    filed_total = sum(counts.values())
    categories = []
    for category, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        subs = sorted(subjects.get(category, {}).items(), key=lambda kv: (-kv[1], kv[0]))
        categories.append({
            "id": category,
            "label": _label(category),
            "stories": n,
            "share": round(100.0 * n / filed_total) if filed_total else 0,
            "subjects": [{"id": s, "label": _label(s), "stories": c}
                         for s, c in subs[:SUBJECTS_SHOWN]],
        })
    every = [(s, c, cat) for cat, row in subjects.items() for s, c in row.items()]
    top = max(every, key=lambda x: (x[1], x[0]), default=None)
    days = store.listen_days(user_id)
    current, longest = streaks(days, topics.heard_day(now))
    measured = store.listen_measured_since(user_id)
    return {
        "period": period,
        "period_words": PERIOD_WORDS[period],
        "minutes": int(store.listen_seconds(user_id, since) // 60),
        "minutes_since": measured,
        "stories": len(mine),
        "streak": current,
        "longest_streak": longest,
        "categories": categories,
        "unfiled": len(mine) - filed_total,
        "top_subject": ({"id": top[0], "label": _label(top[0]), "stories": top[1],
                         "category": top[2]} if top else None),
    }


def taste_match(a: dict[str, float], b: dict[str, float]) -> int:
    """How alike two taste profiles are, 0-100: the cosine of what each is
    positive about. Two listeners of the same team score above two who share
    only the heading, because `taste` weighs the specific subject most."""
    a = {k: v for k, v in a.items() if v > 0}
    b = {k: v for k, v in b.items() if v > 0}
    dot = sum(v * b.get(k, 0.0) for k, v in a.items())
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    if not na or not nb:
        return 0
    return round(100.0 * dot / (na * nb))


def rankings(store, user_id: str, period: str, follows: list[dict],
             now: Optional[float] = None) -> dict:
    """The Rankings tab. `follows` are the people this listener follows who
    may be compared at all - private mode, blocks and suspensions already
    taken out by the caller - each with `user_id`, `name`, `handle`, `avatar`."""
    now = time.time() if now is None else now
    period = period_of(period)
    field = _field(store, period, now)
    totals = field["totals"]
    mine = totals.get(user_id, 0)
    others = [n for u, n in totals.items() if u != user_id]

    def ranked(own: int, rest: list[int]) -> dict:
        size = len(rest) + 1
        out = {"field": size, "top": None}
        if own > 0 and size >= MIN_FIELD:
            out["top"] = top_percent(own, rest)
        return out

    follow_ids = [p["user_id"] for p in follows if p.get("user_id")]
    by_category = []
    for category, row in field["by_category"].items():
        own = row.get(user_id, 0)
        if not own:
            continue
        entry = ranked(own, [n for u, n in row.items() if u != user_id])
        entry.update({"id": category, "label": _label(category), "stories": own})
        by_category.append(entry)
    by_category.sort(key=lambda e: (e["top"] is None, e["top"] or 0, -e["stories"]))
    matches = []
    # Only somebody with a handle can be opened from the card, so only they
    # are matched ([no-dead-controls]).
    matchable = [p for p in follows if p.get("handle")][:MATCH_CANDIDATES]
    if matchable:
        me = topics.taste(store.for_user(user_id), now)
        for person in matchable:
            them = topics.taste(store.for_user(person["user_id"]), now)
            score = taste_match(me, them)
            if score > 0:
                matches.append({"name": person.get("name") or "",
                                "handle": person.get("handle") or "",
                                "avatar": person.get("avatar") or "",
                                "match": score})
        matches.sort(key=lambda m: -m["match"])
    return {
        "period": period,
        "period_words": PERIOD_WORDS[period],
        "stories": mine,
        "fam": ranked(mine, others),
        "follows": (ranked(mine, [totals.get(u, 0) for u in follow_ids])
                    if follow_ids else None),
        "follow_count": len(follow_ids),
        "categories": by_category,
        "matches": matches[:MATCHES_SHOWN],
    }
