"""iOS build 18 (PROBLEMS.md §782): the owner's recording of a stalled
server - dailyFAM drawn from disk, every picture blank for 50 s, Explore
saying "No games on today's card yet.", Playlists "could not load", yourFAM
blank - and what the app's launch did to turn a slow server into nothing
loading. The Swift is read as text: nothing here compiles it - the iOS
build on CI does."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios" / "FAM" / "FAM"


def _swift(name: str) -> str:
    return (IOS / name).read_text()


def _between(text: str, start: str, end: str) -> str:
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]


def _func(text: str, signature: str) -> str:
    return _between(text, signature, "\n    }\n")


def test_the_build_number():
    project = (ROOT / "ios" / "FAM" / "project.yml").read_text()
    assert int(re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"', project).group(1)) >= 18


# --- 1: every tab asked at once ----------------------------------------------

def test_launch_warms_every_tab_at_once_beside_the_feed():
    """Reverses "one after another, never together" (the owner, 12.5: yes to
    asking all tabs at once)."""
    app = _swift("AppModel.swift")
    warm = _func(app, "private func warmBehindFeed() async {")
    assert "guard listener != nil, stage == .ready else { return }" in warm
    children = re.findall(r"async let (\w+): Void = ", warm)
    assert len(children) == 11 and len(set(children)) == 11
    for call in ("warmConsent()", "warmPrefs()", "warmVoices()", "warmVocabulary()", "warmInvite()",
                 "warmPlaylists()", "warmCategories()", "warmExplore()", "warmLiveRails()", "warmProfile()", "warmStats()"):
        assert "= " + call in warm, call
    # Every child is awaited, and nothing waits or runs in a chain.
    awaited = set(re.findall(r"\w+", " ".join(re.findall(r"_ = await \((.*?)\)", warm))))
    assert awaited == set(children)
    assert "Task.sleep" not in warm and "feedDrawn" not in warm
    assert "12.5: yes to asking" in app and "§782" in app


def test_the_warm_starts_from_the_auth_answer_and_only_once():
    app = _swift("AppModel.swift")
    opened = _func(app, "    func open() async {")
    # §958: the guard's else also clears the first-run gate before returning.
    assert opened.index("guard await ask.value else {") < opened.index("startWarm(reporting: true)")
    assert "guard await ask.value else {\n            firstRunPending = false\n            return\n        }" in opened
    assert "if stage == .ready { startWarm(reporting: true) }" in opened
    start = _func(app, "private func startWarm(reporting: Bool) {")
    assert "guard warmTask == nil else { return }" in start and "Task.sleep" not in start
    # A sign-in has no launch: the first feed's arrival starts it, at once.
    arrived = _func(app, "private func feedArrived() {")
    assert "startWarm(reporting: false)" in arrived and "sleep" not in arrived
    assert "3_000_000_000" not in app
    # Sign-out still cancels it, and lets the next listener's start.
    drop = _func(app, "private func dropFirstFeed() {")
    assert "warmTask?.cancel()" in drop and "warmTask = nil" in drop


def test_the_warms_keep_their_guards():
    app = _swift("AppModel.swift")
    for name in ("warmPrefs", "warmVoices", "warmProfile", "warmStats"):
        body = _func(app, f"private func {name}() async {{")
        assert "listener?.waitlisted != true" in body, name
    for name in ("warmConsent", "warmPrefs", "warmVoices", "warmVocabulary", "warmInvite", "warmPlaylists",
                 "warmCategories",
                 "warmExplore", "warmProfile", "warmStats"):
        assert "if Task.isCancelled { return }" in _func(app, f"private func {name}() async {{"), name
    mixes = _swift("Mixes.swift")
    explore = _func(mixes, "func warmMostPlayed() async -> Bool {")
    assert "let asker = resets" in explore and "asker == resets" in explore
    # The polls still wait on the feed.
    assert "feedDrawn" in _swift("FAMApp.swift")


# --- 2: every launch read is timed -------------------------------------------

def test_every_launch_read_has_the_limit_and_one_re_ask():
    api = _swift("API.swift")
    block = _between(api, "static let timedReads: Set<String> = [", "]")
    timed = set(re.findall(r'"([^"]+)"', block))
    for read in ("myfam", "saved", "voices", "consent", "invite", "waitlist/me", "live/now", "health",
                 "client-status", "circle", "auth/me", "mixes", "categories",
                 "explore/ranked", "profile", "profile/stats", "preferences", "explore/live"):
        assert read in timed, read
    assert len(timed) == 24 and "Twenty-four in all." in api
    # Never audio, a search, or one conversation's long poll.
    for never in ("audio", "next", "messages/thread", "captions/live", "search"):
        assert never not in timed
    # The paths are the ones the calls really use.
    for path in ("api/v1/myfam", "api/v1/saved", "api/v1/voices", "api/v1/consent", "api/v1/invite",
                 "api/v1/waitlist/me", "api/v1/live/now", "api/v1/health", "api/v1/client-status"):
        assert f'"{path}"' in api, path
    # Only a GET is ever timed: nothing that writes is sent twice.
    assert 'guard req.httpMethod == "GET"' in _between(api, "static func timedRead", "\n    }\n")


# --- 3: a failed first load asks again ---------------------------------------

def test_first_load_asks_three_more_times_and_knows_when_not_to():
    api = _swift("API.swift")
    helper = _between(api, "enum FirstLoad {", "\n}\n")
    assert "static let waits: [UInt64] = [2, 5, 10]" in helper
    assert "catch FAMError.signedOut" in helper and "catch FAMError.waitlisted" in helper
    assert "guard retrying, tried < waits.count, !Task.isCancelled else { throw error }" in helper
    # The wait itself ends on cancellation (it throws).
    assert "try await Task.sleep(nanoseconds: waits[tried] * 1_000_000_000)" in helper


def test_the_five_first_loads_use_it_only_with_nothing_drawn():
    mixes = _func(_swift("Mixes.swift"), "    func load() async {")
    assert "let first = state == .loading || fromKept" in mixes
    assert "FirstLoad.read(retrying: first) { try await read() }" in mixes
    you = _func(_swift("YourFAM.swift"), "func loadProfile() async")
    assert "let first = profile == nil && !profileFirstAsk" in you
    assert "FirstLoad.read(retrying: first) { try await api.myProfileKeeping() }" in you
    panel = _func(_swift("Views/CategoryViews.swift"), "private func load() async {")
    assert "FirstLoad.read(retrying: pageNode != wanted) {" in panel
    rails = _between(_swift("Views/LiveCards.swift"), "struct ExploreLiveRails", "\n}\n")
    load = _func(rails, "private func load() async {")
    assert "let first = page == nil && !failed" in load and "FirstLoad.read(retrying: first)" in load
    inbox = _func(_swift("Social.swift"), "func loadInbox() async")
    assert "let first = threads.isEmpty && inboxState != .loaded && !inboxFirstAsk" in inbox
    assert "FirstLoad.read(retrying: first) { try await api.inboxKeeping() }" in inbox


def test_a_load_after_a_failure_goes_back_to_loading():
    load = _func(_swift("Mixes.swift"), "    func load() async {")
    assert "if state == .failed { state = .loading }" in load
    assert load.index("if state == .failed { state = .loading }") < load.index("paintKept()") \
        < load.index("FirstLoad.read")
    # Left before it answered is not a failure.
    assert load.index("if Task.isCancelled { return }") < load.index("state = .failed\n")


# --- 4: Explore's Most Played is kept on the device ----------------------------------

def test_most_played_is_kept_on_the_shelf_and_leaves_with_the_listener():
    shelf = _swift("Offline.swift")
    assert 'static let exploreFile = "last-ranked.json"' in shelf
    # In the shelf's folder, so sign-out's `clear()` empties it with the rest.
    clear = _between(shelf, "func clear()", "\n    }\n")
    assert "removeItem(at: dir)" in clear and "account += 1" in clear
    for helper in ("func rememberedRowDate(_ name: String) -> Date?", "func forgetRow(_ name: String)"):
        assert helper in shelf, helper
    assert "folder.appendingPathComponent(name)" in _func(shelf, "func forgetRow(_ name: String) {")
    api = _swift("API.swift")
    keeping = _func(api, "func exploreListKeeping(_ id: String) async throws -> (ExploreList, Data) {")
    assert 'getKeeping("api/v1/explore/ranked"' in keeping
    mixes = _swift("Mixes.swift")
    keep = _func(mixes, "func keepMostPlayed(_ page: ExploreList, bytes: Data? = nil, asked: Int = 0) {")
    assert "shelf?.rememberRow(bytes, as: OfflineShelf.exploreFile" in keep and "asked: asked" in keep
    restore = _func(mixes, "func restoreMostPlayed() {")
    assert "guard mostPlayed == nil, !exploreRestored" in restore
    # Its age is the file's own date, so the six-hour rule still decides.
    assert "shelf.rememberedRowDate(OfflineShelf.exploreFile)" in restore
    assert "Date().timeIntervalSince(at) < Self.exploreKeptFor" in restore and "mostPlayedAt = at" in restore
    # A block, a report and a sign-out drop the device's copy too.
    forget = _func(mixes, "func forgetMostPlayed() {")
    assert "shelf?.forgetRow(OfflineShelf.exploreFile)" in forget and "exploreRestored = true" in forget
    reset = _func(mixes, "    func reset() {")
    assert "shelf?.forgetRow(OfflineShelf.exploreFile)" in reset and "mostPlayed = nil" in reset
    # Read back where it is drawn and where it is warmed.
    panel = _func(_swift("Views/CategoryViews.swift"), "private func load() async {")
    assert panel.index("mixes.restoreMostPlayed()") < panel.index("mixes.keptMostPlayed")
    assert "mixes.restoreMostPlayed()" in _func(_swift("AppModel.swift"), "private func warmExplore() async {")


def test_the_categories_tree_is_kept_the_same_way():
    shelf = _swift("Offline.swift")
    assert 'static let categoriesFile = "last-categories.json"' in shelf
    load = _func(_swift("Mixes.swift"), "func loadCategories() async -> Bool {")
    assert "shelf?.rememberedRow(OfflineShelf.categoriesFile)" in load
    assert load.index("rememberedRow") < load.index("api.categoriesKeeping()")
    assert "let asked = shelf?.account ?? 0" in load and "asked: asked" in load


# --- 5: loading looks like loading -------------------------------------------

def test_the_live_rails_never_say_no_games_before_an_answer():
    rails = _between(_swift("Views/LiveCards.swift"), "struct ExploreLiveRails", "\n}\n")
    assert "get { mixes.rails.failed }" in rails   # kept across the two pages (§1000)
    quiet = _func(rails, "private func quiet(_ isEmpty: Bool, nothing: String, lost: String) -> String? {")
    assert "if page != nil { return nothing }" in quiet
    assert 'return failed ? lost : "Loading\\u{2026}"' in quiet
    # The two statements about today are only ever passed as `nothing`.
    assert rails.count("No games on today") == 1 and rails.count("No prices right now.") == 1
    assert 'nothing: "No games on today\\u{2019}s card yet."' in rails
    assert 'nothing: "No prices right now."' in rails
    assert 'lost: "Couldn\\u{2019}t load games right now."' in rails
    assert 'lost: "Couldn\\u{2019}t load prices right now."' in rails
    load = _func(rails, "private func load() async {")
    assert "if page == nil { failed = true }" in load and "failed = false" in load


def test_yourfam_and_playlists_say_loading_and_nothing_moves():
    you = _swift("Views/YouView.swift")
    content = _between(you, "@ViewBuilder private var content: some View {", "\n    }\n")
    assert content.index("you.profileState == .failed") < content.index('SocialNote(text: "Loading\\u{2026}")')
    my = _swift("Views/MyFAMView.swift")
    loading = _between(my, "case .loading:", "case .failed:")
    assert 'EmptyNote(text: "Loading your playlists\\u{2026}")' in loading and "EmptyView()" not in loading
    # `rule:motion`: no spinner fills the wait.
    for text in (content, loading):
        assert "ProgressView" not in text and "shimmer" not in text.lower()


# --- 6: pictures are asked again ---------------------------------------------

def test_a_failed_picture_is_asked_again_three_times():
    shared = _swift("Views/Shared.swift")
    picture = _between(shared, "struct Picture: View {", "\n}\n")
    assert "@State private var attempt = 0" in picture
    assert "static let retryWaits: [UInt64] = [2, 5, 10]" in picture
    assert ".id(attempt)" in picture
    assert "} else if phase.error != nil {" in picture
    again = _func(shared, "private func askAgain() async {")
    assert "guard tried < Self.retryWaits.count else { return }" in again
    assert "if Task.isCancelled { return }" in again and "attempt = tried + 1" in again
    # The look is as it was.
    assert "PictureBlurUp(image: image, animate: late)" in picture and "blurUp && Date()" in picture


# --- 7: the app reports its launch -------------------------------------------

def test_the_launch_is_reported_once_with_each_first_read():
    api = _swift("API.swift")
    report = _func(api, "func reportLaunch(totalMs: Double, steps: [[String: Any]]) async {")
    assert '"total_ms": totalMs, "steps": steps' in report
    assert '_ = try? await send("POST", "api/v1/client/launch", body: body, as: Ignored.self)' in report
    app = _swift("AppModel.swift")
    opened = _func(app, "    func open() async {")
    assert "launchStart = Date()" in opened and "launchSteps = []" in opened
    for name in ("auth", "feed", "playlists", "categories", "explore", "profile", "stats"):
        assert f'noteLaunch("{name}", ok:' in app, name
    send = _func(app, "private func sendLaunchReport() async {")
    assert "launchReported = true" in send and "await api.reportLaunch(totalMs: total, steps: steps)" in send
    assert '"name": step.name, "ms": step.ms, "ok": step.ok' in send and '"from_kept": step.fromKept' in send
    # After the warm's children have all finished, and only for a launch.
    start = _func(app, "private func startWarm(reporting: Bool) {")
    assert start.index("warmBehindFeed()") < start.index("if reporting { await self?.sendLaunchReport() }")
    # Stored on the class itself, never in an extension, and not published.
    head = app[:app.index("\nextension AppModel")]
    assert "private var launchSteps: [LaunchStep] = []" in head
    assert "@Published private var launch" not in app


def test_parity_says_what_build_18_did():
    parity = (ROOT / "ios" / "FAM" / "PARITY.md").read_text()
    assert "Done (build 18)" in parity and "kept on the device since build 18" in parity
    assert "three seconds after the feed" not in parity
