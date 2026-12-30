"""One run of the ad agent, inside one hour and one token ceiling (§1006).

Every part of the ad agent runs inside this (rule:ad-agent). A run is a list
of named steps; what each step came to is saved the moment it is known, so a
run that stops - at a limit, by a deploy, by a crash - is carried on from
where it was and pays for nothing twice.

**It stops at an hour or at the token ceiling, whichever comes first.** Why:
spend stays predictable, and the week's work is split so that no single run
does everything. A step or a call that no longer fits raises `BudgetStop`;
the run saves what it has, says what is unfinished and ends. The next run
carries on with a fresh hour and a fresh ceiling.

**A call is paid for before it is made.** Its worst case - everything sent,
plus every token it may answer with - is taken from the ceiling and saved
first, and corrected to what it really used when the answer arrives. Why: a
ceiling checked afterwards is not a ceiling, and a run killed in the middle
of a call must still have that call on its books.

**A model call is never repeated by itself.** Its answer is saved as it
arrives, and a carried-on run reads the saved one. A run killed between
sending and hearing cannot know what was answered: it waits, says so, and
asks again only when a person says to.

The state is a row, not a file: production has no disk (§339), so a file
would be gone after every deploy.
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import time
from typing import Awaitable, Callable, Optional

import config

log = logging.getLogger("fam.ads")

#: The longest a run may be told to take, whatever AD_RUN_MINUTES says. Why:
#: one hour is the rule (rule:ad-agent), so a setting may only shorten it.
MOST_MINUTES = 60.0

#: What is kept of the hour for saving a call's answer: a call ends this much
#: before the hour does, so its answer is never cut off by the clock.
MARGIN_SECONDS = 5.0

RUNNING, STOPPED, INTERRUPTED, WAITING, FAILED, FINISHED, ABANDONED = (
    "running", "stopped", "interrupted", "waiting", "failed", "finished", "abandoned")
#: What a run that may be carried on looks like.
UNFINISHED = (RUNNING, STOPPED, INTERRUPTED, WAITING, FAILED)

SENT, ANSWERED, GIVEN_UP = "sent", "answered", "given up"


class BudgetStop(Exception):
    """The hour or the ceiling is reached: save, report, end."""


class LostAnswer(Exception):
    """A call left and its answer never arrived. Only a person re-asks."""


class NotOurs(Exception):
    """Another process carries this run now: write nothing more."""


class Budget:
    """One sitting's clock and token count."""

    def __init__(self, seconds: float, tokens: int, *, used_seconds: float = 0.0,
                 used_tokens: int = 0, clock: Callable[[], float] = time.monotonic) -> None:
        self.seconds = max(0.0, float(seconds))
        self.tokens = max(0, int(tokens))
        self.used_tokens = int(used_tokens)
        self._clock = clock
        self._from = clock() - float(used_seconds)

    @property
    def used_seconds(self) -> float:
        return max(0.0, self._clock() - self._from)

    @property
    def seconds_left(self) -> float:
        return max(0.0, self.seconds - self.used_seconds)

    @property
    def tokens_left(self) -> int:
        return max(0, self.tokens - self.used_tokens)

    def check(self) -> None:
        """Raise when the hour is up or the ceiling is spent."""
        if self.seconds_left <= 0:
            raise BudgetStop(f"the run reached its {self.seconds / 60:g} minutes")
        if self.tokens_left <= 0:
            raise BudgetStop(f"the run reached its ceiling of {self.tokens:,} tokens")

    def reserve(self, worst: int) -> None:
        """Take a call's worst case off the ceiling, or refuse the call."""
        self.check()
        if worst > self.tokens_left:
            raise BudgetStop(f"the next model call may take {worst:,} tokens and "
                             f"{self.tokens_left:,} of {self.tokens:,} are left")
        self.used_tokens += int(worst)

    def settle(self, reserved: int, used: Optional[int]) -> None:
        """Correct a reservation to what the call used. `None` - it is not
        known, a call that timed out - leaves the worst case charged."""
        if used is not None:
            self.used_tokens += int(used) - int(reserved)


def limits() -> tuple[float, int]:
    """`(seconds, tokens)` for one sitting, from the settings now."""
    s = config.settings
    minutes = float(s.ad_run_minutes)
    if not 0 < minutes <= MOST_MINUTES:      # NaN included
        minutes = MOST_MINUTES
    return minutes * 60.0, max(0, int(s.ad_run_tokens))


def most_tokens(text: str) -> int:
    """A count `text` should not pass: a third of its letters and spaces (an
    English word is about two), one for every digit and mark, and one for
    every byte of anything else. High on purpose: it is taken off the
    ceiling before a call and corrected by the vendor's own count after it."""
    letters = sum(1 for c in text if c.isascii() and (c.isalpha() or c == " "))
    return letters // 3 + len(text.encode("utf-8", "replace")) - letters + 1


def worst_case(request) -> int:
    """The most one agent request can use: all it sends - the rule books,
    the instructions, the schema, the material - and all it may answer."""
    from agents import models, rulebooks

    lock = rulebooks.check(request.rule_book)
    sent = (models.build_system(lock.text or "", request.instructions)
            + models.build_user_turn(request.material)
            + json.dumps(models.wire_schema(request.schema)))
    return most_tokens(sent) + int(request.max_tokens)


def tokens_used(result) -> Optional[int]:
    """What a call used: 0 when it never left, None when nobody knows."""
    if not getattr(result, "sent", False):
        return 0
    usage = getattr(result, "usage", None) or {}
    return int(sum(int(v or 0) for v in usage.values())) if usage else None


class Run:
    """What a step is given: the budget, and the one way to call a model."""

    def __init__(self, held, run_id: str, token: str, state: dict, budget: Budget) -> None:
        self.held, self.id, self.token = held, run_id, token
        self.state, self.budget = state, budget
        state.setdefault("done", {})
        state.setdefault("calls", {})

    async def save(self, status: str = RUNNING, note: str = "") -> None:
        """Write everything known so far. Raises `NotOurs` when another
        process took the run over, so a slow one never overwrites it."""
        ok = await asyncio.to_thread(
            self.held.save_run, self.id, self.token, status=status, state=self.state,
            seconds=self.budget.used_seconds, tokens=self.budget.used_tokens, note=note)
        if not ok:
            raise NotOurs(self.id)

    def before(self, name: str):
        """What an earlier step came to."""
        return self.state["done"][name]

    async def call(self, key: str, build, ask=None) -> tuple[dict, dict]:
        """One model call, made at most once. `build()` gives `(request,
        kept)` and is asked only when the call is really made; `kept` is
        whatever the answer must be read against, saved beside it. Returns
        `({status, reason, model, value}, kept)`, the saved pair if there is
        one."""
        calls = self.state["calls"]
        held = calls.get(key)
        if held and held["state"] == ANSWERED:
            return held["answer"], held["kept"]
        if held and held["state"] == SENT:
            raise LostAnswer(key)
        if ask is None:
            from agents import models

            ask = models.ask
        self.budget.check()
        if self.budget.seconds_left <= MARGIN_SECONDS:
            raise BudgetStop("too little of the hour is left for a model call")
        request, kept = await build()
        # Never longer than what is left of the hour: the call's own limit
        # must not carry the run past it.
        request = dataclasses.replace(
            request, timeout=max(1.0, min(float(request.timeout),
                                          self.budget.seconds_left - MARGIN_SECONDS)))
        worst = await asyncio.to_thread(worst_case, request)
        self.budget.reserve(worst)
        calls[key] = {"state": SENT, "reserved": worst, "kept": kept}
        await self.save()
        result = await ask(request)
        used = tokens_used(result)
        self.budget.settle(worst, used)
        answer = {"status": result.status, "reason": result.reason,
                  "model": getattr(result, "model", "") or "",
                  "value": result.value.model_dump() if result.ok else None}
        calls[key] = {"state": ANSWERED, "tokens": worst if used is None else used,
                      "cost_usd": result.cost_usd, "kept": kept, "answer": answer}
        await self.save()
        return answer, kept


#: `(name, what it does in words, the step)`.
Step = tuple[str, str, Callable[[Run], Awaitable]]


async def carry(held, run_id: str, token: str, state: dict, steps: list[Step], *,
                used_seconds: float = 0.0, used_tokens: int = 0,
                clock: Callable[[], float] = time.monotonic) -> str:
    """Run every step not yet done, inside the budget. Returns the status it
    ended in; everything it knows is saved. Raises only cancellation."""
    seconds, tokens = limits()
    budget = Budget(seconds, tokens, used_seconds=used_seconds,
                    used_tokens=used_tokens, clock=clock)
    run = Run(held, run_id, token, state, budget)

    def unfinished() -> str:
        return "; ".join(words for name, words, _ in steps if name not in run.state["done"])

    async def end(status: str, why: str) -> str:
        left = unfinished()
        await run.save(status, why + (f". Unfinished: {left}" if left else ""))
        return status

    try:
        try:
            for name, _words, step in steps:
                if name in run.state["done"]:
                    continue
                budget.check()
                # A step that hangs is cut off at the hour, whatever it is
                # doing: the limit is the run's, not only a model call's.
                hour = asyncio.timeout(budget.seconds_left)
                try:
                    async with hour:
                        came_to = await step(run)
                except TimeoutError:
                    if hour.expired():
                        raise BudgetStop(
                            f"the run reached its {seconds / 60:g} minutes") from None
                    raise
                run.state["done"][name] = came_to
                await run.save()
            return await end(FINISHED, "")
        except BudgetStop as exc:
            return await end(STOPPED, str(exc))
        except LostAnswer:
            return await end(WAITING, "the run was cut off while the model was answering, "
                                      "so that answer is lost; it is asked again only "
                                      "when you say so")
        except asyncio.CancelledError:
            # A deploy or a restart: say so now, so the run can be carried on
            # at once rather than after it has gone quiet.
            await asyncio.shield(run.save(INTERRUPTED, "the server restarted. Unfinished: "
                                          + unfinished()))
            raise
        except NotOurs:
            raise
        except Exception as exc:  # noqa: BLE001 - recorded, never into nothing
            log.exception("ads: a step failed")
            return await end(FAILED, f"a step failed ({type(exc).__name__}: {exc})"[:300])
    except NotOurs:
        log.warning("ads: run %s is carried by another process now", run_id)
        return ABANDONED
