"""A rewrite that sends back only what it changes (PROBLEMS.md §1012).

An episode written ahead of the tap gets one rewrite when it breaks the one
contract (`ScriptGenerator._settle_structure`). Asked for the whole script
again, the writer often spent all its room thinking and the paid answer was
thrown away: six of 13 in §1011's run, five of them before a word was written.
It was also asked for two things at once: a new short fact in every part, and
to cut, add nothing and keep every other sentence word for word.

With `REWRITE_EDITS` on it is shown its script numbered by part, told which
numbers are at fault, and answers one line for each sentence it changes:

    NUT 2: The board voted to keep it open until June. Nobody objected.
    BODY 5: CUT

Code puts the lines in. A sentence nobody named cannot change, one the next
sentence points at is not cut, a fix that makes
the script no better is left out without losing the others, and an answer that
was cut off keeps the lines it finished. The short sentence each part needs
(the owner, 12.23: "Keep one per part") is made by splitting one already there,
so nothing new has to be found for it.

The script that comes out is read by the same reader as any rewrite, every
guard included. Pure: no I/O, no model. On since 2026-12-31, the owner's word;
`REWRITE_EDITS=0` asks for the whole script again and reads nothing here.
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
                f"is {ear_rules.FIGURES_A_SENTENCE}. Give the second its own sentence, or "
                "leave it out together with what it counts.")
    if code == "ear_chunk_figures" and where:
        span = at if len(where) == 1 else f"{where[0]} to {where[-1]}"
        return (f"{span}: more than {ear_rules.FIGURES_A_CHUNK} figures close "
                "together. Leave out the one the story needs least, together with "
                "what it counts.")
    if code.startswith("beat_"):
        import beat_rules

        return beat_rules.fault(code, where) or (
            f"{at}: {violation.message}" if at else violation.message)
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
    import beat_rules

    joining = beat_rules.JOINING if beat_rules.on() else ""
    return f"""{faults}

Fix these and nothing else. Answer with one line for each sentence you change, \
starting with its part and number as the script above has them, and write \
nothing else. After the colon go the new words, as one sentence or two, or the \
word {CUT} to take the sentence out.

A sentence you do not answer for stays exactly as it is, so change as few as \
you can. One change can fix two faults.
Nothing new has to be found. A short sentence is already in the script, inside a \
longer one: "The board voted on Tuesday to keep the library open until June, and \
nobody objected." becomes "The board voted on Tuesday to keep the library open \
until June. Nobody objected."
What you write says what the old sentence said, less what you leave out, and \
nothing more.{joining} Every piece is a whole sentence that makes sense alone, never the \
end of one ("At the United Nations." "Until the test is done."), and never one \
that only repeats or comments on what was just said ("Those four got it."). Look \
at every part named above: most have a sentence that splits or shortens well. \
Leave one only when none does, because a true, natural sentence comes before the \
rhythm.
{_room(stream.s.kind)} Where a split would pass that, cut or shorten instead.
The first fix that works is good enough: this is small work, so do not weigh \
several."""


# --- the answer ----------------------------------------------------------------

_LINE = re.compile(r"^[\s\[*\-]*(LEDE|NUT|BODY|CLOSE)\s*:?\s*(\d+)\]?\**\s*[:.]\**\s*(.*)$", re.I)
_FIGURE = re.compile(r"\d[\d,]*(?:\.\d+)?")
#: A figure and the word it counts: "350 drones", "733,000 gallons".
_COUNTED = re.compile(r"(?<![\w$.])(\d[\d,]*(?:\.\d+)?)[ -]"
                      r"(?!(?:from|with|after|before|over|when|that|this|than|into|"
                      r"percent|against|during|left|last)\b)([a-z]{4,})")
#: A clause that needs another ("Until the test is done.", "Without its upper
#: stage."): with no comma there is none.
_HALF = re.compile(r"^(?:until|without|because|although|though|while|when|if|since|"
                   r"which|who|whose)\b[^,?]*$", re.I)
#: "At the United Nations.": a place or a time and nothing said about it. Five
#: words at most, none of them doing anything a reader could name by its form.
_WHERE = re.compile(r"^(?:at|in|on|from|by|with)\s+(?:the|a|an|its|his|her|their)\s+"
                    r"(?:[\w'-]+\s*){1,3}$", re.I)
#: The most figures a lede may hold before losing one is a fair fix.
LEDE_FIGURES = 2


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


def _told(text: str) -> set:
    """The figures a listener is given, a score whole ("17-13", "17 to 13"):
    a 17 and a 13 said of something else are not it. Dates are not figures."""
    import figure_guard

    text = figure_guard._without_scaffolding(str(text or ""))
    text = re.sub(r"(?<=\d)\s*(?:[-–]|\bto\b)\s*(?=\d)", "-", text)
    return {x.replace(",", "") for x in
            re.findall(r"\d[\d,]*(?:\.\d+)?(?:-\d[\d,]*(?:\.\d+)?)*", text)}


def _half(sentence: str) -> bool:
    said = sentence.strip().rstrip(".!\"'”’")
    return bool(_HALF.match(said) or _WHERE.match(said))


def _miscounts(old: str, new: str) -> str:
    """The word whose figure went while it stayed, or "": "55 missiles and
    nearly 350 drones" became "55 missiles and drones", which is not true
    (§1012, both tries)."""
    left = _figures(new)
    for figure, word in _COUNTED.findall(old):
        if figure.replace(",", "") not in left and re.search(
                rf"\b{re.escape(word)}\b", new, re.I):
            return word
    return ""


#: A sentence that opens by pointing at the one before it: "That lets it track
#: them", "So they turned back". "It" and "they" too, but see `strands`.
#: "This week" and "so far" point at the calendar, not at a sentence.
_POINTS = re.compile(r"^[\"'“‘]?(?!(?:this|that) (?:week|weekend|month|year|season|morning|"
                     r"afternoon|evening|time|spring|summer|autumn|fall|winter)\b|so far\b|"
                     r"such is\b)(?P<at>that|this|these|those|so|such|he|she|it|they|his|her|its|"
                     r"their)(?:['’](?:s|re|d|ll|ve))?\b", re.I)
_PEOPLE = {"his": "he", "her": "she", "its": "it", "their": "they"}


def strands(edits: dict, script) -> list:
    """The cuts that leave the next sentence pointing at nothing. "The company
    would keep its chips" was cut and "That lets it track where they end up" was
    left pointing at cancelled orders (§1041). A run of sentences about "he"
    loses one safely: the one before still says who."""
    out = []
    order = places(script)
    for at, (tag, n, _p, old) in enumerate(order[:-1]):
        if edits.get((tag, n)) != "":
            continue
        after = next(((t, m, edits.get((t, m), s)) for t, m, _q, s in order[at + 1:]
                      if edits.get((t, m), s)), None)
        found = after and _POINTS.match(after[2])
        if not found:
            continue
        word = found["at"].lower()
        word = _PEOPLE.get(word, word)
        mine = _POINTS.match(old)
        same = mine and _PEOPLE.get(mine["at"].lower(), mine["at"].lower()) == word
        person = word in ("he", "she", "it", "they")
        # A new part's "they" is the episode's subject, not the last sentence's.
        if not (person and (same or after[0] != tag)):
            out.append((tag, n))
    return out


def allowed(edits: dict, script, material: str) -> tuple:
    """`(edits, why others were left out)`: an edit is for a sentence that is
    there (or the next one in its part), says something new, is speech, and
    gives no figure that neither the script nor the material holds."""
    from structured_script import leaks_structure, split_sentences

    import beat_rules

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
        elif any(_half(s) and s not in here.get((tag, n), "")
                 for s in split_sentences(words)):
            out.append(f"{name}: not a whole sentence")
        elif words and _miscounts(here.get((tag, n), ""), words):
            out.append(f"{name}: a figure went and what it counts stayed")
        elif (tag == "LEDE" and _keeps_its_figures(script)
              and _told(here.get((tag, n), "")) - _told(_without(here, edits, (tag, n)) + words)):
            out.append(f"{name}: the lede lost its figure")
        elif beat_rules.on() and beat_rules.claims_a_cause(here.get((tag, n), ""), words):
            out.append(f"{name}: a cause the script did not give")
        elif _figures(words) - known:
            out.append(f"{name}: a figure nothing holds")
        else:
            keep[(tag, n)] = words
    # Again until none is left: a sentence put back may point at the cut before it.
    while left := strands(keep, script):
        for key in left:
            del keep[key]
            out.append(f"{key[0]} {key[1]}: the next sentence points at it")
    return keep, out


def _keeps_its_figures(script) -> bool:
    """A score or a price in the lede is the news: it may move to a sentence of
    its own and never go, unless the lede holds more than two."""
    import ear_rules

    return sum(ear_rules.figures(s) for s in script.lede) <= LEDE_FIGURES


def _without(here: dict, edits: dict, key: tuple) -> str:
    """Every other sentence as it would then read."""
    return " ".join(edits.get(k, s) for k, s in here.items() if k != key) + " "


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

    told = _told(" ".join(script.lede)) if _keeps_its_figures(script) else set()

    def faults(some: dict) -> int:
        new = applied(script, some)
        count = len(episode_contract.check(new, kind))
        # An opening or a close edited away, or a lede whose score moved to an
        # edit that was then left out. Never worth it, and still counted, so
        # taking a good edit away never looks as good as taking the bad one.
        if not new.lede or not new.close or told - _told(" ".join(new.lede)) \
                or strands(some, script):
            return 10_000 + count
        return count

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
              # With its words: without them the second run could not say why
              # the same two sentences were refused in try after try.
              "left_out": (refused + [f"{t} {n}: made it no better: {w[:120] or CUT}"
                                      for (t, n), w in good.items()
                                      if (t, n) not in kept])[:12]}
    if not kept:
        return None, record
    new = applied(script, kept)
    return stream.holding({"lede": " ".join(new.lede), "nut_graf": " ".join(new.nut_graf),
                           "close": " ".join(new.close)},
                          [" ".join(p) for p in new.body]), record
