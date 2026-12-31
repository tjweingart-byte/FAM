"""§1037: what an episode costs, kept from drifting up.

Three guards - a rise is named before the plan's alert, prefetch's hit rate
counts listeners alone, every Claude call has a row in the cost plan - and one
saving that changes no request: Trending and Start here ask the brief's first
call alone, because it is the one that says a story will not be written.
"""
from __future__ import annotations

import ast
import asyncio
import dataclasses
import os
import re
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cache as cache_mod  # noqa: E402
import config  # noqa: E402
import cost_watch as CW  # noqa: E402
import episode_intelligence as ei  # noqa: E402
import incidents as INC  # noqa: E402
import metering  # noqa: E402
import prefetch  # noqa: E402
import script_generator as sg  # noqa: E402
from tests.test_ei_split_268 import UNDERSTOOD, _reply, model  # noqa: E402,F401

ROOT = Path(__file__).resolve().parent.parent
DAY = 86400.0

EXPLAINS = {**UNDERSTOOD, "intent": "explainer", "structure": "general",
            "live_domain": "", "live_entity": "", "outcome_dependent": False,
            "recency_days": 0}


# ------------------------------------------------------------------ stopping early
def test_a_result_stops_after_the_call_that_says_so(model):
    brief = asyncio.run(ei.understand("did the eagles win", 2, ahead=True,
                                      stop_on_result=True))
    assert [part for part, _ in model["calls"]] == ["understand"]
    assert brief.stopped and brief.outcome_dependent and not brief.degraded


def test_a_story_that_will_be_written_sends_exactly_the_same_requests(model):
    """The writer's material is what it was: every request byte for byte."""
    model["understand"] = _reply(EXPLAINS)

    def asked(**kw):
        model["calls"].clear()
        brief = asyncio.run(ei.understand("why do heat pumps work", 2, ahead=True,
                                          now="Thursday 31 December 2026", **kw))
        return brief, {part: kwargs for part, kwargs in model["calls"]}, len(model["calls"])

    whole, before, n_before = asked()
    checked, after, n_after = asked(stop_on_result=True)
    assert n_before == n_after == 4
    assert before == after
    assert dataclasses.asdict(whole) == dataclasses.asdict(checked)


def test_a_listener_s_brief_never_stops(model):
    brief = asyncio.run(ei.understand("did the eagles win", 2, stop_on_result=True))
    assert not brief.stopped and len(model["calls"]) == 4


def test_a_first_call_that_fails_is_the_failure_it_always_was(model):
    model["understand"] = RuntimeError("overloaded")
    brief = asyncio.run(ei.understand("did the eagles win", 2, ahead=True,
                                      stop_on_result=True))
    assert brief.degraded and not brief.stopped


@pytest.mark.parametrize("intent,domain,said", [
    (i, d, s) for i in ("recap", "update", "preview", "explainer")
    for d in ("", "sports", "markets", "weather") for s in (True, False)])
def test_the_early_stop_and_the_gate_never_disagree(intent, domain, said):
    brief = ei.gate(ei.Brief(query="q", subject="q", search_query="q", intent=intent,
                             live_domain=domain, outcome_dependent=said), "q")
    assert brief.outcome_dependent == ei.result_is_the_answer(intent, domain, said)


def test_trending_asks_first_and_a_switch_puts_it_back(monkeypatch):
    import trending_bank

    seen = []

    class Generator:
        client = None

        async def understand(self, plan, notes):
            seen.append(notes.stop_on_result)
            return dataclasses.replace(plan, brief=ei.Brief(
                query=plan.query, outcome_dependent=True, stopped=True))

    story = type("Story", (), {"query": "who won", "id": "st-1", "category": ""})()
    for on in (True, False):
        monkeypatch.setattr(trending_bank, "settings", dataclasses.replace(
            config.settings, edition_result_first=on))
        got = asyncio.run(trending_bank._start(
            story, Generator(), cache_mod.MemoryScriptCache(), 2))
        assert got["status"] == "volatile"
    assert seen == [True, False]


# ------------------------------------------------------------------ prefetch
@pytest.fixture
def warmer(monkeypatch, model):
    """The real `ScriptGenerator.understand`, over a stubbed Claude."""
    def make(**changes):
        settings = dataclasses.replace(config.settings, prefetch=True,
                                       prefetch_level="script", **changes)
        monkeypatch.setattr(prefetch, "settings", settings)
        generator = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
        generator.client = None
        made = prefetch.Prefetcher(generator=generator,
                                   cache=cache_mod.MemoryScriptCache())
        monkeypatch.setattr(made, "quiet_enough", lambda: True)
        monkeypatch.setattr(prefetch, "_PREFETCHER", made)
        return made
    return make


def _result(source="stories"):
    return prefetch.Candidate(query="did the eagles win", minutes=2,
                              source=source, reason="r")


def _cycles(warmer_, n):
    async def go():
        return [await warmer_.warm(_result()) for _ in range(n)]
    return asyncio.run(go())


def test_prefetch_finding_its_own_brief_is_not_a_listener(warmer, model):
    """Production read 9 of 21 taken when no listener had taken one."""
    made = warmer()
    assert _cycles(made, 3) == ["volatile", "cached", "cached"]
    said = made.report()
    assert said["briefs_warmed"] == 1 and said["briefs_taken"] == 0
    assert said["budget"]["briefs_used"] == 1
    assert len(model["calls"]) == 4


def test_an_edition_taking_a_warmed_brief_is_not_a_listener_and_a_tap_is(warmer):
    made = warmer()
    _cycles(made, 1)
    plan = sg.plan_episode("did the eagles win", 2)
    edition = sg.ScriptNotes()
    edition.ahead = True
    assert asyncio.run(made.generator.understand(plan, edition)).brief is not None
    assert made.report()["briefs_taken"] == 0
    asyncio.run(made.generator.understand(plan, sg.ScriptNotes()))
    assert made.report()["briefs_taken"] == 1


def test_switched_off_a_result_costs_one_call_an_hour_and_keeps_nothing(warmer, model):
    made = warmer(prefetch_result_briefs=False)
    assert _cycles(made, 3) == ["volatile", "cached", "cached"]
    assert [part for part, _ in model["calls"]] == ["understand"]
    assert made.briefs.get("did the eagles win", 2) is None, "half a brief is never a tap's"
    assert made.report()["briefs_warmed"] == 0
    # An hour later the question is asked again: the game may be over.
    for key in made._results:
        made._results[key] = time.time() - 1
    assert _cycles(made, 1) == ["volatile"]
    assert len(model["calls"]) == 2


def test_a_blank_setting_is_the_default(monkeypatch):
    for name in ("EDITION_RESULT_FIRST", "PREFETCH_RESULT_BRIEFS", "EDITION_BATCH_BRIEFS"):
        monkeypatch.setenv(name, " ")
    s = config.Settings()
    assert s.edition_result_first and s.prefetch_result_briefs and s.edition_batch_briefs


def test_the_defaults():
    fresh = config.Settings()
    assert fresh.edition_result_first is True
    assert fresh.prefetch_result_briefs is True, "the wait is the owner's to trade"
    assert fresh.it_cost_rise == 1.2


# ------------------------------------------------------------------ the rise
NOON = 1_790_000_000.0


@pytest.fixture
def weeks(monkeypatch):
    """Two whole weeks of days, and today, as `by_day` gives them."""
    def make(before, this, today=None):
        def day(back, usd, episodes, sources):
            return {"day": CW._day(NOON - back * DAY), "episodes": episodes,
                    "origins": {}, "sources": sources, "claude_usd": usd,
                    "nightly_usd": 0.0, "cents_per_episode": None}
        days = ([day(back, *before) for back in range(14, 7, -1)]
                + [day(back, *this) for back in range(7, 0, -1)]
                + [day(0, *(today or (0.0, 0, {})))])
        monkeypatch.setattr(CW, "by_day", lambda now, days_=None, rows=None: {
            "days": days, "sources": [], "note": ""})
        return CW.trend(NOON)
    return make


def test_a_rise_names_what_grew(weeks):
    t = weeks((1.0, 50, {"prefetch": 0.4, "episodes": 0.6}),
              (1.4, 50, {"prefetch": 0.8, "episodes": 0.6}))
    assert t["rising"] and t["ratio"] == pytest.approx(1.4)
    assert t["grew"] == [{"source": "prefetch", "usd_a_day": 0.4}]


def test_fewer_episodes_is_volume_and_not_a_rise(weeks):
    t = weeks((1.0, 60, {"prefetch": 1.0}), (1.0, 30, {"prefetch": 1.0}))
    assert t["ratio"] == pytest.approx(2.0) and not t["rising"]


def test_fewer_episodes_and_a_little_noise_is_not_a_rise(weeks):
    """Found by an outside review: a tenth of a cent more opened it."""
    t = weeks((1.0, 60, {"prefetch": 1.0}), (1.03, 30, {"prefetch": 1.03}))
    assert t["ratio"] > 2 and not t["rising"]


def test_a_week_whose_spend_was_not_kept_is_no_comparison(monkeypatch):
    def by_day(now, days=None, rows=None):
        return {"days": [{"day": CW._day(NOON - back * DAY), "episodes": 50, "sources": {},
                          "claude_usd": 0.0 if back > 11 else 1.0, "nightly_usd": 0.0}
                         for back in range(14, -1, -1)]}
    monkeypatch.setattr(CW, "by_day", by_day)
    assert CW.trend(NOON)["ready"] is False


def test_the_comparison_reads_the_stores_the_page_reads(monkeypatch, tmp_path):
    """Through the real `by_day` and `report`, nightly work left out."""
    import episode_quality
    import provider_usage

    provider_usage.reset(provider_usage.UsageStore(str(tmp_path / "u.db")))
    CW.LEDGER[0] = metering.MeterStore(str(tmp_path / "m.db"))
    now = NOON - NOON % DAY + DAY / 2
    rows = [{"key": f"k{back}-{n}", "at": now - back * DAY, "origin": "dailyfam"}
            for back in range(1, 15) for n in range(10)]
    spend = [{"day": CW._day(now - back * DAY), "model": "claude-haiku-5-5",
              "source": source, "usd": usd * (2 if back <= 7 else 1)}
             for back in range(1, 15)
             for source, usd in (("prefetch", 0.5), ("agent:x:nightly", 5.0))]
    monkeypatch.setattr(CW, "_episode_rows", lambda since: rows)
    monkeypatch.setattr(provider_usage, "exists", lambda: True)
    monkeypatch.setattr(provider_usage.UsageStore, "spend_since", lambda self, day: spend)
    monkeypatch.setattr(episode_quality, "exists", lambda: True)
    try:
        t = CW.report(now)["trend"]
    finally:
        CW.LEDGER[0] = None
        provider_usage.reset(None)
    assert t["rising"] and t["ratio"] == pytest.approx(2.0)
    assert t["grew"] == [{"source": "prefetch", "usd_a_day": 0.5}]


def test_more_episodes_at_the_same_price_is_not_a_rise(weeks):
    assert not weeks((1.0, 50, {"episodes": 1.0}), (3.0, 150, {"episodes": 3.0}))["rising"]


def test_today_is_left_out_and_too_few_episodes_is_no_figure(weeks):
    assert not weeks((1.0, 50, {}), (1.0, 50, {}), today=(90.0, 1, {}))["rising"]
    assert weeks((1.0, 2, {}), (9.0, 2, {}))["ready"] is False


def test_a_rise_is_a_warning_below_the_plan_s_alert(weeks, monkeypatch):
    t = weeks((1.0, 50, {"prefetch": 1.0}), (1.4, 50, {"prefetch": 1.4}))
    figure = {"cents_per_episode": 2.8, "plan_cents": 2.3, "ratio": 1.2,
              "well_above": False, "usd": 9.8}
    r = {"since": NOON, "days": 7, "span_days": 7.5, "episodes": 350,
         "well_below_at": 0.25, "trend": t, "claude": figure,
         "agents": {**figure, "well_below": False}}
    monkeypatch.setattr(CW, "report", lambda now=None: r)
    [found] = CW.findings(NOON)
    assert found["cause"] == "cost:rising" and found["severity"] == INC.WARN
    assert "prefetch +$0.40 a day" in found["plan"]["problem"]
    # Past the plan's own alert there is one incident, and it says what grew.
    r["claude"] = {**figure, "well_above": True, "ratio": 1.6}
    [found] = CW.findings(NOON)
    assert found["cause"] == "cost:claude"
    assert "prefetch +$0.40 a day" in found["plan"]["problem"]


# ------------------------------------------------------------------ the call list
#: Every place FAM asks Claude for something, and the row of the cost plan's
#: Appendix A that prices it. **A new call fails the test below until it is
#: listed here and there**: four planners on one episode arrived one at a
#: time, and none was ever in the table together (§1036).
CALLS = {
    ("episode_intelligence.py", "make"): "The brief",
    ("length_planner.py", "ask"): "The length planner",
    ("script_generator.py", "_written"): "The writer",
    ("script_generator.py", "_stream_tandem"): "The writer",
    ("script_generator.py", "_structured_revision"): "The rewrite",
    ("script_generator.py", "_length_repair"): "The rewrite",
    ("script_generator.py", "_repair"): "Repairs",
    ("script_generator.py", "_continue_if_short"): "Repairs",
    ("writer_warm.py", "_warm"): "Repairs",
    ("claude_batch.py", "run"): "The writer",
    ("claude_batch.py", "send"): "The writer",
    ("evidence_digest.py", "digest"): "The evidence digest",
    ("go_deeper.py", "ask"): "The Go Deeper fill",
    ("stories.py", "compose"): "The story composer",
    ("topic_title.py", "_ask_model"): "Topic titles",
    ("thumbnails.py", "claude_writer"): "Pictures",
    ("thumbnails.py", "claude_checker"): "Pictures",
    ("image_check.py", "check"): "Pictures",
    ("categories.py", "place"): "The category jobs",
    ("category_gate.py", "claude_auditor"): "The category jobs",
    ("category_screen.py", "claude_screen"): "The category jobs",
    ("cache.py", "canonical_key"): "The canonical key",
    ("episode_quality.py", "grade_script"): "The quality grader",
    ("watch.py", "enrich"): "The watcher",
    ("watch.py", "judge"): "The watcher",
    ("admin_tracker.py", "_model_sql"): "Admin and outreach",
    ("agents/adapters/anthropic_adapter.py", "send"): "The agents' one door",
    ("compare_models.py", "run_one"): "By hand",
    ("diagnose_api.py", "main"): "By hand",
}
#: The agents ask through `agents/models.py`; what each asks for.
AGENT_CALLS = {
    ("agents/contextualizer.py", "search_half"): "C3P0",
    ("agents/supervisor_facts.py", "read"): "Mclovin's checks",
    ("agents/supervisor.py", "judge_unsettled"): "Mclovin's checks",
    ("agents/grounding.py", "second_look"): "Mclovin's checks",
    ("agents/training.py", "_judge_request"): "Nightly agents",
    ("agents/dedupe.py", "_ask"): "Nightly agents",
    ("agents/housekeeper.py", "_choose"): "Nightly agents",
    ("agents/supervisor_training.py", "review"): "Nightly agents",
    ("agents/categorizer.py", "ask_tie"): "Nando",
    ("agents/editor.py", "outline"): "Shakespeare",
    ("pronounce_flags.py", "request"): "Nightly agents",
    ("ad_judge.py", "request"): "Admin and outreach",
    ("communities.py", "request"): "Admin and outreach",
}


def _calls() -> tuple:
    direct, agents = {}, {}
    files = sorted(ROOT.glob("*.py")) + sorted((ROOT / "agents").rglob("*.py"))

    def visit(node, function, name):
        for child in ast.iter_child_nodes(node):
            inner = (child.name if isinstance(child, (ast.FunctionDef,
                                                      ast.AsyncFunctionDef)) else function)
            if isinstance(child, ast.Call):
                f = child.func
                owner = getattr(f, "value", None)
                if (isinstance(f, ast.Attribute) and isinstance(owner, ast.Attribute)
                        and (f.attr, owner.attr) in (("create", "messages"),
                                                     ("stream", "messages"),
                                                     ("create", "batches"))):
                    direct[(name, function)] = direct.get((name, function), 0) + 1
                if getattr(f, "attr", getattr(f, "id", "")) == "AgentRequest":
                    agents[(name, function)] = agents.get((name, function), 0) + 1
            visit(child, inner, name)

    for path in files:
        name = str(path.relative_to(ROOT))
        visit(ast.parse(path.read_text(encoding="utf-8")), None, name)
    return direct, agents


def test_every_claude_call_has_a_row_in_the_cost_plan():
    direct, agents = _calls()
    assert set(direct) == set(CALLS), (
        "a Claude call was added, moved or removed. Give it a row in Appendix A of "
        "docs/EPISODE_COST_PLAN.md - what it costs an episode, or a day - and list "
        f"it here: {sorted(map(str, set(direct) ^ set(CALLS)))}")
    assert set(agents) == set(AGENT_CALLS), sorted(map(str, set(agents) ^ set(AGENT_CALLS)))
    # A second request inside a listed function is a new call too.
    assert {k: n for k, n in direct.items() if n > 1} == {
        ("script_generator.py", "_stream_tandem"): 2}


def test_every_row_named_is_in_the_plan_s_table():
    plan = (ROOT / "docs" / "EPISODE_COST_PLAN.md").read_text(encoding="utf-8")
    appendix = plan.split("## 10. Appendix A", 1)[1].split("\n## ", 1)[0]
    rows = {re.sub(r"\*", "", line.split("|")[1]).strip()
            for line in appendix.splitlines() if line.startswith("|")}
    assert set(CALLS.values()) | set(AGENT_CALLS.values()) <= rows
