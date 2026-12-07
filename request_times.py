"""How long each request took, and who waited (§782).

The owner's phone sat on blank screens for a minute and nothing here could
say why: the access log has a line per answer and no duration, and a request
that is never answered has no line at all. This keeps, in the process:

* per route: how many, the median and 95th percentile of the last
  `SAMPLES` , the slowest, and how many took over `SLOW_SECONDS`;
* the requests in flight right now, with their ages - a stall is a list of
  old ones;
* the last `RECENT` slow requests, with the listener and the client build,
  for `/api/admin/requests` only (never `/api/health`, which is public);
* what each app said its own launch took (`note_launch`), per listener;
* the processor each route costs (§800): the process's CPU time between
  any two requests starting or ending is shared equally among the requests
  in flight then, and what passes with none in flight is the background's.
  Approximate where requests overlap, and honest about it: a route's total
  is what it was charged, and `outside_requests_ms` what nobody was.

Nothing is stored; a restart forgets it. Never raises into a request.
"""
from __future__ import annotations

import collections
import itertools
import threading
import time

import slow_stacks

#: A request slower than this is counted slow and kept in `recent`.
SLOW_SECONDS = 1.0
SAMPLES = 200
RECENT = 200
LAUNCHES = 100
ROUTES_MAX = 400

_LOCK = threading.Lock()
_IDS = itertools.count(1)
_FLYING: dict = {}
_ROUTES: dict = {}
_RECENT: "collections.deque" = collections.deque(maxlen=RECENT)
_LAUNCHES: "collections.deque" = collections.deque(maxlen=LAUNCHES)
_BOOT = time.time()
#: Processor charged to each request in flight, by token (§800).
_CPU: dict = {}
_CPU_AT = [time.process_time()]
_CPU_OUTSIDE = [0.0]
_CPU_BOOT = time.process_time()


def _charge() -> None:
    """Share the processor used since the last start or end among the
    requests in flight. Called with `_LOCK` held."""
    now = time.process_time()
    spent = max(0.0, now - _CPU_AT[0])
    _CPU_AT[0] = now
    if _FLYING:
        share = spent / len(_FLYING)
        for token in _FLYING:
            _CPU[token] = _CPU.get(token, 0.0) + share
    else:
        _CPU_OUTSIDE[0] += spent


def oldest() -> float:
    """Seconds the oldest request being answered has been in flight."""
    with _LOCK:
        if not _FLYING:
            return 0.0
        return time.monotonic() - min(f[0] for f in _FLYING.values())


def begin(method: str, path: str, client: str = "") -> int:
    slow_stacks.start(oldest)
    token = next(_IDS)
    with _LOCK:
        _charge()
        _FLYING[token] = (time.monotonic(), time.time(), method, path, client)
    return token


def end(token: int, status: int, route: str = "", listener: str = "") -> None:
    now = time.monotonic()
    with _LOCK:
        _charge()
        flying = _FLYING.pop(token, None)
        cpu = _CPU.pop(token, 0.0)
        if flying is None:
            return
        began, wall, method, path, client = flying
        took = now - began
        name = f"{method} {route or _shape(path)}"
        row = _ROUTES.get(name)
        if row is None:
            if len(_ROUTES) >= ROUTES_MAX:
                return
            row = _ROUTES[name] = {"count": 0, "slow": 0, "failed": 0, "max": 0.0,
                                   "last": collections.deque(maxlen=SAMPLES),
                                   "cpu": collections.deque(maxlen=SAMPLES),
                                   "cpu_total": 0.0}
        row["count"] += 1
        row["cpu"].append(cpu)
        row["cpu_total"] += cpu
        row["last"].append(took)
        row["max"] = max(row["max"], took)
        if status >= 500 or status == 0:
            row["failed"] += 1
        if took >= SLOW_SECONDS:
            row["slow"] += 1
            _RECENT.append({"at": wall, "route": name, "seconds": round(took, 2),
                            "status": status, "client": client, "listener": listener})


def _shape(path: str) -> str:
    """A path with no route (a static file, a 404): its first three parts."""
    parts = [p for p in path.split("/") if p][:3]
    return "/" + "/".join(parts)


def _centile(values, q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * q))] if ordered else 0.0


def _routes(limit: int) -> list:
    rows = []
    for name, row in _ROUTES.items():
        last = list(row["last"])
        rows.append({"route": name, "count": row["count"], "slow": row["slow"],
                     "failed": row["failed"],
                     "median_ms": round(_centile(last, 0.5) * 1000),
                     "p95_ms": round(_centile(last, 0.95) * 1000),
                     "max_ms": round(row["max"] * 1000),
                     "cpu_median_ms": round(_centile(list(row["cpu"]), 0.5) * 1000, 1),
                     "cpu_total_ms": round(row["cpu_total"] * 1000)})
    rows.sort(key=lambda r: (-r["slow"], -r["p95_ms"]))
    return rows[:limit]


def _cpu_report(limit: int) -> dict:
    """Where the processor went since boot (§800). Called with `_LOCK` held."""
    _charge()
    routes = sorted(((name, row["count"], row["cpu_total"], list(row["cpu"]))
                     for name, row in _ROUTES.items()), key=lambda r: -r[2])
    charged = sum(r[2] for r in routes)
    return {"process_ms": round((time.process_time() - _CPU_BOOT) * 1000),
            "requests_ms": round(charged * 1000),
            "outside_requests_ms": round(_CPU_OUTSIDE[0] * 1000),
            "heaviest_routes": [
                {"route": name, "count": count, "cpu_total_ms": round(total * 1000),
                 "cpu_median_ms": round(_centile(last, 0.5) * 1000, 1)}
                for name, count, total, last in routes[:limit]]}


def report(limit: int = 12) -> dict:
    """For `/api/health`: routes and ages only - nobody's id."""
    now = time.monotonic()
    with _LOCK:
        ages = sorted((now - f[0] for f in _FLYING.values()), reverse=True)
        return {"since": _BOOT, "slow_after_seconds": SLOW_SECONDS,
                "in_flight": len(ages),
                "oldest_in_flight_seconds": round(ages[0], 1) if ages else 0.0,
                "slow_total": sum(r["slow"] for r in _ROUTES.values()),
                "slowest_routes": _routes(limit),
                "cpu": _cpu_report(limit)}


def admin_report() -> dict:
    """For `/api/admin/requests`: the same, every route, plus who waited."""
    now = time.monotonic()
    with _LOCK:
        flying = [{"route": f"{f[2]} {_shape(f[3])}", "age_seconds": round(now - f[0], 1),
                   "client": f[4]} for f in _FLYING.values()]
        flying.sort(key=lambda r: -r["age_seconds"])
        return {"since": _BOOT, "slow_after_seconds": SLOW_SECONDS,
                "in_flight": flying[:100], "routes": _routes(ROUTES_MAX),
                "cpu": _cpu_report(ROUTES_MAX),
                "recent_slow": list(_RECENT)[::-1], "launches": list(_LAUNCHES)[::-1]}


def note_launch(listener: str, client: str, steps: list, total_ms: float) -> None:
    """What an app measured of its own launch: each step's name, how long
    its answer took and whether it came. Bounded on every side."""
    clean = []
    for step in list(steps or [])[:40]:
        if not isinstance(step, dict):
            continue
        try:
            clean.append({"name": str(step.get("name", ""))[:60],
                          "ms": max(0, min(600_000, int(float(step.get("ms") or 0)))),
                          "ok": bool(step.get("ok")),
                          "from_kept": bool(step.get("from_kept"))})
        except (TypeError, ValueError):
            continue
    try:
        total = max(0, min(600_000, int(float(total_ms or 0))))
    except (TypeError, ValueError):
        total = 0
    with _LOCK:
        _LAUNCHES.append({"at": time.time(), "listener": listener, "client": client[:40],
                          "total_ms": total, "steps": clean})


def launches_report() -> dict:
    """For `/api/health`: how long apps say their launches took - no ids."""
    with _LOCK:
        totals = [row["total_ms"] for row in _LAUNCHES if row["total_ms"]]
    return {"reported": len(totals),
            "median_ms": round(_centile(totals, 0.5)),
            "p95_ms": round(_centile(totals, 0.95))}


def reset() -> None:
    with _LOCK:
        _FLYING.clear()
        _CPU.clear()
        _CPU_OUTSIDE[0] = 0.0
        _CPU_AT[0] = time.process_time()
        _ROUTES.clear()
        _RECENT.clear()
        _LAUNCHES.clear()
