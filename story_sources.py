"""The four live sources behind myFAM's story pool.

    GDELT        what the world's press is writing about   (keyless)
    Tiingo       what moved in the market today            (paid key)
    Polymarket   what people are betting on                (keyless)
    BALLDONTLIE  what is being played today                (flat-rate key;
                 `balldontlie_scores.make_signals`, §277, §280)

Each one answers "what should FAM offer today" from a different direction, and
the four together are what stop the browse page being four rows of the same
corner of the world.

What a source may return, and what it may not
---------------------------------------------
A `Signal` is a **measurement**, never a report. Coverage volume, a traded
price, a betting line, a fixture on today's card: all things that are true
whatever happens next. **No source puts a result in an `observation` for the
composer to write into a title** - because a title is written once and read
for hours, and a result in it becomes a result on a tile long after it
stopped being true. PROBLEMS.md §88 is what that costs.

**One exception, and it is not in the title** (§135, at the owner's
direction). The sports sweep passes the score on now, as `Signal.live_line`: a line
written in code from the scoreboard on every sweep, drawn beside the tile and
never composed into it. A score that is re-read every fourteen minutes and
says how old it is is a different thing from a score frozen into a sentence.

GDELT is no longer a list of themes. It finds the actual stories - headlines
grouped by `news_clusters` - worldwide and in each region's press, and counts
the outlets running each. That count is what Trending ranks on, and
`stories.corroborate` lends it to a game, a price or a market the press is
also running, so the row is ranked on everything FAM knows rather than on
each feed alone.

Why these four and not a news API
---------------------------------
Between them they are keyless, free-tier or flat-rate, so a refresh that
serves every listener costs approximately nothing, which is what makes the
whole shared-pool design work (`stories.py` has the arithmetic). A
per-article news API priced per request would put the browse page's inventory
on a meter, and an inventory on a meter is one that gets refreshed less often
than it should.

Not verified against the live services
--------------------------------------
The build container's egress proxy blocks these hosts, so every shape below is
written from the documented APIs and exercised against recorded payloads in
`tests/test_story_sources.py`. **Nothing here has made a real request.** Run
`python tools/verify_live.py` somewhere with network before believing it
works - "a key is set" is not "the key works" (PROBLEMS.md §52).
"""
from __future__ import annotations

import asyncio
import logging
import re
import math
from dataclasses import replace
from datetime import datetime, timezone
from typing import Optional

import stories
from config import settings

log = logging.getLogger(__name__)


async def _json(url: str, headers: dict, params: dict, timeout: float):
    # The live providers' helper, so an HTTP error here carries no URL and
    # therefore no key either (§144).
    import live_sources

    return await live_sources._json(url, headers, params, timeout)


def _tags(text: str, *extra: str) -> tuple:
    """Facets for a signal, in the vocabulary the rest of the feed reasons in.

    Imported here rather than at module scope because `topics` imports
    `stories`, which imports this - the cycle only bites at import time, and a
    function-level import is the cheapest way to keep the dependency pointing
    one way. The keyword map is deliberately the same dumb one the bank uses:
    a wrong tag costs one mediocre recommendation, and a model call to
    classify each signal would cost more than the tile is worth.
    """
    import topics

    found = set(topics.tags_for_text(text))
    for tag in extra:
        if tag:
            found.add(tag)
            found.add(topics.facet_of(tag))
    return tuple(sorted(found))


def _in_field(tags: tuple, facet: str) -> tuple:
    """Only the tags filed under `facet` (§187)."""
    import topics

    return tuple(t for t in tags if topics._root_facet(t) == facet)


# --------------------------------------------------------------------------
# GDELT - what the press is writing about
# --------------------------------------------------------------------------
class GdeltSignals(stories.StorySource):
    """The stories the world's press is running, worldwide and region by region.

    **Stories, not themes** (§135). This used to emit one signal per GKG
    theme - "inflation", "sport", "the stock market" - with the leading
    headlines pasted under it, so the Trending row was fifteen subjects that
    are always being written about and read the same every day. Now it reads
    the articles and finds the stories in them:

    1. **Which themes are hot** - `gdelt.volume_for` over `gdelt.THEMES`,
       counted over every article in GDELT's export files. It decides where
       the worldwide sample is drawn from.
    2. **What is being run** - `gdelt.discover`: the recent articles (read
       from the export copy on disk, §211 - never GDELT's search API) under
       the hottest themes (the worldwide sample) and under each region's own
       press (`geography.GDELT_SOURCES`), a few hundred headlines in all.
    3. **Which of them are one story** - `news_clusters.cluster` groups
       headlines that share their people, places and organisations, and
       counts the **distinct outlets** running each group. That count is the
       story's popularity, and it is what Trending ranks on.

    Geography comes with it for free: every article carries its publisher's
    country, so a story knows whether the whole world is running it or one
    region's press is - `geography.scope_for`. A story found only in one
    region's sweep keeps that region when its rows carry no country.

    **Every region gets a voice.** The worldwide sample is dominated by the
    largest newsrooms, so a region's top stories are guaranteed places before
    the rest are filled by popularity - otherwise "trending regionally" would
    be whichever region publishes most in English.

    Identity is by fingerprint, not by headline: a story's leading headline
    changes between sweeps, and `stories._adopt_identity` matches it to the
    tile it already has.
    """

    name = "GDELT"
    domain = stories.ATTENTION
    cost_per_refresh = 0.0
    #: Since §211 a sweep reads GDELT's export copy on disk and sends GDELT
    #: nothing, so this floor is about how fast news moves and what composing
    #: costs (§156), not GDELT's limit: `STORIES_NEWS_INTERVAL_SECONDS` (two
    #: hours), never under ten minutes.
    @property
    def min_interval_seconds(self) -> float:
        return max(600.0, float(settings.stories_news_interval_seconds))
    #: Room for the world and every region, rather than one provider's eight.
    max_signals = 32
    #: Local reads; a minute is generous.
    timeout_seconds = 60.0

    #: How many of the hottest themes the worldwide sample is drawn from.
    HOT_THEMES = 8
    #: How far back a trending story may have been published.
    WINDOW_HOURS = 12
    #: Articles read per selector. What clustering and the country split
    #: measure.
    ARTICLES_PER_QUERY = 75
    #: Places guaranteed to each region's own top stories.
    PER_REGION = 2
    #: Headlines quoted to the composer per story.
    HEADLINES_PER_STORY = 4

    def diagnose(self) -> tuple[bool, str]:
        import gdelt

        ok, why = gdelt.available()
        if not ok:
            return False, f"GDELT is switched off ({why})"
        return True, "GDELT export files, keyless; read from the copy on disk"

    def idle(self, now: float) -> str:
        """Nothing to read until the first export file has landed (§211) -
        said as a skip, so the source is asked again next tick rather than
        stamped as swept for two hours on an empty copy after a boot."""
        import gdelt

        try:
            if not gdelt.exists() or not gdelt.store().newest():
                return "waiting for GDELT's first export file"
        except Exception:  # noqa: BLE001 - asking is better than not
            return ""
        return ""

    async def verify(self) -> tuple[bool, str]:
        import gdelt

        return await gdelt.GdeltTrendingSource().verify()

    async def hot_themes(self, timeout: float = 0.0) -> list:
        import gdelt

        async def measure(theme: str):
            try:
                return theme, await gdelt.volume_for(theme, timeout)
            except Exception as exc:  # noqa: BLE001 - one theme must not sink the sweep
                log.debug("stories/gdelt: theme %s failed: %s", theme, exc)
                return theme, -1.0

        measured = [row for row in await asyncio.gather(
            *(measure(theme) for theme, _subject in gdelt.THEMES)) if row[1] > 0]
        measured.sort(key=lambda row: (-row[1], row[0]))
        return [theme for theme, _v in measured[:self.HOT_THEMES]]

    async def collect(self, limit: int) -> list:
        import gdelt
        import geography
        import news_clusters

        timeout = float(self.timeout_seconds)
        themes = await self.hot_themes(timeout)
        articles, scope_of, (failed, asked) = await gdelt.discover(
            themes, timeout, hours=self.WINDOW_HOURS,
            per_query=self.ARTICLES_PER_QUERY)
        if asked and failed == asked:
            # Every request failed: an outage, which `collect` must raise so
            # the report says so, rather than a quiet day with no news.
            raise RuntimeError(f"all {asked} GDELT requests failed - the export "
                               f"copy is empty or stale")
        # Off the event loop (§798): clustering a sweep's articles and
        # filing each story's tags is seconds of processor, and on the loop
        # every listener's request waited for it.
        groups = await asyncio.to_thread(news_clusters.cluster, articles,
                                         scope_of=scope_of)
        if not groups:
            return []

        now = datetime.now(timezone.utc)
        signals = await asyncio.to_thread(
            lambda: [self._signal(g, now) for g in groups])
        # Popularity, log-scaled so the one story every outlet is running
        # does not flatten the rest of the row to nothing.
        peak = math.log1p(max(s.coverage for s in signals) or 1)
        signals = [replace(s, strength=round(min(1.0, math.log1p(s.coverage) / peak), 3))
                   for s in signals]

        def home(signal) -> str:
            """The region a story belongs to, or "world"."""
            scope, key, _label = geography.scope_for(signal.countries,
                                                      signal.region_hint)
            if scope == geography.WORLD:
                return geography.WORLD
            return key if scope == "region" else geography.REGION_OF.get(key, "")

        chosen: list = []
        seen: set = set()
        for region in geography.REGIONS:
            for signal in [s for s in signals if home(s) == region][:self.PER_REGION]:
                seen.add(signal.subject)
                chosen.append(signal)
        for signal in signals:
            if len(chosen) >= limit:
                break
            if signal.subject not in seen:
                seen.add(signal.subject)
                chosen.append(signal)
        chosen.sort(key=lambda s: (-s.coverage, s.subject))
        return chosen[:limit]

    def _signal(self, group, now: datetime) -> "stories.Signal":
        headline = group.headline()
        titles = [headline] + [t for t in group.titles if t != headline]
        region = group.main_scope()
        countries = stories.country_shares(group.countries)
        said = (f"{group.outlets} different outlets"
                + (f" in {len({c for c, _s in countries})} countries" if countries else "")
                + f" have run this in the last {self.WINDOW_HOURS} hours. "
                + "What they are saying: "
                + "; ".join(t[:120] for t in titles[:self.HEADLINES_PER_STORY]))
        subject = headline[:140]
        return stories.Signal(
            subject=subject,
            observation=said,
            domain=self.domain,
            source=self.name,
            tags=_tags(" ".join(titles[:3])),
            strength=0.5,
            as_of=now,
            url=group.urls[0] if group.urls else "",
            urls=tuple(group.urls[:stories.MAX_STORY_URLS]),
            # An outlet count and headlines from the export copy: the one
            # observation fit to be evidence on a tap (§267).
            measured=True,
            countries=countries,
            keywords=group.keywords(),
            coverage=group.outlets,
            region_hint="" if region in ("", "world") else region,
            suggested_query=f"{subject}: what is happening and why it matters",
            suggested_angle=f"Running across {group.outlets} outlets right now",
        )


class TrendingRegistrySignals(stories.StorySource):
    """Whatever `TRENDING_SOURCE` installed, as attention signals.

    The Trending row shipped with its own small registry (`trending.py`),
    which is where `TRENDING_SOURCE=fake` lives and where a future feed would
    be added. Rather than deprecate it - and lose the fake the demo and the
    preview both use - the pool reads it as one more source.

    One refresh of the pool is one refresh of that registry, so nothing is
    fetched twice, and `trending.cached()` stays exactly as true as it was.
    """

    name = "trending registry"
    domain = stories.ATTENTION
    cost_per_refresh = 0.0

    #: News, so on the slow clock beside GDELT (§156).
    @property
    def min_interval_seconds(self) -> float:
        return float(settings.stories_news_interval_seconds)

    #: Room for a registry source that asks the network. GDELT's no longer
    #: does - it reads the export copy on disk (§211).
    timeout_seconds = 60.0

    def diagnose(self) -> tuple[bool, str]:
        import trending

        if not settings.trending:
            return False, "TRENDING=0"
        ready = [s for s in trending.sources() if s.available()]
        if not ready:
            return False, ("no world-trending source is configured "
                           "(TRENDING_SOURCE is empty)")
        return True, f"trending registry serving from {ready[0].name}"

    async def verify(self) -> tuple[bool, str]:
        import trending

        for source in trending.sources():
            if source.available():
                return await source.verify()
        return False, self.diagnose()[1]

    async def collect(self, limit: int) -> list:
        import trending

        feed = await trending.refresh(limit)
        if feed.outcome == trending.TIMEOUT:
            raise TimeoutError(feed.detail)
        if feed.outcome == trending.SOURCE_FAILED:
            raise RuntimeError(feed.detail)
        out = []
        for item in feed.items[:limit]:
            # `why_now` is the source's own one-line reason, which is exactly
            # what a signal's observation is. The item's `query` rides along
            # so a templated tile is word for word the row that shipped
            # before the pool existed - a deployment with no model key sees no
            # change at all.
            out.append(stories.Signal(
                subject=item.subject,
                observation=(item.why_now
                             or f"{item.subject} is being widely written about"),
                domain=(stories.PREDICTION
                        if item.kind == trending.PREDICTION_MARKET
                        else stories.ATTENTION),
                source=item.source or self.name,
                tags=tuple(item.tags) or _tags(f"{item.subject} {item.query}"),
                strength=max(0.2, 1.0 - 0.1 * max(0, item.rank - 1)),
                as_of=item.as_of,
                url=item.url,
                suggested_query=item.query,
                suggested_angle=item.why_now,
            ))
        return out


# --------------------------------------------------------------------------
# Tiingo - what moved today
# --------------------------------------------------------------------------
#: The default watchlist, and why it is a list rather than a screen.
#:
#: The honest cheap version of "biggest movers" is to quote a fixed, named
#: set and report the ones that actually moved. A fixed list is also the
#: thing a deployment most obviously wants to change, which is what
#: `MARKETS_WATCHLIST` is for.
#:
#: The names are here so a tile can say "Nvidia" rather than "NVDA". Looking
#: each one up through `/stock/profile2` would be one more request per symbol
#: per sweep to learn something that does not change.
WATCHLIST = {
    "AAPL": "Apple", "MSFT": "Microsoft", "NVDA": "Nvidia",
    "GOOGL": "Alphabet", "AMZN": "Amazon", "META": "Meta",
    "TSLA": "Tesla", "JPM": "JPMorgan", "XOM": "ExxonMobil",
    # The 12.01 packet (§731): Explore's Markets rail holds twenty prices,
    # so the list is long enough to fill it. Still one request a sweep.
    "AVGO": "Broadcom", "AMD": "AMD", "NFLX": "Netflix", "COST": "Costco",
    "WMT": "Walmart", "V": "Visa", "LLY": "Eli Lilly", "DIS": "Disney",
    "BA": "Boeing", "ORCL": "Oracle", "PLTR": "Palantir", "KO": "Coca-Cola",
    "SPY": "the S&P 500", "QQQ": "the Nasdaq 100", "GLD": "the gold price",
}


#: The source a move is filed under when only a follower should hear of it
#: (§715): smaller than the sweep's own threshold, in a company somebody
#: follows. `topics._follows_markets` reads it.
FOLLOWED_ONLY = "Tiingo followed"

def move_line(change: float, big: bool = False) -> str:
    """The line beside a followed company's title: "Up 2.1% today", and
    "Big move · up 7.5% today" past `WATCH_BIG_MOVE_PERCENT`. Tiingo's own
    measurement, never worked out here."""
    way = "Up" if change >= 0 else "Down"
    line = f"{way} {abs(change):.1f}% today"
    return f"Big move \u00b7 {line[0].lower()}{line[1:]}" if big else line


def move_of(line: str) -> float:
    """The signed percent a `move_line` says, or 0."""
    found = re.search(r"\b(up|down) (\d+(?:\.\d+)?)% today\b", line or "", re.I)
    if not found:
        return 0.0
    return float(found.group(2)) * (1 if found.group(1).lower() == "up" else -1)


def _keep_prices(rows: list, is_open, source: str) -> None:
    """The sweep's quotes to the history archive (§315). A quote with no
    price is skipped; its time is the provider's (`t`), else now. Never
    raises."""
    try:
        import history_archive

        kept, prices = [], []
        for symbol, data in rows:
            price = (data or {}).get("c")
            if not price:
                continue
            prices.append(float(price))
            stamp = (data or {}).get("t")
            as_of = (datetime.fromtimestamp(float(stamp), timezone.utc)
                     if isinstance(stamp, (int, float)) and stamp > 0
                     else datetime.now(timezone.utc))
            kept.append(history_archive.swept_price(
                symbol, WATCHLIST.get(symbol, symbol), float(price),
                (data or {}).get("dp"), as_of, is_open, source))
        history_archive.keep_swept(kept)
        # Every quote as a reading of Consuela's series (§397): one per
        # symbol and provider time. `keep_readings` keeps only an approved
        # provider's - Tiingo's, never Finnhub's (decided item 41).
        history_archive.keep_readings([r for r in (
            history_archive.reading_from(dict(record, value=price, unit="USD"))
            for record, price in zip(kept, prices)) if r is not None])
    except Exception as exc:  # noqa: BLE001 - the archive never costs a sweep
        log.warning("sweep prices were not archived: %s", exc)


_HISTORY_LOCK: tuple = (None, None)


def _history_lock() -> asyncio.Lock:
    """One chart round at a time, so the sweep and the chart job never ask
    for the same company twice. One lock per event loop."""
    global _HISTORY_LOCK
    loop = asyncio.get_running_loop()
    if _HISTORY_LOCK[0] is not loop:
        _HISTORY_LOCK = (loop, asyncio.Lock())
    return _HISTORY_LOCK[1]


def stock_history_cap(due: int) -> int:
    """How many chart requests a round may make (§910): `STOCK_HISTORY_PER_SWEEP`
    on Tiingo's free plan, everything due on a paid one; 0 reads none."""
    cap = int(settings.stock_history_per_sweep or 0)
    if cap <= 0:
        return 0
    import tiingo

    return cap if tiingo.plan() == "free" else max(cap, due)


async def fill_charts_forever(source: Optional["TiingoSignals"] = None) -> None:
    """The chart job (§910, the owner 12.14.26: "use the 15-minute job"):
    every `STOCK_CHARTS_SECONDS`, whoever is looking, read whatever a stock
    page lacks - a company with no closes today, a line the sweep's price
    has moved past. Nothing a listener does starts it or reaches Tiingo
    (`rule:sweep-on-demand`); a round with nothing due asks nobody. The
    first round is right after boot, once Atlas has had a moment to put the
    kept lines back, so a new deploy reads only what Atlas did not hold.
    Never raises."""
    source = source or TiingoSignals()
    period = max(60.0, float(settings.stock_charts_seconds))
    await asyncio.sleep(30.0)
    while True:
        try:
            if not source.active():
                await source.read_history(float(settings.live_timeout_seconds))
        except Exception as exc:  # noqa: BLE001 - the next round asks again
            log.warning("stock charts: a round failed: %s", exc)
        await asyncio.sleep(period)


class TiingoSignals(stories.StorySource):
    """The watchlist quoted in one request; a signal for whatever moved.

    **A price is a measurement and never a verdict**, which is the whole
    reason this is safe to put on a tile: "Nvidia is down about six percent
    today" is true regardless of why, and the episode is what finds out why.
    The threshold is what keeps it interesting - a market where nothing moved
    more than a percent has no story in it, and offering one anyway is how a
    browse page fills up with tiles nobody wants.
    """

    name = "Tiingo"
    domain = stories.MARKETS
    cost_per_refresh = 0.0
    #: Two hours since §191, round the clock: large moves are what matter.
    @property
    def min_interval_seconds(self) -> float:
        return float(settings.stories_markets_interval_seconds)

    #: How the observation describes the price's timing.
    timing = "from IEX's last sale"

    def diagnose(self) -> tuple[bool, str]:
        if not settings.tiingo_api_key:
            return False, "TIINGO_API_KEY is not set, so market stories are off"
        if self.active():
            return False, self.active()
        return True, ("TIINGO_API_KEY present: the watchlist in one request "
                      "per sweep (not verified from this machine)")

    async def verify(self) -> tuple[bool, str]:
        import tiingo

        return await tiingo.TiingoSource().verify()

    def watchlist(self) -> list:
        raw = (settings.markets_watchlist or "").strip()
        base = (list(WATCHLIST) if not raw else
                [s.strip().upper() for s in raw.split(",") if s.strip()][:24])
        # And the companies somebody follows (§714): still one request.
        return base + [s for s in self.followed() if s not in base]

    def followed(self) -> dict:
        """`{SYMBOL: label}` for followed companies Tiingo lists
        (`watch.listings`): priced with the watchlist, named as the listener
        named them, so a move in one is a story that says what they follow."""
        try:
            import watch

            return watch.listings()
        except Exception:  # noqa: BLE001 - the watchlist is priced regardless
            return {}

    def active(self) -> str:
        """"" when Tiingo is the markets provider, else why it is not: the
        sweep reads the provider the episodes read."""
        import live_sources

        provider = live_sources.configured().get("markets") or ""
        if provider != "tiingo":
            return f"markets are not on {self.name} ({provider or 'none'})"
        return ""

    def chart_symbols(self) -> list:
        """Every company a price card can show (§910): the watchlist, the
        followed companies, and anything else the sweep has priced. A card
        is drawn only from a swept price (`live_sources.shown_quote`), so
        this is every stock page a listener can open. §887 and §892 read
        only the followed, which left Netflix and Tesla - on the watchlist,
        followed by nobody - with a price and no chart, for good."""
        import live_sources

        out = list(self.watchlist())
        out += [s for s in sorted(live_sources.QUOTES) if s not in out]
        return out

    async def read_history(self, timeout: float, now: Optional[float] = None) -> int:
        """Read what stock pages lack (§887, §892, §910): six months of
        daily closes once a UTC day per company a card can show
        (`chart_symbols`), and the week's in-day line when the sweep's price
        has moved past it (`live_sources.intraday_due`). Each is one Tiingo
        request under the shared ration; a refusal ends the round, and a
        failure is that company's alone. On the free plan at most
        `STOCK_HISTORY_PER_SWEEP` a round; on a paid plan everything due
        (`stock_history_cap`), since a full catalogue is a few dozen
        requests a day against hundreds of thousands. Called by the markets
        sweep and every `STOCK_CHARTS_SECONDS` by the chart job
        (`fill_charts_forever`); one round at a time. Returns how many
        requests were made."""
        if int(settings.stock_history_per_sweep or 0) <= 0 or not settings.tiingo_api_key:
            return 0
        async with _history_lock():
            return await self._read_history(timeout, now)

    async def _read_history(self, timeout: float, now: Optional[float]) -> int:
        import live_sources
        import tiingo

        # The daily closes first (once a day each), then the in-day lines,
        # oldest line first, so a long list shares the cap instead of its
        # first few companies taking it every round.
        symbols = self.chart_symbols()
        tasks = [("daily", s) for s in symbols if not live_sources.history_read_today(s, now)]
        tasks += sorted((("intraday", s) for s in symbols if live_sources.intraday_due(s, now)),
                        key=lambda task: live_sources.intraday_last(task[1]))
        read = 0
        for kind, symbol in tasks[:stock_history_cap(len(tasks))]:
            try:
                if kind == "daily":
                    live_sources.remember_history(
                        symbol, await tiingo.daily_closes(symbol, now, timeout), now)
                else:
                    live_sources.remember_intraday(
                        symbol, await tiingo.intraday_prices(symbol, now, timeout), now)
            except tiingo.Rationed:
                return read
            except Exception as exc:  # noqa: BLE001 - the next round asks again
                log.info("stories/tiingo: %s %s line failed: %s", symbol, kind, exc)
                if kind == "intraday":
                    # Kept lines stand; a company with none is not asked
                    # again today, so a refused endpoint costs one a day.
                    live_sources.remember_intraday(symbol, [], now)
            read += 1
        return read

    async def quotes(self, symbols: list, timeout: float) -> tuple:
        """`([(symbol, quote or None)], session open?)` in one request."""
        import tiingo

        return await tiingo.sweep_quotes(symbols, timeout)

    async def collect(self, limit: int) -> list:
        if self.active():
            return []
        timeout = float(settings.live_timeout_seconds)
        import live_sources

        rows, is_open = await self.quotes(self.watchlist(), timeout)
        for symbol, data in rows:
            if data:
                live_sources.remember_quote(symbol, data, is_open)
        # Every watchlist price, for the history archive (§315): the latest
        # per symbol per trading day. No request of its own, never awaited.
        _keep_prices(rows, is_open, self.name)
        # A followed company's lines, for its stock page (§887, §892): the
        # closes once a day, the in-day line as the price moves past it, a
        # few a sweep, after the quotes and never in their way.
        await self.read_history(timeout)
        threshold = float(settings.stories_market_move_percent)
        # A company somebody follows has a lower bar of its own (§715, the
        # owner: "A follower should hear about smaller moves in their own
        # companies, but should be more clearly alerted about larger moves").
        followed = self.followed()
        small = float(settings.watch_move_percent)
        small = min(threshold, small) if small > 0 else threshold
        big = float(settings.watch_big_move_percent)
        moved = []
        for symbol, data in rows:
            change = (data or {}).get("dp")
            price = (data or {}).get("c")
            if change is None or price in (None, 0):
                continue
            if abs(float(change)) < (small if symbol in followed else threshold):
                continue
            moved.append((symbol, float(change), float(price)))
        if not moved:
            return []

        moved.sort(key=lambda row: -abs(row[1]))
        peak = abs(moved[0][1]) or 1.0
        now = datetime.now(timezone.utc)
        out = []
        # What the page would show first, by size, exactly as before; a
        # followed company's smaller move takes a place only after them, so
        # forty followed tickers cannot crowd a real mover off the page
        # (§716).
        moved.sort(key=lambda row: (abs(row[1]) < threshold, -abs(row[1])))
        for symbol, change, price in moved[:limit]:
            # Named as the listener named it, so the story says what they
            # follow; the watchlist's own name otherwise.
            label = followed.get(symbol) or WATCHLIST.get(symbol, symbol)
            mine = symbol in followed
            only_followers = mine and abs(change) < threshold
            way = "up" if change >= 0 else "down"
            out.append(stories.Signal(
                subject=label,
                observation=(f"{label} is {way} about {abs(change):.1f} percent "
                             f"today, at around {price:.2f}. That is a price "
                             f"move {self.timing}, and "
                             f"nothing here says why."),
                domain=self.domain,
                # A move too small for the page is filed for followers only.
                source=FOLLOWED_ONLY if only_followers else self.name,
                # The figure beside the title, for a company somebody
                # follows: a larger move says so (§715).
                # Big by the figure as it is printed, so a card and the
                # notification read off it (`move_of`) never disagree.
                live_line=(move_line(change, big > 0
                                     and round(abs(change), 1) >= big)
                           if mine else ""),
                # Filed as what it is - a move in the stock market - and not
                # by the words of the company's name (§187): "Taiwan
                # Semiconductor" is a market story, not a Taiwan story.
                tags=_tags("", "money", "markets", "stock market"),
                strength=min(1.0, abs(change) / peak),
                as_of=now,
            ))
        return out


# --------------------------------------------------------------------------
# Polymarket - what people are betting on
# --------------------------------------------------------------------------
class PolymarketSignals(stories.StorySource):
    """The most-traded open markets. Forecasts, and never results.

    The broadest single keyless source there is - elections, sport, economics
    and geopolitics through one endpoint - and the one that needs the loudest
    warning attached, for the reason `live_sources.PolymarketSource` states:
    a price that moves with an outcome *reads* like the outcome. Every signal
    here is `outcome_pending`, the domain note tells the composer it is a
    forecast and often a wrong one, and `DOMAIN_WEIGHT` ranks it last so a
    quiet news day does not turn the browse page into a betting slip.

    What it is genuinely good at: surfacing the question everybody has already
    decided is the question. Volume is a crowd saying "this is the thing", and
    the tile asks what would actually settle it - which is an episode, where
    the price is not.
    """

    name = "Polymarket"
    domain = stories.PREDICTION
    cost_per_refresh = 0.0

    #: A prediction market is held four days and moves over weeks, so it
    #: rides the slow clock with the news (§156).
    @property
    def min_interval_seconds(self) -> float:
        return float(settings.stories_news_interval_seconds)

    def diagnose(self) -> tuple[bool, str]:
        if not settings.stories_polymarket:
            return False, "STORIES_POLYMARKET=0"
        if not settings.polymarket_base:
            return False, "POLYMARKET_BASE is empty"
        return True, "Polymarket public API, keyless (not verified from this machine)"

    async def verify(self) -> tuple[bool, str]:
        import live_sources

        return await live_sources.PolymarketSource().verify()

    async def collect(self, limit: int) -> list:
        data = await _json(
            f"{settings.polymarket_base}/markets", {},
            {"limit": max(limit * 3, 20), "closed": "false", "active": "true",
             "order": "volume24hr", "ascending": "false"},
            float(settings.live_timeout_seconds))
        rows = data if isinstance(data, list) else []
        picked = []
        for row in rows:
            question = str(row.get("question") or "").strip()
            if not question:
                continue
            price = _first_price(row)
            if price is None:
                continue
            volume = _as_float(row.get("volume24hr")) or _as_float(row.get("volume")) or 0.0
            picked.append((question, price, volume, row))
        if not picked:
            return []

        peak = max(v for _q, _p, v, _r in picked) or 1.0
        now = datetime.now(timezone.utc)
        out = []
        for question, price, volume, row in picked[:limit]:
            percent = max(0, min(100, round(price * 100)))
            said = (f"on prediction markets this is trading around {percent} "
                    f"percent, on about {volume:,.0f} dollars of turnover in a "
                    f"day. That is what people are betting, not a reported "
                    f"result, and it is frequently wrong.")
            out.append(stories.Signal(
                subject=question[:140],
                observation=said,
                domain=self.domain,
                source=self.name,
                tags=_tags(question, "world"),
                strength=min(1.0, volume / peak),
                as_of=now,
                # A market that is open has, by definition, not resolved.
                outcome_pending=True,
            ))
        return out


def _as_float(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _first_price(row: dict) -> Optional[float]:
    for name in ("bestBid", "lastTradePrice", "outcomePrices"):
        value = (row or {}).get(name)
        if isinstance(value, str) and value.startswith("["):
            # Gamma returns outcomePrices as a JSON-encoded string on some
            # rows and as a list on others. Tolerated rather than trusted.
            value = value.strip("[]").split(",")
        if isinstance(value, list) and value:
            value = value[0]
        price = _as_float(str(value).strip('" ') if value is not None else None)
        if price is not None:
            return price
    return None


# --------------------------------------------------------------------------
# Installation
# --------------------------------------------------------------------------
#: Every source this build knows, in the order they are swept. Order is not a
#: ranking - `Story.push` decides that - it is only what a report reads like.
BUILDERS = {
    "gdelt": GdeltSignals,
    "trending": TrendingRegistrySignals,
    "tiingo": TiingoSignals,
    "polymarket": PolymarketSignals,
    # §277: the sports sweep on BALLDONTLIE, built lazily (it imports this).
    "balldontlie": lambda: __import__("balldontlie_scores").make_signals()(),
}

#: What a deployment gets when `STORIES_SOURCES` is empty: all of them. Each
#: one already reports itself as not configured when its credential is absent,
#: so "all" means "whatever this machine can actually do" rather than a
#: promise that all four are live. That is the difference between a gap that
#: is visible on `/api/health` and one nobody notices.
DEFAULT_SOURCES = tuple(BUILDERS)


def configured() -> list:
    raw = (settings.stories_sources or "").strip()
    if not raw:
        return list(DEFAULT_SOURCES)
    return [name.strip().lower() for name in raw.split(",") if name.strip()]


def install() -> dict:
    """Register the configured sources. Re-runnable, and never raises.

    An unknown name is reported rather than raised: it costs one source, and
    stopping the server over a typo in a browse-page setting would be the
    wrong trade by a distance.
    """
    installed: list = []
    problems: list = []
    for name in configured():
        builder = BUILDERS.get(name)
        if builder is None:
            problems.append(
                f"STORIES_SOURCES names {name!r}, which is not a source this "
                f"build knows. Known: {', '.join(sorted(BUILDERS))}.")
            continue
        try:
            source = builder()
            source._fam_installed = True  # noqa: SLF001 - our own marker
            stories.register(source)
            installed.append(source.name)
        except Exception as exc:  # noqa: BLE001 - must not stop boot
            problems.append(f"story source {name!r} failed to build: {exc}")
    for problem in problems:
        log.error("stories: %s", problem)
    return {"installed": installed, "problems": problems,
            "configured": configured()}
