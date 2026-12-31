"""dailyFAM's landing page on the iPhone, value for value the web's (§1048,
§1049). Nothing here runs Swift, so each value and call an outside review
could change without a test noticing is read from the source."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "ios" / "FAM" / "FAM"


def _swift(name: str) -> str:
    return (APP / name).read_text(encoding="utf-8")


def _body(source: str, opening: str, ends: str = "\n    }\n") -> str:
    return source.split(opening, 1)[1].split(ends, 1)[0]


GRID, DAILY = _swift("Views/HomeGrid.swift"), _swift("Views/DailyView.swift")
MYFAM, MODEL = _swift("Views/MyFAMView.swift"), _swift("AppModel.swift")
WEB = (ROOT / "static" / "index.html").read_text(encoding="utf-8")


def test_the_sizes_are_the_webs():
    assert "static let tileHeight: CGFloat = 46" in GRID
    assert ".hg-tile{" in WEB and re.search(r"\.hg-tile\{[^}]*min-height:46px", WEB)
    title = _body(DAILY, "private var title: some View {")
    assert "FAMFont.heading(17)" in title and "17 * 0.05" in title
    assert ".padding(.top, 20)" in title and ".padding(.bottom, 10)" in title
    assert "#screen-myfam .feed-title{ margin:20px 0 10px; font-size:17px; }" in WEB
    assert "TileCard(tile: tile, railKey: rail.key, faces: model.friendFaces, width: 160)" in DAILY
    assert re.search(r"#screen-myfam \.feed-rail \.seed-card\{[^}]*160px", WEB)
    faces = _swift("Views/Stories.swift")
    assert faces.count(".frame(width: 52, height: 52)") == 2 and "width: 72" not in faces
    assert "min(origin.width, 52)" in faces      # the story grows from the same circle


def test_a_name_under_a_face_is_whole_at_larger_text():
    """The room for it grew with nothing: "Your st..." at large text."""
    faces = _swift("Views/Stories.swift")
    assert "@ScaledMetric(relativeTo: .body) private var nameRoom: CGFloat = 64" in faces
    assert ".frame(maxWidth: max(64, nameRoom))" in faces and faces.count(".frame(width: place)") == 2
    assert "(place - 52) / 2 + 29.5" in faces    # the (+) stays on the face
    assert "max-width:max(64px, 5.8em)" in WEB


def test_all_holds_eight_with_no_hole():
    tiles = _body(GRID, "@ViewBuilder private var tiles: some View {")
    assert "playlists(shows == .mixes ? 8 : 4)" in tiles
    # The friends' tile, then three categories, four beside an odd number.
    assert re.search(r"friends\s+categories\(mixes\.homeTop\(4\)\.count % 2 == 1 \? 4 : 3\)", tiles)
    assert "categories(8)" in tiles


def test_a_follow_shows_as_it_was_asked():
    """The main categories are not in the server's `all`, and are the ones
    Explore's list offers: following one left its tile plain until the whole
    list had been read again."""
    mine = _body(_swift("Mixes.swift"), "var homeCategories: [HomeCategory]? {")
    assert "page.mine.filter { follows($0.id) }" in mine
    assert "page.all.first(where: { $0.id == id })" in mine
    assert "page.facets.first(where: { $0.id == id })" in mine


def test_a_tile_opens_explore_on_its_own_list():
    door = _body(GRID, "func openHomeCategory(_ id: String) {")
    assert "mixes.playfamTab = .categories" in door
    assert "id.isEmpty ? CategoryState() : CategoryState(root: id, node: id)" in door
    assert "exploreFromDaily = true" in door and "tabRequest = .myfam" in door


def test_the_way_back_is_there_on_that_arrival_only():
    app = _swift("FAMApp.swift")
    # The tab's own press, any other tab showing, and the made-a-playlist card.
    assert "model.exploreFromDaily = false" in _body(app, "private func arriveOnTab(_ wanted: Tab) {")
    assert "if now != .myfam && model.exploreFromDaily { model.exploreFromDaily = false }" in app
    assert "exploreFromDaily = false" in app.split("MixDoneOverlay(name: name", 1)[1][:400]
    # Signing out, somebody's public playlist, and the two links.
    assert MODEL.split("mixPlay = nil\n        mixFromDaily = false", 1)[1].startswith("\n        exploreFromDaily = false")
    assert "exploreFromDaily = false" in _body(MODEL, "func openPublicMix(_ id: String, fromLink: Bool = false) {")
    links = _swift("AppLinks.swift")
    for door in ("func openLinkedMix(_ id: String) async {", "func joinLinkedMix(_ token: String) async {"):
        assert "exploreFromDaily = false" in _body(links, door), door
    # From the edge at any height, not only over what scrolls.
    assert ".toolbar(.hidden, for: .navigationBar)\n            .simultaneousGesture(edgeBack)" in MYFAM
    edge = _body(MYFAM, "private var edgeBack: some Gesture {")
    assert "startLocation.x <= 28" in edge and "model.backToDaily()" in edge


def test_the_dot_goes_when_the_playlists_are_seen():
    assert "else if !(model.exploreFromDaily && mixes.playfamTab == .categories) {\n                    mixes.clearMixDot()" in MYFAM
    assert "if which == .mixes { mixes.clearMixDot() }" in _body(MYFAM, "private func showTab(_ which: PlayfamTab) {")


def test_every_read_of_the_page_asks_for_both_halves_of_the_grid():
    again = _body(MODEL, "private func refreshHomePlaylists() async {")
    assert "mixes.warmPlaylists()" in again and "mixes.freshenCategories()" in again
    feed = WEB.split("loadHomeMixes();\n    if(!catData || Date.now() - catDataAt > CATEGORIES_FRESH_MS) loadMyCategories();", 1)
    assert len(feed) == 2


def test_the_search_bar_is_answered_on_both_arrivals():
    search = _swift("Views/SearchView.swift")
    # Built for the first time by the tap, and already there.
    assert "takeAsked()" in _body(search, ".task {\n            wireVoice()", "\n        }\n")
    assert "takeAsked()" in _body(search, ".onChange(of: tab) { _, now in", "\n        }\n")
    for door, how in (("func openHomeSearch() {", ".caret"), ("func openHomeVoice() {", ".voice")):
        body = _body(GRID, door)
        assert f"searchArrival = {how}" in body and "tabRequest = .search" in body


def test_the_simulator_walk_reads_which_list_opened():
    walk = (ROOT / "ios" / "FAM" / "Demo" / "HomeUITests.swift").read_text(encoding="utf-8")
    for seen in ("Showing NFL", "Showing What your friends are listening to", "Open Sport in Explore, following"):
        assert f'app.buttons["{seen}"]' in walk, seen
    assert '.accessibilityLabel("Showing \\(now)")' in _swift("Views/CategoryViews.swift")


def test_the_second_of_a_double_tap_never_plays_a_card_in_explore():
    """§1051: Explore's rows land under the finger that opened it, and a row
    plays on a tap. The search bar had the same guard already (§1047)."""
    mixes, my = _swift("Mixes.swift"), _swift("Views/MyFAMView.swift")
    arrive = mixes.split("func exploreArrived() {", 1)[1].split("\n    }\n", 1)[0]
    assert "exploreJustIn = true" in arrive and "450_000_000" in arrive and "exploreJustIn = false" in arrive
    assert "mixes.exploreArrived()" in _swift("Views/HomeGrid.swift")
    panel = my.split("CategoryPanel(", 1)[1][:200]
    assert ".allowsHitTesting(!mixes.exploreJustIn)" in panel
    assert "#screen-playfam.just-in #catPanel{ pointer-events:none; }" in WEB
    assert WEB.split("function openHomeCategory(", 1)[1].index('justIn("screen-playfam")') < 80


def test_dailyfam_does_not_read_the_whole_tree_on_every_visit():
    """§1051: the answer is some 70 KB and the tiles use a few rows of it."""
    fresh = _swift("Mixes.swift").split("func freshenCategories() async {", 1)[1].split("\n    }\n", 1)[0]
    assert "5 * 60" in fresh and "loadCategories()" in fresh
    assert "CATEGORIES_FRESH_MS = 5 * 60 * 1000" in WEB
    # Signed out, the next account's first page asks.
    reset = _swift("Mixes.swift").split("func reset() {", 1)[1].split("\n    }\n", 1)[0]
    assert "categoriesAt = nil" in reset
