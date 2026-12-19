"""The pod watchdog: a dead voice pod is replaced without the owner (§965).

docs/operations/POD_WATCHDOG_PLAN.md is the proposal the owner accepted on
2026-12-18. It narrows §118: until now FAM never started, stopped or paid for
a worker. **This module is the only code that writes to RunPod**, and it does
nothing unless `POD_WATCHDOG=1`, the hybrid is on (§784), a template is named
and the process is not zero-spend (`spend_guard`, staging).

One beat, from the voice supervisor (`voice_control.supervise_once`):

1. **Is the pod gone?** Two witnesses, both needed: the pod lane is not held
   and verified (`voice_lanes.pod_healthy`), and either RunPod lists no
   `RUNNING` pod named `POD_NAME_PREFIX*`, or one is listed while the
   endpoint answers from this server - which proves this server's network is
   fine and the fault is the pod's. A pod RunPod still calls running while
   the endpoint is unreachable too is this server's network: nothing is done.
   A pod still provisioning or starting is given time, never counted.
2. **Gone for `POD_WATCHDOG_MINUTES`:** the endpoint's Active workers go to 1
   (the bridge: listeners meet a warm worker instead of cold starts) and a
   pod is created from `POD_TEMPLATE_ID`, trying `POD_GPU_TYPES` in order.
3. **The new pod proves itself** by registering (§112) an address RunPod
   lists for it, ready. Only then are the old `POD_NAME_PREFIX*` pods
   terminated and the bridge lowered - and only if this module raised it.
4. **Every action is a row on /admin and an email.**

Limits, all enforced here: one replacement per `POD_WATCHDOG_COOLDOWN_HOURS`
(the clock is in the database, so a restart of this server does not reset
it); never a create while `MAX_PODS` pods with the prefix exist, counted from
RunPod's own list; a bridge this module raised is lowered after
`POD_BRIDGE_HOURS` whatever happened; a new pod that is not ready inside
`READY_MINUTES` is terminated (it is ours, and it is not working); anything
RunPod answers that this module does not recognise ends the beat, writes
nothing more, and says why. Never raises into the supervisor.

RunPod's REST v1 was retired on 2026-11-15; the calls are v2
(`RUNPOD_API_URL`, https://api.runpod.io/v2), written from RunPod's v2
reference and tested with fakes - the first real call is the owner's test.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Awaitable, Callable, Optional
from urllib.parse import urlparse

import db as store_db
from config import settings
from paths import data_path

log = logging.getLogger("pod_watchdog")

#: Pods with the prefix that may exist at once: the old one and its
#: replacement. A create that would make a third is refused.
MAX_PODS = 2
#: How long a pod we created has to register, ready, before it is ended.
READY_MINUTES = 30.0
#: How long a pod the owner or we just made may provision or start before
#: it counts as gone.
STARTING_GRACE_MINUTES = 20.0
#: How often a replacement that found no capacity is tried again (no pod is
#: made by a failed attempt, so this costs nothing).
RETRY_MINUTES = 30.0
#: Statuses RunPod reports for a pod (v2 `PodStatus`).
STARTING = ("PROVISIONING", "STARTING")
ENDED = ("TERMINATED",)

#: `ask(method, url, key, body) -> (status, json-or-None)`, injectable for tests.
Ask = Callable[[str, str, str, Optional[dict]], Awaitable[tuple[int, object]]]

_LOCK = threading.Lock()
_PATH: list = [None]
_LAST: dict = {"at": 0.0, "said": "", "state": {}}


# ---- settings ---------------------------------------------------------------

def gpu_types() -> list[str]:
    return [g.strip() for g in (settings.pod_gpu_types or "").split(",") if g.strip()]


def prefix() -> str:
    return (settings.pod_name_prefix or "").strip()


def why_off() -> str:
    """Why the watchdog will do nothing, or "" when it is armed."""
    if not settings.pod_watchdog:
        return "POD_WATCHDOG is off"
    if not getattr(settings, "remote_voice_hybrid", False):
        return "the hybrid is off (REMOTE_VOICE_HYBRID=0): there is no pod to keep"
    try:
        import spend_guard

        zero, reason = spend_guard.wanted()
        if zero:
            return f"zero spend: {reason}"
    except Exception:  # noqa: BLE001 - unreadable guard means do not spend
        return "the spend guard could not be read"
    if not (settings.pod_template_id or "").strip():
        return "no POD_TEMPLATE_ID"
    if not prefix():
        return "no POD_NAME_PREFIX"
    if not gpu_types():
        return "no POD_GPU_TYPES"
    if not _api_key():
        return "no RunPod API key"
    return ""


def _api_key() -> str:
    try:
        import runpod_endpoint

        return runpod_endpoint._api_key()
    except Exception:  # noqa: BLE001
        return ""


def _base() -> str:
    return (settings.runpod_api_url or "https://api.runpod.io/v2").rstrip("/")


# ---- the durable state ------------------------------------------------------

def _path() -> str:
    if _PATH[0] is None:
        _PATH[0] = data_path("PROVIDER_USAGE_DB", "provider_usage.db")
    return _PATH[0]


def load() -> dict:
    """The watchdog's memory. Empty when never written; never raises."""
    try:
        with _LOCK:
            conn = store_db.connect(_path(), timeout=5, isolation_level=None)
            try:
                conn.execute("CREATE TABLE IF NOT EXISTS pod_watchdog ("
                             " slot INTEGER PRIMARY KEY, state TEXT NOT NULL)")
                row = conn.execute(
                    "SELECT state FROM pod_watchdog WHERE slot = 1").fetchone()
            finally:
                conn.close()
        return json.loads(row[0]) if row else {}
    except Exception:  # noqa: BLE001
        log.exception("could not read the pod watchdog's state")
        return {"unreadable": True}


def save(state: dict) -> bool:
    try:
        with _LOCK:
            conn = store_db.connect(_path(), timeout=5, isolation_level=None)
            try:
                conn.execute("CREATE TABLE IF NOT EXISTS pod_watchdog ("
                             " slot INTEGER PRIMARY KEY, state TEXT NOT NULL)")
                conn.execute("DELETE FROM pod_watchdog WHERE slot = 1")
                conn.execute("INSERT INTO pod_watchdog (slot, state) VALUES (1, ?)",
                             (json.dumps(state, sort_keys=True),))
            finally:
                conn.close()
        return True
    except Exception:  # noqa: BLE001
        log.exception("could not write the pod watchdog's state")
        return False


# ---- RunPod v2 --------------------------------------------------------------

async def _default_ask(method: str, url: str, key: str,
                       body: Optional[dict]) -> tuple[int, object]:
    import httpx

    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.request(
            method, url, json=body,
            headers={"Authorization": f"Bearer {key}",
                     "Content-Type": "application/json"})
    try:
        data = resp.json() if resp.content else None
    except ValueError:
        data = None
    return resp.status_code, data


def _detail(status: int, data) -> str:
    """RunPod's problem JSON, said in one line (never the key)."""
    if isinstance(data, dict):
        text = data.get("detail") or data.get("title") or data.get("error")
        if text:
            return f"HTTP {status}: {str(text)[:200]}"
    return f"HTTP {status}"


async def list_pods(ask: Ask, key: str) -> Optional[list[dict]]:
    """Every pod on the account whose name has the prefix, or None when
    RunPod could not be read or answered in a shape not recognised."""
    pods: list[dict] = []
    cursor = ""
    for _ in range(20):  # pages; an account with thousands is not this one
        url = f"{_base()}/pods" + (f"?cursor={cursor}" if cursor else "")
        status, data = await ask("GET", url, key, None)
        if status != 200 or not isinstance(data, dict) \
                or not isinstance(data.get("pods"), list):
            return None
        pods.extend(p for p in data["pods"] if isinstance(p, dict))
        page = data.get("pagination") or {}
        cursor = page.get("nextCursor") or ""
        if not page.get("hasNextPage") or not cursor:
            break
    mine = [p for p in pods if str(p.get("name") or "").startswith(prefix())]
    return [p for p in mine if str(p.get("status") or "").upper() not in ENDED]


async def get_pod(ask: Ask, key: str, pod_id: str) -> tuple[int, Optional[dict]]:
    status, data = await ask("GET", f"{_base()}/pods/{pod_id}", key, None)
    return status, data if isinstance(data, dict) else None


async def create_pod(ask: Ask, key: str, gpu: str, name: str) -> tuple[Optional[dict], str]:
    """One create on one GPU type. (pod, "") or (None, why)."""
    body = {"name": name, "templateId": settings.pod_template_id.strip(),
            "gpu": {"id": gpu, "count": 1}, "cloud": "SECURE"}
    status, data = await ask("POST", f"{_base()}/pods", key, body)
    if status in (200, 201) and isinstance(data, dict) and data.get("id"):
        return data, ""
    return None, _detail(status, data)


async def terminate(ask: Ask, key: str, pod_id: str) -> str:
    """"" when RunPod ended it (or it was already gone), else why not."""
    status, data = await ask("DELETE", f"{_base()}/pods/{pod_id}", key, None)
    if status in (200, 204, 404):
        return ""
    return _detail(status, data)


async def set_active_workers(ask: Ask, key: str, count: int) -> str:
    """The endpoint's Active workers (`workers.min`). "" when RunPod took it."""
    eid = (settings.runpod_endpoint_id or "").strip()
    if not eid:
        return "no RUNPOD_ENDPOINT_ID"
    status, data = await ask("PATCH", f"{_base()}/serverless/{eid}", key,
                             {"workers": {"min": int(count)}})
    if status in (200, 204):
        return ""
    return _detail(status, data)


def addresses(pod: dict) -> set[tuple[str, int]]:
    """(ip, public port) pairs RunPod maps for a pod's TCP ports."""
    out: set[tuple[str, int]] = set()
    runtime = pod.get("runtime") if isinstance(pod, dict) else None
    ports = runtime.get("ports") if isinstance(runtime, dict) else None
    for port in ports or []:
        if not isinstance(port, dict):
            continue
        if str(port.get("type") or "").lower() != "tcp":
            continue
        try:
            out.add((str(port.get("ip") or ""), int(port.get("public"))))
        except (TypeError, ValueError):
            continue
    return {a for a in out if a[0]}


# ---- what this server can see --------------------------------------------

def pod_healthy() -> bool:
    try:
        import voice_lanes

        return voice_lanes.pod_healthy()
    except Exception:  # noqa: BLE001
        return False


def endpoint_answering() -> bool:
    """The serverless endpoint is held and verified from this server."""
    try:
        import voice_control

        held = voice_control.held()
        return (held is not None and getattr(held, "transport", "") == "runpod"
                and voice_control.fresh())
    except Exception:  # noqa: BLE001
        return False


def ready_registrations() -> set[tuple[str, int]]:
    """(host, port) of every worker that registered ready inside the TTL."""
    out: set[tuple[str, int]] = set()
    try:
        import voice_registry

        for reg in voice_registry.registry().live(settings.voice_registry_ttl):
            if not reg.ready:
                continue
            parsed = urlparse(reg.url)
            if parsed.hostname and parsed.port:
                out.add((parsed.hostname, int(parsed.port)))
    except Exception:  # noqa: BLE001
        pass
    return out


def _started(pod: dict) -> float:
    """When RunPod says the pod was made, as epoch seconds (0 if unknown)."""
    for field in ("createdAt", "startedAt"):
        raw = pod.get(field)
        if isinstance(raw, (int, float)):
            return float(raw) / (1000.0 if raw > 1e11 else 1.0)
        if isinstance(raw, str) and raw:
            try:
                from datetime import datetime

                return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
    return 0.0


def witness(pods: list[dict], endpoint_ok: bool, now: float) -> tuple[bool, str]:
    """RunPod's side of "the pod is gone": (counts, why)."""
    for pod in pods:
        status = str(pod.get("status") or "").upper()
        if status in STARTING:
            made = _started(pod)
            if not made or now - made < STARTING_GRACE_MINUTES * 60:
                return False, f"pod {pod.get('id')} is {status.lower()}; waiting"
    running = [p for p in pods if str(p.get("status") or "").upper() == "RUNNING"]
    if not running:
        return True, "RunPod lists no running voice pod"
    if endpoint_ok:
        return True, ("RunPod says the pod runs but it does not answer, while "
                      "the endpoint answers from this server")
    return False, ("the pod and the endpoint both fail to answer: this server's "
                   "network, not the pod - nothing to replace")


# ---- the beat ------------------------------------------------------------

def _say(kind: str, detail: str, severity: str = "notice", email: bool = True) -> None:
    """A row on /admin and, for actions, one email. Never raises."""
    _LAST["said"] = f"{kind}: {detail}"
    log.warning("pod watchdog: %s - %s", kind, detail)
    try:
        import pipeline_errors

        pipeline_errors.record("voice", f"pod watchdog: {kind}", detail,
                               severity=severity)
    except Exception:  # noqa: BLE001
        pass
    if email:
        try:
            import voice_control

            voice_control._email(f"FAM: voice pod - {kind}",
                                 f"{detail}\n\nDetails: /admin (errors, voice "
                                 "stage) and /api/health (tts.remote.watchdog).\n"
                                 "Turn this off: POD_WATCHDOG=0 on Render.")
        except Exception:  # noqa: BLE001
            pass


async def beat(*, ask: Optional[Ask] = None, now: float = 0.0) -> str:
    """One look, and at most one step. Returns what it did, in words."""
    try:
        return await _beat(ask or _default_ask, now or time.time())
    except Exception as exc:  # noqa: BLE001 - never costs the supervisor
        log.exception("pod watchdog beat failed")
        return f"failed: {type(exc).__name__}"


async def _beat(ask: Ask, now: float) -> str:
    off = why_off()
    _LAST["at"] = now
    if off:
        _LAST["said"] = f"off: {off}"
        return _LAST["said"]
    state = load()
    if state.get("unreadable"):
        _LAST["said"] = "the watchdog's memory cannot be read; doing nothing"
        return _LAST["said"]
    key = _api_key()
    try:
        said = await _step(ask, key, state, now)
    finally:
        _LAST["state"] = dict(state)
    _LAST["said"] = said
    return said


async def _lower_bridge(ask: Ask, key: str, state: dict, why: str) -> str:
    if not state.get("bridge_raised_at"):
        return ""
    problem = await set_active_workers(ask, key, 0)
    if problem:
        # Said once per refusal, not once per beat: the supervisor beats
        # every minute and each failed try would otherwise be an email.
        if not state.get("lower_failed_said"):
            state["lower_failed_said"] = True
            save(state)
            _say("could not lower the endpoint", f"Active workers is still 1 "
                 f"({problem}). Set it to 0 in RunPod's console.", "error")
        return f"bridge not lowered: {problem}"
    state.pop("bridge_raised_at", None)
    state.pop("lower_failed_said", None)
    save(state)
    _say("endpoint back to 0", f"Active workers set back to 0: {why}.", email=False)
    return "bridge lowered"


async def _step(ask: Ask, key: str, state: dict, now: float) -> str:
    # A bridge this module raised never outlives POD_BRIDGE_HOURS.
    raised = float(state.get("bridge_raised_at") or 0)
    if raised and now - raised > settings.pod_bridge_hours * 3600:
        # One bridge per incident: not raised again until a pod answers.
        first = not state.get("bridge_spent")
        state["bridge_spent"] = True
        save(state)
        problem = await _lower_bridge(ask, key, state, f"no pod was verified in "
                                      f"{settings.pod_bridge_hours:g} hours")
        if first:
            back = ("the endpoint is back to Active workers 0 (cold starts)"
                    if problem == "bridge lowered" else
                    "lowering the endpoint's Active workers was refused (see "
                    "the next message)")
            _say("gave up keeping the endpoint warm",
                 f"No replacement pod was verified within "
                 f"{settings.pod_bridge_hours:g} hours, so {back}. Deploy a pod "
                 "from the template by hand.", "error")

    if state.get("replacing"):
        return await _follow(ask, key, state, now)

    if pod_healthy():
        changed = bool(state.get("down_since") or state.get("bridge_spent"))
        state.pop("down_since", None)
        state.pop("bridge_spent", None)
        lowered = await _lower_bridge(ask, key, state, "the pod answers again")
        if changed:
            save(state)
        return lowered or "pod healthy"

    pods = await list_pods(ask, key)
    if pods is None:
        return "RunPod's pod list could not be read; doing nothing"
    counts, why = witness(pods, endpoint_answering(), now)
    if not counts:
        if state.pop("down_since", None):
            save(state)
        return why
    if not state.get("down_since"):
        state["down_since"] = now
        save(state)
    gone = now - float(state["down_since"])
    if gone < settings.pod_watchdog_minutes * 60:
        return f"{why}; gone {gone / 60:.0f} of {settings.pod_watchdog_minutes:g} minutes"
    return await _replace(ask, key, state, pods, why, now)


async def _replace(ask: Ask, key: str, state: dict, pods: list[dict],
                   why: str, now: float) -> str:
    last = float(state.get("last_replacement_at") or 0)
    cooldown = settings.pod_watchdog_cooldown_hours * 3600
    if last and now - last < cooldown:
        if not state.get("cooldown_said"):
            state["cooldown_said"] = True
            save(state)
            _say("not replacing (cooldown)",
                 f"The pod is gone ({why}), but a replacement was already made "
                 f"{(now - last) / 3600:.1f} hours ago; the limit is one per "
                 f"{settings.pod_watchdog_cooldown_hours:g} hours. The endpoint "
                 "carries the voice. Deploy from the template by hand if needed.",
                 "error")
        return "cooldown"
    tried = float(state.get("last_attempt_at") or 0)
    if tried and now - tried < RETRY_MINUTES * 60:
        return "waiting to try again"
    if len(pods) >= MAX_PODS:
        if not state.get("cap_said"):
            state["cap_said"] = True
            save(state)
            _say("not replacing (two pods exist)",
                 f"{len(pods)} pods named {prefix()}* exist already "
                 f"({', '.join(str(p.get('id')) for p in pods)}); this never "
                 "makes a third. Terminate the dead one in RunPod's console.",
                 "error")
        return "cap"
    state["last_attempt_at"] = now
    state.pop("cooldown_said", None)
    state.pop("cap_said", None)
    save(state)

    bridged = ""
    if (not state.get("bridge_raised_at") and not state.get("bridge_spent")
            and _endpoint_min() == 0):
        problem = await set_active_workers(ask, key, 1)
        if problem:
            bridged = f" The endpoint could not be kept warm ({problem})."
        else:
            state["bridge_raised_at"] = now
            save(state)
            bridged = " The endpoint's Active workers is 1 until the new pod is verified."

    name = f"{prefix()}-{time.strftime('%m%d-%H%M', time.gmtime(now))}"
    reasons = []
    for gpu in gpu_types():
        pod, problem = await create_pod(ask, key, gpu, name)
        if pod is None:
            reasons.append(f"{gpu}: {problem}")
            if problem.startswith(("HTTP 401", "HTTP 402", "HTTP 403", "HTTP 422")):
                break  # the key, the balance or the request: another GPU will not help
            continue
        state.update(replacing=True, created_id=str(pod["id"]), created_at=now,
                     created_gpu=gpu, last_replacement_at=now,
                     old_ids=[str(p.get("id")) for p in pods if p.get("id")])
        save(state)
        _say("replacing the pod",
             f"The voice pod is gone ({why}). Created {pod['id']} on {gpu} "
             f"from template {settings.pod_template_id}.{bridged} The old pod(s) "
             f"{', '.join(state['old_ids']) or 'none'} will be terminated once "
             "the new one answers.", "error")
        return f"created {pod['id']} on {gpu}"
    _say("could not replace the pod",
         f"The voice pod is gone ({why}), and no pod could be created: "
         f"{'; '.join(reasons)}.{bridged} Tried again in {RETRY_MINUTES:g} "
         "minutes; the endpoint carries the voice meanwhile.", "error")
    return "no pod created"


def _endpoint_min() -> Optional[int]:
    try:
        import runpod_endpoint

        read = runpod_endpoint.known()
        return None if read is None else read[0]
    except Exception:  # noqa: BLE001
        return None


async def _follow(ask: Ask, key: str, state: dict, now: float) -> str:
    """A pod we made: wait for it to register, then retire the old ones."""
    created = str(state.get("created_id") or "")
    status, pod = await get_pod(ask, key, created)
    pod_status = str((pod or {}).get("status") or "").upper()
    if status == 404 or pod_status in ENDED + ("ERROR", "EXITED"):
        return await _abandon(ask, key, state, f"the new pod is {pod_status.lower() or 'gone'}")
    waited = now - float(state.get("created_at") or now)
    if pod is not None and pod_status == "RUNNING":
        mine = addresses(pod)
        if mine and mine & ready_registrations():
            return await _finish(ask, key, state)
        if not mine and pod_healthy() and waited > READY_MINUTES * 60 / 2:
            # RunPod does not say where it is; the lane answers, but this
            # cannot prove it is the new pod. Ends nothing; asks the owner.
            state["replacing"] = False
            state.pop("down_since", None)
            save(state)
            await _lower_bridge(ask, key, state, "a pod answers again")
            _say("check the old pod",
                 f"New pod {created} is running and a pod answers, but RunPod "
                 "did not say which address is the new one, so the old pod(s) "
                 f"{', '.join(state.get('old_ids') or [])} were not terminated. "
                 "Terminate the dead one in RunPod's console.", "error")
            return "finished without terminating"
    if waited > READY_MINUTES * 60:
        return await _abandon(ask, key, state,
                              f"it did not answer within {READY_MINUTES:g} minutes")
    return f"waiting for {created} ({pod_status.lower() or 'unknown'})"


async def _finish(ask: Ask, key: str, state: dict) -> str:
    created = state.get("created_id")
    problems = []
    for old in state.get("old_ids") or []:
        if old == created:
            continue
        problem = await terminate(ask, key, old)
        if problem:
            problems.append(f"{old}: {problem}")
    state.update(replacing=False)
    for k in ("down_since", "old_ids", "last_attempt_at", "bridge_spent"):
        state.pop(k, None)
    save(state)
    await _lower_bridge(ask, key, state, "the new pod is verified")
    tail = (f" Could not terminate: {'; '.join(problems)} - do it in RunPod's "
            "console." if problems else " The old pod was terminated.")
    _say("pod replaced", f"New pod {created} ({state.get('created_gpu')}) "
         f"registered and answers.{tail}", "error" if problems else "notice")
    return f"replaced by {created}"


async def _abandon(ask: Ask, key: str, state: dict, why: str) -> str:
    created = str(state.get("created_id") or "")
    problem = await terminate(ask, key, created) if created else ""
    state.update(replacing=False)
    state.pop("old_ids", None)
    save(state)
    _say("replacement failed",
         f"New pod {created} was abandoned: {why}. "
         + (f"It could not be terminated ({problem}); do it in RunPod's console. "
            if problem else "It was terminated. ")
         + "The endpoint carries the voice; the next try is after the cooldown.",
         "error")
    return f"abandoned {created}"


def report() -> dict:
    """For /api/health: what it is set to and what it last did. No secrets."""
    state = _LAST.get("state") or {}
    return {
        "armed": not why_off(),
        "off_because": why_off() or None,
        "last_beat_seconds_ago": (round(time.time() - _LAST["at"], 1)
                                  if _LAST["at"] else None),
        "last": _LAST["said"] or None,
        "replacing": bool(state.get("replacing")),
        "created": state.get("created_id"),
        "last_replacement_at": state.get("last_replacement_at"),
        "bridge_raised_at": state.get("bridge_raised_at"),
    }


def _reset_for_tests(path: Optional[str] = None) -> None:
    _PATH[0] = path
    _LAST.update(at=0.0, said="", state={})
