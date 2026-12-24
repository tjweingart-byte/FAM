"""The close is kept, in code (PROBLEMS.md §929, rule:close-is-kept).

A prose script that runs past its words used to be cut by the clock at a
sentence boundary: the listener heard the middle and never the ending the
writer meant (P0's audit: most long searches lost their close). The reader
now holds every sentence past `budget - reserve` and, at the end, says the
body from the top while it fits and then the last one or two sentences - so
the close is always the last thing heard, and what is left out is the middle.

No key and no voice: the reader is fed text directly.
"""
from __future__ import annotations

import dataclasses
import random

import pytest

import pipeline_errors
import script_generator as sg
from script_generator import ScriptNotes

QUERY = "why did the fed hold rates"

_WORDS = ("harbour lantern copper meadow violin granite orchard falcon "
          "saddle prairie velvet thunder anchor bramble compass ember "
          "glacier hammock island juniper kettle ledger marble nectar "
          "oyster pepper quarry ribbon spindle tundra umber vessel willow "
          "yarrow zephyr basalt cobalt dune estuary fjord gorge heath "
          "inlet jetty knoll lagoon mesa notch oasis pass reef shoal tarn "
          "upland vale wharf atoll bluff cove delta").split()


def _sentences(n: int, words: int = 15, seed: int = 7) -> list[str]:
    """`n` distinct sentences of `words` words, none retelling another."""
    rng = random.Random(seed)
    out = []
    for i in range(n):
        body = (rng.sample(_WORDS, words - 2) if words - 2 <= len(_WORDS)
                else rng.choices(_WORDS, k=words - 2))
        out.append(f"Item{i} " + " ".join(body) + f" mark{i}.")
    return out


def _plan(minutes: float = 1.5):
    return sg.plan_episode(QUERY, minutes)


def _read(reader, text: str, step: int = 37) -> list:
    out = []
    for i in range(0, len(text), step):
        out += reader.feed(text[i:i + step])
    out += reader.finish()
    return [str(getattr(s, "sentence", s)) for s in out]


def _words(sentences) -> int:
    return sum(sg.count_words(s) for s in sentences)


@pytest.fixture(autouse=True)
def _errors(monkeypatch):
    seen = []
    monkeypatch.setattr(pipeline_errors, "record", lambda *a, **k: seen.append(a))
    return seen


def test_a_prose_search_plan_keeps_its_close():
    reader = sg._ScriptReader(_plan(), ScriptNotes())
    assert reader.budget == _plan().word_budget > 0
    assert 0 < reader.reserve <= 35


def test_a_script_at_its_budget_is_said_whole():
    plan = _plan()
    n = plan.word_budget // 15            # 15 words each: at the budget, not past
    script = _sentences(n)
    said = _read(sg._ScriptReader(plan, ScriptNotes()), " ".join(script))
    assert said == script
    assert _words(said) <= plan.word_budget


@pytest.mark.before_ear
def test_a_script_at_140_percent_loses_its_middle_and_ends_on_its_close(_errors):
    plan = _plan()
    n = int(plan.word_budget * 1.4) // 15
    script = _sentences(n)
    notes = ScriptNotes()
    reader = sg._ScriptReader(plan, notes)
    said = _read(reader, " ".join(script))
    assert said[0] == script[0]                       # the opening, untouched
    assert said[-2:] == script[-2:]                   # the close, last
    assert _words(said) <= plan.word_budget
    missing = [s for s in script if s not in said]
    assert missing and all(script.index(m) < len(script) - 2 for m in missing)
    # what is said is in the writer's order: a prefix of the body, then the close
    body = said[:-2]
    assert body == script[:len(body)]
    assert reader.trimmed_words == _words(missing)
    assert notes.length["trimmed_words"] == reader.trimmed_words
    assert any(e[1] == "the body was cut to keep the close" for e in _errors)


def test_a_close_that_cannot_fit_is_dropped_and_the_last_said_sentence_ends_it():
    plan = _plan()
    room = plan.word_budget
    # An opening that nearly fills the budget, then a body and a long close.
    opening = _sentences(1, words=room - 10, seed=1)[0]
    rest = _sentences(3, words=14, seed=2)
    long_close = "Finally " + " ".join(_WORDS[:40]) + " end."
    said = _read(sg._ScriptReader(plan, ScriptNotes()), " ".join([opening, *rest, long_close]))
    assert said[0] == opening
    assert long_close not in said
    assert _words(said) <= plan.word_budget
    assert sg._TERMINATED.search(said[-1])


def test_the_opening_is_never_held():
    plan = _plan()
    huge = _sentences(1, words=plan.word_budget + 20, seed=3)[0]
    reader = sg._ScriptReader(plan, ScriptNotes())
    out = reader.feed(huge + " Next")
    assert [str(s) for s in out] == [huge]


def test_every_sentence_still_meets_the_guards_before_it_is_held():
    """The guards (RetellGuard among them) see every sentence as it is read,
    held or not, and one they drop is never held - so never released."""
    plan = _plan()
    script = _sentences(int(plan.word_budget * 1.3) // 15)
    reader = sg._ScriptReader(plan, ScriptNotes())
    seen, refused = [], script[-4]                    # refused while held
    allow = reader.retell.allow

    def retell(sentence):
        seen.append(sentence)
        return sentence != refused and allow(sentence)

    reader.retell.allow = retell
    said = _read(reader, " ".join(script))
    assert seen == script
    assert refused not in said and said[-1] == script[-1]


def test_the_valve_stops_reading_only_far_past_the_budget():
    plan = _plan()
    reader = sg._ScriptReader(plan, ScriptNotes())
    reader.feed(" ".join(_sentences(int(plan.word_budget * 1.5) // 15)) + " Next")
    assert not reader.over_budget
    reader.feed(" ".join(_sentences(int(plan.word_budget * 0.7) // 15, seed=9)) + " Next")
    assert reader.over_budget
    assert reader.read_words > 2 * plan.word_budget


def test_off_restores_the_ceiling(monkeypatch):
    monkeypatch.setattr(sg, "settings", dataclasses.replace(sg.settings, close_reserve=False))
    plan = _plan()
    reader = sg._ScriptReader(plan, ScriptNotes())
    assert reader.budget == 0
    script = _sentences(int(plan.word_budget * 1.4) // 15)
    said = _read(reader, " ".join(script))
    assert said == script                             # the clock cuts it later


def test_a_structured_or_content_driven_plan_is_left_to_its_own_reader():
    plan = _plan()
    assert sg._close_reserve(dataclasses.replace(plan, structured=True), None) == (0, 0)
    assert sg._close_reserve(
        dataclasses.replace(plan, length_mode="content_driven", length_kind="myfam"),
        None) == (0, 0)
    assert sg._close_reserve(dataclasses.replace(plan, word_budget=0), None) == (0, 0)


def test_the_continuation_counts_what_was_read():
    plan = _plan()
    reader = sg._ScriptReader(plan, ScriptNotes())
    reader.feed(" ".join(_sentences(int(plan.word_budget * 1.2) // 15)) + " Next")
    assert reader.held_words > 0
    assert reader.read_words == reader.emitted_words + reader.held_words


def test_the_clock_cutting_is_an_error_with_the_close_kept(monkeypatch):
    import pipeline

    seen = []
    monkeypatch.setattr(pipeline_errors, "record", lambda *a, **k: seen.append(a))
    stats = pipeline.GenerationStats()
    pipeline._note_cut_at_length(stats, ["It held."], ["Then it cut."])
    assert seen[0][4] == pipeline_errors.ERROR


# -- the paths that use the reader --------------------------------------------
class _Final:
    def __init__(self, stop="end_turn"):
        import types

        self.stop_reason = stop
        self.usage = types.SimpleNamespace(input_tokens=1, output_tokens=1,
                                           cache_read_input_tokens=0,
                                           cache_creation_input_tokens=0)
        self.model = "claude-haiku-5-5"
        self.content = []


def test_text_arriving_all_at_once_keeps_the_close():
    """One feed of the whole script, as an answer read in one piece."""
    plan = _plan()
    script = _sentences(int(plan.word_budget * 1.4) // 15)
    reader = sg._ScriptReader(plan, ScriptNotes())
    said = _read(reader, " ".join(script), step=10_000)
    assert said[-2:] == script[-2:] and _words(said) <= plan.word_budget


def test_the_tandem_keeps_the_close_across_the_hand_over(monkeypatch):
    """Shakespeare's tandem (§456): the first call's opening, then a second
    call that runs long - one reader across both, so the second call's close
    is the last thing said and the middle is what goes."""
    import test_editor_tandem_456 as tandem

    tandem.settings_for(monkeypatch, words=8)
    tandem.shakespeare(monkeypatch)
    budget = _plan().word_budget
    first = tandem.FIRST
    second = " ".join(_sentences(int(budget * 1.5) // 15, seed=11))
    gen, asked, _ = tandem.generator(texts=(first, second), chunk=40)
    spoken, notes, _ = tandem.run(gen)
    spoken = [str(getattr(s, "sentence", s)) for s in spoken]
    assert notes.editor_tandem == "handed_over" and len(asked) == 2
    assert spoken[0] == first.split(". ")[0] + "."
    assert spoken[-2:] == second.replace(". ", ".\n").split("\n")[-2:]
    assert _words(spoken) <= budget


def test_a_batched_answer_keeps_the_close():
    """`sentences_from_message`: the batch path reads with the same reader."""
    import types

    plan = _plan()
    script = _sentences(int(plan.word_budget * 1.4) // 15)
    message = types.SimpleNamespace(
        content=[types.SimpleNamespace(type="text", text=" ".join(script))],
        stop_reason="end_turn", model="claude-haiku-5-5",
        usage=_Final().usage)
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    said = [str(getattr(s, "sentence", s))
            for s in gen.sentences_from_message(plan, ScriptNotes(), message)]
    assert said[0] == script[0] and said[-2:] == script[-2:]
    assert _words(said) <= plan.word_budget


# -- P3.1b: a kept script in a slower voice -----------------------------------
class _Cache:
    def __init__(self, origin=""):
        self.origin = origin

    def origin_of(self, _key):
        return self.origin


def _voices(monkeypatch, **rates):
    import episode_length as L

    cfg = dict(L.config())
    cfg["voice_wpm_by_voice"] = rates
    monkeypatch.setattr(L, "config", lambda: cfg)


def _pace(seconds=90.0, words=225):
    from audio_utils import PaceController

    return PaceController(target_seconds=seconds, total_words=words, sample_rate=24000)


def test_a_kept_script_in_a_slower_voice_ends_on_its_own_last_sentence(monkeypatch):
    import pipeline

    _voices(monkeypatch, slow=131, quick=206)
    script = _sentences(20)                           # 300 words
    assert _words(script) == 300
    stats = pipeline.GenerationStats()
    said = pipeline._kept_close(_pace(), _Cache(), "k", script, "remote:slow", stats)
    assert said[0] == script[0] and said[-2:] == script[-2:]
    assert _words(said) <= 90 * 131 / 60
    assert stats.trimmed_words == 300 - _words(said) > 0
    assert script == _sentences(20)                   # the kept row untouched


def test_a_kept_script_in_a_quicker_voice_is_said_whole(monkeypatch):
    import pipeline

    _voices(monkeypatch, slow=131, quick=206)
    script = _sentences(20)
    stats = pipeline.GenerationStats()
    assert pipeline._kept_close(_pace(), _Cache(), "k", script, "remote:quick", stats) == script
    assert stats.trimmed_words == 0


def test_a_kept_script_never_loses_its_opening(monkeypatch):
    import pipeline

    _voices(monkeypatch, slow=60)                     # room for 90 words
    script = [_sentences(1, words=60, seed=4)[0]] + _sentences(6, seed=5)
    said = pipeline._kept_close(_pace(), _Cache(), "k", script, "slow")
    assert said[0] == script[0] and said[-1] == script[-1]


def test_a_voice_with_no_measured_rate_is_left_to_the_clock(monkeypatch):
    import pipeline

    _voices(monkeypatch)                              # nothing measured yet
    script = _sentences(20)
    assert pipeline._kept_close(_pace(), _Cache(), "k", script, "remote:slow") == script


def test_a_browse_row_is_left_to_its_own_clock(monkeypatch):
    import episode_length as L
    import pipeline

    _voices(monkeypatch, slow=131)
    script = _sentences(20)
    kind = sorted(L.COVERED_KINDS)[0]
    assert pipeline._kept_close(_pace(), _Cache(kind), "k", script, "slow") == script
    assert pipeline._kept_close(_pace(), _Cache("prefetch"), "k", script, "slow") == script


def test_off_a_kept_script_is_played_as_it_was(monkeypatch):
    import pipeline

    _voices(monkeypatch, slow=131)
    monkeypatch.setattr(pipeline, "settings",
                        dataclasses.replace(pipeline.settings, close_reserve=False))
    script = _sentences(20)
    assert pipeline._kept_close(_pace(), _Cache(), "k", script, "slow") == script


def test_keep_close_is_the_writer_s_order():
    import episode_length as L

    assert L.keep_close([10, 10, 10], 30) == [0, 1, 2]
    assert L.keep_close([10, 10, 10, 10, 5, 5], 30) == [0, 1, 4, 5]
    assert L.keep_close([20, 10, 30], 25) == [0]     # a close that cannot fit
    assert L.keep_close([10, 10, 12], 25) == [1, 2]  # the close before the body
    assert L.keep_close([10, 10, 20], 25) == [2]     # a one-sentence close


def test_the_voice_rate_is_its_measure_times_its_speed(monkeypatch):
    import episode_length as L

    cfg = dict(L.config())
    cfg.update(voice_wpm=150, voice_wpm_by_voice={"a": 120}, voice_speed={"a": 1.5})
    assert L.voice_rate("remote:a", cfg) == 180.0
    assert L.voice_rate("b", cfg) == 150.0


# -- P3.3: the prose frame, measured ------------------------------------------
def test_a_framed_prose_script_is_measured_part_by_part():
    import structured_script

    lede = "The Fed held rates at four and a quarter percent on Wednesday."
    nut = "Two governors dissented, the first split in a decade."
    body = ("Inflation cooled to two point nine percent in November. "
            "Hiring slowed for a third month.\n\nMarkets had priced a cut.")
    close = "The next meeting is in March."
    record = structured_script.prose_record(
        "\n\n".join([lede, nut, body, close]) + "\n<<TITLE: x>>", trimmed_words=12)
    assert record["framed"] and record["paragraphs"] == 5
    assert record["lede"]["sentences"] == 1 and record["nut_graf"]["sentences"] == 1
    assert record["body"] == {"sentences": 3, "words": record["body"]["words"],
                              "paragraphs": 2}
    assert record["close"]["sentences"] == 1
    assert record["trimmed_words"] == 12 and record["repeats"] == 0
    assert record["over_limit"] == 0


def test_a_close_that_retells_the_lede_is_a_repeat_and_long_ones_are_over():
    import structured_script

    lede = "The Federal Reserve held interest rates steady on Wednesday afternoon."
    retold = "The Federal Reserve held interest rates steady on Wednesday, again."
    long_one = " ".join(["word"] * 60) + "."
    text = "\n\n".join([lede, "Nut here today.", long_one, retold])
    record = structured_script.prose_record(text)
    assert record["repeats"] == 1
    assert record["long_sentences"] == 1 and record["over_limit"] >= 1


def test_unframed_prose_says_so():
    import structured_script

    record = structured_script.prose_record("One. Two. Three.")
    assert record["framed"] is False and record["paragraphs"] == 1


def test_the_reader_puts_the_frame_on_the_length_record():
    plan = _plan()
    notes = ScriptNotes()
    script = _sentences(int(plan.word_budget * 1.4) // 15)
    text = " ".join(script[:2]) + "\n\n" + script[2] + "\n\n" + " ".join(
        script[3:-2]) + "\n\n" + " ".join(script[-2:])
    reader = sg._ScriptReader(plan, notes)
    _read(reader, text)
    structure = notes.length["structure"]
    assert structure["framed"] and structure["mode"] == "prose"
    assert structure["trimmed_words"] == reader.trimmed_words > 0


# -- P3.2: the writer is told what the code does -------------------------------
@pytest.mark.before_ear
def test_the_writer_is_told_the_close_is_kept(monkeypatch):
    text = sg.selected_structure(225)
    assert "Past 225 words the body is cut from the bottom" in text
    assert "blank line between the parts" in text
    assert "voice stops at it" not in text
    monkeypatch.setattr(sg, "settings", dataclasses.replace(sg.settings, close_reserve=False))
    assert sg.selected_structure(225).endswith("The time is a ceiling: the\nvoice stops at it.")
    assert "resolving early is rare" in sg.build_prompt(sg.plan_episode("a topic", 1.5))
