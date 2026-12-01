"""§730: a provider row's failure reasons are on their own wrapping line.

The admin table cuts every cell at 320px with an ellipsis, and "failed since
boot: HTTP 429 x6" sat after the long limit text, past the cut - the page
showed "6 (6 failed)" and hid why.
"""
from pathlib import Path

PAGE = (Path(__file__).resolve().parent.parent / "admin_ui"
        / "tracker.html").read_text(encoding="utf-8")


def test_reasons_get_a_wrapping_block():
    assert "'<div class=\"said\">' + said + '</div>'" in PAGE
    assert "td .said { white-space:normal;" in PAGE


def test_reasons_are_still_drawn():
    assert "failed since boot: " in PAGE
