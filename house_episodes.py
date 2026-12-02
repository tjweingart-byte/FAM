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


#: "What Is FAM" (12.1.26 packet). About a minute and a half at the voice's
#: pace; every line from the Doctrine or the app as it is.
WHAT_IS_FAM = HouseEpisode(
    query="what is FAM",
    title="What Is FAM",
    summary="The app that turns what you care about into short audio stories, "
            "and why it exists.",
    category="social media apps",
    sentences=(
        "FAM is an app that turns the things you care about into short audio stories.",
        "You ask about anything - why the Fed held rates, what happened in last night's game, "
        "what a new drug actually does - and a voice tells you the story, in the minutes you have.",
        "Before a word of it is written, FAM searches the news, dates every source and weighs "
        "which ones to trust, so the story is about where things stand today.",
        "It exists because keeping up takes work.",
        "The information is all out there, but getting it means searching, reading articles, "
        "scrolling feeds, or sitting through an hour of podcast for the ten minutes you wanted.",
        "So people let whole subjects go, and the next morning they are on the outside of the conversation.",
        "Three things put them there.",
        "Your feed shows you what keeps you scrolling, not what you need to know.",
        "Almost everything worth knowing is written to be read, and there is never time to sit and read it.",
        "And what your friends are learning stays invisible to you.",
        "FAM answers each one.",
        "You choose the teams, companies and subjects you follow, and dailyFAM has stories about them ready every morning.",
        "searchFAM answers whatever you ask, out loud.",
        "And your friends' faces sit at the top of the page, so you can hear what they heard, "
        "send a story on, or go deeper on the part that caught you.",
        "Less time trying to keep up, and more time being part of the conversation: "
        "social information, not social media.",
    ),
)

#: Every house episode `ensure` keeps in the cache.
EPISODES = (WHAT_IS_FAM,)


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
