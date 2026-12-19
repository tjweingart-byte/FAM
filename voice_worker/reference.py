"""A pod with no voice asks the app for it, once, at boot (PROBLEMS.md §965).

The reference recording and its rights record used to be copied onto every
pod by hand, so a pod the watchdog makes (`pod_watchdog.py`) would come up
unable to speak. Before the server starts, a worker whose reference is missing
asks `GET <FAM_APP_URL>/api/voice/reference` with the secret it registers
with (`VOICE_REGISTRY_TOKEN`) and writes what it gets where the engine looks
(`ChatterboxEngine.reference_path()`), with the minimal rights record beside
it. The engine's own gate still decides whether it may speak.

Three things it must not do, as `register.py`:

* **be required** - no `FAM_APP_URL` or token, or a reference already there,
  and it does nothing;
* **break the worker** - every failure is one log line, and the worker starts
  as it would have, reporting "no reference voice";
* **accept a different voice** - the recording must match the sha256 the app
  names, and `VOICE_REFERENCE_FINGERPRINT` when the pod has it (§176).
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import pathlib

log = logging.getLogger("voice_worker.reference")

#: Seconds to wait for the app. A worker that cannot reach it starts anyway.
TIMEOUT = 30.0


def _target() -> pathlib.Path:
    from tts import ChatterboxEngine

    return ChatterboxEngine.reference_path()


def check(body: object, pinned: str = "") -> tuple[bytes, dict]:
    """The recording and rights record from the app's answer, or ValueError."""
    if not isinstance(body, dict):
        raise ValueError("the app's answer is not an object")
    recording = base64.b64decode(str(body.get("recording") or ""), validate=True)
    sha = hashlib.sha256(recording).hexdigest()
    if not recording or sha != str(body.get("sha256") or "").lower():
        raise ValueError("the recording does not match the sha256 the app named")
    pinned = (pinned or "").strip().lower()
    if pinned and sha != pinned:
        raise ValueError(f"the app's recording ({sha[:12]}…) is not "
                         f"VOICE_REFERENCE_FINGERPRINT ({pinned[:12]}…)")
    rights = body.get("rights")
    if not isinstance(rights, dict):
        raise ValueError("no rights record came with the recording")
    return recording, rights


def fetch_if_missing(*, get=None, target: pathlib.Path | None = None) -> str:
    """Fetch the reference when this worker has none. Says what it did."""
    from voice_worker import register

    try:
        target = target or _target()
    except Exception as exc:  # noqa: BLE001
        return f"skipped: the engine's reference path is unknown ({exc})"
    if target.exists():
        return "skipped: this worker already has its reference"
    base, token = register.app_url(), register.token()
    if not base or not token:
        return "skipped: FAM_APP_URL or VOICE_REGISTRY_TOKEN is not set"
    try:
        if get is None:
            import httpx

            def get(url: str, headers: dict):
                resp = httpx.get(url, headers=headers, timeout=TIMEOUT)
                return resp.status_code, (resp.json() if resp.content else None)
        status, body = get(f"{base.rstrip('/')}/api/voice/reference",
                           {"Authorization": f"Bearer {token}"})
        if status != 200:
            detail = body.get("detail") if isinstance(body, dict) else ""
            return f"not fetched: the app answered {status} {detail or ''}".strip()
        recording, rights = check(
            body, os.environ.get("VOICE_REFERENCE_FINGERPRINT", ""))
        target.parent.mkdir(parents=True, exist_ok=True)
        rights_path = target.with_suffix(".rights.json")
        tmp = target.with_suffix(".partial")
        tmp.write_bytes(recording)
        rights_path.write_text(json.dumps(rights, indent=2) + "\n", encoding="utf-8")
        tmp.replace(target)
        return f"fetched {target.name} from the app ({len(recording)} bytes)"
    except Exception as exc:  # noqa: BLE001 - never stops the worker
        return f"not fetched: {type(exc).__name__}: {exc}"


def run() -> None:
    said = fetch_if_missing()
    log.info("voice reference: %s", said)
