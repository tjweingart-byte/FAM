"""How an episode opens and how it lands (PROBLEMS.md §1010,
`docs/EPISODE_STRUCTURE_PLAN.md`).

The lede makes a promise and the close pays it off. The close used to be told
to end on "a last concrete detail" and that repeating the lede is a recap, so
half of December's episodes stopped on a side fact: "Holiday trading is thin."

One switch, `STORY_FRAME`, **off** until the owner has compared the two. It
needs `WRITE_FOR_EAR`: it is laid over that writing and shown by examples in
that rhythm (`examples/frame/`). Off, nothing here is read and every prompt,
limit and check is what it was, byte for byte. On:

* the one definition of the close (`script_generator.the_close`) is this one,
  so every writer that asks for it says the same thing;
* the lede is described here, for the house rules and each request;
* `check()` joins `episode_contract.check`, so the one revision an episode
  written ahead already gets is asked to fix what it finds. At a tap nothing
  is rewritten or dropped: the breaks are counted.

A topic's daily top five keeps its own close: five stories share no one lede.
Pure: no model, no I/O past reading the phrase list once.
"""
from __future__ import annotations

import contextlib
import json
import logging
import pathlib
import re
from contextvars import ContextVar
from typing import Optional

log = logging.getLogger(__name__)

#: The lede's first sentence, and the whole of it.
FIRST_WORDS = 20
LEDE_WORDS = 30
LEDE_FIGURES = 1
#: The close, and its last line.
CLOSE_SENTENCES = 2
LANDING_WORDS = (5, 12)
#: As the structure's own limits have (`section_word_tolerance`): a word or
#: two over is not worth a rewrite.
TOLERANCE = 0.1

CODES = ("frame_lede_first", "frame_lede_words", "frame_lede_figures",
         "frame_lede_phrase", "frame_close_count", "frame_landing_words",
         "frame_landing_end", "frame_landing_figure", "frame_callback",
         "frame_close_phrase")

_forced: ContextVar[Optional[bool]] = ContextVar("story_frame", default=None)


def on() -> bool:
    """Whether episodes open and land this way, here and now."""
    import ear_rules

    if not ear_rules.on():
        return False
    forced = _forced.get()
    if forced is not None:
        return forced
    from config import settings

    return bool(getattr(settings, "story_frame", False))


@contextlib.contextmanager
def using(value: bool):
    """`STORY_FRAME` as `value` inside the block, for a comparison."""
    token = _forced.set(bool(value))
    try:
        yield
    finally:
        _forced.reset(token)


def _phrases() -> dict:
    try:
        path = pathlib.Path(__file__).resolve().parent / "frame_phrases.json"
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("could not read frame_phrases.json; no phrase is checked",
                    exc_info=True)
        return {}


PHRASES = _phrases()


def _listed(name: str) -> str:
    return ", ".join(f'"{p}"' for p in PHRASES.get(name) or ())


# --- what the writer is told ----------------------------------------------------

def applies_to(kind: str) -> bool:
    """Whether `kind`'s close pays off its lede: every kind but the top five."""
    import episode_length

    return kind != episode_length.ROUNDUP


def close_what() -> str:
    """The close, after "The close is 2 sentences: "."""
    low, high = LANDING_WORDS
    return (
        "it pays off the lede. The first says what the lede's news comes to: "
        "what it leaves people with, what it means for the listener where it "
        "touches them, or the one dated thing still to come that will settle "
        "it, when the material gives the date. The second is the last line, "
        f"{low} to {high} words: a plain statement about the lede's own subject "
        "that sounds like an ending, with no new fact or figure in it, its "
        "weight on its last word. It goes one step past the first sentence and "
        "never says it again in other words. Picking up the lede's subject and leaving it "
        "somewhere new is a callback, and it is wanted; listing the facts "
        "again is a recap, and it is not. Both sentences lean only on the lede "
        "and the nut graf, because the body before them may be cut, and claim no "
        "more than the material does. Never stop "
        "on a side detail, a schedule or a price that settles nothing, and "
        "never on a line that would close any other story as well. Never a "
        "question, a forecast or a tease.")


def note() -> str:
    """For the house rules: fixed text, so the cached block never moves."""
    return f"""\
- **The lede is a promise.** Its first sentence gives the news, the stakes or \
the answer in {FIRST_WORDS} words or fewer, the subject and its verb early. If \
they asked a question, that sentence answers it. The whole lede is at most \
{LEDE_WORDS} words with at most one figure, and makes sense to somebody who \
never saw a title: no name without who they are, no "said \
so" or "all four" with nothing before it.
- **The nut graf turns it.** Why it matters to the listener, and, where the \
material has one, the "but": what makes this less simple than it sounded.
- Never in a lede: {_listed("lede")}, or "So" as its first word.
"""


def ending_note() -> str:
    """For the house rules, under how it ends: what stopping looks like and
    what landing looks like. Invented stories, said to be so."""
    return f"""\
- The difference between stopping and landing, in three made-up stories. \
Learn the move and never the words or the facts:
  - A company's shares fell after a good quarter. Stopping: "Holiday trading is \
thin." Landing: "The best quarter it ever had still wasn't good enough. \
Investors were buying the next one."
  - A team won. Stopping: "They play Miami on Friday." Landing: "On \
Friday a team that lost eleven straight in November plays for a place in the \
playoffs. One win is all it needs."
  - A loan plan was struck down. Stopping: "The department is reviewing its \
options." Landing: "A new plan is due on March 1, and nobody's payment changes \
before it. Until then the old bills stand."
- Never in a close: {_listed("close")}, or "for now" as its last words.
"""


def lede_field() -> str:
    """The lede, where a request describes the parts and has given its whole
    length."""
    return (f"the first sentence at most {FIRST_WORDS} words: the news, the stakes or the answer, the subject "
            "and its verb early. It must make sense to somebody who never saw "
            "a title. At most one figure, and no name without who they are")


#: How each story shape opens and lands, over its signed outline
#: (`episode_intelligence.STRUCTURES`, the plan's menu). An outline's landing
#: fact is the first closing sentence's; the last line brings it home.
_NEWS = ("open on the news itself, newest first, or on what is at stake",
         "what it leaves the people in it with, or the one dated thing still "
         "to come that settles it")
_IDEA = ("open on the answer, or on the one fact that makes it surprising",
         "what follows from it for the listener, or the lede's own image seen "
         "again now that they understand it")
MENU = {
    "breaking": _NEWS,
    "business": ("open on the tension: what moved, and what was odd about it",
                 "what the move comes to for the people it touches, or the dated "
                 "report or decision that settles it; never advice"),
    "sports_recap": ("open on the result and what it means, or the moment that "
                     "decided it, the score by the second sentence",
                     "the lede's moment again and what it did to the season; the "
                     "next game only where something rides on it"),
    "sports_preview": ("open on what is at stake and when it starts",
                       "the matchup it turns on, or what the winner walks away "
                       "with"),
    "in_progress": ("open on how it stands right now, with its time",
                    "what is still open, said as a fact about the world, and when "
                    "it is settled if the material says when"),
    "explainer": _IDEA, "historical": _IDEA, "trend": _IDEA,
    "profile": _IDEA, "comparison": _IDEA,
}


def shape_note(shape: str, kind: str = "search") -> str:
    """After a story's outline (`build_structure_note`); "" while off."""
    menu = MENU.get(shape) if on() and applies_to(kind) else None
    if not menu:
        return ""
    return (f"For this one, {menu[0]}. Where that outline says what to land on, "
            "it is what the first closing sentence is made of, never the last "
            f"line. Close on {menu[1]}.\n")


# --- the check --------------------------------------------------------------------

_LOOSE_END = frozenset("""about above across after against along among around as
at before behind below beneath beside between beyond by down during for from in
into like of off on onto out over past since than through to toward towards
under until up upon with within without said says say the a an and but or
""".split())
_WORD = re.compile(r"[A-Za-z][A-Za-z'’]*|\d[\d,.]*")


def _count(text: str) -> int:
    import episode_length

    return episode_length.count_words(text)


def _plain(text: str) -> str:
    return " ".join(str(text or "").replace("’", "'").lower().split())


def held(text: str, name: str) -> list:
    """The listed phrases `text` says."""
    said = _plain(text)
    return [p for p in PHRASES.get(name) or ()
            if re.search(rf"(?<!\w){re.escape(p)}(?!\w)", said)]


def _close(script) -> list:
    """The close without the data provider's credit, which code says last."""
    said = [s for s in script.part("close") if str(s).strip()]
    while said and "powered by tiingo" in said[-1].lower():
        said.pop()
    return said


def _stems(text: str) -> set:
    """Its content words, short names too, cut to where endings differ."""
    import structured_script

    words = structured_script.content_words(text) | {
        w.lower() for w in re.findall(r"\b[A-Z][A-Za-z]{1,2}\b", str(text or ""))}
    words = {re.sub(r"'s?$", "", w) for w in words} - structured_script._STOP
    return {w[:5] for w in words}


def _numbers(text: str) -> set:
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,.]*", str(text))}


def check(script, kind: str = "search") -> list:
    """Every way an `episode_contract.Script` breaks the frame, as
    `(code, message, sentence)`. Only of a script whose parts are known."""
    import ear_rules

    if not script.framed:
        return []
    found: list = []
    lede = [s for s in script.part("lede") if str(s).strip()]
    if lede:
        first, whole = lede[0], " ".join(lede)
        if _count(first) > FIRST_WORDS * (1 + TOLERANCE):
            found.append(("frame_lede_first",
                          f"The first sentence is {_count(first)} words; the most is "
                          f"{FIRST_WORDS}. Give the news in it and move the rest to the "
                          f'next: "{first[:120]}"', first))
        if _count(whole) > LEDE_WORDS * (1 + TOLERANCE):
            found.append(("frame_lede_words",
                          f"The lede is {_count(whole)} words; the most is {LEDE_WORDS}. "
                          "Move what is not the news into the nut graf.", ""))
        if sum(ear_rules.figures(s) for s in lede) > LEDE_FIGURES:
            found.append(("frame_lede_figures",
                          "The lede has more than one figure; keep the one that is "
                          "the story.", ""))
        phrases = held(whole, "lede")
        opener = (_WORD.findall(first) or [""])[0].lower()
        if opener in (PHRASES.get("lede_first_word") or ()):
            phrases.append(f"{opener} as the first word")
        if phrases:
            found.append(("frame_lede_phrase",
                          f"The lede warms up ({phrases[0]}); open on the news.", first))
    close = _close(script)
    if not close or not applies_to(kind):
        return found
    whole, landing = " ".join(close), close[-1]
    if len(close) != CLOSE_SENTENCES:
        found.append(("frame_close_count",
                      f"The close is {len(close)} sentence{'' if len(close) == 1 else 's'}; "
                      f"it is exactly {CLOSE_SENTENCES}: what the lede's news comes to, "
                      "then a short last line.", ""))
    low, high = LANDING_WORDS
    if not low <= _count(landing) <= high:
        found.append(("frame_landing_words",
                      f"The last line is {_count(landing)} words; it is {low} to {high}: "
                      f'"{landing[:120]}"', landing))
    words = _WORD.findall(landing)
    last = words[-1].lower() if words else ""
    if last and (last in _LOOSE_END or last[0].isdigit()):
        found.append(("frame_landing_end",
                      f'The last line ends on "{last}"; end it on the word that '
                      f'matters: "{landing[:120]}"', landing))
    earlier = " ".join(s for s in script.sentences() if s != landing)
    fresh = _numbers(landing) - _numbers(earlier)
    if fresh:
        found.append(("frame_landing_figure",
                      f"The last line gives a new figure ({sorted(fresh)[0]}); say it "
                      "earlier or leave it out.", landing))
    if lede and not _stems(whole) & _stems(" ".join(lede)):
        found.append(("frame_callback",
                      "The close never comes back to the lede's subject; say what "
                      f'the lede\'s news comes to: "{whole[:160]}"', ""))
    phrases = held(whole, "close")
    ending = _plain(landing).rstrip(".!?\"')")
    phrases += [f"{p} as the last words" for p in PHRASES.get("close_last_words") or ()
                if ending.endswith(" " + p)]
    if phrases:
        found.append(("frame_close_phrase",
                      f'The close says "{phrases[0]}"; say something only this story '
                      "could end on.", ""))
    return found


#: What the plan calls a turn. Asked for, counted, never forced: a required
#: slot made the writer invent something to fill it (rule:depth-not-words).
_TURN = re.compile(r"\b(but|yet|still|except|instead|though|although|however|"
                   r"even so|until|only)\b", re.I)


def measure(script, kind: str = "search") -> dict:
    """The numbers behind the rules, for a report: what broke, and what is
    only counted - the turn, "but" against "and", the listed words."""
    sentences = script.sentences()
    if not sentences:
        return {}
    text = " ".join(sentences)
    close = _close(script)
    buts, ands = (len(re.findall(rf"\b{w}\b", text, re.I)) for w in ("but", "and"))
    return {"broken": sorted({code for code, _m, _s in check(script, kind)}),
            "turn": bool(_TURN.search(" ".join(sentences[1:]))),
            "but_per_100_and": round(100 * buts / ands) if ands else None,
            "flagged_words": held(text, "anywhere"),
            "close": " ".join(close)}
