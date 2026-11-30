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
* **State a score or a figure.** A title says what the outlets' headlines
  say happened; `stories._safe` still refuses the words of a result.
"""
from __future__ import annotations

import asyncio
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
#: Shortest name worth matching (`push_stories.MIN_NAME`'s reason).
MIN_NAME = 3
#: How long a read of the store is reused by the page-load path.
SNAPSHOT_SECONDS = 20.0

KINDS = ("team", "person", "organisation", "place", "show", "topic")

SPEC_SYSTEM = (
    "You help a news app recognise headlines about one subject a listener "
    "follows. Given the subject, list: the names a headline would actually "
    "use for it (the full name, the short name, a nickname - only ones that "
    "mean nothing else); the few people it currently turns on, by full name "
    "(a team's head coach and star player, a company's chief executive); "
    "and look-alikes a headline could be confused with, to leave out (another "
    "team with the same nickname, another place with the same name). Give "
    "only what you are confident of; an empty list is a fine answer. Never "
    "a single everyday word as a name."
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
    "headlines of the outlets running it, how many outlets that is, and "
    "what followers of the subject were already told.\n\n"
    "Answer three questions, strictly.\n"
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
    "new: is it different from everything they were already told?\n\n"
    "When all three are yes, write the tile. title: what happened, in up to "
    "ten words, saying only what the headlines say - no score, no figure "
    "the headlines do not give. direction: up to twelve words on what the "
    "episode will explain. query: 6-16 words, the question the episode "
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
                    "title": {"type": "string"},
                    "direction": {"type": "string"},
                    "query": {"type": "string"},
                    "why": {"type": "string"},
                },
                "required": ["n", "about", "matters", "new", "title",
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
            db.execute("CREATE INDEX IF NOT EXISTS watch_events_key"
                       " ON watch_events (key, last_seen)")
            db.execute("""CREATE TABLE IF NOT EXISTS watch_state (
                name TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '')""")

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
                   " first_seen, last_seen, words, urls, verdict")

    @staticmethod
    def _event(row) -> Event:
        return Event(row[0], row[1], row[2], row[3], row[4], row[5], row[6],
                     int(row[7] or 0), float(row[8]), float(row[9]),
                     tuple(json.loads(row[10] or "[]")),
                     tuple(json.loads(row[11] or "[]")), row[12] or "no")

    def remembered(self, since: float) -> list:
        """Every story judged since `since`, told or turned down."""
        with self._connect() as db:
            rows = db.execute(
                f"SELECT {self._EVENT_COLS} FROM watch_events"
                " WHERE last_seen >= ? ORDER BY last_seen DESC",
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
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (event.id, event.key, event.label, event.title[:200],
                 event.angle[:200], event.query[:300], event.why[:300],
                 event.outlets, event.first_seen, event.last_seen,
                 json.dumps(list(event.words)), json.dumps(list(event.urls)),
                 event.verdict, now))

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
            db.execute("DELETE FROM watch_state")
        return n


_STORE: Optional[WatchStore] = None
_SNAPSHOT: dict = {}


def store() -> WatchStore:
    global _STORE
    if _STORE is None:
        _STORE = WatchStore()
    return _STORE


def reset(watch_store: Optional[WatchStore] = None) -> None:
    """Forget process state (and use this store). For tests and a wipe."""
    global _STORE
    _STORE = watch_store
    _SNAPSHOT.clear()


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
                           "content": f"<subject>{spec.label}</subject>"}]),
            timeout=float(s.watch_timeout_seconds))
        import metering

        metering.count_call("watch spec", s.watch_model,
                            getattr(response, "usage", None))
        if getattr(response, "stop_reason", "") == "refusal":
            return None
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


def detect(spec: Spec, now: float, remembered: Iterable[Event] = (),
           export=None) -> tuple:
    """`(candidates, touched)` for one subject: the stories in the copy that
    name it in a headline and were not judged before, and the ids of known
    ones still being reported. A local read; never raises."""
    import gdelt
    import news_clusters

    s = _settings()
    since = now - float(s.watch_window_hours) * 3600.0
    try:
        export = export or gdelt.store()
        rows = export.naming(spec.phrases(), since, 400)
    except Exception:  # noqa: BLE001 - an unreadable copy raises nothing
        log.exception("watch: could not read the export copy")
        return [], []
    rows = [r for r in rows if _about(spec, r[0])]
    if not rows:
        return [], []
    seen_at = {r[1]: float(r[2]) for r in rows}
    groups = news_clusters.cluster(
        gdelt._results([(r[0], r[1], r[2], r[3]) for r in rows]),  # noqa: SLF001
        min_outlets=max(1, int(s.watch_min_outlets)))
    past = [e for e in remembered if e.key == spec.key]
    candidates, touched = [], []
    for group in groups:
        words = tuple(sorted(group.core() or news_clusters.tokens(group.headline())))
        stamps = [seen_at.get(u, now) for u in group.urls]
        known = next((e for e in past
                      if news_clusters.same_story(words, e.words)), None)
        if known is not None:
            touched.append((known.id, max(stamps), group.outlets))
            continue
        if len(candidates) >= PER_SUBJECT:
            continue
        titles = list(dict.fromkeys(group.titles))[:HEADLINES]
        candidates.append(Candidate(
            spec=spec, headlines=titles, outlets=group.outlets,
            first_seen=min(stamps), last_seen=max(stamps), words=words,
            urls=tuple(group.urls[:8]),
            told=[e.title for e in past if e.verdict == "yes"][:5]))
    return candidates, touched


# --------------------------------------------------------------------------
# 3. Judge
# --------------------------------------------------------------------------
def judge_prompt(candidates: list) -> str:
    lines = []
    for n, c in enumerate(candidates, 1):
        lines.append(f"<story n=\"{n}\">")
        lines.append(f"subject: {c.spec.label} ({c.spec.kind})")
        lines.append(f"outlets: {c.outlets}")
        lines.extend(f"headline: {h}" for h in c.headlines)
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
        row = by_n.get(n) or {}
        title = " ".join(str(row.get("title") or "").split())
        angle = " ".join(str(row.get("direction") or "").split())
        query = " ".join(str(row.get("query") or "").split())
        yes = bool(row.get("about") and row.get("matters") and row.get("new")
                   and title and query)
        # A title is what the headlines say happened, never a result
        # (`rule:score-guard`): a hit is a no, logged like every other.
        if yes and not (stories._safe(title) and stories._safe(angle)  # noqa: SLF001
                        and stories._safe(query)):  # noqa: SLF001
            yes, row = False, {**row, "why": "the tile stated a result"}
        if yes:
            query = stories.pin_query(query, c.spec.names[:1] + c.spec.people[:2])
        out.append(Event(
            id=c.id, key=c.spec.key, label=c.spec.label,
            title=title if yes else (c.headlines[0] if c.headlines else ""),
            angle=angle if yes else "", query=query if yes else "",
            why=" ".join(str(row.get("why") or "no verdict returned").split()),
            outlets=c.outlets, first_seen=c.first_seen, last_seen=c.last_seen,
            words=c.words, urls=c.urls, verdict="yes" if yes else "no"))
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
              "specs_enriched": 0, "detail": ""}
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
        ok, why = gdelt.available()
        if not ok:
            report["detail"] = f"no news copy to read: {why}"
            store().note(last_pass=report)
            return report
        newest = gdelt.store().newest()
        if not newest or now - newest > gdelt.STALE_AFTER_SECONDS:
            report["detail"] = "the news copy is stale; nothing was checked"
            store().note(last_pass=report)
            return report
        s = _settings()
        order = sorted(wanted, key=lambda k: (-wanted[k]["followers"], k))
        order = order[:max(1, int(s.watch_max_subjects))]
        specs = store().specs()
        remembered = store().remembered(now - MEMORY_SECONDS)
        candidates, judgeable, enriched = [], {}, 0
        for key in order:
            want = wanted[key]
            spec = specs.get(key)
            if spec is None:
                spec = code_spec(key, want["label"])
                store().save_spec(spec)
            if (spec.source == "code" and want["sendable"]
                    and enriched < SPECS_PER_PASS):
                enriched += 1
                better = await enrich(spec)
                if better is not None:
                    spec = better
                    store().save_spec(spec)
                    report["specs_enriched"] += 1
            judgeable[key] = want["sendable"]
            found, touched = await asyncio.to_thread(detect, spec, now, remembered)
            for event_id, seen, outlets in touched:
                store().touch(event_id, seen, outlets)
                report["still_reported"] += 1
            if want["sendable"]:
                candidates.extend(found)
        store().checked(order, judgeable, now)
        report["checked"] = len(order)
        report["candidates"] = len(candidates)
        candidates.sort(key=lambda c: (-c.outlets, c.spec.key))
        candidates = candidates[:max(0, int(s.watch_max_judged))]
        for start in range(0, len(candidates), JUDGE_BATCH):
            verdicts = await judge(candidates[start:start + JUDGE_BATCH], now)
            if verdicts is None:
                report["detail"] = "the judge could not be asked; nothing made"
                break
            for event in verdicts:
                store().save_event(event, now)
                report["judged"] += 1
                report["made" if event.verdict == "yes" else "turned_down"] += 1
        store().prune(now)
    except Exception as exc:  # noqa: BLE001 - a pass never takes the loop down
        log.exception("watch: the pass failed")
        report["detail"] = f"{type(exc).__name__}: {exc}"
    store().note(last_pass=report)
    _SNAPSHOT.clear()
    return report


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
                after(report)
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
    made = _SNAPSHOT.get("at", 0.0)
    if _SNAPSHOT and 0 <= now - made < SNAPSHOT_SECONDS:
        return _SNAPSHOT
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
            for event in store().remembered(now - MEMORY_SECONDS):
                if event.verdict != "yes":
                    continue
                last.setdefault(event.key, event.last_seen)
                if event.current(now):
                    events.setdefault(event.key, []).append(event)
            if model_ok:
                alive = {key for key, spec in store().specs().items()
                         if spec.judgeable and now - spec.checked_at < window}
    except Exception:  # noqa: BLE001 - the page falls back to how it was
        log.exception("watch: could not read the store")
        events, last, alive = {}, {}, set()
    _SNAPSHOT.clear()
    _SNAPSHOT.update(at=now, events=events, last=last, alive=alive)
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
        freshness=round(max(0.05, 1.0 - (now - event.last_seen) / span), 3),
        coverage=event.outlets, last_seen=event.last_seen)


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
    return event.query if event and event.verdict == "yes" else ""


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
            watching=len(snap["alive"]),
            current_events=sum(len(v) for v in snap["events"].values()))
    except Exception as exc:  # noqa: BLE001 - never break the health page
        out["error"] = str(exc)
    return out
