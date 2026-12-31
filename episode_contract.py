"""One contract for every writer (PROBLEMS.md §930, P4.3, rule:one-contract).

An episode is four parts - lede, nut graf, body, close - and "consistent"
means one thing everywhere: the same limits, counted the same way, on every
surface. Until this module each surface counted for itself: the browse
revision (`StructuredStream.violations`), the quality row's measures, the
prose frame's record (§929) and `tools/script_audit.py` each had their own
idea of a long sentence or a repeat.

`check(script)` takes the spoken sentences and their paragraph map
(`Script`) and returns every violation (`Violation`: a code to count, and a
sentence the writer can act on). It is called by the browse revision (which
asks for one rewrite from the messages), by the reader at a tap (whose codes
the quality row keeps), by `script_audit` and by the evals.

The numbers come from `episode_length.structure(kind)` and nowhere else.
Pure: no I/O, no model, never raises.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import episode_length as L

#: The violation codes, in the order `check` reports them.
CODES = ("frame_sentences", "frame_words", "body_room", "paragraph_sentences",
         "lede_lost", "close_lost", "repeat", "long_sentence",
         "unterminated_end", "close_question", "recap", "residue")
#: With `WRITE_FOR_EAR` on, `ear_rules.CODES` follow these (§980), and with
#: `STORY_FRAME` on, `frame_rules.CODES` after them (§1011), then `beat_rules.CODES`
#: with `BODY_BEATS` on (§1036).

#: A recap or a summary at the end ([speak-from-inside]); the same words
#: `episode_quality` has always counted.
RECAP = re.compile(
    r"\b(to sum up|in summary|in conclusion|the bottom line|all in all|"
    r"in short\b|so there you have it|and that'?s the story|to recap|"
    r"long story short)", re.I)

_NAMES = {"lede": "The lede", "nut_graf": "The nut graf", "close": "The close"}
_TERMINAL = re.compile(r"[.!?][\"'”’)\]]*\s*$")


@dataclass(frozen=True)
class Violation:
    code: str
    message: str
    sentence: str = ""


@dataclass
class Script:
    """The spoken sentences and where each part begins. `body` is a list of
    paragraphs, each a list of sentences. `framed` is False when the parts
    are not known (a flat list of sentences, prose without blank lines):
    then only the sentence-level checks apply."""

    lede: list = field(default_factory=list)
    nut_graf: list = field(default_factory=list)
    body: list = field(default_factory=list)
    close: list = field(default_factory=list)
    framed: bool = True
    lede_lost: bool = False
    close_lost: bool = False

    def part(self, name: str) -> list:
        return list(getattr(self, name, None) or [])

    def sentences(self) -> list:
        return (self.part("lede") + self.part("nut_graf")
                + [s for p in self.body for s in p] + self.part("close"))


def _split(text: str) -> list:
    import structured_script

    return structured_script.split_sentences(text or "")


def from_sentences(sentences) -> Script:
    """A flat list of spoken sentences (a kept script): the first is the
    lede, the last the close, the rest one body; the frame is unknown."""
    sentences = [str(s) for s in (sentences or ()) if str(s).strip()]
    if not sentences:
        return Script(framed=False)
    if len(sentences) == 1:
        return Script(lede=sentences, framed=False)
    return Script(lede=sentences[:1], body=[sentences[1:-1]] if len(sentences) > 2 else [],
                  close=sentences[-1:], framed=False)


def from_prose(text: str) -> Script:
    """A prose script, its paragraphs read off its blank lines (§929): the
    first is the lede, the second the nut graf, the last the close and those
    between the body. Fewer than four paragraphs: unframed."""
    text = re.sub(r"<<[A-Z_]+:.*?>>", "", str(text or ""), flags=re.S)
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if len(paras) < 4:
        return from_sentences([s for p in paras for s in _split(p)])
    return Script(lede=_split(paras[0]), nut_graf=_split(paras[1]),
                  body=[_split(p) for p in paras[2:-1]], close=_split(paras[-1]))


def check(script: Script, kind: str = "search") -> list:
    """Every way `script` breaks the contract, in the order of `CODES`. The
    first nine are the browse revision's request word for word (§882);
    the last three were counted only by the quality row until §930."""
    try:
        return _check(script, kind)
    except Exception:  # noqa: BLE001 - a check is never worth an episode
        return []


def _check(script: Script, kind: str) -> list:
    s = L.structure(kind)
    found: list = []
    if script.framed:
        for name in ("lede", "nut_graf", "close"):
            limit = s.section(name)
            sentences = script.part(name)
            count, words = len(sentences), L.count_words(" ".join(sentences))
            if count < limit.min_sentences or count > limit.max_sentences:
                found.append(Violation(
                    "frame_sentences",
                    f"{_NAMES[name]} is {count} sentence{'' if count == 1 else 's'}; "
                    f"it must be {limit.min_sentences} to {limit.max_sentences}."))
            if words > s.section_word_limit(name):
                found.append(Violation(
                    "frame_words", f"{_NAMES[name]} is {words} words; the most is "
                                   f"{limit.max_words}."))
        body_words = sum(L.count_words(" ".join(p)) for p in script.body)
        frame = L.count_words(" ".join(script.part("lede") + script.part("nut_graf")))
        room = s.body_room(frame)
        if body_words > room:
            found.append(Violation(
                "body_room", f"The body is {body_words} words; the most it can be "
                             f"beside this lede and nut graf is {room}."))
        _low, high = s.paragraph_sentences
        for n, paragraph in enumerate(script.body, 1):
            if paragraph and len(paragraph) > high:
                found.append(Violation(
                    "paragraph_sentences", f"Body paragraph {n} is {len(paragraph)} "
                                           f"sentences; the most is {high}."))
    if script.lede_lost:
        found.append(Violation(
            "lede_lost", "The lede was not spoken: a fact check removed it, "
                         "because it gave a score or figure the live data does "
                         "not confirm. Write a lede that says what happened "
                         "without that score or figure."))
    if script.close_lost:
        found.append(Violation(
            "close_lost", "The close was not spoken: it was missing, past its "
                          "limits, or a fact check removed it. Write a close of "
                          f"{_close_count(kind)} that gives no score or figure "
                          "the material does not state."))
    for sentence in repeats(script, kind)[:4]:
        found.append(Violation(
            "repeat", f'This sentence retells what was already said; cut it '
                      f'or say something new: "{sentence[:120]}"', sentence))
    for sentence in long_sentences(script, s.max_sentence_words)[:4]:
        found.append(Violation(
            "long_sentence", f'This sentence is {L.count_words(sentence)} words; none '
                             f'may pass {s.max_sentence_words}: "{sentence[:120]}"',
            sentence))
    found.extend(_ending(script))
    found.extend(_residue(script))
    import ear_rules

    if ear_rules.on():
        # Rhythm, figures and marks for the voice (§980), counted here so
        # every surface counts them the same way.
        found.extend(Violation(*broken) for broken in ear_rules.check(script, kind))
    import frame_rules

    if frame_rules.on():
        # How it opens and lands (§1011), counted here for the same reason.
        found.extend(Violation(*broken) for broken in frame_rules.check(script, kind))
    import beat_rules

    if beat_rules.on():
        # Whether its middle follows from itself (§1036), counted here too.
        found.extend(Violation(*broken) for broken in beat_rules.check(script, kind))
    return found


def _close_count(kind: str) -> str:
    import frame_rules

    return ("two sentences" if frame_rules.on() and frame_rules.applies_to(kind)
            else "one or two sentences")


def repeats(script: Script, kind: str = "search") -> list:
    """Body and close sentences that retell the lede, the nut graf or an
    earlier sentence (§882's measure).

    A close that pays off its lede (§1011) is made of the story's own words, so
    it is held against one sentence at a time: saying one of them again is a
    recap, picking up the subject is not."""
    import frame_rules
    import structured_script

    frame = [" ".join(script.part("lede")), " ".join(script.part("nut_graf"))]
    body = [" ".join(p) for p in script.body]
    close = script.part("close")
    if not (frame_rules.on() and frame_rules.applies_to(kind)):
        return structured_script.repeats_in(frame, body + [" ".join(close)])
    before = script.part("lede") + script.part("nut_graf") + [
        s for p in script.body for s in p]
    return structured_script.repeats_in(frame, body) + [
        s for s in close
        if any(structured_script.repeats_in([one], [s]) for one in before)]


def long_sentences(script: Script, limit: int) -> list:
    return [x for x in script.sentences() if L.count_words(x) > limit]


def _ending(script: Script) -> list:
    sentences = script.sentences()
    if not sentences:
        return []
    last = sentences[-1].rstrip()
    close = " ".join(script.part("close") or sentences[-2:])
    found = []
    if not _TERMINAL.search(last):
        found.append(Violation("unterminated_end",
                               f'The episode does not end on a whole sentence: "{last[-120:]}"',
                               last))
    elif last.rstrip("\"'”’)]").endswith("?"):
        found.append(Violation("close_question",
                               "The close is a question; end on the most concrete "
                               f'thing instead: "{last[:120]}"', last))
    if RECAP.search(close):
        found.append(Violation("recap", "The close sums up what was said; end on "
                                        f'something new instead: "{close[:120]}"'))
    return found


def _residue(script: Script) -> list:
    import spoken_text

    tokens: list = []
    for sentence in script.sentences():
        for token in spoken_text.residue(spoken_text.speakable(sentence)):
            if token not in tokens:
                tokens.append(token)
    if not tokens:
        return []
    return [Violation("residue", "These would reach the voice as something that "
                                 f"is not a word: {' '.join(tokens[:8])}")]


def codes(found) -> dict:
    """`{code: count}` for a list of violations, for a record."""
    out: dict = {}
    for v in found or ():
        out[v.code] = out.get(v.code, 0) + 1
    return out
