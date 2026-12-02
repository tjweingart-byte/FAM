"""The website's playable episodes (PROBLEMS.md §732).

The owner (12.1 notes): "The landing page on the website should have 3
episodes that are clickable, in a similar format to the external link sent
through text ... Make sure they are immediately playable and go to the
external link that has a button directing to the waitlist."

So each one is a **share** - the same `/s/<id>` link a listener texts, with
its "Be a part of the conversation with FAM" door to the waitlist - and the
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
DEFAULT = ("What Is FAM"
           "|Why is the western conference so much better than the eastern one in the nba"
           "|Asteroid Pallas Turns Around in December")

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


def best(entry: str, rows: Iterable[dict]) -> Optional[dict]:
    """The kept episode a title names: of every match, the most played, then
    the newest. None when nothing matches."""
    found = [r for r in rows if matches(entry, r)]
    if not found:
        return None
    found.sort(key=lambda r: (-(r.get("plays") or 0), -(r.get("created") or 0.0)))
    return found[0]


def facet_label(node: str, ancestors: list[str], labels: dict) -> str:
    """The broad word a card's chip prints (Sports, World, Science): the
    highest of the node and its ancestors that is a facet, else ""."""
    for candidate in reversed([node] + list(ancestors)):
        if candidate in labels:
            return labels[candidate]
    return ""
