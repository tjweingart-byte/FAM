# FAM — Scaling timeline: when to change each service

| | |
|---|---|
| **Status** | Official documentation, v1 |
| **As of** | 2026-12-13 (PROBLEMS.md §179 to §888; first written 2026-09-30) |
| **Audience** | Founders, anyone approving spend or planning a launch |
| **Companion docs** | [`FINANCIAL.md`](FINANCIAL.md) (the unit costs and the arithmetic behind every number here), [`BACKEND.md`](BACKEND.md) (what calls what), [`operations/`](operations/README.md) (how to make each change) |

This is the plan for each outside service FAM uses: what it is on today, the
exact point at which to change it, what to change it to, and what that costs.
Every number is an **estimate** from `FINANCIAL.md` section 0 unless it says
otherwise. Re-check list prices before buying.

## How to read it

A change is triggered by whichever comes first:

- **a stage**, which is about the product (before launch, at launch);
- **a number you can see**, which is about real use. Most of these are on the
  admin page (`/admin`: **Outside services, requests per day** §179, **The
  voice GPU, hours worked a day** §783, **Cost per episode** §654, **Written
  ahead today** §568), in `python tools/usage_report.py --days 30`, or on
  `/api/health`;
- **a date**, when a provider is retiring something.

The MAU figure beside each trigger is where the model in `FINANCIAL.md` 0.6
expects the number to be crossed. **The number wins over the MAU** - the MAU is
a forecast; the number is what happened.

## The stages

| Stage | Means | Rough MAU |
|---|---|---|
| **0 · Now** | Waitlist (`WAITLIST=1`), TestFlight and invited listeners. Quotas off (`ENFORCE_QUOTAS=0`), no money taken | < 100 |
| **1 · Before launch** | The last things to do before the public can tap. Required whatever the traffic | — |
| **2 · Launch** | The public can use it; the first real month | 100 – 1,000 |
| **3 · Growing** | Real, steady daily traffic | 1,000 – 10,000 |
| **4 · Scale** | One server process and one voice card stop being enough | 10,000 – 100,000 |

## Dated deadlines (do not depend on users)

| Date | Service | What happens | Action | Status |
|---|---|---|---|---|
| 2026-10-27 | RunPod GraphQL | Limited to 43,200/day, 3,600/hour, 180/minute | None: FAM's reads (pod lookup, and since §783 the endpoint's worker counts once a minute per server, REST v2 first) stay far under it | Covered |
| 2026-11-15 | RunPod REST v1 | `rest.runpod.io/v1` answers 410 Gone | Pod lookup and worker counts ask REST v2 first (`RUNPOD_API_URL`) | **Done (§179, §783)** |
| January 2027 | RunPod GraphQL | Retired | Delete the v1 and GraphQL rungs in `voice_control.py` (`_pods_over_rest`, `_pods_over_graphql`) and `runpod_endpoint.py`, and their settings | To do in January |

---

## 1. RunPod — the voice (Chatterbox on a GPU)

**Today (§651, §783):** the serverless endpoint (`REMOTE_VOICE_TRANSPORT=runpod`)
with **one always-on (active) worker and one flex worker** on 16 GB cards
(RTX A4500 / RTX 4000 Ada; 24 GB A5000 / 3090 also ticked), Max workers 2,
idle timeout 5 s. The app reads the worker counts from RunPod each minute
(`runpod_endpoint.py`, §783). **Measured: $13.75-14.00 a day** (§784), about
**$420 a month**. The weights are in the worker image (§783). The hybrid - a
pod for the steady voice, the endpoint for overflow - is built and off
(`REMOTE_VOICE_HYBRID`, §784).

| When | Trigger | Action | Cost change |
|---|---|---|---|
| **Stage 0 · now** | The 16 GB card's speed is an estimate (~2.5-3x realtime, §651) | Measure it: `python verify_voice.py` and `--fingerprint` on the card; set `SYNTHESIS_REALTIME_FACTOR` to what the card is (2.75 is §651's estimate, set in §966; `GPU_USD_PER_HOUR` is the billed 0.58 since §966) | $0 |
| **Done (§578, §651)** | One active worker on a 4090 cost ~$40 a day | Moved to 16 GB cards, Max workers 2 | ~$40 → ~$14 a day |
| **As soon as a pod has capacity** | A 16 GB pod is $0.25-0.28/h against $0.58/h for the always-on worker (§784) | `REMOTE_VOICE_HYBRID=1` with the pod pinned or registered (`docs/operations/HYBRID_VOICE_PLAN.md`) | ~$420 → ~$183-204 a month (× 730 h), plus overflow seconds |
| **Stage 2 · launch** | `/admin`'s GPU panel: slow starts (queue + boot over 15 s) or "waiting for the worker" rows | FlashBoot on and a ~30 s idle timeout in the console (§783); raise Max workers by one | flex seconds only |
| **Any stage** | The GPU panel says listeners needed ~16 card-hours a day beyond the always-on workers (§783's advice) | Add an always-on worker (or a second pod under the hybrid: past 12 endpoint hours a day, 24 × 0.28 ÷ 0.58) | +~$420 a month per worker; ~$200 per pod |
| **Stage 4 · ~100k MAU** | ~680,000 new episodes a month (FINANCIAL 0.6): ~570 h of new audio a day, ~200 card-hours at ~2.75x | Always-on workers or pods at the average, flex for peaks. Re-quote against Modal with real numbers | ~$3,000-3,500 a month GPU (estimate) |
| **Any stage** | RunPod reliability disappoints (failed synth, long queues) | Move to **Modal**: the worker is one small container (days of work) | ≈ $0 |
| **Never** | — | A hosted per-character voice: "no hosted voices" (`op-voice`); 5-10x the GPU bill at every size (`VOICE_OPTIONS.md`) | — |

## 2. Claude (Anthropic) — the brief and the writer

**Today (FINANCIAL.md 0.1):** the brief and the writer on `claude-haiku-5-5`
($0.10 in / $0.50 out per million tokens): the brief at medium (ahead too, since §900),
the writer at low on a tap and medium ahead through the Batch API (§654). The
story composer, thumbnails' prompts and the quality grader
follow `MODEL` (`claude-sonnet-5`, $2 / $10); the category calls are on Haiku
since §900. About 1.2¢ per new episode (§966),
$0 per replay. Prompt caching on the writer and batch pricing for everything
written ahead are on.

| When | Trigger | Action | Cost change |
|---|---|---|---|
| **Done (§179, §654)** | — | Prompt caching on the writer (`PROMPT_CACHE=1`); every ahead writer batched (`EDITION_BATCH=1`, `PREFETCH_BATCH=1`) at `AHEAD_WRITER_EFFORT=medium` | -50% on ahead writer calls |
| **Done (§568)** | Three ahead writers, each with its own ceiling | One daily budget over all of them, `AHEAD_DAILY_DOLLARS` (set in the dashboard) | caps ahead spend |
| **Stage 0 · now** | Writer calls rarer than one per five minutes | Optional: `PROMPT_CACHE_TTL=1h` (default `5m`), so a sparse call reads rather than re-writes the cache | ± cents |
| **Stage 1 · before launch** | Rate limits are per organisation and a pool of keys adds nothing | Check the usage tier in the Anthropic console; request the next tier | $0 |
| **Stage 1 · before charging money** | `ENFORCE_QUOTAS=0` on production since §519: nobody is limited | Set `ENFORCE_QUOTAS=1` with the Stripe and App Store plans live (§656, §657): free is one search or Go Deeper a week | caps a free listener's searches at one a week |
| **Stage 2 · after the first real month** | Real miss rate and cost per episode exist in `metering.db` and `/admin` | `python tools/usage_report.py --days 30`; replace the estimates in `FINANCIAL.md` 0.6 | $0 |
| **Stage 3 · ~1k MAU** | Search miss rate above ~60% | Tune the near-match threshold; trial the canonical key (`CACHE_SEMANTIC_KEY=1`, Haiku 4.5, ~$0.0002/request) | -10 points of misses ≈ -$17/mo at 1k, -$1,650/mo at 100k (15 searches × MAU × 10% × $0.011) |
| **Owner's test, not run (§423)** | — | The ahead writer on Haiku high or Sonnet 5.5 medium (FINANCIAL 0.3) | Sonnet: +$23-31/mo on Trending and Start here, +$63-85/mo per 100 mix subjects |
| **Stage 4 · ~100k MAU** | Writer output tokens per minute near the tier's limit | Next usage tier (Priority Tier is not offered on Haiku 5.5 or Sonnet 5) | per Anthropic |
| **Never** | — | Shorten the style example or lower the writer's effort to save money: the writing is the product, and caching makes the example nearly free | — |

## 3. Parallel and Perplexity — every episode's research

**Today (§274, §357):** pay as you go, $1 per 1,000 requests on each
(`research.SEARCH_COSTS`), Perplexity first and Parallel as the second look,
about 1.5 requests per new episode; GDELT below them. Parallel gives $5 of
free credit a month. Counted on `/admin`.

| When | Trigger | Action | Cost change |
|---|---|---|---|
| **Stage 1 · before launch** | A search vendor stops when its balance runs out (research falls to the next rung and says so) | Card on file with auto top-up on both | $0 |
| **Stage 4 · ~100k MAU** | `/admin` shows 429s from either in *failed* | Ask the vendor for a higher limit; the ladder already falls through to the other | $0 fixed |

## 4. Render — the web service, the worker, staging

**Today:** `fam` on **Standard** ($25: 1 CPU, 2 GB, one instance, no
autoscaling, deployed by hand; §339, §762, §764), **`fam-worker`** on the same
plan for the background jobs ($25, §795, `render-worker.yaml`), `fam-staging`
on Starter ($7) with a 1 GB disk. Production keeps nothing on Render's disk:
the stores are in Postgres, kept audio and pictures in R2 (pictures sent by a
signed R2 link, §800).

| When | Trigger | Action | Cost change |
|---|---|---|---|
| **Done (§339)** | Starter's 512 MB was exceeded | Standard | +$18/mo |
| **Done (§795)** | One processor at 80-100%, no listener answered (§794) | Background jobs on `fam-worker` (`FAM_ROLE=worker`) | +$25/mo |
| **Any stage** | `/api/alive` -> `requests.cpu` near a whole core, or 429s with `X-FAM-Refused-By: pace` (§800) | A bigger plan for `fam` (Pro, ~$85, not re-checked). Not a second instance: warm copies and loops are per process (§764) | +~$60/mo |
| **Stage 4 · past one instance** | A bigger plan is not enough | Shared state out of process memory, then several instances (`LOAD_TESTING.md` 5c, step 4) | a re-architecture |

## 5. The databases — Render Postgres, Cloudflare R2, MongoDB Atlas

**Today:** every store in Render Postgres (`DATABASE_URL`, Basic-1gb $19,
`DATABASE_MEMORY_MB=1024`); kept audio and pictures in R2 ($0.015/GB-month,
$0 egress); the history archive and, since §876, the matchup pages' figures
in MongoDB Atlas (Flex).

| When | Trigger | Action | Cost change |
|---|---|---|---|
| **Done (§243, §293, §339)** | SQLite on one disk was the one-instance ceiling | Postgres for the stores, R2 for audio | — |
| **Any stage** | `/api/health` -> `database.fit` says `compact`, or "near the plan's memory" (§764) | Compact first; then the next Postgres plan | per Render |
| **~1,000 MAU** | Atlas emails that the Flex cluster is near its limits | M10 (from $60/mo, MongoDB's pages 2026-11-06, §484; not re-checked) - the owner's decision (`operations/07_MONGODB.md`) | +~$30-50/mo |

## 6. BALLDONTLIE — live scores, standings, matchup pages

**Today:** one BALLDONTLIE account for every league (§277, §280): the
scoreboard, the sports sweep's cards, standings, matchup pages (§865-§875),
player and injury reports. The plan is named by `BALLDONTLIE_TIER` (set in
the dashboard; `free` by default). Limited **per minute**: free 5 requests a
minute (rosters, teams and games only), ALL-STAR 60, GOAT 600. The sweep asks
only `balldontlie_scores.SWEPT` leagues, every 15 minutes while one of their
games is on, else a card read a day (`sweep-on-demand`); `/admin` counts every
request, with a row per league.

| When | Trigger | Action | Cost change |
|---|---|---|---|
| **Stage 1 · before charging money** | The owner's plan (§419, §423) | **ALL-ACCESS, $299.99 a month** | +$299.99/mo |
| **Any stage** | Lookups fail with "this minute's are spent" (`RateLimited`) in `/admin`'s pipeline errors | Check the plan named on BALLDONTLIE's `/admin` row matches the one bought | $0 |

**Changing the plan:** buy it on balldontlie.io (the key does not change);
set `BALLDONTLIE_TIER` on `fam` and `fam-worker` in Render (never on staging,
which spends nothing); redeploy; check `/admin` names the plan, and
`python tools/verify_live.py --domain sports` makes a real lookup.

## 7. GNews — the Trending edition, then the watcher

**Today:** **Essential** (EUR 49.99 a month: 1,000 requests a day, 25
articles, commercial use) - production runs at `GNEWS_DAILY_REQUESTS=950`.
Trending's share comes first (`GNEWS_TRENDING_RESERVE`, 80); the watcher
spends what is left, up to `WATCH_GNEWS_DAILY` (§848). No fallback: a refused
edition is an empty Trending row.

| When | Trigger | Action | Cost change |
|---|---|---|---|
| **Done** | The free plan's licence is for development (`PROVIDER_TERMS.md`, G1-G2) | Essential | +~$54/mo |
| **Any stage** | `/api/health` -> `trending_bank.gnews` shows the watcher refused most days, or more editions or countries are wanted | The next GNews plan, or lower `WATCH_GNEWS_DAILY` | per gnews.io |

## 8. Tiingo — market facts, price cards and stock pages

**Today:** markets are Tiingo's alone (§418; Finnhub is removed). The plan is
named by `TIINGO_PLAN` (`free` by default; set in the dashboard). Prices
spoken to listeners need the redistribution licence; every episode that uses
them ends "Market data powered by Tiingo." (§566). Swept every 2 h
(`sweep-on-demand`), followed tickers included (§714).

| When | Trigger | Action | Cost change |
|---|---|---|---|
| **Stage 1 · before charging money** | The free plan is personal use | **Redistribution licence, $249 a month all in** (§423); `TIINGO_PLAN=redistribution` | +$249/mo |

## 9. GDELT — the fallback research rung and story discovery

**Today (§211, §763):** free, keyless, read from GDELT's 15-minute export
files by one background job (~2 requests per 15 min, ~200/day, whatever the
traffic). Everything else reads that copy; no listener's tap reaches GDELT.

| When | Trigger | Action | Cost change |
|---|---|---|---|
| **Any stage** | `/api/health` → `gdelt.failures_in_a_row` rising, or `newest_age_seconds` over an hour (reported as an outage) | Check `last_error`, and run `python tools/gdelt_probe.py` for one real sync. No paid plan; none needed | $0 |

## 10. Polymarket — forecasts

**Today:** free, keyless, no published cap; asked beside every question EI
marks `outcome_dependent` (a forecast, never evidence, §211).

| When | Trigger | Action | Cost change |
|---|---|---|---|
| **Any stage** | `/admin` shows Polymarket *failed* > 0 for a day | Check for an unannounced API change; the episode already continues without the forecast | $0 |

## 11. Smaller services

| Service | Today | When to change | Cost |
|---|---|---|---|
| TheSportsDB (team logos, §816) | premium key, `SPORTSDB_DAILY_LOOKUPS`=400 | never needs more for logos | $9/mo |
| Open-Meteo (weather outside the US) | keyless, non-commercial | **before charging money**: API Standard, `OPEN_METEO_API_KEY` | $29/mo |
| Viral Loops (waitlist referrals) | while `WAITLIST=1` | cancel when the waitlist closes | -$49/mo |
| Twilio (texts), SMTP mail | let-in notices, password reset | usage-billed; nothing to change by stage | per message |
| Stripe, Apple in-app purchase | paid plans, built (§656, §657) | turn on with `ENFORCE_QUOTAS=1` at launch | per-sale fees |
| Gemini image model (tile pictures) | off on `fam` (`THUMBNAILS=0`); its prepaid credits were spent (§795) | top up and set `THUMBNAILS=1` if new pictures are wanted; capped at `THUMBNAILS_DAILY_IMAGES`=60 a day (~$0.067 each, ≤ ~$120/mo) | ≤ $4/day |

---

## Launch checklist (stage 1, all of it)

1. Hear an episode in the production voice; measure the speed on the rented card (`verify_voice.py`) and set `SYNTHESIS_REALTIME_FACTOR` to it (the price is already the bill's, §966).
2. RunPod: FlashBoot on, idle timeout ~30 s; turn the hybrid pod on as soon as one has capacity.
3. Anthropic: next usage tier requested.
4. Parallel and Perplexity: card on file, auto top-up.
5. Licences before charging money: BALLDONTLIE ALL-ACCESS ($299.99/mo, `BALLDONTLIE_TIER`), Tiingo redistribution ($249/mo, `TIINGO_PLAN=redistribution`) and Open-Meteo Standard ($29/mo, `OPEN_METEO_API_KEY`). GNews Essential and TheSportsDB are already bought.
6. `/api/health` → `licences.commercial_ready` is true.
7. Payments: Stripe's three Prices and webhook, the App Store products (`billing.py`, `apple_iap.py`), then `ENFORCE_QUOTAS=1`; cancel Viral Loops when the waitlist closes.

Fixed monthly cost after the checklist (estimate, FINANCIAL.md 0.4): the voice
~$420 + Render ~$57 + Postgres, R2 and Atlas ~$40-80 + data plans ~$641 ≈
**$1,160-1,200 a month** before any episode; ~$960-1,000 with the hybrid pod
in place of the always-on worker.
