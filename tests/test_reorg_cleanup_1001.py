"""The screen reorganization, phase 4 (PROBLEMS.md §1001): what phases 1 and 3
unlinked is deleted from both apps, and what installed apps still call stays."""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
#: What runs and what is read, without the comments that tell the history.
LIVE = "\n".join(line for line in re.sub(r"/\*.*?\*/|<!--.*?-->", "", HTML, flags=re.S).splitlines()
                 if not line.lstrip().startswith("//"))
SWIFT = "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "ios" / "FAM" / "FAM").rglob("*.swift")))


def test_the_removed_screens_and_rows_are_gone_from_the_web_app():
    for name in ("screen-explorenew", "openExploreNew", "loadExploreNew", "playExploreNew",
                 "/api/explorenew", "/api/godeeper", "/api/categories/episodes", "/api/explore\"",
                 "chipLayout", "catRowMeta", "CAT_FACET_ICONS", "SECTION_OPENS", "motion-star",
                 "--dur-star", "Find new friends", "What you missed last week",
                 "Most played episodes today", "Pick up where you left off"):
        assert name not in LIVE, name


def test_the_removed_rows_are_gone_from_the_iphone_app():
    for name in ("explorenew", "/api/godeeper", "/api/categories/episodes", "CategoryChild",
                 "hasCircle", "CategoryHome", "What you missed last week",
                 "Most played episodes today", "Find new friends"):
        assert name not in SWIFT, name


def test_installed_apps_are_still_answered():
    """`rule:old-clients`: the screens went, the routes did not."""
    served = "\n".join(p.read_text(encoding="utf-8") for p in ROOT.glob("*.py"))
    for route in ("/api/explorenew", "/api/explore", "/api/godeeper", "/api/categories",
                  "/api/categories/episodes", "/api/myfam/section"):
        assert re.search(r'@app\.(get|post)\("' + re.escape(route) + '"', served), route


def test_a_link_to_the_playlists_still_lands_there():
    """The one deep link that names a screen the reorganization changed."""
    assert re.search(r'mixes=1|get\("mixes"\)', HTML)


def test_a_score_or_price_card_grows_with_the_text():
    """`rule:large-text`: these cards lead myFAM now, and at the largest text
    a line's fixed height printed the clock over the odds."""
    cards = HTML.split("  .sc-row{ display:flex;", 1)[1].split("  .qt-top{", 1)[0]
    assert not re.search(r"line-height:[\d.]+px", cards)
    price = HTML.split("  .qt-price{", 1)[1].split("}", 1)[0]
    assert "flex-wrap:wrap" in price
    top = HTML.split("  .xp-top{", 1)[1].split("}", 1)[0]
    kick = HTML.split("  .xp-kick{", 1)[1].split("}", 1)[0]
    assert "flex-wrap:wrap" in top and "min-width:min-content" in kick
    assert "overflow-wrap:anywhere" not in kick
    card = SWIFT.split("struct ExploreCard: View {", 1)[1].split("\n}\n", 1)[0]
    assert "typeSize.isAccessibilitySize" in card


def _read(name: str) -> str:
    return (ROOT / "ios" / "FAM" / "FAM" / name).read_text(encoding="utf-8")


def _body(src: str, opener: str) -> str:
    return src.split(opener, 1)[1].split("\n    }\n", 1)[0]


def test_iphone_a_late_list_never_replaces_the_one_on_show():
    """"Try again" runs on a task a new pick does not cancel: its answer drew
    under the next list's name and left the page dead to the touch."""
    load = _body(_read("Views/CategoryViews.swift"), "private func load() async {")
    answer, failure = load.split("} catch {", 1)
    assert answer.index("guard loading == wanted else { return }") < answer.index("page = answer")
    assert failure.index("loading != wanted { return }") < failure.index("failed = true")


def test_iphone_back_from_a_dailyfam_tile_is_dailyfam():
    app = _read("AppModel.swift")
    # New playlist from dailyFAM too: the web's X and Back are dailyFAM (§1004).
    for from_daily in ("func openHomeMix(_ id: String) {", "func newPlaylist() {"):
        assert "mixFromDaily = true" in _body(app, from_daily), from_daily
    for other in ("func openMix(_ id: String) {", "func openPlaylists() {",
                  "func openPublicMix(_ id: String, fromLink: Bool = false) {", "func forgetEverything() {"):
        assert "mixFromDaily = false" in _body(app, other), other
    back = _read("Views/MyFAMView.swift").split(".onChange(of: path) { _, now in", 1)[1][:600]
    assert "model.tabRequest = .daily" in back
    # Seeing the list from See all is looking at it: the dot goes.
    assert "mixes.arrived()" in _body(app, "func openPlaylists() {")


def test_iphone_the_scores_are_kept_across_the_two_pages():
    rails = _read("Views/LiveCards.swift").split("struct ExploreLiveRails", 1)[1].split("\n}\n", 1)[0]
    for held in ("page", "failed", "filterLabel", "filterKeys", "narrowed"):
        assert f"get {{ mixes.rails.{held} }}" in rails, held
    assert "asker != mixes.resets" in rails
    assert "rails = LiveRailsHold()" in _body(_read("Mixes.swift"), "func reset() {")
    warm = _body(_read("AppModel.swift"), "private func warmLiveRails() async {")
    assert "asker == mixes.resets" in warm and "waitlisted != true" in warm


def test_iphone_a_place_is_not_reported_before_the_jump_to_it():
    """The server drops a place under twenty seconds, so reporting 0:03 while
    waiting to reach 4:10 erased 4:10."""
    assert "seekingPlay != player.playToken" in _body(_read("NowPlaying.swift"), "private func sendResume() {")
    wait = _body(_read("AppModel.swift"), "private func seekWhenArrived() {")
    assert "nowPlaying.seekingPlay = token" in wait and "nowPlaying.seekingPlay = nil" in wait


def test_a_place_is_shown_only_for_the_episode_itself(monkeypatch):
    """A row whose episode was never stored said "2:00 LEFT", with an id that
    answered 409, or one that named somebody else's later answer."""
    import asyncio

    import app as appmod

    kept = {"here@5": "here", "later": "later"}

    class Cache:
        def resolve_episode(self, episode):
            return kept.get(episode, "")

        def keep_until(self, key, until):
            return True

    class Saved:
        def history(self, user, surface=""):
            return [{"query": q, "minutes": 2, "context": "", "episode": e, "seconds": 75.0, "duration": 200.0,
                     "at": 1.0}
                    for q, e in (("here", "here@5"), ("gone", "gone@6"), ("later", "later@7"))]

        def left_unlisted(self, user):
            return []

    monkeypatch.setattr(appmod, "SCRIPT_CACHE", Cache())
    monkeypatch.setattr(appmod, "SAVED", Saved())
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_require_account", lambda request: "u")
    monkeypatch.setattr(appmod, "_validated_plan", lambda query, minutes, context="": query)
    monkeypatch.setattr(appmod, "_episode_key", lambda plan: plan)
    monkeypatch.setattr(appmod, "parse_episode_id", lambda e: (e.partition("@")[0], 0))
    rows = {r["query"]: r for r in asyncio.run(appmod.history_read(None, surface=""))["items"]}
    assert (rows["here"]["episode"], rows["here"]["seconds"]) == ("here@5", 75.0)
    assert (rows["gone"]["episode"], rows["gone"]["seconds"], rows["gone"]["duration"]) == ("", 0.0, 0.0)
    assert (rows["later"]["episode"], rows["later"]["seconds"]) == ("later", 0.0)


def _js(name: str) -> str:
    return HTML.split(f"  function {name}(", 1)[1].split("\n  }\n", 1)[0]


def test_the_last_episodes_bar_never_drops_the_jump():
    for name in ("playHistory", "resumeMix", "playVibePostLine"):
        body = _js(name)
        assert body.index("hideNowBar();") < body.index("pendingResumeSeek = "), name


def test_signing_out_forgets_the_last_accounts_explore():
    out = HTML.split("The last account's part-heard episodes must not stay", 1)[1][:1200]
    assert 'catPage = { root: "", node: "", episodes: [], empty: "" }' in out and "catReq++" in out
    assert 'catEl.innerHTML = ""' in out
