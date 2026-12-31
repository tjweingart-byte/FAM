"""How many hours a day the voice GPU actually worked (§783).

Why
---
`docs/SCALING_TIMELINE.md` sizes the RunPod endpoint by one number: keep
**always-on workers equal to the cards busy on average**, and let flex
workers cover the peaks. Nothing measured that number. `metering` allocates
a GPU cost from seconds of audio and an assumed speed; RunPod's billing
(§483) says what was paid, not how much of it was work. So the next worker
was a guess, made either too early (an idle card paid by the hour) or too
late (listeners queueing behind one card, §609).

What is counted
---------------
Every chunk the remote voice speaks, as the worker itself reports it:

* **busy** - RunPod's `executionTime` for the job, the seconds a card spent
  voicing it. On an HTTP pod, the time the call took (a pod has no queue).
* **start wait** - RunPod's `delayTime`: the job's time in the queue plus a
  worker's boot when one had to start. A job that waited more than
  `SLOW_START_SECONDS` is a **slow start**, the ~73 s cold boot of §329 when
  a flex worker was started for it.
* **peak** - the most chunks in flight at once that day, across this server.

Split into `listener` (somebody is waiting for it) and `background` (voiced
ahead, §610, or a held episode finished after its listener left, §614) by
the chunk's deadline (`voice_schedule.CURRENT`).

Never on the critical path: `record` adds to a count in memory and returns;
a background thread writes at most every `FLUSH_SECONDS`, and before every
report. Days are UTC. It never raises. The table lives beside the provider
counts (`provider_usage.db`, through `db.connect`, so Postgres when
`DATABASE_URL` is set).
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import closing, contextmanager
from typing import Optional

import db as store_db
from paths import data_path

log = logging.getLogger("gpu_busy")

DAY = 86400
#: How often counts held in memory are written.
FLUSH_SECONDS = 60.0
#: A job whose queue-plus-boot wait passed this was a slow start.
SLOW_START_SECONDS = 15.0
#: Days /admin draws.
REPORT_DAYS = 14
KINDS = ("listener", "background")

#: (jobs, busy_ms, delay_ms, slow_starts, max_delay_ms, peak_in_flight)
_FIELDS = ("jobs", "busy_ms", "delay_ms", "slow_starts", "max_delay_ms",
           "peak_in_flight")
_PENDING: dict = {}
#: (day, surface, how) -> taps, for "how each tap was voiced".
_PENDING_TAPS: dict = {}
#: (day, lane) -> (jobs, busy_ms, overflows): the hybrid's pod and endpoint
#: (§784). A pod is any worker spoken to over HTTP.
_PENDING_LANES: dict = {}
LANES = ("pod", "endpoint")
_LOCK = threading.Lock()
_FLUSH_LOCK = threading.Lock()
_LAST_FLUSH = [0.0]
_FLUSHING = [False]
_IN_FLIGHT = [0]
_STORE_PATH: list = [None]


def _day(at: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(at))


def _maybe_flush() -> None:
    """Start a background write if none ran in the last `FLUSH_SECONDS`."""
    with _LOCK:
        due = (not _FLUSHING[0]
               and time.monotonic() - _LAST_FLUSH[0] >= FLUSH_SECONDS)
        if due:
            _FLUSHING[0] = True
    if due:
        threading.Thread(target=_flush_in_background, daemon=True,
                         name="gpu-busy-flush").start()


def kind_now() -> str:
    """`listener` when a listener is waiting on this chunk, else `background`."""
    try:
        import voice_schedule

        turn = voice_schedule.CURRENT.get()
        if turn is not None and turn.deadline != voice_schedule.NO_DEADLINE:
            return "listener"
    except Exception:  # noqa: BLE001 - a label is never worth a failure
        pass
    return "background"


def _merge(key: tuple, added: tuple) -> None:
    """Under `_LOCK`: sums for the first four fields, maxima for the last two."""
    held = _PENDING.get(key)
    if held is None:
        _PENDING[key] = added
        return
    _PENDING[key] = (held[0] + added[0], held[1] + added[1], held[2] + added[2],
                     held[3] + added[3], max(held[4], added[4]),
                     max(held[5], added[5]))


def _lane(day: str, lane: str, jobs: int, busy_ms: int, overflows: int) -> None:
    """Under `_LOCK`."""
    held = _PENDING_LANES.get((day, lane), (0, 0, 0))
    _PENDING_LANES[(day, lane)] = (held[0] + jobs, held[1] + busy_ms,
                                   held[2] + overflows)


def overflow(reason: str = "", now: Optional[float] = None) -> None:
    """A listener's chunk the hybrid sent to the endpoint (§784)."""
    try:
        with _LOCK:
            _lane(_day(time.time() if now is None else now), "endpoint", 0, 0, 1)
        _maybe_flush()
    except Exception:  # noqa: BLE001
        return


def record(busy_seconds: float, delay_seconds: float = 0.0,
           kind: Optional[str] = None, now: Optional[float] = None,
           lane: Optional[str] = None) -> None:
    """Count one chunk a worker voiced. Never raises, never waits."""
    try:
        kind = kind if kind in KINDS else kind_now()
        busy_ms = max(0, int(round(float(busy_seconds or 0) * 1000)))
        delay_ms = max(0, int(round(float(delay_seconds or 0) * 1000)))
        slow = 1 if delay_ms > SLOW_START_SECONDS * 1000 else 0
        key = (_day(time.time() if now is None else now), kind)
        with _LOCK:
            _merge(key, (1, busy_ms, delay_ms, slow, delay_ms, 0))
            if lane in LANES:
                _lane(key[0], lane, 1, busy_ms, 0)
        _maybe_flush()
    except Exception as exc:  # noqa: BLE001 - counting never costs a chunk
        log.warning("could not count a voice chunk: %s", exc)


def from_runpod(body: dict) -> None:
    """Count a finished RunPod job from its own `executionTime` and
    `delayTime` (milliseconds). A body without them is not counted - the
    worker did not say, and a guess would be a figure of 0."""
    try:
        busy = body.get("executionTime")
        if busy is None:
            return
        record(float(busy) / 1000.0, float(body.get("delayTime") or 0) / 1000.0,
               lane="endpoint")
    except Exception:  # noqa: BLE001
        return


#: How a tap was voiced (`pipeline._note_tap`).
TAP_OUTCOMES = ("kept", "script", "written")


def tap(surface: str, how: str, now: Optional[float] = None) -> None:
    """Count one listener's tap by surface and how it was voiced: `kept`
    audio (no GPU), a ready `script` voiced while they waited, or `written`
    and voiced. Never raises, never waits."""
    try:
        if how not in TAP_OUTCOMES:
            return
        key = (_day(time.time() if now is None else now),
               str(surface or "tap")[:24], how)
        with _LOCK:
            _PENDING_TAPS[key] = _PENDING_TAPS.get(key, 0) + 1
        _maybe_flush()
    except Exception as exc:  # noqa: BLE001
        log.warning("could not count a tap: %s", exc)


@contextmanager
def in_flight():
    """Around one chunk at the worker: keeps the day's peak in flight."""
    with _LOCK:
        _IN_FLIGHT[0] += 1
        now_flying = _IN_FLIGHT[0]
        _merge((_day(time.time()), kind_now()), (0, 0, 0, 0, 0, now_flying))
    try:
        yield
    finally:
        with _LOCK:
            _IN_FLIGHT[0] -= 1


# ---- the store -----------------------------------------------------------

def _path() -> str:
    if _STORE_PATH[0] is None:
        _STORE_PATH[0] = data_path("PROVIDER_USAGE_DB", "provider_usage.db")
    return _STORE_PATH[0]


def _connect():
    db = store_db.connect(_path(), timeout=5, isolation_level=None)
    db.execute("""CREATE TABLE IF NOT EXISTS gpu_busy (
                      day            TEXT NOT NULL,
                      kind           TEXT NOT NULL,
                      jobs           INTEGER NOT NULL DEFAULT 0,
                      busy_ms        INTEGER NOT NULL DEFAULT 0,
                      delay_ms       INTEGER NOT NULL DEFAULT 0,
                      slow_starts    INTEGER NOT NULL DEFAULT 0,
                      max_delay_ms   INTEGER NOT NULL DEFAULT 0,
                      peak_in_flight INTEGER NOT NULL DEFAULT 0,
                      PRIMARY KEY (day, kind))""")
    db.execute("""CREATE TABLE IF NOT EXISTS gpu_taps (
                      day     TEXT NOT NULL,
                      surface TEXT NOT NULL,
                      how     TEXT NOT NULL,
                      taps    INTEGER NOT NULL DEFAULT 0,
                      PRIMARY KEY (day, surface, how))""")
    db.execute("""CREATE TABLE IF NOT EXISTS gpu_lanes (
                      day       TEXT NOT NULL,
                      lane      TEXT NOT NULL,
                      jobs      INTEGER NOT NULL DEFAULT 0,
                      busy_ms   INTEGER NOT NULL DEFAULT 0,
                      overflows INTEGER NOT NULL DEFAULT 0,
                      PRIMARY KEY (day, lane))""")
    return db


def _flush_in_background() -> None:
    try:
        flush()
    finally:
        with _LOCK:
            _FLUSHING[0] = False


def flush() -> None:
    """Write what is held in memory. Never raises; a failed write puts the
    counts back to be tried again."""
    with _FLUSH_LOCK:
        with _LOCK:
            taken = dict(_PENDING)
            _PENDING.clear()
            taps = dict(_PENDING_TAPS)
            _PENDING_TAPS.clear()
            lanes = dict(_PENDING_LANES)
            _PENDING_LANES.clear()
            _LAST_FLUSH[0] = time.monotonic()
        if not taken and not taps and not lanes:
            return
        try:
            with closing(_connect()) as db:
                with db:
                    if taps:
                        db.executemany(
                            "INSERT INTO gpu_taps (day, surface, how, taps) "
                            "VALUES (?, ?, ?, ?) ON CONFLICT(day, surface, how) "
                            "DO UPDATE SET taps = gpu_taps.taps + excluded.taps",
                            [(*k, n) for k, n in taps.items()])
                    if lanes:
                        db.executemany(
                            "INSERT INTO gpu_lanes (day, lane, jobs, busy_ms, overflows) "
                            "VALUES (?, ?, ?, ?, ?) ON CONFLICT(day, lane) DO UPDATE SET "
                            "jobs = gpu_lanes.jobs + excluded.jobs, "
                            "busy_ms = gpu_lanes.busy_ms + excluded.busy_ms, "
                            "overflows = gpu_lanes.overflows + excluded.overflows",
                            [(*k, *v) for k, v in lanes.items()])
                    if taken:
                        db.executemany(
                            "INSERT INTO gpu_busy (day, kind, jobs, busy_ms, delay_ms, "
                            "slow_starts, max_delay_ms, peak_in_flight) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                            "ON CONFLICT(day, kind) DO UPDATE SET "
                            "jobs = gpu_busy.jobs + excluded.jobs, "
                            "busy_ms = gpu_busy.busy_ms + excluded.busy_ms, "
                            "delay_ms = gpu_busy.delay_ms + excluded.delay_ms, "
                            "slow_starts = gpu_busy.slow_starts + excluded.slow_starts, "
                            "max_delay_ms = MAX(gpu_busy.max_delay_ms, excluded.max_delay_ms), "
                            "peak_in_flight = MAX(gpu_busy.peak_in_flight, "
                            "excluded.peak_in_flight)",
                            [(day, kind, *values) for (day, kind), values in taken.items()])
        except Exception as exc:  # noqa: BLE001
            log.warning("could not write the GPU's busy time: %s",
                        type(exc).__name__)
            with _LOCK:
                for key, values in taken.items():
                    _merge(key, values)
                for key, n in taps.items():
                    _PENDING_TAPS[key] = _PENDING_TAPS.get(key, 0) + n
                for (day, lane), v in lanes.items():
                    _lane(day, lane, *v)


def _rows(since: str) -> list:
    with closing(_connect()) as db:
        return [tuple(r) for r in db.execute(
            "SELECT day, kind, jobs, busy_ms, delay_ms, slow_starts, "
            "max_delay_ms, peak_in_flight FROM gpu_busy WHERE day >= ?",
            (since,))]


def _own_voice() -> bool:
    """Whether FAM has a voice of its own, so a card whose hours are worth
    drawing. Not with `VOICE_BACKEND=none` (§1015): /admin then shows only
    how each tap was voiced (§1035)."""
    import config

    return config.settings.voice_backend != "none"


def report(now: Optional[float] = None, days: int = REPORT_DAYS) -> dict:
    """The last `days` UTC days, newest first, for /admin; and what they say
    about the always-on workers. Never raises."""
    now = time.time() if now is None else now
    out: dict = {"days": [], "advice": "", "active_workers": None,
                 "flex_workers": None, "workers_from": None,
                 "own_voice": _own_voice(),
                 "slow_start_seconds": SLOW_START_SECONDS}
    try:
        import remote_voice
        import runpod_endpoint

        out["active_workers"] = remote_voice.active_workers()
        out["flex_workers"] = remote_voice.flex_workers()
        import voice_lanes

        if voice_lanes.enabled():
            # The hybrid's always-on card is the pod (§784).
            out["active_workers"] = 1
            out["flex_workers"] = voice_lanes.overflow_size()
            out["hybrid"] = True
        out["workers_from"] = runpod_endpoint.report().get("from")
    except Exception:  # noqa: BLE001 - the counts still draw
        pass
    try:
        flush()
        rows = _rows(_day(now - (days - 1) * DAY))
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"the GPU's busy time could not be read ({type(exc).__name__})"
        return out
    by_day: dict = {}
    for day, kind, jobs, busy, delay, slow, max_delay, peak in rows:
        d = by_day.setdefault(day, {"day": day, "jobs": 0, "busy_hours": 0.0,
                                    "listener_hours": 0.0, "background_hours": 0.0,
                                    "delay_ms": 0, "slow_starts": 0,
                                    "max_start_wait_seconds": 0.0, "peak_in_flight": 0})
        hours = int(busy) / 3_600_000.0
        d["jobs"] += int(jobs)
        d["busy_hours"] += hours
        d[f"{kind}_hours" if kind in KINDS else "background_hours"] += hours
        d["delay_ms"] += int(delay)
        d["slow_starts"] += int(slow)
        d["max_start_wait_seconds"] = max(d["max_start_wait_seconds"],
                                          int(max_delay) / 1000.0)
        d["peak_in_flight"] = max(d["peak_in_flight"], int(peak))
    today = _day(now)
    for day in sorted(by_day, reverse=True):
        d = by_day[day]
        # A whole day is 24 h; today so far is the hours since midnight UTC.
        span = 24.0 if day != today else max(1 / 60, (now % DAY) / 3600.0)
        d["average_cards_busy"] = round(d["busy_hours"] / span, 3)
        d["average_start_wait_seconds"] = (round(d.pop("delay_ms") / d["jobs"] / 1000.0, 2)
                                           if d["jobs"] else None)
        d.pop("delay_ms", None)
        for k in ("busy_hours", "listener_hours", "background_hours"):
            d[k] = round(d[k], 3)
        d["today"] = day == today
        out["days"].append(d)
    lanes = _lanes(now, days)
    for d in out["days"]:
        d.update(lanes.get(d["day"], {}))
    out["advice"] = advice(out["days"], out["active_workers"],
                           hybrid=bool(out.get("hybrid")))
    out["taps"] = _taps_report(now, days)
    out["report_days"] = days
    return out


def _lanes(now: float, days: int) -> dict:
    """day -> pod and endpoint hours and the day's overflows (§784)."""
    with closing(_connect()) as db:
        rows = list(db.execute(
            "SELECT day, lane, jobs, busy_ms, overflows FROM gpu_lanes WHERE day >= ?",
            (_day(now - (days - 1) * DAY),)))
    out: dict = {}
    for day, lane, jobs, busy, overflows in rows:
        d = out.setdefault(day, {"pod_hours": 0.0, "endpoint_hours": 0.0,
                                 "overflows": 0})
        if lane in LANES:
            d[f"{lane}_hours"] = round(d[f"{lane}_hours"] + int(busy) / 3_600_000.0, 3)
        d["overflows"] += int(overflows or 0)
    return out


def _taps_report(now: float, days: int) -> list:
    """Per surface over the last `days`: taps, and how many replayed kept
    audio, voiced a ready script, or were written and voiced. Browse
    surfaces voiced live are what voicing ahead (§610) could still take."""
    with closing(_connect()) as db:
        rows = list(db.execute(
            "SELECT surface, how, SUM(taps) FROM gpu_taps WHERE day >= ? "
            "GROUP BY surface, how", (_day(now - (days - 1) * DAY),)))
    by: dict = {}
    for surface, how, n in rows:
        d = by.setdefault(surface, {"surface": surface, "taps": 0, "kept": 0,
                                    "script": 0, "written": 0})
        d[how] = d.get(how, 0) + int(n or 0)
        d["taps"] += int(n or 0)
    out = sorted(by.values(), key=lambda d: -d["taps"])
    for d in out:
        d["kept_share"] = round(d["kept"] / d["taps"], 3) if d["taps"] else None
    return out


#: Flex hours beyond the always-on workers a day at which one more
#: always-on worker is cheaper than flex (docs/SCALING_TIMELINE.md, §1).
ADD_A_WORKER_HOURS = 16.0


#: Endpoint hours a day past which a second pod costs less than overflow:
#: a pod is ~$0.28/h around the clock, the endpoint ~$0.58/h per second
#: worked, so 24 x 0.28 / 0.58 ~ 12 (§784).
SECOND_POD_HOURS = 12.0


def advice(days: list, active: Optional[int], hybrid: bool = False) -> str:
    """One sentence on the always-on workers, from whole days only.

    Sized on **listeners'** work: background voicing (§610) only ever runs
    on an always-on worker nobody needs, so it fills a card but never
    justifies one."""
    whole = [d for d in days if not d.get("today")][:7]
    if not whole:
        return "Not enough whole days counted yet to size the always-on workers."
    n = len(whole)
    busy = sum(d["busy_hours"] for d in whole) / n
    listener = sum(d["listener_hours"] for d in whole) / n
    slow = sum(d["slow_starts"] for d in whole)
    active = active or 0
    head = (f"Over the last {n} whole day{'s' if n != 1 else ''} the GPU worked "
            f"{busy:.1f} hours a day, {listener:.1f} of them for listeners "
            f"({listener / 24:.2f} cards busy on average), with {active} "
            "always-on.")
    if hybrid:
        endpoint = sum(d.get("endpoint_hours", 0.0) for d in whole) / n
        overflows = sum(d.get("overflows", 0) for d in whole)
        head = (f"Over the last {n} whole day{'s' if n != 1 else ''} the pod "
                f"worked {sum(d.get('pod_hours', 0.0) for d in whole) / n:.1f} "
                f"hours a day and the endpoint {endpoint:.1f}, with {overflows} "
                "overflow" + ("s" if overflows != 1 else "") + ".")
        if endpoint >= SECOND_POD_HOURS:
            return head + (f" Past {SECOND_POD_HOURS:.0f} endpoint hours a day, "
                           "a second pod costs less than the overflow.")
        return head + " One pod carries the steady work."
    beyond = listener - active * 24.0
    if beyond >= ADD_A_WORKER_HOURS:
        return head + (f" Listeners needed about {beyond:.0f} hours a day beyond "
                       "the always-on workers: past "
                       f"{ADD_A_WORKER_HOURS:.0f}, one more always-on worker "
                       "costs less than flex workers for it (Active workers in "
                       "the console).")
    if active > 1 and listener <= (active - 1) * 24.0 - 6.0:
        return head + (" One always-on worker fewer would carry listeners' work "
                       "and save its hourly price, at the cost of more flex "
                       "starts at peaks.")
    if slow:
        return head + (f" {slow} chunk{'s' if slow != 1 else ''} waited over "
                       f"{SLOW_START_SECONDS:.0f} s for a worker to start - flex "
                       "workers booting cold; FlashBoot and the baked image "
                       "shorten that (REMOTE_VOICE.md).")
    return head + " The always-on workers match the work."


def reset(path: Optional[str] = None) -> None:
    """For tests: forget what is held and use this store."""
    with _LOCK:
        _PENDING.clear()
        _PENDING_TAPS.clear()
        _PENDING_LANES.clear()
        _IN_FLIGHT[0] = 0
        _LAST_FLUSH[0] = 0.0
        _FLUSHING[0] = False
    _STORE_PATH[0] = path
