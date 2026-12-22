"""Does this take sound like the rest of the episode? Asked of every take.

Packet 4 of the voice quality plan (PROBLEMS.md §978). Every chunk is a
separate performance, and nothing compared one with the next. With `VOICE_GATE`
on, `pipeline._matched` hands each take here before anything else is done to
it. A take fails for:

* **pitch**: its median more than `PITCH_GATE` semitones from the median of
  the takes already accepted;
* **pace**: more than `PACE_GATE` from theirs, *as it will be heard* -
  `pace_level` stretches a take back by up to `PACE_LEVEL_MAX`, so with that on
  only what it cannot reach is a fault;
* **words**: content words missing, said twice or swapped, when the worker
  wrote down what it heard (`voice_worker/transcribe.py`);
* **junk**: a stray sound cut off from the speech at either end.

A **suspected pitch pop**, the plan's fifth check, is counted and fails nothing:
it marked 24 of 48 takes nobody has called bad, and clean recordings of a
person too, so it would have half of every episode read again for no reason.
(A held, squealing note is a different thing, and `squeal.py` on the worker
still answers it.)

A failing take is asked for again from another seed, `VOICE_GATE_RETAKES` times
at most, and the one with the least wrong is used: never silence, never other
words. An episode that had to keep a failing take says so on /admin once.

The first take has nothing to be compared with, and a take with under
`ENOUGH_SPEECH` seconds of speech is too short for its middle pitch or pace to
mean much: both are judged on their own words and ends only.

Pure measurement (`voice_numbers`); never raises to the pipeline.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from voice_numbers import (HOP, PACE_GATE, PITCH_GATE, from_pcm, level_db, runs,
                           said, speech, syllables, take)

#: Seconds of speech below which pitch and pace are not judged.
ENOUGH_SPEECH = 2.0
#: A sound this short, this far from the speech, at either end of a take.
JUNK_SECONDS, JUNK_APART = 0.35, 0.35
#: Audio a listener must still have in hand after a retake is made.
SPARE_SECONDS = 2.0
#: What each fault weighs when every attempt has one. Wrong words are worse
#: than any difference in tone; pitch and pace also count how far out they are.
WEIGHT = {"words": 100.0, "junk": 10.0, "pitch": 5.0, "pace": 5.0}

#: Words whose loss changes nothing a recogniser can be trusted to notice.
_SMALL = frozenset(
    "a an and are as at be but by for from had has have he her his i if in into is it "
    "its me my no not of off on or our out she so than that the their them then there "
    "they this to up us was we were what when which who will with you your".split())


def _words(text: str) -> list:
    spoken = said(text).lower().replace("'", "").replace("\u2019", "")
    # A recogniser writes "2.5" for "two and a half".
    spoken = re.sub(r"\band a half\b", "point five", spoken)
    return re.findall(r"[a-z]+", spoken)


def _content(words: list) -> list:
    return [w for w in words if w not in _SMALL]


def word_faults(text: str, transcript: str) -> dict:
    """Content words the recogniser did not hear, heard twice, or heard as
    something else. `text` in its ordinary spelling, not the respelling.

    A recogniser spells a name it does not know its own way and splits or joins
    words, so a swap counts only when the two do not even look alike, and never
    at a name. Leaving those out misses some real errors; counting them would
    retake every episode with a foreign name in it."""
    a, b = _words(text), _words(transcript)
    names = {w.lower() for w in re.findall(r"(?<![.!?]\s)(?<!^)\b([A-Z][\w'\u2019-]+)", text)}
    names = {p for n in names for p in re.findall(r"[a-z]+", n.replace("'", ""))}
    out: dict = {"missing": [], "repeated": [], "swapped": []}
    for op, i, j, k, m in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        gone, new = a[i:j], b[k:m]
        if op == "delete" and _content(gone):
            out["missing"].append(" ".join(gone))
        elif op == "insert" and _content(new):
            near = a[max(0, i - len(new) - 2): i + len(new) + 2]
            if all(w in near for w in _content(new)):
                out["repeated"].append(" ".join(new))
        elif op == "replace" and _content(gone) and not names & set(gone):
            if SequenceMatcher(None, "".join(gone), "".join(new)).ratio() < 0.5:
                out["swapped"].append([" ".join(gone), " ".join(new)])
    return {k: v for k, v in out.items() if v}


def junk(x, rate: int, voiced: str = "") -> list:
    """Which ends carry a brief sound cut off from the speech. Not an end whose
    own words are that brief: "Twice." after a full stop is what was asked for."""
    found = runs(speech(level_db(x, rate)))
    phrases = [p for p in re.split(r"[.?!,;:]+", voiced) if re.search(r"\w", p)]
    brief = [syllables(p) <= 2 for p in (phrases[:1] + phrases[-1:])] or [False, False]
    out = []
    if len(found) > 1:
        (a, b), (c, _) = found[0], found[1]
        if (b - a) * HOP < JUNK_SECONDS and (c - b) * HOP > JUNK_APART and not brief[0]:
            out.append("start")
        (_, b), (c, d) = found[-2], found[-1]
        if (d - c) * HOP < JUNK_SECONDS and (c - b) * HOP > JUNK_APART and not brief[1]:
            out.append("end")
    return out


def _middle(values: list, near: float) -> float:
    """The running median, or with an even number of takes whichever of the
    middle two is nearer: halfway between two takes that disagree is nobody's
    voice, and a take matching either would fail against it."""
    return min((statistics.median_low(values), statistics.median_high(values)),
               key=lambda v: abs(v - near))


@dataclass
class Judged:
    """One take's numbers and what is wrong with it."""
    pitch: float | None = None
    pace: float | None = None
    pops: int = 0
    faults: dict = field(default_factory=dict)

    @property
    def cost(self) -> float:
        return sum(WEIGHT[name] + (abs(value) * 10 if name in ("pitch", "pace") else 0)
                   for name, value in self.faults.items())


@dataclass
class Gate:
    """One episode's: hand it each take as it is made."""
    #: How much of a pace difference is stretched away afterwards.
    levelled: float = 0.0
    pitches: list = field(default_factory=list)
    paces: list = field(default_factory=list)
    #: What this episode's gate did, for the log, /admin and the ledger.
    takes: int = 0
    failed: int = 0
    retakes: int = 0
    kept_failing: int = 0
    unheard: int = 0
    pops: int = 0
    retake_seconds: float = 0.0
    kinds: dict = field(default_factory=dict)
    #: The worker ignored a seed: asking again would give the same take.
    stuck: bool = False

    def judge(self, pcm: bytes, rate: int, voiced: str, text: str = "",
              transcript: str | None = None) -> Judged:
        """`voiced` is what the voice was handed (its syllables are counted);
        `text` the same words as they are spelt, for the recogniser."""
        x = from_pcm(pcm)
        m = take(x, rate, voiced)
        out = Judged()
        if m.get("speech_seconds", 0) >= ENOUGH_SPEECH:
            out.pitch, out.pace = m.get("pitch"), m.get("syllables_a_second")
        if out.pitch is not None and self.pitches:
            off = out.pitch - _middle(self.pitches, out.pitch)
            if abs(off) > PITCH_GATE:
                out.faults["pitch"] = round(off, 2)
        if out.pace and self.paces:
            off = out.pace / _middle(self.paces, out.pace) - 1
            if abs(off) > PACE_GATE + self.levelled:
                out.faults["pace"] = round(off, 3)
        out.pops = len(m.get("pops", ()))
        if ends := junk(x, rate, voiced):
            out.faults["junk"] = ends
        if transcript is not None and (wrong := word_faults(text or voiced, transcript)):
            out.faults["words"] = wrong
        return out

    def accept(self, judged: Judged) -> None:
        """This take is the one used: later ones are held against it too."""
        self.pops += judged.pops
        if judged.pitch is not None:
            self.pitches.append(judged.pitch)
        if judged.pace:
            self.paces.append(judged.pace)

    def summary(self) -> dict:
        return {"takes": self.takes, "failed": self.failed, "retakes": self.retakes,
                "kept_failing": self.kept_failing, "unheard": self.unheard, "pops": self.pops,
                "retake_seconds": round(self.retake_seconds, 1), "kinds": dict(self.kinds)}
