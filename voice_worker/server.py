"""Always-on entrypoint: the same voice, behind a plain HTTP port.

    uvicorn voice_worker.server:app --host 0.0.0.0 --port 8001

This is the other half of the switch `remote_voice.py` describes. Serverless
sleeps and pays per second; a pod stays up and pays per hour, which becomes the
cheaper answer somewhere north of a few hours of audio a day and is always the
lower-latency one because nothing ever cold-starts. Moving between them is two
environment variables on the app, because both entrypoints wrap one
`synthesise()` and answer with the identical object.

## The port is the security boundary

A serverless endpoint is authenticated by RunPod: a job needs the account's API
key to be queued at all. A pod's exposed port is authenticated by nobody. So
`REMOTE_VOICE_TOKEN` is checked here when it is set, and its absence is logged
at every boot rather than assumed to be deliberate - an open endpoint on a
rented GPU is somebody else's free TTS service, billed to you, and it would
look exactly like your own traffic in the metering log.
"""
from __future__ import annotations

import asyncio
import logging
import os
import secrets
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import FastAPI, Header, HTTPException, Request  # noqa: E402

from voice_worker import register  # noqa: E402
from voice_worker.synth import (  # noqa: E402
    WorkerError, identity, preflight, synthesise)


logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("voice_worker")

app = FastAPI(title="FAM voice worker")

#: Shared secret the app sends as `Authorization: Bearer ...`. Read at import
#: from the process environment: this is a single-purpose container, and a
#: rotation is a restart.
TOKEN = (os.environ.get("REMOTE_VOICE_TOKEN") or "").strip()

#: The rate the loaded model actually emits, once it has been loaded. Reported
#: rather than assumed: the app refuses a worker whose rate disagrees with the
#: header it has already written, and it can only do that if the worker says.
_RATE: int = 0

#: A strong reference to the heartbeat, which asyncio keeps only weakly. A
#: registration task that is collected mid-flight is a worker that announces
#: itself once and then goes quiet, which is worse than one that never did.
_BEATS: set = set()


def _authorised(header: str | None) -> bool:
    """Constant-time comparison, so the check cannot be timed open."""
    if not TOKEN:
        return True
    sent = (header or "")
    prefix = "Bearer "
    if sent.startswith(prefix):
        sent = sent[len(prefix):]
    return secrets.compare_digest(sent.strip(), TOKEN)


@app.on_event("startup")
async def _startup() -> None:
    ready, detail = preflight()
    if not ready:
        # Loud, and then it keeps serving /health so an operator can see why.
        # Unlike the serverless worker there is no queue to poison here, and a
        # container that exits on boot is harder to diagnose than one that
        # answers the question.
        log.error("this worker cannot speak: %s", detail)
        return
    if not TOKEN:
        log.warning("REMOTE_VOICE_TOKEN is not set: this port will synthesise "
                    "for anyone who can reach it, billed to this pod")
    log.info("chatterbox ready (%s); loading the model", detail)
    from voice_worker.synth import _load

    global _RATE
    _RATE = await _load()
    log.info("model resident, emitting %s Hz", _RATE)


@app.on_event("startup")
async def _register() -> None:
    """Tell the app where this worker is, and keep telling it.

    The pod knows its own address and the app does not - which is the whole of
    PROBLEMS.md §112. A worker with no `FAM_APP_URL` skips this and serves
    exactly as before: registration is a rung of the app's ladder, never a
    dependency of speech.
    """
    problem = register.why_not()
    if problem:
        log.info("not announcing this worker to an app: %s", problem)
        return
    beat = asyncio.create_task(register.heartbeat_forever(
        lambda: (*preflight(), _RATE)))
    _BEATS.add(beat)
    beat.add_done_callback(_BEATS.discard)


@app.on_event("shutdown")
async def _withdraw() -> None:
    """Say it is going, so the app stops offering it before the TTL does."""
    await register.withdraw()


@app.on_event("startup")
async def _announce() -> None:
    """Say what this container serves, and where.

    A 404 in the app's log says only that nothing was home at an address. It
    cannot say whether this worker was the thing that answered, was listening
    on another port, or was never started in `http` mode at all - and the pod's
    own log is the one place all three are visible. So it is printed rather
    than left to be inferred from a Dockerfile.
    """
    routes = sorted(f"{sorted(r.methods)[0]} {r.path}"
                    for r in app.routes if getattr(r, "methods", None))
    # `register.port()` rather than `PORT`, because on a container running more
    # than the worker those are different numbers and this line is the one an
    # operator reads to decide whether the address is right (PROBLEMS.md §117).
    log.info("serving on port %s: %s", register.port(), ", ".join(routes))
    log.info("this worker's address, as it will announce it: %s",
             register.public_url() or "unknown (set PUBLIC_WORKER_URL)")


def _retakes(name: str = "retakes") -> int:
    try:
        from tts import ChatterboxEngine
        return int(getattr(ChatterboxEngine, name))
    except Exception:  # noqa: BLE001 - a count, never the probe
        return 0


def _by_words() -> dict:
    try:
        from tts import ChatterboxEngine
        return {k: dict(v) for k, v in ChatterboxEngine.by_words.items()}
    except Exception:  # noqa: BLE001 - a count, never the probe
        return {}


@app.get("/health")
async def health() -> dict:
    """What this worker can actually do, and which build of it is doing it.

    Cheap enough to be a probe target, and it is one: `voice_control.verify`
    calls this rather than asking for audio, because a health check that costs
    a synthesis is a health check that gets switched off.

    It carries the identity for the same reason `/api/health` carries `build`
    (§77): "the fix is pushed" and "the fix is on the card" are the same
    sentence from the app's side, and the difference has cost a day.
    """
    ready, detail = preflight()
    body = {"ready": ready, "detail": detail, "engine": "chatterbox",
            "authenticated": bool(TOKEN),
            "sample_rate": _RATE or None,
            "registering": not register.why_not(),
            # Readings taken again for running twice their length (§652).
            "retakes": _retakes(),
            # Readings taken again for a held, sung note, and notes
            # silenced because the retake sang too (§856).
            "squeal_retakes": _retakes("squeal_retakes"),
            "squeals_silenced": _retakes("squeals_silenced"),
            # Readings that ran short, and every reading by its chunk's
            # size in words (§931, P5.2/P5.3): `tools/chunk_sizes.py`.
            "short_readings": _retakes("short_readings"),
            "readings_by_words": _by_words()}
    body.update(identity())
    return body


@app.post("/synth")
async def synth(request: Request,
                authorization: str | None = Header(default=None)) -> dict:
    if not _authorised(authorization):
        raise HTTPException(status_code=401, detail="bad or missing bearer token")
    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400,
                            detail=f"body is not JSON: {exc}") from exc
    try:
        return await synthesise(payload)
    except WorkerError as exc:
        # 422, not 500: everything `WorkerError` covers is something the caller
        # or the deployment can fix, and the message says which.
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # pragma: no cover - depends on the card
        log.exception("synthesis failed")
        raise HTTPException(status_code=500,
                            detail=f"{type(exc).__name__}: {exc}") from exc
