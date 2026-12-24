"""playFAM: named daily mixes of topics.

A mix is a standing subscription, not a saved recording: it holds *topic ids*,
and each day the episodes for those topics are whatever today's briefing on
them is. That distinction is the whole design. Saving audio would mean a mix
goes stale the moment it is made, and would break the no-files rule the rest
of the product is built on; saving topic ids means "at the gym" is fresh every
morning and costs nothing to keep.

**A mix follows subjects now, not episodes** (§137). Its members are
catalogue subjects (`f:nfl`), optionally narrowed to one specific
(`f:nfl~Eagles`), plus anything the listener typed. A bank id - a written,
evergreen episode - is still accepted and still plays, because mixes made
before this hold them, but the interface no longer offers one: a bank episode
is one story, and a mix is a list of things somebody wants a *new* episode on
every day. Each followed item is played as that day's edition (the prompt
carries the date, which is also what keys it in the shared cache), so two
listeners following the Eagles share one script a day and nobody hears
yesterday's.

Membership is still validated: an `f:` id must name a catalogue subject and a
bare id must name a bank topic, and an unknown one is rejected rather than
silently stored. The *focus* is free text, because no list of the world's
teams is complete - `topics.FOCUS_HINTS` is what is suggested, never what is
allowed.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import re
import secrets
import sqlite3

import db as store_db
import image_store
import threading
import time
import uuid

import content_filter
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Iterable, Optional, Sequence
from urllib.parse import quote, unquote

from paths import data_path
from topics import BANK_BY_ID, CATALOGUE_BY_ID, facets_only, tags_for_text
import topics as _topics

log = logging.getLogger(__name__)

MAX_NAME = 60
MAX_QUERY = 200
MAX_TOPICS = 20
MAX_MIXES_PER_USER = 30
#: How long a specific may be ("San Diego FC"). Short on purpose: the daily
#: prompt names it twice and has to fit under the 300 characters the endpoints
#: that echo a query back (`/api/next`, a vibe, a saved item) accept.
MAX_FOCUS = 40
#: Specifics one id may carry. The interface writes one per item; `a|b` is
#: accepted from another client, and bounded so its prompt still fits.
MAX_FOCUS_PER_ITEM = 3
#: A cover is a 360px square JPEG from the in-app cropper, 10-40 KB. The cap
#: is on the base64 text, with room for a PNG from a client that did not crop.
MAX_COVER_CHARS = 200_000
#: How many people besides its owner may edit one joint mix (11.7 packet).
MAX_COLLABORATORS = 10
#: Written into `added_by` in place of somebody who erased their account, so
#: their item reads as nobody's rather than, wrongly, the owner's.
FORMER_MEMBER = "-"
_COVER_PREFIXES = ("data:image/jpeg;base64,", "data:image/png;base64,",
                   "data:image/webp;base64,")


#: What `Mix.source_id` holds for the mix made from a listener's followed
#: topics at the end of the follow step (§696, §697). Never a mix id, so it
#: is never mistaken for a copy's source. That mix is the listener's
#: interests as a list, and while they are in private mode it is shown only
#: to the people who follow them (`app._mix_shown_to`).
FROM_FOLLOWS = "follows"


class MixError(ValueError):
    """Something the listener did wrong, phrased so it can be shown to them."""


@dataclass(frozen=True)
class MixItem:
    """One line in a mix: a bank topic, or something the listener typed.

    Both play the same way - a query goes to the pipeline and the shared
    script cache - but they cost differently, and the interface says so. A
    bank topic is shared by everyone who has it in a mix, so the second
    listener's copy is free. A typed one is only shared with people who happen
    to phrase the same question the same way, which for a niche question is
    nobody: it is a script a day, for one person.
    """

    id: str
    title: str
    query: str
    custom: bool
    subtitle: str = ""
    icon: str = "leaf"
    #: A followed catalogue subject rather than a written episode: played as
    #: today's edition, never a rerun. See `followed_item`.
    follow: bool = False
    #: The followed subject without its focus (`f:nfl` for `f:nfl~Eagles`),
    #: so the interface can tell "NFL - Eagles" and "NFL" apart as two
    #: briefings on one subject.
    base: str = ""
    focus: tuple[str, ...] = ()
    topic_label: str = ""
    #: Who put this item in the mix: the owner, or a collaborator on a joint
    #: mix (11.7 packet). A listener id, so it is **stored and never served**
    #: - `as_dict` leaves it out and the app turns it into a face
    #: (`app._mix_out`). "" on rows older than joint mixes, read as the owner.
    added_by: str = ""
    #: **"Trending in <subject>"** (§914, the owner 12.14: "Popular, but still
    #: relevant to ME"): not a subject's briefing but a pick - the Trending
    #: edition's most-covered story in `base`'s subject that names what this
    #: listener chose, made per viewer in `app._mix_trending` from stories
    #: already written (`mix_trending.pick`). Its daily words are the
    #: subject's top five, played only when the edition holds no story in it.
    trending: bool = False

    def stored_dict(self) -> dict:
        """What the database keeps: everything served, plus who added it."""
        out = self.as_dict()
        if self.added_by:
            out["added_by"] = self.added_by
        return out

    def as_dict(self) -> dict:
        out = {
            "id": self.id, "title": self.title, "query": self.query,
            "custom": self.custom, "subtitle": self.subtitle, "icon": self.icon,
        }
        if self.follow:
            out.update(follow=True, base=self.base, focus=list(self.focus),
                       topic_label=self.topic_label)
        if self.trending:
            out.update(trending=True, base=self.base, topic_label=self.topic_label)
        # What a play of this item asks for, with `{date}` for the listener's
        # own today. Served rather than assembled by each client: prefetch
        # has to warm the same words a tap sends, or every warm is wasted.
        out["daily_prompt"] = daily_prompt(self)
        # What a tap sends *today*, already dated with the edition's day, and
        # the length it is played at (§143). The edition writes exactly these
        # words at exactly this length, so a tap is a cache hit; the
        # interface used to fill the date from the listener's own clock and
        # play at the search length, and missed on both.
        import daily_edition

        out["prompt"] = daily_edition.prompt_for(self)
        out["minutes"] = daily_edition.minutes()
        return out

    @classmethod
    def from_dict(cls, d: dict) -> "MixItem":
        by = str(d.get("added_by") or "")
        if d.get("trending") or str(d.get("id") or "").startswith(TRENDING_PREFIX):
            try:
                return replace(trending_item(str(d["id"])), added_by=by)
            except MixError:
                pass
        # A topic typed before §914 that asks for a subject's trending story
        # ("Trending Sports Story") is that pick now, wherever it is read.
        if d.get("custom") and not d.get("follow"):
            found = trending_subject(str(d.get("query") or ""))
            if found:
                return replace(trending_item(TRENDING_PREFIX + found), added_by=by)
        return cls(d["id"], d["title"], d["query"], d["custom"],
                   d.get("subtitle", ""), d.get("icon", "leaf"),
                   bool(d.get("follow", False)), d.get("base", ""),
                   tuple(d.get("focus", ())), d.get("topic_label", ""),
                   by)


#: Where the day goes in a daily prompt. Filled by whoever plays it - the
#: interface with the listener's local date, prefetch with the server's.
DAILY_DATE = "{date}"
#: The longest `date_label` there is, for measuring a prompt before the date
#: is known.
LONGEST_DATE = "Wednesday, September 30, 2026"
#: `/api/next`, a vibe and a saved item all take a query of up to 300
#: characters, and each of them is handed this prompt back.
MAX_PROMPT = 300
#: **A followed subject's daily episode is its top five** (PROBLEMS.md §877,
#: the owner 12.12: "Each category in the myFAM page should have one episode
#: at the top everyday that has the top 5 stories in that topic. This should
#: be 1 minute and 30 seconds total, and should briefly cover all five").
#: The words say so - episode intelligence searches for the day's stories,
#: not one development - and `is_roundup` reads them, so the length kind
#: (`episode_length.kind_for`) follows the words a tap sends and needs no
#: field anywhere. Both longer endings carry `ROUNDUP_MARK`; only a prompt so
#: long that neither fits falls back to "." and an ordinary briefing.
ROUNDUP_MARK = ": the top five stories of the last 24 hours"
#: Tried longest first, and the first that fits is used: a long typed topic
#: loses the instruction about yesterday before it loses its own words.
DAILY_ENDINGS = (
    ROUNDUP_MARK + ", each told briefly: what happened and why it matters. "
    "Skip background the listener heard yesterday.",
    ROUNDUP_MARK + ".",
    ".",
)
#: A topic somebody *typed* is not always a subject in the news, and wording
#: it as one is what produced the 24/09 bug: "Founders lesson of the day" was
#: sent as "The latest on Founders lesson of the day ... what happened in the
#: last 24 hours", so episode intelligence went looking for a publication by
#: that name and the episode reported that it had not been updated lately.
#: A typed topic names either a subject ("Eagles") or a *kind of thing* the
#: listener wants a fresh one of every day ("a stoic quote", "founders lesson
#: of the day"), and nothing short of a model call can tell which - so the
#: prompt says both and EI, which is that model call, decides. A followed
#: catalogue subject is always a subject and keeps `DAILY_ENDINGS`.
TYPED_HEAD = 'Today\'s daily episode of "{topic}", for ' + DAILY_DATE
TYPED_ENDINGS = (
    ". If that names something in the news, cover what happened in the last "
    "24 hours and why it matters. If it asks for a kind of thing (a lesson, a "
    "tip, a story), give a new one, never one from an earlier day.",
    ". If it is news, the last 24 hours; if it is a kind of thing, a new one, "
    "never an earlier day's.",
    ".",
)


def daily_prompt(item: "MixItem") -> str:
    """The question a followed or typed item asks, with `{date}` unfilled.

    **Every play of a mix is that day's edition, never a rerun** - the
    product promise is that playing the folder gives the most up-to-date
    version of each subject. So the prompt carries the date, and that is also
    what keeps one day's briefing from being served the next: the cache key
    is built from the words, dates included, and the near-match cache
    refuses any pair whose numbers differ (§137 has the test). Two listeners
    following the Eagles on the same day share one script, which is the
    shared-cost design working as intended.

    A narrowed item says "cover only Eagles, not NFL in general", because
    "NFL - Eagles" and plain "NFL" can sit in one mix as two briefings and
    must not come out as the same episode twice.

    "" for a bank episode: that is a written story and plays as itself.
    A trending pick's words are its subject's top five (§914): what plays
    when the Trending edition holds no story in that subject, and the same
    words a follower of the subject sends, so the two share one episode.
    """
    if item.trending:
        return daily_prompt(followed_item(item.base))
    if not (item.follow or item.custom):
        return ""
    if item.focus:
        shown = " and ".join(item.focus)
        # The "cover only" sentence is the first thing to go when a prompt
        # carrying several long specifics would not otherwise fit.
        heads = (f"The latest on {shown} ({item.topic_label}) as of {DAILY_DATE}. "
                 f"Cover only {shown}, not {item.topic_label} in general",
                 f"The latest on {shown} ({item.topic_label}) as of {DAILY_DATE}")
    elif item.custom and not item.follow:
        heads = (TYPED_HEAD.replace("{topic}", item.query),)
    else:
        heads = (f"The latest on {item.query} as of {DAILY_DATE}",)
    endings = TYPED_ENDINGS if (item.custom and not item.follow) else DAILY_ENDINGS
    for head in heads:
        for ending in endings:
            if len((head + ending).replace(DAILY_DATE, LONGEST_DATE)) <= MAX_PROMPT:
                return head + ending
    # Unreachable with today's limits (a typed topic is at most MAX_QUERY and
    # a followed one at most MAX_FOCUS_PER_ITEM x MAX_FOCUS); a test says so.
    return heads[-1] + endings[-1]


def is_roundup(query: str) -> bool:
    """Whether these are the words of a followed subject's daily top five
    (`DAILY_ENDINGS`): an edition's dated prompt carrying `ROUNDUP_MARK`.
    A typed topic's prompt never is - "a stoic quote" has no five stories."""
    text = str(query or "")
    return (text.startswith("The latest on ") and ROUNDUP_MARK in text
            and bool(_DATE_LABEL.search(text) or DAILY_DATE in text))


def date_label(day: date) -> str:
    """"Wednesday, September 23, 2026" - exactly what the interface's
    `toLocaleDateString("en-US", {weekday, month, day, year: long/numeric})`
    prints, so a date filled in here and one filled in there agree."""
    return f"{day:%A}, {day:%B} {day.day}, {day.year}"


_DATE_LABEL = re.compile(
    r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), "
    r"(?:January|February|March|April|May|June|July|August|September|October|"
    r"November|December) \d{1,2}, \d{4}\b")


def earlier_prompts(query: str, days: int) -> list:
    """The same daily prompt as it read on each of the `days` days before.

    Newest first, and [] for anything that is not a dated daily prompt. Found
    by the `date_label` in the words rather than by a stored item, because the
    prompt *is* the episode's identity: the day is the only thing that differs
    between one edition of a subject and the next, so replacing it is exactly
    how to name yesterday's.
    """
    match = _DATE_LABEL.search(query or "")
    if not match:
        return []
    try:
        day = datetime.strptime(match.group(0), "%A, %B %d, %Y").date()
    except ValueError:
        return []
    if date_label(day) != match.group(0):   # a weekday that is not that date's
        return []
    head, tail = query[:match.start()], query[match.end():]
    return [head + date_label(day - timedelta(days=n)) + tail
            for n in range(1, max(0, days) + 1)]


def prompt_for(item: "MixItem", day: Optional[date] = None) -> str:
    """What playing this item on `day` sends to the pipeline."""
    template = daily_prompt(item)
    if not template:
        return item.query
    return template.replace(DAILY_DATE, date_label(day or date.today()))


def _plain(text: str) -> str:
    return " ".join(str(text or "").split()).lower()


def plays_item(item: "MixItem", query: str) -> bool:
    """Whether `query` is what playing this item sends, on any day (§656's
    free-tier check: a mix's own episode is not a search). A bank item plays
    its query; a followed or typed one its dated prompt, any date."""
    asked = _plain(query)
    if not asked:
        return False
    if asked == _plain(item.query):
        return True
    template = daily_prompt(item)
    if not template:
        return False
    head, _, tail = _plain(template).partition(DAILY_DATE)
    return (asked.startswith(head) and asked.endswith(tail)
            and 0 < len(asked) - len(head) - len(tail) <= 40)


def _bank_item(topic_id: str) -> MixItem:
    topic = BANK_BY_ID[topic_id]
    return MixItem(topic.id, topic.title, topic.query, False, topic.subtitle, topic.icon)


def custom_item(query: str, title: str = "") -> MixItem:
    """A topic the listener typed. Its id is derived from the query, so the
    same question added twice is one entry rather than two."""
    query = " ".join(str(query).split())[:MAX_QUERY]
    if not query:
        raise MixError("Type what you want to hear about.")
    # "Trending sports story" asks for a pick, not a daily episode of those
    # words (§914): sent as typed, it reached the writer as "a kind of
    # thing" and came back as whichever sports story the search found first.
    found = trending_subject(query)
    if found:
        return trending_item(TRENDING_PREFIX + found)
    ident = "q:" + hashlib.sha1(query.lower().encode("utf-8")).hexdigest()[:10]
    title = " ".join(str(title).split())[:MAX_NAME] or query[:1].upper() + query[1:]
    # The facet, not the first tag: `tags_for_text` returns subtags too, and
    # the icon vocabulary is drawn per facet. Taking tags[0] would ask it for
    # a picture of "ai" and quietly get the fallback leaf.
    facets = facets_only(tags_for_text(query))
    return MixItem(ident, title, query, True, "Added by you", _ICON_FOR_TAG.get(
        facets[0] if facets else "", "leaf"))


def clean_focus(text: str) -> str:
    """One specific, as it will be shown and spoken. `,` separates items in
    the stored id list and `~`/`|` delimit a focus, so all three become
    spaces rather than being escaped: nobody's team is named with them."""
    text = " ".join(str(text).replace(",", " ").replace("~", " ")
                    .replace("|", " ").split())
    return text[:MAX_FOCUS].strip()


def followed_item(entry: str) -> MixItem:
    """`f:<catalogue id>` or `f:<catalogue id>~<url-encoded focus>`.

    **One focus per item.** "NFL - Eagles" and "NFL - Chiefs" are two items,
    and plain `f:nfl` beside them is "also all of NFL": each is its own
    briefing, its own row and its own play button, which a combined "Eagles
    and Chiefs" brief is not. The parser still accepts `a|b`, because a
    client that sends it should not lose a pick, but it is folded into one
    title and nothing in this app writes it.

    The id is rebuilt from the cleaned parts rather than stored as sent, so
    "Eagles" typed twice with different spacing is one item, not two.
    """
    base, _, raw = entry.partition("~")
    subject = CATALOGUE_BY_ID.get(base[2:])
    if subject is None:
        raise MixError(f"There is no topic called {base[2:]!r} to follow.")
    focus: list[str] = []
    for part in raw.split("|") if raw else ():
        f = clean_focus(unquote(part))
        if f and f.lower() not in (x.lower() for x in focus):
            focus.append(f)
    if len(focus) > MAX_FOCUS_PER_ITEM:
        raise MixError(f"Pick up to {MAX_FOCUS_PER_ITEM} specifics per topic.")
    # Encoded exactly as the interface's `encodeURIComponent` does, which
    # leaves `!'()*` alone, so an id the client built and the one stored here
    # are the same string.
    ident = base + ("~" + "|".join(quote(f, safe="!'()*") for f in focus) if focus else "")
    shown = ", ".join(focus)
    return MixItem(
        ident,
        # The row is titled by its specific alone - "OpenAI", not "Startups
        # \u00b7 OpenAI" (10.16 packet, §285) - and the subject it hangs
        # under moves to the line beneath.
        shown if focus else subject.label,
        subject.label, False,
        (f"{subject.label} \u00b7 new briefing every day" if focus
         else "New briefing every day"),
        subject.icon, True, base, tuple(focus), subject.label,
    )


#: A trending pick's id: `t:<catalogue id>` (§914).
TRENDING_PREFIX = "t:"
#: The words that ask for what is trending rather than a subject's news.
_TRENDING_ASK = re.compile(
    r"^(?:what(?:'|\u2019)?s\s+|whats\s+)?(?:the\s+)?"
    r"(?:trending|top|biggest|hottest|most\s+popular)\s+"
    r"(?:in\s+|on\s+)?(?P<subject>.+?)"
    r"(?:\s+(?:story|stories|news|headlines?))?(?:\s+(?:today|right\s+now|now))?\s*[?.!]*$",
    re.I)


def trending_subject(query: str) -> str:
    """The catalogue subject a typed topic asks for the trending story in -
    "Trending Sports Story", "top NFL story", "what's trending in business"
    - or "" when it asks for anything else. Only a subject the catalogue
    knows by its label or id: anything wider is the typed topic it was."""
    match = _TRENDING_ASK.match(" ".join(str(query or "").split()))
    if not match:
        return ""
    words = match.group("subject").strip().lower()
    for candidate in (words, words[:-1] if words.endswith("s") else words + "s"):
        for entry in CATALOGUE_BY_ID.values():
            if candidate in (entry.label.lower(), entry.id.replace("-", " ")):
                return entry.id
    return ""


def trending_item(entry: str) -> MixItem:
    """`t:<catalogue id>`: "Trending in Sports", picked per listener (§914)."""
    subject = CATALOGUE_BY_ID.get(entry[len(TRENDING_PREFIX):].split("~", 1)[0])
    if subject is None or not entry.startswith(TRENDING_PREFIX):
        raise MixError(f"There is no topic called {entry[2:]!r} to follow.")
    return MixItem(
        TRENDING_PREFIX + subject.id, f"Trending in {subject.label}",
        subject.label, False,
        "The most-covered story, picked for what you follow",
        subject.icon, base="f:" + subject.id, topic_label=subject.label,
        trending=True)


def taste_tags(item: MixItem) -> tuple[str, ...]:
    """What adding this item to a mix says about the listener's taste
    (§202, the `mix_add` event): a bank topic's tags, a followed subject's
    catalogue tags plus whatever its focus names ("NFL - Eagles" reaches the
    Eagles), a typed question's words."""
    if item.trending:
        subject = CATALOGUE_BY_ID.get(item.base[2:])
        return tuple(sorted(subject.tags)) if subject else ()
    if item.follow:
        subject = CATALOGUE_BY_ID.get(item.base[2:])
        found = set(subject.tags) if subject else set()
        words = " ".join((item.topic_label,) + tuple(item.focus))
        return tuple(sorted(found | set(tags_for_text(words))))
    if item.id in BANK_BY_ID:
        return BANK_BY_ID[item.id].tags
    return _topics.tags_for_id(item.id, item.query)


def clean_cover(cover: str) -> str:
    """A mix's cover photo, as a data URL, or "" for none.

    Arrives inline; the store keeps it in the bucket when there is one
    (`image_store`, §330) and the row keeps its `/api/image/` path, which is
    accepted back here as it is. Refused rather than trimmed when it is not
    an image, because a cover that silently fails to draw looks like the app
    lost it.
    """
    cover = str(cover or "").strip()
    if not cover:
        return ""
    if image_store.is_url(cover):
        return cover
    if len(cover) > MAX_COVER_CHARS:
        raise MixError("That photo is too large. Try a smaller one.")
    if not cover.startswith(_COVER_PREFIXES):
        raise MixError("A cover has to be a photo.")
    try:
        base64.b64decode(cover.split(",", 1)[1], validate=True)
    except (binascii.Error, ValueError):
        raise MixError("That photo could not be read.") from None
    return cover


#: A typed topic still deserves a picture: its facet's tab drawing, as
#: `subject_icons.WORLDS` names it (the category audit: the old names here,
#: "sports", "business", "tech", "music", were no drawing at all and drew the
#: news card).
_ICON_FOR_TAG = {
    "sports": "trophy", "business": "briefcase", "money": "chart",
    "tech": "chip", "science": "atom", "health": "pulse",
    "culture": "palette", "world": "globe",
}


@dataclass
class Mix:
    id: str
    user_id: str
    name: str
    items: list[MixItem]
    created_at: float
    updated_at: float
    #: Public mixes appear on the listener's profile and in DailyFAM search.
    #: A mix somebody *makes* is public by default (`MixStore.create`, at the
    #: owner's direction); this field's own default is False because it is
    #: also what a copy of somebody else's mix and an old row read as.
    public: bool = False
    #: A data URL, or "" - see `clean_cover`.
    cover: str = ""
    #: Where this mix was added from, when it is a copy of somebody else's
    #: public mix: that mix's id, and its owner. Both "" for a mix somebody
    #: made. The owner is kept server-side only - `as_dict` never carries a
    #: listener id - and is what lets the list say whose mix it came from.
    source_id: str = ""
    source_user: str = ""
    #: When the listener means to hear this mix, "HH:MM" in `listen_tz`, or
    #: "". It never moves the edition (05:00 Eastern writes every active mix); it is
    #: when `push.py` tells their phone the mix is ready.
    listen_at: str = ""
    #: The listener's IANA zone for `listen_at`; "" reads as the edition's.
    listen_tz: str = ""
    #: When an episode of this mix was last played (§359), 0 for never. What
    #: decides whether the edition writes it: a mix nobody has played, made
    #: or edited in `DAILY_EDITION_ACTIVE_HOURS` is dormant (`is_active`).
    played_at: float = 0.0

    def last_active(self) -> float:
        """The latest of made, edited and played - what dormancy is timed from.

        Made and edited count so a new mix is not dormant before anybody could
        have played it; the rule itself is about plays."""
        return max(float(self.created_at or 0.0), float(self.updated_at or 0.0),
                   float(self.played_at or 0.0))

    def is_active(self, now: float, hours: float) -> bool:
        """Whether the edition writes this mix ahead (§359). `hours` <= 0
        means every mix is active, as before dormancy existed.

        **A mix with a listen time is never dormant**: its owner asked to be
        told every day that it is ready (`push.py`), and a push for a mix
        nobody wrote would be a broken promise - as would going quiet."""
        if hours <= 0 or self.listen_at:
            return True
        return now - self.last_active() < hours * 3600.0

    @property
    def topic_ids(self) -> list[str]:
        """Shared members - bank topics and followed subjects - which is what
        the shared-cost design is measured on. Typed topics are not."""
        return [i.id for i in self.items if not i.custom]

    def public_dict(self) -> dict:
        """As anybody but its owner sees it: without the listen time, which
        says when (and in which zone) this person listens."""
        body = self.as_dict()
        body.pop("listen_at", None)
        body.pop("listen_tz", None)
        return body

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "topic_ids": list(self.topic_ids),
            "items": [i.as_dict() for i in self.items],
            # Kept for anything still reading `topics`; bank entries only.
            "topics": [i.as_dict() for i in self.items if not i.custom],
            "custom_count": sum(1 for i in self.items if i.custom),
            "public": self.public,
            "cover": self.cover,
            "source_id": self.source_id,
            "listen_at": self.listen_at,
            "listen_tz": self.listen_tz,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def clean_name(name: str) -> str:
    # A public mix's name is read by strangers: slurs out (§224).
    name = content_filter.clean_line(name, MAX_NAME)
    if not name:
        raise MixError("Give the playlist a name.")
    return name


def stamp(items: Sequence[MixItem], by: str,
          before: Sequence[MixItem] = ()) -> list[MixItem]:
    """Who added each item: what it already said if it was in the mix
    before this write, else `by`. A reorder or a removal changes nobody's
    name on anything."""
    had = {i.id.lower(): i.added_by for i in before}
    return [replace(i, added_by=had[i.id.lower()] if i.id.lower() in had else by)
            for i in items]


def clean_items(raw: Sequence) -> list[MixItem]:
    """Normalise whatever the interface sent into an ordered list of items.

    Accepts followed subjects (`f:nfl`, `f:nfl~Eagles`) and legacy bank ids
    as bare strings, and typed topics as `{"query": "...", "title": "..."}`.
    De-duplicated, order preserved.

    An unknown bank id is an error rather than something to drop quietly: a
    mix that silently loses a topic looks like the app forgot, which is the
    kind of invisible failure this project keeps paying for. A *typed* topic
    cannot be unknown - it is whatever they wrote.
    """
    items: list[MixItem] = []
    seen: set[str] = set()
    for entry in raw:
        if isinstance(entry, str) and entry.startswith("f:"):
            item = followed_item(entry)
        elif isinstance(entry, str) and entry.startswith(TRENDING_PREFIX):
            item = trending_item(entry)
        elif isinstance(entry, str):
            if entry not in BANK_BY_ID:
                raise MixError(f"There is no topic called {entry!r}.")
            item = _bank_item(entry)
        elif isinstance(entry, dict) and entry.get("query"):
            item = custom_item(entry["query"], entry.get("title", ""))
        elif isinstance(entry, dict) and entry.get("id") in BANK_BY_ID:
            item = _bank_item(entry["id"])
        else:
            raise MixError("A playlist entry needs either a topic id or a question.")
        # Case-folded, so "Eagles" and "eagles" are one briefing, not two.
        if item.id.lower() not in seen:
            seen.add(item.id.lower())
            items.append(item)
    if len(items) > MAX_TOPICS:
        raise MixError(f"A playlist holds up to {MAX_TOPICS} topics.")
    return items


#: Every column `_row_to_mix` reads, in its order.
_COLUMNS = ("id, user_id, name, topic_ids, created_at, updated_at, items, public,"
            " cover, source_id, source_user, listen_at, listen_tz, played_at")

#: How many public mixes one search returns. Covers are inline data URLs, so
#: this is also what bounds the size of the response.
MAX_PUBLIC_RESULTS = 40
#: How many public rows a search reads before matching. Matching is done here
#: rather than in SQL because an item's titles live inside a JSON column.
PUBLIC_SCAN = 2000


def owner_label(name: str, handle: str) -> str:
    """How a mix's owner is named on somebody else's copy."""
    return ("@" + handle) if handle else (name or "another listener")


def match_score(mix: "Mix", query: str, owner_name: str = "",
                owner_handle: str = "") -> int:
    """How well a public mix answers a DailyFAM search, 0 meaning not at all.

    Three things a mix can be found by, and every word typed has to be found
    in one of them: its **name** ("gym"), a **topic in it** ("AI updates" -
    title, question or the specific it is narrowed to), or **whose it is**
    (a name or handle, "@sam" or "sam"). So "gym" and "AI updates" both find a
    mix called Gym that follows AI updates, and typing somebody's handle
    lists every public mix they have.

    The score only orders what matched: a hit on the name outranks a hit on
    the owner, which outranks a hit inside a topic, because the name is what
    somebody who types a word most likely meant.
    """
    words = [w.lstrip("@") for w in query.lower().split()]
    words = [w for w in words if w]
    if not words:
        return 1
    name = mix.name.lower()
    owner = f"{owner_name} {owner_handle}".lower()
    # A followed subject is findable by its catalogue id as well as its
    # label, so "ai" finds a mix following Artificial Intelligence (`f:ai`).
    topics = " ".join(
        f"{i.title} {i.query} {' '.join(i.focus)} {i.topic_label} "
        f"{i.base[2:].replace('-', ' ') if i.base.startswith('f:') else ''}"
        for i in mix.items
    ).lower()
    whole = " ".join(words)
    score = 0
    for w in words:
        if _has_word(name, w):
            score += 3
        elif _has_word(owner, w):
            score += 2
        elif _has_word(topics, w):
            score += 1
        else:
            return 0
    if whole in name:
        score += 4
    elif whole in topics:
        score += 2
    return score


def _has_word(text: str, word: str) -> bool:
    """Whether some word in `text` starts with `word`: "gy" finds Gym while
    it is being typed, and "ai" does not find "Taiwan" or "daily"."""
    return any(token.startswith(word) for token in re.findall(r"[\w']+", text))


#: How far back dailyFAM's "Your playlists" counts plays (§986).
PLAYS_WINDOW = 30 * 86400.0
#: Episodes of one playlist started within this of each other are one listen.
PLAY_GAP = 3600.0
#: How many playlists dailyFAM leads with.
TOP_MIXES = 4


class MixStore:
    def __init__(self, path: str | None = None) -> None:
        self.path = data_path("MIXES_DB", "mixes.db", path)
        self._local = threading.local()
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS mixes (
                       id         TEXT PRIMARY KEY,
                       user_id    TEXT NOT NULL,
                       name       TEXT NOT NULL,
                       topic_ids  TEXT NOT NULL DEFAULT '',
                       created_at REAL NOT NULL,
                       updated_at REAL NOT NULL
                   )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS mixes_user ON mixes(user_id, created_at)")
            # Mixes shipped holding bank ids only. Typed topics need more than
            # an id, so the full ordered list moved to JSON; `topic_ids` stays
            # as the bank-only view an older row would have written.
            try:
                conn.execute("ALTER TABLE mixes ADD COLUMN items TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                pass
            try:
                conn.execute("ALTER TABLE mixes ADD COLUMN public INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass
            for column in ("cover", "source_id", "source_user", "listen_at", "listen_tz"):
                try:
                    conn.execute(f"ALTER TABLE mixes ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
                except sqlite3.OperationalError:
                    pass
            # When it was last played (§359): what the edition's dormancy
            # rule reads. 0 for a row older than the column.
            try:
                conn.execute("ALTER TABLE mixes ADD COLUMN played_at REAL NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass
            conn.execute("CREATE INDEX IF NOT EXISTS mixes_public ON mixes(public, updated_at)")
            # Joint mixes (11.7 packet): the owner's invite link carries
            # `join_token`; whoever opens it signed in becomes a member, and
            # a member may add, remove and reorder topics - nothing else.
            try:
                conn.execute("ALTER TABLE mixes ADD COLUMN join_token TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                pass
            conn.execute(
                """CREATE TABLE IF NOT EXISTS mix_members (
                       mix_id    TEXT NOT NULL,
                       user_id   TEXT NOT NULL,
                       joined_at REAL NOT NULL,
                       PRIMARY KEY (mix_id, user_id)
                   )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS mix_members_user ON mix_members(user_id)")
            # Each time a listener sat down to a playlist (§986): what puts
            # their four most played at the top of dailyFAM. `at` is when it
            # began and `until` its last episode's start. Kept for
            # `PLAYS_WINDOW` and pruned on write.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS mix_plays (
                       user_id TEXT NOT NULL,
                       mix_id  TEXT NOT NULL,
                       at      REAL NOT NULL,
                       until   REAL NOT NULL,
                       PRIMARY KEY (user_id, mix_id, at)
                   )"""
            )

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = store_db.connect(self.path, timeout=5.0, isolation_level=None)
            store_db.use_wal(conn)
            self._local.conn = conn
        return conn

    def _row_to_mix(self, row) -> Mix:
        items: list[MixItem] = []
        raw = row[6] if len(row) > 6 else ""
        if raw:
            try:
                items = [MixItem.from_dict(d) for d in json.loads(raw)]
                # Two typed topics read as one trending pick (§914,
                # "Trending Sports Story" and "top sports story") are one row.
                seen: set = set()
                items = [i for i in items
                         if not (i.id in seen or seen.add(i.id))]
            except Exception:
                log.exception("unreadable mix items; falling back to bank ids")
        if not items:
            items = [_bank_item(t) for t in row[3].split(",") if t in BANK_BY_ID]
        return Mix(row[0], row[1], row[2], items, row[4], row[5],
                   bool(row[7]) if len(row) > 7 else False,
                   (row[8] or "") if len(row) > 8 else "",
                   (row[9] or "") if len(row) > 9 else "",
                   (row[10] or "") if len(row) > 10 else "",
                   (row[11] or "") if len(row) > 11 else "",
                   (row[12] or "") if len(row) > 12 else "",
                   float(row[13] or 0.0) if len(row) > 13 else 0.0)

    def public_for_user(self, user_id: str) -> list[Mix]:
        """What this listener has chosen to show on their profile."""
        return [m for m in self.list_for_user(user_id) if m.public]

    def all_mixes(self, limit: int = 20000) -> list[Mix]:
        """Every mix on the deployment, oldest first - for the DailyFAM
        edition (§143), which writes one episode per distinct subject across
        all of them. Bounded, because this reads the whole table."""
        try:
            rows = self._conn().execute(
                "SELECT " + _COLUMNS + " FROM mixes ORDER BY created_at LIMIT ?",
                (int(limit),),
            ).fetchall()
        except Exception:
            log.exception("could not read every mix")
            return []
        return [self._row_to_mix(r) for r in rows]

    def with_listen_time(self, limit: int = 20000) -> list[Mix]:
        """Every mix somebody gave a listen time - what `push.py` checks each
        minute, so it never reads the mixes nobody is waiting on."""
        try:
            rows = self._conn().execute(
                "SELECT " + _COLUMNS + " FROM mixes WHERE listen_at != '' LIMIT ?",
                (int(limit),),
            ).fetchall()
        except Exception:
            log.exception("could not read mixes with a listen time")
            return []
        return [self._row_to_mix(r) for r in rows]

    def list_for_user(self, user_id: str) -> list[Mix]:
        if not user_id:
            return []
        try:
            rows = self._conn().execute(
                "SELECT " + _COLUMNS + " FROM mixes WHERE user_id = ? ORDER BY created_at",
                (user_id,),
            ).fetchall()
        except Exception:
            log.exception("could not list mixes")
            return []
        return [self._row_to_mix(r) for r in rows]

    def get(self, user_id: str, mix_id: str) -> Optional[Mix]:
        try:
            row = self._conn().execute(
                "SELECT " + _COLUMNS + " FROM mixes WHERE id = ? AND user_id = ?",
                (mix_id, user_id),
            ).fetchone()
        except Exception:
            log.exception("could not read mix")
            return None
        return self._row_to_mix(row) if row else None

    def note_played(self, user_id: str, mix_id: str,
                    now: Optional[float] = None) -> bool:
        """Stamp this mix as played now (§359). True if it was this listener's.

        Its own column, never `updated_at`: a play is not an edit, and the
        public list is ordered by edits."""
        now = time.time() if now is None else now
        try:
            cur = self._conn().execute(
                "UPDATE mixes SET played_at = ? WHERE id = ? AND user_id = ?",
                (float(now), mix_id, user_id))
        except Exception:
            log.exception("could not note a mix play")
            return False
        return bool(getattr(cur, "rowcount", 0))

    def count_play(self, user_id: str, mix_id: str,
                   now: Optional[float] = None) -> bool:
        """Count one listen to this playlist by this listener (§986).

        The client says so at every episode of it, so a second inside
        `PLAY_GAP` of the last belongs to the same listen: a playlist of
        seven topics heard once is one play, not seven."""
        if not user_id or not mix_id:
            return False
        now = float(time.time() if now is None else now)
        try:
            conn = self._conn()
            cur = conn.execute(
                "UPDATE mix_plays SET until = ? WHERE user_id = ? AND mix_id = ?"
                " AND until > ?", (now, user_id, mix_id, now - PLAY_GAP))
            if not getattr(cur, "rowcount", 0):
                conn.execute(
                    "INSERT OR IGNORE INTO mix_plays (user_id, mix_id, at, until)"
                    " VALUES (?, ?, ?, ?)", (user_id, mix_id, now, now))
                conn.execute("DELETE FROM mix_plays WHERE user_id = ? AND until < ?",
                             (user_id, now - PLAYS_WINDOW))
            return True
        except Exception:
            log.exception("could not count a mix play")
            return False

    def plays_for(self, user_id: str, now: Optional[float] = None) -> dict:
        """`{mix_id: (plays, last played)}` over the last `PLAYS_WINDOW`."""
        if not user_id:
            return {}
        now = float(time.time() if now is None else now)
        try:
            rows = self._conn().execute(
                "SELECT mix_id, COUNT(*), MAX(until) FROM mix_plays"
                " WHERE user_id = ? AND until >= ? GROUP BY mix_id",
                (user_id, now - PLAYS_WINDOW)).fetchall()
        except Exception:
            log.exception("could not read mix plays")
            return {}
        return {r[0]: (int(r[1]), float(r[2])) for r in rows}

    def top_for_user(self, user_id: str, shown: Sequence, joint: Iterable[str] = (),
                     limit: int = TOP_MIXES, now: Optional[float] = None) -> list:
        """The ids of the playlists dailyFAM leads with (§986), best first.

        The owner's order: most played by this listener over the last 30
        days, the one played latest ahead on a tie; and when fewer than four
        have been played, the rest by how recently they were made.

        A playlist played before plays were counted has only its `played_at`
        stamp, read as one play - but not a joint one's, which any member
        sets."""
        now = float(time.time() if now is None else now)
        plays, joint = self.plays_for(user_id, now), set(joint)

        def order(mix):
            count, last = plays.get(mix.id, (0, 0.0))
            stamp = float(getattr(mix, "played_at", 0.0) or 0.0)
            if (not count and mix.user_id == user_id and mix.id not in joint
                    and stamp >= now - PLAYS_WINDOW):
                count, last = 1, stamp
            return (-count, -last, -float(mix.created_at or 0.0), mix.id)

        return [m.id for m in sorted(shown, key=order)[:max(0, int(limit))]]

    def create(self, user_id: str, name: str, topic_ids: Sequence = (),
               cover: str = "", public: bool = True, made_from: str = "") -> Mix:
        """A new mix, public unless asked otherwise - a mix is found and
        added by other listeners in DailyFAM search, and one that starts
        private is one nobody else ever sees."""
        if not user_id:
            raise MixError("No listener id; playlists are saved per person.")
        name = clean_name(name)
        items = stamp(clean_items(topic_ids), user_id)
        cover = clean_cover(cover)
        existing = self.list_for_user(user_id)
        if len(existing) >= MAX_MIXES_PER_USER:
            raise MixError(f"You already have {MAX_MIXES_PER_USER} playlists.")
        if any(m.name.lower() == name.lower() for m in existing):
            raise MixError(f"You already have a playlist called {name}.")
        cover = image_store.keep("cover", cover)
        now = time.time()
        # `made_from` is kept where a copy keeps the mix it came from: the
        # one other thing a mix can be made from is the listener's followed
        # topics (`FROM_FOLLOWS`, §697).
        mix = Mix(uuid.uuid4().hex[:12], user_id, name, items, now, now,
                  public=bool(public), cover=cover, source_id=str(made_from or ""))
        self._conn().execute(
            "INSERT INTO mixes (id, user_id, name, topic_ids, created_at, updated_at, items,"
            " cover, public, source_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (mix.id, user_id, name, ",".join(mix.topic_ids), now, now,
             json.dumps([i.stored_dict() for i in items]), cover, int(mix.public),
             mix.source_id),
        )
        return mix

    def update(
        self,
        user_id: str,
        mix_id: str,
        name: Optional[str] = None,
        topic_ids: Optional[Sequence] = None,
        public: Optional[bool] = None,
        cover: Optional[str] = None,
        listen_at: Optional[str] = None,
        listen_tz: Optional[str] = None,
    ) -> Mix:
        """`None` leaves a field as it is; `cover=""` removes the cover and
        `listen_at=""` the listen time."""
        mix = self.get(user_id, mix_id)
        if not mix:
            raise MixError("That playlist no longer exists.")
        if name is not None:
            mix.name = clean_name(name)
            clash = [
                m for m in self.list_for_user(user_id)
                if m.id != mix_id and m.name.lower() == mix.name.lower()
            ]
            if clash:
                raise MixError(f"You already have a playlist called {mix.name}.")
        if topic_ids is not None:
            mix.items = stamp(clean_items(topic_ids), user_id, mix.items)
        if public is not None:
            mix.public = bool(public)
        replaced = ""
        if cover is not None:
            kept = image_store.keep("cover", clean_cover(cover))
            if kept != mix.cover:
                replaced = mix.cover
            mix.cover = kept
        if listen_at is not None:
            import push
            try:
                mix.listen_at = push.clean_listen_at(listen_at)
            except ValueError as exc:
                raise MixError(str(exc)) from None
        if listen_tz is not None:
            import push
            mix.listen_tz = push.clean_zone(listen_tz)
        mix.updated_at = time.time()
        self._conn().execute(
            "UPDATE mixes SET name = ?, topic_ids = ?, updated_at = ?, items = ?,"
            " public = ?, cover = ?, listen_at = ?, listen_tz = ?"
            " WHERE id = ? AND user_id = ?",
            (mix.name, ",".join(mix.topic_ids), mix.updated_at,
             json.dumps([i.stored_dict() for i in mix.items]), int(mix.public),
             mix.cover, mix.listen_at, mix.listen_tz, mix_id, user_id),
        )
        self._release_covers([replaced])
        return mix

    def get_public(self, mix_id: str, viewer: str = "") -> Optional[Mix]:
        """Anybody's mix by id, but only if its owner made it public - or it
        is the viewer's own. A private mix is not found, which is the same
        answer as a mix that does not exist, on purpose."""
        try:
            row = self._conn().execute(
                "SELECT " + _COLUMNS + " FROM mixes WHERE id = ?", (mix_id,),
            ).fetchone()
        except Exception:
            log.exception("could not read mix")
            return None
        if not row:
            return None
        mix = self._row_to_mix(row)
        if mix.public or (viewer and mix.user_id == viewer):
            return mix
        return None

    def all_public(self, exclude_user: str = "", limit: int = PUBLIC_SCAN) -> list[Mix]:
        """Every public mix, most recently changed first, bar one listener's
        own - DailyFAM's search is for finding *other people's* mixes."""
        try:
            rows = self._conn().execute(
                "SELECT " + _COLUMNS + " FROM mixes WHERE public = 1 AND user_id != ?"
                " ORDER BY updated_at DESC LIMIT ?",
                (exclude_user or "", int(limit)),
            ).fetchall()
        except Exception:
            log.exception("could not list public mixes")
            return []
        return [self._row_to_mix(r) for r in rows]

    def added_from(self, user_id: str) -> set[str]:
        """The ids of the public mixes this listener has already added."""
        return {m.source_id for m in self.list_for_user(user_id) if m.source_id}

    def add_copy(self, user_id: str, source: Mix, owner: str = "") -> Mix:
        """Add somebody else's public mix to this listener's DailyFAM.

        **A copy, not a link.** It is theirs from now on - to play, rename,
        re-cover and edit - and it does not change when the original does or
        vanish when the original is made private or deleted. A mix is a
        routine, and a routine that could be rewritten by somebody else
        overnight is not one you can rely on. `source_id` remembers where it
        came from, which is what stops the same mix being added twice and
        lets the list say whose it was.

        The name is kept where it is free; a clash takes the owner's handle
        ("Gym · @sam") before it takes a number, because a listener with two
        mixes called Gym needs to know which is which.
        """
        if not user_id:
            raise MixError("No listener id; playlists are saved per person.")
        if source.user_id == user_id:
            raise MixError("That playlist is already yours.")
        existing = self.list_for_user(user_id)
        if any(m.source_id == source.id for m in existing):
            raise MixError("That playlist is already in your myFAM.")
        if len(existing) >= MAX_MIXES_PER_USER:
            raise MixError(f"You already have {MAX_MIXES_PER_USER} playlists.")
        taken = {m.name.lower() for m in existing}
        name = source.name
        if name.lower() in taken and owner:
            name = clean_name(f"{source.name} \u00b7 {owner}")
        n = 2
        base = name
        while name.lower() in taken:
            name = clean_name(f"{base[:MAX_NAME - 4]} {n}")
            n += 1
        # A typed topic says "Added by you" under it, which on a copy is
        # somebody else's words about somebody else.
        items = [replace(i, subtitle=f"From {owner}'s playlist" if owner else "From the original playlist")
                 if i.custom else i for i in source.items]
        # A copy is the copier's alone: nobody else's name rides along.
        items = [replace(i, added_by="") for i in items]
        now = time.time()
        mix = Mix(uuid.uuid4().hex[:12], user_id, name, items, now, now,
                  cover=source.cover, source_id=source.id, source_user=source.user_id)
        self._conn().execute(
            "INSERT INTO mixes (id, user_id, name, topic_ids, created_at, updated_at, items,"
            " cover, source_id, source_user) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (mix.id, user_id, name, ",".join(mix.topic_ids), now, now,
             json.dumps([i.stored_dict() for i in items]), mix.cover, source.id,
             source.user_id),
        )
        return mix

    def remove_copy(self, user_id: str, source_id: str) -> bool:
        """Take somebody else's mix back out of this listener's DailyFAM.

        Keyed on where the copy came from rather than the copy's own id,
        because the (+) that added it only knows the original - and it is
        the same button that takes it away again.
        """
        if not user_id or not source_id:
            return False
        covers = self._covers("user_id = ? AND source_id = ?", (user_id, source_id))
        cur = self._conn().execute(
            "DELETE FROM mixes WHERE user_id = ? AND source_id = ?", (user_id, source_id)
        )
        self._release_covers(covers)
        return bool(cur.rowcount)

    def delete(self, user_id: str, mix_id: str) -> bool:
        covers = self._covers("id = ? AND user_id = ?", (mix_id, user_id))
        cur = self._conn().execute(
            "DELETE FROM mixes WHERE id = ? AND user_id = ?", (mix_id, user_id)
        )
        if cur.rowcount:
            self._conn().execute("DELETE FROM mix_members WHERE mix_id = ?", (mix_id,))
            self._conn().execute("DELETE FROM mix_plays WHERE mix_id = ?", (mix_id,))
        self._release_covers(covers)
        return bool(cur.rowcount)

    # ---------------- Joint mixes (11.7 packet) ----------------
    # Spotify's collaborative playlist: the owner shares an invite link, and
    # whoever opens it signed in can add, remove and reorder the mix's
    # topics. The mix stays the owner's - its name, cover, visibility, listen
    # time and deletion are theirs alone - and the morning edition writes it
    # once, as it always did, because it is still one mix.

    def _get_any(self, mix_id: str) -> Optional[Mix]:
        try:
            row = self._conn().execute(
                "SELECT " + _COLUMNS + " FROM mixes WHERE id = ?", (mix_id,)).fetchone()
        except Exception:
            log.exception("could not read mix")
            return None
        return self._row_to_mix(row) if row else None

    def is_member(self, mix_id: str, user_id: str) -> bool:
        if not mix_id or not user_id:
            return False
        try:
            return self._conn().execute(
                "SELECT 1 FROM mix_members WHERE mix_id = ? AND user_id = ?",
                (mix_id, user_id)).fetchone() is not None
        except Exception:
            log.exception("could not read mix members")
            return False

    def members(self, mix_id: str) -> list[str]:
        """Everybody but the owner who may edit this mix, first joined first."""
        try:
            return [r[0] for r in self._conn().execute(
                "SELECT user_id FROM mix_members WHERE mix_id = ? ORDER BY joined_at",
                (mix_id,))]
        except Exception:
            log.exception("could not read mix members")
            return []

    def joined(self, user_id: str) -> list[Mix]:
        """The joint mixes this listener was invited into, oldest join first."""
        if not user_id:
            return []
        try:
            ids = [r[0] for r in self._conn().execute(
                "SELECT mix_id FROM mix_members WHERE user_id = ? ORDER BY joined_at",
                (user_id,))]
        except Exception:
            log.exception("could not list joined mixes")
            return []
        return [m for m in (self._get_any(i) for i in ids) if m is not None]

    def get_editable(self, user_id: str, mix_id: str) -> Optional[Mix]:
        """The mix if this listener owns it or is a member of it."""
        mix = self.get(user_id, mix_id)
        if mix is not None:
            return mix
        return self._get_any(mix_id) if self.is_member(mix_id, user_id) else None

    def update_items(self, editor: str, mix_id: str, topic_ids: Sequence) -> Mix:
        """A member's edit: the topics, in their order, and nothing else."""
        mix = self.get_editable(editor, mix_id)
        if mix is None:
            raise MixError("That playlist no longer exists.")
        mix.items = stamp(clean_items(topic_ids), editor, mix.items)
        mix.updated_at = time.time()
        self._conn().execute(
            "UPDATE mixes SET topic_ids = ?, updated_at = ?, items = ? WHERE id = ?",
            (",".join(mix.topic_ids), mix.updated_at,
             json.dumps([i.stored_dict() for i in mix.items]), mix_id),
        )
        return mix

    def invite_token(self, owner: str, mix_id: str) -> str:
        """The owner's invite for this mix, made the first time it is asked
        for and the same link every time after, until `stop_joint`."""
        mix = self.get(owner, mix_id)
        if mix is None:
            raise MixError("That playlist no longer exists.")
        # Minted only where there is none, then read back: two requests at
        # once agree on one link instead of the second killing the first's.
        self._conn().execute(
            "UPDATE mixes SET join_token = ? WHERE id = ? AND user_id = ? AND join_token = ''",
            (secrets.token_urlsafe(12), mix_id, owner))
        row = self._conn().execute(
            "SELECT join_token FROM mixes WHERE id = ?", (mix_id,)).fetchone()
        return (row[0] if row else "") or ""

    def stop_joint(self, owner: str, mix_id: str) -> bool:
        """The owner makes it theirs alone again: the link stops working and
        every member is taken off. What they added stays in the mix."""
        if self.get(owner, mix_id) is None:
            return False
        self._conn().execute(
            "UPDATE mixes SET join_token = '' WHERE id = ? AND user_id = ?", (mix_id, owner))
        self._conn().execute("DELETE FROM mix_members WHERE mix_id = ?", (mix_id,))
        return True

    def join(self, user_id: str, token: str) -> Mix:
        """Open an invite: this listener becomes a member of that mix.
        Opening it again, or opening your own, changes nothing."""
        if not user_id:
            raise MixError("No listener id; playlists are saved per person.")
        token = str(token or "").strip()[:64]
        row = None
        if token:
            row = self._conn().execute(
                "SELECT id, user_id FROM mixes WHERE join_token = ?", (token,)).fetchone()
        if not row:
            raise MixError("That invite has been turned off, or the playlist no longer exists.")
        mix_id, owner = row[0], row[1]
        mix = self._get_any(mix_id)
        if mix is None:
            raise MixError("That invite has been turned off, or the playlist no longer exists.")
        if owner == user_id or self.is_member(mix_id, user_id):
            return mix
        if len(self.members(mix_id)) >= MAX_COLLABORATORS:
            raise MixError(f"A joint playlist holds up to {MAX_COLLABORATORS} people besides its owner.")
        self._conn().execute(
            "INSERT OR IGNORE INTO mix_members (mix_id, user_id, joined_at) VALUES (?, ?, ?)",
            (mix_id, user_id, time.time()))
        return mix

    def mix_id_of_token(self, token: str) -> str:
        """Which mix an invite opens, or ""."""
        token = str(token or "").strip()[:64]
        if not token:
            return ""
        try:
            row = self._conn().execute(
                "SELECT id FROM mixes WHERE join_token = ?", (token,)).fetchone()
        except Exception:
            log.exception("could not read an invite")
            return ""
        return row[0] if row else ""

    def owner_of_token(self, token: str) -> str:
        """Whose mix an invite opens, or "" for one that opens nothing."""
        token = str(token or "").strip()[:64]
        if not token:
            return ""
        try:
            row = self._conn().execute(
                "SELECT user_id FROM mixes WHERE join_token = ?", (token,)).fetchone()
        except Exception:
            log.exception("could not read an invite")
            return ""
        return row[0] if row else ""

    def leave(self, user_id: str, mix_id: str) -> bool:
        """A member takes themselves off. What they added stays."""
        cur = self._conn().execute(
            "DELETE FROM mix_members WHERE mix_id = ? AND user_id = ?", (mix_id, user_id))
        return bool(cur.rowcount)

    def joint_ids(self, mix_ids: Sequence[str]) -> set[str]:
        """Which of these mixes have at least one member."""
        ids = [m for m in mix_ids if m]
        if not ids:
            return set()
        marks = ",".join("?" for _ in ids)
        try:
            return {r[0] for r in self._conn().execute(
                f"SELECT DISTINCT mix_id FROM mix_members WHERE mix_id IN ({marks})",
                tuple(ids))}
        except Exception:
            log.exception("could not read joint mixes")
            return set()

    def _covers(self, where: str, args: tuple) -> list[str]:
        try:
            return [r[0] for r in self._conn().execute(
                f"SELECT cover FROM mixes WHERE {where} AND cover != ''", args)]
        except Exception:
            log.exception("could not read covers")
            return []

    def _release_covers(self, covers) -> None:
        """Delete covers from the bucket that no mix names any more - a copy
        shares its original's (§330)."""
        for cover in set(c for c in covers if c):
            image_store.release(cover, lambda c=cover: self._conn().execute(
                "SELECT 1 FROM mixes WHERE cover = ? LIMIT 1", (c,)
            ).fetchone() is not None)

    def move_pictures_to_bucket(self, limit: int = 500) -> int:
        """Inline covers into the bucket (§330), compare-and-set. A copy and
        its original carry the same bytes, so they land on one object."""
        rows = self._conn().execute(
            "SELECT id, cover FROM mixes WHERE cover LIKE 'data:%' LIMIT ?",
            (int(limit),)).fetchall()
        moved = 0
        for mix_id, cover in rows:
            kept = image_store.keep("cover", cover)
            if kept != cover:
                cur = self._conn().execute(
                    "UPDATE mixes SET cover = ? WHERE id = ? AND cover = ?",
                    (kept, mix_id, cover))
                moved += cur.rowcount or 0
        return moved

    def forget(self, user_id: str) -> int:
        """Erase everything this store holds for one listener.

        Part of account deletion, which App Store guideline 5.1.1(v) requires
        of any app that creates accounts. Each store implements its own rather
        than a central deleter reaching into six databases by table name: that
        deleter silently stops covering the seventh, and the failure is
        invisible until somebody audits it.

        Returns rows removed, so the endpoint can report what it did rather
        than that it tried.
        """
        removed = 0
        covers = self._covers("user_id = ?", (user_id,))
        for table in ('mixes',):
            try:
                cur = self._conn().execute(
                    f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
                removed += cur.rowcount or 0
            except Exception:
                log.exception("could not erase %s for %r", table, user_id)
        # Joint mixes: the ones they owned take their members with them; the
        # ones they joined lose them, and keep what they added under nobody's
        # name rather than theirs.
        try:
            self._conn().execute(
                "DELETE FROM mix_members WHERE mix_id NOT IN (SELECT id FROM mixes)")
            removed += self._conn().execute(
                "DELETE FROM mix_members WHERE user_id = ?", (user_id,)).rowcount or 0
            removed += self._conn().execute(
                "DELETE FROM mix_plays WHERE user_id = ?", (user_id,)).rowcount or 0
            self._conn().execute(
                "DELETE FROM mix_plays WHERE mix_id NOT IN (SELECT id FROM mixes)")
            # Every mix their name is written into - including ones they
            # left before erasing - not only the ones they were still in.
            written = [r[0] for r in self._conn().execute(
                "SELECT id FROM mixes WHERE items LIKE ?",
                ('%"added_by": ' + json.dumps(user_id) + '%',))]
            for mix_id in written:
                mix = self._get_any(mix_id)
                if mix is None or not any(i.added_by == user_id for i in mix.items):
                    continue
                items = [replace(i, added_by=FORMER_MEMBER) if i.added_by == user_id else i
                         for i in mix.items]
                self._conn().execute(
                    "UPDATE mixes SET items = ? WHERE id = ?",
                    (json.dumps([i.stored_dict() for i in items]), mix_id))
        except Exception:
            log.exception("could not erase joint-mix membership for %r", user_id)
        # Other listeners' copies of this listener's public mixes are theirs
        # and stay - but not with this listener's id written into them.
        try:
            self._conn().execute(
                "UPDATE mixes SET source_user = '' WHERE source_user = ?", (user_id,))
        except Exception:
            log.exception("could not clear copies' owner for %r", user_id)
        self._release_covers(covers)
        return removed


#: Offered on an empty playFAM page. Starting from a named example is easier
#: than starting from a blank field, and these are only suggestions - the
#: listener names their own. Subjects to follow, like everything else a mix
#: is offered since §137: a starter made of bank episodes would be a mix of
#: one-off stories, which is the thing a daily mix stopped being.
STARTER_MIXES = (
    ("Morning", ("f:news", "f:stocks", "f:ai")),
    ("At the gym", ("f:nfl", "f:basketball", "f:health")),
    ("Wind down", ("f:music", "f:movies-tv", "f:space")),
)
