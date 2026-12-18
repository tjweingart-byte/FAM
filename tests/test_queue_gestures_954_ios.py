"""PROBLEMS.md §954: the Queue behaves like Spotify's on the iPhone.

Nothing here compiles Swift (the iOS build workflow does); these pin the
decisions the owner's plan made, so a later change cannot quietly undo them:
the handle in place of the x, swipe left to take out (Undo kept), swipe right
to queue on vertical lists only, one gesture at a time, and the order set by
`queueEntryId`, never by index.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "ios" / "FAM" / "FAM"


def swift(name):
    return (ROOT / name).read_text()


def body(src, start):
    i = src.index(start)
    depth = 0
    for j in range(src.index("{", i), len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
    raise AssertionError(start)


def test_entries_are_keyed_by_their_own_id():
    now = swift("NowPlaying.swift")
    assert "struct QueueEntry: Identifiable, Equatable {\n    let id = UUID()" in now
    move = body(now, "func moveInQueue(")
    assert "firstIndex(where: { $0.id == id })" in move
    # A drop in its own slot changes nothing.
    assert "guard to != from else { return false }" in move
    remove = body(now, "func removeFromQueue(id: UUID)")
    assert "firstIndex(where: { $0.id == id })" in remove
    # Undo stays, as the x had it.
    assert '"Removed from Queue", action: "Undo"' in remove


def test_a_listener_pick_goes_ahead_of_a_play_all():
    now = swift("NowPlaying.swift")
    add = body(now, "func addToQueue(_ ep: Episode")
    assert "queue.insert(entry, at: manualEnd)" in add
    end = body(now, "private var manualEnd: Int")
    assert "categoryQueued.union(railQueued)" in end


def test_repeated_adds_keep_one_line():
    say = body(swift("NowPlaying.swift"), "func say(_ text: String")
    assert "up.text == text, up.action == action { t = up }" in say
    assert "toastRun == mine" in say


def test_the_handle_replaces_the_x():
    sheet = body(swift("Views/PlayerSheets.swift"), "struct QueueSheet: View")
    assert "\\u{00D7}" not in sheet
    assert "QueueHandleGlyph()" in sheet
    assert ".accessibilityLabel(\"Reorder\")" in sheet
    for action in ("Move up", "Move down", "Remove from queue"):
        assert f'.accessibilityAction(named: "{action}")' in sheet
    # Swiping out removes at once, before the row has finished leaving.
    out = body(sheet, "private func swipeOut(")
    assert "now.removeFromQueue(id: entry.id)" in out
    # The list stands still while a row moves.
    assert ".scrollDisabled(lock.busy)" in sheet


def test_swipe_numbers_are_the_plans():
    g = swift("Views/QueueGestures.swift")
    add = body(g, "static var addToQueue: SwipeSpec")
    assert "threshold: 105, maxTravel: 118" in add
    assert "armedColor: FAMColor.deeper" in add
    remove = body(g, "static var removeFromQueue: SwipeSpec")
    assert "threshold: 100, maxTravel: nil, flick: 800" in remove
    assert "armedColor: FAMColor.destructive" in remove
    decide = body(g, "private func decide(")
    assert "abs(dy) < 8 && abs(dx) < 12" in decide and "abs(dy) < 8, !fromEdge" in decide
    assert "lock.take(id)" in decide
    assert "static var edgeStrip: CGFloat { 20 }" in g


def test_swipe_to_queue_only_on_vertical_lists():
    assert ".swipeToQueue(" in swift("Views/CatalogView.swift")
    shelves = swift("Views/Shelves.swift")
    assert shelves.count(".swipeToQueue(") == 2      # Saved for Later, history
    # Never on a sideways shelf of tiles.
    assert ".swipeToQueue(" not in swift("Views/DailyView.swift")
    assert ".swipeToQueue(" not in swift("Views/Playlists.swift")


def test_a_queued_tile_offers_the_way_out():
    daily = swift("Views/DailyView.swift")
    assert 'row("Remove from Queue", Icons.trash)' in daily
    assert "queuedEntry(topicID: tile.id)" in daily


def test_review_a_swipe_waits_until_it_is_decided():
    """§954 review: the gesture's first sample comes at 12 pt in any
    direction; a slightly diagonal start must wait, not be refused."""
    g = (ROOT / "Views" / "QueueGestures.swift").read_text()
    decide = g.split("private func decide(", 1)[1].split("\n    }\n", 1)[0]
    assert "if abs(dy) < 8 && abs(dx) < 12 { return }" in decide
    assert decide.index("{ return }") < decide.index("phase = .refused")


def test_review_any_queue_change_ends_a_drag():
    sheet = (ROOT / "Views" / "PlayerSheets.swift").read_text()
    assert "if dragID != nil { cancelDrag(animated: false) }" in sheet


def test_review_the_catalogue_closes_after_its_queue():
    cat = (ROOT / "Views" / "CatalogView.swift").read_text()
    assert "closeAfterQueue = true" in cat
    assert "model.catalogReturn = true; dismiss() })" not in cat
