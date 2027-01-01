"""What a listener *chose*, as opposed to what they did.

`topics.py` infers taste from an append-only log of behaviour, and is
deliberately good at it: a profile there is a query over the log rather than a
stored object, so it cannot drift out of step with what actually happened.

This module is the other half, and it exists because three of the things the
interface now needs cannot be inferred at all:

* **Interests**, chosen in the intro before there is any behaviour to read.
  A brand-new listener's "Made for you" shelf was honestly empty; six chosen
  facets give the ranker something on the very first open. `topics.taste`
  folds them in at roughly the weight of one play, so real listening overtakes
  a declared interest within an evening rather than being fought by it.
* **Language**, which is stored and not yet acted on - see LANGUAGES.
* **Whether they want a weekly digest.** Stored, and read by nothing: the
  weekly recap popup that used to read it is gone, replaced by myFAM's "What
  you missed last week" rail, which needs no preference because a rail is not
  an interruption. The column stays for the same reason `language` does -
  dropping one is a migration with no benefit, and it is what a scheduled
  digest would read on the day there is one to schedule.

Being *stored* is the whole reason this is gated on having an account. Nothing
here works for an anonymous listener, by decision: a preference the server
keeps for you is precisely the class of thing an account is for. An anonymous
listener still sees the intro - their answers stay in their own browser, are
passed to the ranker for that request only, and the interface says so plainly
rather than implying they were saved.

**`recap_week` and `week_start` are kept for the same reason.** They were the
answer to "show it the first time they open on or after Sunday", which cannot
be a boolean because nothing clears it. Nothing asks the question now. They
are a stored date and a pure function of the clock, and both are what a
scheduled digest would be built on.
"""
from __future__ import annotations

import logging
import re
import sqlite3

import db as store_db
import threading
import time
from dataclasses import dataclass
from typing import Iterable, Optional

import topics
from paths import data_path

log = logging.getLogger(__name__)

#: The facets an interest can be. Deliberately the *tag* vocabulary from
#: topics.py and not the 28-topic bank: a tag is what `taste` scores and what
#: `tags_for_text` maps a free search onto, so choosing tags feeds the ranker
#: directly. Choosing six of the twenty-eight topics would seed six tiles and
#: teach the feed nothing.
INTERESTS = tuple(topics.TAG_LABELS)

#: The vocabulary a stored language is validated against. **Nothing in the app
#: offers a choice from it any more** (§100): the picker was a page of the
#: first run, it was never wired to generation, and every episode was written
#: and spoken in English whatever was chosen - so the only honest thing on that
#: screen was a note saying it would not be acted on. A question in front of
#: the product that answers to nothing is worse than no question.
#:
#: The *field* stays: it is still stored, still accepted on `/api/preferences`,
#: and still validated against this list. Deleting a column is a migration with
#: a real cost and no benefit, and this is the vocabulary that per-language
#: generation will read on the day it exists. What went is the screen.
LANGUAGES = (
    {"code": "en", "label": "English", "endonym": "English"},
    {"code": "es", "label": "Spanish", "endonym": "Español"},
    {"code": "fr", "label": "French", "endonym": "Français"},
    {"code": "de", "label": "German", "endonym": "Deutsch"},
    {"code": "pt", "label": "Portuguese", "endonym": "Português"},
    {"code": "it", "label": "Italian", "endonym": "Italiano"},
    {"code": "hi", "label": "Hindi", "endonym": "हिन्दी"},
    {"code": "ar", "label": "Arabic", "endonym": "العربية"},
    {"code": "zh", "label": "Chinese", "endonym": "中文"},
    {"code": "ja", "label": "Japanese", "endonym": "日本語"},
)

LANGUAGE_CODES = frozenset(lang["code"] for lang in LANGUAGES)
DEFAULT_LANGUAGE = "en"

#: True once per-language generation actually exists. Still served on
#: `/api/preferences`, and no longer printed anywhere, because the picker it
#: used to caveat is gone - it is now a fact about the API rather than a
#: sentence under a control.
LANGUAGE_ACTIVE = False


class PreferenceError(ValueError):
    """A choice that cannot be stored, phrased so a listener can act on it."""


def week_start(now: Optional[float] = None) -> str:
    """The Sunday that began the week `now` falls in, as YYYY-MM-DD (UTC).

    UTC rather than local time, because the server has no idea where the
    listener is and something that arrives a few hours early is a smaller
    wrong than something that arrives twice.
    """
    now = time.time() if now is None else now
    stamp = time.gmtime(now)
    # tm_wday is Monday=0 .. Sunday=6; a Sunday-started week needs Sunday=0.
    since_sunday = (stamp.tm_wday + 1) % 7
    return time.strftime("%Y-%m-%d", time.gmtime(now - since_sunday * 86400))


def clean_interests(values: Iterable[str]) -> tuple[str, ...]:
    """Known facets, de-duplicated, order preserved.

    **There is no cap, and there is nothing to add one back to** (§99). It used
    to be six, disabled in the interface at the sixth chip and refused here at
    the seventh - and the number was never doing anything a listener wanted. It
    made somebody with seven interests choose which to lie about, and the
    ranker is perfectly happy to weigh eight.

    Unbounded input is still bounded, by the only thing that was ever load
    bearing here: every value has to be one of the facets, and duplicates
    collapse. Eight is therefore the most this can return, and that is a fact
    about the vocabulary rather than a rule anybody is told.
    """
    seen: list[str] = []
    for raw in values or ():
        tag = str(raw).strip().lower()
        if not tag:
            continue
        if tag not in topics.TAG_LABELS:
            raise PreferenceError(f"{tag!r} is not one of the interests on offer.")
        if tag not in seen:
            seen.append(tag)
    return tuple(seen)


#: The longest a typed topic may be. A topic is a subject, not a sentence -
#: somebody pasting a paragraph into the search field has not chosen an
#: interest, and storing it would put a paragraph on their profile.
MAX_TOPIC = 60

#: How many a listener may keep. Unlike `clean_interests`, which is bounded by
#: the vocabulary itself, a typed topic is free text and so has no natural
#: ceiling - and a list nothing bounds is a list that eventually breaks a
#: screen. High enough that nobody choosing honestly meets it.
MAX_TOPICS = 200


def clean_topics(values: Iterable[str]) -> tuple[str, ...]:
    """The named subjects a listener chose, de-duplicated, order preserved.

    **Deliberately not validated against the catalogue**, which is the whole
    point of it. Two kinds of thing live in here and they are not
    distinguished on the way in:

    * a `topics.INTEREST_CATALOGUE` id, added from the list of 70-odd
      subjects; and
    * a word somebody typed into the search field on that screen and added
      because it was not on the list.

    The second is the reason this exists. The catalogue search used to filter
    the list and nothing else, so searching for something absent produced an
    empty screen and no way forward - a search that can only fail. What a
    listener types there is a real statement about what they want, and
    refusing it because it is not one of seventy-three strings somebody wrote
    down is the app telling them their interest is invalid.

    Resolution happens on the way *out* (`topics.tags_for_id` already looks a
    string up in the catalogue and falls back to the words), so nothing here
    needs to know which kind it is holding, and a subject added to the
    catalogue later starts resolving for the listeners who typed it first.
    """
    by_label = {i.label.lower(): i.id for i in topics.INTEREST_CATALOGUE}
    seen: list[str] = []
    for raw in values or ():
        topic = " ".join(str(raw or "").split())[:MAX_TOPIC]
        if not topic:
            continue
        # Typing the name of something that *is* on the list adds the list's
        # entry, rather than a second copy of it under the listener's own
        # capitalisation. Without this, searching "Formula 1", not spotting it
        # in the results and adding it anyway leaves two rows that read
        # identically on screen - and only one of them carries the catalogue's
        # tags, so the other teaches the ranker less for no visible reason.
        topic = by_label.get(topic.lower(), topic)
        # Compared case-insensitively so "formula 1" and "Formula 1" are one
        # interest, and kept as typed so it reads back the way it was written.
        if topic.lower() in {t.lower() for t in seen}:
            continue
        seen.append(topic)
        if len(seen) >= MAX_TOPICS:
            break
    return tuple(seen)


#: How many interests a profile page may display at once.
#:
#: Five, at the owner's direction (the YourFAM handoff - it was four until
#: then: "five gives enough range without making the profile feel
#: cluttered"). The number is here rather than in the
#: interface because both halves have to agree about it: the server refuses a
#: fifth and the editor stops offering one, and a cap enforced in one place
#: only is a cap somebody's next client does not have.
#:
#: Why there is a cap at all: the pill row grows with every episode somebody
#: finishes, and a profile whose interests wrap onto four lines has stopped
#: saying what this listener is into and started listing what they have
#: touched. Three or four is the claim; the rest is the ranker's business.
PROFILE_INTERESTS_MAX = 5

#: How many interests somebody may choose in Edit profile (§1055, the owner:
#: "A person should be able to have up to 12 interests and only 5 should show
#: on their profile"). They are kept in the order chosen, and the profile
#: draws the first `PROFILE_INTERESTS_MAX` of them.
INTERESTS_CHOSEN_MAX = 12


def clean_profile_interests(values: Iterable[str]) -> tuple[str, ...]:
    """The interests this listener chose in Edit profile, at most twelve, in
    the order they chose them. The profile draws the first five.

    Accepts the same two kinds of thing the pill row draws - a facet id from
    `topics.TAG_LABELS`, or a named subject from `topics.py`'s catalogue or
    typed into its search - because those are exactly what somebody is
    choosing between on the screen this comes from. It is therefore
    `clean_topics`' validation, not `clean_interests`': a facet is a legal
    value here and so is "Formula 1", and refusing the second would make the
    editor unable to pin half of what it is showing.

    **Empty is not "show nothing", it is "decide for me".** That is the
    whole shape of the feature: a listener who never opens the editor gets
    their top few, kept up to date as they listen, and one who does opt out
    of that gets exactly what they chose and nothing moving underneath them.
    A stored empty tuple and a listener who has never touched this are the
    same state, deliberately - there is no third thing to remember.
    """
    picked = clean_topics(values)
    return picked[:INTERESTS_CHOSEN_MAX]


def with_unseen_interests(shown: Iterable[str],
                          chosen: Iterable[str]) -> tuple[str, ...]:
    """An older app's save, with the interests it was never told about (§1055).

    An app from before the twelve is sent five interests and sends five back,
    as the whole set. Taken at its word it would delete the sixth onwards,
    which its listener chose somewhere else and never saw there. So what
    lies past the five is kept, after what was sent. An empty list still
    means "choose for me" and clears everything.
    """
    shown = list(shown or ())
    if not shown:
        return ()
    return clean_profile_interests(
        shown + list(chosen or ())[PROFILE_INTERESTS_MAX:])


def with_ticked(chosen: Iterable[str], before: Iterable[str],
                interests: Iterable[str],
                followed: Iterable[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """`(interests, topics)` once the ticks in Edit profile count as chosen
    (§1055, the owner: "Steer Made for you"). Made for you reads those two
    lists and nothing else, so a tick has to be in one of them to steer.

    `before` is what the editor opened with ticked. A heading ("Sport") is
    chosen while it is ticked and stops when it is unticked: the editor is
    the one screen that holds it. A named subject newly ticked is followed;
    unticking one leaves the follow, which Topics you follow holds.
    """
    chosen = clean_profile_interests(chosen)
    before = tuple(before or ())
    heads = [t for t in interests if t in chosen or t not in before]
    heads += [t for t in chosen if t in topics.TAG_LABELS and t not in heads]
    had = {t.lower() for t in before}
    return (clean_interests(heads),
            clean_topics(list(followed) + [
                t for t in chosen
                if t not in topics.TAG_LABELS and t.lower() not in had]))


#: How many categories one listener may follow on myFAM's "Your categories"
#: (§229). A list to scroll, not a second interest picker; enough for every
#: facet and a dozen subjects under them.
MAX_CATEGORIES = 24


def clean_categories(values: Iterable[str]) -> tuple[str, ...]:
    """The categories this listener follows on myFAM (§229), in their order.

    Each must be one of the eight facets or a node the category tree holds
    now - the same ids `_episode_category` files an episode under, so a
    followed category is always one an episode can be found in. An unknown
    one is refused rather than silently stored: a row that can never hold an
    episode is a control with nothing behind it. Duplicates are dropped, the
    first kept.
    """
    out: list[str] = []
    try:
        tree = topics.category_tree()
    except Exception:  # noqa: BLE001 - category_tree never raises; belt
        tree = None
    for raw in values or ():
        node = (str(raw or "")).strip().lower()
        if not node or node in out:
            continue
        known = node in topics.TAG_LABELS or (
            tree is not None and tree.get(node) is not None)
        if not known:
            raise PreferenceError(f"There is no category called {raw!r}.")
        out.append(node)
    if len(out) > MAX_CATEGORIES:
        raise PreferenceError(
            f"You can follow up to {MAX_CATEGORIES} categories.")
    return tuple(out)


#: The longest any one part of a location may be. A place name, not a
#: sentence: somebody pasting their full postal address has not answered the
#: question, and storing it would put their street on their profile.
MAX_PLACE = 60


def clean_place(value: str) -> str:
    """One part of a location - a city, a region, a country - as typed.

    **Free text, and validated against nothing.** The temptation is a list,
    and the list is the trap `clean_topics` already documents: there is no
    catalogue of the world's towns that is both complete and short enough to
    ship, so a validated field is a field that tells some listeners their home
    does not exist. A country list is a closed vocabulary and would be
    defensible on its own, but "United States" and "USA" and "U.S." are the
    same answer, and a partial validation that accepts one spelling and
    refuses the next is worse than none - it fails in front of the listener
    while looking like a rule.

    Bounded the way every other free-text field here is bounded: whitespace
    collapsed, length capped, empty allowed. Nothing about the feed depends on
    this being spelled any particular way, because the ranking matches on
    *words* and not on an identifier.
    """
    return " ".join(str(value or "").split())[:MAX_PLACE]


@dataclass(frozen=True)
class Location:
    """Where a listener says they are. Three strings and no coordinates.

    **Typed, not sensed.** All three routes to a location work - an IP lookup
    on the server, the browser's geolocation API, CoreLocation on the phone -
    and the typed one is primary because it is the only one that is *stable*
    and *correctable*. An address derived from an IP changes on every train
    journey and a listener's interests do not; a permission prompt in front of
    a product somebody has not heard yet costs more than it buys; and a
    location nobody can see is a guess about where somebody is, which is the
    same argument that put a preview on the avatar crop. An IP lookup is still
    worth having later, as a *suggested default for this field* - shown and
    editable - and never as a silent value.

    No latitude and no longitude, deliberately. Nothing in FAM needs to know
    how far apart two listeners are; what it needs is a word that can appear
    in a headline.
    """

    city: str = ""
    region: str = ""
    country: str = ""

    def __bool__(self) -> bool:
        return bool(self.city or self.region or self.country)

    @property
    def label(self) -> str:
        """How it reads back on a screen. Empty parts simply drop out."""
        return ", ".join(p for p in (self.city, self.region, self.country) if p)

    @property
    def words(self) -> frozenset[str]:
        """The words the ranker may match a live story against.

        **City and region only, and that is the load-bearing part.** A country
        is stored - it disambiguates a Springfield and it is what a
        per-country source would read on the day there is one - and it is far
        too coarse to be a relevance signal. Boosting every story about the
        United States for every listener in the United States is not
        personalisation, it is a different global sort order wearing
        personalisation's name, and the page already has two rails for what
        everybody is playing.

        Filtered through the same stopwords and minimum length
        `topics.familiar_words` uses, so "New York" contributes `york` and not
        `new` - a listener whose city made every tile with the word "new" in
        it look local would have a worse feed than one with no location at
        all.
        """
        out = set()
        for part in (self.city, self.region):
            for word in re.findall(r"[a-z0-9]+", part.lower()):
                if (len(word) >= topics.FAMILIAR_MIN_WORD
                        and word not in topics.FAMILIAR_STOPWORDS):
                    out.add(word)
        return frozenset(out)

    def as_dict(self) -> dict:
        return {"city": self.city, "region": self.region,
                "country": self.country, "label": self.label}


def clean_language(code: str) -> str:
    lang = (code or "").strip().lower()
    if not lang:
        return DEFAULT_LANGUAGE
    if lang not in LANGUAGE_CODES:
        raise PreferenceError(f"{code!r} is not a language this app offers.")
    return lang


@dataclass(frozen=True)
class Preferences:
    """One listener's declared settings. Absent rows read as the defaults."""

    user_id: str
    interests: tuple[str, ...] = ()
    #: Interests this listener has chosen **not** to show on their profile.
    #:
    #: Stored as the hidden set rather than the shared one, and that is the
    #: decision worth writing down. Somebody's interests are the least private
    #: thing here and the whole premise of the social surfaces, so the honest
    #: default is that they are on their profile - and an empty column then
    #: means "all of them", which is what every existing row already says.
    #: Storing the *shared* set would default to nothing shared, so every
    #: profile in the app would show an empty pill row that reads as broken
    #: until each listener went and opted in one at a time.
    hidden_interests: tuple[str, ...] = ()
    #: The named subjects chosen from the catalogue, plus anything typed there
    #: that was not on it. Distinct from `interests`, which is the eight-facet
    #: ranking vocabulary: an interest is what the *ranker* scores, a topic is
    #: what a *listener* recognises, and the catalogue exists precisely so the
    #: second can be seventy-odd entries without widening the first by a word.
    #:
    #: Stored at all because they were not, and that was the bug: adding one
    #: wrote a `pick` event into the append-only log and kept no list, so the
    #: choice taught the ranker something and there was nothing to *show*
    #: anybody afterwards, nothing to remove, and nothing for a wheel that is
    #: meant to be a reflection of what somebody chose to draw from.
    topics: tuple[str, ...] = ()
    #: The interests this listener chose in Edit profile, at most twelve, in
    #: the order chosen; the profile draws the first five (§1055).
    #:
    #: Empty means the profile picks its own - the top few by what they
    #: actually listen to, recomputed on every read - which is the default
    #: and the state every row written before this column existed is in.
    #: See `clean_profile_interests`.
    profile_interests: tuple[str, ...] = ()
    language: str = DEFAULT_LANGUAGE
    #: Where they say they are. Three columns rather than one, because "just
    #: city, state and country" is what was asked for and because the ranker
    #: uses two of the three differently from the third - see `Location.words`.
    #:
    #: It is **never** allowed near an episode. A listener's location on
    #: `EpisodePlan` would land in `pipeline.key_for`, and at that moment every
    #: listener has their own script cache, the shared-cost design the whole
    #: app rests on is gone, and *nothing fails* - the app keeps working and
    #: quietly costs several times more. The way location reaches an episode
    #: is by changing which question gets offered, so the episode written for
    #: that question is still shared with everybody else who asks it.
    location: Location = Location()
    weekly_recap: bool = True
    #: The Sunday of the week whose recap they have already been shown.
    recap_week: str = ""
    intro_done: bool = False
    #: Whether the player's menu may name this listener as the one who
    #: searched an episode (§190). Off unless they turn it on: what somebody
    #: searched is theirs (`op-friend-profile`), and this is the one place it
    #: is shown to anybody else, by their choice.
    searches_public: bool = False
    #: The categories followed on myFAM's "Your categories" (§229): facet
    #: ids and category-tree nodes, in the order they were added. A list to
    #: browse today's episodes by, never a taste signal - following one
    #: writes no event and moves no ranking (`clean_categories`).
    categories: tuple[str, ...] = ()
    #: Private search left on (10.16 packet, §285): every search and Go
    #: Deeper this listener starts is private (§282) until they turn it off,
    #: from Settings or the bubble on searchFAM - one switch, two places.
    private_search: bool = False
    #: The first run's tour finished or skipped (§594): either way it is not
    #: offered again by itself. Settings starts it over on request.
    tour_done: bool = False
    #: Private mode (§638): nothing this listener plays or searches is shown
    #: to anybody else - no face on a friend's card, no place on the friends
    #: rail, never named as a searcher whatever `searches_public` says. What
    #: they vibe still reaches the people who follow them, because a vibe is
    #: the act of showing somebody an episode. Off unless they turn it on.
    private_mode: bool = False
    #: Follows that are a shared nickname and were asked about (§1032):
    #: each is asked once, whatever the answer.
    teams_asked: tuple[str, ...] = ()

    @property
    def public_interests(self) -> tuple[str, ...]:
        """What another listener may see. Derived, so the two cannot disagree."""
        hidden = set(self.hidden_interests)
        return tuple(t for t in self.interests if t not in hidden)

    def as_dict(self) -> dict:
        return {
            "interests": list(self.interests),
            "hidden_interests": list(self.hidden_interests),
            "public_interests": list(self.public_interests),
            "topics": list(self.topics),
            "profile_interests": list(self.profile_interests),
            "language": self.language,
            "location": self.location.as_dict(),
            "weekly_recap": self.weekly_recap,
            "recap_week": self.recap_week,
            "intro_done": self.intro_done,
            "searches_public": self.searches_public,
            "categories": list(self.categories),
            "private_search": self.private_search,
            "tour_done": self.tour_done,
            "private_mode": self.private_mode,
        }


class PreferenceStore:
    """One row per listener. Small, boring, and read on nearly every screen."""

    def __init__(self, path: str | None = None) -> None:
        self.path = data_path("PREFS_DB", "preferences.db", path)
        self._local = threading.local()
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS preferences (
                       user_id      TEXT PRIMARY KEY,
                       interests    TEXT NOT NULL DEFAULT '',
                       language     TEXT NOT NULL DEFAULT 'en',
                       weekly_recap INTEGER NOT NULL DEFAULT 1,
                       recap_week   TEXT NOT NULL DEFAULT '',
                       intro_done   INTEGER NOT NULL DEFAULT 0,
                       updated      REAL NOT NULL
                   )"""
            )
            # Added after the table shipped, so an existing row is widened
            # rather than recreated. Empty means "none hidden", which is what
            # every row written before this already meant.
            try:
                conn.execute("ALTER TABLE preferences ADD COLUMN"
                             " hidden_interests TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                pass  # already there
            # Added later again, same treatment. Empty means "none chosen",
            # which is what every row written before this already meant: the
            # catalogue kept no list at all, only `pick` events in the log.
            #
            # Newline-separated rather than comma, unlike the columns above:
            # those hold facet slugs from a fixed vocabulary, and this holds
            # whatever somebody typed - which may perfectly reasonably contain
            # a comma ("rocketry, but the engines"). A separator a value can
            # contain is a value that silently becomes two.
            try:
                conn.execute("ALTER TABLE preferences ADD COLUMN"
                             " topics TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                pass  # already there
            # And again. Newline-separated for the same reason `topics` is:
            # it holds the same two kinds of value, one of which is free
            # text. Empty means "choose for me", which is what every row
            # written before this column existed already meant - there was
            # nothing to pin with.
            try:
                conn.execute("ALTER TABLE preferences ADD COLUMN"
                             " profile_interests TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                pass  # already there
            # And again, three at a time. Three columns rather than one
            # "Cincinnati, Ohio, United States" string, because the ranker
            # reads city and region and deliberately ignores country, and
            # splitting a stored string back apart on a comma is a parser
            # waiting to meet a place whose name contains one.
            for ddl in (
                "ALTER TABLE preferences ADD COLUMN city TEXT NOT NULL DEFAULT ''",
                "ALTER TABLE preferences ADD COLUMN region TEXT NOT NULL DEFAULT ''",
                "ALTER TABLE preferences ADD COLUMN country TEXT NOT NULL DEFAULT ''",
            ):
                try:
                    conn.execute(ddl)
                except sqlite3.OperationalError:
                    pass  # already there
            # §190: off for every row written before it, which is the default.
            try:
                conn.execute("ALTER TABLE preferences ADD COLUMN"
                             " searches_public INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass  # already there
            # §229: newline-separated like `topics`; a grown node's id is a
            # phrase. Empty means none followed, which every older row means.
            try:
                conn.execute("ALTER TABLE preferences ADD COLUMN"
                             " categories TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                pass  # already there
            # §285: off for every older row - one search at a time, as §282.
            try:
                conn.execute("ALTER TABLE preferences ADD COLUMN"
                             " private_search INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass  # already there
            # §594: not taken, for every older row - and so an account made
            # before the tour existed is offered it once (§595).
            try:
                conn.execute("ALTER TABLE preferences ADD COLUMN"
                             " tour_done INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass  # already there
            # §1032: nothing asked yet, for every older row.
            try:
                conn.execute("ALTER TABLE preferences ADD COLUMN"
                             " teams_asked TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                pass  # already there
            # §638: off for every older row - nobody is made private for them.
            try:
                conn.execute("ALTER TABLE preferences ADD COLUMN"
                             " private_mode INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass  # already there

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = store_db.connect(self.path, timeout=5.0, isolation_level=None)
            store_db.use_wal(conn)
            self._local.conn = conn
        return conn

    def topic_counts(self, least: int = 3, limit: int = 8, name=None,
                     exclude=()) -> list:
        """The topics most followed across listeners, as [(label, count)],
        each followed by at least `least` - so no one person's choice is
        ever shown as "popular" (§735, the first run's picker). Nobody in
        private mode is counted (rule `private-mode`). Case-folded when
        counting; the most common spelling is the label. Never raises."""
        try:
            rows = self._conn().execute(
                "SELECT topics, user_id FROM preferences WHERE topics != ''"
                " AND private_mode = 0").fetchall()
        except Exception:
            log.exception("could not count topics")
            return []
        counts: dict = {}
        spellings: dict = {}
        left_out = set(exclude or ())  # §852: a table demo's accounts are nobody
        for text, owner in rows:
            if owner in left_out:
                continue
            # `name` turns a stored topic into what is shown, or "" to leave
            # it out (a catalogue id is its label; a typed topic is dropped).
            labels = {t.strip() for t in (text or "").split("\n") if t.strip()}
            if name is not None:
                labels = {name(t) for t in labels} - {""}
            for label in labels:
                key = label.lower()
                counts[key] = counts.get(key, 0) + 1
                spellings.setdefault(key, {})
                spellings[key][label] = spellings[key].get(label, 0) + 1
        ranked = sorted((k for k, n in counts.items() if n >= least),
                        key=lambda k: (-counts[k], k))[:limit]
        return [(max(spellings[k], key=spellings[k].get), counts[k]) for k in ranked]

    def get(self, user_id: str) -> Preferences:
        """This listener's settings, or the defaults. Never raises."""
        if not user_id:
            return Preferences("")
        try:
            row = self._conn().execute(
                "SELECT interests, language, weekly_recap, recap_week,"
                " intro_done, hidden_interests, topics, profile_interests,"
                " city, region, country, searches_public, categories,"
                " private_search, tour_done, private_mode, teams_asked"
                " FROM preferences WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        except Exception:
            # A settings read must never be what stops an episode playing.
            log.exception("could not read preferences")
            return Preferences(user_id)
        if row is None:
            return Preferences(user_id)
        return Preferences(
            user_id=user_id,
            interests=tuple(t for t in row[0].split(",") if t),
            language=row[1] or DEFAULT_LANGUAGE,
            weekly_recap=bool(row[2]),
            recap_week=row[3] or "",
            intro_done=bool(row[4]),
            hidden_interests=tuple(t for t in (row[5] or "").split(",") if t),
            topics=tuple(t for t in (row[6] or "").split("\n") if t),
            profile_interests=tuple(
                t for t in (row[7] or "").split("\n") if t),
            location=Location(row[8] or "", row[9] or "", row[10] or ""),
            searches_public=bool(row[11]),
            categories=tuple(t for t in (row[12] or "").split("\n") if t),
            private_search=bool(row[13]),
            tour_done=bool(row[14]),
            private_mode=bool(row[15]),
            teams_asked=tuple(t for t in (row[16] or "").split("\n") if t),
        )

    def all_categories(self, limit: int = 50000) -> dict:
        """{user_id: followed categories} for everybody following any - for
        the tree's migration (§827), which moves each follow to its new
        node. Bounded; {} when unreadable."""
        try:
            rows = self._conn().execute(
                "SELECT user_id, categories FROM preferences"
                " WHERE categories != '' LIMIT ?", (int(limit),)).fetchall()
        except Exception:
            log.exception("could not read followed categories")
            return {}
        return {r[0]: tuple(t for t in (r[1] or "").split("\n") if t)
                for r in rows}

    def set_categories_raw(self, user_id: str, categories: Iterable[str]) -> bool:
        """Write one listener's followed categories as given, in order, with
        no event and no check against the tree (§827: the migration has
        already mapped them). False when nothing was written."""
        values = "\n".join(c for c in categories if c)
        try:
            cur = self._conn().execute(
                "UPDATE preferences SET categories = ? WHERE user_id = ?",
                (values, user_id))
            return bool(cur.rowcount)
        except Exception:
            log.exception("could not write followed categories")
            return False

    def all_followed(self, limit: int = 50000) -> list:
        """`[(user_id, interests, topics)]` for everybody who chose anything
        - for the watcher (§706), which looks for news about every followed
        subject once, whoever follows it. Bounded; never raises."""
        try:
            rows = self._conn().execute(
                "SELECT user_id, interests, topics FROM preferences"
                " WHERE interests != '' OR topics != '' LIMIT ?",
                (int(limit),)).fetchall()
        except Exception:
            log.exception("could not read every listener's topics")
            return []
        return [(r[0], tuple(t for t in (r[1] or "").split(",") if t),
                 tuple(t for t in (r[2] or "").split("\n") if t))
                for r in rows]

    def private_among(self, user_ids: Iterable[str]) -> set[str]:
        """Which of these listeners are in private mode (§638), in one read.

        For the places that draw many people at once - a circle, the faces
        on a page of cards. **Fails closed**: if the store cannot be read,
        everybody asked about counts as private, because the mistake to
        avoid is showing somebody's listening after they said not to.
        """
        ids = [u for u in dict.fromkeys(user_ids) if u]
        if not ids:
            return set()
        found: set[str] = set()
        try:
            for start in range(0, len(ids), 400):
                part = ids[start:start + 400]
                marks = ",".join("?" * len(part))
                found.update(r[0] for r in self._conn().execute(
                    "SELECT user_id FROM preferences"
                    f" WHERE private_mode = 1 AND user_id IN ({marks})",
                    part).fetchall())
        except Exception:
            log.exception("could not read who is in private mode")
            return set(ids)
        return found

    def save(
        self,
        user_id: str,
        interests: Optional[Iterable[str]] = None,
        hidden_interests: Optional[Iterable[str]] = None,
        topics: Optional[Iterable[str]] = None,
        profile_interests: Optional[Iterable[str]] = None,
        language: Optional[str] = None,
        city: Optional[str] = None,
        region: Optional[str] = None,
        country: Optional[str] = None,
        weekly_recap: Optional[bool] = None,
        intro_done: Optional[bool] = None,
        recap_week: Optional[str] = None,
        searches_public: Optional[bool] = None,
        categories: Optional[Iterable[str]] = None,
        private_search: Optional[bool] = None,
        tour_done: Optional[bool] = None,
        private_mode: Optional[bool] = None,
        teams_asked: Optional[Iterable[str]] = None,
        at: float = 0.0,
    ) -> Preferences:
        """Write only the fields given. Raises PreferenceError on a bad value.

        Partial by design: the intro saves interests on one page and the
        language on the next, and the recap popup writes one flag from a screen
        that knows nothing about either.
        """
        if not user_id:
            raise PreferenceError("There is no listener to save this for.")
        current = self.get(user_id)
        if topics is not None and profile_interests is None:
            # What is unfollowed is no longer one of their interests (§1055):
            # a ticked interest steers Made for you, so one that stopped
            # steering may not stay ticked.
            kept = {t.lower() for t in clean_topics(topics)}
            gone = {t.lower() for t in current.topics} - kept
            profile_interests = [t for t in current.profile_interests
                                 if t.lower() not in gone]
        merged = Preferences(
            user_id=user_id,
            interests=(clean_interests(interests) if interests is not None
                       else current.interests),
            hidden_interests=(clean_interests(hidden_interests)
                              if hidden_interests is not None
                              else current.hidden_interests),
            topics=(clean_topics(topics) if topics is not None
                    else current.topics),
            profile_interests=(clean_profile_interests(profile_interests)
                               if profile_interests is not None
                               else current.profile_interests),
            language=(clean_language(language) if language is not None
                      else current.language),
            # Each part merged on its own, so the Edit profile screen can send
            # a corrected city without having to resend a country that has not
            # changed. Three `Optional`s rather than one `Location`, because a
            # partial write is what every other field here already supports
            # and an all-or-nothing location would be the one exception.
            location=Location(
                clean_place(city) if city is not None else current.location.city,
                clean_place(region) if region is not None else current.location.region,
                clean_place(country) if country is not None
                else current.location.country),
            weekly_recap=(bool(weekly_recap) if weekly_recap is not None
                          else current.weekly_recap),
            recap_week=(recap_week if recap_week is not None else current.recap_week),
            intro_done=(bool(intro_done) if intro_done is not None
                        else current.intro_done),
            searches_public=(bool(searches_public) if searches_public is not None
                             else current.searches_public),
            categories=(clean_categories(categories) if categories is not None
                        else current.categories),
            private_search=(bool(private_search) if private_search is not None
                            else current.private_search),
            tour_done=(bool(tour_done) if tour_done is not None
                       else current.tour_done),
            private_mode=(bool(private_mode) if private_mode is not None
                          else current.private_mode),
            # Added to, never replaced: what was asked stays asked.
            teams_asked=(clean_topics((*current.teams_asked, *teams_asked))
                         if teams_asked is not None else current.teams_asked),
        )
        self._conn().execute(
            """INSERT INTO preferences
                   (user_id, interests, language, weekly_recap, recap_week,
                    intro_done, updated, hidden_interests, topics,
                    profile_interests, city, region, country, searches_public,
                    categories, private_search, tour_done, private_mode,
                    teams_asked)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET
                   interests        = excluded.interests,
                   hidden_interests = excluded.hidden_interests,
                   topics       = excluded.topics,
                   profile_interests = excluded.profile_interests,
                   language     = excluded.language,
                   weekly_recap = excluded.weekly_recap,
                   recap_week   = excluded.recap_week,
                   intro_done   = excluded.intro_done,
                   city         = excluded.city,
                   region       = excluded.region,
                   country      = excluded.country,
                   searches_public = excluded.searches_public,
                   categories   = excluded.categories,
                   private_search = excluded.private_search,
                   tour_done    = excluded.tour_done,
                   private_mode = excluded.private_mode,
                   teams_asked  = excluded.teams_asked,
                   updated      = excluded.updated""",
            (user_id, ",".join(merged.interests), merged.language,
             int(merged.weekly_recap), merged.recap_week, int(merged.intro_done),
             at or time.time(), ",".join(merged.hidden_interests),
             "\n".join(merged.topics),
             "\n".join(merged.profile_interests),
             merged.location.city, merged.location.region,
             merged.location.country, int(merged.searches_public),
             "\n".join(merged.categories), int(merged.private_search),
             int(merged.tour_done), int(merged.private_mode),
             "\n".join(merged.teams_asked)),
        )
        return merged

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
        for table in ('preferences',):
            try:
                cur = self._conn().execute(
                    f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
                removed += cur.rowcount or 0
            except Exception:
                log.exception("could not erase %s for %r", table, user_id)
        return removed
