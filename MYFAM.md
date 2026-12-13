# myFAM — the browse page, and what fills it

> **As of 2026-12-13 (PROBLEMS.md §1-§888).** In code this page is myFAM; the
> listener's screen calls it **DailyFAM** (§185, §725). Five rails, each
> showing `topics.SECTION_SIZE` = 8 tiles scrolled sideways, with **no View
> more** (§803). Made for you ranks on the topics the listener chose and
> nothing else (§705, §713, §886); Trending is the twice-daily GNews edition
> and never the live pool (§139, `TRENDING.md`).

Five rails, three inventories, and one rule that decides the shape of all of it:
**a tile is a title and an angle; the script is written when somebody taps it.**

## The rails

| # | rail | question it answers | inventory | comes from |
|---|---|---|---|---|
| 1 | **Made for you** / **Start here** | what would *you* want today, from what you chose | live stories that name something followed (and at most two from the subject one step up, `chosen_kin`, never another sport) **and** the generic floor (see below), or the startup set on a cold start | `rank_from_history` / `rank_startup` |
| 2 | **Trending** | what is the world on | the GNews edition only (§139), chosen first and alone; never the live pool | `trending_bank` → `topics.world_inventory` → `rank_world` |
| 3 | **What you missed last week** | what went past you | cached episodes others played 3-7 days ago (`MISSED_QUIET` to `MISSED_WINDOW`) that you never heard; no live-feed episodes, no pool, no top-up (§141) | `rank_missed` |
| 4 | **Most played episodes today** | what is everybody here playing | cached episodes only, ranked by total listens in the last 24 hours (`MOST_PLAYED_WINDOW`, §181) | `rank_most_played` |
| 5 | **What your friends are listening to** | what is *your graph* playing | cached episodes they listened to or created (§141) | `rank_friends` |

**Only Made for you has a floor** (§127, narrowed by §134 and §803):
`topics.RAIL_MINIMUM` is `{"from_history": SECTION_SIZE}`, eight tiles. It is
applied *after* the rail has chosen, by `_fill_to_minimum` from
`_rail_fallback`, so the rail's own picks keep their order and only the gap
is filled - and since §155 the gap is filled from evergreen tiles (the bank,
or the startup set for an account), **never from the live pool**. The other
four rails never invent a tile: Trending holds the edition, the two crowd
rows and the friends row hold real plays, and each is honestly short or
empty otherwise. Rail 5 stays empty until somebody follows somebody, because
a friends row filled with strangers is §102's bug. `build_feed(...,
floors={})` shows the choice alone.

**A tile leaves the rails once half of it is heard** (§837), not when it is
tapped, and a finished episode files itself to yourFAM (§835).

**Rail 1 has two names, because on a cold start it is not personal** (§116).
A listener with no account, no chosen interests and nothing played scores zero
against every tile, so `RELEVANCE_FLOOR` emptied the one rail that matters
most — the whole page was one crowd row and four explanations. It is filled
from a third inventory now: `startup.STARTUP_TOPICS`, **one time-anchored
question per facet**, ordered by what FAM's listeners actually play. The
heading becomes **Start here**, because "Made for you" is a claim and the
ordering is real but is not this listener's; `taste_source` on `/api/myfam`
says which of the two drew it, and `startup_order` says whether even the
prior was measured or declared.

Three things make that affordable and honest, and they are the whole design:

* **The freshness comes from the tap, not from a provider.** Every startup
  query asks about now, and `SEARCH_MODE=always` means every episode is
  researched — so the tile costs nothing at page load, needs no live source
  configured, and nothing current is supplied from memory if the search
  comes back empty (the refusal was deleted in §256).
* **Nothing on it claims a fact about the world.** A tile is written before
  anything is retrieved, so it carries a question and never a result — §88
  and §102 applied one layer earlier. A test bans results, outcomes and even
  digits from the titles and hooks.
* **It takes itself down.** `cold` is `not profile`, derived rather than
  stored, so one play, one search or one chosen interest retires the set for
  that listener for good. And plays of it never feed `popular_facets`, or the
  prior would spend the deployment confirming its own opening guess — the
  same loop the impression rule already forbids, through a different door.

`startup.py` holds the editorial reasoning for why those eight questions.

A sixth ranking, `rank_might_like`, is computed and has no rail. It serves the
Explore New screen and still takes its turn in `FILL_ORDER`, so the tiles it
would show are held back from the crowd rows. `topics.UNSHELVED` is what marks
it — anything iterating `FILL_ORDER` and then looking the key up in the drawn
sections must skip it, or it is a `KeyError` rather than a finding.

**Trending chooses first, from its own edition** (§114, §134, §139). It
used to be filled *last*, from what the personal rails had not claimed, and
then (§114) had `WORLD_FLOOR` tiles reserved for it out of the shared live
pool. Since §134 `rank_world` takes its tiles before any other rail chooses,
and since §139 it reads only the GNews edition, so it no longer competes
with Made for you for anything. `WORLD_FLOOR` (= `SECTION_SIZE`) is kept only
as the number the row aims for.

**Order matters and was chosen.** Personal first, because somebody opening
myFAM is more likely to want what was chosen for them than what is popular.
Trending second, because it is the one rail with a reason to be looked at
*today* and a row nobody scrolls to is a row nobody reads. "What you missed"
third — under Trending rather than over it, because it is a third rail about
what somebody already likes, a week older, and the argument that moved the
world row up applies against it too. Then the two crowd rows, FAM's own
popularity above the friends row — that row always has something in it, and
the friends row is empty until somebody follows anybody.

## What you missed last week

> **Superseded by §141** (PROBLEMS.md): membership is now cached episodes
> other listeners played three to seven days ago that this listener never
> heard, excluding anything written from a live feed, ranked by listens, with
> no impressions, no story pool and no top-up. The history below is kept.

The weekly recap's replacement, at the owner's direction, and deliberately a
different *kind* of thing. The recap was one episode **about** somebody's week,
written from their own log and fired as a popup on the first open on or after
Sunday — so a thin week produced an episode about having had a thin week, in
front of somebody who had opened the app to listen to something else. This is
a shelf of episodes they can still have.

**Membership widened, at the owner's direction (§114).** It was the
impression log and nothing else — tiles this app had put on a screen in front
of this person, minus everything they played. That was a defensible reading
of the heading and it made the rail a report on our own delivery: a listener
who did not open myFAM last week missed nothing, by construction, however
much happened. The instruction is that it should hold "the ABSOLUTE MOST
RELEVANT stories they didn't click on or listen to in the last week... it
could be stories that were popular throughout the app or trending that the
user never listened to."

So three things qualify, any one of them:

* **offered to them** — the impression log, as before;
* **played by other listeners** inside the window;
* **in the live story pool**, which is what the world has been on this week
  by definition.

All three genuinely went past this listener in the last seven days, which is
what keeps the heading true. **The standing bank is still not a source**: an
evergreen explainer nobody was offered and nobody played did not happen last
week, and putting one here to make the row look full is the padding this rail
was built against.

**And relevance is a floor, not only a sort.** "Only the ABSOLUTE MOST
RELEVANT" is the whole of the instruction, so a tile this listener has no
affinity for is not offered at all — short beats padded, and this is also
what stops the widened membership turning the rail into a second copy of
Trending for somebody who was shown nothing.

With **no taste profile at all** it falls back to exactly what it always was:
what was offered, newest first. Impressions deliberately never reach `taste`,
so a listener who has chosen nothing and played nothing scores 0.0 against
every tile, and a floor over nothing would empty the rail for precisely the
listener it is most use to. The claim shrinks to the one the evidence
supports.

**An impression still never becomes taste.** Being shown something says nothing
about whether you wanted it, and CLAUDE.md is emphatic that letting it into the
taste model is how a feed teaches itself its own preferences. The impression
decides *membership*, which is a fact about the feed; `_affinity` against the
same profile every other personal rail uses decides the *order*.

**It can only offer what it can still resolve.** A live story that expired and
fell out of the pool has no title, no angle and no question, and a tile invented
to stand in for one is exactly the failure this page is built against. So the
candidates are the bank plus `stories.pool().held()` — `held` rather than `live`,
so a story the variety cap is hiding is still resolvable — and a story that has
aged out is simply not in the rail.

It fills **first** in `FILL_ORDER`, which is the one ordering decision worth
writing down: its inventory is the narrowest on the page, so it cannot starve
anything, and letting Made for you choose ahead of it took the *best* of the
missed tiles and left the rail whose heading is about relevance holding the
leftovers.

**Trending is excluded from that first pass**, and this is what the widening
cost. A brand-new story nobody has been shown is not one this listener
*missed* in any useful sense — it is one Made for you exists to offer them —
and a tile already on the page is not one anybody missed either. So the rail
runs with `include_trending=False` inside the loop and is topped up from the
leftovers after every other rail has chosen, which makes the live pool the
**last** source for this row rather than the first.

`MISSED_SECTION_SIZE` is 8 and `MISSED_WINDOW` is a week.

## The three inventories

    TOPIC_BANK        ~28 evergreen topics, hand-written, true in any week
    stories.pool()    live candidates built from today's data, and expiring
    STARTUP_TOPICS    8 time-anchored questions, one per facet, for a cold start

The bank is what a browse page has when nothing has happened; the pool is what
it has when something has. The startup set is what it has when nothing is
known about *the listener*. None holds audio and none holds a script.

The third is the smallest and the narrowest: it *leads* one rail, for one
kind of listener, and `build_feed` stops reaching for it as a lead the moment
there is any taste at all. Since §125 it is also the generic floor behind
rail 1 for a listener who has an account — see below. It is deliberately **not** part of `TOPIC_BANK` — a question
written for a first impression has no business in the mix picker or in "What
FAM can't stop listening to", and a test asserts the two sets do not overlap.

## Which generic floor, and who gets which (§125)

`topics.browse_inventory` is the one definition, read by `build_feed`,
`build_section` and `rank_next_up`:

    no account   live story pool + the evergreen bank
    account      live story pool + the startup set

The bank is a **first impression for somebody FAM knows nothing about and can
keep nothing for** — downloaded the app, has not signed up. Twenty-eight
standing explainers are the right answer to "show me what this is" and the
wrong answer to "what should I hear today", and an account is where the
second question becomes the one being asked.

**It is a swap and never a subtraction.** Taking the bank away on its own
would empty rail 1 on any deployment with no live provider, and since §705
a live story reaches rail 1 only when it names something the listener
follows, so the evergreen floor is most of rail 1 for many listeners. The floor is replaced
with the fresher of the two: every startup query asks what changed recently,
and `SEARCH_MODE=always` researches it on the tap, so an account holder's
generic tile is current because it is *retrieved* rather than because
somebody edited a string.

This does **not** make the startup set warm inventory for a guest. A guest
who has played something keeps the bank; the set still leads rail 1 only for
a listener who has said and done nothing, which is what `startup.py` was
written for.

**Two surfaces are exempt, deliberately** — the rule is about what FAM offers
unprompted, not about what a listener can go and find. The DailyFAM mix
picker (`rank_bank`) keeps the whole bank, because it is a menu somebody
opened, because a mix holds topic ids rather than audio so a member is a
fresh episode every morning, and because a saved mix needs an account — so
gating it would empty the picker for exactly the listeners who can use it.
Explore New (`rank_might_like`) keeps it because it is off the page and is
reached only by somebody trying to widen a taste.

**The gate is on what a rail *offers*, not on what it *reports*.** Rails 4
and 5 are measurements over the play log, so an account holder does see a
bank tile there when listeners really played one. Rails 1 and 3 are the ones
that choose, and they are what `browse_inventory` governs. Rail 4 also
ignores what `might_like` reserved - that rail is `UNSHELVED`, fills earlier
so the drawn rails avoid Explore New's picks, and must not be able to hold
back a genuinely most-played episode from the row whose job is to report one.

**Rail 4 fills from plays and from nothing else.** It used to top itself up
from the bank so it was never empty; the heading is a claim about this
deployment's listeners and twenty-eight unplayed tiles do not support it. An
unplayed row is empty and says so, and `tools/seed_demo.py` is what fills it
for a demo.

**All are shared.** Every listener sees the same inventory and a different
ordering of it. That is CLAUDE.md's settled rule for the browse surfaces and
it is the whole cost design: two people who tap the same tile share one script
through `cache.py`, so the second tap is free and instant. A per-listener
inventory would be a per-listener script for every tile — the same product at
many times the price.

## The story pool

`stories.py` holds it; `story_sources.py` holds the four providers. It
feeds Made for you (and the rails edition, `rails_edition.py`, §359, off by
default: `RAILS_EDITION=0`), never Trending.

    GDELT        what the world's press is writing about   (keyless)
    Tiingo       what moved in the market today            (paid key; Finnhub was refused, §397)
    Polymarket   what people are betting on                (keyless)
    BALLDONTLIE  what is being played today                (flat-rate key, §277, §280)

Plus the `trending` registry, which is where `TRENDING_SOURCE` installs a feed;
it became one source among several rather than being deprecated, so anything
already configured keeps working and produces the same row it always did.

**Since §135** the GDELT source finds stories rather than themes: it reads a
few hundred recent headlines worldwide and from each region's press (since
§211 from FAM's own copy of GDELT's 15-minute export files, kept by one
background job, so a sweep sends GDELT no request; it idles until the first
file lands), groups
them (`news_clusters`), and counts the outlets running each. BALLDONTLIE's
sweep (`balldontlie_scores.make_signals`) follows only the followed leagues
(`balldontlie_scores.SWEPT`), only while one of their games is on and somebody
has drawn myFAM recently (§191, which replaced §135's "whole daily allowance"),
and carries each game's score as a `live_line` drawn beside the tile. A signal from
any source that matches a news story takes that story's coverage
(`stories.corroborate`). Every story knows where it is trending
(`geography.py`), and the Trending rail keeps up to `WORLD_LOCAL_SLOTS` (2)
of its eight places for the listener's own part of the world. The pool refreshes itself every `STORIES_BACKGROUND_SECONDS` (fifteen
minutes), and each source keeps its own floor (§156): sports on demand while a
followed game is on (§191, `STORIES_SPORTS_INTERVAL_SECONDS` = 900 while
somebody drew myFAM in the last `STORIES_DEMAND_SECONDS` = 1800) and Tiingo
every two hours (`STORIES_MARKETS_INTERVAL_SECONDS` = 7200), while GDELT,
the trending registry and Polymarket are asked every two hours
(`STORIES_NEWS_INTERVAL_SECONDS`). Stories a source found are carried until it
next runs, and a game keeps its news corroboration in between.

### One refresh, one small model call, everybody

A refresh window is:

1. **Sweep** every configured provider concurrently, each inside its own
   timeout. Each returns `Signal`s — a subject and a *measurement*.
2. **Compose** the ones that are new since the last window, in **one** model
   call, into a title, an angle and a question.
3. **Merge** with what is already in the pool, drop what has expired, cap for
   variety, and install.

Already-composed stories keep their title and angle, so a steady state composes
two or three tiles per window rather than twenty. At the shipped fifteen-minute
window that is at most 96 small calls a day for an entire deployment
(estimate: 86,400 s / 900 s = 96 windows, at most one compose call each; in
practice fewer, since news is swept every two hours).

`/api/myfam` **schedules** a refresh when the pool is stale and renders from
whatever the pool holds. Nothing on the page-load path awaits anything, which
is what "zero queue" means here: not that the page is fast, but that there is
no path from opening it to generating anything. `tests/test_myfam_personalisation.py`
reads `build_feed`'s own source and fails if one appears.

### A signal is a measurement, never a result

This is the rule the subsystem exists to keep, and it is PROBLEMS.md §88 moved
onto the surface more people see. A tile is written *before* anything is
researched, so a result on one is a claim nobody checked.

* Sources put coverage volume, a traded price, a betting line or a fixture
  status into `Signal.observation` — never a score, a winner or a settled
  market. *(Since §135 the sports sweep passes a game's score on as
  `live_line`, drawn beside the tile and never composed into it.)*
* The composer is told in its system prompt that it has researched nothing and
  must write a tile that is true whichever way the thing turns out.
* `_RESULT_WORDS` catches the case where the prompt did not hold, sends that
  one tile back to its template, and **logs it** — a guard that fires quietly
  is a prompt nobody fixes. It checks the **query** as well as the title and
  the angle, and the query is the one it could least afford to miss: a title is
  read, a query is what the pipeline researches *from*, so a result asserted
  there is one the episode inherits.
* The templates cannot say a result either, so the rule survives a total
  outage.

The episode still finds out what happened. It researches the question from
scratch, from dated evidence, on the path built for exactly that — and
`live_facts` answers it when the question has an entity and a status.

### How hard to push, and for how long

The packet asks for judgement about this, so the judgement is written down
rather than left implicit in a sort order.

| | what decides it |
|---|---|
| **how hard** | `Story.push()` = `DOMAIN_WEIGHT` × the provider's own `strength`, halving every half-shelf-life |
| **how long** | `DOMAIN_SHELF_LIFE`: sport 8h, markets 18h, attention 20h, prediction markets 4 days |
| **and then stop** | expiry is hard, and `SUBJECT_COOLDOWN` (36h) keeps the subject out afterwards however hot its signal still reads |

`first_seen` is the clock, not `last_seen`: **a story that keeps being reported
does not get to be new again.** Without that, a subject the world talks about
all week is the top tile all week — the "shown the same thing forever" failure
arriving from the other direction from the one `TrendingItem.id` was hashed
from the subject to avoid.

A story whose provider stopped mentioning it is kept until it expires.
Providers are noisy; a tile that vanished between two page loads reads as a bug
rather than as an editorial decision.

### Variety, twice

* **In the pool**: `stories.MAX_PER_FACET = 5` of the `POOL_SIZE` (40) it
  offers, so a busy Sunday in sport cannot crowd everything else out before
  a ranker sees it.
* **In each rail**: `topics.MAX_PER_FACET = 2` of 8, so no rail becomes one
  subject (Trending: `WORLD_MAX_PER_FACET = 1`; the rails ranked by listens
  are not capped, `RANKED_BY_LISTENS`).

**The pool keeps more than it offers** (`POOL_STORE` = 96), and that is not a detail.
The variety cap used to run when the pool was *written*, so a story it passed
over was discarded — and the next sweep saw that subject again, had no record
of it, and admitted it as brand new. Its `first_seen` reset, so it never aged,
never expired, never reached the cooldown, and was paid for again every window:
the "shown the same thing forever" failure, arriving through the one door the
push model was not watching. The cap runs on the way out now, so an
over-served story is **hidden rather than forgotten**.

And `_FIRST_SEEN` is the backstop under that: a ledger of when FAM first saw
each subject, kept independently of pool membership, so even a story that falls
out of the store entirely comes back with the clock it already had. Anything
not currently held goes through `_admissible`, which knows three states — never
seen, seen and still inside its shelf life, seen and past it — and only the
first is allowed to start a clock.

The rail cap is a **cap on what is available and never a quota on what is
not**. A listener whose entire history is sport has nothing else with any
affinity, so the cap has nothing to reach for, and `diversify` tops the rail up
rather than returning a short one — a two-tile rail reads as broken where a
samey eight-tile one reads as a taste. `test_a_listener_with_one_interest_still_gets_a_full_rail`
pins that trade so it stays a decision.

## Made for you: one score over both inventories

> **Current (PROBLEMS.md §705, the owner 11.30):** the score is over **the
> topics the listener chose and nothing else** (`topics.chosen_taste`). No
> listening, search, share, save, vibe or mix reaches it, nor their place,
> the crowd's tap rate, the learned order or the semantic term. A listener
> who follows nothing gets Start here. Where the text below says "taste",
> "what they play" or "familiar words", read "what they chose".
>
> **And on subject (§713, §886):** the subject one step up (`chosen_kin`)
> may add at most two tiles, after the listener's own; a story filed under a
> followed subject but played in another sport is skipped
> (`topics.misfiled_for`, `wrong_sport`); and the "Because you follow" line
> is gone from both clients. Yesterday's unplayed tiles drop (§747).
> `BROAD_MATCH_PENALTY` is now 0.0: off-subject live stories are excluded
> outright (§155 below), not damped.

The mixing happens inside one ranking rather than in two stitched together,
because two would need a rule for how many of each and there is no honest
answer to that — it depends entirely on whether anything happened today in the
corner of the world this listener cares about. One score answers it by
measuring.

`FRESHNESS_BOOST` is the only thumb on the scale, and it exists because a bank
topic carries four hand-written tags and matches a taste profile more tidily
than a story whose tags came off a keyword sweep. Without it the bank wins every
time and the page never changes.

**A story with no affinity stays off this rail however hot it is.** "Filtered
and influenced heavily by the individual's algorithm" is what the rail is for;
Trending is where the hot thing nobody here cares about belongs.

### Three changes that made "no affinity" mean something (§114)

The complaint was specific: "I don't need to be seeing recommended episodes
about a random small school college football matchup that I've never
indicated through my search behavior that I would be interested in."

**`SUBTAG_WEIGHT`.** `_affinity` summed every tag with the same weight, so
`sports` and `sports-drama` counted identically — the resolution §80 added to
the *vocabulary* was being thrown away by the *ranking*. A subtag match is
evidence about this episode; a facet match is evidence about a whole heading,
and they should not be worth the same.

**`RELEVANCE_FLOOR`.** The rail kept anything scoring `> 0`, which every tile
sharing one barely-touched facet clears. One finished NFL episode put weight
on `sports`, and every sports story in the world carries `sports`.

**`BROAD_MATCH_PENALTY`**, which answers the case the vocabulary *cannot*
express and is the interesting one. **There is no tag for the NFL and none
for college football.** Both are `sports`. No weighting distinguishes them and
nothing should pretend it does. What is knowable without inventing a
vocabulary is whether this listener has ever *said* any of the words on the
tile — `topics.familiar_words` reads their own searches and plays out of the
event log, which is a fact about them rather than a guess about the subject.
A live story matching only a whole facet, on a subject they have never been
near, is cut.

It **damped and never excluded** (until §155), and it applied to **live stories only**. A
listener one episode into the app has almost no familiar words, and a rule
would empty their rail in the name of relevance; the bank's twenty-eight
subjects are broad by construction, so penalising breadth there would
penalise the whole evergreen inventory.

**Since §155 it excludes** (the owner: "if I have listened to an episode about
football in the past, I should not be seeing a random division II college
football game"). The damping was offering such a story one place lower, and
the rail's floor then put it back. Three things changed together:

* a live story that is off this listener's subject is not offered at all,
  and the floor tops Made for you up from evergreen tiles only - never from
  the live pool, whose leftovers are exactly what the ranking turned down;
* a grown category counts as a *subject* only two levels below a heading
  (`SUBJECT_DEPTH`) - `football` and `american football` are fields,
  `college football` and `nfl` are subjects;
* a word counts as *familiar* only if it names a thing - a field's own words
  (`football`, `game`, `market`) do not (`_field_words`), and a semantic
  match exempts a story only when it is a near paraphrase
  (`SEMANTIC_NEAR_COSINE`).

`_off_subject` is the one definition, read by the ranker and by
`learned_rank.features`.

## The two cached rows

Both lead with tiles whose script is **already written**: those start instantly
and cost nothing to serve, which is a real difference between two tiles
somebody is choosing between. `/api/myfam` passes a memoised `query -> bool`
into the ranker and marks every tile with the answer.

**It is a sort and never a filter.** A deployment whose cache has just expired
would otherwise show an empty row, which is a fact about the cache told as a
fact about what people are playing.

`minutes` is on the request for one reason: whether a script exists depends on
the length it would be written at, so asking at the wrong length marks ready
tiles unready and sorts the rails wrong.

## What the page warms before a tap

Drawing myFAM schedules a **prefetch cycle** - `prefetch.schedule_cycle(user,
minutes)`, called after the feed is built and never awaited, exactly like the
story sweep above it. What it warms is the **brief**: the one model call
episode intelligence makes between a tap and its retrieval, which is the
several seconds a browse tap would otherwise pay in front of its first word.

**Not the script.** A brief costs a fraction of a cent, so a wrong guess is
nearly free; an episode costs an episode. `PREFETCH_LEVEL=script` warms the
whole thing and stays opt-in until the hit rate says it pays - and on a page
whose top two rails are today's news, writing episodes hours before they are
tapped is also how they arrive stale.

Four things make the warming worth anything at all, and each was a way for it
to be quietly worthless (PROBLEMS.md §105):

* **The length is the one this page is showing.** A brief is keyed by
  `(query, minutes, context)`, and the header's length control is separate
  from the search player's, so a warm at the interface default is a warm
  nobody looks up.
* **One cycle per listener per `PREFETCH_CYCLE_SECONDS`.** A browse page is
  drawn far more often than it is acted on.
* **The story pool has a source of its own.** It fills the top two rails and
  had none, which made it the one inventory where every tap paid full price -
  and it is where a brief buys most, because a tile is a title and an angle.
* **A brief already held is not bought again.** They keep for an hour and a
  cycle can come round every five minutes.

`python tools/prefetch_report.py` prints what this deployment would warm
without spending anything; `--live` reads the hit rate, per source, off a
running server.

## The friends rail reads the graph

It used to be co-listener overlap — *people who played what you played also
played this* — under a heading that said "your circle" and on a card that said
"People you follow played this". A real signal wearing somebody else's name.

`social.circle_of` is friends (mutual follows) first, then everyone else they
follow. Both, rather than friends only, because following here is asymmetric by
design: somebody who has just gone and followed six people has no friends yet
and would get an empty rail on the day it should have filled.

**An empty circle returns nothing, deliberately.** A rail called "what your
friends are listening to" that quietly showed strangers would be the original
problem again with better wording. The empty state names the thing to do about
it, because the listener can fix it in two taps.

The overlap ranking was not deleted: `rank_followers` still tops up
`rank_next_up` (`/api/nextup`), where the question is "what next" and nothing
claims those people are anybody's friends. Since §886 the web and iPhone no
longer draw that grid - an episode's end opens the one Go Deeper sheet - and
`/api/nextup` stays for installed clients.

## Empty states

**An empty rail is a fact about this deployment and never a claim about the
world** — the browse-surface form of PROBLEMS.md §89. `stories.Pool.empty_reason`
knows *which* way it came up empty and says so; a test asserts that none of the
five outcomes ever says "nothing is trending" or "nothing is happening".

| outcome | what it means |
|---|---|
| `not_configured` | this deployment has not connected that source |
| `source_failed` | it was asked and it broke |
| `timeout` | it was asked and did not answer in time |
| `empty` | it was asked and genuinely had nothing |
| `skipped` | working, and deliberately not asked this window (see below) |

"What you missed last week" has an empty sentence of its own, and the thing to
notice about it is what it does *not* say. A listener who was not here last
week was offered nothing; one who played everything missed nothing. The rail
cannot tell those apart from where it stands, so its sentence has to be true of
both and claims neither: *"Nothing went past you this week."*

**Made for you has no empty sentence on a cold start any more, and that is a
narrowing of this section rather than an exception to it** (§116). It had one —
*"Your first episode starts this one off."* — which was true and was the wrong
kind of true: nothing about that listener made the rail unfillable, only the
absence of a signal we had never asked them for. The rails that genuinely
cannot be filled without inventing something still are empty and still say
why: "What your friends are listening to" needs a graph, "What you missed last
week" needs a week of impressions, and Trending needs a live source. Those
three sentences are unchanged, and a test asserts those rails *choose* nothing
for a brand-new listener rather than quietly borrowing the startup set. Since
§134 none of those three is topped up, so their sentences show whenever the
rail has nothing of its own.

There is a sixth pool sentence, and it belongs to the **rail** rather than the pool.
Made for you chooses first, so on a thin day it can take everything and leave
Trending empty while the pool served perfectly well. Saying "the live sources
had nothing" there would be our own page's arrangement reported as a fact about
the world, so `_world_empty_reason` says where the stories went instead.

`skipped` is the one that is not an error. The sports sweep is asked only
while somebody drew myFAM recently and a followed game is on (§191); a request
spent on a browse page nobody opened is one that is not there when somebody
does. Its stories stay
in the pool until they expire, so a skipped sweep is invisible to a listener
and honest on `/api/health`. Reporting it as `empty` would have made a working
source look broken.

## Configuration

    STORIES=1                       # the registry; leave on
    STORIES_SOURCES=                # empty = every source this build knows
    STORIES_TTL_SECONDS=900.0       # the tick: sources that are due are asked
    STORIES_BACKGROUND_SECONDS=900.0         # the pool's own refresh clock
    STORIES_NEWS_INTERVAL_SECONDS=7200.0     # GDELT, trending registry, Polymarket (§156)
    STORIES_MARKETS_INTERVAL_SECONDS=7200.0  # Tiingo (§191)
    STORIES_SPORTS_INTERVAL_SECONDS=900.0    # sports, only while a followed game is on
    STORIES_DEMAND_SECONDS=1800.0            # ... and somebody drew myFAM this recently
    STORIES_TIMEOUT_SECONDS=12.0    # per source; never in front of the first word
    STORIES_COMPOSE=1               # 0 = templated tiles, which is a real product
    STORIES_MODEL=                  # defaults to MODEL (§249)
    STORIES_MARKET_MOVE_PERCENT=3.0
    STORIES_POLYMARKET=0            # keyless, so it needs a switch of its own
    MARKETS_WATCHLIST=              # empty = story_sources.WATCHLIST

    PREFETCH=1                      # warm what a tap would pay for; 0 = every tap pays
    PREFETCH_LEVEL=brief            # script = write whole episodes in advance
    PREFETCH_CYCLE_SECONDS=300.0    # at most one cycle per listener this often
    PREFETCH_PER_CYCLE=6            # candidates per cycle, shared across sources
    PREFETCH_DAILY_EPISODES=50      # whole episodes, when PREFETCH_LEVEL=script
    PREFETCH_DAILY_BRIEFS=400       # counted apart from episodes; they cost far less
    PREFETCH_DAILY_DOLLARS=2.0      # the ceiling both kinds of warm share

**Nothing live is configured by default**, and that is deliberately not the
same as nothing being here — the same doctrine `live_facts` and `trending`
ship under. Every source is registered, every one reports exactly what it
needs, and `/api/health` distinguishes *ready* from *not configured*.

**The one line that makes it live is `GDELT=1`.** GDELT needs no credential, so
a deployment with network gets the attention half of the pool for nothing. The
other three want a key or a switch; `PROVIDER_ROLLOUT.md` has the order.

## Verifying it

    python tools/stories_report.py --dry     # sweep only, no model call
    python tools/stories_report.py           # sweep, compose, print the page

`--dry` is the cheap look: which sources answered, what they said, and what the
rails would hold. Without it, one real model call composes the tiles — the
whole cost of a refresh window for an entire deployment.

Read the output rather than the exit code. A pool of six tiles from one source
is a browse page about one corner of the world, and that is a configuration
finding rather than a bug.

**Nothing here has made a real request from the build container** (last
checked in the documents' own history; not re-checked 2026-12-13) — its
egress proxy blocks all four hosts, so every shape in `story_sources.py` is written
from the documented API and tested against recorded payloads. Do not say FAM's
browse page is live until `tools/stories_report.py` has printed real tiles on a
real machine.
