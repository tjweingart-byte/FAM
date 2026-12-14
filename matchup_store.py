"""The matchup pages' figures kept in MongoDB Atlas (§876).

The owner, 12.11: "this information should be loaded into the backend
database (mongoDB atlas), and can be pulled from there". The pages' figures
lived only in `matchup`'s memory, so every redeploy wiped them: a finished
game's page stayed "aren't in yet" until its teams were read again, and
every team read before the deploy was asked of BALLDONTLIE twice.

**What is kept**, one document each, in one collection (`matchup`) of the
archive's database (`ARCHIVE_DB_NAME`):

* ``team``      - a team's figures (`matchup.TEAMS_HELD`), by league and id;
* ``game``      - which teams a card's game is (`matchup.GAMES`), by league
  and game id, with the pairing's names so a page can be found by them;
* ``pitchers``  - baseball's starting pitchers (`matchup.PITCHERS`);
* ``nfl``       - a team's NFL defence, summed a game at a time
  (`matchup.NFL_DEFENSE`): a game is read once, ever;
* ``nhl``       - a team's hockey box scores, summed a game at a time
  (`matchup.NHL_BOX`, §893); ``goalies`` - hockey's starting goalies
  (`matchup.NHL_STARTERS`);
* ``standings`` - a league's table, which the records come from
  (`balldontlie_scores.STANDINGS`);
* ``stock``     - a company's stock-page lines, six months of daily closes
  and the week's in-day line (`live_sources.HISTORY`, §896); ``quote`` -
  the markets sweep's last price for a symbol (`live_sources.QUOTES`).

Each body is stored as tagged JSON text (`pack`), so the provider's numeric
ids, which key several of these dicts, come back as numbers - Atlas
documents allow only text keys. Every document carries `expires`, and a TTL
index deletes it then: the figures and games after `matchup.MAX_AGE`, the
NFL sums after a season.

**Memory stays the page's source** (`rule:sweep-on-demand`: a tap answers
from what is held, at once). The store is written behind it, in a thread of
its own, and read twice: once at boot, in the background, into memory (so a
deploy starts with yesterday's pages), and on a page whose game memory does
not hold - a server restarted since, or another process's sweep - for that
pairing alone, at most once a minute per pairing, under a short ceiling.

**Where**: Atlas only, and only where the archive is (`ARCHIVE_BACKEND=atlas`
with `MONGODB_URI`, the writer's address). Anywhere else - tests, staging
(the archive is forced to its file there), a fresh clone - the store is off,
says why in `/api/health`, and the pages work from memory as before.
`MATCHUP_STORE=0` turns it off. Never a listener's data: no listener id, no
episode, nothing a person made.
"""

from __future__ import annotations

import json
import logging
import queue
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from config import settings

log = logging.getLogger(__name__)

COLLECTION = "matchup"
SPORTS_KINDS = ("team", "game", "pitchers", "nfl", "standings", "nhl", "goalies")
#: The markets' kinds (§896): kept whether or not the matchup pages are on.
MARKET_KINDS = ("stock", "quote")
KINDS = SPORTS_KINDS + MARKET_KINDS
#: How long each kind is kept past its last write (`expires`, a TTL index).
KEEP_SECONDS = {"team": 36 * 3600.0, "game": 36 * 3600.0, "pitchers": 36 * 3600.0,
                "standings": 36 * 3600.0, "nfl": 200 * 86400.0,
                "nhl": 200 * 86400.0, "goalies": 36 * 3600.0,
                # A stock's lines are read again daily; ten days outlasts a
                # long weekend's closed market and a week of in-day bars. A
                # quote is shown up to four days as a close (`shown_quote`).
                "stock": 10 * 86400.0, "quote": 5 * 86400.0}
#: A page's look-up of one pairing: how long it may wait, and how soon the
#: same pairing may be asked again.
PAIR_SECONDS = 1.5
PAIR_AGAIN_SECONDS = 60.0
#: A failure backs the store off this long (the archive's rule).
BACKOFF_SECONDS = 60.0

STATS: dict = {"written": 0, "restored": 0, "pairs_asked": 0, "pairs_found": 0,
               "symbols_asked": 0, "symbols_found": 0,
               "errors": 0, "last_error": "", "restored_at": None}
_LOCK = threading.Lock()
_DB: list = [None]
_QUEUE: "queue.Queue" = queue.Queue()
_WRITER: list = [None]
_BACKOFF_UNTIL = [0.0]
_PAIRS_ASKED: dict = {}
_SYMBOLS_ASKED: dict = {}
#: Writes go through a thread of their own; tests turn it off and `flush`.
THREADED = True


# ------------------------------------------------------------------ packing
def pack(value: Any) -> str:
    """JSON text that keeps what JSON alone would change: a dict with a key
    that is not text (the provider's ids), a tuple, a datetime."""
    def enc(v):
        if isinstance(v, dict):
            if all(isinstance(k, str) for k in v):
                return {k: enc(x) for k, x in v.items()}
            return {"__d__": [[enc(k), enc(x)] for k, x in v.items()]}
        if isinstance(v, tuple):
            return {"__t__": [enc(x) for x in v]}
        if isinstance(v, list):
            return [enc(x) for x in v]
        if isinstance(v, datetime):
            return {"__dt__": v.isoformat()}
        if v is None or isinstance(v, (str, int, float, bool)):
            return v
        raise TypeError(f"cannot keep a {type(v).__name__}")
    return json.dumps(enc(value), separators=(",", ":"))


def unpack(text: str) -> Any:
    def dec(v):
        if isinstance(v, dict):
            if set(v) == {"__d__"}:
                return {dec(k) if not isinstance(k, list) else tuple(dec(k)): dec(x)
                        for k, x in v["__d__"]}
            if set(v) == {"__t__"}:
                return tuple(dec(x) for x in v["__t__"])
            if set(v) == {"__dt__"}:
                return datetime.fromisoformat(v["__dt__"])
            return {k: dec(x) for k, x in v.items()}
        if isinstance(v, list):
            return [dec(x) for x in v]
        return v
    return dec(json.loads(text))


def doc_id(kind: str, key: Any) -> str:
    return f"{kind}|{pack(key)}"


# ------------------------------------------------------------------ where
def diagnose(markets: bool = False) -> tuple[bool, str]:
    """Whether the store is used here, and why, in one sentence. Sends
    nothing. `markets`: for the stock pages' kinds (§896), which do not
    wait on the matchup pages being on."""
    if not getattr(settings, "matchup_store", True):
        return False, "MATCHUP_STORE=0"
    if not markets and not getattr(settings, "matchup_stats", True):
        return False, "the matchup pages are off (MATCHUP_STATS=0)"
    if (settings.archive_backend or "").strip().lower() != "atlas":
        return False, ("the archive is not on Atlas here (ARCHIVE_BACKEND="
                       f"{settings.archive_backend}): the pages keep to memory")
    import history_archive

    if not history_archive._uri():  # noqa: SLF001 - the archive's writer address
        return False, "ARCHIVE_BACKEND=atlas but MONGODB_URI is not set"
    try:
        import pymongo  # noqa: F401
    except ImportError:
        return False, "pymongo is not installed (requirements-archive.txt)"
    return True, "atlas"


def use(database) -> None:
    """Put a database in place (tests pass a fake with `matchup`)."""
    with _LOCK:
        _DB[0] = database
        _BACKOFF_UNTIL[0] = 0.0


def reset() -> None:
    with _LOCK:
        _DB[0] = None
        _BACKOFF_UNTIL[0] = 0.0
    _PAIRS_ASKED.clear()
    while not _QUEUE.empty():
        try:
            _QUEUE.get_nowait()
        except queue.Empty:
            break
    _SYMBOLS_ASKED.clear()
    STATS.update({"written": 0, "restored": 0, "pairs_asked": 0, "pairs_found": 0,
                  "symbols_asked": 0, "symbols_found": 0,
                  "errors": 0, "last_error": "", "restored_at": None})


def _collection():
    """The collection, or None while the store is off or backing off."""
    if time.monotonic() < _BACKOFF_UNTIL[0]:
        return None
    with _LOCK:
        if _DB[0] is None:
            ok, _why = diagnose(markets=True)
            if not ok:
                return None
            try:
                from pymongo import MongoClient

                import history_archive

                ms = int(max(0.1, float(settings.archive_timeout_seconds)) * 1000)
                client = MongoClient(
                    history_archive._uri(), appname="fam-matchup", tz_aware=True,  # noqa: SLF001
                    retryWrites=True, maxPoolSize=4, serverSelectionTimeoutMS=ms,
                    connectTimeoutMS=ms, socketTimeoutMS=ms * 2)
                _DB[0] = client[settings.archive_db_name]
            except Exception as exc:  # noqa: BLE001 - said in health
                _failed("open", exc)
                return None
        c = _DB[0][COLLECTION]
    return c


def _failed(what: str, exc: BaseException) -> None:
    _BACKOFF_UNTIL[0] = time.monotonic() + BACKOFF_SECONDS
    STATS["errors"] += 1
    STATS["last_error"] = f"{what}: {type(exc).__name__}: {exc}"[:300]
    log.warning("matchup store: %s", STATS["last_error"])


def active(markets: bool = False) -> bool:
    """Whether writes are kept here (the store is on, or a test's fake is
    in place). `markets`: for the stock pages' kinds."""
    return _DB[0] is not None or diagnose(markets)[0]


# ------------------------------------------------------------------ writing
def save(kind: str, key: Any, body: Any, at: float, pair: tuple = ()) -> None:
    """Keep one figure behind memory: queued, written by a thread of its
    own, never awaited. Nothing happens where the store is off."""
    if kind not in KINDS or not active(kind in MARKET_KINDS):
        return
    try:
        doc = {"_id": doc_id(kind, key), "kind": kind, "key": pack(key),
               "body": pack(body), "at": float(at),
               "expires": datetime.fromtimestamp(float(at), tz=timezone.utc)
               + timedelta(seconds=KEEP_SECONDS[kind])}
    except Exception as exc:  # noqa: BLE001 - a figure that cannot be kept is skipped
        _failed(f"pack {kind}", exc)
        return
    if pair:
        doc["pair"] = "|".join(str(p or "").strip().lower() for p in pair)
    _QUEUE.put(doc)
    if THREADED:
        _start_writer()


def _start_writer() -> None:
    with _LOCK:
        if _WRITER[0] is not None and _WRITER[0].is_alive():
            return
        _WRITER[0] = threading.Thread(target=_write_forever, name="matchup-store",
                                      daemon=True)
        _WRITER[0].start()


def flush(timeout: float = 5.0) -> int:
    """Write everything queued now, in the caller's thread (tests)."""
    total = 0
    while True:
        wrote = _write_batch(block=False, timeout=timeout)
        if not wrote:
            return total
        total += wrote


def _write_forever() -> None:
    while True:
        try:
            _write_batch(block=True, timeout=30.0)
        except Exception as exc:  # noqa: BLE001 - the thread never dies
            _failed("write", exc)


def _write_batch(block: bool, timeout: float) -> int:
    docs = []
    try:
        docs.append(_QUEUE.get(block=block, timeout=timeout if block else None))
    except queue.Empty:
        return 0
    while len(docs) < 200:
        try:
            docs.append(_QUEUE.get_nowait())
        except queue.Empty:
            break
    c = _collection()
    if c is None:
        return 0
    try:
        from pymongo import ReplaceOne
    except ImportError:  # the tests' fake takes plain replace_one calls
        ReplaceOne = None
    try:
        if ReplaceOne is not None and hasattr(c, "bulk_write"):
            c.bulk_write([ReplaceOne({"_id": d["_id"]}, d, upsert=True) for d in docs],
                         ordered=False)
        else:
            for d in docs:
                c.replace_one({"_id": d["_id"]}, d, upsert=True)
    except Exception as exc:  # noqa: BLE001 - said in health; memory still holds them
        _failed("write", exc)
        return 0
    STATS["written"] += len(docs)
    return len(docs)


def ensure_indexes() -> None:
    c = _collection()
    if c is None:
        return
    try:
        c.create_index("expires", expireAfterSeconds=0)
        c.create_index([("kind", 1), ("pair", 1)])
    except Exception as exc:  # noqa: BLE001
        _failed("index", exc)


# ------------------------------------------------------------------ reading
def _read(query: dict, limit: int = 0) -> list:
    c = _collection()
    if c is None:
        return []
    try:
        cursor = c.find(query)
        rows = list(cursor.limit(limit) if limit else cursor)
    except Exception as exc:  # noqa: BLE001
        _failed("read", exc)
        return []
    out = []
    for doc in rows:
        try:
            out.append((doc["kind"], unpack(doc["key"]), unpack(doc["body"]),
                        float(doc.get("at") or 0.0)))
        except Exception:  # noqa: BLE001 - one bad document is skipped
            continue
    return out


def load_all(now: Optional[float] = None, kinds: tuple = SPORTS_KINDS) -> list:
    """Every kept figure of `kinds` still current: `(kind, key, body, at)`.
    The boot's one read, in a thread."""
    now = time.time() if now is None else now
    found = [row for row in _read({"kind": {"$in": list(kinds)},
                                   "expires": {"$gt": datetime.fromtimestamp(now, tz=timezone.utc)}})
             if row[0] in kinds]
    STATS["restored"] += len(found)
    STATS["restored_at"] = now
    return found


def load_pair(home: str, away: str, now: Optional[float] = None) -> list:
    """One pairing's games, and the teams, pitchers and standings they
    name: what a page whose game memory does not hold needs. At most once
    a minute a pairing; [] when it was asked lately or the store is off."""
    now = time.time() if now is None else now
    pair = f"{str(home or '').strip().lower()}|{str(away or '').strip().lower()}"
    if now - _PAIRS_ASKED.get(pair, 0.0) < PAIR_AGAIN_SECONDS:
        return []
    _PAIRS_ASKED[pair] = now
    STATS["pairs_asked"] += 1
    games = _read({"kind": "game", "pair": pair}, limit=10)
    if not games:
        return []
    STATS["pairs_found"] += 1
    ids = []
    for _kind, _key, body, _at in games:
        league = body.get("league")
        for tid in (body.get("home_id"), body.get("away_id")):
            ids.append(doc_id("team", (league, tid)))
            ids.append(doc_id("nfl", (league, tid)))
            ids.append(doc_id("nhl", (league, tid)))
        if body.get("game_id") is not None:
            ids.append(doc_id("pitchers", body["game_id"]))
            ids.append(doc_id("goalies", body["game_id"]))
        ids.append(doc_id("standings", league))
    return games + _read({"_id": {"$in": ids}})


def load_symbol(symbol: str, now: Optional[float] = None) -> list:
    """One company's kept stock lines and quote (§896): a stock page memory
    holds no chart for - a server restarted before its sweep, or another
    process's sweep. At most once a minute a symbol; [] when asked lately
    or the store is off."""
    now = time.time() if now is None else now
    symbol = (symbol or "").strip().upper()
    if not symbol or now - _SYMBOLS_ASKED.get(symbol, 0.0) < PAIR_AGAIN_SECONDS:
        return []
    if len(_SYMBOLS_ASKED) > 2000:  # any ticker may be asked: never grows unbounded
        for stale in [k for k, at in _SYMBOLS_ASKED.items() if now - at >= PAIR_AGAIN_SECONDS]:
            _SYMBOLS_ASKED.pop(stale, None)
    _SYMBOLS_ASKED[symbol] = now
    STATS["symbols_asked"] += 1
    found = _read({"_id": {"$in": [doc_id(kind, symbol) for kind in MARKET_KINDS]}})
    if found:
        STATS["symbols_found"] += 1
    return found


def report() -> dict:
    ok, why = diagnose()
    markets_ok, markets_why = diagnose(markets=True)
    return {"backend": "atlas" if ok or _DB[0] is not None else "off", "detail": why,
            "markets": "atlas" if markets_ok or _DB[0] is not None else markets_why,
            "queued": _QUEUE.qsize(), **STATS}
