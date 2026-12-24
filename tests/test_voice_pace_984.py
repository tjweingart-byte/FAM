"""§984, Packet 9: a voice that feels slow at 1x, heard five ways."""
from __future__ import annotations

import asyncio
import re

import pytest

import episode_length
import expression_trial as X
import reference_takes
import voice_bank
from tests.test_finishing_983 import RATE, voice
from tests.test_reference_takes_982 import YES, bank, speech, take, wav  # noqa: F401


@pytest.fixture
def said(bank, take, monkeypatch):  # noqa: F811
    bank.add("arthur", "Arthur", take, YES)
    bank.add("filip-english", "Filip", take, YES)
    asked = []

    async def say(text, slug, generation, ask=None):
        held = voice_bank._tried(slug)
        asked.append((slug, held and held[0]))
        hush = b"\0\0" * int(.25 * RATE)              # as a real clip carries
        return hush + voice(5) + hush, RATE

    monkeypatch.setattr(X, "_say", say)
    return asked


def hear(pace, voice_="filip-english"):
    return asyncio.run(X.take_pace(voice_, pace))


def test_five_paces_of_one_reading(said, take):  # noqa: F811
    made = {p: hear(p) for p in X.PACES}
    assert len({m["audio"] for m in made.values()}) >= 4
    assert all(m["voice"] == "filip-english" and m["talking"] for m in made.values())
    long = {p: m["seconds"] for p, m in made.items()}
    assert long["stretched"] < long["now"] < long["pauses"] < long["was"]
    assert made["stretched"]["talking"] > made["now"]["talking"] > made["pauses"]["talking"]


def test_only_the_quicker_way_copies_a_quicker_recording_and_keeps_none(said, take, bank):  # noqa: F811
    hear("now"), hear("stretched")
    assert {slug for slug, _ in said} == {"filip-english"}
    said.clear()
    hear("recording")
    assert all(slug.startswith("trying-") for slug, _ in said)
    x, rate = reference_takes.pcm_of(said[0][1])
    was, _ = reference_takes.pcm_of(take)
    assert len(was) / len(x) == pytest.approx(X.QUICKER_RECORDING, rel=.03)
    assert bank.recording("filip-english")[0] == take and len(bank.voices()) == 2


def test_a_voice_with_its_own_speed_keeps_it(said, bank, take, monkeypatch):  # noqa: F811
    heard = []
    real = X.take

    async def seen(**asked):
        heard.append(asked["speed"])
        return await real(**asked)

    monkeypatch.setattr(X, "take", seen)
    bank.add("ellie-scottish", "Ellie", take, YES)
    hear("now", "ellie-scottish"), hear("was", "ellie-scottish"), hear("now", "arthur"), hear("now")
    assert heard == [episode_length.voice_speed("ellie-scottish"), 1.0, 1.0, 1.12]


def test_what_cannot_be_tried_says_so(said):
    with pytest.raises(X.TrialError):
        hear("shiny")
    with pytest.raises(X.TrialError):
        hear("now", "nobody")
    with pytest.raises(X.TrialError):
        X._quicker("")


def test_the_page_offers_the_five_and_the_app_starts_at_1x():
    page = open("admin_ui/tracker.html", encoding="utf-8").read()
    assert all(f'["{p}", "' in page for p in X.PACES)
    index = open("static/index.html", encoding="utf-8").read()
    assert re.search(r'var SPEED_DEFAULT = "1x"', index)
    phone = open("ios/FAM/FAM/Player.swift", encoding="utf-8").read()
    assert "rate = saved > 0 ? saved : 1\n" in phone
