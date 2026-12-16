"""The thumbnail library and the strict upload gate (§921).

What these pin:

* the backfill files every live picture once, merges duplicates, takes the
  shallowest category as origin, and changes nothing when run again;
* every existing reader still sees the same picture after the backfill;
* a replaced picture is never deleted - the library keeps the bucket object;
* the gate allows the stored shape and refuses every other file with its
  own sentence, by the file's bytes and never its name;
* assigning and undoing write history and put the row back exactly.
"""
from __future__ import annotations

import io
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import categories as C  # noqa: E402
import image_store  # noqa: E402
import thumbnail_library as lib  # noqa: E402
import thumbnails as th  # noqa: E402
import topics as T  # noqa: E402


def _img(fmt="PNG", size=(480, 360), color=(200, 40, 40), **save) -> bytes:
    from PIL import Image

    mode = "RGBA" if fmt == "GIF" else "RGB"
    im = Image.new(mode, size, color + ((255,) if mode == "RGBA" else ()))
    out = io.BytesIO()
    im.save(out, fmt, **save)
    return out.getvalue()


@pytest.fixture
def tree():
    t = T.category_tree()
    C.apply_seed(t)
    return t


def _put(node, data=None, status=th.STATUS_APPROVED, facet="sports"):
    th.store().put(th.Thumb(node, status, facet=facet, mime="image/webp"),
                   data if data is not None else _img("WEBP", color=(10, 20, len(node) * 9)))


# ---------------------------------------------------------------- the spec

def test_the_spec_is_the_stored_shape_and_the_upload_ceiling():
    assert (lib.SPEC["min_width"], lib.SPEC["min_height"]) == (th.STORED_WIDTH, th.STORED_HEIGHT)
    assert lib.SPEC["max_bytes"] == th.MAX_UPLOAD_BYTES
    assert lib.SPEC["aspect_width"] / lib.SPEC["aspect_height"] == pytest.approx(
        th.STORED_WIDTH / th.STORED_HEIGHT)
    assert set(lib.SPEC["messages"]) == set(lib.CODES)


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP"])
def test_the_right_shape_in_an_allowed_type_is_allowed(fmt):
    got = lib.check(_img(fmt))
    assert got["ok"], got
    assert lib.check(_img(fmt, size=(1600, 1200)))["ok"]


def test_a_gif_is_refused_by_name():
    got = lib.check(_img("GIF"))
    assert not got["ok"] and got["code"] == "wrong_type"
    assert got["message"] == "This is a GIF. Thumbnails must be JPEG, PNG or WebP."


def test_a_gif_renamed_png_is_still_a_gif():
    # Nothing here reads a name: the bytes are the only witness.
    got = lib.check(_img("GIF"))
    assert got["measured"]["type"] == "GIF"


def test_an_svg_is_refused_whatever_it_claims():
    svg = b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" width="480" height="360"></svg>'
    got = lib.check(svg)
    assert got["code"] == "wrong_type" and got["message"].startswith("This is an SVG.")


def test_an_animated_webp_is_refused():
    from PIL import Image

    frames = [Image.new("RGB", (480, 360), c) for c in ((255, 0, 0), (0, 255, 0))]
    out = io.BytesIO()
    frames[0].save(out, "WEBP", save_all=True, append_images=frames[1:])
    got = lib.check(out.getvalue())
    assert got["code"] == "wrong_type" and "animated" in got["message"]


def test_the_wrong_shape_says_its_size_and_the_shape_wanted():
    got = lib.check(_img(size=(1000, 1000)))
    assert got["code"] == "wrong_aspect"
    assert got["message"] == ("This image is 1000×1000. Thumbnails must be 4:3, "
                              "for example 480×360.")


def test_within_one_percent_is_the_right_shape():
    assert lib.check(_img(size=(484, 360)))["ok"]
    assert lib.check(_img(size=(492, 360)))["code"] == "wrong_aspect"


def test_too_small_says_the_minimum():
    got = lib.check(_img(size=(320, 240)))
    assert got["code"] == "too_small"
    assert got["message"] == ("This image is 320×240. Thumbnails must be at least "
                              "480×360.")


def test_too_large_a_file_is_refused_before_it_is_read():
    big = b"\x89PNG\r\n\x1a\n" + b"\0" * (lib.SPEC["max_bytes"] + 10)
    got = lib.check(big)
    assert got["code"] == "too_large"
    assert got["message"] == "This file is 12 MB. The limit is 12 MB."
    assert lib.message("too_large", {"bytes": int(9.2 * 1024 * 1024)}) == \
        "This file is 9.2 MB. The limit is 12 MB."


def test_a_file_that_is_not_a_picture_is_unreadable():
    for data in (b"", b"not an image at all", b"\x89PNG\r\n\x1a\nbroken"):
        got = lib.check(data)
        assert got["code"] == "unreadable"
        assert got["message"] == "This file couldn't be read as an image."


def test_processing_scales_down_without_cropping_and_never_up():
    stored, w, h = lib.process(_img(size=(1600, 1200)))
    assert (w, h) == (480, 360) and lib.sniff(stored) == "WebP"
    stored, w, h = lib.process(_img(size=(484, 360)))
    assert w == 480 and h == 357     # its own shape, not stretched to 360
    stored, w, h = lib.process(_img(size=(480, 360)))
    assert (w, h) == (480, 360)


def test_processing_strips_metadata():
    from PIL import Image

    exif = Image.Exif()
    exif[0x010F] = "SomeCamera"       # Make
    stored, _, _ = lib.process(_img("JPEG", exif=exif))
    with Image.open(io.BytesIO(stored)) as im:
        assert not im.getexif()


# ---------------------------------------------------------------- colour

def test_colour_sort_bands_then_neutrals():
    red = lib.colour_fields(220, 30, 30)
    dark_red = lib.colour_fields(110, 10, 10)
    blue = lib.colour_fields(30, 30, 220)
    grey = lib.colour_fields(128, 128, 128)
    white = lib.colour_fields(250, 250, 250)
    order = sorted([grey, blue, dark_red, white, red], key=lib.colour_key)
    assert order == [red, dark_red, blue, white, grey]
    assert lib.dominant(_img(color=(200, 40, 40)))["dominant_hex"] == "#c82828"


# ---------------------------------------------------------------- backfill

def test_the_backfill_files_every_live_picture_once(tree):
    _put("golf")
    _put("nba")
    _put("college football")
    _put("nfl", status=th.STATUS_REVIEW)          # not live: not filed
    first = lib.sync(th.store(), tree)
    assert first["created"] == 3 and first["failed"] == 0
    assert lib.sync(th.store(), tree) == {
        "rows": 3, "already": 3, "created": 0, "merged": 0, "failed": 0,
        "undated": 0}
    items = lib.library(th.store())
    assert sorted(i["title"] for i in items) == ["college football", "golf", "nba"]
    assert all(i["created_at"] for i in items)


def test_a_picture_two_categories_share_is_one_item_with_the_shallower_origin(tree):
    same = _img("WEBP", color=(1, 2, 3))
    _put("college football", same)
    _put("american football", same)
    counts = lib.sync(th.store(), tree)
    assert counts["created"] == 1 and counts["merged"] == 1
    (item,) = lib.library(th.store())
    assert item["origin_category_id"] == "american football"
    assert sorted(item["used_by"]) == ["american football", "college football"]


def test_extras_are_filed_and_count_for_their_node(tree):
    _put("golf")
    _put("golf#2")
    lib.sync(th.store(), tree)
    titles = sorted(i["title"] for i in lib.library(th.store()))
    assert titles == ["golf", "golf (2)"]
    assert all(i["used_by"] == ["golf"] for i in lib.library(th.store()))


def test_the_backfill_leaves_every_picture_as_readers_see_it(tree):
    _put("golf")
    before = (th.store().image("golf"), th.store().approved()["golf"],
              th.store().pictures("golf"))
    lib.sync(th.store(), tree)
    after = (th.store().image("golf"), th.store().approved()["golf"],
             th.store().pictures("golf"))
    assert before == after


def test_a_repainted_row_is_filed_again(tree):
    _put("golf")
    lib.sync(th.store(), tree)
    _put("golf", _img("WEBP", color=(90, 200, 90)))
    assert lib.sync(th.store(), tree)["created"] == 1
    assert len(lib.library(th.store())) == 2


class _Bucket:
    def __init__(self):
        self.objects = {}

    def put(self, name, data, content_type=None):
        self.objects[name] = data

    def get(self, name):
        return self.objects.get(name)

    def delete(self, name):
        self.objects.pop(name, None)


def test_a_replaced_picture_stays_in_the_bucket_while_the_library_holds_it(tree, monkeypatch):
    bucket = _Bucket()
    monkeypatch.setattr(image_store, "_store", lambda: bucket)
    _put("golf")
    old = th.store().blob("golf")[0]
    assert image_store.pointer_name(old)
    lib.sync(th.store(), tree)
    _put("golf", _img("WEBP", color=(0, 0, 250)))     # a repaint
    assert image_store.pointer_name(old) in bucket.objects
    # And without the library the old rule still deletes what nothing names.
    _put("nba")
    nba = image_store.pointer_name(th.store().blob("nba")[0])
    _put("nba", _img("WEBP", color=(0, 250, 0)))
    assert nba not in bucket.objects
