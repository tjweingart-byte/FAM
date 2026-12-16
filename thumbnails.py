"""Episode thumbnails: one picture per branch of the category tree (§160).

## What this is

A browse tile used to carry one of nine line drawings, chosen by a hand-set
`icon` key - so the tile about short-form video showed a music note under
TECH. This replaces the drawing with a generated picture, and the unit that
gets a picture is **a node of the category tree, never an episode**:

    sports -> american football -> college football

has three pictures, and every episode the tree places under college football
shows the third. The cost therefore grows with the size of the vocabulary
(188 nodes at seed, `categories.MAX_NODES` at most) and not with episodes or
listeners - the same "one shared inventory" argument the script cache makes.

The word on the tile is the node's **facet** - SPORTS, TECH, MONEY - never
the node itself, so a picture of college football is still labelled SPORTS.

## How a picture is made

Three calls per attempt, and two of them are Claude:

1. **A scene, with no names in it.** Claude rewrites the node's path into one
   concrete scene of objects and places. No team, league, company, product,
   person or place names reach the image model, because naming a brand is
   what makes an image model draw its logo; this is the largest single lever
   on logos and it costs a fraction of a cent. Batched, one call for many
   nodes.
2. **Google's image model** paints it - Gemini 3.1 Flash Image since
   Imagen 4 was shut down (§164) - **shown the house style's reference
   pictures** (`thumbnail_style/`, §166) with every request. Words describe
   a look loosely and pictures are matched closely, the same reason
   `examples/` is the strongest lever on the scripts.
3. **Claude looks at the result** and answers six yes/no questions: a logo
   or emblem, readable text, a face or a real person, an identifiable real
   product, a pale border or faded edges, obsolete equipment (§167).
   Ordinary adults pass (§166, §169), and since §177 a scene has a person
   or a device in it only when its topic is about one. Since §169 a failure costs no second image by default: a border
   is cropped off in code, and anything else holds the picture for a person
   in `/admin/thumbnails` - never live. `THUMBNAILS_ATTEMPTS` above 1 buys a
   repaint on a logo, text, a real person or a real product. This is the
   only step that *catches* a logo rather than making one less likely.

A node whose subject is a real named thing (a team, a company) is also held
for a person to approve in `/admin/thumbnails` rather than going live on the
checker's word alone - `THUMBNAILS_REVIEW=flagged`, the default.

## Rules that are load-bearing

**Nothing here runs on a read path.** Generation happens in the category
sweep's background task or from `tools/thumbnails.py`; a browse page only
ever reads an in-process map of which nodes have an approved picture.

**A layer that adds quality must not subtract availability**
(`episode_intelligence`'s rule). No key, a timeout, a refusal, a filtered
image, unreadable JSON: every one leaves the tile drawing exactly what it
drew before, and says so in the row's `reason` and on `/api/health`.

**Opened lazily.** A browse page asks this module about every tile, and a
read must not be what creates a database on a machine that never generated a
picture (the trending bank's rule, §139).
"""
from __future__ import annotations

import asyncio
import base64
import categories
import hashlib
import image_store
import io
import json
import logging
import os
import re
import sqlite3

import db as store_db
import threading
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Iterable, Optional
from urllib.parse import quote, unquote

from paths import data_path

log = logging.getLogger(__name__)

STATUS_APPROVED = "approved"
STATUS_REVIEW = "review"
STATUS_REJECTED = "rejected"
STATUS_FAILED = "failed"
STATUSES = (STATUS_APPROVED, STATUS_REVIEW, STATUS_REJECTED, STATUS_FAILED)

#: What a tile shows the picture at, and what is stored. A rail card is 150px
#: wide; 480 covers a 3x phone screen with nothing to spare, and a 4:3 WebP at
#: this size is ~20-40 KB - so a full tree is well under 100 MB.
STORED_WIDTH, STORED_HEIGHT = 480, 360
#: What the checker is shown. Larger than what is stored, because a logo small
#: enough to miss at 480px is still a logo.
CHECK_WIDTH = 768

#: The look every picture shares, in words (§166: vintage watercolour, from the
#: owner's reference pictures). The pictures themselves travel with every
#: Gemini request (`style_references`) and carry most of the look; this is
#: what an Imagen model, which takes no reference, has to go on, and what
#: names the look for Gemini beside the pictures. Change it and regenerate,
#: never edit it per node.
#: Exclusions are written as what the picture *is* ("plain unmarked
#: surfaces") rather than what it is not, because a model with no negative
#: prompt tends to draw the thing a sentence says to leave out.
HOUSE_STYLE = (
    "Vintage-style watercolour and gouache painting: the brushwork and ink "
    "linework are mid-century, and anything made by people in it is "
    "modern. Rich, fairly saturated colour in mid and deep tones with "
    "firm shadows; nothing washed out or pastel. The light, weather and "
    "time of day are the scene's own. Full-bleed: the painted scene fills "
    "the whole frame and runs off all four edges at full strength, like a "
    "cropped detail of a larger painting, with sky, ground, water or wall "
    "painted right to every edge. One clear subject. Plain unmarked "
    "surfaces throughout, wordless and symbol-free, with calm, "
    "expressionless faces on anyone shown."
)

#: Said to Gemini between the reference pictures and the scene, so it takes
#: the look from them and the subject from the scene - an image model shown
#: a golf course and asked for a stock exchange otherwise paints a bit of both.
STYLE_REFERENCE_NOTE = (
    "The pictures above show the house style only: take their medium, "
    "brushwork, colour depth and ink linework, painted right to every edge "
    "of the frame. Take nothing else from them - their subject, objects, "
    "setting, sky, light and composition belong to them. Paint only what "
    "this scene describes, with today's equipment wherever equipment "
    "appears:"
)

WRITER_SYSTEM = (
    "You write scene descriptions for an image model that paints podcast "
    "episode covers. Each input is a topic path from broad to specific, like "
    "'sports > american football > college football'. For each one, write a "
    "single concrete visual scene (at most 40 words) that someone would "
    "recognise as that topic.\n\n"
    "Hard rules, because the image model draws whatever is named:\n"
    "- Name no team, league, club, company, brand, product, publication, "
    "person, character or country. Describe a generic equivalent instead: "
    "'an American football stadium at dusk' rather than any team's, 'a "
    "smartphone' rather than any maker's.\n"
    "- A place is painted as its real geography, never by its name "
    "(§235). When the path names a country, region, city or waterway, "
    "paint what is true of that place and of the deepest subject in the "
    "path - its terrain, coastline, climate, waterways, architecture and "
    "what moves through it - without writing the name: 'a narrow strait "
    "between arid mountains, crowded with oil tankers at dusk', not a "
    "generic desert. Never a flag, a map or a border line.\n"
    "- A local subject - one under 'local news', a town's council or "
    "schools, its food scene, its restaurants, its events, its businesses "
    "or its high school sports - is painted as an ordinary present-day "
    "small town: a main street of shopfronts and restaurants, a town hall, "
    "a school, a playing field under lights, whichever the subject is. "
    "Never a globe, a map or the view from space.\n"
    "- Paint what the topic is actually about, and only that. Many topics "
    "are best as a place, a landscape, a building, nature, food, an animal "
    "or a single object, with no people and no devices in them. Put a "
    "person in the scene only when the topic is about people doing "
    "something, and a phone, laptop or screen only when the topic is about "
    "that technology - never as a default prop.\n"
    "- Whatever equipment, vehicles or technology do appear are as they are "
    "TODAY: current sports equipment, modern stadiums and courts, today's "
    "cars and aircraft. The painting style is vintage; the contents are "
    "not. Never an obsolete object standing in for the topic - no old "
    "radios, rotary phones, typewriters, film cameras, wooden rackets, "
    "leather footballs, ticker tape or classic cars.\n"
    "- Vary the pictures. Choose a setting, viewpoint and light that suit "
    "each topic rather than a formula: indoors or outdoors, close-up detail "
    "or wide view, street level or from above; morning, noon, golden hour, "
    "dusk, night under lamps, overcast, rain or snow. Never default to a "
    "sunlit desk or table by a window.\n"
    "- Any people are ordinary present-day adults in plain clothes with "
    "calm, neutral, expressionless faces, facing any way. Never a real or "
    "famous person, a child, or anyone in a team kit or uniform.\n"
    "- Describe only what IS in the picture. Never mention a thing by "
    "saying it is absent ('chalkboard-free', 'no signs', 'without logos'): "
    "the image model draws every object a scene names.\n"
    "- Leave out anything that carries writing: signs, chalkboards, "
    "newspapers, book spines, price tags, scoreboards, jerseys, flags, "
    "labels. Screens, monitors and phones show only abstract glowing colour, "
    "never charts, numbers or words.\n"
    "- Make every topic in the batch look different from the others: no "
    "two share a setting, viewpoint or time of day where it can be "
    "helped.\n"
    "- A path ending in '#N' (e.g. 'sports > football #3') asks for one "
    "more picture of a topic that already has pictures, and may list what "
    "they show after '|'. Paint a different part of the same topic - a "
    "different subject within it, setting, viewpoint and light - that "
    "shares no main object with the pictures listed. Its `node` is the last "
    "part with its number, e.g. 'football #3'.\n\n"
    "Set paintable to false, and still write a short scene, only when the "
    "last part of the path, read together with the path before it, is not a "
    "subject someone would listen to an episode about: a filler or function "
    "word ('please', 'things'), a fragment, or a slur or other offensive "
    "term. A broad subject ('world', 'money', 'business > price') is "
    "paintable. It is then skipped and costs nothing; everything else is "
    "true.\n\n"
    "Set names_real_entity to true when the topic itself is a specific real "
    "organisation, brand, product, person, team or league (e.g. 'nfl', "
    "'formula one', 'cincinnati bengals'), false for a generic subject "
    "(e.g. 'college football', 'cloud computing')."
)

WRITER_SCHEMA = {
    "type": "object",
    "properties": {
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "node": {"type": "string"},
                    "scene": {"type": "string"},
                    "names_real_entity": {"type": "boolean"},
                    "paintable": {"type": "boolean"},
                },
                "required": ["node", "scene", "names_real_entity",
                             "paintable"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["scenes"],
    "additionalProperties": False,
}

CHECKER_SYSTEM = (
    "You inspect generated cover illustrations before they are published. "
    "Answer strictly. Anything that could be read as a logo, crest, emblem, "
    "wordmark or trademark counts as a logo, even if distorted. Any letters, "
    "numbers or pseudo-writing count as text. Only a figure that looks like "
    "a specific real or famous person, a child, or anyone in a team kit or "
    "uniform counts as a person; ordinary adults, facing any way and with "
    "faces shown, are part of the house style and do not. A recognisable "
    "specific commercial product design (a particular phone, car model, "
    "console, shoe) counts as an identifiable product. A white or pale "
    "border, a margin of unpainted paper, or colour that fades out towards "
    "the edges counts as a border. Equipment or technology that has not "
    "been in ordinary use for decades (a valve radio, a rotary phone, a "
    "typewriter, a wooden racket, a vintage car) shown as the subject "
    "counts as obsolete."
)

CHECKER_SCHEMA = {
    "type": "object",
    "properties": {
        "logo": {"type": "boolean"},
        "text": {"type": "boolean"},
        "person": {"type": "boolean"},
        "identifiable_product": {"type": "boolean"},
        "border": {"type": "boolean"},
        "obsolete": {"type": "boolean"},
        "matches_subject": {"type": "boolean"},
        "notes": {"type": "string"},
    },
    "required": ["logo", "text", "person", "identifiable_product",
                 "border", "obsolete", "matches_subject", "notes"],
    "additionalProperties": False,
}

#: Which checker answers fail a picture. `matches_subject` is here too: a
#: clean picture of the wrong thing is worse on a tile than the drawing it
#: replaces.
_FAILS_ON = ("logo", "text", "person", "identifiable_product", "border",
             "obsolete")

#: §169: what each failure costs. A **fixable** one is mended in code and
#: the picture goes on as clean - a border is cropped off, which cannot add
#: anything a check would object to. A **soft** one is a judgement about
#: taste, never safety, so the picture is held for a person rather than
#: painted again. Only a **hard** one (logo, text, a real person, a real
#: product) is worth another paid attempt, and only if THUMBNAILS_ATTEMPTS
#: allows one - by default it does not.
_FIXABLE = ("border",)
_SOFT = ("obsolete", "off_subject", "duplicate")

#: 9.30 #7: every node has its own picture, and no two nodes show the same
#: one. A new painting whose difference hash is within this many of 64 bits
#: of another node's stored picture is the same picture - the same scene
#: painted twice, or the model copying its reference - and is held for a
#: person rather than put live. Six bits is a near-copy (a re-encode or a
#: small crop moves ~0-4); two unrelated watercolours sit around 25-35.
DUPLICATE_BITS = 6
#: How far in from each edge a picture the checker saw a border on is cut.
BORDER_INSET = 0.08


# --------------------------------------------------------------------------
# Storage
# --------------------------------------------------------------------------


@dataclass
class Thumb:
    node_id: str
    status: str
    facet: str = ""
    mime: str = ""
    scene: str = ""
    prompt: str = ""
    check: dict = field(default_factory=dict)
    attempts: int = 0
    cost_usd: float = 0.0
    flagged: bool = False
    reason: str = ""
    created_at: float = 0.0
    updated_at: float = 0.0
    size: int = 0
    #: A repainted picture waiting for a person while the live one stays on
    #: tiles. Approving promotes it; rejecting drops it and keeps the live one.
    pending: bool = False

    def as_dict(self) -> dict:
        return {"node": self.node_id, "status": self.status,
                "pending": self.pending,
                "facet": self.facet, "mime": self.mime, "scene": self.scene,
                "check": self.check, "attempts": self.attempts,
                "cost_usd": round(self.cost_usd, 4), "flagged": self.flagged,
                "reason": self.reason, "updated_at": self.updated_at,
                "bytes": self.size, "url": url_for(self.node_id,
                                                   self.updated_at)}


class ThumbnailStore:
    """One row per node, holding the stored picture and how it was made.

    Beside it, `spend`: one row per image the model was asked for, which is
    what the daily ceiling counts - a count of *rows* would let a node that
    took three attempts cost one.
    """

    def __init__(self, path: str | None = None) -> None:
        self.path = data_path("THUMBNAILS_DB", "thumbnails.db", path)
        self._local = threading.local()
        self._approved: dict[str, tuple[float, str]] = {}
        self._pictures: dict[str, tuple[tuple[str, float], ...]] = {}
        self._scenes: dict[str, frozenset] = {}
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS thumbnails (
                       node_id    TEXT PRIMARY KEY,
                       status     TEXT NOT NULL,
                       facet      TEXT NOT NULL DEFAULT '',
                       image      BLOB,
                       mime       TEXT NOT NULL DEFAULT '',
                       scene      TEXT NOT NULL DEFAULT '',
                       prompt     TEXT NOT NULL DEFAULT '',
                       check_json TEXT NOT NULL DEFAULT '{}',
                       attempts   INTEGER NOT NULL DEFAULT 0,
                       cost_usd   REAL NOT NULL DEFAULT 0,
                       flagged    INTEGER NOT NULL DEFAULT 0,
                       reason     TEXT NOT NULL DEFAULT '',
                       created_at REAL NOT NULL,
                       updated_at REAL NOT NULL
                   )""")
            conn.execute(
                """CREATE TABLE IF NOT EXISTS spend (
                       at       REAL NOT NULL,
                       node_id  TEXT NOT NULL,
                       images   INTEGER NOT NULL DEFAULT 0,
                       cost_usd REAL NOT NULL DEFAULT 0
                   )""")
            conn.execute("CREATE INDEX IF NOT EXISTS spend_at ON spend(at)")
            conn.execute(
                """CREATE TABLE IF NOT EXISTS runs (
                       at     REAL NOT NULL,
                       result TEXT NOT NULL
                   )""")
            have = {r[1] for r in conn.execute(
                "PRAGMA table_info(thumbnails)")}
            for column, kind in (("pending_image", "BLOB"),
                                 ("pending_mime", "TEXT NOT NULL DEFAULT ''"),
                                 ("pending_scene", "TEXT NOT NULL DEFAULT ''"),
                                 ("pending_check", "TEXT NOT NULL DEFAULT '{}'"),
                                 # §923: which library picture the row wears.
                                 ("library_id", "TEXT NOT NULL DEFAULT ''")):
                if column not in have:
                    conn.execute(
                        f"ALTER TABLE thumbnails ADD COLUMN {column} {kind}")
            # §923: every picture a category has worn, beside the rows, so a
            # replaced picture can be chosen again (`thumbnail_library.py`).
            import thumbnail_library

            thumbnail_library.create_tables(conn)
        self._data_version = -1
        self._checked_at = 0.0
        self.reload()

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = store_db.connect(self.path, timeout=5.0,
                                   isolation_level=None)
            store_db.use_wal(conn)
            self._local.conn = conn
        return conn

    def reload(self) -> None:
        """Rebuild the approved map. Called after every write, never on a
        read - a browse page reads the map and nothing else."""
        try:
            rows = self._conn().execute(
                "SELECT node_id, updated_at, facet, scene FROM thumbnails"
                " WHERE status = ? AND image IS NOT NULL",
                (STATUS_APPROVED,)).fetchall()
        except Exception:
            log.exception("thumbnails: could not read the store")
            return
        # Extra pictures of a node are rows of their own, `node#2`,
        # `node#3` (the owner 11.9: "attach the extra pictures to the node
        # they belong to"): the approved map is keyed by the node, so every
        # reader that asks "is this node painted?" is unchanged, and
        # `pictures` lists every live picture it can wear.
        approved: dict[str, tuple[float, str]] = {}
        pictures: dict[str, list[tuple[str, float]]] = {}
        scenes: dict[str, frozenset] = {}
        for row_id, updated, facet, scene in rows:
            scenes[row_id] = scene_words(scene or "")
            node = node_of(row_id)
            pictures.setdefault(node, []).append((row_id, float(updated)))
            if row_id == node or node not in approved:
                approved[node] = (float(updated), facet or "")
        self._pictures = {n: tuple(sorted(p, key=lambda x: picture_number(x[0])))
                          for n, p in pictures.items()}
        self._approved = approved
        self._scenes = scenes
        try:
            self._data_version = self._version()
        except Exception:  # noqa: BLE001
            pass
        _bump_generation()

    def approved(self) -> dict[str, tuple[float, str]]:
        return self._approved

    def scene_of(self, row_id: str) -> frozenset:
        """The content words of a live picture's scene (§751)."""
        return self._scenes.get(row_id, frozenset())

    def pictures(self, node_id: str) -> tuple[tuple[str, float], ...]:
        """Every live picture of a node, as (row id, version), its first
        picture first. Empty when the node has none."""
        return self._pictures.get(node_id, ())

    def _version(self):
        """What changes when any process writes. SQLite keeps a counter;
        Postgres has none per schema (§243), so there it is the table's own
        clock - every write stamps `updated_at`, and no row is deleted."""
        if store_db.enabled():
            return tuple(self._conn().execute(
                "SELECT COUNT(*), COALESCE(MAX(updated_at), 0) FROM thumbnails"
            ).fetchone())
        return int(self._conn().execute("PRAGMA data_version").fetchone()[0])

    def refresh_if_changed(self, now: Optional[float] = None) -> None:
        """Pick up a write another process made - `tools/thumbnails.py`
        painting or approving against the same database - at most once every
        `REFRESH_SECONDS`. One `PRAGMA data_version` per window, which reads
        a counter and no rows; the map is rebuilt only when it moved."""
        now = time.time() if now is None else now
        if now - self._checked_at < REFRESH_SECONDS:
            return
        self._checked_at = now
        try:
            version = self._version()
        except Exception:  # noqa: BLE001 - a stale map beats a failed tile
            return
        if version != self._data_version:
            self.reload()

    def _row(self, r) -> Thumb:
        try:
            check = json.loads(r[7] or "{}")
        except ValueError:
            check = {}
        return Thumb(node_id=r[0], status=r[1], facet=r[2] or "",
                     mime=r[4] or "", scene=r[5] or "", prompt=r[6] or "",
                     check=check, attempts=int(r[8]), cost_usd=float(r[9]),
                     flagged=bool(r[10]), reason=r[11] or "",
                     created_at=float(r[12]), updated_at=float(r[13]),
                     size=int(r[14] or 0), pending=bool(r[15]))

    _COLUMNS = ("node_id, status, facet, NULL, mime, scene, prompt,"
                " check_json, attempts, cost_usd, flagged, reason,"
                " created_at, updated_at, length(image),"
                " pending_image IS NOT NULL")

    def get(self, node_id: str) -> Optional[Thumb]:
        r = self._conn().execute(
            f"SELECT {self._COLUMNS} FROM thumbnails WHERE node_id = ?",
            (node_id,)).fetchone()
        return self._row(r) if r else None

    def image(self, node_id: str, *, any_status: bool = False,
              pending: bool = False) -> Optional[tuple[bytes, str]]:
        if pending:
            r = self._conn().execute(
                "SELECT pending_image, pending_mime FROM thumbnails"
                " WHERE node_id = ?", (node_id,)).fetchone()
            data = image_store.resolve_bytes(r[0]) if r and r[0] is not None else None
            if data is None:
                return None
            return bytes(data), r[1] or "image/png"
        sql = "SELECT image, mime FROM thumbnails WHERE node_id = ?"
        args: tuple = (node_id,)
        if not any_status:
            sql += " AND status = ?"
            args += (STATUS_APPROVED,)
        r = self._conn().execute(sql, args).fetchone()
        # A pointer is read from the bucket (§330); bytes are the picture.
        data = image_store.resolve_bytes(r[0]) if r and r[0] is not None else None
        if data is None:
            return None
        return bytes(data), r[1] or "image/png"

    def approved_blob(self, node_id: str) -> Optional[tuple[bytes, str]]:
        """(BLOB, mime) of an approved picture as its row holds it - the
        bytes, or a pointer into the bucket (§330) - without reading the
        bucket: `/api/thumb/` answers a pointer with a link (§800)."""
        return self.blob(node_id)

    def blob(self, node_id: str, *, any_status: bool = False,
             pending: bool = False) -> Optional[tuple[bytes, str]]:
        """`image`'s row as held, unread from the bucket: approved only by
        default; any status, or the repaint waiting beside it, for the
        review page (§800)."""
        if pending:
            sql = "SELECT pending_image, pending_mime FROM thumbnails WHERE node_id = ?"
            args: tuple = (node_id,)
        else:
            sql = "SELECT image, mime FROM thumbnails WHERE node_id = ?"
            args = (node_id,)
            if not any_status:
                sql += " AND status = ?"
                args += (STATUS_APPROVED,)
        r = self._conn().execute(sql, args).fetchone()
        if not r or r[0] is None:
            return None
        return bytes(r[0]), r[1] or "image/png"

    def _blobs(self, node_id: str) -> tuple:
        r = self._conn().execute(
            "SELECT image, pending_image FROM thumbnails WHERE node_id = ?",
            (node_id,)).fetchone()
        return tuple(r) if r else (None, None)

    def _release(self, *blobs) -> None:
        """Delete pictures from the bucket that no row points at any more."""
        for blob in blobs:
            if not image_store.pointer_name(blob):
                continue
            blob = bytes(blob)
            # The library keeps a replaced picture (§923): an object it
            # names is never deleted, whichever row stopped wearing it.
            image_store.release(blob, lambda b=blob: self._conn().execute(
                "SELECT 1 FROM thumbnails WHERE image = ? OR pending_image = ?"
                " UNION ALL SELECT 1 FROM thumbnail_library WHERE image = ?"
                " LIMIT 1", (b, b, b)).fetchone() is not None)

    def move_pictures_to_bucket(self, limit: int = 500) -> int:
        """Pictures held as bytes into the bucket (§330), compare-and-set; the
        row keeps a pointer, so `image IS NOT NULL` still means "has one"."""
        moved = 0
        # The library's pictures too (§923), under the same names.
        for table, key, column, mime_column in (
                ("thumbnails", "node_id", "image", "mime"),
                ("thumbnails", "node_id", "pending_image", "pending_mime"),
                ("thumbnail_library", "id", "image", "mime")):
            # Pointers are left out in SQL, so a batch is never filled with
            # rows already moved while inline ones wait behind them.
            rows = self._conn().execute(
                f"SELECT {key}, {column}, {mime_column} FROM {table}"
                f" WHERE {column} IS NOT NULL AND substr({column}, 1, ?) != ?"
                " LIMIT ?", (len(image_store.POINTER), image_store.POINTER,
                             int(limit))).fetchall()
            for node_id, blob, mime in rows:
                if image_store.pointer_name(blob):
                    continue
                kept = image_store.keep_bytes("thumb", bytes(blob), mime or "image/png")
                if kept != bytes(blob):
                    cur = self._conn().execute(
                        f"UPDATE {table} SET {column} = ?"
                        f" WHERE {key} = ? AND {column} = ?",
                        (kept, node_id, bytes(blob)))
                    moved += cur.rowcount or 0
        if moved:
            self.reload()
        return moved

    def all(self, status: str = "") -> list[Thumb]:
        sql = f"SELECT {self._COLUMNS} FROM thumbnails"
        args: tuple = ()
        if status:
            sql += " WHERE status = ?"
            args = (status,)
        sql += " ORDER BY updated_at DESC"
        return [self._row(r) for r in self._conn().execute(sql, args)]

    def put(self, thumb: Thumb, image: Optional[bytes],
            library_id: str = "") -> None:
        """Write a node's picture. `library_id` is the library picture it
        is (§923); a painting or an upload elsewhere leaves it empty, and
        `thumbnail_library.sync` files the new picture later."""
        now = thumb.updated_at or time.time()
        image = image_store.keep_bytes("thumb", image, thumb.mime or "image/png")
        before = self._blobs(thumb.node_id)
        existing = self.get(thumb.node_id)
        created = existing.created_at if existing else now
        self._conn().execute(
            """INSERT INTO thumbnails (node_id, status, facet, image, mime,
                   scene, prompt, check_json, attempts, cost_usd, flagged,
                   reason, created_at, updated_at, library_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(node_id) DO UPDATE SET
                   status=excluded.status, facet=excluded.facet,
                   image=excluded.image, mime=excluded.mime,
                   scene=excluded.scene, prompt=excluded.prompt,
                   check_json=excluded.check_json,
                   attempts=thumbnails.attempts + excluded.attempts,
                   cost_usd=thumbnails.cost_usd + excluded.cost_usd,
                   flagged=excluded.flagged, reason=excluded.reason,
                   updated_at=excluded.updated_at,
                   library_id=excluded.library_id,
                   pending_image=NULL, pending_mime='', pending_scene='',
                   pending_check='{}'""",
            (thumb.node_id, thumb.status, thumb.facet, image, thumb.mime,
             thumb.scene, thumb.prompt, json.dumps(thumb.check),
             thumb.attempts, thumb.cost_usd, int(thumb.flagged), thumb.reason,
             created, now, library_id or ""))
        self._release(*before)
        self.reload()

    def rename(self, old: str, new: str) -> bool:
        """Move a picture to a category's new name (§827): the reviewed tree
        renames nodes, and no picture is painted for a new one (§826). Only
        when `new` has none of its own; False when nothing moved."""
        if not old or not new or old == new or self.get(new) is not None:
            return False
        try:
            cur = self._conn().execute(
                "UPDATE thumbnails SET node_id = ?, updated_at = ?"
                " WHERE node_id = ?", (new, time.time(), old))
        except Exception:  # noqa: BLE001
            log.exception("could not move the picture of %r to %r", old, new)
            return False
        self.reload()
        return cur.rowcount > 0

    def set_status(self, node_id: str, status: str, reason: str = "") -> bool:
        if status not in STATUSES:
            raise ValueError(f"unknown status {status!r}")
        cur = self._conn().execute(
            "UPDATE thumbnails SET status = ?, reason = ?, updated_at = ?"
            " WHERE node_id = ?", (status, reason, time.time(), node_id))
        self.reload()
        return cur.rowcount > 0

    def put_pending(self, node_id: str, image: bytes, mime: str, scene: str,
                    check: dict, attempts: int, cost_usd: float,
                    reason: str) -> None:
        """Hold a repainted picture for a person without touching the live
        one: its bytes, status and version (so its URL) stay as they were."""
        image = image_store.keep_bytes("thumb", image, mime or "image/png")
        held = self._blobs(node_id)[1]
        self._conn().execute(
            "UPDATE thumbnails SET pending_image = ?, pending_mime = ?,"
            " pending_scene = ?, pending_check = ?,"
            " attempts = attempts + ?, cost_usd = cost_usd + ?, reason = ?"
            " WHERE node_id = ?",
            (image, mime, scene, json.dumps(check), attempts, cost_usd,
             reason, node_id))
        self._release(held)

    def promote_pending(self, node_id: str) -> bool:
        """Put the held picture live, as a new version."""
        live = self._blobs(node_id)[0]
        cur = self._conn().execute(
            "UPDATE thumbnails SET image = pending_image,"
            " mime = pending_mime, scene = pending_scene,"
            " check_json = pending_check, status = ?, reason = '',"
            " updated_at = ?, library_id = '', pending_image = NULL, pending_mime = '',"
            " pending_scene = '', pending_check = '{}'"
            " WHERE node_id = ? AND pending_image IS NOT NULL",
            (STATUS_APPROVED, time.time(), node_id))
        if cur.rowcount:
            self._release(live)
        self.reload()
        return cur.rowcount > 0

    def drop_pending(self, node_id: str) -> bool:
        held = self._blobs(node_id)[1]
        cur = self._conn().execute(
            "UPDATE thumbnails SET pending_image = NULL, pending_mime = '',"
            " pending_scene = '', pending_check = '{}',"
            " reason = 'new picture rejected; the live one stays'"
            " WHERE node_id = ? AND pending_image IS NOT NULL", (node_id,))
        if cur.rowcount:
            self._release(held)
        return cur.rowcount > 0

    def note_failed_repaint(self, node_id: str, attempts: int,
                            cost_usd: float, reason: str) -> None:
        """Count a repaint that produced nothing, and leave the picture, its
        status and its version (so its URL) exactly as they were."""
        self._conn().execute(
            "UPDATE thumbnails SET attempts = attempts + ?,"
            " cost_usd = cost_usd + ?, reason = ? WHERE node_id = ?",
            (attempts, cost_usd, reason, node_id))

    def record_spend(self, node_id: str, images: int, cost_usd: float,
                     at: Optional[float] = None) -> None:
        self._conn().execute(
            "INSERT INTO spend (at, node_id, images, cost_usd) VALUES (?,?,?,?)",
            (time.time() if at is None else at, node_id, images, cost_usd))

    def images_since(self, since: float) -> int:
        r = self._conn().execute(
            "SELECT COALESCE(SUM(images), 0) FROM spend WHERE at >= ?",
            (since,)).fetchone()
        return int(r[0] or 0)

    def remember_run(self, result: dict) -> None:
        """Keep the last run's outcome for the review page. Never raises."""
        kept = {k: v for k, v in result.items() if k != "nodes"}
        try:
            with self._conn() as conn:
                conn.execute("DELETE FROM runs")
                conn.execute("INSERT INTO runs (at, result) VALUES (?, ?)",
                             (time.time(), json.dumps(kept)))
        except Exception:  # noqa: BLE001
            log.exception("thumbnails: could not record the run")

    def last_run(self) -> Optional[dict]:
        row = self._conn().execute(
            "SELECT at, result FROM runs ORDER BY at DESC LIMIT 1").fetchone()
        if row is None:
            return None
        out = json.loads(row[1])
        out["at"] = float(row[0])
        return out

    def report(self) -> dict:
        counts = {s: 0 for s in STATUSES}
        for status, n in self._conn().execute(
                "SELECT status, COUNT(*) FROM thumbnails GROUP BY status"):
            counts[status] = int(n)
        # Repaints of live pictures waiting for a person, counted apart
        # because their row still says approved.
        counts["pending"] = int(self._conn().execute(
            "SELECT COUNT(*) FROM thumbnails WHERE pending_image IS NOT NULL"
        ).fetchone()[0])
        spent = self._conn().execute(
            "SELECT COALESCE(SUM(images),0), COALESCE(SUM(cost_usd),0)"
            " FROM spend").fetchone()
        day = self.images_since(time.time() - 86400)
        return {"counts": counts, "images_generated": int(spent[0]),
                "spend_usd": round(float(spent[1]), 4),
                "images_last_24h": day, "last_run": self.last_run()}


#: How often a read checks whether another process changed the store.
REFRESH_SECONDS = 30.0

_STORE: Optional[ThumbnailStore] = None
_STORE_LOCK = threading.Lock()


def store() -> ThumbnailStore:
    global _STORE
    with _STORE_LOCK:
        if _STORE is None:
            _STORE = ThumbnailStore()
        return _STORE


def reset(thumb_store: Optional[ThumbnailStore] = None) -> None:
    """Forget the handle (tests), or install one."""
    global _STORE
    _STORE = thumb_store
    _ABSENT_AT[0] = None
    _ASKED.clear()
    _PRINTS.clear()
    _bump_generation()


#: When Postgres last said the store had no tables (§799). A yes is kept by
#: `db.has_tables`; a no is asked again only after `REFRESH_SECONDS`, because
#: every tile asks and a no in Postgres is a round trip, not a file check.
_ABSENT_AT: list = [None]


def _exists() -> bool:
    """Whether there is a store to read, without creating one: its tables,
    not a file - under Postgres no file is ever written (§799)."""
    if _STORE is not None:
        return True
    pg = store_db.enabled()
    if pg and _ABSENT_AT[0] is not None \
            and time.time() - _ABSENT_AT[0] < REFRESH_SECONDS:
        return False
    try:
        found = store_db.has_tables(data_path("THUMBNAILS_DB", "thumbnails.db"))
    except Exception:  # noqa: BLE001
        found = False
    _ABSENT_AT[0] = None if found or not pg else time.time()
    return found


#: What joins a node to the number of one of its extra pictures: the row
#: `sports#3` is the third picture of `sports`. A node id never holds one -
#: `categories.normalise` keeps letters, digits and spaces only.
PICTURE_MARK = "#"


def node_of(row_id: str) -> str:
    """The node a picture row belongs to: `sports#3` -> `sports`."""
    return (row_id or "").split(PICTURE_MARK, 1)[0]


def picture_number(row_id: str) -> int:
    """1 for a node's own row, N for `node#N`."""
    _, _, number = (row_id or "").partition(PICTURE_MARK)
    return int(number) if number.isdigit() else 1


def picture_id(node_id: str, number: int) -> str:
    """The row id of a node's `number`th picture (1 is the node's own row)."""
    return node_id if number <= 1 else f"{node_id}{PICTURE_MARK}{number}"


#: Words a scene and a question share that say nothing about either.
_SCENE_STOP = frozenset(
    "about after again against also among an and are around as at away be "
    "been before being below between both but by can could did does doing "
    "down during each few for from further had has have having her here "
    "hers him his how into its just more most new not now off once only "
    "other our out over own same she should some such than that the their "
    "them then there these they this those through too under until very "
    "was were what when where which while who whom why will with would "
    "you your year years today week says said make makes made like over "
    "scene painted painting picture watercolour watercolor light colour "
    "color view seen".split())


def _stem(word: str) -> str:
    for end in ("ing", "ies", "es", "s"):
        if word.endswith(end) and len(word) - len(end) >= 4:
            return word[:-len(end)] + ("y" if end == "ies" else "")
    return word


def scene_words(text: str) -> frozenset:
    """The content words of a scene or a question, crudely stemmed, for
    `choose_picture`'s overlap (§751): "oil tankers" and "tanker traffic"
    share `tanker`."""
    return frozenset(_stem(w) for w in re.findall(r"[a-z]+", (text or "").lower())
                     if len(w) >= 4 and w not in _SCENE_STOP)


def choose_picture(node_id: str, key: str) -> tuple[str, float]:
    """Which of a node's live pictures an episode wears, as (row id,
    version), or ("", 0) when it has none.

    **The one whose scene shares most with the question** (§751): a broad
    node's pictures are different scenes of it (a tanker in a strait, a
    border crossing, a summit table), and the question's own words often
    name one ("tanker traffic in the Strait of Hormuz"). Counted on content
    words, crudely stemmed (`scene_words`) - no model: this is on every
    page load, and a choice that changed once a vector arrived would put
    two pictures on one episode again.

    Among equal scores - and with nothing shared, which is most episodes -
    chosen at random across episodes but **the same every time for one
    episode**: a hash of the node and the episode's words picks it, so the
    tile, the player, the vibe and the share card it opens all agree (§286)
    while two episodes on one node mostly do not. A node with one picture
    always gets it."""
    if not node_id or not _exists():
        return "", 0.0
    try:
        pictures = store().pictures(node_id)
    except Exception:  # noqa: BLE001 - the node's own picture, as before
        return "", 0.0
    if not pictures:
        return "", 0.0
    if len(pictures) == 1:
        return pictures[0]
    asked = scene_words(key)
    if asked:
        try:
            held = store()
            scores = [len(asked & held.scene_of(row)) for row, _v in pictures]
        except Exception:  # noqa: BLE001 - the hash alone, as before
            scores = []
        best = max(scores) if scores else 0
        if best > 0:
            pictures = tuple(p for p, sc in zip(pictures, scores) if sc == best)
            if len(pictures) == 1:
                return pictures[0]
    stable = f"{node_id}|{(key or '').strip().lower()}"
    digest = hashlib.sha1(stable.encode("utf-8")).digest()
    return pictures[int.from_bytes(digest[:4], "big") % len(pictures)]


def url_for(node_id: str, version: float = 0.0) -> str:
    """Where a tile fetches a node's picture. The version is the row's
    `updated_at`, so a regenerated picture is a new URL and a year-long
    `Cache-Control` can never serve the old one."""
    base = "/api/thumb/" + quote(node_id, safe="")
    return base + (f"?v={int(version)}" if version else "")


# --------------------------------------------------------------------------
# Choosing a picture for a tile (the read path)
# --------------------------------------------------------------------------

_MEMO: dict[tuple, tuple[str, str, str]] = {}
_MEMO_KEY: tuple = ()
_GENERATION = 0
MAX_MEMO = 4000


def _bump_generation() -> None:
    global _GENERATION
    _GENERATION += 1


def _facet_of_node(tree, node_id: str, facets: frozenset) -> str:
    if node_id in facets:
        return node_id
    chain = tree.ancestors(node_id) if hasattr(tree, "ancestors") else []
    for parent in reversed(chain):
        if parent in facets:
            return parent
    return ""


#: A name that always wears one node's picture, whatever the episode's
#: category or the tree makes of its words (§804, the owner 12.7: "use the
#: aerospace picture for SpaceX episodes"). Matched as whole words in the
#: episode's text; used only while that node's picture is approved, so a
#: picture taken down falls back to the ordinary choice. The owner's list:
#: add a name here only at their direction.
NAMED_PICTURES: dict[str, str] = {
    "spacex": "aerospace",
    "starship": "aerospace",
}


def named_picture(text: str, approved) -> str:
    """The node `NAMED_PICTURES` puts on an episode whose words name one of
    its names, or "" - also when that node has no approved picture."""
    words = set(re.findall(r"[a-z0-9]+", (text or "").lower()))
    for name, node in NAMED_PICTURES.items():
        if set(name.split()) <= words and node in approved:
            return node
    return ""


def pick(text: str, tags: Iterable[str] = (),
         category: str = "") -> Optional[dict]:
    """The picture for a tile about `text`, or None to keep the drawing.

    **A `category` outranks the words.** A live story's composer read the
    whole story and named the node it is about (`stories.resolve_category`);
    matching the question's words instead is how a boxing press conference
    whose query never says "boxing" wore the facet's picture. A category the
    tree no longer holds is ignored and the words decide, as before.

    **The tile's own node's picture, and nobody else's** (9.30 #7). The
    tile's node is the deepest one the tree finds in its text - or, when the
    tree finds nothing, its declared facet - and it shows that node's
    approved picture or the line drawing. It never borrows an ancestor's:
    that walk up the branch put the facet's one picture on every tile under
    it whose own node was still unpainted, so different subjects wore the
    same picture. A node asked for without a picture is remembered
    (`asked_for`), and the background sweep paints those first.

    Never raises and never creates a database: with no store on disk it
    returns None, and the tile draws what it always drew. When one exists,
    the first call in a process opens it, and after that a call reads the
    in-process map plus, at most once every `REFRESH_SECONDS`, one
    `PRAGMA data_version` - which is how a picture painted or approved from
    `tools/thumbnails.py` reaches a running server without a restart.
    """
    try:
        if not _exists():
            return None
        held = store()
        held.refresh_if_changed()
        # Read on even with nothing approved, so the nodes tiles ask for are
        # remembered from the first page drawn on a new deployment.
        approved = held.approved()
        import topics

        tree = topics.category_tree()
        gen = (getattr(tree, "_loaded_at", 0.0), _GENERATION,
               _near_version())
        global _MEMO, _MEMO_KEY
        if gen != _MEMO_KEY:
            _MEMO = {}
            _MEMO_KEY = gen
        tags = tuple(tags or ())
        key = (text or "", tags, category or "")
        hit = _MEMO.get(key)
        if hit is None:
            facets = topics.FACETS
            own = named_picture(text, approved)
            if not own and category and categories.holds(tree, category):
                own = category
                # A league, team or person the words name, on another
                # branch, is the picture's subject (§282).
                own = _named_subject(tree, tree.match(text or "") if text else (),
                                     category, facets) or own
            if not own:
                candidates = _within_facets(
                    tree, tree.match(text or "") if text else (), tags, facets)
                candidates.sort(key=lambda n: (-_depth(tree, n, facets), n))
                own = candidates[0] if candidates else ""
            waiting = False
            if not own:
                # §235: below every exact reader, the node the words are
                # nearest by meaning - a town's food scene, not the globe.
                # Never embedded on a page load: a title not embedded yet is
                # queued, drawn as before, and not remembered as a miss.
                near = _near(text)
                waiting = near is None
                own = near or ""
            if not own:
                own = topics.facet_of(tags[0]) if tags else ""
            node = own if own in approved else ""
            if own and not node:
                _note_asked(own)
            facet = ""
            if node:
                facet = approved[node][1] or _facet_of_node(tree, node, facets)
            hit = (node, facet, url_for(node, approved[node][0]) if node else "")
            if len(_MEMO) < MAX_MEMO and not waiting:
                _MEMO[key] = hit
        if not hit[0]:
            return None
        return {"node": hit[0], "facet": hit[1], "url": hit[2]}
    except Exception:  # noqa: BLE001 - a picture is never worth a tile
        log.exception("thumbnails: could not pick a picture")
        return None


def pick_for_tile(text: str, tags: Iterable[str] = (),
                  category: str = "", key: str = "") -> Optional[dict]:
    """The picture on a tile, which is never blank while the deployment holds
    any approved picture (the owner, 07/10: "all episodes on the interface
    should have a thumbnail").

    The tile's own node's picture first (`pick`), and only when that node is
    unpainted, a borrowed one in `pick_for_player`'s order - nearest painted
    ancestor, then the declared facet; nothing past that (11.9). A
    borrowed picture is `fallback: True`, so a surface that wants a tile's
    *own* picture (the waitlist's samples) can tell, and the unpainted node
    is still remembered (`asked_for`) and painted first by the next sweep.
    This reverses 9.30 #7's "never a parent's" for rails: a line drawing on
    half the tiles was worse than two subjects sharing a branch's picture
    until their own is painted. Never raises.

    A borrowed picture's `facet` is the tile's own - its category's facet,
    else its first tag's - whenever it has one: the word on the card names
    the episode. (§286's hashed picture, whose facet labelled a school
    shooting and a Senate probe BUSINESS, is gone since 11.9: a tile nothing
    places has no picture.) `key`, when given, chooses among a node's
    pictures (`choose_picture`).
    """
    found = pick_for_player(text, key=key, category=category, tags=tags)
    if not found or not found.get("fallback"):
        return found
    try:
        import topics

        own = topics._root_facet(category) if category else ""
        if not own:
            own = next((f for f in (topics._root_facet(t) for t in tags or ())
                        if f), "")
        if own:
            found = dict(found, facet=own)
        elif found.get("hashed"):
            found = dict(found, facet="")
    except Exception:  # noqa: BLE001 - the picture's own facet will do
        log.exception("thumbnails: could not name a borrowed picture's facet")
    return found


def pick_for_player(text: str, key: str = "",
                    category: str = "",
                    tags: Optional[Iterable[str]] = None) -> Optional[dict]:
    """The picture behind the player's title, which is never blank while
    the deployment holds any approved picture (10.2 feedback: a searched
    episode played over an empty screen).

    The tile's own picture first (`pick`, its facet from the words as the
    declared fallback). The player, unlike a rail, shows one episode at a
    time, so 9.30 #7's reason for never borrowing - one picture on every tile
    under a branch - does not arise here, and it borrows in this order:

    1. the most specific approved picture any node the words name reaches,
       itself or its nearest painted ancestor (10.31 notebook; a category
       walks its own branch first);
    2. the facet of the episode's category, then the approved facets the
       words fall under, strongest first (`topics.picture_facets`);
    3. nothing (the owner 11.9). The hashed facet picture that used to be
       step 3 put unrelated pictures on episodes and one picture on every
       episode nothing placed.

    A node with several pictures (`node#2`, ...) wears one of them chosen by
    `key` (`choose_picture`) - the question as asked - so the words growing
    a title later (the client asks again when the writer's title lands)
    never swaps one picture for another; it defaults to `text`. `fallback`
    is True for anything borrowed. Never raises.

    `category` is the written episode's own node (§209, `app._episode_category`)
    and outranks the words exactly as it does on a tile (`pick`), so the
    player never draws a different picture from the card that opened it. A
    borrowed picture walks up from it first.

    `tags`, when given, are the tile's declared tags (`pick_for_tile`) and
    stand in for the facets read off the words.
    """
    try:
        import topics

        words = (text or "").strip()
        facets = topics.FACETS
        if tags is None:
            # Memoised: every untagged rail tile asks on every page drawn,
            # and reading tags off words walks the league catalogues (§286).
            facets_key = ("facets", words)
            declared = _MEMO.get(facets_key)
            if declared is None:
                declared = topics.picture_facets(words)
                if len(_MEMO) < MAX_MEMO:
                    _MEMO[facets_key] = declared
            found = pick(words, declared, category=category)
        else:
            tags = tuple(tags)
            found = pick(words, tags, category=category)
            declared = tuple(f for f in (topics.facet_of(t) for t in tags)
                             if f in facets)
        if found:
            return _wear(dict(found, fallback=False), key or words)
        if not _exists():
            return None
        approved = store().approved()
        if not approved:
            return None
        # Memoised beside `pick`'s answers, and forgotten with them when the
        # tree or the approved set changes: every rail tile on an unpainted
        # node comes through here on every page drawn.
        # The tags too: they narrow the nodes read off the words
        # (`_within_facets`), and two tiles with one title can be filed
        # under different branches.
        memo_key = ("borrow", words, key or "", category or "", declared,
                    tags)
        hit = _MEMO.get(memo_key)
        if hit is not None:
            return _wear(dict(hit), key or words) if hit else None
        tree = topics.category_tree()
        chosen = ""
        waiting = False
        candidates = sorted(
            _within_facets(tree, tree.match(words) if words else (),
                           tags if tags is not None else declared, facets),
            key=lambda n: (-_depth(tree, n, facets), n))
        if category and categories.holds(tree, category):
            # The named subject first when it outranks the category (§282),
            # so a borrowed picture walks up the subject's branch.
            if not _named_subject(tree, candidates, category, facets):
                candidates.insert(0, category)
        elif not candidates and words:
            near = _near(words)
            if near is None:
                waiting = True
            elif near:
                candidates.append(near)
        # A category keeps its own branch first: the composer read the whole
        # episode, and a word match on another branch is how a hurricane
        # wore the hockey team (§209). Without one, every node the words name
        # is a reading of the episode, so the best picture is the most
        # specific one any of them reaches - a painted team named beside an
        # unpainted player beats the league above the player (10.31
        # notebook: "the best available thumbnail").
        anchored = bool(category) and bool(candidates) and candidates[0] == category
        best = (-2, 0)
        for rank, node in enumerate(candidates):
            for up in [node] + list(tree.ancestors(node)):
                if up in approved:
                    if anchored:
                        chosen = up
                    elif (_depth(tree, up, facets), -rank) > best:
                        best = (_depth(tree, up, facets), -rank)
                        chosen = up
                    break
            if chosen and anchored:
                break
        if not chosen:
            # The facet the episode is filed under first, then the facets
            # the words fall under, strongest first (11.9: "PGA Tour" read
            # as culture and sports, and an alphabetical order put a golf
            # episode on the culture picture).
            own_facet = (_facet_of_node(tree, category, facets)
                         if category else "")
            order = ([own_facet] if own_facet else []) + list(declared)
            chosen = next((f for f in order if f in approved), "")
        if not chosen:
            # **No picture rather than an unrelated one** (the owner 11.9).
            # This used to be one facet picture chosen by a hash of the
            # words, so an Arsenal match could wear the business picture
            # and one picture stood in for every episode nothing placed.
            # The tile draws what it drew before any picture existed.
            if len(_MEMO) < MAX_MEMO and not waiting:
                _MEMO[memo_key] = {}
            return None
        facet = approved[chosen][1] or _facet_of_node(tree, chosen, facets)
        found = {"node": chosen, "facet": facet,
                 "url": url_for(chosen, approved[chosen][0]), "fallback": True,
                 "hashed": False}
        if len(_MEMO) < MAX_MEMO and not waiting:
            _MEMO[memo_key] = found
        return _wear(dict(found), key or words)
    except Exception:  # noqa: BLE001 - a picture is never worth a player
        log.exception("thumbnails: could not pick the player's picture")
        return None


def _wear(found: dict, key: str) -> dict:
    """`found` wearing one of its node's pictures (`choose_picture`): the
    url of that picture, and the row it came from as `picture`."""
    row_id, version = choose_picture(found.get("node", ""), key)
    if row_id:
        found["url"] = url_for(row_id, version)
        found["picture"] = row_id
    return found


def row_of_url(url: str) -> str:
    """The picture row a `url_for` url draws, or "" for anything else."""
    path = (url or "").split("?", 1)[0]
    prefix = "/api/thumb/"
    if not path.startswith(prefix):
        return ""
    return unquote(path[len(prefix):])


def on_branch(shown: str, node: str) -> bool:
    """Whether the picture `shown` (a `url_for` url or a row id) sits on
    `node`'s own branch: `node` itself, one of its pictures, a node above it
    (a borrowed picture, or one `spread` moved up the branch) or one below
    it. False for another branch, and for anything unreadable (§751).

    The player opened from a tile keeps the tile's picture (§742's
    `fromTile`) - that is how a picture `spread` changed plays on. But the
    tile was pictured before its episode was written, from the composer's
    words, and when the written episode turned out to be about something on
    another branch the player kept the guess while its vibe and share card,
    drawn later from the episode, wore another picture. The card says
    `keeps` from this, and the player gives up the tile's picture only when
    it is off the episode's branch."""
    row = row_of_url(shown) or (shown or "")
    held = node_of(row)
    if not held or not node:
        return False
    if held == node:
        return True
    try:
        import topics

        tree = topics.category_tree()
        return held in tree.ancestors(node) or node in tree.ancestors(held)
    except Exception:  # noqa: BLE001 - unknown is "keep", as before
        return True


def _alternatives(tree, approved: dict, row_id: str):
    """Pictures that may stand in for `row_id` on a tile, best first, as
    (row id, version, borrowed): the other pictures of its own node, then
    each painted node above it, nearest first, up to its facet. Never a
    picture from another branch - no picture rather than an unrelated one
    (the owner 11.9, §507)."""
    node = node_of(row_id)
    held = store()
    for row, version in held.pictures(node):
        yield row, version, False
    try:
        chain = list(tree.ancestors(node)) if node else []
    except Exception:  # noqa: BLE001 - its own node's pictures only
        chain = []
    for up in chain:
        if up in approved:
            for row, version in held.pictures(up):
                yield row, version, True


def spread(tiles: list, window: int = 0, taken: Iterable[str] = ()) -> list:
    """`_spread`, then each tile's team logos (§821, `episode_logos.attach`):
    every screen of tiles passes through here (§742), so every screen
    carries `logos`. A logo may repeat on one screen - the owner's exception
    (§818); only the paintings are spread."""
    out = _spread(tiles, window=window, taken=taken)
    try:
        import episode_logos

        episode_logos.attach(tiles)
    except Exception:  # noqa: BLE001 - a logo is never worth a screen
        log.exception("thumbnails: could not attach team logos")
    return out


def _spread(tiles: list, window: int = 0, taken: Iterable[str] = ()) -> list:
    """No picture twice on one screen (12.2, the owner: "Repeat thumbnail on
    the same screen should never happen"). `tiles` are the dicts one screen
    draws, in the order it draws them, each with its `thumb` url; changed in
    place and returned.

    A tile whose picture another tile already wears takes another of its
    node's pictures (§507's several per broad node), else one of a painted
    node above it, else **none** - the drawing, as a tile nothing places
    has had since 11.9 - never a picture from another branch. Each picture
    stays with the first tile on its own node's picture that wears it, else
    the first that borrowed it; the tiles that must move are then given
    theirs in screen order, around every picture still held. Two tiles of
    the same question are one episode and may share its picture.

    `taken` are picture rows already on the screen from elsewhere - View
    more's head, which the client holds - and are never handed out.

    `window` > 0 is for a long list (Explore, the A to Z catalogue): a
    picture is repeated no closer than `window` rows, in screen order,
    since a list longer than the deployment's pictures could not hold each
    once.

    Local reads only; never raises - a screen with a repeat beats no screen.
    """
    try:
        if not tiles or not _exists():
            return tiles
        approved = store().approved()
        import topics

        tree = topics.category_tree()
        drawn = [i for i, t in enumerate(tiles)
                 if isinstance(t, dict) and row_of_url(t.get("thumb", ""))]
        held = {str(r) for r in taken or () if r}
        worn: dict[str, list] = {}   # row id -> [(position, question)]

        def asked(i: int) -> str:
            return " ".join(str(tiles[i].get("query", "")).lower().split())

        def clash(row: str, at: int, question: str) -> bool:
            if row in held:
                return True
            for where, other in worn.get(row, ()):
                if question and other == question:
                    continue
                if window <= 0 or abs(at - where) < window:
                    return True
            return False

        moving = []
        moved = blanked = 0
        if window <= 0:
            # Each picture's keeper first: own pictures before borrowed,
            # each in screen order.
            for i in sorted(drawn, key=lambda i: (
                    bool(tiles[i].get("thumb_borrowed")), i)):
                row = row_of_url(tiles[i]["thumb"])
                if clash(row, i, asked(i)):
                    moving.append(i)
                else:
                    worn.setdefault(row, []).append((i, asked(i)))
            moving.sort()
        else:
            moving = drawn
        for i in moving:
            tile = tiles[i]
            question = asked(i)
            row = row_of_url(tile["thumb"])
            if clash(row, i, question):
                for other, version, borrowed in _alternatives(tree, approved, row):
                    if not clash(other, i, question):
                        tile["thumb"] = url_for(other, version)
                        if borrowed and "thumb_borrowed" in tile:
                            tile["thumb_borrowed"] = True
                        row = other
                        break
                else:
                    tile["thumb"] = ""
                    if "thumb_borrowed" in tile:
                        tile["thumb_borrowed"] = False
                    blanked += 1
                    continue
                moved += 1
            worn.setdefault(row, []).append((i, question))
        # What keeping a screen free of repeats cost its pictures (§751).
        import picture_fit

        if moved:
            picture_fit.bump("spread", "moved", n=moved)
        if blanked:
            picture_fit.bump("spread", "blanked", n=blanked)
        return tiles
    except Exception:  # noqa: BLE001 - a repeat is never worth a screen
        log.exception("thumbnails: could not spread a screen's pictures")
        return tiles


def _near_version() -> float:
    try:
        import category_near

        return category_near.version()
    except Exception:  # noqa: BLE001
        return -1.0


def _near(text: str) -> Optional[str]:
    """The node `text` is nearest by meaning (§235), "" for none, or None
    while its vector is still queued. Never embeds inline: a picture is on
    a page-load path. Never raises."""
    if not text:
        return ""
    try:
        import category_near

        return category_near.lookup(text, inline=0)
    except Exception:  # noqa: BLE001 - a fallback, never a picture's failure
        return ""


#: Nodes a tile asked for that have no live picture yet, most recent last.
#: In-process and bounded: it only orders the sweep in this server, and a
#: restart forgetting it costs a sweep in the default order.
_ASKED: dict[str, float] = {}
MAX_ASKED = 2000


def _note_asked(node_id: str) -> None:
    if node_id in _ASKED or len(_ASKED) < MAX_ASKED:
        _ASKED[node_id] = time.time()


def asked_for() -> frozenset:
    """Nodes tiles wanted a picture for and found none - painted first."""
    return frozenset(_ASKED)


#: How deep a node the words name must be to outrank the category for the
#: picture (10.15 packet, §282): a league or deeper - "nfl" is 2, a team
#: under it 3. A facet or a sport (0-1) never does, so §209's case - a
#: boxing press conference whose words name only the facet - still wears
#: the category's picture.
SUBJECT_DEPTH = 2


def _named_subject(tree, words_nodes, category: str, facets) -> str:
    """The node the words name that outranks `category` for the picture,
    or "" (10.15 packet, §282).

    A Seahawks episode whose category was placed on "sports betting" wore
    the betting node's poker chips, on its tile, its player and the story
    it was vibed as. The category is still the episode's (§209: ranking,
    tags and events read it); only the picture changes, and only when the
    words name a specific subject - a league, a team, a person, at
    `SUBJECT_DEPTH` or deeper - that is on a different branch from the
    category. A category above or below that subject (the NFL for a
    Seahawks question, or the reverse) keeps the category's picture.

    **Only within the category's own facet** (§510, the owner 11.9, "Rock Lead
    Theory"). A grown `lead` node under science (the metal) sat two levels
    deep, so "Scheffler takes a two-stroke lead" outranked a golf episode's
    own category and the PGA Tour played over a lump of metal. §282's case
    is a team beside a node of its own sport; a word on another facet's
    branch is another sense of the word, never the episode's subject.
    """
    if not category:
        return ""
    own_facet = _facet_of_node(tree, category, facets)
    ranked = sorted((n for n in words_nodes
                     if not own_facet
                     or _facet_of_node(tree, n, facets) == own_facet),
                    key=lambda n: (-_depth(tree, n, facets), n))
    if not ranked or _depth(tree, ranked[0], facets) < SUBJECT_DEPTH:
        return ""
    # §751: and **more specific than the category**. A league, team or
    # person is deeper than the generic node it outranked (a team at three
    # over sports betting at one); a sibling topic at the category's own
    # depth is not a named subject - "stadium dates" named `live touring`
    # beside a pop music episode's `pop music`, and the picture left the
    # episode's own node for its neighbour's.
    if _depth(tree, ranked[0], facets) <= _depth(tree, category, facets):
        return ""
    # §751: and never when the words also name something under the
    # category itself - they confirm it. "Ultra-processed food" sat under a
    # nutrition episode's own node, and "depression", one level deeper on
    # another branch and first by name, took its picture.
    try:
        if any(category in tree.ancestors(n) for n in ranked):
            return ""
    except Exception:  # noqa: BLE001 - the depth rule alone
        pass
    subject = ranked[0]
    if subject == category:
        return ""
    try:
        if (category in tree.ancestors(subject)
                or subject in tree.ancestors(category)):
            return ""
    except Exception:  # noqa: BLE001 - the category's picture, as before
        return ""
    return subject


def _within_facets(tree, nodes, tags, facets) -> list:
    """The nodes the words name that sit under a facet the tile is filed
    under, or all of them when none does (12.2, the owner: "first thing I
    see is the same thumbnail?").

    A watched Lakers story, "Luka Doncic opens up about retiring in Los
    Angeles", and a Dodgers one both wore a city's picture under WORLD:
    the words named the city as well as the team, the city's node sat
    deeper than the team's, and the deepest node won. The tile's own tags
    said sport all along. A word on another facet's branch is another
    sense of the episode's words - the rule §510 keeps for a category -
    so with no category the tile's declared facets do the same job. Only
    a narrowing: a tile whose tags name no facet, or whose words name
    nothing under its facets, reads every node as before."""
    nodes = list(nodes or ())
    try:
        import topics

        wanted = {f for f in (topics._root_facet(t) for t in tags or ())
                  if f in facets}
    except Exception:  # noqa: BLE001 - every node, as before
        return nodes
    if not wanted or not nodes:
        return nodes
    kept = [n for n in nodes if _facet_of_node(tree, n, facets) in wanted]
    return kept or nodes


def _depth(tree, node_id: str, facets: frozenset) -> int:
    # A facet is depth -1 so any real node under it wins; the tree's own
    # roots are depth 0.
    if node_id in facets:
        return -1
    return tree.depth_of(node_id) if hasattr(tree, "depth_of") else 0


# --------------------------------------------------------------------------
# Generation (background only)
# --------------------------------------------------------------------------


@dataclass
class Scene:
    node: str
    scene: str
    flagged: bool
    #: False for a node that is not a subject (a filler word, a slur): it is
    #: recorded as skipped and never painted (§169).
    paintable: bool = True


@dataclass
class Painting:
    image: bytes
    mime: str


class GenerationError(Exception):
    """One attempt failed in a way worth recording."""


class StopRun(Exception):
    """A failure about the deployment, not the picture - a rejected key, a
    billing account, an API that is switched off. Stops the whole run and
    records nothing against the node, because marking two hundred nodes
    failed over one missing setting would make every one of them wait for
    somebody to retry it by hand."""


Writer = Callable[[list[str]], Awaitable[list[Scene]]]
Painter = Callable[[str], Awaitable[Painting]]
Checker = Callable[[bytes, str, str], Awaitable[tuple[dict, float]]]


def writer_line(tree, thumb_store: "ThumbnailStore", row_id: str) -> str:
    """What the scene writer is given for one picture: the node's path, and
    for an extra picture (`node#2`) the path with its number and the scenes
    its other pictures already show, so the new one is a different scene
    rather than a second painting of the same (§177)."""
    node = node_of(row_id)
    path = path_text(tree, node)
    if row_id == node:
        return path
    others = []
    for t in thumb_store.all():
        if node_of(t.node_id) == node and t.node_id != row_id and t.scene:
            others.append(t.scene.strip().rstrip("."))
    line = f"{path} {PICTURE_MARK}{picture_number(row_id)}"
    if others:
        line += " | its other pictures show: " + "; ".join(others[:6])
    return line


def scene_row(written: str) -> str:
    """The row a written scene's `node` names: "american football #2 | its
    other pictures..." -> "american football#2"."""
    head = (written or "").split(" | ", 1)[0].split(" > ")[-1].strip().lower()
    return re.sub(r"\s*" + re.escape(PICTURE_MARK) + r"\s*", PICTURE_MARK, head)


def path_text(tree, node_id: str) -> str:
    """'sports > american football > college football'."""
    chain = list(reversed(tree.ancestors(node_id))) if node_id not in _facets() \
        else []
    return " > ".join(chain + [node_id])


def _facets() -> frozenset:
    import topics

    return topics.FACETS


def build_prompt(scene: str) -> str:
    return f"{scene.strip().rstrip('.')}. {HOUSE_STYLE}"


_NAMEISH = re.compile(r"[a-z0-9]+")


def names_leak(node_id: str, scene: str, flagged: bool) -> bool:
    """Whether a scene repeats the name of a flagged subject.

    The writer is told not to, and this is the cheap code-side belt to its
    braces: "nfl" in the scene for the node "nfl" is exactly the prompt that
    paints a shield. Only for flagged nodes - "college football" in a scene
    about college football is the point.
    """
    if not flagged:
        return False
    words = _NAMEISH.findall(scene.lower())
    target = _NAMEISH.findall(node_id.lower())
    if not target:
        return False
    n = len(target)
    return any(words[i:i + n] == target for i in range(len(words) - n + 1))


def _price_tokens(usage) -> float:
    """What one Claude call cost, priced from its usage. Labelled priced, not
    billed, the way `metering` says it."""
    from config import settings

    try:
        return (int(getattr(usage, "input_tokens", 0) or 0)
                * settings.thumbnails_claude_input_per_mtok / 1e6
                + int(getattr(usage, "output_tokens", 0) or 0)
                * settings.thumbnails_claude_output_per_mtok / 1e6)
    except Exception:  # noqa: BLE001
        return 0.0


async def claude_writer(paths: list[str]) -> list[Scene]:
    """Ask Claude for a scene per path, in one call."""
    import credentials
    from anthropic_client import build_async_client
    from config import settings

    client = build_async_client(credentials.active("ANTHROPIC_API_KEY"))
    listing = "\n".join(f"- {p}" for p in paths)
    response = await asyncio.wait_for(
        client.messages.create(
            model=settings.thumbnails_model,
            max_tokens=8000,
            system=WRITER_SYSTEM,
            output_config={"effort": "low",
                           "format": {"type": "json_schema",
                                      "schema": WRITER_SCHEMA}},
            messages=[{"role": "user", "content":
                       "Write one scene for each topic path. Use the last "
                       "part of each path, exactly as written, as `node`.\n\n"
                       + listing}],
        ),
        timeout=float(settings.thumbnails_timeout_seconds))
    # The day's spend (§481), priced at `metering.PRICES` there.
    import metering

    metering.count_call("thumbnails", settings.thumbnails_model,
                        getattr(response, "usage", None))
    if getattr(response, "stop_reason", "") == "refusal":
        raise GenerationError("the scene writer declined")
    text = next(b.text for b in response.content if b.type == "text")
    rows = (json.loads(text) or {}).get("scenes") or []
    return [Scene(str(r.get("node", "")).strip().lower(),
                  str(r.get("scene", "")).strip(),
                  bool(r.get("names_real_entity")),
                  r.get("paintable") is not False)
            for r in rows if r.get("scene")]


#: Where both Google request shapes live.
_GOOGLE_API = "https://generativelanguage.googleapis.com/v1beta/"

#: The image model a run actually uses, once a 404 has made it look one up.
#: In-process: the next restart asks again, which costs one listing call.
_RESOLVED_MODEL: Optional[str] = None


_STYLE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                ".png": "image/png", ".webp": "image/webp"}
#: More pictures past three buy little and every one is paid for as input on
#: every request.
MAX_STYLE_REFERENCES = 3
_STYLE_CACHE: dict[str, list[tuple[str, str]]] = {}


def style_dir() -> Optional[str]:
    """Where the reference pictures are, or None when switched off."""
    from config import settings
    from paths import PROJECT_ROOT

    given = settings.thumbnails_style_dir
    if not given or given in ("0", "off", "false", "none"):
        return None
    return given if os.path.isabs(given) else str(PROJECT_ROOT / given)


#: How far in from each edge a reference picture is cut before it is sent.
REFERENCE_INSET = 0.08


def _edge_to_edge(data: bytes, mime: str) -> tuple[bytes, str]:
    """A reference picture with its edges cut away (§177).

    Watercolours fade to paper at their edges, and an image model copies
    what it is shown more closely than what it is told: the shipped
    reference's faded right side and corners were a pale edge on nearly
    every picture, whatever the prompt said. Shown only painted middle, the
    model paints to the edge. Without Pillow the picture goes as it is."""
    try:
        from PIL import Image
    except ImportError:
        return data, mime
    try:
        with Image.open(io.BytesIO(data)) as im:
            im = _trim_pale_edges(im.convert("RGB"))
            w, h = im.size
            dx, dy = int(w * REFERENCE_INSET), int(h * REFERENCE_INSET)
            im = im.crop((dx, dy, w - dx, h - dy))
            out = io.BytesIO()
            im.save(out, "JPEG", quality=90)
            return out.getvalue(), "image/jpeg"
    except Exception:  # noqa: BLE001 - an unreadable file goes as it is
        return data, mime


def style_references() -> list[tuple[str, str]]:
    """The house style's reference pictures as (mime, base64), read once per
    process. Never raises: a missing folder is no references, which
    `health()` reports rather than the painter failing."""
    folder = style_dir()
    if folder is None:
        return []
    if folder not in _STYLE_CACHE:
        found: list[tuple[str, str]] = []
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            names = []
        for name in names:
            mime = _STYLE_TYPES.get(os.path.splitext(name)[1].lower())
            if not mime:
                continue
            try:
                with open(os.path.join(folder, name), "rb") as fh:
                    data, mime = _edge_to_edge(fh.read(), mime)
                    found.append((mime, base64.b64encode(data).decode()))
            except OSError:
                continue
            if len(found) == MAX_STYLE_REFERENCES:
                break
        if not found:
            log.warning("thumbnails: no style reference pictures in %s; the "
                        "house style is described in words only", folder)
        _STYLE_CACHE[folder] = found
    return _STYLE_CACHE[folder]


def _is_imagen(model: str) -> bool:
    return model.split("/")[-1].startswith("imagen")


async def _google_post(model: str, prompt: str, key: str):
    """One image request in whichever shape `model` takes: Imagen's
    `:predict`, or a Gemini image model's `:generateContent`."""
    import httpx

    from config import settings

    model = model.split("/")[-1]
    if _is_imagen(model):
        url = f"{_GOOGLE_API}models/{model}:predict"
        # Imagen takes no reference picture; HOUSE_STYLE is all it gets.
        # Adults only, since the house style has small anonymous figures.
        body = {"instances": [{"prompt": prompt}],
                "parameters": {"sampleCount": 1, "aspectRatio": "4:3",
                               "personGeneration": "allow_adult"}}
    else:
        # The reference pictures first, then what to take from them, then
        # the scene. A Gemini image model has no person switch; the checker
        # refuses a face or a real person. No `imageSize`: 1K is the
        # default, and a model the 404 fallback picks may not accept the
        # field - a 400 would fail every node.
        url = f"{_GOOGLE_API}models/{model}:generateContent"
        refs = style_references()
        parts: list[dict] = [{"inlineData": {"mimeType": m, "data": d}}
                             for m, d in refs]
        text = f"{STYLE_REFERENCE_NOTE} {prompt}" if refs else prompt
        parts.append({"text": text})
        body = {"contents": [{"parts": parts}],
                "generationConfig": {
                    "responseModalities": ["IMAGE"],
                    "imageConfig": {"aspectRatio": "4:3"}}}
    import provider_usage

    try:
        async with httpx.AsyncClient(
                timeout=settings.thumbnails_timeout_seconds) as http:
            resp = await http.post(url, json=body,
                                   headers={"x-goog-api-key": key})
    except Exception as exc:
        provider_usage.record("gemini", ok=False, detail="images",
                              why=type(exc).__name__)
        raise
    # Every image request, counted where it goes out (§480); what a made
    # picture cost is `record_spend`'s, below, and the day's spend.
    code = int(getattr(resp, "status_code", 0) or 0)
    provider_usage.record("gemini", ok=200 <= code < 300, detail="images",
                          why=f"HTTP {code}")
    return resp


async def _image_models(key: str) -> list[str]:
    """The image models this key can call, best first. Never raises."""
    import httpx

    try:
        import provider_usage

        try:
            async with httpx.AsyncClient(timeout=20.0) as http:
                resp = await http.get(f"{_GOOGLE_API}models",
                                      params={"pageSize": 1000},
                                      headers={"x-goog-api-key": key})
        except Exception as exc:
            provider_usage.record("gemini", ok=False, detail="model list",
                                  why=type(exc).__name__)
            raise
        provider_usage.record("gemini", ok=resp.status_code == 200,
                              detail="model list", why=f"HTTP {resp.status_code}")
        rows = (resp.json() or {}).get("models") or [] \
            if resp.status_code == 200 else []
    except Exception:  # noqa: BLE001
        return []
    found = []
    for row in rows:
        name = str(row.get("name", "")).split("/")[-1]
        methods = row.get("supportedGenerationMethods") or []
        if _is_imagen(name) and "predict" in methods:
            found.append(name)
        elif "image" in name and "generateContent" in methods \
                and name.startswith("gemini"):
            found.append(name)

    def rank(name: str) -> tuple:
        # Flash before Pro (a picture shown at 150px), stable before preview,
        # and the newest version first.
        version = [int(x) for x in re.findall(r"\d+", name)[:2]]
        return ("flash" not in name, "preview" in name or "exp" in name,
                "lite" in name, [-v for v in version], name)

    return sorted(set(found), key=rank)


async def imagen_painter(prompt: str) -> Painting:
    """One image from Google's image model.

    `THUMBNAILS_IMAGE_MODEL` names it. Google retires image models by name
    (Imagen 4 was shut down on 2026-08-17 and answered every request with a
    404), so a 404 asks the key which image models it can call, uses the
    best one for the rest of this process, and says so in the log."""
    global _RESOLVED_MODEL
    from config import settings

    key = settings.gemini_api_key
    if not key:
        raise StopRun("GEMINI_API_KEY is not set")
    model = _RESOLVED_MODEL or settings.thumbnails_image_model
    resp = await _google_post(model, prompt, key)
    if resp.status_code == 404:
        available = [m for m in await _image_models(key) if m != model]
        if not available:
            raise StopRun(
                f"the image model {model!r} is not available to this key "
                "and it can call no other image model - set "
                "THUMBNAILS_IMAGE_MODEL, or check the key's project")
        log.warning("thumbnails: %r is not available to this key; using %r "
                    "(set THUMBNAILS_IMAGE_MODEL to choose)", model,
                    available[0])
        model = _RESOLVED_MODEL = available[0]
        resp = await _google_post(model, prompt, key)
    if resp.status_code != 200:
        # The body names the problem (a disabled API, a billing account, a
        # bad key) and never contains the key itself.
        detail = f"{model} answered {resp.status_code}: {resp.text[:300]}"
        if resp.status_code == 400:
            # A 400 is about this prompt - the model refusing it, or a field
            # it did not like - and is recorded against the node, so one bad
            # prompt cannot sit first in the queue and stop every run.
            raise GenerationError(detail)
        # A key, a billing account, a quota, an outage: about the
        # deployment, so the run stops and no node is blamed.
        raise StopRun(detail)
    data = resp.json() or {}
    for p in data.get("predictions") or []:
        raw = p.get("bytesBase64Encoded")
        if raw:
            return Painting(base64.b64decode(raw),
                            p.get("mimeType") or "image/png")
    # The last image that is not a draft: a thinking image model can return
    # interim pictures marked `thought` before the final one.
    final = None
    for cand in data.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            inline = part.get("inlineData") or part.get("inline_data") or {}
            if inline.get("data") and not part.get("thought"):
                final = inline
    if final is not None:
        return Painting(base64.b64decode(final["data"]),
                        final.get("mimeType") or final.get("mime_type")
                        or "image/png")
    # Both shapes return no image, rather than an error, when the model's
    # own safety filter drops the result.
    raise GenerationError(f"{model} returned no image (filtered)")


async def claude_checker(image: bytes, mime: str, subject: str
                         ) -> tuple[dict, float]:
    """Claude's yes/no answers about a picture, and what it cost."""
    import credentials
    from anthropic_client import build_async_client
    from config import settings

    client = build_async_client(credentials.active("ANTHROPIC_API_KEY"))
    response = await asyncio.wait_for(
        client.messages.create(
            model=settings.thumbnails_model,
            max_tokens=1000,
            system=CHECKER_SYSTEM,
            output_config={"effort": "low",
                           "format": {"type": "json_schema",
                                      "schema": CHECKER_SCHEMA}},
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {
                    "type": "base64", "media_type": mime,
                    "data": base64.standard_b64encode(image).decode()}},
                {"type": "text", "text":
                    f"This is meant to be a cover for the topic '{subject}' "
                    "(read broad to specific). "
                    "Does it contain a logo, text, a person (as defined), "
                    "an identifiable real product, a pale border or faded "
                    "edges, or obsolete equipment? Does it read as that "
                    "topic?"},
            ]}],
        ),
        timeout=float(settings.thumbnails_timeout_seconds))
    cost = _price_tokens(getattr(response, "usage", None))
    import metering

    metering.count_call("thumbnails", settings.thumbnails_model,
                        getattr(response, "usage", None))
    if getattr(response, "stop_reason", "") == "refusal":
        raise GenerationError("the checker declined")
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text), cost


#: `_trim_pale_edges`: a strip counts as unpainted paper when it is this
#: bright and this grey (0-255 HSV), and at most this share of a side goes.
_PAPER_VALUE, _PAPER_SATURATION, _TRIM_MAX = 222, 34, 0.18


def _trim_pale_edges(im):
    """Cut a white or faded border off each side (§167).

    The prompt and the checker both ask for a full-bleed painting; this is
    the belt to those braces, because a watercolour model's favourite habit
    is a margin of paper. A strip goes when it is bright *and* grey, so a
    pale blue sky along the top is kept - only paper is taken."""
    hsv = im.convert("HSV")
    w, h = im.size
    step_x, step_y = max(1, w // 100), max(1, h // 100)

    def paper(box) -> bool:
        from PIL import ImageStat
        mean = ImageStat.Stat(hsv.crop(box)).mean
        return mean[2] >= _PAPER_VALUE and mean[1] <= _PAPER_SATURATION

    left, top, right, bottom = 0, 0, w, h
    while left < w * _TRIM_MAX and paper((left, top, left + step_x, bottom)):
        left += step_x
    while w - right < w * _TRIM_MAX and paper((right - step_x, top, right,
                                                bottom)):
        right -= step_x
    while top < h * _TRIM_MAX and paper((left, top, right, top + step_y)):
        top += step_y
    while h - bottom < h * _TRIM_MAX and paper((left, bottom - step_y,
                                                 right, bottom)):
        bottom -= step_y
    if (left, top, right, bottom) == (0, 0, w, h):
        return im
    return im.crop((left, top, right, bottom))


def _resize(image: bytes, width: int, height: Optional[int], fmt: str,
            inset: float = 0.0, trim: bool = True) -> tuple[bytes, str]:
    """Crop to 4:3 and scale. Without Pillow the original is returned as it
    came, which is larger and still correct. `trim=False` is a picture a
    person uploaded: its pale edges are kept (cut to shape, never
    second-guessed), a phone's rotation is applied and a transparent
    background is drawn white rather than black."""
    try:
        from PIL import Image
    except ImportError:
        log.warning("thumbnails: Pillow is not installed, so the picture is "
                    "stored uncropped at full size (pip install Pillow)")
        return image, "image/png"
    with Image.open(io.BytesIO(image)) as im:
        if trim:
            im = _trim_pale_edges(im.convert("RGB"))
        else:
            from PIL import ImageOps

            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                ground = Image.new("RGB", im.size, (255, 255, 255))
                ground.paste(im, mask=im.getchannel("A"))
                im = ground
            im = im.convert("RGB")
        if inset > 0:
            w, h = im.size
            dx, dy = int(w * inset), int(h * inset)
            im = im.crop((dx, dy, w - dx, h - dy))
        w, h = im.size
        target = 4 / 3
        if w / h > target:
            cut = int(h * target)
            im = im.crop(((w - cut) // 2, 0, (w - cut) // 2 + cut, h))
        elif w / h < target:
            cut = int(w / target)
            im = im.crop((0, (h - cut) // 2, w, (h - cut) // 2 + cut))
        height = height or int(width * 3 / 4)
        im = im.resize((width, height), Image.LANCZOS)
        out = io.BytesIO()
        if fmt == "webp":
            im.save(out, "WEBP", quality=80, method=6)
            return out.getvalue(), "image/webp"
        im.save(out, "JPEG", quality=88)
        return out.getvalue(), "image/jpeg"


def fingerprint(image: bytes) -> Optional[int]:
    """A 64-bit difference hash of a picture, or None without Pillow or for
    an unreadable image. Two paintings of the same scene land a few bits
    apart; two different scenes, dozens."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(image)) as im:
            small = im.convert("L").resize((9, 8), Image.LANCZOS)
            px = list(small.tobytes())
    except Exception:  # noqa: BLE001 - no fingerprint, no duplicate check
        return None
    bits = 0
    for row in range(8):
        for col in range(8):
            left, right = px[row * 9 + col], px[row * 9 + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return bits


#: Fingerprints of stored pictures, keyed on the row's `updated_at` so a
#: repaint is a new entry rather than a stale one.
_PRINTS: dict[tuple, Optional[int]] = {}
MAX_PRINTS = 8000


def duplicate_of(thumb_store: "ThumbnailStore", node_id: str,
                 image: bytes) -> str:
    """Another node whose stored picture is this one, or "".

    Compared against every other node's picture, live or waiting, and any
    repaint held beside one, so a picture cannot go live as a copy of one
    already on tiles or about to be."""
    mine = fingerprint(image)
    if mine is None:
        return ""
    for other in thumb_store.all():
        # Only pictures that are, or may become, live: a rejected or failed
        # one is on no tile and never will be.
        if other.node_id == node_id or (
                other.status not in (STATUS_APPROVED, STATUS_REVIEW)
                and not other.pending):
            continue
        for pending in (False, True):
            memo = (thumb_store.path, other.node_id, pending, other.updated_at)
            if memo in _PRINTS:
                theirs = _PRINTS[memo]
            else:
                held = thumb_store.image(other.node_id, any_status=True,
                                         pending=pending)
                theirs = fingerprint(held[0]) if held else None
                # A held repaint carries no version of its own, so only the
                # live picture's print is kept.
                if not pending and len(_PRINTS) < MAX_PRINTS:
                    _PRINTS[memo] = theirs
            if theirs is not None and bin(mine ^ theirs).count("1") <= DUPLICATE_BITS:
                return other.node_id
    return ""


def failed_checks(check: dict) -> list[str]:
    bad = [k for k in _FAILS_ON if check.get(k)]
    if not check.get("matches_subject", True):
        bad.append("off_subject")
    if check.get("duplicate_of"):
        bad.append("duplicate")
    return bad


def _hold(thumb_store: ThumbnailStore, live: bool, node_id: str, facet: str,
          scene: Scene, prompt: str, image: bytes, mime: str, check: dict,
          tries: int, spent: float, reason: str) -> Thumb:
    """Store a picture that waits for a person. Beside the live picture when
    there is one, so tiles keep it until the new one is approved; as the
    node's row when there is not."""
    if live:
        reason += "; the live picture stays until this one is approved"
        thumb_store.put_pending(node_id, image, mime, scene.scene, check,
                                tries, spent, reason)
        return Thumb(node_id, STATUS_REVIEW, facet=facet, mime=mime,
                     scene=scene.scene, prompt=prompt, check=check,
                     attempts=tries, cost_usd=spent, flagged=scene.flagged,
                     reason=reason, updated_at=time.time(), pending=True)
    thumb = Thumb(node_id, STATUS_REVIEW, facet=facet, mime=mime,
                  scene=scene.scene, prompt=prompt, check=check,
                  attempts=tries, cost_usd=spent, flagged=scene.flagged,
                  reason=reason, updated_at=time.time())
    thumb_store.put(thumb, image)
    return thumb


async def make_one(node_id: str, scene: Scene, facet: str, *,
                   painter: Painter, checker: Checker,
                   attempts: int, review: str,
                   thumb_store: ThumbnailStore,
                   room: Optional[Callable[[], bool]] = None,
                   subject: Optional[str] = None) -> Thumb:
    """Paint, check, and store the outcome. Raises only `StopRun` - a problem
    with the deployment, or the daily ceiling reached before an attempt - and
    then stores nothing.

    **One paid image per run by default** (§169): a border is cropped off in
    code, a taste failure is held for a person, and only a hard failure
    (logo, text, a real person, a real product) is painted again - and only
    while `attempts` allows, which by default is once. A picture that still
    fails is held for review, never live and never thrown away, so a person
    can overrule the checker without paying for another. `subject` is the
    node's path, which is what the checker judges "on subject" against.

    **A node that already has a live picture keeps it** unless the new one
    goes straight to live: a repaint waiting for a person is held beside it
    (`put_pending`), and a repaint that produced nothing only counts its
    attempts. The returned `Thumb` says what happened to *this* run."""
    from config import settings

    previous = thumb_store.get(node_id)
    live = (previous is not None and previous.status == STATUS_APPROVED
            and thumb_store.image(node_id) is not None)
    subject = subject or node_id
    prompt = build_prompt(scene.scene)
    if not scene.paintable:
        # Not a subject at all ("please", a slur): skipped before a single
        # image is paid for, and not retried unless somebody asks.
        reason = "not a subject worth a picture; skipped, nothing painted"
        if live:
            thumb_store.note_failed_repaint(node_id, 0, 0.0, reason)
        else:
            thumb_store.put(Thumb(node_id, STATUS_FAILED, facet=facet,
                                  scene=scene.scene, flagged=scene.flagged,
                                  reason=reason, updated_at=time.time()),
                            None)
        return Thumb(node_id, STATUS_FAILED, facet=facet, scene=scene.scene,
                     flagged=scene.flagged, reason=reason,
                     updated_at=time.time())
    spent = 0.0
    tries = 0
    last_reason = ""
    last_check: dict = {}
    #: The last paid picture that failed a check, held at the end if no later
    #: attempt does better - a paid image is never thrown away (§169).
    candidate: Optional[tuple] = None
    leaked = names_leak(node_of(node_id), scene.scene, scene.flagged)
    if leaked:
        last_reason = "the scene named the subject; not painted"
    for _ in range(0 if leaked else max(1, attempts)):
        if room is not None and not room():
            # Checked per image rather than per node, so a node that needs
            # three attempts cannot take the day two images past its ceiling.
            raise StopRun("the daily image ceiling is reached")
        tries += 1
        image_cost = settings.thumbnails_image_price
        try:
            painting = await painter(prompt)
        except StopRun:
            raise
        except GenerationError as exc:
            last_reason = str(exc)
            # Counted against the daily ceiling either way (it was a
            # request). A filtered result returns no image, so it is priced
            # at nothing and painted again; a refused prompt will be refused
            # again, so the node fails now.
            thumb_store.record_spend(node_id, 1, 0.0)
            if "filtered" in last_reason:
                continue
            break
        except Exception as exc:  # noqa: BLE001 - the network, not the node
            raise StopRun(f"painter failed: {exc}") from exc
        spent += image_cost
        thumb_store.record_spend(node_id, 1, image_cost)
        # And in the day's model spend beside Claude's (§481), priced as the
        # tile store prices it (`THUMBNAILS_IMAGE_PRICE`).
        import provider_usage

        provider_usage.spend("thumbnails", "google:" + str(
            _RESOLVED_MODEL or settings.thumbnails_image_model).split("/")[-1],
            usd=image_cost)
        try:
            # Off the event loop: a Lanczos resize and a WebP encode are tens
            # of milliseconds each, and this runs inside a server.
            check_copy, check_mime = await asyncio.to_thread(
                _resize, painting.image, CHECK_WIDTH, None, "jpeg")
            stored, stored_mime = await asyncio.to_thread(
                _resize, painting.image, STORED_WIDTH, STORED_HEIGHT, "webp")
        except Exception as exc:  # noqa: BLE001 - an unreadable image
            last_reason = f"unreadable image: {exc}"
            continue
        try:
            check, check_cost = await checker(check_copy, check_mime, subject)
            spent += check_cost
        except Exception as exc:  # noqa: BLE001
            # **Unchecked is not clean.** A picture nobody inspected never
            # goes live on its own; it waits for a person.
            return _hold(thumb_store, live, node_id, facet, scene, prompt,
                         stored, stored_mime, {}, tries, spent,
                         f"not checked ({exc}); needs a person")
        # Its own picture, not another node's (9.30 #7).
        twin = await asyncio.to_thread(duplicate_of, thumb_store, node_id,
                                       stored)
        if twin:
            check = dict(check, duplicate_of=twin)
        last_check = check
        bad = failed_checks(check)
        fixed = [b for b in bad if b in _FIXABLE]
        if fixed:
            # A pale edge is the one fault code can mend for free: cut it off
            # rather than pay for another painting.
            try:
                stored, stored_mime = await asyncio.to_thread(
                    _resize, painting.image, STORED_WIDTH, STORED_HEIGHT,
                    "webp", BORDER_INSET)
                bad = [b for b in bad if b not in _FIXABLE]
                # Said on the review page as mended, not as a failure: it
                # cost no second picture.
                check = dict(check, cropped=fixed)
            except Exception:  # noqa: BLE001 - left as a failure below
                pass
        hard = [b for b in bad if b not in _SOFT]
        if hard and tries < max(1, attempts):
            last_reason = "checker found: " + ", ".join(bad)
            candidate = (stored, stored_mime, check, last_reason)
            continue
        if bad:
            found = "checker found: " + ", ".join(bad)
            if twin:
                found += f" (the same picture as {twin!r})"
            return _hold(thumb_store, live, node_id, facet, scene, prompt,
                         stored, stored_mime, check, tries, spent,
                         found + "; held for you rather than painted again")
        hold = review == "all" or (review == "flagged" and scene.flagged)
        if hold:
            return _hold(thumb_store, live, node_id, facet, scene, prompt,
                         stored, stored_mime, check, tries, spent,
                         "names a real entity; waiting for approval"
                         if scene.flagged else "waiting for approval")
        thumb = Thumb(node_id, STATUS_APPROVED, facet=facet, mime=stored_mime,
                      scene=scene.scene, prompt=prompt, check=check,
                      attempts=tries, cost_usd=spent, flagged=scene.flagged,
                      updated_at=time.time())
        thumb_store.put(thumb, stored)
        return thumb
    if candidate is not None:
        image, mime, check, found = candidate
        return _hold(thumb_store, live, node_id, facet, scene, prompt,
                     image, mime, check, tries, spent,
                     found + "; held for you rather than painted again")
    reason = last_reason or "no clean picture"
    if live:
        # **A failed repaint keeps the picture that was live.** Repainting is
        # asking for a better one; getting none must not take the one that
        # was already on tiles away and drop them back to the parent's.
        reason = "repaint failed, kept the live picture: " + reason
        thumb_store.note_failed_repaint(node_id, tries, spent, reason)
        return Thumb(node_id, STATUS_FAILED, facet=facet, scene=scene.scene,
                     attempts=tries, cost_usd=spent, flagged=scene.flagged,
                     reason=reason, updated_at=time.time())
    thumb = Thumb(node_id, STATUS_FAILED, facet=facet, scene=scene.scene,
                  prompt=prompt, check=last_check, attempts=tries,
                  cost_usd=spent, flagged=scene.flagged, reason=reason,
                  updated_at=time.time())
    thumb_store.put(thumb, None)
    return thumb


# --------------------------------------------------------------------------
# A picture a person uploads
# --------------------------------------------------------------------------

#: The largest upload taken, before it is cut to 4:3 and shrunk.
MAX_UPLOAD_BYTES = 12 * 1024 * 1024
UPLOAD_MODES = ("replace", "add")


class UploadError(ValueError):
    """An upload refused, in a sentence the review page can show."""


def next_picture_id(thumb_store: ThumbnailStore, node_id: str) -> str:
    """The row id an added picture of `node_id` takes: one past the highest
    `node#N` held, whatever its status, so it never overwrites one."""
    base = node_of(node_id)
    numbers = [picture_number(t.node_id) for t in thumb_store.all()
               if node_of(t.node_id) == base]
    return picture_id(base, max(numbers, default=0) + 1)


def upload(thumb_store: ThumbnailStore, node_id: str, image: bytes,
           mode: str = "replace") -> Thumb:
    """Put a person's own picture on a node, live at once (§813, the owner
    12.8: "add or replace manually, with an external image upload").

    `replace` swaps the picture of the row `node_id` - live, held, failed
    or rejected - for this one, and drops any repaint waiting beside it: a
    person chose this picture over both. `add` keeps the row and makes the
    node's next extra picture (`node#N`, 11.9), live beside the
    others. Either way it is cut to 4:3 and stored like a painted one, its
    version (so its URL) is new, and it costs nothing: no model is asked,
    so no spend row and nothing against the daily ceiling. Approved without
    review because a person is the review."""
    if mode not in UPLOAD_MODES:
        raise UploadError(f"mode is one of {', '.join(UPLOAD_MODES)}")
    if not image:
        raise UploadError("No image was sent.")
    if len(image) > MAX_UPLOAD_BYTES:
        raise UploadError(f"That image is over "
                          f"{MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    row = thumb_store.get(node_id)
    if row is None:
        raise UploadError("No picture row for that node.")
    try:
        from PIL import Image

        with Image.open(io.BytesIO(image)) as im:
            im.verify()
        # A picture that passes the quick check can still fail to decode.
        stored, mime = _resize(image, STORED_WIDTH, STORED_HEIGHT, "webp",
                               trim=False)
    except ImportError as exc:
        raise UploadError("Pillow is not installed on the server "
                          "(pip install Pillow).") from exc
    except Exception as exc:  # noqa: BLE001 - not a picture Pillow can read
        raise UploadError("That file is not an image the server can read "
                          "(use JPEG, PNG, WebP or GIF).") from exc
    target = node_id if mode == "replace" else next_picture_id(thumb_store,
                                                               node_id)
    # No scene: its words choose among a node's pictures by the question
    # (`choose_picture`, §751), and nobody has described this one - so it
    # is chosen by the even hash spread, never by a stray word.
    thumb = Thumb(target, STATUS_APPROVED, facet=row.facet, mime=mime,
                  scene="", check={"uploaded": True},
                  flagged=row.flagged, updated_at=time.time())
    thumb_store.put(thumb, stored)
    return thumb_store.get(target) or thumb


def wanted(tree, thumb_store: ThumbnailStore, *, regenerate: bool = False,
           retry_failed: bool = False, only: Iterable[str] = ()) -> list[str]:
    """Nodes that need a picture, broadest first.

    By default, only nodes with no row at all: a failed node is not retried
    on its own (it failed for a reason, and a sweep that retried it forever
    would spend the daily ceiling on one subject). `retry_failed` takes those
    back; `regenerate` repaints whatever is named, or everything.

    Facets first, then nodes a tile has asked for, then depth, then most
    listeners.
    """
    only = [o.strip().lower() for o in only if o and o.strip()]
    facets = _facets()
    nodes = tree.nodes() if hasattr(tree, "nodes") else {}
    if only:
        pool = [o for o in only if node_of(o) in nodes or node_of(o) in facets]
    else:
        pool = sorted(facets) + list(nodes)
    have = {t.node_id: t.status for t in thumb_store.all()}
    # A grown node the gate has not kept is not painted (§779): it borrows
    # its parent's picture until the auditor or the owner says the tree
    # needs it. Naming a node (`only`) paints it whatever the gate says.
    on_hold: frozenset = frozenset()
    if not only:
        import category_gate

        on_hold = category_gate.held(tree)
    # §826, the owner 2026-12-09: "I don't want new thumbnails made for every
    # new node, so don't make them yet and we can use some that are already
    # made." A node with no picture is not given a first one
    # (`THUMBNAILS_NEW_NODES=0`); it borrows the nearest painted one above
    # it, as every tile and the player already do (`pick_for_tile`). A node
    # named by hand (`only`) is still painted.
    from config import settings as _settings

    first_pictures = bool(only) or _settings.thumbnails_new_nodes
    out = []
    for node_id in pool:
        if node_id in on_hold:
            continue
        status = have.get(node_id)
        if status is None and not first_pictures and node_id not in facets:
            continue
        if status is None or regenerate:
            out.append(node_id)
        elif status == STATUS_FAILED and (retry_failed or only):
            out.append(node_id)
    if not only and not regenerate:
        # A broad node's extra pictures (11.9), once its first is live -
        # only for the most searched of them (§778).
        out.extend(more_pictures_wanted(tree, have))

    # Then nodes a tile has actually asked for (`asked_for`): since a tile
    # never borrows its parent's picture, an unpainted node on a page is a
    # tile drawing the line icon today.
    asked = asked_for()

    def order(n: str):
        if node_of(n) != n:
            # Every node's first picture comes before any node's second.
            base = node_of(n)
            return (2, picture_number(n), 0 if base in facets else 1, n)
        if n in facets:
            return (-1, 0, 0, n)
        node = nodes.get(n)
        return (0 if n in asked else 1, node.depth if node else 0,
                -(node.listeners if node else 0), n)

    return sorted(dict.fromkeys(out), key=order)


def broad_nodes(tree) -> list[str]:
    """The nodes that may hold `THUMBNAILS_BROAD_PICTURES` pictures (the
    most searched of them do, `most_searched_broad`): the facets
    and every node directly under one - where an episode filed broadly, or
    borrowing from an unpainted subject below, lands."""
    facets = _facets()
    nodes = tree.nodes() if hasattr(tree, "nodes") else {}
    return sorted(facets) + sorted(
        n for n in nodes if tree.depth_of(n) <= 1 and n not in facets)


#: Where the sweep learns what is searched: a callable returning the
#: category node of every kept search episode, one entry per episode
#: (`app` sets it at import, from the script cache). None - a tool run
#: offline, a test - means nothing is known, and then no extra is painted:
#: an extra is spent on evidence of demand, never on its absence (§778).
_SEARCH_SOURCE: Optional[Callable[[], Iterable[str]]] = None


def set_search_source(source: Optional[Callable[[], Iterable[str]]]) -> None:
    global _SEARCH_SOURCE
    _SEARCH_SOURCE = source


def searched_broad(tree) -> dict[str, int]:
    """{broad node: kept searches filed at it or anywhere beneath it}."""
    if _SEARCH_SOURCE is None:
        return {}
    try:
        filed = list(_SEARCH_SOURCE() or ())
    except Exception:  # noqa: BLE001 - no count is "paint no extra"
        log.exception("thumbnails: could not count searches per node")
        return {}
    broad = set(broad_nodes(tree))
    out: dict[str, int] = {}
    for node in filed:
        node = (node or "").strip().lower()
        if not node:
            continue
        for above in {node, *tree.ancestors(node)} & broad:
            out[above] = out.get(above, 0) + 1
    return out


def most_searched_broad(tree) -> list[str]:
    """The broad nodes that may hold extra pictures (§778), most searched
    first: the `THUMBNAILS_BROAD_NODES` most searched nodes directly under
    a facet, and the facets themselves - each with at least
    `THUMBNAILS_BROAD_MIN_SEARCHES` kept searches. A facet counts every
    search beneath it, so ranked with the nodes the eight of them would
    take eight places; they are every unplaced episode's fallback and
    qualify on the floor alone. 0 nodes means no extras at all."""
    from config import settings

    most = max(0, int(settings.thumbnails_broad_nodes))
    least = max(1, int(settings.thumbnails_broad_min_searches))
    if not most:
        return []
    facets = _facets()
    counts = searched_broad(tree)
    ranked = sorted((n for n, c in counts.items() if c >= least),
                    key=lambda n: (-counts[n], n))
    return ([n for n in ranked if n in facets]
            + [n for n in ranked if n not in facets][:most])


def more_pictures_wanted(tree, have: dict) -> list[str]:
    """Row ids of the extra pictures the most searched broad nodes still
    lack (`node#2`, ...), for nodes whose first picture is live. A failed
    extra is not retried on its own, as a failed node is not. A broad node
    that is searched sparsely holds one picture; extras it was already
    given stay and are worn, but no more are painted (§778)."""
    from config import settings

    wanted_count = max(1, int(settings.thumbnails_broad_pictures))
    if wanted_count < 2:
        return []
    out = []
    for node_id in most_searched_broad(tree):
        if have.get(node_id) != STATUS_APPROVED:
            continue
        for number in range(2, wanted_count + 1):
            row_id = picture_id(node_id, number)
            if row_id not in have:
                out.append(row_id)
    return out


def daily_room(thumb_store: ThumbnailStore, now: Optional[float] = None) -> int:
    from config import settings

    now = time.time() if now is None else now
    used = thumb_store.images_since(now - 86400)
    return max(0, settings.thumbnails_daily_images - used)


def configured() -> tuple[bool, str]:
    """Whether generation can run here, and if not, why - one sentence."""
    from config import settings

    import credentials

    if not settings.gemini_api_key:
        return False, "GEMINI_API_KEY is not set"
    if not credentials.active("ANTHROPIC_API_KEY") and not os.environ.get(
            "ANTHROPIC_AUTH_TOKEN"):
        return False, "no Anthropic key for the scene writer and checker"
    return True, ""


_RUNNING = threading.Lock()


async def backfill(limit: int, *, only: Iterable[str] = (),
                   regenerate: bool = False, retry_failed: bool = False,
                   ignore_daily_cap: bool = False,
                   writer: Optional[Writer] = None,
                   painter: Optional[Painter] = None,
                   checker: Optional[Checker] = None,
                   thumb_store: Optional[ThumbnailStore] = None,
                   tree=None) -> dict:
    """Paint up to `limit` nodes that need a picture. Never raises.

    One at a time across the deployment (a second call while one runs
    returns at once), inside the daily image ceiling, and batched through the
    scene writer so a sweep of forty nodes is two Claude calls for scenes
    rather than forty.
    """
    if not _RUNNING.acquire(blocking=False):
        return {"skipped": "a run is already in progress"}
    thumb_store = thumb_store or (store() if _exists() else None)
    try:
        result = await _backfill(
            limit, only=only, regenerate=regenerate,
            retry_failed=retry_failed, ignore_daily_cap=ignore_daily_cap,
            writer=writer, painter=painter, checker=checker,
            thumb_store=thumb_store, tree=tree)
    finally:
        _RUNNING.release()
    # Kept, because a run that paints nothing records no node and no spend:
    # an Imagen key without billing, or a scene writer that failed, used to
    # leave the review page exactly as it was before Paint was pressed, with
    # the reason only in the server log (§164).
    target = thumb_store or (store() if _exists() else None)
    if target is not None:
        target.remember_run(result)
    return result


async def _backfill(limit: int, *, only: Iterable[str],
                    regenerate: bool, retry_failed: bool,
                    ignore_daily_cap: bool,
                    writer: Optional[Writer], painter: Optional[Painter],
                    checker: Optional[Checker],
                    thumb_store: Optional[ThumbnailStore], tree) -> dict:
    from config import settings

    try:
        writer = writer or claude_writer
        painter = painter or imagen_painter
        checker = checker or claude_checker
        if writer is claude_writer or painter is imagen_painter:
            ok, why = configured()
            if not ok:
                return {"skipped": why}
        thumb_store = thumb_store or store()
        if tree is None:
            import topics

            tree = topics.category_tree()
        room = limit
        if not ignore_daily_cap:
            # Each node costs one image by default and up to `attempts`;
            # the ceiling stops the rest.
            room = min(limit, daily_room(thumb_store))
        todo = wanted(tree, thumb_store, regenerate=regenerate,
                      retry_failed=retry_failed, only=only)[:max(0, room)]
        result = {"wanted": len(todo), "approved": 0, "review": 0,
                  "failed": 0, "spend_usd": 0.0, "nodes": []}
        if not todo:
            return result
        facets = _facets()
        batch = max(1, settings.thumbnails_writer_batch)
        for start in range(0, len(todo), batch):
            chunk = todo[start:start + batch]
            paths = {n: path_text(tree, node_of(n)) for n in chunk}
            asks = [writer_line(tree, thumb_store, n) for n in chunk]
            try:
                scenes = await writer(asks)
            except Exception as exc:  # noqa: BLE001
                log.warning("thumbnails: the scene writer failed (%s); "
                            "%d nodes wait for the next run", exc, len(chunk))
                result.setdefault("errors", []).append(f"writer: {exc}")
                continue
            by_node = {scene_row(s.node): s for s in scenes}
            for node_id in chunk:
                scene = by_node.get(node_id)
                if scene is None or not scene.scene:
                    result.setdefault("errors", []).append(
                        f"no scene for {node_id!r}")
                    continue
                if not ignore_daily_cap and daily_room(thumb_store) <= 0:
                    result["capped"] = True
                    return result
                node = node_of(node_id)
                facet = node if node in facets else \
                    _facet_of_node(tree, node, facets)
                if node in facets and not scene.paintable:
                    # The eight facets are every tile's last fallback; the
                    # writer may not skip one for being broad.
                    scene.paintable = True
                try:
                    thumb = await make_one(
                        node_id, scene, facet, painter=painter,
                        checker=checker,
                        attempts=settings.thumbnails_attempts,
                        review=settings.thumbnails_review,
                        thumb_store=thumb_store,
                        subject=paths.get(node_id),
                        room=None if ignore_daily_cap
                        else (lambda: daily_room(thumb_store) > 0))
                except StopRun as exc:
                    if "ceiling" in str(exc):
                        result["capped"] = True
                        return result
                    log.warning("thumbnails: stopping the run - %s", exc)
                    result["stopped"] = str(exc)
                    return result
                key = {STATUS_APPROVED: "approved", STATUS_REVIEW: "review"
                       }.get(thumb.status, "failed")
                result[key] += 1
                result["spend_usd"] = round(result["spend_usd"]
                                            + thumb.cost_usd, 4)
                result["nodes"].append({"node": node_id,
                                        "status": thumb.status,
                                        "reason": thumb.reason})
        return result
    except Exception as exc:  # noqa: BLE001 - never worth a failed sweep
        log.exception("thumbnails: the backfill failed")
        return {"failed_run": str(exc)}


def estimate(nodes: int) -> dict:
    """What painting `nodes` pictures should cost, before spending anything."""
    from config import settings

    expected_images = nodes * settings.thumbnails_expected_attempts
    image = expected_images * settings.thumbnails_image_price
    # A check is ~1.5k input tokens (the image) and ~100 out; a scene is a
    # share of one batched call.
    check = expected_images * (
        1600 * settings.thumbnails_claude_input_per_mtok / 1e6
        + 120 * settings.thumbnails_claude_output_per_mtok / 1e6)
    scenes = nodes * (60 * settings.thumbnails_claude_input_per_mtok / 1e6
                      + 70 * settings.thumbnails_claude_output_per_mtok / 1e6)
    return {"nodes": nodes, "expected_images": round(expected_images, 1),
            "images_usd": round(image, 2),
            "claude_usd": round(check + scenes, 2),
            "total_usd": round(image + check + scenes, 2),
            "basis": "priced from list prices, not billed"}


def health() -> dict:
    """What `/api/health` says. Opens nothing that does not exist."""
    from config import settings

    ok, why = configured()
    out = {"generation": settings.thumbnails,
           "configured": ok, "image_model": settings.thumbnails_image_model,
           "review": settings.thumbnails_review,
           # Paid paintings per node (§169). Said here because a value set
           # in the host's dashboard beats the code default silently.
           "attempts": settings.thumbnails_attempts,
           "style_references": len(style_references())}
    if style_dir() is not None and not out["style_references"]:
        out["style_warning"] = (f"no reference pictures in {style_dir()}; "
                                "the house style is words only")
    if not ok:
        out["reason"] = why
    if _exists():
        try:
            out.update(store().report())
        except Exception as exc:  # noqa: BLE001
            out["error"] = str(exc)
    else:
        out["counts"] = {s: 0 for s in STATUSES}
    return out
