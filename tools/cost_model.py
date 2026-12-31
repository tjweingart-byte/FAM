#!/usr/bin/env python3
"""What an episode costs with each voice, and with a writers' room.

Workstream C of the audio plan of 2026-12-22 (PROBLEMS.md §985). The plan's
own script assumed FAM pays Resemble by the second and makes one small Claude
call. Neither is so: FAM runs Chatterbox on its own rented card, and an episode
is a three-part brief, a search and a writer. This is that script with FAM's
numbers in place of the assumptions, taken from the code that already holds
them (`metering`, `financials`, `episode_length`) so they cannot drift apart.

    python tools/cost_model.py

No key, no network. Every input is one of:

* CODE      read from the module that owns it;
* MEASURED  a real run or bill, with its PROBLEMS.md section;
* PLAN      the plan's figure, read 2026-12-22, not checked again here;
* ESTIMATE  a guess. Replace it when there is a measurement.
"""
from __future__ import annotations

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import episode_length  # noqa: E402
import financials  # noqa: E402
import metering  # noqa: E402

# ---------- the episode ----------
WORDS = episode_length.structure("myfam").target_words   # CODE: 225
#: MEASURED: `speakable(respell(...))` over the 12 scripts in examples/,
#: 24,338 characters for 4,324 words. Not production scripts.
CHARS_PER_WORD = 5.63
CHARS = WORDS * CHARS_PER_WORD
SECONDS = episode_length.structure("myfam").target_seconds   # CODE: 90
SCALES = (3_000, 10_000, 25_000, 50_000, 100_000, 500_000, 1_000_000)

# ---------- hosted voices, USD per million characters ----------
# The providers' own list prices, read 2026-12-30 (docs/audio/BAKEOFF.md).
API = {
    "ElevenLabs v4": 80.00,
    "ElevenLabs v4 Turbo": 40.00,
    "Cartesia Sonic 3.6 (Scale, overage)": 38.00,
    "Qwen-Audio-3.1-TTS-Plus (international)": 30.00,
    "Gemini 3.8 Flash TTS (from 1 January 2027)": 28.00,
    "Qwen-Audio-4-TTS (international)": 20.00,
    "Inworld TTS-2 (on demand)": 20.00,
    "Fish Audio S3 Pro": 15.00,
    "Voxtral Mini TTS 3.1 (preview)": 13.00,
    "Speechify Simba 3.5 (Starter)": 15.00,
}
REGEN = 1.10             # ESTIMATE: a tenth of the audio made again

# ---------- FAM's own card ----------
GPU_HOUR = metering.GPU_USD_PER_HOUR             # CODE; matches the bill (§784)
SPEED = metering.SYNTHESIS_REALTIME_FACTOR       # CODE: 2.75x, itself an estimate
HOURS = 24 * 30
PEAK_HOUR_SHARE = 0.10   # PLAN, ESTIMATE: a day's episodes in its busiest hour
PEAK_USE = 0.70          # PLAN, ESTIMATE
FLEX_OVERHEAD = 1.15     # PLAN, ESTIMATE: cold starts and idle time billed
#: Packet 4's two retakes cost 36% more voicing (MEASURED, §978, built-in voice).
RETAKES = 1.36
#: The plan's own rule: two takes of everything, 5% again, a recogniser.
TWO_TAKES = 2.1 * 1.10

# ---------- the words ----------
TEXT_NOW = financials.NEW_EPISODE_TEXT_USD       # CODE: brief, search, writer
HAIKU = "claude-haiku-5-5"
SONNET = "claude-sonnet-5-5"
#: What the room added to an episode on Haiku (MEASURED, §988, 50 questions):
#: two editors' notes and the rewrites they asked for, then with three pitches.
NOTES_HAIKU = 0.0041
ROOM_HAIKU = 0.0065
WRITER = (12_200, 2_000)     # tokens in, out (docs/FINANCIAL.md 0.2)
REVISED = 0.46               # MEASURED: 23 of 50 pitched drafts were rewritten (§988)


def call(model: str, tokens: tuple) -> float:
    rate_in, rate_out = metering.PRICES[model]
    return (tokens[0] * rate_in + tokens[1] * rate_out) / 1e6


def room(writer: str = HAIKU) -> float:
    """What the room adds to an episode: three pitches, two editors and a
    revision, and the difference when the drafts are on a dearer writer."""
    return ROOM_HAIKU + (1 + REVISED) * (call(writer, WRITER) - call(HAIKU, WRITER))


def api_episode(per_million: float) -> float:
    return CHARS * REGEN * per_million / 1e6


def gpu_seconds(takes: float = 1.0) -> float:
    return SECONDS / SPEED * takes


def gpu_episode(takes: float = 1.0) -> float:
    return gpu_seconds(takes) / 3600 * GPU_HOUR


def one_worker_holds(takes: float = 1.0) -> int:
    """Episodes a month one card carries through its busiest hour."""
    an_hour = 3600 * PEAK_USE / gpu_seconds(takes)
    return int(an_hour / PEAK_HOUR_SHARE * 30)


def worker_month() -> float:
    return GPU_HOUR * HOURS


def own_voice_month(episodes: int, takes: float = 1.0) -> float:
    """One always-on worker, and flex workers by the second past what it holds."""
    over = max(0, episodes - one_worker_holds(takes))
    return worker_month() + over * gpu_episode(takes) * FLEX_OVERHEAD


def crossover(per_million: float) -> int:
    """New episodes a month below which this hosted voice costs less than
    `own_voice_month`: the always-on worker is paid for whether anybody
    listens or not, and past what it holds the dearer rate is still the API's."""
    each, over = api_episode(per_million), gpu_episode() * FLEX_OVERHEAD
    alone = worker_month() / each
    if alone <= one_worker_holds() or each <= over:
        return math.floor(alone)
    return math.floor((worker_month() - one_worker_holds() * over) / (each - over))


def money(x: float) -> str:
    return f"${x:,.0f}" if x >= 100 else f"${x:,.2f}" if x >= 1 else f"${x:.4f}"


def table(head: list, rows: list) -> None:
    print("| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for row in rows:
        print("| " + " | ".join(str(c) for c in row) + " |")
    print()


def main() -> None:
    months = [f"{s:,}/mo" for s in SCALES]
    print(f"An episode: {WORDS} words, {CHARS:,.0f} characters, {SECONDS:.0f} s. "
          f"The card: ${GPU_HOUR}/h at {SPEED}x real time; one always-on worker is "
          f"{money(worker_month())} a month and holds about "
          f"{one_worker_holds():,} new episodes a month through its busiest hour.\n")

    print("## The voice alone, a month, by new episodes voiced\n")
    rows = [["FAM's card, as today", money(gpu_episode())]
            + [money(own_voice_month(s)) for s in SCALES],
            ["FAM's card, Packet 4's retakes on everything", money(gpu_episode(RETAKES))]
            + [money(own_voice_month(s, RETAKES)) for s in SCALES],
            ["FAM's card, the plan's two takes and a recogniser",
             money(gpu_episode(TWO_TAKES))]
            + [money(own_voice_month(s, TWO_TAKES)) for s in SCALES]]
    rows += [[name, money(api_episode(p))] + [money(api_episode(p) * s) for s in SCALES]
             for name, p in API.items()]
    table(["Voice", "An episode"] + months, rows)

    print("## Where a hosted voice stops being cheaper than the always-on worker\n")
    table(["Voice", "Cheaper below"],
          [[name, f"{crossover(p):,} new episodes a month"] for name, p in API.items()])

    print("## The words, an episode\n")
    table(["", "An episode"], [
        ["Today: brief, search, writer", money(TEXT_NOW)],
        ["+ two editors' notes, all Haiku", money(TEXT_NOW + NOTES_HAIKU)],
        ["+ the full room, all Haiku", money(TEXT_NOW + room())],
        ["+ the full room, the writer on Sonnet", money(TEXT_NOW + room(SONNET))]])

    print("## An episode, all in (the voice at its marginal cost)\n")
    hosted = {n: api_episode(p) for n, p in API.items()}
    table(["Stack", "Words", "Voice", "Total"], [
        [name, money(t), money(v), money(t + v)] for name, t, v in [
            ("Today", TEXT_NOW, gpu_episode()),
            ("Room + today's voice", TEXT_NOW + room(), gpu_episode()),
            ("Room + today's voice, two takes", TEXT_NOW + room(), gpu_episode(TWO_TAKES)),
        ] + [(f"Room + {n}", TEXT_NOW + room(), v) for n, v in hosted.items()]])


if __name__ == "__main__":
    main()
