"""§762: a screen's read is never waited on for ever, and three more
screens open on what they last showed.

The web client had no limit on a request: one the server never answered left
"Loading…" up for as long as the app was open. A screen's read is now given
up after `READ_TIMEOUT_MS` and asked once more; and Messages, Playlists and
the Listening tab draw their last answer on the first frame, as the rails,
Explore and the profile already did. Production deploys by hand.
"""
from __future__ import annotations

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _page() -> str:
    with open(os.path.join(ROOT, "static", "index.html")) as f:
        return f.read()


def test_a_screens_read_is_given_up_and_asked_once_more():
    page = _page()
    assert "var READ_TIMEOUT_MS = 8000;" in page
    wrapper = page[page.index("function patiently("):page.index("window.fetch = function(input, init){")]
    assert "new AbortController()" in wrapper and "stop.abort()" in wrapper
    assert "if(late && n < tries) return attempt(n + 1);" in wrapper
    # Only a timeout is tried again - never a refusal or a dropped connection
    # - except the one refusal that asks to be: a busy server's "slow down"
    # (§800, 429 with `X-FAM-Refused-By: pace`), after its Retry-After.
    assert wrapper.count("attempt(n + 1)") == 2
    pace = wrapper[wrapper.index("res.status === 429"):]
    assert pace.index('=== "pace"') < pace.index("attempt(n + 1)")
    # The poll comes round again by itself: one try.
    assert '/^\\/api\\/notifications/.test(input) ? 1 : 2' in wrapper
    assert "return patiently(this, input, init).then(" in page


def test_only_plain_reads_of_screens_are_timed():
    page = _page()
    found = re.search(r"var TIMED_READS = /(.+)/;", page)
    assert found
    timed = re.compile(found.group(1).replace("\\/", "/"))
    for url in ("/api/messages", "/api/mixes?joint=1", "/api/topics?ranked=1",
                "/api/profile?notes=1", "/api/profile/stats?period=month",
                "/api/categories/episodes?id=all&sort=trending", "/api/explore/live",
                "/api/notifications?since=4", "/api/auth/me"):
        assert timed.search(url), url
    # Never audio, a search, the feed's own writer, or one conversation's
    # long poll; and nothing that is not a GET.
    for url in ("/api/audio?q=x", "/api/messages/thread?with=a", "/api/next?q=x",
                "/api/myfam?minutes=1.5", "/api/captions/live", "/api/health",
                "/api/mixesx", "/api/profilex"):
        assert not timed.search(url), url
    wrapper = page[page.index("function patiently("):page.index("window.fetch = function(input, init){")]
    assert 'String(init.method).toUpperCase() !== "GET"' in wrapper and "init.signal" in wrapper


def test_three_more_screens_open_on_what_they_last_showed():
    page = _page()
    for name in ('"famLastInbox"', '"famLastMixes"', '"famLastStats." +'):
        assert page.count("rememberLateRow(" + name) >= 1, name
        assert page.count("rememberedLateRow(" + name) >= 1, name
    # Kept for the account, so emptied when it leaves.
    forget = page[page.index("function forgetOfflineCopies(){"):]
    forget = forget[:forget.index("\n  }\n")]
    for name in ('"famLastInbox"', '"famLastMixes"', '"famLastStats." + p'):
        assert "localStorage.removeItem(" + name in forget, name
    # A picture carried inline is not copied, and a copy too big is no copy.
    assert "INBOX_KEEP_MAX" in page and "MIXES_KEEP_MAX" in page
    assert 'if(/^data:/.test(out.avatar || "")) out.avatar = "";' in page


def test_kept_playlists_that_could_not_be_refreshed_say_so():
    page = _page()
    load = page[page.index("function loadMixes(){"):page.index("function renderMixesLocked(){")]
    assert "data-mix-stale" in load and "showing them as last loaded" in load
    # With nothing kept, the failure still looks like one.
    assert "Your playlists could not load." in load
    assert load.index("if(fromKept && mixes.length){") < load.index("Your playlists could not load.")


def test_production_deploys_by_hand_and_staging_by_itself():
    with open(os.path.join(ROOT, "render.yaml")) as f:
        text = f.read()
    staging = text[text.index("name: fam-staging"):text.index("    name: fam\n")]
    production = text[text.index("    name: fam\n"):]
    assert "autoDeploy: true" in staging and "autoDeploy: false" not in staging
    assert "autoDeploy: false" in production and "autoDeploy: true" not in production
    with open(os.path.join(ROOT, "STAGING.md")) as f:
        assert "Production is deployed by hand" in f.read()
