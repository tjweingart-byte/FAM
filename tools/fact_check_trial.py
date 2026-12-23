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


async def judge(client, asked: str, sheet: str, sentences: list, flags: list) -> dict:
    """`{found, flags (each ruled on), dollars, model, failed}`."""
    import metering
    from config import settings

    model, spent = settings.quality_grader_model, 0.0
    script = "\n".join(f"{i}. {s}" for i, s in enumerate(sentences, 1))
    talk = [{"role": "user", "content": [
        {"type": "text", "text": f"{asked}\n<facts>\n{sheet}\n</facts>\n\n<script>\n{script}\n</script>",
         "cache_control": {"type": "ephemeral"}}, {"type": "text", "text": FIRST}]}]
    out = {"model": model, "found": [], "flags": flags, "dollars": 0.0, "failed": ""}

    async def turn(key: str, top: int) -> list:
        nonlocal spent
        answer = await client.messages.create(
            model=model, max_tokens=8000, system=JUDGE, messages=talk,
            output_config={"effort": settings.quality_grader_effort,
                           "format": {"type": "json_schema", "schema": _schema(key)}})
        usage = metering.Usage()
        usage.add_model_call(model, getattr(answer, "usage", None))
        spent += float(metering.price_of(usage).total)
        talk.append({"role": "assistant", "content": answer.content})
        if getattr(answer, "stop_reason", "") != "end_turn":
            raise ValueError(f"stopped: {getattr(answer, 'stop_reason', '')}")
        text = "".join(getattr(b, "text", "") or "" for b in answer.content
                       if getattr(b, "type", "") == "text")
        return _read(text, key, top)

    try:
        out["found"] = [r for r in await turn("sentence", len(sentences)) if r["weight"] != "none"]
        ordered = sorted(flags, key=lambda f: (f["n"], f["why"]))
        talk.append({"role": "user", "content": SECOND + "\n".join(
            f"Objection {i}, to sentence {f['n']} (\"{sentences[f['n'] - 1]}\"): {f['why']}"
            for i, f in enumerate(ordered, 1))})
        ruled = {r["objection"]: r for r in await turn("objection", len(ordered))}
        out["flags"] = [{**f, **({"weight": ruled[i]["weight"], "reason": ruled[i]["reason"]}
                                 if i in ruled else {})} for i, f in enumerate(ordered, 1)]
    except Exception as exc:  # noqa: BLE001 - one script is not the trial
        out["failed"] = f"{type(exc).__name__}: {exc}"[:300]
    out["dollars"] = round(spent, 5)
    return out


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


async def run(generator, frozen: list, room, at_once: int, ceiling: float, keep) -> None:
    """Every `(slug, frozen question)`, several at once; `keep(slug, result)`
    writes each as it lands."""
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
