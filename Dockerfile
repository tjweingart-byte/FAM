# Runs FAM anywhere that takes a container: Render, Fly, Railway, Cloud Run.
# Kept deliberately plain - there is no build step, because the interface is a
# static file and the server is one Python process.
FROM python:3.12-slim

# The image runs as root and has no second Python to protect, so pip's
# "Running pip as the 'root' user" warning is noise - and Render highlights it
# on every build, where it hides a warning that matters.
ENV PIP_ROOT_USER_ACTION=ignore
# Two glibc arenas, not eight per core (§334). The server runs ~80 threads
# (the request pool, psycopg's pool, background jobs); each could get an
# arena of its own, and memory freed in one after a large Postgres result
# stays there. Set MALLOC_ARENA_MAX on the service to override.
ENV MALLOC_ARENA_MAX=2

# espeak-ng is a development engine only, reachable through TTS_ENGINE and
# never selected by production - nothing falls back to it. It is installed so
# that a container can be used for local work; an image that is meant to speak
# needs a GPU and requirements-chatterbox.txt, and without those FAM reports
# `interim: true` and plays a placeholder tone rather than a worse voice.
RUN apt-get update \
 && apt-get install -y --no-install-recommends espeak-ng ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# The search backends (Parallel, Perplexity) need no SDK: `research.py`
# speaks to them over `httpx`, which requirements.txt already carries.
# requirements-push.txt: "your mix is ready" by Web Push (push.py). Pure
# Python plus `cryptography`; inert until VAPID keys are set.
# requirements-oauth.txt: PyJWT, which checks a Google or Apple sign-in and
# signs the Apple key's requests (oauth.py, apple_tokens.py). Without it
# both providers report "unavailable" however they are configured - which
# production did until §303, so Sign in with Apple could never have worked
# there. Inert until APPLE_CLIENT_IDS / GOOGLE_CLIENT_IDS are set.
# requirements-archive.txt: pymongo, for the history archive on MongoDB
# Atlas (history_archive.py, §308). Inert until ARCHIVE_BACKEND=atlas and
# MONGODB_URI are set; the archive is the local SQLite file until then.
COPY requirements.txt requirements-embed.txt requirements-push.txt requirements-oauth.txt ./
COPY requirements-archive.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-push.txt \
    -r requirements-oauth.txt -r requirements-archive.txt

# The local sentence embedder that orders "Made for you" by meaning as well as
# by tag (PROBLEMS.md §131). ~110 MB with its runtime, CPU only, no torch.
# `--build-arg FAM_EMBED=0` leaves it out and the ranker runs on tags alone,
# exactly as before it existed.
#
# Before `COPY . .` and from the two files it needs, so an ordinary source
# change does not re-download the runtime and the model on every build.
# In /opt rather than ~/.fam, and named by FAM_EMBED_MODEL, so a platform
# that runs the container as another user or with another HOME still finds
# it.
#
# Memory: ~215 MB resident once loaded, ~313 MB peak for the whole app,
# against the starter plan's 512 MB (PROBLEMS.md §131). `SEMANTIC_TASTE=0` at
# runtime stops it loading without a rebuild.
#
# Nothing here fails the build - an image with no model is a working FAM -
# and nothing here is silent either: the warning is in the build log (only
# when the install failed - see tools/install_embed.sh for why), and
# /api/health reports `ranking.semantic.enabled: false` with the reason.
ENV FAM_EMBED_MODEL=/opt/fam/embed
ARG FAM_EMBED=1
COPY embeddings.py ./
COPY tools/install_embed_model.py tools/install_embed.sh ./tools/
RUN sh tools/install_embed.sh

COPY . .

# Every database lives on a mounted disk where the host provides one, so they
# survive a redeploy. Without a disk they are ephemeral and every deploy is a
# fresh start - which is fine for a preview and not for real listeners.
#
# Every one of them is named here on purpose, and the list has now been
# incomplete twice. The first time it was social and attachments, written to
# the image's WORKDIR instead of the disk, so every redeploy silently
# discarded every listener's name, handle and echo. The second time it was
# messages, saved, shares and quotas - four stores added after this list was
# written - so a deployment lost every conversation, every saved episode and
# every share link on each push while the accounts beside them survived.
#
# The guard that was supposed to catch it did not, and that is the part worth
# remembering: `tests/test_data_paths.py` compared this file against its own
# `STORES` list, which is also maintained by hand, so a store missing from
# both looked consistent. It now derives the list from the modules that call
# `data_path`, which cannot be forgotten because it is not written down twice.
ENV CACHE_PATH=/data/scripts.db \
    MYFAM_DB=/data/myfam.db \
    MIXES_DB=/data/mixes.db \
    SOCIAL_DB=/data/social.db \
    ATTACHMENTS_PATH=/data/attachments.db \
    ACCOUNTS_DB=/data/accounts.db \
    PREFS_DB=/data/preferences.db \
    METERING_DB=/data/metering.db \
    MESSAGES_DB=/data/messages.db \
    SAVED_DB=/data/saved.db \
    SHARES_DB=/data/shares.db \
    FEEDBACK_DB=/data/feedback.db \
    SURVEYS_DB=/data/surveys.db \
    CONSENT_DB=/data/consent.db \
    MODERATION_DB=/data/moderation.db \
    QUOTAS_DB=/data/quotas.db \
    BILLING_DB=/data/billing.db \
    VOICE_REGISTRY_DB=/data/voice_registry.db \
    VOICE_BANK_DB=/data/voice_bank.db \
    CATEGORIES_DB=/data/categories.db \
    TRENDING_BANK_DB=/data/trending_bank.db \
    THUMBNAILS_DB=/data/thumbnails.db \
    EPISODE_LOGOS_DB=/data/episode_logos.db \
    PROVIDER_USAGE_DB=/data/provider_usage.db \
    LIVE_ROUTING_DB=/data/live_routing.db \
    PIPELINE_ERRORS_DB=/data/pipeline_errors.db \
    EPISODE_QUALITY_DB=/data/episode_quality.db \
    AGENTS_DB=/data/agents.db \
    HOUSEKEEPER_DB=/data/housekeeper.db \
    DEMOGRAPHICS_DB=/data/demographics.db \
    COMMUNITIES_DB=/data/communities.db \
    ADS_DB=/data/ads.db \
    LOCAL_NEWS_DB=/data/local_news.db \
    GDELT_EXPORT_DB=/data/gdelt_export.db \
    STORY_POOL_DB=/data/story_pool.db \
    WORKER_DB=/data/worker.db \
    WIKIMEDIA_DB=/data/wikimedia.db \
    ARCHIVE_DB=/data/archive.db \
    PORT=8000
RUN mkdir -p /data

EXPOSE 8000
# One process, always (§336). uvicorn takes its worker count from
# WEB_CONCURRENCY when --workers is not given, and production ran two: every
# background job twice (editions, GDELT, the voice warm-up - paid calls
# included), two embedding models, two sets of in-process state. FAM keeps
# state in its process (POSTGRES.md) and must run as one.
CMD ["sh", "-c", "python -m uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
