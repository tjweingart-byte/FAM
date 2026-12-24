"""Only speakable text reaches the voice (PROBLEMS.md §974, Packet 1).

A script's own label is never said, a record is read as a record, and what
the voice was sent is kept beside the audio. The first two are behind
`VOICE_SPEAKABLE_TEXT`, on since §994.
"""
from __future__ import annotations

import asyncio
import dataclasses
from pathlib import Path

import pytest

import cache as cache_mod
import config
import pipeline as P
import pipeline_errors
import spoken_text as T
from audio_utils import PaceController
from script_generator import SectionStart, starts_section
from tts import DebugEngine

ENGINE = DebugEngine()
LABELS = ["The angle.", "Angle.", "Lede.", "The lede.", "Nut graf.", "Nut graph.",
          "The nut graf.", "Nut paragraph.", "Body.", "The body.", "Body points.",
          "Body paragraph 2.", "Close.", "The close.", "Closing.", "Kicker.",
          "Outro.", "Intro.", "Conclusion.", "THE ANGLE.", '"The close."']


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(config, "settings",
                        dataclasses.replace(config.settings, speakable_text=True))


@pytest.fixture
def off(monkeypatch):
    monkeypatch.setattr(config, "settings",
                        dataclasses.replace(config.settings, speakable_text=False))


def test_it_is_on_copied_where_settings_are_and_0_is_the_way_back(off):
    assert config.Settings().speakable_text is True       # §994
    assert "\nVOICE_SPEAKABLE_TEXT=1\n" in Path(".env.example").read_text()
    assert T.speakable("They are 5-9.") == "They are five to nine."


@pytest.mark.parametrize("label", LABELS)
def test_a_label_is_not_a_sentence(label):
    assert T.without_label(label) == ""


@pytest.mark.parametrize("name", ["angle", "lede", "nut_graf", "nutgraf", "nut_graph",
                                  "nut_paragraph", "body", "body_points", "body_paragraphs",
                                  "body_text", "close", "closing", "conclusion", "kicker",
                                  "intro", "outro"])
def test_the_structured_scripts_own_part_names_are_known(name):
    import structured_script as S

    assert name in S.ALIASES
    assert T.without_label(name.replace("_", " ").capitalize() + ".") == ""


@pytest.mark.parametrize("sentence", [
    "The angle of the shot was tight.", "The close was 48,000.", "Close the door.",
    "At the close, the Dow was up.", "The close: 48,000, a record.", "The end.",
    "The lead.", "They found the body.", "Points win prizes.", "Body armour: useless.",
    "The conclusion was plain.", "Closing time came early.", "No.", "",
])
def test_a_storys_own_words_are_left_alone(sentence):
    assert T.without_label(sentence) == sentence


def test_a_label_in_front_of_a_sentence_goes_and_the_sentence_stays():
    assert T.without_label("Angle: dallas is back.") == "Dallas is back."
    assert T.without_label("The nut graf: It matters now.") == "It matters now."


@pytest.mark.parametrize("text,said", [
    ("They are 5-9.", "They are five and nine."),
    ("The Cowboys are now 5-9 and out of it.", "The Cowboys are now five and nine and out of it."),
    ("Dallas fell to 5-9.", "Dallas fell to five and nine."),
    ("Boston improved to 10-3-2 with the win.", "Boston improved to ten, three and two with the win."),
    ("They're 5-9 this season.", "They're five and nine this season."),
    ("The Kansas City Chiefs are 9-4 after beating Denver.",
     "The Kansas City Chiefs are nine and four after beating Denver."),
    ("Dallas lost again, falling to 5-9.", "Dallas lost again, falling to five and nine."),
    ("Denver won to improve to 11-3.", "Denver won to improve to eleven and three."),
    ("After a 5-9 start they won.", "After a five and nine start they won."),
])
def test_a_record_is_read_as_one(on, text, said):
    assert T.speakable(text) == said


@pytest.mark.parametrize("text", [
    "Dallas won 30-23.", "Dallas beat Arsenal 3-1 this season.", "They were 3-1 up.",
    "They are 3-1 up at the half.", "The odds are 5-2.", "It is 3-1.", "A 12-5 run sealed it.",
    "They went on a 12-5 run.", "The vote was 5-4.", "The final scores are 3-1 and 2-0.",
    # The first version misread every one of these (found in review).
    "The teams are 1-1 after 90 minutes.", "The sides are 1-1 and heading to extra time.",
    "Their lead fell to 2-1.", "His odds fell to 5-2.", "Odds fell to 5-2.",
    "The count moved to 3-2.", "The ratio improved to 3-1.", "They are 50-50 on it.",
    "They are 50-50.", "The children are 5-9.", "Tickets are 10-15.", "Prices are 20-30 with tax.",
    "Temperatures are 40-45 on Monday.", "The deficit dropped to 3-2 after the goal.",
    "The aggregate moved to 4-3.", "Support fell to 45-50.", "Boston are 2-1 after an hour.",
    "The Reds are 2-1 on aggregate.", "The Reds are 2-1 after an hour.",
    "The justices are 5-4 against.", "They won a 3-1 game.", "The series is 2-2.",
])
def test_a_score_is_still_a_score(on, text):
    assert " to " in T.speakable(text) and T.speakable(text) == _off(text)


def _off(text):
    held, T.strict = T.strict, lambda: False
    try:
        return T.speakable(text)
    finally:
        T.strict = held


async def _replayed(script, store=None, key="k"):
    pipe = P.PodcastPipeline(generator=None, engine=ENGINE, cache=store)
    pace = PaceController(target_seconds=60.0, total_words=200, sample_rate=ENGINE.sample_rate)
    stats = P.GenerationStats(audio_key=key)
    pcm = bytearray()
    async for piece in pipe._speak_pump(pipe._pump_for(P._replay(script), stats, pace), pace, stats):
        pcm.extend(piece)
    await pipe._keep_audio(bytes(pcm), stats) if store is not None else None
    return pipe, stats


SCRIPT = ["Dallas is out of the playoffs.", "The angle.", "They are 5-9.", "The close.",
          "They play Washington on Thursday."]


@pytest.mark.parametrize("architecture", ["phase6", "legacy"])
def test_no_label_is_voiced_captioned_or_counted(on, monkeypatch, architecture):
    monkeypatch.setattr(P, "settings",
                        dataclasses.replace(P.settings, streaming_pipeline=architecture))
    recorded = []
    monkeypatch.setattr(pipeline_errors, "record", lambda *a, **k: recorded.append(a))
    _, stats = asyncio.run(_replayed(SCRIPT))
    assert stats.script == [SCRIPT[0], SCRIPT[2], SCRIPT[4]]
    sent = " ".join(s["text"] for s in stats.sent)
    assert "angle" not in sent and "close" not in sent and "five and nine" in sent
    assert sum(s["sentences"] for s in stats.sent) == stats.sentences == 3
    assert sum("label" in str(a) for a in recorded) == 2


def test_off_the_voice_is_given_what_it_was(off):
    _, stats = asyncio.run(_replayed(SCRIPT))
    assert stats.script == SCRIPT and "angle" in " ".join(s["text"] for s in stats.sent)


def test_a_label_that_opened_a_section_hands_its_pause_on():
    async def run():
        script = ["One two three.", SectionStart("The close."), "Four five six."]
        return [s async for s in P._without_labels(P._replay(script))]

    said = asyncio.run(run())
    assert said == ["One two three.", "Four five six."]
    assert [starts_section(s) for s in said] == [False, True]


@pytest.mark.parametrize("make", [cache_mod.SqliteScriptCache, None])
def test_what_was_sent_is_kept_and_the_audio_still_plays(on, tmp_path, make):
    """A kept script from before §974 holds the label; its audio does not.
    Were that "other words" (§868), every play would be voiced again."""
    store = make(str(tmp_path / "s.db")) if make else cache_mod.MemoryScriptCache()
    store.put("k", SCRIPT, 3600, "q", "", 1.5, "", "", "", "T", summary="", origin="startup")
    pipe, stats = asyncio.run(_replayed(SCRIPT, store))
    assert stats.audio == "kept"
    voice = pipe._audio_voice()
    assert store.get_audio("k", voice, ENGINE.sample_rate) is not None
    assert store.sent("k", voice) == stats.sent and stats.sent[0]["at"] == 0.0


def test_other_words_are_still_other_words():
    assert cache_mod._other_words(["A different story."], SCRIPT)
    assert not cache_mod._other_words(SCRIPT, SCRIPT)
