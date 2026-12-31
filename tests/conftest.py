"""Keep the suite hermetic.

The suite must produce the same result on every machine. Three ways a
developer's or a server's environment used to leak in, each of which turned
"the code changed" into "this machine is different":

1. **`.env` and `~/.fam/env`.** config.py reads both, so that `python app.py`
   finds the key however the server is started. Right for the app, wrong for
   the tests: a key there flips the app out of demo mode mid-suite.

2. **An exported `ANTHROPIC_API_KEY`.** Blocking the files was not enough,
   because anyone who has run the server has the variable in their shell. With
   it set, `/api/script` stops being a stub and makes a real Claude call, and
   `test_generation_is_still_paced` failed on a real machine while passing in
   CI, because a real call takes longer than the pacing window it asserts
   against.

3. **Every other FAM setting.** The RunPod gate exports `CHATTERBOX_REFERENCE`
   before it runs the suite - correctly, since the pod's reference lives in the
   bundle rather than in `~/.fam/voices` - and that made
   `test_the_voice_store_survived_because_chatterbox_uses_it` fail, because it
   asserts where the reference resolves *by default*. The environment was
   right and the test was reading it.

The lesson each time was the same, so this stops fixing them one at a time:
**no environment variable that config.py reads may reach the suite.** A test
that wants a setting sets it explicitly - `dataclasses.replace(settings, ...)`
or `monkeypatch.setenv` plus a reload - which also makes what it is testing
visible in the test rather than in the shell that ran it.

`tests/test_hermetic.py` fails if config.py gains a variable this list does not
cover, so the list cannot quietly fall behind.
"""
import os
import pathlib
import re

import pytest

#: Every environment variable `config.py` reads, removed before it is imported.
#: Kept as a literal list rather than derived at runtime so that adding a
#: setting is a deliberate two-line change and not an invisible one.
FAM_ENVIRONMENT = (
    "ANTHROPIC_API_KEY",
    # §903: the tap's continuation of a short episode.
    "CONTINUE_SHORT",
    # Found when the name pattern above learned digits (§237): read by
    # config.py all along, and never cleared.
    "ANTHROPIC_HTTP2",
    # §795: which loops run here; a test runs everything (`all`).
    "FAM_ROLE",
    "CACHE_BACKEND", "CACHE_ENABLED", "CACHE_SEMANTIC_KEY",
    "CACHE_LIFE_SECONDS", "CACHE_TTL_SECONDS", "CACHE_TTL_VOLATILE", "GAME_LIVE_CACHE_SECONDS", "CACHE_MAX_AGE_SECONDS", "CACHE_VECTOR",
    "CACHE_VECTOR_OVERLAP", "CACHE_VECTOR_SCAN", "CACHE_VECTOR_THRESHOLD",
    "AUDIO_CACHE", "AUDIO_CACHE_MAX_MB",
    # §237: how kept audio is packed, and where it lives.
    "AUDIO_CODEC", "AUDIO_OPUS_BITRATE", "AUDIO_OPUS_MODE", "AUDIO_STREAM_OPUS", "AUDIO_STORE", "AUDIO_BUCKET",
    "R2_ACCOUNT_ID", "AUDIO_RECENT_DAYS",
    # §252: replays read straight from the bucket.
    "AUDIO_LINKS", "AUDIO_LINK_SECONDS",
    "CANONICAL_KEY_MODEL",
    "CHATTERBOX_DEVICE", "CHATTERBOX_REFERENCE", "CHATTERBOX_SEEDED",
    "PACE_LEVEL", "PACE_LEVEL_MAX", "PACE_LEVEL_DEADBAND",
    "CHATTERBOX_SEED_SALT", "CHATTERBOX_RETAKE", "CHATTERBOX_SQUEAL_RETAKE", "CHATTERBOX_FAST", "CHATTERBOX_BF16", "CHATTERBOX_COMPILE",
    "CHATTERBOX_EOS_CHECK_EVERY",
    "VOICE_REFERENCE_FINGERPRINT", "DURATION_TOLERANCE",
    "EFFORT", "ENABLE_WEB_SEARCH", "ESPEAK_BIN", "EDITION_WRITER_MODEL",
    "EDITION_WRITER_EFFORT",
    "ESPEAK_VOICE", "SEARCH_DATED_PACKET", "SEARCH_HIGHLIGHTS_PER_SOURCE",
    "SEARCH_NUM_RESULTS", "SEARCH_PACKET_SOURCES", "RESEARCH_BACKEND",
    "RESEARCH_RETRY",
    # §258: the search backends.
    "RESEARCH_SECOND_LOOK", "SEARCH_TIMEOUT_SECONDS", "PARALLEL_MODE",
    "PARALLEL_CHARS_PER_RESULT", "PERPLEXITY_SEARCH_TYPE",
    "PERPLEXITY_TOKENS_PER_PAGE", "SEARCH_PASSAGE_CHARS",
    # Episode intelligence: whether the layer in front of retrieval runs, and
    # how. A developer with EPISODE_INTELLIGENCE=0 set must not run a suite
    # that quietly skips every EI behaviour and still reports green.
    "EPISODE_INTELLIGENCE", "EI_MODEL", "EI_EFFORT", "EI_AHEAD_EFFORT", "EI_MAX_TOKENS",
    "EI_TIMEOUT_SECONDS", "EI_DEFAULT_RECENCY_DAYS", "EI_AHEAD_TIMEOUT_SECONDS", "EI_AHEAD_RETRIES",
    "EDITION_RESULT_FIRST", "PREFETCH_RESULT_BRIEFS",
    "EDITION_BATCH_BRIEFS", "EDITION_BRIEF_WAIT_SECONDS",
    "EI_SPLIT", "EI_EXAMPLES", "EI_OUTLINE", "EI_OUTLINE_GRACE_SECONDS",
    "EI_FRAME_APART", "EI_HEDGE_SECONDS", "EI_PROMPT_CACHE_TTL",
    # §309: the quality grader. A developer with QUALITY_GRADE=all set must
    # not have the suite schedule grades.
    "QUALITY_GRADE", "QUALITY_GRADER_MODEL", "QUALITY_GRADER_EFFORT",
    "QUALITY_GRADE_DAILY", "QUALITY_MIN_EPISODES",
    "QUALITY_KEEP_DAYS", "QUALITY_EVIDENCE_DAYS",
    # §270: the evidence cut in front of the writer.
    "EVIDENCE_DIGEST", "EVIDENCE_DIGEST_MODEL", "EVIDENCE_DIGEST_TIMEOUT_SECONDS",
    "EVIDENCE_DIGEST_AHEAD_TIMEOUT_SECONDS", "EVIDENCE_DIGEST_MAX_TOKENS",
    "EVIDENCE_DIGEST_MIN_CHARS", "WRITER_WARM", "WRITER_MODEL",
    # Live facts. A developer with LIVE_SPORTS_PROVIDER=fake set must not run
    # a suite that quietly has a scoreboard in it - a test asserting FAM says
    # "no live feed" would pass or fail on their shell rather than the code.
    "LIVE_FACTS", "LIVE_SPORTS_PROVIDER", "LIVE_MARKETS_PROVIDER",
    "LIVE_ELECTIONS_PROVIDER", "LIVE_TIMEOUT_SECONDS",
    "LIVE_TOTAL_TIMEOUT_SECONDS", "LIVE_PATIENT_SECONDS",
    "LIVE_CACHE_IN_PROGRESS_SECONDS",
    "LIVE_CACHE_SCHEDULED_SECONDS", "LIVE_CACHE_FINAL_SECONDS",
    "LIVE_FAKE_SPORTS_STATUS",
    # Local news and weather (§194). A developer with WEATHER=1 and a key in
    # their shell must not run a suite that asks the Weather Service anything.
    "LOCAL_NEWS", "LOCAL_NEWS_POLL_MINUTES", "LOCAL_NEWS_WINDOW_DAYS",
    "LOCAL_NEWS_KEEP_DAYS",
    "WEATHER", "WEATHER_SWEEP_HOURS", "WEATHER_LIVE_ALERTS",
    "OPEN_METEO_KEYLESS",
    "OPEN_METEO_API_KEY", "FAM_CONTACT_EMAIL",
    # The grown vocabulary. A developer with CATEGORIES=0 set must not run a
    # suite that quietly skips every tree behaviour and still reports green -
    # and one with a tree on their machine must not have it rank a test's
    # feed, which is what `CATEGORIES_DB` reaching the suite would do.
    "CATEGORIES", "CATEGORIES_PLACE", "CATEGORIES_MODEL", "CATEGORY_SCREEN_MODEL", "CATEGORIES_EFFORT",
    "CATEGORIES_MAX_TOKENS", "CATEGORIES_PLACE_TIMEOUT_SECONDS",
    "CATEGORIES_WINDOW_DAYS",
    "CATEGORIES_GATE", "CATEGORIES_GATE_BATCH",
    # §826: the resolver, growth off, the screening agent and its bar.
    "CATEGORIES_RESOLVER", "CATEGORIES_GROW", "CATEGORIES_SCREEN",
    "CATEGORIES_SCREEN_BATCH", "CANDIDATE_MIN_EPISODES", "CANDIDATE_MIN_PEOPLE",
    "CANDIDATE_WINDOW_DAYS", "CATEGORIES_MAX_DEPTH", "THUMBNAILS_NEW_NODES",
    # Tile pictures (§160). A developer with GEMINI_API_KEY in their shell
    # must not run a suite that could paint a real picture.
    "THUMBNAILS", "GEMINI_API_KEY", "GOOGLE_API_KEY", "THUMBNAILS_IMAGE_MODEL",
    "THUMBNAILS_IMAGE_PRICE", "THUMBNAILS_STYLE_DIR", "THUMBNAILS_MODEL",
    "THUMBNAILS_CLAUDE_INPUT_PER_MTOK", "THUMBNAILS_CLAUDE_OUTPUT_PER_MTOK",
    "THUMBNAILS_ATTEMPTS", "THUMBNAILS_EXPECTED_ATTEMPTS",
    "THUMBNAILS_DAILY_IMAGES", "THUMBNAILS_PER_SWEEP", "THUMBNAILS_BROAD_PICTURES",
    "THUMBNAILS_BROAD_NODES", "THUMBNAILS_BROAD_MIN_SEARCHES",
    "THUMBNAILS_WRITER_BATCH", "THUMBNAILS_TIMEOUT_SECONDS",
    "THUMBNAILS_REVIEW",
    # World trending. Same reasoning: a developer with TRENDING_SOURCE=fake
    # set must not run a suite that quietly has a news feed in it.
    "TRENDING", "TRENDING_SOURCE", "TRENDING_TTL_SECONDS",
    "TRENDING_TIMEOUT_SECONDS", "TRENDING_MAX_ITEMS",
    # myFAM's story pool. Same reasoning again, and one degree worse: a
    # developer with STORIES_SOURCES set would run a suite that reaches four
    # live APIs, so a clean environment here is what keeps the browse-page
    # tests offline as well as deterministic.
    "STORIES", "STORIES_SOURCES", "STORIES_TTL_SECONDS",
    "STORIES_BACKGROUND_SECONDS", "STORIES_NEWS_INTERVAL_SECONDS",
    "STORIES_MARKETS_INTERVAL_SECONDS", "STORIES_SPORTS_INTERVAL_SECONDS",
    "STORIES_DEMAND_SECONDS",
    "STORIES_TIMEOUT_SECONDS", "STORIES_COMPOSE", "STORIES_MODEL",
    "STORIES_EFFORT", "STORIES_MAX_TOKENS", "STORIES_COMPOSE_TIMEOUT_SECONDS",
    "STORIES_MARKET_MOVE_PERCENT", "STORIES_POLYMARKET",
    # Polymarket's prices on game cards (§747).
    "GAME_ODDS", "MATCHUP_STATS", "MATCHUP_STORE", "STOCK_HISTORY_PER_SWEEP", "STOCK_CHARTS_SECONDS",
    "MARKETS_WATCHLIST",
    # The trending bank and GNews (§139). A developer with GNEWS_KEY set must
    # not run a suite that reaches gnews.io and spends their plan.
    "TRENDING_BANK", "TRENDING_BANK_SIZE", "TRENDING_BANK_TIMEZONE",
    "TRENDING_BANK_HOURS", "TRENDING_BANK_WRITE", "STARTUP_WRITE_AHEAD",
    "TRENDING_BANK_RETRY_SECONDS", "TRENDING_BANK_MAX_AGE_HOURS",
    # The DailyFAM edition (§143): a suite must never start writing every
    # mix's episodes because a developer's shell turned it on.
    "DAILY_EDITION", "DAILY_EDITION_TIMEZONE", "DAILY_EDITION_HOURS",
    "MIX_REMINDERS", "VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT",
    "PUSH_BREAKING", "PUSH_BREAKING_FOLLOWED_OUTLETS", "PUSH_BREAKING_EVERYONE_OUTLETS",
    "PUSH_BREAKING_RATIO", "PUSH_FINALS",
    "WATCH", "WATCH_SECONDS", "WATCH_WINDOW_HOURS", "WATCH_EVENT_HOURS",
    "WATCH_MIN_OUTLETS", "WATCH_MAX_SUBJECTS", "WATCH_MAX_JUDGED",
    "WATCH_TIMEOUT_SECONDS", "WATCH_MODEL",
    "WATCH_GNEWS_DAILY", "WATCH_GNEWS_HOURS",
    "WATCH_SEARCH_DAILY", "WATCH_SEARCH_HOURS", "WATCH_LISTINGS",
    "WATCH_MOVE_PERCENT", "WATCH_BIG_MOVE_PERCENT", "PUSH_MOVES",
    "SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "MAIL_FROM",
    "TWILIO_ACCOUNT_SID", "TWILIO_FROM",
    "DAILY_EDITION_MAX_EPISODES",
    "DAILY_EDITION_MAX_DOLLARS", "DAILY_EDITION_RETRY_SECONDS",
    # Dormancy, concurrency, the in-progress window and the rails edition (§359).
    "DAILY_EDITION_ACTIVE_HOURS", "EDITION_CONCURRENCY",
    "EDITION_IN_PROGRESS_SECONDS", "RAILS_EDITION", "RAILS_EDITION_HOURS",
    "RAILS_EDITION_MAX_EPISODES", "RAILS_EDITION_MAX_DOLLARS",
    # §568: the one daily budget for everything written ahead.
    "AHEAD_DAILY_DOLLARS", "AHEAD_DAILYFAM_SHARE",
    "GNEWS_KEY", "GNEWS_LANG", "GNEWS_CATEGORIES", "GNEWS_COUNTRIES",
    "GNEWS_MAX_ARTICLES", "GNEWS_CORROBORATE", "GNEWS_TIMEOUT_SECONDS",
    "GNEWS_REQUEST_GAP_SECONDS", "GNEWS_DAILY_REQUESTS",
    # §847, §848.
    "DEMO_IDLE_HOURS", "GNEWS_TRENDING_RESERVE",
    # /admin/groups (§579).
    "COMMUNITIES_MAX_SEARCHES", "COMMUNITIES_DAILY_SEARCHES",
    "COMMUNITIES_SUBJECTS", "COMMUNITIES_SHORTLIST",
    "OUTREACH_AGENT", "OUTREACH_MODEL", "OUTREACH_TIMEOUT_SECONDS", "OUTREACH_MAX_TOKENS",
    "PRONUNCIATION_AGENT", "PRONUNCIATION_MODEL", "PRONUNCIATION_TIMEOUT_SECONDS",
    "PRONUNCIATION_MAX_TOKENS",
    # /admin/ads (§1006).
    "AD_RUN_MINUTES", "AD_RUN_TOKENS", "AD_MIN_LIKES", "AD_MIN_SHARES", "AD_JUDGE_LIMIT",
    "AD_SHORTLIST_ATTENTION", "AD_SHORTLIST_PROBLEM", "AD_JUDGE_AGENT", "AD_JUDGE_MODEL",
    "AD_JUDGE_TIMEOUT_SECONDS", "AD_JUDGE_MAX_TOKENS",
    # GDELT and the live provider credentials. A developer with any of these
    # set must not run a suite that quietly has a real provider in it - a test
    # asserting FAM says "no live feed" would then pass or fail on their shell.
    "GDELT", "GDELT_MAX_RECORDS", "GDELT_CROSS_CHECK", "GDELT_EXPORT_BASE",
    "GDELT_EXPORT_POLL_SECONDS", "GDELT_EXPORT_TIMEOUT_SECONDS",
    "GDELT_EXPORT_KEEP_HOURS", "GDELT_EXPORT_ROWS_PER_FILE", "GDELT_EXPORT_LOCAL",
    "IMPRESSION_KEEP_DAYS", "DATABASE_MEMORY_MB",
    "PICTURE_CACHE_MB",
    "PICTURE_LINKS",
    "SLOW_STACKS",
    "GDELT_EXPORT_BACKFILL_FILES", "GDELT_EXPORT_FILE_TRIES", "GDELT_EXPORT_MAX_WAITS",
    "GDELT_EXPORT_POLL_OFFSET_SECONDS",
    "GDELT_EXPORT_WAIT_SECONDS", "GDELT_EXPORT_RETRY_SECONDS",
    "GNEWS_PLAN",
    "BOOT_STAGGER_SECONDS",
    # §275: player and team reports.
    "PLAYER_FACTS", "SPORTS_DEPTH", "BALLDONTLIE_API_KEY", "BALLDONTLIE_TIER",
    "BALLDONTLIE_LEAGUES", "BALLDONTLIE_MAX_SEARCHES",
    "BALLDONTLIE_CACHE_SECONDS", "BALLDONTLIE_BASE",
    # §290, §418: market prices.
    "TIINGO_API_KEY", "SPORTSDB_API_KEY", "SPORTSDB_DAILY_LOOKUPS", "TIINGO_HOURLY_REQUESTS", "TIINGO_DAILY_REQUESTS",
    # §819: episode logos.
    "EPISODE_LOGOS", "EPISODE_LOGOS_PAUSE_SECONDS",
    "TIINGO_PLAN",
    "AP_ELECTIONS_KEY", "DDHQ_KEY", "POLYMARKET_BASE",
    # §278: the reference look. Keyless, so a shell with WIKIPEDIA=1 (the
    # default) is not enough to reach Wikimedia: `isolated_wikimedia` below
    # keeps it off for every test that does not turn it on.
    "WIKIPEDIA", "WIKIMEDIA_ENTERPRISE_USERNAME", "WIKIMEDIA_ENTERPRISE_PASSWORD",
    "WIKIMEDIA_MONTHLY_REQUESTS", "WIKIPEDIA_TIMEOUT_SECONDS",
    "WIKIPEDIA_GRACE_SECONDS",
    # §308: the history archive. `isolated_archive` below gives every test
    # its own local file; nothing here may point the suite at Atlas.
    "ARCHIVE", "ARCHIVE_BACKEND", "ARCHIVE_DB_NAME", "ARCHIVE_TIMEOUT_SECONDS",
    "ARCHIVE_RECALL", "ARCHIVE_GRACE_SECONDS", "ARCHIVE_RECALL_LIMIT",
    "ARCHIVE_MIN_SIMILARITY", "ARCHIVE_INTAKE_MAX",
    # Prefetch: whether episodes are written before anybody asks, how much is
    # paid in advance and what the day's ceiling is. A developer with
    # PREFETCH=1 set must not run a suite that spends money where CI does not.
    "PREFETCH", "PREFETCH_LEVEL", "PREFETCH_PER_CYCLE",
    "PREFETCH_DAILY_EPISODES", "PREFETCH_DAILY_BRIEFS", "PREFETCH_DAILY_DOLLARS",
    "PREFETCH_QUIET_SECONDS", "PREFETCH_BRIEF_TTL_SECONDS",
    "PREFETCH_CYCLE_SECONDS",
    # The waitlist (WAITLIST.md). A developer with WAITLIST=1 set must not run
    # a suite in which the app answers every guest 403, and one with a Viral
    # Loops token must not run a suite that registers people with the vendor.
    "WAITLIST", "WAITLIST_UNLOCKS", "WAITLIST_REFERRALS_PER_HOUR",
    "INVITES_PER_HOUR", "APP_STORE_INVITE_URL",
    "VIRAL_LOOPS_API_TOKEN",
    "VIRAL_LOOPS_CAMPAIGN_ID",
    "FAM_ENV_FILE", "HOST", "MAX_OUTPUT_TOKENS", "MAX_WEB_SEARCHES",
    "MAX_WPM", "MIN_WPM", "MODEL", "PORT", "PREROLL_SECONDS",
    "RATE_LIMIT_BURST", "RATE_LIMIT_SECONDS", "READ_LIMIT_PER_WINDOW", "SAMPLE_RATE", "SAY_BIN",
    "SAY_VOICE", "SEARCH_MODE", "STREAMING_PIPELINE", "TARGET_WPM",
    "TTS_ENGINE",
    # The public API: whether tier limits bite, who may call cross-origin, and
    # which client ids a provider token is accepted for. A developer with any
    # of these set must not run a different suite from CI.
    "ENFORCE_QUOTAS", "API_ORIGINS", "GOOGLE_CLIENT_IDS", "APPLE_CLIENT_IDS",
    "APPLE_WEB_SERVICES_ID",
    # Where share links point. A developer's real host must not leak into the
    # suite: a test asserting a link is not yet public would pass or fail
    # depending on whose machine it ran on.
    "PUBLIC_BASE_URL",
    # Where a share recipient goes when they press anything but play. Unset
    # in a test, or a machine with a real one would draw doors the assertions
    # about the empty state do not expect.
    "APP_STORE_URL", "TESTFLIGHT_URL", "WEBSITE_EPISODES", "INSTAGRAM_APP_ID", "SNAPCHAT_CLIENT_ID", "APP_HOME_URL", "APPLE_TEAM_ID", "APPLE_KEY_ID", "MODERATION_EMAIL", "IOS_BUNDLE_ID", "SUPPORT_EMAIL", "IMAGE_CHECK", "IMAGE_CHECK_MODEL",
    "IMAGE_CHECK_MAX_TOKENS", "IMAGE_CHECK_TIMEOUT_SECONDS",
    "TOPIC_TITLE", "TOPIC_TITLE_MODEL", "TOPIC_TITLE_MAX_TOKENS", "TOPIC_TITLE_TIMEOUT_SECONDS",
    "GO_DEEPER_FILL", "GO_DEEPER_FILL_MODEL", "GO_DEEPER_FILL_MAX_TOKENS",
    "GO_DEEPER_FILL_TIMEOUT_SECONDS",
    # Which machine speaks, and how it is reached. A developer with a real
    # RunPod endpoint configured must run the same suite as CI: without these
    # cleared, `VOICE_BACKEND=remote` in their shell would point the engine
    # tests at a rented GPU - billing a test run, and making the result depend
    # on whether a worker happened to be warm.
    "VOICE_BACKEND", "REMOTE_VOICE_TRANSPORT", "REMOTE_VOICE_URL",
    "REMOTE_VOICE_TOKEN", "REMOTE_VOICE_SAMPLE_RATE", "REMOTE_VOICE_TIMEOUT",
    "REMOTE_VOICE_CONNECT_TIMEOUT", "REMOTE_VOICE_CONCURRENCY",
    "REMOTE_VOICE_ID", "REMOTE_VOICE_WAKE_INTERVAL", "REMOTE_VOICE_ACTIVE_WORKERS", "REMOTE_VOICE_FLEX_WORKERS", "REMOTE_VOICE_WORKERS_FROM_RUNPOD", "REMOTE_VOICE_HYBRID", "HYBRID_OVERFLOW_SECONDS", "HYBRID_COLD_START_SECONDS", "POD_WATCHDOG", "POD_WATCHDOG_MINUTES", "POD_WATCHDOG_COOLDOWN_HOURS", "POD_BRIDGE_HOURS", "POD_TEMPLATE_ID", "POD_GPU_TYPES", "POD_NAME_PREFIX", "VOICE_LEAD_SECONDS",
    "VOICE_AHEAD", "VOICE_SHAPE", "WRITE_FOR_EAR", "STORY_FRAME", "BODY_BEATS", "REWRITE_EDITS", "VOICE_SPEAKABLE_TEXT", "VOICE_CHUNKING", "VOICE_SEAMS", "MISTRAL_VOICE", "MISTRAL_DAILY_DOLLARS",
    "MISTRAL_NOTICE", "MISTRAL_LISTENERS", "MISTRAL_VOICES", "MISTRAL_LISTENER_DOLLARS",
    "MISTRAL_AHEAD_DOLLARS", "MISTRAL_CONCURRENCY", "MISTRAL_PRIVATE",
    "SEAM_GAP", "SEAM_SECTION_GAP",
    "VOICE_FINISH", "FINISH_HIGHPASS_HZ", "FINISH_WARMTH_DB", "FINISH_WARMTH_HZ",
    "FINISH_COMPRESS_RATIO", "FINISH_COMPRESS_FROM_DB", "FINISH_LUFS", "FINISH_PEAK_DB", "VOICE_GATE", "VOICE_GATE_RETAKES", "VOICE_SEED", "VOICE_REGISTER", "VOICE_AHEAD_ORIGINS", "VOICE_AHEAD_QUIET_SECONDS", "VOICE_AHEAD_SCAN",
    "RUNPOD_ENDPOINT_ID", "RUNPOD_API_KEY", "RUNPOD_BASE_URL",
    # How the worker is *found* rather than what it is (§112). A developer
    # with VOICE_REGISTRY_TOKEN or RUNPOD_POD set must not run a suite whose
    # ladder reaches their registry or RunPod account - the tests about which
    # rung answers would then be about their machine.
    "VOICE_DISCOVERY", "VOICE_REGISTRY_TOKEN", "VOICE_REGISTRY_TTL",
    "VOICE_VERIFY_TTL", "VOICE_SUPERVISE_SECONDS", "VOICE_PROBE_TIMEOUT",
    "VOICE_RETRY_SECONDS", "VOICE_WORKER_PORT", "VOICE_ALLOW_PLAIN_HTTP",
    "RUNPOD_POD", "RUNPOD_POD_ID",
    "RUNPOD_API_URL", "RUNPOD_REST_URL", "RUNPOD_GRAPHQL_URL",
    # §179: the writer's prompt cache and the editions' batching.
    "PROMPT_CACHE", "PROMPT_CACHE_TTL",
    "EDITION_BATCH", "EDITION_BATCH_WAIT_SECONDS", "EDITION_BATCH_POLL_SECONDS", "PREFETCH_BATCH",
    # §347: the agents. A developer who switched one on, or pointed one at
    # another model, must not run a suite whose agents are on.
    "AGENTS", "CONTEXTUALIZER", "CONTEXTUALIZER_TITLES", "CATEGORIZER", "RETRIEVER",
    "EDITOR_AGENT",
    "SUPERVISOR", "HOUSEKEEPER", "IT_AGENT",
    "OVERLORD_PLANNER_MODEL", "CONTEXTUALIZER_MODEL", "CATEGORIZER_MODEL",
    "CATEGORIZER_JUDGE_MODEL",
    "RETRIEVER_MODEL", "EDITOR_MODEL", "EDITOR_SEARCH_MODEL", "SUPERVISOR_MODEL",
    "SUPERVISOR_SCREEN_MODEL", "HOUSEKEEPER_MODEL", "HOUSEKEEPER_REVIEW_MODEL",
    "IT_MODEL", "IT_SUMMARY_MODEL",
    # §348: where the rule books, the owner's key and the playbook are read
    # from - a developer's own location must not decide what the lock checks.
    "AGENT_RULES_DIR", "AGENT_RULES_PUBLIC_KEY", "EDITOR_PLAYBOOK",
    # §349: each agent's ceilings.
    "CATEGORIZER_TIMEOUT_SECONDS", "CATEGORIZER_MAX_TOKENS", "EDITOR_TIMEOUT_SECONDS",
    "EDITOR_AHEAD_TIMEOUT_SECONDS", "EDITOR_MAX_TOKENS", "SUPERVISOR_TIMEOUT_SECONDS",
    "SUPERVISOR_MAX_TOKENS", "HOUSEKEEPER_TIMEOUT_SECONDS", "HOUSEKEEPER_MAX_TOKENS",
    "SUPERVISOR_FACT_CHECK", "SUPERVISOR_FACTS_TIMEOUT_SECONDS", "SUPERVISOR_FACTS_MAX_TOKENS",
    "SUPERVISOR_ENFORCE", "SUPERVISOR_REPAIR_TIMEOUT_SECONDS", "SUPERVISOR_MAX_REPAIRS",
    "SUPERVISOR_REPAIR_MAX_TOKENS", "CLOSE_RESERVE", "STRUCTURED_FORMAT", "SECTION_GAP",
    "EDITOR_EFFORT", "EDITOR_TRIAL", "EDITOR_TANDEM", "EDITOR_TANDEM_OPENING_WORDS", "EDITOR_TANDEM_WAIT_SECONDS", "LENGTH_MODE", "STRUCTURED_SCRIPTS", "LENGTH_PLANNER_EFFORT", "LENGTH_PLANNER_TAP_EFFORT", "LENGTH_TAP_OPENING_WORDS", "LENGTH_TAP_WAIT_SECONDS", "EDITOR_WORKED_PLANS", "EXAMPLE_MATCHING", "AHEAD_WRITER_EFFORT", "TEACHING_PAIRS", "SUPERVISOR_JUDGE_MODEL", "SUPERVISOR_JUDGE_TIMEOUT_SECONDS",
    "SUPERVISOR_JUDGE_MAX_TOKENS", "SUPERVISOR_REVIEW_PER_RUN", "SUPERVISOR_GROUNDING",
    "SUPERVISOR_GROUNDING_HIGH", "SUPERVISOR_GROUNDING_LOW",
    "SUPERVISOR_SCREEN_TIMEOUT_SECONDS", "SUPERVISOR_SCREEN_MAX_TOKENS",
    "IT_TIMEOUT_SECONDS", "IT_MAX_TOKENS",
    # §483: Keith's usage monitors.
    "IT_BUDGETS", "IT_WARN_SHARE", "IT_URGENT_SHARE",
    # §488: Keith's incidents.
    "IT_WATCH_SECONDS", "IT_INCIDENT_ERRORS", "IT_ALERT_EMAIL", "IT_FIXES",
    # §492: cost per episode against the plan.
    "IT_COST_PLAN_AGENTS_CENTS", "IT_COST_PLAN_CLAUDE_CENTS", "IT_COST_DAYS",
    "IT_COST_WELL_ABOVE", "IT_COST_WELL_BELOW", "IT_COST_RISE",
    # §484: Atlas's monitor.
    "ATLAS_PROJECT_ID", "ATLAS_CLUSTER", "ATLAS_API_URL",
    # §485: R2's monitor.
    "CLOUDFLARE_GRAPHQL_URL",
    # §486: Render's monitor.
    "RENDER_API_URL", "RENDER_SERVICE_ID", "RENDER_POSTGRES_NAME",
    "RENDER_BANDWIDTH_INCLUDED_GB",
    # §397: whose material Consuela may store.
    "HOUSEKEEPER_APPROVED_PROVIDERS",
    # §399: her consolidation's dry run and batch sizes.
    "HOUSEKEEPER_DRY_RUN", "HOUSEKEEPER_BATCH_ARTICLES", "HOUSEKEEPER_BATCHES_PER_RUN",
    # §401: her dedupe.
    "HOUSEKEEPER_DEDUPE_DRY_RUN", "HOUSEKEEPER_SUPERSEDED_DAYS", "HOUSEKEEPER_DEDUPE_PAIRS",
    # §402: her full comb.
    "HOUSEKEEPER_COMB_DAYS",
    # §381: Nando's answer key.
    "CATEGORIZER_JUDGE_TIMEOUT_SECONDS", "CATEGORIZER_JUDGE_MAX_TOKENS",
    "NANDO_JUDGE_PER_RUN",
    "NANDO_JUDGE_BATCH",
    "NANDO_JUDGE_DISAGREEMENTS_ONLY",
    "NANDO_CALIBRATION_EPISODES",
    "CATEGORIZER_CALIBRATION_MODEL",
    "NANDO_JUDGE_COLLECT_SECONDS",
    # §350: Netenyahu's loop.
    "OVERLORD_TICK_SECONDS", "OVERLORD_MAX_TASKS_PER_TICK",
)

#: Where each database lives is per-machine state too. These reach config.py
#: and the stores through `paths.data_path` rather than a bare
#: `os.environ.get`, so the guard test's source scan cannot see them - they are
#: listed by hand for the same reason the voice directories are. A leaked one
#: would point the suite at a developer's real cache or account store.
DATA_ENVIRONMENT = (
    "ACCOUNTS_DB", "ATTACHMENTS_PATH", "CACHE_PATH", "MESSAGES_DB", "MIXES_DB",
    "MYFAM_DB", "PREFS_DB", "QUOTAS_DB", "SAVED_DB", "SHARES_DB", "SOCIAL_DB",
    "VOICE_REGISTRY_DB", "TRENDING_BANK_DB", "FEEDBACK_DB", "PROVIDER_USAGE_DB",
    "LOCAL_NEWS_DB", "GDELT_EXPORT_DB", "CONSENT_DB", "MODERATION_DB",
    "LIVE_ROUTING_DB", "STORY_POOL_DB", "PIPELINE_ERRORS_DB", "WIKIMEDIA_DB",
    "EPISODE_QUALITY_DB", "AGENTS_DB", "SURVEYS_DB", "BILLING_DB",
)

#: Tier limits. Read by `entitlements.py` rather than `config.py`, so the
#: staleness guard's source scan cannot see them - named there in
#: `LIMIT_ENVIRONMENT` and imported here, so the two cannot drift. A developer
#: who has widened a cap to try something must not silently widen the suite's.
def _limit_environment() -> tuple:
    import sys as _sys
    _sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
    import entitlements

    return entitlements.LIMIT_ENVIRONMENT


LIMIT_ENVIRONMENT = _limit_environment()

#: The embedding backend, which decides whether near matching is lexical or
#: semantic - and therefore what half the cache tests are actually measuring.
EMBED_ENVIRONMENT = ("FAM_EMBED_BACKEND", "FAM_EMBED_MODEL",
                     # The ranker's two §131 switches. Cleared so a developer
                     # who turned either off runs the suite CI runs.
                     "SEMANTIC_TASTE", "LEARNED_RANK")

#: **A model installed on this machine must not rank the suite's feeds.**
#: `embeddings.model_dir()` defaults to `~/.fam/embed`, and with a model
#: there every Made for you in the suite would gain a semantic term CI does
#: not have - the same "this machine is different" this file exists against,
#: arriving through a file rather than a variable. So the suite points the
#: model directory somewhere that cannot exist. A test that wants semantics
#: installs a deterministic encoder (`taste_vectors.set_encoder`) instead.
NO_EMBED_MODEL = str(pathlib.Path(__file__).resolve().parent / "no-embed-model-here")

#: Per-machine state that reaches a module other than config.py, so it is not
#: in the list above and the staleness guard does not expect it there.
#: The search keys are read by research.py, and a developer who has one must
#: not run a different suite from CI - a real retrieval in a test would cost
#: money and reach the network.
#: FAM_ENV and ZERO_SPEND are read by spend_guard.py (§172): a developer with
#: either in their shell would run a suite with every key removed and the
#: network guard on - a different suite from CI's.
VOICE_ENVIRONMENT = ("FAM_VOICES_DIR", "VOICES_DIR",
                     "PARALLEL_API_KEY", "PARALLEL_API_KEYS",
                     "PERPLEXITY_API_KEY", "PERPLEXITY_API_KEYS",
                     "FAM_ENV", "ZERO_SPEND",
                     # the worker's weights (§783), read by voice_worker/
                     "VOICE_WEIGHTS", "FAM_BAKED_HF", "FAM_WEIGHTS_FROM")

#: Everything the suite clears, in one name so a new group cannot be added to
#: the list above and forgotten at the two places that use it.
LEAKY_ENVIRONMENT = (
    FAM_ENVIRONMENT + VOICE_ENVIRONMENT + DATA_ENVIRONMENT + EMBED_ENVIRONMENT
    + LIMIT_ENVIRONMENT
    # §656: a developer's Stripe key must never reach the suite.
    + ("STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET", "STRIPE_PRICE_STUDENT",
       "STRIPE_PRICE_SINGLE", "STRIPE_PRICE_FAM")
    # §657: a developer's pinned root or product ids must not reach it either.
    + ("APPLE_ROOT_SHA256", "APPLE_BUNDLE_ID", "APPLE_PRODUCT_STUDENT",
       "APPLE_PRODUCT_SINGLE", "APPLE_PRODUCT_FAM")
)

#: Set, not cleared: it is what stops config.py reading the two env files.
os.environ["FAM_IGNORE_DOTENV"] = "1"

for name in LEAKY_ENVIRONMENT:
    os.environ.pop(name, None)
os.environ["FAM_EMBED_MODEL"] = NO_EMBED_MODEL


@pytest.fixture(autouse=True)
def hermetic_environment():
    """Clear the settings before every test, and again after it.

    Clearing once at import is not enough, because a test can put them back.
    `tests/test_demo_and_limits.py` exercises `config._load_dotenv()`, whose
    whole job is to write into `os.environ` - so it really does set
    ANTHROPIC_API_KEY and MODEL for the rest of the session, and monkeypatch
    cannot undo a write it did not make. Every test after it then ran with a
    key in the environment.

    Clearing on both sides means no test inherits another's leak and none
    leaves one, whichever order they run in. A test that wants a setting sets
    it inside its own body, where it is visible.
    """
    names = LEAKY_ENVIRONMENT
    saved = {name: os.environ[name] for name in names if name in os.environ}
    for name in names:
        os.environ.pop(name, None)
    os.environ["FAM_EMBED_MODEL"] = NO_EMBED_MODEL
    # Set again for every test, as at import: a test that removed it left
    # the rest of its process reading a developer's .env (§797).
    os.environ["FAM_IGNORE_DOTENV"] = "1"
    try:
        yield
    finally:
        for name in names:
            os.environ.pop(name, None)
        os.environ.update(saved)


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "sqlite_file: reads or writes a store's SQLite file directly - a test of the "
        "SQLite backend, skipped when DATABASE_URL puts the stores in Postgres (§243)")
    config.addinivalue_line(
        "markers",
        "continuation: the tap's continuation of a short episode stays on (§903)")
    config.addinivalue_line(
        "markers",
        "before_ear: about the writing with WRITE_FOR_EAR=0, the way back to it (§981)")


def pytest_collection_modifyitems(config, items):
    import db

    if not db.enabled():
        return
    skip = pytest.mark.skip(reason="tests the SQLite file itself; the stores are in "
                                   "Postgres in this run (DATABASE_URL, §243)")
    for item in items:
        if item.get_closest_marker("sqlite_file"):
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def close_database_connections(request, tmp_path):
    """With DATABASE_URL set (CI's Postgres job, §243), after each test:
    close the pool's connections (idle ones now, ones a thread the test left
    running still holds when it gives them back - never under it, §604), and
    drop the schemas of the stores the test made in its own directory
    (`pytest_runtest_protocol` below). Kept, a run left a hundred thousand
    schemas, and everything that walks the catalogue got slower test by test
    (§604). A no-op on SQLite."""
    request.node._fam_store_dir = str(tmp_path)
    yield
    import db

    if db.enabled():
        db.close_all()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):
    """The test's schemas go once pytest has let go of its fixtures' values,
    so only stores nothing can reach any more are dropped (§604): one a
    module reloaded during the test still holds is kept for the tests after."""
    yield
    import db

    directory = getattr(item, "_fam_store_dir", None)
    if directory and db.enabled():
        db.drop_schemas_under(directory)


@pytest.fixture(autouse=True)
def a_test_is_a_request():
    """The test is the person waiting (§604): its own statements are never
    held to the share background work gets (§574), as a request's are not.
    Threads the code under test starts are still background, as they are in
    production."""
    import db

    token = db.for_request()
    yield
    try:
        db.end_request(token)
    except ValueError:
        pass  # the test ran on another context; nothing of ours to undo


@pytest.fixture(autouse=True)
def the_writing_before_ear(request):
    """`@pytest.mark.before_ear`: a test of the words, limits and checks as
    they are with `WRITE_FOR_EAR=0`. On is the default since §981; off must
    stay what it was, so its tests stay too."""
    import ear_rules

    if request.node.get_closest_marker("before_ear") is None:
        yield
        return
    with ear_rules.using(False):
        yield


@pytest.fixture(autouse=True)
def no_tap_continuation(request):
    """The tap's continuation of a short episode (§903) off, except where a
    test asks for it (`@pytest.mark.continuation`): the suite's fake writers
    answer a sentence or two, which a real tap would continue, and the tests
    written before it count one writer call. Production's default is on
    (`CONTINUE_SHORT=1`); `tests/test_cutoff_903.py` holds it."""
    import sys

    import config

    # Every settings object a module holds: one test can replace
    # `config.settings` while `script_generator` keeps the one it imported.
    held = {id(s): s for s in (config.settings,
                               getattr(sys.modules.get("script_generator"),
                                       "settings", None)) if s is not None}
    before = {k: getattr(s, "continue_short", True) for k, s in held.items()}
    if request.node.get_closest_marker("continuation") is None:
        for s in held.values():
            object.__setattr__(s, "continue_short", False)  # frozen dataclass
    try:
        yield
    finally:
        for k, s in held.items():
            object.__setattr__(s, "continue_short", before[k])


def config_environment_names() -> set:
    """Every env var config.py reads, found in its source.

    Used by the guard test. Reading the source rather than importing keeps this
    honest about variables read inside a `default_factory` that has not run.
    """
    source = (pathlib.Path(__file__).resolve().parent.parent
              / "config.py").read_text()
    return set(re.findall(r'(?:os\.environ\.(?:get|pop)|_env_int|_env_float|'
                          r'_env_bool)\(\s*"([A-Z0-9_]+)"', source))


def _store_table():
    """Every store the two fixtures below give each test: the attribute on
    `app`, its class, and its file under the test's own directory."""
    import accounts
    import attachments
    import consent
    import feedback
    import messages
    import metering
    import mixes
    import moderation
    import preferences
    import push
    import saved
    import sharing
    import social
    import topics

    return (
        ("ACCOUNTS", accounts.AccountStore, "auth/accounts.db"),
        ("PREFS", preferences.PreferenceStore, "auth/preferences.db"),
        ("EVENTS", topics.EventStore, "stores/myfam.db"),
        ("MIXES", mixes.MixStore, "stores/mixes.db"),
        ("PUSH", push.PushStore, "stores/mixes.db"),
        ("SOCIAL", social.SocialStore, "stores/social.db"),
        ("ATTACHMENTS", attachments.AttachmentStore, "stores/attachments.db"),
        ("METER", metering.MeterStore, "stores/metering.db"),
        ("MESSAGES", messages.MessageStore, "stores/messages.db"),
        ("SAVED", saved.SavedStore, "stores/saved.db"),
        ("SHARES", sharing.ShareStore, "stores/shares.db"),
        ("FEEDBACK", feedback.FeedbackStore, "stores/feedback.db"),
        ("CONSENT", consent.ConsentStore, "stores/consent.db"),
        ("MODERATION", moderation.ModerationStore, "stores/moderation.db"),
    )


@pytest.fixture(scope="session")
def store_templates(tmp_path_factory):
    """Each store's empty database, made once a run and copied per test.

    Every test opened fourteen brand-new SQLite files and ran each store's
    whole schema into them: about 200 statements and 90 ms before the test
    began, a quarter of an hour over the suite (§797). The schema is the
    same every time, so it is written once here; a test then gets a copy of
    the empty files and its stores find their tables already there. Each
    test still has its own files and its own store objects, exactly as
    before. `None` on Postgres, where a store is a schema, not a file.
    """
    import gc
    import sqlite3

    import db

    if db.url():
        return None
    root = tmp_path_factory.mktemp("store-templates")
    made = [cls(str(root / rel)) for _attr, cls, rel in _store_table()]
    del made
    gc.collect()
    for path in root.rglob("*.db"):
        # Everything into the main file, so the copy is one file per store.
        conn = sqlite3.connect(str(path))
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()
    return root


def _fresh_stores(templates, tmp_path, folder):
    """The stores under `folder` for one test: attribute -> store."""
    import shutil

    if templates is not None:
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
        for path in (templates / folder).glob("*.db"):
            shutil.copyfile(path, tmp_path / folder / path.name)
    return {attr: cls(str(tmp_path / rel))
            for attr, cls, rel in _store_table()
            if rel.startswith(folder + "/")}


@pytest.fixture(autouse=True)
def isolated_accounts(tmp_path, monkeypatch, store_templates):
    """Every test gets its own sessions, credentials and stored preferences.

    Without this the suite would mint session rows into the real accounts.db in
    the project root - the store holding password hashes, which is the last one
    that should collect debris from a test run. Preferences ride along because
    they are keyed on the same listener id and gated on the same account: a
    leaked row here would give the next test somebody else's interests, and a
    ranked feed is exactly the kind of thing that fails quietly when it does.
    """
    import app as appmod

    # In a subdirectory, not tmp_path itself: a test that asserts no store
    # followed the working directory looks for these filenames in the cwd, and
    # this fixture's own file would otherwise look like the very stray it hunts.
    for attr, store in _fresh_stores(store_templates, tmp_path, "auth").items():
        monkeypatch.setattr(appmod, attr, store)
    # The sign-up samples' brief memo (§190) is per process; a test's
    # ranking must not be answered from the one before it.
    monkeypatch.setattr(appmod, "_WELCOME_MEMO", {"at": 0.0, "episodes": []})


@pytest.fixture(autouse=True)
def isolated_trending_bank(tmp_path, monkeypatch):
    """Trending's editions, per test, and nothing held in memory between them.

    The rail reads the bank on every myFAM draw, so an edition left behind by
    one test would be the Trending row of every test after it - the story
    pool's §106 lesson, one module over.
    """
    import dataclasses

    import config
    import trending_bank

    monkeypatch.setenv("TRENDING_BANK_DB",
                       str(tmp_path / "stores" / "trending_bank.db"))
    # **Off for the suite, on in production.** With the bank on, Trending is
    # the GNews edition and nothing else (§139) - so every test written about
    # the row's *ranking* over the live pool (§134-§136) describes the
    # `TRENDING_BANK=0` row, and runs against it here. The production default
    # - bank on, pool never on Trending - is pinned by
    # `tests/test_trending_bank.py`, which turns it on explicitly.
    # The DailyFAM edition (§143) likewise: off, so a TestClient's startup
    # does not begin writing every mix's episodes in the background. Its own
    # tests turn it on.
    # The rails edition (§359) the same way.
    off = dataclasses.replace(config.settings, trending_bank=False,
                              daily_edition=False, rails_edition=False)
    monkeypatch.setattr(config, "settings", off)
    monkeypatch.setattr(trending_bank, "settings", off)
    trending_bank.reset()
    yield
    trending_bank.reset()


@pytest.fixture(autouse=True)
def isolated_story_pool():
    """The live story pool, empty at the start and end of every test.

    `stories._POOL` is a process global, and `stories.reset()` had only test
    callers, each resetting for itself - so a story one test seeded was a
    tile in the next test's draw on the same worker. PR #509's CI counted 13
    cache reads where the feed-speed test allows 12: a leftover story's
    written category is read one key at a time (§209), and only under some
    test orders (PROBLEMS.md §885). `reset` clears the registered sources
    too (§106); a test that wants a pool or a source still seeds or
    registers its own.
    """
    import stories

    stories.reset()
    yield
    stories.reset()


@pytest.fixture(autouse=True)
def isolated_stores(tmp_path, monkeypatch, store_templates):
    """The other five per-listener stores, for the same reason as the first two.

    Accounts and preferences were isolated when they arrived; events, mixes,
    echoes, attachments and the cost ledger were not, so a full run left five
    real database files in the project root holding a run's worth of debris -
    including a metering ledger accumulating rows for listeners that only ever
    existed inside a test.

    That was untidy rather than dangerous until account deletion arrived, and
    then it stopped being either: a deletion test cannot assert what was
    removed while every previous test's rows are still in the same table.
    """
    import app as appmod

    for attr, store in _fresh_stores(store_templates, tmp_path, "stores").items():
        monkeypatch.setattr(appmod, attr, store)
    # A written story's category, memoised for the ranker (§209), is a read
    # of the script cache a test replaces - one test's must not be the next's.
    appmod._WRITTEN_CATEGORY_MEMO.clear()
    appmod._ANY_LENGTH_MEMO.clear()
    # And today's filed episodes behind the category pages (§229), keyed on
    # the store's id - which a later test's fresh store can reuse.
    appmod._CATEGORY_MEMO.clear()
    appmod._CATEGORY_MEMO["at"] = 0.0


@pytest.fixture(autouse=True)
def isolated_categories(tmp_path, monkeypatch):
    """The grown vocabulary gets its own tree, per test.

    It is a store like the seven above and needs isolating for the same
    reason, with one extra edge that made it worth its own fixture: it is
    reached through a **process-global** (`topics._CATEGORIES`, opened once
    and cached because `match` is on the browse read path), so without this a
    tree minted by one test would still be ranking the next one's feed, and a
    developer who had run `tools/categories_report.py` locally would get
    different results from CI.

    That is the failure this whole file exists to prevent, arriving through a
    module-level cache rather than through the environment.
    """
    import categories as categories_mod
    import topics as topics_mod

    monkeypatch.setenv("CATEGORIES_DB",
                       str(tmp_path / "stores" / "categories.db"))
    import category_examples
    import category_near
    import category_vocabulary

    def forget():
        topics_mod.reset_category_tree()
        categories_mod.reset_sweep()
        category_near.reset()
        # Both are built from the tree and kept for the process, and a stale
        # one keeps answering while its replacement is built in the
        # background - so a test was read from the tree of whichever file
        # ran before it on the same worker (§797).
        category_vocabulary.reset()
        category_examples.reset()

    forget()
    yield
    forget()


@pytest.fixture(autouse=True)
def isolated_provider_usage(tmp_path, monkeypatch):
    """The per-day request counts (§179), per test. Every mocked provider
    call is counted, so without this the suite would write a
    `provider_usage.db` into the project root and one test's counts would be
    the next test's admin page."""
    import provider_usage

    monkeypatch.setenv("PROVIDER_USAGE_DB",
                       str(tmp_path / "stores" / "provider_usage.db"))
    provider_usage.reset()
    # The day's spend written ahead (§568) lives in the same store.
    import ahead_budget

    ahead_budget.reset()
    ahead_budget._ANNOUNCED.clear()
    # The GPU's busy hours (§783) live in the same store too.
    import gpu_busy

    gpu_busy.reset()
    yield
    provider_usage.reset()
    ahead_budget.reset()
    gpu_busy.reset()


@pytest.fixture(autouse=True)
def isolated_live_routing(tmp_path, monkeypatch):
    """The per-episode routing rows (§264), per test: every episode a test
    writes records one, which must not land in the project root."""
    import live_routing

    monkeypatch.setenv("LIVE_ROUTING_DB",
                       str(tmp_path / "stores" / "live_routing.db"))
    live_routing.reset()
    yield
    live_routing.reset()


@pytest.fixture(autouse=True)
def isolated_pipeline_errors(tmp_path, monkeypatch):
    """The pipeline error rows (§269), per test: every failure a test
    provokes records one, which must not land in the project root."""
    import pipeline_errors

    monkeypatch.setenv("PIPELINE_ERRORS_DB",
                       str(tmp_path / "stores" / "pipeline_errors.db"))
    import incidents

    pipeline_errors.reset()
    import agent_checks

    incidents.reset()          # Keith's incidents share its database (§488)
    agent_checks.reset()       # and his rule-book checks' last look (§491)
    import cost_watch

    cost_watch.LEDGER[0] = None    # and the cost watch's ledger (§492)
    import keith_fixes

    keith_fixes.reset()            # and his re-runs, once each (§495)
    yield
    pipeline_errors.reset()
    incidents.reset()
    agent_checks.reset()


@pytest.fixture(autouse=True)
def isolated_agent_tasks(tmp_path, monkeypatch):
    """The agents' task table (§349), per test, never the project root."""
    from agents import tasks as agent_tasks
    from agents import training as agent_training

    monkeypatch.setenv("AGENTS_DB", str(tmp_path / "stores" / "agents.db"))
    from agents import memory as agent_memory

    from agents import nando_model as agent_nando_model

    agent_tasks.reset()
    agent_training.reset()
    agent_memory.reset()
    agent_nando_model.reset()
    yield
    agent_nando_model.reset()
    agent_tasks.reset()
    agent_training.reset()
    agent_memory.reset()


@pytest.fixture(autouse=True)
def isolated_episode_quality(tmp_path, monkeypatch):
    """The quality rows (§309), per test: every episode a test writes to the
    cache is measured, and must not land in the project root."""
    import episode_quality

    monkeypatch.setenv("EPISODE_QUALITY_DB",
                       str(tmp_path / "stores" / "episode_quality.db"))
    episode_quality.reset()
    yield
    episode_quality.reset()


@pytest.fixture(autouse=True)
def isolated_local_news(tmp_path, monkeypatch):
    """The local news store, the resolved places and the weather cache
    (§194), per test - one test's outlets and forecasts must not be the
    next one's, and the suite must never write `local_news.db` into the
    project root."""
    import local_news
    import places
    import weather

    monkeypatch.setenv("LOCAL_NEWS_DB",
                       str(tmp_path / "stores" / "local_news.db"))
    local_news.reset_store()
    places.reset_store()
    weather.clear_cache()
    yield
    local_news.reset_store()
    places.reset_store()
    weather.clear_cache()


@pytest.fixture(autouse=True)
def isolated_live_caches(monkeypatch):
    """The swept quotes (§267) and the scoreboard's catalogues, standings,
    schedules and cards (§277) are process-globals: one test's sweep or
    catalogue must not be the next one's."""
    import balldontlie_scores
    import live_sources

    monkeypatch.setattr(live_sources, "QUOTES", {})
    monkeypatch.setattr(live_sources, "HISTORY", {})
    for name in ("TEAMS", "STANDINGS", "SCHEDULES", "CARDS", "SWEPT_AT",
                 "FAILURES", "WEEK", "WEEK_AT", "BOXES"):
        monkeypatch.setattr(balldontlie_scores, name, {})
    yield


@pytest.fixture(autouse=True)
def isolated_gdelt_export(tmp_path, monkeypatch):
    """GDELT's export copy (§211), per test - one test's articles must not be
    the next one's, and the suite must never write `gdelt_export.db` into the
    project root."""
    import gdelt as gdelt_mod

    monkeypatch.setenv("GDELT_EXPORT_DB",
                       str(tmp_path / "stores" / "gdelt_export.db"))
    gdelt_mod.reset_store()
    gdelt_mod.STATE.__init__()
    # A file's failed syncs and quick looks (10.16 #4) are per test too.
    gdelt_mod._FAILED.clear()
    gdelt_mod._WAITS.clear()
    yield
    gdelt_mod.reset_store()
    gdelt_mod.STATE.__init__()
    gdelt_mod._FAILED.clear()
    gdelt_mod._WAITS.clear()


@pytest.fixture(autouse=True)
def isolated_wikimedia(tmp_path, monkeypatch):
    """The reference look (§278): off for the suite, its store per test, and
    its one sending function refusing - so no test reaches Wikimedia, which
    is keyless and so not kept away by a missing credential. A test that
    wants it sets `wikimedia.ENABLED_OVERRIDE` and stubs `_transport`."""
    import wikimedia

    monkeypatch.setenv("WIKIMEDIA_DB", str(tmp_path / "stores" / "wikimedia.db"))
    monkeypatch.setattr(wikimedia, "ENABLED_OVERRIDE", False)

    def refuse(*_args, **_kwargs):
        raise ConnectionRefusedError("the suite never reaches Wikimedia")

    monkeypatch.setattr(wikimedia, "_transport", refuse)
    wikimedia.reset_store()
    yield
    wikimedia.reset_store()


@pytest.fixture(autouse=True)
def isolated_archive(tmp_path, monkeypatch):
    """The history archive (§308), per test: every cached episode writes to
    it, and the suite must never write `archive.db` into the project root,
    nor reach Atlas (`MONGODB_URI` is cleared with the credentials)."""
    import history_archive

    monkeypatch.setenv("ARCHIVE_DB", str(tmp_path / "stores" / "archive.db"))
    monkeypatch.delenv("MONGODB_URI", raising=False)
    monkeypatch.delenv("MONGODB_READ_URI", raising=False)
    history_archive.reset()
    from agents import retriever

    retriever.reset()
    yield
    history_archive.reset()
    retriever.reset()


@pytest.fixture(autouse=True)
def isolated_story_store(tmp_path, monkeypatch):
    """The saved story pool (§267), per test - every refresh writes it, and
    the suite must never write `story_pool.db` into the project root, nor
    restore one test's pool into the next."""
    import story_store

    monkeypatch.setenv("STORY_POOL_DB",
                       str(tmp_path / "stores" / "story_pool.db"))
    story_store.reset_store()
    yield
    story_store.reset_store()


@pytest.fixture(autouse=True)
def isolated_thumbnails(tmp_path, monkeypatch):
    """Tile pictures (§160) get their own store per test, for the reason the
    tree above does: `thumbnails._STORE` is a process-global, and a picture
    one test painted must not decorate the next test's tiles."""
    import thumbnails as thumbnails_mod

    monkeypatch.setenv("THUMBNAILS_DB",
                       str(tmp_path / "stores" / "thumbnails.db"))
    thumbnails_mod.reset()
    # And what was counted of the pictures served (§751), in memory until
    # it is flushed into the tree's store.
    import picture_fit

    picture_fit.reset()
    yield
    thumbnails_mod.reset()
    picture_fit.reset()


@pytest.fixture(autouse=True)
def isolated_episode_logos(tmp_path, monkeypatch):
    """Team logos (§819) per test: `episode_logos._STORE` is a process-global,
    and a logo one test approved must not be read by the next."""
    import episode_logos

    monkeypatch.setenv("EPISODE_LOGOS_DB", str(tmp_path / "stores" / "episode_logos.db"))
    episode_logos.reset()
    yield
    episode_logos.reset()


@pytest.fixture(autouse=True)
def isolated_ads(tmp_path, monkeypatch):
    """`/admin/ads`' clips and runs (§1006) per test: a process-global store."""
    import ad_store

    monkeypatch.setenv("ADS_DB", str(tmp_path / "stores" / "ads.db"))
    ad_store.reset()
    yield
    ad_store.reset()


@pytest.fixture(autouse=True)
def isolated_communities(tmp_path, monkeypatch):
    """`/admin/groups`' leads (§579) per test: `communities._STORE` is a
    process-global, like the tile pictures above."""
    import communities
    import community_sources

    monkeypatch.setenv("COMMUNITIES_DB", str(tmp_path / "stores" / "communities.db"))
    # Read through `credentials`, not config.py: a developer's Reddit or X
    # key must not let a test reach their APIs (§581).
    for name in ("REDDIT_CLIENT_ID", "REDDIT_CLIENT_SECRET", "X_BEARER_TOKEN"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name + "S", raising=False)
    communities.reset()
    community_sources.reset_token()
    yield
    communities.reset()
    community_sources.reset_token()


@pytest.fixture(autouse=True)
def isolated_quotas(tmp_path, monkeypatch):
    """Every test counts against its own allowance, and by default none bites.

    Two separate decisions, and both are deliberate.

    **Its own store**, for the same reason accounts get one: the suite must not
    write counters into the real quotas.db, and one test's spending must not
    exhaust the next test's allowance - which would make the suite's result
    depend on the order it ran in.

    **Not enforced unless a test asks.** Almost every test here exercises
    something other than the tier system, and several legitimately generate
    more episodes than a free tier allows. A suite where the fifth call in any
    test starts failing for an unrelated reason is a suite that stops testing
    what it says it tests. `tests/test_quotas.py` and `tests/test_public_api.py`
    turn enforcement on explicitly, which also puts what they are testing in
    the test rather than in the environment.
    """
    import app as appmod
    import quotas as quotas_mod

    monkeypatch.setattr(
        appmod, "QUOTAS", quotas_mod.QuotaStore(str(tmp_path / "auth" / "quotas.db")))
    monkeypatch.setattr(quotas_mod, "settings_enforcing", lambda: False)


@pytest.fixture
def kept_only_while_current(monkeypatch):
    """`CACHE_LIFE_SECONDS=0`: the pre-§143 cache, where a row is kept only
    while it is current - so `ttl=-1` writes an entry that is already gone.
    For the tests about expiry itself, which predate the week-long keep."""
    import dataclasses

    import cache as cache_mod
    import pipeline as pipeline_mod

    # Both modules hold their own reference to the settings object, and both
    # read the life: the cache to keep, the pipeline to decide whether to write.
    life_zero = dataclasses.replace(cache_mod.settings, cache_life_seconds=0)
    monkeypatch.setattr(cache_mod, "settings", life_zero)
    monkeypatch.setattr(pipeline_mod, "settings", life_zero)


@pytest.fixture(autouse=True)
def _agent_writes_inline(monkeypatch):
    """The agents' bookkeeping is written off the event loop in a running
    server (§376); tests write it inline, so a ledger row or a hold can be
    read the moment the call returns. The tests of the off-loop path turn
    it back on themselves."""
    from agents import models as agent_models
    from agents import netenyahu as agent_netenyahu

    monkeypatch.setattr(agent_models, "RECORD_OFF_LOOP", False)
    monkeypatch.setattr(agent_netenyahu, "HOLD_OFF_LOOP", False)


@pytest.fixture
def everyone_friends(monkeypatch):
    """For tests about conversations, groups, replies and notifications rather
    than about who may message whom: everybody counts as friends. The rule
    itself - one-to-one messages and new groups only between people who
    follow each other (PROBLEMS.md §520) - has its own tests in
    tests/test_friends_and_messages.py."""
    import app as appmod

    monkeypatch.setattr(appmod, "_mutual", lambda me, other: True)


@pytest.fixture(scope="session", autouse=True)
def _pronouncing_dictionary_loaded():
    """`spoken_text` asks the CMU dictionary whether capitals are a word
    (§567), and answers the old way until it has loaded - in a thread, so
    the voice never waits. Loaded before any test here, so no test's result
    depends on whether a background load happened to finish first."""
    import hard_words

    hard_words.warm()
    yield
