"""The watcher: news about what somebody follows, found as it emerges (§706).

The owner's board, 11.30: "Is it something that runs in the background and
knows when new, relevant information emerges ... This is how it should work
and it's not." Interest: Cal Football. Event: Cal fires its head coach. Tile:
on Made for you, titled by the event. And of playlists: "random house fire
with zero relevance to anyone ... if there is no relevance, then there is no
value."

Until this, a followed subject had one standing tile ("X: What's New This
Week", `topics.interest_topics`) and a playlist wrote "the last 24 hours of
X" every day whether anything had happened or not. Nothing watched.

Four steps, the fifth left out on purpose
-----------------------------------------
1. **A watch spec per subject, once, shared** (`spec_for`). The names a
   headline would use for it, the people it turns on, and the look-alikes to
   leave out. Built in code from the category tree for every subject; one
   small model call adds what the tree cannot know (a coach's name). Every
   follower of the subject shares the one spec.
2. **Detect, free** (`detect`). Each spec is matched against the copy of
   GDELT's export files FAM already downloads (`gdelt.ExportStore`) - a local
   read, no request, nothing per listener - and the matching headlines are
   clustered into stories (`news_clusters.cluster`).
3. **Judge, cheap, only on a match** (`judge`). Code answers two of the three
   questions before any model is asked: the subject is in the *headline*
   (about it, not a passing mention), and the story is not one already told
   or already turned down (`same_story`). One model call for the whole pass
   then answers the third - would somebody who follows this want to be told
   - and writes the tile's title and direction. **No means nothing is made.**
   So does a judge that could not be asked: this fails closed.
4. *(Not here.)* Nothing is written ahead. A watched event is a title and a
   direction, and its script is written on the tap (§706, the owner: "Writing
   the whole script for that many episodes would get far too expensive").
5. **Place** (`tiles_for`, `for_names`). The event leads Made for you for
   everybody who follows the subject, and is the episode a playlist holding
   the subject plays.
6. **Afterwards.** A story still being reported keeps its `last_seen` moving,
   which is what turns a heard tile into a "what's new since" follow-up
   (`topics.trending_for`). A subject with nothing new says so
   (`for_names` -> `QUIET`) rather than being filled.

More than one place to look (§712)
----------------------------------
The owner, 11.30: "we can definitely utilize GNEWS to fuel more of the
dailyfam stories, on top of that Perplexity, Parallel, and Tiingo news
should be used to fuel the headlines and directions for these stories."
So detection reads the copy **and asks** (`looks`), each under its own
daily ceiling and never the same subject twice inside its gap:

* **GNews** `search` for the subject's name, most followed first
  (`WATCH_GNEWS_DAILY`, its own ledger line beside the Trending bank's).
* **Perplexity and Parallel**, taking turns, for a subject nothing else
  found anything about (`WATCH_SEARCH_DAILY`) - the dear one, so the last.

**Not Tiingo** (§713, the owner the same day: "Tiingo does not have news,
just ticker prices"): the look written for it is removed.

**Tiingo's prices, though** (§714, the owner: "Tiingo should be able to
support market episodes"): a followed company is looked up once in
Tiingo's own listing search (`resolve_listings`) and its ticker joins the
markets sweep (`listings`, read by `story_sources.TiingoSignals`), so a
move in something somebody follows becomes a market story that names it -
and leads their rail - where the sweep priced a fixed dozen before.

What they return is headlines, in the shape the copy's are, so one filter
(`_about`), one clustering and one judge read all three. A headline is never
evidence: the episode is still researched on the tap.

What ties a story to a subject (§1022)
--------------------------------------
A Lakers follower was told "Why the Lakers traded Anthony Davis to Warriors":
the spec's people are a model's memory, he was on the Lakers' list, and his
name alone made the trade theirs. So a remembered person only *finds* a
story; something current has to tie it to the subject (`_prove`): headlines
from enough outlets naming the subject itself, else the league's own player
list (`_on_roster`), else - a coach, an executive, anybody the list does not
hold - a headline or an article's description naming the subject. A player
the list places on another team the coverage names is not theirs. A list is
rebuilt after
`SPEC_LIFE_SECONDS`. And the tile may name no team its headlines do not
(`_only_what_was_said`). Each event keeps the headlines it was judged on and
what tied it (`Event.headlines`, `matched`).

What it never does
------------------
* **Subtract availability.** A playlist's subject is quiet only while the
  watcher is demonstrably watching it (`alive`): the copy is fresh, the
  subject was checked on the last pass, and the last model call succeeded.
  Anything less and the playlist plays its daily episode exactly as before.
* **Send a listener's typed words to a model without their yes.** A subject
  FAM's own vocabulary names is FAM's; one only a listener typed is sent
  only when somebody following it has consented (`sendable`, set by the
  caller - this module knows nothing about accounts).
* **Ask GDELT anything.** It reads the copy (`rule:gdelt-exports`).
* **Ask about a subject whose name may not leave** (`sendable`): a typed
  name nobody agreed to send goes to no model and no news service.
* **State a score or a figure.** A title says what the outlets' headlines
  say happened; `stories._safe` still refuses the words of a result.
"""
from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import logging
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterable, Optional

import db as store_db
from paths import data_path

log = logging.getLogger(__name__)

#: `for_names`' answer for a subject that is being watched and has nothing.
QUIET = "quiet"
EVENT = "event"

#: Tile ids, so the server can tell one of these from a story-pool tile.
ID_PREFIX = "wt-"
#: A cluster is compared against this much of a subject's past, told or
#: turned down, before it may be called new.
MEMORY_SECONDS = 7 * 86400.0
#: Most headlines one candidate shows the judge.
HEADLINES = 5
#: Most stories one subject may raise in one pass.
PER_SUBJECT = 2
#: Candidates in one judge call.
JUDGE_BATCH = 10
#: New specs enriched by a model in one pass; the rest wait for the next.
SPECS_PER_PASS = 10
#: How long a model's list of a subject's people stands before it is asked
#: for again (§1022). It used to stand for ever.
SPEC_LIFE_SECONDS = 30 * 86400.0
#: Player-list lookups in one pass, how long an answer is believed, and how
#: long a failure is.
ROSTER_PER_PASS = 20
ROSTER_SECONDS = 86400.0
ROSTER_RETRY_SECONDS = 3600.0
#: Stories found by a person's name alone that one subject may have waiting
#: to be tied to it. More than `PER_SUBJECT`: the ones that are not tied make
#: nothing and are not remembered, so they must not stand in front.
PER_SUBJECT_UNPROVEN = 8
#: Of an article's description, how many a judge is shown and how long.
SUMMARIES, SUMMARY_CHARS = 3, 300
#: Shortest name worth matching (`push_stories.MIN_NAME`'s reason).
MIN_NAME = 3
#: How long a read of the store is reused by the page-load path.
SNAPSHOT_SECONDS = 20.0

KINDS = ("team", "person", "organisation", "place", "show", "topic")

#: The places a subject is asked about, and their ledger lines
#: (`trending_bank.BankStore.spend`, per UTC day).
GNEWS, SEARCH = "gnews", "search"
LEDGER = {GNEWS: "GNews watch", SEARCH: "Search watch"}
#: Articles asked for in one look.
LOOK_ARTICLES = 10

SPEC_SYSTEM = (
    "You help a news app recognise headlines about one subject a listener "
    "follows. Given the subject, list: the names a headline would actually "
    "use for it (the full name, the short name, a nickname - only ones that "
    "mean nothing else); the few people it currently turns on, by full name "
    "(a team's head coach and star player, a company's chief executive); "
    "and look-alikes a headline could be confused with, to leave out (another "
    "team with the same nickname, another place with the same name). Give "
    "only what you are confident of; an empty list is a fine answer. Never "
    "a single everyday word as a name. People change teams and jobs, and "
    "your memory of them is out of date: leave out anyone you are not sure "
    "is still there on the date given."
)
SPEC_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": list(KINDS)},
        "names": {"type": "array", "items": {"type": "string"}},
        "people": {"type": "array", "items": {"type": "string"}},
        "exclude": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["kind", "names", "people", "exclude"],
    "additionalProperties": False,
}

JUDGE_SYSTEM = (
    "You decide whether a listening app should tell somebody about a news "
    "story because of a subject they chose to follow. For each numbered "
    "story you are given the subject, what kind of thing it is, the "
    "headlines of the outlets running it, sometimes an article's own "
    "summary, how many outlets that is, and what followers of the subject "
    "were already told.\n\n"
    "Your memory of who plays for, coaches, runs, works at or owns what is "
    "out of date, and these stories are often about exactly that changing. "
    "Use only the headlines and summaries for any such fact.\n\n"
    "Answer four questions, strictly.\n"
    "about: is the subject what the story is about - not a passing mention, "
    "not a namesake, not a different team or place with a similar name?\n"
    "matters: would a person who follows this subject want to be told? For "
    "a team: a hiring or firing, a trade or signing, a serious injury, a "
    "ruling, a result that changes its season. For a person or company: "
    "something they did or that was decided about them. For a place: "
    "something that affects many of the people who live there - a decision, "
    "a closure, a major storm, a big employer - and NOT one incident: one "
    "fire, one crash, one arrest, one weather forecast. Routine previews, "
    "rumours, listicles, betting odds and ticket sales do not matter.\n"
    "new: is it different from everything they were already told?\n"
    "former: is the subject there only as the past - a team somebody in the "
    "story used to play for, a company they used to run - with no part in "
    "what happened now?\n\n"
    "When the first three are yes and former is no, write the tile. Name "
    "only the people, teams and organisations the headlines and summaries "
    "name, in the part they give them: if they do not say who sold a player, "
    "write the line without it, and leave out where anybody used to be. A "
    "missing detail costs nothing; a wrong one costs trust. "
    "title: what happened, in up to "
    "six words and 38 characters, saying only what the headlines say - no "
    "score, no figure the headlines do not give. direction: up to eight "
    "words on what the episode will explain, 52 characters at most. query: 6-16 words, the question the episode "
    "researches, naming the people and organisations involved. Otherwise "
    "leave the three empty. why: one short sentence for the app's own log."
)
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "about": {"type": "boolean"},
                    "matters": {"type": "boolean"},
                    "new": {"type": "boolean"},
                    "former": {"type": "boolean"},
                    "title": {"type": "string"},
                    "direction": {"type": "string"},
                    "query": {"type": "string"},
                    "why": {"type": "string"},
                },
                "required": ["n", "about", "matters", "new", "former", "title",
                             "direction", "query", "why"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["verdicts"],
    "additionalProperties": False,
}


def _settings():
    # Read at call time: the suite swaps `config.settings` per test.
    import config

    return config.settings


def enabled() -> bool:
    return bool(_settings().watch)


def key_of(name: str) -> str:
    """One subject's key: its words, lower-cased - what `topics`'
    `ChosenSubject.name` already is."""
    import push_stories

    return " ".join(push_stories._words(name))  # noqa: SLF001


# --------------------------------------------------------------------------
# What is kept
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Spec:
    key: str
    label: str
    names: tuple = ()
    people: tuple = ()
    exclude: tuple = ()
    kind: str = "topic"
    #: "model" once the enriching call answered, "code" until then.
    source: str = "code"
    made_at: float = 0.0
    #: The last pass that looked for this subject in the copy.
    checked_at: float = 0.0
    #: Whether its matches may be shown to the judge (`sendable`).
    judgeable: bool = False

    def phrases(self) -> tuple:
        return tuple(dict.fromkeys(self.names + self.people))


@dataclass(frozen=True)
class Event:
    id: str
    key: str
    label: str
    title: str
    angle: str
    query: str
    why: str
    outlets: int
    first_seen: float
    last_seen: float
    words: tuple = ()
    urls: tuple = ()
    verdict: str = "yes"
    #: The headlines the judge read, and what tied the story to the subject:
    #: "name", "roster: <player>" or "article" (§1022). Empty on a row
    #: written before both were kept.
    headlines: tuple = ()
    matched: str = ""

    def current(self, now: float) -> bool:
        s = _settings()
        return (self.verdict == "yes"
                and now - self.last_seen < float(s.watch_event_hours) * 3600.0
                and now - self.first_seen < MEMORY_SECONDS)


@dataclass
class Candidate:
    spec: Spec
    headlines: list
    outlets: int
    first_seen: float
    last_seen: float
    words: tuple
    urls: tuple
    told: list = field(default_factory=list)
    #: What some of the articles say of themselves (`Article.description`).
    summaries: tuple = ()
    #: As `Event.matched`; "" until something ties the story to the subject.
    matched: str = ""
    #: The spec's people the headlines name.
    people: tuple = ()

    @property
    def id(self) -> str:
        digest = hashlib.sha256(
            (self.spec.key + "|" + " ".join(sorted(self.words))).encode()
        ).hexdigest()
        return ID_PREFIX + digest[:12]


class WatchStore:
    """Specs, events and the last pass, beside the mixes (`mixes.db`): the
    same disk, and no new database to declare (`push.PushStore`'s reason)."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = data_path("MIXES_DB", "mixes.db", path)
        self._lock = threading.Lock()
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS watch_specs (
                key TEXT PRIMARY KEY, label TEXT NOT NULL,
                names TEXT NOT NULL DEFAULT '[]',
                people TEXT NOT NULL DEFAULT '[]',
                exclude TEXT NOT NULL DEFAULT '[]',
                kind TEXT NOT NULL DEFAULT 'topic',
                source TEXT NOT NULL DEFAULT 'code',
                made_at REAL NOT NULL DEFAULT 0,
                checked_at REAL NOT NULL DEFAULT 0,
                judgeable INTEGER NOT NULL DEFAULT 0)""")
            db.execute("""CREATE TABLE IF NOT EXISTS watch_events (
                id TEXT PRIMARY KEY, key TEXT NOT NULL, label TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '', angle TEXT NOT NULL DEFAULT '',
                query TEXT NOT NULL DEFAULT '', why TEXT NOT NULL DEFAULT '',
                outlets INTEGER NOT NULL DEFAULT 0,
                first_seen REAL NOT NULL, last_seen REAL NOT NULL,
                words TEXT NOT NULL DEFAULT '[]',
                urls TEXT NOT NULL DEFAULT '[]',
                verdict TEXT NOT NULL DEFAULT 'no',
                judged_at REAL NOT NULL DEFAULT 0)""")
            # The snapshot's read, told stories by age (§794).
            db.execute("CREATE INDEX IF NOT EXISTS watch_events_told"
                       " ON watch_events (verdict, last_seen)")
            db.execute("CREATE INDEX IF NOT EXISTS watch_events_key"
                       " ON watch_events (key, last_seen)")
            db.execute("""CREATE TABLE IF NOT EXISTS watch_looks (
                key TEXT NOT NULL, source TEXT NOT NULL,
                at REAL NOT NULL, found INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (key, source))""")
            db.execute("""CREATE TABLE IF NOT EXISTS watch_listings (
                key TEXT PRIMARY KEY, label TEXT NOT NULL,
                symbol TEXT NOT NULL DEFAULT '', name TEXT NOT NULL DEFAULT '',
                followers INTEGER NOT NULL DEFAULT 0,
                checked_at REAL NOT NULL DEFAULT 0)""")
            db.execute("""CREATE TABLE IF NOT EXISTS watch_state (
                name TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '')""")
        # §1022. Each on its own connection, after the tables are committed:
        # on Postgres a failed statement spoils the transaction it is in.
        for column in ("headlines TEXT NOT NULL DEFAULT '[]'",
                       "matched TEXT NOT NULL DEFAULT ''"):
            try:
                with self._connect() as db:
                    db.execute(f"ALTER TABLE watch_events ADD COLUMN {column}")
            except Exception:  # noqa: BLE001 - already there
                pass

    @contextmanager
    def _connect(self):
        conn = store_db.connect(self.path, timeout=5.0)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # -- specs -----------------------------------------------------------
    @staticmethod
    def _spec(row) -> Spec:
        return Spec(row[0], row[1], tuple(json.loads(row[2] or "[]")),
                    tuple(json.loads(row[3] or "[]")),
                    tuple(json.loads(row[4] or "[]")), row[5] or "topic",
                    row[6] or "code", float(row[7] or 0), float(row[8] or 0),
                    bool(row[9]))

    _SPEC_COLS = ("key, label, names, people, exclude, kind, source, made_at,"
                  " checked_at, judgeable")

    def spec(self, key: str) -> Optional[Spec]:
        with self._connect() as db:
            row = db.execute(f"SELECT {self._SPEC_COLS} FROM watch_specs"
                             " WHERE key = ?", (key,)).fetchone()
        return self._spec(row) if row else None

    def specs(self) -> dict:
        with self._connect() as db:
            rows = db.execute(
                f"SELECT {self._SPEC_COLS} FROM watch_specs").fetchall()
        return {r[0]: self._spec(r) for r in rows}

    def save_spec(self, spec: Spec) -> None:
        with self._lock, self._connect() as db:
            db.execute("DELETE FROM watch_specs WHERE key = ?", (spec.key,))
            db.execute(
                f"INSERT INTO watch_specs ({self._SPEC_COLS})"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (spec.key, spec.label, json.dumps(list(spec.names)),
                 json.dumps(list(spec.people)), json.dumps(list(spec.exclude)),
                 spec.kind, spec.source, spec.made_at, spec.checked_at,
                 1 if spec.judgeable else 0))

    def checked(self, keys: Iterable[str], judgeable: dict, now: float) -> None:
        with self._lock, self._connect() as db:
            for key in keys:
                db.execute("UPDATE watch_specs SET checked_at = ?,"
                           " judgeable = ? WHERE key = ?",
                           (now, 1 if judgeable.get(key) else 0, key))

    # -- events ----------------------------------------------------------
    _EVENT_COLS = ("id, key, label, title, angle, query, why, outlets,"
                   " first_seen, last_seen, words, urls, verdict, headlines,"
                   " matched")

    @staticmethod
    def _event(row) -> Event:
        return Event(row[0], row[1], row[2], row[3], row[4], row[5], row[6],
                     int(row[7] or 0), float(row[8]), float(row[9]),
                     tuple(json.loads(row[10] or "[]")),
                     tuple(json.loads(row[11] or "[]")), row[12] or "no",
                     tuple(json.loads(row[13] or "[]")), row[14] or "")

    def remembered(self, since: float) -> list:
        """Every story judged since `since`, told or turned down."""
        with self._connect() as db:
            rows = db.execute(
                f"SELECT {self._EVENT_COLS} FROM watch_events"
                " WHERE last_seen >= ? ORDER BY last_seen DESC",
                (since,)).fetchall()
        return [self._event(r) for r in rows]

    def told(self, since: float) -> list:
        """Only the stories told (verdict "yes") since `since` - all the
        snapshot uses (§794). `remembered` read every judged story of the
        week, turned-down ones included, and parsed each row's JSON, to keep
        the few told: in production's log of 12.7 that held a connection for
        14 to 47 seconds, every twenty seconds."""
        with self._connect() as db:
            rows = db.execute(
                f"SELECT {self._EVENT_COLS} FROM watch_events"
                " WHERE last_seen >= ? AND verdict = 'yes' ORDER BY last_seen DESC",
                (since,)).fetchall()
        return [self._event(r) for r in rows]

    def event(self, event_id: str) -> Optional[Event]:
        with self._connect() as db:
            row = db.execute(f"SELECT {self._EVENT_COLS} FROM watch_events"
                             " WHERE id = ?", (event_id,)).fetchone()
        return self._event(row) if row else None

    def save_event(self, event: Event, now: float) -> None:
        with self._lock, self._connect() as db:
            db.execute("DELETE FROM watch_events WHERE id = ?", (event.id,))
            db.execute(
                f"INSERT INTO watch_events ({self._EVENT_COLS}, judged_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (event.id, event.key, event.label, event.title[:200],
                 event.angle[:200], event.query[:300], event.why[:300],
                 event.outlets, event.first_seen, event.last_seen,
                 json.dumps(list(event.words)), json.dumps(list(event.urls)),
                 event.verdict, json.dumps(list(event.headlines)),
                 event.matched[:120], now))

    def drop_event(self, event_id: str) -> None:
        with self._lock, self._connect() as db:
            db.execute("DELETE FROM watch_events WHERE id = ?", (event_id,))

    def touch(self, event_id: str, last_seen: float, outlets: int) -> None:
        """The story is still being reported: move its clock, never back."""
        with self._lock, self._connect() as db:
            db.execute(
                "UPDATE watch_events SET last_seen = MAX(last_seen, ?),"
                " outlets = MAX(outlets, ?) WHERE id = ?",
                (last_seen, int(outlets), event_id))

    def prune(self, now: float) -> int:
        with self._lock, self._connect() as db:
            cur = db.execute("DELETE FROM watch_events WHERE last_seen < ?",
                             (now - 2 * MEMORY_SECONDS,))
            return cur.rowcount or 0

    # -- when each subject was last asked about --------------------------
    def looked(self) -> dict:
        """`{(key, source): at}`."""
        with self._connect() as db:
            rows = db.execute("SELECT key, source, at FROM watch_looks").fetchall()
        return {(r[0], r[1]): float(r[2]) for r in rows}

    def answered(self, since: float) -> set:
        """The subjects some service answered about since `since`."""
        with self._connect() as db:
            rows = db.execute("SELECT DISTINCT key FROM watch_looks"
                              " WHERE at >= ? AND found >= 0", (since,)).fetchall()
        return {r[0] for r in rows}

    def note_look(self, key: str, source: str, at: float, found: int) -> None:
        with self._lock, self._connect() as db:
            db.execute("DELETE FROM watch_looks WHERE key = ? AND source = ?",
                       (key, source))
            db.execute("INSERT INTO watch_looks (key, source, at, found)"
                       " VALUES (?, ?, ?, ?)", (key, source, at, int(found)))

    # -- a followed company's listing (§714) ------------------------------
    def listings(self) -> dict:
        """`{key: (label, symbol, followers, checked_at)}`; an empty symbol
        is "looked up, and Tiingo lists nothing by that name"."""
        with self._connect() as db:
            rows = db.execute("SELECT key, label, symbol, followers, checked_at"
                              " FROM watch_listings").fetchall()
        return {r[0]: (r[1], r[2] or "", int(r[3] or 0), float(r[4] or 0))
                for r in rows}

    def save_listing(self, key: str, label: str, symbol: str, name: str,
                     followers: int, now: float) -> None:
        with self._lock, self._connect() as db:
            db.execute("DELETE FROM watch_listings WHERE key = ?", (key,))
            db.execute("INSERT INTO watch_listings (key, label, symbol, name,"
                       " followers, checked_at) VALUES (?, ?, ?, ?, ?, ?)",
                       (key, label, symbol, name[:120], int(followers), now))

    def followed_listing(self, key: str, followers: int) -> None:
        with self._lock, self._connect() as db:
            db.execute("UPDATE watch_listings SET followers = ? WHERE key = ?",
                       (int(followers), key))

    # -- the last pass ---------------------------------------------------
    def state(self) -> dict:
        with self._connect() as db:
            rows = db.execute("SELECT name, value FROM watch_state").fetchall()
        out = {}
        for name, value in rows:
            try:
                out[name] = json.loads(value)
            except ValueError:
                out[name] = value
        return out

    def note(self, **values) -> None:
        with self._lock, self._connect() as db:
            for name, value in values.items():
                db.execute("DELETE FROM watch_state WHERE name = ?", (name,))
                db.execute("INSERT INTO watch_state (name, value) VALUES (?, ?)",
                           (name, json.dumps(value)))

    def forget(self) -> int:
        with self._lock, self._connect() as db:
            n = db.execute("DELETE FROM watch_events").rowcount or 0
            db.execute("DELETE FROM watch_specs")
            db.execute("DELETE FROM watch_looks")
            db.execute("DELETE FROM watch_listings")
            db.execute("DELETE FROM watch_state")
        return n


_STORE: Optional[WatchStore] = None
#: The page-load path's read of the store. **Replaced whole, never emptied
#: and refilled** (§716): other threads index it.
_SNAPSHOT: dict = {}
_SNAPSHOT_LOCK = threading.Lock()


def _forget_snapshot() -> None:
    global _SNAPSHOT
    _SNAPSHOT = {}


def store() -> WatchStore:
    global _STORE
    if _STORE is None:
        _STORE = WatchStore()
    return _STORE


def reset(watch_store: Optional[WatchStore] = None) -> None:
    """Forget process state (and use this store). For tests and a wipe."""
    global _STORE
    _STORE = watch_store
    _ROSTER.clear()
    _forget_snapshot()


# --------------------------------------------------------------------------
# 1. The spec
# --------------------------------------------------------------------------
def code_spec(key: str, label: str) -> Spec:
    """What the vocabulary already knows about a subject, with no model: its
    own name, and every other name the tree answers it by
    (`category_seed.ALIASES`). Enough to find "Boston Celtics" and "Celtics";
    not enough to know who coaches them."""
    names = [key]
    try:
        import category_seed

        for alias, node in category_seed.ALIASES.items():
            if key_of(node) == key and key_of(alias) not in names:
                names.append(key_of(alias))
    except Exception:  # noqa: BLE001 - a spec with one name still watches
        log.exception("watch: could not read the tree's other names")
    try:
        # A school's sport (§920, "LSU baseball") is also said with the
        # school's other names and its nickname: "LSU Tigers baseball".
        import college_sports

        for name in college_sports.headline_names(label or key):
            if key_of(name) not in names:
                names.append(key_of(name))
    except Exception:  # noqa: BLE001
        log.exception("watch: could not read a school's other names")
    return Spec(key=key, label=label, names=_clean(names), made_at=time.time())


def _clean(names: Iterable[str], taken: Iterable[str] = ()) -> tuple:
    """Names worth matching: whole phrases, long enough, never one of a
    field's own words ("football"), never repeated."""
    import push_stories

    seen = {key_of(t) for t in taken}
    out = []
    for name in push_stories.usable_names(
            [str(n) for n in names or () if isinstance(n, str)]):
        key = key_of(name)
        if len(key) < MIN_NAME or key in seen:
            continue
        seen.add(key)
        out.append(key)
    return tuple(out[:12])


async def enrich(spec: Spec) -> Optional[Spec]:
    """Step 1's model call: the names, people and look-alikes the tree does
    not hold. None when it could not be asked - the code spec stands."""
    s = _settings()
    today = time.strftime("%d %B %Y", time.gmtime())
    try:
        import credentials
        from anthropic_client import build_async_client

        client = build_async_client(credentials.active("ANTHROPIC_API_KEY"))
        response = await asyncio.wait_for(
            client.messages.create(
                model=s.watch_model, max_tokens=600, system=SPEC_SYSTEM,
                output_config={"effort": "low", "format": {
                    "type": "json_schema", "schema": SPEC_SCHEMA}},
                messages=[{"role": "user",
                           "content": f"Today is {today}.\n"
                                      f"<subject>{spec.label}</subject>"}]),
            timeout=float(s.watch_timeout_seconds))
        import metering

        metering.count_call("watch spec", s.watch_model,
                            getattr(response, "usage", None))
        if getattr(response, "stop_reason", "") == "refusal":
            # Asked and refused: the code spec stands, and is not re-asked
            # every pass.
            return Spec(key=spec.key, label=spec.label, names=spec.names,
                        people=spec.people, exclude=spec.exclude,
                        kind=spec.kind, source="refused",
                        made_at=spec.made_at, checked_at=spec.checked_at,
                        judgeable=spec.judgeable)
        text = next(b.text for b in response.content if b.type == "text")
        row = json.loads(text) or {}
    except Exception as exc:  # noqa: BLE001 - the code spec is the fallback
        _model_failed(f"spec: {type(exc).__name__}: {exc}")
        return None
    _model_answered()
    names = _clean(list(spec.names) + list(row.get("names") or ()))
    kind = row.get("kind") if row.get("kind") in KINDS else "topic"
    return Spec(key=spec.key, label=spec.label, names=names,
                people=_clean(row.get("people") or (), names)[:6],
                exclude=_clean(row.get("exclude") or (), names)[:8],
                kind=kind, source="model", made_at=time.time(),
                checked_at=spec.checked_at, judgeable=spec.judgeable)


def _model_answered() -> None:
    store().note(model_ok_at=time.time())


def _model_failed(detail: str) -> None:
    log.warning("watch: %s", detail)
    store().note(model_failed_at=time.time(), model_error=detail[:300])
    try:
        import pipeline_errors

        pipeline_errors.record("edition", "watch: the model could not be asked",
                               detail[:300], "", pipeline_errors.NOTICE)
    except Exception:  # noqa: BLE001
        log.exception("watch: could not record the failure")


# --------------------------------------------------------------------------
# 2. Detect
# --------------------------------------------------------------------------
def _about(spec: Spec, title: str) -> bool:
    """The subject is in the headline, and no look-alike is."""
    import push_stories

    if any(push_stories.phrase_in(x, title) for x in spec.exclude):
        return False
    return any(push_stories.phrase_in(p, title) for p in spec.phrases())


def _names_it(spec: Spec, text: str) -> bool:
    """The subject itself is named, not merely somebody listed for it: by
    one of its names, or - a team - by the nickname the names leave out
    because it is an everyday word ("Warriors")."""
    import push_stories

    if any(push_stories.phrase_in(n, text) for n in spec.names):
        return True
    try:
        import episode_logos

        return episode_logos.names_team(spec.label, text)
    except Exception:  # noqa: BLE001 - its own names still answer
        log.exception("watch: could not read a team's other names")
        return False


def _headlines(now: float):
    """The copy's headlines for the watch window, read once (`gdelt.
    Headlines`), or None - `detect` then asks the copy itself, as before.
    Never raises."""
    try:
        import gdelt

        if not gdelt.available()[0]:
            return None
        since = now - float(_settings().watch_window_hours) * 3600.0
        return gdelt.store().headlines(since)
    except Exception:  # noqa: BLE001 - one read a subject is still a read
        log.exception("watch: could not read the window's headlines once")
        return None


def detect(spec: Spec, now: float, remembered: Iterable[Event] = (),
           export=None, asked: Iterable = ()) -> tuple:
    """`(candidates, touched)` for one subject: the stories that name it in
    a headline and were not judged before, and the ids of known ones still
    being reported. Reads the copy, and `asked` - `(title, url, seen,
    country)` rows `looks` brought back from the services it asked (§712).
    Never raises."""
    import gdelt
    import news_clusters
    import push_stories

    s = _settings()
    since = now - float(s.watch_window_hours) * 3600.0
    rows = []
    try:
        if gdelt.available()[0]:
            export = export or gdelt.store()
            rows = list(export.naming(spec.phrases(), since, 400))
    except Exception:  # noqa: BLE001 - an unreadable copy raises nothing
        log.exception("watch: could not read the export copy")
    have = {r[1] for r in rows}
    rows += [r for r in asked or () if r[1] and r[1] not in have]
    rows = [r for r in rows if _about(spec, r[0])]
    if not rows:
        return [], []
    seen_at = {r[1]: float(r[2]) for r in rows}
    said = {r[1]: r[0] for r in rows}
    # What an article says of itself, where a service sent it (§1022).
    about = {r[1]: r[4] for r in asked or () if len(r) > 4 and r[4]}
    # Every headline here says the subject's name, and two shared words and
    # a name are all `news_clusters` asks of one story - so an album and an
    # engagement became one, and a story turned down last week swallowed
    # this week's (§716). So: the press's own grouping first, then each
    # group split on what its headlines say **besides** the name.
    own_words: set = set()
    for name in spec.names:
        own_words |= set(news_clusters.tokens(name))
    groups = []
    for group in news_clusters.cluster(
            gdelt._results([(r[0], r[1], r[2], r[3]) for r in rows]),  # noqa: SLF001
            min_outlets=1):
        groups.extend(_split(group.urls, said, own_words))
    need = max(1, int(s.watch_min_outlets))
    groups = [g for g in groups if g["outlets"] >= need]
    groups.sort(key=lambda g: (-g["outlets"], -len(g["urls"]), g["urls"][0]))
    past = [e for e in remembered if e.key == spec.key]
    candidates, touched = [], []
    for group in groups:
        words = group["words"]
        stamps = [seen_at.get(u, now) for u in group["urls"]]
        known = next((e for e in past
                      if news_clusters.same_story(words, e.words)), None)
        # Named by the subject's own name, by as many outlets as a story
        # needs - never by one that calls a player its "former" star (§1022).
        naming = {news_clusters.host(u) for u in group["urls"]
                  if _names_it(spec, said[u])}
        matched = "name" if len(naming) >= need else ""
        if known is not None:
            # A row from before `matched` was kept is not kept alive by a
            # person's name alone.
            if matched or known.matched:
                touched.append((known.id, max(stamps), group["outlets"]))
            continue
        if (sum(1 for c in candidates if bool(c.matched) == bool(matched))
                >= (PER_SUBJECT if matched else PER_SUBJECT_UNPROVEN)):
            continue
        # The judge reads the headlines as the outlets wrote them, the ones
        # that name the subject first.
        titles = list(dict.fromkeys(said[u] for u in sorted(
            group["urls"], key=lambda u: not _names_it(spec, said[u]))))[:HEADLINES]
        candidates.append(Candidate(
            spec=spec, headlines=titles, outlets=group["outlets"],
            first_seen=min(stamps), last_seen=max(stamps), words=words,
            urls=tuple(group["urls"][:8]),
            told=[e.title for e in past if e.verdict == "yes"][:5],
            summaries=tuple(dict.fromkeys(
                about[u] for u in sorted(
                    group["urls"], key=lambda u: not _names_it(spec, about.get(u, "")))
                if about.get(u))),
            matched=matched,
            people=tuple(p for p in spec.people if any(
                push_stories.phrase_in(p, said[u]) for u in group["urls"]))))
    return candidates, touched


# --------------------------------------------------------------------------
# 2a. What ties a story to the subject (§1022)
# --------------------------------------------------------------------------
#: `{(league, person): (asked at, the team the league lists them on, or ""
#: for nobody, or None for a request that failed)}`. In memory: a restart
#: asks again, one request a person.
_ROSTER: dict = {}


async def _on_roster(spec: Spec, person: str, room: list, now: float) -> tuple:
    """`(theirs, the other team)` from the league's own player list: `(True,
    "")` on this team, `(False, its name)` on another, `(None, "")` when it
    cannot say - not a team of a league BALLDONTLIE lists, nobody of that
    name, two of them, no key, no answer. The list goes back to 1946 and
    does not say who still plays, so another team may be a coach's old one:
    the caller weighs it. Asked only about somebody a headline just named,
    once a day (`rule:sweep-on-demand`)."""
    try:
        import balldontlie
        import episode_logos

        if not balldontlie.PlayerReports().diagnose()[0]:
            return None, ""
        ours: set = set()
        for name in (spec.label, spec.key):
            for found in episode_logos.named_teams(name):
                ours |= {t for t in found if t[0] in balldontlie.LEAGUES}
        elsewhere = ""
        for league in sorted({lg for lg, _k in ours}):
            held = _ROSTER.get((league, person))
            life = ROSTER_RETRY_SECONDS if held and held[1] is None else ROSTER_SECONDS
            if held is None or now - held[0] >= life:
                if room[0] <= 0:
                    continue
                room[0] -= 1
                try:
                    team = await balldontlie.team_of(league, person)
                except Exception as exc:  # noqa: BLE001 - not known, never "no"
                    log.warning("watch: %s's player list could not be read: %s",
                                league, exc)
                    team = None
                held = _ROSTER[(league, person)] = (now, team)
            if not held[1]:
                continue
            listed = {t for found in episode_logos.named_teams(held[1])
                      for t in found if t[0] == league}
            if not listed:
                continue        # a team FAM does not know by that name
            if listed & ours:
                return True, ""
            elsewhere = held[1]
        return (False, elsewhere) if elsewhere else (None, "")
    except Exception:  # noqa: BLE001 - the articles decide
        log.exception("watch: could not ask who a player is with")
        return None, ""


async def _prove(found: list, room: list, now: float) -> list:
    """The candidates something current ties to their subject, at most
    `PER_SUBJECT`, each with what did (`Candidate.matched`).

    A listing on another team outranks one mention of this one only when the
    coverage names that other team too: "Former Lakers star" of a player the
    Wizards just traded. A coach listed on the team they once played for is
    this team's, by the article that says so."""
    import episode_logos

    out = []
    for c in found:
        if not c.matched:
            said = [(p, await _on_roster(c.spec, p, room, now)) for p in c.people]
            on = next((p for p, (yes, _team) in said if yes), "")
            coverage = (*c.headlines, *c.summaries)
            if on:
                c.matched = f"roster: {on}"
            elif any(team and episode_logos.names_team(team, " . ".join(coverage))
                     for _p, (_yes, team) in said):
                log.info("watch: %r is not %s news: the league lists them "
                         "elsewhere", c.headlines[:1], c.spec.label)
            elif any(_names_it(c.spec, t) for t in coverage):
                c.matched = "article"
        if c.matched and len(out) < PER_SUBJECT:
            out.append(c)
    return out


def _unproven(events: list, specs: dict) -> list:
    """Told stories from before §1022 whose title does not name their
    subject: nothing says what tied them, so they are dropped and, while
    still reported, looked at again under the rule above."""
    return [e for e in events if e.verdict == "yes" and not e.matched
            and e.key in specs and not _names_it(specs[e.key], e.title)]


def _only_what_was_said(c: Candidate, title: str, angle: str, query: str) -> tuple:
    """`(title, angle, query, why)` with no team in them that the headlines
    and summaries do not name (`episode_logos.unsupported_teams`): a
    direction that names one is left out, a question that does is asked in
    the leading headline's own words, and a title that does makes no tile
    (`why` says so). Never raises."""
    import stories

    try:
        import episode_logos

        given = " . ".join((*c.headlines, *c.summaries))
        leagues = episode_logos.leagues_about(c.spec.label, c.spec.kind, given)
        # The league's own list tied this subject in; the headlines need not.
        allowed = c.spec.label if c.matched.startswith("roster") else ""

        def added(text: str) -> list:
            return episode_logos.unsupported_teams(text, given, leagues, allowed)

        wrong = added(title)
        if wrong:
            return title, angle, query, f"the title named {', '.join(wrong)}, which no headline does"
        wrong = added(angle)
        if wrong:
            log.warning("watch: direction dropped, it names %s and no headline "
                        "does: %r", wrong, angle)
            angle = ""
        wrong = added(query)
        if wrong:
            log.warning("watch: question replaced, it names %s and no headline "
                        "does: %r", wrong, query)
            query = f"{c.headlines[0]}: what happened and why it matters"
            if not stories._safe(query):  # noqa: SLF001
                return title, angle, query, "the question named a team no headline does"
    except Exception:  # noqa: BLE001 - a check that broke never costs a story
        log.exception("watch: could not check a tile's teams")
    return title, angle, query, ""


def _split(urls: list, said: dict, own_words: set) -> list:
    """One press cluster as the stories it holds once the subject's own
    name is set aside: `[{"urls", "outlets", "words"}]`. Greedy - a headline
    joins the first story it shares two words with (one, when it has only
    one left to share), else starts another. `words` is the story's
    fingerprint: its commonest words, never the name."""
    import news_clusters
    from collections import Counter

    stories_: list = []
    for url in urls:
        title = said.get(url, "")
        if not title:
            continue
        full = set(news_clusters.tokens(title))
        mine = (full - own_words) or full
        for story in stories_:
            shared = len(mine & set(story["count"]))
            if shared >= min(2, len(mine), len(story["count"])):
                story["urls"].append(url)
                story["count"].update(mine)
                break
        else:
            stories_.append({"urls": [url], "count": Counter(mine)})
    out = []
    for story in stories_:
        common = [w for w, _n in sorted(story["count"].items(),
                                        key=lambda kv: (-kv[1], kv[0]))][:6]
        out.append({"urls": story["urls"],
                    "outlets": len({news_clusters.host(u) for u in story["urls"]}),
                    "words": tuple(sorted(common))})
    return out


# --------------------------------------------------------------------------
# 2b. Ask (§712)
# --------------------------------------------------------------------------
def _stamp(text: str, now: float) -> float:
    """A published date as a time; 0 when it says nothing usable."""
    from datetime import datetime, timezone

    text = str(text or "").strip()
    if not text:
        return 0.0
    try:
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            when = datetime.strptime(text[:10], "%Y-%m-%d")
        except ValueError:
            return 0.0
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    # A date with no time is the whole day: count it as now-or-noon, never
    # the future.
    return min(now, when.timestamp() + (43200.0 if len(text) <= 10 else 0.0))


def _recent(rows: Iterable, now: float) -> list:
    """Only what is dated inside the watcher's window, a day at the least:
    an undated page cannot be called new."""
    floor = now - max(86400.0, float(_settings().watch_window_hours) * 3600.0)
    return [r for r in rows if r[0] and r[1] and r[2] >= floor]


def _spend(source: str) -> bool:
    """One request against the source's own daily ceiling. False once spent."""
    import trending_bank

    limit = _ceiling(source)
    if limit <= 0:
        return False
    return trending_bank.store().spend(LEDGER[source], limit)


def _ceiling(source: str, now: Optional[float] = None) -> int:
    """What this source may be asked today. GNews's is the watcher's own
    ceiling **and** what the day's allowance leaves once Trending's share is
    set aside (§848, `trending_bank.gnews_room_outside`) - whichever is
    less, so the watcher is the one refused on a short day, never Trending."""
    import trending_bank

    s = _settings()
    if source == GNEWS:
        return max(0, min(int(s.watch_gnews_daily),
                          trending_bank.gnews_room_outside(now)))
    return max(0, int(s.watch_search_daily))


async def ask_gnews(spec: Spec, now: float) -> list:
    import gnews
    from datetime import datetime, timezone

    since = datetime.fromtimestamp(
        now - max(86400.0, float(_settings().watch_window_hours) * 3600.0),
        tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    client = gnews.Client(
        spend=lambda _endpoint: _spend(GNEWS),
        ceiling=("the watcher's share of GNews today is spent "
                 "(WATCH_GNEWS_DAILY, inside GNEWS_DAILY_REQUESTS after "
                 "GNEWS_TRENDING_RESERVE)"))
    words = " ".join(spec.label.replace('"', " ").split())
    found = await client.search(f'"{words}"', since, LOOK_ARTICLES)
    return _recent([(a.title, a.url, _stamp(a.published_date, now), a.country,
                     _summary(a.description))
                    for a in found.articles], now)


def _summary(text) -> str:
    """An article's description or first passage, as the judge is shown it."""
    return " ".join(str(text or "").split())[:SUMMARY_CHARS]


def _search_blocking(spec: Spec, turn: int) -> list:
    """One search on a web backend, Perplexity and Parallel taking turns;
    the other is tried when the first fails."""
    import provider_usage
    import research

    rungs = [r for r in ("perplexity", "parallel") if research.backend_available(r)]
    if not rungs:
        raise RuntimeError("no web search backend has a key")
    rungs = rungs[turn % len(rungs):] + rungs[:turn % len(rungs)]
    error: Optional[Exception] = None
    for rung in rungs:
        call = (research._search_perplexity if rung == "perplexity"  # noqa: SLF001
                else research._search_parallel)  # noqa: SLF001
        try:
            results, _dollars = call(f"{spec.label} news", LOOK_ARTICLES,
                                     recency_days=1)
        except Exception as exc:  # noqa: BLE001 - the other rung is next
            provider_usage.record(rung, ok=False)
            error = exc
            continue
        provider_usage.record(rung)
        return results
    raise error or RuntimeError("no web search backend answered")


async def ask_search(spec: Spec, now: float, turn: int = 0) -> list:
    if not _spend(SEARCH):
        return []
    results = await asyncio.to_thread(_search_blocking, spec, turn)
    return _recent([(str(getattr(r, "title", "") or ""),
                     str(getattr(r, "url", "") or ""),
                     _stamp(getattr(r, "published_date", ""), now), "",
                     _summary(next(iter(getattr(r, "highlights", None) or ()), "")))
                    for r in results or ()], now)


def _due(looked: dict, key: str, source: str, now: float, hours: float) -> bool:
    return now - looked.get((key, source), 0.0) >= max(0.0, hours) * 3600.0


def _per_pass(daily: int) -> int:
    """How many of a day's requests one pass may make: an even share,
    rounded up, so the ceiling lasts the day rather than the morning."""
    if int(daily) <= 0:
        return 0
    passes = max(1.0, 86400.0 / max(60.0, float(_settings().watch_seconds)))
    return max(1, int(int(daily) / passes + 0.999))


async def looks(specs: list, now: float, quiet: Iterable[str] = ()) -> tuple:
    """Ask the services about these subjects, most followed first:
    `({key: rows}, counts)`. `specs` are judgeable ones only, in order;
    `quiet` is the keys nothing has been found about, which the web search
    is kept for. A failure is counted, recorded and never raised."""
    s = _settings()
    out: dict = {}
    counts = {GNEWS: 0, SEARCH: 0, "failed": 0}
    if not specs:
        return out, counts
    state = store().state()
    looked = store().looked()

    async def one(spec: Spec, source: str, call) -> None:
        try:
            rows = await call
        except Exception as exc:  # noqa: BLE001 - one look never ends a pass
            counts["failed"] += 1
            detail = f"{source}: {type(exc).__name__}: {exc}"[:200]
            log.warning("watch: could not ask %s", detail)
            store().note(**{f"{source}_error": detail, f"{source}_error_at": now})
            # -1: asked and not answered. The gap still applies, and the
            # subject is not counted as looked for (`looked_for`).
            store().note_look(spec.key, source, now, -1)
            return
        counts[source] += 1
        store().note_look(spec.key, source, now, len(rows))
        if rows:
            out.setdefault(spec.key, []).extend(rows)

    try:
        import gnews

        gnews_ok = gnews.available()[0]
    except Exception:  # noqa: BLE001
        gnews_ok = False
    # Whoever has waited longest first, most followed among equals: a fixed
    # most-followed order asked about the same head every time and never
    # reached the rest (§716).
    def waiting(source: str) -> list:
        return sorted(specs, key=lambda sp: looked.get((sp.key, source), 0.0))

    left = _per_pass(s.watch_gnews_daily) if gnews_ok else 0
    for spec in waiting(GNEWS):
        if left <= 0:
            break
        if _due(looked, spec.key, GNEWS, now, s.watch_gnews_hours):
            left -= 1
            await one(spec, GNEWS, ask_gnews(spec, now))

    try:
        import research

        search_ok = any(research.backend_available(r)
                        for r in ("perplexity", "parallel"))
    except Exception:  # noqa: BLE001
        search_ok = False
    left = _per_pass(s.watch_search_daily) if search_ok else 0
    turn = int(state.get("search_turn") or 0)
    wanted = set(quiet)
    for spec in waiting(SEARCH):
        if left <= 0:
            break
        if (spec.key in wanted and spec.key not in out
                and _due(looked, spec.key, SEARCH, now, s.watch_search_hours)):
            left -= 1
            turn += 1
            await one(spec, SEARCH, ask_search(spec, now, turn))
    store().note(search_turn=turn)
    return out, counts


# --------------------------------------------------------------------------
# 2c. A followed company's price (§714)
# --------------------------------------------------------------------------
#: Listing lookups in one pass, and how long "Tiingo lists nothing by that
#: name" is believed before it is asked again.
LISTINGS_PER_PASS = 5
LISTING_RETRY_SECONDS = 7 * 86400.0


def _listing_named(row: dict, spec: Spec) -> bool:
    """Whether Tiingo's row is this subject and not merely the first thing
    its search returned (`rule:live-facts`: resolution from the provider's
    catalogue, never a guess): the listing's name says one of the subject's
    names, or the subject is the ticker itself."""
    import push_stories

    name = str(row.get("name") or "")
    ticker = str(row.get("ticker") or "").lower()
    return (ticker == spec.key.replace(" ", "")
            or any(push_stories.phrase_in(n, name) for n in spec.names))


async def resolve_listings(specs: list, followers: dict, now: float) -> int:
    """Look up, once each, the followed organisations nobody has looked up:
    how many were asked. A subject is asked about only when its spec says it
    is an organisation - a team or a town is never searched for as a stock.
    Never raises."""
    s = _settings()
    if int(s.watch_listings) <= 0 or not getattr(s, "tiingo_api_key", ""):
        return 0
    try:
        import live_sources
        import tiingo

        if (live_sources.configured().get("markets") or "") != "tiingo":
            return 0
        known = store().listings()
        asked = 0
        for spec in specs:
            have = known.get(spec.key)
            if have is not None:
                if have[2] != followers.get(spec.key, 0):
                    store().followed_listing(spec.key, followers.get(spec.key, 0))
                if have[1] or now - have[3] < LISTING_RETRY_SECONDS:
                    continue
            if spec.kind != "organisation" or asked >= LISTINGS_PER_PASS:
                continue
            asked += 1
            try:
                rows = await tiingo.TiingoSource()._search(spec.label)  # noqa: SLF001
            except Exception as exc:  # noqa: BLE001 - asked again next pass
                log.warning("watch: no listing lookup for %r: %s", spec.label, exc)
                store().note(listing_error=f"{type(exc).__name__}: {exc}"[:200],
                             listing_error_at=now)
                break
            best = tiingo.pick_listing(
                [r for r in rows if isinstance(r, dict) and _listing_named(r, spec)],
                spec.label)
            store().save_listing(
                spec.key, spec.label,
                str(best["ticker"]).upper() if best else "",
                str((best or {}).get("name") or ""),
                followers.get(spec.key, 0), now)
        return asked
    except Exception:  # noqa: BLE001
        log.exception("watch: could not resolve followed listings")
        return 0


def symbol_for(name: str) -> str:
    """The ticker the watcher resolved for one followed subject (§714), ""
    when it has none or it was never looked up. Read for the price card
    beside the scores (§720, `topics.followed_quotes`). Never raises."""
    try:
        if not enabled():
            return ""
        row = store().listings().get(key_of(name))
        return (row[1] if row else "") or ""
    except Exception:  # noqa: BLE001
        return ""


def listings() -> dict:
    """`{SYMBOL: label}` for the followed companies Tiingo lists, most
    followed first, at most `WATCH_LISTINGS`: what the markets sweep adds to
    its watchlist. Empty when the watcher is off. Never raises."""
    try:
        if not enabled():
            return {}
        cap = int(_settings().watch_listings)
        if cap <= 0:
            return {}
        rows = [(label, symbol, n) for label, symbol, n, _at
                in store().listings().values() if symbol]
        rows.sort(key=lambda r: (-r[2], r[1]))
        return {symbol: label for label, symbol, _n in rows[:cap]}
    except Exception:  # noqa: BLE001 - the sweep prices its own list
        log.exception("watch: could not read the followed listings")
        return {}


# --------------------------------------------------------------------------
# 3. Judge
# --------------------------------------------------------------------------
def judge_prompt(candidates: list) -> str:
    lines = [time.strftime("Today is %A %d %B %Y.", time.gmtime())]
    for n, c in enumerate(candidates, 1):
        lines.append(f"<story n=\"{n}\">")
        lines.append(f"subject: {c.spec.label} ({c.spec.kind})")
        lines.append(f"outlets: {c.outlets}")
        lines.extend(f"headline: {h}" for h in c.headlines)
        lines.extend(f"summary: {t}" for t in c.summaries[:SUMMARIES])
        lines.append("already told: " + ("; ".join(c.told) if c.told else "nothing"))
        lines.append("</story>")
    return "\n".join(lines)


async def judge(candidates: list, now: Optional[float] = None) -> Optional[list]:
    """One call for a batch: an `Event` per candidate, `verdict` yes or no.
    None when the judge could not be asked - **nothing is made, and nothing
    is remembered**, so the same stories are judged on the next pass."""
    import stories

    now = time.time() if now is None else now
    if not candidates:
        return []
    s = _settings()
    try:
        import credentials
        from anthropic_client import build_async_client

        client = build_async_client(credentials.active("ANTHROPIC_API_KEY"))
        response = await asyncio.wait_for(
            client.messages.create(
                model=s.watch_model, max_tokens=3000, system=JUDGE_SYSTEM,
                output_config={"effort": "low", "format": {
                    "type": "json_schema", "schema": JUDGE_SCHEMA}},
                messages=[{"role": "user", "content": judge_prompt(candidates)}]),
            timeout=float(s.watch_timeout_seconds))
        import metering

        metering.count_call("watch judge", s.watch_model,
                            getattr(response, "usage", None))
        if getattr(response, "stop_reason", "") == "refusal":
            raise ValueError("the judge refused")
        text = next(b.text for b in response.content if b.type == "text")
        rows = (json.loads(text) or {}).get("verdicts") or []
    except Exception as exc:  # noqa: BLE001 - fail closed, and say so
        _model_failed(f"judge: {type(exc).__name__}: {exc}")
        return None
    _model_answered()
    by_n = {}
    for row in rows:
        try:
            by_n[int(row.get("n", 0))] = row
        except (TypeError, ValueError, AttributeError):
            continue
    out = []
    for n, c in enumerate(candidates, 1):
        row = by_n.get(n)
        if not isinstance(row, dict):
            # Left out of the answer: not a no. Nothing is kept, so it is
            # judged on the next pass (§716).
            continue
        title = " ".join(str(row.get("title") or "").split())
        angle = " ".join(str(row.get("direction") or "").split())
        query = " ".join(str(row.get("query") or "").split())
        yes = bool(row.get("about") and row.get("matters") and row.get("new")
                   and not row.get("former") and title and query)
        # A title is what the headlines say happened, never a result
        # (`rule:score-guard`): a hit is a no, logged like every other.
        if yes and not (stories._safe(title) and stories._safe(angle)  # noqa: SLF001
                        and stories._safe(query)):  # noqa: SLF001
            yes, row = False, {**row, "why": "the tile stated a result"}
        if yes:
            title, angle, query, wrong = _only_what_was_said(c, title, angle, query)
            if wrong:
                yes, row = False, {**row, "why": wrong}
                log.warning("watch: no tile, %s: %r", wrong, title)
        if yes:
            # Its own name, and only the people the headlines name: the rest
            # of the list is a model's memory (§1022).
            query = stories.pin_query(query, c.spec.names[:1] + c.people[:2])
        out.append(Event(
            id=c.id, key=c.spec.key, label=c.spec.label,
            title=title if yes else (c.headlines[0] if c.headlines else ""),
            angle=angle if yes else "", query=query if yes else "",
            why=" ".join(str(row.get("why") or "no verdict returned").split()),
            outlets=c.outlets, first_seen=c.first_seen, last_seen=c.last_seen,
            words=c.words, urls=c.urls, verdict="yes" if yes else "no",
            headlines=tuple(c.headlines), matched=c.matched))
    return out


# --------------------------------------------------------------------------
# The pass
# --------------------------------------------------------------------------
async def run_pass(subjects: Iterable[dict], now: Optional[float] = None) -> dict:
    """One look at everything followed. `subjects` is `[{"label", "followers",
    "sendable"}]` from the caller, which is who knows about accounts. Returns
    the pass's report; never raises."""
    import gdelt

    now = time.time() if now is None else now
    report = {"at": now, "subjects": 0, "checked": 0, "candidates": 0,
              "judged": 0, "made": 0, "turned_down": 0, "still_reported": 0,
              "untied": 0, "specs_enriched": 0, "detail": ""}
    if not enabled():
        report["detail"] = "off (WATCH=0)"
        return report
    try:
        wanted: dict = {}
        for row in subjects or ():
            key = key_of(row.get("label") or "")
            if len(key) < MIN_NAME:
                continue
            kept = wanted.setdefault(key, {"label": row["label"], "followers": 0,
                                           "sendable": False})
            kept["followers"] += int(row.get("followers") or 1)
            kept["sendable"] = kept["sendable"] or bool(row.get("sendable"))
        report["subjects"] = len(wanted)
        # The copy is one place to look and the services are the others
        # (§712): a pass runs while it can read or ask at least one.
        ok, why = gdelt.available()
        newest = gdelt.store().newest() if ok else 0.0
        copy_ok = bool(ok and newest and now - newest <= gdelt.STALE_AFTER_SECONDS)
        s = _settings()
        can_ask = _can_ask()
        # A followed company's listing is asked of Tiingo whatever else is
        # (§714): prices need neither a news copy nor a news service.
        can_list = bool(int(s.watch_listings) > 0
                        and getattr(s, "tiingo_api_key", ""))
        if not copy_ok and not can_ask and not can_list:
            report["detail"] = ("nothing to read or ask: "
                                + (why if not ok else "the news copy is stale")
                                + ", and no news service has a key")
            _note_pass(report)
            return report
        order = sorted(wanted, key=lambda k: (-wanted[k]["followers"], k))
        order = order[:max(1, int(s.watch_max_subjects))]
        specs = await asyncio.to_thread(store().specs)
        remembered = await asyncio.to_thread(store().remembered,
                                             now - MEMORY_SECONDS)
        for event in _unproven(remembered, specs):
            await asyncio.to_thread(store().drop_event, event.id)
            remembered.remove(event)
        candidates, judgeable, enriched = [], {}, 0
        ready: dict = {}
        for key in order:
            want = wanted[key]
            spec = specs.get(key)
            if spec is None:
                spec = code_spec(key, want["label"])
                store().save_spec(spec)
            old = spec.source == "model" and now - spec.made_at >= SPEC_LIFE_SECONDS
            if ((spec.source == "code" or old) and want["sendable"]
                    and enriched < SPECS_PER_PASS):
                enriched += 1
                # An old list is made again from the subject's own names,
                # never from the last answer's.
                better = await enrich(dataclasses.replace(
                    code_spec(key, want["label"]), checked_at=spec.checked_at,
                    judgeable=spec.judgeable) if old else spec)
                if better is not None:
                    spec = better
                    store().save_spec(spec)
                    report["specs_enriched"] += 1
            judgeable[key] = want["sendable"]
            ready[key] = spec

        window: list = []

        def read(asked: dict) -> None:
            # The window's headlines once for the whole pass, and for both
            # reads of it (§761): it was one read of them a subject.
            if not window:
                window.append(_headlines(now))
            for key in order:
                found, touched = detect(ready[key], now, remembered,
                                        export=window[0],
                                        asked=asked.get(key, ()))
                for event_id, seen, outlets in touched:
                    if event_id not in moved:
                        moved.add(event_id)
                        report["still_reported"] += 1
                    store().touch(event_id, seen, outlets)
                if judgeable[key]:
                    found_for[key] = found

        moved: set = set()
        found_for: dict = {}
        room = [ROSTER_PER_PASS]

        async def prove() -> None:
            """Only what something current ties to its subject (§1022). What
            is left out is counted: it is where a true story would be lost."""
            untied = 0
            for key in list(found_for):
                found = found_for[key]
                found_for[key] = await _prove(found, room, now)
                untied += sum(1 for c in found if not c.matched)
            report["untied"] = untied

        await asyncio.to_thread(read, {})
        await prove()
        if can_ask:
            # Asked about: every subject whose name may leave, most followed
            # first; the web search only where nothing was found at all.
            current = {e.key for e in remembered
                       if e.verdict == "yes" and e.current(now)}
            sendable = [ready[k] for k in order if judgeable[k]]
            nothing = [k for k in order if judgeable[k]
                       and not found_for.get(k) and k not in current]
            asked, counts = await looks(sendable, now, nothing)
            report["asked"] = counts
            if asked:
                await asyncio.to_thread(read, asked)
                await prove()
        for key in order:
            candidates.extend(found_for.get(key, ()))
        report["listings_asked"] = await resolve_listings(
            [ready[k] for k in order if judgeable[k]],
            {k: wanted[k]["followers"] for k in order}, now)
        report["candidates"] = len(candidates)
        candidates.sort(key=lambda c: (-c.outlets, c.spec.key))
        cap = max(0, int(s.watch_max_judged))
        # A subject with a story nobody has judged yet is not "checked":
        # past the pass's ceiling, in a batch the judge did not answer, or
        # left out of its answer (§716).
        unjudged = {c.spec.key for c in candidates[cap:]}
        candidates = candidates[:cap]
        for start in range(0, len(candidates), JUDGE_BATCH):
            batch = candidates[start:start + JUDGE_BATCH]
            verdicts = await judge(batch, now)
            if verdicts is None:
                report["detail"] = "the judge could not be asked; nothing made"
                unjudged |= {c.spec.key for c in candidates[start:]}
                break
            answered = {e.id for e in verdicts}
            unjudged |= {c.spec.key for c in batch if c.id not in answered}
            for event in verdicts:
                store().save_event(event, now)
                report["judged"] += 1
                report["made" if event.verdict == "yes" else "turned_down"] += 1
        # **Watched means looked for in the news, by something that
        # answered** (§716). The copy covers every subject. Without it a
        # subject counts only while a service answered about it inside the
        # longest gap between two looks - never because a key exists, a
        # ceiling was spent, or a request failed.
        if copy_ok:
            looked_for = set(order)
        else:
            gap = max(float(s.watch_gnews_hours), float(s.watch_search_hours))
            looked_for = store().answered(now - (gap * 3600.0 + 2 * max(
                60.0, float(s.watch_seconds))))
        checked = [k for k in order if k in looked_for and k not in unjudged]
        await asyncio.to_thread(store().checked, checked, judgeable, now)
        report["checked"] = len(checked)
        await asyncio.to_thread(store().prune, now)
    except Exception as exc:  # noqa: BLE001 - a pass never takes the loop down
        log.exception("watch: the pass failed")
        report["detail"] = f"{type(exc).__name__}: {exc}"
    _note_pass(report)
    _forget_snapshot()
    return report


def _note_pass(report: dict) -> None:
    """Keep the pass's report. Never raises: a store that cannot be written
    is already the pass's own failure."""
    try:
        store().note(last_pass=report)
    except Exception:  # noqa: BLE001
        log.exception("watch: could not keep the pass's report")


def _can_ask() -> bool:
    """Whether any service the watcher asks has a key and a ceiling."""
    s = _settings()
    try:
        import gnews
        import research

        if int(s.watch_gnews_daily) > 0 and gnews.available()[0]:
            return True
        return int(s.watch_search_daily) > 0 and any(
            research.backend_available(r) for r in ("perplexity", "parallel"))
    except Exception:  # noqa: BLE001
        return False


async def run_forever(subjects, initial_delay: float = 0.0, after=None) -> None:
    """Pass on the news copy's own clock. `subjects` is a callable returning
    what `run_pass` takes; `after(report)` is called once a pass made
    something, for the caller to write an active playlist's new episode
    ahead. Runs for the server's life."""
    if not enabled():
        log.info("watch: off (WATCH=0)")
        return
    import metering

    metering.attribute_task("watch")
    if initial_delay > 0:
        await asyncio.sleep(initial_delay)
    while True:
        try:
            wanted = await asyncio.to_thread(subjects)
            report = await run_pass(wanted)
            log.info("watch: %s subjects, %s candidates, %s made%s",
                     report["subjects"], report["candidates"], report["made"],
                     f" ({report['detail']})" if report["detail"] else "")
            if after is not None and report.get("made"):
                done = after(report)
                if asyncio.iscoroutine(done):
                    await done
        except Exception:  # noqa: BLE001
            log.exception("watch: the pass failed")
        await asyncio.sleep(max(60.0, float(_settings().watch_seconds)))


# --------------------------------------------------------------------------
# 5 and 6. Place, and say when there is nothing
# --------------------------------------------------------------------------
def _snapshot(now: float) -> dict:
    """The store as the page-load path reads it: current events by subject,
    and which subjects are being watched right now. Reused for
    `SNAPSHOT_SECONDS`, so a page costs no query."""
    held = _SNAPSHOT
    if _snapshot_serves(held, now):
        return held
    # One builder at a time (§788). With an older snapshot in hand nobody
    # waits for the builder: they read the older one, as a page always may.
    if not _SNAPSHOT_LOCK.acquire(blocking=not held):
        return held
    try:
        held = _SNAPSHOT
        if _snapshot_serves(held, now):
            return held
        return _build_snapshot(now)
    finally:
        _SNAPSHOT_LOCK.release()


def _snapshot_serves(held: dict, now: float) -> bool:
    """Whether a caller at `now` reads the held snapshot rather than
    building one. Any caller *behind* the clock that built it does, however
    far behind (§788): a request that had been running for 25 seconds
    rebuilt it stamped 25 seconds ago, the next request found that stale
    and rebuilt it, and the two took turns - every call a read of the whole
    table, on the two routes every launch asks. Only a caller a full
    `SNAPSHOT_SECONDS` *ahead* builds."""
    return bool(held) and now - held.get("at", 0.0) < SNAPSHOT_SECONDS


def _build_snapshot(now: float) -> dict:
    global _SNAPSHOT
    events: dict = {}
    last: dict = {}
    alive: set = set()
    try:
        if enabled():
            state = store().state()
            s = _settings()
            window = 2.5 * max(60.0, float(s.watch_seconds))
            model_ok = (float(state.get("model_ok_at") or 0)
                        > float(state.get("model_failed_at") or 0))
            for event in store().told(now - MEMORY_SECONDS):
                last.setdefault(event.key, event.last_seen)
                if event.current(now):
                    events.setdefault(event.key, []).append(event)
            if model_ok:
                alive = {key for key, spec in store().specs().items()
                         if spec.judgeable and now - spec.checked_at < window}
    except Exception:  # noqa: BLE001 - the page falls back to how it was
        log.exception("watch: could not read the store")
        events, last, alive = {}, {}, set()
    _SNAPSHOT = {"at": now, "events": events, "last": last, "alive": alive}
    return _SNAPSHOT


def alive(name: str, now: Optional[float] = None) -> bool:
    """Whether this subject is demonstrably being watched: checked on the
    last pass, judgeable, and the last model call answered."""
    now = time.time() if now is None else now
    return key_of(name) in _snapshot(now)["alive"]


def events_for(name: str, now: Optional[float] = None) -> list:
    """The subject's current events, loudest first."""
    now = time.time() if now is None else now
    found = list(_snapshot(now)["events"].get(key_of(name), ()))
    return sorted(found, key=lambda e: (-e.outlets, -e.last_seen, e.id))


def for_names(names: Iterable[str], now: Optional[float] = None):
    """What a playlist item following these names plays: `(EVENT, event)`,
    `(QUIET, when the subject last had one, or 0)`, or None - not watched,
    so the item is its daily episode as before."""
    now = time.time() if now is None else now
    names = [n for n in names or () if key_of(n)]
    if not names or not enabled():
        return None
    for name in names:
        found = events_for(name, now)
        if found:
            return (EVENT, found[0])
    if all(alive(name, now) for name in names):
        snap = _snapshot(now)
        return (QUIET, max((snap["last"].get(key_of(n), 0.0) for n in names),
                           default=0.0))
    return None


def tile(event: Event, tags: Iterable[str] = (), now: Optional[float] = None):
    """The event as a browse tile: a title and a direction, written on tap."""
    import topics

    now = time.time() if now is None else now
    span = max(1.0, float(_settings().watch_event_hours) * 3600.0)
    tags = tuple(dict.fromkeys(tags))
    return topics.Topic(
        id=event.id, title=event.title, subtitle=event.angle, query=event.query,
        tags=tags, icon=topics._icon_for_tags(tags),  # noqa: SLF001
        angle=event.angle, source="watch",
        category=_subject_node(tags, f"{event.query} {event.title}"),
        freshness=round(max(0.05, 1.0 - (now - event.last_seen) / span), 3),
        coverage=event.outlets, last_seen=event.last_seen)


def _subject_node(tags, words: str = "") -> str:
    """The tree node of the subject an event was found for, as the tile's
    category, or "" (12.2, the owner: a Lakers story and a Dodgers story
    both wore one city's picture under WORLD). The judge said the event is
    about this subject, so its picture is the subject's, never whichever
    node on another branch the headline's other words happen to name.

    **Unless the words name something beneath it** (`words`): a follow of
    the NFL whose event is an Eagles signing wears the Eagles, as it did -
    the words decide then, kept to the subject's facet by
    `thumbnails._within_facets`. A heading is no subject.
    `Topic.category` decides only the picture and its facet word."""
    try:
        import categories
        import topics

        node = next(iter(tags or ()), "")
        if not node or node in topics.FACETS:
            return ""
        tree = topics.category_tree()
        if not categories.holds(tree, node):
            return ""
        for named in (tree.match(words) if words else ()):
            if named != node and node in tree.ancestors(named):
                return ""
        return node
    except Exception:  # noqa: BLE001 - the words decide, as before
        return ""


def tiles_for(subjects: Iterable, now: Optional[float] = None) -> list:
    """`[(tile, label)]` for these chosen subjects (`topics.ChosenSubject`),
    one subject at a time so one loud subject is not the whole rail."""
    now = time.time() if now is None else now
    if not enabled():
        return []
    queues = []
    for subject in subjects or ():
        found = events_for(subject.name, now)[:PER_SUBJECT]
        if found:
            queues.append([(tile(e, subject.tags, now), subject.label)
                           for e in found])
    out, seen = [], set()
    while any(queues):
        for queue in queues:
            if queue:
                item = queue.pop(0)
                if item[0].id not in seen:
                    seen.add(item[0].id)
                    out.append(item)
    return out


def query_for(tile_id: str) -> str:
    """The question a watch tile asks, for the server's "is this a tile I
    serve" check. Empty for an id that is not a current event."""
    if not tile_id.startswith(ID_PREFIX):
        return ""
    try:
        event = store().event(tile_id)
    except Exception:  # noqa: BLE001
        return ""
    # Kept for the week it is remembered: a client holding yesterday's page
    # still taps a tile FAM served.
    return event.query if event and event.verdict == "yes" else ""


def _asked_today(now: float) -> dict:
    """Requests made today against each ceiling, for /api/health."""
    import trending_bank

    bank = trending_bank.store()
    return {src: {"used": bank.spent(LEDGER[src], now), "of": _ceiling(src, now)}
            for src in (GNEWS, SEARCH)}


def report(now: Optional[float] = None) -> dict:
    """For `/api/health`: whether it is on, the last pass, and whether the
    last model call answered. Never raises."""
    now = time.time() if now is None else now
    s = _settings()
    out = {"enabled": enabled(),
           "every_seconds": float(s.watch_seconds),
           "window_hours": float(s.watch_window_hours),
           "event_hours": float(s.watch_event_hours),
           "min_outlets": int(s.watch_min_outlets),
           "model": s.watch_model}
    try:
        state = store().state()
        snap = _snapshot(now)
        out.update(
            last_pass=state.get("last_pass"),
            model_ok_at=state.get("model_ok_at"),
            model_failed_at=state.get("model_failed_at"),
            model_error=(state.get("model_error")
                         if float(state.get("model_failed_at") or 0)
                         > float(state.get("model_ok_at") or 0) else None),
            asked_today=_asked_today(now),
            followed_listings=len(listings()),
            ask_errors={src: state.get(f"{src}_error")
                        for src in (GNEWS, SEARCH)
                        if state.get(f"{src}_error")},
            watching=len(snap["alive"]),
            current_events=sum(len(v) for v in snap["events"].values()))
    except Exception as exc:  # noqa: BLE001 - never break the health page
        out["error"] = str(exc)
    return out
