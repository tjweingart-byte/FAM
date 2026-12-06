"""Pictures already read, kept in this process for a few minutes (§782).

`/api/thumb/` read its row from the database, and its bytes from the bucket,
on every request: a page of tiles was a page of round trips and bucket
fetches on the executor the feed is drawn on, for bytes that cannot change
under their address (`?v=` is the picture's version; a stored photo is named
by its own hash). This remembers them, bounded by bytes and by age.

Not a store: nothing here outlives the process, a miss reads exactly what
was read before, and a picture taken down is gone from here within
`KEEP_SECONDS` (every client that drew it holds it for a year already, by
its `Cache-Control`).
"""
from __future__ import annotations

import os
import threading
import time
from collections import OrderedDict
from typing import Callable, Optional

#: How long a picture read once is answered from memory.
KEEP_SECONDS = 600.0
#: A miss - nothing approved under that name - is remembered this long, so a
#: tile asking for a picture that is not there costs one read, not one each.
MISS_SECONDS = 30.0


def max_bytes() -> int:
    """`PICTURE_CACHE_MB` (48): the most this keeps. 0 turns it off."""
    try:
        return max(0, int(float(os.environ.get("PICTURE_CACHE_MB") or 48) * 1024 * 1024))
    except ValueError:
        return 48 * 1024 * 1024


_LOCK = threading.Lock()
_KEPT: "OrderedDict[tuple, tuple[float, Optional[tuple[bytes, str]]]]" = OrderedDict()
_BYTES = [0]
_COUNTS = {"hits": 0, "misses": 0}


def _size(found) -> int:
    return len(found[0]) if found else 0


def get(key: tuple, read: Callable[[], Optional[tuple[bytes, str]]]):
    """`read()`'s answer for `key`, from memory while it is fresh."""
    limit = max_bytes()
    if not limit:
        return read()
    now = time.monotonic()
    with _LOCK:
        hit = _KEPT.get(key)
        if hit is not None:
            life = KEEP_SECONDS if hit[1] else MISS_SECONDS
            if now - hit[0] < life:
                _KEPT.move_to_end(key)
                _COUNTS["hits"] += 1
                return hit[1]
        _COUNTS["misses"] += 1
    found = read()
    if _size(found) > limit // 8:
        return found  # one picture is never most of the room
    with _LOCK:
        old = _KEPT.pop(key, None)
        if old is not None:
            _BYTES[0] -= _size(old[1])
        _KEPT[key] = (now, found)
        _BYTES[0] += _size(found)
        while _KEPT and (_BYTES[0] > limit or len(_KEPT) > 4000):
            _, gone = _KEPT.popitem(last=False)
            _BYTES[0] -= _size(gone[1])
    return found


def forget() -> None:
    """Drop everything kept: a wipe, or a test."""
    with _LOCK:
        _KEPT.clear()
        _BYTES[0] = 0


def report() -> dict:
    with _LOCK:
        return {"pictures": len(_KEPT), "mb": round(_BYTES[0] / 1048576, 1),
                "max_mb": round(max_bytes() / 1048576, 1),
                "keep_seconds": KEEP_SECONDS, **_COUNTS}
