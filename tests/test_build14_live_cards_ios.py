"""iOS build 14: the score strip's cards and followed stocks (PROBLEMS.md
§720) and Explore's live rails (§726), on the iPhone, after the web's
`scoreCardHTML`, `quoteCardHTML`, `teamStripHTML`, `loadLiveRails`,
`liveCardHTML`, `liveFootHTML`, `tapRailPlus` and `followFromRail`.

The Swift is read, not compiled: `ios.yml` compiles it on a Mac."""

from __future__ import annotations

import inspect
import pathlib
import re
import sys

from fastapi.testclient import TestClient

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app as appmod  # noqa: E402
import balldontlie_scores  # noqa: E402
import topics as topics_mod  # noqa: E402

IOS = ROOT / "ios" / "FAM" / "FAM"
HTML = (ROOT / "static" / "index.html").read_text()


def _swift(name: str) -> str:
    return (IOS / name).read_text()


def _struct(source: str, name: str) -> str:
    start = re.search(r"struct " + re.escape(name) + r"\b[^{]*\{", source).start()
    end = source.find("\n}\n", start)
    return source[start:end]


def _func(source: str, signature: str, length: int = 1600) -> str:
    return source[source.index(signature):][:length]


def _all_swift() -> str:
    return "\n".join(p.read_text() for p in sorted(IOS.rglob("*.swift")))


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)([A-Z])", r"_\1", name).lower()


def _lets(body: str) -> set[str]:
    return {_snake(m) for m in re.findall(r"^    let (\w+):", body, re.M)}


# --- the shapes ---------------------------------------------------------------

def test_a_score_card_decodes_what_the_server_writes():
    api = _swift("API.swift")
    card = _struct(api, "ScoreCard")
    written = set(balldontlie_scores.score_card("Live · Celtics 88–80 Knicks · Q3 4:12",
                                                "Celtics vs Knicks"))
    assert written == {"state", "home", "away", "home_score", "away_score", "detail", "clock", "starts_utc"}
    # Plus `odds` (§747), which `topics.score_cards` adds to a scheduled
    # card when Polymarket priced the game.
    written = written | {"odds"}
    # And each team's logo (§816), which `topics.with_logos` adds.
    written = written | {"home_logo", "away_logo"}
    # And each side's short name (12.8.26 packet), which `team_logos.dress` adds.
    written = written | {"home_abbr", "away_abbr"}
    # And a game to come's own start (§853), which `topics.followed_games` adds.
    written = written | {"starts_at"}
    assert _lets(card) == written
    # Lenient: every field defaults, so an older server still decodes.
    assert "decode(" not in card.replace("decodeIfPresent(", "")
    assert card.count("try? c.decodeIfPresent(") == len(written)
    # The tile carries it, optional, and `{}` is no card.
    tile = _struct(api, "Tile")
    assert "let card: ScoreCard?" in tile
    assert "case card" in tile
    assert "card = (read?.state.isEmpty ?? true) ? nil : read" in tile
    assert 'd["card"] = card' in inspect.getsource(topics_mod.score_cards)


def test_a_quote_decodes_what_the_server_writes_and_plays_as_a_tile():
    api = _swift("API.swift")
    quote = _struct(api, "StockQuote")
    source = inspect.getsource(topics_mod.followed_quotes)
    for key in ("id", "symbol", "name", "price", "change", "open", "as_of", "closed_at",
                "title", "query", "tags"):
        assert f'"{key}"' in source, key
    # `closed_at` since §734: a closed market's last price, "Fri close".
    assert _lets(quote) == {"id", "symbol", "name", "price", "change", "open", "as_of",
                            "closed_at", "title", "query", "tags"}
    assert "decode(" not in quote.replace("decodeIfPresent(", "")
    # A tap plays its tile: the id, title, query and tags.
    assert "var tile: Tile {" in quote
    assert "Tile(id: id, title: heading, query: query.isEmpty ? heading : query, tags: tags)" in quote
    assert "init(id: String, title: String, query: String, tags: [String]) {" in _struct(api, "Tile")


def test_the_rails_page_carries_quotes_and_the_model_keeps_them_like_teams():
    api = _swift("API.swift")
    assert "let quotes: [StockQuote]?" in _struct(api, "RailsPage")
    assert '"quotes": followed_quotes(' in inspect.getsource(topics_mod)
    model = _swift("AppModel.swift")
    assert "@Published private(set) var quotes: [StockQuote] = []" in model
    load = _func(model, "func loadRails() async", 2200)
    # Only ever from a fresh answer, never a remembered page.
    assert "quotes = page.quotes ?? []" in load and load.count("quotes = ") == 1
    forget = _func(model, "func forgetEverything()", 2000)
    assert "quotes = []" in forget and "liveFollowed = []" in forget


# --- the strip (§720) ----------------------------------------------------------

def test_the_strip_draws_games_and_prices_under_the_webs_heading():
    strip = _struct(_swift("Views/FollowParts.swift"), "TeamStrip")
    # One heading whatever it holds (12.9.26 packet, §833).
    assert '"Your teams and stocks"' in strip and '"Your stocks"' not in strip
    assert 'var head = "Your teams and stocks";' in HTML
    # `q && q.id && q.symbol`: a price with nothing to play is not drawn.
    assert "model.quotes.filter { !$0.id.isEmpty && !$0.symbol.isEmpty }" in strip
    assert "ScoreCardFace(game: game)" in strip and "QuoteCardFace(quote: quote)" in strip
    # A price plays through the same path a game does.
    # Through the same ask a game takes, then the same play (§833).
    assert "card(quote.tile, subject: quote.name, kind: .quote, quote: quote)" in strip
    assert "{ model.play($0) }" in strip


def test_a_game_card_is_the_webs():
    face = _struct(_swift("Views/LiveCards.swift"), "ScoreCardFace")
    # Away on the left, home on the right, on both clients; the score
    # between them, the clock or the day under it (§913).
    assert face.index("side(card.away") < face.index("side(card.home")
    assert "teamLogoHTML(c.away, c.away_logo)" in HTML
    assert HTML.index("teamLogoHTML(c.away, c.away_logo)") < HTML.index("teamLogoHTML(c.home, c.home_logo)")
    assert '"Live"' in face and '"Final"' in face
    assert "LiveCardText.start(card.startsUtc, at: card.startsAt)" in face
    assert "FAMColor.textMuted" in face
    cards = _swift("Views/LiveCards.swift")
    # The start on the phone's clock, from UTC today.
    # The game's own start leads when the server sends one (§853).
    start = _func(cards, "static func start(_ utc: String, at startsAt: Double? = nil)", 1800)
    assert "TimeZone(secondsFromGMT: 0)" in start and "Calendar.current.isDate(at, inSameDayAs: now)" in start
    assert 'return "Today"' in start


def test_a_price_card_is_the_webs():
    face = _struct(_swift("Views/LiveCards.swift"), "QuoteCardFace")
    assert "\\u{25B2}" in face and "\\u{25BC}" in face
    assert "LiveCardColor.up" in face and "LiveCardColor.down" in face
    colours = _swift("Views/LiveCards.swift")
    assert "0x2E9E5B" in colours and "0xD0453B" in colours and "0xB3261E" in colours
    assert ".qt-up{ color:#2e9e5b; } .qt-down{ color:#d0453b; }" in HTML
    assert '"At close"' in _swift("Views/LiveCards.swift")


# --- Explore's live rails (§726) -----------------------------------------------

def test_the_app_asks_for_the_live_rails():
    api = _swift("API.swift")
    assert '"api/v1/explore/live"' in api
    assert "func exploreLive() async throws -> ExploreLivePage" in api
    page = _struct(api, "ExploreLivePage")
    assert "let sports: [ExploreLiveItem<Tile>]" in page
    assert "let markets: [ExploreLiveItem<StockQuote>]" in page
    assert "let signedIn: Bool?" in page
    item = _struct(api, "ExploreLiveItem")
    for name in ("popular", "why", "follow"):
        assert f"let {name}:" in item, name
        assert f"forKey: .{name})) ??" in item, name
    # The fields the app reads are the ones the server writes.
    # `_rails_out` is score_rails' second half (§839): the Markets rail.
    rails = inspect.getsource(topics_mod.score_rails) + inspect.getsource(topics_mod._rails_out)
    for key in ('popular=', 'why=', 'follow=', '"popular": True', '"why": "Big mover"', '"follow": '):
        assert key in rails, key


def test_the_live_rails_endpoint_answers_what_the_app_decodes(monkeypatch):
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(topics_mod, "score_rails", lambda *a, **k: {"sports": [], "markets": []})
    page = TestClient(appmod.app).get("/api/v1/explore/live",
                                      headers={"X-FAM-Client": "ios/1.0.0+2"}).json()
    assert {"sports", "markets", "signed_in"} <= set(page)


def test_the_rails_sit_above_the_playlists_and_are_asked_on_every_arrival():
    view = _swift("Views/MyFAMView.swift")
    assert view.index("ExplorePicker(state:") < view.index("ExploreLiveRails()") < view.index('Text("Your playlists")')
    rails = _struct(_swift("Views/LiveCards.swift"), "ExploreLiveRails")
    assert ".task(id: mixes.exploreAsk) { await load() }" in rails
    # Sports above Markets, each heading always drawn with its search
    # (§731), a line in place of an empty row.
    assert rails.index('rail("Sports", search: .teams') < rails.index('rail("Markets", search: .stocks')
    assert "No games on today" in rails and "No prices right now." in rails
    assert "searching = search" in rails and "LiveSearchSheet(kind: kind)" in rails
    # A failed read keeps what was drawn.
    # (900: build 18, §782, added the first load's own re-asks above the catch.)
    load = _func(rails, "private func load() async", 900)
    assert "catch {" in load and "page = nil" not in load
    # The credit under Markets (`rule:tiingo-credit`).
    assert 'Text("Market data powered by Tiingo.")' in rails
    assert "Market data powered by Tiingo" in HTML
    # No + for a rail as a whole, and none on a card: a star (§731).
    assert "Icons.plus" not in rails


def test_a_popular_card_is_outlined_with_its_reason_and_a_star():
    rails = _struct(_swift("Views/LiveCards.swift"), "ExploreLiveRails")
    # Every card that can be followed has the star, theirs too (§731: it
    # stays, and pressed again it unfollows); the reason is on the card's
    # top border since §767, where the foot was.
    assert "if (popular || !follow.isEmpty) && !why.isEmpty && !asking {" in rails
    assert "popular ? FAMColor.borderStrong : FAMColor.border" in rails
    # A popular price nobody follows plays nothing.
    assert "if id.isEmpty {" in rails
    # No star where following would move nothing.
    assert "if !follow.isEmpty && !asking {" in rails and "LiveStar(on: done != nil" in rails
    assert "model.unfollowFromLiveRail(name)" in rails
    # A game with two sides asks which, by short name.
    assert "if follow.count > 1 {" in rails and "LiveCardText.shortTeam(name)" in rails
    assert 'accessibilityLabel("Follow " + name)' in rails
    # A guest is offered an account, as every signed-out answer is.
    assert "model.askForAccount()" in rails
    assert 'if(!AUTH.authenticated){ openAuth("signup"); return; }' in HTML


def test_a_follow_waits_five_seconds_under_undo_and_a_failure_undoes_it():
    model = _swift("AppModel.swift")
    follow = _func(model, "func followFromLiveRail(_ name: String", 1400)
    assert 'nowPlaying.undoLine("Following " + name' in follow
    # Sent only in the commit, once the line's five seconds pass.
    assert follow.index("commit:") < follow.index("self.api.followTopic(name")
    assert 'self.nowPlaying.say("Could not follow " + name)' in follow
    assert follow.count("self.liveFollowed.remove(name)") >= 2
    assert "static let undoLine = 5.0" in _swift("Motion.swift")
    # The web's one toggle (§731) says both, and undoes a failure.
    assert '(on ? "Following " : "Unfollowed ") + name' in HTML
    assert 'toast("Could not " + (on ? "follow " : "unfollow ") + name)' in HTML
    # The tick once followed.
    rails = _struct(_swift("Views/LiveCards.swift"), "ExploreLiveRails")
    assert "model.liveFollowed.contains($0)" in rails
    assert "Icons.check" in _struct(_swift("Views/LiveCards.swift"), "LiveStar")


def test_reduce_motion_and_large_text_are_respected():
    cards = _swift("Views/LiveCards.swift")
    assert "accessibilityReduceMotion" in cards and "reduceMotion ? nil" in cards
    # Widths grow with the text size; heights are floors.
    assert "@ScaledMetric(relativeTo: .body)" in cards
    # A little thinner since §734 (86 -> 68), smaller again since §767
    # (68 -> 52, the foot gone but for the row that asks which team):
    # floors still.
    assert ".frame(minHeight: 58" in cards and ".frame(minHeight: 32)" in cards
    assert ".frame(height: 58" not in cards


def test_no_new_top_level_name_is_declared_twice():
    names = re.findall(r"^(?:private |fileprivate )?(?:final )?(?:struct|enum|class|protocol) (\w+)",
                       _all_swift(), re.M)
    for name in ("ScoreCard", "StockQuote", "ExploreLiveItem", "ExploreLivePage", "ExploreLiveRails",
                 "ScoreCardFace", "QuoteCardFace", "LiveCardBox", "LiveCardText", "LiveCardColor",
                 "LiveCardKind", "LiveCardWidth"):
        assert names.count(name) == 1, name


def test_parity_names_both():
    parity = (ROOT / "ios" / "FAM" / "PARITY.md").read_text()
    assert "Explore's live rails" in parity
    row = next(line for line in parity.splitlines() if line.startswith("| §720"))
    assert "Not built" not in row.split("|")[2]
