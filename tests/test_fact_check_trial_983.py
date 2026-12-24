"""Mclovin against the trial's fact checker (PROBLEMS.md §983):
`tools/fact_check_trial.py` and `tools/editor_eval.py --facts`, with a
stand-in for the model. No key."""
from __future__ import annotations

import asyncio
import importlib.util
import json
import pathlib
import pickle
import subprocess
import sys
from types import SimpleNamespace as NS

import test_writers_room_982 as W

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _tool(name):
    spec = importlib.util.spec_from_file_location(f"{name}_983", ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


T = _tool("fact_check_trial")

#: Said from nothing: a quote no source holds, which Mclovin enforces on.
QUOTED = dict(W.DOC, body=['Dallas called it "the best win of the year" on Monday. New York never led.',
                           "The last three games are all at home."])
NOTE = "BLOCKER | CLOSE:1 | C1 | says December 27: the sheet has another day"


class Client(W.Client):
    """The room's stand-in, and the judge: one answer a turn."""

    def __init__(self, judge=(), **say):
        super().__init__(**say)
        self.judge, self.judged = list(judge), []

    async def create(self, **kw):
        if kw["system"] != T.JUDGE:
            return await super().create(**kw)
        self.judged.append([dict(m) for m in kw["messages"]])
        said = self.judge.pop(0)
        if isinstance(said, Exception):
            raise said
        return NS(content=[NS(type="text", text=json.dumps({"rows": said}))], usage=W._Usage(),
                  stop_reason="end_turn")


def _one(may=lambda: True, **say):
    client = Client(**say)
    return asyncio.run(T.one(W._generator(client), W._plan(), W.R, may)), client


def _row(key, n, weight):
    return {key: n, "weight": weight, "reason": "because"}


def test_both_read_the_same_script_and_every_flag_is_ruled_on():
    got, client = _one(writer=json.dumps(QUOTED), facts=NOTE,
                       judge=[[_row("sentence", 5, "serious")],
                              [_row("objection", 1, "serious"), _row("objection", 2, "none")]])
    his = [f for f in got["flags"] if f["by"] == "mclovin" and f["check"] == "quote"]
    ours = [f for f in got["flags"] if f["by"] == "facts"]
    assert his and his[0]["enforced"] and his[0]["weight"] == "serious"
    assert ours[0]["n"] == len(got["sentences"]) and ours[0]["weight"] == "none"
    assert got["judged"]["found"][0]["sentence"] == 5 and got["judged"]["dollars"] > 0


def test_the_judge_reads_first_and_is_never_told_who_objected():
    _, client = _one(writer=json.dumps(QUOTED), facts=NOTE, judge=[[], []])
    first, second = client.judged
    assert "Objection" not in str(first) and "another day" not in str(first)
    assert "another day" in str(second[-1])
    for name in ("Mclovin", "mclovin", "fact checker", "supervisor"):
        assert name not in str(second) + T.JUDGE


def test_a_script_nobody_flagged_costs_no_judge():
    got, client = _one()
    assert got["flags"] == [] and got["judged"] is None and not client.judged


def test_a_house_rule_is_not_a_mistake_of_fact():
    named = dict(W.DOC, body=["NFL.com says the defence stopped the run.", "New York never led."])
    got, client = _one(writer=json.dumps(named))
    assert [f["check"] for f in got["rules"]] == ["website"]
    assert got["flags"] == [] and not client.judged


def test_a_judge_that_fails_leaves_the_flags_unruled():
    got, _ = _one(facts=NOTE, judge=[RuntimeError("down")])
    assert "down" in got["judged"]["failed"] and "weight" not in got["flags"][0]
    assert T.table([got])["judged"] == 0


def test_no_new_judging_past_the_ceiling(monkeypatch):
    async def one(generator, prepared, room, may_judge):
        judged = may_judge()                      # asked while the others are open
        await asyncio.sleep(0.01)
        return {"judged": {"dollars": 0.02} if judged else None}

    monkeypatch.setattr(T, "one", one)
    kept = {}
    items = [(f"q{i}", {"plan": None, "question": "q", "group": "g"}) for i in range(5)]
    asyncio.run(T.run(None, items, None, 5, 0.17, kept.__setitem__))
    assert [bool(k["judged"]) for k in kept.values()] == [True, True, False, False, False]


def test_the_table_counts_sentences_not_flags():
    def flag(n, by, weight, enforced=True):
        return {"n": n, "by": by, "check": "c", "enforced": enforced, "why": "", "weight": weight}
    row = {"sentences": ["a"] * 6, "dollars": 0.01, "check": {"dollars": 0.001},
           "flags": [flag(1, "facts", "serious"), flag(1, "mclovin", "serious"),
                     flag(2, "facts", "small"), flag(3, "mclovin", "serious", enforced=False),
                     flag(4, "facts", "none")],
           "judged": {"found": [{"sentence": 5, "weight": "serious", "reason": ""}],
                      "dollars": 0.02, "failed": ""}}
    got = T.table([row])
    assert got["facts"] == {"flags": 3, "serious": 1, "small": 1, "none": 1, "not ruled on": 0}
    assert got["mclovin"]["flags"] == 1 and got["mclovin, counted only"]["serious"] == 1
    assert got["sentences wrong, serious"] == {"all": 3, "facts caught": 1, "mclovin caught": 1,
                                               "both caught": 1, "neither caught": 1}


def test_the_eval_runs_it_and_keeps_each_question(tmp_path, monkeypatch, capsys):
    E = W.E
    monkeypatch.setattr(E, "_packets", lambda out: tmp_path)
    (tmp_path / "q18.plan.pickle").write_bytes(pickle.dumps(
        {"group": "sports", "question": "eagles", "plan": W._plan()}))
    client = Client(facts=NOTE, judge=[[], [_row("objection", 1, "small")]])
    asyncio.run(E.run_facts(W._generator(client), tmp_path / "run", [], 1, 1.0))
    kept = json.loads((tmp_path / "run" / "facts" / "q18.json").read_text())
    assert kept["flags"][0]["weight"] == "small" and '"judged": 1' in capsys.readouterr().out


def test_nothing_in_the_app_uses_it():
    used = subprocess.run(["git", "grep", "-l", "fact_check_trial", "--", "*.py"], cwd=ROOT,
                          capture_output=True, text=True).stdout.split()
    assert set(used) <= {"tools/editor_eval.py", "tools/fact_check_trial.py",
                         "tests/test_fact_check_trial_983.py"}


# ---------------------------------------------- production's own read, judged (§986)
def _reads(monkeypatch, reads, **say):
    """`one_read` with the read's answers given, and everything else real."""
    import dataclasses

    import config
    from agents import models, netenyahu, supervisor_facts

    monkeypatch.setattr(config, "settings",
                        dataclasses.replace(config.settings, supervisor_fact_check=True))
    monkeypatch.setattr(netenyahu, "for_episode",
                        lambda *a, **k: netenyahu.EpisodeRun(("supervisor",), {}))
    asked = []

    async def ask(request, notes=None, client=None):
        asked.append(request)
        return models.AgentResult(models.OK, "supervisor", "check the script",
                                  value=supervisor_facts.FactNotes(notes=reads.pop(0)))

    monkeypatch.setattr(models, "ask", ask)
    # The stand-in's script is shorter than an episode may be (§903).
    monkeypatch.setattr(W.sg, "incomplete_reason", lambda *_a: "")
    client = Client(**say)
    return asyncio.run(T.one_read(W._generator(client), W._plan(), W.R, lambda: True)), client, asked


def _fault(part, n, verdict="unsupported"):
    from agents import supervisor_facts

    return supervisor_facts.FactNote(part=part, sentence=n, fault="C6", verdict=verdict,
                                     why="the sheet does not say so")


def test_productions_read_is_run_once_and_its_script_kept_before_and_after(monkeypatch):
    rows = [{**_row("objection", 1, "small"), "after": "right", "lost": False}]
    got, client, asked = _reads(monkeypatch, [[_fault("NUT", 1)], []], judge=[[], rows])
    assert len(asked) == 2, "the read and its one re-read: never read while it was drafted"
    assert "That puts the team first in the East." in got["sentences"]
    assert "First place in the East is theirs." in got["after"]
    assert got["read"]["outcome"] == "rewritten" and got["check"]["dollars"] > 0
    first, second = client.judged
    assert "First place in the East is theirs." in str(first)
    assert "That puts the team" not in str(first), "shown the finished script alone first"
    assert "<draft>" in str(second[-1]) and "That puts the team" in str(second[-1])
    assert got["flags"][0]["after"] == "right" and got["flags"][0]["weight"] == "small"
    table = T.read_table([got])
    assert table["mistakes put right"] == 1 and table["outcomes"] == {"rewritten": 1}


def test_a_clean_read_costs_no_judge(monkeypatch):
    got, client, asked = _reads(monkeypatch, [[_fault("LEDE", 1, "unsure")]])
    assert len(asked) == 1 and not client.judged and got["after"] == got["sentences"]
    assert T.read_table([got])["unsure"] == 1


def test_the_read_table_tells_new_mistakes_from_old():
    row = {"sentences": ["a", "b"], "after": ["a", "c"], "dollars": 0.01,
           "check": {"seconds": 6.0, "dollars": 0.003},
           "read": {"outcome": "rewritten", "flagged": [{"verdict": "unsupported"}]},
           "flags": [{"weight": "none", "after": "wrong", "lost": True}],
           "judged": {"found": [{"sentence": 1, "weight": "small"},
                                {"sentence": 2, "weight": "serious"}],
                      "dollars": 0.05, "failed": ""}}
    got = T.read_table([row, {"error": "x", "dollars": 0.0}])
    assert got["mistakes in rewritten sentences"] == {"serious": 1}
    assert got["mistakes in sentences it left alone"] == {"small": 1}
    assert (got["false alarms left wrong"], got["something true lost"], got["failed"]) == (1, 1, 1)


def test_nothing_is_spent_while_the_switches_are_off(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["editor_eval.py", "--read", "--freeze"])
    assert asyncio.run(W.E.main()) == 2
    assert "nothing was spent" in capsys.readouterr().out
