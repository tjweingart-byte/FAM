"""§922 (episode quality plan, P2.2, `rule:voice-text-is-words`): after
`speakable(respell())`, anything that is not words is reported once an
episode, and the chunk is voiced as it was."""
import time
import types

import pytest
from fastapi.testclient import TestClient

import app as appmod
import pipeline
import pipeline_errors
from spoken_text import residue, speakable

ADMIN = {"X-Admin-Token": "secret"}


@pytest.fixture
def recorded(monkeypatch):
    rows = []
    monkeypatch.setattr(pipeline_errors, "record",
                        lambda *a, **k: rows.append(a))
    return rows


def stats():
    return types.SimpleNamespace(query="the question", title="",
                                 voice_residue_noted=False)


def test_a_clean_chunk_records_nothing(recorded):
    voiced = speakable("The Dow closed at 48,712.35, up 1.2% on Dec. 12.")
    assert residue(voiced) == []
    pipeline._note_voice_residue(voiced, stats())
    assert recorded == []


@pytest.mark.parametrize("voiced, token", [
    ("Here x = y.", "="),
    ("It hit 40°.", "40°."),
    ("It was 7 then.", "7"),
    ("It cost €five.", "€five."),
])
def test_each_symbol_records_once(recorded, voiced, token):
    s = stats()
    pipeline._note_voice_residue(voiced, s)
    pipeline._note_voice_residue(voiced, s)  # the same episode: still once
    assert len(recorded) == 1
    stage, kind, detail, query, severity = recorded[0]
    assert (stage, kind, query, severity) == (
        "voice", pipeline_errors.VOICE_RESIDUE, "the question",
        pipeline_errors.NOTICE)
    assert token in detail.split()


def test_words_and_their_punctuation_are_not_residue():
    text = "Isn't it? “Yes.” (Quiet: fine; done…) Ocasio-Cortez, Sélestat!"
    assert residue(text) == []


def test_a_stray_hyphen_or_symbol_is():
    assert residue("two + two and -dash") == ["+", "-dash"]


def test_an_explanation_exists():
    found = [e for stage, pattern, e in pipeline_errors.EXPLAIN
             if stage == "voice" and pattern == r"^voice text residue"]
    assert found and "§922" in found[0]["what"]


def test_admin_lists_tokens_by_episodes(monkeypatch, tmp_path):
    store = pipeline_errors.ErrorStore(str(tmp_path / "errors.db"))
    pipeline_errors.reset(store)
    try:
        now = time.time()
        store.add([
            pipeline_errors.row("voice", pipeline_errors.VOICE_RESIDUE, "= 7",
                                "a", pipeline_errors.NOTICE, at=now - 60),
            pipeline_errors.row("voice", pipeline_errors.VOICE_RESIDUE, "=",
                                "b", pipeline_errors.NOTICE, at=now - 30),
            pipeline_errors.row("voice", "a chunk ran twice its length", "=",
                                "c", pipeline_errors.NOTICE, at=now - 10),
        ])
        monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
        monkeypatch.setattr(appmod, "ADMIN_TOKEN", "secret")
        client = TestClient(appmod.app)
        assert client.get("/api/admin/voice-residue").status_code == 404  # admin only
        got = client.get("/api/admin/voice-residue", headers=ADMIN).json()["tokens"]
        assert [(t["token"], t["episodes"], t["query"]) for t in got] == [
            ("=", 2, "b"), ("7", 1, "a")]
    finally:
        pipeline_errors.reset(None)
