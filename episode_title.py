"""The title an episode is shown under, wherever one is shown (§759).

An episode's title is the writer's `<<TITLE:>>` line, or C3P0's
(`rule:title-from-content`). A writer sometimes ends without its closing
lines (§710 counts them), and every shelf then fell back, each in its own
line of code, to "the request with a capital letter". For a question
somebody typed that is only dull. For a playlist topic the request is a
paragraph of instructions FAM composed (`mixes.daily_prompt`), and Explore
drew all of it as a headline:

    Today's daily episode of "Trending Stock/Finance", for Wednesday,
    December 2, 2026. If that names something in the news, cover what ...

So the fallback is one function, here, and it has two rules no caller can
skip:

* **Words FAM composed are never a title.** A composed prompt is shown as
  the subject it was composed around ("Trending Stock/Finance").
* **A title is one line.** A request used as a title is cut at a word, with
  an ellipsis, at `MAX_CHARS`.

And one step earlier, at write time (`settle`): a writer's title that is
the request handed back is refused, and a script with no title of its own
takes the brief's - EI's name for the episode, already paid for, already
checked (`episode_intelligence.clean_title`). No model call is made for a
title, here or anywhere.
"""
from __future__ import annotations

import re

#: The longest title shown. The writer's and the brief's are cut to the same.
MAX_CHARS = 80

_DAY = (r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day\b|\{date\})")
#: `mixes.TYPED_HEAD`: a topic somebody typed into a playlist.
_TYPED = re.compile(
    r"^\s*today['’]?s daily episode of\s+[\"“](.+)[\"”]\s*,?\s*for\s+" + _DAY,
    re.I | re.S)
#: `mixes.daily_prompt`'s followed subject, narrowed or not.
_FOLLOWED = re.compile(
    r"^\s*the latest on\s+(.+?)\s+as of\s+" + _DAY, re.I | re.S)
#: A sentence only `mixes.daily_prompt` writes, for a prompt whose head was
#: lost or reworded on the way.
_INSTRUCTION = re.compile(
    r"if that names something in the news|never one from an earlier day"
    r"|skip background the listener heard yesterday"
    r"|if it is news, the last 24 hours", re.I)


def _one_line(text: str) -> str:
    return " ".join(str(text or "").split())


def subject_of(query: str) -> str:
    """The subject a FAM-composed prompt was written around, "" for
    anything else. A narrowed subject drops its heading: "Eagles (NFL)"
    reads "Eagles"."""
    text = _one_line(query)
    match = _TYPED.match(text)
    if match:
        return match.group(1).strip(" \"“”")
    match = _FOLLOWED.match(text)
    if match:
        return re.sub(r"\s*\([^()]*\)\s*$", "", match.group(1)).strip()
    return ""


def is_composed(text: str) -> bool:
    """Whether these are words FAM wrote to ask for an episode, rather than
    a title or a question somebody phrased."""
    line = _one_line(text)
    return bool(subject_of(line) or _INSTRUCTION.search(line))


def _cased(words: str) -> str:
    """A request used as a title, as every shelf has always cased it: its
    first letter raised, the rest as typed."""
    return words[:1].upper() + words[1:]


def _cut(text: str, limit: int = MAX_CHARS) -> str:
    if len(text) <= limit:
        return text
    head = text[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:-–—.")
    return (head or text[:limit - 1]) + "…"


def from_request(query: str) -> str:
    """A title made from the request alone, for an episode with none of its
    own: the subject of a composed prompt, else the question, one line."""
    text = _one_line(query)
    if not text:
        return ""
    subject = subject_of(text)
    if subject:
        return _cut(subject[:1].upper() + subject[1:])
    if _INSTRUCTION.search(text):
        # Composed words whose subject cannot be read: the first clause,
        # never the instructions after it.
        text = re.split(r"[.:]\s", text, maxsplit=1)[0]
    return _cut(_cased(text))


def _same_words(a: str, b: str) -> bool:
    def words(s: str) -> str:
        return " ".join(re.findall(r"[a-z0-9']+", s.lower()))
    return words(a) == words(b)


def acceptable(title: str, query: str = "") -> str:
    """`title` as it may be stored, or "" when it is not a title: empty,
    words FAM composed, or the request handed back."""
    text = _one_line(title).strip(" .\"'")
    if not text or is_composed(text):
        return ""
    if query and _same_words(text, query):
        return ""
    return text[:MAX_CHARS]


def settle(written: str, brief_title: str = "", query: str = "") -> str:
    """The title a finished script is stored under: the writer's when it is
    one, else the brief's, else "" (every shelf then shows `shown`)."""
    return acceptable(written, query) or acceptable(brief_title, query)


def shown(title: str, query: str) -> str:
    """The title to draw for a kept episode: its own when it has one, else
    one made from the request. Never a composed prompt, never longer than
    `MAX_CHARS`, and "" only when there is neither a title nor a request."""
    text = _one_line(title)
    if text and not is_composed(text):
        return _cut(text)
    return from_request(query or text)


def line(summary: str, title: str = "", query: str = "") -> str:
    """An episode's one line as it may be stored or drawn, or "" when it
    tells a reader nothing: empty, words FAM composed, or only the title or
    the request said again. A card with no line draws the episode's own
    first sentence instead (`app._opening_line`)."""
    text = _one_line(summary)
    if not text or is_composed(text):
        return ""
    if any(other and _same_words(text, other) for other in (title, query)):
        return ""
    return text
