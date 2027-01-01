"""myFAM: two shared inventories, plus per-user ranking over them.

The cost argument decides the shape of this module. Generating an episode
costs a model call; ranking a list costs nothing. So **every user sees the
same inventory and a different ordering of it**. Two people who tap the same
tile share one script through `cache.py`, and the second tap is free and
instant. A per-user *inventory* would mean a per-user script for every tile,
which is the same product at many times the price.

There are three of them, and they answer different halves of "what should I
hear":

    TOPIC_BANK        ~28 evergreen topics, written by hand, always true
    stories.pool()    live candidates built from today's data, and expiring
    STARTUP_TOPICS    one time-anchored question per facet, for a cold start

The bank is what a browse page has when nothing has happened; the pool is what
it has when something has. Neither is a script - a tile is a title, an angle
and a question, and the writing happens on the tap. See `stories.py`.

The third is the smallest and is there for one listener: the one who has just
tapped "Continue as guest" and then "Skip for now", whose log is empty, and
who therefore scores zero against both of the other two. It is used by
`rank_startup` and by nothing else, and `build_feed` stops reaching for it the
moment there is any taste at all - so it is scaffolding that takes itself
down. See `startup.py` for why those eight questions and not others.

Four rails, and the point is that each runs on a *different* signal - four
shuffles of one score would be one rail wearing four hats:

    from_history      closest to what you played, live and evergreen mixed
    world_trending    what the world is paying attention to    (global, live)
    most_played       what FAM's listeners are playing         (global, cached)
    followers         what the people you follow are playing   (your graph)

A fifth, `might_like`, is ranked and reachable and has no rail: it is the only
signal that offers anything *outside* an established taste, it serves the
Explore New surface, and it still takes its turn in `FILL_ORDER` so the tiles
it would show are held back from the generic rows.

Everything is derived from an append-only event log, so there is no profile to
keep in sync - a taste profile is a query, not a stored object.

The log holds two different kinds of thing, and the distinction is the reason
the ranking still works. A **behavioural** event (search, play, complete, skip)
is something the listener did, and it is what taste is computed from. An
**impression** is something the app did - one tile, on one shelf, from one
ranking version - and it exists so "why did we show this?" has an answer.
Impressions arrive ~18 at a time on every feed load, so they are excluded from
`for_user`, the capped read that feeds `taste`; letting them in would train the
feed on its own output. See `record_impressions` and `for_user`.

**"What your friends are listening to" now is.** It used to be a label over
data this app did not have: there was no follow graph, so the rail ranked
co-listener overlap - people who played what you played also played this - and
said "people you follow" about strangers. The graph has existed since
SHARING.md and `rank_friends` reads it, so the heading is a promise the code
keeps. The overlap signal was not deleted: it is real and standard, and it
still tops up the post-episode popup, where nothing claims those people are
anybody's friends.
"""
from __future__ import annotations

import functools
import hashlib
import logging
import math
import re
import sqlite3

import db as store_db
import threading
import time
from datetime import datetime, timezone
from dataclasses import dataclass, field, replace
from typing import Iterable, Optional

import startup
import categories
import learned_rank
import taste_vectors
import stories
import trending
from paths import data_path

log = logging.getLogger(__name__)

#: How long an event keeps influencing ranking, in seconds. A taste that never
#: fades makes the feed a museum of what someone cared about last month.
HALF_LIFE = 14 * 86400
#: What "now" means for trending.
TRENDING_WINDOW = 3 * 86400
#: Never show the same tile in two sections; the feed should look wider than
#: the bank actually is.
#:
#: **Eight on the page, scrolled sideways, and nothing behind them** (§803,
#: the owner 12.7: "Take away the see more entirely. It should show all 8
#: episodes for each rail that they can scroll through. There are other
#: places within the app to get other kinds of information"). Four plus a
#: "View more" card read as though FAM had little to offer.
#:
#: History - **exactly four on the page, and "View more" holds the rest** (§134, at the
#: owner's direction: "make sure there are exactly 4 tiles in each rail at all
#: times"). It was six, with per-rail floors under it, and a rail that could
#: show anything from one to eight tiles read as broken. The two rails that
#: report rather than choose - what FAM plays and what friends play - may show
#: fewer, because filling them would be inventing plays; the moment they have
#: four they show exactly four like everything else. See `RAIL_MINIMUM`.
SECTION_SIZE = 8

#: How far back a friend's listening still counts. Longer than `TRENDING_WINDOW`
#: on purpose: the crowd row is asking "what is being played *now*", which is a
#: question about a large number of people, and the friends row is asking what
#: a handful of named people have been into - a question three days of data
#: cannot answer for somebody with four friends.
FRIENDS_WINDOW = 14 * 86400

#: How many candidates a ranker hands to the variety pass. Three times what a
#: rail shows, so `diversify` has something to choose between - trimming six
#: to six is not a variety rule, it is a sort.
CANDIDATE_FACTOR = 3

#: At most this many tiles from one facet in one rail. Two, because a rail of
#: six with three sports tiles reads as a sports rail, and "make sure there is
#: good variety" is the first line of the packet this page was built from.
#:
#: It is a *cap and not a quota*: a listener whose entire history is sport
#: still gets sport at the top of Made for you, they just do not get six of it
#: when the bank has something else to say. The cost of the cap is that the
#: third-best sports tile loses to the best tech one; that is the trade, and
#: it is the right way round for a browse page somebody scrolls.
MAX_PER_FACET = 2

#: How far back "What you missed last week" looks, and how many it offers.
#:
#: A week because that is what the rail says, and eight because the packet
#: asks for six to eight - the top of that range, so the rail fills when there
#: is enough and is honestly short when there is not. Padding it out to eight
#: from things the listener was never offered would make the heading a lie.
MISSED_WINDOW = 7 * 86400
#: The same as every rail (§803: eight, scrolled sideways).
MISSED_SECTION_SIZE = SECTION_SIZE
#: The quiet period in front of "What you missed last week" (the owner's
#: rule: missed "in the last week (more than 3 days ago)"). A story other
#: listeners played in the last three days is still happening around this
#: listener - it is Trending's and Made for you's to offer - so the rail reads
#: listens between `MISSED_WINDOW` and this long ago.
MISSED_QUIET = 3 * 86400

#: How far back "Most played episodes today" counts an episode's listens.
#: **Twenty-four hours** (§181, the 9.30 interface packet: "populated by the
#: most listened to episodes of the last 24 hours IN ORDER of total
#: listens"). It was thirty days - every listen inside the longest life a
#: cached script can have - under the old heading "What FAM can't stop
#: listening to"; before that `TRENDING_WINDOW`, three days. The sign-up
#: screen's three samples are the top of this same ranking.
MOST_PLAYED_WINDOW = 24 * 3600

#: **Explore's numbered lists** (§999, the owner's screen reorganization):
#: how far back a listen counts, and how many places are numbered. The one
#: window for all three - Most Played, friends, a category - and never wider
#: than `CROWD_SPAN`, so they read the snapshot every crowd rail shares.
RANKED_WINDOW = 7 * 86400
RANKED_PLACES = 10

#: **The crowd's listens are read once and shared** (§548). Every crowd rail
#: - Most played (24 h), What you missed (3-7 days), the friends rail and the
#: friends' faces (14 days) - is a window over the same plays and heard
#: listens, identical for every listener, and each draw used to read them
#: four times. One snapshot of the widest window now serves every rail and
#: every listener, filtered in memory by exactly the bounds each read asked
#: for, so the answer is the one a fresh read gives. It is read again when
#: anything in this process writes a play, a completion or a heard listen
#: (`_crowd_changed`), when the newest play or heard listen in the database
#: is not the one it saw (another worker's write; asked at most once every
#: `CROWD_CHECK_SECONDS`, so another worker's play reaches this one's rails
#: within a second), and at least every `CROWD_REFRESH_SECONDS` - which is
#: the only longer staleness left: a row another worker *deleted* or
#: back-dated (an account deletion) can stay on the crowd rails that long.
CROWD_REFRESH_SECONDS = 30.0
#: How often the snapshot asks the database whether another worker wrote
#: (`_crowd_mark`): once a second, not once per read - one draw makes eight.
CROWD_CHECK_SECONDS = 1.0
#: How far back the snapshot reads: the widest crowd window. A read reaching
#: further back than this (a tool, a test with an old clock) goes straight
#: to the database, as every read used to.
CROWD_SPAN = max(FRIENDS_WINDOW, MISSED_WINDOW, MOST_PLAYED_WINDOW, RANKED_WINDOW)

_CROWD_LOCK = threading.Lock()
#: database path -> how many crowd-changing writes this process has made.
_CROWD_GEN: dict[str, int] = {}
#: database path -> _CrowdSnapshot.
_CROWD: dict[str, "_CrowdSnapshot"] = {}


@dataclass
class _CrowdSnapshot:
    lo: float
    taken: float
    gen: int
    mark: tuple
    rows: list
    heard: list
    checked: float = 0.0


def _crowd_changed(path: str) -> None:
    with _CROWD_LOCK:
        _CROWD_GEN[path] = _CROWD_GEN.get(path, 0) + 1
        _CROWD.pop(path, None)


#: Bumped when a store's log is wiped or a listener's is erased (§727), so a
#: tally kept over the whole log (`profile_stats._field`) is dropped with it
#: ([wipe-derived]). `_CROWD_GEN` changes on every play and every heard
#: listen, too often for a five-minute tally to key on.
_WIPE_GEN: dict[str, int] = {}


def _wiped(path: str) -> None:
    with _CROWD_LOCK:
        _WIPE_GEN[path] = _WIPE_GEN.get(path, 0) + 1


def reset_crowd() -> None:
    """Forget every crowd snapshot (tests; a wipe calls `_crowd_changed`)."""
    with _CROWD_LOCK:
        _CROWD.clear()

#: **A listen is something heard, not a tap** (§433, at the owner's
#: direction). The server writes a `play` the moment it starts sending
#: audio - before a word is heard, and even when the episode then fails -
#: so a two-second tap counted on "What FAM can't stop playing", on "What
#: your friends are listening to" and in the faces on a card, the same as an
#: episode heard to the end. A listen counts on those rows only once its
#: listener got `HEARD_SECONDS` in, or `HEARD_SHARE` of a shorter episode,
#: or finished it (`counts_as_heard`).
#:
#: The position comes from the player's progress reports (`/api/progress`,
#: every fifteen seconds), and it is held to the clock the server keeps:
#: the time since it began serving the play must cover the threshold at the
#: fastest speed the player offers (`MAX_PLAYBACK_SPEED`), so dragging the
#: bar to the end in the first second is not a listen. The taste model
#: still reads every `play` - a tap is a statement of curiosity - and
#: nothing here changes it.
HEARD_SECONDS = 30.0
HEARD_SHARE = 0.30
#: The player's fastest speed (`SPEED_OPTIONS` in static/index.html).
MAX_PLAYBACK_SPEED = 2.0
#: How long after the server began serving a play its progress may still
#: make it heard. Longer than any episode at the slowest speed, paused.
HEARD_PLAY_LOOKBACK = 6 * 3600
#: The most one progress report can add to a listener's listening time
#: (§727): the player reports every fifteen seconds, so two minutes covers a
#: dropped report or two at 2x and no more.
LISTEN_CREDIT_MAX = 120.0
#: The least time between a play and its `complete` for the completion to
#: count: the shortest threshold any episode has (a one-minute episode's
#: 30%) at the fastest speed. A `complete` sooner than this was scrubbed to.
MIN_HEARD_ELAPSED = HEARD_SHARE * 60 / MAX_PLAYBACK_SPEED
#: **A tile leaves the rails once half of it is heard** (§837, the owner
#: 12.9: "make it leave after 50% listened"). The rails used to leave out
#: every tile with a `play`, which the server writes at the tap, so one
#: started and left after ten seconds was gone too. Now "heard" for no
#: repeats (`EventStore.heard`) is a finish or this share of the episode -
#: the real length once the player has it, else the minutes - held to the
#: server's clock as `counts_as_heard` is. The clients' `RAIL_HEARD_SHARE`.
RAIL_HEARD_SHARE = 0.5


def half_heard(seconds: float, minutes: float, duration: float,
               elapsed: float) -> bool:
    """Whether a reported position is half the episode or more, and no
    further than the time since the server began serving it could carry a
    listener at `MAX_PLAYBACK_SPEED` (§837)."""
    length = float(duration or 0) or float(minutes or 0) * 60
    if length <= 0:
        return False
    need = RAIL_HEARD_SHARE * length
    return (float(seconds or 0) >= need
            and float(elapsed or 0) >= need / MAX_PLAYBACK_SPEED)


def heard_threshold(minutes: float, duration: float = 0.0) -> float:
    """Seconds into an episode at which it counts as heard: `HEARD_SECONDS`,
    or `HEARD_SHARE` of it when that is sooner. The real length once the
    player has it, else the planned minutes (as the pick-up rail reads it)."""
    length = float(duration or 0) or float(minutes or 0) * 60
    if length <= 0:
        return HEARD_SECONDS
    return min(HEARD_SECONDS, HEARD_SHARE * length)


def counts_as_heard(seconds: float, minutes: float, duration: float,
                    elapsed: float) -> bool:
    """Whether a reported position is a heard listen: far enough in, and no
    further than the time since the server began serving it could carry a
    listener at `MAX_PLAYBACK_SPEED`."""
    need = heard_threshold(minutes, duration)
    return (float(seconds or 0) >= need
            and float(elapsed or 0) >= need / MAX_PLAYBACK_SPEED)

#: No constant names the live feeds "What you missed last week" refuses, on
#: purpose. The owner named Polymarket, the markets feed and the sports feed; the rule is
#: every `provenance.LIVE` attribution, because any feed added later is the
#: same kind and a name list is what misses the next one. A price, a score or
#: a market line from four days ago replayed as though it were news is the
#: stale-fact failure LIVE_FACTS.md is built against.

#: The fewest tiles the Trending rail may show while the pool can fill it.
#:
#: The reported failure: "there are times when there is only one trending
#: episode being displayed on trending. At all times I want there to be at
#: least four." The cause was the fill order rather than the sources. Trending
#: was filled **last**, from whatever the four personal rails had not already
#: claimed, and Made for you draws on the same live pool - so on a day the
#: pool held five stories and a listener's taste matched four of them, the
#: world row got one.
#:
#: So this many are set aside for it before anything else chooses. The trade,
#: stated rather than buried: on a thin pool, Made for you loses its best
#: live tile to the world row. That is the right way round *only* because
#: Made for you draws on both inventories and can never be empty - the
#: evergreen bank is twenty-eight topics - while Trending draws on the live
#: pool alone and has nowhere else to go. An empty rail is a worse answer
#: than a rail that had to give up its first pick.
#:
#: **Superseded by §134**: Trending now chooses first and alone
#: (`rank_world`), so it is never starved by the personal rails and there is
#: nothing left to reserve. Kept as the number the row aims for.
WORLD_FLOOR = SECTION_SIZE

#: The fewest tiles each drawn rail shows, whatever its own ranking found
#: (§127, at the owner's direction). "Every rail should always display at
#: least four episodes, especially Trending and Made for you, which should
#: always display at least five or six" - and "What your friends are listening
#: to" is the stated exception, because it is a statement about named people
#: and a friend's row filled with strangers is §102's bug again.
#:
#: This reverses three "honestly empty" decisions - §125's crowd row that
#: holds plays and nothing else, "What you missed"'s relevance floor, and
#: Trending drawing on the live pool alone - and it does so by **topping up
#: after** each rail has chosen, never by weakening the ranking: a rail's own
#: picks still lead, in its own order, and only the gap under the minimum is
#: filled. See `_rail_fallback` for what each rail is filled from and why.
#:
#: **Narrowed by §134, at the owner's direction.** Every rail shows exactly
#: `SECTION_SIZE`, and only the rails that *choose* are topped up to it:
#:
#: * **Most played episodes today** is out of this table. Topping it up
#:   from tiles nobody has played is making up plays under a heading that
#:   claims them ("it should not make up episodes"); it holds what was played
#:   and shows four the moment four have been.
#: * **Trending** is out of it too, for a stronger reason: its fallback was
#:   the startup set and then the bank - the "dummy data" the owner has now
#:   ruled off that row entirely. It holds live stories and nothing else.
#: * **What your friends are listening to** was never in it.
#:
#: **And "What you missed last week" is out of it** (the owner's rule: cached
#: episodes only, and nothing from the background browse path). Every top-up
#: source is an inventory - the live pool, the startup set, the bank - whose
#: tiles are mostly unwritten, so topping it up would break both halves.
RAIL_MINIMUM = {"from_history": SECTION_SIZE}

#: The rails whose order *is* the listen count, so the variety cap is not
#: applied to them: `diversify` promotes a less-listened tile over a more
#: listened one, and "ranked by total listens" is the whole of the rule.
RANKED_BY_LISTENS = ("most_played", "missed")

#: How much a story running in the listener's own country is lifted on the
#: Trending rail, per unit of that country's share of the coverage (§134).
#:
#: The owner's rule for that row: popularity, and "the only factor that should
#: have input in it other than popularity is the country the user is in (and
#: how stories are trending in that country)". So a story whose coverage is
#: entirely from their country counts double, one that is half from it counts
#: one-and-a-half times, and one that nobody there is writing about keeps its
#: global weight exactly - a boost, never a filter, because a genuinely
#: global story is trending *for* them whether or not their press has it.
COUNTRY_WEIGHT = 1.0

#: How many tiles one facet may take on the Trending rail before every other
#: facet has had its turn. One - written for a four-tile row; rails show eight
#: since §803, so a row of eight takes one of each facet the pool has, then
#: fills ("there should be more variety in the recommended episodes"). A cap,
#: never a quota: a pool that is all one subject still fills the row, from the
#: tiles the cap passed over.
WORLD_MAX_PER_FACET = 1

#: How much the press's coverage lifts a story on the Trending rail (§135).
#: "The trending section should carry stories based off of their popularity
#: on trending news" - so a story is ranked on how many outlets are running
#: it, log-scaled against the most-covered story in the pool, on top of its
#: own push. A game or a price nobody is writing about still has a place; a
#: story forty newsrooms are running outranks it.
COVERAGE_WEIGHT = 3.0

#: How many of the rail's four places go to the listener's own part of the
#: world before the rest are filled worldwide (§135: "trending stories from
#: over the world and regionally"). At most half, so the row is never only
#: local; zero when the listener's country is unknown or nothing is trending
#: there, in which case the row is ranked worldwide exactly as before.
WORLD_LOCAL_SLOTS = 2

#: What a live story is worth next to an evergreen one of the same affinity.
#:
#: Made for you draws from both inventories, and without this the bank wins
#: every time: a bank topic carries four hand-written tags and matches a taste
#: profile more tidily than a story whose tags came off a keyword sweep. The
#: multiplier is applied to `Story.push()`, which is already 0..1 and already
#: decaying, so a fresh story about something they listen to comfortably beats
#: a standing explainer and a three-quarters-expired one does not.
FRESHNESS_BOOST = 1.6

#: What a *subtag* match is worth next to a facet match, in `_affinity`.
#:
#: The reported failure: "recommended episodes about a random small school
#: college football matchup that I've never indicated through my search
#: behaviour that I would be interested in". One finished episode about the
#: NFL puts weight on `sports`, every sports story in the world carries
#: `sports`, and until this every one of them scored exactly as well as an
#: episode about the thing they actually played.
#:
#: Subtags have existed since §80 and the scorer was blind to them: `sports`
#: and `sports-drama` counted the same, so the resolution that was added to
#: the *vocabulary* was being thrown away by the *ranking*. This is the other
#: half of that change. A tile matching what somebody plays specifically now
#: beats one matching only the heading it lives under, which is the whole
#: difference between "you like sport" and "you like this".
#:
#: Why a weight rather than a rule: a facet match is real evidence, just
#: weaker, and a listener with one broad interest and no subtag history must
#: still get a full rail. 1.75 is enough that one specific match outranks one
#: broad one and not so much that two broad matches are worthless.
SUBTAG_WEIGHT = 1.75

#: What each extra level of the *grown* vocabulary is worth, compounding.
#:
#: `SUBTAG_WEIGHT` is this at one level, and that is the point: a subtag is a
#: hand-written depth-1 category, and once the tree can be four levels deep
#: the same argument has to keep working all the way down. Matching
#: `cincinnati bengals` is a sharper claim about an episode than matching
#: `nfl`, which is sharper than `american football`, which is sharper than
#: `sports` - so the weight is `CATEGORY_DEPTH_WEIGHT ** depth` and the
#: reported complaint finally has a vocabulary that can express it.
#:
#: A category node minted with no parent scores as though it were at depth
#: one. A phrase enough listeners searched for is at least as specific a
#: thing as a hand-written subtag; what an orphan lacks is a *home*, not
#: specificity, and scoring it as a facet would make the keyless path worse
#: than the vocabulary it is extending.
#:
#: Same value as `SUBTAG_WEIGHT` so the two cannot drift apart. If a reason
#: ever appears to make them differ, it has to be written down here first.
CATEGORY_DEPTH_WEIGHT = SUBTAG_WEIGHT

#: What a live story is worth to Made for you when its only claim on this
#: listener is a whole field and they have never been near its subject.
#:
#: **Nothing, since §155, at the owner's direction.** It was 0.3 - a damping,
#: "never an exclusion", on the reasoning that a rule would empty a new
#: listener's rail. That reasoning expired with §127: the rail now has a
#: floor, topped up from the evergreen bank and the startup set, so excluding
#: an off-subject story costs a weaker tile, never an empty row. And a damping
#: did not do the job it was for. A listener who had asked about one Eagles
#: game was offered *Wofford vs Mercer* and a Division II fixture at the top
#: of the rail, because a 0.3 cut on a strong `sports` score still cleared
#: `RELEVANCE_FLOOR` comfortably - "damped" meant "offered, slightly lower".
#:
#: Kept as a number rather than deleted because `learned_rank.hand_score`
#: multiplies by it, and the fitted model has to be compared against the
#: order that is actually served. See `_off_subject` for what "never been
#: near" means now - it was the other half of the leak.
#:
#: **Live stories only.** The evergreen bank is twenty-eight standing
#: subjects chosen to be broad, so a rule against breadth there would remove
#: the whole bank; a story is one specific thing that happened, and one
#: specific thing nobody has shown any interest in is exactly the complaint.
BROAD_MATCH_PENALTY = 0.0

#: How close, in meaning, a live story has to be to something the listener
#: asked for before that closeness counts as having been near its subject.
#:
#: A cosine, on `taste_vectors`' scale, where related short questions sit at
#: 0.45 and up. The exemption used to fire on *any* semantic term - anything
#: over `taste_vectors.SEMANTIC_FLOOR`, 0.3 - and "who won the Eagles game"
#: is that close to every football game ever played. 0.6 is a paraphrase-or-
#: nearly: the same team, the same company, the same question in other words.
#: A judgement, not a measurement; `tools/categories_report.py` and a real
#: history are what would tune it.
SEMANTIC_NEAR_COSINE = 0.6

#: What a live story about where this listener says they are is worth.
#:
#: Location does two things in this ranker and they are deliberately separate
#: mechanisms rather than one weighted score, which is the same shape as
#: "recency filters; credibility sorts". The *negative* one is free: a
#: listener's city and region join `familiar_words`, so a story about their
#: own town stops being damped by `BROAD_MATCH_PENALTY` for being a subject
#: they have never typed - they live there, which answers the question that
#: penalty is asking. This is the *positive* one.
#:
#: **Live stories only**, for the same reason the penalty is. The evergreen
#: bank is twenty-eight standing subjects with no place in them, and the one
#: that mentions a city mentions it generically - "How Food Gets to a City" is
#: not local news to somebody in Kansas City, and boosting it for them would
#: be the keyword sweep making a claim the tile does not support.
#:
#: **And country is not part of it** - see `preferences.Location.words`.
#: Boosting every story about the United States for every listener in the
#: United States is not personalisation, it is a different global sort order,
#: and the page already has two rails for what everybody is playing.
#:
#: 1.5 rather than something larger: a local story should beat a comparable
#: one about somewhere else and must not beat a strong match on what this
#: listener actually listens to. Somebody in Cincinnati who has never played a
#: sports episode does not want the Bengals; they want the thing they came for,
#: and the fact that it is local is a tie-breaker rather than a subject.
LOCAL_BOOST = 1.5

#: Below this, a tile is not a recommendation - it is the least bad thing left
#: in the inventory, and a rail is better short than padded with one.
#:
#: Scores are comparable across listeners because `taste` normalises to a peak
#: of 1.0, so this is a real threshold rather than a tuning knob per user. A
#: single facet match on something they barely touch lands near 0.1; one solid
#: match on something they play lands well above 0.3.
RELEVANCE_FLOOR = 0.12


@dataclass(frozen=True)
class Topic:
    """One tile. `query` is what gets generated; `title` is only a label.

    The last three fields are empty for every entry in the evergreen bank and
    filled for a tile that came out of the live story pool. They are additive
    on purpose: a bank topic is exactly the tile it always was, and nothing
    downstream has to know which kind it is holding.
    """

    id: str
    title: str
    #: The one line under the title on a browse card: **a hook, not a
    #: description.** It used to be a standing summary ("NIL money,
    #: facilities, and the new power brokers") and it was shown nowhere a
    #: listener chooses from - the card showed the *rail's reason* instead,
    #: so the question "is this episode worth three minutes" was answered
    #: with "because of what you have played". A reason is about the feed; a
    #: hook is about the episode, and only one of the two is what somebody
    #: deciding needs. See `seedWhy` in `static/index.html`.
    #:
    #: It stays **evergreen** for a bank topic, which is what separates it
    #: from `angle` below: a hook may be pointed, and it may not claim
    #: anything about today, because this string is written by hand once and
    #: read for as long as the tile exists.
    subtitle: str
    query: str
    tags: tuple[str, ...]
    icon: str
    #: The one line that says what *this* episode is about, written by the
    #: story composer. Distinct from `subtitle`, which the bank uses as a
    #: standing description: an angle is a claim about today and a subtitle is
    #: not, so a tile that has one shows it and a tile that does not is
    #: unchanged rather than being given a stale one.
    angle: str = ""
    #: The category-tree node a live story's composer said it is about
    #: (`Story.category`). The tile's picture is that node's; empty everywhere
    #: else, where the picture is matched from the question as before. Not
    #: serialised: it decides a picture, it is not something a card says.
    category: str = ""
    #: Which live source put this here. Shown nowhere; it is what makes a
    #: per-source hit rate answerable, the same way prefetch counts warmed
    #: against taken. A guess nobody can score is a guess nobody can improve.
    source: str = ""
    #: `Story.push()` at the moment the feed was built: how hard this is being
    #: pushed right now, between 0 and 1. Zero for the bank, which is not
    #: pushed at all - it is simply always there.
    freshness: float = 0.0
    #: Where a live story's coverage is coming from - `Story.countries`. Read
    #: by `rank_world` only, and deliberately not serialised: it is an input
    #: to one rail's order, not something a card says.
    countries: tuple = ()
    #: How many distinct outlets are running it - `Story.coverage`, the
    #: popularity Trending ranks on (§135). Zero for the bank.
    coverage: int = 0
    #: Where it is trending - `Story.geo_scope`/`geo_key`/`geo`. The label is
    #: what a Trending card shows; the scope and key are what the rail's
    #: geography mix and the "View more" grouping read.
    geo_scope: str = ""
    geo_key: str = ""
    geo: str = ""
    #: A game's score line and status, refreshed every sweep, and when
    #: (`Story.live_line`). Drawn beside the title, never inside it.
    live_line: str = ""
    live_status: str = ""
    live_as_of: float = 0.0
    #: `Story.starts_at`: a game's own start (0 unknown), so its line names
    #: the right day (§1027). Not serialised.
    starts_at: float = 0.0
    #: The last sweep that saw this story still being reported
    #: (`Story.last_seen`). Read by `trending_for` only: coverage continuing
    #: after somebody heard a story is the evidence there is something new
    #: to say about it. Not serialised.
    last_seen: float = 0.0
    #: On a follow-up tile, the id of the story it follows (§136). Empty on
    #: everything else. Not serialised.
    follows: str = ""
    #: `Story.domain` for a live tile - `markets` is what lets a market move
    #: reach Made for you on a listener's interest in money (§187). Empty for
    #: the bank. Not serialised.
    domain: str = ""
    #: `Story.minor_league` (§187). Not serialised.
    minor_league: bool = False
    #: `Story.subject` for a live tile: for a game, BALLDONTLIE's own "Home
    #: vs Away" (`balldontlie_scores.Signals._signal`), which names a game
    #: card's sides however the composer titled the tile (12.1.26: every
    #: figure and name on a sports card is BALLDONTLIE's). Not serialised.
    subject: str = ""

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "subtitle": self.subtitle,
            "query": self.query,
            "tags": list(self.tags),
            "icon": self.icon,
            "angle": self.angle,
            "source": self.source,
            "freshness": round(self.freshness, 3),
            "coverage": self.coverage,
            "geo": self.geo,
            "geo_scope": self.geo_scope,
            "geo_key": self.geo_key,
            "live_line": _shown_line(self.live_line, at=self.starts_at or None),
            "live_status": self.live_status,
            "live_as_of": round(self.live_as_of, 1),
            **self._thumb(),
        }

    def _thumb(self) -> dict:
        """The tile's picture (§160) and the facet word to print on it: its
        own node's, else one borrowed (`thumbnails.pick_for_tile`, the owner
        07/10: every episode on the interface has a picture). `thumb_borrowed`
        says which. Empty only when nothing at all is approved, and the
        interface draws what it always drew. An in-process lookup - never a
        database open, never a model call."""
        import thumbnails

        from cache import normalize_query

        # The question and the title, read exactly as the player reads them
        # (`app._player_picture`), so a card and the player it opens wear
        # one picture (§286). A live story's query is often a few bare
        # words, and an untagged tile with no category fell through to one
        # hashed picture - the same one on every such story in a View more -
        # and borrowed that picture's facet ("BUSINESS") as its label. With
        # no tags of its own, `pick_for_player` reads the facets off these
        # words (`picture_facets`) the way it does for the player.
        words = f"{self.query} {self.title}".strip()
        tags = tuple(self.tags) if (self.tags or self.category) else None
        found = thumbnails.pick_for_tile(words, tags,
                                         category=self.category,
                                         key=normalize_query(self.query))
        import picture_fit

        picture_fit.note("tile", found, category=self.category)
        if not found:
            # No picture yet, but a composed category still says which facet
            # the card is - rather than the alphabetically first tag.
            facet = ""
            if self.category:
                import stories

                facet = stories.facet_for(self.category)
            return {"thumb": "", "thumb_facet": facet, "thumb_borrowed": False,
                    "logos": self._logos(words)}
        return {"thumb": found["url"], "thumb_facet": found["facet"],
                "thumb_borrowed": bool(found.get("fallback")),
                "logos": self._logos(words)}

    def _logos(self, words: str) -> list:
        """The team logos this tile wears (§821, `episode_logos.for_episode`):
        from the same words the picture read and the tile's own category.
        A game card's two sides replace them when its screen is spread.
        **A college game's come from the scoreboard's two sides, never the
        title** (§1026, `college_logos`): a school has no nickname that
        names it alone, so "Panthers and Dukes clash" named nobody."""
        try:
            import episode_logos

            if college_game(self.live_line, (*self.tags, self.category)):
                return episode_logos.for_response(college_logos(self))
            return episode_logos.for_response(
                episode_logos.for_episode(words, self.category or ""))
        except Exception:  # noqa: BLE001 - a logo is never worth a tile
            log.exception("could not read a tile's team logos")
            return []


# Keywords that map a free-text search onto the same facets the bank uses.
# Deliberately dumb: a wrong tag costs one mediocre recommendation, and a
# model call to classify every search would cost more than the episode it is
# recommending. See PROBLEMS for why this is the right trade at this size.
TAG_WORDS: dict[str, tuple[str, ...]] = {
    "sports": ("nfl", "nba", "football", "basketball", "golf", "soccer", "tennis",
               "olympics", "coach", "playoff", "draft", "league", "match",
               # §187: the sports themselves, so a question about one is filed
               # under sport rather than nowhere.
               "mlb", "nhl", "mls", "wnba", "baseball", "hockey", "rugby",
               "cricket", "ufc", "mma", "boxing", "nascar", "quarterback",
               "touchdown", "playoffs", "fixture"),
    "business": ("startup", "founder", "company", "ceo", "ipo", "merger", "layoff",
                 "strategy", "brand", "hiring", "venture",
                 # §187: travel is a business question - "flights to Israel"
                 # was filed under nothing at all.
                 "airline", "airlines", "airport", "flight", "flights",
                 "aviation"),
    "money": ("fed", "inflation", "rates", "market", "stocks", "economy", "tariff",
              "recession", "housing", "oil", "currency", "bond"),
    "tech": ("ai", "software", "chip", "robot", "app", "model", "data", "code",
             "computing", "algorithm", "internet"),
    "science": ("physics", "space", "rocket", "climate", "biology", "brain",
                "research", "study", "energy", "quantum", "genome"),
    "health": ("sleep", "diet", "exercise", "habit", "stress", "anxiety", "mindset",
               "motivation", "longevity", "cortisol", "mental", "therapy"),
    "culture": ("film", "movie", "music", "album", "book", "art", "hollywood",
                "song", "show", "artist", "fashion"),
    "world": ("election", "war", "treaty", "border", "sanctions", "summit",
              "government", "protest", "strait", "diplomacy", "policy",
              # §187: the places the news is about. A question naming one is a
              # world question, which is what keeps it from being a question
              # about nothing - and so from unlocking anything in sport.
              "israel", "gaza", "iran", "ukraine", "russia", "lebanon",
              "syria", "palestinian", "ceasefire", "nato", "embassy"),
}

#: The same eight facets, with a word a listener would recognise on a button.
#: The intro's interest picker is built from this, so a facet added to
#: TAG_WORDS without a label here would rank episodes it could never be chosen
#: for - tests/test_preferences.py fails on the mismatch rather than letting
#: the two drift.
#:
#: **These eight are the whole picker, and that is deliberate.** The ranking
#: vocabulary below is much larger; the *pickable* one is not, because a
#: twenty-seven button intro is a worse question than an eight button one and
#: would buy a signal the listener's behaviour supplies within a day anyway.
TAG_LABELS: dict[str, str] = {
    "sports": "Sport",
    "business": "Business",
    "money": "Money & markets",
    "tech": "Technology",
    "science": "Science",
    "health": "Health & mind",
    "culture": "Culture",
    "world": "World",
}

#: The eight facets, as a set, for the checks that care about the difference
#: between "a tag" and "a tag somebody can choose".
FACETS: frozenset[str] = frozenset(TAG_LABELS)

#: The same eight, short enough to sit inside a circle.
#:
#: The first run draws them on a wheel and "Money & markets" does not fit in a
#: 78px disc at a readable size. This is a *shortening*, never a second name:
#: every entry is a prefix or the whole of its `TAG_LABELS` value, so nothing
#: in the app calls one facet two things. Settings, the wheels and the
#: catalogue all still read the full label.
TAG_SHORT: dict[str, str] = {
    "sports": "Sport",
    "business": "Business",
    "money": "Money",
    "tech": "Tech",
    "science": "Science",
    "health": "Health",
    "culture": "Culture",
    "world": "World",
}

#: How many of them the first-run picker actually shows.
#:
#: The eight are still the whole pickable vocabulary; this is how many are put
#: in front of somebody at once. Eight was every facet there is, in dictionary
#: order, which is not an answer to "what are people listening to" - it is the
#: order the file happens to be written in. Six is the designs' grid, and the
#: two that do not make it are reachable through "View more", which carries
#: every facet on its interests. So this narrows the *screen* and not the
#: vocabulary, which is the line CLAUDE.md draws.
PICKER_SIZE = 6

#: The order to offer them in when nothing has been played yet.
#:
#: A fresh deployment has an empty log, which is the normal state on the run
#: this screen exists for - so there has to be a declared answer rather than
#: whichever six `dict` iteration puts first. Written down, in one place, so
#: it is a decision somebody made and can be argued with.
PICKER_DEFAULT_ORDER: tuple[str, ...] = (
    "world", "tech", "sports", "business", "money", "science",
    "health", "culture",
)


def popular_facets(
    store: "EventStore", limit: int = PICKER_SIZE, now: Optional[float] = None
) -> tuple[list[str], str]:
    """The facets to put in the picker, most played across FAM first.

    Global, like `rank_most_played` and for the same reason: this is asked on
    the first run, when the listener has no history of their own and the only
    honest signal is everybody else's. One count serves every listener.

    Returns the ids *and where they came from* - `"played"` or `"default"`.
    The two look identical on screen and the difference matters, because a
    deployment whose log is empty is showing a declared order rather than a
    measurement, and saying which is the difference between a fact and a
    claim about what people like.
    """
    now = time.time() if now is None else now
    by_id = {t.id: t for t in TOPIC_BANK}
    counts: dict[str, int] = {}
    for _user, topic_id in store.plays_since(now - TRENDING_WINDOW):
        topic = by_id.get(topic_id)
        if topic is None:
            continue
        for facet in facets_only(topic.tags):
            counts[facet] = counts.get(facet, 0) + 1

    if not counts:
        return list(PICKER_DEFAULT_ORDER[:limit]), "default"
    # Ties break on the declared order rather than on `dict` insertion, so two
    # equally played facets do not swap places between requests.
    rank = {tag: i for i, tag in enumerate(PICKER_DEFAULT_ORDER)}
    ordered = sorted(TAG_LABELS, key=lambda t: (-counts.get(t, 0), rank.get(t, 99)))
    return ordered[:limit], "played"


def my_facets(
    store: "EventStore", user_id: str, chosen: Iterable[str] = (),
    limit: int = PICKER_SIZE,
) -> tuple[list[str], str]:
    """The facets *this* listener has actually listened to, most first.

    The sibling of `popular_facets` and deliberately a different question.
    That one is asked on the first run, of somebody with no history, so the
    only honest signal is everybody else's. This one is asked from Settings by
    somebody who has been using the app, where their own listening is a better
    answer than the crowd's - and it keeps answering differently as they use
    it, which is the point.

    Three sources, in order, and the order is the whole design:

    1. **what they played**, which is the live half;
    2. **what they chose**, which is what they said before they had played
       anything, kept in their stored order;
    3. **`PICKER_DEFAULT_ORDER`**, as filler.

    The filler is not decoration. A wheel is six discs or it is a broken
    wheel, and a listener who has played two facets and chosen none would
    otherwise get two - so the shape stays and `source` says which of the
    three actually decided it. A declared order and a measurement look
    identical on a screen full of circles.
    """
    counts: dict[str, int] = {}
    for event in store.for_user(user_id):
        if event.kind not in ("play", "complete"):
            continue
        for facet in facets_only(event.tags):
            counts[facet] = counts.get(facet, 0) + 1

    rank = {tag: i for i, tag in enumerate(PICKER_DEFAULT_ORDER)}
    out: list[str] = sorted(
        (t for t in counts if t in TAG_LABELS),
        key=lambda t: (-counts[t], rank.get(t, 99)),
    )
    source = "listened" if out else ""

    for tag in chosen or ():
        if tag in TAG_LABELS and tag not in out:
            out.append(tag)
            source = source or "chosen"
    for tag in PICKER_DEFAULT_ORDER:
        if len(out) >= limit:
            break
        if tag not in out:
            out.append(tag)
            source = source or "default"
    return out[:limit], source or "default"


@dataclass(frozen=True)
class Interest:
    """One named thing a listener can say they are interested in."""

    id: str
    label: str
    #: A key into the interface's own small icon set. Named rather than drawn
    #: here: this module knows nothing about SVG. Chosen in one place,
    #: `subject_icons.NAMED`, and kept equal to it by
    #: tests/test_icon_assignments.py; no two interests share a glyph.
    icon: str
    #: What choosing it means to the ranker. The facet first, then any subtag
    #: the interest genuinely carries.
    tags: tuple[str, ...]

    def as_dict(self) -> dict:
        noun, picks = FOCUS_HINTS.get(self.id, ("specific", ()))
        return {"id": self.id, "label": self.label, "icon": self.icon,
                "tags": list(self.tags),
                # What a DailyFAM mix offers when somebody follows this
                # subject: "Anything specific in NFL?" and ten teams. See
                # FOCUS_HINTS.
                "focus_noun": noun, "focus_picks": list(picks)}


#: The catalogue behind "View more" on the first run.
#:
#: **These are interests, not tags, and that distinction is the whole reason
#: this can exist.** CLAUDE.md is emphatic that the eight facets are the only
#: *pickable tag* vocabulary, and they still are - the chips above this
#: catalogue are `TAG_LABELS` and nothing else. What somebody picks here is a
#: named subject; the tags come along with it, and a listener never reads one.
#:
#: That is what lets the list be this long and this specific. "Formula 1" is
#: not a tag anybody could have been offered - `sports` is - but it is a
#: perfectly good thing to say about yourself, and it lands on the ranker as
#: `sports` plus whatever subtag it really carries. Eight buttons cannot
#: express it; seventy-three named subjects can, without adding one word to
#: the vocabulary the ranker reasons in.
#:
#: The list and its order come from the reference designs. One entry is worth
#: flagging rather than quietly keeping: `Iran Conflict` is a live news event
#: rather than a durable interest, so unlike everything else here it will go
#: stale. It is in the designs, so it is in the list.
INTEREST_CATALOGUE: tuple[Interest, ...] = (
    # id, label, icon, tags (facet first, then any subtag it carries)
    Interest("soccer",        "Soccer",                  "ball",                ("sports",)),
    Interest("stocks",        "Stocks & Economy",        "chart",               ("money", "macro")),
    Interest("politics",      "Politics",                "landmark",            ("world",)),
    Interest("iran",          "Iran Conflict",           "mideast",             ("world", "geopolitics")),
    Interest("sports",        "Sports",                  "trophy",              ("sports",)),
    Interest("business",      "Business & Finance",      "briefcase",           ("business",)),
    Interest("science",       "Science",                 "atom",                ("science",)),
    Interest("technology",    "Technology",              "chip",                ("tech",)),
    Interest("art",           "Art",                     "palette",             ("culture",)),
    Interest("movies-tv",     "Movies & TV",             "film",                ("culture", "film-tv")),
    Interest("ai",            "Artificial Intelligence", "sparkles",            ("tech", "ai")),
    Interest("gaming",        "Gaming",                  "gamepad",             ("culture", "internet-culture")),
    Interest("crypto",        "Cryptocurrency",          "bitcoin",             ("money",)),
    Interest("nfl",           "NFL",                     "football",            ("sports",)),
    Interest("anime",         "Anime",                   "anime",               ("culture", "film-tv")),
    Interest("travel",        "Travel",                  "luggage",             ("culture",)),
    Interest("food-drink",    "Food & Drink",            "chef",                ("culture", "food")),
    Interest("baseball",      "Baseball",                "baseball",            ("sports",)),
    Interest("basketball",    "Basketball",              "basketball",          ("sports",)),
    Interest("beauty",        "Beauty",                  "beauty",              ("culture",)),
    Interest("boxing",        "Boxing",                  "boxing",              ("sports",)),
    Interest("career",        "Career",                  "briefcase-business",  ("business",)),
    Interest("cars",          "Cars",                    "car-front",           ("tech",)),
    Interest("pets",          "Pets",                    "paw",                 ("culture",)),
    Interest("celebs",        "Celebs",                  "star",                ("culture",)),
    Interest("music",         "Music",                   "note",                ("culture", "music")),
    Interest("country-music", "Country Music",           "guitar",              ("culture", "music")),
    Interest("news",          "News",                    "news",                ("world",)),
    Interest("dance",         "Dance",                   "disco",               ("culture",)),
    Interest("dating",        "Dating & Relationships",  "hearts",              ("health", "mind")),
    Interest("design",        "Design",                  "design",              ("culture",)),
    Interest("education",     "Education",               "school",              ("science",)),
    Interest("electronic",    "Electronic Music",        "disc-3",              ("culture", "music")),
    Interest("startups",      "Startups",                "rocket",              ("business", "founders")),
    Interest("esports",       "Esports",                 "joystick",            ("culture", "internet-culture")),
    Interest("family",        "Marriage & Family",       "family",              ("health", "mind")),
    Interest("fashion",       "Fashion",                 "shirt",               ("culture",)),
    Interest("pop",           "Pop",                     "mic-vocal",           ("culture", "music")),
    Interest("golf",          "Golf",                    "golf",                ("sports",)),
    Interest("kpop",          "K-pop",                   "music-2",             ("culture", "music")),
    Interest("memes",         "Memes",                   "meme",                ("culture", "internet-culture")),
    Interest("health",        "Health & Fitness",        "pulse",               ("health", "fitness")),
    Interest("mma",           "MMA & Wrestling",         "hand-fist",           ("sports",)),
    Interest("motorsport",    "Racing & Motorsports",    "flag-triangle-right", ("sports",)),
    Interest("motorcycles",   "Motorcycles",             "motorbike",           ("sports",)),
    Interest("nature",        "Nature & Outdoors",       "tree",                ("science",)),
    Interest("hockey",        "Ice Hockey",              "hockey",              ("sports",)),
    Interest("olympics",      "Olympics",                "rings",               ("sports",)),
    Interest("personal-fin",  "Personal Finance",        "wallet",              ("money",)),
    Interest("photography",   "Photography",             "camera",              ("culture",)),
    Interest("podcasts",      "Podcasts",                "podcast",             ("culture", "media-business")),
    Interest("real-estate",   "Real Estate",             "home",                ("money", "housing")),
    Interest("robotics",      "Robotics",                "robot",               ("tech",)),
    Interest("rock",          "Rock",                    "guitar-electric",     ("culture", "music")),
    Interest("rugby",         "Rugby",                   "rugby",               ("sports",)),
    Interest("shopping",      "Shopping",                "bag",                 ("money", "consumer-prices")),
    Interest("snow-sports",   "Snow Sports",             "snow",                ("sports",)),
    Interest("software",      "Software Development",    "code",                ("tech", "platforms")),
    Interest("space",         "Space",                   "orbit",               ("science", "space")),
    Interest("tennis",        "Tennis",                  "tennis",              ("sports",)),
    Interest("home-garden",   "Home & Garden",           "flower",              ("money", "housing")),
    Interest("cricket",       "Cricket",                 "cricket",             ("sports",)),
    Interest("formula1",      "Formula 1",               "car",                 ("sports",)),
    Interest("cycling",       "Cycling",                 "bike",                ("sports", "fitness")),
    Interest("jpop",          "J-pop",                   "music-4",             ("culture", "music")),
    Interest("concerts",      "Concerts",                "ticket",              ("culture", "music")),
    Interest("hiphop",        "Hip Hop",                 "mic",                 ("culture", "music")),
    Interest("jazz",          "Jazz",                    "piano",               ("culture", "music")),
    Interest("crime",         "Crime",                   "siren",               ("world",)),
    Interest("elections",     "Elections",               "vote",                ("world", "elections")),
    Interest("biotech",       "Biotech",                 "dna",                 ("science", "body-science")),
    Interest("mental-health", "Mental Health",           "brain",               ("health", "mind")),
    Interest("digital-art",   "Digital Art",             "brush",               ("culture",)),
)

CATALOGUE_BY_ID: dict[str, Interest] = {i.id: i for i in INTEREST_CATALOGUE}

#: What a followed subject can be narrowed to, for a DailyFAM mix (§137).
#:
#: Following "NFL" is a start; most people mean their team. When a catalogue
#: subject is followed in a mix, the picker asks "Anything specific in NFL?"
#: and offers these, and each one picked becomes its own daily briefing
#: (`f:nfl~Eagles` - see `mixes.py`). `noun` is what the thing is called for
#: this subject, so the question reads "Type a team" for football and "Type a
#: company or index" for stocks.
#:
#: **Suggestions, never a whitelist.** Anything typed into the box is
#: accepted, because no list of the world's teams is both complete and short
#: enough to ship. These are also what the picker's search reaches into, so
#: typing "eagles" offers "Eagles - NFL" without the listener having to know
#: which subject holds it; a team not listed here is still followed by
#: typing it. A subject with no entry gets a generic noun and no chips.
#:
#: Held here rather than in the interface so there is one copy, served with
#: the catalogue on `/api/preferences`, for the web app and the iOS app alike.
FOCUS_HINTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "soccer": ("team or league", ("Arsenal", "Real Madrid", "Barcelona", "Man City",
               "Liverpool", "Inter Miami", "USMNT", "San Diego FC",
               "Premier League", "Champions League")),
    "nfl": ("team", ("Eagles", "Chiefs", "Cowboys", "49ers", "Bills", "Ravens",
            "Packers", "Chargers", "Lions", "Bears")),
    "basketball": ("team", ("Lakers", "Celtics", "Warriors", "Knicks", "Nuggets",
                   "Thunder", "76ers", "Heat", "March Madness", "WNBA")),
    "baseball": ("team", ("Padres", "Dodgers", "Yankees", "Mets", "Cubs",
                 "Red Sox", "Braves", "Astros", "Phillies", "Giants")),
    "hockey": ("team", ("Rangers", "Maple Leafs", "Oilers", "Bruins", "Panthers",
               "Golden Knights", "Kings", "Ducks")),
    "formula1": ("team or driver", ("Ferrari", "McLaren", "Red Bull", "Mercedes",
                 "Max Verstappen", "Lewis Hamilton", "Lando Norris")),
    "motorsport": ("series or driver", ("NASCAR", "IndyCar", "MotoGP", "WEC")),
    "tennis": ("player or tournament", ("Carlos Alcaraz", "Jannik Sinner",
               "Coco Gauff", "Aryna Sabalenka", "Wimbledon", "US Open")),
    "golf": ("player or tour", ("Scottie Scheffler", "Rory McIlroy", "LIV Golf",
             "PGA Tour", "The Masters")),
    "mma": ("fighter or promotion", ("UFC", "WWE", "PFL")),
    "boxing": ("fighter", ("Canelo \u00c1lvarez", "Naoya Inoue", "Oleksandr Usyk")),
    "cricket": ("team", ("India", "England", "Australia", "IPL")),
    "rugby": ("team", ("All Blacks", "Springboks", "England", "Six Nations")),
    "olympics": ("sport or team", ("Team USA", "LA 2028", "Track & field", "Swimming")),
    "sports": ("team or sport", ("Eagles", "Padres", "Lakers", "Arsenal", "F1", "UFC")),
    "stocks": ("company or index", ("S&P 500", "Nasdaq", "Nvidia", "Apple", "Tesla",
               "The Fed", "Interest rates")),
    "crypto": ("coin", ("Bitcoin", "Ethereum", "Solana", "Stablecoins")),
    "business": ("company or industry", ("Apple", "Amazon", "Nvidia", "Airlines", "Retail")),
    "startups": ("company or sector", ("OpenAI", "Anthropic", "Y Combinator",
                 "Climate tech", "Fintech")),
    "ai": ("company or area", ("Anthropic", "OpenAI", "Google DeepMind",
           "AI regulation", "AI agents", "Robotics")),
    "technology": ("company or product", ("Apple", "Google", "Microsoft", "Meta",
                   "Smartphones", "Chips")),
    "politics": ("place or issue", ("Congress", "The White House", "California",
                 "Supreme Court", "Immigration", "Economy")),
    "elections": ("race or place", ("2026 midterms", "California", "Senate races",
                  "Governor races")),
    "news": ("place", ("San Diego", "California", "Europe", "Middle East", "Asia")),
    "movies-tv": ("show, studio or franchise", ("Marvel", "Netflix", "HBO", "Oscars",
                  "Star Wars")),
    "music": ("artist or genre", ("Taylor Swift", "Beyonc\u00e9", "Drake",
              "New releases", "Tours")),
    "gaming": ("game or platform", ("Nintendo", "PlayStation", "Xbox", "GTA VI",
               "Fortnite")),
    "esports": ("game or team", ("League of Legends", "Valorant", "CS2", "Fortnite")),
    "real-estate": ("market", ("San Diego", "California", "Mortgage rates", "Rentals")),
    "space": ("mission or company", ("SpaceX", "NASA", "Artemis", "Blue Origin")),
    "health": ("area", ("Running", "Strength training", "Nutrition", "Sleep")),
}

#: The subject a facet's episodes are filed under when nothing more specific
#: is named (§181): "add [this topic] to a DailyFAM mix" on the player.
FACET_SUBJECT: dict[str, str] = {
    "sports": "sports", "money": "stocks", "world": "news", "tech": "technology",
    "science": "science", "business": "business", "health": "health",
}
#: Subjects whose suggestions repeat another subject's (every team in
#: "sports" is also in its league) or are too broad to name a topic.
_SUBJECT_HINTS_SKIPPED = frozenset({"sports"})


def episode_subject(text: str) -> tuple[str, str]:
    """(catalogue id, focus) for what an episode is about, or ("", "").

    The player's (+) asks this (§181): an episode is added to a DailyFAM mix
    as the *topic* it falls into, a followed subject (`f:nfl`) narrowed to
    the specific it names when it names one of `FOCUS_HINTS` (`f:nfl~Eagles`).
    In order, and never a model call:

    1. a suggested specific named in the text, the first named (the longer
       of two starting together) - where two subjects suggest it ("Apple"),
       the one the text's tags agree with;
    2. a catalogue subject named by its own label ("Formula 1", "NFL");
    3. a catalogue subject whose subtag the text carries (`ai`, `space`);
    4. the subject standing for the text's facet (`FACET_SUBJECT`).
    """
    raw = (text or "").strip()
    if not raw:
        return "", ""
    low = " " + " ".join(_WORD.findall(raw.lower())) + " "
    tags = set(tags_for_text(raw))

    def named(phrase: str) -> bool:
        words = " ".join(_WORD.findall(phrase.lower()))
        return bool(words) and (" " + words + " ") in low

    hits = []
    for subject, (_noun, hints) in FOCUS_HINTS.items():
        if subject in _SUBJECT_HINTS_SKIPPED or subject not in CATALOGUE_BY_ID:
            continue
        agree = len(tags & set(CATALOGUE_BY_ID[subject].tags))
        for hint in hints:
            if named(hint):
                words = " " + " ".join(_WORD.findall(hint.lower())) + " "
                hits.append((low.index(words), -len(hint), -agree, subject, hint))
    if hits:
        hits.sort(key=lambda h: h[:3])
        return hits[0][3], hits[0][4]
    labels = sorted(INTEREST_CATALOGUE, key=lambda i: -len(i.label))
    for item in labels:
        if named(item.label) or named(item.id.replace("-", " ")):
            return item.id, ""
    for item in INTEREST_CATALOGUE:
        if len(item.tags) > 1 and item.tags[1] in tags:
            return item.id, ""
    for facet, subject in FACET_SUBJECT.items():
        if facet in tags and subject in CATALOGUE_BY_ID:
            return subject, ""
    return "", ""


#: Every subtag, and the facet it lives under.
#:
#: **Why this exists.** Eight tags over a twenty-eight topic bank cannot
#: express a preference finely enough to rank one. Measured before this was
#: added: a listener whose entire history was `tech` had exactly four topics
#: with any positive affinity and three of them scored *identically*
#: (0.7071), so the grid they were shown was one real recommendation followed
#: by `topic.id` in alphabetical order. That is not a tuning problem -
#: no weight or half-life fixes a scoring function whose inputs only take
#: twenty distinct values - it is a vocabulary problem, and this is the
#: vocabulary.
#:
#: A subtag never replaces its facet, it refines it: a topic carries both, and
#: `tags_for_text` adds the parent to every subtag it matches. So a listener
#: who chose "Technology" in the intro still matches every tech episode, and
#: one who has only ever finished episodes about chips now outranks them
#: against each other. Nothing that worked on the eight stops working.
TAG_PARENT: dict[str, str] = {
    # sport
    "sports-business": "sports", "sports-performance": "sports",
    "sports-drama": "sports",
    # business
    "founders": "business", "media-business": "business",
    "strategy": "business", "supply-chain": "business",
    # money
    "macro": "money", "housing": "money", "commodities": "money",
    "consumer-prices": "money",
    # tech
    "ai": "tech", "chips": "tech", "platforms": "tech",
    # science
    "space": "science", "body-science": "science", "energy": "science",
    # health
    "sleep": "health", "mind": "health", "habits": "health",
    "longevity": "health", "fitness": "health",
    # culture
    "film-tv": "culture", "music": "culture", "food": "culture",
    "internet-culture": "culture",
    # world
    "geopolitics": "world", "elections": "world", "cities": "world",
}

#: Keywords for the subtags. Same dumb set-intersection as the facets above
#: and the same trade: a wrong tag costs one mediocre recommendation. A miss
#: here is cheaper still than a miss on a facet, because the facet's own
#: keywords are unchanged and still catch the episode - a subtag only ever
#: adds resolution, it never takes the topic out of its facet.
SUBTAG_WORDS: dict[str, tuple[str, ...]] = {
    "sports-business": ("nil", "salary", "cap", "transfer", "stadium",
                        "contract", "sponsorship", "franchise", "wages"),
    "sports-performance": ("training", "fitness", "conditioning", "technique",
                           "swing", "endurance", "recovery"),
    "sports-drama": ("rivalry", "upset", "comeback", "trade", "scandal"),
    "founders": ("founder", "startup", "ceo", "entrepreneur", "cofounder"),
    "media-business": ("streaming", "studio", "subscriber", "catalogue",
                       "broadcast", "licensing"),
    "strategy": ("pricing", "margin", "moat", "positioning", "competition"),
    "supply-chain": ("supply", "logistics", "shipping", "factory",
                     "warehouse", "distribution", "freight"),
    "macro": ("fed", "inflation", "rates", "recession", "gdp",
              "unemployment", "monetary"),
    "housing": ("housing", "mortgage", "rent", "property", "homes"),
    "commodities": ("oil", "gas", "copper", "wheat", "barrel", "commodity"),
    "consumer-prices": ("price", "prices", "cost", "checkout", "discount"),
    "ai": ("ai", "model", "agent", "llm", "training", "inference",
           "neural", "chatbot"),
    "chips": ("chip", "chips", "semiconductor", "fab", "foundry",
              "wafer", "lithography"),
    "platforms": ("platform", "feed", "algorithm", "app", "social",
                  "viral", "engagement"),
    "space": ("space", "rocket", "orbit", "satellite", "launch", "mars",
              "moon"),
    "body-science": ("brain", "genome", "cell", "biology", "neuroscience",
                     "metabolism", "immune"),
    "energy": ("grid", "solar", "wind", "nuclear", "battery", "renewable",
               "electricity"),
    "sleep": ("sleep", "insomnia", "circadian", "nap", "rest"),
    "mind": ("anxiety", "stress", "mindset", "motivation", "focus",
             "therapy", "mental", "worry"),
    "habits": ("habit", "habits", "routine", "discipline", "willpower",
               "morning"),
    "longevity": ("longevity", "ageing", "aging", "lifespan", "supplement"),
    "fitness": ("exercise", "workout", "strength", "cardio", "athlete"),
    "film-tv": ("film", "movie", "hollywood", "series", "actor", "director",
                "box"),
    "music": ("song", "album", "artist", "band", "chart", "tour"),
    "food": ("restaurant", "chef", "menu", "kitchen", "dining", "cuisine"),
    "internet-culture": ("meme", "creator", "influencer", "trend",
                         "attention", "scroll"),
    "geopolitics": ("sanctions", "treaty", "strait", "border", "alliance",
                    "diplomacy", "tariff"),
    "elections": ("election", "ballot", "vote", "voter", "poll", "campaign"),
    "cities": ("city", "transit", "infrastructure", "urban", "housing"),
}

# One vocabulary from here down: facets and subtags in a single table, so
# every lookup is one dict and a tag is a tag. TAG_PARENT is what says which
# of them a listener could have chosen in the intro.
TAG_WORDS = {**TAG_WORDS, **SUBTAG_WORDS}


#: Words that say which facet's *picture* a story wears, and nothing more
#: (§286). The day's hard news - crime, courts, politics - carried no tag, so
#: its tile borrowed a hashed picture and that picture's facet ("BUSINESS")
#: as its label. Kept out of `TAG_WORDS` on purpose: those feed taste, event
#: tags and §187's field vouching, and "Curry's shooting slump", "Arsenal's
#: attack" or "the club president" would have filed a sports fan's searches
#: under World.
PICTURE_WORDS: dict[str, tuple[str, ...]] = {
    "world": ("shooting", "gunman", "police", "senator", "senate",
              "congress", "congressman", "congresswoman", "lawmaker",
              "lawmakers", "probe", "investigation", "indicted", "indictment",
              "president", "presidential", "parliament", "minister",
              "fbi", "attack", "attacks", "killed"),
}


def picture_facets(text: str) -> tuple[str, ...]:
    """The facets whose picture `text` may wear, **strongest first**: its
    tags' facets, then `PICTURE_WORDS` - but only when its tags name no facet
    at all, so a sports question that says "attack" keeps the sport picture.

    Strongest first because the picture takes the first one painted (11.9):
    they were alphabetical, so "PGA Tour" - culture by "tour", sport by the
    league - wore the culture picture. The order is the facet of the most
    specific node of the tree the words name, then a sport the words name
    (a league or team, `_names_a_sport`), then the facet with the most
    keywords in the words, alphabetical only to break a tie."""
    found = [t for t in tags_for_text(text) if t in FACETS]
    words = set(_WORD.findall((text or "").lower()))
    if len(found) > 1:
        # Read once for every facet being ranked: the tree's match and the
        # sports catalogues are the costly part.
        tree = category_tree()
        matched = tree.match(text or "")
        sport = "sports" in found and _names_a_sport(text)
        return tuple(sorted(found, key=lambda f: (
            _facet_strength(tree, matched, words, f, sport), f)))
    if found:
        return tuple(found)
    return tuple(sorted(f for f, keys in PICTURE_WORDS.items()
                        if words & set(keys)))


def _facet_strength(tree, matched, words, facet: str, sport: bool) -> tuple:
    """A sort key for `picture_facets`: lower is stronger."""
    deepest = -1
    for node in matched:
        if _root_facet(node) == facet:
            deepest = max(deepest, tree.depth_of(node))
    hits = sum(len(words & set(keys)) for tag, keys in TAG_WORDS.items()
               if tag == facet or TAG_PARENT.get(tag) == facet)
    return (-deepest, 0 if facet == "sports" and sport else 1, -hits)

#: What one declared interest is worth in `taste`, **added after the
#: behaviour has been normalised, and never decayed or outvoted** (§202, at
#: the owner's direction: "A person's selected interests SHOULD NOT fade in
#: weight at any point in time ... and is the only part that they have
#: intentional influence over").
#:
#: It used to be 1.0 *before* normalisation - a starting position that a
#: few weeks of listening shrank to a tenth of the peak. Now behaviour is
#: scaled to a peak of 1.0 first and each chosen interest then sits at this
#: on top of whatever behaviour says - **twice** the single thing this
#: listener plays most ("make interests chosen at sign-up much more
#: weighted"), on the first day and in the second year alike. Skips cannot
#: take it below this: behaviour only ever adds to a chosen interest.
#:
#: Both kinds of choice count: the eight facets (`preferences.interests`)
#: and the named subjects from the interests page (`preferences.topics`),
#: each resolved into the tree by `interest_shares`, so choosing "NFL" also
#: lifts American football and sport by `ANCESTOR_SHARE` per level.
INTEREST_WEIGHT = 2.0

#: What a tile is worth for **saying a chosen interest by name** (§695), on
#: top of whatever its tags match. The tag vocabulary knew nothing of
#: "Taylor Swift", "Tesla" or "Boston sports" - 94 of 208 plausible typed
#: interests reached the ranker as nothing at all - so a story naming one
#: scored zero for the listener who had asked for exactly it.
FOLLOWED_NAME_AFFINITY = INTEREST_WEIGHT

#: The id every composed interest tile starts with (`interest_topics`).
INTEREST_TILE_PREFIX = "int-"

#: Whether the composed "X: What's New This Week" tiles stand on Made for
#: you and its View more. **Off** (§720, the owner 11.29: "This is NOT the
#: solution to displaying the topics people are interested in ... This
#: should not be the way to do it on 'made for you' or 'myFAM playlists'").
#: A chosen subject reaches the rail as real things about it - the watcher's
#: events, stories that name it, the subject next door (§706, §713) - and
#: never as a standing tile that says nothing happened. The tiles are still
#: composed: they decide the cold start (a listener who chose something is
#: not shown Start here) and an installed client's old tile id still plays
#: (`app._served_tile_query`).
INTEREST_TILES_ON_RAIL = False

#: How many composed interest tiles lead Made for you once a listener has
#: played something. Half the rail: the other half stays the ranking's, and
#: the top-up reads the rest of them before anything generic. **Before the
#: first play the whole rail may be theirs** (`build_feed`): what they chose
#: is then all FAM knows, and the first open is the one being judged.
INTEREST_LEAD = 2

#: A composed tile offered this often and never taken stops leading.
INTEREST_LEAD_DAMP = 0.5

#: Words that turn a place into "that place's teams": "Boston sports".
_FAN_WORDS = frozenset({"sports", "sport", "teams", "team", "fan", "fans"})
#: A team's own sport said after its name ("Lakers basketball"): dropped
#: only to read one team (`_teams_named`), never to find a city's (§739).
_TEAM_SPORT_WORDS = frozenset({"basketball", "football", "baseball", "hockey",
                               "nba", "nfl", "mlb", "nhl", "game", "games"})

#: How much of a signal on a subject reaches each heading above it (§202).
#:
#: "If I consistently listen to content about the Cincinnati Bengals, that
#: should be under [sports, american football, bengals]. The algorithm should
#: know that I am interested in the Bengals, but also relate that to the
#: sport of football as a whole." The most specific tag an event carries
#: takes its whole weight; its parent takes this share, its grandparent this
#: share squared, and so on up to the facet. So the Bengals are the strongest
#: thing in that listener's profile, the NFL and American football are real
#: and smaller, and sport as a whole is smaller still - where before every
#: level got the full weight and the facet, summed over everything, was
#: always the peak.
#:
#: Specific stories still win when they exist: `_affinity` multiplies a
#: tag's profile weight by how specific the tag is (`tag_weight`), so a
#: Bengals story outranks a general NFL one, which outranks a general sports
#: one - and when there is no Bengals story, the NFL and football tiles are
#: what the shares above put next.
ANCESTOR_SHARE = 0.6

_WORD = re.compile(r"[a-z0-9]+")

#: The grown vocabulary, opened once per process.
#:
#: Lazy rather than module-level, for the reason every store in this app is
#: lazy: `data_path` reads the environment at call time, so a test that sets
#: `CATEGORIES_DB` and imports this module has to get the database it asked
#: for. Cached afterwards because `match()` is called for every tile on a
#: browse page and opening a connection per call would be the cost this
#: module is arranged to avoid.
_CATEGORIES = None


def category_tree() -> "categories.CategoryStore":
    """The tree, opened on first use. Never raises.

    A failure here returns an empty tree rather than propagating, which means
    the feed falls back to the hand-written vocabulary - the one every
    deployment ran on before this existed. The rule the whole module keeps: a
    vocabulary that grows itself may add resolution and may never take the
    page away.
    """
    global _CATEGORIES
    if _CATEGORIES is None:
        try:
            _CATEGORIES = categories.CategoryStore()
        except Exception:
            log.exception("could not open the category tree; "
                          "ranking on the hand-written vocabulary alone")
            _CATEGORIES = categories.EmptyTree()
    return _CATEGORIES


def reset_category_tree() -> None:
    """Drop the cached tree. For tests, and after a sweep in another process.

    Takes the tile-tag memo with it. That memo keys itself on the tree's
    `_loaded_at`, so in the ordinary case it would notice on its own - but
    "on its own" there means *two floats from the clock differ*, and a
    sentinel the clock could reproduce is exactly what §113 was. The memo is
    derived from the tree; dropping one drops the other, by construction.
    """
    global _CATEGORIES
    _CATEGORIES = None
    reset_topic_tags()


def tags_for_text(text: str) -> tuple[str, ...]:
    """Best-effort facets and subtags for a free search, so history can rank.

    A matched subtag brings its facet with it. That is what keeps this change
    additive: "how are chips actually made" now carries `chips`, but it still
    carries `tech`, so it counts for a listener who only ever said Technology
    exactly as much as it did before subtags existed. The reverse is not true
    and should not be - matching the facet says nothing about which part of it
    was meant.

    **And the grown vocabulary, which is where the ceiling came off.**
    `TAG_WORDS` is thirty-seven hand-written keyword lists two levels deep;
    `categories.py` is a tree with no depth limit, minted from what listeners
    actually searched for, and a match there brings its whole ancestry with
    it for exactly the reason a subtag brings its facet. So "the cincinnati
    bengals game" carries `sports` from the keyword map and, once enough
    people have asked about them, `cincinnati bengals`, `nfl` and
    `american football` from the tree.

    The two vocabularies cannot collide: `categories.mint` refuses to mint a
    phrase that is already a facet, so no key in the returned tuple means two
    different things.

    Returned sorted for a stable order. These tuples are written into the
    event log and compared in tests, and dict iteration order is a poor thing
    to have quietly load-bearing underneath either.
    """
    words = set(_WORD.findall(text.lower()))
    hits = {tag: words & set(keys) for tag, keys in TAG_WORDS.items()}
    found = {tag for tag, hit in hits.items() if hit}
    tree_found = set(category_tree().match(text))
    shared = {tag for tag in found
              if hits[tag] <= SPORT_SHARED_WORDS
              and "sports" not in (tag, TAG_PARENT.get(tag))}
    if shared and ("sports" in tree_found or _names_a_sport(text)):
        # 11.9: "PGA Tour" was music, so culture, by "tour" alone. A word a
        # sport shares with another field says nothing about that field
        # once the words name a sport.
        found -= shared
    found |= {TAG_PARENT[tag] for tag in found if tag in TAG_PARENT}
    found |= tree_found
    if "sports" not in found and _names_a_sport(text):
        found.add("sports")
    return tuple(sorted(found))


#: Words a sport shares with another field's keywords (11.9): "the PGA
#: Tour", "the World Series", "a box score". On their own they file a
#: question under music or film; beside a named sport they file nothing.
SPORT_SHARED_WORDS = frozenset({"tour", "series", "box", "chart"})


def _names_a_sport(text: str) -> bool:
    """Whether the words name a sport or a team FAM already knows (§187).

    Two readings: a sport's own words ("stanley cup", "grand prix", every
    league's name in `balldontlie.LEAGUES`) and a team from a league
    catalogue this deployment has already read (`balldontlie_scores.TEAMS`,
    "Maple Leafs game") - so a question the scoreboard would answer is also
    filed under sport by the ranker. Cached catalogues only: this never
    spends a request, and with none read it is the sport words alone.
    """
    if not text:
        return False
    try:
        import balldontlie_scores

        # The answer for these words until a catalogue changes (§798): a
        # profile asked it for every text it had heard, each a scan of every
        # team in every league - 34 s for /api/profile/stats.
        stamp = tuple(sorted((k, v[0] if v else 0.0)
                             for k, v in list(balldontlie_scores.TEAMS.items())))
        if _SPORT_MEMO.get("stamp") != stamp:
            _SPORT_MEMO.clear()
            _SPORT_MEMO["stamp"] = stamp
        kept = _SPORT_MEMO.get(text)
        if kept is not None:
            return kept
        answer = _names_a_sport_now(text, balldontlie_scores)
        if len(_SPORT_MEMO) > MAX_SPORT_MEMO:
            _SPORT_MEMO.clear()
            _SPORT_MEMO["stamp"] = stamp
        _SPORT_MEMO[text] = answer
        return answer
    except Exception:  # noqa: BLE001 - a vocabulary never takes the page away
        log.exception("could not read the sports vocabulary")
    return False


#: `_names_a_sport`'s answers, by text, for one generation of the catalogues.
_SPORT_MEMO: dict = {}
MAX_SPORT_MEMO = 20000


def _names_a_sport_now(text: str, balldontlie_scores) -> bool:
    """`_names_a_sport` without its memo."""
    words = _WORD.findall(text.lower())
    single, phrases = _sport_vocabulary()
    if single.intersection(words):
        return True
    if phrases:
        padded = " " + " ".join(words) + " "
        if any(phrase in padded for phrase in phrases):
            return True
    for held in list(balldontlie_scores.TEAMS.values()):
        if held and balldontlie_scores.teams_named(
                list(held[1].values()), text, "", nicknames=True, one=False):
            return True
    return False


#: Words that say nothing about a subject. Kept short on purpose: this list
#: only has to stop `familiar_words` matching a tile on "the" and "what", and
#: a long one starts quietly deciding that real subjects are noise.
FAMILIAR_STOPWORDS = frozenset("""
a an and are as at be been but by can did do does for from had has have how
in into is it its just like made make more most new not now of off on one or
our out over should so than that the their them then there these they this
to too until up was way we were what when where which who why will with would
you your about after again all any because before being between both down
each few here him his i if me my no nor only other own same she some such
their theirs through under very
""".split())

#: How long a word has to be before it counts as a subject word.
FAMILIAR_MIN_WORD = 3


_TEAM_SHORTS: dict = {}


def _team_shorts_by_full() -> dict:
    """`{full team name: (short names,)}`, from
    `category_seed.team_short_names` (§739). Built once."""
    if not _TEAM_SHORTS:
        try:
            import category_seed

            out: dict = {}
            for short, full in category_seed.team_short_names().items():
                out.setdefault(full, ())
                out[full] += (short,)
            _TEAM_SHORTS.update(out or {"": ()})
        except Exception:  # noqa: BLE001 - full names still match
            log.exception("could not read the teams' short names")
            return {}
    return _TEAM_SHORTS


class FamiliarWords(frozenset):
    """`familiar_words`' answer: the words, and the field each was used in.

    A frozenset of every word, exactly as before, so every caller that only
    asks "have they said this" is unchanged. `filed` adds the second half
    (§187): word -> the facets of the events it came from, with `UNFILED`
    for an event the vocabulary could not place. A word absent from `filed`
    - a place word, or a set a test built by hand - counts in every field.
    """

    filed: dict
    #: The subjects this listener **chose**, as phrases (§695,
    #: `followed_names`). A tile that says one in order is on subject in any
    #: field: an interest is the one thing they told FAM on purpose.
    names: tuple

    def __new__(cls, words=(), filed=None, names=()):
        self = super().__new__(cls, words)
        self.filed = dict(filed or {})
        self.names = tuple(names or ())
        # Each name's words, split once, and what each tile was found to
        # name: `followed_name` is asked several times a tile on every page
        # (§697 - it re-split every name each time).
        # A followed team is said by its short name too (§739): "Lakers
        # rally past the Suns" is about the Los Angeles Lakers. Only a short
        # name that means nothing but the team (`team_short_names`).
        shorts = _team_shorts_by_full()
        # A school's sport (§920, "alabama football") is said as the school's
        # side ("Alabama Crimson Tide") and its other names too.
        # The side alone is the broadest phrase, read after every other name
        # so "Alabama Crimson Tide softball" is the softball follow's.
        self.name_words = tuple(
            (n, tuple(_WORD.findall(said.lower())))
            for n in self.names
            for said in (n,) + shorts.get(n, ()) + _college_said(n)[0]) + tuple(
            (n, tuple(_WORD.findall(said.lower())))
            for n in self.names for said in _college_said(n)[1])
        self.named = {}
        return self

    def __or__(self, other):
        # The added words are unfiled-and-unscoped (a place counts
        # everywhere), so they join the set without joining `filed`.
        return FamiliarWords(frozenset(self) | frozenset(other), self.filed,
                             self.names)

    def naming(self, names) -> "FamiliarWords":
        """The same words, with the listener's chosen subjects beside them."""
        return FamiliarWords(frozenset(self), self.filed, names)

    __ror__ = __or__


#: The field a word from an uncategorised event is filed under (§187).
UNFILED = "?"


_SPORT_VOCAB: Optional[tuple] = None


#: Words that name a sport outright, beside every league's own names
#: (`balldontlie.LEAGUES`). Vocabulary, not a provider: a sport FAM has no
#: scoreboard for is still sport to the ranker.
SPORT_WORDS = (
    "american football", "touchdown", "quarterback", "super bowl",
    "soccer", "europa league", "fa cup", "basketball", "euroleague",
    "world series", "innings", "hockey", "khl", "stanley cup", "ahl",
    "rugby", "six nations", "top 14", "super rugby", "nrl",
    "premiership rugby", "all blacks", "springboks", "volleyball",
    "superlega", "plusliga", "afl", "australian football", "aussie rules",
    "australian rules", "grand prix", "bellator", "pfl",
    "mixed martial arts", "fifa")


def _sport_vocabulary() -> tuple:
    """The sport words, split once: one-word names as a set and longer ones
    as padded phrases, so `_names_a_sport` is a set lookup per question
    rather than a scan of every league per word."""
    global _SPORT_VOCAB
    if _SPORT_VOCAB is None:
        import balldontlie

        every = list(SPORT_WORDS)
        for league in balldontlie.LEAGUES.values():
            every.extend(league.words)
        single, phrases = set(), []
        for word in every:
            parts = _WORD.findall(word.lower())
            if len(parts) == 1:
                single.add(parts[0])
            elif parts:
                phrases.append(" " + " ".join(parts) + " ")
        _SPORT_VOCAB = (frozenset(single), tuple(phrases))
    return _SPORT_VOCAB


#: `_event_fields`' answer per (text, stored tags), for one tree generation
#: and one set of read team catalogues. A listener's history is the same
#: rows on every page, so without this each page re-filed every event they
#: ever had - measured at ~90ms for a thousand (§187). Bounded like
#: `_TAG_MEMO`, and dropped wholesale when either input changes.
_FIELD_MEMO: dict = {}
_FIELD_MEMO_KEY: tuple = ()
MAX_FIELD_MEMO = 20000


def familiar_words(events: Iterable[Event]) -> FamiliarWords:
    """Every subject word this listener has actually said or played.

    Read off the event log's own `text` - the question they typed, the tile
    they tapped - which is the only record in FAM of *what* somebody was
    interested in rather than which of eight headings it lived under.

    This exists because the tag vocabulary cannot answer the complaint it is
    used for. There is no tag for the NFL and none for college football; both
    are `sports`, and no weighting distinguishes them because nothing in the
    vocabulary knows they are different. What is knowable without inventing a
    vocabulary is whether the words on a tile have ever appeared in anything
    this listener did, and that is a measurement rather than a guess.

    Deliberately crude, in the same way `tags_for_text` is deliberately crude.
    A set intersection over lower-cased words, no stemming, no embedding, no
    model call. A miss costs one tile being damped that need not have been,
    which is a damping and not a filter - see `BROAD_MATCH_PENALTY`.

    **Each word is filed under the field it was used in** (§187). One search
    about a flight to Tel Aviv made "tel" and "aviv" familiar, and so every
    Maccabi Tel Aviv fixture "named something they follow". A word now
    vouches for a live story only in the field of the event it came from -
    see `_subject_is_familiar`.
    """
    out: set[str] = set()
    filed: dict[str, set] = {}
    for event in events:
        # A subject waved off is not one they are familiar with (11.3 #2).
        if not event.text or event.kind == NOT_INTERESTED:
            continue
        words = [w for w in _WORD.findall(event.text.lower())
                 if len(w) >= FAMILIAR_MIN_WORD and w not in FAMILIAR_STOPWORDS]
        if not words:
            continue
        fields = _event_fields(event) or {UNFILED}
        for word in words:
            out.add(word)
            filed.setdefault(word, set()).update(fields)
    return FamiliarWords(out, {w: frozenset(f) for w, f in filed.items()})


def _event_fields(event: Event) -> set:
    """The facets one event was about: its stored tags and what its words say
    today, each folded to the heading it sits under."""
    global _FIELD_MEMO, _FIELD_MEMO_KEY
    try:
        import balldontlie_scores

        teams = tuple(sorted((k, v[0]) for k, v in
                             balldontlie_scores.TEAMS.items() if v))
    except Exception:  # noqa: BLE001
        teams = ()
    generation = (getattr(category_tree(), "_loaded_at", 0.0), teams)
    if generation != _FIELD_MEMO_KEY:
        _FIELD_MEMO = {}
        _FIELD_MEMO_KEY = generation
    key = (event.text or "", tuple(event.tags or ()))
    found = _FIELD_MEMO.get(key)
    if found is not None:
        return set(found)
    tags = set(event.tags or ())
    try:
        tags |= set(tags_for_text(event.text or ""))
    except Exception:  # noqa: BLE001 - a vocabulary never takes the page away
        log.exception("could not file %r", event.text)
    fields = frozenset(f for f in (_root_facet(t) for t in tags) if f)
    if len(_FIELD_MEMO) < MAX_FIELD_MEMO:
        _FIELD_MEMO[key] = fields
    return set(fields)


def _root_facet(tag: str) -> str:
    """The heading a tag sits under: a facet is its own, a subtag's is its
    parent, a grown category's is the root of its branch. "" when no
    vocabulary knows the tag."""
    if tag in TAG_LABELS:
        return tag
    if tag in TAG_PARENT:
        return TAG_PARENT[tag]
    try:
        chain = category_tree().ancestors(tag)
    except Exception:  # noqa: BLE001
        return ""
    root = chain[-1] if chain else ""
    return root if root in TAG_LABELS else ""


def _tile_facets(topic: Topic) -> set:
    """The headings a tile is filed under, from its declared tags."""
    return {f for f in (_root_facet(t) for t in topic.tags) if f}


def _is_specific(tag: str) -> bool:
    """Whether this tag says something narrower than one of the eight headings.

    Two vocabularies can say it and they are both counted here: a hand-written
    subtag (`TAG_PARENT` holds exactly the tags nobody could have been
    *offered* and everybody's behaviour still reveals) and a grown category
    node, which is the same claim at any depth. `categories.mint` refuses to
    mint a facet or a subtag slug, so the two sets cannot overlap and a facet
    can never arrive here as a category.

    Split out so `tag_weight` and `_is_broad_match` cannot drift about what
    "specific" means. They are the two places that ask, they answer different
    questions with it - how much is this worth, and is this tile broad - and
    the first already counted a category and the second did not.
    """
    if tag in TAG_LABELS:
        return False
    return tag in TAG_PARENT or category_tree().get(tag) is not None


#: How deep a grown category has to be before matching it says this listener
#: and this tile share a *subject* rather than a *field* (§155).
#:
#: Depth 1 is a node straight under one of the eight headings - `football`,
#: `american football`, `basketball`, `markets` - and that is a sport or a
#: genre, not a subject. The seed put `football` there, so every game with the
#: word in it matched it, and so did every listener who had typed it once:
#: one Eagles question made every football fixture in the world "specific".
#: Depth 2 is where the tree starts naming things somebody follows -
#: `college football`, `nfl`, `formula one`.
#:
#: Only `_is_broad_match` asks this. `tag_weight` still counts a depth-1 node
#: as worth more than a heading, which is true - it *is* narrower - and the
#: two questions are different: how much is a match worth, and is it a match
#: on anything more than a field.
SUBJECT_DEPTH = 2


def _names_a_subject(tag: str) -> bool:
    """Whether matching this tag is matching a subject rather than a field."""
    if tag in TAG_LABELS:
        return False
    if tag in TAG_PARENT:
        return True
    tree = category_tree()
    return tree.get(tag) is not None and tree.depth_of(tag) >= SUBJECT_DEPTH


def _is_broad_match(topic: Topic, profile: dict[str, float]) -> bool:
    """True when nothing specific about this tile matches this listener.

    **It reads `topic_tags` and counts a grown category as specific**, and
    that is the half of the vocabulary join that `_affinity` alone did not
    finish. This penalty is documented as answering "the case the vocabulary
    **cannot express**: there is no tag for the NFL and none for college
    football, both are `sports`" - and since §126 the vocabulary *can* express
    it. Left reading the declared tuple, this function damped a live story
    about college football by `BROAD_MATCH_PENALTY` for a listener whose
    profile literally contains `college football`, because the story's only
    hand-written tag is `sports`. The one thing that rescued such a tile was
    `_subject_is_familiar`, which reads raw search words precisely because the
    tags could not say it - so the workaround was carrying a case the
    vocabulary now covers properly.

    A tile the tree says nothing about is unchanged: `topic_tags` returns the
    declared tuple, and the only tags that can be specific in it are subtags,
    which is exactly what this asked before.
    """
    fields = _tile_facets(topic)
    return not any(profile.get(tag, 0.0) > 0 for tag in topic_tags(topic)
                   if _names_a_subject(tag)
                   and _in_field(_root_facet(tag), fields))


def _in_field(root: str, fields: set) -> bool:
    """Whether a subject filed under `root` vouches for a tile filed under
    `fields` (§187). A subject is a subject *in a field*: "israel" is a world
    subject and says nothing about a sports fixture that happens to be played
    there. A tag or tile no vocabulary can place is not refused on that
    ground - the rule only bites where both sides are known."""
    return not root or not fields or root in fields


def _is_local(topic: Topic, local: frozenset[str]) -> bool:
    """Whether this tile is about where the listener says they are.

    Reads the same three strings `_subject_is_familiar` does and answers a
    different question, so the two stay separate functions: one asks whether
    they have been near this subject, this one asks whether they live in it.

    Live stories only. `freshness` is what distinguishes a story from a bank
    topic here, exactly as it does in `rank_from_history`, and it is set by
    `topics_from_stories` and by nothing else.
    """
    if not local or topic.freshness <= 0:
        return False
    words = {w for w in _WORD.findall(
        f"{topic.title} {topic.query} {topic.angle}".lower())
        if len(w) >= FAMILIAR_MIN_WORD and w not in FAMILIAR_STOPWORDS}
    return bool(words & local)


def _subject_is_familiar(topic: Topic, familiar: frozenset[str]) -> bool:
    """Whether this listener has ever been near the words on this tile.

    **A field's own name does not count** (§155). "football", "game",
    "market" are words a listener uses about a whole heading, and every tile
    under that heading carries them - so one Eagles question made every
    football fixture in the world "familiar", which exempted all of them
    from the broad-match rule this check exists to refine. What is left is
    the words that name a thing: a team, a town, a company, a person.
    """
    if names_followed(topic, familiar):
        return True
    if not familiar:
        return False
    generic = _field_words()
    words = {w for w in _WORD.findall(f"{topic.title} {topic.query}".lower())
             if len(w) >= FAMILIAR_MIN_WORD and w not in FAMILIAR_STOPWORDS
             and w not in generic}
    shared = words & familiar
    filed = getattr(familiar, "filed", None)
    if not shared or not filed:
        return bool(shared)
    fields = _tile_facets(topic)
    return any(_word_vouches(filed.get(w), fields) for w in shared)


def followed_name(topic: Topic, familiar) -> str:
    """The chosen subject this tile names, or "" (§695). Whole words, in
    order, in the title or the question - "boston celtics" is in "Boston
    Celtics vs New York Knicks" and "celtic" is in neither."""
    names = getattr(familiar, "name_words", ())
    if not names:
        return ""
    key = (topic.id, topic.title, topic.query)
    found = familiar.named.get(key)
    if found is not None:
        return found
    have = _WORD.findall(f"{topic.title} {topic.query}".lower())
    said = set(have)
    found = ""
    for name, want in names:
        n = len(want)
        if (n and want[0] in said
                and any(tuple(have[i:i + n]) == want
                        for i in range(len(have) - n + 1))):
            found = name
            break
    familiar.named[key] = found
    return found


def names_followed(topic: Topic, familiar) -> bool:
    return bool(followed_name(topic, familiar))


def _word_vouches(used_in, fields: set) -> bool:
    """Whether a word used in `used_in` fields vouches for a tile in `fields`
    (§187). Unfiled (a place, a hand-built set) vouches everywhere. A word
    from an event the vocabulary could place vouches in that field only. A
    word from an event it could not place vouches anywhere **but sport**:
    fixtures are named after their teams and teams after their towns, so a
    city somebody asked about is the one word most likely to name a game
    they have never heard of."""
    if used_in is None or not fields:
        return True
    if used_in & fields:
        return True
    return UNFILED in used_in and "sports" not in fields


#: Words that name a field rather than a subject in it: every word of the
#: eight headings' keyword lists and subtag keyword lists, and every word of
#: a grown category no deeper than one level under a heading. Rebuilt when
#: the tree is.
_FIELD_WORDS: frozenset = frozenset()
_FIELD_WORDS_GEN = -1.0

#: Generic words the keyword lists do not happen to hold but every fixture,
#: price and headline does. Short on purpose, for `FAMILIAR_STOPWORDS`'
#: reason: a long list starts deciding that real subjects are noise.
FIELD_STOPWORDS = frozenset("""
game games match matches fixture fixtures season league team teams score
scores result results win wins won lose lost versus play plays played
player players today tonight week weekend news latest update
""".split())


def _field_words() -> frozenset:
    global _FIELD_WORDS, _FIELD_WORDS_GEN
    tree = category_tree()
    gen = getattr(tree, "_loaded_at", 0.0)
    if gen == _FIELD_WORDS_GEN and _FIELD_WORDS:
        return _FIELD_WORDS
    words: set[str] = set(FIELD_STOPWORDS)
    for slug in TAG_LABELS:
        words.update(_WORD.findall(slug.lower()))
    for keywords in TAG_WORDS.values():
        for phrase in keywords:
            words.update(_WORD.findall(phrase.lower()))
    try:
        for node_id in tree.nodes():
            if tree.depth_of(node_id) < SUBJECT_DEPTH:
                words.update(_WORD.findall(node_id.lower()))
    except Exception:  # noqa: BLE001 - a vocabulary never takes the page away
        log.exception("could not read the category tree for field words")
    _FIELD_WORDS, _FIELD_WORDS_GEN = frozenset(words), gen
    return _FIELD_WORDS


def _off_subject(topic: Topic, profile: dict[str, float],
                 familiar: frozenset, semantic: dict[str, float]) -> bool:
    """A live story this listener has given no sign of caring about.

    Three questions, all of which have to come back "no": does anything
    narrower than a field on the tile match their profile, have they ever
    used a word on it that names a thing, and is it a near paraphrase of
    something they asked for. One definition, read by `rank_from_history`
    and by `learned_rank.features`, because a feature that fires where
    serving does not is skew.
    """
    return (_is_live_story(topic)
            and _is_broad_match(topic, profile)
            and not _follows_markets(topic, profile)
            and not _subject_is_familiar(topic, familiar)
            and not _semantically_near(topic, profile, semantic))


def _semantically_near(topic: Topic, profile: dict[str, float],
                       semantic: dict[str, float]) -> bool:
    """A near paraphrase of something they asked for - **in a field they
    have shown any taste for** (§187). Meaning is measured on words, and a
    fixture between two clubs from a city reads close to a question about
    flying there; the field is what tells a paraphrase from a namesake."""
    if semantic.get(topic.id, 0.0) < _semantic_near():
        return False
    fields = _tile_facets(topic)
    return not fields or any(profile.get(f, 0.0) > 0 for f in fields)


def _follows_markets(topic: Topic, profile: dict[str, float]) -> bool:
    """A market move is on subject for anyone whose taste includes money
    (§187, at the owner's direction: "Markets should also be available in
    the made for you section"). A price move is the money field's own
    subject rather than one corner of it, so the field is enough - the
    reverse of a fixture, where the field ("sport") says nothing about which
    of a thousand games. The variety cap still holds it to its share."""
    # A small move in a company somebody follows is for its followers
    # (§715): it reaches a rail by naming what they follow, never by money
    # alone - the page's own threshold is what a money taste is shown.
    return (getattr(topic, "domain", "") == stories.MARKETS
            and getattr(topic, "source", "") != "Tiingo followed"
            and profile.get("money", 0.0) > 0)


def _far_minor_league(topic: Topic, profile: dict[str, float],
                      continent: str) -> bool:
    """A game in a minor league on another continent that this listener does
    not follow (§187, at the owner's direction: "There should be no
    possibility of it being populated with a niche sports league in a
    continent across the ocean from a person's country").

    Never offered on Made for you, whatever else vouches for it - a word,
    a near paraphrase, a field. Only following a subject on the tile itself
    (a team, a league: `_is_broad_match` says no) brings one back. A
    listener whose continent is unknown is treated as being on none, so a
    minor-league fixture needs a followed subject for them too."""
    if not getattr(topic, "minor_league", False) or not _is_live_story(topic):
        return False
    if not _is_broad_match(topic, profile):
        return False
    import geography

    where = geography.continent_for(topic.geo_scope, topic.geo_key,
                                    topic.countries)
    return not continent or where != continent


def _is_live_story(topic: Topic) -> bool:
    """A tile from the live story pool. `freshness` alone misses one whose
    push has decayed to zero in its last minutes, and the id is minted by
    `stories.story_id` and by nothing else."""
    return topic.freshness > 0 or topic.id.startswith("st-")


def _semantic_near() -> float:
    """`SEMANTIC_NEAR_COSINE` on the scale of the term the ranker is handed."""
    return taste_vectors.SEMANTIC_WEIGHT * max(0.0, (
        (SEMANTIC_NEAR_COSINE - taste_vectors.SEMANTIC_FLOOR)
        / (1.0 - taste_vectors.SEMANTIC_FLOOR)))


def facet_of(tag: str) -> str:
    """The pickable facet a tag belongs to; a facet is its own facet."""
    return TAG_PARENT.get(tag, tag)


def facets_only(tags: Iterable[str]) -> list[str]:
    """Fold a mix of facets and subtags up to facets, keeping first-seen order.

    Anything a *listener* reads - a rail's subjects, a mix's icon - has to
    speak in the eight words they were actually offered. `sleep` is a better
    ranking signal than `health` and a worse sentence: nobody chose it, and
    TAG_LABELS has no word for it on purpose. So the resolution stays inside
    the ranker and the vocabulary that reaches a screen is unchanged.
    """
    out: list[str] = []
    for tag in tags:
        facet = facet_of(tag)
        if facet in TAG_LABELS and facet not in out:
            out.append(facet)
    return out


TOPIC_BANK: tuple[Topic, ...] = (
    Topic("nil-arms-race", "The New College Football Arms Race",
          "Somebody is paying. It isn't who you think.",
          "how NIL money changed college football recruiting", ("sports", "money", "sports-business"), "trophy"),
    Topic("operator-ceos", "Why Founders Are Taking Back Control",
          "The grown-ups were meant to fix it. They didn't.",
          "why boards are keeping founders as CEO", ("business", "founders"), "briefcase"),
    Topic("ai-agents", "Why Everyone Is Talking About AI Agents",
          "Everyone says it. Almost nobody defines it.",
          "what AI agents are and why they matter now", ("tech", "ai"), "chip"),
    Topic("hollywood-comebacks", "Inside the Best Hollywood Comebacks",
          "Nobody comes back by accident. It's engineered.",
          "how Hollywood comeback stories actually happen", ("culture", "film-tv"), "camera"),
    Topic("golf-evolution", "The Quiet Evolution of Golf",
          "The money changed the game. Then the game changed.",
          "how professional golf formats are changing", ("sports", "sports-performance"), "golf"),
    Topic("habits-research", "The Habits That Actually Change Your Life",
          "Twenty-one days is a myth. Here's what isn't.",
          "what habit research actually shows about lasting change", ("health", "habits"), "leaf"),
    Topic("fed-next-move", "The Fed's Next Move, Explained",
          "Twelve people, one decision, everybody's mortgage.",
          "what the Federal Reserve is likely to do about interest rates",
          ("money", "macro"), "briefcase"),
    Topic("space-race", "Inside the New Space Race",
          "Getting to orbit stopped being the hard part.",
          "how reusable rockets changed the economics of spaceflight",
          ("science", "business", "space"), "rocket"),
    Topic("song-breaks-internet", "How One Song Breaks the Internet",
          "Hits aren't found any more. They're triggered.",
          "how a song becomes a hit through playlists and short video",
          ("culture", "tech", "music", "platforms"), "note"),
    Topic("restaurant-scene", "The Restaurants Everyone's Talking About",
          "The food is rarely why the line is that long.",
          "why some restaurants become impossible to book", ("culture", "food"), "chef"),
    Topic("the-trade", "The Trade That Changed Everything",
          "One phone call, and a decade went differently.",
          "how a single trade reshapes a sports franchise", ("sports", "sports-drama"), "trophy"),
    Topic("sleep-science", "What We Actually Know About Sleep",
          "Eight hours is advice, not a finding.",
          "what sleep research actually establishes", ("health", "science", "sleep", "body-science"), "leaf"),
    Topic("chip-supply", "Who Actually Makes the World's Chips",
          "One island makes them. Everyone else waits.",
          "why semiconductor manufacturing is concentrated in so few places",
          ("tech", "world", "chips", "geopolitics"), "chip"),
    Topic("hormuz", "The Two-Mile Lane That Moves the Oil Price",
          "One narrow lane, and the oil market flinches.",
          "why the Strait of Hormuz moves the oil price", ("world", "money", "geopolitics", "commodities"), "briefcase"),
    Topic("morning-mindset", "What to Do With the First Ten Minutes",
          "What you do first is not a small decision.",
          "a good mindset for when I wake up in the morning", ("health", "habits", "mind"), "leaf"),
    Topic("founder-motivation", "Where Motivation Actually Comes From",
          "It arrives after you start, not before.",
          "finding the motivation for my startup", ("health", "business", "mind", "founders"), "leaf"),
    Topic("housing-market", "Why Houses Cost What They Cost",
          "Four people blame four different things.",
          "what actually drives house prices", ("money", "housing"), "briefcase"),
    Topic("longevity-claims", "Sorting the Longevity Claims",
          "Some of it works. Most of it is for sale.",
          "which longevity interventions have real evidence", ("health", "science", "longevity", "body-science"), "leaf"),
    Topic("streaming-economics", "Why Streaming Keeps Getting Worse",
          "It was never going to stay cheap. Here's why.",
          "why streaming services keep raising prices and losing shows",
          ("culture", "business", "film-tv", "media-business"), "camera"),
    Topic("election-mechanics", "How a Close Election Is Actually Called",
          "Nobody counts every vote before it's called.",
          "how news organisations decide to call an election", ("world", "elections"), "briefcase"),
    Topic("energy-grid", "What the Grid Does When the Wind Drops",
          "Somebody balances the grid every single second.",
          "how electricity grids handle intermittent renewable power",
          ("science", "money", "energy", "commodities"), "rocket"),
    Topic("attention-economy", "The Fight for Fifteen Seconds",
          "Fifteen seconds rewrote TV, music and the news.",
          "how short-form video changed the media business", ("tech", "culture", "platforms", "internet-culture"), "note"),
    Topic("transfer-window", "How a Transfer Window Actually Works",
          "The deal was done weeks before you heard it.",
          "how football transfer deals actually get done", ("sports", "money", "sports-business"), "trophy"),
    Topic("stadium-money", "Who Really Pays for a Stadium",
          "The team owns it. You probably paid for it.",
          "who actually pays for new sports stadiums", ("sports", "money", "world", "sports-business", "cities"), "briefcase"),
    Topic("anxiety-loop", "Why Worry Feels Productive",
          "Worrying feels like working. It is not.",
          "why worrying feels useful when it is not", ("health", "mind"), "leaf"),
    Topic("pricing-psychology", "Why Everything Ends in Ninety-Nine",
          "One penny, and it reads as a different number.",
          "what the evidence says about psychological pricing", ("business", "money", "strategy", "consumer-prices"), "briefcase"),
    Topic("food-supply", "How Food Gets to a City",
          "A city holds days of food, not weeks.",
          "how a city's food supply chain actually works", ("world", "business", "supply-chain", "cities"), "chef"),
    Topic("training-load", "How Athletes Are Actually Trained Now",
          "The hard part is deciding when to stop.",
          "how modern athletic training load is managed", ("sports", "health", "sports-performance", "fitness"), "trophy"),
)

BANK_BY_ID = {t.id: t for t in TOPIC_BANK}

#: The cold-start inventory, as tiles. See `startup.py` for what these are and
#: why there are eight of them.
#:
#: `freshness` is left at zero, which is worth saying out loud because these
#: are the freshest tiles on the page. That field means one specific thing -
#: `Story.push()`, how hard the live pool is pushing this story right now -
#: and `rank_from_history` reads `freshness > 0` as "this is a live story" in
#: order to apply `BROAD_MATCH_PENALTY`. Setting it here to express "this is
#: about today" would therefore both lie about the field and damp the tiles it
#: was meant to lift. A startup topic leads because `rank_startup` puts it
#: first, not because a number was borrowed from another subsystem.
STARTUP_TOPICS: tuple[Topic, ...] = tuple(
    Topic(spec_id, title, hook, query, (facet,), icon)
    for spec_id, title, hook, query, facet, icon in startup.STARTUP_TOPICS
)

STARTUP_BY_ID = {t.id: t for t in STARTUP_TOPICS}

#: The local startup question with its place left unfilled.
#:
#: **Resolvable for tags, and never offerable.** Those are two different
#: questions and this template answers only the first:
#:
#: * `tags_for_id` has to answer for `su-local` months after the tap, when
#:   nobody knows which city it was about. A play on a startup tile is the
#:   *first real thing the ranker learns*, and an id it cannot resolve falls
#:   through to a keyword sweep of "what has changed recently in and around
#:   Cincinnati, Ohio", which matches nothing in `TAG_WORDS` and teaches it
#:   precisely nothing.
#: * `known_topics` and `STARTUP_BY_ID` must **not** hold it, because both
#:   are read to put a tile on a screen and this one's title still says
#:   "What Changed in {place}". A rail that drew it would print the braces.
#:
#: It was in `STARTUP_BY_ID` for one revision and the startup suite caught it
#: immediately - "View more carries the whole set" stopped being true the
#: moment the set contained something the screen could not draw.
def _startup_topic(spec) -> Topic:
    """One `startup.StartupSpec` as a `Topic`. The seam between the two
    modules, in one place so the template and a filled copy cannot be built
    differently."""
    spec_id, title, hook, query, facet, icon = spec
    return Topic(spec_id, title, hook, query, (facet,), icon)


LOCAL_STARTUP = _startup_topic(startup.LOCAL_TOPIC)


def local_startup_topic(place: str) -> Optional[Topic]:
    """The cold-start tile about where this listener says they are, or None.

    The one place in the ranker where a location changes *what is offered*
    rather than how it is ordered - and it is still only an offer: the tile
    carries a question, the question is researched on the tap like every
    other, and the episode it produces is cached under that question for
    everybody else in the same town. A listener's location never reaches
    `EpisodePlan`, so it never reaches `pipeline.key_for`, so the shared cache
    stays shared. See `preferences.Location`.
    """
    spec = startup.local_spec(place)
    return _startup_topic(spec) if spec else None

#: How much less each facet is worth than the one above it in the startup
#: prior. Eight facets, so the last is worth 1 - 7 * 0.08 = 0.44 of the first.
#:
#: It has to decay at all: a flat prior scores all eight startup topics
#: identically and the rail falls back to sorting on `topic.id`, which is
#: alphabetical by slug and is exactly the fake ordering §98 took out of the
#: first-run picker. It has to decay *gently* because the ordering it is
#: expressing is a weak signal - what other people play - and a steep one
#: would make the eighth facet effectively unofferable to a listener who may
#: well have wanted it. Every weight stays well clear of RELEVANCE_FLOOR.
STARTUP_PRIOR_STEP = 0.08


def made_for_you_candidates(inventory: Iterable[Topic],
                            live_held: Iterable[Topic]) -> list[Topic]:
    """What Made for you ranks: the page's inventory **and every live story
    the pool is holding** (§187).

    The pool's variety cap (`stories.MAX_PER_FACET` per facet and place,
    `POOL_SIZE` in all) decides what the *shared* surfaces are offered, and
    a story it hides is still a real, unexpired story. Made for you is the
    one rail chosen for one listener and has a variety cap of its own, so it
    reads all of them - a market move the pool held back because five
    others were louder is exactly what a listener who follows money wants.
    """
    inventory = list(inventory)
    have = {t.id for t in inventory}
    return inventory + [t for t in live_held if t.id not in have]


def browse_inventory(live: Iterable[Topic], has_account: bool) -> list[Topic]:
    """What a browse rail is allowed to *offer* this listener, as one list.

    Three inventories exist and they are not interchangeable:

    * the **live story pool** - today, composed once for everybody, and empty
      until a deployment sets `GDELT=1`;
    * the **startup set** - eight time-anchored questions, one per facet,
      researched on the tap by `SEARCH_MODE=always` and therefore current
      whenever it is played;
    * the **evergreen bank** - twenty-eight standing explainers, as true in
      March as today, which is what makes them cheap to share and what makes
      them generic.

    **The live pool is offered to everybody. Which generic floor sits behind
    it depends on whether there is an account**, at the owner's direction:

        no account   live + the evergreen bank
        account      live + the startup set

    It is a **swap and not a subtraction**, and that is the part worth
    holding on to. Taking the bank away on its own would have left an account
    holder on a deployment with no live provider - which is every deployment
    today - looking at a page with nothing on it, and `WORLD_FLOOR` reserves
    its four tiles on the stated premise that the personal rail has somewhere
    else to go. So the floor is replaced rather than removed, and it is
    replaced with the fresher of the two.

    The reasoning for each side:

    * The bank is a **first impression for somebody FAM knows nothing about
      and can keep nothing for** - downloaded the app, has not signed up.
      Twenty-eight hand-written subjects are the right answer to "show me
      what this is" and the wrong answer to "what should I hear today", and
      an account is the point where the second question becomes the one
      being asked.
    * The startup set is the same size of promise made about **now**. Every
      query in it asks what changed recently, so an account holder's generic
      tile is researched fresh on the tap rather than replayed from a script
      about nothing in particular. That is the freshness half of the same
      instruction, answered with a mechanism that already exists rather than
      by rewriting twenty-eight topics into something they were deliberately
      not.

    **This does not make the startup set warm inventory for a guest.**
    `startup.py` is explicit that the set exists for a listener who has said
    and done nothing, and `rank_startup` still leads with it on exactly that
    listener. A guest who has played something keeps the bank, which is the
    behaviour that shipped; what changed is only what replaces the bank once
    there is an account. Confining it that way is what keeps "the set is for
    somebody who said nothing, and only them" true where it was written.

    Ordering here is candidate order and never display order - every caller
    ranks what comes back. Live first, so a tie inside a ranker breaks
    towards the fresher inventory.

    One function because §119: a rule with four call sites and one of them
    reading something else is a rule that is not built. `rank_bank` (the
    DailyFAM mix picker) and `rank_might_like` (Explore New) deliberately do
    **not** read it - see their docstrings for why a menu somebody opened is
    not the app offering them something.

    **And the two crowd rows do not read it either, which is the sharper
    version of the same boundary: this gates what FAM *offers*, never what it
    *reports*.** `rank_most_played` and `rank_friends` are measurements over
    the play log - what everybody played, what your friends played - and if
    listeners really did play a bank topic then saying so is simply true. An
    account holder can therefore see a bank tile in "What FAM can't stop
    listening to", and should: hiding the most-played episode in the app
    because of who is looking would be §125's own over-claim in reverse, a row
    whose heading is a claim about this deployment quietly filtered per
    listener. The rails that *choose for you* - Made for you and the
    post-episode popup's own passes - are the ones where offering a
    standing explainer to somebody with an account is the thing this rule is
    about.
    """
    return list(live) + list(STARTUP_TOPICS if has_account else TOPIC_BANK)


#: Sections are FILLED in this order and DISPLAYED in SECTIONS order. The most
#: constrained sections choose first.
#:
#: `most_played` is last, and since §125 for a different reason than it used
#: to be. It was last because it could fall back to the whole bank and so
#: could not be starved; it no longer falls back to anything - it holds what
#: listeners actually played and is empty otherwise - so it is last because
#: it is the rail that loses least by choosing late. A tile it wanted and a
#: personal rail took is still a tile somebody is being offered, which is not
#: true of a rail whose heading claims relevance.
#:
#: `missed` is first because it is still the narrowest inventory on the page:
#: cached episodes other listeners played three to seven days ago that this
#: one never heard (`rank_missed`). It cannot starve anything, and letting
#: `from_history` choose ahead of it would take the best of those tiles.
#: It reads nothing from the live pool and is never topped up.
#: `world_trending` is filled outside this loop and before it - see
#: `rank_world`, which since §134 takes its tiles before any of these choose
#: and takes nothing of the listener's into account but their country.
FILL_ORDER = ("missed", "from_history", "followers", "might_like", "most_played")
#: `might_like` stays in the fill order even though it is no longer displayed.
#: That is deliberate: it claims its picks before the generic sections do, so
#: the topics it would have shown are still held back from them - which keeps
#: `/api/explorenew` showing something other than the rest of the page, and
#: keeps putting the rail back a one-line change.

#: Display order: personal first, global last. Someone opening myFAM is more
#: likely to want what was chosen for them than what is popular, and the page
#: should not make them scroll past the crowd to reach it. (Fill order is
#: separate - see FILL_ORDER - because the constrained sections must still
#: choose their topics first.)
SECTIONS = (
    # Live stories the listener's own history argues for, mixed with the
    # generic floor. The one rail that is allowed both inventories, because
    # it is the one whose question is "what would *you* want", and the answer
    # to that is sometimes today's news and sometimes a standing explainer.
    # Which floor depends on whether there is an account - see
    # `browse_inventory`, which is where that decision lives.
    ("from_history", "Made for you"),
    # What the *world* is paying attention to. A different question from what
    # this app's listeners are playing, and from a different place: the live
    # story pool, refreshed once for everybody. It is second at the owner's
    # direction - it was last, where a row nobody scrolls to is a row nobody
    # reads, and it is the one rail on this page with a reason to be looked at
    # today rather than eventually.
    ("world_trending", "Trending"),
    # What this listener was offered in the last week and did not take. The
    # weekly recap's replacement, and deliberately a *shelf* rather than the
    # popup it replaces: the recap was one episode about somebody's week,
    # which meant a thin week produced an episode about having had a thin
    # week. This is episodes they can still have.
    #
    # Third, under Trending rather than over it. §102 moved the world row up
    # here on the argument that the one rail about *today* should not sit
    # under two rails about what somebody already likes, and this is a third
    # rail about what they already like - a week older.
    ("missed", "What you missed last week"),
    # The two crowd rows, in this order at the owner's direction. FAM's own
    # popularity is a real measurement over every listener; the friends row is
    # a real measurement over the handful somebody follows, and is empty until
    # they follow anybody - so the row that always has something in it goes
    # above the row that does not.
    ("most_played", "Most played episodes today"),
    # Renamed from "Your circle is on this", and the rename is a promise this
    # rail now keeps: it reads the follow graph rather than co-listener
    # overlap. The old heading, and the card copy under it, already said
    # "people you follow" about strangers who happened to play the same tile.
    ("followers", "What your friends are listening to"),
)

#: Ranked, reachable by API, and **not on myFAM** - removed from the page at
#: the owner's direction, with Trending taking its slot.
#:
#: This is the second time this rail has come off, so it is worth writing
#: down what that costs rather than just doing it: `rank_might_like` is the
#: only ranking in FAM that offers anything *outside* an established taste,
#: and without a shelf the page is three ways of being told what you already
#: like. The ranker, `build_explore_new` and `/api/explorenew` are all kept
#: and tested, so putting it back is a one-line change to SECTIONS rather
#: than a rebuild.
UNSHELVED = ("might_like",)


def rails_wanted(rails: Iterable[str] = ()) -> frozenset:
    """The rails a client asked for, by key (§998). Nothing asked for, or
    nothing it names being a rail, is every one of them: a page is never
    empty because of a word the server does not know."""
    known = [key for key, _title in SECTIONS]
    asked = {str(r).strip() for r in rails or ()}
    return frozenset([k for k in known if k in asked] or known)


#: How much each kind of interaction says about taste. Finishing an episode is
#: the strongest signal there is; a skip is real evidence in the other
#: direction and must not be treated as a weak play.
#:
#: `pick` is somebody saying "this one" from the intro's topic catalogue,
#: before they have played anything. It is weighted *between* a search and a
#: completion: stronger than a search, because they chose it off a list rather
#: than typing a passing thought, and weaker than finishing an episode,
#: because they have not actually heard one yet. It is the only signal a
#: listener can give on their first run that has a whole topic behind it - and
#: therefore the topic's subtags, which the eight pickable facets cannot
#: express. It costs nothing and generates nothing: a row in the log.
#:
#: **The three endorsements** - `share`, `vibe` and `save` - are what somebody
#: does about an episode *after* hearing it, and until now not one of them
#: reached this table. `share` was the worst of the three, because the code
#: already believed it did: `app.py` has recorded a `share` event since the
#: messages feature shipped, `EVENT_KINDS` never accepted the kind, and every
#: one of those rows was dropped with a log line nobody was reading. A vibe
#: and a save were never written at all.
#:
#: They are weighted above a play and below a completion, and the reasoning is
#: the same one `pick` uses. Sending an episode to somebody is a statement
#: with a person's name on it - a stronger claim about taste than pressing
#: play, which is a claim about curiosity - and it is still weaker than
#: sitting through the whole thing, which is the only signal here that is
#: evidence the episode was any good.
#:
#: **`share` and `vibe` are worth the same**, deliberately. One is sent to a
#: person and the other posted to followers, and a rule that made either count
#: for more would need a number nobody has any way to tune - the same call
#: `social.circle_of` makes about a mutual follow. `save` is a little lower:
#: it is a statement about wanting more of this, made to nobody, and it is the
#: one of the three that can be pressed before the episode has said anything.
#:
#: > **Current (§187, at the owner's direction):** the numbers are the
#: > owner's - search 2, play 1, finishing 2, skip -0.5, save 2, vibe 2.5.
#: > A search is now worth as much as finishing an episode (typing a question
#: > is the plainest statement of interest there is), a skip barely moves
#: > anything, and a vibe outweighs a share. The reasoning above is the
#: > history of the old ordering; `share` and `pick` keep their old values.
#:
#: > **Current (§202, at the owner's direction):** search 1.5, finishing
#: > 1.5, pick 2.2, and a new kind, `mix_add` at 2.0 - a subject or episode
#: > added to one of the listener's mixes (`app._record_mix_adds`). Adding
#: > something to a mix is a standing request to hear it every day, which is
#: > a stronger statement than one search. Play 1, skip -0.5, share 2,
#: > vibe 2.5 and save 2 are unchanged.
MIX_ADD = "mix_add"
#: **Not interested, back at the owner's direction** (the 11.3 packet #2,
#: reversing §171 for a tile's three dots only). One tap from a DailyFAM
#: tile's ⋯ menu: that tile and that question leave every rail for this
#: listener for good (`not_wanted`, beside "no repeats" in `build_feed` and
#: `build_section`), and its subjects take a negative weight three skips
#: deep. It teaches no familiar word and mints no subject. It is a new kind,
#: not the retired `hide`: rows written in the two days `hide` existed stay
#: read by nothing, so reviving that name would quietly bring back choices
#: listeners made under a control that was then taken away from them.
NOT_INTERESTED = "not_interested"

EVENT_WEIGHT = {"search": 1.5, "play": 1.0, "complete": 1.5, "skip": -0.5,
                "pick": 2.2, "share": 2.0, "vibe": 2.5, "save": 2.0,
                MIX_ADD: 2.0, NOT_INTERESTED: -1.5}

#: **The first "not interested"** (§171, at the owner's direction: "This button
#: and function should not be a feature. The algorithm should work naturally
#: to put episodes the user is interested in"). It was a tile waved off from
#: its card (the 27/09 packet): the tile left every rail for good and its tags
#: took a small negative weight. Neither survives. The kind is no longer in
#: `EVENT_KINDS`, so a new one is refused like any unknown kind, and the rows
#: already written are kept but read by nothing that ranks: `for_user` skips
#: them, so they carry no weight, exclude no tile and teach no familiar word,
#: and the subject sweep still skips them, because a subject somebody waved
#: off is not one to mint. What a listener does not want now shows the way
#: everything else does - they skip it, or never play it, and impressions
#: damp it (`FATIGUE_WEIGHT`).
HIDE = "hide"

#: The three above, as a set. Nothing in the ranker branches on it; it is here
#: so a report can ask "how many endorsements does this listener give" without
#: hard-coding the list a second time, and so a fourth one added later has one
#: obvious place to be added to.
ENDORSEMENTS = frozenset(("share", "vibe", "save"))

#: An **impression** is one tile put in front of one listener by one version of
#: the ranking. It is recorded so "why did we show this?" has an answer, and it
#: deliberately has no entry in EVENT_WEIGHT: being *shown* something says
#: nothing about whether you liked it, and giving it a weight would let the
#: feed teach itself its own taste.
IMPRESSION = "impression"

#: **Passed over is not offered again** (§747, the owner: "I didn't listen
#: to these episodes yesterday, don't recommend them to me again today").
#: A tile Made for you showed on an earlier day of the listener's own clock,
#: within this many days, and never played, is left off that rail. A
#: removal, never a reason to bring a tile in (`rule:mfy-chosen-only`).
PASSED_OVER_DAYS = 7
#: **And not on the next open either** (the owner's 12.13.26 packet II:
#: "Every time I've opened the app today, these have been the episodes that
#: have been displayed. I haven't clicked on them ... knowing when to
#: recommend new episodes if the person isn't clicking on them when they
#: open the app for a new time"). A tile shown at least this long ago - an
#: earlier open, the same day or not - and never played is passed over too.
#: Shorter than a `FATIGUE_BUCKET`: an impression is written once an hour,
#: at the hour's first showing, so a page drawn again within this gap (a
#: way back to the tab, a refresh) is the same visit and keeps its tiles.
PASSED_OVER_GAP = 1800.0

#: Kinds the log will accept. Taste weights live in EVENT_WEIGHT; this is the
#: wider set, because an impression is a real event that carries no weight.
EVENT_KINDS = frozenset(EVENT_WEIGHT) | {IMPRESSION}

#: Bump this whenever the ranking changes in a way that would make two feeds
#: incomparable - a new signal, a different weight, a changed section. Stamped
#: on every impression, so a later comparison of algorithms is a GROUP BY
#: rather than an archaeology project. Date-and-counter rather than a plain
#: integer, because the useful question is nearly always "what were we running
#: in September" and not "what was the sixth version".
ALGO_VERSION = "2026-12-14.1"

#: **Fatigue**: how a tile that keeps being shown and never played stops being
#: offered quite so hard. This is the one thing impressions are allowed to do
#: to the ranking, and the boundary is exact and load-bearing:
#:
#: * An impression must never become **taste**. "We showed you tech" is not
#:   "you like tech"; giving IMPRESSION a row in EVENT_WEIGHT would let the
#:   feed teach itself its own preferences and call the echo a signal. It has
#:   no weight there, and it must not acquire one.
#: * An impression may become **fatigue**. Shown on six separate occasions and
#:   never once played is real evidence about *that tile*, and it is the only
#:   negative the log holds for a topic nobody ever taps - a skip needs a play
#:   first, so without this a tile can be ignored forever and never learn it.
#:
#: The difference that makes it safe: fatigue is per-topic, never per-tag, and
#: it can only push a tile *down*. It cannot reinforce itself, because nothing
#: it does raises anything. The bubble the EVENT_WEIGHT note guards against
#: needs a positive feedback loop, and this is strictly negative.
#:
#: Applied to the personalised rankings only. `rank_most_played` is deliberately
#: identical for everyone - that is what makes it the cheapest section to
#: serve - and per-listener damping would quietly end that.
FATIGUE_WEIGHT = 0.35
#: Impressions inside one bucket count once. A feed load writes ~18 rows and a
#: listener who opens myFAM four times before breakfast has not rejected
#: anything four times; without this, refreshing the page would look like
#: disinterest and the ranking would punish the most engaged listeners hardest.
FATIGUE_BUCKET = 3600.0
#: Occasions before fatigue starts counting. A rail scrolls, so being *sent* a
#: tile twice is not evidence it was ever looked at.
FATIGUE_GRACE = 2
#: Fatigue never reaches zero. A tile buried early by a burst of impressions
#: must still be able to come back when the listener's taste moves toward it.
FATIGUE_FLOOR = 0.15

#: **Engagement**: how often a tile actually gets tapped when it is offered.
#:
#: The second of the two questions a feed has to answer. `_affinity` answers
#: *will this listener like it*; nothing has ever answered *will they tap it*,
#: except `fatigue`, which can only say no. The data to answer it has been
#: written since impressions shipped - every impression carries the listener,
#: the tile and the rail, every play carries the listener and the tile - and
#: until this constant existed nothing read it.
#:
#: **It is global, not per listener, and that is a decision rather than a
#: shortcut.** Per (listener, tile) there is almost nothing to measure: a
#: listener sees a given tile a handful of times ever. Per (listener, facet)
#: there is plenty, and it would be a second, noisier copy of `taste`, which
#: already reads their plays. What is left is a property of the *tile* - does
#: this title and this hook get tapped when people see them - and that is
#: dense, meaningful, and one computation for the whole deployment, which is
#: the same economics `rank_most_played` and the story pool run on.
#:
#: The danger, named so it stays a decision: **an engagement term optimised
#: alone converges on whatever is most clickable for everybody**, which is a
#: row this page already has and deliberately keeps separate. Four things
#: hold that line, and all four are load-bearing:
#:
#: * it is **bounded** (`ENGAGEMENT_FLOOR`..`ENGAGEMENT_CEILING`), so it can
#:   reorder comparable tiles and can never outvote affinity;
#: * it is **never applied to `rank_most_played`**, which is what everybody
#:   plays and must stay identical for everyone;
#: * a tile with no data scores **exactly 1.0**, so a new tile is not buried
#:   for being new - that is `ENGAGEMENT_PRIOR`'s whole job; and
#: * `ALGO_VERSION` moves when this changes, so the impression log can tell
#:   the two regimes apart and `tools/ctr_report.py --by algo` can say
#:   whether it helped. A ranking change that cannot be measured afterwards
#:   is a ranking change nobody can defend.
#:
#: It does not double-count against `fatigue`. Fatigue is "*you* were shown
#: this and passed"; this is "*nobody* taps this". Different evidence, and
#: the bounds stop them compounding into a tile that can never recover.
#:
#: **Which rails get it, and why the rest do not.** `rank_from_history` and
#: `rank_startup` - the two forms of "what should I hear", which is the
#: question this term sharpens. Not the others, and each for its own reason:
#:
#: * `rank_most_played` **must not have it**. That row is what everybody
#:   plays; adding a term for what everybody taps would make it that twice.
#: * `rank_missed` would be counting one event from two angles. Every tile on
#:   that rail is one this listener was already shown and did not take, so a
#:   global "people pass this over" term is the same passing-over measured
#:   again more widely.
#: * `rank_friends` ranks by what the people you follow played, not by
#:   affinity. A global tap rate has no business reordering a fact about
#:   named people.
#: * `rank_might_like` is off the page (`UNSHELVED`) and scores in tiers
#:   rather than on one number. Worth revisiting if it is ever shelved again;
#:   not worth the complexity to reorder a rail nobody is shown.
ENGAGEMENT_WEIGHT = 1.0

#: How many occasions a tile needs before its own rate outweighs the average.
#: Below it the estimate is pulled toward what the whole feed converts at, so
#: three shows and one tap is not a 33% tile. The same line
#: `tools/ctr_report.MIN_SHOWN` draws for a printed number, drawn here for a
#: score - except that here it shrinks rather than refuses, because a rank
#: has to produce something for every tile.
ENGAGEMENT_PRIOR = 20.0

#: The bounds. A tile that converts at twice the average is worth offering
#: sooner and is not worth offering *instead* of something this listener
#: actually wants; a tile nobody taps is worth offering later and is not
#: worth burying, because the reason it is not tapped may be that it has only
#: ever been shown at the bottom of a rail.
ENGAGEMENT_FLOOR = 0.6
ENGAGEMENT_CEILING = 1.5

#: How long the global engagement table is held in process before it is
#: recomputed. It is the same answer for every listener, so this is one query
#: per five minutes for the whole deployment rather than two per page load -
#: the same reasoning that makes `trending`'s cache global.
ENGAGEMENT_CACHE_SECONDS = 300.0

#: How long an impression is kept. Behavioural events are low-volume and worth
#: keeping indefinitely; impressions arrive ~18 at a time on every feed load,
#: so left alone they would be the whole table inside a week. A month is long
#: enough to compare two ALGO_VERSIONs against each other and short enough
#: that the file stays a file.
#: 14 days since §764 (`IMPRESSION_KEEP_DAYS`; it was 30): impressions were
#: nearly all of what one listener costs the database. Fatigue, the
#: engagement table and the learned order all read this window, so it is
#: theirs too - which is why the change moved `ALGO_VERSION`.
def _impression_keep_days() -> int:
    from config import settings  # read here, as the rest of this module does

    return max(1, int(settings.impression_keep_days))


IMPRESSION_TTL = _impression_keep_days() * 86400
#: How many listeners' "already logged this hour" sets are remembered
#: (`EventStore._fresh`). Past it the oldest is forgotten, which costs one
#: repeated batch of rows and nothing else.
SHOWN_MEMO_LISTENERS = 5000


def _decay(age_seconds: float) -> float:
    return 0.5 ** (age_seconds / HALF_LIFE)


@dataclass
class Event:
    user_id: str
    kind: str
    topic_id: str = ""
    text: str = ""
    tags: tuple[str, ...] = ()
    at: float = field(default_factory=time.time)
    #: The follow-up predicted for this episode, carried on the event that finished
    #: it. Recorded here rather than joined back to the cache at read time,
    #: because the cache key depends on settings that may have moved on and a
    #: thread the listener was actually offered should not disappear.
    thread: str = ""
    #: Impressions only. Which shelf the tile appeared on, and the ranking
    #: version that put it there - the two halves of "why did we show this".
    #: Empty on every behavioural event, the way `thread` is empty on
    #: everything but a completion.
    section: str = ""
    algo: str = ""


def heard_day(at: float) -> int:
    """The UTC day a listen was heard on, as days since 1970 (§639)."""
    return int(float(at) // 86400)



#: How long a listener's kept reads stand at most (§800) - a backstop for a
#: write this process did not see (another instance's). A write it did see
#: drops them at once.
LISTENER_READ_SECONDS = 60.0
MAX_LISTENER_READS = 4000


def _per_listener(read):
    """Keep one listener's read of this store until they do something new.

    Each page of a launch read the same history again - `for_user`,
    `heard`, `listen_days` - one Postgres round trip each, for every tab.
    Kept per store, per listener, per arguments; dropped by any write for
    that listener (`_listener_wrote`) and after `LISTENER_READ_SECONDS`.
    Returns a copy, so a caller that edits its list edits nothing kept.
    """
    def kept(self, user_id, *args, **kwargs):
        memo = self.__dict__.setdefault("_listener_reads", {})
        gens = self.__dict__.setdefault("_listener_gens", {})
        key = (read.__name__, user_id, args, tuple(sorted(kwargs.items())))
        gen = (gens.get(user_id, 0), gens.get("", 0))
        hit = memo.get(key)
        now = time.monotonic()
        if hit is not None and hit[0] == gen and now - hit[1] < LISTENER_READ_SECONDS:
            return list(hit[2])
        value = read(self, user_id, *args, **kwargs)
        if len(memo) >= MAX_LISTENER_READS:
            memo.clear()
        memo[key] = (gen, now, tuple(value))
        return list(value)
    kept.__name__ = read.__name__
    kept.__doc__ = read.__doc__
    kept.__wrapped__ = read
    return kept

class EventStore:
    """Append-only interaction log. SQLite for the same reasons as the cache:
    no new dependency, survives restarts, shared by every worker."""

    def __init__(self, path: str | None = None) -> None:
        # None means "the app's own database", resolved from the project
        # root rather than the cwd. See paths.py for why that matters.
        self.path = data_path("MYFAM_DB", "myfam.db", path)
        self._local = threading.local()
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS events (
                       id       INTEGER PRIMARY KEY AUTOINCREMENT,
                       user_id  TEXT NOT NULL,
                       kind     TEXT NOT NULL,
                       topic_id TEXT NOT NULL DEFAULT '',
                       text     TEXT NOT NULL DEFAULT '',
                       tags     TEXT NOT NULL DEFAULT '',
                       at       REAL NOT NULL
                   )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS events_user ON events(user_id, at)")
            conn.execute("CREATE INDEX IF NOT EXISTS events_topic ON events(topic_id, at)")
            # `searches_since` (§190), read whenever the search page opens.
            conn.execute("CREATE INDEX IF NOT EXISTS events_kind ON events(kind, at)")
            # Added after the table shipped, so an existing log is widened
            # rather than recreated - the same trade cache.py makes, except
            # that here the data is not regenerable and must not be dropped.
            for ddl in (
                "ALTER TABLE events ADD COLUMN thread TEXT NOT NULL DEFAULT ''",
                "ALTER TABLE events ADD COLUMN section TEXT NOT NULL DEFAULT ''",
                "ALTER TABLE events ADD COLUMN algo TEXT NOT NULL DEFAULT ''",
            ):
                try:
                    conn.execute(ddl)
                except sqlite3.OperationalError:
                    pass  # already there
            # Who heard which episode (§433): one row per listener and
            # normalised question, `at` the latest time a listen of it got
            # past `heard_threshold`. Its own table so nothing that reads
            # `events` for taste ever sees it.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS heard_listens (
                       user_id  TEXT NOT NULL,
                       question TEXT NOT NULL,
                       at       REAL NOT NULL,
                       PRIMARY KEY (user_id, question)
                   )"""
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS heard_listens_at ON heard_listens(at)")
            # Half of an episode heard (§837): what the rails leave out,
            # beside a finish. The play's tile id is kept, so a tile no
            # inventory holds any more stays out as a `play` used to.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS rail_heard (
                       user_id  TEXT NOT NULL,
                       question TEXT NOT NULL,
                       topic_id TEXT NOT NULL DEFAULT '',
                       at       REAL NOT NULL,
                       PRIMARY KEY (user_id, question)
                   )"""
            )
            # Which days each listener heard something (§639), one row a
            # listener a day. `heard_listens` keeps only the *latest* time a
            # question was heard, so somebody who hears the same mix every
            # morning leaves no trace of last week - and "listened this week
            # and also last week" is the number FAM is planned around. Never
            # read for taste or a crowd row; /admin counts from it.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS heard_days (
                       user_id TEXT NOT NULL,
                       day     INTEGER NOT NULL,
                       PRIMARY KEY (user_id, day)
                   )"""
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS heard_days_day ON heard_days(day)")
            self._backfill_heard_days(conn)
            # How long each listener listened, a row a listener a UTC day
            # (§727, yourFAM's Listening tab). Measured from the player's own
            # progress reports - the audio the position advanced, never more
            # than the wall clock allows at `MAX_PLAYBACK_SPEED` - because no
            # store held listening time: `progress` deletes a finished
            # episode's position. Counts from the day it shipped; nothing is
            # back-filled, since a guessed minute is an invented one.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS listen_time (
                       user_id TEXT NOT NULL,
                       day     INTEGER NOT NULL,
                       seconds REAL NOT NULL,
                       PRIMARY KEY (user_id, day)
                   )"""
            )
            # The last position each listener reported, so the next report
            # credits only what was heard in between. One row a listener.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS listen_clock (
                       user_id  TEXT NOT NULL PRIMARY KEY,
                       question TEXT NOT NULL,
                       seconds  REAL NOT NULL,
                       at       REAL NOT NULL
                   )"""
            )
            # The fitted ranking order (`learned_rank`, §131). One row, in
            # this database rather than a file of its own, because it is
            # *derived from* this log: it lives where the log lives, is on
            # the same disk, and goes when the log is cleared.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS learned_rank (
                       id    INTEGER PRIMARY KEY CHECK (id = 1),
                       model TEXT NOT NULL,
                       at    REAL NOT NULL
                   )"""
            )
        self._pruned_at = 0.0
        self._shown: dict = {}
        self._shown_lock = threading.Lock()

    def learned_model(self) -> str:
        """The stored ranking model as JSON, or "". See `learned_rank`."""
        try:
            row = self._conn().execute(
                "SELECT model FROM learned_rank WHERE id = 1").fetchone()
        except Exception:
            log.exception("could not read the ranking model")
            return ""
        return row[0] if row else ""

    def save_learned_model(self, model_json: str, at: Optional[float] = None) -> None:
        """Replace the stored ranking model. Only `tools/learn_rank.py` calls
        this; nothing on a request path writes a model."""
        self._conn().execute(
            "INSERT INTO learned_rank (id, model, at) VALUES (1, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET model = excluded.model, at = excluded.at",
            (model_json, time.time() if at is None else at))
        learned_rank.reset()

    def clear_learned_model(self) -> None:
        """Remove the stored ranking model; the hand-tuned order resumes."""
        self._conn().execute("DELETE FROM learned_rank")
        learned_rank.reset()

    def algo_stamp(self) -> str:
        """`ALGO_VERSION`, plus which of the conditional §131 terms were in
        force: `+sem` when a semantic model is ranking, `+lr<trained_at>`
        when a fitted order is. Both switch on with no code change - an
        install, a training run - so the version constant alone could not
        tell the regimes apart in the impression log, which is what it is
        for."""
        stamp = ALGO_VERSION
        try:
            if taste_vectors.enabled():
                stamp += "+sem"
            model = learned_rank.active(self)
            if model is not None:
                stamp += "+" + model.stamp()
        except Exception:  # noqa: BLE001 - a stamp is never worth a page
            log.exception("could not compute the algorithm stamp")
        return stamp

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = store_db.connect(self.path, timeout=5.0, isolation_level=None)
            store_db.use_wal(conn)
            self._local.conn = conn
        return conn

    def _listener_wrote(self, user_id: str = "") -> None:
        """Drop what `_per_listener` kept for this listener; "" for everyone."""
        gens = self.__dict__.setdefault("_listener_gens", {})
        gens[user_id] = gens.get(user_id, 0) + 1

    def record(self, event: Event) -> Optional[int]:
        """Log one interaction. Returns its row id, or None when it was not
        logged - which is never an error a caller has to handle."""
        self._listener_wrote(event.user_id[:64])
        if event.user_id[:64] != event.user_id:
            self._listener_wrote(event.user_id)
        if event.kind not in EVENT_KINDS:
            log.warning("ignoring unknown event kind %r", event.kind)
            return None
        try:
            cur = self._conn().execute(
                "INSERT INTO events"
                " (user_id, kind, topic_id, text, tags, at, thread, section, algo)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (event.user_id[:64], event.kind, event.topic_id[:64], event.text[:300],
                 ",".join(event.tags), event.at, event.thread[:200],
                 event.section[:40], event.algo[:40]),
            )
            if event.kind in ("play", "complete"):
                _crowd_changed(self.path)
            return cur.lastrowid
        except Exception:
            # A feed is a nicety. Losing an event must never break playback.
            log.exception("could not record interaction; continuing")
            return None

    def retag(self, row_id: int, tags: Iterable[str]) -> bool:
        """Correct the tags of one event just logged (§209).

        For one case only: a play is logged when its audio is served, before
        the episode it plays has been written, so it can only carry the
        question's keyword tags; once the writer has said what the episode
        is about, the server files that same play under its category. The
        play stays where it was in the log - its time, its order before any
        skip or complete - and only its label changes. Never raises."""
        self._listener_wrote()
        if not row_id:
            return False
        try:
            self._conn().execute("UPDATE events SET tags = ? WHERE id = ?",
                                 (",".join(tags), int(row_id)))
            return True
        except Exception:
            log.exception("could not correct an event's tags; continuing")
            return False

    def record_impressions(
        self,
        user_id: str,
        shown: Iterable[tuple[str, str]],
        algo: Optional[str] = None,
        at: Optional[float] = None,
    ) -> int:
        """Log the tiles one feed actually put in front of one listener.

        `shown` is (section_key, topic_id) in display order. Written in a
        single statement because a feed is ~18 rows and eighteen round trips
        on a page load is how a read surface acquires a write bottleneck.

        Separate from `record` on purpose: this is the only kind that arrives
        in bulk, needs pruning, and must stay out of the ranking read path.
        """
        if not user_id:
            return 0
        now = time.time() if at is None else at
        algo = self.algo_stamp() if algo is None else algo
        shown = self._fresh(user_id[:64], list(shown), str(algo)[:40], now)
        rows = [
            (user_id[:64], IMPRESSION, topic_id[:64], "",
             ",".join(tags_for_id(topic_id)),
             now, "", str(section)[:40], str(algo)[:40])
            for section, topic_id in shown
        ]
        if not rows:
            return 0
        try:
            conn = self._conn()
            # Never waited for (§782): the page is on its way, and a store
            # another writer holds made this read ten seconds long. Skipped
            # is "not written": the next page this hour tries again.
            write = getattr(conn, "executemany_if_free", None) or conn.executemany
            if write(
                "INSERT INTO events"
                " (user_id, kind, topic_id, text, tags, at, thread, section, algo)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            ) is False:
                raise store_db.StoreBusy("the event log is being written")
        except Exception as exc:
            # Same rule as every other write here: the feed is already built
            # and on its way to the listener. Losing the audit trail for it is
            # not a reason to fail the page.
            if isinstance(exc, store_db.StoreBusy):
                log.info("impressions not recorded: the event log was busy")
            else:
                log.exception("could not record impressions; continuing")
            # Not written, so not "already logged": the next page this hour
            # tries again.
            with self._shown_lock:
                held = self._shown.get(user_id[:64])
                if held is not None:
                    held[1].difference_update(
                        (r[7], r[2], r[8]) for r in rows)
            return 0
        self._maybe_prune(now)
        return len(rows)

    def _fresh(self, user_id: str, shown: list, algo: str, now: float) -> list:
        """`shown` without what this listener was already logged as shown in
        this `FATIGUE_BUCKET` hour (§764).

        Every reader of impressions counts occasions - distinct hours - or
        distinct tiles, never rows (`impression_occasions`,
        `impression_outcomes`, `passed_over`), so a second page load in the
        hour wrote eighteen rows nothing could tell from the first. Kept in
        this process, bounded: a restart forgets it and one batch repeats."""
        bucket = int(now // FATIGUE_BUCKET)
        with self._shown_lock:
            held = self._shown.get(user_id)
            if held is None or held[0] != bucket:
                held = (bucket, set())
                self._shown.pop(user_id, None)
                self._shown[user_id] = held  # newest last
                while len(self._shown) > SHOWN_MEMO_LISTENERS:
                    self._shown.pop(next(iter(self._shown)))
            fresh = []
            for section, topic_id in shown:
                mark = (str(section)[:40], str(topic_id)[:64], algo)
                if mark not in held[1]:
                    held[1].add(mark)
                    fresh.append((section, topic_id))
        return fresh

    def between(self, start: float, end: float, kinds: Iterable[str]) -> list:
        """(user_id, kind, tags, at) for every event of `kinds` in [start, end)
        - the aggregate totals' material (§415). Accounts only, never a
        Private search: those are never logged (`app._remembers`)."""
        kinds = tuple(kinds)
        marks = ",".join("?" for _ in kinds)
        try:
            return [(r[0], r[1], tuple(t for t in (r[2] or "").split(",") if t), r[3])
                    for r in self._conn().execute(
                        f"SELECT user_id, kind, tags, at FROM events WHERE kind IN ({marks})"
                        " AND at >= ? AND at < ?", (*kinds, start, end)).fetchall()]
        except Exception:
            log.exception("could not read events for the totals")
            return []

    def _maybe_prune(self, now: float) -> None:
        """Drop impressions past IMPRESSION_TTL, at most hourly.

        Checked here rather than on a timer because this is the only writer
        that grows the table quickly, so it is the only one that has to care.
        """
        if now - self._pruned_at < 3600:
            return
        self._pruned_at = now
        try:
            self._conn().execute(
                "DELETE FROM events WHERE kind = ? AND at < ?",
                (IMPRESSION, now - IMPRESSION_TTL),
            )
        except Exception:
            log.exception("could not prune impressions; continuing")

    def impressions_for(self, user_id: str, limit: int = 200) -> list[Event]:
        """What this listener was shown, newest first. Audit, never ranking."""
        try:
            rows = self._conn().execute(
                "SELECT topic_id, tags, at, section, algo FROM events"
                " WHERE user_id = ? AND kind = ? ORDER BY at DESC LIMIT ?",
                (user_id, IMPRESSION, int(limit)),
            ).fetchall()
        except Exception:
            log.exception("could not read impressions")
            return []
        return [
            Event(user_id, IMPRESSION, r[0], "",
                  tuple(t for t in r[1].split(",") if t), r[2],
                  section=r[3], algo=r[4])
            for r in rows
        ]

    def impression_occasions(self, user_id: str) -> dict[str, int]:
        """How many separate occasions each tile was put in front of them.

        Distinct `FATIGUE_BUCKET` buckets rather than rows, because one feed
        load writes a row per tile and a refresh writes them all again. The
        question worth answering is "how many times did this come up and get
        passed over", and that is a count of occasions, not of renders.

        Unlike `impressions_for`, this one *is* read by the ranking - see the
        FATIGUE_WEIGHT note for exactly how far that is allowed to go.
        """
        if not user_id:
            return {}
        try:
            rows = self._conn().execute(
                "SELECT topic_id, COUNT(DISTINCT CAST(at / ? AS INTEGER))"
                " FROM events WHERE user_id = ? AND kind = ? AND topic_id != ''"
                " GROUP BY topic_id",
                (FATIGUE_BUCKET, user_id, IMPRESSION),
            ).fetchall()
        except Exception:
            # Same rule as every other read here: a feed with no fatigue
            # applied is the feed that shipped before this existed, which is
            # a far better outcome than no feed at all.
            log.exception("could not read impression occasions")
            return {}
        return {r[0]: int(r[1]) for r in rows}

    def passed_over(self, user_id: str, section: str, before: float,
                    since: float, ordered: bool = False):
        """The tiles one rail showed this listener in [since, before) that
        they never played (§747, the owner on Made for you: "I didn't listen
        to these episodes yesterday, don't recommend them to me again
        today"). A play is any listening event on the tile's id, at any
        time. A set; with `ordered`, a list, the one shown longest ago
        first (by its last showing in the window). Never raises: a failed
        read removes nothing."""
        if not user_id:
            return [] if ordered else set()
        try:
            rows = self._conn().execute(
                "SELECT topic_id, MAX(at) FROM events WHERE user_id = ? AND kind = ?"
                " AND section = ? AND at >= ? AND at < ? AND topic_id != ''"
                " AND topic_id NOT IN (SELECT topic_id FROM events WHERE user_id = ?"
                " AND kind IN (?, ?, ?) AND topic_id != '')"
                " GROUP BY topic_id",
                (user_id, IMPRESSION, section, since, before,
                 user_id, "play", "complete", "skip"),
            ).fetchall()
        except Exception:
            log.exception("could not read passed-over tiles; continuing")
            return [] if ordered else set()
        if ordered:
            return [r[0] for r in sorted(rows, key=lambda r: (r[1], r[0]))]
        return {r[0] for r in rows}

    @_per_listener
    def for_user(self, user_id: str, limit: int = 400) -> list[Event]:
        """The behavioural log for one listener. **Impressions are excluded.**

        Not a filter for tidiness. This is the read that feeds `taste`, and it
        is capped at `limit` rows: a feed load writes ~18 impressions, so
        letting them in here means roughly twenty visits to myFAM push every
        play, completion and search out of the window - the taste model would
        be trained on what the feed showed rather than on what the listener
        did, and would then rank on it. Impressions are read by
        `impressions_for`, which nothing in the ranking path calls.
        """
        try:
            rows = self._conn().execute(
                "SELECT kind, topic_id, text, tags, at, thread FROM events"
                " WHERE user_id = ? AND kind NOT IN (?, ?)"
                " ORDER BY at DESC LIMIT ?",
                # Nor a retired "not interested" row (§171): see `HIDE`.
                (user_id, IMPRESSION, HIDE, limit),
            ).fetchall()
        except Exception:
            log.exception("could not read interactions")
            return []
        return [
            Event(user_id, r[0], r[1], r[2], tuple(t for t in r[3].split(",") if t),
                  r[4], r[5] or "")
            for r in rows
        ]

    def open_threads(self, user_id: str, limit: int = 8,
                     since: float = 0.0) -> list[dict]:
        """Threads from episodes this listener finished, newest first.

        Each finished episode carries the model's guess at what its listener
        would most likely ask next - the same prompt the player's Go Deeper
        button offers. This is where those land: an episode they have already
        heard, and the obvious question after it, one tap from being answered.

        A thread they have since asked about *or listened to* is dropped - it
        is no longer open - which is why this reads the log rather than a
        stored list. `since` keeps only episodes finished after it: Go Deeper
        asks for the last week, so a thread is always about something this
        listener heard recently rather than an adjacent guess at an old one.
        """
        events = self.for_user(user_id, limit=200)
        asked = " ".join(e.text.lower() for e in events
                         if e.kind in ("search", "play", "complete") and e.text)
        seen: set[str] = set()
        out: list[dict] = []
        for event in events:
            thread = (event.thread or "").strip()
            if not thread or event.kind != "complete" or event.at < since:
                continue
            key = thread.lower()
            if key in seen or key in asked:
                continue
            seen.add(key)
            out.append({
                "thread": thread,
                "title": thread[:1].upper() + thread[1:],
                "from_title": (BANK_BY_ID[event.topic_id].title
                               if event.topic_id in BANK_BY_ID else event.text),
                "at": event.at,
            })
            if len(out) >= limit:
                break
        return out

    @_per_listener
    def heard(self, user_id: str, limit: int = 5000) -> list[tuple[str, str, float]]:
        """(topic_id, question, at) for everything this listener has heard:
        finished, or half heard (`RAIL_HEARD_SHARE`, §837) - not a tap,
        which is all a `play` is.

        Separate from `for_user` on purpose: that read is capped at the last
        400 behavioural events because it feeds `taste`, and a play that has
        scrolled out of a taste window is still an episode they have heard.
        "No repeats" is a statement about their whole history, so it gets a
        read of its own. Every surface counts - a search, an Explore replay,
        a shared link - which is why the question is returned beside the id.
        """
        try:
            rows = self._conn().execute(
                "SELECT topic_id, text, at FROM events"
                " WHERE user_id = ? AND kind = 'complete'"
                " ORDER BY at DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
            rows += self._conn().execute(
                "SELECT topic_id, question, at FROM rail_heard"
                " WHERE user_id = ? ORDER BY at DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        except Exception:
            log.exception("could not read listening history")
            return []
        return [(r[0] or "", r[1] or "", float(r[2])) for r in rows]

    def mark_rail_heard(self, user_id: str, query: str, at: float,
                        topic_id: str = "") -> bool:
        """Keep that half of this question was heard (§837).
        `note_progress` is the only caller on a request path; tests call it
        to say a listen they invented got that far. Never raises."""
        self._listener_wrote(user_id)
        norm = _norm_question(query)
        if not user_id or not norm:
            return False
        try:
            self._conn().execute(
                "INSERT INTO rail_heard (user_id, question, topic_id, at)"
                " VALUES (?, ?, ?, ?) ON CONFLICT(user_id, question) DO UPDATE"
                " SET at = excluded.at, topic_id = CASE WHEN excluded.topic_id"
                " != '' THEN excluded.topic_id ELSE rail_heard.topic_id END",
                (user_id[:64], norm[:300], (topic_id or "")[:200], float(at)))
        except Exception:
            log.exception("could not keep a half-heard listen")
            return False
        return True

    def _last_play_tile(self, user_id: str, query: str, since: float) -> str:
        """The tile id of this listener's last play of this question since
        `since`, "" for none or a play with no tile."""
        norm = _norm_question(query)
        try:
            rows = self._conn().execute(
                "SELECT text, topic_id FROM events WHERE user_id = ? AND kind = 'play'"
                " AND at >= ? ORDER BY at DESC LIMIT 200",
                (user_id, float(since)),
            ).fetchall()
        except Exception:
            log.exception("could not read plays")
            return ""
        for text, topic_id in rows:
            if _norm_question(text) == norm:
                return topic_id or ""
        return ""

    @_per_listener
    def not_interested(self, user_id: str, limit: int = 2000
                       ) -> list[tuple[str, str]]:
        """(topic_id, question) for every tile this listener said "not
        interested" to (the 11.3 packet #2). A read of its own, like `heard`:
        a choice that has scrolled out of the taste window still stands."""
        if not user_id:
            return []
        try:
            rows = self._conn().execute(
                "SELECT topic_id, text FROM events"
                " WHERE user_id = ? AND kind = ?"
                " ORDER BY at DESC LIMIT ?",
                (user_id, NOT_INTERESTED, limit),
            ).fetchall()
        except Exception:
            log.exception("could not read not-interested choices")
            return []
        return [(r[0] or "", r[1] or "") for r in rows]

    def listens_between(self, since: float, until: Optional[float] = None
                        ) -> list[tuple[str, str, str, float, str]]:
        """(user_id, topic_id, question, at, kind) for every play and
        completion in a window.

        The kind is returned because they are not two listens: the server
        writes `play` when it serves an episode's audio and the client writes
        `complete` when the same listen reaches the end, so `plays_since`
        scores every finished episode twice. `_tally_listens` counts the
        larger of the two per listener and episode. The question is returned
        because a search or an Explore replay has no tile id, and it is still
        a listen to that episode.
        """
        until = float("inf") if until is None else until
        snap = self._crowd(since)
        if snap is not None:
            # The same rows in the same order a fresh read returns (§548):
            # the snapshot is that read over a wider window.
            return [r for r in snap.rows if since <= r[3] < until]
        return self._listens_sql(since, until)

    def _listens_sql(self, since: float, until: float) -> list:
        try:
            rows = self._conn().execute(
                "SELECT user_id, topic_id, text, at, kind FROM events"
                " WHERE at >= ? AND at < ? AND kind IN ('play', 'complete')",
                (since, until),
            ).fetchall()
        except Exception:
            log.exception("could not read listens")
            return []
        return [(r[0], r[1] or "", r[2] or "", float(r[3]), r[4])
                for r in rows]

    def _crowd_mark(self) -> tuple:
        """The newest play, completion and heard listen in the database: what
        tells this process another worker has written since its snapshot."""
        row = self._conn().execute(
            "SELECT (SELECT MAX(at) FROM events WHERE kind = 'play'),"
            " (SELECT MAX(at) FROM events WHERE kind = 'complete'),"
            " (SELECT MAX(at) FROM heard_listens)").fetchone()
        return tuple(float(v) if v is not None else None for v in row)

    def _crowd(self, since: float) -> Optional["_CrowdSnapshot"]:
        """The shared snapshot of the crowd's listens, current as of now, or
        None when it cannot answer a read reaching back to `since` - which is
        then read from the database as it always was (§548)."""
        clock = time.monotonic()
        with _CROWD_LOCK:
            gen = _CROWD_GEN.get(self.path, 0)
            snap = _CROWD.get(self.path)
        if snap is not None and (snap.gen != gen
                                 or clock - snap.taken >= CROWD_REFRESH_SECONDS):
            snap = None
        if snap is not None and clock - snap.checked < CROWD_CHECK_SECONDS:
            return snap if since >= snap.lo else None
        try:
            mark = self._crowd_mark()
        except Exception:
            log.exception("could not check the crowd snapshot; reading directly")
            return None
        if snap is not None and snap.mark == mark:
            snap.checked = clock
            return snap if since >= snap.lo else None
        lo = time.time() - CROWD_SPAN
        if since < lo:
            return None
        try:
            rows = self._listens_sql_raising(lo)
            heard = [(r[0], r[1], float(r[2])) for r in self._conn().execute(
                "SELECT user_id, question, at FROM heard_listens WHERE at >= ?",
                (lo,)).fetchall()]
        except Exception:
            log.exception("could not read the crowd snapshot; reading directly")
            return None
        snap = _CrowdSnapshot(lo=lo, taken=clock, gen=gen, mark=mark,
                              rows=rows, heard=heard, checked=clock)
        with _CROWD_LOCK:
            # Kept only if nothing here wrote while it was being read; this
            # read still answers the caller, which asked before that write.
            if _CROWD_GEN.get(self.path, 0) == gen:
                _CROWD[self.path] = snap
        return snap

    def _listens_sql_raising(self, since: float) -> list:
        rows = self._conn().execute(
            "SELECT user_id, topic_id, text, at, kind FROM events"
            " WHERE at >= ? AND at < ? AND kind IN ('play', 'complete')",
            (since, float("inf")),
        ).fetchall()
        return [(r[0], r[1] or "", r[2] or "", float(r[3]), r[4])
                for r in rows]

    def last_play_at(self, user_id: str, query: str, since: float
                     ) -> Optional[float]:
        """When the server last began serving this listener this question
        (`play`, written as the audio started), or None inside `since`."""
        norm = _norm_question(query)
        if not user_id or not norm:
            return None
        try:
            rows = self._conn().execute(
                "SELECT text, at FROM events WHERE user_id = ? AND kind = 'play'"
                " AND at >= ? ORDER BY at DESC LIMIT 200",
                (user_id, float(since)),
            ).fetchall()
        except Exception:
            log.exception("could not read plays")
            return None
        for text, at in rows:
            if _norm_question(text) == norm:
                return float(at)
        return None

    def note_progress(self, user_id: str, query: str, seconds: float,
                      minutes: float, duration: float = 0.0,
                      now: Optional[float] = None) -> bool:
        """A position the player reported, kept as a heard listen when it is
        one (`counts_as_heard`, §433) against the play the server served.
        True when it was. Never raises: a position is never worth playback."""
        self._listener_wrote(user_id)
        now = time.time() if now is None else now
        norm = _norm_question(query)
        if not user_id or not norm:
            return False
        played = self.last_play_at(user_id, query, now - HEARD_PLAY_LOOKBACK)
        if played is not None:
            self.note_listen_time(user_id, norm, seconds, now, played)
            if half_heard(seconds, minutes, duration, now - played):
                self.mark_rail_heard(
                    user_id, query, now,
                    self._last_play_tile(user_id, query, now - HEARD_PLAY_LOOKBACK))
        if played is None or not counts_as_heard(seconds, minutes, duration,
                                                 now - played):
            return False
        return self.mark_heard(user_id, query, now)

    def note_listen_time(self, user_id: str, question: str, seconds: float,
                         now: float, played: float) -> float:
        """Credit the audio heard since this listener's last report (§727).

        The credit is how far the position moved forward, held to what the
        wall clock allows at `MAX_PLAYBACK_SPEED` since the last report (or
        since the server began serving the play, for an episode's first
        report): a drag along the bar is not listening, and a report after a
        long pause credits only the gap a player could have played. A step
        back or a new episode starts the count again. Returns the seconds
        credited; never raises."""
        self._listener_wrote(user_id)
        norm = _norm_question(question)
        seconds = max(0.0, float(seconds or 0))
        if not user_id or not norm:
            return 0.0
        try:
            conn = self._conn()
            row = conn.execute(
                "SELECT question, seconds, at FROM listen_clock WHERE user_id = ?",
                (user_id[:64],)).fetchone()
            if row and row[0] == norm and float(row[2]) >= played:
                moved, since = seconds - float(row[1]), float(row[2])
            else:
                moved, since = seconds, float(played)
            credit = max(0.0, min(moved, (now - since) * MAX_PLAYBACK_SPEED,
                                  LISTEN_CREDIT_MAX))
            conn.execute(
                "INSERT INTO listen_clock (user_id, question, seconds, at)"
                " VALUES (?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET"
                " question = excluded.question, seconds = excluded.seconds,"
                " at = excluded.at",
                (user_id[:64], norm[:300], seconds, float(now)))
            if credit > 0:
                conn.execute(
                    "INSERT INTO listen_time (user_id, day, seconds) VALUES (?, ?, ?)"
                    " ON CONFLICT(user_id, day) DO UPDATE SET"
                    " seconds = listen_time.seconds + excluded.seconds",
                    (user_id[:64], heard_day(now), credit))
            return credit
        except Exception:
            log.exception("could not keep listening time")
            return 0.0

    def listen_seconds(self, user_id: str, since: float = 0.0) -> float:
        """Seconds this listener listened on the whole UTC days after the
        one `since` falls in (§727): a rolling week is today and the six days
        before it, never eight partial ones. 0 for `since` is all of it."""
        try:
            row = self._conn().execute(
                "SELECT SUM(seconds) FROM listen_time WHERE user_id = ? AND day > ?",
                (user_id, heard_day(since) if since else -1)).fetchone()
        except Exception:
            log.exception("could not read listening time")
            return 0.0
        return float(row[0] or 0.0) if row else 0.0

    def listen_measured_since(self, user_id: str) -> Optional[float]:
        """The start of the first UTC day listening time was kept for this
        listener (§727), or None before any was: minutes count from then."""
        try:
            row = self._conn().execute(
                "SELECT MIN(day) FROM listen_time WHERE user_id = ?",
                (user_id,)).fetchone()
        except Exception:
            log.exception("could not read listening time")
            return None
        return float(row[0]) * 86400.0 if row and row[0] is not None else None

    @_per_listener
    def listen_days(self, user_id: str) -> list[int]:
        """Every UTC day this listener heard something or listened at all,
        oldest first: `heard_days` (§639) and `listen_time` (§727)."""
        days: set[int] = set()
        for table in ("heard_days", "listen_time"):
            try:
                rows = self._conn().execute(
                    f"SELECT day FROM {table} WHERE user_id = ?", (user_id,)).fetchall()
            except Exception:
                log.exception("could not read %s", table)
                continue
            days.update(int(r[0]) for r in rows)
        return sorted(days)

    def heard_questions(self, since: float = 0.0,
                        user_id: str = "") -> list[tuple[str, str]]:
        """(user_id, normalised question) for every heard listen whose
        latest hearing is from `since` (§433), for one listener or all."""
        sql = "SELECT user_id, question FROM heard_listens WHERE at >= ?"
        args: list = [float(since)]
        if user_id:
            sql += " AND user_id = ?"
            args.append(user_id)
        try:
            rows = self._conn().execute(sql, tuple(args)).fetchall()
        except Exception:
            log.exception("could not read heard listens")
            return []
        return [(r[0], r[1]) for r in rows]

    def played_tags(self, since: float = 0.0,
                    user_id: str = "") -> dict[tuple[str, str], tuple[str, ...]]:
        """(user_id, normalised question) -> the tags its latest play or
        finish carried, from `since`, for one listener or all (§727). The
        tags are the episode's one category and the subjects logged with it
        (`app._episode_category`, §209)."""
        sql = ("SELECT user_id, text, tags FROM events"
               " WHERE kind IN ('play', 'complete') AND at >= ?")
        args: list = [float(since)]
        if user_id:
            sql += " AND user_id = ?"
            args.append(user_id)
        try:
            rows = self._conn().execute(sql + " ORDER BY at", tuple(args)).fetchall()
        except Exception:
            log.exception("could not read played tags")
            return {}
        out: dict[tuple[str, str], tuple[str, ...]] = {}
        for user, text, tags in rows:
            norm = _norm_question(text)
            found = tuple(t for t in (tags or "").split(",") if t)
            if norm and found:
                out[(user, norm)] = found
        return out

    def _backfill_heard_days(self, conn) -> None:
        """Once, when `heard_days` is first made: the days `heard_listens`
        still remembers. Best effort - a question heard again since has
        only its latest day - and never worth failing to start over."""
        try:
            if conn.execute("SELECT 1 FROM heard_days LIMIT 1").fetchone():
                return
            rows = conn.execute("SELECT user_id, at FROM heard_listens").fetchall()
            for user_id, at in rows:
                conn.execute(
                    "INSERT INTO heard_days (user_id, day) VALUES (?, ?)"
                    " ON CONFLICT(user_id, day) DO NOTHING",
                    (user_id, heard_day(at)))
        except Exception:
            log.exception("could not fill heard_days from heard_listens")

    def mark_heard(self, user_id: str, query: str, at: float,
                   topic_id: str = "") -> bool:
        """Keep one heard listen. `note_progress` is the only caller on a
        request path; a seed (`tools/seed_demo.py`) and tests call it to say
        a listen they invented was heard. A bare tile id takes its tile's
        question, as `_tally_listens` reads a play without one."""
        self._listener_wrote(user_id)
        if not query and topic_id:
            known = known_topics(at)
            query = known[topic_id].query if topic_id in known else ""
        norm = _norm_question(query)
        if not user_id or not norm:
            return False
        try:
            self._conn().execute(
                "INSERT INTO heard_listens (user_id, question, at) VALUES (?, ?, ?)"
                " ON CONFLICT(user_id, question) DO UPDATE SET at = excluded.at",
                (user_id[:64], norm[:300], float(at)))
            # The day it was heard on, kept apart (§639): the row above is
            # overwritten the next time this question is heard.
            self._conn().execute(
                "INSERT INTO heard_days (user_id, day) VALUES (?, ?)"
                " ON CONFLICT(user_id, day) DO NOTHING",
                (user_id[:64], heard_day(at)))
        except Exception:
            log.exception("could not keep a heard listen")
            return False
        finally:
            _crowd_changed(self.path)
        return True

    def heard_since(self, since: float) -> set[tuple[str, str]]:
        """(user_id, normalised question) for every listen heard past its
        threshold since then (§433). Completions are read from `events`."""
        snap = self._crowd(since)
        if snap is not None:
            return {(u, q) for u, q, at in snap.heard if at >= since}
        try:
            rows = self._conn().execute(
                "SELECT user_id, question FROM heard_listens WHERE at >= ?",
                (float(since),),
            ).fetchall()
        except Exception:
            log.exception("could not read heard listens")
            return set()
        return {(r[0], r[1]) for r in rows}

    def searches_since(self, since: float) -> list[tuple[str, str]]:
        """(user_id, question) for every search in the window (§190).

        What the search page's "Trending searches" counts: the most searched
        questions of the last two hours. A guest's searches are never in the
        log (`app._remembers`), so these are account holders' searches only.
        """
        try:
            rows = self._conn().execute(
                "SELECT user_id, text FROM events"
                " WHERE at >= ? AND kind = 'search' AND text != ''",
                (since,),
            ).fetchall()
        except Exception:
            log.exception("could not read searches")
            return []
        return [(r[0], r[1]) for r in rows]

    def plays_since(self, since: float) -> list[tuple[str, str]]:
        """(user_id, topic_id) for every bank topic played in the window."""
        try:
            rows = self._conn().execute(
                "SELECT user_id, topic_id FROM events"
                " WHERE at >= ? AND topic_id != '' AND kind IN ('play', 'complete')",
                (since,),
            ).fetchall()
        except Exception:
            log.exception("could not read plays")
            return []
        return [(r[0], r[1]) for r in rows]

    def has_played(self, user_id: str) -> bool:
        """Whether this listener has played anything (§961, the "empty"
        test): a play or a finish in the log, or a heard rail tile. Raises
        on a store that fails, so the caller refuses rather than moves."""
        if not user_id:
            return False
        conn = self._conn()
        if conn.execute("SELECT 1 FROM events WHERE user_id = ?"
                        " AND kind IN ('play', 'complete') LIMIT 1",
                        (user_id,)).fetchone():
            return True
        for table in ("heard_listens", "rail_heard"):
            if conn.execute(f"SELECT 1 FROM {table} WHERE user_id = ? LIMIT 1",
                            (user_id,)).fetchone():
                return True
        return False

    def first_of(self, kind: str, user_ids: Iterable[str]) -> dict[str, float]:
        """{user_id: the time of their first `kind` event} for these
        accounts, those with none left out. The waitlist admin's baseline
        (beta-invite-onboarding-spec.md, phase 3): the first play of
        accounts let in before the first run was stamped (`invites.FirstRun`)."""
        ids = [u for u in dict.fromkeys(user_ids) if u]
        out: dict[str, float] = {}
        try:
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                marks = ",".join("?" * len(chunk))
                for uid, at in self._conn().execute(
                        f"SELECT user_id, MIN(at) FROM events WHERE kind = ?"
                        f" AND user_id IN ({marks}) GROUP BY user_id",
                        (kind, *chunk)).fetchall():
                    out[uid] = float(at)
        except Exception:
            log.exception("could not read first %s events", kind)
        return out

    def impression_outcomes(self, since: float = 0.0,
                            now: Optional[float] = None) -> list[dict]:
        """Every tile put in front of somebody in the window, and whether they
        took it. The impression-to-play join.

        **This data has been written since impressions shipped and nothing has
        ever read it this way.** The ranking asks "will they like it"
        (`_affinity`) and, negatively, "have they ignored it" (`fatigue`);
        neither is a measurement of whether a tile actually gets tapped. This
        is that measurement, and it is a plain query over rows that already
        exist rather than anything new to collect.

        One row per **occasion** - a distinct `FATIGUE_BUCKET` hour in which
        the tile was in front of them - never one per impression row. A rail
        scrolls and a page gets refreshed, and counting renders would report
        the most-reloaded feed as the least effective one. This is the same
        unit `impression_occasions` counts, deliberately: the ranking's
        negative signal and its positive one should not disagree about what
        "shown" means.

        And it is *not* one row per (listener, tile) either. A tile offered on
        nine separate days and taken on the tenth is nine offers that were
        passed over and one that was not - collapsing them would score it as a
        tile that works, when what it actually did was wear somebody down.

        Attribution is **last touch before the play**. A tile can be on two
        rails of one page and in several days of feeds, so the credit goes to
        the impression that was most recently in front of them when they
        pressed it. Without a play, the last impression in the window carries
        the miss. Sections and algorithm versions therefore partition the
        rows, which is what makes "which rail converts" answerable rather than
        a sum that double-counts.

        A play *before* any impression is not counted at all: they found the
        episode somewhere else, and crediting a rail for it would flatter
        whichever rail happened to show it afterwards.
        """
        now = time.time() if now is None else now
        try:
            shown = self._conn().execute(
                "SELECT user_id, topic_id, section, algo, at FROM events"
                " WHERE kind = ? AND topic_id != '' AND at >= ?"
                " ORDER BY at",
                (IMPRESSION, float(since)),
            ).fetchall()
            played = self._conn().execute(
                "SELECT user_id, topic_id, MIN(at) FROM events"
                " WHERE kind IN ('play', 'complete') AND topic_id != ''"
                " AND at >= ? GROUP BY user_id, topic_id",
                (float(since),),
            ).fetchall()
        except Exception:
            # Same rule as every other read in this class. A report that
            # cannot run is a report; a feed that cannot load is an outage.
            log.exception("could not read impression outcomes")
            return []

        first_play = {(r[0], r[1]): float(r[2]) for r in played}
        # (user, topic, hour) -> that occasion. Rows arrive in time order, so
        # a second render inside the same hour simply overwrites the first,
        # which is what makes this a count of occasions.
        occasions: dict[tuple[str, str, int], dict] = {}
        for user_id, topic_id, section, algo, at in shown:
            at = float(at)
            play_at = first_play.get((user_id, topic_id))
            if play_at is not None and at > play_at:
                # Shown again after they had already played it. That is the
                # feed repeating itself, not an offer they took.
                continue
            occasions[(user_id, topic_id, int(at / FATIGUE_BUCKET))] = {
                "user_id": user_id,
                "topic_id": topic_id,
                "section": section,
                "algo": algo,
                "at": at,
                "taken": False,
                "lag": None,
            }

        # Last touch. Of the occasions before the play, exactly one gets the
        # credit: the most recent. Crediting all of them would make a tile
        # that had to be offered nine times look nine times as effective as
        # one taken the first time it appeared.
        best: dict[tuple[str, str], dict] = {}
        for row in occasions.values():
            pair = (row["user_id"], row["topic_id"])
            if pair not in first_play:
                continue
            if pair not in best or row["at"] > best[pair]["at"]:
                best[pair] = row
        for pair, row in best.items():
            row["taken"] = True
            row["lag"] = first_play[pair] - row["at"]

        return sorted(occasions.values(), key=lambda r: r["at"])

    def engagement_totals(self, since: float = 0.0) -> tuple[dict, int, int]:
        """`{topic_id: (offered, taken)}`, plus the same two totalled.

        The *aggregate* of `impression_outcomes`, done in SQL rather than by
        loading the rows and counting them in Python. `impression_outcomes`
        is a report and may read a month of impressions into memory; this one
        is on the feed's read path and may not.

        An **occasion** is one (listener, tile, `FATIGUE_BUCKET` hour), the
        same unit fatigue counts, so the positive and negative signals cannot
        disagree about what "shown" means. A tile is **taken** by a listener
        who played it having been shown it first - the `EXISTS` is what makes
        that "first", and without it an episode somebody found by searching
        would be scored as a tile that converts.

        Global, and that is the point: one answer serves every listener, so
        this is a query per cache window for the whole deployment rather than
        one per page load. See `ENGAGEMENT_WEIGHT` for why the per-listener
        version is not worth having.
        """
        try:
            offers = self._conn().execute(
                "SELECT topic_id,"
                " COUNT(DISTINCT user_id || ':' || CAST(at / ? AS INTEGER))"
                " FROM events WHERE kind = ? AND topic_id != '' AND at >= ?"
                " GROUP BY topic_id",
                (FATIGUE_BUCKET, IMPRESSION, float(since)),
            ).fetchall()
            taken = self._conn().execute(
                "SELECT p.topic_id, COUNT(DISTINCT p.user_id) FROM events p"
                " WHERE p.kind IN ('play', 'complete') AND p.topic_id != ''"
                " AND p.at >= ? AND EXISTS ("
                "   SELECT 1 FROM events i WHERE i.kind = ?"
                "   AND i.user_id = p.user_id AND i.topic_id = p.topic_id"
                "   AND i.at <= p.at AND i.at >= ?)"
                " GROUP BY p.topic_id",
                (float(since), IMPRESSION, float(since)),
            ).fetchall()
        except Exception:
            # The rule every read in this class keeps. A feed with no
            # engagement term is the feed that shipped before this existed,
            # which is a far better outcome than no feed.
            log.exception("could not read engagement totals")
            return {}, 0, 0

        taken_by = {r[0]: int(r[1]) for r in taken}
        out = {r[0]: (int(r[1]), min(int(r[1]), taken_by.get(r[0], 0)))
               for r in offers}
        return (out,
                sum(o for o, _t in out.values()),
                sum(t for _o, t in out.values()))

    def subject_texts(self, since: float = 0.0,
                      limit: int = 20000) -> list[tuple[str, str]]:
        """`(listener, text)` for everything anybody said in the window.

        What the category sweep reads. Behavioural kinds only - an impression
        carries no text and would contribute nothing, and including it would
        let *the feed's own tiles* mint the vocabulary the feed is ranked in,
        which is the impression rule arriving through a different door.

        Bounded, because this runs in a background sweep on a table that grows
        forever and a query with no ceiling is one that is fine for a year.
        """
        try:
            rows = self._conn().execute(
                "SELECT user_id, text FROM events"
                " WHERE kind NOT IN (?, ?, ?) AND text != '' AND at >= ?"
                " ORDER BY at DESC LIMIT ?",
                # Nor what somebody said "not interested" to: a subject
                # waved off is not a subject to mint (§161, 11.3 #2).
                (IMPRESSION, HIDE, NOT_INTERESTED, float(since), int(limit)),
            ).fetchall()
        except Exception:
            log.exception("could not read subject texts")
            return []
        return [(r[0], r[1]) for r in rows]

    def users_who_played(self, topic_ids: Iterable[str]) -> dict[str, set[str]]:
        """topic_id -> the users who played it. The co-listener join."""
        ids = list(topic_ids)
        if not ids:
            return {}
        marks = ",".join("?" * len(ids))
        try:
            rows = self._conn().execute(
                f"SELECT topic_id, user_id FROM events WHERE topic_id IN ({marks})"
                " AND kind IN ('play', 'complete')",
                ids,
            ).fetchall()
        except Exception:
            log.exception("could not read co-listeners")
            return {}
        out: dict[str, set[str]] = {}
        for topic_id, user_id in rows:
            out.setdefault(topic_id, set()).add(user_id)
        return out

    def count(self) -> int:
        """How many events the log holds. For a report, never for ranking."""
        try:
            return self._conn().execute(
                "SELECT COUNT(*) FROM events").fetchone()[0]
        except Exception:
            log.exception("could not count events")
            return 0

    def clear(self) -> int:
        """Empty the log. Every listener, every kind.

        Not part of account deletion and not reachable from any listener path
        - `forget` is the per-listener one and is what deletion uses. This is
        the blank slate for measuring the recommender: with seeded plays in
        the log, "is myFAM recommending the right things" has an unknown
        share of its answer coming from listeners who do not exist. See
        `tools/wipe_demo_data.py`.

        Everything here is behaviour rather than anything a listener made, so
        nothing they could point at is lost - but the taste model does start
        from nothing, and that is a real cost rather than a formality.
        """
        self._listener_wrote()
        try:
            cur = self._conn().execute("DELETE FROM events")
            removed = cur.rowcount or 0
        except Exception:
            log.exception("could not clear the event log")
            return 0
        finally:
            _crowd_changed(self.path)
        # What was "already logged this hour" is of the rows just emptied
        # ([wipe-derived]): kept, the next page would log nothing.
        with self._shown_lock:
            self._shown.clear()
        # Derived from the plays it empties (§124, [wipe-derived]): who heard
        # what goes with the log it was measured against.
        try:
            self._conn().execute("DELETE FROM heard_listens")
            self._conn().execute("DELETE FROM heard_days")
            self._conn().execute("DELETE FROM rail_heard")
            # Listening time (§727) is measured against the same plays.
            self._conn().execute("DELETE FROM listen_time")
            self._conn().execute("DELETE FROM listen_clock")
            _wiped(self.path)
        except Exception:
            log.exception("could not clear the heard listens")
        finally:
            _crowd_changed(self.path)
        # The fitted order goes with the log it was fitted to (§124's rule:
        # a wipe takes what is derived from what it empties).
        try:
            self.clear_learned_model()
        except Exception:
            log.exception("could not clear the ranking model")
        return removed

    def forget(self, user_id: str) -> int:
        """Erase everything this store holds for one listener.

        Part of account deletion, which App Store guideline 5.1.1(v) requires
        of any app that creates accounts. Each store implements its own rather
        than a central deleter reaching into six databases by table name: that
        deleter silently stops covering the seventh, and the failure is
        invisible until somebody audits it.

        Returns rows removed, so the endpoint can report what it did rather
        than that it tried.
        """
        self._listener_wrote(user_id)
        removed = 0
        for table in ('events', 'heard_listens', 'heard_days', 'rail_heard',
                      'listen_time', 'listen_clock'):
            try:
                cur = self._conn().execute(
                    f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
                removed += cur.rowcount or 0
            except Exception:
                log.exception("could not erase %s for %r", table, user_id)
        with self._shown_lock:
            self._shown.pop(user_id[:64], None)
        _crowd_changed(self.path)
        _wiped(self.path)
        return removed


def taste(events: Iterable[Event], now: Optional[float] = None,
          interests: Iterable[str] = ()) -> dict[str, float]:
    """Tag affinity for one listener: a tree of subjects, recency-weighted,
    signed, normalised - with their chosen interests held constant on top.

    Computed on read rather than stored. A stored profile is a cache that can
    disagree with the log it came from; this cannot.

    **A tree, not a bag of tags** (§202). Each event's weight goes in full to
    the most specific subjects it carries and `ANCESTOR_SHARE` per level to
    every heading above them (`tag_shares`), so a Bengals listener's profile
    reads Bengals > NFL > American football > sport. `taste_tree` draws it.

    `interests` are what they chose: facets, catalogue ids or typed subjects
    (`interest_shares`). They are added **after** normalisation at
    `INTEREST_WEIGHT` and never decay, so no amount of listening shrinks
    them and no skip takes them below it (§202, reversing the old "starting
    position that real listening outvotes").
    """
    now = time.time() if now is None else now
    scores: dict[str, float] = {}
    tree = category_tree()
    shares_for: dict[frozenset, dict[str, float]] = {}
    for event in events:
        weight = EVENT_WEIGHT.get(event.kind, 0.0) * _decay(max(0.0, now - event.at))
        if not weight:
            continue
        tags = set(event.tags)
        if event.text:
            # **The stored tags are kept and the text is re-read.** A node
            # minted last week did not exist when this row was written, so its
            # `tags` column cannot mention it - and a vocabulary that only
            # applied to events written after it appeared would take a month
            # to be worth anything to anybody who was already here.
            #
            # Re-matching rather than rewriting: the log stays append-only and
            # the stored tags stay exactly what the ranker believed at the
            # time, which is what makes an old feed reproducible. What is
            # re-read is the listener's own words, which have not changed.
            tags |= _reread(event.text, bool(tags))
        key = frozenset(tags)
        shares = shares_for.get(key)
        if shares is None:
            shares = shares_for[key] = tag_shares(tags)
        for tag, share in shares.items():
            scores[tag] = scores.get(tag, 0.0) + weight * share
    peak = max((abs(v) for v in scores.values()), default=0.0)
    profile = {k: v / peak for k, v in scores.items()} if peak else {}
    for tag, share in interest_shares(interests).items():
        profile[tag] = INTEREST_WEIGHT * share + max(0.0, profile.get(tag, 0.0))
    return profile


#: What `taste` re-reads in a heard text, for one tree and one set of team
#: catalogues (§800). The re-read stays - a node minted today still files
#: last month's listens (`rule:taste-tree`'s re-read, above) - but it is
#: done once per text per vocabulary, not on every page for every listen.
_REREAD_MEMO: dict = {}
_REREAD_KEY: list = [None]
MAX_REREAD_MEMO = 50000


def _reread(text: str, has_tags: bool) -> frozenset:
    """`tree.match(text)` for an event that stored tags, `tags_for_text`
    for one that did not - remembered until the vocabulary changes."""
    tree = category_tree()
    try:
        import balldontlie_scores

        teams = tuple(sorted((k, v[0]) for k, v in
                             list(balldontlie_scores.TEAMS.items()) if v))
    except Exception:  # noqa: BLE001
        teams = ()
    generation = (id(tree), getattr(tree, "_loaded_at", 0.0), teams)
    if _REREAD_KEY[0] != generation:
        _REREAD_MEMO.clear()
        _REREAD_KEY[0] = generation
    key = (text, has_tags)
    found = _REREAD_MEMO.get(key)
    if found is None:
        found = frozenset(tree.match(text) if has_tags else tags_for_text(text))
        if len(_REREAD_MEMO) >= MAX_REREAD_MEMO:
            _REREAD_MEMO.clear()
        _REREAD_MEMO[key] = found
    return found


def chosen_taste(interests: Iterable[str],
                 now: Optional[float] = None) -> tuple:
    """What Made for you is ranked on: **the topics a listener chose, and
    nothing else** (§705, at the owner's direction).

    Returns `(profile, familiar)` - `taste` over no events at all, and a
    `FamiliarWords` holding no word they ever typed or played, only the
    names of what they follow. So no search, play, finish, skip, share,
    save, vibe or mix reaches the rail's order; nor does where they live,
    what other listeners tap (`engagement`), a fitted order (`learned_rank`)
    or meaning read off their history (`taste_vectors`). `build_feed` and
    `build_section` pass exactly these two and none of those.

    One function so the rail and its View more cannot drift apart, and so
    the rule has one place a test can pin.
    """
    interests = list(interests or ())
    return (taste((), now, interests),
            FamiliarWords().naming(followed_names(interests)))


def _parent_tag(tag: str) -> str:
    """One level up: a subtag's facet, a category's parent, "" for a facet
    or a tag no vocabulary knows."""
    if tag in TAG_LABELS:
        return ""
    if tag in TAG_PARENT:
        return TAG_PARENT[tag]
    try:
        chain = category_tree().ancestors(tag)
    except Exception:  # noqa: BLE001 - a vocabulary never takes the page away
        return ""
    return chain[0] if chain else ""


def lineage(tag: str) -> list[str]:
    """Every heading above `tag`, nearest first, ending at its facet when
    one is known: `cincinnati bengals` -> nfl, american football, sports."""
    out: list[str] = []
    seen = {tag}
    current = tag
    while True:
        parent = _parent_tag(current)
        if not parent or parent in seen:
            return out
        out.append(parent)
        seen.add(parent)
        current = parent


def tag_shares(tags: Iterable[str]) -> dict[str, float]:
    """How one signal on these tags is spread over the subject tree (§202).

    The most specific tags - those no other tag in the set sits under - get
    a share of 1.0; each heading above one gets `ANCESTOR_SHARE ** levels`,
    the largest where two lineages meet. Headings missing from the set are
    added, so a tag stored without its ancestry still reaches them.
    """
    tags = {t for t in tags if t}
    if not tags:
        return {}
    lines = {t: lineage(t) for t in tags}
    above = {a for line in lines.values() for a in line}
    leaves = [t for t in tags if t not in above] or list(tags)
    shares: dict[str, float] = {}
    for leaf in leaves:
        shares[leaf] = 1.0
        for level, heading in enumerate(lines[leaf], 1):
            share = ANCESTOR_SHARE ** level
            if share > shares.get(heading, 0.0):
                shares[heading] = share
    return shares


def _tags_for_interest(value: str) -> tuple[str, ...]:
    """What one chosen interest is about: a tag as itself, a catalogue
    subject as its tags plus what the tree finds in its name, anything typed
    as its words."""
    if value in TAG_LABELS or value in TAG_PARENT:
        return (value,)
    tree = category_tree()
    try:
        if tree.get(value) is not None:
            return (value,)
    except Exception:  # noqa: BLE001
        pass
    entry = CATALOGUE_BY_ID.get(value)
    if entry is not None:
        try:
            found = tuple(tree.match(entry.label))
        except Exception:  # noqa: BLE001
            found = ()
        return tuple(entry.tags) + found
    if _college_side(value):
        # A school's side is followed by its name, as a team the tree leaves
        # out is; its college sport is the subject next door (`chosen_kin`),
        # never its own, or every Division II game would be theirs (§155).
        return ("sports",)
    node = follow_node(value)
    if node:
        # A subject followed off the follow screen, stored as its label.
        return (node,)
    teams = _teams_named(value)
    if teams:
        # §695: "Boston sports" is the Celtics, Bruins, Red Sox and Patriots.
        # A team the tree holds is its node; one it leaves out
        # (`category_seed.LEFT_TO_GROW`) is followed by name alone
        # (`followed_names`), and sport is the heading either way.
        nodes = tuple(node for node in teams.values()
                      if node and tree.get(node) is not None)
        return nodes + ("sports",)
    return tags_for_text(value)


#: A college sport a typed interest may end in, and the node it is filed
#: under (12.8.26 packet, the owner over "Related to Cal Football" on five
#: Champions League games). "Cal Football" was read by its words, and the
#: tree's "football" is the world's game, so every soccer fixture was the
#: subject next door.
_COLLEGE_SPORTS = {"football": "college football",
                   "basketball": "college basketball",
                   "hoops": "college basketball"}


#: The tree's node for each College Sports sport (§920), nearest first;
#: one the tree does not hold is skipped.
_COLLEGE_SPORT_NODES = {"football": ("college football",),
                        "mbb": ("college basketball",),
                        "wbb": ("college basketball",)}


def _college_said(name: str) -> tuple:
    """`(other names, side alone)` a followed school's sport is said by
    (`college_sports.headline_names`, `side_said`); ((), ()) for anything
    else or on any failure."""
    try:
        import college_sports

        return (tuple(college_sports.headline_names(name)),
                college_sports.side_said(name))
    except Exception:  # noqa: BLE001 - matched by its own words as before
        return (), ()


def _college_pick(value: str):
    """For a school's College Sports follow (§920, `college_sports.parse`:
    "Alabama softball") the tree nodes it sits beside, else None.
    Its own words are its subject; the node is only its kin, so a softball
    follow never files under football."""
    try:
        import college_sports

        found = college_sports.parse(value)
    except Exception:  # noqa: BLE001 - read by its words as before
        return None
    # A national follow ("College Football") is the tree's own node, read
    # as any subject is; only a school's sport is read here.
    if not found or not found[0]:
        return None
    nodes = list(_COLLEGE_SPORT_NODES.get(found[1], ())) + ["college sports"]
    out = []
    for node in nodes:
        try:
            if category_tree().get(node) is not None:
                out.append(node)
        except Exception:  # noqa: BLE001
            pass
    return tuple(out[:1])


def _college_side(value: str) -> str:
    """The tree node of one school's side named as "<school> <sport>" -
    "Cal Football", "Duke basketball" - or "". A school is one of the power
    conferences' names for it ("cal", "california", "ole miss") or a
    college team's school in `followable_teams.known`."""
    words = _WORD.findall(str(value or "").lower())
    if len(words) < 2 or words[-1] not in _COLLEGE_SPORTS:
        return ""
    school = " ".join(words[:-1])
    node = _COLLEGE_SPORTS[words[-1]]
    try:
        if category_tree().get(node) is None:
            return ""
    except Exception:  # noqa: BLE001
        return ""
    import power_conferences

    for schools in power_conferences.CONFERENCES.values():
        for aliases, _mascot in schools:
            if school in {power_conferences._fold(a) for a in aliases}:  # noqa: SLF001
                return node
    try:
        import followable_teams

        for _key, (name, league) in followable_teams.known().items():
            if league in followable_teams.COLLEGE and \
                    followable_teams._school_of(name) == school:  # noqa: SLF001
                return node
    except Exception:  # noqa: BLE001
        pass
    return ""


def _teams_named(value: str) -> dict:
    """The major-league teams one typed interest means, full name -> tree
    node ("" when the tree leaves it out): a city with a fan word ("Boston
    sports", "Philly teams" is not known and finds none), or one team's full
    name."""
    import category_seed

    words = _WORD.findall(str(value or "").lower())
    if not words:
        return {}
    phrase = " ".join(words)
    every = category_seed.all_teams()
    # One team, by its full name or a name that means only it - "Lakers",
    # "LA Lakers", "Lakers basketball" (§739). Followed as typed, "Lakers"
    # was a subject that was no team, so its games never reached the score
    # strip or Explore's Sports rail.
    plain = " ".join(w for w in words if w not in _FAN_WORDS
                     and w not in _TEAM_SPORT_WORDS)
    full = category_seed.team_named(phrase) or category_seed.team_named(plain)
    if full:
        return {full: every.get(full, "")}
    # Any other team a follow can mean (§746): a nickname that names one
    # team and no everyday subject ("Celtics", "Cowboys"), a school
    # ("Gonzaga"), a club ("Arsenal", "Bayern"), a WNBA team. Followed only:
    # the tree's `ALIASES` stay strict.
    try:
        import followable_teams

        nick = followable_teams.follow_nicknames()
        for said in (phrase, plain):
            key = followable_teams.key_of(said)
            if nick.get(key):
                return {nick[key]: every.get(nick[key], "")}
            other = followable_teams.team_named(said)[0]
            if other:
                return {other: every.get(other, "")}
    except Exception:  # noqa: BLE001 - the four leagues still answer
        log.exception("could not read the followable teams")
    if not _FAN_WORDS & set(words):
        return {}
    place = " ".join(w for w in words if w not in _FAN_WORDS)
    return category_seed.teams_of(place)


#: The eight headings as the follow screen names them, in the order it
#: draws them (§696). `TAG_LABELS` is the ranker's wording; this is the
#: listener's.
FOLLOW_WORLDS = (
    ("sports", "Sports"), ("world", "News & politics"),
    ("tech", "Technology"), ("money", "Money & markets"),
    ("culture", "Culture & entertainment"), ("business", "Business"),
    ("health", "Health & mind"), ("science", "Science"),
)

#: A node whose id does not read as its name. "football" is the world's
#: game and sits beside "american football", so it is said as Soccer.
FOLLOW_LABELS = {
    "football": "Soccer", "nfl": "NFL", "nba": "NBA", "mlb": "MLB",
    "nhl": "NHL", "wnba": "WNBA", "ufc": "UFC", "ncaa": "NCAA",
    "kpop": "K-pop", "ipos": "IPOs", "adhd": "ADHD", "ufos": "UFOs",
    "nato": "NATO", "nascar": "NASCAR", "indycar": "IndyCar",
    "lgbtq rights": "LGBTQ rights", "tour france": "Tour de France",
    "mens health": "Men's health", "womens health": "Women's health",
    "womens rights": "Women's rights", "childrens books": "Children's books",
    "niners": "San Francisco 49ers",
}

#: Words said in capitals inside a longer label ("NFL Draft").
_FOLLOW_UPPER = frozenset({"nfl", "nba", "mlb", "nhl", "ufc", "ncaa", "wnba",
                           "ai", "uk", "us", "eu", "un", "tv"})

_FOLLOW_MEMO: Optional[tuple] = None


def follow_label(node_id: str) -> str:
    """What the follow screen calls one tree node."""
    import category_seed

    if node_id in FOLLOW_LABELS:
        return FOLLOW_LABELS[node_id]
    home = category_seed.HOME_OF.get(node_id)
    words = (f"{home} {node_id}" if home else node_id).split()
    return " ".join(w.upper() if w in _FOLLOW_UPPER else w.capitalize()
                    for w in words)


def _follow_build() -> tuple:
    """`(tree, label -> node)`, rebuilt when the category tree is."""
    global _FOLLOW_MEMO
    import category_seed

    store = category_tree()
    stamp = getattr(store, "_loaded_at", 0.0)
    if _FOLLOW_MEMO is not None and _FOLLOW_MEMO[0] == stamp:
        return _FOLLOW_MEMO[1], _FOLLOW_MEMO[2]
    try:
        nodes = store.nodes()
    except Exception:  # noqa: BLE001 - a vocabulary never takes a page away
        nodes = {}
    kids: dict = {}
    for node_id, node in nodes.items():
        kids.setdefault(getattr(node, "parent_id", "") or "", []).append(node_id)
    by_label: dict = {}

    def entry(node_id: str) -> dict:
        label = follow_label(node_id)
        by_label.setdefault(label.lower(), node_id)
        return {"label": label}

    def below(node_id: str) -> list:
        """Everything under one subtopic: its own children first, then what
        is under them, each level A to Z."""
        out, level, seen = [], [node_id], {node_id}
        while level:
            found, named = [], []
            placed = []
            for parent in level:
                # "under" names the league a team sits in (§747: the picker
                # groups sports by league, the way a sports app does). The
                # subject's own children need none: they are under it.
                under = ({"under": follow_label(parent)}
                         if parent != node_id else {})
                for k in kids.get(parent, []):
                    if k not in seen:
                        found.append(k)
                        placed.append({**entry(k), **under})
                named += [{"label": name.title(), **under} for name in
                          category_seed.LEFT_LEAGUE.get(parent, ())]
            seen.update(found)
            out += sorted(placed + named, key=lambda e: e["label"].lower())
            level = found
        return out

    worlds = []
    for facet, label in FOLLOW_WORLDS:
        subs = []
        for node_id in kids.get(facet, []):
            more = below(node_id)
            subs.append({**entry(node_id), "more": more})
        # A to Z (§747: the owner asked for every list to be alphabetised;
        # it was largest first).
        subs.sort(key=lambda sub: sub["label"].lower())
        worlds.append({"id": facet, "label": label, "subtopics": subs})
    tree = {"worlds": worlds}
    _FOLLOW_MEMO = (stamp, tree, by_label)
    return tree, by_label


def follow_tree() -> dict:
    """What the follow screen offers (§696): the eight headings, the larger
    subjects under each, and everything under those - leagues, then teams.

    `{"worlds": [{"id", "label", "subtopics": [{"label", "more": [{"label"}]}]}]}`.
    A label is what gets followed: it is stored as the listener's topic and
    read back by `follow_node`. Built from the category tree, so a subject
    the tree grows is offered without anybody adding it here; the teams the
    tree leaves out (`category_seed.LEFT_TO_GROW`) are listed under their
    leagues and followed by name.
    """
    return _follow_build()[0]


def follow_node(label: str) -> str:
    """The tree node a follow-screen label names, or ""."""
    return _follow_build()[1].get(" ".join(str(label or "").lower().split()), "")


#: The longest subject the in-app "Follow this?" card offers, in words.
SUGGEST_MAX_WORDS = 4


def follow_suggestion(query: str, interests: Iterable[str] = (),
                      subject: str = "") -> str:
    """The one subject worth offering to follow after a search, or "".

    A team the words name first, then the most specific subject the tree
    finds in them (never a bare field: "sport" is not something to follow
    off one question), then the subject the episode's own brief resolved
    (`Brief.subject`, handed back by `/api/next`) when it is a short name.
    Nothing already followed is offered again. No model, no network.
    """
    import category_seed

    following = {s.name for s in chosen_subjects(interests)}
    following |= {" ".join(_WORD.findall(str(i).lower())) for i in interests or ()}

    def fresh(label: str) -> str:
        name = " ".join(_WORD.findall(label.lower()))
        return label if name and name not in following else ""

    subject = " ".join(str(subject or "").split()).strip(" .,:;!?\"'")
    said = f"{query or ''} {subject}"
    text = " ".join(_WORD.findall(said.lower()))
    for full, node in category_seed.all_teams().items():
        if f" {full} " in f" {text} ":
            return fresh(follow_label(node) if node else full.title())
    tree = category_tree()
    try:
        found = [t for t in tree.match(said) if _names_a_subject(t)]
        found.sort(key=lambda t: -tree.depth_of(t))
    except Exception:  # noqa: BLE001
        found = []
    if subject.lower().startswith("the "):
        subject = subject[4:]
    named = bool(subject) and len(subject.split()) <= SUGGEST_MAX_WORDS \
        and len(subject) <= 40 and not any(c.isdigit() for c in subject)
    if found:
        label = follow_label(found[0])
        # The brief's subject is what the episode is about: a node the words
        # reached by a generic phrase ("tour dates" -> Live Touring, §751's
        # aliases) is not offered over it. A node that names the subject
        # ("the US Federal Reserve" -> Federal Reserve) still is.
        own = set(_WORD.findall(subject.lower())) - {"the", "of", "and", "us"}
        if not named or own & set(_WORD.findall(label.lower())):
            return fresh(label)
    if named:
        return fresh(subject[:1].upper() + subject[1:])
    return ""


#: `chosen_subjects` by (interests, tree): asked four times a page for the
#: same listener, and the answer only changes when either does (§697).
_CHOSEN_MEMO: dict = {}
MAX_CHOSEN_MEMO = 2048


@dataclass(frozen=True)
class ChosenSubject:
    """One thing a listener chose, as the feed uses it (§695)."""

    #: The interest it came from: two teams of one "Boston sports" share it.
    interest: str
    label: str
    #: The phrase a tile says when it is about this.
    name: str
    tags: tuple
    #: The subject next door when the tree holds no node for this one: a
    #: school's side ("Cal Football") is next to its college sport and
    #: nothing higher (12.8.26 packet, the owner: "should only be directly
    #: adjacent"). Empty: one step above `tags` (§713).
    near: tuple = ()


def chosen_subjects(interests: Iterable[str]) -> list:
    """Every subject the chosen interests name, in the order chosen.

    A whole heading ("Sports", "Technology") names no subject: it orders
    the rail through `taste` and nothing more. A city's sports are its
    teams, one subject each.
    """
    tree = category_tree()
    key = (tuple(str(i) for i in interests or ()),
           getattr(tree, "_loaded_at", 0.0))
    kept = _CHOSEN_MEMO.get(key)
    if kept is not None:
        return list(kept)
    out: list = []
    seen: set = set()
    empty = FAMILIAR_STOPWORDS | _FAN_WORDS

    def add(interest: str, label: str, tags, near=()) -> None:
        words = _WORD.findall(label.lower())
        name = " ".join(words)
        # Nothing made only of words that name nothing ("the", "fans"):
        # as a followed name it would be said by nearly every tile (§697).
        if not name or name in seen or all(w in empty for w in words):
            return
        seen.add(name)
        out.append(ChosenSubject(interest, label, name, tuple(tags), tuple(near)))

    for raw in interests or ():
        value = " ".join(str(raw or "").split())
        if not value or value.lower() in TAG_LABELS:
            continue
        entry = CATALOGUE_BY_ID.get(value)
        if entry is not None:
            if entry.label.lower() in {l.lower() for l in TAG_LABELS.values()}:
                continue
            add(value, entry.label, _tags_for_interest(value))
            continue
        if value in TAG_PARENT:
            continue
        picked = _college_pick(value)
        if picked is not None:
            add(value, value[:1].upper() + value[1:], ("sports",), near=picked)
            continue
        college = _college_side(value)
        if college:
            add(value, value[:1].upper() + value[1:], ("sports",), near=(college,))
            continue
        teams = _teams_named(value)
        if teams:
            for full, node in teams.items():
                held = node and tree.get(node) is not None
                add(value, follow_label(node) if held else _team_label(full),
                    (node,) if held else ("sports",))
            continue
        try:
            node = tree.get(value)
        except Exception:  # noqa: BLE001
            node = None
        label = (getattr(node, "label", "") or value) if node else value
        add(value, label[:1].upper() + label[1:], _tags_for_interest(value))
    if len(_CHOSEN_MEMO) >= MAX_CHOSEN_MEMO:
        _CHOSEN_MEMO.clear()
    _CHOSEN_MEMO[key] = tuple(out)
    return out


def followed_names(interests: Iterable[str]) -> tuple:
    """The phrases a tile says when it is about something this listener
    chose (`FamiliarWords.names`). Never a field's own word: "sport" or
    "music" on a tile says nothing about which story it is."""
    generic = _field_words()
    return tuple(s.name for s in chosen_subjects(interests)
                 if not all(w in generic for w in s.name.split()))


def interest_topics(interests: Iterable[str]) -> list:
    """One tile per chosen subject: "Boston Celtics: What's New This Week".

    **Why they exist** (§695, the owner: "This section should feel very
    personalized as soon as someone opens the app"). Made for you could only
    rank what three shared inventories happened to hold, so a listener who
    chose Taylor Swift on a day the pool held nothing naming her was shown
    the same generic questions as somebody who chose nothing. This is the
    arrangement `local_startup_topic` already has with a listener's town: a
    title and a question composed in code - no model, no network, nothing
    claimed about today - researched on the tap like every other tile, and
    cached under that question for everybody who chose the same thing.

    Dealt round-robin across interests, so the four teams of "Boston
    sports" do not stand in front of a second interest.
    """
    by_interest: dict = {}
    for subject in chosen_subjects(interests):
        by_interest.setdefault(subject.interest, []).append(subject)
    queues = list(by_interest.values())
    order: list = []
    while any(queues):
        for queue in queues:
            if queue:
                order.append(queue.pop(0))
    tiles = []
    for subject in order:
        slug = "-".join(subject.name.split())
        tags = tuple(dict.fromkeys(subject.tags))
        tiles.append(Topic(
            id=INTEREST_TILE_PREFIX + slug,
            title=f"{subject.label}: What's New This Week",
            subtitle="The latest, and why it matters",
            query=f"what is the latest news on {subject.label} this week",
            tags=tags, icon=_icon_for_tags(tags)))
    return tiles


#: The angles a table demo's Made for you is filled with for each topic
#: typed at the table (§847): title, the card's line, the question a tap
#: asks. Composed in code like `interest_topics` - no model, no network,
#: nothing claimed about today. The first is `interest_topics`' own tile,
#: under its id, so the two share one cached episode.
DEMO_ANGLES = (
    ("{label}: What's New This Week", "The latest, and why it matters",
     "what is the latest news on {label} this week"),
    ("The Story Behind {label}", "How it got to where it is",
     "what is the story behind {label} and how did it get to where it is today"),
    ("{label}: What People Are Arguing About", "The debate, and both sides of it",
     "what are people debating about {label} right now and what are the arguments on each side"),
)


def demo_topics(interests: Iterable[str]) -> list:
    """Made for you's own tiles for a table demo (§847, the owner 12.10:
    "it can be filled with dummy episodes title and thumbnails on the topic
    if need be. They will not hear these episodes"): `DEMO_ANGLES` for every
    chosen subject, dealt an angle at a time so three topics each stand
    once before any stands twice. Ordinary tiles - a tap researches and
    writes one like any other - handed to `build_feed(own_tiles=...)` for a
    demo session only; `INTEREST_TILES_ON_RAIL` stays off for everyone
    else (§720)."""
    first = interest_topics(interests)
    labels = {s.name: s.label for s in chosen_subjects(interests)}
    tiles = list(first)
    for n, (title, line, query) in enumerate(DEMO_ANGLES[1:], start=1):
        for tile in first:
            slug = tile.id[len(INTEREST_TILE_PREFIX):]
            label = labels.get(" ".join(slug.split("-")), "")
            if not label:
                continue
            tiles.append(Topic(
                id=f"{tile.id}~{n}", title=title.format(label=label),
                subtitle=line, query=query.format(label=label),
                tags=tile.tags, icon=tile.icon))
    return tiles


def follow_preview(interests: Iterable[str], now: Optional[float] = None,
                   limit: int = 0) -> list:
    """The Made for you tiles these choices would lead with (§696), now that
    the composed "What's New This Week" tiles are off the rail (§720): the
    watcher's events for the chosen subjects, then live stories that say a
    chosen name - what the rail itself leads with. Never a mock-up: with
    nothing held about them it is empty, and the step says so."""
    now = time.time() if now is None else now
    interests = list(interests or ())
    limit = limit or VIEW_MORE_PAGE
    out = [t for t, _label in watched_events(interests, now)]
    _profile, familiar = chosen_taste(interests, now)
    seen = {t.id for t in out}
    for topic in live_topics(now):
        if len(out) >= limit:
            break
        if topic.id not in seen and followed_name(topic, familiar):
            out.append(topic)
            seen.add(topic.id)
    return out[:limit]


def watched_events(interests: Iterable[str], now: Optional[float] = None) -> list:
    """`[(tile, label)]`: what the watcher is holding for the subjects this
    listener chose (§706, `watch.py`) - a real event, titled by what
    happened, a title and a direction written on the tap. Empty wherever
    the watcher is off or has made nothing. Never raises: without it the
    rail is exactly the rail it was."""
    try:
        import watch

        return watch.tiles_for(chosen_subjects(interests), now)
    except Exception:  # noqa: BLE001
        log.exception("could not read the watcher's events")
        return []


def lead_with_events(picks: list, events: list, exclude: set,
                     limit: int) -> tuple:
    """Made for you with the watcher's events in front of everything (§706):
    `(rail, ids)`. An event is the news about a subject they chose, so it
    stands ahead of a story that merely names the subject and of the
    subject's composed tile. `events` arrive dealt one subject at a time
    (`watch.tiles_for`), so one loud subject is not the whole rail."""
    front = [t for t in events if t.id not in exclude][:limit]
    ids = {t.id for t in front}
    # A follow-up stands in for its story; neither is offered twice.
    ids |= {t.follows for t in front if t.follows}
    return front + [t for t in picks if t.id not in ids], {t.id for t in front}


def chosen_kin(interests: Iterable[str]) -> dict:
    """`{tag: label}`: every subject a chosen subject sits under, short of
    its whole heading, and the chosen subject it is there for (§713, the
    owner: "if there is no cal football, it should be able to go to another
    football story rather than a generic episode"). Cal Football is filed
    under football; the Celtics under the NBA; college football under
    American football. **One step up and no further**: the Eagles sit under
    the NFL, and American football as a whole - a Division II fixture
    (§155) - is not theirs. A tag two interests share keeps the first one's
    name. Never a root heading: "sport" is not kin to anything."""
    out: dict = {}
    for subject in chosen_subjects(interests):
        for near in _subject_kin(subject):
            out.setdefault(near, subject.label)
    return out


def _subject_kin(subject: "ChosenSubject") -> list:
    """`chosen_kin`'s tags for one subject, nearest first."""
    out = list(subject.near)
    for tag in subject.tags:
        for near in [tag] + lineage(tag)[:1]:
            if near and near not in TAG_LABELS and near not in out:
                out.append(near)
    return out


#: The sports a game is played in, as the tree names them under "sports"
#: (§886). "football" is soccer in the tree; "college football" is filed
#: under American football, college basketball under college sports, so
#: both are read by name as well.
GAME_SPORTS = ("american football", "baseball", "basketball", "combat sports",
               "cricket", "cycling", "football", "golf", "horse racing",
               "ice hockey", "motorsport", "pickleball", "rugby", "swimming",
               "tennis", "track and field", "volleyball", "winter sports")
_SPORT_BY_NAME = (("college football", "american football"),
                  ("american football", "american football"),
                  ("basketball", "basketball"), ("baseball", "baseball"),
                  ("hockey", "ice hockey"), ("soccer", "football"))


def sport_of(tag: str) -> str:
    """The game `tag` is played in ("philadelphia eagles" -> "american
    football", "college basketball" -> "basketball"), or "" when the tree
    and the name say none."""
    for node in [tag] + lineage(tag):
        if node in GAME_SPORTS:
            return node
    for word, sport in _SPORT_BY_NAME:
        if word in tag:
            return sport
    return ""


#: The sports nodes that are a game or a level, never one league: what
#: `game_leagues` leaves out of a game card's declared tags (§895).
_NOT_A_LEAGUE = frozenset(GAME_SPORTS) | {"college sports"}

#: The professional leagues a college side's nickname collides with (§895):
#: the Alabama State Hornets are not the Charlotte Hornets.
PRO_LEAGUES = frozenset({"nba", "wnba", "nfl", "mlb", "nhl"})


def level_of(tag: str) -> str:
    """"college" or "pro" for a subject that names one, else "" (§895):
    `college basketball` and anything under `college sports` are college;
    anything under the NBA, WNBA, NFL, MLB or NHL is pro."""
    chain = [tag] + lineage(tag)
    if "college sports" in chain or any(
            n.startswith("college ") or n == "ncaa" for n in chain):
        return "college"
    if any(n in PRO_LEAGUES for n in chain):
        return "pro"
    return ""


def _story_evidence(topic: Topic, tag: str, chosen=()) -> list:
    """The story's tags that may vote on what `tag` is checked against
    (§886, §895): never `tag` or the chosen ones, and never `tag`'s own
    branch - its headings, and anything filed under it or under its league.
    A misfiled nickname ("hornets" under the Charlotte Hornets) brings the
    NBA and basketball with it; counted as the story's own, the misfiling
    would vote for itself."""
    above = [tag] + lineage(tag)
    branch = set(above) - set(TAG_LABELS)
    under = branch - set(GAME_SPORTS)
    out = []
    for t in topic_tags(topic):
        if t == tag or t in chosen or t in branch:
            continue
        if any(a in under for a in lineage(t)):
            continue
        out.append(t)
    return out


def league_node(names: Iterable[str]) -> str:
    """The deepest tree node a provider's own names for a league match
    ("men's college basketball" -> `college basketball`, "NBA" -> `nba`), or
    "" when the tree places none (§895)."""
    tree = category_tree()
    best, depth = "", -1
    for name in names:
        try:
            found = tree.match(str(name))
        except Exception:  # noqa: BLE001
            continue
        for node in found:
            if node in TAG_LABELS:
                continue
            d = tree.depth_of(node)
            if d > depth:
                best, depth = node, d
    return best


def _same_branch(a: str, b: str) -> bool:
    return a == b or b in lineage(a) or a in lineage(b)


def within_league(tags: Iterable[str], node: str) -> tuple:
    """`tags`, with every sports tag outside `node`'s branch left out
    (§895): a game's provider says which league it is, and a team name the
    tree also files under another league ("Alabama State Hornets" holding
    "hornets") is a coincidence of words. Tags of another field are kept;
    nothing is dropped when `node` is ""."""
    tags = tuple(tags)
    if not node:
        return tags
    return tuple(t for t in tags
                 if _root_facet(t) != "sports" or _same_branch(t, node))


def game_leagues(topic: Topic) -> set:
    """A game card's declared league and teams (§895): its sports tags short
    of a game or a level. Empty for anything that is not a game."""
    if not getattr(topic, "live_status", ""):
        return set()
    return {t for t in topic.tags if t not in TAG_LABELS
            and t not in _NOT_A_LEAGUE and _root_facet(t) == "sports"}


def wrong_level(topic: Topic, tag: str, chosen=()) -> bool:
    """Whether a game filed under `tag` is played at the other level (§895,
    the owner 12.14.26, over Auburn against Alabama State shown to a Lakers
    follower: "This happens most consistently with ncaa sports. Because the
    team names are the same for different sports"). A college game is never
    the NBA's, however a nickname was filed: its provider's own league
    ("men's college basketball") says college. Games only - a news story may
    fairly name a college and a pro side at once (a draft pick)."""
    if not getattr(topic, "live_status", ""):
        return False
    want = level_of(tag)
    if not want:
        return False
    levels = {level_of(t) for t in _story_evidence(topic, tag, chosen)} - {""}
    if want == "pro":
        return "college" in levels
    return "pro" in levels and "college" not in levels


def off_subject(topic: Topic, tag: str, chosen=()) -> bool:
    """`wrong_sport` or `wrong_level`: filed under `tag`, but another game or
    the other level - neither theirs nor next door."""
    return wrong_sport(topic, tag, chosen) or wrong_level(topic, tag, chosen)


def wrong_sport(topic: Topic, tag: str, chosen=()) -> bool:
    """Whether `topic` is filed under `tag` but played in another game
    (§886, the owner's 12.13.26 packet, over a Florida Gulf Coast Eagles
    basketball game shown to a Philadelphia Eagles follower: "Be careful not
    to veer too far away from what the followed topic is"). A misfiled tag
    - a nickname two teams share, a writer's guess - is outvoted by the
    story's own sport; when either side names no sport, nothing is said."""
    want = sport_of(tag)
    if not want:
        return False
    # The story's own sport, from every tag but the chosen ones: those are
    # what is being checked. The headings above them stay - "american
    # football" on a college game is the story agreeing with itself.
    # §895: and never the tag's own branch, which a misfiling brings with it.
    sports = {sport_of(t) for t in _story_evidence(topic, tag, chosen)} - {""}
    # "football" is soccer in the tree, but the word is read in any American
    # football story's question: it never outvotes American football.
    if want == "american football" and "football" in sports:
        return False
    return bool(sports) and want not in sports


def misfiled_for(topic: Topic, chosen: dict) -> bool:
    """A story whose every chosen subject tag (`chosen`, `chosen_kin`'s
    keys) is another game's: not theirs, and not next door either."""
    found = [t for t in topic_tags(topic) if t in chosen]
    return bool(found) and all(off_subject(topic, t, chosen) for t in found)


def _kin_tag(topic: Topic, kin: dict) -> str:
    """The nearest chosen subject's tag this live story is filed under, or
    "". Never a minor-league fixture (§155: "a random division II college
    football game" is not what a football follower asked for) - one of
    those is offered only when it names what they follow."""
    if not kin or not _is_live_story(topic) or getattr(topic, "minor_league", False):
        return ""
    found = [t for t in topic_tags(topic) if t in kin
             and not off_subject(topic, t, kin)]
    if not found:
        return ""
    tree = category_tree()
    try:
        return max(found, key=lambda t: (tree.depth_of(t), t))
    except Exception:  # noqa: BLE001
        return found[0]


#: The most tiles from the subject next door Made for you shows (12.8.26
#: packet, the owner over five Champions League games "Related to Cal
#: Football": "that's too much ... a users interests should have priority").
RELATED_MAX = 2


def related_last(picks: list, near_ids: set) -> list:
    """`picks` with every tile of their own ahead of the subject next door
    (`near_ids`), and at most `RELATED_MAX` of those, in the ranking's
    order."""
    own = [t for t in picks if t.id not in near_ids]
    near = [t for t in picks if t.id in near_ids][:RELATED_MAX]
    return own + near


def own_subject_tags(interests: Iterable[str]) -> set:
    """The tree subjects the chosen interests are themselves, short of a
    whole heading: a story filed under one is theirs, never next door."""
    return {tag for subject in chosen_subjects(interests)
            for tag in subject.tags if tag and tag not in TAG_LABELS}


#: Rows under Made for you named for one chosen subject, "More Cal
#: Football" (§713): how many, and the fewest tiles that make one.
SHELF_COUNT = 3
SHELF_MINIMUM = 2
SHELF_PREFIX = "shelf-"
#: What a tile that only filled the rail's floor was called on its card.
#: No longer drawn (§910, the owner 12.14.26: "Take out the 'More to
#: explore' it cuts off the descriptive sentence"): `filler` is still
#: sent, empty, so an installed app draws no line and the hook keeps its
#: share of the card.
FILLER_LABEL = ""


#: §713's "More X" rows under Made for you. Off for good (12.1.26 packet):
#: the page's rails are fixed. A client that asks (`?shelves=1`) gets none.
SUBJECT_SHELVES = False

#: **No "Follow X?" anywhere** (§886, the owner's 12.13.26 packet: "I no
#: longer want 'Follow ____?' popups to be anywhere in the app"). Neither
#: the search's suggestion (`/api/follow/suggest`) nor listening's
#: (`follow_ask` on the page) names a subject while this is False; both
#: fields are still sent, empty, so an installed client draws nothing.
FOLLOW_ASKS = False


def subject_shelves(interests: Iterable[str], raised: list, why_watched: dict,
                    candidates: list, familiar, exclude: set,
                    continent: str = "") -> list:
    """`[(subject, tiles)]`: for each chosen subject, in the order it was
    chosen, what there is about it that the page does not already show -
    its own events, then stories that say its name, then stories filed
    under it or the nearest subject above it. Only a subject with
    `SHELF_MINIMUM` tiles gets a row, and no tile is on two."""
    tree = category_tree()
    taken = set(exclude)
    out = []
    for subject in chosen_subjects(interests):
        if len(out) >= SHELF_COUNT:
            break
        own_kin = dict.fromkeys(_subject_kin(subject), subject.label)
        tiles = [t for t in raised if why_watched.get(t.id) == subject.label
                 and t.id not in taken]
        named, near = [], []
        for topic in candidates:
            if topic.id in taken or any(topic.id == t.id for t in tiles):
                continue
            if followed_name(topic, familiar) == subject.name:
                named.append(topic)
                continue
            if _far_minor_league(topic, {}, continent):
                continue
            tag = _kin_tag(topic, own_kin)
            if tag:
                try:
                    depth = tree.depth_of(tag)
                except Exception:  # noqa: BLE001
                    depth = 0
                near.append((-depth, -topic.freshness, topic.id, topic))
        near.sort(key=lambda row: row[:3])
        tiles = (tiles + named + [row[3] for row in near])[:SECTION_SIZE]
        if len(tiles) < SHELF_MINIMUM:
            continue
        taken |= {t.id for t in tiles}
        out.append((subject, tiles))
    return out


#: Heard episodes on one unfollowed subject, inside `HALF_LIFE`, before the
#: listener is asked whether to follow it (§713).
FOLLOW_ASK_PLAYS = 3


def listening_suggestion(events: Iterable[Event], interests: Iterable[str],
                         now: Optional[float] = None) -> dict:
    """`{"topic", "plays"}` for the one subject this listener keeps playing
    and does not follow, or `{}` (§713, the owner choosing it from the
    list: "Three Bengals plays would prompt a follow rather than silently
    changing the rail"). Listening never orders Made for you
    (`rule:mfy-chosen-only`); this is the one thing it may do instead -
    ask. A team named, else the most specific tree subject, counted once
    an episode; never a bare heading, never what they already follow.
    No model, no network."""
    import category_seed

    now = time.time() if now is None else now
    following = {s.name for s in chosen_subjects(interests)}
    following |= {" ".join(_WORD.findall(str(i).lower())) for i in interests or ()}
    followed_tags = set(chosen_kin(interests))
    try:
        tree = category_tree()
        teams = category_seed.all_teams()
    except Exception:  # noqa: BLE001
        return {}
    counts: dict = {}
    labels: dict = {}
    for event in events:
        # Heard, not asked about: the card says "played".
        if event.kind not in ("play", "complete"):
            continue
        if now - event.at > HALF_LIFE or not (event.text or event.topic_id):
            continue
        text = " ".join(_WORD.findall((event.text or "").lower()))
        heard = text or event.topic_id
        subjects: dict = {}
        for full, node in teams.items():
            if f" {full} " in f" {text} ":
                # Followed already under a shorter name ("Eagles"), or as
                # its node: nothing to ask (§716).
                if (node in followed_tags
                        or any(f" {f} " in f" {full} " for f in following if f)):
                    subjects.clear()
                    subjects["\0followed"] = ""
                    break
                label = follow_label(node) if node else full.title()
                subjects[" ".join(_WORD.findall(label.lower()))] = label
        if not subjects:
            try:
                found = {t for t in set(event.tags) | set(tree.match(event.text or ""))
                         if _names_a_subject(t)}
                if found:
                    best = max(found, key=lambda t: (tree.depth_of(t), t))
                    if best not in followed_tags:
                        label = follow_label(best)
                        subjects[" ".join(_WORD.findall(label.lower()))] = label
            except Exception:  # noqa: BLE001
                continue
        for name, label in subjects.items():
            if not name or not label or name in following:
                continue
            counts.setdefault(name, set()).add(heard)
            labels[name] = label
    ranked = sorted(((len(v), k) for k, v in counts.items()
                     if len(v) >= FOLLOW_ASK_PLAYS), key=lambda r: (-r[0], r[1]))
    if not ranked:
        return {}
    plays, name = ranked[0]
    return {"topic": labels[name], "plays": plays}


def _without_told(own: list, raised: list, why_watched: dict,
                  exclude: set) -> list:
    """The composed tiles, less those of a subject with an event the page
    can still show (§706, §716)."""
    told = {INTEREST_TILE_PREFIX + "-".join(_WORD.findall(
                (why_watched.get(t.id) or "").lower()))
            for t in raised if t.id not in exclude}
    return [t for t in own if t.id not in told]


def follow_reasons(interests: Iterable[str]) -> dict:
    """What each chosen subject is called, by the phrase a tile says and by
    its own composed tile's id: the words after "Because you follow" on a
    card (§696)."""
    out: dict = {}
    for subject in chosen_subjects(interests):
        out[subject.name] = subject.label
        out[INTEREST_TILE_PREFIX + "-".join(subject.name.split())] = subject.label
    return out


def _team_label(key: str) -> str:
    """A team the tree does not hold, as it is said: the provider's or the
    seed's name ("Brighton & Hove Albion"), a power-conference school's
    display, else the key in capitals (§746)."""
    try:
        import followable_teams
        import power_conferences

        said = followable_teams.known().get(key)
        if said:
            return said[0]
        if power_conferences.conference_of(key):
            return power_conferences.display(key)
    except Exception:  # noqa: BLE001
        pass
    return key.title()


def _is_team(name: str) -> bool:
    """Whether a chosen subject is a team whose games the scoreboard holds:
    a major-league team, a power-conference school, or any team of
    `followable_teams` (§746)."""
    import category_seed
    import followable_teams
    import power_conferences

    return (name in category_seed.all_teams()
            or bool(power_conferences.conference_of(name))
            or followable_teams.key_of(name) in followable_teams.known())


def followed_teams(interests: Iterable[str]) -> tuple:
    """The chosen subjects that are teams, as the phrases a fixture says
    (§696): whose games the score strip shows. A major-league team, a
    power-conference school (12.1.26 packet: "search within them to add
    teams to their favorites"), and since §746 any club, WNBA team or
    school `followable_teams` knows."""
    import college_sports

    out: list = []
    for s in chosen_subjects(interests):
        if _is_team(s.name):
            name = s.name
        else:
            # A followed school's sport the scoreboard reads (§920): its
            # games are the school's side's ("Alabama football" -> Alabama).
            side = college_sports.scored_side(s.interest)
            name = " ".join(_WORD.findall(side.lower())) if side else ""
        if name and name not in out:
            out.append(name)
    return tuple(out)


#: What a followed league is called among the chosen subjects (§769, the
#: owner: "have the league as an option to follow. This would display all
#: the scores of that league"), by `_name_key`, and the sweep's league it
#: is. The team search follows a league by the first name listed.
LEAGUE_FOLLOWS = (
    ("nfl", ("nfl",)), ("nba", ("nba",)), ("mlb", ("mlb",)), ("nhl", ("nhl",)),
    ("wnba", ("wnba",)),
    ("ncaaf", ("college football", "ncaaf", "ncaa football", "cfb")),
    ("ncaab", ("college basketball", "men's college basketball", "ncaam",
               "ncaab", "ncaa basketball")),
    ("ncaaw", ("women's college basketball", "ncaaw")),
    ("epl", ("premier league", "english premier league", "epl")),
    ("laliga", ("la liga", "laliga")),
    ("bundesliga", ("bundesliga",)),
    ("ucl", ("champions league", "uefa champions league", "ucl")),
)


def followed_leagues(interests: Iterable[str]) -> tuple:
    """The sweep's leagues among the chosen subjects (§769): every game of
    one is the listener's own, as a followed team's is."""
    said = {_name_key(s.name) for s in chosen_subjects(interests)}
    return tuple(key for key, names in LEAGUE_FOLLOWS
                 if any(_name_key(n) in said for n in names))


def _league_game(key: str, home: str, away: str) -> bool:
    """Whether a game on a followed league's card is shown as theirs
    (§769): every game of a professional league; a college league's with a
    side in a major conference or in the week's Top 25 - a Saturday has
    more than a hundred others."""
    if key not in COLLEGE_LEAGUES:
        return True
    import power_conferences

    if power_conferences.has_power_side(home, away):
        return True
    try:
        import balldontlie_scores

        ranked = {_name_key(n) for _r, n in balldontlie_scores.top25(key)}
    except Exception:  # noqa: BLE001
        ranked = set()
    return _name_key(home) in ranked or _name_key(away) in ranked


def team_scores(interests: Iterable[str], now: Optional[float] = None,
                held: Optional[list] = None) -> list:
    """The followed teams' games the live pool is holding, as tiles with
    their score lines (§696, the owner: "see updates of all boston sports
    scores consistently"). Every held game, whatever the pool's variety cap
    or a rail took, and whether or not it was heard: a score strip reports,
    it does not recommend. Empty when no followed team has a game held -
    never a made-up line (`rule:live-facts`). Reads the pool in memory."""
    names = followed_teams(interests)
    if not names:
        return []
    now = time.time() if now is None else now
    watch = FamiliarWords().naming(names)
    try:
        if held is None:
            held = topics_from_stories(stories.pool().held(now), now=now)
    except Exception:  # noqa: BLE001 - a strip never takes the page away
        log.exception("could not read the pool for the score strip")
        return []
    return [t for t in held
            if getattr(t, "domain", "") == stories.SPORTS
            and names_followed(t, watch)
            and _card_is_followed(t, interests, names)]


def _card_is_followed(tile, interests: Iterable[str], names: tuple) -> bool:
    """Whether a held game's card has one of the listener's own teams on it
    (12.8.26, the owner: "following the los angeles lakers somehow adds the
    Mercyhurst lakers to my liked teams"). `names_followed` matches a team's
    short name too, so "Lakers" in "Mercyhurst Lakers vs Coppin State
    Eagles" read as the Los Angeles Lakers. A card's sides are the
    provider's whole names, so each is asked as `followed_games` asks one
    (`_side_followed`), or as the one major-league team it names
    (`category_seed.team_named`: "LA Clippers" is the Los Angeles Clippers,
    "Mercyhurst Lakers" is nobody). A tile with no card is not drawn on the
    strip at all (`score_cards`), so it is left as it was."""
    import category_seed
    import followable_teams as ft

    card = game_card(tile)
    sides = [s for s in (card.get("home"), card.get("away")) if s]
    if not sides:
        return True
    own = {ft.key_of(n) for n in names}
    schools = frozenset(ft.key_of(s.name) for s in chosen_subjects(interests)
                        if ft.key_of(s.name) not in own)
    league = _league_of(tile)
    for side in sides:
        if _side_followed(side, own, league, schools):
            return True
        # A soccer card whose tile names no league: a club by any name.
        if not league and any(ft.same_team(side, o) for o in own):
            return True
        major = category_seed.team_named(side)
        if major and ft.key_of(major) in own:
            return True
    return False


#: How old a live game's score may be and still be drawn on its card
#: (§720). The sweep reads a followed game every 15 minutes (§709); two
#: missed sweeps and the card says "Live" without a score rather than an
#: old one. Its time is always printed beside it.
SCORE_CARD_MAX_AGE = 1800.0


def game_card(tile) -> dict:
    """A sports tile's card, read only from what BALLDONTLIE sent: its
    `live_line` (written by `balldontlie_scores.live_line` alone, the one
    writer of a sports line) for the state, scores, clock and start time,
    and its sweep's "Home vs Away" (`subject`) for the sides - never the
    composer's title, which may say the game another way. {} for a tile
    with no line of BALLDONTLIE's (12.1.26 packet)."""
    import balldontlie_scores

    # Only BALLDONTLIE writes a game's line; a market's ("Up 2.1% today")
    # is never read as one (`score_card` refuses what it did not write).
    line = getattr(tile, "live_line", "") or ""
    if not line:
        return {}
    sides = getattr(tile, "subject", "") or ""
    if " vs " not in sides:
        sides = getattr(tile, "title", "") or ""
    return balldontlie_scores.score_card(line, sides)


def college_game(line: str, words: Iterable[str]) -> str:
    """The college league of a tile that is a game: its `line` is one
    BALLDONTLIE wrote, as held or as shown ("Starts 8:15 PM",
    `_shown_line`), and its tags or category (`words`) say a college
    league. "" for anything else - a pro game, a college story that is no
    game."""
    import balldontlie_scores

    if not line or not (line.startswith("Starts ") or balldontlie_scores.score_card(line)):
        return ""
    league = _league_said(words)
    return league if league in COLLEGE_LEAGUES else ""


def college_logos(tile) -> list:
    """A college game tile's two logos (§1026), away first, from the two
    sides BALLDONTLIE names: both approved or none
    (`episode_logos.for_episode`). A held basketball game does not say men's
    or women's, and a school's mark is the same in both, so the women's file
    stands in where the men's is not approved."""
    import episode_logos

    league = college_game(tile.live_line, (*tile.tags, tile.category))
    card = game_card(tile)
    if not league or not card.get("home") or not card.get("away"):
        return []
    for lg in (league, "ncaaw") if league == "ncaab" else (league,):
        found = episode_logos.for_episode("", game={
            "league": lg, "home": card["home"], "away": card["away"]})
        if found:
            return found
    return []


def score_cards(games: list, now: Optional[float] = None) -> list:
    """`team_scores`' tiles as the strip draws them (§720): each tile's
    dict with a `card` read back off its `live_line`
    (`balldontlie_scores.score_card`); the tile's own `live_as_of` says when
    the score was read. A live score older
    than `SCORE_CARD_MAX_AGE` is withheld, never shown as current. A tile
    with no card of BALLDONTLIE's (`game_card`) is left out."""
    now = time.time() if now is None else now
    out = []
    for t in games:
        d = t.as_dict()
        card = game_card(t)
        # **Every sports card is BALLDONTLIE's** (12.1.26, the owner: "All
        # information on the sports tiles should be from data received from
        # balldontlie (scores, gametimes, finals)"). A held story about a
        # team with no line of BALLDONTLIE's - a news story naming the Eagles
        # - is not a card, and is not drawn as one.
        if not card:
            continue
        if card and card["state"] == "live":
            age = now - float(getattr(t, "live_as_of", 0.0) or 0.0)
            if age > SCORE_CARD_MAX_AGE:
                card.update(home_score=None, away_score=None, detail="", clock="")
        # Before kickoff only, Polymarket's prices (§747): a forecast beside
        # the game, never once it has started (`rule:forecast-beside`).
        if card["state"] == "scheduled" and card.get("home") and card.get("away"):
            import game_odds

            odds = game_odds.for_game(card["home"], card["away"], now)
            if odds:
                card["odds"] = odds
        d["card"] = card
        # The card's top right (12.1.26 packet: "always have the league in
        # the top right").
        d["league"] = league_label(_league_of(t))
        out.append(d)
    return out


#: The id a followed team's game card carries when no story about the game
#: is held (§739): `app._served_tile_query` answers it from the listener's
#: own followed games, so a made-up id buys nothing - as `QUOTE_TILE_PREFIX`.
GAME_TILE_PREFIX = "game-"
#: How long after its start a followed team's finished game stays on its
#: card (§739): last night's final is still news the next morning.
FOLLOWED_FINAL_HOURS = 18.0


def game_query(card: dict, league: str = "") -> str:
    """What a tap on a followed team's game card asks when no story is held
    (§739). Names the two sides and the league; never a score or a time -
    the episode researches those (`rule:live-facts`).

    **Worded by where the game is** (§859, the owner 12.10: "if the game
    still hasn't started the preview episode should be cached as soon as
    one person listens to it. During the game, it should be cached for 15
    minutes, then the follow up episode after the game should be cached as
    soon as the first person generates it"): a game to come asks for a
    preview, a finished one how it ended, one under way (or a card with no
    state) the game itself. The words are the key (`pipeline.key_for`), so
    the preview, the game and the result are three episodes, each shared
    by everyone who taps that game in that phase; how long each stays
    current is the scoreboard's (`cache.game_ttl`), never these words."""
    card = card or {}
    away, home = card.get("away") or "", card.get("home") or ""
    game = (f"the {league + ' ' if league else ''}game between the {away} "
            f"and the {home}").replace("  ", " ")
    state = card.get("state") or ""
    if state == "scheduled":
        return f"a preview of {game}"
    if state == "final":
        return f"how {game} ended"
    return game


def game_queries(card: dict, league: str = "") -> tuple:
    """Every question `game_query` may word this game as, one per phase: a
    card drawn before kick-off and tapped after it still names the game
    (`app._spend_surface`)."""
    return tuple(game_query(dict(card or {}, state=state), league)
                 for state in ("scheduled", "live", "final"))


def _side_followed(label: str, own: set, league: str = "",
                   schools: frozenset = frozenset(),
                   ids: frozenset = frozenset()) -> bool:
    """Whether a fixture's side is one of the listener's teams (§739): its
    whole name, as `followed_teams` keeps it; a club by any of its names
    (`followable_teams.same_team`); a college side whose school they chose
    by name ("Gonzaga", §746).

    `ids` (§1032), the `team_id`s they follow, decides first: somebody who
    follows Alabama football is not shown Alabama's basketball."""
    import followable_teams as ft

    if not label:
        return False
    if ids:
        import team_follows

        said = team_follows.side(label, league, ids)
        if said is not None:
            return said
    if ft.key_of(label) in own or _name_key(label) in own:
        return True
    if league in ft.SOCCER and any(ft.same_team(label, o, league) for o in own):
        return True
    # A school by any of its names (§901): the scoreboard's "San Diego St
    # Aztecs" is the "San Diego State Aztecs" the picker followed.
    if league in ft.COLLEGE and any(ft.same_team(label, o, league) for o in own):
        return True
    return bool(schools) and league in ft.COLLEGE and ft._school_of(label) in schools  # noqa: SLF001


def followed_games(interests: Iterable[str], now: Optional[float] = None,
                   held: Optional[list] = None,
                   every_game_in: Iterable[str] = (),
                   week: bool = False) -> list:
    """**Every game of a followed team on the scoreboard**, as cards (§739,
    the owner 12.2: "The Lakers (a team I follow) are playing today and
    it's not being displayed").

    `team_scores` read only the live story pool, which holds the sweep's
    24 strongest signals - on a December night a hundred college games
    take those places alphabetically, so a followed team's game was on the
    card and not in the pool, and nobody's own game reached their rail.
    Here the pool's tiles come first (they play their story), then the
    sweep's day cards (`balldontlie_scores.CARDS`, every league it reads,
    whatever `major_game` says: a team they starred is theirs): any game of
    theirs under way, finished in the last `FOLLOWED_FINAL_HOURS`, or
    starting in the next `LATER_HOURS`. A live score older than
    `SCORE_CARD_MAX_AGE` is withheld as `score_cards` withholds one. A card
    with no story held carries a `GAME_TILE_PREFIX` id whose tap asks
    `game_query`. Memory only: no network, no model.

    `week` (§853) looks `WEEK_HOURS` ahead in the `every_game_in` leagues
    instead of `LATER_HOURS`, reading the sweep's week to come
    (`balldontlie_scores.WEEK`) after its day cards. A game to come carries
    `card["starts_at"]` (epoch seconds), so a client can say its day."""
    import followable_teams as ft
    import team_follows

    now = time.time() if now is None else now
    own = {ft.key_of(n) for n in followed_teams(interests)}
    # A school chosen by its name alone, before the provider's catalogue has
    # said what its teams are called (§746): "Gonzaga".
    schools = frozenset(ft.key_of(s.name) for s in chosen_subjects(interests)
                        if ft.key_of(s.name) not in own)
    ids = team_follows.ids(interests)
    # A followed league (§769): every game on its card is theirs. College
    # leagues by their major games only (`_league_game`).
    leagues = frozenset(followed_leagues(interests))
    # Explore's sport filter (§839): every game on these leagues' cards,
    # whatever `_league_game` says - the listener asked for the league.
    every = frozenset(every_game_in or ())
    if not own and not schools and not leagues and not every:
        return []
    held_cards = score_cards(team_scores(interests, now, held), now)
    try:
        import balldontlie_scores
        import live_facts
    except Exception:  # noqa: BLE001 - a strip never takes the page away
        return held_cards
    found = []
    seen: set = set()
    # The day cards first: a game on both is drawn from the fresher read.
    stores = list(balldontlie_scores.CARDS.items())
    if week:
        stores += [(k, d) for k, d in list(balldontlie_scores.WEEK.items())
                   if k in every]
    for key, days in stores:
        league = balldontlie_scores.LEAGUES.get(key)
        if league is None:
            continue
        ahead = WEEK_HOURS if week and key in every else LATER_HOURS
        catalogue = (balldontlie_scores.TEAMS.get(key) or (0.0, {}))[1]
        for _day, (read_at, rows) in sorted((days or {}).items()):
            for row in rows or ():
                # One card a game, by the provider's id - never by matchup:
                # last night's Lakers-Suns final is not tonight's game.
                gid = row.get("id")
                if gid is not None:
                    if (key, gid) in seen:
                        continue
                    seen.add((key, gid))
                try:
                    home_t, away_t = balldontlie_scores.sides(row, catalogue)
                    home = balldontlie_scores.team_said(home_t)
                    away = balldontlie_scores.team_said(away_t)
                    if not (key in every
                            or _side_followed(home, own, key, schools, ids)
                            or _side_followed(away, own, key, schools, ids)
                            or (key in leagues
                                and _league_game(key, home, away))):
                        continue
                    status, line = balldontlie_scores.live_line(league, row, catalogue)
                except Exception:  # noqa: BLE001 - one odd row costs one card
                    log.exception("could not read a followed game off the card")
                    continue
                if status == live_facts.UNKNOWN or not line:
                    continue
                start = balldontlie_scores.start_of(row)
                at = start.timestamp() if start else None
                read_at = float(read_at or 0.0)
                if status == live_facts.FINAL and (
                        at is None or at < now - FOLLOWED_FINAL_HOURS * 3600):
                    continue
                if status == live_facts.SCHEDULED and (
                        at is None or at > now + ahead * 3600
                        # Read before it started, and not since: whether
                        # it is on is unknown, so it is not "to come".
                        or (read_at < at < now - SCORE_CARD_MAX_AGE)):
                    continue
                card = balldontlie_scores.score_card(line, f"{home} vs {away}")
                if not card:
                    continue
                # Which teams they are, for whoever reads the card (§1032).
                card.update(home_id=team_follows.side_id(home, key),
                            away_id=team_follows.side_id(away, key))
                if card["state"] == "live" and now - read_at > SCORE_CARD_MAX_AGE:
                    card.update(home_score=None, away_score=None, detail="", clock="")
                if card["state"] == "scheduled" and at is not None:
                    card["starts_at"] = int(at)
                label = league_label(key) or league.label
                order = {"live": 0, "final": 1}.get(card["state"], 2)
                found.append((order, at or now, {
                    "id": f"{GAME_TILE_PREFIX}{key}-{gid}" if gid is not None else "",
                    "title": f"{home} vs {away}", "live_line": _shown_line(line, now, at),
                    "live_as_of": round(read_at, 1),
                    "query": game_query(card, label),
                    "tags": ["sports"], "domain": stories.SPORTS,
                    "card": card, "league": label}))
    # A held story about one of these games plays in its place: the same
    # matchup in the same state, else the only game of that matchup on the
    # card. The fresher of the two reads draws the score.
    rest = []
    for h in held_cards:
        game = _game_key(h.get("card") or {})
        same = [i for i, row in enumerate(found)
                if _game_key(row[2]["card"]) == game and not row[2].get("held")]
        alike = [i for i in same if found[i][2]["card"].get("state")
                 == (h.get("card") or {}).get("state")]
        pick = alike[0] if alike else (same[0] if len(same) == 1 else None)
        if pick is None:
            rest.append(h)
            continue
        order, at, d = found[pick]
        merged = dict(h, held=True)
        if float(d.get("live_as_of") or 0.0) > float(h.get("live_as_of") or 0.0):
            merged.update(card=d["card"], live_line=d["live_line"],
                          live_as_of=d["live_as_of"])
        if not merged.get("league"):
            merged["league"] = d["league"]
        if d["card"].get("starts_at") and "starts_at" not in (merged.get("card") or {}):
            merged["card"] = dict(merged.get("card") or {}, starts_at=d["card"]["starts_at"])
        found[pick] = (order, at, merged)
    found.sort(key=lambda row: (row[0], row[1]))
    out = [d for _o, _a, d in found] + rest
    for d in out:
        d.pop("held", None)
    return out


def with_logos(games: list) -> list:
    """Each game card with its teams' logos (§816, `team_logos.dress`):
    an address where a logo is kept, "" where the card keeps its initials.
    Never waits: a team with no logo yet is looked up in the background."""
    try:
        import team_logos

        return team_logos.dress(games, LEAGUE_KEYS)
    except Exception:  # noqa: BLE001 - a card without logos is the old card
        log.exception("could not dress the cards with logos")
        return games


#: The id a followed company's price card carries when no story about it is
#: held (§720); `app._served_tile_query` answers it from the listener's own
#: chosen subjects, so a made-up id buys nothing.
QUOTE_TILE_PREFIX = "quote-"


def quote_query(label: str) -> str:
    """What a tap on a company's price card asks when no story is held."""
    return f"what is moving {label} stock today"


def market_query(label: str) -> str:
    """What a tap on any price card on Explore's Markets rail asks when no
    story is held (12.9.26 packet, §833): a company's is `quote_query`; an
    index or a fund ("the S&P 500") is asked about without "stock"."""
    label = (label or "").strip()
    if label.lower().startswith("the "):
        return f"what is moving {label} today"
    return quote_query(label)


def sweep_quote_query(symbol: str) -> str:
    """The question a `QUOTE_TILE_PREFIX` card off the markets sweep asks,
    for anybody (12.9.26 packet, §833: every card on the rails can make an
    episode): "" unless the sweep holds a price for that symbol, so a
    made-up id still buys nothing. Memory only."""
    try:
        import live_sources
        import story_sources

        if not symbol or symbol not in (live_sources.QUOTES or {}):
            return ""
        names = dict(story_sources.WATCHLIST)
        try:
            import watch

            names.update(watch.listings())
        except Exception:  # noqa: BLE001
            pass
        return market_query(names.get(symbol, symbol))
    except Exception:  # noqa: BLE001 - unknown is "", never a raise
        log.exception("could not read the sweep for %r", symbol)
        return ""


def sweep_game(topic_id: str) -> Optional[dict]:
    """The game a `GAME_TILE_PREFIX` id names, as the scoreboard holds it
    now: `{"card": {home, away, state, starts_at}, "league": label}`, the
    state "scheduled", "live" or "final" (`score_card`'s words). Found by
    league and the provider's game id on the sweep's day cards, then its
    week (§853); the freshest read of the game wins. None for an id it
    does not hold, so a made-up one buys nothing. Memory only: no network,
    no model."""
    if not topic_id.startswith(GAME_TILE_PREFIX):
        return None
    key, _, gid = topic_id[len(GAME_TILE_PREFIX):].partition("-")
    if not key or not gid:
        return None
    try:
        import balldontlie_scores
        import live_facts

        league = balldontlie_scores.LEAGUES.get(key)
        best = None
        for store in (balldontlie_scores.CARDS, balldontlie_scores.WEEK):
            for _day, (read_at, rows) in sorted((store.get(key) or {}).items()):
                for row in rows or ():
                    if str(row.get("id")) != gid:
                        continue
                    if best is None or float(read_at or 0.0) > best[0]:
                        best = (float(read_at or 0.0), row)
        if best is None:
            return None
        row = best[1]
        # Soccer rows name their sides by id only: the league's catalogue,
        # as `followed_games` reads them, so both word the game alike.
        catalogue = (balldontlie_scores.TEAMS.get(key) or (0.0, {}))[1]
        home_t, away_t = balldontlie_scores.sides(row, catalogue)
        card = {"home": balldontlie_scores.team_said(home_t),
                "away": balldontlie_scores.team_said(away_t), "state": ""}
        if league is not None:
            status, _line = balldontlie_scores.live_line(league, row, catalogue)
            card["state"] = {live_facts.SCHEDULED: "scheduled",
                             live_facts.IN_PROGRESS: "live",
                             live_facts.FINAL: "final"}.get(status, "")
            # The card's own line ("Final · Bills 40–37 Packers"), so a
            # finished game's tap has the sweep's final when its own lookup
            # cannot say (§903).
            card["line"] = _line or ""
            card["read_at"] = best[0]
        start = balldontlie_scores.start_of(row)
        if start is not None:
            card["starts_at"] = int(start.timestamp())
        return {"card": card, "league": league_label(key)}
    except Exception:  # noqa: BLE001 - unknown is None, never a raise
        log.exception("could not read the scoreboard for %r", topic_id)
    return None


def sweep_game_query(topic_id: str) -> str:
    """The question a `GAME_TILE_PREFIX` card off the scoreboard's day
    cards asks, for anybody - not only a followed team's (12.9.26 packet,
    §833, the owner: "some of the sports buttons don't generate an episode
    so make sure they all can"), worded by the game's phase now (§859).
    "" for an id the scoreboard does not hold (`sweep_game`)."""
    game = sweep_game(topic_id)
    return game_query(game["card"], game["league"]) if game else ""


def followed_quotes(interests: Iterable[str], now: Optional[float] = None,
                    held: Optional[list] = None) -> list:
    """The followed companies' prices, for the strip beside the scores
    (§720, the owner 11.29: "Along with scores can we display stocks that
    they choose to follow? And then if they click on the score of stock,
    then it goes into an episode about it").

    A company is here when the watcher has resolved its ticker
    (`watch.symbol_for`, §714) and the markets sweep has priced it
    (`live_sources.swept_quote`) recently enough to stand
    (`live_sources.usable_sweep`) - never a price from memory, and none at
    all rather than an old one (`rule:live-facts`). A tap plays the held
    market story about the company when there is one (the tile the rail
    would show), else `quote_query`. Reads memory and the watcher's store;
    never the network."""
    now = time.time() if now is None else now
    try:
        import live_sources
        import watch
    except Exception:  # noqa: BLE001
        return []
    stories_held = held
    out = []
    for subject in chosen_subjects(interests):
        try:
            symbol = watch.symbol_for(subject.name)
        except Exception:  # noqa: BLE001 - a strip never takes the page away
            symbol = ""
        if not symbol:
            continue
        # At all times (12.1.26): a closed market's last price stays, said
        # as a close with its day (`shown_quote`).
        quote = live_sources.shown_quote(live_sources.swept_quote(symbol), now)
        if not quote:
            continue
        data = quote.get("data") or {}
        price, change = data.get("c"), data.get("dp")
        if price in (None, 0) or change is None:
            continue
        tile = None
        if stories_held is None:
            try:
                stories_held = topics_from_stories(stories.pool().held(now), now=now)
            except Exception:  # noqa: BLE001
                stories_held = []
        watch_words = FamiliarWords().naming((subject.name,))
        for t in stories_held:
            if getattr(t, "domain", "") == stories.MARKETS and names_followed(t, watch_words):
                tile = t
                break
        out.append({
            "id": tile.id if tile else QUOTE_TILE_PREFIX + symbol,
            "symbol": symbol, "name": subject.label,
            "price": round(float(price), 2), "change": round(float(change), 2),
            "open": bool(quote.get("is_open")),
            "as_of": round(float(quote.get("at") or 0.0), 1),
            # The trade time of a price past the sweep's window: the card
            # says the day it closed on ("Fri close").
            "closed_at": (round(float(data.get("t") or 0.0), 1)
                          if quote.get("stale") else 0.0),
            "title": tile.title if tile else f"{subject.label} stock today",
            "query": tile.query if tile else quote_query(subject.label),
            "tags": list(tile.tags) if tile else ["money", "markets"],
        })
    return out


#: How many popular cards follow the listener's own on each of Explore's
#: live rails (§726): a starting number, the deck's, not a measured one.
POPULAR_PER_RAIL = 6
#: How many prices Explore's Markets rail holds (12.01 packet: "there
#: should be 20 ticker numbers that can be slid from left to right").
MARKETS_RAIL_SIZE = 20


def _name_key(name: str) -> str:
    """A team's or subject's words, lower-cased - what `ChosenSubject.name`
    is, and what `category_seed.all_teams()` lists."""
    return " ".join(_WORD.findall(str(name or "").lower()))


def _followable_teams(card: dict, teams: set) -> list:
    """The sides of a game a listener can follow from its card (§726): only
    a team the tree seeds (`category_seed.all_teams`), because only a
    followed team of those is what `followed_teams` puts in the listener's
    own group - a + that moved nothing would be a control with nothing
    behind it (`rule:no-dead-controls`)."""
    import power_conferences

    import followable_teams

    out = []
    known = followable_teams.known()
    for side in ("away", "home"):
        label = str(card.get(side) or "").strip()
        # And any club, WNBA team or college side the provider names
        # (§746): followed from here, its games are the listener's own.
        if label and (_name_key(label) in teams
                      or power_conferences.conference_of(label)
                      or followable_teams.key_of(label) in known):
            out.append(label)
    return out


#: The most tile ids one `live_now` read answers for.
LIVE_NOW_IDS = 60


def live_now(interests: Iterable[str], ids: Iterable[str] = (),
             now: Optional[float] = None) -> dict:
    """What a page already drawn needs to keep its scores and prices current
    (§747, the owner: "I want the scores, data, and stocks to be updating
    automatically every time it gets more up-to-date information").

    `{"teams", "quotes", "lines"}`: the DailyFAM strip's cards exactly as
    `build_feed` draws them, and for each of `ids` that the held pool has a
    game line for, `{id, live_line, live_status, live_as_of}`. Reads memory only,
    the same held pool and quotes the page was built from, so polling it asks
    no outside service and no model (`rule:sweep-on-demand`): an answer is as
    new as the last sweep, and a page asking every minute sees a sweep's new
    score within a minute of it."""
    now = time.time() if now is None else now
    interests = list(interests)
    want = {str(i) for i in list(ids)[:LIVE_NOW_IDS] if i}
    try:
        held_all = topics_from_stories(stories.pool().held(now), now=now)
    except Exception:  # noqa: BLE001 - an old score is better than an error
        log.exception("could not read the held pool for live_now")
        held_all = []
    # A list, never a map keyed by id: an app decoding snake_case keys
    # would rewrite the ids themselves.
    lines = []
    for t in held_all:
        if t.id in want and getattr(t, "live_line", ""):
            lines.append({"id": t.id, "live_line": _shown_line(t.live_line, now, t.starts_at or None),
                          "live_status": getattr(t, "live_status", "") or "",
                          "live_as_of": round(float(getattr(t, "live_as_of", 0.0) or 0.0), 1)})
    # The strip exactly as `build_feed` draws it (12.8.26): every followed
    # game on the scoreboard, not only the held pool's - the minute's
    # refresh used to redraw the strip from the pool alone, so a game the
    # page had drawn from the sweep's cards was gone a minute later.
    return {"teams": with_logos(followed_games(interests, now, held_all)),
            "quotes": followed_quotes(interests, now, held_all),
            "lines": lines}


def score_rails(interests: Iterable[str], now: Optional[float] = None,
                team_followers: Optional[dict] = None,
                held: Optional[list] = None, quotes: Optional[dict] = None,
                leagues: Iterable[str] = ()) -> dict:
    """Explore's two live rails (§726, the owner 12.1: "build B, but take
    away the big yellow plus in the top right"; "sports on a rail above
    markets"): `{"sports": [...], "markets": [...]}`, each the listener's
    own first, then what is popular.

    **Sports.** Their followed teams' held games (`team_scores`, as the
    DailyFAM strip draws them), live first, then finals, then games to come.
    Then up to `POPULAR_PER_RAIL` other games **under way** in the held
    pool, the ones whose teams most FAM listeners follow first
    (`team_followers`, `{team name: listeners}`), never one of theirs, never
    one whose score is too old to show (`SCORE_CARD_MAX_AGE`).

    **A sport or league picked** (`leagues`, keys of `SPORT_FILTER_LEAGUES`,
    §839; §853, the owner 12.10: "it should show every teams next game
    within the week(only one per team, unless 1 team hasn't played yet and
    the other has) in chronological order, with the users favorited teams
    showing first even if they are playing later"): the rail is each
    team's next game in those leagues (`next_games`) - under way, or
    starting in the next `WEEK_HOURS` - soonest first, their own teams'
    games before the rest, with no popularity gate and no cap. No finals:
    a finished game is nobody's next. Nothing else.

    **Markets.** Their followed companies' prices (`followed_quotes`), the
    biggest move first. Then up to `POPULAR_PER_RAIL` of the prices the
    markets sweep holds that moved at least `stories_market_move_percent`
    - the bar a move needs to be a story at all - biggest first, never one
    of theirs, never a price `usable_sweep` will not stand behind.

    Each card says whether it is `popular`, `why` ("Popular", "Big mover"),
    and `follow`: the names a + may follow, empty where following would
    move nothing. Reads memory only: the held pool and the sweep's quotes.
    Never the network, never a model (`rule:sweep-on-demand`: nothing a
    listener does asks an outside service)."""
    import category_seed

    now = time.time() if now is None else now
    try:
        if held is None:
            held = topics_from_stories(stories.pool().held(now), now=now)
    except Exception:  # noqa: BLE001 - a rail never takes the page away
        log.exception("could not read the pool for Explore's live rails")
        held = []
    try:
        teams = set(category_seed.all_teams())
    except Exception:  # noqa: BLE001
        teams = set()
    counts = {_name_key(k): int(v) for k, v in (team_followers or {}).items()}

    import followable_teams as ft

    own_teams = {ft.key_of(n) for n in followed_teams(interests)}
    only = frozenset(k for k in (leagues or ()) if k in SPORT_FILTER_LEAGUES)
    if only:
        sports = [dict(d, popular=True, why="")
                  for d in next_games(
                      [d for d in followed_games(interests, now, held,
                                                 every_game_in=only, week=True)
                       if LEAGUE_KEYS.get(d.get("league") or "", "") in only], now)]
        return _rails_out(sports, teams, own_teams, interests, now, held, quotes)
    # Sports: theirs.
    order = {"live": 0, "final": 1, "scheduled": 2}
    # Every game of theirs the scoreboard holds, whatever the pool took
    # and in any league (§739) - before any cap, so nothing popular can
    # take a followed team's place.
    mine = followed_games(interests, now, held)
    mine.sort(key=lambda d: order.get((d.get("card") or {}).get("state"), 3))
    sports = [dict(d, popular=False, why="", follow=[]) for d in mine]
    taken = {d.get("id") for d in sports}
    # Sports: popular, under way only (§726: "only what's live").
    popular = []
    for d in score_cards([t for t in held
                          if getattr(t, "domain", "") == stories.SPORTS
                          and t.id not in taken], now):
        card = d.get("card") or {}
        if card.get("state") != "live" or card.get("home_score") is None:
            continue
        # Major leagues and power-conference college games only (12.1.26
        # packet); a followed team's game is already among theirs above.
        if not major_game(card, LEAGUE_KEYS.get(d.get("league") or "", "")):
            continue
        crowd = (counts.get(_name_key(card.get("home")), 0)
                 + counts.get(_name_key(card.get("away")), 0))
        popular.append((crowd, d))
    popular.sort(key=lambda row: (-row[0], row[1].get("title") or ""))
    for crowd, d in popular[:POPULAR_PER_RAIL]:
        sports.append(dict(d, popular=True, why="Popular",
                           follow=_followable_teams(d["card"], teams)))
    # Sports: later today (12.01 packet, the owner: "even if there are no
    # live games, it should display games in major sports that are
    # happening later in the day"). The held pool's games to come first -
    # they play their story - then the sweep's own cards for the day.
    shown = {_game_key(d.get("card") or {}) for d in sports}
    # Sports: how today's games ended (§803, the owner 12.7: "Display
    # final scores too. Not just upcoming games") - **at the back**, after
    # the games to come (§859, the owner 12.10: "the final score should
    # only show at the front of the list if the team is one of the users
    # favorites teams, if not it should slide to the back of the games
    # list"). Read first so a game is never drawn twice.
    finals = _later_today(held, now, shown, teams, counts, final=True)
    sports.extend(_later_today(held, now, shown, teams, counts))
    sports.extend(finals)
    return _rails_out(_finals_last(sports, interests, own_teams),
                      teams, own_teams, interests, now, held, quotes)


def _finals_last(sports: list, interests: Iterable[str], own_teams: set) -> list:
    """The rail with every final none of whose sides is a team the
    listener follows moved to its end, in the order they came (§859).
    "Their team" is a team they starred or a school they chose: a game
    that is theirs only through a followed league (§769) is not, so its
    final goes to the back like anybody's. Their own teams' finals keep
    their place up front, after what is live."""
    import followable_teams as ft
    import team_follows

    schools = frozenset(ft.key_of(s.name) for s in chosen_subjects(interests)
                        if ft.key_of(s.name) not in own_teams)

    ids = team_follows.ids(interests)

    def theirs(d: dict) -> bool:
        card = d.get("card") or {}
        league = LEAGUE_KEYS.get(d.get("league") or "", "")
        return any(_side_followed(str(card.get(s) or "").strip(), own_teams,
                                  league, schools, ids) for s in ("home", "away"))

    late = [d for d in sports
            if (d.get("card") or {}).get("state") == "final" and not theirs(d)]
    if not late:
        return sports
    gone = {id(d) for d in late}
    return [d for d in sports if id(d) not in gone] + late


#: How far ahead a picked league's rail looks (§853): the week.
WEEK_HOURS = 7 * 24.0


def next_games(games: list, now: float) -> list:
    """**Each team's next game, soonest first** (§853): of `games` (cards
    as `followed_games` makes them), the ones under way or to come, in the
    order they start, keeping a game only while it is the first listed for
    at least one of its sides. So a team is on the rail once - unless its
    later game is the next one of a team not yet listed, which is that
    team's card. A finished game is nobody's next and is left out; a card
    that names no sides is kept, as nothing says it repeats."""
    def start(d):
        card = d.get("card") or {}
        at = card.get("starts_at") or _start_at(card.get("starts_utc"), now)
        if card.get("state") == "live":
            return (0, float(at or 0.0))
        return (1, float(at) if at else float("inf"))

    coming = [d for d in games
              if (d.get("card") or {}).get("state") in ("live", "scheduled")]
    coming.sort(key=start)
    listed: set = set()
    out = []
    for d in coming:
        card = d.get("card") or {}
        league = d.get("league") or ""
        sides = {(league, _name_key(card.get(s))) for s in ("home", "away")
                 if card.get(s)}
        if sides and sides <= listed:
            continue
        listed |= sides
        out.append(d)
    return out


def _rails_out(sports: list, teams: set, own_teams: set, interests: Iterable[str],
               now: float, held: list, quotes: Optional[dict]) -> dict:
    """`score_rails`' second half: each game's stars, then the Markets rail."""
    import team_follows

    ids = team_follows.ids(interests)
    for d in sports:
        names = _followable_teams(d.get("card") or {}, teams)
        d["follow"] = names
        league_key = LEAGUE_KEYS.get(d.get("league") or "", "")
        # Both sides, not only the ones a + is offered on: a club the
        # provider names short ("Tottenham") is still the one they follow.
        card = d.get("card") or {}
        sides = [str(card.get(s) or "").strip() for s in ("away", "home")]
        d["following"] = [n for n in sides
                          if _side_followed(n, own_teams, league_key, ids=ids)]

    # Markets: theirs, the biggest move first.
    own = followed_quotes(interests, now, held)
    own.sort(key=lambda q: -abs(float(q.get("change") or 0.0)))
    markets = [dict(q, popular=False, why="", follow=[q.get("name") or ""],
                    following=[q.get("name") or ""]) for q in own]
    have = {q.get("symbol") for q in markets}
    # Already chosen, though its price has no card yet (the watcher has not
    # resolved its ticker): a mover, never a + to follow it twice.
    chosen = {s.name for s in chosen_subjects(interests)}
    # Markets: the sweep's big movers.
    try:
        import live_sources
        import story_sources
        from config import settings

        held_quotes = live_sources.QUOTES if quotes is None else quotes
        names = dict(story_sources.WATCHLIST)
        try:
            import watch

            names.update(watch.listings())
        except Exception:  # noqa: BLE001
            pass
        bar = float(settings.stories_market_move_percent)
        movers = []
        for symbol, quote in list((held_quotes or {}).items()):
            if symbol in have or not live_sources.usable_sweep(quote, now):
                continue
            data = quote.get("data") or {}
            price, change = data.get("c"), data.get("dp")
            if price in (None, 0) or change is None or abs(float(change)) < bar:
                continue
            movers.append((symbol, float(price), float(change), quote))
        movers.sort(key=lambda row: (-abs(row[2]), row[0]))
        # Then the rest of what the sweep priced, so the rail holds
        # `MARKETS_RAIL_SIZE` whatever moved (12.01 packet: "there should
        # be 20 ticker numbers"): the same one request's prices, the
        # biggest move first, said as the watchlist rather than a mover.
        big = movers[:POPULAR_PER_RAIL]
        rest = [row for row in movers[POPULAR_PER_RAIL:]]
        for symbol, quote in list((held_quotes or {}).items()):
            if symbol in have or any(symbol == row[0] for row in movers) \
                    or not live_sources.usable_sweep(quote, now):
                continue
            data = quote.get("data") or {}
            price, change = data.get("c"), data.get("dp")
            if price in (None, 0) or change is None:
                continue
            rest.append((symbol, float(price), float(change), quote))
        rest.sort(key=lambda row: (-abs(row[2]), row[0]))
        room = max(0, MARKETS_RAIL_SIZE - len(markets) - len(big))
        market_tiles = [t for t in held if getattr(t, "domain", "") == stories.MARKETS]
        for n, (symbol, price, change, quote) in enumerate(big + rest[:room]):
            label = names.get(symbol, symbol)
            # A company, not an index or a fund ("the S&P 500"), can be
            # followed; and a tap plays only a held story about it - a
            # company nobody follows has no question of its own to ask.
            company = not label.lower().startswith("the ")
            mine = _name_key(label) in chosen
            words = FamiliarWords().naming((_name_key(label),)) if company else None
            tile = next((t for t in market_tiles
                         if words is not None and names_followed(t, words)), None)
            markets.append({
                # No story held: it asks what is moving the price (12.9.26
                # packet, §833: every card can make an episode).
                "id": tile.id if tile else QUOTE_TILE_PREFIX + symbol,
                "symbol": symbol, "name": label,
                "price": round(price, 2), "change": round(change, 2),
                "open": bool(quote.get("is_open")),
                "as_of": round(float(quote.get("at") or 0.0), 1),
                "title": tile.title if tile else f"{label} stock today",
                "query": tile.query if tile else market_query(label),
                "tags": list(tile.tags) if tile else ["money", "markets"],
                "popular": True,
                "why": "Big mover" if n < len(big) else "Watchlist",
                "follow": [label] if company else [],
                "following": [label] if company and mine else [],
            })
    except Exception:  # noqa: BLE001 - a rail never takes the page away
        log.exception("could not read the sweep's prices for Explore")
    # **What they follow comes first, always** (12.1.26 packet: "I want all
    # the stocks I follow to appear first in the rail"). A company followed
    # from a popular card, or whose ticker the watcher has not resolved yet,
    # is a sweep card carrying `following`: it moves up beside their own.
    # A stable sort, so each group keeps its order.
    markets.sort(key=lambda q: 0 if q.get("following") else 1)
    sports.sort(key=lambda d: 0 if (not d.get("popular") or d.get("following")) else 1)
    return {"sports": with_logos(sports),
            "markets": markets[:max(MARKETS_RAIL_SIZE, len(own))]}


#: The leagues Explore's Sports rail offers to anybody (12.01 packet:
#: "NFL, NBA, NHL, CFB, NCAAB, MLB"; 12.1.26 packet: "the four major US
#: sport leagues (NHL, MLB, NBA, NFL), major soccer leagues (EPL, La Liga,
#: Champions league), and major College sports leagues for football and
#: basketball (SEC, Big 10, Big 12, ACC) unless it is a team someone has
#: deliberately favorited"), in the order their games to come take turns,
#: with the short name the card's top right says.
LATER_LEAGUES = (("nfl", "NFL"), ("nba", "NBA"), ("nhl", "NHL"),
                 ("ncaaf", "CFB"), ("ncaab", "NCAAB"), ("mlb", "MLB"),
                 ("epl", "EPL"), ("laliga", "La Liga"), ("ucl", "UCL"))
#: The college leagues, whose games are offered only with a side in the
#: SEC, Big Ten, Big 12 or ACC (`power_conferences`).
COLLEGE_LEAGUES = frozenset({"ncaaf", "ncaab", "ncaaw"})
LEAGUE_LABELS = dict(LATER_LEAGUES)
# Women's college basketball is read for its card alone (§769): never
# offered to everybody (`LATER_LEAGUES`), labelled when it is theirs.
LEAGUE_LABELS["ncaaw"] = "NCAAW"
LEAGUE_KEYS = {label: key for key, label in LEAGUE_LABELS.items()}
#: The leagues Explore's sport filter can pick (§839), by the sweep's key.
#: The client groups them by sport; a key not here is ignored.
SPORT_FILTER_LEAGUES = frozenset({"nfl", "ncaaf", "nba", "ncaab", "ncaaw", "wnba",
                                  "mlb", "nhl", "epl", "laliga", "bundesliga", "ucl"})
# The other leagues the sweep reads, by the label their cards carry (§746),
# so a club's or a WNBA side's name is matched in its own league.
for _key, _label in (("bundesliga", "Bundesliga"), ("wnba", "WNBA"),
                     ("epl", "Premier League"), ("ucl", "Champions League")):
    LEAGUE_KEYS.setdefault(_label, _key)


def league_label(key: str) -> str:
    """The short name a game card shows in its top right, "" if unknown."""
    return LEAGUE_LABELS.get(key, "")


def major_game(card: dict, league: str) -> bool:
    """Whether a game nobody on this page follows may be offered on the
    Sports rail (12.1.26 packet: "Get the random college basketball games
    out of here"): a major professional or soccer league, or a college game
    with a power-conference side. A game whose league cannot be read is
    offered only when a side is a seeded major-league team or a
    power-conference school."""
    import category_seed
    import power_conferences

    home, away = (card or {}).get("home") or "", (card or {}).get("away") or ""
    if league in COLLEGE_LEAGUES:
        return power_conferences.has_power_side(home, away)
    if league in LEAGUE_LABELS:
        return True
    if league:
        return False
    teams = category_seed.all_teams()
    return (power_conferences.has_power_side(home, away)
            or any(_name_key(n) in teams for n in (home, away) if n))
#: How many games to come the rail shows, and how far ahead "later today"
#: looks - a starting number, not a measured one.
LATER_PER_RAIL = 12
LATER_HOURS = 16.0
#: How many other games' final scores Explore's Sports rail shows (§803):
#: enough that each major league's last results are there, few enough
#: that the games still to come are not pushed off the end of the rail.
FINALS_PER_RAIL = 8


def _game_key(card: dict) -> tuple:
    return (_name_key(card.get("home")), _name_key(card.get("away")))


def _later_today(held: list, now: float, shown: set, teams: set,
                 counts: dict, final: bool = False) -> list:
    """Games in the major leagues that start in the next `LATER_HOURS`,
    never one already on the rail: the held pool's (which play their
    story), then the sweep's cards for the day (`balldontlie_scores.CARDS`,
    read once a UTC day whoever is looking, §709), which play nothing - a
    game nobody asked about has no story held. Taken in turn across the
    leagues, the soonest first in each. Memory only.

    `final` asks for the other end of the day instead (§803, the owner
    12.7: "Display final scores too. Not just upcoming games"): games in
    the same leagues that finished in the last `FOLLOWED_FINAL_HOURS` -
    the window a followed team's final already keeps - the latest first,
    at most `FINALS_PER_RAIL`. A final's score is the scoreboard's, never
    a model's (`rule:live-facts`)."""
    import balldontlie_scores
    import live_facts

    leagues = dict(LATER_LEAGUES)
    by_league: dict = {key: [] for key in leagues}

    want = live_facts.FINAL if final else live_facts.SCHEDULED
    state = "final" if final else "scheduled"

    def soon(at: Optional[float]) -> bool:
        if at is None:
            return False
        if final:
            return now - FOLLOWED_FINAL_HOURS * 3600 <= at <= now
        return now - 60 <= at <= now + LATER_HOURS * 3600

    # The held pool's games to come, by matchup: a day card's game that
    # has one plays its story.
    stories_for: dict = {}
    for t in held or ():
        if getattr(t, "domain", "") != stories.SPORTS:
            continue
        card = game_card(t)
        if not card or card.get("state") != state or _game_key(card) in shown:
            continue
        d = t.as_dict()
        d["card"] = card
        stories_for[_game_key(card)] = (t, d)
    for key in leagues:
        league = balldontlie_scores.LEAGUES.get(key)
        days = balldontlie_scores.CARDS.get(key) or {}
        if league is None:
            continue
        for _day, (_at, rows) in sorted(days.items()):
            for row in rows or ():
                status, line = balldontlie_scores.live_line(league, row)
                if status != want or not line:
                    continue
                home_t, away_t = balldontlie_scores.sides(row)
                home = balldontlie_scores.team_said(home_t)
                away = balldontlie_scores.team_said(away_t)
                title = f"{home} vs {away}"
                card = balldontlie_scores.score_card(line, title)
                start = balldontlie_scores.start_of(row)
                at = start.timestamp() if start else None
                if not card or _game_key(card) in shown or not soon(at):
                    continue
                if not major_game(card, key):
                    continue
                shown.add(_game_key(card))
                kept = stories_for.pop(_game_key(card), None)
                # No story held: it asks about the game itself, as a
                # followed team's card does (12.9.26 packet, §833: every
                # sports card can make an episode). It used to play nothing.
                gid = row.get("id")
                by_league[key].append((at, kept[1] if kept else {
                    "id": f"{GAME_TILE_PREFIX}{key}-{gid}" if gid is not None else "",
                    "title": title, "live_line": _shown_line(line, now, at),
                    "query": game_query(card, league_label(key)),
                    "tags": ["sports"], "domain": stories.SPORTS,
                    "card": card}, key))
    # Held games to come the day cards did not list, in those leagues only
    # (a held WNBA or Serie A game is not one).
    for game, (t, d) in stories_for.items():
        league = _league_of(t)
        at = _start_at(d["card"].get("starts_utc"), now)
        if (league in leagues and game not in shown and soon(at)
                and major_game(d["card"], league)):
            shown.add(game)
            by_league[league].append((at, d, league))
    out: list = []
    for key in by_league:
        by_league[key].sort(key=lambda row: ((-row[0] if final else row[0]), -(
            counts.get(_game_key(row[1]["card"])[0], 0)
            + counts.get(_game_key(row[1]["card"])[1], 0))))
    cap = FINALS_PER_RAIL if final else LATER_PER_RAIL
    while len(out) < cap and any(by_league.values()):
        for key, label in LATER_LEAGUES:
            rows = by_league.get(key) or []
            if rows and len(out) < cap:
                _at, d, _league = rows.pop(0)
                # The league is the card's top right; "Later today" is gone
                # (12.1.26 packet: "There's no point in having it say
                # 'later today'"). The start time already says when.
                out.append(dict(d, popular=True, why="", league=label))
    return out


#: The words on a held game's tile that say its league (`Signals._signal`
#: tags it with the league's spoken name).
_LEAGUE_WORDS = (("ncaaf", ("college football", "ncaaf")),
                 ("ncaab", ("college basketball", "ncaab")),
                 ("nfl", ("nfl",)), ("nba", ("nba",)), ("nhl", ("nhl",)),
                 ("mlb", ("mlb",)),
                 ("ucl", ("champions league", "ucl")),
                 ("laliga", ("la liga", "laliga", "spanish football")),
                 ("epl", ("english premier league", "premier league", "epl")))


def _league_of(tile) -> str:
    """Which of `LATER_LEAGUES` a held game is in, "" when its tile does
    not say."""
    return _league_said(list(getattr(tile, "tags", ()) or ())
                        + [getattr(tile, "category", "") or ""])


def _league_said(words: Iterable[str]) -> str:
    """The league a tile's tags and category name, "" for none."""
    said = " | ".join(str(w).lower() for w in words if w)
    # Whole words: "wnba" is not the NBA, and the Indian Premier League is
    # cricket.
    said = said.replace("indian premier league", "")
    for key, names in _LEAGUE_WORDS:
        if any(re.search(r"\b" + re.escape(w) + r"\b", said) for w in names):
            return key
    return ""


def _shown_line(line: str, now: Optional[float] = None,
                at: Optional[float] = None) -> str:
    """A game's line on the listener's clock, never UTC (§1027)."""
    if not line:
        return ""
    import balldontlie_scores

    return balldontlie_scores.shown_line(line, now, at)


def _start_at(starts_utc: str, now: float) -> Optional[float]:
    """A card's "HH:MM" UTC as a time: today's, or tomorrow's when today's
    has passed by more than a few hours (an evening game in the Americas
    starts after UTC midnight)."""
    import balldontlie_scores

    return balldontlie_scores.start_at(starts_utc, now)


def lead_with_interests(picks: list, own: list, familiar, damp: dict,
                        exclude: set, limit: int,
                        lead: int = INTEREST_LEAD) -> tuple:
    """Made for you with what the listener chose in front (§695).

    Returns `(rail, spare, led)`. `led` is the ids this put in front: the
    only tiles the variety cap may not drop (§697 - a name's sixth story is
    capped like any other tile). First every ranked tile that names a chosen
    subject - a real story about it, at most `MAX_PER_FACET` to a name, so
    four Boston teams playing tonight are four tiles and one league is not
    the whole rail. Then composed interest tiles (`own`) for subjects no
    ranked tile covered, until `INTEREST_LEAD` tiles lead. Then the ranking
    as it was. `spare` is the composed tiles left over, which the top-up
    reads before anything generic.
    """
    per_name: dict = {}
    led, rest = [], []
    for topic in picks:
        name = followed_name(topic, familiar)
        if name and per_name.get(name, 0) < MAX_PER_FACET:
            per_name[name] = per_name.get(name, 0) + 1
            led.append(topic)
        else:
            rest.append(topic)
    have = {t.id for t in picks} | set(exclude)
    fresh = [t for t in own if t.id not in have
             and not per_name.get(followed_name(t, familiar))]
    composed = []
    for tile in fresh:
        if len(led) + len(composed) >= lead:
            break
        if (damp or {}).get(tile.id, 1.0) >= INTEREST_LEAD_DAMP:
            composed.append(tile)
    taken = {t.id for t in composed}
    spare = [t for t in fresh if t.id not in taken]
    return ((led + composed + rest)[:max(limit, len(led))], spare,
            {t.id for t in led} | taken)


def interest_shares(interests: Iterable[str]) -> dict[str, float]:
    """Every tag the listener's chosen interests reach, with its tree share.

    The largest share wins where two interests meet, so choosing Sport and
    NFL leaves sport at 1.0 rather than 1.6: an interest is a constant, and
    two of them on one heading are not a louder one.
    """
    out: dict[str, float] = {}
    for raw in interests or ():
        value = " ".join(str(raw or "").split())
        if not value:
            continue
        key = value.lower() if value.lower() in TAG_LABELS else value
        for tag, share in tag_shares(_tags_for_interest(key)).items():
            if share > out.get(tag, 0.0):
                out[tag] = share
    return out


def taste_tree(profile: dict[str, float], limit: int = 0) -> list[dict]:
    """A taste profile drawn as the subject tree it is (§202).

    `[{"id", "label", "weight", "children": [...]}, ...]`, strongest first
    at every level, positive weights only. A tag whose parent is not in the
    profile is drawn under the nearest heading that is, or at the top.
    `limit` caps each level; 0 keeps everything.
    """
    positive = {t: w for t, w in profile.items() if w > 0}
    tree = category_tree()

    def label(tag: str) -> str:
        if tag in TAG_LABELS:
            return TAG_LABELS[tag]
        try:
            node = tree.get(tag)
        except Exception:  # noqa: BLE001
            node = None
        if node is not None and getattr(node, "label", ""):
            return node.label
        return tag.replace("-", " ").title()

    def home(tag: str) -> str:
        for heading in lineage(tag):
            if heading in positive:
                return heading
        return ""

    children: dict[str, list[str]] = {}
    for tag in positive:
        children.setdefault(home(tag), []).append(tag)

    def build(parent: str, seen: frozenset) -> list[dict]:
        kids = sorted((t for t in children.get(parent, ()) if t not in seen),
                      key=lambda t: (-positive[t], t))
        if limit:
            kids = kids[:limit]
        return [{"id": t, "label": label(t), "weight": round(positive[t], 3),
                 "children": build(t, seen | {t})} for t in kids]

    return build("", frozenset())


def fatigue(occasions: dict[str, int], played: Iterable[str] = ()) -> dict[str, float]:
    """Per-topic multiplier in (FATIGUE_FLOOR, 1.0]. 1.0 means "no evidence".

    A topic they actually played is dropped rather than damped: it is excluded
    from every ranking anyway, and the impressions that led up to the play are
    the opposite of disinterest.
    """
    played = set(played)
    out: dict[str, float] = {}
    for topic_id, seen in occasions.items():
        if topic_id in played:
            continue
        ignored = seen - FATIGUE_GRACE
        if ignored <= 0:
            continue
        out[topic_id] = max(FATIGUE_FLOOR, 1.0 / (1.0 + FATIGUE_WEIGHT * ignored))
    return out


#: The global engagement table, held per database path.
#:
#: Keyed on the path rather than kept as one value, because a test builds a
#: store per temporary directory and a single module-level number would let
#: one test's feed be ranked by another's log. The same reason
#: `stories.reset()` exists.
_ENGAGEMENT_CACHE: dict[str, tuple[float, dict[str, float]]] = {}


def reset_engagement() -> None:
    """Forget the cached table. For tests and for a store that was rebuilt."""
    _ENGAGEMENT_CACHE.clear()


def engagement(totals: dict, offered: int, taken: int) -> dict[str, float]:
    """`{topic_id: multiplier}` in [ENGAGEMENT_FLOOR, ENGAGEMENT_CEILING].

    A tile's own conversion rate, shrunk toward what the whole feed converts
    at, divided by that same overall rate. Three properties fall out of that
    shape and each of them is the reason for it:

    * **No data is exactly 1.0, and thin data is nearly so.** A tile nobody
      has been shown is absent from `totals`, and one with a handful of
      occasions is pulled most of the way back to the average by
      `ENGAGEMENT_PRIOR` - two shows and no tap costs about a tenth, where a
      raw rate would have said zero and buried it. It takes roughly
      `ENGAGEMENT_PRIOR` occasions with nothing taken to reach the floor,
      which is a real measurement rather than a slow start.
    * **It is a ratio, so it is comparable across deployments.** A feed where
      everything converts at 4% and one where everything converts at 30% both
      produce multipliers around 1.0; what moves a tile is being better or
      worse than its own feed, not an absolute number somebody has to tune.
    * **It is bounded**, so it reorders comparable tiles and can never outvote
      what the listener actually wants. See `ENGAGEMENT_WEIGHT`.

    Returns `{}` when there is nothing to measure - not a table of 1.0s -
    because an empty dict is what every caller already treats as "no
    evidence", and a full one would hide the difference between a feed with
    no impressions and a feed where everything is average.
    """
    if not totals or offered <= 0 or taken <= 0:
        return {}
    overall = taken / offered
    out: dict[str, float] = {}
    for topic_id, (shown, took) in totals.items():
        rate = ((took + ENGAGEMENT_PRIOR * overall)
                / (shown + ENGAGEMENT_PRIOR))
        lift = 1.0 + ENGAGEMENT_WEIGHT * (rate / overall - 1.0)
        out[topic_id] = max(ENGAGEMENT_FLOOR, min(ENGAGEMENT_CEILING, lift))
    return out


def engagement_for(store: EventStore, now: Optional[float] = None
                   ) -> dict[str, float]:
    """The engagement table for this database, cached for the whole
    deployment.

    One answer serves every listener - that is what makes this affordable on
    a browse path - so it is computed at most once per
    `ENGAGEMENT_CACHE_SECONDS` rather than once per page. The same shape the
    story pool and the trending cache use, and for the same reason.
    """
    now = time.time() if now is None else now
    # Every failure here is an empty table, which is the feed that shipped
    # before this term existed. `store.path` is the one that caught this: a
    # store too broken to have opened a file is exactly the case
    # `test_a_broken_event_store_never_breaks_the_feed` exists for, and
    # reading an attribute off it is a way for a ranking nicety to take the
    # browse page down.
    try:
        key = store.path
    except Exception:
        return {}
    cached = _ENGAGEMENT_CACHE.get(key)
    if cached and now - cached[0] < ENGAGEMENT_CACHE_SECONDS:
        return cached[1]
    try:
        table = engagement(*store.engagement_totals(now - IMPRESSION_TTL))
    except Exception:
        log.exception("could not build the engagement table")
        table = {}
    _ENGAGEMENT_CACHE[key] = (now, table)
    return table


def tag_weight(tag: str) -> float:
    """How specific a claim about an episode this one tag is.

    Three vocabularies meet here and they are ordered by how much they
    actually say:

    * a **facet** (`sports`) is 1.0 - it names a heading;
    * a **subtag** (`sports-drama`) is `SUBTAG_WEIGHT` - a hand-written
      corner of a heading; and
    * a **category** is `CATEGORY_DEPTH_WEIGHT ** depth`, which keeps going:
      `cincinnati bengals` under `nfl` under `american football` under
      `sports` is four levels, and the leaf is worth several times the root
      because it is several times more specific.

    The hand-written half is checked first and costs a dict lookup, so the
    tree is only consulted for a tag that is not a facet or a subtag - which
    keeps the common case exactly as fast as it was before the tree existed.
    """
    if tag in TAG_PARENT:
        return SUBTAG_WEIGHT
    if tag in TAG_LABELS:
        return 1.0
    # Past here the tag is a category or nothing at all, which is exactly the
    # case `_is_specific` answers True for - the two stay in step because the
    # order of these checks is the same in both.
    depth = category_tree().depth_of(tag)
    if depth <= 0 and category_tree().get(tag) is None:
        # Not in any vocabulary. A tag written into the log months ago by a
        # node that has since been pruned, most likely. Counted as a facet
        # rather than dropped: it was a real thing somebody was interested in
        # and the weight is the only thing that is uncertain.
        return 1.0
    return CATEGORY_DEPTH_WEIGHT ** max(1, depth)


#: What the tree recognises in a tile's question, keyed on that question.
#:
#: Bounded by the number of distinct tile queries a process sees - the bank
#: and the startup set are fixed, and the live pool is capped - and dropped
#: wholesale whenever the tree is rebuilt, so a node minted by the sweep is
#: visible on the next page rather than at the next restart.
#:
#: It exists because of §122 rather than out of caution: a word-set
#: intersection is cheap and `_affinity` is called per tile per rail per
#: page, and the last thing this file did on that path without measuring it
#: cost 134ms. `MAX_TAG_MEMO` is the blast radius if a caller ever starts
#: handing this unique strings.
_TAG_MEMO: dict[str, tuple[str, ...]] = {}
_TAG_MEMO_GEN = -1.0
MAX_TAG_MEMO = 2000


def topic_tags(topic: Topic) -> tuple[str, ...]:
    """The tile's declared tags, plus whatever the grown vocabulary recognises
    in its question.

    **This is the join that was missing, and without it the tree could not
    reach a browse page at all.** `categories.py` reads what listeners search
    for and builds a vocabulary deep enough to tell college football from the
    NFL; `taste` puts those words into a listener's profile. But a tile's
    `tags` are a hand-written tuple compiled into `TOPIC_BANK`, so the scorer
    was comparing a profile that could say `college football` against tiles
    that could only say `sports` - and a listener whose whole history was
    college football scored the bank's college-football tile *below* its golf
    tile, because neither could say anything the other could not.

    So a tile is scored as though somebody had hand-written onto it every tag
    the tree finds in its own question. That is deliberately the *same*
    treatment a subtag already gets rather than a new mechanism beside it:
    `sports-business` is in the NIL tile's tuple and in its denominator, and
    a category node behaves identically. A tile the tree says nothing about
    is returned exactly as it was, so a deployment with an empty tree ranks
    precisely as it did before any of this existed.

    It reads the *query* and never the title or the hook. The query is the
    thing that gets generated and is the only field that is reliably a
    statement of subject - a title is a label, and `<<TITLE:>>` means it may
    not even be the one the episode ends up with.
    """
    global _TAG_MEMO, _TAG_MEMO_GEN
    if not topic.query:
        return topic.tags
    tree = category_tree()
    # Read the generation once. The sweep rebuilds the tree on another
    # thread, and taking it again below would risk filing an answer computed
    # against one tree under the key of another.
    gen = getattr(tree, "_loaded_at", 0.0)
    if gen != _TAG_MEMO_GEN:
        _TAG_MEMO = {}
        _TAG_MEMO_GEN = gen
    # **What is memoised is the tree's half only, and that is not an
    # optimisation detail.** `tree.match(query)` is a pure function of the
    # query and the tree; the combined answer is not - it also depends on
    # this tile's declared tuple. Caching the combined answer under the query
    # alone would mean two tiles that happen to share a question get each
    # other's declared tags, which is silent, wrong, and exactly the kind of
    # thing that would survive a long time. Nothing in the bank shares a
    # query (a test says so), but a live story and a bank topic are minted by
    # different code and nothing makes that true across inventories.
    found = _TAG_MEMO.get(topic.query)
    if found is None:
        try:
            found = tree.match(topic.query)
        except Exception:  # noqa: BLE001 - a vocabulary never takes the page away
            log.exception("could not read the category tree for %r", topic.id)
            return topic.tags
        if len(_TAG_MEMO) < MAX_TAG_MEMO:
            _TAG_MEMO[topic.query] = found
    extra = set(found) - set(topic.tags)
    # **Only within the tile's own field** (§187). A fixture's question names
    # its teams and its teams are named after towns, so "Maccabi Tel Aviv" in
    # a game's query matched `tel aviv -> israel -> world` and the game was
    # scored as a world story about Israel. A tile says which headings it is
    # under; what the tree finds outside them is a coincidence of words.
    fields = _tile_facets(topic)
    if fields:
        extra = {t for t in extra if _in_field(_root_facet(t), fields)}
    # **And a game within its own league** (§895). A game card's tags are its
    # provider's league; the question names the teams, and a nickname the
    # tree files under another league ("Alabama State Hornets" -> the
    # Charlotte Hornets -> the NBA) is the same coincidence of words.
    leagues = game_leagues(topic)
    if leagues and extra:
        extra = {t for t in extra if _root_facet(t) != "sports"
                 or any(_same_branch(t, l) for l in leagues)}
    # Returned unchanged when the tree has nothing to add, rather than sorted
    # into the same set. The guarantee worth being able to state is the
    # strong one - a deployment with no tree gets back the identical tuple -
    # and a caller that ever cares about declaration order is then not
    # quietly broken by a vocabulary it has nothing to do with.
    return tuple(sorted(set(topic.tags) | extra)) if extra else topic.tags


def reset_topic_tags() -> None:
    """Drop the memo. For tests, and after a tree is cleared under us."""
    global _TAG_MEMO, _TAG_MEMO_GEN, _FIELD_MEMO, _FIELD_MEMO_KEY, _FOLLOW_MEMO
    _FOLLOW_MEMO = None
    _CHOSEN_MEMO.clear()
    _TAG_MEMO = {}
    _TAG_MEMO_GEN = -1.0
    _FIELD_MEMO = {}
    _FIELD_MEMO_KEY = ()
    _REREAD_MEMO.clear()
    _REREAD_KEY[0] = None
    _SPORT_MEMO.clear()


def _affinity(topic: Topic, profile: dict[str, float]) -> float:
    """How well one tile matches one listener, with specificity counted.

    A weighted sum over the tile's tags, damped by how many it carries so a
    tile that covers more ground does not outrank a sharper one by breadth
    alone. `SUBTAG_WEIGHT` is what makes it *specific*: matching `chips`
    counts for more than matching `tech`, because the first is evidence about
    this episode and the second is evidence about a whole heading.

    The denominator stays `sqrt(len(tags))` rather than the sum of weights.
    Dividing by the weights would cancel the boost exactly - a tile made
    entirely of subtags would score the same as one made entirely of facets -
    which is the opposite of the point.

    **The tags are `topic_tags(topic)` and not `topic.tags`** - the declared
    tuple plus whatever the grown vocabulary recognises in the question. See
    that function for why the two were not the same thing and what it cost.
    Nothing else here changes: a tag the tree contributed is weighted,
    counted and divided by exactly as if it had been typed into the tile.
    """
    tags = topic_tags(topic)
    if not tags:
        return 0.0
    total = sum(profile.get(tag, 0.0) * tag_weight(tag) for tag in tags)
    return total / math.sqrt(len(tags))


def _played_ids(events: Iterable[Event]) -> set[str]:
    return {e.topic_id for e in events if e.topic_id and e.kind in ("play", "complete")}


#: The soonest a heard episode whose answer moves may be offered again. A
#: day, because "what changed in the NFL this week" re-asked the same
#: afternoon is the same episode with a new timestamp.
REMAKE_AFTER = 86400.0

#: A script written this soon after the listener's own play is the one they
#: heard. Their tap is what wrote it, and the write lands at the end of the
#: generation - after the play was recorded - so "written after they heard
#: it" needs a margin or every episode anybody generated would look remade.
REMAKE_MARGIN = 3600.0


@functools.lru_cache(maxsize=65536)
def _norm_question(text: str) -> str:
    # Memoised (§548): every crowd tally normalises every listen's question,
    # tens of thousands a draw, over a few thousand distinct questions.
    return " ".join(_WORD.findall((text or "").lower()))


@dataclass(frozen=True)
class Heard:
    """When this listener last heard each episode, by tile and by question.

    Both, because an episode is a question and a length rather than a tile:
    somebody who typed the bank's own question into search, or replayed it on
    Explore, has heard the tile's episode without ever tapping the tile.
    """
    by_id: dict
    by_question: dict

    def last(self, topic: "Topic") -> float:
        return max(self.by_id.get(topic.id, 0.0),
                   self.by_question.get(_norm_question(topic.query), 0.0))


def heard_from(rows: Iterable[tuple[str, str, float]]) -> Heard:
    by_id: dict[str, float] = {}
    by_question: dict[str, float] = {}
    for topic_id, text, at in rows:
        if topic_id:
            by_id[topic_id] = max(by_id.get(topic_id, 0.0), at)
        question = _norm_question(text)
        if question:
            by_question[question] = max(by_question.get(question, 0.0), at)
    return Heard(by_id, by_question)


def not_wanted(universe: Iterable["Topic"],
               rows: Iterable[tuple[str, str]]) -> set[str]:
    """The ids of every tile in `universe` this listener said "not
    interested" to (11.3 #2): by tile id, or by its question, so the same
    episode offered under another tile is gone too. Excluded from every
    rail exactly as a repeat is.

    The recorded ids are always in the answer, whether or not the tile is in
    `universe`: a crowd rail's tile (`ep-…`, from `episode_tile`) is never in
    it, and leaving its id out let a waved-off Most played tile come back on
    the next load. `repeats` starts from every heard id for the same reason."""
    ids: set[str] = set()
    questions: set[str] = set()
    for topic_id, text in rows:
        if topic_id:
            ids.add(topic_id)
        question = _norm_question(text)
        if question:
            questions.add(question)
    if not ids and not questions:
        return set()
    return ids | {t.id for t in universe
                  if t.id in ids or _norm_question(t.query) in questions}


def answer_moves(topic: "Topic") -> bool:
    """Whether writing this *same tile* again would say something new.

    A startup question is about now by construction - "what changed in the
    NFL this week" - and is researched on the tap against a recency window,
    so a fresh script of it is fresh information under the same title. A bank
    topic is evergreen: its second script says what its first one did in
    different words, which is a repeat.

    **A live story is not on this list, and that is deliberate.** Its title
    names one thing that happened, so the same tile offered again reads as a
    repeat whatever the script says. A heard story is handled by
    `trending_for` instead: a follow-up with a question and a card of its
    own, or nothing.
    """
    return (topic.id in STARTUP_BY_ID or topic.id == LOCAL_STARTUP.id
            or topic.id.startswith(INTEREST_TILE_PREFIX))


def is_repeat(topic: "Topic", heard: Heard, now: float,
              written_at=None) -> bool:
    """Would offering this tile hand the listener an episode they have heard?

    Not heard: no. Heard, and the answer is evergreen: yes, always - the
    recommendation changes rather than the episode being made again. Heard,
    and the answer moves: it may come back **only as a different episode** -
    at least `REMAKE_AFTER` later, and either with no live script (the tap
    researches and writes a new one) or with a script written since they
    heard it (somebody else's tap already remade it, so it is new *and*
    cached).

    `written_at` is `query -> Optional[float]`, when the tile's live script
    was written or None if there is none. Without it - a test, the preview,
    a cache that cannot say - nothing heard comes back, which is the rule
    this replaced. A probe that raises is treated the same way: an unknown
    must never be read as "fresh".
    """
    at = heard.last(topic)
    if not at:
        return False
    if not answer_moves(topic) or written_at is None:
        return True
    if now - at < REMAKE_AFTER:
        return True
    try:
        made = written_at(topic.query)
    except Exception:  # noqa: BLE001 - a browse row is never worth a 500
        log.exception("could not date the script for %r; treating as heard",
                      topic.id)
        return True
    return made is not None and made <= at + REMAKE_MARGIN


def repeats(topics: Iterable["Topic"], heard: Heard, now: float,
            written_at=None) -> set[str]:
    """Every tile id that would be a repeat for this listener.

    Starts from every id they have played - so a tile no inventory holds any
    more stays excluded - and then answers `is_repeat` for each tile the page
    could actually offer, which is what lets a remade one back in.
    """
    blocked = set(heard.by_id)
    topics = list(topics)
    if written_at is not None:
        # Only a heard tile is ever dated, so only those are read, together.
        _prime(written_at, [t.query for t in topics
                            if not t.follows and heard.last(t)])
    for topic in topics:
        if topic.follows:
            # A follow-up was already judged by `trending_for`, which is the
            # only thing that knows a heard one may come back once the story
            # has moved on again. Its id is the same each time, so the rule
            # below would call every second follow-up a repeat.
            blocked.discard(topic.id)
            continue
        if is_repeat(topic, heard, now, written_at):
            blocked.add(topic.id)
        else:
            blocked.discard(topic.id)
    return blocked


def known_topics(now: Optional[float] = None) -> dict[str, Topic]:
    """Every tile this server could name right now: the bank, the startup
    set, then the pool.

    The bank wins a collision, which cannot happen - a story id starts `st-`
    and a bank id is a hand-written word - but saying which wins is cheaper
    than finding out the day somebody adds a bank entry called `st-...`.
    """
    known = dict(BANK_BY_ID)
    known.update(STARTUP_BY_ID)
    # `LOCAL_STARTUP` is deliberately absent: this map is read to *draw* a
    # tile, and the template's title still contains its placeholder. A
    # listener who played the local question is one whose friends' rail
    # cannot offer it back, which is correct - it was about their town, not
    # about anybody else's.
    for topic in live_topics(now):
        known.setdefault(topic.id, topic)
    # And Trending's edition (§139). Its stories are not in the pool, and a
    # play of one must still count as a play of a tile this server can name -
    # in "Most played episodes today", the friends rail and the
    # no-repeats check - or the most-offered row on the page would teach
    # every crowd rail nothing.
    import trending_bank

    for topic in topics_from_stories(trending_bank.stories_now(now), now=now):
        known.setdefault(topic.id, topic)
    return known


def rank_most_played(
    store: EventStore, now: Optional[float] = None, exclude: Optional[set[str]] = None,
    limit: int = SECTION_SIZE, written=None, episode_info=None,
    heard: Optional[Heard] = None,
) -> list[Topic]:
    """Most played episodes today: **cached episodes only, ranked by
    total listens** (the owner's rule).

    Deliberately identical for everyone, which is what makes it the cheapest
    section to serve: one script, every listener - and since every tile on it
    is already written, a tap here never generates anything.

    **An episode is a question, not a tile.** Listens are grouped by the
    normalised question (`_tally_listens`), so a search, an Explore replay, a
    shared link and a tile tap of the same episode are one count - and an
    episode somebody typed, which no inventory holds, is on this row as
    itself (`episode_tile`) once the cache vouches for it. It used to count
    tile ids only, so the most-played episode in the app could be missing
    from the row that claims to list them because it was reached by search.

    **A finished listen counts once** (`_tally_listens`): it writes a `play`
    and a `complete`, and counting both scored every finished listen twice.
    The window is `MOST_PLAYED_WINDOW`, the last twenty-four hours (§181),
    so "total" means every listen today.

    **Cached is a filter now, not a sort** - reversing §125's "not a filter"
    at the owner's direction. `episode_info` is `query -> CachedEpisode|None`
    at the length the page is showing. A deployment whose cache has just
    expired shows this row empty, and the empty sentence says it is about
    *cached* episodes. `episode_info=None` means the caller has no cache to
    ask (`rank_next_up`, prefetch, tests): tiles an inventory holds are
    ranked unfiltered and nothing is built from a bare question.

    `written` is accepted and unused, for callers written before this rule.

    It fills from listens and from nothing else, and an unlistened row is
    empty (§125): the heading is a claim about this deployment's listeners.
    """
    now = time.time() if now is None else now
    exclude = exclude or set()
    known = known_topics(now)
    tallies = _tally_listens(
        store.listens_between(now - MOST_PLAYED_WINDOW, now + 1), known,
        store.heard_since(now - MOST_PLAYED_WINDOW))
    rows = _crowd_tiles(tallies, known, exclude, episode_info, heard,
                        limit=limit)
    return [topic for topic, _entry in rows]


def heard_tallies(store: EventStore, people: Optional[Iterable[str]] = None,
                  now: Optional[float] = None) -> dict[str, _Tally]:
    """Every episode heard in the last `RANKED_WINDOW`, by its normalised
    question: who heard it, and how many times (`rule:heard-not-tapped`).
    `people` keeps only those listeners; None is everybody."""
    now = time.time() if now is None else now
    since = now - RANKED_WINDOW
    rows = store.listens_between(since, now + 1)
    if people is not None:
        people = {p for p in people if p}
        rows = [r for r in rows if r[0] in people]
    return _tally_listens(rows, known_topics(now), store.heard_since(since))


def heard_as_kept(tallies: dict[str, _Tally], episodes: Iterable[dict],
                  played_as: dict[str, str]) -> dict[str, _Tally]:
    """`tallies` with each listen under the question of the episode that was
    really played (§999).

    A search close enough to a kept question is answered by that question's
    episode, and its play is recorded in the words that were searched. Those
    words have no episode of their own, so the listen counted for nothing.
    `played_as` is `saved.SavedStore.played_as` by cache key. Only words with
    no kept episode are moved, and somebody who heard it both ways is still
    one listener."""
    norms = {row["key"]: _norm_question(row.get("query") or "") for row in episodes}
    held = set(norms.values())
    out = dict(tallies)
    for words, key in played_as.items():
        norm, kept = _norm_question(words), norms.get(key)
        if norm in held or norm not in out or not kept:
            continue
        moved, there = out.pop(norm), out.get(kept)
        out[kept] = moved if there is None else _Tally(
            there.query, there.listens + moved.listens, there.users | moved.users,
            max(there.last, moved.last), {**moved.ids, **there.ids})
    return out


def rank_heard(tallies: dict[str, _Tally], episodes: Iterable[dict]) -> list[dict]:
    """The kept episodes somebody heard, most heard first (§999): Explore's
    numbered lists, before they are cut to ten.

    `episodes` are the shelf's rows (`app._file_shelf`: `query`, `title`,
    `created`, `plays`, `current`), so what is ranked is what can be played,
    at whatever length it was made.

    Ordered by **how many people** heard it - one listener is one, however
    often they replay it - then by total listens, then the newer story. An
    episode is its question, so two lengths of one are one place (the copy a
    new request would still be served, then the more played), and so are two
    questions whose episodes carry the same title. **Nothing nobody heard is
    here**: a short week is a short list. The same for everybody: what a
    listener has already heard keeps its place."""
    copies: dict[str, dict] = {}
    best = lambda r: (bool(r.get("current")), r.get("plays") or 0,  # noqa: E731
                      r.get("created") or 0.0)
    for row in episodes:
        norm = _norm_question(row.get("query") or "")
        if norm not in tallies:
            continue
        if norm not in copies or best(row) > best(copies[norm]):
            copies[norm] = row

    def place(norm: str) -> tuple:
        entry = tallies[norm]
        return (-len(entry.users), -entry.listens,
                -(copies[norm].get("created") or 0.0), norm)
    out, titles = [], set()
    for norm in sorted(copies, key=place):
        title = (copies[norm].get("title") or "").casefold()
        if title and title in titles:
            continue
        titles.add(title)
        out.append(copies[norm])
    return out


def _ready_set(topics: Iterable[Topic], written=None) -> set[str]:
    """Which of these already have a script. Empty when nobody asked.

    One local SQLite read per tile and never a model call, so marking a whole
    feed is as cheap as ranking it. `None` means the caller does not have a
    cache to ask - a test, the preview, `write.py` - and the honest answer
    then is "no information", which sorts nothing rather than sorting
    everything as unwritten.
    """
    if written is None:
        return set()
    topics = list(topics)
    _prime(written, [t.query for t in topics])
    ready = set()
    for topic in topics:
        try:
            if written(topic.query):
                ready.add(topic.id)
        except Exception:  # noqa: BLE001 - a browse row is never worth a 500
            log.exception("could not check the cache for %r; treating as unwritten",
                          topic.id)
    return ready


#: How deep into a personal rail's ranking a cached episode is looked for.
#: Twice the usual candidate width: every tile here has already cleared the
#: relevance floor, so reaching further for one that plays instantly and costs
#: nothing trades a little rank for a lot of latency and money.
READY_REACH = SECTION_SIZE * CANDIDATE_FACTOR * 2


def ready_first(topics: list, written=None) -> list:
    """The same tiles, those with a script already written first.

    A stable sort, so each group keeps the ranking's own order - the best
    cached tile leads, then the next best, and the best unwritten tile follows
    the last cached one. Never a filter: an unwritten tile is still offered,
    it just stops outranking one that is ready. `written=None` changes nothing.
    """
    ready = _ready_set(topics, written)
    if not ready:
        return list(topics)
    return ([t for t in topics if t.id in ready]
            + [t for t in topics if t.id not in ready])


@dataclass(frozen=True)
class CachedEpisode:
    """What a crowd rail needs to know about one cached episode.

    `episode_info(query)` returns one of these when that question's script is
    in the shared cache at the length the page is showing, and None when a
    tap would have to write it. `live_feeds` are the live providers its
    provenance names (`provenance.LIVE` attributions) - empty for an episode
    written from articles alone.
    """
    title: str = ""
    live_feeds: tuple = ()


def _question_title(query: str) -> str:
    """A tile's title from its request alone (`episode_title.from_request`,
    §759): one line, and never a prompt FAM composed."""
    import episode_title

    return episode_title.from_request(query)


def _shown_title(title: str, query: str) -> str:
    import episode_title

    return episode_title.shown(title, query)


def episode_tile(query: str, topic_id: str = "", title: str = "") -> Topic:
    """A tile for an episode that is in the cache and on no inventory.

    The crowd rails report what listeners played, and most of what people
    play is a question somebody typed - an episode with no bank or pool tile
    behind it. Its id is the one listeners used when there is one, otherwise
    hashed from the normalised question, so the same episode is one tile
    however it was reached. Tapping it plays `query`, which is a cache hit by
    construction: every rail that builds one of these has checked that first.
    """
    tags = tags_for_text(query)
    tid = _episode_tile_id(query, topic_id)
    return Topic(id=tid, title=_shown_title(title, query), subtitle="",
                 query=query, tags=tags, icon=_icon_for_tags(tags))


def _episode_tile_id(query: str, topic_id: str = "") -> str:
    """`episode_tile`'s id, without the tags it costs to build the tile."""
    return topic_id or "ep-" + hashlib.sha1(
        _norm_question(query).encode("utf-8")).hexdigest()[:12]


@dataclass
class _Tally:
    query: str
    listens: int = 0
    users: set = field(default_factory=set)
    last: float = 0.0
    ids: dict = field(default_factory=dict)


def _heard_pairs(rows, known: dict, heard: Iterable = ()) -> set[tuple[str, str]]:
    """(user, normalised question) for every listen in `rows` that was heard
    (§433): past its threshold (`heard`, from `EventStore.heard_since`), or
    finished - a `complete` at least `MIN_HEARD_ELAPSED` after the play
    before it, or with no play before it in the window (an episode heard
    from the device). A play alone, or a play and a skip, is not one."""
    out = {(u, n) for u, n in heard}
    plays: dict[tuple[str, str], list[float]] = {}
    completes: list[tuple[tuple[str, str], float]] = []
    for user, topic_id, text, at, *rest in rows:
        kind = rest[0] if rest else "play"
        query = text or (known[topic_id].query if topic_id in known else "")
        norm = _norm_question(query)
        if not norm:
            continue
        if kind == "complete":
            completes.append(((user, norm), float(at)))
        else:
            plays.setdefault((user, norm), []).append(float(at))
    for pair, at in completes:
        before = [p for p in plays.get(pair, ()) if p <= at]
        if not before or at - max(before) >= MIN_HEARD_ELAPSED:
            out.add(pair)
    return out


def _tally_listens(rows, known: dict, heard: Iterable = ()) -> dict[str, _Tally]:
    """Heard listens grouped by episode, which is the normalised question.

    By question rather than by tile id because an episode is a question: the
    bank's question typed into search, replayed on Explore and tapped on a
    tile is one episode heard three times, and only one of those three
    carries an id. A row with no question takes its tile's.

    **Only a heard listen counts** (§433, `_heard_pairs`): a listener who
    tapped and left, or skipped before the threshold, is not on the tally at
    all - not as a listener and not as a listen.
    """
    qualified = _heard_pairs(rows, known, heard)
    out: dict[str, _Tally] = {}
    # (user, episode) -> [plays, completions]. A listen writes a `play` and,
    # if it reaches the end, a `complete` too - one listen, so each listener
    # contributes the larger of the two counts rather than their sum.
    per_user: dict[tuple[str, str], list[int]] = {}
    for user, topic_id, text, at, *rest in rows:
        kind = rest[0] if rest else "play"
        query = text or (known[topic_id].query if topic_id in known else "")
        norm = _norm_question(query)
        if not norm or (user, norm) not in qualified:
            continue
        entry = out.get(norm)
        if entry is None:
            entry = out[norm] = _Tally(query=query)
        counts = per_user.setdefault((user, norm), [0, 0])
        counts[1 if kind == "complete" else 0] += 1
        entry.users.add(user)
        entry.last = max(entry.last, at)
        if topic_id:
            entry.ids[topic_id] = entry.ids.get(topic_id, 0) + 1
    for (_user, norm), (plays, completes) in per_user.items():
        out[norm].listens += max(plays, completes)
    return out


#: How many questions the admin's listen report lists (§433).
LISTEN_REPORT_ROWS = 20


def listen_report(store: EventStore, now: Optional[float] = None,
                  window: float = MOST_PLAYED_WINDOW) -> dict:
    """**What the crowd rows can count, and what they refuse** (§433), for
    /admin: per question, how many people the server began serving it to
    (`tapped`), how many of them heard it (`heard`, what the rows count) and
    how many finished it. Most tapped first. Never names a listener."""
    now = time.time() if now is None else now
    known = known_topics(now)
    rows = store.listens_between(now - window, now + 1)
    heard = _heard_pairs(rows, known, store.heard_since(now - window))
    per: dict[str, dict] = {}
    for user, topic_id, text, _at, *rest in rows:
        kind = rest[0] if rest else "play"
        query = text or (known[topic_id].query if topic_id in known else "")
        norm = _norm_question(query)
        if not norm:
            continue
        entry = per.setdefault(norm, {"question": query, "tapped": set(),
                                      "heard": set(), "finished": set()})
        if kind == "play":
            entry["tapped"].add(user)
        if (user, norm) in heard:
            entry["heard"].add(user)
            if kind == "complete":
                entry["finished"].add(user)
    listed = sorted(per.values(), key=lambda e: (-len(e["tapped"]),
                                                 -len(e["heard"]), e["question"]))
    tapped = {(u, n) for n, e in per.items() for u in e["tapped"]}
    return {
        "window_hours": round(window / 3600),
        "threshold": {"seconds": HEARD_SECONDS, "share": HEARD_SHARE,
                      "max_speed": MAX_PLAYBACK_SPEED},
        "tapped": len(tapped),
        "heard": len({p for p in heard if p in tapped}),
        "questions": [{"question": e["question"], "tapped": len(e["tapped"]),
                       "heard": len(e["heard"]), "finished": len(e["finished"])}
                      for e in listed[:LISTEN_REPORT_ROWS]],
    }


def _tile_for(entry: _Tally, known: dict, by_question: dict) -> Topic:
    """The tile that plays this episode: the inventory's own when it has one
    (hand-written title and hook), otherwise one built from the cache."""
    topic, ident = _tile_ref(entry, known, by_question)
    return topic if topic is not None else episode_tile(entry.query, ident)


def _tile_ref(entry: _Tally, known: dict, by_question: dict
              ) -> tuple[Optional[Topic], str]:
    """`_tile_for` without building a tile from the cache: (the inventory's
    tile, "") when there is one, else (None, the topic id `episode_tile`
    would be given). A crowd rail drops most of what it visits before it
    draws anything, so the tags are worked out only for what it keeps
    (§548)."""
    ids = sorted(entry.ids, key=lambda i: (-entry.ids[i], i))
    for topic_id in ids:
        if topic_id in known:
            return known[topic_id], ""
    norm = _norm_question(entry.query)
    if norm in by_question:
        return by_question[norm], ""
    return None, ids[0] if ids else ""


def _prime(probe, queries) -> None:
    """Tell a cache probe which questions are about to be asked, so it can
    read them in one statement (§548). A probe without `prime` - a test's
    lambda - is asked one question at a time, as it always was. Never
    raises: priming only ever saves reads."""
    prime = getattr(probe, "prime", None)
    if prime is None:
        return
    try:
        prime(queries)
    except Exception:  # noqa: BLE001 - each question is still asked on its own
        log.exception("could not prime the cache probe")


#: How many crowd candidates `_crowd_tiles` reads in its first batch, and how
#: much each later batch grows (§548). A rail usually fills from the first;
#: one whose candidates are mostly not cached reads two or three.
CROWD_PROBE_BATCH = 64
CROWD_PROBE_GROWTH = 4


def _cached_info(episode_info, query: str) -> Optional[CachedEpisode]:
    try:
        return episode_info(query)
    except Exception:  # noqa: BLE001 - a browse row is never worth a 500
        log.exception("could not read the cache for %r; treating as unwritten",
                      query)
        return None


def _by_listens(entry: _Tally) -> tuple:
    """People first, then listens (§433): one listener on repeat never
    outranks two who each heard it."""
    return (-len(entry.users), -entry.listens, -entry.last)


def _crowd_tiles(tallies: dict, known: dict, exclude: set,
                 episode_info=None, heard: Optional[Heard] = None,
                 allow_live: bool = True,
                 limit: Optional[int] = None,
                 order=_by_listens) -> list[tuple[Topic, _Tally]]:
    """Every tallied episode as a tile, **cached only** when a cache is given.

    With `episode_info=None` the caller has no cache to ask - a test, the
    preview, `rank_next_up` - and only tiles an inventory already holds are
    offered, as before this rule existed: an episode built from a bare
    question is only ever offered once the cache has vouched for it, because
    the cache is also what says the question was shareable.

    Episodes are visited most-listened first, and the excluded and the heard
    are dropped *before* the cache is asked. With `limit` it stops once that
    many tiles are found, which is what keeps a page load from making a cache
    read for every distinct question anybody played in thirty days - the
    cost grows with the rail, not with the traffic.
    """
    by_question = {_norm_question(t.query): t for t in known.values()}
    out: list = []
    seen: set[str] = set()
    entries = sorted(tallies.values(), key=order)
    # (inventory tile or None, id, question) per entry, worked out once: the
    # id and question are all the filters below read.
    refs: list = [None] * len(entries)

    def ref(i: int):
        if refs[i] is None:
            topic, ident = _tile_ref(entries[i], known, by_question)
            if topic is None:
                refs[i] = (None, _episode_tile_id(entries[i].query, ident),
                           entries[i].query, ident)
            else:
                refs[i] = (topic, topic.id, topic.query, "")
        return refs[i]

    def wanted(i: int) -> bool:
        _topic, tid, query, _ident = ref(i)
        return not (tid in exclude or tid in seen
                    or (heard is not None and heard.last(_Ref(tid, query))))

    # Read the cache for the candidates ahead in batches (§548) rather than
    # one statement each: the first batch is what a rail usually fills from.
    primed = 0
    batch = CROWD_PROBE_BATCH
    for i, entry in enumerate(entries):
        if limit is not None and len(out) >= limit:
            break
        if not wanted(i):
            continue
        topic, tid, query, ident = ref(i)
        if episode_info is None:
            if tid not in known:
                continue
        else:
            if i >= primed:
                ahead = range(i, min(len(entries), i + batch))
                _prime(episode_info, [ref(j)[2] for j in ahead if wanted(j)])
                primed = i + batch
                batch *= CROWD_PROBE_GROWTH
            # Asked about the question the *tile* plays, which is not always
            # the one a listener typed: a tile it resolved to is what the tap
            # sends, and "cached" means that tap replays.
            info = _cached_info(episode_info, query)
            if info is None:
                continue
            if info.live_feeds and not allow_live:
                continue
        if topic is None:
            topic = episode_tile(entry.query, ident)
        if episode_info is not None and tid not in known and info.title:
            topic = replace(topic, title=info.title)
        seen.add(topic.id)
        out.append((topic, entry))
    return out


@dataclass(frozen=True)
class _Ref:
    """Just enough of a tile for `Heard.last`: its id and its question."""
    id: str
    query: str


def rank_from_history(profile: dict[str, float], exclude: set[str],
                      damp: Optional[dict[str, float]] = None,
                      limit: int = SECTION_SIZE,
                      candidates: Optional[Iterable[Topic]] = None,
                      familiar: frozenset = frozenset(),
                      local: frozenset = frozenset(),
                      engage: Optional[dict[str, float]] = None,
                      floor: float = RELEVANCE_FLOOR,
                      semantic: Optional[dict[str, float]] = None,
                      learned=None, continent: str = "",
                      kin: Optional[dict] = None) -> list[Topic]:
    """Closest match to what they already play. Exploitation.

    `kin` is `chosen_kin`'s answer (§713): a live story filed under the
    subject a chosen one sits under is offered, where §155 turned it away
    for matching "only a field" - somebody who follows Cal Football is
    shown another football story before anything generic. It is scored like
    every other tile, so the story on the nearer subject still ranks first.

    `damp` is the fatigue multiplier: a tile offered here again and again and
    never taken loses ground to one that has not been asked yet.

    `candidates` is how the live story pool gets in. Made for you is the one
    rail drawing on both inventories - the packet asks for "a mix of new and
    cached" - and the mixing happens here rather than in two rankings stitched
    together afterwards, because two rankings would need a rule for how many
    of each, and there is no honest answer to that: it depends entirely on
    whether anything happened today in the corner of the world this listener
    cares about. One score over both inventories answers it by measuring,
    and `FRESHNESS_BOOST` is the only thumb on the scale.

    **Two more thumbs now, both answering the same complaint** - that this
    rail offered episodes about things the listener had never given any sign
    of caring about. `_affinity` counts a subtag match for more than a facet
    match (`SUBTAG_WEIGHT`), and a *live story* whose only claim is a facet,
    and whose words this listener has never used, is cut by
    `BROAD_MATCH_PENALTY`. The second is deliberately not applied to the
    bank: those twenty-eight subjects are broad by construction, so
    penalising breadth there would penalise the whole evergreen inventory.

    `floor` is the third and the bluntest. Under it a tile is not a
    recommendation, it is the least bad thing left in the inventory, and this
    rail is better short than padded - its heading claims these were chosen
    for this listener. It used to be `> 0`, which every tile sharing one
    barely-touched facet clears.

    `local` is the listener's own city and region, from
    `preferences.Location.words`. It is the fourth thumb and the only positive
    one: a live story about where they actually are is worth more than a
    comparable one about somewhere else. It cannot rescue a tile from the
    floor on its own - a boost applied to a score near zero is still near
    zero - which is deliberate, because "it is local" is a tie-breaker and
    never a subject somebody asked for.

    `engage` is the second question - *will they tap it* - where everything
    above answers *will they like it*. It is applied **before** the floor on
    purpose: a tile nobody taps should be able to fall out of a rail whose
    heading claims these were chosen for this listener, and one that converts
    well should be able to clear it. See `ENGAGEMENT_WEIGHT` for the four
    things that stop it turning this rail into a second copy of what
    everybody plays.

    `semantic` is the meaning of what they have asked for against each tile
    (`taste_vectors.for_listener`), and it is **added** to `_affinity` rather
    than multiplied into it, because its job is to find what the tags missed
    and a multiplier on a zero is a zero. A tile with a real semantic match is
    also exempt from `BROAD_MATCH_PENALTY`: that penalty exists for a subject
    this listener has never been near, and a close match to something they
    asked for is exactly having been near it. `{}` - no model installed - is
    the ranking that shipped before it existed.

    `learned` is a `learned_rank.Model` or None. It **re-orders what cleared
    the floor and never decides what clears it** - see `learned_rank` for why
    that split is the whole safety argument. The two thumbs the log cannot
    record, freshness and a listener's own place, stay hand-applied on top of
    the model's probability.

    `continent` is the listener's own (`geography.listener_continent`), and
    it decides one thing: a minor-league game from anywhere else is never
    offered unless they follow it (§187, `_far_minor_league`).
    """
    damp = damp or {}
    semantic = semantic or {}
    pool = list(candidates) if candidates is not None else list(TOPIC_BANK)
    scored = []
    for topic in pool:
        if topic.id in exclude:
            continue
        if _far_minor_league(topic, profile, continent):
            continue
        # Made for you (the chosen profile, the only caller with `kin`): a
        # story filed under a followed team but played in another game is
        # not theirs (§886).
        if kin and _is_live_story(topic) and misfiled_for(topic, kin):
            continue
        score = ((_affinity(topic, profile) + semantic.get(topic.id, 0.0)
                  + (FOLLOWED_NAME_AFFINITY
                     if names_followed(topic, familiar) else 0.0))
                 * damp.get(topic.id, 1.0)
                 * (1.0 + FRESHNESS_BOOST * topic.freshness))
        # A live story is one specific thing that happened, and one this
        # listener has given no sign of caring about is not offered (§155) -
        # see `_off_subject` and `BROAD_MATCH_PENALTY`.
        if (score > 0 and _off_subject(topic, profile, familiar, semantic)
                and not _kin_tag(topic, kin or {})):
            score *= BROAD_MATCH_PENALTY
        # After the penalty rather than before it, so the two multiply in a
        # stated order rather than one silently cancelling the other. In
        # practice a local story rarely meets the penalty at all: the
        # listener's own place words are folded into `familiar` by
        # `build_feed`, which is the free half of this - living somewhere is
        # a perfectly good answer to "have you ever been near this subject".
        if _is_local(topic, local):
            score *= LOCAL_BOOST
        score *= (engage or {}).get(topic.id, 1.0)
        if score > floor:
            scored.append((score, topic))
    if learned is not None and scored:
        rows = {t.id: learned_rank.features(t, profile, semantic, damp,
                                            engage or {}, familiar)
                for _s, t in scored}
        thumbs = {t.id: (1.0 + FRESHNESS_BOOST * t.freshness)
                  * (LOCAL_BOOST if _is_local(t, local) else 1.0)
                  for _s, t in scored}
        scored = learned_rank.rerank(scored, learned, rows, thumbs)
    else:
        scored.sort(key=lambda pair: (-pair[0], pair[1].id))
    return [t for _s, t in scored[:limit]]


def startup_profile(
    store: "EventStore", now: Optional[float] = None
) -> tuple[dict[str, float], str]:
    """The prior to rank a listener we know nothing about. "The algorithm
    before the algorithm."

    Returns the profile *and where its order came from* - `"played"` or
    `"default"` - because those look identical on a screen and only one of
    them is a measurement. Same contract as `popular_facets`, whose answer
    this is, and for the same reason: this is asked of somebody with no
    history, so the only honest signal is everybody else's, and one count
    serves every listener.

    It is a `taste`-shaped dictionary rather than a list of `interests`
    deliberately. Interests enter `taste` at a flat `INTEREST_WEIGHT`, so
    routing the prior through that channel would throw away the one thing it
    knows - which facet leads - and hand the ranking back to the `topic.id`
    tiebreak. It is also not a *claim* that this listener chose anything:
    nothing here is written to their preferences, and one play replaces the
    whole of it.

    Every facet is present, not just the six the picker shows. The picker is
    narrowing a screen to a grid; this is ranking an inventory, and leaving
    two facets at zero would make two of the eight startup topics unofferable
    to the listener who wanted exactly those.

    **`popular_facets` counts plays of the bank and not of the startup set,
    and that is load-bearing rather than an omission.** This prior decides
    what every cold-start listener is offered, and a cold-start listener's
    first play is by definition a play of what it offered them - so counting
    those plays here would close the loop and the prior would spend the rest
    of the deployment's life confirming its own opening guess. It is the same
    failure the impression rule already names ("an impression must never
    become taste - that is a feedback loop where the feed teaches itself its
    own preferences"), arriving through a different door. Fed only by the
    bank, this stays a measurement of something the prior does not choose.

    A play on a startup tile is not wasted by that: it goes into *that
    listener's* own `taste` in full, which is what retires the prior for them
    on the very next draw. It is only barred from voting on what the next
    stranger sees.
    """
    order, source = popular_facets(store, limit=len(TAG_LABELS), now=now)
    # `popular_facets` is capped at the facets it can see. Anything it left
    # out keeps the declared order behind what it returned, so the prior
    # always covers all eight.
    for facet in PICKER_DEFAULT_ORDER:
        if facet not in order:
            order.append(facet)
    return ({facet: 1.0 - rank * STARTUP_PRIOR_STEP
             for rank, facet in enumerate(order)}, source)


def rank_startup(profile: dict[str, float], exclude: set[str],
                 limit: int = SECTION_SIZE,
                 candidates: Optional[Iterable[Topic]] = None,
                 damp: Optional[dict[str, float]] = None,
                 familiar: frozenset = frozenset(),
                 local: frozenset = frozenset(),
                 local_topic: Optional[Topic] = None,
                 engage: Optional[dict[str, float]] = None,
                 continent: str = "") -> list[Topic]:
    """The first rail a listener with no history sees: the startup set first,
    then the ordinary ranking behind it.

    **Leading with the set is the whole point, and it is a deliberate
    departure from how every other rail works.** Elsewhere a ranking chooses
    from one pool and the best tile wins; here the eight startup questions go
    in front of the twenty-eight bank topics *by construction*, because the
    thing that makes them right for this listener is not that they score
    better - against a prior nobody measured they score much the same - it is
    that they are about today and the bank is about always. A score cannot
    express that difference without borrowing `freshness` from the live pool,
    which would be a lie about that field (see `STARTUP_TOPICS`).

    Ordered among themselves by `_affinity` against the startup prior, so the
    facet FAM's listeners play most leads. Topped up from `rank_from_history`
    over whatever was passed as `candidates` - the bank, and the live story
    pool when this deployment has one - so a rail is never shorter than a
    rail, and so a deployment that *does* have live stories still shows them
    here.

    `damp` is the fatigue multiplier and applies to the lead as well as the
    top-up: eight tiles into a rail of six means the two at the bottom are
    unreachable otherwise, however many times somebody declines the top six.

    `BROAD_MATCH_PENALTY` is not applied to the startup set and cannot be: it
    damps a live story matching only a facet whose words this listener has
    never used, and a cold-start listener has used no words at all, so the
    check has nothing to measure and would damp every tile equally. It still
    applies to the top-up, which goes through `rank_from_history` unchanged.
    """
    damp = damp or {}
    lead = [t for t in STARTUP_TOPICS if t.id not in exclude]
    # Damped, like every other personalised rail. There are eight of these and
    # a rail shows six, so without it a listener who keeps opening myFAM and
    # never tapping sees the same six in the same order forever and the other
    # two are unreachable. It can only reorder, never shorten: no floor is
    # applied to the lead, `FATIGUE_FLOOR` keeps the multiplier positive, and
    # `FATIGUE_GRACE` means being sent a tile twice is not yet evidence of
    # anything - which is the whole reason this is safe on an inventory this
    # small.
    # The local question joins the sort rather than jumping it. Nine tiles,
    # one ordering, `LOCAL_BOOST` on the one that is about where they live.
    #
    # Prepending it would have been the obvious move and is the wrong one,
    # for the reason the note above already gives: a tile that leads
    # unconditionally leads forever, and somebody shown local news six times
    # without tapping it has told us something. Going through the same sort
    # means fatigue reaches it like everything else - and it keeps
    # `LOCAL_BOOST` honest, because that constant says a location is a
    # tie-breaker rather than a subject, and a tile placed first by fiat
    # would be a subject.
    if local_topic is not None and local_topic.id not in exclude:
        lead = [t for t in lead if t.id != local_topic.id] + [local_topic]
    # `engage` matters more here than on any other rail. The prior orders
    # these eight by what FAM's listeners *play*, which is the honest signal
    # for somebody with no history - and "which of these eight questions
    # actually gets tapped when it is shown" is a sharper form of the same
    # signal, measured on this exact set rather than on the facets behind it.
    engage = engage or {}
    lead.sort(key=lambda t: (
        -_affinity(t, profile) * damp.get(t.id, 1.0)
        * engage.get(t.id, 1.0)
        * (LOCAL_BOOST if local_topic is not None and t.id == local_topic.id
           else 1.0),
        t.id))
    lead = lead[:limit]
    if len(lead) >= limit:
        return lead
    # The floor is dropped for the top-up, not for the lead. Against a prior
    # rather than a measured taste, `RELEVANCE_FLOOR`'s reasoning does not
    # hold - it exists to keep a rail whose heading claims relevance from
    # offering the least bad thing in the bank, and this rail's heading claims
    # to be a starting point. Padding it with a real topic beats ending it
    # early, which is the opposite of the call `rank_from_history` makes and
    # is the right one here for exactly that reason.
    seen = exclude | {t.id for t in lead}
    rest = rank_from_history(profile, seen, damp, limit=limit - len(lead),
                             candidates=candidates, familiar=familiar,
                             local=local, engage=engage, floor=0.0,
                             continent=continent)
    return lead + rest


def rank_catalogue(profile: dict[str, float]) -> list["Interest"]:
    """Every subject a mix can follow, best match for this listener first -
    the order of "Recommended topics" under a mix (11.7 packet: "based on the
    topics that the user listens to").

    The same taste profile every rail reads (`taste`: plays, finishes,
    searches, picks, shares...), scored the way `_affinity` scores a tile -
    a weighted sum over the subject's tags, damped by how many it carries.
    **A sort and never a filter**, like `rank_bank`: the whole catalogue comes
    back, ties in its own order, and with no profile the order is the
    catalogue's, which is honest about a listener who has expressed nothing.
    """
    def score(interest: "Interest") -> float:
        # Its catalogue tags plus whatever the grown vocabulary finds in its
        # name - the tags a `mix_add` of it records (`mixes.taste_tags`), so
        # following NFL and listening to NFL reach the same keys.
        tags = tuple(sorted(set(interest.tags) | set(tags_for_text(interest.label))))
        if not tags or not profile:
            return 0.0
        total = sum(profile.get(tag, 0.0) * tag_weight(tag) for tag in tags)
        return total / math.sqrt(len(tags))

    order = list(enumerate(INTEREST_CATALOGUE))
    order.sort(key=lambda pair: (-score(pair[1]), pair[0]))
    return [interest for _, interest in order]


def rank_bank(profile: dict[str, float]) -> list[Topic]:
    """The whole bank, best match first. What the mix picker offers.

    **A sort and never a filter**, which is the difference between this and
    every rail on myFAM. A rail is one of five and a listener who does not
    like its picks can scroll to the next one; the picker *is* the list, so
    one that hid what it could not rank would be a picker somebody could not
    find a topic in.

    It also does not exclude what they have played, which every rail does:
    wanting a mix of subjects you already like is the entire point of a mix.

    With no profile at all the order is the bank's own, which is honest - a
    listener with no history has expressed no preference, and inventing one
    from `topic.id` is what the picker was doing when its heading already
    said "Suggested topics".

    **This keeps the whole bank whatever `browse_inventory` says**, and the
    exemption is the point rather than an oversight. That rule is about what
    FAM *offers* somebody unprompted - a tile on a shelf, under a heading
    making a claim. This is a menu somebody opened in order to choose
    subjects, and a mix holds topic ids rather than audio, so a bank member
    in a mix is a fresh episode every morning and never a standing one
    replayed. Applying the rule here would also empty the picker for exactly
    the listeners who can use it, since a saved mix needs an account - which
    is §123's failure, one screen over: a fact about the account gate
    reported as a broken topic list.
    """
    if not profile:
        return list(TOPIC_BANK)
    scored = [(_affinity(topic, profile), topic) for topic in TOPIC_BANK]
    scored.sort(key=lambda pair: (-pair[0], pair[1].id))
    return [topic for _score, topic in scored]


def rank_missed(store: EventStore, user_id: str, exclude: set[str],
                limit: int = MISSED_SECTION_SIZE,
                now: Optional[float] = None, episode_info=None,
                heard: Optional[Heard] = None,
                profile: Optional[dict[str, float]] = None) -> list[Topic]:
    """What you missed last week: **the week's most-listened cached episodes
    this listener never heard** - the owner's rule, and a rewrite.

    Membership, all four required:

    * **listened to by other listeners between `MISSED_WINDOW` and
      `MISSED_QUIET` ago** - three to seven days back. What people are
      playing today is still going on around this listener; what they
      played last week and this listener did not is what they missed;
    * **cached** at the page's length (`episode_info`), so a tap replays and
      nothing is written;
    * **not written from a live feed** - an episode whose provenance names
      Polymarket, Tiingo, BALLDONTLIE or any other live feed
      (`provenance.LIVE`) is a price or a score from days ago, and replaying it as though it
      were news is the stale-fact failure LIVE_FACTS.md exists to prevent;
    * **never heard by this listener**, on any surface (`heard`).

    Ordered by listens in that window, then by how many listeners, then -
    only to break a tie - by this listener's affinity for it.

    **Nothing here reaches the background browse path**: no live story pool,
    no Trending edition, no impressions, no top-up from any inventory. A
    tile resolves to the evergreen bank or the startup set when one is the
    same episode (both are compiled into this module) and is otherwise built
    from the cache (`episode_tile`). It used to be membership by impression,
    by the live pool or by the crowd, ranked on affinity and topped up to
    four from the whole inventory - so it could offer an episode nobody had
    written, or a live story straight off the sweep.

    `episode_info=None` means there is no cache to ask, and then nothing can
    be shown to be cached: the rail is empty rather than guessing.
    """
    if not user_id or episode_info is None:
        return []
    now = time.time() if now is None else now
    static = {**BANK_BY_ID, **STARTUP_BY_ID}
    rows = [r for r in store.listens_between(now - MISSED_WINDOW,
                                             now - MISSED_QUIET)
            if r[0] != user_id]
    tallies = _tally_listens(rows, static, store.heard_since(now - MISSED_WINDOW))
    # A few past the limit, so affinity can still break a tie at the edge,
    # without a cache read per question listened to all week.
    picked = _crowd_tiles(tallies, static, exclude, episode_info, heard,
                          allow_live=False, limit=limit * CANDIDATE_FACTOR)
    profile = profile or {}
    picked.sort(key=lambda r: (-r[1].listens, -len(r[1].users),
                               -_affinity(r[0], profile) if profile else 0.0,
                               -r[1].last, r[0].id))
    return [topic for topic, _entry in picked[:limit]]


def rank_friends(
    store: EventStore, circle: Iterable[str], exclude: set[str],
    damp: Optional[dict[str, float]] = None, limit: int = SECTION_SIZE,
    now: Optional[float] = None, written=None, episode_info=None,
    authored: Iterable[dict] = (), heard: Optional[Heard] = None,
) -> list[Topic]:
    """**Cached episodes your friends listened to or created** - the owner's
    rule for "What your friends are listening to".

    `circle` is who counts - friends (mutual follows) first and then anyone
    they follow, `social.circle_of` - passed in so this module stays a pure
    function of the event log and knows nothing about `social.py`. An empty
    circle returns nothing, deliberately: a friends row that quietly showed
    strangers would be §102's bug again.

    Two ways onto the row, inside `FRIENDS_WINDOW`:

    * **listened** - a friend's *heard* listen of the episode (§433: past
      `heard_threshold`, or finished), from any surface. By question, like
      the crowd row, so a friend's search counts. A tap is not a listen;
    * **created** - `authored`, the live cache rows whose first writer
      (`scripts.author`, `ScriptCache.authored_by`) is in the circle - and
      only when that friend heard it too (§433). Making an episode is asking
      for it, not hearing it: a friend who searched and left at once used
      to put it on this row as though they had listened.

    **Cached only**, checked through `episode_info` at the page's length, like
    the crowd row - a tile here never generates. `None` (no cache to ask)
    keeps inventory tiles only and builds nothing from a bare question.

    Ordered by how many friends are on it, then by their (fatigue-damped)
    listens, then most recent - "three of your friends played this" is the
    stronger statement than "one friend played it three times".
    """
    circle = {u for u in circle if u}
    if not circle:
        return []
    now = time.time() if now is None else now
    known = known_topics(now)
    damp = damp or {}
    rows = [r for r in store.listens_between(now - FRIENDS_WINDOW, now + 1)
            if r[0] in circle]
    listened = {(r[0], _norm_question(r[2])) for r in rows}
    for row in authored or ():
        author = row.get("author", "")
        query = row.get("query", "")
        if author not in circle or not query:
            continue
        # A creation counts as that friend having it on their list - one row,
        # at the moment it was written - and never as a second listen on top
        # of a play of it they also made.
        if (author, _norm_question(query)) in listened:
            continue
        listened.add((author, _norm_question(query)))
        rows.append((author, "", query, float(row.get("created") or now),
                     "play"))
    tallies = _tally_listens(rows, known, store.heard_since(now - FRIENDS_WINDOW))
    # Visited in the rail's own order - most friends, then most listens - and
    # bounded like the crowd row, so a circle's month of searches is not a
    # cache read each. Fatigue only lowers a score, so a few spare cover it.
    picked = _crowd_tiles(
        tallies, known, exclude, episode_info, heard,
        limit=limit * CANDIDATE_FACTOR,
        order=lambda e: (-len(e.users), -e.listens, -e.last))
    if not picked:
        return []
    scored = []
    for topic, entry in picked:
        weight = damp.get(topic.id, 1.0)
        scored.append((len(entry.users), entry.listens * weight, entry.last,
                       topic))
    scored.sort(key=lambda r: (-r[0], -r[1], -r[2], r[3].id))
    out: list[Topic] = []
    seen: set[str] = set()
    for *_rest, topic in scored:
        if topic.id not in seen:
            seen.add(topic.id)
            out.append(topic)
    return out[:limit]


def friends_who_listened(store: EventStore, friends: Iterable[str],
                         tiles: Iterable[dict], now: Optional[float] = None,
                         window: float = FRIENDS_WINDOW,
                         untiled: Optional[Iterable[str]] = None
                         ) -> dict[str, list[str]]:
    """**Which of your friends listened to each tile**, most recent first -
    the faces on DailyFAM's cards (the owner's 10.31 notebook, then their
    faces in place of the count at the owner's direction).

    `friends` is the mutual case only (`social.friends`), never the wider
    `circle_of`: the card shows *friends*, and somebody you follow who does
    not follow back is not one. Only a friend who *heard* it (§433,
    `_heard_pairs`). By person, not by play - a friend who played
    it three times is one face - inside `FRIENDS_WINDOW`, by the normalised
    question like every other listen count (`_tally_listens`), so a friend's
    search of the same question counts.

    Returns tile id -> friend ids, newest listen first, with tiles nobody
    listened to left out: a card never shows an empty row of faces.

    `untiled`, when given, is who may be counted for a listen with no tile
    id - a search or a replay - and nobody else is (§543): the player asks
    about any question, so a friend's own search shows only if they made
    their searches public, the rule the player's searcher follows (§282).
    None counts everyone, as the cards always have.
    """
    friends = {u for u in friends if u}
    tiles = [t for t in tiles if t.get("id")]
    if not friends or not tiles:
        return {}
    now = time.time() if now is None else now
    known = known_topics(now)
    by_question: dict[str, dict[str, float]] = {}
    by_id: dict[str, dict[str, float]] = {}
    rows = [r for r in store.listens_between(now - window, now + 1)
            if r[0] in friends]
    # A face is a friend who heard it (§433), never one who only tapped it.
    heard = _heard_pairs(rows, known, store.heard_since(now - window))
    open_to = None if untiled is None else set(untiled)
    for user, topic_id, text, at, *_kind in rows:
        if open_to is not None and not topic_id and user not in open_to:
            continue
        query = text or (known[topic_id].query if topic_id in known else "")
        norm = _norm_question(query)
        if (user, norm) not in heard:
            continue
        for book, key in ((by_question, norm), (by_id, topic_id)):
            if key:
                seen = book.setdefault(key, {})
                seen[user] = max(at, seen.get(user, 0.0))
    out: dict[str, list[str]] = {}
    for tile in tiles:
        who = dict(by_id.get(tile["id"], {}))
        for user, at in by_question.get(
                _norm_question(tile.get("query") or ""), {}).items():
            who[user] = max(at, who.get(user, 0.0))
        if who:
            out[tile["id"]] = sorted(who, key=lambda u: (-who[u], u))
    return out


def friends_listened(store: EventStore, friends: Iterable[str],
                     tiles: Iterable[dict], now: Optional[float] = None,
                     window: float = FRIENDS_WINDOW) -> dict[str, int]:
    """**How many of your friends listened to each tile** - the count behind
    the faces (`friends_who_listened`), and the "+N" past the third. Tiles
    nobody listened to are left out, never a 0."""
    return {tid: len(who) for tid, who in friends_who_listened(
        store, friends, tiles, now, window).items()}


#: How many Explore New shows. Six, and deliberately not `SECTION_SIZE`: that
#: became four in §134 as a rule about *rails on myFAM*, and Explore New is a
#: screen somebody opened on purpose rather than a rail.
EXPLORE_NEW_SIZE = 6


def rank_might_like(profile: dict[str, float], exclude: set[str],
                    damp: Optional[dict[str, float]] = None,
                    limit: int = EXPLORE_NEW_SIZE) -> list[Topic]:
    """Adjacent, not identical. Exploration.

    Serves two surfaces from one ranking: the Explore New rail on myFAM and
    the Explore New screen behind it. One ranking rather than two, so the rail
    and the page it opens cannot give a listener different answers to the same
    question - the same reason the What's next popup reuses the feed's ranking.

    Their strongest tag is deliberately suppressed. Ranking purely on affinity
    gives four sections of the same thing and a listener who only ever hears
    back what they already told you - the filter bubble, arrived at by
    accident. This section is the one that widens the bank.

    Built in tiers that top each other up rather than replace each other. A
    listener whose entire history is one tag has an empty profile the moment
    it is muted, and they are exactly who this section exists for; the earlier
    version returned nothing for them, which the tests caught.

    **It keeps the bank whatever `browse_inventory` says**, on the same
    distinction `rank_bank` draws. Explore New is off the page (`UNSHELVED`)
    and is reached only by a listener who went looking for something outside
    their taste; widening a taste is what it is for, and doing that over the
    eight startup questions - one per facet, and the facets are what this
    ranker mutes - would leave it with almost nothing to widen *into*. A
    surface somebody opened on purpose is not the app offering them filler.
    """
    damp = damp or {}
    if not profile:
        return [t for t in TOPIC_BANK if t.id not in exclude][:limit]

    # The strongest tag's whole *family* is muted, not just the tag. With two
    # levels, muting `sports-performance` on its own leaves `sports` at full
    # strength and the section quietly becomes history with a new heading -
    # the exact bubble this exists to break. Muting the facet alone has the
    # mirror problem, so it is both, together.
    top_tag = max(profile, key=lambda k: profile[k])
    top_facet = facet_of(top_tag)
    top_family = {k for k in profile if facet_of(k) == top_facet}
    muted = {k: v for k, v in profile.items() if k not in top_family}
    picks: list[Topic] = []
    taken = set(exclude)

    def add(candidates: list[tuple[float, Topic]]) -> None:
        candidates.sort(key=lambda pair: (-pair[0], pair[1].id))
        for _score, topic in candidates:
            if len(picks) >= limit:
                return
            if topic.id not in taken:
                picks.append(topic)
                taken.add(topic.id)

    # 1. Their other interests, with a nudge toward anything that also brings
    #    a tag they have never touched.
    tier = []
    for topic in TOPIC_BANK:
        if topic.id in taken:
            continue
        score = _affinity(topic, muted)
        if score <= 0:
            continue
        if any(tag not in profile for tag in topic.tags):
            score *= 1.4
        tier.append((score * damp.get(topic.id, 1.0), topic))
    add(tier)

    # 2. Bridges out of the tag they already have: keep the familiar tag, but
    #    only where it is paired with something new, so it leads somewhere.
    if len(picks) < limit:
        add([
            (float(sum(1 for tag in t.tags if tag not in profile)), t)
            for t in TOPIC_BANK
            if t.id not in taken and top_family & set(t.tags)
            and any(tag not in profile for tag in t.tags)
        ])

    # 3. Anything genuinely unseen. An empty shelf helps nobody, and a narrow
    #    listener is the one who most needs a way out of the bubble.
    if len(picks) < limit:
        add([
            (float(sum(1 for tag in t.tags if tag not in profile)), t)
            for t in TOPIC_BANK if t.id not in taken
        ])

    return picks


def rank_followers(
    store: EventStore, user_id: str, mine: set[str], exclude: set[str],
    damp: Optional[dict[str, float]] = None, limit: int = SECTION_SIZE
) -> list[Topic]:
    """Co-listener overlap: people who played what you played also played this.

    **No longer the "friends" rail**, and that is the point of the split.
    This used to fill a shelf headed "people you follow", which it was not;
    `rank_friends` reads the real graph and has that heading now. What is left
    here is the signal itself, which is a good and standard one - it is what
    tops up the post-episode popup when history alone cannot fill four tiles,
    where the question is "what next" and nothing claims these people are
    anybody's friends.
    """
    if not mine:
        return []
    by_topic = store.users_who_played(BANK_BY_ID.keys())
    neighbours: set[str] = set()
    for topic_id in mine:
        neighbours |= by_topic.get(topic_id, set())
    neighbours.discard(user_id)
    if not neighbours:
        return []
    damp = damp or {}
    scored = []
    for topic in TOPIC_BANK:
        if topic.id in exclude:
            continue
        overlap = len(by_topic.get(topic.id, set()) & neighbours)
        if overlap:
            scored.append((overlap * damp.get(topic.id, 1.0), topic))
    scored.sort(key=lambda pair: (-pair[0], pair[1].id))
    return [t for _s, t in scored[:limit]]


def build_feed(store: EventStore, user_id: str, now: Optional[float] = None,
               interests: Iterable[str] = (), circle: Iterable[str] = (),
               written=None, place: Iterable[str] = (),
               place_name: str = "", has_account: bool = False,
               floors: Optional[dict] = None, country: str = "",
               written_at=None, episode_info=None,
               authored: Iterable[dict] = (), shelves: bool = False,
               passed: Iterable[str] = (),
               own_tiles: Optional[list] = None,
               skipped: Iterable[str] = (),
               rails: Iterable[str] = ()) -> dict:
    """The whole myFAM page for one listener.

    `rails` names the rails the app asking draws (§998); empty is all of
    them, which is what every app before it is sent. A rail nobody will see
    chooses nothing: `missed` fills before Made for you, so leaving it to
    choose and dropping it afterwards would take Made for you's best tiles
    off the page altogether.

    `passed` is what Made for you showed on an earlier day and they never
    played (`EventStore.passed_over`, §747): it is not offered there again,
    ranked or topped up. A removal only, like no repeats.

    `skipped` is what it showed on an earlier open today and they never
    played, the one shown longest ago first (the owner's 12.13.26 packet
    II, `PASSED_OVER_GAP`): left off as `passed` is, so a new open shows
    new episodes - but only while there are new ones. When the rail would
    otherwise fall short of its floor, these come back, longest ago first,
    after everything else the top-up has: a removal that never empties it.

    `shelves` adds a row per chosen subject under Made for you ("More Cal
    Football", §713) to `sections`, keyed `shelf-...` and marked `shelf`.
    Off unless asked for: an installed app is sent the sections it was
    built for (the old-apps rule).

    **The order of operations** (the owner's, stated as a path): decide what
    this listener is into (`taste`, or the startup prior with nothing to go
    on); rank each personal rail on it, looking `READY_REACH` deep and putting
    the tiles whose script is already written first (`ready_first`) so the
    page holds as many instant, already-paid-for episodes as it can; and
    cross-check every tile against everything they have ever heard
    (`repeats`). A heard tile is dropped and the next-best topic takes its
    place, unless its answer moves and it has since been remade - see
    `is_repeat`. `written_at` is what makes that last case knowable.

    Sections are filled in order and never repeat a topic, so the page looks
    as wide as possible from two deliberately small inventories.

    **Nothing here generates anything, and nothing here waits on anything.**
    That is the packet's "zero queue" requirement and it is structural rather
    than fast: this function reads the event log and two caches somebody else
    refreshed in the background, ranks what it finds, and returns. There is no
    path from a page load to a model call, so there is nothing that could
    queue.

    `interests` come from the intro. They matter most on the first open, when
    "Made for you" would otherwise be empty and the honest empty-state is the
    only thing a new listener sees.

    `circle` is who counts as this listener's friends - see `rank_friends`.
    `written` is an optional `query -> bool` that says whether a tile's script
    is already in the shared cache; the two crowd rows lead with the ones that
    are, and every tile carries the answer so the interface can say so.

    `place` is the listener's own city and region as words - what
    `preferences.Location.words` returns. It reaches exactly two rails, both
    of which answer "what should I hear", and it deliberately does not reach
    Trending: that row is the world's and a per-listener thumb on it would
    give two listeners different answers to a question that claims to have
    one. It is words rather than a `Location` so this module keeps knowing
    nothing about `preferences` - the same arrangement `circle` has with
    `social`.

    `place_name` is the same location as a readable label - "Cincinnati,
    Ohio" - and it is used for one thing: the cold-start rail's local
    question, which puts the place into the *query* it offers. Separate from
    `place` because the two are genuinely different values and neither derives
    from the other: a set of match words has lost the order and the
    capitalisation a question needs, and a label is the wrong thing to match a
    headline against.

    `floors` is the fewest tiles each rail shows - `RAIL_MINIMUM` unless a
    caller says otherwise (§127). `{}` turns the top-up off, which is how a
    test asks what a rail *chose* rather than what it was filled to.

    `country` is the one input Trending takes from the listener (§134) - see
    `rank_world`. Nothing else on the page reads it.

    `episode_info` is `query -> CachedEpisode|None` at the page's length, and
    `authored` is the live cache rows the listener's circle first wrote
    (`ScriptCache.authored_by`). They are what the three crowd rails read:
    "Most played episodes today", "What your friends are listening to"
    and "What you missed last week" show cached episodes only - see
    `rank_most_played`, `rank_friends` and `rank_missed`.

    `has_account` is whether credentials are attached to this listener, and it
    decides one thing only: whether the evergreen bank is offered. See
    `browse_inventory` for the rule and the reasoning. It arrives as a bare
    bool from the request boundary for the same reason `circle` and `place`
    do - this module stays a pure query over the event log and knows nothing
    about `accounts`.

    **It defaults to False, which is the generous answer**, and that is
    deliberate: a caller that has not been taught about accounts - a test,
    `write.py`, the fixture preview - is a caller that does not know, and the
    honest reading of "we do not know" here is the cold-start one. The
    failure it avoids is the one worth avoiding: defaulting to True would
    silently take the bank away from every surface whose caller was never
    updated, and an emptier page is exactly the failure that looks like a
    design decision rather than a bug.
    """
    skipped = list(skipped)
    now = time.time() if now is None else now
    circle = [u for u in circle if u]
    events = store.for_user(user_id) if user_id else []
    profile = taste(events, now, interests)
    # What they chose, as tiles of their own and as names a story can say
    # (§695). An interest the vocabulary cannot place is still an interest.
    composed = interest_topics(interests)
    own = (list(own_tiles) if own_tiles is not None
           else composed if INTEREST_TILES_ON_RAIL else [])
    own_ids = {t.id for t in own}
    # **Made for you is ranked on what they chose and nothing else** (§705).
    # `profile` above - listening and all - is still what "What you missed"
    # and Explore New read; this rail reads `chosen_profile`.
    chosen_profile, chosen_names = chosen_taste(interests, now)
    # The subjects each chosen one sits under (§713): where the rail goes
    # when there is nothing about the subject itself.
    kin = chosen_kin(interests)
    # What the watcher holds for those subjects (§706): events lead the rail.
    watched = watched_events(interests, now)
    # **The cold start, decided by measurement rather than by a flag.**
    #
    # An empty `taste` is exactly the listener `startup.py` exists for: no
    # account, no chosen interests, nothing played. Deriving it here rather
    # than reading a "they skipped the intro" preference is the same call this
    # whole module already makes - a taste profile is a query, not a stored
    # object - and it is strictly better than a flag, because a flag cannot
    # say whether behaviour has since arrived. One play, one search or one
    # chosen interest and this is False again for good.
    #
    # **Since §705 it is "nothing chosen", whatever they have played**: the
    # rail is ranked on chosen topics alone, so a listener who follows
    # nothing has nothing to rank on and gets the prior under "Start here"
    # - never a rail headed "Made for you" that their listening ordered.
    cold = not chosen_profile and not composed
    startup_source = ""
    prior: dict[str, float] = {}
    if cold:
        prior, startup_source = startup_profile(store, now)
    played = _played_ids(events)
    # One read for the whole page. Every personalised section damps the same
    # way, so computing this per section would be the same answer four times.
    damp = fatigue(store.impression_occasions(user_id), played) if user_id else {}
    used: set[str] = set()
    picked: dict[str, list[Topic]] = {}

    # The live inventory, read once for the page. Synchronous against a cache
    # somebody else refreshed, so `build_feed` stays a pure function of the log
    # plus that cache - which is what keeps it callable in a test with no
    # network, and what makes the page instant. See `stories.py`.
    live = live_topics(now)
    # **No repeats, part one: a heard live story is never offered as itself**
    # (§136). Anywhere on the page it becomes a "what's new since you
    # listened" follow-up if it has kept being reported, or it is gone and
    # the next story takes its place - `trending_for`. Done here, before any
    # rail sees the pool, so Trending and the personal rails cannot disagree.
    heard = heard_from(store.heard(user_id)) if user_id else None
    live = trending_for(live, heard, now)
    # The same for a watched event (§706): heard, it comes back only as
    # "what's new since" once the story has kept being reported.
    why_watched = {t.id: label for t, label in watched}
    raised = trending_for([t for t, _label in watched], heard, now)
    why_watched.update({t.id: why_watched.get(t.follows, "")
                        for t in raised if t.follows})
    # What every rail below is allowed to *offer*, decided once for the page.
    # One list rather than four `live + list(TOPIC_BANK)` expressions, because
    # a rule spelled out at each call site is a rule one of them will spell
    # differently - which is §119 exactly. See `browse_inventory`.
    inventory = browse_inventory(live, has_account)
    # Everything the pool holds, cap included - what the variety cap is
    # hiding is still a tile this page can name, for Trending's own inventory
    # and for the no-repeats check below. ("What you missed" used to read it;
    # since §141 it reads nothing from the pool.)
    held_all = topics_from_stories(stories.pool().held(now), now=now)
    live_held = trending_for(held_all, heard, now)
    # **No repeats, part two.** Everything this listener has ever heard, from
    # every surface, checked against every tile this page could offer. What
    # comes back is excluded from every rail below; a startup question that
    # has been remade since they heard it is not in it. Named `mine` because
    # it replaced the played-ids set every rail already excluded.
    local_topic = local_startup_topic(place_name)
    universe = (list(known_topics(now).values()) + list(inventory)
                + list(live_held) + ([local_topic] if local_topic else [])
                + own + raised)
    mine = repeats(universe, heard, now, written_at) if heard else set()
    # And every tile they said "not interested" to (11.3 #2), the same way.
    waved_off = (not_wanted(universe, store.not_interested(user_id))
                 if user_id else set())
    mine = set(mine) | waved_off
    # A subject with an event **on this page** does not also show its
    # standing tile: the event is what is new on it. Counted after the
    # no-repeats check, from the events that can still be shown - a heard or
    # waved-off event took the standing tile with it, and the subject was
    # left with nothing (§716).
    own = _without_told(own, raised, why_watched, mine)
    # What this listener has actually said, for `rank_from_history`'s broad
    # match check. Read once for the page, like the fatigue table, and off
    # the events already in hand.
    #
    # **Since §705 it holds no word of theirs** - only the names of what
    # they follow (`chosen_taste`). Where they say they are still reaches
    # the cold start, which leads with a question about their own town; it
    # no longer reaches a rail ranked on chosen topics.
    familiar = chosen_names
    place = frozenset(w for w in place if w)
    # The second question, read once for the page and shared by every
    # listener on this deployment. See `ENGAGEMENT_WEIGHT` for which rails
    # are allowed to use it.
    engage = engagement_for(store, now)
    # Meaning and a fitted order (§131) no longer reach Made for you: both
    # are read off listening - this listener's and everybody's - and the
    # rail is ranked on chosen topics alone (§705). The post-episode grid
    # still reads them (`rank_next_up`).
    import geography

    continent = geography.listener_continent(country)
    candidates = made_for_you_candidates(inventory, live_held)
    wide = SECTION_SIZE * CANDIDATE_FACTOR
    # How deep the personal rails look for a written tile. Only deeper when
    # there is a cache to ask, so a caller with none ranks exactly as before.
    reach = READY_REACH if written is not None else wide

    # **Trending chooses first, and chooses alone** (§134, at the owner's
    # direction). "The trending section should be trending news from around
    # the world, not based on the user's algorithm ... a user's interests or
    # past listens should not affect the content of the trending section."
    #
    # It used to be filled *after* the personal rails, from whatever they had
    # left - so what Made for you took, and what this listener had played,
    # decided what the world row showed. Both were this listener's history
    # reaching a row that claims to be about everybody. Now it is ranked from
    # the live pool alone, before anything else is chosen, with nothing of
    # the listener in it but their country; the personal rails then avoid its
    # tiles, so the page still never shows one tile twice. The trade, stated:
    # on a thin pool Made for you loses live tiles to this row. It has the
    # rest of the inventory to fall back on and Trending has nothing else.
    #
    # And never the startup set or the bank - see `rank_world`. A deployment
    # with no live source has an empty Trending row that says why.
    #
    # **And never a story this listener has heard** (§136, at the owner's
    # direction): it comes back as a follow-up if the story has moved on, or
    # the next trending story takes its place. See `trending_for`.
    world_live, world_held = world_inventory(live, live_held, heard, now)
    # Not even Trending offers back a story they waved off (11.3 #2): the
    # same personal exception as a heard story above, and nothing more of
    # them reaches the world row's order.
    world_live = [t for t in world_live if t.id not in waved_off]
    world_held = [t for t in world_held if t.id not in waved_off]
    world_first = rank_world(world_live, country, world_held)
    # A follow-up's story is reserved as well, so no personal rail offers the
    # original beside the "what's new" episode about it.
    reserved = ({t.id for t in world_first}
                | {t.follows for t in world_first if t.follows})

    # Filled most-constrained first, displayed in the order the product asks
    # for. Filling in display order starves the two personal sections: the
    # generic ones draw on the whole inventory, so they claim the very topics
    # the personal ones needed and those arrive empty - which is exactly
    # backwards, since the personal sections are the point. (`most_played`
    # stopped being one of those since §125 - it now holds only what has been
    # played - but `might_like` still is, and the ordering is the same rule.)
    # What an UNSHELVED rail claimed, kept apart from `used`. See the note on
    # `most_played` below for why the difference matters.
    unshelved_held: set[str] = set()
    own_spare: list = []
    led_ids: set = set()
    kin_ids: set = set()
    kin_spare: list = []
    filler_ids: set = set()

    def chosen(topic: Topic) -> bool:
        # What `lead_with_interests` put in front, and a composed tile the
        # top-up reaches for - never every tile that says a followed name.
        return topic.id in led_ids or topic.id in own_ids

    def theirs(topic: Topic) -> bool:
        # In the top-up only: a story on the subject next door beats a tile
        # chosen for nobody, whatever the variety cap says (§713). The
        # ranking above keeps the cap, so a second interest keeps its place.
        return chosen(topic) or topic.id in kin_ids

    wanted = rails_wanted(rails)
    for key in FILL_ORDER:
        if key not in wanted and key not in UNSHELVED:
            picked[key] = []
            continue
        # Nothing they have already played, in any section. The feed's job is
        # to hand them the next episode; the crowd rows stay globally *ranked*,
        # they just stop offering back the one they finished this morning.
        seen = used | mine | reserved | unshelved_held
        if key == "from_history":
            seen = seen | set(passed) | set(skipped)
        if key == "missed":
            # Cached, listened to by others three to seven days ago, never
            # heard here, never from a live feed - and nothing from the story
            # pool or any other background inventory. `seen` so a tile
            # another rail (Trending first of all) already holds is not
            # offered twice. See `rank_missed`.
            picks = rank_missed(store, user_id, seen,
                                limit=MISSED_SECTION_SIZE, now=now,
                                episode_info=episode_info, heard=heard,
                                profile=profile)
        elif key == "from_history":
            # The one rail that draws on both inventories - today's stories
            # and the standing bank - which is what "a mix of new and cached"
            # asks for. Three of them on a cold start: the startup questions
            # lead and the other two top up behind them.
            #
            # **Only this rail gets the prior.** Each of the others would be
            # claiming something a prior cannot support - that these went past
            # you this week, that your friends played them - where this one's
            # question is "what should I hear", which is answerable for
            # somebody we know nothing about and is the whole reason the
            # startup set exists. The rest stay honestly empty.
            if cold:
                # The cold start is where a location is worth the most. It is
                # the one fact we hold about somebody we otherwise know
                # nothing about, and `startup.py` leads this rail with a
                # question about their own town when they have given one.
                picks = rank_startup(prior, seen, limit=reach,
                                     candidates=candidates,
                                     damp=damp, familiar=familiar | place,
                                     local=place,
                                     local_topic=local_topic,
                                     engage=engage, continent=continent)
            else:
                # Chosen topics alone (§705): no listening, no place, no
                # crowd, no fitted order - see `chosen_taste`.
                picks = rank_from_history(chosen_profile, seen, damp,
                                          limit=reach, candidates=candidates,
                                          familiar=familiar,
                                          continent=continent, kin=kin)
                # A story on the subject next door is theirs too (§713): it
                # is not capped out in favour of a tile chosen for nobody.
                # A story that says a followed name keeps that name's own
                # cap (§697) and is not one of these.
                kin_ids = {t.id for t in picks if _kin_tag(t, kin)
                           and not followed_name(t, familiar)}
                # Kept in the ranking's order: what the variety cap takes
                # off the rail below comes back ahead of the top-up.
                kin_spare = [t for t in picks if t.id in kin_ids]
        elif key == "followers":
            picks = rank_friends(store, circle, seen, damp, limit=wide, now=now,
                                 written=written, episode_info=episode_info,
                                 authored=authored, heard=heard)
        elif key == "might_like":
            picks = rank_might_like(profile, seen, damp, limit=wide)
        else:
            # Not damped, deliberately: this row is the same list for
            # everyone, which is what makes it the cheapest section to serve.
            #
            # **And it ignores what the unshelved rail reserved**, which is
            # the one exception to the mutual exclusion above. `might_like`
            # is not drawn on this page; it claims its picks early so the
            # *drawn* rails do not show what Explore New would show, and that
            # is a sensible rule for a rail that chooses. This row does not
            # choose - it reports what listeners actually played - so a tile
            # held back by a ranking nobody is looking at is a genuinely
            # most-played episode missing from a row whose whole job since
            # §125 is to say what was played. It still avoids `mine` and the
            # drawn rails, so no tile appears twice on the page.
            #
            # Latent until §125: this row used to top itself up from the
            # bank, so being starved here was invisible. Removing the filler
            # is what made an old coupling show.
            picks = rank_most_played(store, now, used | mine | reserved,
                                     limit=wide, written=written,
                                     episode_info=episode_info, heard=heard)
        if key == "from_history":
            # Cached first, inside what the ranking chose. The crowd rails
            # hold nothing but cached episodes.
            picks = ready_first(picks, written)
            # And what they chose in front of both (§695).
            picks, own_spare, led_ids = lead_with_interests(
                picks, own, familiar, damp, seen, reach,
                lead=INTEREST_LEAD if played else SECTION_SIZE)
            # And the watcher's events in front of those (§706).
            picks, event_ids = lead_with_events(picks, raised, seen, reach)
            led_ids = led_ids | event_ids
        if key not in RANKED_BY_LISTENS:
            picks = diversify(picks, SECTION_SIZE,
                              strict=key == "from_history",
                              keep=(chosen if key == "from_history" else None))
        if key == "from_history" and kin_ids:
            # Only the subject *next door* is capped and put last: a story
            # filed under a followed subject itself ("nfl" for an NFL
            # follower) is theirs, whatever names it says.
            own_tags = own_subject_tags(interests)
            near_ids = {t.id for t in picks + kin_spare if t.id in kin_ids
                        and _kin_tag(t, kin) not in own_tags}
            picks = related_last(picks, near_ids)
            on_rail = sum(1 for t in picks if t.id in near_ids)
            shown = {p.id for p in picks}
            spare_near = [t for t in kin_spare if t.id in near_ids
                          and t.id not in shown][:max(0, RELATED_MAX - on_rail)]
            kin_spare = [t for t in kin_spare if t.id not in near_ids
                         or t in spare_near]
        picked[key] = picks
        if key in UNSHELVED:
            unshelved_held |= {t.id for t in picks}
        else:
            used |= {t.id for t in picks}

    # The world row, as `rank_world` chose it before anything else did.
    picked["world_trending"] = world_first

    # Why it is empty, when it is. The pool's own sentence is right only when
    # the pool is empty; a pool that served perfectly well and was claimed by
    # the rail above would otherwise make this row say the live sources had
    # nothing - our own page's arrangement reported as a fact about the world,
    # which is the §89 mistake with a new way in.
    # The minimums, last, so every rail's own choice is already made and
    # nothing here can take a tile a ranking wanted. Most-constrained first:
    # the two rails the owner named first, then the rest.
    floors = RAIL_MINIMUM if floors is None else floors
    for key in ("from_history",):
        if not floors.get(key):
            continue
        on_page = {t.id for rail, tiles in picked.items()
                   if rail not in UNSHELVED for t in tiles}
        fallback = _rail_fallback(key, chosen_profile, live, live_held,
                                  inventory)
        # A top-up is chosen for nobody in particular, so a written tile is
        # the better filler by every measure. Only the head is asked about:
        # the fallback is the whole inventory, and one cache read per tile of
        # it on every short rail is a cost nothing on the page would repay.
        fallback = (ready_first(fallback[:READY_REACH], written)
                    + fallback[READY_REACH:])
        # Their own subjects before anything chosen for nobody (§695), and
        # the subject next door before that too (§713).
        fallback = own_spare + kin_spare + fallback
        extra = _fill_to_minimum(picked[key], floors[key], fallback,
                                 on_page | mine | set(passed) | set(skipped),
                                 max_per_facet=MAX_PER_FACET, keep=theirs)
        if skipped and len(picked[key]) + len(extra) < floors[key]:
            # Nothing new is left: what an earlier open today showed comes
            # back, the one shown longest ago first, rather than a short rail.
            pool = {t.id: t for t in list(candidates) + fallback}
            back = [pool[i] for i in skipped if i in pool]
            extra = extra + _fill_to_minimum(
                picked[key] + extra, floors[key], back,
                on_page | mine | set(passed), max_per_facet=MAX_PER_FACET,
                keep=theirs)
        picked[key] = picked[key] + extra
        used |= {t.id for t in extra}
        # What only filled the floor says so on its card (§713): nothing
        # under "Made for you" passes as chosen for them when it was not.
        if not cold:
            filler_ids = {t.id for t in extra
                          if t.id not in own_ids and t.id not in kin_ids}
    # **Exactly `SECTION_SIZE` on the page, never more** (§134). Every ranker
    # is asked for this many already; this is the line that makes it a fact
    # about the page rather than a habit of each ranker, so a rail added
    # later cannot show more. (No "View more" since §803.)
    for key in picked:
        picked[key] = picked[key][:SECTION_SIZE]
    world_reason = ("" if picked["world_trending"]
                    else _world_empty_reason(bool(world_live)))

    # An empty section is honest, not broken: a new listener genuinely has no
    # history and no friends, and a deployment with no live source genuinely
    # has no stories. The interface says which, rather than padding the row
    # with picks that pretend to be personal or current.
    reasons = follow_reasons(interests)

    def drawn(key: str, topic: Topic, shelf: str = "") -> dict:
        tile = topic.as_dict()
        if key == "from_history" or key.startswith(SHELF_PREFIX):
            # Why this one is here, when the answer is "you chose it" (§696).
            label = (why_watched.get(topic.id) or reasons.get(topic.id)
                     or reasons.get(followed_name(topic, familiar)))
            if label:
                tile["why"] = label
            elif topic.id in filler_ids:
                # Sent empty (§910): the card's hook keeps every line.
                tile["filler"] = FILLER_LABEL
            else:
                # Filed under the subject next to one they chose (§713).
                # On a subject's own row it is that subject's, whichever
                # interest the page-wide table names first (§716).
                # Its card names nothing (§886, the owner's 12.13.26
                # packet: "remove the 'because you follow' line"), so the
                # subject is no longer sent: an installed app drew it.
                pass
        return tile

    sections = [
        {
            "key": key,
            "title": title,
            "topics": [drawn(key, t) for t in picked[key]],
            "empty_reason": (world_reason if key == "world_trending"
                             else _empty_reason(key, bool(circle))
                             if not picked[key] else ""),
            # Whether they follow anybody, for the friends rail only: with
            # nobody followed the page draws the "Find new friends" pill in
            # place of a sentence (10.1 #2).
            **({"has_circle": bool(circle)} if key == "followers" else {}),
        }
        for key, title in SECTIONS if key in wanted
    ]
    # What ordered the first rail, said out loud. `"taste"` means this
    # listener's own behaviour and interests; `"startup"` means the prior, and
    # `startup_order` then says whether even that was a measurement of what
    # FAM plays or the declared fallback. The interface reads the first to
    # keep a generic rail from being headed "Made for you", and the second
    # distinction exists for the reason `popular_facets` already draws it: a
    # declared order and a measured one look identical on a screen.
    # **No new rails, ever** (12.1.26 packet, the owner, over a "More
    # Netflix" row: "Do not add new rails at all ever. The rails are already
    # established"). The per-topic rows of §713 are off whatever the page
    # asks; `SUBJECT_SHELVES` is the switch the tests turn.
    if shelves and SUBJECT_SHELVES and not cold:
        on_page = {t.id for tiles in picked.values() for t in tiles}
        rows = subject_shelves(interests, raised, why_watched, candidates,
                               familiar, on_page | mine | reserved, continent)
        at = next((i for i, s in enumerate(sections)
                   if s["key"] == "from_history"), -1) + 1
        for n, (subject, tiles) in enumerate(rows):
            key = SHELF_PREFIX + "-".join(subject.name.split())
            sections.insert(at + n, {
                "key": key, "title": f"More {subject.label}", "shelf": True,
                "topics": [drawn(key, t, subject.label) for t in tiles],
                "empty_reason": ""})
    return {"sections": sections, "personalised": bool(profile),
            # The one subject they keep playing and do not follow (§713):
            # asked about, never ranked on.
            "follow_ask": (listening_suggestion(events, interests, now)
                           if user_id and FOLLOW_ASKS else {}),
            # The followed teams' held games, for the strip above the rails.
            # Every one on the scoreboard, not only the pool's (§739).
            "teams": with_logos(followed_games(interests, now, held_all)),
            # The followed companies' prices beside them (§720).
            "quotes": followed_quotes(interests, now, held_all),
            "live_stories": len(live),
            "taste_source": "startup" if cold else "taste",
            "startup_order": startup_source}


#: What the top of a guest's myFAM says the page is, and what "View more"
#: says under it. See `guest_feed`.
GUEST_SAMPLE_NOTE = ("A sample of what FAM makes. Create an account and "
                     "every row here is chosen for you.")


def _guest_order() -> list[Topic]:
    """The evergreen bank dealt round-robin by facet, so every rail it fills
    is a spread of subjects rather than four of one. Deterministic: the same
    page for every guest, which is what one shared script per tile is for."""
    by_facet: dict[str, list[Topic]] = {}
    for topic in TOPIC_BANK:
        facet = facet_of(topic.tags[0]) if topic.tags else ""
        by_facet.setdefault(facet, []).append(topic)
    order: list[Topic] = []
    queues = [by_facet[f] for f in sorted(by_facet)]
    while any(queues):
        for queue in queues:
            if queue:
                order.append(queue.pop(0))
    return order


def guest_feed() -> dict:
    """The whole myFAM page for a listener with no account: **the evergreen
    bank and nothing else, across every rail** (at the owner's direction).

    A guest is somebody deciding whether FAM is worth an account, so they are
    shown what the app looks like when it is full rather than one row of
    content and four empty sentences. Every rail is drawn, with the bank dealt
    across them so no tile appears twice while the bank lasts.

    **It costs nothing, and nothing here can cause a cost.** No event log is
    read (a guest has none), no live pool, no story sweep and no prefetch - the
    endpoint schedules none of them for a guest - and a tap on one of these
    tiles plays only an episode whose audio is already kept (`/api/audio`
    refuses a guest's browse tap otherwise and offers an account instead). So
    a guest can never be the reason a script is written or RunPod is woken.

    `sample` says the page is the bank rather than a ranking, so the interface
    can say so instead of heading a sample "Made for you" as though it had
    been chosen. The rail headings are kept, because showing what each rail
    *is* is the point of the page.
    """
    order = _guest_order()
    per = guest_rail_size(len(order))
    sections = []
    for i, (key, title) in enumerate(SECTIONS):
        tiles = order[i * per:(i + 1) * per]
        if not tiles:
            # More rails than the bank has tiles for: start again rather than
            # draw an empty row on a page whose whole job is looking full.
            start = (i * per) % max(1, len(order))
            tiles = (order[start:] + order[:start])[:per]
        sections.append({"key": key, "title": title,
                         "topics": [t.as_dict() for t in tiles],
                         "empty_reason": ""})
    return {"sections": sections, "personalised": False, "live_stories": 0,
            "taste_source": "sample", "startup_order": "",
            "sample": True, "sample_note": GUEST_SAMPLE_NOTE}


def guest_rail_size(bank: Optional[int] = None) -> int:
    """How many tiles each rail of a guest's page holds: `SECTION_SIZE`,
    unless the bank cannot give every rail that many without a tile on two
    rails (§803: eight a rail is forty, and the bank is ~28). Then the bank
    dealt evenly - a guest is shown nothing twice - and never under four."""
    bank = len(_guest_order()) if bank is None else bank
    return max(4, min(SECTION_SIZE, bank // max(1, len(SECTIONS))))


def guest_section(key: str) -> dict:
    """One rail of `guest_feed` at full length, for an installed client's
    "View more" (`rule:old-clients`; the page has none since §803): the
    rail's own tiles first, then the rest of the bank in the same deal."""
    if key not in dict(SECTIONS):
        raise KeyError(key)
    feed = {s["key"]: s for s in guest_feed()["sections"]}
    head = feed[key]["topics"]
    ids = {t["id"] for t in head}
    rest = [t.as_dict() for t in _guest_order() if t.id not in ids]
    return {"key": key, "title": dict(SECTIONS)[key],
            "topics": (head + rest)[:FULL_SECTION_SIZE],
            "empty_reason": "", "sample": True,
            "sample_note": GUEST_SAMPLE_NOTE}


#: A DailyFAM playlist for a listener with no account, so the tab shows what a
#: mix is rather than only a wall. Bank topics only, for the same reason as
#: `guest_feed`: a tap plays only kept audio and never writes anything.
GUEST_SAMPLE_MIX = ("Example: Morning commute",
                    ("fed-next-move", "ai-agents", "sleep-science",
                     "the-trade"))


#: How many tiles a full-screen section shows. The bank is ~28 topics, so
#: this is "all of it, in this section's order" rather than a page size -
#: there is no second page to fetch and nothing new to generate to fill one.
FULL_SECTION_SIZE = 40


#: How many tiles "View more" shows at once (§165, the 28/09 packet), with a
#: refresh that deals the next page of the same ranking. Sixteen since the
#: owner's 10.31 notebook asked for more on that screen; it was eight.
VIEW_MORE_PAGE = 16


def page_section(body: dict, seen: Iterable[str] = (),
                 size: int = VIEW_MORE_PAGE, wrap: bool = True) -> dict:
    """One page of a full section: the first `size` tiles not in `seen`.

    The 28/09 packet: "View more" should show the eight episodes available
    and a button that replaces them with eight new ones eligible for the
    same rail. **New ones, of the same ranking** - the refresh is a second
    page of one list rather than a second list, so a rail and the screen
    behind it still cannot disagree about what is best, and "new" means "not
    already shown on this screen" rather than whatever a re-rank happens to
    move up.

    When everything eligible has been shown it **starts again from the top**
    and says so (`wrapped`), rather than returning an empty screen - an
    empty page is the one answer to "show me something else" that reads as
    broken. `more` says whether the next refresh has anything new to deal.

    `size` 0 returns the whole list, as the screen did before this existed.

    `wrap=False` (Made for you's cycle, §286) never starts again: once
    everything has been shown the page is empty and says `caught_up`, and the
    screen says "You're all caught up" instead of dealing the first eight
    again.
    """
    topics = list(body.get("topics") or [])
    body["total"] = len(topics)
    body["caught_up"] = False
    if size <= 0:
        body.update(page_size=0, more=False, wrapped=False)
        return body
    seen = {s for s in seen if s}
    fresh = [t for t in topics if t.get("id") not in seen]
    wrapped = bool(topics) and not fresh and wrap
    if wrapped:
        fresh = topics
    # Only a cycle is ever caught up; an empty rail that wraps is just empty.
    body["caught_up"] = not wrap and not fresh
    page = fresh[:size]
    body["topics"] = page
    body["page_size"] = size
    body["more"] = len(fresh) > len(page)
    body["wrapped"] = wrapped
    if "groups" in body:
        shown = {t.get("id") for t in page}
        body["groups"] = [
            dict(g, topics=[t for t in g["topics"] if t.get("id") in shown])
            for g in body["groups"]
            if any(t.get("id") in shown for t in g["topics"])]
    if "ready" in body:
        body["ready"] = sum(1 for t in page if t.get("cached"))
    return body


def build_section(store: EventStore, user_id: str, key: str,
                  now: Optional[float] = None,
                  interests: Iterable[str] = (), circle: Iterable[str] = (),
                  written=None, place: Iterable[str] = (),
                  place_name: str = "", has_account: bool = False,
                  floors: Optional[dict] = None, country: str = "",
                  written_at=None, episode_info=None,
                  authored: Iterable[dict] = (),
                  own_tiles: Optional[list] = None) -> dict:
    """One myFAM section, at full length, in the same order the rail used.

    The rail shows six and the screen behind it shows the rest **of the same
    ranking**. One ranker, two views - the rule Explore New already follows,
    for the same reason: a rail and the surface it opens must not give a
    listener two different answers to one question.

    Nothing here generates anything. It reorders a fixed bank, exactly as
    `build_feed` does, which is what makes "view more" free.

    **Every thumb the rail applies has to be applied here too**, and one of
    them was not: `familiar_words` never reached this function, so a live
    story damped by `BROAD_MATCH_PENALTY` on the rail was undamped on the
    screen behind it. Silent, because both orderings look plausible - which
    is exactly why the one rule above is worth enforcing by construction
    rather than by care. `place` and `place_name` are here from the start for
    the same reason.

    `has_account` is on that list too, and it is the one with teeth: this
    screen and the rail it opens must draw from the same inventory, or "View
    more" would hand a listener the twenty-eight standing explainers the rail
    had just decided they should not be shown. See `browse_inventory`.
    """
    if key not in dict(SECTIONS):
        raise KeyError(key)
    now = time.time() if now is None else now
    circle = [u for u in circle if u]
    events = store.for_user(user_id) if user_id else []
    profile = taste(events, now, interests)
    # **The cold start, decided by measurement rather than by a flag.**
    #
    # An empty `taste` is exactly the listener `startup.py` exists for: no
    # account, no chosen interests, nothing played. Deriving it here rather
    # than reading a "they skipped the intro" preference is the same call this
    # whole module already makes - a taste profile is a query, not a stored
    # object - and it is strictly better than a flag, because a flag cannot
    # say whether behaviour has since arrived. One play, one search or one
    # chosen interest and this is False again for good.
    composed = interest_topics(interests) if key == "from_history" else []
    own = (list(own_tiles) if own_tiles is not None and key == "from_history"
           else composed if INTEREST_TILES_ON_RAIL else [])
    # Made for you reads what they chose and nothing else (§705), here as on
    # the rail; every other section keeps `profile`.
    chosen_profile, chosen_names = chosen_taste(interests, now)
    made_for_you = key == "from_history"
    watched = watched_events(interests, now) if made_for_you else []
    cold = (not chosen_profile and not composed) if made_for_you else not profile
    damp = (fatigue(store.impression_occasions(user_id), _played_ids(events))
            if user_id else {})
    # The same two reads the rail does, for the same two thumbs. See the note
    # in the docstring about why their absence here was invisible.
    place = frozenset(w for w in place if w)
    familiar = chosen_names
    engage = engagement_for(store, now)
    limit = FULL_SECTION_SIZE
    live = live_topics(now)
    # The same no-repeats pass as the rail, in the same place, or "View more"
    # would offer back the story the rail had just replaced (§136).
    heard = heard_from(store.heard(user_id)) if user_id else None
    live = trending_for(live, heard, now)
    # The rail's own treatment of the watcher's events (§706).
    raised = trending_for([t for t, _label in watched], heard, now)
    why_watched = {t.id: label for t, label in watched}
    why_watched.update({t.id: why_watched.get(t.follows, "")
                        for t in raised if t.follows})
    # The rail's inventory, on the rail's rule. See the docstring.
    inventory = browse_inventory(live, has_account)
    # The same no-repeats check as the rail, or "View more" would offer back
    # the episode the rail had just dropped for being heard.
    live_held = trending_for(
        topics_from_stories(stories.pool().held(now), now=now), heard, now)
    local_topic = local_startup_topic(place_name)
    universe = (list(known_topics(now).values()) + list(inventory)
                + list(live_held) + ([local_topic] if local_topic else [])
                + own + raised)
    mine = repeats(universe, heard, now, written_at) if heard else set()
    # And every tile they said "not interested" to (11.3 #2), the same way.
    waved_off = (not_wanted(universe, store.not_interested(user_id))
                 if user_id else set())
    mine = set(mine) | waved_off
    own = _without_told(own, raised, why_watched, mine)
    # `exclude` is what they have already played, and *not* the other
    # sections' picks. On the page the sections take turns so no tile appears
    # twice; here there is only one section, and hiding its best tiles because
    # a different rail happened to claim them would make "view more" show
    # less.
    if key == "from_history":
        # The cold start is honoured here too, and it has to be: this screen's
        # one rule is that it is the rail's own ranking at full length, so a
        # startup rail whose "View more" ran the ordinary ranker would open on
        # the empty list the rail was built to avoid - two different answers to
        # one question, which is the thing this function exists not to do.
        import geography

        continent = geography.listener_continent(country)
        candidates = made_for_you_candidates(inventory, live_held)
        if cold:
            prior, _order = startup_profile(store, now)
            picks = rank_startup(prior, mine, limit=limit,
                                 candidates=candidates, damp=damp,
                                 familiar=familiar | place, local=place,
                                 local_topic=local_topic,
                                 engage=engage, continent=continent)
        else:
            # The rail's own inputs - chosen topics alone (§705) - or this
            # screen would be a different ranking from the rail that
            # opened it.
            picks = rank_from_history(
                chosen_profile, mine, damp, limit=limit,
                candidates=candidates, familiar=familiar,
                continent=continent, kin=chosen_kin(interests))
    elif key == "might_like":
        picks = rank_might_like(profile, mine, damp, limit=limit)
    elif key == "missed":
        # Its own ranking, at full length - see `rank_missed`.
        picks = rank_missed(store, user_id, mine, limit=limit, now=now,
                            episode_info=episode_info, heard=heard,
                            profile=profile)
    elif key == "followers":
        picks = rank_friends(store, circle, mine, damp, limit=limit, now=now,
                             written=written, episode_info=episode_info,
                             authored=authored, heard=heard)
    elif key == "world_trending":
        # The rail's own ranker at full length, and like the rail it takes
        # nothing of the listener but their country - not even what they have
        # played (§134). Grouped by where each story is trending (§135): the
        # screen is the whole of Trending, worldwide and region by region.
        world_live, world_held = world_inventory(live, live_held, heard, now)
        world_live = [t for t in world_live if t.id not in waved_off]
        world_held = [t for t in world_held if t.id not in waved_off]
        groups = trending_groups(world_live, country, world_held)
        picks = [t for g in groups for t in g["topics"]][:limit]
    else:
        picks = rank_most_played(store, now, mine, limit=limit, written=written,
                                 episode_info=episode_info, heard=heard)
    # The same variety rule the rail uses, at the same ratio. A screen showing
    # forty tiles can carry more of one subject than a row showing six, and a
    # cap that did not scale would make "view more" a different ranking from
    # the rail it opened - which is the one thing this screen must not be.
    cap = MAX_PER_FACET * (limit // SECTION_SIZE or 1)
    chosen = None
    if key == "from_history":
        # The rail's own lead, at full length: every chosen subject's tile,
        # where the rail had room for `INTEREST_LEAD` (§695).
        picks, spare, led_ids = lead_with_interests(
            picks, own, familiar, damp, mine, limit)
        own_ids = {t.id for t in own}
        led = [t for t in picks if t.id in led_ids]
        picks = (led + spare
                 + [t for t in picks if t.id not in led_ids])[:limit]
        picks, event_ids = lead_with_events(picks, raised, mine, limit)
        led_ids = led_ids | event_ids

        def chosen(topic: Topic) -> bool:
            return topic.id in led_ids or topic.id in own_ids
    if key != "world_trending" and key not in RANKED_BY_LISTENS:
        picks = diversify(picks, limit, max_per_facet=cap,
                          strict=key == "from_history", keep=chosen)
    # "View more" never shows fewer than the rail it opened (§127).
    floors = RAIL_MINIMUM if floors is None else floors
    if floors.get(key):
        picks = picks + _fill_to_minimum(
            picks, floors[key],
            _rail_fallback(key, chosen_profile if made_for_you else profile,
                           live, live_held, inventory), mine,
            max_per_facet=cap if key == "from_history" else 0)
    section = {
        "key": key,
        "title": dict(SECTIONS)[key],
        "topics": [t.as_dict() for t in picks],
        "empty_reason": _empty_reason(key, bool(circle)) if not picks else "",
        "personalised": bool(profile),
        "taste_source": "startup" if cold else "taste",
    }
    if key == "world_trending":
        # The same tiles as `topics`, in the same order, under the geography
        # they are trending in. A client that ignores this still gets the
        # whole list; one that reads it draws a heading per place.
        shown = {t.id for t in picks}
        section["groups"] = [
            {"key": g["key"], "label": g["label"], "yours": g["yours"],
             "topics": [t.as_dict() for t in g["topics"] if t.id in shown]}
            for g in groups if any(t.id in shown for t in g["topics"])]
    return section


#: `query -> category-tree node` for a live story whose episode is written,
#: or None for no such source (§209). Set by the server
#: (`app._written_category_probe`); a caller with none - a test, a tool -
#: ranks on the composer's tags exactly as before.
_WRITTEN_CATEGORY = None


def set_written_category(probe) -> None:
    """Where a written episode's category is read from (§209). `None`
    turns it off. The probe must be cheap and must never raise or call a
    model: it is on the browse path."""
    global _WRITTEN_CATEGORY
    _WRITTEN_CATEGORY = probe


def _written_node(query: str) -> str:
    probe = _WRITTEN_CATEGORY
    if probe is None or not query:
        return ""
    try:
        return probe(query) or ""
    except Exception:  # noqa: BLE001 - a category never takes the page away
        log.exception("could not read a written episode's category")
        return ""


def topics_from_stories(rows, limit: int = 0, now: Optional[float] = None) -> list:
    """Turn live stories into tiles, loudest first.

    The one conversion between the two inventories, so everything downstream -
    fatigue, impressions, `facets_only`, the "view more" screen, the
    post-episode popup - works on stories without knowing they exist. A second
    tile type would have meant a second branch in each of those, which is
    six places to forget.

    Tags come from the story, which got them from the same keyword map the
    bank uses. `freshness` is `Story.push()` frozen at the moment the feed was
    built: the rankers need it as a number and must not each re-derive it from
    a clock, or two rails on one page could disagree about how hot something
    is.
    """
    now = time.time() if now is None else now
    tiles = []
    for story in rows:
        tags = tuple(story.tags) or tags_for_text(f"{story.subject} {story.query}")
        category = getattr(story, "category", "") or ""
        # **A written story is ranked as what its episode turned out to be
        # about** (§209). The composer filed it from headlines before any
        # research; once the writer has named its category, that decides the
        # tile's picture and - for news - its tags, so Made for you, the
        # variety cap and the logged play all agree. A game or a market move
        # keeps the tags its provider filed it under (§187); the category
        # decides only its picture, the rule `stories._story_from` keeps.
        written = _written_node(story.query)
        if written:
            if getattr(story, "domain", stories.ATTENTION) == stories.ATTENTION:
                text = f"{story.title} {story.angle} {story.query}"
                # The composer's node goes with its guess, and so does any
                # level only it implied - "mixed martial arts" under the same
                # facet as the writer's "boxing" would otherwise still be
                # scored. Its facet and what the writer's branch shares stay.
                if category and category != written:
                    keep = set(stories.category_tags(written, text))
                    gone = ({category} | set(category_tree().ancestors(category))
                            ) - keep - FACETS
                    tags = tuple(t for t in tags if t not in gone)
                tags = stories.refine_tags(tags, written, text)
            category = written
        tiles.append(Topic(
            id=story.id,
            title=story.title,
            # A story's standing description *is* its angle - it has no other -
            # so both carry it. `subtitle` is what every existing surface
            # already reads; `angle` is what says this one is about today.
            subtitle=story.angle,
            query=story.query,
            tags=tags,
            icon=_icon_for_tags(tags),
            angle=story.angle,
            category=category,
            source=story.source,
            freshness=story.push(now),
            countries=tuple(getattr(story, "countries", ()) or ()),
            coverage=int(getattr(story, "coverage", 0) or 0),
            geo_scope=getattr(story, "geo_scope", "") or "",
            geo_key=getattr(story, "geo_key", "") or "",
            geo=getattr(story, "geo", "") or "",
            live_line=getattr(story, "live_line", "") or "",
            live_status=getattr(story, "live_status", "") or "",
            live_as_of=float(getattr(story, "live_as_of", 0.0) or 0.0),
            starts_at=float(getattr(story, "starts_at", 0.0) or 0.0),
            last_seen=float(getattr(story, "last_seen", 0.0) or 0.0),
            domain=getattr(story, "domain", "") or "",
            minor_league=bool(getattr(story, "minor_league", False)),
            subject=getattr(story, "subject", "") or "",
        ))
    return tiles[:limit] if limit else tiles


def world_inventory(live: list, live_held: list, heard: Optional["Heard"],
                    now: float) -> tuple:
    """What Trending ranks: the trending bank's edition, and nothing else.

    §139, at the owner's direction: **Trending is fuelled by GNews and the
    live pool is Made for you's.** The two inventories do not cross. With the
    bank on, the row - rail and "View more" alike, through this one function
    so the two cannot disagree - is the current edition, and with no edition
    (no key, the first build still running, a failed build) it is **empty and
    says why** (`trending_bank.empty_reason`). It never falls back to the
    pool: a Trending row quietly filled from GDELT, BALLDONTLIE, Tiingo and
    Polymarket would look exactly like one built from GNews, which is the
    silent fallback this project keeps paying for.

    Only `TRENDING_BANK=0` puts the pool back on this row, as it was before
    the bank existed.

    `live` and `live_held` are the pool's, already through `trending_for`;
    the bank's tiles go through it here, so a heard story is a follow-up or
    gone on this row as on every other.
    """
    import trending_bank
    from config import settings

    if not settings.trending_bank:
        return live, live_held
    bank = trending_bank.stories_now(now)
    return trending_for(topics_from_stories(bank, now=now), heard, now), []


def live_topics(now: Optional[float] = None) -> list:
    """The story pool as tiles. Synchronous, and that is the whole design.

    `build_feed` stays a pure function of the event log plus two caches
    somebody else refreshed, which is what keeps the ranker callable in a test
    with no network - and what keeps the browse page instant, because nothing
    on this path can wait on an upstream. See `stories.py` for why the pool is
    global and refreshed in the background.
    """
    return topics_from_stories(stories.pool().live(now), now=now)


def trending_score(tile, country: str = "", peak_coverage: int = 0) -> float:
    """How trending one tile is, for the listener's country. The Trending order.

    Three things and nothing else (§134, extended by §135):

    * **Push** - `Topic.freshness`, the story's own measured strength
      weighted by domain and decayed by age.
    * **Coverage** - how many outlets are running it, log-scaled against the
      most-covered story on offer (`COVERAGE_WEIGHT`). This is "popularity
      on trending news", and it is measured across every source:
      `stories.corroborate` lends a game or a market the coverage of the
      news story it matches.
    * **Country** - the share of that coverage from the listener's own
      country (`COUNTRY_WEIGHT`). A boost, never a filter.
    """
    import math

    want = stories.normalise_country(country)
    share = next((float(v) for name, v in getattr(tile, "countries", ())
                  if name == want), 0.0) if want else 0.0
    covered = int(getattr(tile, "coverage", 0) or 0)
    heat = (math.log1p(covered) / math.log1p(peak_coverage)
            if covered and peak_coverage else 0.0)
    return (float(tile.freshness) * (1.0 + COVERAGE_WEIGHT * heat)
            * (1.0 + COUNTRY_WEIGHT * share))


def _ranked_trending(tiles: list, country: str, peak: int) -> list:
    # Pool order breaks ties - the pool's own loudest-first order - so a tie
    # never falls through to an id sort, an order nobody chose.
    return [t for _s, _i, t in sorted(
        ((-trending_score(t, country, peak), i, t) for i, t in enumerate(tiles)),
        key=lambda row: row[:2])]


#: How long a story has to have kept being reported after a listener heard
#: it before a follow-up is offered. Six hours: less and "what's new" is the
#: same wire copy re-filed; a story still running half a day later has moved.
FOLLOWUP_AFTER = 6 * 3600.0


def followup_for(tile: Topic, since: float) -> Topic:
    """The same story, asked again for what has happened since `since`.

    A different question, so a different episode and a different cache key -
    and researched on the tap like every live tile, so the new information is
    retrieved rather than assumed. The date is in the question because it is
    what the writer needs to know to skip what the listener already heard; it
    also means everybody who heard the story on the same day shares one
    follow-up script. Every other field is the story's, so it ranks and is
    placed exactly where the story would have been.
    """
    when = time.strftime("%B %d", time.gmtime(since)).replace(" 0", " ")
    subject = tile.title.rstrip(" ?.!")
    return replace(
        tile,
        id=f"{tile.id}-new"[:64],
        query=f"What's new with {subject} since {when}?",
        angle="What has changed since you last listened",
        subtitle="What has changed since you last listened",
        follows=tile.id,
    )


def trending_for(tiles: Iterable[Topic], heard: Optional[Heard],
                 now: float) -> list:
    """The trending inventory with this listener's heard stories dealt with.

    Every tile comes back as one of three things, in its own position:

    * **itself**, if they have not heard it;
    * **a follow-up** (`followup_for`) if they have, and the story has kept
      being reported for `FOLLOWUP_AFTER` since - directly related, with new
      information;
    * **nothing**, otherwise - so the next trending story moves up into its
      place in `rank_world`.

    A heard follow-up counts as hearing the story, so the next follow-up is
    dated from it and needs fresh coverage after *that*. This is the one
    input Trending takes from a listener's history, and it decides only
    whether an episode would be a repeat: the order is still popularity and
    country alone (§134).
    """
    tiles = list(tiles)
    if heard is None:
        return tiles
    out = []
    for tile in tiles:
        last = max(heard.last(tile), heard.by_id.get(f"{tile.id}-new"[:64], 0.0))
        if not last:
            out.append(tile)
        elif (tile.freshness > 0 and tile.last_seen - last >= FOLLOWUP_AFTER):
            out.append(followup_for(tile, last))
    return out


def rank_world(live: list, country: str = "", held: Iterable = (),
               limit: int = SECTION_SIZE) -> list:
    """The Trending rail: the world's loudest stories, and nothing about you.

    §134, at the owner's direction, and the rule is narrow on purpose:
    **popularity, and the listener's country, and nothing else.** Not their
    taste, not their interests, not what they have played, not fatigue, not
    engagement, not the learned order - every one of those is "the user's
    algorithm", and this row is the one on the page that is not theirs.

    * **Popularity** is `trending_score` - push, times how widely the press
      is running it (§135), times the share of that from their country.
    * **Geography** (§135): up to `WORLD_LOCAL_SLOTS` places go to what is
      trending in the listener's own part of the world
      (`geography.matches`), and the rest to the most popular stories
      anywhere. Then the row is shown in popularity order, each card saying
      where it is trending.
    * **Variety** is one tile per facet (`WORLD_MAX_PER_FACET`), topped back
      up from what the cap passed over when the pool is all one subject.

    `held` is what the pool's own variety cap is hiding - live, composed and
    free - and is used only when `live` cannot fill the row.

    **Never the startup set or the evergreen bank.** "The trending section
    of myFAM should never show the dummy data episodes" - both are
    inventories FAM wrote, not stories the world is reading, so a pool that
    cannot fill four leaves the row short, and an empty pool leaves it empty
    with a sentence saying why (`_world_empty_reason`).
    """
    import geography

    live = list(live)
    held = [t for t in held if t.id not in {x.id for x in live}]
    peak = max((int(getattr(t, "coverage", 0) or 0) for t in live + held),
               default=0)
    order = _ranked_trending(live, country, peak)

    local_slots = min(WORLD_LOCAL_SLOTS, limit // 2) if country else 0
    mine = [t for t in order
            if geography.matches(getattr(t, "geo_scope", ""),
                                 getattr(t, "geo_key", ""), country)]
    rows = diversify(mine, min(local_slots, len(mine)),
                     max_per_facet=WORLD_MAX_PER_FACET) if local_slots and mine else []
    taken = {t.id for t in rows}
    rows += diversify([t for t in order if t.id not in taken],
                      limit - len(rows), max_per_facet=WORLD_MAX_PER_FACET)
    # Shown most popular first, wherever it is trending - the local places
    # are a reservation, not a position at the front.
    position = {t.id: i for i, t in enumerate(order)}
    rows.sort(key=lambda t: position[t.id])
    # **Live first, and held only to fill** - what the docstring promises.
    # The pool's variety cap is what keeps a story out of `live`, so letting a
    # held one outrank a live one would undo that cap on the one row that
    # reads the pool most directly.
    if len(rows) < limit:
        have = {t.id for t in rows}
        rows += [t for t in _ranked_trending(held, country, peak)
                 if t.id not in have][:limit - len(rows)]
    return rows


def trending_groups(live: list, country: str = "", held: Iterable = (),
                    limit: int = 0) -> list:
    """Every trending story, by the continent it is trending on. "View more"
    (§135; by continent since the 9.29 packet).

    `[{"key", "label", "topics"}]`: **Worldwide** first - a story whose
    coverage no one continent owns - then the listener's own continent, then
    every other continent with something trending, busiest first. Within a
    group, `trending_score` order. No Antarctica. The card itself no longer
    says where (the 9.29 packet took the country pill off), so the heading
    is the only place a listener reads it.

    The owner's aim, not yet reachable and so not enforced: once GNews is
    used at scale, at least four episodes on every continent. An edition is
    ten stories twice a day, so today a continent with nothing trending is
    simply absent rather than padded.
    """
    import geography

    live = list(live)
    everything = live + [t for t in held if t.id not in {x.id for x in live}]
    peak = max((int(getattr(t, "coverage", 0) or 0) for t in everything),
               default=0)
    groups: dict = {}
    for tile in _ranked_trending(everything, country, peak):
        group = geography.continent_for(
            getattr(tile, "geo_scope", "") or geography.WORLD,
            getattr(tile, "geo_key", "") or geography.WORLD,
            getattr(tile, "countries", ()) or ())
        groups.setdefault(group, []).append(tile)

    mine = geography.listener_continent(country)

    def order(key: str) -> tuple:
        if key == geography.WORLD:
            return (0, 0.0, key)
        if key == mine:
            return (1, 0.0, key)
        busy = sum(trending_score(t, country, peak) for t in groups[key])
        return (2, -busy, key)

    out = []
    for key in sorted(groups, key=order):
        tiles = groups[key][:limit] if limit else groups[key]
        out.append({"key": key, "label": geography.CONTINENT_LABELS.get(key, key),
                    "yours": key == mine and key != geography.WORLD,
                    "topics": tiles})
    return out


def _rail_fallback(key: str, profile: dict, live: list, live_held: list,
                   inventory: list) -> list:
    """What a rail is topped up from when its own ranking came up short.

    Ordered, best source first, and every source is a real tile that plays a
    real episode - never a placeholder.

    * **Trending**: the live pool, then what the pool's variety cap is
      holding, and nothing else. It used to fall through to the startup set
      and the bank; the owner has ruled both off that row (§134).
    * **Made for you**: this listener's own inventory in affinity order,
      then the rest of the tiles FAM has.
    * **What you missed last week** is not topped up since §141 - every
      source here is an inventory of mostly unwritten tiles, and that rail
      holds cached episodes only.
    * **Most played episodes today** is no longer topped up at all
      (§134) - a tile nobody played under a heading that says it was played
      is making one up.

    The bank is always last, and for an account it is the one place it can
    now appear on a rail that chooses (`browse_inventory`): the owner's
    minimum outranks §125's rule on the day the other inventories run out.
    """
    def by_affinity(topics: list) -> list:
        if not profile:
            return list(topics)
        scored = [(_affinity(t, profile), i, t) for i, t in enumerate(topics)]
        scored.sort(key=lambda row: (-row[0], row[1]))
        return [t for _s, _i, t in scored]

    if key == "world_trending":
        # Live stories only, and never the startup set or the bank (§134):
        # "the trending section of myFAM should never show the dummy data
        # episodes". Nothing calls this for Trending today - it is not in
        # `RAIL_MINIMUM` - and this answer is what makes that safe to change.
        return list(live) + list(live_held)
    # **No live story in a top-up** (§155). A top-up is chosen for nobody in
    # particular, and a live story chosen for nobody in particular is exactly
    # the Division II fixture the owner reported: every live story that could
    # be relevant to this listener was already offered by the ranking, which
    # looks `READY_REACH` deep, so what is left of the pool is what the
    # ranking turned down. The evergreen tiles are broad on purpose and are
    # the right filler.
    standing = [t for t in inventory if not _is_live_story(t)]
    return (by_affinity(standing)
            + by_affinity(list(STARTUP_TOPICS) + list(TOPIC_BANK)))


def _fill_to_minimum(picked: list, minimum: int, candidates: list,
                     exclude: set, max_per_facet: int = 0, keep=None) -> list:
    """The tiles to append so `picked` reaches `minimum`, and no more.

    Never a tile already on the rail, already on another rail (`exclude`
    carries those) or already played. Returns only the additions, so the
    caller keeps the rail's own picks exactly where the ranking put them.
    """
    need = minimum - len(picked)
    if need <= 0:
        return []
    have = {t.id for t in picked} | set(exclude)
    counts: dict = {}
    for topic in picked:
        for facet in _tile_variety_facets(topic):
            counts[facet] = counts.get(facet, 0) + 1
    out: list = []
    for topic in candidates:
        if topic.id in have:
            continue
        facets = _tile_variety_facets(topic)
        # `max_per_facet` is the rail's own variety cap (§187): a top-up
        # that broke it would put back exactly the sameness it exists for.
        if (max_per_facet and not (keep is not None and keep(topic))
                and any(counts.get(f, 0) >= max_per_facet for f in facets)):
            continue
        have.add(topic.id)
        for facet in facets:
            counts[facet] = counts.get(facet, 0) + 1
        out.append(topic)
        if len(out) >= need:
            break
    return out


def diversify(topics: list, limit: int = SECTION_SIZE,
              max_per_facet: int = MAX_PER_FACET, strict: bool = False,
              keep=None) -> list:
    """Cap how much of one rail one subject may have. The variety rule.

    Facets rather than tags, because the thing a listener notices is four
    tiles about sport and not four tiles that happen to share
    `sports-business`. Order is otherwise preserved exactly, so this is a
    filter on a ranking and never a re-ranking: the best tile is always still
    first.

    It tops up rather than returning short. If capping leaves fewer than
    `limit`, the tiles it passed over come back in their original order -
    a half-empty rail is a worse outcome than a slightly samey one, and the
    listener reads the first one as broken.

    **`strict` never gives way** (§187, Made for you, at the owner's
    direction: "There should absolutely be variety in episodes in someone's
    made for you"). What it passes over is dropped, and the rail's floor
    tops it up from other headings instead (`_fill_to_minimum` with the same
    cap) - so a rail of four can never be four tiles of one subject.

    `keep` says which tiles the cap never drops (§695): the ones about a
    subject the listener **chose**, which `lead_with_interests` has already
    held to its own cap per subject. They still count against their
    heading, so nothing unchosen rides in behind them.
    """
    kept: list = []
    spare: list = []
    counts: dict[str, int] = {}
    for topic in topics:
        if keep is not None and keep(topic):
            for facet in _tile_variety_facets(topic):
                counts[facet] = counts.get(facet, 0) + 1
            kept.append(topic)
            if len(kept) >= limit:
                return kept
            continue
        # **`topic.tags` and deliberately not `topic_tags`.** This caps how
        # many tiles of one *heading* a rail shows, and `facet_of` returns an
        # unknown tag unchanged - so a grown category would come through as a
        # facet of its own, every tile would land in a bucket nobody else is
        # in, and the cap would silently stop binding. The join belongs where
        # a tile is scored against a listener; this is a rule about the shape
        # of the row and the eight headings are the right vocabulary for it.
        facets = _tile_variety_facets(topic)
        if any(counts.get(f, 0) >= max_per_facet for f in facets):
            spare.append(topic)
            continue
        for facet in facets:
            counts[facet] = counts.get(facet, 0) + 1
        kept.append(topic)
        if len(kept) >= limit:
            return kept
    if strict:
        return kept
    return (kept + spare)[:limit]


def _tile_variety_facets(topic) -> set:
    """What one tile counts against in `diversify`'s cap."""
    return {facet_of(tag) for tag in topic.tags} or {"other"}


def topics_from_trending(items, limit: int = SECTION_SIZE) -> list:
    """Turn world-trending subjects into tiles.

    Tags are derived from the question with the same keyword map the bank
    uses, so a trending tile is legible to the rest of the feed's machinery -
    fatigue, impressions, `facets_only` - without needing a second vocabulary.

    The subtitle is the source's `why_now`. It is shown and never spoken, and
    nothing downstream treats it as evidence: tapping the tile runs the
    ordinary pipeline, which researches the question from scratch. That is
    what stops a stale blurb becoming a stale episode.
    """
    tiles = []
    for item in items:
        tags = tuple(item.tags) or tags_for_text(f"{item.subject} {item.query}")
        tiles.append(Topic(
            id=item.id,
            title=item.subject[:1].upper() + item.subject[1:],
            subtitle=item.why_now,
            query=item.query,
            tags=tags,
            icon=_icon_for_tags(tags),
        ))
    return tiles[:limit]


def tags_for_id(topic_id: str, text: str = "") -> tuple[str, ...]:
    """The tags to log against an interaction with `topic_id`.

    Four places to look, in order: the evergreen bank, the cold-start
    startup set, the first-run catalogue, the live story pool, and - failing
    all of them - the words of whatever was asked. The middle one is
    why this function exists: a story tile's tags live in the pool and nowhere
    else, and an event logged without them teaches the taste model nothing
    about the tap it just recorded.

    A story that has expired since the tap is the case `text` covers. It is a
    keyword sweep over the question rather than the story's own tags, which is
    a worse answer and still much better than none.
    """
    if topic_id in BANK_BY_ID:
        return BANK_BY_ID[topic_id].tags
    # The cold-start set. It matters more here than its size suggests: these
    # eight are the first thing a new listener is offered, so a play on one is
    # the *first real thing the ranker ever learns* - and their queries are
    # written for a research backend rather than for `tags_for_text`. "The
    # most consequential world news story of the past week" contains not one
    # of the keywords `world` is matched on, so falling through to the text
    # would log the opening episode of somebody's history with no tags at all,
    # and the set that exists to bootstrap a taste model would teach it
    # nothing.
    if topic_id in STARTUP_BY_ID:
        return STARTUP_BY_ID[topic_id].tags
    # The local question, whose id is fixed and whose text is not. Resolved
    # from the template rather than from the words, which name a city and
    # match nothing in `TAG_WORDS`. See `LOCAL_STARTUP`.
    if topic_id == LOCAL_STARTUP.id:
        return LOCAL_STARTUP.tags
    if topic_id in CATALOGUE_BY_ID:
        return CATALOGUE_BY_ID[topic_id].tags
    for story in stories.pool().live():
        if story.id == topic_id:
            return tuple(story.tags)
    # Trending's edition (§139), whose stories live there and not in the pool.
    import trending_bank

    for story in trending_bank.stories_now():
        if story.id == topic_id:
            return tuple(story.tags)
    return tags_for_text(text) if text else ()


def _icon_for_tags(tags) -> str:
    """Reuse the bank's icon vocabulary rather than inventing one; the globe,
    the News tab's drawing (`subject_icons.WORLDS`), when no tag matches."""
    for tag in tags:
        for topic in TOPIC_BANK:
            if tag in topic.tags:
                return topic.icon
    return "globe"


def summary(store: EventStore, user_id: str, now: Optional[float] = None,
            interests: Iterable[str] = ()) -> dict:
    """What this app actually knows about a listener.

    Deliberately only what the event log really holds. A profile page is the
    easiest place in an app to invent numbers - followers, streaks, hours
    saved - and every invented one is a promise the product has to keep later.

    `taste_tree` is the same profile Made for you ranks on, drawn as the
    subject tree it is (§202), with the interests they chose folded in.
    """
    events = store.for_user(user_id, limit=1000)
    profile = taste(events, now)
    tree_profile = taste(events, now, interests) if interests else profile
    top = sorted(profile.items(), key=lambda kv: -kv[1])
    return {
        "listener": user_id,
        "played": sum(1 for e in events if e.kind == "play"),
        "finished": sum(1 for e in events if e.kind == "complete"),
        "searched": sum(1 for e in events if e.kind == "search"),
        "open_threads": len(store.open_threads(user_id)),
        # Only tags they are actually positive about; a skip pushes a tag
        # negative and it has no business on a list of what someone likes.
        "subjects": facets_only(tag for tag, weight in top if weight > 0)[:5],
        "since": min((e.at for e in events), default=0.0),
        "taste_tree": taste_tree(tree_profile, limit=6),
    }


#: How many interests a profile draws. Mirrors `preferences.PROFILE_INTERESTS_MAX`
#: and is not imported from it, because `topics` is the module `preferences`
#: imports and not the other way round. The two are pinned together by a test
#: rather than by an import, which is the same trade `pipeline.key_for` makes.
PROFILE_INTEREST_SLOTS = 5


def _interest_score(tags: Iterable[str], profile: dict[str, float]) -> float:
    """How much this listener is into one interest, from their taste profile.

    The same shape as `_affinity` and for the same reason - a sum over tags,
    damped by how many there are, so an interest carrying five tags does not
    outrank a sharper one simply by covering more ground.
    """
    tags = tuple(tags)
    if not tags:
        return 0.0
    return sum(profile.get(tag, 0.0) for tag in tags) / math.sqrt(len(tags))


def ranked_interests(
    store: "EventStore", user_id: str, chosen: Iterable[str] = (),
    chosen_topics: Iterable[str] = (), now: Optional[float] = None,
) -> list[dict]:
    """Everything this listener could put on their profile, best match first.

    **The ordering is the feature.** A profile used to draw what somebody
    chose in the first run, then whatever the log had inferred, in that fixed
    order - so an interest declared in thirty seconds on day one outranked a
    month of listening forever. This is ranked by `taste`, which is the same
    profile every rail on myFAM is built from, so it moves as they listen and
    the top of it is the most current thing this app knows about them.

    Declared interests are not thrown away by that: since §202 `taste` holds
    them at `INTEREST_WEIGHT` on top of normalised behaviour, forever, so what
    somebody chose stays near the top and what they listen to ranks around it.

    Two vocabularies come back in one list, because they are one list on the
    screen: the eight facets, and the named subjects from the catalogue or
    typed into its search. `kind` says which, for anything that needs to tell
    them apart; nothing a listener reads does.

    A facet with no positive weight is left out - it is not an interest, it is
    a word this listener has never been near - but anything they *chose* stays
    in whatever it scores, because that is a statement they made and it is not
    this function's business to overrule it.
    """
    now = time.time() if now is None else now
    events = store.for_user(user_id) if user_id else []
    chosen = [t for t in (chosen or ()) if t in TAG_LABELS]
    chosen_topics = list(chosen_topics or ())
    profile = taste(events, now, chosen + chosen_topics)
    rows: list[tuple[float, int, str, dict]] = []
    seen: set[str] = set()

    declared = set(chosen)
    for tag, label in TAG_LABELS.items():
        score = _interest_score(_facet_and_children(tag), profile)
        if tag in declared:
            # Never diluted by its family (§202): a chosen interest is worth
            # its constant at least, however many subtags sit under it.
            score = max(score, profile.get(tag, 0.0))
        if score <= 0 and tag not in declared:
            continue
        seen.add(tag)
        rows.append((score, 0, label.lower(),
                     {"id": tag, "label": label, "kind": "facet"}))

    for topic_id in chosen_topics or ():
        if topic_id in seen:
            continue
        seen.add(topic_id)
        entry = CATALOGUE_BY_ID.get(topic_id)
        label = entry.label if entry else topic_id
        score = _interest_score(tags_for_id(topic_id, label), profile)
        # A named subject is a sharper statement than the facet above it -
        # "Formula 1" says more than "Sport" - so on a tie it goes first.
        # Without this a profile with one chosen subject and eight facets
        # around it would draw four facets and never the subject.
        rows.append((score, -1, label.lower(),
                     {"id": topic_id, "label": label, "kind": "topic"}))

    rows.sort(key=lambda row: (-row[0], row[1], row[2]))
    return [row[3] for row in rows]


def _facet_and_children(facet: str) -> tuple[str, ...]:
    """A facet, with every subtag that lives under it.

    A listener whose entire history is chips has weight on `chips` and on
    `tech`, and one whose history is spread thinly across four tech subjects
    has it spread across four subtags. Scoring the facet alone would call the
    second listener less interested in technology than the first, which is
    backwards. Scoring the family answers "how much of what they play lands
    under this heading", which is the question a profile pill is asking.
    """
    return (facet,) + tuple(t for t, parent in TAG_PARENT.items() if parent == facet)


def profile_interests(
    ranked: list[dict], pinned: Iterable[str] = (), hidden: Iterable[str] = (),
    limit: int = PROFILE_INTEREST_SLOTS,
) -> tuple[list[dict], str]:
    """The five pills a profile actually draws, and who decided them.

    `pinned` is up to twelve, in the order chosen, and the first five are
    drawn (§1053). It wins outright when there is one: a listener who opened the editor
    said what they wanted there, and a list that kept re-sorting itself
    underneath them would make the editor look broken. Anything pinned that
    is no longer in `ranked` is still drawn - they chose it, and dropping it
    because the ranker has since lost interest would be the app editing
    somebody's profile.

    With nothing pinned this is the top of `ranked`, minus anything hidden.
    `hidden` is the older statement of the same kind - "not this one, on my
    profile" - and it is still honoured, because a listener who turned an
    interest off before this screen existed did not ask for it back.

    `source` is `"pinned"` or `"top"`, and it is returned rather than inferred
    because those two look identical on screen and a line of copy that says
    "your top interests, kept up to date" is a lie on the first one.
    """
    pinned = [p for p in (pinned or ()) if p]
    by_id = {row["id"]: row for row in ranked}
    if pinned:
        return ([by_id.get(pid) or {"id": pid,
                                    "label": (CATALOGUE_BY_ID[pid].label
                                              if pid in CATALOGUE_BY_ID
                                              else TAG_LABELS.get(pid, pid)),
                                    "kind": "topic"}
                 for pid in pinned][:limit], "pinned")
    hidden = set(hidden or ())
    return ([row for row in ranked if row["id"] not in hidden][:limit], "top")


def _world_empty_reason(pool_had_stories: bool) -> str:
    """What the Trending rail says when it has nothing in it.

    Two different facts, and they must not share a sentence. With an empty
    pool this is about the deployment - which source is missing, or which one
    failed - and `stories.Pool.empty_reason` knows which. With a full pool it
    is about this page: the rail above got there first, and saying the feed
    had nothing would be describing our own ordering as the world's silence.
    """
    # Since §134 the first clause cannot happen - Trending chooses before any
    # personal rail, so a pool with stories in it always puts them here. It
    # stays because the sentence is still the right one if that order ever
    # changes, and a wrong one is §89.
    if pool_had_stories:
        return "Everything the world is on today is already in Made for you."
    return _trending_empty_reason()


def _trending_empty_reason() -> str:
    """The bank's sentence when it is on, else the pool's (§139)."""
    import trending_bank
    from config import settings

    if settings.trending_bank:
        return trending_bank.empty_reason()
    return stories.pool().empty_reason


def _empty_reason(key: str, has_circle: bool = False) -> str:
    if key == "followers" and has_circle:
        # They follow people; nothing those people played or made is cached
        # at this length. Telling them to follow somebody would be wrong.
        return "Nothing from your friends yet. Check back soon."
    return {
        # Reachable now that this row has no filler behind it, and worded for
        # the only state it means: nobody has played anything in FAM's
        # trending window. Not "today" - the window is three days - and not
        # "nothing is popular", which would be a claim about listeners this
        # deployment has not got.
        # Cached episodes only since the owner's rule, so an empty row is
        # either nobody listening or nothing they listened to still being
        # ready to replay - and the sentence is true of both.
        "most_played": "Once people start listening, the most-played episodes show up here.",
        # Deliberately not "nothing is trending". An empty row here is a fact
        # about this deployment, never a claim about the world - the browse
        # surface's version of PROBLEMS.md §89. The live text comes from
        # `stories.Pool.empty_reason`, which knows *which* way it came up
        # empty; this is the fallback when nothing has been asked yet.
        "world_trending": _trending_empty_reason(),
        # Names the thing to do about it. The rail is empty for exactly one
        # reason - they follow nobody - and a row that said "nobody has
        # listened yet" would be blaming the app for a state the listener can
        # fix in two taps.
        "followers": "Follow friends to hear what they\u2019re listening to.",
        "from_history": "Play an episode and this fills with picks for you.",
        # Several nothings - nobody listened last week, this listener heard
        # all of it, or none of it is still cached - and the rail cannot tell
        # them apart from here, so the sentence claims none of them.
        "missed": "You\u2019re all caught up on last week.",
        # Never actually empty in practice - with no profile at all this falls
        # back to the whole bank - but a reason has to exist for the day the
        # bank is smaller than the sections that draw from it.
        "might_like": "Listen to a few episodes to fill this in.",
    }.get(key, "")


#: How many tiles `/api/next` ranks after an episode. Four, the count of the
#: old 2x2 grid; since §886 the Go Deeper sheet draws the lead one as its
#: suggestion, and nothing starts itself (§686).
NEXT_UP_SIZE = 4

#: What the episode they *just heard* is worth when choosing the next one.
#: Above a completion, and deliberately so: "what should follow this" is a
#: question about this episode first and their history second. It is a seed on
#: the same profile the shelves are ranked from, not a separate scorer - the
#: popup is meant to be the feed's opinion, arrived at one tap earlier.
JUST_HEARD_WEIGHT = 3.0


def _seeded(profile: dict[str, float], tags: Iterable[str],
            weight: float) -> dict[str, float]:
    """`profile` with `tags` pushed up, renormalised the way `taste` leaves it."""
    scores = dict(profile)
    for tag in tags:
        if tag in TAG_LABELS:
            scores[tag] = scores.get(tag, 0.0) + weight
    peak = max((abs(v) for v in scores.values()), default=0.0)
    return {k: v / peak for k, v in scores.items()} if peak else {}


def tags_for_episode(topic_id: str = "", text: str = "") -> tuple[str, ...]:
    """Facets for an episode, from the bank if it is a tile and the words if not.

    Search episodes have no topic id at all, which is most of what gets played
    on the search surface - so falling back to the keyword map is not an edge
    case here, it is the common path.
    """
    if topic_id and topic_id in BANK_BY_ID:
        return BANK_BY_ID[topic_id].tags
    return tags_for_text(text) if text else ()


def rank_next_up(
    store: EventStore,
    user_id: str,
    now: Optional[float] = None,
    after_id: str = "",
    after_text: str = "",
    interests: Iterable[str] = (),
    size: int = NEXT_UP_SIZE,
    has_account: bool = False,
) -> list[Topic]:
    """The four episodes to offer when one finishes.

    Not a new recommender. It is `build_feed`'s three signals, in the same
    order of preference, over a profile seeded with what they just heard:
    closest-to-your-taste first, then what co-listeners went on to play, then
    the crowd. A second, disconnected implementation of "what next" would drift
    from the shelves within a release and give a listener two different answers
    to the same question on two screens.

    Everything they have already played is excluded, along with the episode
    that just ended. Offering back the thing they are still listening to the
    end of is the one recommendation guaranteed to be wrong.

    **It draws on both inventories, like Made for you.** It used to be the
    bank alone, which made the popup a quietly worse recommender than the rail
    it is meant to be the feed's opinion of: somebody who had just heard an
    episode about today's news was offered four standing explainers, because
    the one place today's stories live was not in its candidate list. Same
    call to `live_topics`, same `FRESHNESS_BOOST`, same single score over both.

    **"Both inventories" now means whichever two this listener is allowed**,
    on `browse_inventory`'s rule - which this reads rather than restating,
    including on the last-resort pass below. A popup is a browse surface with
    a smaller grid, and a rule the shelves keep and the popup does not is a
    back door into exactly the surface a listener looks at hardest: the one
    that starts playing by itself in fifteen seconds.
    """
    now = time.time() if now is None else now
    events = store.for_user(user_id) if user_id else []
    profile = _seeded(
        taste(events, now, interests),
        tags_for_episode(after_id, after_text),
        JUST_HEARD_WEIGHT,
    )
    mine = _played_ids(events)
    damp = fatigue(store.impression_occasions(user_id), mine) if user_id else {}
    # Nor a tile they said "not interested" to (11.3 #2): this grid starts
    # its first pick by itself in fifteen seconds. Kept apart so the last
    # resort below, which drops the played rule, does not drop this one.
    waved_off = ({tid for tid, _ in store.not_interested(user_id) if tid}
                 if user_id else set())
    exclude = set(mine) | waved_off | ({after_id} if after_id else set())

    picks: list[Topic] = []
    taken = set(exclude)

    def add(candidates: list[Topic]) -> None:
        for topic in candidates:
            if len(picks) >= size:
                return
            if topic.id not in taken:
                picks.append(topic)
                taken.add(topic.id)

    inventory = browse_inventory(live_topics(now), has_account)
    # The episode that just ended leads the semantic history, the way it is
    # seeded into the tag profile above at `JUST_HEARD_WEIGHT`.
    heard = ([Event(user_id, "complete", after_id, after_text, at=now)]
             if (after_id or after_text) else [])
    add(rank_from_history(
        profile, taken, damp, candidates=inventory,
        semantic=taste_vectors.for_listener(heard + events, inventory, now),
        learned=learned_rank.active(store, now)))
    if len(picks) < size:
        add(rank_followers(store, user_id, mine, taken, damp))
    if len(picks) < size:
        add(rank_most_played(store, now, taken))
    # A listener who has played most of the inventory would otherwise get a
    # short grid. Four tiles is the layout, so the last resort drops the "not
    # already played" rule rather than the shape - re-hearing something is a
    # far smaller disappointment than two empty squares. `taken` is rebuilt
    # from what is actually on the grid, because it still carries the
    # played-ids exclusion at this point and reusing it would filter out the
    # very topics this fallback exists to reach.
    #
    # **It drops the played rule and not the inventory rule.** Reaching for
    # the bank here would fill an account holder's grid with the standing
    # explainers every other surface has stopped offering them, and it would
    # do it on the one surface that plays its first tile without being asked.
    # A grid of three is the honest shortfall; a fourth tile from an
    # inventory this listener is not shown is not.
    if len(picks) < size:
        taken = ({t.id for t in picks} | waved_off
                 | ({after_id} if after_id else set()))
        add(inventory)
    return picks[:size]


def build_explore_new(store: EventStore, user_id: str, now: Optional[float] = None,
                      interests: Iterable[str] = ()) -> dict:
    """The Explore New surface: adjacent to a taste, deliberately not inside it.

    `rank_might_like` has existed and been tested since myFAM was built, and
    has been shown nowhere since its shelf came off that page. It is the one
    ranking here that widens a taste rather than confirming it, so what it
    needed was a home rather than a rewrite.

    Returned with `reason` rather than bare tiles, because a shelf of things
    you have not asked for is only a good idea if it says why it is there.
    """
    events = store.for_user(user_id) if user_id else []
    profile = taste(events, now, interests)
    mine = _played_ids(events)
    damp = fatigue(store.impression_occasions(user_id), mine) if user_id else {}
    picks = rank_might_like(profile, mine, damp)
    return {
        "topics": [t.as_dict() for t in picks],
        "personalised": bool(profile),
        "reason": ("Next to what you already listen to, rather than more of it."
                   if profile else
                   "A spread across the whole bank, until there is something to "
                   "be next to."),
    }
