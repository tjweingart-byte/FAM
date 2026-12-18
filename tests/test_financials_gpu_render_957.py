"""The finance sheet prices what production runs (§957).

What is pinned: the GPU's hourly rate is the 16 GB card's, and 24 hours of it
is RunPod's measured daily bill (§784); an endpoint with an always-on worker
is a fixed monthly row, not a per-episode allocation, and its ledger share is
not added on top; each Render service is priced at the plan its Blueprint
declares - read from the Blueprints, so a plan change there moves the sheet or
fails here.
"""
from __future__ import annotations

import dataclasses
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import financials  # noqa: E402
import metering  # noqa: E402

# Render's list prices a month for the plans a Blueprint names
# (render.com/pricing, checked 2026-12-13). A plan not here fails the test,
# so a new one is priced on purpose.
RENDER_PLAN_USD = {"starter": 7, "standard": 25}


@pytest.fixture
def stores(tmp_path, monkeypatch):
    for var, name in (("METERING_DB", "metering.db"),
                      ("THUMBNAILS_DB", "thumbnails.db"),
                      ("PROVIDER_USAGE_DB", "provider_usage.db")):
        monkeypatch.setenv(var, str(tmp_path / name))
    return tmp_path


def _set(monkeypatch, **changes):
    import config
    monkeypatch.setattr(config, "settings",
                        dataclasses.replace(config.settings, **changes))


def _plans(blueprint: str) -> dict:
    """{service name: plan} from a Render Blueprint, without a YAML parser."""
    text = open(os.path.join(ROOT, blueprint)).read()
    out = {}
    for block in re.split(r"\n  - type: ", text)[1:]:
        name = re.search(r"^\s+name: (\S+)", block, flags=re.M)
        plan = re.search(r"^    plan: (\S+)", block, flags=re.M)
        if name and plan:
            out[name.group(1)] = plan.group(1)
    return out


def test_the_gpu_rate_is_the_16_gb_card_and_matches_the_bill():
    if "GPU_USD_PER_HOUR" in os.environ:
        pytest.skip("GPU_USD_PER_HOUR is set in this environment")
    assert metering.GPU_USD_PER_HOUR == 0.58
    # §784: RunPod billed $13.75-14.00 a day for one always-on worker.
    assert 13.75 <= metering.fixed_costs(1)["gpu_usd"] <= 14.00


def test_the_speed_is_the_estimate_until_it_is_measured():
    if "SYNTHESIS_REALTIME_FACTOR" in os.environ:
        pytest.skip("SYNTHESIS_REALTIME_FACTOR is set in this environment")
    # §651: roughly 2.5-3x realtime on the 16 GB card; 4.6 was the 4090's.
    assert 2.5 <= metering.SYNTHESIS_REALTIME_FACTOR <= 3.0
    # A minute of audio is ~22 card-seconds, ~0.35 cents.
    assert metering.gpu_cost(60) == pytest.approx(60 / 2.75 / 3600 * 0.58)


def test_an_always_on_worker_is_a_monthly_row_and_never_counted_twice(stores, monkeypatch):
    from openpyxl import load_workbook
    import io
    _set(monkeypatch, remote_voice_transport="runpod",
         remote_voice_active_workers=1, remote_voice_flex_workers=1)
    gpu = [r for r in financials.catalogue() if r["category"] == financials.VOICE][0]
    assert gpu["unit"] == "/month" and not gpu["ledger"]
    assert gpu["price"] == pytest.approx(1 * metering.GPU_USD_PER_HOUR * 730, abs=0.01)
    book = load_workbook(io.BytesIO(financials.build(1797200000)))
    plan = book["Projections"]
    labels = {plan.cell(row=r, column=1).value: r for r in range(1, plan.max_row + 1)}
    episode = plan.cell(row=labels["Cost of one new episode"], column=2).value
    assert "'Daily Spend'!$E:$E" not in episode
    # Before traffic, the fallback is the words alone: the voice is the row.
    fallback = plan.cell(row=labels["Cost of one new episode before there is traffic"],
                         column=2).value
    assert fallback == financials.NEW_EPISODE_TEXT_USD < financials.NEW_EPISODE_USD

    _set(monkeypatch, remote_voice_active_workers=0)
    gpu = [r for r in financials.catalogue() if r["category"] == financials.VOICE][0]
    assert gpu["unit"] == "usage" and gpu["ledger"] == "gpu"


@pytest.mark.parametrize("blueprint,service,item", [
    ("render.yaml", "fam", "Production web service (fam)"),
    ("render.yaml", "fam-staging", "Staging web service (fam-staging)"),
    ("render-worker.yaml", "fam-worker", "Background worker (fam-worker)"),
])
def test_each_render_service_is_priced_at_its_blueprint_plan(stores, blueprint, service, item):
    plan = _plans(blueprint)[service]
    assert plan in RENDER_PLAN_USD, f"{service} is on {plan}: price it here"
    row = next(r for r in financials.catalogue() if r["item"] == item)
    assert row["price"] == RENDER_PLAN_USD[plan]
    assert plan in row["plan"].lower()


def test_production_has_no_disk_row_and_every_store_it_uses_has_one(stores):
    items = {(r["vendor"], r["item"]) for r in financials.catalogue()}
    assert not any("Production disk" in i for _, i in items)  # Postgres since §339
    vendors = {v for v, _ in items}
    for needed in ("Cloudflare", "MongoDB Atlas", "TheSportsDB"):
        assert needed in vendors, needed


def test_a_new_episode_adds_up_from_its_parts():
    # docs/FINANCIAL.md 0.2: brief + search + writer, then 90 s voiced.
    assert financials.NEW_EPISODE_TEXT_USD == pytest.approx(0.003 + 0.0015 + 0.002)
    voice = 90 / 2.75 / 3600 * 0.58
    assert financials.NEW_EPISODE_USD == round(financials.NEW_EPISODE_TEXT_USD + voice, 3)
