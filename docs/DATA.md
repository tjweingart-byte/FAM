# FAM — Data: what is stored, where, for how long, and how the algorithm reads it

| | |
|---|---|
| **Status** | Official documentation, v2 |
| **As of** | 2026-12-13 (code at `Main`, PROBLEMS.md §1-§888) |
| **Audience** | Engineers new to FAM, and anyone answering a privacy, retention or capacity question |
| **Companion docs** | [`FINANCIAL.md`](FINANCIAL.md), [`BACKEND.md`](BACKEND.md), [`algorithm/ALGORITHM.md`](algorithm/ALGORITHM.md) (generated), `DATABASE.md` (the design reasoning) |

Every number here is labelled the way [`README.md`](README.md) requires:
**code** (a constant, with its file), **measured** (a result in `PROBLEMS.md`),
or **estimate** (with the working shown). Where this document and the code
disagree, the code wins: fix this document.

`DATABASE.md` is the design record of the store layer and the ranker (written
around §127-§202). Where it and this document disagree, this document
follows the code. In particular: there are **thirty-seven** stores (§2), not
fourteen; in production they are schemas in Postgres, not files (§243,
§339); the `share` event carries a taste weight; location is stored
(`preferences.city/region/country`); and the embedding model is run (the
ranker's semantic term, §7.3).

---

## 1. Where everything lives

```mermaid
flowchart TB
  subgraph Client["Listener's phone / browser"]
    C1[HttpOnly cookie fam_session<br/>or Keychain bearer token]
    C2[localStorage: fam.prefs, fam.avatar.source,<br/>famSignedIn, famLastFeed, famStoriesSeen]
    C3[IndexedDB fam-offline:<br/>finished episodes as PCM, ≤ 40 / 250 MB]
    C4[Service-worker cache fam-shell-v2:<br/>the app shell only]
    C5[Page memory: the playing PCM,<br/>the queue, a guest's interests]
  end
  subgraph Render["Render: fam (web, FAM_ROLE=web) and fam-worker (FAM_ROLE=worker)"]
    subgraph Image["Container image — replaced every deploy"]
      I1[Code, local_outlets.json seed]
      I2[/opt/fam/embed — MiniLM model/]
    end
    subgraph Local["fam's own local disk — not kept across a deploy"]
      L1[(gdelt_export.db — GDELT's copy, §763)]
    end
    subgraph Mem["Process memory — lost on restart"]
      M1[Story pool, brief store, live captions,<br/>live facts, matchup figures, stock closes,<br/>engagement table, vector LRU, sports cards]
    end
  end
  subgraph PG["Render Postgres fam-db"]
    P1[(36 stores, one schema each)]
  end
  subgraph Cloud["Other managed stores"]
    R2[(Cloudflare R2 fam-audio:<br/>kept audio, pictures)]
    AT[(MongoDB Atlas: history archive,<br/>matchup figures §876)]
  end
  subgraph RunPod
    subgraph Vol["Network volume /state — persistent"]
      R1[/state/hf — Chatterbox weights/]
      RV[/state/voices — reference recordings/]
    end
    R3[Container disk — ephemeral]
  end
  Client <-- "text, JSON, raw PCM stream" --> Render
  Client -- "replays and pictures by signed link" --> R2
  Render <--> PG
  Render <--> R2
  Render <--> AT
  Render -- "text + voice id" --> RunPod
  RunPod -- "PCM, kept by neither side of RunPod" --> Render
```

| Location | Holds | Survives a deploy? |
|---|---|---|
| **Render Postgres** `fam-db` (production, `DATABASE_URL`; §243, §339) | Every store but one (§2), each a schema named after its file (`POSTGRES.md`). The owner's plan, 12.3: 1 GB of memory and 5 GB of disk (§763); measured **888 MB of data** on 2026-12-03, before GDELT's copy moved out (§761). | **Yes.** |
| **fam's local disk** (production) | `gdelt_export.db` only (`GDELT_EXPORT_LOCAL=1`, `gdelt.local()`, §763): a day of GDELT headlines nothing loses by losing, re-downloaded at boot (`GDELT_EXPORT_BACKFILL_FILES`) | No, and it need not |
| **Render persistent disk** `/data` (staging only: `fam-staging-data`, **1 GB**, `render.yaml`) | Staging's stores as SQLite files, until it runs on its own Postgres (`POSTGRES.md`). Production has **no disk** since §339. | Yes. `/api/health` → `storage` measures this with `st_dev` rather than trusting config (`storage-durability`). |
| **Cloudflare R2** bucket `fam-audio` (production, `AUDIO_STORE=r2`; §237, §293, §330) | Kept audio (Opus, `recent/` a week, `kept/` while saved, shared or vibed) and every picture (`images/`: profile and group photos, mix covers, tile pictures). The rows keep only the object's name. | Yes (`AUDIO_STORE.md`) |
| **MongoDB Atlas** (production, `ARCHIVE_BACKEND=atlas`; §308, §876) | The history archive (`intake`, `episode_sources`, `facts`, `live_series`) and the matchup pages' figures (`matchup`, TTL 36 h, the NFL's sums 200 days) | Yes (`ARCHIVE.md`) |
| **Render container image** | Code; the all-MiniLM-L6-v2 embedding model at `/opt/fam/embed` (`Dockerfile`, `FAM_EMBED_MODEL`); the seed list of local outlets (`local_outlets.json`) | Rebuilt every deploy. Nothing is written there. |
| **Render process memory** (fam and fam-worker, each its own) | Every cache in §3 | **No.** Lost on restart or deploy, by design |
| **RunPod network volume** `/state` | Chatterbox weights (`/state/hf`), `reference_3.wav` and its rights file (`/state/voices`), bank voices materialised after a SHA and rights check | Yes |
| **RunPod container disk** | Nothing that matters | No |
| **The listener's device** | See §4: session credential, device-only settings, an offline shelf of finished episodes (IndexedDB), the app shell (service worker) | Until cleared, or until log-out, which empties the shelf |
| **The browser vendor's speech service** | The audio of a voice search (§151). Chrome sends it to Google, Safari to Apple. FAM never receives or stores the audio; it gets only the recognised words. | Under the vendor's policy, not FAM's |
| **Outside services** | Viral Loops holds a waitlisted account's email and referral code once the outbox has sent it (§183). The let-in notice (§587) and the password reset (`mail.py`) leave the address and its email with the mail provider, and the number and its one text with Twilio, in their message logs. Stripe and Apple hold a paying account's subscription (§656, §657). Nothing else FAM sends out is stored by FAM's choice. | Under each provider's policy. Deleting an FAM account does **not** tell Viral Loops (known, §183). |
| **`~/.fam/`** (dev machines only) | `env` (API keys), `voices/`, `embed/` | n/a on Render |

**No listener data is stored on RunPod.** The worker receives text and a voice
id and returns PCM, and it keeps neither. The exception is the all-in-one
`Dockerfile.gpu` image, which puts SQLite on `/state/data`. It is not the
Render deployment; since §208 it pins every store there, as the Render
`Dockerfile` does to `/data` (`tests/test_data_paths.py` checks both against
the stores the code declares).

---

## 2. The thirty-seven stores

- **Files:** each store is named by `paths.data_path(ENV_VAR, filename)` and
  opened through `db.connect` (§243). With no `DATABASE_URL` that is one
  SQLite file; unset, the file lands in the project root. With
  `DATABASE_URL` (production) each store is a Postgres schema named after
  its file (`POSTGRES.md`) - except `gdelt_export.db`, a file on the web
  machine (§763). Some stores are shared by more than one module
  (`mixes.db`, `local_news.db`, `accounts.db`, `provider_usage.db`,
  `agents.db`, `thumbnails.db`, `pipeline_errors.db`).
- **Location without Postgres:** the `Dockerfile` pins all thirty-seven to
  `/data` (staging's disk).
- **Joins:** there are no cross-file foreign keys. `user_id` is joined in
  Python.
- **Adding a store:** `tests/test_data_paths.py` derives the list of stores
  from every `data_path("VAR", ...)` call in the code, so a new store that is
  not pinned to the disk fails the tests. `admin_tracker.discover_stores` uses
  the same derivation, so `/admin`'s read-only SQL sees every store
  automatically.

### 2.1 The table of stores

"Erase" is what account deletion (`app.erase_listener`) does to the store.
"Wipe" is what `demo_data.wipe(scope="all")` does (§2.3).

| File (env var) | Owner module(s) | Main tables | Per-listener? | Retention | Erase / Wipe |
|---|---|---|---|---|---|
| **scripts.db** (`CACHE_PATH`) | `cache.py` | `scripts`, `episode_audio`, `audio_deletes` | **No, shared** (`author` is provenance) | 7 days per row (a sent, saved or vibed episode is held, §612; expiry runs hourly, §763); with R2 the audio is in the bucket only (§293), else capped at 512 MB on a disk, 128 MB in Postgres (`cache.audio_ceiling_mb`, `AUDIO_CACHE_MAX_MB` unset). Nando's node (`category_node`) travels to the bucket: each audio object carries `x-amz-meta-category-node` and `x-amz-meta-episode` when he filed it (§404), and `category_tag.retag` moves row, objects and archive together; `tag_sync` checks nightly that they agree (§405) | `author` cleared on erase (§208) · **Wiped** |
| **myfam.db** (`MYFAM_DB`) | `topics.py`, `learned_rank.py` | `events`, `learned_rank`, `heard_days`, `heard_listens`, `listen_clock`, `listen_time`, `rail_heard` | Yes | Forever (impressions 14 days, `IMPRESSION_KEEP_DAYS`, written at most once an hour per tile, §764) | Erased · **Wiped** (events and the model) |
| **preferences.db** (`PREFS_DB`) | `preferences.py` | `preferences` | Yes | 1 row per listener | Erased · kept |
| **accounts.db** (`ACCOUNTS_DB`) | `accounts.py`, `waitlist.py`, `invites.py` | `accounts`, `sessions`, `identities`, `password_resets`, `ambassadors`, `demos` (§847), `waitlist_settings`, `waitlist_outbox`, `invite_visits`, `named_invites` (§1007) | Yes | Sessions 90 days; a table demo's account erased when it ends or after `DEMO_IDLE_HOURS` = 2 h idle | Erased · **never wiped** |
| **social.db** (`SOCIAL_DB`) | `social.py` | `people`, `follows`, `echoes`, `vibe_likes`, `notes`, `story_views`, `close_friends`, `ratings`, `comments`, `comment_likes`, `announced`, `joined_notices` | Yes | Forever | Erased · kept |
| **messages.db** (`MESSAGES_DB`) | `messages.py` | `messages`, `reads`, `clears`, `groups`, `group_members` | Yes | Forever | Erased (sent messages) · kept |
| **saved.db** (`SAVED_DB`) | `saved.py` | `folders`, `items`, `vibe_files`, `progress`, `history`, `dismissed` | Yes | History 14 days | Erased · kept |
| **shares.db** (`SHARES_DB`) | `sharing.py` | `shares` | Yes | Forever | Erased · kept |
| **feedback.db** (`FEEDBACK_DB`) | `feedback.py` | `reports` | Account id only | Forever | **Anonymised** · kept |
| **surveys.db** (`SURVEYS_DB`) | `surveys.py` | `responses`, `offers` | Account id only (guests are never surveyed) | Forever | Answers **anonymised**, offers erased · kept |
| **consent.db** (`CONSENT_DB`) | `consent.py` | `consents` | Yes | 1 row per listener per scope (`ai`, `terms`, and since §411 `demographics` - being counted in the totals, a yes recorded when the activation step is finished, a no from Settings) | Erased · kept |
| **moderation.db** (`MODERATION_DB`) | `moderation.py` | `reports`, `blocks`, `suspended`, `hidden_episodes` | Yes | Forever | Erased (blocks, suspension) · reports **anonymised** · kept |
| **mixes.db** (`MIXES_DB`) | `mixes.py`, `push.py`, `push_stories.py`, `daily_edition.py`, `watch.py` | `mixes`, `mix_members`, `push_subscriptions`, `push_prefs`, `push_log`, `push_stories`, `daily_editions`, the watcher's `watch_events`, `watch_listings`, `watch_looks`, `watch_specs`, `watch_state` | Yes (mixes, push) | ≤ 30 mixes per listener; edition reports 30 days, newest two always (`daily_edition.EDITIONS_KEEP_DAYS`, §763) | Erased · `daily_editions` **wiped** |
| **quotas.db** (`QUOTAS_DB`) | `quotas.py` | `counters`, `charges` | Yes | 60 days | Erased · kept |
| **agents.db** (`AGENTS_DB`, §349) | `agents/tasks.py`, `agents/training.py`, `agents/nando_model.py`, `agents/supervisor_training.py` | `tasks`, `holds`, `nando_labels`, `nando_asked`, `nando_tree`, `nando_model`, `nando_batches`, `nando_calibration`, `nando_calibration_run`, `nando_owner`, `mclovin_episodes`, `mclovin_flags`, `mclovin_reviews` | No | Tasks and labels until a wipe; holds kept | A wipe empties `tasks`, `nando_labels`, `nando_asked`, `nando_tree` and `nando_model` |
| **metering.db** (`METERING_DB`) | `metering.py` | `usage`, `agent_calls` | Yes, until anonymised | Forever | **Anonymised** · **never wiped** |
| **attachments.db** (`ATTACHMENTS_PATH`) | `attachments.py` | `attachments` | Yes | 6 hours | Erased · kept |
| **voice_registry.db** (`VOICE_REGISTRY_DB`) | `voice_registry.py` | `workers` | No | ≤ 20 rows | n/a |
| **voice_bank.db** (`VOICE_BANK_DB`) | `voice_bank.py`, `pronunciation.py` | `voices`, `choices`, `deals`, `pronunciations`, `pronunciation_checks`, `pronunciation_flags`, `pronunciation_verdicts`, `hard_words`, `hard_words_ok`, `voice_checks` | `choices` only | Forever | `choices` erased · kept |
| **categories.db** (`CATEGORIES_DB`) | `categories.py`, `category_migration.py` | `categories`, `category_candidates`, `category_gate`, `category_declined`, `category_owner`, `category_labels`, `category_audit`, `picture_fit`, `category_migrations` | No, shared | ≤ 4,000 nodes (`MAX_NODES`); 180 days unseen; 1,043 nodes measured 2026-12-08 (§826), 336 added 12.9 (§834) | n/a · **Wiped and re-seeded** |
| **trending_bank.db** (`TRENDING_BANK_DB`) | `trending_bank.py` | `editions`, `spend` | No, shared | 2 editions per day (+ startup slots), kept 30 days, newest two always (`EDITIONS_KEEP_DAYS`, §763) | n/a · **Wiped** |
| **provider_usage.db** (`PROVIDER_USAGE_DB`) | `provider_usage.py`, `gpu_busy.py`, `ahead_budget.py` | `calls`, `spend`, `monitor_readings`, `gpu_busy`, `gpu_lanes`, `gpu_taps`, `ahead_spend` | No, shared | Forever (`monitor_readings` 90 days, `READINGS_DAYS`) | n/a · **never wiped** (like metering) |
| **live_routing.db** (`LIVE_ROUTING_DB`, §264) | `live_routing.py` | `episodes` | No `user_id`; holds the typed question | 14 days (`KEEP_DAYS`) | n/a · kept |
| **pipeline_errors.db** (`PIPELINE_ERRORS_DB`, §269) | `pipeline_errors.py`; `incidents.py` (§488) | `errors`, `steps`, `refusals`; Keith's `incidents` (one row per cause, kept 90 days after closing), `incident_fixes` (the fix report, §490: every fix and every "would", kept 90 days) and `incident_emails` | No `user_id`; holds the typed question | 14 days (`KEEP_DAYS`) | n/a · kept |
| **episode_quality.db** (`EPISODE_QUALITY_DB`, §309) | `episode_quality.py` (`QualityStore`) | `episodes`, `listens`, `labels` | `listens` only (the account that listened); `episodes` holds the typed question | 60 days (`QUALITY_KEEP_DAYS`, §763; was 180); the evidence text until graded, at most 14 days (`QUALITY_EVIDENCE_DAYS`) | `listens` erased · **Wiped** |
| **communities.db** (`COMMUNITIES_DB`, §579) | `communities.py` (`Store`) | `leads`, `runs` | No listener; holds public community pages, a contact a community publishes, and the admin's notes | Untouched leads 30 days (`KEEP_DAYS`); a lead a person moved is kept; runs 30 days | n/a · kept |
| **ads.db** (`ADS_DB`, §1006) | `ad_store.py` (`Store`) | `clips`, `readings`, `problems`, `runs` | No listener; holds public reels' links and captions, the handle that posted each, and which admin checked it | Clips until a person puts them away (kept, never offered again); runs 90 days (`KEEP_RUNS_DAYS`) | n/a · kept |
| **thumbnails.db** (`THUMBNAILS_DB`) | `thumbnails.py`, `team_logos.py` | `thumbnails`, `spend`, `runs`, `team_logos` (§816) | No, shared | One picture per tree node, plus extras for the most searched subjects (§778) and a person's own (§813); the bytes are in R2 with a bucket (§330) | n/a · kept |
| **local_news.db** (`LOCAL_NEWS_DB`) | `local_news.py`, `places.py`, `weather.py` | `outlets`, `items`, `demand`, `excluded`, `places`, `place_suggestions`, `weather` | No (no `user_id`) | Items pruned daily past 30 days (`LOCAL_NEWS_KEEP_DAYS`, never below the 14-day window; each outlet keeps its newest 200, §208); demand 30 days | n/a · kept |
| **gdelt_export.db** (`GDELT_EXPORT_DB`, §211) | `gdelt.py` (`ExportStore`) | `files`, `articles`, `theme_counts`, `domains`, `meta` | No, shared | 24 hours of GDELT's 15-minute export files (`GDELT_EXPORT_KEEP_HOURS`), ≤ 1,500 articles per file. **Always a file**, on the web machine, even with Postgres (§763) | n/a · kept |
| **story_pool.db** (`STORY_POOL_DB`, §267) | `story_store.py` (`StoryStore`), `stories.py` | `snapshots` | No, shared | One row each for the pool (≤ 96 stories) and its ledgers, rewritten every refresh | n/a · **Emptied** |
| **archive.db** (`ARCHIVE_DB`, §308) | `history_archive.py` (`SQLiteBackend`) | `intake`, `episode_sources`, `facts`, `live_series`, `withdrawn` | No, shared | The history archive when it is not on MongoDB Atlas (tests, staging, a fresh clone). Production is on Atlas (`ARCHIVE_BACKEND=atlas`, seen on `/api/health` 12.10, §844). Only approved providers' material is kept, whether or not Consuela runs (§429). Intake's passages kept until Consuela consolidates the article, then cleared at once (§400) - the record keeps its link, title, outlet, grade, date and nodes; at most `ARCHIVE_INTAKE_MAX` = 500,000 articles, oldest dropped; links and facts kept. `withdrawn` holds readings taken out by `tools/withdraw_refused.py` (§430) for 30 days, restorable, then purged | n/a · kept |
| **housekeeper.db** (`HOUSEKEEPER_DB`, §399) | `agents/housekeeper.py` (`ReportStore`) | `consolidations`, `merges`, `evals`, `jobs`, `refiles`, `state`, `recall_evals` | No, shared | What Consuela chose for each intake article - the chosen sentences and each figure's status, or why it was held - in her dry run and her live runs; every merge her dedupe made or would make and every conflict it flagged, with both texts and both models' answers (§401); every run of her dedupe eval (`tools/consuela_report.py`, `--merges`). No listener, no passage beyond the chosen sentences | n/a · kept |
| **demographics.db** (`DEMOGRAPHICS_DB`, §415) | `demographic_totals.py` (`TotalsStore`) | `totals` | No: groups only | One row per kept cell - a week, a kind of story, a breakdown (none, age group, gender, region) and its group, with listeners, searches and plays - only for groups of 100 or more, and a breakdown kept whole or not at all. Recomputed nightly for this week and last from the accounts, the `demographics` consent, the place and the event log, read in place; never a row per person, never a guest or a Private search. Kept indefinitely, reviewed at two years | n/a · **Wiped** (from the log) |
| **wikimedia.db** (`WIKIMEDIA_DB`, §278) | `wikimedia.py` (`ReferenceStore`) | `answers`, `enterprise` | No, shared | Each name's reference answer for 24 hours, deleted past that by the hourly tidy (§763); one Enterprise request count per month | n/a · kept |
| **billing.db** (`BILLING_DB`, §656-§658) | `billing.py`, `apple_iap.py` | `subscriptions`, `stripe_events`, `apple_tokens`, `students`, `fam_members`, `fam_invites`, `mix_listens` | Yes | While the account is; Stripe's events kept so each is applied once | Erased · **never wiped** |
| **episode_logos.db** (`EPISODE_LOGOS_DB`, §819) | `episode_logos.py` | `episode_logos`, `runs` | No, shared | TheSportsDB's badge per team, re-read weekly (`REFRESH_DAYS` = 7), each waiting for a person's approval | n/a · kept |
| **worker.db** (`WORKER_DB`, §795, §844) | `worker_role.py` (`BeatStore`) | `beats`, `follows` | No | One heartbeat row per role (every `BEAT_SECONDS` = 60 s); one row per commit fam asked fam-worker to follow | n/a · kept |

### 2.2 Each store: what it holds, who writes it, who reads it

**scripts.db — the shared episode cache** (`cache.py`, `SqliteScriptCache`)

- `scripts`, one row per cache key (`pipeline.key_for` is the only key):
  `query`, `sentences`, `minutes`, `title`, `summary`, `category` (the
  writer's `<<CATEGORY:>>`), `category_node` (Nando's one tree node, placed at
  the request and confirmed after the writer, read first by
  `app._episode_category`; '' when he did not file it, §371), `thread` (the `<<NEXT:>>` prediction),
  `sources`, `bucket` and `vector` (float32 blob, the near-match index),
  `author` (the first writer's listener id, provenance only), `origin`
  (`search`, a browse surface, or `archive`), `voice`, `sourced_at`,
  `fresh_until`, `expires`, `ttl`, `plays`, `hits`.
- `episode_audio`, keyed `(key, voice)`: with a bucket (production) only the
  R2 object's name, `tier` (`kept` once saved, shared or vibed, §237),
  sentence `starts` and length - never the bytes (§293); without one, the
  audio itself packed as Opus at 24 kbps (`AUDIO_CODEC`, §237; `zlib` restores
  §132's packing), with `sample_rate`, `bytes` and `played` (the LRU clock).
  Production voice and whole episodes only (`keeps_audio`). `audio_deletes`
  queues bucket objects to delete.
- **Heard-episode archive (§173).** Every served episode has an id,
  `cache.episode_id(key, sourced)`, sent as `X-FAM-Episode`. When a key is
  written again with *different* words, the old row and its audio move to
  `archive_key(key, sourced)` with `origin = "archive"`, `fresh_until` 1
  (never current), no bucket or vector (never a near match) and `ttl` 0
  (never slides). `/api/audio?episode=` resolves an id (`resolve_episode`) and
  replays it without writing; `/api/history` pins what a history row names
  for 14 days (`keep_until`, `app._pin_heard`).
- Written by: the pipeline on every episode (search, tiles, DailyFAM and
  Trending editions, prefetch at `script` level), and the staging-only
  `POST /api/admin/episodes` (import).
- Read by: every surface that plays an episode; Explore and the A-Z catalogue
  (`cached_only`, `recent()`); trending searches (`recent(origin="search")`,
  the last 2 h); the sign-up samples; `/api/next`; `/api/transcript`.

**myfam.db — the event log and the learned model** (`topics.EventStore`)

- `events`: `user_id`, `kind`, `topic_id`, `text`, `tags`, `thread`,
  `section` (which rail it was on), `algo` (`topics.ALGO_VERSION`, now
  `2026-12-03.1`, §764), `at`. Kinds (`topics.EVENT_KINDS`): search, play,
  complete, skip, pick, share, vibe, save, `mix_add` (§202, logged by
  `app._record_mix_adds`), `not_interested` (a tile's ⋯ only, §499) and
  impression. `hide` is no longer accepted (§171); old rows are ignored.
  Impressions are written at most once an hour per listener and tile and
  kept 14 days (§764).
- `heard_listens` (§433): who heard which question, the latest listen past
  the heard threshold (30 s / 30% or a finish), kept apart from `events` so
  taste never reads it; `heard_days`: one row per listener a day, for
  `/admin`'s return counts; `rail_heard` (§837): half an episode heard, which
  takes the tile off the rails; `listen_clock` and `listen_time`: the last
  reported position and the listening time it credits (never more than the
  wall clock allows).
- `learned_rank`: the fitted re-ranking model, one active row.
- **Only accounts are logged.** A guest's events are never written
  (`app._remembers`, `account-gates-kept`).
- Read by: `taste`, every myFAM rail (Most played reads `plays_since` over
  24 h; What you missed reads plays 3-7 days old), the engagement table,
  `learned_rank` training, the vocabulary sweep, the sign-up samples.

**preferences.db** (`preferences.py`): one row per listener: `interests`
(facets), `topics` (chosen subjects, newline-separated, §170), `hidden_interests`,
`profile_interests` (the five pinned), `language` (kept, no picker),
`city`/`region`/`country`, `searches_public` (§190, default off),
`weekly_recap`, `intro_done`. A guest's interests are never written here; they
live in page memory (§4).

**accounts.db** (`accounts.py`, `waitlist.py`)

- `accounts`: `user_id`, `email`, `phone`, `password` (scrypt), `plan`,
  `display_name`, `birth_date`, and since §183 the waitlist columns:
  `status` (`waitlisted` / `active`), `referral_code`, `referred_by`,
  `vl_referral_code`, `vl_participant_id`, `waitlist_joined_at`,
  `access_granted_at`; since §411 `gender` (one of `accounts.GENDERS`, or
  ""). The activation step (`activation.py`, `/api/activation`) asks for the
  date of birth (13 and over; under 13, confirmed, deletes the account), the
  place (the profile's, in preferences) and the gender - never shown to
  anyone; erased with the account.
- `named_invites` (§1007): one row per invite made for a friend by first name:
  a random `token`, `inviter`, the cleaned `first_name`, `mode`, a time for
  each step (made, share sheet opened, sent, opened, forwarded, joined) and
  `joined_user`. Deleting the sender's account blanks the name and the sender.
- `sessions`: the **hash** of each session token, `expires` (90 days,
  `accounts.SESSION_TTL`). `identities`: Google/Apple subject per account.
  `password_resets`: the hash of each emailed reset code (§244).
  `ambassadors`: admin-made codes, who holds each and since when.
  `demos` (§847): a table demo's exit PIN and one-use hand-off code, both as
  hashes; the demo's account row is marked `demo_at`, has no credentials and
  is erased when the demo ends.
- `waitlist_settings` (the admin's `access_cutoff`) and `waitlist_outbox`:
  every Viral Loops call to make, with `attempts`, `next_at`, `last_error`,
  `done_at`. Retries at 60 s, 5 min, 15 min, 1 h (`waitlist.RETRY_DELAYS`); a
  4xx other than 408/429 is finished with its error kept. A signup is never
  lost to an outage.

**social.db** (`social.py`)

- `people`: `name`, `handle`, `avatar` (≤ 96,000 bytes), `joined`,
  `last_seen`, `followers_seen`.
- `follows` (asymmetric; a friend is the mutual case, derived never stored),
  `announced` (followers already announced).
- `echoes`: vibes, with `caption` (≤ 150 chars, `social.MAX_CAPTION`, §203).
  Kept indefinitely (§162); the story ring shows the last 24 h.
- `ratings`: likes (and old dislikes from installed clients), keyed
  `(user_id, query, minutes)`.
- `vibe_likes`, `notes` (words on a story with no episode, ≤ 280 chars),
  `story_views` (who watched which story item, §803), `close_friends`,
  `joined_notices` (one "just joined" notice per contact match, §669).
- `comments` and `comment_likes` (§203): keyed `(query, minutes)` so every
  listener reads one thread; one level of replies (`parent_id`); text ≤ 500
  (`MAX_COMMENT`), slurs removed. Read by anyone, written with an account.

**messages.db** (`messages.py`): `messages` (text ≤ 1,000 chars, or an
episode), `reads` (read marks), `clears` (per-side "Delete chat", as a row id),
`groups` and `group_members` (group chats, a `g:` thread, ≤ 32 people).

**saved.db** (`saved.py`): `items` (Save for later pointers; the old
`downloaded`/`bytes` columns are unused), `folders` (kind `saved` or `vibe`,
§162), `vibe_files` (which folder a vibe is filed in), `progress` (resume
position with `duration` and `context`, which feeds Pick up where you left
off), `history` (14 days, with `episode` since §173), `dismissed`.

**shares.db** (`sharing.py`): one row per share link, `query`, `minutes`,
`title`, `opens`. `/s/<id>` reads it; `ShareStore.is_shared` lets exactly a
shared episode through the waitlist gate.

**feedback.db** (`feedback.py`): Instant feedback reports: `text` (≤ 4,000),
`screen`, `build`, `page`, `viewport`, `agent`, `episode` (a snapshot of what
was playing: transcript ≤ 30,000 chars, ≤ 30 sources, §175), `resolved_at`,
`note`.

**mixes.db** (`mixes.py`, `push.py`, `push_stories.py`, `daily_edition.py`, `watch.py`)

- `mixes`: `name`, `items` (followed subjects such as `f:nfl~Eagles`, typed
  topics, picks; never audio), `public` (new mixes public), `cover` (a
  bucket path since §330), `source_id`/`source_user` (copies), `listen_at`
  and `listen_tz` (§184). `mix_members`: a joint mix's collaborators.
- `push_subscriptions` (endpoint, keys), `push_prefs` (what each listener is
  told and when, §562), `push_log` (what was sent, so "myFAM is ready" goes
  once a day per person) and `push_stories` (big stories found, and the
  admin's decision).
- `daily_editions`: the 05:00 Eastern edition's build ledger (claimed, built),
  30 days.
- `watch_*` (§706): the watcher's followed subjects, what it looked at, the
  events it found and its state.

**quotas.db**: `counters` and per-episode `charges` per window, kept 60 days
(`quotas.KEEP_SECONDS`). Enforced in production from §207 until §519, which
set `ENFORCE_QUOTAS=0` on `fam` (everyone unlimited for now; every account's
free month starts at launch, `rule:free-month`).

**billing.db** (`billing.py`, §656-§658): a paying account's subscription
(Stripe on the web, Apple's StoreKit 2 on the iPhone), each Stripe event's id
so it is applied once, Apple's `appAccountToken` per account, `.edu`
verification codes for the Student plan, the FAM plan's members and invite
codes, and `mix_listens` (how far a free listener got into each mix: half of
any mix is free). Signed events from Stripe and Apple are the only thing
that changes a paid plan.

**metering.db**: `usage`, one row per episode: tokens (including
`cache_read_tokens`/`cache_write_tokens`, §179), web searches (`web_searches`; renamed from the first vendor's name in §279), live calls,
`audio_seconds`, `cache_hit`, and cost split `claude_usd` / `web_search_usd` /
`gpu_usd`. Since §966 the GPU line uses the 16 GB card's estimated speed
(`SYNTHESIS_REALTIME_FACTOR` 2.75, §651) at its billed `GPU_USD_PER_HOUR` 0.58
(§784); from §207 it was the 4090's measured 4.6 at 0.69.
`agent_calls` (§347), one row per agent request that got past its
switches: agent, task, surface, status, vendor, the model asked and the one
that answered, rule-book version and SHA-256, prompt fingerprint, tokens,
`cost_usd` (NULL when nothing was sent) and the reason. No listener id and
none of the material. Append-only and never wiped, like `usage`.

**agents.db** (§349): `tasks`, the agents' background queue - one row per
`agent:kind:key` with its status, a hash of its input, the input of the last
finished run (so a re-run with nothing new is refused), attempts and claim
times - and `holds`, an agent held with why and when until the owner
releases it. Ids and hashes only: no listener and no material. Created by
the first task. `nando_labels` (§381): the answer key's grade of each
written episode - its cache key, question, node, confidence, reason and the
judge's model; never a listener id, never a private search's episode.
Each grade also keeps the node's path when graded and, once the tree
prunes its node, when it was retired and the nearest ancestor it points at
(§387) - never deleted by the tree, only marked - and whether a node minted
under it flags it for a fresh grade (`regrade`; flagged only, never read
again, §391). `nando_asked`: every episode key the answer key was asked
about, answered or not, so none is read twice (nando.md rule 12, §391). `nando_tree`: the tree as
the last nightly look saw it (node and parent). `nando_model` (§385): one
row, Nando's trained classifier's weights and how it measured itself.

**attachments.db**: extracted text of attached documents (≤ 24,000 chars),
purged after 6 h. An attached episode is never cached.

**voice_registry.db**: RunPod workers that registered themselves (url, port,
contract, sample rate, engine, commit, last seen).

**voice_bank.db** (`voice_bank.py`): `voices` (the reference recording as a
**BLOB**, ≤ 8 MiB, with its SHA-256 and rights record), `choices` (each
listener's search voice), `pronunciations` (the lexicon of respelled names,
from EI, the writer or an admin, §165; a personal episode's names are never
stored).

**categories.db**: the vocabulary tree: `label`, `parent_id`, `depth`,
`source` (`seed`, `search`, `story`, `interest`, `model`), `uses`,
`listeners` (a count, never ids), `first_seen`, `last_seen`. Since §202 the
seed (`category_seed.py`) includes 90 NFL/NBA/MLB/NHL teams under their
leagues. This tree is also the **taste tree**: a listener's profile is drawn
over it (`topics.taste_tree`, served by `/api/profile`) but is **never
stored**; it is computed from `events` and `preferences` on each request.

**trending_bank.db**: `editions` (one per slot, 05:00 and 17:00 ET, plus
`startup:` slots for Start here; `payload` is the written edition; 30 days,
newest two always) and `spend` (GNews requests per day, shared with the
watcher, which spends only after Trending's reserve, §848).

**provider_usage.db** (`provider_usage.py`, §179): `calls` per UTC day per
provider: `balldontlie` (and `balldontlie/<league>` per league, §275, §280), `parallel`, `perplexity`,
`gdelt`, `polymarket`, `gnews`, `tiingo`, `wikidata`, `wikipedia`,
`wikimedia_enterprise`, `nws`, `open_meteo`, `local_feeds`, and since §480
`x`, `anthropic` (every Claude request, counted at the client; `/messages`,
`/batches`), `gemini` (`/images`, `/model list`) and `r2` (`/class A`,
`/class B`, `/delete (free)`). Counted in memory and flushed at most every
10 s (`FLUSH_SECONDS`); a failed write keeps the counts and is said on the
row and in `/api/health` → `tracking` (§480). Each limit is also a number
(`allowances()`): a daily or monthly quota with what was used and the share,
a rate with none, or None. Feeds `/admin`. Its second table, `spend` (§481),
is what model calls cost per UTC day by `source` (`episodes`, `edition:*`,
`prefetch`, `agent:<role>`, the composer, the placer, thumbnails...) and model:
calls, tokens, dollars at `metering.PRICES`, and calls with no price
(`unpriced`, never $0). Every Claude answer is counted once there
(`metering.Usage.add_model_call`, `metering.count_call`); no listener id.
Its third, `monitor_readings` (§483), is Keith's usage monitors' readings of
each service's own figures (RunPod's spend so far), one row per reading as
JSON, kept 90 days. `gpu_busy`, `gpu_lanes` and `gpu_taps` (`gpu_busy.py`,
§783) count the voice GPU's busy hours for `/admin`; `ahead_spend`
(`ahead_budget.py`) is what work done ahead of the tap spent per day. Since §211 `gdelt` counts the export-file downloads (~200 a day,
whatever the traffic), never a listener's request. The licence check (§207, `provider_usage.licences()`) stores
nothing: it reads the providers' plan settings and whether an Open-Meteo key
is set, and reports `commercial_ready` on `/api/health`.

**thumbnails.db** (§160): one tile picture per category-tree node (a WebP of
about 30 KB - 32 KB measured for `sports`, §800), its scene, prompt, the
checker's verdict, status; `spend` (one row per image requested) and `runs`.
With a bucket the bytes are in R2 and the row keeps the object's name
(§330); a tile is sent by a signed link (§800). `team_logos` (§816) keeps
each team's score-card badge.

**episode_logos.db** (§819-§823): TheSportsDB's badge for each team and
league, matched to FAM's teams, with its status (waiting, approved, rejected,
blocked) for `/admin/episode-logos`; `runs` records each weekly refresh. An
episode wears a logo only once a person approved it.

**worker.db** (§795, §844): `beats`, one row per role - fam-worker's last
heartbeat, its build and any loop that stopped - read by `/api/health` on the
web; `follows`, one row per fam commit for which fam asked Render to deploy
fam-worker at that commit, claimed so two web instances never both ask.

**local_news.db** (§194; three modules, one file)

- `outlets` (`local_news.py`): the outlet registry: name, homepage, feed,
  town/county/region/country, `scope` (town, county, mention), feed `state`
  (new, healthy, stale, broken, no_feed, blocked, disallowed, excluded,
  retired), polling clocks (`etag`, `next_poll`, `typical_gap`). Seeded from
  `local_outlets.json`; grows from `tools/local_outlets.py` and the web search rung.
- `items`: collected feed items (title, summary, body, published). Only items
  within `LOCAL_NEWS_WINDOW_DAYS` (14) are used as evidence.
- `demand`: which towns were asked about (no listener id); polling and
  weather sweeps cover places asked about in the last 30 days.
- `excluded`: publishers that asked not to be read.
- `places` (`places.py`): resolved places (county, region, country,
  coordinates), kept permanently; never resolved from a model or from a
  listener's saved location.
- `weather` (`weather.py`): one structured forecast snapshot per place,
  fetched on first ask and swept at 05:00 and 17:00 local time. US warnings
  are asked live, not stored.

**The history archive** (`history_archive.py`, §308; `ARCHIVE.md`): in
MongoDB Atlas in production once `ARCHIVE_BACKEND=atlas`, else
**archive.db**. Four collections (tables), no listener in any of them:
`intake`, one record per article URL that entered a written episode's packet
(title, outlet, grade, publish date, up to 8 passages, the subjects and
categories of the episodes that used it, first and last seen, how often) -
the raw material Consuela, the housekeeper agent, will digest
(`docs/FAM_AGENTS.md`), kept until then, at most `ARCHIVE_INTAKE_MAX`;
`episode_sources`, each written episode's article links (and, when Nando
filed it, its node - §404) keyed by its
`cache.episode_id`, for a sources view on the episode screen; `facts`, the
key sentences and figures the agent keeps, each with a 384-number vector,
recalled beside the search; `live_series` (§396), every reading of a live
score or price, one record per subject, metric and moment (empty until
Consuela writes it). Filed by node (§396): a fact carries Nando's node id
and its path (`node_id`, `node_path`), an intake record the nodes of the
episodes that used it (`nodes`), a reading its node id - all empty when
Nando did not file the episode, which with `AGENTS=0` is always. While
Consuela runs (§397) only an approved provider's material is stored
(`HOUSEKEEPER_APPROVED_PROVIDERS`; Parallel, Finnhub and API-Sports never),
and the sweeps' scores and prices become readings of `live_series`. Never a
private search or an attachment. An article several episodes' nodes
claim is filed under all of them (§413): the first is the fact's `node_id`,
the rest its `also_nodes`, and Sonic finds it under any. **Sonic reads it read-only** (§403):
`facts` and `live_series` only, never `intake`, through his own read-only
Atlas user (`MONGODB_READ_URI`) or the file opened `mode=ro`, every
statement gated to a read. A fact Consuela's dedupe marks a repeat
(§401) stays, inactive, with `superseded_by`, `superseded_at` and
`superseded_why`, for `HOUSEKEEPER_SUPERSEDED_DAYS` (30) before it is
deleted; the keeper holds its link and count in `corroborations`. After 90
days a plain sentence is folded into its article's one `link` fact (§402) -
the publisher's title, the link, date, grade and node, no vector, so the
recall never offers it - and marked superseded the same way; figures, quotes
and live records stay. When Nando's tree prunes or moves a node, facts,
intake records and readings filed under it are re-filed to the nearest
surviving ancestor (`housekeeper.db`, `refiles`, records each one).

**communities.db** (`communities.Store`, §579): `/admin/groups`' leads.
`leads`, one row per Facebook group, subreddit, X Community, Discord server
or Slack community a web search found: its name, public page, member count,
the public way to its admins (the group's admin list, modmail, its
moderators page), an email only when the community publishes one as its
contact on that page, an admin's name or handle only when that page states
it, the three hypothesised episodes and the drafted first message, a kept
episode that fits, and the admin's status, notes and the handle they found;
since §581 whether a run found it or a person sent it to Egan (`source`),
the sender's note (phone numbers removed) and what its facts were read from
(Reddit's or X's API, or a web search).
**No phone number is ever stored** (`communities.strip_phones` runs over
every text kept, the notes included). `runs`, what each search asked and how
many searches it spent, counted as each is made (§582), which is how the
daily ceiling is counted. No
listener's data; untouched leads pruned after 30 days. Read only by
`/admin/groups`. (Replaced `x_threads.db`, §321, removed in §579.)

**ads.db** (`ad_store.Store`, §1006): `/admin/ads`. `clips`, one row per public
Instagram or Facebook reel a person pasted: its link, caption, the handle that
posted it, the month or day it was posted, what a person says happens in it,
which exclusions it is and which admin checked it (their email). `readings`, its
likes, comments and shares each time somebody noted them; empty means not
recorded, never 0. `problems`, the problems FAM's ads answer. `runs`, each run's
saved state, time and tokens, kept 90 days. No video is ever fetched or kept,
phone numbers and email addresses are taken out of the text, and **the handle is
never sent to a model**. No listener's data. Read only by `/admin/ads`.

**episode_quality.db** (`episode_quality.QualityStore`, §309): how well each
written episode was written. `episodes`, one row per episode cached anywhere
(a tap, prefetch, DailyFAM, Trending) - never an attachment's, which is never
cached, and never a private search's - with its script, the writer's category words, story shape, writer
model, a hash of the writer's instructions, which arm of Shakespeare's trial it
was in (`editor_arm`, §454; "" when no trial ran), the code's six scores and, when
grading is on (`QUALITY_GRADE`, off by default), the grader's; the evidence the
writer read is kept only until it is graded, at most 14 days. `listens`, the
furthest point each signed-in account heard each episode (from
`/api/progress`; never a guest's, and the app sends none for a private
search), erased with the account. `labels`, the owner's own 1-5 scores, which the grader is checked
against. Read only by `/admin`'s Episode quality page and
`tools/quality_report.py`; nothing a listener sees reads it.

**wikimedia.db** (`wikimedia.ReferenceStore`, §278): the reference look's
answers - one row per asked name (or name plus the question's words, when two
entries shared the name), holding the raw Wikipedia summary and Wikidata facts
or "" for no match, read for 24 hours - and `enterprise`, the calendar month's
count of Wikimedia Enterprise requests, so `WIKIMEDIA_MONTHLY_REQUESTS` holds
across restarts.

**The matchup figures** (`matchup_store.py`, §876): the second store kept
on Atlas, beside the archive, in collection `matchup` of the archive's
database, written through `MONGODB_URI`. One document per figure (a team's
season figures, a game's teams, baseball's starters, a team's NFL defence, a
league's standings) as tagged JSON, each with `expires` and a TTL index: 36
hours (`matchup.MAX_AGE`), the NFL's sums 200 days. Written behind memory in
batches, read back at boot (`restore_from_store`) and for a page memory does
not hold (`restore_pair`). Only where the archive is on Atlas; elsewhere off
(`MATCHUP_STORE=0` on staging), and the pages keep to memory. No listener.

**story_pool.db** (`story_store.StoryStore`, §267): the live story pool and
its ledgers (`_FIRST_SEEN`, `_RETIRED`), as two JSON rows in `snapshots`,
rewritten after every refresh and read back at boot (`stories.restore`), so a
redeploy keeps every story's clock and composed title. A wipe empties it
(`stories.forget_saved`).

**gdelt_export.db** (`gdelt.ExportStore`, §211): FAM's own copy of GDELT's
15-minute GKG 2.1 export files, written by one background job (`gdelt.sync`,
every `GDELT_EXPORT_POLL_SECONDS` = 900). `files` (one row per file read),
`articles` (title, domain, publisher country, themes, names; ≤ 1,500 per
file), `theme_counts` (taken over every article in a file), `domains`
(GDELT's domain-by-country list, fetched monthly) and `meta`. Rows older than
`GDELT_EXPORT_KEEP_HOURS` (24) are pruned. The story pool, the trending
registry's GDELT source and the research ladder's GDELT rung read only this
copy; an empty copy, or one over an hour old, is reported as an outage
(`ExportStale`). Holds no listener data.

### 2.3 What a wipe and an account deletion do

```mermaid
flowchart LR
  subgraph Wipe["demo_data.wipe(scope='all')"]
    W1[seed listeners erased] --> W2[scripts.db cleared, audio too]
    W2 --> W3[myfam.db events + learned_rank cleared]
    W3 --> W4[story pool, trending_bank, daily_editions dropped]
    W4 --> W5["_forget_what_the_log_taught:<br/>categories cleared, cached tree and<br/>engagement table dropped, seed re-applied"]
  end
  subgraph Never["Never wiped"]
    N1[accounts.db] --- N2[metering.db] --- N3[provider_usage.db]
  end
```

- **`scope="seed"`** removes the three demonstration listeners (through
  `erase_listener`) and the scripts they authored.
- **`scope="all"`** additionally empties the script cache and the event log,
  and everything derived from the log (`wipe-derived`). It does not touch
  other real listeners' social, saved, mixes or messages, and never touches
  accounts, credentials or metering.
- **Account deletion** (`app.erase_listener`) empties every per-listener store
  (events, mixes and push, social including comments and likes, preferences,
  attachments, quotas, messages, saved, shares, voice choice, waitlist
  outbox, then the account, identities and sessions). It **anonymises**
  metering and feedback rather than deleting them. It keeps every episode in
  the shared script cache but clears this listener's id from the `author`
  column of the scripts they wrote (`anonymise_author`, §208). A seed wipe
  drops the seed's scripts *before* erasing the seed's listeners, so it can
  still find them.

### 2.4 How much data: size estimates

**Measured:** production's database held **888 MB of data** on 2026-12-03,
behind 256 MB of memory, before GDELT's copy moved out of it (§761, §763);
the owner then moved `fam-db` to 1 GB of memory and 5 GB of disk. Everything
else below is an **estimate**, recomputed 2026-12-13 from the schema and the
constants named; `/api/health` → `database.tables` (the fifteen biggest
tables) and `database.fit` (§764) give the real numbers.

| Item | Working (estimate unless labelled) | Where it lives |
|---|---|---|
| Kept audio | Opus at 24,000 bit/s (`AUDIO_OPUS_BITRATE`, code) = 3,000 B/s = **0.18 MB a minute**. A browse episode measured 67 s on average (§882) ≈ 0.2 MB; a 5-minute search ≈ 0.9 MB | **R2, not the database** (§293); without a bucket, under 512 MB on a disk or 128 MB in Postgres (`cache.audio_ceiling_mb`) |
| Tile pictures | ~30 KB a WebP (32 KB measured, §800). 382 pictures (§800) × 32 KB ≈ **12 MB**; the ceiling is `MAX_NODES` 4,000 × 30 KB ≈ 120 MB plus extras | **R2** (§330); the row keeps a name |
| A script row | ~1.4 KB of words for a 225-word browse script (§882's target; 4.5 KB for 750 words) + ~3 KB of sources + 1 KB vector (256 × float32, `embeddings.DIMS`) + ~1 KB of title, summary and clocks ≈ **5-10 KB**, kept 7 days (`CACHE_LIFE_SECONDS`) | Postgres |
| A quality record | The script again (~1.5-4.5 KB) + scores, plus the evidence until graded (5 sources × 3 passages × ~600 chars ≈ 9 KB) ≈ **~20 KB for 14 days** (`QUALITY_EVIDENCE_DAYS`), **~10 KB to day 60** (`QUALITY_KEEP_DAYS`) | Postgres |
| Per 1,000 episodes written a day | scripts 1,000 × 7 d × 10 KB = 70 MB; quality 1,000 × 14 d × 20 KB + 1,000 × 46 d × 10 KB = 280 + 460 = **~0.8 GB in all**. The quality records, not the scripts, are the larger part | Postgres |
| Episodes written ahead each day (code) | Trending 10 × 2 slots = 20; Start here 8 × 2 = 16; the rails edition every pool story twice a day, ≤ `POOL_STORE` 96 × 2 = 192; DailyFAM one per distinct subject in an active mix. Searches add one each | - |
| Impressions per listener | 18 rows a page load (§763), at most once an hour per tile (§764), kept 14 days (`IMPRESSION_KEEP_DAYS`). A daily listener opening in 3 different hours: 18 × 3 × 14 = 756 rows × ~400 B with three indexes ≈ **0.3 MB**. (Before §764 - every load written, 30 days, say 5 loads a day: 2,700 rows ≈ 1.1 MB, which is §763's "about 1 MB".) | Postgres |
| Other events per listener | ~45 a month (plays, searches, picks...) × ~400 B ≈ 18 KB a month, kept for ever ≈ **0.2 MB a year** | Postgres |
| At 10,000 daily listeners | impressions 10,000 × 0.3 MB ≈ **3 GB**, plus events ~2 GB a year, plus episodes (above) | Postgres |
| Local news item (with body) | ~2-5 KB; pruned daily past 30 days, each outlet keeping its newest 200 (§208) | Postgres |
| Metering row | ~300 bytes, one per episode, kept for ever | Postgres |
| GDELT's copy | ≤ 1,500 articles a file × 96 files a day (24 h at 15 min); `/api/health` reports `copy_mb` (not measured, §763) | fam's local disk |

**Postgres's memory is the first limit, then its disk.** §761 measured a
database slowed by 888 MB of data behind 256 MB of memory. On the 1 GB / 5 GB
plan the estimates above put impressions at about 3 GB at 10,000 daily
listeners, so impressions are still the first thing to shrink (§763). A
DELETE does not shrink a Postgres table: run `tools/db_compact.py`
(`POSTGRES.md`). Move up a plan when `database.fit` says so - prices are in
`FINANCIAL.md`. Staging's 1 GB disk holds its SQLite files; a full disk there
stops every write in staging.

---

## 3. In-memory stores

These belong to one process and are rebuilt on restart. None of them is a
source of truth.

| Store | Module | Holds | Limit / TTL (code) |
|---|---|---|---|
| Live captions | `live_captions._TRACKS` | Sentences and audio offsets of episodes being generated, plus the `/api/progress` marks | 64 tracks (`MAX_TRACKS`) |
| Brief store | `prefetch.BriefStore` | Warmed EI briefs | 1 h (`PREFETCH_BRIEF_TTL_SECONDS`); a degraded brief is never stored |
| Story pool | `stories._POOL`, `_RETIRED`, `_FIRST_SEEN` | Live stories (≤ 96 kept, ≤ 40 offered), cooldowns, each story's clock kept apart from membership | Shelf life by domain; 36 h cooldown |
| Trending edition | `trending_bank._CURRENT` | The live edition, reloaded from `trending_bank.db` | Reload every 60 s |
| Trending feed (legacy) | `trending._FEED` | Old GDELT themes | 15 min |
| Live facts | `live_facts.FACT_CACHE` | Scores, quotes, odds | Short, by status (in progress shortest) |
| Sports sweep and scoreboard | `balldontlie_scores.CARDS`, `TEAMS`, `STANDINGS`, `SCHEDULES`, `SWEPT_AT` | Today's cards, catalogues, tables, schedules (§277) | 10 min to a day, per process |
| GDELT download state | `gdelt.STATE` | Last success, last attempt, failures in a row, last error, last file (§211; the §207 breaker is deleted) | Process lifetime |
| Provider counts (pending) | `provider_usage._PENDING`, `_PENDING_SPEND` | Requests and model spend not yet flushed to `provider_usage.db`; how writing has gone (`status()`, §480) | ≤ 10 s, or until a failed write succeeds |
| Pipeline error rows (pending) | `pipeline_errors._PENDING*` | Errors, steps and refusals not yet written; past 2,000 of each the oldest are dropped and counted (`status()`, §482) | ≤ 10 s, or until a failed write succeeds |
| Weather lookups | `weather._POINTS`, `weather._PLACES` | NWS grid points, resolved places | Process lifetime |
| robots.txt | `local_news._ROBOTS` | Per-host robots answers | Process lifetime |
| Engagement table | `topics._ENGAGEMENT_CACHE` | Global click-through per tile | Rebuilt every 5 min |
| Tag memo | `topics._TAG_MEMO` | Tile → category tags | Cleared when the tree changes |
| Semantic vectors | `taste_vectors._VECTORS` | MiniLM vectors of tiles and history texts | LRU of 5,000 |
| Learned model | `learned_rank._CACHE` | The active ranking model | 5 min |
| Sign-up samples | `app._WELCOME_MEMO` | The three samples on the sign-up screen | 60 s (`WELCOME_MEMO_SECONDS`) |
| Picture memos | `thumbnails._MEMO`, `_ASKED` | Which picture a tile uses, recent requests | Process lifetime |
| Typing indicator | `typing_indicator._TYPING` | "Is typing" flags | 5 s |
| Matchup figures (§865-§876) | `matchup.TEAMS_HELD`, `GAMES`, `PITCHERS`, `NHL_LEADERS`, `NFL_DEFENSE` | Each game page's records, leaders and team stats, read by the sports sweep | 36 h (`matchup.MAX_AGE`); copied to Atlas and read back at boot where the archive is on Atlas (§876) |
| Stock closes (§887) | `live_sources.HISTORY` | A month of daily closes per followed company, for the stock page | Until restart; refilled by the next markets sweep |
| DailyFAM in flight | `daily_edition._IN_PROGRESS` | Editions' episodes being written, so a tap waits on the edition rather than writing twice | While writing |
| Reads being built (§794) | `app._READS_IN_FLIGHT` | The same GET from the same session answered by the build already running | Until answered |
| Request timings (§782) | `request_times.py` | Every route's timings, what is in flight, the last slow ones | Process lifetime |

This state is per process, which is why `fam` runs one instance
(`numInstances: 1`, §764). The background jobs that hand nothing to a
request in memory run on `fam-worker` instead (`worker_role.WORKER_LOOPS`,
§795); everything in this table stays with the web process.

---

## 4. What the phone or browser keeps

Nothing the ranking depends on is kept on the device for an account. The
device keeps only conveniences, and log-out (`forgetOfflineCopies`,
`forgetLocalPrefs`) empties them.

| Where | Key / name | Holds | Cleared |
|---|---|---|---|
| Cookie (web) | `fam_session` (HttpOnly) | The session token; the server stores only its hash. A browser never reads it. | Log-out; expires in 90 days |
| Keychain (iOS) | bearer token | The same token, sent as `Authorization: Bearer` | Log-out |
| localStorage | `fam.prefs` | Device-only settings: `speed`, `pitch_lock`, `wake_phrase` ("hey FAM"), `time_zone` (the pinned zone, sent as `X-FAM-TZ`), `entry`/`intro` (first-run state). **Never** `interests`, `topics` or `language`: those are stripped on read and write. | Log-out |
| localStorage | `fam.avatar.source` | The avatar crop source (bounded before storing) | Log-out |
| localStorage | `famSignedIn` | Whether this device was signed in | Log-out |
| localStorage | `famLastFeed` | The last myFAM page drawn, for an offline open | Log-out |
| localStorage | `famStoriesSeen` | Which friends' vibe stories were watched | Log-out |
| IndexedDB `fam-offline` | stores `meta`, `audio` (`OfflineShelf`) | **Finished episodes as raw PCM** (not a file, not MP3), for offline listening. ≤ 40 episodes, ≤ 250 MB, oldest-played out first. | Log-out; eviction |
| Cache Storage `fam-shell-v2` | `sw.js` | The app shell only (`/app`, `/fam-audio.js`; `sw.js` `FILES`). Network first; nothing under `/api/` and no audio. | Next service-worker version |
| Page memory | — | The playing episode's PCM; the queue (client state only, §190); a guest's interests and chosen subjects (gone when the page closes) | Page close |

The legacy `fam_uid` key (a client-made id) is removed on load: a listener id
is never accepted from the client (`listener-id-server`).

---

## 5. Limits and guardrails in the code

### 5.1 Size caps on what a listener can store

| Field | Cap | Code |
|---|---|---|
| Message text / title / attached query / group name / group members | 1,000 / 200 / 500 / 60 chars / 32 | `messages.MAX_TEXT`, `MAX_TITLE`, `MAX_QUERY`, `MAX_GROUP_NAME`, `MAX_GROUP_MEMBERS` |
| Comment / vibe caption / story note | 500 / 150 / 280 chars | `social.MAX_COMMENT`, `MAX_CAPTION`, `MAX_NOTE` |
| Attachment upload / extracted text | 8 MiB / 24,000 chars | `attachments.MAX_BYTES`, `MAX_TEXT_CHARS` |
| Display name / handle / avatar | 40 / 24 chars / 96,000 bytes | `social.MAX_NAME`, `MAX_HANDLE`, `MAX_AVATAR` |
| Mix name / typed subject / subjects per mix / mixes per listener / collaborators | 60 / 200 / 20 / **30** / 10 | `mixes.MAX_NAME`, `MAX_QUERY`, `MAX_TOPICS`, `MAX_MIXES_PER_USER`, `MAX_COLLABORATORS` |
| Mix cover | 200,000 chars | `mixes.MAX_COVER_CHARS` |
| Saved folders / title / query | 40 / 200 / 500 | `saved.MAX_NAME`, `MAX_TITLE`, `MAX_QUERY` |
| Feedback text / per listener per hour / everyone per hour | 4,000 chars / 30 / 500 | `feedback.MAX_TEXT`, `PER_LISTENER`, `GLOBAL_PER_WINDOW` |
| Email / phone / password | 254 / 20 / 8-1,024 chars | `accounts.MAX_EMAIL`, `MAX_PHONE`, `MIN_PASSWORD`, `MAX_PASSWORD` |
| Voice reference recording | 8 MiB | `voice_bank.MAX_REFERENCE_BYTES` |
| One RunPod synthesis request | 4,000 characters | `voice_worker/synth.py` `MAX_CHARACTERS` |

### 5.2 Capacity and spend guardrails

| Guardrail | Value | Code |
|---|---|---|
| Kept audio | With R2 (production): the bucket only, a week, then `kept/` while saved, shared or vibed (§237, §293). Without: 512 MB on a disk, 128 MB in Postgres, least-recently-played evicted first, **audio only**: the script stays | `AUDIO_CACHE_MAX_MB` (unset = `cache.audio_ceiling_mb`), `cache._evict_audio` |
| Near-match scan | 400 rows | `CACHE_VECTOR_SCAN` (`config.py`) |
| Vocabulary | 4,000 nodes, ≤ 40 new per sweep, a phrase needs ≥ 3 listeners and ≥ 2 wordings, sweep every 2 h; since §826 a new node is a candidate the owner decides | `categories.MAX_NODES`, `MAX_NEW_PER_SWEEP`, `MIN_LISTENERS`, `SWEEP_INTERVAL` |
| Story pool | 40 offered / 96 kept / ≤ 5 per facet / ≤ 8 per source | `stories.POOL_SIZE`, `POOL_STORE`, `MAX_PER_FACET`, `MAX_PER_SOURCE` |
| Writer output | 16,000 tokens | `MAX_OUTPUT_TOKENS` (`config.py`) |
| Episode length | 1-5 min offered for search (`SEARCH_LENGTHS` in `static/index.html`; the server accepts 1-10, `max_minutes`); every browse surface keyed at 1.5 (`BROWSE_MINUTES`) and written to its content under a hard cap of 2:15 (§836, §882); a playlist topic's daily top five 90 s (§877); a Go Deeper follow-up 1-5 | `config.py`, `episode_length_config.json` |
| Prefetch | 6 per cycle, 50 episodes, 400 briefs, **$2** per day | `PREFETCH_PER_CYCLE`, `PREFETCH_DAILY_EPISODES`, `PREFETCH_DAILY_BRIEFS`, `PREFETCH_DAILY_DOLLARS` |
| DailyFAM edition | No ceiling by default (`DAILY_EDITION_MAX_EPISODES` / `_MAX_DOLLARS` = 0, §359); 6 at a time | `config.py`, `EDITION_CONCURRENCY` |
| GNews | 90 requests per day, shared by Trending and the watcher, Trending first (§848) | `GNEWS_DAILY_REQUESTS` |
| BALLDONTLIE | Per minute, from the plan (`BALLDONTLIE_TIER`: free 5, all-star 60, goat 600) | `balldontlie.PER_MINUTE` |
| GDELT export copy | 24 hours kept, 1,500 articles per file, 8 files backfilled, polled every 900 s; stale after 1 h (§211; the breaker is deleted) | `GDELT_EXPORT_*` (`config.py`), `gdelt.STALE_AFTER_SECONDS` |
| Pace per listener | 1 generation per 3 s, burst 3; 60 reads per window | `RATE_LIMIT_SECONDS`, `RATE_LIMIT_BURST`, `READ_LIMIT_PER_WINDOW` |
| Tier quotas | free: 1 search or Go Deeper a week (`FREE_ASKS_PER_WEEK`, §656), tiles free, half of any mix; every paid plan unlimited. **Off in production for now** (`ENFORCE_QUOTAS=0` in `render.yaml`, §519), off by default in code. Admins are `unlimited`. | `entitlements._build_tiers`, `ENFORCE_QUOTAS` |
| Waitlist referrals | ≤ 20 credited per code per hour | `WAITLIST_REFERRALS_PER_HOUR` |
| Invites by name | ≤ 30 made per member per hour | `INVITES_PER_HOUR` |
| Admin SQL | Read-only SELECT, 500 rows, 4 s; off on Postgres (`POSTGRES.md`) | `admin_tracker.MAX_ROWS`, `QUERY_SECONDS` |
| Account visibility | A listener id is only ever taken from the server-minted session, never from a parameter | `app._listener` |

---

## 6. Retention: how long each thing is kept

| Data | Kept for | Mechanism |
|---|---|---|
| **Episode script** | **7 days** from `sourced_at` (`CACHE_LIFE_SECONDS`). A play slides an evergreen row forward, up to **30 days** from the write (`CACHE_MAX_AGE_SECONDS`). A sent, saved or vibed episode is held while its row is (§612). | `cache._clocks`, `_slide`. Expired rows and their audio are deleted **hourly** (`app._tidy_stores_forever`, §763), no longer at startup. |
| **When a script can be served to a new request** (`fresh_until`) | Game in progress: **0** (never). A sports score or update (`recap`/`update`) short of `final`: **0** (§182). Weather: **1 h** (`WEATHER_TTL_SECONDS`, §194). Scheduled game, result-dependent question, evidence window ≤ 1 day, or volatile keyword: **2 h** (`CACHE_TTL_VOLATILE` 7,200, since §173). Otherwise the whole 7 days. | `cache.ttl_for` (precedence: live status → weather → sports update → outcome-dependent → recency window → keywords) |
| **A heard episode** | 14 days while the listening history shows it | `app._pin_heard` → `cache.keep_until`; a rewritten key's old episode is archived, not overwritten (§173) |
| **Kept audio** | With R2: a week for every episode (`AUDIO_RECENT_DAYS`), then only what was saved, shared or vibed, in `kept/`, while somebody holds it (§237). Without: as long as its script, unless evicted by the ceiling (512 MB disk, 128 MB Postgres). Moved with its script to the archive on a rewrite | `cache.put_audio`, `app._sweep_audio_forever` (hourly), `_evict_audio` |
| **Trending episodes** | Until the edition expires, ≤ 36 h | `TRENDING_BANK_MAX_AGE_HOURS`; the edition rows themselves 30 days (§763) |
| **Events** (plays, searches, …) | **Indefinitely.** Taste weights them with a **14-day half-life**; chosen interests never decay. | `topics.HALF_LIFE` |
| **Impressions** | 14 days (§764; was 30), pruned at most hourly; written at most once an hour per tile | `IMPRESSION_KEEP_DAYS` → `topics.IMPRESSION_TTL` |
| **Listening history** | 14 days, pruned on write | `saved.HISTORY_SECONDS` |
| **Vibes** | Indefinitely (the story ring shows 24 h) | §162 |
| **Comments, likes** | Indefinitely, until deleted by the author or account deletion | `social.py` |
| **Sessions** | 90 days | `accounts.SESSION_TTL` |
| **Waitlist outbox** | Done rows kept; failing rows retried on `RETRY_DELAYS` | `waitlist.py` |
| **Quota ledger** | 60 days | `quotas.KEEP_SECONDS` |
| **Attachments** | 6 hours, purged hourly (§763) | `attachments.TTL_SECONDS` |
| **Vocabulary nodes** | 180 days since last seen. Parents and seeded nodes are exempt. | `categories.NODE_TTL` |
| **Live stories in the pool** | Sports 8 h, markets 18 h, attention 20 h, prediction 4 d from `first_seen`; then a 36 h cooldown | `stories.DOMAIN_SHELF_LIFE` |
| **Warmed briefs** | 1 hour, in memory | `PREFETCH_BRIEF_TTL_SECONDS` |
| **Local news demand / weather sweeps** | Towns asked about in the last 30 days are polled and swept | `local_news.DEMAND_SECONDS`, `weather.DEMAND_SECONDS` |
| **Local news items** | 30 days, pruned daily, each outlet keeping its newest 200 (§208); only 14 days count as evidence | `LOCAL_NEWS_KEEP_DAYS`, `LOCAL_NEWS_WINDOW_DAYS` |
| **Quality records** | 60 days; evidence until graded, ≤ 14 days (§763) | `QUALITY_KEEP_DAYS`, `QUALITY_EVIDENCE_DAYS` |
| **Trending and DailyFAM edition rows** | 30 days, the newest two always (§763) | `EDITIONS_KEEP_DAYS` in `trending_bank.py`, `daily_edition.py` |
| **Reference answers** | Read 24 h, deleted hourly past that (§763) | `wikimedia.py` |
| **A table demo's account** | Erased on exit, when the next demo starts, or after 2 h idle (swept every 10 min) | `DEMO_IDLE_HOURS`, `app.DEMO_SWEEP_SECONDS` |
| **Matchup figures (Atlas)** | 36 h; the NFL's season sums 200 days (TTL index) | `matchup.MAX_AGE`, `matchup_store.py` |
| **Places** | Permanently | `places.py` |
| **Device offline shelf** | ≤ 40 episodes / 250 MB, until log-out | `OfflineShelf` |
| **Metering, provider counts, messages, shares, social, mixes, feedback** | **Indefinitely.** No automatic pruning. | — |

**A guest has no record in the event log.** A guest session is a device, not a
person (§127, `app._remembers`), so none of a guest's plays, searches or
impressions are written. The episodes a deleted listener generated stay in the
shared cache.

---

## 7. The algorithm, wired to the data

The full description of how Made for you chooses, with every constant and a
worked example (a Bengals fan), is
**[`docs/algorithm/ALGORITHM.md`](algorithm/ALGORITHM.md)**. It is generated
from the code by `tools/algorithm_docs.py` (also as a PDF and a PPTX), and
`tests/test_algorithm_docs.py` fails when the code moves without it. **Read
it rather than copying numbers from here.** This section shows only which
stores feed which step. Since §705 Made for you ranks on chosen topics alone
(no listening, place, crowd or learned order; `rule:mfy-chosen-only`), with
the watcher's events first (§706); the chain below is the general ranker the
other choosing rails and the semantic term still use.

```mermaid
flowchart TB
  EV[(myfam.db events)] --> TASTE
  PREF[(preferences.db<br/>interests, topics, place)] --> TASTE
  CAT[(categories.db tree)] --> SHARES
  SHARES["tag_shares(): most specific tag takes<br/>the whole weight, each heading 0.6× per level"] --> TASTE
  TASTE["taste(): Σ weight × 0.5^(age/14 d), normalised to peak 1.0,<br/>then chosen interests added at 2.0, never decayed"] --> AFF
  INV["browse_inventory: live pool (memory)<br/>+ evergreen bank / startup set<br/>+ trending_bank.db"] --> TAGS
  CAT --> TAGS["topic_tags(): declared tags<br/>+ tree matches in the question"]
  TAGS --> AFF["_affinity = Σ profile[t]·tag_weight(t) / √n"]
  EV --> SEM["taste_vectors.scores() — numpy<br/>tiles @ history.T · discount → max"]
  SEM --> SCORE
  AFF --> SCORE["score = (affinity + semantic)<br/>× fatigue × freshness × local × engagement"]
  IMP[(impressions, 14 d)] --> FAT[fatigue per tile] --> SCORE
  IMP --> ENG[engagement: global CTR] --> SCORE
  SCORE --> FLOOR{"score > 0.12?"}
  FLOOR -->|no| DROP[not offered]
  FLOOR -->|yes| LR["learned_rank (myfam.db) re-order<br/>(only if it beat the hand order)"]
  LR --> READY["ready_first: scripts.db hits first"]
  READY --> DIV[diversify: ≤ 2 per heading]
  DIV --> REP["drop repeats: is_repeat<br/>(saved.db history, events)"]
  REP --> MIN[top up to 8 from the evergreen bank]
  MIN --> TILE[[8 tiles on screen]]
```

### 7.1 Inputs, by store

| Input | Store | Note |
|---|---|---|
| Behaviour: search 1.5, play 1, complete 1.5, skip −0.5, pick 2.2, share 2, vibe 2.5, save 2, `mix_add` 2 | `myfam.db events` | code: `topics.EVENT_WEIGHT` (§202). Impressions carry no weight; they only make a tile tired. |
| Chosen interests (facets and named subjects) | `preferences.db` | Added **after** normalisation at `INTEREST_WEIGHT` 2.0, constant (§202) |
| The subject tree | `categories.db` (+ `category_seed.py`) | Specificity: facet 1.0, subtag 1.75, a grown node 1.75^depth. Taste spreads each signal up the tree at `ANCESTOR_SHARE` 0.6 per level. |
| City / region | `preferences.db` | `LOCAL_BOOST` 1.5 on a live story naming them. Country never ranks. |
| Impressions | `myfam.db events` | Fatigue per tile, and the global engagement rate |
| Semantic history | `myfam.db events` + MiniLM at `/opt/fam/embed` | The ranker semantic term (§7.3) |
| What is already written | `scripts.db` | `ready_first` is a sort, never a filter |
| What was heard | `saved.db history`, `myfam.db events` | `is_repeat` |
| The fitted re-order | `myfam.db learned_rank` | §7.4 |

The taste profile itself is never stored. `taste_tree` draws it over the
category tree for `/api/profile`, recomputed on each request.

### 7.2 The other rails

| Rail | Reads |
|---|---|
| Trending | `trending_bank.db` (the GNews edition), ranked by `rank_world` on outlet count and place only; no taste |
| Most played episodes today | `myfam.db` plays in the last 24 h, cached episodes only (`scripts.db`) |
| What you missed last week | `myfam.db` plays 3-7 days old that this listener never heard, cached only |
| Friends | `social.db follows` + their events, cached only; empty rather than strangers |
| Pick up where you left off | `saved.db progress` (< 60 % heard) and finished episodes' Go Deeper prompts, last 24 h |
| Explore / A-Z catalogue | `scripts.db` rows with `origin = search`, not your own (`author`) |
| Trending searches | `scripts.db recent(origin="search")`, last 2 h, still current |

`BACKEND.md` has each rail's fallbacks.

### 7.3 The brute-force similarity step (numpy)

There are two nearest-neighbour searches in FAM. **Only one uses numpy.**

**(a) Ranker semantic term: numpy matrix multiply** (`taste_vectors.scores`)

| Array | Shape | Contents |
|---|---|---|
| `past_matrix` | (H, 384) float32 | MiniLM unit vectors of the listener's up-to-48 most recent positive events |
| `discount` | (H,) | `0.5 + 0.5 × strength`, strength being Σ weight × decay per text, scaled so the peak is 1 |
| `tiles` | (T, 384) float32 | Unit vectors of every candidate tile's question |

```python
best = (tiles @ past_matrix.T * discount).max(axis=1)       # (T,)
term = 0.6 * clip((best - 0.3) / (1 - 0.3), 0, None)        # SEMANTIC_WEIGHT, SEMANTIC_FLOOR
```

- The vectors are L2-normalised, so `tiles @ past_matrix.T` is a **T × H
  cosine matrix** in one BLAS call. Each column is weighted by how strongly
  and recently that item was felt. **Max, not mean**: a tile only has to be
  close to *one* thing the listener cared about.
- The term is *added* to `_affinity`. A near paraphrase
  (`SEMANTIC_NEAR_COSINE` 0.6) of something asked also counts as "names
  something followed" for a live story (§155).
- **Cost (measured, §131):** ~2 ms per page once vectors are cached (LRU of
  5,000); ~58 ms on a new listener's first page. At most 6 new texts are
  embedded inline; the rest in a background thread in batches of 16.
- With no model installed, or `SEMANTIC_TASTE=0`, the term is `{}`.

**(b) Cache near-match: pure Python, not numpy** (`cache.py`, `nearest`;
`embeddings.py`)

- On a cache miss, up to **400** current rows from the same `bucket` are
  compared (the bucket hashes minutes, context, research mode, model, words
  per minute and embedding space). Archived rows have no bucket and are never
  candidates.
- Each stored vector (256-dim signed-hashing embedding, ~1 KB) is compared
  with a plain-Python dot product. A match needs **≥ 0.68** *and* the guards:
  identical numbers, the same need for fresh facts, ≥ 60 % word overlap.
- **Measured:** 8.93 ms per miss; re-phrasing recall 9/41 → **23/41** with no
  false matches, carried by the guards rather than the cosine. That is why
  MiniLM serves the ranker (a near miss costs a weaker tile) and not the
  cache (a near miss would serve the wrong episode).

### 7.4 The learned re-order: numpy logistic regression (`learned_rank.py`)

- **Features**, six per offered tile, rebuilt point-in-time from the
  impression log: affinity, semantic, fatigue (−log damp), engagement
  (log lift), live, broad.
- **Label:** whether the tile was tapped.
- **Fit:** standardise, then L2-regularised (λ = 1) Newton-Raphson, ≤ 50
  iterations (`np.linalg.solve`).
- **Gate:** ≥ 200 rows (`MIN_ROWS`) and ≥ 20 taps (`MIN_POSITIVES`) on each
  side of a time split holding out the newest 20 %; stored in
  `myfam.db learned_rank` **only if its held-out AUC beats the hand order by
  ≥ 0.01**.
- **Serving:** it may re-order tiles that cleared the relevance floor, never
  admit one below it (`dec-embedding`).
- `python tools/learn_rank.py` retrains; `LEARNED_RANK=0` turns it off. A
  wipe drops it with the log.

### 7.5 How the vocabulary tree grows

`categories.py` sweeps every 2 h (`SWEEP_INTERVAL` 7,200 s) over listeners'
searches, the story pool's subjects and typed interests:

- A phrase is promoted when **≥ 3 listeners** used it in **≥ 2 wordings**.
- A fragment whose support equals a longer phrase containing it is dropped.
- One Claude call per sweep places new nodes under parents. **Since §826 nothing
  grows the tree on its own**: every would-be node goes through one resolver
  (`category_resolve.py`), becomes a candidate an agent screens, and reaches
  the tree only when the owner adds it (`/admin` categories; §829, §834). No
  new pictures are painted for new nodes.
- The seed (`category_seed.py`) is a floor: broad headings plus, since §202,
  most NFL/NBA/MLB/NHL teams. A team whose name is also weather, nature, a
  place or the news is left to grow (`LEFT_TO_GROW`).
- Each node can carry a tile picture in `thumbnails.db`.

---

## Inconsistencies found while writing this (2026-10-05), and what became of them

- **`Dockerfile.gpu` pinned only 8 of 20 stores** to `/state/data`. **Fixed in
  §208:** it pins all twenty, and `tests/test_data_paths.py` now checks that
  image as well as the Render `Dockerfile`.
- **Account deletion left `scripts.author`** holding the deleted listener's
  id. **Fixed in §208:** `erase_listener` clears it (`anonymise_author`);
  the episodes stay.
- **`CLAUDE.md`'s `mfy-field-variety` weights** - already current in the
  repository (§202 values); the stale copy was the one an agent was given.
- **`DATABASE.md`** said fourteen stores. Fixed: it now defers to this document.
- **`local_news.db` items were never pruned.** **Fixed in §208:** pruned
  once a day past `LOCAL_NEWS_KEEP_DAYS` (30), never inside the evidence
  window, each outlet keeping its newest 200 for the collector's own checks.
