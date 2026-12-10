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

Two more are the website's other samples (§766), hand-written at the
owner's direction though the web knows their subjects well: see the note
above them.

Edit the words here; the next boot puts the new ones (and their audio is
voiced again, because new words drop old audio - `cache.put`).
"""
from __future__ import annotations

import logging
import zlib
from dataclasses import dataclass, field
from pathlib import Path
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
    #: Its own picture, a file in `static/house/` (§771), or "" for the
    #: picture its category would wear like any other episode.
    picture: str = ""
    #: When it stops being true (§856), as a UTC timestamp; 0 never. Past it
    #: the episode is not put, and no question is pinned to it.
    until: float = 0.0
    #: The names a tap's question must hold for it to be this episode
    #: whatever its wording (§856): every group, by any one of its words.
    #: Empty: only its own question finds it, as before.
    pins: tuple = ()


#: "What Is FAM" (12.1.26 packet; rewritten 12.4, §765, for the homepage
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
        # "out loud" was added in §775 so these are new words: the audio kept
        # for the old ones spelled FAM as three letters, and only new words
        # drop kept audio (`cache.put`).
        "You type a question, or just say it out loud, and a voice tells you the answer "
        "in the minutes you have.",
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
    # The owner's pick of five drawn options (12.4, §771): headlines funnel
    # through the chevron and come out as one voice. Source:
    # `tools/house/what-is-fam.svg`. A painted newsstand scene replaced it
    # for a few minutes and he put this back (§772): this *is* the picture.
    picture="what-is-fam.jpg",
)

#: The website's other two (the owner, 12.4, §766: "Hand write them both"),
#: chosen with Ian for the two listeners the page is for. Unlike "What Is
#: FAM" these are about the world, so they are the one place a question is
#: answered without research (`rule:always-researched`), at the owner's
#: direction and for these two questions only: the homepage's samples have
#: to be the same words every day. Every figure was checked against its
#: source when written (§766 lists them); change a number only with its
#: source in hand. Asked at 1.5 minutes each plays these words; any other
#: length is researched as usual.
TIME_MOVES_FASTER = HouseEpisode(
    query="why does it feel like time moves faster as you get older",
    title="Why It Feels Like Time Moves Faster as You Get Older",
    summary="Your brain keeps new experiences and drops routine ones.",
    category="psychology",
    sentences=(
        "Summers lasted forever when you were ten, and now a whole year is gone "
        "before you have taken the decorations down.",
        "The clock has not changed; what changed is how your brain keeps the record.",
        "The oldest explanation is simple arithmetic.",
        "In 1877 a French philosopher pointed out that a year is a tenth of a ten-year-old's life "
        "but only a fiftieth of a fifty-year-old's, so each one feels smaller against everything that came before.",
        "But the feeling comes mostly from memory.",
        "Your brain stores new experiences in detail and barely records familiar ones.",
        "Childhood is almost all firsts, so it leaves a thick record, and looking back, "
        "a thick record feels like a long time.",
        "Adult life runs on routine: the same commute, the same desk, the same week, "
        "and those days collapse into one memory.",
        "The psychologist Claudia Hammond calls the proof of this the holiday paradox.",
        "A week somewhere new flies by while you are in it, yet afterwards it feels longer than "
        "a month at home, because it is packed with things you had never seen.",
        "A survey of 499 people aged 14 to 94 found the same pattern: nobody felt a week or a month "
        "pass differently, but the older people said the last ten years had gone faster.",
        "So the speed is not in the years, it is in how little of them you kept.",
        "New places, new skills and new people give a year more to remember, "
        "and a year with more in it feels longer.",
    ),
    # §772, the owner's pick of five scenes: a father and son fishing off
    # a dock on a long summer evening, painted in the app's style.
    picture="time-moves-faster.jpg",
)

WALKING_UNDERRATED = HouseEpisode(
    query="why is walking the most underrated exercise",
    title="Why Walking Might Be the Most Underrated Exercise",
    summary="The biggest gain comes from the first few thousand steps.",
    category="exercise science",
    sentences=(
        "The ten-thousand-steps goal did not come from a doctor; it most likely came from a Japanese "
        "pedometer sold in 1965, whose name translates roughly as ten-thousand-steps meter.",
        "Nobody tested the number first, and when researchers finally did, walking turned out "
        "to do more, and to ask for less, than the slogan suggests.",
        "In 2019 a Harvard study followed nearly 17,000 older women who wore step counters.",
        "Those who averaged about 4,400 steps a day died at a significantly lower rate over the next "
        "four years than those who took about 2,700, and the benefit levelled off at around 7,500.",
        "How fast they walked made no clear difference once the steps were counted.",
        "In 2023 a pooled analysis of 17 studies and about 227,000 people found the benefit starts at "
        "just under 4,000 steps a day, and every extra thousand was linked to a 15 percent lower risk "
        "of dying from any cause.",
        "Timing helps as well: a few minutes of light walking after a meal blunts the rise "
        "in blood sugar better than sitting or standing does.",
        "It is underrated because it does not feel like exercise.",
        "There is no gym, no equipment and no recovery, and almost anyone can do it every day "
        "for the rest of their life, which is the one thing most workout plans fail at.",
        "These studies show a link, not proof of cause, and healthier people may simply walk more.",
        "But the pattern is the same in every one of them: the biggest gain comes from "
        "the first few thousand steps, going from almost none to some.",
    ),
    # §772, the owner's pick of five scenes: a woman walking a dog over a
    # hill above a town, painted in the app's style.
    picture="walking.jpg",
)

#: Tonight's Warriors-Nuggets preview (§856). The owner, 12.10: "Write a
#: script for the warriors nuggets preview tonight in here, and have it ...
#: be generated in the app when someone clicks on it. This is a one time
#: thing but should be used for this game" - after Brady heard the written
#: one and called it surface level (§855). Every fact was checked on
#: 12.10 against dated reports (§856 lists them); nothing is a prediction.
#: Pinned: any plain question naming both teams (and no result, old game,
#: career or trade - `NOT_PINNED`) finds these words until
#: tip-off, 03:00 UTC on 11 December, and then nothing does - a game under
#: way is the scoreboard's.
WARRIORS_NUGGETS_1210 = HouseEpisode(
    query="Warriors and Nuggets preview tonight",
    title="Curry's Home Return Meets Jokic and the Nuggets",
    summary="Curry plays at home for the first time since his injury, and "
            "Golden State's small lineup has to stop Jokic.",
    category="nba",
    minutes=3.0,
    until=1796958000.0,  # 2026-12-11 03:00 UTC, tip-off
    pins=(("warriors",), ("nuggets",)),
    sentences=(
        "Stephen Curry plays at home tonight for the first time since he tore his right oblique, "
        "when the Golden State Warriors host the Denver Nuggets at Chase Center at ten o'clock Eastern, "
        "seven Pacific.",
        "Denver comes in at 12 and 9, Golden State at 12 and 10, so they meet half a game apart in "
        "the Western Conference.",
        "Curry missed nine games, and on Monday in New Orleans he came back with 47 points.",
        "He made 14 of his 21 shots, nine of them threes, and the Warriors won by a point, "
        "ending a six-game losing streak on the road.",
        "Around him, Golden State is short: Jimmy Butler is out after surgery on his right ACL, Moses Moody is out after surgery on his "
        "left knee, Kristaps Porzingis is not with the team, and Gary Payton the Second is "
        "listed as questionable with a knee injury.",
        "So Steve Kerr is starting small: Curry, Brandin Podziemski, Gui Santos, the rookie Yaxel "
        "Lendeborg and Draymond Green.",
        "Lendeborg is averaging about 19 points as a rookie; he scored a career-high 37 on November 1st, "
        "and the last time these teams met he had 31 points and 12 rebounds.",
        "That was October 26th in Denver, and the Warriors won by 20, 134 to 114, for their first win "
        "of the season.",
        "Jokic had 19 points and 11 assists that night, and DeMar DeRozan scored 21 off Denver's bench.",
        "Jokic is averaging 24.3 points, 11.2 rebounds and 9 assists while playing a career-high 37 minutes "
        "a night, and he has back-to-back triple-doubles, the latest 30 points, 13 rebounds and 10 "
        "assists in a win over Sacramento on Sunday.",
        "In that game Jamal Murray stepped on Domantas Sabonis's foot, turned his ankle and did not come back, then "
        "missed Tuesday's practice; he is not on Thursday's injury report.",
        "Spencer Jones is out for Denver with a sprained left thumb.",
        "The Nuggets have lost their last three away games and are 6 and 5 away from home, while the "
        "Warriors are 9 and 2 at Chase Center.",
        "The sportsbooks still make Denver a point-and-a-half favorite, which is close to calling it even.",
        "Denver ranks second in the league in shooting percentage from the field, with its offense run "
        "through Jokic, and the previews expect it to go to him in the post early, against Green.",
        "If Golden State sends a second defender, a lineup that small leaves a shooter or a cutter open, "
        "and finding that player is how Jokic gets nine assists a game.",
        "If it does not, Draymond Green, at six foot six, guards a center five inches taller who is "
        "averaging 24, 11 and 9.",
    ),
)

#: Every house episode `ensure` keeps in the cache - the website's three
#: (§766). The pinned ones are put beside them (`PINNED`).
EPISODES = (WHAT_IS_FAM, TIME_MOVES_FASTER, WALKING_UNDERRATED)

#: Episodes found by the names a question holds, until they stop being
#: true (§856). Put by `ensure` with the rest; never on the website.
PINNED = (WARRIORS_NUGGETS_1210,)


#: Words that make a question about something other than the game to come:
#: a result, an old game, a career, a trade. Such a question is researched
#: as usual, never handed the preview.
NOT_PINNED = ("won", "result", "results", "recap", "highlights", "history",
              "historical", "career", "careers", "trade", "trades", "rumors",
              "rumours", "draft", "october", "november", "last", "season",
              "seasons", "ago", "all", "ever", "chicken", "recipe")


def _words(text: str) -> str:
    import re

    return " " + " ".join(re.findall(r"[a-z0-9]+", (text or "").casefold())) + " "


def pinned(query: str, context: str = "",
           now: Optional[float] = None) -> Optional[HouseEpisode]:
    """The house episode a tap's question is pinned to, or None (§856).

    A game card's question is the story composer's, worded anew each
    refresh, so a script kept under one wording is missed by the next. A
    pinned episode is found by the names in the question instead - every
    group of `pins`, by any one of its words - while it is still true
    (`until`). A follow-up (`context`) is its own episode, never pinned."""
    import time

    if context:
        return None
    now = time.time() if now is None else now
    words = _words(query)
    if any(f" {w} " in words for w in NOT_PINNED):
        return None
    for ep in PINNED:
        if not ep.pins or not ep.until or now >= ep.until:
            continue
        if all(any(f" {w} " in words for w in group) for group in ep.pins):
            return ep
    return None

#: Where `ensure` last put each one, by its question: the key the website
#: reads to play *these* words and nobody else's episode of the same name
#: (§765). Empty until the boot's `ensure` has run - and in production it
#: never runs in the process that serves the website (§795 moved it to the
#: worker), so read a key with `key_of`, never from here (§843).
KEYS: dict = {}


def key_of(ep: HouseEpisode) -> str:
    """The key `ensure` puts `ep` under, in any process (§843): the one it
    recorded here, else the same key computed without a model
    (`pipeline.plain_key_for`). "" only where the key is a model's naming
    (`CACHE_SEMANTIC_KEY=1`) and this process has not run `ensure`. Never
    raises."""
    key = KEYS.get(ep.query, "")
    if key:
        return key
    try:
        from pipeline import plain_key_for
        from script_generator import plan_episode

        return plain_key_for(plan_episode(ep.query, ep.minutes)) or ""
    except Exception:  # noqa: BLE001 - the website falls back to the title
        log.exception("could not compute the key of the house episode %r", ep.title)
        return ""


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


# ------------------------------------------------------------------ pictures
#
# A house episode may carry its own picture (§771). It is served through
# `/api/thumb/` under a row name no category can have, so every place that
# already accepts an episode's picture - the player, a vibe, a feedback
# report, a shared page, the iPhone - accepts this one unchanged.

#: What a house picture's row starts with; a category node never does.
PICTURE_PREFIX = "house."
PICTURE_DIR = Path(__file__).resolve().parent / "static" / "house"
_PICTURES: dict = {}


def picture_row(ep: HouseEpisode) -> str:
    """The `/api/thumb/` row of an episode's own picture, or ""."""
    return PICTURE_PREFIX + ep.picture.rsplit(".", 1)[0] if ep.picture else ""


def picture_bytes(row: str) -> Optional[tuple]:
    """`(bytes, mime)` for a house picture's row, else None. Only a file an
    episode here names is ever read. Never raises."""
    if not (row or "").startswith(PICTURE_PREFIX):
        return None
    if row not in _PICTURES:
        ep = next((e for e in EPISODES if picture_row(e) == row), None)
        if ep is None:
            # Not remembered: the route is public, and a made-up name must
            # not grow this for as long as the process lives.
            return None
        found = None
        try:
            found = ((PICTURE_DIR / ep.picture).read_bytes(), "image/jpeg")
        except OSError:
            log.exception("house picture %r could not be read", ep.picture)
        _PICTURES[row] = found
    return _PICTURES[row]


def picture_for(query: str, minutes=0) -> Optional[dict]:
    """The picture of the house episode `query` names, shaped as
    `thumbnails.pick_for_player` answers, else None.

    Only at the length the house words are kept at, or with no length given
    (a list row asked by its question alone): the same question at another
    length is a researched episode of its own (§766) and wears its
    category's picture. None, too, when the file is missing, so the episode
    falls back to that picture rather than a broken one."""
    from config import as_minutes

    ep = named(query)
    if ep is None or not ep.picture:
        return None
    if minutes and as_minutes(minutes) != as_minutes(ep.minutes):
        return None
    row = picture_row(ep)
    got = picture_bytes(row)
    if not got:
        return None
    version = zlib.crc32(got[0])
    return {"url": f"/api/thumb/{row}?v={version}", "picture": row, "node": "",
            "facet": "", "fallback": False, "house": True}


async def ensure_pinned(cache, client=None, now: Optional[float] = None) -> dict:
    """`ensure` for the pinned episodes (§856): each put until it stops
    being true, and not at all after."""
    return await ensure(cache, client, now, episodes=PINNED)


async def ensure(cache, client=None, now: Optional[float] = None,
                 episodes: Optional[tuple] = None) -> dict:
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
    for ep in EPISODES if episodes is None else episodes:
        if ep.until and now >= ep.until:
            continue  # no longer true: not put again (§856)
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
            if ep.until:
                # Current until it stops being true (§856): a preview is
                # not current once the game starts.
                ttl = max(60, min(ttl, int(ep.until - now)))
            cache.put(key, list(ep.sentences), ttl, ep.query, "", ep.minutes,
                      bucket_for(plan), "", "", ep.title, summary=ep.summary,
                      sourced_at=now, origin="startup",
                      voice=voice_bank.random_slug(), category=ep.category)
            # No writer wrote it, so no way down: filled in as any stored
            # script without one is (§807).
            import go_deeper

            go_deeper.fill_after_store(cache, key, list(ep.sentences), "",
                                       ep.query, "", ep.title)
            out[ep.query] = "written"
            log.info("house episode %r put under %s", ep.title, key)
        except Exception:  # noqa: BLE001 - a boot is never stopped for this
            log.exception("could not put the house episode %r", ep.title)
            out[ep.query] = "failed"
    return out
