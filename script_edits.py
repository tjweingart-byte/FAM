"""A rewrite that sends back only what it changes (PROBLEMS.md §1009).

An episode written ahead of the tap gets one rewrite when it breaks the one
contract (`ScriptGenerator._settle_structure`). Asked for the whole script
again, the writer often spent all its room thinking and the paid answer was
thrown away: six of 13 in §1008's run, five of them before a word was written.
It was also asked for two things at once: a new short fact in every part, and
to cut, add nothing and keep every other sentence word for word.

With `REWRITE_EDITS` on it is shown its script numbered by part, told which
numbers are at fault, and answers one line for each sentence it changes:

    NUT 2: The board voted to keep it open until June. Nobody objected.
    BODY 5: CUT

Code puts the lines in. A sentence nobody named cannot change, a fix that makes
the script no better is left out without losing the others, and an answer that
was cut off keeps the lines it finished. The short sentence each part needs
(the owner, 12.23: "Keep one per part") is made by splitting one already there,
so nothing new has to be found for it.

The script that comes out is read by the same reader as any rewrite, every
guard included. Pure: no I/O, no model. Off, nothing here is read.
"""
from __future__ import annotations

import contextlib
import re
from contextvars import ContextVar
from typing import Optional

#: A part's name in the numbered script, and in `episode_contract.Script`.
PARTS = (("LEDE", "lede"), ("NUT", "nut_graf"), ("BODY", "body"), ("CLOSE", "close"))
CUT = "CUT"
#: One changed sentence may become at most this many.
MOST_SENTENCES = 3

_forced: ContextVar[Optional[bool]] = ContextVar("rewrite_edits", default=None)


def on() -> bool:
    forced = _forced.get()
    if forced is not None:
        return forced
    from config import settings

    return bool(getattr(settings, "rewrite_edits", False))


@contextlib.contextmanager
def using(value: bool):
    """`REWRITE_EDITS` as `value` inside the block, for a comparison."""
    token = _forced.set(bool(value))
    try:
        yield
    finally:
        _forced.reset(token)


# --- the script, numbered ------------------------------------------------------

def places(script) -> list:
    """`(tag, number, paragraph, sentence)` in order. The body is numbered
    straight through its paragraphs."""
    out = []
    for tag, name in PARTS:
        groups = script.body if name == "body" else [script.part(name)]
        n = 0
        for p, sentences in enumerate(groups):
            for sentence in sentences:
                n += 1
                out.append((tag, n, p, str(sentence)))
    return out


def numbered(script) -> str:
    lines, before = [], None
    for tag, n, paragraph, sentence in places(script):
        if before not in (None, (tag, paragraph)):
            lines.append("")
        before = (tag, paragraph)
        lines.append(f"{tag} {n}: {sentence}")
    return "\n".join(lines)


def _tags(script, text: str) -> list:
    """The numbers of the sentences `text` holds, a sentence or a passage."""
    return [f"{tag} {n}" for tag, n, _p, s in places(script) if s and s in text]


# --- the request ---------------------------------------------------------------

_PART_OF = {"The lede": "LEDE", "The nut graf": "NUT", "The body": "BODY",
            "The close": "CLOSE"}


def _fault(violation, script) -> str:
    """One broken limit, said with the numbers to change and one way to fix it."""
    import ear_rules

    code, where = violation.code, _tags(script, violation.sentence or "")
    at = where[0] if where else ""
    if code == "ear_short":
        part = next((t for name, t in _PART_OF.items()
                     if violation.message.startswith(name)), "A part")
        return (f"{part} has no sentence of {ear_rules.SHORT_WORDS} words or fewer. "
                "Split one of its sentences so that one piece is that short, or "
                "shorten one.")
    if code == "ear_figures" and at:
        return (f"{at} has {ear_rules.figures(violation.sentence)} figures; the most "
                f"is {ear_rules.FIGURES_A_SENTENCE}. Take out the one the story needs "
                "least.")
    if code == "ear_chunk_figures" and where:
        span = at if len(where) == 1 else f"{where[0]} to {where[-1]}"
        return (f"{span}: more than {ear_rules.FIGURES_A_CHUNK} figures close "
                "together. Take out the one the story needs least.")
    if code == "repeat" and at:
        return f"{at} says again what was already said. Cut it."
    return f"{at}: {violation.message}" if at else violation.message


def _room(kind: str) -> str:
    """How many sentences each part may hold, so a split is not one too many."""
    import episode_length as L
    import frame_rules

    s = L.structure(kind)
    close = s.section("close").max_sentences
    if frame_rules.on() and frame_rules.applies_to(kind):
        close = frame_rules.CLOSE_SENTENCES
    return (f"LEDE holds at most {s.section('lede').max_sentences} sentences, NUT "
            f"{s.section('nut_graf').max_sentences}, a body paragraph "
            f"{s.paragraph_sentences[1]} and CLOSE {close}.")


def ask(stream) -> str:
    """The request for one rewrite by edits, or "" when nothing is broken."""
    import episode_contract

    script = stream.contract_script()
    found = episode_contract.check(script, stream.s.kind)
    if not found:
        return ""
    faults = "\n".join(f"- {_fault(v, script)}" for v in found)
    return f"""{faults}

Fix these and nothing else. Answer with one line for each sentence you change, \
starting with its number, and write nothing else:
NUT 2: the new words, as one sentence or two
BODY 5: {CUT}

A sentence you do not answer for stays exactly as it is, so change as few as \
you can. One change can fix two faults.
Nothing new has to be found. A short sentence is already in the script, inside a \
longer one: "The board voted on Tuesday to keep the library open until June, and \
nobody objected." becomes "The board voted on Tuesday to keep the library open \
until June. Nobody objected." Never write one that only repeats or comments on \
what was just said.
{_room(stream.s.kind)} Where a split would pass that, cut or shorten instead.
The first fix that works is good enough: this is small work, so do not weigh \
several."""


# --- the answer ----------------------------------------------------------------

_LINE = re.compile(r"^[\s\[*\-]*(LEDE|NUT|BODY|CLOSE)\s*:?\s*(\d+)\]?\**\s*[:.]\**\s*(.*)$", re.I)
_FIGURE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def parse(text: str, cut_off: bool = False) -> dict:
    """`{(tag, number): new words}`, "" for a sentence cut. The last line of an
    answer that ran out of room is not trusted. The first answer for a number
    stands."""
    lines = str(text or "").splitlines()
    if cut_off and lines:
        lines = lines[:-1]
    out: dict = {}
    for line in lines:
        found = _LINE.match(line)
        if not found:
            continue
        words = " ".join(found[3].split()).strip()
        if words.strip("\"'.[]()*").upper() == CUT:
            words = ""
        elif not words:
            continue
        out.setdefault((found[1].upper(), int(found[2])), words)
    return out


def _figures(text: str) -> set:
    return {x.replace(",", "") for x in _FIGURE.findall(str(text or ""))}


def allowed(edits: dict, script, material: str) -> tuple:
    """`(edits, why others were left out)`: an edit is for a sentence that is
    there (or the next one in its part), says something new, is speech, and
    gives no figure that neither the script nor the material holds."""
    from structured_script import leaks_structure, split_sentences

    here = {(tag, n): s for tag, n, _p, s in places(script)}
    most = {tag: max([n for t, n in here if t == tag], default=0) for tag, _ in PARTS}
    known = _figures(" ".join(here.values())) | _figures(material)
    keep, out = {}, []
    for (tag, n), words in edits.items():
        name = f"{tag} {n}"
        if (tag, n) not in here and n != most[tag] + 1:
            out.append(f"{name}: no such sentence")
        elif (tag, n) not in here and not words:
            out.append(f"{name}: no such sentence")
        elif words == here.get((tag, n)):
            out.append(f"{name}: unchanged")
        elif words and (leaks_structure(words) or "<<" in words):
            out.append(f"{name}: not speech")
        elif len(split_sentences(words)) > MOST_SENTENCES:
            out.append(f"{name}: more than {MOST_SENTENCES} sentences")
        elif _figures(words) - known:
            out.append(f"{name}: a figure nothing holds")
        else:
            keep[(tag, n)] = words
    return keep, out


def applied(script, edits: dict):
    """A new `Script` with `edits` put in. A paragraph emptied is gone."""
    from structured_script import split_sentences

    parts: dict = {"lede": [], "nut_graf": [], "close": []}
    body: list = [[] for _ in script.body]
    names = dict(PARTS)
    last: dict = {tag: 0 for tag in names}
    touched = {tag for tag, _n in edits}
    for tag, n, paragraph, sentence in places(script):
        last[tag] = n
        words = edits.get((tag, n), sentence)
        new = [sentence] if words == sentence else split_sentences(words) if words else []
        (body[paragraph] if tag == "BODY" else parts[names[tag]]).extend(new)
    for tag in names:
        words = edits.get((tag, last[tag] + 1))
        if not words:
            continue
        if tag == "BODY":
            if not body:
                body.append([])
            body[-1].extend(split_sentences(words))
        else:
            parts[names[tag]].extend(split_sentences(words))
    return type(script)(
        **parts, body=[p for p in body if p], framed=script.framed,
        # Whether a guard still takes it out is the reader's to say.
        lede_lost=script.lede_lost and "LEDE" not in touched,
        close_lost=script.close_lost and "CLOSE" not in touched)


def best(script, edits: dict, kind: str) -> tuple:
    """`(edits, faults left)`: the edits with every one left out that the
    script is no worse without, so a bad fix never costs a good one and a
    sentence nobody needed to change stays as it was."""
    import episode_contract

    def faults(some: dict) -> int:
        new = applied(script, some)
        if not new.lede or not new.close:
            return 10_000                       # an opening or a close edited away
        return len(episode_contract.check(new, kind))

    kept, left = dict(edits), faults(edits)
    again = True
    while again and kept:
        again = False
        for key in list(kept):
            without = {k: v for k, v in kept.items() if k != key}
            count = faults(without)
            if count <= left:
                kept, left, again = without, count, True
    return kept, left


def rewritten(stream, answer: str, material: str, cut_off: bool = False) -> tuple:
    """`(stream holding the edited script or None, record)`. None when no edit
    was worth making."""
    script = stream.contract_script()
    offered = parse(answer, cut_off)
    good, refused = allowed(offered, script, material)
    kept, _left = best(script, good, stream.s.kind)
    record = {"offered": len(offered), "kept": len(kept),
              "edits": {f"{t} {n}": w[:300] or CUT for (t, n), w in kept.items()},
              "left_out": (refused + [f"{t} {n}: made it no better"
                                      for t, n in good if (t, n) not in kept])[:12]}
    if not kept:
        return None, record
    new = applied(script, kept)
    return stream.holding({"lede": " ".join(new.lede), "nut_graf": " ".join(new.nut_graf),
                           "close": " ".join(new.close)},
                          [" ".join(p) for p in new.body]), record
