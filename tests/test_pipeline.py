"""Tests that run with no API key and no TTS engine installed.

Claude is replaced by a scripted generator and speech by the debug engine, so
the thing under test is the part that actually tends to break: length control.
"""
from __future__ import annotations

import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from audio_utils import PaceController, pcm_duration, silence, streaming_wav_header  # noqa: E402
from config import settings  # noqa: E402
from pipeline import GenerationStats, PodcastPipeline  # noqa: E402
from script_generator import build_prompt, clean_for_speech, now_line, plan_episode  # noqa: E402
from tts import DebugEngine  # noqa: E402

from cache import (  # noqa: E402
    MemoryScriptCache,
    SqliteScriptCache,
    cache_key,
    is_shareable,
    normalize_query,
    ttl_for,
)

LOREM = (
    "The question turns out to have a surprisingly practical answer. "
    "Researchers have studied it for decades without full agreement. "
    "Here is what the evidence currently supports. "
)


class FakeGenerator:
    """Emits sentences totalling roughly `ratio` of the planned word budget."""

    def __init__(self, ratio: float = 1.0):
        self.ratio = ratio

    async def _emit(self, target):
        emitted = 0
        while emitted < target:
            for sentence in LOREM.strip().split(". "):
                sentence = sentence.rstrip(".") + "."
                yield sentence
                emitted += len(sentence.split())
                await asyncio.sleep(0)
                if emitted >= target:
                    break

    async def stream_sentences(self, plan, notes=None):
        async for s in self._emit(int(plan.body_budget * self.ratio)):
            yield s

    async def cold_open(self, plan):
        yield "Here is what happened, and why it mattered."

    async def top_up(self, plan, spoken_so_far, words_needed, notes=None):
        async for s in self._emit(words_needed):
            yield s


@pytest.mark.parametrize("minutes", [1, 3, 5, 10])
def test_word_budget_scales_with_duration(minutes):
    plan = plan_episode("anything", minutes)
    assert plan.target_seconds == minutes * 60
    assert plan.word_budget == int(round(minutes * settings.target_wpm))
    assert plan.min_words < plan.word_budget < plan.max_words


def test_duration_is_clamped_to_the_supported_range():
    assert plan_episode("q", 0).minutes == 1
    assert plan_episode("q", 99).minutes == 10


def test_streaming_wav_header_is_a_live_stream_header():
    header = streaming_wav_header()
    assert len(header) == 44
    assert header[:4] == b"RIFF" and header[8:12] == b"WAVE"
    assert header[4:8] == b"\xff\xff\xff\xff"  # unknown length


def test_pace_controller_speeds_up_when_running_behind():
    pace = PaceController(target_seconds=60.0, total_words=150)
    baseline = pace.next_wpm()
    pace.observe(int(50 * settings.bytes_per_second), 50)  # 50s spent, 100 words left
    assert pace.next_wpm() > baseline
    assert pace.next_wpm() <= settings.max_wpm


def test_pace_controller_slows_down_when_running_ahead():
    pace = PaceController(target_seconds=600.0, total_words=1500)
    pace.observe(int(10 * settings.bytes_per_second), 500)
    assert pace.next_wpm() >= settings.min_wpm
    assert pace.next_wpm() < settings.target_wpm


@pytest.mark.parametrize("minutes", [1, 4, 10])
def test_audio_lands_on_the_requested_duration(minutes):
    plan = plan_episode("a question", minutes)
    pipeline = PodcastPipeline(generator=FakeGenerator(), engine=DebugEngine(), cache=None)
    stats = GenerationStats()

    async def run():
        total = 0
        async for chunk in pipeline.stream_pcm(plan, stats):
            total += len(chunk)
        return total

    total_bytes = asyncio.run(run())
    seconds = pcm_duration(total_bytes)
    tolerance = max(1.0, plan.target_seconds * settings.duration_tolerance)
    assert abs(seconds - plan.target_seconds) <= tolerance, (
        f"{minutes} min episode produced {seconds:.1f}s of audio"
    )
    assert stats.words > 0 and stats.sentences > 0


def test_a_long_script_is_trimmed_to_the_selected_length():
    """Over-running is still cut: the slider is a ceiling on the listener's time."""
    plan = plan_episode("a question", 5)
    pipeline = PodcastPipeline(generator=FakeGenerator(1.3), engine=DebugEngine(), cache=None)
    stats = GenerationStats()

    async def run():
        async for _ in pipeline.stream_pcm(plan, stats):
            pass

    asyncio.run(run())
    assert abs(stats.audio_seconds - plan.target_seconds) <= 3.0
    assert stats.truncated, "a long script should have been trimmed"


def test_a_short_script_ends_early_rather_than_being_padded(monkeypatch):
    """Deliberate change: the length is a ceiling, not a quota.

    Padding a script that has run out of substance produces exactly the filler
    the opener was removed for. With top-ups enabled the old behaviour is still
    available, and still lands on the clock - so this pins both directions.
    """
    plan = plan_episode("a question", 5)

    # Default: no padding. A short script is a short episode.
    lean = PodcastPipeline(generator=FakeGenerator(0.7), engine=DebugEngine(), cache=None)
    lean_stats = GenerationStats()

    async def run_lean():
        async for _ in lean.stream_pcm(plan, lean_stats):
            pass

    asyncio.run(run_lean())
    assert lean_stats.topups == 0, "padding is on by default again"
    assert lean_stats.audio_seconds < plan.target_seconds - 10, "it padded anyway"
    # And there is no setting that pads it back (§921: the top-up was deleted).
    assert not hasattr(settings, "allow_topups")


def test_wav_stream_starts_with_exactly_one_header():
    plan = plan_episode("a question", 1)
    pipeline = PodcastPipeline(generator=FakeGenerator(), engine=DebugEngine(), cache=None)

    async def run():
        chunks = []
        async for chunk in pipeline.stream_wav(plan, GenerationStats()):
            chunks.append(chunk)
        return chunks

    chunks = asyncio.run(run())
    assert chunks[0] == streaming_wav_header()
    assert b"RIFF" not in b"".join(chunks[1:])


def test_generator_errors_propagate_instead_of_producing_silence():
    class Broken:
        async def stream_sentences(self, plan, notes=None):
            raise RuntimeError("upstream is down")
            yield ""  # pragma: no cover

        async def top_up(self, plan, spoken_so_far, words_needed, notes=None):
            yield ""  # pragma: no cover

    plan = plan_episode("a question", 1)
    pipeline = PodcastPipeline(generator=Broken(), engine=DebugEngine(), cache=None)

    async def run():
        async for _ in pipeline.stream_pcm(plan, GenerationStats()):
            pass

    with pytest.raises(RuntimeError, match="upstream is down"):
        asyncio.run(run())


def test_speech_cleanup_removes_unspeakable_markup():
    dirty = "**Host:** Welcome. [intro music] See the *chart* below (music fades)."
    clean = clean_for_speech(dirty)
    for junk in ("*", "[", "]", "Host:", "music"):
        assert junk not in clean


def test_silence_is_exact():
    assert pcm_duration(len(silence(2.5))) == pytest.approx(2.5, abs=0.01)


# --------------------------------------------------------------------------
# Shared script cache
# --------------------------------------------------------------------------


class CountingGenerator(FakeGenerator):
    """Counts how many times the model was actually asked to write."""

    def __init__(self, ratio: float = 1.0):
        super().__init__(ratio)
        self.calls = 0

    async def stream_sentences(self, plan, notes=None):
        self.calls += 1
        async for s in super().stream_sentences(plan):
            yield s


def _run_episode(pipeline, plan, stats):
    async def run():
        total = 0
        async for chunk in pipeline.stream_pcm(plan, stats):
            total += len(chunk)
        return total

    return asyncio.run(run())


def test_a_second_listener_reuses_the_first_listeners_script():
    """The whole point: two different people, one model call."""
    cache = MemoryScriptCache()
    gen = CountingGenerator()
    plan = plan_episode("recap of week 5 of the NFL season", 3)

    first = GenerationStats()
    bytes_first = _run_episode(
        PodcastPipeline(generator=gen, engine=DebugEngine(), cache=cache), plan, first
    )
    # Captured between the two runs, not after both: comparing gen.calls to
    # itself afterwards would pass whatever happened.
    calls_after_first = gen.calls

    # A different person, phrasing it differently.
    plan2 = plan_episode("a recap of week 5 of the NFL season, please!", 3)
    second = GenerationStats()
    bytes_second = _run_episode(
        PodcastPipeline(generator=gen, engine=DebugEngine(), cache=cache), plan2, second
    )

    assert first.cache == "miss" and second.cache == "hit"
    # The first episode may cost one call or two - this query is a researched
    # one, so it answers from knowledge while research runs underneath
    # (PROBLEMS.md 56). What matters is that the *second* listener costs nothing.
    assert gen.calls == calls_after_first, "the second listener spent a model call"
    assert calls_after_first >= 1
    assert second.script == first.script
    assert second.words == first.words
    # Not byte-identical, and that is a real consequence of Phase 6 rather than
    # a defect. `_speak_chunk` synthesises a whole chunk in one call and emits
    # one inter-chunk gap, and the assembler batches partly on elapsed time -
    # so a replay, which feeds cached sentences instantly, reaches different
    # chunk boundaries from the original, which was paced by a model. Same
    # words, same order, a different number of gaps between them: measured at
    # 0.161s over a three-minute episode.
    #
    # What the cache promises is the script, and the model call it saves. It
    # has never promised sample-identical audio - the voice, the rate and now
    # the chunking can all move underneath it.
    drift = abs(bytes_second - bytes_first) / (22050 * 2)
    assert drift < 1.0, f"the replay drifted {drift:.2f}s from the original"


def test_cache_key_separates_durations_and_matches_phrasings():
    # Lexical normalisation collapses punctuation, word order and filler.
    same = {
        cache_key("Give me a recap of week 5 of the NFL season", 3),
        cache_key("a recap of week 5 of the NFL season, please!", 3),
        cache_key("NFL season week 5 - recap", 3),
    }
    assert len(same) == 1, "equivalent phrasings must share one entry"
    assert cache_key("NFL week 5 recap", 3) != cache_key("NFL week 5 recap", 4)
    assert cache_key("NFL week 5 recap", 3) != cache_key("NBA week 5 recap", 3)


def test_lexical_keys_miss_across_a_real_synonym():
    """A documented limit: this is what the semantic key layer exists to fix."""
    assert cache_key("NFL week 5 recap", 3) != cache_key("NFL season week 5 recap", 3)
    # Supplying a canonical label collapses them, which is what the small-model
    # canonicaliser does when CACHE_SEMANTIC_KEY is enabled.
    label = "nfl season week 5 recap"
    assert cache_key("NFL week 5 recap", 3, label) == cache_key(
        "give me a recap of week five of the NFL season", 3, label
    )


def test_normalization_drops_filler_but_keeps_topic():
    assert normalize_query("What is the offside rule") == normalize_query("offside rule")
    assert normalize_query("apples") != normalize_query("oranges")


def test_volatile_queries_get_a_short_ttl():
    assert ttl_for("latest news on the election") < ttl_for("why is the sky blue")
    assert ttl_for("today's scores") <= settings.cache_ttl_volatile


# --------------------------------------------------------------------------
# how long a script keeps, from what it was built on
# --------------------------------------------------------------------------
def test_a_live_event_query_cannot_get_a_day_long_ttl_from_its_wording():
    """**The bug, exactly as it was found.** `"Chiefs game"` contains no word
    in the volatile list, so an episode about a game in progress was cached for
    twenty-four hours - and `recent()` is the Explore feed, so it was published
    as well as re-served.

    The fix is not another keyword. §76 already settled that a keyword list can
    always be widened by one more word: "Chiefs", "game" and "score" would all
    have missed "how is the match going". What changed is the question being
    asked - not "do these words look volatile" but "how long does what this
    episode says stay true", which is answerable because by write time we know
    what it was built from."""
    # The ones the keyword list misses, which is the bug. It catches
    # "what's happening in the Chiefs game" on "happening" and misses these -
    # which is the point: which side of the line a question lands on is an
    # accident of phrasing, and a listener's phrasing is not evidence.
    slips_through = ("Chiefs game", "Tell me about the Chiefs game",
                     "how is the match going")
    for query in slips_through:
        assert ttl_for(query) == settings.cache_ttl_seconds, (
            "the keyword floor is unchanged - it is not what fixes this")

    # What fixes it is knowing the listener asked for a result, which is true
    # of all four however they were worded.
    for query in slips_through + ("what's happening in the Chiefs game",):
        assert ttl_for(query, outcome_dependent=True) <= settings.cache_ttl_volatile, (
            f"{query!r} asks for a result and must not keep for a day")


def test_an_event_under_way_is_not_cacheable_at_all():
    """No TTL is short enough for a score. Ten seconds still serves one
    listener a state another listener already watched change, and the entry
    would reach Explore, which replays episodes as finished ones."""
    assert ttl_for("Chiefs game", live_status="in_progress") == 0
    assert ttl_for("why is the sky blue", live_status="in_progress") == 0


def test_a_finished_event_keeps_for_as_long_as_anything_else():
    """`final` is established by evidence and does not move again. Shortening
    it would throw away the shared-cache discount on exactly the episodes most
    worth sharing - the fix must not make ordinary caching worse."""
    assert ttl_for("Chiefs game", live_status="final",
                   outcome_dependent=True) == settings.cache_ttl_seconds


def test_a_scheduled_event_keeps_for_a_while_and_not_a_day():
    """A preview written this morning is honest this afternoon and wrong once
    it kicks off."""
    ttl = ttl_for("Chiefs game", live_status="scheduled", outcome_dependent=True)
    assert 0 < ttl < settings.cache_ttl_seconds


def test_an_unestablished_status_never_reads_as_finished():
    """`unknown` is the state a failed, stale or unconfigured lookup reports.
    Treating it as `final` would make a provider outage into a day-long cache
    entry about a game nobody looked at."""
    assert ttl_for("Chiefs game", live_status="unknown",
                   outcome_dependent=True) <= settings.cache_ttl_volatile


def test_ordinary_static_content_is_completely_untouched():
    """The fix must be invisible to everything that is not about a moment -
    otherwise it trades a correctness bug for a cost one."""
    for query in ("why is the sky blue", "how does a heat pump work",
                  "the offside rule explained"):
        assert ttl_for(query) == settings.cache_ttl_seconds
        assert ttl_for(query, outcome_dependent=False,
                       recency_days=0) == settings.cache_ttl_seconds


def test_evidence_that_had_to_be_fresh_makes_the_episode_a_claim_about_today():
    assert ttl_for("Nvidia", recency_days=1) <= settings.cache_ttl_volatile
    assert ttl_for("Nvidia", recency_days=30) == settings.cache_ttl_seconds


def test_both_write_sites_use_the_one_function_with_the_live_state():
    """Same doctrine as `key_for`: two implementations of "how long does this
    keep" drift, and a prefetcher caching for longer than a tap would is a
    prefetcher that publishes staleness. Read from the source, because a rule
    nothing enforces is a rule that lasts until the next refactor."""
    import inspect

    import prefetch as prefetch_mod

    serving = inspect.getsource(PodcastPipeline._stream_pcm)
    # The tail every script warm shares, streamed or batched (§654).
    warming = inspect.getsource(prefetch_mod.Prefetcher._store)
    for name, source in (("the serving path", serving), ("prefetch", warming)):
        assert "ttl_for(" in source, f"{name} does not compute a TTL"
        assert "live_status=" in source, (
            f"{name} computes a TTL without the live state")
        assert "outcome_dependent=" in source, (
            f"{name} computes a TTL without knowing if the answer is a result")


def test_personal_queries_are_never_shared():
    assert not is_shareable("summarize my medical results")
    assert not is_shareable("what should I do about our mortgage")
    assert not is_shareable("what is known about alice@example.com")
    assert is_shareable("recap of week 5 of the NFL season")


def test_ordinary_phrasing_is_not_mistaken_for_a_personal_query():
    """'give me a recap' is not personal - treating it so kills the hit rate."""
    for q in [
        "give me a recap of week 5 of the NFL season",
        "tell me why the sky is blue",
        "I want a briefing on the election",
        "can we get a summary of the moon landing",
    ]:
        assert is_shareable(q), q


def test_personal_queries_bypass_the_cache_entirely():
    cache = MemoryScriptCache()
    gen = CountingGenerator()
    plan = plan_episode("a briefing on my lab results", 1)
    for _ in range(2):
        stats = GenerationStats()
        _run_episode(PodcastPipeline(generator=gen, engine=DebugEngine(), cache=cache), plan, stats)
        assert stats.cache == "miss"
    assert gen.calls == 2, "personal queries must always be regenerated"


def test_expired_entries_are_not_served(tmp_path):
    cache = SqliteScriptCache(str(tmp_path / "c.db"))
    cache.put("k", ["One sentence."], ttl=-1, query="q")
    assert cache.get("k") is None
    cache.put("k2", ["One sentence."], ttl=60, query="q")
    assert cache.get("k2") == ["One sentence."]


@pytest.mark.sqlite_file
def test_expired_entries_are_actually_deleted(tmp_path, kept_only_while_current):
    """Filtering expired rows on read is not enough - the file still grows.

    purge_expired existed but nothing called it, so scripts.db kept every
    expired row for the life of the deployment. The app now calls it at
    startup; this pins both halves: the row goes, the live one stays.
    """
    import sqlite3

    path = str(tmp_path / "purge.db")
    cache = SqliteScriptCache(path)
    cache.put("live", ["Still good."], ttl=3600, query="fresh")
    cache.put("stale", ["Long gone."], ttl=-1, query="old")

    def rows() -> int:
        with sqlite3.connect(path) as conn:
            return conn.execute("SELECT COUNT(*) FROM scripts").fetchone()[0]

    assert rows() == 2, "an expired row is still on disk until something deletes it"
    assert cache.purge_expired() == 1
    assert rows() == 1
    assert cache.get("live") == ["Still good."]


@pytest.mark.sqlite_file
def test_the_hourly_tidy_purges_the_script_cache(tmp_path, monkeypatch, kept_only_while_current):
    """The wiring, not just the method. The purge ran at boot until §763;
    it is the tidy loop's now, which lifespan starts (its own test)."""
    import app as appmod

    cache = SqliteScriptCache(str(tmp_path / "startup.db"))
    cache.put("stale", ["Long gone."], ttl=-1, query="old")
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", cache)
    monkeypatch.setattr(appmod, "_hold_sent_episodes", lambda: 0)

    async def run() -> None:
        task = asyncio.create_task(appmod._tidy_stores_forever(every=3600, first=0))
        for _ in range(200):
            if appmod._TIDY.get("removed"):
                break
            await asyncio.sleep(0.01)
        task.cancel()

    appmod._TIDY.clear()
    asyncio.run(run())
    assert appmod._TIDY["removed"]["scripts"] == 1
    assert cache.get("stale") is None
    import sqlite3
    with sqlite3.connect(str(tmp_path / "startup.db")) as conn:
        assert conn.execute("SELECT COUNT(*) FROM scripts").fetchone()[0] == 0


def test_sqlite_cache_is_visible_to_another_process_instance(tmp_path):
    """Different uvicorn workers must see each other's entries."""
    path = str(tmp_path / "shared.db")
    SqliteScriptCache(path).put("k", ["Shared across workers."], ttl=300, query="q")
    assert SqliteScriptCache(path).get("k") == ["Shared across workers."]


def test_a_broken_cache_never_breaks_an_episode(tmp_path):
    cache = SqliteScriptCache(str(tmp_path / "c.db"))
    cache.path = "/nonexistent/directory/c.db"
    cache._local = type(cache._local)()  # force a fresh, failing connection
    plan = plan_episode("a question", 1)
    stats = GenerationStats()
    _run_episode(PodcastPipeline(generator=FakeGenerator(), engine=DebugEngine(), cache=cache), plan, stats)
    assert stats.audio_seconds > 0, "a cache failure must degrade to normal generation"


# --------------------------------------------------------------------------
# Cold open continuity
#
# Regression for a reported bug: five seconds of audio, then five seconds of
# dead air, then the rest. The opener covered only part of the research wait,
# and the listener heard the shortfall as silence.
# --------------------------------------------------------------------------

OPENER_SENTENCES = ["Opener one.", "Opener two.", "Opener three.", "Opener four."]


class SlowResearchGenerator:
    """A model whose main script takes `delay` seconds to start arriving."""

    def __init__(self, delay: float):
        self.delay = delay

    async def cold_open(self, plan):
        for sentence in OPENER_SENTENCES:
            yield sentence

    async def stream_sentences(self, plan, notes=None):
        await asyncio.sleep(self.delay)
        for i in range(60):
            yield f"Body sentence {i} of the real briefing."

    async def top_up(self, plan, spoken_so_far, words_needed, notes=None):
        for i in range(30):
            yield f"Extra sentence {i}."


def _episode(delay, minutes=2):
    plan = plan_episode("a topic", minutes)
    stats = GenerationStats()
    pipeline = PodcastPipeline(
        generator=SlowResearchGenerator(delay), engine=DebugEngine(), cache=None
    )

    async def run():
        async for _ in pipeline.stream_pcm(plan, stats):
            pass

    asyncio.run(run())
    opener_spoken = [s for s in stats.script if s.startswith("Opener")]
    return stats, opener_spoken












@pytest.mark.parametrize("delay", [0.0, 1.0, 3.0])
def test_duration_holds_whatever_the_research_latency(delay):
    stats, _ = _episode(delay)
    # Within one sentence: a take is fitted at one speed (§1002).
    assert abs(stats.audio_seconds - 120) <= 3.5




def test_the_script_is_told_what_time_it_is():
    """Without a clock the model cannot tell current news from stale news."""
    prompt = build_prompt(plan_episode("tour championship update", 3))
    assert now_line().split(" at ")[0] in prompt, "the current date must reach the model"
    assert "newest information" in prompt


def test_a_follow_up_is_told_not_to_repeat_what_was_heard():
    plain = build_prompt(plan_episode("the prize money", 3))
    follow = build_prompt(plan_episode("the prize money", 3, context="The Tour Championship"))
    assert "FOLLOW-UP" not in plain
    assert "FOLLOW-UP" in follow
    assert "The Tour Championship" in follow
    assert "Do not re-explain" in follow


def test_a_follow_up_is_cached_separately_from_the_same_question_asked_cold():
    from cache import cache_key

    cold = cache_key("the prize money", 3)
    follow = cache_key("the prize money", 3, None, "The Tour Championship")
    assert cold != follow, "a follow-up is a different episode from the same words asked cold"


class ShortOpenerGenerator(SlowResearchGenerator):
    """An opener that runs out long before the script is ready."""

    async def cold_open(self, plan):
        yield "Only one framing sentence."




class ShortOpenerSlowBody:
    """A one-sentence opener and a script that takes a long time to start."""

    def __init__(self, delay: float):
        self.delay = delay
        self.opener_calls = 0

    async def cold_open(self, plan):
        self.opener_calls += 1
        yield "One short framing sentence."

    async def stream_sentences(self, plan, notes=None):
        await asyncio.sleep(self.delay)
        for i in range(80):
            yield f"Body sentence {i} of the researched briefing."

    async def top_up(self, plan, spoken_so_far, words_needed, notes=None):
        for i in range(40):
            yield f"Extra {i}."


def _run_with_slow_body(delay, minutes=3):
    plan = plan_episode("a topic", minutes)
    stats = GenerationStats()
    generator = ShortOpenerSlowBody(delay)
    pipeline = PodcastPipeline(generator=generator, engine=DebugEngine(), cache=None)

    async def run():
        async for _ in pipeline.stream_pcm(plan, stats):
            pass

    asyncio.run(run())
    return stats, generator












def test_a_short_script_is_not_padded_back_to_length():
    """A briefing that runs out of substance should end, not be stretched."""
    assert not hasattr(settings, "allow_topups")   # deleted, §921

    class BriefGenerator:
        async def stream_sentences(self, plan, notes=None):
            for i in range(6):
                yield f"A genuinely substantive sentence number {i}."

        async def top_up(self, plan, spoken_so_far, words_needed, notes=None):
            raise AssertionError("top-up must not run when padding is disabled")
            yield ""  # pragma: no cover

    plan = plan_episode("a topic", 5)
    stats = GenerationStats()
    pipeline = PodcastPipeline(generator=BriefGenerator(), engine=DebugEngine(), cache=None)

    async def run():
        async for _ in pipeline.stream_pcm(plan, stats):
            pass

    asyncio.run(run())
    assert stats.topups == 0
    assert stats.audio_seconds < 300, "the episode should end early rather than pad"


def test_the_brief_does_not_demand_a_word_count_above_all_else():
    """The old prompt said the length contract was the most important thing."""
    prompt = build_prompt(plan_episode("anything", 5))
    assert "most important requirement" not in prompt
    assert "not a quota" in prompt
    assert "resolves early, stop" in prompt


def test_the_brief_no_longer_imposes_a_section_template():
    """Fixed beats forced the model to invent content for sections it had none for."""
    prompt = build_prompt(plan_episode("recap of a golf tournament", 5))
    for beat in ("one-line hook", "the essential background", "what to watch next"):
        assert beat not in prompt, f"the {beat!r} template beat is still being imposed"


# --------------------------------------------------------------------------
# Style examples
#
# Rules describe a style; examples demonstrate one, and a model matches a
# demonstration far more closely. This is the most direct control over the
# writing, so the loading has to be predictable.
# --------------------------------------------------------------------------


@pytest.mark.before_ear
def test_no_examples_leaves_the_prompt_untouched(monkeypatch):
    import script_generator as sg

    monkeypatch.setattr(sg, "STYLE_EXAMPLES", [])
    # Before-and-after pairs are examples too, and six are committed (§626).
    monkeypatch.setattr(sg, "TEACHING_PAIRS", [])
    assert sg.system_prompt() == sg.SYSTEM_PROMPT


@pytest.mark.before_ear
def test_examples_reach_the_model_framed_as_voice_not_fact(monkeypatch):
    """A borrowed fact would be a hallucination; only the sound should carry."""
    import script_generator as sg

    monkeypatch.setattr(
        sg, "STYLE_EXAMPLES", [("the offside rule", "A player is offside if...")]
    )
    prompt = sg.system_prompt()
    assert "A player is offside if..." in prompt
    assert "house voice" in prompt
    assert "not borrow its facts" in prompt


def test_examples_are_read_from_disk(tmp_path, monkeypatch):
    import script_generator as sg

    (tmp_path / "examples").mkdir()
    (tmp_path / "examples" / "1-a-topic.txt").write_text(
        "what is a heat pump\n\nIt moves heat rather than making it.\n"
    )
    # Loading clears the shared minutes table (§286); give the real one back.
    monkeypatch.setattr(sg, "EXAMPLE_MINUTES", dict(sg.EXAMPLE_MINUTES))
    monkeypatch.setattr(sg, "EXAMPLE_STEMS", dict(sg.EXAMPLE_STEMS))
    monkeypatch.setattr(sg, "__file__", str(tmp_path / "script_generator.py"))
    loaded = sg.load_style_examples()
    assert loaded == [("what is a heat pump", "It moves heat rather than making it.")]


def test_a_malformed_example_is_skipped_not_fatal(tmp_path, monkeypatch):
    """A typo in one file must not stop the app writing anything at all."""
    import script_generator as sg

    (tmp_path / "examples").mkdir()
    (tmp_path / "examples" / "1-broken.txt").write_text("no blank line so no script")
    (tmp_path / "examples" / "2-fine.txt").write_text("a query\n\nA script.\n")
    # Loading clears the shared minutes table (§286); give the real one back.
    monkeypatch.setattr(sg, "EXAMPLE_MINUTES", dict(sg.EXAMPLE_MINUTES))
    monkeypatch.setattr(sg, "EXAMPLE_STEMS", dict(sg.EXAMPLE_STEMS))
    monkeypatch.setattr(sg, "__file__", str(tmp_path / "script_generator.py"))
    assert sg.load_style_examples() == [("a query", "A script.")]


# --------------------------------------------------------------------------
# A FAM episode is a story
#
# The differentiator: not a briefing with storytelling added, but information
# delivered as narrative. Two failure modes bracket it - a flat list of facts on
# one side, and scene-setting that makes a listener think "get to the point" on
# the other. These assert the prompt guards both.
# --------------------------------------------------------------------------


def test_the_prompt_asks_for_narrative_not_a_list():
    from script_generator import SYSTEM_PROMPT

    assert "Because, therefore, but" in SYSTEM_PROMPT, "causation, not chronology"
    assert "Tension then release" in SYSTEM_PROMPT


def test_the_prompt_guards_against_over_storytelling():
    """The listener must never think 'get to the point'."""
    from script_generator import SYSTEM_PROMPT

    assert "get to the point" in SYSTEM_PROMPT
    assert "Atmosphere on its own is cut" in SYSTEM_PROMPT
    for banned in ("picture this", "imagine"):
        assert banned in SYSTEM_PROMPT.lower(), f"{banned!r} should be called out"


def test_the_opening_is_the_lede_and_the_nut_graf():
    """Reversed on purpose (PROBLEMS.md §930, decision D3a): the rule was
    "do not state your conclusion in sentence one", a story opening a
    question, and it argued with the four-part frame every episode is now
    held to. The opening is the lede - what happened, in particulars - and
    the nut graf, why it matters now; hiding what happened is a delay."""
    from script_generator import SYSTEM_PROMPT

    assert "nowhere to go after that" not in SYSTEM_PROMPT
    assert "The lede lands them in the actual situation" in SYSTEM_PROMPT
    assert "Then the nut graf" in SYSTEM_PROMPT
    assert "a lede that hides it for suspense is a delay" in SYSTEM_PROMPT
    assert "Four parts: the lede, the nut graf, the body, the close." in SYSTEM_PROMPT


def test_length_describes_story_scope_not_a_section_template():
    """A fixed beat template forced invented content; scope guides instead."""
    short = build_prompt(plan_episode("a topic", 1))
    long = build_prompt(plan_episode("a topic", 10))
    assert "answered fully" in short
    assert "full arc" in long
    for beat in ("one-line hook", "the essential background", "what to watch next"):
        assert beat not in long


# --------------------------------------------------------------------------
# Annexation: hold the listener rather than conclude at them
#
# A good ending is still an exit - it gives permission to leave. The aim is that
# leaving takes a deliberate act, so every resolution opens the next question
# and the last line widens instead of wrapping up.
# --------------------------------------------------------------------------


def test_the_prompt_forbids_teasing_the_next_episode():
    """Deliberate reversal: episodes close, they no longer widen.

    The old rules told the writer to leave one thread standing and end pointed
    at it. Heard back to back that reads as a tease at the end of every
    episode, so the ending now lands and stops. The Go Deeper suggestion did
    not go away - it moved off the script entirely and onto the silent
    <<NEXT>> line, where it costs the listener nothing.
    """
    from script_generator import SYSTEM_PROMPT

    assert "Never tease" in SYSTEM_PROMPT
    assert "Land it, then stop" in SYSTEM_PROMPT
    assert "Never ask the listener a question at the end" in SYSTEM_PROMPT
    for gone in ("Do not end. Widen", "Never build an exit", "Leave exactly one thread"):
        assert gone not in SYSTEM_PROMPT, f"{gone!r} is the doctrine that was removed"
    # Summarising was never the point of the change and stays banned by name.
    for exit_signal in ("to sum up", "in conclusion", "the bottom line is"):
        assert exit_signal in SYSTEM_PROMPT, f"{exit_signal!r} should be banned by name"


def test_the_prompt_asks_the_writer_to_speak_from_inside():
    """Annexation means the listener is already in, not being shown round."""
    from script_generator import SYSTEM_PROMPT

    assert "Speak from inside" in SYSTEM_PROMPT
    assert "as you may know" in SYSTEM_PROMPT
    assert "point of view" in SYSTEM_PROMPT


def test_the_brief_asks_for_momentum_and_a_clean_finish():
    prompt = build_prompt(plan_episode("a topic", 3))
    assert "make the next thing matter more" in prompt
    assert "Finish when the answer is finished" in prompt
    assert "Do not tease" in prompt
    assert "<<NEXT:" in prompt


def test_the_brief_puts_answering_the_question_before_the_craft():
    """Satisfied first, curious second - and the brief has to say so."""
    prompt = build_prompt(plan_episode("a topic", 3))
    assert "Answer them." in prompt
    assert prompt.index("Answer them.") < prompt.index("Finish when the answer is finished")


def test_the_prompt_says_the_episode_closes():
    """Nothing is held back for a later episode, and nothing is dangled."""
    from script_generator import SYSTEM_PROMPT

    assert "Answer them." in SYSTEM_PROMPT
    assert "satisfied first, curious second" in SYSTEM_PROMPT.lower()
    assert "the episode **closes**" in SYSTEM_PROMPT
    assert "do not leave a hook dangling" in SYSTEM_PROMPT
    # The job has to outrank the craft, so it has to come before it.
    assert SYSTEM_PROMPT.index("Answer them.") < SYSTEM_PROMPT.index("How it ends:")


def test_the_next_line_is_a_prediction_the_script_never_hints_at():
    """Go Deeper still needs a suggestion; the episode just stops supplying it.

    It is read off what the episode covered and the script is explicitly
    barred from gesturing at it, which is what the listener was hearing as a
    tease. Since §710 (the owner) it is the way down - a narrower thing the
    episode touched in passing - not the likeliest next question, which
    usually led back across the same ground.
    """
    from script_generator import SYSTEM_PROMPT

    assert "<<NEXT:" in SYSTEM_PROMPT
    assert "This is a *prediction*, not a promise" in SYSTEM_PROMPT
    assert "must not gesture at it" in SYSTEM_PROMPT
    assert "way down, not the way across" in SYSTEM_PROMPT
    assert "never spoken" in SYSTEM_PROMPT


def test_the_thread_marker_is_extracted_and_never_spoken():
    from script_generator import clean_for_speech, extract_thread

    script = "She filed the appeal on Tuesday.\n\n<<NEXT: whether the appeal is heard at all>>"
    assert extract_thread(script) == "whether the appeal is heard at all"
    assert "NEXT" not in clean_for_speech(script)
    assert clean_for_speech(script) == "She filed the appeal on Tuesday."


def test_a_half_written_marker_is_never_spoken_either():
    """The marker arrives in stream chunks; a partial one must not be read out."""
    from script_generator import clean_for_speech

    assert clean_for_speech("The count is still going. <<NEX") == "The count is still going."


def test_no_marker_is_not_an_error():
    from script_generator import extract_thread

    assert extract_thread("A script that named nothing.") == ""


def test_the_thread_survives_a_cache_hit():
    """The suggestion must still be there when the script is replayed for free."""
    cache = MemoryScriptCache()
    cache.put("k", ["One sentence."], ttl=60, query="q", thread="what happens to the levy")
    assert cache.thread("k") == "what happens to the levy"


def test_the_pipeline_carries_the_thread_out_of_generation():
    class Threaded:
        client = None

        async def stream_sentences(self, plan, notes=None):
            if notes is not None:
                notes.thread = "why the rule expires in March"
            yield "A sentence with substance in it."

    pipeline = PodcastPipeline(generator=Threaded(), engine=DebugEngine(), cache=None)
    stats = GenerationStats()

    async def run():
        async for _ in pipeline.stream_pcm(plan_episode("a topic", 1), stats):
            pass

    asyncio.run(run())
    assert stats.thread == "why the rule expires in March"
    assert stats.as_dict()["thread"] == "why the rule expires in March"


def test_the_marker_is_never_spoken_even_when_it_arrives_in_pieces():
    """The real risk of the feature: a marker read aloud, or half of one.

    The model streams token by token, so "<<NEXT: ...>>" reliably arrives split
    across several events - and one of those fragments ends in a full stop.
    """
    import script_generator

    chunks = [
        "She filed the appeal on Tuesday. ",
        "The clerk has not listed it.",
        "\n\n<<NE",
        "XT: whether the appe",
        "al is heard at all>>",
    ]

    class _Stream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        @property
        async def text_stream(self):  # pragma: no cover - replaced below
            raise AssertionError

        async def get_final_message(self):
            class _Msg:
                stop_reason = "end_turn"

            return _Msg()

    async def _text_stream():
        for chunk in chunks:
            yield chunk

    stream = _Stream()
    type(stream).text_stream = property(lambda self: _text_stream())

    class _Messages:
        def stream(self, **kwargs):
            return stream

    class _Client:
        messages = _Messages()

    gen = script_generator.ScriptGenerator.__new__(script_generator.ScriptGenerator)
    gen.client = _Client()
    notes = script_generator.ScriptNotes()

    async def run():
        # search=False: every episode is researched by default now
        # (PROBLEMS.md 76), and this test is about marker stripping. A
        # real retrieval here would fail on a machine with no PARALLEL_API_KEY
        # and say nothing about the marker.
        plan = plan_episode("the appeal", 1, search=False)
        return [s async for s in gen.stream_sentences(plan, notes)]

    spoken = asyncio.run(run())
    assert notes.thread == "whether the appeal is heard at all"
    for sentence in spoken:
        assert "<" not in sentence and "NEXT" not in sentence, sentence
    assert " ".join(spoken) == "She filed the appeal on Tuesday. The clerk has not listed it."


def test_the_prompt_asks_for_the_angle_before_the_writing():
    """What actually produced a good script: a correction, not a summary.

    The strongest episodes come from finding the thing the listener has
    slightly wrong and going under the stock answer. Those two moves are
    upstream of every craft rule below them, so they are stated before the
    opening rules rather than among them.
    """
    from script_generator import SYSTEM_PROMPT

    assert "Find what they have slightly wrong" in SYSTEM_PROMPT
    assert "Go under the obvious answer" in SYSTEM_PROMPT
    assert SYSTEM_PROMPT.index("Go under the obvious") < SYSTEM_PROMPT.index("The opening:")


def test_the_prompt_handles_questions_about_the_listeners_own_life():
    """"How should I think in the morning" is not a briefing about people."""
    from script_generator import SYSTEM_PROMPT

    assert 'Say "you" when the question is theirs' in SYSTEM_PROMPT
    assert "leave them something usable" in SYSTEM_PROMPT


def test_the_ending_rules_are_stated_once_each():
    """The dedup pass: each ending rule appears in one place, not three."""
    from script_generator import SYSTEM_PROMPT

    # The ending rules were once spread over three bullets in two sections.
    # One section, one statement each - now for closing rather than widening.
    assert SYSTEM_PROMPT.count("Land it, then stop") == 1
    assert SYSTEM_PROMPT.count("Never tease") == 1
    assert SYSTEM_PROMPT.count("<<NEXT:") == 1


def test_the_prompt_stays_lean():
    """A guard rail, not a target - it fails loudly if the prompt creeps back.

    Every token here is paid on every episode. The 2,025-token version was
    reached by four rounds of addition with no pass for duplication; this
    catches the next four.

    **Raised once, from 7,600, and the reason is the point of writing it down.**
    PROBLEMS.md §88 added two rules the owner asked for after hearing a real
    episode: situate the listener in the first two sentences, and a result you
    have not read does not exist. That addition came with a dedup pass in the
    same change - the `<<NEXT:>>` mechanics no longer explained twice, the
    orienting contrast folded into the bullet it restates - which gave back
    roughly seven hundred of the eight hundred characters it cost. So the bound
    moved by the residue, not by the addition.

    That is the distinction this number exists to enforce, and moving it is not
    a way around it: creep is addition with no pass for duplication, and the
    way past this test is to do the pass, not to raise the bound again.
    """
    from script_generator import SYSTEM_PROMPT

    assert len(SYSTEM_PROMPT) < 7800, (
        f"system prompt is {len(SYSTEM_PROMPT)} chars (~{len(SYSTEM_PROMPT)//4} "
        "tokens); dedup before adding more, and prefer an example over a rule"
    )
