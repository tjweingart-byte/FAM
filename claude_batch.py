"""Claude's Message Batches API, for writing nobody is waiting on (§179).

The Batches API bills every token at half price, cache reads and writes
included, in exchange for answering asynchronously - most batches within the
hour, none later than a day. That trade is right for the two surfaces that
write before anybody taps: the Trending edition and the DailyFAM edition. It is
wrong for anything a listener is waiting on, and nothing on a tap's path calls
this module.

**A saving must not subtract availability** (the rule EI keeps). So `run`
never raises and never loses a request: a batch that cannot be created, that
errors, or that has not ended by `wait_seconds` gives back `None` for every
request it did not answer, and the caller writes those the ordinary way. What
that can cost is paid once and said in the log - a batch cancelled at the
deadline may still have finished some requests, and those are billed at the
batch rate even though the caller wrote them again.

One batch per edition, not one per episode: the deadline is a property of the
edition, and ten batches of one would wait ten times in a row.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import time
from typing import Awaitable, Callable, Optional, Union

import metering

log = logging.getLogger("claude_batch")

#: Custom ids the API accepts: 1-64 of letters, digits, `_` and `-`.
_ID_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")

#: How long `run` keeps asking after a cancel, for the requests that finished
#: before it. A cancel is not instant: the batch goes `canceling`, then `ended`.
CANCEL_GRACE_SECONDS = 60.0

Alive = Optional[Callable[[], Union[None, Awaitable[None]]]]


def valid_id(custom_id: str) -> bool:
    return 0 < len(custom_id) <= 64 and set(custom_id) <= _ID_CHARS


async def run(client, requests: dict, *, wait_seconds: float,
              poll_seconds: float = 30.0, alive: Alive = None,
              sleep=asyncio.sleep, clock=time.monotonic) -> dict:
    """Send `requests` (custom id -> Messages params) as one batch.

    Returns custom id -> the `Message` it produced, or `None` for every
    request the batch did not answer successfully. Never raises.

    `alive` is called on every poll, so an edition holding a claim while it
    waits keeps it (`STALE_CLAIM_SECONDS`). `sleep` and `clock` are for tests.
    """
    answers: dict = {custom_id: None for custom_id in requests}
    if not requests:
        return answers
    bad = [custom_id for custom_id in requests if not valid_id(custom_id)]
    if bad:
        log.error("claude batch: not sent - invalid custom id(s) %s", bad[:3])
        return answers
    try:
        batch = await client.messages.batches.create(requests=[
            {"custom_id": custom_id, "params": params}
            for custom_id, params in requests.items()])
    except Exception as exc:  # noqa: BLE001 - the caller writes them live
        log.warning("claude batch: could not create a batch of %d (%s: %s); "
                    "they will be written live", len(requests),
                    type(exc).__name__, exc)
        return answers

    batch_id = getattr(batch, "id", "")
    log.info("claude batch %s: %d request(s) sent", batch_id, len(requests))
    deadline = clock() + max(0.0, float(wait_seconds))
    status = getattr(batch, "processing_status", "")
    cancelled = False
    while status != "ended":
        if clock() >= deadline and not cancelled:
            cancelled = True
            log.warning("claude batch %s: not ended after %.0fs; cancelling, "
                        "and whatever it has not answered is written live",
                        batch_id, wait_seconds)
            try:
                await client.messages.batches.cancel(batch_id)
            except Exception as exc:  # noqa: BLE001
                log.warning("claude batch %s: cancel failed (%s)", batch_id, exc)
                return answers
            deadline = clock() + CANCEL_GRACE_SECONDS
        elif cancelled and clock() >= deadline:
            log.warning("claude batch %s: still not ended after cancelling; "
                        "giving up on its answers", batch_id)
            return answers
        await _call(alive)
        await sleep(max(1.0, float(poll_seconds)))
        try:
            batch = await client.messages.batches.retrieve(batch_id)
            status = getattr(batch, "processing_status", "")
        except Exception as exc:  # noqa: BLE001 - a failed poll is not an answer
            log.warning("claude batch %s: poll failed (%s: %s)", batch_id,
                        type(exc).__name__, exc)

    try:
        results = await client.messages.batches.results(batch_id)
        async for entry in results:
            custom_id = getattr(entry, "custom_id", "")
            result = getattr(entry, "result", None)
            if custom_id not in answers or result is None:
                continue
            kind = getattr(result, "type", "")
            if kind == "succeeded":
                answers[custom_id] = getattr(result, "message", None)
            else:
                log.warning("claude batch %s: %s %s", batch_id, custom_id,
                            _why(result))
    except Exception as exc:  # noqa: BLE001
        log.warning("claude batch %s: could not read results (%s: %s)",
                    batch_id, type(exc).__name__, exc)
    answered = sum(1 for message in answers.values() if message is not None)
    log.info("claude batch %s: %d of %d answered", batch_id, answered,
             len(requests))
    return answers


# ------------------------------------------------------------------ two steps (§502)
#
# For a caller that cannot wait for its batch in one call - Nando's answer
# key sends at night and collects later, so nothing holds the agents' loop
# and a restart loses nothing. The caller counts each answer's spend when
# it reads it (`agents.models.collect_batch`, batched=True).

async def send(client, requests: dict) -> str:
    """Create one batch of `requests` (custom id -> Messages params) and
    return its id. Raises what the SDK raises: the caller decides what an
    unsent batch means."""
    batch = await client.messages.batches.create(requests=[
        {"custom_id": custom_id, "params": params}
        for custom_id, params in requests.items()])
    batch_id = str(getattr(batch, "id", "") or "")
    log.info("claude batch %s: %d request(s) sent", batch_id, len(requests))
    return batch_id


async def results_if_ended(client, batch_id: str) -> Optional[dict]:
    """custom id -> the batch's result entry for each request, or None
    while the batch has not ended. Raises what the SDK raises."""
    api = client.messages.batches
    batch = await api.retrieve(batch_id)
    if getattr(batch, "processing_status", "") != "ended":
        return None
    out: dict = {}
    async for entry in await api.results(batch_id):
        out[getattr(entry, "custom_id", "")] = getattr(entry, "result", None)
    return out


def _why(result) -> str:
    kind = getattr(result, "type", "") or "unknown"
    error = getattr(result, "error", None)
    inner = getattr(error, "error", error)
    detail = getattr(inner, "message", "") or getattr(inner, "type", "")
    return f"{kind}: {detail}" if detail else kind


async def _call(alive: Alive) -> None:
    if alive is None:
        return
    try:
        outcome = alive()
        if asyncio.iscoroutine(outcome):
            await outcome
    except Exception as exc:  # noqa: BLE001 - a heartbeat never stops a batch
        log.warning("claude batch: heartbeat failed (%s)", exc)


# ------------------------------------------------------------------ the briefs (§1038)
#: A batch goes out once no new request has come for this long, or this long
#: after the first one waiting, whichever is sooner: an edition's briefs all
#: start together, so the first is what usually sends it.
LANE_SETTLE_SECONDS = 3.0
LANE_GATHER_SECONDS = 30.0


class Lane:
    """One edition's brief calls, gathered into batches at half price.

    A brief is four calls in up to two rounds, made deep inside each
    episode's preparation, so nothing can hand over a finished list as the
    writers' batch does. Each call asks the lane instead (`ask`), and the lane
    sends whatever has gathered.

    * **The wait is capped once, for the whole edition**: `wait_seconds` from
      the first request gathered, cancelling included. Whatever is not
      answered by then is asked live, so an edition is never more than that
      later than it was.
    * **The first call of each kind goes live**, and the rest wait for it: it
      puts the instructions in Claude's prompt cache. A batch that reads them
      cold pays for them at up to twenty times the cached price, which is
      most of what half price saves. A kind is the model, the instructions
      and the answer's shape, because the cache is kept per shape.
    * `away()` gives the edition's own slot back while a brief is out, so all
      of an edition's briefs are in one batch and everything else it does is
      still done as many at a time as before.

    Never raises for the batch; `ask` raises only what the live call raises.
    """

    def __init__(self, client, *, wait_seconds: float, poll_seconds: float = 30.0,
                 alive: Alive = None, gate=None, live_at_once: int = 4,
                 clock=time.monotonic):
        self._client, self._alive, self._gate = client, alive, gate
        self._wait, self._poll = float(wait_seconds), float(poll_seconds)
        self._live_gate = asyncio.Semaphore(max(1, int(live_at_once)))
        self._clock = clock
        self._deadline = None
        self._primed: dict = {}
        self._waiting: list = []
        self._first_waiting = 0.0
        self._timer = None
        self._tasks: set = set()
        self._closed = False
        self._counts = {"batches": 0, "sent": 0, "answered": 0, "live": 0,
                        "read_cached": 0}

    @contextlib.asynccontextmanager
    async def away(self):
        """The edition's slot given back for as long as a brief is out."""
        if self._gate is None:
            yield
            return
        self._gate.release()
        try:
            yield
        finally:
            await self._gate.acquire()

    async def ask(self, params: dict, live) -> tuple:
        """`(response, batched)`: from a batch, or `await live()`."""
        kind = _kind(params)
        primed = self._primed.get(kind)
        if primed is None:
            primed = self._primed[kind] = asyncio.Event()
            try:
                return await self._live(live), False
            finally:
                primed.set()
        await primed.wait()
        message = await self._gathered(params)
        if message is None:
            return await self._live(live), False
        return message, True

    async def _live(self, live):
        async with self._live_gate:
            self._counts["live"] += 1
            return await live()

    async def _gathered(self, params: dict):
        now = self._clock()
        if self._deadline is None:
            self._deadline = now + self._wait
        if self._closed or self._left() <= 0:
            return None
        answer = asyncio.get_running_loop().create_future()
        if not self._waiting:
            self._first_waiting = now
        self._waiting.append((params, answer))
        if self._timer is not None:
            self._timer.cancel()
        settle = min(LANE_SETTLE_SECONDS,
                     max(0.0, self._first_waiting + LANE_GATHER_SECONDS - now))
        self._timer = asyncio.get_running_loop().call_later(settle, self._send_off)
        return await answer

    def _left(self) -> float:
        """How long a batch sent now may run before it is cancelled: what is
        left of the cap, less what cancelling and the last poll can take."""
        return (self._deadline - self._clock()
                - CANCEL_GRACE_SECONDS - 2 * max(1.0, self._poll))

    def _send_off(self) -> None:
        self._timer = None
        waiting, self._waiting = self._waiting, []
        if waiting:
            task = asyncio.ensure_future(self._send(waiting))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _send(self, waiting: list) -> None:
        answers: dict = {}
        try:
            # Nobody is waiting for these any more (a brief that failed, an
            # edition stopped): not bought.
            asked = {f"b{i}": entry for i, entry in enumerate(waiting)
                     if not entry[1].done()}
            if asked and self._left() > 0:
                self._counts["batches"] += 1
                self._counts["sent"] += len(asked)
                # `run` keeps to its own wait; the outer one is for a request
                # to the service that hangs.
                answers = await asyncio.wait_for(run(
                    self._client, {cid: params for cid, (params, _) in asked.items()},
                    wait_seconds=self._left(), poll_seconds=self._poll,
                    alive=self._alive), max(1.0, self._deadline - self._clock()))
        except asyncio.TimeoutError:
            log.warning("claude batch: no answer inside the edition's wait; "
                        "%d brief call(s) asked live", len(waiting))
        except Exception:  # noqa: BLE001 - a saving never costs a brief
            log.exception("claude batch: the briefs' batch failed; asked live")
        finally:
            for i, (params, answer) in enumerate(waiting):
                message = answers.get(f"b{i}")
                if message is not None:
                    self._counts["answered"] += 1
                    usage = getattr(message, "usage", None)
                    if int(getattr(usage, "cache_read_input_tokens", 0) or 0) > 0:
                        self._counts["read_cached"] += 1
                    if answer.done():
                        # Billed though its brief was given up on meanwhile.
                        metering.fold_call(None, str(params.get("model", "")),
                                           usage, True)
                if not answer.done():
                    answer.set_result(message)

    def close(self) -> None:
        """The edition is over or stopped: whatever still waits goes live."""
        self._closed = True
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        for task in list(self._tasks):
            task.cancel()
        waiting, self._waiting = self._waiting, []
        for _params, answer in waiting:
            if not answer.done():
                answer.set_result(None)

    def report(self) -> dict:
        """For the edition's record: `read_cached` of `answered` is whether
        half price was half price."""
        return dict(self._counts)


def _kind(params: dict) -> str:
    said = json.dumps([params.get("model"), params.get("system"),
                       params.get("output_config")], sort_keys=True, default=str)
    return hashlib.sha256(said.encode()).hexdigest()


def brief_lane(client, *, alive: Alive = None, gate=None, live_at_once: int = 4):
    """A `Lane` for an edition's briefs, or None where they are asked live:
    `EDITION_BATCH_BRIEFS=0`, `EDITION_BATCH=0`, or a hand-set ceiling on a
    brief written ahead, which a batch could not keep to."""
    from config import settings

    if not (settings.edition_batch and settings.edition_batch_briefs
            and client is not None) or settings.ei_ahead_timeout_seconds > 0:
        return None
    return Lane(client, wait_seconds=settings.edition_brief_wait_seconds,
                poll_seconds=settings.edition_batch_poll_seconds, alive=alive,
                gate=gate, live_at_once=live_at_once)
