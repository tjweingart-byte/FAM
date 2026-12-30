# FAM — Backend: how the server is wired

| | |
|---|---|
| **Status** | Official documentation, v2 |
| **As of** | 2026-12-13 (code at `Main`, PROBLEMS.md §1-§888) |
| **Audience** | Engineers joining FAM, and anyone who needs to know why a screen shows what it shows |
| **Companion docs** | [`ONBOARDING.md`](ONBOARDING.md) (start here), [`FRONTEND.md`](FRONTEND.md) (the app that calls these routes), [`PRODUCT_HISTORY.md`](PRODUCT_HISTORY.md) (why each piece exists), [`FINANCIAL.md`](FINANCIAL.md) (what each call costs), [`SCALING_TIMELINE.md`](SCALING_TIMELINE.md) (when to change each service), [`DATA.md`](DATA.md) (what is stored), [`algorithm/ALGORITHM.md`](algorithm/ALGORITHM.md) (how Made for you ranks, generated from the code), and the topic files `MYFAM.md`, `TRENDING.md`, `LIVE_FACTS.md`, `LOCAL_NEWS_AND_WEATHER.md`, `REMOTE_VOICE.md`, `WAITLIST.md`, `STAGING.md`, `METERING.md` |

How to read this document:

- Code is cited as `file.py:function` or `file.py:CONSTANT`. Line numbers are
  avoided because they rot; `grep -n` finds any name in a second.
- Every number is labelled: **code** (a constant or default, with where it
  lives), **measured** (from `PROBLEMS.md`), or **estimate**. Prices live in
  `FINANCIAL.md`, not here.
- Where this document and the code disagree, the code wins. Fix the document.
- **Names.** Since §185 the listener sees the rails screen as "DailyFAM" and
  the mixes screen as "myFAM". The code, the API and this document keep the
  old names: **myFAM = the rails** (`/api/myfam`, `topics.py`), **DailyFAM =
  the mixes** (`/api/mixes`, `daily_edition.py`).
- The diagrams are Mermaid. They render on GitHub and in the published HTML.

---

## 1. System at a glance

Two Render services run the same image and code (§795). **`fam`**
(`FAM_ROLE=web`, one instance, `numInstances: 1`, §764) is one FastAPI
process (`app.py`) serving the web app, the API, the admin pages and the
background loops that hand a request something in memory. **`fam-worker`**
(`FAM_ROLE=worker`, `render-worker.yaml`) serves nobody and runs the rest
(`worker_role.WORKER_LOOPS`, §4); it writes a heartbeat the web reports, and
follows fam's commit through its deploy hook (§844). Locally, on staging and
in the tests `FAM_ROLE` is `all`: one process does everything.

Every store is a schema in Render Postgres (`fam-db`, `DATABASE_URL`, §243,
§339) except GDELT's copy, a file on fam's own disk (§763). Kept audio and
pictures are in Cloudflare R2 (§237, §330); the history archive and the
matchup pages' figures are in MongoDB Atlas (§308, §876). Speech is
synthesised on RunPod. Production deploys by hand (§762).

```mermaid
flowchart LR
  subgraph Client["Phone / browser"]
    UI["static/index.html + app.js<br/>fam-audio.js (Web Audio player)<br/>sw.js (offline shell)"]
  end
  subgraph Render["Render: 'fam' (web) and 'fam-worker' (background)"]
    MW["Middleware:<br/>coalesce_reads, security_headers, client_version,<br/>version_prefix, carry_the_session (+ waitlist gate)"]
    APP["app.py routes"]
    PIPE["pipeline.py<br/>PodcastPipeline"]
    GEN["script_generator.py<br/>ScriptGenerator"]
    EI["episode_intelligence.py"]
    RES["research.py / local_news.py"]
    LF["live_facts.py + live_sources.py<br/>+ weather.py"]
    RANK["topics.py ranker"]
    BG["Background loops (§4), split web / worker:<br/>stories, rails and DailyFAM editions, watcher,<br/>trending_bank, push, local_news, weather, GDELT,<br/>voice ahead and supervisor, outboxes, agents"]
    GDF[("gdelt_export.db<br/>(local file)")]
  end
  subgraph Stores["Managed stores"]
    DB[("Postgres fam-db<br/>36 stores")]
    R2S[("Cloudflare R2<br/>audio, pictures")]
    ATL[("MongoDB Atlas<br/>archive, matchup")]
  end
  subgraph Ext["Outside services"]
    CL["Claude API"]
    WEBS["Parallel / Perplexity"]
    GD["GDELT"]
    GN["GNews"]
    AS["BALLDONTLIE (every league)"]
    FH["Tiingo (markets)"]
    TSD["TheSportsDB (team logos)"]
    PM["Polymarket"]
    WX["NWS / Open-Meteo"]
    FEEDS["Local outlets' RSS"]
    GEM["Gemini image model"]
    VL["Viral Loops"]
    WP["Web Push services"]
    PAY["Stripe, Apple IAP"]
    MSG["Mail provider, Twilio"]
  end
  subgraph RunPod
    TTS["Chatterbox worker<br/>voice_worker/"]
  end
  UI -- "HTTPS; raw PCM stream" --> MW --> APP
  APP --> PIPE --> GEN
  GEN --> EI --> CL
  GEN --> RES --> WEBS & GD & FEEDS
  GEN --> LF --> AS & FH & PM & WX
  GEN -- "writer stream" --> CL
  PIPE -- "text chunks" --> TTS
  APP --> RANK --> DB
  PIPE --> DB & R2S
  APP --> PAY & MSG & ATL
  BG --> CL & GN & GD & AS & FH & PM & WX & FEEDS & GEM & VL & WP & TSD
  BG --> DB & GDF & ATL
```

### 1.1 What happens at boot (`app.py:lifespan`)

In order, and none of it can stop the server starting except step 2:

1. `spend_guard.check_loop` - confirms staging's network guard can see the
   event loop (uvloop goes round it, so staging runs `UVICORN_LOOP=asyncio`).
2. `_refuse_an_uncopied_database` - with `DATABASE_URL` set, a Postgres that
   holds no accounts while the disk does stops the boot, so no listener sees
   an app whose accounts seem gone (§254).
3. `tts.warm_up` - pays the in-process voice model's load cost (a no-op for
   `VOICE_BACKEND=remote`). The autocorrect word list and the pronouncing
   dictionary (`hard_words`) warm in threads. FAM's own house episodes go
   into the cache, never awaited (worker).
4. `_verify_credentials` and `_verify_small_models` - one free
   `models.retrieve` call proves the Claude key works; on rejection it
   re-reads `FAM_SECRETS`, then fails over a key pool, then reports
   `credentials.state=rejected` on `/api/health`.
5. `_announce_research`, `_announce_storage`, `_warn_unclaimed_admins` - loud
   log lines if research cannot run, a store would be erased by the next
   deploy, or an admin address nobody holds is configured (§620).
6. The rule-book lock (`agent_rulebooks.load`) and, with `AGENTS=1`, the
   agents' registrations; Netenyahu's round runs on the worker.
7. Starts the hourly tidy (`_tidy_stores_forever`: expired scripts and
   attachments, reference answers, old edition rows; first pass a minute
   after boot, §763) - no purge waits on boot any more.
8. Installs registries: `live_sources.install()` (live-fact providers, plus
   `weather.WeatherSource` when `WEATHER=1`), `trending.install()`,
   `stories.install()` (story-pool sources), `prefetch_sources.install()`.
9. Reads the matchup pages' figures back from Atlas in a thread
   (`matchup.restore_from_store`, §876).
10. Seeds the category tree (`categories.apply_seed`, awaited, no network).
    The worker then grows it (every 10 min, when `categories.is_stale`); the
    web re-reads it every 10 min (§795).
11. The worker starts its heartbeat (`worker_role.beat_forever`); the web
    starts `worker_role.follow_web`, which moves fam-worker to fam's commit
    120 s after boot (§844).
12. Warms the ranker's tile vectors in a thread (`taste_vectors.warm`).
13. Starts the long-lived loops in §4, each where `worker_role.runs_here`
    says, and hands every one to Keith's watch (`incidents.watch_task`, §488).

### 1.2 The middleware stack, outermost first

Starlette runs the last-declared middleware first, so a request passes:

| Order | Middleware | What it does |
|---|---|---|
| 1 | `app.py:coalesce_reads` (§794) | The same GET on `COALESCED_READS` from the same session, asked while it is being built, waits on the build already running. Sheds load with a 503 and `Retry-After` (`SHED_RETRY_SECONDS` = 2) when `SHED_READS_BUILDING` = 120 reads are building, or the request or worker threads are queued past `SHED_THREAD_WAITERS` = 8 / `SHED_QUEUED_JOBS` = 32 (code). |
| 2 | `app.py:security_headers` | `SECURITY_HEADERS` on every response, HSTS over https. |
| 3 | `app.py:client_version` | Reads `X-FAM-Client`. A release that `releases/registry.json` marks `retired` gets **426** (except `/api/health`, `/api/client-status`); `deprecated` is served with `X-FAM-Client-Status`. Unknown or absent is always served. |
| 4 | `app.py:version_prefix` | Rewrites `/api/v1/x` to `/api/x`, so a shipped app's prefixed URL hits the same handler. |
| 5 | `app.py:_time_requests` (§782) | Every request's time by route and what is in flight (`request_times.py`), read by `/api/admin/requests`. |
| 6 | `app.py:_track_memory` (§335) | Each request's change in resident size, for the memory watch. |
| 7 | `app.py:carry_the_session` | Sets the **listener's clock** from `X-FAM-TZ` (`listener_clock.set_for_request`); resolves the session from the HttpOnly cookie or `Authorization: Bearer` (`ACCOUNTS.listener_for`); mints an anonymous session for app pages and `/api/*` (never for `MACHINE_PATHS`: `/api/health`, `/api/alive`, `/api/voice/register`); marks the work as a request for the database pool (`db._FOR_REQUEST`, §574); then runs the **waitlist gate** (`_waitlist_refusal`). |
| 8 | `app.py:compress_pages` (§241) | gzip for text answers, kept per file ETag. Never audio or pictures. |
| 9 | CORS | Only when `API_ORIGINS` is set. |

The waitlist gate, while `WAITLIST=1` (code default `0`; set in the Render
dashboard, never in `render.yaml`): only an `active` account (or an admin)
passes. Anyone else gets a 302 to `/waitlist` (or `/waitlist/me`) for an app
page (`WAITLIST_CLOSED_PAGES`: `/app`, `/index.html`, and `/v/*`), or a
**403** with `X-FAM-Waitlist` for the API. `/` is the website for everybody,
with no redirect (`rule:waitlist-gate`). Open regardless
(`WAITLIST_OPEN_PREFIXES`, `WAITLIST_OPEN_PATHS`): `/api/auth/*`,
`/api/waitlist/*`, `/api/admin/*` (they check their own credential),
`/api/thumb/*`, `/api/image/*`, `/api/logo/*`, `/api/team-logo/*`,
`/api/health`, `/api/alive`, `/api/voice/register`, `/api/client-status`,
`/api/me`, `/api/preferences`, `/api/welcome`, `/api/account` (deletion must
always be reachable), `/api/ambassador`, the two billing webhooks and
`/api/demo/claim`; and the exact audio of a shared episode
(`_shared_episode_request`), a shared playlist (`_shared_mix_request`) or a
sign-up sample (`_welcome_sample_request`).

---

## 2. The life of a search episode

Search is the one surface where a model writes on the tap. Every other
surface does its expensive work **before** the tap (§4). The order of the
steps below is a product rule (CLAUDE.md `spec-amended-for-search`,
`nothing-before-material`): nothing is spoken until the writer holds the
brief and the evidence.

```mermaid
sequenceDiagram
  autonumber
  participant U as Phone
  participant M as Middleware
  participant A as app.py /api/audio
  participant P as pipeline.PodcastPipeline
  participant C as scripts.db
  participant E as EI brief (Claude)
  participant R as Research ladder
  participant L as Live facts / weather
  participant W as Writer (Claude stream)
  participant V as Chatterbox on RunPod
  U->>M: GET /api/audio?q&minutes&surface=search
  M->>M: client check, session, listener clock, waitlist gate
  M->>A: request.state.listener
  A->>A: read limit, plan, quota reserve, pacing, voice
  A->>A: wake GPU (fire and forget) unless audio is kept
  A->>P: stream_pcm(plan)
  P->>C: get(key_for(plan)), else nearest(bucket)
  alt current script with kept audio
    C-->>U: kept Opus: a signed R2 link (replay) or a stream (no Claude, no GPU)
  else current script, no audio
    P->>V: replay sentences through the voice
  else miss
    P->>E: understand() (or a brief prefetch warmed)
    E-->>P: Brief: retrieval query, recency, intent, place, live_domain
    par concurrently
      P->>R: Parallel, Perplexity, then GDELT's local copy (or the local ladder)
      P->>L: live lookup (sports, markets, elections, weather)
      P->>L: Polymarket forecast (outcome-dependent questions, §211)
    end
    P->>W: messages.stream (no tools, EFFORT=low, cached system prompt)
    W-->>P: text, read by _ScriptReader into sentences
    P->>V: 18-45 word chunks, up to 4 in flight
    V-->>U: PCM, headers sent once 1.5 s is buffered
    P->>C: put(script) then put_audio(PCM) at the end
  end
  A->>A: metering row, play event
```

### 2.1 Step by step

| # | Step | Code | What happens | When it fails |
|---|---|---|---|---|
| 1 | **Client check** | `app.py:client_version` | Retired release → 426 with the store link. | n/a |
| 2 | **Session and clock** | `app.py:carry_the_session` | Listener id from the cookie or bearer token, **never** from a parameter (`?user=` is ignored). `X-FAM-TZ` sets what "today" means for every model call this request makes. | A session that cannot be written leaves the request anonymous and unrecorded; it never fails. |
| 3 | **Waitlist gate** | `app.py:_waitlist_refusal` | §1.2. | 403 + `X-FAM-Waitlist`; the app follows it to `/waitlist`. |
| 4 | **Read limit** | `app.py:_read_limit` | `READ_LIMIT_PER_WINDOW` = 60 requests per 10 s per client (code, `config.py`). | 429 |
| 5 | **Plan** | `app.py:_validated_plan` → `script_generator.plan_episode` | Surface from `_play_surface`. Browse surfaces are keyed at `BROWSE_MINUTES` = 1.5 (code, `config.py`, not a setting) and written to their content under a hard cap of 2:15 (`episode_length`, §836, §882); search keeps the selected 1-5 minutes; a tier caps the minutes (`entitlements.max_minutes`, 10 on every tier, code). `episode=` (a history replay, §173) pins one exact episode. | 400/422 on a malformed request, before anything is reserved. |
| 6 | **Pacing** | `app.py:_rate_limit` | A token bucket, `RATE_LIMIT_BURST` = 3, refilled one per `RATE_LIMIT_SECONDS` = 3 s (code). **Skipped** for anything that provably cannot call a model: `cached_only`, `episode=`, or a script already written (`_already_written`). | 429 |
| 7 | **Quota reserve** | `app.py:_reserve` → `quotas.QuotaStore.reserve` | Counts **episodes, not requests** (`episode_key`), against `episode` or, for `cached_only`, the looser `explore` allowance. Enforced only when `ENFORCE_QUOTAS=1` (code default 0; **0 on production too for now**, §519 - it was 1 from §207). Free tier (§656): one search or Go Deeper a week (`FREE_ASKS_PER_WEEK` = 1), tiles and replays unlimited (`FREE_EPISODES_PER_DAY`, `FREE_EXPLORE_PER_DAY` unset = unlimited), half of any mix; every paid plan (`plus`) unlimited (code, `entitlements._build_tiers`). Admin accounts are `unlimited` (`app._tier`). | 429 with `X-FAM-Quota` (the whole verdict) and a sentence naming what the listener was doing (`entitlements.service_label`). |
| 8 | **Voice and pipeline** | `app.py:_episode_voice`, `_make_pipeline` | Search uses the listener's chosen voice; every other surface draws one from the bank (`voice_bank.random_slug`) and keeps it with the episode. `pipeline.origin` records the surface (`search`, `myfam`, ...). | No speech engine at all → 503, refunded. |
| 9 | **Guest gate** | `app.py:_guest_play_gated` | A guest's tap on a myFAM or sample-mix tile plays only **kept audio**. | 403 `X-FAM-Refused-By: account` → the sign-up screen; refunded. |
| 10 | **Wake the GPU** | `app.py:_wake_remote_voice` → `RemoteChatterboxEngine.wake` | Fire-and-forget, so a serverless worker boots while Claude writes. Skipped when the audio is already kept. | Never raises; a miss costs only the cold start. |
| 11 | **Cache lookup** | `pipeline.py:_stream_pcm`, `key_for`, `bucket_for` | `key_for` is **the only key** (query words, minutes, context, research flag; never the voice, never the listener's clock). A new request is served a row only while it is **current** (`cache.ttl_for`); a replay surface (`cached_only`, `episode=`) plays anything **kept** (a week). On a miss, `nearest(bucket, query)` tries a vector near-match (`CACHE_VECTOR`, on). An attached or personal question (`cache.is_shareable`) has no key and is never cached. | `cached_only` / `episode=` with nothing kept → `NotCached` → **409**, refunded. |
| 12 | **Kept audio** | `cache.get_audio`, `pipeline._play_stored` | A current hit whose audio was kept in this voice plays it with no Claude and no GPU (§132): a replay gets a link to the Opus file in R2, signed for `AUDIO_LINK_SECONDS` = 300 s (§252); a first play, or a client that asks for PCM, is streamed through the server. Otherwise the stored sentences are replayed through the voice and the audio is kept this time. | A bucket that fails: voiced again. |
| 13 | **Earlier editions** | `daily_edition.with_earlier_editions` | A dated DailyFAM prompt nobody wrote ahead is told the earlier editions' titles, exactly as the background edition is. | Local reads only. |
| 14 | **EI brief** | `ScriptGenerator.understand` → `episode_intelligence.understand` | One Claude call (`EI_MODEL`, default `claude-haiku-5-5` at `EI_EFFORT=medium` since §261; §227 moved it to Haiku, §249 back to `MODEL`) returning a JSON `Brief`: the retrieval query and a broader one, recency window, intent, story shape, `live_domain` (sports / markets / elections / weather), `place` (a one-town question), `outcome_dependent`, cautions, pronunciations, a provisional title. **Skipped** when prefetch warmed a brief (`prefetch.warm_brief`). `gate` and `apply_named_slot` (e.g. "Sunday Night Football") run on the answer. | No time limit since §602 (`EI_TIMEOUT_SECONDS=0`; a number restores a ceiling). Any failure → `fallback_brief(query)`, `Brief.degraded`; the episode continues on the raw query. |
| 15 | **Evidence** | `ScriptGenerator.prepare` | `asyncio.gather(live_lookup, research, forecast_lookup)` - independent, so they run together. | See 15a-15d. |
| 15a | - research ladder | `ScriptGenerator.research`, `research.ladder`, `research.retrieve` | **Parallel** (`fast`, `SEARCH_NUM_RESULTS` = 10, 5 sources × 3 passages in the packet (§276), more past 2 minutes, code) → if empty or missing what the brief must establish, **one** second look on **Perplexity** (`RESEARCH_SECOND_LOOK`) without the window on `Brief.broader` → Perplexity as a rung if Parallel could not serve → **GDELT** on the broader query, searched in FAM's local copy of GDELT's export files (`gdelt.retrieve`: titles and names, ≥ 2 shared words; only if `GDELT=1`; on in production). `screen_results` drops simulated-league pages and, on sports, unknown outlets once two known ones answered. Every rung that ran is metered. | Each rung is caught (`_retrieve`) and recorded (`fell_back_from`). GDELT is a local read and never reaches GDELT (§211); an empty or stale (> 1 h) copy is recorded as an outage (`ExportStale`). |
| 15b | - local ladder | `ScriptGenerator._research_local`, `local_news.research_local`, `places.resolve` | When the brief names one `place` (§194): the town's own outlets' RSS → the county's → a web search (Perplexity, then Parallel) restricted to known outlets (`include_domains`, results must name the town). **Never GDELT.** The weather is fetched at the same time and used only if the town had nothing. A first question about a town reads its unread feeds inline, bounded at 2.5 s (code, `local_news.refresh_place`). | Town empty → `local_news.gap_line` opens the episode ("no news updates about …"), then the weather, then county news. Nothing at all is still written (§256). |
| 15c | - live lookup | `ScriptGenerator.live_lookup` → `live_facts.lookup` | Only when the brief has a `live_domain`. Providers: BALLDONTLIE (sports, §277; records and places from the league's standings, last and next games from the team's schedule; player and injury reports beside it, §275), Tiingo (markets, `tiingo.TiingoSource`, since §418 replaced Finnhub; credited "Market data powered by Tiingo.", §566), Polymarket (elections), `weather.WeatherSource` (NWS then Open-Meteo, plus live NWS alerts). Seven outcomes (`FACTS`, `NOT_CONFIGURED`, `NO_ENTITY`, `NO_FACTS`, `PROVIDER_FAILED`, `TIMEOUT`, `STALE`); stale data is withheld. **Beside it (§211)**, `live_facts.forecast` asks Polymarket for every question EI marks `outcome_dependent` (not live-domain elections, weather, or a town question): `EpisodePlan.forecast`, rendered after the live block (the articles win), credited as "prediction market - a forecast, not a result", never evidence and never `plan.live`. | `LIVE_TIMEOUT_SECONDS` = 1.5 s per source, `LIVE_TOTAL_TIMEOUT_SECONDS` = 2.5 s (code). The writer is told which outcome happened and never states a result it lacks. |
| 15d | - weather question | `ScriptGenerator.research` | `live_domain == "weather"` skips the article index entirely; the forecast is the evidence. | |
| 15f | - history recall (§308) | `history_archive.look` (started at the top of `ScriptGenerator.research`) → `research.finish_history_look` | Beside the whole ladder, when `ARCHIVE=1`, `ARCHIVE_RECALL=1`, the archive is reachable and a sentence model is installed; never with no brief, on weather or a town question; sports, markets and `outcome_dependent` questions are recalled too (§313), and `FigureGuard` lets an archived figure vouch only for a sentence that says when it was true. Embeds the brief's subject and the query, and asks the archive's `facts` for the nearest (cosine ≥ `ARCHIVE_MIN_SIMILARITY` = 0.45, ≤ `ARCHIVE_RECALL_LIMIT` = 6) published **before** the packet's window and never undated, superseded, or from an article already in the packet. Appended after every other source as one `earlier reporting from FAM's archive - dated background, never a current state` source per article, with its original grade; credited on the sources panel (`archive` retriever). `notes.research.archive` says `added` / `late` / `nothing relevant` / `no web sources`. **With `AGENTS=1` and `RETRIEVER=1`, Sonic replaces it** (`agents/retriever.py`, §403): the same future and the same merge, but read through his own read-only connection (`MONGODB_READ_URI` on Atlas, the file `mode=ro` here), with a lookup chosen by C3P0, the embedding router or code - the node and any fact filed under it (`also_nodes`, §413), then its parent and children, then by meaning, then nothing - and results and values from the live series; oldest first, with an `ArchivePacket` on the notes; any failure is today's recall. Its facts are Consuela's (§399-§402: sentences chosen by number at intake, deduplicated, folded at 90 days) and, since §313, the live providers' data each cached episode used - final results, market states, player reports - written in code by `history_archive.after_episode`, and every final game and watchlist price the sports and markets sweeps see (`history_archive.keep_swept`, §315). | Merged only if back within `ARCHIVE_GRACE_SECONDS` = 0.5 s of the main packet, and for now only beside web sources (a default, not a rule: the contextualizer will decide, §316); any failure is no history and backs the archive off 60 s. |
| 15e | - reference look (§278) | `research.reference_name_for` → `research.retrieve` (`reference_name`) → `wikimedia.lookup` | Beside each rung's search, when `WIKIPEDIA=1` and the brief names one entity (`live_entity`, else a `subject` of ≤ 6 words with no "?"); never with no brief, on an `outcome_dependent` question, weather or a town question. Wikidata resolves the name from its catalogue (exact label or alias; two exact matches told apart by the question's words, else nothing), its statements give the facts in code (born and age on the listener's clock, citizenship, occupation, positions/teams/employers with no end date, an organisation's founding, founders, headquarters and current chief executive), and the summary comes from **Wikimedia Enterprise** (`WIKIMEDIA_ENTERPRISE_USERNAME`/`_PASSWORD`, ≤ `WIKIMEDIA_MONTHLY_REQUESTS` = 45,000 a month, counted in `wikimedia.db`) or Wikipedia's keyless REST summary. Appended after every web source as one `reference encyclopedia - background facts, never a current state` source, dated by its last revision; credited "Wikipedia" / "Wikidata" on the sources panel. Each name's answer is kept 24 h. `notes.research.reference` says `added` / `late` / `no match` / `no web sources`, and `reference_via` the route. | Merged only if back within `WIKIPEDIA_GRACE_SECONDS` = 0.5 s of the main packet, and only beside web sources; any failure is no reference. Each request ≤ `WIKIPEDIA_TIMEOUT_SECONDS` = 2 s, ≤ 3 at once, a 429 backs off for its `Retry-After`. |
| 16 | ~~Refusal check~~ | (deleted, §256) | Nothing is refused for want of evidence: an empty ladder goes to the writer like any thin packet. `research.NoEvidence` and its 503-and-refund handling remain for anything that still raises it. | |
| 17 | **Writer** | `ScriptGenerator.stream_prepared` | One `messages.stream` call (`WRITER_MODEL`, default `claude-haiku-5-5`, `config.SMALL_MODEL`; `EFFORT=low` at a tap, medium ahead of it, §654; **no tools**). The house rules and style example are one cacheable system block (`writer_system`, `PROMPT_CACHE=1`, `PROMPT_CACHE_TTL=5m`, §179); the brief, evidence and question are the user turn. Browse writers answer one JSON object (`angle`, `lede`, `nut_graf`, `body[]`, `close`; `STRUCTURED_SCRIPTS=1`, §882), read sentence by sentence by `structured_script.py`; search and Go Deeper are prose with the same four parts in their prompt. | Exception before the first audio → **502** with `friendly_error`; refunded only if nothing was billed. |
| 18 | **Reading the stream** | `script_generator._ScriptReader` | `<<SAY: Name = respelling>>` lines (before the script) feed the pronunciation lexicon; text after `<<` is held back; sentences are cut on terminal punctuation and passed through `clean_for_speech` (which removes slurs, `content_filter.py`); `OpeningGuard` drops meta-disclaimers in the first `WINDOW` = 6 sentences (code) and logs each drop; a 1.35× word budget is the safety valve. At the end it extracts `<<TITLE>>`, `<<NEXT>>`, `<<SUMMARY>>`, `<<CATEGORY>>`. | Nothing but disclaimer → spoken anyway (`rescue`), never silence. |
| 19 | **Chunking** | `speech_assembly.py` (Phase 6, `STREAMING_PIPELINE=phase6`) | The first complete sentence goes to the voice at once, whatever its length; after that chunks of min 18 / target 28 / cap 45 words (code). `VOICE_CHUNKING=thought` (§975, off) sends a section at a time, 200-350 characters, sized to the audio in hand; `joined` keeps these sizes and counts the audio in hand from the first sound. | |
| 20 | **Voice** | `pipeline._speak_chunk` → `engine.synth(speakable(respell(text)))` | Numbers and initialisms rewritten for speech (`spoken_text.speakable`), hard names respelled (`pronunciation.respell`) - only in what the voice hears; captions, cache and title keep the real text. `RemoteChatterboxEngine` sends the chunk to the endpoint `voice_control` resolved: RunPod serverless `/runsync`, or a pod's `/synth`. Up to `REMOTE_VOICE_CONCURRENCY` = 4 in flight (code). Chunks are seeded from (reference, text), so a sentence is the same audio every time (§176). | `REMOTE_VOICE_TIMEOUT` = 180 s (code, `render.yaml`). A failed endpoint is demoted and the ladder walks on (§3). No engine at all → placeholder **tone**, said everywhere. With `VOICE_GATE` (off; §978, `take_gate.py`) each take is held against the episode's others and a failing one is read again from another seed. |
| 21 | **Preroll and stream** | `app.py:audio` | Chunks are pulled until `PREROLL_SECONDS` = 1.5 s of PCM exists (code), so a failure before that is a proper HTTP error. Then a `StreamingResponse` of raw `audio/L16` (or WAV). Headers: `X-FAM-Cache`, `X-FAM-Episode` (the id the history keeps), `X-FAM-Keepable` (may the phone keep it offline), `X-Sample-Rate`, `X-Stage-Seconds`, `X-Episode-Marks`. | Empty episode → 502, refunded. After the first byte a failure can only be logged; the player notices the short stream. |
| 22 | **Captions and progress** | `live_captions.py` | Each sentence is published as it is voiced, keyed on the cache key, with measured start times; `/api/transcript` reads it, `/api/progress` reads the marks. The title is replaced by the writer's own once it lands. | |
| 23 | **Cache store** | `pipeline._stream_pcm` tail, `cache.put`, `cache.put_audio` | Script, title, thread, summary, category, sources, `sourced_at`, `origin`, `author`, voice. **Current** for `ttl_for(...)`; **kept** for `CACHE_LIFE_SECONDS` = 7 days (code). Audio is kept only after the whole episode went out, only in a production voice, packed as Opus at 24 kbps (§237): with `AUDIO_STORE=r2` (production) uploaded to R2 and only its name kept (§293); without, in the row under `AUDIO_CACHE_MAX_MB` (unset: 512 MB on a disk, 128 MB in Postgres, `cache.audio_ceiling_mb`), LRU. A key re-written with different words archives the old row and audio (`archive_key`). | Demo mode (no key) reads the cache and never writes it. |
| 24 | **Metering and events** | `app.py:_record_usage` → `metering.MeterStore`; `EVENTS.record(play)` | One ledger row per request at the end of the stream (disconnects included), with model tokens, web searches and audio seconds. A `play` event is logged only for an account (`_remembers`). Every outside request is also counted per provider per UTC day (`provider_usage.record`), and every model answer's cost in the day's spend, by what spent it (`provider_usage.spend`, §481). | Recording never fails a request. |

**How `ttl_for` decides "current"** (`cache.py:ttl_for`, from what the episode
was built on, never from the question's words alone): live status
`in_progress` → never current; weather → 1 h (`WEATHER_TTL_SECONDS`); sports
`recap`/`update` short of `final` → never current; `scheduled`,
`outcome_dependent` or a ≤ 1-day window → `CACHE_TTL_VOLATILE` = 2 h; else the
keyword floor (`CACHE_TTL_SECONDS` = 7 days, or 2 h if the words look
volatile). All values code, `config.py`.

### 2.2 Latency, stage by stage

Each step is timed by `episode_marks.EpisodeMarks`. The server logs one
`episode timing` block per non-cached episode at first audio
(`EpisodeMarks.stage_report`, called from `app.py:audio`) and a second line
when the stream ends. The same breakdown rides on `X-Stage-Seconds`.

| # | Stage | Marks | Budget or measured time |
|---|---|---|---|
| 0 | setup: limits, plan, quota, voice, cache lookup | origin → `claude_start` | Near-match scan **8.93 ms** on a miss (measured) |
| 1 | brief | `brief_start` → `brief_ready` | No time limit (§602, `EI_TIMEOUT_SECONDS=0`); per-part seconds, tokens and cache hits in `/api/health` -> `episode_intelligence.parts_usage`. Zero when prefetch warmed it. |
| 2 | evidence | `evidence_start` → `evidence_ready` | Web search ≈ **0.5 s** (Exa's, measured; Parallel and Perplexity unmeasured here). Live: 1.5 s per source, 2.5 s total (code). GDELT: a local read (§211). Local ladder's inline feed read ≤ 2.5 s (code). |
| 3 | writer thinking | `writer_request` → `claude_first_token` | §129 expects this to be **the largest single step**. Not yet measured. Prompt caching shortens it (§179, unmeasured). |
| 4 | first sentence | → `first_sentence` | Model text runs ~16× faster than speech (estimate, §129) |
| 5 | first synthesis | → `first_tts_complete` | Warm: ~2-3 s per 28-41-word chunk on an RTX 4090 (**measured**, `speech_assembly.py`: 0.1086 s/word). Cold serverless worker: boot + ~10 s model load. |
| 6 | first audio | preroll | `PREROLL_SECONDS` = 1.5 s of audio buffered (code) |

| What is known about the total | Result |
|---|---|
| Before §82 and §108 put research and planning ahead of the first word | **0.5 s** to first audio (measured) |
| Phase 6, search to first listen on a warm RTX 4090 | **2.99 s** (measured, `episode_marks.py` docstring) |
| After §108 | "Several seconds by construction"; worst reported up to 45 s (§128) |

**No real post-§128 episode has been timed.** Read the `episode timing`
lines in the Render log, or run `tools/latency_probe.py`.

**The loading screen** (§148) shows the wait honestly. `GET /api/progress`
maps the episode's own marks to steps (`live_captions.PROGRESS_STEPS`):

| Step | Mark |
|---|---|
| contextualized | `brief_ready` |
| retrieved | `evidence_ready` |
| verified | `claude_first_token` |
| written | `first_sentence` |
| generating the audio | client-side, when audio arrives |

Each step stays on screen at least 2 s and audio is held to the fifth; a
replay (`X-FAM-Cache: hit`) skips them.

---

## 3. Failures and fallbacks, per stage

Falling back silently is the one thing the code forbids. Every fallback is
recorded in `notes.research` (`rungs`, `fell_back_from`), `Brief.degraded`,
the live lookup's outcome, the log, and `/api/health`.

| Stage | Failure | What happens | Listener sees |
|---|---|---|---|
| Middleware | Retired client | 426 + store link | Update prompt |
| Waitlist | Not an active account | 302 / 403 `X-FAM-Waitlist` | The waitlist page |
| Limits | Too fast / out of allowance | 429 (`X-FAM-Refused-By: quota` for an allowance) | A sentence saying what they were doing and when it resets |
| Guest | Tile with no kept audio | 403, refunded | Sign-up |
| Cache | Replay with nothing kept | 409, refunded | The card is dropped |
| Brief | Timeout, error, bad JSON | Raw query, `Brief.degraded` | Nothing; a less precise episode |
| Research | Parallel error or empty | Perplexity second look, then Perplexity as a rung, then GDELT's local copy; each rung metered | Nothing |
| Research | Everything empty | Written from knowledge, no evidence block; nothing volatile supplied from memory (§256 deleted the refusal) | An episode |
| Local | Town has nothing | Gap line + weather + county news | A short, honest episode |
| Local | Nothing and no weather | Gap line, then the writer (§256) | A short episode |
| Live facts | Provider down, slow or stale | Outcome recorded; writer told | No invented score |
| Writer | API error before audio | 502, `friendly_error`; refunded only if nothing was billed | The error sentence |
| Voice | Endpoint fails verification | Demoted; next rung | Nothing, or a slower start |
| Voice | No engine at all | Placeholder tone; `/api/health` `interim: true` | A tone, announced as one |
| Stream | Error after the first byte | Logged | A short episode the player flags |

```mermaid
flowchart TB
  subgraph Brief
    B1[Warmed brief from prefetch] -->|none| B2[EI Claude call, no time limit §602]
    B2 -->|any failure| B3[raw query, Brief.degraded]
  end
  subgraph Research["Research (research.ladder)"]
    E1[Parallel, recency window] -->|empty or thin| E2[Perplexity, no window,<br/>Brief.broader]
    E2 -->|empty| G1[GDELT local copy, broader query<br/>outage if empty or stale]
    G1 -->|empty| KN[Write from knowledge<br/>never refused, §256]
  end
  subgraph Local["Local ladder (one town)"]
    L1[Town outlets' RSS] -->|nothing names the town| L2[County outlets]
    L2 -->|nothing| L3[Web search on known outlets]
    L3 -->|nothing| L4[gap line, then weather,<br/>then county news]
    L4 -->|no weather either| L5[gap line, then the writer]
  end
  subgraph Voice["Voice address (voice_control.RUNGS)"]
    V1[pinned REMOTE_VOICE_URL] -->|fails verify| V2[registered worker]
    V2 --> V3["RunPod pod by name<br/>REST v2, v1, GraphQL;<br/>direct TCP preferred"]
    V3 --> V4[serverless endpoint]
    V4 -->|nothing answers| TONE[episode fails with the reason]
  end
```

---

## 4. Background jobs

Every browse surface is built before the tap. These loops are started in
`app.py:lifespan` (or scheduled from a request) and **never awaited by a
request**. All of them catch their own exceptions, and each is watched by
Keith (`incidents.watch_task`, §488): one that stops is an incident.

**Where each runs (§795).** With `FAM_ROLE=worker`, fam-worker runs the
loops in `worker_role.WORKER_LOOPS` - the agents' round, the hourly tidy,
Trending's edition and Start here, local news, weather, kept audio's week,
pictures to the bucket, the two waitlist outboxes, the voice re-deal, house
episodes, the vocabulary's growth and team logos - marked **(worker)**
below. Everything a request reads from memory stays on `fam` (web): the
story pool and the rails edition, the DailyFAM edition and the watcher,
GDELT's download, push, voice ahead and the supervisor, prefetch, the demo
sweep. With `FAM_ROLE=web` and no worker alive, the worker's jobs run
nowhere and `/api/health` -> `worker_role` says so.

| Job | Code | When (all code defaults) | Calls | Produces |
|---|---|---|---|---|
| **Story pool sweep** (web) | `app.py:_refresh_stories_forever` → `stories.refresh` | Ticks every 60 s; sweeps when the pool is `STORIES_BACKGROUND_SECONDS` = 900 s old; also scheduled by `/api/myfam` when stale or when the first look after a quiet spell arrives (`stories.note_demand`). Each source keeps its own floor (below). | The sources due, then one Claude `compose` call (`stories.compose`, `STORIES_MODEL`, effort low, 45 s timeout) | Tiles only (title, angle, category, query) in an in-memory pool (`POOL_SIZE` = 40 shown, `POOL_STORE` = 96 held). **No script.** |
| - GDELT news | `story_sources.GdeltSignals` | Every `STORIES_NEWS_INTERVAL_SECONDS` = 2 h | `gdelt.discover`, `news_clusters`, read from the local export copy (§211); idle until the first file lands | Attention signals with outlet counts |
| - trending registry | `story_sources.TrendingRegistrySignals` | Every 2 h | `trending.py` registry (`TRENDING_SOURCE`; unset in production) | Attention signals |
| - Tiingo (markets) | `story_sources.TiingoSignals` | Every `STORIES_MARKETS_INTERVAL_SECONDS` = 2 h, round the clock (§191) | One IEX request for the 24 symbols of `WATCHLIST` plus followed companies (12 a day); and, since §887, a month of daily closes for up to `STOCK_HISTORY_PER_SWEEP` = 8 followed companies not yet read that UTC day (`tiingo.daily_closes`), under the shared `tiingo.RATION` | Moves ≥ `STORIES_MARKET_MOVE_PERCENT` = 3%; price cards; the stock page's figures in memory (`live_sources.HISTORY`) |
| - Polymarket | `story_sources.PolymarketSignals` | Every 2 h, only if `STORIES_POLYMARKET=1` (on in production) | Gamma API | Prediction-market tiles |
| - BALLDONTLIE | `balldontlie_scores.make_signals` (`Signals`) | **On demand only** (§191): an account drew myFAM within `STORIES_DEMAND_SECONDS` = 1800 s (`idle`), only `balldontlie_scores.SWEPT` (NFL, college football; NBA, men's college basketball, WNBA; MLB; NHL; Champions League, Premier League, La Liga, Bundesliga, World Cup). A league's card is read once per UTC day, then every `STORIES_SPORTS_INTERVAL_SECONDS` = 900 s only while one of its games is on or within 15 min of starting (`due`, `watching`). | One request per league per read; team catalogues once a day (`balldontlie_scores.league_teams`); an endpoint refused is not re-asked that day. Beside the odds, the **matchup figures** (§865-§876, `matchup.py` via `_ask_matchups`, `MATCHUP_STATS=1`): each team's leaders and season stats at most every `TEAM_SECONDS` = 6 h, ≤ `MAX_TEAMS_PER_SWEEP` = 30 teams a sweep, inside the minute's listener reserve; never asked by a page | Game tiles with a `live_line`; matchup figures in memory, written behind to Atlas (`matchup_store`, TTL 36 h) |
| **GDELT export download** (§211, web) | `app.py` → `gdelt.run_forever` → `gdelt.sync` | Every `GDELT_EXPORT_POLL_SECONDS` = 900 s, only if `GDELT=1` | `lastupdate.txt`, then the newest GKG 2.1 file (and up to `GDELT_EXPORT_BACKFILL_FILES` = 8 behind it when the copy is behind); GDELT's domain-by-country list monthly. ~200 requests/day, whatever the traffic | `gdelt_export.db`: 24 h of articles (≤ 1,500 per file) and theme counts, read by every GDELT caller |
| **Trending edition** (worker) | `trending_bank.run_forever` → `build` | 05:00 and 17:00 `America/New_York` (`TRENDING_BANK_HOURS`), catching up on boot after `BOOT_STAGGER_SECONDS` = 60 s; wakes ≤ every 60 s. One worker wins a per-slot claim. | GNews (`trending_bank.collect`; `GNEWS_DAILY_REQUESTS` guard, code default 90, **950 in `render.yaml`**; Trending keeps `GNEWS_TRENDING_RESERVE` = 80 of it and the watcher spends only the rest, §848) → `stories.compose` (category + anchors, §188) → for each of `TRENDING_BANK_SIZE` = 10 stories: EI + research + writer, **writers batched** through the Message Batches API (`claude_batch.run`, `EDITION_BATCH=1`, ≤ `EDITION_BATCH_WAIT_SECONDS` = 3600 s, then live from the prepared plan) | 10 whole scripts in `scripts.db` (`origin="trending"`), current until the edition can no longer be shown (`TRENDING_BANK_MAX_AGE_HOURS` = 36 h + 1 h grace) |
| **Start here write-ahead** (worker) | `trending_bank.write_startup` | Same loop, same slots, **before** the edition (§179) so its deadline is met; `STARTUP_WRITE_AHEAD=1`; needs no GNews key | EI + research + writer (live, not batched) for the 8 `startup.STARTUP_TOPICS` | 8 scripts per slot, current until the next slot + 1 h; the local ninth question is never written (personal). Outcome-dependent briefs and live scores are left for the tap. |
| **DailyFAM edition** (web) | `daily_edition.run_forever` → `build` | 05:00 `America/New_York` (`DAILY_EDITION_HOURS`), boot catch-up after 2 × 60 s; and `daily_edition.schedule_mix` the moment a mix is saved with new subjects (`app._write_mix_ahead`) | One episode per distinct subject across every **active** mix (`daily_edition.subjects`; dormant = unplayed 48 h, written on open, §359), EI on each, told earlier editions' titles; `EDITION_CONCURRENCY` = 6; writers batched as above; no ceiling by default (`DAILY_EDITION_MAX_EPISODES` / `_MAX_DOLLARS` = 0, §359) | Scripts in `scripts.db` (`origin="dailyfam"`) under the key the tap computes; the slot is marked `ready` |
| **Pushes** (§562) | `push.run_forever` → `push.tick`; big stories and finals from `push_stories.py` | Every `TICK_SECONDS` = 60 s, only if VAPID keys and `pywebpush` are present (`/api/push` says why not) | Web Push (`pywebpush`) to each subscription | One "myFAM is ready" a day per person, at their time or a learnt one, **only once the edition is written**, within `GRACE_SECONDS` = 3 h, backing off when unopened; big stories (once an admin approves on `/admin/push`) and a followed team's final, each written first; none between `QUIET_START` = 22 and `QUIET_END` in the listener's zone; recorded in `push_log`; only `active` accounts while the waitlist runs |
| **Category sweep** (worker) | `app.py:_grow_categories_forever` → `categories.sweep` | The worker looks every 600 s and sweeps when `categories.is_stale` (`SWEEP_INTERVAL` = 2 h); the web re-reads the tree every 600 s (`_reload_categories_forever`). With `FAM_ROLE=all`, once at boot and when `/api/myfam` finds it stale | One resolver (`category_resolve.py`), then the placer and the screening agent on what is left | Since §826 **candidates**, not nodes: the owner adds them from `/admin` (§829). A typed subject needs `MIN_LISTENERS` = 3 people (code). No new pictures. |
| **Tile pictures** | `thumbnails.backfill` | After each category sweep, only if `THUMBNAILS=1` (**0** in production) and a Gemini key; up to `THUMBNAILS_PER_SWEEP` = 20; also on demand from `/admin/thumbnails` | Claude scene writer → Gemini image model (`gemini-3.1-flash-image`, falls back to the best image model the key lists) → Claude checker | Pictures per tree node in `thumbnails.db`; flagged ones wait for a person |
| **Prefetch** (web) | `prefetch.schedule_cycle` (from `/api/myfam`) | At most once per `PREFETCH_CYCLE_SECONDS` = 300 s per listener, only after `PREFETCH_QUIET_SECONDS` = 20 s without a live generation | Sources: trending, stories, mixes, feed, threads (`prefetch_sources.py`); `PREFETCH_LEVEL=brief` runs **EI only**; up to `PREFETCH_PER_CYCLE` = 6; ceilings 400 briefs, 50 episodes, $2 a day. Never calls `live_lookup`, never warms anything personal or outcome-dependent. | Briefs in memory for `PREFETCH_BRIEF_TTL_SECONDS` = 1 h; a tap skips stage 1 |
| **Local news collector** (worker) | `local_news.run_forever` → `poll_due` | Every 300 s; only feeds of places asked about in the last 30 days (`DEMAND_SECONDS`), each paced by the outlet's own rhythm; `LOCAL_NEWS=1` | Outlets' RSS (conditional GET, robots.txt obeyed, 8 s timeout), teaser articles fetched | Items in `local_news.db`; feed states (new, healthy, stale, broken, no_feed, blocked, disallowed, excluded, retired) |
| **Weather sweep** (worker) | `weather.run_forever` → `sweep_due` | Wakes every 15 min; sweeps a place at 05:00 and 17:00 in **that place's own time**, while it was asked about in the last 30 days; `WEATHER=1` | NWS (US) then Open-Meteo | Structured forecasts in `local_news.db`; never prefetched into an episode |
| **Voice supervisor** (web) | `voice_control.supervise_forever` | Every `VOICE_SUPERVISE_SECONDS` = 60 s, only with `VOICE_BACKEND=remote` | Verifies the ladder with a real call; RunPod pod listing at most once a minute | The held endpoint, so a moved pod is found before a listener arrives |
| **Viral Loops outbox** (worker) | `app.py:_drain_viral_loops_forever` → `viral_loops.drain` | Every 300 s while `VIRAL_LOOPS_API_TOKEN` is set; also kicked on each sign-up (`_kick_viral_loops`) | Viral Loops register / flag | Delivered outbox rows; 4xx other than 408/429 finished with the error kept |
| **Netenyahu's loop** (§350, worker) | `agents.netenyahu.run_forever` → `tick` | Only with `AGENTS=1`: every `OVERLORD_TICK_SECONDS` = 300 s, at most `OVERLORD_MAX_TASKS_PER_TICK` = 3 tasks, never in the hour after an edition's 05:00 / 17:00 start; each task runs only while its agent may (switch and rule book) | The tasks below, claimed once across servers (`agents.tasks`) | What each task says |
| - Consuela: consolidate (§399) | `agents/housekeeper.py` | Queued by each intake write, and nightly at 01:00 ET; `HOUSEKEEPER=1` | Haiku (`HOUSEKEEPER_MODEL`), 8 articles a call, 5 calls a run; sentence numbers only | A dry run's report in `housekeeper.db` until `HOUSEKEEPER_DRY_RUN=0`; then facts verbatim under the article's nodes and its passages cleared at once (§400) |
| - Consuela: dedupe (§401), comb (§402) | `agents/dedupe.py`, `agents/housekeeping.comb` | 02:00 ET nightly; the comb a page a night every `HOUSEKEEPER_COMB_DAYS` = 7 | Code first; Haiku then Sonnet on plain sentences, a merge needs both | Reversible marks (30 days) - only once `HOUSEKEEPER_DEDUPE_DRY_RUN=0` **and** the eval passed for the models set; merges and conflicts reported in `housekeeper.db` |
| - Consuela: 90-day pass, re-files (§402), totals (§415) | `agents/housekeeping.py`, `demographic_totals.py` | 04:00 ET; re-files when Nando's tree changes; totals at 00:00 ET | None (code) | Old plain sentences folded into one link per article; facts, intake, readings and episodes re-filed (`category_tag.retag`, §404); weekly totals for groups of 100+ in `demographics.db` |
| - Keith: tag sync (§405) | `tag_sync.py` | 05:00 ET, only with `IT_AGENT=1` | `head` on the episode's R2 objects | Drift reported on /admin (`pipeline_errors`, "episode"); never repaired on its own (`tools/tag_sync.py --repair`) |
| **Live series** (§396-§397) | `balldontlie_scores._keep_readings`, `story_sources._keep_prices` | On every sports and markets sweep, only while Consuela may run | none | Every in-game score and quote as a reading in `live_series`, only from approved providers (BALLDONTLIE, Tiingo - never API-Sports or Finnhub) |
| - Keith: rule-book checks (§491) | `agent_checks.py` | inside the incidents round, at most hourly | none: reads `mclovin_flags`, the script cache's titles and filings, the steps table, the settings | A breach is an urgent incident naming the agent (`hold_agent` applies, §490); a rise is a warning; `/admin`'s `agents_watch` |
| - Keith: incidents (§488) | `incidents.py` | every `IT_WATCH_SECONDS` (`netenyahu.FREQUENT`), only with `IT_AGENT=1` | none: reads `pipeline_errors`, the usage monitors' readings, the stores' write status, the background loops, the listener reports | One incident per cause in `pipeline_errors.db` (`incidents`), with a solution plan; `/admin`'s data and `/api/health`; urgent ones emailed once to `IT_ALERT_EMAIL` (§489); observe only |
| - Keith: usage monitors (§483) | `usage_monitors.py` | hourly (`netenyahu.HOURLY`), only with `IT_AGENT=1` | RunPod's `GET /v2/billing`; Atlas's Admin API (`flexClusters/{name}`) and the cluster's `atlasSize` and `serverStatus`; Cloudflare's GraphQL analytics for R2; Render's `/services`, `/postgres` and `/metrics` (all read only, GET) | One reading per service in `provider_usage.db` (`monitor_readings`), `/admin`'s data (`usage_monitors`) and `/api/health`; never acts |
| **Provider counts flush** | `provider_usage.py` | A background thread, at most every `FLUSH_SECONDS` = 10 s | none | Per-provider per-UTC-day counts in `provider_usage.db` |
| **Rails edition** (§359, web) | `rails_edition.run_forever` | **Off by default since §706** (`RAILS_EDITION=0`): a rail tile is a title and a direction, written on the tap. With `RAILS_EDITION=1`, 05:00 and 17:00 `America/New_York` (`RAILS_EDITION_HOURS`), boot catch-up after 3 × 60 s | EI + research + writer for every story the pool holds, batched | Whole scripts, so a rail tap is a cache hit |
| **The watcher** (§706, §712-§716, web) | `watch.run_forever` | Every `WATCH_SECONDS` = 900 s after a 4 × 60 s stagger; never on staging or with no key | The GDELT copy, GNews (`WATCH_GNEWS_DAILY` = 600 a day, inside GNews's allowance after Trending's reserve, §848), the web search (`WATCH_SEARCH_DAILY` = 100), Tiingo; one judge call | Events about followed subjects, which lead Made for you and play in mixes; written ahead (`_watch_made`) |
| **Voice ahead** (§610, web) | `voice_ahead.run_forever` | While the always-on voice is idle (`VOICE_AHEAD_QUIET_SECONDS` = 3 s after a listener), never on staging or a pay-per-second endpoint | The voice worker | Kept audio for written-ahead scripts (`VOICE_AHEAD_ORIGINS`: myfam, dailyfam, trending, startup, push, prefetch), listener first |
| **Tidy** (§763, worker) | `app.py:_tidy_stores_forever` | A minute after boot, then hourly | none | Expired scripts (sent ones held, §612) and attachments, reference answers past 24 h, edition rows past 30 days; `/api/health` -> `database.tidy` |
| **Kept audio's week** (§237, worker) | `app.py:_sweep_audio_forever` | Hourly | R2: a write, read and delete to prove it answers; copies to `kept/`; deletes | Saved, shared or vibed audio kept, the rest deleted after `AUDIO_RECENT_DAYS` = 7 |
| **Pictures to the bucket** (§330, worker) | `app.py:_move_images_to_bucket` | Once per boot, 200 a batch, until a pass moves nothing | R2 | Inline pictures moved out of the stores |
| **Let-in notices** (§587, worker) | `app.py:_drain_notices_forever` | Every 300 s | The mail provider (`mail.py`), Twilio | "You're off the waitlist" email and text, retried |
| **Voice re-deal** (§333, worker) | `app.py:_redeal_voices` | Once per boot | none | Unheard episodes drawn from an older voice bank draw again |
| **House episodes** (worker) | `app.py:_put_house_episodes` → `house_episodes.ensure` | Once per boot | none (no model) | FAM's own episodes ("What Is FAM" and the website's) in the cache under their questions' keys |
| **Team logos** (§819, worker) | `episode_logos.run_forever` | Checks every 6 h (`CHECK_SECONDS`), re-reads weekly (`REFRESH_DAYS` = 7); only with the TheSportsDB key | TheSportsDB | Badges in `episode_logos.db`, waiting for a person on `/admin/episode-logos` |
| **Table demos** (§847, web) | `app.py:_sweep_demos_forever` | Every `DEMO_SWEEP_SECONDS` = 600 s | none | Demo accounts idle past `DEMO_IDLE_HOURS` = 2 erased |
| **Worker heartbeat and follow** (§795, §844) | `worker_role.beat_forever` (worker), `worker_role.follow_web` (web) | A beat every `BEAT_SECONDS` = 60 s (stale after 5 min); the follow once per fam commit, 120 s after boot | Render's deploy hook (`WORKER_DEPLOY_HOOK`) | `worker.db`; `/api/health` -> `worker_role` |

```mermaid
flowchart TB
  subgraph Timers["Timers (America/New_York unless said)"]
    T1["05:00 and 17:00<br/>Start here write-ahead, then trending_bank.build (worker)"]
    T2["05:00<br/>daily_edition.build"]
    T3["tick 60 s, sweep at 15 min<br/>stories.refresh: news, Tiingo, Polymarket every 2 h;<br/>sports (and matchup figures) on demand"]
    T4["05:00 and 17:00 each place's own time<br/>weather sweep"]
    T5["every 5 min<br/>local feeds, Viral Loops outbox"]
    T6["every 60 s<br/>pushes, voice supervisor; every 15 min the watcher"]
  end
  subgraph OnView["When myFAM is drawn (account)"]
    D1["prefetch.schedule_cycle<br/>(1 per 5 min per listener)"]
    D2["categories sweep if 2 h stale<br/>(+ thumbnails if THUMBNAILS=1)"]
    D3["story sweep if stale or demand woke"]
  end
  T1 -->|GNews, compose, EI + search + batched writers| CACHE[("scripts.db")]
  T2 -->|1 episode per subject, EI on each| CACHE
  T3 -->|signals, 1 compose call| POOL[("in-memory story pool")]
  D1 -->|EI brief only| BRIEFS[("in-memory briefs, 1 h")]
  TAP{{Tap on a tile}} --> CACHE
  TAP --> BRIEFS
```

Every browse episode is keyed at **1.5 minutes** (`BROWSE_MINUTES`, code,
not a setting). That is what lets a background-written script match the key a
tap asks for. Its length is then the content's, under a hard cap of 2:15
(`episode_length`, §836, §882; measured mean 67 s on five, §882); a playlist
topic's daily episode is its top five in 90 s (§877). The exception is a Go
Deeper follow-up, which carries its own 1-5 minutes (§170).

---

## 5. Where each section comes from

Every rail is built by `topics.build_feed`, called from `GET /api/myfam`. That
route makes **no model call** and awaits nothing outside the process: it reads
the event log, the cache and the in-memory pools, ranks, records impressions,
and schedules the jobs in §4. A **guest** gets `topics.guest_feed()` - the
evergreen bank on every rail - and nothing on that path can spend.

The ranking of Made for you (taste profile, subject tree, chosen interests,
weights, field and variety rules, the learned re-order) is documented in
[`algorithm/ALGORITHM.md`](algorithm/ALGORITHM.md), which
`tools/algorithm_docs.py` generates from the code. It is not repeated here.

**Common rules** (code, `topics.py`):

- Every rail shows `SECTION_SIZE` = 8 and has no View more (§803).
  `GET /api/myfam/section` still answers installed clients, `VIEW_MORE_PAGE`
  = 16 at a time; Refresh deals the next 16 of the same ranking
  (`page_section`).
- A choosing rail runs taste → `ready_first` (written tiles first; a sort,
  never a filter) → no repeats (`is_repeat`).
- Fill order: Trending first (outside the loop), then `FILL_ORDER` =
  `missed → from_history → followers → might_like → most_played`. Display
  order: Made for you, Trending, What you missed, Most played today, Friends.
  `might_like` is ranked but `UNSHELVED`.
- Only Made for you is topped up (`RAIL_MINIMUM`). Every other rail is
  honestly empty rather than invented.
- A written live-story or startup tile is renamed and re-categorised from its
  episode (`app._name_written_tiles`, `_categorise_written_tile`, §161/§189).

```mermaid
flowchart LR
  subgraph Inventories
    TB["Trending edition<br/>(GNews, twice a day)"]
    LP["Live story pool<br/>GDELT, BALLDONTLIE, Tiingo, Polymarket"]
    BANK["Evergreen bank, 28 topics<br/>(guests; topics.TOPIC_BANK)"]
    ST["Start here set, 8 questions<br/>(+1 local)"]
    CACHE[("scripts.db + play log")]
    GRAPH[("follow graph")]
    MIX[("mixes.db")]
  end
  TB --> TR[Trending]
  LP --> MFY[Made for you]
  BANK --> MFY
  ST --> MFY
  CACHE --> MP[Most played today]
  CACHE --> FR[Friends]
  GRAPH --> FR
  CACHE --> MI[What you missed]
  CACHE --> EX[Explore chips]
  LP --> EXL[Explore Sports / Markets rails]
  CACHE --> TS[Trending searches]
  CACHE --> CAT[A-Z catalogue]
  MIX --> DF[DailyFAM mixes]
  LP --> NX[Go Deeper sheet]
  BANK --> NX
```

| Section (listener's name) | Endpoint | Source | Path | Fallback / empty state |
|---|---|---|---|---|
| **Made for you** | `/api/myfam` | `browse_inventory`: guest = live pool + bank; account = live pool + startup set; the watcher's events about followed subjects lead (§706). `made_for_you_candidates` ranks every live story the pool holds. | Since §705 on **chosen topics alone** - no listening, place, crowd or learned order (`rule:mfy-chosen-only`); the subject one step up (`chosen_kin`) at most twice, after theirs, never another sport (§713, §886); with nothing chosen, **Start here** (`taste_source: startup`) → `diversify(strict=True)`, ≤ `MAX_PER_FACET` = 2 per heading → no repeats. A live story only when it names something followed; no minor-league game from another continent unless followed (`_far_minor_league`). Yesterday's unplayed drop (§747). See ALGORITHM.md. | Topped up to 8 (`RAIL_MINIMUM`) from evergreen tiles (`_rail_fallback`, `_fill_to_minimum`), **never the live pool**. |
| **Trending** | `/api/myfam` | The GNews edition only (`trending_bank.stories_now`) | `trending_for` (a heard story becomes a "what's new" follow-up after 6 h, or is dropped) → `world_inventory` → `rank_world` on outlet count and country only (`WORLD_LOCAL_SLOTS`). Cards carry no place. Eight tiles, no View more (§803). | **None by design**: empty row with `trending_bank.empty_reason()`. |
| **What you missed last week** | `/api/myfam` | Cached episodes others played 3-7 days ago (`MISSED_WINDOW` = 7 d, `MISSED_QUIET` = 3 d) that this listener never heard | `rank_missed`; excludes live-feed, story-pool and Trending episodes | None, no top-up |
| **Most played episodes today** | `/api/myfam` | Play log joined to **cached** episodes | `rank_most_played`, `MOST_PLAYED_WINDOW` = 24 h, a finished listen once per question | None. `tools/seed_demo.py` fills it for a demo. |
| **What your friends are listening to** | `/api/myfam` | `social.circle_of`: mutual follows first, then follows; their plays within `FRIENDS_WINDOW` = 14 d or episodes they authored | `rank_friends`, cached only | Empty with `has_circle`; ends in "Find new friends". Never strangers. |
| **Friends' faces row** | `/api/circle` | `_circle_row`: friends with a vibe in the last 24 h first (`CIRCLE_VIBE_WINDOW`), up to `CIRCLE_MAX` = 12 | Same rows as `/api/profile`'s `circle` | `[]` for a guest or nobody followed |
| **Pick up where you left off** | `/api/godeeper` | `saved.progress` (episodes under 60% heard, `RESUME_MAX_FRACTION`) and `EVENTS.open_threads` (finished episodes' `<<NEXT>>` prompts), last `GO_DEEPER_WINDOW_SECONDS` = 24 h | Read only; X writes `dismissed` (`/api/godeeper/dismiss`), which nothing else reads | Fewer than four is honest; account only |
| **DailyFAM mixes** (shown as "myFAM") | `/api/mixes`, `/api/mixes/public` | `mixes.db`: followed subjects (`f:nfl`, `f:nfl~Eagles`), typed topics; other listeners' public mixes | Each item carries the server's dated `prompt` and `minutes`, so the tap hits the 05:00 edition's script | Not written ahead (new, over a ceiling, failed) → the tap writes it like a search. Account only; guests see `/api/mixes/sample`. |
| **Explore** (a tab of myFAM, §691, §726) | `/api/explore/live`, `/api/myfam` | Sports and Markets rails (the listener's followed teams or stocks first, then what is popular, `topics.score_rails`), then category chips over the cache | A game card opens its matchup page (`/api/live/matchup`, §865), a price card its stock page (`/api/live/stock`, §887); a category plays in the player. The old Explore reel (`/api/explore`) is out of the app and kept only for installed clients (`rule:explore-reel`). | Cache only; never generates. |
| **Go Deeper** | `/api/next` | The episode's `<<NEXT>>` line (`scripts.thread`, a headline, the way down) and `<<THREADS:>>`, read with `cached_only` | Offered on every player as a box with a 1-5 minute length; sending it writes a new episode with the parent as `context` on surface `other`, which reads the parent's script and leaves out its articles (§807) | No line → filled after the store if missing (§807); otherwise none. The title-built chip is gone. |
| **The Go Deeper sheet** (after an episode, §886) | `/api/nextup` | `browse_inventory` | One sheet. Lead = Go Deeper's suggestion drawn as the old grid's lead tile with the yellow pill (§884), then the album's next, then `rank_next_up`: `rank_from_history` seeded with the just-heard tags at `JUST_HEARD_WEIGHT` = 3 → `rank_followers` → `rank_most_played` → the inventory ignoring "played". **Nothing starts itself** (§686); it stays till left (§694). A queued episode plays first. | The chain is the fallback. |
| **Trending searches** | `/api/searches/trending` | Searches by distinct listeners in the last `TRENDING_SEARCHES_WINDOW` = 2 h (`EVENTS.searches_since`), joined to **current**, searched, non-explicit cached episodes whose key a bare search would compute | Up to `TRENDING_SEARCHES_MAX` = 8 returned (the client draws 5) | Empty list, drawn as nothing |
| **A-Z catalogue** (bookshelf button) | `/api/myfam/catalog` | `cache.recent(1000, exclude_author=listener)`, every surface | One row per title, A to Z with a letter | Empty or "could not load" with Try again |
| **Search DailyFAM** | `/api/myfam/search` | Same rows | `cache.rank_similar`: word overlap, then embedding cosine, then plays | "Search FAM for it" |
| **Sign-up samples** | `/api/welcome` | Top of `rank_most_played` with **kept audio**, `WELCOME_SAMPLES` = 3, memoised 60 s | Played replay-only, also on `/waitlist` | Hidden when none |
| **Interest page** | `/api/interest` | Kept episodes on one interest, freshest first | | Generates nothing |
| **SearchFAM** | `/api/audio?surface=search` | The typed or spoken question (spell-corrected whole at send) plus attachments | §2 | §3 |

---

## 6. Outside services: every call site

| Service | Called from | Conditions | Used for | When it fails |
|---|---|---|---|---|
| **Claude** | `episode_intelligence.understand` | `EPISODE_INTELLIGENCE=1` (default) | The brief, on every search, prefetch, Trending, Start here and DailyFAM episode | Raw query, `Brief.degraded` |
| | `ScriptGenerator.stream_prepared` | Every new episode | The writer (`WRITER_MODEL`, Haiku 5.5 by default; stream, cached system prompt) | 502; demo mode (no key) serves a canned script and says so |
| | `claude_batch.run` | `EDITION_BATCH=1` | The writers written ahead - the Trending edition (`trending_bank`) and prefetch (`prefetch`) - at batch price (`rule:writer-savings`) | Whatever is unanswered is written live from the prepared plan |
| | `stories.compose` | `STORIES_COMPOSE=1` | Tiles for the story pool and the Trending edition | `stories.template()` tiles |
| | `categories.py` placer | `CATEGORIES=1` | Placing new vocabulary nodes | Keyless, shallower tree |
| | `thumbnails.py` (scene writer, checker) | `THUMBNAILS=1` or an admin Paint | Picture prompts and inspection | Run stops with the reason in `last_run` |
| | `admin_tracker.py` | An admin asks a question | One read-only SELECT | Built-in recipes, then the error |
| | `cache.py` canonical key | `CACHE_SEMANTIC_KEY=1` (off) | A canonical cache key | Exact key |
| | `app.py:_verify_credentials` | Boot | `models.retrieve` (free) | `credentials.state` on `/api/health` |
| | `agents.models.ask` → `agents/adapters/anthropic_adapter.py` (§347) | `AGENTS=1` and the agent's own switch (all off); the rule-book lock passes (the owner signed the rule books, §352) | Every agent call - none built yet | The step runs as before the agent; the status is written to `metering.db`'s `agent_calls` |
| **Parallel / Perplexity** | `research._retrieve_blocking`, `_second_look` | `PARALLEL_API_KEY`, `PERPLEXITY_API_KEY`; `RESEARCH_BACKEND=parallel` (default) | Rung 1 of every researched episode, and the second look | Perplexity, then the GDELT rung |
| | `ScriptGenerator._research_local` (`include_domains`, `must_name`) | A one-town question | Rung 3 of the local ladder; files new outlets as `mention` | Gap line |
| **GDELT** | `gdelt.run_forever` → `gdelt.sync` | `GDELT=1`, every `GDELT_EXPORT_POLL_SECONDS` = 900 s | The only job that downloads from GDELT: the newest 15-minute GKG export file (named by `lastupdate.txt`), ≤ 8 behind it when behind, ~200 requests/day; 24 h kept in `gdelt_export.db` (§211) | Failures counted on `/api/health`; readers report the copy stale |
| | `research.retrieve_with_gdelt` → `gdelt.retrieve` | `GDELT=1` (on in production) | Research rung 2, from the local copy | Knowledge |
| | `story_sources.GdeltSignals`, `GdeltTrendingSource` | `GDELT=1`, every 2 h | Story-pool discovery and outlet counts, from the local copy | Other pool sources |
| | cross-check | `GDELT_CROSS_CHECK=1` (off) | Additive evidence | n/a |
| **MongoDB Atlas** (§308) | `history_archive.AtlasBackend` (intake and links after each cached episode; Consuela's jobs; the recall from `research`) | `ARCHIVE_BACKEND=atlas` + `MONGODB_URI` (production only; staging is forced to `sqlite`) | `intake`, `episode_sources`, `facts` (with `node_id`, `node_path`, `also_nodes`, §396, §413) and `live_series` (§396) collections; Atlas Vector Search index `facts_vector` (384-d cosine, scalar quantisation, filters incl. `node_id`). `tools/archive_setup.py` creates and verifies it | The archive backs off 60 s; episodes are unchanged |
| | `agents.retriever.ReadOnlyAtlas` (Sonic, §403) | `RETRIEVER=1` + `MONGODB_READ_URI` - a second Atlas user with only `read` (`ARCHIVE.md`, step 7; set on production 12.10, §844) | `find` and `$vectorSearch` on `facts` and `live_series`; never `intake`, never a write | Today's recall |
| | `matchup_store.py` (§876) | `MATCHUP_STORE=1` and the archive on Atlas; off on staging | Collection `matchup` in the archive's database: the matchup pages' figures, written behind memory in batches (`bulk_write`), read at boot and for a pairing memory lacks (≤ once a minute a pairing, ≤ 1.5 s); TTL index on `expires` | Memory's answer stands; `/api/health` -> `matchup.store` |
| **Cloudflare R2** (§237, §404) | `audio_store.R2AudioStore` | `AUDIO_STORE=r2` (production) | Kept audio; each object carries `x-amz-meta-category-node` and `-episode` when Nando filed the episode; a re-file copies it onto itself with new metadata (`set_metadata`); Keith's sync reads it with `head` | Voiced again on the next play |
| **Wikipedia / Wikidata** (§278) | `wikimedia.lookup` (from `research.retrieve`) | `WIKIPEDIA=1` (default); Enterprise when `WIKIMEDIA_ENTERPRISE_USERNAME`/`_PASSWORD` are set | The reference look: Wikidata search + entity + labels, then the summary (Enterprise, else `en.wikipedia.org/api/rest_v1/page/summary`); 24 h cache per name | No reference; the packet is unchanged |
| **GNews** | `trending_bank.collect` → `gnews.Client`; `watch.py` | `GNEWS_KEY`, `TRENDING_BANK=1`; `GNEWS_DAILY_REQUESTS` (code 90, `render.yaml` 950), Trending's reserve first (§848) | The **only** source for Trending; the watcher's headlines | Empty row with a reason; last edition stays up |
| **BALLDONTLIE** (every league it covers: NFL, NBA, WNBA, NHL, MLB, college football, basketball and baseball, European soccer, Champions League, MLS, World Cup, Formula 1, UFC; §277, §280) | `balldontlie_scores.ScoreBoard` | `BALLDONTLIE_API_KEY`; a sports brief | Live state, records and places, last/next games inside an episode | Outcome recorded; never a result it lacks |
| | `balldontlie.PlayerReports` (§275) | `BALLDONTLIE_API_KEY`, `PLAYER_FACTS=1` | A player's season figures and injury reports, beside the scoreboard (injuries last, stars only, §882) | Its own block, or nothing |
| | `ScoreBoard.resolve` for a league (§883) | A league named by its own words (`live_route.leagues_in`) | Its finals of the last `RECENT_DAYS` = 7 days, newest `RECENT_FINALS` = 12, and the top `TABLE_TOP` = 4 of its table; a team's lookup adds its `EARLIER_FINALS` = 3 | Outcome recorded |
| | `matchup.py` (§865-§875) | `MATCHUP_STATS=1`; inside the sports sweep only | Season leaders and team stats per league (NBA, WNBA, college basketball and football, NFL, soccer, NHL, MLB's starting pitchers) | Blank rows, never a wrong number |
| | `balldontlie_scores` `Signals` | On demand, followed leagues only (§4) | Game tiles with `live_line` | Other pool sources; failures kept in `balldontlie_scores.FAILURES` |
| | the plan | One flat plan (`BALLDONTLIE_TIER`: free 5/min, all-star 60/min, goat 600/min); an endpoint above it is never asked (`ENDPOINT_TIERS`) | | `RateLimited`, `TierRefused`, `AccountRefused` |
| **Tiingo** (since §418; Finnhub removed) | `tiingo.TiingoSource` (a `live_sources.MarketsSource`) | `TIINGO_API_KEY`; the subject looks like a listing | Quotes inside a markets episode, credited "Market data powered by Tiingo." and first in the sources (`rule:tiingo-credit`) | As above |
| | `story_sources.TiingoSignals` | Every 2 h; the watcher on demand | Market-move tiles and price cards; a month of daily closes for followed companies (§887, ≤ 8 a sweep) | Other pool sources; a refusal ends the round (`tiingo.RATION`) |
| **TheSportsDB** (§816-§846) | `episode_logos.py`, `team_logos.py` | `SPORTSDB_API_KEY`; weekly; `SPORTSDB_DAILY_LOOKUPS` = 400 | Team and league badges, stored and approved by a person before any card or episode wears one | No logo |
| **Polymarket** | `live_sources.PolymarketSource` (`live_facts.forecast`) | `LIVE_ELECTIONS_PROVIDER=polymarket` (production) | Odds inside an elections episode, and since §211 a forecast beside every outcome-dependent episode; markets found by Gamma's `/public-search` on the brief's subject words, else the 100 busiest | As above; never evidence |
| | `story_sources.PolymarketSignals` | `STORIES_POLYMARKET=1` (production) | Prediction-market tiles | Other pool sources |
| | the sports sweep's odds (§865) | A game before it starts | A game card's and matchup page's line (spread, favourite's chance, total) | No line |
| **NWS** | `weather.fetch` (points → forecast, alerts, latest observation) | `WEATHER=1`; a US place | Weather episodes, local-gap weather, the sweep; live alerts on every US ask (`WEATHER_LIVE_ALERTS=1`) | Open-Meteo |
| **Open-Meteo** | `weather.fetch`; `places.resolve` (geocoding) | `OPEN_METEO_API_KEY` (production) or `OPEN_METEO_KEYLESS=1` (dev only) | Weather outside the US or when NWS fails; place names → county and coordinates | No county / no weather for an unknown town |
| **Local outlets** | `local_news.poll`, `refresh_place` | `LOCAL_NEWS=1`; places asked about in 30 days | Town and county news | Feed state machine; `/api/admin/local-news` |
| **Gemini (image)** | `thumbnails.py` | `GEMINI_API_KEY`; `THUMBNAILS=1` or admin Paint | Tile pictures | The line drawing |
| **Viral Loops** | `viral_loops.drain` | `VIRAL_LOOPS_API_TOKEN` | Waitlist referrals, fraud flags, email | Outbox retries; `/api/health` `waitlist.outbox_pending` |
| **Web Push** | `push.py` via `pywebpush` | VAPID keys + `VAPID_SUBJECT` | "myFAM is ready", big stories, followed finals | `/api/push` says `available: false` and why |
| **Mail (SMTP) and Twilio** | `mail.py`; the let-in notices | `SMTP_HOST` and its credentials; `TWILIO_ACCOUNT_SID`, `TWILIO_FROM` | Password-reset codes (§244), `.edu` codes, "you're off the waitlist" email and text (§587) | `/api/health` -> `mail`, `sms` say why not; the notice outbox retries |
| **Stripe** (§656) | `billing.py` | `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET` | Checkout, the customer portal, signed webhooks that set a plan | No checkout; `/api/plans` says so |
| **Apple** (§657) | `apple_iap.py`; `oauth.py` | StoreKit 2 transactions and App Store Server Notifications v2; Sign in with Apple | The iPhone's plans; sign-in | The plan is unchanged |
| **Render deploy hook** (§844) | `worker_role.follow_web` | `WORKER_DEPLOY_HOOK` (production only) | Moves fam-worker to fam's commit, once per commit | Reported in `/api/health` -> `worker_role.follow`, never retried |
| **Google / Apple** | `oauth.py` (JWKS) | Configured audiences | Verifying sign-in tokens | `/api/health` `oauth` says why |
| **RunPod** | `remote_voice.RemoteChatterboxEngine.synth` via `voice_control.current` | `VOICE_BACKEND=remote` (production; `REMOTE_VOICE_TRANSPORT=runpod`) | Every first voicing | Next rung; then the episode fails with the reason |
| | `_wake_remote_voice` | No kept audio for this episode | Warming a sleeping serverless worker | n/a |
| | `voice_control._runpod_pods` | `RUNPOD_API_KEY` + `RUNPOD_POD`; ≤ once a minute | Finding a moved pod: REST v2 (`RUNPOD_API_URL`), then v1 (RunPod answers 410 since 2026-11-15), then GraphQL (retired January 2027) | Registered / serverless rungs |
| **Chatterbox** | `voice_worker/` on RunPod; `tts.ChatterboxEngine` in-process on a GPU host | A worker that passes `verify` (and matches `VOICE_REFERENCE_FINGERPRINT` when set) | Speech | **Placeholder tone**, never a lesser voice |
| **Render** | The host; called only by the deploy hook (above) and Keith's usage monitor | n/a | `RENDER_GIT_COMMIT` feeds `/api/health` `build`; `X-Forwarded-Proto` builds share links; Postgres `fam-db` holds every store but GDELT's copy | n/a |

Every request to BALLDONTLIE (and per league), Parallel, Perplexity, GDELT, Polymarket, GNews,
Tiingo, Wikidata and Wikipedia, NWS, Open-Meteo, the local feeds, Claude,
Gemini, R2 and X is counted, with failures, per UTC day in
`provider_usage.db` and drawn on `/admin`.

---

## 7. Every HTTP route

358 routes, from every `@app.<method>` and `@app.api_route` in `app.py`
(counted 2026-12-13; there are no routers), plus the static mount at `/`
(`static/`). Every `/api/x` is also served at `/api/v1/x`. "Account" means the
handler refuses a guest (`_require_account`, 401); "admin" means
`_require_admin` (admin session cookie or `FAM_ADMIN_TOKEN`, else **404**).
Where a route had no line here before, its line is the first sentence of its
docstring; `grep -n '"<path>"' app.py` finds the handler.

### Listening

| Method | Path | What it does |
|---|---|---|
| POST | `/api/voice/wake` | The app came back to the foreground: start a GPU booting now (§329). |
| POST | `/api/spell` | Autocorrect a word or a whole question. |
| GET | `/api/voices` | Voices this server can speak in, and the listener's. |
| POST | `/api/voices/choice` | Keep the voice searches are spoken in. |
| POST | `/api/script` | Write a script without audio (paced, counted as an episode). |
| POST | `/api/attach` | Extract a document, photo or link once, at attach time. |
| DELETE | `/api/attach` | Drop an attachment. |
| GET | `/api/episode/card` | The player's picture (`thumbnails.pick_for_player`) and the searcher's handle if `searches_public`. |
| GET | `/api/episode/topic` | The topic an episode falls under, for the player's (+) (`topics.episode_subject`). |
| POST | `/api/rate` | Like an episode (installed clients may still send a dislike). |
| GET | `/api/episode/stats` | Plays, vibes, likes, dislikes now. |
| GET | `/api/sources` | Who the episode's facts came from (provenance). |
| GET | `/api/transcript` | The episode's sentences and start times, for captions. |
| GET | `/api/next` | The `<<NEXT>>` follow-up, title, `explicit`; `cached_only` reads only. |
| GET | `/api/audio` | Stream an episode (§2). `cached_only`, `episode`, `surface`, `context`, `voice`, `attach`, `topic_id`. |

### Browse, live cards and pictures

| Method | Path | What it does |
|---|---|---|
| GET | `/api/places/suggest` | The places a half-typed "Where you are" could mean (§704). |
| GET | `/api/topics` | The whole bank, for the mix topic picker. |
| GET | `/api/explore/live` | The top of Explore (§726): a Sports rail above a Markets rail, each the listener's followed teams or stocks first, then what is popular (`topics.score_rails`). |
| GET | `/api/live/now` | Scores, game lines and prices for a page already on screen (§747): `topics.live_now`. |
| GET | `/api/live/matchup` | A game's matchup page (§868): both sides' records, abbreviations, season leaders and team figures (`matchup.for_game`), and Polymarket's prices while the game has not ... |
| GET | `/api/live/stock` | A price card's stock page (§887): the price as its card shows it, the day's open, high, low, previous close and volume from the same sweep, and a month of daily ... |
| GET | `/api/teams/search` | The search beside Explore's Sports rail (§731, the 12.01 packet: "a button even with the word sports where a person can search any team they want and favorite them"). |
| GET | `/api/markets/search` | The search beside Explore's Markets rail (§731, the 12.01 packet: "a search button ... where someone can search for any stock price"). |
| GET | `/api/nextup` | The tiles of the Go Deeper sheet after an episode (the old post-episode grid, §886). |
| GET | `/api/myfam/section` | One rail at full length (View more); kept for installed clients - every rail now shows eight and no View more (§803). |
| GET | `/api/myfam/search` | Others' cached episodes most like the typed words. |
| GET | `/api/myfam/catalog` | Others' cached episodes A to Z. |
| GET | `/api/categories` | Every category a listener can follow on myFAM, and the ones they do. |
| POST | `/api/categories/mine` | Keep the categories this listener follows. |
| GET | `/api/categories/episodes` | Today's episodes in one category or anything under it (§229). |
| GET | `/api/welcome` | The three sign-up samples. |
| GET | `/api/explorenew` | Episodes adjacent to a taste (`might_like`), reachable but unshelved. |
| GET | `/api/myfam` | The rails (§5). No model call. |
| GET | `/api/circle` | The friends' faces row. |
| GET | `/api/godeeper` | Pick up where you left off (account). |
| POST | `/api/godeeper/dismiss` | The X on one of those tiles. |
| GET | `/api/searches/trending` | The two-hour trending searches. |
| GET | `/api/explore` | The old Explore reel's cards, kept for installed clients (`rule:explore-reel`). |
| GET | `/api/interest` | Kept episodes on one interest. |
| GET | `/api/image/{name:path}` | A profile photo, group photo or mix cover kept in the bucket (§330), by the path its row holds. |
| GET | `/api/logo/{league}/{slug}` | A team's approved logo (§821, TEAM_LOGOS.md step 3): 404 for any other status - a blocked or rejected logo is gone at once. |
| GET | `/api/team-logo/{team_id}.png` | A team's kept logo (§816), from FAM's own store: a score card's badge never loads from TheSportsDB. |
| GET | `/api/thumb/{node_id:path}` | An approved tile picture. |

### Following subjects

| Method | Path | What it does |
|---|---|---|
| POST | `/api/follow/mix` | Make the listener's chosen topics their first mix (§696, the owner: "sign-up interests become a first personal mix in myFAM, ready to play daily"). |
| GET | `/api/follow/tree` | What the follow screen offers (§696): the general topics, the larger subjects under each, and what is under those. |
| GET | `/api/follow/popular` | The first run's "Popular on FAM" (§735): the topics most followed here, each by at least `POPULAR_TOPIC_FOLLOWERS` accounts - a count of choices, never anybody's name. |
| POST | `/api/follow/preview` | The Made for you tiles these choices would lead with, before they are saved (§696): `topics.follow_preview`, what the rail leads with - the watcher's events and live ... |
| GET | `/api/follow/suggest` | The one subject worth offering to follow after a search, or none (§696). |
| POST | `/api/follow` | Follow one more topic, from anywhere in the app (§696): added to the listener's chosen topics, which never fade (`rule:interests-constant`), and logged as a pick as a ... |
| POST | `/api/follow/remove` | Stop following one topic (§731, the 12.01 packet: a card's star "is then unselected if pressed again"). |

### Listening record

| Method | Path | What it does |
|---|---|---|
| GET | `/api/listened` | **Who of your friends listened**, on the player (the owner's 11.11 note): the same faces a DailyFAM card shows (`_mark_friends_listened`), for whatever episode is ... |
| POST | `/api/event` | Log one interaction (`search`, `play`, `complete`, `skip`, `pick`, `share`, `vibe`, `save`, `mix_add`); accounts only are kept. |
| GET | `/api/profile/stats` | yourFAM's Listening and Rankings tabs (§727): this listener's own numbers for a week, 30 days or all time. |
| POST | `/api/progress` | How far through an episode the listener got (and its real duration). |
| POST | `/api/history` | Add a started episode to Recent listening history. |
| GET | `/api/history` | Two weeks of history; pins each named episode (`keep_until`). |
| GET | `/api/progress` | Which loading steps the episode being made has passed. |

### Mixes and notifications

| Method | Path | What it does |
|---|---|---|
| GET | `/api/mixes` | The listener's mixes with each item's dated prompt and minutes. |
| GET | `/api/mixes/fresh` | Which of this listener's mixes have a new edition waiting (§550), and the edition it is - the client draws one dot per edition and clears it once the listener has looked. |
| GET | `/api/mixes/sample` | The example mix for a guest. |
| POST | `/api/mixes` | Create a mix (account); writes new subjects ahead and logs `mix_add`. |
| PATCH | `/api/mixes/{mix_id}` | Edit, reorder, set `listen_at` / `listen_tz`. |
| DELETE | `/api/mixes/{mix_id}` | Delete a mix. |
| POST | `/api/mixes/{mix_id}/open` | The mix's screen was opened, or one of its episodes started (§359). |
| GET | `/api/push` | Whether this server can send pushes, its VAPID key, or why not. |
| POST | `/api/push/prefs` | Change what this listener is told and when (§562). |
| POST | `/api/push/subscribe` | Store a Web Push subscription. |
| DELETE | `/api/push/subscribe` | Remove it. |
| GET | `/api/mixes/recommended` | "Recommended topics" under a mix, in this listener's order (11.7 packet: "based on the topics that the user listens to"). |
| POST | `/api/mixes/{mix_id}/invite` | The owner's "Invite collaborators" (11.7 packet): the link that makes whoever opens it, signed in, a member of this joint mix. |
| DELETE | `/api/mixes/{mix_id}/invite` | The owner makes the mix theirs alone again: the invite stops working and every member is taken off. |
| POST | `/api/mixes/join` | Open an invite: this listener becomes a member of a joint mix, which then sits in their myFAM beside their own. |
| POST | `/api/mixes/{mix_id}/leave` | A member takes themselves off a joint mix. |
| GET | `/api/mixes/public` | Other listeners' public mixes. |
| GET | `/api/mixes/public/{mix_id}` | One public mix. |
| POST | `/api/mixes/{mix_id}/add` | Copy someone's mix (starts private). |
| DELETE | `/api/mixes/{mix_id}/add` | Take that copy back out. |
| POST | `/api/mixes/{mix_id}/share` | Share a mix. |
| GET | `/api/mixes/{mix_id}/card` | A shared mix's story image (SVG), for a client from before §768. |
| GET | `/api/mixes/{mix_id}/preview.jpg` | The square picture a pasted playlist link previews with (§741). |
| GET | `/api/mixes/{mix_id}/wide.jpg` | The wide card for Facebook's crawler (§621, §741). |
| GET | `/api/mixes/{mix_id}/sticker.png` | That card alone, for Instagram's sticker (§768). |
| GET | `/api/mixes/{mix_id}/story.jpg` | A shared mix's link card on a 9:16 story (§768). |
| GET | `/m/{mix_id}` | A shared mix link lands in the app on that mix. |

### Social, stories and messages

| Method | Path | What it does |
|---|---|---|
| GET | `/api/invite` | This member's invite link, minted on first ask (§735): the share sheet's link on the Friends page, gate on or off. |
| GET | `/api/invite/{code}` | Who an invite link is from (§735, flow 06's "Sarah saved you a seat"): their name, handle and face, and the topics their own profile shows - what they chose to ... |
| GET | `/api/friends` | Follows, followers, friends (mutual, derived). |
| POST | `/api/friends/requests/accept` | Confirm a friend request (§747): following back makes you friends. |
| POST | `/api/friends/requests/decline` | Delete a friend request (§747): it goes, and leaves nothing pending. |
| POST | `/api/friends/remove` | Remove a friend (§747): neither follows the other afterwards. |
| POST | `/api/friends/announced` | A new-follower banner was shown. |
| POST | `/api/friends/seen` | The Friends tab was opened. |
| GET | `/api/person` | Another listener's published profile only. |
| GET | `/api/people` | Find someone by handle or name. |
| GET | `/api/friends/suggested` | "Suggested for you" (§665). |
| POST | `/api/friends/contacts` | "Your contacts on FAM" (§665): which of the contacts the listener picked have an account, to follow from sign-up's Find your friends step and the Friends page. |
| GET | `/api/friends/joined` | Who joined FAM and has this listener in their contacts (§669), each once: a notice is deleted when its card goes up (`POST /api/friends/joined/seen`), so an app ... |
| POST | `/api/friends/joined/seen` | The "just joined" card went up (§669): forget the notice. |
| POST | `/api/friends/follow` | Follow. |
| POST | `/api/friends/follow-all` | One request and one pace for the whole list: a "Follow all" sent as a follow per person ran into `_rate_limit` at the fourth. |
| DELETE | `/api/friends/follow` | Unfollow. |
| GET | `/api/messages` | Conversations with unread counts. |
| GET | `/api/messages/thread` | One conversation (cursor is a row id); marks it read. |
| DELETE | `/api/messages/thread` | Delete a chat for this listener only. |
| GET | `/api/notifications` | What has happened since the last poll (messages, follows). |
| POST | `/api/messages/typing` | The typing indicator. |
| POST | `/api/messages` | Send a message or share an episode into a conversation. |
| POST | `/api/messages/groups` | Start a group chat with the people picked (10.6 packet #4). |
| PATCH | `/api/messages/groups/{gid}` | Rename a group chat. |
| POST | `/api/messages/groups/{gid}/photo` | A group chat's picture (10.11 packet): anybody in it may set it. |
| DELETE | `/api/messages/groups/{gid}` | Leave a group. |
| GET | `/j/{token}` | Where an invite link lands: the app, which joins the mix once the reader is signed in (`openLinkedJoin`). |
| GET | `/@{handle}` | A profile's own link, `familiarize.net/@handle` (§669): for meeting somebody in person - texted, or read off a screen. |
| GET | `/api/me/qr` | This listener's profile link, `APP_HOME_URL/@handle`, as a QR code (§670): for meeting somebody in person, scanned by any phone's camera. |
| GET | `/api/person/qr` | Somebody else's profile link as a QR code (§672), from their profile page: to pass a friend on in person. |
| POST | `/api/me` | Name, handle, picture. |
| POST | `/api/echo` | The older name for `/api/vibe`. |
| DELETE | `/api/vibe/story/{echo_id}` | Take one of your own vibes off your story (10.6 packet #1). |
| POST | `/api/story/note` | Put your own words on your story, with no episode (the Birthday packet, §297). |
| POST | `/api/story/view` | This listener has watched one item of somebody's story (§803, the owner 12.7: "Add a way to see who has viewed my story"). |
| GET | `/api/story/viewers` | Who has watched one item of your own story (§803), most recent first, by name, handle and picture - never an id. |
| GET | `/api/story/episode-viewers` | Who has watched your vibe of the episode playing (§806): the player's "Seen by". |
| DELETE | `/api/story/note/{note_id}` | Take one of your own notes off your story. |
| GET | `/api/close-friends` | The people a "Close Friends" story can go to, and who is on the list. |
| POST | `/api/close-friends` | Put someone you follow on (or off) the Close Friends list. |
| DELETE | `/api/echo` | The older name for `DELETE /api/vibe`. |
| POST | `/api/vibe` | VIBE! an episode, with an optional caption (same handler as `/api/echo`). |
| DELETE | `/api/vibe` | Take a vibe back. |
| GET | `/api/vibe/posts` | Somebody's vibes as posts (§547), newest first; no handle is your own. |
| POST | `/api/vibe/{echo_id}/like` | Like a vibe's post, or take the like back (§547). |
| GET | `/api/vibe/{echo_id}/replies` | A vibe's replies (§547): most liked first, each with its answers - the comments sheet's shape, minus the blocked and the reported. |
| POST | `/api/vibe/{echo_id}/replies` | Reply under a vibe (§547). |
| POST | `/api/vibe/replies/{comment_id}/like` | Like a reply under a vibe, or take the like back. |
| DELETE | `/api/vibe/replies/{comment_id}` | Your own reply, or any reply on your own vibe. |
| GET | `/api/comments` | An episode's comments, keyed `(query, minutes)`; open to anyone. |
| POST | `/api/comments` | Post a comment or reply (account; slurs scrubbed, 500 chars). |
| POST | `/api/comments/{comment_id}/like` | Like a comment (account). |
| DELETE | `/api/comments/{comment_id}` | Delete your own comment. |
| GET | `/api/vibes` | The listener's own vibes. |
| POST | `/api/vibes/file` | File a vibe in a folder. |
| GET | `/api/profile` | The listener's own counts, interests, taste tree, circle. |

### Saved for later

| Method | Path | What it does |
|---|---|---|
| GET | `/api/saved` | The shelf, or whether one episode is on it. |
| POST | `/api/saved` | Save an episode (a pointer). |
| DELETE | `/api/saved` | Unsave by episode. |
| DELETE | `/api/saved/{item_id}` | Remove one row. |
| POST | `/api/saved/{item_id}/played` | Note a play, for ordering. |
| POST | `/api/saved/{item_id}/move` | Move into a folder. |
| POST | `/api/saved/folders` | Create a folder (`saved` or `vibe` shelf). |
| POST | `/api/saved/folders/{folder_id}` | Rename a folder. |
| DELETE | `/api/saved/folders/{folder_id}` | Delete a folder (unfiles, never deletes). |

### Sharing

| Method | Path | What it does |
|---|---|---|
| GET | `/api/share/targets` | Where an episode can be sent. |
| POST | `/api/share` | Make a share link and its words per destination. |
| GET | `/api/share/card` | The story image (SVG). |
| GET | `/api/share/{share_id}` | One share, for anyone with the link. |
| POST | `/api/share/{share_id}/open` | Count an open. |
| GET | `/api/share/{share_id}/preview.jpg` | The picture a shared link previews with (`link_preview`, §559). |
| GET | `/api/share/{share_id}/wide.jpg` | The picture a shared link previews with on Facebook (§621): 1200x630, the shape Facebook draws - the picture beside the logo, the title and the play button. |
| GET | `/api/share/{share_id}/post.jpg` | The episode as a photo somebody posts themselves (§622): 1080x1350, the picture, the title, the episode's one line and where to listen. |
| GET | `/api/share/{share_id}/sticker.png` | The player card a FAM link makes in Messages - the preview with the title and the site under it, rounded, clear outside - for Instagram to place on a story as a ... |
| GET | `/api/share/{share_id}/story.jpg` | The player card centred on a 1080x1920 story, for Snapchat and the share sheet, which take a whole picture (the owner's 11.12 notes). |
| GET | `/s/{share_id}` | The landing page: one episode, head rendered server-side, open past the waitlist. |

### Accounts, settings, plans

| Method | Path | What it does |
|---|---|---|
| GET | `/api/auth/me` | Who the server thinks is asking; `home` (`APP_HOME_URL`); `activation_needed` (§411). |
| POST | `/api/free-month/claim` | The card's Claim button (§593): the same claim as the emailed link, for the signed-in account, so neither app has to open a browser. |
| POST | `/api/auth/signup` | Attach an account (a browser already holding one gets a fresh listener id, §190). |
| POST | `/api/auth/login` | Sign in; moves the browser onto that account's id. |
| POST | `/api/auth/provider` | Google or Apple sign-in. |
| POST | `/api/auth/logout` | Drop the session. |
| POST | `/api/auth/password` | Change password; signs every device out. |
| GET | `/api/auth/reset` | Whether this server can send a reset code, and if not, why. |
| POST | `/api/auth/reset/start` | Email a one-time code to the account at this address (§244). |
| POST | `/api/auth/reset/finish` | Set a new password with the emailed code, and sign this device in. |
| POST | `/api/auth/password/set` | First password for a Google/Apple account. |
| GET | `/api/account` | Settings screen data. |
| POST | `/api/account` | Change name, email, phone, birth date, gender (§411); a date under 13 is asked to be confirmed (409), then the account is deleted; once in, a date is corrected, never removed. |
| GET | `/api/activation` | The activation step's state and every word its screen shows (§411). |
| POST | `/api/activation` | Finish it: date of birth (required, 13+), place and gender (optional); a yes to being counted the first time (§410 decision 2). |
| DELETE | `/api/account` | Delete the account and everything held about it (open past the waitlist). |
| POST | `/api/account/signout-everywhere` | Drop every other session. |
| DELETE | `/api/account/identity` | Remove one sign-in route. |
| GET | `/api/entitlements` | What this listener may do and how much is left. |
| GET | `/api/plans` | Every tier and feature; `enforced`, `checkout`. |
| GET | `/claim/{code}` | The link in "you're off the waitlist" (§587): claims the free month. |
| GET | `/reset` | The reset password page (§297): the email on the account, then the emailed code and a new password. |
| GET | `/api/consent` | The AI, Terms and (§411) `demographics` answers; Settings' counting switch posts `demographics` (accounts only). |
| POST | `/api/consent` | The AI, Terms and (§411) `demographics` answers; Settings' counting switch posts `demographics` (accounts only). |
| GET | `/api/preferences` | Interests on offer and chosen; `searches_public`, location. |
| POST | `/api/preferences` | Store them (account). |
| POST | `/api/ambassador` | The listener enters the code an admin gave them (Settings, or the profile step after being let in). |

### Billing (Stripe, Apple)

| Method | Path | What it does |
|---|---|---|
| POST | `/api/billing/student` | Email a code to a .edu address (§658). |
| POST | `/api/billing/student/confirm` | Confirm the emailed .edu code (§658). |
| POST | `/api/billing/checkout` | A Stripe Checkout page for one plan (§656). |
| POST | `/api/billing/portal` | Stripe's page for changing card or plan, or cancelling (§656). |
| POST | `/api/billing/webhook` | Stripe's events (§656): the only thing that changes a paid plan. |
| GET | `/api/billing/apple` | What the iPhone app needs before it shows Apple's sheet (§657): the `appAccountToken` this account buys with, and each plan's product id. |
| POST | `/api/billing/apple` | A StoreKit 2 transaction the app just bought or restored (§657). |
| POST | `/api/billing/apple/notifications` | App Store Server Notifications v2 (§657): renewals, lapses, refunds. |
| GET | `/api/billing/fam` | The FAM plan's people, for its payer; or whose plan this account is on. |
| POST | `/api/billing/fam/invite` | A code that puts someone on the payer's FAM plan. |
| POST | `/api/billing/fam/join` | Join a FAM plan with that code. |
| POST | `/api/billing/fam/leave` | Leave the FAM plan this account is on. |
| DELETE | `/api/billing/fam/{member}` | The payer takes somebody off their FAM plan. |

### Safety and surveys

| Method | Path | What it does |
|---|---|---|
| GET | `/api/surveys` | Every survey as the client draws it, for a client that wants to cache them (iOS). |
| POST | `/api/surveys/offer` | The survey to show at this moment, or `survey: null`. |
| POST | `/api/surveys/answer` | Keep one response. |
| POST | `/api/surveys/dismiss` | 'Not now': offered again in a day, and never after the third. |
| GET | `/api/report` | The reasons a report offers and what happens next, in the server's words so every client lists the same reasons. |
| POST | `/api/report` | Report something offensive. |
| POST | `/api/block` | Block somebody: neither of you sees or reaches the other, and any follow between you ends. |
| DELETE | `/api/block` | Unblock. |
| GET | `/api/blocks` | The people this listener blocked, newest first, for Settings. |

### Waitlist

| Method | Path | What it does |
|---|---|---|
| GET | `/api/waitlist/episodes` | The homepage's playable episodes (§732): each a share - its link, its question and episode for the player, its title, chip and picture. |
| GET | `/waitlist` | The landing page (`static/waitlist.html`). |
| GET | `/waitlist/me` | The status page. |
| POST | `/api/waitlist/join` | Sign up **always waitlisted** (§192), credit a referral, queue Viral Loops. |
| GET | `/api/waitlist/me` | Place in line, invite link, profile details. |
| GET | `/api/waitlist/people` | Find a friend who is already on the list (the 10.15 packet). |
| POST | `/api/waitlist/add` | Add somebody the search found: a follow, as the app's own Add is. |

### Table demo (§847-§852)

| Method | Path | What it does |
|---|---|---|
| POST | `/api/demo/claim` | The iPhone app taking a demo an admin started (`fam://demo?code=`): the code becomes this device's session, once. |
| GET | `/demo/claim` | The same hand-off for a browser: a link opened on the demo device shows one button, and pressing it sets the session and lands in the app. |
| POST | `/api/demo/exit` | End the demo from inside it: erase the dummy account and drop the session. |

### Platform, clients and pages

| Method | Path | What it does |
|---|---|---|
| POST | `/api/voice/register` | A voice worker announcing its address (`VOICE_REGISTRY_TOKEN`, else 404). |
| GET | `/api/alive` | Answered on the event loop from memory alone (§794): no thread, no database, no identity. |
| GET | `/api/health` | §10. No session minted. |
| GET | `/.well-known/apple-app-site-association` | Served as JSON at the exact path Apple fetches, with no redirect and no gate: Apple's CDN asks for it without a session, waitlist or not. |
| POST | `/api/feedback` | A bug report, with the playing episode's snapshot. |
| GET | `/terms` | Not behind the waitlist: everybody agrees to these before signing up. |
| GET | `/privacy` | The privacy policy App Store Connect links to. |
| GET | `/support` | The support URL App Store Connect links to. |
| POST | `/api/client/launch` | What an app measured of its own launch (§782): each first read's name, how long its answer took and whether it came. |
| GET | `/api/client-status` | Supported, deprecated or retired, for the calling client. |
| GET | `/v/{version}` | A kept web release's shell. |
| GET | `/v/{version}/{name:path}` | A kept web release's files. |

### Admin

| Method | Path | What it does |
|---|---|---|
| GET | `/api/admin/totals` | The totals about groups of 100+ listeners, a week at a time (§415, admin). |
| GET | `/api/admin/voices` | The voice bank (admin). |
| GET | `/api/admin/voice/expression` | What /admin's "How much feeling" offers: the settings (today's marked), the passages in both wordings, and the bank's voices. (admin) |
| POST | `/api/admin/voice/expression` | Say one passage in one voice at one setting, as an episode would be said, and answer the audio. (admin) |
| POST | `/api/admin/voices` | Add a voice (admin; recording checks). |
| DELETE | `/api/admin/voices/{slug}` | Remove a voice (admin). |
| GET | `/api/admin/local-news` | Every local outlet and its feed state (admin; API only, no page). |
| POST | `/api/admin/local-news/outlets` | File an outlet for a town or county (admin). |
| POST | `/api/admin/local-news/exclude` | Never read a publisher again (admin). |
| GET | `/api/admin/pronunciations` | The name lexicon (admin). |
| POST | `/api/admin/pronunciations/hear` | Say one word with the production voice, hear it back with a phoneme recogniser, and compare (§325, `voice_check.py`). (admin) |
| POST | `/api/admin/pronunciations/flags` | Find the respellings worth a listen (§707, `pronounce_flags.py`): code reads every one now; `hear` and `agent` start the voice's and Hermione's reads in the background. (admin) |
| POST | `/api/admin/pronunciations/verdict` | What an admin heard of one name's respelling as it stands (§707): "right" retires its flags, "wrong" keeps it in the queue until the respelling changes. (admin) |
| POST | `/api/admin/pronunciations/hear-sentence` | Say one name inside a sentence, as an episode would (§707): the sentence it was last met in, else a fixed one. (admin) |
| POST | `/api/admin/pronunciations/hear-all` | Hear every name on file in the background (§325), the ones never heard first; at most `voice_check.MAX_PER_RUN` a run. (admin) |
| GET | `/api/admin/hard-words` | Words in recent episodes the voice may not know (§325, `hard_words.py`): not in the CMU pronouncing dictionary and not respelled, most used first, with what the voice ... (admin) |
| POST | `/api/admin/hard-words/scan` | Read recent episodes for words the voice may not know, in the background. (admin) |
| POST | `/api/admin/hard-words/ok` | An admin heard this word and it is fine: never listed again. (admin) |
| POST | `/api/admin/hard-words/hear-all` | Hear the most-used listed words in the background (§325). (admin) |
| POST | `/api/admin/pronunciations/wikipedia` | Check every name on file against Wikipedia, in the background (10.16 #6). (admin) |
| GET | `/api/admin/pronunciations/wikipedia` | How Wikipedia says one name, for the admin's form (10.16 #6). (admin) |
| POST | `/api/admin/pronunciations` | Fix how a name is said; never overridden by a model (admin). |
| DELETE | `/api/admin/pronunciations/{name}` | Forget one (admin). |
| GET | `/api/admin/pronunciations/export` | Every respelling on file as a CSV, with Wikipedia's reading and a sentence each name was met in, for a reviewer outside FAM (§549). (admin) |
| GET | `/api/admin/pronunciations/review-prompt` | The fixed prompt that goes with a download (§549). (admin) |
| POST | `/api/admin/pronunciations/import` | Read a reviewer's CSV into proposals beside what is on file (§549). (admin) |
| POST | `/api/admin/pronunciations/hear-variants` | Say one name's respelling four ways - as the voice gets it now, and three spellings that might carry its stress - and hear each back (§549). (admin) |
| POST | `/api/admin/pronunciations/hear-caps` | Say one word in capitals five ways - letters apart, dotted, the letters' names, as written and in ordinary case - and hear each back (§567), marking the one the voice ... (admin) |
| GET | `/api/admin/feedback` | The feedback inbox (admin). |
| POST | `/api/admin/feedback/{report_id}/resolve` | Resolve or reopen (admin). |
| GET | `/api/admin/surveys` | Each survey's tallies: offered, put off, answered, and per question. (admin) |
| GET | `/api/admin/surveys/{survey_id}.csv` | Every response to one survey, one row each, with the listener id so it can be joined to what they did (Ask the database). (admin) |
| GET | `/api/admin/reports` | Content reports, oldest open first: the 24-hour promise is kept from the top of this list. (admin) |
| POST | `/api/admin/reports/{report_id}/resolve` | Dismiss, remove the content for everybody, or remove it and suspend whoever posted it. (admin) |
| POST | `/api/admin/reports/reinstate` | Lift a suspension. (admin) |
| GET | `/api/admin/requests` | Every route's timings, the requests in flight, the last slow ones with who waited, each app's launch report, and the database's slow waits with who held what (§782). (admin) |
| GET | `/api/admin/memory` | Where the resident memory is (§331, `memory_report.py`): glibc's count of bytes in use and held free, then a `malloc_trim` and what it gave back; with `?census=1`, ... (admin) |
| GET | `/api/usage` | The billing and usage report (admin). |
| GET | `/api/admin/financials.xlsx` | The finance workbook (`financials.py`), built from the stores now. (admin) |
| GET | `/api/admin/financials/daily.json` | The finance workbook's Daily Spend rows, for the Google Sheet. (admin) |
| GET | `/api/admin/episodes` | Most-played kept episodes, for replay to staging (admin). |
| GET | `/api/admin/episodes/{key}` | Export one kept episode with its audio (admin). |
| POST | `/api/admin/episodes` | Import one; refused (409) unless this server is zero spend (admin). |
| GET | `/admin` | The tracker page (`admin_ui/tracker.html`); always opens on the sign-in form. |
| POST | `/api/admin/login` | Admin sign-in with an admin account's email and password. |
| POST | `/api/admin/logout` | End the admin session. |
| GET | `/api/admin/tracker` | Every headline number, live from the stores (admin). |
| GET | `/api/admin/agents` | The Agents panel (§351): every agent's switch, model, lock, last run, spend and fallbacks over a week, holds and the task queue. (admin) |
| POST | `/api/admin/agents/{role}/release` | **Release a held agent** (§810): the owner's act from /admin, the only way a hold ends. (admin) |
| GET | `/api/admin/categories` | Nando's training on one page (§503): the answer key's settings and agreement, the owner's own agreement with it, and the one-time comparison. (admin) |
| GET | `/api/admin/categories/tree` | The whole category tree, drawn on the admin's Categories page (11.12). (admin) |
| GET | `/api/admin/categories/export` | Every node of the tree as a CSV - path, source, episodes filed - for a reviewer outside FAM (§585), as the pronunciations go out (§549). (admin) |
| GET | `/api/admin/categories/review-prompt` | The fixed prompt that goes with a tree download (§585). (admin) |
| POST | `/api/admin/categories/import` | Read a reviewer's CSV into proposed edits (§585). (admin) |
| POST | `/api/admin/categories/edit` | One accepted edit, saved as the owner's (§585): nothing that grows the tree undoes it. (admin) |
| GET | `/api/admin/categories/gate` | The category gate (§779): what waits for the owner, the auditor's latest keeps, and how often the two have agreed. (admin) |
| POST | `/api/admin/categories/gate` | The owner's answer on one judged category: keep it, remove it or merge it. (admin) |
| POST | `/api/admin/categories/gate/run` | Judge the next batch now rather than at the next sweep. (admin) |
| GET | `/api/admin/categories/candidates` | §826: what would have grown the tree, each with the screen's proposal - code's or the agent's - waiting for the owner's final say. (admin) |
| POST | `/api/admin/categories/candidates` | The owner's final say on one candidate: another name for a category, a new category under a parent, or not a category. (admin) |
| POST | `/api/admin/categories/candidates/run` | Screen the next batch now rather than at the next sweep. (admin) |
| GET | `/api/admin/categories/health` | §826: the tree's health checks against the live tree - blocking problems and reports for the owner. (admin) |
| GET | `/api/admin/categories/migration` | §827: what moving to the reviewed tree would do - a dry run that writes nothing - and the last run's report. (admin) |
| POST | `/api/admin/categories/migration` | §827: move the live tree to the reviewed one. (admin) |
| GET | `/api/admin/categories/additions` | §834: what adding the new categories would do - a dry run that writes nothing - and the last run's report. (admin) |
| POST | `/api/admin/categories/additions` | §834: add the new categories - the owner's own adds, add-only and idempotent; refuses while a row's parent is missing. (admin) |
| GET | `/api/admin/categories/edits` | The owner's edits to the tree (§585), newest first. (admin) |
| DELETE | `/api/admin/categories/edits/{node}` | Forget one owner edit: a removed phrase may grow again, a placed node may be moved by the placer. (admin) |
| GET | `/api/admin/categories/queue` | Episodes for the owner to file by hand (§503), disagreements first, every write path in turn. (admin) |
| POST | `/api/admin/categories/label` | The owner's filing of one episode (§503): kept as their review and as the episode's grade, ahead of any model's. (admin) |
| POST | `/api/admin/categories/calibrate` | Queue the owner's one-time comparison of the answer key against a second (§503). (admin) |
| GET | `/api/admin/schema` | Every store, table, column, row count (admin). |
| POST | `/api/admin/ask` | A question in words: a recipe, else Claude writes one SELECT (admin). |
| POST | `/api/admin/query` | One read-only SELECT in the sandbox (admin). |
| POST | `/api/admin/wipe` | Remove demonstration data (`demo_data`); accounts and metering are never wiped (admin). |
| GET | `/admin/episode-logos` | Team logos' review page (§819): every badge TheSportsDB gave us, matched to our teams, for a person to approve, reject or block. |
| GET | `/api/admin/episode-logos` | Every logo row (without the bytes), the counts per league and status, and the last refresh. (admin) |
| GET | `/api/admin/episode-logos/image` | Any stored badge, whatever its status, for the review page - or, with `?pending=1`, a new file held beside the live one. (admin) |
| POST | `/api/admin/episode-logos/decide` | A person's verdict on one team's logo. (admin) |
| POST | `/api/admin/episode-logos/approve-all` | Approve every logo waiting in one league at once (§846). (admin) |
| POST | `/api/admin/episode-logos/assign` | A person names TheSportsDB's team for one of ours that the matcher left missing or ambiguous. (admin) |
| POST | `/api/admin/episode-logos/run` | Refresh now, in the background: the review page polls the list to watch the logos arrive. (admin) |
| GET | `/admin/thumbnails` | The picture review page (`admin_ui/thumbnails.html`). |
| GET | `/api/admin/thumbnails` | Every picture row and the nodes without one (admin). |
| GET | `/api/admin/thumbnails/{node_id:path}/image` | Any picture, whatever its status (admin). |
| GET | `/admin/claude-prompt.js` | "Copy for Claude" (§598), shared by /admin/groups and Egan's section on /admin: builds a lead's prompt in the browser from what the page already read. |
| GET | `/admin/keith-alerts.js` | Keith's pop-up (§489), included by every admin page: it asks `/api/admin/incidents`, which checks who is asking, and shows every open alert until each is resolved ... |
| GET | `/api/admin/incidents` | Keith's open incidents, worst first, those closed this week, and whether an urgent one can be emailed (§489). (admin) |
| GET | `/api/admin/fixes` | Keith's fix report, answerable at any moment (keith.md always 4): what he fixed, how he checked it, and what he would have done while a fix is off (§490). (admin) |
| POST | `/api/admin/incidents/fixed` | The owner says an incident is fixed: Keith re-checks rather than believes (keith.md always 11), and says what he found. (admin) |
| GET | `/admin/quality` | Episode quality (§309) is a page of `/admin` since §310, beside the feedback inbox; the old address still lands on it. |
| GET | `/api/admin/quality` | Every node of the category tree with episodes under it, worst-costing first, with the grader's calibration and each metric's validity (§309). (admin) |
| GET | `/api/admin/quality/episode` | One measured episode, to read: its script, the code's checks, the grade and the owner's own scores so far. (admin) |
| GET | `/api/admin/quality/to-score` | Episodes the owner has not scored yet, newest first (§310): the list worked through so the grader can be checked against a person. (admin) |
| POST | `/api/admin/quality/label` | The owner's own scores for one episode (§309). (admin) |
| POST | `/api/admin/thumbnails/decide` | Approve or reject a held picture (admin). |
| POST | `/api/admin/thumbnails/upload` | A person's own picture for one card (§813): `replace` puts it in place of that row's picture, `add` makes it the node's next extra picture. (admin) |
| POST | `/api/admin/thumbnails/run` | Paint now, in the background, inside the daily ceiling (admin). |
| GET | `/admin/push` | Big stories (§562): what the detector found, and the one button that sends a story to everybody. |
| GET | `/api/admin/push` | Whether pushes can be sent, and the big stories waiting for a decision (admin). |
| POST | `/api/admin/push/decide` | Send a big story to everybody, or dismiss it. (admin) |
| GET | `/admin/groups` | The outreach page. |
| GET | `/api/admin/groups/kit` | Everything a person sends a community's admin to post one episode natively (§624): the community's own link (for the first comment), the photo (§622), the clip ... (admin) |
| GET | `/api/admin/groups` | Every lead (to contact first, best first), whether a search can run, today's searches, the last run, and subjects to suggest. (admin) |
| POST | `/api/admin/groups/run` | Look for communities now, in the background, inside the ceilings. (admin) |
| POST | `/api/admin/groups/send` | Send one community to Egan (§581): looked up through its platform's API or the web, its public way to the admins worked out, judged and drafted for. (admin) |
| POST | `/api/admin/groups/listen` | The card's kept episode as a share link FAM owns, to hear before it goes in a message: nobody vouches for audio they have not heard. (admin) |
| GET | `/api/admin/share/{share_id}/clip.mp4` | A shared episode's opening as a captioned video to post natively (`clip.py`, §623): 15-30 seconds of its kept audio, the words on screen. (admin) |
| GET | `/admin/ads` | The ad agent's page (§1006). |
| GET | `/api/admin/ads` | Every clip and what holds it, the last run, and its shortlist. (admin) |
| POST | `/api/admin/ads/clip` | Keep one clip a person pasted, or a new reading of one. (admin) |
| POST | `/api/admin/ads/table` | Keep a pasted table of clips, each held until somebody watches it. (admin) |
| POST | `/api/admin/ads/check` | A person's answer about one clip: which exclusions it is, or none; or put it away. (admin) |
| POST | `/api/admin/ads/problem` | Add a problem to the bank. (admin) |
| POST | `/api/admin/ads/run` | Start a run, or carry on the unfinished one, inside its hour and its token ceiling. (admin) |
| POST | `/api/admin/groups/move` | Move a lead along: contacted, replied, invited, joined or passed. (admin) |
| GET | `/admin/waitlist` | The waitlist admin page (`admin_ui/waitlist.html`). |
| GET | `/admin/signup` | The sign-up walkthrough (§722, `signup_walkthrough.py`): every step of joining and signing in, on the real pages, one click apart. |
| GET | `/api/admin/signup/steps` | The walkthrough's steps, in the order a new member meets them. (admin) |
| GET | `/admin/signup/frame/{page}` | One real page - the waitlist's or the app's - with the walkthrough's script in front of it (`admin_ui/signup_frame.js`): every API call the page makes is answered in ... (admin) |
| GET | `/api/admin/signup/preview` | The follow screen's Made for you preview, for a walkthrough frame: what `/api/follow/preview` answers, composed in code, nothing written, asked as a GET by an admin ... (admin) |
| GET | `/admin/demo` | The table demo's start screen: three topics and Enter. |
| GET | `/api/admin/demo` | Whether the asker is an admin (the page's gate), and what is open. (admin) |
| POST | `/api/admin/demo/start` | Start a demo: a dummy account following these topics, with a private playlist of them. (admin) |
| GET | `/api/admin/waitlist` | The whole line and summary numbers (admin). |
| POST | `/api/admin/waitlist/grant` | Let one, several or the top N in; flagged to Viral Loops (admin). |
| POST | `/api/admin/plan` | Move an account between plans by email, phone or id (§207, admin). |
| POST | `/api/admin/waitlist/cutoff` | Set the place up to which people get in (admin). |
| POST | `/api/admin/waitlist/free-month` | The day the whole app goes live, which is the day every earned free month starts (§577). (admin) |
| GET | `/admin/ambassadors` | A shell like /admin/waitlist: its rows come from the endpoints below, which are what check who is asking. |
| GET | `/api/admin/ambassadors` | Every ambassador code, who holds it and since when. (admin) |
| POST | `/api/admin/ambassadors` | "Add new ambassador": a fresh code for the admin to hand over. (admin) |
| POST | `/api/admin/ambassadors/revoke` | Take a code back: its account loses the tag and the unlimited plan. (admin) |

---

## 8. Admin surfaces

The tracker's **Agents** page (`#agents`, §351) reads `/api/admin/agents`:
each agent's switch, model, rule-book lock and why it is not running, its
requests, spend and fallbacks over 7 days from `metering.db`'s
`agent_calls`, holds and the task queue, and the last 25 requests.
Read-only: switches stay deployment settings.

All of them answer **404** to anyone who is not an admin, so an unconfigured
deployment does not advertise them. Admins are named by
`FAM_ADMIN_ACCOUNTS` (email, phone or id; checked against the admin session
`/api/admin/login` mints, never the app's own session) or hold
`FAM_ADMIN_TOKEN` (for a terminal or a machine).

| Surface | What is on it |
|---|---|
| **`/admin`** (tracker) | New accounts (30 days), top searches (7 days), newest accounts, the **feedback inbox** (with each report's episode snapshot), **outside services, requests per day** (today, yesterday, 7-day average, the limit and the next plan; BALLDONTLIE split per league; Claude, the image model, R2 and X since §480, R2 by operation class; each limit also as a number with its share, `provider_usage.allowances`; a red line on a row whose counts could not be written; a red flag on any free plan in commercial use, `provider_usage.licences`), the **voice bank**, **how names are said**, every store with row counts, "Ask the database" (recipe or one Claude-written SELECT) and a raw SELECT box. Loading the page ends any admin session, so it always asks for the password. |
| **`/admin/waitlist`** | The line (invites, then join time), place numbers, grant one / several / top N, the cutoff, the Viral Loops outbox (pending, failed, refused). |
| **`/admin/thumbnails`** | Every tree node's picture: live, waiting for review, failed; approve / reject / repaint; Paint with the last run's outcome. |
| **Local news** | `GET/POST /api/admin/local-news*`: feeds and states, add an outlet, exclude a publisher. API only; `tools/local_outlets.py` files a county's outlets from Wikidata. |
| **Plans** | `POST /api/admin/plan` with `{"who": <email, phone or id>, "plan": <free, plus or unlimited>}`. Paid plans are bought through Stripe (web) or Apple (iPhone), §656-§657. |
| **`/admin/demo`** (§847-§852) | The table demo: three topics and Enter make a dummy account with no login, a private playlist of them, erased when it ends; `/demo` on its own cookie, or handed to an iPhone by code. |
| **`/admin/push`** (§562) | Big stories the detector found, and the one button that sends one to everybody. |
| **`/admin/episode-logos`** (§819-§846) | TheSportsDB's badges matched to FAM's teams and leagues: approve, reject, block, assign; Approve all per league. |
| **Categories** (`/api/admin/categories*`, §503, §585, §779, §826-§834) | The tree, the owner's edits, the gate, candidates waiting for the owner's say, the health checks, the migration to the reviewed tree and the owner's additions. |
| **Pronunciations and the voice** | Hear a name, a sentence, variants, capitals; hard words; Wikipedia's readings; a reviewer's CSV in and out (§325, §549, §707); "How much feeling" (`/api/admin/voice/expression`, §790; every voice now reads at 0.7 / 0.35, §854): one passage in one voice at one setting. |
| **`/admin/quality`**, **`/admin/groups`**, **`/admin/ads`**, **`/admin/signup`**, **`/admin/ambassadors`** | Episode quality (§309); community outreach (§579-§624); clips for FAM's ads (§1006); the sign-up walkthrough (§722); ambassador codes. |
| **Requests and memory** | `/api/admin/requests` (route timings, slow requests, launch reports, the database's waits, §782); `/api/admin/memory` (§331); Keith's incidents and fixes (`/api/admin/incidents`, `/api/admin/fixes`). |
| **Usage** | `GET /api/usage` (or `python tools/usage_report.py`): the per-listener ledger. |
| **Episodes** | `/api/admin/episodes*` and `tools/replay_episodes.py`: move kept episodes from production to staging. |

---

## 9. Staging and production

Three Render services, sharing nothing between staging and production
(`STAGING.md`). `fam` and `fam-staging` were made by hand, not from a
Blueprint (§795); `render.yaml` describes them, and `render-worker.yaml` is
the Blueprint that made `fam-worker`, every value read from `FAM` by
`fromService`. Feature branches merge into `staging`, then a batched PR goes
into `Main`; production deploys by hand (§762) and fam-worker follows fam's
commit (§844).

| | `fam` + `fam-worker` (production) | `fam-staging` |
|---|---|---|
| Branch | `Main`, deployed by hand | `staging`, deploys itself |
| `FAM_ENV` | `production` | `staging` → **zero spend** |
| `FAM_ROLE` | `web` on fam, `worker` on fam-worker (§795) | `all` (code default) |
| Plan | `standard` (1 CPU, 2 GB), one instance each | `starter` |
| Stores | Postgres `fam-db` (`DATABASE_URL`); no disk (§339); GDELT's copy a local file | SQLite on a 1 GB disk at `/data` |
| Audio and pictures | R2 (`AUDIO_STORE=r2`) | in the stores; no bucket |
| Archive and matchup figures | MongoDB Atlas (`ARCHIVE_BACKEND=atlas`) | forced to the archive's file; `MATCHUP_STORE=0` |
| Quotas | `ENFORCE_QUOTAS=0` (§519) | code default 0 |
| Waitlist | `WAITLIST` set in the dashboard (`sync: false`) | off |
| Voice | `VOICE_BACKEND=remote`, `REMOTE_VOICE_TRANSPORT=runpod` | forced `chatterbox` → placeholder tone |
| Research | Parallel + Perplexity + `GDELT=1` (export files, §211) | Search keys scrubbed; `GDELT=0` |
| Reference look (§278) | `WIKIPEDIA=1`, Enterprise credentials | `WIKIPEDIA=0`, credentials scrubbed |
| Live providers | BALLDONTLIE, Tiingo (by key), Polymarket (named); matchup figures and stock closes on | all forced off (`MATCHUP_STATS`, `STOCK_HISTORY_PER_SWEEP` 0) |
| Trending | GNews key, `GNEWS_DAILY_REQUESTS=950` | key scrubbed → empty row |
| Local news / weather | on (`OPEN_METEO_API_KEY`) | `LOCAL_NEWS=0`, `WEATHER=0` |
| Pictures | `THUMBNAILS=0` (paint by hand from `/admin/thumbnails`) | forced off |
| Event loop | uvicorn default | `UVICORN_LOOP=asyncio`, so the socket guard holds |

**Zero spend** (`spend_guard.py`, also switched on by `ZERO_SPEND=1`): every
credential in `PAID_CREDENTIALS` is removed from the environment before
`Settings` exists, every switch in `FORCED` is overridden, `FAM_SECRETS` is
never read, and `socket.socket.connect` refuses any non-loopback address. With
no Claude key the app runs the canned writer through the real pipeline. Real
content reaches staging only by replaying exported episodes.
`tests/test_spend_guard.py` derives every `*_KEY`/`*_TOKEN` the code reads and
fails on one that is neither scrubbed nor listed in `NOT_SPEND`.

**Old clients**: `client_versions.py` + `releases/registry.json`; a contract
per release is replayed in CI; web releases are kept whole and served at
`/v/<version>/`.

---

## 10. `/api/health`

Polled by Render (`healthCheckPath`), mints no session, and answers even when
a subsystem cannot. Its keys, in order:

| Key | Says |
|---|---|
| `status`, `build` | `ok`; commit, branch and where they came from (`RENDER_GIT_COMMIT`, `FAM_COMMIT`, git) |
| `environment` | `spend_guard.report()`: production or staging, zero spend, what was scrubbed, `network_guard` |
| `clients` | Releases served and versions seen since boot |
| `requests`, `slow_stacks`, `launches` | Route timings and what is in flight (§782), the stacks of slow requests (§789), each app's launch report |
| `worker_role` | This process's role; on the web, whether fam-worker's heartbeat is `alive`, its build, whether it is `in_step`, stopped loops, and the last `follow` (§795, §844) |
| `agents` | `AGENTS` and each agent's switch and pinned model with where each came from, the adapters built, the vendors consent covers, and the rule-book lock: signed or not, manifest version, the key's source, which agents are held and the file that holds each (§347-§348) |
| `totals` | The totals about groups of listeners: weeks kept, the latest week's cells, `min_group` = 100 (§415) |
| `mode`, `model`, `api_key_configured`, `credentials` | live or demo; the writer model; whether the Claude key was accepted and where it came from |
| `http`, `sample_rate`, `min_minutes`, `max_minutes` | Transport and episode bounds |
| `tts` | The voice engine, ladder, fingerprint (`unpinned` when not set), `interim: true` for a tone |
| `research` | Backend, whether it can run, the ladder, `backend_replaced` |
| `episode_intelligence`, `evidence_digest` | On or off, model, timeout |
| `writer`, `writer_warm`, `writer_model`(`_source`), `edition_writer` | The writer's model and effort and where each came from; its prompt kept warm |
| `live_facts`, `live_sources` | Providers per domain, configured vs installed, problems |
| `local_news`, `weather` | Collector and weather providers (§194) |
| `trending`, `stories`, `trending_bank` | The registry, the story pool (sources, outcomes, templated tiles), the edition (slot, written, failures, empty reason) |
| `matchup` | The matchup figures held, and `store`: Atlas backend, why off, queued, written, restored, pairs asked and found, errors (§876) |
| `rails_edition`, `watch`, `written_ahead`, `voice_ahead`, `demo` | The rails edition (off by default), the watcher's passes and ceilings, what was written ahead, voice ahead's state, open table demos |
| `team_logos`, `pictures`, `images`, `audio` | Logos held and approved; picture links; the image store; kept audio's store, codec, check, sweep and replay links (`AUDIO_STORE.md`) |
| `thumbnails`, `daily_edition` | Picture counts and `last_run`; edition slot, written, ceilings |
| `categories` | Tree size, learned vs seeded, `stale` |
| `gdelt` | `source: "export files"`, `endpoint`, `keep_hours`, `last_ok`, `last_attempt`, `failures_in_a_row`, `last_error`, `last_file`, and once the copy exists `files`, `articles`, `newest_age_seconds` (§211) |
| `archive` | The history archive (§308): backend, recall, counts; whether Consuela runs and the approved providers (§397); her consolidation's settings and counts (§399); Sonic's connection and counts (§403); re-files (§404); the last tag sync (§405) |
| `licences` | `commercial_ready` and which services are on a non-commercial plan (§207); the plans, prices and what to buy are on `/admin` only |
| `prefetch`, `prefetch_sources` | Level, ceilings, hit rate, sources |
| `streaming_pipeline`(`_default`), `search_mode`(`_source`), `writer_effort`(`_source`), `writer_savings` | Settings that can be overridden in a dashboard, and where each value came from |
| `research_words`, `cache` | Keyword floor; cache size, audio kept, hit counts |
| `ranking` | `ALGO_VERSION` stamp, semantic model, learned re-order |
| `tiers`, `quotas` | Whether limits are enforced and the tier table |
| `databases`, `storage`, `database`, `memory` | Every store with a real read, and whether a redeploy would erase it (`st_dev`); the Postgres backend, its pool, the fifteen biggest `tables`, the hourly `tidy` and `fit` against the plan (§763, §764); the process's resident size |
| `waitlist` | `gate`, `viral_loops`, `outbox_pending` |
| `voice_store`, `api`, `oauth`, `sharing`, `mix_notifications` | Voice files; API version and CORS; Google/Apple readiness; share-link host; Web Push readiness |
| `tracking`, `usage_monitors`, `incidents`, `report_alerts` | Whether provider counts are being written (§480); Keith's monitors and open incidents (§483, §488) |
| `mail`, `sms`, `free_month`, `apple_tokens` | Whether reset codes and let-in notices can be sent; the free month's start; Apple's sign-in token store |

Per-provider request counts are **not** here; they are on `/admin`.

---

## 11. Where to look when something is wrong

| Symptom | First check |
|---|---|
| Search is slow | Render log `episode timing` block: which stage is largest |
| "FAM could not reach a single source" | `/api/health` → `research` and `gdelt` (`newest_age_seconds`, `last_error`); `/admin` outside services |
| Trending row empty | `/api/health` → `trending_bank` (`empty_reason`); GNews key and daily count on `/admin` |
| Start here cards say "A Big Company's Newest Bet" | `STARTUP_WRITE_AHEAD`, and the log line for the last slot's startup episodes |
| Placeholder tone instead of a voice | `/api/health` → `tts`; `python tools/voice_doctor.py --url …` |
| A town's episode is only weather | `/api/admin/local-news` for that county's outlets; `python tools/measure_local_news.py` |
| Explore or the catalogue empty | Normal on a fresh database; `tools/seed_demo.py` |
| Scores stale on cards | Nobody drew myFAM recently (on demand, §191), or a sport's allowance on `/admin` |
| 429 for every episode | `/api/entitlements`; `/api/admin/plan` to move the account |
| Data vanished after a deploy | `/api/health` → `storage`; `python tools/storage_doctor.py --url …` |
| Charging money | `/api/health` → `licences.commercial_ready` |
| Trending, local news, weather or the tidy stopped | `/api/health` → `worker_role` on fam: is fam-worker `alive` and `in_step` (§795, §844) |
| App slow or "No internet connection" | `/api/alive` (answers from memory), then `/api/admin/requests` and `/api/health` → `database.pool` (§782, §794) |
| A matchup page says "aren't in yet" | `/api/health` → `matchup` (held figures, `store.restored`); the sports sweep runs only while a followed game is on (§874-§876) |
