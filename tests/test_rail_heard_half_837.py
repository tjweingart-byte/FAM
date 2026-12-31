"""A tile leaves the rails once half of it is heard (§837, the owner 12.9:
"make it leave after 50% listened"), never on the tap: on the web, on the
iPhone and in what the server leaves out. The server's half is tested in
`test_myfam_no_repeats.py`."""
from __future__ import annotations

from pathlib import Path

import topics as T

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
IOS = ROOT / "ios" / "FAM" / "FAM"


def test_one_share_everywhere():
    assert T.RAIL_HEARD_SHARE == 0.5
    assert "var RAIL_HEARD_SHARE = 0.5;" in HTML
    np = (IOS / "NowPlaying.swift").read_text(encoding="utf-8")
    assert "static let railHeardShare = 0.5" in np


def test_web_marks_at_half_not_on_the_tap():
    tap = HTML[HTML.index("function startBankTopic(topicId, game){"):]
    tap = tap[:tap.index("TOPICS[key] = {")]
    assert "markTileHeard(" not in tap
    report = HTML[HTML.index("reportOutcomeIfHeard = function(heard, whole){"):][:700]
    assert "heard / whole >= RAIL_HEARD_SHARE" in report
    assert "markTileHeard(episodeTopicId);" in report
    # Played to its end counts too, however the bar was moved.
    assert HTML.count("if(episodeTopicId) markTileHeard(episodeTopicId);") == 1


def test_ios_marks_at_half_not_on_the_tap():
    model = (IOS / "AppModel.swift").read_text(encoding="utf-8")
    play = model[model.index("func play(_ tile: Tile, railKey: String = \"\""):][:900]
    assert "heardTiles[" not in play and "saveHeardTiles()" not in play
    assert "nowPlaying.onHalfHeard = { [weak self] id in self?.markTileHeard(id) }" in model
    np = (IOS / "NowPlaying.swift").read_text(encoding="utf-8")
    watch = np[np.index("private func watch(_ mine: Int) async {"):][:1200]
    assert "player.position / player.total >= Self.railHeardShare" in watch
    assert "onHalfHeard?(ep.topicID)" in watch
    ended = np[np.index("func ended() {"):][:500]
    assert "onHalfHeard?(ep.topicID)" in ended
    # Once per episode: cleared when the next begins.
    begin = np[np.index("func begin(_ ep: Episode) {"):][:1600]
    assert "halfHeard = false" in begin


def test_server_reads_finishes_and_halves_never_taps():
    src = (ROOT / "topics.py").read_text(encoding="utf-8")
    heard = src[src.index("    def heard(self, user_id: str"):][:1600]
    assert "kind = 'complete'" in heard and "FROM rail_heard" in heard
    assert "'play'" not in heard
