"""The middle of an episode: one angle, two or three beats, sentences that
follow from each other (PROBLEMS.md §1041, `docs/BODY_STORYTELLING_PLAN.md`).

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
  and a short sentence in the other three parts all stand;
* `check()` joins `episode_contract.check`, so the one rewrite an episode
  written ahead already gets is asked to fix what it finds. At a tap nothing is
  rewritten: the breaks are counted. `warnings()` is counted and never asked
  for, because it guesses.

A topic's daily top five has no beats: five stories share no one angle.
What a sentence is about is guessed from its capitalised words; retrieval keeps
no list of names. Pure: no model, no I/O past reading `beat_rules.json` once.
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


def _config() -> dict:
    try:
        path = pathlib.Path(__file__).resolve().parent / "beat_rules.json"
        rules = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(rules, dict):
            raise ValueError("beat_rules.json is not an object")
        return rules
    except (OSError, ValueError):
        log.warning("could not read beat_rules.json; the shipped limits stand and "
                    "no phrase is checked", exc_info=True)
        return {}


def _limits(shipped: dict, given) -> dict:
    """`shipped` with every limit of the same shape `given` holds. The checks
    are imported on every episode, switch or no switch, so a slip in the file
    may cost a limit and never the app."""
    def number(x) -> bool:
        return isinstance(x, (int, float)) and not isinstance(x, bool)

    out = dict(shipped)
    for name, value in (given.items() if isinstance(given, dict) else ()):
        was = shipped.get(name)
        if number(was) and number(value) or (
                isinstance(was, list) and isinstance(value, list)
                and len(was) == len(value) and all(map(number, value))):
            out[name] = value
        elif name in shipped:
            log.warning("beat_rules.json: %s is not like %r; that stands", name, was)
    return out


PHRASES = _config()
_LIMITS = _limits({"beats": [2, 3], "beat_sentences": 3, "body_words": [80, 120],
           "episode_words": 170,
           "average_words": 17, "unlinked_run": 3, "said_again": [3, 0.75],
           "same_shape_run": 3, "extra_switches": 1}, PHRASES.get("limits"))
BEATS = tuple(_LIMITS["beats"])
#: The plan's three. At five, the first comparison's bodies ran to 105 words
#: beside today's 74, and what they had room for was saying things again.
BEAT_SENTENCES = _LIMITS["beat_sentences"]
BODY_WORDS = tuple(_LIMITS["body_words"])
EPISODE_WORDS = _LIMITS["episode_words"]
#: The episode's average with the body loosened; `ear_rules.AVERAGE_WORDS`
#: without.
AVERAGE_WORDS = _LIMITS["average_words"]
#: This many joins running with nothing to link them is a list.
UNLINKED_RUN = _LIMITS["unlinked_run"]
#: This many sentences running built as a name, "is" or "has", and a fact.
SAME_SHAPE_RUN = _LIMITS["same_shape_run"]
#: How much of a planning line is kept on the quality row.
KEPT_CHARACTERS = 300

#: What a rewrite is asked to fix, and what is only counted.
CODES = ("beat_unlinked", "beat_count", "beat_again", "beat_close_figure", "beat_phrase")
WARNINGS = ("beat_switches", "beat_same_shape", "beat_surname")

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
    """Whether an episode of `kind` is one angle told in beats: the kinds
    written ahead or opened from a tile, but the top five. Not search or Go
    Deeper: they plan nothing before they speak, and all three searches in the
    first comparison came out worse."""
    import episode_length

    return kind in episode_length.COVERED_KINDS and kind != episode_length.ROUNDUP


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
- **Say each thing once.** The next game, the price, who is out: it has one \
place in the episode, and coming back to it is not a link. What the body will \
tell, the nut graf leaves to it; what the close will tell, the body does.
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
  - Never count or rank anything the material does not: "the third this year" is \
a fact somebody has to have reported.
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
            "and why now. The facts that\n  show it wait for the body.")


def beats_what(body: str) -> str:
    low, high = BEATS
    return (f"never spoken. {low}, or {high} when the story needs it, in the order the body tells them, one "
            "line each:\n  STAKES, CAUSE, EVIDENCE or COMPLICATION, then the claim, "
            "the facts it uses,\n  and \"which means\" what it changes for the angle. "
            "Take the meaning from the\n  material. A fact you can't finish that "
            f"for is left out here, before the\n  {body} is written.")


def body_what(low: int, high: int) -> str:
    target, most = BODY_WORDS
    return (f"one paragraph for each beat, in that order, {low} to {high} sentences: "
            "the\n  claim and what shows it. The meaning chose the facts; say it only "
            "where a listener\n  would miss it, never as a remark. Each sentence follows from "
            "the one before,\n  and a beat opens on what the last one left. The last "
            "beat is cut first when the\n  episode runs long, so nothing may lean on "
            f"it. Aim for about {target} words in all,\n  never more than {most}. A thin "
            "body is fine: on a quiet day one beat, or none, is\n  the right answer. "
            "Never retell the lede or the nut graf, never give a fact, name\n  or "
            "figure a second time.")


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


# --- reading the body -------------------------------------------------------------

#: A word that ties a sentence to the one before it, wherever it stands.
_LINK = re.compile(
    r"\b(?:so|because|but|yet|still|however|though|although|therefore|instead|"
    r"which|that's why|as a result|even so|meanwhile|too|also|until then|since then|"
    r"either|neither|otherwise|despite|unlike|the same)\b"
    r"|\b(?:it|him|her|them)\W*$", re.I)
#: ... and one that does only as the sentence opens.
_OPENS = re.compile(r"^\W*(?:and|then|now|after|before|when|while|until|once|if|"
                    r"with|without|by|in turn|for that|there|here|"
                    r"\w+ (?:minutes|hours|days|weeks|months|years) (?:later|earlier))\b", re.I)
#: A pronoun or a pointer among the first words: the sentence before is what it
#: points at.
_BACK = re.compile(r"^\W*(?:[\w'’-]+\s+){0,4}?(?:he|she|it|they|him|them|his|her|its|"
                   r"their|this|that|these|those|both|each|one|ones|another|he's|she's|it's|"
                   r"they're|that's)\b", re.I)
_NAME = re.compile(r"\b[A-Z][\w'’-]*(?:\s+[A-Z][\w'’-]*)*")


def _stems(text: str) -> set:
    """Its content words and names, cut to where endings differ."""
    import structured_script

    words = structured_script.content_words(text) | {
        w.lower() for w in re.findall(r"\b[A-Z][A-Za-z]+\b", str(text or ""))}
    words = {re.sub(r"['’]s?$", "", w) for w in words} - structured_script._STOP
    return {w[:5] for w in words}


def _share(before: set, after: set) -> bool:
    """A word in common, "risk" and "riskier" included."""
    return any(a == b or (min(len(a), len(b)) == 4 and a[:4] == b[:4])
               for a in before for b in after)


def linked(before: str, sentence: str) -> bool:
    """Whether `sentence` says how it follows `before`. Generous: a missed link
    asks for a rewrite nobody needed."""
    return bool(_LINK.search(sentence) or _OPENS.match(sentence)
                or _BACK.match(sentence) or _share(_stems(before), _stems(sentence)))


def body_of(script) -> list:
    return [s for paragraph in script.body for s in paragraph if str(s).strip()]


def unlinked_runs(sentences: list) -> list:
    """Every run of `UNLINKED_RUN` or more joins with no link: its sentences,
    the one it starts from included."""
    runs, run = [], []
    for before, sentence in zip(sentences, sentences[1:]):
        if linked(before, sentence):
            runs, run = (runs + [run] if len(run) > UNLINKED_RUN else runs), []
        else:
            run = (run or [before]) + [sentence]
    return runs + ([run] if len(run) > UNLINKED_RUN else [])


#: Where something is, by the words a venue ends on.
_PLACE = re.compile(r"\b(?:[A-Z][\w'’.-]*\s+)+(?:Stadium|Field|Arena|Center|Centre|"
                    r"Park|Garden|Gardens|Dome|Coliseum|Bowl|Speedway|Circuit)\b")
_YEAR = re.compile(r"(?<![$\d.,])\b(?:1[5-9]|20)\d\d\b(?![.,]\d)")
_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:[.:]\d+)?(?:\s*[-–]\s*\d[\d,]*)*")


#: A number that is part of a name ("Apollo 13", "Voyager 1") or a year: said
#: again, neither is a figure given twice. A day of a month is one.
_PART_OF_A_NAME = re.compile(
    r"\b(?!(?:January|February|March|April|May|June|July|August|September|October|"
    r"November|December)\b)[A-Z][A-Za-z]+[ -]\d+\b(?![.:,\-–]\d)"
    r"|(?<![$\d.,])\b(?:1[5-9]|20)\d\d\b(?![.,]\d)")


def _given(text: str) -> set:
    """The figures, times and venues in `text`."""
    import ear_rules

    places = {" ".join(p.split()) for p in _PLACE.findall(text)}
    for pattern in (*ear_rules._NOT_FIGURES, _PART_OF_A_NAME):
        text = pattern.sub(" ", text)
    return {n.replace(",", "") for n in _NUMBER.findall(text)} | places


def said_again(script) -> list:
    """`(sentence, what)` for each closing sentence that gives a figure, time
    or venue the lede gave."""
    lede = _given(" ".join(script.part("lede")))
    return [(s, sorted(lede & _given(s))[0]) for s in script.part("close")
            if lede & _given(s)]


def says_again(script) -> list:
    """`(sentence, the earlier one)` for each sentence that says one before it
    again: "The next one is Friday at Utah" after "Their next game is Friday at
    Utah". The contract's own `repeat` needs six content words and never saw
    these. Held against one earlier sentence at a time, so a story's own names
    are not a repeat; whatever the contract already calls one is left to it."""
    import episode_contract
    import frame_rules

    least, share = _LIMITS["said_again"]
    known = set(episode_contract.repeats(script))
    before, out = [], []
    for part in ("lede", "nut_graf", "body", "close"):
        said = body_of(script) if part == "body" else script.part(part)
        for sentence in said:
            mine = _stems(_YEAR.sub(" ", sentence))
            hit = next((old for old, theirs in before
                        if len(mine & theirs) >= max(least, share * min(len(mine), len(theirs)))),
                       "")
            if hit and sentence not in known and not (part == "close" and frame_rules.on()):
                out.append((sentence, hit))
            before.append((sentence, mine))
    return out


def held(sentence: str) -> str:
    """The first listed phrase `sentence` says, or ""."""
    said = " ".join(str(sentence).replace("’", "'").lower().split())
    for name in ("vague", "meta"):
        phrases = PHRASES.get(name)
        for phrase in phrases if isinstance(phrases, list) else ():
            if re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", said):
                return phrase
    return ""


# --- the check --------------------------------------------------------------------

def check(script, kind: str = "search") -> list:
    """What a rewrite is asked to fix, as `(code, message, sentence)`. Only of
    a script whose parts are known, and never of a top five."""
    if not script.framed or not applies_to(kind):
        return []
    found: list = []
    body = body_of(script)
    for run in unlinked_runs(body)[:2]:
        found.append(("beat_unlinked",
                      f"{len(run)} sentences in a row do not follow from each other; "
                      "open one on what the sentence before it said, or leave out the "
                      f'one the angle needs least: "{" ".join(run)[:240]}"',
                      " ".join(run)))
    if len([p for p in script.body if p]) > BEATS[1]:
        found.append(("beat_count",
                      f"The body has {len(script.body)} beats; the most is {BEATS[1]}. "
                      "Leave out the last whole.", " ".join(script.body[-1])))
    for sentence, first in says_again(script)[:3]:
        found.append(("beat_again",
                      f'"{sentence[:120]}" says "{first[:120]}" again. Cut it, or say '
                      "what is new in it.", sentence))
    for sentence, what in said_again(script)[:2]:
        found.append(("beat_close_figure",
                      f"The close gives {what} again, which the lede gave; say what it "
                      f'comes to instead: "{sentence[:120]}"', sentence))
    for sentence in [s for s in script.sentences() if held(s)][:4]:
        found.append(("beat_phrase",
                      f'"{held(sentence)}" says nothing exact; give the figure or the '
                      f'date the material has, or drop it: "{sentence[:120]}"', sentence))
    return found


# --- what is only counted ------------------------------------------------------------

_FIRST_WORDS = 5
_OPENERS = frozenset("""the a an in on at by for from with after before when while
but so and yet still then now it he she they this that these those if as his her its
their there one two three both most many no not even only just last next since until
once because what how why who where that's it's monday tuesday wednesday thursday
friday saturday sunday january february march april may june july august september
october november december christmas""".split())
_SAME_SHAPE = re.compile(r"^(?:The\s+)?[A-Z][\w'’.-]*(?:\s+[A-Z][\w'’.-]*){0,3}\s+"
                         r"(?:is|are|has|have|was|were|had)\b")


def _subject(sentence: str) -> str:
    """The last word of the first name among a sentence's first words, or ""."""
    start = " ".join(sentence.split()[:_FIRST_WORDS])
    for name in _NAME.findall(start):
        words = [w for w in name.split() if w.lower() not in _OPENERS]
        if words:
            return re.sub(r"['’]s?$", "", words[-1]).lower()
    return ""


def switches(sentences: list) -> int:
    """How often the named subject changes, a sentence naming none keeping it."""
    named = [s for s in map(_subject, sentences) if s]
    return sum(a != b for a, b in zip(named, named[1:]))


def same_shape(sentences: list) -> bool:
    run = 0
    for sentence in sentences:
        run = run + 1 if _SAME_SHAPE.match(sentence) else 0
        if run == SAME_SHAPE_RUN:
            return True
    return False


_NAMED = r"[A-Z][\w'’.-]*(?:\s+[A-Z][\w'’.-]*){0,2}"
_LISTED = re.compile(rf"({_NAMED}(?:\s*,\s*{_NAMED})+,?\s+and\s+{_NAMED})")


def surnames(sentences: list) -> list:
    """People given by surname before (or without) their full name, where that
    can be told: a full name comes later, or the others in the list have one
    ("Bozeman, Cedric Johnson and Shemar Stewart")."""
    out: list = []
    alone, text = set(), " ".join(sentences)
    for run in _NAME.findall(text):
        words = [re.sub(r"['’]s?$", "", w) for w in run.split()]
        while words and words[0].lower() in _OPENERS:
            words = words[1:]
        if len(words) == 1:
            alone.add(words[0])
        elif len(words) == 2 and words[1] in alone and words[1] not in out:
            out.append(words[1])
        elif len(words) == 2:
            alone.discard(words[1])
    for listed in _LISTED.findall(text):
        names = [n.split() for n in re.split(r",\s*(?:and\s+)?|\s+and\s+", listed) if n.strip()]
        if len(names) >= 3 and sum(len(n) >= 2 for n in names) >= 2:
            out += [n[0] for n in names if len(n) == 1 and n[0] not in out]
    return out


def warnings(script, kind: str = "search") -> list:
    """The codes of what looks wrong and is only counted."""
    if not script.framed or not applies_to(kind):
        return []
    body, out = body_of(script), []
    if switches(body) > len([p for p in script.body if p]) + _LIMITS["extra_switches"]:
        out.append("beat_switches")
    if same_shape(body):
        out.append("beat_same_shape")
    if surnames(script.sentences()):
        out.append("beat_surname")
    return out


def measure(script, kind: str = "search") -> dict:
    """The numbers behind the rules, for a report."""
    body = body_of(script)
    joins = list(zip(body, body[1:]))
    return {"broken": sorted({code for code, _m, _s in check(script, kind)}),
            "warnings": warnings(script, kind), "joins": len(joins),
            "unlinked": sum(not linked(a, b) for a, b in joins),
            "body_sentences": len(body), "switches": switches(body)}


# --- the rewrite -------------------------------------------------------------------

#: Words that claim one thing made another happen.
_CAUSE = re.compile(r"\b(?:because|therefore|as a result|that's why|that is why|"
                    r"which is why|thanks to|due to|led to|caused)\b"
                    r"|(?:^|,\s*)so\b(?!\s+(?:far|much|many|long|few|that)\b)", re.I)


#: What the rewrite's request adds: how two sentences may be joined.
JOINING = (" To join one to the sentence before it, open on words that sentence "
           "used, or on he, she, it or they; never on a \"because\" or a \"so\" "
           "that was not there.")


def claims_a_cause(old: str, new: str) -> bool:
    """Whether `new` says something caused something and `old` did not. Asked to
    join two facts, a writer reaches for "because"; nothing here can tell
    whether the material says so, so the edit is refused."""
    return bool(_CAUSE.search(new.replace("’", "'"))
                and not _CAUSE.search(old.replace("’", "'")))


def fault(code: str, where: list) -> str:
    """One broken rule, said with the numbers to change; "" for the message
    as it is."""
    if not where:
        return ""
    span = where[0] if len(where) == 1 else f"{where[0]} to {where[-1]}"
    if code == "beat_unlinked":
        return (f"{span} do not follow from each other: a listener hears a list. "
                "Change one or two so that each opens on something the sentence "
                "before it said, or cut the one the story needs least. Never say "
                "one thing caused another unless the material does.")
    if code == "beat_close_figure":
        return (f"{where[0]} gives a figure, time or place the lede gave. Say what it "
                "comes to instead, or leave it out together with what it counts.")
    if code == "beat_again":
        return (f"{where[0]} says again what an earlier sentence said. Cut it, or "
                "keep only what is new in it.")
    if code == "beat_count":
        return f"{span} are one beat too many. Cut every one of them."
    return ""
