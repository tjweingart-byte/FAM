"""§800: a picture in the bucket is sent by the bucket, not by the app.

`/api/image/...` and `/api/thumb/...` answer a picture kept in R2 with a
redirect to a signed link. The link is signed at the start of a window, so a
picture has one address for days and a client's copy of its bytes holds;
the redirect is cached until the window ends, and the link outlives that.
"""
from __future__ import annotations

import datetime as dt
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as appmod  # noqa: E402
import audio_store  # noqa: E402
import image_store  # noqa: E402
import picture_cache  # noqa: E402
import thumbnails as th  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0" + b"face" * 50


@pytest.fixture
def bucket(monkeypatch):
    store = audio_store.MemoryAudioStore()
    audio_store.set_store(store)
    monkeypatch.delenv("PICTURE_LINKS", raising=False)
    picture_cache.forget()
    yield store
    audio_store.set_store(None)
    picture_cache.forget()


def _client():
    return TestClient(appmod.app, follow_redirects=False)


def test_a_stored_picture_is_a_redirect_to_the_bucket(bucket):
    name = image_store.put("avatar", JPEG, "image/jpeg")
    res = _client().get(image_store.url_for(name))
    assert res.status_code == 302
    assert res.headers["location"].startswith(f"memory://{name}?")
    age = int(res.headers["cache-control"].split("max-age=")[1])
    assert 60 <= age <= image_store.LINK_WINDOW_SECONDS
    # Nothing was read from the bucket to answer it.
    assert ("get", name) not in bucket.calls


def test_links_off_sends_the_bytes_as_before(bucket, monkeypatch):
    monkeypatch.setenv("PICTURE_LINKS", "0")
    name = image_store.put("avatar", JPEG, "image/jpeg")
    res = _client().get(image_store.url_for(name))
    assert res.status_code == 200 and res.content == JPEG
    assert "immutable" in res.headers["cache-control"]


def test_without_a_bucket_nothing_is_linked(monkeypatch):
    monkeypatch.setattr(image_store, "_store", lambda: None)
    assert image_store.link("images/avatar/" + "a" * 64 + ".jpg") is None


def test_one_address_per_window_and_the_link_outlives_its_redirect(bucket):
    name = image_store.put("cover", JPEG, "image/jpeg")
    window = image_store.LINK_WINDOW_SECONDS
    start = 1_800_000_000 - (1_800_000_000 % window)
    first, age_first = image_store.link(name, now=start + 10)
    later, age_later = image_store.link(name, now=start + window - 100)
    assert first == later
    assert age_later < age_first
    nxt, _ = image_store.link(name, now=start + window + 1)
    assert nxt != first
    # A redirect cached for its whole max-age still lands inside the link's life.
    for t in (start, start + window // 2, start + window - 1):
        _, age = image_store.link(name, now=t)
        assert t + age <= start + image_store.LINK_SECONDS - 86400


def test_only_a_bucket_picture_name_is_ever_signed(bucket):
    assert image_store.link("recent/abc.opus") is None
    assert image_store.link("images/avatar/../../recent/x.jpg") is None


def test_the_signed_link_carries_the_bytes_cache_control():
    store = audio_store.R2AudioStore("acct123", "fam-audio", "AK", "SK")
    at = dt.datetime(2026, 12, 7, tzinfo=dt.timezone.utc)
    name = "images/thumb/" + "b" * 64 + ".webp"
    url = store.link(name, image_store.LINK_SECONDS, now=at,
                     extra={"response-cache-control": image_store.LINK_CACHE_CONTROL})
    assert "response-cache-control=public%2C%20max-age%3D31536000%2C%20immutable" in url
    assert "X-Amz-Date=20261207T000000Z" in url and "X-Amz-Expires=604800" in url
    # Same time, same address: a client's cached copy holds.
    assert url == store.link(name, image_store.LINK_SECONDS, now=at,
                             extra={"response-cache-control": image_store.LINK_CACHE_CONTROL})


def test_the_extra_parameter_is_signed_as_botocore_signs_it():
    botocore = pytest.importorskip("botocore.session")
    from botocore.config import Config
    from unittest import mock

    session = botocore.get_session()
    client = session.create_client(
        "s3", region_name="auto", aws_access_key_id="AKIDEXAMPLE",
        aws_secret_access_key="wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY",
        endpoint_url="https://acct123.r2.cloudflarestorage.com",
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}))
    at = dt.datetime(2026, 10, 11, 18, 16, 16)
    with mock.patch("botocore.auth.datetime") as clock:
        clock.datetime.utcnow.return_value = at
        clock.datetime.now.return_value = at
        theirs = client.generate_presigned_url(
            "get_object", ExpiresIn=300,
            Params={"Bucket": "fam-audio", "Key": "images/a.jpg",
                    "ResponseCacheControl": image_store.LINK_CACHE_CONTROL})
    ours = audio_store.presign(
        "GET", "acct123.r2.cloudflarestorage.com", "/fam-audio/images/a.jpg",
        "AKIDEXAMPLE", "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY", at, 300,
        extra={"response-cache-control": image_store.LINK_CACHE_CONTROL})
    sig = lambda u: u.rsplit("X-Amz-Signature=", 1)[1]  # noqa: E731
    assert sig(ours) == sig(theirs)


def test_a_thumbnail_in_the_bucket_is_a_redirect(bucket, tmp_path, monkeypatch):
    store = th.ThumbnailStore(str(tmp_path / "thumbs.db"))
    store.put(th.Thumb(node_id="sports", status=th.STATUS_APPROVED, mime="image/jpeg"), JPEG)
    assert image_store.pointer_name(store.approved_blob("sports")[0])
    monkeypatch.setattr(appmod.thumbnails_mod, "_exists", lambda: True)
    monkeypatch.setattr(appmod.thumbnails_mod, "store", lambda: store)
    res = _client().get("/api/thumb/sports?v=1")
    assert res.status_code == 302 and res.headers["location"].startswith("memory://images/thumb/")
    # Links off: the bytes, read from the bucket.
    monkeypatch.setenv("PICTURE_LINKS", "0")
    res = _client().get("/api/thumb/sports?v=2")
    assert res.status_code == 200 and res.content == JPEG


def test_a_thumbnail_held_inline_is_sent_as_bytes(bucket, tmp_path, monkeypatch):
    store = th.ThumbnailStore(str(tmp_path / "thumbs.db"))
    audio_store.set_store(None)  # written before there was a bucket
    store.put(th.Thumb(node_id="world", status=th.STATUS_APPROVED, mime="image/jpeg"), JPEG)
    audio_store.set_store(bucket)
    monkeypatch.setattr(appmod.thumbnails_mod, "_exists", lambda: True)
    monkeypatch.setattr(appmod.thumbnails_mod, "store", lambda: store)
    res = _client().get("/api/thumb/world?v=1")
    assert res.status_code == 200 and res.content == JPEG


def test_the_review_pages_pictures_come_from_the_bucket_too(bucket, tmp_path, monkeypatch):
    store = th.ThumbnailStore(str(tmp_path / "thumbs.db"))
    store.put(th.Thumb(node_id="golf", status=th.STATUS_REVIEW, mime="image/jpeg"), JPEG)
    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "secret")
    monkeypatch.setattr(appmod.thumbnails_mod, "_exists", lambda: True)
    monkeypatch.setattr(appmod.thumbnails_mod, "store", lambda: store)
    headers = {"X-Admin-Token": "secret"}
    res = _client().get("/api/admin/thumbnails/golf/image", headers=headers)
    # Any status, by a link; never stored, as a repaint changes the address.
    assert res.status_code == 302 and res.headers["location"].startswith("memory://images/thumb/")
    assert res.headers["cache-control"] == "no-store"
    assert _client().get("/api/admin/thumbnails/golf/image").status_code in (401, 403, 404)
    monkeypatch.setenv("PICTURE_LINKS", "0")
    res = _client().get("/api/admin/thumbnails/golf/image", headers=headers)
    assert res.status_code == 200 and res.content == JPEG
