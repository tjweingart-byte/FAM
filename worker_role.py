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

**The worker follows the web's build (§844).** Production deploys by hand
(§762), and the two services must run the same code; a worker left on an old
build ran old jobs against a new web for a day. So when fam starts on a new
commit and the worker's heartbeat names another build, fam asks Render to
deploy fam-worker *at fam's own commit*, through the worker's deploy hook
(`WORKER_DEPLOY_HOOK`, a secret: Render's URL carries its key). Once per
commit, claimed in the database so two web instances never both ask, and
never again for that commit whatever the answer was: a deploy that fails is
reported in `/api/health` -> `worker_role.follow`, never retried in a loop.
Staging holds no hook (`spend_guard`), and the deploy is still a person's
press of a button on fam: the worker only follows it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
import threading
import time
from contextlib import closing
from typing import Callable, Optional
from urllib.parse import urlencode, urlsplit, urlunsplit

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
    "episode_logos",        # TheSportsDB's badges, weekly (§819)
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
            db.execute("""CREATE TABLE IF NOT EXISTS follows (
                              commit_sha TEXT PRIMARY KEY,
                              at         REAL NOT NULL,
                              outcome    TEXT NOT NULL DEFAULT '')""")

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

    def claim(self, commit: str, at: float) -> bool:
        """Whether this process is the first to ask for the worker at
        `commit`. The primary key decides between web instances."""
        try:
            with closing(self._connect()) as db:
                db.execute("INSERT INTO follows (commit_sha, at, outcome) VALUES (?, ?, ?)",
                           (commit, at, "asking"))
            return True
        except sqlite3.IntegrityError:
            return False

    def settle(self, commit: str, outcome: str) -> None:
        with closing(self._connect()) as db:
            db.execute("UPDATE follows SET outcome = ? WHERE commit_sha = ?",
                       (outcome, commit))

    def followed(self, commit: str) -> Optional[dict]:
        with closing(self._connect()) as db:
            row = db.execute("SELECT at, outcome FROM follows WHERE commit_sha = ?",
                             (commit,)).fetchone()
        return None if row is None else {"at": float(row[0]), "outcome": row[1]}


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


def _voice() -> str:
    """The production voice this process speaks with, by its engine's name."""
    try:
        import tts

        return tts.production_engines()[0].name
    except Exception:  # noqa: BLE001
        return ""


def _stopped_loops() -> dict:
    try:
        import incidents

        with incidents._LOOPS_LOCK:
            return dict(incidents.LOOPS)
    except Exception:  # noqa: BLE001
        return {}


#: Kept beside the stopped loops, which it is not (§1010): the worker's voice.
VOICE = "voice:"


async def beat_forever(build: str, every: float = BEAT_SECONDS) -> None:
    """The worker's heartbeat, for the web's health. Never raises."""
    while True:
        try:
            await asyncio.to_thread(store().beat, "worker", time.time(), build,
                                    {**_stopped_loops(), VOICE: _voice()})
        except Exception:  # noqa: BLE001 - the next beat tries again
            log.warning("worker: could not write a heartbeat", exc_info=True)
        await asyncio.sleep(every)


# ------------------------------------------- the worker follows the web (§844)
#: How long fam must have stayed up on its new build before it asks: a build
#: that crashes at boot never moves the worker.
FOLLOW_DELAY_SECONDS = 120.0
#: The only host a deploy hook may name: the URL is a secret pasted by hand,
#: and a mistyped one must not send this commit anywhere else.
HOOK_HOST = "api.render.com"
FOLLOW_TIMEOUT_SECONDS = 20.0
_COMMIT = re.compile(r"^[0-9a-f]{7,40}$")

#: The last answer, for `/api/health`.
_FOLLOW: dict = {"state": "not started"}


def _hook() -> str:
    import credentials

    return (credentials.active("WORKER_DEPLOY_HOOK") or "").strip()


def _hook_problem(url: str) -> str:
    """Why `url` is not a Render deploy hook, or "" if it is one. Never
    repeats the URL: its query is the key."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != HOOK_HOST:
        return "WORKER_DEPLOY_HOOK is not an https://%s/ address" % HOOK_HOST
    if not parts.path.startswith("/deploy/"):
        return "WORKER_DEPLOY_HOOK is not a deploy hook (no /deploy/ in it)"
    return ""


def _at_commit(url: str, commit: str) -> str:
    """The hook, asked to deploy exactly `commit` (Render's `ref`)."""
    parts = urlsplit(url)
    query = (parts.query + "&" if parts.query else "") + urlencode({"ref": commit})
    return urlunsplit(parts._replace(query=query))


def _say(state: str, **extra) -> dict:
    _FOLLOW.clear()
    _FOLLOW.update({"state": state, **extra})
    return dict(_FOLLOW)


async def _post(url: str) -> int:
    import httpx

    async with httpx.AsyncClient(timeout=FOLLOW_TIMEOUT_SECONDS) as client:
        return (await client.post(url)).status_code


async def follow_web(commit: str, *, delay: float = FOLLOW_DELAY_SECONDS,
                     post: Optional[Callable] = None,
                     clock: Callable[[], float] = time.time) -> dict:
    """On the web: once per commit, ask Render to deploy fam-worker at this
    process's own `commit` if the worker's heartbeat names another build.
    Returns what it did, which `report` shows. Never raises."""
    try:
        import spend_guard

        commit = (commit or "").strip().lower()
        short = commit[:7]
        if role() != "web":
            return _say("off: only fam (FAM_ROLE=web) moves the worker")
        if spend_guard.enabled():
            return _say("off: a zero-spend deployment deploys nothing")
        if not _COMMIT.match(commit):
            return _say("off: this build's commit is unknown")
        url = _hook()
        if not url:
            return _say("off: WORKER_DEPLOY_HOOK is not set", build=short)
        problem = _hook_problem(url)
        if problem:
            log.warning("worker follow: %s", problem)
            return _say("off: " + problem, build=short)
        _say("waiting %d s for this build to stay up" % delay, build=short)
        await asyncio.sleep(delay)
        last = await asyncio.to_thread(store().last, "worker")
        if last and last["build"] and commit.startswith(last["build"]):
            return _say("in step: the worker already runs " + short, build=short)
        if not await asyncio.to_thread(store().claim, commit, clock()):
            before = await asyncio.to_thread(store().followed, commit) or {}
            return _say("already asked for " + short + ": " + before.get("outcome", ""),
                        build=short, at=before.get("at"))
        try:
            status = await (post or _post)(_at_commit(url, commit))
        except Exception as exc:  # noqa: BLE001 - the answer is the report
            outcome = "could not reach Render: " + type(exc).__name__
        else:
            outcome = (("asked Render to deploy fam-worker at %s" % short)
                       if 200 <= status < 300
                       else "Render refused the deploy hook: HTTP %d" % status)
        await asyncio.to_thread(store().settle, commit, outcome)
        (log.info if outcome.startswith("asked") else log.warning)(
            "worker follow: %s", outcome)
        return _say(outcome, build=short, at=clock(),
                    was=last["build"] if last else None)
    except Exception as exc:  # noqa: BLE001 - never takes the web down
        log.warning("worker follow failed", exc_info=True)
        return _say("failed: " + type(exc).__name__)


def report(now: Optional[float] = None) -> dict:
    """For `/api/health`: this process's role, and on the web whether the
    worker is alive. Never raises."""
    now = time.time() if now is None else now
    out: dict = {"role": role(), "worker_loops": sorted(WORKER_LOOPS)}
    if role() != "web":
        return out
    out["follow"] = dict(_FOLLOW)
    try:
        last = store().last("worker")
    except Exception as exc:  # noqa: BLE001
        out["worker"] = {"alive": False, "error": type(exc).__name__}
        return out
    if last is None:
        out["worker"] = {"alive": False, "why": "no heartbeat yet: is fam-worker running?"}
        return out
    age = round(now - last["at"], 1)
    voice = last["loops"].pop(VOICE, None)
    out["worker"] = {"alive": age <= STALE_SECONDS, "seen_seconds_ago": age,
                     "build": last["build"], "stopped_loops": last["loops"]}
    if voice:
        out["worker"]["voice"] = voice
    own = _FOLLOW.get("build")
    if own and last["build"]:
        out["worker"]["in_step"] = own.startswith(last["build"]) or last["build"].startswith(own)
    if age > STALE_SECONDS:
        out["worker"]["why"] = ("no heartbeat for %d s: the background jobs are "
                                "not running" % age)
    return out
