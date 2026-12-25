"""FAM's own voice in the test, through the path a listener's episode takes.

* `A0` as served: the settings this server has, a listener waiting.
* `A1` at its best: every voice packet on (§974-§978), nobody waiting - a
  thought to a call, tidied joins, each take judged against the others.

Only where FAM's voice speaks: production's shell. It asks the same worker
listeners use, so A1 waits for it to be idle and A0 is for a quiet hour. The
switches are changed inside this process; the server's are not touched, and
nothing is cached, counted or kept.
"""
from __future__ import annotations

import asyncio
import time

from tools.bakeoff.corpus import switched
from tools.bakeoff.voices import Take, VoiceError

BANK = {"ellie": "ellie-scottish", "sinco": "sinco-aussie"}
BEST = dict(speakable_text=True, voice_chunking="thought", voice_seams=True,
            voice_gate="ahead")


class Fam:
    def __init__(self, arm: str, engine=None) -> None:
        self.arm, self.engine = arm, engine
        self.name = {"A0": "Chatterbox, as served", "A1": "Chatterbox, packets on"}[arm]
        self.flags = {} if arm == "A0" else BEST

    def estimate(self, text) -> float:
        return 0.0                   # seconds of a card already paid for

    def speak(self, item: dict, run: int = 1) -> Take:
        """`item` whole, not one text: the pauses and cuts need its sections."""
        import pipeline  # noqa: F401 - loaded before the switches are changed

        take, started = Take(), time.perf_counter()
        try:
            with switched(**self.flags):
                asyncio.run(self._speak(item, take, started))
        except Exception as exc:  # noqa: BLE001 - a failure is a result
            take.error = f"{type(exc).__name__}: {exc}"[:400]
        take.total_ms = (time.perf_counter() - started) * 1000
        return take

    async def _speak(self, item, take, started) -> None:
        import voice_trials
        from script_generator import split_sentences

        def heard(size: int) -> None:
            now = (time.perf_counter() - started) * 1000
            take.first_ms = take.first_ms or now
            take.arrivals.append([round(now, 1), size])

        try:
            take.pcm, take.rate, stats = await voice_trials.speak(
                [split_sentences(part) for part in item["sections"]], BANK[item["voice"]],
                ahead=self.arm == "A1", engine=self.engine, name=item["id"], heard=heard)
        except voice_trials.TrialsError as exc:
            raise VoiceError(f"{exc} (it does on production's shell)") from exc
        take.requests = stats.chunks_taken


ARMS = ("A0", "A1")
