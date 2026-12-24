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
        import tts
        import voice_ahead
        from audio_utils import PaceController
        from pipeline import GenerationStats, PodcastPipeline, _replay
        from script_generator import SectionStart, split_sentences

        voice = BANK[item["voice"]]
        engine = self.engine or tts.engine_for_voice(voice)
        if not self.engine and engine.name not in ("chatterbox", "remote"):
            raise VoiceError("FAM's voice does not speak here: run this on production's shell")
        sentences = []
        for n, section in enumerate(item["sections"]):
            for i, s in enumerate(split_sentences(section)):
                sentences.append(SectionStart(s) if n and not i else s)
        line = PodcastPipeline(generator=object(), engine=engine, cache=None, voice=voice,
                               cache_writes=False)
        ahead = self.arm == "A1"
        # Room for every word: the clock never cuts a frozen script.
        words = sum(len(s.split()) for s in sentences)
        pace = PaceController(target_seconds=words + 60.0, total_words=words,
                              sample_rate=engine.sample_rate)
        stats = GenerationStats(ahead=ahead, query=item["id"])
        stats.engine, stats.voice, stats.sample_rate = engine.name, voice, engine.sample_rate
        if ahead:
            line.ahead = True
            line._ahead_wait = lambda: voice_ahead.wait_for_the_active_worker(engine)
        take.rate, pcm = engine.sample_rate, bytearray()
        async for chunk in line._speak_pump(
                line._pump_for(_replay(sentences), stats, pace), pace, stats):
            pcm.extend(chunk)
            now = (time.perf_counter() - started) * 1000
            take.first_ms = take.first_ms or now
            take.arrivals.append([round(now, 1), len(pcm)])
        if getattr(engine, "voice_unconfirmed", False):
            raise VoiceError(f"the worker did not confirm it spoke as {voice}")
        take.pcm, take.requests = bytes(pcm), stats.chunks_taken
        if not pcm:
            raise VoiceError("no audio came back")


ARMS = ("A0", "A1")
