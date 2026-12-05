"""The RunPod endpoint's worker counts, as RunPod states them (§783).

Why
---
Since §578 and §613 two settings, `REMOTE_VOICE_ACTIVE_WORKERS` and
`REMOTE_VOICE_FLEX_WORKERS`, had to be kept equal to the endpoint console's
Active workers and Max workers less Active, by hand. They are this app's
belief about somebody else's console ([settings-copied]): when they drift,
FAM either leaves capacity the owner pays for unused (the console raised,
the setting not) or queues chunks at RunPod that boot flex workers nobody
chose (the setting raised, the console not), which is §578's bill.

So RunPod is asked. The endpoint's `workersMin` (always-on) and
`workersMax` are read with the key FAM already holds - a free read, no job,
no worker woken - every voice supervisor beat (`VOICE_SUPERVISE_SECONDS`,
60 s), and believed for `STALE_SECONDS`. While a read is believed,
`remote_voice.active_workers()` and `flex_workers()` are RunPod's numbers;
otherwise the two settings, exactly as before. Scaling the voice is now one
change in one place: the console's Active and Max workers.

What it does not do
-------------------
It never writes to RunPod. Nothing here starts, stops, resizes or pays for
a worker ([voice-address-discovered], §118): the owner sets the console,
FAM reads it. `REMOTE_VOICE_CONCURRENCY` still caps the chunks in flight
whatever the console says, so a Max workers left high in the console
cannot by itself start more than that many workers.

`REMOTE_VOICE_WORKERS_FROM_RUNPOD=0` restores the two settings exactly.
"""
from __future__ import annotations

import logging
import time
from typing import Awaitable, Callable, Optional

from config import settings

log = logging.getLogger("runpod_endpoint")

#: How long one answer is reused before RunPod is asked again.
BELIEVE_SECONDS = 60.0
#: How long the last good answer stands in for the settings after reads
#: start failing. Past this the settings are used again, and /api/health
#: says so - a console read an hour ago is a guess like any other.
STALE_SECONDS = 600.0

_STATE: dict = {"at": 0.0, "min": None, "max": None, "why": "",
                "good_at": 0.0, "good_min": None, "good_max": None,
                "last_error": "", "disagreed": ""}

Ask = Callable[..., Awaitable[Optional[dict]]]


def enabled() -> bool:
    """Whether RunPod's own figures may replace the two settings."""
    s = settings
    return (bool(getattr(s, "remote_voice_workers_from_runpod", True))
            and (s.remote_voice_transport or "").strip().lower() == "runpod")


def _int(value) -> Optional[int]:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def parse(body, endpoint_id: str) -> tuple[Optional[int], Optional[int]]:
    """`(workersMin, workersMax)` for this endpoint out of whichever shape
    RunPod sent (REST v2, REST v1, or GraphQL's list of endpoints)."""
    if isinstance(body, dict) and isinstance(body.get("data"), dict):
        found = ((body["data"].get("myself") or {}).get("endpoints") or [])
        body = next((e for e in found if isinstance(e, dict)
                     and e.get("id") == endpoint_id), None)
    if isinstance(body, dict) and isinstance(body.get("endpoint"), dict):
        body = body["endpoint"]
    if not isinstance(body, dict):
        return None, None
    return _int(body.get("workersMin")), _int(body.get("workersMax"))


async def _default_ask(method: str, url: str, key: str,
                       json: Optional[dict] = None) -> Optional[dict]:
    """One free read from RunPod, or None (logged, never raised)."""
    try:
        import httpx

        async with httpx.AsyncClient(
                timeout=settings.voice_probe_timeout) as client:
            response = await client.request(
                method, url, json=json,
                headers={"Authorization": f"Bearer {key}",
                         "Content-Type": "application/json"})
        if response.status_code >= 400:
            _STATE["last_error"] = f"HTTP {response.status_code}"
            return None
        return response.json()
    except Exception as exc:  # noqa: BLE001 - None is "not known"
        # The kind only: /api/health is public.
        _STATE["last_error"] = type(exc).__name__
        return None


async def refresh(api_key: str = "", *, ask: Optional[Ask] = None,
                  force: bool = False) -> tuple[Optional[int], Optional[int], str]:
    """Ask RunPod for the endpoint's always-on and maximum workers.

    Returns `(workersMin, workersMax, why)` from an answer no older than
    `BELIEVE_SECONDS`, or `(None, None, why)` when RunPod could not be read
    now - a caller that must fail closed (voice ahead) gets no stale answer.
    """
    s = settings
    now = time.monotonic()
    if (not force and _STATE["min"] is not None
            and now - _STATE["at"] < BELIEVE_SECONDS):
        return _STATE["min"], _STATE["max"], _STATE["why"]
    eid = (s.runpod_endpoint_id or "").strip()
    key = api_key or _api_key()
    if not eid or not key:
        _STATE.update(at=0.0, min=None, max=None, why="")
        return None, None, "no RunPod endpoint or key to read the endpoint with"
    asks = (
        ("GET", f"{s.runpod_api_url.rstrip('/')}/endpoints/{eid}", None),
        ("GET", f"{s.runpod_rest_url.rstrip('/')}/endpoints/{eid}", None),
        ("POST", s.runpod_graphql_url,
         {"query": "query { myself { endpoints { id workersMin workersMax } } }"}),
    )
    ask = ask or _default_ask
    for method, url, body in asks:
        low, high = parse(await ask(method, url, key, body), eid)
        if low is None:
            continue
        why = f"RunPod says workersMin={low}" + (
            f", workersMax={high}" if high is not None else "")
        _STATE.update(at=now, min=low, max=high, why=why,
                      good_at=now, good_min=low, good_max=high)
        _note_disagreement(low, high)
        return low, high, why
    _STATE.update(at=0.0, min=None, max=None, why="")
    return None, None, ("RunPod did not say whether the endpoint keeps an "
                        "always-on worker")


def _api_key() -> str:
    try:
        import remote_voice

        return remote_voice.RemoteConfig.from_settings().api_key
    except Exception:  # noqa: BLE001 - no key is "not known"
        return ""


def _note_disagreement(low: int, high: Optional[int]) -> None:
    """Log once per change when the two settings disagree with the console,
    so the owner learns which copy was wrong rather than which one won."""
    s = settings
    said_active = max(0, int(s.remote_voice_active_workers or 0))
    said_flex = max(0, int(s.remote_voice_flex_workers or 0))
    flex = max(0, high - low) if high is not None else None
    parts = []
    if said_active != low:
        parts.append(f"REMOTE_VOICE_ACTIVE_WORKERS={said_active} but the "
                     f"console's Active workers is {low}")
    if flex is not None and low and said_flex != flex:
        parts.append(f"REMOTE_VOICE_FLEX_WORKERS={said_flex} but the console "
                     f"allows {flex} beyond the active ones")
    note = "; ".join(parts)
    if note and note != _STATE["disagreed"]:
        log.info("RunPod's endpoint is used, not the settings: %s", note)
    _STATE["disagreed"] = note


def known() -> Optional[tuple[int, Optional[int]]]:
    """`(workersMin, workersMax)` from the last good read, while it may
    stand in for the settings; None when the settings should be used."""
    if not enabled() or _STATE["good_min"] is None:
        return None
    if time.monotonic() - _STATE["good_at"] > STALE_SECONDS:
        return None
    return _STATE["good_min"], _STATE["good_max"]


def report() -> dict:
    """For /api/health's `remote_voice.workers`: where the counts came from."""
    read = known()
    age = (round(time.monotonic() - _STATE["good_at"])
           if _STATE["good_min"] is not None else None)
    return {
        "from": "runpod" if read else "settings",
        "enabled": enabled(),
        "runpod_min": _STATE["good_min"],
        "runpod_max": _STATE["good_max"],
        "read_seconds_ago": age,
        "stale_after_seconds": STALE_SECONDS,
        "disagrees_with_settings": _STATE["disagreed"] or None,
        "last_error": _STATE["last_error"] or None,
    }


def reset() -> None:
    """For tests."""
    _STATE.update(at=0.0, min=None, max=None, why="", good_at=0.0,
                  good_min=None, good_max=None, last_error="", disagreed="")
