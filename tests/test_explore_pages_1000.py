"""myFAM's two pages and Explore's dropdown (§1000, the screen
reorganization, phase 3), on the web and on the iPhone. What a browser can
show is `explore_is_one_dropdown_of_numbered_lists` in
`tools/smoke_preview.py`; the server's lists are `test_ranked_lists_999.py`."""

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
IOS = ROOT / "ios" / "FAM" / "FAM"

FRIENDS = "What your friends are listening to"
QUIET = ("Nothing played yet this week. Check back soon.",
         "listened to anything this week.",
         "Could not load this list right now.")


def _fn(name: str) -> str:
    return HTML.split(f"function {name}(", 1)[1].split("\n  }\n", 1)[0]


def _swift(name: str) -> str:
    return (IOS / name).read_text(encoding="utf-8")


def _struct(source: str, name: str) -> str:
    return source.split(f"struct {name}", 1)[1].split("\n}\n", 1)[0]


# --- one way in, two pages --------------------------------------------------


def test_nothing_opens_explore_but_its_own_page():
    """Into Explore: the page's tab, the swipe to it, and since §1046 a
    category on dailyFAM - which stays the only door outside the screen."""
    opens = re.findall(r"""showPlayfamTab\((?:'|")categories(?:'|")""", HTML)
    screen = HTML.split('id="screen-playfam"', 1)[1].split("</section>", 1)[0]
    assert screen.count("showPlayfamTab('categories'") == 1
    # The tab, and one each in the picker and the tile's own function.
    assert len(opens) == 3, opens
    door = _fn("openHomeCategory")
    # Over dailyFAM, never in its place, so « and the edge come back to it;
    # the category already picked opens too.
    assert 'navigate("playfam")' in door and "setTab(" not in door
    assert 'if(id === catPage.root) showPlayfamTab("categories"); else pickCategory(id);' in door
    assert "openPlayFAM" not in door
    # It, a category's tile, the friends' tile (§1048), the Explore row.
    assert len(re.findall(r"openHomeCategory\(", HTML)) == 4
    # The iPhone's one door is the same three (§1048).
    grid = _swift("Views/HomeGrid.swift")
    assert grid.count("model.openHomeCategory(") == 3
    assert "exploreFromDaily = true" in grid.split("func openHomeCategory", 1)[1]
    assert "/api/explorenew" not in screen
    assert "Saved episodes" not in screen


def test_the_scores_and_stocks_are_the_ones_explore_had():
    # The same component, moved: one element, its credit with it (D1).
    pane = HTML.split('id="mixesPane"', 1)[1].split("</section>", 1)[0]
    assert 'id="liveRails"' in pane
    assert "Market data powered by Tiingo" in _fn("drawLiveRails")
    page = _swift("Views/MyFAMView.swift")
    assert page.count("ExploreLiveRails()") == 1


def test_see_all_playlists_opens_the_playlists():
    assert 'onclick="openPlayFAM()">See all playlists<' in HTML
    opens = _swift("AppModel.swift").split("func openPlaylists() {", 1)[1][:200]
    assert "mixes.arrived()" in opens   # the Playlists page, and its dot (§1001)


def test_a_swipe_is_not_taken_from_what_scrolls_or_is_typed_in():
    swipe = HTML.split('document.querySelector("#screen-playfam .scroll")', 1)
    assert len(swipe) == 2
    gesture = _swift("Views/MyFAMView.swift").split("private var pageSwipe", 1)[1].split("\n    }\n", 1)[0]
    assert "railsBox.frame.contains(value.startLocation)" in gesture
    assert "!searching" in gesture and "x > 28" in gesture and "pageTurned" in gesture


# --- the dropdown -----------------------------------------------------------


def test_the_dropdown_is_two_lists_then_the_servers_categories():
    label, menu = _fn("exploreListLabel"), _fn("openExploreMenu")
    assert '"Most Played"' in label and f'"{FRIENDS}"' in label
    assert "catData.facets" in menu
    # Nothing hardcoded: no category is named in either app's menu.
    picker = _struct(_swift("Views/CategoryViews.swift"), "ExplorePicker:")
    for word in ("Business", "Technology", "Science", "Culture"):
        assert word not in menu and word not in picker, word
    assert f'"{FRIENDS}"' in picker and '"Most Played"' in picker


def test_most_played_opens_each_launch_and_a_pick_lasts_the_session():
    assert 'var catPage = { root: "", node: ""' in HTML
    assert "localStorage" not in _fn("pickCategory")
    mixes = _swift("Mixes.swift")
    assert "var categoryState = CategoryState()" in mixes
    # Reset by a sign-out alone.
    assert "categoryState = CategoryState()" not in _swift("FAMApp.swift")
    assert "categoryState = CategoryState()" not in _swift("Views/MyFAMView.swift")


# --- the list ---------------------------------------------------------------


def test_only_the_ten_are_numbered_and_the_number_is_said():
    card = _fn("exploreCardHTML")
    assert "ep.rank > 0" in card and 'aria-label="Number' in card
    assert "More stories" in _fn("drawCategoryPanel")
    swift = _struct(_swift("Views/Playlists.swift"), "ExploreCard")
    assert "if let rank = episode.rank, rank > 0" in swift
    assert 'accessibilityLabel("Number \\(rank)")' in swift
    assert 'Text("More stories")' in _swift("Views/CategoryViews.swift")


def test_a_tap_anywhere_on_a_card_plays_it():
    assert "tapExploreCard(" in _fn("exploreCardHTML")
    swift = _struct(_swift("Views/Playlists.swift"), "ExploreCard")
    assert ".onTapGesture(perform: play)" in swift


def test_the_pages_buttons_are_big_enough_to_tap():
    """The spec's 44 points (8.3), found short in the double-check (§1001)."""
    for css in (".pf-tab{", ".xp-add{", ".catp-play{", ".cat-follow{"):
        rule = HTML.split("  " + css, 1)[1].split("}", 1)[0]
        assert "min-height:44px" in rule, css
    views = _swift("Views/CategoryViews.swift")
    heights = [int(h) for h in re.findall(r"minHeight: (\d+)", views.split("struct ExplicitBadge", 1)[0])]
    assert heights and min(heights) >= 44, heights
    assert "minHeight: 44" in _struct(views, "PlayfamTabs")
    assert "minHeight: 44" in _swift("Views/Playlists.swift").split("private var addButton", 1)[1].split("\n    }\n", 1)[0]


def test_both_apps_say_the_same_of_a_quiet_list():
    web = HTML.replace("\\u2019", "\u2019")
    app = _swift("Views/CategoryViews.swift").replace("\\u{2019}", "\u2019")
    for words in QUIET + ("Add friends to see what they\u2019re listening to.", "No top stories in "):
        assert words in web, words
        assert words in app, words
    none = _fn("exploreNoneHTML")
    assert "no_friends" in none and "Find friends" in none
    assert 'button: "Find friends"' in app and "model.social.open(.friends)" in app


def test_a_list_is_never_read_under_anothers_name_for_long():
    load = _fn("loadCategoryEpisodes")
    assert "xp-wait" in load
    # The web clears the last list on the tap; the iPhone within 300 ms.
    assert 'panel.innerHTML = "";' in _fn("pickCategory")
    swift = _swift("Views/CategoryViews.swift").split("private func load() async {", 1)[1]
    assert "guard loading == wanted, pageNode != wanted, !failed else { return }" in swift


def test_both_apps_time_the_read():
    timed = HTML.split("var TIMED_READS = ", 1)[1].split("\n", 1)[0]
    assert "explore\\/ranked" in timed
    assert '"explore/ranked"' in _swift("API.swift").split("timedReads: Set<String> = [", 1)[1].split("]", 1)[0]


# --- installed apps ---------------------------------------------------------


def test_what_an_installed_app_asks_for_is_still_there():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    for route in ("/api/categories/episodes", "/api/explore", "/api/explorenew", "/api/categories"):
        assert f'@app.get("{route}")' in app, route
