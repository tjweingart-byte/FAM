"""What the voice still misread, and the cost model (PROBLEMS.md §985).

The audio plan of 2026-12-22 asked for a normaliser. One exists
(`spoken_text.py`); these are the shapes in the plan, and beside it, that it
got wrong. All behind `VOICE_SPEAKABLE_TEXT`, on since §994.
"""
from __future__ import annotations

import dataclasses
import importlib.util
from pathlib import Path

import pytest

import config
import financials
import metering
import spoken_text as T

RIGHT = [
    ("It cost $0.35.", "It cost thirty-five cents."),
    ("It earned $1.05 a share.", "It earned one dollar and five cents a share."),
    ("Gas is $3.12.", "Gas is three dollars twelve."),
    ("Gas is $3.459 a gallon.", "Gas is three point four five nine dollars a gallon."),
    ("Up 2.5¢.", "Up two point five cents."),
    ("1-2¢ a mile", "one to two cents a mile"),
    ("a $0.35 dividend", "a thirty-five cent dividend"),
    ("a $4.2 billion deal", "a four point two billion dollar deal"),
    ("a $4 billion in new money", "a four billion dollars in new money"),
    ("He raised $4.2 billion.", "He raised four point two billion dollars."),
    ("$3-$4 billion", "three to four billion dollars"),
    ("$3 to $4 billion", "three to four billion dollars"),
    ("$900 million-$1.2 billion", "nine hundred million to one point two billion dollars"),
    ("$3.459-$3.519", "three point four five nine dollars to three point five one nine dollars"),
    ("$3.50-$4.25", "three dollars fifty to four dollars twenty-five"),
    ("On Dec. 3 he left.", "On December third he left."),
    ("on March 5, 2026, he", "on March fifth, twenty twenty-six, he"),
    ("Dec. 3-5", "December third to fifth"),
    ("Between Sept. 9 and 12, rain fell.", "Between September ninth and twelfth, rain fell."),
    ("He hit .312.", "He hit three twelve."),
    ("batting .305", "batting three oh five"),
    ("a .500 team", "a five hundred team"),
    ("It fell .25 percent.", "It fell point two five percent."),
    (".125 inches", "point one two five inches"),
    ("The Dow, -0.4%, slipped.", "The Dow, minus zero point four percent, slipped."),
    ("the #1 seed", "the number one seed"),
    ("4½ percent", "four and a half percent"),
    ("a lap of 1:27.4", "a lap of one twenty-seven point four"),
    ("CO2 fell", "C O two fell"),
    ("Apple (NASDAQ: AAPL) rose.", "Apple rose."),
    ("MSFT rose.", "Microsoft rose."),
    # Found by trying to break it before it was switched on (§994).
    ("a .45 caliber pistol", "a forty-five caliber pistol"),
    ("a .22 rifle", "a twenty-two rifle"),
    ("It raised US$5 million.", "It raised five million dollars."),
    ("She ran 2:01:09.", "She ran two hours, one minute and nine seconds."),
    ("It took 3:00:00.", "It took three hours."),
    ("The Dallas Cowboys are 5-8 after a 36-10 loss.",
     "The Dallas Cowboys are five and eight after a thirty-six to ten loss."),
]

#: Each looks like one of the shapes and is not one.
NOT_THAT = [
    ("It rose $3 to $47.20.", "It rose three dollars to forty-seven dollars twenty."),
    ("In December 12 teams left.", "In December twelve teams left."),
    ("On March 5 percent rose.", "On March five percent rose."),
    ("In May 3-1 was the score.", "In May three to one was the score."),
    ("April 2026", "April twenty twenty-six"),
    ("He may 5 times.", "He may five times."),
    ("It won 27-24.", "It won twenty-seven to twenty-four."),
    ("3 -4%", "three to four percent"),
    ("It cost $5.50.", "It cost five dollars fifty."),
    ("a .45 share", "a point four five share"),
    ("The teams are 1-1 after 90 minutes.", "The teams are one to one after ninety minutes."),
    ("at 1:07 p.m. on", "at one oh seven P M on"),
    ("$0.5 billion", "zero point five billion dollars"),
    ("NASA (NASA)", "Nasa (Nasa)"),
]


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(config, "settings",
                        dataclasses.replace(config.settings, speakable_text=True))


@pytest.mark.parametrize("written, said", RIGHT + NOT_THAT)
def test_it_is_said_as_a_person_would(on, written, said):
    assert T.speakable(written) == said
    assert T.residue(said) == []


@pytest.fixture
def off(monkeypatch):
    monkeypatch.setattr(config, "settings",
                        dataclasses.replace(config.settings, speakable_text=False))


def test_off_the_voice_is_handed_what_it_was(off):
    assert T.speakable("It cost $0.35 on Dec. 3.") == "It cost zero dollars thirty-five on December three."
    assert T.speakable("He hit .312.") == "He hit .312."


def _model():
    path = Path(__file__).resolve().parent.parent / "tools" / "cost_model.py"
    spec = importlib.util.spec_from_file_location("cost_model", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_cost_model_prices_an_episode_as_the_finance_sheet_does(capsys):
    M = _model()
    assert M.TEXT_NOW + M.gpu_episode() == pytest.approx(financials.NEW_EPISODE_USD, abs=0.0005)
    assert M.gpu_episode() == pytest.approx(
        90 / metering.SYNTHESIS_REALTIME_FACTOR / 3600 * metering.GPU_USD_PER_HOUR)
    M.main()
    assert "FAM's card, as today" in capsys.readouterr().out


def test_at_the_crossover_the_two_voices_cost_the_same():
    M = _model()
    for price in M.API.values():
        n = M.crossover(price)
        assert M.own_voice_month(n) == pytest.approx(n * M.api_episode(price), rel=0.001)


@pytest.mark.parametrize("written, said", [
    ("Up ½ point.", "Up one half point."),
    ("It fell ¼%.", "It fell one quarter percent."),
    ("It rose 4½% in May.", "It rose four and a half percent in May."),
    ("He is 6 ½ years old.", "He is six and a half years old."),
    ("Kept at 4 to 4-1/4 percent.", "Kept at four to four and a quarter percent."),
])
def test_fractions_beside_the_ones_section_980_reads(on, written, said):
    """`Main`'s mixed numbers and these, merged: "Up ½ point" lost its space
    and "4½%" its percent."""
    assert T.speakable(written) == said
