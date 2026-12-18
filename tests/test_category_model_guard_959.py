"""§959: the category placer, auditor and screen reach Claude directly, not
through `agents/models.py`, so they carry the agent layer's own test of a
model - one exact id, never a moving alias, and one `metering.PRICES` prices.
A refused model costs nothing: the batch waits and no client is built."""
import asyncio
import dataclasses

import pytest

import config
import metering


def test_the_alias_list_is_the_agent_layers():
    from agents.models import MOVING
    assert tuple(metering.MOVING_ALIASES) == tuple(MOVING)


def test_the_defaults_pass():
    s = config.settings
    assert metering.model_refusal(s.category_screen_model) == ""
    assert metering.model_refusal(s.categories_model) == ""
    assert metering.model_refusal("claude-haiku-5-5") == ""


@pytest.mark.parametrize("model,word", [
    ("claude-sonnet-latest", "moving alias"),
    ("CLAUDE-HAIKU-LATEST", "moving alias"),
    ("claude-made-up-9", "no price"),
    ("", "no model"),
    (None, "no model"),
])
def test_a_bad_model_is_refused_with_its_reason(model, word):
    assert word in metering.model_refusal(model)


def _refuse(monkeypatch, **fields):
    monkeypatch.setattr(config, "settings",
                        dataclasses.replace(config.settings, **fields))
    import anthropic_client

    built = []

    def boom(*a, **k):
        built.append(1)  # recorded: the call sits inside a try that swallows
        raise RuntimeError("a refused model must not build a client")
    monkeypatch.setattr(anthropic_client, "build_async_client", boom)
    return built


def test_the_screen_refuses_before_any_call(monkeypatch):
    import category_screen
    built = _refuse(monkeypatch, category_screen_model="claude-sonnet-latest")
    assert asyncio.run(category_screen.claude_screen("x")) is None
    assert built == []


def test_the_auditor_refuses_before_any_call(monkeypatch):
    import category_gate
    built = _refuse(monkeypatch, categories_model="claude-made-up-9")
    assert asyncio.run(category_gate.claude_auditor("x")) is None
    assert built == []


def test_the_placer_refuses_before_any_call(monkeypatch):
    import categories
    built = _refuse(monkeypatch, categories_model="claude-haiku-latest",
            categories_place=True)

    class Store:
        def get(self, name):
            return {"name": name}
    assert asyncio.run(categories.place(Store(), ["curling"], now=1.0)) == 0
    assert built == []
