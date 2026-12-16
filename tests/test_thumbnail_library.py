"""The thumbnail library and the strict upload gate (§923).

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


# ---------------------------------------------------------------- endpoints

@pytest.fixture
def client(monkeypatch):
    import app as appmod
    from fastapi.testclient import TestClient

    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "secret")
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    return TestClient(appmod.app)


ADMIN = {"X-Admin-Token": "secret"}


def _data_url(data, mime="image/png"):
    import base64

    return f"data:{mime};base64," + base64.b64encode(data).decode()


def _upload(client, node, data=None, mime="image/png", filename="stadium_night.png",
            headers=ADMIN):
    return client.post("/api/admin/categories/thumbnail/upload",
                       json={"node": node, "filename": filename,
                             "image": _data_url(data or _img(), mime)},
                       headers=headers)


def test_every_endpoint_refuses_a_non_admin(tree, client):
    _put("golf")
    assert client.get("/api/admin/categories/thumbnail?node=golf").status_code == 404
    assert _upload(client, "golf", headers={}).status_code == 404
    assert client.put("/api/admin/categories/thumbnail",
                      json={"node": "golf", "thumbnailId": "x"}).status_code == 404
    assert client.get("/api/admin/thumbnail-library").status_code == 404
    assert client.get("/api/admin/thumbnail-library/abc/image").status_code == 404
    assert th.store().blob("golf") is not None


def test_the_popup_state_of_a_category_with_a_picture(tree, client):
    _put("college football")
    _put("nfl", th.store().blob("college football")[0])      # shares it
    r = client.get("/api/admin/categories/thumbnail?node=college football", headers=ADMIN)
    assert r.status_code == 200, r.text
    body = r.json()
    assert [p["label"] for p in body["path"]] == ["Sport", "american football", "college football"]
    assert body["thumbnail"]["width"] == 480 and body["inherited"] is None
    assert [o["id"] for o in body["also_used_by"]] == ["nfl"]
    assert body["spec"]["min_width"] == 480
    got = client.get(body["thumbnail"]["url"], headers=ADMIN)
    assert got.status_code == 200, (body["thumbnail"]["url"], got.text)


def test_a_category_without_its_own_picture_says_whose_it_borrows(tree, client):
    _put("american football")
    body = client.get("/api/admin/categories/thumbnail?node=nfl", headers=ADMIN).json()
    assert body["thumbnail"] is None
    assert body["inherited"]["id"] == "american football"
    gone = client.get("/api/admin/categories/thumbnail?node=no such thing", headers=ADMIN)
    assert gone.status_code == 404 and "no longer exists" in gone.json()["error"]


def test_a_facet_has_a_popup_of_its_own(tree, client):
    _put("sports")
    body = client.get("/api/admin/categories/thumbnail?node=sports", headers=ADMIN).json()
    assert body["is_facet"] and body["label"] == "Sport" and body["thumbnail"]


def test_a_valid_upload_replaces_the_picture_at_once(tree, client):
    _put("golf")
    old_url = th.url_for("golf", th.store().approved()["golf"][0])
    r = _upload(client, "golf", _img(size=(960, 720), color=(10, 200, 10)))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["reused"] is False and body["previous_thumbnail_id"]
    cat = body["category"]
    assert cat["thumbnail"]["id"] == body["thumbnail_id"]
    assert cat["thumbnail"]["title"] == "Stadium night"
    assert cat["thumbnail"]["live_url"] != old_url
    served = client.get(cat["thumbnail"]["live_url"])
    assert served.status_code == 200 and lib.sniff(served.content) == "WebP"
    # The replaced picture is still in the library, unused, and choosable.
    old = [i for i in lib.library(th.store()) if i["id"] == body["previous_thumbnail_id"]]
    assert old and old[0]["used_by"] == []


@pytest.mark.parametrize("data,mime,code", [
    (_img("GIF"), "image/png", "wrong_type"),          # a GIF called a PNG
    (_img(size=(1000, 1000)), "image/png", "wrong_aspect"),
    (_img(size=(320, 240)), "image/png", "too_small"),
    (b"not a picture", "image/png", "unreadable"),
])
def test_each_bad_file_is_refused_with_its_reason_and_changes_nothing(tree, client, data, mime, code):
    _put("golf")
    before = (th.store().blob("golf"), th.store().approved()["golf"])
    r = _upload(client, "golf", data, mime)
    assert r.status_code == 422
    assert r.json()["code"] == code and r.json()["error"] == lib.check(data)["message"]
    assert (th.store().blob("golf"), th.store().approved()["golf"]) == before
    assert lib.history(th.store(), "golf") == []


def test_too_large_a_file_is_refused_by_the_server(tree, client):
    _put("golf")
    big = b"\x89PNG\r\n\x1a\n" + os.urandom(lib.SPEC["max_bytes"] + 100)
    r = _upload(client, "golf", big)
    assert r.status_code == 422 and r.json()["code"] == "too_large"


def test_a_file_already_in_the_library_is_reused(tree, client):
    _put("golf")
    _put("nba")
    first = _upload(client, "golf", _img(color=(5, 6, 7))).json()
    again = _upload(client, "nba", _img(color=(5, 6, 7))).json()
    assert again["reused"] is True and again["thumbnail_id"] == first["thumbnail_id"]
    item = [i for i in lib.library(th.store()) if i["id"] == first["thumbnail_id"]][0]
    assert sorted(item["used_by"]) == ["golf", "nba"]


def test_undo_puts_the_picture_back(tree, client):
    _put("golf")
    before = th.store().image("golf")
    up = _upload(client, "golf").json()
    r = client.put("/api/admin/categories/thumbnail",
                   json={"node": "golf", "undo": up["history_id"]}, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert th.store().image("golf") == before
    assert r.json()["category"]["thumbnail"]["id"] == up["previous_thumbnail_id"]
    methods = [h["method"] for h in lib.history(th.store(), "golf")]
    assert methods == ["undo", "upload"]


def test_undo_back_to_no_picture(tree, client):
    up = _upload(client, "golf").json()
    assert up["previous_thumbnail_id"] is None
    r = client.put("/api/admin/categories/thumbnail",
                   json={"node": "golf", "undo": up["history_id"]}, headers=ADMIN)
    assert r.status_code == 200
    assert th.store().get("golf") is None and "golf" not in th.store().approved()
    assert r.json()["category"]["thumbnail"] is None


def test_undo_refuses_once_someone_changed_it_since(tree, client):
    first = _upload(client, "golf", _img(color=(1, 1, 1))).json()
    _upload(client, "golf", _img(color=(2, 2, 2)))
    r = client.put("/api/admin/categories/thumbnail",
                   json={"node": "golf", "undo": first["history_id"]}, headers=ADMIN)
    assert r.status_code == 409


def test_choosing_from_the_library_assigns_without_touching_the_others(tree, client):
    _put("golf")
    _put("nba")
    lib.sync(th.store(), tree)
    golf_id = th.store()._conn().execute(
        "SELECT library_id FROM thumbnails WHERE node_id='golf'").fetchone()[0]
    nba_before = th.store().image("nba")
    r = client.put("/api/admin/categories/thumbnail",
                   json={"node": "tennis", "thumbnailId": golf_id}, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert th.store().image("tennis") == th.store().image("golf")
    assert th.store().image("nba") == nba_before
    assert [h["method"] for h in lib.history(th.store(), "tennis")] == ["picked"]
    # Uploading for golf afterwards leaves tennis on the old picture.
    _upload(client, "golf")
    assert th.store().image("tennis") != th.store().image("golf")
    missing = client.put("/api/admin/categories/thumbnail",
                         json={"node": "golf", "thumbnailId": "ffff"}, headers=ADMIN)
    assert missing.status_code == 404


def test_the_library_lists_everything_with_history_for_a_category(tree, client):
    _put("golf")
    _upload(client, "golf")
    body = client.get("/api/admin/thumbnail-library?for=golf", headers=ADMIN).json()
    assert len(body["items"]) == 2 and body["spec"] == lib.SPEC
    assert [h["method"] for h in body["history"]] == ["upload"]
    item = body["items"][0]
    for key in ("id", "title", "preview_url", "url", "width", "height", "mime",
                "hue", "saturation", "lightness", "created_at",
                "origin_category_id", "used_by"):
        assert key in item


def test_the_thumbnails_page_still_uploads_its_own_way(tree, client):
    _put("golf")
    r = client.post("/api/admin/thumbnails/upload",
                    json={"node": "golf", "mode": "add",
                          "image": _data_url(_img(size=(800, 800)))}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["node"] == "golf#2"


def test_a_live_picture_that_could_not_be_filed_is_still_its_own(tree, client, monkeypatch):
    _put("american football")
    _put("nfl")
    # The bucket does not answer: nothing can be read to file it.
    monkeypatch.setattr(image_store, "resolve_bytes", lambda blob: None)
    body = client.get("/api/admin/categories/thumbnail?node=nfl", headers=ADMIN).json()
    assert body["thumbnail"] and body["thumbnail"]["id"] is None
    assert body["inherited"] is None
    assert client.get(body["thumbnail"]["url"]).status_code == 200
