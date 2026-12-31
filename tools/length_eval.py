"""Content-driven length, judged on real episodes (rule:content-driven-length,
Phase 7). Not production code; spends the owner's key, so it runs from the
"Writing run" workflow on the owner's yes (`[no-api-key]`).

    python tools/length_eval.py                       # the built-in topics
    python tools/length_eval.py --topics my.txt       # "kind|thin|question" lines
    python tools/length_eval.py --only 3              # the first three
    python tools/length_eval.py --skip 5              # all but the first five
    python tools/length_eval.py --arms search --only 1   # one search, 3 lengths + Go Deeper
    python tools/length_eval.py --arms names          # the six hard names
    python tools/length_eval.py --arms all            # browse, search and names
    python tools/length_eval.py --arms ear            # ten episodes, now and for the ear
    python tools/length_eval.py --arms rewrites       # one draft each, rewritten four ways

The search arm (§948) writes each of `SEARCH_TOPICS` as a search at 1, 1.5
and 3 minutes, and after the 1-minute one the Go Deeper its own `<<NEXT:>>`
names, reading it as its parent. The names arm writes `HARD_NAMES`. Both
report the contract's codes, voice and marker residue, whether the close was
said last, and for a hard name whether its SAY line was learned and never
voiced. `--only` and `--skip` count questions in whichever arms run.

The ear arm (§980, voice quality plan, Packet 6) writes each of `EAR_TOPICS`
twice from one retrieval, as today and with `WRITE_FOR_EAR` on, and says which
of the rules code can count each version broke. It is not part of `all`.

For each topic the brief and the evidence are prepared **once**, then the
episode is written twice from that same retrieval: legacy (the fixed minute
and a half) and content-driven (the planner, the budget, the checks and the
one repair). A content-driven thin case may widen retrieval; the report says
when it did. Written to `writing-run/length_eval.md`:

- per topic: both scripts side by side, word counts, estimated seconds, the
  selected and held beats, the assessment, the checks that fired, tokens and
  the time the planning added;
- a summary: whether length varies with the material (thin shorter, rich
  longer - lengths clustered at the target mean the target is still steering
  the writer), padding-phrase hits, floor and ceiling respected or marked
  `insufficient_material`, cost and time against legacy;
- the regression check: searchFAM's and Go Deeper's prompts byte for byte
  against `tests/fixtures/legacy_prompts.json`.

Read or listen to the examples; the numbers are not the point on their own.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import dataclasses
import functools
import json
import re
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

#: (kind, expectation, question). Thin: niche, slow, briefed yesterday. Rich:
#: a big day with several developments. Edit freely; `--topics` overrides.
TOPICS = (
    ("dailyfam", "rich", "What happened in the markets today and why"),
    ("trending", "rich", "The biggest world news story today: what is happening and why it matters"),
    ("myfam", "rich", "What did the Federal Reserve decide this week and what does it mean"),
    ("myfam", "rich", "The NFL's biggest storylines this week"),
    ("dailyfam", "normal", "What's new with the Philadelphia Eagles"),
    ("myfam", "normal", "What's new with Nvidia this week"),
    ("trending", "normal", "What is happening with the Premier League title race"),
    ("startup", "normal", "What is going on with AI regulation this week"),
    ("dailyfam", "normal", "What's new in Formula 1"),
    ("myfam", "thin", "What's new with the Faroe Islands football league"),
    ("dailyfam", "thin", "What's new with competitive Scrabble this week"),
    ("myfam", "thin", "What's new with the Wichita State Shockers baseball team"),
    ("dailyfam", "thin", "What's new with Esperanto"),
    ("push", "normal", "Why is the stock market moving today"),
    ("startup", "thin", "What happened in curling this weekend"),
    # §882: to 28, so the acceptance numbers are read off more than a handful.
    ("myfam", "rich", "What's going on in the NBA this week"),
    ("dailyfam", "normal", "What's new with the Boston Celtics"),
    ("myfam", "normal", "What's new with Tesla this week"),
    ("trending", "rich", "What is happening with the US government budget fight"),
    ("dailyfam", "normal", "What's new with the Dallas Cowboys"),
    ("myfam", "thin", "What's new with the Vermont Green FC"),
    ("startup", "normal", "What is new in space exploration this week"),
    ("push", "rich", "What happened with oil prices today"),
    ("dailyfam", "normal", "What's new in college football this week"),
    ("myfam", "normal", "What's new with Apple this week"),
    ("trending", "normal", "What's happening in the Champions League"),
    ("myfam", "thin", "What's new in competitive chess this week"),
    ("dailyfam", "rich", "What's new with interest rates and mortgages"),
)


#: The search arm (§948, Phase 6): each question written as a search at
#: every length in `SEARCH_MINUTES`, then the Go Deeper its own `<<NEXT:>>`
#: points to, at 1.5 minutes, reading the search's script as its parent.
SEARCH_TOPICS = (
    "Why did the Federal Reserve hold rates this week",
    "How did the Eagles do on Sunday",
    "What is happening with Nvidia stock",
    "Why are egg prices so high",
    "What is going on in the Champions League",
)
SEARCH_MINUTES = (1, 1.5, 3)
GO_DEEPER_MINUTES = 1.5

#: Hard names (§948): each question's name must come back as a learned
#: `<<SAY:>>` line - or need none - and never be voiced as one. (name,
#: question); edit freely.
HARD_NAMES = (
    ("Sélestat", "What's new in Sélestat, France"),
    ("Sagapolutele", "What's the latest on quarterback Sagapolutele"),
    ("Nguyen", "Who is Nguyen in the news this week"),
    ("Draisaitl", "How is Leon Draisaitl playing this season"),
    ("Wojciechowska", "Why is Wojciechowska in the news"),
    ("Khan Younis", "What is happening in Khan Younis"),
)

#: The ear arm (§980): ten episodes a listener would get, seven written ahead
#: and three searched, across sport, money, the world, technology and a
#: question that does not move. (kind, question); edit freely.
EAR_TOPICS = (
    ("dailyfam", "What's new with the Philadelphia Eagles"),
    ("trending", "The biggest world news story today: what is happening and why it matters"),
    ("search", "Why did the Federal Reserve hold rates this week"),
    ("myfam", "What's new with Nvidia this week"),
    ("dailyfam", "What's new in Formula 1"),
    ("search", "how did the Apollo 13 crew get home"),
    ("startup", "What is new in space exploration this week"),
    ("push", "What happened with oil prices today"),
    ("search", "Why are egg prices so high"),
    ("myfam", "What's new with the Boston Celtics"),
)
#: The rules the plan asks to pass on all ten, by its numbers.
EAR_MUST_PASS = (1, 2, 3, 9)

#: The contract's codes that mean the close was not the last thing said.
_CLOSE_CODES = {"close_lost", "close_question", "recap", "unterminated_end"}


def checks(sentences, notes=None, name: str = "") -> dict:
    """What every arm reports of a written script (§948): the contract's
    codes, the voice residue and kept-marker residue (`script_audit`'s own
    checks, not a copy), whether the close was said last, and for a hard
    name whether its SAY line was learned and never voiced."""
    import unicodedata

    if str(Path(__file__).resolve().parent) not in sys.path:
        sys.path.append(str(Path(__file__).resolve().parent))
    import script_audit

    sentences = [str(getattr(s, "sentence", s)) for s in sentences]
    audit = script_audit.audit_script(sentences)
    codes = audit.get("contract") or {}
    out = {"contract": codes,
           "residue": sum(len(v) for v in (audit.get("residue") or {}).values()),
           "voice_residue": len(audit.get("voice_residue") or []),
           "close_last": bool(sentences) and not audit.get("fragment_end")
           and not (_CLOSE_CODES & set(codes))}
    if name:
        def fold(text):
            return "".join(c for c in unicodedata.normalize("NFKD", str(text))
                           if not unicodedata.combining(c)).lower()

        learned = [p for p in (getattr(notes, "pronunciations", None) or ())
                   if any(fold(part) in fold(str(p)) for part in name.split())]
        said = " ".join(sentences)
        out["say"] = {"name": name, "learned": [str(p) for p in learned][:4],
                      "voiced": bool(re.search(r"\bSAY\b|<<|>>", said)),
                      "named": fold(name.split()[-1]) in fold(said)}
    return out


async def search_one(gen, question: str, minutes: float, name: str = "") -> dict:
    """One search episode at `minutes`, as a tap writes it, then (when it
    named a way down) the Go Deeper after it, reading it as its parent."""
    import dataclasses as _dc

    import episode_length as L
    from script_generator import ScriptNotes, plan_episode

    async def write(plan) -> tuple:
        notes = ScriptNotes()
        started = time.monotonic()
        sentences = [s async for s in gen.stream_sentences(plan, notes)]
        return sentences, notes, time.monotonic() - started

    plan = plan_episode(question, minutes)
    said, notes, seconds = await write(plan)
    words = L.count_words(" ".join(str(s) for s in said))
    row = {"arm": "names" if name else "search", "question": question,
           "minutes": minutes, "script": [str(s) for s in said], "words": words,
           "budget_words": plan.word_budget,
           "estimated_sec": L.estimated_seconds(words),
           "target_sec": plan.target_seconds,
           "trimmed_words": ((notes.length or {}).get("structure") or {}).get("trimmed_words", 0),
           "write_seconds": round(seconds, 1),
           **checks(said, notes, name)}
    nxt = str(getattr(notes, "thread", "") or "")
    if nxt and not name and minutes == SEARCH_MINUTES[0]:
        deeper = _dc.replace(plan_episode(nxt, GO_DEEPER_MINUTES, context=question),
                             heard=" ".join(row["script"]))
        d_said, d_notes, d_seconds = await write(deeper)
        d_words = L.count_words(" ".join(str(s) for s in d_said))
        row["go_deeper"] = {"question": nxt, "minutes": GO_DEEPER_MINUTES,
                            "script": [str(s) for s in d_said], "words": d_words,
                            "estimated_sec": L.estimated_seconds(d_words),
                            "target_sec": deeper.target_seconds,
                            "write_seconds": round(d_seconds, 1),
                            **checks(d_said, d_notes)}
    return row


def by_part(sentences):
    """What was spoken as `episode_contract` reads it: its parts from where
    each section starts (§931) - the first the lede, the second the nut graf,
    the last the close. Fewer than three: the parts are not known."""
    import episode_contract
    from script_generator import starts_section

    groups: list = []
    for sentence in sentences:
        if not groups or starts_section(sentence):
            groups.append([])
        groups[-1].append(str(sentence))
    if len(groups) < 3:
        return episode_contract.from_sentences(sentences)
    return episode_contract.Script(lede=groups[0], nut_graf=groups[1],
                                   body=groups[2:-1], close=groups[-1])


@contextlib.contextmanager
def _sections_kept():
    """Where each part starts, kept as the writer hands sentences on
    (`script_generator._gate`): nothing is voiced here, and without it the
    parts, and so the short sentence each needs, could not be checked."""
    import script_generator

    before = script_generator.settings
    script_generator.settings = dataclasses.replace(before, voice_seams=True)
    try:
        yield
    finally:
        script_generator.settings = before


async def ear_one(gen, kind: str, question: str) -> dict:
    """One episode written twice from one retrieval (§980): `now`, without
    the writing for the ear, and `ear`, with it. Neither has §1011's frame."""
    import ear_rules
    import frame_rules

    with frame_rules.using(False):
        return await _both_ways(gen, kind, question, "ear", (
            ("now", lambda: ear_rules.using(False)),
            ("ear", lambda: ear_rules.using(True))))


async def frame_one(gen, kind: str, question: str) -> dict:
    """The same for how it opens and lands (§1011): `now`, as production
    writes it, and `frame`, with `STORY_FRAME` on."""
    import ear_rules
    import frame_rules

    with ear_rules.using(True):
        return await _both_ways(gen, kind, question, "frame", (
            ("now", lambda: frame_rules.using(False)),
            ("frame", lambda: frame_rules.using(True))))


async def beats_one(gen, kind: str, question: str) -> dict:
    """The same for its body (§1036): `now`, as production writes it, and
    `beats`, with `BODY_BEATS` on. Neither has §1011's frame."""
    import beat_rules
    import ear_rules
    import frame_rules

    with ear_rules.using(True), frame_rules.using(False):
        return await _both_ways(gen, kind, question, "beats", (
            ("now", lambda: beat_rules.using(False)),
            ("beats", lambda: beat_rules.using(True))))


#: The rewrites arm (§1012): what the one rewrite may spend, each way.
REWRITE_WAYS = (("today", "As now"), ("edits", "Only the changed sentences"),
                ("low", "Less thinking"), ("wide", "Double the room"))
REWRITE_REPEATS = 2


async def rewrites_one(gen, kind: str, question: str, ways=REWRITE_WAYS,
                       repeats: int = REWRITE_REPEATS) -> dict:
    """One draft, then its one rewrite made each way, `repeats` times (§1012). A draft that broke nothing is reported and not rewritten."""
    import copy

    import ear_rules
    import episode_contract
    import episode_length as L
    import frame_rules
    import prefetch
    import script_edits
    import script_generator as sg
    from config import BROWSE_MINUTES

    shared = sg.ScriptNotes()
    shared.ahead = True
    prepared = await gen.prepare(sg.plan_episode(question, BROWSE_MINUTES), shared)
    prepared = dataclasses.replace(
        prepared, length_mode="content_driven", length_kind=kind,
        structured=L.structured_output(kind), target_seconds=L.valve_seconds(kind))
    prepared = await gen._with_length(prepared, shared)
    rooms = {"low": {"room": {"max_tokens": 6000, "output_config": {"effort": "low"}}},
             "wide": {"room": {"max_tokens": 12000, "output_config": {"effort": "medium"}},
                      "timeout": 120}}

    def fresh() -> "sg.ScriptNotes":
        notes = sg.ScriptNotes()
        notes.ahead = notes.edition = True
        return notes

    with ear_rules.using(True), frame_rules.using(False):
        drafted = fresh()
        said = [s async for s in gen.stream_prepared(prepared, drafted)]
        stream = drafted.structured_stream
        row: dict = {"arm": "rewrites", "kind": kind, "question": question,
                     "prepare_dollars": round(float(prefetch._dollars(shared) or 0.0), 4),
                     "draft_dollars": round(float(prefetch._dollars(drafted) or 0.0), 4),
                     "draft": _numbered(stream), "faults": stream.violations(),
                     "ways": {}}
        if not row["faults"]:
            return row

        async def rewrite(way: str) -> dict:
            notes = fresh()
            notes.structured_stream, notes.length = stream, {}
            notes.length_source_plan = getattr(drafted, "length_source_plan", None)
            notes.written_from = getattr(drafted, "written_from", "")
            mine = copy.copy(gen)
            if way in rooms:
                mine._structured_revision = functools.partial(
                    gen._structured_revision, **rooms[way])
            began = time.monotonic()
            with script_edits.using(way == "edits"):
                out = await mine._settle_structure(prepared, notes, list(said))
            record, after = notes.length, notes.structured_stream
            return {"kept": bool(record.get("revised")), "record": record.get("revision"),
                    "left": after.violations(),
                    "codes": episode_contract.codes(episode_contract.check(
                        after.contract_script(), kind)),
                    "script": _numbered(after), "words": L.count_words(" ".join(out)),
                    "seconds": round(time.monotonic() - began, 1),
                    "dollars": round(float(prefetch._dollars(notes) or 0.0), 5)}

        for _ in range(repeats):
            for (way, _title), got in zip(ways, await asyncio.gather(
                    *(rewrite(w) for w, _t in ways))):
                row["ways"].setdefault(way, []).append(got)
    return row


def _numbered(stream) -> list:
    """`["NUT 2: ..."]`, the script as written, by part."""
    import script_edits

    return [f"{t} {n}: {s}" for t, n, _p, s in script_edits.places(stream.contract_script())]


def _bare(line: str) -> str:
    return line.split(": ", 1)[-1]


def rewrites_report(rows: list) -> list:
    """Each way of rewriting beside the others, then what each one changed."""
    done = [r for r in rows if r.get("ways")]
    ways = [(w, t) for w, t in REWRITE_WAYS if any(w in r["ways"] for r in done)]
    out = ["## The one rewrite, four ways (§1012)", ""]
    for r in rows:
        if "error" in r:
            out.append(f"Failed: {r['question']}: {r['error']}")
        elif not r.get("ways"):
            out.append(f"Broke nothing, so not rewritten: {r['question']}")
    if not done:
        return out + [""]
    out += ["", "| | " + " | ".join(t for _w, t in ways) + " |",
            "|---|" + "---|" * len(ways)]
    every = {w: [(r, x) for r in done for x in r["ways"][w]] for w, _t in ways}

    def line(label, value):
        out.append(f"| {label} | " + " | ".join(str(value(every[w])) for w, _t in ways)
                   + " |")

    def stop(x):
        return (x["record"] or {}).get("stop") or "no answer"

    def tokens(x):
        return (x["record"] or {}).get("out") or 0

    def untouched(r, x):
        before = [_bare(s) for s in r["draft"]]
        return sum(s in {_bare(t) for t in x["script"]} for s in before) / len(before)

    line("rewrites", len)
    line("kept", lambda xs: f"{sum(x['kept'] for _r, x in xs)} of {len(xs)}")
    line("ran out of room", lambda xs: sum(stop(x) == "max_tokens" for _r, x in xs))
    line("no answer (timeout or error)", lambda xs: sum(stop(x) == "no answer" for _r, x in xs))
    line("faults before, mean", lambda xs: f"{statistics.mean(len(r['faults']) for r, _x in xs):.1f}")
    line("faults after, mean", lambda xs: f"{statistics.mean(len(x['left']) for _r, x in xs):.1f}")
    line("left with none", lambda xs: sum(not x["left"] for _r, x in xs))
    line("parts still without a short sentence", lambda xs: sum(
        x["codes"].get("ear_short", 0) for _r, x in xs))
    line("sentences left word for word, where kept", lambda xs: (
        f"{100 * statistics.mean(untouched(r, x) for r, x in xs if x['kept']):.0f}%"
        if any(x["kept"] for _r, x in xs) else "-"))
    line("tokens out, median (most)", lambda xs: (
        f"{statistics.median(tokens(x) for _r, x in xs):.0f} "
        f"({max(tokens(x) for _r, x in xs)})"))
    line("seconds, median (most)", lambda xs: (
        f"{statistics.median(x['seconds'] for _r, x in xs):.0f} "
        f"({max(x['seconds'] for _r, x in xs):.0f})"))
    line("dollars", lambda xs: f"{sum(x['dollars'] for _r, x in xs):.4f}")
    out += ["", f"Research, planning and drafts: ${sum(r['prepare_dollars'] + r['draft_dollars'] for r in rows if 'draft' in r):.3f}"
            " of model calls, web searches not counted.", ""]
    for r in done:
        out += [f"### {r['question']} ({r['kind']})", "", *r["draft"], "",
                "Faults:", *(f"- {f}" for f in r["faults"]), ""]
        for way, title in ways:
            for n, x in enumerate(r["ways"][way], 1):
                out.append(f"**{title}, try {n}**: {'kept' if x['kept'] else 'refused'}, "
                           f"{len(x['left'])} faults left, stop {stop(x)}, {tokens(x)} tokens")
                if x["kept"]:
                    before = {_bare(s) for s in r["draft"]}
                    after = {_bare(s) for s in x["script"]}
                    out += [f"  - {s}" for s in r["draft"] if _bare(s) not in after]
                    out += [f"  + {s}" for s in x["script"] if _bare(s) not in before]
                if way == "edits":
                    out.append(f"  left out: {((x['record'] or {}).get('edits') or {}).get('left_out')}")
        out.append("")
    return out


async def _both_ways(gen, kind: str, question: str, arm: str, ways) -> dict:
    """`question` written once inside each of `ways`, `(name, context)`, from
    one retrieval. A browse kind is written as an edition writes it, its one
    revision included; a search as a tap writes it, with none."""
    import beat_rules
    import ear_rules
    import episode_length as L
    import frame_rules
    import prefetch
    from config import BROWSE_MINUTES
    from script_generator import ScriptNotes, plan_episode, settle_length

    browse = kind != "search"
    base = plan_episode(question, BROWSE_MINUTES)
    shared = ScriptNotes()
    shared.ahead = browse
    prepared = await gen.prepare(base, shared)
    if browse:
        # As `one` does: the arm production writes.
        prepared = dataclasses.replace(
            prepared, length_mode="content_driven", length_kind=kind,
            structured=L.structured_output(kind), target_seconds=L.valve_seconds(kind))
        prepared = await gen._with_length(prepared, shared)
    row: dict = {"arm": arm, "kind": kind, "question": question,
                 "prepare_dollars": round(float(prefetch._dollars(shared) or 0.0), 4)}
    for name, way in ways:
        notes = ScriptNotes()
        notes.ahead = notes.edition = browse
        with way(), _sections_kept():
            started = time.monotonic()
            said, first = [], None
            async for s in gen.stream_prepared(prepared, notes):
                first = time.monotonic() - started if first is None else first
                said.append(s)
            if browse:
                said = await settle_length(gen, prepared, notes, said)
            seconds = time.monotonic() - started
        script = by_part(said)
        words = L.count_words(" ".join(str(s) for s in said))
        record = notes.length if isinstance(notes.length, dict) else {}
        row[name] = {"script": [str(s) for s in said],
                     "parts": [[str(s) for s in p] for _n, p in ear_rules.parts(script)],
                     "words": words, "estimated_sec": L.estimated_seconds(words),
                     "ear": ear_rules.measure(script),
                     "frame": frame_rules.measure(script, kind),
                     "beats": beat_rules.measure(script, kind),
                     "plan": (record.get("structure") or {}).get("plan"),
                     "first_seconds": round(first or 0.0, 1),
                     "output_tokens": int(getattr(notes.usage, "output_tokens", 0) or 0),
                     "contract": _contract(said),
                     "removed": len(checked_sentences(notes)),
                     "revised": bool(record.get("revised")),
                     "asked_to_revise": len(record.get("violations") or ()),
                     "revision_rejected": record.get("revision_rejected"),
                     "revision": record.get("revision"),
                     "trimmed": bool((record.get("structure") or {}).get("trimmed")),
                     "write_seconds": round(seconds, 1),
                     "dollars": round(float(prefetch._dollars(notes) or 0.0), 4)}
    return row


def checked_sentences(notes) -> list:
    """What the score check removed or altered in this script (S5)."""
    return [dict(d) for d in getattr(notes, "score_check", ()) or ()]


def ear_report(rows: list) -> list:
    """The ear arm: the plan's acceptance, then each pair to read."""
    import ear_rules
    import episode_length as L

    done = [r for r in rows if "ear" in r]
    out = ["## Written for the ear (§980)", ""]
    if not done:
        return out + [f"Failed: {r['question']}: {r.get('error')}" for r in rows] + [""]
    cap = L.structure("myfam").hard_cap_seconds
    out += ["| | now | for the ear |", "|---|---|---|"]

    def both(label, value):
        out.append(f"| {label} | {value('now')} | {value('ear')} |")

    def mean(arm, read):
        return statistics.mean(read(r[arm]) for r in done)

    n = len(done)
    both("words a sentence, on average", lambda a: f"{mean(a, lambda x: x['ear'].get('average', 0)):.1f}")
    both(f"sentences over {ear_rules.MAX_WORDS} words",
         lambda a: sum(r[a]["ear"].get("over_limit", 0) for r in done))
    for number in sorted(set(ear_rules.RULES.values())):
        both(f"rule {number} held" + (" (must be all)" if number in EAR_MUST_PASS else ""),
             lambda a, k=number: f"{sum(k not in r[a]['ear'].get('broken_rules', ()) for r in done)} of {n}")
    both(f"choppy: under {ear_rules.CHOPPY_WORDS} words a sentence",
         lambda a: f"{sum(r[a]['ear']['average'] < ear_rules.CHOPPY_WORDS for r in done)} of {n}")
    both("parts known (else rule 1's short sentence is unchecked)",
         lambda a: f"{sum(r[a]['ear'].get('parts_without_a_short_one') is not None for r in done)} of {n}")
    both("seconds: median (longest)", lambda a: f"{statistics.median(r[a]['estimated_sec'] for r in done):.0f} "
         f"({max(r[a]['estimated_sec'] for r in done):.0f})")
    both(f"over {cap:g} seconds", lambda a: sum(r[a]["estimated_sec"] > cap for r in done))
    both("words", lambda a: f"{mean(a, lambda x: x['words']):.0f}")
    both("needed a rewrite", lambda a: sum(r[a]["asked_to_revise"] > 0 for r in done))
    both("rewritten / trimmed", lambda a: f"{sum(r[a]['revised'] for r in done)} / "
         f"{sum(r[a]['trimmed'] for r in done)}")
    both("sentences the score check touched", lambda a: sum(r[a]["removed"] for r in done))
    both("dollars", lambda a: f"{sum(r[a]['dollars'] for r in done):.3f}")
    out += ["", f"Research and planning, shared: ${sum(r['prepare_dollars'] for r in done):.3f} "
            "of model calls, web searches not counted.", ""]
    for r in rows:
        out += [f"### {r['question']} ({r.get('kind')})", ""]
        if "ear" not in r:
            out += [f"Failed: {r.get('error')}", ""]
            continue
        for arm, title in (("now", "As now"), ("ear", "For the ear")):
            x = r[arm]
            out += [f"**{title}** - {x['words']} words, ~{x['estimated_sec']}s; broke rules "
                    f"{x['ear'].get('broken_rules') or 'none'}; {x['ear']}", ""]
            if x["asked_to_revise"]:
                out += [f"Rewrite {'kept' if x['revised'] else 'refused'}: "
                        f"{x['asked_to_revise']} breaks before; {x['revision']}", ""]
            out += [" ".join(part) + "\n" for part in x["parts"]]
    return out


def frame_report(rows: list) -> list:
    """The frame arm (§1011): what the code can count, then each pair to
    read. The counts find faults of form; which ending lands is read."""
    import frame_rules

    done = [r for r in rows if "frame" in r]
    out = ["## How an episode opens and lands (§1011)", ""]
    if not done:
        return out + [f"Failed: {r['question']}: {r.get('error')}" for r in rows] + [""]
    n = len(done)
    out += ["| | now | new frame |", "|---|---|---|"]

    def both(label, value):
        out.append(f"| {label} | {value('now')} | {value('frame')} |")

    for code in frame_rules.CODES:
        both(f"broke `{code}`", lambda a, c=code: sum(
            c in r[a]["frame"].get("broken", ()) for r in done))
    both("broke none of them", lambda a: f"{sum(not r[a]['frame'].get('broken') for r in done)} of {n}")
    both("has a turn", lambda a: f"{sum(bool(r[a]['frame'].get('turn')) for r in done)} of {n}")
    both("listed words", lambda a: sum(len(r[a]["frame"].get("flagged_words", ())) for r in done))
    both("ear rules broken", lambda a: sum(len(r[a]["ear"].get("broken_rules", ())) for r in done))
    both("words, median", lambda a: f"{statistics.median(r[a]['words'] for r in done):.0f}")
    both("words a sentence", lambda a: f"{statistics.mean(r[a]['ear'].get('average', 0) for r in done):.1f}")
    both("asked for a rewrite / kept", lambda a: f"{sum(r[a]['asked_to_revise'] > 0 for r in done)} / "
         f"{sum(r[a]['revised'] for r in done)}")
    both("trimmed", lambda a: sum(r[a]["trimmed"] for r in done))
    both("sentences the score check touched", lambda a: sum(r[a]["removed"] for r in done))
    both("seconds to write, median", lambda a: f"{statistics.median(r[a]['write_seconds'] for r in done):.1f}")
    both("dollars", lambda a: f"{sum(r[a]['dollars'] for r in done):.3f}")
    out += ["", f"Research and planning, shared: ${sum(r['prepare_dollars'] for r in done):.3f} "
            "of model calls, web searches not counted.", ""]
    for r in rows:
        out += [f"### {r['question']} ({r.get('kind')})", ""]
        if "frame" not in r:
            out += [f"Failed: {r.get('error')}", ""]
            continue
        for arm, title in (("now", "As now"), ("frame", "New frame")):
            x = r[arm]
            out += [f"**{title}** - {x['words']} words; broke "
                    f"{', '.join(x['frame'].get('broken') or ()) or 'none'}; ear rules "
                    f"{x['ear'].get('broken_rules') or 'none'}", ""]
            if x["asked_to_revise"]:
                out += [f"Rewrite {'kept' if x['revised'] else 'refused'}: "
                        f"{x['asked_to_revise']} breaks before; {x['revision']}", ""]
            out += [" ".join(part) + "\n" for part in x["parts"]]
    return out


def beats_report(rows: list) -> list:
    """The beats arm (§1036): what the code can count, then each pair to read.
    The counts find a list; whether it is a story is read, and heard."""
    import beat_rules

    done = [r for r in rows if "beats" in r]
    out = ["## The body in beats (§1036)", ""]
    if not done:
        return out + [f"Failed: {r['question']}: {r.get('error')}" for r in rows] + [""]
    n = len(done)
    out += ["| | now | in beats |", "|---|---|---|"]

    def both(label, value):
        out.append(f"| {label} | {value('now')} | {value('beats')} |")

    for code in beat_rules.CODES:
        both(f"broke `{code}`", lambda a, c=code: sum(
            c in r[a]["beats"].get("broken", ()) for r in done))
    both("broke none of them", lambda a: f"{sum(not r[a]['beats'].get('broken') for r in done)} of {n}")
    both("body sentences that follow from nothing", lambda a: "{} of {}".format(
        sum(r[a]["beats"].get("unlinked", 0) for r in done),
        sum(r[a]["beats"].get("joins", 0) for r in done)))
    for code in beat_rules.WARNINGS:
        both(f"counted only: `{code}`", lambda a, c=code: sum(
            c in r[a]["beats"].get("warnings", ()) for r in done))
    both("body sentences", lambda a: f"{statistics.mean(r[a]['beats'].get('body_sentences', 0) for r in done):.1f}")
    both("words a sentence", lambda a: f"{statistics.mean(r[a]['ear'].get('average', 0) for r in done):.1f}")
    both("words, median", lambda a: f"{statistics.median(r[a]['words'] for r in done):.0f}")
    both("seconds: median (longest)", lambda a: f"{statistics.median(r[a]['estimated_sec'] for r in done):.0f} "
         f"({max(r[a]['estimated_sec'] for r in done):.0f})")
    both("asked for a rewrite / kept", lambda a: f"{sum(r[a]['asked_to_revise'] > 0 for r in done)} / "
         f"{sum(r[a]['revised'] for r in done)}")
    both("trimmed", lambda a: sum(r[a]["trimmed"] for r in done))
    both("sentences the score check touched", lambda a: sum(r[a]["removed"] for r in done))
    both("seconds to the first sentence, median", lambda a: f"{statistics.median(r[a].get('first_seconds', 0) for r in done):.1f}")
    both("seconds to write, median", lambda a: f"{statistics.median(r[a]['write_seconds'] for r in done):.1f}")
    both("tokens written, mean", lambda a: f"{statistics.mean(r[a].get('output_tokens', 0) for r in done):.0f}")
    both("dollars", lambda a: f"{sum(r[a]['dollars'] for r in done):.3f}")
    out += ["", f"Research and planning, shared: ${sum(r['prepare_dollars'] for r in done):.3f} "
            "of model calls, web searches not counted.", ""]
    for r in rows:
        out += [f"### {r['question']} ({r.get('kind')})", ""]
        if "beats" not in r:
            out += [f"Failed: {r.get('error')}", ""]
            continue
        for arm, title in (("now", "As now"), ("beats", "In beats")):
            x = r[arm]
            out += [f"**{title}** - {x['words']} words; broke "
                    f"{', '.join(x['beats'].get('broken') or ()) or 'none'}; counted "
                    f"{', '.join(x['beats'].get('warnings') or ()) or 'none'}", ""]
            plan = x.get("plan") or {}
            if plan:
                out += [f"Planned: {plan.get('angle')}", ""]
                out += [f"- {beat}" for beat in plan.get("beats") or ()] + [""]
            if x["asked_to_revise"]:
                out += [f"Rewrite {'kept' if x['revised'] else 'refused'}: "
                        f"{x['asked_to_revise']} breaks before; {x['revision']}", ""]
            out += [" ".join(part) + "\n" for part in x["parts"]]
    return out


def search_report(rows: list) -> list:
    """The search, Go Deeper and hard-name arms, as a table and a summary."""
    done = [r for r in rows if "words" in r]
    deeper = [r["go_deeper"] for r in done if "go_deeper" in r]
    every = done + deeper
    if not every:
        return []

    def share(items, test):
        return f"{sum(1 for x in items if test(x))} of {len(items)}"

    out = ["## Search, Go Deeper and hard names (§948)", "",
           f"- close said last: {share(every, lambda x: x['close_last'])}",
           f"- contract clean: {share(every, lambda x: not x['contract'])}",
           f"- voice residue: {sum(x['voice_residue'] for x in every)} sentence(s); "
           f"kept-marker residue: {sum(x['residue'] for x in every)}",
           f"- over the selected time: {share(every, lambda x: x['estimated_sec'] > x['target_sec'])}"]
    names = [r for r in done if r.get("say")]
    if names:
        out.append(f"- hard names: SAY learned {share(names, lambda r: r['say']['learned'])}, "
                   f"voiced {share(names, lambda r: r['say']['voiced'])}")
    out += ["", "| arm | question | min | words | ~sec | close last | contract | residue |",
            "|---|---|---|---|---|---|---|---|"]
    for r in done:
        for x, arm in [(r, r["arm"])] + ([(r["go_deeper"], "go deeper")] if "go_deeper" in r else []):
            out.append(f"| {arm} | {x['question'][:60]} | {x['minutes']} | {x['words']} | "
                       f"{x['estimated_sec']} | {'yes' if x['close_last'] else '**no**'} | "
                       f"{', '.join(f'{k} {v}' for k, v in x['contract'].items()) or '-'} | "
                       f"{x['voice_residue'] + x['residue']} |")
    for r in rows:
        if "error" in r:
            out.append(f"| {r.get('arm')} | {r['question'][:60]} | {r.get('minutes')} | "
                       f"failed: {r['error'][:80]} | | | | |")
    out.append("")
    return out


def topics_from(path: str) -> list:
    out = []
    for line in Path(path).read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            kind, expect, question = (p.strip() for p in line.split("|", 2))
            out.append((kind, expect, question))
    return out


async def one(gen, kind: str, question: str) -> dict:
    import episode_length as L
    import prefetch
    from config import BROWSE_MINUTES
    from script_generator import ScriptNotes, plan_episode, settle_length

    base = plan_episode(question, BROWSE_MINUTES)
    shared = ScriptNotes()
    shared.ahead = True
    began = time.monotonic()
    prepared = await gen.prepare(base, shared)
    prepare_seconds = time.monotonic() - began

    async def write(plan, notes) -> tuple:
        started = time.monotonic()
        sentences = [s async for s in gen.stream_prepared(plan, notes)]
        sentences = await settle_length(gen, plan, notes, sentences)
        return sentences, time.monotonic() - started

    def notes_like() -> "ScriptNotes":
        notes = ScriptNotes()
        notes.ahead = True
        notes.edition = True
        return notes

    legacy_notes = notes_like()
    legacy, legacy_seconds = await write(prepared, legacy_notes)

    content_notes = notes_like()
    # The arm production writes (§882): structured where the config says,
    # the plain-text content-driven writer otherwise (`STRUCTURED_SCRIPTS=0`).
    content = dataclasses.replace(prepared, length_mode="content_driven",
                                  length_kind=kind,
                                  structured=L.structured_output(kind),
                                  target_seconds=L.valve_seconds(kind))
    planning = time.monotonic()
    content = await gen._with_length(content, content_notes)
    plan_seconds = time.monotonic() - planning
    written, content_seconds = await write(content, content_notes)

    def usage(notes) -> dict:
        u = getattr(notes, "usage", None)
        if u is None:
            return {}
        return {"in": getattr(u, "input_tokens", 0), "out": getattr(u, "output_tokens", 0),
                "calls": getattr(u, "model_calls", 0),
                "dollars": round(float(prefetch._dollars(notes) or 0.0), 4)}

    def checked(notes) -> list:
        # What the score check did to this script (D11, S5): every sentence
        # removed or altered, with its class. Empty before S0.1.
        return [dict(d) for d in getattr(notes, "score_check", ()) or ()]

    lp = content.length_plan
    words_legacy = L.count_words(" ".join(legacy))
    words_content = L.count_words(" ".join(written))
    return {
        "kind": kind, "question": question,
        "legacy": {"script": legacy, "words": words_legacy,
                   "estimated_sec": L.estimated_seconds(words_legacy),
                   "padding": L.padding_hits(" ".join(legacy)),
                   "contract": _contract(legacy),
                   "write_seconds": round(legacy_seconds, 1),
                   "score_check": checked(legacy_notes),
                   "usage": usage(legacy_notes)},
        "content": {"script": written, "words": words_content,
                    "estimated_sec": L.estimated_seconds(words_content),
                    "padding": L.padding_hits(" ".join(written)),
                    "contract": _contract(written),
                    "record": content_notes.length or {},
                    "selected": [b.as_dict() for b in lp.selected_beats] if lp else [],
                    "held": lp.held_record() if lp else [],
                    "plan_seconds": round(plan_seconds, 1),
                    "write_seconds": round(content_seconds, 1),
                    "score_check": checked(content_notes),
                    "usage": usage(content_notes)},
        "prepare_seconds": round(prepare_seconds, 1),
        "live": live_said(prepared),
    }


def _contract(sentences) -> dict:
    """The one contract's codes for a written script (§930), counted as on
    every other surface."""
    import episode_contract

    return episode_contract.codes(episode_contract.check(
        episode_contract.from_sentences(sentences)))


def live_said(plan) -> dict:
    """What the scoreboard or market lookup did (§883): its domain, outcome,
    detail, each provider tried, and how many facts reached the writer - the
    record the logs at warning level never showed."""
    brief = getattr(plan, "brief", None)
    live = getattr(plan, "live", None)
    facts = getattr(live, "facts", None)
    return {"brief_domain": str(getattr(brief, "live_domain", "") or ""),
            "route": str(getattr(brief, "live_route", "") or ""),
            "outcome": str(getattr(live, "outcome", "") or "none"),
            "detail": str(getattr(live, "detail", "") or "")[:200],
            "attempts": [list(a) for a in (getattr(live, "attempts", None) or [])],
            "facts": list(getattr(facts, "facts", []) or [])[:20]}


def regression() -> tuple:
    from tests import legacy_prompts

    saved = json.loads(legacy_prompts.FIXTURE.read_text())
    now = legacy_prompts.render()
    changed = sorted(k for k in saved if now.get(k) != saved[k])
    return not changed and sorted(now) == sorted(saved), changed


def acceptance(rows: list) -> list:
    """The owner's acceptance criteria (§882), from the estimated seconds
    (words at the configured WPM - the voice's real rate is
    `tools/length_report.py`'s to measure): none over 2:15, median 1:15-1:40,
    80% under 1:50, the frame's sentence counts held, a revision on under
    20% and a trim on under 5%."""
    import episode_length as L

    done = [r for r in rows if "content" in r]
    if not done:
        return []
    secs = sorted(r["content"]["estimated_sec"] for r in done)
    cap = L.structure("myfam").hard_cap_seconds
    records = [r["content"]["record"] or {} for r in done]
    shaped = [rec.get("structure") or {} for rec in records]
    s = L.structure("myfam")

    def held(st):
        return all(s.section(n).min_sentences <= (st.get(n) or {}).get("sentences", -1)
                   <= s.section(n).max_sentences for n in ("lede", "nut_graf", "close"))

    def pct(n):
        return f"{100 * n / len(done):.0f}%"

    median = statistics.median(secs)
    under = sum(1 for x in secs if x < 110)
    revised = sum(1 for rec in records if rec.get("revised"))
    trimmed = sum(1 for st in shaped if st.get("trimmed"))
    frame = sum(1 for st in shaped if st and held(st))
    over = sum(1 for x in secs if x > cap)
    clean = sum(1 for r in done if not r["content"].get("contract"))
    rows_ = [
        ("none over 2:15", over == 0, f"{over}"),
        ("median 1:15-1:40", 75 <= median <= 100, f"{median:.0f}s"),
        ("80% under 1:50", under >= 0.8 * len(done), pct(under)),
        ("frame sentence counts held", frame == len(done), pct(frame)),
        ("revised under 20%", revised < 0.2 * len(done), pct(revised)),
        ("trimmed under 5%", trimmed < 0.05 * len(done), pct(trimmed)),
        ("contract clean (§930)", clean == len(done), pct(clean)),
    ]
    out = ["## Acceptance (§882)", "", "| criterion | met | measured |", "|---|---|---|"]
    out += [f"| {name} | {'yes' if ok else '**no**'} | {got} |" for name, ok, got in rows_]
    return out


def report(rows: list, expectations: dict) -> str:
    import episode_length as L

    lim = L.limits_for("myfam")
    out = ["# Content-driven length: evaluation", "",
           f"Floor {lim.floor_sec:g}s / target {lim.target_sec:g}s / ceiling "
           f"{lim.ceiling_sec:g}s at {lim.wpm:g} WPM "
           f"({lim.floor_words} / {lim.target_words} / {lim.ceiling_words} words).", ""]
    ok, changed = regression()
    out += [f"**Search / Go Deeper regression:** {'byte-identical' if ok else 'CHANGED: ' + ', '.join(changed)}", ""]
    content = [r["content"]["estimated_sec"] for r in rows if "content" in r]
    legacy = [r["legacy"]["estimated_sec"] for r in rows if "legacy" in r]
    by = {"thin": [], "normal": [], "rich": []}
    for r in rows:
        if "content" in r:
            by.setdefault(expectations.get(r["question"], "normal"), []).append(
                r["content"]["estimated_sec"])
    out += ["## Summary", "", "| | legacy | content-driven |", "|---|---|---|"]
    if content and legacy:
        out.append(f"| mean seconds | {statistics.mean(legacy):.0f} | {statistics.mean(content):.0f} |")
        out.append(f"| spread (stdev) | {statistics.pstdev(legacy):.0f} | {statistics.pstdev(content):.0f} |")
        out.append(f"| padding hits | {sum(len(r['legacy']['padding']) for r in rows if 'legacy' in r)} | "
                   f"{sum(len(r['content']['padding']) for r in rows if 'content' in r)} |")
    out.append("")
    for name, values in by.items():
        if values:
            out.append(f"- {name}: mean {statistics.mean(values):.0f}s over {len(values)}")
    near = [s for s in content if abs(s - lim.target_sec) <= 8]
    if content and len(near) >= 0.6 * len(content):
        out.append(f"- **Warning:** {len(near)} of {len(content)} land within 8s of "
                   "the target. The target may still be steering the writer.")
    broken = [r["question"] for r in rows if "content" in r
              and r["content"]["words"] > lim.ceiling_words * 1.1]
    short = [r["question"] for r in rows if "content" in r
             and r["content"]["words"] < lim.floor_words * 0.9
             and (r["content"]["record"] or {}).get("status") != L.STATUS_INSUFFICIENT]
    out.append(f"- over the ceiling: {len(broken)}; under the floor without "
               f"`insufficient_material`: {len(short)}")
    out += [""] + score_check(rows)
    out += [""] + acceptance(rows)
    out.append("")
    for r in rows:
        out += [f"## {r['question']}", f"*{r['kind']}, expected "
                f"{expectations.get(r['question'], '?')}*", ""]
        if "error" in r:
            out += [f"Failed: {r['error']}", ""]
            continue
        rec = r["content"]["record"]
        out += [
            f"- legacy: {r['legacy']['words']} words, ~{r['legacy']['estimated_sec']}s; "
            f"content-driven: {r['content']['words']} words, ~{r['content']['estimated_sec']}s",
            f"- status {rec.get('status')}, assessment {rec.get('assessment')}, "
            f"budget {rec.get('budget_words')}, widened {rec.get('widened_retrieval')}, "
            f"checks {rec.get('checks')}, repairs {rec.get('repairs')}",
            f"- structure {rec.get('structure')}; revised {rec.get('revised')}; "
            f"violations {rec.get('violations')}",
            f"- live lookup {r.get('live', {}).get('outcome')} (brief "
            f"{r.get('live', {}).get('brief_domain')!r}, route "
            f"{r.get('live', {}).get('route')!r}): {r.get('live', {}).get('detail')}; "
            f"{len(r.get('live', {}).get('facts') or [])} facts; tried "
            f"{r.get('live', {}).get('attempts')}",
            f"- planning added {r['content']['plan_seconds']}s; usage legacy "
            f"{r['legacy']['usage']} / content {r['content']['usage']}",
            "", "**Score check**", ""]
        for arm in ("legacy", "content"):
            for d in r[arm].get("score_check", []):
                out.append(f"- {arm}, {d.get('outcome')} ({d.get('reason')}, "
                           f"board {d.get('board')}): {d.get('sentence')!r}"
                           + (f" -> {d.get('became')!r}" if d.get("became") else "")
                           + f" - {d.get('why')}")
        if not any(r[arm].get("score_check") for arm in ("legacy", "content")):
            out.append("(nothing removed or altered)")
        out += ["", "**Selected beats**", ""]
        out += [f"{i}. {b['summary']} ({b['size']}, p{b['priority']}) - {b['why_it_matters']}"
                for i, b in enumerate(r["content"]["selected"], 1)] or ["(none)"]
        out += ["", "**Held**", ""]
        out += [f"- {b['summary']}" for b in r["content"]["held"]] or ["(none)"]
        out += ["", "| legacy | content-driven |", "|---|---|",
                "| " + " ".join(r["legacy"]["script"]).replace("|", "/") + " | "
                + " ".join(r["content"]["script"]).replace("|", "/") + " |", ""]
    return "\n".join(out) + "\n"


def score_check(rows: list) -> list:
    """Removals and alterations per episode (D11, S5): the numbers to set
    beside a run on Main, whose job log counts the same from its warnings."""
    out = ["## Score check", "", "| | episodes | removed | altered |", "|---|---|---|---|"]
    for arm in ("legacy", "content"):
        done = [r[arm] for r in rows if arm in r]
        ds = [d for a in done for d in a.get("score_check", [])]
        out.append(f"| {arm} | {len(done)} | "
                   f"{sum(d.get('outcome') == 'removed' for d in ds)} | "
                   f"{sum(d.get('outcome') == 'altered' for d in ds)} |")
    return out


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--topics", default="")
    parser.add_argument("--only", type=int, default=0)
    parser.add_argument("--skip", type=int, default=0,
                        help="leave out the first N topics (run 6-28: --skip 5)")
    parser.add_argument("--out", default="writing-run/length_eval.md")
    parser.add_argument("--arms", default="browse",
                        help="browse (the default), search (search and Go Deeper "
                             "at 1, 1.5 and 3 minutes), names (the hard names), "
                             "or several, comma-separated, or all (§948); or ear, "
                             "ten episodes as now and for the ear (§980); or frame, "
                             "the same ten as now and with STORY_FRAME (§1011); or "
                             "beats, the seven written ahead as now and with BODY_BEATS (§1036); or "
                             "rewrites, the one rewrite made four ways (§1012)")
    parser.add_argument("--ways", default="",
                        help="which rewrites the rewrites arm makes: today, edits, "
                             "low, wide, comma-separated (all)")
    parser.add_argument("--repeats", type=int, default=REWRITE_REPEATS,
                        help="how many times each rewrite is made")
    args = parser.parse_args()
    asked_ways = {w.strip() for w in args.ways.split(",") if w.strip()}
    if not asked_ways <= {w for w, _t in REWRITE_WAYS}:
        parser.error(f"unknown way in {args.ways!r}")
    ways = tuple(w for w in REWRITE_WAYS if not asked_ways or w[0] in asked_ways)
    arms = {"browse", "search", "names"} if args.arms == "all" else \
        {a.strip() for a in args.arms.split(",") if a.strip()}
    if not arms <= {"browse", "search", "names", "ear", "frame", "beats", "rewrites"}:
        parser.error(f"unknown arm in {args.arms!r}")
    topics = topics_from(args.topics) if args.topics else list(TOPICS)
    if args.skip:
        topics = topics[args.skip:]
    if args.only:
        topics = topics[:args.only]
    from script_generator import ScriptGenerator

    # The live providers the server registers at startup (§883, as `write.py`
    # §857): without this every sports episode here had no scoreboard, and
    # the score guard removed every score in §882's runs.
    import live_sources

    for problem in live_sources.install().get("problems") or ():
        print(f"  live config: {problem}")
    gen = ScriptGenerator()
    rows = []
    searches = []
    if "search" in arms:
        questions = list(SEARCH_TOPICS)[args.skip:]
        for question in questions[:args.only] if args.only else questions:
            for minutes in SEARCH_MINUTES:
                print(f"... search {minutes} min: {question}", flush=True)
                try:
                    searches.append(await search_one(gen, question, minutes))
                except Exception as exc:  # noqa: BLE001
                    searches.append({"arm": "search", "question": question,
                                     "minutes": minutes,
                                     "error": f"{type(exc).__name__}: {exc}"})
    if "names" in arms:
        names = list(HARD_NAMES)[args.skip:]
        for name, question in names[:args.only] if args.only else names:
            print(f"... hard name {name}: {question}", flush=True)
            try:
                searches.append(await search_one(gen, question, 1.5, name=name))
            except Exception as exc:  # noqa: BLE001
                searches.append({"arm": "names", "question": question, "minutes": 1.5,
                                 "error": f"{type(exc).__name__}: {exc}"})
    ears, frames, beats, rewrites = [], [], [], []
    for arm, write, kept in (("ear", ear_one, ears), ("frame", frame_one, frames),
                             ("beats", beats_one, beats),
                             ("rewrites", functools.partial(
                                 rewrites_one, ways=ways, repeats=args.repeats), rewrites)):
        if arm not in arms:
            continue
        # Only an episode written ahead of the tap is rewritten, or in beats.
        asked = [t for t in EAR_TOPICS if arm not in ("rewrites", "beats") or t[0] != "search"][args.skip:]
        for kind, question in asked[:args.only] if args.only else asked:
            print(f"... {arm} {kind}: {question}", flush=True)
            try:
                kept.append(await write(gen, kind, question))
            except Exception as exc:  # noqa: BLE001
                kept.append({"arm": arm, "kind": kind, "question": question,
                             "error": f"{type(exc).__name__}: {exc}"})
    if "browse" not in arms:
        topics = []
    for kind, expect, question in topics:
        print(f"... {kind} ({expect}): {question}", flush=True)
        try:
            rows.append(await one(gen, kind, question))
        except Exception as exc:  # noqa: BLE001 - one topic is not the eval
            rows.append({"kind": kind, "question": question,
                         "error": f"{type(exc).__name__}: {exc}"})
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    # The rows first: what was paid for is kept even if the report fails.
    (out.with_suffix(".json")).write_text(json.dumps(
        {"browse": rows, "search": searches, "ear": ears, "frame": frames,
         "beats": beats, "rewrites": rewrites}
        if searches or ears or frames or beats or rewrites else rows,
        indent=1, default=str))
    # In a thread: the regression check renders prompts with its own
    # `asyncio.run`, which cannot run inside this loop.
    text = await asyncio.to_thread(report, rows, {q: e for _k, e, q in topics}) \
        if rows else "# Length evaluation\n\n"
    if searches:
        text += "\n".join(search_report(searches)) + "\n"
    if ears:
        text += "\n".join(ear_report(ears)) + "\n"
    if frames:
        text += "\n".join(frame_report(frames)) + "\n"
    if beats:
        text += "\n".join(beats_report(beats)) + "\n"
    if rewrites:
        text += "\n".join(rewrites_report(rewrites)) + "\n"
    out.write_text(text)
    print(text)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
