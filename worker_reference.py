"""The recording a new voice worker clones, kept by the app (PROBLEMS.md §965).

Why
---
A worker refuses to speak without its reference recording and a rights record
on its own disk (`ChatterboxEngine.diagnose`). Those were copied onto every pod
by hand (`scp`, then `runpodctl`), which is the one step that kept a dead pod
dead until the owner was awake. The pod watchdog (`pod_watchdog.py`) can only
replace a pod if the new one can get its voice by itself, so the app keeps one
copy and a worker that has none asks for it at boot
(`voice_worker/reference.py`).

What is kept, and what is not
-----------------------------
One row: the recording, its sha256, its file name, and the **minimal** rights
record - the three answers the worker gates on and nothing that identifies
the speaker. It is the same record `tools/pack_for_pod.py` writes for a pod;
the full record stays on the owner's Mac. Anything else sent is dropped, not
stored. The owner puts it here once, with `tools/upload_reference.py`, from
the machine that holds the full record.

Refused on the way in: a record that does not clear all three answers, a file
that is not a WAV, one larger than `MAX_BYTES`, and - when
`VOICE_REFERENCE_FINGERPRINT` is set - a recording that is not that one (§176),
so the app cannot hand a worker a different voice than the one it enforces.

Both routes are behind `VOICE_REGISTRY_TOKEN`, the secret a worker already
holds to register (§112); without it they do not exist.
"""
from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import Optional

import db as store_db
from paths import data_path

log = logging.getLogger("worker_reference")

#: The three answers `ChatterboxEngine.rights_cleared` requires; the only
#: rights fields stored.
RIGHTS_FIELDS = ("consent", "commercial_use", "synthetic_voice_cleared")
#: A reference recording is seconds of speech; this is far above any real one.
MAX_BYTES = 25 * 1024 * 1024
#: The note stored with the record, so a pod's copy says where it came from.
NOTE = ("Minimal record kept by the app (worker_reference.py). The full record, "
        "which identifies the speaker, stays on the owner's machine.")

_LOCK = threading.Lock()
_PATH: list = [None]


class ReferenceError_(ValueError):
    """A recording or record the app will not keep, said in one sentence."""


@dataclass(frozen=True)
class Reference:
    name: str
    sha256: str
    recording: bytes
    rights: dict
    stored_at: float

    def summary(self) -> dict:
        """What /api/health may say: never the recording, never the record."""
        return {"name": self.name, "sha256": self.sha256,
                "bytes": len(self.recording), "stored_at": self.stored_at}


def _path() -> str:
    if _PATH[0] is None:
        _PATH[0] = data_path("VOICE_BANK_DB", "voice_bank.db")
    return _PATH[0]


def _connect():
    conn = store_db.connect(_path(), timeout=5, isolation_level=None)
    conn.execute("""CREATE TABLE IF NOT EXISTS worker_reference (
                        slot       INTEGER PRIMARY KEY,
                        name       TEXT NOT NULL,
                        sha256     TEXT NOT NULL,
                        recording  BLOB NOT NULL,
                        consent    TEXT NOT NULL,
                        commercial TEXT NOT NULL,
                        synthetic  TEXT NOT NULL,
                        stored_at  REAL NOT NULL)""")
    return conn


def _cleared(value) -> bool:
    return str(value).strip().lower() in ("yes", "true")


def _clean_name(name: str) -> str:
    name = (name or "").strip().rsplit("/", 1)[-1]
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}\.wav", name):
        raise ReferenceError_("the file name must be a plain .wav name, "
                              "such as reference_3.wav")
    return name


def check(name: str, recording: bytes, rights: dict,
          pinned: str = "") -> tuple[str, str, dict]:
    """Refuse anything the worker could not or should not clone.

    Returns the clean name, the sha256 and the minimal record.
    """
    name = _clean_name(name)
    if not isinstance(recording, (bytes, bytearray)) or not recording:
        raise ReferenceError_("no recording was sent")
    if len(recording) > MAX_BYTES:
        raise ReferenceError_(f"the recording is larger than {MAX_BYTES} bytes")
    if recording[:4] != b"RIFF" or recording[8:12] != b"WAVE":
        raise ReferenceError_("the recording is not a WAV file")
    if not isinstance(rights, dict):
        raise ReferenceError_("the rights record must be an object")
    for field in RIGHTS_FIELDS:
        if not _cleared(rights.get(field)):
            raise ReferenceError_(
                f"the rights record does not clear {field!r}; "
                "a cloned voice is somebody's voice, and nothing is kept")
    sha = hashlib.sha256(bytes(recording)).hexdigest()
    pinned = (pinned or "").strip().lower()
    if pinned and sha != pinned:
        raise ReferenceError_(
            f"this recording is not VOICE_REFERENCE_FINGERPRINT "
            f"({pinned[:12]}…); it is {sha[:12]}…")
    minimal = {field: "yes" for field in RIGHTS_FIELDS}
    minimal["reference"] = name
    minimal["note"] = NOTE
    return name, sha, minimal


def store(name: str, recording: bytes, rights: dict, pinned: str = "") -> Reference:
    """Keep the one reference, replacing any earlier one."""
    name, sha, minimal = check(name, recording, rights, pinned)
    now = time.time()
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("DELETE FROM worker_reference WHERE slot = 1")
            conn.execute(
                "INSERT INTO worker_reference (slot, name, sha256, recording, "
                "consent, commercial, synthetic, stored_at) "
                "VALUES (1, ?, ?, ?, 'yes', 'yes', 'yes', ?)",
                (name, sha, bytes(recording), now))
        finally:
            conn.close()
    log.info("worker reference stored: %s (%s…)", name, sha[:12])
    return Reference(name, sha, bytes(recording), minimal, now)


def get() -> Optional[Reference]:
    """The kept reference, or None. Never raises."""
    try:
        with _LOCK:
            conn = _connect()
            try:
                row = conn.execute(
                    "SELECT name, sha256, recording, consent, commercial, "
                    "synthetic, stored_at FROM worker_reference WHERE slot = 1"
                ).fetchone()
            finally:
                conn.close()
    except Exception:  # noqa: BLE001 - a store that cannot be read is "none"
        log.exception("could not read the worker reference")
        return None
    if not row:
        return None
    name, sha, recording, consent, commercial, synthetic, at = row
    recording = bytes(recording)
    if hashlib.sha256(recording).hexdigest() != sha:
        log.error("the kept worker reference does not match its own sha256")
        return None
    if not all(_cleared(v) for v in (consent, commercial, synthetic)):
        return None
    rights = {field: "yes" for field in RIGHTS_FIELDS}
    rights["reference"] = name
    rights["note"] = NOTE
    return Reference(name, sha, recording, rights, float(at))


def summary() -> Optional[dict]:
    ref = get()
    return ref.summary() if ref else None


def _reset_for_tests(path: str | None = None) -> None:
    _PATH[0] = path
