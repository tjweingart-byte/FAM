"""The owner's listening sheet (PROBLEMS.md §948, Phase 6): twelve kept
episodes, four per surface, the same six yes / no questions, kept as labels
beside the 1-5 scores and never among them. No key, no voice."""
from __future__ import annotations

import json

import pytest

import episode_quality as Q
from tests.test_episode_quality_309 import ADMIN, client  # noqa: F401 - fixture


def _store(tmp_path):
    return Q.QualityStore(str(tmp_path / "q.db"))


def _row(key, origin, at):
    return {"key": key, "sourced": 1000, "at": at, "query": f"q {key}",
            "minutes": 1, "origin": origin, "structure": "", "category": "",
            "title": f"T {key}", "writer_model": "", "prompt": "", "words": 10,
            "word_budget": 10, "sentences": json.dumps(["A sentence."]),
            "evidence": "", "measures": "{}"}


def _fill(store, origin, n, start=0):
    for i in range(n):
        key = '%064x' % (start + i)
        store.record(_row(key, origin, 1000.0 + start + i), now=2000.0 + start + i)


def test_four_per_surface_newest_first_and_nothing_made_up(tmp_path):
    store = _store(tmp_path)
    _fill(store, "search", 6, 0)
    _fill(store, "myfam", 2, 100)
    sheet = Q.listening_sheet(quality_store=store)
    by = {s["surface"]: s["episodes"] for s in sheet["surfaces"]}
    assert len(by["search"]) == 4 and len(by["rails"]) == 2 and by["mixes"] == []
    assert by["search"][0]["query"] == "q " + "%064x" % 5
    assert [q["metric"] for q in sheet["questions"]] == list(Q.LISTEN_METRICS)
    assert len(Q.LISTENING) == 6


def test_an_answered_episode_leaves_the_sheet_and_is_kept_as_labels(tmp_path, monkeypatch):
    store = _store(tmp_path)
    monkeypatch.setattr(Q, "store", lambda: store)
    _fill(store, "dailyfam", 5)
    first = Q.listening_sheet(quality_store=store)["surfaces"][2]["episodes"][0]["episode"]
    kept = Q.answer_sheet(first, {"listen_opened": True, "listen_noise": False})
    assert kept == 2
    scores = {l["metric"]: l["score"] for l in store.labels()}
    assert scores == {"listen_opened": 5, "listen_noise": 1}
    again = [e["episode"] for e in Q.listening_sheet(quality_store=store)["surfaces"][2]["episodes"]]
    assert first not in again and len(again) == 4
    summary = Q.listening_summary(store)
    assert summary["mixes"]["listen_opened"] == {"yes": 1, "answered": 1, "share": 1.0}
    assert summary["mixes"]["listen_noise"]["share"] == 0.0


def test_a_listening_answer_is_not_a_score_for_the_grader(tmp_path, monkeypatch):
    store = _store(tmp_path)
    monkeypatch.setattr(Q, "store", lambda: store)
    _fill(store, "search", 1)
    episode = Q.listening_sheet(quality_store=store)["surfaces"][0]["episodes"][0]["episode"]
    Q.answer_sheet(episode, {"listen_words": True})
    assert store.labelled_grades() == []
    assert len(store.unlabelled()) == 1, "still waits for its 1-5 scores"
    assert all(c["labelled"] == 0 for c in Q.calibration(store.labelled_grades(),
                                                         store.labels()).values())


def test_an_unknown_question_keeps_nothing(tmp_path, monkeypatch):
    store = _store(tmp_path)
    monkeypatch.setattr(Q, "store", lambda: store)
    _fill(store, "search", 1)
    episode = Q.listening_sheet(quality_store=store)["surfaces"][0]["episodes"][0]["episode"]
    with pytest.raises(ValueError):
        Q.answer_sheet(episode, {"listen_opened": True, "hook": True})
    with pytest.raises(ValueError):
        Q.answer_sheet(episode, {"listen_opened": 5})
    assert store.labels() == []


def test_the_admin_sheet_end_to_end(client):  # noqa: F811
    q = "what a chaotic press conference signals about the fight"
    r = client.get(f"/api/audio?q={q}&minutes=1&fmt=pcm&surface=search")
    assert r.status_code == 200
    assert client.get("/api/admin/quality/listening").status_code == 404
    sheet = client.get("/api/admin/quality/listening", headers=ADMIN).json()
    [ep] = sheet["surfaces"][0]["episodes"]
    assert ep["query"] == q
    bad = client.post("/api/admin/quality/listening", headers=ADMIN,
                      json={"episode": ep["episode"], "answers": {"hook": True}})
    assert bad.status_code == 422
    ok = client.post("/api/admin/quality/listening", headers=ADMIN,
                     json={"episode": ep["episode"],
                           "answers": {m: True for m in Q.LISTEN_METRICS}})
    assert ok.json() == {"ok": True, "kept": 6}
    after = client.get("/api/admin/quality/listening", headers=ADMIN).json()
    assert after["surfaces"][0]["episodes"] == []
    assert after["so_far"]["search"]["listen_opened"]["share"] == 1.0
    # The replay the card plays never writes.
    replay = client.get(f"/api/audio?q={q}&minutes=1&fmt=pcm&cached_only=1"
                        f"&surface=other&episode={ep['episode']}")
    assert replay.status_code == 200


def test_the_weekly_audit_is_on_admin(client):  # noqa: F811
    q = "what a chaotic press conference signals about the fight"
    client.get(f"/api/audio?q={q}&minutes=1&fmt=pcm&surface=search")
    assert client.get("/api/admin/script-audit/weekly").status_code == 404
    text = client.get("/api/admin/script-audit/weekly", headers=ADMIN).json()["markdown"]
    assert text.startswith("### Weekly script audit, ")
    assert "| origin | scripts |" in text


def test_a_review_play_is_not_a_listen_and_only_an_admin_may_say_so(client, monkeypatch):  # noqa: F811
    """The sheet's player sends `review=1`: the owner hearing an episode to
    answer for it is not a listen, so it feeds no crowd row and no taste.
    Anyone else's `review=1` is ignored and the play is recorded."""
    import app as appmod

    q = "what a chaotic press conference signals about the fight"
    assert client.get(f"/api/audio?q={q}&minutes=1&fmt=pcm&surface=search").status_code == 200
    ep = client.get("/api/admin/quality/listening", headers=ADMIN).json()["surfaces"][0]["episodes"][0]
    plays = []
    monkeypatch.setattr(appmod, "_remembers", lambda request: True)
    monkeypatch.setattr(appmod, "_listener", lambda request: "listener-1")
    monkeypatch.setattr(appmod.EVENTS, "record", lambda event: plays.append(event))
    url = (f"/api/audio?q={q}&minutes=1&fmt=pcm&cached_only=1&review=1"
           f"&surface=other&episode={ep['episode']}")
    assert client.get(url, headers=ADMIN).status_code == 200
    assert plays == []
    assert client.get(url).status_code == 200
    assert len(plays) == 1


def test_a_malformed_episode_is_refused_not_quietly_kept_as_nothing(client):  # noqa: F811
    r = client.post("/api/admin/quality/listening", headers=ADMIN,
                    json={"episode": "not-an-id", "answers": {"listen_opened": True}})
    assert r.status_code == 422 and "not an episode id" in r.text


def test_the_sheet_player_sends_review():
    import pathlib

    html = pathlib.Path(__file__).resolve().parent.parent.joinpath("admin_ui", "tracker.html").read_text()
    assert "cached_only=1&review=1" in html
