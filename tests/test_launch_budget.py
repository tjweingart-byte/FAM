"""§800: one person opening the app has a processor budget.

On 12.7 a launch cost production's only processor half a minute - every
college team became followable and three per-page scans grew sevenfold -
and nothing measured it before it shipped. `tools/launch_cost.py` opens the
app as a realistic listener and times every launch read; this fails when a
launch costs more than its budget, cold or warm.
"""
from __future__ import annotations

import os
import random
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as appmod  # noqa: E402
import balldontlie_scores as bs  # noqa: E402
import categories as C  # noqa: E402
import topics as T  # noqa: E402
from tools import launch_cost  # noqa: E402


@pytest.fixture()
def listener(tmp_path, monkeypatch):
    store = C.CategoryStore(str(tmp_path / "categories.db"))
    monkeypatch.setattr(T, "_CATEGORIES", store)
    C.apply_seed(store)
    T.reset_topic_tags()
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(bs, "TEAMS", {})
    rng = random.Random(7)
    launch_cost.hold_catalogues(rng)
    client = TestClient(appmod.app, raise_server_exceptions=False)
    launch_cost.seed(client, appmod, rng)
    yield client
    T.reset_topic_tags()


def test_a_launch_stays_inside_its_processor_budget(listener):
    cold = launch_cost.measure(listener)
    warm = launch_cost.measure(listener)
    table = "\n".join(f"{k:24} cold {cold[k]:8.1f}  warm {warm[k]:8.1f}"
                      for k in cold if k != "failed")
    print("\n" + table)
    assert cold["total"] < launch_cost.COLD_BUDGET_MS, table
    assert warm["total"] < launch_cost.WARM_BUDGET_MS, table
