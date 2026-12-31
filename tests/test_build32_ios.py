"""iOS build 32 (PROBLEMS.md §1030): what Main gained since build 31 is in it.
The number and the contract move together, and the first test holds them to
each other. The Swift is read as text: the iOS build on CI compiles it."""
from __future__ import annotations

import json
import plistlib
import re
from pathlib import Path

import mistral_voice
import release_contracts as rc

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios" / "FAM" / "FAM"
INVITATION = ("/api/invite/named", "/api/invite/named/")


def test_build_32_is_numbered_with_its_contract():
    project = (ROOT / "ios" / "FAM" / "project.yml").read_text()
    number = int(re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"', project).group(1))
    contract = json.loads((ROOT / "releases/contracts/ios-1.0.0.json").read_text())
    registry = json.loads((ROOT / "releases/registry.json").read_text())
    cut = [r for r in registry["releases"] if r["platform"] == "ios"][0]
    assert int(cut["build"]) == number
    assert number >= 32
    assert set(INVITATION) <= set(contract["routes"])
    assert "Recut for build 32" in cut["notes"]


def test_a_cut_from_this_swift_promises_the_invitation():
    named = rc.endpoints_in(rc.client_sources("ios", IOS))
    assert set(INVITATION) <= set(named)


def test_the_handwriting_ships_with_its_licence():
    assert "Caveat-SemiBold.ttf" in (ROOT / "ios" / "FAM" / "project.yml").read_text()
    assert (IOS / "Fonts" / "Caveat-SemiBold.ttf").exists()
    assert "SIL OPEN FONT LICENSE" in (IOS / "Fonts" / "OFL-Caveat.txt").read_text().upper()


def test_apple_is_told_about_a_friends_name():
    with open(IOS / "PrivacyInfo.xcprivacy", "rb") as f:
        types = {t["NSPrivacyCollectedDataType"] for t in plistlib.load(f)["NSPrivacyCollectedDataTypes"]}
    assert "NSPrivacyCollectedDataTypeOtherUserContent" in types
    row = [line for line in (ROOT / "APP_STORE.md").read_text().splitlines()
           if line.startswith("| User Content: Other")][0]
    assert "friend's first name" in row


def test_the_review_notes_name_who_reads_episodes_aloud():
    text = (ROOT / "APP_STORE.md").read_text()
    notes = " ".join(text[text.index("### Review notes"):text.index("## Part D")].replace(">", " ").split())
    assert "own voice model" not in notes
    for company in ("Anthropic", "Parallel", "Perplexity", "Mistral"):
        assert company in notes, company


def test_every_voice_the_server_offers_reaches_the_phones_lists():
    """§1013: both sheets draw the server's list, so ten names need no build."""
    assert len(mistral_voice.LISTENERS_HEAR) == 10
    for view, page in (("SettingsView.swift", "you"), ("SearchView.swift", "model")):
        assert f"for v in {page}.voices?.voices ?? []" in (IOS / "Views" / view).read_text()


def test_a_path_is_encoded_once():
    """`request` encodes the whole path. A token encoded before it went out as
    %252D and was nobody's: about half of all invites were never marked."""
    api = (IOS / "API.swift").read_text()
    assert "base.appendingPathComponent(path)" in api
    assert "addingPercentEncoding" not in api
    assert '"api/v1/invite/named/\\(token)/step"' in api


def test_the_film_never_passes_on_a_lucky_token():
    film = (ROOT / "ios" / "FAM" / "Demo" / "film_loop.py").read_text()
    assert 'made[:4] + "-" + made[5:8] + "_" + made[9:]' in film
    assert '"share_opened_at", "seen_at"' in film


def test_what_main_changed_on_the_screens_is_in_the_swift():
    daily = (IOS / "Views" / "DailyView.swift").read_text()
    home = daily[daily.index("struct HomePlaylists"):]
    assert "todayWords" in home                                   # §1026
    assert '"Create playlist"' not in home                        # §1021
    assert "fromMatchup: true" in (IOS / "Views" / "LiveCards.swift").read_text()  # §1026
    tile = (IOS / "API.swift").read_text()
    assert "var hook" not in tile                                 # §1027
