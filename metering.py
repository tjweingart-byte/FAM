"""What each listener costs, recorded at the moment it is spent.

CLAUDE.md's §72 note ends "per-listener metering still does not exist", and the
reason it has to is structural: **the provider only ever sees one account.**
Anthropic bills this organisation, the search vendors bill their keys, the GPU bills by the
hour. None of them can say which listener produced which request, so if that
question is not answered here it cannot be answered anywhere - and every
question about pricing, per-user limits and abuse is that question wearing a
different hat.

## What is recorded

One row per episode, written where the listener id is known (`app.py`, from
`_listener(request)` - never from a parameter, per the settled constraint), and
appended, never updated. A row carries what was actually consumed:

    tokens in / out / cached      what Claude billed
    web searches and their cost   what retrieval billed
    audio seconds                 what the GPU did
    cache hit                     whether a script was written at all

and the **cost computed at write time**. Denormalised deliberately: prices
change, and a row that recomputed itself against today's price list would
quietly restate what last quarter cost.

## The three costs, which behave differently

This is the part that matters for pricing, and the part a single "cost per
user" number hides:

* **Claude tokens and web searches are marginal.** Nobody listens, nobody is
  billed. These scale with use, per listener, and are what a price per listener
  has to cover.
* **The GPU is fixed.** Chatterbox runs in-process on a card that costs the
  same whether it is synthesising or idle. Its *marginal* cost per episode is
  small - Chatterbox runs at ~4.6x realtime (§75), so a three-minute episode
  is about 40 seconds of GPU, half a cent on serverless flex - and on an
  always-on card its *real* cost is a monthly floor that exists before the
  first listener arrives.
* **The script cache is a discount that grows with listeners.** Two people who
  ask the same thing pay for one script. Reporting only what was spent would
  make the cache invisible, so `report` estimates what the hits avoided.

So `report` gives marginal cost, the fixed floor, and the two combined at an
assumed listener count - and never rolls the fixed floor silently into a
per-user average, because doing so makes the cheapest possible product look
expensive at ten users and free at ten thousand.

## Honest about what is estimated

Every number here is one of three things, and the report says which:

* **billed** - from the provider's own usage figures (Claude's `usage`, each
  search vendor's published per-search rate).
* **priced** - billed quantities times a published rate in `PRICES`.
* **assumed** - the GPU allocation and the cache saving, which rest on
  configuration (`GPU_USD_PER_HOUR`, `SYNTHESIS_REALTIME_FACTOR`) rather than
  on an invoice.

A model with no entry in `PRICES` is counted as **unpriced** and named in the
report rather than costed at zero. A silent $0 is the same failure shape this
project keeps paying for: a number that looks like an answer.
"""
from __future__ import annotations

import contextlib
import contextvars
import logging
import os
import sqlite3

import db as store_db
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Iterable, Optional

import entitlements
from paths import data_path
from config import as_minutes

log = logging.getLogger("metering")

#: USD per million tokens, input and output, as published. Checked against the
#: rate card on 2026-10-08 (§227). A model missing from here is not costed at zero -
#: `record` marks the row unpriced and `report` says how many there were.
#: Claude models are keyed by their bare id; another vendor's, when an agent
#: adapter for it is built, as `vendor:model-id` (`agents.models.ModelSpec`) -
#: an agent whose model has no row here is not called at all (§347).
PRICES: dict[str, tuple[float, float]] = {
    "claude-fable-5-1": (10.00, 50.00),
    "claude-fable-5": (10.00, 50.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-opus-5": (5.00, 25.00),
    "claude-opus-4-8": (5.00, 25.00),
    "claude-opus-4-7": (5.00, 25.00),
    "claude-opus-4-6": (5.00, 25.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-sonnet-5": (2.00, 10.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    # The rate for a prompt of 100K tokens or fewer, which every FAM call is;
    # above that Haiku 5.5 bills $0.50 / $2.50 (§227). The photo check's are
    # a few hundred (§225).
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-haiku-4-5": (1.00, 5.00),
}

#: Cached input is billed at a fraction of the input rate; writing to the cache
#: costs a premium over it. Published multipliers, not measured here.
CACHE_READ_MULTIPLIER = 0.1
#: Models whose cache reads are not a tenth of their input rate, in USD per
#: million tokens as published (§227).
CACHE_READ_PER_MTOK: dict[str, float] = {
    "claude-fable-5-1": 0.25,
    "claude-opus-5-5": 0.20,
}
CACHE_WRITE_MULTIPLIER = 1.25
#: A write under the one-hour TTL (`PROMPT_CACHE_TTL=1h`, §179) costs twice
#: the input rate rather than 1.25x.
CACHE_WRITE_1H_MULTIPLIER = 2.0


def cache_write_multiplier() -> float:
    """What a cache write costs here, by the TTL the writer asks for.

    Only the writer marks anything cacheable, so the TTL in force is the one
    every write in the ledger was made under.
    """
    try:
        from config import settings

        if str(getattr(settings, "prompt_cache_ttl", "") or "").strip() == "1h":
            return CACHE_WRITE_1H_MULTIPLIER
    except Exception:  # noqa: BLE001 - pricing never fails on a setting
        pass
    return CACHE_WRITE_MULTIPLIER

#: What the Message Batches API takes off every token of a batched call,
#: cache reads and writes included (§179). Published, not measured here.
BATCH_DISCOUNT = 0.5

#: What a synthesis GPU costs per hour: RunPod's serverless rate for the
#: 16 GB cards production has run on since §651 (RTX A4500 / RTX 4000 Ada,
#: $0.58/h), confirmed by the bill - $13.75-14.00 a day for one always-on
#: worker, 24 x 0.58 = $13.92 (§784). It was 0.69, the 24 GB card's flex rate
#: (§207), and 0.60 before that. Per episode it is only ever an *allocation* -
#: see the module docstring on why this is not a price; `fixed_costs` is
#: what the always-on worker bills.
GPU_USD_PER_HOUR = float(os.environ.get("GPU_USD_PER_HOUR", "0.58"))

#: How much faster than realtime Chatterbox synthesises on the card it runs
#: on. **2.75 is an estimate, not a measurement**: 4.6x was measured on an
#: RTX 4090 (PROBLEMS.md §75), and the 16 GB cards production moved to in
#: §651 have about 60% of its memory bandwidth, which Chatterbox's
#: autoregressive token stage follows - "roughly 2.5-3x realtime", the middle
#: of which is taken here. It was 330 before §207 - espeak and Piper, the old
#: CPU voices - which under-reported every GPU line about 70x. Measure it on
#: the rented card with `python verify_voice.py` and set it.
SYNTHESIS_REALTIME_FACTOR = float(os.environ.get("SYNTHESIS_REALTIME_FACTOR", "2.75"))

#: Hours per day the card is actually paid for. 24 is the honest default for a
#: service that answers at any hour; scale-to-zero would lower it and add cold
#: starts, which is a product decision rather than a metering one.
GPU_HOURS_PER_DAY = float(os.environ.get("GPU_HOURS_PER_DAY", "24"))

#: Plans a row can be stamped with, and `entitlements.py` is the one place they
#: are defined - what a plan *allows* and what a plan *costs* have to name the
#: same set, and two lists would disagree on the day one of them was extended.
#:
#: The name stays `PLANS` because it is what the report and the column call
#: them. Rows written before tiers existed are stamped "paid";
#: `entitlements.normalise` folds that into "plus" on the way in and on the way
#: out, so an old paying listener is not silently reported as free - which
#: would corrupt exactly the split this column was added for.
PLANS = entitlements.TIERS



def _already_there(exc: BaseException) -> bool:
    """Whether an ADD COLUMN failed only because the column exists: SQLite
    says "duplicate column name", Postgres "already exists"."""
    said = str(exc).lower()
    return "duplicate column" in said or "already exists" in said


@dataclass
class Usage:
    """What one episode consumed. Accumulated during generation, written once.

    Mutable and shared on purpose: a researched episode runs several model
    calls - the brief, the searching call where the model does its own looking,
    and the writing call - and all of them must land in the same total. A
    per-call copy would report research as free.
    """

    model: str = ""
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    #: Every paid web search and what it cost - Parallel and Perplexity.
    #: Stored in `web_searches` / `web_search_cost` / `web_search_usd`.
    web_searches: int = 0
    web_search_cost: float = 0.0
    #: Calls to a live-data provider, and what they cost. A third category
    #: rather than a line in `web_search*`, because they are a different supplier
    #: with a different failure mode and a report that blends them cannot
    #: answer "what would turning on live scores cost". A cache hit is never
    #: counted here - `live_facts._ask` counts at the fetch, not at the ask.
    live_calls: int = 0
    live_cost: float = 0.0
    #: What a hosted voice billed for this episode (§1009). Its own line: with
    #: one, no GPU of ours read it.
    voice_cost: float = 0.0
    audio_seconds: float = 0.0
    cache_hit: bool = False
    #: Dollars the Message Batches API took off this episode's Claude calls
    #: (§179). Worked out per call when it is recorded, at that call's model's
    #: rates, because the tokens above are totals across calls and only some
    #: of them were batched.
    batch_discount: float = 0.0
    #: Each call priced at its own model's rates as it is folded in (§227).
    #: The token fields above are totals across calls, and an episode's calls
    #: need not share a model - the brief runs on Haiku, the writer on Sonnet
    #: - so pricing the totals at `model` (the last call's) would charge the
    #: brief at the writer's rate. `calls_unpriced` counts calls whose model
    #: has no entry in `PRICES`.
    priced_input: float = 0.0
    priced_output: float = 0.0
    priced_cache_read: float = 0.0
    priced_cache_write: float = 0.0
    calls_priced: int = 0
    calls_unpriced: int = 0

    def add_model_call(self, model: str, usage: object,
                       batched: bool = False, *, count: bool = True,
                       source: str = "") -> None:
        """Fold in one Claude response's `usage` block.

        Takes the SDK object rather than numbers so every call site records the
        same four fields; a call site that pulled out only input and output
        would under-report cache traffic without looking wrong.

        `batched` is a call answered through the Message Batches API, billed
        at `BATCH_DISCOUNT` off every token. The tokens are counted as they
        are; the discount is kept beside them in dollars, so a report still
        says how much was read and written and what it actually cost.

        **Every call is also counted in the day's spend** (§481,
        `provider_usage.spend`), by `source`: the ledger below holds a
        listener's episodes and the agents' calls, while editions, prefetch
        and the background calls priced themselves somewhere else or not at
        all, so nothing said what Claude cost in a day. `count=False` only
        where the same answer is folded in twice (an agent's call is folded
        into its own record and into the episode's notes).
        """
        if count:
            count_call(source or current_source(), model, usage, batched)
        self.model = model or self.model
        self.model_calls += 1
        call = Usage(model=model,
                     input_tokens=_int_attr(usage, "input_tokens"),
                     output_tokens=_int_attr(usage, "output_tokens"),
                     cache_read_tokens=_int_attr(usage, "cache_read_input_tokens"),
                     cache_write_tokens=_int_attr(usage, "cache_creation_input_tokens"))
        self.input_tokens += call.input_tokens
        self.output_tokens += call.output_tokens
        self.cache_read_tokens += call.cache_read_tokens
        self.cache_write_tokens += call.cache_write_tokens
        lines = _token_lines(call)
        if lines is None:
            self.calls_unpriced += 1
        else:
            self.calls_priced += 1
            self.priced_input += lines[0]
            self.priced_output += lines[1]
            self.priced_cache_read += lines[2]
            self.priced_cache_write += lines[3]
        if batched:
            self.batch_discount += _claude_list_cost(call) * BATCH_DISCOUNT

    def add_research(self, searches: int, cost: float) -> None:
        self.web_searches += int(searches or 0)
        self.web_search_cost += float(cost or 0.0)
        # The day's spend too (§481): searches are billed per request.
        if searches or cost:
            _count_billed("web searches", searches, cost)

    def add_live_call(self, calls: int, cost: float) -> None:
        """One provider request that actually went out. Never a cache hit."""
        self.live_calls += int(calls or 0)
        self.live_cost += float(cost or 0.0)
        if cost:
            _count_billed("live data", calls, cost)

    def add_voice(self, cost: float) -> None:
        """A hosted voice's bill. The day's spend is counted where it is sent."""
        self.voice_cost += float(cost or 0.0)

    def as_dict(self) -> dict:
        return asdict(self)


#: What is spending, for the day's spend (§481): set by a background job at
#: its entry (`spend_source("edition:trending")`), inherited by every task it
#: starts; unset, a call is a listener's episode.
_SOURCE: contextvars.ContextVar = contextvars.ContextVar("fam_spend_source",
                                                         default="")


#: Appended to an agent's spend source when the call is one of the nightly
#: jobs (`surface="background"`, §840): `cost_watch` takes these out of
#: Claude's day from the spend table itself, never from a second ledger.
NIGHTLY_SOURCE_SUFFIX = ":nightly"


def current_source() -> str:
    return _SOURCE.get() or "episodes"


def attribute_task(name: str) -> None:
    """For a task that is one job for its whole life (an edition's loop, a
    prefetch cycle): every model call it and its children make is `name`'s."""
    _SOURCE.set(str(name or ""))


@contextlib.contextmanager
def spend_source(name: str):
    """Attribute every model call made inside to `name` in the day's spend."""
    token = _SOURCE.set(str(name or ""))
    try:
        yield
    finally:
        _SOURCE.reset(token)


def fold_call(notes, model: str, usage: object, batched: bool = False) -> None:
    """One answer's tokens into `notes.usage` when there are notes, else
    straight into the day's spend (§481, the review): a call made without
    notes - a warm-up, a script streamed on its own - was billed and counted
    nowhere. Never raises."""
    folded = getattr(notes, "usage", None) if notes is not None else None
    if folded is not None:
        folded.add_model_call(model, usage, batched)
    else:
        count_call(current_source(), model, usage, batched)


# The agent layer's moving-alias suffixes, copied: `metering` is on the
# listener's path, which never imports `agents/` (§369). A test pins the copy
# to `agents.models.MOVING`.
MOVING_ALIASES = ("latest",)


def model_refusal(model: str) -> str:
    """Why a background call outside the agent layer must not use `model`,
    or "" when it may (§968). The layer's own test, for the calls that reach
    Claude directly - the category placer, auditor and screen: one exact
    model, never a moving alias (`MOVING_ALIASES`), and one this table
    prices, so its spend is counted at a real rate rather than nothing."""
    model = (model or "").strip()
    if not model:
        return "no model is set"
    if any(model.lower().endswith(m) for m in MOVING_ALIASES):
        return f"{model!r} is a moving alias; set one exact model"
    if model not in PRICES:
        return f"{model!r} has no price in metering.PRICES"
    return ""


def count_call(source: str, model: str, usage: object,
               batched: bool = False) -> None:
    """Count one model answer in the day's spend (§481). Never raises.

    For a call whose answer is not folded into any `Usage` (the story
    composer, the category placer, the thumbnails' scenes and checks, the
    admin page's questions): one line beside the call, so every Claude
    answer reaches the same daily figure. Priced at `PRICES`; a model with no
    rate is counted unpriced, never at $0."""
    try:
        import provider_usage

        call = Usage(model=model,
                     input_tokens=_int_attr(usage, "input_tokens"),
                     output_tokens=_int_attr(usage, "output_tokens"),
                     cache_read_tokens=_int_attr(usage, "cache_read_input_tokens"),
                     cache_write_tokens=_int_attr(usage, "cache_creation_input_tokens"))
        usd = None
        if _token_lines(call) is not None:
            usd = _claude_list_cost(call)
            if batched:
                usd -= usd * BATCH_DISCOUNT
        provider_usage.spend(
            source, model, input_tokens=call.input_tokens,
            output_tokens=call.output_tokens,
            cache_read_tokens=call.cache_read_tokens,
            cache_write_tokens=call.cache_write_tokens, usd=usd)
    except Exception as exc:  # noqa: BLE001 - counting never costs a call
        log.warning("could not count a %s call's spend: %s", model, exc)


def _count_billed(what: str, calls: int, cost: float) -> None:
    """A search or live call's billed dollars in the day's spend (§481)."""
    try:
        import provider_usage

        provider_usage.spend(current_source(), what, calls=int(calls or 0),
                             usd=float(cost or 0.0))
    except Exception as exc:  # noqa: BLE001 - counting never costs a call
        log.warning("could not count %s spend: %s", what, exc)


def _int_attr(obj: object, name: str) -> int:
    """One usage field, from an SDK object or a plain dict, defaulting to 0.

    `usage` fields are None rather than absent when a feature was not used, so
    `getattr(..., 0)` alone is not enough.
    """
    if isinstance(obj, dict):
        value = obj.get(name)
    else:
        value = getattr(obj, name, None)
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


@dataclass
class Cost:
    """One episode's cost, split so a total can be explained rather than
    asserted. Dollars, already multiplied out."""

    claude_input: float = 0.0
    claude_output: float = 0.0
    cache_read: float = 0.0
    cache_write: float = 0.0
    web_search: float = 0.0
    live: float = 0.0
    gpu_marginal: float = 0.0
    voice: float = 0.0
    #: Taken off the Claude lines above by the Message Batches API (§179). A
    #: positive number, subtracted in `total` and `claude`.
    batch_discount: float = 0.0
    priced: bool = True

    @property
    def claude(self) -> float:
        """What Claude actually billed: the four token lines, less batching."""
        return (self.claude_input + self.claude_output + self.cache_read
                + self.cache_write - self.batch_discount)

    @property
    def total(self) -> float:
        return round(self.claude + self.web_search + self.live + self.gpu_marginal
                     + self.voice, 6)

    def as_dict(self) -> dict:
        out = {k: round(v, 6) for k, v in asdict(self).items() if k != "priced"}
        out["priced"] = self.priced
        out["total"] = self.total
        return out


def price_of(usage: Usage) -> Cost:
    """What that usage cost, at today's published rates.

    A model with no price yields a Cost with `priced=False` and zeroes for the
    Claude half - the search and GPU parts are still real and still counted. The
    caller stores the flag so the report can say "N episodes on an unpriced
    model" rather than quietly averaging them in at nothing.
    """
    cost = Cost()
    if usage.calls_priced or usage.calls_unpriced:
        # Folded in call by call, each at its own model's rates (§227).
        cost.priced = not usage.calls_unpriced
        cost.claude_input = usage.priced_input
        cost.claude_output = usage.priced_output
        cost.cache_read = usage.priced_cache_read
        cost.cache_write = usage.priced_cache_write
        cost.batch_discount = float(usage.batch_discount or 0.0)
    else:
        lines = _token_lines(usage)
        if lines is None:
            cost.priced = not (usage.model_calls or usage.input_tokens
                               or usage.output_tokens)
        else:
            (cost.claude_input, cost.claude_output, cost.cache_read,
             cost.cache_write) = lines
            cost.batch_discount = float(usage.batch_discount or 0.0)
    cost.web_search = float(usage.web_search_cost or 0.0)
    # Billed, like the searches: the provider's own figure, recorded when it was spent.
    cost.live = float(usage.live_cost or 0.0)
    cost.voice = float(usage.voice_cost or 0.0)
    # A hosted voice made this audio, not our card (§1009).
    cost.gpu_marginal = 0.0 if cost.voice else gpu_cost(usage.audio_seconds)
    return cost


def _token_lines(usage: Usage) -> Optional[tuple[float, float, float, float]]:
    """Input, output, cache-read and cache-write dollars for `usage`'s tokens
    at `usage.model`'s list price; None for a model with no price."""
    rate = PRICES.get(usage.model)
    if rate is None:
        return None
    per_in, per_out = rate
    per_read = CACHE_READ_PER_MTOK.get(usage.model, per_in * CACHE_READ_MULTIPLIER)
    return (usage.input_tokens / 1_000_000 * per_in,
            usage.output_tokens / 1_000_000 * per_out,
            usage.cache_read_tokens / 1_000_000 * per_read,
            usage.cache_write_tokens / 1_000_000 * per_in * cache_write_multiplier())


def _claude_list_cost(usage: Usage) -> float:
    """One call's Claude cost at list price; 0 for a model with no price."""
    return sum(_token_lines(usage) or ())


def gpu_cost(audio_seconds: float) -> float:
    """The card time one episode's audio actually occupied.

    An allocation, not a bill. It answers "if the GPU were rented by the
    second, what would this episode owe" - useful for comparing against a
    hosted per-second voice, and useless as a forecast of the invoice, which is
    `fixed_costs()`.
    """
    if not audio_seconds or SYNTHESIS_REALTIME_FACTOR <= 0:
        return 0.0
    gpu_seconds = float(audio_seconds) / SYNTHESIS_REALTIME_FACTOR
    return gpu_seconds / 3600.0 * GPU_USD_PER_HOUR


def fixed_costs(days: float) -> dict:
    """What the machine costs over a window whether or not anybody listens.

    Reported beside the marginal total and never folded into it. A per-listener
    average that includes this says more about how many listeners there are
    than about what a listener costs.
    """
    hours = max(0.0, days) * GPU_HOURS_PER_DAY
    return {
        "gpu_usd": round(hours * GPU_USD_PER_HOUR, 4),
        "gpu_hours": round(hours, 2),
        "usd_per_hour": GPU_USD_PER_HOUR,
        "hours_per_day": GPU_HOURS_PER_DAY,
        "basis": "assumed - configuration, not an invoice "
                 "(GPU_USD_PER_HOUR, GPU_HOURS_PER_DAY)",
    }


class MeterStore:
    """The ledger. Append-only, one row per episode.

    Append-only is not a style preference. A usage row is evidence for a bill
    and for a report about somebody's behaviour, and a table that can be
    updated in place is a table where the answer to "what did this cost in
    March" depends on when you ask.
    """

    def __init__(self, path: str | None = None) -> None:
        self.path = data_path("METERING_DB", "metering.db", path)
        self._local = threading.local()
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS usage (
                       id                INTEGER PRIMARY KEY AUTOINCREMENT,
                       at                REAL NOT NULL,
                       user_id           TEXT NOT NULL,
                       plan              TEXT NOT NULL DEFAULT 'free',
                       surface           TEXT NOT NULL DEFAULT '',
                       model             TEXT NOT NULL DEFAULT '',
                       minutes           INTEGER NOT NULL DEFAULT 0,
                       model_calls       INTEGER NOT NULL DEFAULT 0,
                       input_tokens      INTEGER NOT NULL DEFAULT 0,
                       output_tokens     INTEGER NOT NULL DEFAULT 0,
                       cache_read_tokens INTEGER NOT NULL DEFAULT 0,
                       cache_write_tokens INTEGER NOT NULL DEFAULT 0,
                       web_searches      INTEGER NOT NULL DEFAULT 0,
                       web_search_cost   REAL NOT NULL DEFAULT 0,
                       live_calls        INTEGER NOT NULL DEFAULT 0,
                       live_cost         REAL NOT NULL DEFAULT 0,
                       audio_seconds     REAL NOT NULL DEFAULT 0,
                       cache_hit         INTEGER NOT NULL DEFAULT 0,
                       cost_usd          REAL NOT NULL DEFAULT 0,
                       claude_usd        REAL NOT NULL DEFAULT 0,
                       web_search_usd    REAL NOT NULL DEFAULT 0,
                       gpu_usd           REAL NOT NULL DEFAULT 0,
                       priced            INTEGER NOT NULL DEFAULT 1
                   )"""
            )
            # A deployment that already has rows gets the new columns added
            # rather than a schema it does not match. Same shape as the
            # migrations in `cache.py`: named, guarded, and additive only, so
            # an older row simply reads zero live calls - which is true.
            existing = {row["name"] for row in
                        conn.execute("PRAGMA table_info(usage)")}
            # The search columns were named for a vendor FAM no longer uses
            # (§279): renamed in place, so every stored row keeps its spend.
            for old, new in (("exa_searches", "web_searches"),
                             ("exa_cost", "web_search_cost"),
                             ("exa_usd", "web_search_usd")):
                if old in existing and new not in existing:
                    conn.execute(f"ALTER TABLE usage RENAME COLUMN {old} TO {new}")
                    existing = (existing - {old}) | {new}
            for column, ddl in (
                ("live_calls",
                 "ALTER TABLE usage ADD COLUMN live_calls INTEGER NOT NULL DEFAULT 0"),
                ("live_cost",
                 "ALTER TABLE usage ADD COLUMN live_cost REAL NOT NULL DEFAULT 0"),
                ("live_usd",
                 "ALTER TABLE usage ADD COLUMN live_usd REAL NOT NULL DEFAULT 0"),
                ("voice_usd",
                 "ALTER TABLE usage ADD COLUMN voice_usd REAL NOT NULL DEFAULT 0"),
            ):
                if column not in existing:
                    try:
                        conn.execute(ddl)
                    except Exception as exc:  # noqa: BLE001
                        # Another process opening the same file added it
                        # between our PRAGMA and this ALTER (§817: two
                        # test workers importing `app` at once failed
                        # Main's CI). The column is there; that is the goal.
                        if not _already_there(exc):
                            raise
            conn.execute("CREATE INDEX IF NOT EXISTS usage_at ON usage(at)")
            conn.execute("CREATE INDEX IF NOT EXISTS usage_user ON usage(user_id, at)")
            # **Every agent call** (§347), one row each, append-only like the
            # episodes beside it: which agent, which model it asked and which
            # answered, the rule-book version and the prompt's fingerprint it
            # ran under, and what it cost. No listener id and none of the
            # material - an agent keeps nothing about who a listener is
            # (every-agent.md). `cost_usd` is NULL when nothing was sent
            # (a held, refused or switched-off call), never 0 ([metering]).
            conn.execute(
                """CREATE TABLE IF NOT EXISTS agent_calls (
                       id                 INTEGER PRIMARY KEY AUTOINCREMENT,
                       at                 REAL NOT NULL,
                       agent              TEXT NOT NULL,
                       task               TEXT NOT NULL DEFAULT '',
                       surface            TEXT NOT NULL DEFAULT '',
                       status             TEXT NOT NULL,
                       vendor             TEXT NOT NULL DEFAULT '',
                       model              TEXT NOT NULL DEFAULT '',
                       served_model       TEXT NOT NULL DEFAULT '',
                       rulebook_version   TEXT NOT NULL DEFAULT '',
                       rulebook_sha       TEXT NOT NULL DEFAULT '',
                       prompt_fingerprint TEXT NOT NULL DEFAULT '',
                       input_tokens       INTEGER NOT NULL DEFAULT 0,
                       output_tokens      INTEGER NOT NULL DEFAULT 0,
                       cache_read_tokens  INTEGER NOT NULL DEFAULT 0,
                       cache_write_tokens INTEGER NOT NULL DEFAULT 0,
                       cost_usd           REAL,
                       priced             INTEGER NOT NULL DEFAULT 1,
                       seconds            REAL NOT NULL DEFAULT 0,
                       reason             TEXT NOT NULL DEFAULT '',
                       sent               INTEGER NOT NULL DEFAULT 0
                   )""")
            # `sent` (§353): whether the request left the machine. A call
            # that timed out or failed after sending has no known cost but
            # was sent (and may be billed), which a NULL cost alone could
            # not say.
            if "sent" not in {row["name"] for row in
                              conn.execute("PRAGMA table_info(agent_calls)")}:
                conn.execute("ALTER TABLE agent_calls ADD COLUMN sent INTEGER NOT NULL DEFAULT 0")
            conn.execute("CREATE INDEX IF NOT EXISTS agent_calls_agent "
                         "ON agent_calls(agent, at)")

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = store_db.connect(self.path, timeout=5.0, isolation_level=None)
            conn.row_factory = sqlite3.Row
            # WAL so a reader running a report does not block the writer
            # recording an episode. The report is the long query here, and it
            # is exactly the one that must not stall a listener.
            store_db.use_wal(conn)
            self._local.conn = conn
        return conn

    def record(self, user_id: str, usage: Usage, *, plan: str = "free",
               surface: str = "", minutes: int = 0, at: float = 0.0) -> int:
        """Append one episode. Returns the row id.

        Never raises into the request path: the caller records after the
        listener already has their audio, and a metering failure must not
        become a failed episode. It logs and returns 0 instead.
        """
        cost = price_of(usage)
        claude_usd = cost.claude
        row = (
            at or time.time(), user_id or "", entitlements.normalise(plan),
            surface, usage.model, as_minutes(minutes), usage.model_calls,
            usage.input_tokens, usage.output_tokens, usage.cache_read_tokens,
            usage.cache_write_tokens, usage.web_searches,
            round(usage.web_search_cost, 6),
            usage.live_calls, round(usage.live_cost, 6),
            round(usage.audio_seconds, 3), 1 if usage.cache_hit else 0,
            cost.total, round(claude_usd, 6), round(cost.web_search, 6),
            round(cost.live, 6), round(cost.gpu_marginal, 8),
            1 if cost.priced else 0, round(cost.voice, 6),
        )
        try:
            with self._conn() as conn:
                cur = conn.execute(
                    """INSERT INTO usage (at, user_id, plan, surface, model, minutes,
                           model_calls, input_tokens, output_tokens, cache_read_tokens,
                           cache_write_tokens, web_searches, web_search_cost,
                           live_calls, live_cost, audio_seconds,
                           cache_hit, cost_usd, claude_usd, web_search_usd, live_usd,
                           gpu_usd, priced, voice_usd)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", row)
        except sqlite3.Error:
            # Loud, because an unrecorded episode is an unbillable one and a
            # gap in the ledger is invisible by construction - but not fatal,
            # because the listener already has their audio and failing the
            # request now would trade a billing gap for a broken episode.
            log.exception("could not record usage for %r; this episode is unbilled",
                          user_id)
            return 0
        return int(cur.lastrowid or 0)

    def rows(self, since: float = 0.0, until: float = 0.0) -> list[sqlite3.Row]:
        sql = "SELECT * FROM usage WHERE at >= ?"
        args: list = [since]
        if until:
            sql += " AND at < ?"
            args.append(until)
        return list(self._conn().execute(sql + " ORDER BY at", args))

    def count(self) -> int:
        return int(self._conn().execute("SELECT COUNT(*) FROM usage").fetchone()[0])

    def record_agent_call(self, *, agent: str, task: str = "", surface: str = "",
                          status: str, vendor: str = "", model: str = "",
                          served_model: str = "", rulebook_version: str = "",
                          rulebook_sha: str = "", prompt_fingerprint: str = "",
                          usage: Optional[dict] = None,
                          cost_usd: Optional[float] = None, priced: bool = True,
                          seconds: float = 0.0, reason: str = "",
                          at: float = 0.0, sent: Optional[bool] = None) -> int:
        """Append one agent call (`agents.models.ask`). Never raises.
        `sent` defaults to "it has a cost": the caller says so for a call
        that left but came back with none (a timeout, a failure)."""
        usage = usage or {}
        if sent is None:
            sent = cost_usd is not None
        try:
            with self._conn() as conn:
                cur = conn.execute(
                    """INSERT INTO agent_calls (at, agent, task, surface, status,
                           vendor, model, served_model, rulebook_version,
                           rulebook_sha, prompt_fingerprint, input_tokens,
                           output_tokens, cache_read_tokens, cache_write_tokens,
                           cost_usd, priced, seconds, reason, sent)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (at or time.time(), agent[:40], task[:60], surface[:20],
                     status[:20], vendor[:20], model[:80], served_model[:80],
                     str(rulebook_version)[:40], rulebook_sha[:64],
                     prompt_fingerprint[:32], int(usage.get("input_tokens") or 0),
                     int(usage.get("output_tokens") or 0),
                     int(usage.get("cache_read_tokens") or 0),
                     int(usage.get("cache_write_tokens") or 0),
                     None if cost_usd is None else round(float(cost_usd), 8),
                     1 if priced else 0, round(float(seconds or 0.0), 3),
                     str(reason or "")[:300], 1 if sent else 0))
        except sqlite3.Error:
            log.exception("could not record an agent call for %r", agent)
            return 0
        return int(cur.lastrowid or 0)

    def agent_summary(self, since: float = 0.0) -> dict:
        """Per agent since `since`: requests, calls sent, what they cost,
        fallbacks taken, and the last one's time and status. Spend is None
        when no call has a known cost ([metering]); `sent` counts calls that
        left the machine, a timed-out one included (§353)."""
        out: dict = {}
        for agent, requests, sent, costed, cost, fallbacks, last in self._conn().execute(
                """SELECT agent, COUNT(*), SUM(sent),
                          SUM(CASE WHEN cost_usd IS NULL THEN 0 ELSE 1 END),
                          SUM(cost_usd),
                          SUM(CASE WHEN status = 'ok' THEN 0 ELSE 1 END), MAX(at)
                   FROM agent_calls WHERE at >= ? GROUP BY agent""", (since,)):
            out[agent] = {"requests": int(requests or 0), "sent": int(sent or 0),
                          "cost_usd": None if not costed else round(float(cost or 0.0), 6),
                          "fallbacks": int(fallbacks or 0), "last_at": last}
        for agent, entry in out.items():
            row = self._conn().execute(
                "SELECT status, reason FROM agent_calls WHERE agent = ? AND at = ?"
                " ORDER BY id DESC LIMIT 1", (agent, entry["last_at"])).fetchone()
            entry["last_status"], entry["last_reason"] = (row[0], row[1]) if row else ("", "")
        return out

    def agent_fallbacks(self, since: float = 0.0) -> dict:
        """Why each agent fell back since `since` (§810): `{agent: {status:
        count}}`, every status but `ok`. A held agent's week says nothing
        (it made no request); `agent_last_failures` keeps what broke it."""
        out: dict = {}
        for agent, status, n in self._conn().execute(
                """SELECT agent, status, COUNT(*) FROM agent_calls
                   WHERE at >= ? AND status <> 'ok' GROUP BY agent, status""", (since,)):
            out.setdefault(agent, {})[status] = int(n or 0)
        return out

    def agent_last_failures(self, statuses, since: float = 0.0) -> dict:
        """Each agent's latest result among `statuses` since `since`:
        `{agent: {"at", "status", "reason", "surface"}}` (§810) - what
        held it, read from the ledger rather than the hold's one line."""
        statuses = tuple(statuses)
        if not statuses:
            return {}
        marks = ", ".join("?" for _ in statuses)
        out: dict = {}
        for agent, at, status, reason, surface in self._conn().execute(
                f"""SELECT agent, at, status, reason, surface FROM agent_calls
                    WHERE at >= ? AND status IN ({marks}) ORDER BY at DESC""",
                (since, *statuses)):
            out.setdefault(agent, {"at": at, "status": status, "reason": reason or "",
                                   "surface": surface or ""})
        return out

    def agent_calls(self, since: float = 0.0, limit: int = 500) -> list:
        """The latest agent calls, newest first (the /admin Agents panel)."""
        return [dict(r) for r in self._conn().execute(
            "SELECT * FROM agent_calls WHERE at >= ? ORDER BY at DESC LIMIT ?",
            (since, int(limit)))]

    # --- reporting ---------------------------------------------------------
    #
    # One method rather than a dozen endpoints, because every question asked of
    # this data ("what is the average user costing us", "who are the worst
    # ten", "what would we charge") is a different slice of the same window,
    # and a report assembled from separately-filtered queries has been wrong
    # here before in ways nobody could see.

    def report(self, since: float = 0.0, until: float = 0.0,
               top: int = 10) -> dict:
        """Everything the ledger can honestly say about a window.

        `since`/`until` are epoch seconds; both zero means all of it. Costs are
        the ones stored at write time, so a price change does not restate the
        past.
        """
        rows = self.rows(since, until)
        first = min((r["at"] for r in rows), default=since or time.time())
        last = max((r["at"] for r in rows), default=until or time.time())
        days = max((last - first) / 86400.0, 0.0)

        per_user: dict[str, dict] = {}
        for r in rows:
            # Normalised on read as well as on write: a ledger written by an
            # older version holds "paid", and a report that grouped on the raw
            # string would drop those rows out of every tier bucket and make a
            # paying listener vanish from the split.
            u = per_user.setdefault(r["user_id"], {
                "user_id": r["user_id"], "plan": entitlements.normalise(r["plan"]),
                "episodes": 0,
                "cost_usd": 0.0, "audio_seconds": 0.0, "minutes_requested": 0,
                "cache_hits": 0, "input_tokens": 0, "output_tokens": 0,
                "first_seen": r["at"], "last_seen": r["at"],
            })
            u["episodes"] += 1
            u["cost_usd"] += r["cost_usd"]
            u["audio_seconds"] += r["audio_seconds"]
            u["minutes_requested"] += r["minutes"]
            u["cache_hits"] += r["cache_hit"]
            u["input_tokens"] += r["input_tokens"]
            u["output_tokens"] += r["output_tokens"]
            u["last_seen"] = max(u["last_seen"], r["at"])
            # A listener who upgrades mid-window has rows under both plans.
            # The later stamp is the one that describes them now.
            if r["at"] >= u["last_seen"]:
                u["plan"] = entitlements.normalise(r["plan"])

        listeners = list(per_user.values())
        for u in listeners:
            u["cost_usd"] = round(u["cost_usd"], 6)
            u["audio_seconds"] = round(u["audio_seconds"], 1)

        costs = sorted(u["cost_usd"] for u in listeners)
        episodes = sorted(u["episodes"] for u in listeners)
        audio = sorted(u["audio_seconds"] for u in listeners)
        spend = sum(costs)
        hits = sum(r["cache_hit"] for r in rows)

        by_plan = {}
        for plan in PLANS:
            group = [u for u in listeners if u["plan"] == plan]
            group_cost = round(sum(u["cost_usd"] for u in group), 6)
            group_eps = sum(u["episodes"] for u in group)
            by_plan[plan] = {
                "listeners": len(group),
                "episodes": group_eps,
                "cost_usd": group_cost,
                "cost_per_listener": round(group_cost / len(group), 6) if group else 0.0,
                "episodes_per_listener": round(group_eps / len(group), 2) if group else 0.0,
            }

        breakdown = {
            "claude_usd": round(sum(r["claude_usd"] for r in rows), 6),
            "web_search_usd": round(sum(r["web_search_usd"] for r in rows), 6),
            "gpu_marginal_usd": round(sum(r["gpu_usd"] for r in rows), 8),
            "hosted_voice_usd": round(sum(r["voice_usd"] for r in rows), 6),
        }
        unpriced = sum(1 for r in rows if not r["priced"])

        return {
            "window": {
                "since": since, "until": until or last,
                "first_event": first if rows else 0.0,
                "last_event": last if rows else 0.0,
                "days": round(days, 3),
            },
            "totals": {
                "episodes": len(rows),
                "listeners": len(listeners),
                "cost_usd": round(spend, 6),
                "audio_hours": round(sum(r["audio_seconds"] for r in rows) / 3600.0, 3),
                "input_tokens": sum(r["input_tokens"] for r in rows),
                "output_tokens": sum(r["output_tokens"] for r in rows),
                "web_searches": sum(r["web_searches"] for r in rows),
                "cost_per_episode": round(spend / len(rows), 6) if rows else 0.0,
                "basis": "billed - provider usage figures at published rates",
            },
            # The shape of the distribution, not just its middle. Mean alone
            # hides the case that decides the price: a handful of listeners who
            # cost an order of magnitude more than the median.
            "per_listener": {
                "cost_usd": _spread(costs),
                "episodes": _spread(episodes),
                "audio_seconds": _spread(audio),
            },
            "top_listeners": sorted(
                listeners, key=lambda u: u["cost_usd"], reverse=True)[:top],
            "by_plan": by_plan,
            "breakdown": breakdown,
            "unpriced_episodes": unpriced,
            "unpriced_models": sorted({r["model"] for r in rows if not r["priced"]}),
            "cache": _cache_effect(rows, hits),
            "lengths": _lengths(rows),
            "fixed": fixed_costs(days),
        }

    def anonymise(self, user_id: str, tombstone: str = "deleted") -> int:
        """Detach a deleted listener from their cost rows, without erasing them.

        The one store that is **not** emptied by account deletion, and the
        reason is worth stating rather than discovering: these rows are the
        financial record. What the GPU and the model actually cost in June is a
        fact about the business, not personal data about a listener, and a
        ledger with holes in it cannot be reconciled against a provider invoice
        - which is the entire job it was built for (METERING.md).

        So the *link* to the person is destroyed and the *amount* is kept. The
        rows join the existing `""` bucket, which already holds every request
        that arrived without a session, so no new category appears in the
        report and no per-listener statistic gains a phantom entry.

        This is the ordinary treatment of billing records under a deletion
        request, but it is a decision rather than an oversight, so: anything
        that would re-identify these rows must not be added to this table.
        """
        try:
            cur = self._conn().execute(
                "UPDATE usage SET user_id = ? WHERE user_id = ?",
                (tombstone, user_id))
            return cur.rowcount or 0
        except Exception:
            log.exception("could not anonymise usage rows for %r", user_id)
            return 0

#: The surfaces whose length the listener chooses or the server fixes, in the
#: order a report prints them (§449).
LENGTH_SURFACES = ("search", "godeeper", "myfam", "explore", "other")


def _lengths(rows) -> dict:
    """How long episodes are, by surface (§449): what was asked for, and what
    the voice actually made.

    `requested_minutes` is the length the tap asked for. `voiced_minutes` is
    the audio the GPU made, from the episodes it voiced (`audio_seconds` is 0
    for a replay of kept audio, §132) - the number the GPU bill scales with,
    and the one the scaling model's "search_minutes" stands for. A requested
    length is a ceiling, not a quota, so voiced is usually shorter.
    """
    out = {}
    seen = {(r["surface"] or "other") for r in rows}
    for surface in [s for s in LENGTH_SURFACES if s in seen] + sorted(seen - set(LENGTH_SURFACES)):
        group = [r for r in rows if (r["surface"] or "other") == surface]
        voiced = [r["audio_seconds"] / 60.0 for r in group if r["audio_seconds"]]
        asked = [float(r["minutes"]) for r in group if r["minutes"]]
        counts: dict = {}
        for m in asked:
            label = f"{m:g}"
            counts[label] = counts.get(label, 0) + 1
        out[surface] = {
            "episodes": len(group),
            "voiced_episodes": len(voiced),
            "requested_minutes": _spread(asked),
            "requested_counts": dict(sorted(counts.items(), key=lambda kv: float(kv[0]))),
            "voiced_minutes": _spread(voiced),
        }
    return out


def _spread(values: list[float]) -> dict:
    """Mean, median, the tail, and the worst one.

    p90 and p99 are here because the question "what does a user cost" has two
    answers that a mean cannot tell apart: a population where everyone costs
    the same, and one where 1% cost a hundred times the rest. Only the second
    needs a usage cap, and only the second breaks a flat price.
    """
    if not values:
        return {"count": 0, "mean": 0.0, "median": 0.0, "p90": 0.0,
                "p99": 0.0, "max": 0.0, "min": 0.0, "total": 0.0}
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "mean": round(sum(ordered) / len(ordered), 6),
        "median": round(_percentile(ordered, 50), 6),
        "p90": round(_percentile(ordered, 90), 6),
        "p99": round(_percentile(ordered, 99), 6),
        "max": round(ordered[-1], 6),
        "min": round(ordered[0], 6),
        "total": round(sum(ordered), 6),
    }


def _percentile(ordered: list[float], pct: float) -> float:
    """Linear-interpolated percentile over an already-sorted list.

    Written out rather than reached for in `statistics` because
    `quantiles(n=100)` needs at least two data points and raises on one, and
    the first day of a new deployment is exactly one data point.
    """
    if not ordered:
        return 0.0
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (len(ordered) - 1) * (pct / 100.0)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    return float(ordered[low] + (ordered[high] - ordered[low]) * (rank - low))


def _cache_effect(rows: Iterable[sqlite3.Row], hits: int) -> dict:
    """What the shared script cache saved, estimated from what a miss cost.

    Estimated, and labelled as such: a hit records what it actually cost (the
    audio, and nothing else), so the saving is the difference between that and
    what writing the script would have cost. The best available stand-in for
    "would have cost" is the mean Claude spend of a miss in the same window.

    It matters for pricing rather than for accounting: the cache is the one
    cost line that gets *better* as listeners are added, so a forecast built
    from today's per-episode cost overstates tomorrow's bill.
    """
    misses = [r for r in rows if not r["cache_hit"]]
    if not misses or not hits:
        return {"hits": hits, "misses": len(misses), "hit_rate": 0.0,
                "estimated_saving_usd": 0.0,
                "basis": "assumed - no hits, or no misses to price them against"}
    mean_miss = sum(r["claude_usd"] + r["web_search_usd"] for r in misses) / len(misses)
    total = hits + len(misses)
    return {
        "hits": hits,
        "misses": len(misses),
        "hit_rate": round(hits / total, 4) if total else 0.0,
        "estimated_saving_usd": round(hits * mean_miss, 6),
        "basis": "assumed - hits times the mean writing cost of a miss",
    }


def suspects(store: "MeterStore", window_seconds: float = 3600.0,
             episodes: int = 30, spend_usd: float = 1.00,
             now: float = 0.0) -> list[dict]:
    """Listeners worth looking at, and why - never an automatic ban.

    Two thresholds because the two abuses look different. Volume catches a
    script hammering the endpoint; spend catches someone asking for 10-minute
    researched episodes all afternoon, which is few requests and a lot of
    money. Either alone misses the other.

    This reports. It does not act: an automatic block on a metering signal
    would eventually lock out a real listener on a bad heuristic, and there is
    no way for them to tell anyone. `_rate_limit` remains the thing that
    actually paces requests.
    """
    now = now or time.time()
    rows = store.rows(since=now - window_seconds, until=now + 1)
    by_user: dict[str, dict] = {}
    for r in rows:
        u = by_user.setdefault(r["user_id"], {
            "user_id": r["user_id"], "plan": r["plan"], "episodes": 0,
            "cost_usd": 0.0, "reasons": []})
        u["episodes"] += 1
        u["cost_usd"] += r["cost_usd"]
    flagged = []
    for u in by_user.values():
        u["cost_usd"] = round(u["cost_usd"], 6)
        if u["episodes"] >= episodes:
            u["reasons"].append(
                f"{u['episodes']} episodes in {window_seconds / 3600:.1f}h "
                f"(threshold {episodes})")
        if u["cost_usd"] >= spend_usd:
            u["reasons"].append(
                f"${u['cost_usd']:.2f} in {window_seconds / 3600:.1f}h "
                f"(threshold ${spend_usd:.2f})")
        if u["reasons"]:
            flagged.append(u)
    return sorted(flagged, key=lambda u: u["cost_usd"], reverse=True)
