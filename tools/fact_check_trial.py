"""Does Mclovin already catch what the trial's fact checker catches? (§983)

Not production code: nothing in the app imports it. `tools/editor_eval.py
--facts` runs it on frozen packets.

The writers' room trial (§982) had a fact checker read each finished script,
and his notes were the one thing in it that helped. But those scripts were
written with Mclovin (`agents/supervisor_checks.py`) off, and he is on in
production. So here one script a question - what an edition writes - is read by
both, against the same packets:

* **Mclovin**, as production sets him: code, one sentence at a time. A failure
  of an enforced check counts as a catch; one he only counts is kept apart.
* **the fact checker**, `writers_room.FACTS`: a small model, the whole script.

**Then a stronger model says which flags are mistakes**, in two turns. First it
is shown the sheet and the script and lists every mistake it finds, not told
that anything was flagged. Then it is given every flag from both, in the order
of the script, not told who raised each, and rules on it: `serious` (a listener
would believe something the sheet does not support), `small` (looser than the
sheet, and nobody would be misled) or `none`.

A script nobody flagged is not judged, so what both missed is known only for the
scripts that were flagged. `--ceiling` stops new judging once that much is
spent on it.

**`--read` measures the one FAM has (§984, §986)**: production's own
`ScriptGenerator._settle_facts`, under the signed rule book, over a script
Mclovin checked as it was written. The judge is first shown only the script a
listener would get, and lists its mistakes, not told that anything was changed;
then the draft before the read, and every sentence it was asked to fix: was each
a mistake, is the finished script right on that point, and did the change take
out something true that mattered.
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import re

#: Mclovin's checks that ask whether something is true. The others (a website
#: named, a quote too long, advice) are FAM's rules, not mistakes of fact: the
#: judge is not asked about them, and they are counted apart.
OF_FACT = ("quote", "superlative", "figures", "dates", "mixed")
VERDICTS = ("serious", "small", "none")

JUDGE = """You check the facts of a short spoken news episode against the fact sheet it was written from. The sheet is the only evidence: `P` sentences are what is happening now, `A` sentences are history and true on their date, and anything unnumbered is as good as the rest.

A mistake is a sentence that says something the sheet does not support: a wrong or missing figure, date, name or role; a claim credited to the wrong person; something expected, tentative or alleged told as done; something old told as how things stand now; a cause or link the sheet does not state. These are not mistakes: honest rounding, a shortened attribution, a plain inference anyone would make from the sheet, or long-settled common knowledge.

Weigh each one:
serious - a listener would come away believing something false, or something the sheet does not support and that matters to the story
small - looser than the sheet, but no listener would be misled about anything that matters
none - not a mistake

Look for the supporting sentence twice before you call something a mistake. Give each reason in one short sentence of your own words, never a passage copied from the sheet."""

FIRST = "List every sentence of the script that holds a mistake, serious or small. An empty list is a good answer."
SECOND = ("Two people have questioned the sentences below. Either may be wrong, and so may you have "
          "been. Go back to the sheet for each and rule on the objection as it is put, giving the "
          "number of the objection. Rule on every one.\n\n")


def _schema(key: str) -> dict:
    row = {"type": "object", "additionalProperties": False,
           "required": [key, "weight", "reason"],
           "properties": {key: {"type": "integer"},
                          "weight": {"type": "string", "enum": list(VERDICTS)},
                          "reason": {"type": "string"}}}
    return {"type": "object", "additionalProperties": False, "required": ["rows"],
            "properties": {"rows": {"type": "array", "items": row}}}


def mclovin(plan, sentences: list) -> list:
    """His failures, enforced and counted, a row each. No model, no cost."""
    from agents import supervisor_checks

    checker = supervisor_checks.Checker(plan, None)
    out = []
    for i, sentence in enumerate(sentences, 1):
        out += [{"n": i, "by": "mclovin" if c.check in OF_FACT else "mclovin's rules", "check": c.check, "enforced": bool(c.enforced),
                 "why": c.why[:300]} for c in checker.check(sentence).checks if c.result == "fail"]
    return out


def from_notes(found: list, sentences: list) -> list:
    """The fact checker's must-fix notes, on the script's own numbering."""
    at = {" ".join(str(s).split()): i for i, s in enumerate(sentences, 1)}
    return [{"n": at[" ".join(n.sentence.split())], "by": "facts", "check": n.rule,
             "enforced": True, "why": n.text} for n in found
            if n.level == "BLOCKER" and " ".join(n.sentence.split()) in at]


def _read(text: str, key: str, top: int) -> list:
    try:
        rows = json.loads(re.search(r"\{.*\}", text or "", re.S).group(0))["rows"]
        return [{key: int(r[key]), "weight": r["weight"], "reason": str(r["reason"])[:300]}
                for r in rows if r["weight"] in VERDICTS and 1 <= int(r[key]) <= top]
    except (AttributeError, KeyError, TypeError, ValueError):
        return []


class _Judge:
    """One script's judging: the turns so far and what they cost."""

    def __init__(self, client) -> None:
        from config import settings

        self.client, self.settings = client, settings
        self.model, self.spent, self.talk = settings.quality_grader_model, 0.0, []

    async def turn(self, content, schema: dict) -> str:
        import metering

        self.talk.append({"role": "user", "content": content})
        answer = await self.client.messages.create(
            model=self.model, max_tokens=8000, system=JUDGE, messages=self.talk,
            output_config={"effort": self.settings.quality_grader_effort,
                           "format": {"type": "json_schema", "schema": schema}})
        usage = metering.Usage()
        usage.add_model_call(self.model, getattr(answer, "usage", None))
        self.spent += float(metering.price_of(usage).total)
        self.talk.append({"role": "assistant", "content": answer.content})
        if getattr(answer, "stop_reason", "") != "end_turn":
            raise ValueError(f"stopped: {getattr(answer, 'stop_reason', '')}")
        return "".join(getattr(b, "text", "") or "" for b in answer.content
                       if getattr(b, "type", "") == "text")

    async def first(self, asked: str, sheet: str, sentences: list) -> list:
        """The mistakes in a script it is told nothing about."""
        text = await self.turn([
            {"type": "text", "text": f"{asked}\n<facts>\n{sheet}\n</facts>\n\n<script>\n"
             f"{_listed(sentences)}\n</script>", "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": FIRST}], _schema("sentence"))
        return [x for x in _read(text, "sentence", len(sentences)) if x["weight"] != "none"]


def _listed(sentences: list) -> str:
    return "\n".join(f"{i}. {s}" for i, s in enumerate(sentences, 1))


async def judge(client, asked: str, sheet: str, sentences: list, flags: list) -> dict:
    """`{found, flags (each ruled on), dollars, model, failed}`."""
    it = _Judge(client)
    out = {"model": it.model, "found": [], "flags": flags, "dollars": 0.0, "failed": ""}
    try:
        out["found"] = await it.first(asked, sheet, sentences)
        ordered = sorted(flags, key=lambda f: (f["n"], f["why"]))
        text = await it.turn(SECOND + _objections(ordered, sentences), _schema("objection"))
        ruled = {r["objection"]: r for r in _read(text, "objection", len(ordered))}
        out["flags"] = [{**f, **({"weight": ruled[i]["weight"], "reason": ruled[i]["reason"]}
                                 if i in ruled else {})} for i, f in enumerate(ordered, 1)]
    except Exception as exc:  # noqa: BLE001 - one script is not the trial
        out["failed"] = f"{type(exc).__name__}: {exc}"[:300]
    out["dollars"] = round(it.spent, 5)
    return out


def _objections(flags: list, sentences: list) -> str:
    return "\n".join(f"Objection {i}, to sentence {f['n']} (\"{sentences[f['n'] - 1]}\"): {f['why']}"
                     for i, f in enumerate(flags, 1))


async def one(generator, prepared, room, may_judge) -> dict:
    """One question: the script, both checkers, and the judge if either spoke."""
    import metering
    import episode_length as L
    from script_generator import ScriptNotes

    notes = ScriptNotes()
    notes.ahead = notes.edition = True
    plan = await generator._with_length(
        dataclasses.replace(L.apply_mode(prepared, room.KIND), length_plan=None), notes)
    sentences = [str(s) for s in await room.draft(generator, plan, notes)]
    written = float(metering.price_of(notes.usage).total)
    out = {"sentences": sentences, "dollars": round(written, 5), "flags": [], "judged": None}
    parts = room.script_parts(notes, sentences)
    if not parts:
        return {**out, "error": "the script has no sections to number"}
    log: list = []
    found = await room.check_facts(generator.client, plan, notes, parts, log, "facts")
    out["check"] = {**log[-1], "dollars": round(
        float(metering.price_of(notes.usage).total) - written, 5)}
    if not log[-1]["ok"]:
        return {**out, "error": f"the fact checker did not answer: {log[-1].get('why')}"}
    his = mclovin(plan, sentences)
    out["flags"] = [f for f in his if f["by"] == "mclovin"] + from_notes(found, sentences)
    out["rules"] = [f for f in his if f["by"] != "mclovin"]
    if out["flags"] and may_judge():
        out["judged"] = await judge(generator.client, room._asked(plan), room.fact_sheet(plan)[0],
                                    sentences, out["flags"])
        out["flags"] = out["judged"].pop("flags")
    return out


async def run(generator, frozen: list, room, at_once: int, ceiling: float, keep,
              one=None) -> None:
    """Every `(slug, frozen question)`, several at once; `keep(slug, result)`
    writes each as it lands."""
    one = one or globals()["one"]
    gate, spent, open_now = asyncio.Semaphore(max(1, at_once)), [0.0], [0]
    dearest = [0.08]                    # what one judging may cost, until one costs more

    def may_judge() -> bool:
        if spent[0] + (open_now[0] + 1) * dearest[0] > ceiling:
            return False
        open_now[0] += 1
        return True

    async def each(slug: str, item: dict) -> None:
        async with gate:
            try:
                got = await one(generator, item["plan"], room, may_judge)
            except Exception as exc:  # noqa: BLE001
                got = {"sentences": [], "flags": [], "judged": None, "dollars": 0.0,
                       "error": f"{type(exc).__name__}: {exc}"[:300]}
            if got["judged"]:
                open_now[0] -= 1
                spent[0] += got["judged"]["dollars"]
                dearest[0] = max(dearest[0], got["judged"]["dollars"])
            keep(slug, {**got, "question": item["question"], "group": item["group"]})

    await asyncio.gather(*(each(slug, item) for slug, item in frozen))


def table(results: list) -> dict:
    """What each caught, sentence by sentence, over the judged scripts."""
    read = [r for r in results if not r.get("error")]
    judged = [r for r in read if r.get("judged") and not r["judged"]["failed"]]
    out = {"scripts": len(read), "sentences": sum(len(r["sentences"]) for r in read),
           "flagged": sum(bool(r["flags"]) for r in read), "judged": len(judged),
           "mclovin's other rules": sum(len(r.get("rules") or []) for r in read),
           "dollars": {"writing": sum(r["dollars"] for r in read),
                       "fact checker": sum(r["check"]["dollars"] for r in read),
                       "judge": sum((r.get("judged") or {}).get("dollars", 0) for r in results)}}
    who = {"facts": lambda f: f["by"] == "facts",
           "mclovin": lambda f: f["by"] == "mclovin" and f["enforced"],
           "mclovin, counted only": lambda f: f["by"] == "mclovin" and not f["enforced"]}
    for name, mine in who.items():
        flags = [f for r in judged for f in r["flags"] if mine(f)]
        out[name] = {"flags": sum(mine(f) for r in read for f in r["flags"]),
                     **{w: sum(f.get("weight") == w for f in flags) for w in VERDICTS},
                     "not ruled on": sum("weight" not in f for f in flags)}
    # A sentence is a mistake at the heaviest weight anybody's flag was given,
    # or the judge's own first reading, before it was told of any flag.
    for weight, floor in (("serious", ("serious",)), ("serious or small", ("serious", "small"))):
        real, ours, his, both, missed = 0, 0, 0, 0, 0
        for r in judged:
            bad = {f["n"] for f in r["flags"] if f.get("weight") in floor}
            found = {x["sentence"] for x in r["judged"]["found"] if x["weight"] in floor}
            a = {f["n"] for f in r["flags"] if who["facts"](f) and f.get("weight") in floor}
            b = {f["n"] for f in r["flags"] if who["mclovin"](f) and f.get("weight") in floor}
            real += len(bad | found); ours += len(a); his += len(b); both += len(a & b)
            missed += len(found - a - b)
        out[f"sentences wrong, {weight}"] = {"all": real, "facts caught": ours,
                                             "mclovin caught": his, "both caught": both,
                                             "neither caught": missed}
    return out


# ------------------------------------------------------- the one FAM has (§986)
DRAFT = """The script above was edited from the draft below. Somebody objected to some of the draft's sentences, and the objections are listed after it. Whoever objected may be wrong, and so may the edit.

For each objection:
weight - was the draft's sentence a mistake? Go back to the sheet and rule on the objection as it is put.
after - on that point, is the script above right? `right` when it now says only what the sheet supports, or no longer speaks of it; `wrong` when it still says something the sheet does not support, the same mistake or a new one.
lost - true only when the edit took out something true that a listener would miss.

Give the number of the objection. Rule on every one.

"""


def _after_schema() -> dict:
    schema = _schema("objection")
    row = schema["properties"]["rows"]["items"]
    row["properties"].update(after={"type": "string", "enum": ["right", "wrong"]},
                             lost={"type": "boolean"})
    row["required"] = [*row["required"], "after", "lost"]
    return schema


async def judge_read(client, asked: str, sheet: str, before: list, after: list,
                     flags: list) -> dict:
    it = _Judge(client)
    out = {"model": it.model, "found": [], "flags": flags, "dollars": 0.0, "failed": ""}
    try:
        out["found"] = await it.first(asked, sheet, after)
        text = await it.turn(f"{DRAFT}<draft>\n{_listed(before)}\n</draft>\n\n"
                             + _objections(flags, before), _after_schema())
        rows = json.loads(re.search(r"\{.*\}", text, re.S).group(0))["rows"]
        ruled = {int(r["objection"]): r for r in rows}
        out["flags"] = [{**f, **({k: ruled[i][k] for k in ("weight", "after", "lost", "reason")}
                                 if i in ruled else {})} for i, f in enumerate(flags, 1)]
    except Exception as exc:  # noqa: BLE001 - one script is not the trial
        out["failed"] = f"{type(exc).__name__}: {exc}"[:300]
    out["dollars"] = round(it.spent, 5)
    return out


def ready() -> str:
    """"" when production's read would run here, or why not: asked before a
    cent is spent."""
    from agents import netenyahu, supervisor_facts

    if not supervisor_facts.switched_on():
        return "SUPERVISOR_FACT_CHECK is not 1"
    netenyahu.prime()                   # as a server does at boot
    run = netenyahu.for_episode("ahead")
    if not run.runs("supervisor"):
        return f"Mclovin may not run: {run.why_not}"
    return supervisor_facts.allowed()


async def one_read(generator, prepared, room, may_judge) -> dict:
    """One question: a script written as an edition writes it, Mclovin checking
    each sentence, and then his read of the whole - each priced apart."""
    import copy
    import time

    import episode_length as L
    import metering
    from agents import netenyahu
    from script_generator import ScriptNotes

    notes = ScriptNotes()
    notes.ahead = notes.edition = True
    notes.agents = netenyahu.for_episode("ahead")
    plan = await generator._with_length(
        dataclasses.replace(L.apply_mode(prepared, room.KIND), length_plan=None), notes)

    async def held(_plan, _notes, sentences):
        return sentences

    # `settle_length` ends in the read: held here, so the script it is given
    # can be kept, then asked for itself.
    writer = copy.copy(generator)
    writer._settle_facts = held
    before = await room.draft(writer, plan, notes)
    written = float(metering.price_of(notes.usage).total)
    began = time.perf_counter()
    after = await generator._settle_facts(plan, notes, before)
    record = dict((notes.length or {}).get("facts") or {})
    before, after = [str(s) for s in before], [str(s) for s in after]
    from agents import editor

    def words(sources: list) -> int:
        return sum(len(s.split()) for x in sources for s in x.sentences)

    whole, kept = words(editor.number_packets(plan, whole=True)), editor.SENTENCES_PER_SOURCE
    editor.SENTENCES_PER_SOURCE = 40
    try:
        cut = words(editor.number_packets(plan))
    finally:
        editor.SENTENCES_PER_SOURCE = kept
    out = {"sentences": before, "after": after, "read": record,
           # What the sheet of §984 left out of the same packets (§986).
           "sheet": {"words": whole, "not shown before": whole - cut}, "flags": [], "judged": None,
           "dollars": round(written, 5),
           "check": {"seconds": round(time.perf_counter() - began, 1), "dollars": round(
               float(metering.price_of(notes.usage).total) - written, 5)}}
    if record.get("outcome") in (None, "unread", "failed"):
        return {**out, "error": f"the read did not finish: {record.get('outcome')}"}
    at = {" ".join(s.split())[:240]: i for i, s in enumerate(before, 1)}
    flags = [{"n": at[f["text"]], "check": f["fault"], "why": f["why"]}
             for f in record["flagged"] if f["verdict"] == "unsupported" and f["text"] in at]
    out["flags"] = flags
    if flags and may_judge():
        out["judged"] = await judge_read(generator.client, room._asked(plan),
                                         room.fact_sheet(plan)[0], before, after, flags)
        out["flags"] = out["judged"].pop("flags")
    return out


def read_table(results: list) -> dict:
    """What the read found, what became of it, and what it left behind."""
    import collections

    read = [r for r in results if not r.get("error")]
    judged = [r for r in read if r.get("judged") and not r["judged"]["failed"]]
    flags = [f for r in judged for f in r["flags"] if "weight" in f]
    real = [f for f in flags if f["weight"] != "none"]
    false = [f for f in flags if f["weight"] == "none"]
    said = [r["read"]["flagged"] for r in read]
    new = collections.Counter(x["weight"] for r in judged for x in r["judged"]["found"]
                              if r["after"][x["sentence"] - 1] not in r["sentences"])
    old = collections.Counter(x["weight"] for r in judged for x in r["judged"]["found"]
                              if r["after"][x["sentence"] - 1] in r["sentences"])
    return {
        "scripts": len(read), "failed": len(results) - len(read), "judged": len(judged),
        "outcomes": dict(collections.Counter(r["read"]["outcome"] for r in read)),
        "flags": sum(f["verdict"] == "unsupported" for x in said for f in x),
        "unsure": sum(f["verdict"] == "unsure" for x in said for f in x),
        "ruled": {w: sum(f["weight"] == w for f in flags) for w in VERDICTS},
        "mistakes put right": sum(f["after"] == "right" for f in real),
        "mistakes still wrong": sum(f["after"] == "wrong" for f in real),
        "serious ones still wrong": sum(f["after"] == "wrong" and f["weight"] == "serious"
                                        for f in real),
        "false alarms left wrong": sum(f["after"] == "wrong" for f in false),
        "something true lost": sum(bool(f["lost"]) for f in flags),
        "mistakes in rewritten sentences": dict(new),
        "mistakes in sentences it left alone": dict(old),
        "sentences left out": sum(int(r["read"].get("left_out") or 0) for r in read),
        "seconds": sorted(r["check"]["seconds"] for r in read),
        "dollars": {"writing": sum(r["dollars"] for r in results),
                    "the read": sum((r.get("check") or {}).get("dollars", 0) for r in results),
                    "judge": sum((r.get("judged") or {}).get("dollars", 0) for r in results)}}
