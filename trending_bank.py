"""The trending bank: Trending as an edition, built twice a day for everybody.

What it is (§139, at the owner's direction)
-------------------------------------------
Trending used to be read straight off the live story pool, which a GDELT
sweep refilled every fifteen minutes. From Render that sweep timed out on
every run - about thirty-two requests to a free service that asks for one
every five seconds, inside a forty-five second ceiling - so the rail said
"The live sources didn't answer in time" to everybody who opened myFAM.

So Trending is an **edition** now:

* **Built on a clock, not on a page load.** At 05:00 and 17:00 on the East
  Coast (`TRENDING_BANK_TIMEZONE`, `TRENDING_BANK_HOURS`), a named zone so the
  hour survives daylight saving.
* **From GNews and nothing else** (`gnews.py`), a keyed feed built for
  exactly this question. **There is no fallback source**, at the owner's
  direction: if GNews cannot answer, the plan is changed, not the source.
  A build that fails leaves the last edition on the row (for up to
  `TRENDING_BANK_MAX_AGE_HOURS`), is retried after
  `TRENDING_BANK_RETRY_SECONDS`, and says so on `/api/health`. And the live
  story pool never reaches this row - that inventory is Made for you's.
* **Ten stories** (`TRENDING_BANK_SIZE`), chosen by how widely the press is
  running them, and **ten episodes written ahead of the tap**, into the shared
  script cache under the exact key a myFAM tap computes (`pipeline.key_for`).
  A tap on a Trending tile is an ordinary cache hit, and once it has been
  played in a production voice its audio is kept too (§132), so the second
  listener costs nothing at all.
* **Shared by every listener.** One build, one set of episodes. What differs
  per listener is only what the rail already did: their country moves stories
  up, and a story they have heard comes back as a follow-up or not at all.

Where it departs from a rule, stated rather than buried
-------------------------------------------------------
**A bank episode keeps as long as its edition can be shown** (up to
`TRENDING_BANK_MAX_AGE_HOURS`, plus an hour), however fresh its evidence
had to be. `cache.ttl_for` would give a news episode fifteen minutes
(`CACHE_TTL_VOLATILE`), so ten episodes written at 5am would be gone before
anybody woke up. The owner asked for a bank that regenerates every twelve
hours, and an edition is a snapshot with a time on it - the same bargain a
morning paper makes. Two parts of §89 still hold: a script about a game in
progress is never kept (`live_status == "in_progress"`), and a question whose
answer is a *result* is never written ahead (`outcome_dependent`) - its tile
is still offered and the tap writes it, exactly as prefetch behaves.

The rest is the house style
---------------------------
* **Nothing on a request path builds anything.** The rail reads the last
  edition from SQLite (`topics`), memoised; a build is only ever the
  background loop's (`run_forever`) or the operator's (`tools/trending_bank.py`).
* **One builder per slot**, across workers and restarts: a slot is *claimed*
  in the database before anything is spent, and a claim that went quiet for
  twenty minutes is a crashed builder and may be taken over.
* **A new deployment does not wait for 5pm.** On boot, a slot with no edition
  is built at once, and a slot that failed for want of a key is retried as
  soon as there is one - which is what adding `GNEWS_KEY` on Render and
  redeploying amounts to.
* **An empty rail says which of its nothings it is** (`empty_reason`) - no
  key, a failed build, the first edition still being written - and never that
  nothing is happening in the world.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import sqlite3

import db as store_db
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Optional

import config
from config import as_minutes, settings
from paths import data_path

log = logging.getLogger(__name__)

GNEWS = "GNews"
#: The ledger lines of everything else that asks GNews (§848): counted
#: inside the same day's allowance, after Trending's reserve. A new asker
#: adds its line here, or it is outside the allowance again.
GNEWS_OUTSIDE = ("GNews watch",)

#: Build states in the database.
BUILDING = "building"
READY = "ready"
FAILED = "failed"

#: A claim this old with nothing finished is a crashed builder.
STALE_CLAIM_SECONDS = 20 * 60
#: How long a bank episode outlives the longest its edition can be shown
#: (`TRENDING_BANK_MAX_AGE_HOURS`), so a tap in the last minute still finds it.
EPISODE_GRACE_SECONDS = 3600
#: How long the "Start here" write-ahead's batch is waited for (§654): a
#: third of the grace, so a batch that does not end leaves the live fallback
#: at least twenty-five minutes (its briefs may have waited fifteen, §1038) before last slot's episodes expire and the cards lose their
#: names. Never longer than `EDITION_BATCH_WAIT_SECONDS`.
STARTUP_BATCH_WAIT_SECONDS = EPISODE_GRACE_SECONDS / 3
#: What a build cut short by a shutdown writes, so the next boot retries at once.
INTERRUPTED = "interrupted: the server stopped during the build"
#: How often a running server re-reads the edition, so a build finished by
#: another worker (or by `tools/trending_bank.py`) reaches every rail.
RELOAD_SECONDS = 60.0
#: At most this many stories from one GNews category in an edition, so a
#: busy day in one section cannot be the whole row. A cap on what is
#: available, never a quota: an edition short of variety is topped back up.
MAX_PER_SECTION = 3


# --------------------------------------------------------------------------
# The clock
# --------------------------------------------------------------------------
def zone():
    """The zone editions are scheduled in. UTC, loudly, if it cannot be read."""
    name = settings.trending_bank_timezone or "America/New_York"
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception as exc:  # noqa: BLE001 - a clock must never stop a boot
        log.error("trending bank: time zone %r is unavailable (%s); scheduling "
                  "in UTC instead. Install tzdata.", name, exc)
        return timezone.utc


def hours() -> list:
    """The build hours, sorted, deduplicated, and each a real hour."""
    out = set()
    for part in (settings.trending_bank_hours or "").split(","):
        try:
            hour = int(part.strip())
        except ValueError:
            continue
        if 0 <= hour <= 23:
            out.add(hour)
    return sorted(out) or [5, 17]


def _slots_around(now: float) -> list:
    tz = zone()
    local = datetime.fromtimestamp(now, tz)
    out = []
    for offset in (-1, 0, 1):
        day = (local + timedelta(days=offset)).date()
        for hour in hours():
            out.append(datetime(day.year, day.month, day.day, hour, tzinfo=tz))
    return sorted(out, key=lambda d: d.timestamp())


def last_slot(now: Optional[float] = None) -> datetime:
    """The most recent build time at or before `now`."""
    now = time.time() if now is None else now
    return [s for s in _slots_around(now) if s.timestamp() <= now][-1]


def next_slot(now: Optional[float] = None) -> datetime:
    """The next build time after `now`."""
    now = time.time() if now is None else now
    return [s for s in _slots_around(now) if s.timestamp() > now][0]


def slot_id(slot: datetime) -> str:
    return slot.isoformat(timespec="minutes")


# --------------------------------------------------------------------------
# The edition
# --------------------------------------------------------------------------
@dataclass
class Edition:
    """One build: the stories, the episodes, and how it was made."""

    slot: str
    built_at: float
    source: str
    stories: list = field(default_factory=list)
    #: story id -> {"status", "key", "dollars", "detail"}
    episodes: dict = field(default_factory=dict)
    detail: str = ""
    requests: int = 0
    minutes: int = 0

    def expired(self, now: Optional[float] = None) -> bool:
        now = time.time() if now is None else now
        return now - self.built_at > settings.trending_bank_max_age_hours * 3600

    def written(self) -> int:
        return sum(1 for e in self.episodes.values()
                   if e.get("status") in ("written", "cached"))

    def dollars(self) -> float:
        return round(sum(float(e.get("dollars") or 0.0)
                         for e in self.episodes.values()), 4)

    def to_json(self) -> str:
        return json.dumps({
            "slot": self.slot, "built_at": self.built_at, "source": self.source,
            "stories": [asdict(s) for s in self.stories],
            "episodes": self.episodes, "detail": self.detail, "requests": self.requests,
            "minutes": self.minutes,
        })

    @classmethod
    def from_json(cls, text: str) -> "Edition":
        import stories

        data = json.loads(text)
        return cls(
            slot=data["slot"], built_at=float(data["built_at"]),
            source=data.get("source", ""),
            stories=[_story(row, stories.Story) for row in data.get("stories", [])],
            episodes=data.get("episodes", {}) or {},
            detail=data.get("detail", ""),
            requests=int(data.get("requests", 0) or 0),
            minutes=as_minutes(data.get("minutes", 0) or 0),
        )

    def as_dict(self) -> dict:
        return {
            "slot": self.slot, "built_at": self.built_at, "source": self.source,
            "detail": self.detail,
            "stories": len(self.stories), "episodes_written": self.written(),
            "episodes": self.episodes, "dollars": self.dollars(),
            "requests": self.requests, "minutes": self.minutes,
            "titles": [s.title for s in self.stories],
        }


def _story(row: dict, cls):
    """A stored story back into a `stories.Story`, tuples and all."""
    known = {f for f in cls.__dataclass_fields__}
    row = {k: v for k, v in row.items() if k in known}
    for name in ("tags", "keywords", "anchors", "urls"):
        if name in row:
            row[name] = tuple(row[name] or ())
    if "countries" in row:
        row["countries"] = tuple(tuple(pair) for pair in row["countries"] or ())
    return cls(**row)


# --------------------------------------------------------------------------
# Storage
# --------------------------------------------------------------------------
#: How long a built edition's row is kept (§763). The newest is what is read.
EDITIONS_KEEP_DAYS = 30

class BankStore:
    """Editions and the GNews request ledger, on the mounted disk."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = data_path("TRENDING_BANK_DB", "trending_bank.db", path)
        self._lock = threading.Lock()
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS editions (
                slot TEXT PRIMARY KEY, status TEXT NOT NULL,
                claimed_at REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                built_at REAL, source TEXT, detail TEXT, payload TEXT)""")
            db.execute("""CREATE TABLE IF NOT EXISTS spend (
                day TEXT NOT NULL, provider TEXT NOT NULL,
                n INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (day, provider))""")

    def _connect(self) -> sqlite3.Connection:
        db = store_db.connect(self.path, timeout=10, isolation_level=None)
        store_db.use_wal(db)
        return db

    def claim(self, slot: str, now: float, force: bool = False) -> bool:
        """Take the right to build `slot`. True for exactly one caller.

        A ready slot is never re-claimed unless `force`; a failed one only
        after `TRENDING_BANK_RETRY_SECONDS` unless `force`; a building one
        only once it has gone quiet (`STALE_CLAIM_SECONDS`) - **never by
        force**, because a live builder is spending GNews requests and ten
        episodes, and a second one beside it would spend them twice.
        """
        with self._lock, self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute("SELECT status, claimed_at FROM editions "
                                 "WHERE slot = ?", (slot,)).fetchone()
                if row is None:
                    db.execute("INSERT INTO editions (slot, status, claimed_at, "
                               "attempts) VALUES (?, ?, ?, 1)",
                               (slot, BUILDING, now))
                    db.execute("COMMIT")
                    return True
                status, claimed_at = row
                quiet = now - float(claimed_at or 0.0)
                allowed = (
                    (status == BUILDING and quiet >= STALE_CLAIM_SECONDS)
                    or (status == FAILED and (
                        force or quiet >= settings.trending_bank_retry_seconds))
                    or (status == READY and force))
                if not allowed:
                    db.execute("ROLLBACK")
                    return False
                db.execute("UPDATE editions SET status = ?, claimed_at = ?, "
                           "attempts = attempts + 1 WHERE slot = ?",
                           (BUILDING, now, slot))
                db.execute("COMMIT")
                return True
            except Exception:
                db.execute("ROLLBACK")
                raise

    def touch(self, slot: str, now: float) -> None:
        """A builder saying it is still alive, so a long build is not taken
        over as a crashed one halfway through."""
        with self._lock, self._connect() as db:
            db.execute("UPDATE editions SET claimed_at = ? WHERE slot = ? "
                       "AND status = ?", (now, slot, BUILDING))

    def finish(self, edition: Edition) -> None:
        with self._lock, self._connect() as db:
            db.execute("UPDATE editions SET status = ?, built_at = ?, source = ?, "
                       "detail = ?, payload = ? WHERE slot = ?",
                       (READY, edition.built_at, edition.source, edition.detail,
                        edition.to_json(), edition.slot))

    def done(self, slot: str, now: float, detail: str) -> None:
        """A slot with no edition to show finished: the startup questions'
        (`write_startup`). `latest` never reads it - it has no payload."""
        with self._lock, self._connect() as db:
            db.execute("UPDATE editions SET status = ?, built_at = ?, detail = ?"
                       " WHERE slot = ?", (READY, now, detail[:500], slot))

    def fail(self, slot: str, detail: str) -> None:
        """Record a failed build. A slot that already has an edition keeps it:
        a forced rebuild that failed (`tools/trending_bank.py --build`) must
        not take down what the rail was showing."""
        with self._lock, self._connect() as db:
            db.execute("UPDATE editions SET status = CASE WHEN payload IS NULL "
                       "THEN ? ELSE ? END, detail = ? WHERE slot = ?",
                       (FAILED, READY, detail[:500], slot))

    def status(self, slot: str) -> Optional[dict]:
        with self._connect() as db:
            row = db.execute("SELECT status, claimed_at, attempts, built_at, "
                             "source, detail FROM editions WHERE slot = ?",
                             (slot,)).fetchone()
        if row is None:
            return None
        keys = ("status", "claimed_at", "attempts", "built_at", "source", "detail")
        return dict(zip(keys, row))

    def latest(self) -> Optional[Edition]:
        with self._connect() as db:
            # Any row with a finished edition in it, whatever its status: a
            # slot being rebuilt is BUILDING with its old edition still in
            # `payload`, and the rail keeps showing that until the new one
            # replaces it. Only `finish` writes a payload.
            row = db.execute("SELECT payload FROM editions WHERE payload IS NOT "
                             "NULL ORDER BY built_at DESC LIMIT 1").fetchone()
        if row is None or not row[0]:
            return None
        try:
            return Edition.from_json(row[0])
        except Exception as exc:  # noqa: BLE001 - a bad row is not an outage
            log.error("trending bank: the latest edition could not be read: %s",
                      exc)
            return None

    def latest_built_at(self) -> float:
        with self._connect() as db:
            row = db.execute("SELECT MAX(built_at) FROM editions WHERE "
                             "payload IS NOT NULL").fetchone()
        return float(row[0] or 0.0) if row else 0.0

    def spend(self, provider: str, limit: int, now: Optional[float] = None) -> bool:
        """Count one request against today's ceiling. False once it is spent."""
        day = _utc_day(now)
        with self._lock, self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT n FROM spend WHERE day = ? AND provider = ?",
                             (day, provider)).fetchone()
            used = int(row[0]) if row else 0
            if limit and used >= limit:
                db.execute("ROLLBACK")
                return False
            db.execute("INSERT INTO spend (day, provider, n) VALUES (?, ?, 1) "
                       "ON CONFLICT(day, provider) DO UPDATE SET n = spend.n + 1",
                       (day, provider))
            db.execute("COMMIT")
            return True

    def spent(self, provider: str, now: Optional[float] = None) -> int:
        with self._connect() as db:
            row = db.execute("SELECT n FROM spend WHERE day = ? AND provider = ?",
                             (_utc_day(now), provider)).fetchone()
        return int(row[0]) if row else 0

    def prune(self, now: Optional[float] = None) -> int:
        """Drop editions claimed more than `EDITIONS_KEEP_DAYS` ago (§763):
        each holds its whole page or report, two a day, and only the newest
        is ever read - so the newest two stay whatever their age. How many
        went; never raises."""
        cut = (time.time() if now is None else now) - EDITIONS_KEEP_DAYS * 86400.0
        try:
            with self._lock, self._connect() as db:
                return int(db.execute(
                    "DELETE FROM editions WHERE claimed_at < ? AND slot NOT IN"
                    " (SELECT slot FROM editions ORDER BY claimed_at DESC LIMIT 2)",
                    (cut,)).rowcount or 0)
        except Exception:  # noqa: BLE001 - tidying is never an outage
            log.exception("could not prune old editions")
            return 0

    def clear(self) -> int:
        with self._lock, self._connect() as db:
            n = db.execute("SELECT COUNT(*) FROM editions").fetchone()[0]
            db.execute("DELETE FROM editions")
        return int(n)


def _utc_day(now: Optional[float] = None) -> str:
    return datetime.fromtimestamp(time.time() if now is None else now,
                                  timezone.utc).strftime("%Y-%m-%d")


_STORE: Optional[BankStore] = None
_CURRENT: Optional[Edition] = None
_LOADED_AT = 0.0
_LOADED_BUILT_AT = -1.0
_BUILDING = False
#: What the last build attempt in this process said, for `empty_reason`.
_LAST_ATTEMPT: dict = {}


def store() -> BankStore:
    global _STORE
    if _STORE is None:
        _STORE = BankStore()
    return _STORE


def reset(bank_store: Optional[BankStore] = None) -> None:
    """Forget everything in memory. For tests, and after a wipe."""
    global _STORE, _CURRENT, _LOADED_AT, _LOADED_BUILT_AT, _BUILDING
    _STORE = bank_store
    _CURRENT = None
    _LOADED_AT = 0.0
    _LOADED_BUILT_AT = -1.0
    _BUILDING = False
    _LAST_ATTEMPT.clear()


def _exists() -> bool:
    """Whether a bank database is there to read, without creating one.

    The rail asks on every myFAM draw, and a read must not be what creates a
    database - in a test, a preview build or a laptop that never built an
    edition, that would be a stray file and a lie about there being a bank.
    """
    if _STORE is not None:
        return True
    try:
        return store_db.has_tables(data_path("TRENDING_BANK_DB", "trending_bank.db"))
    except Exception:  # noqa: BLE001
        return False


def current(now: Optional[float] = None) -> Optional[Edition]:
    """The edition the rail shows, or None. Never builds; cheap to call."""
    global _CURRENT, _LOADED_AT, _LOADED_BUILT_AT
    if not settings.trending_bank:
        return None
    now = time.time() if now is None else now
    if now - _LOADED_AT >= RELOAD_SECONDS:
        if not _exists():
            return None
        try:
            built_at = store().latest_built_at()
            if built_at != _LOADED_BUILT_AT:
                _CURRENT = store().latest()
                _LOADED_BUILT_AT = built_at
        except Exception as exc:  # noqa: BLE001 - a read never breaks a page
            log.warning("trending bank: could not read the edition: %s", exc)
        _LOADED_AT = now
    if _CURRENT is None or _CURRENT.expired(now):
        return None
    return _CURRENT


def stories_now(now: Optional[float] = None) -> list:
    """The current edition's stories, unexpired. `[]` means Trending is
    empty - never that the pool should stand in (§139)."""
    edition = current(now)
    if edition is None:
        return []
    now = time.time() if now is None else now
    return [s for s in edition.stories if not s.expired(now)]


def edition_in_memory(now: Optional[float] = None) -> Optional[Edition]:
    """The edition this process already holds, unexpired, or None - never
    a read of the store (`stories_in_memory`'s rule)."""
    edition = _CURRENT
    now = time.time() if now is None else now
    if edition is None or edition.expired(now):
        return None
    return edition


def stories_in_memory(now: Optional[float] = None) -> list:
    """The edition this process already holds, unexpired - never a read of
    the store, for code on a listener's path that must not wait on one
    (Nando, §376). `[]` when nothing is held yet; `stories_now` reloads."""
    edition = _CURRENT
    now = time.time() if now is None else now
    if edition is None or edition.expired(now):
        return []
    return [s for s in edition.stories if not s.expired(now)]


def empty_reason(now: Optional[float] = None) -> str:
    """What Trending says when it has nothing to show. One sentence per cause.

    Read from the database and the edition rather than from this process, so
    a restart, or a failure another worker hit, still gets the right one.
    """
    import gnews

    now = time.time() if now is None else now
    if current(now) is not None:
        # There is an edition; this listener has heard every story in it.
        nxt = next_slot(now)
        hour = nxt.strftime("%I %p").lstrip("0")
        return (f"You've heard everything trending in this edition. The next "
                f"one arrives at {hour} {nxt.tzname() or ''}".rstrip() + ".")
    if not gnews.available()[0]:
        return "FAM isn't connected to a live news source yet."
    if _BUILDING:
        return "Today's trending stories are being put together now."
    try:
        row = store().status(slot_id(last_slot(now))) if _exists() else None
    except Exception:  # noqa: BLE001 - a sentence never breaks a page
        row = None
    if row and row.get("status") == FAILED:
        return "Couldn't reach the news source for this edition. Trying again shortly."
    return "Today's trending stories are being put together now."


# --------------------------------------------------------------------------
# Collecting: GNews first
# --------------------------------------------------------------------------
def _country_of(article) -> str:
    """The publisher country, else the country feed that found it."""
    import stories

    code = (getattr(article, "country", "") or "").lower()
    if not code and str(getattr(article, "feed", "")).startswith("country:"):
        code = article.feed.split(":", 1)[1]
    return stories.ISO_COUNTRIES.get(code, code)


_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'\-]*")


def search_words(headline: str, limit: int = 4) -> str:
    """The words to search GNews for, to count how widely a story runs.

    Names first - capitalised words that are not the headline's first word -
    because a story's people and places are what every outlet shares, then
    the longest remaining words. In a Title Case headline every word is
    capitalised and says nothing, so there it is longest first throughout.
    Plain words only: GNews reads punctuation as syntax, and a stray quote is
    a 400.
    """
    import news_clusters

    words = _WORD.findall(headline or "")
    stop = news_clusters.STOPWORDS
    seen: set = set()
    kept = []
    for i, word in enumerate(words):
        word = word.strip("'-")
        low = word.lower()
        if len(low) < 3 or low in stop or low in seen or low.isdigit():
            continue
        seen.add(low)
        kept.append((i, word))
    later = [w for i, w in kept if i > 0]
    title_case = len(later) >= 3 and all(w[0].isupper() for w in later)
    names = [] if title_case else [w for i, w in kept if i > 0 and w[0].isupper()]
    rest = sorted((w for _i, w in kept if w not in names), key=len, reverse=True)
    return " ".join((names + rest)[:limit])


#: How many names pin one story (`anchors_of`).
MAX_ANCHORS = 4


def anchors_of(group) -> tuple:
    """The names a story's headlines share, as the press spells them.

    What pins the episode to the event (`stories.pin_query`): the people,
    organisations and places - a capitalised word that is not a headline's
    first - that at least a third of the group's headlines use, the same
    share `news_clusters` calls the group's core. Most shared first, then in
    the order the leading headline says them. A Title Case headline
    capitalises every word and says nothing about which are names, so it is
    read only when no headline is in sentence case, and then only its words
    the group shares. Names only, never a headline: a headline can carry a
    result, and these go into the query research searches from.
    """
    import news_clusters

    titles = [group.headline()] + [t for t in group.titles
                                   if t != group.headline()]
    stop = news_clusters.STOPWORDS

    def capitalised(title: str, first: bool = False) -> list:
        words = _WORD.findall(title.replace("\u2019s", "").replace("'s", ""))
        out = []
        for i, word in enumerate(words):
            word = word.strip("'-")
            if ((i == 0 and not first) or len(word) < 2
                    or word.lower() in stop or word.isdigit()):
                continue
            if word[0].isupper():
                out.append(word)
        return out

    def title_case(title: str) -> bool:
        later = [w for w in _WORD.findall(title)[1:]
                 if len(w) > 3 and w.lower() not in stop]
        return len(later) >= 2 and all(w[0].isupper() for w in later)

    sentence_case = [t for t in titles if not title_case(t)]
    readable = sentence_case or titles
    need = max(1.0, news_clusters.CORE_SHARE * len(readable))
    counts: dict = {}
    spelling: dict = {}
    order: dict = {}
    for title in readable:
        for word in dict.fromkeys(capitalised(title, not sentence_case)):
            low = word.lower()
            counts[low] = counts.get(low, 0) + 1
            spelling.setdefault(low, word)
            order.setdefault(low, len(order))
    if not sentence_case:
        # Title case throughout: only the words the group holds in common,
        # and one word at a time - every word is capitalised, so a run of
        # them is the whole headline, not a name.
        core = group.core() or set(group.keywords())
        counts = {w: n for w, n in counts.items()
                  if news_clusters._stem(w) in core}
    kept = [w for w, n in counts.items() if n >= need]
    kept.sort(key=lambda w: (-counts[w], order[w]))
    # Whole names, not their words: "Fury" is said as "Tyson Fury" somewhere,
    # and "League" only ever as "Premier League". Each kept word becomes the
    # longest run of capitalised words any readable headline says it in.
    runs = [run for title in sentence_case for run in _runs(title, stop)]
    out: list = []
    covered: set = set()
    for low in kept:
        if low in covered:
            continue
        holding = [r for r in runs if low in (w.lower() for w in r)]
        best = max(holding, key=len) if holding else (spelling[low],)
        covered.update(w.lower() for w in best)
        name = " ".join(best)
        if name not in out:
            out.append(name)
        if len(out) >= MAX_ANCHORS:
            break
    return tuple(out)


def _runs(title: str, stop) -> list:
    """Consecutive capitalised words in a headline - its multi-word names.
    A headline's first word counts only as the start of a longer run, since
    sentence case capitalises it whatever it is."""
    words = [w.strip("'-") for w in
             _WORD.findall(title.replace("\u2019s", "").replace("'s", ""))]
    out, run, start = [], [], 0
    for i, word in enumerate(words + [""]):
        if (word and len(word) >= 2 and word[0].isupper()
                and word.lower() not in stop and not word.isdigit()):
            if not run:
                start = i
            run.append(word)
            continue
        if run and (start > 0 or len(run) >= 2):
            out.append(tuple(run))
        run = []
    return out


@dataclass
class _Candidate:
    group: object
    feeds: set
    best_rank: int
    sections: set
    coverage: int = 0
    countries: list = field(default_factory=list)

    def score(self) -> float:
        """Popularity: how widely it runs, how many feeds lead with it, how high.

        Log-scaled coverage so one story every outlet is running does not
        flatten the rest; feeds and position break the ties a count cannot.
        """
        return (math.log1p(max(self.coverage, self.group.outlets))
                + 0.5 * len(self.feeds)
                + 0.5 / (1 + self.best_rank))


async def gnews_signals(client, now: float, size: int) -> list:
    """What the press is leading with, as signals. Raises if GNews is down."""
    import gnews
    import news_clusters
    import stories

    articles: list = []
    asked = failed = 0
    last_error = ""
    feeds = ([("category", c) for c in gnews.categories()]
             + [("country", c) for c in gnews.countries()])
    for kind, value in feeds:
        asked += 1
        try:
            if kind == "category":
                articles += await client.top_headlines(category=value)
            else:
                articles += await client.top_headlines(country=value)
        except gnews.QuotaSpent as exc:
            last_error = str(exc)
            failed += 1
            break
        except gnews.GNewsError as exc:
            failed += 1
            last_error = str(exc)
            log.warning("trending bank: %s %s failed: %s", kind, value, exc)
            if exc.fatal:
                # A refused key, a spent plan or a rate limit refuses every
                # feed after it too, and each attempt is charged to the day.
                break
    if asked and failed == asked:
        raise gnews.GNewsError(last_error or "every GNews request failed")
    if not articles:
        return []

    by_url = {a.url: a for a in articles}
    groups = news_clusters.cluster(articles, scope_of=lambda a: a.feed,
                                   min_outlets=1)
    candidates = []
    for group in groups:
        members = [by_url[u] for u in group.urls if u in by_url]
        feeds_in = {a.feed for a in members}
        candidates.append(_Candidate(
            group=group, feeds=feeds_in,
            best_rank=min((a.rank for a in members), default=99),
            sections={f.split(":", 1)[1] for f in feeds_in
                      if f.startswith("category:")} or {"general"},
            countries=[_country_of(a) for a in members if _country_of(a)],
        ))
    candidates.sort(key=lambda c: (-c.score(), c.group.headline()))

    # How widely the leaders are really running: one search each, counted.
    since = datetime.fromtimestamp(now - 12 * 3600, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    for candidate in candidates[:max(0, settings.gnews_corroborate)]:
        words = search_words(candidate.group.headline())
        if not words:
            continue
        try:
            found = await client.search(words, since_iso=since,
                                        limit=settings.gnews_max_articles)
        except gnews.QuotaSpent:
            break
        except gnews.GNewsError as exc:
            log.info("trending bank: could not count coverage for %r: %s",
                     words, exc)
            if exc.fatal:
                break
            continue
        candidate.coverage = found.total
        candidate.countries += [_country_of(a) for a in found.articles
                                if _country_of(a)]
    candidates.sort(key=lambda c: (-c.score(), c.group.headline()))

    chosen = _varied(candidates, size)
    peak = max((c.score() for c in chosen), default=1.0) or 1.0
    at = datetime.fromtimestamp(now, timezone.utc)
    out = []
    for candidate in chosen:
        group = candidate.group
        headline = group.headline()
        titles = [headline] + [t for t in group.titles if t != headline]
        covered = max(candidate.coverage, group.outlets)
        said = (f"{covered} articles in the last 12 hours"
                + (f" across {len(candidate.feeds)} of the press's top-story "
                   "feeds" if len(candidate.feeds) > 1 else "")
                + ". What they are saying: "
                + "; ".join(t[:120] for t in titles[:4]))
        subject = headline[:140]
        out.append(stories.Signal(
            subject=subject, observation=said, domain=stories.ATTENTION,
            source=GNEWS, tags=_tags(" ".join(titles[:3])),
            strength=round(max(0.3, candidate.score() / peak), 3), as_of=at,
            url=group.urls[0] if group.urls else "",
            # Every corroborating article's address, so a tap searches the
            # outlets that ran the story beside the main search (§276) -
            # the hosts are used to look, never read to the writer.
            urls=tuple(group.urls),
            countries=stories.country_shares(candidate.countries),
            keywords=group.keywords(), coverage=covered,
            anchors=anchors_of(group),
            suggested_query=f"{subject}: what is happening and why it matters",
            suggested_angle=f"Leading the news, in {covered} articles today",
        ))
    return out


def _varied(candidates: list, size: int) -> list:
    """The top `size`, at most `MAX_PER_SECTION` from one section, topped up."""
    chosen, per = [], {}
    for c in candidates:
        section = sorted(c.sections)[0]
        if per.get(section, 0) >= MAX_PER_SECTION:
            continue
        per[section] = per.get(section, 0) + 1
        chosen.append(c)
        if len(chosen) >= size:
            return chosen
    for c in candidates:
        if len(chosen) >= size:
            break
        if c not in chosen:
            chosen.append(c)
    return chosen


def _tags(text: str) -> tuple:
    try:
        import story_sources

        return story_sources._tags(text)
    except Exception:  # noqa: BLE001 - tags are ranking sugar, never required
        return ()


async def collect(now: float, size: int, client=None) -> tuple:
    """Signals for an edition: `(signals, detail, requests)`. Never raises.

    GNews and nothing else. `signals` is empty when GNews is not configured,
    failed, or found nothing, and `detail` says which.
    """
    import gnews

    ok, why = gnews.available()
    if not ok:
        return [], why, 0
    client = client or gnews.Client(
        spend=lambda _endpoint: store().spend(
            GNEWS, gnews_trending_limit(now), now))
    try:
        signals = await gnews_signals(client, now, size)
    except Exception as exc:  # noqa: BLE001 - a failed build is reported, not raised
        log.warning("trending bank: GNews failed: %s", exc)
        return [], f"GNews failed: {exc}", getattr(client, "requests", 0)
    if not signals:
        return [], "GNews answered with no stories", client.requests
    return signals, f"GNews: {len(signals)} stories", client.requests


# --------------------------------------------------------------------------
# One day's GNews allowance, Trending's share first (§848)
# --------------------------------------------------------------------------
def gnews_outside_spent(now: Optional[float] = None) -> int:
    """Requests made today by everything but Trending."""
    return sum(store().spent(line, now) for line in GNEWS_OUTSIDE)


def gnews_room_outside(now: Optional[float] = None) -> int:
    """How many GNews requests everything **but** Trending may make today,
    in all: the day's allowance less what Trending is keeping - its reserve,
    or what it has already spent where that is more. The owner, 12.10: "We
    need to limit GNews use for anything outside of trending, there should
    be enough for trending everyday." Never negative."""
    allowance = int(settings.gnews_daily_requests)
    if allowance <= 0:
        return 10 ** 9  # 0 is "no ceiling", as `spend` reads it: nothing to share
    held = max(int(settings.gnews_trending_reserve), store().spent(GNEWS, now))
    return max(0, allowance - held)


def gnews_trending_limit(now: Optional[float] = None) -> int:
    """Trending's own ceiling today: the allowance less what the others
    have spent - which `gnews_room_outside` keeps from reaching the reserve,
    so this is never below it (while the allowance holds one)."""
    limit = int(settings.gnews_daily_requests)
    if limit <= 0:
        return limit  # 0 is "no ceiling", as `spend` reads it
    reserve = min(int(settings.gnews_trending_reserve), limit)
    return max(reserve, limit - gnews_outside_spent(now), 1)


# --------------------------------------------------------------------------
# Writing the episodes
# --------------------------------------------------------------------------
async def _start(story, generator, cache, minutes: int, rewrite: bool = False,
                 origin: str = "trending", lane=None):
    """Everything before the writer: `(plan, key, notes)`, or a result dict."""
    import episode_length
    import prefetch
    from pipeline import key_for
    from script_generator import ScriptNotes, plan_episode

    # Content-driven length for Trending and Start here
    # (rule:content-driven-length); the key is unchanged by it.
    plan = episode_length.apply_mode(plan_episode(story.query, minutes), origin)
    key = await key_for(plan, getattr(generator, "client", None))
    if not key:
        return {"status": "failed", "key": "", "detail": "no cache key"}
    if not rewrite and cache.get(key):
        return {"status": "cached", "key": key}
    notes = ScriptNotes()
    # Written ahead of every tap: the brief may take its time (§268).
    notes.ahead = True
    # What the story is already filed under, for Nando to start from (§372).
    if getattr(story, "category", ""):
        from agents import categorizer

        notes.category_prior = categorizer.Prior(story.category, "edition")
    # And its writer is the editions' own, when one is set (§269).
    notes.edition = True
    # A result is never written here, so it is asked about first (§1037).
    notes.stop_on_result = settings.edition_result_first
    notes.brief_lane = lane.seat() if lane is not None else None
    plan = await generator.understand(plan, notes)
    # A name that means two things the story did not settle (§426).
    import script_generator

    if script_generator.ambiguous_readings(plan, notes)[0]:
        return {"status": "ambiguous", "key": key,
                "dollars": prefetch._dollars(notes),
                "detail": "a name in it means more than one thing; the tap asks"}
    if getattr(plan.brief, "outcome_dependent", False):
        return {"status": "volatile", "key": key,
                "dollars": prefetch._dollars(notes),
                "detail": "the answer is a result; the tap writes it"}
    return plan, key, notes


def _finish(story, plan, key: str, notes, sentences: list, cache, minutes: int,
            expires_at: float, origin: str) -> dict:
    """Put one written episode into the shared cache, and say what happened."""
    import prefetch
    from pipeline import bucket_for

    dollars = prefetch._dollars(notes)
    if not sentences:
        return {"status": "failed", "key": key, "dollars": dollars,
                "detail": "the writer returned nothing"}
    import script_generator

    if script_generator.not_kept(notes, story.query, "trending"):
        return {"status": "failed", "key": key, "dollars": dollars,
                "detail": "not kept: " + notes.incomplete}
    if (notes.live_status or "") == "in_progress":
        return {"status": "volatile", "key": key, "dollars": dollars,
                "detail": "under way; a score is never kept"}
    ttl = max(60, int(expires_at - time.time()))
    sources = notes.provenance.to_json() if notes.provenance is not None else ""
    extra = {"summary": notes.summary} if notes.summary else {}
    if notes.sourced_at:
        extra["sourced_at"] = notes.sourced_at   # §143
    if getattr(notes, "category", ""):
        extra["category"] = notes.category   # §189
    # No author: a bank episode was nobody's tap, so it belongs to
    # everybody - the rule prefetch keeps, for the same reason.
    # A voice drawn from the bank (§147), kept so every tap hears it.
    import voice_bank

    extra["origin"] = origin
    extra["voice"] = voice_bank.random_slug()
    # Nando's node, confirmed after the writer (§371), only when he filed it.
    from agents import categorizer

    node = categorizer.settle(notes, story.query)
    if node:
        extra["category_node"] = node
    # The other ways down (§710), as a live write stores them.
    if getattr(notes, "threads", ()):
        extra["threads"] = tuple(notes.threads)
    cache.put(key, sentences, ttl, story.query, notes.thread, minutes,
              bucket_for(plan), sources, "", notes.title, **extra)
    # The teams it means, with why (§1028).
    import team_resolver

    team_resolver.keep(cache, key, notes)
    # Stored without a way down: filled in after the store (§807).
    import go_deeper

    go_deeper.fill_after_store(cache, key, sentences, notes.thread, story.query,
                               getattr(plan, "context", ""), notes.title,
                               summary=notes.summary or "")
    # What each categoriser said about it (§209): the composer's category is
    # the story's own, so it is not looked up.
    import category_audit

    category_audit.note(story.query, getattr(notes, "category", ""), origin,
                        composer=getattr(story, "category", "") or "",
                        nando=getattr(notes, "category_settled", None), key=key)
    # Its articles, for the history archive (§308). Never awaited.
    import history_archive

    history_archive.after_episode(notes, key, notes.sourced_at, origin)
    # And how well it was written (§309), kept beside it.
    import episode_quality

    episode_quality.note(key, notes.sourced_at, story.query, minutes, origin,
                         sentences, notes)
    return {"status": "written", "key": key, "dollars": dollars,
            "title": notes.title}


def _failure(story, exc: BaseException, notes=None) -> dict:
    import prefetch
    import research

    if isinstance(exc, research.NoEvidence):
        return {"status": "no_evidence", "key": "", "detail": str(exc)[:200]}
    log.warning("trending bank: could not write %r: %s", story.query, exc)
    import pipeline_errors

    pipeline_errors.record("edition", "Trending episode failed",
                           f"{type(exc).__name__}: {exc}", story.query,
                           pipeline_errors.severity_for(exc))
    result = {"status": "failed", "key": "",
              "detail": f"{type(exc).__name__}: {exc}"[:200]}
    if notes is not None:
        result["dollars"] = prefetch._dollars(notes)
    return result


async def write_episode(story, generator, cache, minutes: int,
                        expires_at: float, origin: str = "trending",
                        rewrite: bool = False) -> dict:
    """Write one story's episode into the shared cache. Never raises.

    `rewrite` writes it even when the key is already current - the "Start
    here" questions ask about *this week*, so each slot asks them again
    rather than keeping the answer the last slot found."""
    notes = None
    try:
        started = await _start(story, generator, cache, minutes, rewrite, origin)
        if isinstance(started, dict):
            return started
        plan, key, notes = started
        sentences = [s async for s in generator.stream_sentences(plan, notes)]
        import script_generator

        sentences = await script_generator.settle_length(generator, plan, notes,
                                                         sentences)
        return _finish(story, plan, key, notes, sentences, cache, minutes,
                       expires_at, origin)
    except Exception as exc:  # noqa: BLE001 - one episode is not the edition
        return _failure(story, exc, notes)


def _written_meanwhile(cache, key: str, notes, rewrite: bool) -> bool:
    """Whether a tap wrote this key while its batch was out (§179), so the
    answer arriving now is set aside. Without `rewrite` any current episode
    counts. With it (the "Start here" write-ahead, §654) the key normally
    holds last slot's episode, which is meant to be replaced - so only one
    sourced after this episode was prepared is a tap's."""
    if not cache.get(key):
        return False
    if not rewrite:
        return True
    mine = float(getattr(notes, "sourced_at", 0) or 0)
    try:
        theirs = float(cache.sourced_at(key) or 0)
    except Exception:  # noqa: BLE001 - a cache without the clock rewrites
        return False
    return bool(mine and theirs > mine)


def _batches(generator) -> bool:
    """Whether this edition's writers go out as one batch (§179)."""
    return bool(settings.edition_batch
                and getattr(generator, "client", None) is not None
                and hasattr(generator, "batch_request")
                and hasattr(generator, "sentences_from_message")
                and hasattr(generator, "stream_prepared"))


async def _briefed(stories: list, generator, cache, minutes: int, rewrite: bool,
                   origin: str, alive) -> dict:
    """Story id -> what `_start` gave (or raised), the briefs bought at half
    price together (§1038). Empty where they are asked live, one by one."""
    import claude_batch

    turn = asyncio.Semaphore(1)
    lane = claude_batch.brief_lane(generator.client, alive=alive, gate=turn)
    if lane is None or len(stories) < 2:
        return {}

    async def one(story):
        async with turn:
            return await _start(story, generator, cache, minutes, rewrite, origin,
                                lane=lane)

    try:
        got = await asyncio.gather(*(one(story) for story in stories),
                                   return_exceptions=True)
    finally:
        lane.close()
    log.info("%s: briefs at half price: %s", origin, lane.report())
    return {story.id: started for story, started in zip(stories, got)}


async def write_batched(stories: list, generator, cache, minutes: int,
                        expires_at: float, alive=None,
                        origin: str = "trending", rewrite: bool = False,
                        wait_seconds: Optional[float] = None) -> dict:
    """Every story's episode, the writers sent as one batch (§179).

    Each story is prepared exactly as `write_episode` prepares it - brief,
    evidence, the refusal of a result it cannot know - one at a time, as the
    edition always wrote them. The writers then go out together at half
    price and each answer is read by the same reader a stream uses. A writer
    the batch did not answer is written live from what it already has.
    Returns story id -> result. Never raises.

    `rewrite` is `write_episode`'s (the "Start here" write-ahead, §654): the
    key is written although it is current, so an answer is never set aside
    because the key is already in the cache - that is last slot's episode,
    which taps go on hearing until this one replaces it. `wait_seconds`
    shortens the batch's wait below `EDITION_BATCH_WAIT_SECONDS`.
    """
    import claude_batch
    import prefetch

    results: dict = {}
    waiting: dict = {}
    # Their briefs first, all at once and at half price (§1038): everything
    # else is still done one story at a time.
    briefed = await _briefed(stories, generator, cache, minutes, rewrite, origin, alive)
    for story in stories:
        if alive is not None:
            alive()
        notes = None
        try:
            started = briefed.get(story.id)
            if started is None:
                started = await _start(story, generator, cache, minutes, rewrite, origin)
            elif isinstance(started, BaseException):
                raise started
            if isinstance(started, dict):
                results[story.id] = started
                continue
            plan, key, notes = started
            prepared, params = await generator.batch_request(plan, notes)
            waiting[f"t{len(waiting)}"] = (story, plan, key, notes, prepared,
                                          params)
        except Exception as exc:  # noqa: BLE001 - one episode is not the edition
            results[story.id] = _failure(story, exc, notes)
    if not waiting:
        return results

    answers = await claude_batch.run(
        generator.client,
        {cid: entry[5] for cid, entry in waiting.items()},
        wait_seconds=(settings.edition_batch_wait_seconds if wait_seconds is None
                      else min(wait_seconds, settings.edition_batch_wait_seconds)),
        poll_seconds=settings.edition_batch_poll_seconds, alive=alive)
    for cid, (story, plan, key, notes, prepared, _) in waiting.items():
        message = answers.get(cid)
        try:
            if _written_meanwhile(cache, key, notes, rewrite):
                # A tap wrote this story while the batch was out (§179). Keep
                # the tap's episode and its audio; the answer arriving now
                # would archive it and draw it a different voice.
                result = {"status": "cached", "key": key,
                          "dollars": prefetch._dollars(notes),
                          "detail": "a tap wrote it while the batch was out"}
                results[story.id] = result
                continue
            if message is not None:
                sentences = generator.sentences_from_message(prepared, notes,
                                                             message)
                # Mclovin's failures rewritten once or left out (§435).
                import script_generator
                sentences = await script_generator.settle_repairs(
                    generator, prepared, notes, sentences)
            else:
                if alive is not None:
                    alive()
                sentences = [s async for s in generator.stream_prepared(
                    prepared, notes)]
            import script_generator

            sentences = await script_generator.settle_length(
                generator, prepared, notes, sentences)
            result = _finish(story, plan, key, notes, sentences, cache,
                             minutes, expires_at, origin)
        except Exception as exc:  # noqa: BLE001
            result = _failure(story, exc, notes)
        result["batched"] = message is not None
        results[story.id] = result
    log.info("trending bank: %d of %d writer(s) answered by the batch, "
             "$%.4f", sum(1 for r in results.values() if r.get("batched")),
             len(waiting), sum(float(prefetch._dollars(e[3]) or 0.0)
                               for e in waiting.values()))
    return results


# --------------------------------------------------------------------------
# Building
# --------------------------------------------------------------------------
async def build(now: Optional[float] = None, generator=None, cache=None,
                force: bool = False, client=None) -> Optional[Edition]:
    """Build the edition for the current slot, if this caller wins the claim.

    Returns the edition, or None when another builder has it, it is already
    built, or nothing could be collected. Never raises.
    """
    global _BUILDING, _CURRENT, _LOADED_AT
    import stories

    now = time.time() if now is None else now
    if not settings.trending_bank:
        return None
    slot = last_slot(now)
    sid = slot_id(slot)
    try:
        if not store().claim(sid, now, force=force):
            return None
    except Exception as exc:  # noqa: BLE001
        log.error("trending bank: could not claim %s: %s", sid, exc)
        return None

    _BUILDING = True
    started = time.monotonic()

    def alive() -> None:
        # On the build's own clock, so a caller's `now` stays consistent.
        store().touch(sid, now + (time.monotonic() - started))

    try:
        size = max(1, settings.trending_bank_size)
        signals, detail, requests = await collect(now, size, client=client)
        if not signals:
            store().fail(sid, detail or "no stories")
            _LAST_ATTEMPT.update(slot=sid, detail=detail, at=now)
            log.error("trending bank: no edition for %s - %s", sid, detail)
            return None

        alive()
        composed = await stories.compose(signals[:size], now)
        shelf = settings.trending_bank_max_age_hours * 3600.0
        edition_stories = [_placed(replace(s, first_seen=now, last_seen=now,
                                           shelf_life=shelf))
                           for s in composed]
        edition = Edition(slot=sid, built_at=now, source=GNEWS,
                          stories=edition_stories, detail=detail,
                          requests=requests,
                          minutes=config.BROWSE_MINUTES)

        if settings.trending_bank_write and generator is not None and cache is not None:
            # For as long as this edition can be on the row: the next edition
            # normally replaces it within twelve hours, but a failed build
            # leaves it up for up to `TRENDING_BANK_MAX_AGE_HOURS`, and its
            # episodes must not expire underneath it. It also covers a story
            # the next edition repeats, which finds this script cached.
            expires_at = now + shelf + EPISODE_GRACE_SECONDS
            if _batches(generator):
                # The writers go out as one batch at half price (§179); the
                # edition is finished, and replaces the last one, when the
                # batch is - within `EDITION_BATCH_WAIT_SECONDS`.
                edition.episodes = await write_batched(
                    edition_stories, generator, cache, config.BROWSE_MINUTES,
                    expires_at, alive=alive)
            else:
                for story in edition_stories:
                    alive()
                    edition.episodes[story.id] = await write_episode(
                        story, generator, cache, config.BROWSE_MINUTES,
                        expires_at)
        else:
            reason = ("TRENDING_BANK_WRITE=0" if not settings.trending_bank_write
                      else "no writer on this server")
            edition.episodes = {s.id: {"status": "not_written", "detail": reason}
                                for s in edition_stories}

        store().finish(edition)
        _CURRENT, _LOADED_AT = edition, now
        _LAST_ATTEMPT.clear()
        log.info("trending bank: edition %s - %d stories, %d episodes "
                 "written, $%.4f, %d GNews request(s)",
                 sid, len(edition_stories), edition.written(), edition.dollars(),
                 requests)
        return edition
    except asyncio.CancelledError:
        # The server is going down mid-build - a redeploy at 05:00. Said in
        # the row, so the next boot builds at once rather than waiting out a
        # claim nobody is holding (`due`).
        try:
            store().fail(sid, INTERRUPTED)
        except Exception:  # noqa: BLE001
            pass
        raise
    except Exception as exc:  # noqa: BLE001 - a build never takes the server down
        log.exception("trending bank: the build for %s failed", sid)
        try:
            store().fail(sid, f"{type(exc).__name__}: {exc}")
        except Exception:  # noqa: BLE001
            pass
        _LAST_ATTEMPT.update(slot=sid, detail=str(exc), at=now)
        return None
    finally:
        _BUILDING = False


# --------------------------------------------------------------------------
# The "Start here" questions, written at the same slots (9.29 packet)
# --------------------------------------------------------------------------
#: A startup tile is a question asked before anything is retrieved - "a major
#: strategic move a large company has made recently" - so until an episode
#: has been written its card can only say "A Big Company's Newest Bet". Once
#: one is written the card takes the episode's own `<<TITLE:>>` (§161,
#: `app._name_written_tiles`), and the owner asked for that name - the
#: company - from the start. So the eight questions are written here, at
#: every edition slot, into the shared cache under the key a tap computes.
#: Not the ninth, local one: it is about each listener's own place, and
#: nothing personal is written ahead. Claimed in the same table as the
#: edition, under its own slot id, so one worker writes them.
STARTUP_SLOT_PREFIX = "startup:"


def startup_slot_id(slot: datetime) -> str:
    return STARTUP_SLOT_PREFIX + slot_id(slot)


def startup_due(now: Optional[float] = None) -> bool:
    """Whether this slot's startup episodes still want writing."""
    if not settings.startup_write_ahead:
        return False
    now = time.time() if now is None else now
    row = store().status(startup_slot_id(last_slot(now)))
    if row is None:
        return True
    if row["status"] == READY:
        return False
    quiet = now - float(row["claimed_at"] or 0)
    if row["status"] == FAILED:
        return quiet >= settings.trending_bank_retry_seconds
    return quiet >= STALE_CLAIM_SECONDS


async def write_startup(now: Optional[float] = None, generator=None,
                        cache=None, force: bool = False) -> Optional[dict]:
    """Write every "Start here" question for the current slot, if this caller
    wins the claim. `{topic_id: result}`, or None. Never raises.

    Each episode stays current until the next slot, plus the hour the
    edition's own episodes get, so a card never loses its name between the
    slot and its rewrite.
    """
    import startup

    now = time.time() if now is None else now
    if not settings.startup_write_ahead or generator is None or cache is None:
        return None
    slot = last_slot(now)
    sid = startup_slot_id(slot)
    try:
        if not store().claim(sid, now, force=force):
            return None
    except Exception as exc:  # noqa: BLE001
        log.error("startup episodes: could not claim %s: %s", sid, exc)
        return None
    started = time.monotonic()
    results: dict = {}
    try:
        expires_at = next_slot(now).timestamp() + EPISODE_GRACE_SECONDS
        questions = [_Question(spec[3], spec[0]) for spec in startup.STARTUP_TOPICS]

        def alive() -> None:
            store().touch(sid, now + (time.monotonic() - started))

        if _batches(generator):
            # Written ahead like the edition beside it, so batched like it
            # (§654, the owner: "the writer for episodes written ahead should
            # be batched"); a writer the batch does not answer is written live.
            results = await write_batched(
                questions, generator, cache, config.BROWSE_MINUTES, expires_at,
                alive=alive, origin="startup", rewrite=True,
                wait_seconds=STARTUP_BATCH_WAIT_SECONDS)
        else:
            for question in questions:
                alive()
                results[question.id] = await write_episode(
                    question, generator, cache, config.BROWSE_MINUTES,
                    expires_at, origin="startup", rewrite=True)
        written = sum(1 for r in results.values() if r.get("status") == "written")
        store().done(sid, now, f"{written} of {len(results)} written")
        log.info("startup episodes: %s - %d of %d written, $%.4f", sid, written,
                 len(results), sum(float(r.get("dollars") or 0)
                                   for r in results.values()))
        return results
    except asyncio.CancelledError:
        try:
            store().fail(sid, INTERRUPTED)
        except Exception:  # noqa: BLE001
            pass
        raise
    except Exception as exc:  # noqa: BLE001 - never takes the server down
        log.exception("startup episodes: %s failed", sid)
        try:
            store().fail(sid, f"{type(exc).__name__}: {exc}")
        except Exception:  # noqa: BLE001
            pass
        return None


@dataclass(frozen=True)
class _Question:
    """What `write_episode` reads off a story: its question, and the id its
    result is filed under (the "Start here" topic's)."""
    query: str
    id: str = ""


def _placed(story):
    """Where the story is trending, from its publishers' countries."""
    import geography

    scope, key, label = geography.scope_for(story.countries, story.region_hint)
    return replace(story, geo_scope=scope, geo_key=key, geo=label)


def due(now: Optional[float] = None) -> bool:
    """Whether the current slot still wants building.

    Never without a key: there is no other source to build from, and a build
    that can only fail would log a failure every half hour for nothing - the
    row already says "not connected". With a key, a slot is due when it has
    no edition, when a failed build has waited `TRENDING_BANK_RETRY_SECONDS`,
    when a claim has gone quiet (a crashed builder), or at once when the only
    thing that failed it was the missing key - which is what adding
    `GNEWS_KEY` on Render and redeploying has to mean.
    """
    import gnews

    if not settings.trending_bank or not gnews.available()[0]:
        return False
    now = time.time() if now is None else now
    row = store().status(slot_id(last_slot(now)))
    if row is None:
        return True
    if row["status"] == READY:
        return False
    if row["status"] == FAILED:
        return (_retry_at_once(row)
                or now - float(row["claimed_at"] or 0)
                >= settings.trending_bank_retry_seconds)
    return now - float(row["claimed_at"] or 0) >= STALE_CLAIM_SECONDS


def _retry_at_once(row: Optional[dict]) -> bool:
    """A failure that says nothing about GNews: no key at the time, or a
    shutdown mid-build. Neither is a reason to wait out the retry."""
    detail = str((row or {}).get("detail") or "")
    return bool(row and row.get("status") == FAILED
                and ("GNEWS_KEY is not set" in detail
                     or detail.startswith(INTERRUPTED)))


async def run_forever(generator=None, cache=None,
                      initial_delay: float = 0.0) -> None:
    """Build on the clock, catching up on boot. Runs for the server's life.

    Wakes at least once a minute, so a slot is never missed by more than that
    and a clock change is noticed. Never raises.
    """
    if not settings.trending_bank and not settings.startup_write_ahead:
        log.info("trending bank: off (TRENDING_BANK=0)")
        return
    # Everything this loop writes is the edition's in the day's spend (§481).
    import metering

    metering.attribute_task("edition:trending")
    log.info("trending bank: editions at %s %s; next at %s",
             ", ".join(f"{h:02d}:00" for h in hours()),
             settings.trending_bank_timezone, slot_id(next_slot()))
    if initial_delay > 0:
        log.info("trending bank: boot catch-up held %.0fs so it does not start "
                 "in the same second as the story sweep", initial_delay)
        await asyncio.sleep(initial_delay)
    async def startup_tick() -> None:
        try:
            if generator is not None and startup_due():
                await write_startup(generator=generator, cache=cache)
        except Exception:  # noqa: BLE001
            log.exception("startup episodes: the scheduler tick failed")

    async def edition_tick() -> None:
        try:
            if settings.trending_bank and due():
                row = store().status(slot_id(last_slot()))
                await build(generator=generator, cache=cache,
                            force=_retry_at_once(row))
        except Exception:  # noqa: BLE001
            log.exception("trending bank: the scheduler tick failed")

    while True:
        # "Start here" and the edition side by side (§179, §654): the
        # write-ahead's cards lose their names an hour after the slot, and
        # both are batched now - the write-ahead for at most
        # `STARTUP_BATCH_WAIT_SECONDS`, the edition for up to
        # `EDITION_BATCH_WAIT_SECONDS` - so neither waits behind the other.
        await asyncio.gather(startup_tick(), edition_tick())
        await asyncio.sleep(max(5.0, min(60.0, next_slot().timestamp() - time.time())))


def report(now: Optional[float] = None) -> dict:
    """For `/api/health`: the schedule, the edition, and the source."""
    import gnews

    now = time.time() if now is None else now
    ok, why = gnews.available()
    edition = current(now)
    out = {
        "enabled": bool(settings.trending_bank),
        "schedule": {"timezone": settings.trending_bank_timezone,
                     "hours": hours(), "next": slot_id(next_slot(now)),
                     "current_slot": slot_id(last_slot(now))},
        "size": settings.trending_bank_size,
        "minutes": config.BROWSE_MINUTES,
        "writes_episodes": bool(settings.trending_bank_write),
        "gnews": {"ready": ok, "detail": why,
                  "daily_ceiling": settings.gnews_daily_requests,
                  "requests_today": store().spent(GNEWS, now) if _exists() else 0,
                  # §848: Trending's share comes first.
                  "reserved_for_trending": int(settings.gnews_trending_reserve),
                  "outside_trending_today": (gnews_outside_spent(now)
                                             if _exists() else 0),
                  "outside_trending_may_spend": (gnews_room_outside(now)
                                                 if _exists() else None)},
        "building": _BUILDING,
        "edition": edition.as_dict() if edition else None,
        "last_failure": dict(_LAST_ATTEMPT) or None,
        # From the database rather than this process, so a failure another
        # worker (or the last boot) hit is still visible here.
        "current_slot_status": (store().status(slot_id(last_slot(now)))
                                if _exists() else None),
        # The "Start here" questions written at the same slots (9.29 packet).
        "startup_write_ahead": bool(settings.startup_write_ahead),
        "startup_slot_status": (store().status(startup_slot_id(last_slot(now)))
                                if _exists() else None),
    }
    return out
