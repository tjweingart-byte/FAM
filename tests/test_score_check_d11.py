"""The score check audit (docs/SCORE_CHECK_PLAN.md, decision D11).

Appendix A's tables, as tests. Each was run on `Main` at 79ec30c before
anything changed, and every assertion below failed there. Rows a later
phase fixes are `xfail(strict=True)`: they flip, and fail loudly, the day
that phase makes them pass, so the marker is taken off with the work.

Boards as the appendix ran them: none; a final (Bills 24, Rams 17; Bills
4-1); a scheduled game with the same record line.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest

import live_facts as lf
import score_guard


RECORD = "The Buffalo Bills have won 4 and lost 1 in the regular season so far."


def _board(status, first):
    facts = lf.LiveFacts(domain="sports", source="balldontlie",
                         as_of=datetime.now(timezone.utc),
                         facts=[first, RECORD], status=status,
                         entity=lf.Entity(domain="sports", provider="balldontlie",
                                          id="nfl:game:1", label="Rams at Bills"))
    return lf.LiveLookup(domain="sports", outcome=lf.FACTS, facts=facts)


BOARDS = {
    "none": None,
    "final": _board(lf.FINAL, "Buffalo Bills beat Los Angeles Rams 24 to 17."),
    "scheduled": _board(lf.SCHEDULED, "Buffalo Bills play Los Angeles Rams on Sunday."),
}


def _guard(board="none", evidence=""):
    return score_guard.ScoreGuard(NS(brief=NS(live_domain="sports"),
                                     live=BOARDS[board], evidence=evidence))


def _mend(sentence, board="none"):
    return _guard(board).mend(sentence)


# --------------------------------------------------------------------------
# What a listener would hear as a broken sentence. Independent of the code's
# own test of what is left (S1.1), so the two cannot agree by construction.
# --------------------------------------------------------------------------
_BROKEN = (
    r",\s*,",                                       # "The Knicks,, host"
    r",\s*[.!?;:]",                                 # "the Hawks, ."
    r"\b(?:are|is|was|were)\s+(?:and|but|or)\b",    # "The Chiefs are and hold"
    r"\b(?:are|is|was|were)\s*[,.!?]",              # "The Chiefs are."
    r"\b(?:it|at|to|in|into|of|by|the|a|an|and)\s*[,.!?;:]",  # "that made it."
    r"\bcome in\s*,",                               # "The Bills come in, the Rams."
    r"\b(?:badly|him|struggled)\s+of\b",            # "struggled badly of the season"
)


def _whole(text: str) -> bool:
    return not any(re.search(p, text, re.I) for p in _BROKEN)


# --------------------------------------------------------------------------
# A.1 - twenty-six sentences that claim nothing about the scoreboard's game,
# with what the guard did to them at 79ec30c: (none, final, scheduled).
# --------------------------------------------------------------------------
A1 = [
    ("He will miss two to three games with a hamstring strain.", "A", "A", "A"),
    ("The 6-8 forward is averaging twenty-four points a game.", "A", "A", "A"),
    ("The Chiefs are 9-4 and hold the top seed in the conference.", "A", "A", "A"),
    ("The Knicks, 18-7, host the Hawks, 12-13, on Friday.", "A", "A", "A"),
    ("The Bengals struggled badly in the first half of the season.", "A", "ok", "A"),
    ("Buffalo took him in the second round of the draft in April.", "A", "ok", "A"),
    ("They have not won a first round series since the move.", "R", "ok", "R"),
    ("Josh Allen leads the MVP race with three weeks to play.", "R", "R", "R"),
    ("Verstappen leads the championship by twelve points.", "R", "R", "R"),
    ("The Lakers are up to fourth in the conference standings.", "R", "R", "R"),
    ("Golden State and Phoenix are tied for eighth place.", "R", "R", "R"),
    ("The Rams are down to their third-string left tackle.", "R", "R", "R"),
    ("The Bills play in front of a home crowd for the first time in a month.",
     "R", "R", "R"),
    ("Boston leads the series three games to one.", "ok", "ok", "ok"),
    ("The series is level at 2-2 heading back to Denver.", "R", "R", "R"),
    ("Sinner dropped the second set before closing it out.", "R", "ok", "R"),
    ("She shot a 66 in the third round to move into contention.", "A", "ok", "A"),
    ("Buffalo's defense has allowed ten to fourteen points in each of its wins.",
     "R", "R", "R"),
    ("Buffalo opened as a three to four point favorite.", "R", "R", "R"),
    ("Kansas City beat Denver 27-20 on Thursday to stay on top of the division.",
     "A", "A", "A"),
    ("Arsenal won 2-1 at Anfield on Saturday.", "A", "A", "A"),
    ("The Celtics won that series in five games last spring.", "ok", "ok", "ok"),
    ("Allen has thrown eleven touchdown passes in the fourth quarter this year.",
     "A", "ok", "A"),
    ("The Rams score more in the second half than any team in football.",
     "A", "ok", "A"),
    ("He signed a four-year extension worth one hundred twenty million dollars.",
     "ok", "ok", "ok"),
    ("Buffalo plays three of its last four on the road.", "ok", "ok", "ok"),
]

#: F2's sentences: what the repair at 79ec30c spoke, which is not a sentence.
F2 = [
    ("The Chiefs are 9-4 and hold the top seed in the conference.", "none"),
    ("The Knicks, 18-7, host the Hawks, 12-13, on Friday.", "none"),
    ("The Bengals struggled badly in the first half of the season.", "none"),
    ("Buffalo took him in the second round of the draft in April.", "none"),
    ("He threw a 12-yard pass to Khalil Shakir that made it 21-10.", "none"),
    ("The Bills come in 4-1, the Rams 3-2.", "final"),
]

#: F1's thirteen: read as a score, a period or who is ahead, and none is.
F1 = [
    "He will miss two to three games with a hamstring strain.",
    "The 6-8 forward is averaging twenty-four points a game.",
    "Buffalo opened as a three to four point favorite.",
    "Josh Allen leads the MVP race with three weeks to play.",
    "Verstappen leads the championship by twelve points.",
    "The Lakers are up to fourth in the conference standings.",
    "Golden State and Phoenix are tied for eighth place.",
    "The Rams are down to their third-string left tackle.",
    "The Bills play in front of a home crowd for the first time in a month.",
    "The Bengals struggled badly in the first half of the season.",
    "Buffalo took him in the second round of the draft in April.",
    "Sinner dropped the second set before closing it out.",
    "The series is level at 2-2 heading back to Denver.",
]

#: A.3 / F3: wrong claims about the scoreboard's own game (Bills 24, Rams
#: 17), each spoken at 79ec30c, with its right-way-round twin.
F3 = [
    ("The final was Rams 27, Bills 20.", "The final was Bills 24, Rams 17."),
    ("Los Angeles scored 31 points and Buffalo managed 10.",
     "Buffalo scored 24 points and Los Angeles managed 17."),
    ("Buffalo was held to ten points, the Rams put up thirty-one.",
     "The Rams were held to seventeen points, Buffalo put up twenty-four."),
    ("It ended thirty-one, ten.", "It ended twenty-four, seventeen."),
    ("The Rams came away with the win in Buffalo.",
     "The Bills came away with the win at home."),
]


# --- S1.1: a repair is whole or it is not made -----------------------------

@pytest.mark.parametrize("sentence,board", F2)
def test_f2_a_repair_is_a_sentence_or_nothing(sentence, board):
    said = _mend(sentence, board)
    # Left alone is right too since S1.2: "of the season" is not a period.
    assert said in ("", sentence) or _whole(said), said


@pytest.mark.parametrize("sentence", [row[0] for row in A1])
@pytest.mark.parametrize("board", list(BOARDS))
def test_every_alteration_of_appendix_a_is_a_sentence(sentence, board):
    said = _mend(sentence, board)
    assert said in ("", sentence) or _whole(said), said


def test_a_repair_keeps_the_score_the_scoreboard_vouches_for():
    # 4-1 is the Bills' record on the board; 3-2 is not. Only 3-2 goes.
    said = _mend("The Bills, 4-1, host the Rams, 3-2, on Sunday.", "final")
    assert said == "The Bills, 4-1, host the Rams on Sunday."


def test_a_score_set_off_by_commas_after_a_team_is_cut_cleanly():
    assert (_mend("The Knicks, 18-7, host the Hawks, 12-13, on Friday.")
            == "The Knicks host the Hawks on Friday.")


def test_a_score_after_a_result_word_is_still_cut():
    # §903's own case, and its shape with the score straight after the verb.
    assert _mend("Arsenal won 2-1 at Anfield on Saturday.") == \
        "Arsenal won at Anfield on Saturday."
    assert _mend("Kansas City beat Denver 27-20 on Thursday to stay on top "
                 "of the division.") == \
        "Kansas City beat Denver on Thursday to stay on top of the division."


def test_a_score_used_as_a_label_before_a_team_is_cut_cleanly():
    assert _mend("Buffalo hosts the 3-2 Dolphins on Sunday afternoon.") == \
        "Buffalo hosts the Dolphins on Sunday afternoon."


@pytest.mark.parametrize("sentence", [
    "The Chiefs are 9-4 and hold the top seed in the conference.",
    "He threw a 12-yard pass to Khalil Shakir that made it 21-10.",
    "The Bills come in 4-1 and the Rams 3-2 for Sunday night.",
    "They were tied at 14-14 before Allen found Shakir.",
])
def test_a_score_anywhere_else_is_not_repaired(sentence):
    assert _mend(sentence) == ""


@pytest.mark.parametrize("sentence", [
    "The Bengals struggled badly in the first half of the season.",
    "Buffalo took him in the second round of the draft in April.",
])
def test_a_period_phrase_the_next_words_belong_to_is_not_cut(sentence):
    assert _mend(sentence) in ("", sentence)


# --- S1.2: three patterns stop matching what they are not ------------------

def _f1_cases():
    for board in ("none", "final"):
        for sentence in F1:
            # A period with no scoreboard and no reporting that the match
            # is over: held, as §883 pins and the owner kept, 12.16 (PROBLEMS.md
            # §935). S2.2 frees it when reporting says it finished.
            if board == "none" and sentence.startswith("Sinner"):
                continue
            else:
                yield pytest.param(sentence, board)


@pytest.mark.parametrize("sentence,board", list(_f1_cases()))
def test_f1_is_left_alone(sentence, board):
    assert _mend(sentence, board) == sentence


# --- S3: the promise, for the scoreboard's own game ------------------------

@pytest.mark.parametrize("wrong", [w for w, _ in F3])
def test_f3_a_wrong_claim_about_the_scoreboards_game_is_held(wrong):
    assert _guard("final").why_not(wrong)


@pytest.mark.parametrize("right", [r for _, r in F3])
def test_f3_the_right_way_round_is_spoken(right):
    assert _guard("final").why_not(right) == ""


# --- S0.1: every decision is kept -----------------------------------------

import dataclasses  # noqa: E402
import json  # noqa: E402
import importlib.util  # noqa: E402
from pathlib import Path  # noqa: E402

import episode_quality  # noqa: E402
import pipeline_errors  # noqa: E402
import script_generator as sg  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def test_each_decision_is_recorded_with_its_class_board_and_league():
    g = _guard("final")
    assert g.mend("Arsenal won 2-1 at Anfield on Saturday.") == \
        "Arsenal won at Anfield on Saturday."
    assert g.mend("The Rams lead the Bills right now in Buffalo.") == ""
    altered, removed = g.decisions
    assert altered == {
        "reason": "score", "why": "score 2-1 is not on the scoreboard",
        "sentence": "Arsenal won 2-1 at Anfield on Saturday.", "outcome": "altered",
        "became": "Arsenal won at Anfield on Saturday.", "board": "facts",
        "owned": True,
        "status": "final", "league": "nfl"}
    assert removed["reason"] == "who is ahead" and removed["outcome"] == "removed"
    assert removed["became"] == ""
    assert g.counts() == {"removed": 1, "altered": 1}


def test_with_no_scoreboard_the_board_is_none():
    g = _guard("none")
    g.mend("The Chiefs are 9-4 and hold the top seed in the conference.")
    assert g.decisions[0]["board"] == "none" and g.decisions[0]["league"] == ""
    assert g.decisions[0]["status"] == "unknown"


@pytest.mark.parametrize("why,cls", [
    ("score 2-3 is not on the scoreboard (there is no scoreboard)", "score"),
    ("names a period (half) of a game the scoreboard says is unknown", "period"),
    ("says it is the quarter 2 but the scoreboard says otherwise", "period"),
    ("names the current period; the scoreboard does not", "period"),
    ("says the game is under way; the scoreboard says final", "under way"),
    ("states tonight's result; the scoreboard says unknown", "result"),
    ("says the losing side won; the scoreboard says they lost", "result"),
    ("says who is ahead; the scoreboard says final", "who is ahead"),
    ("says the game is level; the scoreboard says it is not", "level"),
    ("says the trailing side leads; the scoreboard says they trail", "who is ahead"),
    ("says a side led for a long stretch; the scoreboard says it led at the "
     "end of no part of the game", "led long"),
    ("calls a part of the game a period; this league plays quarters", "part word"),
])
def test_every_reason_the_guard_gives_has_a_class(why, cls):
    assert score_guard.reason_class(why) == cls


@pytest.fixture
def _errors(monkeypatch):
    monkeypatch.setattr(pipeline_errors, "FLUSH_SECONDS", 10 ** 9)
    pipeline_errors._PENDING.clear()
    yield pipeline_errors._PENDING
    pipeline_errors._PENDING.clear()


def _read(text):
    plan = sg.plan_episode("how the Bills game went", 1.5, search=False)
    plan = dataclasses.replace(plan, brief=NS(live_domain="sports", title="",
                                              structure=""))
    notes = sg.ScriptNotes()
    reader = sg._ScriptReader(plan, notes)
    out = reader.feed(text) + reader.finish()
    return [str(getattr(s, "sentence", s)) for s in out], notes


def test_the_notes_and_the_notice_carry_the_counts(_errors):
    said, notes = _read(
        "Arsenal won 2-1 at Anfield on Saturday afternoon. "
        "The Chiefs are 9-4 and hold the top seed in the conference. "
        "Josh Allen threw for three hundred yards in the win.")
    assert "Arsenal won at Anfield on Saturday afternoon." in said
    assert [d["outcome"] for d in notes.score_check] == ["altered", "removed"]
    rows = [r for r in _errors if r["kind"].startswith("score check")]
    assert len(rows) == 1
    assert rows[0]["kind"] == "score check removed 1 sentence"
    assert rows[0]["detail"].startswith("removed 1, altered 1. First: ")


def test_an_episode_the_check_only_altered_still_raises_a_notice(_errors):
    _said, notes = _read("Arsenal won 2-1 at Anfield on Saturday afternoon. "
                         "Josh Allen threw for three hundred yards in the win.")
    rows = [r for r in _errors if r["kind"].startswith("score check")]
    assert [r["kind"] for r in rows] == ["score check altered 1 sentence"]
    assert rows[0]["detail"].startswith("removed 0, altered 1")


def test_the_quality_row_keeps_every_decision(tmp_path, monkeypatch):
    store = episode_quality.QualityStore(str(tmp_path / "q.db"))
    monkeypatch.setattr(episode_quality, "store", lambda: store)
    monkeypatch.setattr(episode_quality, "_grade_soon", lambda *a, **k: None)
    notes = sg.ScriptNotes()
    notes.score_check = ({"reason": "score", "why": "w", "sentence": "s",
                          "outcome": "removed", "became": "", "board": "none",
                          "status": "unknown", "league": ""},)
    episode_quality.note("k", 1, "q", 2, "search", ["One sentence here."], notes)
    row = store._rows("SELECT measures FROM episodes")[0]
    assert json.loads(row["measures"])["score_check"] == list(notes.score_check)


# --- S0.2: the report -------------------------------------------------------

def _report_tool():
    spec = importlib.util.spec_from_file_location(
        "score_check_report", ROOT / "tools" / "score_check_report.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_report_counts_by_class_board_league_and_surface():
    tool = _report_tool()

    def d(reason, outcome, board, league=""):
        return {"reason": reason, "why": reason, "sentence": f"{reason} said",
                "outcome": outcome, "became": "", "board": board, "league": league}
    rows = [
        {"at": 2, "key": "a", "sourced": 1, "query": "bills", "origin": "search",
         "measures": json.dumps({"score_check": [
             d("score", "altered", "facts", "nfl"), d("period", "removed", "timeout")]})},
        {"at": 1, "key": "b", "sourced": 1, "query": "epl", "origin": "myfam",
         "measures": json.dumps({"score_check": [d("who is ahead", "removed", "none")]})},
        {"at": 3, "key": "c", "sourced": 1, "query": "x", "origin": "search",
         "measures": "{}"},
    ]
    rep = tool.summarize(rows, days=14, recent=2)
    assert rep["episodes"] == 3 and rep["episodes_touched"] == 2
    assert rep["decisions"] == 3
    assert rep["by"]["board"] == {"facts": 1, "failed": 1, "none": 1}
    assert rep["by"]["surface"] == {"search": 2, "myfam": 1}
    assert rep["by"]["league"] == {"nfl": 1, "-": 2}
    assert rep["by"]["outcome"] == {"removed": 2, "altered": 1}
    assert rep["per_episode"] == {1: 1, 2: 1}
    assert [s["query"] for s in rep["recent"]] == ["bills", "bills"]


def test_the_report_reads_and_never_writes():
    text = (ROOT / "tools" / "score_check_report.py").read_text()
    assert "SELECT" in text
    for verb in ("INSERT", "UPDATE", "DELETE", ".record(", "anthropic"):
        assert verb not in text


def test_the_report_lists_every_past_notice_for_labelling():
    tool = _report_tool()
    rows = [{"at": 1, "kind": "score check removed 2 sentences", "query": "bills",
             "detail": "score 3-4 is not on the scoreboard: Buffalo opened as..."},
            {"at": 2, "kind": "figure check removed 1 sentence", "query": "nvda",
             "detail": "x"},
            {"at": 3, "kind": "score check altered 1 sentence", "query": "epl",
             "detail": "removed 0, altered 1"}]
    assert [n["query"] for n in tool.notices(rows)] == ["epl", "bills"]


# --- S1.2: what is still held after the narrowing --------------------------

@pytest.mark.parametrize("sentence", [
    "The Bills lead 21-14 right now.",                 # a score, now
    "Toronto beat Boston 6-4 on Tuesday night.",       # hockey, not a set
    "The game is tied at the half.",                   # a game, level
    "The Bills are tied with the Rams.",               # a side tied with one
    "Buffalo is up by a touchdown in the third quarter.",
    "The Rams are in front late in this game.",
    "Allen and the Bills lead the Rams in this one.",
    "It is the second half of the game now.",
])
def test_with_no_scoreboard_a_real_claim_is_still_held(sentence):
    assert _guard("none").why_not(sentence)


@pytest.mark.parametrize("sentence,score", [
    ("He will miss two to three games.", []),
    ("The 6-8 forward scored.", []),
    ("A 6-5 tight end caught it.", []),
    ("Buffalo opened as a three to four point favorite.", []),
    ("Boston took a 3-1 series lead.", []),
    ("Sinner won 6-4, 7-6 in straight sets.", []),
    ("Toronto won 6-4.", [(6, 4)]),
    ("That gave the Jazz a 120-119 win.", [(120, 119)]),
])
def test_what_scores_in_reads_as_a_score(sentence, score):
    assert score_guard.scores_in(sentence) == score


# --- S1.3: whose sentence is it --------------------------------------------

LIVE = _board(lf.IN_PROGRESS, "Buffalo Bills lead Los Angeles Rams 14 to 7.")
LIVE.facts.facts.insert(1, "They are in Second Quarter.")
BOARDS["live"] = LIVE


def _league_board():
    facts = lf.LiveFacts(
        domain="sports", source="balldontlie", as_of=datetime.now(timezone.utc),
        facts=["Buffalo Bills beat Los Angeles Rams 24 to 17 on Sunday.",
               "Kansas City Chiefs beat Denver Broncos 27 to 20 on Thursday."],
        status=lf.FINAL, entity=lf.Entity(domain="sports", provider="balldontlie",
                                          id="nfl:league", label="NFL"))
    return lf.LiveLookup(domain="sports", outcome=lf.FACTS, facts=facts)


@pytest.mark.parametrize("sentence,owned", [
    ("The Bills beat the Rams on Sunday.", True),          # names a side
    ("Buffalo was the better team.", True),                # a side's city
    ("Los Angeles struggled to run the ball.", True),
    ("Josh Allen threw three touchdowns.", True),          # no team: this game
    ("It was decided tonight.", True),                     # tonight
    ("The Chiefs scored twice in the fourth quarter.", False),
    ("The Red Sox and Blue Jays meet next week.", False),
])
def test_on_a_game_board_a_sentence_is_its_own_unless_it_names_another_team(
        sentence, owned):
    assert _guard("final").owns(sentence) is owned


def test_on_a_league_board_only_a_named_side_is_its_own():
    g = score_guard.ScoreGuard(NS(brief=NS(live_domain="sports"),
                                  live=_league_board(), evidence=""))
    assert g.owns("The Chiefs held on in Denver.")
    assert g.owns("Buffalo won at home.")
    assert not g.owns("Josh Allen threw three touchdowns.")
    assert not g.owns("The Jets lost again.")


def test_with_no_scoreboard_no_sentence_is_its_own():
    assert not _guard("none").owns("The Bills beat the Rams tonight.")


@pytest.mark.parametrize("sentence", [
    # The board says the second quarter - of the Bills' game, not this one.
    "The Chiefs are in the second quarter now.",
    "The Chiefs lead the Raiders right now.",
    "The Chiefs and Raiders are under way in Las Vegas.",
])
def test_another_games_live_state_is_never_vouched_for_by_this_board(sentence):
    assert _guard("live").why_not(sentence)


def test_another_games_period_is_held_though_this_game_is_final():
    # Spoken before S1.3: a final board made any period "history".
    assert _guard("final").why_not("The Chiefs scored twice in the fourth quarter.")
    assert _guard("final").why_not(
        "Allen threw two touchdowns in the fourth quarter.") == ""


def test_the_scoreboards_own_live_state_is_still_judged_by_it():
    g = _guard("live")
    assert g.why_not("Buffalo leads in the second quarter right now.") == ""
    assert g.why_not("The Rams lead in the second quarter right now.")
    assert g.why_not("The Bills are in the third quarter now.")


def test_f4_the_recap_keeps_its_standings_and_the_news_its_lines():
    recap = _guard("final")
    assert recap.mend("The Bills are tied for the best record in the conference.") \
        == "The Bills are tied for the best record in the conference."
    # The Dolphins' record is S2's: with no evidence it is cut, cleanly.
    assert recap.mend("Buffalo hosts the 3-2 Dolphins next Sunday afternoon.") == \
        "Buffalo hosts the Dolphins next Sunday afternoon."
    news = _guard("none")
    for line in ("Josh Allen leads the MVP race with three weeks to play.",
                 "He will miss two to three games with a hamstring strain.",
                 "Golden State and Phoenix are tied for eighth place.",
                 "The Lakers are up to fourth in the conference standings."):
        assert news.mend(line) == line


# --- S2: reporting owns the rest (SD1, SD2, SD5 as recommended, 12.16) -----

import research  # noqa: E402


def _src(n, text, date="2026-12-14", grade=None, title=None):
    grade = grade or research.TIER_LABELS["established"]
    stamp = f"{date} (two days ago)" if date else "unknown (date unknown)"
    return (f"SOURCE {n}\nTitle: {title or f'Report {n}'}\nPublished: {stamp}\n"
            f"Source type: {grade}\nKey evidence:\n{text}\n\n")


def _g(board="none", evidence="", query=""):
    return score_guard.ScoreGuard(NS(brief=NS(live_domain="sports", subject=""),
                                     live=BOARDS[board], evidence=evidence,
                                     query=query))


CHIEFS = _src(1, "The Kansas City Chiefs are 9-4 after beating Denver on Thursday.")
SUNDAY = _src(2, "The New York Jets (5-8) visit the Miami Dolphins (3-2) on Sunday.")


@pytest.mark.parametrize("board", ["none", "final"])
def test_s21_a_record_the_evidence_states_for_the_team_is_said(board):
    g = _g(board, CHIEFS + SUNDAY)
    assert g.why_not("The Chiefs are 9-4 and hold the top seed.") == ""
    assert g.why_not("The Chiefs are 10-3 and hold the top seed.")


@pytest.mark.parametrize("board", ["none", "final"])
def test_s21_the_dolphins_record_never_vouches_for_the_jets(board):
    g = _g(board, SUNDAY)
    # On a Bills board too: the 3-2 is the Dolphins', not the Bills' game.
    assert g.why_not("Buffalo hosts the 3-2 Dolphins next week.") == ""
    assert g.why_not("The 3-2 Jets have lost three straight.")
    assert g.why_not("The Jets are 5-8 and out of the race.") == ""


def test_s21_never_from_an_undated_source_or_a_reference():
    undated = _src(1, "The Kansas City Chiefs are 9-4.", date="")
    encyclopedia = _src(2, "The Kansas City Chiefs are 9-4.",
                        grade=research.TIER_LABELS["reference"])
    archive = _src(3, "The Kansas City Chiefs are 9-4.",
                   grade=research.TIER_LABELS["archive"])
    for evidence in (undated, encyclopedia, archive):
        assert _g("none", evidence).why_not("The Chiefs are 9-4 this season.")


def test_s21_another_games_result_takes_one_dated_source():
    ev = _src(1, "Kansas City beat Denver 27-20 on Thursday night.")
    g = _g("none", ev, query="how did the Bills do against the Rams")
    said = "Kansas City beat Denver 27-20 on Thursday to stay on top."
    assert g.why_not(said) == ""
    assert g.mend(said) == said


def test_s21_the_nights_own_final_with_no_scoreboard_takes_one_report():
    # The owner, 12.16 (§943): no agreeing reports needed, the question's
    # own game included. A scoreboard that answered still overrules.
    one = _src(1, "Buffalo beat Los Angeles 24-17 on Sunday.",
               grade=research.TIER_LABELS["primary"])
    g = _g("none", one, query="how did the Bills do against the Rams")
    assert g.why_not("The Bills beat the Rams 24-17 on Sunday.") == ""
    assert g.why_not("The Bills beat the Rams 27-17 on Sunday.")
    assert g.why_not("The Bills lead the Rams 24-17 right now.")
    assert _g("final", one, query="how did the Bills do against the Rams").why_not(
        "The Bills beat the Rams 27-17 on Sunday.")
    two = one + _src(2, "The Bills beat the Rams 24-17 at home.",
                     grade=research.TIER_LABELS["primary"])
    assert _g("none", two, query="bills rams").why_not(
        "The Bills beat the Rams 24-17 on Sunday.") == ""


def test_s23_a_score_inside_the_final_game_from_reporting():
    ev = _src(1, "Buffalo led 10-7 at the half before pulling away.")
    g = _g("final", ev)
    assert g.why_not("Buffalo led 10-7 at the half.") == ""
    assert _g("final").why_not("Buffalo led 10-7 at the half.")
    # Never the result: that is the scoreboard's alone.
    rams = _src(2, "The Rams beat the Bills 27-20 in their last meeting.")
    assert _g("final", rams).why_not("The Rams beat the Bills 27-20.")


def test_s23_never_while_the_game_is_on():
    ev = _src(1, "Buffalo led 10-7 at the half.")
    assert _g("live", ev).why_not("Buffalo led 10-7 at the half.")


YANKEES = _src(1, "The Yankees beat the Red Sox 5-3 on Tuesday night.")


def test_s22_a_period_of_a_game_reporting_says_is_over_is_told():
    sentence = "The Yankees scored twice in the top of the ninth."
    assert _g("none", YANKEES).why_not(sentence) == ""
    assert _g("none").why_not(sentence)                  # §883's case, held
    sinner = _src(2, "Jannik Sinner beat Carlos Alcaraz to win the final.")
    assert _g("none", sinner).mend(F1[11]) == F1[11]     # F1's Sinner


def test_s22_a_live_state_is_never_taken_from_reporting():
    for sentence in ("The Yankees are in the top of the ninth now.",
                     "The Yankees lead the Red Sox right now.",
                     "The Yankees and Red Sox are under way."):
        assert _g("none", YANKEES).why_not(sentence)


def test_s22_a_preview_says_nothing_is_over():
    preview = _src(1, "The Yankees host the Red Sox on Tuesday night.")
    assert _g("none", preview).why_not(
        "The Yankees scored twice in the top of the ninth.")


# --- S3: what S3.1 and S3.2 must not hold ----------------------------------

@pytest.mark.parametrize("wrong", [w for w, _ in F3])
def test_f3_a_wrong_claim_is_removed_whole_not_mended(wrong):
    # A side's number cannot be cut out and leave a true sentence.
    assert _mend(wrong, "final") == ""


@pytest.mark.parametrize("sentence", [
    "The Rams won the toss and deferred.",
    "Buffalo lost the turnover battle but won the game.",
    "LeBron scored 30 points and Davis added 20 as the Bills beat the Rams.",
    "The Rams, who lost to Buffalo, now head to Seattle.",
    "Matthew Stafford threw for 280 yards and two touchdowns, but the Rams lost.",
    "Buffalo has now won five straight.",
    "Buffalo won its fifth straight game.",
    "The Rams needed a win.",
    "Buffalo beat the blitz all night.",
    "Josh Allen ran for 2 scores and Buffalo won 24 to 17.",
    "The Bills improved to 10 and 3 with the win.",
    "Buffalo moved to 9 and 4, Los Angeles fell to 6 and 7.",
    "The Rams were beaten by Buffalo.",
    "The Bills defeated the Rams on Sunday night.",
    "James Cook ran 21 times for 110 yards.",
    "Buffalo won by seven.",
    "The Rams scored 17 and Buffalo 24.",
    "Buffalo's defense, ranked No. 3, allowed 17.",
    "Buffalo's win over the Rams was their fifth straight.",
])
def test_s3_true_sentences_about_the_final_are_spoken(sentence):
    assert _guard("final").why_not(sentence) == ""


@pytest.mark.parametrize("sentence", [
    "The Rams defeated the Bills on Sunday night.",
    "The Rams outlasted Buffalo in overtime.",
    "Buffalo were beaten by the Rams.",
    "It was a Rams win.",
    "Buffalo's loss leaves them at 9 and 4.",
    "The Rams scored 24 and Buffalo 17.",
    "Buffalo prevailed, but only after the Rams survived a late scare and won it.",
])
def test_s3_the_wrong_winner_or_score_is_held_wherever_it_is_said(sentence):
    assert _guard("final").why_not(sentence)


def test_s3_a_live_board_checks_each_sides_number():
    g = _guard("live")
    assert g.why_not("Buffalo has 14 and the Rams 7.") == ""
    assert g.why_not("The Rams scored 17 and Buffalo 24.")


def test_s3_another_games_numbers_are_not_this_boards():
    # The Chiefs are not on the board: S1.3 says whose sentence it is.
    assert _guard("final").why_not(
        "The Chiefs scored 31 and the Raiders managed 10 in the late game.") == \
        _guard("none").why_not(
        "The Chiefs scored 31 and the Raiders managed 10 in the late game.")


# --- S3.3: the writer is handed the sentence -------------------------------

def test_s3_3_a_final_hands_the_writer_the_result_and_its_pairs():
    block = BOARDS["final"].facts.as_prompt_block()
    assert ("Say the result in these words: Buffalo Bills beat Los Angeles "
            "Rams twenty-four to seventeen.") in block
    assert "you may give are these: 24-17 " in block


def test_s3_3_only_a_final_is_handed_a_result():
    for board in ("live", "scheduled"):
        assert "Say the result" not in BOARDS[board].facts.as_prompt_block()


def test_s3_3_a_basketball_score_is_said_whole():
    assert lf._say_number(117) == "one hundred seventeen"
    assert lf._say_number(100) == "one hundred"
    assert lf._say_number(40) == "forty"
    assert lf._say_number(0) == "zero"


# --- S4: what the writer is told with no scoreboard ------------------------

_DECIDED = _src(1, "Kansas City beat Denver 27-20 on Sunday to stay on top of "
                   "the division.")


def _no_board_plan(query, subject="", evidence=_DECIDED, outcome=lf.NOT_CONFIGURED):
    import dataclasses
    import episode_intelligence as ei
    from script_generator import plan_episode
    brief = ei.Brief(query=query, search_query=query, subject=subject,
                     intent="recap", live_domain="sports")
    return dataclasses.replace(plan_episode(query, 3), brief=brief,
                               evidence=evidence,
                               live=lf.LiveLookup("sports", outcome))


@pytest.mark.parametrize("outcome", [o for o in lf.OUTCOMES if o != lf.FACTS])
def test_s4_1_the_block_never_asks_for_a_sentence_about_what_fam_has(outcome):
    for finished in (False, True):
        block = " ".join(lf.LiveLookup("sports", outcome).as_prompt_block(
            finished=finished).split())
        assert "not something we have" not in block
        assert "say plainly" not in block
        assert "leave the rest out" in block or "may be told" in block


def test_s4_2_a_decided_game_may_be_told_as_that_days_result():
    plan = _no_board_plan("how did the chiefs do against denver")
    assert score_guard.reported_finished(plan)
    from script_generator import build_prompt
    prompt = " ".join(build_prompt(plan).split())
    assert "its result may be told from that reporting" in prompt
    assert "Do not state a result" not in prompt
    # A current state never.
    assert "No current state from an article, either." in prompt


@pytest.mark.parametrize("query,evidence", [
    ("chiefs game tonight", _DECIDED),                  # said as now
    ("chiefs score right now", _DECIDED),
    ("how did the chiefs do against denver", ""),       # nothing reported
    ("how did the chiefs do against denver",            # undated
     _DECIDED.replace("Published: 2026-12-14", "Published: unknown")),
    ("how did the chiefs do against denver",            # in progress
     _src(1, "Kansas City lead Denver 17-10 in the third quarter.")),
    ("how did the bills do",  _DECIDED),                # another team's game
])
def test_s4_2_anything_else_keeps_the_strict_block(query, evidence):
    plan = _no_board_plan(query, evidence=evidence)
    assert not score_guard.reported_finished(plan)
    block = plan.live.as_prompt_block(finished=score_guard.reported_finished(plan))
    assert "Do not state a result" in " ".join(block.split())


def test_s4_2_a_scoreboard_that_answered_owns_the_game():
    plan = _no_board_plan("how did the chiefs do against denver")
    import dataclasses
    plan = dataclasses.replace(plan, live=BOARDS["final"])
    assert not score_guard.reported_finished(plan)


def test_s4_3_the_writer_is_told_what_will_be_held_in_one_line():
    line = ("A score is said only for a team the reporting below gives it "
            "for; any other is removed before it is spoken.")
    assert line in lf.LiveLookup("sports", lf.TIMEOUT).as_prompt_block()
    assert line not in lf.LiveLookup("markets", lf.TIMEOUT).as_prompt_block()


# --- S5's paid run (§938): five patterns that held true sentences -----------

def _s5_board(status, first, eid, label):
    facts = lf.LiveFacts(domain="sports", source="balldontlie",
                         as_of=datetime.now(timezone.utc), facts=[first],
                         status=status,
                         entity=lf.Entity(domain="sports", provider="balldontlie",
                                          id=eid, label=label))
    return lf.LiveLookup(domain="sports", outcome=lf.FACTS, facts=facts)


def _s5_guard(live):
    return score_guard.ScoreGuard(NS(brief=NS(live_domain="sports", subject=""),
                                     live=live, evidence="", query=""))


_CELTICS = _s5_board(lf.SCHEDULED, "Boston Celtics and Washington Wizards have not "
                     "started yet.", "nba:game:9", "Washington Wizards at Boston Celtics")
_UCL = _s5_board(lf.FINAL, "The UEFA Champions League's latest results, from its "
                 "scoreboard.", "ucl:league", "UEFA Champions League")
_NONE = lf.LiveLookup(domain="sports", outcome=lf.NO_ENTITY)


@pytest.mark.parametrize("live,sentence", [
    (_NONE, "Their lead is the only thing about this table that looks settled."),
    (_CELTICS, "The Celtics won by thirty-one on Monday, so tonight is a second "
               "meeting in four days."),
    (_NONE, "Those results open a postseason that runs into January, and the "
            "College Football Playoff's first round is now set."),
    (_NONE, "The College Football Playoff's first round opens Friday night, when "
            "Indiana plays at BYU."),
    (_NONE, "Saturday's three games are Iowa at Tennessee at noon, Boise State at "
            "Texas at three-thirty, and Texas Tech at Miami at seven-thirty."),
    (_UCL, "Liverpool lost at home to Porto after surrendering a lead, and dropped "
           "to seventh, a point behind Dortmund."),
])
def test_s5_the_paid_runs_true_sentences_are_spoken(live, sentence):
    assert _s5_guard(live).why_not(sentence) == ""


@pytest.mark.parametrize("live,sentence", [
    (_NONE, "Their lead is seven right now."),                     # now
    (_NONE, "Arsenal's lead is two goals at the break."),          # a game's
    (_NONE, "Boston's lead in the table is 14 to 10 tonight."),    # tonight
    (_NONE, "Buffalo built a lead in the first quarter."),         # a part
    (_CELTICS, "The Celtics won tonight."),
    (_CELTICS, "The Celtics won, and tonight they rest."),
    (_NONE, "She shot a 66 in the third round to move into contention."),
    (_NONE, "Indiana are in the first round of the game tonight, up 7-3."),
    (_NONE, "Buffalo won 30-15."),
])
def test_s5_a_live_state_is_still_held(live, sentence):
    assert _s5_guard(live).why_not(sentence)


# --- S5's second paid run (§940) --------------------------------------------

_EAGLES = _s5_board(lf.FINAL, "Washington Commanders beat Philadelphia Eagles 27 to 20.",
                    "nfl:game:5", "Philadelphia Eagles at Washington Commanders")
_NFL = _s5_board(lf.FINAL, "The NFL's latest results, from its scoreboard.",
                 "nfl:league", "NFL")
_NBA = _s5_board(lf.FINAL, "The NBA's latest results, from its scoreboard.",
                 "nba:league", "NBA")
_BOWL = _s5_board(lf.FINAL, "Tulsa beat Kennesaw State 29 to 23.", "ncaaf:game:3",
                  "Kennesaw State at Tulsa")


def test_s5_a_cut_never_leaves_a_word_waiting_for_its_object():
    # Spoken in the run as "Cleveland fell to in that same game".
    assert score_guard.without_claims(
        "Cleveland fell to 10-16 in that same game, while the Spurs sit at 22-5.",
        keep={frozenset((22, 5))}) == ""
    # An article is not one: the result's size goes, the sentence stays.
    assert score_guard.without_claims(
        "Buffalo took a 24-17 win at home.") == "Buffalo took a win at home."


@pytest.mark.parametrize("live,sentence", [
    (_EAGLES, "That loss leaves the Eagles at four wins and nine losses, with the "
              "playoffs all but out of reach."),
    (_NFL, "The 49ers' next game is against the Chiefs and Patrick Mahomes in Week "
           "16, and it will test how far that lead really goes."),
    (_NONE, "They have five games in sixteen days over the Christmas period, and "
            "that stretch is where the lead could be tested most."),
    (_NBA, "In the East, Boston leads at eighteen and eight, with Miami second at "
           "seventeen and eight."),
    (_CELTICS, "The Boston Celtics host the Washington Wizards tonight at seven, "
               "arriving on a seven-game winning streak at eighteen wins and eight "
               "losses."),
    (_BOWL, "Bowl season got under way on Tuesday, and the first game to finish "
            "went to Tulsa, which beat Kennesaw State twenty-nine to twenty-three "
            "in the Salute to Veterans Bowl."),
    (_NFL, "It is about who is still on the roster, and who is not."),
])
def test_s5_second_runs_true_sentences_are_spoken(live, sentence):
    assert _s5_guard(live).why_not(sentence) == ""


@pytest.mark.parametrize("sentence", [
    "City's three-three draw with Chelsea is the reason Arsenal's lead stands at "
    "six points rather than less.",
    "In the East, the Boston Celtics lead at 18-8, with the Miami Heat second at 17-8.",
])
def test_s5_a_tables_lead_beside_a_result_or_a_record_is_not_who_is_ahead(sentence):
    # Their scores are judged as any is (S2); the lead is not a live state.
    assert not score_guard._standing_in(sentence)


@pytest.mark.parametrize("sentence", [
    "Buffalo will try to protect the lead.",
    "The Bills lead at 14-7.",
    "The Bills lead at 14-7 in the East tonight.",
    "Arsenal's lead is 2-1 and they will hold it for the rest of the season.",
])
def test_s5_second_run_a_lead_in_a_game_is_still_who_is_ahead(sentence):
    assert score_guard._standing_in(sentence)


@pytest.mark.parametrize("sentence", [
    "The game is still on.",
    "The game is under way.",
    "The second half got under way.",
    "The game got under way on Tuesday night and is still going.",
])
def test_s5_a_game_under_way_is_still_held(sentence):
    assert _s5_guard(_NONE).why_not(sentence)


def test_s5_a_record_is_not_the_winner_but_the_loser_winning_still_is():
    g = _s5_guard(_EAGLES)
    assert g.why_not("The Eagles won on Sunday.")
    assert g.why_not("It was a Philadelphia win.")


# --- S5's third paid run (§941) ---------------------------------------------

def _s5_src(n, text):
    return (f"SOURCE {n}\nTitle: R{n}\nPublished: 2026-12-14 (two days ago)\n"
            f"Source type: {research.TIER_LABELS['established']}\nKey evidence:\n"
            f"{text}\n\n")


_S5_EV = (_s5_src(1, "Michigan fired Kyle Whittingham after one season and hired Wake "
                     "Forest's Jake Dickert, who is 21-5 in two years and 12-1 this "
                     "season after winning the ACC title.")
          + _s5_src(2, "It is the biggest coaching move of the week: a 6-6 Michigan "
                       "team that ended with a 45-0 loss is replacing its coach.")
          + _s5_src(3, "Dickert went 21-5 over two years at Wake Forest and led the "
                       "Deacons to the ACC title."))
_CFB_SCHEDULED = _s5_board(lf.SCHEDULED, "Indiana Hoosiers and BYU Cougars have not "
                           "started yet.", "ncaaf:game:7", "BYU Cougars at Indiana Hoosiers")
_CFB_FINAL = _s5_board(lf.FINAL, "Indiana Hoosiers beat BYU Cougars 31 to 17.",
                       "ncaaf:game:7", "BYU Cougars at Indiana Hoosiers")


def _s5_reported(live):
    return score_guard.ScoreGuard(NS(brief=NS(live_domain="sports", subject=""),
                                     live=live, evidence=_S5_EV,
                                     query="What's new in college football this week"))


@pytest.mark.parametrize("live", [_CFB_SCHEDULED, _CFB_FINAL])
@pytest.mark.parametrize("sentence", [
    "He had gone 21-5 in two seasons with the Deacons.",
    "This year they went 12-1, won the ACC title, and earned the number four seed "
    "in the College Football Playoff.",
    "Michigan finished 6-6 this season, closing with a 45-0 loss.",
    "They are now 12-1 and the No. 4 seed in the College Football Playoff.",
])
def test_s5_a_record_the_reporting_states_is_said_whoever_the_sentence_is_about(
        live, sentence):
    assert _s5_reported(live).why_not(sentence) == ""


def test_s5_another_games_result_on_a_board_not_final_is_the_reportings():
    assert _s5_reported(_CFB_SCHEDULED).why_not(
        "He had one season, a 6-6 record, and a 45-0 loss to close it.") == ""


@pytest.mark.parametrize("live,sentence", [
    (_CFB_SCHEDULED, "They are now 14-7."),                  # not a record
    (_CFB_SCHEDULED, "The Hoosiers lead 14-7."),
    (_CFB_SCHEDULED, "Indiana beat BYU 24-17 tonight."),
    (_CFB_SCHEDULED, "They went 9-3 this season."),           # nothing states it
    (_CFB_FINAL, "They are now 14-7 in the third quarter."),
    (_CFB_SCHEDULED, "He had one season and a 44-0 loss to close it."),
    (_CFB_SCHEDULED, "The game is still on."),
    (_CFB_SCHEDULED, "Indiana's run is still going in the fourth quarter."),
])
def test_s5_third_run_a_live_state_or_an_unstated_record_is_still_held(live, sentence):
    assert _s5_reported(live).why_not(sentence)


@pytest.mark.parametrize("live,sentence", [
    (_NFL, "Jalen Hurts is still on injured reserve."),
    (_NBA, "In the East, Boston leads at 18 wins and 8 losses, with Miami second "
           "at 17 and 8."),
    (_CFB_SCHEDULED, "He has accepted the job, and that run is still going."),
])
def test_s5_third_runs_true_sentences_are_spoken(live, sentence):
    assert _s5_guard(live).why_not(sentence) == ""


def test_s5_a_lead_thrown_away_in_a_loss_is_not_who_is_ahead():
    assert not score_guard._standing_in(
        "Liverpool went down at home to Porto, two to one, after throwing away a lead.")


# S5's fourth paid run (§942): its one broken sentence, six patterns and the
# owner's two decisions, "Fix all as recommended".

_EPL = _s5_board(lf.FINAL, "The Premier League's latest results, from its scoreboard.",
                 "epl:league", "Premier League")
_DALLAS = _s5_board(lf.SCHEDULED, "Dallas Cowboys and Los Angeles Chargers have not "
                    "started yet.", "nfl:game:4", "Los Angeles Chargers at Dallas Cowboys")
_BILLS = _s5_board(lf.IN_PROGRESS, "Buffalo Bills lead Miami Dolphins 14 to 7.", "nfl:game:7", "Miami Dolphins at Buffalo Bills")
_SPURS_EV = (_s5_src(1, "Victor Wembanyama scored 46 points as the San Antonio Spurs "
                        "beat the Los Angeles Clippers 111-106 in overtime on Sunday. "
                        "The Spurs outscored Los Angeles 53-35 in the second half "
                        "after trailing by 24.")
             + _s5_src(2, "Real Madrid beat Arsenal 4-2 at the Bernabeu. Mbappé "
                          "scored twice for Real Madrid."))


def _s5_round_up(query="What's going on in the NBA this week", live=_NONE,
                 evidence=_SPURS_EV):
    return score_guard.ScoreGuard(NS(brief=NS(live_domain="sports", subject=""),
                                     live=live, evidence=evidence, query=query))


@pytest.mark.parametrize("live,sentence,spoken", [
    (_NONE, "Jude Bellingham made it four just before halftime.",
     "Jude Bellingham made it four."),
    (_CELTICS, "Paul George scored twenty-two, fifteen of them in the fourth quarter, "
               "and Derrick White added nineteen.",
     "Paul George scored twenty-two, and Derrick White added nineteen."),
    (_DALLAS, "Dallas was flagged for offside seven times in the first half alone, "
              "a NFL record, and finished with eight accepted penalties.",
     "Dallas was flagged for offside seven times, a NFL record, and finished with "
     "eight accepted penalties."),
])
def test_s5_fourth_run_a_period_cut_takes_its_adverb_and_its_share(live, sentence, spoken):
    assert _s5_guard(live).mend(sentence) == spoken


@pytest.mark.parametrize("live,sentence", [
    (_NONE, "Opta's data says this is the toughest Premier League since the twenty "
            "twenty-one to twenty twenty-two season, measured by average power ranking."),
    (_EPL, "The first real test of that lead is Manchester United coming to Arsenal "
           "on the twentieth."),
    (_NONE, "They sit out the first round and wait for the winners of two games."),
    (_NONE, "Nothing else has been played yet in the first round."),
])
def test_s5_fourth_runs_true_sentences_are_spoken(live, sentence):
    assert _s5_guard(live).why_not(sentence) == ""


def test_s5_an_overtime_final_is_a_finished_game():
    g = _s5_round_up()
    for sentence in [
        "Victor Wembanyama scored forty-six points on Sunday, and the San Antonio "
        "Spurs, who had been down as many as twenty-four, beat the Los Angeles "
        "Clippers 111 to 106.",
        # Decision 2: a sentence naming no team is about the last one named.
        "The comeback came in the second half.",
        "San Antonio outscored Los Angeles 53 to 35 after the break to force overtime.",
        "In overtime, Carter Bryant hit a late three-pointer, and that was the game.",
        "They trailed by as many as 24 points before winning in overtime on Sunday.",
    ]:
        assert g.mend(sentence) == sentence, sentence


def test_s5_a_players_finished_game_is_found_by_the_report():
    g = _s5_round_up("What's happening in the Champions League")
    assert g.mend("Real Madrid beat Arsenal four to two at the Bernabeu.") \
        == "Real Madrid beat Arsenal four to two at the Bernabeu."
    sentence = ("In the second half Raya saved Mbappé's shot that would have "
                "completed a hat-trick, and the Gunners never got level.")
    assert g.mend(sentence) == sentence


@pytest.mark.parametrize("live,sentence", [
    (_BILLS, "The Bills lead 21 to 3 right now."),
    (_BILLS, "It's halftime, and Buffalo is ahead."),
    (_BILLS, "Miami leads at the half, 17 to 14."),
    (_BILLS, "Buffalo will lead at the half, 21 to 7."),
    (_CELTICS, "Boston is up by eight in the fourth quarter."),
    (_CELTICS, "The game is under way."),
    (_EPL, "Arsenal lead two-nil at halftime right now."),
])
def test_s5_fourth_run_a_live_state_is_still_the_scoreboards(live, sentence):
    assert _s5_guard(live).why_not(sentence)


def test_s5_a_scoreboard_still_overrules_one_report():
    board = _s5_board(lf.FINAL, "San Antonio Spurs 108, Los Angeles Clippers 106, final.",
                      "nba:game:5", "Los Angeles Clippers at San Antonio Spurs")
    assert "not on the scoreboard" in _s5_round_up(live=board).why_not(
        "The Spurs beat the Clippers 111 to 106.")


def test_s5_one_report_carries_any_final_named_or_not():
    # §942 kept two reports for the team asked about; the owner, 12.16
    # (§943): no agreeing reports needed, for any game.
    ev = _s5_src(1, "The Golden State Warriors beat the Lakers 120-110.")
    for query in ("How did the Golden State Warriors do",
                  "What happened in the NBA last night"):
        g = _s5_round_up(query, evidence=ev)
        assert g.why_not("The Warriors beat the Lakers 120 to 110.") == ""
        assert g.why_not("The Warriors beat the Lakers 121 to 110.")
        assert g.why_not("The Warriors lead the Lakers 80 to 78 right now.")


# S5's fifth paid run (§944): five true sentences held; the live state
# still the scoreboard's.

_UCL_EV = (_s5_src(1, "Real Madrid became the first club into the last 16 with a 4-2 "
                      "win at Arsenal.")
           + _s5_src(2, "Porto beat Liverpool 2-1, with substitute Borja Sainz scoring "
                        "in the 89th minute after Pepe's equaliser."))
_DALLAS_EV = _s5_src(1, "Schottenheimer will keep Mike Pettine as defensive play-caller; "
                        "under Pettine the Cowboys are 1-2 and allowing 35 points per game.")
_CELTICS_EV = _s5_src(1, "The Wizards lost 96 to 90 to Charlotte on 12 December.")


@pytest.mark.parametrize("live,evidence,sentence", [
    (_UCL, _UCL_EV, "Arsenal pulled one back, Madrid restored the lead, and Arsenal "
                    "pulled one back again."),
    (_UCL, _UCL_EV, "Liverpool had the lead at home against Porto through Florian Wirtz."),
    (_NONE, _UCL_EV, "Liverpool had the lead at home against Porto through Florian Wirtz."),
    (_NONE, _UCL_EV, "Jude Bellingham settled it just before half-time."),
    (_CELTICS, _CELTICS_EV, "Washington has lost seventeen of its twenty-six games, and "
                            "tonight it faces the one team that has already beaten it "
                            "twice this season."),
    (_DALLAS, _DALLAS_EV, "Under Pettine, Dallas is 1-2 and has allowed 35 points a game, "
                          "and he has said he will not go back to Parker."),
])
def test_s5_fifth_runs_true_sentences_are_spoken(live, evidence, sentence):
    g = _s5_round_up("What's new in the Champions League", live=live, evidence=evidence)
    if "Bellingham" in sentence:
        g.mend("Real Madrid beat Arsenal four to two at the Emirates.")
    assert g.why_not(sentence) == ""


def test_s5_a_score_win_at_its_opponent_is_a_finished_game():
    r = score_guard.Reporting(_UCL_EV)
    assert r.over_any([frozenset({"arsenal"})])
    # The bare noun is no result: "a win at Arsenal would put them through".
    assert not score_guard.Reporting(_s5_src(1, "A win at Arsenal would put Real Madrid "
                                                "through.")).over_any([frozenset({"arsenal"})])


@pytest.mark.parametrize("live,evidence,sentence", [
    # A lead said as now, or on a game not decided, is the scoreboard's.
    (_UCL, _UCL_EV, "Liverpool have the lead at home against Porto."),
    (_UCL, _UCL_EV, "Liverpool had the lead at home against Porto right now."),
    (_UCL, _UCL_EV, "Liverpool had the lead at halftime against Porto."),
    (_NONE, "", "Liverpool had the lead at home against Porto through Florian Wirtz."),
    (_BILLS, _s5_src(1, "Buffalo beat Miami 24-17 last season."),
     "Miami have the lead against Buffalo."),
    (_CELTICS, _CELTICS_EV, "Boston has the lead over Washington."),
    # A perfect tense said of tonight is still tonight's result.
    (_CELTICS, _CELTICS_EV, "Boston has won tonight, and Washington has lost again."),
    # A record under a coach is only the reporting's, and never as now.
    (_DALLAS, _DALLAS_EV, "Under Pettine, Dallas is 3-0 and has allowed 35 points a game."),
    (_DALLAS, _DALLAS_EV, "Under Pettine, Dallas is 1-2 right now in the second quarter."),
])
def test_s5_fifth_run_a_live_state_is_still_the_scoreboards(live, evidence, sentence):
    g = _s5_round_up("What's new this week", live=live, evidence=evidence)
    assert g.why_not(sentence)


# The branch review (§944): live states and other games' scores the §934-
# §943 changes let through. Each is held again.

_RAMS = _s5_board(lf.IN_PROGRESS, "Los Angeles Rams lead Buffalo Bills 17 to 10.",
                  "nfl:game:11", "Buffalo Bills at Los Angeles Rams")
_RAMS_EV = _s5_src(1, "The Bills beat the Rams 24-17 in their last meeting.")


@pytest.mark.parametrize("sentence", [
    "It's 24-17 with two minutes left.",
    "The score is 24-17 with two minutes to play.",
    "Buffalo trails 24-17 with two minutes left.",
    "Buffalo extended its lead.",
    "Buffalo built a ten-point lead.",
    "Buffalo had the lead over Los Angeles.",
])
def test_review_a_live_board_keeps_its_game(sentence):
    g = _s5_round_up("Bills Rams", live=_RAMS, evidence=_RAMS_EV)
    assert g.why_not(sentence)


def test_review_a_preview_is_no_decided_game():
    ev = _s5_src(1, "The Bills have won four straight heading into Sunday's game "
                    "against the Rams.")
    assert not score_guard.Reporting(ev).finished
    g = _s5_round_up("Bills Rams", evidence=ev)
    for sentence in ("Buffalo scored twice in the fourth quarter against the Rams.",
                     "The Bills took the lead against the Rams.",
                     "They led at halftime."):
        assert g.why_not(sentence), sentence


def test_review_a_score_is_its_own_clauses():
    ev = _s5_src(1, "Arsenal beat Chelsea 2-1 on Saturday, and Liverpool host "
                    "Everton on Wednesday.")
    g = _s5_round_up("Premier League this week", evidence=ev)
    assert g.why_not("Arsenal beat Chelsea 2-1 on Saturday.") == ""
    assert g.why_not("Everton beat Liverpool 2-1 on Wednesday.")
    assert g.why_not("Liverpool beat Everton 2-1.")


def test_review_an_earlier_meeting_never_makes_tonight_history():
    ev = _s5_src(1, "The Lakers beat the Celtics 110-100 in November.")
    g = _s5_round_up("Lakers vs Celtics tonight", evidence=ev)
    for sentence in ("The Lakers led the Celtics at halftime.",
                     "The Lakers scored twelve straight in the third quarter.",
                     "The Lakers had the lead over the Celtics."):
        assert g.why_not(sentence), sentence


@pytest.mark.parametrize("evidence,before,sentence", [
    ("In the Premier League, Arsenal beat Chelsea 2-1.", "",
     "In the Premier League, Liverpool scored twice in the second half against Everton."),
    ("Meanwhile, Arsenal beat Fulham 1-0.", "",
     "Meanwhile, Villa took the lead against Wolves."),
    ("Arsenal beat Chelsea 2-1 on Saturday.", "Arsenal beat Chelsea on Saturday.",
     "Liverpool scored twice in the second half against Everton."),
])
def test_review_a_shared_word_or_the_game_before_is_not_this_game(evidence, before, sentence):
    g = _s5_round_up("Premier League this week", evidence=_s5_src(1, evidence))
    if before:
        g.mend(before)
    assert g.why_not(sentence)


def test_review_a_competition_or_a_linking_word_is_no_side():
    assert score_guard.teams_named("In the Premier League, Meanwhile, on Sunday's") == []
