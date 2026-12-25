"""The owner's 12.2 website notes (PROBLEMS.md §737).

On a phone the ring round each callout sat beside what it named: it was one
fixed size, centred on a point placed at an element's edge for the wide
page's arrow. A callout is now the box of the thing it names, and the ring
is drawn round that box. The profile picture had been retaken after §727
but its callouts still described the grid of vibes. The three cards on a
phone turned every three seconds; the owner asked for slower.
"""

from __future__ import annotations

import pathlib
import re

from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGE = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
SCREENS = PAGE.split("var HOME_SCREENS = [", 1)[1].split("];", 1)[0]
BOX = r'\["([LR])", "([^"]+)", "[^"]+", (\d+), (\d+), (\d+), (\d+)\]'


def _screen(name: str) -> str:
    return SCREENS.split(f'{{ name: "{name}"', 1)[1].split("{ name:", 1)[0]


def test_the_profile_callouts_describe_listening_and_rankings_not_vibes():
    profile = _screen("Profile")
    names = [m[1] for m in re.findall(BOX, profile)]
    assert "Listening and Rankings" in names and "What you heard" in names
    assert "Vibes" not in names and "Episodes you posted, with their pictures" not in PAGE
    assert "a grid of vibes" not in profile


def test_the_player_is_measured_in_the_same_points_as_its_picture():
    m = re.search(r"var HOME_PLAYER_TALL = ([\d.]+);", PAGE)
    with Image.open(ROOT / "static" / "landing" / "player.jpg") as im:
        assert float(m.group(1)) == 390 * im.size[1] / im.size[0]
    player = PAGE.split("var HOME_PLAYER = [", 1)[1].split("];", 1)[0]
    for _, _, x, y, w, h in re.findall(BOX, player):
        x, y, w, h = map(int, (x, y, w, h))
        assert 0 <= x - w / 2 and x + w / 2 <= 390 and 0 <= y - h / 2 and y + h / 2 <= float(m.group(1))
    assert "homePoints(HOME_PLAYER, HOME_PLAYER_TALL)" in PAGE
    assert "screens.set(homePoints(s.c, 390 * s.h / 780));" in PAGE


def test_the_ring_corners_follow_the_shape_of_what_it_names():
    import json
    import subprocess
    src = PAGE.split("  function homePoints(list, tall){", 1)[1].split("\n  }\n", 1)[0]
    js = ("function homePoints(list, tall){" + src + "\n}\nconsole.log(JSON.stringify(homePoints(["
          '["R","Search","",335,31,36,36],["R","Play all","",324,600,96,26],["L","Pick up","",195,296,360,246]], 844)));')
    try:
        out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20, check=True).stdout
    except FileNotFoundError:
        import pytest
        pytest.skip("node is not installed")
    rnd, pill, block = (p[7] for p in json.loads(out))
    assert rnd == "50% / 50%"                         # a round button: a circle
    assert pill.endswith("/ 50%") and pill != rnd     # 34 tall, 104 wide: a pill
    w, h = (float(v.strip(" %")) for v in block.split("/"))
    assert abs(w / 100 * 368 - 36) < 0.01 and abs(h / 100 * 254 - 36) < 0.01   # 36-point corners


def test_the_ring_is_sized_to_the_box_and_placed_on_the_picture_alone():
    stage = PAGE.split("function homeStage(stage){", 1)[1].split("\n  }\n", 1)[0]
    assert "function ring(){" in stage
    assert 'dot.style.width = ' in stage and 'dot.style.height = ' in stage
    # Sized from the picture's own numbers, never the page's layout, so a
    # ring drawn before the picture is laid out is still right.
    ring = stage.split("function ring(){", 1)[1].split("\n    }\n", 1)[0]
    assert "offsetWidth" not in ring and "offsetHeight" not in ring
    dot = re.search(r"  \.hm-dot\{[^}]*\}", PAGE).group(0)
    assert "transform:translate(-50%,-50%)" in dot and "margin:-11px" not in dot
    # An inline picture leaves a line box under it, so the frame the ring is
    # placed in was taller than the picture and every ring sat low.
    assert re.search(r"\.hm-phone img\{ display:block;", PAGE)
    # The wide page's arrow stops at the box's edge, not at its centre.
    assert "Stop at the edge of the thing it names" in stage


def test_explores_tab_mark_is_where_its_retaken_tab_bar_is():
    assert '{ name: "Explore", where: "Second tab: myFAM, under Explore", mark: [33.3, 95.4],' in PAGE
    # Playlists is photographed as the rest are since §1001, so its bar is theirs.
    assert '{ name: "Playlists", where: "Second tab: myFAM, under Playlists", mark: [33.3, 95.4],' in PAGE


def test_the_tour_shows_the_reorganized_screens():
    """§1001: the pictures and their callouts are of the app after the screen
    reorganization; nothing taken off it is still described."""
    assert "Pick up where you left off" not in PAGE and "category chips" not in PAGE.lower()
    daily = [m[1] for m in re.findall(BOX, _screen("DailyFAM"))]
    assert "Your playlists" in daily and "See all playlists" in daily
    assert "The top ten" in [m[1] for m in re.findall(BOX, _screen("Explore"))]
    assert "Markets" in [m[1] for m in re.findall(BOX, _screen("Playlists"))]


def test_the_cards_turn_every_six_seconds():
    assert "var HOME_STEP_MS = 2500, HOME_CARD_MS = 6000;" in PAGE
