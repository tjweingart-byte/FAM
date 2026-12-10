"""Web app: search box in, live audio out.

Endpoints
    GET  /                 the interface
    GET  /api/health       engine and configuration report
    POST /api/script       script only (JSON), for previewing or debugging
    GET  /api/audio        the podcast, streamed as live PCM or WAV

/api/audio is a GET on purpose so it can be used directly as an <audio> src.
"""
from __future__ import annotations

import asyncio
import contextvars
import functools
import gzip
import base64
import binascii
import dataclasses
import hashlib
import hmac
import html
import os
import sys
import json
import logging
import random
import re
import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from urllib.parse import quote, urlparse
from collections import OrderedDict, defaultdict, deque
from typing import Annotated, Optional, Union

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi import Response
from fastapi.responses import (
    HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse)
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from pydantic import AfterValidator, BaseModel, Field, ValidationError, field_validator

from anthropic_client import build_async_client, describe_http_version, http2_enabled
import audio_codec as audio_codec_mod
import db as db_mod
import audio_store as audio_store_mod
import image_store
import cache as cache_mod
from cache import (MemoryScriptCache, SqliteScriptCache, build_cache, cache_key,
                   is_shareable, normalize_query, parse_episode_id, research_words)
import content_filter
import embeddings
import learned_rank
import taste_vectors
from demo_script import DemoGenerator
import credentials
import client_versions
import apple_iap
import billing
import entitlements
import episode_quality
import episode_title
import picture_fit
import pipeline_errors
import spend_guard
import voice_ahead as voice_ahead_mod
import messages as messages_mod
import typing_indicator as typing_mod
import metering
from agents import models as agent_models
from agents import rulebooks as agent_rulebooks
from agents import netenyahu
import oauth
import apple_tokens
import quotas
import feedback as feedback_mod
import surveys as surveys_mod
import consent as consent_mod
import activation as activation_mod
import signup_walkthrough
import image_check
import moderation as moderation_mod
import saved as saved_mod
import sharing
import live_keep
from config import (BROWSE_MINUTES, DEFAULT_MINUTES, DEFAULT_PIPELINE, as_minutes,
                    describe_key, key_source, settings)
import prefetch
import prefetch_sources
from episode_intelligence import report as ei_report
from evidence_digest import report as evidence_digest_report
from writer_warm import report as writer_warm_report
from script_generator import writer_report
import live_captions
import live_sources
from gdelt import report as gdelt_report
import provenance as provenance_mod
import stories as stories_mod
import trending as trending_mod
import trending_bank
import daily_edition
import rails_edition
from live_facts import report as live_facts_report
from research import NoEvidence, ResearchUnavailable, report as research_report
import local_news as local_news_mod
import weather as weather_mod
from pipeline import GenerationStats, NotCached, PodcastPipeline, bucket_for
from script_generator import ReadingNeeded, ScriptGenerator, ScriptNotes, plan_episode, writer_for
import attachments as attachments_mod
import autocorrect as autocorrect_mod
import categories as categories_mod
import topics as topics_mod
import profile_stats
import thumbnails as thumbnails_mod
import category_gate as category_gate_mod
import category_screen as category_screen_mod
import communities
import accounts as accounts_mod
import viral_loops as viral_loops_mod
import waitlist as waitlist_mod
import website_episodes as website_episodes_mod
import picture_cache
import request_times
import worker_role
import slow_stacks as slow_stacks_mod
from paths import PROJECT_ROOT
import mixes as mixes_mod
import topic_title
import mail as mail_mod
import sms as sms_mod
import waitlist_notify
import push as push_mod
import push_stories
import watch as watch_mod
import listener_clock
import preferences as prefs_mod
import social as social_mod
import voice_store
from tts import (
    TTSUnavailable,
    build_engine,
    default_voice,
    engine_for_voice,
    engine_report,
    list_voices,
    production_engines,
    warm_up,
)
import pronunciation
import voice_bank

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("podcast")

# Prepare the shared voice store before anything asks it what it holds. On the
# first run of a new version this adopts voices an older project folder already
# downloaded; every run after, it is a no-op.
VOICE_STORE = voice_store.ensure_ready()

#: An episode length on the wire (§332): any number, held to the nearest half
#: minute by `as_minutes`, so the standard minute and a half is accepted and a
#: whole length is the `int` every key written before it was built from.
Minutes = Annotated[float, AfterValidator(as_minutes)]
if VOICE_STORE["adopted"]:
    log.info(
        "reused %d voice(s) from a previous version of the app: %s",
        len(VOICE_STORE["adopted"]), ", ".join(VOICE_STORE["adopted"]),
    )
log.info("voices: %s", voice_store.describe())

#: Filled in at startup by _verify_credentials. "unchecked" until then.
CREDENTIALS = {"state": "unchecked", "detail": "", "key": "", "source": "", "secrets": {}}


async def _verify_credentials() -> None:
    """Ask Claude whether the key works, before anyone presses play.

    Every credential failure this project has had was discovered by a listener,
    mid-episode, as a 502 - because the app validated its *configuration* (is a
    key set?) and never the credential (does it work?). A key that is missing,
    expired, revoked, truncated on paste, or simply the wrong string all look
    identical until the first request, and by then someone is waiting for audio.

    `models.retrieve` is the cheapest possible question: it bills nothing, and
    it answers both "is this key accepted" and "can this account use this
    model" - which are the two ways this has actually failed.

    A rejection now has two things to try before it is reported, and the order
    matters. **Re-read the provider first**: the commonest reason a key that
    worked yesterday is refused today is that it was rotated, and the new one
    is already sitting in the secrets manager. **Then fail over**, if a pool was
    configured. Only when both are spent is this a rejection - which is what it
    always was, said at the same place, in the same words.
    """
    credentials.prime()
    CREDENTIALS["key"] = describe_key()
    CREDENTIALS["source"] = key_source()
    CREDENTIALS["secrets"] = credentials.report()
    if DEMO_MODE:
        CREDENTIALS.update(state="absent", detail="No API key: the canned sample script is standing in.")
        log.warning("NO API KEY - every episode will be the built-in sample script, "
                    "which does not answer what was asked.")
        _say_where_a_key_could_come_from()
        return
    rotated = False
    while True:
        try:
            client = build_async_client()
            await client.models.retrieve(settings.model)
        except Exception as exc:  # noqa: BLE001 - the report matters, not the type
            detail = friendly_error(exc)
            if not rotated and credentials.refresh("the key in force was rejected"):
                # The provider answered. Start again at the top of the pool: the
                # keys behind the rejected one may have been rotated as well.
                rotated = True
                credentials.reset("ANTHROPIC_API_KEY")
                CREDENTIALS["key"] = describe_key()
                CREDENTIALS["source"] = key_source()
                continue
            if credentials.demote("ANTHROPIC_API_KEY", detail):
                CREDENTIALS["key"] = describe_key()
                continue
            CREDENTIALS.update(state="rejected", detail=detail,
                               secrets=credentials.report())
            log.error("CREDENTIALS REJECTED - nothing will generate. %s", CREDENTIALS["detail"])
            log.error("  key in force: %s", CREDENTIALS["key"])
            log.error("  it came from: %s", CREDENTIALS["source"])
            log.error("  fix it and restart; the interface says the same thing on every tab.")
            return
        break
    CREDENTIALS.update(state="ok", detail=f"{settings.model} is reachable with this key.",
                       key=describe_key(), source=key_source(),
                       secrets=credentials.report())
    log.info("credentials OK - %s reachable (%s from %s)", settings.model,
             CREDENTIALS["key"], CREDENTIALS["source"])


async def _verify_small_models() -> None:
    """Ask the same question of every model a call uses besides `MODEL`.

    `_verify_credentials` checks `settings.model`. Any call configured onto
    another model - by default the brief (`EI_MODEL`, §261) and the photo
    check (`IMAGE_CHECK_MODEL`, §225), both on Haiku 5.5, while the
    composer, placer and thumbnails follow `MODEL` (§249) - is checked here
    once the key is known good, so an account that cannot use it is said
    at boot rather than discovered per call. A
    model that fails is reported in `/api/health` (`credentials.models`)
    and the log; nothing else changes, because every one of those calls
    already falls back on its own.
    """
    if CREDENTIALS.get("state") != "ok":
        return
    refused: set = set()
    small = sorted({settings.ei_model, settings.stories_model,
                    settings.categories_model, settings.thumbnails_model,
                    settings.image_check_model, settings.writer_model,
                    settings.topic_title_model,
                    settings.edition_writer_model or settings.model}
                   - {settings.model, ""})
    report: dict[str, str] = {}
    for model in small:
        try:
            await build_async_client().models.retrieve(model)
            report[model] = "ok"
        except Exception as exc:  # noqa: BLE001 - the report matters, not the type
            import anthropic

            # `friendly_error` names the writer's model on a 404; this is not it.
            report[model] = (f"The model {model!r} is not available to this account."
                             if isinstance(exc, anthropic.NotFoundError)
                             else friendly_error(exc))
            if isinstance(exc, (anthropic.NotFoundError,
                                anthropic.PermissionDeniedError)):
                refused.add(model)
            log.error("MODEL UNAVAILABLE - %s: %s. The calls on it fall back "
                      "on their own; set EI_MODEL / STORIES_MODEL / "
                      "CATEGORIES_MODEL / THUMBNAILS_MODEL / IMAGE_CHECK_MODEL / "
                      "WRITER_MODEL / EDITION_WRITER_MODEL "
                      "to a model this key can use.", model, report[model])
    CREDENTIALS["models"] = report
    # The writers are the calls that would not fall back on their own: an
    # unavailable one writes on MODEL instead (§269, §272).
    import script_generator as _writer

    # Only a model the account cannot have (not found, not permitted) -
    # never a 429, an overload or a timeout at boot, which would otherwise
    # move every edition onto MODEL until the next deploy (review, §269).
    _writer.UNAVAILABLE_MODELS.clear()
    _writer.UNAVAILABLE_MODELS.update(refused)


def _say_where_a_key_could_come_from() -> None:
    """With no key, say the thing that stops this happening on the next machine.

    A fresh pod, a fresh container and a colleague's laptop all arrive here, and
    the answer that has been given four times is "paste it again". It is worth
    one line at the exact moment somebody is about to.
    """
    report = credentials.report()
    if report["state"] == "failed":
        log.error("  %s IS set and could not be read: %s",
                  credentials.PROVIDER_VAR, report["detail"])
        log.error("  That is why there is no key. Fix the provider, not the app.")
        return
    if report["configured"]:
        log.warning("  %s is set (%s) but supplied no ANTHROPIC_API_KEY.",
                    credentials.PROVIDER_VAR, ", ".join(report["provider"]))
        return
    log.warning("  On this machine:   python setup_key.py")
    log.warning("  On every machine:  set %s, e.g.", credentials.PROVIDER_VAR)
    log.warning("    %s='cmd:aws secretsmanager get-secret-value "
                "--secret-id fam --query SecretString --output text'",
                credentials.PROVIDER_VAR)
    log.warning("  See CREDENTIALS.md. A machine that has never run FAM needs "
                "that one line and nothing typed.")


def _announce_research() -> None:
    """Say at startup whether the configured research backend can actually run.

    `perplexity` is the default since §357 and needs a
    second credential. Without it a researched
    episode fails - it does not quietly search another way - and finding that
    out on a listener's first researched question is the shape of failure this
    project has paid for most. So it is said here, once, loudly, and again on
    every /api/health.

    Not fatal. Most questions are not researched, and an app that refuses to
    start because one path is unconfigured is worse than one that starts and
    says which path is unavailable.

    **What it says changed with §109**, and this is the kind of line that goes
    stale silently: it used to say researched episodes would FAIL rather than
    search another way, which was true when the configured backend was the
    only one. They now fall down a ladder - Perplexity, then GDELT - so the consequence is weaker research rather than no episode,
    and saying otherwise would send somebody looking for failures that are not
    happening.
    """
    report = research_report()
    if report.get("backend_replaced"):
        log.warning(
            "RESEARCH_BACKEND=%s is no longer a backend (PROBLEMS.md §135). "
            "Running as %s. Remove the variable, or set it to "
            "parallel, perplexity or gdelt.",
            report["backend_replaced"], report["backend"])
    if not report["unavailable"]:
        log.info("research: %s (%s)", report["backend"], report["backend_detail"])
        return
    log.warning(
        "RESEARCH UNAVAILABLE: RESEARCH_BACKEND=%s but %s.", report["backend"],
        report["backend_detail"])
    log.warning(
        "  Every researched episode will fall down the ladder to %s - weaker "
        "evidence, and a question that needs today's facts and finds none is "
        "refused.",
        " then ".join(report["ladder"][1:]) or "nothing else")
    import research as research_mod

    key = research_mod.KEYS.get(report["backend"], "the backend's key")
    log.warning(
        "  Set %s, or set RESEARCH_BACKEND=gdelt with GDELT=1 to make "
        "the keyless index the configured path.", key)
    log.warning("  Every tab says the same thing; /api/health carries it too.")


async def _warm_stories() -> None:
    """One sweep at startup, so myFAM is full for the first listener.

    Never raises and never blocks boot. `stories.refresh` already swallows
    everything a provider can do wrong; this catches the rest, because an
    exception in a task nobody awaits is a warning in a log and an unexplained
    empty page.
    """
    try:
        # What the last process held, first (§267): its stories keep their
        # clocks and their composed titles, so a redeploy neither makes
        # yesterday's story new again nor pays to compose it twice.
        await asyncio.to_thread(stories_mod.restore)
        await stories_mod.refresh()
    except Exception:  # noqa: BLE001 - a browse page is never worth a failed boot
        log.exception("stories: the warming sweep failed; myFAM will serve its "
                      "evergreen bank until the next refresh")


async def _refresh_stories_forever() -> None:
    """Keep the story pool current with nobody looking (§135).

    The pool used to refresh only when somebody drew myFAM and found it
    stale, so the first listener after a quiet hour saw an hour-old Trending
    row while the sweep they had just triggered ran behind it, and the
    sports allowance the owner asked to be spent on fresh scores sat
    unused overnight. This ticks once a minute and sweeps whenever the pool
    is `STORIES_BACKGROUND_SECONDS` old - every fifteen minutes by default,
    one sweep for every listener, exactly as a page load would have paid.

    Since §191 a tick spends only on what is due: the news and Tiingo's markets every
    two hours, and BALLDONTLIE's sports only when somebody drew myFAM
    recently and a followed game is on (`balldontlie_scores` `Signals.idle`). A tick with nothing due
    asks nobody.

    Never raises: a sweep that fails is logged by `_warm_stories` and the
    next tick tries again.
    """
    period = float(settings.stories_background_seconds)
    while True:
        await asyncio.sleep(min(60.0, period))
        if time.time() - stories_mod.pool().fetched_at >= period:
            await _warm_stories()


async def _grow_categories() -> None:
    """One growth cycle for the ranking vocabulary. Never raises.

    Beside `_warm_stories` and scheduled the same way, because it is the same
    kind of thing: one background pass whose result serves every listener.
    The tree it produces is read on every browse page and written nowhere
    near one - `categories.sweep` is the only thing in that module that can
    cost a model call, and nothing on a request path calls it.

    Sources, in the order they are trusted: the live story pool's own
    subjects, which have already been judged worth composing a tile about on
    evidence from four providers; and everything listeners have typed, which
    needs `categories.MIN_LISTENERS` different people behind it before it
    widens anybody else's vocabulary.
    """
    try:
        since = time.time() - settings.categories_window_days * 86400
        subjects = [s.subject for s in stories_mod.pool().held()]
        if not subjects and not worker_role.serves_listeners():
            # The worker holds no pool (§795): the one the web last saved.
            subjects = await asyncio.to_thread(stories_mod.saved_subjects)
        tree = topics_mod.category_tree()
        # §235: what the writer filed two or more episodes under that the
        # tree could not place. Re-read by the exact reader only - a near
        # placement (`near`) is a stand-in until the tree holds the words.
        # §826: with growth off, every unplaced phrase the writer gave in
        # the candidate window is noted, with how many episodes named it.
        grow = bool(settings.categories_grow)
        evidence: dict = {}
        written = await asyncio.to_thread(
            categories_mod.writer_subjects, tree,
            lambda words: stories_mod.resolve_category(words, near=False),
            0.0 if grow else time.time() - settings.candidate_window_days * 86400,
            categories_mod.WRITER_MIN_EPISODES if grow else 1,
            evidence)
        result = await categories_mod.sweep(
            tree,
            EVENTS.subject_texts(since),
            always=subjects,
            written=written,
            evidence=evidence,
        )
        if result.get("minted") or result.get("pruned") or result.get("candidates"):
            log.info("categories: %s", result)
        # §826: the screening agent's pass over the candidates - code first,
        # then one batched call. It proposes; the owner decides on /admin.
        if not grow:
            screened = await category_screen_mod.run(
                tree, await asyncio.to_thread(_candidate_titles, tree))
            if screened.get("asked") or screened.get("code") or screened.get("failed"):
                log.info("category screen: %s", screened)
        # §779: the gate's pass, before the painter - what it keeps is
        # painted this sweep, what it does not waits for the owner.
        judged = await category_gate_mod.run(
            tree, await asyncio.to_thread(_category_evidence))
        if judged.get("asked") or judged.get("code") or judged.get("failed"):
            log.info("category gate: %s", judged)
        # Pictures for whatever the vocabulary now holds that has none
        # (§160). After the sweep rather than beside it, so a node minted
        # this pass is painted this pass; inside the daily ceiling; and
        # awaited here because this whole function is already a background
        # task no request waits on.
        if settings.thumbnails and thumbnails_mod.configured()[0]:
            painted = await thumbnails_mod.backfill(settings.thumbnails_per_sweep)
            if painted.get("wanted") or painted.get("skipped") or painted.get("errors"):
                log.info("thumbnails: %s", {k: v for k, v in painted.items()
                                            if k != "nodes"})
    except Exception:  # noqa: BLE001 - a vocabulary is never worth a failed boot
        log.exception("categories: the growth sweep failed; ranking continues "
                      "on the vocabulary already in the tree")


async def _grow_categories_forever(every: float = 600.0) -> None:
    """The worker's vocabulary sweep (§795): looks every ten minutes, grows
    when `categories.is_stale` says it is due - the same two hours a
    listener's look used to start it on. Never raises."""
    while True:
        try:
            if categories_mod.is_stale():
                await _grow_categories()
        except Exception:  # noqa: BLE001
            log.exception("categories: the worker's sweep failed")
        await asyncio.sleep(every)


async def _reload_categories_forever(every: float = 600.0) -> None:
    """On the web while the worker grows the tree (§795): re-read it every
    ten minutes, so what the worker added reaches the rails. Never raises."""
    # Only when the worker changed it (§798): a reload restamps the tree,
    # and every cache keyed on that stamp - each listener's subjects, the
    # rails' matches - then rebuilds at once, on the processor listeners use.
    async def tree_fingerprint() -> tuple:
        fingerprint = getattr(topics_mod.category_tree(), "fingerprint", None)
        return await asyncio.to_thread(fingerprint) if fingerprint else ()

    try:
        last = await tree_fingerprint()   # what the boot's own load read
    except Exception:  # noqa: BLE001
        last = ()
    while True:
        await asyncio.sleep(every)
        try:
            reload = getattr(topics_mod.category_tree(), "reload", None)
            now = await tree_fingerprint()
            if reload is not None and (not now or now != last):
                await asyncio.to_thread(reload)
            last = now
        except Exception:  # noqa: BLE001
            log.exception("categories: could not re-read the tree")


def _seed_categories() -> None:
    """Put the starter vocabulary in the tree. Never raises.

    Separated from `_grow_categories` because the two answer different
    questions and only one of them can fail in an interesting way. Growth
    reads the event log and may call a model; this reads a Python dict. What
    they share is the rule that governs this whole layer: a vocabulary may
    add resolution and may never take the page away, so a seed that cannot be
    written leaves the deployment ranking exactly as it did before.

    Logged when it writes something and silent when it does not, because
    after the first boot it never writes anything and a line every restart is
    a line nobody reads.
    """
    try:
        added = categories_mod.apply_seed(topics_mod.category_tree())
        if added:
            log.info("categories: seeded %d starter nodes", added)
    except Exception:  # noqa: BLE001 - a vocabulary is never worth a failed boot
        log.exception("categories: could not apply the starter vocabulary; "
                      "ranking continues on the hand-written tags")


def _announce_storage() -> None:
    """Say at startup whether a redeploy will erase this deployment's listeners.

    `/api/health` has measured this since §107 and nobody reads a health page
    on the way past. The reported symptom - "the accounts and data are wiped
    every time a new Render deployment is made" - is what that measurement
    was built to answer, and it was answering it to an empty room.

    So it is said in the log, at boot, once, and only when it is a problem.
    The condition is deliberately narrow: a store is *ephemeral* (on the same
    filesystem as the code, so the image replaces it) **and** somebody set its
    environment variable to an absolute path. That pair is the whole
    diagnosis. It means this deployment asked for a mounted disk and did not
    get one - which is what a container with `/data` in its `ENV` and no disk
    attached looks like from inside, and is indistinguishable from a working
    deployment in every other way.

    A laptop trips neither half: nothing is configured and the project root is
    the code's own filesystem, which is correct and normal there. That is why
    this is not simply "warn when anything is ephemeral" - a warning every
    developer sees on every run is a warning nobody reads, which is how this
    one got missed in the first place.
    """
    at_risk = [entry for entry in _database_report()
               if entry.get("persistence") == "image" and entry.get("configured")]
    if not at_risk:
        return
    log.error(
        "STORAGE: %d database(s) are inside the container image and a "
        "redeploy will erase them: %s",
        len(at_risk), ", ".join(f"{e['name']} ({e['path']})" for e in at_risk))
    log.error(
        "  Their environment variables are set, so this deployment expected a "
        "mounted disk and has not got one. On Render: add a disk to the "
        "service with Mount Path /data (render.yaml declares it, but a "
        "service created outside the blueprint has none), then redeploy. "
        "Until then every push starts the listeners over. "
        "`python tools/storage_doctor.py` says the same thing on demand.")


#: Stores whose file on the disk holds rows their Postgres schema does not
#: (§254), measured once at boot - the disk is not written while the stores
#: live in Postgres, so the answer cannot change until the next deploy.
_UNCOPIED: list[str] = []


class UncopiedDatabase(RuntimeError):
    """`DATABASE_URL` points at a Postgres that holds none of the accounts on
    the disk: the copy never ran. Raised at boot so the deploy fails with this
    message instead of serving an app whose every account seems gone."""


def _refuse_an_uncopied_database() -> None:
    """Refuse to start on an empty Postgres beside a full disk (§254).

    On 2026-10-12 production was pointed at its new database before
    `tools/sqlite_to_postgres.py --yes` had copied anything. The server
    found empty schemas, made its tables, and served an app with no
    accounts and an empty waitlist - every file on the disk untouched beside
    it, and new sign-ups landing in the wrong place. Nothing said so.

    The accounts are the test: a deployment's account list is never emptied
    (`wipe-derived`), so accounts on the disk and none of them in Postgres
    can only mean the copy has not happened - by identity, since an
    uncopied server has sessions and new sign-ups in that schema within a
    request (`db.accounts_missing`). Every store in that state is logged and
    listed in `/api/health` -> `database.uncopied`; the accounts stop the
    boot unless `DATABASE_ALLOW_EMPTY=1` says starting empty is intended.
    """
    if not db_mod.enabled():
        return
    stores = [(e["name"], e["path"], e["schema"])
              for e in _database_report() if e.get("schema")]
    found = db_mod.uncopied(stores)
    # The accounts by identity (`db.accounts_missing`): one request to an
    # uncopied server already puts rows in their schema.
    for name, path, schema in stores:
        if name == "accounts" and name not in found and db_mod.accounts_missing(path, schema):
            found.append(name)
    _UNCOPIED[:] = found
    if not _UNCOPIED:
        return
    log.error("DATABASE: these stores have rows on the disk and none in Postgres:"
              " %s - the copy (tools/sqlite_to_postgres.py --yes) has not run for them.",
              ", ".join(_UNCOPIED))
    if "accounts" in _UNCOPIED and not db_mod.allow_empty():
        raise UncopiedDatabase(
            "DATABASE_URL is set, but Postgres holds none of the accounts that are"
            " on the disk, so they were never copied. Nothing has been lost: the"
            " files on the disk are untouched. Either run"
            " `python tools/sqlite_to_postgres.py --from /data --database-url"
            " '<internal URL>' --yes --replace` (--replace empties what this server"
            " already made there) and deploy again, or unset DATABASE_URL to go"
            " back to the disk. To start on an empty database on purpose, set"
            " DATABASE_ALLOW_EMPTY=1. (POSTGRES.md, PROBLEMS.md §254)")


def _announce_voice_control() -> None:
    """Say at startup how the voice will be found, and when it cannot be.

    Read from `voice_control.ladder()`, which is the same list the runtime
    walks and `/api/health` prints - so this line cannot describe an order the
    app does not use. A deployment whose only rung is an address somebody
    pasted is worth knowing about *before* RunPod moves the pod, which is the
    only warning that arrives in time to be useful.
    """
    if settings.voice_backend != "remote":
        return
    import voice_control

    warning = voice_control.startup_warning()
    if warning:
        log.warning("VOICE: %s", warning)
        return
    rungs = [rung for rung in voice_control.ladder() if rung.configured]
    log.info("voice ladder: %s", ", ".join(f"{r.name} ({r.detail})" for r in rungs))
    if [r.name for r in rungs] == ["pinned"]:
        log.warning(
            "  The only rung is REMOTE_VOICE_URL, so a pod that moves takes "
            "the voice with it until somebody edits that variable. Set "
            "VOICE_REGISTRY_TOKEN (and FAM_APP_URL on the pod) or RUNPOD_POD "
            "with RUNPOD_API_KEY - see REMOTE_VOICE.md.")


async def _supervise_voice() -> None:
    """Keep the address of the voice correct while nobody is listening.

    Scheduled, never awaited, and only when there is a remote voice to
    supervise. It is the browse-surface argument applied to infrastructure: the
    resolution that would otherwise happen in front of the first listener after
    a pod moved has already happened by the time they arrive.
    """
    try:
        import voice_control

        await voice_control.supervise_forever()
    except asyncio.CancelledError:  # pragma: no cover - shutdown
        raise
    except Exception:  # noqa: BLE001 - never worth a failed boot
        log.exception("the voice supervisor stopped; the request path will "
                      "still resolve an endpoint on demand")


def _daily_edition_report() -> dict:
    """`daily_edition.report()`, never able to break the health page."""
    try:
        return daily_edition.report()
    except Exception as exc:  # noqa: BLE001
        return {"enabled": bool(settings.daily_edition), "error": str(exc)}


#: The writer the DailyFAM edition and a freshly saved mix use. None in demo
#: mode, where nothing may be written into the shared cache (§51).
_EDITION_WRITER = None


def _write_mix_ahead(mix, before=None) -> None:
    """A mix was saved: write the subjects it gained that today's edition
    has not, in the background (§143). `before` is the mix as it was, so an
    edit that only removes or reorders spends nothing. Never awaited, never
    raises."""
    try:
        daily_edition.schedule_mix(mix, generator=_EDITION_WRITER,
                                   cache=SCRIPT_CACHE, before=before)
    except Exception:  # noqa: BLE001 - a save must not fail on a guess
        log.exception("daily edition: could not schedule a saved mix")


def _rails_edition_report() -> dict:
    """`rails_edition.report()`, never able to break the health page."""
    try:
        return rails_edition.report()
    except Exception as exc:  # noqa: BLE001 - health must always answer
        return {"enabled": bool(settings.rails_edition), "error": str(exc)}


def _written_ahead_report() -> dict:
    """`ahead_budget.report()` without its history, never able to break the
    health page."""
    try:
        import ahead_budget

        return ahead_budget.report(history=False)
    except Exception as exc:  # noqa: BLE001 - health must always answer
        return {"error": str(exc)}


def _write_mix_on_open(mix) -> bool:
    """A dormant mix was opened: write its episodes now, in the background
    (§359). A mix the edition is keeping (played in the last 48 hours) is
    already written and spends nothing. Never awaited, never raises."""
    try:
        if daily_edition.is_active(mix):
            return False
        return daily_edition.schedule_open(mix, generator=_EDITION_WRITER,
                                           cache=SCRIPT_CACHE)
    except Exception:  # noqa: BLE001 - opening a mix must not fail on a guess
        log.exception("daily edition: could not schedule an opened mix")
        return False


def _trending_bank_report() -> dict:
    """`trending_bank.report()`, never able to break the health page."""
    try:
        return trending_bank.report()
    except Exception as exc:  # noqa: BLE001 - health must always answer
        return {"enabled": bool(settings.trending_bank), "error": str(exc)}


def _warm_first_calls() -> None:
    """Load at boot what the first health check and the first myFAM draw
    would load on a listener's time (§548). Never raises: each is loaded
    again, on demand, if this did not."""
    for name, warm in (("agents", agent_models.health),
                       ("thumbnail styles", thumbnails_mod.style_references),
                       ("semantic ranker", taste_vectors.enabled),
                       ("http client", http2_enabled)):
        try:
            warm()
        except Exception:  # noqa: BLE001 - a warm-up is never worth a boot
            log.exception("could not warm the %s at boot", name)


async def _put_house_episodes() -> None:
    """`house_episodes.ensure` on the live cache, with the writer's client
    for the key when the cache keys by meaning (`pipeline.key_for`). Never
    raises: a boot is never held for it."""
    try:
        import house_episodes

        client = None
        try:
            client = getattr(getattr(_make_pipeline(), "generator", None), "client", None)
        except Exception:  # noqa: BLE001 - no voice is no reason to skip it
            client = None
        await house_episodes.ensure(SCRIPT_CACHE, client)
    except Exception:  # noqa: BLE001
        log.exception("could not put FAM's own episodes")


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Whether zero spend's network guard can see this loop's connections
    # (§172) - uvloop goes round it, so staging runs UVICORN_LOOP=asyncio.
    spend_guard.check_loop(asyncio.get_running_loop())
    # Before anything is served or written: a Postgres the copy never
    # reached would show every listener an app with their account gone (§254).
    _refuse_an_uncopied_database()
    # Pay the voice model's load cost now rather than on the first listener.
    await warm_up()
    # The autocorrect word list, likewise (§142) - in a thread and not
    # awaited, so it costs startup nothing and the first word typed nothing.
    asyncio.get_running_loop().run_in_executor(None, autocorrect_mod.warm)
    # The pronouncing dictionary `spoken_text` asks whether capitals are a
    # word (§567): about half a second, never spent before a sentence.
    import hard_words as _hard_words

    asyncio.get_running_loop().run_in_executor(None, _hard_words.warm)
    # FAM's own episodes (12.1.26: "What Is FAM", the website's): put in
    # the cache under their questions' keys, never awaited, never a model.
    if worker_role.runs_here("house_episodes"):
        _BACKGROUND.add(asyncio.create_task(_put_house_episodes()))
    # Before a listener finds out the hard way.
    await _verify_credentials()
    await _verify_small_models()
    _announce_research()
    # Before the first listener signs up into a database that is about to be
    # replaced by the next push.
    _announce_storage()
    # An admin address nobody holds is an admin seat for whoever registers it
    # (§620): said here, where the deploy log is read.
    _warn_unclaimed_admins()
    # Episodes still filed under a node the owner took out (§600): moved to
    # what it became, or unfiled for Nando - in a thread, never awaited.
    asyncio.get_running_loop().run_in_executor(None, _refile_owner_edits)
    # The rule-book lock, read and verified at boot (§348) and again before
    # every agent call. Says in the log which agents it holds and why.
    agent_rulebooks.load()
    # Netenyahu's background loop (§350), only when the agents are on: with
    # `AGENTS=0` no task is ever claimed, so there is nothing to run.
    if settings.agents:
        # The holds and the rule books' disk check read once here, so the
        # first episode decides from copies, never the database (§369).
        await asyncio.to_thread(netenyahu.prime)
        # The round itself where the agents run (§795); everything below
        # only registers what a round reads, so both processes hold it.
        if worker_role.runs_here("agents"):
            _BACKGROUND.add(asyncio.create_task(netenyahu.run_forever()))
        # Nando's answer key (§381), reading the scripts it grades from the
        # script cache. Queued nightly only while CATEGORIZER is on; the
        # loop's first round runs after this, at the next await.
        from agents import training as agent_training

        # `script` reads without counting a hit: grading is not a replay (§391).
        agent_training.register(
            lambda key: getattr(SCRIPT_CACHE, "script", lambda _k: [])(key) or [])
        # Consuela's consolidation (§399): run only while HOUSEKEEPER is on,
        # a dry run until HOUSEKEEPER_DRY_RUN=0.
        from agents import housekeeper as agent_housekeeper

        agent_housekeeper.register(SCRIPT_CACHE)
        # Mclovin's nightly review of his verdicts on real episodes (§440),
        # only while SUPERVISOR is on.
        from agents import supervisor_training as agent_supervisor_training

        agent_supervisor_training.register()
        # Her totals about groups of 100 or more (§415), read from the
        # accounts, the consent, the place and the log, in place.
        import demographic_totals

        demographic_totals.register(ACCOUNTS, CONSENT, PREFS, EVENTS)
        # Keith's nightly check that an episode's tag agrees everywhere
        # (§405): only while IT_AGENT is on; it reports, never repairs.
        import tag_sync

        tag_sync.register(SCRIPT_CACHE)
        # And his usage monitors (§483): each service's own figures, hourly,
        # read only.
        import usage_monitors

        usage_monitors.register()
        # And his incidents (§488): one per cause, from FAM's own records,
        # the listener reports among them. Observe only.
        import incidents

        incidents.register(FEEDBACK)
        # And his checks that each agent keeps to its rule book (§491),
        # reading a sample of what each left in the script cache.
        import agent_checks

        agent_checks.register(SCRIPT_CACHE)
    # Expired scripts are filtered out on read, so something has to delete
    # them or the store grows for the life of the deployment.
    # §763: that purge is `_tidy_stores_forever` now - its first pass
    # runs a minute after boot, off the loop, and then every hour, so an
    # expired row no longer waits for the next deploy and boot no longer
    # waits for a DELETE.
    if worker_role.runs_here("tidy_stores"):
        _BACKGROUND.add(asyncio.create_task(_tidy_stores_forever()))
    # Which surfaces this server can predict for. Installed whatever
    # PREFETCH says, because the *registry* is what /api/health reports and a
    # deploy with no sources installed looks identical to one with prefetch
    # switched off - two different problems with two different fixes.
    # Which live providers this deployment asked for. Installed before
    # prefetch for no reason other than reading order; nothing depends on it.
    # Problems are logged and reported rather than raised: a typo in
    # LIVE_SPORTS_PROVIDER must not stop the server, because every episode is
    # still answerable and the writer is told there is no live feed.
    live_sources.install()
    # The local news collector (§194): polls only the outlets of places
    # somebody has asked about, so on a fresh deployment it does nothing
    # until the first local question. Never awaited.
    if settings.local_news and worker_role.runs_here("local_news"):
        _BACKGROUND.add(asyncio.create_task(local_news_mod.run_forever()))
    # Weather's twice-daily sweep (§194): only places somebody asked about,
    # each at 05:00 and 17:00 in its own time. Nothing until the first ask.
    if settings.weather and worker_role.runs_here("weather"):
        _BACKGROUND.add(asyncio.create_task(weather_mod.run_forever()))
    # The world-trending row's source. Same shape as the others: whatever
    # configuration asked for, with problems reported rather than raised, so a
    # typo empties one row instead of stopping the server.
    trending_mod.install()
    # The live sources behind myFAM's story pool, and one warming sweep before
    # the first listener arrives. Scheduled rather than awaited: a browse page
    # that waited on a news sweep to boot would be a server that fails to start
    # when somebody else's API is slow, and the pool is designed to be read
    # while it is still empty - the rails fall back to the evergreen bank and
    # say why. This just means the first listener usually does not see that.
    stories_mod.install()
    # GDELT's export files (§211): the one job that downloads from GDELT,
    # once every fifteen minutes whatever the traffic. Everything else reads
    # its copy on disk. Started before the warming sweep, which reports the
    # GDELT source idle until the first file has landed.
    if settings.gdelt and worker_role.runs_here("gdelt"):
        import gdelt as gdelt_mod

        _BACKGROUND.add(asyncio.create_task(gdelt_mod.run_forever()))
        # The copy Postgres held before it moved to a file (§763): dropped
        # once, off the loop. Nothing reads it.
        _BACKGROUND.add(asyncio.create_task(asyncio.to_thread(gdelt_mod.drop_database_copy)))
    if worker_role.runs_here("stories"):
        asyncio.create_task(_warm_stories())
    if (settings.stories and settings.stories_background_seconds > 0
            and worker_role.runs_here("stories")):
        _BACKGROUND.add(asyncio.create_task(_refresh_stories_forever()))
    # The starter vocabulary, before the first growth sweep and before the
    # first listener. Awaited rather than scheduled, unlike the two beside it,
    # and the difference is the point: those two call the network and this one
    # is a pass over a dict into SQLite with no model call and no request in
    # it, so scheduling it would buy nothing and would leave a window in which
    # the first browse page ranked on a vocabulary this deployment is
    # supposed to have had before it started. It is idempotent, so every boot
    # after the first adds nothing.
    _seed_categories()
    if worker_role.role() == "worker":
        # No listener asks on a worker, so its own clock does (§795).
        _BACKGROUND.add(asyncio.create_task(_grow_categories_forever()))
    elif worker_role.runs_here("grow_categories"):
        asyncio.create_task(_grow_categories())
    else:
        # The worker grows the tree; this process re-reads it (§795).
        _BACKGROUND.add(asyncio.create_task(_reload_categories_forever()))
    if worker_role.role() == "worker":
        _BACKGROUND.add(asyncio.create_task(
            worker_role.beat_forever(_build_report().get("short", ""))))
    elif worker_role.role() == "web":
        # fam deployed by hand moves fam-worker to the same commit (§844).
        _BACKGROUND.add(asyncio.create_task(
            worker_role.follow_web(_build_report().get("commit", ""))))
    # The ranker's tile vectors, embedded in a background thread before the
    # first listener arrives (§131). A no-op with no model installed, and
    # never awaited: ~10 ms a tile is a second on a cold process, which is a
    # second no browse page may spend.
    semantic = taste_vectors.describe()
    log.info("ranking: semantic taste %s",
             "on (" + str(semantic.get("model")) + ")" if semantic.get("enabled")
             else "off - " + str(semantic.get("reason")))
    taste_vectors.warm(list(topics_mod.TOPIC_BANK) + list(topics_mod.STARTUP_TOPICS))
    prefetch_sources.install(event_store=EVENTS, mix_store=MIXES,
                             social_store=SOCIAL)
    prefetch.prefetcher(
        generator=None if DEMO_MODE else ScriptGenerator(),
        cache=SCRIPT_CACHE,
    )
    # Trending's edition: built at 05:00 and 17:00 Eastern from GNews and
    # nothing else, its ten episodes written into the shared cache before
    # anybody taps (§139). On boot it catches up - a slot with no edition is
    # built at once - so a new deployment does not wait for 5pm. Never
    # awaited; until the first edition lands the row is empty and says so.
    # The same loop writes the eight "Start here" questions at each slot, so
    # their cards name what they are about before anybody taps (9.29 packet).
    if ((settings.trending_bank or settings.startup_write_ahead)
            and worker_role.runs_here("trending_bank")):
        _BACKGROUND.add(asyncio.create_task(trending_bank.run_forever(
            generator=None if DEMO_MODE else ScriptGenerator(),
            cache=SCRIPT_CACHE,
            initial_delay=settings.boot_stagger_seconds)))
    # DailyFAM's edition (§143): every mix's episodes written before anybody
    # taps, at 05:00 Eastern, one per distinct subject, EI on every one. On
    # boot it catches up, so a new deployment writes today's at once. Never
    # awaited; until it lands a tap writes its own episode as it always did.
    global _EDITION_WRITER
    _EDITION_WRITER = None if DEMO_MODE else ScriptGenerator()
    if settings.daily_edition and worker_role.runs_here("daily_edition"):
        _BACKGROUND.add(asyncio.create_task(daily_edition.run_forever(
            MIXES, generator=_EDITION_WRITER, cache=SCRIPT_CACHE,
            initial_delay=2 * settings.boot_stagger_seconds)))
    # The rails edition (§359): every story the pool holds, written whole at
    # 05:00 and 17:00 Eastern, so a rail tap is a cache hit. Started after
    # the story sweep and the mixes' edition, so boot writes a full pool.
    if settings.rails_edition and worker_role.runs_here("rails_edition"):
        _BACKGROUND.add(asyncio.create_task(rails_edition.run_forever(
            generator=_EDITION_WRITER, cache=SCRIPT_CACHE,
            initial_delay=3 * settings.boot_stagger_seconds)))
    # The watcher (§706): news about what somebody follows, found as it
    # emerges. It reads the GDELT copy, asks GNews, Tiingo and the web search
    # (§712) and one small model call, so it runs only where there is a key,
    # and never on staging; with nothing to read or ask a pass says so.
    if (settings.watch and not DEMO_MODE and not spend_guard.enabled()
            and worker_role.runs_here("watch")):
        _BACKGROUND.add(asyncio.create_task(watch_mod.run_forever(
            _watch_subjects, initial_delay=4 * settings.boot_stagger_seconds,
            after=_watch_made)))
    # "Your myFAM is ready" once a day per person, once the edition is
    # written (`push.py`). Started only where it can deliver; a server
    # without keys logs why once and keeps every choice for later.
    push_ready = push_mod.status()
    if push_ready["available"] and worker_role.runs_here("push"):
        # §562: one daily reminder per person, and big stories and followed
        # finals (`push_stories.py`), each written before it is told.
        _BACKGROUND.add(asyncio.create_task(push_mod.run_forever(
            MIXES, PUSH, allowed=_may_be_notified, plays=_push_plays,
            followed=_followed_labels, stories=_push_stories_pass)))
    elif not push_ready["available"]:
        log.info("notifications: off - %s", push_ready["reason"])
    # How the voice is found, and a loop that keeps that answer fresh. Both
    # are no-ops unless VOICE_BACKEND=remote: an in-process card is not
    # somewhere that can move.
    _announce_voice_control()
    if (settings.voice_backend == "remote" and settings.voice_supervise_seconds > 0
            and worker_role.runs_here("voice_supervise")):
        _BACKGROUND.add(asyncio.create_task(_supervise_voice()))
    # The Viral Loops outbox (WAITLIST.md): whatever failed or waited for keys
    # is retried here. A no-op with no token, which is every staging deploy.
    if VIRAL_LOOPS.configured and worker_role.runs_here("drain_viral_loops"):
        _BACKGROUND.add(asyncio.create_task(_drain_viral_loops_forever()))
    # "You're off the waitlist" notices (§587): email and text, retried here.
    if worker_role.runs_here("drain_notices"):
        _BACKGROUND.add(asyncio.create_task(_drain_notices_forever()))
    # Kept audio's week (§237): keep what is saved, shared or vibed, delete
    # the rest, and say whether the bucket really answers - with a write, a
    # read and a delete, never by looking at the settings.
    if hasattr(SCRIPT_CACHE, "sweep_audio") and worker_role.runs_here("sweep_audio"):
        _BACKGROUND.add(asyncio.create_task(_sweep_audio_forever()))
    # Voice ahead (§610): an always-on worker with nobody to voice voices the
    # episodes the editions wrote, so a tap replays kept audio. Never on
    # staging (it spends nothing) nor in demo mode (it keeps nothing); on a
    # pay-per-second endpoint the loop runs and voices nothing, and says so.
    if (settings.voice_ahead and not DEMO_MODE and not spend_guard.enabled()
            and worker_role.runs_here("voice_ahead")):
        _BACKGROUND.add(asyncio.create_task(voice_ahead_mod.run_forever(
            SCRIPT_CACHE, _ahead_voice, _make_pipeline,
            lambda: engine_for_voice(None))))
    # Unheard episodes drawn from an older bank draw again (§333).
    if worker_role.runs_here("redeal_voices"):
        _BACKGROUND.add(asyncio.create_task(asyncio.to_thread(_redeal_voices)))
    # What the first /api/health and the first myFAM would otherwise pay
    # (§548): the agents' modules, the house style's pictures and the
    # ranker's semantic model, loaded in a thread while nobody waits.
    if worker_role.serves_listeners():
        _BACKGROUND.add(asyncio.create_task(asyncio.to_thread(_warm_first_calls)))
    # Explore's filing (§740), so the first Explore after a deploy does not
    # wait for it - and the kept rows' Es judged once, before it.
    if worker_role.serves_listeners():
        _BACKGROUND.add(asyncio.create_task(asyncio.to_thread(_warm_filing)))
    # The server's own size once a minute, and a full report in the log the
    # first time each boot it crosses each watch line (§334).
    _BACKGROUND.add(asyncio.create_task(_watch_memory_forever()))
    if audio_store_mod.get_store() is not None:
        # Not awaited: a bucket that is slow to answer must not hold up boot.
        _BACKGROUND.add(asyncio.create_task(_check_audio_store()))
        # Pictures still inside the databases move to the bucket (§330).
        if worker_role.runs_here("move_images"):
            _BACKGROUND.add(asyncio.create_task(_move_images_to_bucket()))
    elif audio_store_mod.status().get("error"):
        log.error("audio store: %s", audio_store_mod.status()["error"])
    # Team logos (§819): TheSportsDB's badges, re-read weekly in the
    # background and stored for a person to approve. Only with the key, so
    # staging (which scrubs it) and tests start nothing.
    import episode_logos as episode_logos_mod

    if episode_logos_mod.configured()[0] and worker_role.runs_here("episode_logos"):
        _BACKGROUND.add(asyncio.create_task(episode_logos_mod.run_forever()))
    # Every loop started above is watched (§488): one that stops with an
    # error is an incident, where before it was gone in silence.
    import incidents

    for task in list(_BACKGROUND):
        incidents.watch_task(task)
    # The loops Keith's `rerun_job` may start again, once (§490): each takes
    # no arguments and runs for the server's life.
    import gdelt as _gdelt

    incidents.restartable(_gdelt.run_forever, local_news_mod.run_forever,
                          weather_mod.run_forever, _refresh_stories_forever,
                          _drain_viral_loops_forever, _drain_notices_forever,
                          _sweep_audio_forever, _tidy_stores_forever)
    yield
    # Loops that live as long as the process end with it, rather than being
    # destroyed pending when the event loop closes under them.
    import keith_fixes

    for task in list(_BACKGROUND) + list(keith_fixes.RUNNING):
        task.cancel()
    _BACKGROUND.clear()



def off_the_loop(handler):
    """A handler whose whole body is store reads, run on a request thread.

    Every `async def` handler runs on the one thread that serves every
    request, and a store call is a blocking round trip to the database: one
    listener's slow inbox was every listener's wait (§761). Under this the
    body is a plain `def`, run in Starlette's request threadpool - not the
    default executor, which editions, sweeps and the watcher share - and the
    loop carries on serving. The context (who is asking, their clock,
    `db.for_request`) is copied to the thread.

    Only for a body that never awaits and never touches the loop: nothing
    under it may call `asyncio.create_task` or `get_running_loop`
    (`tests/test_off_the_loop_761.py` reads every one). The wrapper stays a
    coroutine function with the handler's own signature, so FastAPI and a
    test that awaits the handler directly see what they saw before.
    """
    @functools.wraps(handler)
    async def on_a_thread(*args, **kwargs):
        return await run_in_threadpool(handler, *args, **kwargs)
    on_a_thread.off_the_loop = True
    return on_a_thread

app = FastAPI(title="Search to Podcast", version="1.0.0", lifespan=lifespan)

# A streamed WAV opens with a 44-byte header, which is not audio.
WAV_HEADER_BYTES = 44

# Hold this much audio before playing anything. Models stream in bursts, so
# starting on the very first sentence means a stall becomes an audible hole a
# second in. With a fast model this costs almost nothing: synthesis runs many
# times faster than speech, so a few seconds of audio arrives in a fraction of
# a second. It is the difference between "starts instantly" and "starts
# instantly and keeps going".
#
# A **quantity**, not a delay: the gate below counts bytes of audio, not
# elapsed time. At TARGET_WPM this is 3.75 words, so an ordinary opening
# sentence satisfies it on the first chunk and it costs nothing at all. It
# only forces a second synthesis when the opening is very short - which is the
# case the Phase 6 first-chunk rule deliberately allows, so the two interact.
#
# Configurable since the preroll sweep, so the value can be measured rather
# than argued about. The default is unchanged, and zero is refused in
# `config.Settings.__post_init__`.
PREROLL_SECONDS = settings.preroll_seconds

#: Generation allowance per listener: [tokens, when they were last topped up].
#: A bucket rather than a gate - see `_rate_limit`.
_gen_tokens: dict[str, list[float]] = {}
#: Recent cheap-read timestamps per client, for the burst-tolerant limiter.
_read_hits: dict[str, deque] = defaultdict(deque)
READ_WINDOW_SECONDS = 10.0
#: Forget a client the limiter has not heard from in this long. These are
#: process-lifetime dictionaries on a server that stays up for weeks, and one
#: entry per client was a slow leak with nothing to stop it.
LIMITER_IDLE_SECONDS = 900.0


def _ms(value: float | None) -> str:
    """A mark as milliseconds, or a dash when it never happened."""
    return "-" if value is None else f"{value * 1000:.0f}ms"


def friendly_error(exc: Exception) -> str:
    """Turn an SDK failure into something the person in the browser can act on."""
    import anthropic

    if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)) or (
        isinstance(exc, TypeError) and "authentication method" in str(exc)
    ):
        return (
            "Claude rejected the credentials. Set ANTHROPIC_API_KEY in .env "
            "(or run `ant auth login`) and restart the server."
        )
    if isinstance(exc, anthropic.NotFoundError):
        return f"The model {settings.model!r} is not available to this account. Try MODEL=claude-sonnet-5."
    if isinstance(exc, anthropic.RateLimitError):
        return "Claude is rate limiting this key. Wait a moment and try again."
    if isinstance(exc, anthropic.APIConnectionError):
        return "Could not reach the Claude API. Check the server's network access."
    if isinstance(exc, NoEvidence):
        # The sentence is composed in `research.NoEvidence` rather than here,
        # so the web app and the iOS client cannot word the same refusal two
        # ways - the rule `entitlements.service_label` already follows.
        return str(exc)
    if isinstance(exc, ResearchUnavailable):
        # This one already carries the remedy - which key is missing, or
        # which value is not a backend.
        # Replacing that with "see the server log" throws away the one
        # sentence that would let the person fix it, which is the whole job
        # of this function. Every other component names what is wrong.
        return f"This question needed research and the backend could not run. {exc}"
    return f"Generation failed: {type(exc).__name__}. See the server log for details."


#: What a listener reads when an episode fails for a reason that is ours, not
#: theirs (the owner's wording, §306). The type name and "see the server log"
#: are for /admin, which still gets `friendly_error`'s sentence.
LISTENER_APOLOGY = ("We're sorry that your episode is not available at this "
                    "time. We are experiencing minor difficulties. Thank you "
                    "for your patience. -The FAM Team")


def listener_error(exc: Exception) -> str:
    """`friendly_error`, minus anything only an operator could act on.

    The sentences that tell a listener something true about their own request
    (no evidence, research down) pass through; a type name and a pointer to a
    log they cannot read become the apology.
    """
    said = friendly_error(exc)
    if said.startswith("Generation failed:"):
        return LISTENER_APOLOGY
    return said

# One cache shared by every request this worker serves - and, with the SQLite
# backend, by every other worker on the machine too.
SCRIPT_CACHE = build_cache()


def _searched_nodes() -> list:
    """The category node of every kept search episode (§778): what the
    thumbnail sweep ranks broad nodes by before painting one a second
    picture."""
    if not hasattr(SCRIPT_CACHE, "node_rows"):
        return []
    return [node for node, _question, origin in SCRIPT_CACHE.node_rows()
            if origin == "search"]


thumbnails_mod.set_search_source(_searched_nodes)


def _candidate_titles(tree, proposal: str = "") -> dict:
    """The writer's titles of the episodes behind each open candidate
    (§826), by the cache keys the audit kept - never a listener's
    question. `proposal` limits it to candidates the screen proposed that
    way (the owner's page needs titles only for its cards, §829)."""
    out: dict = {}
    reader = getattr(SCRIPT_CACHE, "title_for_key", None)
    if reader is None or not hasattr(tree, "candidates"):
        return out
    for c in tree.candidates(open_only=True):
        if proposal and c.get("proposal") != proposal:
            continue
        titles = []
        for key in filter(None, (c.get("keys") or "").split(",")):
            try:
                title = reader(key)
            except Exception:  # noqa: BLE001 - a title is evidence, not a need
                title = ""
            if title and title not in titles:
                titles.append(title)
            if len(titles) >= 3:
                break
        if titles:
            out[c["id"]] = titles
    return out


def _category_evidence() -> dict:
    """What the category gate judges a node on (§779): how many kept
    episodes are filed there and the writer's titles of a few."""
    counts = SCRIPT_CACHE.node_counts() if hasattr(SCRIPT_CACHE, "node_counts") else {}
    try:
        titles = SCRIPT_CACHE.node_titles(written_only=True) \
            if hasattr(SCRIPT_CACHE, "node_titles") else {}
    except TypeError:  # a cache without the argument: no titles, not questions
        titles = {}
    return {"counts": counts, "titles": titles}
ATTACHMENTS = attachments_mod.AttachmentStore()

# With no credentials the app runs on a built-in sample script instead of
# refusing to start. Everything downstream of the model - streaming, pacing,
# duration matching, playback - is exercised for real; only the writer is
# canned. This is what makes the audio approach verifiable before anyone has
# an API key in place.
DEMO_MODE = not settings.anthropic_api_key


def _wake_remote_voice(force: bool = False) -> None:
    """Fire-and-forget: start a remote GPU booting, if one is configured.

    `force` is for an episode about to be written (§497): its wake is never
    throttled by the open's, which may have been lost or already idled away.

    Deliberately not awaited. The wake is worth several seconds when it lands
    and must be worth zero when it does not, so nothing here may raise, block,
    or keep a reference the request has to clean up. A no-op for every backend
    but a serverless one, where there is genuinely something asleep.
    """
    if settings.voice_backend != "remote":
        return
    try:
        import remote_voice

        task = asyncio.create_task(
            remote_voice.RemoteChatterboxEngine.wake(force=force))
        # Held so the loop cannot garbage-collect a running task, and dropped
        # the moment it finishes.
        _WAKES.add(task)
        task.add_done_callback(_WAKES.discard)
    except Exception as exc:  # pragma: no cover - a hint that cannot cost one
        log.debug("could not wake the remote voice: %s", exc)


#: Strong references to in-flight wake tasks. asyncio keeps only weak ones, so
#: without this a wake can be collected mid-flight and silently never sent.
_WAKES: set = set()

#: The same, for loops that live as long as the process - the voice supervisor
#: today. A collected supervisor is a deployment that stops noticing that its
#: GPU moved, which is exactly the failure it exists to catch.
_BACKGROUND: set = set()


def _make_pipeline(voice: Optional[str] = None,
                   author: str = "") -> PodcastPipeline:
    """`author` is the listener whose tap paid for this, from
    `_listener(request)` and never from a parameter. It is stamped on anything
    this pipeline writes to the shared cache so Explore can keep somebody's
    own episodes off their own feed - see `cache.recent`."""
    engine = engine_for_voice(voice)
    if DEMO_MODE:
        # Demo mode swaps the model, not the plumbing. It used to pass
        # cache=None, which quietly made Explore impossible without
        # credentials - and Explore is the one surface that needs no
        # credentials at all, since it only ever replays. Keeping the real
        # cache also means demo mode exercises the real hit/miss path.
        # Reads yes, writes never. The canned script does not answer the
        # question it was asked, so caching it puts a briefing about the audio
        # pipeline behind someone's search - for the whole TTL, and for every
        # other listener, including after a key is finally added.
        return PodcastPipeline(
            generator=DemoGenerator(), engine=engine, cache=SCRIPT_CACHE,
            voice=voice, cache_writes=False, author=author,
        )
    return PodcastPipeline(engine=engine, cache=SCRIPT_CACHE, voice=voice,
                           author=author)


#: How long /api/health keeps a report that only counts things (§548).
HEALTH_REPORT_SECONDS = 15.0
_HEALTH_MEMO: dict = {}


def _health_memo(name: str, ident: tuple, build):
    """`build()`, kept `HEALTH_REPORT_SECONDS` while `ident` is unchanged.

    For the reports that count rows and nothing else - the cache's totals
    scan every script. Never for a check that performs the real action
    ([verify-not-inspect]: the databases' reads, the build) - those run on
    every call, off the event loop."""
    clock = time.monotonic()
    held = _HEALTH_MEMO.get(name)
    if held is not None and held[0] == ident and clock - held[1] < HEALTH_REPORT_SECONDS:
        return held[2]
    value = build()
    _HEALTH_MEMO[name] = (ident, clock, value)
    return value


def _cache_report() -> dict:
    return _health_memo(
        "cache", (id(SCRIPT_CACHE), settings.audio_cache, settings.cache_vector,
                  settings.cache_semantic_key),
        _cache_report_now)


def _cache_report_now() -> dict:
    if SCRIPT_CACHE is None:
        return {"enabled": False}
    report = {"enabled": True, "semantic_key": settings.cache_semantic_key}
    # Near matching is the one cache setting that can serve a *wrong* episode,
    # so the health report says whether it is on and, if it is, what kind of
    # embedding is behind it. "vector matching on" reads like semantics; with
    # no model installed it is lexical, and the difference decides how much to
    # trust a hit. Reporting one without the other would be the §52 mistake in
    # a new place.
    report["near_match"] = settings.cache_vector
    # §132: whether cached episodes replay from kept audio or go back to the
    # voice engine, and how much of the ceiling that audio is using - the
    # disk it lives on is shared with every other database.
    report["audio"] = settings.audio_cache
    stats = None
    if settings.audio_cache:
        try:
            held = stats = SCRIPT_CACHE.stats()
        except Exception:
            held = {}
        report["audio_entries"] = held.get("audio_entries")
        report["audio_mb"] = (round(held["audio_bytes"] / 1048576, 1)
                              if isinstance(held.get("audio_bytes"), int) else None)
        report["audio_ceiling_mb"] = cache_mod.audio_ceiling_mb()
    if settings.cache_vector:
        report["embedding"] = embeddings.describe()
        report["threshold"] = settings.cache_vector_threshold
        report["overlap"] = settings.cache_vector_overlap
    if isinstance(SCRIPT_CACHE, (MemoryScriptCache, SqliteScriptCache)):
        # The one read above, when there was one: it is the same moment.
        report.update(stats if stats is not None else SCRIPT_CACHE.stats())
    return report


def _database_report() -> list[dict]:
    """Where each database actually is, and whether it really opens.

    §52's rule applied to storage: `"status": "ok"` used to be reported while
    four of the five could be pointed anywhere or be unwritable, and no runtime
    surface named a single path. Configuration was being confirmed instead of
    readiness being verified.

    So each entry performs a real read - `SELECT count(*) FROM sqlite_master`,
    which forces the file header and schema to be parsed - and reports the path
    the store is genuinely holding rather than one re-derived here.

    It is deliberately *not* `SELECT 1`: that is a constant expression, answered
    without touching the file, so it returns happily for a path containing
    nothing but rubbish. This check was written that way first and a test caught
    it reporting a corrupt database as readable - the same mistake §52 is about,
    made inside the code meant to prevent it. `writable` is a permission check and is labelled as one; writing on
    every health poll would cost more than it tells anyone.

    **Each entry also says whether a redeploy would erase it** (§107). That
    question was answered by reading the Dockerfile and hoping, and reading the
    Dockerfile was wrong twice: four stores were never pinned to the mounted
    disk at all, so a deployment lost every conversation, saved episode and
    share link on each push while the accounts beside them survived. Nothing
    said so, because from outside a fresh database and a new install look
    identical.

    `persistence` is measured rather than configured, which is the same rule
    the rest of this function keeps. A mounted volume is a different
    filesystem, so `st_dev` answers it: a file on the same device as the
    application code is *inside the container image* and goes when the image
    is replaced. That is a real property of the running machine, not an echo
    of an environment variable - a store pointed at `/data` with no disk
    actually attached reports `image`, which is exactly the case somebody
    needs to be told about and the case a settings check cannot see.
    """
    stores = [
        ("scripts", "CACHE_PATH", getattr(SCRIPT_CACHE, "path", "")),
        ("events", "MYFAM_DB", EVENTS.path),
        ("social", "SOCIAL_DB", SOCIAL.path),
        ("mixes", "MIXES_DB", MIXES.path),
        ("attachments", "ATTACHMENTS_PATH", ATTACHMENTS.path),
        ("accounts", "ACCOUNTS_DB", ACCOUNTS.path),
        ("preferences", "PREFS_DB", PREFS.path),
        ("messages", "MESSAGES_DB", MESSAGES.path),
        ("saved", "SAVED_DB", SAVED.path),
        ("shares", "SHARES_DB", SHARES.path),
        ("quotas", "QUOTAS_DB", QUOTAS.path),
        ("billing", "BILLING_DB", BILLING.path),
        ("metering", "METERING_DB", METER.path),
        ("feedback", "FEEDBACK_DB", FEEDBACK.path),
        ("surveys", "SURVEYS_DB", SURVEY_STORE.path),
        ("consent", "CONSENT_DB", CONSENT.path),
        ("moderation", "MODERATION_DB", MODERATION.path),
        # The grown ranking vocabulary. Reported like the rest rather than
        # lazily like the voice registry below: `category_tree()` opens it on
        # the first feed, every deployment has one, and a tree silently living
        # inside the image is a vocabulary that resets on every push - which
        # from outside looks exactly like one that had never grown.
        ("categories", "CATEGORIES_DB",
         getattr(topics_mod.category_tree(), "path", "")),
    ]
    # Trending's editions (§139). Holds the GNews request ledger as well as
    # the editions, so an image-local copy would reset the daily ceiling on
    # every push as well as the rail. Reported once it exists, like the voice
    # registry below: the first build creates it, and a health page must not
    # be what creates a database on a machine that never built an edition.
    if settings.trending_bank and trending_bank._exists():
        try:
            stores.append(("trending bank", "TRENDING_BANK_DB",
                           trending_bank.store().path))
        except Exception:  # pragma: no cover - a report is never load-bearing
            pass
    # Opened lazily and only where workers register themselves, so it is
    # reported only when it exists: a store listed as missing on every machine
    # that never switched the feature on is a health page teaching people to
    # ignore it.
    try:
        import voice_registry

        held = voice_registry.opened()
        if held is not None:
            stores.append(("voice workers", "VOICE_REGISTRY_DB", held.path))
    except Exception:  # pragma: no cover - a report is never load-bearing
        pass
    # The bank of voices (§147): the recordings and every listener's choice.
    # Opened by the first request that asks which voice to use, and reported
    # from then on, on the same terms as the registry above.
    held_bank = voice_bank.opened()
    if held_bank is not None:
        stores.append(("voice bank", "VOICE_BANK_DB", held_bank.path))
    # The agents' task table (§349). Reported once the first task creates
    # it, like the trending bank: a health page must not create it.
    try:
        from agents import tasks as agent_tasks

        if agent_tasks.exists():
            stores.append(("agent tasks", "AGENTS_DB", agent_tasks.store().path))
    except Exception:  # pragma: no cover - a report is never load-bearing
        pass
    # The totals about groups of listeners (§415), once first computed.
    try:
        import demographic_totals

        if demographic_totals.exists():
            stores.append(("totals about groups", "DEMOGRAPHICS_DB",
                           demographic_totals.store().path))
    except Exception:  # pragma: no cover - a report is never load-bearing
        pass
    # Consuela's report (§399), once her first run creates it.
    try:
        from agents import housekeeper as agent_housekeeper

        if agent_housekeeper.exists():
            stores.append(("consolidation report", "HOUSEKEEPER_DB",
                           agent_housekeeper.store().path))
    except Exception:  # pragma: no cover - a report is never load-bearing
        pass
    # Tile pictures (§160). Reported once the first picture has been painted,
    # like the trending bank: a health page must not be what creates the
    # database on a machine that never made one.
    if thumbnails_mod._exists():
        try:
            stores.append(("thumbnails", "THUMBNAILS_DB",
                           thumbnails_mod.store().path))
        except Exception:  # pragma: no cover - a report is never load-bearing
            pass
    # Team logos (§819): created by the first refresh, reported once it exists.
    import episode_logos as episode_logos_mod

    if episode_logos_mod._exists():
        try:
            stores.append(("episode_logos", "EPISODE_LOGOS_DB", episode_logos_mod.store().path))
        except Exception:  # pragma: no cover - a report is never load-bearing
            pass
    # Communities to reach (§579): created by the first search on /admin/groups.
    if communities._exists():
        try:
            stores.append(("communities", "COMMUNITIES_DB", communities.store().path))
        except Exception:  # pragma: no cover - a report is never load-bearing
            pass
    # Requests per outside service per day (§179). Created by the first
    # request that goes out, and reported once it exists, like the bank above.
    try:
        import provider_usage

        if provider_usage.exists():
            stores.append(("provider usage", "PROVIDER_USAGE_DB",
                           provider_usage.store().path))
    except Exception:  # pragma: no cover - a report is never load-bearing
        pass
    # Live routing per written episode (§264). Created by the first episode
    # written, and reported once it exists, like the provider counts above.
    try:
        import live_routing

        if live_routing.exists():
            stores.append(("live routing", "LIVE_ROUTING_DB",
                           live_routing.store().path))
    except Exception:  # pragma: no cover - a report is never load-bearing
        pass
    # Episode quality (§309). Created by the first written episode, and
    # reported once it exists, like the routing rows above.
    try:
        if episode_quality.exists():
            stores.append(("episode quality", "EPISODE_QUALITY_DB",
                           episode_quality.store().path))
    except Exception:  # pragma: no cover - a report is never load-bearing
        pass
    # Local news outlets, their stories and resolved places (§194). Created
    # by the collector's first sweep, and reported once it exists, like the
    # provider counts above.
    try:
        if local_news_mod.exists():
            stores.append(("local news", "LOCAL_NEWS_DB",
                           local_news_mod.store().path))
    except Exception:  # pragma: no cover - a report is never load-bearing
        pass
    # GDELT's export copy (§211). Created by the first download, and reported
    # once it exists, like the stores above.
    try:
        import gdelt as gdelt_mod

        # Not when it is a file beside a Postgres deployment (§763): it is
        # nobody's data, a restart downloads it again, and listing it here
        # would report a file as a schema. `gdelt` in health describes it.
        if gdelt_mod.exists() and not gdelt_mod.local():
            stores.append(("GDELT export copy", "GDELT_EXPORT_DB",
                           gdelt_mod.store().path))
    except Exception:  # pragma: no cover - a report is never load-bearing
        pass
    # The saved story pool (§267). Created by the first refresh, and reported
    # once it exists, like the stores above.
    try:
        import story_store

        if story_store.exists():
            stores.append(("story pool", "STORY_POOL_DB",
                           story_store.store().path))
    except Exception:  # pragma: no cover - a report is never load-bearing
        pass
    # The reference look's answers and Enterprise's monthly count (§278).
    # Created by the first look, and reported once it exists.
    try:
        import wikimedia

        if wikimedia.exists():
            stores.append(("reference look", "WIKIMEDIA_DB",
                           wikimedia.store().path))
    except Exception:  # pragma: no cover - a report is never load-bearing
        pass
    # The history archive's local file (§308), when the archive is kept
    # here rather than on Atlas. Created by the first written episode.
    try:
        import history_archive
        from paths import data_path

        if history_archive.exists():
            stores.append(("history archive", "ARCHIVE_DB",
                           data_path("ARCHIVE_DB", "archive.db")))
    except Exception:  # pragma: no cover - a report is never load-bearing
        pass
    try:
        code_device = os.stat(PROJECT_ROOT).st_dev
    except OSError:
        code_device = None
    report = []
    for name, env_var, path in stores:
        entry = {
            "name": name,
            "env_var": env_var,
            "path": path or "(in memory)",
            # Whether this machine was told where to put it, or worked it out.
            "configured": bool(os.environ.get(env_var, "").strip()),
        }
        if path and db_mod.enabled():
            # §243: the store is a schema in Postgres, which a redeploy does
            # not touch; the path only names the schema. Readable and
            # writable are what a real query just said (`db.probe`, at most
            # once every ten seconds), never assumed from the configuration.
            answer = db_mod.probe()
            entry["readable"] = bool(answer.get("reachable"))
            entry["writable"] = bool(answer.get("reachable") and answer.get("can_create"))
            if not answer.get("reachable"):
                entry["error"] = answer.get("error", "the database did not answer")
            entry["persistence"] = "database"
            entry["schema"] = db_mod.schema_for(path)
            report.append(entry)
            continue
        if not path:
            entry["readable"] = True  # the memory backend has no file to open
            entry["writable"] = True
            # Nothing on disk at all. Not "ephemeral because the disk is
            # missing" - there is no file to lose - so it is named for what it
            # is rather than folded into either answer.
            entry["persistence"] = "memory"
            report.append(entry)
            continue
        try:
            sqlite3.connect(path, timeout=2.0).execute(
                "SELECT count(*) FROM sqlite_master"
            ).fetchone()
            entry["readable"] = True
        except Exception as exc:
            entry["readable"] = False
            entry["error"] = f"{type(exc).__name__}: {exc}"
        target = path if os.path.exists(path) else os.path.dirname(path) or "."
        entry["writable"] = os.access(target, os.W_OK)
        entry["bytes"] = os.path.getsize(path) if os.path.exists(path) else 0
        entry["persistence"] = _persistence_of(target, code_device)
        report.append(entry)
    return report


#: Dead space worth handing back before anything else is decided, and how
#: much of the plan's memory stored data may fill before it is said (§764).
FIT_DEAD_SHARE = 0.2
FIT_FULL_SHARE = 0.8


def _database_fit(total_bytes: int, tables: list) -> dict:
    """Whether the stored data fits the database plan's memory (§764), and
    what to do first when it does not - so a plan is moved up on live data,
    never on deleted rows still on the disk. `DATABASE_MEMORY_MB` is the
    plan; `dead_mb` counts the tables health names."""
    memory = max(1, int(settings.database_memory_mb))
    stored = total_bytes / 1048576
    dead = sum(t.get("mb", 0) * t.get("dead_pct", 0) / 100.0 for t in tables)
    live = max(0.0, stored - dead)
    if stored and dead >= FIT_DEAD_SHARE * stored:
        advice = "compact: run tools/db_compact.py before changing the plan"
    elif live >= FIT_FULL_SHARE * memory:
        advice = ("the live data is near the plan's memory: shorten what is "
                  "kept (database.tables says where), then move up a plan")
    else:
        advice = "fits"
    return {"memory_mb": memory, "stored_mb": round(stored, 1),
            "dead_mb": round(dead, 1), "live_mb": round(live, 1),
            "live_pct_of_memory": round(100.0 * live / memory, 1),
            "advice": advice}


def _database_summary(databases: list) -> dict:
    """`db.report()` plus the size of what the stores hold (§252).

    SQLite: each file's bytes, as `_database_report` lists them, counted once
    per file (several stores share one). Postgres: the database's own count,
    the whole of it and each store's schema, written onto that store's entry.
    `largest` names the three biggest, which is where growth will come from.
    """
    report = db_mod.report()
    by_store: dict[str, int] = {}
    if report.get("backend") == "postgres":
        measured = db_mod.sizes()
        if "error" in measured:
            report["size_error"] = measured["error"]
            return report
        schemas = measured.get("schemas", {})
        for entry in databases:
            if entry.get("schema"):
                entry["bytes"] = schemas.get(entry["schema"], 0)
                by_store[entry["name"]] = entry["bytes"]
        total = measured.get("total_bytes", 0)
        # §763: the biggest tables by name, with their dead rows - a store's
        # total says where to look, a table says what to prune or compact.
        report["tables"] = measured.get("tables", [])
        report["fit"] = _database_fit(total, report["tables"])
        # §254: stores whose rows are on the disk and not here, from boot.
        report["uncopied"] = list(_UNCOPIED)
    else:
        seen: dict[str, int] = {}
        for entry in databases:
            path = entry.get("path", "")
            if isinstance(entry.get("bytes"), int):
                seen[path] = entry["bytes"]
                by_store[entry["name"]] = entry["bytes"]
        total = sum(seen.values())
    report["size_mb"] = round(total / 1048576, 1)
    report["tidy"] = dict(_TIDY)
    report["largest"] = [
        {"name": name, "mb": round(size / 1048576, 1)}
        for name, size in sorted(by_store.items(), key=lambda kv: -kv[1])[:3]]
    return report


def _persistence_of(target: str, code_device) -> str:
    """"disk", "image" or "unknown" for one database's location.

    Three answers rather than a boolean, because "we could not tell" is a real
    state and reporting it as either of the others is the kind of confident
    wrong answer this project keeps paying for. `unknown` is what a machine
    with no readable device number gives, and it is never read as safe.

    A laptop reports `image` for the project root and that is correct there
    too: nothing is mounted, so nothing is separately durable. It matters on a
    container host, where `image` means the file is replaced with the image.
    """
    if code_device is None:
        return "unknown"
    try:
        return "image" if os.stat(target).st_dev == code_device else "disk"
    except OSError:
        return "unknown"


def _memory_report() -> dict:
    """Resident memory now and at its peak, in MB, read from the kernel.

    `/proc/self/status` (Linux, which is every deployment) gives both; else
    `resource` gives the peak alone. `None` for what cannot be read - never a
    0 that looks like a measurement."""
    now = peak = None
    try:
        with open("/proc/self/status", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith(("VmRSS:", "VmHWM:")):
                    mb = round(int(line.split()[1]) / 1024, 1)
                    if line.startswith("VmRSS:"):
                        now = mb
                    else:
                        peak = mb
    except OSError:
        try:
            import resource

            peak = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
        except Exception:  # noqa: BLE001 - a health field never breaks health
            pass
    return {"rss_mb": now, "peak_mb": peak}


def _storage_summary(databases: list[dict]) -> dict:
    """One sentence's worth of "will a redeploy erase this".

    Named separately from the per-database list because the question is asked
    about the deployment, not about a file: somebody looking at this wants to
    know whether their listeners' accounts survive the next push, and counting
    twelve entries by hand to find out is how the answer gets skipped.
    """
    at_risk = [d["name"] for d in databases if d.get("persistence") == "image"]
    unknown = [d["name"] for d in databases if d.get("persistence") == "unknown"]
    if databases and all(d.get("persistence") == "database" for d in databases):
        return {"durable": [d["name"] for d in databases], "ephemeral": [],
                "unknown": [], "note": "Every store is in Postgres (DATABASE_URL, "
                "§243), which a redeploy does not touch."}
    if not at_risk and not unknown:
        note = "Every database is on a volume separate from the code, so a redeploy keeps them."
    elif at_risk:
        note = ("These are inside the application filesystem and a redeploy replaces them: "
                + ", ".join(at_risk)
                + ". On a container host that erases them - mount a disk and point their "
                  "environment variables at it. On a laptop this is normal and expected.")
    else:
        note = "Could not tell where some databases live: " + ", ".join(unknown)
    return {"durable": [d["name"] for d in databases if d.get("persistence") == "disk"],
            "ephemeral": at_risk, "unknown": unknown, "note": note}


def _limit_key(request: Request) -> str:
    """Who a limiter is pacing: the listener, not the address.

    Keying on `request.client.host` was correct on a laptop and wrong
    everywhere this actually runs. Behind the RunPod public proxy - and
    behind Render's router - every request arrives from the proxy, so the
    whole world shared one bucket: reproduced with two listeners through a
    non-loopback proxy, where the first got 200 and the second got 429
    while `X-Forwarded-For` carried the right addresses and was ignored
    (uvicorn trusts forwarded headers only from 127.0.0.1 by default). At
    RATE_LIMIT_SECONDS=3 that is one episode every three seconds for all
    listeners at once, which is not a limiter, it is an outage.

    Trusting `X-Forwarded-For` would fix the symptom and open a hole: the
    header is client-supplied, so anyone could forge a new one per request
    and never be paced at all - and this limiter guards model spend, which
    `metering.py` exists precisely because it is real.

    The session id is the right key and was already here. It is minted by
    the server, carried in an HttpOnly cookie, and cannot be set by the
    page - the same property that made it the right key for every store.
    So pacing follows the listener across proxies, across Render and
    RunPod, and across a phone changing networks mid-episode.

    The address stays as a fallback for the one case that has no session:
    the middleware mints identity for `/` and `/api/*` but skips
    `/api/health`, and minting can fail. An unpaced endpoint is worse than
    a coarsely paced one, so that case keeps the old behaviour rather than
    keeping no behaviour. The prefixes keep the two namespaces apart, so a
    session id can never collide with an address.
    """
    listener = _listener(request)
    if listener:
        return "listener:" + listener
    return "ip:" + (request.client.host if request.client else "anonymous")


#: How often a limiter may look for clients that have gone away (§241).
LIMITER_PRUNE_EVERY = 60.0
_last_pruned: dict = {}


def _prune(store: dict, now: float, stamp_of) -> None:
    """Forget clients that have gone away, so these dicts stay bounded.

    At most once a minute per dict (§241). It used to scan every client
    whenever one came back after a quiet ten seconds - and past 512 listeners,
    all of them active, a scan found nothing to forget and ran again on the
    next request: 7% of the server's time at a thousand listeners, growing
    with the square of them. Anyone idle for LIMITER_IDLE_SECONDS is still
    forgotten, a minute later at most.
    """
    if len(store) < 512:
        return
    if now - _last_pruned.get(id(store), float("-inf")) < LIMITER_PRUNE_EVERY:
        return
    _last_pruned[id(store)] = now
    for key in [k for k, v in store.items() if now - stamp_of(v) > LIMITER_IDLE_SECONDS]:
        del store[key]


def _too_fast(seconds: float) -> HTTPException:
    """The pacing refusal, said in a way a client can act on.

    `Retry-After` because without it a client's only strategy is to try again
    immediately, which turns a throttle into the storm it exists to prevent.
    `X-FAM-Refused-By` because this server has two different reasons to answer
    429 - the pace and the allowance - and in an access log they are the same
    three digits (PROBLEMS.md 70).
    """
    wait = max(1, int(seconds + 0.999))
    return HTTPException(
        status_code=429,
        detail="Slow down a moment, then try again.",
        headers={"Retry-After": str(wait), "X-FAM-Refused-By": "pace"},
    )


def _rate_limit(request: Request) -> None:
    """Pace the requests that can actually spend a model call.

    Each one holds a Claude stream and a TTS subprocess open for the whole
    episode, so an unthrottled endpoint is trivially expensive to abuse.

    It is a small **bucket**, not a gate: `RATE_LIMIT_BURST` starts may be spent
    at once and refill one per `RATE_LIMIT_SECONDS`, so the sustained rate is
    exactly what it always was while a listener who taps twice - a voice
    switch, a second tap on an episode still loading - is not answered with
    "Slow down a moment, then try again." A limiter that fires on correct use
    is not protecting anything; it is the failure.

    This belongs on the endpoints that generate, and nowhere else. It was once
    on all eighteen, including the cheap cache and JSON reads that a tab fires
    on open, and `/api/audio` now asks the cache before applying it at all.
    """
    if settings.rate_limit_seconds <= 0:
        return
    now = time.monotonic()
    capacity = max(1, settings.rate_limit_burst)
    client = _limit_key(request)
    bucket = _gen_tokens.get(client)
    if bucket is None:
        _prune(_gen_tokens, now, lambda v: v[1])
        _gen_tokens[client] = [capacity - 1.0, now]
        return
    refilled = (now - bucket[1]) / settings.rate_limit_seconds
    tokens = min(float(capacity), bucket[0] + refilled)
    if tokens < 1.0:
        log.info("pace refused %s", client)
        raise _too_fast((1.0 - tokens) * settings.rate_limit_seconds)
    bucket[0], bucket[1] = tokens - 1.0, now


def _read_limit(request: Request) -> None:
    """A ceiling for the cheap endpoints: JSON reads and cache lookups.

    These cost a SQLite query and no model call, and the interface fires a
    handful of them every time a tab opens, so the limit has to allow bursts.
    It exists to bound a script hammering the server, not to pace a listener.
    """
    if settings.read_limit_per_window <= 0:
        return
    # Same key, same reason. This one is worse when it is wrong: the
    # interface fires several cheap reads whenever a tab opens, so a
    # shared 60-per-10s ceiling is spent by a handful of listeners
    # navigating normally.
    client = _limit_key(request)
    now = time.monotonic()
    hits = _read_hits[client]
    cutoff = now - READ_WINDOW_SECONDS
    while hits and hits[0] < cutoff:
        hits.popleft()
    if len(hits) >= settings.read_limit_per_window:
        raise _too_fast(hits[0] + READ_WINDOW_SECONDS - now)
    if not hits:
        _prune(_read_hits, now, lambda v: v[-1] if v else 0.0)
    hits.append(now)


# --- wrong passwords are counted against the address being tried (§620) -----
#
# `_rate_limit` paces a *client*, and its key is the session. A sign-in has
# no client to pace: a request with no cookie is minted a fresh session and
# so a fresh, full bucket, and a script that never sends a cookie was never
# refused - forty wrong passwords in a row for one address, all answered,
# the admin dashboard's sign-in included. The address being tried is the one
# thing a guesser cannot change, so that is what is counted.
#
# Five tries are free. The fifth starts a one-minute wait and every try after
# it doubles the wait, to fifteen minutes; an hour without a try forgets the
# count and getting it right clears it. That is about a hundred guesses a day
# at one account instead of twenty a second.
#
# A lock is something a stranger can cause, so it must not keep the owner
# out: a request already signed in to that account passes it (a reset code
# signs a browser in, and is bounded by its own code). And it reads the same
# for an address with no account, so it says nothing about who is registered.

#: Tries an address gets before it has to wait.
AUTH_FREE_FAILURES = 5
#: The first wait, doubled by every try after it, up to the longest.
AUTH_LOCK_SECONDS = 60.0
AUTH_LOCK_MAX_SECONDS = 15 * 60.0
#: A count nobody has added to for this long is forgotten.
AUTH_FORGET_SECONDS = 3600.0
#: Addresses counted at once. Past it the ones not waiting are forgotten:
#: a guesser naming a million addresses must not be able to fill the memory.
AUTH_TRACKED_MAX = 50_000
#: address -> [tries, when the last one was, when its wait ends]
_auth_failures: dict[str, list] = {}

AUTH_LOCKED = ("Too many wrong tries for this account. Wait {wait} and try "
               "again, or reset your password.")


def _auth_clock() -> float:
    return time.monotonic()


def _auth_key(kind: str, identifier: str) -> str:
    """The one spelling an address is counted under, however it was typed."""
    try:
        value = (accounts_mod.clean_phone(identifier) if kind == "phone"
                 else accounts_mod.clean_email(identifier))
    except accounts_mod.AuthError:
        value = " ".join(str(identifier or "").split()).lower()[:accounts_mod.MAX_EMAIL]
    return f"{kind}:{value}"


def _auth_own_device(request: Request, key: str) -> bool:
    """Whether this request is already signed in to the account `key` names."""
    held = getattr(request.state, "listener", None)
    if held is None or not held.is_authenticated:
        return False
    try:
        return held.user_id == ACCOUNTS.user_id_for(key.split(":", 1)[1])
    except Exception:  # noqa: BLE001 - unsure is not an exemption
        return False


def _auth_attempt(request: Request, kind: str, identifier: str) -> str:
    """Count one password try at this address, or refuse it with a 429.

    Counted *before* the password is checked, as a reset code's tries are:
    counting afterwards would let guesses sent together all pass the check
    before any of them had added one. Returns the key for `_auth_passed`,
    or "" for the account's own device, which is neither counted nor locked.
    """
    key = _auth_key(kind, identifier)
    now = _auth_clock()
    entry = _auth_failures.get(key)
    if entry is not None and now - entry[1] > AUTH_FORGET_SECONDS:
        _auth_failures.pop(key, None)
        entry = None
    if entry is not None and now < entry[2]:
        if _auth_own_device(request, key):
            return ""
        wait = entry[2] - now
        minutes = max(1, int((wait + 59) // 60))
        raise HTTPException(
            status_code=429,
            detail=AUTH_LOCKED.format(
                wait="a minute" if minutes == 1 else f"{minutes} minutes"),
            headers={"Retry-After": str(max(1, int(wait + 0.999))),
                     "X-FAM-Refused-By": "sign-in"})
    if entry is None:
        if len(_auth_failures) >= AUTH_TRACKED_MAX:
            # Full. Forget only what has not earned a wait: an address that
            # has used its free tries keeps its count until an hour of quiet,
            # or a guesser would name twenty thousand made-up addresses to
            # have the one they are after start again at five (found by the
            # independent review of this section).
            for spare in [k for k, v in _auth_failures.items()
                          if v[0] < AUTH_FREE_FAILURES
                          or now - v[1] > AUTH_FORGET_SECONDS]:
                del _auth_failures[spare]
            if len(_auth_failures) >= AUTH_TRACKED_MAX:
                # Every address held is one being guessed at. A new one is
                # refused rather than let through uncounted.
                raise HTTPException(
                    status_code=429,
                    detail="Too many sign-in attempts right now. Try again in a few minutes.",
                    headers={"Retry-After": "300", "X-FAM-Refused-By": "sign-in"})
        entry = _auth_failures[key] = [0, now, 0.0]
    entry[0] += 1
    entry[1] = now
    over = entry[0] - AUTH_FREE_FAILURES
    if over >= 0:
        entry[2] = now + min(AUTH_LOCK_MAX_SECONDS, AUTH_LOCK_SECONDS * 2 ** min(over, 16))
        # No address in the log: it is somebody's, and the count is enough.
        log.warning("sign-in: %d wrong tries at one address; it waits %.0fs",
                    entry[0], entry[2] - now)
    return key


def _auth_passed(key: str) -> None:
    """The password was right: the address's count starts again."""
    if key:
        _auth_failures.pop(key, None)


def _over_https(request: Request) -> bool:
    """Whether the listener's side of this request was https (§620).

    Behind Render's router the connection the app sees is plain HTTP and the
    scheme the listener used is in `X-Forwarded-Proto` (`_public_base` reads
    it for the same reason), so `request.url.scheme` alone never said https
    on the deployed site and both cookies went out without `Secure`. The
    header is the client's to forge only against itself: claiming https on a
    plain connection gets a cookie that browser then will not send.
    """
    if request.url.scheme == "https":
        return True
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return proto == "https"


def _has_password(user_id: str) -> bool:
    """Whether this account can be logged into with a password.

    The settings screen needs it to decide between "change password" and "set
    one", and `unlink_identity` needs it to know whether dropping a provider
    would lock the account. Read through the store rather than exposing the
    hash anywhere near a response.
    """
    try:
        row = ACCOUNTS._conn().execute(  # noqa: SLF001 - one field, no public reader
            "SELECT password FROM accounts WHERE user_id = ?", (user_id,)).fetchone()
    except Exception:
        log.exception("could not check for a password")
        return False
    return bool(row and row[0])


def _signs_in_with_provider(user_id: str) -> list[str]:
    """The Google or Apple links on this account, by name ("Google")."""
    names = {"google": "Google", "apple": "Apple"}
    return [names[i["provider"]] for i in ACCOUNTS.identities_for(user_id)
            if i.get("provider") in names]


def _password_needed(user_id: str) -> bool:
    """Whether this account's first step in the app is setting a password
    (§606): in the app (let in, or the gate is off - launch day lets every
    waitlisted account in at once), joined with the email alone, and with
    no other way back in (no password, no Google or Apple). Never raises.

    An account still held by the gate is never asked - the waitlist needs
    no password - and a Google or Apple account already has its way in."""
    try:
        account = ACCOUNTS.account(user_id) or {}
        if not account:
            return False
        if (account.get("status") == waitlist_mod.WAITLISTED
                and settings.waitlist):
            return False
        return not _has_password(user_id) and not _signs_in_with_provider(user_id)
    except Exception:  # noqa: BLE001 - an open must never fail over this
        log.exception("could not decide whether a password is needed")
        return False


def _no_password_words(user_id: str) -> str:
    """What the sign-in says for an account that has no password yet
    (§606), instead of "do not match": how *this* account gets in."""
    providers = _signs_in_with_provider(user_id)
    if providers:
        return (f"This account signs in with {' or '.join(providers)}. Use that, "
                "then you can add a password in Settings.")
    account = ACCOUNTS.account(user_id) or {}
    if account.get("status") == waitlist_mod.WAITLISTED and settings.waitlist:
        return ("You're on the waitlist, so there's no password yet. Once "
                "you're let in, sign in with your email alone and FAM will "
                "ask you to set one.")
    # Let in: a phone sign-in is sent to the email, which signs in (§619).
    # An admin account never signs in by email alone: its let-in link, or
    # a reset code where mail exists.
    if _allowed_admin(ACCOUNTS.listener_of(user_id)):
        words = ("This admin account has no password yet. Open the link we "
                 "sent you when you were let in, and set one there")
        if mail_mod.status().get("available"):
            words += ", or use Forgot password? to get a code by email"
        return words + "."
    return ("This account has no password yet. Sign in with your email - "
            "leave the password empty - and FAM will ask you to set one.")


def _quota_snapshot(user: str, tier_name: str) -> dict:
    """Where this listener stands against every countable resource.

    One shape, so the settings screen, the entitlements endpoint and a refusal
    all describe the allowance the same way. A status read never refuses and
    never raises: an interface unable to say what the limit is, is worse than
    one showing a limit that is briefly stale.
    """
    if not user:
        return {}
    return {resource: QUOTAS.status(user, tier_name, resource).as_dict()
            for resource in entitlements.RESOURCES}


def _tier(request: Request) -> str:
    """Which tier this request is entitled to.

    From the resolved session, never from a parameter - the same rule the
    listener id follows, and for the same reason: a plan is worth money, so a
    client-supplied one is a client-supplied upgrade.
    """
    listener = getattr(request.state, "listener", None)
    # An admin account is never refused by its own allowance (§207): the
    # people who test every surface every day would otherwise hit the free
    # ceiling by lunchtime the day quotas are switched on. Named by
    # `FAM_ADMIN_ACCOUNTS`, on the server - never by anything the client says.
    if _allowed_admin(listener):
        return "unlimited"
    tier_name = entitlements.normalise(listener.tier if listener else "free")
    # A paid plan, from Stripe's signed webhook (§656): only ever raises.
    if listener is not None and entitlements.rank(tier_name) < \
            entitlements.rank(billing.PAID_TIER):
        try:
            if BILLING.paid(listener.user_id):
                return billing.PAID_TIER
        except Exception:  # noqa: BLE001 - a billing read never refuses a play
            log.exception("could not read the subscription for %r",
                          listener.user_id)
    return tier_name


def _require_feature(request: Request, key: str) -> None:
    """Refuse a feature this listener's tier does not have (§656), with a
    body the app turns into the plans sheet. Off while quotas are
    (`ENFORCE_QUOTAS=0`): nothing is taken away before launch."""
    if not quotas.settings_enforcing():
        return
    if entitlements.allows(_tier(request), key):
        return
    known = entitlements.feature(key)
    words = {
        "mixes": "Making your own myFAM playlists comes with FAM Premium. "
                 "You can still listen to anybody's.",
    }.get(key, f"{known.label if known else 'That'} comes with FAM Premium.")
    raise HTTPException(status_code=403, detail=words,
                        headers={"X-FAM-Upgrade": key})


def _reserve(request: Request, resource: str, episode_key: str = "",
             surface: str = ""):
    """Take one from this listener's allowance, or refuse with the reason.

    Returns the granted verdict, which the caller keeps so it can refund. A
    402 would be the pedantic status for "you have run out of allowance", but
    it means "payment required" in a way browsers and SDKs have never agreed
    on; 429 is what a client library already knows to back off from, and the
    `X-FAM-Quota` header carries the whole verdict - the limit, what is left,
    when it resets - so the interface can say what to do next rather than only
    that something was refused.
    """
    user = _listener(request)
    if not user:
        # No session to count against. Not an error - `carry_the_session` logs
        # why - and not a free pass either: `_rate_limit` still applies.
        return None
    try:
        # A search or a Go Deeper spends an `ask` (§656).
        resource = entitlements.resource_for(resource, surface)
        return QUOTAS.reserve(user, _tier(request), resource,
                              episode_key=episode_key,
                              # What they were doing, in their words. The
                              # refusal is about searches, not about the word
                              # the ledger uses for them.
                              service=entitlements.service_label(resource, surface))
    except quotas.QuotaExceeded as exc:
        # Named in the log, because in an access log a quota refusal and a
        # pacing refusal are both "429" and nothing distinguishes them - which
        # is how a day was spent looking at the rate limiter for a refusal the
        # allowance was making (PROBLEMS.md 70).
        log.info("quota refused %s for %s: %s", resource, user, exc.verdict.message)
        raise HTTPException(status_code=429, detail=exc.verdict.message,
                            headers={"X-FAM-Quota": json.dumps(exc.verdict.as_dict()),
                                     "X-FAM-Refused-By": "quota"}
                            ) from exc


def _refund(verdict, user: str) -> None:
    """Give the allowance back unconditionally. For the paths where nothing
    could have been spent - the server has no voice, the request never
    started - so there is nothing to weigh.

    A verdict that took nothing gives nothing back. A repeat of an episode
    already charged for rides on the first reservation, and refunding it would
    hand back a unit that was never taken - allowance earned by failing.
    """
    if verdict is not None and user and getattr(verdict, "charged", True):
        QUOTAS.refund(user, verdict.resource, verdict.window,
                      episode_key=getattr(verdict, "episode_key", ""))


def _refund_if_unspent(verdict, user: str, usage: metering.Usage) -> None:
    """On a **failed** request, give the allowance back if nothing was billed.

    Only ever called from an error path. A request that succeeded keeps its
    reservation whatever it cost to serve - in particular **a cache hit is a
    full episode**: the listener heard one and the GPU produced it, and only
    the Claude call was saved. An earlier version refunded whenever no model
    call had been made, which silently made every cached episode free and
    would have made the allowance unenforceable exactly as the cache warmed up.

    Among failures the rule is *was money spent*:

    * A replay whose entry expired between listing and tapping, and a server
      with no voice installed, spent nothing - charging for those would shrink
      an allowance for reasons the listener cannot see.
    * A generation that called Claude and then failed did spend, and refunding
      it would make a broken key the cheapest thing on the server and the most
      expensive thing on the invoice - the same reasoning `_record_usage`
      already applies to the ledger.

    An episode that arrives empty spent nothing either, and it is refunded for
    the same reason - it used to be the one failure that was charged for, and
    on a server whose voice had gone away that was five silent 502s and then a
    429 for the rest of the day, to a listener who had heard nothing at all.
    Fixing the empty episode is still the real answer; charging for it was a
    second fault sitting on top of the first.
    """
    if verdict is None or not user or not getattr(verdict, "charged", True):
        return
    if usage.model_calls or usage.web_searches:
        return
    QUOTAS.refund(user, verdict.resource, verdict.window,
                  episode_key=getattr(verdict, "episode_key", ""))


class _VoiceChoices:
    """The voice bank's per-listener half, opened only when erased from, so a
    bank that cannot open fails its own row rather than the whole erase."""

    @staticmethod
    def forget(user_id: str) -> int:
        return voice_bank.bank().forget(user_id)


def erase_listener(user_id: str) -> dict:
    """Delete everything FAM holds about one listener, and say what went.

    Required by App Store guideline 5.1.1(v) for any app that lets someone
    create an account, and the shape of it is a decision rather than a loop:

    * **Every per-listener store is emptied** - events, mixes, echoes, the
      profile row, preferences, attachments, quota counters, credentials,
      identities and sessions.
    * **The cost ledger is anonymised, not emptied.** What the GPU and the
      model cost in a given month is a fact about the business; a ledger with
      holes cannot be reconciled against an invoice. The link to the person
      goes and the amount stays (`metering.anonymise`).
    * **The shared script cache keeps every episode, and loses the name.**
      Other listeners' Explore feeds must not develop holes because somebody
      left, so no script is deleted - but `scripts.author` held this
      listener's id as provenance, and until §208 it outlived the account.
      It is cleared (`anonymise_author`), leaving the episodes unattributed.

    Returns a per-store count so the endpoint reports what it did. Each store
    is attempted independently: a failure in one must not leave the other six
    undeleted, which would be the worst outcome available here - a deletion
    that half happened and reported success.
    """
    removed: dict[str, int] = {}
    for name, store in (("events", EVENTS), ("mixes", MIXES), ("social", SOCIAL),
                        ("preferences", PREFS), ("attachments", ATTACHMENTS),
                        ("quotas", QUOTAS), ("messages", MESSAGES),
                        ("saved", SAVED), ("shares", SHARES),
                        ("voice_choice", _VoiceChoices()), ("push", PUSH),
                        ("consent", CONSENT), ("moderation", MODERATION),
                        ("billing", BILLING)):
        try:
            removed[name] = store.forget(user_id)
        except Exception:
            log.exception("could not erase %s for %r", name, user_id)
            removed[name] = -1
    # Bug reports outlive the account that filed them, like the ledger: the
    # link to the person goes and the report stays (`feedback.py`).
    try:
        removed["feedback_anonymised"] = FEEDBACK.forget(user_id)
    except Exception:
        log.exception("could not anonymise feedback for %r", user_id)
        removed["feedback_anonymised"] = -1
    # Survey answers stay in the totals, unnamed (`surveys.py`).
    try:
        removed["survey_answers_anonymised"] = SURVEY_STORE.forget(user_id)
    except Exception:
        log.exception("could not anonymise survey answers for %r", user_id)
        removed["survey_answers_anonymised"] = -1
    try:
        removed["usage_rows_anonymised"] = METER.anonymise(user_id)
    except Exception:
        log.exception("could not anonymise usage for %r", user_id)
        removed["usage_rows_anonymised"] = -1
    try:
        store = SCRIPT_CACHE if SCRIPT_CACHE is not None else build_cache()
        anonymise = getattr(store, "anonymise_author", None) if store else None
        removed["scripts_unattributed"] = anonymise(user_id) if anonymise else 0
    except Exception:
        log.exception("could not clear authorship for %r", user_id)
        removed["scripts_unattributed"] = -1
    try:
        removed["waitlist"] = WAITLIST.forget(user_id)
    except Exception:
        log.exception("could not erase waitlist rows for %r", user_id)
        removed["waitlist"] = -1
    # How far they got through each episode (§309). The episodes' quality
    # rows stay: they are about the writing, not the listener.
    try:
        removed["quality_listens"] = episode_quality.forget(user_id)
    except Exception:
        log.exception("could not erase quality listens for %r", user_id)
        removed["quality_listens"] = -1
    # Apple's tokens are revoked before the rows that hold them go (App Store
    # 5.1.1(v)); off the request, and the deletion never waits on Apple.
    removed["apple_revoked"] = apple_tokens.revoke_later(
        ACCOUNTS.provider_tokens(user_id, "apple"))
    credentials_gone = ACCOUNTS.delete_account(user_id)
    removed["identities"] = credentials_gone["identities"]
    removed["sessions"] = credentials_gone["sessions"]
    removed["account"] = 1 if credentials_gone["account"] else 0
    return removed


def _episode_key(plan) -> str:
    """Which episode this is, for anything that has to count episodes.

    The cache key: the same question, length, context and research setting are
    the same episode, whoever asks and in whatever voice - voice is deliberately
    not in it, which is what makes switching voice free.

    "" means "this episode has no shared identity, count it every time":
    an episode built on somebody's own attachment is never cached and never
    shared, and with `CACHE_SEMANTIC_KEY` on the key itself needs a model call,
    which is the one cost this product refuses to put in front of the first word.
    """
    if plan.attachments or settings.cache_semantic_key:
        return ""
    if not is_shareable(plan.query):
        return ""
    try:
        return cache_key(plan.query, plan.minutes, None, plan.context, plan.search)
    except Exception:
        log.exception("could not derive an episode key; counting this as a new one")
        return ""


def _already_written(plan) -> bool:
    """Is this episode's script already in the shared cache?

    A request that finds one spends no model call - `pipeline` replays the
    stored sentences - so it is as cheap as an Explore replay and must not be
    paced as a generation. Cheap on purpose: one local SQLite read, the same
    lookup the pipeline is about to do anyway.
    """
    key = _episode_key(plan)
    if not key or SCRIPT_CACHE is None:
        return False
    try:
        return _cache_holds(key)
    except Exception:
        # A limiter must never be the thing that takes the app down, and
        # "assume it will generate" is the conservative answer.
        log.exception("cache probe failed; pacing this request as a generation")
        return False


def _cache_holds(key: str) -> bool:
    """Whether the cache would serve `key` to a new request - without reading
    it. `get` loads the whole script, scrubs every sentence and counts a hit;
    myFAM asked it that of every candidate tile on every draw, which made the
    page 38% of the server's time at a thousand listeners (§241). A cache
    without `holds` (a test's) is asked the old way."""
    holds = getattr(SCRIPT_CACHE, "holds", None)
    if holds is not None:
        return bool(holds(key))
    return SCRIPT_CACHE.get(key) is not None


def _validated_plan(q: str, minutes: int, context: str = "", search: bool | None = None,
                    cached_only: bool = False, attachments: tuple = (), reading: str = ""):
    q = (q or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="Ask a question first.")
    if len(q) > 500:
        raise HTTPException(status_code=400, detail="Query is too long (500 characters max).")
    if not settings.min_minutes <= minutes <= settings.max_minutes:
        raise HTTPException(
            status_code=400,
            detail=f"Length must be {settings.min_minutes}-{settings.max_minutes} minutes.",
        )
    plan = plan_episode(q, minutes, (context or "").strip()[:300], search, cached_only,
                        attachments)
    # The reading the listener chose (§426), only when there is one. It
    # becomes part of the question - "how did United do (Manchester United)"
    # - so the episode's key, its saves, shares, history and offline copy all
    # name it the way they name any question (review, §432); the client asks
    # with those words already, and they are never added twice.
    reading = " ".join(str(reading or "").split())[:200]
    if not reading:
        return plan
    asked = plan.query
    if not asked.rstrip().endswith(f"({reading})"):
        asked = f"{asked.rstrip()} ({reading})"[:500]
    return dataclasses.replace(plan, query=asked, reading=reading)


class ScriptRequest(BaseModel):
    query: str = Field(..., max_length=500)
    minutes: Minutes = Field(..., ge=1, le=10)
    #: Omitted means "let the question decide" - see /api/audio.
    search: bool | None = None


def _build_report() -> dict:
    """Which code this process is actually running.

    "Is my fix deployed?" was unanswerable from outside this server, so it was
    answered by reasoning about what *should* have happened - which is the
    shape PROBLEMS.md 52 is about. Render injects RENDER_GIT_COMMIT and
    RENDER_GIT_BRANCH into every build; FAM_COMMIT covers a host that does
    not, and a checkout that has its .git is asked directly. Unknown says
    unknown rather than guessing.
    """
    commit = (os.environ.get("RENDER_GIT_COMMIT")
              or os.environ.get("FAM_COMMIT") or "").strip()
    branch = (os.environ.get("RENDER_GIT_BRANCH")
              or os.environ.get("FAM_BRANCH") or "").strip()
    source = "environment"
    if not commit:
        try:
            import subprocess

            import pathlib

            root = pathlib.Path(__file__).resolve().parent
            commit = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True,
                text=True, timeout=5, check=True).stdout.strip()
            source = "git"
        except Exception:
            source = "unknown"
    return {"commit": commit or "unknown", "short": (commit or "unknown")[:7],
            "branch": branch or "unknown", "source": source}


@app.post("/api/voice/register")
async def voice_register(request: Request) -> dict:
    """A voice worker saying where it is. The rung that survives a pod moving.

    This is the inbound half of PROBLEMS.md §112: the pod knows its own address
    and the app does not, so the pod says, on boot and on a heartbeat. A
    replaced pod is back in service within one beat and nobody edits a
    dashboard.

    Three things make it safe to have at all:

    * **It is off unless a secret is set.** No `VOICE_REGISTRY_TOKEN`, no
      registration - not an open endpoint with a warning. An endpoint that
      accepts "the voice is here" from anybody redirects every script FAM
      writes to a machine of their choosing, and it would look like the
      feature working.
    * **A registration is a claim, never a promotion.** Nothing is spoken to
      because it registered; `voice_control` still verifies it with a real
      call first, exactly as it does the configured address.
    * **It says nothing back.** The reply names no other worker and no
      setting: the caller is a GPU on somebody else's network, and it needs to
      know only whether it was heard.
    """
    import voice_control
    import voice_registry

    expected = (settings.voice_registry_token or "").strip()
    if not expected:
        # 404 rather than 403: a deployment that has not switched this on has
        # no such endpoint, and saying "wrong token" to an unauthenticated
        # caller tells them there is a token to find.
        raise HTTPException(status_code=404, detail="Not found.")
    sent = (request.headers.get("authorization") or "")
    if sent.lower().startswith("bearer "):
        sent = sent[len("bearer "):]
    if not hmac.compare_digest(sent.strip(), expected):
        # Said out loud here as well as to the caller. A refusal is the whole
        # diagnosis and it used to travel only in the 422/401 body, which goes
        # to a GPU on somebody else's network and nowhere a person looks: from
        # this side a worker heartbeating every minute and being turned away
        # every minute is indistinguishable from no worker at all, and the
        # only symptom is the supervisor's "no voice worker could be found"
        # (PROBLEMS.md §119). Never the token, on either side of the compare.
        log.warning("voice worker registration refused: the bearer token "
                    "presented does not match this app's VOICE_REGISTRY_TOKEN. "
                    "The same string has to be set on the app and on the pod.")
        raise HTTPException(status_code=401, detail="Bad registration token.")

    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400,
                            detail=f"Body is not JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Body is not an object.")

    store = voice_registry.registry()
    try:
        if payload.get("leaving"):
            store.forget(str(payload.get("url") or ""))
            voice_control.demote(
                voice_control.Endpoint(transport="http",
                                       url=voice_registry.clean_url(
                                           str(payload.get("url") or "")),
                                       rung="registered", why="withdrawn"),
                "the worker said it was shutting down")
            return {"ok": True, "registered": False}
        row = store.register(payload)
    except voice_registry.RegistryError as exc:
        # 422 rather than 500: everything this refuses is something the pod's
        # own environment can fix, and the message says which part.
        #
        # Logged for the reason above. This is the refusal that actually
        # happens: since §117 a pod announces its direct TCP address, which is
        # plain HTTP, and an app left at `VOICE_ALLOW_PLAIN_HTTP=0` says no to
        # every heartbeat - correctly, and until now silently.
        log.warning("voice worker registration refused from %s: %s",
                    payload.get("url") or "an unnamed worker", exc)
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    log.info("voice worker registered: %s (%s, contract %s, %s Hz)",
             row.url, row.mode, row.contract or "unknown",
             row.sample_rate or "unknown")
    return {"ok": True, "registered": True, "url": row.url,
            "contract_expected": voice_control.CONTRACT_VERSION,
            "ttl_seconds": settings.voice_registry_ttl}


def _tracking_health() -> dict:
    """`/api/health`'s `tracking` (§480, §482): how the records Keith reads are
    being kept. Never raises; reads memory only, never a store."""
    import pipeline_errors
    import provider_usage

    try:
        return {"provider_usage": provider_usage.status(),
                # §482: rows waiting, dropped, the last failed write.
                "pipeline_errors": pipeline_errors.status()}
    except Exception as exc:  # noqa: BLE001 - health never fails on a report
        return {"error": type(exc).__name__}


def _incidents_health() -> dict:
    try:
        import incidents

        return incidents.health()
    except Exception as exc:  # noqa: BLE001 - health never fails on a report
        return {"error": type(exc).__name__}


def _usage_monitors_health() -> dict:
    try:
        import usage_monitors

        return usage_monitors.health()
    except Exception as exc:  # noqa: BLE001 - health never fails on a report
        return {"error": type(exc).__name__}


#: `_build_report` once: it may ask git, and `/api/alive` never waits.
_ALIVE_BUILD: dict = {}


def _thread_pools_report() -> dict:
    """How full the two pools of request threads are (§794). `to_thread`
    work (health included) queues in the loop's default executor; plain
    `def` routes and the session read every request makes borrow anyio's
    tokens. Both full is a server that has stopped answering while alive."""
    out: dict = {}
    try:
        import anyio.to_thread

        lim = anyio.to_thread.current_default_thread_limiter()
        out["request_threads"] = {"busy": int(lim.borrowed_tokens),
                                  "max": int(lim.total_tokens),
                                  "waiting": int(lim.statistics().tasks_waiting)}
    except Exception as exc:  # noqa: BLE001 - never fails on a report
        out["request_threads"] = {"error": type(exc).__name__}
    try:
        ex = getattr(asyncio.get_running_loop(), "_default_executor", None)
        out["worker_threads"] = ({"started": len(ex._threads), "max": ex._max_workers,
                                  "queued": ex._work_queue.qsize()}
                                 if ex is not None else {"started": 0})
    except Exception as exc:  # noqa: BLE001
        out["worker_threads"] = {"error": type(exc).__name__}
    return out


@app.get("/api/alive")
async def alive() -> dict:
    """Answered on the event loop from memory alone (§794): no thread, no
    database, no identity. `/api/health` reads every store on a worker
    thread, so when the server jams it jams too, and the jam left nothing to
    read from outside. This answers whenever the process and its loop do,
    and says what the requests in flight are waiting on."""
    if not _ALIVE_BUILD:
        _ALIVE_BUILD.update(_build_report())
    try:
        pool = db_mod._POOL.stats()
    except Exception as exc:  # noqa: BLE001
        pool = {"error": type(exc).__name__}
    return {"status": "alive", "build": _ALIVE_BUILD, "role": worker_role.role(),
            "requests": request_times.report(),
            "threads": _thread_pools_report(),
            "database_pool": pool,
            # Reads turned away while saturated (§800), and the last reason.
            "shed": dict(_SHED),
            "slow_stacks": slow_stacks_mod.report(limit=12)}


@app.get("/api/health")
async def health(request: Request) -> dict:
    """What this server is running and whether each part of it works.

    Built in a worker thread (§548): it reads every store, and on the event
    loop each call held up every other request for its whole length."""
    return await asyncio.to_thread(_health_report, request)


def _health_report(request: Request) -> dict:
    # Built once and read twice: the list and the summary over it have to
    # describe the same moment, and calling the report a second time would
    # stat every database again to say the same thing.
    _databases = _database_report()
    return {
        "status": "ok",
        # Which commit is serving this request. Without it, "the fix is
        # pushed" and "the fix is live" are the same sentence from outside.
        "build": _build_report(),
        # Which deployment this is and whether it can spend (§172). The web
        # client draws the STAGING banner from this.
        "environment": spend_guard.report(),
        # The agents (§347): `AGENTS` and each agent's switch and pinned
        # model, where every value came from, and the rule-book lock - all
        # settable in two places, so said here. Off by default.
        "agents": agent_models.health(),
        # Totals about groups of 100 or more listeners (§415).
        "totals": _totals_report(),
        # The client releases this server still serves, and which versions
        # have called it since boot (`client_versions.py`).
        "clients": client_versions.report(),
        "mode": "demo" if DEMO_MODE else "live",
        "model": settings.model,
        "web_search_default": settings.enable_web_search,
        "http": {"version": describe_http_version(), "http2_negotiated": http2_enabled()},
        # §782: how long requests take, by route, and what is in flight now;
        # what the apps say their own launches took; pictures kept in memory.
        "requests": request_times.report(),
        # §789: what the server was doing while a request was slow.
        "slow_stacks": slow_stacks_mod.report(),
        # §795: which loops this process runs, and on the web whether the
        # worker that runs the rest is alive.
        "worker_role": worker_role.report(),
        "launches": request_times.launches_report(),
        "pictures": picture_cache.report(),
        "api_key_configured": bool(credentials.active("ANTHROPIC_API_KEY")
                                    or settings.anthropic_api_key),
        # Configured is not the same as working, and only one of them matters.
        # `credentials.secrets` says where the working one came from and whether
        # the next machine will find it without anybody typing it.
        "credentials": CREDENTIALS,
        "sample_rate": build_engine().sample_rate,
        "min_minutes": settings.min_minutes,
        "max_minutes": settings.max_minutes,
        "tts": engine_report(),
        # Whether profile pictures and mix covers are being checked (§224).
        "image_check": image_check.report(),
        # Who does the looking on a researched episode, and whether that
        # backend can actually run. `unavailable: true` means researched
        # episodes will fail rather than quietly search another way - worth
        # seeing on a tab rather than discovering in a log.
        "research": research_report(),
        # Whether the layer in front of retrieval is running, and on what. An
        # EI that has been switched off looks identical from outside to one
        # that is working - the episodes are merely less relevant - which is
        # the "quietly worse than intended" shape this project keeps paying
        # for. `enabled: false` means the raw query is going to the search.
        "episode_intelligence": ei_report(),
        # The evidence cut in front of the writer (§270): on or off, and how
        # each cut ended since boot, by who was waiting.
        "evidence_digest": evidence_digest_report(),
        # The writer's cache warmed at the tap (§270): sent, already warm,
        # failed, since boot.
        "writer_warm": writer_warm_report(),
        # The writer itself (§270): model, effort and ceiling, how each call
        # ended (ok, out_of_room, refused, failed) and how long it took to
        # its first word and its last, by who was waiting.
        "writer": writer_report(),
        # Which questions this server can answer from a live state rather than
        # from an article about one. Everything unconfigured is *named* here
        # rather than silently absent, because a scoreboard question answered
        # from an index is wrong in a way nobody sees until a listener hears it.
        "live_facts": live_facts_report(),
        # What configuration asked for, beside what actually registered. A
        # provider name this build does not know is configured and absent, and
        # that difference does not show in a source list.
        "live_sources": live_sources.report(),
        # §194: the local news collector and the weather providers.
        "local_news": local_news_mod.report(),
        "weather": weather_mod.report(),
        # The other half of "live": what the world is paying attention to, as
        # opposed to what one entity's state is. Reported separately because
        # they fail separately and are fixed separately.
        "trending": trending_mod.report(),
        # What myFAM's two live rails are actually built from, and which
        # of the four sources this deployment can reach. A pool that had
        # quietly stopped refreshing would look identical from outside to
        # one that was working - `stories.report()` is what makes the
        # difference visible, down to how many tiles were templated
        # because the composer was unavailable.
        "stories": stories_mod.report(),
        "trending_bank": _trending_bank_report(),
        # Tile pictures (§160): whether the sweep paints, whether it could,
        # and how many pictures are live, waiting for a person, or failed.
        "thumbnails": thumbnails_mod.health(),
        "team_logos": _team_logos_health(),
        "daily_edition": _daily_edition_report(),
        "rails_edition": _rails_edition_report(),
        "watch": watch_mod.report(),
        # Everything written ahead today, per writer, against its own
        # ceilings and the shared budget (§568); /admin has the history.
        "written_ahead": _written_ahead_report(),
        # The ranking vocabulary, and how much of it this deployment grew
        # rather than inherited. Worth reporting for the reason every other
        # optional layer here is: a tree that had stopped growing, or one
        # whose placer had quietly stopped answering, would look identical
        # from outside to one that was working - the whole feed would simply
        # be ranked one level blunter than intended. `degraded` is the count
        # of nodes a model has never placed, which is the normal state of a
        # deployment with no key and a warning sign on one with a key.
        "categories": {**topics_mod.category_tree().report(),
                       # Declared against learned. The number worth watching
                       # is `learned`: a deployment whose vocabulary is still
                       # entirely the seed is one where either nothing is
                       # being searched for or the sweep has stopped, and a
                       # node count cannot tell those apart from a healthy
                       # tree that started full.
                       **categories_mod.seed_report(topics_mod.category_tree()),
                       "growing": settings.categories,
                       "placing": settings.categories_place,
                       "min_listeners": categories_mod.MIN_LISTENERS,
                       "min_wordings": categories_mod.MIN_TEXTS,
                       "stale": categories_mod.is_stale()},
        # The second retrieval index, and the Trending row's feed. Reported
        # separately from `research` because they fail separately: the web
        # search can be healthy while this is off, and vice versa.
        "gdelt": gdelt_report(),
        # The reference look (§278): on or off, which route serves it
        # (Wikimedia Enterprise or the keyless summary), and the month's
        # Enterprise requests against the cap.
        "wikipedia": _wikipedia_report(),
        # The history archive (§308): which backend, why it is off if it
        # is, and what this process wrote and recalled. Sends nothing.
        "archive": _archive_report(),
        # Whether every licensed provider in use may be used commercially
        # (§207): GNews' free plan, Tiingo without its redistribution licence
        # and Open-Meteo's keyless endpoint may not. The question to ask before charging anybody.
        "licences": _licences_report(),
        # Whether episodes are being written before anybody asks for them, on
        # what evidence, and whether the guesses are being taken. The hit rate
        # is the only thing that answers CLAUDE.md's open question about how
        # much to prefetch, and a prefetcher nobody checks is a standing bill.
        "prefetch": prefetch.report(),
        "voice_ahead": voice_ahead_mod.report(),
        "prefetch_sources": prefetch_sources.report(),
        # Which streaming architecture this process is actually running, and
        # whether that was chosen or inherited. A deployment that has been
        # rolled back to `legacy` by hand looks identical to one that has not
        # from the outside, and that is exactly the thing worth being able to
        # ask a running server.
        "streaming_pipeline": settings.streaming_pipeline,
        "streaming_pipeline_default": settings.streaming_pipeline == DEFAULT_PIPELINE,
        # How the listener is told what is happening while they wait. There is
        # no filler any more, so the interface has to be honest instead.
        "search_mode": settings.search_mode,
        # Where that value came from. An env var beats the code default
        # silently and outlives any number of pushes, so "the default was
        # changed" and "this server researches" are different claims and this
        # is the one that settles them.
        "search_mode_source": ("SEARCH_MODE env var"
                               if os.environ.get("SEARCH_MODE", "").strip()
                               else "ENABLE_WEB_SEARCH env var"
                               if os.environ.get("ENABLE_WEB_SEARCH", "").strip()
                               else "config.py default"),
        # How much hidden thinking the writing call does before its first
        # word, and where that came from - same reason as the line above: an
        # EFFORT left in a dashboard beats the code default on every push,
        # and it is expected to be the largest wait on search (PROBLEMS.md §129).
        # The writer's model (§272): `WRITER_MODEL`, Haiku 5.5 by default,
        # never `MODEL` unless the account cannot use it - and where it came
        # from, because a dashboard value would silently keep another writer.
        "writer_model": writer_for(ScriptNotes())[0],
        "writer_model_source": (
            ("WRITER_MODEL env var" if os.environ.get("WRITER_MODEL", "").strip()
             else "config.py default")
            + (" (unavailable to this account; fell back to MODEL)"
               if (settings.writer_model or settings.model)
               != writer_for(ScriptNotes())[0] else "")),
        "writer_effort": settings.effort,
        "writer_effort_source": ("EFFORT env var"
                                 if os.environ.get("EFFORT", "").strip()
                                 else "config.py default"),
        # The editions' own writer, when one is set (§269): Trending and
        # DailyFAM only. Empty means they write on `model` / `writer_effort`.
        "edition_writer": {
            # What an edition's episode is actually written on now - an
            # unavailable model has already fallen back (review, §269).
            "model": writer_for(ScriptNotes(edition=True))[0],
            "effort": writer_for(ScriptNotes(edition=True))[1],
            "configured": settings.edition_writer_model or "",
            "own": bool(settings.edition_writer_model
                        or settings.edition_writer_effort),
        },
        # The writer's effort wherever nobody waits (§522): the editions,
        # the write-ahead and prefetch warms. searchFAM is `writer_effort`.
        "ahead_writer_effort": writer_for(ScriptNotes(ahead=True))[1],
        "ahead_writer_effort_source": ("AHEAD_WRITER_EFFORT env var"
                                       if os.environ.get("AHEAD_WRITER_EFFORT", "").strip()
                                       else "config.py default"),
        # The two writer savings (§179), with where each came from: either
        # left at 0 in a dashboard would quietly undo it on every push.
        "writer_savings": {
            "prompt_cache": settings.prompt_cache,
            "prompt_cache_ttl": settings.prompt_cache_ttl,
            "prompt_cache_source": ("PROMPT_CACHE env var"
                                    if os.environ.get("PROMPT_CACHE", "").strip()
                                    else "config.py default"),
            "edition_batch": settings.edition_batch,
            "edition_batch_wait_seconds": settings.edition_batch_wait_seconds,
            "edition_batch_source": ("EDITION_BATCH env var"
                                     if os.environ.get("EDITION_BATCH", "").strip()
                                     else "config.py default"),
            # Prefetch's script warms batched too (§654).
            "prefetch_batch": settings.prefetch_batch,
            "prefetch_batch_source": ("PREFETCH_BATCH env var"
                                      if os.environ.get("PREFETCH_BATCH", "").strip()
                                      else "config.py default"),
        },
        "research_words": sorted(research_words()),
        "cache": _cache_report(),
        # What orders Made for you beyond the tags (§131): whether a semantic
        # model is reading meaning, and whether a fitted order is in force -
        # each with the reason when it is not, because "installed but not
        # loading" and "never installed" have different fixes.
        "ranking": {
            "algo": EVENTS.algo_stamp(),
            "semantic": taste_vectors.describe(),
            "learned": learned_rank.describe(EVENTS),
        },
        # Built, and switched on or not. A tier system that is not enforcing
        # looks exactly like one that is until somebody reaches a limit, and
        # "are limits live on this deploy?" is the question a beta asks most.
        "tiers": {
            "enforced": settings.enforce_quotas,
            "source": "env" if os.environ.get("ENFORCE_QUOTAS", "").strip() else "default",
            "tiers": list(entitlements.TIERS),
        },
        # Every database, its resolved path, and a real read against each.
        "databases": _databases,
        # And the question a deployment actually asks of that list: does a
        # redeploy keep the accounts people made? Measured from where the
        # files are, not from what was configured - see `_persistence_of`.
        "storage": _storage_summary(_databases),
        # §243: where the stores live - SQLite files, or Postgres when
        # DATABASE_URL is set (never the address).
        # And how big they are (§252), measured, so a database plan is
        # chosen from what is held rather than from a projection.
        "database": _database_summary(_databases),
        # How much memory this process holds now and has ever held (§245):
        # Render restarts a service over its plan's limit, and without these
        # a restart cannot be told from a leak, a spike or a plan too small.
        "memory": _memory_report(),
        # Settable in the dashboard and in the environment, so said here
        # (WAITLIST.md): whether the app is closed to all but active accounts,
        # and whether the vendor is being told.
        "waitlist": {"gate": settings.waitlist,
                     "viral_loops": VIRAL_LOOPS.configured,
                     "outbox_pending": WAITLIST.outbox_summary()["pending"],
                     # Let-in emails and texts still waiting (§587).
                     "notices_pending": WAITLIST.outbox_summary(
                         waitlist_mod.NOTIFY_ACTIONS)["pending"]},
        "voice_store": VOICE_STORE["dir"],
        # Where pictures live (§330): the bucket, or inline in their rows.
        "images": {**image_store.describe(), "moved": dict(_IMAGE_MOVE)},
        # Where kept audio lives and how it is packed (§237): the bucket, the
        # boot check's real write/read/delete, the codec, and the last sweep.
        "audio": {**audio_store_mod.status(), **audio_codec_mod.describe(),
                  "check": dict(_AUDIO_STORE_CHECK),
                  "sweep": dict(_AUDIO_SWEEP),
                  # §252: replays read straight from the bucket, and the ones
                  # that fell back to a stream (a bucket without CORS for this
                  # site shows here as fallbacks matching links).
                  "links": {"enabled": settings.audio_links,
                            "seconds": settings.audio_link_seconds,
                            **_AUDIO_LINKS}},
        # The public API surface, so a client can ask rather than assume.
        "api": {"version": API_VERSION, "prefix": API_PREFIX,
                "cors_origins": _ALLOWED_ORIGINS},
        # Whether Google and Apple sign-in can actually complete on this
        # machine, per provider and with the reason when they cannot.
        # "Configured" is not "works" (PROBLEMS.md §52): a missing PyJWT and an
        # empty audience both make the button fail, and both say so here rather
        # than at the moment somebody presses it.
        "oauth": oauth.report(),
        # Whether Apple sign-in links are cut when an account is deleted
        # (App Store 5.1.1(v)); configured, and how revocations have gone.
        "apple_tokens": apple_tokens.report(),
        # Whether a person is emailed when a report arrives (App Store 1.2's
        # 24 hours). Says why not, rather than leaving the inbox to be found.
        "report_alerts": REPORT_ALERTS.status(),
        # How the usage and error records are being kept (§480, §482): when the
        # last write landed, failures, what is waiting. A record that cannot
        # be written used to be a log line and nothing else.
        "tracking": _tracking_health(),
        # Keith's usage monitors (§483): the budgets in force and this
        # server's last reading of each service.
        "usage_monitors": _usage_monitors_health(),
        # Keith's open incidents by severity, and any background loop that
        # stopped with an error in this server (§488).
        "incidents": _incidents_health(),
        # Whether tier limits bite, and what they are. A server running with
        # them off looks identical from the outside to one running with them
        # on, and that is exactly the thing worth being able to ask.
        "quotas": {"enforced": quotas.settings_enforcing(),
                   "tiers": entitlements.catalogue()["tiers"]},
        # Whether a share can actually leave this machine, and what a
        # recipient finds when it does. Both are unset on a localhost run and
        # both fail in ways nobody sees from inside the app: a share link that
        # names no host is posted to LinkedIn as `/s/abc`, and a landing page
        # with no App Store link draws no way to get FAM at all. Configured is
        # not working, but for a URL it is the whole of it - there is nothing
        # to call.
        "sharing": {
            "public_base_url": bool(settings.public_base_url),
            # Where a share link's host actually comes from on this machine.
            # `env` is PUBLIC_BASE_URL; `request` is derived from the request
            # that asked, which is what makes sharing work on a deployment
            # nobody configured; `none` is a loopback host, where there is no
            # honest link to give and the app says so rather than inventing
            # `localhost`. Reported because the three are indistinguishable
            # from outside and only one of them used to exist.
            "link_host": ("env" if settings.public_base_url
                          else "request" if _public_base(request) else "none"),
            "link_base": _public_base(request),
            "app_store_url": bool(settings.app_store_url),
            # What a recipient can do besides listen. False is a deliberate
            # state, not a misconfiguration - see `sharing.landing_doors`.
            "landing_doors": sharing.landing_doors(settings.app_store_url),
            "targets": list(sharing.TARGET_KEYS),
            # Which stories go straight into Instagram / Snapchat from the
            # iOS app (INSTAGRAM_APP_ID, SNAPCHAT_CLIENT_ID); the rest take
            # iOS's share sheet. Settable only here, so said here.
            "story_handoffs": sorted(_story_handoffs()),
            # An id that is set but not the shape the platform issues: the
            # story goes through the share sheet, and this says why.
            "story_handoff_problems": sharing.story_handoff_problems(
                instagram_app_id=settings.instagram_app_id,
                snapchat_client_id=settings.snapchat_client_id),
        },
        # "Your mix is ready" (push.py): whether this server can deliver, and
        # if not, the sentence the mix page shows.
        "mix_notifications": {k: v for k, v in push_mod.status().items()
                              if k != "public_key"},
        # Email (mail.py, §244): whether password reset can send, how many
        # sends worked and failed, and the last failure's words.
        "mail": mail_mod.report(),
        "sms": sms_mod.report(),
    }


class CredentialsRequest(BaseModel):
    """Email **or** phone, plus a password.

    Both optional at the schema level and exactly one required in the handler,
    because "you must send one of these two" is not a thing a field validator
    can say clearly, and a 422 from the framework is a worse message than a
    sentence written for the person reading it.
    """

    email: str = Field("", max_length=accounts_mod.MAX_EMAIL)
    phone: str = Field("", max_length=accounts_mod.MAX_PHONE * 2)
    password: str = Field(..., max_length=accounts_mod.MAX_PASSWORD)
    #: The invite code a waitlist link carried (`?referralCode=`). Read on
    #: sign-up only, and only while the account is waitlisted.
    referral_code: str = Field("", max_length=64)
    #: The sign-up checkbox: "I agree to the Terms and the Privacy Policy"
    #: (clickwrap, §228). Required on sign-up from a client that draws it.
    accept_terms: bool = False
    #: Native clients only. See `_maybe_token` - a browser must never ask for
    #: this, because reading the token in script is precisely what the HttpOnly
    #: cookie exists to prevent.
    want_token: bool = False


class ProviderRequest(BaseModel):
    """A verified identity token from Google or Apple."""

    provider: str = Field(..., max_length=16)
    id_token: str = Field(..., max_length=8192)
    #: Ticked before a Google or Apple sign-in that may create an account
    #: (§228). An account made without it is asked on its first screen.
    accept_terms: bool = False
    #: The invite code a waitlist link carried; see CredentialsRequest.
    referral_code: str = Field("", max_length=64)
    #: The raw nonce the client generated for this sign-in, if it used one.
    #: Sending it is what stops a captured token being replayed; the server
    #: accepts both the raw value and its SHA-256, because Apple is sent the
    #: hash and Google echoes the original.
    nonce: str = Field("", max_length=256)
    #: Sign in with Apple's one-time authorization code, sent beside the
    #: identity token by the iOS app. Exchanged once for a refresh token that
    #: is kept only so deleting the account can revoke it (5.1.1(v),
    #: `apple_tokens.py`). Optional: without it sign-in is unchanged.
    authorization_code: str = Field("", max_length=2048)
    want_token: bool = False


class ProfileRequest(BaseModel):
    """Account settings. Every field optional and `None` means "leave it" -
    an empty string means "remove it", which is a different request."""

    display_name: Optional[str] = Field(None, max_length=accounts_mod.MAX_DISPLAY_NAME)
    email: Optional[str] = Field(None, max_length=accounts_mod.MAX_EMAIL)
    phone: Optional[str] = Field(None, max_length=accounts_mod.MAX_PHONE * 2)
    #: `YYYY-MM-DD`, from the waitlist's profile (10.2 packet).
    birth_date: Optional[str] = Field(None, max_length=10)
    #: One of `accounts.GENDERS`, or "" to remove it (§411).
    gender: Optional[str] = Field(None, max_length=24)
    #: The listener said yes to "Is {date} right?" for a date under 13 - which
    #: then deletes the account (§411, decision 1).
    confirm_under_13: bool = False


class ActivationRequest(BaseModel):
    """The activation step (§411): date of birth required; the place and
    gender optional, `None` leaving what is there."""

    birth_date: str = Field(..., max_length=10)
    gender: Optional[str] = Field(None, max_length=24)
    city: Optional[str] = Field(None, max_length=80)
    region: Optional[str] = Field(None, max_length=80)
    country: Optional[str] = Field(None, max_length=80)
    confirm_under_13: bool = False


def _under_age_gate(user: str, birth_date: str, confirmed: bool, request: Request):
    """Decision 1 (§410): a date of birth under 13 is asked to be confirmed
    (409, `confirm`), then deletes the account and everything FAM holds about
    the listener. None when the date is not under 13; otherwise what the
    endpoint returns."""
    try:
        born = accounts_mod.clean_birth_date(birth_date)
    except accounts_mod.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not accounts_mod.under_age(born):
        return None
    if not confirmed:
        # The errors' own shape - `error`, a sentence every client shows -
        # with what to send back to confirm beside it.
        question = activation_mod.confirm_text(born)
        return JSONResponse({"error": question, "confirm": question,
                             "birth_date": born, "confirm_field": "confirm_under_13"},
                            status_code=409)
    removed = erase_listener(user)
    request.state.set_session = ""
    log.info("erased an under-13 listener at their date of birth: %s", removed)
    return {"ok": True, "deleted": True, "message": activation_mod.UNDER_AGE}


class NewPasswordRequest(BaseModel):
    """Setting a first password, for an account created with Google or Apple.
    `PasswordChangeRequest` cannot serve this: there is no current password to
    prove, and asking for one would lock those accounts out of ever having
    one."""

    new: str = Field(..., max_length=accounts_mod.MAX_PASSWORD)


class PasswordChangeRequest(BaseModel):
    current: str = Field(..., max_length=accounts_mod.MAX_PASSWORD)
    new: str = Field(..., max_length=accounts_mod.MAX_PASSWORD)


class ResetStartRequest(BaseModel):
    """"Forgot password?": the address to send a code to (§244)."""

    email: str = Field("", max_length=accounts_mod.MAX_EMAIL)


class ResetFinishRequest(BaseModel):
    """The emailed code and the password to set with it (§244)."""

    email: str = Field("", max_length=accounts_mod.MAX_EMAIL)
    code: str = Field("", max_length=16)
    new: str = Field(..., max_length=accounts_mod.MAX_PASSWORD)
    #: Native clients only; see CredentialsRequest.
    want_token: bool = False


@app.get("/api/auth/me")
async def auth_me(request: Request) -> dict:
    """Who the server thinks is asking. Cheap, and the only way to find out -
    the id is not in the page's reach, which is the point of the cookie."""
    listener = getattr(request.state, "listener", None)
    if listener is None:
        return {"user_id": "", "email": "", "authenticated": False,
                "waitlist": settings.waitlist, "home": settings.app_home_url}
    # The app asks this first on every open, so it is the earliest moment a
    # listener is known to be here: ask for a GPU now rather than at the tap
    # (§329). `/api/voice/wake` is the same for a return to the foreground.
    _wake_for(listener)
    # The wake needs the loop; the four store reads below do not (§761).
    return await run_in_threadpool(_auth_me_body, listener)


def _auth_me_body(listener) -> dict:
    return {**listener.as_dict(), "waitlist": settings.waitlist,
            "home": settings.app_home_url,
            # Whether the activation step is still to do (§411): read here,
            # because this is what every open asks first. An old client
            # ignores it and keeps working.
            "activation_needed": _activation_needed(listener),
            # Whether Settings offers "Set a password" or "Change password"
            # (§571): an account made with none - a §296 join, Google, Apple -
            # is offered the first one directly.
            "has_password": bool(listener.is_authenticated
                                 and _has_password(listener.user_id)),
            # Let in off the waitlist with the email alone (§606): the app's
            # first screen is "Set your password", before anything else.
            "password_needed": bool(listener.is_authenticated
                                    and _password_needed(listener.user_id)),
            # The free month somebody let off the waitlist may claim (§593),
            # drawn as a card on DailyFAM; absent for everyone else.
            "free_month": _free_month_offer(listener)}


def _free_month_offer(listener) -> Optional[dict]:
    """Never raises: a guest, or a store that fails, is offered nothing."""
    if listener is None or not listener.is_authenticated:
        return None
    try:
        return WAITLIST.claim_offer(listener.user_id)
    except Exception:  # noqa: BLE001 - the open must never fail over this
        log.exception("could not read the free month offer")
        return None


@app.post("/api/free-month/claim")
async def claim_free_month_in_app(request: Request) -> dict:
    """The card's Claim button (§593): the same claim as the emailed link,
    for the signed-in account, so neither app has to open a browser."""
    listener = getattr(request.state, "listener", None)
    if listener is None or not listener.is_authenticated:
        raise HTTPException(status_code=401, detail="Sign in to claim your free month.")
    offer = await asyncio.to_thread(WAITLIST.claim_for, listener.user_id)
    if offer is None:
        raise HTTPException(status_code=404,
                            detail="There is no free month to claim on this account.")
    return {"free_month": offer}


def _activation_needed(listener) -> bool:
    """Never raises: a guest, or a store that fails, is never asked."""
    if listener is None or not listener.is_authenticated:
        return False
    try:
        return activation_mod.needed(ACCOUNTS.account(listener.user_id),
                                     CONSENT.get(listener.user_id,
                                                 consent_mod.DEMOGRAPHICS))
    except Exception:  # noqa: BLE001 - the open never fails on this
        log.exception("could not read whether the activation step is needed")
        return False


def _wake_for(listener) -> bool:
    """Wake the remote voice for a listener who has just arrived, if they may play.

    myFAM and DailyFAM tiles are written before the tap, so a wake sent with
    the audio request has nothing to hide behind there and the listener waits
    out the whole cold start (§329). Only for an account that may play - a
    guest hears kept audio only (§154), and a waitlisted account is sent away.
    """
    if listener is None or not listener.is_authenticated or listener.status == "waitlisted":
        return False
    _wake_remote_voice()
    return True


@app.post("/api/voice/wake")
async def voice_wake(request: Request) -> dict:
    """The app came back to the foreground: start a GPU booting now (§329).

    A phone that leaves the app open in the background never reloads it, so
    `/api/auth/me` is not asked again; this is the open for that case. Costs
    no model call, never blocks, and `REMOTE_VOICE_WAKE_INTERVAL` keeps
    repeats from queueing jobs. `woke` says whether a wake was asked for, not
    whether a worker was cold.
    """
    _read_limit(request)
    return {"woke": _wake_for(getattr(request.state, "listener", None))}


def _one_identifier(req: CredentialsRequest) -> str:
    """Which of email or phone this *login* is using. Exactly one.

    Logging in is still a choice of one identifier - two would be two lookups
    with nothing to do when they disagree. Signing up is not: see
    `_signup_identity`.
    """
    if bool(req.email) == bool(req.phone):
        raise HTTPException(
            status_code=400,
            detail="Send either an email address or a phone number, not both.")
    return "email" if req.email else "phone"


def _signup_identity(req: CredentialsRequest) -> str:
    """Which identifiers a sign-up is carrying: "email", "phone" or "both".

    Sign-up asks for an address *and* a number and keeps both on one account,
    so "both" is the ordinary case rather than a contradiction. It was refused
    for as long as this endpoint shared `_one_identifier` with login, which
    meant filling in the number the form itself offered failed with a message
    about how the server stores things.
    """
    if not req.email and not req.phone:
        raise HTTPException(
            status_code=400,
            detail="Send an email address or a phone number.")
    if req.email and req.phone:
        return "both"
    return "email" if req.email else "phone"


def _maybe_token(request: Request, token: str, want_token: bool) -> dict:
    """The session token in the response body, but only if it was asked for.

    A native app has to be handed the token: it stores it in the Keychain and
    sends it as `Authorization: Bearer`, because iOS clears its cookie jar
    under conditions the app does not control.

    A browser must never ask. The cookie is set either way, and it is HttpOnly
    precisely so that page script cannot read it - a web client that requests
    the token has voluntarily undone that, and an XSS on that page can then
    take the session rather than merely borrow it. Which is why this is an
    explicit opt-in rather than something every response carries.
    """
    if not want_token:
        return {}
    return {"session_token": token, "expires_in": accounts_mod.SESSION_TTL}


def _signup_listener(request: Request) -> tuple[str, bool]:
    """The identity a sign-up attaches credentials to, and whether it is new.

    Normally the one this browser already carries, so a guest's session is
    claimed rather than replaced. **But an account belongs to its credentials,
    never to the device** (PROBLEMS.md §190): a browser signed in to one
    account - or still holding the session of one - must be able to create
    another. Refusing with "this listener already has an account" tied the
    second account to the machine the first was made on, which is what the
    owner hit joining the waitlist from a computer with two fresh addresses.
    So when the session's id already has an account, the new one gets a
    freshly minted id; `_signup_session` moves this browser onto it only once
    the sign-up has succeeded, so a refused address logs nobody out.
    """
    user = _require_listener(request)
    if not ACCOUNTS.account(user):
        return user, False
    return accounts_mod.new_listener_id(), True


def _signup_session(request: Request, user_id: str, fresh: bool,
                    want_token: bool) -> dict:
    """The session half of a successful sign-up, as `_maybe_token` returns it.

    A fresh id moves the browser onto it as a login does: a new session, and
    the one it replaces (the other account's, on this device) ended. The
    other account is untouched and its credentials still log in. Otherwise the
    current session stays: nothing about signing up should log out the tab
    that did it, and a native client is handed a token it can store.
    """
    token = _session_token(request)
    if fresh:
        old = token
        token, _ = ACCOUNTS.new_session(user_id)
        if old:
            ACCOUNTS.end_session(old)
        request.state.set_session = token
    elif want_token and not token:
        token, _ = ACCOUNTS.new_session(user_id)
        request.state.set_session = token
    return _maybe_token(request, token, want_token)


@app.post("/api/auth/signup")
async def auth_signup(req: CredentialsRequest, request: Request) -> dict:
    """Attach an account to the identity this listener already has.

    Not "create a user": they exist already, with a history and possibly mixes
    and echoes. Signing up claims that identity rather than starting a second
    one, which is why nothing has to be migrated.
    """
    _rate_limit(request)
    kind = _signup_identity(req)
    _require_terms(request, req.accept_terms)
    user, fresh = _signup_listener(request)
    try:
        # In a thread: scrypt is ~50 ms of CPU, and on the event loop that is
        # 50 ms in which no other listener is served (§241).
        if kind == "phone":
            listener = await asyncio.to_thread(
                ACCOUNTS.sign_up_phone, user, req.phone, req.password)
        else:
            listener = await asyncio.to_thread(
                ACCOUNTS.sign_up, user, req.email, req.password,
                phone=req.phone or "")
    except accounts_mod.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    listener = _admit_admin(listener)
    if req.accept_terms:
        _record_terms(request, listener.user_id)
    _waitlist_after_signup(listener.user_id, req.referral_code or "")
    # An invite link's sign-up off the waitlist (§735): its inviter too.
    _invite_after_signup(listener.user_id, req.referral_code or "")
    signed_up = listener
    listener = ACCOUNTS.listener_of(listener.user_id)
    if signed_up.has_account and not listener.has_account:
        # §721: once on CI the account a sign-up had just written read back
        # as missing (`test_a_phone_number_can_carry_an_account`), and nothing
        # was logged. Said with what each connection sees, so the next time
        # names its cause; the response is left as it is.
        log.error("signup: the account just written for %r read back as "
                  "missing - %s", signed_up.user_id,
                  json.dumps(ACCOUNTS.why_missing(signed_up.user_id), default=str))
    return {**listener.as_dict(), "admin": _allowed_admin(listener),
            **_signup_session(request, listener.user_id, fresh, req.want_token)}


@app.post("/api/auth/login")
async def auth_login(req: CredentialsRequest, request: Request) -> dict:
    """Verify credentials and move this browser onto that account's identity.

    A fresh session token is minted rather than the current one being
    repointed: reusing it would let a token captured before login keep working
    after it, which is the session-fixation bug.
    """
    _rate_limit(request)
    kind = _one_identifier(req)
    # Counted against the address, whoever is asking (§620): the pace above
    # follows the session, and a guesser does not keep one.
    tried = _auth_attempt(request, kind, req.email if kind == "email" else req.phone)
    try:
        # scrypt off the event loop, as at sign-up (§241).
        if kind == "email":
            listener = await asyncio.to_thread(ACCOUNTS.log_in, req.email, req.password)
        else:
            listener = await asyncio.to_thread(ACCOUNTS.log_in_phone, req.phone,
                                               req.password)
    except accounts_mod.NoPasswordYet as exc:
        # Let in off the waitlist with the email alone (§619, the owner
        # 16/11): the email is the way in, and the app's first screen sets
        # the password - no link, no inbox. Whatever was typed as a password
        # is ignored: there is none to check. Anyone else (still waiting,
        # Google/Apple, a phone) is told how *that* account gets in (§606).
        # Never an admin account (`FAM_ADMIN_ACCOUNTS`): the email alone
        # must not open /admin; an admin gets in by its link or Forgot password?.
        if (_one_identifier(req) == "email" and _password_needed(exc.user_id)
                and not _allowed_admin(ACCOUNTS.listener_of(exc.user_id))):
            listener = await asyncio.to_thread(ACCOUNTS.signed_in_by_email,
                                               exc.user_id)
        else:
            raise HTTPException(status_code=401,
                                detail=_no_password_words(exc.user_id)) from exc
    except accounts_mod.AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    _auth_passed(tried)
    listener = _admit_admin(listener)
    old = _session_token(request)
    token, _user_id = ACCOUNTS.new_session(listener.user_id)
    if old:
        # The anonymous session this client was carrying is finished with.
        ACCOUNTS.end_session(old)
    request.state.set_session = token
    return {**listener.as_dict(), "admin": _allowed_admin(listener),
            "password_needed": _password_needed(listener.user_id),
            **_maybe_token(request, token, req.want_token)}


@app.post("/api/auth/provider")
async def auth_provider(req: ProviderRequest, request: Request) -> dict:
    """Sign in with Google or Sign in with Apple.

    The app gets an identity token from the platform SDK and posts it here;
    `oauth.verify` checks the signature, issuer, audience and nonce against the
    provider's published keys. Signing in needs no code exchange and no client
    secret, because a native app needs neither - which removes the most common
    way this is built wrong. The one exchange is Apple's, after the sign-in has
    verified, and only to keep a token that account deletion can revoke
    (`apple_tokens.py`); its secret is made on the server, never in the app.

    The two failure modes are deliberately different status codes. 503 means
    *this server* cannot verify tokens for that provider - PyJWT is missing, or
    no audience is configured - and is an operator's problem with an operator's
    message. 401 means the token was checked and refused.
    """
    _rate_limit(request)
    provider = (req.provider or "").strip().lower()
    try:
        verified = oauth.verify(provider, req.id_token, req.nonce)
    except oauth.OAuthUnavailable as exc:
        log.error("provider sign-in unavailable: %s", exc)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except oauth.OAuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    try:
        listener, is_new = ACCOUNTS.sign_in_with(
            verified.provider, verified.subject, email=verified.email,
            display_name=verified.name,
            current_user_id=_require_listener(request))
    except accounts_mod.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if verified.provider == "apple" and req.authorization_code:
        # Never fails the sign-in: no token kept means only that deleting
        # this account cannot revoke the link, and /api/health counts it.
        refresh = await asyncio.to_thread(
            apple_tokens.exchange, req.authorization_code, verified.audience)
        ACCOUNTS.keep_provider_token("apple", verified.subject, refresh,
                                     verified.audience)
    if req.accept_terms:
        _record_terms(request, listener.user_id)
    if is_new:
        _waitlist_after_signup(listener.user_id, req.referral_code or "")
        listener = ACCOUNTS.listener_of(listener.user_id)

    old = _session_token(request)
    token, _user_id = ACCOUNTS.new_session(listener.user_id)
    if old:
        ACCOUNTS.end_session(old)
    request.state.set_session = token
    return {**listener.as_dict(), "is_new": is_new,
            # Said out loud rather than left for the client to work out from
            # the address: an Apple relay address forwards today and can be
            # switched off by its owner tomorrow, so nothing should promise to
            # reach somebody there.
            "private_relay": verified.is_private_relay,
            **_maybe_token(request, token, req.want_token)}


@app.post("/api/auth/logout")
async def auth_logout(request: Request) -> dict:
    """Drop the session. The next request mints a fresh anonymous one, so the
    app keeps working - as a different listener, with nothing of theirs."""
    _read_limit(request)
    ACCOUNTS.end_session(_session_token(request))
    request.state.set_session = ""
    return {"ok": True}


@app.post("/api/auth/password")
async def auth_password(req: PasswordChangeRequest, request: Request) -> dict:
    """Change it, and log every device out - including this one. A password
    change that leaves old sessions alive does not do what people believe."""
    _rate_limit(request)
    try:
        await asyncio.to_thread(ACCOUNTS.change_password,
                                _require_listener(request), req.current, req.new)
    except accounts_mod.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    request.state.set_session = ""
    return {"ok": True}


#: What a reset request answers, whether or not the address has an account
#: (§244): anything else would tell a stranger which addresses are registered.
RESET_SENT = ("If that address has a FAM account, a 6-digit code is on its way. "
              "It works for 15 minutes.")


@app.get("/api/auth/reset")
async def auth_reset_status(request: Request) -> dict:
    """Whether this server can send a reset code, and if not, why. The log-in
    screen draws "Forgot password?" only when it can (§244)."""
    _read_limit(request)
    return mail_mod.status()


@app.post("/api/auth/reset/start")
async def auth_reset_start(req: ResetStartRequest, request: Request) -> dict:
    """Email a one-time code to the account at this address (§244).

    The security is in where the code goes: only to the address already on
    the account, so changing somebody's password needs their inbox, not just
    their address. The answer is identical for an address with no account,
    and the mail is sent on its own thread so the time taken is identical
    too. Paced like the other auth endpoints, and the store caps codes per
    account (`accounts.RESET_MAX_CODES`).
    """
    _rate_limit(request)
    ready = mail_mod.status()
    if not ready["available"]:
        raise HTTPException(status_code=503, detail=ready["reason"])
    minted = ACCOUNTS.start_reset(req.email)
    if minted:
        _user_id, address, code = minted
        # Where to paste it, when this server knows its own address (§297):
        # the reset page every log-in links to.
        # From settings alone, never `_public_base(request)` (§620, as §304
        # did for the report alert): that reads the caller's own
        # `X-Forwarded-Host`, and whoever asks for somebody's code must not
        # choose the page FAM's email tells them to type it into.
        base = settings.public_base_url or settings.app_home_url
        where = (f"Paste it into the FAM reset password page: {base}/reset\n\n"
                 if base else "")
        mail_mod.send_later(
            address, f"{code} is your FAM code",
            f"Your FAM password reset code is {code}.\n\n" + where +
            f"It works for {accounts_mod.RESET_CODE_SECONDS // 60} minutes. "
            "If you did not ask to reset your password, ignore this email - "
            "nothing changes unless the code is used.\n")
    return {"ok": True, "message": RESET_SENT}


@app.post("/api/auth/reset/finish")
async def auth_reset_finish(req: ResetFinishRequest, request: Request) -> dict:
    """Set a new password with the emailed code, and sign this device in.

    Every other session on the account ends (`finish_reset`), as a password
    change does, and the address is told it happened - so a reset the owner
    did not make is not a silent one.
    """
    _rate_limit(request)
    try:
        listener = ACCOUNTS.finish_reset(req.email, req.code, req.new)
    except accounts_mod.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if listener.email:
        mail_mod.send_later(
            listener.email, "Your FAM password was changed",
            "The password on your FAM account was just reset with a code sent "
            "to this address, and every device was signed out.\n\n"
            "If that was not you, reset it again from the log-in screen now.\n")
    listener = _admit_admin(listener)
    old = _session_token(request)
    token, _user_id = ACCOUNTS.new_session(listener.user_id)
    if old:
        ACCOUNTS.end_session(old)
    request.state.set_session = token
    return {**listener.as_dict(), "admin": _allowed_admin(listener),
            **_maybe_token(request, token, req.want_token)}


@app.post("/api/auth/password/set")
async def auth_password_set(req: NewPasswordRequest, request: Request) -> dict:
    """Add a first password to an account that signed up with Google or Apple.

    Its own endpoint rather than a branch inside the change-password one,
    because the two have different preconditions: that one proves the current
    password, and this one is reachable exactly when there is none to prove.
    Merging them would mean a request that omits `current` is sometimes a
    legitimate first set and sometimes an attempt to skip the check.
    """
    _rate_limit(request)
    user = _require_account(request)
    try:
        await asyncio.to_thread(ACCOUNTS.set_password, user, req.new)
    except accounts_mod.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # Told, as a reset is (§571): a password set by somebody holding this
    # session is not a silent one. Only where mail can be sent.
    account = ACCOUNTS.account(user) or {}
    if account.get("email") and mail_mod.status().get("available"):
        mail_mod.send_later(
            account["email"], "A password was set on your FAM account",
            "A password was just set on your FAM account, so you can now sign "
            "in with this address and that password on any device.\n\n"
            "If that was not you, reset it from the log-in screen now.\n")
    return {"ok": True}


# ---------------- The invite door (§735) ----------------
#
# Flow 06 of the owner's Round 2 deck: an invite link opens on the person
# who sent it, and joining by it makes the two friends.

def _invite_after_signup(user_id: str, code: str) -> None:
    """An invite link's half of a new account that is *not* on the waitlist
    (§735, flow 06): who invited them is set once and the two are made
    friends, as `_waitlist_after_signup` does for an account on the line
    (which it has already done when this one is waitlisted). No Viral Loops:
    that is the waitlist's. Never raises - the account already exists."""
    if not code:
        return
    try:
        if WAITLIST.status_of(user_id) == waitlist_mod.WAITLISTED:
            return
        joined = WAITLIST.join(user_id, code,
                               referrals_per_hour=settings.waitlist_referrals_per_hour)
        inviter = joined.get("referrer") or ""
        if inviter:
            for a, b in ((user_id, inviter), (inviter, user_id)):
                try:
                    SOCIAL.follow(a, b, via="invite")
                except social_mod.SocialError:
                    log.exception("could not make invite friends %r -> %r", a, b)
    except Exception:  # noqa: BLE001 - the sign-up already succeeded
        log.exception("invite bookkeeping failed for %r", user_id)


#: How many of an inviter's topics the invite door shows (flow 06).
INVITE_TOPICS = 6


def _known_subject(topic: str) -> str:
    """A followed topic as FAM names it, if it is one FAM offers: a
    catalogue id by its label, a follow-tree subject as it is; "" for
    anything typed (§735). What the invite door and "Popular on FAM" may
    show strangers - a typed topic can name a person or a private thing."""
    item = topics_mod.CATALOGUE_BY_ID.get(str(topic or ""))
    if item is not None:
        return content_filter.scrub(item.label)
    label = str(topic or "").strip()
    if label and topics_mod.follow_node(label):
        return content_filter.scrub(label)
    by_label = {i.label.lower(): i.label for i in topics_mod.INTEREST_CATALOGUE}
    return content_filter.scrub(by_label.get(label.lower(), ""))


def _invite_link(request: Request, code: str) -> str:
    """Where an invite sends somebody (§735): the waitlist's referral link
    while the gate is on - nobody new gets into the app then - and the app's
    own invite door once it is off. Never relative: it is pasted elsewhere."""
    if settings.waitlist:
        return _referral_link(request, code)
    base = _public_base(request) or settings.app_home_url
    return f"{base}{APP_PATH}?invite={code}"


@app.get("/api/invite")
async def invite_mine(request: Request) -> dict:
    """This member's invite link, minted on first ask (§735): the share
    sheet's link on the Friends page, gate on or off."""
    _read_limit(request)
    account = _require_account(request)
    code = WAITLIST.ensure_code(account)
    return {"code": code, "link": _invite_link(request, code)}


@app.get("/api/invite/{code}")
async def invite_door(code: str, request: Request) -> dict:
    """Who an invite link is from (§735, flow 06's "Sarah saved you a
    seat"): their name, handle and face, and the topics their own profile
    shows - what they chose to publish, never what they listened to - so the
    person invited starts with them. **Topics only while the inviter is not
    in private mode**: an invite is their own act, addressed to the person
    they sent it to, but private mode keeps their interests to followers
    (rule `private-mode`). A code that names nobody, or somebody blocked,
    suspended or gone, is a 404 and the app opens its ordinary front door."""
    _read_limit(request)
    inviter = WAITLIST.user_for_code(code[:64])
    me = _listener(request)
    if (not inviter or inviter == me or MODERATION.is_suspended(inviter)
            or (me and MODERATION.is_apart(me, inviter))
            or not ACCOUNTS.account(inviter)):
        raise HTTPException(status_code=404, detail="That invite has expired.")
    person = SOCIAL.person(inviter)
    prefs = PREFS.get(inviter)
    topics: list = []
    if not prefs.private_mode:
        seen: set = set()
        # Only subjects FAM offers (the catalogue, the follow tree): never
        # anything they typed, which their own profile does not publish.
        for raw in prefs.topics:
            label = _known_subject(raw)
            if label and label.lower() not in seen:
                seen.add(label.lower())
                topics.append(label)
            if len(topics) >= INVITE_TOPICS:
                break
    return {"name": person.get("name") or "", "handle": person.get("handle") or "",
            "avatar": person.get("avatar") or "", "topics": topics,
            "code": waitlist_mod.clean_code(code)}


@app.get("/api/account")
async def account_read(request: Request) -> dict:
    """Everything the settings screen shows: who you are, how you get in,
    what tier you are on, and where else you are signed in."""
    _read_limit(request)
    user = _require_account(request)
    account = ACCOUNTS.account(user) or {}
    tier_name = entitlements.normalise(account.get("plan", "free"))
    return {
        "user_id": user,
        "email": account.get("email", ""),
        "phone": account.get("phone", ""),
        "display_name": account.get("display_name", ""),
        # The activation step's answers (§411): theirs, to them only.
        "birth_date": account.get("birth_date", ""),
        "gender": account.get("gender", ""),
        "counted": CONSENT.given(user, consent_mod.DEMOGRAPHICS),
        "created": account.get("created", 0),
        "identities": ACCOUNTS.identities_for(user),
        "has_password": bool(ACCOUNTS.account(user) and _has_password(user)),
        "password_needed": _password_needed(user),
        "sessions": ACCOUNTS.sessions_for(user, _session_token(request)),
        "entitlements": entitlements.describe(tier_name),
        # Said here as well as on /api/entitlements because a settings screen
        # that shows a plan without showing what is left of it invites the
        # question it cannot answer.
        "usage": _quota_snapshot(user, tier_name),
    }


@app.post("/api/account")
async def account_update(req: ProfileRequest, request: Request) -> dict:
    """Change the account's own details. Not preferences - those are
    `/api/preferences`, they are not credentials, and they work without an
    account at all."""
    _rate_limit(request)
    user = _require_account(request)
    if req.birth_date == "":
        # Once in the app, a date of birth is corrected, never removed
        # (§411): it is what keeps FAM 13 and over.
        held = ACCOUNTS.account(user) or {}
        if held.get("birth_date") and held.get("status") != "waitlisted":
            raise HTTPException(status_code=400, detail=(
                "Your date of birth can be corrected, but not removed."))
    if req.birth_date:
        # A correction under 13 follows decision 1, wherever it is made -
        # Settings, or the waitlist's profile (§411).
        gone = _under_age_gate(user, req.birth_date, req.confirm_under_13, request)
        if gone is not None:
            return gone
    held_before = (ACCOUNTS.account(user) or {}) if req.email is not None else {}
    before = held_before.get("email", "")
    try:
        account = ACCOUNTS.update_profile(
            user, display_name=req.display_name,
            email=req.email, phone=req.phone, birth_date=req.birth_date,
            gender=req.gender)
    except accounts_mod.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _tell_old_address(before, account.get("email", ""), user,
                      float(held_before.get("created") or 0))
    return account


#: An address is told its account's email changed only when the account is at
#: least this old, once a day for one account, and no more than this many
#: times an hour for the whole server (§620, second pass). The notice goes to
#: an address nobody has verified, so without these it was a way to have FAM
#: email anybody: join with their address, change it, and they are written to
#: - twenty a minute from one account, and accounts are free. A takeover is
#: of an account somebody has had for a while; a throwaway is new.
ADDRESS_NOTICE_MIN_AGE = 24 * 3600.0
ADDRESS_NOTICE_PER_HOUR = 30
_address_noticed: dict[str, float] = {}
_address_notices: deque = deque()


def _may_tell_old_address(user: str, created: float) -> bool:
    now = time.time()
    if not created or now - created < ADDRESS_NOTICE_MIN_AGE:
        return False
    if now - _address_noticed.get(user, 0.0) < 86400:
        return False
    while _address_notices and now - _address_notices[0] > 3600:
        _address_notices.popleft()
    if len(_address_notices) >= ADDRESS_NOTICE_PER_HOUR:
        log.warning("email-change notices: over %d this hour; one was not sent",
                    ADDRESS_NOTICE_PER_HOUR)
        return False
    if len(_address_noticed) > 20_000:
        _address_noticed.clear()
    _address_noticed[user] = now
    _address_notices.append(now)
    return True


def _tell_old_address(before: str, after: str, user: str = "",
                      created: float = 0.0) -> None:
    """Tell the address an account just left that it was changed (§620).

    A reset code goes to the account's address, so whoever changes the
    address - with no more than a signed-in browser, since the change asks
    for no password - is who the next code goes to. The address it left is
    told, as a reset and a first password are (§244, §571): it used to be
    told nothing. Only where mail can be sent; never fails the change.
    """
    if not before or before == after:
        return
    try:
        if not mail_mod.status().get("available"):
            return
        if not _may_tell_old_address(user, created):
            return
        contact = (f" or write to {settings.support_email}"
                   if settings.support_email else "")
        mail_mod.send_later(
            before, "The email on your FAM account was changed",
            "The email address on your FAM account was just changed"
            + (f" to {after}" if after else " (it was removed)") + ".\n\n"
            "From now on a password reset code goes to the new address, "
            "not this one.\n\n"
            "If that was not you, somebody else has been in your account: "
            f"reply to this email{contact} and we will put it right.\n")
    except Exception:  # noqa: BLE001 - the change already happened
        log.exception("could not tell an old address its account's email changed")


@app.get("/api/activation")
async def activation_read(request: Request) -> dict:
    """The activation step (§411): whether it is needed, and what its screen
    draws - the help lines, the gender choices, the counting notice - filled
    with what the account already holds."""
    _read_limit(request)
    user = _require_account(request)
    account = ACCOUNTS.account(user) or {}
    return activation_mod.state(account, PREFS.get(user).location.as_dict(),
                                CONSENT.get(user, consent_mod.DEMOGRAPHICS))


@app.post("/api/activation")
async def activation_write(req: ActivationRequest, request: Request) -> dict:
    """Finish the activation step (§411): the date of birth (required; under
    13 asked to be confirmed, then the account deleted), the place and gender
    (optional), and - the screen having shown the notice - a yes to being
    counted, which Settings can turn off (decision 2)."""
    _rate_limit(request)
    user = _require_account(request)
    # Required here, and corrected, never removed (§411, §417): an empty
    # date would erase the one kept and record a yes with no date.
    if not (req.birth_date or "").strip():
        raise HTTPException(status_code=400, detail="Your date of birth is needed.")
    gone = _under_age_gate(user, req.birth_date, req.confirm_under_13, request)
    if gone is not None:
        return gone
    city, region, country = req.city, req.region, req.country
    if city and "," in city and region is None and country is None:
        # The screen's one box: "Exton, PA" or "Exton, PA, United States"
        # (§414), split the way a typed place is everywhere (`places`).
        import places as places_mod

        city, region, country = places_mod.split_name(city)
    try:
        ACCOUNTS.update_profile(user, birth_date=req.birth_date, gender=req.gender)
        if any(v is not None for v in (city, region, country)):
            PREFS.save(user, city=city, region=region, country=country)
    except (accounts_mod.AuthError, prefs_mod.PreferenceError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # Counted by default: a yes is recorded the first time only, so finishing
    # the step again (a new device) never undoes a no from Settings.
    if CONSENT.get(user, consent_mod.DEMOGRAPHICS) is None:
        CONSENT.record(user, True, scope=consent_mod.DEMOGRAPHICS,
                       version=consent_mod.DEMOGRAPHICS_VERSION,
                       client=request.headers.get(client_versions.HEADER, ""))
    account = ACCOUNTS.account(user) or {}
    return activation_mod.state(account, PREFS.get(user).location.as_dict(),
                                CONSENT.get(user, consent_mod.DEMOGRAPHICS))


@app.delete("/api/account")
async def account_delete(request: Request) -> dict:
    """Delete the account and everything FAM holds about this listener.

    Required of any app that offers account creation (App Store guideline
    5.1.1(v)), and it has to be reachable *in the app* rather than through a
    support address - which is why it is an endpoint and not a mailbox.

    `erase_listener` says exactly what is removed, what is anonymised and what
    is deliberately untouched. The session is dropped afterwards, so the next
    request mints a fresh anonymous listener and the app keeps working.
    """
    _rate_limit(request)
    user = _require_account(request)
    removed = erase_listener(user)
    request.state.set_session = ""
    log.info("erased listener %r: %s", user, removed)
    return {"ok": True, "removed": removed}


@app.post("/api/account/signout-everywhere")
async def account_signout_everywhere(request: Request) -> dict:
    """Drop every other session, keeping this one.

    The thing somebody reaches for when they think a device is lost, and it is
    the reason `sessions_for` reports a count without reporting tokens.
    """
    _rate_limit(request)
    ended = ACCOUNTS.end_other_sessions(_require_account(request),
                                        _session_token(request))
    return {"ok": True, "ended": ended}


@app.delete("/api/account/identity")
async def account_unlink(request: Request,
                         provider: str = Query(..., max_length=16)) -> dict:
    """Remove one sign-in route, unless it is the only way in."""
    _rate_limit(request)
    me = _require_account(request)
    provider = provider.strip().lower()
    tokens = ACCOUNTS.provider_tokens(me, provider) if provider == "apple" else []
    try:
        removed = ACCOUNTS.unlink_identity(me, provider)
    except accounts_mod.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if removed and tokens:
        apple_tokens.revoke_later(tokens)
    return {"ok": bool(removed), "removed": removed}


#: The most one "Follow all" follows (§669) - a group is smaller, and a
#: contacts list past this is followed in a second tap.
FOLLOW_ALL_MAX = 50
#: The most follows one account makes in an hour through Follow all (§674):
#: a person following their contacts and a group is well under it; a script
#: following everybody it can find is not.
FOLLOW_ALL_PER_HOUR = 200


class FollowRequest(BaseModel):
    """Who to follow. By handle from a search, or by the id a search returned -
    never by a listener id the client made up, which is why both come from
    somewhere the server produced."""

    handle: str = Field("", max_length=social_mod.MAX_HANDLE + 1)
    user_id: str = Field("", max_length=64)
    # Where the Follow was tapped (§669), one of `social.FOLLOW_VIA`;
    # anything else is kept as "". Never who - only which door.
    via: str = Field("", max_length=32)


class SendMessageRequest(BaseModel):
    to: str = Field(..., max_length=64)
    text: str = Field("", max_length=messages_mod.MAX_TEXT)
    #: An episode share carries the question and the length, which is the
    #: script cache's key - so the recipient's play is a cache hit and the
    #: share cost one row.
    query: str = Field("", max_length=messages_mod.MAX_QUERY)
    minutes: Minutes = Field(0, ge=0, le=60)
    title: str = Field("", max_length=messages_mod.MAX_TITLE)
    #: A reply to, or a like on, a friend's vibe (§282): the episode rides
    #: along so the message names the vibe it answers, but nothing was
    #: shared - so it is not a "share" taste signal.
    reply: bool = False
    #: Which episode the sender heard (`X-FAM-Episode`, §288), so the
    #: recipient replays that one. '' from an older client: the server then
    #: names the episode kept under the question, if there is one.
    episode: str = Field("", max_length=messages_mod.MAX_EPISODE)


class SaveRequest(BaseModel):
    query: str = Field(..., max_length=saved_mod.MAX_QUERY)
    minutes: Minutes = Field(DEFAULT_MINUTES, ge=0, le=60)
    title: str = Field("", max_length=saved_mod.MAX_TITLE)
    source: str = Field("", max_length=40)
    folder_id: str = Field("", max_length=64)
    #: Which episode (§612): `X-FAM-Episode`, so Saved for Later replays it.
    episode: str = Field("", max_length=80)


class FolderRequest(BaseModel):
    name: str = Field(..., max_length=saved_mod.MAX_NAME)
    #: Which shelf: "saved" (Save for Later, the default) or "vibe" (My Vibes).
    kind: str = Field("saved", max_length=8)


class MoveRequest(BaseModel):
    folder_id: str = Field("", max_length=64)


class ShareRequest(BaseModel):
    query: str = Field(..., max_length=sharing.MAX_QUERY)
    minutes: Minutes = Field(DEFAULT_MINUTES, ge=0, le=60)
    title: str = Field("", max_length=sharing.MAX_TITLE)
    #: Which episode (§612): `X-FAM-Episode`, as a message carries it.
    episode: str = Field("", max_length=80)


# --- friends --------------------------------------------------------------

def _in_graph(me: str, other: str) -> bool:
    """Whether either of these two follows the other."""
    return bool(me and other and (SOCIAL.is_following(me, other)
                                  or SOCIAL.is_following(other, me)))


def _mutual(me: str, other: str) -> bool:
    """Friends: each follows the other (`op-follow-graph`)."""
    return bool(me and other and me != other
                and SOCIAL.is_following(me, other) and SOCIAL.is_following(other, me))


def _follows(me: str, other: str) -> bool:
    """Whether `other`'s vibes and interests are open to `me` (§638): since
    friend requests (§747) that is being friends - a follow not followed
    back is a request, and a request opens nothing until it is accepted."""
    return _mutual(me, other)


def _mix_shown_to(mix, viewer: str, private: Optional[set] = None) -> bool:
    """Whether a public mix may be shown to `viewer` (§697, the owner
    11.26: "make my topics public (but only visible to someone who follows
    if someone is on private mode in settings)").

    Every public mix is, but one: the mix made from a listener's followed
    topics (`mixes.FROM_FOLLOWS`) is what they follow, written down, and
    while its owner is in private mode it is for the people who follow them
    - the door a profile's interests already have (`rule:private-mode`).
    `private` is `PREFS.private_among` already read for a page of mixes;
    without it the one owner is asked. **Fails closed**, as that read does.
    """
    if mix is None:
        return False
    if getattr(mix, "source_id", "") != mixes_mod.FROM_FOLLOWS:
        return True
    if viewer and viewer == mix.user_id:
        return True
    if private is None:
        private = PREFS.private_among([mix.user_id])
    return mix.user_id not in private or _follows(viewer, mix.user_id)


def _mixes_shown_to(found, viewer: str) -> list:
    """`found` without the mixes `viewer` may not see, in one read."""
    found = list(found)
    owners = [m.user_id for m in found
              if getattr(m, "source_id", "") == mixes_mod.FROM_FOLLOWS]
    private = PREFS.private_among(owners) if owners else set()
    return [m for m in found if _mix_shown_to(m, viewer, private)]


def _public_mix_for(mix_id: str, viewer: str = ""):
    """`MIXES.get_public` for somebody: None for a mix they may not see,
    which is the answer for one that does not exist."""
    mix = MIXES.get_public(mix_id, viewer=viewer)
    return mix if _mix_shown_to(mix, viewer) else None


def _listening_shown(user_ids) -> list[str]:
    """These listeners, without anybody in private mode (§638): the ones
    whose plays may be shown to another person - a face on a card, a place
    on the friends rail. Order kept. One read for all of them."""
    ids = [u for u in user_ids if u]
    private = PREFS.private_among(ids)
    return [u for u in ids if u not in private]


def _reachable(me: str, other: str) -> bool:
    """Whether `me` may find or open `other` (WAITLIST.md §4).

    A waitlisted account is out of discovery - search, handle lookup, follow by
    handle - until it is let in, enforced here rather than in the interface.
    The exception is a friendship that already exists: people already in each
    other's graph keep seeing each other whatever either one's status.
    """
    # A block, either way, and a suspension end reaching somebody whatever
    # the waitlist says (`moderation.py`).
    if MODERATION.is_apart(me, other) or MODERATION.is_suspended(other):
        return False
    if not settings.waitlist:
        # Launch: everybody is findable again, whatever their row still says.
        return True
    if other not in WAITLIST.waitlisted_among([other]):
        return True
    return _in_graph(me, other)


def _without_apart(me: str, people: list[dict], key: str = "user_id") -> list[dict]:
    """`people` without anybody `me` blocked, who blocked `me`, or who was
    suspended (`moderation.py`): to each of them the other is not there."""
    apart = MODERATION.apart(me)
    return [p for p in people if p.get(key) not in apart] if apart else people


SUSPENDED = ("Your account can't post right now because of a report we "
             "upheld. You can still listen.")


def _require_can_post(user: str) -> None:
    """A suspended account keeps listening and posts nothing that reaches
    anybody (`moderation.py`)."""
    if MODERATION.is_suspended(user):
        raise HTTPException(status_code=403, detail=SUSPENDED)


def _episode_target(query: str, minutes) -> str:
    """The moderation key for an episode, from the question as the cache
    matches it (`normalize_query`), so a report filed with what the listener
    typed and a cache row stored lower-cased name the same episode (§226)."""
    return moderation_mod.episode_target(normalize_query(query or ""), as_minutes(minutes))


def _episode_removed(viewer: str, query: str, minutes) -> bool:
    """Whether a reviewer took this episode down, or this listener reported it."""
    target = _episode_target(query, minutes)
    return (target in MODERATION.hidden_episodes()
            or target in MODERATION.reported_by(viewer, "episode"))


def _episode_author(query: str, minutes: int) -> str:
    """Who searched this episode, from the shared cache's provenance, or ""."""
    store = SCRIPT_CACHE if SCRIPT_CACHE is not None else build_cache()
    if store is None:
        return ""
    norm = normalize_query(query)
    try:
        for entry in store.recent(TRENDING_SEARCHES_SCAN, origin="search"):
            if (normalize_query(entry.get("query") or "") == norm
                    and as_minutes(entry.get("minutes") or 0) == as_minutes(minutes)):
                return entry.get("author") or ""
    except Exception:  # noqa: BLE001 - a report is kept without an author
        log.exception("could not read an episode's author for a report")
    return ""


def _drop_removed(viewer: str, topics: list[dict], minutes: int) -> list[dict]:
    """A rail's tiles without any episode a reviewer took down or this
    listener reported (§226) - the crowd rails replay other people's
    searched episodes too, not only Explore. The two sets are read once per
    rail, not once per tile."""
    gone = MODERATION.hidden_episodes() | MODERATION.reported_by(viewer, "episode")
    if not gone:
        return topics
    return [t for t in topics
            if _episode_target(t.get("query") or "", t.get("minutes") or minutes) not in gone]


def _visible_episodes(viewer: str, entries: list[dict]) -> list[dict]:
    """Cached episodes as another listener's shelf shows them: none a reviewer
    took down, none this listener reported, and none searched by somebody
    blocked either way or suspended (`moderation.py`)."""
    hidden = MODERATION.hidden_episodes() | MODERATION.reported_by(viewer, "episode")
    apart = MODERATION.apart(viewer)
    if not hidden and not apart:
        return entries
    return [e for e in entries
            if (e.get("author") or "") not in apart
            and _episode_target(e.get("query") or "", e.get("minutes") or 0) not in hidden]


def _mark_waitlisted(people: list[dict]) -> list[dict]:
    """Label who is still on the waitlist, for "Still on the waitlist"."""
    waiting = (WAITLIST.waitlisted_among(p["user_id"] for p in people)
               if settings.waitlist else set())
    for person in people:
        person["waitlisted"] = person["user_id"] in waiting
    return people


@app.get("/api/friends")
@off_the_loop
def friends_read(request: Request) -> dict:
    """Who this listener follows, who follows them, and who does both.

    Mutuals are derived rather than stored, and so are friend requests
    (§747): a follow not followed back is one, so there is no second state
    machine and no way for the two directions to disagree.
    """
    _read_limit(request)
    user = _require_account(request)
    return {
        "following": _mark_waitlisted(_without_apart(user, SOCIAL.following(user))),
        "followers": _mark_waitlisted(_without_apart(user, SOCIAL.followers(user))),
        "friends": _mark_waitlisted(_without_apart(user, SOCIAL.friends(user))),
        "counts": SOCIAL.follow_counts(user),
        # Who followed since this listener last looked. Read here rather than
        # from an endpoint of its own because the interface asks this question
        # at the same moment it asks the others, and a badge is not worth a
        # second round trip.
        "new_followers": _without_apart(user, SOCIAL.new_followers(user)),
        # The subset the popup may still raise: never shown to this listener
        # before (§142). A follower announced once is not announced again on
        # the next open of the app.
        "announce": _without_apart(user, SOCIAL.new_followers(user, unannounced=True)),
        # Friend requests (§747): waiting on this listener, newest first,
        # and the ones they sent that are still unanswered.
        "requests": _mark_waitlisted(_without_apart(user, SOCIAL.requests_to(user))),
        "requested": _mark_waitlisted(_without_apart(user, SOCIAL.requests_from(user))),
    }


class FriendRequestAnswer(BaseModel):
    """Who a request is from (or, for Remove friend, who the friend is): an
    id the server gave out on the Friends page, or a handle."""
    user_id: str = Field("", max_length=64)
    handle: str = Field("", max_length=social_mod.MAX_HANDLE + 1)


def _answer_target(user: str, req: FriendRequestAnswer) -> str:
    target = req.user_id or (_person_by_handle(req.handle) if req.handle else "")
    if not target or target == user:
        raise HTTPException(status_code=404, detail="No listener by that handle.")
    return target


@app.post("/api/friends/requests/accept")
async def friend_request_accept(req: FriendRequestAnswer, request: Request) -> dict:
    """Confirm a friend request (§747): following back makes you friends."""
    _rate_limit(request)
    user = _require_account(request)
    _require_can_post(user)
    target = _answer_target(user, req)
    if not _reachable(user, target):
        raise HTTPException(status_code=404, detail="No listener by that handle.")
    if not SOCIAL.accept_request(user, target):
        raise HTTPException(status_code=404, detail="That request is no longer there.")
    return {"ok": True, "relation": SOCIAL.relation(user, target),
            "counts": SOCIAL.follow_counts(user)}


@app.post("/api/friends/requests/decline")
async def friend_request_decline(req: FriendRequestAnswer, request: Request) -> dict:
    """Delete a friend request (§747): it goes, and leaves nothing pending."""
    _rate_limit(request)
    user = _require_account(request)
    target = _answer_target(user, req)
    return {"ok": SOCIAL.decline_request(user, target),
            "counts": SOCIAL.follow_counts(user)}


@app.post("/api/friends/remove")
async def friend_remove(req: FriendRequestAnswer, request: Request) -> dict:
    """Remove a friend (§747): neither follows the other afterwards."""
    _rate_limit(request)
    user = _require_account(request)
    target = _answer_target(user, req)
    return {"ok": bool(SOCIAL.unfriend(user, target)),
            "counts": SOCIAL.follow_counts(user)}


class AnnouncedRequest(BaseModel):
    user_id: str = Field(..., max_length=64)


@app.post("/api/friends/announced")
async def friends_announced(req: AnnouncedRequest, request: Request) -> dict:
    """The "started following you" popup or banner for this person was shown.

    Once, and never again (§142): it used to be remembered in page memory, so
    reopening the app raised the latest follower's popup every time.
    """
    _read_limit(request)
    SOCIAL.mark_announced(_require_account(request), req.user_id)
    return {"ok": True}


@app.post("/api/friends/seen")
async def friends_seen(request: Request) -> dict:
    """They opened the Friends tab, so nobody is new any more.

    Deliberately *not* done when the follower popup is drawn: a badge that
    cleared itself the moment a popup appeared would be a count nobody ever
    got to read.
    """
    _read_limit(request)
    SOCIAL.mark_followers_seen(_require_account(request))
    return {"ok": True}


@app.get("/api/person")
async def person_profile(request: Request,
                         handle: str = Query("", max_length=social_mod.MAX_HANDLE + 1),
                         user_id: str = Query("", max_length=64)) -> dict:
    """Another listener's profile: **only what they have chosen to publish.**

    The rule this endpoint exists under, and the reason it did not exist
    before: what somebody has listened to is theirs. There is no play count
    here, no completion total, no subjects inferred from behaviour and no
    history. Four things come back, and each one is something the person
    actively decided to show:

    * **public mixes** - a new mix is public by default, and one its owner
      switched to private never appears here;
    * **vibes** - a vibe *is* the act of showing somebody an episode, so a
      list of them is a list of things they chose to publish;
    * **interests they have not hidden** - declared in the first run or in
      Settings, minus anything they turned off in Edit profile;
    * **the place they gave** - city, state, country as typed, under their
      name (10.7 packet); a profile with none shows none.

    The standing between the two of you comes from the follow graph, which
    both sides can already see.
    """
    _read_limit(request)
    me = _listener(request)
    target = ""
    if user_id:
        # Only somebody already in this listener's graph, by id. An id is
        # guessable in a way a handle search is not, and the graph is the
        # boundary: you may look at people you or they have followed.
        known = {p["user_id"] for p in
                 SOCIAL.following(me) + SOCIAL.followers(me)} if me else set()
        target = user_id if user_id in known else ""
    if not target and handle:
        target = _person_by_handle(handle)
        if target == me:
            target = ""
        if target and not _reachable(me, target):
            target = ""
    # Blocked either way, or suspended: to this listener they are not there.
    if target and (MODERATION.is_apart(me, target) or MODERATION.is_suspended(target)):
        target = ""
    if not target:
        raise HTTPException(status_code=404, detail="No listener by that handle.")

    person = SOCIAL.person(target)
    prefs = PREFS.get(target)
    # What they pinned, if they pinned anything, and otherwise what they
    # declared minus what they hid. Capped at the same four their own page
    # draws.
    #
    # **Deliberately not the ranked list their own profile now shows.** That
    # ranking is read off what they have listened to, and the rule this whole
    # endpoint exists under is that what somebody has listened to is theirs:
    # a pill row inferred from behaviour would publish exactly the thing the
    # docstring above promises is never here, in a form that reads as a
    # statement they made. A pin is a statement they made. A declared interest
    # is a statement they made. Neither of those is their history.
    #
    # So somebody's own page can be up to date with their listening while
    # their public one stays a matter of record, and the editor on the profile
    # is how the first becomes the second - which is what pinning is for.
    pinned = list(prefs.profile_interests)
    if pinned:
        shown = topics_mod.profile_interests(
            topics_mod.ranked_interests(EVENTS, target, chosen=prefs.interests,
                                        chosen_topics=prefs.topics),
            pinned=pinned, hidden=prefs.hidden_interests)[0]
    else:
        shown = [{"id": tag, "label": topics_mod.TAG_LABELS[tag], "kind": "facet"}
                 for tag in topics_mod.facets_only(prefs.public_interests)
                 ][:topics_mod.PROFILE_INTEREST_SLOTS]
    # **Vibes and interests are for the people who follow them** (§638, the
    # owner's direction): somebody who does not follow gets the page - name,
    # face, place, numbers, public mixes - with both lists empty and
    # `locked` saying why, so the client can say "Follow to see" rather than
    # draw a page that reads as somebody who has vibed nothing.
    locked = not _follows(me, target)
    if locked:
        shown = []
    interests = [row["id"] for row in shown]
    added_mixes = MIXES.added_from(me) if me and _has_account(request) else set()
    return {
        # Deliberately no `user_id`: this response is drawn, not acted on, and
        # the follow buttons on that screen already have the id they need from
        # the graph. A listener id the client did not need is a listener id
        # that can be sent back.
        "name": person["name"],
        "handle": person["handle"],
        "avatar": person["avatar"],
        # The E beside a name that swears (§224): marked, never refused.
        "explicit": person.get("explicit", False),
        "joined": person["joined"],
        # With the (+) state each needs: whether this listener has already
        # added it to their own DailyFAM, and whether it is theirs.
        # Each mix and vibe wears the picture the player would draw, so a
        # friend's page is the same grid of tiles as your own (§345).
        "mixes": [dict(_public_mix(m, me, added_mixes), thumb=_mix_picture(m))
                  for m in _mixes_shown_to(MIXES.public_for_user(target), me)],
        # Each vibe carries its subject, read off its own words - the same
        # label a shared episode's chat preview uses.
        # Every vibe, for good (the owner's direction after §161): the 24
        # hours are how long a vibe is a *story* on somebody's face, never
        # how long it stays on their profile.
        "vibes": [dict(e.as_dict(person["name"], person["handle"]),
                       topic=_topic_label(e.query, e.title),
                       thumb=_picture_url(e.query, e.title, e.minutes),
                       logos=_episode_logos(e.query, e.title, e.minutes))
                  for e in ([] if locked else
                            SOCIAL.echoes_by(target, limit=12, viewer=me))],
        "vibe_count": len(SOCIAL.echoes_by(target, limit=200, viewer=me)),
        "interests": interests,
        "interest_labels": [row["label"] for row in shown],
        # Beside each label, its league's mark or its team's approved logo
        # ("" for neither), in the same order (§830).
        "interest_logos": [_interest_logo(row["label"]) for row in shown],
        # Where they said they are, under their name (10.7 packet, the
        # owner): a place they put on their profile is something they chose
        # to show, as typed - city, state, country, whichever they gave.
        "location": prefs.location.label,
        # True when this listener does not follow them, so `vibes` and
        # `interests` above are withheld rather than empty (§638).
        "locked": locked,
        # The button between you (§747): "friends", "requested" (yours,
        # unanswered), "requested_you" (theirs, waiting on you) or "".
        "relation": SOCIAL.relation(me, target) if me else "",
        # Whether they are in private mode: the page says so (§638).
        "private": prefs.private_mode,
        # The "FAM Ambassador" tag under their name (§648): a code an admin
        # gave them and they entered, so theirs to show.
        "ambassador": ACCOUNTS.is_ambassador(target),
        "follows": SOCIAL.follow_counts(target),
        **_person_friends(me, target),
        "mutuals": _person_mutuals(me, target),
    }


#: How many mutuals `/api/person` names (§666); `count` is all of them.
MUTUALS_SHOWN = 30


def _person_mutuals(me: str, target: str) -> dict:
    """"Followed by Cooper, Molly and 4 others" (§666, the owner's ask):
    the people **this listener follows** who follow `target`, on every
    profile they open, whether or not they follow `target` themselves.

    Only people already in the asker's own graph, so it says nothing about
    a stranger the asker could not already see; their friends first, then
    newest followed. Name, handle and face, never an id; nobody without a
    handle, blocked either way or suspended.
    """
    if not me or me == target:
        return {"count": 0, "people": []}
    # One query over the whole graph (§674): `following`/`followers` stop at
    # 500 rows, and a count read through them was short on a popular page.
    pairs = SOCIAL.mutual_followers(me, target)
    apart = MODERATION.apart(me)
    pairs = [(uid, friend) for uid, friend in pairs if uid not in apart]
    pairs.sort(key=lambda pair: not pair[1])          # friends first, stable
    people = SOCIAL.people_by_id(uid for uid, _ in pairs)   # handles only
    return {"count": len(people),
            "people": [{"name": p["name"], "handle": p["handle"], "avatar": p["avatar"],
                        "explicit": p.get("explicit", False)}
                       for p in people[:MUTUALS_SHOWN]]}


def _person_friends(me: str, target: str) -> dict:
    """Their friends, as their profile shows them (10.16 packet, §285).

    The count is for anybody who may open the profile - how many friends
    somebody has is the size of their circle, like `follows`, never who is
    in it. **The list is only for a friend of theirs**: once the two of you
    follow each other you may browse their friends and follow any of them.
    Each row is what a search for that person would already show - name,
    handle, face - and nobody who could not be found that way is on it:
    no one without a handle, no one blocked either way or suspended, and
    no one still on the waitlist (discovery, `waitlist-gate`). No ids,
    like the rest of this response: a row opens by handle, and Follow
    sends the handle.
    """
    theirs = _without_apart(me, SOCIAL.friends(target)) if me else SOCIAL.friends(target)
    out: dict = {"friend_count": len(theirs), "friends": None}
    if not me or not (SOCIAL.is_following(me, target) and SOCIAL.is_following(target, me)):
        return out
    shown = [p for p in theirs if p["user_id"] != me and p.get("handle")]
    waiting = (WAITLIST.waitlisted_among(p["user_id"] for p in shown)
               if settings.waitlist else set())
    mine = {p["user_id"] for p in SOCIAL.following(me)}
    out["friends"] = [
        {"name": p["name"], "handle": p["handle"], "avatar": p["avatar"],
         "explicit": p.get("explicit", False),
         "following": p["user_id"] in mine}
        for p in shown if p["user_id"] not in waiting]
    return out


@app.get("/api/places/suggest")
async def places_suggest(request: Request,
                         q: str = Query("", max_length=80)) -> dict:
    """The places a half-typed "Where you are" could mean (§704).

    One box in place of three: the listener types a town and picks it with
    its region and country. An account's own editor, so an account is
    asked for; nothing typed here is stored against the listener.
    """
    _read_limit(request)
    user = _require_account(request)
    import places

    return {"places": await places.suggest(q, user)}


@app.get("/api/people")
async def people_search(request: Request,
                        q: str = Query("", max_length=64)) -> dict:
    """Find somebody by handle or name, to follow or share with.

    Only people who have chosen a handle are findable. Someone who has never
    set one is not hidden from a directory - they are not in one, which is the
    difference between a private setting and a feature nobody enabled.
    """
    _read_limit(request)
    user = _require_account(request)
    # Waitlisted accounts are not in the directory at all - friends included:
    # a friend is already on the Friends list, and search is discovery.
    found = SOCIAL.find_people(q, exclude_user=user, limit=40)
    waiting = (WAITLIST.waitlisted_among(p["user_id"] for p in found)
               if settings.waitlist else set())
    found = [p for p in _without_apart(user, found) if p["user_id"] not in waiting][:20]
    following = {p["user_id"] for p in SOCIAL.following(user)}
    for person in found:
        person["following"] = person["user_id"] in following
    return {"people": found}


def _discoverable(user: str, people: list[dict]) -> list[dict]:
    """`people` as discovery may show them to `user` (§665): nobody blocked
    either way or suspended, nobody still on the waitlist - the same
    boundary `/api/people` keeps - each with whether `user` follows them."""
    people = _without_apart(user, people)
    waiting = (WAITLIST.waitlisted_among(p["user_id"] for p in people)
               if settings.waitlist else set())
    following = {p["user_id"] for p in SOCIAL.following(user)}
    out = []
    for person in people:
        if person["user_id"] in waiting or person["user_id"] == user:
            continue
        person["following"] = person["user_id"] in following
        out.append(person)
    return out


@app.get("/api/friends/suggested")
async def friends_suggested(request: Request,
                            handle: str = Query("", max_length=social_mod.MAX_HANDLE + 1),
                            user_id: str = Query("", max_length=64)) -> dict:
    """"Suggested for you" (§665).

    With `handle` (or a `user_id` from this listener's own graph): the
    people that person follows, for the row that opens under Follow on
    their profile - **only once this listener follows them**, so the row is
    something following somebody gives you, never a way to read a
    stranger's graph. Without either: "Discover people" - who follows you
    and is not followed back, then who the people you follow follow.
    Each card says why in its own words (`reason`).
    """
    _read_limit(request)
    user = _require_account(request)
    around = ""
    if handle or user_id:
        if user_id and user_id in {p["user_id"] for p in SOCIAL.following(user)}:
            around = user_id
        elif handle:
            around = _person_by_handle(handle)
        if not around or around == user or not SOCIAL.is_following(user, around) \
                or not _reachable(user, around):
            return {"people": [], "around": True}
    found = SOCIAL.suggestions(user, around=around, limit=social_mod.SUGGESTION_LIMIT * 2)
    return {"people": _discoverable(user, found)[:social_mod.SUGGESTION_LIMIT],
            "around": bool(around)}


#: The most address-book entries one `/api/friends/contacts` reads (§665),
#: and one account in a day (§674): an address book is checked once or
#: twice, and a script looping through a list of addresses is not.
CONTACTS_MAX = 2000
CONTACTS_PER_DAY = 6000
#: Entries checked per account today: {user_id: (day, count)}. In memory,
#: as `_rate_limit`'s bucket is - a restart forgives, a loop is stopped.
_contacts_checked: dict[str, tuple[int, int]] = {}

ShortStr = Annotated[str, Field(max_length=120)]


class ContactEntry(BaseModel):
    name: str = Field("", max_length=120)
    tel: list[ShortStr] = Field(default_factory=list, max_length=8)
    email: list[ShortStr] = Field(default_factory=list, max_length=8)


class ContactsRequest(BaseModel):
    contacts: list[ContactEntry] = Field(default_factory=list, max_length=CONTACTS_MAX)


@app.post("/api/friends/contacts")
async def friends_contacts(req: ContactsRequest, request: Request) -> dict:
    """"Your contacts on FAM" (§665): which of the contacts the listener
    picked have an account, to follow from sign-up's Find your friends step
    and the Friends page.

    Only what the listener's phone handed over after they chose to share it
    (the contact picker, or the native app's Contacts permission). **Nothing
    posted is stored or logged** - not the numbers, not the names; a match is
    returned with the name it had in *their* address book, and the rest is
    forgotten when the request ends. Who is shown is who search would show:
    a handle, not blocked, not suspended, not waitlisted.
    """
    _rate_limit(request)
    user = _require_account(request)
    day = int(time.time() // 86400)
    was_day, done = _contacts_checked.get(user, (day, 0))
    done = done if was_day == day else 0
    if done + len(req.contacts) > CONTACTS_PER_DAY:
        raise HTTPException(status_code=429, detail=(
            "That's a lot of contacts for one day. Try again tomorrow."))
    _contacts_checked[user] = (day, done + len(req.contacts))
    phones, emails = [], []
    for i, entry in enumerate(req.contacts):
        phones.extend((t, i) for t in entry.tel)
        emails.extend((e, i) for e in entry.email)
    home = _contacts_home_code(user)
    matched = ACCOUNTS.match_contacts(phones, emails, home_code=home)
    people = SOCIAL.people_by_id(matched)
    for person in people:
        person["contact_name"] = req.contacts[matched[person["user_id"]]].name.strip()[:60]
    shown = _discoverable(user, people)
    _tell_contacts_you_joined(user, shown)
    return {"people": shown}


#: Time zones whose phones dial +1 (the US, Canada, Puerto Rico), for a
#: listener whose own number does not say (§674).
NANP_ZONES = frozenset({
    "America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles",
    "America/Phoenix", "America/Anchorage", "America/Adak", "America/Boise",
    "America/Detroit", "America/Juneau", "America/Menominee", "America/Metlakatla",
    "America/Nome", "America/Sitka", "America/Yakutat", "Pacific/Honolulu",
    "America/Toronto", "America/Vancouver", "America/Edmonton", "America/Winnipeg",
    "America/Halifax", "America/St_Johns", "America/Regina", "America/Moncton",
    "America/Glace_Bay", "America/Goose_Bay", "America/Whitehorse", "America/Dawson",
    "America/Yellowknife", "America/Iqaluit", "America/Puerto_Rico",
    "US/Eastern", "US/Central", "US/Mountain", "US/Pacific", "US/Alaska", "US/Hawaii",
})


def _contacts_home_code(user: str) -> str:
    """The country a number saved without its code is read in: +1 when the
    asker's own number is +1, or they have none and their device's clock is
    in a +1 zone; otherwise "" and such a number is skipped (§674). It used
    to read +1 for anybody without a number, so an email-only account in
    India had its contacts' ten-digit mobiles matched to strangers in the US."""
    own = (ACCOUNTS.account(user) or {}).get("phone") or ""
    if own:
        return "+1" if own.startswith("+1") else ""
    zone = listener_clock.current()
    if zone in NANP_ZONES or zone.startswith(("America/Indiana/", "America/Kentucky/",
                                              "America/North_Dakota/")):
        return "+1"
    return ""


def _tell_contacts_you_joined(user: str, found: list[dict]) -> None:
    """"Molly just joined FAM" (§669), for the people a new account found
    in its contacts and does not hear from yet. FAM keeps nobody's address
    book, so this is the one direction it can know: the newcomer has your
    number or address. Only for an account under `JOINED_NOTICE_NEW` old,
    so an old account checking its contacts announces nothing. Whether it
    is shown is decided again when it is read (`/api/friends/joined`).
    Never raises: a notice is never worth the contacts answer."""
    try:
        created = float((ACCOUNTS.account(user) or {}).get("created") or 0)
        if not created or time.time() - created > social_mod.JOINED_NOTICE_NEW:
            return
        for person in found:
            uid = person.get("user_id") or ""
            if uid and not SOCIAL.is_following(uid, user):
                SOCIAL.add_joined_notice(uid, user)
    except Exception:  # noqa: BLE001
        log.exception("could not leave joined notices")


@app.get("/api/friends/joined")
@off_the_loop
def friends_joined(request: Request) -> dict:
    """Who joined FAM and has this listener in their contacts (§669), each
    once: a notice is deleted when its card goes up
    (`POST /api/friends/joined/seen`), so an app closed before it could show
    one shows it next time. Only somebody discovery would show (a handle,
    not blocked, suspended or waitlisted) and whom this listener does not
    follow yet; any other is deleted here, never to come back."""
    _read_limit(request)
    user = _require_account(request)
    about = SOCIAL.joined_notices(user)
    if not about:
        return {"people": []}
    people = [p for p in _discoverable(user, SOCIAL.people_by_id(about))
              if not p.get("following")]
    shown = {p["user_id"] for p in people}
    for uid in about:
        if uid not in shown:
            SOCIAL.drop_joined_notice(user, uid)
    return {"people": people}


class JoinedSeenRequest(BaseModel):
    user_id: str = Field(..., max_length=64)


@app.post("/api/friends/joined/seen")
async def friends_joined_seen(req: JoinedSeenRequest, request: Request) -> dict:
    """The "just joined" card went up (§669): forget the notice. Only this
    listener's own notice can be dropped - the pair is keyed on them."""
    _read_limit(request)
    user = _require_account(request)
    return {"ok": SOCIAL.drop_joined_notice(user, req.user_id)}


@app.post("/api/friends/follow")
async def friends_follow(req: FollowRequest, request: Request) -> dict:
    _rate_limit(request)
    user = _require_account(request)
    _require_can_post(user)
    target = req.user_id
    if not target and req.handle:
        target = _person_by_handle(req.handle)
        if target == user:
            target = ""
    if target and not _reachable(user, target):
        target = ""
    if not target:
        raise HTTPException(status_code=404, detail="No listener by that handle.")
    try:
        changed = SOCIAL.follow(user, target, via=req.via)
    except social_mod.SocialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # A follow is a friend request (§747): "requested" until they follow
    # back, "friends" at once when they had already asked you.
    return {"ok": True, "changed": changed,
            "relation": SOCIAL.relation(user, target),
            "counts": SOCIAL.follow_counts(user)}


class FollowAllRequest(BaseModel):
    """Follow several at once (§669): "Follow all" on your contacts, or on
    the people in a group chat. By handle or by an id the server gave out,
    exactly as one follow is."""

    handles: list[Annotated[str, Field(max_length=social_mod.MAX_HANDLE + 1)]] = Field(
        default_factory=list, max_length=FOLLOW_ALL_MAX)
    user_ids: list[Annotated[str, Field(max_length=64)]] = Field(
        default_factory=list, max_length=FOLLOW_ALL_MAX)
    via: str = Field("", max_length=32)


@app.post("/api/friends/follow-all")
async def friends_follow_all(req: FollowAllRequest, request: Request) -> dict:
    """One request and one pace for the whole list: a "Follow all" sent as
    a follow per person ran into `_rate_limit` at the fourth. Whoever cannot
    be followed - unknown, yourself, blocked, waitlisted - is skipped, and
    the answer says how many were."""
    _rate_limit(request)
    user = _require_account(request)
    _require_can_post(user)
    targets: list[str] = []
    for handle in req.handles:
        uid = _person_by_handle(handle)
        if uid:
            targets.append(uid)
    targets.extend(u for u in req.user_ids if u)
    room = FOLLOW_ALL_PER_HOUR - SOCIAL.follows_since(user, time.time() - 3600)
    if room <= 0:
        raise HTTPException(status_code=429, detail=(
            "You've followed a lot of people in the last hour. Try again later."))
    followed, skipped, seen = 0, 0, set()
    for target in targets:
        if target in seen:
            continue
        seen.add(target)
        if target == user or not _reachable(user, target) or followed >= room:
            skipped += 1
            continue
        try:
            followed += 1 if SOCIAL.follow(user, target, via=req.via) else 0
        except social_mod.SocialError:
            skipped += 1
    skipped += len(req.handles) + len([u for u in req.user_ids if u]) - len(targets)
    return {"ok": True, "followed": followed, "skipped": skipped,
            "counts": SOCIAL.follow_counts(user)}


@app.delete("/api/friends/follow")
async def friends_unfollow(request: Request,
                           user_id: str = Query(..., max_length=64)) -> dict:
    _rate_limit(request)
    user = _require_account(request)
    return {"ok": SOCIAL.unfollow(user, user_id),
            "counts": SOCIAL.follow_counts(user)}


# --- messages -------------------------------------------------------------

def _decorate(people: list[dict]) -> dict:
    """user_id -> what to draw. One lookup for a whole inbox rather than one
    per row."""
    out = {}
    for person in people:
        out[person["user_id"]] = {"name": person.get("name") or "",
                                  "handle": person.get("handle") or "",
                                  # Carried because a notification draws a
                                  # face, and the graph read already has it -
                                  # fetching it per banner would be one
                                  # round trip to avoid copying a string.
                                  "avatar": person.get("avatar") or ""}
    return out


@app.get("/api/messages")
@off_the_loop
def messages_inbox(request: Request) -> dict:
    """Every conversation, most recent first, with an unread count each."""
    _read_limit(request)
    user = _require_account(request)
    apart = MODERATION.apart(user)
    # Every count this answer carries, read once (§761): each row's, a
    # group's without the people apart, and the badge - which is their sum.
    # It was the same walk of the messages three times over.
    unread = MESSAGES.unread_by_thread(user, exclude_senders=apart)
    inbox = MESSAGES.inbox(user, unread=unread)
    # A blocked (or blocking, or suspended) person's conversation is gone
    # from the list; a group stays, without their messages (`moderation.py`).
    if apart:
        inbox = [row for row in inbox
                 if row.get("group") or row.get("with") not in apart]
    following, followers = SOCIAL.following(user), SOCIAL.followers(user)
    known = _decorate(following + followers)
    graph = _graph_sets(following, followers)
    # Each group once, and its people with everybody else below (§761).
    groups = {row["with"]: MESSAGES.group(row["with"])
              for row in inbox if row.get("group")}
    # Everybody else on the list in one read (§745), not one a row.
    others = [row["with"] for row in inbox if not row.get("group")
              and row.get("with") not in known]
    others += [row.get("last_sender") for row in inbox if row.get("group")
               and row.get("last_sender") and row.get("last_sender") not in known]
    others += [uid for group in groups.values()
               for uid in group.get("members") or [] if uid not in known]
    if others:
        known = {**_decorate(list(SOCIAL.people_many(others).values())), **known}
    for row in inbox:
        sender = row.pop("last_sender", "")
        if row.get("group"):
            # Nothing from somebody this listener cannot see: not counted,
            # and not the preview line (§226).
            if apart:
                if sender in apart:
                    row["last"] = {**(row.get("last") or {}), "text": "", "query": "",
                                   "title": "", "kind": "text"}
                    sender = ""
            # A group (10.6 packet #4): its name, or its people's first
            # names, and who said the last thing.
            view = _group_view(row["with"], user, known, graph=graph,
                               group=groups.get(row["with"]))
            row.update(name=view["name"], handle="", avatar=view["avatar"],
                       members=view["members"])
            last = row.get("last") or {}
            if sender and sender != user:
                who = known.get(sender) or SOCIAL.person(sender)
                last["from_name"] = _first_name(who)
            if last.get("kind") == "episode":
                last["topic"] = _topic_label(last.get("query") or "", last.get("title") or "")
            continue
        person = known.get(row["with"]) or SOCIAL.person(row["with"])
        row["name"] = person.get("name") or "Someone"
        row["handle"] = person.get("handle") or ""
        row["explicit"] = social_mod.explicit_name(row["name"], row["handle"])
        # Their picture, where they have set one - the list drew initials for
        # everybody, which made a conversation with a face look like one
        # with a stranger (§127). "" means initials, as before.
        row["avatar"] = person.get("avatar") or ""
        # "Shared an episode · Money & markets" - the subject, so a preview
        # says what was shared without printing a whole title into one line.
        last = row.get("last") or {}
        if last.get("kind") == "episode":
            last["topic"] = _topic_label(last.get("query") or "", last.get("title") or "")
    return {"threads": inbox, "unread": sum(unread.values())}


def _graph_sets(following: list, followers: list) -> Optional[tuple]:
    """(ids followed, ids following back) from the two graph reads a list
    already made, so a group's members are not asked about one at a time
    (§761). None when either read may have been cut at its limit: then
    `_group_view` asks, as before."""
    if len(following) >= 500 or len(followers) >= 500:
        return None
    return ({p["user_id"] for p in following}, {p["user_id"] for p in followers})


def _unread_total(user: str) -> int:
    """The Messages badge, never counting what this listener cannot open:
    messages from somebody blocked either way or suspended (§226)."""
    return MESSAGES.unread_total(user, exclude_senders=MODERATION.apart(user))


def _first_name(person: dict) -> str:
    name = str((person or {}).get("name") or (person or {}).get("handle") or "").strip()
    return name.split()[0] if name else "Someone"


def _group_view(gid: str, me: str, known: Optional[dict] = None,
                graph: Optional[tuple] = None, group: Optional[dict] = None) -> dict:
    """What a group chat draws: its name and its people (10.6 packet #4).

    Members carry a name, handle and picture and **no listener id**: the
    screen draws them and opens a profile by handle, which is all it needs.
    An unnamed group is called by its other people's first names, the way
    every phone names one.
    """
    group = MESSAGES.group(gid) if group is None else group
    known = known or {}
    members = []
    if graph is not None:
        mine, theirs = graph
        follows = lambda uid: uid in mine                      # noqa: E731
        mutual = lambda uid: uid in mine and uid in theirs     # noqa: E731
    else:
        follows = lambda uid: SOCIAL.is_following(me, uid)     # noqa: E731
        mutual = lambda uid: _mutual(me, uid)                  # noqa: E731
    for uid in group.get("members") or []:
        person = known.get(uid) or SOCIAL.person(uid)
        members.append({"name": person.get("name") or "",
                        "handle": person.get("handle") or "",
                        "avatar": person.get("avatar") or "",
                        "me": uid == me,
                        # Whether this listener and that member follow each
                        # other. Whoever made the group is friends with all
                        # of it; the others may not be (§520).
                        "friend": uid != me and mutual(uid),
                        # Whether this listener follows them: what the
                        # members sheet's Follow all counts (§669).
                        "following": uid != me and follows(uid)})
    others = [m for m in members if not m["me"]]
    name = group.get("name") or ", ".join(
        _first_name(m) for m in others[:4]) + (" +%d" % (len(others) - 4)
                                               if len(others) > 4 else "")
    return {"user_id": gid, "group": True, "name": name or "Group",
            "named": bool(group.get("name")), "handle": "",
            "avatar": group.get("avatar") or "", "members": members,
            "warning": _group_warning([m for m in others if not m["friend"]])}


def _group_warning(strangers: list[dict]) -> str:
    """The sentence a member reads when the group holds people they are not
    friends with (§520): who, and what that means. Composed here so every
    client says the same thing; "" when they are friends with everyone."""
    if not strangers:
        return ""
    names = [_first_name(m) or ("@" + m["handle"] if m.get("handle") else "someone")
             for m in strangers]
    if len(names) == 1:
        who = names[0]
    elif len(names) <= 3:
        who = ", ".join(names[:-1]) + " and " + names[-1]
    else:
        who = ", ".join(names[:2]) + " and %d others" % (len(names) - 2)
    return (f"You’re not friends with {who}. "
            "Everyone in this group can see what you send here.")


def _topic_label(query: str, title: str = "") -> str:
    """The one facet an episode is about, as a listener reads it, or "".

    Keyword tagging over the words already in hand - the same
    `tags_for_text` history is ranked on - so it costs no model call and says
    nothing when the words match nothing, rather than guessing a subject.
    """
    tags = topics_mod.facets_only(topics_mod.tags_for_text(f"{query} {title}"))
    return topics_mod.TAG_LABELS.get(tags[0], "") if tags else ""


@app.get("/api/messages/thread")
async def messages_thread(request: Request,
                          with_: str = Query(..., alias="with", max_length=64),
                          since: int = Query(0, ge=0)) -> dict:
    """One conversation, and reading it marks it read.

    Marking on read rather than on a separate call, because the two would drift
    the moment a client crashed between them - and a thread that stays unread
    after somebody has read it is the more annoying direction.

    **`since` is what makes an open conversation live** (§107). Messages used
    to appear only when the screen was opened, so two people talking had to
    leave the chat and come back to see each other - which is not a slow chat,
    it is a chat that does not work. A client holding the conversation polls
    with the highest id it has and gets back only what arrived after it, so
    staying current costs a primary-key comparison rather than the whole
    history every couple of seconds.

    `head` is the cursor to send next time, and it is returned whether or not
    anything came back: a client that derived it from the last message would
    have no cursor at all on an empty poll and would have to fall back to
    re-reading everything - which is the thing being removed.
    """
    _read_limit(request)
    user = _require_account(request)
    try:
        thread = MESSAGES.thread(user, with_, after_id=since)
    except messages_mod.MessageError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    MESSAGES.mark_read(user, with_)
    group = messages_mod.is_group(with_)
    person = SOCIAL.person(with_) if not group else {}
    head = max([m.id for m in thread] + [since])
    # Nothing from somebody blocked either way or suspended, and nothing this
    # listener reported (`moderation.py`). The cursor still moves past them.
    apart = MODERATION.apart(user)
    if not group and with_ in apart:
        thread, person = [], {}
    hidden = MODERATION.reported_by(user, "message")
    if apart or hidden:
        thread = [m for m in thread
                  if m.sender not in apart and str(m.id) not in hidden]
    rows = [m.as_dict(user) for m in thread]
    if group:
        # Who said each thing - a group's bubbles are drawn under a name.
        known = _decorate(SOCIAL.following(user) + SOCIAL.followers(user))
        for m, r in zip(thread, rows):
            if not r["mine"]:
                who = known.get(m.sender) or SOCIAL.person(m.sender)
                r["from"] = {"name": who.get("name") or "",
                             "handle": who.get("handle") or "",
                             "avatar": who.get("avatar") or ""}
    else:
        # A one-to-one system line ("added your playlist", §741) is drawn
        # under who did it, as a group's is: iOS names it from `from`.
        for m, r in zip(thread, rows):
            if m.kind == "system" and not r["mine"]:
                who = SOCIAL.person(m.sender) or {}
                r["from"] = {"name": who.get("name") or "",
                             "handle": who.get("handle") or "", "avatar": ""}
    # What the chat's episode card and its receipt draw. `finished` is read
    # off this listener's own completions, so "You finished it" is a fact the
    # event log holds rather than a guess from the conversation. Matched on
    # the question alone: a completion event carries no length, so finishing
    # the two-minute version counts for a shared five-minute one.
    if any(r["kind"] == "episode" for r in rows):
        done = {e.text for e in EVENTS.for_user(user, limit=1000)
                if e.kind == "complete" and e.text}
        for r in rows:
            if r["kind"] == "episode":
                r["topic"] = _topic_label(r["query"] or "", r["title"] or "")
                r["finished"] = (not r["mine"]) and (r["query"] in done)
    if group:
        view = _group_view(with_, user)
        typing = any(typing_mod.is_typing(uid, with_)
                     for uid in MESSAGES.members(with_) if uid != user)
    else:
        view = {"user_id": with_, "name": person.get("name") or "Someone",
                "handle": person.get("handle") or "",
                "avatar": person.get("avatar") or "",
                "explicit": person.get("explicit", False)}
        typing = typing_mod.is_typing(with_, user)
    return {"with": view,
            # Whether they are typing to this listener right now (§127). Read
            # on the same two-second poll that tops the conversation up, so
            # the dots cost no request of their own. In a group, anybody in
            # it but this listener.
            "typing": typing,
            "messages": rows,
            # True for the ordinary open, False for a poll that is topping one
            # up. The client replaces the conversation on one and appends on
            # the other, and guessing from `since` in two places is how those
            # two get out of step.
            "partial": bool(since),
            "head": head}


class SpellRequest(BaseModel):
    #: The words just finished, in order. A handful at most: the box asks as
    #: each word ends, and a paste is corrected a word at a time the same way.
    words: list[str] = Field(..., max_length=40)
    #: Which of those words start a sentence, where a capital is the
    #: keyboard's rather than a name's.
    first: list[bool] = Field(default_factory=list, max_length=40)


@app.post("/api/spell")
async def spell(req: SpellRequest, request: Request) -> dict:
    """Autocorrect for a message or a search, a word at a time (§142).

    The second pass behind the phone's own keyboard, which the owner found
    misses things. Deliberately cautious - see `autocorrect.py` for why a
    general spell checker rewrites the subjects of half of FAM's searches -
    so the answer is `null` for every word it is not sure about. No account
    needed: search is the one box everybody types into.
    """
    _read_limit(request)
    words = [str(w or "")[:40] for w in req.words]
    firsts = [bool(req.first[i]) if i < len(req.first) else False
              for i in range(len(words))]
    # In the threadpool, never on the event loop: a checker lookup is pure
    # CPU, and a batch of unfamiliar words is tens of milliseconds in which
    # this worker would otherwise serve nobody else.
    out = await asyncio.to_thread(
        lambda: [autocorrect_mod.correct_word(w, first=f)
                 for w, f in zip(words, firsts)])
    return {"corrections": out, "available": autocorrect_mod.available()}


@app.delete("/api/messages/thread")
async def messages_delete_thread(request: Request,
                                 with_: str = Query(..., alias="with", max_length=64)) -> dict:
    """Delete a chat - for this listener only (§142).

    The owner's rule: it leaves *their* list, a new message to that person
    starts a fresh thread without the old history, and the other person is
    unaffected and keeps everything. So nothing is deleted from the table;
    `MessageStore.clear` moves where this listener's view begins.
    """
    _read_limit(request)
    user = _require_account(request)
    try:
        MESSAGES.clear(user, with_)
    except messages_mod.MessageError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "unread": _unread_total(user)}


@app.get("/api/notifications")
@off_the_loop
def notifications(request: Request,
                        since: int = Query(0, ge=0),
                        bootstrap: bool = Query(False)) -> dict:
    """What has happened to this listener since they last asked.

    One endpoint for both kinds of drop-down - a message arriving and somebody
    following you - because the interface asks both questions at the same
    moment, from the same timer, and two polls to answer one question is two
    things to keep in step for no benefit.

    **The cursor is the client's, and that is the whole design.** A message's
    *read* state is a fact about a conversation somebody opened; whether it
    has been *announced* is a fact about a banner this client already raised.
    Deriving the second from the first would mean opening one chat silenced
    the notifications for every other - so the client holds `since` and the
    server only answers what it was asked.

    `bootstrap` is the first call after the app loads: it returns the cursor
    and deliberately nothing else. Without it, opening the app would raise a
    banner for every message ever sent to this listener, which is the usual
    way this feature is got wrong.

    Follows have no id to page on - the graph stores timestamps - so they are
    answered by the same `new_followers` query the Friends badge already uses,
    which is cleared by opening the Friends tab and by nothing else.
    """
    _read_limit(request)
    user = _listener(request)
    # Anonymous listeners have no messages and no followers by construction:
    # both need an account, which is the boundary ACCOUNT_REQUIRED draws. An
    # empty answer rather than a 401, because this is polled on a timer and a
    # timer that logs an error every few seconds is a broken-looking app.
    listener = getattr(request.state, "listener", None)
    if not (listener is not None and listener.is_authenticated):
        return {"messages": [], "follows": [], "head": 0, "unread": 0}

    head = MESSAGES.latest_id(user)
    if bootstrap:
        return {"messages": [], "follows": [], "head": head,
                "unread": _unread_total(user)}

    arrived = MESSAGES.arrived_for(user, after_id=since)
    apart = MODERATION.apart(user)
    head_seen = max([head] + [m.id for m in arrived])
    if apart:
        arrived = [m for m in arrived if m.sender not in apart]
    # Who they know, only when there is somebody to draw (§761): this is
    # polled, and nearly every poll has nothing new in it - it was reading
    # both sides of the follow graph, pictures and all, to draw nobody.
    known = (_decorate(SOCIAL.following(user) + SOCIAL.followers(user))
             if arrived else {})
    # The senders nobody follows, in one read (§745): this is polled.
    strangers = [m.sender for m in arrived if m.sender not in known]
    if strangers:
        known = {**_decorate(list(SOCIAL.people_many(strangers).values())), **known}
    out = []
    for message in arrived:
        # A one-to-one system line ("added your playlist", §741) is a badge
        # and a line in the conversation, never a banner.
        if message.kind == "system" and not messages_mod.is_group(message.thread):
            continue
        person = known.get(message.sender) or SOCIAL.person(message.sender)
        row = message.as_dict(user)
        row["from"] = {"user_id": message.sender,
                       "name": person.get("name") or "Someone",
                       "handle": person.get("handle") or "",
                       "avatar": person.get("avatar") or ""}
        if messages_mod.is_group(message.thread):
            # A banner for a group opens the group, not the sender - who
            # may be a stranger, so their id stays here.
            row["from"].pop("user_id", None)
            view = _group_view(message.thread, user, known)
            row["group"] = {"user_id": message.thread, "name": view["name"],
                            "group": True}
        out.append(row)
    return {
        "messages": out,
        # The same list the follower popup draws, so the two cannot disagree
        # about who is new. Tapping one goes to Friends, which is also what
        # marks them seen - a badge cleared by something merely being drawn is
        # a count nobody got to read.
        # Only people never announced before (§142), so a banner raised on
        # one open of the app is not raised again on the next.
        "follows": _without_apart(user, SOCIAL.new_followers(user, unannounced=True)),
        "head": head_seen,
        "unread": _unread_total(user),
    }


class TypingRequest(BaseModel):
    to: str = Field(..., max_length=64)


@app.post("/api/messages/typing")
async def messages_typing(req: TypingRequest, request: Request) -> dict:
    """Say "I am typing to this person", for the three dots on their side.

    Held in memory for a few seconds and never written anywhere - see
    `typing_indicator.py` for why that is the whole design. Paced like the
    rest of messaging, and a client sends it at most every couple of seconds
    while keys are being pressed.
    """
    _read_limit(request)
    user = _require_account(request)
    # Dots in a group only from somebody in it (10.6 #4).
    if messages_mod.is_group(req.to) and not MESSAGES.is_member(req.to, user):
        raise HTTPException(status_code=404, detail="You are not in that group.")
    typing_mod.note(user, req.to)
    return {"ok": True}


def _same_question(stored: str, query: str) -> bool:
    """Was a row written for this question (§612)? Compared as the key
    compares it, and a reading the listener chose (§426) - "(the band)"
    after the words - is the same question."""
    a, b = normalize_query(stored or ""), normalize_query(query or "")
    if not a or not b:
        return False
    if a == b:
        return True
    head = (stored or "").rstrip()
    if head.endswith(")") and " (" in head:
        return normalize_query(head[:head.rindex(" (")]) == b
    return False


def _heard_by(user: str, episode: str, query: str) -> bool:
    """Is `episode` in `user`'s own listening history, under this question?
    The proof a sender's id is theirs while its row is still being written
    (§245: history is written at first audio, the row at the end)."""
    if not user or not episode:
        return False
    try:
        return any(item.get("episode") == episode
                   and _same_question(item.get("query", ""), query)
                   for item in SAVED.history(user, limit=50))
    except Exception:  # noqa: BLE001
        log.exception("could not read the sender's history for a share")
        return False


def _shared_episode(query: str, minutes: int, episode: str = "",
                    sender: str = "") -> str:
    """Which kept episode a message shares (§288), as `cache.episode_id`.

    A share used to carry only the question and the length, so the
    recipient's Listen asked the question again - and once the sender's
    episode had stopped being current (a live story's two hours), that was
    a new episode written from scratch, under a title and a picture that
    were the old one's until it finished. Now the message names the episode
    and the recipient replays it, as the listening history does (§173).

    The sender's own id is carried when it is **this question's** (§612
    widened what proves that): its key is this question's plain key; or its
    row was written for this question (a Go Deeper's key carries what it
    follows, a reading its parenthesis); or its row is still being written
    and the id is in the sender's own history under this question. An id is
    never accepted for another question, which would play something the
    card does not name and that moderation never looked up. Otherwise the
    episode kept under the question now. '' when nothing is kept - the
    message then plays by its question, as it always did.
    """
    if SCRIPT_CACHE is None or not query or not is_shareable(query):
        return ""
    try:
        length = max(1, min(10, as_minutes(minutes or DEFAULT_MINUTES)))
        keys = [cache_key(query, length, None, "", searched)
                for searched in (True, False)]
        found = ""
        parsed = parse_episode_id(episode) if episode else None
        if parsed is not None and parsed[1]:
            held = SCRIPT_CACHE.resolve_episode(episode)
            if held and (parsed[0] in keys
                         or _same_question(SCRIPT_CACHE.query_of(held), query)):
                found = episode.strip()
            elif not held and _heard_by(sender, episode.strip(), query):
                # Still streaming: the sweep holds it once its row lands.
                return episode.strip()
        for key in keys:
            if not found and SCRIPT_CACHE.resolve_episode(key):
                found = cache_mod.episode_id(key, SCRIPT_CACHE.sourced_at(key))
        # Its script kept as a heard one is, so the message replays it for
        # at least as long; the audio sweep keeps its audio (§237), and
        # `_hold_sent_episodes` keeps both for as long as the message is.
        return _pin_heard(found) if found else ""
    except Exception:  # noqa: BLE001 - a share is never refused for this
        log.exception("could not name the episode a message shares")
    return ""


@app.post("/api/messages")
async def messages_send(req: SendMessageRequest, request: Request) -> dict:
    """Send a message, or share an episode into a conversation.

    Paced by `_read_limit` rather than `_rate_limit`: this provably makes no
    model call - it writes one row pointing at a question - and pacing it at
    one every three seconds would make a conversation unusable. The generation
    happens when the recipient taps, against their own allowance.
    """
    _read_limit(request)
    user = _require_account(request)
    # Messaging opens with the app (WAITLIST.md §4): nobody on the waitlist
    # sends, and nothing is sent to somebody who could not open it.
    # Only while the waitlist runs: at launch (WAITLIST=0) everybody may
    # message, whatever an old row still says.
    if messages_mod.is_group(req.to) and not MESSAGES.is_member(req.to, user):
        raise HTTPException(status_code=400, detail="You are not in that group.")
    recipients = (MESSAGES.members(req.to) if messages_mod.is_group(req.to)
                  else [req.to])
    _require_can_post(user)
    # A block, either way, ends a one-to-one conversation. In a group the
    # message is sent and a blocked member simply never sees it.
    if not messages_mod.is_group(req.to) and (
            MODERATION.is_apart(user, req.to) or MODERATION.is_suspended(req.to)):
        raise HTTPException(status_code=403, detail="You can't message this person.")
    # A one-to-one message goes only between friends - two people who follow
    # each other (the owner's rule, PROBLEMS.md §520). An id is not a
    # permission: knowing somebody's id must not open a conversation.
    if not messages_mod.is_group(req.to) and not _mutual(user, req.to):
        raise HTTPException(status_code=403, detail=(
            "You can message people who follow you back."))
    waiting = (WAITLIST.waitlisted_among([user] + recipients)
               if settings.waitlist else set())
    if waiting:
        raise HTTPException(status_code=403, detail=(
            "Messages open when you are let in off the waitlist."
            if user in waiting else
            "They are still on the waitlist. Messages open when they are in."))
    kind = "episode" if req.query else "text"
    # Sending ends the typing, now rather than when the dots time out - a
    # message arriving under a still-bouncing indicator reads as a second one
    # on its way.
    typing_mod.clear(user, req.to)
    try:
        message = MESSAGES.send(user, req.to, kind=kind, text=req.text,
                                query=req.query, minutes=req.minutes,
                                title=req.title,
                                episode=(_shared_episode(req.query, req.minutes,
                                                         req.episode, user)
                                         if kind == "episode" else ""))
    except messages_mod.MessageError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # A share is a signal about taste as much as an act of sending, and the
    # feed already learns from plays. Recorded for the sender only: what the
    # recipient thinks of it is not known until they press play.
    if kind == "episode" and not req.reply:
        EVENTS.record(topics_mod.Event(
            user, "share", "", req.query, topics_mod.tags_for_text(req.query)))
    if kind == "episode":
        # Sent while it plays: finished and kept even if they leave (§614).
        live_keep.hold(req.query, req.minutes)
    return {"ok": True, "message": message.as_dict(user)}


class GroupRequest(BaseModel):
    #: The people to start it with - each somebody this listener follows or
    #: who follows them, the people the new-chat picker offers.
    user_ids: list[str] = Field(..., max_length=messages_mod.MAX_GROUP_MEMBERS)
    name: str = Field("", max_length=200)


class GroupNameRequest(BaseModel):
    name: str = Field("", max_length=200)


class GroupPhotoRequest(BaseModel):
    #: A `data:` URL, as a profile picture is; "" takes it off.
    avatar: str = Field("", max_length=social_mod.MAX_AVATAR)


@app.post("/api/messages/groups")
async def messages_new_group(req: GroupRequest, request: Request) -> dict:
    """Start a group chat with the people picked (10.6 packet #4).

    Only people in this listener's graph, the ones the picker shows: a
    group is not a way to message a stranger the one-to-one chat would not.
    """
    _read_limit(request)
    user = _require_account(request)
    _require_can_post(user)
    # Friends only, as one-to-one (§520): a group is not a way round it.
    graph = {p["user_id"] for p in _without_apart(user, SOCIAL.following(user))
             if _mutual(user, p["user_id"])}
    picked = [u for u in dict.fromkeys(req.user_ids) if u in graph]
    if len(picked) != len(set(req.user_ids) - {user}):
        raise HTTPException(status_code=400, detail=(
            "You can start a group with people who follow you back."))
    waiting = (WAITLIST.waitlisted_among([user] + picked)
               if settings.waitlist else set())
    if waiting:
        raise HTTPException(status_code=403, detail=(
            "Messages open when you are let in off the waitlist."
            if user in waiting else
            "Somebody you picked is still on the waitlist."))
    try:
        group = MESSAGES.create_group(user, picked, req.name)
    except messages_mod.MessageError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "group": _group_view(group["id"], user)}


@app.patch("/api/messages/groups/{gid}")
async def messages_rename_group(gid: str, req: GroupNameRequest,
                                request: Request) -> dict:
    _read_limit(request)
    user = _require_account(request)
    _require_can_post(user)
    try:
        MESSAGES.rename_group(user, gid, req.name)
    except messages_mod.MessageError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True, "group": _group_view(gid, user)}


@app.post("/api/messages/groups/{gid}/photo")
async def messages_group_photo(gid: str, req: GroupPhotoRequest,
                               request: Request) -> dict:
    """A group chat's picture (10.11 packet): anybody in it may set it.

    Checked the way a profile picture is - an image from the device, under
    the size cap, through the photo check - because everybody in the group
    sees it.
    """
    _read_limit(request)
    user = _require_account(request)
    _require_can_post(user)
    if not MESSAGES.is_member(gid, user):
        raise HTTPException(status_code=404, detail="You are not in that group.")
    try:
        avatar = social_mod.clean_avatar(req.avatar)
    except social_mod.SocialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await _check_photo(request, user, avatar,
                       before=MESSAGES.group(gid).get("avatar") or "")
    try:
        MESSAGES.set_group_photo(user, gid, avatar)
    except messages_mod.MessageError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True, "group": _group_view(gid, user)}


@app.delete("/api/messages/groups/{gid}")
async def messages_leave_group(gid: str, request: Request) -> dict:
    """Leave a group. The others keep it, and are told in it."""
    _read_limit(request)
    user = _require_account(request)
    return {"ok": MESSAGES.leave_group(user, gid),
            "unread": _unread_total(user)}


# --- save for later -------------------------------------------------------

@app.get("/api/saved")
async def saved_read(request: Request,
                     folder_id: Optional[str] = Query(None, max_length=64),
                     q: str = Query("", max_length=saved_mod.MAX_QUERY),
                     minutes: Minutes = Query(0, ge=0, le=60)) -> dict:
    """The shelf, or - with `q` - whether one episode is on it.

    The second form is what draws the save control's state. It is the same
    shape as `/api/vibe`'s, and for the same reason: a control that lights up
    has to be able to ask whether it is lit without pulling the whole shelf
    down to find out.
    """
    _read_limit(request)
    user = _require_account(request)
    if q:
        return {"saved": SAVED.find(user, " ".join(q.split()), minutes) is not None}
    return {
        "folders": SAVED.folders(user),
        "items": [i.as_dict() for i in SAVED.items(user, folder_id)],
    }


@app.post("/api/saved")
async def saved_save(req: SaveRequest, request: Request) -> dict:
    """Save an episode for later. Idempotent, and the whole of the action.

    It used to answer with the offline shelf's capacity, because saving
    raised a popup asking whether to download the episode too. There is no
    download and no popup: pressing save saves, and the icon turns green.
    """
    _read_limit(request)
    user = _require_account(request)
    try:
        item = SAVED.save(user, req.query, req.minutes, title=req.title,
                          source=req.source, folder_id=req.folder_id,
                          episode=_shared_episode(req.query, req.minutes,
                                                  req.episode, user))
    except saved_mod.SavedError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # "Keep this for me" is taste, and the shelf was the only place in the app
    # holding it. Saving only: un-saving is not a negative signal, it is a
    # shelf being tidied, and reading it as a skip would punish the listeners
    # who use the feature most.
    EVENTS.record(topics_mod.Event(
        user, "save", "", req.query, topics_mod.tags_for_text(req.query)))
    # Saved while it plays: finished and kept even if they leave (§614).
    live_keep.hold(req.query, req.minutes)
    return {"ok": True, "saved": True, "item": item.as_dict()}


@app.delete("/api/saved")
async def saved_unsave(request: Request,
                       q: str = Query(..., max_length=saved_mod.MAX_QUERY),
                       minutes: Minutes = Query(0, ge=0, le=60)) -> dict:
    """Un-press the save control, which knows the episode and not a row id."""
    _read_limit(request)
    user = _require_account(request)
    return {"ok": SAVED.unsave(user, q, minutes), "saved": False}


@app.delete("/api/saved/{item_id}")
async def saved_remove(item_id: str, request: Request) -> dict:
    _read_limit(request)
    return {"ok": SAVED.remove(_require_account(request), item_id)}


@app.post("/api/saved/{item_id}/played")
async def saved_played(item_id: str, request: Request) -> dict:
    """Note that a saved episode was played, so the shelf can order itself by
    what somebody actually comes back to."""
    _read_limit(request)
    SAVED.played(_require_account(request), item_id)
    return {"ok": True}


@app.post("/api/saved/{item_id}/move")
async def saved_move(item_id: str, req: MoveRequest, request: Request) -> dict:
    _read_limit(request)
    try:
        item = SAVED.move(_require_account(request), item_id, req.folder_id)
    except saved_mod.SavedError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="No such saved episode.")
    return {"ok": True, "item": item.as_dict()}


@app.post("/api/saved/folders")
async def saved_folder_create(req: FolderRequest, request: Request) -> dict:
    _read_limit(request)
    try:
        return {"ok": True,
                "folder": SAVED.create_folder(_require_account(request), req.name,
                                              kind=req.kind)}
    except saved_mod.SavedError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/saved/folders/{folder_id}")
async def saved_folder_rename(folder_id: str, req: FolderRequest,
                              request: Request) -> dict:
    _read_limit(request)
    try:
        return {"ok": True, "folder": SAVED.rename_folder(
            _require_account(request), folder_id, req.name)}
    except saved_mod.SavedError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/saved/folders/{folder_id}")
async def saved_folder_delete(folder_id: str, request: Request) -> dict:
    """Remove a folder. Its episodes are unfiled, never deleted - see
    `SavedStore.delete_folder` for why that is the only safe direction."""
    _read_limit(request)
    return {"ok": True,
            "unfiled": SAVED.delete_folder(_require_account(request), folder_id)}


# --- sharing outside FAM --------------------------------------------------

#: Hosts a share link must never be built from, because nobody else can reach
#: them. A link to `localhost` is worse than a relative one: it looks like a
#: URL, so it gets posted, and it resolves on the recipient's own machine to
#: whatever they happen to be running.
_PRIVATE_HOSTS = ("localhost", "127.0.0.1", "0.0.0.0", "[::1]", "::1")

#: What a host is allowed to look like: a hostname or an IP, optionally with a
#: port, or a bracketed IPv6 literal.
#:
#: The `Host` header is client-supplied, and although a link built from it is
#: only ever handed back to the caller that sent it, one of the places it lands
#: is the `og:url` of `/s/<id>` - a server-rendered page served with
#: `Cache-Control: public`. `html.escape` already stops that becoming markup;
#: this stops it becoming a *different URL*. `evil.com/path?` and
#: `good.com@evil.com` are both legal header values and neither is a host.
#:
#: Refusing rather than sanitising, because a host this server does not
#: recognise is one it should not be naming in a link at all - the same answer
#: `_PRIVATE_HOSTS` gives, for the same reason.
_HOST_SHAPE = re.compile(r"^(?:[A-Za-z0-9._-]+|\[[0-9A-Fa-f:.]+\])(?::\d{1,5})?$")


def _public_base(request: Request | None = None) -> str:
    """Where this server is reachable from the internet, or "".

    **`PUBLIC_BASE_URL` first, and the request second.** This used to be the
    variable and nothing else, and that is why sharing did not work: on a
    deployment where nobody had set it - which is every deployment, since
    nothing prompts for it - `/api/share` handed back `/s/abc123`. That is a
    correct relative URL and a useless thing to send somebody. Pasted into a
    message it is not a link at all; pasted into LinkedIn it resolves against
    linkedin.com. The share feature was complete apart from the one part that
    leaves the machine.

    Deriving it from the request is `/api/health`'s own rule applied here:
    measure the thing rather than reading a setting that describes it. A
    request arrived, so this server has an address that at least one client
    outside it could reach, and that address is in the request. Behind
    Render's router the scheme is in `X-Forwarded-Proto` - the connection
    itself is plain HTTP - so a link built from `request.url` alone would be
    `http://` on an HTTPS deployment and get upgraded or blocked.

    The variable still wins when it is set, and it is still worth setting:
    it is the only way to name a host this server is *not* reached at, which
    is what a custom domain in front of a Render URL is. What changes is that
    not setting it is no longer a silently broken share.

    **The client-supplied `Host` header is used deliberately and narrowly.**
    It decides nothing but the text of a link handed back to the same caller
    that sent it: there is no trust decision here, no email, no redirect, and
    no cached response keyed on it. What it cannot be allowed to do is name a
    host that is nobody's - so a loopback or wildcard address is refused and
    reported as not public, which is exactly what a laptop is.
    """
    if settings.public_base_url:
        return settings.public_base_url
    if request is None:
        return ""
    headers = request.headers
    # First value only: a forwarded header accumulates one entry per hop, and
    # the client's own is the first.
    proto = (headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
             or request.url.scheme or "https")
    host = (headers.get("x-forwarded-host", "").split(",")[0].strip()
            or headers.get("host", "").strip()
            or request.url.netloc)
    if proto not in ("http", "https") or not host:
        return ""
    if not _HOST_SHAPE.match(host):
        return ""
    bare = host.rsplit(":", 1)[0].lower() if not host.startswith("[") else host
    bare = bare.split("]")[0].lstrip("[") if bare.startswith("[") else bare
    if bare in _PRIVATE_HOSTS or bare.endswith(".local"):
        return ""
    return f"{proto}://{host}"


def _share_url(share_id: str, request: Request | None = None) -> tuple[str, bool]:
    """The link, and whether it names a host anybody else can reach.

    Both, because a relative link is still useful inside the app and is a
    broken promise on LinkedIn. The caller decides what to do with that; what
    it must not do is invent `localhost`.
    """
    base = _public_base(request)
    return (f"{base}/s/{share_id}" if base else f"/s/{share_id}"), bool(base)


def _story_handoffs() -> dict[str, dict]:
    """Instagram's and Snapchat's native hand-offs, from this server's ids."""
    return sharing.story_handoffs(instagram_app_id=settings.instagram_app_id,
                                  snapchat_client_id=settings.snapchat_client_id)


def _with_handoffs(rendered: dict[str, dict]) -> dict[str, dict]:
    """Each rendered story destination with its hand-off, where it has one.

    A new optional field: a build that does not know it keeps the share
    sheet, so no installed client changes (`old-clients`).
    """
    for key, handoff in _story_handoffs().items():
        if key in rendered:
            rendered[key]["handoff"] = handoff
    return rendered


@app.get("/api/share/targets")
async def share_targets(request: Request) -> dict:
    """Where an episode can be sent, and what each destination can carry.

    `needs_image` is the one that changes what the client does: a story is a
    picture with a link attached, not a sentence with a URL in it, so those
    destinations take the card from `/api/share/card` instead of the text.
    """
    _read_limit(request)
    handoffs = _story_handoffs()
    return {"targets": [
        {"key": t.key, "label": t.label, "kind": t.kind,
         "needs_image": t.needs_image, "max_chars": t.max_chars,
         # Whether this destination has a URL to open at all. The rendered
         # one, with the wording in it, comes back from `/api/share`; this
         # only says which kind of hand-off a client should be ready for.
         "has_destination": bool(t.destination),
         # Whether the iOS app can hand a story straight to the platform's
         # app (`sharing.story_handoffs`) rather than the share sheet.
         "has_handoff": t.key in handoffs}
        for t in sharing.TARGETS]}


async def _share_titled(record: Optional[dict]) -> Optional[dict]:
    """The share with the title a sent episode shows (§615): the writer's
    title from the cache when it has one - kept on the row, so a share made
    before it landed is corrected once - else the stored title unless it is
    the player's seven-word stand-in, else the whole question. Never cut,
    never raises, never generates."""
    if not record:
        return record
    query = record.get("query") or ""
    minutes = max(1, as_minutes(record.get("minutes"), 1))
    # The shared episode's own title first (§612: a share names the episode
    # the sender heard), else the episode kept under the question now.
    written = ""
    if record.get("episode"):
        written = (await asyncio.to_thread(
            _kept_episode, query, minutes, record["episode"]))[0]
    if not written:
        try:
            written, _summary = await _episode_blurb(_make_pipeline(), query, minutes)
        except Exception:  # noqa: BLE001 - TTSUnavailable or anything: the stored title
            written = ""
    written = " ".join(str(written or "").split())
    if written and not sharing.is_provisional_title(written, query):
        if written != record.get("title"):
            SHARES.retitle(record["id"], written)
        return {**record, "title": written[:sharing.MAX_TITLE]}
    return {**record, "title": sharing.share_title(record.get("title") or "", query)}


@app.post("/api/share")
async def share_create(req: ShareRequest, request: Request) -> dict:
    """Make a share link and the words to send with it, per destination.

    Deliberately reachable without an account: a share link is the cheapest
    route FAM has to a listener who does not have it yet, and putting a sign-up
    in front of the act of recommending it would be a strange way to grow.
    Everything *kept* still needs an account - which is the settled boundary,
    and a share is an outbound act rather than a shelf.

    Nothing is posted anywhere. FAM holds no token for any of these platforms
    and asks for none; the phone's share sheet and the platforms' own apps do
    the posting, with the person looking at it.
    """
    _read_limit(request)
    user = _listener(request)
    try:
        share = SHARES.create(user, req.query, req.minutes, req.title,
                              episode=_shared_episode(req.query, req.minutes,
                                                      req.episode, user))
    except sharing.ShareError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # Shared while it plays: finished and kept even if they leave (§614).
    live_keep.hold(req.query, req.minutes)
    share = await _share_titled(share)
    url, public = _share_url(share["id"], request)
    rendered = {t.key: sharing.render(
        t.key, title=share["title"], question=share["query"],
        minutes=share["minutes"], url=url) for t in sharing.TARGETS}
    return {
        "share": share, "url": url,
        # Said plainly rather than left to be discovered: without
        # PUBLIC_BASE_URL this link works inside the app and nowhere else.
        "public": public,
        # Absolute where this server knows its own address, because a native
        # client is not on this origin and a relative path means nothing to
        # it. The web app fetches either happily.
        "card": _card_url(share["id"], request)
                or f"/api/share/card?share={quote(share['id'])}",
        # The player card a FAM link makes in Messages, for a story (the
        # owner's 11.12 notes): on its own as a PNG sticker, and centred on
        # a 9:16 JPEG. New fields; an installed build keeps `card`.
        "story_sticker": _share_image_url(share["id"], "sticker.png", request),
        "story_image": _share_image_url(share["id"], "story.jpg", request),
        # The link's picture (`link_preview`), for a client that hands
        # Messages or Mail the link with its picture as a rich link - the
        # tile a pasted link makes, which a link typed into `sms:` or
        # `mailto:` does not (§601).
        "preview": _share_image_url(share["id"], "preview.jpg", request),
        # The episode as a photo to post natively, the link going in the
        # first comment (§622): Facebook holds back a post that links out.
        "post": _share_image_url(share["id"], "post.jpg", request),
        "targets": _with_handoffs(rendered),
    }


@app.get("/api/share/card")
async def share_card(request: Request,
                     share: str = Query(..., max_length=64)) -> Response:
    """The story image, as SVG.

    Instagram and Snapchat stories cannot carry a link as text - they are
    pictures with a sticker on them - so without this the listener shares a
    screenshot of a player UI, which is not an invitation to anything.
    """
    _read_limit(request)
    record = await _share_titled(SHARES.get(share))
    if not record:
        raise HTTPException(status_code=404, detail="No such share.")
    person = SOCIAL.person(record["user_id"]) if record["user_id"] else {}
    svg = sharing.story_card(record["title"], record["query"],
                             record["minutes"], person.get("handle") or "")
    return Response(content=svg, media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/share/{share_id}")
async def share_read(share_id: str, request: Request) -> dict:
    """One share, for anybody holding the link.

    The API behind the landing page, and it exists separately from the page
    for IOS_APP.md's first rule: every feature is an API before it is a
    screen. A universal link opening the app has to resolve the same share the
    web page resolves, and neither client should be reading the other's HTML
    to do it.

    Unauthenticated on purpose - a share link is public by construction, which
    is the whole point of sending one. What it returns is therefore exactly
    `sharing.landing_payload`, which carries no `user_id`: authorship is
    provenance and never identity (PROBLEMS.md 95), and this is the one
    response where the listener id sits right next to the data being handed
    to a stranger.
    """
    _read_limit(request)
    record = await _share_titled(SHARES.get(share_id))
    if not record:
        raise HTTPException(status_code=404, detail="No such share.")
    return sharing.landing_payload(
        record,
        url=_share_url(share_id, request)[0],
        card_url=_card_url(share_id, request),
        image_url=_preview_url(share_id, request),
        app_store=settings.app_store_url,
    )


@app.post("/api/share/{share_id}/open")
async def share_opened(share_id: str, request: Request) -> dict:
    """Somebody actually looked at a shared episode.

    Separate from serving the page, and that is the whole design. Facebook and
    LinkedIn *fetch* a shared link to build their preview card, so counting
    the HTML serve would produce a number made mostly of crawlers - and the
    open count is the only number sharing produces, so a wrong one is worse
    than none. Crawlers do not run the page's script; this is what the page
    calls once it is running in front of a person.

    The alternative - a list of crawler user agents - is the shape PROBLEMS.md
    76 settled against: it can always be widened by one more entry, and the
    next one it misses is already written.
    """
    _read_limit(request)
    record = SHARES.get(share_id)
    if not record:
        raise HTTPException(status_code=404, detail="No such share.")
    SHARES.opened(share_id)
    return {"ok": True}


def _card_url(share_id: str, request: Request | None = None) -> str:
    """The story card, absolute where there is a host to make it absolute.

    Open Graph images are fetched by a crawler on somebody else's server, so a
    relative one is no image at all. Returning "" rather than a relative path
    is what stops `landing_head` advertising a picture that never loads - the
    same refusal `destination_for` already makes about the link itself.
    """
    base = _public_base(request)
    return f"{base}/api/share/card?share={quote(share_id)}" if base else ""


def _preview_url(share_id: str, request: Request | None = None,
                 wide: bool = False) -> str:
    """The link preview's address, absolute or "" - the same refusal as
    `_card_url`: a relative Open Graph image is no image at all. `wide` is
    the 1200x630 card Facebook's crawler is named (§621)."""
    base = _public_base(request)
    name = "wide.jpg" if wide else "preview.jpg"
    return f"{base}/api/share/{quote(share_id)}/{name}" if base else ""


def _share_image_url(share_id: str, name: str, request: Request | None = None) -> str:
    """`/api/share/<id>/<name>`, absolute where this server knows its own
    address (a native client is not on this origin), else the path."""
    path = f"/api/share/{quote(share_id)}/{name}"
    base = _public_base(request)
    return base + path if base else path


def _share_host(request: Request | None) -> str:
    """The site the player card names under its title, as Messages does."""
    base = _public_base(request)
    host = urlparse(base).hostname if base else ""
    if not host and request is not None:
        host = request.url.hostname or ""
    return host or "familiarize.net"


#: Drawn previews, newest last: (share id, title) -> (drawn at, JPEG). A
#: link is previewed once per app it is pasted into, all within minutes, so
#: a few, briefly, are enough (each is a few hundred KB); nothing is stored.
#: A hit skips the picture read as well as the drawing.
_PREVIEWS: "OrderedDict[tuple, tuple[float, bytes]]" = OrderedDict()
PREVIEW_MEMORY = 32
PREVIEW_SECONDS = 600


def _preview_picture(record: dict) -> tuple[str, Optional[bytes]]:
    """The episode's picture as the player draws it: (row id, bytes), or
    ("", None) when there is none. Never raises."""
    try:
        import thumbnails

        found = _player_picture(record.get("query") or "",
                                record.get("title") or "",
                                as_minutes(record.get("minutes")))
        # **Its own picture or none** (§621). The player borrows - a branch's
        # picture, then the facet's - because one episode at a time should
        # never play over a blank screen; a link is the opposite case: the
        # picture is all a stranger sees, and a brain-implant story went out
        # to a Facebook group under the science facet's observatory. So a
        # borrowed picture is not drawn here, and the title cover is.
        if found.get("fallback"):
            return "", None
        row = found.get("picture") or found.get("node") or ""
        if found.get("house"):
            import house_episodes

            got = house_episodes.picture_bytes(row)
            return (row, got[0]) if got else ("", None)
        if not row or not thumbnails._exists():
            return "", None
        got = thumbnails.store().image(row)
        return (row, got[0]) if got else ("", None)
    except Exception:  # noqa: BLE001 - the cover is always there
        log.exception("link preview: could not read the episode's picture")
        return "", None


def _share_logos(record: dict) -> list:
    """The team logos a shared episode's drawn pictures carry (§822): the
    player's own (`episode_logos.for_episode` over the question and title,
    under the episode's category), as `{league, key, crc}`. Never raises."""
    import episode_logos

    try:
        node = _playing_category(record.get("query") or "",
                                 as_minutes(record.get("minutes")) or 0)
        return episode_logos.for_episode(
            f"{record.get('query') or ''} {record.get('title') or ''}".strip(), node)
    except Exception:  # noqa: BLE001 - the picture is drawn without them
        log.exception("link preview: could not read the episode's logos")
        return []


async def _share_hook(record: dict) -> str:
    """The shared episode's one line - the summary a card draws - read from
    the cache, or "". Never generates, never raises."""
    try:
        _title, summary = await _episode_blurb(
            _make_pipeline(), record.get("query") or "",
            max(1, as_minutes(record.get("minutes"), 1)))
        return " ".join(str(summary or "").split())
    except Exception:  # noqa: BLE001 - the photo is drawn without it
        return ""


async def _share_drawing(share_id: str, kind: str, request: Request) -> bytes:
    """One of a share's drawn pictures (`link_preview`): "preview" (the
    square JPEG), "wide" (the 1200x630 card with the title on it, for
    Facebook), "sticker" (the player card, PNG) or "story" (the card on
    9:16, JPEG) or "post" (the 4:5 photo for a native post, §622), kept
    briefly in `_PREVIEWS`. 404 for no such share."""
    record = await _share_titled(SHARES.get(share_id))
    if not record:
        raise HTTPException(status_code=404, detail="No such share.")
    host = _share_host(request) if kind in ("sticker", "story", "post") else ""
    # The logos' crcs in the key: an approved, replaced or blocked logo is
    # a new drawing at once (§822).
    shown = await asyncio.to_thread(_share_logos, record)
    key = (share_id, record.get("title") or "", kind, host,
           tuple(f.get("crc", "") for f in shown))
    now = time.time()
    kept = _PREVIEWS.get(key)
    if kept and now - kept[0] < PREVIEW_SECONDS:
        _PREVIEWS.move_to_end(key)
        return kept[1]
    import link_preview

    import episode_logos

    _row, picture = await asyncio.to_thread(_preview_picture, record)
    logos = await asyncio.to_thread(episode_logos.picture_bytes, shown)
    title = record.get("title") or ""
    minutes = as_minutes(record.get("minutes"), 1)
    if kind == "sticker":
        data = await asyncio.to_thread(link_preview.card, picture, title, minutes, host,
                                       "", logos)
    elif kind == "story":
        data = await asyncio.to_thread(link_preview.story, picture, title, minutes, host,
                                       "", logos)
    elif kind == "wide":
        data = await asyncio.to_thread(link_preview.wide, picture, title, minutes,
                                       "", logos)
    elif kind == "post":
        hook = await _share_hook(record)
        data = await asyncio.to_thread(link_preview.post, picture, title, hook,
                                       minutes, host, logos)
    else:
        data = await asyncio.to_thread(link_preview.draw, picture, title, minutes,
                                       "", logos)
    if data is None:
        raise HTTPException(status_code=404, detail="No preview.")
    _PREVIEWS[key] = (now, data)
    _PREVIEWS.move_to_end(key)
    while len(_PREVIEWS) > PREVIEW_MEMORY:
        _PREVIEWS.popitem(last=False)
    return data


@app.get("/api/share/{share_id}/preview.jpg")
async def share_preview(share_id: str, request: Request) -> Response:
    """The picture a shared link previews with (`link_preview`, §559).

    Fetched by Messages, WhatsApp, X and the rest when the link is pasted:
    the episode's picture, square, with FAM's logo and a play button, or
    its title on FAM's ground when it has no picture. Public, like the link.
    """
    _read_limit(request)
    data = await _share_drawing(share_id, "preview", request)
    # As briefly as the page that names it: a re-written title is a new
    # picture within minutes, not an hour.
    return Response(content=data, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=300"})


@app.get("/api/share/{share_id}/wide.jpg")
async def share_wide(share_id: str, request: Request) -> Response:
    """The picture a shared link previews with on Facebook (§621): 1200x630,
    the shape Facebook draws - the picture beside the logo, the title and
    the play button. Named in the page's head only to Facebook's crawler
    (`sharing.wants_wide`); public, like the link."""
    _read_limit(request)
    data = await _share_drawing(share_id, "wide", request)
    return Response(content=data, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=300"})


@app.get("/api/share/{share_id}/post.jpg")
async def share_post(share_id: str, request: Request, download: int = 0) -> Response:
    """The episode as a photo somebody posts themselves (§622): 1080x1350,
    the picture, the title, the episode's one line and where to listen.
    Facebook holds back a post that links out; a photo with the link in the
    first comment is not held back. `?download=1` saves it as a file. FAM
    posts nothing ([no-social-posting]): a person downloads and uploads it.
    Public, like the link."""
    _read_limit(request)
    data = await _share_drawing(share_id, "post", request)
    headers = {"Cache-Control": "public, max-age=300"}
    if download:
        headers["Content-Disposition"] = (
            f'attachment; filename="fam-{re.sub(r"[^A-Za-z0-9_-]", "", share_id)}.jpg"')
    return Response(content=data, media_type="image/jpeg", headers=headers)


@app.get("/api/share/{share_id}/sticker.png")
async def share_sticker(share_id: str, request: Request) -> Response:
    """The player card a FAM link makes in Messages - the preview with the
    title and the site under it, rounded, clear outside - for Instagram to
    place on a story as a sticker (the owner's 11.12 notes)."""
    _read_limit(request)
    data = await _share_drawing(share_id, "sticker", request)
    return Response(content=data, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=300"})


@app.get("/api/share/{share_id}/story.jpg")
async def share_story(share_id: str, request: Request) -> Response:
    """The player card centred on a 1080x1920 story, for Snapchat and the
    share sheet, which take a whole picture (the owner's 11.12 notes)."""
    _read_limit(request)
    data = await _share_drawing(share_id, "story", request)
    return Response(content=data, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=300"})


#: Read once. The landing page is one small file and re-reading it per request
#: would be a disk hit in front of a stranger's first second of FAM - which is
#: the second this product cares about most.
_LANDING_TEMPLATE: str | None = None


def _landing_template() -> str:
    global _LANDING_TEMPLATE
    if _LANDING_TEMPLATE is None:
        _LANDING_TEMPLATE = (PROJECT_ROOT / "static" / "listen.html").read_text(
            encoding="utf-8")
    return _LANDING_TEMPLATE


def apple_app_site_association(team_id: str, bundle_id: str) -> Optional[dict]:
    """What iOS reads from this domain to trust the app (APP_STORE.md).

    `applinks`: a shared episode (`/s/<id>`), a mix (`/m/<id>`), a joint
    mix's invite (`/j/<token>`, §541) or an invite to the door
    (`/app?invite=<code>`, §735) opens in the app when it is installed,
    and in the browser - the landing page, which plays it, or the web app,
    which joins the mix - when it is not. `webcredentials`: the app may offer a FAM
    password saved in iCloud Keychain. None until both ids are configured.
    """
    if not (team_id and bundle_id):
        return None
    app_id = "%s.%s" % (team_id, bundle_id)
    return {
        "applinks": {"details": [{
            "appIDs": [app_id],
            "components": [{"/": "/s/*"}, {"/": "/m/*"}, {"/": "/j/*"},
                           # An invite to the app's door (§735): `/app?invite=`.
                           {"/": "/app", "?": {"invite": "?*"}}],
        }]},
        "webcredentials": {"apps": [app_id]},
    }


@app.get("/.well-known/apple-app-site-association", include_in_schema=False)
async def well_known_aasa() -> JSONResponse:
    """Served as JSON at the exact path Apple fetches, with no redirect and no
    gate: Apple's CDN asks for it without a session, waitlist or not."""
    body = apple_app_site_association(settings.apple_team_id,
                                      settings.ios_bundle_id)
    if body is None:
        raise HTTPException(status_code=404, detail="No iOS app is configured.")
    return JSONResponse(body)


@app.get("/s/{share_id}")
async def share_open(share_id: str, request: Request):
    """Where a shared link lands: one episode, and no way into the rest.

    **This used to redirect into the web app**, which handed a stranger the
    whole product - search, myFAM, Explore, an account - when what they were
    sent was one episode. The landing page is the opposite: the only control
    that works is play, and everything else is a door to the App Store.

    The episode is resolved with no new concept at all. A share row holds the
    question and the length, `pipeline.key_for` builds the cache key from
    exactly those, so the page asking `/api/audio` for them gets the sharer's
    own script back out of the shared cache. There is no episode id in this
    product and this did not add one; see the note in `sharing.py`.

    A dead link still lands here rather than redirecting, because a page that
    says the link has expired is a better answer than the front door of an app
    the person did not ask for - and because a crawler following a stale
    preview should get markup, not a bounce.

    The open is not counted here. See `share_opened`.
    """
    record = await _share_titled(SHARES.get(share_id))
    # Facebook's crawler is named the wide card (§621); everyone else the
    # square, as before.
    wide = sharing.wants_wide(request.headers.get("user-agent", ""))
    payload = sharing.landing_payload(
        record or {}, url=_share_url(share_id, request)[0],
        card_url=_card_url(share_id, request) if record else "",
        image_url=_preview_url(share_id, request, wide) if record else "",
        app_store=settings.app_store_url, wide=wide,
    )
    return HTMLResponse(
        content=sharing.render_landing(_landing_template(), payload),
        status_code=200 if record else 404,
        # A share is one episode's worth of fixed text. Cacheable, but briefly:
        # the title can be re-written when an episode is regenerated. The
        # head differs for Facebook's crawler, so a cache must not hand one
        # reader the other's page.
        headers={"Cache-Control": "public, max-age=300",
                 "Vary": "User-Agent"},
    )


@app.get("/api/entitlements")
async def entitlements_read(request: Request) -> dict:
    """What this listener may do, and how much of it is left.

    Works without an account, because an anonymous listener is on a tier too
    and needs to be told what it allows - a limit nobody can see coming is
    indistinguishable from a bug when it arrives.
    """
    _read_limit(request)
    user = _listener(request)
    tier_name = _tier(request)
    return {
        "enforced": quotas.settings_enforcing(),
        **entitlements.describe(tier_name),
        "usage": _quota_snapshot(user, tier_name),
    }


def _archive_report() -> dict:
    """`history_archive.report`, never raising (§308)."""
    try:
        import history_archive

        return history_archive.report()
    except Exception as exc:  # noqa: BLE001 - a report is never load-bearing
        log.warning("could not report the archive: %s", exc)
        return {"enabled": False, "error": type(exc).__name__}


def _wikipedia_report() -> dict:
    """`wikimedia.report`, never raising (§278)."""
    try:
        import wikimedia

        return wikimedia.report()
    except Exception as exc:  # noqa: BLE001 - a report is never load-bearing
        log.warning("could not report the reference look: %s", exc)
        return {"enabled": False, "error": type(exc).__name__}


def _licences_report() -> dict:
    """`provider_usage.licences`, never raising: health reports, it does not
    fail on a report.

    Only the verdict and which services: `/api/health` is open to anybody
    (the waitlist lets it through), so the plans, prices and what to buy stay
    on `/admin`'s outside-services table (§207 review)."""
    try:
        import provider_usage

        full = provider_usage.licences()
        return {"commercial_ready": full["commercial_ready"],
                "non_commercial_in_use": full["non_commercial_in_use"]}
    except Exception as exc:  # noqa: BLE001
        log.warning("could not read licences: %s", exc)
        return {"error": str(exc)}


@app.get("/api/plans")
async def plans_read(request: Request) -> dict:
    """Every tier and every feature, for a pricing screen.

    Deliberately has no prices in it. A number here and a number in App Store
    Connect are two places for one fact, and the one that is wrong is always
    the one the listener is reading - so the price comes from the store's own
    product metadata, which is also the only place it can be right per country.
    """
    _read_limit(request)
    return {**entitlements.catalogue(), "current": _tier(request),
            # Whether a limit can refuse anybody on this deploy, and whether
            # anything sells a way past one (§207). The plans screen and the
            # limit card word themselves from these rather than guessing:
            # "everything is free" is false the day quotas are on, and a
            # "See plans" button with no checkout behind it is a dead end.
            "enforced": bool(settings.enforce_quotas),
            # §656: true once Stripe is configured on this deploy.
            "checkout": billing.configured(),
            **_billing_snapshot(request, await _stripe_prices())}


async def _stripe_prices() -> dict:
    """Stripe's prices, off the event loop: a cache miss is up to three
    network reads, and a slow Stripe must never stall the audio."""
    if not billing.configured():
        return {}
    try:
        return await asyncio.to_thread(billing.prices)
    except Exception:  # noqa: BLE001 - a price read never fails the sheet
        log.exception("could not read Stripe's prices")
        return {}


def _billing_snapshot(request: Request, priced: dict) -> dict:
    """What is for sale and what this listener has (§656). Prices come from
    Stripe (`_stripe_prices`), never from here; a plan Stripe could not
    price has no number."""
    listener = getattr(request.state, "listener", None)
    user = listener.user_id if listener is not None and \
        listener.is_authenticated else ""
    selling = billing.for_sale()
    offers = [{"plan": p, "label": billing.PLAN_LABELS[p],
               "blurb": billing.PLAN_BLURBS[p],
               "price": (priced.get(p) or {}).get("display", ""),
               "for_sale": p in selling,
               # §657: the iPhone app sells the same plan through the App
               # Store under this product id; its price is Apple's.
               "apple_product": apple_iap.product_id(p),
               "seats": billing.FAM_SEATS if p == "fam" else 1}
              for p in billing.PLANS]
    mine = None
    if user:
        try:
            sub = BILLING.subscription(user)
            owner = BILLING.fam_owner(user)
            own = BILLING.own_plan(user)
            mine = {
                "plan": own, "status": (sub or {}).get("status", ""),
                # "stripe" or "apple" (§657): an App Store subscription is
                # managed in the iPhone's settings, not Stripe's portal.
                "store": (sub or {}).get("source", "") if own else "",
                "renews_at": (sub or {}).get("period_end", 0.0),
                "manage": bool((sub or {}).get("customer")),
                # Whose plan, by name - never their account id
                # (`listener-id-server`).
                "fam_member_of": (_fam_owner_name(owner)
                                  if owner and BILLING.own_plan(owner) == "fam" else ""),
                "fam_members": len(BILLING.fam_members(user)) if own == "fam" else 0,
            }
        except Exception:  # noqa: BLE001
            log.exception("could not read the subscription for %r", user)
    student = None
    if user:
        try:
            found = BILLING.student(user)
            # §658: whether the Student plan may be bought, and until when.
            student = {"verified": found["verified"], "email": found["email"],
                       "expires": found["expires"]}
        except Exception:  # noqa: BLE001
            log.exception("could not read the student check for %r", user)
    return {"offers": offers, "subscription": mine, "student": student}


class StudentStart(BaseModel):
    email: str = Field(..., max_length=254)


class StudentConfirm(BaseModel):
    code: str = Field(..., max_length=12)


@app.post("/api/billing/student")
async def student_start(req: StudentStart, request: Request) -> dict:
    """Email a code to a .edu address (§658). The Student plan is sold only
    to an account that has entered one, for a year at a time."""
    _read_limit(request)
    _rate_limit(request)
    user = _require_account(request)
    if not mail_mod.status().get("available"):
        raise HTTPException(status_code=503,
                            detail="FAM can't send email right now, so a school "
                                   "email can't be checked. Try again later.")
    try:
        code = BILLING.start_student(user, req.email)
    except billing.BillingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    mail_mod.send_later(
        req.email.strip().lower(), "Your FAM student code",
        f"Your FAM student code is {code}.\n\n"
        "Enter it in FAM to get the Student plan. It works for 15 minutes.\n"
        "If you didn't ask for it, you can ignore this email.")
    return {"ok": True, "sent_to": req.email.strip().lower()}


@app.post("/api/billing/student/confirm")
async def student_confirm(req: StudentConfirm, request: Request) -> dict:
    _read_limit(request)
    user = _require_account(request)
    try:
        found = BILLING.confirm_student(user, req.code)
    except billing.BillingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"verified": found["verified"], "expires": found["expires"]}


class CheckoutRequest(BaseModel):
    plan: str = Field(..., max_length=16)


def _billing_return(request: Request, outcome: str) -> str:
    return _public_base(request).rstrip("/") + APP_PATH + "?billing=" + outcome


@app.post("/api/billing/checkout")
async def billing_checkout(req: CheckoutRequest, request: Request) -> dict:
    """A Stripe Checkout page for one plan (§656). The app opens the URL; the
    plan changes when Stripe's webhook says it was paid, never on return."""
    _read_limit(request)
    _rate_limit(request)
    user = _require_account(request)
    if entitlements.at_least(_tier(request), "unlimited"):
        raise HTTPException(status_code=400,
                            detail="Your account is already unlimited.")
    if BILLING.own_plan(user):
        raise HTTPException(status_code=409,
                            detail="You already have a plan. Manage it to change it.")
    # §658: the Student plan is for a verified .edu address only.
    if req.plan == "student" and not BILLING.student_verified(user):
        raise HTTPException(status_code=403,
                            detail="Verify your school email to get the Student plan.",
                            headers={"X-FAM-Student": "verify"})
    account = ACCOUNTS.account(user) or {}
    sub = BILLING.subscription(user) or {}
    try:
        url = await asyncio.to_thread(
            billing.create_checkout, user, req.plan,
            _billing_return(request, "done"), _billing_return(request, "cancelled"),
            email=account.get("email", ""), customer=sub.get("customer", ""))
    except billing.BillingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"url": url}


@app.post("/api/billing/portal")
async def billing_portal(request: Request) -> dict:
    """Stripe's page for changing card or plan, or cancelling (§656)."""
    _read_limit(request)
    user = _require_account(request)
    sub = BILLING.subscription(user) or {}
    try:
        url = await asyncio.to_thread(billing.create_portal, sub.get("customer", ""),
                                      _billing_return(request, "managed"))
    except billing.BillingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"url": url}


@app.post("/api/billing/webhook")
async def billing_webhook(request: Request) -> dict:
    """Stripe's events (§656): the only thing that changes a paid plan.
    Signed or refused; a repeat changes nothing."""
    payload = await request.body()
    try:
        event = billing.verify_signature(
            payload, request.headers.get("stripe-signature", ""),
            billing._webhook_secret())
    except billing.BillingError as exc:
        log.warning("stripe webhook refused: %s", exc)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        done = await asyncio.to_thread(BILLING.apply, event)
    except Exception as exc:  # noqa: BLE001 - Stripe retries a 500
        log.exception("could not apply stripe event %s", event.get("id"))
        pipeline_errors.record("billing", "webhook", str(exc), str(event.get("type")))
        raise HTTPException(status_code=500, detail="Not applied.") from exc
    log.info("stripe %s: %s", event.get("type"), done)
    return {"ok": True}


class AppleTransactionRequest(BaseModel):
    transaction: str = Field(..., max_length=20000)


@app.get("/api/billing/apple")
async def apple_purchase_setup(request: Request) -> dict:
    """What the iPhone app needs before it shows Apple's sheet (§657): the
    `appAccountToken` this account buys with, and each plan's product id."""
    _read_limit(request)
    user = _require_account(request)
    token = apple_iap.account_token(user)
    BILLING.remember_apple_token(token, user)
    sub = BILLING.subscription(user) or {}
    return {"token": token, "products": apple_iap.products(),
            # §658: the app offers Student only once this is true.
            "student_verified": BILLING.student_verified(user),
            "own_plan": BILLING.own_plan(user),
            "store": sub.get("source", "") if BILLING.own_plan(user) else ""}


@app.post("/api/billing/apple")
async def apple_purchase(req: AppleTransactionRequest, request: Request) -> dict:
    """A StoreKit 2 transaction the app just bought or restored (§657). The
    JWS is checked against Apple's pinned root, and its `appAccountToken`
    must be this account's - a transaction from somebody else's phone buys
    nothing."""
    _read_limit(request)
    user = _require_account(request)
    try:
        payload = apple_iap.verify(req.transaction)
        sub = apple_iap.subscription_from(payload)
    except apple_iap.AppleError as exc:
        log.warning("apple purchase refused for %s: %s", user, exc)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    token = apple_iap.account_token(user)
    if sub["token"] != token:
        log.warning("apple purchase for another account refused (%s)", user)
        raise HTTPException(status_code=403,
                            detail="That purchase belongs to another FAM account.")
    BILLING.remember_apple_token(token, user)
    if sub["plan"] == "student" and not BILLING.student_verified(user):
        # Apple has already charged them, so the plan is theirs; the app
        # offers Student only after the check (§658), so this is a build
        # that skipped it, and is worth seeing.
        log.warning("apple student plan bought without a verified .edu: %s", user)
    BILLING.record_apple(user, sub)
    log.info("apple %s: %s on %s (%s)", sub["environment"], user, sub["plan"], sub["status"])
    return {"ok": True, "plan": sub["plan"], "status": sub["status"],
            "tier": _tier(request)}


#: Notification types that mean the subscription is in a billing grace
#: period: still paid, while Apple retries the card.
APPLE_GRACE = ("DID_FAIL_TO_RENEW",)


@app.post("/api/billing/apple/notifications")
async def apple_notifications(request: Request) -> dict:
    """App Store Server Notifications v2 (§657): renewals, lapses, refunds.
    Signed or refused; the transaction inside decides the plan."""
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("The notification is not an object.")
        note = apple_iap.verify(str(body.get("signedPayload") or ""))
        data = note.get("data") or {}
        if not data.get("signedTransactionInfo"):
            # A TEST notification (App Store Connect's "Request a test
            # notification"), or one about no transaction: signed, so
            # answered 200, and nothing to change.
            log.info("apple notification %s without a transaction",
                     note.get("notificationType"))
            return {"ok": True}
        transaction = apple_iap.verify(str(data.get("signedTransactionInfo") or ""))
        renewal = (apple_iap.verify(str(data["signedRenewalInfo"]))
                   if data.get("signedRenewalInfo") else None)
        grace = (note.get("notificationType") in APPLE_GRACE
                 and note.get("subtype") == "GRACE_PERIOD")
        sub = apple_iap.subscription_from(transaction, renewal, grace=grace)
    except (apple_iap.AppleError, ValueError) as exc:
        log.warning("apple notification refused: %s", exc)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    user = (BILLING.user_for_apple_token(sub["token"])
            or BILLING.user_for_subscription("apple:" + sub["original"]))
    if not user:
        # Bought before the account fetched its token, or a test
        # notification: nothing to change, and a 200 so Apple stops retrying.
        log.info("apple notification for nobody we know (%s)", note.get("notificationType"))
        return {"ok": True}
    BILLING.record_apple(user, sub)
    log.info("apple %s %s: %s %s", note.get("notificationType"), note.get("subtype") or "",
             user, sub["status"])
    return {"ok": True}


class FamJoinRequest(BaseModel):
    code: str = Field(..., max_length=20)


def _fam_owner_name(owner: str) -> str:
    who = SOCIAL.person(owner) or {}
    return who.get("name") or who.get("handle") or "a FAM plan"


def _fam_ref(owner: str, member: str) -> str:
    return hashlib.sha256(f"fam:{owner}:{member}".encode()).hexdigest()[:16]


@app.get("/api/billing/fam")
async def fam_plan_read(request: Request) -> dict:
    """The FAM plan's people, for its payer; or whose plan this account is on."""
    _read_limit(request)
    user = _require_account(request)
    members = BILLING.fam_members(user)
    people = []
    for member in members:
        who = SOCIAL.person(member) or {}
        # A reference, never the id (`listener-id-server`).
        people.append({"name": who.get("name") or "", "handle": who.get("handle") or "",
                       "ref": _fam_ref(user, member)})
    owner = BILLING.fam_owner(user)
    on = SOCIAL.person(owner) or {} if owner else {}
    return {"owner": BILLING.own_plan(user) == "fam", "seats": billing.FAM_SEATS,
            "members": people,
            "member_of": {"name": on.get("name") or "", "handle": on.get("handle") or ""}
            if owner else None}


@app.post("/api/billing/fam/invite")
async def fam_plan_invite(request: Request) -> dict:
    _read_limit(request)
    user = _require_account(request)
    try:
        return {"code": BILLING.fam_invite(user)}
    except billing.BillingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/billing/fam/join")
async def fam_plan_join(req: FamJoinRequest, request: Request) -> dict:
    _read_limit(request)
    _rate_limit(request)
    user = _require_account(request)
    try:
        BILLING.fam_join(user, req.code)
    except billing.BillingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@app.post("/api/billing/fam/leave")
async def fam_plan_leave(request: Request) -> dict:
    _read_limit(request)
    user = _require_account(request)
    return {"ok": BILLING.fam_leave(user)}


@app.delete("/api/billing/fam/{member}")
async def fam_plan_remove(member: str, request: Request) -> dict:
    """The payer takes somebody off their FAM plan."""
    _read_limit(request)
    user = _require_account(request)
    for member_id in BILLING.fam_members(user):
        if _fam_ref(user, member_id) == member:
            return {"ok": BILLING.fam_remove(user, member_id)}
    return {"ok": False}


@app.get("/api/voices")
async def voices(request: Request) -> dict:
    """Voices this server can speak in, best first, and this listener's.

    `selected` is the voice their searches are spoken in (§147) - chosen on
    the search page or under Listening in Settings, and nowhere else. Every
    other surface is spoken in a voice drawn from the bank per episode, so
    this is the only voice a listener ever picks.
    """
    listed = [v.as_dict() for v in list_voices()]
    default = default_voice()
    chosen = _chosen_voice(_listener(request))
    selected = default
    if chosen:
        selected = next((v["id"] for v in listed
                         if voice_bank.slug_of(v["id"]) == chosen), default)
    return {
        "default": default,
        "selected": selected,
        "store": VOICE_STORE["dir"],
        "voices": listed,
    }


class VoiceChoice(BaseModel):
    voice: str = Field(..., max_length=80)


@app.post("/api/voices/choice")
async def choose_voice(req: VoiceChoice, request: Request) -> dict:
    """Keep the voice this listener's searches are spoken in (§147).

    Kept on the listener's server-minted id, account or not: it is a setting
    about how search sounds, not something the ranker learns from.
    """
    _read_limit(request)
    # The built-in voice's old name is still accepted from an installed
    # client that listed it (§703): it is kept as "no choice", the house voice.
    if not (voice_bank.is_default(req.voice) or voice_bank.known(req.voice)):
        raise HTTPException(status_code=400, detail="That voice is not in the bank.")
    slug = voice_bank.slug_of(req.voice)
    voice_bank.bank().choose(_listener(request),
                             "" if voice_bank.is_default(slug) else slug)
    return {"ok": True, "voice": req.voice}


class BankVoiceRequest(BaseModel):
    slug: str = Field(..., max_length=40)
    label: str = Field(..., max_length=40)
    description: str = Field("", max_length=160)
    #: The reference recording, a WAV, base64-encoded.
    audio: str = Field(..., max_length=12 * 1024 * 1024)
    #: consent, commercial_use and synthetic_voice_cleared, each "yes".
    rights: dict
    replace: bool = False


def _totals_report() -> dict:
    try:
        import demographic_totals

        return demographic_totals.report()
    except Exception:  # noqa: BLE001 - a report is never load-bearing
        return {}


@app.get("/api/admin/totals")
async def admin_totals(request: Request, week: str = "") -> dict:
    """The totals about groups of listeners (§415): only cells of 100 or more,
    never a person. Admin only."""
    _require_admin(request)
    import demographic_totals

    if not demographic_totals.exists():
        return {"weeks": [], "cells": [], "min_group": demographic_totals.MIN_GROUP}
    weeks = demographic_totals.store().weeks()
    chosen = week if week in weeks else (weeks[0] if weeks else "")
    return {"weeks": weeks, "week": chosen, "min_group": demographic_totals.MIN_GROUP,
            "cells": demographic_totals.store().week(chosen) if chosen else []}


@app.get("/api/admin/voices")
async def admin_voices(request: Request) -> dict:
    """The voice bank as stored. Admin only, like `/api/usage`."""
    _require_admin(request)
    return {"voices": [v.as_dict() | {"sha256": v.sha256, "added": v.added}
                       for v in voice_bank.catalogue()]}


class ExpressionTrialRequest(BaseModel):
    #: One of `expression_trial.PASSAGES`, in one of its two wordings...
    passage: str = Field("", max_length=40)
    wording: str = Field("written", max_length=12)
    #: ...or the admin's own words.
    text: str = Field("", max_length=4000)
    voice: str = Field("", max_length=60)
    #: One of `expression_trial.settings()`, or the two numbers themselves.
    setting: str = Field("", max_length=20)
    exaggeration: Optional[float] = None
    cfg_weight: Optional[float] = None


@app.get("/api/admin/voice/expression")
async def admin_expression_trial(request: Request) -> dict:
    """What /admin's "How much feeling" offers: the settings (today's
    marked), the passages in both wordings, and the bank's voices."""
    _require_admin(request)
    import expression_trial

    return expression_trial.describe()


@app.post("/api/admin/voice/expression")
async def admin_hear_expression(req: ExpressionTrialRequest, request: Request) -> dict:
    """Say one passage in one voice at one setting, as an episode would be
    said, and answer the audio. One take a call, so the page asks for each
    in turn. Changes no setting and keeps nothing."""
    _require_admin(request)
    import expression_trial
    import voice_check

    try:
        return await expression_trial.take(
            passage=req.passage, wording=req.wording, text=req.text,
            voice=req.voice, setting=req.setting,
            exaggeration=req.exaggeration, cfg_weight=req.cfg_weight)
    except expression_trial.TrialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except voice_check.VoiceCheckUnavailable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - the voice's own words
        raise HTTPException(status_code=502, detail=(
            f"The voice could not be heard: {exc}")[:400]) from exc


@app.post("/api/admin/voices")
async def admin_add_voice(req: BankVoiceRequest, request: Request) -> dict:
    """Add a voice to the bank (§147). `tools/voice_bank.py add` calls this.

    A recording that opens in silence or is quiet is trimmed and levelled
    first (§328) and `mastered` says by how much; one that passes as it is
    is kept byte for byte and `mastered` is None.
    """
    _require_admin(request)
    try:
        audio = base64.b64decode(req.audio, validate=True)
        audio, mastered = voice_bank.prepare_upload(audio)
        added = voice_bank.bank().add(req.slug, req.label, audio, req.rights,
                                      description=req.description,
                                      replace=req.replace)
    except (ValueError, voice_bank.VoiceBankError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _redeal_voices()
    return {"ok": True, "voice": added.as_dict(), "mastered": mastered}


@app.delete("/api/admin/voices/{slug}")
async def admin_remove_voice(slug: str, request: Request) -> dict:
    """Take a voice out of the bank. Episodes already given it keep their
    kept audio; a play that needs it voiced again draws another (§147)."""
    _require_admin(request)
    bank = voice_bank.bank()
    # The last voice stays (§703): an empty bank is spoken in the recording
    # the workers are built with, which is no longer a voice of the app.
    if bank.get(slug) is not None and len(bank.voices()) == 1:
        raise HTTPException(
            status_code=400,
            detail="This is the only voice in the bank. Add another before "
                   "removing it - FAM has to speak in something.")
    removed = bank.remove(slug)
    _redeal_voices()
    return {"ok": removed}


def _redeal_voices() -> int:
    """When the bank's voices differ from the ones unheard episodes were
    dealt from, deal them again (§333): myFAM and DailyFAM episodes written
    before a voice was added would otherwise keep the old bank's draw - the
    default, for a bank that held nothing else - for their whole week.
    At boot and after every change on /admin. Never raises."""
    try:
        bank = voice_bank.bank()
        signature = voice_bank.redeal_signature()
        if bank.dealt(signature):
            return 0
        cleared = (SCRIPT_CACHE.redeal_voices()
                   if hasattr(SCRIPT_CACHE, "redeal_voices") else 0)
        bank.mark_dealt(signature)
        log.info("voice bank is now %s: %d unheard episodes will draw a voice "
                 "from it", signature, cleared)
        return cleared
    except Exception:  # noqa: BLE001 - an old draw still plays
        log.exception("could not re-deal episode voices")
        return 0


class PronunciationRequest(BaseModel):
    name: str = Field(..., max_length=60)
    say: str = Field(..., max_length=120)


class HearRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)


class LocalOutletRequest(BaseModel):
    name: str = Field("", max_length=120)
    homepage: str = Field(..., max_length=500)
    town: str = Field("", max_length=120)
    county: str = Field("", max_length=120)
    region: str = Field("", max_length=120)
    country: str = Field("US", max_length=2)
    scope: str = Field("town", max_length=10)
    feed_url: str = Field("", max_length=500)


class LocalExcludeRequest(BaseModel):
    host: str = Field(..., max_length=255)
    reason: str = Field("the publisher asked", max_length=200)


@app.get("/api/admin/local-news")
async def admin_local_news(request: Request) -> dict:
    """The local news collector (§194): every outlet, its state and why,
    troubled ones first, and the totals. Admin only."""
    _require_admin(request)
    return {"report": local_news_mod.report(),
            "outlets": local_news_mod.admin_rows()}


@app.post("/api/admin/local-news/outlets")
async def admin_add_local_outlet(req: LocalOutletRequest,
                                 request: Request) -> dict:
    """File an outlet for a town or county. Its feed is found on the next
    poll; nothing else needs saying. Admin only."""
    _require_admin(request)
    outlet_id = local_news_mod.store().add_outlet(
        req.name, req.homepage, town=req.town, county=req.county,
        region=req.region, country=req.country, scope=req.scope,
        source="admin", feed_url=req.feed_url)
    if outlet_id is None:
        raise HTTPException(status_code=400, detail=(
            "That homepage was refused: it must start with http:// or "
            "https://, and the publisher must not be on the do-not-use list."))
    return {"ok": True, "id": outlet_id}


@app.post("/api/admin/local-news/exclude")
async def admin_exclude_local_outlet(req: LocalExcludeRequest,
                                     request: Request) -> dict:
    """Never read this publisher again - for a publisher who objects.
    Admin only."""
    _require_admin(request)
    local_news_mod.store().exclude(req.host, req.reason)
    return {"ok": True}


@app.get("/api/admin/pronunciations")
async def admin_pronunciations(request: Request) -> dict:
    """How the voice says hard names (§165): every respelling on file, and
    who said it - the brief, the writer, or an admin. Admin only."""
    _require_admin(request)
    import wiki_pronounce

    bank = voice_bank.bank()
    rows = bank.pronunciations()
    # What Wikipedia said about each name (10.16 #6), beside it.
    try:
        checks = {c["name"]: c for c in bank.pronunciation_checks()}
    except Exception:  # noqa: BLE001 - advice, never the list itself
        checks = {}
    for row in rows:
        if row["name"] in checks:
            row["wikipedia"] = checks[row["name"]]
    _attach_voice_checks(bank, rows, "name")
    import pronounce_flags
    import voice_check

    # Which are worth a listen, and what an admin heard (§707).
    counts = pronounce_flags.attach(bank, rows)
    return {"pronunciations": rows,
            "wikipedia": {"enabled": wiki_pronounce.enabled(),
                          **dict(wiki_pronounce.STATE)},
            "hearing": dict(voice_check.STATE),
            "flagging": {**pronounce_flags.state(bank), "counts": counts}}


def _attach_voice_checks(bank, rows: list, field: str) -> None:
    """What the voice was last heard to say for each row (§325), beside it."""
    try:
        heard = {c["word"]: c for c in bank.voice_checks()}
    except Exception:  # noqa: BLE001 - advice, never the list itself
        return
    for row in rows:
        if row[field] in heard:
            row["voice"] = heard[row[field]]


async def _hear(name: str) -> dict:
    import voice_check

    try:
        return await voice_check.check(name.strip(), with_audio=True)
    except voice_check.VoiceCheckUnavailable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - the voice's own words
        raise HTTPException(status_code=502, detail=(
            f"The voice could not be heard: {exc}")[:400]) from exc


@app.post("/api/admin/pronunciations/hear")
async def admin_hear_pronunciation(req: HearRequest, request: Request) -> dict:
    """Say one word with the production voice, hear it back with a phoneme
    recogniser, and compare (§325, `voice_check.py`). Returns the audio too,
    so a person can judge what the comparison only estimates. Changes
    nothing in the lexicon."""
    _require_admin(request)
    return await _hear(req.name)


class FlagRunRequest(BaseModel):
    #: Also hear the unheard names, respelled and as spelled (the voice).
    hear: bool = False
    #: Also have Hermione read the names it has not (a model, a few cents).
    agent: bool = False


class VerdictRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    #: "right", "wrong", or "" to take a verdict back.
    verdict: str = Field("", max_length=10)


@app.post("/api/admin/pronunciations/flags")
async def admin_flag_pronunciations(req: FlagRunRequest, request: Request) -> dict:
    """Find the respellings worth a listen (§707, `pronounce_flags.py`):
    code reads every one now; `hear` and `agent` start the voice's and
    Hermione's reads in the background. Changes no respelling."""
    _require_admin(request)
    import pronounce_flags

    bank = voice_bank.bank()
    out = {"code": await asyncio.to_thread(pronounce_flags.run_code, bank)}
    if req.hear:
        out["hear_queued"] = pronounce_flags.hear_in_background(bank)
    if req.agent:
        status = pronounce_flags.agent_status()
        out["agent_queued"] = (pronounce_flags.read_in_background(bank, SCRIPT_CACHE)
                               if status["may_run"] else 0)
        out["agent_why_not"] = status["why_not"]
    out["state"] = pronounce_flags.state(bank)
    return out


@app.post("/api/admin/pronunciations/verdict")
async def admin_pronunciation_verdict(req: VerdictRequest, request: Request) -> dict:
    """What an admin heard of one name's respelling as it stands (§707):
    "right" retires its flags, "wrong" keeps it in the queue until the
    respelling changes. The respelling itself is untouched."""
    _require_admin(request)
    import pronounce_flags

    try:
        return pronounce_flags.verdict(voice_bank.bank(), req.name.strip(),
                                       req.verdict.strip())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/admin/pronunciations/hear-sentence")
async def admin_hear_in_sentence(req: HearRequest, request: Request) -> dict:
    """Say one name inside a sentence, as an episode would (§707): the
    sentence it was last met in, else a fixed one. A word alone is where
    this voice garbles most, so this is the audio to judge by. Keeps
    nothing."""
    _require_admin(request)
    import pronounce_flags
    import voice_check

    try:
        return await pronounce_flags.hear_in_sentence(req.name.strip(), SCRIPT_CACHE)
    except voice_check.VoiceCheckUnavailable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - the voice's own words
        raise HTTPException(status_code=502, detail=(
            f"The voice could not be heard: {exc}")[:400]) from exc


@app.post("/api/admin/pronunciations/hear-all")
async def admin_hear_all_pronunciations(request: Request) -> dict:
    """Hear every name on file in the background (§325), the ones never
    heard first; at most `voice_check.MAX_PER_RUN` a run."""
    _require_admin(request)
    import voice_check

    bank = voice_bank.bank()
    heard = {c["word"]: c["at"] for c in bank.voice_checks()}
    names = sorted((r["name"] for r in bank.pronunciations()),
                   key=lambda n: heard.get(n, 0))
    return {"queued": voice_check.run_in_background(names),
            "state": dict(voice_check.STATE)}


@app.get("/api/admin/hard-words")
async def admin_hard_words(request: Request) -> dict:
    """Words in recent episodes the voice may not know (§325,
    `hard_words.py`): not in the CMU pronouncing dictionary and not
    respelled, most used first, with what the voice was heard to say."""
    _require_admin(request)
    import hard_words
    import voice_check

    bank = voice_bank.bank()
    # A word respelled since the scan is no longer the voice's guess.
    respelled = {w.lower() for n in pronunciation.lexicon().entries() for w in n.split()}
    rows = [r for r in bank.hard_words() if r["word"].lower() not in respelled]
    _attach_voice_checks(bank, rows, "word")
    return {"words": rows, "scan": dict(hard_words.STATE),
            "dictionary": hard_words.available(),
            "hearing": dict(voice_check.STATE)}


@app.post("/api/admin/hard-words/scan")
async def admin_scan_hard_words(request: Request) -> dict:
    """Read recent episodes for words the voice may not know, in the
    background. Never on an episode's path."""
    _require_admin(request)
    import hard_words

    return {"started": hard_words.scan_in_background(SCRIPT_CACHE),
            "scan": dict(hard_words.STATE)}


@app.post("/api/admin/hard-words/ok")
async def admin_hard_word_ok(req: HearRequest, request: Request) -> dict:
    """An admin heard this word and it is fine: never listed again."""
    _require_admin(request)
    voice_bank.bank().hard_word_ok(req.name.strip())
    return {"ok": True}


@app.post("/api/admin/hard-words/hear-all")
async def admin_hear_hard_words(request: Request) -> dict:
    """Hear the most-used listed words in the background (§325)."""
    _require_admin(request)
    import voice_check

    bank = voice_bank.bank()
    heard = {c["word"] for c in bank.voice_checks()}
    words = [r["word"] for r in bank.hard_words() if r["word"] not in heard]
    return {"queued": voice_check.run_in_background(words),
            "state": dict(voice_check.STATE)}


@app.post("/api/admin/pronunciations/wikipedia")
async def admin_check_pronunciations(request: Request,
                                     force: bool = Query(False)) -> dict:
    """Check every name on file against Wikipedia, in the background
    (10.16 #6). A model's guess Wikipedia disagrees with is replaced; an
    admin's is only shown beside Wikipedia's. Names checked in the last
    month are skipped unless `force`."""
    _require_admin(request)
    import wiki_pronounce

    if not wiki_pronounce.enabled():
        raise HTTPException(status_code=409, detail=(
            "The Wikipedia look is off on this server (WIKIPEDIA=0), so "
            "nothing can be checked."))
    return {"queued": wiki_pronounce.check_all(force=force),
            "state": dict(wiki_pronounce.STATE)}


@app.get("/api/admin/pronunciations/wikipedia")
async def admin_lookup_pronunciation(request: Request,
                                     name: str = Query(..., max_length=60)) -> dict:
    """How Wikipedia says one name, for the admin's form (10.16 #6). Asks
    now and keeps the answer; changes nothing in the lexicon."""
    _require_admin(request)
    import wiki_pronounce

    if not wiki_pronounce.enabled():
        raise HTTPException(status_code=409, detail=(
            "The Wikipedia look is off on this server (WIKIPEDIA=0)."))
    return await asyncio.to_thread(wiki_pronounce.check, name.strip(), False)


@app.post("/api/admin/pronunciations")
async def admin_set_pronunciation(req: PronunciationRequest,
                                  request: Request) -> dict:
    """Fix how the voice says one name. An admin's respelling is never
    replaced by a model's, and applies from the next sentence spoken."""
    _require_admin(request)
    try:
        name, say = pronunciation.lexicon().set(req.name, req.say)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "name": name, "say": say}


@app.delete("/api/admin/pronunciations/{name}")
async def admin_remove_pronunciation(name: str, request: Request) -> dict:
    """Forget one respelling; the voice reads that name as spelled again."""
    _require_admin(request)
    return {"ok": pronunciation.lexicon().remove(name)}


class PronunciationUpload(BaseModel):
    csv: str = Field(..., max_length=2_000_000)


class StressTrialRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    #: A respelling to hear instead of the one on file - an uploaded proposal.
    say: Optional[str] = Field(None, max_length=120)
    sentence: bool = False


@app.get("/api/admin/pronunciations/export")
async def admin_export_pronunciations(request: Request) -> Response:
    """Every respelling on file as a CSV, with Wikipedia's reading and a
    sentence each name was met in, for a reviewer outside FAM (§549)."""
    _require_admin(request)
    import pronounce_review

    body = await asyncio.to_thread(
        pronounce_review.export_csv, voice_bank.bank(), SCRIPT_CACHE)
    stamp = time.strftime("%Y-%m-%d")
    return Response(body, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="fam-pronunciations-{stamp}.csv"'})


@app.get("/api/admin/pronunciations/review-prompt")
async def admin_pronunciation_review_prompt(request: Request) -> dict:
    """The fixed prompt that goes with a download (§549)."""
    _require_admin(request)
    import pronounce_review

    return {"prompt": pronounce_review.PROMPT}


@app.post("/api/admin/pronunciations/import")
async def admin_import_pronunciations(req: PronunciationUpload,
                                      request: Request) -> dict:
    """Read a reviewer's CSV into proposals beside what is on file (§549).
    Changes nothing: an admin accepts each one, which saves it as theirs."""
    _require_admin(request)
    import pronounce_review

    stored = {r["name"]: (r["say"], r["source"]) for r in voice_bank.bank().pronunciations()}
    try:
        return pronounce_review.read_upload(req.csv, stored)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/admin/pronunciations/hear-variants")
async def admin_hear_stress_variants(req: StressTrialRequest,
                                     request: Request) -> dict:
    """Say one name's respelling four ways - as the voice gets it now, and
    three spellings that might carry its stress - and hear each back (§549).
    Keeps nothing."""
    _require_admin(request)
    import pronounce_review
    import voice_check

    say = None
    if req.say:
        pair = pronunciation.clean(req.name, req.say)
        if not pair:
            raise HTTPException(status_code=400, detail=(
                f"{req.say} is not a respelling the voice can use."))
        say = pair[1]
    try:
        rows = await pronounce_review.hear_variants(
            req.name.strip(), say=say, sentence=req.sentence)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except voice_check.VoiceCheckUnavailable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - the voice's own words
        raise HTTPException(status_code=502, detail=(
            f"The voice could not be heard: {exc}")[:400]) from exc
    for row in rows:
        row.pop("wav", None)
    return {"name": req.name.strip(), "variants": rows}


class CapsTrialRequest(BaseModel):
    word: str = Field(..., min_length=2, max_length=12, pattern=r"^\s*[A-Za-z]{2,12}\s*$")
    sentence: bool = False


@app.post("/api/admin/pronunciations/hear-caps")
async def admin_hear_caps(req: CapsTrialRequest, request: Request) -> dict:
    """Say one word in capitals five ways - letters apart, dotted, the
    letters' names, as written and in ordinary case - and hear each back
    (§567), marking the one the voice is handed today. Keeps nothing."""
    _require_admin(request)
    import pronounce_review
    import voice_check

    word = req.word.strip().upper()
    try:
        rows = await pronounce_review.hear_caps(word, sentence=req.sentence)
    except voice_check.VoiceCheckUnavailable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - the voice's own words
        raise HTTPException(status_code=502, detail=(
            f"The voice could not be heard: {exc}")[:400]) from exc
    for row in rows:
        row.pop("wav", None)
    return {"word": word, "today": pronounce_review.caps_choice(word), "variants": rows}


# ---------------------------------------------------------------- feedback
#
# Instant feedback (`feedback.py`): the button under the phone on the demo
# page files a bug report here, and `/admin` is the inbox that resolves them.
# Anybody may file one - a demo is mostly people without accounts - and only
# an admin may read them.


class FeedbackEpisode(BaseModel):
    """The episode on the player when a report was typed there: the words it
    was asked for, keyed the way `/api/next` keys them.

    Nothing here can refuse the report it rides on: over-long words are cut
    (a key that no longer matches finds nothing, and the report is kept), and
    minutes are whatever the page said, checked when the key is built.
    `title` is accepted from older pages and ignored - what the inbox shows is
    read from the cache, never taken from the page. `thumb` is the picture
    the player was showing, kept only when it is one of FAM's own
    thumbnails (`feedback.thumb_path`); without it the server picks the
    player's picture itself (`_player_picture`)."""
    q: str = ""
    minutes: Minutes = 0
    context: str = ""
    title: str = ""
    thumb: str = ""
    #: The id the episode's audio arrived with (`X-FAM-Episode`, §173): it
    #: names exactly what played, whatever its length, voice or research
    #: setting, and finds it after it stops being current (10.16 #3).
    id: str = ""

    @field_validator("q", "context", "title", "thumb", "id", mode="before")
    @classmethod
    def _cut(cls, value):
        return str(value or "")[:500]

    @field_validator("minutes", mode="before")
    @classmethod
    def _whole(cls, value):
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0


class FeedbackRequest(BaseModel):
    text: str = Field("", max_length=feedback_mod.MAX_TEXT + 500)
    screen: str = Field("", max_length=500)
    build: str = Field("", max_length=500)
    page: str = Field("", max_length=2000)
    viewport: str = Field("", max_length=500)
    episode: Optional[FeedbackEpisode] = None
    # The phone player's own log, sent by "Report a problem" on the player
    # (§653). Its newest part is kept (`feedback.playback_tail`).
    playback: str = Field("", max_length=200_000)


async def _feedback_episode(ep: Optional[FeedbackEpisode]) -> Optional[dict]:
    """Title, sources and transcript of the episode a report was filed on
    (9.30 #6), read from the cache and the live track under the episode's own
    key - the same lookups as `/api/next`, `/api/sources` and
    `/api/transcript`, so the inbox shows what the listener was hearing.

    **Never generates** and never raises: a report is kept whether or not its
    episode can be found. The page names only the question; everything kept
    is read here, so a report cannot plant a transcript of its own.
    """
    if ep is None or not ep.q.strip():
        return None
    minutes = ep.minutes or DEFAULT_MINUTES
    title, sources, sentences = "", {}, []
    # The heard episode by its id first and alone (10.16 #3, review): the
    # current lookups below may find a newer episode written since under the
    # same key, and its words are not what the listener heard.
    heard = _heard_episode_key(ep.id)
    if heard:
        title, sources, sentences = _kept_episode(ep.q, minutes, ep.id, ep.context)
    try:
        if heard:
            raise _Skip()
        plan = _validated_plan(ep.q, minutes, ep.context)
        pipeline = _make_pipeline()
        meta = await pipeline.episode_meta(plan)
        title = meta.get("title") or title
        sources = provenance_mod.Provenance.from_json(
            await pipeline.sources_for(plan)).as_dict()
        sentences, _live, _done = await pipeline.captions_for(plan)
    except (HTTPException, _Skip):
        pass
    except Exception:  # noqa: BLE001 - the report matters more than its attachment
        log.exception("could not read the episode for a feedback report")
    # The episode that played, kept (10.16 #3): the lookups above ask for the
    # *current* episode under a key rebuilt from the question, so a report
    # filed once an episode had gone stale (two hours for news), or on one
    # whose key the question alone does not rebuild, came in with no
    # transcript. The heard episode's id names it exactly, and a kept
    # episode is read whether or not it is still current - this is what the
    # listener heard, not what a new listener would be served.
    if not heard and (not sentences or not title or not (sources or {}).get("items")):
        kept_title, kept_sources, kept_sentences = _kept_episode(
            ep.q, minutes, ep.id, ep.context)
        sentences = sentences or kept_sentences
        title = title or kept_title
        if not (sources or {}).get("items") and (kept_sources or {}).get("items"):
            sources = kept_sources
    # The picture the episode was playing over (10.10 #3): the page's, when
    # it is one of ours, else the one the player would have drawn.
    thumb = feedback_mod.thumb_path(ep.thumb)
    if not thumb:
        try:
            thumb = (_player_picture(ep.q, title, minutes, "", ep.context)
                     .get("url", "") or "")
        except Exception:  # noqa: BLE001 - a picture is never worth a report
            log.exception("could not pick a picture for a feedback report")
    return feedback_mod.episode_snapshot(ep.q, minutes, title, sources, sentences,
                                         thumb=thumb,
                                         services=_episode_services(ep.q, sources))


class _Skip(Exception):
    """The current-episode lookups are not needed: the heard id answered."""


def _heard_episode_key(episode: str) -> str:
    """The key holding the episode `episode` names, or "". Never raises."""
    if not episode or SCRIPT_CACHE is None or parse_episode_id(episode) is None:
        return ""
    try:
        return SCRIPT_CACHE.resolve_episode(episode) or ""
    except Exception:  # noqa: BLE001 - a lookup, never a failure
        return ""


def _kept_episode(query: str, minutes: int, episode: str = "",
                  context: str = "") -> tuple:
    """`(title, sources, sentences)` of the episode a listener heard, read from
    what is kept rather than what is current (10.16 #3). The heard id first
    (`_heard_key`), else the question's own key; its live track if it is
    still being spoken, else the kept script. Never generates, never raises."""
    if SCRIPT_CACHE is None:
        return "", {}, []
    try:
        key = _heard_key(query, minutes, episode, context)
        if not key:
            return "", {}, []
        live = live_captions.read(key)
        sentences = list(live[0]) if live is not None else \
            list(SCRIPT_CACHE.get(key, current=False) or [])
        title = SCRIPT_CACHE.title(key) or ""
        raw = SCRIPT_CACHE.sources(key) or ""
        sources = provenance_mod.Provenance.from_json(raw).as_dict() if raw else {}
        return title, sources, sentences
    except Exception:  # noqa: BLE001 - the report matters more than its attachment
        log.exception("could not read the kept episode for a feedback report")
        return "", {}, []


#: How far back a report looks for the lookup that wrote its episode: the
#: week an episode is kept, and a day over.
CACHE_LIFE_FOR_SERVICES = 8 * 86400


def _episode_services(query: str, sources: dict) -> list[dict]:
    """Which outside services an episode drew on, for a feedback report
    (10.15 packet, §282): "display the API keys that were used".

    **Names, never keys.** A key's value is a credential (`credentials.py`)
    and is never read into a report, a page or a log; what the inbox shows
    is which service's key was spent. Read from three records, each of which
    already exists: the episode's provenance (the search backends that
    contributed - `retrievers` - and every live and reference source), the
    live-routing row its brief left (`live_routing`, §264: every provider
    asked and what each answered), and the models and voice this server is
    configured with now (said so: the report is filed after the episode).
    Never raises; a record that cannot be read is left out.
    """
    out: list[dict] = []
    seen: set[tuple] = set()

    def add(service: str, role: str, detail: str = "") -> None:
        mark = (service.lower(), role)
        if service and mark not in seen:
            seen.add(mark)
            out.append({"service": service[:80], "role": role[:80],
                        "detail": detail[:200]})

    try:
        import provider_usage
        labels = provider_usage.LABELS
    except Exception:  # noqa: BLE001
        labels = {}
    for name in (sources or {}).get("retrievers") or []:
        add(labels.get(str(name), str(name).title()), "Search")
    for item in (sources or {}).get("items") or []:
        kind, label = str(item.get("kind") or ""), str(item.get("label") or "")
        if kind == provenance_mod.LIVE:
            add(label, "Live data", str(item.get("tier") or ""))
        elif label in ("Wikipedia", "Wikidata"):
            add(label, "Reference")
    try:
        import live_routing
        live_routing.flush()
        wanted = normalize_query(query or "")
        # As far back as an episode is kept, not all fourteen days.
        since = time.time() - CACHE_LIFE_FOR_SERVICES
        row = next((r for r in live_routing.store().since(since)
                    if normalize_query(r.get("query") or "") == wanted), None)
        for attempt in (row or {}).get("attempts") or []:
            provider = str(attempt[0]) if attempt else ""
            outcome = str(attempt[1]) if len(attempt) > 1 else ""
            # The newest lookup for this question, which a replay (no
            # lookup of its own) shares with the episode that wrote it.
            add(labels.get(provider, provider), "Live lookup",
                (outcome.replace("_", " ") + " · latest for this question").strip(" ·"))
    except Exception:  # noqa: BLE001 - a report never waits on this
        log.warning("could not read the live routing for a feedback report")
    add("Anthropic", "Brief", f"{settings.ei_model} (configured now)")
    add("Anthropic", "Writer", f"{settings.writer_model} (configured now)")
    engine = _voice_engine()
    add(engine.title() if engine else "Placeholder tone", "Voice",
        "configured now")
    return out


@app.post("/api/feedback")
async def file_feedback(req: FeedbackRequest, request: Request) -> dict:
    """Keep one bug report. The listener comes from the session, never the
    body, and is recorded only for an account; a guest is paced by session
    and kept anonymous."""
    listener = _listener(request)
    episode = None
    if req.episode is not None and req.text.strip():
        # The same pace as the lookups it repeats (`/api/next` and friends) -
        # but a listener past it loses the episode's details, never the
        # report they typed.
        try:
            _read_limit(request)
            episode = await _feedback_episode(req.episode)
        except HTTPException:
            log.info("feedback: over the read pace; kept without its episode")
    try:
        report = FEEDBACK.add(
            req.text, user_id=listener if _has_account(request) else "",
            screen=req.screen,
            # The page says which client it is; the server adds which code
            # answered, so a report can be matched to the deploy it was on.
            build=" @ ".join(x for x in (req.build.strip(),
                                         _build_report()["short"]) if x),
            page=req.page,
            viewport=req.viewport,
            agent=request.headers.get("user-agent", ""),
            throttle_key=listener, episode=episode, playback=req.playback)
    except feedback_mod.FeedbackError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "id": report["id"]}


class FeedbackResolve(BaseModel):
    resolved: bool = True
    note: Optional[str] = Field(None, max_length=feedback_mod.MAX_TEXT)


@app.get("/api/admin/feedback")
async def admin_feedback(request: Request,
                         state: str = Query("open"),
                         limit: int = Query(200, ge=1, le=1000)) -> dict:
    """The inbox: reports newest first, open by default, with both counts."""
    _require_admin(request)
    try:
        reports = FEEDBACK.list(state, limit)
    except feedback_mod.FeedbackError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"reports": reports, "counts": FEEDBACK.counts()}


@app.post("/api/admin/feedback/{report_id}/resolve")
async def admin_resolve_feedback(report_id: str, req: FeedbackResolve,
                                 request: Request) -> dict:
    """Mark a report resolved (or `resolved: false` to open it again). The
    report is kept either way, with the date it was resolved."""
    _require_admin(request)
    report = FEEDBACK.resolve(report_id, req.resolved, note=req.note)
    if report is None:
        raise HTTPException(status_code=404, detail="No report with that id.")
    return {"ok": True, "report": report, "counts": FEEDBACK.counts()}


# ---------------------------------------------------------------- surveys
# Optional surveys (`surveys.py`, PROBLEMS.md §560): the episode check on the
# What's next card, the day-3 check-in and the two-week wrap-up. Accounts
# only; the server decides which one, if any, and when.

class SurveyOffer(BaseModel):
    moment: str = Field("open", max_length=20)


class SurveyEpisode(BaseModel):
    id: str = Field("", max_length=200)
    title: str = Field("", max_length=300)


class SurveyAnswer(BaseModel):
    survey: str = Field(..., max_length=20)
    answers: dict = Field(default_factory=dict)
    episode: Optional[SurveyEpisode] = None
    build: str = Field("", max_length=200)


class SurveyDismiss(BaseModel):
    survey: str = Field(..., max_length=20)


def _survey_account(request: Request) -> Optional[dict]:
    """The asker's account, or None for a guest - who is never surveyed."""
    if not _has_account(request):
        return None
    return ACCOUNTS.account(_listener(request))


@app.get("/api/surveys")
async def list_surveys(request: Request) -> dict:
    """Every survey as the client draws it, for a client that wants to cache
    them (iOS). Which one to show is `/api/surveys/offer`'s answer."""
    account = _survey_account(request) or {}
    return {"surveys": [surveys_mod.definition(sid, known=account)
                        for sid in surveys_mod.SURVEYS]}


@app.post("/api/surveys/offer")
async def offer_survey(req: SurveyOffer, request: Request) -> dict:
    """The survey to show at this moment, or `survey: null`.

    Asked by the client when it *can* show one - the app came to the front
    with nothing playing (`open`), or the What's next card is up
    (`episode_end`) - because an answer here is recorded as offered, and the
    same survey is not offered again for a day.
    """
    account = _survey_account(request)
    if account is None or req.moment not in surveys_mod.MOMENTS:
        return {"survey": None}
    try:
        created = account.get("created")
        sid = SURVEY_STORE.offer(_listener(request), req.moment,
                                 account_created=float(created) if created else None)
    except Exception:
        log.exception("could not decide a survey; offering none")
        return {"survey": None}
    return {"survey": surveys_mod.definition(sid, known=account) if sid else None}


@app.post("/api/surveys/answer")
async def answer_survey(req: SurveyAnswer, request: Request) -> dict:
    """Keep one response. Every answer is optional; an empty one is refused
    with a sentence saying so."""
    user = _require_account(request)
    ep = req.episode or SurveyEpisode()
    try:
        row = SURVEY_STORE.answer(
            user, req.survey, req.answers, episode_id=ep.id,
            episode_title=ep.title,
            build=" @ ".join(x for x in (req.build.strip(),
                                         _build_report()["short"]) if x))
    except surveys_mod.SurveyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "id": row["id"]}


@app.post("/api/surveys/dismiss")
async def dismiss_survey(req: SurveyDismiss, request: Request) -> dict:
    """'Not now': offered again in a day, and never after the third."""
    user = _require_account(request)
    if not SURVEY_STORE.dismiss(user, req.survey):
        raise HTTPException(status_code=400, detail="There is no such survey.")
    return {"ok": True}


@app.get("/api/admin/surveys")
async def admin_surveys(request: Request) -> dict:
    """Each survey's tallies: offered, put off, answered, and per question."""
    _require_admin(request)
    return {"surveys": SURVEY_STORE.summary()}


@app.get("/api/admin/surveys/{survey_id}.csv")
async def admin_surveys_csv(survey_id: str, request: Request) -> Response:
    """Every response to one survey, one row each, with the listener id so it
    can be joined to what they did (Ask the database)."""
    _require_admin(request)
    try:
        body = SURVEY_STORE.csv(survey_id)
    except surveys_mod.SurveyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(body, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="fam-survey-{survey_id}.csv"',
        "Cache-Control": "no-store"})


# ---------------- Reporting and blocking (App Store 1.2) ----------------
# `moderation.py` says what each record means. Reporting is open to anybody
# who can see the content - Explore and comments are read without an
# account - and blocking is kept on an account, like everything else kept.

def _person_by_handle(handle: str) -> str:
    """The listener a handle names exactly, or ""."""
    wanted = str(handle or "").strip().lstrip("@").lower()
    if len(wanted) < 2:
        return ""
    return SOCIAL.user_by_handle(wanted)


#: The three pages App Store review asks for (APP_STORE.md): the terms every
#: listener agrees to, the privacy policy and the support page. Templates in
#: `pages/`, outside `static/` so a placeholder is never served raw.
LEGAL_PAGES = ("terms", "privacy", "support")
_LEGAL_TEMPLATES = {name: (PROJECT_ROOT / "pages" / f"{name}.html").read_text(encoding="utf-8")
                    for name in LEGAL_PAGES}
#: The privacy policy's date. Change it whenever pages/privacy.html changes.
PRIVACY_UPDATED = "28 November 2026"
#: The terms' effective date. Change it with `consent.TERMS_VERSION` whenever
#: pages/terms.html changes in a way people must agree to again.
TERMS_UPDATED = "21 October 2026"


#: The X on every legal page, top right: back to wherever the listener was.
#: The app opens these in their own tab, so the tab closes; opened in the same
#: window it steps back past any hops between the three pages; with neither it
#: goes to the front door. Counted per tab in `sessionStorage`.
_LEGAL_CLOSE = """<style>
  .legal-close{ position:fixed; z-index:10; top:calc(12px + env(safe-area-inset-top, 0px));
    right:calc(12px + env(safe-area-inset-right, 0px)); width:44px; height:44px;
    border-radius:50%; border:1px solid var(--border); background:var(--bg); color:var(--text);
    display:flex; align-items:center; justify-content:center; cursor:pointer; padding:0; }
  .legal-close svg{ width:20px; height:20px; }
  @media print{ .legal-close{ display:none; } }
</style>
<button type="button" class="legal-close" id="legalClose" aria-label="Close" title="Close">
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
       stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>
</button>
<script>
(function(){
  var LEGAL = /^\\/(terms|privacy|support)\\/?$/, from = null, hops = 0, back = false;
  try { from = new URL(document.referrer); } catch(e){}
  var same = !!from && from.origin === location.origin;
  try {
    if(same && LEGAL.test(from.pathname)){
      hops = (+sessionStorage.getItem("famLegalHops") || 0) + 1;
      back = sessionStorage.getItem("famLegalBack") === "1";
    } else {
      back = same && history.length > 1;
      sessionStorage.setItem("famLegalBack", back ? "1" : "0");
    }
    sessionStorage.setItem("famLegalHops", String(hops));
  } catch(e){ back = same && !hops && history.length > 1; }
  document.getElementById("legalClose").onclick = function(){
    if(back){ history.go(-(hops + 1)); return; }
    window.close();
    setTimeout(function(){ location.replace("/"); }, 300);
  };
})();
</script>
"""


def legal_page(name: str, support_email: str) -> str:
    """One of `LEGAL_PAGES` with the published contact (1.2) filled in."""
    if support_email:
        safe = html.escape(support_email)
        link = '<a href="mailto:%s">%s</a>' % (safe, safe)
        contact = ('<p>Email %s. A person reads every message, and we answer '
                   'within %d hours.</p>' % (link, moderation_mod.REVIEW_HOURS))
    else:
        link = "us through the app"
        contact = ('<p class="note">Report anything from its menu in the app; a person '
                   'reviews every report.</p>')
    return (_LEGAL_TEMPLATES[name].replace("<main>", _LEGAL_CLOSE + "<main>", 1)
            .replace("{{CONTACT}}", contact)
            .replace("{{EMAIL_LINK}}", link)
            .replace("{{UPDATED}}", PRIVACY_UPDATED)
            .replace("{{TERMS_UPDATED}}", TERMS_UPDATED)
            .replace("{{REVIEW_HOURS}}", str(moderation_mod.REVIEW_HOURS)))


def terms_page(support_email: str) -> str:
    return legal_page("terms", support_email)


@app.get("/terms", include_in_schema=False)
async def terms() -> HTMLResponse:
    """Not behind the waitlist: everybody agrees to these before signing up."""
    return HTMLResponse(legal_page("terms", settings.support_email))


@app.get("/privacy", include_in_schema=False)
async def privacy() -> HTMLResponse:
    """The privacy policy App Store Connect links to. Open to everybody."""
    return HTMLResponse(legal_page("privacy", settings.support_email))


@app.get("/support", include_in_schema=False)
async def support() -> HTMLResponse:
    """The support URL App Store Connect links to. Open to everybody."""
    return HTMLResponse(legal_page("support", settings.support_email))


@app.get("/claim/{code}", include_in_schema=False)
async def claim_free_month(code: str, request: Request):
    """The link in "you're off the waitlist" (§587): claims the free month.

    Open to everybody - it is opened from a mail app or a text, often in a
    browser with no session - and the code is the whole credential: it names
    one account and does one harmless, idempotent thing to it. The month runs
    from the day the real app is published, never in the beta.

    **And it is the way in for an account with no password** (§606): the
    waitlist asks for the email alone, so somebody let in on another device
    has nothing to sign in with. While the account has no password and no
    Google or Apple (`_password_needed`), the link signs this browser in -
    a fresh session, as `/api/auth/login` mints - and opens the app, whose
    first screen is "Set your password". It arrived at their own address or
    number, as a reset code would. Once a password is set the link only
    claims the month again: it is never a standing way in.
    """
    user = await asyncio.to_thread(WAITLIST.claim_free_month, code)
    if user and await asyncio.to_thread(_password_needed, user):
        old = _session_token(request)
        token, _user_id = ACCOUNTS.new_session(user)
        if old:
            ACCOUNTS.end_session(old)
        request.state.set_session = token
        # The app on this host, where the cookie was just set - never
        # `app_home_url`, which may be another host without it.
        return RedirectResponse(APP_PATH, status_code=303,
                                headers={"Cache-Control": "no-store"})
    # "Open FAM" opens the app: the bare address is the website (§719).
    home = html.escape(settings.app_home_url + APP_PATH)
    if not user:
        title = "That link doesn't work"
        words = ("This free-month link isn't one we recognise. Check you "
                 "copied all of it, or contact support.")
        status = 404
    else:
        starts = WAITLIST.free_month_starts()
        title = "Your free month is claimed"
        if starts:
            t, e = time.gmtime(starts), time.gmtime(starts + waitlist_mod.FREE_MONTH_SECONDS)
            words = (f"A month of FAM Plus, from {time.strftime('%B', t)} {t.tm_mday}"
                     f" to {time.strftime('%B', e)} {e.tm_mday}, {e.tm_year}."
                     " Nothing to pay, and nothing is billed after.")
        else:
            words = ("A month of FAM Plus, starting the day the full FAM app "
                     "is published. Nothing to pay, and nothing is billed after.")
        status = 200
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>FAM - {html.escape(title)}</title>
<style>body{{margin:0;font:17px/1.5 system-ui,sans-serif;background:#fff;color:#111;
display:flex;min-height:100vh;align-items:center;justify-content:center}}
main{{max-width:28rem;padding:2rem 1rem;text-align:center}}
a{{display:inline-block;margin-top:1.5rem;padding:.8rem 1.6rem;border-radius:999px;
background:#111;color:#fff;text-decoration:none;font-weight:600}}
@media (prefers-color-scheme:dark){{body{{background:#000;color:#eee}}a{{background:#eee;color:#000}}}}</style>
</head><body><main><h1>{html.escape(title)}</h1><p>{html.escape(words)}</p>
<a href="{home}">Open FAM</a></main></body></html>"""
    return HTMLResponse(page, status_code=status,
                        headers={"Cache-Control": "no-store"})


@app.get("/reset", include_in_schema=False)
async def reset_page() -> HTMLResponse:
    """The reset password page (§297): the email on the account, then the
    emailed code and a new password. Every log-in links here - the admin
    pages' too - and it is open to everybody, waitlist or not, since the
    people who need it are the ones who cannot sign in."""
    page = PROJECT_ROOT / "static" / "reset.html"
    return HTMLResponse(page.read_text(encoding="utf-8"),
                        headers={"Cache-Control": "no-store"})


@app.get("/api/report")
async def report_options(request: Request) -> dict:
    """The reasons a report offers and what happens next, in the server's
    words so every client lists the same reasons."""
    _read_limit(request)
    return {"reasons": [{"id": i, "label": label}
                        for i, label in moderation_mod.REASONS],
            "kinds": list(moderation_mod.KINDS),
            "review_hours": moderation_mod.REVIEW_HOURS,
            "contact": settings.support_email}


class ReportRequest(BaseModel):
    kind: str = Field(..., max_length=16)
    #: A comment, message or vibe id, a handle, or a group id. An episode is
    #: named by `query` and `minutes` instead.
    target: str = Field("", max_length=120)
    query: str = Field("", max_length=300)
    minutes: Minutes = Field(0, ge=0, le=10)
    reason: str = Field(..., max_length=24)
    note: str = Field("", max_length=moderation_mod.MAX_NOTE)


REPORT_THANKS = ("Thanks for telling us. We review every report within "
                 "%d hours." % moderation_mod.REVIEW_HOURS)


def _report_subject(kind: str, req: ReportRequest, me: str) -> tuple[str, str, dict]:
    """(target, owner, snapshot) for what is being reported, read from the
    stores rather than the request, or a 404 if this listener cannot see it."""
    missing = HTTPException(status_code=404, detail="That isn't here any more.")
    if kind == "episode":
        query = " ".join(req.query.split())
        if not query or not req.minutes:
            raise missing
        # The searcher is who posted it, so a reviewer can suspend them (1.2).
        return (_episode_target(query, req.minutes), _episode_author(query, req.minutes),
                {"query": query, "minutes": req.minutes})
    target = req.target.strip()
    # Row ids: digits, and short enough to be an SQLite integer (§226).
    if kind in ("comment", "message", "vibe", "note") and not (target.isdigit() and len(target) <= 18):
        raise missing
    if kind == "comment":
        row = SOCIAL.comment(int(target))
        if not row:
            raise missing
        return (target, row["user_id"],
                {"text": row["text"], "query": row["query"], "minutes": row["minutes"]})
    if kind == "message":
        msg = MESSAGES.message(int(target))
        if msg is None:
            raise missing
        group = messages_mod.is_group(msg.thread)
        if (group and not MESSAGES.is_member(msg.thread, me)) or (
                not group and me not in (msg.sender, msg.recipient)):
            raise missing
        return (target, msg.sender, {"text": msg.text, "query": msg.query,
                                     "title": msg.title, "thread": msg.thread})
    if kind == "vibe":
        row = SOCIAL.echo_row(int(target))
        if not row:
            raise missing
        return (target, row["user_id"], {"caption": row["caption"], "title": row["title"],
                                         "query": row["query"], "minutes": row["minutes"]})
    if kind == "note":
        row = SOCIAL.note_row(int(target))
        if not row:
            raise missing
        return (target, row["user_id"], {"text": row["text"]})
    if kind == "person":
        owner = _person_by_handle(target)
        if not owner:
            raise missing
        person = SOCIAL.person(owner)
        return (person.get("handle") or target, owner,
                {"name": person.get("name") or "", "handle": person.get("handle") or ""})
    if kind == "group":
        group = MESSAGES.group(target) if messages_mod.is_group(target) else {}
        if not group or not MESSAGES.is_member(target, me):
            raise missing
        return (target, "", {"name": group.get("name") or "",
                             "members": len(group.get("members") or []),
                             "photo": bool(group.get("avatar"))})
    raise HTTPException(status_code=400, detail="That can't be reported.")


@app.post("/api/report")
async def report_content(req: ReportRequest, request: Request) -> dict:
    """Report something offensive. It is hidden from this listener at once
    and a person reviews it (`moderation.py`)."""
    _read_limit(request)
    me = _require_listener(request)
    kind = req.kind.strip().lower()
    target, owner, snapshot = _report_subject(kind, req, me)
    try:
        report = MODERATION.report(me, kind, target, req.reason, owner=owner,
                                   note=req.note, snapshot=snapshot)
    except moderation_mod.ModerationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # A person is told, so the 24-hour promise does not rest on remembering
    # to open /admin. Never awaited and never fails the report. The link is
    # from settings alone, never `_public_base(request)`: that reads the
    # caller's Host header, and a reporter must not choose where the
    # moderator's email sends them (§304).
    try:
        REPORT_ALERTS.notify(MODERATION,
                             (settings.public_base_url or settings.app_home_url) + "/admin")
    except Exception:  # noqa: BLE001 - the report is filed whatever this does
        log.exception("could not send the report alert")
    return {"ok": True, "id": report["id"], "message": REPORT_THANKS,
            # What the client should stop showing now: the thing itself.
            "hidden": kind in ("comment", "message", "vibe", "note", "episode")}


class BlockRequest(BaseModel):
    handle: str = Field(..., max_length=64)


@app.post("/api/block")
async def block_person(req: BlockRequest, request: Request) -> dict:
    """Block somebody: neither of you sees or reaches the other, and any
    follow between you ends. They are not told."""
    _read_limit(request)
    me = _require_account(request)
    target = _person_by_handle(req.handle)
    if not target:
        raise HTTPException(status_code=404, detail="No listener by that handle.")
    try:
        MODERATION.block(me, target)
    except moderation_mod.ModerationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    SOCIAL.sever(me, target)
    return {"ok": True, "blocked": True}


@app.delete("/api/block")
async def unblock_person(request: Request,
                         handle: str = Query(..., max_length=64)) -> dict:
    """Unblock. Nothing that the block ended - a follow - comes back."""
    _read_limit(request)
    me = _require_account(request)
    target = _person_by_handle(handle)
    return {"ok": bool(target) and MODERATION.unblock(me, target), "blocked": False}


@app.get("/api/blocks")
async def blocked_people(request: Request) -> dict:
    """The people this listener blocked, newest first, for Settings."""
    _read_limit(request)
    me = _require_account(request)
    out = []
    for uid in MODERATION.blocked_by(me):
        person = SOCIAL.person(uid)
        if person.get("handle"):
            out.append({"name": person.get("name") or "",
                        "handle": person["handle"],
                        "avatar": person.get("avatar") or ""})
    return {"people": out}


@app.get("/api/admin/reports")
async def admin_reports(request: Request, state: str = Query("open"),
                        limit: int = Query(200, ge=1, le=1000)) -> dict:
    """Content reports, oldest open first: the 24-hour promise is kept from
    the top of this list."""
    _require_admin(request)
    reports = MODERATION.reports("open" if state == "open" else "resolved", limit)
    for report in reports:
        owner = report.pop("owner", "")
        person = SOCIAL.person(owner) if owner else {}
        report["posted_by"] = ({"name": person.get("name") or "",
                                "handle": person.get("handle") or "",
                                "suspended": MODERATION.is_suspended(owner)}
                               if owner else None)
        # The reporter is never shown, even here: a reviewer needs the
        # content, not who objected to it.
        report.pop("reporter", None)
    return {"reports": reports, "summary": MODERATION.report_summary()}


class ReportDecision(BaseModel):
    action: str = Field(..., max_length=16)
    note: str = Field("", max_length=moderation_mod.MAX_NOTE)


def _remove_reported(report: dict, owner: str) -> bool:
    """Take the reported thing down for everybody. False for a person, or a
    group with no photo, which are not content - suspend the person instead.
    A group's photo is content everybody in it sees, so it comes down (§251)."""
    kind, target = report["kind"], report["target"]
    if kind == "comment":
        SOCIAL.delete_comment(owner, int(target), moderator=True)
    elif kind == "message":
        MESSAGES.remove(int(target))
    elif kind == "vibe":
        row = SOCIAL.echo_row(int(target))
        if row:
            SOCIAL.unecho(row["user_id"], row["query"], row["minutes"])
    elif kind == "note":
        SOCIAL.remove_note(int(target))
    elif kind == "episode":
        MODERATION.hide_episode(target, report["id"])
    elif kind == "group":
        return MESSAGES.remove_group_photo(target)
    else:
        return False
    return True


@app.post("/api/admin/reports/{report_id}/resolve")
async def admin_resolve_report(report_id: str, req: ReportDecision,
                               request: Request) -> dict:
    """Dismiss, remove the content for everybody, or remove it and suspend
    whoever posted it. Every open report about the same thing is answered."""
    _require_admin(request)
    report = MODERATION.get(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="No report with that id.")
    action = req.action.strip().lower()
    owner = report.get("owner") or ""
    if action == "removed" and not _remove_reported(report, owner):
        raise HTTPException(status_code=400, detail=(
            "A person or a group isn't content to remove. Suspend the person instead."))
    if action == "suspended":
        if not owner:
            raise HTTPException(status_code=400, detail="Nobody posted this to suspend.")
        _remove_reported(report, owner)
        MODERATION.suspend(owner, report_id)
    try:
        report = MODERATION.resolve(report_id, action, req.note)
    except moderation_mod.ModerationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "report": report, "summary": MODERATION.report_summary()}


@app.post("/api/admin/reports/reinstate")
async def admin_reinstate(request: Request, handle: str = Query(..., max_length=64)) -> dict:
    """Lift a suspension."""
    _require_admin(request)
    target = _person_by_handle(handle)
    return {"ok": bool(target) and MODERATION.reinstate(target)}


@app.post("/api/script")
async def script(req: ScriptRequest, request: Request) -> dict:
    _require_ai_consent(request, _listener(request))
    _rate_limit(request)
    # A script is a Claude call, which is the expensive half of an episode.
    # Counted against the same allowance rather than a second one: from the
    # allowance's point of view this *is* an episode, minus the audio.
    # **There is one failure path here now** (§109): FAM refuses a question
    # that turns on current facts when every retriever came back empty, so
    # this endpoint refunds on that exactly as `/api/audio` does. The comment
    # this replaces said there was no failure path between the reservation
    # and the response, which was true when it was written and silently
    # stopped being true.
    reserved = _reserve(request, "episode", surface="script")
    plan = _validated_plan(req.query, req.minutes, "", req.search)
    generator = DemoGenerator() if DEMO_MODE else ScriptGenerator()
    notes = ScriptNotes()
    try:
        text = " ".join([s async for s in generator.stream_sentences(plan, notes)])
    except NoEvidence as exc:
        log.warning("refused a script for lack of evidence: %s", exc)
        _record_usage(_listener(request), notes.usage, surface="script",
                      minutes=plan.minutes)
        _refund(reserved, _listener(request))
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    # No audio, but a full script call - the same money as an episode, minus
    # the synthesis. Left out, a tool or a probe hammering this endpoint would
    # be the one kind of spend the ledger could not see.
    _record_usage(_listener(request), notes.usage, surface="script",
                  minutes=plan.minutes)
    return {
        "query": plan.query,
        "minutes": plan.minutes,
        "word_budget": plan.word_budget,
        "words": len(text.split()),
        "script": text,
        "thread": notes.thread,
    }


# Each store resolves its own path (env var, else the project root), so the
# mapping from variable to file lives in one place per store rather than
# being restated here.
# Browser origins allowed to call this server. Off unless configured, and
# deliberately not a wildcard: these requests carry the session cookie, and a
# browser refuses `*` together with credentials - so a wildcard here would look
# permissive, not work, and hide the real fix behind a setting that appeared to
# be already correct.
#
# A native app is not a browser. It sends no Origin header and is not subject
# to the same-origin policy at all, so the iOS client needs nothing here; this
# exists only for a web client served from somewhere other than this server.
_ALLOWED_ORIGINS = [o.strip() for o in settings.api_origins.split(",") if o.strip()]
if _ALLOWED_ORIGINS:
    from fastapi.middleware.cors import CORSMiddleware

    app.add_middleware(
        CORSMiddleware,
        allow_origins=_ALLOWED_ORIGINS,
        allow_credentials=True,
        # PATCH is how a mix is edited and X-FAM-TZ is every request's clock
        # (§186); both were missing, which only a cross-origin client would
        # have found (§208).
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-FAM-Client", "X-FAM-TZ"],
        # So a browser client can read the quota verdict on a 429 rather than
        # only the status code.
        expose_headers=["X-FAM-Quota", "X-Sample-Rate", "X-Requested-Seconds",
                    "X-FAM-Cache", "X-FAM-Keepable", "X-FAM-Client-Status",
                    "X-FAM-Episode", "X-FAM-Consent",
                    # §242: without these a cross-origin player cannot tell
                    # Opus from PCM, and would play the frames as noise.
                    "X-FAM-Audio-Format", "X-FAM-Opus-Preskip",
                    # §252: a replay answered with a link, not a stream.
                    "X-FAM-Audio-Link"],
    )
    log.info("CORS enabled for %s", ", ".join(_ALLOWED_ORIGINS))


EVENTS = topics_mod.EventStore()
MIXES = mixes_mod.MixStore()
#: Where each listener's phone can be reached for "your mix is ready".
PUSH = push_mod.PushStore()
SOCIAL = social_mod.SocialStore()
ACCOUNTS = accounts_mod.AccountStore()
#: The pre-launch waitlist (WAITLIST.md): columns on the accounts row, read and
#: written through the accounts store's own connection.
WAITLIST = waitlist_mod.Waitlist(ACCOUNTS)
if settings.waitlist:
    # Every route that creates an account (email, phone, Google, Apple) starts
    # it on the list - one switch in the INSERT, not a step each route has to
    # remember.
    ACCOUNTS.new_account_status = waitlist_mod.WAITLISTED
VIRAL_LOOPS = viral_loops_mod.ViralLoops(settings.viral_loops_api_token,
                                         settings.viral_loops_campaign_id)
PREFS = prefs_mod.PreferenceStore()
METER = metering.MeterStore()
QUOTAS = quotas.QuotaStore()
#: Subscriptions, FAM-plan seats, half-a-mix counters (§656).
BILLING = billing.BillingStore()
MESSAGES = messages_mod.MessageStore()
SAVED = saved_mod.SavedStore()
SHARES = sharing.ShareStore()
FEEDBACK = feedback_mod.FeedbackStore()
SURVEY_STORE = surveys_mod.SurveyStore()
CONSENT = consent_mod.ConsentStore()
MODERATION = moderation_mod.ModerationStore()
REPORT_ALERTS = moderation_mod.ReportAlerts()


#: Page types worth compressing: text. Never audio (raw PCM barely
#: compresses, and buffering it would cost the first word its latency) and
#: never pictures, which are compressed already.
COMPRESSIBLE_TYPES = frozenset({
    "text/html", "text/css", "text/javascript", "application/javascript",
    "application/json", "application/manifest+json", "image/svg+xml",
    "text/plain",
})
#: A page with no ETag is compressed on each request only up to this size;
#: one with an ETag is compressed once per version and kept.
COMPRESS_UNTAGGED_MAX = 256 * 1024


def compress_pages(app):
    """gzip the app's pages and scripts, once per version of each (§241).

    The app shell (`index.html`) is about a megabyte, and it went out
    uncompressed on every open: at a thousand listeners the page was the
    slowest thing the load test measured (p95 9.6 s), and the largest thing
    most listeners fetch except audio. Compressed it is about a quarter
    (1,069 KB to 283 KB).

    Compressing a megabyte costs ~15 ms of CPU, and this server is CPU-bound
    under load, so the compressed copy is **kept, keyed by the file's ETag**:
    each version of each file is compressed once per process. A page without
    an ETag (built per request) is compressed only when small.

    Only for GET outside `/api/`: the API's JSON is small, and `/api/audio`
    is a stream whose first byte must not wait for a compressor. Inside the
    session and waitlist steps, so those still run for every page.
    """
    kept: dict = {}

    async def asgi(scope, receive, send):
        if (scope["type"] != "http" or scope.get("method") != "GET"
                or scope.get("path", "").startswith("/api/")
                or "gzip" not in Headers(scope=scope).get("accept-encoding", "")):
            await app(scope, receive, send)
            return
        # through: False = collecting, True = passing through untouched,
        # None = already answered from `kept`.
        state = {"start": None, "through": False, "chunks": []}

        async def capture(message):
            if state["through"] is True:
                await send(message)
                return
            if message["type"] == "http.response.start":
                headers = Headers(raw=message.get("headers") or [])
                kind = headers.get("content-type", "").split(";")[0].strip().lower()
                if (message.get("status") != 200 or kind not in COMPRESSIBLE_TYPES
                        or "content-encoding" in headers):
                    state["through"] = True
                    await send(message)
                    return
                state["start"] = message
                # The version is known from the headers: if it was compressed
                # already, send that now rather than waiting for the file to be
                # read in 64 KB pieces through a busy thread pool - which was
                # most of the page's time under load - and let the rest go.
                etag = headers.get("etag")
                packed = kept.get((scope.get("path", ""), etag)) if etag else None
                if packed is not None:
                    state["through"] = None  # sent; swallow what follows
                    await _send_packed(send, message, packed)
                return
            if state["through"] is None:
                return
            if message["type"] != "http.response.body":
                await send(message)
                return
            state["chunks"].append(message.get("body", b""))
            if message.get("more_body"):
                return
            body = b"".join(state["chunks"])
            start = state["start"]
            etag = Headers(raw=start.get("headers") or []).get("etag")
            key = (scope.get("path", ""), etag) if etag else None
            packed = kept.get(key) if key else None
            if packed is None and (key or len(body) <= COMPRESS_UNTAGGED_MAX):
                packed = gzip.compress(body, compresslevel=6, mtime=0)
                if key and len(packed) < len(body):
                    if len(kept) >= 256:
                        kept.clear()
                    kept[key] = packed
            if packed is None or len(packed) >= len(body):
                await send(start)
                await send({"type": "http.response.body", "body": body})
                return
            await _send_packed(send, start, packed)

        await app(scope, receive, capture)
    return asgi


async def _send_packed(send, start: dict, packed: bytes) -> None:
    """A response start and its body, as the gzip of what it was."""
    headers = MutableHeaders(raw=list(start.get("headers") or []))
    headers["content-encoding"] = "gzip"
    headers["content-length"] = str(len(packed))
    headers.add_vary_header("Accept-Encoding")
    await send({**start, "headers": headers.raw})
    await send({"type": "http.response.body", "body": packed})


# Innermost of the per-request steps: added first.
app.add_middleware(compress_pages)


def _on_response_start(send, edit):
    """`send`, with `edit(headers)` applied to the response's start message.

    How a plain ASGI middleware changes a response's headers: at the moment
    they go out, which is after the handler has run - so a cookie the handler
    asked for (`request.state.set_session`) is already decided (§241).
    """
    async def wrapped(message):
        if message["type"] == "http.response.start":
            message = {**message, "headers": list(message.get("headers") or [])}
            edit(MutableHeaders(raw=message["headers"]))
        await send(message)
    return wrapped



def _rewrite_path(scope: dict, path: str) -> None:
    """Serve `path` in place of what was asked (§701), keeping `raw_path`.

    The rewrite used to drop `raw_path`, and uvicorn 0.55 reads it when it
    sends the response: on a fresh install `/app` and the bare address threw
    `KeyError: 'raw_path'` and closed the connection with nothing sent
    (§724). Both keys say the path the app serves."""
    scope["path"] = path
    scope["raw_path"] = path.encode("latin-1")

#: Pictures: an approved tile picture and a stored photo, each named by its
#: own version or hash. Served to anybody who was shown the address, with no
#: session read or minted for the request (§782).
#: `/api/team-logo/` too (§830): the iPhone loads a picture with no session,
#: so a score card's logo refused at the gate drew the initials instead.
PICTURE_PREFIXES = ("/api/thumb/", "/api/image/", "/api/logo/", "/api/team-logo/")


def carry_the_session(app):
    """Resolve who is asking, from a cookie the client cannot forge.

    This is where the old hole is closed. The listener id used to arrive as
    `?user=` - chosen by the browser, checked by nobody - so anyone who guessed
    one could act as that listener. It is now read from an HttpOnly session
    cookie and, when there is no cookie, minted here with `secrets`.

    Minting rather than demanding a login is the point: an anonymous listener
    still gets a real, unforgeable identity, so search, myFAM and Go Deeper
    work exactly as before for someone who has never signed up. Signing up
    later attaches an email to the id they already have, which is why no data
    has to move.

    Only paths that need identity mint one, so a monitoring poll on
    /api/health does not accumulate a session row per request. A voice worker's
    heartbeat is the same case and was nearly the worse version of it: it
    carries an `Authorization: Bearer` that is a *registration* token rather
    than a session, so without this it would mint a listener every sixty
    seconds, for ever, and each one would look like a person in the accounts
    store.

    Plain ASGI rather than `@app.middleware("http")` (§241): that wrapper
    runs every request in an extra task and copies every response - every
    chunk of every episode - through an in-memory channel. Measured
    in-process, that bookkeeping was three quarters of the app's own time
    on a request (0.60 ms to 0.15 ms without it). The steps are the same,
    in the same order.
    """
    async def asgi(scope, receive, send):
        if scope["type"] != "http":
            await app(scope, receive, send)
            return
        # Somebody sent this: its database work never waits on the share
        # background work is held to (§574).
        db_mod.for_request()
        request = Request(scope, receive)
        path = request.url.path
        page = "/" + path.strip("/")
        # A picture is nobody's data and its handler reads no listener
        # (§782): it is never given an identity. The iPhone's pictures carry
        # no token, so each one minted a session - a write under the
        # accounts store's lock, on a request thread and a connection - and
        # a page of them held every thread and connection there was while
        # that lock was slow, with sign-in waiting behind them.
        picture = path.startswith(PICTURE_PREFIXES)
        wants_identity = not picture and (page == APP_PATH or (
            path.startswith("/api/") and path not in MACHINE_PATHS
        ))
        # The listener's clock, from their device (10.1): what "today", "tonight"
        # and "yesterday" mean in anything written for this request.
        listener_clock.set_for_request(request.headers.get(listener_clock.HEADER, ""))
        token = "" if picture else _session_token(request)
        # On a request thread, never the loop (§761): this is every request
        # there is, and a slow answer here was every listener's wait.
        listener = (await run_in_threadpool(ACCOUNTS.listener_for, token)
                    if token else None)
        minted = ""
        if listener is None and wants_identity:
            try:
                minted, user_id = await run_in_threadpool(ACCOUNTS.new_session)
                listener = accounts_mod.Listener(user_id)
            except Exception:
                # Never fail a request because a session could not be written; the
                # listener is simply anonymous-and-unrecorded for this one.
                log.exception("could not mint a session; continuing without one")
        request.state.listener = listener

        closed = _waitlist_refusal(request, listener)
        if closed is not None:
            await closed(scope, receive, send)
            return
        # The bare address is the website and `/app` the web app (§701).
        # Rewrites, as `version_prefix` is: the website is `/waitlist`'s own
        # handler and the app the static mount's shell, each in one place.
        if request.method in ("GET", "HEAD"):
            if page == "/":
                onward = _front_door(request, listener)
                if onward is not None:
                    await onward(scope, receive, send)
                    return
                _rewrite_path(scope, "/waitlist")
                # The website in place, for everybody (§719): the
                # `/waitlist` handler sends nobody on from the bare address.
                request.state.bare_address = True
            elif page == APP_PATH:
                _rewrite_path(scope, "/")

        def cookies(headers):
            new_token = getattr(request.state, "set_session", None)
            if new_token is None and not minted:
                return
            jar = Response()
            if new_token is not None:
                if new_token:
                    _set_session_cookie(jar, request, new_token)
                else:
                    jar.delete_cookie(accounts_mod.COOKIE_NAME, path="/")
            else:
                _set_session_cookie(jar, request, minted)
            for name, value in jar.raw_headers:
                if name == b"set-cookie":
                    headers.append("set-cookie", value.decode("latin-1"))

        await app(scope, receive, _on_response_start(send, cookies))
    return asgi


app.add_middleware(carry_the_session)


def _track_memory(app):
    """Every HTTP request's own change in resident size, kept for the memory
    watch to name when the server jumps (§335). Two reads of
    /proc/self/status per request; nothing is logged here."""
    import memory_report

    async def asgi(scope, receive, send):
        if scope.get("type") != "http":
            await app(scope, receive, send)
            return
        key = id(scope)
        memory_report.request_started(
            key, f"{scope.get('method', '')} {scope.get('path', '')}")
        try:
            await app(scope, receive, send)
        finally:
            memory_report.request_ended(key)
    return asgi


app.add_middleware(_track_memory)


def _time_requests(app):
    """How long every request took, by route, and which are in flight now
    (§782, `request_times.py`): a stall used to leave nothing behind - the
    access log has no line for a request that is never answered."""
    async def asgi(scope, receive, send):
        if scope.get("type") != "http":
            await app(scope, receive, send)
            return
        client = ""
        for name, value in scope.get("headers") or ():
            if name == b"x-fam-client":
                client = value.decode("latin-1")[:40]
                break
        token = request_times.begin(scope.get("method", ""), scope.get("path", ""), client)
        status = [0]

        async def sending(message):
            if message.get("type") == "http.response.start":
                status[0] = int(message.get("status") or 0)
            await send(message)

        try:
            await app(scope, receive, sending)
        finally:
            try:
                route = getattr(scope.get("route"), "path", "") or ""
                who = getattr((scope.get("state") or {}).get("listener"), "user_id", "") or ""
                request_times.end(token, status[0], route, who)
            except Exception:  # noqa: BLE001 - a measurement, never a failure
                pass
    return asgi


app.add_middleware(_time_requests)


#: While `WAITLIST` is on, the API a listener who is not active may still reach:
#: signing up and in, the waitlist's own endpoints, and the profile fields the
#: status page edits (`/api/me`: name, handle, photo; `/api/preferences`:
#: topics). Everything else - listening included - answers 403. The admin
#: endpoints check their own credential and are passed through for it.
#: `/api/thumb/` is a category's picture - nobody's data - which the landing
#: page's samples draw (§190), and `/api/logo/` a team's approved logo over
#: one (§821). `/api/image/` is a photo the status page shows
#: its owner, named by its own hash (§330).
WAITLIST_OPEN_PREFIXES = ("/api/auth/", "/api/waitlist/", "/api/admin/",
                          "/api/thumb/", "/api/image/", "/api/logo/",
                          "/api/team-logo/")
WAITLIST_OPEN_PATHS = frozenset({
    "/api/health", "/api/alive", "/api/voice/register", "/api/client-status",
    "/api/me", "/api/preferences",
    # The sign-up samples the landing page rotates (§190); their audio is
    # `_welcome_sample_request`.
    "/api/welcome",
    # Their account: read it, rename it, and above all delete it. Deleting
    # an account has to be reachable by everybody who has one (App Store
    # 5.1.1(v)), the waitlisted included.
    "/api/account",
    # A FAM Ambassador code lets its account off the waitlist (§648, the
    # owner 11.18), so a waitlisted account must be able to enter one.
    "/api/ambassador",
    # Stripe's webhook (§656) carries no session at all; its signature is
    # its whole authority (`billing.verify_signature`).
    "/api/billing/webhook",
    # Apple's server notifications (§657), signed like the webhook above.
    "/api/billing/apple/notifications",
})
#: Pages that are the app, sent to the waitlist instead while it is on. A
#: shared *episode* (`/s/<id>`) is not here: anyone may listen to one, waitlist
#: or not (the owner, 01/10) - see `_shared_episode_request` for the audio it
#: needs. Nor is a shared *playlist* (`/m/<id>`, §741): somebody it is not
#: open to gets its own page, that edition's written episodes and a door
#: (§768), never the app -
#: see `_shared_mix_request`.
WAITLIST_CLOSED_PAGES = ("/app", "/index.html")
WAITLIST_CLOSED_PAGE_PREFIXES = ("/v/",)


def _shared_episode_request(request: Request) -> bool:
    """Whether this API call is a shared episode's landing page at work.

    Two calls make that page go: counting the open, and the audio itself. The
    audio endpoint is the whole app's, so it is let through only for exactly
    what somebody shared - that question at that length, from the share
    surface, with nothing attached - and never for anything else a stranger
    might type into the same URL.
    """
    path = request.url.path
    if path.startswith("/api/share/") and path.endswith("/open"):
        return True
    # The share itself (`share_read`), which the app reads to play a
    # `/s/<id>` link it was opened with (§575) - the web page has it in its
    # HTML. Public by construction, and a 404 for anything that is not one.
    if (request.method in ("GET", "HEAD") and path.startswith("/api/share/")
            and path.count("/") == 3 and path != "/api/share/card"):
        return True
    # The pictures the page names in its head (§575): the link preview's
    # JPEG and the story card. They are fetched by Messages, WhatsApp, X and
    # the rest - none of which has an account - so behind the gate a shared
    # link drew only its title and FAM's icon. Both are public by design and
    # each is a 404 for any id that is not a share.
    if request.method in ("GET", "HEAD") and (
            path == "/api/share/card"
            or (path.startswith("/api/share/")
                and path.endswith(("/preview.jpg", "/wide.jpg", "/sticker.png",
                                   "/story.jpg", "/post.jpg")))):
        return True
    if path != "/api/audio":
        return False
    params = request.query_params
    if params.get("surface") != "share":
        return False
    if any(params.get(k) for k in ("attach", "context", "topic_id")):
        return False
    # The link's own episode, replayed by id (§612) - and no other id.
    if params.get("episode"):
        return SHARES.is_shared_episode(params.get("q", ""), params.get("minutes", ""),
                                        params.get("episode", ""))
    return SHARES.is_shared(params.get("q", ""), params.get("minutes", ""))


def _shared_mix_request(request: Request) -> bool:
    """Whether this API call is a shared playlist's page at work (§741).

    Its pictures, which every link previewer fetches with no account, and
    the audio of **an episode of the edition the link names that is already
    written** - a replay (`cached_only`, so nothing is ever written for
    it), at the DailyFAM length, with nothing attached and no voice picked,
    and a question that is one of that public playlist's items on that day.
    Nothing else typed into the same URL. Until §768 the audio had to be
    kept too, and only one episode played; the owner, 12.4, on a page where
    nothing would play: "Similar to a sent episode, you should be able to
    listen to the episodes of the sent playlist without being redirected."
    So a written episode nobody has heard yet is voiced for the visitor, as
    a shared episode's is - the page still cannot write a script.
    """
    path = request.url.path
    if request.method in ("GET", "HEAD") and path.startswith("/api/mixes/") \
            and path.endswith(("/preview.jpg", "/wide.jpg", "/sticker.png",
                               "/story.jpg")) and path.count("/") == 4:
        return True
    if path != "/api/audio":
        return False
    params = request.query_params
    if params.get("cached_only") != "true":
        return False
    if any(params.get(k) for k in ("attach", "context", "episode", "topic_id",
                                   "voice", "mix")):
        return False
    # Compared as numbers: the page sends what JSON gave it ("2" for 2.0).
    minutes = daily_edition.minutes()
    try:
        if float(params.get("minutes", "")) != float(minutes):
            return False
    except ValueError:
        return False
    q = params.get("q", "")
    mix = _public_mix_for(params.get("playlist", "")[:64]) if q else None
    if not mix:
        return False
    day = _mix_link_day(params.get("day", ""))
    # The cache is read only for the item that matches.
    return any(prompt == q and bool(_today_title(prompt, minutes))
               for _item, prompt in _mix_prompts(mix, day))


def _welcome_sample_request(request: Request) -> bool:
    """Whether this is the audio of one of the sign-up samples (§190).

    The waitlist's landing page rotates the same three episodes the app's
    sign-up screen does, for somebody who cannot get into the app yet. As
    with a shared episode, `/api/audio` is let through only for exactly
    those: a replay (`cached_only`, so nothing is written and no voice
    wakes), at the length the samples are kept at, nothing attached, and a
    question that is one of today's samples - never anything else typed into
    the same URL.
    """
    if request.url.path != "/api/audio":
        return False
    params = request.query_params
    if params.get("cached_only") != "true":
        return False
    if any(params.get(k) for k in ("attach", "context", "episode", "topic_id",
                                   "voice")):
        return False
    if params.get("minutes", "") != str(BROWSE_MINUTES):
        return False
    q = params.get("q", "")
    if not q or not any(ep.get("query") == q for ep in _welcome_episodes()):
        return False
    # Read again, not from the minute-old memo: audio evicted since then
    # would have this replay wake the voice for somebody with no account.
    return _audio_is_kept(q, BROWSE_MINUTES)


#: Where the web app lives (§701). The bare address is the website.
APP_PATH = "/app"
#: Query parameters the website itself reads; anything else on the bare
#: address is a link into the app, written before the app moved.
_WEBSITE_PARAMS = (waitlist_mod.REFERRAL_PARAM,)
#: Click ids other platforms add to every link tapped inside them. They say
#: where a visitor came from and carry nothing for the app: Instagram adds
#: `fbclid` to its bio link, which sent every visitor from there into the
#: app instead of the website (§774).
_TRACKING_PARAMS = frozenset((
    "fbclid", "igsh", "igshid", "gclid", "gbraid", "wbraid", "dclid",
    "gad_source", "srsltid", "_gl", "msclkid", "ttclid", "twclid",
    "li_fat_id", "mc_cid", "mc_eid", "yclid", "rdt_cid", "epik", "sccid"))


def _front_door(request: Request, listener):
    """What the bare address (`/`) is for this visitor (§701, the owner:
    "make the website be on familiarize.net and make the web version on
    familiarize.net/app").

    The website, served in place, for everybody - signed in or not, let in
    or waiting (§719). Only a link that carries something for the app is
    sent on to `/app` (`/?person=`, `/?mix=`,
    `/?billing=`, a notification's `/?listen=`): every link made while the
    app lived here keeps working. Returns the redirect, or None for the
    website.
    """
    query = request.url.query
    for key in request.query_params.keys():
        if (key not in _WEBSITE_PARAMS and not key.startswith("utm_")
                and key.lower() not in _TRACKING_PARAMS):
            return RedirectResponse(APP_PATH + "?" + query, status_code=302)
    # Signed in or not, the bare address is the website: nobody is sent on
    # from it (§719, the owner 30/11: "familiarize.net should go to the
    # website ... there should be no redirecting here").
    return None


def _waitlist_page_for(listener) -> str:
    if listener is not None and listener.status == waitlist_mod.WAITLISTED:
        return "/waitlist/me"
    return "/waitlist"


def _waitlist_refusal(request: Request, listener):
    """The response that keeps the app closed, or None to let it through.

    Enforced here, on the server, for every request, because a closed app that
    is closed only in the interface is open to anybody with curl. Only an
    'active' account passes; a guest or a waitlisted account is sent to the
    waitlist (a page) or told why (the API, 403 with `X-FAM-Waitlist` naming
    where to go, which the app's own pages follow).
    """
    if not settings.waitlist:
        return None
    if listener is not None and listener.status == waitlist_mod.ACTIVE:
        return None
    if _allowed_admin(listener):
        return None
    path = request.url.path
    target = _waitlist_page_for(listener)
    if path.startswith("/api/"):
        if path in WAITLIST_OPEN_PATHS or path.startswith(WAITLIST_OPEN_PREFIXES):
            return None
        if _admin_request(request):
            return None
        if (_shared_episode_request(request) or _welcome_sample_request(request)
                or _shared_mix_request(request)):
            return None
        return JSONResponse(
            {"detail": "FAM is open to members only while the waitlist is"
                       " running. Your place is saved.",
             "waitlist": listener.status if listener is not None and
                         listener.status else "guest",
             "redirect": target},
            status_code=403, headers={"X-FAM-Waitlist": target})
    # Normalised, because the static mount serves the shell for `/index.html/`
    # and `//` too, and a gate that matches only the spellings it thought of
    # is a gate with a side door.
    page = "/" + path.strip("/")
    # A guest is never moved off a page (§217, §231). The bare address is
    # the website for them (§701, `_front_door`); `/app` is the web app,
    # which opens on its own sign-in and sign-up, both in the app (§743):
    # an account made or signed into there that is still in line sees its
    # place on the app's own screen. The app stays closed all the same - every API call
    # above still refuses a guest - and only a referral link, which is an
    # invitation to join, goes to the waitlist page itself.
    if target == "/waitlist" and not request.query_params.get(
            waitlist_mod.REFERRAL_PARAM):
        return None
    # An account still in line stays in the app too (§743, the owner 12.3:
    # "it should stay within the app"): the shell is served, and draws its
    # own waitlist screen from `/api/waitlist/me`; every other API call is
    # still refused above. A kept release (`/v/`) is the rest of the app,
    # so it goes to the shell's front, never to the website; a playlist
    # link is its own page (§741).
    if target == "/waitlist/me":
        if page in WAITLIST_CLOSED_PAGES:
            return None
        if page.startswith(WAITLIST_CLOSED_PAGE_PREFIXES):
            return RedirectResponse("/app", status_code=302)
        return None
    if page in WAITLIST_CLOSED_PAGES or page.startswith(WAITLIST_CLOSED_PAGE_PREFIXES):
        query = request.url.query
        return RedirectResponse(target + ("?" + query if query else ""),
                                status_code=302)
    return None


#: Endpoints answered for a machine rather than for a listener, so no session
#: is minted for them. `/api/health` is a monitor's poll; `/api/voice/register`
#: is a GPU saying where it is. Both are called on a timer for ever, and a
#: session row per call is a store full of listeners who are not people.
MACHINE_PATHS = ("/api/health", "/api/alive", "/api/voice/register")


#: The public API's version. Every endpoint is reachable at `/api/v1/...` as
#: well as at `/api/...`, and the prefixed form is the one a shipped app must
#: use. The reason is the whole reason a version exists: an app on somebody's
#: phone cannot be redeployed with the server, so the day an endpoint has to
#: change shape, `/api/v2` can carry the new one while `/api/v1` keeps the
#: promise made to every phone already out there. Without a prefix that day
#: forces a choice between breaking installed apps and never changing the API.
API_VERSION = "v1"
API_PREFIX = f"/api/{API_VERSION}"


def version_prefix(app):
    """Serve `/api/v1/x` from the same handler as `/api/x`.

    A rewrite rather than a second set of routes: two registrations of one
    endpoint is two places for a decorator to drift, and the failure would be
    a native client quietly getting different behaviour from the web one.

    Declared after `carry_the_session` so it wraps it and therefore runs
    *first* - the session middleware decides what to do from the path, and it
    has to see the real one.
    """
    async def asgi(scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            if path.startswith(API_PREFIX + "/") or path == API_PREFIX:
                scope["path"] = "/api" + path[len(API_PREFIX):]
        await app(scope, receive, send)
    return asgi


app.add_middleware(version_prefix)


def client_version(app):
    """Keep the promise made to every installed client (§172, client_versions.py).

    A client names itself in `X-FAM-Client`. A release the registry marks
    `retired` gets a 426 with a sentence and the store link on everything but
    the two paths that let it say so; a `deprecated` one is served normally
    with `X-FAM-Client-Status: deprecated` on the response, so the app can
    suggest an update without being stopped. Anything unknown - no header, a
    TestFlight build, a simulator - is served exactly as before.
    """
    async def asgi(scope, receive, send):
        path = scope.get("path", "") if scope["type"] == "http" else ""
        if not path.startswith("/api/"):
            await app(scope, receive, send)
            return
        header = Headers(scope=scope).get(client_versions.HEADER, "")
        client_versions.record(header)
        verdict = client_versions.status_for(header) if header else None
        plain = ("/api" + path[len(API_PREFIX):]) if path.startswith(API_PREFIX + "/") else path
        if verdict and verdict["update_required"] and plain not in client_versions.RETIRED_MAY_REACH:
            refusal = JSONResponse(
                {"error": verdict["message"], "client": verdict,
                 "update_url": os.environ.get("APP_STORE_URL", "").strip() or None},
                status_code=426,
                headers={client_versions.STATUS_HEADER: verdict["status"]})
            await refusal(scope, receive, send)
            return
        if not (verdict and verdict["known"]):
            await app(scope, receive, send)
            return

        def status(headers):
            headers[client_versions.STATUS_HEADER] = verdict["status"]

        await app(scope, receive, _on_response_start(send, status))
    return asgi


app.add_middleware(client_version)


#: What every response says about how a browser may treat it (§620). The
#: server sent none of these: any site could draw FAM - `/admin` included -
#: inside a frame of its own, a response could be read as a type it was not
#: sent as, and nothing told a browser to come back over https.
SECURITY_HEADERS = {
    # Never guess a type: a picture is a picture, never a page.
    "X-Content-Type-Options": "nosniff",
    # Only FAM's own pages may frame FAM (the demo page frames the app).
    "X-Frame-Options": "SAMEORIGIN",
    "Content-Security-Policy": "frame-ancestors 'self'; base-uri 'self'; object-src 'none'",
    # A share or invite link's own address is not sent on to other sites.
    "Referrer-Policy": "strict-origin-when-cross-origin",
}
#: Sent only on a request that came over https (`_over_https`'s rule): told
#: once, a browser never tries this host over plain http again, which is the
#: one moment a cookie could be read off the air.
HSTS = "max-age=31536000"


def security_headers(app):
    """Add `SECURITY_HEADERS` to every response, and `HSTS` to one that was
    asked for over https. Plain ASGI, as the others are (§241); a header a
    handler set itself is left as it is. Added last, so it wraps every other
    middleware and covers what they answer themselves."""
    async def asgi(scope, receive, send):
        if scope["type"] != "http":
            await app(scope, receive, send)
            return
        https = scope.get("scheme") == "https" or (
            Headers(scope=scope).get("x-forwarded-proto", "")
            .split(",")[0].strip().lower() == "https")

        def add(headers):
            for name, value in SECURITY_HEADERS.items():
                if name not in headers:
                    headers[name] = value
            if https and "Strict-Transport-Security" not in headers:
                headers["Strict-Transport-Security"] = HSTS

        await app(scope, receive, _on_response_start(send, add))
    return asgi


app.add_middleware(security_headers)


#: The reads an app asks at launch and asks again when they are slow (the
#: iPhone's `timedReads`, less the two cheap questions asked of the server
#: itself and the notifications poll). §794.
COALESCED_READS = frozenset({
    "messages", "mixes", "mixes/fresh", "topics", "profile", "profile/stats", "circle",
    "friends", "friends/joined", "preferences", "categories", "categories/episodes",
    "explore/live", "godeeper", "auth/me", "myfam", "saved", "voices", "consent",
    "invite", "waitlist/me", "live/now", "explore", "searches/trending",
})
#: (session, path, query, clock, client) -> the future of the one build running.
_READS_IN_FLIGHT: dict = {}


def _read_name(path: str) -> str:
    for prefix in (API_PREFIX + "/", "/api/"):
        if path.startswith(prefix):
            return path[len(prefix):].strip("/")
    return ""


def _scope_token(scope) -> str:
    cookie = ""
    for name, value in scope.get("headers") or ():
        if name == b"authorization":
            text = value.decode("latin-1")
            if text[:7].lower() == "bearer ":
                return text[7:].strip()
        elif name == b"cookie":
            cookie = value.decode("latin-1")
    for part in cookie.split(";"):
        key, _, val = part.strip().partition("=")
        if key == accounts_mod.COOKIE_NAME:
            return val.strip()
    return ""


#: When a server is saturated (§800): every request thread busy with this
#: many more waiting, this many jobs queued for the background threads, or
#: this many reads building at once (a launch is about twenty).
SHED_THREAD_WAITERS = 8
SHED_QUEUED_JOBS = 32
SHED_READS_BUILDING = 120
SHED_RETRY_SECONDS = 2
#: How many reads were turned away, the last time, and why - for /api/alive.
_SHED: dict = {"count": 0, "last": 0.0, "why": ""}


def _saturated() -> str:
    """Why this server should turn a new read away, or "" (§800). Reads
    only memory; never raises."""
    try:
        if len(_READS_IN_FLIGHT) >= SHED_READS_BUILDING:
            return "reads"
        import anyio.to_thread

        lim = anyio.to_thread.current_default_thread_limiter()
        if (lim.borrowed_tokens >= lim.total_tokens
                and lim.statistics().tasks_waiting >= SHED_THREAD_WAITERS):
            return "request-threads"
        ex = getattr(asyncio.get_running_loop(), "_default_executor", None)
        if ex is not None and ex._work_queue.qsize() >= SHED_QUEUED_JOBS:
            return "worker-threads"
    except Exception:  # noqa: BLE001 - when unsure, serve
        return ""
    return ""


def coalesce_reads(app):
    """The same read from the same session, asked while it is being built,
    is answered by the build already running (§794).

    On 12.7 production's one processor ran at 100% and answered nobody: every
    phone asks about ten reads at launch, gives each eight seconds and asks
    again, and the server cannot stop work a phone has given up on - each
    re-ask was a second build of the same page, which made the next re-ask
    certain. Now a re-ask waits on the first build and gets its answer, so a
    slow server is not made slower by being asked again. Only GETs on
    `COALESCED_READS` with a session: no thread, no database, nothing kept
    once the build is answered (a fresh ask after it builds afresh)."""
    async def asgi(scope, receive, send):
        if (scope.get("type") != "http" or scope.get("method") != "GET"
                or _read_name(scope.get("path", "")) not in COALESCED_READS):
            await app(scope, receive, send)
            return
        token = _scope_token(scope)
        if not token:
            await app(scope, receive, send)
            return
        extra = tuple(value for name, value in scope.get("headers") or ()
                      if name in (b"x-fam-tz", b"x-fam-client", b"accept-encoding"))
        key = (token, scope.get("path", ""), scope.get("query_string", b""), extra)
        running = _READS_IN_FLIGHT.get(key)
        if running is not None:
            try:
                messages = await asyncio.shield(running)
            except Exception:  # noqa: BLE001 - the first failed: build our own
                messages = None
            if messages is not None:
                for message in messages:
                    await send(message)
                return
            await app(scope, receive, send)
            return
        busy = _saturated()
        if busy:
            # §800: too much waiting already. A quick "slow down" the apps
            # already honour (429, `X-FAM-Refused-By: pace`: the iPhone
            # waits `Retry-After` and asks once more, and so does the web)
            # costs nothing; queuing this build behind the others costs
            # everyone - it is how one launch held the processor for 30 s.
            _SHED["count"] += 1
            _SHED["last"] = time.time()
            _SHED["why"] = busy
            body = json.dumps({"detail": "Slow down a moment, then try again."}).encode()
            await send({"type": "http.response.start", "status": 429, "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"retry-after", str(SHED_RETRY_SECONDS).encode()),
                (b"x-fam-refused-by", b"pace"),
                (b"x-fam-shed", busy.encode()[:60]),
                (b"cache-control", b"no-store")]})
            await send({"type": "http.response.body", "body": body})
            return
        future = asyncio.get_running_loop().create_future()
        _READS_IN_FLIGHT[key] = future
        messages: list = []

        async def keeping(message):
            messages.append(message)
            try:
                await send(message)
            except Exception:  # noqa: BLE001 - this phone left; the re-ask has not
                pass

        try:
            await app(scope, receive, keeping)
        except BaseException:
            if not future.done():
                future.set_exception(RuntimeError("the first build failed"))
                future.exception()  # read here, so an unwaited failure is not logged
            raise
        finally:
            if _READS_IN_FLIGHT.get(key) is future:
                del _READS_IN_FLIGHT[key]
        if not future.done():
            future.set_result(messages)
    return asgi


app.add_middleware(coalesce_reads)


class LaunchReport(BaseModel):
    #: From the app's first frame to every tab holding a fresh answer.
    total_ms: float = 0
    #: `[{"name": "feed", "ms": 412, "ok": true, "from_kept": false}, ...]`
    steps: list = Field(default_factory=list, max_length=40)


@app.post("/api/client/launch")
async def client_launch(req: LaunchReport, request: Request) -> dict:
    """What an app measured of its own launch (§782): each first read's
    name, how long its answer took and whether it came. Kept in memory for
    `/api/admin/requests`; the totals' median is in `/api/health`."""
    _read_limit(request)
    request_times.note_launch(_listener(request) or "",
                              request.headers.get(client_versions.HEADER, ""),
                              req.steps, req.total_ms)
    return {"ok": True}


@app.get("/api/admin/requests")
async def admin_requests(request: Request) -> dict:
    """Every route's timings, the requests in flight, the last slow ones
    with who waited, each app's launch report, and the database's slow
    waits with who held what (§782)."""
    _require_admin(request)
    out = request_times.admin_report()
    out["database_waits"] = db_mod.waits_report()
    return out


@app.get("/api/client-status")
async def client_status(request: Request) -> dict:
    """What the server makes of the calling client: supported, deprecated
    (works, suggest an update) or retired (update required). A native app asks
    this at launch; the answer comes from `releases/registry.json`."""
    return client_versions.status_for(request.headers.get(client_versions.HEADER, ""))


_ARCHIVE_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                  ".css": "text/css; charset=utf-8", ".json": "application/json"}


@app.get("/v/{version}")
async def web_release_root(version: str):
    return RedirectResponse(f"/v/{quote(version)}/", status_code=307)


@app.get("/v/{version}/{name:path}")
async def web_release(version: str, name: str = ""):
    """A kept web release, served whole against this server (§172).

    Only files the release's manifest lists, and nothing from a retired
    release: a retired version is one whose API calls are refused, so serving
    its page would only show a screen that cannot work.
    """
    release = client_versions.find("web", version)
    if release is None or client_versions.archive_dir(version) is None:
        raise HTTPException(status_code=404, detail=f"No kept web release {version!r}.")
    if release.status == "retired":
        return HTMLResponse(
            f"<!doctype html><meta charset=utf-8><title>FAM {version}</title>"
            f"<p>FAM web {version} is retired: its API calls are refused by this "
            "server. It is kept in the repository, not served.</p>", status_code=410)
    name = name or "index.html"
    files = client_versions.manifest(version).get("files", {})
    if name not in files:
        raise HTTPException(status_code=404, detail=f"{name} is not part of web {version}.")
    path = client_versions.archive_dir(version) / name
    suffix = path.suffix.lower()
    return Response(path.read_bytes(),
                    media_type=_ARCHIVE_TYPES.get(suffix, "application/octet-stream"),
                    # An archive never changes, and a stale shell must not be
                    # mistaken for it either: revalidate, then trust.
                    headers={"Cache-Control": "no-cache"})


def _session_token(request: Request) -> str:
    """The session token, from the cookie or from an Authorization header.

    Two carriers, one session model. The web client uses the HttpOnly cookie
    and cannot read it, which is what makes an XSS unable to walk off with
    somebody's identity. A native app has no cookie jar worth relying on -
    iOS clears `HTTPCookieStorage` under conditions the app does not control,
    and "the listener silently became a different listener" is the worst
    failure available to a product whose personalisation is an append-only log
    keyed on that id - so it holds the same token in the Keychain and sends it
    as `Authorization: Bearer`.

    The settled rule is untouched: **the id still never comes from the
    client.** A bearer token is the same server-minted, high-entropy,
    revocable, never-stored-in-the-clear string the cookie carries. What
    changes is the envelope, not the trust.

    The cookie wins when both are present. A browser attaches its cookie
    automatically, so a header alongside it is either a mistake or somebody
    testing whether one overrides the other; the answer is no.
    """
    cookie = request.cookies.get(accounts_mod.COOKIE_NAME, "")
    if cookie:
        return cookie
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() == "bearer" and value.strip():
        return value.strip()
    return ""


def _set_session_cookie(response, request: Request, token: str) -> None:
    """HttpOnly so page scripts cannot read it, which is what makes an XSS
    unable to walk off with someone's identity. Secure only over https, or the
    cookie would be dropped on the http://<lan-ip> address a phone uses."""
    response.set_cookie(
        accounts_mod.COOKIE_NAME,
        token,
        max_age=accounts_mod.SESSION_TTL,
        httponly=True,
        samesite="lax",
        secure=_over_https(request),
        path="/",
    )


def _surface(cached_only: bool, topic_id: str, context: str) -> str:
    """Which part of the app spent this money.

    Derived rather than passed, because the interface already says it in the
    parameters it sends. It matters for pricing: Explore replays and never
    writes a script, so an Explore-heavy listener costs a fraction of a
    search-heavy one, and a single blended per-listener number hides that.
    """
    if cached_only:
        return "explore"
    if topic_id:
        return "myfam"
    if context:
        return "godeeper"
    return "search"


def _served_tile_query(topic_id: str, user: str = "") -> str:
    """The question a DailyFAM tile with this id asks, if the server serves
    one (§656 review): the evergreen bank, Start here, the live story pool or
    the Trending edition - so a tile is free whether or not its episode is
    written yet, and a made-up id buys nothing. Held in memory; no store
    read, no network."""
    for table in (topics_mod.BANK_BY_ID, topics_mod.STARTUP_BY_ID):
        tile = table.get(topic_id)
        if tile is not None:
            return tile.query
    now = time.time()
    try:
        if user and topic_id.startswith(topics_mod.INTEREST_TILE_PREFIX):
            # A tile composed from this listener's own chosen interests
            # (§695) - theirs only, so a made-up id still buys nothing.
            prefs = PREFS.get(user)
            for tile in topics_mod.interest_topics(
                    tuple(prefs.interests) + tuple(prefs.topics)):
                if tile.id == topic_id:
                    return tile.query
        if user and topic_id.startswith(topics_mod.QUOTE_TILE_PREFIX):
            # A followed company's price card with no story held (§720):
            # theirs only, by the ticker the watcher resolved for it.
            prefs = PREFS.get(user)
            symbol = topic_id[len(topics_mod.QUOTE_TILE_PREFIX):]
            for subject in topics_mod.chosen_subjects(
                    tuple(prefs.interests) + tuple(prefs.topics)):
                if symbol and watch_mod.symbol_for(subject.name) == symbol:
                    return topics_mod.quote_query(subject.label)
        if user and topic_id.startswith(topics_mod.GAME_TILE_PREFIX):
            # A followed team's game with no story held (§739): theirs only,
            # read off the scoreboard the rail drew it from.
            prefs = PREFS.get(user)
            for game in topics_mod.followed_games(
                    tuple(prefs.interests) + tuple(prefs.topics), now):
                if game.get("id") == topic_id:
                    return game.get("query") or ""
        # Any game or price on Explore's rails with no story held (12.9.26
        # packet, §833): off the scoreboard's day cards and the markets
        # sweep, for anybody - each "" for an id they do not hold.
        if topic_id.startswith(topics_mod.GAME_TILE_PREFIX):
            asked = topics_mod.sweep_game_query(topic_id)
            if asked:
                return asked
        if topic_id.startswith(topics_mod.QUOTE_TILE_PREFIX):
            asked = topics_mod.sweep_quote_query(topic_id[len(topics_mod.QUOTE_TILE_PREFIX):])
            if asked:
                return asked
        for tile in topics_mod.live_topics(now):
            if tile.id == topic_id:
                return tile.query
        # An event the watcher raised for a followed subject (§706).
        watched = watch_mod.query_for(topic_id)
        if watched:
            return watched
        for tile in topics_mod.topics_from_stories(
                trending_bank.stories_in_memory(now), now=now):
            if tile.id == topic_id:
                return tile.query
    except Exception:  # noqa: BLE001 - unknown is counted as a search
        log.exception("could not look up tile %r", topic_id)
    return ""


def _mix_plays(found, query: str) -> bool:
    if found is None:
        return False
    if any(mixes_mod.plays_item(i, query) for i in found.items):
        return True
    # An item whose subject the watcher holds an event for plays the event's
    # own question (§706), which is no daily template.
    plain = mixes_mod._plain(query)
    return any(getattr(i, "follow", False)
               and mixes_mod._plain(daily_edition.prompt_for(i)) == plain
               for i in found.items)


def _spend_surface(user: str, plan, where: str, topic_id: str, context: str,
                   mix: str, cached_only: bool) -> str:
    """The surface a play is counted against (§656): "godeeper" or "search"
    spend an ask; "myfam" is a browse episode, free.

    The surface, `topic_id` and `mix` are the client's words, so none of
    them alone makes a play free - a free listener could otherwise name any
    question a DailyFAM tile and search without limit. A play is a browse
    episode only when the server can see it is one: an episode of the named
    mix (or, for an older client that sends no `mix`, of one of the
    listener's own mixes), a bank topic's own question, or - off the search
    bar - an episode already written, which costs no model call."""
    if cached_only:
        return "explore"
    if context:
        return "godeeper"
    query = plan.query
    if mix and _mix_plays(MIXES.get_editable(user, mix)
                          or _public_mix_for(mix, user), query):
        return "myfam"
    served = _served_tile_query(topic_id, user) if topic_id else ""
    if served and mixes_mod._plain(served) == mixes_mod._plain(query):
        return "myfam"
    # A shared link, a history replay, a tile: off the search bar, an
    # episode already written is a replay, not a search.
    if where != "search" and (plan.episode or _already_written(plan)):
        return "myfam"
    if where != "search" and (topic_id or mix or where in BROWSE_SURFACES):
        try:
            if user and any(_mix_plays(m, query) for m in MIXES.list_for_user(user)):
                return "myfam"
        except Exception:  # noqa: BLE001 - counted as a search, never refused
            log.exception("could not read %r's mixes", user)
    return "search"


def _take_half_a_mix(request: Request, user: str, mix_id: str,
                     episode_key: str) -> None:
    """A free listener hears half of a myFAM mix a day (§656, the owner
    11.18: "stopped half way through ... not able to finish it without the
    subscription"). Counted as distinct episodes of that mix, so replaying
    one is free; the one past half is refused with the plans sheet's
    verdict. Nothing is counted while quotas are off, or for a paid tier."""
    if not user or not quotas.settings_enforcing():
        return
    tier_name = _tier(request)
    if entitlements.at_least(tier_name, billing.PAID_TIER):
        return
    found = MIXES.get_editable(user, mix_id) or _public_mix_for(mix_id, user)
    if found is None:
        return
    episodes = len([i for i in found.items if not getattr(i, "pending", False)])
    if episodes <= 0:
        return
    allowance = billing.mix_allowance(episodes)
    day = time.strftime("%Y-%m-%d", time.gmtime())
    if BILLING.take_mix_episode(user, mix_id, day, episode_key or "", allowance):
        return
    resets = quotas.window_end("day", time.time())
    verdict = {
        "allowed": False, "resource": "mix", "tier": tier_name,
        "window": "day", "used": allowance, "limit": allowance,
        "unlimited": False, "remaining": 0, "resets_at": resets,
        "charged": False, "service": "this playlist",
        "title": "You've heard half of this playlist",
        "message": (f"FAM Free plays {allowance} of this playlist's {episodes} "
                    "episodes a day. FAM Premium plays all of it."),
    }
    log.info("half a mix refused %s for %s", mix_id, user)
    raise HTTPException(status_code=429, detail=verdict["message"],
                        headers={"X-FAM-Quota": json.dumps(verdict),
                                 "X-FAM-Refused-By": "quota"})


def _may_be_private(where: str, context: str, topic_id: str) -> bool:
    """Whether this play may be private (§282, §285): a search, or a Go
    Deeper - a follow-up on what was heard (`context`), never a bank tile."""
    return where == "search" or (where == "other" and bool(context)
                                 and not topic_id)


#: Where a tap may say it came from (§147). The interface sends it, because
#: `_surface` cannot tell a DailyFAM play or a shared link from a search by
#: the parameters alone - and Explore is searched episodes only.
PLAY_SURFACES = ("search", "myfam", "dailyfam", "share", "other")

#: The surfaces that offer no length and no voice: `BROWSE_MINUTES`, and a
#: voice drawn from the bank per episode (§147).
BROWSE_SURFACES = ("myfam", "dailyfam")


def _play_surface(surface: str, cached_only: bool, topic_id: str,
                  context: str) -> str:
    """Which surface this play is, for the rules §147 hangs on it."""
    if cached_only:
        return "explore"
    named = (surface or "").strip().lower()
    if named in PLAY_SURFACES:
        return named
    derived = _surface(cached_only, topic_id, context)
    return "other" if derived == "godeeper" else derived


def _voice_engine() -> str:
    """The production engine's name, or "" when nothing but a tone speaks."""
    for cls in production_engines():
        try:
            if cls.available():
                return cls.name
        except Exception:  # noqa: BLE001 - a name, never a reason to fail
            continue
    return ""


def _chosen_voice(user: str) -> str:
    """The bank voice this listener's searches are spoken in, or "" for the
    default. A choice whose voice has left the bank is the default again."""
    try:
        chosen = voice_bank.bank().choice(user)
    except Exception:  # noqa: BLE001 - the default voice still speaks
        log.exception("could not read a listener's voice choice")
        return ""
    return chosen if chosen and voice_bank.known(chosen) else ""


def _served_keys(plan) -> list[str]:
    """The cache keys whose episode a search for `plan` would be answered
    from, the one the pipeline will serve first (§702). The exact key while
    its script is current; otherwise the near match (`CACHE_VECTOR`) the
    serving path swaps to - the same local scan, no model call - and then the
    exact key, whose kept audio still names a voice."""
    key = _episode_key(plan)
    store = SCRIPT_CACHE
    if not key or store is None:
        return []
    keys = [key]
    try:
        if not _cache_holds(key):
            bucket = bucket_for(plan)
            near = store.nearest(bucket, plan.query) if bucket else None
            if near and near[0] != key and _cache_holds(near[0]):
                keys.insert(0, near[0])
    except Exception:  # noqa: BLE001 - the exact key still answers
        log.exception("near-match probe failed while choosing a voice")
    return keys


def _kept_voice(plan, engine: str) -> str:
    """The bank slug the episode this search will be answered from was
    already made in on `engine`, or "" (§294, §702). Its kept audio first,
    last played first, so the search is a replay; then the voice kept beside
    its script. A near match answers for the neighbour it will play. A voice
    that has left the bank is skipped."""
    lookup = getattr(SCRIPT_CACHE, "audio_voices", None)
    # Key by key, the served one first: a near match's own voice comes before
    # audio left under the exact key by a script that is no longer current.
    for key in _served_keys(plan):
        try:
            kept = lookup(key) if lookup is not None else []
        except Exception:  # noqa: BLE001
            kept = []
        for voice in kept:
            if voice.split(":", 1)[0] == engine and voice_bank.known(voice):
                return voice_bank.slug_of(voice)
        try:
            slug = SCRIPT_CACHE.voice_of(key) if _cache_holds(key) else ""
        except Exception:  # noqa: BLE001
            slug = ""
        if slug and voice_bank.known(slug):
            return voice_bank.slug_of(slug)
    return ""


def _episode_voice(user: str, where: str, plan, asked: str,
                   picked: bool = False) -> Optional[str]:
    """The voice this play is spoken in (§147). None is the default voice.

    * **searchFAM** - the one surface with a voice picker. A voice picked for
      this search (`picked`, §447: the listener chose one on the search page
      or in the player since their last search) is honoured exactly. Left as
      it was - the default, or the voice they last picked - the search plays
      in the voice the episode's audio is already kept in, so a search
      somebody else voiced is a replay rather than a second voicing on the
      GPU; with nothing kept, the voice the request names, else the
      listener's kept choice. (§294 did this only for a listener who had
      never picked a voice; at the owner's direction it now holds for every
      search that did not pick one.)
    * **Everywhere else** - the voice kept beside the episode's script, and
      for an episode with none, one drawn at random from the bank and kept,
      so the next play is the same voice and replays its kept audio. Explore
      and a shared link never draw: they play the voice the episode was made
      in, or the default.

    On a machine with no production voice this is what the request named,
    exactly as before - there is no bank to draw from, only a tone.
    """
    engine = _voice_engine()
    if not engine:
        return asked or None
    slug = ""
    if where == "search":
        if asked and voice_bank.known(asked):
            slug = voice_bank.slug_of(asked)
        else:
            slug = _chosen_voice(user)
        # The app always names the voice it shows - the default, or the last
        # one picked - and naming it is not picking it for this search (§447).
        if not picked:
            slug = _kept_voice(plan, engine) or slug
    else:
        slug = _drawn_slug(_episode_key(plan), draw=where not in ("explore", "share"))
    if not slug or voice_bank.is_default(slug):
        return None
    return f"{engine}:{slug}"


def _drawn_slug(key: str, draw: bool = True) -> str:
    """The bank voice kept beside `key`'s script, or (with `draw`) one drawn
    at random and kept, so the next play is the same voice and replays its
    kept audio. The one definition a tap and voicing ahead (§610) share."""
    store = SCRIPT_CACHE
    try:
        slug = store.voice_of(key) if (key and store is not None) else ""
    except Exception:  # noqa: BLE001
        slug = ""
    if slug and not voice_bank.known(slug):
        slug = ""
    if not slug and draw:
        slug = voice_bank.random_slug()
        if key and store is not None and hasattr(store, "set_voice"):
            # First one wins: two listeners tapping one tile at once
            # hear the same voice.
            slug = store.set_voice(key, slug) or slug
    return slug


def _ahead_voice(key: str) -> Optional[str]:
    """The voice a tap on this written-ahead episode would play (§610): the
    browse surfaces' draw, exactly as `_episode_voice` makes it."""
    engine = _voice_engine()
    if not engine:
        return None
    slug = _drawn_slug(key)
    if not slug or voice_bank.is_default(slug):
        return None
    return f"{engine}:{slug}"


def _record_usage(user: str, usage: metering.Usage, *, surface: str,
                  minutes: int = 0, audio_seconds: float = 0.0,
                  cache_hit: bool = False) -> None:
    """Append this episode to the ledger. Never fails the request.

    Called after the listener already has their audio. A metering failure that
    became a failed episode would trade a gap in the billing record - which is
    recoverable, and which `MeterStore.record` logs loudly - for a broken
    product, which is not.
    """
    usage.audio_seconds = audio_seconds
    usage.cache_hit = cache_hit
    try:
        METER.record(user, usage, plan=ACCOUNTS.plan_for(user),
                     surface=surface, minutes=minutes)
    except Exception:  # noqa: BLE001 - the episode already played
        log.exception("could not meter an episode for %r", user)


def _listener(request: Request) -> str:
    """The id every store keys on, or "" when there is no session."""
    listener = getattr(request.state, "listener", None)
    return listener.user_id if listener else ""


def _require_listener(request: Request) -> str:
    user = _listener(request)
    if not user:
        raise HTTPException(status_code=503, detail="Could not start a session.")
    return user


#: What "Skip for now" costs, in one place. Playback is never gated: search,
#: myFAM, DailyFAM's episodes, Explore and Go Deeper all work with no account,
#: because a login in front of the first word breaks the one-sentence spec and
#: that mistake has already been avoided once here (see accounts.py).
#:
#: What *is* gated is everything the server keeps for you long-term - saved
#: mixes, chosen interests and language, Save for Later - on the product
#: decision that durable per-listener storage is what an account is for.
#:
#: **The interaction log is in that set now too** (PROBLEMS.md §127, at the
#: owner's direction, reversing what this comment used to say). It was left
#: outside on the argument that gating it would mean an anonymous feed could
#: never be ranked - true, and the owner's answer is that it should not be:
#: everything the algorithm learns about somebody belongs to their *account*,
#: and a guest session is a device, not a person. So a guest is never written
#: into the log at all (`_remembers`), a guest's feed is the startup set every
#: time, and signing up starts the account's history rather than adopting
#: whatever a borrowed phone had been doing. Listening itself is untouched.
ACCOUNT_REQUIRED = ("You need an account for this. Listening never needs one; "
                    "an account is what FAM remembers you by.")


def _remembers(request: Request) -> bool:
    """Whether anything this listener does may be written into the event log.

    One predicate for every write site, so "only accounts are remembered" is
    one rule rather than eleven `if` statements that drift. Plays, impressions,
    events from the client and the categories grown from them all read the
    log, so gating the writes is gating all of it. `_has_account` is the
    definition of an account, and this is only its name at the write sites.
    """
    return _has_account(request)


def _require_account(request: Request) -> str:
    """The listener id, but only if credentials are attached to it.

    401 rather than 403: the listener genuinely has an identity, it just has
    nothing proving it is theirs on another device. The interface reads the
    status and offers signup rather than printing a failure.
    """
    listener = getattr(request.state, "listener", None)
    if listener is None or not listener.user_id:
        raise HTTPException(status_code=503, detail="Could not start a session.")
    if not listener.is_authenticated:
        raise HTTPException(status_code=401, detail=ACCOUNT_REQUIRED)
    return listener.user_id


class MixRequest(BaseModel):
    # No `user` field: identity comes from the session cookie, never the body.
    name: Optional[str] = Field(None, max_length=mixes_mod.MAX_NAME)
    #: Bank ids as strings, or {"query": "..."} for a topic the listener typed.
    #: Validated in mixes.clean_items rather than here, so one place owns the
    #: rules and the message the listener sees.
    topic_ids: Optional[list[Union[str, dict]]] = None
    #: Public mixes appear on the listener's profile.
    public: Optional[bool] = None
    #: The mix's cover photo as a data URL; "" removes it, omitted keeps it.
    #: No `max_length` here on purpose: pydantic would refuse an oversized
    #: photo with a 422 the interface cannot read, where mixes.clean_cover
    #: refuses it with a sentence the listener can act on.
    cover: Optional[str] = None
    #: When the listener means to hear the mix, "HH:MM"; "" removes it. It is
    #: when their phone is told the mix is ready (`push.py`), never when its
    #: episodes are written.
    listen_at: Optional[str] = Field(None, max_length=8)
    #: Their IANA zone for `listen_at` (the browser's own); unreadable reads
    #: as the edition's zone.
    listen_tz: Optional[str] = Field(None, max_length=64)
    #: Operations instead of the whole list (11.7 packet, §498): topics to
    #: put in (ids, or {"query": ...} for a typed one) and ids to take out,
    #: merged into the mix **as it stands when the server writes**. A (+)
    #: sends these, so two quick taps - or two people on a joint mix - never
    #: undo each other the way two whole-list PATCHes from stale copies did.
    #: `topic_ids`, when sent, wins: it is a reorder or an older client.
    add: Optional[list[Union[str, dict]]] = Field(None, max_length=mixes_mod.MAX_TOPICS)
    remove: Optional[list[str]] = Field(None, max_length=mixes_mod.MAX_TOPICS)


def _adds_topics(mix, req: "MixRequest") -> bool:
    """Whether a PATCH puts a topic into the mix that is not there now."""
    if req.add:
        return True
    if req.topic_ids is None or mix is None:
        return bool(req.topic_ids)
    have = {item.id for item in mix.items}
    for topic in req.topic_ids:
        if isinstance(topic, dict):
            try:
                ident = mixes_mod.custom_item(topic.get("query", ""),
                                              topic.get("title", "")).id
            except mixes_mod.MixError:
                return True
        else:
            ident = str(topic)
        if ident not in have:
            return True
    return False


def _merged_topics(mix, add, remove) -> list:
    """The mix's items as a `topic_ids` payload, with `remove` taken out and
    `add` put on the end - read from the mix as it is now, with no await
    between this and the write."""
    gone = {str(r).lower() for r in (remove or [])}
    out = [({"query": i.query, "title": i.title} if i.custom else i.id)
           for i in mix.items if i.id.lower() not in gone]
    out.extend(add or [])
    return out


def _attachments_for(user: str, ids: str) -> tuple:
    """Resolve `attach=` into stored attachments, or say which one is gone.

    Silently dropping an expired attachment would produce an episode about a
    document the listener believes was read and was not - the exact failure
    this project treats as worse than an error.
    """
    wanted = [i for i in (ids or "").split(",") if i.strip()]
    if not wanted:
        return ()
    found = ATTACHMENTS.resolve(user, wanted)
    if len(found) != len(wanted):
        raise HTTPException(
            status_code=410,
            detail="An attachment has expired. Add it again and re-run the search.",
        )
    return tuple(found)


class AttachRequest(BaseModel):
    kind: str = Field(..., pattern="^(document|image|link)$")
    name: str = Field("", max_length=300)
    data: str = Field("", description="Base64 file contents; documents and photos")
    url: str = Field("", max_length=2000)


@app.post("/api/attach")
async def attach(req: AttachRequest, request: Request) -> dict:
    """Extract a document, photo or link once, when it is added.

    Deliberately not on the generation path: reading a PDF or fetching a page
    is a round-trip, and the one thing this product will not spend is seconds
    in front of the first word. Doing it here puts the cost while someone is
    still typing.

    **Only a link is paced as a spend.** A document or a photo is read locally
    and costs no model call and no outbound request, so it takes the reader's
    limit - the rule this file already applies to `/api/audio`, which asks the
    cache before pacing at all. Pacing them as generations meant attaching two
    files in a row - which the interface invites, since a search can carry
    several - answered the second one with "Slow down a moment", from a button
    that had just asked for it. A limiter that fires on correct use is not
    protecting anything.

    A link is different and stays paced: it is an outbound fetch of whatever
    address was typed, which is the one thing here somebody else pays for.
    """
    if req.kind == "link":
        _rate_limit(request)
    else:
        _read_limit(request)
    try:
        # Off the event loop (§620): a link is an outbound fetch of up to
        # eight seconds and a PDF is seconds of parsing, and on the loop that
        # is every listener's audio stopped while one attachment is read.
        item = await asyncio.to_thread(attachments_mod.build, req.kind, req.name,
                                       req.data, req.url)
    except attachments_mod.AttachmentError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    ATTACHMENTS.put(_listener(request), item)
    return item.as_dict()


@app.delete("/api/attach")
async def detach(request: Request, id: str = Query(..., max_length=64)) -> dict:
    _read_limit(request)
    return {"ok": ATTACHMENTS.delete(_listener(request), id)}


@app.get("/api/topics")
@off_the_loop
def bank(request: Request, ranked: bool = Query(False),
               interests: str = Query("", max_length=200)):
    """The whole shared bank, for the mix topic picker.

    `ranked` answers the question the picker's own heading was already
    claiming: it said "Suggested topics" over the bank in `topic.id` order,
    which is alphabetical by slug and suggests nothing. Ranked, it is the same
    ranker every personal rail on myFAM uses - `rank_from_history` over
    `taste`, plus the intro's chosen interests for somebody with no history.

    **A sort, never a filter.** The whole bank comes back either way, in a
    different order. A picker that hid what it did not rank would be a picker
    somebody could not find a topic in, and unlike a rail there is no
    "somewhere else to look" - this *is* the list. It also does not exclude
    what they have played, which a rail does: wanting a mix of subjects you
    already like is the entire point of a mix.
    """
    _read_limit(request)
    if not ranked:
        return {"topics": [t.as_dict() for t in topics_mod.TOPIC_BANK]}
    user = _listener(request)
    chosen = _interests_for(request, interests)
    profile = topics_mod.taste(EVENTS.for_user(user) if user else [],
                               interests=chosen)
    order = topics_mod.rank_bank(profile)
    return {"topics": [t.as_dict() for t in order],
            "personalised": bool(profile)}


@app.get("/api/mixes")
@off_the_loop
def list_mixes(request: Request):
    """This listener's DailyFAM mixes, each with its topics resolved.

    Account-gated along with the rest of /api/mixes: a mix is a thing the
    listener made and expects to find again, which is the definition this app
    uses for "needs an account". See ACCOUNT_REQUIRED.
    """
    _read_limit(request)
    user = _require_account(request)
    people: dict = {}
    own = MIXES.list_for_user(user)
    # Joined mixes go only to a client that asks (`joint=1`): an installed
    # client that predates joint mixes would draw owner controls on them that
    # can only refuse (`old-clients`).
    wants_joint = request.query_params.get("joint") == "1"
    joint = MIXES.joint_ids([m.id for m in own])
    # A mix added from somebody else's says whose it was; a joint mix
    # (11.7 packet) says who is in it and who added what - the ones this
    # listener owns, then the ones they were invited into.
    shown = list(own) + ([m for m in MIXES.joined(user)
                          if not MODERATION.is_apart(m.user_id, user)]
                         if wants_joint else [])
    # One read of the listening history for every mix's signals (§545).
    history = _mix_history(user)
    # One read of the taste profile for every mix's order today (§616).
    profile = _mix_taste(user) if shown else {}
    # And one read of the stories, each story's subject worked out once.
    today = _today_context_or_none() if shown else None
    return {
        # Each with its pictures, what changed since this listener last
        # heard it (§545) and today's order (§616), via `_mix_out`.
        "mixes": [_mix_out(m, user, people, m.id in joint or m.user_id != user, history,
                           profile, today)
                  for m in shown],
        "starters": [
            {"name": name, "topic_ids": list(ids)}
            for name, ids in mixes_mod.STARTER_MIXES
        ],
    }


def _fresh_mix_ids(mixes: list, now: Optional[float] = None) -> list:
    """The mixes whose episodes this morning's edition wrote and nobody has
    played since (§550): what the dot on the myFAM tab invites a tap on.

    Only an edition that finished counts - a dot for a mix nobody wrote
    would be an invitation to a wait - and neither a mix made after it ran
    nor one dormant when it ran is in it, because the edition wrote neither.
    A read of what is stored; [] on any failure (a dot is never worth an
    error)."""
    now = time.time() if now is None else now
    try:
        slot = daily_edition.last_slot(now)
        status = daily_edition.store().status(daily_edition.slot_id(slot)) or {}
        if status.get("status") != daily_edition.READY:
            return []
        built = float(status.get("built_at") or slot.timestamp())
        return [m.id for m in mixes
                if getattr(m, "items", None)
                and float(getattr(m, "created_at", 0.0) or 0.0) < built
                and daily_edition.is_active(m, built)
                and float(getattr(m, "played_at", 0.0) or 0.0) < built]
    except Exception:  # noqa: BLE001
        log.exception("could not read which mixes are new this morning")
        return []


@app.get("/api/mixes/fresh")
@off_the_loop
def fresh_mixes(request: Request) -> dict:
    """Which of this listener's mixes have a new edition waiting (§550), and
    the edition it is - the client draws one dot per edition and clears it
    once the listener has looked. A guest has no mixes: an empty answer,
    never a 401, because the tab bar asks on every screen."""
    _read_limit(request)
    listener = getattr(request.state, "listener", None)
    if listener is None or not listener.is_authenticated:
        return {"fresh": [], "edition": ""}
    user = listener.user_id
    shown = list(MIXES.list_for_user(user)) + [
        m for m in MIXES.joined(user) if not MODERATION.is_apart(m.user_id, user)]
    now = time.time()
    fresh = _fresh_mix_ids(shown, now)
    edition = daily_edition.slot_id(daily_edition.last_slot(now)) if fresh else ""
    return {"fresh": fresh, "edition": edition}


@app.get("/api/mixes/sample")
async def sample_mix(request: Request):
    """An example DailyFAM playlist for a listener with no account.

    Built from the evergreen bank (`topics.GUEST_SAMPLE_MIX`), so a guest sees
    what a mix *is* - a name, a handful of briefings and a play button -
    instead of only a wall. Nothing is stored and nothing is written: each
    item asks for the bank tile's own question at the browse length, the
    same episode myFAM's tile is, and a guest's tap on it plays only kept
    audio (see `_guest_play_gated`). Open to everybody; the interface asks for
    it only when `/api/mixes` answered 401.
    """
    _read_limit(request)
    name, ids = topics_mod.GUEST_SAMPLE_MIX
    items = []
    for topic_id in ids:
        topic = topics_mod.BANK_BY_ID.get(topic_id)
        if topic is None:
            continue
        item = mixes_mod.MixItem(topic.id, topic.title, topic.query, False,
                                 topic.subtitle, topic.icon).as_dict()
        # The bank tile's own words, never a dated edition: this is the same
        # episode as the myFAM tile, so one kept recording serves both.
        item.update(daily_prompt="", prompt="", minutes=BROWSE_MINUTES)
        _mark_guest_tiles([item], BROWSE_MINUTES)
        items.append(item)
    return {"mix": {"id": "sample", "name": name, "sample": True,
                    "items": items, "topics": items, "topic_ids": list(ids),
                    "custom_count": 0, "public": False, "cover": "",
                    "source_id": "", "created_at": 0, "updated_at": 0},
            "note": ("An example playlist. Create an account to make your "
                     "own - named for when you listen, fresh every morning.")}


@app.post("/api/mixes")
async def create_mix(req: MixRequest, request: Request):
    _read_limit(request)
    try:
        # Public unless the request says otherwise: a new mix is public by
        # default, at the owner's direction.
        account = _require_account(request)
        _require_feature(request, "mixes")
        _require_can_post(account)
        # The cheap checks first, so a refused mix never pays for a photo check.
        mixes_mod.clean_name(req.name or "")
        if req.cover:
            mixes_mod.clean_cover(req.cover)
        await _check_photo(request, account, req.cover)
        topic_ids = await _title_typed_topics(request, account, req.topic_ids or [])
        mix = MIXES.create(account, req.name or "", topic_ids,
                           req.cover or "", public=req.public is not False)
    except mixes_mod.MixError as exc:
        # Phrased for the listener: these are things they did, not faults.
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _record_mix_adds(mix)
    _write_mix_ahead(mix)
    return _mix_out(mix, account, {}, False)


@app.patch("/api/mixes/{mix_id}")
async def update_mix(mix_id: str, req: MixRequest, request: Request):
    _read_limit(request)
    account = _require_account(request)
    # §656: making a mix is paid - so adding to one is; renaming, sharing,
    # reordering or taking topics out of a mix they already have is not.
    if _adds_topics(MIXES.get_editable(account, mix_id), req):
        _require_feature(request, "mixes")
    kept = MIXES.get(account, mix_id)
    if kept is None and MIXES.is_member(mix_id, account):
        return await _update_joint_mix(mix_id, req, request, account)
    if kept is None:
        # Before anything is named or checked: a stranger's PATCH must not
        # spend a paid title call on somebody else's mix.
        raise HTTPException(status_code=404, detail="That playlist no longer exists.")
    ops = req.topic_ids is None and (req.add is not None or req.remove is not None)
    edits_topics = req.topic_ids is not None or ops
    before = kept if edits_topics else None
    if req.name is not None or req.cover or req.public:
        _require_can_post(account)
    if req.cover:
        try:
            if req.name is not None:
                mixes_mod.clean_name(req.name)
            mixes_mod.clean_cover(req.cover)
        except mixes_mod.MixError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        await _check_photo(request, account, req.cover,
                           before=(kept.cover if kept else "") or "")
    try:
        if ops:
            adds = await _title_typed_topics(request, account, req.add or [])
            now = MIXES.get(account, mix_id)
            if now is None:
                raise mixes_mod.MixError("That playlist no longer exists.")
            topic_ids = _merged_topics(now, adds, req.remove)
        else:
            topic_ids = (await _title_typed_topics(request, account, req.topic_ids)
                         if req.topic_ids is not None else None)
        mix = MIXES.update(account, mix_id, req.name, topic_ids, req.public,
                           req.cover, req.listen_at, req.listen_tz)
    except mixes_mod.MixError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if edits_topics:
        _record_mix_adds(mix, before=before)
        _write_mix_ahead(mix, before=before)
    return _mix_out(mix, account, {}, bool(MIXES.joint_ids([mix.id])))


#: What a member of a joint mix is told when they try to change what only
#: its owner may.
JOINT_OWNER_ONLY = ("Only the playlist's owner can rename it, change its cover, "
                    "make it public or private, or set its listen time.")


async def _update_joint_mix(mix_id: str, req: "MixRequest", request: Request,
                            account: str) -> dict:
    """A member's PATCH on a joint mix (11.7 packet): topics only."""
    if (req.name is not None or req.cover is not None or req.public is not None
            or req.listen_at is not None or req.listen_tz is not None):
        raise HTTPException(status_code=403, detail=JOINT_OWNER_ONLY)
    before = MIXES.get_editable(account, mix_id)
    if before is None:
        raise HTTPException(status_code=404, detail="That playlist no longer exists.")
    # A block made after joining is held to as well as one made before.
    if MODERATION.is_apart(before.user_id, account):
        raise HTTPException(status_code=404, detail="That playlist no longer exists.")
    ops = req.topic_ids is None and (req.add is not None or req.remove is not None)
    if req.topic_ids is None and not ops:
        return _mix_out(before, account, {}, True)
    _require_can_post(account)
    try:
        if ops:
            adds = await _title_typed_topics(request, account, req.add or [])
            now = MIXES.get_editable(account, mix_id)
            if now is None:
                raise mixes_mod.MixError("That playlist no longer exists.")
            topic_ids = _merged_topics(now, adds, req.remove)
        else:
            topic_ids = await _title_typed_topics(request, account, req.topic_ids)
        mix = MIXES.update_items(account, mix_id, topic_ids)
    except mixes_mod.MixError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _record_mix_adds(mix, before=before, by=account)
    _write_mix_ahead(mix, before=before)
    return _mix_out(mix, account, {}, True)


async def _title_typed_topics(request: Request, account: str, raw: list) -> list:
    """Give every newly typed topic a short name (11.7 packet, the owner's
    "most important thing" on the mix screen): a typed entry sent with no
    title - which is how a client says "name this for me" - is named by
    `topic_title.short_title`, so "positive story of the day of things
    happening in the world" goes into the mix as "Daily positive story".

    An entry that carries a title keeps it: that is a topic already in the
    mix being re-sent in a reorder or an edit, or a name the listener chose,
    and neither is renamed behind their back. The model is asked only where
    the listener's words may reach Anthropic (`consent.py`); otherwise, and
    whenever the call fails, the rule in code names it."""
    if not raw:
        return list(raw or [])
    allow = not _client_asks_consent(request) or CONSENT.given(account)
    # A paid call is paced like one (`limit-episodes`), and only when one
    # will be made: an untitled long prompt, a key, the switch, the consent.
    if allow and topic_title.will_call() and any(
            isinstance(e, dict) and e.get("query") and not str(e.get("title") or "").strip()
            and not topic_title.is_short(str(e["query"])) for e in raw):
        _rate_limit(request)
    usage = metering.Usage()
    out = []
    asked = 0
    for entry in raw:
        if isinstance(entry, dict) and entry.get("query") and not str(entry.get("title") or "").strip():
            # One save names at most a few by model; the rest by rule, so a
            # save is never a queue of model calls somebody waits through.
            ask = allow and asked < topic_title.MAX_MODEL_PER_SAVE
            if ask and not topic_title.is_short(str(entry["query"])):
                asked += 1
            title, how = await topic_title.short_title(
                str(entry["query"]), allow_model=ask, usage=usage)
            entry = dict(entry, title=title)
            log.info("mix topic titled (%s): %r", how, title)
        out.append(entry)
    if usage.model_calls and account:
        _record_usage(account, usage, surface="topic_title")
    return out


def _mix_out(mix, viewer: str, people: dict, joint: bool, history=None,
             profile=None, today=None) -> dict:
    """One mix as this viewer sees it, with each topic's picture and what
    changed since they last heard it (§545) - on every route that answers
    with a mix, so adding or reordering a topic never drops either.

    `history` is the viewer's listening history when the caller has already
    read it (the list reads it once for every mix); None reads it here.
    `profile` likewise their taste profile, for today's order (§616)."""
    body = _mix_body(mix, viewer, people, joint)
    # Titles first: a row with today's episode written wears its picture (§833).
    _mix_episode_titles(body)
    _mix_pictures(mix, body)
    # Quiet first, so nothing below counts, orders or headlines a topic
    # with no episode today; an event's title last, so an episode nobody
    # has written is never read as written (§716).
    found = _mix_watch(mix, body)
    if history is None:
        history = _mix_history(viewer)
    _mix_signals(viewer, [(mix, body)], history)
    for out in body.get("items") or ():
        if out.get("quiet"):
            out.pop("signal", None)
            out.pop("since", None)
    _mix_today(viewer, mix, body, history, profile, today)
    _mix_event_titles(body, found)
    return body


def _mix_taste(user: str) -> dict:
    """The taste profile today's order reads (§616): the one every rail
    reads, chosen interests included. {} when it cannot be read - an order
    without taste is still an order."""
    if not user:
        return {}
    try:
        prefs = PREFS.get(user)
        chosen = tuple(prefs.interests) + tuple(prefs.topics)
        return topics_mod.taste(EVENTS.for_user(user), interests=chosen)
    except Exception:  # noqa: BLE001
        log.exception("could not read the taste profile for a mix's order")
        return {}


def _today_context_or_none():
    """`_mix_today_context` for a list, or None (each mix then reads its
    own and logs) when the stories cannot be read - never the list's error."""
    try:
        return _mix_today_context(time.time())
    except Exception:  # noqa: BLE001
        log.exception("could not read the stories for today's mix order")
        return None


def _mix_today_context(now: float) -> dict:
    """What today's order reads that is the same for every mix in a request
    (§616): the Trending edition and the story pool, read once, and each
    story's subject worked out once (`signals.specific_subject` is a walk of
    the vocabulary) - so a list of mixes costs one pass over the stories,
    not one per item."""
    import signals as signals_mod

    edition = trending_bank.stories_in_memory(now)
    try:
        pool = stories_mod.pool().held(now)
    except Exception:  # noqa: BLE001 - no pool is no coverage, not an error
        pool = []
    seen: dict = {}

    def subject_of(story):
        key = id(story)
        if key not in seen:
            seen[key] = signals_mod.specific_subject(signals_mod.story_text(story))
        return seen[key]

    return {"now": now, "edition": edition, "pool": pool, "subject_of": subject_of,
            # Kept alive with the cache, so an id is never reused within it.
            "_keep": (edition, pool)}


def _mix_today(user: str, mix, body: dict, history: list, profile=None,
               context=None) -> None:
    """Today's order of a mix, its headline and its cover's tiles (§616, the
    owner's 11.14 notes: "automatically reorders the episodes (and displayed
    tiles on cover) to be in order of most trending/relevant stories").

    Adds, as new fields (`old-clients`):

    * `today_order` - item ids, best first (`mix_today.order`); what Play
      plays and the cover draws. `items` stays in the owner's order: it is
      the mix's contents, and what a reorder sends back.
    * each item's `today_why` - "update", "trending", "covered" or absent.
    * `headline` - the first item in today's order with something to say:
      `item_id`, `topic`, `title` (today's episode title, else the story's
      headline), `why` and `picture`.
    * `thumbs` - up to four pictures in today's order: the default cover of
      a mix with no photo of its own.
    * `cover_tiles` - the stack drawn on the card (option A): up to three
      of today's first stories with a picture, best first.

    A read of what is held (the history, the pool and edition in memory, the
    script cache, the event log); never a write or a model call, and **never
    fails the mix**: on any error the fields are left out and it is logged.
    """
    import mix_today
    import signals as signals_mod

    try:
        ctx = context or _mix_today_context(time.time())
        now = ctx["now"]
        if profile is None:
            profile = _mix_taste(user)
        heard = {normalize_query(r.get("query") or "") for r in history or ()}
        entries = []
        for n, (item, out) in enumerate(zip(mix.items, body.get("items") or ())):
            # A watched topic with nothing new has no place in today's
            # order, headline or cover (§716).
            if out.get("quiet"):
                continue
            cover = signals_mod.coverage(item, ctx["edition"], ctx["pool"], now,
                                         mix_today.COVERAGE_WINDOW, ctx["subject_of"])
            tags = mixes_mod.taste_tags(item)
            affinity = mix_today.affinity(tags, profile, topics_mod.tag_weight)
            signal = (out.get("signal") or {}).get("kind", "")
            written = out.get("episode_title") or ""
            # The playlist's page marks what was heard today (§691).
            if normalize_query(out.get("prompt") or "") in heard:
                out["heard_today"] = True
            entries.append(mix_today.Entry(
                item_id=item.id, position=n,
                heard_today=normalize_query(out.get("prompt") or "") in heard,
                written=bool(written), signal=signal,
                coverage=cover.outlets, in_edition=cover.in_edition,
                affinity=affinity,
                headline=written or (out.get("signal") or {}).get("headline", "")
                or cover.headline,
                picture=out.get("picture") or ""))
        day = daily_edition.edition_day(now).toordinal()
        ordered = mix_today.order(entries, day)
        by_id = {out.get("id"): out for out in body.get("items") or ()}
        for e in ordered:
            reason = mix_today.why(e)
            if reason and e.item_id in by_id:
                by_id[e.item_id]["today_why"] = reason
        # The tiles a cover draws: today's episode's own picture (the
        # player's) for the first few, once it is written.
        for e in ordered[:mix_today.THUMBS]:
            out = by_id.get(e.item_id) or {}
            if e.written:
                today_pic = _picture_url(out.get("prompt") or "", out.get("episode_title") or "",
                                         as_minutes(out.get("minutes") or BROWSE_MINUTES))
                e.picture = today_pic or e.picture
        body["today_order"] = [e.item_id for e in ordered]
        body["thumbs"] = mix_today.thumbs(ordered)
        # The stack on the card's cover (option A, the owner's pick of six,
        # §616): today's first three with a picture, best on top - each its
        # picture, its topic and whether today's episode is written.
        body["cover_tiles"] = [
            {"picture": e.picture, "label": (by_id.get(e.item_id) or {}).get("title") or "",
             "ready": bool(e.written)}
            for e in mix_today.tiles(ordered)]
        lead = mix_today.headline(ordered)
        if lead is not None:
            out = by_id.get(lead.item_id) or {}
            body["headline"] = {"item_id": lead.item_id, "topic": out.get("title") or "",
                                "title": lead.headline, "why": mix_today.why(lead),
                                "picture": lead.picture}
    except Exception:  # noqa: BLE001 - today's order is never worth the mix
        log.exception("could not work out today's order of a mix")
        for key in ("today_order", "thumbs", "headline", "cover_tiles"):
            body.pop(key, None)


def _mix_episode_titles(body: dict) -> None:
    """Each row called by today's episode, not its topic (§570, the owner
    11.12): once the edition has written a topic's episode for today, the row
    carries that episode's own title as `episode_title` - a new one every
    day, because every day is a new episode. The topic's name stays in
    `title`, because a reorder sends it back as the item (`_merged_topics`)
    and must never rename the topic after one day's story. Absent when
    today's episode is not written yet; the client then shows the topic.
    A cache read per row, never a write or a model call; never fails the mix."""
    items = list(body.get("items") or ())
    read = getattr(SCRIPT_CACHE, "rows_many", None)
    if read is not None:
        # Every row's episode in one read (§761), where it was three
        # statements a row: held, its title, its line.
        try:
            keys = [_today_key(out.get("prompt") or "", out.get("minutes"))
                    for out in items]
            rows = read([k for k in keys if k])
        except Exception:  # noqa: BLE001 - a missing title is no title
            return
        now = time.time()
        for out, key in zip(items, keys):
            row = rows.get(key)
            if row is None or not row.holds(now):
                continue
            title = row.title_text(now).strip()
            if title:
                out["episode_title"] = title
                hook = content_filter.scrub(row.summary_text(now).strip())
                if hook:
                    out["episode_hook"] = hook
        return
    for out in items:
        try:
            title = _today_title(out.get("prompt") or "", out.get("minutes"))
        except Exception:  # noqa: BLE001 - a missing title is no title
            title = ""
        if title:
            out["episode_title"] = title
            # And its one line (§691), for the playlist's row: a new field.
            hook = _today_hook(out.get("prompt") or "", out.get("minutes"))
            if hook:
                out["episode_hook"] = hook


def _today_key(prompt: str, minutes) -> str:
    """The cache key of today's episode of a mix item, "" when it has none:
    the one `_today_title` and `_today_hook` read."""
    if not prompt:
        return ""
    try:
        return _browse_key(prompt, as_minutes(minutes or BROWSE_MINUTES)) or ""
    except Exception:  # noqa: BLE001 - no key is no episode
        return ""


def _mix_watch(mix, body: dict) -> dict:
    """What the watcher holds for each followed topic (§706): a watched
    topic with nothing new carries `quiet` and when it last had something
    (`quiet_since`, 0 for never) - the client draws "Nothing new" and does
    not play it. Returns `{item id: event}` for `_mix_event_titles`. New
    fields only; never fails the mix."""
    events: dict = {}
    by_id = {item.id: item for item in getattr(mix, "items", ()) or ()}
    for out in body.get("items") or ():
        try:
            found = daily_edition.watched(by_id.get(out.get("id")))
        except Exception:  # noqa: BLE001 - unwatched is how it was
            found = None
        if not found:
            continue
        if found[0] == watch_mod.QUIET:
            out["quiet"] = True
            out["quiet_since"] = round(float(found[1] or 0.0), 1)
        elif found[0] == watch_mod.EVENT:
            events[out.get("id")] = found[1]
    return events


def _mix_event_titles(body: dict, events: dict) -> None:
    """A topic with an event is called by it until its episode is written:
    the event's title and direction as `episode_title` / `episode_hook`
    (§706). After `_mix_today`, which reads `episode_title` as "today's
    episode exists" (§716)."""
    for out in body.get("items") or ():
        event = (events or {}).get(out.get("id"))
        if event is None:
            continue
        out.setdefault("episode_title", event.title)
        if event.angle:
            out.setdefault("episode_hook", event.angle)


def _watch_subjects() -> list:
    """Every subject anybody follows, for the watcher (§706): the chosen
    topics of every listener and the followed topics of every active
    playlist, with how many follow each. `sendable` says whether the
    subject's name may be shown to a model: always when FAM's own
    vocabulary names it, and for a name only a listener typed, when
    somebody following it has said yes (`rule:app-review-safety`)."""
    import category_seed

    rows: dict = {}
    try:
        agreed = CONSENT.allowed_users(consent_mod.AI)
    except Exception:  # noqa: BLE001 - nobody agreed is the safe reading
        agreed = set()
    try:
        tree = topics_mod.category_tree()
        teams = set(category_seed.all_teams())
    except Exception:  # noqa: BLE001
        tree, teams = None, set()

    def ours(name: str) -> bool:
        try:
            return name in teams or (tree is not None and tree.get(name) is not None)
        except Exception:  # noqa: BLE001
            return False

    def add(label: str, user: str, known: bool) -> None:
        key = watch_mod.key_of(label)
        if not key:
            return
        row = rows.setdefault(key, {"label": label, "users": set(),
                                    "sendable": False})
        row["users"].add(user)
        row["sendable"] = row["sendable"] or known or ours(key) or user in agreed

    # Only accounts that are let in (§716): a waitlisted or suspended
    # account's topics spend no lookups and take no place under the pass's
    # ceiling. `_may_be_notified` is the waitlist's own question.
    for user, interests, typed in PREFS.all_followed():
        if not _may_be_notified(user):
            continue
        for subject in topics_mod.chosen_subjects(tuple(interests) + tuple(typed)):
            add(subject.label, user,
                subject.interest in topics_mod.CATALOGUE_BY_ID)
    for mix in MIXES.all_mixes():
        if not daily_edition.is_active(mix) or not _may_be_notified(mix.user_id):
            continue
        for item in mix.items:
            focused = "~" in str(item.id)
            for name in push_stories.usable_names(push_stories.names_of_item(item)):
                add(name, mix.user_id, not focused)
    return [{"label": r["label"], "followers": len(r["users"]),
             "sendable": r["sendable"]} for r in rows.values()]


async def _watch_made(_report: dict) -> None:
    """A pass raised an event: an active playlist holding its subject gets
    the new episode written ahead, as any topic added between editions is
    (§706, the owner: "continue to write the scripts for episodes on
    playlists that have been listened to in the last 48 hours"). The read
    of every mix is off the event loop (§716); the scheduling is on it."""
    def holding() -> list:
        return [mix for mix in MIXES.all_mixes()
                if daily_edition.is_active(mix) and any(
                    (daily_edition.watched(i) or ("",))[0] == watch_mod.EVENT
                    for i in mix.items)]

    try:
        for mix in await asyncio.to_thread(holding):
            _write_mix_ahead(mix, None)
    except Exception:  # noqa: BLE001 - the tap writes it instead
        log.exception("watch: could not write a playlist's event ahead")


def _mix_pictures(mix, body: dict) -> None:
    """Each topic row's picture (§545): the player's own picker over the
    item's words, so a row, its episode in the player and the card that
    leads with it never disagree. "" when nothing is approved; the client
    draws the subject's icon. Never fails the mix.

    **Today's episode's own picture once it is written** (12.9.26 packet,
    §833): read after `_mix_episode_titles`, a row with `episode_title`
    is pictured as the player draws that episode - its question, its title,
    its length - as the cover's tiles already were. A playlist of topics
    worded alike ("Today's trending pop culture story", "... sports story")
    wore one picture on every row while each episode had its own.

    **And never one picture twice in a playlist** (the guardrail the owner
    asked for): the rows pass through `thumbnails.spread`, as every screen
    of tiles does (§742) - a row whose picture another already wears takes
    another of its node's, else one above it, else none."""
    rows = []
    for item, out in zip(mix.items, body.get("items") or ()):
        written = (out.get("episode_title") or "").strip()
        picture = ""
        if written:
            picture = _picture_url(out.get("prompt") or item.query or "", written,
                                   as_minutes(out.get("minutes") or BROWSE_MINUTES))
        if not picture:
            words = item.title if item.title.lower() in (item.query or "").lower() else \
                f"{item.query} {item.title}".strip()
            picture = _picture_url(words, item.title)
        out["picture"] = picture
        rows.append({"thumb": picture, "query": out.get("prompt") or item.query or "",
                     "out": out})
    try:
        thumbnails_mod.spread(rows)
    except Exception:  # noqa: BLE001 - a repeat is never worth the mix
        log.exception("could not spread a playlist's pictures")
        return
    for row in rows:
        row["out"]["picture"] = row["thumb"]


def _mix_body(mix, viewer: str, people: dict, joint: bool) -> dict:
    """One mix as this viewer sees it.

    The owner sees everything (`as_dict`); a member of a joint mix sees what
    a stranger would (`public_dict`, so never the owner's listen time). A
    joint mix also carries `people` - the owner first, then the members, each
    a face: name, handle, picture, **never an id** - and each item's
    `added_by` is an index into that list (Spotify's face on each track), or
    absent when nobody on it can be named."""
    mine = mix.user_id == viewer
    body = mix.as_dict() if mine else mix.public_dict()
    body.update(_source_label(mix, people))
    body["role"] = "owner" if mine else "member"
    body["joint"] = bool(joint)
    if not joint:
        return body
    # Nobody the viewer is blocked from, either way, is shown to them.
    ids = [mix.user_id] + [m for m in MIXES.members(mix.id)
                           if m == viewer or not MODERATION.is_apart(m, viewer)]
    faces = []
    for uid in ids:
        if uid not in people:
            people[uid] = SOCIAL.person(uid)
        p = people[uid] or {}
        faces.append({"name": p.get("name") or "", "handle": p.get("handle") or "",
                      "avatar": p.get("avatar") or "", "owner": uid == mix.user_id,
                      "you": uid == viewer})
    body["people"] = faces
    index = {uid: n for n, uid in enumerate(ids)}
    for item, out in zip(mix.items, body["items"]):
        who = item.added_by or mix.user_id
        if who in index:
            out["added_by"] = index[who]
    return body


def _mix_history(user: str) -> list:
    """The listening history `_mix_signals` reads; [] when it cannot be read
    (a signal is never worth an error)."""
    try:
        return SAVED.history(user, limit=400) if user else []
    except Exception:  # noqa: BLE001
        log.exception("could not read the history for mix signals")
        return []


def _mix_signals(user: str, pairs: list, history=None) -> None:
    """Mark what changed in each mix since this listener last heard it (§545).

    `pairs` is `[(Mix, served dict), ...]`; each served dict gains `signal`
    (R5 on the card: kind, label, topic, headline, picture) when one of its
    items has one, and each such item gains `signal` and `since` (Q5's
    bubbles). A read of what is held - the listening history, the Trending
    edition and story pool in memory, the script cache - so nothing here
    waits or writes, and **nothing here may fail the list**: any error leaves
    the mixes as they were and is logged.
    """
    from datetime import datetime

    import signals as signals_mod

    try:
        now = time.time()
        rows = _mix_history(user) if history is None else history
        heard_by_query: dict = {}
        for row in rows:                       # newest first: keep the first
            heard_by_query.setdefault(normalize_query(row.get("query") or ""), row)
        edition = trending_bank.stories_in_memory(now)
        try:
            pool = stories_mod.pool().held(now)
        except Exception:  # noqa: BLE001 - no pool is no trending, not an error
            pool = []
        zone = listener_clock.zone()
        for mix, body in pairs:
            found_all = []
            for item, out in zip(mix.items, body.get("items") or ()):
                if not getattr(item, "follow", False):
                    continue
                prompt = out.get("prompt") or ""
                heard = signals_mod.Heard()
                if normalize_query(prompt) in heard_by_query:
                    heard.today = True
                else:
                    for earlier in mixes_mod.earlier_prompts(prompt, signals_mod.SINCE_DAYS):
                        row = heard_by_query.get(normalize_query(earlier))
                        if row:
                            heard.at = float(row.get("at") or 0.0)
                            heard.title = (row.get("title") or "").strip()
                            break
                found = signals_mod.item_signal(item, edition, pool, heard, now)
                if found is None:
                    continue
                found_all.append(found)
                out["signal"] = {"kind": found.kind, "label": signals_mod.LABELS[found.kind],
                                 "headline": found.headline}
                day = (datetime.fromtimestamp(heard.at, zone).strftime("%a")
                       if heard.at else "")
                out["since"] = signals_mod.bubbles(
                    heard, _today_title(prompt, out.get("minutes")) or found.headline, day)
            best = signals_mod.strongest(found_all)
            if best is not None:
                best.picture = _picture_url(best.query, best.headline)
                body["signal"] = best.card()
    except Exception:  # noqa: BLE001 - a signal is never worth the mixes list
        log.exception("could not work out what changed in this listener's mixes")


def _today_title(prompt: str, minutes) -> str:
    """The title of today's episode of a mix item, when it is written; ""
    otherwise. A cache read, never a write."""
    if not prompt or SCRIPT_CACHE is None:
        return ""
    try:
        key = _browse_key(prompt, as_minutes(minutes or BROWSE_MINUTES))
        if not key or not _cache_holds(key):
            return ""
        return (SCRIPT_CACHE.title(key) or "").strip()
    except Exception:  # noqa: BLE001 - a missing title is no title
        return ""


def _today_hook(prompt: str, minutes) -> str:
    """The stored one-line summary of today's episode of a mix item, "" when
    there is none. A cache read, never a write."""
    read = getattr(SCRIPT_CACHE, "summary", None)
    if not prompt or read is None:
        return ""
    try:
        key = _browse_key(prompt, as_minutes(minutes or BROWSE_MINUTES))
        return content_filter.scrub((read(key) or "").strip()) if key else ""
    except Exception:  # noqa: BLE001 - a missing line is no line
        return ""


def _record_mix_adds(mix, before=None, by: str = "") -> None:
    """Log a `mix_add` for every item this write put into a mix (§202).

    Only what is new - an item already in the mix before this write was
    counted when it went in, and renaming a mix or reordering it adds
    nothing. A mix needs an account, so this listener is always remembered;
    a failure here costs one signal and never the save.
    """
    had = {item.id for item in (before.items if before else ())}
    for item in mix.items:
        if item.id in had:
            continue
        try:
            # Whoever added it - on a joint mix, that may be a member.
            EVENTS.record(topics_mod.Event(
                by or mix.user_id, topics_mod.MIX_ADD, item.id, item.query,
                mixes_mod.taste_tags(item)))
        except Exception:  # noqa: BLE001 - a taste signal never fails a save
            log.exception("could not record a mix add for %r", item.id)


@app.delete("/api/mixes/{mix_id}")
async def delete_mix(mix_id: str, request: Request):
    _read_limit(request)
    account = _require_account(request)
    if not MIXES.delete(account, mix_id):
        if MIXES.is_member(mix_id, account):
            raise HTTPException(status_code=403, detail=(
                "Only the playlist's owner can delete it. You can leave it instead."))
        raise HTTPException(status_code=404, detail="That playlist no longer exists.")
    return {"ok": True}


class MixOpenRequest(BaseModel):
    #: True when an episode of the mix has started, not just its screen.
    played: bool = False


@app.post("/api/mixes/{mix_id}/open")
async def open_mix(mix_id: str, request: Request,
                   req: Optional[MixOpenRequest] = None):
    """The mix's screen was opened, or one of its episodes started (§359).

    Opening a **dormant** mix - not played, made or edited in
    `DAILY_EDITION_ACTIVE_HOURS` - writes its episodes in the background, so
    the seconds spent looking at the list are the writer's. A play stamps
    the mix (`played_at`), which is what keeps it in the morning edition.
    Never waits on a model call."""
    _read_limit(request)
    account = _require_account(request)
    mix = MIXES.get_editable(account, mix_id)
    if mix is None:
        raise HTTPException(status_code=404, detail="That playlist no longer exists.")
    dormant = not daily_edition.is_active(mix)
    writing = _write_mix_on_open(mix) if dormant else False
    if req is not None and req.played:
        # A member's play keeps a joint mix in the edition as surely as the
        # owner's: it is stamped on the mix, whoever pressed play.
        MIXES.note_played(mix.user_id, mix_id)
    return {"ok": True, "dormant": dormant, "writing": bool(writing)}


def _may_be_notified(user_id: str) -> bool:
    """Whether "your mix is ready" may reach this account: always, unless the
    waitlist is running and they are not let in yet (WAITLIST.md)."""
    if not settings.waitlist:
        return True
    try:
        return WAITLIST.status_of(user_id) == waitlist_mod.ACTIVE
    except Exception:  # noqa: BLE001 - unsure is no
        log.exception("push: could not read the waitlist status of %r", user_id)
        return False


# ---------------- Notifications (the 10.1 packet, third set; §562) ----------------
#
# One daily reminder per person ("Your myFAM is ready"), big stories, and
# followed finals. `push.py` and `push_stories.py` have the rules. These let
# a page (or the native app) say whether this server can deliver at all,
# hand over or take back where to deliver, and keep the listener's choices.

class PushSubscription(BaseModel):
    #: The browser's PushSubscription.toJSON(): {endpoint, keys: {p256dh, auth}}.
    subscription: dict = Field(default_factory=dict)
    #: The listener's IANA zone (§562), kept with their choices so the daily
    #: time and quiet hours are on their clock. Unreadable reads as unset.
    tz: Optional[str] = Field(None, max_length=64)


class PushPrefs(BaseModel):
    daily: Optional[bool] = None
    #: "HH:MM", or "" to go back to the learned time.
    daily_at: Optional[str] = Field(None, max_length=8)
    breaking: Optional[bool] = None
    finals: Optional[bool] = None
    tz: Optional[str] = Field(None, max_length=64)
    #: The first run's moments (§735), [{id, at}]: the daily reminder goes at
    #: the first of them.
    moments: Optional[list] = Field(None, max_length=len(push_mod.MOMENTS))


def _push_plays(user_id: str) -> list:
    """When this person played anything, newest first: what the daily
    reminder learns its time from, and how it knows it was ignored."""
    return [e.at for e in EVENTS.for_user(user_id, 400)
            if e.kind in ("play", "complete")]


def _followed_labels(user_id: str) -> list:
    """What this person chose to follow, as it is said (§696): the names the
    daily reminder may lead with."""
    prefs = PREFS.get(user_id)
    return [s.label for s in topics_mod.chosen_subjects(
        tuple(prefs.interests) + tuple(prefs.topics))]


#: The mix a listener's chosen topics become at the end of sign-up (§696).
FOLLOW_MIX_NAME = "My topics"


@app.post("/api/follow/mix")
async def follow_mix(request: Request) -> dict:
    """Make the listener's chosen topics their first mix (§696, the owner:
    "sign-up interests become a first personal mix in myFAM, ready to play
    daily"). Once: a listener who already has any mix keeps what they have.
    Public, as every new mix is (§697) - but marked as made from what they
    follow, so while they are in private mode only their followers see it
    (`_mix_shown_to`). Each topic is titled by its own name, so no naming
    call is made. Its subjects are
    written ahead as any saved mix's are (`_write_mix_ahead`)."""
    _read_limit(request)
    account = _require_account(request)
    if MIXES.list_for_user(account):
        return {"mix": None, "made": False}
    prefs = PREFS.get(account)
    subjects = topics_mod.chosen_subjects(
        tuple(prefs.interests) + tuple(prefs.topics))[:mixes_mod.MAX_TOPICS]
    if not subjects:
        return {"mix": None, "made": False}
    # Each subject is followed by its name (§720): the playlist's daily
    # prompt is "today's episode of <name>", never the composed tile's
    # "what is the latest news on <name> this week".
    entries = []
    seen: set = set()
    for subject in subjects:
        label = content_filter.scrub(subject.label)
        if label and label.lower() not in seen:
            seen.add(label.lower())
            # A public mix shows its titles to other people (§697).
            entries.append({"query": label, "title": label})
    try:
        # A suspended account posts nothing that reaches anybody: theirs is
        # made private (`_require_can_post`'s rule, without refusing a mix
        # nobody but them will see).
        mix = MIXES.create(account, FOLLOW_MIX_NAME, entries, "",
                           public=not MODERATION.is_suspended(account),
                           made_from=mixes_mod.FROM_FOLLOWS)
    except mixes_mod.MixError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _record_mix_adds(mix)
    _write_mix_ahead(mix)
    return {"mix": _mix_out(mix, account, {}, False), "made": True}


def _push_follows(user_id: str) -> list:
    """What this person chose to follow (§562): the subjects in their mixes
    and their chosen interests that name one. Never what they were inferred
    to like - a phone is told only about what they asked to hear about."""
    names: list = []
    for mix in MIXES.list_for_user(user_id):
        for item in mix.items:
            names.extend(push_stories.names_of_item(item))
    try:
        names.extend(push_stories.names_of_interests(PREFS.get(user_id).interests))
    except Exception:  # noqa: BLE001 - the mixes still count
        log.exception("push: could not read the interests of %r", user_id)
    return names


async def _push_stories_pass() -> None:
    await push_stories.tick(PUSH, _push_follows, allowed=_may_be_notified,
                            generator=_EDITION_WRITER, cache=SCRIPT_CACHE)


def _push_choices(user_id: str) -> dict:
    """Their switches, and when the daily reminder goes and why."""
    prefs = PUSH.prefs(user_id)
    mixes = [m for m in MIXES.list_for_user(user_id) if m.items]
    at, _zone, source = push_mod.daily_time(prefs, mixes, _push_plays(user_id), time.time(),
                                            push_mod.reminders_for(user_id, PUSH))
    return {"daily": prefs["daily"], "daily_at": prefs["daily_at"],
            "breaking": prefs["breaking"], "finals": prefs["finals"],
            "moments": prefs.get("moments") or [],
            "daily_time": at, "daily_source": source}


@app.get("/api/push")
async def push_status(request: Request):
    """Whether this server sends notifications, its public key if so,
    whether this listener has anywhere to receive one, and their choices."""
    _read_limit(request)
    body = push_mod.status()
    user = _listener(request)
    account = bool(user) and _has_account(request)
    body["subscribed"] = account and bool(PUSH.subscriptions(user))
    if account:
        # Somebody who subscribed before their zone was kept with their
        # choices (§562) gets it from the clock every request carries, so
        # their quiet hours and daily time are on their own clock, not the
        # edition's. Only filled, never overwritten: Settings can pin one.
        zone = push_mod.clean_zone(request.headers.get(listener_clock.HEADER, ""))
        if zone and not PUSH.prefs(user)["tz"]:
            PUSH.set_prefs(user, tz=zone)
        body["prefs"] = await asyncio.to_thread(_push_choices, user)
    return body


@app.post("/api/push/prefs")
async def push_prefs(req: PushPrefs, request: Request):
    """Change what this listener is told and when (§562)."""
    _read_limit(request)
    account = _require_account(request)
    try:
        PUSH.set_prefs(account, daily=req.daily, daily_at=req.daily_at,
                       moments=req.moments,
                       breaking=req.breaking, finals=req.finals,
                       tz=req.tz if push_mod.clean_zone(req.tz) else None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "prefs": await asyncio.to_thread(_push_choices, account)}


def _refuse_private_push_endpoint(subscription) -> None:
    """A push subscription names an https address FAM later posts to, and the
    browser - or anybody with an account - chooses it (§620, second pass).
    One that is this machine, a private network or a metadata address is
    refused, by the rule a linked page is held to. A name that does not
    resolve at all is let through: nothing can be posted to it either, and
    a subscription must not fail because a lookup did."""
    from urllib.parse import urlsplit

    endpoint = str((subscription or {}).get("endpoint") or "") \
        if isinstance(subscription, dict) else ""
    host = urlsplit(endpoint).hostname or ""
    if not host:
        return
    try:
        attachments_mod._public_addresses(host, 443)
    except attachments_mod.AttachmentError as exc:
        if str(exc) == attachments_mod.NOT_PUBLIC:
            raise ValueError("That is not a notification address FAM can send to.") from exc


@app.post("/api/push/subscribe")
async def push_subscribe(req: PushSubscription, request: Request):
    _read_limit(request)
    account = _require_account(request)
    if not push_mod.status()["available"]:
        raise HTTPException(status_code=409, detail=push_mod.status()["reason"])
    try:
        await asyncio.to_thread(_refuse_private_push_endpoint, req.subscription)
        PUSH.subscribe(account, req.subscription)
        if push_mod.clean_zone(req.tz):  # unreadable never erases a kept zone
            PUSH.set_prefs(account, tz=req.tz)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@app.delete("/api/push/subscribe")
async def push_unsubscribe(request: Request, endpoint: str = Query("", max_length=2048)):
    _read_limit(request)
    return {"ok": True, "removed": PUSH.unsubscribe(_require_account(request), endpoint)}


# ---------------- Other listeners' public mixes (DailyFAM search) ----------------
#
# DailyFAM is also where somebody finds other people's daily playlists. A mix
# made public is findable by its name, by any topic in it, or by whose it is,
# and anybody can add a public mix to their own DailyFAM - which makes a copy
# that is theirs from then on (`MixStore.add_copy` says why a copy and not a
# link). Only what the owner chose to publish is ever returned, and like
# `/api/person` the response carries no listener id.


def _public_mix(mix: "mixes_mod.Mix", viewer: str, added: set,
                people: dict | None = None) -> dict:
    """A mix as somebody other than its owner sees it."""
    people = people if people is not None else {}
    if mix.user_id not in people:
        people[mix.user_id] = SOCIAL.person(mix.user_id)
    owner = people[mix.user_id] or {}
    body = mix.public_dict()
    # Quiet is the topic's, not the owner's: whoever plays the mix is told
    # (§716), or their client would write the daily episode on the tap.
    _mix_event_titles(body, _mix_watch(mix, body))
    who = mixes_mod.owner_label(owner.get("name") or "", owner.get("handle") or "")
    for item in body["items"]:
        # "Added by you" is the owner's own view of a typed topic.
        if item.get("custom"):
            item["subtitle"] = f"Typed in by {who}"
    body.pop("topics", None)
    body.update(
        # No avatar: it is an inline data URL, it would ride along once per
        # mix, and the owner's profile - one tap away - carries it anyway.
        owner={"name": owner.get("name") or "", "handle": owner.get("handle") or ""},
        mine=bool(viewer) and mix.user_id == viewer,
        added=mix.id in added,
    )
    return body


def _source_label(mix: "mixes_mod.Mix", people: dict) -> dict:
    """Whose mix a copy came from, for the owner's own list."""
    if not mix.source_user:
        return {}
    if mix.source_user not in people:
        people[mix.source_user] = SOCIAL.person(mix.source_user)
    owner = people[mix.source_user] or {}
    if not (owner.get("name") or owner.get("handle")):
        # Nothing to name them by - an owner who never set one, or whose
        # account has gone. "From another listener" would tell nobody anything.
        return {}
    return {"from": {"name": owner.get("name") or "", "handle": owner.get("handle") or ""}}


@app.get("/api/mixes/recommended")
async def recommended_topics(request: Request,
                             interests: str = Query("", max_length=200)) -> dict:
    """"Recommended topics" under a mix, in this listener's order (11.7
    packet: "based on the topics that the user listens to").

    Catalogue subject ids, best match first, from `topics.rank_catalogue`
    over the same taste profile every rail reads. A sort, never a filter -
    the whole catalogue comes back - and the client drops what the mix
    already follows. Open to a guest, who has no history and so gets the
    catalogue's own order (`personalised` false)."""
    _read_limit(request)
    user = _listener(request)
    events = EVENTS.for_user(user) if user and _remembers(request) else []
    profile = topics_mod.taste(events, interests=_interests_for(request, interests))
    return {"order": ["f:" + i.id for i in topics_mod.rank_catalogue(profile)],
            "personalised": bool(profile)}


def _join_url(token: str, request: Request) -> str:
    base = _public_base(request)
    return f"{base}/j/{token}" if base else f"/j/{token}"


@app.post("/api/mixes/{mix_id}/invite")
async def invite_to_mix(mix_id: str, request: Request) -> dict:
    """The owner's "Invite collaborators" (11.7 packet): the link that makes
    whoever opens it, signed in, a member of this joint mix. The same link
    every time until the owner turns it off. A private mix can be joint - an
    invite is not a listing - so nothing here makes it public."""
    _read_limit(request)
    user = _require_account(request)
    _require_can_post(user)
    try:
        token = MIXES.invite_token(user, mix_id)
    except mixes_mod.MixError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    mix = MIXES.get(user, mix_id)
    return {"url": _join_url(token, request), "name": mix.name if mix else "",
            "members": len(MIXES.members(mix_id))}


@app.delete("/api/mixes/{mix_id}/invite")
async def stop_joint_mix(mix_id: str, request: Request) -> dict:
    """The owner makes the mix theirs alone again: the invite stops working
    and every member is taken off. What they added stays."""
    _read_limit(request)
    user = _require_account(request)
    if not MIXES.stop_joint(user, mix_id):
        raise HTTPException(status_code=404, detail="That playlist no longer exists.")
    mix = MIXES.get(user, mix_id)
    return _mix_out(mix, user, {}, False) if mix else {"ok": True}


class JoinRequest(BaseModel):
    token: str = Field(..., min_length=1, max_length=64)


@app.post("/api/mixes/join")
async def join_mix(req: JoinRequest, request: Request) -> dict:
    """Open an invite: this listener becomes a member of a joint mix, which
    then sits in their myFAM beside their own. Needs an account, like any
    mix; opening it twice, or your own, changes nothing."""
    _read_limit(request)
    user = _require_account(request)
    # A suspended account adds nothing strangers read; and somebody blocked
    # either way cannot be put in a mix with the person who blocked them
    # (`moderation.is_apart`) - the same answer as a link turned off.
    _require_can_post(user)
    owner = MIXES.owner_of_token(req.token)
    mix_id = MIXES.mix_id_of_token(req.token)
    others = [m for m in MIXES.members(mix_id) if m != user] if mix_id else []
    if owner and owner != user and (MODERATION.is_apart(owner, user) or any(
            MODERATION.is_apart(m, user) for m in others)):
        raise HTTPException(status_code=404,
                            detail="That invite has been turned off, or the playlist no longer exists.")
    try:
        mix = MIXES.join(user, req.token)
    except mixes_mod.MixError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    # The owner opening their own invite is not a member of anything.
    return _mix_out(mix, user, {}, bool(MIXES.joint_ids([mix.id])))


@app.post("/api/mixes/{mix_id}/leave")
async def leave_mix(mix_id: str, request: Request) -> dict:
    """A member takes themselves off a joint mix."""
    _read_limit(request)
    if not MIXES.leave(_require_account(request), mix_id):
        raise HTTPException(status_code=404, detail="You are not in that playlist.")
    return {"ok": True}


@app.get("/j/{token}")
async def open_mix_invite(token: str):
    """Where an invite link lands: the app, which joins the mix once the
    reader is signed in (`openLinkedJoin`)."""
    return RedirectResponse(url=f"{APP_PATH}?join={quote(token[:64], safe='')}", status_code=302)


@app.get("/api/mixes/public")
async def public_mixes(request: Request, q: str = Query("", max_length=80)) -> dict:
    """Other listeners' public mixes, for the search bar at the top of DailyFAM.

    Empty `q` is every public mix, most recently changed first - what the bar
    shows the moment it is tapped. Otherwise each word must be found in the
    mix's name, a topic in it, or its owner's name or handle
    (`mixes.match_score`), so "gym", "AI updates" and "@sam" all work.

    Not account-gated: finding and hearing a mix needs no account, the same
    as every other listening surface. Adding one does.
    """
    _read_limit(request)
    viewer = _listener(request)
    added = MIXES.added_from(viewer) if viewer and _has_account(request) else set()
    people: dict = {}
    scored = []
    # With nothing typed only the newest are shown, so only a few more than
    # that are read (an empty mix is skipped); a search reads the lot.
    scan = mixes_mod.PUBLIC_SCAN if q.strip() else mixes_mod.MAX_PUBLIC_RESULTS * 3
    for position, mix in enumerate(_mixes_shown_to(
            MIXES.all_public(exclude_user=viewer, limit=scan), viewer)):
        if not mix.items:
            continue
        if q.strip():
            if mix.user_id not in people:
                people[mix.user_id] = SOCIAL.person(mix.user_id)
            owner = people[mix.user_id] or {}
            score = mixes_mod.match_score(mix, q, owner.get("name") or "",
                                          owner.get("handle") or "")
            if not score:
                continue
        else:
            score = 1
        scored.append((-score, position, mix))
    scored.sort(key=lambda row: (row[0], row[1]))
    return {
        "query": q.strip(),
        "mixes": [_public_mix(m, viewer, added, people)
                  for _, _, m in scored[:mixes_mod.MAX_PUBLIC_RESULTS]],
    }


@app.get("/api/mixes/public/{mix_id}")
async def public_mix(mix_id: str, request: Request) -> dict:
    """One public mix, for a search result opened or a shared link followed.
    A private mix answers exactly like one that does not exist."""
    _read_limit(request)
    viewer = _listener(request)
    mix = _public_mix_for(mix_id, viewer)
    if not mix:
        raise HTTPException(status_code=404,
                            detail="That playlist is private or no longer exists.")
    added = MIXES.added_from(viewer) if viewer and _has_account(request) else set()
    body = _public_mix(mix, viewer, added)
    _mix_episode_titles(body)
    # Somebody else's mix plays best first too (§616): its pictures, and
    # today's order for this viewer - their history and taste when they
    # have an account, the measurements alone when not.
    _mix_pictures(mix, body)
    account = viewer if viewer and _has_account(request) else ""
    _mix_today(account, mix, body, _mix_history(account) if account else [],
               None if account else {})
    return body


@app.post("/api/mixes/{mix_id}/add")
async def add_public_mix(mix_id: str, request: Request) -> dict:
    """The (+) on somebody else's mix: put it in this listener's DailyFAM."""
    _read_limit(request)
    user = _require_account(request)
    _require_feature(request, "mixes")
    source = _public_mix_for(mix_id, user)
    if not source:
        raise HTTPException(status_code=404,
                            detail="That playlist is private or no longer exists.")
    owner = SOCIAL.person(source.user_id) or {}
    try:
        mix = MIXES.add_copy(user, source, mixes_mod.owner_label(
            owner.get("name") or "", owner.get("handle") or ""))
    except mixes_mod.MixError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _record_mix_adds(mix)
    _write_mix_ahead(mix)
    _tell_owner_added(user, source)
    return dict(mix.as_dict(), **_source_label(mix, {}))


def _tell_owner_added(user: str, source) -> None:
    """"Maya added your playlist" (§741, the owner 12.2: "Use a badge in
    messages only"): one system line in their conversation, so it counts on
    the Messages badge - never a push and never a banner
    (`/api/notifications` leaves a one-to-one system line out). **Friend or
    not** (the owner, asked whether a stranger's add should say so: "It can
    be shared to non friends"): the line is FAM's notice, not a message, so
    the friends-only rule on *sending* is untouched - a reply to a stranger
    is still refused with "You can message people who follow you back."
    Not from somebody blocked either way or suspended, nor from private
    mode, who shows nobody what they do; once per person and playlist.
    Never raises: a notice is never worth the add."""
    try:
        owner = source.user_id
        if (not owner or owner == user or MODERATION.is_apart(user, owner)
                or MODERATION.is_suspended(user) or PREFS.get(user).private_mode):
            return
        text = f"added your playlist “{source.name}”"
        if MESSAGES.sent_once(user, owner, text):
            return
        MESSAGES.send(user, owner, kind="system", text=text)
    except Exception:  # noqa: BLE001
        log.exception("could not tell a playlist's owner it was added")


@app.delete("/api/mixes/{mix_id}/add")
async def remove_public_mix(mix_id: str, request: Request) -> dict:
    """The same (+) tapped again: take that mix back out of this listener's
    DailyFAM. `mix_id` is the original's, as on the add."""
    _read_limit(request)
    if not MIXES.remove_copy(_require_account(request), mix_id):
        raise HTTPException(status_code=404, detail="That playlist is not in your myFAM.")
    return {"ok": True}


def _mix_url(mix_id: str, request: Request, day=None) -> tuple[str, bool]:
    """A playlist's link, carrying the edition it was shared on (`?d=`,
    §741): what somebody without an account hears from it. An account opens
    it live whatever the day says."""
    base = _public_base(request)
    path = f"/m/{mix_id}" + (f"?d={day.isoformat()}" if day else "")
    return (base + path if base else path), bool(base)


@app.post("/api/mixes/{mix_id}/share")
async def share_mix(mix_id: str, request: Request) -> dict:
    """Share a whole mix: the link and the words, per destination.

    The same destinations and the same hand-off rules as sharing an episode
    (`sharing.render_mix`), and the same promise - FAM posts nothing and holds
    no token. **Only a public mix can be shared**, because the link opens it
    for whoever follows it; the interface asks before making a private one
    public rather than doing it quietly.
    """
    _read_limit(request)
    user = _require_account(request)
    mix = MIXES.get(user, mix_id)
    if not mix:
        raise HTTPException(status_code=404, detail="That playlist no longer exists.")
    if not mix.public:
        raise HTTPException(status_code=409,
                            detail="Only a public playlist can be shared. Make it public first.")
    url, public = _mix_url(mix.id, request, daily_edition.edition_day())
    titles = [i.title for i in mix.items]
    # What a message inside FAM carries: the link, which opens the app for
    # whoever receives it there.
    message = sharing.render_mix("sms", name=mix.name, topics=titles, url=url)["text"]
    # **Only an admin shares a playlist outside FAM** (§752, the owner 12.3:
    # "Admin accounts only should be able to share playlists through external
    # links, especially on the Instagram story"). Everybody else still sends
    # it to the people they follow, so the sheet keeps its people and loses
    # every destination: no tile, no card, nothing to copy. `external` says
    # which, so the sheet draws no control with nothing behind it.
    if not _allowed_admin(getattr(request.state, "listener", None)):
        return {"url": "", "public": public, "card": "", "targets": {},
                "external": False, "message": message}
    base = _public_base(request)
    card = f"/api/mixes/{quote(mix.id)}/card"
    return {
        "url": url,
        "public": public,
        "card": (base + card) if base else card,
        # The playlist's link card on a story (the owner 12.4), as an
        # episode's `story_image` / `story_sticker`; `card` stays for a
        # client installed before them.
        "story_image": _mix_image_url(mix.id, "story.jpg", request),
        "story_sticker": _mix_image_url(mix.id, "sticker.png", request),
        "targets": _with_handoffs(
            {t.key: sharing.render_mix(t.key, name=mix.name, topics=titles, url=url)
             for t in sharing.TARGETS}),
        "external": True,
        "message": message,
    }


def _mix_image_url(mix_id: str, name: str, request: Request) -> str:
    """A playlist's drawn picture as a link, today's edition's."""
    path = (f"/api/mixes/{quote(mix_id)}/{name}"
            f"?d={daily_edition.edition_day().isoformat()}")
    base = _public_base(request)
    return base + path if base else path


@app.get("/api/mixes/{mix_id}/card")
async def mix_card(mix_id: str, request: Request) -> Response:
    """The story image for a shared mix, as SVG - see `share_card`."""
    _read_limit(request)
    mix = _public_mix_for(mix_id, _listener(request))
    if not mix:
        raise HTTPException(status_code=404, detail="That playlist is private or no longer exists.")
    owner = SOCIAL.person(mix.user_id) or {}
    svg = sharing.story_card(mix.name, sharing.mix_topics_line([i.title for i in mix.items], 3),
                             0, owner.get("handle") or "", pill="Daily playlist")
    return Response(content=svg, media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=300"})


@app.get("/@{handle}")
async def open_profile_link(handle: str):
    """A profile's own link, `familiarize.net/@handle` (§669): for meeting
    somebody in person - texted, or read off a screen. Like a mix link it is
    the app, opened on that profile (`/?person=`); whether the handle is
    anybody, and whether the asker may see them, is `/api/person`'s to say,
    so this answers the same for every handle and tells a guest nothing."""
    try:
        clean = social_mod.clean_handle(handle)
    except social_mod.SocialError:
        clean = ""
    return RedirectResponse(url=f"{APP_PATH}?person={quote(clean, safe='')}" if clean else APP_PATH,
                            status_code=302)


@app.get("/api/me/qr", include_in_schema=False)
async def my_profile_qr(request: Request):
    """This listener's profile link, `APP_HOME_URL/@handle`, as a QR code
    (§670): for meeting somebody in person, scanned by any phone's camera.
    An SVG of dark modules on nothing, so the card it sits on is its light
    background; error correction M, which survives a cracked or dim screen.
    Only your own: there is no handle parameter."""
    _read_limit(request)
    user = _require_account(request)
    handle = SOCIAL.person(user).get("handle") or ""
    if not handle:
        raise HTTPException(status_code=404, detail="Choose a handle first, in Edit profile.")
    return _profile_qr(handle)


@app.get("/api/person/qr", include_in_schema=False)
async def person_profile_qr(request: Request,
                            handle: str = Query(..., max_length=social_mod.MAX_HANDLE + 1)):
    """Somebody else's profile link as a QR code (§672), from their profile
    page: to pass a friend on in person. Only for somebody this listener may
    open (`_reachable`: not blocked either way, not suspended, not on the
    waitlist unless already in their graph) - otherwise the same 404 as a
    handle nobody has, so it tells nobody who exists."""
    _read_limit(request)
    user = _require_account(request)
    target = _person_by_handle(handle)
    if not target or target == user or not _reachable(user, target):
        raise HTTPException(status_code=404, detail="No listener by that handle.")
    return _profile_qr(SOCIAL.person(target).get("handle") or "")


def _profile_qr(handle: str) -> Response:
    """`APP_HOME_URL/@handle` as an SVG QR code (§670)."""
    import io
    import segno
    out = io.BytesIO()
    segno.make(f"{settings.app_home_url}/@{handle}", error="m", micro=False).save(
        out, kind="svg", scale=8, border=2, dark="#1a1714", light=None,
        xmldecl=False, svgns=True, title=f"FAM @{handle}")
    return Response(content=out.getvalue(), media_type="image/svg+xml",
                    headers={"Cache-Control": "private, max-age=300"})


#: How far back a playlist link's day may name (§741): as long as an
#: episode is kept, past which nothing of that day could play anyway.
def _mix_link_days() -> int:
    return max(1, int((settings.cache_life_seconds or 7 * 86400) // 86400))


def _mix_link_day(raw: str):
    """The edition a playlist link names (`?d=YYYY-MM-DD`, stamped when it
    was shared), or today's edition when it names none, a day in the future,
    or one older than an episode is kept (§741)."""
    from datetime import date as _date

    today = daily_edition.edition_day()
    try:
        day = _date.fromisoformat(str(raw or "").strip()[:10])
    except ValueError:
        return today
    if day > today or (today - day).days > _mix_link_days():
        return today
    return day


def _mix_prompts(mix, day):
    """Each item of `mix` with what playing it sent on `day` (§741): today's
    edition asks `daily_edition.prompt_for`, an older day rebuilds the dated
    words. An item that will not date is left out, never the page."""
    today = daily_edition.edition_day()
    for item in mix.items:
        try:
            yield item, (daily_edition.prompt_for(item) if day == today
                         else mixes_mod.prompt_for(item, day))
        except Exception:  # noqa: BLE001 - one item never fails the page
            log.exception("playlist link: could not date an item")


def _mix_edition(mix, day) -> list[dict]:
    """A playlist's episodes on `day` (§741): each item's topic, what playing
    it sent that day, the episode's title once it was written, and whether
    its audio is kept. Today's edition asks `daily_edition.prompt_for`, so a
    watched event plays under its own words as in the app; an older day
    rebuilds the dated words, which is what the edition wrote that day
    unless an event replaced them. A read of the cache, never a write."""
    minutes = daily_edition.minutes()
    out = []
    for item, prompt in _mix_prompts(mix, day):
        title = _today_title(prompt, minutes)
        out.append({"topic": item.title, "query": prompt, "title": title,
                    # Written is what the page plays (§768); `kept` says
                    # its audio is there already, so nothing is voiced.
                    "written": bool(title),
                    "kept": bool(title) and _audio_is_kept(prompt, minutes)})
    return out


def _own_picture_url(query: str, title: str, minutes: int) -> str:
    """An episode's **own** picture as a url (`/api/thumb/...`), or "": the
    player's pick without its borrowing, as every share draws (§621)."""
    try:
        found = _player_picture(query, title, minutes)
    except Exception:  # noqa: BLE001 - a row without a picture
        log.exception("playlist page: could not pick an episode's picture")
        return ""
    if not found or found.get("fallback"):
        return ""
    return str(found.get("url") or "")


def _mix_link_view(mix, day) -> dict:
    """What a playlist link shows of `mix` on `day`: never an id. Each
    written episode carries its own picture (§752's page draws one per row);
    the playlist's picture is the owner's stored cover, else the first
    episode's own picture, else "" and the page draws the name."""
    owner = SOCIAL.person(mix.user_id) or {}
    minutes = daily_edition.minutes()
    episodes = _mix_edition(mix, day)
    for ep in episodes:
        ep["picture"] = (_own_picture_url(ep["query"], ep["title"], minutes)
                         if ep.get("title") else "")
    cover = getattr(mix, "cover", "") or ""
    if not image_store.is_url(cover):
        cover = next((ep["picture"] for ep in episodes if ep.get("picture")), "")
    return {"id": mix.id, "name": mix.name, "day": day.isoformat(),
            "day_label": f"{day:%b} {day.day}",
            "minutes": minutes,
            "owner": {"name": owner.get("name") or "", "handle": owner.get("handle") or ""},
            "cover": cover,
            "episodes": episodes}


def _app_open_to(request: Request) -> bool:
    """Whether this visitor gets the app itself: an account the app is open
    to (let in, or any account once the waitlist is off), or an admin."""
    listener = getattr(request.state, "listener", None)
    if listener is None or not listener.is_authenticated:
        return False
    if not settings.waitlist or listener.status == waitlist_mod.ACTIVE:
        return True
    return _allowed_admin(listener)


def _mix_link_picture(mix, day) -> Optional[bytes]:
    """A playlist link's picture (§741): the owner's cover, else up to four
    of that day's episodes' **own** pictures as a grid (`link_preview.mosaic`;
    never a borrowed one, §621), else None - the title cover is drawn."""
    import link_preview

    cover = getattr(mix, "cover", "") or ""
    if cover:
        try:
            if image_store.is_url(cover):
                got = image_store.read(image_store.name_from_url(cover) or "")
                if got:
                    return got[0]
            elif "," in cover:
                import base64

                return base64.b64decode(cover.split(",", 1)[1])
        except Exception:  # noqa: BLE001 - the episodes' pictures instead
            log.warning("playlist link: the cover would not read")
    minutes = daily_edition.minutes()
    pictures = []
    for ep in _mix_edition(mix, day):
        if not ep.get("title"):
            continue
        _row, picture = _preview_picture({"query": ep["query"], "title": ep["title"],
                                          "minutes": minutes})
        if picture:
            pictures.append(picture)
        if len(pictures) == 4:
            break
    return link_preview.mosaic(pictures)


async def _mix_drawing(mix_id: str, kind: str, d: str, host: str = "") -> bytes:
    """A playlist link's preview, "preview" (square) or "wide" (Facebook),
    or its link card for a story - "sticker" (the card, PNG) and "story"
    (the card on 9:16, JPEG) - kept briefly in `_PREVIEWS` like an
    episode's. 404 for a mix that is private or gone."""
    import link_preview

    mix = _public_mix_for(mix_id)
    if not mix:
        raise HTTPException(status_code=404, detail="That playlist is private or no longer exists.")
    day = _mix_link_day(d)
    key = ("mix", mix.id, mix.name, day.isoformat(), kind, host)
    now = time.time()
    kept = _PREVIEWS.get(key)
    if kept and now - kept[0] < PREVIEW_SECONDS:
        _PREVIEWS.move_to_end(key)
        return kept[1]
    picture = await asyncio.to_thread(_mix_link_picture, mix, day)
    minutes = daily_edition.minutes()
    if kind in ("sticker", "story"):
        draw = link_preview.card if kind == "sticker" else link_preview.story
        data = await asyncio.to_thread(draw, picture, mix.name, minutes, host,
                                       link_preview.PLAYLIST_LABEL)
    else:
        draw = link_preview.wide if kind == "wide" else link_preview.draw
        data = await asyncio.to_thread(draw, picture, mix.name, minutes,
                                       link_preview.PLAYLIST_LABEL)
    if data is None:
        raise HTTPException(status_code=404, detail="No preview.")
    _PREVIEWS[key] = (now, data)
    _PREVIEWS.move_to_end(key)
    while len(_PREVIEWS) > PREVIEW_MEMORY:
        _PREVIEWS.popitem(last=False)
    return data


@app.get("/api/mixes/{mix_id}/preview.jpg")
async def mix_preview(mix_id: str, request: Request, d: str = Query("", max_length=10)) -> Response:
    """The square picture a pasted playlist link previews with (§741).
    Public, like the link: Messages and the rest have no account."""
    _read_limit(request)
    data = await _mix_drawing(mix_id, "preview", d)
    return Response(content=data, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=300"})


@app.get("/api/mixes/{mix_id}/wide.jpg")
async def mix_wide(mix_id: str, request: Request, d: str = Query("", max_length=10)) -> Response:
    """The wide card for Facebook's crawler (§621, §741). Public."""
    _read_limit(request)
    data = await _mix_drawing(mix_id, "wide", d)
    return Response(content=data, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=300"})


@app.get("/api/mixes/{mix_id}/sticker.png")
async def mix_sticker(mix_id: str, request: Request, d: str = Query("", max_length=10)) -> Response:
    """A playlist's link card alone, clear outside its corners: what
    Instagram's story editor places as a sticker. Public, like the link."""
    _read_limit(request)
    data = await _mix_drawing(mix_id, "sticker", d, _share_host(request))
    return Response(content=data, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=300"})


@app.get("/api/mixes/{mix_id}/story.jpg")
async def mix_story(mix_id: str, request: Request, d: str = Query("", max_length=10)) -> Response:
    """A playlist's link card centred on a 9:16 story (the owner 12.4):
    the picture a pasted playlist link shows, never the words-only card."""
    _read_limit(request)
    data = await _mix_drawing(mix_id, "story", d, _share_host(request))
    return Response(content=data, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=300"})


#: Read once, as `listen.html` is.
_PLAYLIST_TEMPLATE: str | None = None


def _playlist_template() -> str:
    global _PLAYLIST_TEMPLATE
    if _PLAYLIST_TEMPLATE is None:
        _PLAYLIST_TEMPLATE = (PROJECT_ROOT / "static" / "playlist.html").read_text(
            encoding="utf-8")
    return _PLAYLIST_TEMPLATE


@app.get("/m/{mix_id}")
async def open_shared_mix(mix_id: str, request: Request, d: str = Query("", max_length=10)):
    """Where a shared playlist link lands (§741).

    **Somebody the app is open to gets the app**, opened on the playlist,
    live: today's edition, with the (+) that adds it. **Anyone else gets a
    page** - a guest, somebody on the waitlist, and every link previewer,
    which has no account: the head names the playlist and its picture, and
    the body is the edition the link was shared on (`?d=`), every written
    episode of which plays there (§768; one kept episode until then). A private or deleted playlist is a page saying so, never the
    front door of an app the person did not ask for."""
    mix_id = mix_id[:64]
    if _app_open_to(request):
        return RedirectResponse(url=f"{APP_PATH}?mix={quote(mix_id, safe='')}",
                                status_code=302)
    mix = _public_mix_for(mix_id)
    day = _mix_link_day(d)
    view = await asyncio.to_thread(_mix_link_view, mix, day) if mix else {}
    wide = sharing.wants_wide(request.headers.get("user-agent", ""))
    image = ""
    if mix:
        path = (f"/api/mixes/{quote(mix.id)}/{'wide' if wide else 'preview'}.jpg"
                f"?d={day.isoformat()}")
        base = _public_base(request)
        image = base + path if base else path
    listener = getattr(request.state, "listener", None)
    payload = sharing.playlist_payload(
        view, url=_mix_url(mix_id, request, day)[0], image_url=image, wide=wide,
        join=_waitlist_page_for(listener if listener is not None
                                and listener.is_authenticated else None))
    return HTMLResponse(
        content=sharing.render_playlist(_playlist_template(), payload),
        status_code=200 if mix else 404,
        # Private: whether this is the page or the app depends on who asks.
        headers={"Cache-Control": "private, max-age=60",
                 "Vary": "Cookie, User-Agent"},
    )


class PreferenceRequest(BaseModel):
    """Every field optional: the intro saves one page at a time, and a
    settings row writes one flag from a screen that knows nothing about the
    rest."""

    # No `user` field, for the same reason MixRequest has none.
    interests: Optional[list[str]] = None
    language: Optional[str] = Field(None, max_length=8)
    #: Which of their interests they have chosen *not* to show on their
    #: profile. The hidden set rather than the shared one - see
    #: `preferences.Preferences.hidden_interests` for why that direction.
    hidden_interests: Optional[list[str]] = None
    #: The named subjects chosen from the catalogue, plus anything typed there
    #: that was not on it. Capped at the model boundary as well as in
    #: `preferences.clean_topics`, because an oversized body should be refused
    #: before a database round trip rather than after one.
    topics: Optional[list[str]] = Field(None, max_length=prefs_mod.MAX_TOPICS)
    #: Which interests to draw on their profile, at most four. An empty list
    #: is a real answer and means "choose for me" - see
    #: `preferences.clean_profile_interests` - so this is `None` when the
    #: caller is not writing it and `[]` when they are clearing it.
    profile_interests: Optional[list[str]] = Field(
        None, max_length=prefs_mod.PROFILE_INTERESTS_MAX)
    #: Where they say they are. Three fields rather than one string, because
    #: the ranker reads city and region and deliberately ignores country -
    #: see `preferences.Location.words` - and because a single "Cincinnati,
    #: Ohio, United States" would have to be split back apart on a comma by
    #: whoever needed the parts.
    #:
    #: Free text and validated against nothing, which is deliberate: there is
    #: no list of the world's towns that is both complete and short enough to
    #: ship, and a field that refuses somebody's home town is worse than one
    #: that accepts a typo. Length is capped here as well as in
    #: `preferences.clean_place`, so an oversized body is refused before a
    #: database round trip rather than after one.
    city: Optional[str] = Field(None, max_length=prefs_mod.MAX_PLACE)
    region: Optional[str] = Field(None, max_length=prefs_mod.MAX_PLACE)
    country: Optional[str] = Field(None, max_length=prefs_mod.MAX_PLACE)
    #: Written by nothing in the interface any more. The weekly recap popup is
    #: gone, replaced by myFAM's "What you missed last week" rail, and the
    #: column stays for the same reason `language` does: dropping it is a
    #: migration with no benefit, and it is what a scheduled digest would read
    #: on the day one exists.
    weekly_recap: Optional[bool] = None
    intro_done: Optional[bool] = None
    #: §190: whether the player may name them as an episode's searcher.
    searches_public: Optional[bool] = None
    #: §285: private search left on, for every search and Go Deeper.
    private_search: Optional[bool] = None
    #: §594: the first run's tour finished or skipped.
    tour_done: Optional[bool] = None
    #: §638: private mode - their listening shown to nobody.
    private_mode: Optional[bool] = None


def _interests_for(request: Request, given: str = "") -> tuple[str, ...]:
    """Chosen facets for ranking: stored ones for an account, the query string
    for anyone else.

    Taking these off the request for an anonymous listener is not what "a
    listener id is never accepted from the client" forbids. An id is an
    identity and grants access to somebody's data; this is a ranking hint,
    validated against a fixed eight-word vocabulary, used for one response and
    never written down. An anonymous listener's intro answers live in their own
    browser and nowhere else, so this is the only route by which the ranker can
    honour them at all - and honouring them is the entire reason the intro asks.
    """
    listener = getattr(request.state, "listener", None)
    if listener is not None and listener.is_authenticated:
        # Both kinds of choice, since §202: the facets and the named subjects
        # from the interests page. `taste` holds every one of them constant.
        prefs = PREFS.get(listener.user_id)
        return tuple(prefs.interests) + tuple(prefs.topics)
    try:
        return prefs_mod.clean_interests(given.split(","))
    except prefs_mod.PreferenceError:
        # A malformed hint costs one less-personal feed. It must never be what
        # stops the page loading.
        return ()


def _place_for(request: Request) -> "prefs_mod.Location":
    """Where this listener says they are, for ranking.

    Account only, and unlike `_interests_for` there is **no query-string
    fallback**. The two look like the same kind of hint and are not: an
    interest is one of eight words from a closed vocabulary, used for one
    response and thrown away, where a location is free text that would let a
    caller ask "rank this feed as though I were in Cincinnati" - which is a
    request nobody's interface makes and a thing worth not accepting. An
    anonymous listener simply gets the feed they got before this existed.
    """
    listener = getattr(request.state, "listener", None)
    if listener is not None and listener.is_authenticated:
        return PREFS.get(listener.user_id).location
    return prefs_mod.Location()


def _country_for(request: Request, place: "prefs_mod.Location") -> str:
    """The country Trending ranks for (§134) - the one listener input it takes.

    The country somebody stored, when they have. Otherwise the region of the
    browser's own language setting - `en-US`, `en-GB` - which every browser
    sends and which is the only honest hint there is about a guest. It is not
    the location `_place_for` refuses to take from a caller: it moves a story
    up the world row by the share of its coverage that comes from there and
    touches nothing else, so the worst a wrong one can do is reorder four
    stories that were all trending anyway.
    """
    if place.country:
        return place.country
    return _region_of(request.headers.get("accept-language", ""))


def _region_of(header: str) -> str:
    """The region in the first language tag of an Accept-Language header.

    BCP 47: language, then an optional four-letter script, then a region of
    two letters or three digits, then variants and extensions. Only a
    two-letter region names a country (`es-419` is Latin America, which is
    not one), so that is the only thing taken: `zh-Hant-TW` is "TW",
    `en-US-u-ca-gregory` is "US", `en_US` is "US", and `en` or `*` is "".
    """
    first = (header or "").split(",", 1)[0].split(";", 1)[0].strip()
    parts = first.replace("_", "-").split("-")[1:]
    for part in parts:
        if len(part) == 1:          # an extension singleton: the region is past
            break
        if len(part) == 2 and part.isalpha():
            return part.upper()
    return ""


def _has_account(request: Request) -> bool:
    """Whether credentials are attached to this listener.

    The one thing the browse rankers need from `accounts`, reduced to a bool
    at the request boundary so `topics.py` stays a pure query over the event
    log - the same arrangement `circle` and `place` already have.

    It is `is_authenticated` rather than "signed in": a listener with an
    account is one whichever route they took and whether or not the cookie
    came back on this request, which is exactly the question
    `topics.browse_inventory` is asking. Guests and brand-new sessions are
    False, and False is what puts the evergreen bank on their page.
    """
    listener = getattr(request.state, "listener", None)
    return bool(listener is not None and listener.is_authenticated)


# ---------------- Consent: a listener's words and the AI (5.1.2(i)) --------
# `consent.py` says why. The answer is asked once by the client, kept here,
# and held to on the generation path.

def _client_asks_consent(request: Request) -> bool:
    """Whether this client knows to ask (`consent.py`): the web page this
    server serves, and every iOS build. A kept older web release cannot ask,
    and is not broken by a question it never learned (`old-clients`); a tool
    or a test with no client header is not an app at all."""
    parsed = client_versions.parse(request.headers.get(client_versions.HEADER))
    if not parsed:
        return False
    platform, version = parsed[0], parsed[1]
    return platform == "ios" or (platform, version) == client_versions.LIVE


def _sends_listener_words(where: str, context: str, attach: str,
                          topic_id: str = "", own: bool = False) -> bool:
    """Whether a generation carries something of this listener to the
    writer: a search they typed or spoke, an attachment, or the "what changed
    where you live" tile, whose question names the place they set
    (`startup.LOCAL_ID`, §223). Every other myFAM, DailyFAM or Trending tile
    is FAM's own question.

    A follow-up (`context`) is not counted on its own (§226): the one the
    post-episode grid starts is FAM's own `<<NEXT>>` prediction, and refusing
    it put the consent question over a myFAM listener's next episode. A
    *typed* Go Deeper question is the listener's words: the client says so
    with `own=1`, and both clients ask before sending one (`confirmGoDeeper`,
    `ConsentModel.ensure`)."""
    return (where == "search" or bool(attach) or own
            or topic_id == startup.LOCAL_ID)


CONSENT_REQUIRED = ("FAM needs your OK before it sends what you ask to "
                    "Anthropic to write the episode.")

TERMS_REQUIRED = ("Tick the box to agree to the Terms and the Privacy Policy "
                  "before creating an account.")


def _client_draws_terms(request: Request) -> bool:
    """Whether this client draws the sign-up checkbox (§228): the app's page,
    the waitlist page and every iOS build. A kept older release never had
    one and is not refused for it (`old-clients`); a tool with no client
    header is not a person agreeing to anything."""
    parsed = client_versions.parse(request.headers.get(client_versions.HEADER))
    if not parsed:
        return False
    platform, version = parsed[0], parsed[1]
    return platform == "ios" or (platform == "web" and version in ("live", "waitlist"))


def _require_terms(request: Request, accepted: bool) -> None:
    """Before an account is created: the box was ticked, where there is one."""
    if not accepted and _client_draws_terms(request):
        raise HTTPException(status_code=400, detail=TERMS_REQUIRED)


def _record_terms(request: Request, user_id: str) -> None:
    """Keep the acceptance - which version, when, from which client - as the
    record that this person agreed. Never fails a sign-up."""
    try:
        CONSENT.record(user_id, True, scope=consent_mod.TERMS,
                       version=consent_mod.TERMS_VERSION,
                       client=request.headers.get(client_versions.HEADER, ""))
    except Exception:  # noqa: BLE001 - logged; the account still exists
        log.exception("could not record a terms acceptance")


def _require_ai_consent(request: Request, user: str) -> None:
    """403 with `X-FAM-Consent: ai` when a client that asks has no yes on
    record. The client shows the notice and sends the request again."""
    if not _client_asks_consent(request) or CONSENT.given(user):
        return
    raise HTTPException(status_code=403, detail=CONSENT_REQUIRED,
                        headers={"X-FAM-Consent": consent_mod.AI})


@app.get("/api/consent")
async def consent_read(request: Request) -> dict:
    """What this listener was asked and what they said, with the words every
    client shows, so the app and the web say the same thing."""
    _read_limit(request)
    user = _listener(request)
    return {"ai": consent_mod.describe(CONSENT.get(user)),
            "terms": consent_mod.describe_terms(CONSENT.get(user, consent_mod.TERMS)),
            # Being counted in the totals (§411); on by default once asked.
            "demographics": consent_mod.describe_demographics(
                CONSENT.get(user, consent_mod.DEMOGRAPHICS))}


class ConsentRequest(BaseModel):
    scope: str = Field(consent_mod.AI, max_length=16)
    allow: bool
    #: The notice version the listener was shown. A yes to an older wording
    #: is kept as what it was and does not count as a yes to this one.
    #: Left out, it is the current version of `scope` (as before §228).
    version: Optional[int] = Field(None, ge=1, le=1000)


@app.post("/api/consent")
async def consent_write(req: ConsentRequest, request: Request) -> dict:
    """Record a yes or a no. Withdrawing is the same call with `allow: false`."""
    user = _require_listener(request)
    if req.scope == consent_mod.DEMOGRAPHICS:
        # Being counted is an account's (§411): a guest is never counted.
        user = _require_account(request)
    if req.scope == consent_mod.TERMS and not req.allow:
        # Agreeing to the terms is what an account is; leaving is deleting it.
        raise HTTPException(status_code=400, detail=(
            "To stop agreeing to the Terms, delete your account in Settings."))
    try:
        CONSENT.record(
            user, req.allow, scope=req.scope,
            version=min(req.version or consent_mod.current_version(req.scope),
                        consent_mod.current_version(req.scope)),
            client=request.headers.get(client_versions.HEADER, ""))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ai": consent_mod.describe(CONSENT.get(user)),
            "terms": consent_mod.describe_terms(CONSENT.get(user, consent_mod.TERMS)),
            # Being counted in the totals (§411); on by default once asked.
            "demographics": consent_mod.describe_demographics(
                CONSENT.get(user, consent_mod.DEMOGRAPHICS))}


@app.get("/api/preferences")
@off_the_loop
def read_preferences(request: Request):
    """What is on offer, and what this listener chose.

    The *choices* are public - the intro is shown before anyone has an account,
    and a picker that cannot list its own options is no picker. What was chosen
    comes back only for an account, and `saved` says which of the two the
    caller is looking at, so the interface can tell the listener the truth
    about whether their answers are being kept.
    """
    _read_limit(request)
    listener = getattr(request.state, "listener", None)
    authed = bool(listener is not None and listener.is_authenticated)
    stored = (PREFS.get(listener.user_id) if authed
              else prefs_mod.Preferences(_listener(request)))
    # The six the picker shows, most played across FAM first. `interests_all`
    # is still every facet, because the picker narrowing is a screen decision
    # and the eight remain the whole pickable vocabulary - anything that
    # *reads* a stored interest (Settings, the catalogue) needs every label.
    picker, picker_source = topics_mod.popular_facets(EVENTS)
    # And the six the *Settings* wheel shows, which is a different question
    # asked by a different person. The first run asks somebody with no history
    # what they like, so the honest answer is what everybody plays. Settings is
    # opened by somebody who has been using the app, where their own listening
    # is the better answer - and it keeps changing as they listen, which is
    # what makes that wheel worth opening twice.
    mine, mine_source = topics_mod.my_facets(
        EVENTS, _listener(request), stored.interests)
    body = {
        # `short` is what fits inside the first run's circles; `label` is what
        # everything that *reads* an interest back shows. A shortening, never a
        # second name - see `topics.TAG_SHORT`.
        "interests_available": [{"id": tag,
                                 "label": topics_mod.TAG_LABELS[tag],
                                 "short": topics_mod.TAG_SHORT[tag]}
                                for tag in picker],
        "interests_all": [{"id": tag, "label": label}
                          for tag, label in topics_mod.TAG_LABELS.items()],
        # "played" or "default". A deployment with an empty log is showing a
        # declared order rather than a measurement, and the two look identical
        # on screen - so it says which, here and on /api/health, rather than
        # letting anybody read a default as a popularity ranking.
        "interests_source": picker_source,
        "interests_yours": [{"id": tag,
                             "label": topics_mod.TAG_LABELS[tag],
                             "short": topics_mod.TAG_SHORT[tag]}
                            for tag in mine],
        # "listened", "chosen" or "default" - which of the three sources
        # actually decided the wheel. A listener with two plays still gets six
        # discs, because a wheel is six or it is a broken wheel, and this is
        # what stops the filler being read as a measurement.
        "interests_yours_source": mine_source,
        # The long list behind "View more". Named subjects rather than tags -
        # see `topics.INTEREST_CATALOGUE` for why that distinction is what
        # lets it be seventy-odd entries without widening the vocabulary the
        # ranker reasons in by a single word.
        "catalogue": [i.as_dict() for i in topics_mod.INTEREST_CATALOGUE],
        # The vocabulary a DailyFAM mix ranks catalogue subjects in: which
        # facet each subtag lives under, and what each facet is called. The
        # picker filters and orders subjects by the listener's interests and
        # a mix's recommendations by what it already follows, and both need
        # "ai" to count as Technology (§137).
        "tag_parent": dict(topics_mod.TAG_PARENT),
        "tag_labels": dict(topics_mod.TAG_LABELS),
        "languages": [dict(lang) for lang in prefs_mod.LANGUAGES],
        # False until per-language generation exists. Printed under the picker
        # rather than left implicit: a setting that silently changes nothing is
        # the failure mode this project has paid for most often.
        "language_active": prefs_mod.LANGUAGE_ACTIVE,
        # What they chose from the catalogue, resolved for display: a stored
        # entry is either a catalogue id or a word somebody typed, and a screen
        # needs the label either way. Resolved here rather than in the client
        # so the iOS app does not have to carry a copy of the catalogue to
        # render a pill - the same reason `interests_all` is served.
        "topics_chosen": [
            {"id": topic,
             "label": (topics_mod.CATALOGUE_BY_ID[topic].label
                       if topic in topics_mod.CATALOGUE_BY_ID else topic),
             "icon": (topics_mod.CATALOGUE_BY_ID[topic].icon
                      if topic in topics_mod.CATALOGUE_BY_ID else "news"),
             # True for something they typed rather than picked off the list.
             # Shown identically; carried because "this is not one of ours" is
             # worth being able to see when reading the data back.
             "typed": topic not in topics_mod.CATALOGUE_BY_ID}
            for topic in stored.topics
        ],
        "account": authed,
        "saved": authed,
        "account_required": ACCOUNT_REQUIRED,
    }
    body.update(stored.as_dict())
    return body


@app.post("/api/preferences")
async def write_preferences(req: PreferenceRequest, request: Request):
    """Store the intro's answers. Account only - see ACCOUNT_REQUIRED."""
    _read_limit(request)
    user = _require_account(request)
    try:
        prefs = PREFS.save(user, interests=req.interests, language=req.language,
                           hidden_interests=req.hidden_interests,
                           topics=req.topics,
                           profile_interests=req.profile_interests,
                           city=req.city, region=req.region,
                           country=req.country,
                           weekly_recap=req.weekly_recap, intro_done=req.intro_done,
                           searches_public=req.searches_public,
                           private_search=req.private_search,
                           tour_done=req.tour_done,
                           private_mode=req.private_mode)
    except prefs_mod.PreferenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # Saved topics are also *picks*, and the log is what the ranker reads.
    #
    # Both, rather than one: the stored list is what a screen draws - what to
    # show, what to remove, what the Settings wheel is a reflection of - and
    # the event is what `taste` scores. The list is a statement, the log is
    # behaviour, and `topics.py` is deliberately a pure query over behaviour.
    # Recording only the list would leave the ranker exactly as ignorant as it
    # was before anybody chose anything.
    if req.topics is not None:
        for topic in prefs.topics:
            EVENTS.record(topics_mod.Event(
                user, "pick", topic, "",
                topics_mod.tags_for_id(topic, topic)))
    return prefs.as_dict()


class FollowPreviewRequest(BaseModel):
    """What is ticked on the follow screen, not yet saved."""
    interests: list[str] = Field(default_factory=list, max_length=20)
    topics: list[str] = Field(default_factory=list, max_length=200)


class FollowRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=prefs_mod.MAX_TOPIC)
    # The ticker a stock search found it under (§731): kept as the
    # watcher's listing so its price is on the rail at once, never looked
    # up again. Only a symbol shaped like one.
    symbol: str = Field("", max_length=12, pattern=r"^[A-Za-z0-9.\-]*$")


def _interest_logo(label: str) -> str:
    """The picture an interest pill wears on a profile (§830, the owner
    12.9.26: logos "in someone's category selection on their yourFAM
    page"): a league's mark (`team_logos.LEAGUE_MARKS`), else a team's
    approved logo when exactly one team has that name, else "". Never
    raises, never waits."""
    try:
        import team_logos

        _key, mark = team_logos.label_logo(label)
        if mark:
            return mark
        import episode_logos

        if not episode_logos.enabled():
            return ""
        names, _nodes = episode_logos._index()  # noqa: SLF001
        if len(names.get(episode_logos._key(label)) or ()) != 1:  # noqa: SLF001
            return ""
        return episode_logos.for_team(label)
    except Exception:  # noqa: BLE001 - a pill without a logo is the old pill
        log.exception("could not find an interest's logo")
        return ""


@app.get("/api/follow/tree")
async def follow_tree(request: Request) -> dict:
    """What the follow screen offers (§696): the general topics, the larger
    subjects under each, and what is under those. The shared vocabulary -
    nothing of the listener in it, no model, no network. A team with an
    approved logo carries its address (`logo`, §822): the picker draws the
    logo with the name under it."""
    _read_limit(request)
    import episode_logos
    import team_logos

    # A league wears its own mark (§830, `team_logos.LEAGUE_MARKS`), drawn
    # in a circle as ESPN's Browse page draws them; a team its approved logo.
    return team_logos.dress_follow_tree(
        episode_logos.dress_follow_tree(topics_mod.follow_tree()))


#: Followed by at least this many accounts before a topic is "popular on
#: FAM" (§735): below it, the picker shows nothing under that heading.
POPULAR_TOPIC_FOLLOWERS = 3
#: How long one count of the popular topics answers for.
POPULAR_MEMO_SECONDS = 600
_POPULAR_MEMO: dict = {"at": 0.0, "topics": []}


@app.get("/api/follow/popular")
async def follow_popular(request: Request) -> dict:
    """The first run's "Popular on FAM" (§735): the topics most followed
    here, each by at least `POPULAR_TOPIC_FOLLOWERS` accounts - a count of
    choices, never anybody's name. Empty on a young deployment, and the
    picker then says nothing is popular rather than calling a list so."""
    _read_limit(request)
    # Every signed-out open asks this, and it reads every account's topics:
    # answered from a memo for `POPULAR_MEMO_SECONDS`.
    now = time.time()
    if now - _POPULAR_MEMO["at"] > POPULAR_MEMO_SECONDS:
        # Counted by what FAM calls each one (a catalogue id is its label),
        # and only what FAM offers: never a typed topic (`_known_subject`).
        rows = await asyncio.to_thread(PREFS.topic_counts, POPULAR_TOPIC_FOLLOWERS, 8,
                                       _known_subject)
        _POPULAR_MEMO.update(at=now, topics=[label for label, _n in rows])
    return {"topics": list(_POPULAR_MEMO["topics"])}


@app.post("/api/follow/preview")
async def follow_preview(req: FollowPreviewRequest, request: Request) -> dict:
    """The Made for you tiles these choices would lead with, before they
    are saved (§696): `topics.follow_preview`, what the rail leads with -
    the watcher's events and live stories naming a chosen subject (§720:
    the composed "What's New This Week" tiles are off the rail). Read from
    memory; nothing is written, logged or generated."""
    _read_limit(request)
    try:
        chosen = (prefs_mod.clean_interests(req.interests)
                  + prefs_mod.clean_topics(req.topics))
    except prefs_mod.PreferenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    tiles = [t.as_dict() for t in topics_mod.follow_preview(chosen)]
    return {"topics": tiles[:topics_mod.VIEW_MORE_PAGE]}


@app.get("/api/follow/suggest")
async def follow_suggest(
    request: Request,
    q: str = Query("", max_length=300, description="What was just searched"),
    subject: str = Query("", max_length=80,
                         description="The episode's subject, from /api/next"),
) -> dict:
    """The one subject worth offering to follow after a search, or none
    (§696). Never one already followed; nothing for a guest, whose choices
    are not kept. No model call."""
    _read_limit(request)
    listener = getattr(request.state, "listener", None)
    if listener is None or not listener.is_authenticated or not q.strip():
        return {"topic": ""}
    prefs = PREFS.get(listener.user_id)
    label = topics_mod.follow_suggestion(
        q, tuple(prefs.interests) + tuple(prefs.topics),
        subject=content_filter.scrub(subject))
    if label and content_filter.scrub(label) != label:
        label = ""
    return {"topic": label}


@app.post("/api/follow")
async def follow_topic(req: FollowRequest, request: Request) -> dict:
    """Follow one more topic, from anywhere in the app (§696): added to the
    listener's chosen topics, which never fade (`rule:interests-constant`),
    and logged as a pick as a save from the follow screen is."""
    _read_limit(request)
    user = _require_account(request)
    current = PREFS.get(user)
    try:
        prefs = PREFS.save(user, topics=list(current.topics) + [req.topic])
    except prefs_mod.PreferenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    added = [t for t in prefs.topics if t not in current.topics]
    for topic in added:
        EVENTS.record(topics_mod.Event(
            user, "pick", topic, "", topics_mod.tags_for_id(topic, topic)))
    if req.symbol:
        try:
            import watch

            if watch.enabled() and not watch.symbol_for(req.topic):
                watch.store().save_listing(watch.key_of(req.topic), req.topic,
                                           req.symbol.upper(), req.topic, 1, time.time())
        except Exception:  # noqa: BLE001 - the follow stands; the watcher finds it
            log.exception("could not keep %s's listing", req.symbol)
    return {"topics": list(prefs.topics), "following": bool(added) or
            req.topic.strip().lower() in {t.lower() for t in prefs.topics}}


#: How long one count of every listener's followed teams stands (§726).
TEAM_FOLLOWERS_SECONDS = 600.0
_TEAM_FOLLOWERS: dict = {"at": 0.0, "counts": {}}


def _team_followers(now: Optional[float] = None) -> dict:
    """`{team name: listeners following it}` for the seeded major-league
    teams (§726): what puts one popular game ahead of another on Explore's
    Sports rail. Counted from everybody's chosen topics, at most once every
    `TEAM_FOLLOWERS_SECONDS`; names and numbers only, never who."""
    import category_seed

    now = time.time() if now is None else now
    if now - _TEAM_FOLLOWERS["at"] < TEAM_FOLLOWERS_SECONDS:
        return _TEAM_FOLLOWERS["counts"]
    counts: dict = {}
    try:
        teams = set(category_seed.all_teams())
        for _user, interests, typed in PREFS.all_followed():
            for subject in topics_mod.chosen_subjects(tuple(interests) + tuple(typed)):
                if subject.name in teams:
                    counts[subject.name] = counts.get(subject.name, 0) + 1
    except Exception:  # noqa: BLE001 - unranked is better than no rail
        log.exception("could not count followed teams")
        return _TEAM_FOLLOWERS["counts"]
    _TEAM_FOLLOWERS.update(at=now, counts=counts)
    return counts


@app.get("/api/explore/live")
async def explore_live(
    request: Request,
    interests: str = Query("", max_length=200),
    leagues: str = Query("", max_length=200),
) -> dict:
    """The top of Explore (§726): a Sports rail above a Markets rail, each
    the listener's followed teams or stocks first, then what is popular
    (`topics.score_rails`). Read from memory - the held pool and the
    markets sweep's quotes - so the page never waits on an outside
    service, and nothing here asks one (`rule:sweep-on-demand`).

    `leagues` is Explore's sport filter (§839): comma-separated league keys
    (`topics.SPORT_FILTER_LEAGUES`); given, the Sports rail is every game
    in them today and nothing else. Empty is All, the default."""
    _read_limit(request)
    picked = tuple(k.strip().lower() for k in leagues.split(",") if k.strip())
    rails = await asyncio.to_thread(
        topics_mod.score_rails, _interests_for(request, interests),
        None, _team_followers(), None, None, picked)
    return dict(rails, signed_in=_has_account(request))


@app.get("/api/live/now")
async def live_now(
    request: Request,
    ids: str = Query("", max_length=4000),
    interests: str = Query("", max_length=200),
) -> dict:
    """Scores, game lines and prices for a page already on screen (§747):
    `topics.live_now`. The web asks every `LIVE_POLL_MS` while DailyFAM is
    in front, the app as often; read from memory, so nothing here asks an
    outside service (`rule:sweep-on-demand`)."""
    _read_limit(request)
    wanted = [i.strip() for i in ids.split(",") if i.strip()]
    return await asyncio.to_thread(
        topics_mod.live_now, _interests_for(request, interests), wanted)


#: The most rows a team or stock search answers with (§731).
LIVE_SEARCH_ROWS = 12


def _team_league(node: str, name: str = "") -> str:
    """The league a seeded team plays in. A team `LEFT_TO_GROW` keeps out of
    the tree has no node, so its full name is looked up in
    `category_seed.LEFT_LEAGUE` (§747: those 31 teams had no league, so the
    league chips on the team search would have lost them)."""
    import category_seed

    for label, roster in (("NFL", category_seed.NFL_TEAMS), ("NBA", category_seed.NBA_TEAMS),
                          ("MLB", category_seed.MLB_TEAMS), ("NHL", category_seed.NHL_TEAMS)):
        if node and node in roster:
            return label
    for league, names in category_seed.LEFT_LEAGUE.items():
        if name and name in names:
            return league.upper()
    return ""


#: The team search's top row (§769, the owner: "The top should say NCAAF,
#: NCAAM(Mens basketball), NCAAW(Womens basketball), etc."): the chip, the
#: sweep's league behind it, and the topic a listener follows it by
#: (`topics.LEAGUE_FOLLOWS`). In the order drawn; a league with no team in
#: the answer is left out.
TEAM_SEARCH_LEAGUES = (
    ("NFL", "nfl", "NFL"), ("NBA", "nba", "NBA"), ("MLB", "mlb", "MLB"),
    ("NHL", "nhl", "NHL"),
    ("NCAAF", "ncaaf", "College football"),
    ("NCAAM", "ncaab", "Men's college basketball"),
    ("NCAAW", "ncaaw", "Women's college basketball"),
    ("WNBA", "wnba", "WNBA"),
    ("Premier League", "epl", "Premier League"),
    ("La Liga", "laliga", "La Liga"),
    ("Bundesliga", "bundesliga", "Bundesliga"),
    ("Champions League", "ucl", "Champions League"),
)
_COLLEGE_CHIPS = ("NCAAF", "NCAAM", "NCAAW")


def _ranked_teams(key: str, followed: set) -> list:
    """A college league's Top 25 for the team search (§769): the week's AP
    poll as the sweep read it, in order, each with its game on the sweep's
    card when it has one. [] when no poll is held - the chip is then not
    drawn (`rule:no-dead-controls`). Memory only."""
    import balldontlie_scores as bs
    import followable_teams
    import live_facts

    ranked = bs.top25(key)
    if not ranked:
        return []
    now = time.time()
    league = bs.LEAGUES.get(key)
    catalogue = (bs.TEAMS.get(key) or (0.0, {}))[1]
    games: dict = {}
    order = {live_facts.IN_PROGRESS: 0, live_facts.SCHEDULED: 1, live_facts.FINAL: 2}
    for _day, (_at, rows) in sorted((bs.CARDS.get(key) or {}).items()):
        for row in rows or ():
            try:
                status, line = bs.live_line(league, row, catalogue)
                home_t, away_t = bs.sides(row, catalogue)
                home, away = bs.team_said(home_t), bs.team_said(away_t)
                card = bs.score_card(line, f"{home} vs {away}") if line else {}
            except Exception:  # noqa: BLE001 - one odd row costs one line
                continue
            if not card or status not in order:
                continue
            # The same windows a followed team's card keeps (§739): a final
            # from last night, a start later today - a card's "HH:MM" is
            # read as today's, so a game further off would say the wrong day.
            start = bs.start_of(row)
            at = start.timestamp() if start else None
            if status == live_facts.FINAL and (
                    at is None or at < now - topics_mod.FOLLOWED_FINAL_HOURS * 3600):
                continue
            if status == live_facts.SCHEDULED and (
                    at is None or at > now + topics_mod.LATER_HOURS * 3600):
                continue
            for side in (home, away):
                kept = games.get(topics_mod._name_key(side))  # noqa: SLF001
                # The game under way, else the next, else the last.
                if kept is None or order[status] < kept[0]:
                    games[topics_mod._name_key(side)] = (order[status], card)  # noqa: SLF001
    out = []
    for rank, name in ranked:
        folded = topics_mod._name_key(name)  # noqa: SLF001
        game = games.get(folded)
        out.append({"rank": rank, "name": name,
                    "following": folded in followed
                    or followable_teams.key_of(name) in followed,
                    "card": game[1] if game else None})
    return out


@app.get("/api/teams/search")
async def teams_search(
    request: Request,
    q: str = Query("", max_length=60),
    interests: str = Query("", max_length=200),
) -> dict:
    """The search beside Explore's Sports rail (§731, the 12.01 packet:
    "a button even with the word sports where a person can search any team
    they want and favorite them"). Every seeded major-league team
    (`category_seed.all_teams`) whose words begin with what was typed, the
    ones they already follow lit. The tree's own list: no network, no
    model. A team outside the seed is not offered, because following it
    would put nothing on the rail (`rule:no-dead-controls`). Since §746 the
    soccer clubs, the WNBA and every college the scoreboard names are
    offered too (`followable_teams.known`, memory only): following one now
    puts its games on the rail.

    §769 (the owner: "not every team is displayed..fix it so it has every
    team"): with nothing typed the answer is **every** team - it was the
    first 200 by name, so the NBA ended at Brooklyn. Each row says which
    chips it is under (`groups`: a school is NCAAF, NCAAM and NCAAW) and its
    major conference; `leagues` is the top row, each with the topic that
    follows the whole league, its conferences and its Top 25. `league` is
    kept as it was for the clients already installed."""
    import category_seed

    _read_limit(request)
    words = topics_mod._name_key(q).split()  # noqa: SLF001
    mine = _interests_for(request, interests)
    followed = {topics_mod._name_key(n)  # noqa: SLF001
                for n in topics_mod.followed_teams(mine)}
    rows = []
    import power_conferences

    def typed(said: list) -> bool:
        return not words or all(any(w.startswith(t) for w in said) for t in words)

    for name, node in category_seed.all_teams().items():
        said = name.split()
        label = " ".join(w if w[:1].isdigit() else w.capitalize() for w in said)
        league = _team_league(node, name)
        rows.append({"name": label, "league": league,
                     "following": name in followed, "shown": typed(said),
                     "groups": [league] if league else [], "conference": ""})
    # The SEC, Big Ten, Big 12 and ACC (12.1.26 packet): a college team
    # starred here is the listener's own, its games on the rail.
    for name, conference in power_conferences.teams():
        rows.append({"name": power_conferences.display(name), "league": conference,
                     "following": topics_mod._name_key(name) in followed,  # noqa: SLF001
                     "shown": typed(name.split()),
                     "groups": list(_COLLEGE_CHIPS), "conference": conference})
    # Every other team the scoreboard names (§746): the soccer clubs, the
    # WNBA, every college - the seed and the provider's catalogue in memory.
    import followable_teams

    chip_of = {key: chip for chip, key, _follow in TEAM_SEARCH_LEAGUES}
    shown = {topics_mod._name_key(r["name"]) for r in rows}  # noqa: SLF001
    folded = {followable_teams.key_of(n) for n in followed}
    for key, (name, league) in followable_teams.known().items():
        if key in shown or power_conferences.conference_of(name):
            continue
        shown.add(key)
        label = followable_teams.LEAGUES.get(league, "")
        groups = [chip for chip, lg, _f in TEAM_SEARCH_LEAGUES
                  if lg in followable_teams.leagues_of(key)]
        rows.append({"name": name, "league": label, "following": key in folded,
                     "shown": typed(key.split()),
                     "groups": groups or [chip_of.get(league, label)],
                     "conference": ""})
    # The top row, from every team - not only the ones typed for.
    own_leagues = set(topics_mod.followed_leagues(mine))
    leagues = []
    for chip, key, follow in TEAM_SEARCH_LEAGUES:
        if not any(chip in r["groups"] for r in rows):
            continue
        college = chip in _COLLEGE_CHIPS
        leagues.append({
            "key": chip, "label": chip, "follow": follow,
            "following": key in own_leagues,
            "conferences": list(power_conferences.CONFERENCES) if college else [],
            "top25": _ranked_teams(key, followed | folded) if college else []})
    rows = [r for r in rows if r.pop("shown")]
    rows.sort(key=lambda r: (not r["following"] if not words else 0, r["name"]))
    return {"teams": rows[:LIVE_SEARCH_ROWS] if words else rows,
            "leagues": leagues,
            "signed_in": _has_account(request)}


#: Stock searches kept in memory: `{query: (at, rows)}` for a day, and the
#: prices a search read for a minute - Tiingo is asked only when a listener
#: types, never on a clock (`rule:sweep-on-demand`: others on demand).
MARKET_SEARCHES: dict = {}
MARKET_SEARCH_SECONDS = 86400.0
MARKET_PRICE_SECONDS = 60.0
#: The most Tiingo requests stock searches may make in a UTC day, whatever
#: the plan; past it the search says so.
MARKET_SEARCH_DAILY = 2000
_MARKET_SEARCH_SPENT: dict = {"day": "", "n": 0}


def _market_search_spend(n: int) -> bool:
    day = time.strftime("%Y-%m-%d", time.gmtime())
    if _MARKET_SEARCH_SPENT["day"] != day:
        _MARKET_SEARCH_SPENT.update(day=day, n=0)
    if _MARKET_SEARCH_SPENT["n"] + n > MARKET_SEARCH_DAILY:
        return False
    _MARKET_SEARCH_SPENT["n"] += n
    return True


def _company_label(symbol: str, name: str) -> str:
    """What a stock is followed as: the watchlist's own name when it has
    one ("Nvidia"), else Tiingo's without its legal ending."""
    import story_sources

    kept = story_sources.WATCHLIST.get(symbol)
    if kept:
        return kept
    words = [w for w in str(name or symbol).replace(",", " ").split()]
    while len(words) > 1 and words[-1].lower().strip(".") in (
            "inc", "corp", "corporation", "co", "company", "ltd", "plc", "sa",
            "nv", "ag", "holdings", "group", "class", "a", "b", "c"):
        words.pop()
    text = " ".join(words) or symbol
    return text if any(ch.islower() for ch in text) else text.title()


@app.get("/api/markets/search")
async def markets_search(
    request: Request,
    q: str = Query("", max_length=40),
    interests: str = Query("", max_length=200),
) -> dict:
    """The search beside Explore's Markets rail (§731, the 12.01 packet: "a
    search button ... where someone can search for any stock price").
    Tiingo's own search for the listing (never a guessed ticker, §88), then
    the top rows' prices in one IEX request; a symbol the sweep priced
    recently is read from memory instead. Each row says whether it can be
    followed (a company, not a fund) and whether it is. Asked only when a
    listener types; kept a day per query, prices a minute."""
    import live_sources
    import story_sources
    import tiingo

    _read_limit(request)
    query = " ".join(q.split())[:40]
    if not query:
        return {"stocks": [], "signed_in": _has_account(request)}
    if not settings.tiingo_api_key or (live_sources.configured().get("markets") or "") != "tiingo":
        raise HTTPException(status_code=503, detail="Stock prices aren\u2019t available right now.")
    now = time.time()
    key = query.lower()
    kept = MARKET_SEARCHES.get(key)
    if kept and now - kept[0] < MARKET_SEARCH_SECONDS:
        rows = kept[1]
    else:
        if not _market_search_spend(1):
            raise HTTPException(status_code=429, detail="Stock search has reached today\u2019s limit. Try again tomorrow.")
        try:
            found = await tiingo.TiingoSource()._search(query)  # noqa: SLF001
        except Exception as exc:  # noqa: BLE001 - said to the listener
            log.info("markets search failed for %r: %s", query, exc)
            raise HTTPException(status_code=502, detail="Could not reach stock prices. Try again.") from exc
        rows = []
        seen = set()
        for r in found:
            if not isinstance(r, dict) or not r.get("ticker"):
                continue
            if r.get("isActive", True) is False or str(r.get("countryCode") or "US").upper() != "US":
                continue
            kind = str(r.get("assetType") or "")
            if kind not in ("Stock", "ETF"):
                continue
            symbol = str(r["ticker"]).upper()
            if symbol in seen:
                continue
            seen.add(symbol)
            rows.append({"symbol": symbol, "name": str(r.get("name") or symbol),
                         "company": kind == "Stock"})
            if len(rows) >= 6:
                break
        MARKET_SEARCHES[key] = (now, rows)
        if len(MARKET_SEARCHES) > 2000:
            for old in sorted(MARKET_SEARCHES, key=lambda k: MARKET_SEARCHES[k][0])[:500]:
                MARKET_SEARCHES.pop(old, None)
    # Prices: the sweep's when it stands, else one request for the rest.
    def stands(symbol: str) -> bool:
        held = live_sources.swept_quote(symbol)
        return bool(held) and (now - float(held.get("at") or 0) < MARKET_PRICE_SECONDS
                               or live_sources.usable_sweep(held, now))

    want = [r["symbol"] for r in rows if not stands(r["symbol"])]
    if want and _market_search_spend(1):
        try:
            fresh = await tiingo.iex(want)
            latest = max((q_.get("t") or 0 for q_ in fresh.values()), default=0) or None
            is_open = tiingo.session(last_sale=latest)
            for symbol, data in fresh.items():
                live_sources.remember_quote(symbol, data, is_open, now)
        except Exception as exc:  # noqa: BLE001 - the rows stand without prices
            log.info("markets search prices failed: %s", exc)
    chosen = {s.name for s in topics_mod.chosen_subjects(_interests_for(request, interests))}
    out = []
    for r in rows:
        label = _company_label(r["symbol"], r["name"])
        held = live_sources.swept_quote(r["symbol"]) or {}
        data = held.get("data") or {}
        price, change = data.get("c"), data.get("dp")
        fresh = bool(held) and now - float(held.get("at") or 0) < 3 * 3600
        out.append({
            "symbol": r["symbol"], "name": label,
            "price": round(float(price), 2) if fresh and price else None,
            "change": round(float(change), 2) if fresh and change is not None else None,
            "open": bool(held.get("is_open")),
            "as_of": round(float(held.get("at") or 0.0), 1) if fresh else 0,
            "follow": [label] if r["company"] and not label.lower().startswith("the ") else [],
            "following": [label] if topics_mod._name_key(label) in chosen else [],  # noqa: SLF001
        })
    return {"stocks": out, "signed_in": _has_account(request)}


@app.post("/api/follow/remove")
async def unfollow_topic(req: FollowRequest, request: Request) -> dict:
    """Stop following one topic (§731, the 12.01 packet: a card's star
    "is then unselected if pressed again"). Every chosen topic that names
    the same thing goes - "Nvidia" and "nvidia" are one - and nothing
    else; a team followed only as part of a wider choice ("Boston sports")
    is still followed, and `following` says so."""
    _read_limit(request)
    user = _require_account(request)
    current = PREFS.get(user)
    gone = topics_mod._name_key(req.topic)  # noqa: SLF001
    # The subject the star names, as the follow was read (§739): "Los
    # Angeles Lakers" pressed off takes a "Lakers" saved by its short name
    # with it. A topic that names more than this one subject stays.
    meant = {s.name for s in topics_mod.chosen_subjects((req.topic,))} or {gone}

    def same(topic: str) -> bool:
        if topics_mod._name_key(topic) == gone:  # noqa: SLF001
            return True
        names = {s.name for s in topics_mod.chosen_subjects((topic,))}
        return bool(names) and names <= meant

    kept = [t for t in current.topics if not same(t)]
    try:
        prefs = PREFS.save(user, topics=kept)
    except prefs_mod.PreferenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    still = any(s.name in meant for s in topics_mod.chosen_subjects(
        tuple(prefs.interests) + tuple(prefs.topics)))
    return {"topics": list(prefs.topics), "following": still}


@app.get("/api/nextup")
async def next_up(
    request: Request,
    topic_id: str = Query("", max_length=64),
    q: str = Query("", max_length=300, description="What the finished episode asked"),
    interests: str = Query("", max_length=200),
):
    """The four tiles the post-episode popup offers.

    Costs no model call - it ranks the same inventory myFAM does, seeded with
    what just finished. See topics.rank_next_up for why this is the feed's
    ranker rather than a second one, and `topics.browse_inventory` for why
    "the same inventory" is a per-listener answer rather than a fixed bank.
    """
    _read_limit(request)
    user = _listener(request)
    picks = topics_mod.rank_next_up(
        EVENTS, user, after_id=topic_id, after_text=q,
        interests=_interests_for(request, interests),
        has_account=_has_account(request),
    )
    # Recorded on the same terms as a shelf: one tile, one listener, one
    # ranking version. Without it the popup would be the one surface whose
    # picks nobody could account for afterwards.
    if user and _remembers(request):
        EVENTS.record_impressions(user, [("next_up", t.id) for t in picks])
    # A written live story or startup question is offered under its
    # episode's own title and category here too (§189), as on myFAM.
    tiles = [t.as_dict() for t in picks]
    written = _written_probe(BROWSE_MINUTES)
    for tile in tiles:
        tile["cached"] = written(tile.get("query", ""))
    _name_written_tiles(tiles, BROWSE_MINUTES)
    return {"topics": tiles, "algo": EVENTS.algo_stamp()}


#: What a guest is told when they tap an episode that has not been made yet.
#: Making it would cost a script and a GPU, and a guest's sample page is
#: promised to cost nothing (at the owner's direction).
GUEST_GATE_MESSAGE = ("Create a free account to hear this one. Episodes are "
                      "made fresh for listeners with an account.")


def _mark_guest_tiles(tiles: list[dict], minutes: int) -> None:
    """Say on each guest tile whether its script is written, and whether it
    would play for a guest at all.

    `playable` is the cheap half of `_guest_play_gated`: written script and
    kept audio, read from SQLite. Never a model call, never the voice."""
    written = _written_probe(minutes)
    written.prime([tile.get("query", "") for tile in tiles])
    for tile in tiles:
        tile["cached"] = written(tile.get("query", ""))
        tile["playable"] = bool(tile["cached"]
                                and _audio_is_kept(tile.get("query", ""), minutes))


import startup


def _name_written_tiles(tiles: list[dict], minutes: int) -> None:
    """A written tile is called what its episode turned out to be about.

    **Startup tiles** (the 27/09 packet): a question asked before anything
    is retrieved - "this week's biggest storylines in sports" - names no
    subject, so once a tap has written it the card takes the model's
    `<<TITLE:>>` and `<<SUMMARY:>>`.

    **And live stories** (§189, at the owner's direction): a Trending or
    pool tile is titled by the composer from headlines alone, before anything
    was researched, and the episode the writer then made can be about
    something more specific or different. The first listener may hear it
    under the composer's guess; once it is cached, every listener after them
    sees the writer's title and summary, and the tile's picture, facet word
    and tags come from the writer's `<<CATEGORY:>>` rather than from the
    composer's. Never a bank tile: its title is its own (§104).

    Only what the cache says is *current* (`cached`), so a stale episode's
    title never sits on a tile whose next tap writes a new one. A few local
    reads per written tile, never a model call.
    """
    # Every "Start here" card at every length in one read (§745): it was a
    # read a card a length - six for each card nothing had written yet.
    probes = _startup_probes(tiles)
    for tile in tiles:
        _name_written_tile(tile, minutes, probes)
    # Every card, written or not, within its budget (§747).
    _short_cards(tiles)


def _name_written_tile(tile: dict, minutes: int,
                       probes: Optional[dict] = None) -> None:
    """One tile of `_name_written_tiles`."""
    tid = str(tile.get("id", ""))
    renamed = (tid.startswith(startup.ID_PREFIX)
               or (bool(tile.get("source"))
                   and tid not in topics_mod.BANK_BY_ID))
    if not renamed:
        return
    at = minutes
    if not tile.get("cached"):
        # **Never the bare question's words** (12.1.26 packet, the owner,
        # over "This Week's Biggest Storylines in Sports" on an episode
        # about the 49ers: "The titles and headlines should never be
        # this vague"). A "Start here" question is written ahead at the
        # browse length (`trending_bank.write_startup`), so a page asked
        # at another length found nothing current and drew the question's
        # stand-in. What that episode turned out to be about names the
        # card whatever length the page asks for; a tap still plays at
        # the page's.
        at = _startup_written_at(tile, probes) if tid.startswith(startup.ID_PREFIX) else 0
        if not at:
            return
    try:
        key = _episode_key(_validated_plan(tile.get("query", ""), at))
        title = SCRIPT_CACHE.title(key) if key and SCRIPT_CACHE else ""
        summary = (getattr(SCRIPT_CACHE, "summary", lambda _k: "")(key)
                   if title else "")
        # Through the one reader (review, §376): Nando's node when he
        # filed it, else the writer's words placed exactly as before - so
        # the tile, the player and the category page draw one picture.
        category = _episode_category(key) if key and SCRIPT_CACHE else ""
    except Exception:  # noqa: BLE001 - a card's name is never worth a 500
        log.exception("could not name a written tile")
        return
    if title:
        tile["title"] = title
        if summary:
            tile["angle"] = summary
    if category:
        _categorise_written_tile(tile, category)


def _short_cards(tiles: list[dict]) -> None:
    """A card's title and one line within their budgets (§747, the owner:
    "All of these thumbnails on dailyFAM are WAYYYY too wordy"):
    `startup.short_title` and `startup.short_hook`. The player still shows
    the episode's whole title; only the card is cut, and only at a clause or
    a word: `card_title` and `card_angle`, with `title` and `angle` kept
    whole."""
    # Beside the whole ones, never over them (review): a tap hands the tile's
    # `title` to the player as a title nothing replaces (`titleOverridden`),
    # and the queue, Saved for Later and history keep it.
    for tile in tiles:
        if tile.get("title"):
            tile["card_title"] = startup.short_title(tile["title"])
        if tile.get("angle"):
            tile["card_angle"] = startup.short_hook(tile["angle"])


#: The lengths a "Start here" question is looked for at, in this order:
#: the browse length it is written ahead at, then any a tap wrote.
STARTUP_LENGTHS = (BROWSE_MINUTES, 1, 2, 3, 4, 5)


def _startup_probes(tiles) -> dict:
    """length -> a `_FeedProbe` already holding every unwritten "Start here"
    card's row at that length, all read in one `rows_many` (§745). Probes
    that could not be primed together are returned empty, and each then
    asks for itself, as before."""
    probes = {at: _FeedProbe(at) for at in STARTUP_LENGTHS}
    queries = [t.get("query", "") for t in tiles
               if str(t.get("id", "")).startswith(startup.ID_PREFIX)
               and not t.get("cached") and t.get("query")]
    if not queries or not all(p.batch for p in probes.values()):
        return probes
    wanted: dict = {}
    for at in STARTUP_LENGTHS:
        for query in queries:
            try:
                key = _browse_key(query, at)
            except Exception:  # noqa: BLE001 - asked again, alone, and raised there
                continue
            if key:
                wanted.setdefault(at, []).append(key)
    try:
        found = SCRIPT_CACHE.rows_many([k for keys in wanted.values() for k in keys])
    except Exception:  # noqa: BLE001 - each probe asks for itself
        log.exception("could not ask the cache about the startup tiles")
        return probes
    for at, keys in wanted.items():
        for key in keys:
            probes[at].rows[key] = found.get(key)
    return probes


def _startup_written_at(tile: dict, probes: Optional[dict] = None) -> int:
    """The length a "Start here" question has a current script at: the
    browse length it is written ahead at first, then any other a tap wrote.
    0 when none - a few local reads, never a model call. `probes`: from
    `_startup_probes`, so the page's cards share one read."""
    query = tile.get("query", "")
    probes = probes or {}
    for at in STARTUP_LENGTHS:
        try:
            if (probes.get(at) or _FeedProbe(at)).written(query):
                return at
        except Exception:  # noqa: BLE001 - a card's name is never worth a 500
            log.exception("could not ask the cache about a startup tile")
            return 0
    return 0


def _categorise_written_tile(tile: dict, words: str) -> None:
    """Redraw a written tile's picture, facet word and tags from the writer's
    category (§189). Unresolvable words change nothing - the tile keeps the
    composer's category rather than losing one."""
    import stories as stories_mod
    import thumbnails

    node = stories_mod.resolve_category(words, near=True)
    if not node:
        return
    text = " ".join(str(tile.get(k, "")) for k in ("title", "angle", "query"))
    tags = stories_mod.refine_tags(tile.get("tags") or (), node, text)
    tile["tags"] = list(tags)
    found = thumbnails.pick_for_tile(tile.get("query", ""), tags, category=node)
    tile["thumb"] = found["url"] if found else ""
    tile["thumb_borrowed"] = bool(found and found.get("fallback"))
    tile["thumb_facet"] = (found["facet"] if found
                           else stories_mod.facet_for(node))
    import episode_logos

    tile["logos"] = episode_logos.for_response(episode_logos.for_episode(
        f"{tile.get('query', '')} {tile.get('title', '')}", node))


def _episode_category(key: str) -> str:
    """The category-tree node the cached episode under `key` says it is
    about (§189), or "" when there is none or the tree cannot place it.

    **The one reader of a written episode's category** (§209): the tile, the
    player's picture, the ranking and the logged tags all come through here,
    so one episode is filed under one node everywhere. The words are stored
    as the writer put them and resolved against the tree as it is now, so a
    tree that has grown since still places an older episode. Nando's stored
    node outranks the words when he filed the episode (§371). Local reads;
    never a model call."""
    if not key or SCRIPT_CACHE is None:
        return ""
    # Nando's node first (§371): one id, placed at the request and confirmed
    # after the writer, read as stored - while the tree still holds it. A
    # node merged away since, or an episode Nando never filed, falls back to
    # the writer's words below, as before. Both in one read (§376), so the
    # store is asked once, as it was before the node existed.
    node = ""
    try:
        pair = getattr(SCRIPT_CACHE, "category_pair", None)
        if callable(pair):
            words, node = pair(key)
        else:
            # A store without the one read (a test double, an older one).
            node = getattr(SCRIPT_CACHE, "category_node", lambda _k: "")(key)
            words = getattr(SCRIPT_CACHE, "category", lambda _k: "")(key)
    except Exception:  # noqa: BLE001 - a category is never worth a failure
        return ""
    return _category_of(words, node)


def _category_of(words: str, node: str) -> str:
    """`_episode_category` from the pair already read: Nando's node while the
    tree holds it, else the writer's words resolved against the tree. A
    shelf that read the pair with its rows (`cache.recent`, §740) asks this
    instead of reading each row again. Never a read or a model call."""
    if node:
        import topics

        if node in topics.FACETS or topics.category_tree().get(node) is not None:
            return node
    if not words:
        return ""
    import stories as stories_mod

    # The nearest node by meaning when no phrase matches (§235).
    return stories_mod.resolve_category(words, near=True)


def _heard_key(query: str, minutes: int, episode: str = "",
               context: str = "") -> str:
    """The cache key of the episode a request is about, or "".

    The heard episode's id (`X-FAM-Episode`, §173) when the client sent one:
    it names exactly what played, whatever its length, context or voice.
    Else the question at `minutes` (§209 - this used to assume the browse
    length, so a search at any other length never found its own category).
    Never raises."""
    if SCRIPT_CACHE is None:
        return ""
    try:
        if episode and parse_episode_id(episode) is not None:
            key = SCRIPT_CACHE.resolve_episode(episode)
            if key:
                return key
        if not query or not minutes:
            return ""
        return _episode_key(_validated_plan(query, minutes, context)) or ""
    except Exception:  # noqa: BLE001 - a lookup, never a failure
        return ""


def _written_category(query: str, minutes: int, episode: str = "") -> str:
    """The category-tree node the cached episode for `query` (or the heard
    `episode`) says it is about (§189), or "" when it is not written, has
    none, or cannot be placed. One local read; never a model call."""
    return _episode_category(_heard_key(query, minutes, episode))


#: (question, minutes) -> (its written category or "", its cache key), for
#: the rows of one shelf being pictured (`_picture_episodes`, §740), each
#: read with its category; unset everywhere else.
_KNOWN_CATEGORIES: contextvars.ContextVar = contextvars.ContextVar(
    "fam_known_categories", default=None)


def _playing_category(query: str, minutes: int, episode: str = "",
                      context: str = "") -> str:
    """The node the episode on the player is about, as early as anything
    knows it (10.10 #2): the written episode's own category (§209) once it
    is cached, else the one on its live track - the writer's when the script
    has finished, the brief's from before the first word
    (`Brief.category`). "" when neither can be placed. Local reads only."""
    if not minutes and not episode and not context:
        # No length and no id (§751): a mix's, a profile's or a catalogue's
        # picture asked by the question alone. It used to find no key and
        # fall to the words, so the same episode wore one picture there and
        # another on its tile and player. Now the written episode at any
        # length, the browse length first.
        return _written_category_any(query)
    if not episode and not context:
        # A shelf that already filed this row says so (§740): no key to
        # derive, no read. Only a placed node; anything else asks as before.
        known = _KNOWN_CATEGORIES.get()
        hit = known.get((query, as_minutes(minutes))) if known else None
        if hit is not None:
            node, key = hit
            if node:
                return node
            # The row said it has none: only an episode in flight could.
            words = live_captions.read_category(key)
            if not words:
                return ""
            import stories as stories_mod

            return stories_mod.resolve_category(words, near=True)
    key = _heard_key(query, minutes, episode, context)
    if not key:
        return ""
    node = _episode_category(key)
    if node:
        return node
    words = live_captions.read_category(key)
    if not words:
        return ""
    import stories as stories_mod

    return stories_mod.resolve_category(words, near=True)


#: How long one live story's written category is remembered (§209). The
#: ranker asks for every story in the pool on every browse page, and an
#: episode that has just been written can wait this long to be re-filed.
WRITTEN_CATEGORY_SECONDS = 60.0
#: The memo's ceiling: the pool and the edition hold about fifty stories.
MAX_WRITTEN_CATEGORY_MEMO = 2000
_WRITTEN_CATEGORY_MEMO: dict[str, tuple[str, float]] = {}


_ANY_LENGTH_MEMO: dict[str, tuple[str, float]] = {}


def _written_keys_any(query: str) -> list:
    """The keys `query` is written under, in `STARTUP_LENGTHS` order: one
    read for the six lengths (§782), where each used to be asked alone - a
    playlist of fourteen topics was eighty-four statements, one after the
    other, to choose its pictures. The keys are `_browse_key`'s, remembered
    and never logged. A cache with no batch read (a test's) is asked the
    old way, every length."""
    keys = []
    for at in STARTUP_LENGTHS:
        try:
            key = _browse_key(query, at)
        except Exception:  # noqa: BLE001 - a lookup, never a failure
            key = None
        if key:
            keys.append(key)
    many = getattr(SCRIPT_CACHE, "rows_many", None)
    if not keys or not callable(many):
        return keys
    try:
        rows = many(keys)
    except Exception:  # noqa: BLE001 - each is asked alone, as before
        return keys
    now = time.time()
    return [k for k in keys if k in rows and rows[k].holds(now, current=False)]


def _written_category_any(query: str) -> str:
    """The category of the episode written for `query` at whatever length
    it was written - the browse length first, then 1 to 5 minutes - or "".
    Local reads, memoised for `WRITTEN_CATEGORY_SECONDS` (§751)."""
    if not query:
        return ""
    now = time.monotonic()
    hit = _ANY_LENGTH_MEMO.get(query)
    if hit is not None and now - hit[1] < WRITTEN_CATEGORY_SECONDS:
        return hit[0]
    node = ""
    for key in _written_keys_any(query):
        node = _episode_category(key)
        if node:
            break
    if len(_ANY_LENGTH_MEMO) >= MAX_WRITTEN_CATEGORY_MEMO:
        _ANY_LENGTH_MEMO.clear()
    _ANY_LENGTH_MEMO[query] = (node, now)
    return node


def _written_category_probe(query: str) -> str:
    """`topics.set_written_category`'s source: the node a live story's
    written episode (at the browse length, every live tile's) says it is
    about, or "". Local reads, memoised briefly; never a model call."""
    now = time.monotonic()
    hit = _WRITTEN_CATEGORY_MEMO.get(query)
    if hit is not None and now - hit[1] < WRITTEN_CATEGORY_SECONDS:
        return hit[0]
    node = _written_category(query, BROWSE_MINUTES)
    if len(_WRITTEN_CATEGORY_MEMO) >= MAX_WRITTEN_CATEGORY_MEMO:
        _WRITTEN_CATEGORY_MEMO.clear()
    _WRITTEN_CATEGORY_MEMO[query] = (node, now)
    return node


topics_mod.set_written_category(_written_category_probe)


def _event_tags(topic_id: str, text: str, minutes: int,
                episode: str = "") -> tuple:
    """The tags an interaction is logged with: `topics.tags_for_id`, refined
    by what the written episode said it was about (§189).

    A bank or catalogue tile declares its own tags and keeps them. A startup
    question keeps its facet and gains the episode's category beside it. A
    live story, or anything else, is corrected by it (`stories.refine_tags`):
    the category is added and tags of another facet - matched off headline
    words before anything was researched - are dropped, while its own
    facet's tags (a team, a league) stay. So the taste model learns "boxing"
    from a play of a boxing episode, not "science" from a headline that said
    "study"."""
    tags = topics_mod.tags_for_id(topic_id, text)
    if (topic_id in topics_mod.BANK_BY_ID
            or topic_id in topics_mod.CATALOGUE_BY_ID):
        return tags
    node = _written_category(text, minutes, episode)
    if not node:
        return tags
    import stories as stories_mod

    if topic_id in topics_mod.STARTUP_BY_ID:
        return tuple(sorted(set(tags)
                            | set(stories_mod.category_tags(node, text))))
    return stories_mod.refine_tags(tags, node, text)


def _audio_is_kept(query: str, minutes: int) -> bool:
    """Whether any voice's audio for this episode is kept beside its script.
    A read, and only a read - see `ScriptCache.has_any_audio`."""
    store = SCRIPT_CACHE
    if store is None or not hasattr(store, "has_any_audio"):
        return False
    try:
        key = _episode_key(_validated_plan(query, minutes))
        return bool(key) and store.has_any_audio(key)
    except Exception:  # noqa: BLE001 - a tile's marker is never worth a 500
        return False


def _guest_play_gated(request: Request, where: str, topic_id: str) -> bool:
    """Whether this play is a guest's tap on the sample pages - myFAM, the
    DailyFAM example playlist, or any bank tile - which may never write a
    script or wake the voice."""
    if _has_account(request):
        return False
    return where in BROWSE_SURFACES or topic_id in topics_mod.BANK_BY_ID


def _seen_ids(seen: str) -> set:
    """The comma-separated tile ids a "View more" screen has already shown."""
    return {s.strip() for s in (seen or "").split(",") if s.strip()}


@app.get("/api/myfam/section")
async def myfam_section(request: Request,
                        key: str = Query(..., max_length=32),
                        minutes: Minutes = Query(DEFAULT_MINUTES, ge=1, le=10),
                        interests: str = Query("", max_length=200),
                        page_size: int = Query(0, ge=0, le=40),
                        seen: str = Query("", max_length=6000),
                        cycle: str = Query("", max_length=16),
                        taken: str = Query("", max_length=4000)):
    """One myFAM rail, at full length, for the screen behind its "View more".

    **Made for you's cycle** (`cycle=cached`, §286, the owner 10.16): the
    screen opens on the rail's own tiles (the client holds them and sends
    their ids in `seen`), and everything this endpoint deals after them -
    the rest of the first page and every Refresh - is an episode already
    written, on the listener's topics, so nothing on this screen past the
    rail can cause one to be written. When those run out the page is empty
    and `caught_up`, never the first page again. An installed client that
    sends no `cycle` gets what it always got.

    With `page_size` (the app sends `topics.VIEW_MORE_PAGE`, sixteen) it is one
    page of that length: the first tiles of the ranking not in `seen`, which
    is how the screen's refresh deals a page of new ones (§165). Without it, the
    whole list, as before.

    Costs no model call and cannot cause one: this reorders the same fixed
    bank `build_feed` does. Which is the answer to "how do we fill a whole
    screen without making episodes nobody asked for" - the tiles were always
    there, the rail just showed six of them.

    Each tile also says whether its script is **already written**. That is the
    other half of the same answer: a cached tile costs a listener nothing but
    the audio, so the screen leads with those and says so. It is one local
    SQLite read per tile - the same probe the pacing path already does - and
    never a model call, so marking them is as free as ranking them.
    """
    _read_limit(request)
    minutes = BROWSE_MINUTES   # §147: only searchFAM offers a length
    user = _listener(request)
    if not _has_account(request):
        # A guest's page is the evergreen bank on every rail, and so is the
        # screen behind each rail's "View more". See `topics.guest_feed`.
        try:
            body = topics_mod.guest_section(key)
        except KeyError as exc:
            raise HTTPException(status_code=404,
                                detail="No such section.") from exc
        _mark_guest_tiles(body["topics"], minutes)
        cycling = _cycles_cached(key, cycle)
        if cycling:
            body["topics"] = [t for t in body["topics"] if t["cached"]]
        body["ready"] = sum(1 for t in body["topics"] if t["cached"])
        body["minutes"] = minutes
        body["algo"] = EVENTS.algo_stamp()
        body = topics_mod.page_section(body, _seen_ids(seen), page_size,
                                       wrap=not cycling)
        _spread_pictures([body], _taken_pictures(taken))
        return body
    shared = _FeedProbe(minutes)  # one batch reader for the three (§548)
    written = _written_probe(minutes, shared)
    try:
        place = _place_for(request)
        circle = _listening_shown(SOCIAL.circle_of(user))
        body = topics_mod.build_section(
            EVENTS, user, key, interests=_interests_for(request, interests),
            circle=circle, written=written,
            written_at=_written_at_probe(minutes, shared),
            episode_info=_episode_info_probe(minutes, shared),
            authored=_authored_by_circle(circle),
            place=place.words, place_name=place.label,
            has_account=_has_account(request),
            country=_country_for(request, place))
    except KeyError as exc:
        raise HTTPException(status_code=404,
                            detail="No such section.") from exc

    body["topics"] = _drop_removed(user, body["topics"], minutes)
    for topic in body["topics"]:
        topic["cached"] = written(topic.get("query", ""))
    # Trending's geography groups carry the same tiles; they are marked the
    # same way, and deliberately *not* re-sorted ready-first - within a place
    # the order is popularity, which is what the row is about (§135).
    for group in body.get("groups", ()):
        for topic in group["topics"]:
            topic["cached"] = written(topic.get("query", ""))
    # Ready ones first, each rail's own order preserved inside those two
    # groups. A listener on this screen is browsing, and an episode that
    # starts instantly is a better thing to put in front of them than one
    # three places higher that has to be written first.
    _name_written_tiles(body["topics"], minutes)
    for group in body.get("groups", ()):
        _name_written_tiles(group["topics"], minutes)
    body["topics"].sort(key=lambda t: not t["cached"])
    cycling = _cycles_cached(key, cycle)
    if cycling:
        body["topics"] = [t for t in body["topics"] if t["cached"]]
    body["ready"] = sum(1 for t in body["topics"] if t["cached"])
    body["minutes"] = minutes
    # One page of it, when the screen asks for one - and only that page is an
    # impression below: a tile nobody was shown was not passed over.
    topics_mod.page_section(body, _seen_ids(seen), page_size,
                            wrap=not cycling)
    _spread_pictures([body], _taken_pictures(taken))
    body["friend_faces"] = _mark_friends_listened(user, body["topics"])
    if user and _remembers(request):
        EVENTS.record_impressions(
            user, [(f"section:{key}", t["id"]) for t in body["topics"]])
    body["algo"] = EVENTS.algo_stamp()
    return body


def _mark_friends_listened(user: str, tiles: list[dict],
                           public_searches_only: bool = False) -> list[dict]:
    """Who of your friends listened, on a DailyFAM card (the owner's 10.31
    notebook; faces in place of "N friends listened" at the owner's
    direction): `friends_listened` (the count, kept for installed clients)
    and `friends_faces` - indexes into the returned list, newest listen first,
    every friend, because tapping the faces lists who listened (§394); the
    card draws three and "+N" - on each tile at least one friend (a mutual
    follow, `topics.friends_who_listened`) played in the last fortnight.

    The faces are listed once per response rather than per tile, because a
    picture is up to `social.MAX_AVATAR` and one friend may be on a dozen
    cards. Name, handle, picture and the E mark (`explicit`, §224) only -
    what a friend's own profile already shows a friend - and never an id. A tile nobody listened to
    carries no field. Never raises: social proof is never worth a page.

    `public_searches_only` (the player, §543): a friend's listen with no
    tile behind it - their own search, a replay - counts only if they made
    their searches public (`searches_public`, §282)."""
    if not user or not tiles:
        return []
    try:
        people = {p["user_id"]: p for p in SOCIAL.friends(user)}
        # Nobody in private mode (§638): their listening is shown to no one.
        open_ = set(_listening_shown(people))
        people = {uid: p for uid, p in people.items() if uid in open_}
        untiled = ([uid for uid in people if PREFS.get(uid).searches_public]
                   if public_searches_only else None)
        listened = topics_mod.friends_who_listened(EVENTS, list(people), tiles,
                                                   untiled=untiled)
    except Exception:  # noqa: BLE001 - the cards draw without it
        log.exception("could not read friends' listens")
        return []
    faces: list[dict] = []
    index: dict[str, int] = {}
    for tile in tiles:
        who = listened.get(tile.get("id") or "")
        if not who:
            continue
        tile["friends_listened"] = len(who)
        shown = []
        for uid in who:
            if uid not in index:
                person = people.get(uid) or {}
                index[uid] = len(faces)
                faces.append({"name": person.get("name") or "",
                              "handle": person.get("handle") or "",
                              "avatar": person.get("avatar") or "",
                              "explicit": bool(person.get("explicit"))})
            shown.append(index[uid])
        tile["friends_faces"] = shown
    return faces


@app.get("/api/listened")
async def listened(request: Request,
                   q: str = Query("", max_length=600,
                                  description="The episode's question")):
    """**Who of your friends listened**, on the player (the owner's 11.11
    note): the same faces a DailyFAM card shows (`_mark_friends_listened`),
    for whatever episode is playing, matched by its normalised question the
    way every listen count is. Friends only, an account only, and an empty
    answer rather than an error: social proof is never worth a page. It
    answers any question, so a friend's own search shows only if their
    searches are public (§282) - or anyone could learn what a friend
    searched by searching it."""
    _read_limit(request)
    user = _listener(request)
    if not user or not _has_account(request) or not q.strip():
        return {"count": 0, "faces": []}
    tile = {"id": "_player", "query": q.strip()}
    faces = _mark_friends_listened(user, [tile], public_searches_only=True)
    shown = [faces[i] for i in tile.get("friends_faces", []) if i < len(faces)]
    return {"count": int(tile.get("friends_listened") or 0), "faces": shown}


def _cycles_cached(key: str, cycle: str) -> bool:
    """Whether this View more deals written episodes only and ends "all
    caught up" (§286): Made for you, when the client asks for it."""
    return key == "from_history" and (cycle or "").strip().lower() == "cached"


#: The script_generator logger's lines are quiet on this thread while it is
#: set: a browse page computes a key for every candidate tile, and
#: `plan_episode` says "SEARCH yes" for each one - a thousand log lines a
#: draw, about episodes nobody asked for (§548). Per thread, so a search
#: being planned beside a draw still logs.
_QUIET_PLANS = threading.local()


class _QuietPlans(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not getattr(_QUIET_PLANS, "on", False)


logging.getLogger("script_generator").addFilter(_QuietPlans())

#: `(query, minutes, ...) -> cache key` for browse tiles, kept across
#: requests (§548). A key is a pure function of the question, the length and
#: the settings `_episode_key` reads, so every one of those is in the memo's
#: own key - and the functions themselves, so a test that swaps one is never
#: answered from the other's memo. Never under `SEARCH_MODE=auto`, where
#: whether an episode is researched can depend on the day. None means the
#: question is unaskable (`_validated_plan` refused it); "" that it has no
#: shared identity. Still `_episode_key` and nothing else: this remembers its
#: answers, it does not compute keys of its own ([prefetch-same-key]).
_BROWSE_KEYS: dict = {}
_BROWSE_KEYS_MAX = 50_000
_BROWSE_KEYS_LOCK = threading.Lock()


def _browse_key(query: str, minutes) -> Optional[str]:
    # The settings each step reads, wherever it reads them from: a frozen
    # settings object is replaced, never changed, so its identity says
    # whether anything in it moved.
    planned = getattr(sys.modules.get(getattr(plan_episode, "__module__", "")),
                      "settings", settings)
    keyed = getattr(sys.modules.get(getattr(cache_key, "__module__", "")),
                    "settings", settings)
    mode = getattr(planned, "search_mode", "always")
    memo = (query, minutes, mode, id(settings), id(planned), id(keyed),
            settings.model, settings.target_wpm, settings.cache_semantic_key,
            settings.min_minutes, settings.max_minutes, plan_episode,
            cache_key, is_shareable, _episode_key, _validated_plan)
    if mode != "auto":
        try:
            return _BROWSE_KEYS[memo]
        except KeyError:
            pass
    was = getattr(_QUIET_PLANS, "on", False)
    _QUIET_PLANS.on = True
    try:
        plan = _validated_plan(query, minutes)
    except HTTPException:
        key = None
    else:
        key = _episode_key(plan)
    finally:
        _QUIET_PLANS.on = was
    if mode != "auto":
        with _BROWSE_KEYS_LOCK:
            if len(_BROWSE_KEYS) >= _BROWSE_KEYS_MAX:
                _BROWSE_KEYS.clear()
            _BROWSE_KEYS[memo] = key
    return key


#: A batch read that failed, so the probes answer what their single-key
#: forms answer on a broken database.
_PROBE_FAILED = object()


class _FeedProbe:
    """One request's answers from the shared cache, read in batches (§548).

    The three probes below (`written`, `written_at`, `episode_info`) used
    to make a round trip per candidate tile - ~1,000 a draw. With a cache that
    has `rows_many` they share this: `prime(queries)` reads every row a batch
    of tiles needs in one statement, and each probe answers from the row
    exactly what its single-key read answers (`cache.ProbeRow`). A query not
    primed is read on its own, as before. Per request, never kept: "is this
    cached" must not go stale. A cache without `rows_many` (a test's) is asked
    the old way, one key at a time.
    """

    def __init__(self, minutes: int):
        self.minutes = minutes
        self.cache = SCRIPT_CACHE
        self.batch = (self.cache is not None
                      and callable(getattr(self.cache, "rows_many", None)))
        self.rows: dict = {}

    def prime(self, queries) -> None:
        if not self.batch:
            return
        keys = []
        for query in queries:
            if not query:
                continue
            try:
                key = _browse_key(query, self.minutes)
            except Exception:  # noqa: BLE001 - asked again, alone, and raised there
                continue
            if key and key not in self.rows:
                keys.append(key)
        self._load(keys)

    def _load(self, keys: list) -> None:
        keys = list(dict.fromkeys(keys))
        if not keys:
            return
        try:
            found = self.cache.rows_many(keys)
        except Exception:  # noqa: BLE001 - each probe says what a failure reads as
            log.exception("cache probe failed for %d tiles", len(keys))
            for key in keys:
                self.rows[key] = _PROBE_FAILED
            return
        for key in keys:
            self.rows[key] = found.get(key)

    def row(self, key: str):
        if key not in self.rows:
            self._load([key])
        return self.rows[key]

    def written(self, query: str) -> bool:
        if not self.batch:
            return _topic_is_written(query, self.minutes)
        if not query:
            return False
        key = _browse_key(query, self.minutes)
        if not key:
            return False
        row = self.row(key)
        return bool(row is not None and row is not _PROBE_FAILED
                    and row.holds(time.time()))

    def written_at(self, query: str) -> Optional[float]:
        if not query:
            raise ValueError("a tile with no question cannot be dated")
        if not self.batch:
            key = _episode_key(_validated_plan(query, self.minutes))
            if not key:
                raise ValueError(f"no episode key for {query!r}")
            return SCRIPT_CACHE.written_at(key)
        key = _browse_key(query, self.minutes)
        if not key:
            raise ValueError(f"no episode key for {query!r}")
        row = self.row(key)
        if row is _PROBE_FAILED:
            raise RuntimeError(f"could not read the cache for {query!r}")
        return None if row is None else row.written_at(time.time())

    def episode_info(self, query: str):
        if not self.batch:
            return _cached_episode(query, self.minutes)
        if not query:
            return None
        key = _browse_key(query, self.minutes)
        if not key:
            return None
        row = self.row(key)
        if row is None or row is _PROBE_FAILED:
            return None
        now = time.time()
        if not row.holds(now):
            return None
        try:
            title = row.title_text(now)
            found = provenance_mod.Provenance.from_json(row.sources_text(now))
        except Exception:  # noqa: BLE001 - a browse row is never worth a 500
            log.exception("cache probe failed; treating %r as unwritten", query)
            return None
        feeds = tuple(item.label for item in found.items
                      if getattr(item, "kind", "") == provenance_mod.LIVE)
        return topics_mod.CachedEpisode(title=title, live_feeds=feeds)


def _written_probe(minutes: int, shared: Optional[_FeedProbe] = None):
    """A memoised `query -> already in the cache?` for one request.

    The rankers ask about every candidate they consider and the endpoint then
    asks again about the ones that survived, so the same handful of queries
    comes up several times on one page load. Each answer is a local SQLite
    read - cheap, and cheaper still done once, and cheaper again read in one
    batch (`prime`, §548). Memoised per request rather than globally, because
    "is this cached" is exactly the sort of answer that must not be allowed
    to go stale.
    """
    shared = shared or _FeedProbe(minutes)
    answers: dict[str, bool] = {}

    def probe(query: str) -> bool:
        key = query or ""
        if key not in answers:
            answers[key] = shared.written(key)
        return answers[key]

    probe.prime = shared.prime
    return probe


def _written_at_probe(minutes: int, shared: Optional[_FeedProbe] = None):
    """A memoised `query -> when its live script was written, or None`, or
    None when this cache cannot say.

    What myFAM's no-repeats check reads (`topics.is_repeat`) to tell the
    episode a listener heard from one written since. None rather than a probe
    on a backend without `written_at`, because a probe answering None means
    "no script, a tap writes a new one" - and an unknown must not look fresh.
    A probe that cannot ask raises for the same reason, and the ranker counts
    that tile as heard.
    """
    reader = getattr(SCRIPT_CACHE, "written_at", None)
    if reader is None:
        return None
    shared = shared or _FeedProbe(minutes)
    answers: dict[str, Optional[float]] = {}

    def probe(query: str) -> Optional[float]:
        if query not in answers:
            answers[query] = shared.written_at(query)
        return answers[query]

    probe.prime = shared.prime
    return probe


def _episode_info_probe(minutes: int, shared: Optional[_FeedProbe] = None):
    """A memoised `query -> topics.CachedEpisode | None` for one request.

    What the three crowd rails read - they show cached episodes only, and
    "What you missed last week" also refuses one written from a live feed.
    None when the script is not in the cache at this length, which is also
    the answer for anything unaskable. Read in batches (`prime`, §548), never
    a model call.
    """
    shared = shared or _FeedProbe(minutes)
    answers: dict[str, Optional[topics_mod.CachedEpisode]] = {}

    def probe(query: str) -> Optional[topics_mod.CachedEpisode]:
        if query not in answers:
            answers[query] = shared.episode_info(query)
        return answers[query]

    probe.prime = shared.prime
    return probe


def _cached_episode(query: str, minutes: int):
    if not query or SCRIPT_CACHE is None:
        return None
    try:
        key = _episode_key(_validated_plan(query, minutes))
    except HTTPException:
        return None
    if not key:
        return None
    try:
        if not _cache_holds(key):
            return None
        title = SCRIPT_CACHE.title(key) or ""
        found = provenance_mod.Provenance.from_json(SCRIPT_CACHE.sources(key))
    except Exception:  # noqa: BLE001 - a browse row is never worth a 500
        log.exception("cache probe failed; treating %r as unwritten", query)
        return None
    feeds = tuple(item.label for item in found.items
                  if getattr(item, "kind", "") == provenance_mod.LIVE)
    return topics_mod.CachedEpisode(title=title, live_feeds=feeds)


def _authored_by_circle(circle) -> list:
    """The live cache rows the listener's circle first wrote, for the
    "created" half of "What your friends are listening to"."""
    reader = getattr(SCRIPT_CACHE, "authored_by", None)
    if reader is None or not circle:
        return []
    try:
        return reader(circle, since=time.time() - topics_mod.FRIENDS_WINDOW)
    except Exception:  # noqa: BLE001 - a browse row is never worth a 500
        log.exception("could not read the circle's episodes")
        return []


def _topic_is_written(query: str, minutes: int) -> bool:
    """Whether a tile would replay rather than generate.

    Wrapped rather than inlined because a malformed bank entry must not turn a
    browse screen into a 400: the honest answer for anything unaskable is
    "not ready", which is what an unwritten tile already says.
    """
    if not query:
        return False
    try:
        return _already_written(_validated_plan(query, minutes))
    except HTTPException:
        return False


@app.get("/api/episode/card")
async def episode_card(request: Request,
                       q: str = Query("", max_length=300),
                       title: str = Query("", max_length=300),
                       minutes: Minutes = Query(0, ge=0, le=10),
                       episode: str = Query("", max_length=80),
                       context: str = Query("", max_length=300),
                       shown: str = Query("", max_length=400)) -> dict:
    """What the player draws around an episode (§190): its picture, and who
    searched it.

    * `thumb` - the picture for the episode's words, drawn behind the title
      (`thumbnails.pick_for_player`): the tile's own, else one borrowed from
      its branch, its facet or a stable choice, so a searched episode never
      plays over an empty screen. "" only when nothing is approved.
    * `fallback` - True when `thumb` was borrowed; the client asks again
      once the writer's title lands.
    * `searcher` - the handle of the listener whose search wrote it, **only
      when they have turned on `searches_public`** and it is not the asker:
      what somebody searched is theirs unless they say otherwise
      (`op-friend-profile`). Authorship is provenance (`scripts.author`,
      never in the key); this is the one place it is shown, by the author's
      choice, and the response carries no id.

    `minutes`, `episode` and `context` (all optional) say which episode
    this is, so its own category picks the picture, as it does on the tile
    that opened it (§209) - while it is still being written, the category
    on its live track (`_playing_category`). `placed` says the picture came
    from that category rather than from the words, and the player lets it
    replace one matched off the words.

    `shown` (optional, §751) is the picture the player is showing from the
    tile that opened it. `keeps` says whether that picture is on the placed
    episode's own branch (`thumbnails.on_branch`): True, the tile's picture
    stays (§742); False, the episode turned out to be about something else
    and the player takes `thumb`. Absent for a picture not placed, or when
    nothing was shown, so an older client reads what it always read.

    Reads the cache and the profile store; no model call.
    """
    _read_limit(request)
    asked = (q or "").strip()
    words = (title or "").strip()
    thumb = ""
    borrowed = False
    placed = False
    node = ""
    keeps = None
    try:
        found = _player_picture(asked, words, minutes, episode, context)
        thumb = found.get("url", "") or ""
        borrowed = bool(found.get("fallback"))
        placed = bool(thumb and found.get("placed"))
        node = found.get("node", "") or ""
        if placed and shown:
            import thumbnails

            # Against the episode's own category, never the picture drawn:
            # a picture borrowed from the facet sits above every node in
            # it, so another branch's tile picture would always "keep".
            keeps = thumbnails.on_branch(shown, found.get("category") or node)
        picture_fit.note("player", found, shown=shown, keeps=keeps)
    except Exception:  # noqa: BLE001 - a picture is never worth a 500
        log.exception("could not pick a picture for the player")
    searcher = ""
    store = SCRIPT_CACHE if SCRIPT_CACHE is not None else build_cache()
    norm = normalize_query(asked)
    if store is not None and norm:
        listener = _listener(request)
        apart = MODERATION.apart(listener)
        for entry in store.recent(TRENDING_SEARCHES_SCAN, origin="search"):
            if normalize_query(entry.get("query") or "") != norm:
                continue
            author = entry.get("author") or ""
            if author and author in apart:
                break
            shows = PREFS.get(author) if author and author != listener else None
            # Private mode outranks the older switch (§638).
            if shows and shows.searches_public and not shows.private_mode:
                handle = SOCIAL.person(author).get("handle") or ""
                searcher = "@" + handle if handle else ""
            break
    # The team logos over the picture (§821): the question and the title
    # under the episode's own category - never `node`, the branch the picture
    # was taken from, which is often the league above the team (§823's
    # review: an Eagles story then wore no logo on the player while its share
    # card wore the Eagles'). The same reading as every other surface.
    import episode_logos

    try:
        logos = episode_logos.for_response(episode_logos.for_episode(
            f"{asked} {words}".strip(),
            _playing_category(asked, minutes or 0, episode or "", context or "")))
    except Exception:  # noqa: BLE001 - a logo is never worth the player
        log.exception("could not read the player's team logos")
        logos = []
    out = {"thumb": thumb, "fallback": borrowed, "placed": placed,
           "searcher": searcher, "logos": logos}
    if keeps is not None:
        out["keeps"] = keeps
    return out


def _picture_url(asked: str, title: str = "", minutes: int = 0) -> str:
    """`_player_picture`'s url alone, "" when there is none or it fails: a
    tile's picture is never worth a failed profile."""
    try:
        return _player_picture(asked or "", title or "", minutes or 0).get("url", "") or ""
    except Exception:  # noqa: BLE001
        log.exception("could not pick a picture for a profile tile")
        return ""


def _episode_logos(asked: str, title: str = "", minutes: int = 0) -> list:
    """The team logos an episode wears (§821, `episode_logos.for_episode`),
    read as the player's picture is: the question and the title, under the
    episode's own category. [] when there are none or it fails."""
    import episode_logos

    try:
        node = _playing_category(asked or "", minutes or 0)
        return episode_logos.for_response(episode_logos.for_episode(
            f"{asked or ''} {title or ''}".strip(), node))
    except Exception:  # noqa: BLE001 - a logo is never worth a page
        log.exception("could not read an episode's team logos")
        return []


def _mix_picture(mix) -> str:
    """A public mix's tile picture on YourFAM (§341): the first subject's,
    as the player would draw it. The owner's own cover, when there is one,
    is drawn over it by the page."""
    first = next(iter(mix.items), None)
    if first is None:
        return _picture_url(mix.name)
    return _picture_url(first.query or first.title, first.title)


def _player_picture(asked: str, title: str = "", minutes: int = 0,
                    episode: str = "", context: str = "") -> dict:
    """The player's picture for an episode, as `/api/episode/card` draws it
    and an Instant feedback report keeps it: `thumbnails.pick_for_player`
    over the words, with the episode's own category when one is known
    (`placed`). {} when nothing is approved. Never a model call."""
    import house_episodes
    import thumbnails

    # One of FAM's own episodes with its own picture (§771): that picture
    # on every surface, whatever its category's is.
    house = house_episodes.picture_for(asked, minutes)
    if house:
        return dict(house, placed=True, category="")
    node = _playing_category(asked, minutes, episode, context)
    found = thumbnails.pick_for_player(
        f"{asked} {title}".strip(), key=normalize_query(asked),
        category=node) or {}
    return dict(found, placed=bool(node), category=node) if found else {}


@app.get("/api/episode/topic")
async def episode_topic(request: Request,
                        q: str = Query("", max_length=300),
                        title: str = Query("", max_length=300)) -> dict:
    """What TOPIC an episode falls into, for the player's (+) (§181).

    The (+) adds the episode's *topic* to a DailyFAM mix - a mix follows
    subjects, never episodes (§137) - so the answer is a mix entry exactly as
    `PATCH /api/mixes/{id}` takes it: a followed subject (`f:nfl`,
    `f:nfl~Eagles`, from `topics.episode_subject`), or, when the episode names
    no subject the catalogue knows, the episode's title as a typed topic.
    `label` is what the sheet says: "Add [label] to a DailyFAM mix".
    Words in, words out: no model call, no cache read.
    """
    _read_limit(request)
    words = (title or "").strip()
    asked = (q or "").strip()
    subject, focus = topics_mod.episode_subject(f"{asked} {words}")
    if subject:
        ident = "f:" + subject + ("~" + quote(focus, safe="!'()*")
                                  if focus else "")
        try:
            item = mixes_mod.followed_item(ident)
        except mixes_mod.MixError:
            item = None
        if item is not None:
            return {"id": item.id, "label": focus or item.topic_label,
                    "title": item.title}
    typed = (words or asked)[:mixes_mod.MAX_QUERY]
    if not typed:
        return {"id": "", "label": "", "title": ""}
    return {"id": "", "query": typed, "label": typed, "title": typed}


@app.get("/api/myfam/search")
async def myfam_search(request: Request,
                       q: str = Query("", max_length=200),
                       limit: int = Query(12, ge=1, le=30)) -> dict:
    """myFAM's search button (§181): the cached episodes, made by other
    listeners, most like what was typed.

    A read of the shared cache and nothing else - like Explore it cannot
    cause anything to be written, and a result is played replay-only. Every
    surface's episodes are searched (a myFAM tile somebody else tapped is as
    much "made by others" as a search), the listener's own are left out, as
    Explore leaves them out, and archived rows never appear (`recent`).
    Ranked by `cache.rank_similar`.
    """
    _read_limit(request)
    words = (q or "").strip()
    store = SCRIPT_CACHE if SCRIPT_CACHE is not None else build_cache()
    if not words or store is None:
        return {"episodes": []}
    listener = _listener(request)
    now = time.time()
    try:
        entries = _visible_episodes(listener, store.recent(400, exclude_author=listener))
    except Exception:  # noqa: BLE001 - a search box is never worth a 500
        log.exception("could not read the cache for a myFAM search")
        return {"episodes": []}
    # Off the event loop: with the semantic embedder the first search embeds
    # every entry it has not seen, which is CPU work no other request should
    # wait behind.
    ranked = await asyncio.to_thread(cache_mod.rank_similar, words, entries, limit)
    episodes = []
    for entry in ranked:
        episodes.append({
            "query": entry["query"],
            "title": episode_title.shown(entry.get("title") or "", entry["query"]),
            "minutes": entry["minutes"],
            "plays": entry.get("plays", 0),
            "sourced_age_seconds": max(
                0.0, now - (entry.get("sourced_at") or entry.get("created") or now)),
            "explicit": bool(entry.get("explicit")),
        })
    await asyncio.to_thread(_picture_episodes, episodes)
    return {"episodes": episodes}


def _picture_episodes(episodes: list[dict], known: dict | None = None) -> None:
    """Give each Search DailyFAM row the picture the player would draw for
    it (`thumb`), so the list shows what each episode is about rather than a
    column of identical play buttons. Local reads only; "" when nothing is
    approved, and the row keeps its play glyph.

    `known`: (question, minutes) -> the category its row was read with
    (§740), so the picture is chosen without a read per row."""
    token = _KNOWN_CATEGORIES.set(known or None)
    try:
        for episode in episodes:
            episode["thumb"] = _picture_url(episode.get("query", ""),
                                            episode.get("title", ""),
                                            episode.get("minutes", 0))
    finally:
        _KNOWN_CATEGORIES.reset(token)
    thumbnails_mod.spread(episodes, window=LIST_PICTURE_WINDOW)


#: How far back the A to Z catalogue reads (10.2 feedback): every row kept
#: a week fits on a deployment this size; past it the newest win.
MYFAM_CATALOG_SCAN = 1000


def _catalog_sort_key(title: str) -> tuple[str, str]:
    """A to Z the way a person reads a list: case and leading punctuation
    ignored, and anything not starting with a letter filed under "#" at the
    end, the way a phone's contacts are."""
    folded = re.sub(r"^[^0-9a-z]+", "", (title or "").casefold())
    first = folded[:1]
    letter = first.upper() if "a" <= first <= "z" else "#"
    return ("~" if letter == "#" else letter, folded)


@app.get("/api/myfam/catalog")
async def myfam_catalog(request: Request) -> dict:
    """Search DailyFAM before anything is typed (10.2 feedback): every cached
    episode other listeners made, A to Z by title, each with the `letter` it
    is filed under, so the screen is a catalogue to scroll rather than an
    empty box.

    The same rows and the same rules as `/api/myfam/search` - a read of the
    shared cache, the listener's own left out, archived rows never, played
    replay-only - in a different order. One row per title: two keys that
    turned out to be the same episode (`title-from-content`) are one entry,
    the most played.
    """
    _read_limit(request)
    store = SCRIPT_CACHE if SCRIPT_CACHE is not None else build_cache()
    if store is None:
        return {"episodes": []}
    listener = _listener(request)
    now = time.time()
    try:
        entries = _visible_episodes(
            listener, store.recent(MYFAM_CATALOG_SCAN, exclude_author=listener))
    except Exception:  # noqa: BLE001 - a catalogue is never worth a 500
        log.exception("could not read the cache for the myFAM catalogue")
        return {"episodes": []}
    best: dict[str, dict] = {}
    for entry in entries:
        query = entry.get("query") or ""
        title = episode_title.shown(entry.get("title") or "", query)
        if not title:
            continue
        held = best.get(title.casefold())
        if held is not None and held["plays"] >= entry.get("plays", 0):
            continue
        best[title.casefold()] = {
            "query": query,
            "title": title,
            "minutes": entry["minutes"],
            "plays": entry.get("plays", 0),
            "sourced_age_seconds": max(
                0.0, now - (entry.get("sourced_at") or entry.get("created") or now)),
            "explicit": bool(entry.get("explicit")),
        }
    ordered = sorted(best.values(), key=lambda e: _catalog_sort_key(e["title"]))
    for episode in ordered:
        letter = _catalog_sort_key(episode["title"])[0]
        episode["letter"] = "#" if letter == "~" else letter
    await asyncio.to_thread(_picture_episodes, ordered, _known_categories(entries))
    return {"episodes": ordered}


def _known_categories(entries: list[dict]) -> dict:
    """(question, minutes) -> written category, for cache rows that were read
    with their category (`cache.recent`, §740); a row read without it is left
    out, and its picture reads its category as before."""
    known: dict = {}
    for entry in entries:
        if not entry.get("key") or ("category_node" not in entry
                                    and "category" not in entry):
            continue
        node = _category_of(entry.get("category") or "", entry.get("category_node") or "")
        known.setdefault((entry.get("query") or "", as_minutes(entry.get("minutes") or 0)),
                         (node, entry["key"]))
    return known


# --------------------------------------------------------------------------
# Your categories (§229)
# --------------------------------------------------------------------------
#: How far back a category page reads the cache: every row written today on
#: a deployment this size; past it the newest win.
CATEGORY_SCAN = 1000
#: The orders a category page offers, the first the default.
CATEGORY_SORTS = ("popular", "az", "recent", "trending")
#: The id that asks for every category at once: Explore's "All" chip.
EXPLORE_ALL = "all"
#: How many rows "All" sends, and how many rows of any page carry their
#: one-line `hook` (a cache read each).
EXPLORE_ALL_LIMIT = 60
#: How long one filing of the kept episodes serves every category page and
#: every "Your categories" count as it is. A filing is one read of the cache
#: (§740; it was a read per row).
CATEGORY_MEMO_SECONDS = 30.0
#: Past `CATEGORY_MEMO_SECONDS` and inside this, **a listener never waits for
#: a filing** (§740, as the welcome samples, §338): the last one answers at
#: once and one thread files again. Past this the asker files, under the lock.
CATEGORY_STALE_SECONDS = 600.0
_CATEGORY_MEMO: dict = {"at": 0.0}
#: One filing at a time: Explore's two requests (the chips' counts and the
#: cards) arriving together share one, as visitors share the samples.
_CATEGORY_LOCK = threading.Lock()
_CATEGORY_REFILING = threading.Event()
#: **Explore's shelf** (the 11.25 packet, §694): today's episodes and, from
#: the days before, the ones still *current* - what `ttl_for` says a new
#: request would still be served, so a settled story stays and yesterday's
#: score does not. As far back as every episode's audio is kept.
EXPLORE_PAST_DAYS = 6
#: After this many of today's stories, one from the days before.
EXPLORE_FRESH_RUN = 3
#: What leads a category's page, in this order, one story each in turn:
#: the major leagues on Sport (the owner: "all the top stories in the major
#: sports leagues"). Tree node ids; one the tree does not hold is skipped.
EXPLORE_LEADING = {
    "sports": ("nfl", "nba", "mlb", "nhl", "college football",
               "college basketball", "premier league", "champions league",
               "major league soccer", "wnba", "formula one", "golf",
               "tennis", "ufc"),
}


#: A bucket this many kept rows share is a cold question's, whatever the
#: settings were when they were written (`_cold_buckets`).
COLD_BUCKET_ROWS = 5


def _cold_buckets(entries: list[dict]) -> set:
    """The buckets (`cache.key_bucket`: everything in the key but the
    question) that belong to questions asked cold, among `entries`.

    Today's settings' own, and any bucket `COLD_BUCKET_ROWS` rows share. The
    second half is why a change of `MODEL`, pace or embedding space does not
    empty the page (review, §694): a bucket holds those settings as they were
    at the write, so every row from before the change matches neither of
    today's - but they still share one bucket with each other, where a Go
    Deeper's bucket carries the one episode it follows."""
    cold: set = set()
    held: dict = {}
    for entry in entries:
        bucket = entry.get("bucket") or ""
        if not bucket:
            continue
        held[bucket] = held.get(bucket, 0) + 1
        try:
            minutes = entry["minutes"]
            cold.add(cache_mod.key_bucket(minutes, "", True))
            cold.add(cache_mod.key_bucket(minutes, "", False))
        except Exception:  # noqa: BLE001 - a filing is never worth a failure
            continue
    cold.update(b for b, n in held.items() if n >= COLD_BUCKET_ROWS)
    return cold


def _is_follow_up(entry: dict, cold: set) -> bool:
    """Whether a cached row is a Go Deeper's episode: written for somebody
    who has just heard the one before it, and kept under a key that carries
    that episode - so a card's own words never found it ("That episode is no
    longer in the cache", the 11.25 packet). Read off the bucket stored with
    it: one that is not a cold question's (`_cold_buckets`).

    **False when no bucket was kept** (`CACHE_VECTOR=0`, the memory cache):
    such a follow-up is still a card, and still plays - by its `episode`."""
    bucket = entry.get("bucket") or ""
    return bool(bucket) and bucket not in cold


def _category_label(node: str) -> str:
    """What a category is called on screen: a facet's label, a tree node's,
    or the id itself with a capital."""
    if node in topics_mod.TAG_LABELS:
        return topics_mod.TAG_LABELS[node]
    try:
        found = topics_mod.category_tree().get(node)
    except Exception:  # noqa: BLE001 - a label is never worth a failure
        found = None
    label = (getattr(found, "label", "") or node or "").strip()
    return " ".join(_label_word(w, i) for i, w in enumerate(label.split()))


#: League and body names said as letters, which a tree node keeps lowercase
#: ("nfl") and a page should not print as "Nfl".
_LETTER_NAMES = frozenset({"nfl", "nba", "wnba", "mlb", "nhl", "ufc", "mls",
                           "ai", "nascar", "fc", "us", "uk", "eu", "un"})
_SMALL_WORDS = frozenset({"and", "of", "the", "in", "on", "for", "to", "a"})


def _label_word(word: str, at: int) -> str:
    """One word of a tree node's label, as a heading prints it."""
    if word.lower() in _LETTER_NAMES:
        return word.upper()
    if word != word.lower():
        return word  # the tree already cased it
    if at and word in _SMALL_WORDS:
        return word
    return word[:1].upper() + word[1:]


def _category_known(node: str) -> bool:
    return categories_mod.holds(topics_mod.category_tree(), node)


def _category_children(node: str) -> list[str]:
    """The tree's nodes one level below `node`, A to Z by label."""
    try:
        nodes = topics_mod.category_tree().nodes()
    except Exception:  # noqa: BLE001
        return []
    kids = [n for n, row in nodes.items() if row.parent_id == node]
    return sorted(kids, key=lambda n: _category_label(n).casefold())


def _filed_under(entry: dict) -> tuple[str, frozenset]:
    """(the node one cached episode is filed under, that node and everything
    above it).

    The writer's category through `_episode_category`, the one reader
    (§209). An episode written before the writer named one is filed by its
    words (`topics.tags_for_text`, the keyword map and the tree) - the same
    fallback every other reader of an uncategorised episode uses - and its
    deepest match is its node, and only that node's branch is its chain.
    ("", empty) when nothing places it."""
    node, chain, _written = _filed_under_read(entry)
    return node, chain


def _filed_under_read(entry: dict) -> tuple[str, frozenset, str]:
    """`_filed_under`, and the writer's own category as `_episode_category`
    gives it ("" when the words placed it). A row read with its category
    (`cache.recent`, §740) is filed from what it carries; any other is read."""
    if "category_node" in entry or "category" in entry:
        written = _category_of(entry.get("category") or "",
                               entry.get("category_node") or "")
    else:
        written = _episode_category(entry.get("key", ""))
    node = written
    tree = topics_mod.category_tree()
    if node:
        try:
            above = tree.ancestors(node)
        except Exception:  # noqa: BLE001
            above = []
        return node, frozenset([node, *above]), written
    text = f"{entry.get('title', '')} {entry.get('query', '')}"
    try:
        tags = set(topics_mod.tags_for_text(text))
    except Exception:  # noqa: BLE001 - a filing is never worth a failure
        return "", frozenset(), ""
    placed = [t for t in tags if categories_mod.holds(tree, t)]
    if not placed:
        return "", frozenset(), ""

    def depth(t: str) -> int:
        if t in topics_mod.TAG_LABELS:
            return 0
        try:
            return tree.depth_of(t)
        except Exception:  # noqa: BLE001
            return 0
    placed.sort(key=lambda t: (-depth(t), t))
    # **One episode, one category** (`one-category`): the deepest match and
    # the nodes above it, never every tag the words touched. Filing it under
    # all of them put a science episode, whose words also said "match", in
    # Sport's Shuffle play (10.12 packet #5).
    node = placed[0]
    try:
        above = tree.ancestors(node)
    except Exception:  # noqa: BLE001
        above = []
    facet = topics_mod._root_facet(node)
    return node, frozenset([node, *above, *([facet] if facet else [])]), ""


def _mix_counts() -> dict:
    """How many mixes follow each of today's DailyFAM questions, by the
    words - the words are an edition episode's cache key (§143)."""
    try:
        # Every mix, dormant ones included (§359): this counts followers,
        # not what the edition writes.
        return {s["query"]: s["mixes"]
                for s in daily_edition.subjects(MIXES, include_dormant=True,
                                                include_quiet=True)}
    except Exception:  # noqa: BLE001 - a count is never worth a failure
        log.exception("could not count mixes for the category pages")
        return {}


def _day_start() -> float:
    """When the listener's day began, by their clock (`listener_clock`)."""
    return listener_clock.now().replace(
        hour=0, minute=0, second=0, microsecond=0).timestamp()


def _filed_rows() -> list[dict]:
    """Every kept episode of the last `EXPLORE_PAST_DAYS` days and today,
    filed: what `_todays_filed` and `_explore_filed` both choose from.

    **A read of the shared cache and nothing else** (§229): nothing here
    writes, prefetches or asks a model. What is in it is what is already
    made - everything listeners searched and played, and the edition and
    warmed episodes nobody has tapped yet, which sit in the same cache under
    the key the tap will ask for. Shared by every listener, so it is not yet
    screened or one per title - `_todays_for` does both for one viewer.

    The filing is shared (`_filed_shelf`); only "today" is this listener's
    (`listener_clock`), so listeners in different zones share one filing."""
    day_start = _day_start()
    since = day_start - EXPLORE_PAST_DAYS * 86400.0
    return [dict(row, today=row["created"] >= day_start)
            for row in _filed_shelf() if row["created"] >= since]


#: How far back the shared filing reaches: `EXPLORE_PAST_DAYS` before the
#: start of anybody's day, with a day to spare for zones and clock changes.
FILED_SHELF_DAYS = EXPLORE_PAST_DAYS + 2


def _filed_shelf() -> list[dict]:
    """The kept episodes, filed, for every listener at once. Memoised
    (`CATEGORY_MEMO_SECONDS`) and **never refiled on a listener's time while
    a recent filing exists** (§740): past the memo and inside
    `CATEGORY_STALE_SECONDS` the last filing answers and one thread files
    again. Only a cold memo - after a boot, a long quiet or a new store -
    files on the asker's thread, under a lock, so requests arriving together
    share it."""
    stores = (id(SCRIPT_CACHE), id(MIXES))
    memo = _CATEGORY_MEMO
    if memo.get("stores") == stores and memo["at"]:
        age = time.monotonic() - memo["at"]
        if age < CATEGORY_MEMO_SECONDS:
            return memo["rows"]
        if age < CATEGORY_STALE_SECONDS:
            rows = memo["rows"]  # this answer, whatever the thread files
            _refile_later()
            return rows
    with _CATEGORY_LOCK:
        memo = _CATEGORY_MEMO
        if (memo.get("stores") == stores and memo["at"]
                and time.monotonic() - memo["at"] < CATEGORY_MEMO_SECONDS):
            return memo["rows"]  # filed while this one waited
        return _file_shelf(stores)


def _refile_later() -> None:
    """File the shelf again on a thread of its own, once at a time."""
    if _CATEGORY_REFILING.is_set():
        return
    _CATEGORY_REFILING.set()

    def run() -> None:
        try:
            with _CATEGORY_LOCK:
                _file_shelf((id(SCRIPT_CACHE), id(MIXES)))
        except Exception:  # noqa: BLE001 - the last filing keeps answering
            log.exception("could not refile the category pages")
        finally:
            _CATEGORY_REFILING.clear()

    threading.Thread(target=run, name="category-filing", daemon=True).start()


def _forget_filing() -> bool:
    """Drop the shared filing and the cards' remembered lines (a wipe,
    [wipe-derived]): the next ask files the cache as it now is."""
    with _CATEGORY_LOCK:
        _CATEGORY_MEMO.clear()
        _CATEGORY_MEMO["at"] = 0.0
    _HOOK_MEMO.update(store=None, lines={})
    return True


def _warm_filing() -> None:
    """At boot, off any listener's time (§740): the kept rows' Es judged
    once (`cache.mark_explicit`), then the first filing, so the first
    Explore after a deploy is not the one that waits. Never raises."""
    try:
        mark = getattr(SCRIPT_CACHE, "mark_explicit", None)
        if callable(mark):
            marked = mark()
            if marked:
                log.info("cache: judged the E of %d kept script(s)", marked)
        with _CATEGORY_LOCK:
            _file_shelf((id(SCRIPT_CACHE), id(MIXES)))
    except Exception:  # noqa: BLE001 - a warm-up is never worth a boot
        log.exception("could not file the category pages at boot")


def _file_shelf(stores: tuple) -> list[dict]:
    """One filing, stored in the memo. Under `_CATEGORY_LOCK`. One read of
    the cache: each row comes with its category (`cache.recent`, §740), so
    no row is read again to be filed; a store whose rows do not carry it is
    asked per row, as before."""
    store = SCRIPT_CACHE if SCRIPT_CACHE is not None else build_cache()
    if store is None:
        return []
    started = time.monotonic()
    entries = store.recent(CATEGORY_SCAN)
    mixed = _mix_counts()
    since = time.time() - FILED_SHELF_DAYS * 86400.0
    cold = _cold_buckets(entries)
    rows = []
    for entry in entries:
        made = float(entry.get("created") or entry.get("sourced_at") or 0.0)
        if made < since:
            continue
        if _is_follow_up(entry, cold):
            continue  # never a card: it presumes another episode was heard
        query = entry.get("query") or ""
        title = episode_title.shown(entry.get("title") or "", query)
        if not title:
            continue
        node, chain, written = _filed_under_read(entry)
        if "category_node" not in entry and "category" not in entry:
            written = None  # not read with the row: its picture reads it
        if not node:
            continue
        plays = int(entry.get("plays") or 0)
        in_mixes = int(mixed.get(query, 0))
        sourced = float(entry.get("sourced_at") or made)
        rows.append({
            "query": query,
            "title": title,
            "minutes": entry["minutes"],
            # The cache key, so a card on the category's reel can ask for
            # its own fresh numbers (`/api/episode/stats`). It names an
            # episode and nobody.
            "key": entry.get("key") or "",
            "plays": plays,
            "mixes": in_mixes,
            "popularity": plays + in_mixes,
            "created": made,
            "sourced_at": sourced,
            "explicit": bool(entry.get("explicit")),
            "node": node,
            "chain": chain,
            # Whether a new request would still be served it (§143) -
            # Explore's shelf reads it. "today" is the listener's
            # (`_filed_rows`), never the filing's.
            "current": bool(entry.get("current", True)),
            # For `_visible_episodes` only; never sent (`_category_row`).
            "author": entry.get("author") or "",
            # Read with the row (§740), never sent: the card's line
            # (`_hook_episodes`) and the picture's category
            # (`_picture_episodes`). None when the store did not send it.
            "summary": entry.get("summary_raw"),  # unscrubbed; scrubbed when shown
            "written": written,
        })
    _CATEGORY_MEMO.update(at=time.monotonic(), stores=stores, rows=rows)
    log.debug("filed %d kept episode(s) in %.0f ms", len(rows),
              (time.monotonic() - started) * 1000)
    return rows


def _todays_filed() -> list[dict]:
    """Every episode cached since the start of the listener's day, filed."""
    return [row for row in _filed_rows() if row["today"]]


def _explore_filed() -> list[dict]:
    """Explore's shelf: today's episodes, and those of the days before that
    are still current (`EXPLORE_PAST_DAYS`)."""
    return [row for row in _filed_rows() if row["today"] or row["current"]]


def _todays_for(viewer: str, explore: bool = False) -> list[dict]:
    """Today's filed episodes as `viewer` may see them: screened as every
    shelf of other people's episodes is (`_visible_episodes`: nothing taken
    down, reported by them, or from somebody blocked or suspended), then one
    row per title, the most popular, as the A to Z catalogue does.
    `explore`: Explore's wider shelf (`_explore_filed`), today's copy of a
    title ahead of an older one."""
    best: dict[str, dict] = {}
    rank = lambda r: (r["today"], r["popularity"], r["created"])  # noqa: E731
    for row in _visible_episodes(
            viewer, _explore_filed() if explore else _todays_filed()):
        held = best.get(row["title"].casefold())
        if held is None or rank(row) > rank(held):
            best[row["title"].casefold()] = row
    return list(best.values())


def _explore_group(row: dict, node: str, leading: tuple, parents: dict) -> str:
    """Which strand of a page a story belongs to: the leading subject it is
    under (a league), else the category one level below the page's own that
    holds it, else the page's own."""
    chain = row["chain"]
    for name in leading:
        if name in chain:
            return name
    for name in chain:
        if name != node and parents.get(name, "") == node:
            return name
    return node


def _explore_order(rows: list[dict], node: str, trending: dict) -> list[dict]:
    """Explore's order for one page (§694, the owner: "all the top stories
    in the major sports leagues as well as a mixture of interesting stories
    from the past").

    1. The Trending edition's stories, in the edition's order (§691).
    2. Then the page **dealt in turn from its strands** - the leading
       subjects first (`EXPLORE_LEADING`: the major leagues on Sport), then
       the page's other categories, the busiest first - each strand's most
       played first. Sorted by popularity alone the page was whichever
       league had been played most, ten cards deep.
    3. Today's stories and the still-current ones from the days before are
       dealt separately and woven: `EXPLORE_FRESH_RUN` of today's, then one
       from before.

    `node` is "" for All, whose strands are the facets. Pure: rows in, the
    same rows out in a new order; nothing is read or asked."""
    try:
        parents = {n: r.parent_id for n, r in topics_mod.category_tree().nodes().items()}
    except Exception:  # noqa: BLE001 - an order is never worth a failure
        parents = {}
    facet = topics_mod._root_facet(node) if node else ""
    leading = EXPLORE_LEADING.get(facet or node, ()) if node else ()
    by_heat = lambda r: (-r["popularity"], -r["created"])  # noqa: E731

    def strand_of(row: dict) -> str:
        if not node:
            return topics_mod._root_facet(row["node"]) or row["node"]
        return _explore_group(row, node, leading, parents)

    def deal(some: list[dict]) -> list[dict]:
        strands: dict[str, list[dict]] = {}
        for row in sorted(some, key=by_heat):
            strands.setdefault(strand_of(row), []).append(row)
        first = [name for name in leading if name in strands]
        rest = sorted((name for name in strands if name not in first),
                      key=lambda name: (by_heat(strands[name][0]), name))
        out: list[dict] = []
        order = first + rest
        while order:
            for name in order:
                out.append(strands[name].pop(0))
            order = [name for name in order if strands[name]]
        return out

    place = lambda r: trending.get(r.get("key") or "")  # noqa: E731
    lead = sorted((r for r in rows if place(r) is not None), key=place)
    others = [r for r in rows if place(r) is None]
    fresh = deal([r for r in others if r["today"]])
    past = deal([r for r in others if not r["today"]])
    woven: list[dict] = []
    while fresh or past:
        woven.extend(fresh[:EXPLORE_FRESH_RUN])
        del fresh[:EXPLORE_FRESH_RUN]
        if past:
            woven.append(past.pop(0))
    return lead + woven


def _category_row(row: dict, now: float) -> dict:
    """One episode as a category page sends it: no author, no filing."""
    return {
        "query": row["query"], "title": row["title"],
        "minutes": row["minutes"], "plays": row["plays"],
        "key": row.get("key", ""),
        # Which kept episode this is (`cache.episode_id`): a card replays it
        # by this, as the history does (§173), so it plays whatever key it
        # was written under. New field (`old-clients`).
        "episode": cache_mod.episode_id(row.get("key", ""), row["sourced_at"]),
        "mixes": row["mixes"], "popularity": row["popularity"],
        "made_age_seconds": max(0.0, now - row["created"]),
        "sourced_age_seconds": max(0.0, now - row["sourced_at"]),
        "explicit": row["explicit"], "node": row["node"],
        "node_label": _category_label(row["node"]),
    }


def _trending_keys(now: float) -> dict:
    """cache key -> place in the Trending edition, loudest first: which of
    today's cached episodes are the edition's stories. The edition as held
    in memory and one key derivation per story; never a store read, a model
    call or the network. {} when it cannot be read - Explore then shows
    what is most played, and nothing is called trending that is not."""
    out: dict = {}
    try:
        tiles = topics_mod.topics_from_stories(
            trending_bank.stories_in_memory(now), now=now)
    except Exception:  # noqa: BLE001 - no edition is no trending, not an error
        log.exception("could not read the Trending edition for Explore")
        return out
    for tile in tiles:
        try:
            key = _episode_key(_validated_plan(tile.query, BROWSE_MINUTES))
        except Exception:  # noqa: BLE001
            continue
        if key and key not in out:
            out[key] = len(out)
    return out


#: key -> (its one line, when read): a row's line is asked for on every
#: draw of Explore, and a summary is written once with its episode, so a
#: read serves every listener for `CATEGORY_MEMO_SECONDS`.
_HOOK_MEMO: dict = {"store": None, "lines": {}}


#: The longest a card's line taken from the episode's opening may be.
OPENING_HOOK_CHARS = 150


def _opening_line(key: str) -> str:
    """The episode's own first sentence, for a card whose episode has no
    summary (§720, the owner 11.29: "Some don't have any descriptions"):
    the writer's own words about it, never composed here. Cut at a word
    with an ellipsis past `OPENING_HOOK_CHARS`; "" when there is no script."""
    read = getattr(SCRIPT_CACHE, "script", None)
    if read is None:
        return ""
    try:
        sentences = read(key) or []
    except Exception:  # noqa: BLE001 - a line is never worth the page
        return ""
    first = " ".join(str(sentences[0] if sentences else "").split())
    if len(first) > OPENING_HOOK_CHARS:
        first = first[:OPENING_HOOK_CHARS].rsplit(" ", 1)[0].rstrip(",;:-") + "\u2026"
    return first


def _hook_episodes(episodes: list[dict], summaries: dict | None = None) -> None:
    """Each row's one line (`hook`): the episode's own stored summary, else
    its own first sentence (§720), "" when it has neither. A local cache
    read per row not read in the last `CATEGORY_MEMO_SECONDS`, the first
    `EXPLORE_ALL_LIMIT` rows only; never fails the page.

    `summaries`: key -> the summary its row was read with (§740). A row
    with one needs no read; a row read without one still has its first
    sentence read."""
    summaries = summaries or {}
    read = getattr(SCRIPT_CACHE, "summary", None)
    # The store itself, not its id: an id is reused once a store is gone.
    if _HOOK_MEMO["store"] is not SCRIPT_CACHE:
        _HOOK_MEMO.update(store=SCRIPT_CACHE, lines={})
    lines = _HOOK_MEMO["lines"]
    now = time.monotonic()
    if len(lines) > 4 * CATEGORY_SCAN:
        lines.clear()
    for n, episode in enumerate(episodes):
        hook, key = "", episode.get("key") or ""
        if n < EXPLORE_ALL_LIMIT and key and summaries.get(key):
            hook = content_filter.scrub(summaries[key].strip())
        elif read is not None and n < EXPLORE_ALL_LIMIT and key:
            held = lines.get(key)
            if held is not None and now - held[1] < CATEGORY_MEMO_SECONDS:
                hook = held[0]
            else:
                try:
                    # A row read with no summary (§740) is not asked again.
                    hook = ("" if key in summaries
                            else content_filter.scrub((read(key) or "").strip()))
                except Exception:  # noqa: BLE001 - a line is never worth the page
                    hook = ""
                if not hook:
                    hook = _opening_line(key)
                lines[key] = (hook, now)
        episode["hook"] = hook


def _category_words(text: str) -> list[str]:
    return re.findall(r"[0-9a-z]+", (text or "").casefold())


@app.get("/api/categories")
async def list_categories(request: Request) -> dict:
    """Every category a listener can follow on myFAM, and the ones they do.

    The eight facets, each with the tree's first level under it, and `all`:
    every node with its path, for the picker's search ("NFL" is three levels
    down). `mine` is what this listener follows, each with how many episodes
    were made in it today. Following is kept for an account (`saved`), like
    a mix; anybody may browse."""
    _read_limit(request)
    listener = getattr(request.state, "listener", None)
    authed = bool(listener is not None and listener.is_authenticated)
    chosen = PREFS.get(listener.user_id).categories if authed else ()
    tree = topics_mod.category_tree()
    try:
        nodes = tree.nodes()
    except Exception:  # noqa: BLE001
        nodes = {}
    facets = [{"id": facet, "label": label,
               "children": [{"id": c, "label": _category_label(c)}
                            for c in _category_children(facet)]}
              for facet, label in topics_mod.TAG_LABELS.items()]
    everything = []
    for node in nodes:
        try:
            above = [a for a in reversed(tree.ancestors(node))]
        except Exception:  # noqa: BLE001
            above = []
        everything.append({"id": node, "label": _category_label(node),
                           "facet": topics_mod._root_facet(node),
                           "path": [_category_label(a) for a in above]})
    everything.sort(key=lambda n: n["label"].casefold())
    try:
        filed = await asyncio.to_thread(_todays_for, _listener(request))
    except Exception:  # noqa: BLE001 - counts are never worth a 500
        log.exception("could not file today's episodes")
        filed = []
    mine = []
    for node in chosen:
        if not _category_known(node):
            continue  # pruned from the tree since; kept, not shown
        mine.append({
            "id": node, "label": _category_label(node),
            "facet": topics_mod._root_facet(node),
            "children": [_category_label(c) for c in _category_children(node)][:4],
            "today": sum(1 for row in filed if node in row["chain"]),
        })
    return {"facets": facets, "all": everything, "mine": mine,
            "saved": authed}


class CategoryFollowRequest(BaseModel):
    """The whole followed list, in order: add, remove and reorder are one
    write, like a mix's items."""

    categories: list[str] = Field(..., max_length=prefs_mod.MAX_CATEGORIES)


@app.post("/api/categories/mine")
async def follow_categories(req: CategoryFollowRequest, request: Request) -> dict:
    """Keep the categories this listener follows. Account only - what is
    kept is what an account is for. Writes no event: following a category
    is a list to browse, never a taste signal (§229)."""
    _read_limit(request)
    user = _require_account(request)
    try:
        prefs = PREFS.save(user, categories=req.categories)
    except prefs_mod.PreferenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"categories": list(prefs.categories)}


@app.get("/api/categories/episodes")
async def category_episodes(
    request: Request,
    id: str = Query(..., min_length=1, max_length=120),
    sort: str = Query("popular", max_length=12),
    q: str = Query("", max_length=200),
) -> dict:
    """Today's episodes in one category or anything under it (§229).

    Cached only - this never causes an episode to be written; a tap plays
    what is there (`cached_only`). `sort` is `popular` (plays plus the mixes
    that follow it), `az` (by title, the catalogue's order) or `recent`
    (newest made first). `q` keeps the titles holding every word typed,
    whole or begun. Screened for the viewer (`_todays_for`).
    `subcategories` are the categories one level down that have something
    today, with how many.

    **Explore** (§691): `id=all` is every category at once (at most
    `EXPLORE_ALL_LIMIT` rows), and `sort=trending` puts the Trending
    edition's stories first, in the edition's order, then the rest by
    popularity. Every row says whether it is one of them (`trending`) and
    carries its one line (`hook`); both are new fields (`old-clients`)."""
    _read_limit(request)
    node = id.strip().lower()
    everything = node == EXPLORE_ALL
    if not everything and not _category_known(node):
        raise HTTPException(status_code=404, detail="There is no such category.")
    order = sort if sort in CATEGORY_SORTS else CATEGORY_SORTS[0]
    try:
        # Explore (`trending`) reads its wider shelf (§694); the other
        # orders are today's only, as installed clients have them.
        filed = await asyncio.to_thread(_todays_for, _listener(request),
                                        order == "trending")
    except Exception:  # noqa: BLE001 - a category page is never worth a 500
        log.exception("could not file today's episodes")
        raise HTTPException(status_code=503,
                            detail="Could not read today's episodes.")
    inside = [row for row in filed if everything or node in row["chain"]]
    subs = []
    for child in ([] if everything else _category_children(node)):
        count = sum(1 for row in inside if child in row["chain"])
        if count:
            subs.append({"id": child, "label": _category_label(child),
                         "count": count})
    wanted = _category_words(q)
    if wanted:
        # Inside a word as well as a whole one, so a half-typed "lio"
        # already finds the Lions.
        inside = [row for row in inside
                  if all(w in " ".join(_category_words(row["title"]))
                         for w in wanted)]
    if order == "az":
        inside.sort(key=lambda r: _catalog_sort_key(r["title"]))
    elif order == "recent":
        inside.sort(key=lambda r: -r["created"])
    else:
        inside.sort(key=lambda r: (-r["popularity"], -r["created"]))
    now = time.time()
    leading = _trending_keys(now)
    if order == "trending":
        # The edition's stories in its order, then the page dealt from its
        # strands, today's woven with the days before (`_explore_order`).
        inside = _explore_order(inside, "" if everything else node, leading)
    if everything:
        inside = inside[:EXPLORE_ALL_LIMIT]
    episodes = [_category_row(row, now) for row in inside]
    for episode in episodes:
        episode["trending"] = bool(episode["key"]) and episode["key"] in leading
    # What each row was read with (§740): its summary and its category, so
    # neither its line nor its picture reads the cache again.
    summaries = {row["key"]: row["summary"] for row in inside
                 if row.get("key") and row.get("summary") is not None}
    known = {(row["query"], as_minutes(row["minutes"])): (row["written"], row["key"])
             for row in inside if row.get("written") is not None and row.get("key")}
    # Off the event loop, as the other store reads here are.
    await asyncio.to_thread(_hook_episodes, episodes, summaries)
    # The numbers down a reel card's right side (the category's reel, as
    # Explore's): vibes, likes and comments, and this listener's own thumb
    # and vibe so the buttons open in the right state. A count is never
    # worth a failed page.
    try:
        pairs = [(e["query"], e["minutes"]) for e in episodes]
        counts = SOCIAL.episode_counts_many(pairs, _listener(request))
        comments = SOCIAL.comment_counts_many(pairs)
        for e, pair in zip(episodes, pairs):
            c = counts.get(pair) or {}
            e.update({"vibes": c.get("vibes", 0), "likes": c.get("likes", 0),
                      "rating": c.get("rating", 0),
                      "my_vibe": bool(c.get("vibed")),
                      "comments": comments.get(pair, 0)})
    except Exception:  # noqa: BLE001
        log.exception("could not count a category page's reactions")
    # The picture the player would draw for each (11.3 packet, the chips'
    # hero and rows), as the A to Z catalogue's rows carry it: local reads
    # only, "" when nothing is approved.
    try:
        await asyncio.to_thread(_picture_episodes, episodes, known)
    except Exception:  # noqa: BLE001 - a picture is never worth a failed page
        log.exception("could not picture a category's episodes")
    return {"id": node, "label": "All" if everything else _category_label(node),
            "facet": "" if everything else topics_mod._root_facet(node), "sort": order,
            "q": q.strip(), "subcategories": subs, "episodes": episodes}


#: How many of today's most-played episodes the sign-up screen rotates
#: through (§181, the 9.30 interface packet).
WELCOME_SAMPLES = 3

#: How far down the most-played ranking the samples look, as a multiple of
#: `WELCOME_SAMPLES`: an episode is skipped without kept audio or its own
#: picture, so the top three by plays are often not the three shown.
WELCOME_SCAN = 10


#: How long one ranking of the samples serves every request (§190): the
#: waitlist gate asks for it on each sample's audio, and the samples turn
#: over by the day, not by the second. Ten minutes since §338: a ranking
#: probes every episode heard today, and it ran on a visitor's request
#: once a minute.
WELCOME_MEMO_SECONDS = 600.0
_WELCOME_MEMO: dict = {"at": 0.0, "episodes": []}
#: One ranking at a time: visitors arriving together share it (§338).
_WELCOME_LOCK = threading.Lock()
_WELCOME_REFRESHING = threading.Event()


def _welcome_episodes() -> list[dict]:
    """The samples, ranked: see `welcome_samples`. Memoised.

    **A visitor never waits for a re-ranking** (§338). Inside
    `WELCOME_MEMO_SECONDS` the memo answers; past it, the old samples still
    answer at once and one background thread ranks again. Only a cold memo -
    the first ask after a boot - ranks on the asker's thread, and under a
    lock, so visitors arriving together share one ranking instead of each
    probing every episode heard today."""
    # Keyed on the stores too, so a swapped log (a wipe, a test) is never
    # answered from the old one.
    stores = (id(EVENTS), id(SCRIPT_CACHE))
    memo = _WELCOME_MEMO
    if memo["at"] and memo.get("stores") == stores:
        if time.monotonic() - memo["at"] >= WELCOME_MEMO_SECONDS:
            _refresh_welcome_later()
        return memo["episodes"]
    with _WELCOME_LOCK:
        memo = _WELCOME_MEMO
        if memo["at"] and memo.get("stores") == stores:
            return memo["episodes"]
        return _rank_welcome(stores)


def _refresh_welcome_later() -> None:
    """Rank the samples again on a thread of their own, once at a time."""
    if _WELCOME_REFRESHING.is_set():
        return
    _WELCOME_REFRESHING.set()

    def run() -> None:
        try:
            with _WELCOME_LOCK:
                _rank_welcome((id(EVENTS), id(SCRIPT_CACHE)))
        except Exception:  # noqa: BLE001 - the old samples keep answering
            log.exception("could not refresh the welcome samples")
        finally:
            _WELCOME_REFRESHING.clear()

    threading.Thread(target=run, name="welcome-samples", daemon=True).start()


def _rank_welcome(stores: tuple) -> list[dict]:
    """One ranking of the samples, stored in the memo. Under `_WELCOME_LOCK`."""
    now = time.monotonic()
    minutes = BROWSE_MINUTES
    try:
        ranked = topics_mod.rank_most_played(
            EVENTS, episode_info=_episode_info_probe(minutes),
            limit=WELCOME_SAMPLES * WELCOME_SCAN)
    except Exception:  # noqa: BLE001 - a sign-up page is never worth a 500
        log.exception("could not rank the welcome samples")
        ranked = []
    samples = []
    for topic in ranked:
        if not _audio_is_kept(topic.query, minutes):
            continue
        # The whole tile, as the rail draws it - title, hook and picture -
        # so the sign-up screen shows exactly what myFAM shows (10.1 packet).
        tile = topic.as_dict()
        # Only an episode with its own picture (the owner, 07/10): the
        # waitlist's front page is the product's shop window, and a line
        # drawing or a picture borrowed from its branch is not a good one.
        if not tile.get("thumb") or tile.get("thumb_borrowed"):
            continue
        samples.append({**tile, "minutes": minutes})
        if len(samples) >= WELCOME_SAMPLES:
            break
    _WELCOME_MEMO.update(at=now, episodes=samples, stores=stores)
    return samples


@app.get("/api/welcome")
async def welcome_samples(request: Request) -> dict:
    """The sign-up screen's samples: the top of "Most played episodes today".

    The same ranking as the rail (`topics.rank_most_played`, total listens in
    the last twenty-four hours), cut to `WELCOME_SAMPLES`, and only episodes
    whose **audio is kept**: the person reading this screen has no account
    yet, and a tap here must play at once and wake nothing - the guest rule
    (`_guest_play_gated`) applied before the tap rather than after it. Fewer
    than three is honest; none means the screen shows no samples at all.
    No model call, no voice, no listener id in the response. The waitlist's
    landing page shows the same three (§190), so this is open past the gate.
    """
    _read_limit(request)
    # Off the event loop (§338): a cold ranking reads the cache once per
    # episode heard today, and every other request would wait behind it.
    episodes = await asyncio.to_thread(_welcome_episodes)
    # A sample a reviewer took down is not offered on the front door (§226).
    return {"episodes": [e for e in episodes
                         if not _episode_removed("", e.get("query") or "",
                                                 e.get("minutes") or BROWSE_MINUTES)]}


#: How long one reading of the website's episodes serves every visitor (§732).
WEBSITE_EPISODES_SECONDS = 600.0
_WEBSITE_MEMO: dict = {}
_WEBSITE_LOCK = threading.Lock()


def _website_shares() -> list[dict]:
    """The shares `WEBSITE_EPISODES` names, in its order (§732).

    A link or an id is read as it stands. A title is found among the
    website's own shares, else among the kept episodes - its own title or
    the question it answers - and shared once under
    `website_episodes.SHARER`, which is what keeps it a week past its
    cache life (`rule:sent-is-kept`). Nothing kept under a title: that entry
    is left out. Local reads and at most one row written per title; never a
    model call. Memoised for `WEBSITE_EPISODES_SECONDS`."""
    now = time.time()
    raw = settings.website_episodes
    with _WEBSITE_LOCK:
        if (_WEBSITE_MEMO.get("raw") == raw
                and now - _WEBSITE_MEMO.get("at", 0.0) < WEBSITE_EPISODES_SECONDS):
            return list(_WEBSITE_MEMO["shares"])
        sharer = website_episodes_mod.SHARER
        mine = SHARES.made_by(sharer)
        out: list[dict] = []
        for entry in website_episodes_mod.entries(raw):
            share_id = website_episodes_mod.share_id_of(entry)
            found = SHARES.get(share_id) if share_id else None
            house = None
            if found is None and "/s/" not in entry:
                house, found = _website_house_share(entry, mine)
            if found is None and house is None and "/s/" not in entry:
                found = next((s for s in mine if website_episodes_mod.matches(entry, s)), None)
                if found is None and SCRIPT_CACHE is not None:
                    kept = _website_candidates(entry)
                    # Only a copy whose audio is kept: a share made to one
                    # without would leave the title off the page for good.
                    row = website_episodes_mod.best(entry, [
                        r for r in kept if _key_has_audio(r.get("key") or "")])
                    # The same question already shared by the website keeps
                    # its link and its episode: `create` would re-point it.
                    same = row and next((s for s in mine if s.get("query") == row["query"]
                                         and as_minutes(s.get("minutes")) == as_minutes(row["minutes"])), None)
                    if same:
                        found = same
                    elif row is not None:
                        try:
                            found = SHARES.create(
                                sharer, row["query"], row["minutes"], row.get("title") or "",
                                episode=cache_mod.episode_id(row["key"], row.get("sourced_at")))
                        except sharing.ShareError:
                            found = None
            if found and found.get("id") not in {s.get("id") for s in out}:
                out.append(found)
            elif not found:
                log.info("website episodes: nothing kept is %r", entry)
        # Whole and kept only, held a week and a day ahead - once per memo
        # window, not on every visit to the homepage.
        kept_out = []
        for share in out:
            if _website_kept(share):
                kept_out.append(share)
            else:
                log.warning("website episodes: %s is not fully kept; left off the page",
                            share.get("id"))
        _WEBSITE_MEMO.update(raw=raw, at=now, shares=kept_out, titled={},
                             cards={s["id"]: _website_card(s) for s in kept_out})
        return list(kept_out)


def _website_house_share(entry: str, mine: list) -> tuple:
    """`(house episode, its share)` for an entry naming one of FAM's own
    episodes (`house_episodes`, §765), else `(None, None)`.

    A title is otherwise found among whatever is kept under it, most played
    first - and anybody may ask "what is FAM" at another length and be
    written a researched episode with the same name. So a house episode is
    read by the key its own words were put under, never by title. Once
    those words are voiced the website's link names them (`SHARES.create`
    re-points the same link, so new words replace old ones on the page as
    soon as they have audio); until then it keeps the episode it already
    had, or none. Local reads and at most one row written."""
    import house_episodes

    ep = house_episodes.named(entry)
    # Computed here, not read from `KEYS`: `ensure` runs on the worker
    # (§795), so this process never recorded it, and the page went on
    # playing the link the title first found (§843).
    key = house_episodes.key_of(ep) if ep else ""
    if not key or SCRIPT_CACHE is None:
        # A model names every key (`CACHE_SEMANTIC_KEY=1`) and this process
        # never ran `ensure`: found by title.
        return None, None
    sharer = website_episodes_mod.SHARER
    had = next((s for s in mine if s.get("query") == ep.query
                and as_minutes(s.get("minutes")) == as_minutes(ep.minutes)), None)
    if not _key_has_audio(key):
        return ep, had
    try:
        episode = cache_mod.episode_id(key, SCRIPT_CACHE.sourced_at(key))
        if had and had.get("episode") == episode:
            return ep, had
        return ep, SHARES.create(sharer, ep.query, ep.minutes, ep.title, episode=episode)
    except Exception:  # noqa: BLE001 - the page keeps what it had
        log.exception("website episodes: could not share the house episode %r", ep.title)
        return ep, had


#: How many rows one title's search reads (§733).
WEBSITE_SEARCH_ROWS = 400


def _website_candidates(entry: str) -> list[dict]:
    """The kept rows a title entry might name (§733): asked of the whole
    cache by the entry's rarest words (`titled_like`), not only of the
    newest rows - production writes thousands a week, so an episode a few
    days old can be past the newest five thousand. Without the method
    (an older backend), the newest rows. Never raises."""
    words = website_episodes_mod.search_words(entry)
    try:
        like = getattr(SCRIPT_CACHE, "titled_like", None)
        if like is None:
            return SCRIPT_CACHE.recent(limit=5000)
        rows = like(words, limit=WEBSITE_SEARCH_ROWS) if words else []
        if not rows and len(words) > 1:
            # A word the kept title spells differently: any one of them
            # finds the row, and `best` judges how close it is.
            seen: dict = {}
            for word in words:
                for row in like([word], limit=WEBSITE_SEARCH_ROWS):
                    seen.setdefault(row["key"], row)
            rows = list(seen.values())
        return rows
    except Exception:  # noqa: BLE001 - the page keeps its pictures
        log.exception("website episodes: the cache could not be read")
        return []


def _key_has_audio(key: str) -> bool:
    """Whether any voice's audio is kept under this exact key. Never raises."""
    has = getattr(SCRIPT_CACHE, "has_any_audio", None)
    try:
        return bool(key and has and has(key))
    except Exception:  # noqa: BLE001 - not a candidate rather than a 500
        return False


def _website_kept(share: dict) -> bool:
    """Whether a website episode is whole and kept (§732, the owner: "an
    actual episode link that will not change or expire ... fully cached"):
    the share names its episode, the script is held and its audio is kept,
    so a tap replays it by id and never writes. Each reading holds it a
    week and a day ahead, as the sweep does every share (§612). Local reads
    and one hold; never a model call."""
    episode = share.get("episode") or ""
    if not episode or SCRIPT_CACHE is None:
        return False
    try:
        SCRIPT_CACHE.hold_episode(episode, time.time() + cache_mod.kept_pin_seconds())
        key = SCRIPT_CACHE.resolve_episode(episode)
        has = getattr(SCRIPT_CACHE, "has_any_audio", None)
        return bool(key) and bool(has and has(key))
    except Exception:  # noqa: BLE001 - left out rather than played half-kept
        log.exception("website episodes: could not check %r is kept", episode)
        return False


def _website_card(share: dict) -> dict:
    """What one website card draws (§732): its chip and its own picture,
    never a borrowed one (§621's rule for a link), else "" and the page
    draws the link's preview. Local reads only."""
    query, minutes = share.get("query") or "", as_minutes(share.get("minutes"), 1)
    category = picture = ""
    try:
        parsed = parse_episode_id(share.get("episode") or "")
        node = _episode_category(parsed[0]) if parsed else ""
        if node:
            tree = topics_mod.category_tree()
            category = (website_episodes_mod.facet_label(
                node, tree.ancestors(node), topics_mod.TAG_LABELS)
                or _category_label(node))
        found = _player_picture(query, share.get("title") or "", minutes,
                                share.get("episode") or "")
        if found and not found.get("fallback"):
            picture = found.get("url") or ""
    except Exception:  # noqa: BLE001 - a card without a chip still plays
        log.exception("website episodes: a card could not be dressed")
    return {"category": category, "picture": picture}


@app.get("/api/waitlist/episodes")
async def website_episodes(request: Request) -> dict:
    """The homepage's playable episodes (§732): each a share - its link, its
    question and episode for the player, its title, chip and picture. Open
    past the waitlist gate like everything under `/api/waitlist/`, and the
    audio is a shared episode's, which the gate already lets anybody play.
    No listener id in the response; nothing generated."""
    _read_limit(request)
    # Whole, kept episodes only (`_website_shares`): a tap never writes one.
    shares = await asyncio.to_thread(_website_shares)
    cards = _WEBSITE_MEMO.get("cards") or {}
    out = []
    for share in shares:
        # A reviewer's takedown is read on every request, not memoised.
        if _episode_removed("", share.get("query") or "", share.get("minutes") or 1):
            continue
        # The written title (§615), read once per memo window.
        titled = _WEBSITE_MEMO.setdefault("titled", {})
        if share["id"] not in titled:
            titled[share["id"]] = await _share_titled(share) or share
        share = titled[share["id"]]
        payload = sharing.landing_payload(share, url=_share_url(share["id"], request)[0])
        card = cards.get(share["id"]) or {"category": "", "picture": ""}
        out.append({
            "id": payload["id"], "title": payload["title"], "question": payload["question"],
            "minutes": payload["minutes"], "episode": payload["episode"], "url": payload["url"],
            "path": f"/s/{share['id']}", "join": payload["join"],
            "preview": f"/api/share/{quote(share['id'])}/preview.jpg",
            **card})
    return {"episodes": out}


@app.get("/api/explorenew")
async def explore_new(request: Request, interests: str = Query("", max_length=200)):
    """Explore New: episodes adjacent to a taste rather than inside it.

    This is `rank_might_like`, which has been written and tested since myFAM
    was built and shown nowhere since its shelf was removed - the only signal
    in the app that offers anything outside an established taste. Giving it a
    surface of its own is what makes it worth keeping.
    """
    _read_limit(request)
    user = _listener(request)
    body = topics_mod.build_explore_new(
        EVENTS, user, interests=_interests_for(request, interests)
    )
    thumbnails_mod.spread(body.get("topics") or [])
    if user and _remembers(request):
        EVENTS.record_impressions(user, [("explore_new", t["id"]) for t in body["topics"]])
    body["algo"] = EVENTS.algo_stamp()
    return body


class EventRequest(BaseModel):
    kind: str = Field(..., max_length=16)
    topic_id: str = Field("", max_length=64)
    text: str = Field("", max_length=300)
    #: The follow-up predicted for the finished episode, so Go Deeper can offer it
    #: back later without a second lookup.
    thread: str = Field("", max_length=200)
    #: The episode's length and its id (`X-FAM-Episode`, §173), so the event
    #: is filed under the category of the episode that was actually heard
    #: (§209). Both optional: an older client sends neither, and its events
    #: are looked up at the browse length as they always were.
    minutes: Minutes = Field(0, ge=0, le=10)
    episode: str = Field("", max_length=80)


#: How close in a long list (Explore, the A to Z catalogue, search's rows)
#: one picture may come again: about two screens of rows (12.2).
LIST_PICTURE_WINDOW = 12


def _spread_pictures(sections: list, taken=()) -> None:
    """No picture twice on one screen (12.2, `thumbnails.spread`): every
    tile a page of rails draws - each section's, and a View more's
    continent groups - in the order it draws them. `taken` are pictures
    the screen already shows from elsewhere (View more's head)."""
    tiles = []
    for section in sections or ():
        tiles.extend(section.get("topics") or ())
        for group in section.get("groups") or ():
            tiles.extend(group.get("topics") or ())
    thumbnails_mod.spread(tiles, taken=taken)


#: At most this many pictures a client may say its screen already shows.
MAX_TAKEN_PICTURES = 40


def _taken_pictures(raw: str) -> tuple:
    """`taken` as picture rows: what View more's head already shows, which
    the client holds and sends (§742). A row name only, never anything
    else read from it."""
    return tuple(r.strip() for r in (raw or "").split(",")
                 if r.strip())[:MAX_TAKEN_PICTURES]


def _draw_guest_myfam(user: str, minutes: int) -> dict:
    """A guest's myFAM: the bank on every rail (see `myfam`). Synchronous, so
    the endpoint draws it in a worker thread (§548)."""
    SOCIAL.seen(user)
    feed = topics_mod.guest_feed()
    for section in feed["sections"]:
        _mark_guest_tiles(section["topics"], minutes)
    _spread_pictures(feed["sections"])
    feed["minutes"] = minutes
    feed["algo"] = EVENTS.algo_stamp()
    return feed


def _draw_myfam(request: Request, user: str, minutes: int, interests: str,
                remembers: bool, shelves: bool = False) -> dict:
    """An account's myFAM, ranked and marked (see `myfam`). Synchronous and
    awaits nothing, so the endpoint draws it in a worker thread (§548); it
    reads the request's headers and nothing that needs the event loop."""
    # One batch reader behind all three probes (§548): the rankers prime it
    # with the tiles they are about to ask about, so a draw is a handful of
    # cache statements rather than one per candidate.
    shared = _FeedProbe(minutes)
    written = _written_probe(minutes, shared)
    place = _place_for(request)
    circle = _listening_shown(SOCIAL.circle_of(user))
    # What Made for you showed before today and they never played (§747).
    today = _day_start()
    passed = (EVENTS.passed_over(user, "from_history", before=today,
                                 since=today - topics_mod.PASSED_OVER_DAYS * 86400.0)
              if remembers else set())
    feed = topics_mod.build_feed(
        EVENTS, user, interests=_interests_for(request, interests),
        circle=circle, written=written,
        written_at=_written_at_probe(minutes, shared),
        episode_info=_episode_info_probe(minutes, shared),
        authored=_authored_by_circle(circle),
        place=place.words, place_name=place.label,
        has_account=_has_account(request),
        country=_country_for(request, place), shelves=shelves, passed=passed)
    ask = feed.get("follow_ask") or {}
    if ask and content_filter.scrub(ask.get("topic", "")) != ask.get("topic"):
        feed["follow_ask"] = {}
    # Every tile says whether it would replay or generate, the same way the
    # "view more" screen already did. A listener browsing is choosing between
    # things to hear, and "this one starts instantly" is a real difference
    # between two of them - and it is free to say, because the ranking asked
    # the same question a moment ago and this is the memoised answer.
    for section in feed["sections"]:
        section["topics"] = _drop_removed(user, section["topics"], minutes)
        for topic in section["topics"]:
            topic["cached"] = written(topic.get("query", ""))
    # A followed topic's row with nothing left in it is not a row (§716).
    feed["sections"] = [s for s in feed["sections"]
                        if s["topics"] or not s.get("shelf")]
    for section in feed["sections"]:
        _name_written_tiles(section["topics"], minutes)
    _spread_pictures(feed["sections"])
    feed["friend_faces"] = _mark_friends_listened(
        user, [t for sec in feed["sections"] for t in sec["topics"]])
    feed["minutes"] = minutes
    # Logged here rather than inside build_feed, which stays a pure function of
    # the log - the whole ranking design is "computed on read, never stored",
    # and a ranker that writes cannot be tested by calling it. The impression
    # is a fact about this *request*, so it belongs at the request boundary.
    SOCIAL.seen(user)
    if remembers:
        EVENTS.record_impressions(
            user,
            [(section["key"], topic["id"])
             for section in feed["sections"] for topic in section["topics"]],
        )
    feed["algo"] = EVENTS.algo_stamp()

    return feed


@app.get("/api/myfam")
async def myfam(request: Request, interests: str = Query("", max_length=200),
                minutes: Minutes = Query(DEFAULT_MINUTES, ge=1, le=10),
                shelves: bool = Query(False, description="Also send a row per "
                                      "followed topic (§713)")):
    """The four myFAM rails, ranked for this listener.

    **Costs no model call and cannot cause one.** Both inventories are already
    built - the evergreen bank is fixed, and the live story pool was composed
    in the background by whichever request found it stale - so this reads,
    ranks and returns. That is what "zero queue" means here: not that the page
    is fast, but that there is no path from opening it to generating anything.

    A listener with no history gets the **startup set** on the first rail -
    one time-anchored question per facet, ordered by what FAM's listeners
    actually play - with the rails that would have to invent something
    (friends, what went past you) honestly empty rather than filled with
    fakes. `taste_source` says which of the two ordered the first rail. See
    `startup.py`.

    `minutes` is accepted and ignored: every myFAM episode is
    `BROWSE_MINUTES` long (§147), and only searchFAM offers a length. It
    matters because whether a tile's script is already written depends on the
    length it would be written at.
    """
    # A cheap read: ranking a fixed inventory costs no model call, so it takes
    # the reader's limit rather than the generation one.
    _read_limit(request)
    user = _listener(request)
    minutes = BROWSE_MINUTES

    # **A guest is shown the evergreen bank on every rail, and nothing on this
    # path may cost anything** (at the owner's direction). So none of what
    # follows runs for one: no story sweep, no vocabulary growth, no prefetch
    # cycle - the last of those spends a model call per warmed brief - and no
    # impressions, which a guest does not keep anyway. A tap on one of these
    # tiles plays kept audio or asks for an account; see `_guest_play_gated`.
    if not _has_account(request):
        # Off the event loop like an account's draw below (§548).
        return await asyncio.to_thread(_draw_guest_myfam, user, minutes)

    # One refresh serves every listener, so this is scheduled rather than
    # awaited: myFAM renders from whatever the shared pool holds and stays
    # instant. The browse surfaces are the one place CLAUDE.md says the wait
    # must be zero, and a news sweep is not worth spending it on - the rails
    # fall back to the bank on a cold first load and are full on the next.
    # The vocabulary keeps growing, on the same shape as the story sweep
    # beside it: scheduled, never awaited, at most once every two hours for
    # the whole deployment (§157). Without this the tree would be whatever it
    # was at boot, and a process that has been up for a week would be
    # ranking on a week-old vocabulary while the log filled with subjects it
    # cannot name.
    if categories_mod.is_stale() and worker_role.runs_here("grow_categories"):
        asyncio.create_task(_grow_categories())
    # Somebody is looking (§191): the sports sweep spends only on demand,
    # and the first look after a quiet spell starts a sweep now rather than
    # waiting for the next tick.
    woke = stories_mod.note_demand()
    if stories_mod.is_stale() or woke:
        # Through the same wrapper the boot sweep uses. A bare `create_task`
        # drops its exception into a log line nobody reads, and this one runs
        # on every page load - so a provider that raises would stop the pool
        # refreshing for the life of the process with the page still looking
        # normal.
        asyncio.create_task(_warm_stories())

    # **Drawn off the event loop** (§548). Ranking is a few hundred
    # milliseconds of reads and arithmetic with nothing to await, and on the
    # loop it held up every other request on this worker - a launch's
    # client-status, health and auth waited for somebody else's page. In a
    # worker thread it costs this request what it always did and nobody else
    # anything: every store keeps a connection per thread (`_conn`), and the
    # shared memos it touches are written whole or under a lock.
    feed = await asyncio.to_thread(_draw_myfam, request, user, minutes,
                                   interests, _remembers(request), shelves)

    # Guess what this listener might tap, and pay for the *understanding* of it
    # now rather than when they are waiting (PROBLEMS.md §105).
    #
    # Scheduled, never awaited, for the same reason as the story sweep above:
    # this page is the one place CLAUDE.md says the wait must be zero, and a
    # page that waited for speculation would have spent the latency the
    # speculation was buying. It refuses itself cheaply - off, no prefetcher,
    # or this listener warmed recently - so calling it on every draw is a
    # dictionary lookup in the ordinary case.
    #
    # `minutes` is passed because it is part of the key. The browse length is
    # this header's own control, so warming at the interface default would
    # produce briefs nobody ever looks up for any listener who changed it.
    #
    # And the page itself, so the feed source warms what was just shown
    # rather than drawing it a second time on the loop (§548).
    prefetch.schedule_cycle(user, minutes, feed)
    return feed


@app.post("/api/event")
async def record_event(req: EventRequest, request: Request):
    """Log one interaction. Playback never depends on this succeeding."""
    _read_limit(request)
    # The bank, the first-run catalogue, the live story pool, and failing all
    # three the words of the question. The catalogue is the case worth naming:
    # an interest carries its own tags, which is the whole point of it -
    # "Formula 1" is not something the eight pickable facets can say, and this
    # is how it reaches the ranker without anybody being shown a tag name.
    #
    # A guest's is accepted and dropped - `ok` with `remembered: false`, never
    # an error, because a client firing events on a timer must not read a
    # guest session as a broken server (§127).
    if not _remembers(request):
        return {"ok": True, "remembered": False}
    tags = _event_tags(req.topic_id, req.text, req.minutes or BROWSE_MINUTES,
                       req.episode)
    EVENTS.record(
        topics_mod.Event(_listener(request), req.kind, req.topic_id, req.text, tags,
                         thread=req.thread)
    )
    SOCIAL.seen(_listener(request))
    return {"ok": True, "remembered": True}


class PersonRequest(BaseModel):
    name: str = Field("", max_length=social_mod.MAX_NAME)
    handle: str = Field("", max_length=social_mod.MAX_HANDLE + 1)
    #: A `data:image/...` URL the client already downscaled, or "" to remove
    #: the picture. `None` means "leave it as it is" - see `set_me`. The cap
    #: is the one in `social.MAX_AVATAR`, repeated here so an oversized body
    #: is refused at the edge rather than after a database round trip.
    avatar: Optional[str] = Field(None, max_length=social_mod.MAX_AVATAR)


class EchoRequest(BaseModel):
    query: str = Field(..., max_length=300)
    title: str = Field("", max_length=200)
    minutes: Minutes = Field(DEFAULT_MINUTES, ge=1, le=10)
    thread: str = Field("", max_length=200)
    #: What the person vibing it says about it (10.5 packet #9), shown with
    #: the episode when it plays as a story. Optional; cut to
    #: `social.MAX_CAPTION` rather than refused, since a client may not know
    #: the limit.
    caption: str = Field("", max_length=1000)
    #: The story's layout (10.6 packet #2): picture frame and size, the
    #: caption's face, size and place, stickers. Clamped in
    #: `social.clean_style`; omitted for a plain vibe.
    #: Omitted (None) by an installed client that predates the editor, which
    #: keeps the row's layout, tags and audience as they are.
    style: Optional[dict] = None
    #: People tagged with @, by handle, and where each tag sits.
    tags: Optional[list[dict]] = Field(None, max_length=social_mod.MAX_TAGS)
    #: "" for everybody who follows, "close" for close friends only.
    audience: Optional[str] = Field(None, max_length=10)
    #: The sentence of the episode the poster picked (§547), shown across
    #: the post's picture; "" takes it off. Omitted (None) keeps the row's,
    #: so an installed client - or a re-vibe that picked nothing - never
    #: wipes it. Cut to `social.MAX_LINE`, never refused.
    line: Optional[str] = Field(None, max_length=2000)
    #: Where that sentence starts in the audio, in seconds.
    line_at: Optional[float] = Field(None, ge=0, le=3600)
    #: Which episode (§612): `X-FAM-Episode`, so the vibe replays it.
    episode: str = Field("", max_length=80)


async def _check_photo(request: Request, user: str, data_url: Optional[str],
                       before: str = "") -> None:
    """Refuse a picture strangers would see if the photo check says no
    (image_check.py, §224). Nothing to check when there is no picture or it
    is the one already kept; a check that cannot run lets it through."""
    if not data_url or data_url == before:
        return
    if image_check.split_data_url(data_url) is None:
        raise HTTPException(status_code=400, detail=image_check.UNREADABLE)
    # A paid model call: paced like one (`limit-episodes`) - and only when
    # one will actually be made.
    if image_check.will_call():
        # And only for an account (§620). `/api/me` takes a guest's name, and
        # a guest is a session anybody mints by sending no cookie: each such
        # request had a fresh bucket, so the pace below never refused one and
        # a stranger could have pictures checked on FAM's bill without end.
        # As with audio, a guest is turned away before the money is spent.
        if not _has_account(request):
            raise HTTPException(status_code=401, detail=ACCOUNT_REQUIRED)
        _rate_limit(request)
    usage = metering.Usage()
    verdict = await image_check.check(data_url, usage=usage)
    # Whatever the verdict, a call that was made was paid for (`metering`).
    if usage.model_calls and user:
        _record_usage(user, usage, surface="photo_check")
    if not verdict.allowed:
        raise HTTPException(status_code=400, detail=image_check.REFUSED)


@app.post("/api/me")
async def set_me(req: PersonRequest, request: Request):
    """Name, handle and picture for this device. Not an account - see
    /api/profile.

    `avatar` is omitted to leave the current one alone and sent as "" to take
    it off, which are different requests: a client that simply never sends the
    field must not silently delete a picture somebody chose.
    """
    _read_limit(request)
    user = _listener(request)
    # Suspended: nothing new that strangers read, a name or a face included.
    _require_can_post(user)
    # The cheap checks first, so a bad handle never pays for a photo check.
    try:
        handle = social_mod.clean_handle(req.handle)
        if SOCIAL.user_by_handle(handle) not in ("", user):
            raise social_mod.SocialError(f"@{handle} is taken.")
        if not " ".join(str(req.name or "").split()):
            raise social_mod.SocialError("Give yourself a name.")
        if req.avatar:
            social_mod.clean_avatar(req.avatar)
    except social_mod.SocialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await _check_photo(request, user, req.avatar,
                       before=SOCIAL.person(user).get("avatar") or "")
    try:
        return SOCIAL.set_person(user, req.name, req.handle,
                                 avatar=req.avatar)
    except social_mod.SocialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/echo")
async def post_echo(req: EchoRequest, request: Request):
    """Push a finished episode to the people who follow this listener.

    Costs nothing to generate: an echo is a row pointing at a query whose
    script already exists, which is exactly why the social layer is cheap.
    """
    _read_limit(request)
    user = _listener(request)
    _require_can_post(user)
    audience = None
    if req.audience is not None:
        audience = req.audience if req.audience in social_mod.AUDIENCES else ""
    if audience == "close" and not _has_account(request):
        raise HTTPException(status_code=401, detail="Close friends need an account.")
    tags = (_resolve_tags(user, req.tags, audience or "")
            if req.tags is not None else None)
    # Only somebody newly tagged hears about it: posting the same story
    # again is not a second invitation.
    told = SOCIAL.tagged_in(user, req.query, req.minutes) if tags else set()
    try:
        echo = SOCIAL.echo(user, req.query, req.title, req.minutes, req.thread,
                           caption=req.caption, style=req.style, tags=tags,
                           audience=audience, line=req.line, line_at=req.line_at,
                           episode=_shared_episode(req.query, req.minutes,
                                                   req.episode, user))
    except social_mod.SocialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # Somebody tagged hears about it the way a share arrives: one message,
    # the episode in it (10.6 packet #2). Only accounts message.
    fresh = [t for t in (tags or []) if t["user_id"] not in told]
    if fresh and _has_account(request):
        _tell_tagged(user, fresh, req)
    # Showing somebody an episode is a statement about taste, and until this
    # line the ranker never heard about it. Recorded after the row is written,
    # so a failed vibe does not teach the feed anything happened - and, like
    # every other write to this log, it can be lost without costing the action
    # the listener actually took. An account's only, like every other write
    # to it (§127): a guest's vibe is still posted, and still not remembered.
    if _remembers(request):
        EVENTS.record(topics_mod.Event(
            user, "vibe", "", req.query, topics_mod.tags_for_text(req.query)))
    # Vibed while it plays: finished and kept even if they leave (§614).
    live_keep.hold(req.query, req.minutes)
    return echo.as_dict()


def _resolve_tags(user: str, tags: list[dict], audience: str) -> list[dict]:
    """Handles typed after @, as people this listener may tag.

    Only somebody in their graph - followed or following - since a tag sends
    them a message; and on a close-friends story only a close friend, or the
    tag would tell somebody about a story they cannot see.
    """
    if not user or not tags:
        return []
    graph = {p["handle"]: p["user_id"]
             for p in SOCIAL.following(user) + SOCIAL.followers(user)
             if p.get("handle")}
    close = set(SOCIAL.close_friends(user)) if audience == "close" else None
    # Nobody still on the waitlist: a tag draws a handle on other people's
    # screens, and waitlisted accounts are kept out of discovery.
    waiting = (WAITLIST.waitlisted_among(graph.values())
               if settings.waitlist else set())
    out = []
    for tag in tags[:social_mod.MAX_TAGS]:
        handle = str((tag or {}).get("handle") or "").strip().lstrip("@").lower()
        uid = graph.get(handle)
        if not uid or uid in waiting or (close is not None and uid not in close):
            continue
        out.append({"user_id": uid, "x": tag.get("x"), "y": tag.get("y")})
    return out


def _tell_tagged(user: str, tags: list[dict], req: "EchoRequest") -> None:
    waiting = (WAITLIST.waitlisted_among([user] + [t["user_id"] for t in tags])
               if settings.waitlist else set())
    if user in waiting:
        return
    for tag in tags:
        if tag["user_id"] in waiting:
            continue
        try:
            MESSAGES.send(user, tag["user_id"], kind="episode",
                          text="Tagged you in their VIBE!", query=req.query,
                          minutes=req.minutes, title=req.title)
        except messages_mod.MessageError:
            log.exception("could not tell somebody they were tagged")


@app.delete("/api/vibe/story/{echo_id}")
async def remove_from_story(echo_id: int, request: Request) -> dict:
    """Take one of your own vibes off your story (10.6 packet #1).

    Only the poster's: matched on the id *and* this listener. The vibe stays
    on their profile - it is the story that comes down.
    """
    _read_limit(request)
    return {"ok": SOCIAL.unstory(_listener(request), echo_id)}


class NoteRequest(BaseModel):
    """A story with no episode (§297): words on a background, and stickers."""
    #: Cut to `social.MAX_NOTE` rather than refused, like a caption.
    text: str = Field("", max_length=2000)
    #: The background's name, the text's face, size and place, stickers -
    #: clamped in `social.clean_note_style`.
    style: Optional[dict] = None


@app.post("/api/story/note")
async def post_note(req: NoteRequest, request: Request) -> dict:
    """Put your own words on your story, with no episode (the Birthday
    packet, §297). An account's only: a story is drawn on the faces row,
    which only accounts have, and what is kept takes an account."""
    _read_limit(request)
    user = _require_account(request)
    _require_can_post(user)
    try:
        return SOCIAL.add_note(user, req.text, req.style)
    except social_mod.SocialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class StoryViewRequest(BaseModel):
    kind: str = Field(..., pattern="^(vibe|note)$")
    id: int = Field(..., ge=1)


@app.post("/api/story/view")
async def story_view(req: StoryViewRequest, request: Request) -> dict:
    """This listener has watched one item of somebody's story (§803, the
    owner 12.7: "Add a way to see who has viewed my story"). Sent by the
    story viewer as each item is drawn. Counted once per person per item,
    and only for somebody who may see it - the same test as a like on a
    vibe - so a view can never be claimed on a story the viewer was not
    shown. A guest is never logged (`rule:account-gates-kept`)."""
    _read_limit(request)
    user = _require_account(request)
    if req.kind == "vibe":
        _visible_vibe(request, req.id)
    else:
        owner = SOCIAL.story_owner("note", req.id)
        if owner and owner != user and (
                not _reachable(user, owner) or MODERATION.is_apart(user, owner)
                or MODERATION.is_suspended(owner) or not _follows(user, owner)):
            owner = ""
        if not owner:
            raise HTTPException(status_code=404, detail="That story is not here any more.")
    return {"counted": SOCIAL.view_story(user, req.kind, req.id)}


@app.get("/api/story/viewers")
async def story_viewers(request: Request,
                        kind: str = Query(..., pattern="^(vibe|note)$"),
                        id: int = Query(..., ge=1)) -> dict:
    """Who has watched one item of your own story (§803), most recent
    first, by name, handle and picture - never an id. Only the poster may
    ask: anybody else gets the answer for a story that is not there. People
    you have blocked or who blocked you are left out."""
    _read_limit(request)
    user = _require_account(request)
    viewers = SOCIAL.story_viewers(user, kind, id, exclude=MODERATION.apart(user))
    if viewers is None:
        raise HTTPException(status_code=404, detail="That story is not here any more.")
    return {"viewers": viewers, "count": len(viewers)}


@app.get("/api/story/episode-viewers")
async def story_episode_viewers(request: Request,
                                q: str = Query("", max_length=300),
                                minutes: Minutes = Query(0, ge=0, le=10)) -> dict:
    """Who has watched your vibe of the episode playing (§806): the
    player's "Seen by". `vibe` is your vibe's id, 0 when you have not vibed
    it - and then nobody is listed. Asked on every play, so a guest gets the
    empty answer rather than a 401; like `/api/story/viewers`, only your
    own vibe is ever read, and people you are apart from are left out."""
    _read_limit(request)
    empty = {"vibe": 0, "viewers": [], "count": 0}
    if not _has_account(request) or not (q or "").strip():
        return empty
    user = _listener(request)
    vid = SOCIAL.vibe_id(user, q, minutes)
    if not vid:
        return empty
    viewers = SOCIAL.story_viewers(user, "vibe", vid, exclude=MODERATION.apart(user)) or []
    return {"vibe": vid, "viewers": viewers, "count": len(viewers)}


@app.delete("/api/story/note/{note_id}")
async def delete_note(note_id: int, request: Request) -> dict:
    """Take one of your own notes off your story. A note is only a story, so
    taking it down deletes it."""
    _read_limit(request)
    # `remove_note` reads an empty id as a moderator taking it down for
    # everybody (§620): a request whose session could not be minted has an
    # empty id, so it is refused here rather than handed that meaning.
    return {"ok": SOCIAL.remove_note(note_id, _require_listener(request))}


class CloseFriendRequest(BaseModel):
    user_id: str = Field(..., max_length=64)
    on: bool = True


@app.get("/api/close-friends")
async def close_friends(request: Request) -> dict:
    """The people a "Close Friends" story can go to, and who is on the list.

    Everybody in this listener's graph, close friends first. Settings draws
    it; the list is theirs and is never shown to anybody on it.
    """
    _read_limit(request)
    user = _require_account(request)
    chosen = SOCIAL.close_friends(user)
    people, seen = [], set()
    for person in SOCIAL.friends(user) + SOCIAL.following(user) + SOCIAL.followers(user):
        uid = person.get("user_id") or ""
        if uid and uid not in seen:
            seen.add(uid)
            people.append({"user_id": uid, "name": person.get("name") or "",
                           "handle": person.get("handle") or "",
                           "avatar": person.get("avatar") or "",
                           "close": uid in chosen})
    people.sort(key=lambda p: (not p["close"], (p["name"] or p["handle"]).lower()))
    return {"people": people, "count": len(chosen)}


@app.post("/api/close-friends")
async def set_close_friend(req: CloseFriendRequest, request: Request) -> dict:
    _read_limit(request)
    user = _require_account(request)
    graph = {p["user_id"] for p in SOCIAL.following(user) + SOCIAL.followers(user)}
    if req.on and req.user_id not in graph:
        raise HTTPException(status_code=404, detail="Pick somebody you follow.")
    try:
        SOCIAL.set_close_friend(user, req.user_id, req.on)
    except social_mod.SocialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "close": req.on, "count": len(SOCIAL.close_friends(user))}


@app.delete("/api/echo")
async def delete_echo(request: Request, q: str = Query("", max_length=300),
                      minutes: Minutes = Query(DEFAULT_MINUTES, ge=1, le=10)):
    _read_limit(request)
    user = _listener(request)
    ok = SOCIAL.unecho(user, q, minutes)
    # A vibe taken back leaves its folder too, or the folder counts a ghost.
    if ok:
        try:
            SAVED.file_vibe(user, q, minutes, "")
        except Exception:  # noqa: BLE001 - the vibe is gone either way
            log.exception("could not unfile a vibe taken back")
    return {"ok": ok}


# --- vibe -----------------------------------------------------------------
#
# "Vibe" is the product name for what this codebase calls an echo. The rename
# is a rename in the interface and an *alias* on the server: `/api/echo` and
# `/api/vibe` are the same handler under two paths, and `social.py` still says
# echo throughout.
#
# Two paths rather than one because a client in the field - a phone that has
# not updated - is still calling the old one, and a rename that breaks it
# turns a copy change into an outage. Two names for one row is a cost of
# exactly zero; a second table would not be.
@app.post("/api/vibe")
async def post_vibe(req: EchoRequest, request: Request):
    """Vibe an episode. The same act as `/api/echo`, under its product name."""
    return await post_echo(req, request)


@app.delete("/api/vibe")
async def delete_vibe(request: Request, q: str = Query("", max_length=300),
                      minutes: Minutes = Query(DEFAULT_MINUTES, ge=1, le=10)):
    """Take a vibe back. The same act as `DELETE /api/echo`."""
    return await delete_echo(request, q, minutes)


# --- a vibe as a post (§547) -----------------------------------------------
#
# The owner's "Vibes as Posts" (option C, "Compact Trio"): a vibe tapped on
# your own YourFAM grid or a friend's opens as a post - the day it was
# vibed, the line the poster picked over the picture, a player under it, a
# like count, the friends who heard it, and replies under it.
#
# Who may see a post is exactly who may see the vibe: its owner, or somebody
# who could open the owner's profile (`/api/person`'s rules - reachable, not
# blocked either way, not suspended) and is not kept out of a close-friends
# vibe. A reply is a comment filed under the vibe (`comments.echo_id`), so
# reading it, liking it, reporting it and deleting it are the comment code
# (§203) - and a reply is public to that audience, which is what makes it a
# post's reply rather than a message.
def _vibe_post_owner(request: Request, handle: str) -> str:
    """Whose vibes these are: the listener's own with no handle, else the
    person the handle names if this listener may open their profile."""
    me = _listener(request)
    if not handle.strip():
        return me
    target = _person_by_handle(handle)
    if not target:
        return ""
    if target == me:
        return me
    if not _reachable(me, target) or MODERATION.is_apart(me, target) \
            or MODERATION.is_suspended(target) or not _follows(me, target):
        return ""
    return target


def _visible_vibe(request: Request, echo_id: int) -> dict:
    """The vibe behind a like or a reply, if this listener may see it - else
    404, the same answer as for a vibe that is not there."""
    me = _listener(request)
    row = SOCIAL.echo_row(echo_id)
    if row and row["user_id"] != me:
        owner = row["user_id"]
        if (not _reachable(me, owner) or MODERATION.is_apart(me, owner)
                or MODERATION.is_suspended(owner) or not _follows(me, owner)
                or (row.get("audience") and me not in SOCIAL.close_friends(owner))):
            row = None
    if not row:
        raise HTTPException(status_code=404, detail="That vibe is not here any more.")
    return row


@app.get("/api/vibe/posts")
async def vibe_posts(request: Request,
                     handle: str = Query("", max_length=social_mod.MAX_HANDLE + 1),
                     before: float = Query(0.0, ge=0),
                     limit: int = Query(12, ge=1, le=30)) -> dict:
    """Somebody's vibes as posts (§547), newest first; no handle is your own.

    Each post: the vibe (`id`, question, title, length, `at` - the moment it
    was vibed, which the post shows), its caption, its `line` (`text` and
    `at` in seconds, or null), the picture the player draws, its likes and
    whether you liked it, how many replies and the one shown under it, and
    `heard` - which of your friends heard the episode, the player's faces
    (§543) with the same caution: a friend's own search counts only if their
    searches are public. No ids of people anywhere (`listener-id-server`).
    """
    _read_limit(request)
    me = _listener(request)
    owner = _vibe_post_owner(request, handle)
    if not owner:
        raise HTTPException(status_code=404, detail="No listener by that handle.")
    hidden = {int(c) for c in MODERATION.reported_by(me, "comment") if c.isdigit()}
    posts = SOCIAL.vibe_posts(owner, viewer=me, limit=limit + 1, before=before,
                              exclude_users=MODERATION.apart(me), exclude_ids=hidden)
    more = len(posts) > limit
    posts = posts[:limit]
    for post in posts:
        post["thumb"] = _picture_url(post["query"], post["title"], post["minutes"])
        post["logos"] = _episode_logos(post["query"], post["title"], post["minutes"])
        post["topic"] = _topic_label(post["query"], post["title"])
    faces: list[dict] = []
    if me and _has_account(request) and posts:
        tiles = [{"id": str(p["id"]), "query": p["query"]} for p in posts]
        faces = _mark_friends_listened(me, tiles, public_searches_only=True)
        for post, tile in zip(posts, tiles):
            shown = [faces[i] for i in tile.get("friends_faces", []) if i < len(faces)]
            post["heard"] = {"count": int(tile.get("friends_listened") or 0),
                             "faces": shown[:3]}
    for post in posts:
        post.setdefault("heard", {"count": 0, "faces": []})
    person = SOCIAL.person(owner)
    return {"person": {"name": person["name"], "handle": person["handle"],
                       "avatar": person["avatar"],
                       "explicit": person.get("explicit", False)},
            "mine": owner == me, "posts": posts, "more": more}


class VibeLikeRequest(BaseModel):
    on: bool = True


@app.post("/api/vibe/{echo_id}/like")
async def like_vibe_post(echo_id: int, req: VibeLikeRequest, request: Request) -> dict:
    """Like a vibe's post, or take the like back (§547). An account's: a
    like is kept, and kept things take one (`account-gates-kept`)."""
    _read_limit(request)
    user = _require_account(request)
    _visible_vibe(request, echo_id)
    try:
        return SOCIAL.like_vibe(user, echo_id, on=req.on)
    except social_mod.SocialError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/vibe/{echo_id}/replies")
async def vibe_replies(echo_id: int, request: Request) -> dict:
    """A vibe's replies (§547): most liked first, each with its answers -
    the comments sheet's shape, minus the blocked and the reported."""
    _read_limit(request)
    viewer = _listener(request)
    row = _visible_vibe(request, echo_id)
    hidden = {int(c) for c in MODERATION.reported_by(viewer, "comment") if c.isdigit()}
    rows = SOCIAL.comments(row["query"], row["minutes"], viewer=viewer, echo_id=echo_id,
                           exclude_users=MODERATION.apart(viewer), exclude_ids=hidden)
    return {"replies": rows, "count": sum(1 + len(c.get("replies") or []) for c in rows),
            "mine": row["user_id"] == viewer}


class VibeReplyRequest(BaseModel):
    #: Cut to `social.MAX_COMMENT` rather than refused.
    text: str = Field(..., max_length=2000)
    #: The reply this answers, or 0 for a new one.
    parent_id: int = Field(0, ge=0)


@app.post("/api/vibe/{echo_id}/replies")
async def post_vibe_reply(echo_id: int, req: VibeReplyRequest, request: Request) -> dict:
    """Reply under a vibe (§547). An account's, not a suspended one's."""
    _read_limit(request)
    user = _require_account(request)
    _require_can_post(user)
    row = _visible_vibe(request, echo_id)
    try:
        return SOCIAL.add_comment(user, row["query"], row["minutes"], req.text,
                                  parent_id=req.parent_id, echo_id=echo_id)
    except social_mod.SocialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _vibe_reply(request: Request, comment_id: int, own_ok: bool = False) -> dict:
    """A reply under a vibe this listener may see, else 404. `own_ok`: the
    reply's author may reach their own words even if the vibe has since
    gone out of their sight (blocked, off a close-friends list) - to delete
    them."""
    found = SOCIAL.comment(comment_id)
    if not found or not found.get("echo_id"):
        raise HTTPException(status_code=404, detail="That reply is not here any more.")
    if own_ok and found.get("user_id") == _listener(request):
        return found
    try:
        _visible_vibe(request, found["echo_id"])
    except HTTPException:
        raise HTTPException(status_code=404, detail="That reply is not here any more.") from None
    return found


# A vibe's replies have their own paths (§547) rather than Explore's
# `/api/comments/...`, which the app no longer reaches (§499) and which stay
# for installed clients (`old-clients`).
@app.post("/api/vibe/replies/{comment_id}/like")
async def like_vibe_reply(comment_id: int, req: VibeLikeRequest,
                          request: Request) -> dict:
    _read_limit(request)
    user = _require_account(request)
    _vibe_reply(request, comment_id)
    try:
        return SOCIAL.like_comment(user, comment_id, on=req.on)
    except social_mod.SocialError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete("/api/vibe/replies/{comment_id}")
async def delete_vibe_reply(comment_id: int, request: Request) -> dict:
    """Your own reply, or any reply on your own vibe."""
    _read_limit(request)
    _vibe_reply(request, comment_id, own_ok=True)
    return {"ok": SOCIAL.delete_comment(_listener(request), comment_id)}


# --- comments (10.5 packet #8) ---------------------------------------------
#
# Explore's comments sheet. A comment is about an episode - `(query,
# minutes)`, the same pair a vibe and a thumb are keyed on - so everybody who
# hears that episode reads the one thread. Reading is open to anyone who can
# hear the episode; writing is kept, so it takes an account
# (`account-gates-kept`), and the 401 is what opens the sign-up screen.
class CommentRequest(BaseModel):
    query: str = Field(..., max_length=300)
    minutes: Minutes = Field(DEFAULT_MINUTES, ge=1, le=10)
    #: Cut to `social.MAX_COMMENT` rather than refused.
    text: str = Field(..., max_length=2000)
    #: The comment this answers, or 0 for a new one.
    parent_id: int = Field(0, ge=0)


class CommentLikeRequest(BaseModel):
    on: bool = True


@app.get("/api/comments")
async def episode_comments(request: Request, q: str = Query("", max_length=300),
                           minutes: Minutes = Query(DEFAULT_MINUTES, ge=1, le=10)) -> dict:
    """An episode's comments, most liked first, each with its replies."""
    _read_limit(request)
    viewer = _listener(request)
    # Nobody blocked either way or suspended, and nothing this listener
    # reported (`moderation.py`); a hidden comment takes its replies with it.
    hidden = {int(c) for c in MODERATION.reported_by(viewer, "comment") if c.isdigit()}
    rows = SOCIAL.comments(q, minutes, viewer=viewer,
                           exclude_users=MODERATION.apart(viewer),
                           exclude_ids=hidden) if q.strip() else []
    return {"comments": rows,
            "count": sum(1 + len(c.get("replies") or []) for c in rows)}


@app.post("/api/comments")
async def post_comment(req: CommentRequest, request: Request) -> dict:
    _read_limit(request)
    user = _require_account(request)
    _require_can_post(user)
    try:
        return SOCIAL.add_comment(user, req.query, req.minutes, req.text,
                                  parent_id=req.parent_id)
    except social_mod.SocialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/comments/{comment_id}/like")
async def like_comment(comment_id: int, req: CommentLikeRequest,
                       request: Request) -> dict:
    _read_limit(request)
    user = _require_account(request)
    # A reply under a vibe (§547) is liked only by somebody who may see the
    # vibe; otherwise it answers as a reply that is not there.
    found = SOCIAL.comment(comment_id)
    if found and found.get("echo_id"):
        try:
            _visible_vibe(request, found["echo_id"])
        except HTTPException:
            raise HTTPException(status_code=404,
                                detail="That comment is not here any more.") from None
    try:
        return SOCIAL.like_comment(user, comment_id, on=req.on)
    except social_mod.SocialError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete("/api/comments/{comment_id}")
async def delete_comment(comment_id: int, request: Request) -> dict:
    _read_limit(request)
    return {"ok": SOCIAL.delete_comment(_listener(request), comment_id)}


@app.get("/api/vibes")
async def my_vibes(request: Request, limit: int = Query(40, ge=1, le=200)):
    """Everything this listener has vibed, newest first.

    The profile's "My Vibe" shelf. `/api/profile` already returns the first
    twelve beside everything else it knows; this is the same list on its own,
    so a shelf that wants all of them does not have to fetch a whole profile
    to get them.
    """
    _read_limit(request)
    user = _listener(request)
    person = SOCIAL.person(user)
    vibes = SOCIAL.echoes_by(user, limit=limit)
    # Their own folders, and which one each vibe is filed in (after §161).
    # A guest has neither: folders are kept on an account.
    filed = SAVED.vibe_files(user) if _has_account(request) else {}
    return {"vibes": [dict(v.as_dict(person["name"], person["handle"]),
                           folder_id=filed.get((v.query, as_minutes(v.minutes)), ""))
                      for v in vibes],
            "folders": SAVED.folders(user, "vibe") if _has_account(request) else [],
            "count": len(SOCIAL.echoes_by(user, limit=200))}


class VibeFileRequest(BaseModel):
    query: str = Field(..., max_length=300)
    minutes: Minutes = Field(DEFAULT_MINUTES, ge=0, le=60)
    #: A vibe folder's id, or "" to take the vibe out of any folder.
    folder_id: str = Field("", max_length=64)


@app.post("/api/vibes/file")
async def file_vibe(req: VibeFileRequest, request: Request) -> dict:
    """Put one of this listener's vibes in one of their vibe folders."""
    _read_limit(request)
    user = _require_account(request)
    try:
        folder = SAVED.file_vibe(user, req.query, req.minutes, req.folder_id)
    except saved_mod.SavedError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "folder_id": folder}


@app.get("/api/profile")
@off_the_loop
def profile(request: Request, notes: int = Query(0, ge=0, le=1)):
    """Counts and subjects from this listener's own event log. No model call.

    `notes=1` is a client that draws a story with no episode (§297)."""
    _read_limit(request)
    user = _listener(request)
    body = topics_mod.summary(EVENTS, user, interests=_interests_for(request))
    SOCIAL.seen(user)
    person = SOCIAL.person(user)
    body["name"] = person["name"]
    body["handle"] = person["handle"]
    body["joined"] = person["joined"]
    # Observed, not invented: when the server first saw this listener and when
    # it last did. `known` separates "never been here" from "here, unnamed",
    # which the page could not tell apart while a row meant "chose a name".
    body["last_seen"] = person["last_seen"]
    body["known"] = person["known"]
    body["mixes"] = [dict(m.public_dict(), thumb=_mix_picture(m))
                     for m in MIXES.public_for_user(user)]
    # Each vibe wears the picture the player would draw behind it, so the
    # profile's Vibes grid is a wall of episodes rather than a count (§341).
    body["echoes"] = [dict(e.as_dict(person["name"], person["handle"]),
                           thumb=_picture_url(e.query, e.title, e.minutes),
                           logos=_episode_logos(e.query, e.title, e.minutes))
                      for e in SOCIAL.echoes_by(user, limit=12)]
    body["echo_count"] = len(SOCIAL.echoes_by(user, limit=200))
    # The picture, and the follow graph the page has been describing without
    # having. Counts rather than the lists: a profile draws two numbers and
    # opens a screen for the rest, and shipping five hundred people to draw
    # two numbers is the wrong shape of request.
    body["avatar"] = person["avatar"]
    body["follows"] = SOCIAL.follow_counts(user)
    # The interests row, decided here rather than in the interface.
    #
    # It used to be assembled on the page - chosen facets, then chosen
    # subjects, then whatever the log had inferred, twelve of them - and that
    # had two problems the owner named. It was a fixed order, so an answer
    # given in thirty seconds on the first run outranked a month of listening
    # forever; and there was no cap that meant anything, so the row grew with
    # every episode until it was a list of everything somebody had touched.
    #
    # `ranked_interests` is the ranking (by the same taste profile myFAM uses,
    # so it moves as they listen) and `profile_interests` is the cut - four,
    # pinned or top. Both come back: the pills are `interests_shown` and the
    # editor offers `interests_ranked`, so the client draws and never decides.
    #
    # This is **their own** profile, which is why it may be read off their
    # listening at all. `/api/person` deliberately does not do the same - see
    # the note there - because the rule that what somebody has listened to is
    # theirs does not stop applying because the inference is flattering.
    prefs = PREFS.get(user)
    ranked = topics_mod.ranked_interests(
        EVENTS, user, chosen=prefs.interests, chosen_topics=prefs.topics)
    shown, source = topics_mod.profile_interests(
        ranked, pinned=prefs.profile_interests, hidden=prefs.hidden_interests)
    body["interests_shown"] = [dict(row, logo=_interest_logo(row.get("label", "")))
                               for row in shown]
    body["interests_ranked"] = ranked
    body["interests_pinned"] = list(prefs.profile_interests)
    body["interests_source"] = source
    body["interests_max"] = topics_mod.PROFILE_INTEREST_SLOTS
    # Shown under their name (10.7 packet): the place as they wrote it.
    body["location"] = prefs.location.label
    body["circle"] = _circle_row(user, notes=bool(notes))
    # Their own story (10.6 packet #1): their vibes of the last 24 hours, the
    # ones their friends' faces play, so their own picture can carry the
    # ring and play them too.
    body["stories"] = SOCIAL.stories_among(
        [user], time.time() - CIRCLE_VIBE_WINDOW, viewer=user,
        notes=bool(notes)).get(user, [])
    return body


@app.get("/api/profile/stats")
async def profile_stats_read(request: Request, period: str = Query("month", max_length=8)):
    """yourFAM's Listening and Rankings tabs (§727): this listener's own
    numbers for a week, 30 days or all time. Only ever their own - the
    listener comes from the session, never a parameter - because what
    somebody has listened to is theirs (`[op-friend-profile]`). Read from
    the stores; no model call. A guest has nothing kept (`_remembers`)."""
    _read_limit(request)
    period = profile_stats.period_of(period)
    if not _remembers(request):
        return {"account": False, "period": period}
    user = _listener(request)

    def build() -> dict:
        now = time.time()
        # Ranked against friends (§747): a request opens no listening.
        shown = set(_listening_shown(
            [p.get("user_id") for p in SOCIAL.friends(user)]))
        follows = [p for p in _without_apart(user, SOCIAL.friends(user))
                   if p.get("user_id") in shown
                   and not MODERATION.is_suspended(p.get("user_id"))]
        return {
            "account": True,
            "period": period,
            "listening": profile_stats.listening(EVENTS, user, period, now),
            "rankings": profile_stats.rankings(EVENTS, user, period, follows, now),
        }

    return await asyncio.to_thread(build)


#: How long a vibe is a story. A friend's avatar on YourFAM carries the VIBE
#: badge, and tapping it plays their vibes like stories, for 24 hours after
#: each one and not a minute longer (the 27/09 packet, at the owner's
#: direction - it was a week, and a badge that outlives its story is a badge
#: that opens nothing).
CIRCLE_VIBE_WINDOW = 24 * 3600
#: The gold ring - "something new from this person" - is the same day: a vibe
#: still up as a story, or a message you have not read yet.
CIRCLE_FRESH_WINDOW = CIRCLE_VIBE_WINDOW
CIRCLE_MAX = 12
#: How many friends and follows are looked at for vibes before the row is cut
#: to `CIRCLE_MAX`, so a vibe sorts to the front from anywhere in the list.
CIRCLE_CANDIDATES = 200


def _circle_row(user: str, notes: bool = False) -> list[dict]:
    """The story-style avatar row on YourFAM: friends (follows too until §747).

    Every flag is read off something stored - the echoes table and the
    unread counts - so a ring or a badge on somebody's face is a claim the
    app can back. Nothing here is a play or a completion: what a friend has
    listened to is theirs, and only what they chose to show (a vibe) or sent
    (a message) may light up their picture.
    """
    if not user:
        return []
    people: list[dict] = []
    seen: set[str] = set()
    # Friends only (§747): a request sent is not a door to their stories.
    # One read of the friends for the row and its `friend` flag (§761).
    all_friends = SOCIAL.friends(user)
    for person in _without_apart(user, all_friends):
        uid = person.get("user_id") or ""
        if uid and uid not in seen:
            seen.add(uid)
            people.append(person)
    people = people[:CIRCLE_CANDIDATES]
    if not people:
        return []
    now = time.time()
    stories = SOCIAL.stories_among([p["user_id"] for p in people],
                                   now - CIRCLE_VIBE_WINDOW, viewer=user, notes=notes)
    # Friends with a vibe up come first, left to right, newest vibe first
    # (the 10.1 packet, third set), so who has vibed is seen at a glance and
    # the stories run on from one to the next in the order drawn. Everybody
    # else keeps friends-then-follows. Sorted before the cap, so a vibe from
    # the thirteenth person followed is not cut off the row.
    def _newest(uid: str) -> float:
        row = stories.get(uid) or []
        return max((float(v.get("at") or 0) for v in row), default=0.0)
    people.sort(key=lambda p: (0, -_newest(p["user_id"])) if stories.get(p["user_id"])
                else (1, 0.0))
    people = people[:CIRCLE_MAX]
    latest = SOCIAL.latest_echo_at([p["user_id"] for p in people], viewer=user)
    # Whose conversation has something unread: the counts alone (§761). It
    # built the whole inbox - every thread's last message - to read one flag.
    waiting = MESSAGES.unread_by_thread(user)
    unread = {p["user_id"] for p in people
              if waiting.get(messages_mod.thread_id(user, p["user_id"]))}
    friends = {p["user_id"] for p in all_friends}
    out = []
    for person in people:
        uid = person["user_id"]
        vibed_at = latest.get(uid, 0.0)
        out.append({
            "user_id": uid,
            "name": person.get("name") or "",
            "handle": person.get("handle") or "",
            "avatar": person.get("avatar") or "",
            "friend": uid in friends,
            "vibed": bool(vibed_at) and now - vibed_at <= CIRCLE_VIBE_WINDOW,
            "fresh": (uid in unread
                      or (bool(vibed_at) and now - vibed_at <= CIRCLE_FRESH_WINDOW)),
            # Their vibes of the last 24 hours, oldest first: what tapping
            # the face plays, story by story.
            "stories": stories.get(uid, []),
        })
    return out


@app.get("/api/circle")
@off_the_loop
def circle(request: Request, notes: int = Query(0, ge=0, le=1)) -> dict:
    """The YourFAM avatar row on its own, for the top of the rails screen.

    The 10.2 packet #1: the faces on YourFAM sit at the top of the screen
    that shows "DailyFAM" (code: myFAM, §185), so what friends have vibed is
    seen first thing and scrolled sideways. The same rows as `/api/profile`'s
    `circle` (`_circle_row`), asked separately so the rails never wait on it.
    A guest has no follow graph and gets an empty row - never strangers.
    `notes=1` (a client that draws stories with no episode, §297) also gets
    `me`: your own face, which leads the row with the (+) to your story.
    """
    _read_limit(request)
    if not _has_account(request):
        return {"circle": []}
    user = _listener(request)
    body = {"circle": _circle_row(user, notes=bool(notes))}
    if notes:
        # Your own face leads the row, as on Instagram (§297): its picture,
        # the (+) that adds to your story, and your story to play.
        person = SOCIAL.person(user)
        body["me"] = {"name": person.get("name") or "", "handle": person.get("handle") or "",
                      "avatar": person.get("avatar") or "",
                      "stories": SOCIAL.stories_among(
                          [user], time.time() - CIRCLE_VIBE_WINDOW, viewer=user,
                          notes=True).get(user, [])}
    return body


class ProgressRequest(BaseModel):
    query: str = Field(..., max_length=saved_mod.MAX_QUERY)
    minutes: Minutes = Field(..., ge=1, le=10)
    seconds: float = Field(..., ge=0, le=3600)
    title: str = Field("", max_length=saved_mod.MAX_TITLE)
    #: The topic a follow-up was asked from. Part of the episode's cache key,
    #: so without it a resumed follow-up would be a different episode.
    context: str = Field("", max_length=300)
    #: The episode's real length in seconds, once the player holds all of it;
    #: 0 when it does not know yet. Optional, so older clients still send.
    duration: float = Field(0, ge=0, le=3600)
    #: Which episode this is (`cache.episode_id`, the `X-FAM-Episode` its
    #: audio arrived with), so how far it was heard is kept beside how well it
    #: was written (§309). Optional: '' from an older client, which is
    #: simply not measured.
    episode: str = Field("", max_length=80)


@app.post("/api/progress")
async def progress_write(req: ProgressRequest, request: Request) -> dict:
    """How far through an episode this listener got, kept on their account.

    It was kept in the browser, so it belonged to the phone rather than the
    person: it survived a log-out, and the next person on that device was
    offered somebody else's half-heard episodes (§127). A guest's is accepted
    and dropped rather than refused, like `/api/event`, because this is sent
    from a playback timer and a timer must never surface an error.
    """
    _read_limit(request)
    if not _remembers(request):
        return {"ok": True, "remembered": False}
    kept = SAVED.note_progress(_listener(request), req.query, req.minutes,
                               req.seconds, title=req.title, context=req.context,
                               duration=req.duration, episode=req.episode)
    # Whether this listen has now been *heard* (§433): the crowd and friends
    # rows count only those, held to the clock of the play the server served.
    await asyncio.to_thread(EVENTS.note_progress, _listener(request), req.query,
                            req.seconds, req.minutes, req.duration)
    if req.episode:
        # The furthest point heard, for the quality report (§309): an exit in
        # the first seconds is the hook's measure, a finish the story's.
        await asyncio.to_thread(episode_quality.note_listen, req.episode,
                                _listener(request), req.seconds, req.duration,
                                req.minutes)
    return {"ok": True, "remembered": True, "resumable": kept}


class HistoryRequest(BaseModel):
    query: str = Field(..., max_length=saved_mod.MAX_QUERY)
    minutes: Minutes = Field(..., ge=1, le=10)
    surface: str = Field(..., max_length=16)
    title: str = Field("", max_length=saved_mod.MAX_TITLE)
    context: str = Field("", max_length=300)
    #: True when this only carries the writer's title for an episode already
    #: in the history, so it must not move the row to the top.
    retitle: bool = False
    #: Which episode was heard - the `X-FAM-Episode` its audio arrived with
    #: (§173). '' from an older client, whose row replays by its question.
    episode: str = Field("", max_length=80)


def _kept_under_question(item: dict) -> str:
    """A bare-key episode id for a history row from before §173, when its
    question's key still holds a kept episode - so the row replays that
    rather than writing a new one. '' when nothing is kept (the row then
    plays as it always did)."""
    if SCRIPT_CACHE is None:
        return ""
    try:
        key = _episode_key(_validated_plan(item["query"], as_minutes(item["minutes"]),
                                           item.get("context") or ""))
        # Pinned as a new row would be, so it stays kept while it is shown.
        return _pin_heard(key) if key else ""
    except Exception:  # noqa: BLE001 - a hint on an old row, never a failure
        return ""


def _pin_heard(episode: str) -> str:
    """Keep a heard episode for as long as the listening history shows it
    (§173). Returns the id when it names a kept episode, else ''.

    The cache keeps a row a week and history is two weeks, so without this
    the second week of history could only be written again - a different
    episode under the same title.

    **A well-formed id is kept even before its row exists** (§245). History
    is written at first audio and a written episode's row only at the end of
    its stream, so the id would otherwise be dropped and history would fall
    back to the shared question. The end of the stream pins it
    (`/api/audio`); a row that never arrives reads as no id (`history_read`)."""
    if not episode or SCRIPT_CACHE is None or parse_episode_id(episode) is None:
        return ""
    try:
        key = SCRIPT_CACHE.resolve_episode(episode)
        if key:
            SCRIPT_CACHE.keep_until(key, time.time() + saved_mod.HISTORY_SECONDS)
        return episode
    except Exception:
        log.exception("could not keep a heard episode; continuing")
        return ""


@app.post("/api/history")
async def history_write(req: HistoryRequest, request: Request) -> dict:
    """An episode started playing; put it in Recent listening history (§142).

    Sent by the client at first audio, because only the client knows which
    surface the tap came from - `/api/audio` sees myFAM and DailyFAM as the
    same request. Explore is refused by the store, not trusted to the client.
    A guest's is accepted and dropped, like `/api/progress`: history is kept
    on an account, and a playback timer must never surface an error.
    """
    _read_limit(request)
    if not _remembers(request):
        return {"ok": True, "remembered": False}
    user = _listener(request)
    if req.retitle:
        SAVED.retitle(user, req.query, req.minutes, req.title, context=req.context)
        return {"ok": True, "remembered": True}
    kept = SAVED.note_listen(user, req.query, req.minutes, req.surface,
                             title=req.title, context=req.context,
                             episode=_pin_heard(req.episode))
    return {"ok": True, "remembered": kept}


@app.get("/api/history")
async def history_read(request: Request,
                       surface: str = Query("", max_length=16)) -> dict:
    """Two weeks of listening, newest first, optionally one surface only."""
    _read_limit(request)
    user = _require_account(request)
    items = SAVED.history(user, surface=surface)
    for item in items:
        # An id whose episode was never stored (the listener left before the
        # end, §245) is no id: the kept answer to the question stands in.
        if item.get("episode") and SCRIPT_CACHE is not None \
                and not SCRIPT_CACHE.resolve_episode(item["episode"]):
            item["episode"] = ""
        if not item.get("episode"):
            item["episode"] = _kept_under_question(item)
    return {"items": items,
            "surfaces": list(saved_mod.HISTORY_SURFACES),
            "days": saved_mod.HISTORY_SECONDS // 86400}


async def _episode_blurb(pipeline, query: str, minutes: int,
                         context: str = "") -> tuple[str, str]:
    """`(title, summary)` for an episode the cache holds, or `("", "")`.

    What a Go Deeper card draws, read from the same cache the player reads, so
    a card cannot name an episode differently from the player that opens it.
    Never generates. `pipeline` is built once per request by the caller - it
    carries a voice engine, and four cards are not worth four of those.
    """
    if pipeline is None:
        return "", ""
    try:
        plan = _validated_plan(query, minutes, context)
    except HTTPException:
        return "", ""
    try:
        meta = await pipeline.episode_meta(plan)
        return meta["title"], meta["summary"]
    except Exception:  # noqa: BLE001 - a card line must not fail the section
        log.exception("could not read a Go Deeper card's title")
        return "", ""


def _blurbs_on_a_thread(pipeline, rows: list) -> list:
    """`_episode_blurb` for each row, run to its end on this thread: its
    reads are store reads with nothing to wait for unless the key itself
    needs a model call (`CACHE_SEMANTIC_KEY`). A blurb that does wait is
    None, and the caller awaits it on the loop instead."""
    out = []
    for row in rows:
        coro = _episode_blurb(pipeline, row["query"], row["minutes"],
                              row.get("context", ""))
        try:
            coro.send(None)
        except StopIteration as done:
            out.append(done.value)
        except Exception:  # noqa: BLE001 - asked again on the loop
            out.append(None)
        else:
            coro.close()
            out.append(None)
    return out


#: How far back "Pick up where you left off" looks. Both of its sources -
#: episodes started and not finished, and the follow-up the player's Go Deeper
#: button would offer on an episode heard - must come from listening inside
#: this window, at the owner's direction. A day since the 9.29 packet (it was
#: a week): a tile is on the section for at most 24 hours after it was last
#: listened to, and the next one that qualifies takes its place.
GO_DEEPER_WINDOW_SECONDS = 24 * 3600
#: How many of each source are read. The section shows four, and the rest wait
#: behind them so a tile closed with its X is replaced - but only ever by
#: another tile that qualifies.
GO_DEEPER_DEPTH = 8


@app.get("/api/godeeper")
async def go_deeper(request: Request, interests: str = Query("", max_length=200)):
    """"Pick up where you left off": two things, and nothing else.

    1. **Episodes started in the last day and under 60% heard** (`resume`).
    2. **The Go Deeper prompt of an episode finished in the last day**
       (`threads`) - exactly the follow-up the player's Go Deeper button
       would have offered on it, so the tile is that episode.

    It used to top itself up with "similar" episodes from the feed's next-up
    ranking, seeded with the last thing heard. Those were adjacent rather than
    deeper - a different subject in the same facet - so they are gone, at the
    owner's direction. **Fewer than four is the honest answer** when fewer
    than four qualify, and a tile closed with its X is replaced only by
    another that qualifies. `similar` stays in the response, always empty, so
    a client that still reads it draws nothing rather than failing.

    **Only for an account**, on the same rule as the event log: what somebody
    was halfway through is part of what FAM remembers about them, and a guest
    session is a device rather than a person.

    Costs nothing: every line here is read, never written. `interests` is
    accepted and unused, for clients that still send it.
    """
    _read_limit(request)
    user = _listener(request)
    if not user or not _remembers(request):
        return {"threads": [], "resume": [], "similar": []}

    since = time.time() - GO_DEEPER_WINDOW_SECONDS
    # Tiles closed with their X are never offered again, so a few more of
    # each are read and the closed ones filtered out - the next one along
    # takes the place of one that was dismissed.
    # Every read here is on a request thread (§782): this handler ran its
    # fifty-odd statements on the loop, where one listener's Pick up was
    # every listener's wait (§761 moved the other screens; this one awaits).
    def part_heard():
        hidden = SAVED.dismissed(user)
        rows = [r for r in SAVED.progress(user, limit=GO_DEEPER_DEPTH + len(hidden),
                                          since=since)
                if not SAVED.is_dismissed(hidden, r["query"])][:GO_DEEPER_DEPTH]
        return hidden, rows

    hidden, resume = await run_in_threadpool(part_heard)
    try:
        pipeline = _make_pipeline() if resume else None
    except TTSUnavailable:
        pipeline = None
    blurbs = await run_in_threadpool(_blurbs_on_a_thread, pipeline, resume)
    for row, blurb in zip(resume, blurbs):
        if blurb is None:
            # It had something to wait for (a key that needs a model call):
            # asked on the loop, as it always was.
            blurb = await _episode_blurb(pipeline, row["query"], row["minutes"],
                                         row.get("context", ""))
        title, summary = blurb
        row["title"] = title or row.get("title") or ""
        if (not row["title"] or episode_title.is_composed(row["title"])) \
                and episode_title.is_composed(row["query"]):
            # A client with no title makes one from the request; for a
            # playlist's composed prompt the server names its subject (§759).
            row["title"] = episode_title.from_request(row["query"])
        elif episode_title.is_composed(row["title"]):
            row["title"] = ""
        row["summary"] = summary

    resuming = {" ".join(r["query"].lower().split()) for r in resume}
    threads = [t for t in await run_in_threadpool(functools.partial(
                   EVENTS.open_threads, user, limit=GO_DEEPER_DEPTH + len(hidden),
                   since=since))
               if not SAVED.is_dismissed(hidden, t.get("thread", ""))
               # Already one of the part-heard tiles: offered once, as that.
               and " ".join(t.get("thread", "").lower().split()) not in resuming
               ][:GO_DEEPER_DEPTH]
    for row in threads:
        # The follow-up itself has usually not been made, so there is no
        # summary of *it* to read - the line says where it comes from instead,
        # which is the one true thing known about it.
        row["summary"] = (f"Follows on from {row['from_title']}."
                          if row.get("from_title") else "")
    return {"threads": threads, "resume": resume, "similar": []}


class DismissRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=300)


@app.post("/api/godeeper/dismiss")
async def dismiss_go_deeper(req: DismissRequest, request: Request):
    """The X on a "Pick up where you left off" tile: never offer that
    question there again. Account only, like the section itself."""
    _read_limit(request)
    SAVED.dismiss(_require_account(request), req.query)
    return {"ok": True}


class RateRequest(BaseModel):
    query: str = Field(..., max_length=300)
    minutes: Minutes = Field(DEFAULT_MINUTES, ge=1, le=10)
    #: 1 like, -1 dislike, 0 take it back.
    value: int = Field(..., ge=-1, le=1)
    #: The card's cache key, so the counts that come back include its play
    #: count rather than a 0 the card would draw over the real one.
    key: str = Field("", max_length=128)


def _episode_stats(listener: str, query: str, minutes: int, key: str = "") -> dict:
    """Everything Explore's card counts, for one episode (§134)."""
    counts = SOCIAL.episode_counts(query, minutes, listener)
    store = SCRIPT_CACHE if SCRIPT_CACHE is not None else build_cache()
    plays = 0
    if store is not None and key and hasattr(store, "plays"):
        plays = store.plays(key)
    return {"plays": plays, "vibes": counts["vibes"], "likes": counts["likes"],
            "dislikes": counts["dislikes"], "rating": counts["rating"],
            "my_vibe": counts["vibed"]}


@app.post("/api/rate")
async def rate_episode(req: RateRequest, request: Request):
    """Like or dislike an episode, or take the thumb back (§134).

    Explore's thumbs. Costs nothing and generates nothing - a row beside the
    vibe it sits next to on the card, keyed the same way. Returns the card's
    fresh counts so the buttons redraw from the server's numbers rather than
    from a guess about everybody else's.
    """
    _read_limit(request)
    user = _listener(request)
    try:
        SOCIAL.rate(user, req.query, req.minutes, req.value)
    except social_mod.SocialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _episode_stats(user, req.query, req.minutes, req.key)


@app.get("/api/episode/stats")
async def episode_stats(request: Request,
                        q: str = Query(..., max_length=300),
                        minutes: Minutes = Query(DEFAULT_MINUTES, ge=1, le=10),
                        key: str = Query("", max_length=128)):
    """Plays, vibes, likes and dislikes for one episode, right now (§134).

    What an Explore card re-reads once its episode has started, so the play
    count in its corner includes the play that is happening instead of being
    a number from whenever the feed was fetched. `key` is the card's own cache
    key; without one the play count is 0 rather than a guess.
    """
    _read_limit(request)
    return _episode_stats(_listener(request), q, minutes, key)


#: How many trending searches the search page offers (10.1 #3): five to
#: ten, the owner's range.
TRENDING_SEARCHES_MAX = 8
#: The window they are counted over (§190, the owner's): the most searched
#: questions of the last two hours, in order.
TRENDING_SEARCHES_WINDOW = 2 * 3600
#: How far back the cache is read to find them.
TRENDING_SEARCHES_SCAN = 200


@app.get("/api/searches/trending")
async def trending_searches(request: Request) -> dict:
    """The most searched questions of the last two hours, in order (§190).

    Drawn under the search box, so a tap is a search that lands on an
    episode already written. **Ranked by how many listeners searched it in
    `TRENDING_SEARCHES_WINDOW`** (the owner's, §190; it was most played,
    §182) - distinct listeners, so one person searching the same thing ten
    times is one search - with plays breaking ties. **Only what is current**
    (`ttl_for`): a search whose episode a new request would not be served is
    never offered, which is what keeps a score or a game update off this list
    - an episode built on a sports game that is not over is never current
    (`cache.ttl_for`'s sports rule). Searched episodes only, like Explore; no
    attachment is ever cached, a swearing episode is left off, and an empty
    list is a fact about the deployment, never filled with anything else.

    Reads the cache and the event log and nothing else: it costs nothing and
    generates nothing.
    """
    _read_limit(request)
    store = SCRIPT_CACHE if SCRIPT_CACHE is not None else build_cache()
    if store is None:
        return {"searches": []}
    searchers: dict[str, set] = defaultdict(set)
    for user, text in EVENTS.searches_since(time.time() - TRENDING_SEARCHES_WINDOW):
        norm = normalize_query(text or "")
        if norm:
            searchers[norm].add(user)
    if not searchers:
        return {"searches": []}
    entries = _visible_episodes(_listener(request),
                                store.recent(TRENDING_SEARCHES_SCAN, origin="search"))
    seen: set[str] = set()
    picks = []
    ranked = sorted(entries, key=lambda e: (
        -len(searchers.get(normalize_query(e.get("query") or ""), ())),
        -int(e.get("plays") or 0)))
    for entry in ranked:
        query = (entry.get("query") or "").strip()
        norm = normalize_query(query)
        if not query or norm not in searchers:
            continue
        if not entry.get("current") or entry.get("explicit"):
            continue
        if content_filter.scrub(query) != query:
            continue
        # Only what a bare search for these words would land on: a Go
        # Deeper follow-up is stored under its parent's context, so its words
        # asked cold are a different key - a miss that writes a new episode,
        # the opposite of what a trending search is for. With the semantic
        # key on (`CACHE_SEMANTIC_KEY`, off by default) the key needs a model
        # call to compute, and the row is offered on trust.
        minutes = as_minutes(entry.get("minutes") or 0)
        if not settings.cache_semantic_key and entry.get("key") not in (
                cache_key(query, minutes, None, "", True),
                cache_key(query, minutes, None, "", False)):
            continue
        if norm in seen:
            continue
        seen.add(norm)
        picks.append({
            "query": query,
            # The episode's own title, spelled by the writer - never the
            # question, which may be misspelled (10.1 #4).
            "title": entry.get("title") or "",
            "minutes": minutes,
            "searches": len(searchers[norm]),
        })
        if len(picks) >= TRENDING_SEARCHES_MAX:
            break
    # The question as the speller would have sent it, for a chip with no
    # title to show (10.1 #4); `query` is still what is asked. Off the event
    # loop, like `/api/spell`, and only for the untitled.
    spelled = await asyncio.to_thread(
        lambda: [autocorrect_mod.correct_text(p["query"]) if not p["title"]
                 else p["query"] for p in picks])
    for pick, text in zip(picks, spelled):
        pick["spelled"] = text
    return {"searches": picks}


#: What exploreFAM's dropdown can deal (10.12 packet #2), the first the
#: default an installed client that sends no `feed` still gets.
EXPLORE_FEEDS = ("searching", "made_for_you", "trending", "recent", "catalog",
                 "all")
#: How far back "Explore" (the whole cached catalogue) is read; `limit` of
#: it, chosen at random, is sent.
EXPLORE_CATALOG_SCAN = 400
#: The myFAM rail each rail-shaped feed is.
_EXPLORE_RAILS = {"made_for_you": "from_history", "trending": "world_trending"}


def _explore_rail_entries(request: Request, listener: str, feed: str,
                          store) -> list[dict]:
    """The cached episodes of one myFAM rail, in the rail's own order.

    The rail's ranking, read as `/api/myfam/section` reads it, then each
    tile's own cache key looked up (`recent(keys=...)`), so a tile written
    days ago is found however much has been written since: a reel card only
    ever replays (`cached_only`). Not the listener's own. No impressions are
    recorded - a ranking dealt one card at a time was not shown."""
    key = _EXPLORE_RAILS[feed]
    try:
        if not _has_account(request):
            tiles = topics_mod.guest_section(key)["topics"]
        else:
            place = _place_for(request)
            circle = _listening_shown(SOCIAL.circle_of(listener))
            shared = _FeedProbe(BROWSE_MINUTES)
            tiles = topics_mod.build_section(
                EVENTS, listener, key,
                interests=_interests_for(request, ""), circle=circle,
                written=_written_probe(BROWSE_MINUTES, shared),
                written_at=_written_at_probe(BROWSE_MINUTES, shared),
                episode_info=_episode_info_probe(BROWSE_MINUTES, shared),
                authored=_authored_by_circle(circle),
                place=place.words, place_name=place.label,
                has_account=True,
                country=_country_for(request, place))["topics"]
            tiles = _drop_removed(listener, tiles, BROWSE_MINUTES)
    except Exception:  # noqa: BLE001 - an empty rail falls to the catalogue
        log.exception("could not rank the %s rail for exploreFAM", key)
        return []
    order: list[tuple[str, dict]] = []
    for tile in tiles:
        query = tile.get("query") or ""
        if not query:
            continue
        try:
            cache_key = _episode_key(_validated_plan(query, BROWSE_MINUTES))
        except Exception:  # noqa: BLE001 - an unaskable tile is not cached
            continue
        if cache_key and all(cache_key != k for k, _ in order):
            order.append((cache_key, tile))
    if not order:
        return []
    held = {e["key"]: e for e in store.recent(
        len(order), exclude_author=listener, keys=[k for k, _ in order])}
    out = []
    for cache_key, tile in order:
        entry = held.get(cache_key)
        if entry is None:
            continue
        if not entry.get("title") and tile.get("title"):
            entry = {**entry, "title": tile["title"]}
        out.append(entry)
    return out


def _explore_all_entries(request: Request, listener: str, store,
                         limit: int) -> list[dict]:
    """exploreFAM's **All**: Made for you, Trending, What people are
    searching, Most recent and the catalogue, one deal (10.31 notebook).

    An equal share of `limit` from each, so no one feed crowds the others
    out, then whatever is left topped up from the catalogue; one card per
    episode (by cache key), shuffled. Never raises - a source that fails
    adds nothing and the rest still deal."""
    share = max(1, limit // 5)
    sources = []
    for rail in _EXPLORE_RAILS:
        sources.append(_explore_rail_entries(request, listener, rail, store))
    try:
        sources.append(store.recent(share, exclude_author=listener,
                                    origin="search"))
        sources.append(store.recent(share, exclude_author=listener))
        catalog = store.recent(EXPLORE_CATALOG_SCAN, exclude_author=listener)
    except Exception:  # noqa: BLE001 - the rails alone still deal
        log.exception("could not read the cache for exploreFAM's All")
        catalog = []
    catalog = random.sample(catalog, len(catalog))
    out: list[dict] = []
    keys: set[str] = set()

    def take(entries, room):
        for entry in _visible_episodes(listener, entries):
            if room <= 0 or len(out) >= limit:
                return
            if entry["key"] in keys:
                continue
            keys.add(entry["key"])
            out.append(entry)
            room -= 1

    for entries in sources:
        take(entries, share)
    take(catalog, limit)
    random.shuffle(out)
    return out


@app.get("/api/explore")
async def explore(request: Request, limit: int = Query(30, ge=1, le=60),
                  feed: str = Query("searching", max_length=16)):
    """Episodes other listeners have already generated, newest first.

    This endpoint costs nothing and, by design, can cause nothing to be
    generated: it reads finished scripts out of the cache. Everything in that
    cache passed the personal-query filter before it was written, so it is
    already safe to show someone else.

    **Other people's, and only other people's.** An episode this listener
    generated is dropped from their own feed, because Explore's entire premise
    is that these are somebody else's questions - and their own coming back at
    them reads as the app having nothing to show rather than as a feature.
    It is a display filter: the entry stays in the shared cache, still replays
    instantly for them anywhere else, and still appears on everyone else's
    feed. Entries written before authorship was recorded have no author and
    are shown to everybody, which is what they were already doing.

    **The dropdown under the wordmark** (10.12 packet #2, the owner's
    sketch) picks the `feed`: `searching` (What people are searching - the
    default, everything below), `made_for_you` and `trending` (that myFAM
    rail's tiles whose episode is already cached, in the rail's order),
    `recent` (every surface's cached episodes, newest first) and `catalog`
    (Explore: the whole cached catalogue, which the client shuffles). Every
    feed is the shared cache and nothing else - none can cause an episode
    to be written - and none holds the listener's own. `all` (10.31
    notebook) is every one of them in one shuffled deal
    (`_explore_all_entries`).

    **And searched episodes only** (§147). Every surface writes into the one
    shared cache, and Explore is what other listeners *searched* - never a
    myFAM tile, a DailyFAM edition, a Trending episode or a prefetch guess.
    `scripts.origin` says which surface wrote an entry; one written before
    that column existed says nothing and is left off.
    """
    _read_limit(request)
    store = SCRIPT_CACHE if SCRIPT_CACHE is not None else build_cache()
    if store is None:
        return {"episodes": [], "reason": "The shared cache is switched off."}
    now = time.time()
    listener = _listener(request)

    # **A friend vibed this.** Two conditions, and the card claims a
    # friendship so both have to hold: this listener's *friend* generated the
    # episode, and that same friend vibed it. Either alone is a weaker claim -
    # a stranger's vibe is not addressed to you, and a friend who generated
    # something without vibing it did not recommend it.
    #
    # `friends` is the mutual case, derived and never stored (see SHARING.md),
    # which is what makes "friend" a word the tag is allowed to use.
    friends = {p["user_id"]: p for p in SOCIAL.friends(listener)} if listener else {}
    vibes = SOCIAL.echoes_among(list(friends), viewer=listener) if friends else {}

    # And who else vibed what. Still read, and still only for the *order*: a
    # vibe is somebody choosing to send an episode, which is a real reason for
    # a card to lead. It no longer puts a stranger's name on one - naming
    # people the listener has never heard of under a heading about their
    # friends is the mistake §102 took off myFAM.
    anyone = SOCIAL.recent_echoes(exclude_user=listener)

    episodes = []
    feed = feed if feed in EXPLORE_FEEDS else EXPLORE_FEEDS[0]
    if feed == "searching":
        # Searched episodes only (§147, at the owner's direction): a myFAM
        # tile, a DailyFAM edition, a Trending episode or a warmed guess is
        # cached too, and none of them is on What people are searching.
        entries = store.recent(limit, exclude_author=listener, origin="search")
    elif feed == "recent":
        entries = store.recent(limit, exclude_author=listener)
    elif feed in _EXPLORE_RAILS:
        entries = await asyncio.to_thread(
            _explore_rail_entries, request, listener, feed, store)
        entries = _visible_episodes(listener, entries)[:limit]
    elif feed == "all":
        # **All** (the owner's 10.31 notebook): a mix of everything - every
        # other feed's cards in one deal, each episode once, shuffled. Each
        # source is the shared cache only, so the mix is too.
        entries = await asyncio.to_thread(
            _explore_all_entries, request, listener, store, limit)
    else:
        # The catalogue: a random `limit` of everything kept (the client
        # shuffles it again), so a card is never built for rows not sent.
        entries = _visible_episodes(listener, store.recent(
            EXPLORE_CATALOG_SCAN, exclude_author=listener))
        entries = random.sample(entries, min(limit, len(entries)))
    if feed in ("searching", "recent"):
        entries = _visible_episodes(listener, entries)
    # An untitled card is titled from its question, through the speller so a
    # misspelling never becomes a title (10.1 #4) - in a thread, like
    # `/api/spell`, and only for the cards that need it.
    untitled = [e["query"] for e in entries if not e.get("title")]
    spelled = dict(zip(untitled, await asyncio.to_thread(
        lambda: [autocorrect_mod.correct_text(q) for q in untitled])))
    all_counts = SOCIAL.episode_counts_many(
        [(e["query"], e["minutes"]) for e in entries], listener)
    # The number under the comment button (10.5 packet #8).
    comment_counts = SOCIAL.comment_counts_many(
        [(e["query"], e["minutes"]) for e in entries])
    for entry in entries:
        pair = (entry["query"], entry["minutes"])
        by = vibes.get(pair)
        friend = friends.get(entry.get("author") or "")
        card = {
            "query": entry["query"],
            # The episode's own title when the model wrote one, else the
            # question with a capital letter - which is what every card
            # showed before titles existed, and is still right for an entry
            # written before this column did.
            # Through the speller, so a misspelled question is never a
            # card's title (10.1 #4).
            # Never words FAM composed, never a paragraph (§759).
            "title": episode_title.shown(
                entry.get("title") or "",
                spelled.get(entry["query"], entry["query"])),
            "minutes": entry["minutes"],
            # How many times it has actually been played - `scripts.plays`,
            # counted where an episode starts and nowhere that only looks
            # (§134). The top-right number on the card.
            "plays": entry["plays"],
            # The cache key, so the card can ask for its own fresh numbers
            # after a play (`/api/episode/stats`). A hash of the question and
            # the length - it names an episode and nobody.
            "key": entry["key"],
            "thread": entry["thread"],
            "age_seconds": max(0.0, now - entry["created"]),
            # When the information in it was sourced (§143), which is what
            # the card says: an episode is kept a week, and a listener
            # judging whether it is still true needs its age, not its row's.
            "sourced_age_seconds": max(
                0.0, now - (entry.get("sourced_at") or entry["created"])),
            "current": bool(entry.get("current", True)),
            # It swears (§171): the card draws the E beside its title.
            "explicit": bool(entry.get("explicit")),
            "vibed": bool(pair in anyone or by),
        }
        # The counts on the card's buttons: vibes, likes, dislikes, and this
        # listener's own thumb and vibe so the buttons open in the right state.
        counts = all_counts[(entry["query"], entry["minutes"])]
        card.update({"vibes": counts["vibes"], "likes": counts["likes"],
                     "dislikes": counts["dislikes"], "rating": counts["rating"],
                     "my_vibe": counts["vibed"],
                     "comments": comment_counts[(entry["query"], entry["minutes"])]})
        # Note what is *not* on the card: `author`. It is read here for one
        # display decision and resolved to a name and a picture; a listener id
        # in this response would be an id the client could send back, which is
        # the rule `_listener` exists to keep.
        if by and friend and by.get("user_id") == friend["user_id"]:
            card["vibed_by"] = {
                "name": by["name"] or friend.get("name") or "A friend",
                "handle": by["handle"] or friend.get("handle") or "",
                "avatar": by["avatar"] or friend.get("avatar") or "",
            }
        episodes.append(card)

    # A vibed episode leads, because someone chose to send it, and a friend's
    # leads over a stranger's. The other feeds keep their own order: a rail's
    # ranking, the newest first, or a catalogue the client shuffles.
    if feed == "searching":
        episodes.sort(key=lambda e: (not e.get("vibed_by"), not e["vibed"],
                                     e["age_seconds"]))
    return {"episodes": episodes, "feed": feed}


#: How many cards the Topic screen asks for at a time. Six fills the
#: two-column grid above its "View more"; the rest come in pages.
INTEREST_PAGE = 6


def _interest_scope(interest_id: str, label: str) -> tuple[str, set, list]:
    """(label, tags, words) that decide whether an episode is "on" an interest.

    Three kinds of interest reach this screen, and they resolve differently:
    a facet (`money`), a catalogue subject (`formula1`), or whatever somebody
    typed into Edit profile ("Surfing"). The most **specific** tags win - a
    catalogue subject carries its facet too, and matching on that would make
    "Formula 1" a page about every sport. A typed topic the vocabulary cannot
    see at all is matched on its own words, which is a worse answer and much
    better than an empty page for something the listener said they like.
    """
    iid = (interest_id or "").strip()
    if iid in topics_mod.TAG_LABELS:
        return topics_mod.TAG_LABELS[iid], {iid}, []
    item = topics_mod.CATALOGUE_BY_ID.get(iid)
    if item is not None:
        name, tags = item.label, set(item.tags)
    else:
        name = (label or iid).strip()
        tags = set(topics_mod.tags_for_text(name))
    specific = {t for t in tags if t not in topics_mod.TAG_LABELS}
    words = [w for w in name.lower().replace("&", " ").split() if len(w) >= 3]
    return name, (specific or tags), words


def _on_interest(text: str, tags: set, words: list) -> bool:
    if tags and tags & set(topics_mod.tags_for_text(text)):
        return True
    low = text.lower()
    return bool(words) and all(w in low for w in words)


@app.get("/api/interest")
async def interest_episodes(request: Request,
                            id: str = Query("", max_length=120),
                            label: str = Query("", max_length=120),
                            filter: str = Query("latest", pattern="^(latest|friends)$"),
                            offset: int = Query(0, ge=0, le=200),
                            limit: int = Query(INTEREST_PAGE, ge=1, le=24)) -> dict:
    """Episodes on one interest, freshest first. **Generates nothing.**

    The Topic screen behind every interest chip on YourFAM, a friend's
    profile and a chat header. Three inventories, in freshness order: the
    live story pool, then finished episodes in the shared cache (anybody's -
    this is a place a listener went looking, like Explore New), then the
    evergreen bank as the tail, because a standing explainer is on-topic but
    is never the freshest thing. `filter=friends` is what their circle
    vibed, and nothing else - the one row that can be empty for a reason
    about people rather than about content, and it says so.

    Every card is a question and its original length. The screen plays it at
    the length its own pill is set to, which is the spec's point: the pill
    sets how long a generated episode is, it does not filter by duration.
    """
    _read_limit(request)
    listener = _listener(request)
    name, tags, words = _interest_scope(id, label)
    if not tags and not words:
        return {"label": name, "episodes": [], "more": False,
                "reason": "FAM cannot tell what that interest covers yet."}
    now = time.time()
    cards: list[dict] = []
    seen: set[str] = set()

    def add(query: str, title: str, minutes: int, source: str, at: float,
            **extra) -> None:
        q = (query or "").strip()
        if not q or q.lower() in seen:
            return
        seen.add(q.lower())
        card = {"query": q, "title": title or (q[:1].upper() + q[1:]),
                "minutes": as_minutes(minutes), "source": source,
                "age_seconds": max(0.0, now - at) if at else None}
        card.update(extra)
        cards.append(card)

    if filter == "friends":
        circle = SOCIAL.circle_of(listener) if listener else []
        apart = MODERATION.apart(listener)
        circle = [u for u in circle if u not in apart]
        vibes = SOCIAL.echoes_among(circle, viewer=listener) if circle else {}
        for (query, minutes), who in sorted(vibes.items(),
                                            key=lambda kv: -(kv[1].get("at") or 0)):
            if _on_interest(f"{query} {who.get('title', '')}", tags, words):
                add(query, who.get("title", ""), minutes, "vibe",
                    who.get("at") or 0.0,
                    vibed_by={"name": who.get("name") or "",
                              "handle": who.get("handle") or "",
                              "avatar": who.get("avatar") or ""})
        reason = ("" if cards else
                  ("Nobody you follow has vibed anything on this yet."
                   if circle else
                   "Follow friends to see what they vibe on this."))
    else:
        for tile in topics_mod.live_topics(now):
            if (tags & set(tile.tags)) or _on_interest(tile.query, set(), words):
                add(tile.query, tile.title, 0, "story", 0.0, angle=tile.subtitle)
        store = SCRIPT_CACHE if SCRIPT_CACHE is not None else build_cache()
        if store is not None:
            for entry in _visible_episodes(listener, store.recent(120)):
                text = f"{entry['query']} {entry.get('title') or ''}"
                if _on_interest(text, tags, words):
                    add(entry["query"], entry.get("title") or "",
                        entry["minutes"], "cache", entry["created"])
        for tile in topics_mod.TOPIC_BANK:
            if tags & set(topics_mod.topic_tags(tile)):
                add(tile.query, tile.title, 0, "bank", 0.0, angle=tile.subtitle)
        reason = "" if cards else "Nothing on this yet. Search it, and yours is the first."
    page = cards[offset:offset + limit]
    return {"label": name, "episodes": page,
            "more": len(cards) > offset + limit, "reason": reason}


@app.get("/api/sources")
async def episode_sources(
    request: Request,
    q: str = Query(..., description="What the listener asked"),
    minutes: Minutes = Query(DEFAULT_MINUTES, ge=1, le=10),
    context: str = Query("", description="Topic the listener just heard"),
    # As /api/audio's (§288): `SEARCH_MODE` decides when the client says
    # nothing, so this reads the key the episode was written under.
    search: bool | None = Query(None),
    # The reading the listener chose for a shared name (§426): part of the
    # episode's key, so every key-shaped request carries it.
    reading: str = Query("", max_length=200),
):
    """Who this episode's facts came from.

    Read from the cache under the same key the script is stored under, which
    is why it works on a replay: a cached episode has no `notes` to rebuild
    provenance from, so it is stored beside the sentences like `thread` is.

    **Nothing here has ever been in a prompt.** The evidence packet carries
    grades and never hostnames, deliberately - a domain in the packet is a
    domain the voice can read out. This is the display channel, and it must
    stay separate: showing sources in the app is not a reason to let the model
    cite them aloud. See `provenance.py`.
    """
    _read_limit(request)
    plan = _validated_plan(q, minutes, context, search, reading=reading)
    try:
        pipeline = _make_pipeline()
    except TTSUnavailable:
        return {"items": [], "retrievers": [], "count": 0, "known": False}
    raw = await pipeline.sources_for(plan)
    found = provenance_mod.Provenance.from_json(raw)
    body = found.as_dict()
    # An episode with no stored provenance is not an episode with no sources -
    # it may simply predate this, or have been answered from knowledge. Said
    # in words so the interface can tell the difference rather than rendering
    # an empty list as "no sources".
    body["known"] = bool(raw)
    return body


@app.get("/api/transcript")
async def episode_transcript(
    request: Request,
    q: str = Query(..., description="What the listener asked"),
    minutes: Minutes = Query(DEFAULT_MINUTES, ge=1, le=10),
    context: str = Query("", description="Topic the listener just heard"),
    # As /api/audio's (§288): `SEARCH_MODE` decides when the client says
    # nothing, so this reads the key the episode was written under.
    search: bool | None = Query(None),
    # The reading the listener chose for a shared name (§426): part of the
    # episode's key, so every key-shaped request carries it.
    reading: str = Query("", max_length=200),
):
    """The sentences this episode is made of, for live captions.

    Read from the cache under the same key the script is stored under, like
    `/api/sources` and `/api/next` - and for the same reason as both: what an
    episode *says* is only settled once the script has been written, which is
    after the audio response headers have gone out.

    **It never generates.** Captions that could trigger a write would be a
    second full Claude call for every episode somebody chose to read along
    with - the expensive half of an episode, paid twice for one listen. So the
    honest states are "here are the sentences" and "not written down yet", and
    `known` is which. An attachment episode is deliberately never cached, so
    it never has captions; that is a fact about privacy, not a failure.

    **It reads the live track first** (§107). The cache is written once, at the
    end, so on a first listen the sentences do not exist under this key until
    after the last word has been spoken - which is the one moment captions are
    no use. `live_captions` holds what has been handed to the voice so far, so
    the transcript builds up as it is read rather than arriving whole or not at
    all. Same key, so the two cannot describe different episodes, and the
    fallback order is the only one that can be right: a live track is *this*
    generation and the cache may hold an older one under the same key while a
    re-write is in flight.

    `done` is what stops the client asking. Without it "still being written"
    and "that was the whole episode" are the same answer, and the interface
    guessed at the difference with a poll count - six tries over twelve
    seconds, which is roughly a two-minute episode's script and nothing like a
    researched ten-minute one's, so every long episode read back as having no
    transcript at all.
    """
    _read_limit(request)
    plan = _validated_plan(q, minutes, context, search, reading=reading)
    try:
        pipeline = _make_pipeline()
    except TTSUnavailable:
        return {"sentences": [], "known": False, "live": False, "done": True,
                "starts": []}
    sentences, live, done = await pipeline.captions_for(plan)
    # Where each sentence starts in the audio, measured on the speaking path
    # (§127). Empty when unmeasured, and the interface then estimates as it
    # always did - so a missing timing is a less precise caption, never a
    # missing one.
    starts = await pipeline.caption_starts(plan) if live else []
    return {"sentences": sentences, "known": bool(sentences),
            "live": live, "done": done,
            "starts": starts if len(starts) == len(sentences) else []}


@app.get("/api/progress")
async def progress(
    request: Request,
    q: str = Query(..., description="What the listener asked"),
    minutes: Minutes = Query(DEFAULT_MINUTES, ge=1, le=10),
    context: str = Query("", description="Topic the listener just heard"),
    # Same reason as /api/audio: the answer is keyed on the episode, and the
    # key has to be built the way the audio request built it.
    search: bool | None = Query(None),
    # And for the same reason, the two that decide a browse tap's length
    # (§147): the audio request holds myFAM and DailyFAM to BROWSE_MINUTES,
    # so this has to as well or it asks about a different key.
    surface: str = Query("", max_length=16),
    topic_id: str = Query("", max_length=64),
    # The reading the listener chose for a shared name (§426): part of the
    # episode's key, so every key-shaped request carries it.
    reading: str = Query("", max_length=200),
):
    """Which of the loading screen's steps the episode being made has finished.

    The audio response cannot carry this: its status line is only sent once
    the first audio exists, which is after every step. So the loading screen
    asks here while it waits, the same side channel `/api/transcript` and
    `/api/next` already use, keyed the same way.

    `steps` is four booleans in waiting order - the brief, the retrieval, the
    writer's planning, the first sentence written - each set from the mark
    the pipeline records when that step really finishes, never from a
    timer. `cached` means the episode is a replay with nothing to write.
    `known` False means this worker is not making it; the interface then
    walks the list when the audio arrives, since audio means all of it
    happened.

    **It never generates** - it reads the live track and nothing else.
    """
    _read_limit(request)
    if _play_surface(surface, False, topic_id, context) in BROWSE_SURFACES:
        minutes = BROWSE_MINUTES
    plan = _validated_plan(q, minutes, context, search, reading=reading)
    try:
        pipeline = _make_pipeline()
    except TTSUnavailable:
        return dict(live_captions.read_progress(""), voice_wait=_voice_wait())
    return dict(await pipeline.progress_for(plan), voice_wait=_voice_wait())


def _voice_wait() -> float | None:
    """How long the voice may take to answer, in seconds, or None (§497).

    The loading screen's own limit used to be a flat 45 s from the tap, and a
    cold serverless worker alone takes longer than that (73 s measured on
    10.27): the app gave up on episodes the server was still making. A
    responsive server now tells it how long its voice is allowed, and the
    interface waits that long once the script is handed over - the number is
    `REMOTE_VOICE_TIMEOUT`, read here, never copied into the page. None for a
    voice on this machine, which has no cold start to wait out.
    """
    if settings.voice_backend != "remote":
        return None
    return float(settings.remote_voice_timeout)


#: The most of an earlier episode's script a follow-up's writer is shown:
#: all of a five-minute episode, with room.
HEARD_CHARS = 7000


def _heard_before(user: str, context: str, episode: str = "") -> str:
    """What the episode a Go Deeper follows said, or "".

    A follow-up used to be told only the *title* of what the listener had
    just heard, so it researched and wrote the same ground again - "not
    going deeper, just rephrasing what it said in the previous episode".
    This reads that episode's script from the cache (never writes, never
    calls a model): by the id the player was given for it (`heard=`), else
    - an installed client sends none - from the listener's own history, the
    most recent row carrying that title. "" when neither finds it, and the
    follow-up is written from the title alone, as before.
    """
    said, _ = _parent_episode(user, context, episode)
    return said


def _parent_key(user: str, context: str, episode: str = "") -> str:
    """The cache key of the episode a Go Deeper follows, or "" (see
    `_heard_before`). May raise; its callers catch."""
    key = ""
    if episode and parse_episode_id(episode) is not None:
        key = SCRIPT_CACHE.resolve_episode(episode)
    if not key and user and context:
        wanted = " ".join(context.split()).casefold()
        for row in SAVED.history(user, limit=40):
            if wanted not in (row["title"].casefold(), row["query"].casefold()):
                continue
            if row["episode"]:
                key = SCRIPT_CACHE.resolve_episode(row["episode"])
            if not key:
                key = _episode_key(_validated_plan(
                    row["query"], row["minutes"], row["context"])) or ""
            break
    return key or ""


#: At most this many of a parent's web addresses are carried to its Go Deeper.
HEARD_SOURCES = 40


def _parent_episode(user: str, context: str, episode: str = "") -> tuple:
    """(what the episode a Go Deeper follows said, the web addresses it was
    written from) - ("", ()) when it cannot be found (§693, §710).

    The addresses come from its stored provenance (`cache.sources`), so the
    follow-up's search can put those articles last and be written from what
    the parent never read. Never writes, never calls a model."""
    try:
        key = _parent_key(user, context, episode)
        if not key:
            return "", ()
        said = " ".join(SCRIPT_CACHE.script(key))[:HEARD_CHARS].strip()
        urls: list[str] = []
        try:
            stored = provenance_mod.Provenance.from_json(SCRIPT_CACHE.sources(key))
            # Each outlet's line, and the same outlet's other articles.
            for item in stored.items:
                urls += [u for u in [getattr(item, "url", "")]
                         + list(getattr(item, "also", []) or []) if u]
        except Exception:  # noqa: BLE001 - the script alone still helps
            log.warning("could not read the sources a follow-up follows",
                        exc_info=True)
        return said, tuple(dict.fromkeys(urls))[:HEARD_SOURCES]
    except HTTPException:
        return "", ()
    except Exception:  # noqa: BLE001 - never worth the follow-up itself
        log.exception("could not read what a follow-up follows; writing it "
                      "from the title alone")
        return "", ()


@app.get("/api/next")
async def next_thread(
    request: Request,
    q: str = Query(..., description="What the listener asked"),
    minutes: Minutes = Query(DEFAULT_MINUTES, ge=1, le=10),
    context: str = Query("", description="Topic the listener just heard"),
    # Same reason as /api/audio: this looks up a cache entry, and the entry it
    # looks for has to be keyed the same way the audio request keyed it.
    search: bool | None = Query(None),
    # A replay (Explore) plays whatever is kept, so it may read a kept row's
    # details; anything else plays a current one, and past its window the
    # kept row is the previous episode under this key (§143).
    cached_only: bool = Query(False),
    # The reading the listener chose for a shared name (§426): part of the
    # episode's key, so every key-shaped request carries it.
    reading: str = Query("", max_length=200),
):
    """The follow-up this listener is most likely to want, and the episode's
    own title.

    Both read from the script cache, so both cost no tokens and no time. Both
    are written by the model on trailing marker lines that are stripped before
    anything is spoken, and both are only known once the script is finished -
    which is after the audio response headers have gone out. Hence one lookup
    rather than a header on `/api/audio`.

    The thread is offered as a one-tap suggestion in Go Deeper: an episode that
    ends pointed at something specific is only half the job if acting on it
    still means composing a question into an empty box.

    The title replaces the typed question. Somebody who asked "what happened
    with the fed yesterday" was shown an episode called *What Happened With The
    Fed Yesterday* - their own words handed back with capital letters. The
    player opens on a provisional title derived from the question and swaps
    this in when it lands.

    An empty answer for either is normal - the script may not be cached, or the
    model may not have written that line - and the interface falls back to what
    it had.
    """
    _read_limit(request)
    plan = _validated_plan(q, minutes, context, search, reading=reading)
    try:
        pipeline = _make_pipeline()
    except TTSUnavailable:
        return {"thread": "", "threads": [], "title": "", "title_final": False,
                "summary": "", "explicit": False, "subject": ""}
    # `title_final` is what lets the player ask early: the brief's title is on
    # the live track before the first word (§127), and the interface keeps
    # asking until the writer's own has replaced it.
    return await pipeline.episode_meta(plan, current_only=not cached_only)


@app.get("/api/audio")
async def audio(
    request: Request,
    q: str = Query(..., description="What the listener asked"),
    minutes: Minutes = Query(DEFAULT_MINUTES, ge=1, le=10),
    fmt: str = Query("wav", pattern="^(wav|pcm|opus)$"),
    context: str = Query("", description="Topic the listener just heard, for a follow-up"),
    voice: str = Query("", description="Voice id from /api/voices"),
    # `None`, not False. An omitted parameter has to stay omitted all the way
    # to plan_episode: `bool = Query(False)` turns "the listener said nothing"
    # into "the listener said no", which is a different thing and beats
    # SEARCH_MODE=auto. The browser never sends this parameter, so with a
    # False default the freshness heuristic was consulted exactly never.
    # search=1 / search=0 still win, which is what opt-in means.
    search: bool | None = Query(None, description="Force research on (1) or off (0); "
                                                  "omit to let the question decide"),
    cached_only: bool = Query(False, description="Replay only; never generate. Used by Explore"),
    topic_id: str = Query("", max_length=64, description="Bank topic id, when played from myFAM"),
    attach: str = Query("", max_length=400, description="Attachment ids from /api/attach"),
    surface: str = Query("", max_length=16,
                         description="Where the tap came from: search, myfam, "
                                     "dailyfam, explore, share or other"),
    episode: str = Query("", max_length=80,
                         description="A heard episode's id (X-FAM-Episode) to "
                                     "replay exactly; never generates (§173)"),
    own: bool = Query(False, description="The question is the listener's own "
                                         "words (a typed Go Deeper), held to "
                                         "their AI answer like a search"),
    link: bool = Query(False, description="With fmt=opus: a replay may be answered "
                                          "with a signed link to its kept audio "
                                          "in the bucket (§252)"),
    link_failed: bool = Query(False, description="This stream is the fallback "
                                                 "for a link that would not play"),
    reconnect: bool = Query(False, description="The web player asking again "
                                               "for an episode whose stream broke "
                                               "part-way (§685): the play was "
                                               "recorded by the first request"),
    private: bool = Query(False, description="A private search (searchFAM's "
                                             "incognito, §282): the play is not "
                                             "recorded and what it writes is on "
                                             "no feed and names no author"),
    # The reading the listener chose for a shared name (§426): part of the
    # episode's key, so every key-shaped request carries it.
    reading: str = Query("", max_length=200),
    # A client that can ask which reading of a shared name the listener
    # means (§426). An older client never sends it and gets the likeliest.
    ask_reading: bool = Query(False),
    # §447: the listener picked this search's voice on purpose. Without it a
    # cached search plays in the voice its audio is already kept in.
    voice_picked: bool = Query(False, description="The voice was picked for "
                                                  "this search, not left as it was"),
    # §656: the myFAM mix this episode is played from, so a free listener's
    # half of it can be counted. An older client never sends it.
    mix: str = Query("", max_length=64, description="The mix this is played from"),
    # The episode a Go Deeper follows, by its id (`X-FAM-Episode`), so the
    # follow-up is written knowing what that one said. An older client
    # never sends it; the listener's history is asked by title instead.
    heard: str = Query("", max_length=80, description="The id of the episode "
                                                      "this follow-up follows"),
):
    """Stream the episode.

    `fmt=wav` prefixes a live-stream WAV header so a plain <audio> tag works.
    `fmt=pcm` sends bare samples for the Web Audio player, which schedules
    chunks itself and therefore starts sooner and seeks better.
    `fmt=opus` (§242) sends the same audio as "fam-opus v1" - Opus packets,
    length-prefixed, then an end marker with the true length
    (`audio_codec`) - when this server can; otherwise PCM, without the
    `X-FAM-Audio-Format: opus` header, which is how the player knows.
    `link=1` with `fmt=opus` (§252): a replay whose Opus is in the bucket is
    answered with JSON - a signed link to the Ogg Opus file, its length and
    captions - and `X-FAM-Audio-Link: 1`; the player reads the file from R2
    and decodes it exactly as it decodes the stream. Anything else streams.
    """
    # Every request answers to the cheap ceiling. The pace on top of it is for
    # requests that can actually spend a model call.
    _read_limit(request)
    user = _listener(request)
    where = _play_surface(surface, cached_only, topic_id, context)
    # §147: only searchFAM offers a length. Every myFAM and DailyFAM episode
    # is `BROWSE_MINUTES`, whatever an older client sends, because minutes are
    # in the cache key and the background editions are written at that length.
    if where in BROWSE_SURFACES:
        minutes = BROWSE_MINUTES
    minutes = min(minutes, entitlements.max_minutes(_tier(request),
                                                    settings.max_minutes))
    plan = _validated_plan(q, minutes, context, search, cached_only,
                           _attachments_for(user, attach), reading=reading)
    if ask_reading:
        plan = dataclasses.replace(plan, ask_reading=True)
    # A Go Deeper is written knowing what the episode it follows said, so
    # it goes past it rather than rewording it. Never for a replay.
    if plan.context and not (cached_only or episode):
        said, read = _parent_episode(user, plan.context, heard)
        if said or read:
            plan = dataclasses.replace(plan, heard=said, heard_sources=read)
    # A myFAM or DailyFAM tap: content-driven length (rule:content-driven-
    # length). Search and Go Deeper (a `context`) are never touched, and the
    # key - minutes included - is unchanged, so the edition's script is found.
    if where in BROWSE_SURFACES and not plan.context and not plan.attachments:
        import episode_length

        plan = episode_length.apply_mode(plan, where)
    # A reviewer took this episode down (moderation.py, §226): it plays for
    # nobody - not from a share, a rail, a replay, or written again.
    if _episode_target(q, minutes) in MODERATION.hidden_episodes():
        raise HTTPException(status_code=410, detail="This episode was removed.")
    if episode:
        # The listening history replaying what was heard (§173): that
        # episode, current or not, or a 409 - never a new one.
        if parse_episode_id(episode) is None or attach:
            raise HTTPException(status_code=400, detail="Unknown episode.")
        plan = dataclasses.replace(plan, episode=episode)

    # A replay-only request - Explore, and any card played from it - provably
    # cannot spend a model call, so pacing it only stops someone swiping a feed
    # at a normal speed, which is exactly what the feed is for. Neither can a
    # request whose script is already written: the pipeline replays the stored
    # sentences. That second case is the ordinary one the old code got wrong -
    # tapping the episode you are listening to, or switching voice, which
    # reuses the script *by design* (PROBLEMS.md 70).
    if not (cached_only or episode or _already_written(plan)):
        # Before anything is sent anywhere: a listener's own words reach the
        # AI provider only with their yes (5.1.2(i), `consent.py`). A replay
        # or a written script sends nothing, so it never asks.
        if _sends_listener_words(where, context, attach, topic_id, own):
            _require_ai_consent(request, user)
        _rate_limit(request)

    # After validation, so a malformed request never costs an allowance, and
    # before anything expensive starts. An Explore replay counts against a
    # different, looser allowance because it provably cannot write a script -
    # the pipeline refuses - so it costs GPU seconds and nothing else.
    #
    # `episode_key` is *which* episode, so the allowance counts episodes and
    # not requests. Five taps on one question used to spend a free listener's
    # whole day and then answer 429 to everything - for one episode, which they
    # had already paid for on the first tap.
    if mix and not cached_only and not episode:
        _take_half_a_mix(request, user, mix, _episode_key(plan))
    reserved = _reserve(request, "explore" if cached_only else "episode",
                        episode_key=_episode_key(plan),
                        # Whether this spends the week's one search is decided
                        # from what the play is, never from what the client
                        # calls it (§656 review).
                        surface=_spend_surface(user, plan, where, topic_id,
                                               context, mix, cached_only))

    try:
        pipeline = _make_pipeline(_episode_voice(user, where, plan, voice, voice_picked),
                                  author=user)
    except TTSUnavailable as exc:
        # The server cannot speak at all. Nothing was generated and nothing was
        # billed, so the allowance goes back - this is the machine being
        # broken, not the listener spending.
        pipeline_errors.record("episode", "no voice", str(exc), plan.query)
        _refund(reserved, user)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    # Stamped on anything this writes to the shared cache, so Explore can be
    # searched episodes and nothing else (§147).
    pipeline.origin = where
    # A private search (§282) writes as an episode nobody searched and
    # nobody wrote: `recent` never lists it, so it reaches no Explore feed,
    # rail or trending search, and no friends rail can name its author.
    #
    # Searches and Go Deepers only (§285): the episodes a listener's own
    # question writes. Anything else is a shared tile, kept for everyone.
    # Private search left on in Settings is honoured here too, so an
    # installed client that never sends the flag cannot make it public.
    private = _may_be_private(where, context, topic_id) and (
        private or bool(user and _has_account(request)
                        and PREFS.get(user).private_search))
    if private:
        pipeline.origin = cache_mod.PRIVATE_ORIGIN
        pipeline.author = ""

    # **A guest's tap on the sample pages costs nothing** (at the owner's
    # direction). myFAM and the DailyFAM example playlist are the evergreen
    # bank for a guest, and one of those tiles plays only when its script is
    # current and its audio is already kept - which is read out of SQLite and
    # never reaches Claude or RunPod. Anything else is refused *here*, before
    # the GPU is woken and before a word is written, with a reason the
    # interface turns into the sign-up screen. Refunded, because nothing was
    # spent.
    if _guest_play_gated(request, where, topic_id):
        stored = getattr(pipeline, "has_stored_audio", None)
        if stored is None or not await stored(plan):
            _refund(reserved, user)
            raise HTTPException(status_code=403, detail=GUEST_GATE_MESSAGE,
                                headers={"X-FAM-Refused-By": "account"})
        # Kept, so it plays only what is kept (§237): a bucket that does
        # not answer stops the episode rather than waking the GPU.
        pipeline.stored_only = True

    # §252: a replay read straight from the bucket. After every gate and the
    # allowance, so a link is spent exactly as a stream would be; before
    # the GPU is woken, because nothing will be voiced.
    if link_failed:
        _AUDIO_LINKS["fallbacks"] += 1
        log.warning("a link to kept audio would not play; streaming instead")
    elif (link and fmt in ("opus", "pcm") and settings.audio_links
          and audio_codec_mod.can_stream(pipeline.engine.sample_rate)):
        # `can_stream` is AUDIO_STREAM_OPUS too: "always PCM" means no Opus
        # file either. `fmt=pcm&link=1` (§294) is a player that cannot
        # decode an Opus stream but can decode the whole file: it streams
        # PCM when there is no file, and is handed the link when there is.
        linked = await pipeline.stored_link(plan, settings.audio_link_seconds)
        if linked is not None:
            _AUDIO_LINKS["issued"] += 1
            return await _linked_audio(request, user, plan, pipeline, linked,
                                       topic_id=topic_id, context=context,
                                       cached_only=cached_only, attach=attach,
                                       private=private)

    # Ask for a GPU now, before Claude has written a word.
    #
    # A serverless worker that has scaled to zero pays container boot plus a
    # ~10s model load on its first job. Firing that here means it happens
    # *alongside* script generation instead of in front of the first chunk -
    # which is CLAUDE.md's rule that latency is answered by starting earlier
    # rather than by filling the gap, applied to the one wait this split adds.
    # It is a hint: `wake()` never raises and never blocks, and a miss costs
    # only the cold start it was trying to hide.
    #
    # Not for an episode whose audio is already kept (§132): it will be read
    # out of the database, and a GPU booted for it is a bill for nothing.
    stored = getattr(pipeline, "has_stored_audio", None)
    if stored is None or not await stored(plan):
        _wake_remote_voice(force=True)
    elif fmt == "pcm" and not link_failed:
        # A replay sent through this server as PCM (§294): every byte of
        # it is Render bandwidth. Counted beside the links, so health says
        # how many players still cannot take one.
        _AUDIO_LINKS["pcm_replays"] += 1

    stats = GenerationStats()
    started = time.monotonic()
    # The player must be told the engine's real rate, not the configured one.
    sample_rate = pipeline.engine.sample_rate
    # §242: Opus only where it can be carried; anything else is PCM, as before.
    stats.opus = fmt == "opus" and audio_codec_mod.can_stream(sample_rate)

    source = pipeline.stream_wav(plan, stats) if fmt == "wav" else pipeline.stream_pcm(plan, stats)

    # Pull chunks until real audio exists BEFORE returning a response. Once the
    # first byte is sent the status code is fixed, so a failure after that point
    # can only be logged - which is how a broken API key used to arrive at the
    # browser as a successful, silent, empty episode. Priming here means such a
    # failure becomes a proper error the interface can show.
    primed: list[bytes] = []
    preroll_bytes = int(PREROLL_SECONDS * sample_rate * 2)
    # Instrumentation only - nothing below changes what is served. These are
    # the marks that turn the interval between "audio exists" and "the client
    # has a byte" from an invisible cost into a measured one.
    first_pcm_at: float | None = None
    preroll_at: float | None = None
    first_byte_at: float | None = None
    chunks_primed = 0
    try:
        async for chunk in source:
            primed.append(chunk)
            chunks_primed += 1
            if first_pcm_at is None and audio_codec_mod.pcm_len(chunk) > WAV_HEADER_BYTES:
                first_pcm_at = time.monotonic() - started
            if sum(audio_codec_mod.pcm_len(c) for c in primed) - WAV_HEADER_BYTES >= preroll_bytes:
                preroll_at = time.monotonic() - started
                break
    except ReadingNeeded as exc:
        # A name that means two things (decided item 15, §426): stopped after
        # the brief, before anything was searched. Nothing was heard, so the
        # episode is not charged - the brief was FAM's spend, as with
        # `NoEvidence` - and the readings go back to be asked. 300, Multiple
        # Choices, and only to a client that sent `ask_reading=1`.
        _record_usage(user, stats.usage,
                      surface=_surface(cached_only, topic_id, context),
                      minutes=plan.minutes, audio_seconds=0.0, cache_hit=False)
        _refund(reserved, user)
        return JSONResponse(status_code=300, content={
            "detail": str(exc), "readings": list(exc.readings),
            "likeliest": exc.likeliest})
    except NotCached as exc:
        # Expected, not a fault: the entry expired between listing and tapping.
        # The interface drops the card and moves on.
        _refund_if_unspent(reserved, user, stats.usage)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except NoEvidence as exc:
        # FAM refused rather than guessing: every retriever came back empty on
        # a question that turns on current facts (§109). The listener heard
        # nothing, so they are not charged for an episode - and this one is
        # refunded *whatever was billed*, which is the exception to the rule
        # below. Research and the brief did spend money, but the spend was a
        # decision FAM made and then declined to deliver on; charging a
        # listener for a retrieval outage would let one bad afternoon at a
        # search vendor eat a free tier's whole day.
        log.warning("refused an episode for lack of evidence: %s", exc)
        _record_usage(user, stats.usage,
                      surface=_surface(cached_only, topic_id, context),
                      minutes=plan.minutes, audio_seconds=0.0,
                      cache_hit=False)
        _refund(reserved, user)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        log.exception("generation failed before any audio was produced")
        pipeline_errors.record("episode", "failed before any audio",
                               friendly_error(exc), plan.query,
                               pipeline_errors.severity_for(exc))
        # A failure is not a refund. Research may already have been billed, and
        # a retry loop against a broken key would otherwise be the cheapest
        # thing in the ledger while being the most expensive thing on the
        # invoice.
        _record_usage(user, stats.usage,
                      surface=_surface(cached_only, topic_id, context),
                      minutes=plan.minutes, audio_seconds=stats.voiced_seconds,
                      cache_hit=stats.cache == "hit")
        # Same rule as the ledger above: refunded only if nothing was billed.
        _refund_if_unspent(reserved, user, stats.usage)
        raise HTTPException(status_code=502, detail=listener_error(exc)) from exc

    # `stats.sentences` is the honest test: silence is bytes, but it is not an
    # episode. A script that came back empty must not be served as one.
    if stats.sentences == 0 or sum(audio_codec_mod.pcm_len(c) for c in primed) <= WAV_HEADER_BYTES:
        log.error("generation produced no audio for %r", plan.query)
        pipeline_errors.record("episode", "no speech", "the episode came back "
                               "with no audio in it", plan.query)
        # The listener heard nothing, so they are not charged for an episode.
        # This was the one failure path with no refund on it at all, which on a
        # server whose voice had gone away cost a free listener their whole day
        # in silent 502s and then answered 429 until midnight UTC.
        _refund_if_unspent(reserved, user, stats.usage)
        raise HTTPException(
            status_code=502,
            detail="The episode came back with no speech in it. Check the server "
            "log, and that ANTHROPIC_API_KEY is set and a speech engine is installed.",
        )

    # Where the wait in front of the first word went, one step at a time, at
    # the moment it is known - this line is written when the first audio
    # exists, not when the episode ends minutes later, so a slow episode can
    # be read off the deploy's log while it is still playing.
    if stats.cache != "hit":
        log.info("%s", stats.marks.stage_report(plan.query))
        # The whole wait, for /admin's pipeline timing (§270).
        waited = stats.marks.stages().get("first audio")
        if waited is not None:
            pipeline_errors.step("first audio", "listener", "ok", waited)
    primed_bytes = max(0, sum(audio_codec_mod.pcm_len(c) for c in primed) - WAV_HEADER_BYTES)
    primed_seconds = primed_bytes / (sample_rate * 2)
    # §242: a kept Opus episode arrives already framed; anything else is
    # encoded here, at the edge, 20 ms at a time as it streams.
    # An encoder that will not open (a PyAV built without libopus) answers in
    # PCM, which the header then says: the episode is already reserved and
    # primed, and a 500 here would spend it on nothing.
    encoder = None
    if stats.opus and not stats.opus_passthrough:
        try:
            encoder = audio_codec_mod.OpusStream(sample_rate)
        except Exception:  # noqa: BLE001
            log.exception("Opus encoder would not open; answering in PCM")
            stats.opus = False

    async def wire(chunk: bytes) -> bytes:
        # Encoding is ~5 ms of CPU per second of audio: off the event loop,
        # like the decode beside it, so one replay never stalls every request.
        if encoder is None:
            return chunk
        return await asyncio.to_thread(encoder.feed, chunk)

    async def body():
        nonlocal first_byte_at
        finished = False
        try:
            for chunk in primed:
                if first_byte_at is None:
                    first_byte_at = time.monotonic() - started
                yield await wire(chunk)
            async for chunk in source:
                if await request.is_disconnected():
                    log.info("client disconnected; abandoning generation")
                    break
                yield await wire(chunk)
            else:
                finished = True
            if encoder is not None and finished:
                # The tail and the true length: only for a whole episode, so
                # a stream cut short never claims to be complete.
                yield await asyncio.to_thread(encoder.close)
        except Exception:
            # Past the first byte the status code is already sent, so this can
            # only be logged. The player detects the short stream and says so.
            log.exception("audio stream failed mid-flight")
            pipeline_errors.record("episode", "stream broke mid-flight",
                                   "the listener heard part of it", plan.query)
        finally:
            # The two times that only exist once the episode is over, in the
            # same plain form as the per-step list written at first audio.
            if stats.cache != "hit":
                wrote = stats.marks.span("claude_start", "claude_complete")
                log.info(
                    "episode finished q=%r\n  writer finished writing      %s\n"
                    "  whole request, start to end  %.2fs",
                    plan.query,
                    "did not finish" if wrote is None else f"{wrote:.2f}s",
                    time.monotonic() - started)
            log.info(
                "episode q=%r %s wall=%.1fs preroll=%.2fs chunks_primed=%d "
                "audio_primed=%.2fs first_pcm=%s preroll_satisfied=%s "
                "first_byte=%s marks=%s",
                plan.query, stats.as_dict(), time.monotonic() - started,
                PREROLL_SECONDS, chunks_primed, primed_seconds,
                _ms(first_pcm_at), _ms(preroll_at), _ms(first_byte_at),
                json.dumps(stats.marks.to_dict(), default=str),
            )
            refile_play()
            # Kept as long as the history row written at first audio shows
            # it (§173): that row could not pin a row that did not exist yet.
            if play_row and write_pending and stats.episode:
                _pin_heard(stats.episode)
            # The ledger row, written last, when the numbers are final.
            #
            # Here and not at the model call because this is the only place
            # that knows *whose* episode it was - and the id comes from
            # `_listener(request)`, the session cookie, never a parameter,
            # which is the settled rule for anything per-listener.
            #
            # A disconnect mid-stream still records: the money was spent
            # whether or not it was listened to, and a ledger that only counts
            # completed plays under-reports exactly the abusive pattern of
            # starting many episodes and finishing none.
            #
            # Except a link's fallback that replayed kept audio (§252): the
            # link already wrote this tap's row, and this one spent nothing.
            if not (link_failed and stats.cache == "hit" and stats.audio == "stored"):
                def ledger() -> None:
                    _record_usage(
                        user, stats.usage,
                        surface=_surface(cached_only, topic_id, context),
                        minutes=plan.minutes, audio_seconds=stats.voiced_seconds,
                        cache_hit=stats.cache == "hit",
                    )
                # Saved, shared or vibed and left part-way (§614): still
                # being written and voiced, so its row waits for the finish.
                if stats.detached:
                    stats.after_background.append(ledger)
                else:
                    ledger()

    # Recorded here rather than client-side: audio is being served, so the
    # play is a fact. A dropped event costs one weak signal, never the episode.
    # Both writes sit after the plan and the pipeline are ready and before the
    # response object is built, so neither is in front of the first word.
    # A guest's play is served and not remembered (§127): nothing the
    # algorithm learns is kept anywhere but an account.
    # Recorded now, as it always was - the play is a fact the moment audio
    # is served, and myFAM drawn while it plays must already know it was
    # heard. **An episode being written is then re-filed once it has been**
    # (§209): its category is the writer's last line, so the row logged here
    # can only carry the question's keyword tags; the stream's `finally`
    # corrects that same row (`EventStore.retag`) once the episode it played
    # is stored, so the first play of an episode is filed like every later
    # one. Only when that exact episode was stored - a listener who left
    # before it was keeps the keyword tags rather than borrowing the
    # category of an older episode under the same key.
    play_row = None
    write_pending = stats.cache != "hit"
    # A link's fallback (§252) was already recorded when the link was made:
    # one tap is one play, however many requests it took to sound.
    # A stream that broke and was asked for again (§685) is the same play -
    # and a failure, so /admin counts it ([failures-visible]).
    if reconnect:
        pipeline_errors.record(
            "episode", "stream broke; the player asked again",
            "the listener's connection dropped part-way and the web player "
            "reconnected by the episode's id", plan.query,
            severity=pipeline_errors.NOTICE)
    if (user and _remembers(request) and not link_failed and not reconnect
            and not private):
        SOCIAL.seen(user)
        play_row = EVENTS.record(
            topics_mod.Event(
                user, "play", topic_id, plan.query,
                # Through `tags_for_id`, which is the one definition of where
                # a tile's tags live. This used to read the bank directly and
                # fall through to the words of the question, which quietly
                # skipped the other three inventories - the startup set is the
                # case that makes it matter, because a cold start's *first*
                # play is the one event that decides whether the ranker ever
                # learns anything, and those queries carry none of the
                # keywords their facet is matched on.
                _event_tags(topic_id, plan.query, plan.minutes, stats.episode),
            )
        )

    def refile_play() -> None:
        if not (play_row and write_pending and stats.episode
                and SCRIPT_CACHE is not None):
            return
        try:
            if not SCRIPT_CACHE.resolve_episode(stats.episode):
                return
            EVENTS.retag(play_row, _event_tags(topic_id, plan.query,
                                               plan.minutes, stats.episode))
        except Exception:  # noqa: BLE001 - a label, never the episode
            log.exception("could not re-file a play under its category")

    media_type = ("audio/wav" if fmt == "wav"
                  else "audio/x-fam-opus" if stats.opus else "audio/L16")
    opus_headers = ({"X-FAM-Audio-Format": "opus",
                     "X-FAM-Opus-Preskip": str(stats.opus_preskip if stats.opus_passthrough
                                               else encoder.preskip)}
                    if stats.opus else {})
    return StreamingResponse(
        body(),
        media_type=media_type,
        headers={
            **opus_headers,
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",  # tell nginx not to buffer the stream
            "X-Sample-Rate": str(sample_rate),
            "X-Requested-Seconds": str(plan.target_seconds),
            # Whether this was a replay. The loading screen walks its steps
            # only for an episode that was actually written (§148) - a replay
            # has no steps, and holding one for ten seconds to check off work
            # nobody did would be the filler this app deletes.
            "X-FAM-Cache": stats.cache or "",
            # Which episode this is (§173): the listening history keeps it,
            # so a row replays this episode rather than re-asking.
            "X-FAM-Episode": stats.episode,
            # Whether a device may keep this audio for offline listening
            # (§161): the same test the server's own audio cache uses - a
            # production voice, a real script, not an attachment - so a
            # placeholder tone from an outage is never kept on a phone.
            "X-FAM-Keepable": "1" if (getattr(pipeline.engine, "keeps_audio", False)
                                      and not DEMO_MODE and not attach) else "0",
            # Measurement headers. Additive: the player reads none of them,
            # and `tools/preroll_sweep.py` reads all of them.
            "X-Preroll-Seconds": f"{PREROLL_SECONDS:g}",
            "X-Chunks-Primed": str(chunks_primed),
            "X-Audio-Primed-Seconds": f"{primed_seconds:.3f}",
            "X-First-PCM-Seconds": f"{first_pcm_at:.4f}" if first_pcm_at is not None else "",
            "X-Preroll-Satisfied-Seconds": f"{preroll_at:.4f}" if preroll_at is not None else "",
            # The same breakdown the `stages` log line prints, for a client
            # that can read headers - `tools/pod_episode.py` does. Complete by
            # now: every stage ends at or before the first synthesis, which is
            # what the preroll above waited for.
            "X-Stage-Seconds": json.dumps(
                {k: round(v, 3) for k, v in stats.marks.stages().items()},
                separators=(",", ":")),
            # The episode's own marks, so a client-side probe can read the
            # server's view of the same request rather than inferring it.
            "X-Episode-Marks": json.dumps(stats.marks.summary(), default=str),
        },
    )


#: Links handed out for replays (§252), and streams that were a link's
#: fallback - the player asks again with `link_failed=1` when the file would
#: not play (a bucket without CORS for this site, an object gone). Reported
#: in `/api/health`, since nothing else on the server would ever see it.
#: `pcm_replays` (§294) are replays still streamed as PCM through this server.
_AUDIO_LINKS = {"issued": 0, "fallbacks": 0, "pcm_replays": 0}


async def _linked_audio(request: Request, user: str, plan, pipeline, linked: dict,
                        *, topic_id: str, context: str, cached_only: bool,
                        attach: str, private: bool = False) -> JSONResponse:
    """A replay answered with a link to its kept audio (§252).

    Everything a streamed replay does except send the bytes: the play is
    recorded and remembered, the ledger row written (a replay voices
    nothing), and the headers the player reads are the same; the play
    count, captions and title are `PodcastPipeline.stored_link`'s. The body says where the Ogg Opus
    file is, until when, its true length, and the sentences and starts in it.
    """
    sample_rate = int(linked["sample_rate"])
    seconds = linked["frames"] / sample_rate if sample_rate else 0.0
    if user and _remembers(request) and not private:
        SOCIAL.seen(user)
        EVENTS.record(topics_mod.Event(
            user, "play", topic_id, plan.query,
            _event_tags(topic_id, plan.query, plan.minutes, linked["episode"])))
    _record_usage(user, GenerationStats().usage,
                  surface=_surface(cached_only, topic_id, context),
                  minutes=plan.minutes, audio_seconds=0.0, cache_hit=True)
    log.info("episode q=%r replayed by link (%.1fs, %s)", plan.query, seconds,
             linked["object_key"])
    return JSONResponse(
        {"link": linked["url"], "expires": linked["expires"],
         "format": "ogg-opus", "frames": linked["frames"],
         "sentences": linked["sentences"], "starts": linked["starts"]},
        headers={
            "X-FAM-Audio-Link": "1",
            "Cache-Control": "no-store",
            "X-Sample-Rate": str(sample_rate),
            "X-Requested-Seconds": str(plan.target_seconds),
            "X-FAM-Cache": "hit",
            "X-FAM-Episode": linked["episode"],
            "X-FAM-Keepable": "1" if (getattr(pipeline.engine, "keeps_audio", False)
                                      and not DEMO_MODE and not attach) else "0",
        })


#: The credential that gates the usage report. Absent by default, and absent
#: means the endpoint does not exist rather than that it is open: this data is
#: every listener's spending history, and an endpoint that is protected only
#: when somebody remembers to protect it is not protected.
ADMIN_TOKEN = os.environ.get("FAM_ADMIN_TOKEN", "").strip()


def _admin_accounts() -> set[str]:
    """Who is an admin by *account*: `FAM_ADMIN_ACCOUNTS`, comma separated.

    Each entry is an email address, a phone number or a listener id, matched
    against the signed-in account - so an admin opens `/admin` signed in to
    the app like anybody else, with no token to paste. Read at call time, so
    adding somebody is an environment edit and a restart, never a code change.
    Nothing is an admin by default: an unset variable is an empty set.
    """
    raw = os.environ.get("FAM_ADMIN_ACCOUNTS", "")
    return {part.strip().lower() for part in raw.split(",") if part.strip()}


def _admin_configured() -> bool:
    return bool(ADMIN_TOKEN or _admin_accounts())


def _unclaimed_admin_entries() -> int:
    """How many `FAM_ADMIN_ACCOUNTS` entries no account holds (§620).

    An admin is whoever's account carries a listed address, and an address is
    never verified: FAM sends nothing to prove one. So a listed email or
    number with **no account** is an admin seat for whoever registers it
    first - reproduced as join with the address, set a first password, sign
    in to `/admin`. Every listed address must already belong to the admin it
    names. This counts the ones that do not, for the boot log and the
    dashboard's sign-in; it never says which, to anybody.
    """
    unclaimed = 0
    for entry in _admin_accounts():
        try:
            if "@" in entry or re.fullmatch(r"[+\d][\d\s().\-]{6,}", entry):
                held = ACCOUNTS.user_id_for(entry)
            else:
                # A listener id, lower-cased as `_allowed_admin` compares it.
                row = ACCOUNTS._conn().execute(  # noqa: SLF001 - one read
                    "SELECT 1 FROM accounts WHERE lower(user_id) = ?",
                    (entry,)).fetchone()
                held = bool(row)
        except Exception:  # noqa: BLE001 - unreadable is not unclaimed
            log.exception("could not check an admin entry")
            continue
        if not held:
            unclaimed += 1
    return unclaimed


def _warn_unclaimed_admins() -> None:
    """Say it at boot, where the deploy log is read. Never raises."""
    try:
        missing = _unclaimed_admin_entries()
    except Exception:  # noqa: BLE001
        log.exception("could not check FAM_ADMIN_ACCOUNTS")
        return
    if missing:
        log.error(
            "FAM_ADMIN_ACCOUNTS lists %d address(es) that no account holds. "
            "An address is not verified, so whoever registers one becomes an "
            "admin: create those accounts now, or take the entries out.", missing)


#: The admin page's own session cookie. Signing in to the app is not signing
#: in to `/admin`: the dashboard asks for an admin's email and password every
#: time, and what that mints is a session held here and nowhere else - so a
#: phone left signed in to FAM is not a phone that can read every store.
#:
#: **And it never keeps you signed in** (27/09 packet, at the owner's
#: direction). Loading `/admin` ends whatever admin session the browser was
#: holding, so the page opens on the form every time; the cookie has no
#: max-age, so it dies with the browser too. It lives only as long as the one
#: open page that signed in - the page's own refreshes ride on it.
ADMIN_COOKIE = "fam_admin"


def _admin_listener(request: Request):
    """Whoever the admin cookie belongs to, or None. Never the app session."""
    token = request.cookies.get(ADMIN_COOKIE, "")
    if not token:
        return None
    return ACCOUNTS.listener_for(token)


def _allowed_admin(listener) -> bool:
    if listener is None or not listener.is_authenticated:
        return False
    allowed = _admin_accounts()
    if not allowed:
        return False
    mine = {listener.user_id.lower(), (listener.email or "").lower(),
            (listener.phone or "").lower()} - {""}
    return bool(mine & allowed)


def _is_admin_account(request: Request) -> bool:
    """Signed in to `/admin` with an admin's email and password."""
    return _allowed_admin(_admin_listener(request))


def _admin_request(request: Request) -> bool:
    """Whether this request carries an admin credential - either one."""
    if _is_admin_account(request):
        return True
    if not ADMIN_TOKEN:
        return False
    sent = (request.headers.get("x-admin-token")
            or request.headers.get("authorization", "").removeprefix("Bearer ").strip())
    return bool(sent) and hmac.compare_digest(sent, ADMIN_TOKEN)


def _require_admin(request: Request) -> None:
    """The admin credential or an admin account, or a 404.

    404 rather than 401: an unconfigured deployment should not advertise that
    it has a billing endpoint at all, and a wrong token should not tell the
    person holding it that they got the path right.

    Two ways in, one rule. `FAM_ADMIN_TOKEN` is for a machine or a terminal;
    `FAM_ADMIN_ACCOUNTS` names the accounts that are admins, checked against
    the admin session `/api/admin/login` minted from that account's email and
    password - never against the app's own session, and never against
    anything the client says about itself.
    """
    if _is_admin_account(request):
        return
    if not ADMIN_TOKEN:
        raise HTTPException(status_code=404, detail="Not found")
    sent = (request.headers.get("x-admin-token")
            or request.headers.get("authorization", "").removeprefix("Bearer ").strip())
    if not sent or not hmac.compare_digest(sent, ADMIN_TOKEN):
        raise HTTPException(status_code=404, detail="Not found")


@app.get("/api/admin/memory")
async def admin_memory(request: Request, census: bool = False,
                       trim: bool = True) -> dict:
    """Where the resident memory is (§331, `memory_report.py`): glibc's
    count of bytes in use and held free, then a `malloc_trim` and what it
    gave back; with `?census=1`, this project's largest globals. Asked of
    the running process, by an admin, never on a timer."""
    _require_admin(request)
    import memory_report
    out = await asyncio.to_thread(memory_report.report, trim, census)
    # What the server saw of itself while nobody was looking (§334).
    out["watch"] = memory_report.watch_state()
    return out


@app.get("/api/usage")
async def usage(
    request: Request,
    days: float = Query(30.0, gt=0, le=3650, description="Window, ending now"),
    top: int = Query(10, ge=1, le=100, description="How many top listeners"),
    flagged: bool = Query(False, description="Also run the abuse thresholds"),
) -> dict:
    """The billing and usage report, on demand.

    Everything `tools/usage_report.py` prints, as JSON, so the same numbers are
    available to a dashboard, a finance spreadsheet and a person at a terminal
    without three implementations disagreeing about what a month is.

    Not paced by `_rate_limit`: it makes no model call, and an operator pulling
    a report should not be competing with listeners for the generation budget.
    """
    _require_admin(request)
    now = time.time()
    report = METER.report(since=now - days * 86400, until=now, top=top)
    if flagged:
        report["flagged"] = metering.suspects(METER)
    return report


@app.get("/api/admin/financials.xlsx", include_in_schema=False)
def admin_financials(request: Request) -> Response:
    """The finance workbook (`financials.py`), built from the stores now.

    Built on request rather than on a timer, so a copy downloaded today has
    today's spend in it and nothing has to remember to run. Reads only - no
    model, no network - so it is as safe on staging as `/api/usage`.
    """
    _require_admin(request)
    import financials

    now = time.time()
    return Response(
        content=financials.build(now),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition":
                 f'attachment; filename="{financials.filename(now)}"',
                 "Cache-Control": "no-store"})


@app.get("/api/admin/financials/daily.json", include_in_schema=False)
def admin_financials_daily(request: Request) -> JSONResponse:
    """The finance workbook's Daily Spend rows, for the Google Sheet.

    `tools/financials_apps_script.gs`, pasted into the sheet, fetches this
    each morning with the admin token and replaces its Daily Spend tab, so
    the sheet's Costs and Projections follow production without a download.
    """
    _require_admin(request)
    import financials

    now = time.time()
    return JSONResponse(
        {"as_of": time.strftime("%Y-%m-%d", time.gmtime(now)),
         "columns": ["date", "episodes", "claude_usd", "web_search_usd", "gpu_usd",
                     "pictures_usd"],
         "rows": financials.daily_rows(now)},
        headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- replay
#
# Staging spends nothing, so it cannot write a real episode (§172). It can
# replay one: `tools/replay_episodes.py` reads kept episodes out of one
# deployment and writes them into a zero-spend one, script and audio together,
# without `author`. Admin-only at both ends, like every endpoint that reads
# the stores whole.


def _replay_cache():
    if not hasattr(SCRIPT_CACHE, "export_episode"):
        raise HTTPException(status_code=501, detail=(
            "This deployment's script cache is not the SQLite one, so it has no "
            "kept episodes to move."))
    return SCRIPT_CACHE


@app.get("/api/admin/episodes")
async def admin_episodes(request: Request,
                         limit: int = Query(50, ge=1, le=500)) -> dict:
    """The most-played kept episodes, for choosing what to replay."""
    _require_admin(request)
    return {"episodes": _replay_cache().export_keys(limit)}


@app.get("/api/admin/episodes/{key}")
async def admin_episode_export(key: str, request: Request) -> dict:
    """One kept episode, whole: its script row and every voiced copy."""
    _require_admin(request)
    data = _replay_cache().export_episode(key)
    if data is None:
        raise HTTPException(status_code=404, detail="No kept episode with that key.")
    return data


@app.post("/api/admin/episodes")
async def admin_episode_import(request: Request) -> dict:
    """Write an exported episode into this deployment's cache.

    **Only on a zero-spend deployment.** Production's cache is what listeners
    are served, and an imported episode skips everything that decides what
    belongs there; staging's cache exists to be filled for testing.
    """
    _require_admin(request)
    if not spend_guard.enabled():
        raise HTTPException(status_code=409, detail=(
            "Episodes are imported only into a zero-spend deployment (staging). "
            "This one can spend, so its cache is written by listening, not by import."))
    data = await request.json()
    if not isinstance(data, dict) or not isinstance(data.get("script"), dict) \
            or not data["script"].get("key"):
        raise HTTPException(status_code=400, detail="Expected an exported episode.")
    key = _replay_cache().import_episode(
        data, keep_until=time.time() + settings.cache_life_seconds)
    return {"imported": key, "audio": len(data.get("audio") or [])}


# ---------------------------------------------------------------- tracker
#
# The live admin tracker (`admin_tracker.py`): every store, read on each
# request, and a question box over them. Behind `_require_admin` like the
# usage report, and for the same reason - it is every listener's data.

import admin_tracker


@app.get("/admin", include_in_schema=False)
async def admin_page(request: Request):
    """The tracker's page. A shell with no data in it; every number on it is
    fetched from the endpoints below, which are what check who is asking.
    Not served at all on a deployment with no admin configured."""
    if not _admin_configured():
        raise HTTPException(status_code=404, detail="Not found")
    page = PROJECT_ROOT / "admin_ui" / "tracker.html"
    response = HTMLResponse(page.read_text(encoding="utf-8"),
                            headers={"Cache-Control": "no-store",
                                     "X-Robots-Tag": "noindex"})
    # Every load asks again: an admin session the browser brought with it is
    # ended here, not merely ignored, so it cannot be replayed either.
    old = request.cookies.get(ADMIN_COOKIE, "")
    if old:
        ACCOUNTS.end_session(old)
        response.delete_cookie(ADMIN_COOKIE, path="/")
    return response


class AdminLogin(BaseModel):
    email: str = ""
    password: str = ""


@app.post("/api/admin/login")
async def admin_login(req: AdminLogin, request: Request) -> JSONResponse:
    """The dashboard's sign-in: an admin account's email and password.

    One refusal for every failure - no such account, wrong password, a right
    password on an account that is not an admin - so the form cannot be used
    to learn which addresses are admins. 404 on a deployment with no admin
    accounts configured, like every other admin path.
    """
    if not _admin_accounts():
        raise HTTPException(status_code=404, detail="Not found")
    _rate_limit(request)
    # The same count as the app's own sign-in (§620): this door opens every
    # store, and it had no limit on guesses at all.
    tried = _auth_attempt(request, "email", req.email)
    refused = HTTPException(status_code=401,
                            detail="That email and password are not an admin's.")
    try:
        listener = await asyncio.to_thread(ACCOUNTS.log_in, req.email, req.password)
    except accounts_mod.AuthError:
        raise refused from None
    _auth_passed(tried)
    if not _allowed_admin(listener):
        log.warning("admin sign-in refused for a non-admin account")
        raise refused
    old = request.cookies.get(ADMIN_COOKIE, "")
    if old:
        ACCOUNTS.end_session(old)
    token, _ = ACCOUNTS.new_session(listener.user_id)
    response = JSONResponse({"ok": True, "email": listener.email,
                             # How many `FAM_ADMIN_ACCOUNTS` entries no account
                             # holds (§620) - a number, never which.
                             "unclaimed_admin_entries": _unclaimed_admin_entries()})
    # No max_age: a browser-session cookie, never a remembered sign-in.
    response.set_cookie(ADMIN_COOKIE, token,
                        httponly=True, samesite="strict",
                        secure=_over_https(request), path="/")
    return response


@app.post("/api/admin/logout")
async def admin_logout(request: Request) -> JSONResponse:
    token = request.cookies.get(ADMIN_COOKIE, "")
    if token:
        ACCOUNTS.end_session(token)
    response = JSONResponse({"ok": True})
    response.delete_cookie(ADMIN_COOKIE, path="/")
    return response


@app.get("/api/admin/tracker")
async def admin_tracker_snapshot(request: Request) -> dict:
    """Every headline number, read live from the stores."""
    _require_admin(request)
    snap = await asyncio.to_thread(admin_tracker.snapshot)
    snap["suggestions"] = admin_tracker.suggestions()
    # Tapped against heard, per question (§433): what the crowd and friends
    # rows count and what they refuse.
    try:
        snap["listens"] = await asyncio.to_thread(topics_mod.listen_report, EVENTS)
    except Exception:  # noqa: BLE001 - a report is never load-bearing
        log.exception("could not build the listen report")
        snap["listens"] = None
    snap["via"] = "account" if _is_admin_account(request) else "token"
    return snap


@app.get("/api/admin/agents")
async def admin_agents(request: Request) -> dict:
    """The Agents panel (§351): every agent's switch, model, lock, last run,
    spend and fallbacks over a week, holds and the task queue. Read-only -
    switches stay settings, and nothing here changes one."""
    _require_admin(request)
    return await asyncio.to_thread(_agents_panel)


def _agents_panel(now: float = 0.0) -> dict:
    from agents import netenyahu, roster

    now = now or time.time()
    health = agent_models.health()
    week = METER.agent_summary(now - 7 * 86400)
    # Why each fell back this week, and what last broke it within 30 days
    # (§810): a held agent makes no request, so its week is empty.
    try:
        kinds = METER.agent_fallbacks(now - 7 * 86400)
        broke = METER.agent_last_failures(sorted(netenyahu.FAILING), now - 30 * 86400)
    except Exception:  # noqa: BLE001 - a report is never load-bearing
        log.exception("could not read the agents' fallbacks")
        kinds, broke = {}, {}
    rows = []
    for role, agent in roster.ROSTER.items():
        state = roster.status(role)
        entry = health["agents"].get(role, {})
        rows.append({
            "role": role, "name": agent.name, "purpose": agent.purpose,
            "surfaces": list(agent.surfaces), "switch": entry.get("switch", ""),
            "on": state["on"], "may_run": state["may_run"], "why_not": state["why_not"],
            "held_file": state["held_file"], "rulebook_version": state["rulebook_version"],
            "models": entry.get("models", {}), "ceilings": entry.get("ceilings", {}),
            "held": (health.get("held") or {}).get(role, ""),
            "held_since": (health.get("held_since") or {}).get(role),
            "week": week.get(role, {"requests": 0, "sent": 0, "cost_usd": None,
                                    "fallbacks": 0, "last_at": None, "last_status": "",
                                    "last_reason": ""}),
            "fallback_kinds": kinds.get(role, {}),
            "last_failure": broke.get(role),
        })
    return {"at": now, "enabled": health["enabled"], "lock": health["lock"],
            "adapters": health["adapters"], "consent_covers": health["consent_covers"],
            "overlord": health["overlord"], "tasks": health.get("tasks"),
            "agents": rows, "recent": METER.agent_calls(limit=25)}


@app.post("/api/admin/agents/{role}/release")
async def admin_agent_release(role: str, request: Request) -> dict:
    """**Release a held agent** (§810): the owner's act from /admin, the only
    way a hold ends. The agent runs again on the next episode, with its
    failures forgotten; if it fails `HOLD_AFTER` times running it is held
    again. Its switch and rule book still decide whether it may run."""
    _require_admin(request)
    from agents import netenyahu

    try:
        done = await asyncio.to_thread(netenyahu.release, role)
    except KeyError:
        raise HTTPException(404, f"No agent called {role}.")
    return dict(done, agents=await asyncio.to_thread(_agents_panel))


# --------------------------------------------------------------- categories (§503)
def _script_for_review(key: str) -> list:
    # `script` reads without counting a hit: reviewing is not a replay (§391).
    return getattr(SCRIPT_CACHE, "script", lambda _k: [])(key) or []


def _categories_panel() -> dict:
    import topics
    from agents import training as agent_training

    tree = topics.category_tree()
    allowed, why = agent_training.calibration_allowed()
    composer_ok, composer_why = agent_training.composer_allowed()

    def safely(read, empty):
        # One store that fails is one empty panel, never the page (§503).
        try:
            return read()
        except Exception:  # noqa: BLE001
            log.exception("the categories panel could not read %s", getattr(read, "__name__", read))
            return empty

    return {
        "settings": {"judge_model": settings.categorizer_judge_model,
                     "per_run": int(settings.nando_judge_per_run),
                     "batch": bool(settings.nando_judge_batch),
                     "disagreements_only": bool(settings.nando_judge_disagreements_only),
                     "calibration_model": settings.categorizer_calibration_model,
                     "calibration_episodes": min(int(settings.nando_calibration_episodes),
                                                 agent_training.CALIBRATION_MAX),
                     "on": bool(settings.agents and settings.categorizer)},
        "key": safely(agent_training.report, {}) if agent_training.exists() else {},
        "owner": safely(agent_training.owner_agreement, {}),
        "calibration": dict(safely(agent_training.calibration_report, {"ran": False}),
                            allowed=allowed, why_not=why),
        "composer": {"allowed": composer_ok, "why_not": composer_why},
        "nodes": sorted(set(tree.nodes()) | set(topics.FACETS)),
    }


@app.get("/api/admin/categories")
async def admin_categories(request: Request) -> dict:
    """Nando's training on one page (§503): the answer key's settings and
    agreement, the owner's own agreement with it, and the one-time
    comparison. Read-only."""
    _require_admin(request)
    return await asyncio.to_thread(_categories_panel)


def _category_outline() -> dict:
    """The tree for the admin's Categories page (11.12): every node under
    its facet, with the kept episodes Nando filed there."""
    counts = SCRIPT_CACHE.node_counts() if hasattr(SCRIPT_CACHE, "node_counts") else {}
    # §717: made vs heard per node, and which surface wrote them. Heard over
    # the cache's life plus a day, so every kept episode's listens are in it.
    rows = SCRIPT_CACHE.node_rows() if hasattr(SCRIPT_CACHE, "node_rows") else []
    since = time.time() - float(settings.cache_life_seconds or 7 * 86400) - 86400
    try:
        heard = EVENTS.heard_since(since)
    except Exception:  # noqa: BLE001 - an admin view, never a broken page
        log.exception("could not read heard listens for the category tree")
        heard = set()
    stats = categories_mod.node_stats(rows, heard)
    return categories_mod.outline(topics_mod.category_tree(), counts, stats)


@app.get("/api/admin/categories/tree")
async def admin_categories_tree(request: Request) -> dict:
    """The whole category tree, drawn on the admin's Categories page
    (11.12). Read-only; no model is asked."""
    _require_admin(request)
    return await asyncio.to_thread(_category_outline)


def _refile_owner_edits() -> dict:
    """The boot repair (§600): every owner edit's episodes, once."""
    import category_review

    try:
        got = category_review.refile(SCRIPT_CACHE, topics_mod.category_tree())
    except Exception:  # noqa: BLE001 - a repair never costs the boot
        log.exception("could not re-file the episodes under the owner's tree edits")
        return {}
    if got.get("moved") or got.get("unfiled"):
        log.info("categories: %d episode(s) re-filed and %d unfiled under the "
                 "owner's tree edits", got["moved"], got["unfiled"])
    return got


@app.get("/api/admin/categories/export")
async def admin_export_categories(request: Request) -> Response:
    """Every node of the tree as a CSV - path, source, episodes filed - for
    a reviewer outside FAM (§585), as the pronunciations go out (§549)."""
    _require_admin(request)
    import category_review

    counts = SCRIPT_CACHE.node_counts() if hasattr(SCRIPT_CACHE, "node_counts") else {}
    # A few titles per node (§599), so the reviewer sees what each holds.
    titles = (await asyncio.to_thread(SCRIPT_CACHE.node_titles)
              if hasattr(SCRIPT_CACHE, "node_titles") else {})
    body = await asyncio.to_thread(
        category_review.export_csv, topics_mod.category_tree(), counts, titles)
    stamp = time.strftime("%Y-%m-%d")
    return Response(body, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="fam-categories-{stamp}.csv"'})


@app.get("/api/admin/categories/review-prompt")
async def admin_category_review_prompt(request: Request) -> dict:
    """The fixed prompt that goes with a tree download (§585)."""
    _require_admin(request)
    import category_review

    return {"prompt": category_review.PROMPT}


class CategoryUpload(BaseModel):
    csv: str = Field(..., max_length=2_000_000)


@app.post("/api/admin/categories/import")
async def admin_import_categories(req: CategoryUpload, request: Request) -> dict:
    """Read a reviewer's CSV into proposed edits (§585). Changes nothing: an
    admin accepts each one."""
    _require_admin(request)
    import category_review

    try:
        return await asyncio.to_thread(
            category_review.read_upload, req.csv, topics_mod.category_tree())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class CategoryEdit(BaseModel):
    action: str = Field(..., min_length=1, max_length=20)
    node: str = Field(..., min_length=1, max_length=120)
    target: str = Field("", max_length=120)
    reason: str = Field("", max_length=200)


@app.post("/api/admin/categories/edit")
async def admin_edit_category(req: CategoryEdit, request: Request) -> dict:
    """One accepted edit, saved as the owner's (§585): nothing that grows the
    tree undoes it."""
    _require_admin(request)
    import category_review

    try:
        # The edit carries the episodes Nando filed under the node (§600).
        return await asyncio.to_thread(category_review.apply, topics_mod.category_tree(),
                                       req.action, req.node, req.target, req.reason,
                                       SCRIPT_CACHE)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class CategoryGateDecision(BaseModel):
    node: str = Field(..., min_length=1, max_length=120)
    #: keep, remove or merge.
    action: str = Field(..., min_length=1, max_length=12)
    target: str = Field("", max_length=120)
    reason: str = Field("", max_length=200)


@app.get("/api/admin/categories/gate")
async def admin_category_gate(request: Request) -> dict:
    """The category gate (§779): what waits for the owner, the auditor's
    latest keeps, and how often the two have agreed. Read-only, no model."""
    _require_admin(request)

    def _read() -> dict:
        return category_gate_mod.queue(topics_mod.category_tree(),
                                       _category_evidence())
    return await asyncio.to_thread(_read)


@app.post("/api/admin/categories/gate")
async def admin_category_gate_decide(req: CategoryGateDecision,
                                     request: Request) -> dict:
    """The owner's answer on one judged category: keep it, remove it or
    merge it. A removal or merge is the owner's own edit (§585, §600)."""
    _require_admin(request)
    try:
        return await asyncio.to_thread(
            category_gate_mod.decide, topics_mod.category_tree(), req.node,
            req.action, req.target, req.reason, SCRIPT_CACHE)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/admin/categories/gate/run")
async def admin_category_gate_run(request: Request) -> dict:
    """Judge the next batch now rather than at the next sweep. One model
    call at most."""
    _require_admin(request)
    if not category_gate_mod.ready():
        raise HTTPException(status_code=409, detail=(
            "The gate cannot run: it is off (CATEGORIES_GATE) or there is "
            "no Anthropic key."))
    return await category_gate_mod.run(
        topics_mod.category_tree(), await asyncio.to_thread(_category_evidence))


class CategoryCandidateDecision(BaseModel):
    phrase: str = Field(..., min_length=1, max_length=120)
    #: alias, add or reject.
    action: str = Field(..., min_length=1, max_length=12)
    target: str = Field("", max_length=120)
    name: str = Field("", max_length=80)
    reason: str = Field("", max_length=200)


@app.get("/api/admin/categories/candidates")
async def admin_category_candidates(request: Request) -> dict:
    """§826: what would have grown the tree, each with the screen's proposal
    - code's or the agent's - waiting for the owner's final say."""
    _require_admin(request)
    tree = topics_mod.category_tree()

    def _queue() -> dict:
        return category_screen_mod.queue(
            tree, titles=_candidate_titles(tree, category_screen_mod.ADD))
    return await asyncio.to_thread(_queue)


@app.post("/api/admin/categories/candidates")
async def admin_category_candidate_decide(req: CategoryCandidateDecision,
                                          request: Request) -> dict:
    """The owner's final say on one candidate: another name for a category,
    a new category under a parent, or not a category. Their own edit."""
    _require_admin(request)
    try:
        return await asyncio.to_thread(
            category_screen_mod.decide, topics_mod.category_tree(), req.phrase,
            req.action, req.target, req.name, req.reason)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/admin/categories/candidates/run")
async def admin_category_candidates_run(request: Request) -> dict:
    """Screen the next batch now rather than at the next sweep. One model
    call at most; with no key, code's screening alone."""
    _require_admin(request)
    tree = topics_mod.category_tree()
    return await category_screen_mod.run(
        tree, await asyncio.to_thread(_candidate_titles, tree))


@app.get("/api/admin/categories/health")
async def admin_category_health(request: Request) -> dict:
    """§826: the tree's health checks against the live tree - blocking
    problems and reports for the owner."""
    _require_admin(request)
    import category_health

    counts = SCRIPT_CACHE.node_counts() if hasattr(SCRIPT_CACHE, "node_counts") else {}
    return await asyncio.to_thread(category_health.check,
                                   topics_mod.category_tree(), counts)


#: §827: the reviewed tree's migration, one at a time, in the background -
#: a thousand owner edits each reload the tree, longer than a request.
_MIGRATION: dict = {"running": False, "report": None, "error": ""}


class CategoryMigrationRun(BaseModel):
    #: The owner types "migrate": a button alone is too easy to press.
    confirm: str = Field("", max_length=20)


@app.get("/api/admin/categories/migration")
async def admin_category_migration(request: Request) -> dict:
    """§827: what moving to the reviewed tree would do - a dry run that
    writes nothing - and the last run's report."""
    _require_admin(request)
    import category_migration

    try:
        plan = await asyncio.to_thread(
            category_migration.plan, topics_mod.category_tree(), SCRIPT_CACHE, PREFS)
    except Exception as exc:  # noqa: BLE001 - the page says why
        log.exception("could not plan the category migration")
        plan = {"ready": False, "error": str(exc)}
    return {"plan": plan, "running": _MIGRATION["running"],
            "report": _MIGRATION["report"], "error": _MIGRATION["error"]}


@app.post("/api/admin/categories/migration")
async def admin_category_migration_run(req: CategoryMigrationRun,
                                       request: Request) -> dict:
    """§827: move the live tree to the reviewed one. The owner's own edits,
    idempotent; refuses while a category has no row in the map."""
    _require_admin(request)
    if req.confirm.strip().lower() != "migrate":
        raise HTTPException(status_code=422, detail="Type migrate to confirm.")
    if _MIGRATION["running"]:
        raise HTTPException(status_code=409, detail="The migration is already running.")
    import category_migration

    def work() -> None:
        try:
            _MIGRATION["report"] = category_migration.run(
                topics_mod.category_tree(), SCRIPT_CACHE, PREFS, thumbnails_mod.store())
            _MIGRATION["error"] = ""
        except Exception as exc:  # noqa: BLE001 - shown on /admin
            log.exception("the category migration failed")
            _MIGRATION["error"] = str(exc)
        finally:
            _MIGRATION["running"] = False

    _MIGRATION.update(running=True, error="")
    asyncio.get_running_loop().run_in_executor(None, work)
    return {"running": True}


#: §834: the owner's batches of new categories, one run at a time, in the
#: background - three hundred owner adds each reload the tree.
_ADDITIONS: dict = {"running": False, "report": None, "error": ""}


class CategoryAdditionsRun(BaseModel):
    #: The owner types "add": a button alone is too easy to press.
    confirm: str = Field("", max_length=20)


def _additions_rows() -> list:
    import category_additions

    return [row for batch in category_additions.BATCHES
            for row in category_additions.load(
                os.path.join(category_additions.DATA, batch))]


@app.get("/api/admin/categories/additions")
async def admin_category_additions(request: Request) -> dict:
    """§834: what adding the new categories would do - a dry run that
    writes nothing - and the last run's report."""
    _require_admin(request)
    import category_additions

    try:
        plan = await asyncio.to_thread(
            category_additions.plan, topics_mod.category_tree(), _additions_rows())
        plan.pop("_add", None)
        plan["batches"] = list(category_additions.BATCHES)
    except Exception as exc:  # noqa: BLE001 - the page says why
        log.exception("could not plan the category additions")
        plan = {"ready": False, "error": str(exc)}
    return {"plan": plan, "running": _ADDITIONS["running"],
            "report": _ADDITIONS["report"], "error": _ADDITIONS["error"]}


@app.post("/api/admin/categories/additions")
async def admin_category_additions_run(req: CategoryAdditionsRun,
                                       request: Request) -> dict:
    """§834: add the new categories - the owner's own adds, add-only and
    idempotent; refuses while a row's parent is missing."""
    _require_admin(request)
    if req.confirm.strip().lower() != "add":
        raise HTTPException(status_code=422, detail="Type add to confirm.")
    if _ADDITIONS["running"]:
        raise HTTPException(status_code=409, detail="The additions are already running.")
    import category_additions
    import category_health

    def work() -> None:
        def blocking(tree) -> dict:
            return {c["name"]: c["found"] for c in category_health.check(tree)["checks"]
                    if c["blocking"] and not c["ok"]}

        try:
            tree = topics_mod.category_tree()
            before = blocking(tree)
            report = category_additions.run(tree, _additions_rows())
            after = blocking(tree)
            # What the run caused, apart from what was there before it.
            report["health_blocking"] = {
                name: [f for f in found if f not in before.get(name, ())][:20]
                for name, found in after.items()
                if any(f not in before.get(name, ()) for f in found)}
            report["health_blocking_before"] = {
                name: found[:20] for name, found in before.items()}
            _ADDITIONS["report"] = report
            _ADDITIONS["error"] = ""
        except Exception as exc:  # noqa: BLE001 - shown on /admin
            log.exception("the category additions failed")
            _ADDITIONS["error"] = str(exc)
        finally:
            _ADDITIONS["running"] = False

    _ADDITIONS.update(running=True, error="")
    asyncio.get_running_loop().run_in_executor(None, work)
    return {"running": True}


@app.get("/api/admin/categories/edits")
async def admin_category_edits(request: Request) -> dict:
    """The owner's edits to the tree (§585), newest first."""
    _require_admin(request)
    decisions = topics_mod.category_tree().owner_decisions() \
        if hasattr(topics_mod.category_tree(), "owner_decisions") else {}
    return {"edits": [{"node": k, "action": a, "target": t}
                      for k, (a, t) in sorted(decisions.items())]}


@app.delete("/api/admin/categories/edits/{node}")
async def admin_forget_category_edit(node: str, request: Request) -> dict:
    """Forget one owner edit: a removed phrase may grow again, a placed node
    may be moved by the placer. The tree is not changed back."""
    _require_admin(request)
    tree = topics_mod.category_tree()
    return {"ok": bool(hasattr(tree, "owner_undo") and tree.owner_undo(node))}


@app.get("/api/admin/categories/queue")
async def admin_categories_queue(request: Request, limit: int = 20) -> dict:
    """Episodes for the owner to file by hand (§503), disagreements first,
    every write path in turn. Costs nothing: no model is asked."""
    _require_admin(request)
    from agents import training as agent_training

    rows = await asyncio.to_thread(agent_training.review_queue, _script_for_review,
                                   max(1, min(int(limit or 20), 50)))
    return {"episodes": rows}


class CategoryLabel(BaseModel):
    key: str = Field(..., min_length=1, max_length=120)
    #: A node of the category tree, or "" when no node fits.
    node: str = Field("", max_length=120)


@app.post("/api/admin/categories/label")
async def admin_categories_label(req: CategoryLabel, request: Request) -> dict:
    """The owner's filing of one episode (§503): kept as their review and as
    the episode's grade, ahead of any model's. Teaches Nando; never re-files
    the episode."""
    _require_admin(request)
    from agents import training as agent_training

    try:
        return await asyncio.to_thread(agent_training.owner_label, req.key, req.node)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/admin/categories/calibrate")
async def admin_categories_calibrate(request: Request) -> dict:
    """Queue the owner's one-time comparison of the answer key against a
    second (§503). Refused once it has run, while the amendment to nando.md
    rule 12 is unsigned, or while Nando is off; queued under one key, so it
    is never queued twice."""
    _require_admin(request)
    from agents import training as agent_training

    allowed, why = await asyncio.to_thread(agent_training.calibration_allowed)
    if not allowed:
        raise HTTPException(status_code=409, detail=why)
    if not (settings.agents and settings.categorizer):
        raise HTTPException(status_code=409, detail="Nando is off (AGENTS, CATEGORIZER)")
    queued = await asyncio.to_thread(agent_training.queue_calibration)
    return {"ok": True, "queued": queued}


@app.get("/api/admin/schema")
async def admin_tracker_schema(request: Request) -> dict:
    """Every store, table, column and live row count."""
    _require_admin(request)
    return {"stores": await asyncio.to_thread(admin_tracker.schema)}


class AdminAsk(BaseModel):
    question: str = Field("", max_length=500)


class AdminQuery(BaseModel):
    sql: str = Field("", max_length=8000)


@app.post("/api/admin/ask")
async def admin_tracker_ask(req: AdminAsk, request: Request) -> dict:
    """A question in words. A built-in recipe when one fits, the model
    otherwise; the SQL that produced the answer always comes back with it."""
    _require_admin(request)
    try:
        return await admin_tracker.ask(req.question)
    except admin_tracker.QueryError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/admin/query")
async def admin_tracker_query(req: AdminQuery, request: Request) -> dict:
    """One read-only SELECT, run in the tracker's sandbox."""
    _require_admin(request)
    try:
        return await asyncio.to_thread(
            admin_tracker.run_query, req.sql, {"now": time.time()})
    except admin_tracker.QueryError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class WipeRequest(BaseModel):
    """What to remove. Nothing is removed unless `dry_run` is explicitly false."""

    scope: str = Field("seed", pattern="^(seed|all)$")
    #: Defaults to a dry run, on purpose and in both directions. This is not
    #: reversible, and a request body that forgot a field must not be the one
    #: that empties the event log.
    dry_run: bool = True


@app.post("/api/admin/wipe")
async def admin_wipe(req: WipeRequest, request: Request) -> dict:
    """Take the demonstration data out of a running deployment.

    Behind `FAM_ADMIN_TOKEN`, 404 without it, like `/api/usage` and for the
    stronger version of the same reason: that one hands over every listener's
    spending, this one deletes things.

    **It exists because the place it is needed has no shell.** A container
    host is exactly where seeded data ends up stranded - somebody ran
    `seed_demo.py` so the browse surfaces had something to show, and the
    measurement they now want is impossible while three invented listeners
    are voting in the taste model. The alternative to this endpoint is not
    "do it more carefully", it is redeploying with a wiped disk, which takes
    the real listeners with it.

    The work is `demo_data.wipe`, which `tools/wipe_demo_data.py` also calls,
    so a command line and an HTTP call cannot come to mean two different
    things. See that module for what each scope removes and what neither
    touches (accounts, credentials, the metering ledger).
    """
    _require_admin(request)
    import demo_data

    report = demo_data.wipe(cache=SCRIPT_CACHE, events=EVENTS,
                            erase_listener=erase_listener,
                            scope=req.scope, dry_run=req.dry_run)
    if not req.dry_run:
        # What this process filed from the rows just emptied ([wipe-derived],
        # §740): Explore's shelf and its cards' lines, filed again on the
        # next ask rather than answered from the old rows for ten minutes.
        report["explore_filing_dropped"] = _forget_filing()
        # Loud, and in the server's own log, because this is the one
        # destructive operation the app offers and "why is the feed empty"
        # is a question somebody will ask later.
        log.warning("ADMIN: wiped %s - %s", req.scope, report)
    return report


# ---------------------------------------------------------------- thumbnails
#
# One picture per branch of the category tree (`thumbnails.py`, §160). The
# public endpoint serves approved pictures only and does nothing else: no
# model call, no generation, one indexed read. Everything that paints or
# judges a picture is behind `_require_admin`.


def _picture_redirect(url: str, max_age: int) -> Response:
    """A picture's address answered with the bucket's signed link (§800).
    Cached until the link's window ends - never past the link's own life
    (`image_store.link`) - so a client asks this process once a window."""
    return Response(status_code=302, headers={
        "Location": url, "Cache-Control": f"public, max-age={int(max_age)}"})


@app.get("/api/image/{name:path}", include_in_schema=False)
async def stored_image(name: str) -> Response:
    """A profile photo, group photo or mix cover kept in the bucket (§330),
    by the path its row holds. The name is the picture's own hash, so it is
    only known to whoever was shown it - the same people who saw it when it
    was a `data:` URL inside a response. Cached for a year: a changed
    picture is a different name."""
    found = None
    object_name = image_store.name_from_url(image_store.URL_PREFIX + name)
    linked = image_store.link(object_name) if object_name else None
    if linked:
        # The bucket sends the bytes, not this process (§800).
        return _picture_redirect(*linked)
    if object_name:
        # Its name is its hash: read once, then from memory (§782).
        found = await asyncio.to_thread(
            picture_cache.get, ("image", object_name),
            lambda: image_store.read(object_name))
    if not found:
        raise HTTPException(status_code=404, detail="Not found")
    data, mime = found
    return Response(content=data, media_type=mime, headers={
        "Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/api/logo/{league}/{slug}", include_in_schema=False)
async def team_logo_image(league: str, slug: str,
                          v: str = Query("", max_length=24),
                          size: str = Query("", pattern="^(|small)$")) -> Response:
    """A team's approved logo (§821, TEAM_LOGOS.md step 3): 404 for any
    other status - a blocked or rejected logo is gone at once. `size=small`
    is 200 px for a badge; without it the stored file (512 px from
    TheSportsDB) for a share card. The address carries the file's crc
    (`?v=`), so a new approved file is a new address; a browser keeps it
    `LOGO_CACHE_SECONDS`, not a year, so a takedown reaches one that already
    has it within that (§823's review)."""
    import episode_logos

    key = episode_logos.key_from_slug(slug)
    if not key or league not in episode_logos.GROUPS:
        raise HTTPException(status_code=404, detail="Not found")

    def current_crc():
        # Off the event loop: under Postgres each is a round trip.
        if not episode_logos._exists():
            return None, ""
        held = episode_logos.store()
        held.refresh_if_changed()
        return held, held.live().get((league, key)) or ""

    held, current = await asyncio.to_thread(current_crc)

    def read():
        found = held.live_blob(league, key)
        if found and size == "small":
            found = episode_logos.small(found)
        return found

    # Answered from memory once read, by its version: a logo is a few KB
    # and every tile naming the team asks for it. Without a version the
    # store is asked each time, so a takedown is never served from memory.
    if not current or (v and v != current):
        raise HTTPException(status_code=404, detail="Not found")
    found = await asyncio.to_thread(
        picture_cache.get, ("episode_logo", league, key, current, size), read)
    if not found:
        raise HTTPException(status_code=404, detail="Not found")
    return Response(content=found[0], media_type=found[1], headers={
        "Cache-Control": f"public, max-age={LOGO_CACHE_SECONDS}"})


#: How long a browser may keep an episode logo's file (§823): an hour, so an
#: approved logo is fetched about once a session and a takedown on
#: /admin/episode-logos reaches every screen within the hour.
LOGO_CACHE_SECONDS = 3600


def _team_logos_health() -> dict:
    import team_logos

    try:
        return team_logos.describe()
    except Exception as exc:  # noqa: BLE001 - health never fails for it
        return {"enabled": False, "error": type(exc).__name__}


@app.get("/api/team-logo/{team_id}.png", include_in_schema=False)
async def team_logo(team_id: str, v: str = Query("", max_length=24)) -> Response:
    """A team's kept logo (§816), from FAM's own store: a score card's badge
    never loads from TheSportsDB. 404 for a team with none kept, and the
    card keeps its initials. Cached for a year: `?v=` is the logo's version."""
    import team_logos

    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)+", team_id):
        raise HTTPException(status_code=404, detail="Not found")

    def read():
        data = team_logos.image(team_id)
        return (data, "image/png") if data else None

    found = await asyncio.to_thread(picture_cache.get, ("logo", team_id, v), read)
    if not found:
        raise HTTPException(status_code=404, detail="Not found")
    return Response(content=found[0], media_type=found[1], headers={
        "Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/api/thumb/{node_id:path}", include_in_schema=False)
async def thumb_image(node_id: str, v: str = Query("", max_length=24)) -> Response:
    """An approved tile picture. 404 for anything else, including a picture
    waiting for review - a tile only ever asks for one `pick` said was live.

    Cached for a year: the URL carries the picture's version (`?v=`), so a
    repainted picture is a different URL rather than a stale cache entry."""
    import house_episodes

    # A house episode's own picture (§771): a file that ships with the app.
    house = house_episodes.picture_bytes(node_id)
    if house:
        return Response(content=house[0], media_type=house[1], headers={
            "Cache-Control": "public, max-age=31536000, immutable"})
    if not thumbnails_mod._exists():
        raise HTTPException(status_code=404, detail="Not found")
    # The address carries the picture's version, so its row is read once
    # and then answered from memory (§782): no row and no bucket fetch per
    # tile. Without a version the store is asked, as before. The row holds
    # the bytes or a pointer into the bucket; a pointer is answered with a
    # link, and the bucket sends the bytes (§800).
    read = functools.partial(thumbnails_mod.store().approved_blob, node_id)
    if v:
        found = await asyncio.to_thread(picture_cache.get, ("thumb", node_id, v), read)
    else:
        found = await asyncio.to_thread(read)
    if not found:
        raise HTTPException(status_code=404, detail="Not found")
    data, mime = found
    pointer = image_store.pointer_name(data)
    if pointer:
        linked = image_store.link(pointer)
        if linked:
            return _picture_redirect(*linked)
        # No link to give: the bytes, from the bucket and then memory.
        found = await asyncio.to_thread(
            picture_cache.get, ("image", pointer), lambda: image_store.read(pointer))
        if not found:
            raise HTTPException(status_code=404, detail="Not found")
        data = found[0]
    return Response(content=data, media_type=mime, headers={
        "Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/admin/episode-logos", include_in_schema=False)
async def admin_episode_logos_page(request: Request):
    """Team logos' review page (§819): every badge TheSportsDB gave us,
    matched to our teams, for a person to approve, reject or block. A
    shell; the endpoints below check who is asking."""
    if not _admin_configured():
        raise HTTPException(status_code=404, detail="Not found")
    page = PROJECT_ROOT / "admin_ui" / "episode_logos.html"
    return HTMLResponse(page.read_text(encoding="utf-8"),
                        headers={"Cache-Control": "no-store",
                                 "X-Robots-Tag": "noindex"})


@app.get("/api/admin/episode-logos")
async def admin_episode_logos(request: Request, status: str = "",
                           league: str = "") -> dict:
    """Every logo row (without the bytes), the counts per league and
    status, and the last refresh."""
    import episode_logos as episode_logos_mod

    _require_admin(request)
    rows = []
    if episode_logos_mod._exists():
        rows = [r.as_dict() for r in await asyncio.to_thread(
            episode_logos_mod.store().all, status, league)]
    return {"health": episode_logos_mod.health(), "logos": rows,
            "leagues": list(episode_logos_mod.GROUPS)}


@app.get("/api/admin/episode-logos/image", include_in_schema=False)
async def admin_team_logo_image(request: Request, league: str, key: str,
                                pending: bool = False) -> Response:
    """Any stored badge, whatever its status, for the review page - or,
    with `?pending=1`, a new file held beside the live one."""
    import episode_logos as episode_logos_mod

    _require_admin(request)
    if not episode_logos_mod._exists():
        raise HTTPException(status_code=404, detail="Not found")
    found = await asyncio.to_thread(episode_logos_mod.store().blob, league, key,
                                    pending)
    if not found:
        raise HTTPException(status_code=404, detail="Not found")
    return Response(content=found[0], media_type=found[1],
                    headers={"Cache-Control": "no-store"})


class TeamLogoDecision(BaseModel):
    league: str = Field(..., min_length=1, max_length=20)
    key: str = Field(..., min_length=1, max_length=120)
    action: str = Field(..., pattern="^(approve|reject|block|unblock)$")


@app.post("/api/admin/episode-logos/decide")
async def admin_team_logo_decide(req: TeamLogoDecision, request: Request) -> dict:
    """A person's verdict on one team's logo. Approving is the only way a
    logo becomes readable; blocking takes it off at once and keeps the
    refresh away from it (a takedown)."""
    import episode_logos as episode_logos_mod

    _require_admin(request)
    if not episode_logos_mod._exists():
        raise HTTPException(status_code=404, detail="No logos yet")
    status = await asyncio.to_thread(episode_logos_mod.store().decide,
                                     req.league, req.key, req.action)
    if status is None:
        raise HTTPException(status_code=409,
                            detail=f"Cannot {req.action} that team's logo as it stands.")
    return {"league": req.league, "key": req.key, "status": status}


class TeamLogoApproveAll(BaseModel):
    league: str = Field(..., min_length=1, max_length=20)


@app.post("/api/admin/episode-logos/approve-all")
async def admin_team_logo_approve_all(req: TeamLogoApproveAll, request: Request) -> dict:
    """Approve every logo waiting in one league at once (§846). Only the
    waiting ones; one league per call, never all of them."""
    import episode_logos as episode_logos_mod

    _require_admin(request)
    if req.league not in episode_logos_mod.GROUPS:
        raise HTTPException(status_code=422, detail=f"Unknown league: {req.league}.")
    if not episode_logos_mod._exists():
        raise HTTPException(status_code=404, detail="No logos yet")
    return await asyncio.to_thread(episode_logos_mod.store().approve_all, req.league)


class TeamLogoAssign(BaseModel):
    league: str = Field(..., min_length=1, max_length=20)
    key: str = Field(..., min_length=1, max_length=120)
    sportsdb_id: str = Field(..., pattern="^[0-9]{1,12}$")


@app.post("/api/admin/episode-logos/assign")
async def admin_team_logo_assign(req: TeamLogoAssign, request: Request) -> dict:
    """A person names TheSportsDB's team for one of ours that the matcher
    left missing or ambiguous. The badge is fetched now and waits for
    approval like any other."""
    import episode_logos as episode_logos_mod

    _require_admin(request)
    found = await episode_logos_mod.assign(req.league, req.key, req.sportsdb_id)
    if not found.get("ok"):
        raise HTTPException(status_code=409,
                            detail=f"Not assigned: {found.get('why') or 'unknown'}.")
    return found


class TeamLogoRun(BaseModel):
    leagues: list[str] = Field(default_factory=list, max_length=20)


@app.post("/api/admin/episode-logos/run")
async def admin_team_logo_run(req: TeamLogoRun, request: Request) -> dict:
    """Refresh now, in the background: the review page polls the list to
    watch the logos arrive."""
    import episode_logos as episode_logos_mod

    _require_admin(request)
    ok, why = episode_logos_mod.configured()
    if not ok:
        raise HTTPException(status_code=409, detail=f"Cannot refresh: {why}.")
    unknown = [lg for lg in req.leagues if lg not in episode_logos_mod.GROUPS]
    if unknown:
        raise HTTPException(status_code=422,
                            detail=f"Unknown league: {', '.join(unknown)}.")
    _BACKGROUND.add(asyncio.create_task(
        episode_logos_mod.refresh(req.leagues or None)))
    return {"started": True, "leagues": req.leagues or list(episode_logos_mod.GROUPS)}


@app.get("/admin/thumbnails", include_in_schema=False)
async def admin_thumbnails_page(request: Request):
    """The review page. A shell, like `/admin`; every row on it is fetched
    from the endpoints below, which are what check who is asking."""
    if not _admin_configured():
        raise HTTPException(status_code=404, detail="Not found")
    page = PROJECT_ROOT / "admin_ui" / "thumbnails.html"
    return HTMLResponse(page.read_text(encoding="utf-8"),
                        headers={"Cache-Control": "no-store",
                                 "X-Robots-Tag": "noindex"})


@app.get("/api/admin/thumbnails")
async def admin_thumbnails(request: Request, status: str = "") -> dict:
    """Every picture's row (without the bytes), the tree nodes still without
    one, what painting them should cost, and what has been spent."""
    _require_admin(request)
    tree = topics_mod.category_tree()
    have = []
    if thumbnails_mod._exists():
        have = [t.as_dict() for t in
                await asyncio.to_thread(thumbnails_mod.store().all, status)]
    missing_count = 0
    if thumbnails_mod._exists():
        missing_count = len(thumbnails_mod.wanted(tree, thumbnails_mod.store()))
    else:
        missing_count = len(thumbnails_mod._facets()) + len(tree.nodes())
    return {"health": thumbnails_mod.health(), "thumbnails": have,
            "missing": missing_count,
            "estimate": thumbnails_mod.estimate(missing_count)}


@app.get("/api/admin/thumbnails/{node_id:path}/image", include_in_schema=False)
async def admin_thumbnail_image(node_id: str, request: Request,
                                pending: bool = False) -> Response:
    """Any picture, whatever its status, for the review page - or, with
    `?pending=1`, a repaint held beside the live one."""
    _require_admin(request)
    if not thumbnails_mod._exists():
        raise HTTPException(status_code=404, detail="Not found")
    found = await asyncio.to_thread(thumbnails_mod.store().blob, node_id,
                                    any_status=True, pending=pending)
    if not found:
        raise HTTPException(status_code=404, detail="Not found")
    data, mime = found
    pointer = image_store.pointer_name(data)
    if pointer:
        # The bucket sends the bytes (§800). The link names the picture by
        # its hash, so it never goes stale; the redirect is not stored,
        # because a repaint changes what this address points at.
        linked = image_store.link(pointer)
        if linked:
            return Response(status_code=302, headers={
                "Location": linked[0], "Cache-Control": "no-store"})
        data = await asyncio.to_thread(image_store.resolve_bytes, data)
        if data is None:
            raise HTTPException(status_code=404, detail="Not found")
    return Response(content=data, media_type=mime,
                    headers={"Cache-Control": "no-store"})


@app.get("/admin/claude-prompt.js", include_in_schema=False)
async def admin_claude_prompt_script(request: Request):
    """"Copy for Claude" (§598), shared by /admin/groups and Egan's section
    on /admin: builds a lead's prompt in the browser from what the page
    already read. The script itself holds nothing."""
    if not _admin_configured():
        raise HTTPException(status_code=404, detail="Not found")
    page = PROJECT_ROOT / "admin_ui" / "claude_prompt.js"
    return Response(page.read_text(encoding="utf-8"),
                    media_type="application/javascript; charset=utf-8",
                    headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex"})


@app.get("/admin/keith-alerts.js", include_in_schema=False)
async def admin_keith_alerts_script(request: Request):
    """Keith's pop-up (§489), included by every admin page: it asks
    `/api/admin/incidents`, which checks who is asking, and shows every
    open alert until each is resolved (decided item 7). The script itself
    holds nothing."""
    if not _admin_configured():
        raise HTTPException(status_code=404, detail="Not found")
    page = PROJECT_ROOT / "admin_ui" / "keith_alerts.js"
    return Response(page.read_text(encoding="utf-8"),
                    # The charset said: the badge's flag is not ASCII, and
                    # Starlette adds one only to text/* types.
                    media_type="application/javascript; charset=utf-8",
                    headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex"})


class IncidentFixed(BaseModel):
    cause: str = Field(min_length=1, max_length=200)


@app.get("/api/admin/incidents")
async def admin_incidents(request: Request) -> dict:
    """Keith's open incidents, worst first, those closed this week, and
    whether an urgent one can be emailed (§489). Admins only."""
    _require_admin(request)
    import incidents

    import keith_fixes

    out = await asyncio.to_thread(incidents.report)
    out["email"] = await asyncio.to_thread(incidents.email_ready)
    # What the email guardrails held back, and why (§802).
    out["email"].update(await asyncio.to_thread(incidents.email_report))
    # The fix report beside them (§490), as the pop-up's footer shows it.
    out["fix_report"] = await asyncio.to_thread(keith_fixes.report)
    return out


@app.get("/api/admin/fixes")
async def admin_fixes(request: Request, days: float = 7.0) -> dict:
    """Keith's fix report, answerable at any moment (keith.md always 4):
    what he fixed, how he checked it, and what he would have done while a
    fix is off (§490). Admins only."""
    _require_admin(request)
    import keith_fixes

    return await asyncio.to_thread(keith_fixes.report, max(0.0, min(days, 90.0)))


@app.post("/api/admin/incidents/fixed")
async def admin_incident_fixed(request: Request) -> dict:
    """The owner says an incident is fixed: Keith re-checks rather than
    believes (keith.md always 11), and says what he found. Admins only;
    changes nothing but the incident's own row. Who is asking is checked
    before the body is read (§495), so anyone else gets the 404 every admin
    route gives, never a validation error."""
    _require_admin(request)
    import incidents

    try:
        req = IncidentFixed.model_validate(await request.json())
    except (ValueError, ValidationError) as exc:
        raise HTTPException(status_code=422, detail="cause is required") from exc
    return await asyncio.to_thread(incidents.owner_fixed, req.cause)


@app.get("/admin/quality", include_in_schema=False)
async def admin_quality_page(request: Request):
    """Episode quality (§309) is a page of `/admin` since §310, beside the
    feedback inbox; the old address still lands on it."""
    if not _admin_configured():
        raise HTTPException(status_code=404, detail="Not found")
    return RedirectResponse("/admin#quality", status_code=307)


@app.get("/api/admin/quality")
async def admin_quality(request: Request, days: float = 30.0) -> dict:
    """Every node of the category tree with episodes under it, worst-costing
    first, with the grader's calibration and each metric's validity (§309)."""
    _require_admin(request)
    days = max(1.0, min(float(days or 30.0), float(episode_quality.KEEP_DAYS)))
    return await asyncio.to_thread(episode_quality.report, days)


@app.get("/api/admin/quality/episode")
async def admin_quality_episode(request: Request, episode: str = "") -> dict:
    """One measured episode, to read: its script, the code's checks, the
    grade and the owner's own scores so far."""
    _require_admin(request)
    import cache as cache_mod

    parsed = cache_mod.parse_episode_id(episode)
    if parsed is None or not episode_quality.exists():
        raise HTTPException(status_code=404, detail="Not found")
    quality = episode_quality.store()
    row = await asyncio.to_thread(quality.get, parsed[0], parsed[1])
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    labels = {item["metric"]: item["score"]
              for item in await asyncio.to_thread(quality.labels)
              if item["key"] == parsed[0] and int(item["sourced"]) == parsed[1]}
    row.pop("evidence", None)
    return {"episode": episode, "query": row["query"], "title": row["title"],
            "minutes": row["minutes"], "origin": row["origin"],
            "structure": row["structure"], "category": row["category"],
            "writer_model": row["writer_model"], "prompt": row["prompt"],
            "sentences": json.loads(row["sentences"] or "[]"),
            "measures": json.loads(row["measures"] or "{}"),
            "grade": json.loads(row["grade"]) if row["grade"] else None,
            "labels": labels, "metrics": list(episode_quality.METRICS),
            "rubric": episode_quality.RUBRIC}


@app.get("/api/admin/quality/to-score")
async def admin_quality_to_score(request: Request, origin: str = "",
                                 limit: int = 20) -> dict:
    """Episodes the owner has not scored yet, newest first (§310): the list
    worked through so the grader can be checked against a person. `origin`
    narrows it - `prefetch,dailyfam,trending,startup` for the episodes
    written ahead."""
    _require_admin(request)
    if not episode_quality.exists():
        return {"episodes": []}
    origins = [o.strip() for o in origin.split(",") if o.strip()] or None
    rows = await asyncio.to_thread(episode_quality.store().unlabelled,
                                   max(1, min(int(limit or 20), 100)), origins)
    return {"episodes": [{"episode": f"{r['key']}.{int(r['sourced'])}",
                          "query": r["query"], "title": r["title"],
                          "origin": r["origin"], "minutes": r["minutes"],
                          "graded": bool(r["graded"]), "at": r["at"]}
                         for r in rows]}


class QualityLabels(BaseModel):
    episode: str = Field(..., min_length=3, max_length=80)
    #: metric -> the owner's 1-5 score; what the grader is calibrated against.
    scores: dict[str, int] = Field(default_factory=dict)


@app.post("/api/admin/quality/label")
async def admin_quality_label(req: QualityLabels, request: Request) -> dict:
    """The owner's own scores for one episode (§309). A grade only counts
    toward a node's standing once it agrees with these."""
    _require_admin(request)
    # Every score is checked before any is kept: one bad entry saves nothing.
    for metric, score in req.scores.items():
        if metric not in episode_quality.METRICS or not 1 <= int(score) <= 5:
            raise HTTPException(status_code=422,
                                detail=f"{metric}: a metric scored 1 to 5")
    kept = 0
    for metric, score in req.scores.items():
        if await asyncio.to_thread(episode_quality.label, req.episode, metric,
                                   int(score), "owner"):
            kept += 1
    return {"ok": True, "kept": kept}


class ThumbnailDecision(BaseModel):
    node: str = Field(..., min_length=1, max_length=200)
    action: str = Field(..., pattern="^(approve|reject)$")


@app.post("/api/admin/thumbnails/decide")
async def admin_thumbnail_decide(req: ThumbnailDecision, request: Request) -> dict:
    """A person's verdict on one picture. Approving is what puts a held
    picture on tiles; rejecting takes a live one off them at once."""
    _require_admin(request)
    if not thumbnails_mod._exists():
        raise HTTPException(status_code=404, detail="No pictures yet")
    held = thumbnails_mod.store()
    row = held.get(req.node)
    if row is None:
        raise HTTPException(status_code=404, detail="No picture for that node")
    if row.pending:
        # A repaint held beside a live picture: approving puts it live,
        # rejecting drops it and the live one stays exactly as it was.
        if req.action == "approve":
            held.promote_pending(req.node)
            return {"node": req.node, "status": thumbnails_mod.STATUS_APPROVED}
        held.drop_pending(req.node)
        return {"node": req.node, "status": row.status, "kept_live": True}
    if req.action == "approve" and held.image(req.node, any_status=True) is None:
        raise HTTPException(status_code=409,
                            detail="That node has no picture to approve; paint it again.")
    status = (thumbnails_mod.STATUS_APPROVED if req.action == "approve"
              else thumbnails_mod.STATUS_REJECTED)
    held.set_status(req.node, status,
                    "" if req.action == "approve" else "rejected by a person")
    return {"node": req.node, "status": status}


class ThumbnailUpload(BaseModel):
    node: str = Field(..., min_length=1, max_length=200)
    mode: str = Field("replace", pattern="^(replace|add)$")
    #: A `data:image/...;base64,` URL, as the page's file picker reads it.
    image: str = Field(..., min_length=1,
                       max_length=thumbnails_mod.MAX_UPLOAD_BYTES * 4 // 3 + 200)


@app.post("/api/admin/thumbnails/upload")
async def admin_thumbnail_upload(request: Request) -> dict:
    """A person's own picture for one card (§813): `replace` puts it in
    place of that row's picture, `add` makes it the node's next extra
    picture. Live at once - a person is the review - and free: no model is
    asked. Who is asking is checked before the body is read (§495)."""
    _require_admin(request)
    try:
        req = ThumbnailUpload.model_validate(await request.json())
    except (ValueError, ValidationError) as exc:
        raise HTTPException(status_code=422, detail=(
            "Send node, mode (replace or add) and the image as a data URL; "
            f"images up to {thumbnails_mod.MAX_UPLOAD_BYTES // (1024 * 1024)} MB."
        )) from exc
    head, _, body = req.image.partition(",")
    if not head.startswith("data:image/") or ";base64" not in head:
        raise HTTPException(status_code=422, detail="That file is not an image.")
    try:
        image = base64.b64decode(body, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(status_code=422, detail="That image did not arrive whole.") from exc
    if not thumbnails_mod._exists():
        raise HTTPException(status_code=404, detail="No pictures yet")
    try:
        thumb = await asyncio.to_thread(thumbnails_mod.upload, thumbnails_mod.store(),
                                        req.node, image, req.mode)
    except thumbnails_mod.UploadError as exc:
        status = 404 if "No picture row" in str(exc) else 422
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    log.info("thumbnails: %s uploaded by an admin (%s)", thumb.node_id, req.mode)
    return {"node": thumb.node_id, "status": thumb.status, "mode": req.mode,
            "thumbnail": thumb.as_dict()}


class ThumbnailRun(BaseModel):
    limit: int = Field(10, ge=1, le=500)
    nodes: list[str] = Field(default_factory=list, max_length=500)
    regenerate: bool = False
    retry_failed: bool = False


@app.post("/api/admin/thumbnails/run")
async def admin_thumbnail_run(req: ThumbnailRun, request: Request) -> dict:
    """Paint pictures now, in the background, inside the daily ceiling.
    Returns at once; the review page polls the list to watch them arrive."""
    _require_admin(request)
    ok, why = thumbnails_mod.configured()
    if not ok:
        raise HTTPException(status_code=409, detail=f"Cannot paint: {why}.")
    held = thumbnails_mod.store()
    todo = thumbnails_mod.wanted(topics_mod.category_tree(), held,
                                 regenerate=req.regenerate,
                                 retry_failed=req.retry_failed,
                                 only=req.nodes)
    if not todo:
        # Said rather than "started": a Repaint of a node the tree has since
        # pruned, or a Paint with nothing left, would otherwise report work
        # that never happens.
        raise HTTPException(status_code=409, detail=(
            "Nothing to paint: that node is no longer in the category tree."
            if req.nodes else "Nothing to paint: every node has a picture."))
    room = thumbnails_mod.daily_room(held)
    if room <= 0:
        raise HTTPException(status_code=409, detail=(
            "Today's image ceiling (THUMBNAILS_DAILY_IMAGES) is used up; "
            "try again tomorrow or raise it."))

    async def _run() -> None:
        result = await thumbnails_mod.backfill(
            req.limit, only=req.nodes, regenerate=req.regenerate,
            retry_failed=req.retry_failed)
        log.info("thumbnails (admin run): %s",
                 {k: v for k, v in result.items() if k != "nodes"})

    _BACKGROUND.add(asyncio.create_task(_run()))
    return {"started": True, "limit": req.limit, "wanted": len(todo),
            "room_today": room}


@app.get("/admin/push", include_in_schema=False)
async def admin_push_page(request: Request):
    """Big stories (§562): what the detector found, and the one button that
    sends a story to everybody. A shell; the endpoints check who is asking."""
    if not _admin_configured():
        raise HTTPException(status_code=404, detail="Not found")
    page = PROJECT_ROOT / "admin_ui" / "push.html"
    return HTMLResponse(page.read_text(encoding="utf-8"),
                        headers={"Cache-Control": "no-store",
                                 "X-Robots-Tag": "noindex"})


@app.get("/api/admin/push")
async def admin_push(request: Request) -> dict:
    _require_admin(request)
    state = push_mod.status()
    stories = await asyncio.to_thread(push_stories.admin_list, PUSH)
    return {"available": state["available"], "reason": state["reason"],
            "stories": stories}


class PushDecision(BaseModel):
    id: str = Field(..., min_length=1, max_length=80)
    status: str = Field(..., pattern=r"^(approved|dismissed)$")


@app.post("/api/admin/push/decide")
async def admin_push_decide(req: PushDecision, request: Request) -> dict:
    """Send a big story to everybody, or dismiss it. Sending happens on the
    next pass, once its episode is written - never from this request."""
    _require_admin(request)
    row = push_stories.store().get(req.id)
    if row is None or row["kind"] != push_stories.BREAKING:
        raise HTTPException(status_code=404, detail="No such story.")
    return {"ok": True, "story": push_stories.store().decide(req.id, req.status, time.time())}


# --- Communities to reach (§579, communities.py) -----------------------------
# Facebook groups, subreddits, X Communities, Discord servers and Slack
# communities whose admins might share FAM with their members. Found by web
# search; each card says how a person reaches the admins through the
# community's own public channel. FAM never messages anybody
# ([no-social-posting], [community-outreach]).

#: One search at a time: a second press while one runs would bill the same
#: searches twice.
_GROUPS_RUNNING: list = []


@app.get("/admin/groups", include_in_schema=False)
async def admin_groups_page(request: Request):
    """The outreach page. A shell; every card on it is fetched from the
    endpoints below, which are what check who is asking."""
    if not _admin_configured():
        raise HTTPException(status_code=404, detail="Not found")
    page = PROJECT_ROOT / "admin_ui" / "groups.html"
    return HTMLResponse(page.read_text(encoding="utf-8"),
                        headers={"Cache-Control": "no-store",
                                 "X-Robots-Tag": "noindex"})


#: `(when, subjects)`: the suggestions, worked out at most every ten
#: minutes. The page polls every eight seconds, and each poll reading 200
#: cached episodes and their categories is database work for nothing (§574).
_GROUPS_SUGGESTED: list = [0.0, []]
GROUPS_SUGGESTED_SECONDS = 600


def _groups_suggested() -> list:
    """Subjects to search when the person names none: the categories of the
    most played kept episodes."""
    now = time.time()
    if now - _GROUPS_SUGGESTED[0] < GROUPS_SUGGESTED_SECONDS:
        return list(_GROUPS_SUGGESTED[1])
    found = communities.suggested_subjects(
        SCRIPT_CACHE, lambda key: _category_label(_episode_category(key)))
    _GROUPS_SUGGESTED[:] = [now, found]
    return list(found)


def _groups_opens(leads: list[dict]) -> None:
    """Each lead's link, counted (§624): `opens` is how many times its
    share link was followed (reported by the page, so a crawler is not an
    open), and `own_link` whether the link is this community's alone. A
    link made before §624 is one every group with that episode shares, so
    its count says nothing about one group; the card says so. Never raises."""
    for lead in leads:
        share_id = communities.share_id_of(lead.get("share_url") or "")
        if not share_id:
            continue
        try:
            record = SHARES.get(share_id) or {}
        except Exception:  # noqa: BLE001 - a count is not worth the list
            record = {}
        lead["opens"] = int(record.get("opens") or 0)
        lead["own_link"] = record.get("user_id") == communities.sharer_for(lead.get("id") or "")


@app.get("/api/admin/groups/kit")
async def admin_groups_kit(request: Request, id: str = Query(..., min_length=3, max_length=140)) -> dict:
    """Everything a person sends a community's admin to post one episode
    natively (§624): the community's own link (for the first comment), the
    photo (§622), the clip (§623), suggested words, and how many times the
    link has been opened. Read only: nothing is made, voiced or sent."""
    _require_admin(request)
    if not communities._exists():
        raise HTTPException(status_code=404, detail="No leads yet")
    lead = await asyncio.to_thread(communities.store().get, id)
    if lead is None:
        raise HTTPException(status_code=404, detail="No such lead")
    share_id = communities.share_id_of(lead.get("share_url") or "")
    record = await _share_titled(SHARES.get(share_id)) if share_id else None
    if not record:
        raise HTTPException(status_code=409, detail=(
            "Listen to this lead's episode first: that makes the link the kit is built on."))
    hook = await _share_hook(record)
    minutes = as_minutes(record.get("minutes"), 1)
    link = lead["share_url"]
    return {
        "url": link,
        "photo": _share_image_url(share_id, "post.jpg", request) + "?download=1",
        "clip": f"/api/admin/share/{quote(share_id)}/clip.mp4",
        "caption": communities.caption_for(record.get("title") or "", hook, minutes),
        "first_comment": f"Listen to the full episode: {link}",
        "opens": int(record.get("opens") or 0),
        "own_link": record.get("user_id") == communities.sharer_for(lead["id"]),
    }


@app.get("/api/admin/groups")
async def admin_groups(request: Request, status: str = "", platform: str = "") -> dict:
    """Every lead (to contact first, best first), whether a search can run,
    today's searches, the last run, and subjects to suggest."""
    _require_admin(request)
    if status and status not in communities.STATUSES and status != communities.SET_ASIDE:
        raise HTTPException(status_code=422, detail="Unknown status.")
    if platform and platform not in communities.PLATFORMS:
        raise HTTPException(status_code=422, detail="Unknown platform.")
    leads = []
    if communities._exists():
        leads = await asyncio.to_thread(communities.store().all, status, platform)
        await asyncio.to_thread(_groups_opens, leads)
    suggested = await asyncio.to_thread(_groups_suggested)
    health = await asyncio.to_thread(communities.health)
    return {"health": health, "running": bool(_GROUPS_RUNNING),
            "leads": leads, "suggested": suggested}


class GroupsRun(BaseModel):
    subjects: list[str] = Field(default_factory=list, max_length=20)
    platforms: list[str] = Field(default_factory=list, max_length=5)


@app.post("/api/admin/groups/run")
async def admin_groups_run(req: GroupsRun, request: Request) -> dict:
    """Look for communities now, in the background, inside the ceilings.
    Returns at once; the page polls the list to watch the cards arrive."""
    _require_admin(request)
    ok, why = communities.available()
    if not ok:
        raise HTTPException(status_code=409, detail=f"Cannot search: {why}.")
    if _GROUPS_RUNNING:
        raise HTTPException(status_code=409, detail="A search is already running.")
    unknown = [p for p in req.platforms if p not in communities.PLATFORMS]
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown platform: {unknown[0]}.")
    subjects = [" ".join(s.split())[:80] for s in req.subjects if s and s.strip()]
    if not subjects:
        # Asked fresh: a run is a press, not a poll.
        _GROUPS_SUGGESTED[0] = 0.0
        subjects = await asyncio.to_thread(_groups_suggested)
    if not subjects:
        raise HTTPException(status_code=422, detail=(
            "Name a subject to search for: FAM has no played episodes to suggest one from."))

    async def _run() -> None:
        try:
            report = await communities.run(SCRIPT_CACHE, subjects, req.platforms)
            log.info("communities (admin run): %s",
                     {k: v for k, v in report.items() if k != "screened"})
        except Exception:  # noqa: BLE001 - recorded, never raised into nothing
            log.exception("communities: the run failed")
        finally:
            _GROUPS_RUNNING.clear()

    _GROUPS_RUNNING.append(time.time())
    _BACKGROUND.add(asyncio.create_task(_run()))
    return {"started": True, "subjects": subjects}


class GroupsSend(BaseModel):
    #: The community's link, as the person copied it.
    url: str = Field(..., min_length=8, max_length=500)
    #: What to pitch it on; its name when empty.
    subject: str = Field("", max_length=80)
    #: Anything the person knows about it, for Egan.
    note: str = Field("", max_length=600)


@app.post("/api/admin/groups/send")
async def admin_groups_send(req: GroupsSend, request: Request) -> dict:
    """Send one community to Egan (§581): looked up through its platform's
    API or the web, its public way to the admins worked out, judged and
    drafted for. Kept as a lead to contact whatever its fit; nothing is sent
    to anybody."""
    _require_admin(request)
    try:
        return await communities.lookup(SCRIPT_CACHE, req.url, req.subject, req.note)
    except communities.NotACommunity as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except communities.DailyCeiling as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except communities.NotPitched as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


class GroupsLead(BaseModel):
    id: str = Field(..., min_length=3, max_length=140, pattern=r"^[a-z]+:[A-Za-z0-9._:-]+$")


@app.post("/api/admin/groups/listen")
async def admin_groups_listen(req: GroupsLead, request: Request) -> dict:
    """The card's kept episode as a share link FAM owns, to hear before it
    goes in a message: nobody vouches for audio they have not heard."""
    _require_admin(request)
    if not communities._exists():
        raise HTTPException(status_code=404, detail="No leads yet")
    held = communities.store()
    lead = await asyncio.to_thread(held.get, req.id)
    if lead is None:
        raise HTTPException(status_code=404, detail="No such lead")
    episode = lead.get("episode") or {}
    if not episode.get("query"):
        raise HTTPException(status_code=409, detail="This lead has no kept episode.")
    try:
        # A link of this community's own (§624), so its opens are its own.
        share = SHARES.create(communities.sharer_for(req.id), episode["query"],
                              as_minutes(episode.get("minutes") or 1),
                              episode.get("title") or "")
    except sharing.ShareError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    link, public = _share_url(share["id"], request)
    if not public:
        raise HTTPException(status_code=409, detail=(
            "This server does not know its public address, so the episode "
            "link would not open for anybody else. Set PUBLIC_BASE_URL."))
    await asyncio.to_thread(held.listened, req.id, time.time(), link)
    return {"url": link}


#: Rendered clips, newest last: (share id, title, host) -> (made at, MP4).
#: One is about a megabyte and is asked for once or twice by one person.
_CLIPS: "OrderedDict[tuple, tuple[float, bytes]]" = OrderedDict()
CLIP_MEMORY = 4
#: One clip is rendered at a time: it is seconds of one core's work.
_CLIP_LOCK = asyncio.Lock()


def _clip_audio(record: dict):
    """The shared episode's kept audio (`cache.StoredAudio`) in whichever
    voice it was last played, or None. Reads only: nothing is voiced."""
    if SCRIPT_CACHE is None:
        return None
    key = _heard_key(record.get("query") or "",
                     max(1, as_minutes(record.get("minutes"), 1)),
                     record.get("episode") or "")
    if not key:
        return None
    rates = []
    try:
        rates.append(int(build_engine().sample_rate))
    except Exception:  # noqa: BLE001 - the production rates below
        pass
    for voice in SCRIPT_CACHE.audio_voices(key):
        for rate in dict.fromkeys(rates + [24000, 22050]):
            found = SCRIPT_CACHE.get_audio(key, voice, rate)
            if found is not None:
                return found
    return None


@app.get("/api/admin/share/{share_id}/clip.mp4")
async def admin_share_clip(share_id: str, request: Request) -> Response:
    """A shared episode's opening as a captioned video to post natively
    (`clip.py`, §623): 15-30 seconds of its kept audio, the words on screen.

    Admin only, where the photo (`share_post`) is public: a clip is seconds
    of processor time to make, so it is not something a stranger's request
    may start. Cut from kept audio and its measured sentence timings -
    nothing is voiced, written or guessed, so an episode not yet played
    through has no clip and the answer says so. FAM posts nothing: the
    person downloads this and sends or uploads it."""
    _require_admin(request)
    record = await _share_titled(SHARES.get(share_id))
    if not record:
        raise HTTPException(status_code=404, detail="No such share.")
    host = _share_host(request)
    title = record.get("title") or ""
    key = (share_id, title, host)
    kept = _CLIPS.get(key)
    if kept is None:
        import clip as clip_mod

        async with _CLIP_LOCK:
            audio = await asyncio.to_thread(_clip_audio, record)
            if audio is None:
                raise HTTPException(status_code=409, detail=(
                    "This episode has no kept audio yet. Play it through once "
                    "from its link, then make the clip."))
            if not audio.starts or len(audio.starts) != len(audio.sentences):
                raise HTTPException(status_code=409, detail=(
                    "This episode's audio was kept without sentence timings, "
                    "so captions cannot be placed on it. No clip."))
            _row, picture = await asyncio.to_thread(_preview_picture, record)
            data = await asyncio.to_thread(
                lambda: clip_mod.render(audio.pcm(), audio.sample_rate,
                                        audio.sentences, audio.starts,
                                        picture, title, host))
        if not data:
            raise HTTPException(status_code=409, detail=(
                "No clip could be cut: the episode's first sentence runs "
                f"past {int(clip_mod.LONGEST)} seconds, or the video encoder failed."))
        kept = (time.time(), data)
        _CLIPS[key] = kept
        while len(_CLIPS) > CLIP_MEMORY:
            _CLIPS.popitem(last=False)
    name = re.sub(r"[^A-Za-z0-9_-]", "", share_id)
    return Response(content=kept[1], media_type="video/mp4", headers={
        "Cache-Control": "private, no-store",
        "Content-Disposition": f'attachment; filename="fam-{name}.mp4"'})


class GroupsMove(BaseModel):
    id: str = Field(..., min_length=3, max_length=140, pattern=r"^[a-z]+:[A-Za-z0-9._:-]+$")
    status: str = Field(..., pattern="^(new|contacted|replied|invited|joined|passed)$")
    #: What the person found or agreed, in their words.
    notes: Optional[str] = Field(None, max_length=2000)
    #: The admin's handle on the platform, as the person found it there.
    handle: Optional[str] = Field(None, max_length=120)


@app.post("/api/admin/groups/move")
async def admin_groups_move(req: GroupsMove, request: Request) -> dict:
    """Move a lead along: contacted, replied, invited, joined or passed.
    Nothing is sent from here; the person reached the admin themselves."""
    _require_admin(request)
    if not communities._exists():
        raise HTTPException(status_code=404, detail="No leads yet")
    held = communities.store()
    lead = await asyncio.to_thread(held.get, req.id)
    if lead is None:
        raise HTTPException(status_code=404, detail="No such lead")
    if lead["status"] == communities.SET_ASIDE:
        raise HTTPException(status_code=409, detail="A set-aside lead is for audit only.")
    if (req.status != lead["status"]
            and req.status not in communities.MOVES.get(lead["status"], set())):
        raise HTTPException(status_code=409, detail=(
            f"A lead that is {lead['status']} cannot move to {req.status}."))
    # The person's own words, kept without a phone number or an email that
    # is not the community's published contact ([community-outreach]).
    keep = lead.get("public_contact") or []
    handle = req.handle
    if handle is not None:
        handle = communities.scrub(" ".join(handle.split()), keep)
    notes = communities.scrub(req.notes, keep) if req.notes is not None else None
    await asyncio.to_thread(held.move, req.id, req.status, time.time(),
                            notes=notes, handle=handle)
    return {"lead": await asyncio.to_thread(held.get, req.id)}


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    # Headers are forwarded, not dropped. A 429 from the quota carries the
    # whole verdict in `X-FAM-Quota` - what the limit was, what is left, when
    # it resets - and a handler that kept only the sentence would leave the
    # interface able to say "no" and nothing else.
    headers = getattr(exc, "headers", None) or {}
    body = {"error": exc.detail}
    # The same verdict in the body as well as the header, because a header is
    # the one part of a response a client routinely cannot reach: `fetch`
    # hides it cross-origin without `expose_headers`, and every wrapper that
    # turns a failed response into an exception keeps the body and drops the
    # rest. The limit screen needs the numbers, so they travel where they
    # cannot be lost.
    if headers.get("X-FAM-Quota"):
        try:
            body["quota"] = json.loads(headers["X-FAM-Quota"])
        except Exception:  # noqa: BLE001 - a malformed header must not mask the error
            log.exception("could not attach the quota verdict to a refusal")
    if headers.get("X-FAM-Refused-By"):
        body["refused_by"] = headers["X-FAM-Refused-By"]
    return JSONResponse(body, status_code=exc.status_code, headers=headers or None)


# --- the waitlist (WAITLIST.md) -------------------------------------------
#
# One database, one account: joining creates the real FAM account, waitlisted,
# and granting access flips its status. Viral Loops is told through the outbox
# and never waited on. Place in line is counted here (`waitlist.ordered`) and
# used everywhere - the status page, the admin table and "grant the top N".

def _initials(name: str, handle: str) -> str:
    words = [w for w in (name or "").split() if w[:1].isalnum()]
    if len(words) >= 2:
        return (words[0][0] + words[1][0]).upper()
    if words:
        return words[0][:2].upper()
    return (handle or "?")[:2].upper()


def _waitlist_after_signup(user_id: str, referral_code: str = "") -> None:
    """The waitlist half of a new account, if it was created on the list.

    Sets who invited them (once), makes inviter and invitee friends straight
    away - a mutual follow is what a friend *is* here, so "Your FAM" on the
    waitlist and Your Friends in the app are the same rows - and queues their
    registration with Viral Loops. Never raises: the account already exists,
    and nothing about the waitlist may turn a successful sign-up into an error.
    """
    try:
        if WAITLIST.status_of(user_id) != waitlist_mod.WAITLISTED:
            return
        joined = WAITLIST.join(user_id, referral_code,
                               referrals_per_hour=settings.waitlist_referrals_per_hour)
        if joined.get("capped"):
            log.warning("waitlist: invite code %r passed its hourly cap; %r joined"
                        " without crediting it", referral_code, user_id)
        if joined["referrer"]:
            for a, b in ((user_id, joined["referrer"]), (joined["referrer"], user_id)):
                try:
                    SOCIAL.follow(a, b)
                except social_mod.SocialError:
                    log.exception("could not make waitlist friends %r -> %r", a, b)
        if not WAITLIST.has_action(user_id, "register"):
            WAITLIST.enqueue(user_id, "register")
            _kick_viral_loops()
    except Exception:  # noqa: BLE001 - the sign-up already succeeded
        log.exception("waitlist bookkeeping failed for %r", user_id)


def _admit_admin(listener):
    """An admin is never on the waitlist: the listener, let in if it is one.

    `FAM_ADMIN_ACCOUNTS` names who runs FAM, and the person checking what the
    waitlist looks like must not end up in its line - signing up at
    `/waitlist`, or signing in to an account the line already holds, leaves an
    admin's account `active`. Viral Loops is told only if it was told about
    them in the first place (a `register` already queued), so a fresh admin
    never appears on its leaderboard. Anyone else is returned untouched.
    """
    if listener is None or listener.status != waitlist_mod.WAITLISTED:
        return listener
    if not _allowed_admin(listener):
        return listener
    user = listener.user_id
    WAITLIST.grant([user], flag=WAITLIST.has_action(user, "register"),
                   notify=False)
    log.info("waitlist: %r is an admin account; kept off the line", user)
    return ACCOUNTS.listener_of(user)


def _waitlist_preview(place_of_next: int, cutoff: int) -> dict:
    """The numbers an admin's status page draws: where the next person to join
    would land, so the page shows exactly what a new member sees."""
    return {"place": place_of_next, "total": place_of_next, "cutoff": cutoff,
            "places_until": max(0, place_of_next - cutoff),
            "in_next_batch": bool(cutoff and place_of_next <= cutoff)}


def _kick_viral_loops() -> None:
    """Deliver the outbox now, in the background. Never awaited by a request."""
    if not VIRAL_LOOPS.configured:
        return
    try:
        task = asyncio.get_running_loop().create_task(
            viral_loops_mod.drain(WAITLIST, VIRAL_LOOPS))
        _BACKGROUND.add(task)
        task.add_done_callback(_BACKGROUND.discard)
    except RuntimeError:
        pass  # no running loop (a synchronous caller); the timer delivers it


#: Refusals caused by a request shape FAM has since corrected; their calls are
#: sent again once at boot (PROBLEMS.md §205).
VIRAL_LOOPS_FIXED_REFUSALS = (("flag", "'participants' is required"),)


def _held_episode_keys() -> set:
    """The cache keys of every episode somebody saved, shared or vibed (§237).

    Derived from the three stores on every sweep rather than counted up and
    down as people press things: a tally kept beside the stores drifts the
    first time one path forgets to decrement it, and the failure is invisible
    - audio kept forever, or a saved episode's audio deleted. The key is
    `cache_key` of the question and the length, exactly as a shared link's
    replay builds it (§106), once researched and once not, because a row
    does not record which.

    Cost: one hash per distinct episode held - about two seconds per million.
    Past ten million or so, record the key on the row at save time instead.
    """
    pairs = set()
    keys = set()
    for read in (SAVED.episodes, SHARES.episodes, SOCIAL.vibed_episodes):
        try:
            pairs.update((q, as_minutes(m or 0)) for q, m in read())
        except Exception:
            log.exception("audio sweep: could not read what is held from %s",
                          getattr(read, "__qualname__", read))
            raise
    # An episode sent in a message is shared too (§288): its question, and
    # the exact episode the message names.
    try:
        for query, minutes, episode in MESSAGES.episodes():
            pairs.add((query, as_minutes(minutes)))
            parsed = parse_episode_id(episode) if episode else None
            if parsed is not None:
                keys.add(parsed[0])
    except Exception:
        log.exception("audio sweep: could not read what is held from messages")
        raise
    # Its archive copy, when its question was written again since (§612):
    # that copy is the episode that was sent.
    keys.update(_sent_episode_keys())
    for query, minutes in pairs:
        if not query:
            continue
        for searched in (True, False):
            keys.add(cache_key(query, minutes, None, "", searched))
    return keys


def _sent_episode_keys() -> set:
    """The keys holding each episode a message names, by its exact id - the
    key, or the archive copy made when its question was written again
    (§612). The sweep keeps an archive copy's audio only for these."""
    out = set()
    if SCRIPT_CACHE is None:
        return out
    for episode in _sent_episode_ids():
        key = SCRIPT_CACHE.resolve_episode(episode)
        if key:
            out.add(key)
    return out


def _sent_episode_ids() -> set:
    """Every episode id a message, a share link, a saved row or a vibe names
    (§612): each is kept, and replayed by id, as long as the row is."""
    ids = {episode for _q, _m, episode in MESSAGES.episodes() if episode}
    ids.update(SHARES.episode_ids())
    # Saved and vibed episodes too (§612): kept as long as they are.
    ids.update(SAVED.episode_ids())
    ids.update(SOCIAL.vibed_episode_ids())
    return {e for e in ids if parse_episode_id(e) is not None}


def _hold_sent_episodes(now: float | None = None) -> int:
    """Keep every episode sent in a message for as long as the message is
    there (§612, at the owner's direction: "they should all be cached").

    A sent episode was pinned for two weeks at send (`_pin_heard`) and its
    script outlived that only if its audio had been kept (§237) - so a
    message older than two weeks, one whose audio was never kept, or one
    whose question was written again (its audio was deleted as an archive
    copy) played by its question and wrote a new episode. Each sweep now
    holds the script of every episode a message names - the key or its
    archive copy, a row past its clock included - a week and a day ahead,
    the same margin as kept audio. Returns how many were held."""
    if SCRIPT_CACHE is None:
        return 0
    hold = getattr(SCRIPT_CACHE, "hold_episode", None)
    if hold is None:
        return 0
    until = (time.time() if now is None else now) + cache_mod.kept_pin_seconds()
    held = 0
    for episode in _sent_episode_ids():
        if hold(episode, until):
            held += 1
    return held


#: Whether the last audio sweep ran, and what it did - `/api/health` says.
_AUDIO_SWEEP: dict = {}
#: The boot check's answer: did the bucket take a write, a read and a delete.
_AUDIO_STORE_CHECK: dict = {}


async def _check_audio_store() -> None:
    _AUDIO_STORE_CHECK.update(await asyncio.to_thread(audio_store_mod.verify))
    if _AUDIO_STORE_CHECK.get("ok"):
        log.info("audio store: R2 bucket %s answered in %sms",
                 settings.audio_bucket, _AUDIO_STORE_CHECK.get("ms"))
    else:
        # Failing uploads fall back to scripts.db by themselves; this says so
        # once, loudly, rather than once per episode.
        log.error("audio store: the R2 bucket did not answer (%s); new audio"
                  " stays in scripts.db until it does",
                  _AUDIO_STORE_CHECK.get("why"))


async def _watch_memory_forever(every: float = 15.0) -> None:
    """§334: Render restarts the server when it runs out of memory, and the
    state worth seeing is the one just before - so the server records its
    own size and logs a full report (`memory_report.watch_step`) as it grows.
    §335: every 15 seconds, and a rise of `JUMP_MB` between two samples is
    logged with what was running (`memory_report.jump_step`)."""
    import memory_report
    previous = None
    since = time.time()
    while True:
        try:
            # What the event loop is running, named by coroutine (§335).
            tasks: dict = {}
            for task in asyncio.all_tasks():
                coro = task.get_coro()
                name = getattr(coro, "__qualname__", None) or task.get_name()
                tasks[name] = tasks.get(name, 0) + 1
            running = [{"task": k, "count": v} for k, v in
                       sorted(tasks.items(), key=lambda kv: -kv[1])[:25]]
            rss = memory_report.rss_mb()
            jump = memory_report.jump_step(previous, rss, since, running)
            if jump:
                log.warning("memory jump: %s -> %s MB - %s", jump["from_mb"],
                            jump["to_mb"], json.dumps(jump, default=str))
            previous, since = rss, time.time()
            snap = await asyncio.to_thread(memory_report.watch_step, None, rss)
            if snap:
                log.warning("memory watch: passed %s MB - %s", snap["crossed_mb"],
                            json.dumps(snap, default=str))
        except Exception:  # noqa: BLE001 - a watch that dies watches nothing
            log.exception("memory watch failed; trying again")
        await asyncio.sleep(every)


#: What the boot's move of inline pictures did (§330) - `/api/health` says.
_IMAGE_MOVE: dict = {}


async def _move_images_to_bucket(batch: int = 200) -> None:
    """Move every picture still held inline into the bucket, a batch per
    store at a time so no more than one batch is in memory, until a pass
    moves nothing. Once per boot; new pictures go to the bucket as they are
    saved, so after the first deploy this finds nothing."""
    stores = {"profiles": SOCIAL, "groups": MESSAGES, "mixes": MIXES}
    if thumbnails_mod._exists():
        stores["thumbnails"] = thumbnails_mod.store()
    total: dict = {}
    try:
        while True:
            moved = await asyncio.to_thread(image_store.migrate, batch, stores)
            counts = {k: v for k, v in moved.items() if isinstance(v, int)}
            for label, n in counts.items():
                total[label] = total.get(label, 0) + n
            failed = {k: v for k, v in moved.items() if not isinstance(v, int)}
            if failed or not any(counts.values()):
                if failed:
                    total["failed"] = failed
                break
    except Exception:  # noqa: BLE001 - what stays inline still draws
        log.exception("could not move pictures to the bucket")
        total["error"] = "move failed"
    _IMAGE_MOVE.update({"at": time.time(), **total})
    if any(isinstance(v, int) and v for v in total.values()):
        log.info("image store: moved %s picture(s) to the bucket", total)


#: What the last tidy removed, for `/api/health` (§763).
_TIDY: dict = {}


def _tidy_stores() -> dict:
    """One pass of every store's own expiry (§763): how many rows each gave
    up. Each step stands alone - one that fails is recorded and the rest
    still run. Nothing here touches accounts, messages, the follow graph,
    plays or metering: those are kept on purpose."""
    import daily_edition as _daily
    import trending_bank as _bank
    import wikimedia as _wikimedia

    def scripts() -> int:
        try:
            _hold_sent_episodes()  # §612: a sent episode is held, not purged
        except Exception:  # noqa: BLE001 - then purge nothing this pass
            log.exception("could not hold sent episodes before the purge")
            return 0
        return getattr(SCRIPT_CACHE, "purge_expired", lambda: 0)()

    steps = (("scripts", scripts),
             ("attachments", ATTACHMENTS.purge_expired),
             ("reference_answers", lambda: _wikimedia.store().prune()),
             ("trending_editions", lambda: _bank.store().prune()),
             ("daily_editions", lambda: _daily.store().prune()))
    counts: dict = {}
    for name, step in steps:
        try:
            counts[name] = int(step() or 0)
        except Exception as exc:  # noqa: BLE001 - reported, the rest still run
            log.exception("tidy: %s failed", name)
            counts[name] = None
            counts.setdefault("errors", {})[name] = str(exc)[:120]
    return counts


async def _tidy_stores_forever(every: float = 3600.0, first: float = 60.0) -> None:
    """§763: expiry on a clock, not at boot. Production is deployed by hand
    now (§762), so a purge that ran only when the server started would run
    whenever somebody remembered to deploy."""
    await asyncio.sleep(first)
    while True:
        try:
            counts = await asyncio.to_thread(_tidy_stores)
            # §764: audio still held in rows, which with a bucket is none.
            inline = getattr(SCRIPT_CACHE, "audio_inline_bytes", None)
            held = await asyncio.to_thread(inline) if inline else None
            _TIDY.clear()
            _TIDY.update({"at": time.time(), "removed": counts,
                          "audio_in_rows_mb": None if held is None
                          else round(held / 1048576, 1)})
            if any(v for k, v in counts.items() if k != "errors"):
                log.info("tidy: removed %s", counts)
        except Exception:  # noqa: BLE001 - a loop that dies stops tidying
            log.exception("tidy failed; trying again next hour")
            _TIDY.update({"at": time.time(), "error": "tidy failed"})
        await asyncio.sleep(every)


async def _sweep_audio_forever(every: float = 3600.0) -> None:
    """§237: once an hour, a week-old episode's audio is kept (saved, shared
    or vibed) or deleted, and queued bucket deletes are sent. Once a day it
    also releases kept audio nobody holds any more."""
    last_full = 0.0
    while True:
        try:
            sent = await asyncio.to_thread(_hold_sent_episodes)
            held = await asyncio.to_thread(_held_episode_keys)
            named = await asyncio.to_thread(_sent_episode_keys)
            full = time.time() - last_full >= 86400
            counts = await asyncio.to_thread(
                SCRIPT_CACHE.sweep_audio, held, None, full, named)
            if full:
                last_full = time.time()
            drain = getattr(SCRIPT_CACHE, "drain_deletes", None)
            deleted = await asyncio.to_thread(drain) if drain else 0
            _AUDIO_SWEEP.update({"at": time.time(), "held": len(held),
                                 "sent_held": sent,
                                 "objects_deleted": deleted, **counts})
            if any(counts.values()) or deleted:
                log.info("audio sweep: %s, %d object(s) deleted", counts, deleted)
        except Exception:  # noqa: BLE001 - a loop that dies stops keeping
            # A sweep that could not read what is held must not delete
            # anything, and does not: `_held_episode_keys` raised first.
            log.exception("audio sweep failed; trying again next hour")
            _AUDIO_SWEEP.update({"at": time.time(), "error": "sweep failed"})
        await asyncio.sleep(every)


async def _drain_viral_loops_forever(every: float = 300.0) -> None:
    for action, error in VIRAL_LOOPS_FIXED_REFUSALS:
        try:
            if n := WAITLIST.reopen_refused(action, error):
                log.info("viral loops: re-sending %d %s call(s) refused for %r",
                         n, action, error)
        except Exception:  # noqa: BLE001 - never stop the drain over this
            log.exception("could not reopen refused viral loops calls")
    while True:
        try:
            result = await viral_loops_mod.drain(WAITLIST, VIRAL_LOOPS)
            if result["sent"] or result["failed"] or result["refused"]:
                log.info("viral loops outbox: %s", result)
        except Exception:  # noqa: BLE001 - a loop that dies stops retrying
            log.exception("viral loops outbox drain failed")
        await asyncio.sleep(every)


def _notice_bases() -> tuple[str, str]:
    """(where a claim link points, the app's home) for a waitlist notice.
    Never relative - it is read in a mail app or a text - and never the host
    an admin happened to grant from, so every notice names the same one."""
    home = settings.app_home_url
    # "Open FAM" opens the app: the bare address is the website (§719).
    return (settings.public_base_url or home), home + APP_PATH


def _drain_notices(base: str = "", home: str = "") -> dict:
    if not base:
        base, home = _notice_bases()
    return waitlist_notify.drain(WAITLIST, base, home,
                                 testflight=settings.testflight_url)


def _kick_notices() -> None:
    """Send the notices just queued, in the background (§587)."""
    try:
        task = asyncio.get_running_loop().create_task(
            asyncio.to_thread(_drain_notices))
        _BACKGROUND.add(task)
        task.add_done_callback(_BACKGROUND.discard)
    except RuntimeError:
        pass  # no running loop; the timer sends it


async def _drain_notices_forever(every: float = 300.0) -> None:
    while True:
        try:
            result = await asyncio.to_thread(_drain_notices)
            if result["sent"] or result["failed"]:
                log.info("waitlist notices: %s", result)
        except Exception:  # noqa: BLE001 - a loop that dies stops retrying
            log.exception("waitlist notice drain failed")
        await asyncio.sleep(every)


def _referral_link(request: Request, code: str) -> str:
    # Never relative: this link is pasted into other apps, where `/waitlist`
    # is not a link at all. A server with no public host of its own (a
    # laptop, a preview) hands out the app's home address instead.
    base = _public_base(request) or settings.app_home_url
    return f"{base}/waitlist?{waitlist_mod.REFERRAL_PARAM}={code}"


def _profile_state(user_id: str) -> dict:
    person = SOCIAL.person(user_id)
    prefs = PREFS.get(user_id)
    topics = list(prefs.interests)
    return {"name": person.get("name") or "", "handle": person.get("handle") or "",
            "avatar": person.get("avatar") or "", "topics": topics,
            # A photo is asked for and not required: a profile with a name, a
            # handle and something to be interested in is one a friend can
            # recognise and the feed can use.
            "complete": bool(person.get("name") and person.get("handle") and topics)}


def _waitlist_page() -> HTMLResponse:
    page = PROJECT_ROOT / "static" / "waitlist.html"
    return HTMLResponse(page.read_text(encoding="utf-8"),
                        headers={"Cache-Control": "no-store"})


@app.api_route("/waitlist", methods=["GET", "HEAD"], include_in_schema=False)
async def waitlist_landing(request: Request):
    """The waitlist's front door. A signed-in waitlisted account goes straight
    to its status page; an active one to the app."""
    listener = getattr(request.state, "listener", None)
    if (listener is not None and listener.status == waitlist_mod.WAITLISTED
            and not getattr(request.state, "bare_address", False)):
        return RedirectResponse("/waitlist/me", status_code=302)
    return _waitlist_page()


@app.get("/waitlist/me", include_in_schema=False)
async def waitlist_status_page(request: Request):
    listener = getattr(request.state, "listener", None)
    if listener is None or not listener.is_authenticated:
        return RedirectResponse("/waitlist", status_code=302)
    return _waitlist_page()


class WaitlistJoinRequest(BaseModel):
    email: str = Field(..., max_length=accounts_mod.MAX_EMAIL)
    #: Not asked for since §606 (the owner, reversing §571): joining is the
    #: email and the Terms box, and the password is the first step once let
    #: in. Still taken when sent - §571's web page and iOS builds 6 and 7
    #: send one (`old-clients`) - and set in the INSERT, as it was.
    password: str = Field("", max_length=accounts_mod.MAX_PASSWORD)
    referral_code: str = Field("", max_length=64)
    want_token: bool = False
    #: The join form's checkbox (§228). No longer asked (§749): the Terms
    #: come once let in. Kept when an older client still sends it.
    accept_terms: bool = False
    #: An optional FAM Ambassador code (§648): a right one makes the
    #: account an ambassador and lets it in at once.
    ambassador_code: str = Field("", max_length=40)
    #: Optional (§791, the owner 12.7: "an email and an optional phone
    #: number"): kept on the account as the app's sign-up keeps one, and
    #: what the let-in text is sent to. Empty is every join before §791.
    phone: str = Field("", max_length=accounts_mod.MAX_PHONE * 2)


def _admin_previewing_join(req, request: Request):
    """An admin who already has an account, typing it into the join form.

    The owner (09/10, PROBLEMS.md §233): admins put their own email into
    `/waitlist` to see the page a member sees, and on production they all
    have accounts already, so the join was refused "That email is already
    registered". Now an admin email whose password is right is signed in, as
    `/api/auth/login` would, and sent to the status page's admin preview
    (§216) - never put in line. Anybody else, or a wrong password, still
    gets the refusal, so the form says nothing new about who is an admin.

    Since §296 the form sends no password, so an admin is shown the preview
    only when this browser is already signed in as that admin; otherwise
    the refusal stands and the page opens its sign-in, which sends an admin
    to the preview as well.
    """
    try:
        email = accounts_mod.clean_email(req.email)
    except accounts_mod.AuthError:
        return None
    if email not in _admin_accounts():
        return None
    if not req.password:
        listener = getattr(request.state, "listener", None)
        if (listener is None or not listener.is_authenticated
                or listener.email != email or not _allowed_admin(listener)):
            return None
        listener = _admit_admin(listener)
        return {**listener.as_dict(), "admin": True, "redirect": "/waitlist/me"}
    # A password try like any other (§620): counted against the address.
    # A lock is answered as any refusal here is - with nothing: only an
    # admin's address reaches this line, so a 429 from it would tell the
    # form's visitor which addresses are admins.
    try:
        tried = _auth_attempt(request, "email", email)
    except HTTPException:
        return None
    try:
        listener = ACCOUNTS.log_in(email, req.password)
    except accounts_mod.AuthError:
        return None
    _auth_passed(tried)
    if not _allowed_admin(listener):
        return None
    listener = _admit_admin(listener)
    old = _session_token(request)
    token, _user_id = ACCOUNTS.new_session(listener.user_id)
    if old:
        ACCOUNTS.end_session(old)
    request.state.set_session = token
    return {**listener.as_dict(), "admin": True, "redirect": "/waitlist/me",
            **_maybe_token(request, token, req.want_token)}


@app.post("/api/waitlist/join")
async def waitlist_join(req: WaitlistJoinRequest, request: Request) -> dict:
    """Join: the app's own sign-up, then the waitlist half.

    **The email, and a phone number if they give one** (§791, the owner
    12.7): the number is optional, stored on the account in the INSERT as
    the app's sign-up stores one, and a number that will not do refuses the
    join with a sentence about the number, making nothing. No Terms box and
    no profile either since §749;
    both are the app's setup once let in (the owner, PROBLEMS.md §606,
    reversing §571, for the password): the
    account is made with no password (`passwordless`), as a Google-or-Apple
    one is, and the waitlist never asks for one. Let in, the account is
    recognised - this browser's session, or the let-in link (`/claim/<code>`,
    which signs a passwordless account in) - and the app's first step is
    setting a password (`/api/auth/me` `password_needed`). A join that still
    sends a password (§571's clients) has it checked by the app's rule and
    stored in the INSERT, as before.

    The same account the app will open with later - `ACCOUNTS.sign_up` on the
    session this browser already has - so granting access changes one column
    and moves nothing. **Joining the waitlist always puts the account on it**
    (10.2 packet), gate on or off: it used to follow `WAITLIST`, so on a
    server where the switch was not set a join made an active account,
    skipped the line and dropped the person into the app's own sign-up -
    which is what the owner hit. The gate still decides only whether the app
    is closed to them.
    """
    _rate_limit(request)
    # No Terms box on the join (§749, the owner 12.3: "they should only have
    # to put their email in, not agree to the terms and conditions"): the
    # Terms are asked once let in, on the app's first screen (`checkTerms`,
    # `/api/consent` - closed to the waitlisted, so never while waiting).
    # A client that still ticks one has it kept, as before.
    admin_seen = _admin_previewing_join(req, request)
    if admin_seen is not None:
        return admin_seen
    user, fresh = _signup_listener(request)
    try:
        listener = await asyncio.to_thread(ACCOUNTS.sign_up, user, req.email,
                                           req.password,
                                           phone=req.phone.strip(),
                                           waitlisted=True,
                                           passwordless=not req.password)
    except accounts_mod.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    listener = _admit_admin(listener)
    if req.accept_terms:
        _record_terms(request, listener.user_id)
    _waitlist_after_signup(listener.user_id, req.referral_code)
    # The account exists whatever the code says: a wrong one is reported
    # beside the join (`ambassador_error`) and the status page can take it
    # again, never a refused join that loses the person.
    ambassador_error = ""
    if req.ambassador_code.strip():
        try:
            await asyncio.to_thread(ACCOUNTS.redeem_ambassador, listener.user_id,
                                    req.ambassador_code)
            await asyncio.to_thread(_admit_ambassador, listener.user_id)
        except accounts_mod.AmbassadorError as exc:
            ambassador_error = str(exc)
    listener = ACCOUNTS.listener_of(listener.user_id)
    admin = _allowed_admin(listener)
    return {**listener.as_dict(), "admin": admin,
            **({"ambassador_error": ambassador_error} if ambassador_error else {}),
            # An admin is sent to the status page too, to see it as a member
            # would (`/api/waitlist/me`'s preview), never put in the line.
            "redirect": "/waitlist/me" if admin or listener.status == waitlist_mod.WAITLISTED
            else "/",
            **_signup_session(request, listener.user_id, fresh, req.want_token)}


@app.get("/api/waitlist/me")
async def waitlist_me(request: Request) -> dict:
    """Everything the status page draws, for the signed-in account.

    Place and "places until full access" come from `waitlist.ordered` and the
    admin's cutoff. Your FAM is this account's friends - mutual follows, the
    same list the app's Your Friends shows - and invites are the accounts that
    joined with this one's code.
    """
    _read_limit(request)
    user = _require_account(request)
    status = WAITLIST.status_of(user)
    code = WAITLIST.ensure_code(user)
    place = WAITLIST.place_of(user)
    cutoff = WAITLIST.cutoff()
    invites = WAITLIST.invites_of(user)
    friends = SOCIAL.friends(user)
    waiting = WAITLIST.waitlisted_among(p["user_id"] for p in friends)
    # Invitees first (they are what the page is counting), then any other
    # friend - somebody already in the app who followed back is FAM too.
    order = {uid: n for n, uid in enumerate(invites)}
    friends.sort(key=lambda p: order.get(p["user_id"], len(order)))
    account = ACCOUNTS.account(user) or {}
    profile = _profile_state(user)
    listener = getattr(request.state, "listener", None)
    admin = bool(listener is not None and listener.user_id == user
                 and _allowed_admin(listener))
    preview = (_waitlist_preview(WAITLIST.waitlisted_count() + 1, cutoff)
               if admin and place is None else None)
    return {
        "status": status,
        "waitlist": settings.waitlist,
        # An admin is never in line; `preview` is what a member joining now
        # would see, and the page draws it under an "Admin preview" note.
        "admin": admin,
        "preview": preview,
        "name": profile["name"] or account.get("display_name") or "",
        "place": place,
        "total": WAITLIST.waitlisted_count() if place is not None else 0,
        "cutoff": cutoff,
        "places_until": (max(0, place - cutoff) if place is not None else None),
        "in_next_batch": bool(place is not None and cutoff and place <= cutoff),
        "referral_code": code,
        "referral_link": _referral_link(request, code),
        "invites": len(invites),
        "unlock": waitlist_mod.next_unlock(
            len(invites), waitlist_mod.parse_unlocks(settings.waitlist_unlocks)),
        # Five friends earn a free month, from the day the app goes live (§577).
        "free_month": WAITLIST.free_month(user, invites=len(invites)),
        "fam": [{"name": p["name"], "handle": p["handle"], "avatar": p["avatar"],
                 "initials": _initials(p["name"], p["handle"]),
                 "invited": p["user_id"] in order,
                 "waitlisted": p["user_id"] in waiting} for p in friends],
        "profile": profile,
        # "Personalize your experience" (10.2 packet): what the status page's
        # profile editor fills its fields from. Their own, to them only.
        "details": {
            "email": account.get("email") or "",
            "phone": account.get("phone") or "",
            "birth_date": account.get("birth_date") or "",
            "location": PREFS.get(user).location.as_dict(),
            # False for an email-only join (§296): signing out is then
            # warned about, since this session is the only way back in.
            "has_password": _has_password(user),
        },
    }


#: The country codes the waitlist's phone field offers, longest first: how a
#: searcher's own number says which country they dial from.
_WAITLIST_DIAL_CODES = sorted(
    ("1", "44", "61", "64", "353", "27", "91", "49", "33", "34", "39", "31",
     "46", "47", "45", "41", "52", "55", "54", "81", "82", "86", "65", "971",
     "972", "234", "254", "63", "62", "48"), key=len, reverse=True)


def _dial_code(phone: str) -> str:
    """The country code at the front of an E.164 number, or ""."""
    digits = str(phone or "").lstrip("+")
    return next((c for c in _WAITLIST_DIAL_CODES if digits.startswith(c)), "")


def _waitlist_exact(term: str, searcher: str = "") -> str:
    """The account whose email or phone number is exactly `term`, or "".

    Exact only, never a prefix: an address or a number a person already
    knows finds its owner, and nothing typed lists anybody else's. A number
    typed without a country code is tried as a US number (+1) - the list's
    own default - and as the digits with a + in front, and first (10.8
    packet) as a number in the searcher's own country, its leading trunk 0
    dropped: a friend in London types "07700 900123", not "+44".
    """
    term = " ".join(str(term or "").split()).strip()
    if not term or term.startswith("@"):
        return ""
    if "@" in term:
        try:
            email = accounts_mod.clean_email(term)
        except accounts_mod.AuthError:
            return ""
        return ACCOUNTS.user_id_for(email) if email else ""
    digits = re.sub(r"[\s().\-]", "", term)
    if not re.fullmatch(r"\+?\d{7,15}", digits):
        return ""
    tries = [digits] if digits.startswith("+") else ["+1" + digits, "+" + digits]
    home = _dial_code((ACCOUNTS.account(searcher) or {}).get("phone", "")) if searcher else ""
    if home and not digits.startswith("+"):
        tries.insert(0, "+" + home + digits.lstrip("0"))
    for attempt in tries:
        try:
            phone = accounts_mod.clean_phone(attempt)
        except accounts_mod.AuthError:
            continue
        found = ACCOUNTS.user_id_for(phone)
        if found:
            return found
    return ""


def _require_waitlist_searcher(request: Request) -> str:
    """The status page's friend search is for the people on the list
    (§282): a waitlisted account, or an admin previewing the page. An
    account already in the app has the app's own search, which keeps the
    waitlist out of discovery (`_reachable`); this door must not open that
    from outside the page by a direct call."""
    user = _require_account(request)
    listener = getattr(request.state, "listener", None)
    admin = bool(listener is not None and listener.user_id == user
                 and _allowed_admin(listener))
    if not admin and WAITLIST.status_of(user) != waitlist_mod.WAITLISTED:
        raise HTTPException(status_code=403,
                            detail="Find friends with the search in FAM.")
    return user


#: Exact email or phone lookups one account may make a day (§282). Enough to
#: find the friends somebody means to; too few to walk a range of numbers
#: and learn who has an account. Name searches are not counted - they need a
#: handle, which is somebody choosing to be found, as `/api/people`.
WAITLIST_EXACT_PER_DAY = 20
_WAITLIST_EXACT: dict[str, list] = {}


def _exact_lookup_allowed(user: str, term: str) -> bool:
    """Whether `term` may be looked up as a whole email or number, counting
    it against the day's allowance when it is one."""
    looks_exact = "@" in (term or "").lstrip("@") or bool(re.fullmatch(r"[\d\s()+.\-]{7,}", term or ""))
    if not looks_exact:
        return True
    day = int(time.time() // 86400)
    seen = _WAITLIST_EXACT.get(user)
    if not seen or seen[0] != day:
        if len(_WAITLIST_EXACT) > 50_000:
            _WAITLIST_EXACT.clear()
        seen = _WAITLIST_EXACT[user] = [day, set()]
    if term.lower() in seen[1]:
        return True
    if len(seen[1]) >= WAITLIST_EXACT_PER_DAY:
        return False
    seen[1].add(term.lower())
    return True


@app.get("/api/waitlist/people")
async def waitlist_people(request: Request,
                          q: str = Query("", max_length=80)) -> dict:
    """Find a friend who is already on the list (the 10.15 packet).

    The status page's search bar: by name or handle (two characters or
    more, as `/api/people`), or by an email address or phone number typed
    whole. Only accounts - waitlisted or already in - are found; somebody
    blocked either way never is. Nothing comes back but what the page draws:
    the name, handle, face and whether they are friends already; an email
    or a number that matched is never echoed. An empty answer is what the
    page's "invite them" card is for.
    """
    _read_limit(request)
    user = _require_waitlist_searcher(request)
    term = " ".join(str(q or "").split()).strip()
    found: list[dict] = []
    exact = _waitlist_exact(term, user) if _exact_lookup_allowed(user, term) else ""
    # Somebody with no name and no handle has nothing to be recognised by,
    # and is not offered by an address alone. The name may be the account's
    # own, saved with "Skip for now" before any handle (10.8 packet).
    if exact == user:
        exact = ""
    person = SOCIAL.person(exact) if exact else {}
    named = person.get("name") or ((ACCOUNTS.account(exact) or {}).get("display_name")
                                   if exact else "")
    if named or person.get("handle"):
        found.append({"user_id": exact, "name": named or "",
                      "handle": person.get("handle") or "",
                      "avatar": person.get("avatar") or ""})
    # "@brady" is a handle typed with its @, not an address.
    elif "@" not in term.lstrip("@") and not re.fullmatch(r"[\d\s()+.\-]+", term):
        found = SOCIAL.find_people(term, exclude_user=user, limit=40)
        # Then the waitlisted who skipped to a name with no handle yet.
        seen = {p["user_id"] for p in found} | {user}
        found += [dict(p, handle="", avatar="") for p in WAITLIST.named_like(term, limit=40)
                  if p["user_id"] not in seen and not SOCIAL.person(p["user_id"]).get("handle")]
    found = [p for p in _without_apart(user, found)
             if not MODERATION.is_suspended(p["user_id"])
             and ACCOUNTS.account(p["user_id"])][:12]
    waiting = WAITLIST.waitlisted_among(p["user_id"] for p in found)
    following = {p["user_id"] for p in SOCIAL.following(user)}
    followers = {p["user_id"] for p in SOCIAL.followers(user)}
    return {"people": [{
        "user_id": p["user_id"], "name": p.get("name") or "",
        "handle": p.get("handle") or "", "avatar": p.get("avatar") or "",
        "initials": _initials(p.get("name") or "", p.get("handle") or ""),
        "waitlisted": p["user_id"] in waiting,
        "added": p["user_id"] in following,
        "friend": p["user_id"] in following and p["user_id"] in followers,
    } for p in found]}


class WaitlistAddRequest(BaseModel):
    user_id: str = Field(..., max_length=64)


@app.post("/api/waitlist/add")
async def waitlist_add(req: WaitlistAddRequest, request: Request) -> dict:
    """Add somebody the search found: a follow, as the app's own Add is.

    They become Your FAM - a friend - when they add you back, as anywhere
    else in FAM; somebody blocked either way, or suspended, is not there.
    """
    _rate_limit(request)
    user = _require_waitlist_searcher(request)
    _require_can_post(user)
    target = req.user_id
    if (not target or target == user or not ACCOUNTS.account(target)
            or MODERATION.is_apart(user, target)
            or MODERATION.is_suspended(target)):
        raise HTTPException(status_code=404, detail="We couldn't find that person.")
    try:
        changed = SOCIAL.follow(user, target)
    except social_mod.SocialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "changed": changed,
            "friend": SOCIAL.is_following(target, user)}


# --- admin -----------------------------------------------------------------

@app.get("/admin/waitlist", include_in_schema=False)
async def admin_waitlist_page(request: Request):
    """The waitlist's admin page. A shell like /admin: every number on it is
    fetched from the endpoints below, which are what check who is asking, and
    it signs in through the same `/api/admin/login` every load."""
    if not _admin_configured():
        raise HTTPException(status_code=404, detail="Not found")
    page = PROJECT_ROOT / "admin_ui" / "waitlist.html"
    response = HTMLResponse(page.read_text(encoding="utf-8"),
                            headers={"Cache-Control": "no-store",
                                     "X-Robots-Tag": "noindex"})
    old = request.cookies.get(ADMIN_COOKIE, "")
    if old:
        ACCOUNTS.end_session(old)
        response.delete_cookie(ADMIN_COOKIE, path="/")
    return response


@app.get("/admin/signup", include_in_schema=False)
async def admin_signup_page(request: Request):
    """The sign-up walkthrough (§722, `signup_walkthrough.py`): every step of
    joining and signing in, on the real pages, one click apart. A shell like
    /admin/waitlist: the steps come from `/api/admin/signup/steps` and the
    frames from `/admin/signup/frame/*`, which are what check who is asking."""
    if not _admin_configured():
        raise HTTPException(status_code=404, detail="Not found")
    page = PROJECT_ROOT / "admin_ui" / "signup.html"
    return HTMLResponse(page.read_text(encoding="utf-8"),
                        headers={"Cache-Control": "no-store",
                                 "X-Robots-Tag": "noindex"})


@app.get("/api/admin/signup/steps")
async def admin_signup_steps(request: Request) -> dict:
    """The walkthrough's steps, in the order a new member meets them."""
    _require_admin(request)
    return {"steps": signup_walkthrough.steps_payload(),
            "sample": signup_walkthrough.SAMPLE}


def _walkthrough_data() -> dict:
    """What a walkthrough frame answers the page's reads with: the shared
    vocabulary and today's samples, which are public and the same for
    everybody, and an empty account's activation screen. Nothing of any
    listener is in it."""
    picker, _ = topics_mod.popular_facets(EVENTS)
    blank = prefs_mod.Preferences("walkthrough")
    prefs = {
        "interests_available": [{"id": tag, "label": topics_mod.TAG_LABELS[tag],
                                 "short": topics_mod.TAG_SHORT[tag]} for tag in picker],
        "interests_all": [{"id": tag, "label": label}
                          for tag, label in topics_mod.TAG_LABELS.items()],
        "interests_yours": [],
        "catalogue": [i.as_dict() for i in topics_mod.INTEREST_CATALOGUE],
        "tag_parent": dict(topics_mod.TAG_PARENT),
        "tag_labels": dict(topics_mod.TAG_LABELS),
        "languages": [dict(lang) for lang in prefs_mod.LANGUAGES],
        "language_active": prefs_mod.LANGUAGE_ACTIVE,
        "topics_chosen": [],
        "account_required": ACCOUNT_REQUIRED,
        **blank.as_dict(),
    }
    try:
        welcome = [e for e in _welcome_episodes()
                   if not _episode_removed("", e.get("query") or "",
                                           e.get("minutes") or BROWSE_MINUTES)]
    except Exception:
        log.exception("walkthrough: the welcome samples could not be read")
        welcome = []
    return {"tree": topics_mod.follow_tree(),
            "welcome": {"episodes": welcome},
            "prefs": prefs,
            "activation": activation_mod.state({}, {}, None)}


@app.get("/admin/signup/frame/{page}", include_in_schema=False)
async def admin_signup_frame(page: str, request: Request,
                             step: str = Query("", max_length=40),
                             rm: bool = False,
                             theme: str = Query("", max_length=8)):
    """One real page - the waitlist's or the app's - with the walkthrough's
    script in front of it (`admin_ui/signup_frame.js`): every API call the
    page makes is answered in the browser with sample data, so nothing a step
    does is stored, sent or logged. Admin only (404 otherwise); never cached."""
    if not _admin_configured():
        raise HTTPException(status_code=404, detail="Not found")
    _require_admin(request)
    found = signup_walkthrough.step(step)
    if page not in signup_walkthrough.PAGES or found is None or found.page != page:
        raise HTTPException(status_code=404, detail="Not found")
    data = await asyncio.to_thread(_walkthrough_data)
    body = signup_walkthrough.frame_html(page, step, data=data,
                                         reduce_motion=rm, theme=theme)
    return HTMLResponse(body, headers={"Cache-Control": "no-store",
                                       "X-Robots-Tag": "noindex"})


@app.get("/api/admin/signup/preview")
async def admin_signup_preview(
    request: Request,
    interests: list[str] = Query([]),
    topics: list[str] = Query([]),
) -> dict:
    """The follow screen's Made for you preview, for a walkthrough frame:
    what `/api/follow/preview` answers, composed in code, nothing written,
    asked as a GET by an admin rather than as the listener the page would
    otherwise be."""
    _require_admin(request)
    try:
        chosen = (prefs_mod.clean_interests(interests[:20])
                  + prefs_mod.clean_topics(topics[:200]))
    except prefs_mod.PreferenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    tiles = [t.as_dict() for t in topics_mod.interest_topics(chosen)]
    return {"topics": tiles[:topics_mod.VIEW_MORE_PAGE]}


@app.get("/api/admin/waitlist")
async def admin_waitlist(request: Request) -> dict:
    """The whole line, with the summary numbers. Admin only (404 otherwise)."""
    _require_admin(request)
    ordered = WAITLIST.ordered()
    rows = []
    complete = 0
    for row in ordered:
        profile = _profile_state(row["user_id"])
        complete += profile["complete"]
        rows.append({"user_id": row["user_id"], "place": row["place"],
                     "name": profile["name"] or row["display_name"],
                     "handle": profile["handle"], "email": row["email"],
                     "invites": row["invites"],
                     "free_month": row.get("free_month", False),
                     "profile_complete": profile["complete"],
                     "joined": row["joined"]})
    counts = WAITLIST.counts()
    top = sorted((r for r in rows if r["invites"]), key=lambda r: -r["invites"])[:5]
    return {
        "summary": {**counts,
                    "profile_complete_pct": (round(100 * complete / len(rows))
                                             if rows else 0),
                    "top_inviters": [{"name": r["name"], "handle": r["handle"],
                                      "email": r["email"], "invites": r["invites"]}
                                     for r in top]},
        "cutoff": WAITLIST.cutoff(),
        # The free month (§577): who has earned it, and the launch day it
        # starts on for all of them (None until an admin sets it).
        "free_month": {"needed": waitlist_mod.FREE_MONTH_INVITES,
                       "earned": sum(1 for r in rows if r["free_month"]),
                       "starts": WAITLIST.free_month_starts() or None},
        "gate": settings.waitlist,
        "viral_loops": {"configured": VIRAL_LOOPS.configured,
                        **WAITLIST.outbox_summary()},
        # "You're off the waitlist" (§587): whether each channel can send,
        # and the notices still waiting.
        "notices": {"mail": mail_mod.status(), "sms": sms_mod.status(),
                    **WAITLIST.outbox_summary(waitlist_mod.NOTIFY_ACTIONS)},
        "rows": rows,
    }


class AdminGrantRequest(BaseModel):
    user_ids: list[str] = Field(default_factory=list, max_length=5000)
    top: int = Field(0, ge=0, le=100000)


@app.post("/api/admin/waitlist/grant")
async def admin_waitlist_grant(req: AdminGrantRequest, request: Request) -> dict:
    """Let one person, several, or the top N in. Each is flagged in Viral
    Loops through the outbox, which takes them off its leaderboard."""
    _require_admin(request)
    try:
        if req.top:
            granted = WAITLIST.grant_top(req.top)
        elif req.user_ids:
            granted = WAITLIST.grant(req.user_ids)
        else:
            raise waitlist_mod.WaitlistError("Name somebody to let in, or a number.")
    except waitlist_mod.WaitlistError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _kick_viral_loops()
    _kick_notices()
    return {"granted": len(granted), "user_ids": granted}


class AdminPlanRequest(BaseModel):
    who: str = Field(..., min_length=1, max_length=200)
    plan: str = Field(..., min_length=1, max_length=40)


@app.post("/api/admin/plan")
async def admin_set_plan(req: AdminPlanRequest, request: Request) -> dict:
    """Move one account between plans (§207).

    There is no checkout, so this is the only way an account leaves `free`:
    a tester, a friend of the product, anybody the owner wants past the daily
    ceiling while quotas are enforced. `who` is the listener id, email or
    phone number on the account. Takes effect on their next request - the
    plan is read with the session.
    """
    _require_admin(request)
    user_id = ACCOUNTS.user_id_for(req.who)
    if not user_id:
        raise HTTPException(status_code=404, detail=f"No account matches {req.who!r}.")
    try:
        plan = ACCOUNTS.set_plan(user_id, req.plan.strip().lower())
    except accounts_mod.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log.info("admin set plan %s for %s", plan, user_id)
    return {"user_id": user_id, "plan": plan}


class AdminCutoffRequest(BaseModel):
    cutoff: int = Field(..., ge=0, le=10_000_000)


@app.post("/api/admin/waitlist/cutoff")
async def admin_waitlist_cutoff(req: AdminCutoffRequest, request: Request) -> dict:
    _require_admin(request)
    return {"cutoff": WAITLIST.set_cutoff(req.cutoff)}


class AdminFreeMonthRequest(BaseModel):
    #: Seconds since the epoch the whole app goes live, or 0 for "not yet".
    starts: float = Field(..., ge=0, le=10_000_000_000)


@app.post("/api/admin/waitlist/free-month")
async def admin_waitlist_free_month(req: AdminFreeMonthRequest,
                                    request: Request) -> dict:
    """The day the whole app goes live, which is the day every earned free
    month starts (§577). Until it is set the month is earned and waiting."""
    _require_admin(request)
    try:
        starts = WAITLIST.set_free_month_starts(req.starts)
    except waitlist_mod.WaitlistError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log.info("admin set the free month to start at %s", starts)
    return {"starts": starts or None,
            "ends": (starts + waitlist_mod.FREE_MONTH_SECONDS) if starts else None}


# --- FAM Ambassadors (§648) ---------------------------------------------
#
# The owner's 11.17 notes: an admin presses "Add new ambassador", a code is
# made, the admin hands it over; the ambassador enters it in Settings (or
# on the profile step after being let in) and wears a "FAM Ambassador" tag
# on their profile, with an unlimited plan that costs them nothing.

@app.get("/admin/ambassadors", include_in_schema=False)
async def admin_ambassadors_page(request: Request):
    """A shell like /admin/waitlist: its rows come from the endpoints below,
    which are what check who is asking."""
    if not _admin_configured():
        raise HTTPException(status_code=404, detail="Not found")
    page = PROJECT_ROOT / "admin_ui" / "ambassadors.html"
    return HTMLResponse(page.read_text(encoding="utf-8"),
                        headers={"Cache-Control": "no-store",
                                 "X-Robots-Tag": "noindex"})


def _ambassador_rows() -> list[dict]:
    rows = []
    for row in ACCOUNTS.ambassadors():
        profile = _profile_state(row["user_id"]) if row["user_id"] else {}
        rows.append({**row,
                     "account_name": (profile.get("name") or row["display_name"]),
                     "handle": profile.get("handle", "")})
    return rows


@app.get("/api/admin/ambassadors")
async def admin_ambassadors(request: Request) -> dict:
    """Every ambassador code, who holds it and since when. Admin only."""
    _require_admin(request)
    rows = await asyncio.to_thread(_ambassador_rows)
    return {"rows": rows,
            "summary": {"codes": len(rows),
                        "active": sum(1 for r in rows if r["user_id"] and not r["revoked"]),
                        "waiting": sum(1 for r in rows
                                       if not r["user_id"] and not r["revoked"])}}


class AdminAmbassadorRequest(BaseModel):
    #: Who the code is for, as the admin knows them; only the admin sees it.
    name: str = Field("", max_length=accounts_mod.AMBASSADOR_NAME_MAX)


@app.post("/api/admin/ambassadors")
async def admin_new_ambassador(req: AdminAmbassadorRequest, request: Request) -> dict:
    """"Add new ambassador": a fresh code for the admin to hand over."""
    _require_admin(request)
    try:
        made = await asyncio.to_thread(ACCOUNTS.new_ambassador, req.name)
    except accounts_mod.AuthError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    log.info("admin made ambassador code for %r", req.name)
    return made


class AmbassadorCodeRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=40)


@app.post("/api/admin/ambassadors/revoke")
async def admin_revoke_ambassador(req: AmbassadorCodeRequest, request: Request) -> dict:
    """Take a code back: its account loses the tag and the unlimited plan."""
    _require_admin(request)
    held_by = await asyncio.to_thread(ACCOUNTS.revoke_ambassador, req.code)
    if held_by is None:
        raise HTTPException(status_code=404, detail="No such code.")
    return {"revoked": True, "user_id": held_by}


@app.post("/api/ambassador")
async def enter_ambassador_code(req: AmbassadorCodeRequest, request: Request) -> dict:
    """The listener enters the code an admin gave them (Settings, or the
    profile step after being let in). An account's only."""
    user_id = _require_account(request)
    try:
        code = await asyncio.to_thread(ACCOUNTS.redeem_ambassador, user_id, req.code)
    except accounts_mod.AmbassadorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    let_in = await asyncio.to_thread(_admit_ambassador, user_id)
    return {"ambassador": True, "code": code, "let_in": let_in,
            "status": WAITLIST.status_of(user_id),
            # Where the page goes next: the app, now they are in.
            "redirect": "/"}


def _admit_ambassador(user_id: str) -> bool:
    """A code lets its account off the waitlist (§648, the owner 11.18: "Yes,
    let them off of the waitlist"). Viral Loops is told only if it was told
    about them; no "you're off the waitlist" notice - they let themselves
    in, as an admin does at sign-up. True when they were waiting."""
    granted = WAITLIST.grant([user_id], flag=WAITLIST.has_action(user_id, "register"),
                             notify=False)
    if granted:
        log.info("waitlist: %r let in by an ambassador code", user_id)
    return bool(granted)


# Also resolved from the project root, and for the same reason as the
# databases: a relative directory follows the working directory. This one
# at least fails loudly - starting the server from anywhere else raised
# "Directory 'static' does not exist" - but it made the app impossible to
# launch from outside its own folder, which is how the quiet database
# version of this bug stayed hidden behind it.
app.mount("/", StaticFiles(directory=str(PROJECT_ROOT / "static"), html=True),
          name="static")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host=settings.host, port=settings.port, reload=False)
