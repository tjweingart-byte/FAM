"""HeyCatch analytics on the website (PROBLEMS.md §733).

The SDK is on the website only (`static/waitlist.html`, served at `/`),
tagged `site: 'landing'`, pinned to a stable version; the waitlist join is
reported; one-character paths are HeyCatch's short links and redirect to
the website with the channel in the query.
"""

from __future__ import annotations

import pathlib
import re

import pytest
from fastapi.testclient import TestClient

import app as appmod

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGE = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")


def test_the_website_loads_a_pinned_stable_sdk_tagged_landing():
    m = re.search(r"https://esm\.sh/@heycatch/sdk@([^'\"]+)'", PAGE)
    assert m, "the SDK import is missing"
    assert re.fullmatch(r"\d+\.\d+\.\d+", m.group(1)), "pin a stable x.y.z, never a prerelease"
    assert "site: 'landing'" in PAGE
    assert "projectKey: 'hck_pk_" in PAGE
    assert "apiHost" not in PAGE


def test_the_join_is_reported():
    assert 'trackEvent("waitlist_joined")' in PAGE


def test_the_app_shell_carries_no_sdk():
    assert "heycatch" not in (ROOT / "static" / "index.html").read_text(encoding="utf-8").lower()


@pytest.mark.parametrize("char", ["a", "x", "z", "0", "9"])
def test_a_short_link_redirects_to_the_website_with_its_channel(char):
    r = TestClient(appmod.app).get("/" + char, follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == f"/?utm_source=heycatch&utm_campaign={char}"


@pytest.mark.parametrize("path", ["/A", "/ab", "/s/abc", "/-"])
def test_other_paths_are_not_short_links(path):
    r = TestClient(appmod.app).get(path, follow_redirects=False)
    assert not (r.status_code == 302
                and "utm_source=heycatch" in r.headers.get("location", ""))


def test_the_website_keeps_the_attribution_query():
    r = TestClient(appmod.app).get("/?utm_source=heycatch&utm_campaign=x",
                                   follow_redirects=False)
    assert r.status_code == 200
