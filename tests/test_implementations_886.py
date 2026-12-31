"""§886: the owner's 12.13.26 implementations packet.

1. A market card's popup: ten designs as a deck, nothing built yet.
2. Made for you stays on the followed subject: a story filed under a
   followed team but played in another sport is not theirs (a Florida Gulf
   Coast Eagles basketball game shown to a Philadelphia Eagles follower),
   and no card says "Because you follow" (tested beside §713's rules in
   test_mfy_topics_713.py).
3. No "Follow X?" anywhere (test_follow_696.py, test_follow_ios_700.py).
4. One sheet, not two: an ended episode opens Go Deeper, its suggestion
   drawn as What's next's lead tile (test_packet_1125.py, test_packet_930.py).
5. The DailyFAM loading screen never shows an empty frame - pinned here.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")


def _swift(rel):
    return (ROOT / "ios" / "FAM" / "FAM" / rel).read_text(encoding="utf-8")


def _fn(name, src=HTML):
    return src.split("function " + name + "(", 1)[1].split("\n  }\n", 1)[0]


def test_the_web_loader_never_draws_an_empty_frame():
    daily = _fn("paintLoadingVariant")
    assert "(game ? loaderGameHTML(game) : thumb ? loaderPhotoHTML(thumb) : loaderStandInHTML(tile))" in daily
    stand = _fn("loaderStandInHTML")
    assert "teamLogoHTML(c.away, c.away_logo)" in stand and "loaderMarkHTML()" in stand
    assert "seedThumbSVG()" in _fn("loaderMarkHTML")
    # A picture that fails leaves the mark, never a grey frame.
    assert 'onerror="loaderPhotoFailed(this)"' in _fn("loaderPhotoHTML")
    assert "box.innerHTML = loaderMarkHTML()" in _fn("loaderPhotoFailed")
    # The player's own picture still replaces the stand-in when it lands.
    assert 'box.querySelector("img.fam-dev-photo")) return;' in daily
    assert "box.innerHTML = loaderPhotoHTML(d.thumb);" in daily
    assert 'onerror="this.remove()"' not in daily.split('kind === "glide"', 1)[0]


def test_only_a_photo_flies_into_the_player():
    assert 'pic.querySelector("img.fam-dev-photo")' in HTML
    assert '!pic.querySelector("img") ||' not in HTML


def test_the_iphone_loader_has_a_stand_in_and_asks_for_the_picture():
    view = _swift("Views/LoadingView.swift")
    assert "standIn" in view and "SeedThumb(icon: \"\")" in view
    assert "if dial.teams.count == 2 {" in view
    assert "func adoptPicture(_ url: URL, title: String)" in view
    assert "guard var d = dial, d.picture == nil, d.title == title else { return }" in view
    model = _swift("AppModel.swift")
    assert "if waiting.picture == nil && !waiting.game {" in model
    assert "try? await api.card(key, title: title, episode: \"\")" in model
    assert "loading.adoptPicture(url, title: waiting.title)" in model
    assert "out.teams = [card.away, card.home]" in model
