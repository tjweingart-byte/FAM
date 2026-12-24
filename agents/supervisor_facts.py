"""Mclovin reads the finished script against the packets (PROBLEMS.md §990).

**Off by default.** It runs only when all of these hold, and
otherwise nothing here is asked and the script is the same list:

* `SUPERVISOR_FACT_CHECK=1`, under `AGENTS=1` and `SUPERVISOR=1`, and
  Netenyahu lets Mclovin work on the episode;
* **the rule book the owner signed allows it** (`allowed`): v3 said "no model
  reads the whole script"; v4, signed 2026-12-23 (§991), carries `CLAUSE`.
  Under a book without it the switch does nothing, and `/api/health` says so;
* the script was written ahead of the tap, in sections. Never on searchFAM:
  the read takes seconds, and there they would be in front of the first word.

**Why it exists** (§989): his code checks ask whether a number, a quote or a
"first" is in the packets. A true number in a false sentence passes them -
"they finish the season at 4-10" with games still to play. Over 50 scripts the
trial's reader found four serious mistakes in the 20 of its flags that were
judged, he found none, and six of the 20 were false alarms.

**What it does** (`ScriptGenerator._settle_facts`): one call reads the script,
its sentences numbered by part, against the packets; the writer - never this -
rewrites once from what it found, with one more try when the rewrite breaks a
limit; the rewrite is read once more; a body sentence still unsupported is left
out ("never" 4). The opening, the nut graf and the close are never left out. At
most two reads an episode. A read that fails leaves the script as written.

The sheet and the numbering are the trial's own, which reads them from here.
"""
from __future__ import annotations

import collections
import logging
import re
import threading
from dataclasses import dataclass
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict

log = logging.getLogger("fam.agents")

#: What the signed `mclovin.md` must say before this may run, spacing aside.
CLAUSE = "you may read the finished script once, whole, against the packets"
#: Rewrites asked for before the script stands as it was: the second is told
#: which limits the first broke (§988: half of the first ones broke one).
REWRITES = 2
#: The rewrite's room. The limits' own revision asks for 2,000 tokens, and
#: half of the rewrites from notes came back cut off at that (§988).
REWRITE_TOKENS = 8000
REWRITE_SECONDS = 90
PARTS = (("LEDE", "lede"), ("NUT", "nut_graf"), ("BODY", "body"), ("CLOSE", "close"))

SINCE_BOOT: "collections.Counter[str]" = collections.Counter()
_LOCK = threading.Lock()


def count(kind: str, n: int = 1) -> None:
    with _LOCK:
        SINCE_BOOT[kind] += n


# --------------------------------------------------------------- may it run
def allowed() -> str:
    """"" when the signed rule book lets a model read a whole script, or why
    not. The lock is asked, so an unsigned edit to the book opens nothing."""
    from agents import rulebooks

    lock = rulebooks.check("mclovin.md")
    if not lock.ok:
        return lock.reason
    if CLAUSE not in " ".join(lock.text.split()).lower():
        return ("the signed mclovin.md does not allow a model to read a whole script: "
                "only the owner can sign one that does")
    return ""


def switched_on() -> bool:
    from config import settings

    return bool(getattr(settings, "supervisor_fact_check", False))


# ------------------------------------------------------------------ the sheet
def beside(plan) -> str:
    """What the writer is given beside the packets - the live state, the
    players' reports, the forecast, a town's findings - in its own words. A
    checker not shown the injury report calls the injury invented (§988)."""
    parts = []
    for name in ("live", "players", "forecast"):
        try:
            value = getattr(plan, name, None)
            parts.append(value.as_prompt_block().strip() if value is not None else "")
        except Exception:  # noqa: BLE001 - one block is not the sheet
            pass
    try:
        from script_generator import build_local_block

        parts.append(build_local_block(plan).strip())
    except Exception:  # noqa: BLE001
        pass
    return "\n\n".join(p for p in parts if p)


def fact_sheet(plan) -> tuple:
    """`(text, {number: sentence})`: the two packets and the live state,
    numbered as Shakespeare's are but whole, then whatever else the writer was
    given. Cut to forty sentences a source, and without the page dumps he is
    spared, it called a club's real transactions invented (§992)."""
    from agents import editor

    sources = editor.number_packets(plan, whole=True)
    now, history = editor.packets_text(sources)
    facts = {f"{s.prefix}.{i}": text for s in sources
             for i, text in enumerate(s.sentences, 1)}
    more = beside(plan)
    return ("What is happening now:\n" + (now or "(nothing)")
            + "\n\nHistory, true on its date:\n" + (history or "(nothing)")
            + ("\n\nAlso on the sheet, unnumbered and as good as the rest:\n" + more
               if more else "")), facts


# ----------------------------------------------------------------- the script
@dataclass(frozen=True)
class Line:
    """One spoken sentence: where it sits in the list, and in the script."""

    at: int                   # its index in the episode's sentences
    part: str                 # lede, nut_graf, body, close
    paragraph: int            # the body paragraph it is in, else 0
    text: str


def _plain(text) -> str:
    return " ".join(str(text).split())


def lines(stream, sentences: list) -> list:
    """The spoken sentences by part, in order. `[]` for a script that was not
    written in sections. One a guard or Mclovin's rewrite reworded takes the
    place of the sentence it stands for; Tiingo's credit, said by code, has
    none."""
    import structured_script

    if stream is None or getattr(stream, "mode", "") == "prose":
        return []
    written = [("lede", 0, s) for s in stream.sections["lede"].spoken]
    written += [("nut_graf", 0, s) for s in stream.sections["nut_graf"].spoken]
    written += [("body", i, s) for i in stream.kept
                for s in structured_script.split_sentences(stream.paragraphs[i])]
    written += [("close", 0, s) for s in stream.sections["close"].spoken]
    texts = [_plain(w[2]) for w in written]
    out, at = [], 0
    for index, sentence in enumerate(sentences):
        text = _plain(sentence)
        if not written or not text or "powered by Tiingo" in text:
            continue
        try:
            at = texts.index(text, at)
        except ValueError:
            at = min(at, len(written) - 1)
        part, paragraph, _ = written[at]
        out.append(Line(index, part, paragraph, text))
        at += 1
    return out


def by_part(said: list) -> dict:
    """`{part: [Line]}`, every part there."""
    return {name: [x for x in said if x.part == name] for _tag, name in PARTS}


def numbered(parts: dict) -> str:
    """The script as it is read: `[NUT:2] sentence`. A part holds `Line`s or
    plain sentences."""
    return "\n".join(f"[{tag}:{i}] {getattr(s, 'text', s)}" for tag, name in PARTS
                     for i, s in enumerate(parts.get(name) or [], 1))


def as_said(stream, said: list):
    """`stream` holding only what the listener would hear, so a rewrite never
    starts from a sentence a guard dropped."""
    parts = by_part(said)
    paragraphs = [" ".join(x.text for x in parts["body"] if x.paragraph == i)
                  for i in sorted({x.paragraph for x in parts["body"]})]
    return stream.holding({n: " ".join(x.text for x in parts[n])
                           for n in ("lede", "nut_graf", "close")}, paragraphs)


# ------------------------------------------------------------------- the read
INSTRUCTIONS = """Read one finished script for a short spoken news episode, whole, against the numbered fact sheet it was written from. The script's sentences are numbered by part. You never rewrite and never judge style.

Go through every sentence. It is `unsupported` when it holds one of these:
C1 a figure, date, score or price the sheet does not hold, or holds differently
C2 a name, title or role the sheet does not hold, or holds differently
C3 a claim credited to somebody the sheet does not credit it to
C4 something the sheet calls expected, planned, possible or alleged, told as done or proven
C5 something true on an earlier date told as how things stand now, or a "today", "yesterday" or "this week" the dates do not support
C6 a cause or connection the sheet does not state

These are not faults, so give no note: a figure honestly rounded; an attribution shortened; a plain inference anyone would make from the sheet; a long-settled fact of common knowledge used as background (what the Federal Reserve is, when a war began). When you think a sentence is at fault, look again for the one that supports it before you write a note. Still not certain: `unsure`.

Give one note to a sentence at fault, with its part, its number in that part, and what is wrong in one short sentence, naming what the sheet says instead. Give no note for a sentence that holds. No notes at all is a good answer."""


class FactNote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    part: Literal["LEDE", "NUT", "BODY", "CLOSE"]
    #: The sentence's number in its part, from 1.
    sentence: int
    fault: Literal["C1", "C2", "C3", "C4", "C5", "C6"]
    verdict: Literal["unsupported", "unsure"]
    why: str


class FactNotes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notes: list[FactNote]


async def read(plan, said: list, notes=None) -> Optional[list]:
    """`[(Line, FactNote)]`, or None when the read did not finish - then the
    script stands. A note on a sentence that is not there is not a note. Never
    raises."""
    try:
        import listener_clock
        from agents import models
        from config import settings

        sheet, facts = fact_sheet(plan)
        if not facts:
            return None
        parts = by_part(said)
        result = await models.ask(models.AgentRequest(
            agent="supervisor", task="check the script", switch_setting="supervisor",
            model_setting="supervisor_model", rule_book="mclovin.md", schema=FactNotes,
            instructions=INSTRUCTIONS,
            material=(("request", f"{plan.query}\nIt is {listener_clock.now_line()}."),
                      ("evidence", sheet), ("script", numbered(parts))),
            timeout=float(settings.supervisor_facts_timeout_seconds),
            max_tokens=int(settings.supervisor_facts_max_tokens), effort="medium",
            surface="ahead"), notes=notes)
        if not result.ok:
            log.warning("Mclovin's read of %r did not finish: %s %s", plan.query,
                        result.status, result.reason)
            return None
        names, found = dict(PARTS), {}
        for note in result.value.notes:
            held = parts[names[note.part]]
            if not 1 <= note.sentence <= len(held):
                count("note_on_nothing")
                continue
            line = held[note.sentence - 1]
            kept = found.get(line.at)
            if kept is None or (kept[1].verdict == "unsure" and note.verdict != "unsure"):
                found[line.at] = (line, note)
        return [found[at] for at in sorted(found)]
    except Exception:  # noqa: BLE001 - a read never costs an episode
        log.warning("Mclovin's read of the script failed", exc_info=True)
        return None


def ask_for(found: list, limit: int, broke: list = ()) -> str:
    """What the writer's one rewrite is asked: each note, then how."""
    names = {"lede": "lede", "nut_graf": "nut graf", "body": "body", "close": "close"}
    return ("\n".join(f'- {names[line.part]}, "{line.text}": {" ".join(note.why.split())[:300]}'
                      for line, note in found)
            + "\n\nThe material does not support those sentences. Say what the material does "
            "say, or take the claim out; never replace it with another guess, and never "
            "with a sentence that says less. Stay inside every limit you were given: no "
            f"sentence may pass {limit} words, so where a fix needs more said, use a second "
            "short sentence and cut something that matters less. Keep every other sentence "
            "word for word."
            + ("\n\nYour last rewrite was thrown away because it broke these: "
               + " ".join(broke)[:1200] if broke else ""))


#: A sentence that says nothing without the one before it: "The government
#: wants to take his place in that case" once the case is gone (§992).
_LEANS = re.compile(r"^(?:it|its|he|his|she|her|they|their|that|this|these|those|both)\b"
                    r"|\b(?:in|of|to|from|for|on|at|with|by|after|before) (?:that|this|these|those) "
                    r"[a-z]", re.I)


def leave_out(sentences: list, found: list, said: list = ()) -> tuple:
    """`(sentences, how many went)`: the unsupported body sentences left out,
    each with any after it in its paragraph (`said`) that leans on it. The
    opening, the nut graf and the close stay."""
    gone = {line.at for line, _note in found if line.part == "body"}
    for line, after in zip(said, said[1:]):
        if (line.at in gone and after.part == "body" and after.paragraph == line.paragraph
                and _LEANS.search(after.text)):
            gone.add(after.at)
    from script_generator import SectionStart, starts_section

    kept, opens = [], False
    for i, sentence in enumerate(sentences):
        opens = opens or starts_section(sentence)
        if i in gone:
            continue
        # One left out that opened a section hands that on, so its pause stays.
        kept.append(SectionStart(sentence) if opens else sentence)
        opens = False
    return kept, len(sentences) - len(kept)


def report() -> dict:
    """For `/api/health`: the switch, whether the rule book allows it, and
    what it did since boot. Never raises."""
    try:
        why = allowed()
    except Exception as exc:  # noqa: BLE001
        why = f"could not ask the lock: {type(exc).__name__}"
    with _LOCK:
        return {"switch": switched_on(), "allowed": not why, "why_not": why,
                "since_boot": dict(SINCE_BOOT)}


def reset() -> None:
    with _LOCK:
        SINCE_BOOT.clear()
