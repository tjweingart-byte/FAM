"""An episode's register (§791): a table in code from its category, grave
wins and stays, off until a setting has been heard, and the same audio key."""
import asyncio

import pytest

import dataclasses

import config
import expression_trial
import voice_register


@pytest.fixture
def tree():
    import categories
    import topics

    t = topics.category_tree()
    categories.apply_seed(t)
    return t


@pytest.fixture
def on(monkeypatch, tree):
    monkeypatch.setattr(voice_register, "settings", dataclasses.replace(
        voice_register.settings, voice_register="warmer"))


def test_off_by_default_and_everything_is_plain():
    assert config.Settings().voice_register == ""
    assert voice_register.step() == ""
    assert voice_register.for_episode("nfl", "who won the Eagles game") == "plain"
    assert voice_register.generation("lively") == {}


def test_env_example_copies_the_default():
    lines = open(".env.example").read().splitlines()
    assert "VOICE_REGISTER=" in lines


def test_an_unknown_step_is_off(monkeypatch):
    monkeypatch.setattr(voice_register, "settings", dataclasses.replace(
        voice_register.settings, voice_register="ecstatic"))
    assert voice_register.step() == ""
    assert voice_register.for_episode("nfl", "the Eagles") == "plain"


@pytest.mark.parametrize("node", ["sports", "nfl", "boxing", "film",
                                  "television", "celebrity", "video games"])
def test_sport_and_entertainment_are_lively(on, node):
    assert voice_register.for_episode(node, "what happened") == "lively"


@pytest.mark.parametrize("node", ["", "federal reserve", "religion", "history",
                                  "true crime", "medicine", "geopolitical conflict",
                                  "culture", "no such node"])
def test_everything_else_is_todays(on, node):
    assert voice_register.for_episode(node, "what happened") == "plain"


def test_every_table_entry_is_a_node_of_the_tree(tree):
    import topics

    nodes = tree.nodes()
    for name in voice_register.BRANCH_REGISTER:
        assert nodes.get(name) is not None or name in topics.FACETS, name


def test_the_lively_settings_are_the_trials_step(on):
    assert voice_register.generation("lively") == \
        expression_trial.generation_for("warmer")
    assert voice_register.generation("plain") == {}


@pytest.mark.parametrize("words", [
    "Kobe Bryant died in a helicopter crash",
    "the funeral of a Hollywood director",
    "player charged with assault",
    "a fatal crash at Spa",
])
def test_grave_words_keep_a_sports_episode_plain(on, words):
    assert voice_register.for_episode("sports", words) == "plain"
    assert voice_register.for_episode("film", "the weekend", words) == "plain"


@pytest.mark.parametrize("words", [
    "the Chiefs won in sudden death overtime",
    "a dead heat at the Derby", "the group of death draw",
    "Deadpool opened at number one", "the deadline deal",
    "his three-point shooting", "shooting began in Prague",
    "the Memorial Tournament", "die-hard fans", "The Walking Dead finale",
])
def test_everyday_phrases_are_not_grave(words):
    assert not voice_register.grave(words)


def test_a_grave_sentence_lowers_it_for_good(on):
    register = voice_register.for_episode("nfl", "the Eagles game")
    register = voice_register.after(register, "They won by ten.")
    assert register == "lively"
    register = voice_register.after(register, "He died that night.")
    assert register == "plain"
    assert voice_register.after(register, "They won by ten.") == "plain"


# -- through the pipeline ---------------------------------------------------

class _Engine:
    name, sample_rate, takes_generation = "fake", 24000, True

    def __init__(self):
        self.calls = []

    async def synth(self, text, wpm, voice=None, **kwargs):
        self.calls.append(kwargs)
        return b"\0\0"


def _pipeline(engine, cache=None):
    import pipeline as pipeline_mod

    pipe = pipeline_mod.PodcastPipeline.__new__(pipeline_mod.PodcastPipeline)
    pipe.engine, pipe.voice, pipe.ahead, pipe.cache = engine, None, False, cache
    return pipe, pipeline_mod


def _say(pipe, pipeline_mod, stats, *sentences):
    from audio_utils import PaceController

    pace = PaceController(target_seconds=60.0, total_words=150, sample_rate=24000)

    async def run():
        for sentence in sentences:
            await pipe._synth(sentence, 150.0, stats, pace)
    asyncio.run(run())


class _Notes:
    def __init__(self, node="", brief=None):
        self.category_placement = type("P", (), {"node": node})()
        self.register_brief = brief


def test_off_the_voice_is_called_exactly_as_before():
    engine = _Engine()
    pipe, mod = _pipeline(engine)
    stats = mod.GenerationStats(query="who won the Eagles game")
    stats.register_notes = _Notes("nfl")
    _say(pipe, mod, stats, "They won by ten.")
    assert engine.calls == [{}]
    assert stats.register is None


def test_a_sports_episode_is_asked_for_lively_until_a_grave_sentence(on):
    engine = _Engine()
    pipe, mod = _pipeline(engine)
    stats = mod.GenerationStats(query="who won the Eagles game")
    stats.register_notes = _Notes("nfl")
    _say(pipe, mod, stats, "They won by ten.", "A fan died in the stands.",
         "The game went on.")
    lively = {"generation": expression_trial.generation_for("warmer")}
    assert engine.calls == [lively, {}, {}]
    assert stats.register == "plain"


def test_the_briefs_category_serves_when_nobody_placed_it(on):
    engine = _Engine()
    pipe, mod = _pipeline(engine)
    brief = type("B", (), {"subject": "Oscars", "category": "film",
                           "category_path": ["culture", "film"]})()
    stats = mod.GenerationStats(query="who won best picture")
    stats.register_notes = _Notes("", brief)
    _say(pipe, mod, stats, "It won six.")
    assert engine.calls[0].get("generation")


def test_a_money_episode_and_an_engine_without_the_field_stay_plain(on):
    engine = _Engine()
    pipe, mod = _pipeline(engine)
    stats = mod.GenerationStats(query="what did the Fed do")
    stats.register_notes = _Notes("federal reserve")
    _say(pipe, mod, stats, "It held rates.")
    assert engine.calls == [{}]

    old = _Engine()
    old.takes_generation = False
    pipe, mod = _pipeline(old)
    stats = mod.GenerationStats(query="who won the Eagles game")
    stats.register_notes = _Notes("nfl")
    _say(pipe, mod, stats, "They won by ten.")
    assert old.calls == [{}]


def test_a_replay_of_a_kept_script_reads_the_stored_node(on):
    class Cache:
        def category_node(self, key):
            return "boxing"

        def title(self, key):
            return "The fight"

    engine = _Engine()
    pipe, mod = _pipeline(engine, Cache())
    stats = mod.GenerationStats(query="the fight", audio_key="k")
    _say(pipe, mod, stats, "He won on points.")
    assert engine.calls[0].get("generation")


def test_a_worker_that_ignored_it_ends_the_asking(on):
    engine = _Engine()
    engine.generation_ignored = True
    pipe, mod = _pipeline(engine)
    stats = mod.GenerationStats(query="who won the Eagles game")
    stats.register_notes = _Notes("nfl")
    _say(pipe, mod, stats, "They won by ten.", "Then they left.")
    assert engine.calls == [{}, {}]


def test_the_audio_key_does_not_name_the_register(on):
    """Kept audio is one voicing, whole: no key for the register to split."""
    import inspect

    import cache

    assert "generation" not in inspect.signature(cache.SqliteScriptCache.put_audio).parameters


def test_the_remote_engine_sends_it_and_notices_a_worker_that_ignores_it(monkeypatch):
    import remote_voice

    engine = remote_voice.RemoteChatterboxEngine.__new__(
        remote_voice.RemoteChatterboxEngine)
    monkeypatch.setattr(remote_voice.RemoteChatterboxEngine,
                        "_generation_ignored_at", 0.0)
    sent = []
    reply = {}

    class Endpoint:
        url, rung, transport = "http://w", "test", "http"

    async def endpoint(self, config):
        return Endpoint()

    async def speak(self, payload, config, where):
        sent.append(payload)
        return dict(reply, audio="x")

    monkeypatch.setattr(remote_voice.RemoteChatterboxEngine, "_endpoint", endpoint)
    monkeypatch.setattr(remote_voice.RemoteChatterboxEngine, "_speak", speak)
    monkeypatch.setattr(remote_voice.RemoteChatterboxEngine, "_refuse_other_voice",
                        lambda *a, **k: None)
    monkeypatch.setattr(remote_voice.RemoteChatterboxEngine, "_pcm_from",
                        lambda self, output, config: b"\0\0")
    monkeypatch.setattr(remote_voice.voice_lanes, "enabled", lambda: False)
    asked = {"exaggeration": 0.65, "cfg_weight": 0.4}

    asyncio.run(engine.synth("Hello.", 150.0))
    assert "generation" not in sent[-1] and not engine.generation_ignored

    reply["generation"] = asked
    asyncio.run(engine.synth("Hello.", 150.0, generation=asked))
    assert sent[-1]["generation"] == asked and not engine.generation_ignored

    reply.clear()
    asyncio.run(engine.synth("Hello.", 150.0, generation=asked))
    assert engine.generation_ignored


def test_words_left_out_on_purpose_are_out():
    for word in voice_register.DELIBERATELY_ABSENT:
        assert word not in voice_register.GRAVE_WORDS
    assert voice_register.grave("two mass shootings this week")
    assert voice_register.grave("the gunman was arrested")
