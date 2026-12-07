"""What the server is doing while a request is slow (§789).

`request_times` says which route was slow and `db.waits_report` says who
waited for the database; neither says what a request that waits for nothing
is *doing*. On 12.5 the playlists took 135 seconds on a server with no lock
waited for, a database answering in 3 ms and four requests in flight - and a
test account's playlists took 0.08 seconds here, so reading the code could
not say either.

So while any request has been in flight longer than `AFTER_SECONDS`, one
thread looks at every other thread twice a second and counts where it is:
the innermost frame (which says whether it is waiting on a socket or
computing) and the FAM functions above it. Health reports the commonest
stacks. A stack names code, never a listener, a question or a value.

It costs nothing while requests are quick: the thread sleeps and reads one
number. It is off with `SLOW_STACKS=0`.
"""
from __future__ import annotations

import collections
import os
import sys
import threading
import time

#: A request this old starts the sampling.
AFTER_SECONDS = 2.0
#: Seconds between looks while one is.
EVERY_SECONDS = 0.5
#: FAM frames kept above the innermost one.
DEPTH = 6
#: Distinct stacks remembered; the rarest go first.
KEPT = 600

_ROOT = os.path.dirname(os.path.abspath(__file__))
_LOCK = threading.Lock()
_STACKS: "collections.Counter[str]" = collections.Counter()
_LOOKS = [0]
_STARTED = [False]
_OLDEST = [lambda: 0.0]


def enabled() -> bool:
    return os.environ.get("SLOW_STACKS", "1") != "0"


def _stack(frame) -> str:
    """`leaf < fam frame < fam frame ...`, innermost first; "" for a thread
    that is in no FAM code (an idle worker, the server's own machinery)."""
    leaf = f"{os.path.basename(frame.f_code.co_filename)}:{frame.f_code.co_name}"
    ours = []
    while frame is not None and len(ours) < DEPTH:
        code = frame.f_code
        name = code.co_filename
        if name.startswith(_ROOT) and "site-packages" not in name and name != __file__:
            ours.append(f"{os.path.basename(name)}:{code.co_name}:{frame.f_lineno}")
        frame = frame.f_back
    if not ours:
        return ""
    if ours[0].rsplit(":", 1)[0] == leaf:
        return " < ".join(ours)
    return f"[{leaf}] < " + " < ".join(ours)


def look() -> int:
    """One look at every other thread; how many were in FAM code."""
    me = threading.get_ident()
    names = {t.ident: t.name for t in threading.enumerate()}
    found = []
    for ident, frame in sys._current_frames().items():  # noqa: SLF001
        if ident == me:
            continue
        stack = _stack(frame)
        if stack:
            kind = "loop" if names.get(ident) == "MainThread" else "thread"
            found.append(f"{kind}: {stack}")
    with _LOCK:
        _LOOKS[0] += 1
        _STACKS.update(found)
        if len(_STACKS) > 2 * KEPT:
            kept = _STACKS.most_common(KEPT)
            _STACKS.clear()
            _STACKS.update(dict(kept))
    return len(found)


def _run() -> None:
    while True:
        try:
            if _OLDEST[0]() >= AFTER_SECONDS:
                look()
                time.sleep(EVERY_SECONDS)
            else:
                time.sleep(1.0)
        except Exception:  # noqa: BLE001 - a profiler never takes the server down
            time.sleep(5.0)


def start(oldest_in_flight) -> None:
    """Begin watching, once. `oldest_in_flight()` is the age in seconds of
    the oldest request being answered (`request_times.oldest`)."""
    if _STARTED[0] or not enabled():
        return
    with _LOCK:
        if _STARTED[0]:
            return
        _STARTED[0] = True
        _OLDEST[0] = oldest_in_flight
    threading.Thread(target=_run, name="slow-stacks", daemon=True).start()


def report(limit: int = 25) -> dict:
    """For `/api/health`: the commonest stacks seen while a request was
    slow, each with the share of looks it was in."""
    with _LOCK:
        looks = _LOOKS[0]
        top = _STACKS.most_common(limit)
    return {"enabled": enabled(), "after_seconds": AFTER_SECONDS,
            "looks": looks, "seconds_watched": round(looks * EVERY_SECONDS, 1),
            "top": [{"share": round(count / looks, 3) if looks else 0.0,
                     "seen": count, "where": where} for where, count in top]}


def reset() -> None:
    with _LOCK:
        _STACKS.clear()
        _LOOKS[0] = 0
