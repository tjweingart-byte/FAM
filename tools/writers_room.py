"""The writers' room, as a trial (audio quality plan, section 4; PROBLEMS.md §982).

Not production code: nothing in the app imports it, and it changes no
listener's episode. `tools/editor_eval.py --room` runs it and grades it.

Every question is written three ways, for a myFAM tile written ahead of the
tap - the content-driven, structured script an edition writes:

* `today` - the length planner, the writer, and the one rewrite code asks for
  when a limit is broken (`settle_length`). What a listener gets now.
* `today_notes` - **the same script**, then two editors read it: one for the
  ear, one for the facts. Neither rewrites. If either says a note must be
  fixed, the same writer revises from the notes; if none does, the script
  is `today`'s, word for word, and is not graded twice.
* `room` - three pitches from the numbered packets, one picked, the script
  written from it, then the same two editors.

So `today_notes` against `today` is what the editors buy, and `room` against
`today_notes` is what the pitches buy.

The editors' answers are lines of text, read in code: a note that names no
real sentence is dropped, and only `BLOCKER` starts a rewrite. A rewrite is
kept only when it is whole and breaks no more limits than the script it
replaces. A body sentence the fact checker still cannot trace after the
rewrite is dropped, never the opening or the close.

**Left out of the plan's version, because FAM decided otherwise:** the road
map line (E8, `rule:speak-from-inside`), a close that looks forward (E10,
`rule:endings-do-not-tease`), and withholding an episode (D6). The limit of
three figures (E5) is undecided (D7), so it is not a note. A producer's memory
of the last three episodes is not tried: these questions have none.

Were it adopted, its calls would go through `agents/models.py` with rule books
the owner signs (`rule:agent-model-layer`); here they are the tool's own.
"""
from __future__ import annotations

import asyncio
import copy
import dataclasses
import re
import time

#: The arms, in the order each is built from the one before.
ARMS = ("today", "today_notes", "room")
KIND = "myfam"
#: Sentences a source may have on the fact sheet. Shakespeare's 12 is to keep
#: his reading short; a checker shown 12 of 30 would call the rest invented.
SHEET_SENTENCES = 40
TIMEOUT = 90
#: Rewrites asked for before the script stands as it was: the plan allows two
#: for anything written ahead of time. The second is told what the first broke.
REWRITES = 2
PARTS = {"LEDE": "lede", "NUT": "nut_graf", "BODY": "body", "CLOSE": "close"}

_REF = re.compile(r"\b([PA]\d{1,2}\.\d{1,2})\b")
_NOTE = re.compile(r"^\W*(BLOCKER|SUGGEST)\s*\|\s*(LEDE|NUT|BODY|CLOSE)\s*:\s*(\d+)\s*\|"
                   r"\s*([^|]*?)\s*\|\s*([^|]+?)\s*$", re.I)
_FIELD = re.compile(r"^\W*(ANGLE|WHY NOW|LEDE|KEY NUMBER|BEATS|CUT)\W*?:\W*(.*)$", re.I)

HOUSE = """FAM episodes are about ninety seconds, heard once by somebody who cannot go back. The lede says what happened, in particulars. The nut graf says why it matters now. The body is a chain - because, but, so - and every sentence adds something new. The close is the last concrete detail, or a next step already scheduled, and then it stops. An episode never announces its own structure, never says what it is about to cover, never recaps, never teases, never predicts, never ends on a question, and never talks about its sources or what it was not given."""

PITCH = HOUSE + """

You are the producer. From the numbered fact sheet, pitch three different stories that would answer what the listener asked. Different means a different angle on the news, not the same angle in other words. Each must answer the question fully; a pitch that keeps the answer back is not a pitch. Use only what the sheet holds, and give the number of every sentence you lean on. `P` sentences are what is happening now; `A` sentences are history, true on their date and never how things stand today.

Reply with the three pitches in exactly this form and nothing else:

[PITCH 1]
ANGLE: one sentence - what is the story, for this listener?
WHY NOW: what has just changed (P2.1)
LEDE: the opening sentence you propose
KEY NUMBER: the one figure worth saying (P1.3)
BEATS: first beat (P1.2) / second beat (P2.4) / third beat (A1.1)
CUT: what you left out, and why"""

PICK = HOUSE + """

You run the show. A producer has pitched three stories for one episode. Pick one, judging in this order: it is the newest real change; the stake for this listener is the clearest; it can be told whole in the words allowed. If the question asks for something, a pitch that does not answer it loses.

Reply with exactly two lines and nothing else:
PICK: the number
SHARPEN: one sentence telling the writer how to make that story clearer, adding no fact"""

EAR = HOUSE + """

You are the ear editor. You read a script as somebody hearing it once, and you give notes. You never rewrite it. Code has already counted words and sentences, so do not. Do not judge whether facts are true; somebody else is.

What to listen for:
E1 a sentence carrying two ideas, so the first is lost
E3 a sentence nobody would say aloud: passive, stiff, or packed with nouns
E4 the source named after the claim ("..., the company said") instead of before it
E6 a person or term the listener has no reason to know, not explained in a few words; or "he", "they" or "it" that could be two things
E9 a lede that opens on background, or does not say what happened
F1 the question asked is not answered
F2 two sentences side by side with no reason the second follows
F3 a sentence that adds nothing, or says again what was said
F4 a close that recaps, teases, predicts, or is weaker than the sentence before it

BLOCKER only where a listener would be lost, misled, bored enough to leave, or left without the answer. Everything smaller is SUGGEST. Most scripts deserve no more than three notes, and a good one deserves none.

One note to a line, in exactly this form, and nothing else:
BLOCKER | NUT:2 | E4 | the source comes after the claim: put "the Fed says" first
SUGGEST | BODY:3 | F2 | nothing says why this follows: open on the cause
If there is nothing to say, reply PASS."""

FACTS = """You are the fact checker for a short spoken news episode. You are given a numbered fact sheet and a script with its sentences numbered by part. You never rewrite and never judge style.

Go through every sentence of the script. BLOCKER for each of these:
C1 a figure, date, score or price the sheet does not hold, or holds differently
C2 a name, title or role the sheet does not hold, or holds differently
C3 a claim credited to somebody the sheet does not credit it to
C4 something the sheet calls expected, planned, possible or alleged, told as done or proven
C5 something true on an earlier date told as how things stand now, or a "today", "yesterday" or "this week" the dates do not support
C6 a cause or connection the sheet does not state

These are not faults, so give no note: a figure honestly rounded; an attribution shortened; a plain inference anyone would make from the sheet; a long-settled fact of common knowledge used as background (what the Federal Reserve is, when a war began). When you are unsure, look again for the sentence that supports it before you write a note.

One note to a line, in exactly this form, and nothing else:
BLOCKER | BODY:2 | C1 | says 4.1 percent: the sheet has 4.4 (P1.3)
If every sentence holds, reply PASS."""


@dataclasses.dataclass
class Note:
    level: str
    part: str                 # lede, nut_graf, body, close
    n: int                    # the sentence's number in its part, from 1
    rule: str
    text: str
    sentence: str
    editor: str = ""

    def as_dict(self) -> dict:
        return dataclasses.asdict(self)


# ------------------------------------------------------------------ the sheet
def beside(plan) -> str:
    """What the writer is given beside the packets - the live state, the
    players' reports, the forecast, a town's findings - in its own words. A
    checker not shown the injury report calls the injury invented."""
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
    numbered as Shakespeare's are, then whatever else the writer was given."""
    from agents import editor

    kept = editor.SENTENCES_PER_SOURCE
    editor.SENTENCES_PER_SOURCE = SHEET_SENTENCES
    try:
        sources = editor.number_packets(plan)
    finally:
        editor.SENTENCES_PER_SOURCE = kept
    now, history = editor.packets_text(sources)
    facts = {f"{s.prefix}.{i}": text for s in sources
             for i, text in enumerate(s.sentences, 1)}
    more = beside(plan)
    return ("What is happening now:\n" + (now or "(nothing)")
            + "\n\nHistory, true on its date:\n" + (history or "(nothing)")
            + ("\n\nAlso on the sheet, unnumbered and as good as the rest:\n" + more
               if more else "")), facts


def script_parts(notes, sentences: list) -> dict:
    """The spoken sentences by part, from the structured reader. `{}` when the
    writer did not answer in sections: there is nothing to number."""
    stream = getattr(notes, "structured_stream", None)
    if stream is None or getattr(stream, "mode", "") == "prose":
        return {}
    import structured_script

    said = {" ".join(str(s).split()) for s in sentences}
    parts = {name: list(stream.sections[name].spoken) for name in ("lede", "nut_graf", "close")}
    parts["body"] = [s for i in stream.kept
                     for s in structured_script.split_sentences(stream.paragraphs[i])]
    # Only what the voice will say: a sentence a guard dropped needs no note.
    # (One a guard reworded is kept out too, rather than numbered wrongly.)
    return {name: [s for s in parts[name] if " ".join(s.split()) in said]
            for name in ("lede", "nut_graf", "body", "close")}


def numbered(parts: dict) -> str:
    return "\n".join(f"[{tag}:{i}] {s}" for tag, name in PARTS.items()
                     for i, s in enumerate(parts.get(name) or [], 1))


# --------------------------------------------------------------- the answers
def read_notes(text: str, parts: dict, editor: str) -> tuple:
    """`(notes, unread lines)`. A note about a sentence that is not there is
    not a note."""
    found, unread = [], 0
    for line in (text or "").splitlines():
        line = line.strip().strip("`")
        if not line or line.upper().strip(" .") == "PASS":
            continue
        match = _NOTE.match(line)
        part = PARTS.get(match.group(2).upper()) if match else None
        n = int(match.group(3)) if match else 0
        held = parts.get(part) or []
        if not match or not 1 <= n <= len(held):
            unread += 1
            continue
        found.append(Note(match.group(1).upper(), part, n, match.group(4).strip()[:12],
                          " ".join(match.group(5).split())[:300], held[n - 1], editor))
    return found, unread


def read_pitches(text: str, facts: dict) -> list:
    """The producer's pitches. One with no angle, no opening or no beat that
    rests on the sheet is dropped."""
    out = []
    for chunk in re.split(r"(?im)^\W*PITCH\s+\d+\W*$", text or "")[1:]:
        pitch: dict = {}
        key = ""
        for line in chunk.splitlines():
            match = _FIELD.match(line)
            if match:
                key = match.group(1).upper()
                pitch[key] = match.group(2).strip()
            elif key and line.strip():
                pitch[key] += (" / " if key == "BEATS" else " ") + line.strip(" -*\t")
        beats = []
        for beat in (pitch.get("BEATS") or "").split(" / "):
            refs = [r for r in dict.fromkeys(_REF.findall(beat)) if r in facts]
            words = " ".join(re.sub(r"[(\[]?\b[PA]\d{1,2}\.\d{1,2}\b[)\],;]*", " ", beat).split())
            if refs and words:
                beats.append((words.strip(" ,;()"), refs))
        if pitch.get("ANGLE") and pitch.get("LEDE") and beats:
            out.append({"angle": pitch["ANGLE"], "why_now": pitch.get("WHY NOW", ""),
                        "lede": pitch["LEDE"], "number": pitch.get("KEY NUMBER", ""),
                        "beats": beats, "cut": pitch.get("CUT", "")})
    return out


def _bare(text: str) -> str:
    """A pitch's line without the sheet's numbers, which mean nothing to the
    writer."""
    return " ".join(re.sub(r"\s*[(\[]?\b[PA]\d{1,2}\.\d{1,2}\b(?:\s*,\s*[PA]\d{1,2}\.\d{1,2})*[)\]]?",
                           "", text or "").split())


def pitch_block(pitch: dict, sharpen: str, facts: dict) -> str:
    """The picked pitch as the writer reads it, each beat's evidence in the
    sources' own sentences."""
    lines = ["", "A producer read the sources above and pitched this episode, and it "
             "was picked over two others. Tell this story. The sentences under each "
             "beat are the sources' own: tell them in your own words, never one after "
             "another. A sentence marked history was true on its date, and is never how "
             "things stand now. The opening is a proposal: keep it if it is the best "
             "first sentence, and hold every rule about openings either way.", "<pitch>",
             f"The story: {_bare(pitch['angle'])}"]
    for label, key in (("What has just changed", "why_now"), ("Proposed opening", "lede"),
                       ("The figure worth saying", "number")):
        if _bare(pitch[key]):
            lines.append(f"{label}: {_bare(pitch[key])}")
    if sharpen:
        lines.append(f"Make it clearer: {_bare(sharpen)}")
    for i, (words, refs) in enumerate(pitch["beats"], 1):
        lines.append(f"Beat {i}: {words}")
        lines += [f"- {'(history) ' if r.startswith('A') else ''}{facts[r]}" for r in refs[:6]]
    lines.append("</pitch>")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ the calls
async def ask(client, notes, log: list, stage: str, system: str, content: str,
              max_tokens: int = 3000) -> str:
    """One call to the small model. "" when it fails, and the log says so."""
    import metering
    from config import SMALL_MODEL

    began = time.perf_counter()
    row = {"stage": stage, "ok": False}
    log.append(row)
    try:
        message = await asyncio.wait_for(client.messages.create(
            model=SMALL_MODEL, max_tokens=max_tokens, system=system,
            output_config={"effort": "medium"},
            messages=[{"role": "user", "content": content}]), timeout=TIMEOUT)
        metering.fold_call(notes, SMALL_MODEL, getattr(message, "usage", None))
        text = "".join(getattr(b, "text", "") or "" for b in (message.content or [])
                       if getattr(b, "type", "") == "text")
        row["ok"] = bool(text.strip()) and getattr(message, "stop_reason", "") != "max_tokens"
        row["why"] = "" if row["ok"] else f"stopped: {getattr(message, 'stop_reason', '')}"
        return text if row["ok"] else ""
    except Exception as exc:  # noqa: BLE001 - a stage never costs the script
        row["why"] = f"{type(exc).__name__}: {exc}"[:200]
        return ""
    finally:
        row["seconds"] = round(time.perf_counter() - began, 1)


def _asked(plan) -> str:
    import listener_clock

    return f"The listener asked: {plan.query}\nIt is {listener_clock.now_line()}.\n"


async def pitch(client, plan, notes, log: list):
    """The plan with the picked pitch in front of the writer, in the place the
    length planner's points were. The plan unchanged when there was none."""
    import episode_length as L

    sheet, facts = fact_sheet(plan)
    if not facts:
        log.append({"stage": "pitch", "ok": False, "why": "an empty sheet"})
        return plan
    words = L.structure(KIND).target_words
    ask_for = _asked(plan) + f"The whole episode is about {words} words.\n"
    said = await ask(client, notes, log, "pitch", PITCH, ask_for
                     + f"\n<facts>\n{sheet}\n</facts>", max_tokens=5000)
    pitches = read_pitches(said, facts)
    log[-1]["pitches"] = len(pitches)
    if not pitches:
        return plan
    chosen, sharpen = 0, ""
    if len(pitches) > 1:
        shown = "\n\n".join(
            f"[PITCH {i}]\nANGLE: {_bare(p['angle'])}\nWHY NOW: {_bare(p['why_now'])}\n"
            f"LEDE: {_bare(p['lede'])}\nKEY NUMBER: {_bare(p['number'])}\nBEATS: "
            + " / ".join(b for b, _ in p["beats"]) for i, p in enumerate(pitches, 1))
        said = await ask(client, notes, log, "pick", PICK, ask_for + "\n" + shown)
        match = re.search(r"PICK\W*(\d)", said, re.I)
        if match and 1 <= int(match.group(1)) <= len(pitches):
            chosen = int(match.group(1)) - 1
        else:
            log[-1].update(ok=False, why=log[-1].get("why") or "no pick read: the first was used")
        match = re.search(r"^\W*SHARPEN\W*?:\W*(.+)$", said, re.I | re.M)
        sharpen = match.group(1).strip() if match else ""
    log[-1]["chosen"] = chosen + 1
    log[-1]["angle"] = _bare(pitches[chosen]["angle"])
    # The planner's points go: two plans in front of one writer is neither.
    lp = plan.length_plan
    if lp is not None:
        lp = dataclasses.replace(lp, selected=[], angle="")
    return dataclasses.replace(plan, length_plan=lp,
                               editor_outline=pitch_block(pitches[chosen], sharpen, facts))


async def check_facts(client, plan, notes, parts: dict, log: list, stage: str) -> list:
    sheet, _ = fact_sheet(plan)
    said = await ask(client, notes, log, stage, FACTS, _asked(plan)
                     + f"\n<facts>\n{sheet}\n</facts>\n\n<script>\n{numbered(parts)}\n</script>")
    found, log[-1]["unread"] = read_notes(said, parts, "facts")
    return found


async def check_ear(client, plan, notes, parts: dict, log: list) -> list:
    said = await ask(client, notes, log, "ear", EAR, _asked(plan)
                     + f"\n<script>\n{numbered(parts)}\n</script>")
    found, log[-1]["unread"] = read_notes(said, parts, "ear")
    return found


async def revise(generator, plan, notes, sentences: list, stream, found: list,
                 log: list, before: list = ()) -> tuple:
    """The writer's one rewrite from the notes, read by a fresh structured
    reader so every guard runs on it again. `(sentences, stream)` or `([], None)`.

    `ScriptGenerator._structured_revision` with room to think: that one asks for
    2,000 tokens, and on the first five questions half of the rewrites from
    notes came back cut off (§982)."""
    import json

    import script_generator as sg
    from config import SMALL_MODEL

    limit = stream.s.max_sentence_words
    credit = str(sentences[-1]) if "powered by Tiingo" in str(sentences[-1]) else ""
    source = getattr(notes, "length_source_plan", None) or plan
    content = (
        "You wrote this FAM episode as a JSON object:\n<script>\n"
        + json.dumps(stream.as_json(), ensure_ascii=False, indent=1)
        + "\n</script>\n\nThe material it was written from:\n<material>\n"
        + "\n\n".join(x for x in (beside(plan), source.evidence_digest or source.evidence) if x)[:30000]
        + "\n</material>\n\n" + revision_ask(found)
        + f"\n\nNo sentence may pass {limit} words: where a note needs more said, say it in a "
        "second short sentence and cut something that matters less. "
        + (("Your last rewrite was thrown away because it broke these: " + " ".join(before))
           if before else "")
        + "\n\nReply with the revised JSON object alone, the same six fields in the same "
        "order: no notes, no markers, nothing after it. Never add anything that is not in "
        "the material.")
    model, _ = sg.writer_for(notes)
    row = {"stage": "revise", "ok": False}
    log.append(row)
    began = time.perf_counter()
    try:
        message = await asyncio.wait_for(generator.client.messages.create(
            model=model or SMALL_MODEL, max_tokens=8000, system=sg.writer_system(True),
            output_config={"effort": "medium"},
            messages=[{"role": "user", "content": content}]), timeout=TIMEOUT)
        notes.usage.add_model_call(model, getattr(message, "usage", None))
    except Exception as exc:  # noqa: BLE001 - the script stands
        row["why"] = f"{type(exc).__name__}: {exc}"[:200]
        return [], None
    finally:
        row["seconds"] = round(time.perf_counter() - began, 1)
    row["stop"] = str(getattr(message, "stop_reason", ""))
    text = "".join(getattr(b, "text", "") or "" for b in (message.content or [])
                   if getattr(b, "type", "") == "text")
    reader = sg._ScriptReader(source, None)
    out = list(reader.feed(text)) + list(reader.finish())
    if reader.structured is None or reader.structured.mode == "prose" or not out:
        row["why"] = "the rewrite was not in sections"
        return [], None
    if credit and "powered by Tiingo" not in str(out[-1]):
        out.append(credit)
    return out, reader.structured


def revision_ask(found: list) -> str:
    """The notes as the writer's revision reads them: what must be fixed,
    then what may be, then how."""
    names = {"lede": "lede", "nut_graf": "nut graf", "body": "body", "close": "close"}
    lines = [f'- {"Must fix" if n.level == "BLOCKER" else "If it helps"}, {names[n.part]}, '
             f'"{n.sentence[:160]}": {n.text}'
             for n in sorted(found, key=lambda n: n.level != "BLOCKER")]
    return ("\n".join(lines) + "\n\nThese are two editors' notes on the script. Fix every "
            "one marked must fix. If the material does not support a claim, take the claim "
            "out or say what the material does say; never replace it with another guess. "
            "Never answer a note by adding a sentence that says less than the one it "
            "replaces, and stay inside every limit you were given. Keep every sentence the "
            "notes do not touch, word for word.")


def drop_body(sentences: list, parts: dict, found: list) -> tuple:
    """`(sentences, dropped)` without the body sentences the fact checker still
    cannot trace. The opening, the nut graf and the close always stay."""
    bad = {" ".join(n.sentence.split()) for n in found
           if n.level == "BLOCKER" and n.part == "body"}
    kept = [s for s in sentences if " ".join(str(s).split()) not in bad]
    return kept, len(sentences) - len(kept)


async def notes_round(generator, plan, notes, sentences: list) -> tuple:
    """The two editors, one rewrite, and the last check. `(sentences, record)`;
    the sentences are the ones handed in when nothing had to change."""
    record: dict = {"calls": [], "notes": [], "revised": False, "dropped": 0}
    log = record["calls"]
    parts = script_parts(notes, sentences)
    if not parts or not parts["lede"]:
        record["skipped"] = "the script has no sections to number"
        return sentences, record
    ear, facts = await asyncio.gather(
        check_ear(generator.client, plan, notes, parts, log_a := []),
        check_facts(generator.client, plan, notes, parts, log_b := [], "facts"))
    log += log_a + log_b
    found = facts + ear
    record["notes"] = [n.as_dict() for n in found]
    if not any(n.level == "BLOCKER" for n in found):
        return sentences, record
    stream = notes.structured_stream
    broke: list = []
    for _ in range(REWRITES):
        revised, again = await revise(generator, plan, notes, sentences, stream, found, log, broke)
        if again is None:
            continue
        after = again.violations()
        if not again.sections["lede"].spoken or not again.sections["close"].spoken:
            log[-1]["why"] = "the rewrite was not whole"
            broke = after
        elif len(after) > len(stream.violations()):
            log[-1]["why"] = "the rewrite broke more limits: " + " ".join(after)[:300]
            broke = after
        else:
            log[-1]["ok"] = True
            sentences, notes.structured_stream = revised, again
            record["revised"] = True
            parts = script_parts(notes, sentences)
            facts = await check_facts(generator.client, plan, notes, parts, log, "facts again")
            record["left"] = [n.as_dict() for n in facts if n.level == "BLOCKER"]
            break
    # What still cannot be traced leaves the body, whichever script stands.
    sentences, record["dropped"] = drop_body(sentences, parts, facts)
    return sentences, record


# -------------------------------------------------------------- the three arms
async def draft(generator, plan, notes) -> list:
    """A script as an edition writes it, its one code-asked rewrite included."""
    from script_generator import settle_length

    sentences = [s async for s in generator.stream_prepared(plan, notes)]
    return await settle_length(generator, plan, notes, sentences)


def _spent(notes) -> float:
    import metering

    return float(metering.price_of(notes.usage).total)


async def write(generator, prepared) -> dict:
    """`{arm: {sentences, dollars, seconds, plan, ...}}` for one question, from
    the one prepared plan. An arm that failed has an `error` instead."""
    import episode_length as L
    from script_generator import ScriptNotes

    def fresh() -> "ScriptNotes":
        notes = ScriptNotes()
        notes.ahead = notes.edition = True
        return notes

    planning = fresh()
    began = time.perf_counter()
    plan = dataclasses.replace(L.apply_mode(prepared, KIND), length_plan=None)
    plan = await generator._with_length(plan, planning)
    planned, plan_cost = time.perf_counter() - began, _spent(planning)
    out: dict = {}

    def with_plan() -> "ScriptNotes":
        """Notes as they stand once the planner is done, its cost in them."""
        notes = fresh()
        notes.length = copy.deepcopy(planning.length)
        notes.length_plan, notes.length_source_plan = planning.length_plan, planning.length_source_plan
        return notes

    def kept(arm: str, sentences, notes, written_from, began, record=None) -> None:
        out[arm] = {"sentences": [str(s) for s in sentences], "plan": written_from,
                    "dollars": round(plan_cost + _spent(notes), 5),
                    "seconds": round(planned + time.perf_counter() - began, 1),
                    "room": record}

    async def as_today() -> None:
        notes, began = with_plan(), time.perf_counter()
        sentences = await draft(generator, plan, notes)
        kept("today", sentences, notes, plan, began)
        after, record = await notes_round(generator, plan, notes, sentences)
        kept("today_notes", after, notes, plan, began, record)
        out["today_notes"]["unchanged"] = after == sentences

    async def as_room() -> None:
        notes, began, log = with_plan(), time.perf_counter(), []
        pitched = await pitch(generator.client, plan, notes, log)
        sentences = await draft(generator, pitched, notes)
        after, record = await notes_round(generator, pitched, notes, sentences)
        record["calls"] = log + record["calls"]
        record["pitched"] = pitched is not plan
        kept("room", after, notes, plan, began, record)
        out["room"]["before_notes"] = [str(s) for s in sentences]

    for arms, done in zip((("today", "today_notes"), ("room",)),
                          await asyncio.gather(as_today(), as_room(), return_exceptions=True)):
        if isinstance(done, BaseException):
            for arm in arms:
                out.setdefault(arm, {"error": f"{type(done).__name__}: {done}"[:300]})
    return out
