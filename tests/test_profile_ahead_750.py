"""§750: yourFAM's first open, on the app side.

The owner (12.3): "now look at the app side of the slow screens". Measured
in a browser against the real server: everything dailyFAM, Messages and
Explore show is already asked for at boot or behind the feed, but yourFAM
asked for nothing until it was tapped, drew a blank page until the profile
answered, and only then asked for its Listening numbers - two round trips
in a row. Now the page is asked for behind dailyFAM (after Explore's),
drawn on the tap's own frame from the last answer kept for this account,
its numbers asked beside it, and redrawn only if the answer differs. The
iPhone warms the profile and its numbers behind the feed too."""
from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
IOS = ROOT / "ios" / "FAM" / "FAM"


def _fn(name: str) -> str:
    return HTML.split(f"function {name}(", 1)[1].split("\n  }\n", 1)[0]


def test_the_profile_is_asked_for_behind_dailyfam():
    feed = _fn("loadMyFamFeed")
    assert feed.index("exploreAheadSoon();") < feed.index("profileAheadSoon();")
    ahead = _fn("profileAheadSoon")
    assert "profileAheadAsked" in ahead and "AUTH.authenticated" in ahead
    assert "askProfile()" in ahead and "loadProfileStats(profileStatPeriod, false)" in ahead


def test_a_first_open_draws_the_last_answer_and_asks_its_numbers_beside_it():
    load = _fn("loadProfile")
    assert load.index("renderProfile(kept)") < load.index("askProfile()")
    assert load.index("loadProfileStats(profileStatPeriod, false)") < load.index("askProfile()")
    # An answer that says the same thing redraws nothing; a failure keeps
    # what is drawn.
    assert "if(JSON.stringify(p) === drawn) return;" in load
    assert "if(shown) return;" in load


def test_the_kept_profile_is_this_accounts_and_leaves_with_it():
    ask = _fn("askProfile")
    assert "if(profileAsking && profileAskingWho === who) return profileAsking;" in ask
    assert ask.index('if(who !== (AUTH.user_id || "")) throw') < ask.index('rememberLateRow("famLastProfile"')
    assert "PROFILE_KEEP_MAX" in ask
    assert 'rememberedLateRow("famLastProfile")' in _fn("keptProfile")
    forget = _fn("forgetOfflineCopies")
    assert 'localStorage.removeItem("famLastProfile")' in forget
    assert "profileAsking = null;" in forget and "profileAheadAsked = false;" in forget


def test_the_iphone_warms_the_profile_behind_the_feed():
    model = (IOS / "AppModel.swift").read_text(encoding="utf-8")
    # Build 18 (§781; the owner, 12.5: yes to asking all tabs at once): the
    # profile was last in a queue, after myFAM's. It is now one of the reads
    # asked together beside the feed - still only when no page is in hand.
    warm = model.split("private func warmBehindFeed() async {", 1)[1].split("\n    }\n", 1)[0]
    assert "async let page: Void = warmProfile()" in warm
    assert "async let numbers: Void = warmStats()" in warm
    profile = model.split("private func warmProfile() async {", 1)[1].split("\n    }\n", 1)[0]
    assert "you.profile == nil" in profile and "await you.loadProfile()" in profile
    stats = model.split("private func warmStats() async {", 1)[1].split("\n    }\n", 1)[0]
    assert "await you.refreshStats()" in stats
