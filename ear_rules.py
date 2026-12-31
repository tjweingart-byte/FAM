"""Writing for the ear (PROBLEMS.md §980, voice quality plan, Packet 6).

The voice takes its rhythm from the words. The scripts this plan measured
averaged about 15 words a sentence, with a run of long ones in every other
script; a radio host's lines average about 8 and swing between very short and long. So a script is held to
a rhythm: short on average, never three long sentences running, one short one
in every part, one figure to a sentence.

One switch, `WRITE_FOR_EAR`, on since the owner heard both and preferred this
(§981). Off, nothing here is read: the prompts, the limits and the checks are
what they were, byte for byte. On:

* `note()` goes into the house rules, and the examples are `examples/ear/`;
* `episode_length.structure()` lets a part hold more, shorter sentences
  inside the same word limits (`structure_for_ear` in the config);
* `check()` joins `episode_contract.check`, so the one revision an episode
  written ahead of the tap already gets is asked to fix what it finds. At a
  tap nothing is rewritten and nothing is dropped: the breaks are counted.

What code can count is counted. Where the weight of a sentence falls, asides
between commas and plain words are said to the writer and left to it.
Pure: no I/O, no model.
"""
from __future__ import annotations

import contextlib
import re
from contextvars import ContextVar
from typing import Optional

#: The most words a sentence may average over an episode.
AVERAGE_WORDS = 14
#: No sentence is longer.
MAX_WORDS = 24
#: At least one sentence in every part is this short.
SHORT_WORDS = 6
#: Under this many words a sentence, on average, a script reads as a list
#: (§980): the house examples average 10 to 12. Reported, never a rule.
CHOPPY_WORDS = 10
#: More words than this is a long sentence, for "never three in a row". The
#: plan gives no number: over the average is long.
LONG_WORDS = AVERAGE_WORDS
LONG_RUN = 3
FIGURES_A_SENTENCE = 1
#: "At most two per chunk". A chunk can begin at any sentence of a part and
#: holds at most this many characters (`VOICE_CHUNKING=thought`), so the
#: check is of any run of sentences that short.
FIGURES_A_CHUNK = 2
CHUNK_CHARACTERS = 350
QUESTIONS = 1

#: The codes `check` adds to `episode_contract`'s, by the plan's rule number.
RULES = {
    "ear_average": 1, "ear_short": 1, "ear_run": 2, "ear_figures": 3,
    "ear_chunk_figures": 3, "ear_questions": 7, "ear_marks": 8, "ear_label": 9,
}
CODES = tuple(RULES)

_forced: ContextVar[Optional[bool]] = ContextVar("write_for_ear", default=None)


def on() -> bool:
    """Whether episodes are written for the ear, here and now."""
    forced = _forced.get()
    if forced is not None:
        return forced
    from config import settings

    return bool(getattr(settings, "write_for_ear", False))


@contextlib.contextmanager
def using(value: bool):
    """`WRITE_FOR_EAR` as `value` inside the block: a comparison writes the
    same episode both ways in one process."""
    token = _forced.set(bool(value))
    try:
        yield
    finally:
        _forced.reset(token)


def loose(kind: str = "search") -> bool:
    """Whether the body of `kind` is let off the short sentence and the limit
    on long ones running (§1036: the owner, 12.31, "Loosen the body only")."""
    import beat_rules

    return beat_rules.on() and beat_rules.applies_to(kind)


def average_limit(kind: str = "search") -> int:
    import beat_rules

    return beat_rules.AVERAGE_WORDS if loose(kind) else AVERAGE_WORDS


def note(in_beats: bool = False) -> str:
    """The rules as the writer is told them: fixed text, so the cached block
    is the same from call to call. `in_beats`: for the writer whose body is let
    off some of them (§1036)."""
    text = _note()
    if in_beats:
        import beat_rules

        for old, new in beat_rules.RHYTHM_IN_THE_RULES:
            text = text.replace(old, new)
    return text


def _note() -> str:
    return f"""\
- **Write it for one voice to say.** The voice takes its rhythm from your \
sentences. These come after accuracy and after being brief: never drop a fact \
the story needs, and never add words, to keep one.
  - Sentences average 11 or 12 words, never more than {AVERAGE_WORDS} over the \
episode. None passes {MAX_WORDS}. Each of the four parts has at least one \
sentence of {SHORT_WORDS} words or fewer, and it says something: "Nobody hit \
him.", "For 6 days nothing moved."
  - Never {_word(LONG_RUN)} sentences in a row over {LONG_WORDS} words. After a \
long one, a short one.
  - One figure to a sentence, and no more than {_word(FIGURES_A_CHUNK)} in any \
three sentences running. A score is one figure. Round it where the exact \
figure is not the story. Leave out a figure the story does not need.
  - Put the word that matters last. The voice lands there.
  - Don't stack asides between commas in the middle of a sentence. A name can \
sit there; anything longer gets its own sentence.
  - Contractions and plain words. Say "you" where it is natural, not in every \
line.
  - At most one question in the whole episode, where the story turns, and \
answered in the next sentence. Never at the end.
  - A full stop lands and a comma breathes. No dashes, semicolons or brackets.
"""


def reminder(kind: str = "search") -> str:
    """Said again in the request, beside the parts it binds. In the first ten
    episodes the writer, told only in the house rules, left the short sentence
    out of most parts; and the few it wrote to order said nothing ("It was a
    clean, final answer."). In the second ten it over-corrected ahead of the
    tap - 9 words a sentence, and "Vasseur is gone." after a sentence that had
    said so - so the rest of a part's sentences are given a length too. One a
    part stays: the owner, 12.23, "Keep one per part". With `BODY_BEATS` on,
    the body is let off it (§1036)."""
    if loose(kind):
        import beat_rules

        return beat_rules.rhythm(_landing())
    return (f"The rhythm, part by part. The opening, the second paragraph, the "
            f"body and the last paragraph each have one sentence of {SHORT_WORDS} "
            "words or fewer. One is enough. It carries a fact the sentences "
            'around it do not: "For 6 days nothing moved." "The vote was '
            'unanimous." Never one that says again what was just said, sums it '
            "up or comments on it. The other sentences run "
            f"{CHOPPY_WORDS} to {LONG_WORDS + 4} words and are joined by what "
            "links them: because, so, but, and. A string of short ones is as "
            "hard to follow as a long one. "
            + _landing() +
            f"No {_word(LONG_RUN)} sentences running over {LONG_WORDS} words. One "
            "number to a sentence: a second number starts a second sentence.")


def _landing() -> str:
    """What the close's short sentence is when it is the last line of an
    episode that pays off its lede (§1011): it has no new fact to carry. ""
    while that is off."""
    import frame_rules

    if not frame_rules.on():
        return ""
    return ("The close's short one may be its last line: that one brings the "
            "lede's subject home instead of giving a new fact. ")


_WORDS = {1: "one", 2: "two", 3: "three", 4: "four"}


def _word(n: int) -> str:
    return _WORDS.get(n, str(n))


# --- figures -------------------------------------------------------------------

#: A number that is a name, not a figure: "Apollo 13", "Formula 1", "Week 9".
_NAMED = re.compile(
    r"\b(?:Apollo|Artemis|Formula|Boeing|Airbus|Article|Section|Title|Proposition|"
    r"Prop|Interstate|Route|Highway|Flight|iPhone|Galaxy|Windows|Week|Game|Round|"
    r"Group|Chapter|Phase|Stage|Turn|Lap|Day|Act|Part|Super Bowl|Covid|Model|Top|"
    r"No\.|Number|Gate|Level|Tier|Type|Channel|Studio|World War)[ -]\d+(?:\.\d+)?\b")
_NOT_FIGURES = (
    _NAMED,
    re.compile(r"\b[A-Za-z]+-?\d[\w.]*\b(?<!\.)"),                 # G7, F-16, H5N1
    re.compile(r"\b\d+(?:st|nd|rd|th)\b", re.I),                    # the 3rd
    re.compile(r"\b(?:\d{4}|\d0)s\b|['’]\d0s\b"),                   # the 1990s
    re.compile(r"\b\d+ers\b"),                                      # 76ers
    re.compile(r"\b(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)[- ]"
               r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth)\b", re.I),
    re.compile(r"\b(?:eighteen|nineteen|twenty)[- ]\w+ies\b", re.I),   # nineteen-thirties
)
#: "24-17", "4 to 3", "2–1", "8-3-1": one score, range or record, one figure.
_PAIR = re.compile(r"(?<![\w.$])\$?\d[\d,.]*(?:\s?[-–]\s?\d[\d,.]*)+(?=\D|$)"
                   r"|(?<![\w.$])\$?\d[\d,.]*\s+to\s+\$?\d[\d,.]*\b")
#: A number in words is a figure from here up: "two sisters" is not one,
#: "twelve percent" is.
_WORD_FIGURE = 10


def figures(sentence: str) -> int:
    """How many figures a listener is asked to hold in `sentence`. Dates,
    years, clock times, ordinals and names ("Apollo 13") are not figures; a
    score, a range or a record is one."""
    import figure_guard

    text = figure_guard._without_scaffolding(str(sentence or ""))
    for pattern in _NOT_FIGURES:
        text = pattern.sub(" ", text)
    text, count = _PAIR.subn(" ", text)
    tokens = figure_guard._TOKEN.findall(text.replace("-", " "))
    i = 0
    while i < len(tokens):
        value, _decimals, j = figure_guard._read_number(tokens, i)
        if value is not None and (any(c.isdigit() for t in tokens[i:j] for c in t)
                                  or value >= _WORD_FIGURE):
            count += 1
            # "Thirty-nine to thirty-eight": a score in words, one figure.
            if j + 1 < len(tokens) and tokens[j].lower() == "to":
                other, _d, k = figure_guard._read_number(tokens, j + 1)
                j = k if other is not None else j
        i = max(j, i + 1)
    return count


# --- the check -----------------------------------------------------------------

#: Semicolons, brackets and dashes between words. A hyphen inside a word and
#: the one inside a score ("24-17", "24–17") are not dashes.
_MARKS = re.compile(r"[;()\[\]{}—]|--|(?<!\d)–|–(?!\d)|(?:^|\s)-(?=\s|$)")
_MARKDOWN = re.compile(r"^\s*(?:#+\s|\*\s|\*\*)")


def _count(sentence: str) -> int:
    import episode_length

    return episode_length.count_words(sentence)


def average(sentences: list) -> float:
    return sum(_count(s) for s in sentences) / len(sentences) if sentences else 0.0


def _long_runs_of(script, kind: str) -> list:
    """The long runs of the whole script; with its body let off (§1036), those
    of what comes before the body and after it."""
    if not (script.framed and loose(kind)):
        return long_runs(script.sentences())
    return (long_runs(script.part("lede") + script.part("nut_graf"))
            + long_runs(script.part("close")))


def long_runs(sentences: list) -> list:
    """The third sentence of every run of three or more long ones."""
    out, run = [], 0
    for sentence in sentences:
        run = run + 1 if _count(sentence) > LONG_WORDS else 0
        if run == LONG_RUN:
            out.append(sentence)
    return out


def crowded(sentences: list) -> list:
    """Runs of sentences in one part, no longer than a chunk, that hold more
    than `FIGURES_A_CHUNK` figures though no one sentence is over its own
    limit: each given once, as the sentences from its first figure on."""
    out, start = [], 0
    counts = [figures(s) for s in sentences]
    for end in range(len(sentences)):
        while start < end and len(" ".join(sentences[start:end + 1])) > CHUNK_CHARACTERS:
            start += 1
        if sum(counts[start:end + 1]) > FIGURES_A_CHUNK \
                and max(counts[start:end + 1]) <= FIGURES_A_SENTENCE:
            out.append(" ".join(sentences[start:end + 1]))
            start = end + 1
    return out


def parts(script) -> list:
    """`(name, sentences)` for each of the four parts that has any."""
    named = [("The lede", script.part("lede")), ("The nut graf", script.part("nut_graf")),
             ("The body", [s for p in script.body for s in p]),
             ("The close", script.part("close"))]
    return [(name, sentences) for name, sentences in named if sentences]


def _labelled(sentence: str) -> bool:
    import spoken_text

    said = " ".join(spoken_text.without_label(sentence).split())
    return said != " ".join(sentence.split()) or bool(_MARKDOWN.match(sentence))


def check(script, kind: str = "search") -> list:
    """Every way an `episode_contract.Script` breaks the rules code can count,
    as `(code, message, sentence)`. The 24-word limit is the contract's own
    `long_sentence`, whose number comes from the structure."""
    sentences = script.sentences()
    if not sentences:
        return []
    found: list = []
    mean = average(sentences)
    most = average_limit(kind)
    if mean > most:
        found.append(("ear_average",
                      f"The sentences average {mean:.1f} words; the most is "
                      f"{most}. Split the longest where one idea ends and "
                      "the next begins.", ""))
    if script.framed:
        for name, said in parts(script):
            if name == "The body" and loose(kind):
                continue
            if not any(_count(s) <= SHORT_WORDS for s in said):
                found.append(("ear_short",
                              f"{name} has no short sentence; give it one of "
                              f"{SHORT_WORDS} words or fewer, a fact not already said."
                              + (" " + _landing().strip() if name == "The close"
                                 and _landing() else ""), ""))
    for sentence in _long_runs_of(script, kind)[:4]:
        found.append(("ear_run",
                      f"This is the third long sentence in a row; make it or the one "
                      f'before it short: "{sentence[:120]}"', sentence))
    for sentence in [s for s in sentences if figures(s) > FIGURES_A_SENTENCE][:4]:
        found.append(("ear_figures",
                      f"This sentence has {figures(sentence)} figures; the most is "
                      f"{FIGURES_A_SENTENCE}. Keep the one that matters, or give the "
                      f'other its own sentence: "{sentence[:120]}"', sentence))
    for passage in [p for _name, said in _runs(script) for p in crowded(said)][:4]:
        found.append(("ear_chunk_figures",
                      f"More than {FIGURES_A_CHUNK} figures come close together "
                      f'here; leave out the least important: "{passage[:160]}"', passage))
    asked = [s for s in sentences if s.rstrip("\"'”’) ").endswith("?")]
    if len(asked) > QUESTIONS:
        found.append(("ear_questions",
                      f"The episode asks {len(asked)} questions; the most is "
                      f'{QUESTIONS}. Say this one as a statement: "{asked[-1][:120]}"',
                      asked[-1]))
    for sentence in [s for s in sentences if _MARKS.search(s)][:4]:
        found.append(("ear_marks",
                      "This sentence has a dash, a semicolon or a bracket; use a full "
                      f'stop or a comma: "{sentence[:120]}"', sentence))
    for sentence in [s for s in sentences if _labelled(s)][:4]:
        found.append(("ear_label",
                      f'This is a label, not speech; take it out: "{sentence[:120]}"',
                      sentence))
    return found


def _runs(script) -> list:
    """The runs a chunk can hold: the frame's parts and each body paragraph,
    because no chunk crosses from one to the next."""
    return [("", script.part("lede")), ("", script.part("nut_graf")),
            *(("", list(p)) for p in script.body), ("", script.part("close"))]


def measure(script) -> dict:
    """The numbers behind the rules, for a report."""
    sentences = script.sentences()
    if not sentences:
        return {}
    counts = [_count(s) for s in sentences]
    missing = ([name for name, said in parts(script)
                if not any(_count(s) <= SHORT_WORDS for s in said)]
               if script.framed else None)
    broken = {RULES[code] for code, _message, _sentence in check(script)}
    if max(counts) > MAX_WORDS:
        broken.add(1)
    return {"sentences": len(sentences), "words": sum(counts),
            "average": round(sum(counts) / len(counts), 1), "longest": max(counts),
            "over_limit": sum(c > MAX_WORDS for c in counts),
            "short": sum(c <= SHORT_WORDS for c in counts),
            "parts_without_a_short_one": missing,
            "three_long_in_a_row": len(long_runs(sentences)),
            "crowded_sentences": sum(figures(s) > FIGURES_A_SENTENCE for s in sentences),
            "questions": sum(s.rstrip("\"'”’) ").endswith("?") for s in sentences),
            "marks": sum(bool(_MARKS.search(s)) for s in sentences),
            "broken_rules": sorted(broken)}
