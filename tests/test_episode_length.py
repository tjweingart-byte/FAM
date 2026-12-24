"""Content-driven episode length (rule:content-driven-length): the budget
logic, the word counter, the checks, and the guarantee that searchFAM and Go
Deeper are byte-for-byte what they were."""
from __future__ import annotations

import json

import pytest

import episode_length as L


CFG = {
    "voice_wpm": 155,
    "length_mode_by_type": {"myfam": "content_driven", "search": "legacy"},
    "defaults": {"floor_sec": 45, "target_sec": 90, "ceiling_sec": 135},
    "per_type_overrides": {"push": {"ceiling_sec": 100}},
    "beat_word_costs": {"short": 30, "standard": 50, "complex": 70},
    "hook_words": 20,
    "close_words": 15,
    "thresholds": {"thin_trigger": 0.9, "writer_band": 0.15,
                   "repair_below_floor": 0.9, "repair_above_ceiling": 1.1,
                   "starved_beat": 0.6, "max_numbers_per_sentence": 2},
    "padding_phrases": ["only time will tell", "it remains to be seen",
                        "stay tuned"],
}


def beat(bid, priority=2, size="standard", novelty="new"):
    return {"id": bid, "summary": f"summary {bid}", "why_it_matters": f"why {bid}",
            "priority": priority, "novelty": novelty, "size": size,
            "source_ids": ["P1"]}


def plan_of(beats, selected, held=(), **kw):
    data = {"beats": beats, "selected": list(selected), "held": list(held),
            "angle": "a", "assessment": "normal", "thin_reason": ""}
    data.update(kw)
    return L.parse_plan(data)


def decided(beats, selected, held=(), widened=False, kind="myfam"):
    parsed = plan_of(beats, selected, held)
    b, sel, hld, angle, assessment, thin = parsed
    return L.decide(kind, b, sel, hld, angle=angle, assessment=assessment,
                    thin_reason=thin, widened=widened, cfg=CFG)


# -- count_words -------------------------------------------------------------
def test_count_words_plain():
    assert L.count_words("The Fed held rates on Tuesday.") == 6
    assert L.count_words("") == 0
    assert L.count_words("   ") == 0


def test_count_words_strips_markers_and_stage_directions():
    text = ("The Fed held. <<SAY: Powell = POW-uhl>> Two dissented.\n"
            "<<TITLE: Why the Fed Held>>\n<<NEXT: the dissent")
    assert L.count_words(text) == 5
    assert L.count_words("[pause] One two.") == 2


def test_script_generator_uses_the_same_counter():
    import script_generator

    text = "Six hundred twelve yards. <<TITLE: X Y>>"
    assert script_generator.count_words(text) == L.count_words(text) == 4


# -- limits --------------------------------------------------------------------
def test_limits_in_words():
    lim = L.limits_for("myfam", CFG)
    assert (lim.floor_words, lim.target_words, lim.ceiling_words) == (116, 232, 349)
    assert L.limits_for("push", CFG).ceiling_words == 258


def test_the_shipped_config_is_the_owners_numbers():
    cfg = L.load_config()
    assert cfg["defaults"] == {"floor_sec": 45, "target_sec": 90, "ceiling_sec": 135}
    for kind in L.COVERED_KINDS:
        assert cfg["length_mode_by_type"][kind] == "content_driven"
    assert cfg["length_mode_by_type"]["search"] == "legacy"
    assert cfg["length_mode_by_type"]["go_deeper"] == "legacy"


# -- mode ----------------------------------------------------------------------
def test_mode_for(monkeypatch):
    import dataclasses

    import config

    def length_mode(value):
        monkeypatch.setattr(config, "settings",
                            dataclasses.replace(config.settings, length_mode=value))

    length_mode("")
    assert L.mode_for("myfam") == "content_driven"
    assert L.mode_for("dailyfam") == "content_driven"
    assert L.mode_for("search") == "legacy"
    assert L.mode_for("") == "legacy"
    # A follow-up is Go Deeper: never content-driven, whatever the surface.
    assert L.mode_for("myfam", context="Why the Fed Held") == "legacy"
    length_mode("legacy")
    assert L.mode_for("myfam") == "legacy"


# -- parsing -------------------------------------------------------------------
def test_parse_requires_exactly_one_lead():
    with pytest.raises(L.PlanInvalid):
        plan_of([beat("a", 2), beat("b", 2)], ["a"])
    with pytest.raises(L.PlanInvalid):
        plan_of([beat("a", 1), beat("b", 1)], ["a"])
    with pytest.raises(L.PlanInvalid):
        L.parse_plan({"beats": []})


def test_parse_puts_the_lead_first_and_files_every_beat():
    b, sel, held, *_ = plan_of([beat("a", 2), beat("b", 1), beat("c", 3)], ["a"])
    assert sel == ["b", "a"]
    assert held == ["c"]


def test_parse_never_selects_already_covered():
    b, sel, held, *_ = plan_of(
        [beat("a", 1), beat("b", 2, novelty="already_covered")], ["a", "b"])
    assert sel == ["a"] and held == ["b"]


def test_a_beat_without_why_it_matters_is_not_a_beat():
    lead = beat("a", 1)
    bare = dict(beat("b", 2), why_it_matters="")
    b, sel, held, *_ = plan_of([lead, bare], ["a", "b"])
    assert "b" not in b and sel == ["a"]


# -- the budget (the worked examples, at 155 WPM) ------------------------------
def test_thin_day_widens():
    plan = decided([beat("a", 1)], ["a"])
    assert plan.raw_budget_words == 85
    assert plan.status == L.STATUS_THIN


def test_still_thin_after_widening_is_insufficient_and_never_padded():
    plan = decided([beat("a", 1)], ["a"], widened=True)
    assert plan.status == L.STATUS_INSUFFICIENT
    assert plan.budget_words == 85          # the material's, not the floor's


def test_light_day_is_raised_to_the_floor():
    plan = decided([beat("a", 1), beat("b", 2, "short")], ["a", "b"])
    assert plan.raw_budget_words == 115
    assert plan.status == L.STATUS_OK and plan.budget_words == 116


def test_normal_day_lands_near_target_unprompted():
    beats = [beat("a", 1), beat("b", 2), beat("c", 2), beat("d", 3, "short")]
    plan = decided(beats, ["a", "b", "c", "d"])
    assert plan.budget_words == 215
    assert 75 <= L.estimated_seconds(plan.budget_words, CFG) <= 90


def test_rich_day():
    beats = [beat("a", 1, "complex"), beat("b", 2), beat("c", 2), beat("d", 2),
             beat("e", 3, "short")]
    plan = decided(beats, [x["id"] for x in beats])
    assert plan.budget_words == 285 and plan.held == []


def test_overflowing_day_holds_lowest_priority_later_first_never_the_lead():
    beats = ([beat("lead", 1, "complex")]
             + [beat(f"s{i}", 2) for i in range(4)]
             + [beat(f"n{i}", 3) for i in range(3)])
    plan = decided(beats, [x["id"] for x in beats])
    assert plan.budget_words <= 349
    assert plan.selected[0] == "lead"
    # Priority 3 goes before priority 2, the later one first.
    assert plan.held_for_ceiling[:3] == ["n2", "n1", "n0"]
    assert all(plan.beats[b].priority >= 2 for b in plan.held)
    # Nothing selected is squeezed: the budget is whole beats.
    assert plan.budget_words == L.raw_budget(plan.beats, plan.selected, CFG)


def test_the_lead_alone_over_the_ceiling_is_clamped_not_held():
    cfg = dict(CFG, beat_word_costs={"short": 30, "standard": 50, "complex": 500})
    b, sel, held, *_ = plan_of([beat("a", 1, "complex")], ["a"])
    plan = L.decide("myfam", b, sel, held, cfg=cfg)
    assert plan.selected == ["a"] and plan.budget_words == 349


# -- checks ---------------------------------------------------------------------
def test_validate_flags_padding_and_ceiling():
    beats = [beat("a", 1), beat("b", 2), beat("c", 3)]
    plan = decided(beats, ["a", "b", "c"])
    long = "Word " * 400 + ". Only time will tell."
    checks = {c.name: c for c in L.validate(long, plan, CFG)}
    assert "over_ceiling" in checks and "padding" in checks
    ask = L.repair_instruction(list(checks.values()), plan)
    assert "summary c" in ask            # the lowest-priority beat
    assert "only time will tell" in ask
    after = L.apply_repair_outcome(plan, list(checks.values()))
    assert "c" not in after.selected and after.held[0] == "c"


def test_under_floor_only_when_the_material_allowed_more():
    rich = decided([beat("a", 1), beat("b", 2)], ["a", "b"])
    assert any(c.name == "under_floor" for c in L.validate("Too short.", rich, CFG))
    thin = decided([beat("a", 1)], ["a"], widened=True)
    assert not any(c.name == "under_floor" for c in L.validate("Too short.", thin, CFG))


def test_numbers_per_sentence_is_a_warning_only():
    plan = decided([beat("a", 1), beat("b", 2), beat("c", 2)], ["a", "b", "c"])
    text = "It rose four percent to ninety five dollars on two million shares. " * 3
    checks = L.validate(text, plan, CFG)
    crowded = [c for c in checks if c.name == "numbers_per_sentence"]
    assert crowded and not crowded[0].repair
    assert L.numbers_in("six hundred twelve yards") == 1


# -- search and Go Deeper are untouched ---------------------------------------
@pytest.mark.before_ear
def test_search_and_go_deeper_prompts_are_byte_identical():
    from tests import legacy_prompts

    saved = json.loads(legacy_prompts.FIXTURE.read_text())
    now = legacy_prompts.render()
    assert sorted(now) == sorted(saved)
    for name in saved:
        assert now[name] == saved[name], f"{name} changed"


# -- the planner plans for the episode that will be written (§930, P4.7) ------
def _six(kind):
    beats = [beat("a", priority=1)] + [beat(b) for b in "bcdef"]
    parsed = plan_of(beats, [b["id"] for b in beats])
    b, sel, hld, angle, assessment, thin = parsed
    return L.decide(kind, b, sel, hld, angle=angle, assessment=assessment,
                    thin_reason=thin, widened=True, cfg=L.config())


def test_a_structured_kind_is_handed_the_lead_and_at_most_three_more():
    assert L.structured_output("myfam", L.config())
    plan = _six("myfam")
    assert plan.selected[0] == "a" and 2 <= len(plan.selected) <= 4
    assert sum(L.beat_words(plan.beats[b], L.config(), "myfam")
               for b in plan.selected) <= L.structure("myfam").body_max_words
    assert set(plan.held) == set("bcdef") - set(plan.selected)
    # One number: the structure's target, which the prompt and pacing read.
    assert plan.budget_words == L.structure("myfam").target_words


def test_the_top_five_is_unchanged_by_the_body_limit():
    beats = {f"b{i}": L.Beat(f"b{i}", f"story {i}", "why", 1 if i == 1 else 2,
                             "new", "complex") for i in range(1, 7)}
    plan = L.decide(L.ROUNDUP, beats, list(beats), [], cfg=L.config())
    assert len(plan.selected) == L.roundup_stories(L.config())
