"""iOS build 20 (PROBLEMS.md §828): the audit of Main since build 19 (#453-#463).
What the iPhone lacked: the episodes' team logos (§821-§823) - on the player,
the mini player, the tiles' corners, Explore's and the catalogue's small
pictures, and the door's picker. The Swift is read as text: nothing here
compiles it - the iOS build on CI does."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios" / "FAM" / "FAM"


def _swift(name: str) -> str:
    return (IOS / name).read_text()


def _between(text: str, start: str, end: str = "\n    }\n") -> str:
    return text.split(start, 1)[1].split(end, 1)[0]


def test_the_build_number():
    project = (ROOT / "ios" / "FAM" / "project.yml").read_text()
    assert int(re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"', project).group(1)) >= 20


def test_logos_are_decoded_where_the_server_sends_them():
    api = _swift("API.swift")
    tile = _between(api, "struct Tile: Decodable", "\n}\n")
    assert "var logos: [EpisodeLogo] = []" in tile
    assert "case card, league, cardTitle, cardAngle, logos" in tile
    assert "logos = EpisodeLogo.list(try? c.decodeIfPresent([EpisodeLogo].self, forKey: .logos))" in tile
    for name in ("struct EpisodeCard: Decodable", "struct CatalogEpisode: Decodable",
                 "struct CategoryEpisode: Decodable"):
        assert "@LenientLogos var logos: [EpisodeLogo]?" in _between(api, name, "\n}\n"), name
    # A malformed `logos` never fails a row, its page or its card (§828's review).
    lenient = _between(api, "struct LenientLogos: Decodable", "\n}\n")
    assert "try? decoder.singleValueContainer().decode([EpisodeLogo].self)" in lenient
    assert "(try? decodeIfPresent(type, forKey: key)) ?? LenientLogos(wrappedValue: nil)" in api
    assert "let c = try? decoder.container(keyedBy: CodingKeys.self)" in _between(api, "struct EpisodeLogo: Decodable", "\n}\n")
    leaf = _between(api, "struct FollowLeaf: Decodable", "\n}\n")
    assert "var logo: String? = nil" in leaf


def test_the_logo_is_the_webs_two_at_most_asked_small():
    api = _swift("API.swift")
    logo = _between(api, "struct EpisodeLogo: Decodable", "\n}\n")
    assert ".prefix(2)" in logo and "!$0.url.isEmpty" in logo
    assert 'url.hasPrefix("/api/logo/")' in logo and '"size=small"' in logo
    web = (ROOT / "static" / "index.html").read_text()
    assert 'url.indexOf("/api/logo/") !== 0' in web and '"size=small"' in web
    # `teamLogosLabel`'s words.
    assert '" and "' in logo and '" logos" : " logo"' in logo


def test_a_failed_file_hides_the_whole_row():
    view = _swift("Views/TeamLogos.swift")
    row = _between(view, "struct TeamLogoRow: View", "\n}\n")
    # Failures are kept by address, so the next episode's list is drawn
    # afresh, and a load cancelled by scrolling is not a failure (§828's review).
    assert "@State private var failed: Set<String> = []" in row
    assert "!shown.contains(where: { failed.contains($0.url) })" in row
    assert "if !EpisodeLogo.cancelled(error) { failed.insert(logo.url) }" in row
    assert "(error as? URLError)?.code == .cancelled" in (IOS / "API.swift").read_text()
    assert "EpisodeLogo.small(logo.url)" in row
    assert "spacing: -side * 0.22" in row and "0xF4EFE4" in row


def test_the_player_keeps_a_tiles_logos_else_the_cards():
    now = _swift("NowPlaying.swift")
    assert "var logos: [EpisodeLogo] = []" in _between(now, "struct Episode: Equatable", "\n}\n")
    begin = _between(now, "func begin(_ ep: Episode) {")
    assert "logos = EpisodeLogo.list(ep.logos)" in begin
    card = _between(now, "private func askCard(_ mine: Int) async {")
    assert "if let got = card.logos, ep.logos.isEmpty {" in card
    assert "logos = []" in _between(now, "func stopped() {")
    model = _swift("AppModel.swift")
    for start in ("func episode(for tile: Tile) -> Episode {", "func playSample(_ tile: Tile) {"):
        assert ".logos = tile.logos" in _between(model, start), start
    assert "ep.logos = tile.logos\n        let waiting = (fromMatchup ? gameDial(for: tile) : nil) ?? dial(for: tile, railKey: railKey)\n        startPlaying(ep, dial: waiting)" in model
    # What's next's tiles carried them too, until its grid went (§886).


def test_the_player_and_the_mini_player_draw_them():
    player = _swift("Views/PlayerView.swift")
    assert "if !now.logos.isEmpty && !now.captionsOn {\n                    TeamLogoRow(logos: now.logos, side: 46)" in player
    assert "TeamLogoRow(logos: now.logos, side: 17, ring: 1, shadow: false)" in player


def test_tiles_wear_them_over_the_chip_never_as_a_picture():
    daily = _swift("Views/DailyView.swift")
    row = _between(daily, "@ViewBuilder private func bottomRow(onPicture: Bool, controls: Bool) -> some View {")
    # Logos bottom left of the picture; the subject is no longer a chip on
    # it but a line under it (§831), so the row holds logos and faces only.
    assert row.index("TeamLogoRow(logos: tile.logos, side: 28)") < row.index("friendsButton(shown)")
    assert "if !controls && !tile.logos.isEmpty {" in row
    assert "chip(" not in daily
    door = _swift("Views/FrontDoor.swift")
    assert door.index("TeamLogoRow(logos: tile.logos, side: 28)") < door.index("Text(tile.tagText)")
    for name in ("Views/Playlists.swift", "Views/CatalogView.swift"):
        assert "side: 16, ring: 1, shadow: false)" in _swift(name), name
    # A logo is never a tile's picture (§823).
    assert "tile.thumb.isEmpty ? nil : model.api.picture(tile.thumb)" in daily


def test_the_picker_wears_a_teams_logo():
    door = _swift("Views/Door.swift")
    assert "func logoOf(_ label: String) -> String" in door
    assert "TeamLogoIcon(logo: door.logoOf(label), side: 34)" in door
    # §920: the tray reads the door too, to make one chip per school.
    assert "DoorTray(door: door, picks: door.picks, logos: door.teamLogos)" in door
    assert "teams.contains(where: { !door.logoOf($0).isEmpty })" in door
    assert "GridItem(.flexible(), spacing: 10), count: 3" in door
    assert "TeamLogoIcon(logo: door.logoOf(label), side: 58)" in _between(door, "private func teamCell(")


def test_the_contract_names_the_logo_routes():
    contract = (ROOT / "releases" / "contracts" / "ios-1.0.0.json").read_text()
    assert '"/api/logo/"' in contract and '"/api/team-logo/"' in contract
