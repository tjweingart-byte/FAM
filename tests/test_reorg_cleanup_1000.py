"""The screen reorganization, phase 4 (PROBLEMS.md §1000): what phases 1 and 3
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
