"""Two lanes for one voice: a pod for the steady work, the endpoint for overflow
(§784, docs/operations/HYBRID_VOICE_PLAN.md).

Why
---
An always-on worker on the RunPod endpoint is billed by the hour at the
endpoint's price ($0.58/h for the 16 GB class); the same card rented as a pod
is $0.25-0.28/h. A card that is on around the clock gets nothing from the
endpoint's per-second billing, so with `REMOTE_VOICE_HYBRID=1` the pod is the
always-on card and the endpoint, at Active workers 0, only takes what the pod
cannot take in time.

The decision, per chunk (`choose`)
----------------------------------
1. Not hybrid, or the held worker is not a pod: today's path, untouched.
2. The pod's gate is free: the pod.
3. A **background** chunk (voiced ahead, §610; finished after the listener
   left, §614): the pod, always. It waits; it never costs an endpoint second.
4. A **listener's** chunk with the pod busy overflows only when that is
   faster: an endpoint worker is idle (RunPod's free `/health`, believed
   `IDLE_SECONDS`) and the pod's queue would make it wait more than
   `HYBRID_OVERFLOW_SECONDS`; or the pod's queue is longer than a cold
   start. Otherwise it waits for the pod.

A pod that fails is the existing failover (`remote_voice._after_failure`):
`voice_control` demotes it and the ladder's next rung, the endpoint, answers
until the pod is back - except for background chunks, which wait.

Never raises on the decision: anything it cannot read means the pod.
"""
from __future__ import annotations

import asyncio
import logging
import statistics
import time
from collections import deque
from typing import Optional

from config import settings

log = logging.getLogger("voice_lanes")

#: How long RunPod's count of idle endpoint workers is believed.
IDLE_SECONDS = 5.0
#: How long the decision waits for that count before choosing the pod.
IDLE_TIMEOUT = 1.0
#: Chunks the pod voices at once: one card, one generation (§609).
POD_CONCURRENCY = 1
#: Recent chunk times on the pod, for the queue's length in seconds.
_CHUNKS: deque = deque(maxlen=50)
#: Recent slow starts on the endpoint (`delayTime`), for the cold start.
_COLD: deque = deque(maxlen=20)
#: Seconds one chunk takes on the pod until measured.
DEFAULT_CHUNK_SECONDS = 4.0
#: Overflows kept for /api/health.
MAX_RECENT = 8

_STATE: dict = {"idle": None, "idle_at": 0.0, "idle_why": "",
                "overflows": 0, "kept": 0, "recent": []}
_GATES: dict = {}


def enabled() -> bool:
    return bool(getattr(settings, "remote_voice_hybrid", False))


def is_pod(endpoint) -> bool:
    """The pod lane is anything spoken to over HTTP: a pinned, registered or
    discovered pod (`voice_control`'s first three rungs)."""
    return getattr(endpoint, "transport", "") == "http"


def pod_healthy() -> bool:
    """A pod is held and was verified inside `VOICE_VERIFY_TTL`."""
    try:
        import voice_control

        return is_pod(voice_control.held()) and voice_control.fresh()
    except Exception:  # noqa: BLE001 - a report is never load-bearing
        return False


def active() -> bool:
    """The hybrid is switched on and its pod is up."""
    return enabled() and pod_healthy()


def overflow_endpoint():
    """The endpoint lane, or None when the deployment has none."""
    try:
        import voice_control

        endpoint = voice_control._serverless()
        if endpoint is not None and voice_control.recently_failed(endpoint.key()):
            return None  # failed inside VOICE_RETRY_SECONDS: wait for the pod
        return endpoint
    except Exception:  # noqa: BLE001
        return None


def overflow_size() -> int:
    """Chunks the endpoint may take at once: the console's Max workers
    while RunPod's read is believed (§783), else `REMOTE_VOICE_FLEX_WORKERS`,
    at least one."""
    try:
        import runpod_endpoint

        read = runpod_endpoint.known()
        if read is not None and read[1] is not None:
            return max(1, int(read[1]))
    except Exception:  # noqa: BLE001
        pass
    return max(1, int(settings.remote_voice_flex_workers or 0))


def gate(lane: str):
    """Each lane's own earliest-deadline gate."""
    import voice_schedule

    size = POD_CONCURRENCY if lane == "pod" else overflow_size()
    held = _GATES.get(lane)
    if held is None or held.size != size:
        held = _GATES[lane] = voice_schedule.DeadlineGate(size)
    return held


def _free(g) -> bool:
    return g._busy < g.size and not g.waiting


def chunk_seconds() -> float:
    """The median recent chunk on the pod."""
    return statistics.median(_CHUNKS) if _CHUNKS else DEFAULT_CHUNK_SECONDS


def note_chunk(seconds: float) -> None:
    if seconds and seconds > 0:
        _CHUNKS.append(float(seconds))


def cold_start_seconds() -> float:
    """The median recent slow start on the endpoint, else the setting."""
    if len(_COLD) >= 3:
        return statistics.median(_COLD)
    return float(settings.hybrid_cold_start_seconds)


def note_start(delay_ms) -> None:
    """A finished endpoint job's `delayTime` (ms); only slow starts are
    kept. Never raises: a count never fails a chunk."""
    try:
        import gpu_busy

        seconds = float(delay_ms or 0) / 1000.0
        if seconds > gpu_busy.SLOW_START_SECONDS:
            _COLD.append(seconds)
    except Exception:  # noqa: BLE001
        return


def pod_wait(g, deadline: float) -> float:
    """Seconds this chunk would wait for the pod: the chunk on it, and every
    waiter that goes first (earlier deadline)."""
    ahead = sum(1 for d, _, f in g._waiters if not f.done() and d <= deadline)
    return (min(g._busy, g.size) + ahead) * chunk_seconds() / g.size


def _listener(turn) -> bool:
    import voice_schedule

    return (turn is not None and not turn.ahead
            and turn.deadline != voice_schedule.NO_DEADLINE)


async def idle_workers(endpoint=None, ask=None) -> Optional[int]:
    """Idle workers on the endpoint now, from its free `/health`, or None."""
    now = time.monotonic()
    if _STATE["idle"] is not None and now - _STATE["idle_at"] < IDLE_SECONDS:
        return _STATE["idle"]
    endpoint = endpoint or overflow_endpoint()
    if endpoint is None:
        return None
    try:
        body = await asyncio.wait_for((ask or _ask)(endpoint), IDLE_TIMEOUT)
        idle = int(((body or {}).get("workers") or {}).get("idle", 0))
    except Exception as exc:  # noqa: BLE001 - unknown is "not idle"
        _STATE.update(idle=None, idle_at=0.0, idle_why=type(exc).__name__)
        return None
    _STATE.update(idle=idle, idle_at=now, idle_why="")
    return idle


async def _ask(endpoint) -> dict:
    import httpx

    async with httpx.AsyncClient(timeout=IDLE_TIMEOUT) as client:
        response = await client.get(
            f"{endpoint.url}/health",
            headers={"Authorization": f"Bearer {endpoint.token}"})
        response.raise_for_status()
        return response.json()


async def choose(pod, ask=None):
    """`(endpoint, lane, reason)` for the next chunk, given the held pod."""
    import voice_schedule

    pod_gate = gate("pod")
    if _free(pod_gate):
        return pod, "pod", "the pod is free"
    turn = voice_schedule.CURRENT.get()
    if not _listener(turn):
        return pod, "pod", "background work waits for the pod"
    overflow = overflow_endpoint()
    if overflow is None:
        return pod, "pod", "no endpoint to overflow to"
    if not _free(gate("endpoint")):
        return pod, "pod", "the endpoint lane is full"
    wait = pod_wait(pod_gate, turn.deadline)
    idle = await idle_workers(overflow, ask)
    if idle and wait > float(settings.hybrid_overflow_seconds):
        return overflow, "endpoint", (f"an endpoint worker is idle and the pod "
                                      f"is ~{wait:.0f}s away")
    cold = cold_start_seconds()
    if wait > cold:
        return overflow, "endpoint", (f"the pod is ~{wait:.0f}s away, longer "
                                      f"than a cold start (~{cold:.0f}s)")
    _STATE["kept"] += 1
    return pod, "pod", f"waiting ~{wait:.0f}s for the pod beats a cold start"


def note_overflow(reason: str) -> None:
    # The idle worker this chunk was sent to is not idle any more; without
    # this, a second chunk inside IDLE_SECONDS would go to a worker that is
    # not there and queue or boot cold.
    if _STATE["idle"]:
        _STATE["idle"] -= 1
    _STATE["overflows"] += 1
    _STATE["recent"].append({"at": time.time(), "reason": reason})
    del _STATE["recent"][:-MAX_RECENT]
    log.info("voice overflow to the endpoint: %s", reason)
    try:
        import gpu_busy

        gpu_busy.overflow(reason)
    except Exception:  # noqa: BLE001
        pass


def report() -> dict:
    """For `/api/health` -> `tts.remote.lanes`. Never raises."""
    out: dict = {"hybrid": enabled()}
    if not enabled():
        return out
    try:
        import voice_control

        held = voice_control.held()
        overflow = overflow_endpoint()
        out.update({
            "base": held.as_dict() if is_pod(held) else None,
            "base_healthy": pod_healthy(),
            "overflow": overflow.as_dict() if overflow else None,
            "overflow_size": overflow_size(),
            "held": "pod" if is_pod(held) else ("endpoint" if held else None),
            "chunk_seconds": round(chunk_seconds(), 2),
            "cold_start_seconds": round(cold_start_seconds(), 1),
            "overflows": _STATE["overflows"],
            "waited_for_pod": _STATE["kept"],
            "last_overflow": _STATE["recent"][-1] if _STATE["recent"] else None,
        })
        if not held:
            out["detail"] = "no worker is held yet"
        elif not is_pod(held):
            out["detail"] = ("the pod is down or not found: every chunk is on "
                             "the endpoint at flex prices until it is back")
    except Exception as exc:  # noqa: BLE001
        out["error"] = type(exc).__name__
    return out


def reset() -> None:
    _CHUNKS.clear()
    _COLD.clear()
    _GATES.clear()
    _STATE.update(idle=None, idle_at=0.0, idle_why="", overflows=0, kept=0,
                  recent=[])
