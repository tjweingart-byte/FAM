# FAM — Financial report: unit costs, scaling, and provider limits

| | |
|---|---|
| **Status** | Official documentation, v1 |
| **As of** | 2026-12-13 (section 0, PROBLEMS.md §423 to §888: the Haiku brief and writer, the ahead writer at medium and batched §654, the rails written on the tap §706, the voice's measured always-on worker §651/§784, the worker service §795, paid plans §656-§658, TheSportsDB §816, matchup figures in Atlas §876). **Sections 1-6 are a historical record** of the costs as they stood on 2026-09-30 (code at `Main` after PR #81, plus §179); they are kept for their reasoning and are not corrected. Section 0 wins wherever they differ |
| **Audience** | Founders, anyone pricing a plan or approving spend |
| **Companion docs** | [`SCALING_TIMELINE.md`](SCALING_TIMELINE.md) (when to change each service, by stage), [`BACKEND.md`](BACKEND.md) (what calls what), [`DATA.md`](DATA.md) (what is stored), `METERING.md` (the per-listener ledger) |

## 0. The figures in force (2026-12-13)

Every figure here is an **Estimate** from **Code** prices and prompt sizes
(`metering.PRICES`, `research.SEARCH_COSTS`, `metering.GPU_USD_PER_HOUR`,
`metering.SYNTHESIS_REALTIME_FACTOR`, `config.BROWSE_MINUTES`; §359's measured
prompt sizes), except where a line says **Measured** (a PROBLEMS.md §) or
**List price** (with its date). No production month has been measured in full;
`python tools/usage_report.py --days 30` and `/admin` -> "Cost per episode"
(`cost_watch`, §492, §654) replace them as traffic grows.

**Measured so far:** /admin's 7-day Claude cost per episode read **1.47¢**
against the 1¢ plan on 2026-11-18 (§654; it divides all of Claude's spend,
editions and prefetch included, by the episodes written, so it overstates one
episode). RunPod billed **$13.75-14.00 a day** from Nov 22 to Dec 4 with one
always-on worker (§784).

### 0.1 Which model does what (Code, `config.py`, `render.yaml`, `.env.example`)

| Call | Setting | Model in force | Effort |
|---|---|---|---|
| Brief (EI, C3P0's half) | `EI_MODEL` (default `SMALL_MODEL`) | `claude-haiku-5-5` | `EI_EFFORT` medium on a tap; `EI_AHEAD_EFFORT` medium ahead (high until §900) |
| Writer on a tap | `WRITER_MODEL` (default `SMALL_MODEL`) | `claude-haiku-5-5` | `EFFORT` low |
| Writer ahead (editions, write-ahead, prefetch) | `EDITION_WRITER_MODEL` (empty = the writer's) | `claude-haiku-5-5`, through the Batch API (`EDITION_BATCH=1`, §654) | `AHEAD_WRITER_EFFORT` medium (§654; high before) |
| Story composer, thumbnails' prompts, quality grader | `MODEL` via `STORIES_MODEL`, `THUMBNAILS_MODEL`, `QUALITY_GRADER_MODEL` | `claude-sonnet-5` (`MODEL` in `render.yaml`) | low (stories), medium (grader) |
| Category placer, auditor and screen | `CATEGORIES_MODEL`, `CATEGORY_SCREEN_MODEL` (default `SMALL_MODEL`, since §900) | `claude-haiku-5-5` | low |
| Evidence digest, photo check, topic titles, Go Deeper fill, the watcher's judge | `*_MODEL` defaulting to `SMALL_MODEL` | `claude-haiku-5-5` | - |
| Canonical cache key (off, `CACHE_SEMANTIC_KEY=0`) | `CANONICAL_KEY_MODEL` | `claude-haiku-4-5` | - |
| Agents (`agents/models.py`) | `CONTEXTUALIZER_MODEL`, `CATEGORIZER_MODEL`, `EDITOR_MODEL`, `SUPERVISOR_MODEL`, `HOUSEKEEPER_MODEL`, `IT_MODEL` | `anthropic:claude-haiku-5-5` | - |
| Agents' judges and reviews | `CATEGORIZER_JUDGE_MODEL`, `HOUSEKEEPER_REVIEW_MODEL`, `IT_SUMMARY_MODEL` / `CATEGORIZER_CALIBRATION_MODEL`, `SUPERVISOR_JUDGE_MODEL` | `claude-sonnet-5-5` / `claude-opus-5-5` | - |
| Tile pictures | `THUMBNAILS_IMAGE_MODEL` | `gemini-3.1-flash-image`, **off on `fam`** (`THUMBNAILS=0` in `render.yaml`) | - |

**Rates** (Code, `metering.PRICES`, USD per million tokens in / out; list
price, checked 2026-12-13 against Anthropic's model table, which matches):
Haiku 5.5 $0.10 / $0.50 (prompts up to 100K tokens; $0.50 / $2.50 above);
Sonnet 5 and Sonnet 5.5 $2 / $10; Opus 5.5 $4 / $20; Haiku 4.5 $1 / $5.
Cache reads 0.1x input (`CACHE_READ_MULTIPLIER`; Opus 5.5 $0.20,
`CACHE_READ_PER_MTOK`), writes 1.25x (2x under `PROMPT_CACHE_TTL=1h`; the
default is `5m`), Batch API half price (`BATCH_DISCOUNT`).

### 0.2 One episode

Prompt sizes (§359): the brief ~12.6k tokens in and ~3.6k out over its three
Haiku calls; the writer ~12.2k in and ~2k out at `EFFORT=low`. Ahead, at
medium, the writer's output is assumed at ~3.5k (not measured). Search is $1 per
1,000 requests on Perplexity and on Parallel (`research.SEARCH_COSTS`, 0.001
each), about 1.5 requests an episode. The voice is a 1.5-minute episode
(`BROWSE_MINUTES`; a browse episode is content-driven up to a 135 s ceiling,
§836, §882; search offers 1-5 minutes, §219) at ~2.75x realtime on the 16 GB
card (`SYNTHESIS_REALTIME_FACTOR`; an estimate, §651 - the 4090 measured 4.6x),
~33 GPU seconds at $0.58/h (`GPU_USD_PER_HOUR`, RunPod's bill, §784; §957).

| Step | Who | Model or service | On demand (searchFAM, Go Deeper, a rail tap) | Written ahead (Trending, Start here, mixes, prefetch) |
|---|---|---|---|---|
| Brief | EI, with C3P0 and Nando | Haiku 5.5 | 12.6k × $0.10 + 3.6k × $0.50 ≈ **$0.003** | ≈ $0.003 (at high effort, likely a little more) |
| Research | plugins, Sonic's recall | Perplexity, Parallel; the rest free | 1.5 × $0.001 ≈ **$0.0015** | ≈ $0.0015 |
| Write | writer | Haiku 5.5 | 12.2k × $0.10 + 2k × $0.50 ≈ **$0.002** | (12.2k × $0.10 + 3.5k × $0.50) ÷ 2 ≈ **$0.0015** |
| Voice | - | Chatterbox on RunPod, first play only | 90 s ÷ 2.75 = 32.7 s × $0.58/h ≈ **$0.0053** | ≈ $0.0053 as metered; voiced on the always-on worker's idle time (§610, §783), so no extra GPU bill while it is idle |
| **Total** | | | **≈ $0.0118, about 1.2¢** | **≈ $0.006 written, ≈ 1.1¢ voiced** |
| Replay of a kept episode | | R2, $0 egress | ≈ $0 | ≈ $0 |

So a new episode is about **1.2¢** (1.1¢ until §957 priced the voice on the
16 GB card) and a replay costs nothing measurable. `financials.NEW_EPISODE_USD`
(0.012) is the Projections tab's figure until recorded spend replaces it; with
the GPU paid around the clock it uses `NEW_EPISODE_TEXT_USD` (0.0065, the words
alone), because the always-on worker is already a fixed row. The voice line is an allocation: while one
always-on worker is paid for by the day (0.4), the first ~24 card-hours a day
are already bought, and only voicing beyond it (a flex worker, billed per
second) is marginal.

### 0.3 The batched writer test: Haiku high against Sonnet medium (estimate; not yet run)

The owner asked (§423) for the batched writer on Haiku 5.5 at high effort
against Sonnet 5.5 at medium. Estimated with the Batch API's half price on
both; output assumed at ~3.5k tokens (Haiku medium, today since §654), ~5k
(Haiku high) and ~3.5k (Sonnet medium), reasoning included. Sonnet's range is
with and without its cached instructions (~8k of the 12.2k input read at
$0.20, a tenth; inside a batch the cache is best-effort). Brief and search are
$0.0045 in every column.

| Batched, per script | Haiku medium (today) | Haiku high | Sonnet medium |
|---|---|---|---|
| Writer | $0.0015 | $0.0019 | $0.022-0.030 |
| Script written (brief + search + writer) | $0.0060 | $0.0064 | $0.027-0.034 |
| Whole episode, voiced (+$0.0053) | ≈ 1.1¢ | ≈ 1.2¢ | ≈ 3.2-3.9¢ |
| Trending + Start here, ~1,080 scripts a month (10 × 2 × 30 + 8 × 2 × 30) | $6.5 | $6.9 | $29-37 |
| Each 100 active mix subjects a day (~3,000 a month) | $18 | $19 | $81-103 |

Sonnet would add about **$23-31 a month** on Trending and Start here and
**$63-85 a month per 100 active mix subjects**. Since §706 the rails are
written on the tap, not by an edition (`RAILS_EDITION=0`), so they are no
longer in this table; a rail tap is an on-demand episode (0.6).

### 0.4 Fixed costs a month

| Service | What for | Now (before launch) | From launch |
|---|---|---|---|
| Render web `fam` (Standard: 1 CPU, 2 GB, one instance, §764) | the API | $25 (list price, checked 2026-12-13, render.com/pricing) | $25; a bigger plan past one instance's load (Pro ~$85, not re-checked) |
| Render background worker `fam-worker` (same plan, §795) | the background jobs | $25 (Standard, as above) | $25 |
| Render staging (`fam-staging`, Starter + 1 GB disk) | zero-spend staging | $7.25 ($7, checked 2026-12-13; disk $0.25/GB, not re-checked) | $7.25 |
| Render Postgres (Basic-1gb, `DATABASE_MEMORY_MB=1024`) | every store (§243, §339) | $19 (checked 2026-12-13) | $19; a larger plan on `/api/health` -> `database.fit` (§764) |
| Cloudflare R2 | kept audio, pictures (served by a signed link, §800) | < $1 ($0.015/GB-month, $0 egress; checked 2026-12-13) | a few dollars |
| MongoDB Atlas | the history archive and, since §876, the matchup pages' figures | Flex ($8-30, not re-checked) | M10 from $60 from ~1,000 listeners (MongoDB's pages read 2026-11-06, §484; not re-checked) |
| RunPod | the voice: one always-on worker on a 16 GB card, one flex worker (§651) | **~$420 (Measured: $13.75-14.00 a day × 30, §784)** | the same, plus flex seconds past one card |
| RunPod network volume | the voices and their rights records (weights are in the image since §783) | ~$1.40 (20 GB at ~$0.07/GB, not re-checked) | the same |
| **BALLDONTLIE** | scores, standings, players, every league | free tier unless `BALLDONTLIE_TIER` is set | **ALL-ACCESS $299.99** (§419, `financials.BALLDONTLIE_ALL_ACCESS_USD`) |
| **Tiingo** | market facts, price cards and stock pages | free (personal use) unless `TIINGO_PLAN` is set | **$249 redistribution licence, all in** (`financials.TIINGO_REDISTRIBUTION_USD`) |
| GNews | the Trending edition, then the watcher (§848) | **Essential, EUR 49.99 (~$54)**: production runs at `GNEWS_DAILY_REQUESTS=950` (`render.yaml`), Essential's 1,000 a day less a margin | the same |
| TheSportsDB | team logos (§816, §819) | **$9 premium key** (bought by the owner, §816) | $9 |
| Open-Meteo | weather outside the US | keyless (non-commercial) | $29 (API Standard, list 2026-09-25) |
| Viral Loops | waitlist referrals while `WAITLIST=1` | $49 billed monthly (`financials.catalogue`; list 2026-10-05) | $0 once the waitlist closes |
| Twilio (texts, §587), SMTP mail (`mail.py`) | let-in notices, password reset | usage-billed; no price in the repo | the same |
| Stripe, Apple in-app purchase (§656, §657) | paid plans | per-sale fees; no price in the repo. Apple takes a commission on in-app sales (the owner's "30% fee", §656), which is why the web is the preferred checkout | the same |
| Apple Developer Program | the iOS app | $99 a year | the same |
| Gemini image model | tile pictures | $0 while `THUMBNAILS=0` (its prepaid credits were also spent, §795) | ~$0.067 an image, ≤ `THUMBNAILS_DAILY_IMAGES`=60 a day if turned on |
| Polymarket, GDELT, NWS, town RSS, Wikipedia, Wikidata | forecasts, discovery, weather, local, reference | free | free |
| Finnhub, API-Sports, Exa | removed from the code (§274, §418) | - | $0 |

**Data plans at launch: $299.99 + $249 + $29 + $9 + EUR 49.99 (× 1.08,
`financials.EUR_TO_USD`, ≈ $54) ≈ $641 a month.** That is the largest fixed
line after the voice before the audience is large.

**The hybrid voice (§784), built and off.** A 16 GB pod at $0.25-0.28/h (the
owner's RunPod console, 2026-12-05) would carry the steady voice for
~$183-204 a month (× 730 h) in place of the ~$420 always-on worker, with the
endpoint taking overflow; it ships off because no such pod had capacity on
2026-12-05. `/admin`'s GPU panel says when endpoint hours past 12 a day
(24 × 0.28 ÷ 0.58) make a second pod cheaper.

**List prices for the voice** (RunPod's serverless pricing, checked 2026-12-13,
runpod.io blog "RunPod slashes GPU prices"): 16 GB flex $0.58/h, active
$0.40/h; 24 GB flex $0.69/h, active $0.48/h. RunPod's bill (§784) charged the
always-on worker at $0.58/h, not the active list rate - the bill wins.
`metering.GPU_USD_PER_HOUR` is 0.58 (since §957; it was 0.69, the 24 GB flex
rate), so 24 × 0.58 = $13.92 a day matches the bill. `SYNTHESIS_REALTIME_FACTOR`
is 2.75, the middle of §651's ~2.5-3x estimate for the 16 GB card (it was 4.6,
measured on an RTX 4090); `python verify_voice.py` on the card would measure it.

### 0.5 Shared background work a month

| Job | Schedule | Estimate |
|---|---|---|
| Trending edition (`trending_bank.py`) | 05:00 and 17:00 ET, 10 each | 600 scripts × $0.006 ≈ **$4** |
| Start here write-ahead (`startup.STARTUP_TOPICS`, 8) | every Trending slot (§174) | 480 × $0.006 ≈ **$3** |
| DailyFAM mixes (`daily_edition.py`) | 05:00 ET, one top-five roundup per distinct active subject (§877; dormant after 48 h unplayed) | **$0.18 per subject a month** ($0.006 × 30) |
| Rails edition (`rails_edition.py`) | **off since §706** (`RAILS_EDITION=0`); rail tiles are written on the tap | $0 |
| Prefetch (`PREFETCH_LEVEL=script` on production, §568) | when a page is drawn, batched (§654) | ≤ `PREFETCH_DAILY_DOLLARS` $2 a day, ≤ `PREFETCH_DAILY_EPISODES` 50 scripts and `PREFETCH_DAILY_BRIEFS` 400 briefs: **≤ $60** |
| Story composer and category placer | every 15 min when new stories (`STORIES_BACKGROUND_SECONDS`=900) / every 2 h | **$25-55** (composer on `MODEL`, Sonnet 5; the category calls on Haiku 5.5 since §900, so this reads high; ceilings in 3.3) |
| Agents' nightly work, quality grading, the watcher's judge | nightly / per event | not estimated here; `/admin` -> "Claude's spend, by what spent it" (§481, §840) |

None of the ahead writers has a dollar ceiling by default
(`DAILY_EDITION_MAX_DOLLARS`, `RAILS_EDITION_MAX_DOLLARS` = 0);
`AHEAD_DAILY_DOLLARS` (0 = none, set in the dashboard, §568) is the one shared
daily budget over all three.

### 0.6 By audience size (estimate)

Listener behaviour as section 4.1: 15 searches a month, a cache-miss rate of
85% / 70% / 55% / 45%; rail taps written on the tap 300 / 1,500 / 3,000 /
5,000 a month (4.1's live-tile row, shared through the cache); distinct active
mix subjects 20 / 100 / 1,000 / 3,000; prefetch at its ceiling. Plays are 45 a
listener a month (15 searches + 30 browse) of 1.5 minutes; first plays stream
as Opus at 24 kbps (~0.18 MB a minute, §237) and replays come from R2 at $0
egress, so bandwidth is an upper bound at Render's $0.15/GB (list 2026-09-25,
not re-checked). The 100-listener column is today's deployment, before launch.

| | **100 MAU** | **1,000 MAU** | **10,000 MAU** | **100,000 MAU** |
|---|---|---|---|---|
| New episodes on demand (searches × miss rate + rail taps) | 1,575 | 12,000 | 85,500 | 680,000 |
| ... at $0.012 each | $19 | $144 | $1,026 | $8,160 |
| Written ahead (Trending 600 + Start here 480 + 30 per subject) | 1,680 | 4,080 | 31,080 | 91,080 |
| ... at $0.006 each | $10 | $24 | $186 | $546 |
| Prefetch (ceiling) | $60 | $60 | $60 | $60 |
| Composer and placer (midpoint) | $40 | $40 | $40 | $40 |
| Bandwidth (45 plays × 1.5 min × 0.18 MB) | 1.2 GB, ~$0 | 12 GB, ~$2 | 122 GB, ~$18 | 1.2 TB, ~$182 |
| Render (fam + fam-worker + staging) | $57 | $57 | ~$117 (fam on Pro) | ~$300 (beyond one instance) |
| Postgres, R2, Atlas | ~$40 | ~$80 | ~$95 | ~$250 |
| Data plans (0.4) | $63 (GNews, TheSportsDB) | $641 | $641 | $641 |
| Viral Loops | $49 | $0 | $0 | $0 |
| Voice: always-on worker (Measured, §784) | $420 | $420 | $420 | $420 + flex workers (in the episode $) |
| **Total (estimate)** | **≈ $758** | **≈ $1,468** | **≈ $2,603** | **≈ $10,599** |
| **Per MAU** | **≈ $7.58** | **≈ $1.47** | **≈ $0.26** | **≈ $0.11** |

The on-demand line's $0.012 includes each episode's voice share ($0.0053), which
overlaps the always-on worker's $420 until that one card is full - about 79,000
1.5-minute episodes a month at 2.75x (2.75 × 86,400 s ÷ 90 s × 30). So through
10,000 listeners these totals are an upper bound by up to ~$0.005 an episode
(~$8, ~$64, ~$450). The figures moved in §957, when the voice was priced on the
16 GB card: they were ≈ $756 / $1,456 / $2,517 / $9,919 at $0.011.

What it shows: **fixed lines - the voice worker and the data plans, about
$1,060 a month together - are most of the bill until about 10,000 listeners**;
at 100,000 on-demand episodes are three quarters of it. Against §423's table
(≈ $150 / $1,280 / $2,330 / $9,680) the change is the always-on worker
(measured $420, where §423 had $0 before launch and $343 after), the worker
service and TheSportsDB; the rails moving to the tap took ~5,100 written
scripts a month off the ahead line and put the taps on the on-demand line.

**Search alone** (in the episode figures above; $1 per 1,000 requests, one
Perplexity request and half a Parallel request per new episode, prefetch's
1,500 scripts included - 4,755 / 17,580 / 118,080 / 772,580 episodes):
Perplexity $5 / $18 / $118 / $773; Parallel $2 / $9 / $59 / $386 (before its
$5 free credit a month).

**Claude alone** (on demand at $0.005 - brief $0.003 + writer $0.002 -, ahead
at $0.0045, plus prefetch's $60 ceiling and the composer's $40): **$115 / $178
/ $667 / $3,910** a month.

**Plugins and AI together** (the pitch deck's backend panel, §423; no voice,
servers or databases): data plans $641 + search $7 / $26 / $177 / $1,159 +
Claude as above = **$763 / $845 / $1,485 / $5,710** a month.

### 0.7 What a listener may spend, and what a plan brings in

Tiers (Code, `entitlements.TIER_TABLE`; all behind `ENFORCE_QUOTAS`, **`0` on
production**, so everyone is unlimited today): **free** - one search or Go
Deeper a week (`FREE_ASKS_PER_WEEK`=1), episodes and replays unlimited, half of
each mix, no mixes of its own (§656); **plus** and **unlimited** - everything
unlimited. Every account has a free month from launch (`free-month`).

Paid plans, all `plus` (`billing.PLANS`; prices are Stripe's and App Store
Connect's, not in the repo; the owner's prices, §656): **Student $3.99**
(.edu-verified, §658), **Single $9.99**, **FAM plan $14.99** (up to four, by
invite). Before payment fees, 1,000 listeners' ~$1,468 a month is covered by
about 147 Single plans (1,468 ÷ 9.99), and 10,000 listeners' ~$2,603 by about
261.

**The worst unlimited listener** is paced by `RATE_LIMIT_SECONDS`=3.0 with a
burst of 3 (`RATE_LIMIT_BURST`): ~20 new episodes a minute at ~$0.012-0.02
each (1.5 to 5 minutes) is **~$0.2-0.4 a minute** (estimate). `--flagged` in
`tools/usage_report.py` reports such a listener; nothing blocks one while
quotas are off.

## How to read the numbers

Every figure here has one of four labels. A figure without a label is an error
in this document.

| Label | Meaning |
|---|---|
| **Code** | A constant in the repository, cited by file and constant name. |
| **Measured** | Recorded in `PROBLEMS.md` from a real run or a real bill. Before section 0, most were synthetic runs, not production traffic. |
| **List price** | The provider's public price, with the date it was looked up (2026-09-25 in sections 1-6; 2026-12-13 where section 0 says so). Re-check before signing anything. |
| **Estimate** | Derived in this document from the three labels above. The working is shown. |

**The most important caveat.** Nobody has reconciled a production month
against the invoices. `metering.py` records the Claude, search and live-data
bill for every episode (`metering.db`, Postgres in production), and `/admin`
counts Claude's spend by source and the GPU's hours (§481, §783), but every
estimate above rests on prompt sizes and assumed behaviour. Replace them with
real numbers as traffic arrives:

```sh
python tools/usage_report.py --days 30            # real marginal cost per listener
python tools/usage_report.py --days 30 --price 9.99   # margin at a price
python tools/prefetch_report.py --live            # is prefetch paying for itself?
```

**The spreadsheet.** The working copy is the Google Sheet **FAM Financials**
(Costs, Marketing & Materials, Projections, Daily Spend). The same workbook is
built from the deployment's own records on every download: `/admin` →
**Financials (.xlsx)**, `GET /api/admin/financials.xlsx` with the admin token,
or `python tools/financials.py --remote <host>` (`financials.py`, PROBLEMS.md
§230). Costs lists every service with its monthly cost; Projections carries it
twelve months forward from listener numbers, with sports apart and the
marketing budget added. A service added to FAM gets a row in `financials.catalogue`.

---

> **Sections 1-6 below are the historical record of 2026-09-30** (with
> `Current` notes added up to §423). They describe the Sonnet writer, Exa,
> API-Sports, Finnhub, SQLite on one Render disk, raw PCM and the Starter plan,
> none of which is in force. Read them for the reasoning; take every figure
> from section 0.

## 1. The cost structure in one picture

Money leaves FAM three ways, and each one scales differently.

```mermaid
flowchart LR
  subgraph Fixed["Fixed: paid whether anyone listens"]
    R[Render web service + disk]
    G[GPU pod, if always-on]
    P[Provider plans: GNews, API-Sports, Finnhub]
  end
  subgraph Shared["Shared: paid once for everybody"]
    T[Trending edition, 2x/day]
    S[Story pool compose, per 15 min]
    D[DailyFAM edition, per distinct subject]
    C[Category placement, every 2 h]
  end
  subgraph Marginal["Marginal: grows with listeners"]
    M[New search episode: brief + Exa + writer + first voicing]
    B[Bandwidth: every play, cached or not]
    PF[Prefetched briefs]
  end
```

**The design that keeps this cheap.** The script cache (`scripts.db`) has no
listener id in its key. The first listener to ask a question pays for the
episode. Everyone after them gets a cache hit that costs no model call, no
search, and, since §132, no GPU, because the audio is kept beside the script.
So cost per listener *falls* as the audience grows, and the cache hit rate is
the most important number in this report.

---

## 2. Unit costs: what one episode costs

### 2.1 Claude (Anthropic)

> **Current (§272, §286, §423):** the writer is Haiku 5.5 at low effort (`WRITER_MODEL`) and the brief Haiku 5.5 at medium; section 0.2 has the per-call figures. The Sonnet figures below are what the episode cost before.

The production model is `claude-sonnet-5`. It is set in `render.yaml`
(`MODEL`) and is the default in `config.py`, and the tile composer, category
placer and thumbnail calls follow it (§249 - §227 had moved them to Haiku 5.5;
the owner moved them back). **The brief runs on `claude-haiku-5-5` at medium
effort** (§261), as does the profile-photo check (§225, ~$0.0002 a photo).
`metering` prices each call at its own model's rates.

| Price (Code, `metering.py:81-96`, "checked against the rate card on 2026-09-09") | USD |
|---|---|
| Sonnet 5 input | $2.00 / M tokens |
| Sonnet 5 output (thinking tokens are billed as output) | $10.00 / M tokens |
| Prompt-cache read | 0.1x input |
| Prompt-cache write | 1.25x input |
| Haiku 5.5 (the photo check only, §225) | $0.10 in / $0.50 out |
| Haiku 4.5 (only for the optional canonical key) | $1.00 in / $5.00 out |

**Calls per new search episode: 2.**

1. **The episode-intelligence brief.** `episode_intelligence.py:745`.
   Settings: `EI_MODEL=claude-haiku-5-5` and `EI_EFFORT=medium` (§261; Sonnet 5
   at low before), `EI_MAX_TOKENS=3000` (1200 until §248), 8 s timeout. On
   Haiku at medium a brief is estimated at ~$0.0009 (~1,000 in, ~1,500 out at
   $0.10 / $0.50), against the Sonnet figures in the tables below.
2. **The script writer.** `script_generator.py:1390`. It streams, carries no
   tools, and runs with `EFFORT=low` and `MAX_OUTPUT_TOKENS=16000`.

The title, the summary and the `<<NEXT:>>` suggestion come out of the writer
call itself, so they cost no extra call.

**Estimated cost per call** (from prompt sizes measured in the code today):

| Call | Input | Output (incl. hidden thinking) | Cost |
|---|---|---|---|
| Brief | ~1,000 tokens (`EI_SYSTEM` is 2,526 chars, plus the question and schema) | 400-1,200 (capped at 3,000 since §248; ~$0.03 if all of it were used) | **$0.006-0.014** |
| Writer, 2 min | ~5,500 tokens: system 7,794 chars (~1,950 tok), style example 6,215 chars (~1,550 tok), brief + evidence packet (~2,000 tok) | ~1,500-2,500: script ~400, plus thinking at `low` | **$0.026-0.036** |
| Writer, 10 min | ~5,500 | ~3,000-4,000 | **$0.041-0.051** |

- **Estimate:** Claude costs about **$0.04 for a 2-minute episode** and about
  **$0.06 for a 10-minute episode**.
- **Cross-check:** the repo's long-standing figure is "~$0.03 per script"
  (CLAUDE.md, `VOICE_OPTIONS.md:27`), and one measured cache miss cost
  **$0.0096** (PROBLEMS.md §68). The estimate here is deliberately on the high
  side.
- **Replace it:** `metering.db` records the real token counts per episode.

**Where the $0.04 goes** (estimate, 2-minute search episode, before §179; the instructions measured at 10,241 characters on 2026-09-30):

| Part | Tokens | Cost | Share |
|---|---|---|---|
| Brief: instructions + question | ~1,000 in | $0.002 | 5% |
| Brief: output (mostly reasoning, then JSON) | ~800 out | $0.008 | 21% |
| Writer: house rules + style example (identical every call) | ~2,500 in | $0.005 | 13% |
| Writer: brief + evidence packet | ~2,000 in | $0.004 | 10% |
| Writer: reasoning before writing (`EFFORT=low`) | ~1,600 out | $0.016 | 41% |
| Writer: the script, title, `<<NEXT:>>` | ~400 out | $0.004 | 10% |

About 70% is output, and most of that is reasoning the spec amendment buys on
purpose (§129) - not a lever. The lever was the 13% paid again on every call
for the same instructions.

**Two savings shipped in §179, neither changing a word a listener hears:**

- **Prompt caching on the writer's instructions** (`PROMPT_CACHE=1`, default).
  The ~2,500 identical tokens are marked cacheable; a writer call inside five
  minutes of the last reads them at 0.1x input - about **-$0.0045 per episode
  (-11%)** once traffic keeps the cache warm, and a shorter wait before the
  first word. Below one writer call per five minutes each call pays the 1.25x
  write instead (+$0.0013): `PROMPT_CACHE_TTL=1h` suits sparse traffic (2x
  write, pays off at three calls an hour). The brief's instructions (~630
  tokens) are below Sonnet 5's 1,024-token cacheable minimum and are not marked.
- **Batch pricing on both editions** (`EDITION_BATCH=1`, default). Trending
  (10 episodes, twice a day) and DailyFAM (one per subject, 05:00) send their
  writer calls through the Message Batches API at **50% off every token**. The
  brief stays a live call (it has an 8 s timeout and decides the research).
  An edition finishes when its batch does - most within the hour; one not
  ended in `EDITION_BATCH_WAIT_SECONDS` (3600) is cancelled and its
  unanswered episodes are written live, so a saving never costs an episode.
  `metering` records the discount (`Usage.batch_discount`).

**Other Claude calls.** All are shared, which means one call per deployment
rather than one per listener.

| Call | Where | Frequency | Ceiling |
|---|---|---|---|
| Story/tile composer | `stories.py:1028` | Once per 15-min refresh, only if there are new stories. Also once per Trending edition. | 6,000 output tokens ≈ **$0.06/call max** |
| Category placer | `categories.py:1209` | At most every 2 h (`SWEEP_INTERVAL=7200`, §157), up to 40 new nodes | 4,000 output ≈ **$0.04/call max** |
| Admin question box | `admin_tracker.py:701` | Admin use only | 1,500 output |
| Startup key check | `app.py:140` (`models.retrieve`) | Once per boot | Free |
| Canonical cache key | `cache.py:1638`, Haiku | **Off** (`CACHE_SEMANTIC_KEY=0`) | ~$0.0002/request if turned on |

### 2.2 Exa (retrieval)

> **Current (§274, §357, §423):** Exa is gone. Search is Perplexity, then Parallel as the second look, then GDELT; Perplexity and Parallel are $1 per 1,000 requests (`research.SEARCH_COSTS`), about $0.0015 an episode.

- **How it is used:** every new episode is researched (`SEARCH_MODE=always`).
  Each search is `type="fast"`, `num_results=8`, with highlights
  (`research.py:72`, `config.py:369-371`).
- **Retries:** a thin result buys one more search (`RESEARCH_RETRY=1`).
- **List price:** $7 / 1,000 searches (up to 10 results), plus $1 / 1,000 pages
  of contents. FAM asks for highlights on 8 results.
- **Estimate:** about **$0.015 per search** and **$0.015-0.03 per episode**.
- **Fallback price:** `research.COST_PER_SEARCH = 0.015` is used only when
  Exa's response omits `cost_dollars`. It was 0.005 - a third of list price -
  until §207.
- **Rate limit:** about 10 requests/s per key (`CREDENTIALS.md:159`). FAM will
  not reach it before 100k listeners (see §4).

### 2.3 Chatterbox on RunPod (the voice)

Chatterbox has open weights, so there is no per-character fee. The only cost
is GPU time.

**The GPU cost in `metering.py` is priced at the measured speed** (§207).
`SYNTHESIS_REALTIME_FACTOR` defaults to **4.6** - Chatterbox measured on an RTX
4090 (PROBLEMS.md §75) - and `GPU_USD_PER_HOUR` to **0.69**, RunPod's serverless
flex rate. Until §207 they were 330 (the old CPU voices' speed) and 0.60, which
under-reported every GPU line about 70x. Re-measure on the rented card with
`python verify_voice.py` and override either on Render if it differs.

**GPU time per episode at 4.6x realtime.** An episode is voiced once. Every
replay after that comes from `episode_audio` and never reaches RunPod
(§132, §134).

| Episode | GPU seconds | Serverless 24 GB flex (~$0.69/h, list) | Pod, L4 ($0.39/h, list) |
|---|---|---|---|
| 2 min (every browse surface; `BROWSE_MINUTES=2`) | ~26 s | **~$0.005** | ~$0.003 of a fixed rental |
| 5 min | ~65 s | ~$0.012 | |
| 10 min (the maximum) | ~130 s | ~$0.025 | |

A serverless worker that has gone idle also bills its cold start: container
boot plus a ~10 s model load (`render.yaml` comment). That adds roughly
**$0.002-0.004** to the first episode after an idle period.

**Fixed rental if the pod runs 24/7** (§118 deleted the nightly stop). The
figures are 730 h/month at list prices.

| Card (24 GB class, per `REMOTE_VOICE.md`) | $/h | $/month |
|---|---|---|
| RTX A5000 | 0.27 | **~$197** |
| L4 | 0.39 | **~$285** |
| RTX 4090 (the measurements were made on this) | 0.69 | **~$504** |
| *Default in `metering.py` (`GPU_USD_PER_HOUR=0.69`, §207)* | 0.69 | *$504* |

**The third option: a serverless active worker.** An always-warm worker on
the same serverless endpoint, billed every second at a ~40% discount on flex
(list, 24 GB class: **~$0.47/h, ~$343/month**). It removes the cold start for
the first listener after a quiet spell, and pay-per-second flex workers still
cover peaks above it. On cost alone it beats flex at about **16 GPU-hours a
day** ($11.28/day ÷ $0.69/h); on the one-second spec it is worth it the day
the public can tap. The owner's decision (2026-09-30): stay on pay-per-second
flex for now; `SCALING_TIMELINE.md` says when to add the first active worker.

| Option | $/h (list) | Idle cost | Cold start | Best for |
|---|---|---|---|---|
| Serverless flex (today) | 0.69 | $0 | boot + ~10 s model load | before launch |
| Serverless active worker + flex | 0.47 active, 0.69 flex | ~$343/mo per active worker | none for the first | launch onward |
| Always-on pod (A5000 / L4) | 0.27 / 0.39 | $197 / $285 per month | none | one card of steady load; you scale it yourself |

**RunPod's own API, and its deadlines.** Separate from what synthesis costs.
The app asks RunPod's API where a moved pod is (`voice_control._runpod_pods`,
the `runpod-pod` rung, used only when `RUNPOD_POD` is set). RunPod is retiring
the older surfaces:

| Date | What RunPod changes | What FAM does |
|---|---|---|
| 2026-09-17 | Staged rate limits on REST v1 and GraphQL begin | Nothing: at most one lookup a minute per server |
| **2026-10-27** | GraphQL limited to 43,200/day, 3,600/hour, 180/minute | Nothing: worst case ~1,440/day per server (3%) |
| **2026-11-15** | REST v1 (`rest.runpod.io/v1`) answers 410 Gone | Already asks **REST v2 first** (`RUNPOD_API_URL`, §179); v1 is a later rung until then |
| **January 2027** | GraphQL retired | Delete the v1 and GraphQL rungs (`_pods_over_rest`, `_pods_over_graphql`) |

Synthesis itself goes to the serverless endpoint API (`api.runpod.ai/v2/<id>/runsync`),
which none of this touches: its limits are 2,000 `/runsync` per 10 s and scale
with the worker count - at 100k MAU, peak use is roughly a sixth of it
(estimate). None of these limits has a price: the email changes no cost line.

**Pod or serverless?** `render.yaml` ships `REMOTE_VOICE_TRANSPORT=runpod`,
which is serverless. §118 describes an always-on pod. Confirm which one is
live: `/api/health` reports it.

- **Estimate, compute only:** serverless flex at $0.69/h costs the same as an
  L4 pod ($9.36/day) at about 13.5 GPU-hours/day. At 4.6x that is about 62
  hours of *new* audio a day.
- **In practice:** the 180 s idle timeout and cold starts pull the real
  break-even well below that. `REMOTE_VOICE.md`'s rule of thumb is "cheaper
  below ~4 hours of audio a day".
- **Recommendation:** serverless until the GPU line in `usage_report.py` is
  above about half a pod's monthly rent, then an always-on pod.

### 2.4 Total cost of one episode

> **Current (§423):** about **$0.011** a new episode on demand and **$0.0096** batched (§423; ≈ $0.006 written ahead since §654, section 0.2). The table below is the Sonnet writer's and Exa's.

| Event | Claude | Exa | GPU | Bandwidth | **Total (estimate)** |
|---|---|---|---|---|---|
| New 2-min search episode | $0.040 | $0.015 | $0.005 | $0.0008 | **≈ $0.06** |
| New 10-min search episode | $0.060 | $0.015 | $0.025 | $0.004 | **≈ $0.10** |
| Tap on a live-story tile, brief already warmed | $0.033 | $0.015 | $0.005 | $0.0008 | **≈ $0.055** |
| Trending / DailyFAM episode (written in the background, voiced on its first play) | $0.040 | $0.015 | $0.005 | $0.0008 | **≈ $0.06, once for everybody** |
| Replay of any cached episode with kept audio (Explore, a shared link, a repeat search, the 2nd+ play of a browse tile) | 0 | 0 | 0 | $0.0008 | **≈ $0.0008** |
| Warmed brief (prefetch) | $0.006-0.014 | 0 | 0 | 0 | **≈ $0.01** |

Bandwidth is 2.65 MB per minute of uncompressed PCM (`CREDENTIALS.md:176`),
priced at Render's $0.15/GB overage (list). That puts a 2-minute play at about
5.3 MB, or $0.0008.

**The two numbers that decide everything:**

- A **new** episode costs about **$0.06**.
- A **replayed** episode costs under a tenth of a cent.

So cost per listener is almost entirely the cache-miss rate times $0.06.

---

## 3. Fixed and shared costs per month

### 3.1 Platform

| Item | Setting in repo | List price | Monthly |
|---|---|---|---|
| Render web service | `plan: starter` (`render.yaml:10`): 512 MB RAM, 0.5 CPU, one uvicorn process | $7 | **$7** |
| Render persistent disk | `sizeGB: 1` at `/data` (`render.yaml:198`) | $0.25/GB | **$0.25** |
| Render workspace plan | Not in repo | Hobby includes 5 GB outbound; Pro 25 GB; $0.15/GB after that | varies |
| RunPod network volume | 20 GB recommended (`REMOTE_VOICE.md`) | ~$0.07/GB (verify) | ~$1.40 |
| GPU | See §2.3 | | **$0** serverless idle, or **$197-504** pod |

### 3.2 Data providers

> **Current (§423):** BALLDONTLIE's plan is ALL-ACCESS, $299.99 a month (§419), and Tiingo's redistribution licence $249 a month all in, from launch; Finnhub and API-Sports are removed from the code (§418). The launch licences are GNews Essential, Open-Meteo Standard, BALLDONTLIE and Tiingo, about $632 a month together (§423; $641 with TheSportsDB since §816, section 0.4).

| Provider | What FAM uses it for | Current plan in code | Free-tier ceiling | Next tier (list) |
|---|---|---|---|---|
| **GNews** | Trending edition only | `GNEWS_DAILY_REQUESTS=90`. Uses about 26 requests per edition, 2 editions/day ≈ **52/day** | 100 req/day, 10 articles per call. For development use; check the terms before charging money. | Essential **€49.99/mo**: 1,000/day, 25 articles |
| **API-Sports** | Live scores in episodes plus score lines on story cards, ten sports | A plan **per sport** (`API_SPORTS_TIER`/`API_SPORTS_TIERS`, §180), each shared between both uses, **per process** | 100 req/day **per sport** on the free plans; since §191 swept only for followed leagues while a game is on and somebody is looking (≤ every 15 min) | **$19/mo** for 7,500/day; $29 for 75k; $39 for 150k (`PROVIDER_ROLLOUT.md:108`) |
| **Finnhub** | Market facts plus market-move story cards | Story source every 2 h since §191 (~150 calls/day); quotes delayed 1,200 s | 60 req/min, **personal / non-commercial** | Paid plan per `PROVIDER_ROLLOUT.md` ($11.99/mo quoted there; verify, since Finnhub's commercial pricing is quote-based). Metered price in code: $0.80 / 1,000 calls (`live_sources.py:961`) |
| **Polymarket** | Prediction-market forecasts beside every outcome-dependent episode (§211), plus cards | Keyless; source every 1,800 s; asked beside the live lookup for every question EI marks `outcome_dependent` | Free | n/a |
| **GDELT** | Retrieval fallback rung, story pool discovery | `GDELT=1`; since §211 one background job downloads the 15-minute export files (~200 requests/day, whatever the traffic) into a local copy that everything reads | Free; the export files have no per-address limit (the DOC API's 1 request per 5 s per IP is no longer used) | n/a: no paid plan; none needed |
| **Exa** | Every episode's research, and the last rung of the local-news ladder (§194, known outlets only) | Pay-as-you-go | $10 credit/month (~1,400 searches) | Usage-billed; see §2.2 |
| **NWS** | US weather: forecasts, warnings, observations (§194) | Keyless; fetched on demand, swept 05:00/17:00 in each asked place's own time; warnings live (≤ every 10 min per place) | Free; needs a User-Agent contact (`FAM_CONTACT_EMAIL`) | n/a |
| **Open-Meteo** | Weather outside the US and when NWS fails; place names → county and coordinates (§194) | Only with `OPEN_METEO_API_KEY`; the keyless endpoint is non-commercial and never used in production | Keyless: non-commercial only | API Standard **$29/mo** (1M calls/month); Professional $99 (5M) |
| **Local news RSS** | Town and county outlets' own feeds (§194) | FAM's own collector, every 5 min, only for places asked about in 30 days, each feed at its own rhythm (≥30 min) | Free | n/a. Paid news APIs ($90-550/mo) were priced and turned down |

**Before charging money:** the free tiers of GNews and Finnhub and Open-Meteo's
keyless endpoint are development / non-commercial licences. A paid launch needs
GNews Essential, a Finnhub commercial plan and Open-Meteo Standard whatever the
traffic is: about **$95-100/month** together at list price. Since §207
`/api/health` → `licences.commercial_ready` says whether the deploy is covered
(`GNEWS_PLAN`, `FINNHUB_PLAN`, `OPEN_METEO_API_KEY`).

**Other services** (list prices looked up 2026-10-05):

| Service | What for | Price | Scales with |
|---|---|---|---|
| **Viral Loops** | Waitlist referrals, fraud checks and emails while `WAITLIST=1` (§183) | Start-up $35/mo billed annually ($49 monthly) to 1,000 participants; Plus $99 (5k); Growing $159 (10k); Power $279 (25k) | Waitlist size; cancel at public launch |
| **QuotaGuard Static** | Was a static outbound IP for GDELT (`GDELT_PROXY_URL`, §207); **not needed since §211**, and the setting is deleted | $0 | n/a |
| **Google image model** | Tile pictures, one per category branch (§160) | ~$0.067/image, ≤60/day (`THUMBNAILS_DAILY_IMAGES`) | New category branches, not listeners |
| **Apple Developer Program** | The iOS app and Sign in with Apple | $99/year | Flat |

### 3.3 Background generation (shared by every listener)

> **Current (§423):** on the Haiku writer (§423): rails ~$25, Trending ~$4, $0.17 per active mix subject, a $60 base on Projections. Since §706 the rails edition is off; section 0.5 has the jobs in force.

These run on timers with nobody tapping. Each has a ceiling written in code,
so none of them can run away.

| Job | Schedule | Work | Estimate per month | Hard ceiling in code |
|---|---|---|---|---|
| **Trending edition** (`trending_bank.py`) | 05:00 and 17:00 Eastern | ~26 GNews requests, 1 compose call, **10 episodes** written | 20 episodes/day × $0.055 + compose ≈ **$35-40** | 10 episodes per edition |
| **DailyFAM edition** (`daily_edition.py`) | 05:00 Eastern | One episode per **distinct subject** across every **active** mix (unplayed 48 h is dormant, written on open, §359) | ~$0.0044 × active subjects × 30 on the Haiku writer and brief (§359 estimate). At 400 subjects: **~$36** | None by default since §359 (`DAILY_EDITION_MAX_EPISODES` / `_MAX_DOLLARS` = 0, settable) |
| **Rails edition** (`rails_edition.py`, §359) | 05:00 and 17:00 Eastern | One episode per story the pool **holds** (≤ 96), whatever the audience | ~150 stories/day × ~$0.0044 × 30 ≈ **$20** (estimate) | None by default (`RAILS_EDITION_MAX_EPISODES` / `_MAX_DOLLARS` = 0); bounded by `stories.POOL_STORE` |
| **Story pool** (`stories.py`) | Every 15 min (`STORIES_BACKGROUND_SECONDS=900`); GDELT, trending registry and Polymarket every 2 h (`STORIES_NEWS_INTERVAL_SECONDS=7200`, §156); Finnhub every 2 h and API-Sports on demand (§191) | Composes only stories that are new since the last window - between news sweeps that is new games and new market moves only | Typically **$10-40** | 96 calls/day × $0.06 ≈ $170/mo worst case |
| **Category placement** (`categories.py`) | Every 2 h (§157) | 1 call for new vocabulary, only when something was minted | **≤ $5-15** | 12 calls/day |
| **Prefetch briefs** (`prefetch.py`) | When myFAM is drawn, at most once per 5 min per listener | Warms up to 6 briefs | Grows with listeners until it hits the ceiling | `PREFETCH_DAILY_DOLLARS=2`, `PREFETCH_DAILY_BRIEFS=400` → **$60/mo max** |

The worst case for all background work together is about **$700/month**, with
every ceiling hit every day. A realistic small deployment is **$100-200/month**.

---

## 4. Scaling model

### 4.1 Assumptions

These are **illustrative estimates**, not measurements. Every one of them
should be replaced from `usage_report.py` once there is traffic.

| Assumption | Value | Why |
|---|---|---|
| Searches per monthly active listener | 15 / month | Search is the one surface that writes on a tap |
| Browse plays (myFAM, DailyFAM, Explore) per listener | 30 / month | Mostly served from pre-written, cached episodes |
| Search cache-miss rate | 85% at 100 → 70% at 1k → 55% at 10k → 45% at 100k | Measured: the near-match cache turns a 22% hit rate into 56% on a re-phrasing corpus (§68/§107). More listeners means more overlapping questions. |
| Distinct DailyFAM subjects | 20 → 100 → 300 (cap) → 300 (cap) | The cap is `DAILY_EDITION_MAX_EPISODES` |
| Live-tile episodes written on tap | 300 → 1.5k → 3k → 5k / month | The pool offers ≤40 tiles, shared by everybody |
| Average episode | 2 min, $0.06 new | §2.4 |

### 4.2 Monthly cost by audience size (estimate)

> **Current (§423):** replaced by §423's ≈ $150 / $1,300 / $2,350 / $9,700 a month, and now by section 0.6 (≈ $758 / $1,468 / $2,603 / $10,599). The table below is the Sonnet writer's.

| | **100 MAU** | **1,000 MAU** | **10,000 MAU** | **100,000 MAU** |
|---|---|---|---|---|
| New search episodes | 1,275 | 10,500 | 82,500 | 675,000 |
| Search episodes $ | $77 | $630 | $4,950 | $40,500 |
| Live-tile episodes $ | $17 | $83 | $165 | $275 |
| Trending + DailyFAM + pool + categories + prefetch | $150 | $330 | $700 (every cap hit) | $700 (every cap hit) |
| Plays served (all surfaces) | 4,500 | 45,000 | 450,000 | 4.5 M |
| Bandwidth, uncompressed PCM | 24 GB → **$3** | 240 GB → **$35** | 2.4 TB → **$360** | 24 TB → **$3,600** |
| Render compute + disk | $7 | $25-80 (Standard/Pro) | $80 + re-architecture (see §5.1) | Re-architecture |
| Provider plans (§3.2) | $0 (dev tiers) | ~$90 | ~$100 | ~$100+ |
| GPU, new audio per day | ~3 h audio → **serverless** | ~17 h audio → ~3.8 GPU-h/day → serverless ≈ $80 (already inside the episode $) | ~105 h audio → ~23 GPU-h/day → **2-3 always-on cards** | ~780 h audio → ~170 GPU-h/day → **8+ cards** |
| **Total (estimate)** | **≈ $250** | **≈ $1,200** | **≈ $6,500** | **≈ $45,000+** |
| **Per MAU** | **≈ $2.50** | **≈ $1.20** | **≈ $0.65** | **≈ $0.45** |

What the table shows:

1. **Search cache misses are 60-90% of the bill at every size.** Claude is
   about two-thirds of each miss. The levers, from cheapest to most expensive:
   raise the cache hit rate (near-match tuning, the canonical key), shorten
   the writer prompt (the style example is ~1,550 input tokens on every
   call). Routing the brief to Haiku 5.5 was tried in §227, reversed in
   §249, and made again at medium effort in §261 (about -26% of the Claude
   bill on new episodes, estimated).
2. **Bandwidth becomes the second-largest line at 10k and above.** This is the
   case for Opus over the stream (`IOS_APP.md`). Opus is about 0.2 MB/min
   against 2.65 MB/min, which cuts the bandwidth line about 13x (24 TB → ~1.8 TB
   at 100k).
3. **Background work is capped**, so its share of the bill falls to near zero
   as the audience grows.
4. **Per-listener cost falls with scale.** That is the shared cache working as
   designed.

### 4.3 The free-tier ("free" plan) exposure

Quotas are built, off by default, and were enforced in production from §207;
**off again since §519** (`ENFORCE_QUOTAS=0` on `fam` in `render.yaml`, everyone unlimited for now). No checkout exists: admin
accounts are unlimited, and `POST /api/admin/plan` moves anybody else.

The tiers exist in code (`entitlements.py:219-247`):

| Tier | Episodes | Explore replays | Max minutes |
|---|---|---|---|
| free | 5 / day | 25 / day | 10 |
| plus | 150 / week | unlimited | 10 |
| unlimited | unlimited | unlimited | 10 |

**What an unlimited abuser costs today** (estimate):

- A **single** listener who searches a new 10-minute question continuously is
  paced by `RATE_LIMIT_SECONDS=3.0` with a burst of 3. That is at most ~20
  generations a minute, or **~$2/minute**.
- The measured spread of listener costs is 68x from median to worst
  (PROBLEMS.md §73).
- Turning on `ENFORCE_QUOTAS=1` caps a free listener at 5 episodes/day, which
  is **≤ $0.50/day** even if every one is a new 10-minute episode.

**Done (§207):** on in production. Five a day bounds the worst listener at
~$15/month. Note the free tier counts every episode heard, cached replays
included (`tier-spend`), so tune `FREE_EPISODES_PER_DAY` in the dashboard if
five is too tight for how people actually listen.

---

## 5. Scaling steps and rate-limit thresholds, provider by provider

Each entry gives the ceiling, the point where FAM reaches it (**estimate**
unless marked), and what to do.

### 5.1 Render (web host)

| Limit | Where it bites | Action |
|---|---|---|
| **512 MB RAM** (Starter) | Peak ~313 MB with the embedding model loaded (PROBLEMS.md §131), about 200 MB of headroom. Concurrent streams each hold PCM buffers. Expect trouble at roughly **20-40 simultaneous streams**. | Standard ($25, 2 GB), then Pro ($80, 4 GB). |
| **One process, no `--workers`** (`Dockerfile:96`) | CPU: 0.5 vCPU runs ranking, streaming and zlib for everybody | Same upgrade. Do **not** add `--workers` blindly: API-Sports budgets, the story pool, prefetch ledgers and live captions are **in-process**, so each worker gets its own copy and the daily API-Sports allowance is spent N times. |
| **A service with a persistent disk runs as one instance** (Render documents this) | Scaling out horizontally | The 16 SQLite files on one disk are the ceiling. Past a single Pro instance (~10k MAU) the path is: SQLite → Postgres, kept audio → object storage, and in-process caches → Redis. That is a re-architecture, not a setting. |
| **1 GB disk** | `AUDIO_CACHE_MAX_MB=512` is about **250 minutes** of kept audio. Evicting audio is safe (it costs one re-voicing), but a full disk stops every database. | Grow the disk ($0.25/GB) and raise `AUDIO_CACHE_MAX_MB` with it. At 10 GB, 8 GB of audio is ~4,000 min. |
| **Outbound bandwidth** | Hobby includes 5 GB, which is about **1,900 listening-minutes a month**, so it is already exceeded at 100 MAU | $0.15/GB, or ship Opus |

### 5.2 RunPod (GPU) and Chatterbox (the voice)

| Limit | Where it bites | Action |
|---|---|---|
| **One card runs about 4.6x realtime, one generation at a time** (`REMOTE_VOICE.md`) | A stream must stay ahead of playback. With `REMOTE_VOICE_CONCURRENCY=4`, about **4 listeners hearing new episodes at the same moment** is the most one card can serve before playback outruns synthesis. Replays with kept audio do not count against this. | Serverless: raise **Max workers**. Each worker is one more card, billed only while it works. Pods: add a pod. |
| **Cold start** | First episode after an idle period: container boot plus a ~10 s model load | FlashBoot on. If the wait matters, set Active workers to 1, which bills a card 24/7. |
| **Serverless vs pod cost** | See §2.3; break-even is roughly several GPU-hours a day | Move to pods once the GPU line exceeds about half a pod's rent |
| **Chatterbox itself** | No licence fee and no quota | Only the reference-voice rights (`voice_bank.py` stores a rights record per voice) |

### 5.2a The database

RunPod holds no database - only a ~20 GB volume of model weights. The database
is **eighteen SQLite files on Render's one disk** (every `data_path(...)` in
the code; `scripts.db` also holds kept audio, §132). Options as the audience
grows (list prices looked up 2026-09-30):

| Option | Price (list) | Good for | Catch |
|---|---|---|---|
| **SQLite on the Render disk, grown** (today) | $0.25/GB/mo | to ~10k MAU on one Render Pro instance | a service with a disk runs as one instance: no horizontal scaling |
| **Render Postgres** | Basic ~$6-7/mo; Pro-4gb $35/mo; storage $0.30/GB | the likely move: same provider, private network | moving 18 stores and the in-process caches is a re-architecture, not a setting |
| Neon (serverless Postgres) | $0.106/CU-hour + $0.35/GB, no minimum | spiky traffic; scales to zero | wakes slowly after idle; outside Render |
| Supabase Pro | $25/mo + compute; 8 GB then $0.125/GB | predictable bills | bundles auth/storage FAM already has |
| Cloudflare R2 (kept audio only) | $0.015/GB/mo, **$0 egress** | audio at 10k+ MAU | serving audio straight from R2 would touch the settled no-audio-files rule - discuss first |

Database cost stays under 1% of the bill at every size below; the move is
forced by the one-instance ceiling, not by price.

| MAU | Database | Added per month (estimate) |
|---|---|---|
| 100 | SQLite, 1 GB disk | $0 |
| 1,000 | SQLite, disk grown to ~10 GB | +$2.50 |
| 10,000 | Render Postgres Pro (~$35-60) + R2 for audio (~$1-5) | +$40-65, plus the migration |
| 100,000 | a larger Postgres (~$100-200+) + R2 | +$100-200 |

### 5.3 Claude (Anthropic)

| Limit | Where it bites | Action |
|---|---|---|
| **Org-level rate limits** (requests/min and tokens/min by usage tier; not in the repo) | 2 calls per new episode. At 100k MAU that is about 22k new episodes/day, ~15/min on average and ~100/min at peak. The writer's output tokens/min is the binding number. | Check the tier in the Anthropic console and request a higher tier before launch. **A pool of keys does not add headroom:** the limits are per organisation (`CREDENTIALS.md:154`). |
| **EI timeout 8 s** | On a slow day the brief times out, and the episode continues on the raw query (`Brief.degraded`) | Nothing to do: quality degrades, availability does not |
| **Spend** | Linear in new episodes | The levers in §4.2 |

### 5.4 Exa

| Limit | Where it bites | Action |
|---|---|---|
| ~10 requests/s per key | 100k MAU ≈ 0.3 searches/s on average | None needed. Unlike Anthropic, a second key *does* add headroom. |
| Credit balance | Pay-as-you-go: a card must be on file or search stops | When Exa fails, research falls back to GDELT and says so (`notes.research`) |

### 5.5 GDELT

| Limit | Where it bites | Action |
|---|---|---|
| None that traffic reaches. The DOC API's 1 request per 5 s per shared IP failed every request on 1/10 (§191); since §211 FAM downloads GDELT's 15-minute export files instead: ~2 requests per 15 min (~200/day), whatever the traffic | One background job (`gdelt.sync`, every `GDELT_EXPORT_POLL_SECONDS`=900) keeps 24 hours on the data disk (`GDELT_EXPORT_DB`). The research rung, the story sweep and the trending source read that copy; no listener's tap reaches GDELT. | None. A copy that is empty or over an hour old is reported as an outage (`/api/health` → `gdelt`). |

### 5.6 GNews

| Limit | Where it bites | Action |
|---|---|---|
| Free: 100/day, 10 articles | FAM uses ~52/day (`GNEWS_DAILY_REQUESTS=90` is the guard). A third edition, or more categories or countries, exceeds it. | Essential (€49.99): 1,000/day and 25 articles. This is the licence to use it commercially at all. |
| No fallback | An unactivated or over-quota account gives an empty Trending row (§144) | Watch `/api/health` → trending bank |

### 5.7 API-Sports

> **Current (§280, §290, §423):** removed from the code (§418). Sports are BALLDONTLIE's, ALL-ACCESS at $299.99 a month (§419).

| Limit | Where it bites | Action |
|---|---|---|
| Free 100/day, **shared** between live facts and story cards | One sport's scoreboard refreshes about every 14 min. A second sport halves it. Episode lookups eat into the same allowance. | **$19/mo (7,500/day)** is the cheapest real upgrade in this report: 75x the allowance. |
| Counted **per process** | More than one worker multiplies spend | Set `API_SPORTS_DAILY_REQUESTS` to each sport's plan divided by the number of workers; `/admin` shows API-Sports' own count, which covers every worker |

### 5.8 Finnhub

> **Current (§423):** removed from the code (§418). Markets are Tiingo's, on its redistribution licence at $249 a month all in.

| Limit | Where it bites | Action |
|---|---|---|
| 60 req/min, non-commercial | Story source every 30 min plus episode lookups: far below the rate | Commercial licence before launch |

### 5.9 Polymarket

Keyless and free. It runs every 30 minutes, and episode lookups are cached for
5-15 minutes by status. Since §211 it is asked for every outcome-dependent
episode (a forecast, never evidence), not only elections. No scaling step is needed. The risk is an unannounced
API change: the lookup returns one of its seven "what happened" outcomes and
the episode continues without the fact.

---

## 6. Recommended actions, in order

0. **Done in §179:** prompt caching on the writer, batch pricing on both
   editions, the RunPod lookup on REST v2 ahead of v1's retirement, and a
   per-day request count for every outside service on `/admin`, beside its
   limit and the next plan's. Stage-by-stage triggers are in
   [`SCALING_TIMELINE.md`](SCALING_TIMELINE.md).
1. **Done in §207:** the metering constants (GPU at 4.6x and $0.69/h, Exa's
   fallback at $0.015), quotas enforced in production, a GDELT breaker and
   proxy (both deleted in §211, when GDELT moved to its export files), and a licence check for GNews, Finnhub and Open-Meteo on `/admin`
   and `/api/health` (`licences.commercial_ready`).
2. **Confirm the voice transport:** serverless or always-on pod. It is a
   $0-vs-$200-500/month fixed-cost question, and the repo describes both.
3. **Run `usage_report.py` after the first real month** and replace §4's
   assumptions with measured miss rates and per-episode costs.
5. **Buy the launch plans** before charging anyone (§423): GNews Essential,
   Open-Meteo Standard, BALLDONTLIE (ALL-ACCESS, $299.99/mo) and Tiingo's
   redistribution licence ($249/mo all in). Finnhub and API-Sports are gone (§418).
6. **Plan the Opus transport** before 10k MAU. Bandwidth is the line that
   grows fastest after Claude.
7. **Plan the move off single-disk SQLite** before outgrowing one Render Pro
   instance.

---

## Sources

- **Code:** `metering.py`, `config.py`, `render.yaml`, `Dockerfile`,
  `entitlements.py`, `research.py`, `live_sources.py`, `story_sources.py`,
  `trending_bank.py`, `daily_edition.py`, `prefetch.py`, `stories.py`,
  `categories.py`.
- **Docs:** `METERING.md`, `REMOTE_VOICE.md`, `VOICE_OPTIONS.md`,
  `CREDENTIALS.md`, `PROVIDER_ROLLOUT.md`, `TRENDING.md`, `PROBLEMS.md`
  (§68, §73, §75, §107, §118, §131, §132, §144).
- **List prices, looked up 2026-09-25:**
  - Render: [pricing](https://render.com/pricing),
    [compute plans](https://render.com/docs/compute-plans),
    [outbound bandwidth](https://render.com/docs/outbound-bandwidth)
  - RunPod: [pricing](https://www.runpod.io/pricing),
    [serverless pricing](https://docs.runpod.io/serverless/pricing)
  - GNews: [pricing](https://gnews.io/pricing)
  - Exa: [pricing](https://exa.ai/docs/admin/pricing)
- **Looked up 2026-09-30 (§179):**
  - RunPod API retirement: [SkyPilot's migration PR](https://github.com/skypilot-org/skypilot/pull/10846),
    [RunPod: migrate from API v1](https://docs.runpod.io/api-reference-v2/migrate-from-v1),
    and RunPod's email of the GraphQL limits
  - RunPod serverless limits: [send requests](https://docs.runpod.io/serverless/endpoints/send-requests);
    active workers: [pricing guide](https://flexprice.io/blog/runprod-pricing-guide-with-gpu-costs)
  - Databases: [Render pricing](https://render.com/pricing),
    [Neon vs Supabase](https://neon.com/guides/neon-launch-plan-vs-supabase-pro-plan),
    [Cloudflare R2](https://mecanik.dev/en/posts/cloudflare-r2-pricing-explained-real-costs-vs-s3-and-backblaze/)
  - Claude prompt caching and batches: the Anthropic rate card (Sonnet 5
    $2/$10 per M; cache read 0.1x, write 1.25x/2x; batches 50% off)
- **Re-checked 2026-12-13 (section 0):**
  - Anthropic: the model table (Haiku 5.5 $0.10 / $0.50, Sonnet 5 and 5.5
    $2 / $10, Opus 5.5 $4 / $20 per M tokens) - agrees with `metering.PRICES`
  - RunPod: [serverless pricing](https://docs.runpod.io/serverless/pricing),
    [price cut](https://www.runpod.io/blog/runpod-slashes-gpu-prices-more-power-less-cost-for-ai-builders)
    (16 GB $0.58 flex / $0.40 active; 24 GB $0.69 / $0.48 per hour)
  - Render: [pricing](https://render.com/pricing) (Starter $7, Standard $25,
    Postgres Basic-1gb $19; disk per GB not resolved: $0.25 and $0.30 both seen)
  - Cloudflare R2: [pricing](https://developers.cloudflare.com/r2/pricing/)
    ($0.015/GB-month standard storage, $0 egress)
