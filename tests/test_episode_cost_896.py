"""§896: the cost audit's three changes (the owner, 2026-12-14).

1. C3P0 ahead of the tap runs at medium, not high (`EI_AHEAD_EFFORT`).
2. The category screen runs on its own model, Haiku; the placer and the
   auditor's `CATEGORIES_MODEL` is Haiku too, no longer following `MODEL`.
3. The category screen is a background sweep, so its spend is counted as a
   nightly job and taken out of Claude per episode.
"""
from __future__ import annotations

import asyncio
import os
import time
import types

import pytest

import config
import cost_watch as CW
import metering
from test_ahead_batched_654 import _spend_on, ledgers  # noqa: F401 - fixture

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _settings(**env):
    old = {k: os.environ.get(k) for k in env}
    try:
        for k, v in env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return config.Settings()
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_c3p0_ahead_of_the_tap_is_medium_by_default_and_high_restores():
    assert _settings(EI_AHEAD_EFFORT=None).ei_ahead_effort == "medium"
    assert _settings(EI_AHEAD_EFFORT="high").ei_ahead_effort == "high"


def test_the_screen_has_its_own_model_on_haiku():
    s = _settings(CATEGORY_SCREEN_MODEL=None, CATEGORIES_MODEL=None, MODEL="claude-sonnet-5")
    assert s.category_screen_model == config.SMALL_MODEL == "claude-haiku-5-5"
    assert s.categories_model == config.SMALL_MODEL         # placer and auditor too
    assert _settings(CATEGORY_SCREEN_MODEL="claude-sonnet-5").category_screen_model \
        == "claude-sonnet-5"
    assert config.SMALL_MODEL in metering.PRICES


def test_the_screen_calls_its_model_and_is_counted_as_nightly(monkeypatch):
    import anthropic_client
    import category_screen
    import credentials

    seen: dict = {}

    class Messages:
        async def create(self, **kw):
            seen["model"] = kw["model"]
            return types.SimpleNamespace(
                stop_reason="end_turn", usage=None,
                content=[types.SimpleNamespace(type="text", text='{"answers": []}')])

    monkeypatch.setattr(credentials, "active", lambda name: "key")
    monkeypatch.setattr(anthropic_client, "build_async_client",
                        lambda key: types.SimpleNamespace(messages=Messages()))
    monkeypatch.setattr(metering, "count_call",
                        lambda source, model, usage, **kw: seen.update(source=source,
                                                                       metered=model))
    asyncio.run(category_screen.claude_screen("prompt"))
    assert seen["model"] == seen["metered"] == config.settings.category_screen_model
    assert seen["source"] == "category screen" + metering.NIGHTLY_SOURCE_SUFFIX


def test_the_screens_spend_is_taken_out_of_claude_per_episode(ledgers):  # noqa: F811
    _ledger, rows = ledgers
    now = time.time()
    rows += [{"at": now, "origin": "search"}] * 10
    _spend_on(now, "episodes", 0.10)
    _spend_on(now, "category screen" + metering.NIGHTLY_SOURCE_SUFFIX, 0.30,
              model="claude-haiku-5-5")
    today = CW.by_day(now)["days"][-1]
    assert today["nightly_usd"] == pytest.approx(0.30)
    assert today["cents_per_episode"] == pytest.approx(1.0)


def test_the_admin_tile_says_what_nightly_holds():
    page = open(os.path.join(ROOT, "admin_ui", "tracker.html")).read()
    assert "<span>Nightly jobs</span>" in page and "the category screen" in page
    assert 'row("less nightly jobs"' in page


def test_env_example_agrees():
    env = open(os.path.join(ROOT, ".env.example")).read()
    assert "\nEI_AHEAD_EFFORT=medium\n" in env
    assert "\nCATEGORY_SCREEN_MODEL=claude-haiku-5-5\n" in env
    assert "\nCATEGORIES_MODEL=claude-haiku-5-5\n" in env
