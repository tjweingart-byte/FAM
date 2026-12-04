"""The website's playable episodes (PROBLEMS.md §732).

The owner (12.1 notes): "The landing page on the website should have 3
episodes that are clickable, in a similar format to the external link sent
through text ... Make sure they are immediately playable and go to the
external link that has a button directing to the waitlist."

So each one is a **share** - the same `/s/<id>` link a listener texts, with
its "Create your own episodes on FAM" door to the waitlist - and the
website's audio is a shared episode's, which the waitlist gate already lets
anybody play (`app._shared_episode_request`). Nothing new is opened.

`WEBSITE_EPISODES` names them, separated by `|`: a share link
(`https://familiarize.net/s/abc123`), a bare share id, or an episode's title
as the app shows it. A title is looked up among the website's own shares
first, then among the kept episodes, and shared once under `SHARER`, so the
same title is the same link on every request and after a restart. An entry
that names nothing kept is left out - the page draws the ones it has, and
with none it keeps its pictures (`static/waitlist.html`, `homeEpisodes`).

Pure functions here; the reads and the one write are `app._website_episodes`.
Never a model call, never a network call.
"""

from __future__ import annotations

import re
from typing import Iterable, Optional

#: The three the owner chose (12.1 notes, §732), by their titles in the app.
#: Kim Jong Un's State Visit to Beijing was the third until the owner swapped
#: in the asteroid ("Take out the kim jong un episode and replace it with the
#: space one").
#: Then (12.1.26 packet): "I want the one episode displayed to be 'What is
#: FAM' ... replace the thanksgiving one" - FAM's own episode
#: (`house_episodes.WHAT_IS_FAM`), first. **Chosen by hand only** (the
#: owner: "we will choose them manually when we want to change them"):
#: change them here or in `WEBSITE_EPISODES`; nothing picks them.
#: Then (12.4, §766) the other two became Ian's pair, hand-written like the
#: first (`house_episodes`): the NBA's West and the asteroid are gone.
DEFAULT = ("What Is FAM"
           "|Why It Feels Like Time Moves Faster as You Get Older"
           "|Why Walking Might Be the Most Underrated Exercise")

#: The account the website's shares are made under. Not a listener: no row
#: in `people`, so a share's card names nobody, and authorship stays
#: provenance (`rule:authorship-provenance`).
SHARER = "website"

#: The most the page will draw: three is the design, and a long list in the
#: setting is a mistake rather than a wish.
MOST = 4

_LINK = re.compile(r"/s/([A-Za-z0-9_-]{4,64})/?(?:[?#].*)?$")
_BARE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def entries(raw: str) -> list[str]:
    """The setting's entries, in order, once each, at most `MOST`."""
    out: list[str] = []
    for part in re.split(r"[|\n]", raw or ""):
        part = " ".join(part.split())
        if part and part not in out:
            out.append(part)
    return out[:MOST]


def share_id_of(entry: str) -> str:
    """The share id a link names, or a bare id might be, else "" (a title).

    A bare id is one word of the alphabet `secrets.token_urlsafe` writes,
    which can be letters alone (about one id in twelve), so one word is only
    a candidate: the caller reads it as an id when a share has it, and as a
    title otherwise. A title of several words is never one."""
    entry = (entry or "").strip()
    found = _LINK.search(entry)
    if found:
        return found.group(1)
    return entry if _BARE.match(entry) else ""


def title_key(text: str) -> str:
    """A title as it is matched: case, curly quotes and punctuation aside,
    so "Kim Jong Un’s State Visit" finds "kim jong un's state visit"."""
    text = (text or "").replace("’", "'").replace("‘", "'").casefold()
    text = re.sub(r"[^\w' ]+", " ", text)
    return " ".join(text.split())


def matches(entry: str, row: dict) -> bool:
    """Whether a kept episode or a share is the one a title entry names:
    its title, or the question it answers (a share's stand-in title is the
    question)."""
    want = title_key(entry)
    return bool(want) and want in (title_key(row.get("title") or ""),
                                   title_key(row.get("query") or ""))


#: How close a title must be to be taken for the one an entry names when
#: none is exactly it (§733): the share of their words in common. The
#: owner types the title as the app showed it, and a title written again,
#: or a question with a word different, is still the episode they meant.
CLOSE = 0.75

#: Words too common to tell one title from another.
_COMMON = frozenset("""a an the and or but of in on at to for from by with is
are was were be how why what when where who which that this it its into
than then so much more most one""".split())


def _words(text: str) -> set:
    return {w.strip("'") for w in title_key(text).split()} - {""}


def search_words(entry: str, most: int = 3) -> list[str]:
    """The entry's rarest-looking words - the longest that are not common -
    for asking the cache which rows might be it (`titled_like`). Letters and
    digits only, so nothing in them is a pattern.

    A title with no long word still has to be findable (§765): "What Is
    FAM" has two common words and one of three letters, so the four-letter
    floor left nothing to ask with and FAM's own episode was never found.
    Then the short words that are not common, and failing those, every
    word; `best` still judges the rows that come back."""
    words = {w for w in _words(entry) if w.isalnum()}
    for keep in (lambda w: w not in _COMMON and len(w) >= 4,
                 lambda w: w not in _COMMON and len(w) >= 2,
                 lambda w: True):
        found = sorted((w for w in words if keep(w)), key=lambda w: (-len(w), w))
        if found:
            return found[:most]
    return []


def closeness(entry: str, row: dict) -> float:
    """How much of an entry and a row's title (or question) is the same
    words, 0..1: what they share over what either has."""
    want = _words(entry)
    if not want:
        return 0.0
    best_score = 0.0
    for text in (row.get("title") or "", row.get("query") or ""):
        have = _words(text)
        if have:
            best_score = max(best_score, len(want & have) / len(want | have))
    return best_score


def best(entry: str, rows: Iterable[dict]) -> Optional[dict]:
    """The kept episode a title names: of every exact match, the most
    played, then the newest; with none exact, the closest at `CLOSE` or
    above (most played breaking a tie). None when nothing is near."""
    rows = list(rows)
    found = [r for r in rows if matches(entry, r)]
    if not found:
        scored = [(closeness(entry, r), r) for r in rows]
        top = max((score for score, _r in scored), default=0.0)
        if top < CLOSE:
            return None
        found = [r for score, r in scored if score == top]
    found.sort(key=lambda r: (-(r.get("plays") or 0), -(r.get("created") or 0.0)))
    return found[0]


def facet_label(node: str, ancestors: list[str], labels: dict) -> str:
    """The broad word a card's chip prints (Sports, World, Science): the
    highest of the node and its ancestors that is a facet, else ""."""
    for candidate in reversed([node] + list(ancestors)):
        if candidate in labels:
            return labels[candidate]
    return ""
