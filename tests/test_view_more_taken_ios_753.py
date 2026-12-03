"""The iPhone's View more sends the pictures its head already shows (§753).

Made for you's View more opens on the rail's own four tiles, which the app
holds, then the server's page. §742 gave the server a `taken` list so its
page wears none of the head's pictures; the web sends it, and now the
iPhone does too. Read from the Swift, as the build tests are: the Mac CI
build is the first compile.
"""
from __future__ import annotations

import pathlib
import re
from urllib.parse import quote

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP = ROOT / "ios" / "FAM" / "FAM"


def _api() -> str:
    return (APP / "API.swift").read_text()


def test_section_takes_and_sends_taken_pictures():
    api = _api()
    assert re.search(r"func section\(_ key: String, seen: \[String\], pageSize: Int,\s*"
                     r"taken: \[String\] = \[\]\)", api)
    assert 'URLQueryItem(name: "taken", value: taken.joined(separator: ","))' in api
    # Only when there are some: every other rail's request is unchanged.
    assert "if !taken.isEmpty {" in api


def test_view_more_passes_the_heads_pictures():
    daily = (APP / "Views" / "DailyView.swift").read_text()
    assert "taken: FAMAPI.heldPictures(head))" in daily


def test_held_pictures_reads_the_row_the_server_serves():
    # The Swift reads what follows "/api/thumb/" up to "?", percent-decoded:
    # the inverse of `thumbnails.url_for`.
    api = _api()
    assert 'tile.thumb.range(of: "/api/thumb/")' in api
    assert 'split(separator: "?", maxSplits: 1' in api
    assert "removingPercentEncoding" in api
    import thumbnails

    for row in ("nba#2", "los angeles lakers", "sports"):
        url = thumbnails.url_for(row, 12.0)
        assert url.startswith("/api/thumb/" + quote(row, safe=""))
        assert thumbnails.row_of_url(url) == row


def test_the_server_reads_taken_as_rows():
    import app

    assert app._taken_pictures("nba#2,los angeles lakers") == (
        "nba#2", "los angeles lakers")
