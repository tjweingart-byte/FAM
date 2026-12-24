"""Content-driven length end to end, with a fake Claude (rule:content-driven-
length): the planner ahead of the tap, beside the writer on a tap, its
fallbacks, the one widened retrieval, the one repair, and the clock a kept
browse script is voiced against."""
from __future__ import annotations

import asyncio
import dataclasses
import json
import time

import pytest

import episode_length as L
import length_planner
import script_generator as sg
from script_generator import ScriptNotes, plan_episode

from tests.test_editor_tandem_456 import EVIDENCE, FIRST, SECOND, generator

PLAN = {
    "beats": [
        {"id": "b1", "summary": "The Fed held at 4.25 percent", "why_it_matters":
         "Borrowing costs stay put", "priority": 1, "novelty": "new",
         "source_ids": ["1"], "size": "standard"},
        {"id": "b2", "summary": "Two governors dissented", "why_it_matters":
         "The committee is split", "priority": 2, "novelty": "new",
         "source_ids": ["1"], "size": "standard"},
        {"id": "b3", "summary": "Markets expected it", "why_it_matters":
         "No surprise in prices", "priority": 3, "novelty": "background",
         "source_ids": ["1"], "size": "short"},
    ],
    "selected": ["b1", "b2", "b3"], "held": [], "angle": "A split committee",
    "assessment": "normal", "thin_reason": "",
}
THIN = dict(PLAN, beats=PLAN["beats"][:1], selected=["b1"], assessment="thin",
            thin_reason="single source")


def lplan(data=PLAN, kind="myfam", widened=False):
    beats, sel, held, angle, assessment, thin = L.parse_plan(data)
    return L.decide(kind, beats, sel, held, angle=angle, assessment=assessment,
                    thin_reason=thin, widened=widened)


def browse(query="why did the fed hold rates"):
    plan = plan_episode(query, 1.5, search=True)
    plan = L.apply_mode(plan, "myfam")
    return dataclasses.replace(plan, evidence=EVIDENCE)


def settings_for(monkeypatch, **changes):
    import config

    changed = dataclasses.replace(config.settings, **changes)
    for module in (config, sg, length_planner):
        monkeypatch.setattr(module, "settings", changed)
    return changed


@pytest.fixture(autouse=True)
def _plain_text_writer(monkeypatch):
    """These are the editor's beats and the plain-text writer: the path
    `STRUCTURED_SCRIPTS=0` keeps (§882). The structured writer is
    `tests/test_structured_script.py`."""
    settings_for(monkeypatch, structured_scripts=False)


class _Usage:
    input_tokens, output_tokens = 100, 10
    cache_read_input_tokens = cache_creation_input_tokens = 0


class _Block:
    type = "text"

    def __init__(self, text):
        self.text = text


class _Message:
    usage = _Usage()
    stop_reason = "end_turn"

    def __init__(self, text):
        self.content = [_Block(text)]


def creating(answers):
    """A client whose `messages.create` answers from `answers` in turn."""
    asked = []

    class _Messages:
        async def create(self, **kwargs):
            asked.append(kwargs)
            answer = answers[min(len(asked) - 1, len(answers) - 1)]
            if isinstance(answer, Exception):
                raise answer
            return _Message(answer if isinstance(answer, str) else json.dumps(answer))

    return type("C", (), {"messages": _Messages()})(), asked


# -- the mode ------------------------------------------------------------------
def test_apply_mode_leaves_the_key_and_minutes_alone():
    import pipeline

    plain = dataclasses.replace(plan_episode("why did the fed hold rates", 1.5,
                                             search=True), evidence=EVIDENCE)
    made = browse()
    assert made.length_mode == "content_driven" and made.length_kind == "myfam"
    assert made.minutes == plain.minutes == 1.5
    assert asyncio.run(pipeline.key_for(made)) == asyncio.run(pipeline.key_for(plain))
    # The voice is never cut at the old minute and a half; it stops at the
    # hard cap, 2:15 (§882), no longer the valve's 178 seconds.
    assert 90 < made.target_seconds <= 135


def test_apply_mode_never_touches_go_deeper_or_search():
    go = plan_episode("the dissenters", 1.5, context="Why the Fed Held", search=True)
    assert L.apply_mode(go, "myfam") is go
    search = plan_episode("why did the fed hold rates", 1.5, search=True)
    assert L.apply_mode(search, "search") is search


@pytest.mark.before_ear
def test_the_planned_prompt_has_beats_intro_close_and_no_duration():
    plan = dataclasses.replace(browse(), length_plan=lplan())
    prompt = sg.build_prompt(plan)
    assert "Open with one sentence" in prompt
    # The one close (§930): the same definition every writer is given.
    assert sg.CLOSE_DEFINITION in prompt
    assert "Two governors dissented" in prompt
    assert f"about {plan.length_plan.budget_words} words" in prompt
    for fixed in ("You have about", "minute", "ninety seconds", "keep it brief"):
        assert fixed not in prompt, fixed


def test_the_open_prompt_lets_the_writer_choose_by_the_same_bar():
    plan = dataclasses.replace(browse(), length_mode="content_driven_open")
    prompt = sg.build_prompt(plan)
    assert "Decide first what is worth telling" in prompt
    assert "You have about" not in prompt


def test_the_valve_is_the_script_cap():
    # Until §882 the valve sat past the ceiling (446 words) and episodes ran
    # to 2:58; it is the script's word cap now, inside the 2:15 hard cap.
    reader = sg._ScriptReader(dataclasses.replace(browse(), length_plan=lplan()), None)
    # Plain text here (the module's fixture): its valve keeps the margin,
    # never past the words of the 2:15 cap (§883 review).
    valve = L.valve_words("myfam")
    assert valve <= L.limits_for("").ceiling_words
    reader.emitted_words = valve - 1
    assert not reader.over_budget
    reader.emitted_words = valve + 1
    assert reader.over_budget


# -- the planner ---------------------------------------------------------------
def test_ask_retries_once_then_answers():
    client, asked = creating(["not json", PLAN])
    data, calls = asyncio.run(length_planner.ask(client, browse(), ScriptNotes(),
                                                 effort="low"))
    assert data == PLAN and calls == 2
    request = asked[0]
    assert request["output_config"]["format"]["type"] == "json_schema"
    assert "Do not choose a length" in request["messages"][0]["content"]
    assert EVIDENCE.strip().splitlines()[-1] in request["messages"][0]["content"]


def test_two_failures_fall_back_to_legacy():
    client, _ = creating([RuntimeError("overloaded")])
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    gen.client = client
    notes = ScriptNotes()
    notes.ahead = True
    plan = asyncio.run(gen._with_length(browse(), notes))
    assert plan.length_plan is None and plan.length_mode == "legacy_fallback"
    assert notes.length["status"] == "legacy_fallback"
    assert "You have about" in sg.build_prompt(plan)
    # The legacy limits too, not the content-driven hard stop.
    legacy = plan_episode("q", 1.5)
    assert (plan.target_seconds, plan.word_budget) == (
        legacy.target_seconds, legacy.word_budget)


def test_ahead_the_plan_sets_the_budget():
    client, _ = creating([PLAN])
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    gen.client = client
    notes = ScriptNotes()
    notes.ahead = True
    plan = asyncio.run(gen._with_length(browse(), notes))
    assert plan.length_plan is not None
    assert plan.word_budget == plan.length_plan.budget_words == L.raw_budget(
        plan.length_plan.beats, plan.length_plan.selected)
    assert notes.length["selected"] == 3 and notes.length["path"] == "ahead"


def test_a_legacy_plan_is_not_planned():
    client, asked = creating([PLAN])
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    gen.client = client
    notes = ScriptNotes()
    notes.ahead = True
    plan = dataclasses.replace(plan_episode("q", 1.5, search=True), evidence=EVIDENCE)
    assert asyncio.run(gen._with_length(plan, notes)) is plan and not asked


def test_thin_ahead_widens_once_and_plans_again(monkeypatch):
    client, asked = creating([THIN, PLAN])
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    gen.client = client
    widened = []

    async def widen(plan, notes, reason):
        widened.append(reason)
        return dataclasses.replace(plan, evidence=plan.evidence + "\nMORE")

    gen.widen_for_length = widen
    notes = ScriptNotes()
    notes.ahead = True
    plan = asyncio.run(gen._with_length(browse(), notes))
    assert widened == ["single source"] and len(asked) == 2
    assert plan.length_plan.widened_retrieval and plan.length_plan.status == L.STATUS_OK
    assert plan.evidence.endswith("MORE")


def test_still_thin_is_written_short_never_padded():
    client, _ = creating([THIN, THIN])
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    gen.client = client

    async def widen(plan, notes, reason):
        return dataclasses.replace(plan, evidence=plan.evidence + "\nMORE")

    gen.widen_for_length = widen
    notes = ScriptNotes()
    notes.ahead = True
    plan = asyncio.run(gen._with_length(browse(), notes))
    assert plan.length_plan.status == L.STATUS_INSUFFICIENT
    assert plan.length_plan.budget_words < plan.length_plan.floor_words
    assert "The material is thin today" in sg.build_prompt(plan)


# -- beside the writer on a tap -----------------------------------------------
def _tap(monkeypatch, result, delay=0.0):
    settings_for(monkeypatch, length_tap_opening_words=8, length_tap_wait_seconds=1.0)

    async def plan_length(gen, plan, notes, kind, tap=False):
        assert tap
        await asyncio.sleep(delay)
        return result

    monkeypatch.setattr(length_planner, "plan_length", plan_length)


async def _all(gen, plan, notes):
    return [s async for s in gen.stream_prepared(plan, notes)]


def test_a_tap_hands_over_to_the_plan(monkeypatch):
    _tap(monkeypatch, lplan())
    gen, asked, _ = generator()
    notes = ScriptNotes()
    said = asyncio.run(_all(gen, browse(), notes))
    assert len(asked) == 2
    first = asked[0]["messages"][0]["content"][-1]["text"]
    second = asked[1]["messages"][0]["content"][-1]["text"]
    assert "Decide first what is worth telling" in first
    assert "Two governors dissented" in second and "already_spoken" in second
    assert notes.length_tandem == "handed_over"
    assert notes.length["path"] == "tap"
    assert said[0].startswith("The Federal Reserve held")


def test_a_tap_whose_planner_fails_finishes_on_its_own(monkeypatch):
    _tap(monkeypatch, None)
    gen, asked, _ = generator()
    notes = ScriptNotes()
    said = asyncio.run(_all(gen, browse(), notes))
    assert len(asked) == 1 and said
    assert notes.length_tandem == "no_plan"
    assert notes.length["status"] == "self_planned"


def test_a_late_planner_is_not_waited_past_its_window(monkeypatch):
    _tap(monkeypatch, lplan(), delay=5.0)
    gen, asked, _ = generator()
    notes = ScriptNotes()
    began = time.monotonic()
    asyncio.run(_all(gen, browse(), notes))
    assert time.monotonic() - began < 4
    assert notes.length_tandem == "late" and len(asked) == 1


def test_search_on_a_tap_is_untouched(monkeypatch):
    _tap(monkeypatch, lplan())
    gen, asked, _ = generator()
    plan = dataclasses.replace(plan_episode("why did the fed hold rates", 1.5,
                                            search=True), evidence=EVIDENCE)
    asyncio.run(_all(gen, plan, ScriptNotes()))
    assert len(asked) == 1
    assert "You have about" in asked[0]["messages"][0]["content"][-1]["text"]


# -- the one repair ------------------------------------------------------------
def test_settle_length_repairs_padding_once():
    client, asked = creating(["The Fed held. Two governors dissented. It is split."])
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    gen.client = client
    notes = ScriptNotes()
    notes.length_plan = lplan()
    notes.length = {"status": "ok"}
    sentences = ["The Fed held.", "Two governors dissented.", "Only time will tell."]
    out = asyncio.run(sg.settle_length(gen, browse(), notes, sentences))
    assert len(asked) == 1 and "Only time will tell" not in " ".join(out)
    assert "padding" in notes.length["repairs"]
    assert "padding" in notes.length["fixed"]
    assert notes.length["final_words"] == L.count_words(" ".join(out))


def test_settle_length_keeps_the_original_when_the_repair_is_worse():
    client, _ = creating(["Only time will tell. It remains to be seen."])
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    gen.client = client
    notes = ScriptNotes()
    notes.length_plan = lplan()
    notes.length = {}
    sentences = ["The Fed held.", "Stay tuned."]
    out = asyncio.run(sg.settle_length(gen, browse(), notes, sentences))
    assert out == sentences and "repair_rejected" in notes.length


def test_settle_length_is_a_no_op_for_legacy():
    sentences = ["Only time will tell."]
    assert asyncio.run(sg.settle_length(object(), browse(), ScriptNotes(),
                                        sentences)) is sentences


# -- the clock for a kept browse script ---------------------------------------
def test_a_kept_browse_script_is_not_cut_at_ninety_seconds():
    import pipeline
    from audio_utils import PaceController

    long = ["word " * 40 + "."] * 8                     # 320 words, ~2 minutes
    for origin, moved in (("myfam", True), ("", False), ("search", False)):
        pace = PaceController(target_seconds=90.0, total_words=225, sample_rate=22050)
        cache = type("K", (), {"origin_of": lambda self, k, o=origin: o})()
        pipeline._kept_length(pace, cache, "k", long)
        assert (pace.target_seconds > 128) is moved, origin

    # A warmed row: a browse tile's long script is voiced whole; a search
    # warm within the legacy budget keeps exactly its clock.
    warmed = type("K", (), {"origin_of": lambda self, k: "prefetch"})()
    pace = PaceController(target_seconds=90.0, total_words=225, sample_rate=22050)
    pipeline._kept_length(pace, warmed, "k", long)
    assert pace.target_seconds > 128
    pace = PaceController(target_seconds=90.0, total_words=225, sample_rate=22050)
    pipeline._kept_length(pace, warmed, "k", ["word " * 40 + "."] * 5)
    assert pace.target_seconds == 90.0


def test_a_tap_planner_is_cancelled_when_the_listener_leaves_at_the_opening():
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    gen.client = object()
    started = []

    async def sleeping():
        await asyncio.sleep(60)

    def never(*_a, **_k):
        started.append(1)          # the planner was asked for, beside the writer
        return sleeping()

    async def run():
        import length_planner
        original = length_planner.plan_length
        length_planner.plan_length = never
        try:
            notes = ScriptNotes()
            plan = browse()

            def boom(*_a, **_k):
                raise RuntimeError("no request")
            gen._request_kwargs = boom
            agen = gen._written(plan, notes)
            try:
                async for _ in agen:
                    pass
            except RuntimeError:
                pass
            await asyncio.sleep(0)
            # Read inside the loop: asyncio.run cancels whatever is left.
            return [t for t in asyncio.all_tasks()
                    if t is not asyncio.current_task() and not t.done()]
        finally:
            length_planner.plan_length = original

    assert asyncio.run(run()) == [] and started


# -- the calibration -----------------------------------------------------------
def test_calibration_rate():
    import importlib.util
    import pathlib

    spec = importlib.util.spec_from_file_location(
        "length_calibrate", pathlib.Path(sg.__file__).with_name("tools") / "length_calibrate.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    sentences = ["one two three four five"] * 4 + ["last"]
    # 20 words before the last sentence, which starts at 8 seconds: 150 wpm.
    assert tool.rate(sentences, [0, 2, 4, 6, 8]) == pytest.approx(150)
    assert tool.rate(["a", "b"], [0, 1]) is None


def test_a_repair_passes_the_same_guards_and_keeps_the_credit_last():
    client, asked = creating([
        "The Fed held. Two governors dissented. The information I received "
        "does not say more. It is a split committee."])
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    gen.client = client
    notes = ScriptNotes()
    notes.length_plan = lplan()
    notes.length = {}
    credit = "Market data powered by Tiingo."
    sentences = ["The Fed held.", "Two governors dissented.",
                 "Only time will tell.", credit]
    out = asyncio.run(sg.settle_length(gen, browse(), notes, sentences))
    # Never handed to the writer, and said last.
    assert credit not in asked[0]["messages"][0]["content"]
    assert out[-1] == credit and out.count(credit) == 1
    # A sentence about its own material is dropped, as in a first script.
    assert not any("information I received" in s for s in out)


def test_a_structured_tap_runs_no_planner_beside_its_writer(monkeypatch):
    """§882: the structured writer chooses its own points and its reader holds
    the cap - one request, the JSON passage, and no editor beside it."""
    settings_for(monkeypatch, structured_scripts=True)
    called = []

    async def plan_length(*_a, **_k):
        called.append(1)

    monkeypatch.setattr(length_planner, "plan_length", plan_length)
    gen, asked, _ = generator()
    plan = browse()
    assert plan.structured
    asyncio.run(_all(gen, plan, ScriptNotes()))
    assert called == [] and len(asked) == 1
    assert '"angle"' in asked[0]["messages"][0]["content"][-1]["text"]
