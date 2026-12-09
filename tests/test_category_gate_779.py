"""The category gate (PROBLEMS.md §779, the owner 12.4).

"A way to double check or audit a new category creation to make sure it is
actually a necessary category, and not a word that happened to popup in
multiple searches." What these pin:

* a grown node minted since the gate existed is held - not painted - until
  something keeps it, and only while the auditor can be asked;
* a node that was already live is never held for want of a verdict;
* code calls a plural or reordered duplicate a merge with no model;
* the auditor's verdicts are recorded and change nothing in the tree;
* a merge into something the tree does not hold is unsure, never guessed;
* the owner's answer is their own edit, and agreement is counted;
* the seed and the owner's nodes are never judged.
"""
from __future__ import annotations

import asyncio
import dataclasses
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import categories as C  # noqa: E402
import category_gate as G  # noqa: E402
import config  # noqa: E402
import thumbnails as th  # noqa: E402
import topics as T  # noqa: E402


@pytest.fixture
def tree():
    t = T.category_tree()
    C.apply_seed(t)
    t.reload()
    return t


def _grow(tree, phrase, parent="sports", source=C.SOURCE_WRITER, at=None):
    node = tree.mint(phrase, parent_id=parent, source=source,
                     at=at or time.time() + 5)
    assert node is not None, phrase
    return node


def _old(tree, phrase, parent="sports", source=C.SOURCE_WRITER):
    """A node that was live before the gate existed."""
    return _grow(tree, phrase, parent, source, at=tree.gate_epoch() - 86400)


def _auditor(*rows):
    asked = []

    async def auditor(prompt):
        asked.append(prompt)
        return [dict(r) for r in rows]
    auditor.asked = asked
    return auditor


def _run(tree, auditor, **kw):
    return asyncio.run(G.run(tree, auditor=auditor, **kw))


def test_a_new_grown_node_is_held_until_kept(tree):
    _grow(tree, "curling leagues")
    assert "curling leagues" in G.held(tree, is_ready=True)
    said = _run(tree, _auditor({"subject": "curling leagues", "verdict": "keep",
                                "into": "", "reason": "a sport's leagues"}))
    assert said["keep"] == 1
    assert "curling leagues" not in G.held(tree, is_ready=True)


def test_no_key_holds_nothing_unjudged(tree):
    _grow(tree, "curling leagues")
    assert G.held(tree, is_ready=False) == frozenset()
    assert not G.ready()                      # the suite has no key
    assert "curling leagues" not in G.held(tree)


def test_a_node_already_live_is_not_held_for_want_of_a_verdict(tree):
    _old(tree, "curling leagues")
    assert "curling leagues" not in G.held(tree, is_ready=True)
    # ... but it is audited, and a verdict against it holds it.
    _run(tree, _auditor({"subject": "curling leagues", "verdict": "reject",
                         "into": "", "reason": "not a subject"}))
    assert "curling leagues" in G.held(tree, is_ready=False)
    assert tree.get("curling leagues") is not None   # nothing was removed


def test_the_seed_and_the_owners_nodes_are_never_judged(tree):
    tree.owner_add("pickleball tour", "sports")
    _grow(tree, "curling leagues")
    names = [n.id for n in G.candidates(tree, 10_000)]
    assert "curling leagues" in names
    assert "pickleball tour" not in names
    assert "football" not in names               # seeded
    assert not any(tree.get(n).source in G.EXEMPT_SOURCES for n in names)


def test_code_calls_a_plural_a_duplicate_without_a_model(tree):
    _grow(tree, "footballs")
    auditor = _auditor()
    said = _run(tree, auditor)
    assert said["code"] == 1 and said["asked"] == 0 and not auditor.asked
    assert tree.gate()["footballs"] == ("merge", "football")
    assert "same words as 'football'" in G.findings(tree, tree.get("footballs"))


def test_new_nodes_are_judged_before_the_old_tree(tree):
    _old(tree, "ice dance scoring")
    _grow(tree, "curling leagues")
    assert [n.id for n in G.candidates(tree, 1)] == ["curling leagues"]


def test_the_auditor_sees_place_siblings_and_titles(tree):
    node = _grow(tree, "curling leagues")
    line = G.candidate_line(tree, node, {
        "counts": {"curling leagues": 2},
        "titles": {"curling leagues": ["The Brier's new format"]}})
    assert line.startswith("curling leagues | path: sports > curling leagues")
    assert "kept episodes: 2" in line and "The Brier's new format" in line
    assert "football" in line                    # a sibling under sports


def test_a_reply_about_something_not_asked_is_ignored(tree):
    _grow(tree, "curling leagues")
    _old(tree, "ice dance scoring")
    said = _run(tree, _auditor(
        {"subject": "football", "verdict": "reject", "into": "", "reason": "x"},
        {"subject": "curling leagues", "verdict": "delete", "into": "", "reason": "x"},
    ), limit=1)
    assert said["reject"] == 0 and "football" not in tree.gate()
    assert "curling leagues" not in tree.gate()  # judged again next sweep


def test_a_merge_into_nothing_is_unsure(tree):
    _grow(tree, "curling leagues")
    _run(tree, _auditor({"subject": "curling leagues", "verdict": "merge",
                         "into": "winter games stuff", "reason": "same"}))
    assert tree.gate()["curling leagues"][0] == "unsure"


def test_a_failed_call_judges_nothing(tree):
    _grow(tree, "curling leagues")

    async def silent(prompt):
        return None
    said = _run(tree, silent)
    assert said.get("failed") and "curling leagues" not in tree.gate()


def test_what_is_not_kept_waits_for_the_owner_and_their_answer_is_counted(tree):
    _grow(tree, "curling leagues")
    _grow(tree, "soccer transfers", parent="football")
    _grow(tree, "locker room talk")
    _run(tree, _auditor(
        {"subject": "curling leagues", "verdict": "reject", "into": "", "reason": "thin"},
        {"subject": "soccer transfers", "verdict": "merge",
         "into": "transfer window", "reason": "same subject"},
        {"subject": "locker room talk", "verdict": "reject", "into": "",
         "reason": "an everyday phrase"}))
    waiting = {r["node"]: r for r in G.queue(tree)["waiting"]}
    assert set(waiting) == {"curling leagues", "soccer transfers", "locker room talk"}
    assert waiting["soccer transfers"]["target"] == "transfer window"

    G.decide(tree, "curling leagues", "keep")          # overruled
    G.decide(tree, "soccer transfers", "merge")        # agreed
    G.decide(tree, "locker room talk", "remove")           # agreed
    assert tree.get("curling leagues") is not None
    assert "curling leagues" not in G.held(tree, is_ready=True)
    assert tree.get("soccer transfers") is None and tree.get("locker room talk") is None
    # The owner's edit: the merged phrase reads as its target, the removed
    # one never grows back.
    assert tree.owner_decisions()["soccer transfers"] == ("merged", "transfer window")
    assert tree.mint("locker room talk", parent_id="sports",
                     source=C.SOURCE_WRITER) is None
    report = G.report(tree)
    assert report["owner_decided"] == 3 and report["owner_agreed"] == 2
    assert not G.queue(tree)["waiting"]


def test_the_owner_can_remove_what_the_auditor_kept(tree):
    _grow(tree, "curling leagues")
    _run(tree, _auditor({"subject": "curling leagues", "verdict": "keep",
                         "into": "", "reason": "a subject"}))
    assert [r["node"] for r in G.queue(tree)["kept"]] == ["curling leagues"]
    G.decide(tree, "curling leagues", "remove")
    assert tree.get("curling leagues") is None
    report = G.report(tree)
    assert report["owner_decided"] == 1 and report["owner_agreed"] == 0


def test_a_held_node_is_not_painted(tree, monkeypatch):
    # First pictures are behind THUMBNAILS_NEW_NODES=1 since §815.
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, thumbnails_new_nodes=True))
    _grow(tree, "curling leagues")
    monkeypatch.setattr(G, "ready", lambda: True)
    assert "curling leagues" not in th.wanted(tree, th.store())
    # Naming it paints it whatever the gate says.
    assert "curling leagues" in th.wanted(tree, th.store(),
                                          only=["curling leagues"])
    G.decide(tree, "curling leagues", "keep")
    assert "curling leagues" in th.wanted(tree, th.store())


def test_off_judges_nothing(tree, monkeypatch):
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, categories_gate=False))
    _grow(tree, "curling leagues")
    assert _run(tree, _auditor()).get("off")


def test_a_wipe_empties_the_verdicts_and_keeps_the_epoch(tree):
    _grow(tree, "curling leagues")
    G.decide(tree, "curling leagues", "keep")
    epoch = tree.gate_epoch()
    tree.clear()
    assert tree.gate() == {} and tree.gate_epoch() == epoch


# --- the admin's side -------------------------------------------------------

ADMIN = {"X-Admin-Token": "sekrit"}


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    import app as appmod

    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "sekrit")
    return TestClient(appmod.app)


def test_the_queue_is_for_admins_only(client):
    assert client.get("/api/admin/categories/gate").status_code in (401, 403, 404)
    assert client.post("/api/admin/categories/gate", json={
        "node": "football", "action": "remove"}).status_code in (401, 403, 404)


def test_the_admin_answers_from_the_page(client, tree):
    _grow(tree, "curling leagues")
    _run(tree, _auditor({"subject": "curling leagues", "verdict": "reject",
                         "into": "", "reason": "thin"}))
    body = client.get("/api/admin/categories/gate", headers=ADMIN).json()
    assert [r["node"] for r in body["waiting"]] == ["curling leagues"]
    assert body["report"]["ready"] is False
    said = client.post("/api/admin/categories/gate", headers=ADMIN, json={
        "node": "curling leagues", "action": "remove"})
    assert said.status_code == 200 and tree.get("curling leagues") is None
    assert client.post("/api/admin/categories/gate", headers=ADMIN, json={
        "node": "curling leagues", "action": "keep"}).status_code == 422
    # With no key the run says so rather than pretending to check.
    assert client.post("/api/admin/categories/gate/run",
                       headers=ADMIN).status_code == 409


def test_the_page_draws_the_queue():
    page = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "admin_ui", "tracker.html"),
        encoding="utf-8").read()
    assert 'id="gateQueue"' in page and "/api/admin/categories/gate" in page


def test_only_the_writers_titles_are_evidence(tmp_path):
    import cache as cache_mod

    for c in (cache_mod.MemoryScriptCache(),
              cache_mod.SqliteScriptCache(os.path.join(tmp_path, "s.db"))):
        c.put("a", ["One."], 3600, "what a listener typed", category_node="nba")
        assert c.node_titles(written_only=True) == {}
        assert c.node_titles() == {"nba": ["what a listener typed"]}
