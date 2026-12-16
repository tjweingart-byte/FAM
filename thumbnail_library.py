"""Every picture a category has worn, and the admin's way to change one
(PROBLEMS.md §923; docs/category-thumbnails-discovery.md).

A category's picture is still its own row in `thumbnails` (keyed by the
node id), and every reader - tiles, the player, `/api/thumb/` - reads that
row exactly as before. Beside the rows this module keeps:

* **`thumbnail_library`**: one row per distinct picture (by the sha256 of
  its stored bytes), with its size, dominant colour, the category it was
  first made for (`origin_node`) and when. A node row says which library
  picture it wears in `thumbnails.library_id`.
* **`category_thumbnail_history`**: every change made from the admin's
  Categories page, with a snapshot of the row it replaced, so Undo puts the
  row back exactly as it was.

**Assigning a library picture to a category writes it into the category's
row**, with a fresh version, so the app sees a new URL at once. A replaced
picture is never deleted: the bucket names a picture by its bytes, the row
and the library hold the same pointer, and `ThumbnailStore._release` keeps
any object the library names. Nothing here deletes a picture.

**The upload gate is strict** (`SPEC`, `check`): JPEG, PNG or WebP by their
bytes, 4:3 within 1%, at least the stored size, under the upload ceiling.
Anything else is refused with a sentence and nothing changes. A larger
picture of the right shape is scaled down, never cropped, never stretched,
never scaled up. The same `SPEC`, message templates included, is sent to the
browser, which runs the same checks before sending anything.

`sync` files pictures already on rows into the library. It is the backfill
and is safe to run any number of times: a row already filed is skipped.
"""
from __future__ import annotations

import base64
import colorsys
import hashlib
import io
import json
import logging
import re
import time
import uuid
from typing import Iterable, Optional

import image_store

log = logging.getLogger(__name__)

# --------------------------------------------------------------------------
# The upload spec: one constant, read by the server and sent to the browser
# --------------------------------------------------------------------------

#: What an upload may be. The minimum is the size every stored picture is
#: (`thumbnails.STORED_WIDTH` x `STORED_HEIGHT`, 4:3); the ceiling is the
#: one the Thumbnails page already takes (`thumbnails.MAX_UPLOAD_BYTES`).
#: Kept literal rather than imported so this module loads without the
#: painter; `tests/test_thumbnail_library.py` pins them to those constants.
SPEC: dict = {
    "mime_types": ["image/jpeg", "image/png", "image/webp"],
    "type_names": ["JPEG", "PNG", "WebP"],
    "aspect_width": 4,
    "aspect_height": 3,
    "aspect_tolerance": 0.01,
    "min_width": 480,
    "min_height": 360,
    "max_bytes": 12 * 1024 * 1024,
    # "This is a GIF": the article goes with the name.
    "type_phrases": {"JPEG": "a JPEG", "PNG": "a PNG", "WebP": "a WebP",
                     "GIF": "a GIF", "SVG": "an SVG", "BMP": "a BMP",
                     "TIFF": "a TIFF", "HEIC": "a HEIC", "AVIF": "an AVIF",
                     "PDF": "a PDF", "ICO": "an ICO",
                     "animated WebP": "an animated WebP",
                     "animated PNG": "an animated PNG"},
    # Filled from the file and the spec, never written with numbers in
    # them (`message`; the browser has the same formatter).
    "messages": {
        "too_large": "This file is {size}. The limit is {limit}.",
        "wrong_type": "This is {type_phrase}. Thumbnails must be {allowed}.",
        "unreadable": "This file couldn't be read as an image.",
        "wrong_aspect": ("This image is {width}×{height}. Thumbnails must "
                         "be {ratio}, for example {min_width}×{min_height}."),
        "too_small": ("This image is {width}×{height}. Thumbnails must be "
                      "at least {min_width}×{min_height}."),
    },
}

#: The order the checks run in, and every code a denial can carry.
CODES = ("too_large", "wrong_type", "unreadable", "wrong_aspect", "too_small")

#: The stored picture's format.
STORED_MIME = "image/webp"


def megabytes(n: int) -> str:
    """`9.2 MB`, `12 MB`: one decimal, dropped when it is zero."""
    value = round(n / (1024 * 1024), 1)
    text = f"{value:.1f}".rstrip("0").rstrip(".")
    return f"{text} MB"


def _allowed_text(names: list) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " or " + names[-1]


def message(code: str, measured: Optional[dict] = None,
            spec: Optional[dict] = None) -> str:
    """The sentence a denial shows, from its code and what was measured."""
    spec = spec or SPEC
    m = dict(measured or {})
    kind = m.get("type", "")
    values = {
        "size": megabytes(int(m.get("bytes", 0))),
        "limit": megabytes(spec["max_bytes"]),
        "type_phrase": spec["type_phrases"].get(kind, f"a {kind}" if kind else "this file"),
        "allowed": _allowed_text(spec["type_names"]),
        "width": m.get("width", 0), "height": m.get("height", 0),
        "ratio": f"{spec['aspect_width']}:{spec['aspect_height']}",
        "min_width": spec["min_width"], "min_height": spec["min_height"],
    }
    return spec["messages"][code].format(**values)


def sniff(data: bytes) -> str:
    """What a file is, from its first bytes; "" when not recognised. The
    name the browser reports and the file's extension are never asked."""
    head = bytes(data[:64])
    if head.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "WebP"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "GIF"
    if head.startswith(b"BM"):
        return "BMP"
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "TIFF"
    if head.startswith(b"%PDF"):
        return "PDF"
    if head.startswith(b"\x00\x00\x01\x00"):
        return "ICO"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"avif", b"avis"):
            return "AVIF"
        if brand in (b"heic", b"heix", b"hevc", b"heif", b"mif1", b"msf1"):
            return "HEIC"
    text = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if text.startswith(b"<svg") or text.startswith(b"<?xml") \
            or b"<svg" in bytes(data[:1024]).lower():
        return "SVG"
    return ""


ALLOWED = {"JPEG", "PNG", "WebP"}


def check(data: bytes, spec: Optional[dict] = None) -> dict:
    """Allow or deny a file: `{ok, code, message, measured}`. Never raises.
    `measured` holds what was found (type, bytes, width, height) so the
    page can say exactly what was wrong."""
    spec = spec or SPEC
    data = bytes(data or b"")
    measured: dict = {"bytes": len(data)}

    def deny(code: str) -> dict:
        return {"ok": False, "code": code, "measured": measured,
                "message": message(code, measured, spec)}

    if len(data) > spec["max_bytes"]:
        return deny("too_large")
    if not data:
        return deny("unreadable")
    kind = sniff(data)
    measured["type"] = kind
    if kind and kind not in ALLOWED:
        return deny("wrong_type")
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            fmt = (im.format or "").upper()
            if not kind:
                measured["type"] = {"JPEG": "JPEG", "PNG": "PNG",
                                    "WEBP": "WebP"}.get(fmt, fmt or "")
                return deny("wrong_type" if measured["type"] else "unreadable")
            if getattr(im, "is_animated", False) and getattr(im, "n_frames", 1) > 1:
                measured["type"] = f"animated {kind}"
                return deny("wrong_type")
            im.load()
            from PIL import ImageOps

            width, height = ImageOps.exif_transpose(im).size
    except Exception:  # noqa: BLE001 - whatever it is, it is not a picture
        return deny("unreadable")
    measured.update(width=width, height=height)
    target = spec["aspect_width"] / spec["aspect_height"]
    if abs(width / height - target) / target > spec["aspect_tolerance"]:
        return deny("wrong_aspect")
    if width < spec["min_width"] or height < spec["min_height"]:
        return deny("too_small")
    return {"ok": True, "code": "", "message": "", "measured": measured}


def process(data: bytes, spec: Optional[dict] = None) -> tuple[bytes, int, int]:
    """An allowed file as it is stored: turned upright, a transparent ground
    drawn white, scaled down (never up) to the stored width keeping its own
    shape, and re-encoded as WebP, which drops every bit of metadata
    (location, camera). Never cropped, never stretched."""
    from PIL import Image, ImageOps

    spec = spec or SPEC
    with Image.open(io.BytesIO(data)) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P", "PA"):
            im = im.convert("RGBA")
            ground = Image.new("RGB", im.size, (255, 255, 255))
            ground.paste(im, mask=im.getchannel("A"))
            im = ground
        im = im.convert("RGB")
        w, h = im.size
        if w > spec["min_width"]:
            h = max(1, round(h * spec["min_width"] / w))
            w = spec["min_width"]
            im = im.resize((w, h), Image.LANCZOS)
        out = io.BytesIO()
        im.save(out, "WEBP", quality=80, method=6)
        return out.getvalue(), w, h


# --------------------------------------------------------------------------
# Colour
# --------------------------------------------------------------------------

#: Below this saturation a picture is a neutral (black, grey, white).
NEUTRAL_SATURATION = 15
#: Width of a hue band in the colour sort, in degrees.
HUE_BAND_DEGREES = 30


def dominant(data: bytes) -> dict:
    """The picture's most common colour, as hex and HSL (hue 0-359,
    saturation and lightness 0-100). Empty fields when it cannot be read."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            small = im.convert("RGB")
            small.thumbnail((64, 64))
            q = small.quantize(colors=6, method=Image.Quantize.MEDIANCUT)
            palette = q.getpalette() or []
            counts = sorted(q.getcolors() or [], reverse=True)
            if not counts:
                raise ValueError("no colours")
            index = counts[0][1]
            r, g, b = palette[index * 3:index * 3 + 3]
    except Exception:  # noqa: BLE001
        return {"dominant_hex": "", "hue": None, "saturation": None,
                "lightness": None}
    return colour_fields(r, g, b)


def colour_fields(r: int, g: int, b: int) -> dict:
    h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    return {"dominant_hex": f"#{r:02x}{g:02x}{b:02x}",
            "hue": round(h * 360) % 360, "saturation": round(s * 100, 1),
            "lightness": round(l * 100, 1)}


def colour_key(item: dict) -> tuple:
    """Where a picture sorts by colour: colourful ones in 12 hue bands from
    red, light to dark within a band; then neutrals, light to dark; then
    pictures with no colour. The browser sorts the same way."""
    hue, sat, light = item.get("hue"), item.get("saturation"), item.get("lightness")
    if hue is None or sat is None or light is None:
        return (2, 0, 0)
    if sat < NEUTRAL_SATURATION:
        return (1, 0, -light)
    return (0, int(hue // HUE_BAND_DEGREES), -light)


# --------------------------------------------------------------------------
# Tables
# --------------------------------------------------------------------------

def create_tables(conn) -> None:
    """Called by `ThumbnailStore` when it opens (same database)."""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS thumbnail_library (
               id           TEXT PRIMARY KEY,
               sha256       TEXT NOT NULL UNIQUE,
               image        BLOB NOT NULL,
               mime         TEXT NOT NULL DEFAULT '',
               width        INTEGER NOT NULL DEFAULT 0,
               height       INTEGER NOT NULL DEFAULT 0,
               bytes        INTEGER NOT NULL DEFAULT 0,
               title        TEXT NOT NULL DEFAULT '',
               dominant_hex TEXT NOT NULL DEFAULT '',
               hue          REAL,
               saturation   REAL,
               lightness    REAL,
               origin_node  TEXT NOT NULL DEFAULT '',
               source       TEXT NOT NULL DEFAULT '',
               created_at   REAL,
               created_by   TEXT NOT NULL DEFAULT ''
           )""")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS category_thumbnail_history (
               id                    TEXT PRIMARY KEY,
               node_id               TEXT NOT NULL,
               thumbnail_id          TEXT NOT NULL DEFAULT '',
               previous_thumbnail_id TEXT NOT NULL DEFAULT '',
               changed_by            TEXT NOT NULL DEFAULT '',
               changed_at            REAL NOT NULL,
               method                TEXT NOT NULL DEFAULT '',
               previous_row          TEXT NOT NULL DEFAULT ''
           )""")
    conn.execute("CREATE INDEX IF NOT EXISTS category_thumbnail_history_node"
                 " ON category_thumbnail_history(node_id, changed_at)")


_LIB_COLUMNS = ("id, sha256, mime, width, height, bytes, title, dominant_hex,"
                " hue, saturation, lightness, origin_node, source, created_at,"
                " created_by")


def _lib_row(r) -> dict:
    keys = [k.strip() for k in _LIB_COLUMNS.split(",")]
    return dict(zip(keys, r))


def get_item(store, item_id: str) -> Optional[dict]:
    if not item_id:
        return None
    r = store._conn().execute(
        f"SELECT {_LIB_COLUMNS} FROM thumbnail_library WHERE id = ?",
        (item_id,)).fetchone()
    return _lib_row(r) if r else None


def item_blob(store, item_id: str) -> Optional[tuple[bytes, str]]:
    """The library picture's BLOB (bytes, or a bucket pointer) and type."""
    r = store._conn().execute(
        "SELECT image, mime FROM thumbnail_library WHERE id = ?",
        (item_id,)).fetchone()
    return (bytes(r[0]), r[1] or STORED_MIME) if r and r[0] is not None else None


def image_url(item: dict) -> str:
    """Where the admin pages fetch a library picture. The sha is the
    version: a library picture's bytes never change."""
    return (f"/api/admin/thumbnail-library/{item['id']}/image"
            f"?v={item['sha256'][:12]}")


def _sha_of_blob(blob: bytes) -> Optional[str]:
    """The sha256 of a row's picture without reading the bucket: a pointer
    names it (`images/thumb/<sha256>.<ext>`)."""
    name = image_store.pointer_name(blob)
    if name is None:
        return hashlib.sha256(bytes(blob)).hexdigest()
    found = re.search(r"/([0-9a-f]{64})\.[a-z]+$", name)
    return found.group(1) if found else None


def _insert(store, *, sha: str, image: bytes, mime: str, width: int,
            height: int, size: int, title: str, colour: dict,
            origin: str, source: str, created_at: Optional[float],
            created_by: str) -> tuple[str, bool]:
    """(id, created): a new library row, or the one already holding this
    sha256 - two admins, or a sync and an upload, can race to the same."""
    conn = store._conn()
    found = conn.execute("SELECT id FROM thumbnail_library WHERE sha256 = ?",
                         (sha,)).fetchone()
    if found:
        return found[0], False
    new_id = uuid.uuid4().hex[:16]
    conn.execute(
        "INSERT INTO thumbnail_library (id, sha256, image, mime, width,"
        " height, bytes, title, dominant_hex, hue, saturation, lightness,"
        " origin_node, source, created_at, created_by)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
        " ON CONFLICT(sha256) DO NOTHING",
        (new_id, sha, image, mime, int(width), int(height), int(size),
         title, colour.get("dominant_hex", ""), colour.get("hue"),
         colour.get("saturation"), colour.get("lightness"), origin, source,
         created_at, created_by))
    got = conn.execute("SELECT id FROM thumbnail_library WHERE sha256 = ?",
                       (sha,)).fetchone()
    return got[0], got[0] == new_id


# --------------------------------------------------------------------------
# Names and places in the tree
# --------------------------------------------------------------------------

def _facets() -> dict:
    import topics

    return dict(topics.TAG_LABELS)


def label_of(tree, node_id: str) -> str:
    facets = _facets()
    if node_id in facets:
        return facets[node_id]
    # As the Categories page writes it (lower case, "nba"), so a name in
    # the popup or the rail is the name in the tree.
    node = tree.get(node_id) if tree is not None else None
    return getattr(node, "label", "") or node_id


def exists(tree, node_id: str) -> bool:
    return node_id in _facets() or (tree is not None
                                    and tree.get(node_id) is not None)


def path_of(tree, node_id: str) -> list[str]:
    """Facet first, the node last."""
    if node_id in _facets():
        return [node_id]
    chain = list(reversed(tree.ancestors(node_id))) if tree is not None else []
    return [n for n in chain] + [node_id]


def depth_of(tree, node_id: str) -> int:
    return len(path_of(tree, node_id)) - 1


def facet_of(tree, node_id: str) -> str:
    path = path_of(tree, node_id)
    return path[0] if path and path[0] in _facets() else ""


def _title_for_row(tree, row_id: str) -> str:
    import thumbnails

    node = thumbnails.node_of(row_id)
    n = thumbnails.picture_number(row_id)
    base = label_of(tree, node)
    return base if n <= 1 else f"{base} ({n})"


def title_from_filename(name: str) -> str:
    stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", (name or "").strip())
    stem = re.sub(r"[_\-.]+", " ", stem)
    stem = re.sub(r"\s+", " ", stem).strip()[:120]
    return stem[:1].upper() + stem[1:]


# --------------------------------------------------------------------------
# The backfill: pictures already on rows, filed in the library
# --------------------------------------------------------------------------

def sync(store, tree, nodes: Optional[Iterable[str]] = None) -> dict:
    """File every live picture on a row into the library and point the row
    at it. Safe to run any number of times: a row whose `library_id`
    already names its picture is skipped. `nodes` limits it to those rows.

    Shallowest rows first, so a picture shared by a category and one under
    it takes the shallower one as its origin. Returns counts, which the
    backfill command logs."""
    import thumbnails

    conn = store._conn()
    sql = ("SELECT t.node_id, t.image, t.mime, t.check_json, t.updated_at,"
           " t.library_id, l.image FROM thumbnails t"
           " LEFT JOIN thumbnail_library l ON l.id = t.library_id"
           " WHERE t.status = ? AND t.image IS NOT NULL")
    args: tuple = (thumbnails.STATUS_APPROVED,)
    wanted = None
    if nodes is not None:
        wanted = set(nodes)
    rows = conn.execute(sql, args).fetchall()
    counts = {"rows": 0, "already": 0, "created": 0, "merged": 0,
              "failed": 0, "undated": 0}
    todo = []
    for r in rows:
        if wanted is not None and r[0] not in wanted:
            continue
        counts["rows"] += 1
        if r[5] and r[6] is not None and bytes(r[6]) == bytes(r[1]):
            counts["already"] += 1
            continue
        todo.append(r)
    todo.sort(key=lambda r: (depth_of(tree, thumbnails.node_of(r[0]))
                             if exists(tree, thumbnails.node_of(r[0])) else 99,
                             r[0]))
    for row_id, blob, mime, check_json, updated, _lib, _held in todo:
        blob = bytes(blob)
        sha = _sha_of_blob(blob)
        found = conn.execute("SELECT id FROM thumbnail_library WHERE sha256 = ?",
                             (sha,)).fetchone() if sha else None
        if found:
            item_id = found[0]
            counts["merged"] += 1
        else:
            data = image_store.resolve_bytes(blob)
            if not data:
                counts["failed"] += 1
                log.warning("thumbnail library: could not read %s's picture",
                            row_id)
                continue
            data = bytes(data)
            sha = sha or hashlib.sha256(data).hexdigest()
            try:
                from PIL import Image

                with Image.open(io.BytesIO(data)) as im:
                    width, height = im.size
            except Exception:  # noqa: BLE001
                counts["failed"] += 1
                log.warning("thumbnail library: %s's picture is not readable",
                            row_id)
                continue
            try:
                check = json.loads(check_json or "{}")
            except ValueError:
                check = {}
            created = float(updated) if updated else None
            if created is None:
                counts["undated"] += 1
            item_id, made = _insert(
                store, sha=sha, image=blob, mime=mime or STORED_MIME,
                width=width, height=height, size=len(data),
                title=_title_for_row(tree, row_id), colour=dominant(data),
                origin=thumbnails.node_of(row_id),
                source="upload" if check.get("uploaded") else "generated",
                created_at=created, created_by="")
            counts["created" if made else "merged"] += 1
        conn.execute("UPDATE thumbnails SET library_id = ? WHERE node_id = ?",
                     (item_id, row_id))
    return counts


# --------------------------------------------------------------------------
# The library as the browser page reads it
# --------------------------------------------------------------------------

def used_by(store) -> dict[str, list[str]]:
    """Library id -> the categories wearing it now (extras count for their
    node), live pictures only."""
    import thumbnails

    out: dict[str, list[str]] = {}
    for row_id, lib in store._conn().execute(
            "SELECT node_id, library_id FROM thumbnails WHERE status = ?"
            " AND image IS NOT NULL AND library_id != ''",
            (thumbnails.STATUS_APPROVED,)):
        node = thumbnails.node_of(row_id)
        got = out.setdefault(lib, [])
        if node not in got:
            got.append(node)
    return out


def item_out(item: dict, users: list[str]) -> dict:
    url = image_url(item)
    return {"id": item["id"], "title": item["title"], "url": url,
            "preview_url": url, "width": item["width"],
            "height": item["height"], "mime": item["mime"],
            "bytes": item["bytes"], "dominant_hex": item["dominant_hex"],
            "hue": item["hue"], "saturation": item["saturation"],
            "lightness": item["lightness"], "created_at": item["created_at"],
            "origin_category_id": item["origin_node"] or None,
            "source": item["source"], "used_by": list(users)}


def library(store) -> list[dict]:
    users = used_by(store)
    rows = store._conn().execute(
        f"SELECT {_LIB_COLUMNS} FROM thumbnail_library").fetchall()
    return [item_out(_lib_row(r), users.get(r[0], [])) for r in rows]


def history(store, node_id: str, limit: int = 50) -> list[dict]:
    rows = store._conn().execute(
        "SELECT id, thumbnail_id, previous_thumbnail_id, changed_by,"
        " changed_at, method FROM category_thumbnail_history"
        " WHERE node_id = ? ORDER BY changed_at DESC LIMIT ?",
        (node_id, int(limit))).fetchall()
    return [{"id": r[0], "thumbnail_id": r[1] or None,
             "previous_thumbnail_id": r[2] or None, "changed_by": r[3],
             "changed_at": r[4], "method": r[5]} for r in rows]


# --------------------------------------------------------------------------
# Changing a category's picture
# --------------------------------------------------------------------------

class LibraryError(ValueError):
    """Refused, in a sentence the page shows. `status` is the HTTP code."""

    def __init__(self, text: str, status: int = 422, code: str = "",
                 measured: Optional[dict] = None) -> None:
        super().__init__(text)
        self.status, self.code, self.measured = status, code, measured or {}


_ROW_COLUMNS = ("status", "facet", "image", "mime", "scene", "prompt",
                "check_json", "flagged", "reason", "updated_at",
                "pending_image", "pending_mime", "pending_scene",
                "pending_check", "library_id")
_BLOBS = ("image", "pending_image")


def _snapshot(store, node_id: str) -> Optional[dict]:
    r = store._conn().execute(
        f"SELECT {', '.join(_ROW_COLUMNS)} FROM thumbnails WHERE node_id = ?",
        (node_id,)).fetchone()
    if r is None:
        return None
    out = {}
    for key, value in zip(_ROW_COLUMNS, r):
        if key in _BLOBS and value is not None:
            value = base64.b64encode(bytes(value)).decode("ascii")
        out[key] = value
    return out


def _next_version(previous: Optional[dict]) -> float:
    """A version a whole second past the row's last: the URL carries it in
    whole seconds (`thumbnails.url_for`), so two changes in one second
    would otherwise share a URL and a cached copy."""
    now = time.time()
    last = float((previous or {}).get("updated_at") or 0)
    return max(now, float(int(last) + 1))


def _write_row(store, node_id: str, row: dict, version: float) -> None:
    """Put a row back, or write a new one, without releasing any picture:
    the library and the history hold them."""
    values = dict(row)
    for key in _BLOBS:
        if values.get(key) is not None:
            values[key] = base64.b64decode(values[key])
    conn = store._conn()
    existing = conn.execute("SELECT created_at FROM thumbnails WHERE node_id = ?",
                            (node_id,)).fetchone()
    cols = [c for c in _ROW_COLUMNS if c != "updated_at"]
    if existing is None:
        conn.execute(
            f"INSERT INTO thumbnails (node_id, {', '.join(cols)}, attempts,"
            " cost_usd, created_at, updated_at)"
            f" VALUES (?, {', '.join('?' for _ in cols)}, 0, 0, ?, ?)",
            (node_id, *[values.get(c) for c in cols], version, version))
    else:
        conn.execute(
            f"UPDATE thumbnails SET {', '.join(f'{c} = ?' for c in cols)},"
            " updated_at = ? WHERE node_id = ?",
            (*[values.get(c) for c in cols], version, node_id))


def _record(store, node_id: str, thumbnail_id: str, previous_id: str,
            by: str, method: str, previous_row: Optional[dict]) -> str:
    hid = uuid.uuid4().hex[:16]
    store._conn().execute(
        "INSERT INTO category_thumbnail_history (id, node_id, thumbnail_id,"
        " previous_thumbnail_id, changed_by, changed_at, method, previous_row)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (hid, node_id, thumbnail_id or "", previous_id or "", by or "",
         time.time(), method,
         json.dumps(previous_row) if previous_row is not None else ""))
    return hid


def _current_id(snapshot: Optional[dict]) -> str:
    """The library picture a row is showing now: none unless it is live."""
    import thumbnails

    if not snapshot or snapshot.get("status") != thumbnails.STATUS_APPROVED \
            or snapshot.get("image") is None:
        return ""
    return snapshot.get("library_id") or ""


def assign(store, tree, node_id: str, item_id: str, *, by: str = "",
           method: str = "picked") -> dict:
    """Put a library picture on a category, live at once. Writes history
    with a snapshot of the row it replaced. Returns `{history_id,
    previous_thumbnail_id, thumbnail_id}`."""
    import thumbnails

    if not exists(tree, node_id):
        raise LibraryError("This category no longer exists.", 404)
    item = get_item(store, item_id)
    blob = item_blob(store, item_id) if item else None
    if item is None or blob is None:
        raise LibraryError("That thumbnail is not in the library.", 404)
    # File the picture it wears now first, so it stays choosable.
    sync(store, tree, [node_id])
    before = _snapshot(store, node_id)
    previous_id = _current_id(before)
    row = {"status": thumbnails.STATUS_APPROVED,
           "facet": facet_of(tree, node_id) or (before or {}).get("facet", ""),
           "image": base64.b64encode(blob[0]).decode("ascii"),
           "mime": blob[1], "scene": "", "prompt": "",
           "check_json": json.dumps({"uploaded": True, "library": item_id}),
           "flagged": (before or {}).get("flagged") or 0, "reason": "",
           "pending_image": None, "pending_mime": "", "pending_scene": "",
           "pending_check": "{}", "library_id": item_id}
    _write_row(store, node_id, row, _next_version(before))
    hid = _record(store, node_id, item_id, previous_id, by, method, before)
    store.reload()
    return {"history_id": hid, "previous_thumbnail_id": previous_id or None,
            "thumbnail_id": item_id}


def undo(store, tree, node_id: str, history_id: str, *, by: str = "") -> dict:
    """Put a category's row back as it was before one change, provided that
    change is still what it shows (otherwise someone has changed it since,
    and undoing would throw their change away)."""
    r = store._conn().execute(
        "SELECT node_id, thumbnail_id, previous_thumbnail_id, previous_row"
        " FROM category_thumbnail_history WHERE id = ?",
        (history_id,)).fetchone()
    if r is None or r[0] != node_id:
        raise LibraryError("There is nothing to undo.", 404)
    now = _snapshot(store, node_id)
    if (now or {}).get("library_id", "") != (r[1] or "") or not now:
        raise LibraryError("This thumbnail has changed since, so it can't be "
                           "undone.", 409)
    previous = json.loads(r[3]) if r[3] else None
    if previous is None:
        store._conn().execute("DELETE FROM thumbnails WHERE node_id = ?",
                              (node_id,))
    else:
        _write_row(store, node_id, previous, _next_version(now))
    hid = _record(store, node_id, r[2] or "", r[1] or "", by, "undo", now)
    store.reload()
    return {"history_id": hid, "previous_thumbnail_id": r[1] or None,
            "thumbnail_id": r[2] or None}


def upload(store, tree, node_id: str, data: bytes, *, filename: str = "",
           by: str = "") -> dict:
    """The strict gate, then into the library, then onto the category, in
    one call. A file already in the library is reused, not stored twice."""
    if not exists(tree, node_id):
        raise LibraryError("This category no longer exists.", 404)
    verdict = check(data)
    if not verdict["ok"]:
        raise LibraryError(verdict["message"], 422, verdict["code"],
                           verdict["measured"])
    stored, width, height = process(data)
    sha = hashlib.sha256(stored).hexdigest()
    found = store._conn().execute(
        "SELECT id FROM thumbnail_library WHERE sha256 = ?", (sha,)).fetchone()
    if found:
        item_id, reused = found[0], True
    else:
        blob = image_store.keep_bytes("thumb", stored, STORED_MIME)
        item_id, made = _insert(
            store, sha=sha, image=blob, mime=STORED_MIME, width=width,
            height=height, size=len(stored),
            title=title_from_filename(filename) or label_of(tree, node_id),
            colour=dominant(stored), origin=node_id, source="upload",
            created_at=time.time(), created_by=by)
        reused = not made
    result = assign(store, tree, node_id, item_id, by=by, method="upload")
    result["reused"] = reused
    return result


# --------------------------------------------------------------------------
# What the popup shows for one category
# --------------------------------------------------------------------------

def node_state(store, tree, node_id: str) -> dict:
    """The popup's whole state for one category: where it is, the picture
    it wears (or the one it borrows), who else wears it, and its extras."""
    import thumbnails

    if not exists(tree, node_id):
        raise LibraryError("This category no longer exists.", 404)
    # Every row, not only this one: "also used by" counts the others. Once
    # filed, a row costs one comparison.
    sync(store, tree)
    path = path_of(tree, node_id)
    snap = _snapshot(store, node_id)
    current = _current_id(snap)
    item = get_item(store, current) if current else None
    users = used_by(store)
    own = None
    if item is not None:
        own = item_out(item, users.get(current, []))
        own["live_url"] = thumbnails.url_for(node_id, float(snap["updated_at"]))
    elif snap and snap.get("status") == thumbnails.STATUS_APPROVED \
            and snap.get("image") is not None:
        # Live, but not filed: its picture could not be read just now (a
        # bucket that did not answer). Still its own - never "inherited".
        live = thumbnails.url_for(node_id, float(snap["updated_at"]))
        own = {"id": None, "title": label_of(tree, node_id), "url": live,
               "preview_url": live, "live_url": live,
               "width": thumbnails.STORED_WIDTH, "height": thumbnails.STORED_HEIGHT,
               "mime": snap.get("mime") or STORED_MIME, "bytes": 0,
               "created_at": snap.get("updated_at"), "used_by": [node_id],
               "origin_category_id": node_id, "source": "", "dominant_hex": "",
               "hue": None, "saturation": None, "lightness": None}
    inherited = None
    if own is None:
        approved = store.approved()
        for anc in reversed(path[:-1]):
            if anc in approved:
                inherited = {"id": anc, "label": label_of(tree, anc),
                             "url": thumbnails.url_for(anc, approved[anc][0])}
                break
    extras = [{"row": row, "url": thumbnails.url_for(row, version)}
              for row, version in store.pictures(node_id)
              if row != node_id]
    others = [n for n in (own or {}).get("used_by", []) if n != node_id]
    return {
        "id": node_id, "label": label_of(tree, node_id),
        "path": [{"id": n, "label": label_of(tree, n)} for n in path],
        "is_facet": node_id in _facets(),
        "thumbnail": own, "inherited": inherited,
        "status": (snap or {}).get("status") or None,
        "pending_review": bool(snap and snap.get("pending_image")),
        "also_used_by": [{"id": n, "label": label_of(tree, n)} for n in others],
        "extras": extras, "history": history(store, node_id, 20),
        "spec": SPEC,
    }
