"""iOS build 14: yourFAM's Listening and Rankings tabs on the iPhone
(PROBLEMS.md §727 and its review fixes, ec9afa0).

The web replaced your own Vibes / Playlists grid with two tabs read from
`GET /api/profile/stats?period=`; the iPhone now does the same
(`Views/ProfileStats.swift`). Pinned here: the route and its three periods,
a period read again after a minute (a failed one after ten seconds), the
stats forgotten at sign-out, the header's vibes and playlists numbers
opening My Vibe and myFAM's playlists, the grid gone, and every field the
Swift decodes being one the server sends.

The Swift is read, not compiled: `ios.yml` compiles it on a Mac."""

from __future__ import annotations

import pathlib
import re
import sys
import time

import pytest
from fastapi.testclient import TestClient

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app as appmod  # noqa: E402
import preferences as PR  # noqa: E402
import profile_stats as P  # noqa: E402
import social as S  # noqa: E402
import topics as T  # noqa: E402

IOS = ROOT / "ios" / "FAM" / "FAM"


def _swift(name: str) -> str:
    return (IOS / name).read_text()


def _body(text: str, start: str, size: int = 1600) -> str:
    return text[text.index(start):][:size]


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)([A-Z])", r"_\1", name).lower()


def _fields(struct: str) -> set[str]:
    body = re.search(r"struct %s:[^{]*\{(.*?)\n\}" % struct, _swift("API.swift"), re.S)
    assert body, f"no struct {struct} in API.swift"
    return {_snake(m) for m in re.findall(r"^    let (\w+):", body.group(1), re.M)}


# --- the request ---------------------------------------------------------


def test_the_app_asks_the_stats_route_with_a_period():
    api = _swift("API.swift")
    call = _body(api, "func profileStats(period: String)", 400)
    assert '"api/v1/profile/stats"' in call
    assert 'URLQueryItem(name: "period", value: period)' in call
    assert "as: ProfileStats.self" in call
    routes = {getattr(r, "path", "") for r in appmod.app.routes}
    assert "/api/profile/stats" in routes


def test_the_three_periods_are_the_servers():
    page = _swift("Views/ProfileStats.swift")
    assert 'private static let periods = ["week", "month", "all"]' in page
    for word in ('"Week"', '"Month"', '"All time"'):
        assert word in page, word
    assert set(P.PERIODS) == {"week", "month", "all"}
    # The month is both sides' default.
    assert P.DEFAULT_PERIOD == "month"
    assert '@Published var statsPeriod = "month"' in _swift("YourFAM.swift")


# --- reading again, and forgetting --------------------------------------


def test_a_period_is_read_again_after_a_minute_and_a_failure_after_ten_seconds():
    you = _swift("YourFAM.swift")
    assert "static let statsStale: TimeInterval = 60" in you
    assert "static let statsRetry: TimeInterval = 10" in you
    load = _body(you, "func refreshStats(force: Bool = false) async", 1400)
    assert "due = age > Self.statsStale" in load
    assert "due = age > Self.statsRetry" in load
    # One read per period at a time, and a failure keeps what was held.
    assert "!statsLoading.contains(period)" in load
    assert "} else if stats[period] == nil {" in load
    # Drawn means read when due (`drawProfileStats`), not once a session.
    page = _swift("Views/ProfileStats.swift")
    assert ".onAppear { Task { await you.refreshStats() } }" in page
    assert ".onChange(of: you.statsPeriod)" in page
    assert "Tap to try again" in page and "await you.retryStats()" in page


def test_signing_out_forgets_the_stats():
    you = _swift("YourFAM.swift")
    reset = _body(you, "    func reset() {", 1200)
    for line in ("stats = [:]", "statsFailed = []", "statsAt = [:]", "statsGeneration += 1",
                 'statsPeriod = "month"', 'statsCategory = ""', "statsTab = 0"):
        assert line in reset, line
    # A read that lands after the sign-out is dropped, not shown to the next account.
    load = _body(you, "func refreshStats(force: Bool = false) async", 1400)
    assert "guard generation == statsGeneration else { return }" in load
    forget = _body(_swift("AppModel.swift"), "func forgetEverything() {", 2400)
    assert "you.reset()" in forget


# --- the header's numbers and the grid -----------------------------------


def test_the_vibes_number_opens_my_vibe_and_playlists_opens_playlists():
    view = _swift("Views/YouView.swift")
    stats = _body(view, "private func stats(_ p: MyProfile) -> some View {", 900)
    assert "model.youPath.append(.myVibe)" in stats
    assert "model.openPlaylists()" in stats
    assert "scrollTo" not in stats
    model = _swift("AppModel.swift")
    opens = _body(model, "func openPlaylists() {", 300)
    assert "tabRequest = .myfam" in opens
    assert "mixes.playfamTab = .mixes" in opens
    # The playlists themselves, never a mix opened on them.
    assert "mixPath = []" in opens and ".mix(" not in opens


def test_the_grid_is_gone_and_the_tabs_take_its_place():
    view = _swift("Views/YouView.swift")
    for gone in ("vibesGrid", "mixesGrid", "shelfTab", "holdSheet", '"Remove vibe from profile"'):
        assert gone not in view, gone
    assert "shelfTab" not in _swift("YourFAM.swift")
    assert "ProfileStatsSection()" in view
    page = _swift("Views/ProfileStats.swift")
    assert 'tabButton("Listening", 0)' in page and 'tabButton("Rankings", 1)' in page
    assert "SlidingRule(count: 2, index: you.statsTab" in page
    # The ring: sixty bars, the web's bar lengths, a tap opening a category.
    assert "static let bars = 60" in page
    assert "34 + ((i * 37) % 13) * 6" in page
    assert "you.pickStatsCategory(id)" in page
    assert '"All categories"' in page
    # Rankings: the match opens that person; following nobody opens Find friends.
    assert "social.openPerson(handle: m.handle" in page
    assert "social.open(.friends)" in page
    assert '"Too few to rank"' in page
    # A friend's page is unchanged: its grid stays (§345).
    assert "vibePosts(VibePostsOpen(handle: handle" in _swift("Views/PersonView.swift")


# --- every decoded field is sent ----------------------------------------


@pytest.fixture
def client(monkeypatch, tmp_path):
    P.reset()
    T.reset_crowd()
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "EVENTS", T.EventStore(str(tmp_path / "e.db")))
    monkeypatch.setattr(appmod, "SOCIAL", S.SocialStore(str(tmp_path / "s.db")))
    monkeypatch.setattr(appmod, "PREFS", PR.PreferenceStore(str(tmp_path / "p.db")))
    monkeypatch.setattr(appmod, "_remembers", lambda request: True)
    monkeypatch.setattr(appmod, "_listener", lambda request: "me")
    ann = [{"user_id": "ann", "name": "Ann Lee", "handle": "ann", "avatar": ""}]
    monkeypatch.setattr(appmod.SOCIAL, "following", lambda user, limit=500: ann)
    # Rankings are among friends only since §747 (an unreturned follow is a
    # request): Ann follows back.
    monkeypatch.setattr(appmod.SOCIAL, "friends", lambda user, limit=500: ann)
    yield TestClient(appmod.app)
    P.reset()


def _heard(store, user, question, tags, at):
    store.record(T.Event(user, "play", text=question, tags=tuple(tags), at=at - 60))
    store.mark_heard(user, question, at)


def test_every_field_the_app_decodes_is_one_the_server_sends(client):
    now = time.time()
    for who, n in (("me", 3), ("ann", 1), ("bo", 2)):
        for i in range(n):
            _heard(appmod.EVENTS, who, f"{who} space story {i}", ("science", "space"), now - 120)
    appmod.EVENTS.note_progress("me", "me space story 0", 15, 3, now=now - 100)
    body = client.get("/api/v1/profile/stats", params={"period": "week"}).json()
    assert _fields("ProfileStats") == set(body), sorted(body)
    listening, rankings = body["listening"], body["rankings"]
    assert _fields("StatsListening") <= set(listening), sorted(_fields("StatsListening") - set(listening))
    assert listening["categories"] and listening["top_subject"]
    category = listening["categories"][0]
    assert _fields("StatsCategory") <= set(category), category
    assert _fields("StatsSubject") <= set(category["subjects"][0])
    assert _fields("StatsSubject") <= set(listening["top_subject"])
    assert _fields("StatsRankings") <= set(rankings), sorted(_fields("StatsRankings") - set(rankings))
    assert _fields("StatsRank") <= set(rankings["fam"])
    assert rankings["follows"] is not None and _fields("StatsRank") <= set(rankings["follows"])
    assert _fields("StatsCategoryRank") <= set(rankings["categories"][0])
    assert rankings["matches"], rankings
    assert _fields("StatsMatch") <= set(rankings["matches"][0])


def test_a_guest_answer_decodes():
    """`{account: false, period}` alone: the Swift reads `account` with a
    default and the two tabs as optional, so a guest's page says sign up."""
    api = _swift("API.swift")
    stats = _body(api, "struct ProfileStats: Decodable {", 1000)
    assert "account = (try? c.decodeIfPresent(Bool.self, forKey: .account)) ?? false" in stats
    assert "let listening: StatsListening?" in stats and "let rankings: StatsRankings?" in stats
    assert "Sign up to keep your listening and see your stats here." in _swift("Views/ProfileStats.swift")


def test_the_parity_table_says_what_the_swift_does():
    parity = (ROOT / "ios" / "FAM" / "PARITY.md").read_text()
    row = [line for line in parity.splitlines() if line.startswith("| Listening \\| Rankings (§727")]
    assert len(row) == 1 and "**Not built**" not in row[0]
    assert not [line for line in parity.splitlines()
                if line.startswith("| Vibes / Mixes tabs (kept across redraws)")]
