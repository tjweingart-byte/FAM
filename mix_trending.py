"""A playlist's "Trending in <subject>": the story picked for this listener (§913).

The owner's definition, 12.14.26: **"Trending" is popular, but still relevant
to ME.** Before this, "Trending Sports Story" was a typed topic, sent as
"Today's daily episode of ..." - episode intelligence read "a story" as a
kind of thing and wrote whichever sports story its search found first (a
World Cup slalom, the morning an Eagles listener wanted the Sunday night
comeback). Nothing in that path measured popularity, and nothing could know
the listener: a playlist's daily episode is shared by its words.

So the pick is a selection, made in two steps, in code, from what is held:

1. **Popular** - the candidates are the Trending edition's stories in the
   subject (`trending_bank`): chosen twice a day by how widely the press is
   running them, and already written ahead under the key a tap computes. A
   pick costs no model call and no episode.
2. **Relevant to me** - ranked on the topics the listener chose and nothing
   else (`topics.chosen_taste`, `rule:mfy-chosen-only`): a story that names
   something they follow first, then their taste for its tags, then how
   widely it runs. A story they have heard is never offered again as itself.

Nothing is written for one listener: the order is personal, the inventory is
shared (`rule:op-taste-scoring`, "personalise order, not inventory"). When
the edition holds nothing in the subject - or they have heard all of it -
the item plays its subject's top five (`mixes.daily_prompt`), the episode
every follower of the subject shares.

Pure: no I/O, no clock of its own. `app._mix_trending` hands it the
edition, the listener's interests and their history.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Iterable, Optional

#: Why a story was picked, as `out["trending_pick"]["why"]`.
WHY_FOLLOWED = "followed"
WHY_TASTE = "taste"
WHY_POPULAR = "popular"


@dataclass
class Pick:
    story: object
    why: str
    #: The chosen subject the story names, "" unless `why` is followed.
    named: str = ""


def _text(story) -> str:
    import signals

    return signals.story_text(story)


def in_subject(subject_id: str, story) -> bool:
    """Whether `story` belongs under the catalogue subject `subject_id`.

    A heading ("Sports", "Business") takes any story its vocabulary files
    there; a subject under one ("NFL") only a story about it, its teams
    included (`signals.specific_subject`, the matcher playlists already use).
    """
    import signals
    import topics

    entry = topics.CATALOGUE_BY_ID.get(subject_id)
    if entry is None:
        return False
    text = _text(story)
    if entry.tags and entry.tags[0] == entry.id:
        tags = set(getattr(story, "tags", ()) or ()) | set(topics.tags_for_text(text))
        return entry.id in tags
    return signals.specific_subject(text)[0] == entry.id


def candidates(subject_id: str, edition: Iterable) -> list:
    """The edition's stories in the subject, in the edition's order."""
    return [s for s in edition or () if in_subject(subject_id, s)]


def chosen_subjects(interests: Iterable[str], followed: Iterable = ()) -> set:
    """`{(catalogue id, focus)}` the listener chose: catalogue ids among
    their interests (focus ""), and the followed rows of the playlist this
    item sits in ("NFL · Eagles" is `("nfl", "eagles")`) - a row they put in
    their own playlist is as much a choice as a profile interest."""
    import topics

    out: set = set()
    for raw in interests or ():
        value = str(raw or "").strip().lower()
        if value in topics.CATALOGUE_BY_ID:
            out.add((value, ""))
    for item in followed or ():
        base = str(getattr(item, "base", "") or "")
        if not getattr(item, "follow", False) or not base.startswith("f:"):
            continue
        focus = tuple(f.lower() for f in getattr(item, "focus", ()) or ())
        for f in focus or ("",):
            out.add((base[2:], f))
    return out


#: How strongly a story is about something chosen: it names it, it is in a
#: chosen subject, or neither.
NAMES_CHOSEN = 2
IN_CHOSEN = 1


def _words(text: str) -> tuple:
    import topics

    return tuple(topics._WORD.findall(str(text or "").lower()))


def _contains(words: tuple, part: tuple) -> bool:
    n = len(part)
    return bool(n) and any(words[i:i + n] == part for i in range(len(words) - n + 1))


_TEAMS: dict = {}


def _team_of(name: str) -> tuple:
    """A chosen name as `(subject, team)`, remembered: "dallas cowboys" is
    `("nfl", "Cowboys")`, a name that is no team `("", "")`."""
    import signals

    if name not in _TEAMS:
        sub, focus = signals.specific_subject(name)
        _TEAMS[name] = (sub, focus) if focus else ("", "")
    return _TEAMS[name]


def _score(story, profile: dict, familiar, chosen: set) -> tuple:
    """`(tier, named, affinity)` for one story."""
    import signals
    import topics

    text = _text(story)
    named = topics.followed_name(
        SimpleNamespace(id=getattr(story, "id", "") or text,
                        title=getattr(story, "title", "") or "",
                        query=text), familiar) if familiar is not None else ""
    sub, focus = signals.specific_subject(text)
    focus_words = _words(focus)
    if not named and focus_words:
        # The story's team or company, as a chosen row or a chosen name says
        # it: "Eagles" is in "NFL · Eagles" and in "Philadelphia Eagles".
        if (sub, focus.lower()) in chosen:
            named = focus
        else:
            for name, words in getattr(familiar, "name_words", ()) or ():
                if _contains(words, focus_words):
                    named = name
                    break
    if not named and sub:
        # A game names two teams and `specific_subject` reads the first; a
        # chosen team said anywhere in it counts, in the same league only
        # (a shared nickname in another sport is another team, §895).
        said = _words(text)
        for name, _ in getattr(familiar, "name_words", ()) or ():
            team_sub, team = _team_of(name)
            if team_sub == sub and _contains(said, _words(team)):
                named = name
                break
    tier = (NAMES_CHOSEN if named
            else IN_CHOSEN if sub and any(s == sub and not f for s, f in chosen)
            else 0)
    tags = tuple(sorted(set(getattr(story, "tags", ()) or ())
                        | set(topics.tags_for_text(text))))
    # The best-liked thing it is about, not `mix_today.affinity`'s damped
    # mean: that mean ranks a story lower for every extra tag it carries,
    # so a game tagged "sports" and "sports-drama" lost to a race tagged
    # "sports" alone, for a listener who chose sports.
    affinity = max((profile.get(t, 0.0) * topics.tag_weight(t) for t in tags),
                   default=0.0)
    return tier, named, affinity


def pick(subject_id: str, edition: Iterable, interests: Iterable[str] = (),
         heard: Iterable[str] = (), now: Optional[float] = None,
         followed: Iterable = ()) -> Optional[Pick]:
    """The story this listener's "Trending in <subject>" plays, or None
    (the item then plays its subject's top five).

    `interests` is what they chose (`app._interests_for`), `followed` the
    items of the playlist this one sits in, `heard` the normalised queries
    of what they have played. Ranked: names something chosen, then in a
    chosen subject, then taste for its tags, then how widely it runs, then
    the edition's own order."""
    import topics
    from cache import normalize_query

    found = candidates(subject_id, edition)
    heard = set(heard or ())
    found = [s for s in found if normalize_query(getattr(s, "query", "") or "") not in heard]
    if not found:
        return None
    profile, familiar = topics.chosen_taste(tuple(interests or ()), now)
    chosen = chosen_subjects(interests, followed)
    scored = []
    for n, story in enumerate(found):
        tier, named, affinity = _score(story, profile, familiar, chosen)
        key = (tier, round(affinity, 6), int(getattr(story, "coverage", 0) or 0), -n)
        scored.append((key, story, named))
    best = max(scored, key=lambda row: row[0])
    (tier, affinity, _, _), story, named = best
    # The reason is whatever set it above the most popular story; a subject
    # every candidate shares ("sports" on every sports story) is no reason.
    lowest = min(row[0][:2] for row in scored)
    why = (WHY_FOLLOWED if tier > lowest[0]
           else WHY_TASTE if (tier, affinity) > lowest else WHY_POPULAR)
    return Pick(story, why, named if tier == NAMES_CHOSEN else "")


def plays(subject_id: str, edition: Iterable, query: str) -> bool:
    """Whether `query` is one of the stories this item could pick today
    (`app._mix_plays`, the free tier's "a mix's own episode is no search")."""
    from cache import normalize_query

    asked = normalize_query(query or "")
    return bool(asked) and any(
        normalize_query(getattr(s, "query", "") or "") == asked
        for s in candidates(subject_id, edition))
