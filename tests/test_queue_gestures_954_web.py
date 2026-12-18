"""§954 on the web: the Queue moves by hand.

The gestures themselves are driven in the browser by the smoke run ("The
queue moves by hand"); these pin the numbers and the places they live.
"""
import pathlib
import re

HTML = (pathlib.Path(__file__).resolve().parent.parent / "static" / "index.html").read_text()


def test_the_plan_numbers():
    assert "add: { threshold: 105, cap: 118, flick: 0 }" in HTML
    assert "remove: { threshold: 100, cap: 0, flick: 800 }" in HTML


def test_a_handle_replaces_the_x():
    assert ".q-rm" not in HTML
    assert re.search(r"\.q-handle\s*\{[^}]*touch-action:\s*none", HTML)


def test_swipe_right_lives_on_the_three_vertical_lists_only():
    calls = re.findall(r'swipeSvRow\("(\w+):', HTML)
    assert sorted(calls) == ["cat", "hist", "saved"], calls


def test_a_listener_pick_goes_ahead_of_a_play_all():
    body = HTML.split("  function addToQueue(entry, how){", 1)[1].split("\n  }\n", 1)[0]
    assert "QUEUE.splice(queueManualEnd(), 0, entry)" in body


def test_undo_is_kept():
    body = HTML.split("  function removeFromQueue(q, how){", 1)[1].split("\n  }\n", 1)[0]
    assert "Undo" in body


def test_a_queued_tile_offers_remove():
    assert 'menuLabel("trash", "Remove from Queue")' in HTML


def test_review_a_redrawn_row_queues_nothing():
    """§954 review: a catalogue row redrawn by a search reply mid-swipe
    would name another episode by its place."""
    body = HTML.split("    function release(g){", 1)[1].split("\n    }\n", 1)[0]
    assert "if(!g.row.isConnected){ back(g, false); return; }" in body
    assert body.index("isConnected") < body.index("queueFromRow(g.row)")
