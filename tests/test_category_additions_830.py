"""New nodes added by the owner, add-only (§830).

What these pin:

* the owner's names need only a letter: `bp`, `3m`, `g7`, `s p 500`, `at t`
  can be added; a bare number still cannot; such a node never matches every
  text (it has no indexable word, so it matches none);
* a display name may carry accents and "+" ("Timothée Chalamet", "Disney+");
  a label that spells another phrase is still refused;
* a seed alias shadowed by an owner's node is not a health failure;
* the batch run adds parents before children, labels each, turns a phrase
  the owner folded back into a node, moves and removes nothing, changes
  nothing the second time, and refuses a row whose parent is missing;
* the real batch reads: 336 rows, unique, every path agreeing with itself.
"""
from __future__ import annotations

import csv
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import categories as C  # noqa: E402
import category_additions as A  # noqa: E402
import category_health  # noqa: E402


@pytest.fixture
def store(tmp_path):
    return C.CategoryStore(str(tmp_path / "c.db"))


def _rows(tmp_path, lines):
    path = tmp_path / "batch.csv"
    path.write_text("node,path,parent,depth,display_name\n" + "\n".join(lines) + "\n",
                    encoding="utf-8")
    return A.load(str(path))


def test_owner_names_need_only_a_letter(store):
    store.owner_add("energy", "business")
    store.owner_add("markets", "money")
    for phrase in ("bp", "3m", "g7", "pg e", "at t"):
        assert store.owner_add(phrase, "energy").id == phrase
    assert store.owner_add("S&P 500", "markets").id == "s p 500"
    with pytest.raises(ValueError, match="at least one letter"):
        store.owner_add("5 12", "markets")
    # Nothing grown gains the owner's leniency.
    assert store.mint("xy", parent_id="energy", source=C.SOURCE_SEARCH) is None
    # A node with no indexable word matches nothing - never everything.
    hit = store.match("the S&P 500 fell as BP and 3M reported")
    assert not {"bp", "3m", "s p 500"} & set(hit)
    assert store.match("a story about tennis") == ()


def test_labels_may_carry_accents_and_plus(store):
    store.owner_add("celebrities", "culture")
    store.owner_add("timothee chalamet", "celebrities")
    store.owner_add("disney plus", "culture")
    store.owner_add("rsted", "business")
    assert store.set_label("timothee chalamet", "Timothée Chalamet")
    assert store.set_label("disney plus", "Disney+")
    assert store.set_label("rsted", "Ørsted")
    store.reload()
    assert store.get("disney plus").label == "Disney+"
    assert not store.set_label("disney plus", "Hulu")
    assert not store.set_label("timothee chalamet", "Zendaya")


def test_a_seed_alias_shadowed_by_an_owner_node_is_not_a_failure(store):
    store.owner_add("soccer", "sports")
    store.owner_add("premier league", "soccer")
    store.owner_add("manchester city", "premier league")  # a seed alias
    names = {c["name"]: c for c in category_health.check(store)["checks"]}
    assert "manchester city" not in names["an alias that is also a category"]["found"]
    assert "manchester city" not in store.aliases()


def test_the_batch_adds_only_and_twice_changes_nothing(store, tmp_path):
    store.owner_add("semiconductors", "tech")
    store.owner_add("broadcom", "semiconductors")
    store.owner_remove("broadcom", into="semiconductors")   # folded, stage 3
    store.owner_add("social media", "tech")
    rows = _rows(tmp_path, [
        "ai companies,tech > ai companies,tech,1,AI Companies",
        "openai,tech > ai companies > openai,ai companies,2,OpenAI",
        "broadcom,tech > semiconductors > broadcom,semiconductors,2,Broadcom",
        "x twitter,tech > social media > x twitter,social media,2,X (Twitter)",
        "at t,tech > at t,tech,1,AT&T",
    ])
    before = dict(store.nodes())
    p = A.plan(store, rows)
    assert p["ready"] and p["add"] == 5 and store.nodes() == before   # writes nothing
    assert p["unfolds"] == ["broadcom (was merged semiconductors)"]
    report = A.run(store, rows)
    assert report["added"] == 5 and report["nodes_after"] == report["nodes_before"] + 5
    assert report["labels_refused"] == []
    assert store.get("openai").parent_id == "ai companies"
    assert store.get("openai").depth == 2
    assert store.get("at t").label == "AT&T"
    assert store.get("broadcom").source == C.SOURCE_OWNER
    assert "broadcom" not in store.aliases()
    assert store.owner_decisions()["openai"] == ("added", "ai companies")
    for node_id, node in before.items():       # nothing existing moved
        assert store.get(node_id).parent_id == node.parent_id
    again = A.run(store, rows)
    assert again["added"] == 0 and again["labelled"] == 0
    assert again["nodes_after"] == report["nodes_after"]


def test_a_missing_parent_stops_the_run(store, tmp_path):
    rows = _rows(tmp_path, ["openai,tech > ai companies > openai,ai companies,2,OpenAI"])
    assert not A.plan(store, rows)["ready"]
    with pytest.raises(ValueError, match="not in the tree"):
        A.run(store, rows)
    assert store.get("openai") is None


def test_the_real_batch_reads():
    rows = [r for b in A.BATCHES for r in A.load(os.path.join(A.DATA, b))]
    assert len(rows) == 336
    assert len({r.node for r in rows}) == 336
    seen = set()
    for r in rows:
        parts = r.path.split(" > ")
        assert parts[-1] == r.node and parts[-2] == r.parent
        assert len(parts) - 1 == r.depth
        assert C.normalise(r.node) == r.node
        assert r.node in C.label_spellings(r.label), r
        assert parts[0] in C._facet_slugs()
        seen.add(r.node)
