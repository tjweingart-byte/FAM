"""Echoes, and the little identity a listener needs to make one.

An **echo** is a deliberate act: someone finishes an episode and pushes it to
the people who follow them. The episode may well have reached those people
anyway - scripts are shared, so a popular question is already sitting in the
cache Explore reads from - but an echo changes what the card *says*. It stops
being "someone asked this" and becomes "Rachel sent you this", which is a
different reason to press play.

That is the whole design: an echo costs no generation at all. It is a row
pointing at a query that already exists, so the social layer is free in exactly
the way the browse surfaces are.

Identity is the minimum an echo needs to make sense: a name to put on it and a
handle to find it by. There are still no accounts - this is keyed on the same
anonymous per-device id as everything else, and is documented as such on the
profile page rather than dressed up as a login.

`people` is nonetheless the app's **listener table**, and `seen()` is what makes
it one. Until it existed a row appeared only when someone chose a name, so the
app could not answer "who is out there" or "when were they last here" for the
overwhelming majority of its listeners - they had a taste profile and no
record. Two things need that record. Recency: a daily feed has to know a
listener is still listening, and a decayed event log tells you what they liked,
not whether they came back. And identity itself: when accounts arrive, the work
is attaching credentials to rows that already exist, rather than inventing a
user table underneath live data.

What it deliberately does not store is anything nobody has supplied - no email,
no device fingerprint, no invented counters. `first_seen` and `last_seen` are
facts the server observed; `name` and `handle` are facts the listener typed.
"""
from __future__ import annotations

import logging
import re
import sqlite3

import db as store_db
import image_store
import threading
import time
from dataclasses import dataclass
from typing import Optional

from paths import data_path
from config import as_minutes

log = logging.getLogger(__name__)

MAX_NAME = 40
MAX_HANDLE = 24
#: How big a profile picture may be, as a `data:` URL.
#:
#: Arrives inline; kept in the bucket when there is one (`image_store`, §330),
#: which is the media store, URL, cache header and deletion path this once
#: avoided by keeping it in the row. At 256x256 JPEG a picture is
#: comfortably under this; a client that sends the original off a phone camera
#: is refused with a sentence telling it to downscale, rather than quietly
#: filling the database.
MAX_AVATAR = 96_000
_AVATAR_PREFIX = ("data:image/jpeg;base64,", "data:image/png;base64,",
                  "data:image/webp;base64,")
_HANDLE_OK = re.compile(r"^[a-z0-9_.]{2,24}$")


class SocialError(ValueError):
    """Something the listener did wrong, phrased so it can be shown to them."""


@dataclass
class Echo:
    id: int
    user_id: str
    query: str
    title: str
    minutes: int
    thread: str
    at: float
    #: Which episode was vibed (`cache.episode_id`, §612), or "".
    episode: str = ""

    def as_dict(self, name: str = "", handle: str = "") -> dict:
        return {
            "id": self.id, "query": self.query, "title": self.title,
            "minutes": self.minutes, "thread": self.thread, "at": self.at,
            "by": name, "handle": handle, "episode": self.episode or "",
        }


#: How many "Suggested for you" cards one answer carries (§665): a row
#: that scrolls sideways, Instagram's, never a directory.
SUGGESTION_LIMIT = 12

#: How long "X just joined FAM" waits to be seen (§669), and how new an
#: account must be for its contacts check to raise one.
JOINED_NOTICE_LIFE = 14 * 86400
JOINED_NOTICE_NEW = 7 * 86400
#: The most "just joined" notices one newcomer raises (§674).
JOINED_NOTICE_MAX = 50

# Where a Follow can be tapped (§669). A follow made on sign-up's Find your
# friends step carries "signup_" before the place on that step, so the step
# can be counted whole and by its parts. Anything else is stored as "".
FOLLOW_VIA = frozenset({
    "contacts", "contacts_all", "suggested", "after_follow", "search",
    "profile", "their_friends", "friends_page", "listened", "group", "profile_link",
    "joined", "friends_rail", "request",
    # An invite's two follows (`app._invite_after_signup`), which already
    # sent "invite" and were stored as "" until the phase 0 audit (12.16).
    "invite",
})


def follow_via(via: str) -> str:
    """The closed name of where a follow came from, or "" for unknown."""
    via = (via or "").strip().lower()
    base = via[len("signup_"):] if via.startswith("signup_") else via
    return via if base in FOLLOW_VIA else ""


def suggestion_reason(mutuals: int, follows_you: bool) -> str:
    """The one line under a suggested face (§665), worded for its number:
    "Follows you", "1 mutual", "4 mutuals", else "Suggested for you"."""
    if follows_you:
        return "Follows you"
    if mutuals > 0:
        return f"{mutuals} mutual" + ("" if mutuals == 1 else "s")
    return "Suggested for you"


def explicit_name(name, handle) -> bool:
    """Whether a name or handle swears, so the interface draws the E beside
    it the way it does beside an episode (§224, at the owner's direction:
    marked, not refused - slurs are the only words taken out, `slurs-only`)."""
    try:
        import content_filter
        return content_filter.is_explicit([str(name or ""), str(handle or "")])
    except Exception:  # noqa: BLE001 - a mark is never worth a failed page
        return False


def clean_avatar(avatar: str) -> str:
    """The picture as it will be stored, or "" for none.

    Only a base64 `data:` URL of an image type every browser and iOS can
    decode. A remote URL is refused on purpose: a profile picture fetched from
    somewhere else is a request every viewer's device makes to a third party,
    which is a tracking pixel wearing a face.
    """
    avatar = str(avatar or "").strip()
    if not avatar:
        return ""
    # A picture already in the bucket (§330) is our own address, not a
    # remote URL; `_check_photo` still refuses one that is not this row's.
    if image_store.is_url(avatar):
        return avatar
    if not avatar.startswith(_AVATAR_PREFIX):
        raise SocialError("A profile picture has to be an image from your device.")
    if len(avatar) > MAX_AVATAR:
        raise SocialError("That picture is too big — try a smaller one.")
    return avatar


def clean_handle(handle: str) -> str:
    handle = str(handle).strip().lstrip("@").lower()[:MAX_HANDLE]
    if not _HANDLE_OK.match(handle):
        raise SocialError("A handle is 2-24 letters, numbers, dots or underscores.")
    # A handle cannot be scrubbed - "a slur" is not a handle - so one with a
    # slur in it is refused (§224). Dots and underscores separate words.
    import content_filter
    if content_filter.slurs_in(handle):
        raise SocialError("That handle isn't allowed. Try another.")
    return handle


#: How long a vibe's caption may be (10.5 packet #9): a line over a story,
#: not a post.
MAX_CAPTION = 150
#: How long a comment may be (10.5 packet #8).
MAX_COMMENT = 500


def _clean_words(text: str, limit: int) -> str:
    """Whitespace folded, cut to `limit`, and slurs removed the way an
    episode's are (`content_filter.scrub`, §171): swearing stays."""
    import content_filter
    return content_filter.clean_line(text, limit)


def clean_caption(caption: str) -> str:
    return _clean_words(caption, MAX_CAPTION)


#: How long a vibe's line may be (§547): one sentence of the episode, picked
#: from its captions when it is vibed. A long sentence is cut, never refused.
MAX_LINE = 300
#: The latest a line may start, in seconds: past the longest episode (ten
#: minutes) with room to spare, so a wrong clock is clamped, not stored.
MAX_LINE_AT = 15 * 60


def clean_line(line) -> str:
    """The sentence a vibe carries (§547): words as the episode spoke them,
    folded and cut like a caption, slurs out as everywhere (`slurs-only`)."""
    return _clean_words(str(line or ""), MAX_LINE)


def clean_line_at(at) -> float:
    """Where the line starts, in seconds - clamped to the episode's range,
    -1 for "no time" (a line without one plays from the start)."""
    try:
        at = float(at)
    except (TypeError, ValueError):
        return -1.0
    if at != at or at < 0:  # NaN or negative
        return -1.0
    return round(min(at, float(MAX_LINE_AT)), 2)


# --- a vibe composed like a story (10.6 packet #2) --------------------------
#
# The vibe sheet became a story editor: the episode's picture, framed and
# pinched to size, a caption in a chosen face and size, stickers, and people
# tagged with @. All of it is *where things go* - a small JSON layout beside
# the row, never an image: the viewer draws the story from it, so a story
# costs a few hundred bytes and its words stay words. Every field is clamped
# here, because a layout is drawn on other people's screens.

#: The caption's typefaces. The three FAM loads (`typefaces`) and two the
#: phone already has, so a choice costs no font link.
STORY_FONTS = ("classic", "strong", "type", "serif", "script")
STORY_FRAMES = ("card", "round", "circle", "full")
#: The stickers on offer. A fixed set rather than any text: a sticker is
#: drawn big on somebody else's screen, and free text there is a caption.
STORY_STICKERS = (
    "\U0001F525", "\U0001F92F", "\U0001F602", "\U0001F64C", "\U0001F440",
    "\U0001F4AF", "\u2764\uFE0F", "\U0001F3A7", "\U0001F9E0", "\U0001F44F",
    "\U0001F62E", "\u2728", "\U0001F3C6", "\U0001F4C8", "\U0001F30D", "\U0001F914",
    "MUST LISTEN", "HOT TAKE", "TIL", "SO GOOD", "NEW", "LISTEN TO THIS",
)
MAX_STICKERS = 12
MAX_TAGS = 10
#: Who a vibe is for: "" everybody who follows, "close" the poster's close
#: friends only.
AUDIENCES = ("", "close")


def _num(value, lo: float, hi: float, default: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if v != v:  # NaN
        return default
    return round(max(lo, min(hi, v)), 4)


#: What `thumbnails.url_for` makes: a node's picture and its version.
_THUMB_PATH = re.compile(r"^/api/thumb/[A-Za-z0-9_.%~-]+(\?v=\d+)?$")


def clean_thumb(url: str) -> str:
    """The episode's picture, as a path on this server or "".

    Never a remote address, for the reason a profile picture is never one:
    every viewer's phone would fetch it from somebody else.
    """
    url = str(url or "").strip()[:300]
    # Only a picture route, never any other path: every viewer's browser
    # requests this with their own cookies, so `/api/audio?...` here would
    # spend their quota on whatever the poster chose.
    return url if _THUMB_PATH.match(url) else ""


def clean_style(style) -> dict:
    """A story's layout, every field clamped; {} for none."""
    if not isinstance(style, dict) or not style:
        return {}
    out: dict = {
        "font": style.get("font") if style.get("font") in STORY_FONTS else "classic",
        "size": int(_num(style.get("size"), 14, 48, 24)),
        "cx": _num(style.get("cx"), 0.05, 0.95, 0.5),
        "cy": _num(style.get("cy"), 0.05, 0.95, 0.78),
        "frame": style.get("frame") if style.get("frame") in STORY_FRAMES else "card",
        "zoom": _num(style.get("zoom"), 0.4, 2.5, 1.0),
        "tx": _num(style.get("tx"), -0.5, 0.5, 0.0),
        "ty": _num(style.get("ty"), -0.5, 0.5, 0.0),
        "thumb": clean_thumb(style.get("thumb")),
    }
    stickers = []
    raw = style.get("stickers") or []
    for item in (raw if isinstance(raw, list) else [])[:MAX_STICKERS * 4]:
        if len(stickers) >= MAX_STICKERS:
            break
        if not isinstance(item, dict) or item.get("k") not in STORY_STICKERS:
            continue
        stickers.append({"k": item["k"],
                         "x": _num(item.get("x"), 0, 1, 0.5),
                         "y": _num(item.get("y"), 0, 1, 0.5),
                         "s": _num(item.get("s"), 0.4, 3, 1),
                         "r": _num(item.get("r"), -180, 180, 0)})
    out["stickers"] = stickers
    return out


# --- a story with no episode (the Birthday packet, §297) --------------------
#
# The (+) on your own face makes a story that is only you: a background, your
# words, stickers. It is not a vibe - a vibe points at an episode, and every
# reader of `echoes` (counts, Explore's labels, the audio sweep, folders)
# means an episode by it - so it is its own row in `notes`, read beside the
# vibes only where stories are read. Up for the same 24 hours as a vibe.

#: What a note may say: longer than a caption, since the words are the story.
MAX_NOTE = 280
#: The backgrounds on offer, by name. A fixed set, like the stickers: the
#: viewer maps each name to its colours, so a story never carries a colour
#: somebody else's screen has to trust.
NOTE_BACKGROUNDS = ("ink", "copper", "sunset", "ocean", "forest", "berry",
                    "dusk", "cream", "night", "candy")


def clean_note(text: str) -> str:
    return _clean_words(text, MAX_NOTE)


def clean_note_style(style) -> dict:
    """A note's layout: its background and the text's face, size and place,
    and stickers - every field clamped, as a vibe's layout is."""
    style = style if isinstance(style, dict) else {}
    out = clean_style({**style, "frame": "card", "thumb": ""} if style else
                      {"font": "strong"})
    for key in ("frame", "zoom", "tx", "ty", "thumb"):
        out.pop(key, None)
    out["bg"] = style.get("bg") if style.get("bg") in NOTE_BACKGROUNDS else NOTE_BACKGROUNDS[0]
    if "cy" not in style:
        out["cy"] = 0.5
    return out


def clean_tags(tags) -> list[dict]:
    """[{user_id, x, y}] - who is tagged and where the tag sits.

    Ids here are the server's own: the endpoint resolves each handle the
    listener typed to somebody in their graph before this sees it.
    """
    out, seen = [], set()
    for item in (tags or [])[:MAX_TAGS]:
        uid = str((item or {}).get("user_id") or "")
        if not uid or uid in seen:
            continue
        seen.add(uid)
        out.append({"user_id": uid, "x": _num(item.get("x"), 0, 1, 0.5),
                    "y": _num(item.get("y"), 0, 1, 0.3)})
    return out


def like_literal(text: str) -> str:
    """`text` as a literal inside a LIKE pattern written with ESCAPE '!'."""
    return str(text).replace("!", "!!").replace("%", "!%").replace("_", "!_")


#: `SocialStore.seen` writes `last_seen` at most this often per listener.
SEEN_EVERY_SECONDS = 60.0
_SEEN_AT: dict = {}
_SEEN_LOCK = threading.Lock()


class SocialStore:
    def __init__(self, path: str | None = None) -> None:
        self.path = data_path("SOCIAL_DB", "social.db", path)
        self._local = threading.local()
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS people (
                       user_id TEXT PRIMARY KEY,
                       name    TEXT NOT NULL DEFAULT '',
                       handle  TEXT NOT NULL DEFAULT '',
                       joined  REAL NOT NULL
                   )"""
            )
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS people_handle"
                         " ON people(handle) WHERE handle != ''")
            # Added after the table shipped. `joined` already records the
            # first sighting, so it doubles as first_seen and is not renamed:
            # a rename would mean rewriting every reader for no new fact.
            try:
                conn.execute("ALTER TABLE people ADD COLUMN"
                             " last_seen REAL NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass  # already there
            conn.execute("CREATE INDEX IF NOT EXISTS people_last_seen"
                         " ON people(last_seen)")
            # The profile picture, added after the table shipped, for the same
            # reason as `last_seen`: widened rather than recreated, because a
            # rebuild would drop the follow graph to gain one column.
            try:
                conn.execute("ALTER TABLE people ADD COLUMN"
                             " avatar TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                pass  # already there
            # When this listener last looked at who follows them. A new
            # follower is one whose `follows.at` is later than this, which
            # makes "how many are new" a query over data that already existed
            # rather than a second table with its own read state to get wrong.
            #
            # Nought means never looked, so every follower a listener already
            # has reads as new the first time they open the tab after this
            # ships. That is the right direction: the alternative is defaulting
            # to *now* and silently swallowing followers they were never told
            # about.
            try:
                conn.execute("ALTER TABLE people ADD COLUMN"
                             " followers_seen REAL NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass  # already there
            conn.execute(
                """CREATE TABLE IF NOT EXISTS echoes (
                       id      INTEGER PRIMARY KEY AUTOINCREMENT,
                       user_id TEXT NOT NULL,
                       query   TEXT NOT NULL,
                       title   TEXT NOT NULL DEFAULT '',
                       minutes INTEGER NOT NULL DEFAULT 0,
                       thread  TEXT NOT NULL DEFAULT '',
                       at      REAL NOT NULL
                   )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS echoes_user ON echoes(user_id, at)")
            # One echo per person per episode: echoing twice is the same
            # statement made twice, not two statements.
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS echoes_once"
                         " ON echoes(user_id, query, minutes)")
            # Counting an episode's vibes (§134) asks by episode, and the index
            # above leads with the listener, so without this every Explore
            # card was a scan of the whole table.
            conn.execute("CREATE INDEX IF NOT EXISTS echoes_episode"
                         " ON echoes(query, minutes)")
            # The follow graph, which the app has been describing for a while
            # without having (CLAUDE.md open problem #6: "What your followers
            # are listening to" ranked co-listener overlap, and the heading
            # promised a social network the app did not have).
            #
            # **Asymmetric, like the copy already says.** Following somebody is
            # a decision one person makes; a "friend" is the mutual case and is
            # derived rather than stored, so there is no request-and-accept
            # state machine to get wrong and no way for the two directions to
            # disagree. Sharing an episode does not require either: you can
            # send one to somebody who does not follow you back, exactly as you
            # can send them a text message.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS follows (
                       follower TEXT NOT NULL,
                       followee TEXT NOT NULL,
                       at       REAL NOT NULL,
                       PRIMARY KEY (follower, followee)
                   )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS follows_followee"
                         " ON follows(followee, at)")
            # Where a follow was tapped (§669): one of `FOLLOW_VIA`, "" for
            # anywhere else and for every follow made before it was asked.
            # The only record of which way into the graph works, so the
            # owner can tell contacts from suggestions from the sign-up step.
            try:
                conn.execute("ALTER TABLE follows ADD COLUMN"
                             " via TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                pass  # already there
            # Likes and dislikes on an episode (§134, Explore's thumbs). One
            # row per person per episode, keyed like a vibe - `(query,
            # minutes)` - so the three counts on a card are about the same
            # thing. `value` is +1 or -1; taking a thumb back deletes the row
            # rather than writing a zero, so a count is always `COUNT(*)`.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS ratings (
                       user_id TEXT NOT NULL,
                       query   TEXT NOT NULL,
                       minutes INTEGER NOT NULL DEFAULT 0,
                       value   INTEGER NOT NULL,
                       at      REAL NOT NULL,
                       PRIMARY KEY (user_id, query, minutes)
                   )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS ratings_episode"
                         " ON ratings(query, minutes)")
            # A vibe's caption (10.5 packet #9): what the person vibing it
            # said about it, shown with the episode when it plays as a story.
            # "" for none, and for every vibe sent before captions existed.
            try:
                conn.execute("ALTER TABLE echoes ADD COLUMN"
                             " caption TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                pass  # already there
            # A vibe composed as a story (10.6 packet #2): its layout and the
            # people tagged in it (JSON, "" for a plain vibe), who it is for
            # ("" everybody, "close" close friends only), and whether its
            # poster took it off their story (#1) - which leaves the vibe on
            # their profile, as Instagram's "remove from story" leaves a post.
            for column in ("style TEXT NOT NULL DEFAULT ''",
                           "tags TEXT NOT NULL DEFAULT ''",
                           "audience TEXT NOT NULL DEFAULT ''",
                           "unstoried INTEGER NOT NULL DEFAULT 0"):
                try:
                    conn.execute(f"ALTER TABLE echoes ADD COLUMN {column}")
                except sqlite3.OperationalError:
                    pass  # already there
            # Close friends (10.6 packet #2): the people a "Close Friends"
            # story is for, chosen in Settings. One-way, like a follow - being
            # on somebody's list is their decision and is never shown to you.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS close_friends (
                       owner  TEXT NOT NULL,
                       member TEXT NOT NULL,
                       at     REAL NOT NULL,
                       PRIMARY KEY (owner, member)
                   )"""
            )
            # Comments on an episode (10.5 packet #8): Explore's comments
            # sheet. Keyed like a vibe and a thumb - `(query, minutes)` - so
            # everybody who hears that episode reads the same thread. A reply
            # names its parent; replies are one level deep, the way the
            # owner's picture draws them, so a reply to a reply is filed under
            # the top-level comment it hangs from.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS comments (
                       id        INTEGER PRIMARY KEY AUTOINCREMENT,
                       user_id   TEXT NOT NULL,
                       query     TEXT NOT NULL,
                       minutes   INTEGER NOT NULL DEFAULT 0,
                       parent_id INTEGER NOT NULL DEFAULT 0,
                       text      TEXT NOT NULL,
                       at        REAL NOT NULL
                   )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS comments_episode"
                         " ON comments(query, minutes, at)")
            conn.execute("CREATE INDEX IF NOT EXISTS comments_user"
                         " ON comments(user_id)")
            # One like per person per comment; taking it back deletes the row,
            # so a comment's count is always `COUNT(*)`, like a thumb's.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS comment_likes (
                       user_id    TEXT NOT NULL,
                       comment_id INTEGER NOT NULL,
                       at         REAL NOT NULL,
                       PRIMARY KEY (user_id, comment_id)
                   )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS comment_likes_comment"
                         " ON comment_likes(comment_id)")
            # A vibe as a post (§547, the owner's "Vibes as Posts", option C):
            # the sentence the poster picked from the episode's captions and
            # where it starts ("" and -1 for none, as every older vibe has).
            # §612: which episode was vibed (`cache.episode_id`), so the vibe
            # replays it by id - kept as long as the vibe is, never written
            # again. '' on older vibes, which play by their question.
            for column in ("line TEXT NOT NULL DEFAULT ''",
                           "line_at REAL NOT NULL DEFAULT -1",
                           "episode TEXT NOT NULL DEFAULT ''"):
                try:
                    conn.execute(f"ALTER TABLE echoes ADD COLUMN {column}")
                except sqlite3.OperationalError:
                    pass  # already there
            # Replies on a vibe (§547) are comments filed under the vibe's row
            # rather than under the episode: `echo_id` 0 is an episode's own
            # thread (Explore's, §203) and anything else is one vibe's, so a
            # reply to Ian's post is read with Ian's post and never shows up
            # in the episode's thread, and the same reply code, likes, report
            # and delete serve both.
            try:
                conn.execute("ALTER TABLE comments ADD COLUMN"
                             " echo_id INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass  # already there
            conn.execute("CREATE INDEX IF NOT EXISTS comments_echo"
                         " ON comments(echo_id, at)")
            # A like on a vibe (§547): one row per person per post, so the
            # count under it is `COUNT(*)`, like a comment's. Keyed on the
            # vibe's row, not the episode: liking Ian's post is not liking
            # Maya's post of the same episode.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS vibe_likes (
                       echo_id INTEGER NOT NULL,
                       user_id TEXT NOT NULL,
                       at      REAL NOT NULL,
                       PRIMARY KEY (echo_id, user_id)
                   )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS vibe_likes_user"
                         " ON vibe_likes(user_id)")
            # Who has watched one item of a story (§803, the owner 12.7:
            # "Add a way to see who has viewed my story"): one row per
            # person per item, the first time it was drawn for them. `kind`
            # is "vibe" (an `echoes` row) or "note" (a `notes` row), since
            # the two tables number their rows separately.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS story_views (
                       kind    TEXT NOT NULL,
                       item_id INTEGER NOT NULL,
                       viewer  TEXT NOT NULL,
                       at      REAL NOT NULL,
                       PRIMARY KEY (kind, item_id, viewer)
                   )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS story_views_viewer"
                         " ON story_views(viewer)")
            # Who has already been announced to whom (§142). The "___ started
            # following you" popup used to remember this in page memory, so
            # every fresh open of the app showed the latest follower again.
            # One row per (listener, follower), with no timestamp condition:
            # once somebody has been told, that person is never announced
            # again - not on the next open, not on another device. Separate
            # from `followers_seen`, which is the Friends badge's and is
            # cleared by opening Friends and nothing else.
            # Stories with no episode (§297): words on a background. No
            # `unstoried`, unlike a vibe: taking a note down deletes it.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS notes (
                       id        INTEGER PRIMARY KEY AUTOINCREMENT,
                       user_id   TEXT NOT NULL,
                       text      TEXT NOT NULL DEFAULT '',
                       style     TEXT NOT NULL DEFAULT '',
                       at        REAL NOT NULL
                   )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS notes_user ON notes(user_id, at)")
            # "Molly just joined FAM" (§669): somebody new found this
            # listener among their contacts. Only the pair and when - never
            # a number, an email or a name from anybody's address book - and
            # the row is deleted when it is shown, or after a fortnight.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS joined_notices (
                       user_id TEXT NOT NULL,
                       about   TEXT NOT NULL,
                       at      REAL NOT NULL,
                       PRIMARY KEY (user_id, about)
                   )"""
            )
            # Shown, not deleted, so "once per pair" holds while a newcomer
            # can still raise one: the row goes when it is a fortnight old,
            # by which time its newcomer is past `JOINED_NOTICE_NEW`.
            try:
                conn.execute("ALTER TABLE joined_notices ADD COLUMN"
                             " shown INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass  # already there
            conn.execute(
                """CREATE TABLE IF NOT EXISTS announced (
                       user_id  TEXT NOT NULL,
                       follower TEXT NOT NULL,
                       at       REAL NOT NULL,
                       PRIMARY KEY (user_id, follower)
                   )"""
            )

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = store_db.connect(self.path, timeout=5.0, isolation_level=None)
            store_db.use_wal(conn)
            self._local.conn = conn
        return conn

    # --- who someone is ---------------------------------------------------

    def person(self, user_id: str) -> dict:
        row = None
        try:
            row = self._conn().execute(
                "SELECT name, handle, joined, last_seen, avatar FROM people"
                " WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        except Exception:
            log.exception("could not read person")
        return {
            "user_id": user_id,
            "name": row[0] if row else "",
            "handle": row[1] if row else "",
            "joined": row[2] if row else 0.0,
            "last_seen": row[3] if row else 0.0,
            "avatar": (row[4] if row else "") or "",
            "explicit": explicit_name(row[0], row[1]) if row else False,
            # Whether the app has ever seen this id before, as opposed to
            # whether they got around to naming themselves. The profile page
            # needs to tell those apart; before `seen()` it could not.
            "known": bool(row),
        }

    #: Ids asked about in one statement by `people_many`.
    PEOPLE_CHUNK = 500

    def people_many(self, user_ids) -> dict:
        """user_id -> `person(user_id)`, for many at once (§745): one
        statement per `PEOPLE_CHUNK` ids where a list of conversations or
        banners asked once per row. Every id asked about is answered, one
        the app has never seen as `person` answers it (`known` False)."""
        wanted = list(dict.fromkeys(u for u in user_ids if u))
        found: dict = {}
        for at in range(0, len(wanted), self.PEOPLE_CHUNK):
            chunk = wanted[at:at + self.PEOPLE_CHUNK]
            try:
                rows = self._conn().execute(
                    "SELECT user_id, name, handle, joined, last_seen, avatar"
                    " FROM people WHERE user_id IN (" + ",".join("?" * len(chunk)) + ")",
                    tuple(chunk)).fetchall()
            except Exception:
                log.exception("could not read people")
                rows = []
            for uid, name, handle, joined, last_seen, avatar in rows:
                found[uid] = (name, handle, joined, last_seen, avatar)
        out = {}
        for uid in wanted:
            row = found.get(uid)
            out[uid] = {
                "user_id": uid,
                "name": row[0] if row else "",
                "handle": row[1] if row else "",
                "joined": row[2] if row else 0.0,
                "last_seen": row[3] if row else 0.0,
                "avatar": (row[4] if row else "") or "",
                "explicit": explicit_name(row[0], row[1]) if row else False,
                "known": bool(row),
            }
        return out

    def people_named(self, names) -> dict[str, list[str]]:
        """lower(name) -> the ids whose profile carries that name (§960, the
        admin's likely second accounts). Names asked about only."""
        wanted = sorted({str(n).strip().lower() for n in names if str(n or "").strip()})
        out: dict[str, list[str]] = {}
        for at in range(0, len(wanted), self.PEOPLE_CHUNK):
            chunk = wanted[at:at + self.PEOPLE_CHUNK]
            rows = self._conn().execute(
                "SELECT lower(name), user_id FROM people WHERE lower(name) IN ("
                + ",".join("?" * len(chunk)) + ")", tuple(chunk)).fetchall()
            for name, uid in rows:
                out.setdefault(name, []).append(uid)
        return out

    def seen(self, user_id: str, at: float = 0.0) -> None:
        """Note that this listener exists and is here now.

        Called on the surfaces that already touch a database, never on the
        generation path: `/api/audio` has one job, and a write in front of the
        first word is the single cost this product refuses. A play still lands
        here, just after the stream has been handed over.

        Failure is swallowed for the same reason every other write in this
        module swallows it - knowing when someone last visited is worth less
        than the visit.
        """
        if not user_id:
            return
        now = at or time.time()
        # Once a minute a listener (§782). Every feed and profile read ends
        # here, and each was a write under this store's lock: a screen's read
        # waited ten seconds whenever that lock was held. `last_seen` is read
        # to the minute at most (`active_since`), so nothing is lost; a row
        # that does not exist yet is always written.
        if not at:
            with _SEEN_LOCK:
                last = _SEEN_AT.get((self.path, user_id), 0.0)
                if now - last < SEEN_EVERY_SECONDS:
                    return
                if len(_SEEN_AT) >= 50_000:
                    _SEEN_AT.clear()
                _SEEN_AT[(self.path, user_id)] = now
        try:
            conn = self._conn()
            # Never waited for (§782): if another writer has this store the
            # visit is noted on the next read instead. SQLite, and a test's
            # connection, write as they always did.
            write = (getattr(conn, "execute_if_free", None) if not at else None) or conn.execute
            done = write(
                "INSERT INTO people (user_id, name, handle, joined, last_seen)"
                " VALUES (?, '', '', ?, ?)"
                " ON CONFLICT(user_id) DO UPDATE SET last_seen = excluded.last_seen",
                (user_id[:64], now, now),
            )
            if done is False:
                with _SEEN_LOCK:
                    _SEEN_AT.pop((self.path, user_id), None)
        except Exception:
            with _SEEN_LOCK:
                _SEEN_AT.pop((self.path, user_id), None)  # not written: try again
            log.exception("could not record listener; continuing")

    def active_since(self, since: float, limit: int = 500) -> list[str]:
        """Listeners seen since `since`, most recent first.

        The recency signal a daily feed needs: who to build tomorrow morning
        for. Deliberately returns ids and nothing else - what to build is the
        feed's question, not this table's.
        """
        try:
            rows = self._conn().execute(
                "SELECT user_id FROM people WHERE last_seen >= ?"
                " ORDER BY last_seen DESC LIMIT ?",
                (float(since), int(limit)),
            ).fetchall()
        except Exception:
            log.exception("could not read active listeners")
            return []
        return [r[0] for r in rows]

    def set_person(self, user_id: str, name: str, handle: str,
                   avatar: Optional[str] = None) -> dict:
        """Name, handle and optionally the picture.

        `avatar=None` leaves whatever is there alone; `avatar=""` removes it.
        Two different requests, and collapsing them would mean any client that
        does not know about pictures deletes one every time somebody renames
        themselves.
        """
        if not user_id:
            raise SocialError("No listener id.")
        name = _clean_words(name, MAX_NAME)
        if not name:
            raise SocialError("Give yourself a name.")
        handle = clean_handle(handle)
        picture = None if avatar is None else clean_avatar(avatar)
        taken = self._conn().execute(
            "SELECT user_id FROM people WHERE handle = ? AND user_id != ?",
            (handle, user_id),
        ).fetchone()
        if taken:
            raise SocialError(f"@{handle} is taken.")
        existing = self.person(user_id)
        if picture:
            picture = image_store.keep("avatar", picture)
        now = time.time()
        # Only name and handle are overwritten. `joined` and `last_seen` are
        # observations the server made and naming yourself is not new evidence
        # about either, so an update must not quietly reset them.
        self._conn().execute(
            "INSERT INTO people (user_id, name, handle, joined, last_seen, avatar)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(user_id) DO UPDATE SET name = excluded.name,"
            " handle = excluded.handle, avatar = excluded.avatar",
            (user_id, name, handle, existing["joined"] or now,
             existing["last_seen"] or now,
             existing["avatar"] if picture is None else picture),
        )
        if picture is not None and existing["avatar"] != picture:
            self._release_avatar(existing["avatar"])
        return self.person(user_id)

    def _release_avatar(self, avatar: str) -> None:
        """Delete a replaced picture from the bucket once no profile names it."""
        image_store.release(avatar, lambda: self._conn().execute(
            "SELECT 1 FROM people WHERE avatar = ? LIMIT 1", (avatar,)
        ).fetchone() is not None)

    def move_pictures_to_bucket(self, limit: int = 500) -> int:
        """Inline profile pictures into the bucket (§330). Compare-and-set, so
        a picture changed meanwhile is left to its new value."""
        rows = self._conn().execute(
            "SELECT user_id, avatar FROM people WHERE avatar LIKE 'data:%' LIMIT ?",
            (int(limit),)).fetchall()
        moved = 0
        for user_id, avatar in rows:
            kept = image_store.keep("avatar", avatar)
            if kept != avatar:
                cur = self._conn().execute(
                    "UPDATE people SET avatar = ? WHERE user_id = ? AND avatar = ?",
                    (kept, user_id, avatar))
                moved += cur.rowcount or 0
        return moved

    # --- echoes -----------------------------------------------------------

    def echo(self, user_id: str, query: str, title: str, minutes: int,
             thread: str = "", caption: str = "", style=None, tags=None,
             audience: Optional[str] = None, line: Optional[str] = None,
             line_at=None, episode: str = "") -> Echo:
        if not user_id:
            raise SocialError("No listener id.")
        query = " ".join(str(query).split())[:300]
        if not query:
            raise SocialError("Nothing to echo.")
        now = time.time()
        conn = self._conn()
        # An echo of something already echoed just moves it to the top: the
        # listener's intent is "send this", not "send this twice".
        import json
        # None is "not sent" - an installed client that predates the story
        # editor - and keeps what the row already says, so its re-vibe never
        # turns a Close Friends story public or wipes its layout.
        layout = clean_style(style) if style is not None else None
        tagged = clean_tags(tags) if tags is not None else None
        if audience is not None:
            audience = audience if audience in AUDIENCES else ""
        # Vibing it again is posting it again: back on the story, with the
        # new layout, whoever it is for now.
        conn.execute(
            "INSERT INTO echoes (user_id, query, title, minutes, thread, at, caption,"
            " style, tags, audience, unstoried)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)"
            " ON CONFLICT(user_id, query, minutes) DO UPDATE SET at = excluded.at,"
            " title = excluded.title, thread = excluded.thread,"
            " caption = excluded.caption, style = COALESCE(?, echoes.style),"
            " tags = COALESCE(?, echoes.tags), audience = COALESCE(?, echoes.audience),"
            " unstoried = 0",
            (user_id, query, str(title)[:200], as_minutes(minutes), str(thread)[:200], now,
             clean_caption(caption), json.dumps(layout) if layout else "",
             json.dumps(tagged) if tagged else "", audience or "",
             None if layout is None else (json.dumps(layout) if layout else ""),
             None if tagged is None else (json.dumps(tagged) if tagged else ""),
             audience),
        )
        # Which episode (§612): vibed again from a newer play, it names that
        # one; "" (an older client) keeps what the row already says.
        episode = str(episode or "").strip()[:80]
        if episode:
            conn.execute(
                "UPDATE echoes SET episode = ?"
                " WHERE user_id = ? AND query = ? AND minutes = ?",
                (episode, user_id, query, as_minutes(minutes)))
        # The line (§547). None is "not sent" - every client before posts,
        # and a re-vibe whose editor picked nothing - and keeps the row's.
        if line is not None:
            words = clean_line(line)
            conn.execute(
                "UPDATE echoes SET line = ?, line_at = ?"
                " WHERE user_id = ? AND query = ? AND minutes = ?",
                (words, clean_line_at(line_at) if words else -1.0,
                 user_id, query, as_minutes(minutes)))
        row = conn.execute(
            "SELECT id, user_id, query, title, minutes, thread, at, episode FROM echoes"
            " WHERE user_id = ? AND query = ? AND minutes = ?",
            (user_id, query, as_minutes(minutes)),
        ).fetchone()
        return Echo(*row)

    def tagged_in(self, user_id: str, query: str, minutes: int) -> set:
        """Who this listener's vibe of an episode already tags, by id."""
        import json
        try:
            row = self._conn().execute(
                "SELECT tags FROM echoes WHERE user_id = ? AND query = ? AND minutes = ?",
                (user_id, " ".join(str(query).split())[:300], as_minutes(minutes))).fetchone()
            return {t.get("user_id") for t in json.loads(row[0])} if row and row[0] else set()
        except Exception:
            return set()

    def unstory(self, user_id: str, echo_id: int) -> bool:
        """Take one of this listener's vibes off their story (10.6 packet #1).

        Only their own: the row is matched on both the id and the poster. The
        vibe stays on their profile; vibing it again puts it back up.
        """
        try:
            cur = self._conn().execute(
                "UPDATE echoes SET unstoried = 1 WHERE id = ? AND user_id = ?",
                (int(echo_id), user_id))
        except Exception:
            log.exception("could not take a vibe off a story")
            return False
        return bool(cur.rowcount)

    # --- notes: a story with no episode (§297) -------------------------------

    def add_note(self, user_id: str, text: str, style=None) -> dict:
        """Post words on a background to this listener's story."""
        if not user_id:
            raise SocialError("No listener id.")
        import json
        words = clean_note(text)
        layout = clean_note_style(style)
        if not words and not layout.get("stickers"):
            raise SocialError("Write something, or add a sticker.")
        now = time.time()
        cur = self._conn().execute(
            "INSERT INTO notes (user_id, text, style, at) VALUES (?, ?, ?, ?)",
            (user_id, words, json.dumps(layout), now))
        return {"id": int(cur.lastrowid), "kind": "note", "text": words,
                "style": layout, "at": now}

    def note_row(self, note_id: int) -> Optional[dict]:
        """One note as the moderation inbox needs it: whose, saying what."""
        row = self._conn().execute(
            "SELECT id, user_id, text FROM notes WHERE id = ?", (int(note_id),)).fetchone()
        if not row:
            return None
        return {"id": int(row[0]), "user_id": row[1], "text": row[2] or ""}

    def remove_note(self, note_id: int, user_id: str = "") -> bool:
        """Take a note down. Only the poster's own, unless `user_id` is ""
        (a moderator removing it for everybody)."""
        try:
            if user_id:
                cur = self._conn().execute(
                    "DELETE FROM notes WHERE id = ? AND user_id = ?", (int(note_id), user_id))
            else:
                cur = self._conn().execute("DELETE FROM notes WHERE id = ?", (int(note_id),))
        except Exception:
            log.exception("could not take a note down")
            return False
        if cur.rowcount:
            try:
                self._conn().execute(
                    "DELETE FROM story_views WHERE kind = 'note' AND item_id = ?",
                    (int(note_id),))
            except Exception:
                log.exception("could not clear a note's views")
        return bool(cur.rowcount)

    # --- who has watched your story (§803) -----------------------------------

    STORY_KINDS = ("vibe", "note")

    def story_owner(self, kind: str, item_id: int) -> str:
        """Whose story item this is, or "" when there is none."""
        if kind not in self.STORY_KINDS:
            return ""
        table = "echoes" if kind == "vibe" else "notes"
        try:
            row = self._conn().execute(
                f"SELECT user_id FROM {table} WHERE id = ?", (int(item_id),)).fetchone()
        except Exception:
            log.exception("could not read a story item's owner")
            return ""
        return row[0] if row else ""

    def view_story(self, viewer: str, kind: str, item_id: int,
                   at: Optional[float] = None) -> bool:
        """Count one person as having watched one story item. The first
        time only; the poster watching their own is never counted. True when
        a view was newly recorded."""
        owner = self.story_owner(kind, item_id)
        if not viewer or not owner or owner == viewer:
            return False
        cur = self._conn().execute(
            "INSERT OR IGNORE INTO story_views (kind, item_id, viewer, at)"
            " VALUES (?, ?, ?, ?)",
            (kind, int(item_id), viewer, time.time() if at is None else float(at)))
        return bool(cur.rowcount)

    def story_viewers(self, owner: str, kind: str, item_id: int,
                      exclude=()) -> Optional[list[dict]]:
        """Who has watched one of `owner`'s story items, most recent first,
        each as a name, handle and picture - never an id. None when the item
        is not `owner`'s: nobody else is ever shown who watched it."""
        if not owner or self.story_owner(kind, item_id) != owner:
            return None
        rows = self._conn().execute(
            "SELECT viewer, at FROM story_views WHERE kind = ? AND item_id = ?"
            " ORDER BY at DESC", (kind, int(item_id))).fetchall()
        skip = set(exclude or ())
        out = []
        for viewer, at in rows:
            if viewer in skip:
                continue
            person = self.person(viewer)
            if not person.get("known"):
                continue
            out.append({"name": person.get("name") or "",
                        "handle": person.get("handle") or "",
                        "avatar": person.get("avatar") or "",
                        "at": float(at)})
        return out

    def notes_among(self, user_ids, since: float) -> dict:
        """user_id -> their notes since `since`, oldest first, as stories."""
        ids = [str(u) for u in (user_ids or []) if u]
        if not ids:
            return {}
        marks = ",".join("?" for _ in ids)
        try:
            rows = self._conn().execute(
                "SELECT id, user_id, text, style, at FROM notes"
                f" WHERE user_id IN ({marks}) AND at >= ?"
                " ORDER BY at ASC", (*ids, float(since))).fetchall()
        except Exception:
            log.exception("could not read notes")
            return {}
        import json
        out: dict = {}
        for nid, user_id, text, style, at in rows:
            try:
                layout = json.loads(style) if style else {}
            except ValueError:
                layout = {}
            out.setdefault(user_id, []).append(
                {"id": int(nid), "kind": "note", "text": text or "",
                 "style": layout, "at": float(at)})
        return out

    # --- close friends (10.6 packet #2) -------------------------------------

    def close_friends(self, owner: str) -> list[str]:
        try:
            rows = self._conn().execute(
                "SELECT member FROM close_friends WHERE owner = ? ORDER BY at",
                (owner,)).fetchall()
        except Exception:
            log.exception("could not read close friends")
            return []
        return [r[0] for r in rows]

    def set_close_friend(self, owner: str, member: str, on: bool = True) -> bool:
        if not owner or not member or owner == member:
            raise SocialError("Pick somebody else.")
        conn = self._conn()
        if on:
            conn.execute("INSERT OR IGNORE INTO close_friends (owner, member, at)"
                         " VALUES (?, ?, ?)", (owner, member, time.time()))
        else:
            conn.execute("DELETE FROM close_friends WHERE owner = ? AND member = ?",
                         (owner, member))
        return on

    @staticmethod
    def _visible(alias: str, viewer: str) -> tuple[str, tuple]:
        """The SQL that keeps a close-friends vibe from anybody not on the
        poster's list. The poster always sees their own."""
        return (f" AND ({alias}.audience = '' OR {alias}.user_id = ?"
                " OR EXISTS (SELECT 1 FROM close_friends cf"
                f" WHERE cf.owner = {alias}.user_id AND cf.member = ?))",
                (viewer or "", viewer or ""))

    def echo_row(self, echo_id: int) -> Optional[dict]:
        """One vibe as the moderation inbox needs it: whose, on what, saying what."""
        row = self._conn().execute(
            "SELECT id, user_id, query, minutes, title, caption, audience, line, line_at"
            " FROM echoes WHERE id = ?",
            (int(echo_id),)).fetchone()
        if not row:
            return None
        # A half minute stays a half minute (§332): `int` turned a 1.5 vibe
        # into 1, which is another episode's key - a moderator's removal and
        # a post's replies both missed it.
        return {"id": int(row[0]), "user_id": row[1], "query": row[2],
                "minutes": as_minutes(row[3]), "title": row[4] or "", "caption": row[5] or "",
                "audience": row[6] or "", "line": row[7] or "",
                "line_at": float(row[8] if row[8] is not None else -1)}

    def unecho(self, user_id: str, query: str, minutes: int) -> bool:
        conn = self._conn()
        query = " ".join(str(query).split())[:300]
        row = conn.execute(
            "SELECT id FROM echoes WHERE user_id = ? AND query = ? AND minutes = ?",
            (user_id, query, as_minutes(minutes))).fetchone()
        cur = conn.execute(
            "DELETE FROM echoes WHERE user_id = ? AND query = ? AND minutes = ?",
            (user_id, query, as_minutes(minutes)),
        )
        # A vibe deleted whole (§499) takes its post with it (§547): the
        # likes on it and the replies under it, which hung from nothing else.
        if row:
            self._drop_post(conn, int(row[0]))
        return bool(cur.rowcount)

    @staticmethod
    def _drop_post(conn, echo_id: int) -> None:
        try:
            ids = [r[0] for r in conn.execute(
                "SELECT id FROM comments WHERE echo_id = ?", (int(echo_id),))]
            if ids:
                marks = ",".join("?" for _ in ids)
                conn.execute(f"DELETE FROM comment_likes WHERE comment_id IN ({marks})", ids)
                conn.execute(f"DELETE FROM comments WHERE id IN ({marks})", ids)
            conn.execute("DELETE FROM vibe_likes WHERE echo_id = ?", (int(echo_id),))
            conn.execute("DELETE FROM story_views WHERE kind = 'vibe' AND item_id = ?",
                         (int(echo_id),))
        except Exception:
            log.exception("could not clear a deleted vibe's replies and likes")

    # -- likes, dislikes and the counts on an Explore card (§134) ----------

    def rate(self, user_id: str, query: str, minutes: int, value: int) -> int:
        """Set this listener's thumb on an episode: 1, -1, or 0 to take it back.

        Returns the value now stored. A second like is the same statement, not
        two, and a dislike replaces a like rather than sitting beside it.
        """
        if not user_id:
            raise SocialError("No listener id.")
        query = " ".join(str(query).split())[:300]
        if not query:
            raise SocialError("Nothing to rate.")
        value = 1 if value > 0 else (-1 if value < 0 else 0)
        conn = self._conn()
        if not value:
            conn.execute("DELETE FROM ratings WHERE user_id = ? AND query = ?"
                         " AND minutes = ?", (user_id, query, as_minutes(minutes)))
            return 0
        conn.execute(
            "INSERT INTO ratings (user_id, query, minutes, value, at)"
            " VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(user_id, query, minutes) DO UPDATE SET"
            " value = excluded.value, at = excluded.at",
            (user_id, query, as_minutes(minutes), value, time.time()))
        return value

    def episode_counts_many(self, pairs, user_id: str = "") -> dict:
        """`episode_counts` for a whole Explore page in four queries.

        `(query, minutes) -> counts`, every pair present. The feed asks this
        for up to sixty cards at once, and one call per card was four queries
        a card inside an async handler.
        """
        wanted = {(" ".join(str(q).split())[:300], int(m)): (q, m)
                  for q, m in pairs}
        out = {orig: {"vibes": 0, "likes": 0, "dislikes": 0, "rating": 0,
                      "vibed": False} for orig in wanted.values()}
        if not wanted:
            return out
        queries = sorted({q for q, _m in wanted})
        marks = ",".join("?" for _ in queries)
        try:
            conn = self._conn()
            for q, m, n in conn.execute(
                    f"SELECT query, minutes, COUNT(*) FROM echoes WHERE query IN ({marks})"
                    # A close-friends vibe is not counted for anybody else
                    # (10.6 #2): on a quiet episode the number would give it away.
                    " AND (audience = '' OR user_id = ?)"
                    " GROUP BY query, minutes", (*queries, user_id or "")):
                if (q, m) in wanted:
                    out[wanted[(q, m)]]["vibes"] = int(n)
            for q, m, value, n in conn.execute(
                    f"SELECT query, minutes, value, COUNT(*) FROM ratings"
                    f" WHERE query IN ({marks}) GROUP BY query, minutes, value",
                    queries):
                if (q, m) in wanted:
                    out[wanted[(q, m)]]["likes" if value > 0 else "dislikes"] = int(n)
            if user_id:
                for q, m, value in conn.execute(
                        f"SELECT query, minutes, value FROM ratings WHERE user_id = ?"
                        f" AND query IN ({marks})", (user_id, *queries)):
                    if (q, m) in wanted:
                        out[wanted[(q, m)]]["rating"] = int(value)
                for q, m in conn.execute(
                        f"SELECT query, minutes FROM echoes WHERE user_id = ?"
                        f" AND query IN ({marks})", (user_id, *queries)):
                    if (q, m) in wanted:
                        out[wanted[(q, m)]]["vibed"] = True
        except Exception:
            log.exception("could not count vibes and ratings for a page")
        return out

    def episode_counts(self, query: str, minutes: int,
                       user_id: str = "") -> dict:
        """Vibes, likes and dislikes on one episode, and this listener's own.

        Counts over *everybody*, which is the point of a number on a card, and
        never who: the rows carry listener ids and none of them leave here.
        """
        query = " ".join(str(query).split())[:300]
        out = {"vibes": 0, "likes": 0, "dislikes": 0, "rating": 0,
               "vibed": False}
        try:
            conn = self._conn()
            out["vibes"] = int(conn.execute(
                "SELECT COUNT(*) FROM echoes WHERE query = ? AND minutes = ?"
                " AND (audience = '' OR user_id = ?)",
                (query, as_minutes(minutes), user_id or "")).fetchone()[0])
            for value, n in conn.execute(
                    "SELECT value, COUNT(*) FROM ratings WHERE query = ?"
                    " AND minutes = ? GROUP BY value", (query, as_minutes(minutes))):
                out["likes" if value > 0 else "dislikes"] = int(n)
            if user_id:
                row = conn.execute(
                    "SELECT value FROM ratings WHERE user_id = ? AND query = ?"
                    " AND minutes = ?", (user_id, query, as_minutes(minutes))).fetchone()
                out["rating"] = int(row[0]) if row else 0
                out["vibed"] = self.has_echoed(user_id, query, minutes)
        except Exception:
            log.exception("could not count an episode's vibes and ratings")
        return out

    def echoes_by(self, user_id: str, limit: int = 40,
                  viewer: Optional[str] = None) -> list[Echo]:
        """Their vibes, newest first. `viewer` is somebody else looking: a
        close-friends vibe is left out unless they are on the list."""
        where, args = ("", ())
        if viewer is not None and viewer != user_id:
            where, args = self._visible("e", viewer)
        try:
            rows = self._conn().execute(
                "SELECT id, user_id, query, title, minutes, thread, at, episode FROM echoes e"
                " WHERE user_id = ?" + where + " ORDER BY at DESC LIMIT ?",
                (user_id, *args, int(limit)),
            ).fetchall()
        except Exception:
            log.exception("could not read echoes")
            return []
        return [Echo(*r) for r in rows]

    def vibe_id(self, user_id: str, query: str, minutes) -> int:
        """The id of `user_id`'s vibe of one episode, 0 when they have none
        (§806: the player's "Seen by")."""
        if not user_id:
            return 0
        try:
            row = self._conn().execute(
                "SELECT id FROM echoes WHERE user_id = ? AND query = ? AND minutes = ?",
                (user_id, " ".join(str(query).split())[:300], as_minutes(minutes)),
            ).fetchone()
        except Exception:
            log.exception("could not read a vibe's id")
            return 0
        return int(row[0]) if row else 0

    def has_echoed(self, user_id: str, query: str, minutes: int) -> bool:
        try:
            return bool(self._conn().execute(
                "SELECT 1 FROM echoes WHERE user_id = ? AND query = ? AND minutes = ?",
                (user_id, " ".join(str(query).split())[:300], as_minutes(minutes)),
            ).fetchone())
        except Exception:
            return False

    def recent_echoes(self, limit: int = 200, exclude_user: str = "") -> dict:
        """(query, minutes) -> who echoed it, newest first.

        Used to label Explore cards. There is no follow graph yet, so every
        echo is visible to everyone; when follows exist this is where the
        filter goes, and nothing else has to change.
        """
        try:
            rows = self._conn().execute(
                "SELECT e.query, e.minutes, p.name, p.handle, e.at, e.user_id"
                " FROM echoes e LEFT JOIN people p ON p.user_id = e.user_id"
                # Anybody's label: never a close-friends vibe (10.6 #2).
                " WHERE e.audience = ''"
                " ORDER BY e.at DESC LIMIT ?", (int(limit),),
            ).fetchall()
        except Exception:
            log.exception("could not read echo labels")
            return {}
        out: dict = {}
        for query, minutes, name, handle, at, user_id in rows:
            if user_id == exclude_user:
                continue
            key = (query, minutes)
            if key not in out:
                out[key] = {"by": name or "Someone", "handle": handle or "", "at": at}
        return out

    def echoes_among(self, user_ids, limit: int = 400, viewer: str = "") -> dict:
        """(query, minutes) -> the person who vibed it, for a named set only.

        The read behind Explore's friend tag. `recent_echoes` answers "did
        *anybody* vibe this", which was the right question when there was no
        follow graph; this answers "did one of *these people* vibe this", which
        is the one a card claiming a friendship has to ask.

        Carries the avatar, because the tag shows a face beside the name and a
        second lookup per card to find it would be a query per tile.
        """
        ids = [str(u) for u in (user_ids or []) if u]
        if not ids:
            return {}
        marks = ",".join("?" for _ in ids)
        where, args = self._visible("e", viewer)
        try:
            rows = self._conn().execute(
                "SELECT e.query, e.minutes, p.name, p.handle, p.avatar, e.at,"
                " e.user_id, e.title FROM echoes e"
                " LEFT JOIN people p ON p.user_id = e.user_id"
                f" WHERE e.user_id IN ({marks})" + where +
                " ORDER BY e.at DESC LIMIT ?",
                (*ids, *args, int(limit)),
            ).fetchall()
        except Exception:
            log.exception("could not read echoes for a circle")
            return {}
        out: dict = {}
        for query, minutes, name, handle, avatar, at, user_id, title in rows:
            key = (query, minutes)
            if key in out:
                continue
            # The title rides along for the Topic screen's "Friends vibed",
            # which draws the episode rather than just tagging a card that
            # already has one.
            out[key] = {"user_id": user_id, "name": name or "",
                        "handle": handle or "", "avatar": avatar or "",
                        "at": at, "title": title or ""}
        return out

    def latest_echo_at(self, user_ids, viewer: str = "") -> dict:
        """user_id -> when they last vibed anything, for a named set only.

        What YourFAM's avatar row asks. `echoes_among` cannot answer it: it
        keeps one row per *episode*, so two friends vibing the same one hides
        the earlier of them, and its row cap lets one prolific account crowd
        everybody else out. One grouped read per person has neither problem.
        """
        ids = [str(u) for u in (user_ids or []) if u]
        if not ids:
            return {}
        marks = ",".join("?" for _ in ids)
        try:
            where, args = self._visible("e", viewer)
            rows = self._conn().execute(
                "SELECT user_id, MAX(at) FROM echoes e"
                f" WHERE user_id IN ({marks}) AND unstoried = 0" + where +
                " GROUP BY user_id", (*ids, *args),
            ).fetchall()
        except Exception:
            log.exception("could not read the circle's latest vibes")
            return {}
        return {user_id: float(at or 0.0) for user_id, at in rows}

    def stories_among(self, user_ids, since: float,
                      per_person: int = 10, viewer: str = "",
                      notes: bool = False) -> dict:
        """user_id -> their vibes since `since`, oldest first, as stories.

        YourFAM's avatar row plays a friend's vibes the way a story app plays
        stories (the 27/09 packet): one after another, oldest first, and only
        for 24 hours. Every vibe counts here - two friends vibing the same
        episode are two stories - which is why this is not `echoes_among`.
        """
        ids = [str(u) for u in (user_ids or []) if u]
        if not ids:
            return {}
        marks = ",".join("?" for _ in ids)
        where, args = self._visible("e", viewer)
        try:
            rows = self._conn().execute(
                "SELECT id, user_id, query, title, minutes, thread, at, caption,"
                " style, tags, audience, episode FROM echoes e"
                f" WHERE user_id IN ({marks}) AND at >= ? AND unstoried = 0"
                + where + " ORDER BY at ASC",
                (*ids, float(since), *args),
            ).fetchall()
        except Exception:
            log.exception("could not read the circle's stories")
            return {}
        import json
        out: dict = {}
        for (eid, user_id, query, title, minutes, thread, at, caption,
             style, tags, audience, episode) in rows:
            try:
                layout = json.loads(style) if style else {}
            except ValueError:
                layout = {}
            try:
                tagged = json.loads(tags) if tags else []
            except ValueError:
                tagged = []
            people = []
            for tag in tagged:
                person = self.person(tag.get("user_id") or "")
                if person.get("handle"):
                    # A handle and where it sits - never the id.
                    people.append({"handle": person["handle"],
                                   "name": person.get("name") or "",
                                   "x": tag.get("x", 0.5), "y": tag.get("y", 0.3)})
            out.setdefault(user_id, []).append(
                {"id": int(eid), "query": query, "title": title or "",
                 "minutes": as_minutes(minutes),
                 # Which episode (§612): played by id, never written again.
                 "episode": episode or "",
                 "thread": thread or "", "at": float(at),
                 # What they said about it, drawn with the story (10.5 #9).
                 "caption": caption or "",
                 # How they laid it out, who they tagged, and who it is for
                 # (10.6 #2).
                 "style": layout, "tags": people,
                 "close": audience == "close"})
        # Notes (§297) sit among the vibes in time order - only for a client
        # that asked, since an older one would draw a note as an episode.
        if notes:
            for uid, items in self.notes_among(ids, since).items():
                out[uid] = sorted(out.get(uid, []) + items, key=lambda v: v["at"])
        # The newest `per_person`, still oldest first.
        return {uid: items[-per_person:] for uid, items in out.items()}

    # --- comments on an episode (10.5 packet #8) --------------------------

    def add_comment(self, user_id: str, query: str, minutes: int, text: str,
                    parent_id: int = 0, echo_id: int = 0) -> dict:
        """Post a comment, or a reply to one. Returns it as `comments` draws it.

        A reply is filed under the top-level comment it answers, so a thread
        is one level deep however somebody replied. A parent that is not on
        this episode is refused rather than quietly made top-level: a reply
        that lands somewhere else reads as the app losing it.
        """
        if not user_id:
            raise SocialError("No listener id.")
        query = " ".join(str(query).split())[:300]
        if not query:
            raise SocialError("Nothing to comment on.")
        text = _clean_words(text, MAX_COMMENT)
        if not text:
            raise SocialError("Write something first.")
        conn = self._conn()
        parent = 0
        if parent_id:
            row = conn.execute(
                "SELECT id, parent_id, query, minutes, echo_id FROM comments WHERE id = ?",
                (int(parent_id),)).fetchone()
            if (not row or row[2] != query or as_minutes(row[3]) != as_minutes(minutes)
                    or int(row[4] or 0) != int(echo_id or 0)):
                raise SocialError("That comment is not here any more.")
            parent = int(row[1]) or int(row[0])
        now = time.time()
        cur = conn.execute(
            "INSERT INTO comments (user_id, query, minutes, parent_id, text, at, echo_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, query, as_minutes(minutes), parent, text, now, int(echo_id or 0)))
        person = self.person(user_id)
        return self._comment_dict(cur.lastrowid, user_id, parent, text, now,
                                  person, 0, False, user_id)

    def _comment_dict(self, cid, user_id, parent, text, at, person, likes,
                      liked, viewer) -> dict:
        # No `user_id`: a listener id in a response is an id the client could
        # send back (`listener-id-server`). `mine` says what the id would.
        return {"id": int(cid), "parent_id": int(parent or 0), "text": text,
                "at": float(at), "name": person.get("name") or "",
                "handle": person.get("handle") or "",
                "avatar": person.get("avatar") or "",
                "explicit": explicit_name(person.get("name"), person.get("handle")),
                "likes": int(likes or 0), "liked": bool(liked),
                "mine": bool(viewer) and viewer == user_id}

    def comments(self, query: str, minutes: int, viewer: str = "",
                 limit: int = 200, exclude_users=(), exclude_ids=(),
                 echo_id: int = 0) -> list[dict]:
        """An episode's comments, most liked first then newest, each with its
        replies (oldest first, as a conversation reads) under `replies`.

        `exclude_users` and `exclude_ids` leave out people and comments this
        viewer must not see (`moderation.py`); a left-out comment takes its
        replies with it."""
        query = " ".join(str(query).split())[:300]
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT c.id, c.user_id, c.parent_id, c.text, c.at,"
                " (SELECT COUNT(*) FROM comment_likes l WHERE l.comment_id = c.id)"
                " FROM comments c WHERE c.query = ? AND c.minutes = ? AND c.echo_id = ?"
                " ORDER BY c.at DESC LIMIT ?",
                (query, as_minutes(minutes), int(echo_id or 0),
                 int(limit) * 4)).fetchall()
        except Exception:
            log.exception("could not read an episode's comments")
            return []
        # The newest are kept when a thread is past the cap, then read oldest
        # first so every reply comes after the comment it hangs from.
        rows.reverse()
        ids = [r[0] for r in rows]
        liked: set = set()
        if viewer and ids:
            marks = ",".join("?" for _ in ids)
            liked = {r[0] for r in conn.execute(
                f"SELECT comment_id FROM comment_likes WHERE user_id = ?"
                f" AND comment_id IN ({marks})", (viewer, *ids))}
        people: dict = {}
        tops: list[dict] = []
        by_id: dict = {}
        for cid, uid, parent, text, at, likes in rows:
            if uid in exclude_users or cid in exclude_ids:
                continue
            if uid not in people:
                people[uid] = self.person(uid)
            item = self._comment_dict(cid, uid, parent, text, at, people[uid],
                                      likes, cid in liked, viewer)
            if parent:
                host = by_id.get(parent)
                if host is not None:
                    host["replies"].append(item)
                continue
            item["replies"] = []
            by_id[cid] = item
            tops.append(item)
        tops.sort(key=lambda c: (-c["likes"], -c["at"]))
        return tops[:limit]

    def comment_counts_many(self, pairs) -> dict:
        """`(query, minutes) -> number of comments`, replies included, for a
        whole Explore page in one query."""
        wanted = {(" ".join(str(q).split())[:300], int(m)): (q, m)
                  for q, m in pairs}
        out = {orig: 0 for orig in wanted.values()}
        if not wanted:
            return out
        queries = sorted({q for q, _ in wanted})
        marks = ",".join("?" for _ in queries)
        try:
            rows = self._conn().execute(
                "SELECT query, minutes, COUNT(*) FROM comments"
                f" WHERE query IN ({marks}) AND echo_id = 0 GROUP BY query, minutes",
                queries).fetchall()
        except Exception:
            log.exception("could not count comments")
            return out
        for query, minutes, n in rows:
            orig = wanted.get((query, as_minutes(minutes)))
            if orig is not None:
                out[orig] = int(n)
        return out

    def like_comment(self, user_id: str, comment_id: int, on: bool = True) -> dict:
        """Like a comment, or take the like back. Returns its count and state."""
        if not user_id:
            raise SocialError("No listener id.")
        conn = self._conn()
        if not conn.execute("SELECT 1 FROM comments WHERE id = ?",
                            (int(comment_id),)).fetchone():
            raise SocialError("That comment is not here any more.")
        if on:
            conn.execute("INSERT OR IGNORE INTO comment_likes (user_id, comment_id, at)"
                         " VALUES (?, ?, ?)", (user_id, int(comment_id), time.time()))
        else:
            conn.execute("DELETE FROM comment_likes WHERE user_id = ? AND comment_id = ?",
                         (user_id, int(comment_id)))
        n = conn.execute("SELECT COUNT(*) FROM comment_likes WHERE comment_id = ?",
                         (int(comment_id),)).fetchone()[0]
        return {"id": int(comment_id), "likes": int(n), "liked": bool(on)}

    def comment(self, comment_id: int) -> Optional[dict]:
        """One comment as the moderation inbox needs it: whose, and what."""
        row = self._conn().execute(
            "SELECT id, user_id, query, minutes, text, at, echo_id FROM comments WHERE id = ?",
            (int(comment_id),)).fetchone()
        if not row:
            return None
        return {"id": int(row[0]), "user_id": row[1], "query": row[2],
                "minutes": as_minutes(row[3]), "text": row[4], "at": float(row[5]),
                "echo_id": int(row[6] or 0)}

    def delete_comment(self, user_id: str, comment_id: int,
                       moderator: bool = False) -> bool:
        """Take back your own comment, with its replies and likes - or, for a
        reviewer acting on a report (`moderator`), anybody's."""
        conn = self._conn()
        row = conn.execute("SELECT user_id, echo_id FROM comments WHERE id = ?",
                           (int(comment_id),)).fetchone()
        # A reply on somebody's vibe is also theirs to take down (§547), as a
        # post's owner can on Instagram: it sits under their name.
        on_own_post = bool(row and row[1] and user_id and conn.execute(
            "SELECT 1 FROM echoes WHERE id = ? AND user_id = ?",
            (int(row[1]), user_id)).fetchone())
        if not row or (row[0] != user_id and not moderator and not on_own_post):
            return False
        ids = [int(comment_id)] + [r[0] for r in conn.execute(
            "SELECT id FROM comments WHERE parent_id = ?", (int(comment_id),))]
        marks = ",".join("?" for _ in ids)
        conn.execute(f"DELETE FROM comment_likes WHERE comment_id IN ({marks})", ids)
        conn.execute(f"DELETE FROM comments WHERE id IN ({marks})", ids)
        return True

    # --- a vibe as a post (§547) --------------------------------------------

    def like_vibe(self, user_id: str, echo_id: int, on: bool = True) -> dict:
        """Like somebody's vibe, or take the like back. Its count and state."""
        if not user_id:
            raise SocialError("No listener id.")
        conn = self._conn()
        if not conn.execute("SELECT 1 FROM echoes WHERE id = ?", (int(echo_id),)).fetchone():
            raise SocialError("That vibe is not here any more.")
        if on:
            conn.execute("INSERT OR IGNORE INTO vibe_likes (echo_id, user_id, at)"
                         " VALUES (?, ?, ?)", (int(echo_id), user_id, time.time()))
        else:
            conn.execute("DELETE FROM vibe_likes WHERE echo_id = ? AND user_id = ?",
                         (int(echo_id), user_id))
        n = conn.execute("SELECT COUNT(*) FROM vibe_likes WHERE echo_id = ?",
                         (int(echo_id),)).fetchone()[0]
        return {"id": int(echo_id), "likes": int(n), "liked": bool(on)}

    def vibe_posts(self, owner: str, viewer: str = "", limit: int = 12,
                   before: float = 0.0, exclude_users=(), exclude_ids=()) -> list[dict]:
        """One listener's vibes as posts (§547), newest first: the vibe, its
        caption and line, its likes and replies, and the reply shown under it.

        `viewer` is whoever is looking - the owner, or somebody whose look a
        close-friends vibe must survive (`_visible`). `before` pages by the
        vibe's time. `exclude_users`/`exclude_ids` keep blocked people's and
        reported replies out of the counts and the top reply, as in a thread.
        """
        where, args = ("", ())
        if viewer != owner:
            where, args = self._visible("e", viewer)
        if before and before > 0:
            where += " AND e.at < ?"
            args = (*args, float(before))
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT e.id, e.query, e.title, e.minutes, e.at, e.caption, e.line,"
                " e.line_at, e.episode FROM echoes e WHERE e.user_id = ?" + where + " ORDER BY e.at DESC LIMIT ?",
                (owner, *args, max(1, min(int(limit), 50)))).fetchall()
        except Exception:
            log.exception("could not read vibe posts")
            return []
        ids = [int(r[0]) for r in rows]
        likes: dict = {}
        liked: set = set()
        if ids:
            marks = ",".join("?" for _ in ids)
            likes = {int(e): int(n) for e, n in conn.execute(
                f"SELECT echo_id, COUNT(*) FROM vibe_likes WHERE echo_id IN ({marks})"
                " GROUP BY echo_id", ids)}
            if viewer:
                liked = {int(r[0]) for r in conn.execute(
                    f"SELECT echo_id FROM vibe_likes WHERE user_id = ? AND echo_id IN ({marks})",
                    (viewer, *ids))}
        out = []
        for eid, query, title, minutes, at, caption, line, line_at, episode in rows:
            thread = self.comments(query, minutes, viewer=viewer, echo_id=int(eid),
                                   exclude_users=exclude_users, exclude_ids=exclude_ids)
            top = thread[0] if thread else None
            out.append({
                "id": int(eid), "query": query, "title": title or "",
                "minutes": as_minutes(minutes), "at": float(at), "caption": caption or "",
                "episode": episode or "",
                "line": ({"text": line, "at": float(line_at) if line_at is not None
                          and float(line_at) >= 0 else None} if line else None),
                "likes": likes.get(int(eid), 0), "liked": int(eid) in liked,
                "replies": sum(1 + len(c.get("replies") or []) for c in thread),
                "top_reply": ({k: top[k] for k in ("id", "text", "name", "handle",
                                                   "avatar", "explicit", "at")}
                              if top else None),
            })
        return out

    # --- the follow graph -------------------------------------------------

    def follow(self, user_id: str, target_id: str, at: float = 0.0,
               via: str = "") -> bool:
        """Follow somebody. Idempotent, and returns whether anything changed.

        Refuses to follow yourself - not a moral position, a correctness one:
        `friends()` is the intersection of following and followers, so a
        self-follow would make everybody their own friend and put them in their
        own circle rail.
        """
        if not user_id or not target_id:
            raise SocialError("Nobody to follow.")
        if user_id == target_id:
            raise SocialError("You cannot follow yourself.")
        now = at or time.time()
        cur = self._conn().execute(
            "INSERT INTO follows (follower, followee, at, via) VALUES (?, ?, ?, ?)"
            " ON CONFLICT (follower, followee) DO NOTHING",
            (user_id, target_id, now, follow_via(via)))
        return bool(cur.rowcount)

    def add_joined_notice(self, user_id: str, about: str, at: float = 0.0) -> bool:
        """Tell `user_id` that `about` joined (§669). Once per pair, ever:
        a second contacts check by the same newcomer adds nothing, and one
        newcomer raises at most `JOINED_NOTICE_MAX` - so a script holding an
        address list cannot put its card in front of everybody on it."""
        if not user_id or not about or user_id == about:
            return False
        raised = self._conn().execute(
            "SELECT COUNT(*) FROM joined_notices WHERE about = ?", (about,)).fetchone()[0]
        if raised >= JOINED_NOTICE_MAX:
            return False
        cur = self._conn().execute(
            "INSERT INTO joined_notices (user_id, about, at) VALUES (?, ?, ?)"
            " ON CONFLICT (user_id, about) DO NOTHING",
            (user_id, about, at or time.time()))
        return bool(cur.rowcount)

    def joined_notices(self, user_id: str, now: float = 0.0) -> list[str]:
        """Who joined, newest first, for `user_id`; any notice past
        `JOINED_NOTICE_LIFE` is deleted for everybody on the way."""
        now = now or time.time()
        conn = self._conn()
        conn.execute("DELETE FROM joined_notices WHERE at < ?", (now - JOINED_NOTICE_LIFE,))
        rows = conn.execute(
            "SELECT about FROM joined_notices WHERE user_id = ? AND shown = 0"
            " ORDER BY at DESC", (user_id,)).fetchall()
        return [r[0] for r in rows]

    def drop_joined_notice(self, user_id: str, about: str) -> bool:
        """Shown, so done: never raised again on any device. Marked rather
        than deleted, so the same newcomer cannot raise it a second time."""
        cur = self._conn().execute(
            "UPDATE joined_notices SET shown = 1 WHERE user_id = ? AND about = ?"
            " AND shown = 0", (user_id, about))
        return bool(cur.rowcount)

    # --- friend requests (§747) -------------------------------------------
    #
    # The owner's 12.2 packet: "Turn follow into friend request. Then also
    # create a place where they can view their friend requests." A request
    # is the follow graph's one-way case, read rather than stored: a follow
    # not followed back is a request from the follower, accepting it is
    # following back (the friend is still the mutual case, derived), and
    # deleting it removes the follow. So every follow made before this,
    # and every follow an installed client still sends, is a request
    # already, with no table to migrate and no second state to disagree
    # with the graph. What a request is *not* is a door: what used to open
    # to a follower (a profile's vibes and interests, their stories, their
    # listening on your rails) opens to friends now (`app._follows`,
    # `circle_of`).

    def requests_to(self, user_id: str, limit: int = 200) -> list[dict]:
        """Friend requests this listener has not answered: who follows them
        that they do not follow back, newest first."""
        return self._graph(
            "SELECT f.follower, p.name, p.handle, f.at, p.avatar FROM follows f"
            " LEFT JOIN people p ON p.user_id = f.follower"
            " WHERE f.followee = ? AND NOT EXISTS (SELECT 1 FROM follows b"
            "   WHERE b.follower = f.followee AND b.followee = f.follower)"
            " ORDER BY f.at DESC LIMIT ?", user_id, limit)

    def requests_from(self, user_id: str, limit: int = 200) -> list[dict]:
        """Friend requests this listener sent that are still unanswered."""
        return self._graph(
            "SELECT f.followee, p.name, p.handle, f.at, p.avatar FROM follows f"
            " LEFT JOIN people p ON p.user_id = f.followee"
            " WHERE f.follower = ? AND NOT EXISTS (SELECT 1 FROM follows b"
            "   WHERE b.follower = f.followee AND b.followee = f.follower)"
            " ORDER BY f.at DESC LIMIT ?", user_id, limit)

    def relation(self, me: str, other: str) -> str:
        """What the button between two listeners says: "friends", "requested"
        (me asked, unanswered), "requested_you" (they asked me), or ""."""
        if not me or not other or me == other:
            return ""
        mine, theirs = self.is_following(me, other), self.is_following(other, me)
        if mine and theirs:
            return "friends"
        return "requested" if mine else ("requested_you" if theirs else "")

    def accept_request(self, user_id: str, requester: str, at: float = 0.0) -> bool:
        """Yes to `requester`'s request: following back makes them a friend.
        False when there was no request to answer."""
        if not self.is_following(requester, user_id):
            return False
        self.follow(user_id, requester, at=at, via="request")
        return True

    def decline_request(self, user_id: str, requester: str) -> bool:
        """No to `requester`'s request: their one-way follow is removed, so
        nothing is left pending on either side. Never touches a friendship."""
        if self.is_following(user_id, requester):
            return False
        return self.unfollow(requester, user_id)

    def unfriend(self, a: str, b: str) -> int:
        """Remove a friend: neither follows the other afterwards. One side
        alone would leave the other's follow standing, which now reads as a
        fresh request from somebody just removed."""
        cur = self._conn().execute(
            "DELETE FROM follows WHERE (follower = ? AND followee = ?)"
            " OR (follower = ? AND followee = ?)", (a, b, b, a))
        return cur.rowcount or 0

    def mutual_followers(self, viewer: str, target: str) -> list[tuple[str, bool]]:
        """The people `viewer` follows who follow `target` (§666), every one
        of them - the graph reads stop at 500, a count must not - as (id,
        whether they follow `viewer` back), newest followed first."""
        rows = self._conn().execute(
            "SELECT f1.followee, EXISTS (SELECT 1 FROM follows f3"
            "   WHERE f3.follower = f1.followee AND f3.followee = ?)"
            " FROM follows f1 JOIN follows f2"
            "   ON f2.follower = f1.followee AND f2.followee = ?"
            " WHERE f1.follower = ? ORDER BY f1.at DESC",
            (viewer, target, viewer)).fetchall()
        return [(r[0], bool(r[1])) for r in rows]

    def follows_since(self, user_id: str, since: float) -> int:
        """How many follows `user_id` has made since `since`."""
        return self._conn().execute(
            "SELECT COUNT(*) FROM follows WHERE follower = ? AND at >= ?",
            (user_id, since)).fetchone()[0]

    def follow_sources(self, since: float = 0.0) -> dict:
        """How many follows came from where (§669), "" as "other"."""
        rows = self._conn().execute(
            "SELECT via, COUNT(*) FROM follows WHERE at >= ? GROUP BY via",
            (since,)).fetchall()
        return {(via or "other"): n for via, n in rows}

    def sever(self, a: str, b: str) -> int:
        """A block (`moderation.py`): no follow either way, and neither is the
        other's close friend. Returns the rows removed."""
        conn = self._conn()
        n = conn.execute(
            "DELETE FROM follows WHERE (follower = ? AND followee = ?)"
            " OR (follower = ? AND followee = ?)", (a, b, b, a)).rowcount or 0
        n += conn.execute(
            "DELETE FROM close_friends WHERE (owner = ? AND member = ?)"
            " OR (owner = ? AND member = ?)", (a, b, b, a)).rowcount or 0
        return n

    def unfollow(self, user_id: str, target_id: str) -> bool:
        cur = self._conn().execute(
            "DELETE FROM follows WHERE follower = ? AND followee = ?",
            (user_id, target_id))
        return bool(cur.rowcount)

    def is_following(self, user_id: str, target_id: str) -> bool:
        row = self._conn().execute(
            "SELECT 1 FROM follows WHERE follower = ? AND followee = ?",
            (user_id, target_id)).fetchone()
        return bool(row)

    def following(self, user_id: str, limit: int = 500) -> list[dict]:
        """Who this listener follows, newest first, with their details."""
        return self._graph(
            "SELECT f.followee, p.name, p.handle, f.at, p.avatar FROM follows f"
            " LEFT JOIN people p ON p.user_id = f.followee"
            " WHERE f.follower = ? ORDER BY f.at DESC LIMIT ?",
            user_id, limit)

    def followers(self, user_id: str, limit: int = 500) -> list[dict]:
        return self._graph(
            "SELECT f.follower, p.name, p.handle, f.at, p.avatar FROM follows f"
            " LEFT JOIN people p ON p.user_id = f.follower"
            " WHERE f.followee = ? ORDER BY f.at DESC LIMIT ?",
            user_id, limit)

    def _graph(self, sql: str, user_id: str, limit: int) -> list[dict]:
        try:
            rows = self._conn().execute(sql, (user_id, int(limit))).fetchall()
        except Exception:
            log.exception("could not read the follow graph")
            return []
        return [{"user_id": r[0], "name": r[1] or "", "handle": r[2] or "",
                 "at": r[3], "avatar": (r[4] if len(r) > 4 else "") or "",
                 "explicit": explicit_name(r[1], r[2])}
                for r in rows]

    def friends(self, user_id: str, limit: int = 500) -> list[dict]:
        """Mutual follows. Derived, never stored - see the schema note.

        This is the list an app means by "friends": the people a share is most
        likely to be going to, and the ones whose echoes are worth surfacing
        above the crowd's.
        """
        mine = {p["user_id"] for p in self.following(user_id, limit)}
        return [p for p in self.followers(user_id, limit) if p["user_id"] in mine]

    def circle_of(self, user_id: str, limit: int = 500) -> list[str]:
        """Whose listening the "what your friends are listening to" rail reads.

        **Friends only** since friend requests (§747). It was friends first,
        then everyone they follow, so that somebody who had just followed six
        people had a rail that day. A follow not followed back is a request
        now, and a request opens nothing: their listening is shown once they
        say yes. The rail is honestly empty until then and names the taps
        that fix it, as `op-follow-graph` always had it.

        Every friend counts the same: the ranker counts plays and treats
        everyone here equally, on purpose.

        Returns ids only. `topics.rank_friends` takes a set of ids and knows
        nothing about this module - the ranking stays a pure function of the
        event log, which is what keeps it testable without a social graph.
        """
        if not user_id:
            return []
        out: list[str] = []
        seen: set[str] = set()
        for person in self.friends(user_id, limit):
            uid = person.get("user_id") or ""
            if uid and uid not in seen:
                seen.add(uid)
                out.append(uid)
        return out

    def new_followers(self, user_id: str, limit: int = 20,
                      unannounced: bool = False) -> list[dict]:
        """People who followed this listener since they last looked.

        `follows_back` rides along so the popup knows whether to offer the
        button: offering "Follow back" to somebody who is already a friend is
        a control that cannot do anything, and finding that out would cost a
        query per person.

        `unannounced` narrows it to the people the popup and the banner have
        never shown this listener (§142) - the badge still counts everybody
        new, because it is cleared by opening Friends and not by a popup.
        """
        if not user_id:
            return []
        extra = ""
        if unannounced:
            extra = ("   AND NOT EXISTS(SELECT 1 FROM announced a"
                     "                  WHERE a.user_id = f.followee"
                     "                    AND a.follower = f.follower)")
        try:
            rows = self._conn().execute(
                "SELECT f.follower, p.name, p.handle, f.at, p.avatar,"
                "       EXISTS(SELECT 1 FROM follows b"
                "              WHERE b.follower = ? AND b.followee = f.follower)"
                " FROM follows f"
                " LEFT JOIN people p ON p.user_id = f.follower"
                " WHERE f.followee = ?"
                "   AND f.at > COALESCE((SELECT followers_seen FROM people"
                "                        WHERE user_id = ?), 0)"
                + extra +
                " ORDER BY f.at DESC LIMIT ?",
                (user_id, user_id, user_id, int(limit)),
            ).fetchall()
        except Exception:
            log.exception("could not read new followers")
            return []
        return [
            {"user_id": r[0], "name": r[1] or "", "handle": r[2] or "",
             "at": r[3], "avatar": r[4] or "", "follows_back": bool(r[5]),
             "explicit": explicit_name(r[1], r[2])}
            for r in rows
        ]

    def mark_announced(self, user_id: str, follower: str,
                       at: float = 0.0) -> None:
        """This listener has been shown that `follower` follows them.

        Written when the popup or the banner is raised, so a follow is
        announced once and never again (§142). Idempotent.
        """
        if not user_id or not follower:
            return
        try:
            self._conn().execute(
                "INSERT OR IGNORE INTO announced (user_id, follower, at)"
                " VALUES (?, ?, ?)",
                (user_id[:64], follower[:64], at or time.time()))
        except Exception:
            log.exception("could not note an announced follower; continuing")

    def mark_followers_seen(self, user_id: str, at: float = 0.0) -> None:
        """They looked. Everything up to now stops being new.

        Written on the Friends *tab*, never when the popup appears: a badge
        that cleared itself the moment a popup was drawn would be a count
        nobody ever got to read.
        """
        if not user_id:
            return
        now = at or time.time()
        try:
            self._conn().execute(
                "INSERT INTO people (user_id, name, handle, joined, last_seen,"
                " followers_seen) VALUES (?, '', '', ?, ?, ?)"
                " ON CONFLICT(user_id) DO UPDATE SET"
                " followers_seen = excluded.followers_seen",
                (user_id[:64], now, now, now),
            )
        except Exception:
            log.exception("could not mark followers seen; continuing")

    def follow_counts(self, user_id: str) -> dict:
        """Numbers for a profile. Counted rather than kept in a column, because
        a denormalised counter is a number that can be wrong, and this app has
        a rule about inventing numbers on the profile page.

        **`friends` is counted here, and it was the missing one.** Two screens
        read `follows.friends` - the profile's own line beside the picture and
        the Friends tab's header - and this returned only the two directions.
        A missing key reads as `undefined`, and `undefined || 0` prints zero,
        so a listener who followed somebody who followed them back was shown
        "0 friends · 1 following · 1 follower": three numbers that contradict
        each other, from the one page with a rule against inventing any.

        Derived by the same intersection `friends()` uses rather than a second
        definition of what a friend is - SQL here and a set intersection there
        would be two answers to one question, which is the shape of bug this
        module already avoids by never storing mutuality.
        """
        try:
            following = self._conn().execute(
                "SELECT COUNT(*) FROM follows WHERE follower = ?",
                (user_id,)).fetchone()[0]
            followers = self._conn().execute(
                "SELECT COUNT(*) FROM follows WHERE followee = ?",
                (user_id,)).fetchone()[0]
            friends = self._conn().execute(
                "SELECT COUNT(*) FROM follows a JOIN follows b"
                "  ON a.followee = b.follower AND a.follower = b.followee"
                " WHERE a.follower = ?",
                (user_id,)).fetchone()[0]
        except Exception:
            log.exception("could not count follows")
            return {"following": 0, "followers": 0, "friends": 0}
        return {"following": int(following), "followers": int(followers),
                "friends": int(friends)}

    def user_by_handle(self, handle: str) -> str:
        """The listener with exactly this handle, or "". Not `find_people`:
        that strips `_` and `%` to keep its LIKE literal, so a handle with an
        underscore in it never matched itself (§226)."""
        wanted = str(handle or "").strip().lstrip("@").lower()
        if not wanted:
            return ""
        row = self._conn().execute(
            "SELECT user_id FROM people WHERE handle = ?", (wanted,)).fetchone()
        return row[0] if row else ""

    def people_by_id(self, ids) -> list[dict]:
        """Name, handle and face for each id that has a handle, in `ids`'
        order. Somebody without a handle is not findable (`find_people`),
        so they are not returned here either."""
        ids = [i for i in dict.fromkeys(ids) if i]
        rows: dict[str, tuple] = {}
        for start in range(0, len(ids), 400):
            chunk = ids[start:start + 400]
            marks = ",".join("?" for _ in chunk)
            try:
                for r in self._conn().execute(
                        "SELECT user_id, name, handle, avatar FROM people"
                        f" WHERE handle != '' AND user_id IN ({marks})", chunk).fetchall():
                    rows[r[0]] = r
            except Exception:
                log.exception("could not read people")
                return []
        return [{"user_id": r[0], "name": r[1] or "", "handle": r[2] or "",
                 "avatar": r[3] or "", "explicit": explicit_name(r[1], r[2])}
                for r in (rows[i] for i in ids if i in rows)]

    def suggestions(self, user_id: str, around: str = "",
                    limit: int = SUGGESTION_LIMIT) -> list[dict]:
        """People this listener may want to follow (§665), best first.

        With `around` - somebody they have just followed - it is the people
        **that person follows**: the row Instagram slides open under Follow.
        Without, "Discover people": whoever follows this listener and is not
        followed back, then whoever the people they follow follow.

        Ranked by how many of the people this listener follows already follow
        each one (`mutuals`, what the card says), follows-you first in the
        general list. Never this listener, never `around`, never somebody
        already followed, never somebody without a handle. Who is blocked,
        suspended or waitlisted is the endpoint's to remove, as for search.
        """
        if not user_id:
            return []
        mine = [p["user_id"] for p in self.following(user_id)]
        mine_set = set(mine)
        follows_me = {p["user_id"] for p in self.followers(user_id)}
        # How many of mine follow each person: one query per 400 follows.
        mutuals: dict[str, int] = {}
        for start in range(0, len(mine), 400):
            chunk = mine[start:start + 400]
            marks = ",".join("?" for _ in chunk)
            try:
                for (followee,) in self._conn().execute(
                        f"SELECT followee FROM follows WHERE follower IN ({marks})",
                        chunk).fetchall():
                    mutuals[followee] = mutuals.get(followee, 0) + 1
            except Exception:
                log.exception("could not read the follow graph")
                return []
        if around:
            pool = [p["user_id"] for p in self.following(around, limit=200)]
        else:
            pool = list(follows_me) + list(mutuals)
        skip = mine_set | {user_id, around}
        pool = [i for i in dict.fromkeys(pool) if i not in skip]
        order = {i: n for n, i in enumerate(pool)}
        people = self.people_by_id(pool)
        for person in people:
            uid = person["user_id"]
            person["mutuals"] = mutuals.get(uid, 0)
            person["follows_you"] = uid in follows_me
            person["reason"] = suggestion_reason(person["mutuals"], person["follows_you"])
        people.sort(key=lambda p: (not p["follows_you"] if not around else 0,
                                   -p["mutuals"], order[p["user_id"]]))
        return people[:max(0, int(limit))]

    def find_people(self, term: str, exclude_user: str = "",
                    limit: int = 20) -> list[dict]:
        """Look somebody up by handle or name, to follow or share with.

        Handle-prefix first and only then name, because a handle is what
        somebody gives out and a name is not unique. Deliberately requires two
        characters: a one-letter search returns most of the listener table,
        which is a directory dump rather than a search.
        """
        term = " ".join(str(term or "").split()).strip().lstrip("@").lower()
        if len(term) < 2:
            return []
        # Escaped rather than stripped (10.8 packet): stripping `_` made
        # "tj_w" look for "tjw", so a handle with an underscore in it was
        # never found once the underscore was typed.
        like = like_literal(term) + "%"
        try:
            rows = self._conn().execute(
                "SELECT user_id, name, handle, avatar FROM people"
                " WHERE handle != '' AND (handle LIKE ? ESCAPE '!'"
                " OR LOWER(name) LIKE ? ESCAPE '!')"
                " ORDER BY (handle LIKE ? ESCAPE '!') DESC, handle LIMIT ?",
                (like, "%" + like, like, int(limit)),
            ).fetchall()
        except Exception:
            log.exception("could not search people")
            return []
        return [{"user_id": r[0], "name": r[1] or "", "handle": r[2] or "",
                 "avatar": r[3] or "", "explicit": explicit_name(r[1], r[2])}
                for r in rows if r[0] != exclude_user]

    def vibed_episodes(self):
        """Every distinct (question, length) anybody vibed. Read by the
        audio sweep (§237): a vibed episode's audio is kept past its week."""
        return self._conn().execute(
            "SELECT DISTINCT query, minutes FROM echoes").fetchall()

    def vibed_episode_ids(self) -> list:
        """Every episode id a vibe names (§612): the sweep keeps each for as
        long as the vibe is."""
        return [r[0] for r in self._conn().execute(
            "SELECT DISTINCT episode FROM echoes WHERE episode != ''").fetchall()]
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
        with _SEEN_LOCK:
            # The row goes; the next visit writes it again at once (§782).
            _SEEN_AT.pop((self.path, user_id), None)
        removed = 0
        # Follows are erased in both directions: a deleted listener must not
        # stay in anybody else's follower count, pointing at an id that no
        # longer resolves to a person.
        try:
            cur = self._conn().execute(
                "DELETE FROM follows WHERE follower = ? OR followee = ?",
                (user_id, user_id))
            removed += cur.rowcount or 0
            cur = self._conn().execute(
                "DELETE FROM announced WHERE user_id = ? OR follower = ?",
                (user_id, user_id))
            removed += cur.rowcount or 0
            cur = self._conn().execute(
                "DELETE FROM close_friends WHERE owner = ? OR member = ?",
                (user_id, user_id))
            removed += cur.rowcount or 0
            cur = self._conn().execute(
                "DELETE FROM joined_notices WHERE user_id = ? OR about = ?",
                (user_id, user_id))
            removed += cur.rowcount or 0
        except Exception:
            log.exception("could not erase follows for %r", user_id)
        # Their comments go, and every reply under them and every like on
        # them, so no thread is left hanging from a comment nobody wrote.
        try:
            conn = self._conn()
            own = [r[0] for r in conn.execute(
                "SELECT id FROM comments WHERE user_id = ?", (user_id,))]
            if own:
                marks = ",".join("?" for _ in own)
                # Other people's replies under them, and the likes on those.
                own += [r[0] for r in conn.execute(
                    f"SELECT id FROM comments WHERE parent_id IN ({marks})", own)]
                marks = ",".join("?" for _ in own)
                conn.execute(
                    f"DELETE FROM comment_likes WHERE comment_id IN ({marks})", own)
                cur = conn.execute(
                    f"DELETE FROM comments WHERE id IN ({marks}) AND user_id != ?",
                    (*own, user_id))
                removed += cur.rowcount or 0
            cur = conn.execute("DELETE FROM comment_likes WHERE user_id = ?",
                               (user_id,))
            removed += cur.rowcount or 0
            cur = conn.execute("DELETE FROM comments WHERE user_id = ?", (user_id,))
            removed += cur.rowcount or 0
        except Exception:
            log.exception("could not erase comments for %r", user_id)
        # Their likes on vibes, and their vibes' posts - the likes and the
        # replies other people left under them (§547) - before the rows go.
        try:
            conn = self._conn()
            cur = conn.execute("DELETE FROM vibe_likes WHERE user_id = ?", (user_id,))
            removed += cur.rowcount or 0
            # The stories they watched, and who watched their notes (§803);
            # their vibes' viewers go with each post below.
            cur = conn.execute("DELETE FROM story_views WHERE viewer = ?", (user_id,))
            removed += cur.rowcount or 0
            conn.execute("DELETE FROM story_views WHERE kind = 'note' AND item_id IN"
                         " (SELECT id FROM notes WHERE user_id = ?)", (user_id,))
            for (eid,) in conn.execute(
                    "SELECT id FROM echoes WHERE user_id = ?", (user_id,)).fetchall():
                self._drop_post(conn, int(eid))
        except Exception:
            log.exception("could not erase vibe posts for %r", user_id)
        # Their id out of the tags on other people's stories.
        try:
            import json
            conn = self._conn()
            for eid, tags in conn.execute(
                    "SELECT id, tags FROM echoes WHERE tags LIKE ?",
                    (f"%{user_id}%",)).fetchall():
                try:
                    kept = [t for t in json.loads(tags) if t.get("user_id") != user_id]
                except ValueError:
                    kept = []
                conn.execute("UPDATE echoes SET tags = ? WHERE id = ?",
                             (json.dumps(kept) if kept else "", eid))
        except Exception:
            log.exception("could not untag %r", user_id)
        avatar = ""
        try:
            avatar = self.person(user_id).get("avatar") or ""
        except Exception:
            log.exception("could not read the picture of %r", user_id)
        for table in ('echoes', 'notes', 'ratings', 'people'):
            try:
                cur = self._conn().execute(
                    f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
                removed += cur.rowcount or 0
            except Exception:
                log.exception("could not erase %s for %r", table, user_id)
        # The photo in the bucket goes with the row (§330).
        if avatar:
            self._release_avatar(avatar)
        return removed
