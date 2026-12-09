"""Nothing grows the tree on its own; an agent screens, the owner decides (§826).

The owner, 2026-12-09: "the way we add and take away categories is not very
strategic. There's a lot of redundancy, nobody checks the changes (an agent
should do this) ... When a new topic is proposed, the category that it is put
into has to make more sense ... It should also be checked that the category
isn't already there but just worded a little differently or plural versus
nonplural." And: "The agent should screen each one, but after the screening
we should have the final say." And: "I don't want new thumbnails made for
every new node."

What these pin:

* one resolver: key, alias, then the same name as a plural, a UK spelling,
  another order or with a filler word, before anything else; a name with two
  readings is never settled; it never creates a node;
* every reader of a written category uses it, and records the step;
* with growth off nothing is minted - a candidate is noted instead, with its
  evidence, and a story's subject is a story's;
* code calls a reworded duplicate an alias with no model;
* the agent is shown the real tree and must choose an existing parent; what
  it says is held to the rules (an invented parent, too deep, a lone child, a
  person, below the evidence bar all wait);
* the owner's answer is final and their own edit; a refused phrase is never
  proposed again; agreement is counted;
* an upload that adds a reworded duplicate is refused;
* the health checks find duplicates, orphans and depth;
* no first picture is painted for a category that has none.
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
import category_health as H  # noqa: E402
import category_resolve as R  # noqa: E402
import category_screen as S  # noqa: E402
import config  # noqa: E402
import stories  # noqa: E402
import thumbnails as th  # noqa: E402
import topics as T  # noqa: E402


@pytest.fixture
def tree():
    t = T.category_tree()
    C.apply_seed(t)
    t.reload()
    return t


def _settings(monkeypatch, **kw):
    monkeypatch.setattr(config, "settings",
                        dataclasses.replace(config.settings, **kw))


def _owner_node(tree, phrase, parent):
    tree.owner_add(phrase, parent)
    return tree.get(phrase)


# --- the resolver ------------------------------------------------------------

def test_the_spelling_and_key_rules():
    assert R.key_of("Women's health") == "womens health"
    assert R.key_of("Labour Market") == "labor market"
    assert R.singular("movies") == R.singular("movie")
    assert R.singular("celebrities") == R.singular("celebrity")
    assert R.singular("news") == "news" and R.singular("physics") == "physics"


def test_variant_keys_meet_for_the_same_subject():
    assert R.is_variant("police investigation", "police investigations")
    assert R.is_variant("energy crude oil", "crude oil energy")
    assert R.is_variant("labour market", "labor market")
    assert R.is_variant("brexit and relations", "brexit relations")
    assert not R.is_variant("automotive industry", "automotive")
    assert R.is_variant("automotive industry", "automotive", loose=True)
    assert not R.is_variant("police", "policy", loose=True)


def test_the_resolver_finds_the_node_by_its_steps(tree):
    _owner_node(tree, "police investigation", "world")
    assert R.resolve("police investigation", tree) == R.Resolution(
        "police investigation", R.KEY)
    found = R.resolve("Police Investigations", tree)
    assert (found.node, found.step) == ("police investigation", R.VARIANT)
    assert R.resolve("Celebrities", tree).node == "celebrity"
    assert R.resolve("sport", tree) == R.Resolution("sports", R.KEY)


def test_a_loose_match_needs_a_single_node(tree):
    # The seed holds both "local news" and "local business": "local" plus a
    # filler word is two subjects, so neither is chosen loosely.
    assert R.resolve("local", tree).node == ""
    assert R.resolve("automotive", tree).node == "automotive industry"


def test_a_name_with_two_readings_is_never_settled(tree):
    found = R.resolve("giants", tree)
    assert found.node == "" and found.step == R.AMBIGUOUS
    assert len(found.readings) == 2


def test_the_resolver_never_creates_a_node(tree):
    before = set(tree.nodes())
    for word in ("curling leagues", "police investigations", "giants", ""):
        R.resolve(word, tree, near=False)
    assert set(tree.nodes()) == before


def test_every_reader_uses_it_and_says_which_step(tree, monkeypatch):
    _owner_node(tree, "police investigation", "world")
    assert stories.resolve_category("Police Investigations") == "police investigation"
    assert stories.resolve_category_step("police investigations") == (
        "police investigation", R.VARIANT)
    _settings(monkeypatch, categories_resolver=False)
    assert stories.resolve_category_step("police investigations")[1] != R.VARIANT


def test_the_audit_records_the_step(tree):
    import category_audit

    _owner_node(tree, "police investigation", "world")
    row = category_audit.note("a question", "police investigations")
    assert row["writer"] == "police investigation"
    assert row["writer_step"] == R.VARIANT


# --- nothing grows ------------------------------------------------------------

TEXTS = [(f"u{i}", f"curling leagues news {i % 2}") for i in range(4)]


def test_with_growth_off_a_candidate_is_noted_and_nothing_minted(tree):
    before = set(tree.nodes())
    minted = C.promote(tree, TEXTS, always=["sumo wrestling"],
                       written=[("rock tumbling", "culture")], grow=False,
                       evidence={"rock tumbling": (3, ("k1", "k2"))})
    assert minted == [] and set(tree.nodes()) == before
    got = {c["id"]: c for c in tree.candidates()}
    assert got["curling leagues"]["people"] == 4
    assert got["curling leagues"]["sources"] == C.SOURCE_SEARCH
    assert got["sumo wrestling"]["sources"] == C.SOURCE_STORY
    assert got["rock tumbling"]["sources"] == C.SOURCE_WRITER
    assert got["rock tumbling"]["episodes"] == 3
    assert got["rock tumbling"]["keys"] == "k1,k2"


def test_a_story_subject_minted_with_growth_on_is_a_storys(tree):
    node = C.promote(tree, [], always=["sumo wrestling"])[0]
    assert node.source == C.SOURCE_STORY


def test_the_sweep_mints_nothing_by_default(tree):
    result = asyncio.run(C.sweep(tree, TEXTS, always=["sumo wrestling"]))
    assert result["minted"] == 0 and tree.get("sumo wrestling") is None
    assert result["candidates"] >= 2


def test_a_wipe_empties_the_candidates(tree):
    C.promote(tree, TEXTS, grow=False)
    tree.clear()
    assert tree.candidates() == []


# --- the screen ---------------------------------------------------------------

def _note(tree, phrase, source=C.SOURCE_WRITER, **kw):
    assert tree.candidate_note(phrase, source, **kw)


def _screener(*rows):
    asked = []

    async def screener(prompt):
        asked.append(prompt)
        return [dict(r) for r in rows]
    screener.asked = asked
    return screener


def _row(candidate, verdict, target="", name="", kind="topic", runner_up=""):
    return {"candidate": candidate, "verdict": verdict, "target": target,
            "runner_up": runner_up, "name": name, "kind": kind,
            "why": "because"}


def _run(tree, screener, **kw):
    return asyncio.run(S.run(tree, screener=screener, **kw))


def test_code_calls_a_reworded_duplicate_an_alias_without_a_model(tree):
    _owner_node(tree, "police investigation", "world")
    _note(tree, "police investigations")
    screener = _screener()
    said = _run(tree, screener)
    assert said["code"] == 1 and said["alias"] == 1 and screener.asked == []
    c = tree.candidate("police investigations")
    assert (c["proposal"], c["target"], c["judge"]) == (
        S.ALIAS, "police investigation", S.BY_CODE)


def test_a_subject_never_offered_alone_is_not_a_topic(tree):
    _note(tree, "child abuse investigations")
    _run(tree, _screener())
    assert tree.candidate("child abuse investigations")["proposal"] == S.NOT_TOPIC


def test_the_agent_is_shown_the_real_tree(tree):
    _note(tree, "curling leagues", facet="sports", episodes=1)
    screener = _screener(_row("curling leagues", S.WAIT))
    _run(tree, screener)
    prompt = screener.asked[0]
    # The whole sports branch, indented - not just the eight names.
    assert "<tree>" in prompt and "\n  " in prompt
    sports_kid = next(n.id for n in tree.nodes().values() if n.parent_id == "sports")
    assert sports_kid in prompt
    assert "curling leagues" in prompt and "below the bar" in prompt


def test_a_new_category_needs_an_existing_parent_and_the_bar(tree, monkeypatch):
    _settings(monkeypatch, candidate_min_episodes=2, candidate_min_people=0)
    _note(tree, "curling leagues", episodes=5)
    _note(tree, "rock tumbling", episodes=5)
    _note(tree, "sumo wrestling", episodes=1)
    _run(tree, _screener(
        _row("curling leagues", S.ADD, "sports", "Curling leagues"),
        _row("rock tumbling", S.ADD, "hobbies and crafts nobody wrote"),
        _row("sumo wrestling", S.ADD, "sports", "Sumo")))
    assert tree.candidate("curling leagues")["proposal"] == S.ADD
    assert tree.candidate("curling leagues")["target"] == "sports"
    assert tree.candidate("rock tumbling")["proposal"] == S.WAIT
    assert "no existing parent" in tree.candidate("rock tumbling")["findings"]
    assert tree.candidate("sumo wrestling")["proposal"] == S.WAIT
    assert "below the bar" in tree.candidate("sumo wrestling")["findings"]
    # Screening changes nothing in the tree.
    assert tree.get("curling leagues") is None


def test_the_rules_hold_the_agent(tree, monkeypatch):
    _settings(monkeypatch, candidate_min_episodes=0, candidate_min_people=0,
              categories_max_depth=1)
    leaf = next(n.id for n in tree.nodes().values()
                if n.depth == 1 and not any(m.parent_id == n.id
                                            for m in tree.nodes().values()))
    _note(tree, "too deep thing")
    _note(tree, "lone child thing")
    _note(tree, "famous person")
    _note(tree, "police inquiries")
    _owner_node(tree, "police inquiry", "world")
    _run(tree, _screener(
        _row("too deep thing", S.ADD, leaf),
        _row("lone child thing", S.ADD, leaf),
        _row("famous person", S.ADD, "world", kind="person"),
    ))
    assert "levels down" in tree.candidate("too deep thing")["findings"]
    assert "only category under" in tree.candidate("lone child thing")["findings"]
    assert tree.candidate("famous person")["proposal"] == S.WAIT
    # The reworded one never reached the agent.
    assert tree.candidate("police inquiries")["judge"] == S.BY_CODE


def test_a_proposed_name_already_in_the_tree_is_an_alias(tree, monkeypatch):
    _settings(monkeypatch, candidate_min_episodes=0, candidate_min_people=0)
    _note(tree, "famous movies")
    _run(tree, _screener(_row("famous movies", S.ADD, "culture", "Celebrities")))
    c = tree.candidate("famous movies")
    assert (c["proposal"], c["target"]) == (S.ALIAS, "celebrity")


def test_an_alias_into_nothing_waits(tree):
    _note(tree, "rock tumbling")
    _run(tree, _screener(_row("rock tumbling", S.ALIAS, "no such thing")))
    assert tree.candidate("rock tumbling")["proposal"] == S.WAIT


def test_a_failed_call_screens_nothing(tree, monkeypatch):
    _note(tree, "rock tumbling")

    async def broken(prompt):
        return None
    said = asyncio.run(S.run(tree, screener=broken))
    assert said.get("failed") and not tree.candidate("rock tumbling")["screened_at"]


def test_with_no_agent_code_lists_it_for_the_owner(tree):
    _note(tree, "rock tumbling")
    asyncio.run(S.run(tree))  # no key in the suite
    c = tree.candidate("rock tumbling")
    assert c["proposal"] == S.WAIT and c["judge"] == S.BY_NONE
    # §829: unscreened by the agent is not something to add - counted, folded.
    q = S.queue(tree)
    assert q["candidates"] == [] and q["screened_out"]["no_agent"] == 1


def test_once_there_is_an_agent_it_screens_what_code_listed(tree):
    _note(tree, "rock tumbling")
    asyncio.run(S.run(tree))  # no agent
    screener = _screener(_row("rock tumbling", S.WAIT))
    _run(tree, screener)
    assert screener.asked and tree.candidate("rock tumbling")["judge"] == S.BY_AGENT


def test_a_candidate_that_is_now_in_the_tree_leaves_the_queue(tree):
    _note(tree, "rock tumbling")
    asyncio.run(S.run(tree))
    tree.owner_add("rock tumbling", "culture")
    assert S.queue(tree)["candidates"] == [] and S.report(tree)["open"] == 0
    asyncio.run(S.run(tree))
    assert tree.candidate("rock tumbling") is None


def test_the_queue_answers_with_no_tree():
    stub = C.EmptyTree()
    assert S.queue(stub)["candidates"] == []
    with pytest.raises(ValueError):
        S.decide(stub, "rock tumbling", "reject")


def test_with_growth_off_the_sweep_prunes_nothing(tree, monkeypatch):
    tree.mint("rock tumbling", parent_id="culture", source=C.SOURCE_WRITER, at=1.0)
    result = asyncio.run(C.sweep(tree, TEXTS, now=10 ** 10))
    assert result["pruned"] == 0 and tree.get("rock tumbling") is not None


# --- the owner's final say ------------------------------------------------------

def test_the_owner_adds_under_the_parent_and_the_phrase_reads_as_it(tree, monkeypatch):
    _settings(monkeypatch, candidate_min_episodes=0, candidate_min_people=0)
    _note(tree, "curling league")
    _run(tree, _screener(_row("curling league", S.ADD, "sports", "Curling")))
    S.decide(tree, "curling league", "add")
    assert tree.get("curling").parent_id == "sports"
    assert tree.alias_of("curling league") == "curling"
    report = S.report(tree)
    assert report["owner_decided"] == 1 and report["owner_agreed"] == 1


def test_the_owner_can_overrule_the_target(tree):
    _owner_node(tree, "police investigation", "world")
    _note(tree, "police investigations")
    _run(tree, _screener())
    S.decide(tree, "police investigations", "alias", target="celebrity")
    assert tree.alias_of("police investigations") == "celebrity"
    assert S.report(tree)["owner_agreed"] == 0


def test_a_refused_phrase_is_never_proposed_again(tree):
    _note(tree, "rock tumbling")
    _run(tree, _screener(_row("rock tumbling", S.NOT_TOPIC)))
    S.decide(tree, "rock tumbling", "reject")
    assert not tree.candidate_note("rock tumbling", C.SOURCE_WRITER)
    assert tree.mint("rock tumbling", parent_id="culture",
                     source=C.SOURCE_WRITER) is None


def test_adding_a_duplicate_is_refused(tree):
    _owner_node(tree, "police investigation", "world")
    _note(tree, "cop probes")
    with pytest.raises(ValueError, match="already in the tree"):
        S.decide(tree, "cop probes", "add", target="world",
                 name="Police investigations")


# --- the owner's own uploads ----------------------------------------------------

def test_an_upload_that_adds_a_reworded_duplicate_is_refused(tree):
    import category_review

    _owner_node(tree, "police investigation", "world")
    got = category_review.read_upload(
        "action,node,target\nadd,police investigations,world\n"
        "add,curling leagues,sports\n", tree)
    assert [p["node"] for p in got["proposals"]] == ["curling leagues"]
    assert "same subject" in got["refused"][0]["why"]


def test_renaming_to_a_respelling_of_itself_is_allowed(tree):
    import category_review

    _owner_node(tree, "theatre workshops", "culture")
    got = category_review.read_upload(
        "action,node,target\nrename,theatre workshops,theater workshops\n", tree)
    assert got["refused"] == [] and got["proposals"][0]["target"] == "theater workshops"


# --- health ------------------------------------------------------------------

def test_the_seed_passes_the_blocking_checks_but_the_migrations_two(tree):
    report = H.check(tree, counts={})
    failing = {c["name"]: c["found"] for c in report["checks"]
               if c["blocking"] and not c["ok"]}
    # The seed still holds two subjects the rules never offer alone; the
    # migration (docs/fam-categories-handoff/) removes them.
    assert failing == {"a subject never offered on its own is a category":
                       ["eating disorders", "sexual abuse"]}


def test_health_finds_a_duplicate_and_an_orphan(tree):
    tree.mint("police investigation", parent_id="world", source=C.SOURCE_WRITER)
    tree.mint("police investigations", parent_id="world", source=C.SOURCE_WRITER)
    tree._conn().execute("UPDATE categories SET parent_id = 'gone' WHERE id = ?",
                         ("police investigation",))
    tree.reload()
    names = {c["name"]: c for c in H.check(tree)["checks"]}
    assert names["two names for one subject (plural, spelling, word order)"]["count"] == 1
    assert names["a category whose parent is missing"]["found"] == ["police investigation"]


# --- pictures --------------------------------------------------------------------

def test_no_first_picture_for_a_category_that_has_none(tree, monkeypatch):
    _owner_node(tree, "curling", "sports")
    assert "curling" not in th.wanted(tree, th.store())
    assert "curling" in th.wanted(tree, th.store(), only=["curling"])
    _settings(monkeypatch, thumbnails_new_nodes=True)
    assert "curling" in th.wanted(tree, th.store())


# --- the admin's side -------------------------------------------------------------

ADMIN = {"X-Admin-Token": "sekrit"}


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    import app as appmod

    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "sekrit")
    return TestClient(appmod.app)


def test_the_candidates_are_for_admins_only(client):
    assert client.get("/api/admin/categories/candidates").status_code in (401, 403, 404)
    assert client.get("/api/admin/categories/health").status_code in (401, 403, 404)
    assert client.post("/api/admin/categories/candidates", json={
        "phrase": "x", "action": "reject"}).status_code in (401, 403, 404)


def test_the_admin_decides_from_the_page(client, tree):
    _owner_node(tree, "police investigation", "world")
    _note(tree, "police investigations")
    assert client.post("/api/admin/categories/candidates/run",
                       headers=ADMIN).status_code == 200
    body = client.get("/api/admin/categories/candidates", headers=ADMIN).json()
    # §829: a variant code found already reads as its node - not for the owner.
    assert body["candidates"] == [] and body["screened_out"]["aliases"] == []
    said = client.post("/api/admin/categories/candidates", headers=ADMIN, json={
        "phrase": "police investigations", "action": "alias",
        "target": "police investigation"})
    assert said.status_code == 200
    assert tree.alias_of("police investigations") == "police investigation"
    assert client.post("/api/admin/categories/candidates", headers=ADMIN, json={
        "phrase": "never noted", "action": "reject"}).status_code == 422
    health = client.get("/api/admin/categories/health", headers=ADMIN).json()
    assert "checks" in health


def test_the_page_draws_the_candidates():
    page = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "admin_ui", "tracker.html"),
        encoding="utf-8").read()
    assert 'id="candQueue"' in page and "/api/admin/categories/candidates" in page
    assert "/api/admin/categories/health" in page


def test_only_what_makes_sense_to_add_reaches_the_owner(tree, monkeypatch):
    """§829, the owner 2026-12-09: "These should be screened and should only
    show up if they actually make sense to add to the tree." The queue holds
    only new categories the agent placed that cleared every check; other
    names, not-topics and thin evidence are counted and folded away."""
    _settings(monkeypatch, candidate_min_episodes=2, candidate_min_people=1)
    _owner_node(tree, "police investigation", "world")
    _note(tree, "curling leagues", episodes=3, people=2)
    _note(tree, "thin subject", episodes=1, people=0)
    _note(tree, "steel mills", episodes=3, people=2)
    _note(tree, "some words", episodes=3, people=2)
    _note(tree, "police investigations")
    _run(tree, _screener(
        _row("curling leagues", S.ADD, "sports", "Curling leagues"),
        _row("thin subject", S.ADD, "sports", "Thin subject"),
        _row("steel mills", S.ALIAS, "police investigation"),
        _row("some words", S.NOT_TOPIC)), limit=10)
    q = S.queue(tree, titles={"curling leagues": ["a", "b", "c", "d"]})
    assert [r["id"] for r in q["candidates"]] == ["curling leagues"]
    assert q["candidates"][0]["titles"] == ["a", "b", "c"]
    out = q["screened_out"]
    # The agent's other name is a choice left to the owner; code's variant
    # already reads as its node and is not listed.
    assert [r["id"] for r in out["aliases"]] == ["steel mills"]
    assert out["not_topic"] == 1 and out["waiting"] == 1
    assert out["already_named"] == 1  # code's variant: counted, not listed


def test_an_add_whose_evidence_aged_out_waits(tree, monkeypatch):
    _settings(monkeypatch, candidate_min_episodes=2, candidate_min_people=1)
    _note(tree, "curling leagues", episodes=3, people=2)
    _run(tree, _screener(_row("curling leagues", S.ADD, "sports", "Curling")))
    assert [r["id"] for r in S.queue(tree)["candidates"]] == ["curling leagues"]
    _settings(monkeypatch, candidate_min_episodes=50, candidate_min_people=1)
    q = S.queue(tree)
    assert q["candidates"] == [] and q["screened_out"]["waiting"] == 1


def test_the_page_shows_only_cards_worth_adding():
    page = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "admin_ui", "tracker.html"),
        encoding="utf-8").read()
    assert 'id="candOut"' in page and "function candCard" in page
    assert "Nothing worth adding right now." in page
