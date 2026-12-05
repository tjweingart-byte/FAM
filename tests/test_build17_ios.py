"""iOS build 17 (PROBLEMS.md §780): the audit of Main since build 16
(#394-#418) and what it found missing on the iPhone. The Swift is read as
text: nothing here compiles it - the iOS build on CI does."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios" / "FAM" / "FAM"
WEB = (ROOT / "static" / "index.html").read_text()


def _swift(name: str) -> str:
    return (IOS / name).read_text()


def _between(text: str, start: str, end: str) -> str:
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]


def test_the_build_number_and_the_registry():
    project = (ROOT / "ios" / "FAM" / "project.yml").read_text()
    build = int(re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"', project).group(1))
    assert build >= 17
    ios = [r for r in json.loads((ROOT / "releases" / "registry.json").read_text())["releases"]
           if r["platform"] == "ios"]
    assert ios and int(ios[0]["build"]) >= 17
    assert "Recut for build 17 (§780" in ios[0]["notes"]
    # The notes of every earlier recut were kept (cut_release replaces them).
    assert "Recut for build 15 (§736" in ios[0]["notes"]
    assert "The first App Store submission" in ios[0]["notes"]


# --- §762: a read is never waited on for ever -------------------------------

# The reads the iPhone asks at launch that the web's list leaves out (build
# 18, §782: the owner's recording of a stalled server - each of these waited
# URLSession's 60 s). Plain GETs answered from stores, like the web's.
IOS_LAUNCH_READS = {"myfam", "saved", "voices", "consent", "invite", "waitlist/me", "live/now",
                    "health", "client-status"}


def test_the_timed_reads_are_the_webs():
    """Build 17 pinned the iPhone's list equal to the web's sixteen. Build 18
    (§782) adds the app's own launch reads; every one of the web's is still
    there, and nothing else is."""
    web = re.search(r"var TIMED_READS = /\^\\/api\\/\((.*?)\)\(\\\?\|\$\)/;", WEB).group(1)
    web_reads = {r.replace("\\/", "/") for r in web.split("|")}
    api = _swift("API.swift")
    block = _between(api, "static let timedReads: Set<String> = [", "]")
    assert set(re.findall(r'"([^"]+)"', block)) == web_reads | IOS_LAUNCH_READS
    ms = int(re.search(r"var READ_TIMEOUT_MS = (\d+);", WEB).group(1))
    assert f"static let readTimeout: TimeInterval = {ms // 1000}\n" in api


def test_a_timed_read_is_asked_once_more_and_the_poll_once():
    api = _swift("API.swift")
    patient = _between(api, "private func patiently", "\n    }\n")
    assert "timed.timeoutInterval = Self.readTimeout" in patient
    assert 'error.code == .timedOut && name != "notifications"' in patient
    paced = _between(api, "func readPaced", "\n    }\n")
    assert paced.count("patiently(req)") == 2 and "URLSession.shared" not in paced
    # Only a GET is ever timed: nothing that writes is sent twice.
    assert 'guard req.httpMethod == "GET"' in _between(api, "static func timedRead", "\n    }\n")


# --- §762, §750: screens open on what they last showed ----------------------

def test_the_inbox_opens_on_what_it_last_showed():
    social = _swift("Social.swift")
    load = _between(social, "func loadInbox() async", "\n    }\n")
    assert "shelf?.rememberedRow(OfflineShelf.inboxFile)" in load
    assert load.index("rememberedRow") < load.index("api.inboxKeeping()")
    assert "shelf?.rememberInbox(data, asked: asked)" in load
    # The count is the server's, never the kept copy's.
    assert "kept.unread" not in load
    shelf = _swift("Offline.swift")
    keep = _between(shelf, "func rememberInbox", "\n    }\n")
    assert "atMost: 200_000, asked: asked" in keep and "INBOX_KEEP_MAX = 200000" in WEB
    assert 'avatar.hasPrefix("data:")' in shelf


def test_the_playlists_open_on_what_they_last_showed_and_say_when_stale():
    mixes = _swift("Mixes.swift")
    load = _between(mixes, "    func load() async {", "\n    }\n")
    # Build 18 (§782) moved the kept copy's painting into `paintKept`, which
    # launch's own ask uses too; `load` still paints before it reads.
    paint = _between(mixes, "    func paintKept() {", "\n    }\n")
    assert "shelf?.rememberedRow(OfflineShelf.mixesFile)" in paint
    assert load.index("paintKept()") < load.index("read()")
    assert "if fromKept && !mixes.isEmpty {\n                stale = true" in load
    assert "atMost: 300_000" in mixes and "MIXES_KEEP_MAX = 300000" in WEB
    reset = _between(mixes, "    func reset() {", "\n    }\n")
    assert "fromKept = false" in reset and "stale = false" in reset
    line = "Couldn’t refresh your playlists — showing them as last loaded."
    assert line in _swift("Views/MyFAMView.swift")
    assert line.replace("’", "\\u2019").replace("—", "\\u2014") in WEB


def test_yourfam_and_its_numbers_open_on_what_they_last_showed():
    you = _swift("YourFAM.swift")
    profile = _between(you, "func loadProfile() async", "\n    }\n")
    assert "shelf?.rememberedRow(OfflineShelf.profileFile)" in profile
    stats = _between(you, "func refreshStats(force: Bool = false) async", "\n    }\n")
    seed = stats[:stats.index("let age")]
    # Seeded with no age, so the read still goes out behind it.
    assert "kept.account" in seed and "statsAt" not in seed
    assert "if answer.account {" in stats
    assert "static let keepMax = 200_000" in you and "PROFILE_KEEP_MAX = 200000" in WEB
    app = _swift("AppModel.swift")
    for model in ("mixes", "social", "you"):
        assert f"{model}.shelf = shelf" in app
    # Sign-out empties the whole shelf folder, these files with it - and an
    # answer that lands after it is the last listener's, never kept.
    shelf = _swift("Offline.swift")
    clear = _between(shelf, "func clear()", "\n    }\n")
    assert "removeItem(at: dir)" in clear and "account += 1" in clear
    assert "guard asked == account, data.count <= limit else { return }" in shelf
    for name in ("Social.swift", "Mixes.swift", "YourFAM.swift"):
        text = _swift(name)
        assert "let asked = shelf?.account ?? 0" in text
        # Read before the request goes out, not after it answers.
        for call in re.finditer(r"try\??\s+await api\.\w+Keeping\(", text):
            assert "let asked = shelf?.account ?? 0" in text[max(0, call.start() - 400):call.start()]


# --- §770: the offline card ---------------------------------------------------

def test_try_again_asks_for_six_seconds():
    api = _swift("API.swift")
    reach = _between(api, "func reaches() async -> Bool", "\n    }\n")
    assert "req.timeoutInterval = 6" in reach and ".reloadIgnoringLocalCacheData" in reach
    retry = _between(_swift("AppModel.swift"), "func retryOnline() async", "\n    }\n")
    assert "guard await api.reaches() else" in retry and '"Still no connection"' in retry


def test_on_this_device_is_the_queue_sheets_rows():
    sheet = _between(_swift("Views/DailyView.swift"), "struct OnDeviceSheet", "// MARK: - A rail")
    assert '"\\u{25B6}"' in sheet and 'Text("Close")' in sheet and ".padding(.top, 16)" in sheet


# --- §767, §769: the smaller gaps ----------------------------------------------

def test_the_live_cards_smaller_gaps():
    cards = _swift("Views/LiveCards.swift")
    assert "if !follow.isEmpty && !asking {" in cards
    row = _between(cards, "private func leagueRow", "\n    }\n")
    assert "String(lg.label.prefix(4))" in row and "lg.label.slice(0, 4)" in WEB
    assert "badge(lg.label)" not in row and "monoLabel" not in row
    assert "localizedCaseInsensitiveCompare" in _between(cards, "private var teamSections", "let league")
    assert ".onChange(of: league) { _, _ in list.scrollTo(Self.listTop, anchor: .top) }" in cards
    assert "scrollTop = 0" in _between(WEB, "function pickLiveLeague", "\n  }\n")
