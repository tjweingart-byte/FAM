"""How many sentences does the voice get at a time? Measured, not read.

The voice carries pitch and pace from one sentence to the next only inside one
synthesis call; every boundary between calls is a seam (PROBLEMS.md §973).
`speech_assembly.AssemblyPolicy` aims at 28 words a chunk, but two rules send
less: a section start, and `headroom_floor_seconds` - "the listener is about
to run out". How often each wins depends on *when* sentences arrive and how
fast the card is, so it cannot be read off the policy.

This runs the production path itself (`PodcastPipeline._start_phase6` and
`_speak_phase6`: buffer, assembler, speaking loop) with a stand-in voice that
takes the time a card would, on a **virtual clock** - minutes of episode in a
fraction of a second, the same answer every run. No model, no key, no network.

    python tools/chunk_plan.py
    python tools/chunk_plan.py --realtime 4.6 --wait 5 --json

`--wait` is seconds from the request to the writer's first sentence: the brief
and the research in front of a search, about none for a kept script. Two
columns differ in one thing only: what the headroom is counted from.

* `tap`    as production does (`_headroom_probe`): since the request;
* `audio`  since the first audio, as `note_headroom` has counted since §602.

The scripts are the house examples, cut into sections as the reader cuts them.
Each row also reports `lowest`: the least audio the listener ever had in hand.
Below zero is silence, the risk the rule exists for.
"""
from __future__ import annotations

import argparse
import asyncio
import functools
import json
import logging
import re
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pipeline as P  # noqa: E402
from audio_utils import PaceController  # noqa: E402
from script_generator import SectionStart, count_words, split_sentences  # noqa: E402
from tts import DebugEngine  # noqa: E402

#: How fast a voice speaks, in words a minute: the median of the six bank
#: voices in docs/EPISODE_QUALITY_PLAN.md section 1a, as voiced.
SPOKEN_WPM = 168.6


class _VirtualLoop(asyncio.SelectorEventLoop):
    """An event loop whose clock jumps to the next timer instead of waiting."""

    def __init__(self) -> None:
        super().__init__()
        self.now = 1000.0
        select = self._selector.select

        def jump(timeout=None):
            events = select(0)
            if not events and timeout:
                self.now += timeout
            return events

        self._selector.select = jump

    def time(self) -> float:
        return self.now


class _Card(DebugEngine):
    """A voice that takes `1/realtime` of its audio's length to make it."""

    def __init__(self, realtime: float, overhead: float) -> None:
        self.realtime, self.overhead = realtime, overhead
        self.calls: list = []

    async def synth(self, text, wpm, voice=None, **_):
        pcm = await super().synth(text, SPOKEN_WPM)
        self.calls.append(text)
        seconds = len(pcm) / 2 / self.sample_rate
        await asyncio.sleep(self.overhead + seconds / self.realtime)
        return pcm


def script(path: Path) -> list:
    """A house example as the reader hands it on: sentences, each section's
    first one marked. A structured example's sections are its own; a prose
    example's are its paragraphs, as the reader takes them (§931)."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        doc = json.loads(text)["script"]
        sections = [doc["lede"], doc["nut_graf"], *doc["body"], doc["close"]]
    else:
        sections = re.split(r"\n\s*\n", text.strip())[1:]   # after the question
    out: list = []
    for section in sections:
        for n, sentence in enumerate(split_sentences(" ".join(section.split()))):
            out.append(SectionStart(sentence) if n == 0 and out else str(sentence))
    return out


def run(sentences: list, wait: float, every: float, realtime: float,
        overhead: float, count_from: str, sections: bool = True) -> dict:
    """One episode through the production path; how it was cut."""
    loop = _VirtualLoop()
    real = (time.monotonic, time.perf_counter)
    probe, assembler = P.PodcastPipeline._headroom_probe, P.SpeechAssembler
    engine = _Card(realtime, overhead)
    # Joined again, a sentence is a plain str: the section start is lost, as it
    # is in the cache.
    said = sentences if sections else ["".join(s) for s in sentences]

    def from_audio(pace, stats):
        def left():
            if not stats.first_audio_at:
                return None                 # nothing is playing yet
            played = time.perf_counter() - stats.started_at - stats.first_audio_at
            return pace.elapsed - played
        return left

    async def source():
        await asyncio.sleep(wait)
        for sentence in said:
            yield sentence
            await asyncio.sleep(every)

    async def episode():
        pipe = P.PodcastPipeline.__new__(P.PodcastPipeline)
        pipe.engine, pipe.ahead, pipe.voice = engine, False, ""
        pipe._may_voice = lambda: None
        # Both bound the real clock when their classes were defined, so they
        # are handed this one: without it every sentence looks minutes late.
        stats = P.GenerationStats(started_at=loop.time())
        pace = PaceController(target_seconds=600, total_words=1500)

        async def synth(text, wpm, stats, pace):
            return await engine.synth(text, wpm)

        pipe._synth = synth
        pump = pipe._pump_for(source(), stats, pace)
        async for _ in pipe._speak_pump(pump, pace, stats):
            pass
        return stats

    time.monotonic = time.perf_counter = loop.time
    P.SpeechAssembler = functools.partial(assembler, clock=loop.time)
    if count_from == "audio":
        P.PodcastPipeline._headroom_probe = staticmethod(from_audio)
    asyncio.set_event_loop(loop)
    try:
        stats = loop.run_until_complete(episode())
    finally:
        time.monotonic, time.perf_counter = real
        P.PodcastPipeline._headroom_probe = staticmethod(probe)
        P.SpeechAssembler = assembler
        asyncio.set_event_loop(None)
        loop.close()
    sizes = [len(split_sentences(t)) for t in engine.calls]
    return {"sentences": stats.sentences, "chunks": len(sizes),
            "alone": sum(1 for n in sizes if n == 1),
            "characters": statistics.median(len(t) for t in engine.calls),
            "lowest": round(stats.min_headroom, 1)}


def table(rows: list) -> dict:
    """Several episodes' cuts, added up."""
    sentences = sum(r["sentences"] for r in rows)
    chunks = sum(r["chunks"] for r in rows)
    return {"sentences_a_chunk": round(sentences / chunks, 2),
            "sentences_said_alone": round(sum(r["alone"] for r in rows) / sentences, 2),
            "characters_a_chunk": round(statistics.median(r["characters"] for r in rows)),
            "lowest_headroom": min(r["lowest"] for r in rows)}


#: What an episode is, for this question: a name, the wait before the first
#: sentence, seconds between sentences, and whether section starts survive.
CASES = (("search, long wait", 18.0, 0.35, True),
         ("search, short wait", 8.0, 0.35, True),
         ("tile written on tap", 4.0, 0.35, True),
         ("kept script, first voicing", 0.0, 0.0, False))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--realtime", type=float, action="append",
                        help="times faster than speech the card voices (default 2.7 "
                             "and 4.6: §651's estimate for today's cards, the 4090)")
    parser.add_argument("--overhead", type=float, default=0.3,
                        help="seconds a request costs besides synthesis")
    parser.add_argument("--wait", type=float, help="one case, waiting this long")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    logging.disable(logging.CRITICAL)
    import pipeline_errors

    pipeline_errors.record = lambda *a, **k: None   # a simulation, not an episode
    files = sorted((ROOT / "examples").glob("*.txt")) \
        + sorted((ROOT / "examples" / "structured").glob("*.json"))
    scripts = [s for s in (script(p) for p in files) if len(s) > 3]
    if not scripts:
        print("no example could be read")
        return 1
    cases = CASES if args.wait is None else (("asked", args.wait, 0.35, True),)
    out = []
    for realtime in args.realtime or (2.7, 4.6):
        for name, wait, every, sections in cases:
            for count_from in ("tap", "audio"):
                rows = [run(s, wait, every, realtime, args.overhead, count_from, sections)
                        for s in scripts]
                out.append({"case": name, "realtime": realtime,
                            "counted_from": count_from, **table(rows)})
    if args.json:
        print(json.dumps({"scripts": len(scripts), "rows": out}, indent=2))
        return 0
    words = [count_words(x) for s in scripts for x in s]
    print(f"{len(scripts)} house examples, {len(words)} sentences, "
          f"{statistics.mean(words):.1f} words a sentence\n")
    print(f"{'case':<28}{'card':>6} {'headroom from':>14} {'sentences/chunk':>16}"
          f"{'said alone':>12}{'chars':>7}{'lowest':>8}")
    for r in out:
        print(f"{r['case']:<28}{r['realtime']:>5}x {r['counted_from']:>14} "
              f"{r['sentences_a_chunk']:>16}{r['sentences_said_alone']:>12.0%}"
              f"{r['characters_a_chunk']:>7}{r['lowest_headroom']:>8}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
