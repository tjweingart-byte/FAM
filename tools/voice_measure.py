"""How an episode sounds, in numbers: pauses, joins, pitch, pace, loudness.

Phase 0 of the voice quality plan (PROBLEMS.md §977, `docs/VOICE_QUALITY.md`):
every change to the voice is measured with this before and after, then heard.
Read-only: nothing is voiced, stored or changed, and no model is asked unless
`--hear` is given.

    python tools/voice_measure.py --kept 12            # production: kept episodes
    python tools/voice_measure.py --takes DIR          # clips from voice_takes.py
    python tools/voice_measure.py --audio a.wav --text a.txt
    ... --out DIR      one JSON and one readable summary per episode
    ... --hear         what a recogniser heard, against the words (needs
                       `transformers` and a Whisper model on this machine)

**Per take** (one synthesis call): length, silence it carries at each end,
median pitch, pitch range, sentence arc, syllables a second, speech level.
**Per episode:** the gap heard at every join beside the silence the pipeline
put there, how far takes sit from the episode's middle take in pitch and pace,
the pauses inside takes, suspected pitch pops, the length, and the silence
after the last word.

A kept episode is one file; its takes are found again exactly. The caption
time of a take's first sentence is measured, not estimated
(`pipeline._sentence_starts`), and the pipeline puts digital silence before it.

What the numbers are not: a verdict. Pitch is tracked by autocorrelation
(checked against Praat, §977), syllables are counted from spelling, and
"level" is RMS over speech; "lufs" is the whole episode's loudness (§983). The ear decides.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import subprocess
import sys
import time
import wave
from contextlib import closing
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

import finishing  # noqa: E402
from voice_numbers import (  # noqa: E402,F401 - tests and tools read them here
    DEAD_DBFS, DEAD_SECONDS, HOP, PACE_GATE, PITCH_GATE, SPEECH_DB, differences,
    from_pcm, level_db, pitch, pops, runs, said, speech, syllables, take)


# --- reading -----------------------------------------------------------------

def load(path: Path) -> tuple:
    """(mono float samples, rate) of a WAV, or of anything ffmpeg reads."""
    if path.suffix.lower() == ".wav":
        try:
            with wave.open(str(path)) as f:
                if f.getsampwidth() == 2:
                    x = np.frombuffer(f.readframes(f.getnframes()), "<i2")
                    x = x.reshape(-1, f.getnchannels()).mean(axis=1)
                    return x.astype(np.float32) / 32768.0, f.getframerate()
        except wave.Error:
            pass
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar",
                          "24000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return from_pcm(raw), 24000


# --- an episode --------------------------------------------------------------

def dead_air(x: np.ndarray, rate: int) -> list:
    """[(start, end)] seconds of silence the pipeline put in."""
    return [(a * HOP, b * HOP) for a, b in runs(level_db(x, rate) < DEAD_DBFS)
            if (b - a) * HOP >= DEAD_SECONDS]


def takes_of(x: np.ndarray, rate: int, sentences: list, starts: list) -> list:
    """The takes in a finished episode: [(samples, text, start)]. A sentence
    opens one when it is the first or the pipeline's silence ends at it."""
    ends = [b for _, b in dead_air(x, rate)]
    opens = [i for i, s in enumerate(starts)
             if i == 0 or any(abs(s - e) <= 0.03 for e in ends)]
    out = []
    for n, i in enumerate(opens):
        j = opens[n + 1] if n + 1 < len(opens) else len(sentences)
        a = int(starts[i] * rate)
        b = int(starts[j] * rate) if j < len(sentences) else len(x)
        for s, e in dead_air(x[a:b], rate):      # the gap after it is not the take's
            if e * rate >= b - a - 0.03 * rate:
                b = a + int(s * rate)
        out.append((x[a:b], " ".join(str(t) for t in sentences[i:j]), starts[i]))
    return out


def episode(takes: list, inserted: Optional[list] = None, total: float = 0.0,
            **about) -> dict:
    """`takes` is [(samples, rate, text)]; `inserted` the silence put after
    each take but the last."""
    measured = [take(x, rate, text) for x, rate, text in takes]
    good = [m for m in measured if "pitch" in m]
    joins = []
    for n, (a, b) in enumerate(zip(measured, measured[1:])):
        put = (inserted or [])[n] if n < len(inserted or []) else 0.0
        joins.append({"after_take": n + 1, "inserted": round(put, 2),
                      "heard": round(put + a.get("trail", 0) + b.get("lead", 0), 2)})
        if "ends_at" in a and "starts_at" in b:
            joins[-1]["pitch_jump"] = round(b["starts_at"] - a["ends_at"], 1)
    out = dict(about, takes=len(measured), seconds=round(total, 1) or None)
    if good:
        middle = statistics.median(m["pitch"] for m in good)
        paces = [m["syllables_a_second"] for m in good if m.get("syllables_a_second")]
        pace = statistics.median(paces) if paces else None
        loud = statistics.median(m["level_db"] for m in good)
        for m in good:
            m["pitch_off"] = round(m["pitch"] - middle, 2)
            m["level_off"] = round(m["level_db"] - loud, 1)
            if pace and m.get("syllables_a_second"):
                m["pace_off"] = round(m["syllables_a_second"] / pace - 1, 3)
        offs = [m["pace_off"] for m in good if "pace_off" in m]
        out.update(
            pitch_hz=round(2 ** (middle / 12)), pace=pace and round(pace, 2),
            pitch_spread=_sd([m["pitch_off"] for m in good]),
            pace_spread=_sd(offs),
            pitch_in_gate=_share([abs(m["pitch_off"]) <= PITCH_GATE for m in good]),
            pace_in_gate=_share([abs(o) <= PACE_GATE for o in offs]),
            level_spread_db=_sd([m["level_off"] for m in good]),
            pitch_range=_mid([m["pitch_range"] for m in good]),
            arc=_mid([m["arc"] for m in good if "arc" in m]))
    inside = [p for m in measured for p in m.get("pauses", [])]
    out.update(joins=len(joins), join_heard=_mid([j["heard"] for j in joins]),
               join_heard_most=max([j["heard"] for j in joins], default=None),
               join_carried=_mid([j["heard"] - j["inserted"] for j in joins]),
               pitch_jump=_mid([abs(j["pitch_jump"]) for j in joins if "pitch_jump" in j]),
               pauses_inside=len(inside), pause_inside=_mid(inside),
               pops=sum(len(m.get("pops", [])) for m in measured),
               take_list=measured, join_list=joins)
    return out


def _mid(values: list) -> Optional[float]:
    return round(statistics.median(values), 2) if values else None


def _sd(values: list) -> Optional[float]:
    return round(statistics.pstdev(values), 3) if len(values) > 1 else None


def _share(flags: list) -> Optional[float]:
    return round(sum(flags) / len(flags), 2) if flags else None


def end_silence(x: np.ndarray, rate: int) -> float:
    """Seconds from the last word to the end of the recording."""
    level = level_db(x, rate)
    loud = np.flatnonzero(level > np.percentile(level, 95) - SPEECH_DB)
    return round((len(level) - 1 - loud[-1]) * HOP, 2) if len(loud) else 0.0


def finished(x: np.ndarray, rate: int, sentences: list, starts: list, **about) -> dict:
    """A joined episode, taken apart and measured."""
    parts = takes_of(x, rate, sentences, starts)
    gaps = [parts[n + 1][2] - (start + len(clip) / rate)
            for n, (clip, _, start) in enumerate(parts[:-1])]
    out = episode([(clip, rate, text) for clip, text, _ in parts], gaps,
                  total=len(x) / rate, end_silence=end_silence(x, rate), **about)
    out["sentences"] = len(sentences)
    # What other audio apps publish (§983): the episode's loudness and true peak.
    loud = finishing.loudness(finishing.blocks(x, rate))
    out["lufs"] = None if loud is None else round(loud, 1)
    out["true_peak_db"] = round(finishing.peak_db(x), 1)
    out["sentences_a_take"] = round(len(sentences) / max(1, len(parts)), 2)
    return out


# --- what was heard ----------------------------------------------------------

def heard(x: np.ndarray, rate: int, _held: dict = {}) -> str:  # noqa: B006
    """What Whisper wrote down. Raises when it cannot run here."""
    if not _held:
        from transformers import pipeline

        _held["asr"] = pipeline("automatic-speech-recognition", "openai/whisper-small.en")
    n = int(len(x) * 16000 / rate)
    at16 = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
    reply = _held["asr"]({"raw": at16.astype(np.float32), "sampling_rate": 16000},
                         return_timestamps=True)
    return reply["text"].strip()


# --- where episodes come from ------------------------------------------------

def from_takes(folder: Path) -> list:
    """Every episode `voice_takes.py` left in `folder`: (report, clips)."""
    out = []
    for path in sorted(folder.glob("*/manifest.json")):
        doc = json.loads(path.read_text())
        clips = [(*load(path.parent / c["file"]), c["text"]) for c in doc["clips"]]
        gaps = [c["gap_after"] for c in doc["clips"][:-1]]
        total = sum(len(x) / r for x, r, _ in clips) + sum(gaps)
        out.append((episode(clips, gaps, total, name=path.parent.name, **doc["about"]), clips))
    return out


def from_kept(want: int, days: float) -> list:
    """Kept episodes from production's store, newest first, dealt round the
    voices so every one is in it. Reads; marks nothing played. Private
    searches are never listed (`cache.recent`)."""
    import audio_codec
    import cache
    import db
    from paths import data_path

    where = str(data_path("CACHE_PATH", "scripts.db"))
    store = cache.SqliteScriptCache(where)
    known = {e["key"]: e for e in store.recent(limit=1_000_000)}
    with closing(db.connect(where)) as conn:
        rows = conn.execute(
            "SELECT key, voice, sample_rate, sentences, starts, codec, frames, object_key,"
            " created FROM episode_audio WHERE created >= ? ORDER BY created DESC",
            (time.time() - days * 86400,)).fetchall()
        by_voice: dict = {}
        for row in rows:
            if row[0] in known:
                by_voice.setdefault(row[1], []).append(row)
        chosen = []
        while len(chosen) < want and any(by_voice.values()):
            chosen += [queue.pop(0) for queue in by_voice.values() if queue]
        out = []
        for key, voice, rate, sentences, starts, codec, frames, name, created in chosen[:want]:
            blob = conn.execute("SELECT pcm FROM episode_audio WHERE key = ? AND voice = ?",
                                (key, voice)).fetchone()[0] or store._read_object(name)[0]
            if not blob:
                print(f"(no audio could be read for {key[:12]})", file=sys.stderr)
                continue
            x = from_pcm(audio_codec.decode(codec, bytes(blob), int(rate), int(frames or 0)))
            said_, at = json.loads(sentences), json.loads(starts)
            count, sent = len(said_), store.sent(key, voice)
            if sent:                      # what the voice was given, exactly (§974)
                said_, at = [s["text"] for s in sent], [s["at"] for s in sent]
            entry = known[key]
            report = finished(x, int(rate), said_, at, name=f"{key[:12]}-{voice or 'house'}",
                              voice=voice, title=entry.get("title") or entry.get("query"),
                              origin=entry.get("origin"), category=entry.get("category_node"))
            if any("gate" in s for s in sent):      # what the take gate did (§978)
                failed = [s["gate"] for s in sent if "gate" in s]
                report["gate"] = {"takes": len(sent), "failed": len(failed),
                                  "retakes": sum(g["tries"] for g in failed),
                                  "kept_failing": sum(bool(g["left"]) for g in failed)}
            report["sentences"] = count
            report["sentences_a_take"] = round(count / max(1, report["takes"]), 2)
            out.append((report, [(c, int(rate), t) for c, t, _ in takes_of(x, int(rate), said_, at)]))
    return out


def summary(r: dict) -> str:
    """One episode, readable."""
    def show(value, form="{}"):
        return "-" if value is None else form.format(value)

    lines = [f"{r.get('name', 'episode')}   {show(r.get('seconds'))} s, {r['takes']} takes",
             f"  joins        heard {show(r['join_heard'])} s (longest {show(r['join_heard_most'])}), "
             f"of it {show(r['join_carried'])} s carried by the clips",
             f"  inside takes {r['pauses_inside']} pauses, middle one {show(r['pause_inside'])} s",
             f"  pitch        {show(r.get('pitch_hz'))} Hz, range {show(r.get('pitch_range'))} st, "
             f"falls {show(r.get('arc'))} st; takes within 1.5 st: {show(r.get('pitch_in_gate'), '{:.0%}')}",
             f"  pace         {show(r.get('pace'))} syllables/s; takes within 10%: "
             f"{show(r.get('pace_in_gate'), '{:.0%}')}",
             f"  level        spread {show(r.get('level_spread_db'))} dB;  suspected pops {r['pops']}"]
    if r.get("end_silence") is not None:
        lines.append(f"  end          {r['end_silence']} s of silence after the last word")
    if r.get("gate"):
        lines.append("  gate         {failed} of {takes} takes failed, {retakes} read again, "
                     "{kept_failing} kept failing".format(**r["gate"]))
    if r.get("words"):
        lines.append(f"  words        {r['words']}")
    for n, m in enumerate(r["take_list"], 1):
        note = "".join(f"; {k} {v}" for k, v in (m.get("words") or {}).items() if v)
        lines.append(f"    {n:>2}. {m['seconds']:>5.1f}s  pitch {show(m.get('pitch_off'), '{:+.1f}'):>5} st"
                     f"  pace {show(m.get('pace_off'), '{:+.0%}'):>5}  lead {show(m.get('lead'))}"
                     f" trail {show(m.get('trail'))}  {m.get('text', '')[:60]}{note}")
    return "\n".join(lines)


COLUMNS = (("name", 34, "{}"), ("takes", 6, "{}"), ("join_heard", 11, "{}"),
           ("join_carried", 13, "{}"), ("pause_inside", 13, "{}"), ("pitch_range", 12, "{}"),
           ("arc", 6, "{}"), ("pitch_in_gate", 14, "{:.0%}"), ("pace", 6, "{}"),
           ("pace_in_gate", 13, "{:.0%}"), ("pops", 5, "{}"))


def table(reports: list) -> str:
    rows = ["".join(f"{name:>{w}}" for name, w, _ in COLUMNS)]
    for r in reports:
        rows.append("".join(f"{('-' if r.get(k) is None else f.format(r[k]))[:w - 1]:>{w}}"
                            for k, w, f in COLUMNS))
    return "\n".join(rows)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--kept", type=int, metavar="N", help="N kept episodes")
    source.add_argument("--takes", type=Path, help="a folder voice_takes.py wrote")
    source.add_argument("--audio", type=Path, help="one finished recording")
    parser.add_argument("--text", type=Path, help="the words of --audio")
    parser.add_argument("--days", type=float, default=7)
    parser.add_argument("--out", type=Path, help="write one JSON and one .txt per episode")
    parser.add_argument("--hear", action="store_true", help="also compare what is heard")
    args = parser.parse_args(argv)
    if args.takes:
        found = from_takes(args.takes)
    elif args.audio:
        x, rate = load(args.audio)
        text = args.text.read_text() if args.text else ""
        # No caption times: every silence the pipeline put in is a join.
        edges = [(0.0, 0.0), *dead_air(x, rate)]
        clips = [(x[int(e * rate): int(s * rate)], rate, "") for (_, e), (s, _) in
                 zip(edges, [*edges[1:], (len(x) / rate, 0)])]
        clips = [c for c in clips if len(c[0]) > 0.1 * rate]
        if len(clips) == 1:
            clips = [(clips[0][0], rate, text)]
        found = [(episode(clips, [e - s for s, e in edges[1:]], len(x) / rate,
                          name=args.audio.stem, end_silence=end_silence(x, rate)), clips)]
        if args.hear and text:
            found[0][0]["words"] = differences(text, heard(x, rate))
    else:
        found = from_kept(args.kept, args.days)
    if not found:
        print("Nothing to measure here.")
        return 1
    for report, clips in found:
        if args.hear:
            for m, (x, rate, text) in zip(report["take_list"], clips):
                if text:
                    m["heard"] = heard(x, rate)
                    m["words"] = differences(text, m["heard"])
        if args.out:
            args.out.mkdir(parents=True, exist_ok=True)
            (args.out / f"{report['name']}.json").write_text(json.dumps(report, indent=1))
            (args.out / f"{report['name']}.txt").write_text(summary(report) + "\n")
    print("\n\n".join(summary(r) for r, _ in found) + "\n" if len(found) < 4 else "", end="")
    print(table([r for r, _ in found]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
