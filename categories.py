"""The category tree: a vocabulary that grows itself.

## The ceiling this removes

`topics.py` has always reasoned in a **hand-written** vocabulary: eight
facets, twenty-nine subtags under them, and a keyword list per entry written
by somebody. That is two levels deep and thirty-seven words wide, and every
one of them had to be typed into a Python file.

It is also demonstrably the binding constraint rather than the scoring. Three
separate mechanisms exist in `topics.py` purely to work around things the
vocabulary cannot say:

* `SUBTAG_WEIGHT`, because matching `sports` and matching `sports-drama`
  counted the same;
* `BROAD_MATCH_PENALTY`, because there is no `nfl` tag and no
  `college-football` tag - both are `sports`, and no weighting distinguishes
  them; and
* `familiar_words`, which reads a listener's own searches precisely because
  *the tags cannot express what they were interested in*.

The third one is the tell. When the fix for "recommend me better" is to stop
using the vocabulary and read the raw text instead, the vocabulary is what
needs fixing.

## What this holds

One table, and it is a **tree with no depth limit**:

    categories(id, label, parent_id, depth, source, first_seen, last_seen,
               uses, listeners, degraded)

`sports -> american football -> nfl -> cincinnati bengals` is four levels and
nothing here cares that it is four rather than two. A node's `depth` is its
parent's plus one, computed when it is minted, and `topics._affinity` reads it
directly: a deeper match is a more specific claim about an episode and is
worth more. `SUBTAG_WEIGHT` becomes the special case of that at depth 1.

## Where the nodes come from

**Nothing is typed into this file.** Three sources, all of them things the app
already collects:

* **What people searched for.** `events.text` for every behavioural kind,
  which is the only record in FAM of what somebody was interested in rather
  than which of eight headings it lived under.
* **What the live story pool is about.** A story already has a resolved
  subject, composed once per refresh window for the whole deployment.
* **What listeners typed into the interests catalogue.** `preferences.topics`
  holds free text precisely because seventy-three strings somebody wrote down
  is not the set of things a person can be interested in.

A phrase becomes a node when `MIN_LISTENERS` different people have used it, or
when it arrives from a story (which is already a statement that a subject is
being widely reported). That threshold is the whole of the spam control: one
person with an unusual interest gets it served by `familiar_words` and does
not get to add a word to everybody's vocabulary.

## How a node gets a parent

Two paths, and the keyless one always runs first, so this layer can add
resolution and **can never subtract availability** - the rule
`episode_intelligence` is built on.

* **Keyless.** A phrase's parent is the facet its own sightings were tagged
  with most often - "cincinnati bengals" turns up in queries tagged `sports`,
  so it lands under `sports`. Then containment deepens it: a phrase whose
  words are a strict superset of an existing node's, under the same facet, is
  that node's child. `bengals` before `cincinnati bengals` gives
  `sports -> bengals -> cincinnati bengals`.
* **With a model.** One call per sweep, for the whole deployment, batching
  every new phrase at once - the same economics `stories.py` runs on. It
  returns a *path* rather than a parent, so the levels nobody typed
  ("American Football", "NFL") are minted as intermediate nodes. This is the
  only way those exist, because no amount of reading what people typed
  invents a level nobody wrote.

Either way `degraded` records which answered, for the same reason
`Brief.degraded` does: a layer that quietly stopped working looks identical
from outside to one that is working.

## Two rules that are load-bearing

**Nothing here may call a model on a read path.** Minting happens in the
background sweep that already exists for stories; `match()` is a word-set
intersection against an in-process index and is the only thing the feed ever
calls.

**A node never rewrites history.** Events keep the tags they were written
with. What a new node *does* change is how those events are read: `taste`
re-matches an event's own text against the current tree, so a listener's
existing history becomes legible in the new vocabulary the moment it exists.
That asymmetry is deliberate - the stored tags are what the ranker believed
at the time and are worth keeping, and the text is what the listener actually
said and is worth re-reading.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3

import db as store_db
import threading
import time
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Optional

from paths import data_path

log = logging.getLogger(__name__)

#: How many different listeners have to have used a phrase before it becomes
#: part of everybody's vocabulary.
#:
#: Three, and the number is doing real work: one is anybody's passing
#: curiosity and two is a coincidence between two people. Below this a
#: listener's own interest is still served - `familiar_words` reads their raw
#: searches, which is exactly the mechanism for something only they care
#: about - it simply does not get to widen the ranking vocabulary for
#: everyone else.
MIN_LISTENERS = 3

#: How many *differently worded* questions a phrase has to turn up in.
#:
#: The listener threshold alone is not enough, and the first tree built
#: without this said so loudly: eight seeded queries produced thirty-nine
#: nodes, of which "reserve interest rate", "league title" and "rate decision"
#: were typical. Every sub-span of a phrase is seen by exactly the people who
#: saw the phrase, so a four-word run clears a listener threshold ten times
#: over and mints ten nodes, nine of them fragments.
#:
#: What separates a subject from a fragment is that people ask about a subject
#: in more than one way. "federal reserve" turns up in "what the fed said
#: about inflation" and "the federal reserve rate decision"; "reserve interest
#: rate" turns up only inside one phrasing, because it is a piece of a
#: sentence rather than a thing anybody is interested in.
#:
#: Two, not more: this is meant to catch a fragment, not to make a subject
#: prove itself. A phrase with three different listeners and two different
#: phrasings behind it is a subject.
MIN_TEXTS = 2

#: The most nodes the tree may hold. A vocabulary with no ceiling on the
#: *number of subjects* still needs a ceiling on the size of the file, and
#: this is high enough that nothing an honest deployment produces meets it.
#: When it is reached the least-used nodes are the ones that stop being
#: refreshed - see `prune`.
MAX_NODES = 4000

#: The most new nodes one sweep may mint. Not a cost control - minting is a
#: fraction of one model call - but a blast radius: a bad extraction run that
#: promoted two thousand phrases at once would be very hard to undo, and this
#: turns it into something that shows up in a report first.
MAX_NEW_PER_SWEEP = 40

#: How long a node survives with nothing matching it. A subject that stopped
#: being talked about should stop taking up room in the vocabulary, and the
#: clock is `last_seen` rather than membership - the §103 rule, that an
#: eviction which forgets is a creation.
NODE_TTL = 180 * 86400

#: The longest a phrase may be, in words. A subject, never a sentence: past
#: this an n-gram is a fragment of a question rather than a thing anybody is
#: interested in.
MAX_PHRASE_WORDS = 4

#: The shortest a word has to be to appear in a phrase.
MIN_WORD = 3

#: How often the growth sweep may run. A module constant rather than a
#: setting, deliberately: a vocabulary is not something a deployment needs to
#: tune the cadence of, and every env var is a line in four files and one more
#: thing that can be set two ways. Two hours since §157, at the owner's
#: direction (it was one): still far faster than the vocabulary actually
#: moves - `MIN_LISTENERS` different people have to have used a phrase before
#: anything changes - and it matches the news sources' clock (§156), which are
#: the pool's slowest-changing subjects. Twelve model calls a day at the very
#: most, for the whole deployment.
SWEEP_INTERVAL = 7200.0

#: How many different episodes a writer's category has to have been given
#: on, unplaced, before the sweep mints it (§235). Two, at the owner's
#: direction: one episode is one writer's choice of words, and two
#: different questions the writer filed under the same words the tree does
#: not hold is a subject the tree is missing - the writer has read the
#: research, which three listeners typing a phrase never have.
WRITER_MIN_EPISODES = 2

#: §751, at the owner's direction (the picture audit: ten of twenty-five
#: probe categories had no node, and an episode filed nowhere wears no
#: picture of its own): a **confident** writer's category is minted after
#: one episode. Confident is two or more words *and* a facet its question
#: itself points at (`facet_hint`, not the keyword map's fallback), so the
#: sweep knows where it goes. A lone word still waits for
#: `WRITER_MIN_EPISODES` - the shape most of §599's junk took.
WRITER_MIN_EPISODES_CONFIDENT = 1

#: How long the categorisation audit keeps a row (§209). Long enough to
#: compare a month of writing before and after a change; it is a log, not
#: a store anything ranks on.
AUDIT_DAYS = 30

#: When the last sweep started, in this process. In memory like
#: `stories._LAST_SWEPT`, and for the same reason: a second worker sweeping an
#: hour later costs one extra model call and mints nothing new, because `mint`
#: is idempotent on the phrase.
_LAST_SWEEP = 0.0


def is_stale(now: Optional[float] = None) -> bool:
    """Whether the vocabulary is due a look. Cheap, and safe to ask often."""
    now = time.time() if now is None else now
    return now - _LAST_SWEEP >= SWEEP_INTERVAL


def reset_sweep() -> None:
    """Forget when the last sweep ran. For tests."""
    global _LAST_SWEEP
    _LAST_SWEEP = 0.0


#: Where a node came from, for the report and for nothing else.
SOURCE_SEARCH = "search"
SOURCE_STORY = "story"
SOURCE_INTEREST = "interest"
SOURCE_MODEL = "model"
#: A node that was here before anybody searched for anything. See
#: `category_seed.py` and `apply_seed` below - and note that it is read for
#: more than the report, which is the one thing the line above says sources
#: are not for: `prune` exempts it. A seeded node is a declared scaffold
#: rather than an observation that has gone quiet.
SOURCE_SEED = "seed"
#: A category the writer named on two or more episodes that the tree could
#: not place (§235, `writer_subjects`).
SOURCE_WRITER = "writer"
#: A node the owner added by hand, through the tree's review round trip
#: (`category_review`, PROBLEMS.md §585). Never pruned.
SOURCE_OWNER = "owner"

#: The owner's decisions about the tree (§585), by kind. `removed` is a
#: phrase nothing may mint again (sweep, writer, seed alike); `merged` is a
#: removal whose phrase now reads as another node; `placed` is a node the
#: placer may not move; `added` marks the owner's own node.
OWNER_ACTIONS = ("added", "placed", "removed", "merged")

#: The sources a phrase the placer declined (§599) may not come back from:
#: what three listeners typed, and the levels a model names. A live story's
#: subject, the writer's words, the seed and the owner are judged elsewhere
#: and are never declined.
DECLINABLE = (SOURCE_SEARCH, SOURCE_MODEL)

#: The gate's own row: when it first existed here (§779). Never a phrase -
#: `normalise` cannot produce a '#'.
GATE_EPOCH = "#epoch"

_WORD = re.compile(r"[a-z0-9]+")

#: What an unknown node's word set reads as. Never a subset of anything real,
#: so a node that vanished between two reads simply does not match rather than
#: matching everything - the safe direction for a torn read.
_NO_WORDS = frozenset({"\x00"})


def _facet_slugs() -> frozenset[str]:
    """The eight pickable facets. Lazily, for the import-order reason above."""
    import topics
    return frozenset(topics.TAG_LABELS)


def _reserved_slugs() -> frozenset[str]:
    """Every name the hand-written vocabulary already uses.

    Wider than the facets, and the difference was found in the first real
    tree: `chips` is a *subtag* slug, and it is also a phrase six listeners
    typed. Minting it would put two entries under one key in the profile
    `taste` builds - the subtag's, scored by `tags_for_text`, and the
    category's, scored by the tree - and an episode about chips would then
    count as two different things being relevant to somebody.

    Normalised, because a subtag slug is hyphenated (`sports-drama`) and a
    phrase never is: `normalise` turns the first into "sports drama", which is
    exactly the phrase that would collide with it.
    """
    import topics
    return frozenset(normalise(tag) for tag in topics.TAG_WORDS)


def _never_alone() -> frozenset[str]:
    """`category_seed.NEVER_ALONE`: words never a node on their own."""
    import category_seed
    return category_seed.NEVER_ALONE


_SEED_PHRASES: frozenset[str] = frozenset()


CONTEXT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "category_context.json")
_CONTEXT: Optional[dict] = None


def _context_cues() -> dict[str, tuple[tuple[str, ...], ...]]:
    """`category_context.json` read once: node -> its cue phrases, each as
    the folded words a text must hold in order (§834). {} if unreadable -
    a missing file gates nothing, the answer before it existed."""
    global _CONTEXT
    if _CONTEXT is None:
        out: dict[str, tuple[tuple[str, ...], ...]] = {}
        try:
            with open(CONTEXT_PATH, encoding="utf-8") as f:
                data = json.load(f)
            for group in (data.get("groups") or {}).values():
                cues = tuple(tuple(normalise(c).split()) for c in group.get("cues") or ()
                             if normalise(c))
                for node_id in group.get("nodes") or ():
                    node_id = normalise(node_id)
                    out[node_id] = tuple(dict.fromkeys(out.get(node_id, ()) + cues))
        except Exception:  # noqa: BLE001 - nothing gated is the old answer
            log.exception("could not read %s", CONTEXT_PATH)
        _CONTEXT = out
    return _CONTEXT


def _seed_phrases() -> frozenset[str]:
    """Every phrase the seed writes, normalised; read once."""
    global _SEED_PHRASES
    if not _SEED_PHRASES:
        _SEED_PHRASES = frozenset(normalise(row[0]) for row in _seed_rows())
    return _SEED_PHRASES


def _shared_nicknames() -> frozenset[str]:
    """`category_seed.shared_nicknames`: a nickname two teams share."""
    import category_seed
    try:
        return category_seed.shared_nicknames()
    except Exception:  # noqa: BLE001 - nothing silenced is the old answer
        log.exception("could not read the shared team nicknames")
        return frozenset()


def _silenced(phrase: str, source: str) -> bool:
    """Whether a node is left out of the tree (§511, §513): holding a
    `NEVER_ALONE` word anywhere in its phrase, or (§895) being nothing but
    a nickname several teams share ("tigers", "hornets" - its city or
    school with it is a team, and stays), and not the seed's own - by
    source or by name, since a phrase grown before the seed named it keeps
    its grown source."""
    if (not frozenset(phrase.split()) & _never_alone()
            and phrase not in _shared_nicknames()):
        return False
    # The owner's own phrases (§585) are theirs, like the seed's.
    return source not in (SOURCE_SEED, SOURCE_OWNER) and phrase not in _seed_phrases()


def _one_teams_nickname(phrase: str, target: str) -> bool:
    """Whether an alias would make a nickname several teams share stand for
    one of them (§1017): "bears" for `chicago bears`. Whoever loaded it - the
    owner's reviewed table held 66, and "California Golden Bears" wore the
    Chicago Bears' picture. "magic" for `hobbies games` is not one."""
    return target.endswith(" " + phrase) and phrase in _shared_nicknames()


def _school_spans(words: tuple) -> list:
    """`college_conferences.school_spans`; nothing found is the old answer."""
    try:
        import college_conferences
        return college_conferences.school_spans(words)
    except Exception:  # noqa: BLE001
        log.exception("could not read the schools in a text")
        return []


def _school_nodes(nodes: dict, aliases: dict) -> dict[str, str]:
    """`{school: node}` for every school the tree holds as its own node,
    under any of its names ("California Golden Bears" is `cal golden bears`)."""
    try:
        import college_conferences as cc

        out = {}
        for full, school in cc.mascots().items():
            name = normalise(full)
            node = name if name in nodes else aliases.get(name, "")
            if node:
                out[school] = node
        return out
    except Exception:  # noqa: BLE001 - `college sports` is still the answer
        log.exception("could not read the schools the tree holds")
        return {}


#: The heading a school named in full is under when it has no node (§1017).
SCHOOLS_UNDER = "college sports"


#: Letters NFKD does not take apart (§834): "Ørsted" is `orsted`, never `rsted`.
_FOLD_LETTERS = str.maketrans({
    "\u00f8": "o", "\u00d8": "O", "\u00e6": "ae", "\u00c6": "AE", "\u0153": "oe",
    "\u0152": "OE", "\u00df": "ss", "\u0142": "l", "\u0141": "L", "\u0111": "d",
    "\u0110": "D", "\u00f0": "d", "\u00fe": "th", "\u0131": "i"})
#: A "+" closing a word is said "plus" (§834): "Disney+", "Apple TV+".
_PLUS = re.compile(r"(?<=[A-Za-z0-9])\+")


def fold(text: str) -> str:
    """A text as the tree reads it before splitting it into words (§834):
    accents taken off ("Atlético" is "Atletico", "Ørsted" "Orsted") and a
    "+" closing a word read as "plus" ("Disney+" is "Disney plus"). Case
    and punctuation are kept - `match` reads a short name's case. An ASCII
    text without "+" is returned as it is, which is nearly every text."""
    text = str(text or "")
    if not text.isascii():
        text = unicodedata.normalize("NFKD", text.translate(_FOLD_LETTERS))
        text = "".join(c for c in text if not unicodedata.combining(c))
    return _PLUS.sub(" plus ", text) if "+" in text else text


def normalise(phrase: str) -> str:
    """One phrase, as the tree stores it: lower case, words only, collapsed.

    Deliberately the same crudeness `topics.tags_for_text` has. No stemming,
    no lemmatisation, no embedding. What that buys is that matching is a set
    operation plus, for a multi-word node, one scan for the phrase in order
    (§209), and costs microseconds on a browse path, which is the constraint
    everything here is written under.
    """
    return " ".join(_WORD.findall(fold(phrase).lower()))


def label_spellings(label: str) -> frozenset[str]:
    """The node phrases a display name is a spelling of (§827, §834).

    The plain one first - apostrophes dropped, then `normalise` ("McDonald's"
    is `mcdonalds`, "S&P 500" is `s p 500`). §834 adds two more, so a label
    may carry what `normalise` cannot read: accents folded ("Timothée
    Chalamet" is `timothee chalamet`, "Atlético Madrid" `atletico madrid`)
    and "+" read as "plus" ("Disney+" is `disney plus`) - both now in
    `fold`, so `normalise` reads them - or dropped ("Disney+" for `disney`)."""
    plain = str(label or "").replace("'", "").replace("\u2019", "")
    return frozenset(normalise(text) for text in (plain, plain.replace("+", " ")))


def words_of(text: str) -> frozenset[str]:
    """The words of a text that can take part in a phrase."""
    return frozenset(w for w in _WORD.findall(fold(text).lower())
                     if len(w) >= MIN_WORD and not w.isdigit())


def _sequences(text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The text's words in order, twice: every word, and only the words that
    can take part in a phrase (`words_of`'s rule). A node's words are looked
    for as a run in either (§209), so "Carolina's Hurricanes" is a run of
    `carolina hurricanes` once the stray "s" is gone."""
    every = tuple(_WORD.findall(fold(text).lower()))
    usable = tuple(w for w in every if len(w) >= MIN_WORD and not w.isdigit())
    return every, usable


def _runs_in(phrase: tuple[str, ...], sequence: tuple[str, ...]) -> bool:
    """Whether `phrase` appears in `sequence` as consecutive words, in order."""
    size = len(phrase)
    if not size or size > len(sequence):
        return False
    first = phrase[0]
    for i in range(len(sequence) - size + 1):
        if sequence[i] == first and sequence[i:i + size] == phrase:
            return True
    return False


def _only_in_schools(phrase: tuple[str, ...], every: tuple[str, ...],
                     spans: list) -> bool:
    """Whether every place `phrase` stands in the text is inside a school's
    name and shorter than it (§1017). False when it is nowhere: `match` says
    so by its own rule."""
    size, found = len(phrase), False
    for i in range(len(every) - size + 1):
        if every[i:i + size] != phrase:
            continue
        found = True
        if not any(s <= i and i + size <= e and size < e - s for s, e, _school in spans):
            return False
    return found


@dataclass(frozen=True)
class Node:
    """One category. `id` is the normalised phrase, which is what makes the
    tree idempotent: observing the same subject twice cannot mint it twice."""

    id: str
    label: str
    parent_id: str
    depth: int
    source: str
    first_seen: float
    last_seen: float
    uses: int
    listeners: int
    degraded: bool = False

    @property
    def words(self) -> frozenset[str]:
        return frozenset(self.id.split())

    def as_dict(self) -> dict:
        return {"id": self.id, "label": self.label, "parent": self.parent_id,
                "depth": self.depth, "source": self.source,
                "uses": self.uses, "listeners": self.listeners,
                "first_seen": self.first_seen, "degraded": self.degraded}


class EmptyTree:
    """A tree with nothing in it, for when there cannot be one.

    A real object rather than `None` or a half-built `CategoryStore`, because
    every caller in `topics.py` is on a read path and the alternative is a
    `None` check at each of them - which is four places to forget, on the
    paths where forgetting takes the browse page down.

    What it buys is exact: with this in place, a deployment whose category
    database cannot be opened ranks on the hand-written eight facets and
    twenty-nine subtags, which is what every deployment ranked on before this
    module existed. Worse, and visibly so on `/api/health`; never broken.
    """

    path = ""

    def nodes(self) -> dict:
        return {}

    def get(self, node_id: str) -> None:
        return None

    def ancestors(self, node_id: str) -> list:
        return []

    def match(self, text: str) -> tuple:
        return ()

    def alias_of(self, phrase: str) -> str:
        return ""

    def aliases(self) -> dict:
        return {}

    def variants_of(self, text: str, loose: bool = False) -> list:
        return []

    def duplicates(self, loose: bool = False) -> list:
        return []

    def depth_of(self, node_id: str) -> int:
        return 0

    #: Part of the interface, so a wipe on a deployment whose tree cannot be
    #: opened reports nothing removed rather than raising. The whole reason
    #: this class exists is that callers must not have to ask which one they
    #: are holding.
    def clear(self) -> int:
        return 0

    #: Here for the same reason as `clear`, and for one caller: `apply_seed`
    #: runs at every boot, so on a deployment whose tree cannot be opened it
    #: would otherwise raise 180 times over and put an `AttributeError` in
    #: the log under a message about the starter vocabulary - when the real
    #: cause is the line `category_tree()` already logged, that the database
    #: could not be opened. Seeding an unavailable tree adds nothing and says
    #: nothing, which is the truth.
    #:
    #: The rest of the growth half - `reparent`, `reload`, `_conn` - is
    #: deliberately still absent. Those are only reached by `sweep`, which
    #: `app._grow_categories` already wraps, and inventing no-ops for them
    #: here would be claiming this class supports a write path it has never
    #: been on.
    def mint(self, phrase: str, *args, **kwargs) -> None:
        return None

    #: The audit (§209) has nowhere to go without a database, and says so
    #: by recording nothing - the line `category_tree()` logged is the cause.
    def note_written(self, row: dict, at: float = 0.0) -> bool:
        return False

    def audit_rows(self, since: float = 0.0, limit: int = 5000) -> list:
        return []

    def note_pictures(self, counts: dict, at: float = 0.0) -> bool:
        return False

    def picture_rows(self, since: float = 0.0) -> list:
        return []

    def report(self) -> dict:
        return {"path": "", "nodes": 0, "max_depth": 0, "by_depth": {},
                "by_source": {}, "degraded": 0, "full": False,
                "unavailable": True}


class CategoryStore:
    """The tree, on disk, with an in-process index for matching.

    The index is the whole reason this is a class rather than a few
    functions. `match()` is called for every tile on a browse page and for
    every event in a taste read, so it cannot be a scan: it is a word ->
    nodes map, rebuilt when the table changes and never per call.
    """

    def __init__(self, path: str | None = None) -> None:
        self.path = data_path("CATEGORIES_DB", "categories.db", path)
        self._local = threading.local()
        self._index: dict[str, set[str]] = {}
        self._nodes: dict[str, Node] = {}
        self._words: dict[str, frozenset[str]] = {}
        self._ancestry: dict[str, tuple[str, ...]] = {}
        self._aliases: dict[str, str] = {}
        self._variants: dict[tuple, frozenset] = {}
        self._surface: Optional[tuple] = None
        self._context: dict[str, tuple] = {}
        self._schools: dict[str, str] = {}
        self._loaded_at = 0.0
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS categories (
                       id         TEXT PRIMARY KEY,
                       label      TEXT NOT NULL,
                       parent_id  TEXT NOT NULL DEFAULT '',
                       depth      INTEGER NOT NULL DEFAULT 0,
                       source     TEXT NOT NULL DEFAULT '',
                       first_seen REAL NOT NULL,
                       last_seen  REAL NOT NULL,
                       uses       INTEGER NOT NULL DEFAULT 0,
                       listeners  INTEGER NOT NULL DEFAULT 0,
                       degraded   INTEGER NOT NULL DEFAULT 0
                   )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS categories_parent"
                         " ON categories(parent_id)")
            # §827: the reviewed tree's display names ("US politics",
            # "K-12 schools"), the owner's like `category_owner`, so a wipe
            # that re-mints a node from the owner's edits gives it its name
            # back (`apply_owner`). Never cleared.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS category_labels (
                       id    TEXT PRIMARY KEY,
                       label TEXT NOT NULL
                   )""")
            conn.execute("CREATE INDEX IF NOT EXISTS categories_seen"
                         " ON categories(last_seen)")
            # §209: what each categoriser said about each written episode,
            # so how often they disagree is a number rather than an
            # impression. A log, read by `tools/categories_report.py
            # --audit`; nothing ranks on it.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS category_audit (
                       at             REAL NOT NULL,
                       origin         TEXT NOT NULL DEFAULT '',
                       query          TEXT NOT NULL DEFAULT '',
                       words          TEXT NOT NULL DEFAULT '',
                       writer         TEXT NOT NULL DEFAULT '',
                       writer_facet   TEXT NOT NULL DEFAULT '',
                       composer       TEXT NOT NULL DEFAULT '',
                       composer_facet TEXT NOT NULL DEFAULT '',
                       keywords       TEXT NOT NULL DEFAULT ''
                   )"""
            )
            # §371: Nando's two decisions beside the others - the node at
            # the request and how it was found, the node after the writer
            # and how (`agents.categorizer.confirm`). '' for an episode he
            # did not file.
            # §373: how sure the request's placement was, and any name in it
            # that means two things and was left undecided.
            # §381: the episode's cache key, so the answer key can read the
            # script it grades.
            # §501: the tap filing Nando started from and who supplied it (a
            # tile, a bank topic, a DailyFAM subject, an edition), so the
            # answer key grades each solid source as well as Nando.
            for column in ("nando_request", "nando_request_how", "nando", "nando_how",
                           "nando_confidence", "nando_ambiguous", "key",
                           "nando_prior", "nando_prior_source",
                           # §826: which resolver step placed the writer's
                           # words, so a misfile is traced to its rule.
                           "writer_step"):
                try:
                    conn.execute(f"ALTER TABLE category_audit ADD COLUMN {column}"
                                 " TEXT NOT NULL DEFAULT ''")
                except Exception:  # noqa: BLE001 - already there
                    pass
            conn.execute("CREATE INDEX IF NOT EXISTS category_audit_at"
                         " ON category_audit(at)")
            # §751: how the pictures served fitted what the episodes were
            # filed under - counts per surface, kept a flush at a time by
            # `picture_fit`. A log beside the audit, emptied with it.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS picture_fit (
                       at        REAL NOT NULL,
                       surface   TEXT NOT NULL DEFAULT '',
                       kind      TEXT NOT NULL DEFAULT '',
                       placed    INTEGER NOT NULL DEFAULT 0,
                       overruled INTEGER NOT NULL DEFAULT 0,
                       keeps     TEXT NOT NULL DEFAULT '',
                       n         INTEGER NOT NULL DEFAULT 0
                   )""")
            conn.execute("CREATE INDEX IF NOT EXISTS picture_fit_at"
                         " ON picture_fit(at)")
            # §585: the owner's edits, kept apart from the rows they edit so
            # that what grows the tree (the sweep, the writer, the seed at
            # every boot, the placer) can be told no. A wipe keeps them: they
            # are decisions, not something derived from listening.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS category_owner (
                       id      TEXT PRIMARY KEY,
                       action  TEXT NOT NULL,
                       target  TEXT NOT NULL DEFAULT '',
                       at      REAL NOT NULL,
                       reason  TEXT NOT NULL DEFAULT ''
                   )"""
            )
            # §599: phrases grown from searches that the placer said are not
            # subjects ("company", "development"). The sweep never mints them
            # again; derived from listening, so a wipe empties it.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS category_declined (
                       id  TEXT PRIMARY KEY,
                       at  REAL NOT NULL
                   )"""
            )
            # §779: the gate. One verdict per grown node on whether the tree
            # needs it (`category_gate.py`): who gave it (code, the auditor,
            # the owner), why, and what the owner then did. `#epoch` is when
            # the gate first existed here - a node older than it was already
            # live and is audited without being held back.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS category_gate (
                       id        TEXT PRIMARY KEY,
                       verdict   TEXT NOT NULL DEFAULT '',
                       target    TEXT NOT NULL DEFAULT '',
                       reason    TEXT NOT NULL DEFAULT '',
                       judge     TEXT NOT NULL DEFAULT '',
                       at        REAL NOT NULL DEFAULT 0,
                       findings  TEXT NOT NULL DEFAULT '',
                       owner     TEXT NOT NULL DEFAULT '',
                       owner_at  REAL NOT NULL DEFAULT 0,
                       first     TEXT NOT NULL DEFAULT ''
                   )"""
            )
            conn.execute(
                "INSERT INTO category_gate (id, at) VALUES (?, ?)"
                " ON CONFLICT(id) DO NOTHING", (GATE_EPOCH, time.time()))
            # §826: what would have grown the tree, now a candidate. Code and
            # the screening agent write a proposal on each (`category_screen`),
            # the owner decides (`owner`). Derived from listening, so a wipe
            # empties it; the owner's decisions live in `category_owner`.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS category_candidates (
                       id          TEXT PRIMARY KEY,
                       sources     TEXT NOT NULL DEFAULT '',
                       facet       TEXT NOT NULL DEFAULT '',
                       episodes    INTEGER NOT NULL DEFAULT 0,
                       people      INTEGER NOT NULL DEFAULT 0,
                       keys        TEXT NOT NULL DEFAULT '',
                       first_seen  REAL NOT NULL DEFAULT 0,
                       last_seen   REAL NOT NULL DEFAULT 0,
                       proposal    TEXT NOT NULL DEFAULT '',
                       target      TEXT NOT NULL DEFAULT '',
                       name        TEXT NOT NULL DEFAULT '',
                       kind        TEXT NOT NULL DEFAULT '',
                       reason      TEXT NOT NULL DEFAULT '',
                       runner_up   TEXT NOT NULL DEFAULT '',
                       findings    TEXT NOT NULL DEFAULT '',
                       judge       TEXT NOT NULL DEFAULT '',
                       screened_at REAL NOT NULL DEFAULT 0,
                       screened_on TEXT NOT NULL DEFAULT '',
                       owner       TEXT NOT NULL DEFAULT '',
                       owner_target TEXT NOT NULL DEFAULT '',
                       owner_at    REAL NOT NULL DEFAULT 0
                   )"""
            )
        self._owner: dict[str, tuple[str, str]] = {}
        self._declined: frozenset[str] = frozenset()
        self._gate: dict[str, tuple[str, str]] = {}
        self._gate_epoch = 0.0
        self.reload()

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = store_db.connect(self.path, timeout=5.0, isolation_level=None)
            store_db.use_wal(conn)
            self._local.conn = conn
        return conn

    # --- reading ----------------------------------------------------------

    def fingerprint(self) -> tuple:
        """What `reload` reads, summarised (§798): equal fingerprints, the
        same tree. The web asks this every ten minutes and reloads only when
        the worker changed something, because every reload restamps
        `_loaded_at` and so empties every cache keyed on it - for every
        listener at once. Never raises; `()` when it cannot tell."""
        try:
            conn = self._conn()
            out = tuple(conn.execute(
                "SELECT COUNT(*), COALESCE(MAX(last_seen), 0),"
                " COALESCE(SUM(depth), 0), COALESCE(SUM(degraded), 0),"
                " COALESCE(SUM(LENGTH(COALESCE(parent_id, ''))), 0),"
                " COALESCE(SUM(LENGTH(label)), 0) FROM categories").fetchone())
            for sql in ("SELECT COUNT(*) FROM category_owner",
                        "SELECT COUNT(*) FROM category_declined",
                        "SELECT COUNT(*), COALESCE(MAX(at), 0) FROM category_gate"):
                try:
                    out += tuple(conn.execute(sql).fetchone())
                except Exception:  # noqa: BLE001 - a table not made yet
                    out += (None,)
            return out
        except Exception:  # noqa: BLE001
            log.exception("could not fingerprint the category tree")
            return ()

    def reload(self) -> int:
        """Rebuild the in-process index from the table.

        Called after any write and once at start-up. Never on a read: a feed
        that rebuilt an index per page would be paying for the vocabulary on
        exactly the path this whole module is arranged to keep cheap.
        """
        try:
            rows = self._conn().execute(
                "SELECT id, label, parent_id, depth, source, first_seen,"
                " last_seen, uses, listeners, degraded FROM categories"
            ).fetchall()
        except Exception:
            log.exception("could not read the category tree")
            return len(self._nodes)
        nodes = {r[0]: Node(r[0], r[1], r[2], int(r[3]), r[4], float(r[5]),
                            float(r[6]), int(r[7]), int(r[8]), bool(r[9]))
                 for r in rows}
        try:
            owner = {r[0]: (r[1], r[2]) for r in self._conn().execute(
                "SELECT id, action, target FROM category_owner").fetchall()}
        except Exception:  # noqa: BLE001 - the tree reads without them
            log.exception("could not read the owner's tree edits")
            owner = dict(getattr(self, "_owner", {}))
        try:
            declined = frozenset(r[0] for r in self._conn().execute(
                "SELECT id FROM category_declined").fetchall())
        except Exception:  # noqa: BLE001 - the tree reads without them
            log.exception("could not read the declined phrases")
            declined = getattr(self, "_declined", frozenset())
        try:
            gate, epoch = {}, 0.0
            for r in self._conn().execute(
                    "SELECT id, verdict, target, at FROM category_gate").fetchall():
                if r[0] == GATE_EPOCH:
                    epoch = float(r[3] or 0.0)
                elif r[1]:
                    gate[r[0]] = (r[1], r[2] or "")
        except Exception:  # noqa: BLE001 - the tree reads without them
            log.exception("could not read the category gate")
            gate = dict(getattr(self, "_gate", {}))
            epoch = getattr(self, "_gate_epoch", 0.0)
        # **The check (§513).** A grown node holding a `NEVER_ALONE` word -
        # "lead", or "world record", "power grid" - is not a category: it is
        # left out of the tree as read, so it never matches, `get` never
        # finds it (an episode's stored category falls back) and
        # `category_near` never offers it. The row stays on disk, so taking
        # a word off the list brings its phrases back. The seed's own
        # phrases ("super bowl", "stock market") are the owner's and stay.
        silenced = {node_id: node for node_id, node in nodes.items()
                    if _silenced(node_id, node.source)}
        nodes = {node_id: node for node_id, node in nodes.items()
                 if node_id not in silenced}
        index: dict[str, set[str]] = {}
        # **Both of these are precomputed here because `match` is a read
        # path.** `taste` calls it once per event - up to four hundred - on
        # every browse page, and profiling a 1,500-node tree found
        # `Node.words` re-splitting a phrase a million times per call for
        # 134ms of a page load. A property that looks free is not free when
        # something calls it in a loop over the whole index.
        # A node's words for the set test and the index are the ones
        # `words_of` keeps from a text (§827: "US politics" is indexed under
        # `politics`; its "us" is checked by the in-order run in `match`).
        words = {node_id: (words_of(node_id) or frozenset(node_id.split()))
                 for node_id in nodes}
        for node_id, node_words in words.items():
            # **Each node is indexed once, under its alphabetically smallest
            # word**, and that is complete rather than a heuristic: a node
            # matches only when *every* one of its words is in the text, so
            # if it matches at all its smallest word is in the text and this
            # bucket is reached. Indexing under all of them put every node in
            # three or four buckets and made the candidate set for a six-word
            # question very nearly the whole tree.
            if node_words:
                index.setdefault(min(node_words), set()).add(node_id)
        # The ancestry closure, walked once per node here rather than once per
        # *match* - a node deep in the tree was re-walking its parents on
        # every question anybody asked. Computed from the local `nodes` rather
        # than through `self.ancestors`, which reads `self._nodes` and would
        # make this depend on how far through the swap it is.
        ancestry: dict[str, tuple[str, ...]] = {}
        for node_id in nodes:
            chain: list[str] = []
            seen = {node_id}
            current = nodes[node_id]
            while current is not None and current.parent_id:
                if current.parent_id in seen:
                    log.warning("cycle in the category tree at %r",
                                current.parent_id)
                    break
                if current.parent_id in silenced:
                    # Under a silenced node: its ancestry skips it.
                    seen.add(current.parent_id)
                    current = silenced[current.parent_id]
                    continue
                chain.append(current.parent_id)
                seen.add(current.parent_id)
                current = nodes.get(current.parent_id)
            ancestry[node_id] = tuple(chain)
        # Other names for a node (11.9, `category_seed.ALIASES`): indexed
        # like a node's phrase, matched by the same in-order rule, and
        # answered as the node they name with its ancestry. Never a node
        # themselves, so nothing else in the tree ever sees one.
        aliases: dict[str, str] = {}
        unread: dict[str, str] = {}
        # A phrase the owner merged into another node (§585) reads as that
        # node, exactly like a seed alias: episodes that named it still land.
        merged = {phrase: target for phrase, (action, target) in owner.items()
                  if action == "merged" and target}
        for phrase, target in list(_seed_aliases().items()) + list(merged.items()):
            phrase, target = normalise(phrase), normalise(target)
            alias_words = words_of(phrase)
            if (not phrase or phrase in nodes or target not in nodes
                    or not alias_words):
                continue
            if _one_teams_nickname(phrase, target):
                # §1017: kept on disk, so nothing grows it back, and not read.
                unread[phrase] = target
                continue
            aliases[phrase] = target
            words[phrase] = alias_words
            index.setdefault(min(alias_words), set()).add(phrase)
            ancestry[phrase] = (target,) + ancestry.get(target, ())

        # §834: a display name reads as its node where the tree's own
        # spelling of it does not - "McDonald's" in a headline is the words
        # `mcdonald s`, the node `mcdonalds`. Another name, like an alias,
        # added only where it is not a node or a name already.
        for node_id, node in nodes.items():
            spelled = normalise(node.label) if node.label else ""
            spelled_words = words_of(spelled)
            if (spelled and spelled != node_id and spelled_words
                    and spelled not in nodes and spelled not in aliases):
                aliases[spelled] = node_id
                words[spelled] = spelled_words
                index.setdefault(min(spelled_words), set()).add(spelled)
                ancestry[spelled] = (node_id,) + ancestry.get(node_id, ())
        # §834: a name of short words and digits only ("BP", "3M", "G7",
        # "AT&T", "S&P 500") has no word a text's words can find. It is read
        # as its display name as written - case and all, as a whole token -
        # so "BP" is the oil company and "bp" in "high bp" is not. A node
        # with no display name of its own is never found in a text.
        # One pattern for all of them, one scan of a text; each name a named
        # group, `surface_ids` its node.
        parts, surface_ids = [], {}
        for node_id, node in sorted(nodes.items()):
            if words_of(node_id) or not node.label or node.label == node_id:
                continue
            group = f"n{len(parts)}"
            parts.append(f"(?P<{group}>" + r"\s*&\s*".join(
                r"\s+".join(re.escape(part) for part in chunk.split())
                for chunk in fold(node.label).split("&")) + ")")
            surface_ids[group] = node_id
        surface = ((re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(parts)
                               + r")(?![A-Za-z0-9])"), surface_ids)
                   if parts else None)
        # §834: a name with an everyday second reading files a text only
        # beside a cue word (`category_context.json`) or its parent's name.
        context: dict[str, tuple[tuple[str, ...], ...]] = {}
        for node_id, cues in _context_cues().items():
            node = nodes.get(node_id)
            if node is None:
                continue
            extra = (tuple(node.parent_id.split()),) if node.parent_id else ()
            context[node_id] = tuple(cues) + extra

        # **One assignment, four structures.** They are read from request
        # threads while the background sweep rebuilds them, and `match`
        # indexes `_words` and `_ancestry` by a node id it got from `_index` -
        # so a reader landing between two assignment statements would see a
        # node in one structure and not in the next and raise `KeyError` on a
        # browse page. A single tuple assignment cannot be observed half done.
        # §826: every node and alias under its variant key
        # (`category_resolve.variant_key`: singular, US spelling, filler
        # words out, order ignored), so `police investigations` finds
        # `police investigation` before anything could grow a second one.
        variants: dict[tuple, frozenset] = {}
        try:
            import category_resolve

            grouped: dict[tuple, set] = {}
            for name in list(nodes) + list(aliases):
                for loose in (False, True):
                    vk = category_resolve.variant_key(name, loose)
                    if vk:
                        grouped.setdefault((loose, vk), set()).add(
                            aliases.get(name, name))
            variants = {vk: frozenset(ids) for vk, ids in grouped.items()}
        except Exception:  # noqa: BLE001 - exact matching still works
            log.exception("could not index the tree's name variants")

        schools = _school_nodes(nodes, aliases)
        (self._nodes, self._index, self._words, self._ancestry, self._aliases,
         self._variants, self._surface, self._context, self._schools) = (
            nodes, index, words, ancestry, aliases, variants, surface, context,
            schools)
        self._unread_aliases = unread
        self._silenced = silenced
        self._owner = owner
        self._declined = declined
        self._gate, self._gate_epoch = gate, epoch
        self._loaded_at = time.time()
        return len(nodes)

    def nodes(self) -> dict[str, Node]:
        return dict(self._nodes)

    def silenced(self) -> dict[str, Node]:
        """Grown nodes the check leaves out of the tree (§513): each holds a
        `category_seed.NEVER_ALONE` word, or (§895) is only a nickname
        several teams share. For the report, never a reader."""
        return dict(getattr(self, "_silenced", {}))

    def get(self, node_id: str) -> Optional[Node]:
        return self._nodes.get(node_id)

    def alias_of(self, phrase: str) -> str:
        """The node a phrase is another name for (a seed alias or a phrase
        the owner merged), or ""."""
        return self._aliases.get(normalise(phrase), "")

    def aliases(self) -> dict[str, str]:
        return dict(self._aliases)

    def unread_aliases(self) -> dict[str, str]:
        """Aliases on disk the tree does not read (§1017): a nickname several
        teams share, set to stand for one. For the report, never a reader."""
        return dict(getattr(self, "_unread_aliases", {}))

    def variants_of(self, text: str, loose: bool = False) -> list[str]:
        """The nodes whose name, or an alias of which, is the same subject as
        `text` under the variant rules (§826; `loose` drops filler words
        too). Usually none or one; two means the tree already holds a
        duplicate, or - loosely - two subjects that share a word."""
        import category_resolve

        vk = category_resolve.variant_key(text, loose)
        return sorted(self._variants.get((loose, vk), ())) if vk else []

    def duplicates(self, loose: bool = False) -> list[tuple[str, ...]]:
        """Groups of nodes that are the same subject under two names."""
        return sorted(tuple(sorted(ids)) for (lo, _vk), ids in self._variants.items()
                      if lo == loose and len(ids) > 1)

    def ancestors(self, node_id: str) -> list[str]:
        """Every node above this one, nearest first. Cycle-safe.

        Cycle-safe rather than assumed acyclic, because a parent can be
        reassigned by a model call and a model that returned "a is under b"
        and "b is under a" in one batch would otherwise hang a browse page.
        A guard here is cheaper than trusting a batch.
        """
        out: list[str] = []
        seen = {node_id}
        current = self._nodes.get(node_id)
        while current is not None and current.parent_id:
            if current.parent_id in seen:
                log.warning("cycle in the category tree at %r", current.parent_id)
                break
            out.append(current.parent_id)
            seen.add(current.parent_id)
            current = self._nodes.get(current.parent_id)
        return out

    def match(self, text: str) -> tuple[str, ...]:
        """Every category this text is about, each with its ancestors.

        **A node always carries its ancestors**, which is the rule
        `tags_for_text` already keeps for subtags: matching "cincinnati
        bengals" is also a match on the NFL, on American football and on
        sport, because it is all four of those things. Without that a listener
        whose history is specific would stop matching the general tiles
        entirely, which is the opposite of what more resolution is for.

        **A phrase, in order** (§209). A node matches only where its words
        appear in the text consecutively and in its own order: "the bengals
        game" matches `bengals`, "Cincinnati Bengals' season" matches
        `cincinnati bengals`, and "hurricanes hitting the Carolina coast" no
        longer matches `carolina hurricanes` three levels down the hockey
        branch. It used to be a word-set subset test, so any text holding a
        node's words anywhere was about it - the bluntness `LEFT_TO_GROW`
        and §187's field rule were both written around. Short words and
        digits are skipped when looking for the run (a node never has one),
        so "Bank of England" still reads as a run of its two real words.

        **A school's side is read before anything inside its name** (§1017).
        "California Golden Bears" is a college side: the "bears" and the
        "california" in it name nothing of their own. It answers as the
        school's node where the tree has one, else as `SCHOOLS_UNDER`. A
        team or a place also named elsewhere in the text still matches.

        The index it walks is keyed on each node's smallest word, which is
        what keeps this cheap enough to run per event inside `taste`. See
        `reload`.
        """
        if not self._index:
            return ()
        # Read once into locals. The sweep rebuilds these in another thread,
        # and taking `self._index` here and `self._words` three lines later
        # would be reading two different trees - the assignment in `reload` is
        # atomic, but two reads of it are not one read.
        index, words, ancestry, aliases, surface, context, schools = (
            self._index, self._words, self._ancestry, self._aliases,
            self._surface, self._context, self._schools)
        hit: set[str] = set()
        if surface is not None:
            # §834: names of short words only, read as written ("BP", "AT&T").
            pattern, surface_ids = surface
            for found in pattern.finditer(fold(text)):
                node_id = surface_ids[found.lastgroup]
                hit.add(node_id)
                hit.update(ancestry.get(node_id, ()))
        text_words = words_of(text)
        if not text_words:
            return tuple(sorted(hit))
        candidates: set[str] = set()
        for word in text_words:
            candidates |= index.get(word, set())
        sequences = None
        every = tuple(_WORD.findall(fold(text).lower()))
        spans = _school_spans(every)
        for _start, _end, school in spans:
            node_id = schools.get(school) or SCHOOLS_UNDER
            if school and node_id in ancestry:
                hit.add(node_id)
                hit.update(ancestry[node_id])
        for node_id in candidates:
            if not words.get(node_id, _NO_WORDS) <= text_words:
                continue
            phrase = tuple(node_id.split())
            if spans and _only_in_schools(phrase, every, spans):
                named = aliases.get(node_id, node_id)
                if SCHOOLS_UNDER not in (named, *ancestry.get(named, ())):
                    continue
            if len(phrase) > 1:
                # Only a node that passed the cheap set test pays for this,
                # and only a multi-word one: a single word is its own run.
                if sequences is None:
                    sequences = _sequences(text)
                if not any(_runs_in(phrase, seq) for seq in sequences):
                    continue
            cues = context.get(aliases.get(node_id, node_id))
            if cues:
                # §834: "Target" files under the retailer only beside a cue
                # ("Target stores", "Target earnings"), never "the target".
                if sequences is None:
                    sequences = _sequences(text)
                if not any(_runs_in(cue, sequences[0]) for cue in cues):
                    continue
            if node_id not in aliases:
                hit.add(node_id)
            hit.update(ancestry.get(node_id, ()))
        return tuple(sorted(hit))

    def depth_of(self, node_id: str) -> int:
        node = self._nodes.get(node_id)
        return node.depth if node else 0

    # --- writing ----------------------------------------------------------

    def mint(self, phrase: str, parent_id: str = "", source: str = "",
             listeners: int = 0, uses: int = 0, at: float = 0.0,
             degraded: bool = False, reload: bool = True) -> Optional[Node]:
        """Add a node, or refresh one that exists. Returns it, or None.

        `reload=False` is for a caller adding many nodes at once
        (`apply_seed`): a new node is put in `_nodes` so the next one can
        find its parent, and the caller reloads once at the end. Rebuilding
        the whole index after each of the seed's several hundred rows was
        four seconds on an empty tree (§797).

        Idempotent on the normalised phrase, which is what lets every source
        observe freely without anybody having to check first. Refreshing an
        existing node moves `last_seen` and adds to its counts and
        **deliberately does not touch its parent**: a parent is the expensive
        half and, once a model has placed something under "American
        Football", a later keyless sighting must not drag it back up to
        `sports`. `reparent` is the one way a parent changes.
        """
        phrase = normalise(phrase)
        now = at or time.time()
        if not phrase or len(phrase.split()) > MAX_PHRASE_WORDS:
            return None
        # The hand-written vocabulary owns its own names. The eight facets
        # are the roots of this tree and are not rows in it, and a subtag's
        # slug is a name `tags_for_text` already scores - see
        # `_reserved_slugs` for what minting either would do to `taste`.
        # §827: the owner's reviewed names are theirs. Seven of them are the
        # subtag slugs themselves (`elections`, `energy`, `music`...): the
        # category *is* the tag, one key in `taste`, so nothing is counted
        # twice - `tags_for_text` returns a set.
        if phrase in _reserved_slugs() and source != SOURCE_OWNER:
            return None
        if (source != SOURCE_OWNER and phrase not in self._nodes
                and self._owner.get(phrase, ("",))[0] in ("removed", "merged")):
            # The owner took it out (§585). Nothing grows it back - not the
            # sweep, not the writer's words, not the seed at the next boot.
            return None
        if (source in DECLINABLE and phrase not in self._nodes
                and phrase in self._declined):
            # The placer said it is not a subject (§599): the next sweep
            # does not grow it back from the same searches.
            return None
        if _silenced(phrase, source) and phrase not in self._nodes:
            # An everyday word (`category_seed.NEVER_ALONE`), alone or in a
            # phrase (§513): "lead" is who is winning as often as the metal,
            # and "world record" is not a subject worth a node. The seed's
            # own phrases are minted as written.
            return None
        if source == SOURCE_OWNER:
            # §827: a reviewed name may hold a short word or a number ("US
            # politics", "Formula 1", "K-12 schools"). §834: the owner's
            # names need no word `words_of` keeps ("BP", "3M", "G7", "S&P
            # 500" are `bp`, `3m`, `g7`, `s p 500`) - only a letter, so a
            # bare number is still refused. `match` finds such a node by its
            # display name as written ("BP", "AT&T"; `reload`'s `surface`).
            if not any(c.isalpha() for c in phrase):
                return None
        elif any(len(w) < MIN_WORD or w.isdigit() for w in phrase.split()):
            # A phrase that is partly a number is nearly always a fragment of
            # a question - "week 5", "2026 draft" - and it ages badly in a
            # way a subject does not: next season the node is still there and
            # still matching.
            return None
        existing = self._nodes.get(phrase)
        depth = 0 if not parent_id else self.depth_of(parent_id) + 1
        try:
            if existing:
                self._conn().execute(
                    "UPDATE categories SET last_seen = ?, uses = uses + ?,"
                    " listeners = MAX(listeners, ?) WHERE id = ?",
                    (now, int(uses), int(listeners), phrase))
            else:
                if len(self._nodes) >= MAX_NODES:
                    log.warning("category tree is full at %d nodes", MAX_NODES)
                    return None
                # §827: an owner's node takes over a row a reload hides (a
                # grown phrase holding a never-alone word stays on disk)
                # rather than failing on its key.
                adopt = (" ON CONFLICT(id) DO UPDATE SET parent_id ="
                         " excluded.parent_id, depth = excluded.depth,"
                         " source = excluded.source, last_seen = excluded.last_seen"
                         if source == SOURCE_OWNER else "")
                self._conn().execute(
                    "INSERT INTO categories (id, label, parent_id, depth,"
                    " source, first_seen, last_seen, uses, listeners, degraded)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)" + adopt,
                    (phrase, phrase, parent_id, depth, source, now, now,
                     int(uses), int(listeners), int(degraded)))
        except Exception:
            log.exception("could not mint %r", phrase)
            return None
        if not reload and not existing:
            node = Node(phrase, phrase, parent_id, depth, source, now, now,
                        int(uses), int(listeners), bool(degraded))
            # A new dict, never a change in place: readers hold the old one.
            self._nodes = {**self._nodes, phrase: node}
            return node
        self.reload()
        return self._nodes.get(phrase)

    def reparent(self, node_id: str, parent_id: str) -> bool:
        """Move one node under another, and its descendants with it.

        Depth is stored rather than derived on read, because `_affinity` asks
        for it once per tile per feed and a walk to the root per ask is a
        tree traversal on a browse path. The cost is this function: a stored
        depth has to be maintained, and a node moved without its children
        moving is a tree that lies about how specific its leaves are.

        Refuses a cycle rather than creating one. A model returning "a is
        under b" for a b that is already under a is a perfectly ordinary
        thing for a model to do, and it is not worth a hung page.
        """
        node = self._nodes.get(node_id)
        if node is None or node.parent_id == parent_id:
            return False
        if parent_id and (parent_id == node_id
                          or node_id in self.ancestors(parent_id)):
            log.warning("refusing to put %r under its own descendant %r",
                        node_id, parent_id)
            return False
        depth = 0 if not parent_id else self.depth_of(parent_id) + 1
        shift = depth - node.depth
        try:
            self._conn().execute(
                "UPDATE categories SET parent_id = ?, depth = ? WHERE id = ?",
                (parent_id, depth, node_id))
            if shift:
                for child in self._descendants(node_id):
                    self._conn().execute(
                        "UPDATE categories SET depth = depth + ? WHERE id = ?",
                        (shift, child))
        except Exception:
            log.exception("could not reparent %r", node_id)
            return False
        self.reload()
        return True

    def _descendants(self, node_id: str) -> list[str]:
        """Every node below this one. Breadth-first and cycle-safe."""
        out: list[str] = []
        frontier = [node_id]
        seen = {node_id}
        children: dict[str, list[str]] = {}
        for node in self._nodes.values():
            children.setdefault(node.parent_id, []).append(node.id)
        while frontier:
            current = frontier.pop()
            for child in children.get(current, ()):
                if child in seen:
                    continue
                seen.add(child)
                out.append(child)
                frontier.append(child)
        return out

    def prune(self, now: Optional[float] = None) -> int:
        """Drop nodes nothing has matched for `NODE_TTL`.

        A vocabulary that only ever grows is one that ends up ranking on what
        people were interested in two years ago. Dropping a node loses no
        history - events keep the tags they were written with - and any
        phrase that comes back is minted again by the same sweep that minted
        it the first time.

        A node with children is kept whatever its own age: it is holding a
        level of the tree up, and removing it would orphan everything below
        it into a flat list.

        **A seeded node is kept whatever its age**, for a different reason
        that is worth separating from the one above. `NODE_TTL` asks "has
        this subject stopped being talked about", which is a question about
        an *observation*: somebody searched for it, and nobody has since. A
        seed node was never an observation - it is a declared floor under the
        vocabulary, put there precisely for the deployment where nobody has
        searched for anything yet, which is exactly the deployment where
        every one of its leaves looks stale. Pruning it would also be a loop
        rather than an eviction: `apply_seed` runs at every start-up and
        would mint it straight back, so the tree would churn rows and end up
        where it began. Editing `category_seed.py` is how a seed node goes.
        """
        now = time.time() if now is None else now
        parents = {n.parent_id for n in self._nodes.values() if n.parent_id}
        stale = [n.id for n in self._nodes.values()
                 if now - n.last_seen > NODE_TTL and n.id not in parents
                 and n.source not in (SOURCE_SEED, SOURCE_OWNER)
                 and n.id not in self._owner]
        if not stale:
            return 0
        try:
            self._conn().executemany(
                "DELETE FROM categories WHERE id = ?", [(i,) for i in stale])
        except Exception:
            log.exception("could not prune the category tree")
            return 0
        self.reload()
        return len(stale)

    def clear(self) -> int:
        """Empty the vocabulary. Returns how many nodes went.

        Not the same thing as `prune`, which drops what has gone quiet and
        keeps the tree standing. This is for a deployment being taken back to
        before anything was listened to - `demo_data.wipe(scope="all")` - and
        it exists because **the tree is derived from the event log that wipe
        is emptying.** Minted from what listeners searched for, so a wipe
        that left it standing would rank a blank-slate feed on a vocabulary
        grown from episodes nobody can play any more, with no way to tell
        from the outside: `taste` re-reads each event's text against the
        current tree, and there would be no events.

        The next sweep mints whatever the real listening turns out to be
        about, which is the entire point of the exercise.
        """
        gone = len(self._nodes)
        try:
            self._conn().execute("DELETE FROM categories")
            # What the categorisers said about episodes the wipe is emptying
            # is derived from them too (§209), and so is what the placer
            # declined from their searches (§599).
            self._conn().execute("DELETE FROM category_audit")
            self._conn().execute("DELETE FROM picture_fit")
            self._conn().execute("DELETE FROM category_declined")
            # Verdicts on nodes the wipe is emptying (§779); the epoch stays.
            self._conn().execute("DELETE FROM category_gate WHERE id != ?",
                                 (GATE_EPOCH,))
            # Candidates are what listening proposed (§826).
            self._conn().execute("DELETE FROM category_candidates")
        except Exception:
            log.exception("could not clear the category tree")
            return 0
        self.reload()
        return gone

    # --- candidates (§826) -----------------------------------------------------

    _CANDIDATE_COLUMNS = (
        "id", "sources", "facet", "episodes", "people", "keys", "first_seen",
        "last_seen", "proposal", "target", "name", "kind", "reason",
        "runner_up", "findings", "judge", "screened_at", "screened_on",
        "owner", "owner_target", "owner_at")

    def candidate_note(self, phrase: str, source: str, *, facet: str = "",
                       episodes: int = 0, people: int = 0,
                       keys: Iterable[str] = (), at: float = 0.0) -> bool:
        """Record a phrase that would have grown the tree (§826). The counts
        are this sweep's, over its window, and replace the last; sources
        and episode keys accumulate. A phrase the owner already decided is
        not noted again. Never raises."""
        phrase = normalise(phrase)
        if not phrase or phrase in self._nodes or phrase in self._aliases:
            return False
        if phrase in self._owner:
            return False
        now = at or time.time()
        try:
            conn = self._conn()
            row = conn.execute(
                "SELECT sources, keys FROM category_candidates WHERE id = ?",
                (phrase,)).fetchone()
            sources = set(filter(None, (row[0] if row else "").split(",")))
            sources.add(source or "")
            kept = list(filter(None, (row[1] if row else "").split(",")))
            for key in keys or ():
                if key and key not in kept:
                    kept.append(str(key)[:80])
            kept = kept[-12:]
            conn.execute(
                "INSERT INTO category_candidates (id, sources, facet, episodes,"
                " people, keys, first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(id) DO UPDATE SET sources = excluded.sources,"
                " facet = CASE WHEN excluded.facet != '' THEN excluded.facet"
                " ELSE category_candidates.facet END,"
                " episodes = excluded.episodes, people = excluded.people,"
                " keys = excluded.keys, last_seen = excluded.last_seen",
                (phrase, ",".join(sorted(filter(None, sources))), facet or "",
                 int(episodes), int(people), ",".join(kept), now, now))
            return True
        except Exception:
            log.exception("could not note the candidate %r", phrase)
            return False

    def candidates(self, open_only: bool = False) -> list[dict]:
        """Every candidate, most evidence first. `open_only`: those the owner
        has not decided."""
        try:
            rows = self._conn().execute(
                "SELECT " + ", ".join(self._CANDIDATE_COLUMNS)
                + " FROM category_candidates").fetchall()
        except Exception:
            log.exception("could not read the category candidates")
            return []
        out = [dict(zip(self._CANDIDATE_COLUMNS, r)) for r in rows]
        if open_only:
            out = [c for c in out if not c["owner"]]
        out.sort(key=lambda c: (-int(c["episodes"]), -int(c["people"]),
                                -float(c["last_seen"]), c["id"]))
        return out

    def candidate(self, phrase: str) -> Optional[dict]:
        phrase = normalise(phrase)
        for c in self.candidates():
            if c["id"] == phrase:
                return c
        return None

    def candidate_screen(self, phrase: str, *, proposal: str, target: str = "",
                         name: str = "", kind: str = "", reason: str = "",
                         runner_up: str = "", findings: str = "",
                         judge: str = "", on: str = "", at: float = 0.0) -> bool:
        """Store a screening (code's or the agent's) on a candidate."""
        try:
            self._conn().execute(
                "UPDATE category_candidates SET proposal = ?, target = ?,"
                " name = ?, kind = ?, reason = ?, runner_up = ?, findings = ?,"
                " judge = ?, screened_at = ?, screened_on = ? WHERE id = ?",
                (proposal, normalise(target), name[:80], kind[:16],
                 reason[:300], normalise(runner_up), findings[:300], judge[:16],
                 at or time.time(), on[:60], normalise(phrase)))
            return True
        except Exception:
            log.exception("could not store a screening of %r", phrase)
            return False

    def candidate_drop(self, phrase: str) -> bool:
        """Forget a candidate with nothing left to decide - its phrase is now
        a category or another name for one (§826)."""
        try:
            self._conn().execute("DELETE FROM category_candidates WHERE id = ?",
                                 (normalise(phrase),))
            return True
        except Exception:
            log.exception("could not drop the candidate %r", phrase)
            return False

    def candidate_decided(self, phrase: str, decision: str,
                          target: str = "") -> bool:
        """What the owner did with a candidate, kept beside the proposal so
        agreement is a number."""
        try:
            self._conn().execute(
                "UPDATE category_candidates SET owner = ?, owner_target = ?,"
                " owner_at = ? WHERE id = ?",
                (decision, normalise(target), time.time(), normalise(phrase)))
            return True
        except Exception:
            log.exception("could not record the owner's decision on %r", phrase)
            return False

    def owner_alias(self, phrase: str, target: str, reason: str = "") -> None:
        """Another name for a node, by the owner (§826): the phrase reads as
        `target` everywhere and can never be grown as a node. Raises
        ValueError."""
        phrase, target = normalise(phrase), normalise(target)
        if target not in self._nodes:
            raise ValueError(f"'{target}' is not a category in the tree")
        if not phrase or phrase == target:
            raise ValueError("an alias needs a phrase other than its category")
        if phrase in self._nodes:
            raise ValueError(f"'{phrase}' is a category itself - merge it instead")
        if _one_teams_nickname(phrase, target):
            raise ValueError(f"'{phrase}' is a nickname several teams share, so it "
                             f"cannot stand for '{target}' alone")
        self._record(phrase, "merged", target, reason)
        self.reload()

    def owner_refuse(self, phrase: str, reason: str = "") -> None:
        """A phrase the owner says is not a category (§826): never grown,
        never proposed again. `owner_undo` forgets it."""
        phrase = normalise(phrase)
        if not phrase:
            raise ValueError("no phrase")
        if phrase in self._nodes:
            raise ValueError(f"'{phrase}' is in the tree - remove it instead")
        self._record(phrase, "removed", "", reason)
        self.reload()

    # --- what the placer declined (§599) --------------------------------------

    def declined(self) -> frozenset[str]:
        """Phrases grown from searches that the placer said are not subjects."""
        return frozenset(getattr(self, "_declined", frozenset()))

    def decline(self, node_id: str, at: float = 0.0) -> bool:
        """Take a node the placer said is not a subject out of the tree, and
        remember it so the sweep never mints it again (§599).

        Only a node grown from searches: a live story's subject, the writer's
        words, the seed and the owner's nodes are not the placer's to refuse,
        and neither is a node the owner placed. What sat below it moves up to
        its parent, as an owner's removal does."""
        node_id = normalise(node_id)
        node = self._nodes.get(node_id)
        if (node is None or node.source != SOURCE_SEARCH
                or self.placed_by_owner(node_id)):
            return False
        for child in [n.id for n in self._nodes.values() if n.parent_id == node_id]:
            self.reparent(child, node.parent_id)
        try:
            self._conn().execute("DELETE FROM categories WHERE id = ?", (node_id,))
            self._conn().execute(
                "INSERT INTO category_declined (id, at) VALUES (?, ?)"
                " ON CONFLICT(id) DO UPDATE SET at = excluded.at",
                (node_id, at or time.time()))
        except Exception:
            log.exception("could not decline %r", node_id)
            return False
        self.reload()
        return True

    # --- the gate (§779) ------------------------------------------------------

    def gate(self) -> dict[str, tuple[str, str]]:
        """node -> (verdict, target) for every node the gate has judged."""
        return dict(getattr(self, "_gate", {}))

    def gate_epoch(self) -> float:
        """When the gate first existed on this deployment."""
        return float(getattr(self, "_gate_epoch", 0.0) or 0.0)

    def gate_rows(self) -> list[dict]:
        """Every verdict with its reason and what the owner did, newest
        first. [] when it cannot be read."""
        try:
            rows = self._conn().execute(
                "SELECT id, verdict, target, reason, judge, at, findings, owner,"
                " owner_at, first FROM category_gate WHERE id != ? ORDER BY at DESC",
                (GATE_EPOCH,)).fetchall()
        except Exception:  # noqa: BLE001 - a report, never a failed page
            log.exception("could not read the category gate")
            return []
        return [{"node": r[0], "verdict": r[1], "target": r[2], "reason": r[3],
                 "by": r[4], "at": float(r[5] or 0), "findings": r[6],
                 "owner": r[7], "owner_at": float(r[8] or 0),
                 "first": r[9]} for r in rows]

    def gate_set(self, node_id: str, verdict: str, target: str = "",
                 reason: str = "", by: str = "", findings: str = "",
                 at: float = 0.0, reload: bool = True) -> bool:
        """Record one verdict. `first` is what code or the auditor said
        before the owner did: set once, never by the owner, so the count of
        how often they agreed survives an overrule."""
        node_id = normalise(node_id)
        if not node_id:
            return False
        try:
            self._conn().execute(
                "INSERT INTO category_gate (id, verdict, target, reason, judge,"
                " at, findings, first) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(id) DO UPDATE SET verdict = excluded.verdict,"
                " target = excluded.target, reason = excluded.reason,"
                " judge = excluded.judge, at = excluded.at,"
                " findings = excluded.findings",
                (node_id, verdict, normalise(target), (reason or "")[:240],
                 by, at or time.time(), (findings or "")[:400],
                 "" if by == "owner" else verdict))
        except Exception:
            log.exception("could not record the gate's verdict on %r", node_id)
            return False
        if reload:
            # A batch (`category_gate.run`) reloads once at its end: a
            # reload rebuilds the whole index.
            self.reload()
        return True

    def gate_owner(self, node_id: str, action: str) -> bool:
        """What the owner did with a judged node: kept beside the verdict,
        which is how the auditor's agreement with them is counted."""
        try:
            self._conn().execute(
                "UPDATE category_gate SET owner = ?, owner_at = ? WHERE id = ?",
                (action, time.time(), normalise(node_id)))
        except Exception:
            log.exception("could not record the owner's gate decision")
            return False
        return True

    def gate_forget(self, node_id: str) -> bool:
        """Drop a verdict, so the node is judged again on the next sweep."""
        try:
            self._conn().execute(
                "DELETE FROM category_gate WHERE id = ? AND id != ?",
                (normalise(node_id), GATE_EPOCH))
        except Exception:
            log.exception("could not forget the gate's verdict")
            return False
        self.reload()
        return True

    # --- the owner's edits (§585) -------------------------------------------

    def owner_decisions(self) -> dict[str, tuple[str, str]]:
        """phrase -> (action, target) for every edit the owner has made."""
        return dict(self._owner)

    def owner_decided_at(self, node_id: str) -> float:
        """When the owner made their edit to this phrase, or 0.0 (§600)."""
        try:
            row = self._conn().execute(
                "SELECT at FROM category_owner WHERE id = ?",
                (normalise(node_id),)).fetchone()
            return float(row[0]) if row else 0.0
        except Exception:  # noqa: BLE001 - unknown is 0
            log.exception("could not read when %r was edited", node_id)
            return 0.0

    def placed_by_owner(self, node_id: str) -> bool:
        """Whether the owner put this node where it is: the placer leaves it."""
        return self._owner.get(node_id, ("",))[0] in ("added", "placed")

    def _record(self, node_id: str, action: str, target: str = "",
                reason: str = "") -> None:
        self._conn().execute(
            "INSERT INTO category_owner (id, action, target, at, reason)"
            " VALUES (?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET"
            " action = excluded.action, target = excluded.target,"
            " at = excluded.at, reason = excluded.reason",
            (node_id, action, target, time.time(), reason[:200]))

    def _is_place(self, parent_id: str) -> bool:
        return parent_id in _facet_slugs() or parent_id in self._nodes

    def set_label(self, node_id: str, label: str) -> bool:
        """A node's display name (§827), kept across a wipe. False when the
        node is not in the tree or the label is not a spelling of it."""
        node_id, label = normalise(node_id), " ".join(str(label or "").split())
        if node_id not in self._nodes or not label or node_id not in label_spellings(label):
            return False
        self._conn().execute(
            "INSERT INTO category_labels (id, label) VALUES (?, ?)"
            " ON CONFLICT(id) DO UPDATE SET label = excluded.label",
            (node_id, label[:80]))
        self._conn().execute("UPDATE categories SET label = ? WHERE id = ?",
                             (label[:80], node_id))
        return True

    def labels(self) -> dict[str, str]:
        """{node: display name} the owner set (§827)."""
        try:
            return dict(self._conn().execute(
                "SELECT id, label FROM category_labels").fetchall())
        except Exception:  # noqa: BLE001
            log.exception("could not read the category labels")
            return {}

    def owner_add(self, phrase: str, parent_id: str, reason: str = "") -> Node:
        """Add a node by hand under a facet or another node. Raises ValueError
        with a sentence an admin can act on."""
        phrase, parent_id = normalise(phrase), normalise(parent_id)
        if not self._is_place(parent_id):
            raise ValueError(f"'{parent_id}' is not a facet or a category in the tree")
        if phrase in self._nodes:
            raise ValueError(f"'{phrase}' is already in the tree - move it instead")
        if phrase in _facet_slugs():
            raise ValueError(f"'{phrase}' is one of the eight top-level categories")
        if self._owner.get(phrase, ("",))[0] in ("removed", "merged"):
            self._conn().execute("DELETE FROM category_owner WHERE id = ?", (phrase,))
            self.reload()
        node = self.mint(phrase, parent_id=parent_id, source=SOURCE_OWNER)
        if node is None:
            raise ValueError(
                f"'{phrase}' cannot be a category: 1-{MAX_PHRASE_WORDS} words, "
                "at least one letter")
        self._record(phrase, "added", parent_id, reason)
        self.reload()
        return node

    def owner_move(self, node_id: str, parent_id: str, reason: str = "") -> bool:
        """Put a node (and everything below it) under another; the placer
        never moves it back. Raises ValueError."""
        node_id, parent_id = normalise(node_id), normalise(parent_id)
        node = self._nodes.get(node_id)
        if node is None:
            raise ValueError(f"'{node_id}' is not in the tree")
        if not self._is_place(parent_id):
            raise ValueError(f"'{parent_id}' is not a facet or a category in the tree")
        if parent_id == node_id or node_id in self.ancestors(parent_id):
            raise ValueError(f"'{parent_id}' is below '{node_id}' - that would be a loop")
        if node.parent_id != parent_id and not self.reparent(node_id, parent_id):
            raise ValueError(f"'{node_id}' could not be moved")
        # An owner's own node stays "added", now under its new parent, so a
        # wipe restores it there.
        added = self._owner.get(node_id, ("",))[0] == "added"
        self._record(node_id, "added" if added else "placed", parent_id, reason)
        self.reload()
        return True

    def owner_remove(self, node_id: str, into: str = "", reason: str = "") -> int:
        """Take a node out of the tree for good. What sat below it moves up
        to its parent, or into `into` when it is merged there - and then its
        phrase reads as `into`. Returns how many children moved. Raises
        ValueError."""
        node_id, into = normalise(node_id), normalise(into)
        node = self._nodes.get(node_id)
        if node is None:
            raise ValueError(f"'{node_id}' is not in the tree")
        if into:
            if into == node_id or not self._is_place(into):
                raise ValueError(f"'{into}' is not a facet or another category in the tree")
            if node_id in self.ancestors(into):
                raise ValueError(f"'{into}' is below '{node_id}' - merge it the other way")
        home = into or node.parent_id
        children = [n.id for n in self._nodes.values() if n.parent_id == node_id]
        for child in children:
            self.reparent(child, home)
        try:
            self._conn().execute("DELETE FROM categories WHERE id = ?", (node_id,))
        except Exception as exc:  # noqa: BLE001
            log.exception("could not remove %r", node_id)
            raise ValueError(f"'{node_id}' could not be removed") from exc
        self._record(node_id, "merged" if into else "removed", into, reason)
        self.reload()
        return len(children)

    def owner_rename(self, node_id: str, new: str, reason: str = "") -> Node:
        """A node under a new phrase: the new one takes its place and its
        children, and the old phrase reads as the new one. Raises ValueError."""
        node_id, new = normalise(node_id), normalise(new)
        node = self._nodes.get(node_id)
        if node is None:
            raise ValueError(f"'{node_id}' is not in the tree")
        if new == node_id:
            raise ValueError("the new name is the same phrase")
        if new in self._nodes:
            raise ValueError(f"'{new}' is already in the tree - merge into it instead")
        added = self.owner_add(new, node.parent_id, reason)
        self.owner_remove(node_id, into=new, reason=reason)
        return self._nodes.get(new, added)

    def owner_undo(self, node_id: str) -> bool:
        """Forget one owner decision. A removed phrase may be grown again; the
        tree itself is not changed back."""
        node_id = normalise(node_id)
        if node_id not in self._owner:
            return False
        self._conn().execute("DELETE FROM category_owner WHERE id = ?", (node_id,))
        self.reload()
        return True

    # --- the categorisation audit (§209) -----------------------------------

    def note_written(self, row: dict, at: float = 0.0) -> bool:
        """Log what each categoriser said about one written episode.

        `row` carries `origin`, `query`, `words` (the writer's own), `writer`
        and `composer` (tree nodes, or ""), their facets, and `keywords` (the
        keyword map's facets, space-separated). Rows older than
        `AUDIT_DAYS` go as new ones arrive. Never raises."""
        now = at or time.time()
        try:
            conn = self._conn()
            conn.execute(
                "INSERT INTO category_audit (at, origin, query, words, writer,"
                " writer_facet, composer, composer_facet, keywords,"
                " nando_request, nando_request_how, nando, nando_how,"
                " nando_confidence, nando_ambiguous, key, nando_prior,"
                " nando_prior_source, writer_step)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (now, str(row.get("origin", ""))[:16],
                 str(row.get("query", ""))[:200], str(row.get("words", ""))[:60],
                 str(row.get("writer", ""))[:80],
                 str(row.get("writer_facet", ""))[:24],
                 str(row.get("composer", ""))[:80],
                 str(row.get("composer_facet", ""))[:24],
                 str(row.get("keywords", ""))[:120],
                 str(row.get("nando_request", ""))[:80],
                 str(row.get("nando_request_how", ""))[:16],
                 str(row.get("nando", ""))[:80],
                 str(row.get("nando_how", ""))[:16],
                 str(row.get("nando_confidence", ""))[:8],
                 str(row.get("nando_ambiguous", ""))[:80],
                 str(row.get("key", ""))[:80],
                 str(row.get("nando_prior", ""))[:80],
                 str(row.get("nando_prior_source", ""))[:16],
                 str(row.get("writer_step", ""))[:12]))
            conn.execute("DELETE FROM category_audit WHERE at < ?",
                         (now - AUDIT_DAYS * 86400,))
            return True
        except Exception:
            log.exception("could not log a categorisation")
            return False

    def note_pictures(self, counts: dict, at: float = 0.0) -> bool:
        """Add one flush of picture-fit counts (§751): `counts` maps
        `(surface, kind, placed, overruled, keeps)` to how many pictures were
        served so. Rows older than `AUDIT_DAYS` go. Never raises."""
        now = at or time.time()
        try:
            conn = self._conn()
            for (surface, kind, placed, overruled, keeps), n in counts.items():
                conn.execute(
                    "INSERT INTO picture_fit (at, surface, kind, placed,"
                    " overruled, keeps, n) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (now, str(surface)[:16], str(kind)[:12], int(bool(placed)),
                     int(bool(overruled)), str(keeps)[:4], int(n)))
            conn.execute("DELETE FROM picture_fit WHERE at < ?",
                         (now - AUDIT_DAYS * 86400,))
            return True
        except Exception:
            log.exception("could not log picture fit")
            return False

    def picture_rows(self, since: float = 0.0) -> list[dict]:
        """The picture-fit counts since `since`, summed by kind of serve."""
        try:
            rows = self._conn().execute(
                "SELECT surface, kind, placed, overruled, keeps, SUM(n)"
                " FROM picture_fit WHERE at >= ?"
                " GROUP BY surface, kind, placed, overruled, keeps",
                (since,)).fetchall()
        except Exception:
            log.exception("could not read picture fit")
            return []
        names = ("surface", "kind", "placed", "overruled", "keeps", "n")
        return [dict(zip(names, r)) for r in rows]

    def audit_rows(self, since: float = 0.0, limit: int = 5000) -> list[dict]:
        """The logged categorisations since `since`, newest first."""
        try:
            rows = self._conn().execute(
                "SELECT at, origin, query, words, writer, writer_facet,"
                " composer, composer_facet, keywords, nando_request,"
                " nando_request_how, nando, nando_how, nando_confidence,"
                " nando_ambiguous, key, nando_prior, nando_prior_source"
                " FROM category_audit"
                " WHERE at >= ? ORDER BY at DESC LIMIT ?",
                (since, int(limit))).fetchall()
        except Exception:
            log.exception("could not read the categorisation audit")
            return []
        names = ("at", "origin", "query", "words", "writer", "writer_facet",
                 "composer", "composer_facet", "keywords", "nando_request",
                 "nando_request_how", "nando", "nando_how", "nando_confidence",
                 "nando_ambiguous", "key", "nando_prior", "nando_prior_source")
        return [dict(zip(names, r)) for r in rows]

    def report(self) -> dict:
        """What the tree currently holds. For a report, never for ranking."""
        by_depth: dict[int, int] = {}
        by_source: dict[str, int] = {}
        for node in self._nodes.values():
            by_depth[node.depth] = by_depth.get(node.depth, 0) + 1
            by_source[node.source] = by_source.get(node.source, 0) + 1
        return {
            "path": self.path,
            "nodes": len(self._nodes),
            "max_depth": max(by_depth) if by_depth else 0,
            "by_depth": dict(sorted(by_depth.items())),
            "by_source": dict(sorted(by_source.items())),
            "degraded": sum(1 for n in self._nodes.values() if n.degraded),
            "full": len(self._nodes) >= MAX_NODES,
        }


# --------------------------------------------------------------------------
# The seed
# --------------------------------------------------------------------------


def _seed_aliases() -> dict[str, str]:
    """`category_seed.ALIASES`, or {} if it cannot be read."""
    try:
        import category_seed

        return dict(getattr(category_seed, "ALIASES", {}) or {})
    except Exception:  # noqa: BLE001 - a vocabulary never takes the page away
        log.exception("could not read the category aliases")
        return {}


def apply_seed(store: "CategoryStore", at: float = 0.0) -> int:
    """Put the starter vocabulary in, and return how many nodes it added.

    Idempotent, cheap and safe to call on every boot: `mint` is idempotent on
    the phrase, so the second run adds nothing and the hundredth costs one
    pass over a dict. It writes no model call and reads nothing but
    `category_seed.SEED`.

    Three things it deliberately does **not** do, each of which would turn a
    floor under the vocabulary into a ceiling on it:

    * **It never reparents.** `mint` on an existing node leaves its parent
      alone, which is what this relies on: once the placer has moved
      `college football` under a level somebody's searches produced, a later
      boot must not drag it back to where this file guessed it went. The seed
      is where the tree *starts*, not where it is held.
    * **It never refreshes what it did not add.** A node that already exists
      is left entirely alone - not touched, not counted, not given a
      `last_seen`. Bumping `last_seen` on every boot would make the whole
      vocabulary immortal, because a process restart would look exactly like
      somebody being interested in something.
    * **It claims no listeners and no uses.** A seeded node has never been
      searched for by anybody and says so, so `tools/categories_report.py`
      can tell a vocabulary that was declared from one that was learned -
      `MIN_LISTENERS` is the whole spam control and a seed that inflated
      those counts would be lying about the one number that matters.

    Failures are swallowed by `mint` itself, which returns None rather than
    raising. That is the right shape here for the reason
    `episode_intelligence` states: this layer adds resolution and must never
    be able to subtract availability. A seed that could not be written leaves
    a deployment ranking exactly as it did before this file existed.
    """
    import category_seed

    # One reload for the whole seed rather than one a row (§797). Only the
    # real store takes `reload`; anything else is minted as before.
    batched = isinstance(store, CategoryStore)
    minted = []
    for phrase, parent in category_seed.rows():
        phrase = normalise(phrase)
        if store.get(phrase) is not None:
            continue
        if batched:
            if store.mint(phrase, parent_id=parent, source=SOURCE_SEED,
                          at=at, reload=False):
                minted.append(phrase)
        elif store.mint(phrase, parent_id=parent, source=SOURCE_SEED, at=at):
            minted.append(phrase)
    if batched and minted:
        store.reload()
        minted = [phrase for phrase in minted if store.get(phrase) is not None]
    return len(minted) + apply_owner(store, at)


def apply_owner(store: "CategoryStore", at: float = 0.0) -> int:
    """The owner's additions and placements (§585), put back where a wipe or
    a fresh database lost them; removals need nothing, since `mint` refuses
    them. Idempotent, run after the seed at every boot. Returns nodes added."""
    decisions = getattr(store, "owner_decisions", None)
    if decisions is None:
        return 0
    added = 0
    pending = {k: v for k, v in decisions().items() if v[0] in ("added", "placed")}
    # Parents before children, without knowing the order: a pass that adds
    # nothing new ends it.
    for _ in range(len(pending) + 1):
        progress = False
        for phrase, (action, parent) in list(pending.items()):
            if parent and parent not in _facet_slugs() and store.get(parent) is None:
                continue
            node = store.get(phrase)
            if node is None and action == "added":
                if store.mint(phrase, parent_id=parent, source=SOURCE_OWNER, at=at):
                    added += 1
            elif node is not None and node.parent_id != parent:
                store.reparent(phrase, parent)
            pending.pop(phrase)
            progress = True
        if not progress:
            break
    # The owner's display names (§827) on whatever was just re-minted.
    labels = getattr(store, "labels", None)
    if added and labels is not None:
        for node_id, label in labels().items():
            node = store.get(node_id)
            if node is not None and node.label != label:
                store.set_label(node_id, label)
        store.reload()
    return added


def holds(tree, node: str) -> bool:
    """Whether `node` is somewhere an episode can be filed: one of the eight
    facets, or a node the tree holds. **The one answer to "is this node
    real?"** (§555). The facets are the tree's roots and never rows in it
    (`mint`), and Nando's last step files at one ("broader, never wrong"),
    so a check written as `tree.get(node) is None` alone calls every facet
    dead - Keith's false URGENT for `science` and `world` (§552), and a
    re-file that would have unfiled every fact kept at a facet. Takes any
    object with `get` (tests hand in a dict); never raises."""
    if not node:
        return False
    import topics

    if node in topics.FACETS:
        return True
    try:
        return tree is not None and tree.get(node) is not None
    except Exception:  # noqa: BLE001 - "not held" is the safe answer
        return False


def node_stats(rows, heard) -> dict:
    """{node: {"made", "heard", "listens", "origins"}} from the kept episodes
    (`(node, question, origin)`, `ScriptCache.node_rows`) and who heard what
    (`(listener, normalised question)`, `EventStore.heard_since`) - §717.

    `made` is every kept episode filed there; `heard` how many of them at
    least one listener heard past the threshold (§433: 30s/30% or a finish);
    `listens` how many listener-episode pairs that was; `origins` which
    surface wrote them (search, myfam = the rails edition, dailyfam,
    startup, push, archive = an older version a rewrite kept...).

    An episode is a question, as on the crowd rows: `made` counts every kept
    row, but `heard` and `listens` count each question **once** per node. A
    rewrite archives the old row under the same question (§173), so counting
    rows would call every copy of a game written 37 times heard the moment
    one listener heard it - hiding exactly the waste this view is for
    (§718)."""
    import topics

    listeners: dict = {}
    for _user, question in heard or ():
        listeners[question] = listeners.get(question, 0) + 1
    out: dict = {}
    counted: dict = {}
    for node, question, origin in rows or ():
        if not node:
            continue
        got = out.setdefault(node, {"made": 0, "heard": 0, "listens": 0, "origins": {}})
        got["made"] += 1
        norm = topics._norm_question(question)  # noqa: SLF001
        n = listeners.get(norm, 0)
        if n and norm not in counted.setdefault(node, set()):
            counted[node].add(norm)
            got["heard"] += 1
            got["listens"] += n
        key = origin or "unknown"
        got["origins"][key] = got["origins"].get(key, 0) + 1
    return out


def _merge_origins(into: dict, more: dict) -> dict:
    for k, v in (more or {}).items():
        into[k] = into.get(k, 0) + int(v)
    return into


def outline(store, episodes: Optional[dict] = None,
            stats: Optional[dict] = None) -> dict:
    """The whole tree as the admin page draws it (11.12): the eight facets,
    each with its nodes nested beneath, every node with where it came from
    and how many kept episodes Nando filed under it (`episodes`, its own)
    and under it and everything below (`total`). Read-only; never raises.

    A facet is a root, not a row (`mint`), so its own count is episodes
    filed at the facet itself - Nando's last step - beside its branches'.
    A node whose parent the tree no longer holds cannot be placed, and is
    counted under `orphans` rather than silently left out.

    `stats` (`node_stats`, §717) adds, beside the counts, how many of those
    episodes were heard (`heard` / `heard_total`), by how many listens, and
    which surface wrote them (`origins`, rolled up like `total`).
    """
    import topics

    episodes = dict(episodes or {})
    stats = dict(stats or {})

    def own_stats(node_id: str) -> tuple:
        got = stats.get(node_id) or {}
        return (int(got.get("heard", 0)), int(got.get("listens", 0)),
                dict(got.get("origins") or {}))

    def rolled(own: tuple, children: list) -> dict:
        heard, listens, origins = own
        for c in children:
            heard += c["heard_total"]
            listens += c["listens_total"]
            _merge_origins(origins, c["origins"])
        return {"heard": own[0], "heard_total": heard,
                "listens_total": listens, "origins": origins}
    try:
        nodes = store.nodes()
    except Exception:  # noqa: BLE001 - an admin view, never a broken page
        log.exception("could not read the category tree for its outline")
        nodes = {}
    facets = list(topics.TAG_LABELS)
    kids: dict[str, list] = {}
    orphans = 0
    for node in nodes.values():
        if node.parent_id in nodes or node.parent_id in facets:
            kids.setdefault(node.parent_id, []).append(node)
        else:
            orphans += 1

    def branch(node_id: str, seen: frozenset) -> list:
        out = []
        for node in kids.get(node_id, ()):
            if node.id in seen:          # a cycle: drawn once, never walked
                continue
            children = branch(node.id, seen | {node.id})
            own = int(episodes.get(node.id, 0))
            out.append({"id": node.id, "label": node.label, "source": node.source,
                        "listeners": node.listeners, "uses": node.uses,
                        "episodes": own,
                        "total": own + sum(c["total"] for c in children),
                        "size": 1 + sum(c["size"] for c in children),
                        **rolled(own_stats(node.id), children),
                        "children": children})
        out.sort(key=lambda c: (-c["total"], -c["size"], c["id"]))
        return out

    drawn = []
    for facet in facets:
        children = branch(facet, frozenset({facet}))
        own = int(episodes.get(facet, 0))
        drawn.append({"id": facet, "label": topics.TAG_LABELS[facet],
                      "episodes": own,
                      "total": own + sum(c["total"] for c in children),
                      "size": sum(c["size"] for c in children),
                      **rolled(own_stats(facet), children),
                      "children": children})
    everywhere: dict = {}
    for f in drawn:
        _merge_origins(everywhere, f["origins"])
    sources: dict[str, int] = {}
    for node in nodes.values():
        sources[node.source] = sources.get(node.source, 0) + 1
    return {"facets": drawn, "nodes": len(nodes), "orphans": orphans,
            "sources": sources, "episodes": sum(f["total"] for f in drawn),
            "heard": sum(f["heard_total"] for f in drawn),
            "listens": sum(f["listens_total"] for f in drawn),
            "origins": everywhere,
            "max_depth": max((n.depth for n in nodes.values()), default=0)}


def seed_report(store: "CategoryStore") -> dict:
    """How much of the tree was declared and how much was learned.

    The number worth watching is `learned`: a deployment whose vocabulary is
    still all seed is one where either nothing is being searched for or the
    sweep has quietly stopped, and those look identical from a node count.
    """
    nodes = store.nodes().values()
    seeded = sum(1 for n in nodes if n.source == SOURCE_SEED)
    return {
        "seeded": seeded,
        "learned": len(list(nodes)) - seeded,
        "seed_available": len(_seed_rows()),
    }


def _seed_rows() -> list:
    """`category_seed.rows()`, or an empty list if it cannot be read.

    Wrapped because `seed_report` is called by `/api/health`, and a report
    that can 500 is a report that takes the health page down with it.
    """
    try:
        import category_seed

        return category_seed.rows()
    except Exception:  # noqa: BLE001 - a count is never load-bearing
        log.exception("could not read the category seed")
        return []


# --------------------------------------------------------------------------
# Growth
# --------------------------------------------------------------------------
#
# Everything below reads what the app already collects and writes nodes. It
# runs in the background sweep beside the story refresh, never on a read.

#: Words that break a phrase, on top of the ones `familiar_words` already
#: filters.
#:
#: The two lists are doing different jobs and the difference showed up
#: immediately. `familiar_words` asks *has this listener ever said this word*,
#: where "night" is a perfectly good signal and costs nothing. This asks *is
#: this a subject worth being a category*, and "last night" is not - it is
#: when something happened, it appears in thousands of questions, and three
#: people asking about three unrelated things last night would have minted it
#: as a branch of the vocabulary.
#:
#: **Extended rather than copied.** `_stopwords()` unions this with
#: `topics.FAMILIAR_STOPWORDS`, so the two cannot disagree about the shared
#: half the first time somebody adds a word to one of them.
PHRASE_STOPWORDS = frozenset("""
actually again ago already always another anybody anyone anything back begin
beginning behind better biggest change changed changes coming currently day
days deal doing else end ending essentially even ever every everybody
everyone everything explain explained explaining fully further future general
generally get getting give given go goes going got happen happened happening
happens help history hour hours know known last late later latest less let
long look looking lot main mainly major many matter matters mean means might
moment month months morning much need needs never news next night nights
nobody nothing now number often old once ongoing overall part parts past
people perhaps place put quick quickly rather real really reason reasons
recent recently right said say saying says second see seem seems several
short show shown side simple simply since situation something sometimes soon
sort start started starting state still story stories take taken talk talking
tell telling thing things think thinking though thought three time times
today told tomorrow tonight took top total truly turn turned two understand
update updated updates upcoming use used using usually want wanted week weeks
well whole work working world worth would year years yesterday yet
""".split())


def _stopwords() -> frozenset[str]:
    """Both lists, unioned. Lazily, because `topics` imports this module."""
    import topics
    return topics.FAMILIAR_STOPWORDS | PHRASE_STOPWORDS


def phrases_in(text: str) -> list[str]:
    """Candidate subjects in one piece of text, longest first.

    Runs of non-stopwords, up to `MAX_PHRASE_WORDS` long, plus every shorter
    run inside them. "what happened with the cincinnati bengals last night"
    yields `cincinnati bengals`, `cincinnati` and `bengals` - the stopwords
    break the run, so "with the" and "last night" never become subjects.

    Longest first because that is the order `promote` wants: a longer phrase
    is a more specific claim, and when both survive the threshold the shorter
    one becomes the parent.
    """
    stop = _stopwords()
    runs: list[list[str]] = [[]]
    for word in _WORD.findall(str(text or "").lower()):
        if len(word) < MIN_WORD or word.isdigit() or word in stop:
            runs.append([])
        else:
            runs[-1].append(word)
    out: list[str] = []
    for run in runs:
        for size in range(min(len(run), MAX_PHRASE_WORDS), 0, -1):
            for start in range(len(run) - size + 1):
                out.append(" ".join(run[start:start + size]))
    # De-duplicated keeping first sight, so the longest form of a repeated
    # phrase is the one that survives the ordering.
    seen: set[str] = set()
    return [p for p in out if not (p in seen or seen.add(p))]


def candidates(texts: Iterable[tuple[str, str]]
               ) -> dict[str, tuple[set[str], set[str]]]:
    """`{phrase: ({listener, ...}, {wording, ...})}`.

    Two sets rather than two counts, because both thresholds are about
    *distinctness*. One person searching the same thing forty times must not
    clear `MIN_LISTENERS`, and forty repeats of one sentence must not clear
    `MIN_TEXTS` - a count would let either through.

    The wording is the normalised whole text, so "What happened with the
    Bengals?" and "what happened with the bengals" are one wording, which is
    what they are.
    """
    out: dict[str, tuple[set[str], set[str]]] = {}
    for user_id, text in texts:
        wording = normalise(text)
        for phrase in phrases_in(text):
            users, wordings = out.setdefault(phrase, (set(), set()))
            users.add(user_id or "")
            wordings.add(wording)
    return out


def _drop_subsumed(seen: dict[str, tuple[set[str], set[str]]]) -> set[str]:
    """Phrases that never appear except inside a longer one.

    `federal reserve interest` turns up in exactly the questions
    `federal reserve interest rate` turns up in, said by exactly the same
    people - so it is not a second subject, it is the same subject with a
    word missing. Keeping it would put a node in the tree that can never
    match anything its parent does not already match, and would make every
    such episode score as though two different things about it were relevant.

    A phrase survives if it appears *anywhere* its longer form does not. That
    is what keeps "federal reserve" - which people also ask about without
    mentioning rates - and drops the run of fragments around it.

    **Bucketed by support, because the obvious version does not finish.**
    Comparing every pair is O(n^2), and a sweep reads up to 20,000 texts,
    which on a measured run produced 52,930 candidate phrases - 2.8 billion
    comparisons, ninety-one seconds. This function runs inside the background
    sweep, so that is ninety-one seconds of blocked event loop on a browse
    page, once an hour, with nothing anywhere saying why.

    The rule itself is what makes the fix free: subsumption requires the two
    phrases to have *identical* support, so phrases with different support can
    never be paired and never need comparing. Grouping by support first leaves
    only the handful of phrases that came from the same run, and the answer is
    exactly the same one the pairwise version gave.
    """
    buckets: dict[tuple, list[str]] = {}
    for phrase, (users, wordings) in seen.items():
        buckets.setdefault((frozenset(users), frozenset(wordings)),
                           []).append(phrase)
    dropped: set[str] = set()
    for group in buckets.values():
        if len(group) < 2:
            continue
        by_words = {p: frozenset(p.split()) for p in group}
        for phrase, words in by_words.items():
            for longer, longer_words in by_words.items():
                if longer is not phrase and words < longer_words:
                    dropped.add(phrase)
                    break
    return dropped


def facet_hint(text: str) -> str:
    """The facet a phrase's own sightings point at, or "".

    The keyless parent. `topics.tags_for_text` already maps free text onto
    the eight facets, and a phrase that keeps turning up in queries about
    sport belongs under sport - which is a worse answer than a model's and a
    much better one than none, and it is the answer this layer degrades to.
    """
    import topics
    facets = topics.facets_only(topics.tags_for_text(text))
    return facets[0] if facets else ""


def _containment_parent(store: "CategoryStore", phrase: str) -> str:
    """The most specific existing node whose words this phrase contains.

    `cincinnati bengals` under `bengals` if `bengals` is already a node. A
    strict subset, so a phrase is never its own parent, and the longest
    candidate wins because it is the most specific true statement available.

    This is the keyless half of the hierarchy and it is honest about what it
    is: it discovers that one subject is a narrowing of another, and it
    cannot invent the level between them. Nothing about reading what people
    typed produces "American Football" when nobody typed it - only the model
    pass does that, and this is what the tree looks like until it runs.
    """
    words = frozenset(phrase.split())
    best, best_len = "", 0
    for node in store.nodes().values():
        if node.words < words and len(node.words) > best_len:
            best, best_len = node.id, len(node.words)
    return best


def promote(store: "CategoryStore", texts: Iterable[tuple[str, str]],
            always: Iterable[str] = (), source: str = SOURCE_SEARCH,
            now: Optional[float] = None, limit: int = MAX_NEW_PER_SWEEP,
            written: Iterable[tuple[str, str]] = (),
            single_words: bool = True, grow: bool = True,
            evidence: Optional[dict] = None) -> list[Node]:
    """Mint whatever the log now says is a subject. The keyless sweep.

    §826: with `grow` False (`CATEGORIES_GROW=0`, the default) nothing is
    minted. Every phrase that would have been is noted as a candidate
    (`CategoryStore.candidate_note`) with its evidence - the people behind
    it and, from `evidence` (phrase -> (episodes, keys), `writer_subjects`'
    count), the episodes the writer filed under its words - for the
    screening agent and the owner. Returns [] then.

    `texts` is `(listener, text)` - searches, shares, saves, typed interests -
    and a phrase needs `MIN_LISTENERS` different people behind it. `always`
    bypasses that: a live story's subject has already been judged worth
    composing a tile about by the story pool, on evidence from four live
    sources, which is a stronger statement than three listeners typing the
    same words.

    **Shortest first.** A phrase minted now is a candidate parent for a
    longer one minted in the same sweep, so `bengals` has to exist before
    `cincinnati bengals` can be put under it. Sorting the other way produces
    a flat list of orphans that the next sweep cannot repair, because
    `mint` deliberately never moves an existing node's parent.

    `written` is `(phrase, facet)` from `writer_subjects` (§235): categories
    the writer gave on `WRITER_MIN_EPISODES` episodes that the tree could
    not place. Trusted like `always` - the writer read the research - and
    minted as `SOURCE_WRITER` under the facet its episodes' questions
    pointed at, unless containment finds a closer parent.

    `single_words` False (§599): one word that only searches support -
    "company", "development" - is held back. It is the shape most of the
    junk in the first reviewed tree took, and a lone word is the one a
    reader cannot tell from a subject without asking what it means; the
    sweep passes False when no placer will be asked, so with no key such a
    word waits rather than growing unchecked. A story's subject and the
    writer's words are never held.
    """
    now = time.time() if now is None else now
    texts = list(texts)
    written_facets: dict[str, str] = {}
    for phrase, facet in written or ():
        phrase = normalise(phrase)
        if phrase and not store.get(phrase) and phrase not in written_facets:
            written_facets[phrase] = facet or ""
    seen = candidates(texts)

    # Which facet each phrase's own sightings point at. Collected here rather
    # than in `candidates` because it needs the text, and `candidates` is
    # worth keeping as the one countable thing it is.
    votes: dict[str, dict[str, int]] = {}
    for _user, text in texts:
        facet = facet_hint(text)
        if not facet:
            continue
        for phrase in phrases_in(text):
            votes.setdefault(phrase, {})[facet] = (
                votes.setdefault(phrase, {}).get(facet, 0) + 1)

    redundant = _drop_subsumed(seen)
    eligible = [(p, users) for p, (users, wordings) in seen.items()
                if len(users) >= MIN_LISTENERS and len(wordings) >= MIN_TEXTS
                and p not in redundant and not store.get(p)
                and (single_words or len(p.split()) > 1)]
    always_set: set[str] = set()
    for phrase in always:
        phrase = normalise(phrase)
        always_set.add(phrase)
        if phrase and not store.get(phrase):
            # A story's subject bypasses both thresholds. It has already been
            # judged worth composing a tile about, from four live sources, by
            # the one layer in this app whose job is deciding what is being
            # widely reported - which is a stronger statement than three
            # people typing similar words.
            eligible.append((phrase, seen.get(phrase, (set(), set()))[0]))
    for phrase in written_facets:
        eligible.append((phrase, seen.get(phrase, (set(), set()))[0]))

    # Shortest first, then the ones the most people said. De-duplicated,
    # because `always` can name something the texts also cleared.
    ordered, listed = [], set()
    for phrase, users in sorted(eligible,
                                key=lambda pair: (len(pair[0].split()),
                                                  -len(pair[1]), pair[0])):
        if phrase not in listed:
            listed.add(phrase)
            ordered.append((phrase, users))

    if not grow:
        evidence = evidence or {}
        for phrase, users in ordered:
            from_writer = phrase in written_facets and phrase not in always_set
            facet = (written_facets.get(phrase) or "") if from_writer else ""
            if not facet:
                facet_votes = votes.get(phrase, {})
                facet = (max(sorted(facet_votes), key=lambda f: facet_votes[f])
                         if facet_votes else "")
            made, keys = evidence.get(phrase, (0, ()))
            store.candidate_note(
                phrase,
                SOURCE_WRITER if from_writer
                else SOURCE_STORY if phrase in always_set else source,
                facet=facet, episodes=made, people=len(users), keys=keys,
                at=now)
        return []

    minted: list[Node] = []
    for phrase, users in ordered:
        if len(minted) >= limit:
            break
        parent = _containment_parent(store, phrase)
        if not parent and written_facets.get(phrase):
            parent = written_facets[phrase]
        if not parent:
            facet_votes = votes.get(phrase, {})
            parent = (max(facet_votes, key=lambda f: facet_votes[f])
                      if facet_votes else "")
        from_writer = phrase in written_facets and phrase not in always_set
        # §826: a story's subject is a story's, not a search's - it is never
        # declined (`DECLINABLE`), as §599 always said it was not.
        node = store.mint(phrase, parent_id=parent,
                          source=(SOURCE_WRITER if from_writer
                                  else SOURCE_STORY if phrase in always_set
                                  else source),
                          listeners=len(users), uses=len(users), at=now,
                          degraded=True)
        if node:
            minted.append(node)
    return minted


def writer_phrase(words: str) -> str:
    """The writer's category words as a phrase the tree can hold, or "".

    Short words and digits go, as `match` skips them inside a run, so
    "Strait of Hormuz" is `strait hormuz` and still matches the words as
    written; stopwords at either end go ("the federal reserve"). Longer
    than `MAX_PHRASE_WORDS` after that is a sentence, not a subject."""
    stop = _stopwords()
    kept = [w for w in normalise(words).split()
            if len(w) >= MIN_WORD and not w.isdigit()]
    while kept and kept[0] in stop:
        kept.pop(0)
    while kept and kept[-1] in stop:
        kept.pop()
    if not kept or len(kept) > MAX_PHRASE_WORDS:
        return ""
    return " ".join(kept)


def writer_subjects(store: "CategoryStore", resolve,
                    since: float = 0.0,
                    min_episodes: int = WRITER_MIN_EPISODES,
                    counts: Optional[dict] = None
                    ) -> list[tuple[str, str]]:
    """Categories the writer named that the tree still cannot place (§235).

    Read from the categorisation audit (§209): every written episode's own
    `<<CATEGORY:>>` words. A phrase qualifies when the writer gave it on
    `min_episodes` different questions and `resolve` - the exact reader,
    `stories.resolve_category(..., near=False)` - still places none of
    them against the tree as it is now - or on one, when the phrase is
    confident (`WRITER_MIN_EPISODES_CONFIDENT`, §751). Returns `(phrase, facet)`, the
    facet being the one its episodes' questions pointed at most often
    (`facet_hint`), or "". Never raises; never a model call.

    `counts`, when given, is filled with phrase -> (episodes, cache keys)
    for every phrase returned (§826's candidate evidence)."""
    try:
        rows = store.audit_rows(since=since)
    except Exception:  # noqa: BLE001 - a source, never a failed sweep
        log.exception("could not read the categorisation audit")
        return []
    queries: dict[str, set[str]] = {}
    episode_keys: dict[str, list[str]] = {}
    facets: dict[str, dict[str, int]] = {}
    hinted: set[str] = set()
    placed: dict[str, bool] = {}
    for row in rows:
        words = (row.get("words") or "").strip()
        if not words:
            continue
        if words not in placed:
            try:
                placed[words] = bool(resolve(words))
            except Exception:  # noqa: BLE001
                placed[words] = True
        if placed[words]:
            continue
        phrase = writer_phrase(words)
        if not phrase or phrase in _reserved_slugs():
            continue
        queries.setdefault(phrase, set()).add(normalise(row.get("query", "")))
        if row.get("key"):
            episode_keys.setdefault(phrase, []).append(str(row["key"]))
        hint = facet_hint(row.get("query", "") or "")
        if hint:
            hinted.add(phrase)
        facet = hint or ((row.get("keywords") or "").split() or [""])[0]
        if facet:
            votes = facets.setdefault(phrase, {})
            votes[facet] = votes.get(facet, 0) + 1
    out = []
    for phrase, asked in sorted(queries.items(),
                                key=lambda kv: (-len(kv[1]), kv[0])):
        if store.get(phrase):
            continue
        votes = facets.get(phrase, {})
        facet = max(sorted(votes), key=lambda f: votes[f]) if votes else ""
        # §751: one episode is enough for a confident phrase - two words or
        # more, and a facet its question itself points at (`facet_hint`;
        # the keyword map's fallback names a facet for nearly anything).
        # Only at the default bar: a caller asking for more gets more.
        needed = min_episodes
        if (phrase in hinted and len(phrase.split()) > 1
                and min_episodes == WRITER_MIN_EPISODES):
            needed = WRITER_MIN_EPISODES_CONFIDENT
        if len(asked) < needed:
            continue
        out.append((phrase, facet))
        if counts is not None:
            counts[phrase] = (len(asked),
                              tuple(dict.fromkeys(episode_keys.get(phrase, ()))))
    return out


# --------------------------------------------------------------------------
# Deepening: the levels nobody typed
# --------------------------------------------------------------------------

PLACER_SYSTEM = (
    "You organise subjects into a hierarchy for a podcast recommender. "
    "You are given subjects people actually searched for, and the top-level "
    "categories they must hang under. For each subject, return the full path "
    "from the top-level category down to it, inventing the intermediate "
    "levels that a person would recognise.\n\n"
    "Rules:\n"
    "- The first element of every path is one of the given top-level "
    "categories, exactly as spelled.\n"
    "- The last element is the subject, exactly as given.\n"
    "- Intermediate levels are ordinary lower-case names a listener would "
    "recognise ('american football', 'central banking'), never codes and "
    "never more than four words.\n"
    "- Two to five elements. Do not pad a path to make it deeper; a subject "
    "that really does sit directly under its category gets a path of two.\n"
    "- State nothing about the world. You are naming categories, not "
    "reporting events: no results, no dates, no numbers.\n"
    "- If a subject is not a subject - a fragment, a verb, a piece of a "
    "question, or an everyday word that names no particular thing on its own "
    "('company', 'development', 'update', 'season', 'plan') - give it no "
    "path: list it in not_subjects, spelled exactly as given. A real subject "
    "that is one word ('bitcoin', 'dressage', 'nvidia') is a subject."
)

PLACER_SCHEMA = {
    "type": "object",
    "properties": {
        "paths": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "subject": {"type": "string"},
                    "path": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["subject", "path"],
                "additionalProperties": False,
            },
        },
        # §599: what the placer says is not a subject. Taken out of the tree
        # and never minted from searches again (`CategoryStore.decline`).
        "not_subjects": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["paths", "not_subjects"],
    # The API refuses a structured-output schema with an object that does not
    # say this explicitly (400 invalid_request_error), and a refused placer
    # is a sweep that places nothing - every subject keeps its keyless
    # parent. Both objects, not only the outer one. PROBLEMS.md §130.
    "additionalProperties": False,
}


def build_placer_prompt(subjects: list[str], facets: list[str]) -> str:
    """What the model is asked. Subjects and roots, and nothing else.

    Deliberately carries no listener, no counts and no episode text. This
    call decides *where a word belongs in a vocabulary*, which is a question
    about language rather than about anybody's taste - and a prompt that
    carried who searched for what would make the shared tree a per-listener
    one by the back door.
    """
    lines = ["Top-level categories:"]
    lines += [f"- {facet}" for facet in facets]
    lines.append("")
    lines.append("Subjects to place:")
    lines += [f"- {subject}" for subject in subjects]
    return "\n".join(lines)


def _owner_placed(store, node_id: str) -> bool:
    check = getattr(store, "placed_by_owner", None)
    return bool(check and check(node_id))


def apply_paths(store: "CategoryStore", rows: Iterable[dict],
                now: Optional[float] = None) -> int:
    """Mint the intermediate levels and hang the subjects off them.

    The half that makes this a *tiered* vocabulary rather than a flat one.
    `sports / american football / nfl / cincinnati bengals` arrives as four
    strings; `american football` and `nfl` are minted because nobody ever
    typed them, and the subject is moved under the last of them.

    Separate from the call that produces the rows so it can be tested with no
    key and no network, which is the only way this path gets exercised in
    this repository at all.
    """
    now = time.time() if now is None else now
    facets = _facet_slugs()
    moved = 0
    for row in rows:
        subject = normalise((row or {}).get("subject", ""))
        path = [normalise(p) for p in (row or {}).get("path", ()) or ()]
        path = [p for p in path if p]
        if not subject or len(path) < 2:
            continue
        if store.get(subject) is None:
            # The model answered about something that is not in the tree.
            # Minting it here would let one malformed reply add subjects
            # nobody searched for, which is the one thing the listener
            # threshold exists to prevent.
            continue
        if path[-1] != subject or path[0] not in facets:
            # A path that does not start at a real root or end at the subject
            # it claims to place is not a path. Dropped rather than repaired:
            # guessing which end was wrong is how a tree acquires a branch
            # nobody can explain.
            continue
        parent = path[0]
        for level in path[1:-1]:
            if level in facets or level == subject:
                continue
            node = store.get(level) or store.mint(
                level, parent_id=parent, source=SOURCE_MODEL, at=now)
            if node is None:
                continue
            if (node.parent_id != parent and node.source == SOURCE_MODEL
                    and not _owner_placed(store, level)):
                store.reparent(level, parent)
            parent = level
        if _owner_placed(store, subject):
            # The owner put it where it is (§585); a model does not move it.
            continue
        if store.reparent(subject, parent):
            moved += 1
    return moved


def apply_declines(store: "CategoryStore", names: Iterable[str],
                   asked: Iterable[str], now: Optional[float] = None) -> int:
    """Take out what the placer said is not a subject (§599). Returns how many.

    Only names it was asked about - a reply cannot take out a node it was
    not shown - and only nodes grown from searches (`decline` refuses the
    rest), so the writer's words, a story's subject, the seed and the
    owner's nodes stand whatever a reply says."""
    asked_set = {normalise(a) for a in asked}
    gone = 0
    decline = getattr(store, "decline", None)
    if decline is None:
        return 0
    for name in names or ():
        name = normalise(name)
        if name and name in asked_set and decline(name, at=now or 0.0):
            gone += 1
    return gone


async def place(store: "CategoryStore", subjects: list[str],
                now: Optional[float] = None) -> int:
    """Ask a model where new subjects belong, and build the levels it names.

    One call for the batch, once per sweep, for the whole deployment - the
    economics `stories.compose` runs on, and the reason a growing vocabulary
    is affordable at all.

    **Never raises, and every failure leaves the tree exactly as it was.** No
    key, a timeout, a refusal, unreadable JSON, a path that does not start at
    a real root: all of them return 0 and the keyless parents stand. That is
    `episode_intelligence`'s rule - a layer that adds quality must not be able
    to subtract availability - and here the availability in question is the
    whole ranking vocabulary.
    """
    import asyncio
    import json

    import credentials
    from anthropic_client import build_async_client
    from config import settings

    now = time.time() if now is None else now
    subjects = [normalise(s) for s in subjects]
    subjects = [s for s in subjects if s and store.get(s)]
    if not subjects or not settings.categories_place:
        return 0

    import metering

    why = metering.model_refusal(settings.categories_model)
    if why:
        log.warning("category placer: CATEGORIES_MODEL refused (%s); "
                    "nothing is placed", why)
        return 0
    facets = sorted(_facet_slugs())
    try:
        client = build_async_client(credentials.active("ANTHROPIC_API_KEY"))
        response = await asyncio.wait_for(
            client.messages.create(
                model=settings.categories_model,
                max_tokens=settings.categories_max_tokens,
                system=PLACER_SYSTEM,
                output_config={
                    "effort": settings.categories_effort,
                    "format": {"type": "json_schema", "schema": PLACER_SCHEMA},
                },
                messages=[{"role": "user",
                           "content": build_placer_prompt(subjects, facets)}],
            ),
            timeout=float(settings.categories_place_timeout_seconds),
        )
    except asyncio.TimeoutError:
        log.warning("categories: the placer did not answer in %ss; %d subjects "
                    "keep their keyless parents",
                    settings.categories_place_timeout_seconds, len(subjects))
        return 0
    except Exception as exc:  # noqa: BLE001 - availability outranks diagnosis
        log.warning("categories: the placer failed (%s); %d subjects keep "
                    "their keyless parents", exc, len(subjects))
        return 0

    # The day's spend (§481): the placer's answer is folded in nowhere else.
    import metering

    metering.count_call("category placer", settings.categories_model,
                        getattr(response, "usage", None))
    if getattr(response, "stop_reason", "") == "refusal":
        log.warning("categories: the placer declined; keeping keyless parents")
        return 0
    try:
        text = next(b.text for b in response.content if b.type == "text")
        answer = json.loads(text) or {}
        rows = answer.get("paths") or []
        not_subjects = answer.get("not_subjects") or []
    except (StopIteration, AttributeError, ValueError, TypeError) as exc:
        log.warning("categories: the placer returned nothing readable (%s)", exc)
        return 0

    declined = apply_declines(store, not_subjects, subjects, now)
    if declined:
        log.info("categories: the placer declined %d searched words as not "
                 "subjects", declined)
    moved = apply_paths(store, rows, now)
    # A placed subject is no longer degraded: it is where a model put it
    # rather than where containment guessed. Done here rather than in
    # `apply_paths` so that function stays testable with no notion of what a
    # model is.
    for row in rows:
        subject = normalise((row or {}).get("subject", ""))
        node = store.get(subject)
        if node and node.degraded and node.parent_id:
            try:
                store._conn().execute(
                    "UPDATE categories SET degraded = 0 WHERE id = ?",
                    (subject,))
            except Exception:
                log.exception("could not clear degraded on %r", subject)
    store.reload()
    return moved


def _placer_ready() -> bool:
    """Whether this sweep's placer will be asked: on, and a key to ask with.
    A lone searched word is minted only then (§599), because the placer is
    what can say it is not a subject."""
    from config import settings
    if not settings.categories_place:
        return False
    try:
        import credentials
        return bool(credentials.active("ANTHROPIC_API_KEY"))
    except Exception:  # noqa: BLE001 - no key is the answer
        return False


async def sweep(store: "CategoryStore", texts: Iterable[tuple[str, str]],
                always: Iterable[str] = (), now: Optional[float] = None,
                written: Iterable[tuple[str, str]] = (),
                evidence: Optional[dict] = None) -> dict:
    """One full growth cycle: promote, place, prune. Never raises.

    Called from the same background task that refreshes the story pool, and
    never from a request. The whole of this module's cost lives here: one
    model call, two SQLite passes and a rebuild of an in-process index.
    """
    import asyncio

    from config import settings

    global _LAST_SWEEP
    now = time.time() if now is None else now
    if not settings.categories:
        return {"minted": 0, "placed": 0, "pruned": 0, "off": True}
    # Stamped before the work rather than after it. A sweep that fails should
    # wait its interval like any other, not retry on every page load - which
    # is how one broken model call becomes a request per browse.
    _LAST_SWEEP = now
    try:
        # **Off the event loop.** `promote` is pure CPU over every text in the
        # window, and this coroutine is started with `create_task` from
        # `/api/myfam` - so a slow pass here is not a slow sweep, it is a
        # stalled worker, and every episode and browse page behind it waits.
        #
        # The pass is fast now (see `_drop_subsumed`), and that is exactly why
        # this is worth keeping: it was ninety-one seconds before anybody
        # measured it, the fix was a bucketing change, and the next person to
        # add a rule here should not have to rediscover that the sweep shares
        # a thread with the product.
        grow = bool(settings.categories_grow)
        before = len(store.candidates(open_only=True)) if not grow else 0
        minted = await asyncio.to_thread(
            promote, store, texts, always=always, now=now,
            written=list(written or ()),
            single_words=_placer_ready() if grow else True,
            grow=grow, evidence=evidence)
        if not grow:
            # §826: nothing grew; the candidates wait for the screen and the
            # owner. Nothing is pruned either: a quiet leaf was dropped
            # because the sweep would mint it again, and with growth off
            # nothing would - its episodes and follows would point nowhere.
            # The owner removes categories (or the migration folds them).
            return {"minted": 0, "placed": 0, "pruned": 0,
                    "candidates": len(store.candidates(open_only=True)) - before,
                    "nodes": len(store.nodes())}
        placed = await place(store, [n.id for n in minted], now)
        pruned = await asyncio.to_thread(store.prune, now)
    except Exception:
        # A browse page that failed to load because the vocabulary sweep
        # raised would be a much worse product than one ranked on last
        # week's vocabulary.
        log.exception("the category sweep failed; the tree is unchanged")
        return {"minted": 0, "placed": 0, "pruned": 0, "failed": True}
    return {"minted": len(minted), "placed": placed, "pruned": pruned,
            "nodes": len(store.nodes())}
