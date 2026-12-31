"""The middle of an episode: one angle, two or three beats, sentences that
follow from each other (PROBLEMS.md §1036, `docs/BODY_STORYTELLING_PLAN.md`).

The body was a list. The writer was told each paragraph "stands alone", so
nothing in one leaned on the one before; and the rhythm (§980) asked the body
for short sentences that said one thing and stopped. In December's scripts
about three body sentences in ten shared nothing with the sentence before.

One switch, `BODY_BEATS`, **off** until the owner has compared the two. It needs
`WRITE_FOR_EAR`. Off, nothing here is read and every prompt, limit and check is
what it was, byte for byte. On:

* the points a browse writer lists before its body become beats: a claim, the
  facts behind it and what it means for the angle, in an order the story's
  shape gives. They stay after the nut graf, so a tap waits for nothing new;
* the body's sentence rules are said in the house rules and each request;
* the rhythm is loosened **in the body only** (the owner, 12.31: "Loosen the
  body only"): no short sentence asked of it, long ones may run, and the
  episode may average `AVERAGE_WORDS`. One figure to a sentence, `MAX_WORDS`,
  and a short sentence in the other three parts all stand.

A topic's daily top five has no beats: five stories share no one angle.
Pure: no model, no I/O past reading `beat_rules.json` once.
"""
from __future__ import annotations

import contextlib
import json
import logging
import pathlib
from contextvars import ContextVar
from typing import Optional

log = logging.getLogger(__name__)

def _config() -> dict:
    try:
        path = pathlib.Path(__file__).resolve().parent / "beat_rules.json"
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("could not read beat_rules.json; the shipped limits stand and "
                    "no phrase is checked", exc_info=True)
        return {}


PHRASES = _config()
_LIMITS = {"beats": [2, 3], "average_words": 17, "unlinked_run": 3,
           "same_shape_run": 3, "extra_switches": 1, **(PHRASES.get("limits") or {})}
BEATS = tuple(_LIMITS["beats"])
#: The episode's average with the body loosened; `ear_rules.AVERAGE_WORDS`
#: without.
AVERAGE_WORDS = _LIMITS["average_words"]
#: This many joins running with nothing to link them is a list.
UNLINKED_RUN = _LIMITS["unlinked_run"]
#: This many sentences running built as a name, "is" or "has", and a fact.
SAME_SHAPE_RUN = _LIMITS["same_shape_run"]
#: How much of a planning line is kept on the quality row.
KEPT_CHARACTERS = 300

_forced: ContextVar[Optional[bool]] = ContextVar("body_beats", default=None)


def on() -> bool:
    """Whether bodies are written in beats, here and now."""
    import ear_rules

    if not ear_rules.on():
        return False
    forced = _forced.get()
    if forced is not None:
        return forced
    from config import settings

    return bool(getattr(settings, "body_beats", False))


@contextlib.contextmanager
def using(value: bool):
    """`BODY_BEATS` as `value` inside the block, for a comparison."""
    token = _forced.set(bool(value))
    try:
        yield
    finally:
        _forced.reset(token)


def applies_to(kind: str) -> bool:
    """Whether an episode of `kind` is one angle told in beats: every kind but
    the top five."""
    import episode_length

    return kind != episode_length.ROUNDUP


# --- what the writer is told ----------------------------------------------------

#: The two lines of the house rules these replace, and what they become.
HOUSE = (
    ("""The body is \
short paragraphs, one point each, most important first. Each stands on its \
own, so any of them can be cut from the bottom without breaking what follows.""",
     """The body is \
short paragraphs, each one beat of the same story: a claim, what shows it, and \
what it means. A beat leans on what came before it and never on what comes \
after, because a long body is cut from the bottom."""),
    ("""Causation lives inside a \
paragraph and between the lede and the nut graf. Facts in time order, or \
source by source, are a list; causation is a story.""",
     """It runs from each \
sentence to the next and from each beat to the next. Facts in time order, or \
source by source, are a list; causation is a story."""),
)


def note() -> str:
    """The body's sentence rules, for the house rules: fixed text, so the
    cached block never moves. Each with its reason."""
    return """\
- **The body follows one angle.** The angle is the tension or the question this \
episode answers; when they asked something, it is what they asked. A fact is in \
the body only if the material lets you finish "which means ..." for that angle. \
One that is true and does not move it is left out: put it in and the story \
turns back into a list.
- **Each sentence follows from the one before**, because a listener can't \
re-read:
  - Open on something already said and end on what is new.
  - Link by cause, by contrast, by what came of it, or by staying on the same \
subject. Only a link the material gives. Two facts side by side are not cause \
and effect, and a "because" of your own is an invention: keep them on one \
subject, or leave one out.
  - Finish one side, person or idea before the next, and say what carries you \
across. Going back and forth makes them find their place every time.
  - Explain before you use. If B only makes sense because of A, A comes first.
  - Three or more names in a row are a list. Say what they come to, or give the \
count and the one that matters most.
  - The exact figure or date, or drop the clause: never "a long stretch", "a \
number of", "in recent weeks".
  - Someone's first mention is their full name, and who they are.
  - Tense says what has happened and what hasn't. Never say it about the story: \
"the game has not been played yet".
  - Never three sentences in a row built as a name, "is" or "has", and a fact.
- A made-up story, as a list and then told. Learn the move, never the facts:
  - A list: "The old bridge carries 9 buses an hour. The ferry runs twice a day. \
The mayor was re-elected in May. The council closed the bridge on Monday over a \
crack in one of its piers. The ferry is the only other way across."
  - Told: "The council closed the old bridge on Monday over a crack in one of its \
piers. It carried 9 buses an hour, and now the only way across is a ferry that \
runs twice a day." The mayor moved nothing, so the mayor is gone.
- The close gives no figure, time or place the lede gave.
- A topic's top five is five stories: this binds each one, never the five together.
"""


#: The order the beats come in, by the brief's story shape, over its signed
#: outline (`episode_intelligence.STRUCTURES`). A shape with an outline of its
#: own that fits none of the plan's orders keeps it: historical, trend,
#: profile, comparison, in_progress. So does `general`, which has none.
ORDER = {
    "sports_preview": "what favours the side the material favours; what could "
                      "upset it; the matchup or the fact that decides it",
    "sports_recap": "the turning point; why it went that way; what it changes",
    "breaking": "what is new; why it happened; who it affects",
    "business": "the move; what drove it, credited to whoever says so; what it "
                "comes to, or a dated event the material says will settle it",
    # The lede has already answered: a body that opens on the answer repeats it.
    "explainer": "how it works; a real case of it; where it stops being true",
}


def shape_note(brief, kind: str = "search") -> str:
    """After a story's outline (`build_structure_note`); "" while off."""
    if not on() or not applies_to(kind):
        return ""
    shape = getattr(brief, "structure", "") or ""
    if shape == "general" and getattr(brief, "live_domain", "") == "markets":
        shape = "business"
    order = ORDER.get(shape)
    if not order:
        return ""
    return (f"Its beats, in this order: {order}. A beat with nothing real behind "
            "it is dropped, never filled.\n")


def field() -> str:
    """The name of the planning field a browse writer lists its beats in."""
    return "beats"


def angle_what() -> str:
    return ("one sentence, never spoken: the tension or the question this "
            "episode\n  answers. Decide it first; everything after it serves it.")


def nut_what() -> str:
    return ("It gives the angle in\n  words for the listener: what is at stake, "
            "and why now.")


def beats_what(body: str) -> str:
    low, high = BEATS
    return (f"never spoken. {low} or {high}, in the order the body tells them, one "
            "line each:\n  STAKES, CAUSE, EVIDENCE or COMPLICATION, then the claim, "
            "the facts it uses,\n  and \"which means\" what it changes for the angle. "
            "Take the meaning from the\n  material. A fact you can't finish that "
            f"for is left out here, before the\n  {body} is written.")


def body_what(low: int, high: int, target: int, most: int) -> str:
    return (f"one paragraph for each beat, in that order, {low} to {high} sentences: "
            "the\n  claim, what shows it, what it means. Each sentence follows from "
            "the one before,\n  and a beat opens on what the last one left. The last "
            "beat is cut first when the\n  episode runs long, so nothing may lean on "
            f"it. Aim for about {target} words in all,\n  never more than {most}. A thin "
            "body is fine: on a quiet day one beat, or none, is\n  the right answer. "
            "Never retell the lede or the nut graf, never give a fact, name\n  or "
            "figure a second time.")


def prose_body(words: int) -> str:
    """The body of a writer that answers in plain text (search, Go Deeper):
    its length was chosen, so past two minutes it has as many beats as fit."""
    low, high = BEATS
    count = f"{low} or {high} beats" if words <= 220 else "beats"
    return (f"about {words} words, in {count}, a paragraph\n  each: the claim, what "
            "shows it, what it means for what they asked. Each sentence\n  follows "
            "from the one before, and each beat from the last.")


#: What the body's looser rhythm changes in `ear_rules.note()`.
RHYTHM_IN_THE_RULES = (
    ("Sentences average 11 or 12 words, never more than 14 over the episode. None "
     "passes 24. Each of the four parts has at least one sentence of 6 words or "
     "fewer, and it says something:",
     f"Sentences average 12 to 14 words, never more than {AVERAGE_WORDS} over the "
     "episode. None passes 24. The lede, the nut graf and the close each have at "
     "least one sentence of 6 words or fewer, and it says something:"),
    ("After a long one, a short one.",
     "After a long one, a short one. The body alone is let off both: a sentence "
     "there may be long when it carries what happened and what came of it."),
)


def rhythm(landing: str = "") -> str:
    """`ear_rules.reminder()` with the body let off its short sentence and the
    limit on long ones running."""
    import ear_rules as E

    return ("The rhythm, part by part. The opening, the second paragraph and the "
            f"last paragraph each have one sentence of {E.SHORT_WORDS} words or "
            "fewer. One is enough. It carries a fact the sentences around it do "
            'not: "For 6 days nothing moved." "The vote was unanimous." Never one '
            "that says again what was just said, sums it up or comments on it. "
            "The body needs none, and its sentences may run long, up to "
            f"{E.MAX_WORDS} words, when they carry a link: because, so, but, which. "
            "A short one there is for a turn, never for the count. " + landing +
            f"Outside the body, no three sentences running over {E.LONG_WORDS} "
            f"words. The whole episode averages {AVERAGE_WORDS} words a sentence at "
            "most. One number to a sentence: a second number starts a second "
            "sentence.")
