"""§903: an episode that cut off at 0:20 of a minute and a half.

The owner, 12.14, over a screen recording of "Bills and Packers on Sunday
Night" - about twenty seconds of speech and the end pad, the player ending
as if finished: "severe and unacceptable". Five fixes, one block each:

1. the structured reader speaks a section whatever the writer named it and
   a body paragraph written as an object, and a lost close is an error;
2. a script that came out short or without its close is never kept, and
   /admin can retire one that was;
3. the score guard takes out the score, not the sentence, and a finished
   game's card is written only from a final scoreboard;
4. a stream that breaks after its first byte is a broken stream, never a
   finished episode;
5. at a tap, an episode that came out short or without its close is
   continued once from what was said, through every guard.
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import types
from pathlib import Path

import pytest

import cache as cache_mod
import pipeline_errors
import score_guard
import script_generator as sg
import structured_script as S
from script_generator import ScriptNotes

ROOT = Path(__file__).resolve().parent.parent

DOC = {
    "angle": "Buffalo won a shootout in Green Bay.",
    "lede": "The Buffalo Bills beat the Green Bay Packers on Sunday night at "
            "Lambeau Field. Josh Allen threw the winning touchdown with eighteen "
            "seconds left.",
    "nut_graf": "It was the highest-scoring game of the NFL season. Buffalo has "
                "now won five straight.",
    "body_points": ["the comeback", "the standings"],
    "body": ["Allen answered with two touchdown drives of more than seventy yards.",
             "Jordan Love threw for four touchdowns and nearly won it."],
    "close": "Buffalo hosts New England next Sunday with the division on the line.",
}
QUERY = "how the NFL game between the Green Bay Packers and the Buffalo Bills ended"


def _plan(**over):
    plan = sg.plan_episode(QUERY, 1.5, search=False)
    fields = dict(structured=True, length_kind="myfam", length_mode="content_driven")
    fields.update(over)
    return dataclasses.replace(plan, **fields)


def _read(text: str, plan=None, notes=None):
    notes = notes if notes is not None else ScriptNotes()
    reader = sg._ScriptReader(plan or _plan(), notes)
    out = []
    for i in range(0, len(text), 9):
        out += reader.feed(text[i:i + 9])
    out += reader.finish()
    return [str(getattr(s, "sentence", s)) for s in out], reader, notes


def _kinds():
    return {(r["stage"], r["kind"]) for r in pipeline_errors._PENDING}


@pytest.fixture(autouse=True)
def _fresh_errors(monkeypatch):
    # Held, never flushed mid-test: a flush empties the list being read.
    monkeypatch.setattr(pipeline_errors, "FLUSH_SECONDS", 10 ** 9)
    pipeline_errors._PENDING.clear()
    yield
    pipeline_errors._PENDING.clear()


# --- 1. the reader loses no section ------------------------------------------

def _doc(**over):
    doc = json.loads(json.dumps(DOC))
    for old, new in over.items():
        if new is None:
            doc.pop(old)
        elif isinstance(new, tuple):          # rename: (new key,)
            doc[new[0]] = doc.pop(old)
        else:
            doc[old] = new
    return doc


@pytest.mark.parametrize("old,new", [("close", "closing"), ("close", "conclusion"),
                                     ("nut_graf", "nut graf"), ("body", "paragraphs"),
                                     ("lede", "Lead")])
def test_a_section_under_another_name_is_spoken(old, new):
    said, reader, _ = _read(json.dumps(_doc(**{old: (new,)})))
    spoken = " ".join(said)
    wanted = DOC[old] if isinstance(DOC[old], str) else " ".join(DOC[old])
    assert wanted.split(".")[0] in spoken
    assert not reader.structured.unknown


def test_a_body_paragraph_written_as_an_object_is_spoken():
    body = [{"point": "the comeback", "text": DOC["body"][0]},
            {"paragraph": DOC["body"][1]}]
    said, reader, _ = _read(json.dumps(_doc(body=body)))
    spoken = " ".join(said)
    assert DOC["body"][0] in spoken and DOC["body"][1] in spoken
    assert "the comeback" not in spoken
    assert reader.structured.record()["body"]["spoken_paragraphs"] == 2


def test_a_whole_script_keeps_its_close_and_is_not_marked_lost():
    said, reader, notes = _read(json.dumps(DOC))
    assert said[-1] == DOC["close"]
    assert reader.structured.close_lost is False
    assert notes.length["structure"]["close_lost"] is False


def test_the_close_is_judged_after_the_last_sentence_is_released():
    # The close is the script's last sentence, which the reader holds until
    # `finish`: judged before it, every close read as lost (§883's open item).
    _said, reader, _ = _read(json.dumps(DOC))
    assert not reader.structured.close_lost


def test_a_missing_close_is_an_error_on_admin():
    said, reader, _ = _read(json.dumps(_doc(close=None)))
    assert reader.structured.close_lost is True
    assert ("writer", "the episode ended without its close") in _kinds()
    row = next(r for r in pipeline_errors._PENDING
               if r["kind"] == "the episode ended without its close")
    assert row["severity"] == pipeline_errors.ERROR


def test_an_unknown_section_is_said_to_be_lost():
    _said, reader, _ = _read(json.dumps(_doc(close=("wrapup",))))
    assert reader.structured.unknown == ["wrapup"]
    assert ("writer", "the writer named a section the reader does not know") in _kinds()


def test_a_lost_close_asks_the_revision_ahead_for_one():
    _said, reader, _ = _read(json.dumps(_doc(close=None)))
    assert any("The close was not spoken" in v for v in reader.structured.violations())


# --- 2. an incomplete script is never kept -----------------------------------

def test_a_script_without_its_close_is_not_kept():
    said, _reader, notes = _read(json.dumps(_doc(close=None)))
    assert sg.incomplete_reason(_plan(), notes, said) == "it ended without its close"


def test_a_short_script_from_a_real_writer_is_not_kept():
    notes = ScriptNotes(writer_model="claude-haiku-5-5")
    said = ["The Bills won in Green Bay on Sunday night.",
            "Josh Allen threw the winner late."]
    assert "under" in sg.incomplete_reason(_plan(structured=False), notes, said)


def test_a_hand_written_or_test_script_is_as_long_as_it_is():
    # No writer call wrote it: nothing to judge it against.
    assert sg.incomplete_reason(_plan(structured=False), ScriptNotes(),
                                ["One sentence."]) == ""


def test_a_whole_script_is_kept():
    said, _reader, notes = _read(json.dumps(DOC))
    notes.writer_model = "claude-haiku-5-5"
    # 70-odd words: over 60% of the 45 s floor (112 words at 150 wpm).
    assert sg.incomplete_reason(_plan(), notes, said) == ""


def test_not_kept_says_so_on_admin():
    notes = ScriptNotes(incomplete="it ended without its close")
    assert sg.not_kept(notes, QUERY, "tap") is True
    assert ("episode", "an incomplete episode was not kept") in _kinds()
    assert sg.not_kept(ScriptNotes(), QUERY, "tap") is False


def test_every_store_asks_before_it_keeps():
    for path in ("pipeline.py", "daily_edition.py", "prefetch.py", "trending_bank.py"):
        assert "not_kept(" in (ROOT / path).read_text(), path


KEY = "a" * 64


@pytest.mark.parametrize("make", [
    lambda tmp: cache_mod.MemoryScriptCache(),
    lambda tmp: cache_mod.SqliteScriptCache(str(tmp / "scripts.db")),
])
def test_retiring_an_episode_frees_its_key_and_keeps_it_for_history(make, tmp_path):
    store = make(tmp_path)
    store.put(KEY, ["The Bills won.", "It was close."], 3600, QUERY,
              title="Bills and Packers on Sunday Night")
    found = store.find_kept("bills and packers")
    assert [r["key"] for r in found] == [KEY]
    assert found[0]["ends"] == "It was close." and found[0]["words"] == 6
    sourced = store.sourced_at(KEY)
    archived = store.retire(KEY)
    assert archived
    assert store.get(KEY, current=False) is None
    assert store.get(archived, current=False) == ["The Bills won.", "It was close."]
    assert store.resolve_episode(cache_mod.episode_id(KEY, sourced)) == archived
    assert store.find_kept("bills") == []
    assert store.retire(KEY) == ""


def test_the_admin_page_can_retire_an_episode():
    page = (ROOT / "admin_ui" / "tracker.html").read_text()
    assert 'data-errtab="retire"' in page and "/api/admin/episodes/retire" in page
    app = (ROOT / "app.py").read_text()
    assert app.index('@app.get("/api/admin/episodes/find")') < app.index(
        '@app.get("/api/admin/episodes/{key}")')


def test_the_retire_endpoints_are_for_admins_only():
    from fastapi.testclient import TestClient

    import app as appmod

    client = TestClient(appmod.app)
    assert client.get("/api/admin/episodes/find?q=bills").status_code in (401, 403, 404)
    assert client.post("/api/admin/episodes/retire",
                       json={"key": "k1"}).status_code in (401, 403, 404)


# --- 3. the score guard takes out the score, not the sentence ----------------

def _guard(live=None):
    plan = dataclasses.replace(_plan(), brief=types.SimpleNamespace(
        live_domain="sports", title="", structure=""), live=live)
    return score_guard.ScoreGuard(plan)


def test_an_unvouched_score_is_taken_out_and_the_result_kept():
    g = _guard()
    said = g.mend("The Buffalo Bills beat the Green Bay Packers forty to "
                  "thirty-seven on Sunday night at Lambeau Field.")
    assert said == ("The Buffalo Bills beat the Green Bay Packers on Sunday night "
                    "at Lambeau Field.")
    assert g.mended and not g.dropped


def test_a_period_phrase_is_taken_out():
    assert _guard().mend("Buffalo took over in the fourth quarter, scoring on "
                         "three straight drives.") == \
        "Buffalo took over, scoring on three straight drives."


@pytest.mark.parametrize("sentence", [
    "Green Bay led thirty-one to twenty-four early in the fourth quarter.",
    "The fourth quarter belonged to Josh Allen.",
    "Buffalo won by a score of 40-37.",
    "Buffalo are ahead in the third quarter right now.",
])
def test_what_cannot_be_mended_is_still_removed(sentence):
    g = _guard()
    assert g.mend(sentence) == ""
    assert g.dropped


def test_a_vouched_score_is_untouched():
    plan = _plan(game_state="final", game_line="Final · Packers 37–40 Bills")
    g = _guard(sg._swept_final(plan))
    sentence = "The Bills beat the Packers forty to thirty-seven on Sunday night."
    assert g.mend(sentence) == sentence


def test_the_reader_speaks_the_mended_sentence():
    doc = _doc(lede="The Buffalo Bills beat the Green Bay Packers forty to "
                    "thirty-seven on Sunday night. Josh Allen threw the winner late.")
    plan = dataclasses.replace(_plan(), brief=types.SimpleNamespace(
        live_domain="sports", title="", structure=""))
    said, _reader, notes = _read(json.dumps(doc), plan=plan)
    assert said[0] == "The Buffalo Bills beat the Green Bay Packers on Sunday night."
    assert any(d.startswith("mended, kept:") for d in notes.score_drops)


def test_the_sweeps_final_becomes_a_scoreboard_in_the_guards_shape():
    live = sg._swept_final(_plan(game_line="Final · Packers 37–40 Bills"))
    assert live.facts.facts == ["Bills beat Packers 40 to 37."]
    assert live.facts.status == "final" and live.outcome == "facts"
    assert sg._swept_final(_plan(game_line="Live · Packers 37–40 Bills · Q4")) is None
    assert sg._swept_final(_plan(game_line="")) is None


class _Lookups:
    """A generator whose live lookup answers from a list, counting asks."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.asked = 0

    async def live_lookup(self, plan, notes=None):
        self.asked += 1
        answer = self.answers.pop(0) if self.answers else None
        return plan if answer is None else dataclasses.replace(plan, live=answer)


def _final_lookup():
    return sg._swept_final(_plan(game_line="Final · Packers 37–40 Bills"))


def _check(plan, lookups):
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    gen.live_lookup = lookups.live_lookup
    return asyncio.run(gen._result_needs_scoreboard(plan, ScriptNotes()))


def test_a_finished_games_card_with_a_final_scoreboard_is_written():
    lookups = _Lookups([])
    plan = _plan(game_state="final", live=_final_lookup())
    assert _check(plan, lookups) is plan and lookups.asked == 0


def test_the_scoreboard_is_asked_once_more():
    lookups = _Lookups([_final_lookup()])
    out = _check(_plan(game_state="final"), lookups)
    assert lookups.asked == 1 and sg._scoreboard_final(out)


def test_the_sweeps_final_stands_in_when_the_lookup_cannot_say():
    lookups = _Lookups([None])
    out = _check(_plan(game_state="final", game_line="Final · Packers 37–40 Bills"),
                 lookups)
    assert sg._scoreboard_final(out)
    assert ("live", "a finished game was written from the sweep's final") in _kinds()


def test_no_final_anywhere_is_no_episode():
    with pytest.raises(sg.NoScoreboard) as raised:
        _check(_plan(game_state="final"), _Lookups([None]))
    assert "can't confirm how this game ended" in str(raised.value)
    assert ("live", "a finished game's card had no final scoreboard") in _kinds()
    import research

    assert isinstance(raised.value, research.NoEvidence)   # 503 and a refund


def test_every_other_plan_passes_untouched():
    for state in ("", "live", "scheduled"):
        lookups = _Lookups([])
        plan = _plan(game_state=state)
        assert _check(plan, lookups) is plan and lookups.asked == 0


# --- 4. a broken stream is never a finished episode --------------------------

class _BreaksMidway:
    """Enough sentences to pass the pre-roll, then the writer fails."""

    async def stream_sentences(self, plan, notes=None):
        for n in range(12):
            yield f"This is sentence number {n} of an episode that breaks."
        raise RuntimeError("the writer's connection dropped")

    async def top_up(self, plan, spoken_so_far, words_needed, notes=None):
        return
        yield ""  # pragma: no cover


def test_a_stream_that_breaks_after_its_first_byte_is_aborted(monkeypatch):
    from fastapi.testclient import TestClient

    import app as appmod
    import pipeline as pipeline_mod
    from tts import DebugEngine

    monkeypatch.setattr(appmod, "SCRIPT_CACHE", None)
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "DEMO_MODE", False)
    monkeypatch.setattr(appmod, "_make_pipeline", lambda voice=None, author="":
                        pipeline_mod.PodcastPipeline(generator=_BreaksMidway(),
                                                     engine=DebugEngine(), cache=None,
                                                     voice=voice))
    client = TestClient(appmod.app)
    # Ended cleanly, no player could tell it from a whole episode; aborted,
    # every player reads it as broken.
    with pytest.raises(RuntimeError, match="connection dropped"):
        client.get("/api/audio?q=anything&minutes=1&fmt=pcm")
    assert ("episode", "stream broke mid-flight") in _kinds()


def test_the_web_player_needs_the_end_marker_on_a_stream():
    js = (ROOT / "static" / "fam-audio.js").read_text()
    assert "function pumpOpus(reader, preskip48, deliver, myToken, needsMarker)" in js
    assert "needsMarker && finalLength < 0" in js
    assert "deliver, myToken, true);" in js


def test_the_iphone_player_needs_the_end_marker_on_a_stream():
    swift = (ROOT / "ios" / "FAM" / "FAM" / "Player.swift").read_text()
    assert "if wire == .opus && finalLength < 0 {" in swift
    assert "brokeOff = true" in swift
    assert "The connection dropped part-way through, so this episode stops here." in swift


# --- 5. a short episode is continued at the tap ------------------------------

class _Final:
    def __init__(self, stop="end_turn"):
        self.stop_reason = stop
        self.usage = types.SimpleNamespace(input_tokens=100, output_tokens=50,
                                           cache_read_input_tokens=0,
                                           cache_creation_input_tokens=0)
        self.model = "claude-haiku-5-5"
        self.content = []


def _writer(*answers):
    """A generator whose writer calls stream `answers` in turn, recording
    each request."""
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    asked = []
    queue = list(answers)

    class _Stream:
        def __init__(self, text):
            self.text = text

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        @property
        def text_stream(self):
            async def chunks():
                for i in range(0, len(self.text), 7):
                    yield self.text[i:i + 7]
            return chunks()

        async def get_final_message(self):
            return _Final()

    def stream(**kw):
        asked.append(kw)
        return _Stream(queue.pop(0) if queue else "")

    gen.client = types.SimpleNamespace(messages=types.SimpleNamespace(stream=stream))
    return gen, asked


def _tap(gen, plan, notes=None):
    notes = notes if notes is not None else ScriptNotes()

    async def go():
        return [str(getattr(s, "sentence", s))
                async for s in gen.stream_prepared(plan, notes)]

    return asyncio.run(go()), notes


MORE = ("Jordan Love threw for four touchdowns in the loss and tied the game with "
        "a minute left. Buffalo's defense forced two turnovers after halftime and "
        "turned both into points. The win leaves Buffalo a game clear in the AFC "
        "East with three weeks to play. Buffalo hosts New England next Sunday with "
        "the division on the line.")


@pytest.mark.continuation
def test_an_episode_without_its_close_is_continued_from_what_was_said():
    gen, asked = _writer(json.dumps(_doc(close=None, body=[])), MORE)
    said, notes = _tap(gen, _plan())
    assert len(asked) == 2
    second = asked[1]["messages"]
    assert second[-2]["role"] == "assistant"
    assert second[-2]["content"].startswith("The Buffalo Bills beat")
    assert "stops before its close" in second[-1]["content"]
    assert said[-1] == ("Buffalo hosts New England next Sunday with the division on "
                        "the line.")
    assert notes.continued == "no close" and notes.continued_words > 0
    assert notes.incomplete == ""          # continued: whole, so kept
    assert ("writer", "an episode was continued at the tap") in _kinds()


@pytest.mark.continuation
def test_a_short_plain_episode_is_continued():
    plan = _plan(structured=False)
    gen, asked = _writer("The Bills won in Green Bay. Allen threw the winner.", MORE)
    said, notes = _tap(gen, plan)
    assert len(asked) == 2 and notes.continued == "short"
    assert any("Jordan Love threw for four touchdowns" in s for s in said)


@pytest.mark.continuation
def test_a_whole_episode_costs_no_second_call():
    long_body = [DOC["body"][0], DOC["body"][1],
                 "Buffalo's defense forced two turnovers in the second half of "
                 "play, both deep in its own territory, and turned each into points.",
                 "Green Bay's offense had scored on six straight drives before that, "
                 "its longest run of the season.",
                 "The win leaves Buffalo a game clear in the AFC East with three weeks "
                 "to play, and Green Bay a game behind Chicago for the last wild card."]
    gen, asked = _writer(json.dumps(_doc(body=long_body)))
    _said, notes = _tap(gen, _plan())
    assert len(asked) == 1 and notes.continued == ""


@pytest.mark.continuation
def test_the_continuation_is_held_by_the_score_guard():
    plan = dataclasses.replace(_plan(), brief=types.SimpleNamespace(
        live_domain="sports", title="", structure=""))
    gen, _ = _writer(json.dumps(_doc(close=None, body=[])),
                     "Green Bay is now ahead in the third quarter right now. " + MORE)
    said, _notes = _tap(gen, plan)
    assert not any("third quarter" in s for s in said)


@pytest.mark.continuation
def test_never_ahead_of_the_tap():
    gen, asked = _writer(json.dumps(_doc(close=None, body=[])), MORE)
    _said, notes = _tap(gen, _plan(), ScriptNotes(edition=True))
    assert len(asked) == 1 and notes.continued == ""
    assert notes.incomplete == "it ended without its close"   # never kept


def test_off_with_its_switch():
    # No `continuation` mark: the suite's default, CONTINUE_SHORT=0's behaviour.
    gen, asked = _writer(json.dumps(_doc(close=None, body=[])), MORE)
    _said, notes = _tap(gen, _plan())
    assert len(asked) == 1 and notes.incomplete == "it ended without its close"


@pytest.mark.continuation
def test_a_failed_continuation_leaves_the_episode_as_it_was():
    gen, asked = _writer(json.dumps(_doc(close=None, body=[])))

    def broken(**kw):
        raise RuntimeError("overloaded")

    first = gen.client.messages.stream
    calls = []

    def stream(**kw):
        calls.append(kw)
        return first(**kw) if len(calls) == 1 else broken(**kw)

    gen.client = types.SimpleNamespace(messages=types.SimpleNamespace(stream=stream))
    said, notes = _tap(gen, _plan())
    assert said[0].startswith("The Buffalo Bills beat")
    assert notes.continued == "" and notes.incomplete == "it ended without its close"
    assert ("writer", "the continuation failed") in _kinds()


def test_the_switch_is_settled_where_it_is_copied():
    assert "CONTINUE_SHORT=1" in (ROOT / ".env.example").read_text()
    assert '"CONTINUE_SHORT", "1"' in (ROOT / "config.py").read_text()


# --- the first paid eval (tools/cutoff_eval.py, 12.14) ----------------------

@pytest.mark.parametrize("sentence", [
    # A quarter won is not the game won.
    "The Jazz won the fourth quarter 33-18, chipping away possession by possession.",
    # Time left in a period is not time left in the game.
    "They led by fifteen with under five minutes left in the third quarter.",
    # The period is the sentence's object: "when began" is no sentence.
    "It was the kind of finish nobody in the building expected when the fourth quarter began.",
    # What a side led by, cut, places nothing.
    "Quentin Grimes made one of two free throws, and Los Angeles led 118-113.",
])
def test_a_mend_that_would_change_the_meaning_removes_the_sentence(sentence):
    assert score_guard.without_claims(sentence) == ""


@pytest.mark.parametrize("sentence, mended", [
    ("Two interceptions by quarterback Joe Milton in the fourth quarter decided "
     "it, and the Cardinals kicked the go-ahead field goal.",
     "Two interceptions by quarterback Joe Milton decided it, and the Cardinals "
     "kicked the go-ahead field goal."),
    ("That gave the Jazz a 120-119 win.", "That gave the Jazz a win."),
    ("Germany took bronze over Czechia, four to three.", "Germany took bronze over Czechia."),
])
def test_the_eval_mends_that_kept_their_meaning_still_do(sentence, mended):
    assert score_guard.without_claims(sentence) == mended


def test_a_key_the_writer_marks_as_its_own_is_not_an_unknown_section():
    doc = dict(DOC)
    doc["_note"] = "Material was thin on the second game."
    said, reader, _ = _read(json.dumps(doc))
    assert reader.structured.unknown == []
    assert not any("Material was thin" in s for s in said)
    assert ("writer", "the writer named a section the reader does not know") not in _kinds()
