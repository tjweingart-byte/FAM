"""The background jobs on a worker of their own (§795).

On 12.7 production's one processor ran at 100% and answered no listener.
Every loop FAM runs - editions, sweeps, the agents, tidying - shared that
processor with the requests. With `FAM_ROLE` they can be split: `web` serves
listeners and leaves the loops in `WORKER_LOOPS` to a second service started
with `worker`. Unset (`all`), one process does everything, as before: local
runs, staging and the tests.

**Only loops that hand nothing to a request in memory move.** A request reads
what these write from the database, so it does not matter which machine wrote
it. What stays with the listeners, and why:

- the story pool's sweep and the rails edition: the pool is held in the web
  process's memory (`stories.pool()`), drawn by every feed;
- the DailyFAM edition and the watcher: an edition's in-progress episodes are
  held in memory (`daily_edition._IN_PROGRESS`) and a saved mix, a request,
  writes through the same module; the watcher schedules those writes;
- GDELT's download: a researched episode reads the copy on this machine's
  disk, and one job downloads it (`rule:gdelt-exports`); the push loop's big
  stories read it too;
- voice ahead and the voice supervisor: "listener first" is known only to the
  process that serves listeners (`voice_schedule.quiet`), and the voice's
  address is held in its memory;
- prefetch: started by listeners' requests.

The worker says it is alive: a heartbeat row every `BEAT_SECONDS`, with its
build and any loop that stopped with an error, which `/api/health` on the web
reports as `worker` - a worker that dies is seen, not discovered
(`rule:failures-visible`).
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from contextlib import closing
from typing import Optional

import db as store_db
from config import settings
from paths import data_path

log = logging.getLogger(__name__)

ROLES = ("all", "web", "worker")

#: The loops that run on the worker when there is one, by the name each is
#: asked about in `app.lifespan`.
WORKER_LOOPS = frozenset({
    "agents",            # Netenyahu's round: Keith's incidents and usage
                         # monitors, Nando, Consuela, Mclovin's reviews
    "tidy_stores",       # the hourly purge of expired rows
    "trending_bank",     # Trending's twice-daily edition and Start here
    "local_news",        # town outlets' feeds
    "weather",           # the twice-daily sweep of asked places
    "sweep_audio",       # kept audio's week
    "move_images",       # pictures out of the databases into the bucket
    "drain_notices",     # "you're off the waitlist" email and text
    "drain_viral_loops",  # the waitlist's outbox
    "redeal_voices",     # unheard episodes drawn from an older bank
    "house_episodes",    # FAM's own episodes into the cache
    "grow_categories",   # the vocabulary's growth sweep
    "episode_logos",        # TheSportsDB's badges, weekly (§818)
})

BEAT_SECONDS = 60.0
#: A heartbeat older than this is a worker that is not running.
STALE_SECONDS = 5 * BEAT_SECONDS


def role() -> str:
    value = (getattr(settings, "fam_role", "all") or "all").strip().lower()
    return value if value in ROLES else "all"


def runs_here(loop: str) -> bool:
    """Whether this process runs `loop`."""
    r = role()
    if r == "all":
        return True
    return (loop in WORKER_LOOPS) == (r == "worker")


def serves_listeners() -> bool:
    return role() != "worker"


# ------------------------------------------------------------------ heartbeat
class BeatStore:
    """`beats(role, at, build, loops)`: one row per role, the last beat."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = data_path("WORKER_DB", "worker.db", path)
        with closing(self._connect()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS beats (
                              role  TEXT PRIMARY KEY,
                              at    REAL NOT NULL,
                              build TEXT NOT NULL DEFAULT '',
                              loops TEXT NOT NULL DEFAULT '{}')""")

    def _connect(self):
        return store_db.connect(self.path, timeout=5, isolation_level=None)

    def beat(self, who: str, at: float, build: str, loops: dict) -> None:
        with closing(self._connect()) as db:
            db.execute("DELETE FROM beats WHERE role = ?", (who,))
            db.execute("INSERT INTO beats (role, at, build, loops) VALUES (?, ?, ?, ?)",
                       (who, at, build, json.dumps(loops)))

    def last(self, who: str) -> Optional[dict]:
        with closing(self._connect()) as db:
            row = db.execute("SELECT at, build, loops FROM beats WHERE role = ?",
                             (who,)).fetchone()
        if row is None:
            return None
        return {"at": float(row[0]), "build": row[1], "loops": json.loads(row[2] or "{}")}


_STORE: Optional[BeatStore] = None
_STORE_LOCK = threading.Lock()


def store() -> BeatStore:
    global _STORE
    with _STORE_LOCK:
        if _STORE is None:
            _STORE = BeatStore()
        return _STORE


def reset(beat_store: Optional[BeatStore] = None) -> None:
    global _STORE
    with _STORE_LOCK:
        _STORE = beat_store


def _stopped_loops() -> dict:
    try:
        import incidents

        with incidents._LOOPS_LOCK:
            return dict(incidents.LOOPS)
    except Exception:  # noqa: BLE001
        return {}


async def beat_forever(build: str, every: float = BEAT_SECONDS) -> None:
    """The worker's heartbeat, for the web's health. Never raises."""
    while True:
        try:
            await asyncio.to_thread(store().beat, "worker", time.time(), build,
                                    _stopped_loops())
        except Exception:  # noqa: BLE001 - the next beat tries again
            log.warning("worker: could not write a heartbeat", exc_info=True)
        await asyncio.sleep(every)


def report(now: Optional[float] = None) -> dict:
    """For `/api/health`: this process's role, and on the web whether the
    worker is alive. Never raises."""
    now = time.time() if now is None else now
    out: dict = {"role": role(), "worker_loops": sorted(WORKER_LOOPS)}
    if role() != "web":
        return out
    try:
        last = store().last("worker")
    except Exception as exc:  # noqa: BLE001
        out["worker"] = {"alive": False, "error": type(exc).__name__}
        return out
    if last is None:
        out["worker"] = {"alive": False, "why": "no heartbeat yet: is fam-worker running?"}
        return out
    age = round(now - last["at"], 1)
    out["worker"] = {"alive": age <= STALE_SECONDS, "seen_seconds_ago": age,
                     "build": last["build"], "stopped_loops": last["loops"]}
    if age > STALE_SECONDS:
        out["worker"]["why"] = ("no heartbeat for %d s: the background jobs are "
                                "not running" % age)
    return out
