"""Live providers, and the contract a real one has to meet.

`live_facts.py` is the seam - routing, freshness, caching, failure semantics.
This is where actual providers live, and where configuration turns them on.

Why they are separate
---------------------
The seam has no vendor in it and must keep none. A provider is a credential, a
wire format and a set of quirks about what "in progress" is called this week;
the seam is the rule that a score too old to be current is withheld. Mixing
them means the rule acquires a vendor's exceptions, and this project has
already learned once what a fallback buried in a provider costs (§61, §51).

What a provider must supply
---------------------------
Two methods, and they answer different questions:

* **`resolve(brief) -> Entity | None`** - *which* thing is this about, per the
  provider's own catalogue. Never an identifier a model produced: a
  hallucinated game id or ticker does not fail, it returns somebody else's
  state, fresh and authoritative and wrong, and nothing downstream can catch
  it. A provider with a search endpoint uses it; one without needs a mapping
  it can defend.
* **`fetch(entity) -> LiveFacts | None`** - what is true about it *now*.

And it declares three things about itself: `cost_per_call`, so §73's rule that
spend is recorded when it is spent can be kept; `delayed_seconds`, because a
fifteen-minute-delayed feed described as current is the failure this module
exists to prevent; and a `verify()` that makes a real request, because §52 says
a readiness check that only confirms configuration is not a readiness check.

What a sports provider should return, where it has it
-----------------------------------------------------
Entity id, the teams, the scheduled start, the status, the score, the period,
the clock, the relevant current statistics, the final score when final, and the
timestamp the provider observed all that. **Fields it does not have are
omitted, never filled in.** `facts` is a list of short spoken sentences because
that is what reaches a voice - no scorelines in a shape nobody says aloud, no
abbreviations, no hostnames.

Nothing real is configured here
-------------------------------
`fake` is a deterministic stand-in for tests, `./demo.sh` and the eval suite.
It is selected explicitly or not at all - never a fallback - which is §51 and
§61 applied to facts: a stand-in that can be reached by accident is a stand-in
that reaches a listener. It says what it is in its own source name, so an
episode built on it is traceable to it from the log and `/api/health`.
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import live_facts
import live_route
from config import settings
from live_facts import Entity, LiveFacts, LiveSource

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------
# The fake, for tests and demos
# --------------------------------------------------------------------------
class FakeSportsSource(LiveSource):
    """A scoreboard with no wire behind it. Selected explicitly, never fallen to.

    Its whole job is to let the in-progress path be exercised end to end -
    by tests, by `tools/ei_eval.py --only in-progress`, and by `./demo.sh` -
    without anybody needing a credential. It reports a game that is under way,
    so the state that produced §88 is the state it is easiest to reproduce.

    **It is not production data and never becomes it.** The name it reports
    says so, and that name reaches the prompt, the log and `/api/health`.
    """

    name = "fake scoreboard (NOT REAL DATA)"
    domain = "sports"
    cost_per_call = 0.0
    delayed_seconds = 0.0

    #: What it pretends is happening. Settable so a test can walk one entity
    #: through scheduled -> in_progress -> final without three providers.
    def __init__(self, status: str = live_facts.IN_PROGRESS,
                 label: str = "Kansas City Chiefs at Denver Broncos") -> None:
        self.status = live_facts.normalise_status(status)
        self.label = label
        self.calls = 0

    def diagnose(self) -> tuple[bool, str]:
        return True, ("the fake scoreboard is serving; it is a stand-in and "
                      "reports invented state, never real scores")

    async def verify(self) -> tuple[bool, str]:
        return True, "the fake scoreboard needs nothing and proves nothing"

    async def resolve(self, brief) -> Optional[Entity]:
        subject = live_route.entity_of(brief).lower()
        if not any(word in subject for word in ("chief", "bronco", "game", "match")):
            return None
        return Entity(domain="sports", provider=self.name, id="fake-game-1",
                      label=self.label,
                      starts_at=datetime.now(timezone.utc) - timedelta(hours=1))

    async def fetch(self, entity: Entity) -> Optional[LiveFacts]:
        self.calls += 1
        now = datetime.now(timezone.utc)
        if self.status == live_facts.SCHEDULED:
            said = ["The Chiefs and the Broncos kick off tonight at seven thirty "
                    "Central.",
                    "Neither side has played a snap yet."]
        elif self.status == live_facts.FINAL:
            said = ["The Chiefs beat the Broncos twenty-seven to sixteen.",
                    "The game is over."]
        else:
            said = ["The Chiefs lead the Broncos twenty-one to seven.",
                    "There are about ten minutes left in the third quarter.",
                    "Patrick Mahomes has thrown for a hundred and eighty yards."]
        return LiveFacts(domain="sports", source=self.name, as_of=now,
                         facts=said, status=self.status, entity=entity)


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------
#: Provider name -> how to build it. A name not in here is a configuration
#: error and is reported as one rather than silently serving nothing.
BUILDERS = {
    "sports": {
        "fake": lambda: FakeSportsSource(status=settings.live_fake_sports_status),
    },
    "markets": {},
    "elections": {},
}


#: The provider a domain gets when nobody named one and its credential is
#: present (§135). The owner's rule is that an episode's information comes
#: from the web search, GDELT, BALLDONTLIE, Tiingo and Polymarket - so a deployment that
#: holds a BALLDONTLIE or Tiingo key and forgot the second line naming it was
#: quietly answering live questions from articles alone, which is the "a
#: capability configured and not used" shape §119 was paid for. The key is
#: the statement of intent; a separate switch saying so again is a second
#: place to forget. `none` still switches a domain off on purpose.
#:
#: Elections is not here: Polymarket is keyless, so there is no credential
#: whose presence says anything, and `render.yaml` names it explicitly.
DERIVED_FROM_KEY = {
    # BALLDONTLIE's scoreboard (§277, §280) and Tiingo's markets: the only
    # sports and markets providers.
    "sports": (("balldontlie", "balldontlie_api_key"),),
    "markets": (("tiingo", "tiingo_api_key"),),
}


def _provider(domain: str, named: str) -> str:
    named = (named or "").strip().lower()
    if named in ("none", "off", "0"):
        return ""
    if named:
        return named
    for provider, key in DERIVED_FROM_KEY.get(domain, ()):
        if getattr(settings, key, ""):
            return provider
    return ""


def configured() -> dict:
    """Which provider each domain is set to. Empty string means none.

    A domain nobody named gets its provider from its credential - see
    `DERIVED_FROM_KEY`.
    """
    return {
        "sports": _provider("sports", settings.live_sports_provider),
        "markets": _provider("markets", settings.live_markets_provider),
        "elections": _provider("elections", settings.live_elections_provider),
    }


def install() -> dict:
    """Build and register every configured provider. Returns what happened.

    Re-runnable, like `prefetch_sources.install`: every test that opens a
    TestClient runs startup again, and a duplicate-registration guard that took
    the server down at boot would be a worse bug than the one it prevents. So
    it unregisters its own first and leaves everything else alone.

    A name nobody can build is an error that is *reported*, not raised. A
    deployment with a typo in `LIVE_SPORTS_PROVIDER` should start and say
    loudly that it has no scores, rather than fail to start - the episodes are
    still answerable, and the honest "no live feed" block is what the writer
    gets. The reverse - starting quietly with no provider and a config that
    says otherwise - is the failure this whole file exists to avoid.
    """
    installed: list = []
    problems: list = []

    for domain, name in configured().items():
        for source in list(live_facts.sources_for(domain)):
            if getattr(source, "_fam_installed", False):
                live_facts.unregister(source.name)
        if not name:
            continue
        builder = BUILDERS.get(domain, {}).get(name)
        if builder is None:
            problems.append(
                f"LIVE_{domain.upper()}_PROVIDER={name!r} is not a provider "
                f"this build knows. Known: "
                f"{', '.join(sorted(BUILDERS.get(domain, {}))) or 'none'}. "
                f"No live {domain} data will be available.")
            continue
        try:
            source = builder()
        except Exception as exc:  # noqa: BLE001 - a bad provider must not stop boot
            problems.append(f"{domain} provider {name!r} could not be built: {exc}")
            continue
        source._fam_installed = True  # noqa: SLF001 - our own marker, see above
        live_facts.register(source)
        installed.append(source.name)

    # Weather (§194) is not chosen by name: NWS is keyless and Open-Meteo is
    # decided by its key inside `weather`, so `WEATHER=1` is the whole choice.
    live_facts.unregister("weather")
    if settings.weather:
        import weather

        source = weather.WeatherSource()
        source._fam_installed = True  # noqa: SLF001 - our own marker
        live_facts.register(source)
        installed.append(source.name)

    # Player and team reports (§275): beside the scoreboard, never in its
    # slot, so registered apart from it. The key is the switch, as it is for
    # the scoreboard and Tiingo.
    import balldontlie

    live_facts.unregister_players(balldontlie.NAME)
    if settings.player_facts and settings.balldontlie_api_key:
        source = balldontlie.PlayerReports(client=balldontlie.shared_client())
        source._fam_installed = True  # noqa: SLF001 - our own marker
        live_facts.register_players(source)
        installed.append(f"{source.name} (player reports)")

    for problem in problems:
        log.error("live facts: %s", problem)
    if installed:
        log.info("live facts: installed %s", ", ".join(installed))
    else:
        log.info("live facts: no provider configured; live questions will be "
                 "answered from indexed articles and will say so")
    return {"installed": installed, "problems": problems,
            "configured": configured()}


def report() -> dict:
    """What configuration asked for, beside what is actually registered.

    Both, because they come apart: a name with a typo is configured and not
    registered, and that difference is invisible from a source list alone.
    """
    registered = {d: [s.name for s in live_facts.sources_for(d)
                      if getattr(s, "_fam_installed", False)]
                  for d in live_facts.LIVE_DOMAINS}
    named = {"sports": settings.live_sports_provider,
             "markets": settings.live_markets_provider,
             "elections": settings.live_elections_provider}
    return {"configured": configured(), "registered": registered,
            # Which of those came from a key rather than a name, because the
            # two look identical in `configured` and only one was typed.
            "derived_from_key": sorted(
                d for d, name in configured().items()
                if name and not (named[d] or "").strip()),
            "known": {d: sorted(v) for d, v in BUILDERS.items()},
            # Tiingo's requests this hour and today, against FAM's ceilings.
            "rations": _rations()}


def _rations() -> dict:
    import tiingo

    out = {}
    if settings.tiingo_api_key:
        out["tiingo"] = tiingo.RATION.report()
    return out


# --------------------------------------------------------------------------
# Real providers
# --------------------------------------------------------------------------
# **None of these has made a live request from this machine.** The build
# container's egress proxy blocks every one of the hosts below, so each is
# written from the vendor's documented shapes and exercised against recorded
# payloads in `tests/test_live_providers.py`. Run `python tools/verify_live.py`
# somewhere with network before trusting any of them - that is exactly the
# §52 gap `verify()` exists to close, and it is still open here.
import httpx  # noqa: E402

import log_redaction  # noqa: E402


class ProviderHTTPError(RuntimeError):
    """A provider answered with an HTTP error. Carries no URL (§144).

    `httpx.HTTPStatusError`'s message is the whole request URL, and a key
    sent as a query parameter is printed into Render's logs -
    once in the message and again in the traceback. This carries the status
    and the endpoint's path, which is everything a reader of the log needs.
    """

    def __init__(self, status: int, where: str, body: str = ""):
        self.status = status
        self.where = where
        detail = f" - {body}" if body else ""
        super().__init__(f"HTTP {status} from {where}{detail}")


def _usage_detail(provider: str, url: str) -> str:
    """The part of a provider a request is also counted against:
    BALLDONTLIE's league (§275)."""
    if provider == "balldontlie":
        path = httpx.URL(url).path.strip("/").split("/")
        return path[0] if path and path[0] else ""
    return ""


async def _json(url: str, headers: dict, params: dict, timeout: float) -> dict:
    import provider_usage

    # Whose allowance this request spends, for the admin page (§179). Every
    # live and story provider comes through here, so the count is taken once.
    provider = provider_usage.provider_for_host(httpx.URL(url).host)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            response = await client.get(url, headers=headers, params=params)
        except Exception as exc:
            provider_usage.record(provider, ok=False, detail=_usage_detail(provider, url),
                                  why=type(exc).__name__)
            raise
        # The reason names the path and status, never the query: a key can
        # be a query parameter (§144, §220).
        provider_usage.record(provider, ok=response.is_success,
                              detail=_usage_detail(provider, url),
                              why=f"HTTP {response.status_code} {response.url.path}")
        if not response.is_success:
            where = f"{response.url.host}{response.url.path}"
            body = log_redaction.redact(response.text[:160].strip())
            # `from None`: a chained HTTPStatusError would print the URL in
            # the traceback, which is the leak this exists to close.
            raise ProviderHTTPError(response.status_code, where, body) from None
        return response.json()


#: Words that make a subject a topic rather than a company or index name.
#: A ticker search answers "Apple" or "NVDA", and a
#: DailyFAM subject like "Business and finance news of the last 24 hours" is
#: refused with a 422 (§144).
_TOPIC_WORDS = frozenset("""
    news industry industries sector sectors market markets economy economic
    economics latest today yesterday week weekly update updates trends
    startup startups
    """.split())
#: More words than this is a sentence, not a name. "Taiwan Semiconductor
#: Manufacturing Company" is four.
_MAX_LISTING_WORDS = 5


def looks_like_a_listing(subject: str) -> bool:
    """Could `subject` be a company, fund or index a ticker search can find?

    Deliberately generous in one direction only: a false "yes" costs one
    request that returns nothing, a false "no" costs a price for an episode
    about a company - so it refuses only what is plainly a topic.
    """
    text = (subject or "").strip()
    if not text or any(ch in text for ch in "()?:;"):
        return False
    words = re.findall(r"[A-Za-z0-9&.'-]+", text)
    if not words or len(words) > _MAX_LISTING_WORDS:
        return False
    if re.search(r"\b(19|20)\d\d\b", text):
        return False
    return not any(w.lower() in _TOPIC_WORDS for w in words)



#: "(NYSE: ORCL)", "NASDAQ: AAPL", "ticker ORCL" - a listing named by its
#: exchange and ticker (10.16 #5).
_TICKER = re.compile(r"(?:\(|\b)(?:NYSEARCA|NYSE\s+Arca|NYSE\s+American|NYSE|NASDAQ|Nasdaq|AMEX)"
                     r"\s*:\s*\$?([A-Z]{1,5}(?:\.[A-Z])?)\b"
                     r"|\bticker\s*:?\s*\$?([A-Z]{1,5}(?:\.[A-Z])?)\b")


def ticker_named(subject: str) -> str:
    """The ticker a subject names with its exchange, or ""."""
    found = _TICKER.search(subject or "")
    return (found.group(1) or found.group(2) or "").upper() if found else ""


#: symbol -> {"data": the quote (`c`, `pc`, `dp`, `t`), "is_open": the session
#: then, "at": when swept}. Written by the story sweep
#: (`story_sources.TiingoSignals`) for the watchlist only - never the whole
#: market - and read by `tiingo.TiingoSource.fetch` (§267).
QUOTES: dict = {}


def _keep_market(kind: str, symbol: str, body: dict, at: float) -> None:
    """Keep a stock page's figures in Atlas beside the matchup pages' (§902,
    `matchup_store`): written behind memory, never awaited, nothing where
    the store is off."""
    try:
        import matchup_store

        matchup_store.save(kind, symbol.upper(), body, at)
    except Exception:  # noqa: BLE001 - keeping is never the sweep's cost
        pass


def remember_quote(symbol: str, data: dict, is_open: Optional[bool],
                   now: Optional[float] = None) -> None:
    if not symbol or not data or data.get("c") in (None, 0):
        return
    held = {"data": dict(data), "is_open": is_open,
            "at": time.time() if now is None else now}
    QUOTES[symbol.upper()] = held
    _keep_market("quote", symbol, held, held["at"])


def swept_quote(symbol: str) -> Optional[dict]:
    """The sweep's quote for `symbol`, if it took one. Freshness is the
    caller's check (`LiveFacts.is_fresh`), on the quote's own time."""
    return QUOTES.get((symbol or "").upper())


#: symbol -> {"closes": [[unix time, close], ...] oldest first, "day": the UTC
#: day they were read, "intraday": [[unix time, price], ...] oldest first,
#: "intraday_day": the UTC day that was last asked}. A stock page's chart
#: (§887, §892), read by the markets sweep (`story_sources.TiingoSignals.
#: collect`): the closes once a day per followed company, the in-day line
#: when the sweep's own price is newer than its last point.
HISTORY: dict = {}

#: The market's clock: a session's day is New York's, not UTC's (§892).
MARKET_ZONE = "America/New_York"

#: The ranges a stock page offers, in the order it draws them (§892, the
#: owner 12.14.26: "choose to see the last day, week, month, or 6 months").
CHART_RANGES = ("1D", "1W", "1M", "6M")

#: The 1W line's step: the in-day five-minute line thinned to half hours.
WEEK_STEP_SECONDS = 1800

#: How much newer than the in-day line's last point the sweep's price must
#: be before the line is asked again: a quarter hour of trading not drawn.
INTRADAY_LAG_SECONDS = 900


def _entry(symbol: str) -> dict:
    return HISTORY.setdefault((symbol or "").upper(), {})


def remember_history(symbol: str, closes: list, now: Optional[float] = None) -> None:
    now = time.time() if now is None else now
    entry = _entry(symbol)
    entry.update({
        "closes": [list(p) for p in closes or []],
        "day": time.strftime("%Y-%m-%d", time.gmtime(now))})
    _keep_market("stock", symbol, entry, now)


def remember_intraday(symbol: str, points: list, now: Optional[float] = None) -> None:
    now = time.time() if now is None else now
    entry = _entry(symbol)
    if points or not entry.get("intraday"):
        entry["intraday"] = [list(p) for p in points or []]
    entry["intraday_day"] = time.strftime("%Y-%m-%d", time.gmtime(now))
    _keep_market("stock", symbol, entry, now)


def restore_market(found: list) -> int:
    """Put kept stock lines and quotes back in memory (§902): `(kind, key,
    body, at)` rows from `matchup_store`. Memory's own newer copy wins,
    line by line - the closes by the day they were read, the in-day line
    by its last bar, a quote by its trade time. Returns how many."""
    put = 0
    for kind, key, body, _at in found:
        try:
            symbol = str(key or "").upper()
            if not symbol or not isinstance(body, dict):
                continue
            if kind == "quote":
                mine = QUOTES.get(symbol)
                theirs = float((body.get("data") or {}).get("t") or 0)
                if mine and float((mine.get("data") or {}).get("t") or 0) >= theirs:
                    continue
                if (body.get("data") or {}).get("c") in (None, 0):
                    continue
                QUOTES[symbol] = body
                put += 1
            elif kind == "stock":
                entry = _entry(symbol)
                took = False
                if body.get("closes") and (body.get("day") or "") > (entry.get("day") or "") \
                        or (body.get("closes") and not entry.get("closes")):
                    entry["closes"], entry["day"] = body["closes"], body.get("day")
                    took = True
                theirs = body.get("intraday") or []
                mine = entry.get("intraday") or []
                if theirs and (not mine or theirs[-1][0] > mine[-1][0]):
                    entry["intraday"] = theirs
                    entry["intraday_day"] = body.get("intraday_day")
                    took = True
                elif not mine and (body.get("intraday_day") or "") > (entry.get("intraday_day") or ""):
                    # An empty read today stays asked: not asked again.
                    entry["intraday_day"] = body.get("intraday_day")
                put += took
        except Exception:  # noqa: BLE001 - one bad row is skipped
            continue
    return put


def restore_market_from_store(now: Optional[float] = None) -> int:
    """The boot's read (in a thread): every kept stock line and quote still
    current at `now` (the clock; a test passes its own, §919)."""
    import matchup_store

    if not matchup_store.active(markets=True):
        return 0
    matchup_store.ensure_indexes()
    return restore_market(matchup_store.load_all(now=now, kinds=matchup_store.MARKET_KINDS))


def restore_symbol(symbol: str) -> int:
    """A stock page memory holds no chart for: that company, from Atlas."""
    import matchup_store

    if not matchup_store.active(markets=True):
        return 0
    return restore_market(matchup_store.load_symbol(symbol))


def history_read_today(symbol: str, now: Optional[float] = None) -> bool:
    now = time.time() if now is None else now
    held = HISTORY.get((symbol or "").upper())
    return bool(held) and bool(held.get("day")) \
        and held.get("day") == time.strftime("%Y-%m-%d", time.gmtime(now))


def intraday_due(symbol: str, now: Optional[float] = None) -> bool:
    """Whether the sweep should ask for `symbol`'s in-day line (§892): never
    read, or the sweep's own price is more than `INTRADAY_LAG_SECONDS` past
    its last point - trading the line has not drawn. A read that came back
    empty is not asked again that UTC day, so a plan without the endpoint
    costs one request a day, not one a sweep."""
    now = time.time() if now is None else now
    held = HISTORY.get((symbol or "").upper()) or {}
    points = held.get("intraday") or []
    today = time.strftime("%Y-%m-%d", time.gmtime(now))
    if not points:
        return held.get("intraday_day") != today
    stamp = ((QUOTES.get((symbol or "").upper()) or {}).get("data") or {}).get("t")
    try:
        return float(stamp) > points[-1][0] + INTRADAY_LAG_SECONDS
    except (TypeError, ValueError):
        return held.get("intraday_day") != today


def intraday_last(symbol: str) -> float:
    """When `symbol`'s in-day line ends, 0 when there is none: the sweep
    reads the oldest lines first."""
    points = (HISTORY.get((symbol or "").upper()) or {}).get("intraday") or []
    return float(points[-1][0]) if points else 0.0


def _market_day(stamp: float):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.fromtimestamp(float(stamp), ZoneInfo(MARKET_ZONE)).date()


def _ends_at_shown(points: list, held: Optional[dict]) -> list:
    """The line, ending at the price the card shows: added when newer than
    the last point, put in its place when it is that same bar's moment."""
    data = (held or {}).get("data") or {}
    price, stamp = data.get("c"), data.get("t")
    if not (points and price and stamp):
        return points
    if float(stamp) > points[-1][0]:
        return points + [[int(float(stamp)), float(price)]]
    if float(stamp) >= points[-1][0] - 300:
        return points[:-1] + [[points[-1][0], float(price)]]
    return points


def chart_closes(symbol: str, held: Optional[dict] = None) -> list:
    """The page's daily line: the closes held (six months, §892), and the
    price the card shows as its last point when it is newer than the last
    close - so the chart ends where the header's figure is."""
    closes = [list(p) for p in (HISTORY.get((symbol or "").upper()) or {}).get("closes") or []]
    data = (held or {}).get("data") or {}
    price, stamp = data.get("c"), data.get("t")
    if price and stamp:
        same_day = closes and time.strftime("%Y-%m-%d", time.gmtime(closes[-1][0])) \
            == time.strftime("%Y-%m-%d", time.gmtime(float(stamp)))
        if same_day:
            closes[-1] = [int(stamp), float(price)]
        elif not closes or float(stamp) > closes[-1][0]:
            closes.append([int(stamp), float(price)])
    return closes


def month_closes(closes: list) -> list:
    """The last month of a daily line: `closes` on a stock page as §887
    drew it, kept for every installed client (`rule:old-clients`)."""
    if not closes:
        return []
    start = closes[-1][0] - 31 * 86400
    return [p for p in closes if p[0] >= start]


def chart_ranges(symbol: str, held: Optional[dict] = None) -> dict:
    """A stock page's four lines (§892): `{"1D"|"1W"|"1M"|"6M": {"points":
    [[unix time, price], ...], "base": price}}`. `base` is what the range's
    change is measured from: the previous close for the day (as the card's
    move is), else the line's first point. The day and week come from the
    in-day line, and only while it reaches the session the card's price is
    from - a line of yesterday under today's price would be a wrong picture,
    so the page offers only the ranges it has. Fewer than two points: left
    out."""
    out: dict = {}
    entry = HISTORY.get((symbol or "").upper()) or {}
    data = (held or {}).get("data") or {}
    intra = [list(p) for p in entry.get("intraday") or []]
    if intra:
        last_day = _market_day(intra[-1][0])
        shown = data.get("c") and data.get("t")
        if not shown or _market_day(float(data["t"])) == last_day:
            day = _ends_at_shown([p for p in intra if _market_day(p[0]) == last_day], held)
            sessions = sorted({_market_day(p[0]) for p in intra})[-5:]
            week = [p for i, p in enumerate(intra) if _market_day(p[0]) in sessions
                    and (p[0] % WEEK_STEP_SECONDS == 0 or i == len(intra) - 1
                         or _market_day(intra[i + 1][0]) != _market_day(p[0]))]
            week = _ends_at_shown(week, held)
            prev = data.get("pc")
            out["1D"] = {"points": day,
                         "base": float(prev) if shown and prev else (day[0][1] if day else 0)}
            out["1W"] = {"points": week, "base": week[0][1] if week else 0}
    daily = chart_closes(symbol, held)
    month = month_closes(daily)
    out["1M"] = {"points": month, "base": month[0][1] if month else 0}
    # Six months only once the closes reach past the month: right after a
    # restart or §887's 31-day read, 6M would be 1M again.
    if daily and daily[-1][0] - daily[0][0] > 45 * 86400:
        out["6M"] = {"points": daily, "base": daily[0][1]}
    return {k: out[k] for k in CHART_RANGES if k in out and len(out[k]["points"]) >= 2}


def usable_sweep(held: Optional[dict], now: Optional[float] = None) -> bool:
    """Whether a swept quote may stand in for a live one at all (§267).

    It needs its own trade time - without one `to_facts` would date it now
    and it would never age - a session the sweep could read, and a sweep no
    older than two of its own intervals: a Friday close kept through a
    weekend of failed sweeps is not what "the session has not changed"
    vouches for on Monday evening.
    """
    if not held or held.get("is_open") is None:
        return False
    if not (held.get("data") or {}).get("t"):
        return False
    now = time.time() if now is None else now
    limit = 2 * float(settings.stories_markets_interval_seconds)
    return now - float(held.get("at") or 0.0) <= limit


#: How old a followed company's last swept price may be and still stand on
#: its card as "the last close" (12.1.26 packet). Four days covers a long
#: weekend of a closed market; past that the card is gone.
SHOWN_CLOSE_SECONDS = 4 * 86400.0


def shown_quote(held: Optional[dict], now: Optional[float] = None) -> Optional[dict]:
    """A followed company's price as its card shows it **at all times**
    (12.1.26 packet, the owner: "I want the stocks to display on dailyFAM
    and myFAM at all times").

    A sweep `usable_sweep` stands behind is shown as it is. Past that - the
    market closed for the night or the weekend, a sweep missed - the last
    price the sweep read is still shown, but only ever **as a close, with
    its day** (`stale`; "Fri close" on the card), never as a live price, and
    only up to `SHOWN_CLOSE_SECONDS` after its own trade time. A card
    reports; it is never evidence for an episode (`usable_sweep` still
    governs that)."""
    now = time.time() if now is None else now
    if usable_sweep(held, now):
        return held
    if not held:
        return None
    data = held.get("data") or {}
    stamp = data.get("t")
    if not stamp or data.get("c") in (None, 0) or data.get("dp") is None:
        return None
    try:
        stamp = float(stamp)
    except (TypeError, ValueError):
        return None
    if now - stamp > SHOWN_CLOSE_SECONDS:
        return None
    return dict(held, is_open=False, stale=True)


class MarketsSource(LiveSource):
    """A markets provider's sentences (`tiingo.TiingoSource` is the one).

    A quote arrives in one shape - `c` the price, `pc` the previous close,
    `dp` the day's move in percent, `t` its time - and is said by the
    session it was taken in, because the fact changes with it: a price
    pulled at 3am is not what something "is trading at", it is where it
    closed. Saying the first when you mean the second is a small lie that a
    listener catches immediately. `delayed_seconds` makes the prompt say a
    late price is late.
    """

    domain = "markets"
    delayed_seconds = 0.0

    def to_facts(self, data: dict, entity: Entity,
                 is_open: Optional[bool] = None) -> Optional[LiveFacts]:
        price = (data or {}).get("c")
        if price in (None, 0):
            return None

        # The sentence changes with the session, because the fact does. A
        # closing price described as "is trading at" is a small lie a listener
        # catches instantly.
        if is_open is True:
            said = [f"{entity.label} is trading at {price:.2f}."]
        elif is_open is False:
            said = [f"{entity.label} closed at {price:.2f}."]
        else:
            said = [f"{entity.label} was most recently at {price:.2f}."]

        change = (data or {}).get("dp")
        if change is not None:
            way = "up" if change >= 0 else "down"
            said.append(f"That is {way} about {abs(change):.1f} percent on the day.")

        stamp = (data or {}).get("t")
        when = (datetime.fromtimestamp(stamp, tz=timezone.utc)
                if isinstance(stamp, (int, float)) and stamp
                else datetime.now(timezone.utc))
        # A quote is a price, not an event. `unknown` is the honest status and
        # is what stops a market question being answered as a result.
        return LiveFacts(domain="markets", source=self.name, as_of=when,
                         facts=said, status=live_facts.UNKNOWN, entity=entity,
                         delayed_seconds=self.delayed_seconds,
                         # Only a session known closed (§267); an unknown
                         # session keeps the open-market hour.
                         market_closed=is_open is False)


class PolymarketSource(LiveSource):
    """Polymarket. Forecasts - and **never** results.

    The broadest single live integration available: one keyless endpoint
    spanning elections, sport, economics and geopolitics. What it returns is
    what people are *betting*, which is why every fact carries
    `kind="prediction-market"` and why `status` is always `unknown`.

    **The rule that keeps it safe**, and the one somebody will be tempted to
    break: a market price may never close an outcome-dependent question. A
    live in-game win-probability line moves with the score, so it reads like
    the score - *"Chiefs at 94%, so they must be winning"* - and that
    inference is exactly PROBLEMS.md §88 coming back through a side door.
    `unknown` is what forbids it, structurally, rather than by asking nicely.

    **Asked for every question that turns on an outcome** (§211), not only
    elections: `live_facts.forecast` asks it beside the live lookup whenever
    EI says the answer is `outcome_dependent` - a Fed decision, a final, a
    war, a ruling. And it **searches** for the question's subject
    (`/public-search`) rather than scanning the twenty most-traded markets for
    a shared word, which is why it used to match almost nothing.
    """

    name = "Polymarket"
    domain = "elections"
    cost_per_call = 0.0
    delayed_seconds = 0.0
    #: `live_facts.forecast` asks the sources that say this (§211).
    forecasts = True
    #: Markets read out per event: the likeliest few, never the whole board.
    MAX_MARKETS = 3

    def diagnose(self) -> tuple[bool, str]:
        if not settings.polymarket_base:
            return False, "POLYMARKET_BASE is empty"
        return True, "Polymarket public API, keyless (not verified from this machine)"

    async def verify(self) -> tuple[bool, str]:
        try:
            data = await _json(f"{settings.polymarket_base}/markets", {},
                               {"limit": 1, "closed": "false"},
                               settings.live_timeout_seconds)
        except Exception as exc:  # noqa: BLE001
            return False, f"Polymarket did not answer: {type(exc).__name__}: {exc}"
        if not data:
            return False, "Polymarket answered but returned nothing"
        return True, "Polymarket answered"

    async def resolve(self, brief) -> Optional[Entity]:
        wanted = market_words(brief)
        if not wanted:
            return None
        try:
            data = await _json(f"{settings.polymarket_base}/public-search", {},
                               {"q": " ".join(wanted[:6]), "limit_per_type": 10,
                                "events_status": "active",
                                "keep_closed_markets": 0},
                               settings.live_timeout_seconds)
            events = data.get("events") if isinstance(data, dict) else None
        except ProviderHTTPError as exc:
            # Search is the better half; a deployment whose host has no search
            # still gets the old scan rather than nothing. Logged, so a
            # search that quietly stopped working is seen.
            log.info("polymarket: search refused (%s); scanning the busiest "
                     "markets instead", exc.status)
            events = None
        if events is not None:
            best = _best_match(
                ((e, " ".join([str(e.get("title") or "")]
                              + [str(m.get("question") or "")
                                 for m in (e.get("markets") or [])
                                 if isinstance(m, dict)]),
                  _as_float(e.get("volume")) or 0.0)
                 for e in events if isinstance(e, dict)
                 and not e.get("closed") and _open_markets(e)),
                wanted)
            if best is None or not best.get("id"):
                return None
            return Entity(domain=self.domain, provider=self.name,
                          id=f"event:{best['id']}",
                          label=str(best.get("title") or "")[:120])
        data = await _json(f"{settings.polymarket_base}/markets", {},
                           {"limit": 100, "closed": "false", "order": "volume24hr",
                            "ascending": "false"},
                           settings.live_timeout_seconds)
        best = _best_match(
            ((m, str(m.get("question") or ""), _as_float(m.get("volume")) or 0.0)
             for m in (data if isinstance(data, list) else [])
             if isinstance(m, dict)),
            wanted)
        if best is None:
            return None
        return Entity(domain=self.domain, provider=self.name,
                      id=str(best.get("id") or best.get("conditionId") or ""),
                      label=str(best.get("question") or "")[:120])

    async def fetch(self, entity: Entity) -> Optional[LiveFacts]:
        if entity.id.startswith("event:"):
            data = await _json(
                f"{settings.polymarket_base}/events/{entity.id[len('event:'):]}",
                {}, {}, settings.live_timeout_seconds)
        else:
            data = await _json(f"{settings.polymarket_base}/markets/{entity.id}",
                               {}, {}, settings.live_timeout_seconds)
        return self.to_facts(data, entity)

    def to_facts(self, row: dict, entity: Entity) -> Optional[LiveFacts]:
        row = row or {}
        if isinstance(row.get("markets"), list):
            said = self._event_lines(row, entity)
        else:
            said = self._market_lines(row, entity)
        if not said:
            return None
        said.append("That is what people are betting, not a reported result.")
        volume = row.get("volume")
        if volume:
            amount = _as_float(volume)
            said.append("There is real money behind it - about "
                        + (f"{amount:,.0f} dollars" if amount else str(volume))
                        + " traded.")
        return LiveFacts(
            domain=self.domain, source=self.name,
            as_of=datetime.now(timezone.utc), facts=said,
            # Always unknown. A market never establishes that anything
            # happened, and `unknown` is what structurally forbids a result.
            status=live_facts.UNKNOWN, entity=entity,
            kind=live_facts.PREDICTION_MARKET)

    def _market_lines(self, row: dict, entity: Entity) -> list:
        price = market_price(row)
        if price is None:
            return []
        return [f"On prediction markets, {entity.label} is trading around "
                f"{_percent(price)} percent."]

    def _event_lines(self, event: dict, entity: Entity) -> list:
        """An event is several markets - "Fed decision in December" is one
        market per outcome. The likeliest few, each with what it asks."""
        priced = []
        for market in _open_markets(event):
            outcomes = _listed(market.get("outcomes"))
            prices = _listed(market.get("outcomePrices"))
            label = str(market.get("groupItemTitle") or market.get("question") or "").strip()
            if (len(outcomes) == 2 and len(prices) == 2
                    and [o.lower() for o in outcomes] != ["yes", "no"]):
                # A head-to-head market names its two sides.
                try:
                    split = [(str(o), float(p)) for o, p in zip(outcomes, prices)]
                except (TypeError, ValueError):
                    continue
                split.sort(key=lambda pair: -pair[1])
                priced.append((split[0][1], f"{label}: {split[0][0]} around "
                               f"{_percent(split[0][1])} percent, {split[1][0]} "
                               f"around {_percent(split[1][1])} percent"))
                continue
            price = market_price(market)
            if price is not None and label:
                priced.append((price, f"{label}: around {_percent(price)} percent"))
        if not priced:
            return []
        priced.sort(key=lambda pair: -pair[0])
        title = str(event.get("title") or entity.label or "").strip()
        return [f"On Polymarket, \"{title}\" - " + "; ".join(
            text for _p, text in priced[:self.MAX_MARKETS]) + "."]


#: Words that say nothing about which market a question is about.
_MARKET_STOPWORDS = frozenset("""
will what when where which while about after again against before being does
doing from have having into more most much other over same some than that their
them then there these they this those through under until very were what with
would could should next last latest news today week year happen happening
going expected chance odds market markets prediction predictions
""".split())


def subject_words(subject: str, short_forms: bool = False) -> list:
    """A brief's subject as the words a market would be named by.

    `short_forms` is for EI's `forecast_query` (§320), which is written in a
    market's own short forms: a three-letter word is kept when it is written
    as one - "Fed", "GOP", "NYC" - and never a lowercase "win" or "the",
    which every market shares and which let a market about another race
    pass `_best_match` (review, §320). Otherwise a three-letter word is more
    often noise than a name."""
    out: list = []
    for token in re.findall(r"[^\W_]+", subject or ""):
        word = token.lower()
        short = (short_forms and len(word) == 3 and token[:1].isupper()
                 and word not in _SHORT_STOPWORDS)
        if (len(word) > 3 or short) and word not in _MARKET_STOPWORDS \
                and word not in out:
            out.append(word)
    return out


#: Capitalised three-letter words that are still not names: a forecast query
#: can open with one ("The", "Who").
_SHORT_STOPWORDS = frozenset("the who and for will win get not are can how".split())


def market_words(brief) -> list:
    """What Polymarket is searched with (§320): EI's market-style title
    first, then the name the catalogues resolve (`live_route.entity_of`).
    A degraded brief has no title, and searches the name as before."""
    words = subject_words(getattr(brief, "forecast_query", "") or "",
                          short_forms=True)
    words += [w for w in subject_words(live_route.entity_of(brief))
              if w not in words]
    return words


def _best_match(candidates, wanted: list):
    """The candidate whose text shares the most of `wanted`, then the most
    traded - and only one that shares at least two words when the subject has
    two. One shared word is a namesake: "Eagles" alone matches every Eagles
    market and the wrong Eagles."""
    need = min(2, len(wanted))
    best = None
    best_key = None
    for item, text, volume in candidates:
        lowered = text.lower()
        hits = sum(1 for w in wanted if re.search(rf"\b{re.escape(w)}", lowered))
        if hits < need:
            continue
        key = (hits, volume)
        if best_key is None or key > best_key:
            best, best_key = item, key
    return best


def _listed(value) -> list:
    """Gamma sends `outcomes` and `outcomePrices` as JSON *strings*."""
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip().startswith("["):
        try:
            parsed = json.loads(value)
        except ValueError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def _open_markets(event: dict) -> list:
    return [m for m in (event.get("markets") or [])
            if isinstance(m, dict) and not m.get("closed")
            and m.get("active", True) is not False]


def market_price(row: dict) -> Optional[float]:
    """The YES price of one market, 0-1, or None."""
    outcomes = [str(o).lower() for o in _listed(row.get("outcomes"))]
    prices = _listed(row.get("outcomePrices"))
    if prices:
        index = outcomes.index("yes") if "yes" in outcomes else 0
        try:
            return float(prices[index])
        except (TypeError, ValueError, IndexError):
            pass
    for field_name in ("bestBid", "lastTradePrice", "outcomePrices"):
        value = (row or {}).get(field_name)
        if isinstance(value, list) and value:
            value = value[0]
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return None


def _percent(price: float) -> int:
    return max(0, min(100, round(price * 100)))


def _as_float(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class _QuoteOnlyElections(LiveSource):
    """AP Elections and Decision Desk HQ: named, and priced by quote only.

    Neither publishes API pricing - both are sales-gated - so there is no
    endpoint here to write against and guessing one would be worse than
    nothing. What this does is make the gap *visible*, with the thing a person
    would have to do to close it, rather than leaving elections looking like a
    domain nobody thought about.
    """

    domain = "elections"

    def __init__(self, name: str, needs: str) -> None:
        self.name = name
        self._needs = needs

    def diagnose(self) -> tuple[bool, str]:
        return False, (f"{self.name} is not implemented: it is sales-gated with "
                       f"no public pricing or open endpoint. Needs: {self._needs}")

    async def verify(self) -> tuple[bool, str]:
        return False, self.diagnose()[1]

    async def resolve(self, brief) -> Optional[Entity]:
        return None

    async def fetch(self, entity: Entity) -> Optional[LiveFacts]:
        return None


def _balldontlie_scores():
    import balldontlie
    import balldontlie_scores

    return balldontlie_scores.ScoreBoard(client=balldontlie.shared_client())


def _tiingo():
    import tiingo

    return tiingo.TiingoSource()


BUILDERS["sports"]["balldontlie"] = _balldontlie_scores
BUILDERS["markets"]["tiingo"] = _tiingo
BUILDERS["elections"]["polymarket"] = PolymarketSource
BUILDERS["elections"]["ap"] = lambda: _QuoteOnlyElections(
    "AP Elections", "a contract with the Associated Press and their API guide")
BUILDERS["elections"]["ddhq"] = lambda: _QuoteOnlyElections(
    "Decision Desk HQ", "a subscription agreement with DDHQ and an API key")
