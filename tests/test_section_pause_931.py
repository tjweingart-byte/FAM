"""The structure is heard (PROBLEMS.md §931, P5.1 and P5.4, rule:section-gap).

A paragraph, the nut graf and the close each start a section. The reader
passes that on (`SectionStart`, a `str` that rides the stream as `Repair`
does); `SpeechAssembler` never merges a chunk across one; the pipeline puts
`SECTION_GAP` of silence before it instead of the sentence gap; and an
episode ends on a 1.5 s breath, not up to 6 s of nothing.

No key and no voice: the reader is fed text, the engine is the debug one.
"""
from __future__ import annotations

import asyncio
import dataclasses
import json

import pytest

import episode_length as L
import pipeline as P
import script_generator as sg
import structured_script as S
from audio_utils import PaceController, pcm_duration
from script_generator import SectionStart, ScriptNotes, starts_section
from speech_assembly import AssemblyPolicy, SpeechAssembler
from tts import DebugEngine


def _read(reader, text: str, step: int = 7) -> list:
    out = []
    for i in range(0, len(text), step):
        out += reader.feed(text[i:i + step])
    return out + reader.finish()


# --- the reader --------------------------------------------------------------

def test_a_blank_line_starts_a_section_and_the_first_sentence_never_does():
    reader = sg._ScriptReader(sg.plan_episode("why did the fed hold rates", 1.5), ScriptNotes())
    said = _read(reader, "Rates held at four percent on Wednesday. The vote was close.\n\n"
                         "Inflation is still above target. Wages are rising.\n\n"
                         "The next meeting is in March.")
    starts = [str(s) for s in said if starts_section(s)]
    assert starts == ["Inflation is still above target.", "The next meeting is in March."]
    assert not starts_section(said[0])
    assert [str(s) for s in said][1] == "The vote was close."


def test_a_blank_line_split_across_events_still_counts():
    reader = sg._ScriptReader(sg.plan_episode("why did the fed hold rates", 1.5), ScriptNotes())
    said = _read(reader, "Rates held at four percent on Wednesday.\n\nThe vote was close.", step=1)
    assert [starts_section(s) for s in said] == [False, True]


def test_one_paragraph_has_no_section_starts():
    reader = sg._ScriptReader(sg.plan_episode("why did the fed hold rates", 1.5), ScriptNotes())
    said = _read(reader, "Rates held on Wednesday. The vote was close. March is next.")
    assert not any(starts_section(s) for s in said)


def _structured_plan():
    plan = sg.plan_episode("eagles giants", 1.5, search=False)
    return dataclasses.replace(plan, structured=True, length_kind="myfam",
                               length_mode="content_driven")


def _doc():
    return {"angle": "The win puts them top of the division.",
            "lede": "The Eagles beat the Giants 24-17 on Sunday. It was their fifth straight win.",
            "nut_graf": "That puts them first in the East. One more win clinches the division.",
            "body_points": ["the defence", "the schedule"],
            "body": ["The defence held the Giants to 61 rushing yards. Nobody ran on them.",
                     "Philadelphia's last three games are at home."],
            "close": "They play Dallas on December 21."}


@pytest.mark.parametrize("fmt", ["json", "tags"])
def test_a_structured_script_starts_a_section_at_the_nut_each_paragraph_and_the_close(fmt, monkeypatch):
    from config import settings
    monkeypatch.setattr(S, "tagged", lambda *a: fmt == "tags")
    doc = _doc()
    if fmt == "json":
        text = json.dumps(doc)
    else:
        text = (f"<angle>{doc['angle']}</angle><lede>{doc['lede']}</lede>"
                f"<nut>{doc['nut_graf']}</nut><points>a; b</points><body>"
                + "".join(f"<p>{p}</p>" for p in doc["body"])
                + f"</body><close>{doc['close']}</close>")
    text += "\n<<TITLE: Eagles top the East>>"
    said = _read(sg._ScriptReader(_structured_plan(), ScriptNotes()), text)
    starts = [str(s) for s in said if starts_section(s)]
    assert starts == ["That puts them first in the East.",
                      "The defence held the Giants to 61 rushing yards.",
                      "Philadelphia's last three games are at home.",
                      "They play Dallas on December 21."]
    assert settings is not None


@pytest.mark.before_ear
def test_the_close_after_a_cut_body_is_its_own_section():
    plan = sg.plan_episode("why did the fed hold rates", 1.5)
    reader = sg._ScriptReader(plan, ScriptNotes())
    words = ("harbour lantern copper meadow violin granite orchard falcon "
             "saddle prairie velvet thunder anchor").split()
    body = [f"Item{i} " + " ".join(words) + f" mark{i}." for i in range(40)]
    said = _read(reader, " ".join(body), step=37)
    assert reader.trimmed_words > 0
    assert str(said[-1]) == body[-1] or str(said[-2]) == body[-2]
    close_at = len(said) - 1 if str(said[-2]) != body[-2] else len(said) - 2
    assert starts_section(said[close_at])


# --- the assembler -----------------------------------------------------------

def _sentences(n, words=8, start=0):
    return [" ".join(f"w{start + i}x{j}" for j in range(words - 1)) + " end."
            for i in range(n)]


def test_no_chunk_spans_a_section_and_the_text_is_unchanged():
    asm = SpeechAssembler(policy=AssemblyPolicy(), clock=lambda: 0.0)
    a, b, c = _sentences(3, start=0), _sentences(3, start=10), _sentences(2, start=20)
    stream = a + [SectionStart(b[0])] + b[1:] + [SectionStart(c[0])] + c[1:]
    chunks = []
    for sentence in stream:
        chunks += asm.offer(sentence)
    chunks += asm.flush()
    assert asm.spoken_matches_source(chunks) is None
    for chunk in chunks:
        assert not any(starts_section(p) for p in chunk.parts[1:]), chunk.parts
    assert [c.starts_section for c in chunks if c.starts_section] == [True, True]
    assert chunks[0].parts == [a[0]], "the first chunk still has no size rule"


def test_a_section_start_survives_the_assemblers_strip():
    asm = SpeechAssembler(policy=AssemblyPolicy(), clock=lambda: 0.0)
    asm.offer("First one here.")
    out = asm.offer(SectionStart("  A new section starts.  "))
    out += asm.flush()
    assert out[-1].starts_section and out[-1].text == "A new section starts."


# --- the pipeline ------------------------------------------------------------

ENGINE = DebugEngine()


def _speak(gap: float, sentences: list) -> tuple:
    async def run():
        pipe = P.PodcastPipeline(generator=None, engine=ENGINE, cache=None)
        pace = PaceController(target_seconds=60.0, total_words=200,
                              sample_rate=ENGINE.sample_rate)
        stats = P.GenerationStats()
        total = 0
        for sentence in sentences:
            async for pcm in pipe._speak_one(sentence, pace, stats):
                total += len(pcm)
        return stats, pcm_duration(total, ENGINE.sample_rate)

    original = P.settings
    P.settings = dataclasses.replace(original, section_gap=gap)
    try:
        return asyncio.run(run())
    finally:
        P.settings = original


def test_a_section_start_is_heard_as_a_pause_and_counted():
    plain = ["One two three four.", "Five six seven eight.", "Nine ten eleven twelve."]
    marked = [plain[0], SectionStart(plain[1]), plain[2]]
    stats0, base = _speak(0.35, plain)
    stats1, paused = _speak(0.35, marked)
    assert paused - base == pytest.approx(0.35 - P.SENTENCE_GAP, abs=0.01)
    assert stats1.section_pause_seconds == pytest.approx(0.23, abs=0.01)
    assert stats0.section_pause_seconds == 0.0


def test_section_gap_at_the_sentence_gap_is_todays_delivery():
    marked = ["One two three four.", SectionStart("Five six seven eight.")]
    stats, seconds = _speak(0.12, marked)
    _, base = _speak(0.12, [str(s) for s in marked])
    assert seconds == pytest.approx(base, abs=0.001)
    assert stats.section_pause_seconds == 0.0


def test_no_pause_before_the_first_word():
    stats, seconds = _speak(0.5, [SectionStart("One two three four.")])
    _, base = _speak(0.5, ["One two three four."])
    assert seconds == pytest.approx(base, abs=0.001)


# --- the numbers -------------------------------------------------------------

def test_the_tail_is_a_breath_and_the_words_get_the_time_back():
    assert P.MAX_TAIL_SILENCE == 1.5
    s = L.structure("myfam")
    assert s.non_script_audio_seconds == 5
    assert s.script_cap_words == 300


def test_the_setting_is_copied_everywhere():
    from config import Settings
    assert Settings().section_gap == pytest.approx(0.35)
    assert "SECTION_GAP=0.35" in open(".env.example").read()


def test_admin_can_hear_the_pauses(monkeypatch):
    import expression_trial as E

    async def say(text, slug, generation):
        return b"\x01\x00" * int(24000 * 0.5), 24000

    monkeypatch.setattr(E, "_say", say)
    monkeypatch.setattr(E, "voice_for", lambda v="": "house")
    out = asyncio.run(E.take_pauses(0.35, 1.5))
    chunks = sum(len(E.chunks(s)) for s in E.PAUSE_SECTIONS)
    expected = chunks * (0.5 + 0.12) + 2 * (0.35 - 0.12) + (1.5 - 0.12)
    assert out["seconds"] == pytest.approx(expected, abs=0.1)
    assert out["audio"].startswith("data:audio/wav;base64,")


def test_a_chunk_that_opens_a_section_is_heard_after_a_pause():
    async def run(opens):
        pipe = P.PodcastPipeline(generator=None, engine=ENGINE, cache=None)
        pace = PaceController(target_seconds=60.0, total_words=200,
                              sample_rate=ENGINE.sample_rate)
        stats = P.GenerationStats()
        asm = SpeechAssembler(policy=AssemblyPolicy(), clock=lambda: 0.0)
        chunks = asm.offer("One two three four.")
        second = SectionStart("Five six seven eight.") if opens else "Five six seven eight."
        chunks += asm.offer(second) + asm.flush()
        total = 0
        for chunk in chunks:
            async for pcm in pipe._speak_chunk(chunk, pace, stats):
                total += len(pcm)
        return stats, pcm_duration(total, ENGINE.sample_rate)

    original = P.settings
    P.settings = dataclasses.replace(original, section_gap=0.35)
    try:
        stats, paused = asyncio.run(run(True))
        _, base = asyncio.run(run(False))
    finally:
        P.settings = original
    assert paused - base == pytest.approx(0.23, abs=0.01)
    assert stats.section_pause_seconds == pytest.approx(0.23, abs=0.01)


def test_the_pause_is_counted_against_the_time_left():
    """A sentence that fits only without its pause is not said (§931): the
    pause would otherwise buy an overrun past the grace."""
    async def run(opens):
        pipe = P.PodcastPipeline(generator=None, engine=ENGINE, cache=None)
        pace = PaceController(target_seconds=10.0, total_words=40,
                              sample_rate=ENGINE.sample_rate)
        stats = P.GenerationStats()
        stats.sentences = 1
        wpm = pace.next_wpm()
        # Exactly what is left plus the grace, without the pause.
        words = int((pace.remaining_seconds + P.OVERRUN_GRACE - P.SENTENCE_GAP) * wpm / 60.0)
        text = " ".join(["word"] * words) + "."
        sentence = SectionStart(text) if opens else text
        async for _ in pipe._speak_one(sentence, pace, stats):
            pass
        return stats

    original = P.settings
    P.settings = dataclasses.replace(original, section_gap=1.0)
    try:
        assert not asyncio.run(run(False)).truncated
        assert asyncio.run(run(True)).truncated
    finally:
        P.settings = original
