"""FAM's own episodes: scripts written by the people who make FAM, not by
the writer (12.1.26 packet).

The owner, over the website's playable episode: "I want the one episode
displayed to be 'What is FAM'. That FAM episode will explain what FAM is...
it's meta but it works" - "replace the thanksgiving one".

An episode about FAM cannot come from the usual path: the question is
researched before anything is written (`rule:always-researched`), and the
web knows next to nothing about FAM - a researched "what is FAM" would be
about something else, or thin. So this one is written here, from the FAM
Doctrine (`docs/doctrine/`, `rule:social-information`), and put into the
script cache under the key a tap on its question finds (`pipeline.key_for`),
exactly as the "Start here" write-ahead puts its episodes there. From then
on it is an ordinary kept episode: voiced by the idle worker
(`voice_ahead`, origin `startup`) or by the first tap, shared, played by
id. The words are never a model's; the only call is the key's, and only
where `CACHE_SEMANTIC_KEY=1` (off by default) asks a small model to name
every key - the same call a tap on the question makes. `ensure` only puts
what is not already there in these exact words, so the audio already kept
is kept.

Edit the words here; the next boot puts the new ones (and their audio is
voiced again, because new words drop old audio - `cache.put`).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

log = logging.getLogger("fam.house")


@dataclass(frozen=True)
class HouseEpisode:
    query: str
    title: str
    summary: str
    category: str
    sentences: tuple = field(default_factory=tuple)
    minutes: float = 1.5


#: "What Is FAM" (12.1.26 packet; rewritten 12.4, §761, for the homepage
#: whose headline is its third line). About a minute and a half at the
#: voice's pace; every line from the Doctrine or the app as it is. It is the
#: writer's own rules applied by hand: what it is in the first two lines,
#: because / so / but for a spine, no question, no tease, and the last line
#: the plainest.
WHAT_IS_FAM = HouseEpisode(
    query="what is FAM",
    title="What Is FAM",
    summary="The app that turns what you want to know about into short audio "
            "stories, and why it exists.",
    category="social media apps",
    sentences=(
        "FAM is an app that turns whatever you want to know about into a short audio story.",
        "You type a question, or just say it, and a voice tells you the answer in the minutes you have.",
        "It exists because there is too much information and not enough time.",
        "Everything worth knowing is out there, but getting to it means searching, reading articles, "
        "scrolling a feed, or sitting through an hour of podcast for the ten minutes you wanted.",
        "So people let whole subjects go, and the next day, at work or in the group chat, "
        "they are outside the conversation.",
        "FAM does the keeping up for you.",
        "Before a word is written, it searches the news, dates every source and weighs "
        "which ones to trust, so what you hear is where things stand today.",
        "Then it tells it the way a friend who followed the whole thing would: "
        "what happened, why, and what it changes.",
        "You can follow the teams, companies and subjects you care about, "
        "and every morning new stories about them are waiting.",
        "If one part catches you, Go Deeper takes you further into it.",
        "And because it is audio, it fits where reading never did: the walk, the drive, the dishes.",
        "Your friends are in it too, so you can hear what they heard and send a story on.",
        "That is social information, not social media: less time trying to keep up, "
        "and more time being part of the conversation.",
    ),
)

#: Every house episode `ensure` keeps in the cache.
EPISODES = (WHAT_IS_FAM,)

#: Where `ensure` last put each one, by its question: the key the website
#: reads to play *these* words and nobody else's episode of the same name
#: (§761). Empty until the boot's `ensure` has run.
KEYS: dict = {}


def named(entry: str) -> Optional[HouseEpisode]:
    """The house episode an entry names, by its title or its question,
    case and punctuation aside; else None."""
    import re

    def plain(text: str) -> str:
        return " ".join(re.sub(r"[^\w ]+", " ", (text or "").casefold()).split())

    want = plain(entry)
    for ep in EPISODES:
        if want and want in (plain(ep.title), plain(ep.query)):
            return ep
    return None


async def ensure(cache, client=None, now: Optional[float] = None) -> dict:
    """Put each house episode into `cache` under the key its question's tap
    finds, unless it is already there, current, in these words. `{query:
    "kept" | "written" | "failed"}`. Never raises."""
    import time

    import voice_bank
    from config import settings
    from pipeline import bucket_for, key_for
    from script_generator import plan_episode

    out: dict = {}
    if cache is None:
        return out
    now = time.time() if now is None else now
    for ep in EPISODES:
        try:
            plan = plan_episode(ep.query, ep.minutes)
            key = await key_for(plan, client)
            if not key:
                out[ep.query] = "failed"
                continue
            KEYS[ep.query] = key
            held = cache.get(key)
            if held and list(held) == list(ep.sentences):
                out[ep.query] = "kept"
                continue
            # Evergreen: what FAM is does not move with the news, so it is
            # kept as long as the cache keeps anything (`cache-week`), and
            # put again at every boot after that.
            ttl = int(getattr(settings, "cache_life_seconds", 7 * 86400) or 7 * 86400)
            cache.put(key, list(ep.sentences), ttl, ep.query, "", ep.minutes,
                      bucket_for(plan), "", "", ep.title, summary=ep.summary,
                      sourced_at=now, origin="startup",
                      voice=voice_bank.random_slug(), category=ep.category)
            out[ep.query] = "written"
            log.info("house episode %r put under %s", ep.title, key)
        except Exception:  # noqa: BLE001 - a boot is never stopped for this
            log.exception("could not put the house episode %r", ep.title)
            out[ep.query] = "failed"
    return out
