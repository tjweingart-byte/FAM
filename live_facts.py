"""A seam for facts an article index cannot be fresh enough to hold.

The web search retrieves *writing about* the world. For most questions that
is the right shape - an explainer, a cause, a trend. For two kinds it is structurally wrong,
and no amount of better querying fixes it:

* **Scores, fixtures and standings.** A game ends and the scoreboard knows
  instantly; the recap that says so is written, published and indexed later.
  Between those two moments a search returns the *preview*, and an episode
  built on it describes a match that has already been played as though it is
  still coming. That is the failure in the blueprint's temporal table, and it
  is not a writing bug - the evidence really did say that.
* **Prices, indexes and rates.** Same shape, shorter fuse. "Where is the stock
  now" is answered by a quote, not by an article about a quote.

So this is the route around the index: a small registry of sources that answer
a *fact* rather than return a document, consulted when the brief says the
question turns on one.

The shape, and why it is this shape
-----------------------------------
`LiveSource` is deliberately tiny - a domain, a diagnosis, and a fetch. That is
enough for the pipeline to route to it and enough for `/api/health` to say
whether it can serve, and it commits FAM to no particular vendor. Adding a real
provider is `register(MySource())` and nothing else changes: `research` already
asks this module, and `script_generator` already knows how to put the answer in
front of the writer.

**Nothing is configured by default, and that is not the same as nothing being
here.** Both domain sources below are declared and both report, precisely, what
they would need in order to serve. That is the difference this project keeps
paying for: a capability that is absent and says so can be fixed, and one that
is absent and quiet gets shipped. `report()` is on `/api/health` for exactly
that reason.

What a live fact outranks
-------------------------
Everything. A source here reports a state with a timestamp attached, which is
strictly better evidence than a sentence in an article about that state. So
`as_prompt_block` says so to the writer, and says the timestamp out loud, so a
result that arrived four minutes ago is not described as last night's.
"""
from __future__ import annotations

import asyncio
import logging
import time
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

import listener_clock
from config import settings

log = logging.getLogger(__name__)

#: The question shapes an article index is structurally too slow for. Matches
#: `Brief.live_domain`, and is the whole routing vocabulary - a source declares
#: one of these and the brief names one of these.
LIVE_DOMAINS = ("sports", "markets", "elections", "weather")

#: What an event's state may be. **A closed vocabulary, because downstream
#: behaviour switches on it** - the cache TTL, the story shape and whether a
#: result may be spoken at all. A free string cannot be switched on safely: a
#: provider returning "In Progress", "live" or "1H" would each silently miss
#: every comparison and be treated as `unknown`, which is the quiet failure
#: this project keeps paying for.
#:
#: **Only evidence may set this.** EI decides whether the *request* wants a
#: result (`Brief.outcome_dependent`); it may never decide that an event is
#: under way or finished, because it has retrieved nothing and its own
#: knowledge is months old. See PROBLEMS.md §88 and §89.
SCHEDULED = "scheduled"
IN_PROGRESS = "in_progress"
FINAL = "final"
UNKNOWN = "unknown"
STATUSES = (SCHEDULED, IN_PROGRESS, FINAL, UNKNOWN)

#: A `LiveFacts.kind` that means "this is what people are betting will happen",
#: never "this is what happened". It exists as a constant because
#: `as_prompt_block` withdraws the authority paragraph for it: a forecast is
#: fresher than an article and less authoritative than one, which is the exact
#: combination every other live fact does not have.
PREDICTION_MARKET = "prediction-market"

#: A `LiveFacts.kind` for a weather forecast (§194). Like a prediction
#: market it is a forecast, never an outcome - but an authoritative one, from
#: the forecaster itself - so it gets its own wording rather than either the
#: market's or a scoreboard's.
WEATHER = "weather-forecast"

#: A `LiveFacts.kind` for a player's or a team's report (§275): who plays
#: where, season figures to date and the league's injury report. Not an
#: event, so it has no status of its own - like weather it gets its own
#: wording - and it sits beside the scoreboard, never in its slot.
PLAYER_REPORT = "player-report"

#: How old a player report may be and still be read as current. Season
#: figures move once a game and an injury report a few times a day, so the
#: scoreboard's two minutes would withhold every one of them.
PLAYER_MAX_AGE_SECONDS = 6 * 3600.0


def normalise_status(value: object) -> str:
    """Map whatever a provider said onto the closed vocabulary.

    Unrecognised means `unknown`, never a guess. `unknown` is not "probably
    fine" - it is the state in which a result may not be spoken, so a provider
    with a vocabulary nobody mapped degrades to silence rather than to a
    confident wrong tense.
    """
    text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    return text if text in STATUSES else UNKNOWN


#: How old a live fact may be and still be described as the state *now*,
#: per domain, in seconds. Different clocks: a score changes every few seconds,
#: a quote every second the market is open but an episode explains a move
#: rather than quoting a ticker, so an hour-old price (said with its time and
#: its delay) is still honest - an hour at the owner's direction (§266; it was
#: five minutes, less than the free tier's declared twenty-minute delay) -
#: and a vote count is published in batches an hour apart.
#: One universal threshold would be wrong for at least two of the three.
MAX_AGE_SECONDS = {
    "sports": 120.0,
    "markets": 3600.0,
    "elections": 1800.0,
    # A place's forecast is swept twice a day (§194), and NWS may have issued
    # it a few hours before that; an observation inside it is checked
    # separately, at two hours, in `weather.render`.
    "weather": 18 * 3600.0,
}

#: How old a closing price may be while the provider says the market is
#: closed (§267). A close holds until the next open, and the longest closure a
#: US market has is a holiday weekend - Thursday's close to Monday's open is
#: about 90 hours - so four days. Past it the quote is not the last close of
#: an ordinary closure but a symbol that stopped trading, and is withheld.
CLOSED_MARKET_MAX_AGE_SECONDS = 96 * 3600.0


@dataclass(frozen=True)
class Entity:
    """The thing a question is about, named the way its provider names it.

    **This is the half that must never be guessed.** `Brief.subject` is free
    text a model produced - "the Kansas City Chiefs' Week 1 game against the
    Denver Broncos" - and a scores API wants a game id, a quotes API wants a
    ticker. Asking EI to supply one would be asking a layer with month-old
    knowledge to invent an identifier, and a wrong ticker does not fail: it
    returns somebody else's price, fresh, authoritative and completely wrong.
    That is worse than no answer, and it is the §88 failure wearing a badge.

    So resolution goes to the provider's own catalogue, which is definitionally
    right about what it holds. See `LiveSource.resolve`.
    """

    domain: str
    #: Which source this id belongs to. An id is only meaningful to its own
    #: provider, so the pair is the identity - that is also the cache key.
    provider: str
    #: The provider's own identifier, opaque to everything here.
    id: str
    #: What to call it in a log or a report. Never read aloud.
    label: str = ""
    #: When it is due to start, where the provider knows. Used to sanity-check
    #: a status, never to derive one.
    starts_at: Optional[datetime] = None

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.domain}:{self.id}"


def _say_number(n: int) -> str:
    """A score as the voice says it: 24 -> "twenty-four" (D11, S3.3)."""
    ones = ("zero one two three four five six seven eight nine ten eleven "
            "twelve thirteen fourteen fifteen sixteen seventeen eighteen "
            "nineteen").split()
    tens = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
    if n < 0 or n >= 1000:
        return str(n)     # no sport's score; digits rather than an error
    if n < 20:
        return ones[n]
    if n < 100:
        return tens[n // 10] + ("-" + ones[n % 10] if n % 10 else "")
    rest = n % 100
    return ones[n // 100] + " hundred" + (" " + _say_number(rest) if rest else "")


@dataclass
class LiveFacts:
    """A state of the world, with the time it was true attached.

    `as_of` is not decoration. The entire reason this module exists is that the
    listener is told "last night" or "two days ago" and the difference has to
    come from a timestamp rather than a guess.
    """

    domain: str
    source: str
    #: When this was true **according to the provider** - the moment the state
    #: it describes was observed, not the moment FAM asked. Timezone-aware,
    #: always. A provider that only reports its own response time is reporting
    #: `delayed_seconds` as well, or it is lying about freshness for free.
    as_of: datetime
    #: Plain statements, already in the words a person would use. One per line
    #: in the prompt, so keep them short and each one self-contained, and never
    #: put a scoreline in a shape a voice cannot read.
    facts: list = field(default_factory=list)
    #: Whether the thing being asked about has finished, is running, or has not
    #: started. The single most valuable field here: it is what stops a future
    #: event being narrated in the past tense, and it is what decides whether
    #: the episode may be cached at all.
    #:
    #: One of `STATUSES`, enforced in `__post_init__` rather than trusted -
    #: a provider's own vocabulary is its own business and must be mapped at
    #: the boundary, not compared against downstream and silently missed.
    status: str = UNKNOWN
    #: Which entity this is about, when a provider resolved one.
    entity: Optional[Entity] = None
    #: How far behind real time this provider's data is *by design*, in
    #: seconds. Free market-data tiers are typically fifteen minutes; a
    #: scoreboard is usually zero. Nonzero means the prompt says "delayed",
    #: never "current" - representing delayed data as current is a lie with a
    #: timestamp attached, which is the most convincing kind.
    delayed_seconds: float = 0.0
    #: Whether these facts are a set still being added to - a league's
    #: latest results (§883), where the next game played makes them old.
    #: The cache keeps such an episode the volatile window, never a final's.
    moving: bool = False
    #: What sort of claim these facts are, where the domain has more than one.
    #: Elections especially: a prediction-market price, a poll, a reported
    #: count and a certified result are four different things and only the
    #: last two are results. Empty where the domain has only one kind.
    #:
    #: `PREDICTION_MARKET` is the one `as_prompt_block` switches on, so it is
    #: a named constant rather than a string each provider spells for itself.
    kind: str = ""
    url: str = ""
    #: The provider said the market is **closed** (§267). A closing price
    #: cannot move until the next open, so it is the current price however
    #: many hours ago the closing trade was - `is_fresh` holds it to
    #: `CLOSED_MARKET_MAX_AGE_SECONDS` instead of the open-market hour, and
    #: the prompt calls it the last close, never "trading at". Only a
    #: provider's own session status sets it, never a clock FAM keeps.
    market_closed: bool = False

    def __post_init__(self) -> None:
        self.status = normalise_status(self.status)

    def age_seconds(self, now: Optional[datetime] = None) -> float:
        now = now or datetime.now(timezone.utc)
        return max(0.0, (now - self.as_of).total_seconds())

    def is_fresh(self, now: Optional[datetime] = None) -> bool:
        """Is this new enough to describe the state *now*?

        Deterministic, per domain, and checked before the writer ever sees it -
        a timestamp the model is asked to judge for itself is a timestamp that
        will be judged generously.
        """
        limit = MAX_AGE_SECONDS.get(self.domain)
        if self.kind == PLAYER_REPORT:
            limit = PLAYER_MAX_AGE_SECONDS
        if self.market_closed and self.domain == "markets":
            limit = CLOSED_MARKET_MAX_AGE_SECONDS
        if limit is None:
            return True
        return self.age_seconds(now) <= limit

    def __bool__(self) -> bool:
        return bool(self.facts)

    def age_phrase(self, now: Optional[datetime] = None) -> str:
        """How old this is, in the words the episode would use."""
        now = now or datetime.now(timezone.utc)
        seconds = max(0.0, (now - self.as_of).total_seconds())
        if seconds < 120:
            return "just now"
        if seconds < 7200:
            return f"{int(seconds // 60)} minutes ago"
        if seconds < 172800:
            return f"{int(seconds // 3600)} hours ago"
        return f"{int(seconds // 86400)} days ago"

    #: What the writer is allowed to do with each status, said as the rule
    #: rather than left to be inferred from the word. `in_progress` is the one
    #: that produced §88, so it is the most explicit.
    _STATUS_RULE = {
        IN_PROGRESS: (
            "This event is UNDER WAY. It has no result, no winner and no final "
            "score, and nothing below and nothing you remember can supply one. "
            "Say where it stands and what is still open. Do not project how it "
            "ends and do not describe anyone's performance in it as settled."),
        FINAL: (
            "This event has FINISHED and this is the authoritative result. You "
            "may state it."),
        SCHEDULED: (
            "This event has NOT STARTED. It has no result. Write about it in "
            "the future tense. Anything below about games already played - "
            "a season record, a last result - is settled and may be stated."),
        UNKNOWN: (
            "The provider did not establish whether this has started or "
            "finished, so **you do not know that it has**. Do not state a "
            "result, a score, who is ahead or what period it is, and do not "
            "infer one from anything below - an article written before the "
            "event cannot report its outcome, and one written during it "
            "says where it stood then, not now."),
    }

    def as_prompt_block(self, now: Optional[datetime] = None) -> str:
        """What the writer sees. Outranks the article packet, and says so."""
        if not self:
            return ""
        lines = "\n".join(f"- {fact}" for fact in self.facts)
        rule = self._STATUS_RULE.get(self.status, self._STATUS_RULE[UNKNOWN])

        # **"Current as of 10:32" and "last updated fifteen minutes ago" are
        # different sentences and the difference is the product.** A delayed
        # feed described as current is the one failure mode this whole module
        # exists to prevent, so the delay is stated in the same breath as the
        # timestamp rather than left in a field nobody reads.
        if self.market_closed:
            # A close is not a delayed price: nothing has moved since, so
            # "may already have moved" would be false the other way (§267).
            freshness = (
                f"The market is CLOSED. This is the last closing price, set at "
                f"{listener_clock.say(self.as_of)} - {self.age_phrase(now)} - "
                f"and it cannot move until the market reopens. Give it as the "
                f"most recent close, never as a price it is trading at now.")
        elif self.delayed_seconds > 0:
            freshness = (
                f"This provider is DELAYED by about "
                f"{int(round(self.delayed_seconds / 60)) or 1} minute(s) by "
                f"design. The state below was true at "
                f"{listener_clock.say(self.as_of, '%H:%M %Z')} - "
                f"{self.age_phrase(now)} - and may "
                f"already have moved. Say it is delayed if you give a figure; "
                f"never call it the current one.")
        else:
            freshness = (
                # On the listener's clock (10.1): "observed at 04:10 UTC on
                # Thursday" is Wednesday evening to somebody in California.
                f"It was observed at {listener_clock.say(self.as_of)}, "
                f"{self.age_phrase(now)}.")

        kind = (f"\nThese are {self.kind} figures."
                if self.kind and self.kind not in (WEATHER, PLAYER_REPORT)
                else "")

        # **Freshness is not authority, and a forecast is the one live fact
        # where they come apart.** Every other source here reports a state
        # that was observed: a scoreboard outranks an article about the game
        # because the article is older than the state it describes. A
        # prediction market reports what people are *betting*, so it is
        # fresher than the articles and less authoritative than them - and
        # telling the writer it wins on disagreement is §88's side door
        # standing open: an article reporting the actual result would be
        # overruled by a price, and "trading at 94 percent" would be written
        # up as the outcome. So this one kind is told the opposite.
        if self.kind == WEATHER:
            # Not a result, not a betting line: the forecaster's own forecast
            # and any official warning. The status rule above does not apply
            # - a forecast has no "finished" - so it is replaced outright.
            rule = (
                "This is WEATHER for the place the listener asked about: what "
                "the forecast says, and any official warning in force. A "
                "forecast is not an outcome. Say what it calls for - \"the "
                "forecast calls for rain tomorrow\" - never that it will "
                "happen. State a warning as an official warning, with when it "
                "ends. Give temperatures as they are written here; never "
                "convert, round or invent one, and never add conditions that "
                "are not listed.")
            standing = (
                "This outranks anything you remember about the weather there. "
                "It is the only source of weather you have.")
        elif self.kind == PLAYER_REPORT:
            # Not an event: no "finished" or "under way", so the status rule
            # is replaced outright, as weather's is (§275).
            rule = (
                "These are PLAYER and TEAM facts from the league's data "
                "provider: who plays where, season figures to the date shown, "
                "and the league's current injury report. Season figures are "
                "totals or averages for games already played - never the "
                "state of a game under way. An injury status is the team's "
                "own listing (out, questionable, day-to-day): say it as that "
                "listing, and a return date as the team's estimate, never a "
                "promise. Someone who is not on the injury report is not on "
                "it - never say they are healthy, fit or certain to play. "
                "Never open on the injury report or list it: only a major "
                "player out or doubtful is said, briefly, near the end. "
                "Give every number exactly as written here; never round, "
                "convert, extend or add one.")
            standing = (
                "This outranks anything you remember about these players' "
                "numbers, teams and injuries, and any article that differs: "
                "it is newer. Use it without mentioning the difference.")
        elif self.kind == PREDICTION_MARKET:
            standing = (
                "This is a FORECAST and it is not evidence of an outcome. It "
                "is the newest thing you have been given and the least "
                "authoritative: a price says what people expect, and the "
                "articles below say what has been reported. Where they "
                "disagree, THE ARTICLES WIN - a market that has not caught up "
                "with a reported result is a market that is wrong. Never "
                "settle the question with a number from here, never round one "
                "up into a certainty, and never describe a percentage as a "
                "lead, a win or a result.")
        else:
            # **Take the true reading silently** (9.30 #5). "Say so in
            # passing" became a paragraph about which source to ignore - a
            # listener heard the evidence argued over instead of the answer.
            # Where a thing stands in the world is the episode; where it
            # stands in our notes never is.
            standing = (
                "This is the most authoritative thing you have been given. "
                "Where it and the articles below disagree, this is what is "
                "true and the articles are older or wrong. Every number you "
                "say about this - a score, a record, a date, who won - comes "
                "from here, and so does where it stands (the quarter, half, "
                "period or inning, and who is ahead); leave out any article's "
                "figure or period that differs. A sentence whose score or "
                "period is not the one here is removed before it is spoken. "
                "Never tell the listener that sources disagree, never "
                "describe a source or tell them to ignore one: say what is "
                "true and carry on.")
            if self.domain == "sports":
                # How the game went (§880): the scoreboard's score at the end
                # of each part, where it gives one, is the settled account -
                # an episode opened on a Denver lead in a game Denver led at
                # no break, and called an NBA game's quarters "periods".
                standing += (
                    " How the game went - who led and when, whether it was "
                    "close - must agree with the score at the end of each "
                    "part given here, where one is given; who led inside a "
                    "part is said only as an article written after the game "
                    "states it, and never against these lines. Call the "
                    "game's parts by the word given here. A score here is "
                    "given with the moment of the game it belongs to (at "
                    "halftime, at the end of a quarter, with time left in "
                    "one): say it with that moment and no other, never "
                    "earlier or later in the game.")
                standing += self._result_words()

        return f"""
This came from {self.source}, which reports the state directly rather than an
article about it. {freshness}{kind}

{rule}

{standing}

<live_facts>
{lines}
</live_facts>
"""

    def _result_words(self) -> str:
        """The result as a line to say as written, and every score the
        scoreboard vouches for (D11, S3.3): the one fact that must be exact
        is handed over, not left to be rephrased. A final only."""
        if self.status != FINAL or not self.facts:
            return ""
        m = re.match(r"(.+?) beat (.+?) (\d+) to (\d+)\.$", str(self.facts[0]))
        if not m:
            return ""
        a, b = int(m.group(3)), int(m.group(4))
        said = (f"{m.group(1)} beat {m.group(2)} "
                f"{_say_number(a)} to {_say_number(b)}")
        pairs = []
        for fact in self.facts:
            for x, y in re.findall(r"\b(\d{1,3}) to (\d{1,3})\b", str(fact)):
                if f"{x}-{y}" not in pairs:
                    pairs.append(f"{x}-{y}")
        return (f"\n\nSay the result in these words: {said}. The only "
                f"scores of this game you may give are these: "
                f"{', '.join(pairs)} - each as written here, the first number "
                f"the side named first; never one side's points with another "
                f"side's.")

    def as_dict(self) -> dict:
        return {"domain": self.domain, "source": self.source,
                "as_of": self.as_of.isoformat(), "facts": list(self.facts),
                "status": self.status, "url": self.url,
                "delayed_seconds": self.delayed_seconds, "kind": self.kind,
                "market_closed": self.market_closed,
                "entity": self.entity.key if self.entity else ""}


class LiveSource:
    """One provider of live facts for one domain.

    Subclass, implement `diagnose`, `resolve` and `fetch`, and `register` it.

    **Two steps, not one, and the split is load-bearing.** Resolution answers
    *which thing are they talking about*; fetching answers *what is true about
    it right now*. They are separated because they have completely different
    properties:

    * Resolution is stable - a game id does not change - so it can be cached
      for a long time, and it must come from the provider's own catalogue.
      Never from a model: an invented ticker returns somebody else's price,
      confidently, and nothing downstream can tell.
    * The fact is the opposite - it changes while you read it - so it may be
      cached for seconds at most, and never across a status change.

    Four rules, each of which this codebase has paid to learn:

    * `diagnose` says *why* it cannot serve, never just that it cannot. A check
      that answers no without a reason cannot be fixed from a log. It reports
      configuration; `verify` is what performs the real call.
    * `resolve` returns `None` when the catalogue has no such thing. That is a
      real answer - "no matching entity" - and is not the same as a failure.
    * `fetch` returns `None` when it has nothing, and raises when it is broken.
      Those are different states and collapsing them hides an outage as a quiet
      miss.
    * Neither ever falls back to another source. A deployment that asked for
      one provider and silently got another is measuring one thing and
      believing another - see `research.retrieve` for the same rule.
    """

    name = "unnamed"
    domain = ""
    #: What one `fetch` costs, in dollars. Metered at the moment of spend, per
    #: §73 - the provider only ever sees one account, so "which listener
    #: produced which call" is answerable then or never.
    cost_per_call = 0.0
    #: How far behind real time this provider is by design, in seconds.
    delayed_seconds = 0.0

    def diagnose(self) -> tuple[bool, str]:
        """Is this configured? Cheap, no network, called on every lookup."""
        raise NotImplementedError

    def available(self) -> bool:
        return self.diagnose()[0]

    async def verify(self) -> tuple[bool, str]:
        """Perform a real request and say whether it worked.

        §52's rule applied here: "a key is set" is not "the key works". This
        is for preflight and `tools/verify_live.py`, never for the request
        path - a network call at startup would make a provider outage into a
        server that will not boot.

        The default says it cannot be verified rather than claiming success,
        because a `verify` that returns True by inheriting it is worse than
        none at all.
        """
        return False, f"{self.name} does not implement verify()"

    async def resolve(self, brief) -> Optional[Entity]:
        """Which entity is this brief about, per this provider's catalogue?"""
        raise NotImplementedError

    async def fetch(self, entity: Entity) -> Optional[LiveFacts]:
        """What is true about that entity right now?"""
        raise NotImplementedError


class _UnconfiguredSource(LiveSource):
    """A domain FAM knows it needs and has no provider for yet.

    It exists so the gap is *named* on the health report rather than being an
    absence nobody can see. It never returns facts and never pretends to.

    **"Not configured" is not "there is no live information in the world."**
    Everything downstream keeps those apart, because collapsing them is how an
    unconfigured deployment starts telling listeners that a score nobody looked
    up does not exist.
    """

    def __init__(self, domain: str, needs: str):
        self.domain = domain
        self.name = f"{domain} (not configured)"
        self._needs = needs

    def diagnose(self) -> tuple[bool, str]:
        return False, (
            f"no {self.domain} source is configured, so {self.domain} questions "
            f"are answered from indexed articles and can lag the real state. "
            f"Needs: {self._needs}")

    async def verify(self) -> tuple[bool, str]:
        return False, self.diagnose()[1]

    async def resolve(self, brief) -> Optional[Entity]:
        return None

    async def fetch(self, entity: Entity) -> Optional[LiveFacts]:
        return None


#: What a lookup did. Every one of these is a different thing to say to the
#: writer and a different thing to do about it, which is why this is a word
#: rather than `Optional[LiveFacts]`.
FACTS = "facts"                      # a fresh, usable state
NOT_CONFIGURED = "not_configured"    # no provider for this domain
NO_ENTITY = "no_entity"              # provider has no such thing
NO_FACTS = "no_facts"                # provider knows it, has nothing to say
PROVIDER_FAILED = "provider_failed"  # it broke
TIMEOUT = "timeout"                  # it did not answer in time
STALE = "stale"                      # it answered, too late to be "now"
OUTCOMES = (FACTS, NOT_CONFIGURED, NO_ENTITY, NO_FACTS, PROVIDER_FAILED,
            TIMEOUT, STALE)


@dataclass
class LiveLookup:
    """The result of asking for a live state, including all the ways it fails.

    **The failures are the point.** `Optional[LiveFacts]` collapsed six
    distinguishable situations into `None`, and the writer was told the same
    nothing by all of them - so "we have no scores provider" and "the provider
    says no such game exists" reached the prompt identically, and neither
    reached it at all. PROBLEMS.md §89.
    """

    domain: str
    outcome: str
    facts: Optional[LiveFacts] = None
    #: A sentence a person can act on, for the log and `/api/health`.
    detail: str = ""
    #: What each source did, in order. `(name, outcome, detail)`.
    attempts: list = field(default_factory=list)

    @property
    def status(self) -> str:
        """The event status *evidence* established. `unknown` unless it did.

        Read by the cache policy, so it must never report a status that a
        stale or failed lookup did not actually establish.
        """
        if self.outcome == FACTS and self.facts is not None:
            return self.facts.status
        return UNKNOWN

    def as_dict(self) -> dict:
        return {"domain": self.domain, "outcome": self.outcome,
                "detail": self.detail, "status": self.status,
                "facts": self.facts.as_dict() if self.facts else None,
                "attempts": list(self.attempts)}

    def as_prompt_block(self, now: Optional[datetime] = None,
                        finished: bool = False) -> str:
        """What the writer is told about the live state, in every case.

        Never empty. An absence the writer is not told about is an absence the
        writer fills in, which is the whole of §88.

        `finished` (D11, S4.2): with no scoreboard, a sports game the dated
        reporting below states as decided, asked about with no word of
        tonight or now (`score_guard.reported_finished`, decided in code from
        the evidence, never by a model). Its result may then be told, as that
        day's; a current state never may.
        """
        if self.outcome == FACTS and self.facts is not None:
            return self.facts.as_prompt_block(now)

        why = {
            NOT_CONFIGURED: (
                "FAM has no live feed for this domain at all. Nothing here has "
                "looked at the actual state."),
            NO_ENTITY: (
                "FAM has a live feed, and it does not recognise this as "
                "something it covers. That means it cannot tell you the state "
                "- not that there is nothing to tell."),
            NO_FACTS: (
                "FAM's live feed recognises this and is currently reporting "
                "nothing about it."),
            PROVIDER_FAILED: (
                "FAM's live feed FAILED when asked. That is a fault on our "
                "side and says nothing whatever about the world."),
            TIMEOUT: (
                "FAM's live feed did not answer in time. That is a fault on "
                "our side and says nothing whatever about the world."),
            STALE: (
                "FAM's live feed answered, but what it returned is too old to "
                "describe the state now, so it has been withheld rather than "
                "passed off as current."),
        }.get(self.outcome, "No live state was established.")

        # **The block never asks for a sentence the house rules forbid**
        # (D11, S4.1, F5): it said "say plainly that the current state is
        # not something we have", which is "never say what you do not
        # have" broken on instruction, and `MaterialGuard` removed what it
        # asked for. Now: write what is established, leave the rest out.
        if finished and self.domain == "sports":
            body = """ The dated reporting below states this game as
decided, so **its result may be told from that reporting**, as the result of
the day it was played: say the day ("on Saturday"), and give the score only
as a report below gives it, for the side it gives it for. If reports differ,
say only the better-supported one.

"""
        else:
            body = """ The newest thing you have been given is older than
the thing being asked about, and may have been written before any of it
happened.

**Not knowing is not the same as nothing having happened.** You do not know
whether this has started, is under way, or has finished. Do not state a
result, do not describe it in the past tense, and do not tell the listener
that nothing has been reported - what is missing here is our view of it, not
the event. Write what is established below and leave the rest out, with no
word about what FAM has or lacks, or about where any of it came from.

"""
        # What will be held, in one line (S4.3).
        held = ("\nA score is said only for a team the reporting below gives "
                "it for; any other is removed before it is spoken."
                if self.domain == "sports" else "")

        return f"""
This question turns on a live {self.domain} state - a score, a standing, a
price, a count, something that changes while you write. {why}

So everything below is articles *about* the world rather than the world, and
articles are written after the fact and indexed after that.{body}**No current state from an article, either.** Do not say what the score is,
who is ahead, what quarter, half, period, inning or minute it is, or that it
is under way - even when an article below says so. An article that says "in
the first quarter" says when it was written, not where things stand now. A
sentence that states any of these is removed before it is spoken.{held}
"""


#: The registry. Ordered, first match wins within a domain - so a real source
#: registered at startup takes precedence over the placeholder without either
#: of them needing to know about the other.
_SOURCES: list = [
    _UnconfiguredSource(
        "sports",
        "a scores/fixtures API and its credential, plus a `resolve` that maps "
        "the brief's subject to a game or team in the provider's catalogue"),
    _UnconfiguredSource(
        "markets",
        "a quotes API and its credential, plus a `resolve` that maps the "
        "brief's subject to a ticker or index in the provider's catalogue"),
    _UnconfiguredSource(
        "elections",
        "a results or prediction-market API and its credential, plus a "
        "`resolve` that maps the brief's subject to a race - and a `kind` on "
        "every fact, because a market price is not a result"),
    _UnconfiguredSource(
        "weather",
        "WEATHER=1 (the National Weather Service needs no key) and, outside "
        "the US, OPEN_METEO_API_KEY"),
]


def register(source: LiveSource) -> None:
    """Add a source. Registered first is tried first within its domain."""
    if source.domain not in LIVE_DOMAINS:
        raise ValueError(
            f"{source.name} declares domain {source.domain!r}, which is not one "
            f"of {', '.join(LIVE_DOMAINS)}. Refusing rather than registering it "
            "somewhere it will never be consulted.")
    _SOURCES.insert(0, source)
    log.info("live facts: registered %s for %s", source.name, source.domain)


def unregister(name: str) -> bool:
    """Drop a source by name. Returns whether one went.

    Startup must be re-runnable - every test that opens a TestClient runs it
    again - so installing sources clears its own first. Same reasoning as
    `prefetch_sources.install`.
    """
    before = len(_SOURCES)
    _SOURCES[:] = [s for s in _SOURCES if s.name != name]
    return len(_SOURCES) != before


def sources_for(domain: str) -> list:
    return [s for s in _SOURCES if s.domain == domain]


#: Sources of player and team reports (§275). Kept apart from `_SOURCES`
#: because they answer beside the scoreboard rather than in its place:
#: `lookup` must never return a season average as the state of tonight's
#: game, and a player report must never wait for one.
_PLAYER_SOURCES: list = []


def register_players(source: LiveSource) -> None:
    """Add a player-report source. Registered first is tried first."""
    if source.domain != "sports":
        raise ValueError(
            f"{source.name} declares domain {source.domain!r}; player reports "
            "are sports facts")
    _PLAYER_SOURCES.insert(0, source)
    log.info("live facts: registered %s for player reports", source.name)


def unregister_players(name: str) -> bool:
    before = len(_PLAYER_SOURCES)
    _PLAYER_SOURCES[:] = [s for s in _PLAYER_SOURCES if s.name != name]
    return len(_PLAYER_SOURCES) != before


def player_sources() -> list:
    """Registered player-report sources that can serve."""
    out = []
    for source in _PLAYER_SOURCES:
        try:
            ok, _why = source.diagnose()
        except Exception:  # noqa: BLE001 - a source that cannot say is not asked
            ok = False
        if ok:
            out.append(source)
    return out


# --------------------------------------------------------------------------
# Caching, by entity and never by question
# --------------------------------------------------------------------------
class _EntityCache:
    """Resolutions, keyed by provider and subject. Long-lived on purpose.

    A game id does not change, so paying a catalogue lookup per listener is
    pure waste. This is also what makes three differently-worded questions
    about the same game share one fetch.
    """

    def __init__(self, ttl: float = 3600.0) -> None:
        self.ttl = ttl
        self._items: dict = {}

    @staticmethod
    def key(provider: str, subject: str) -> str:
        return f"{provider}|{' '.join((subject or '').lower().split())}"

    def get(self, provider: str, subject: str, now: Optional[float] = None):
        now = now if now is not None else time.time()
        item = self._items.get(self.key(provider, subject))
        if item is None or item[0] <= now:
            return None
        return item[1]

    def put(self, provider: str, subject: str, entity, now: Optional[float] = None) -> None:
        now = now if now is not None else time.time()
        self._items[self.key(provider, subject)] = (now + self.ttl, entity)

    def clear(self) -> None:
        self._items.clear()


class _FactCache:
    """Live facts, keyed by **entity** and never by the listener's wording.

    Three people asking "how are the Chiefs doing", "what's happening in the
    Chiefs game" and "Chiefs score" resolve to one entity and share one
    provider call. That turns cost per *listener* into cost per *game*, which
    is the same economics CLAUDE.md applies to the topic bank.

    The TTL comes from the status, because that is what says how fast the
    thing moves - and it is short even for `in_progress`, where the point is
    only to collapse a burst of simultaneous listeners rather than to keep
    anything.
    """

    def __init__(self) -> None:
        self._items: dict = {}

    def ttl_for_status(self, status: str) -> float:
        return {
            IN_PROGRESS: float(settings.live_cache_in_progress_seconds),
            SCHEDULED: float(settings.live_cache_scheduled_seconds),
            FINAL: float(settings.live_cache_final_seconds),
        }.get(status, 0.0)  # unknown is never cached

    def get(self, entity: Entity, now: Optional[float] = None):
        now = now if now is not None else time.time()
        item = self._items.get(entity.key)
        if item is None or item[0] <= now:
            self._items.pop(entity.key, None)
            return None
        return item[1]

    def put(self, entity: Entity, facts: LiveFacts,
            now: Optional[float] = None) -> None:
        ttl = self.ttl_for_status(facts.status)
        if ttl <= 0:
            return
        now = now if now is not None else time.time()
        self._items[entity.key] = (now + ttl, facts)

    def clear(self) -> None:
        self._items.clear()


ENTITIES = _EntityCache()
FACT_CACHE = _FactCache()


def clear_caches() -> None:
    ENTITIES.clear()
    FACT_CACHE.clear()


# --------------------------------------------------------------------------
# The lookup
# --------------------------------------------------------------------------
async def _ask(source: LiveSource, brief, notes, deadline: float,
               patience: float = 0.0, bare: bool = True) -> LiveLookup:
    """One source, resolved then fetched, on the clock. Never raises.

    Resolved against the brief's bare `live_entity` first and, when that
    matches nothing, once more against its subject (§265): the bare name is
    what a catalogue search wants, and the subject is what it was asked with
    before the field existed, so a brief that named the entity badly costs
    one more search rather than the scoreboard. `bare=False` skips the bare
    name: a forecast searches by subject (§211), and "NVIDIA" alone would
    find the busiest NVIDIA market rather than the one asked about."""
    import live_route

    domain = source.domain
    # A source may need longer than the default - weather asks one provider
    # and falls back to a second inside its own call (§194) - and a lookup
    # running beside a search may take as long as the search does (§265).
    per_call = max(float(settings.live_timeout_seconds),
                   float(getattr(source, "timeout_seconds", 0.0) or 0.0),
                   float(patience or 0.0))

    def left() -> float:
        return min(per_call, max(0.0, deadline - time.monotonic()))

    tries = [brief]
    plain = live_route.without_entity(brief) \
        if (getattr(brief, "live_entity", "") or "") else None
    if plain is not None and live_route.entity_of(plain) \
            != live_route.entity_of(brief):
        tries = [plain] if not bare else [brief, plain]

    try:
        entity, subject = None, live_route.entity_of(brief)
        for asked in tries:
            subject = live_route.entity_of(asked)
            entity = ENTITIES.get(source.name, subject)
            if entity is not None:
                break
            budget = left()
            if budget <= 0:
                if asked is not tries[0]:
                    # The bare name already matched nothing; that is the
                    # answer, not the clock (§265 review).
                    break
                return LiveLookup(domain, TIMEOUT,
                                  detail=f"{source.name}: no time left to resolve")
            entity = await asyncio.wait_for(source.resolve(asked), timeout=budget)
            if entity is not None:
                ENTITIES.put(source.name, subject, entity)
                break
        if entity is None:
            said = " or ".join(repr(live_route.entity_of(a)) for a in tries)
            return LiveLookup(
                domain, NO_ENTITY,
                detail=f"{source.name} has nothing matching {said}")

        cached = FACT_CACHE.get(entity)
        if cached is not None:
            # A cache hit is not a provider request and must never be metered
            # as one - §73's rule, and the reason the count lives here rather
            # than inside a provider that cannot see the cache.
            log.info("live facts: %s served %s from the entity cache",
                     source.name, entity.key)
            return LiveLookup(domain, FACTS, facts=cached,
                              detail=f"{source.name} (cached {entity.key})")

        budget = left()
        if budget <= 0:
            return LiveLookup(domain, TIMEOUT,
                              detail=f"{source.name}: no time left to fetch")
        facts = await asyncio.wait_for(source.fetch(entity), timeout=budget)
    except asyncio.TimeoutError:
        log.warning("live facts: %s timed out for %r", source.name, subject)
        return LiveLookup(domain, TIMEOUT, detail=f"{source.name} timed out")
    except Exception as exc:  # noqa: BLE001 - a provider must not end an episode
        # A traceback only for the unexpected. A provider answering with an
        # HTTP status is a sentence, not a crash, and its traceback was what
        # made a Finnhub 422 read as an outage in Render's logs (§144).
        log.warning("live facts: %s failed for %r: %s", source.name, subject, exc,
                    exc_info=not hasattr(exc, "status"))
        return LiveLookup(domain, PROVIDER_FAILED,
                          detail=f"{source.name} failed: {type(exc).__name__}: {exc}")

    if notes is not None and source.cost_per_call:
        notes.usage.add_live_call(1, source.cost_per_call)
    elif notes is not None:
        notes.usage.add_live_call(1, 0.0)

    if not facts or not facts.facts:
        return LiveLookup(domain, NO_FACTS,
                          detail=f"{source.name} is reporting nothing for {entity.key}")

    facts.entity = facts.entity or entity
    if not facts.delayed_seconds and source.delayed_seconds:
        facts.delayed_seconds = float(source.delayed_seconds)

    if not facts.is_fresh():
        # Withheld rather than passed on. Stale live data is more dangerous
        # than none: it arrives with a timestamp and outranks the packet.
        log.warning("live facts: %s returned %s data %.0fs old for %s; "
                    "withholding", source.name, domain, facts.age_seconds(),
                    entity.key)
        return LiveLookup(
            domain, STALE, detail=(
                f"{source.name} returned data {int(facts.age_seconds())}s old, "
                f"past the "
                f"{int(CLOSED_MARKET_MAX_AGE_SECONDS if facts.market_closed else MAX_AGE_SECONDS.get(domain, 0))}"
                f"s limit for {domain}"))

    FACT_CACHE.put(entity, facts)
    log.info("live facts: %s answered %s with %d fact(s), status=%s, as of %s",
             source.name, entity.key, len(facts.facts), facts.status,
             facts.as_of.isoformat())
    return LiveLookup(domain, FACTS, facts=facts, detail=source.name)


async def lookup(brief, notes=None, patience: float = 0.0) -> Optional[LiveLookup]:
    """Ask the registered sources for this brief's domain, in order.

    Returns `None` only when the brief names no live domain - meaning the
    question does not turn on a live state and there is nothing to say about
    one. Every other case returns a `LiveLookup` whose `outcome` says exactly
    what happened, because the writer needs to be told the difference between
    "no provider", "provider broke" and "no such game".

    Bounded twice: each source gets `LIVE_TIMEOUT_SECONDS` and the whole thing
    gets `LIVE_TOTAL_TIMEOUT_SECONDS`, so a dead provider costs a known slice
    of time-to-first-audio and never the episode.

    `patience` (§265) lets it run that many seconds instead, for a caller
    that runs it beside a search and stops waiting for it once the search is
    in (`ScriptGenerator.prepare`): time the listener is waiting anyway.

    The domain is the brief's own, else the one code routed it to
    (`live_route`, §265).
    """
    import live_route

    domain = live_route.domain_of(brief)
    if domain not in LIVE_DOMAINS:
        return None
    if not settings.live_facts:
        return LiveLookup(domain, NOT_CONFIGURED,
                          detail="LIVE_FACTS=0: live lookups are switched off")

    sources = sources_for(domain)
    deadline = time.monotonic() + max(
        [budget_seconds(domain), float(patience or 0.0)])
    attempts: list = []
    fallback: Optional[LiveLookup] = None

    for source in sources:
        ok, why = source.diagnose()
        if not ok:
            log.info("live facts: %s cannot serve - %s", source.name, why)
            attempts.append((source.name, NOT_CONFIGURED, why))
            continue

        result = await _ask(source, brief, notes, deadline, patience)
        attempts.append((source.name, result.outcome, result.detail))
        # A provider that broke, timed out or answered too late, on /admin's
        # pipeline errors (§269). "No such game" and "nothing to say" are
        # answers, and "not configured" is the deployment's choice.
        if result.outcome in (PROVIDER_FAILED, TIMEOUT, STALE):
            import pipeline_errors

            pipeline_errors.record(
                "live", f"{source.name}: {result.outcome}", result.detail,
                str(getattr(brief, "query", "") or ""),
                pipeline_errors.ERROR if result.outcome == PROVIDER_FAILED
                else pipeline_errors.NOTICE)
        if result.outcome == FACTS:
            result.attempts = attempts
            return result
        # Keep the most informative failure to report if nothing succeeds. A
        # provider that broke is a better thing to tell the writer about than
        # a provider that was never configured.
        if fallback is None or fallback.outcome == NOT_CONFIGURED:
            fallback = result
        if time.monotonic() >= deadline:
            log.warning("live facts: out of time for %s after %d source(s)",
                        domain, len(attempts))
            break

    if fallback is None:
        fallback = LiveLookup(
            domain, NOT_CONFIGURED,
            detail=f"no {domain} provider is configured on this deployment")
    fallback.attempts = attempts
    return fallback


def budget_seconds(domain: str) -> float:
    """How long a lookup in `domain` may take with no patience: the whole-
    lookup ceiling, or a slower source's own clock."""
    return max([float(settings.live_total_timeout_seconds)]
               + [float(getattr(s, "timeout_seconds", 0.0) or 0.0)
                  for s in sources_for(domain)])


def players_budget_seconds() -> float:
    """How long a player lookup may take with no patience: the whole-lookup
    ceiling, or a player source's own clock."""
    return max([float(settings.live_total_timeout_seconds)]
               + [float(getattr(s, "timeout_seconds", 0.0) or 0.0)
                  for s in _PLAYER_SOURCES])


async def players(brief, notes=None, patience: float = 0.0) -> Optional[LiveLookup]:
    """A player's or a team's report, for a sports question (§275).

    Asked beside `lookup`, never instead of it, on any question whose domain
    is sports - the brief's or the one code routed it to. The entity is
    resolved in the provider's own catalogue, exactly as a game is: a player
    nobody can find is no report, never a guess.

    Returns `None` when no report applies or none was found. A missing report
    is not a gap the writer has to be told about: the scoreboard's block
    already says what is and is not known about the game, and an article's
    dated figures are still evidence. A provider that broke is on /admin
    (§269) all the same.
    """
    import live_route

    if not settings.live_facts or not settings.player_facts:
        return None
    if live_route.domain_of(brief) != "sports":
        return None
    sources = player_sources()
    if not sources:
        return None
    deadline = time.monotonic() + max(players_budget_seconds(),
                                      float(patience or 0.0))
    attempts: list = []
    for source in sources:
        result = await _ask(source, brief, notes, deadline, patience)
        attempts.append((source.name, result.outcome, result.detail))
        if result.outcome in (PROVIDER_FAILED, TIMEOUT, STALE):
            import pipeline_errors

            pipeline_errors.record(
                "live", f"{source.name}: {result.outcome}", result.detail,
                str(getattr(brief, "query", "") or ""),
                pipeline_errors.ERROR if result.outcome == PROVIDER_FAILED
                else pipeline_errors.NOTICE)
        if result.outcome == FACTS and result.facts is not None \
                and result.facts.kind == PLAYER_REPORT:
            result.attempts = attempts
            return result
        log.info("live facts: no player report from %s - %s", source.name,
                 result.detail)
        if time.monotonic() >= deadline:
            break
    return None


def wants_forecast(brief) -> bool:
    """Whether a brief's question is one a market forecast belongs beside (§211).

    Every question whose answer turns on an outcome - EI's `outcome_dependent`
    - not only elections: a Fed decision, a final, a war, a ruling. Except:
    an election question already asks the forecaster as its live lookup;
    weather has its own forecaster; and one town's news has no market.
    """
    if brief is None or not getattr(brief, "outcome_dependent", False):
        return False
    if (getattr(brief, "live_domain", "") or "") in ("elections", "weather"):
        return False
    return not getattr(brief, "place", "")


def forecasters() -> list:
    """Registered sources that publish forecasts (`forecasts = True`) and can
    serve. Polymarket, when `LIVE_ELECTIONS_PROVIDER=polymarket`."""
    out = []
    for source in _SOURCES:
        if not getattr(source, "forecasts", False):
            continue
        try:
            ok, _why = source.diagnose()
        except Exception:  # noqa: BLE001 - a source that cannot say is not asked
            ok = False
        if ok:
            out.append(source)
    return out


async def forecast(brief, notes=None) -> Optional[LiveLookup]:
    """What the markets expect, for a question that turns on an outcome (§211).

    Asked beside `lookup`, never instead of it: a scoreboard answers what
    happened, and a forecast only what people expect, so the two are separate
    blocks and the forecast never takes the live slot. Returns `None` when no
    forecast applies or none was found - a missing forecast is not a gap the
    writer has to be told about, because nothing about the question depended
    on having one. Every fact is `unknown` and `prediction-market`, so it can
    never close the question (`LiveFacts.as_prompt_block`: the articles win).
    """
    if not settings.live_facts or not wants_forecast(brief):
        return None
    sources = forecasters()
    if not sources:
        return None
    deadline = time.monotonic() + float(settings.live_total_timeout_seconds)
    for source in sources:
        result = await _ask(source, brief, notes, deadline, bare=False)
        if result.outcome == FACTS and result.facts is not None \
                and result.facts.kind == PREDICTION_MARKET:
            result.attempts = [(source.name, result.outcome, result.detail)]
            return result
        log.info("live facts: no forecast from %s - %s", source.name, result.detail)
        if time.monotonic() >= deadline:
            break
    return None


def report() -> dict:
    """What live-fact coverage this server has - for /api/health.

    Three states, never two, because "not configured" and "configured and
    broken" need different fixes and look identical from a boolean: `ready`
    lists the domains something can serve, `sources` says per provider whether
    it is operational and why not if it is not, and `live_sources.report()`
    beside it says what configuration *asked* for - a name with a typo is
    configured and not registered, and nothing else would show that.
    """
    per_domain: dict = {}
    for domain in LIVE_DOMAINS:
        entries = []
        for source in sources_for(domain):
            ok, why = source.diagnose()
            entries.append({"name": source.name, "ready": ok, "detail": why})
        per_domain[domain] = entries
    ready = [d for d, entries in per_domain.items()
             if any(e["ready"] for e in entries)]
    players_entries = []
    for source in _PLAYER_SOURCES:
        ok, why = source.diagnose()
        players_entries.append({"name": source.name, "ready": ok, "detail": why})
    return {
        # Player and team reports beside the scoreboard (§275).
        "players": {"enabled": bool(settings.player_facts),
                    "sources": players_entries,
                    "max_age_seconds": PLAYER_MAX_AGE_SECONDS},
        "enabled": bool(settings.live_facts),
        "domains": list(LIVE_DOMAINS),
        "statuses": list(STATUSES),
        "max_age_seconds": dict(MAX_AGE_SECONDS),
        "timeout_seconds": float(settings.live_timeout_seconds),
        "total_timeout_seconds": float(settings.live_total_timeout_seconds),
        "sources": per_domain,
        "ready": ready,
        # Said in words, because "ready: []" reads as a failure and is
        # actually the honest, designed state of a deployment with no
        # provider - and because a listener never hears the difference.
        "detail": ("no live provider is configured; live questions are "
                   "answered from indexed articles and the writer is told so"
                   if not ready else
                   f"live data available for: {', '.join(ready)}"),
    }
