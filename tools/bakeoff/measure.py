"""What code can say about a take (the plan's section 6.6).

Reuses the voice plan's numbers (`voice_numbers.py`, checked against Praat).
The words come from Whisper small.en on this machine, so nothing is sent
anywhere to be judged. Whisper mishears too: **every arm is read by the same
one**, and a wrong name or figure is listed so an ear can settle it.

A gate with nothing measured says so. It never passes.
"""
from __future__ import annotations

import re
import statistics as S
import unicodedata
from difflib import SequenceMatcher

import numpy as np

import voice_numbers as N
from tools.bakeoff.corpus import switched

FIGURES_GATE, SPEED_GATE = 0.98, 1.3
PAUSE, WINDOW = 0.25, 1.5            # a join is looked for at a pause; seconds each side
JUMP_DB, JUMP_SEMITONES = 4.0, 3.5
EAR = "heteronyms"                   # a kind no transcript can judge
TAIL = 15.0                          # seconds listened to again when an ending is missing
LEAD = 0.3                           # seconds a player holds before it starts
_NUMBER = set("zero one two three four five six seven eight nine ten eleven twelve thirteen "
              "fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty "
              "sixty seventy eighty ninety hundred thousand million billion trillion point oh "
              "first second third fourth fifth sixth seventh eighth ninth tenth".split())
_UNIT = {"percent", "dollars", "dollar", "cents", "cent", "basis", "points"}


class Recogniser:
    """Whisper small.en, or None's worth of an answer when it is not here."""

    def __init__(self) -> None:
        from faster_whisper import WhisperModel

        self.model = WhisperModel("small.en", device="auto", compute_type="int8")

    def __call__(self, x: np.ndarray, rate: int) -> list:
        """[(word with the space before it, start, end)]: "47" and ",562" are
        one number, and only that space says so."""
        n = int(len(x) * 16000 / rate)
        at16 = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
        parts, _ = self.model.transcribe(at16, language="en", word_timestamps=True, beam_size=5,
                                         condition_on_previous_text=False)
        return [(w.word, round(w.start, 2), round(w.end, 2)) for p in parts for w in p.words]


def words(text: str) -> list:
    """Words as said, so "2.7%" and "two point seven percent" are the same."""
    from spoken_text import speakable

    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    # A telephone number is read a digit at a time, and written back as one.
    text = re.sub(r"\(?\b(\d{3})\)?[ -](\d{3})[ -](\d{4})\b", lambda m: " ".join("".join(m.groups())), text)
    text = re.sub(r"\b(\d{1,2})\.(\d\d) ?(?=[ap]\.?m\b)", r"\1:\2 ", text)     # 8.30pm
    text = re.sub(r"\$0?\.(\d\d)\b", lambda m: f"{int(m.group(1))} cents", text)
    with switched(speakable_text=True):
        said = speakable(text)
    said = said.lower().replace("'", "").replace("\u2019", "")
    said = re.sub(r"\bforth\b", "fourth", said)      # one sound; Whisper picks either (§995)
    said = re.sub(r"\band a half\b", "point five", said)
    said = re.sub(r"\ba (?=hundred|thousand|million|billion)", "one ", said)
    said = re.sub(r"\b(hundred|thousand|million) and (?=[a-z]+)",
                  lambda m: m.group(1) + " ", said)
    return re.findall(r"[a-z]+", said)


def aligned(asked: list, heard: list) -> tuple:
    """([how each asked word came out], errors): "right", "near" (Whisper's own
    spelling of it, or split differently) or "wrong"."""
    how, errors = ["right"] * len(asked), 0
    for op, i, j, k, m in SequenceMatcher(None, asked, heard, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        a, b = "".join(asked[i:j]), "".join(heard[k:m])
        if op == "replace" and a == b:
            continue
        errors += max(j - i, m - k)
        near = op == "replace" and SequenceMatcher(None, a, b).ratio() >= 0.6
        for n in range(i, j):
            how[n] = "near" if near else "wrong"
    return how, errors


def cut_off(asked: list, heard: list) -> bool:
    """Is the ending missing? Past the last words that match, less than half
    as much was said as was asked for. "My man" for "by then" is misheard, or
    mumbled, and counts as wrong words: nothing was cut."""
    blocks = SequenceMatcher(None, asked, heard, autojunk=False).get_matching_blocks()
    i, k = max(((b.a + b.size, b.b + b.size) for b in blocks if b.size), default=(0, 0))
    left = len("".join(asked[i:]))
    return left > 0 and len("".join(heard[k:])) * 2 < left


def ending_again(x: np.ndarray, rate: int, text: str, heard: list, recognise) -> list:
    """`heard`, with a missing ending listened for once more on its own.
    Whisper reads a long take in windows and can drop the last one, which looks
    exactly like a voice that stopped early."""
    if not cut_off(words(text), words("".join(w for w, _, _ in heard))):
        return heard
    start = max(0.0, len(x) / rate - TAIL)
    last = [(w, a + start, b + start) for w, a, b in recognise(x[int(start * rate):], rate)]
    if not last or cut_off(words(text), words("".join(w for w, _, _ in last))):
        return heard
    return [h for h in heard if h[2] <= last[0][1]] + last


def _figures(asked: list) -> list:
    """Index lists, one a figure: a run of number words and its unit. "One"
    alone is a word, not a figure."""
    out, run = [], []
    for n, w in enumerate(asked + [""]):
        if w in _NUMBER or (run and w in _UNIT):
            run.append(n)
        elif run:
            if any(asked[i] not in ("one", "first", "second", "point", "oh") for i in run):
                out.append(run)
            run = []
    return out


def _names(item: dict, asked: list) -> list:
    """Index lists, one a name: words written with a capital inside a sentence."""
    text = " ".join(item["sections"])
    found = {w.lower() for w in re.findall(r"(?<=[a-z,;] )([A-Z][a-z]{2,}[\w'\u2019-]*)", text)}
    found = {p for n in found for p in re.findall(r"[a-z]+", n.replace("'", "").replace("\u2019", ""))}
    return [[n] for n, w in enumerate(asked) if w in found]


def said_right(item: dict, text: str, heard: list) -> dict:
    """The words asked for beside the words heard."""
    asked, got = words(text), words("".join(w for w, _, _ in heard))
    how, errors = aligned(asked, got)
    figures, names = _figures(asked), _names(item, asked)
    bad_figures = [" ".join(asked[i] for i in f) for f in figures
                   if any(how[i] != "right" for i in f)]
    bad_names = [asked[n[0]] for n in names if how[n[0]] == "wrong"]
    return {"wer": round(errors / max(1, len(asked)), 4), "words": len(asked),
            "key": len(figures) + len(names), "key_wrong": len(bad_figures) + len(bad_names),
            "wrong": bad_figures + bad_names,
            "cut": cut_off(asked, got)}


def thirds(x: np.ndarray, rate: int, heard: list) -> dict:
    """How far level, pitch and pace wander between an episode's thirds."""
    size, rows = len(x) // 3, []
    for n in range(3):
        t = N.take(x[n * size:(n + 1) * size], rate)
        a, b = n * size / rate, (n + 1) * size / rate
        spoken = "".join(w for w, s, _ in heard if a <= s < b)
        rows.append((t.get("level_db"), t.get("pitch"),
                     N.syllables(N.said(spoken)) / t["speech_seconds"]
                     if spoken and t.get("speech_seconds") else None))
    def spread(values):
        return round(max(values) - min(values), 2) if None not in values else None
    level, pitch, pace = zip(*rows)
    return {"level_drift": spread(level), "pitch_drift": spread(pitch),
            "pace_drift": round((max(pace) - min(pace)) / S.mean(pace), 3) if None not in pace else None}


def jumps(x: np.ndarray, rate: int) -> int:
    """Pauses with a different loudness or pitch either side: what a join
    sounds like, counted the same way in a voice with no joins."""
    db = N.level_db(x, rate)
    on = N.speech(db)
    tone, _ = N.pitch(x, rate, on)
    size, found = int(WINDOW / N.HOP), 0
    for a, b in N.runs(~on):
        if a == 0 or b >= len(on) or (b - a) * N.HOP < PAUSE:
            continue
        near = [(slice(max(0, a - size), a)), slice(b, b + size)]
        loud = [10 * np.log10(np.mean(10 ** (db[s][on[s]] / 10))) if on[s].any() else np.nan for s in near]
        high = [np.nanmedian(tone[s]) if (~np.isnan(tone[s])).sum() > 10 else np.nan for s in near]
        found += bool(abs(loud[0] - loud[1]) > JUMP_DB or abs(high[0] - high[1]) > JUMP_SEMITONES)
    return found


def stall(arrivals: list, rate: int) -> float:
    """Seconds a listener would have waited mid-episode, played as it came."""
    if not arrivals:
        return 0.0
    start, worst = arrivals[0][0] / 1000 + LEAD, 0.0
    for (_, had), (now, _) in zip(arrivals, arrivals[1:]):
        worst = max(worst, now / 1000 - start - had / (2 * rate))
    return round(worst, 2)


def one(item: dict, text: str, take: dict, pcm: bytes, rate: int, recognise=None) -> dict:
    """Everything about one take. `take` is its record (`run.py`)."""
    x, seconds = N.from_pcm(pcm), len(pcm) / 2 / rate
    heard = recognise(x, rate) if recognise else None
    out = {"seconds": round(seconds, 2), "first_ms": round(take["first_ms"]),
           "speed": round(seconds / (take["total_ms"] / 1000), 2) if take["total_ms"] else None,
           "stall": stall(take["arrivals"], rate),
           "level_db": N.take(x, rate).get("level_db")}
    if heard is not None:
        heard = ending_again(x, rate, text, heard, recognise)
        out.update(said_right(item, text, heard), transcript="".join(w for w, _, _ in heard).strip())
    if not item.get("torture"):
        out.update(thirds(x, rate, heard or []), jumps=jumps(x, rate),
                   wpm=round(len(words(text)) / seconds * 60) if seconds else None)
    return out


def _mid(values):
    values = [v for v in values if v is not None]
    return round(S.median(values), 3) if values else None


def _worst(values, share=0.95):
    values = sorted(v for v in values if v is not None)
    return values[min(len(values) - 1, int(share * len(values)))] if values else None


def summary(rows: list) -> dict:
    """One arm's scorecard. `rows`: {"item", "take", "found" or None}."""
    good = [r for r in rows if r["found"]]
    whole = [r["found"] for r in good if not r["item"].get("torture")]
    hard = [r for r in good if r["item"].get("torture")]
    read = [f for f in whole if "wer" in f]
    out = {"takes": len(rows), "failed": len(rows) - len(good),
           "requests": sum(r["take"]["requests"] for r in rows),
           "cost_usd": round(sum(r["take"]["cost_usd"] for r in rows), 4),
           "cost_episode": _mid([r["take"]["cost_usd"] for r in good if not r["item"].get("torture")]),
           "first_ms": _mid([f["first_ms"] for f in whole]),
           "first_ms_p95": _worst([f["first_ms"] for f in whole]),
           "speed": _mid([f["speed"] for f in whole]),
           "speed_slowest": min((f["speed"] for f in whole if f["speed"]), default=None),
           "stalled": sum(f["stall"] > 0 for f in whole),
           "cut": sum(f["cut"] for f in read) if read else None,
           "wer": round(sum(f["wer"] * f["words"] for f in read) / sum(f["words"] for f in read), 4)
           if read else None}
    for name in ("wpm", "level_drift", "pitch_drift", "pace_drift", "jumps"):
        out[name] = _mid([f[name] for f in whole])
    key = sum(f["key"] for f in read)
    out["figures"] = round(1 - sum(f["key_wrong"] for f in read) / key, 4) if key else None
    out["wrong"] = sorted({f"{r['item']['id']}: {w}" for r in good for w in r["found"].get("wrong", [])})
    kinds: dict = {}
    for r in hard:
        # "Record" and "record" are written alike: those go to an ear.
        if "wer" in r["found"] and r["item"]["kind"] != EAR:
            f = r["found"]
            ok = not f["key_wrong"] if f["key"] else f["wer"] == 0
            kinds.setdefault(r["item"]["kind"], []).append(ok)
    out["torture"] = {k: [sum(v), len(v)] for k, v in sorted(kinds.items())}
    runs: dict = {}
    for r in good:
        if not r["item"].get("torture"):
            runs.setdefault(r["item"]["id"], []).append(r["found"]["seconds"])
    again = [S.pstdev(v) / S.mean(v) for v in runs.values() if len(v) > 1]
    out["length_varies"] = round(S.mean(again), 4) if again else None
    out["gates"] = gates(out)
    return out


def gates(s: dict) -> dict:
    """"pass", "FAIL" or "not measured". Time to first audio is a figure here:
    its limit is the owner's to set (D4)."""
    def gate(value, ok):
        return "not measured" if value is None else ("pass" if ok(value) else "FAIL")
    return {"nothing cut off": gate(s["cut"], lambda v: v == 0),
            "names and figures": gate(s["figures"], lambda v: v >= FIGURES_GATE),
            "keeps ahead of the listener": gate(
                s["speed_slowest"], lambda v: v >= SPEED_GATE and not s["stalled"])}
