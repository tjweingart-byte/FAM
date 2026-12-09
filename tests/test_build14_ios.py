"""iOS build 14 (PROBLEMS.md §728): the audit of Main since build 13 (#347 -
#368). What the iPhone lacked, built here and pinned against the web:

* Made for you's labels and rows (§713): "Related to X", the filler's own
  words, and a followed topic's "More X" row (`shelves=1`);
* "Follow X?" from listening (§713), and a full list not asked again (§716);
* a watched topic with nothing new (§706, §716): not played, not counted,
  drawn as "Nothing new since ...";
* sign-up's behaviour from the motion packet (§723): a pasted reset code,
  "Passwords match", the identity card; eight suggestions (§704).

The score cards and stocks (§720), Explore's live rails (§726) and yourFAM's
Listening | Rankings (§727) have test files of their own.

The Swift is read, not compiled: `ios.yml` compiles it on a Mac."""

from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
IOS = ROOT / "ios" / "FAM" / "FAM"
HTML = (ROOT / "static" / "index.html").read_text()


def _swift(name: str) -> str:
    return (IOS / name).read_text()


def _func(source: str, signature: str, length: int = 1600) -> str:
    return source[source.index(signature):][:length]


# --- Made for you's labels and rows (§713) -------------------------------------

def test_a_card_says_related_to_or_the_fillers_words_after_because():
    api = _swift("API.swift")
    assert "let related: String" in api and "let filler: String" in api
    assert 'forKey: .related)) ?? ""' in api and 'forKey: .filler)) ?? ""' in api
    card = _swift("Views/DailyView.swift")
    because = _func(card, "private var becauseText: String", 400)
    # The web's order (`seedBecauseHTML`): why, else related, else filler.
    assert because.index("tile.why") < because.index("tile.related") < because.index("tile.filler")
    assert '"Because you follow " + tile.related' in because
    assert "Because you follow ' + escapeHtml(topic.related)" in HTML
    assert "Related to" not in because
    # Filler is said as filler: faint, not gold (`.seed-because.filler`) -
    # on DailyFAM's dark card since §831, so the card's own colours.
    assert "filler ? Self.cardText.opacity(0.62) : Self.cardGold" in card


def test_the_page_asks_for_the_followed_topics_rows_and_draws_them_as_the_web():
    api = _swift("API.swift")
    rails = _func(api, "func railsData()", 700)
    # Neither client asks for the rows since §734 ("Do not add new rails at
    # all ever"); an older server's row still draws as the web draws it.
    assert 'name: "shelves"' not in rails
    assert "shelves=1" not in HTML
    assert "let shelf: Bool?" in api
    daily = _swift("Views/DailyView.swift")
    # Empty: not a row (§716). No rail has a View more since §803.
    assert "model.rails.filter { !($0.isShelf && $0.topics.isEmpty) }" in daily
    assert "viewMore" not in daily
    assert "if(sec.shelf && !sec.topics.length) return" in HTML
    assert "fm-more" not in HTML


# --- "Follow X?" from listening (§713, §716) --------------------------------------

def test_the_page_may_ask_follow_x_from_listening():
    api = _swift("API.swift")
    assert "let followAsk: ListeningAsk?" in api
    model = _swift("AppModel.swift")
    assert "var plays: Int? = nil" in model
    load = _func(model, "func loadRails() async", 2400)
    assert load.index("noteListeningAsk(page.followAsk)") < load.index("paintFollowAsk()")
    note = _func(model, "func noteListeningAsk(", 900)
    # One question at a time, never a "Not now", never one already followed.
    assert "if state.ask != nil { return }" in note
    assert "found.topic.lowercased()" in note
    assert "topicsChosen?.contains" in note
    assert "noteListeningAsk(data.follow_ask)" in HTML
    card = _swift("Views/FollowParts.swift")
    assert 'Text("You have played ")' in card and 'Text(" on this")' in card
    assert "You have played <b>' + ask.plays + ' episodes</b> on this" in HTML


def test_a_full_list_is_not_asked_again():
    model = _swift("AppModel.swift")
    answer = _func(model, "func answerFollowAsk(", 2600)
    full = answer[answer.index("guard answer.following == true else {"):]
    full = full[:full.index("followFullLine")]
    assert "full.no = Array(((full.no ?? []) + [ask.topic.lowercased()]).suffix(50))" in full


# --- a watched topic with nothing new (§706, §716) --------------------------------

def test_a_quiet_topic_is_decoded_and_never_played():
    api = _swift("API.swift")
    assert "let quiet: Bool" in api and "let quietSince: Double" in api
    order = _func(api, "var playOrder: [Int] {", 500)
    assert "!items[$0].quiet" in order
    model = _swift("AppModel.swift")
    play = _func(model, "func playMix(_ mix: Mix", 1400)
    assert '"Nothing new on " + (item.title.isEmpty ? "this" : item.title) + " yet"' in play
    assert 'say("Nothing new on these topics yet")' in play
    assert "!mix.items[$0].quiet" in play
    assert 'toast("Nothing new on " + (m.items[i].title || "this") + " yet")' in HTML


def test_a_quiet_row_says_since_when_and_is_not_a_button():
    api = _swift("API.swift")
    line = _func(api, "var quietLine: String {", 900)
    for words in ("Nothing new yet", "Nothing new since earlier today",
                  "Nothing new since yesterday", '"EEEE"', '"MMMd"'):
        assert words in line, words
    rows = _swift("Views/Playlists.swift")
    assert "case quiet" in rows
    assert "state: item.quiet ? .quiet : .none" in rows
    quiet = _func(rows, "private var quietRow: some View", 1500)
    assert "onTapGesture" not in quiet and "Button" not in quiet
    # Counted out of the button and the card's line.
    page = _swift("Views/MixView.swift")
    assert "let playable = mix.playableCount" in page
    assert "$0.since != nil && !$0.quiet" in page
    assert 'if names.isEmpty && allQuiet { return "Nothing new yet" }' in rows


# --- sign-up (§723) and the Friends page (§704) ----------------------------------

def test_a_pasted_reset_code_keeps_its_six_digits():
    auth = _swift("Views/AuthView.swift")
    assert "typed.compactMap { $0.wholeNumberValue }" in auth and ".joined().prefix(6))" in auth
    assert 'input.value.replace(/\\D/g, "").slice(0, 6)' in HTML


def test_passwords_match_is_said_with_a_tick_and_never_the_opposite_early():
    door = _swift("Views/FrontDoor.swift")
    assert "!confirm.isEmpty && confirm == password && password.count >= 8" in door
    assert 'Text("Passwords match")' in door
    assert "b.value === a.value && a.value.length >= 8" in HTML


def test_the_identity_card_is_the_first_runs_alone():
    edit = _swift("Views/ProfileEdit.swift")
    assert "if !editing { idCard }" in edit
    card = _func(edit, "private var idCard: some View", 2400)
    assert 'Text("How friends will see you")' in card
    assert '"Your name"' in card
    assert ".frame(minHeight: 76)" in card
    assert "How friends will see you" in HTML


def test_eight_suggestions_at_most():
    find = _swift("FindFriends.swift")
    assert "static let rows = 8" in find
    assert "find.visible(people).prefix(Self.rows)" in find
    assert "var SUGGEST_ROWS = 8;" in HTML
