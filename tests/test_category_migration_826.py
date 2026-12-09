"""The move to the reviewed category tree (§826).

The owner, 2026-12-09: "Once 1 and 2 are done build stage three", and on the
names the reviewed tree uses that the old rules refused ("US politics",
"Formula 1", "Elections", "Music"): change the app's rules rather than the
names.

What these pin:

* the owner's names may hold a short word or a number, and may be one of
  the fixed tags; nothing grown may; a top-level category is still refused;
* such a name matches the words a listener types, in order;
* a display name survives a wipe;
* the migration's preview writes nothing; the run adds, places, folds and
  removes, moves episodes and follows (one follow where two met), loads the
  aliases, holds a guessed name back from being an alias, moves a donor's
  picture, passes its own checks, and changes nothing the second time;
* it refuses while a category has no row in the map;
* the real bundle reads, every row resolves under the eight, and every
  reviewed name can be added.
"""
from __future__ import annotations

import csv
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import categories as C  # noqa: E402
import category_migration as M  # noqa: E402
import thumbnails as th  # noqa: E402
import topics as T  # noqa: E402


@pytest.fixture
def store(tmp_path):
    return C.CategoryStore(str(tmp_path / "c.db"))


# --- the owner's names -------------------------------------------------------

def test_owner_names_may_hold_short_words_numbers_and_tag_names(store):
    store.owner_add("motorsport", "sports")
    assert store.owner_add("Formula 1", "motorsport").id == "formula 1"
    store.owner_add("US politics", "world")
    store.owner_add("elections", "us politics")
    store.owner_add("K-12 schools", "world")
    store.owner_add("music", "culture")
    for phrase in ("formula 1", "us politics", "elections", "k 12 schools", "music"):
        assert store.get(phrase) is not None, phrase
    assert "formula 1" in store.match("who won the Formula 1 race")
    assert "us politics" in store.match("US politics this week")
    assert "k 12 schools" in store.match("K-12 schools funding")
    # In order: "us" and "politics" apart is not the subject.
    assert "us politics" not in store.match("tell us about politics in France")


def test_nothing_grown_may_use_them(store):
    assert store.mint("week 5", parent_id="sports", source="search") is None
    assert store.mint("music", parent_id="culture", source="search") is None
    assert store.mint("st louis", parent_id="sports", source="writer") is None


def test_a_top_level_category_is_still_refused(store):
    with pytest.raises(ValueError):
        store.owner_add("sports", "world")
    with pytest.raises(ValueError):
        store.owner_add("12", "sports")


def test_an_owner_name_takes_over_a_hidden_row(store):
    # A grown phrase holding a never-alone word stays on disk but hidden;
    # the reviewed tree's own node of that name must not fail on its key.
    import category_seed
    word = sorted(category_seed.NEVER_ALONE)[0]
    phrase = f"{word} policy"
    store.mint(phrase, parent_id="world", source="writer")
    assert store.get(phrase) is None
    assert store.owner_add(phrase, "world").id == phrase
    assert store.get(phrase).source == C.SOURCE_OWNER


def test_a_display_name_survives_a_wipe(store):
    store.owner_add("womens health", "health")
    assert store.set_label("womens health", "Women's health")
    assert not store.set_label("womens health", "Men's health")
    store.reload()
    assert store.get("womens health").label == "Women's health"
    store.clear()
    C.apply_owner(store)
    assert store.get("womens health").label == "Women's health"


# --- the migration, on a small bundle ----------------------------------------

def _bundle(path):
    tree = {"version": "t", "categories": [
        {"id": "news-politics", "key": "news politics", "name": "News & Politics",
         "children": [{"id": "news-politics/us-politics", "key": "us politics",
                       "name": "US politics", "children": [
                           {"id": "news-politics/us-politics/elections",
                            "key": "elections", "name": "Elections"}]}]},
        {"id": "world", "key": "world", "name": "World", "children": [
            {"id": "world/europe", "key": "europe", "name": "Europe"}]},
        {"id": "sports", "key": "sports", "name": "Sports", "children": [
            {"id": "sports/motorsport", "key": "motorsport", "name": "Motorsport",
             "children": [{"id": "sports/motorsport/formula-1", "key": "formula 1",
                           "name": "Formula 1"}]}]},
        {"id": "entertainment", "key": "entertainment", "name": "Entertainment",
         "children": [{"id": "entertainment/celebrities", "key": "celebrities",
                       "name": "Celebrities"}]},
    ]}
    with open(os.path.join(path, "categories-tree.json"), "w") as f:
        json.dump(tree, f)
    cols = ["old_node", "action", "id_donor", "new_node", "needs_review"]
    rows = [
        ("american politics", "merge", "yes", "us politics", "no"),
        ("elections", "keep", "no", "elections", "no"),
        ("european union", "merge", "no", "europe", "no"),
        ("formula one", "merge", "yes", "formula 1", "no"),
        ("grand prix racing", "merge", "no", "formula 1", "no"),
        ("celebrity", "merge", "no", "celebrities", "no"),
        ("celebrity gossip", "merge", "no", "celebrities", "no"),
        ("drama", "merge", "no", "entertainment", "yes"),
        ("business business move", "remove", "no", "", "no"),
    ]
    with open(os.path.join(path, "migration-map.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)
    with open(os.path.join(path, "aliases.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["alias", "node_id", "needs_review"])
        w.writerow(["f1", "sports/motorsport/formula-1", "no"])
        w.writerow(["grand prix", "sports/motorsport/formula-1", "no"])
        w.writerow(["the hill", "news-politics/us-politics", "yes"])
    return str(path)


class _Cache:
    def __init__(self, nodes):
        self.nodes = dict(nodes)

    def keys_with_node(self, node, limit=5000):
        return [k for k, n in self.nodes.items() if n == node]

    def set_category_node(self, key, node):
        self.nodes[key] = node
        return True

    def node_counts(self):
        out = {}
        for n in self.nodes.values():
            if n:
                out[n] = out.get(n, 0) + 1
        return out


class _Prefs:
    def __init__(self, rows):
        self.rows = {u: tuple(v) for u, v in rows.items()}

    def all_categories(self):
        return dict(self.rows)

    def set_categories_raw(self, user, cats):
        self.rows[user] = tuple(cats)
        return True


class _Thumbs:
    def __init__(self, have):
        self.have = set(have)

    def rename(self, old, new):
        if old in self.have and new not in self.have:
            self.have = (self.have - {old}) | {new}
            return True
        return False


def _old_tree(store):
    for phrase, parent in (("american politics", "world"), ("elections", "american politics"),
                           ("european union", "world"), ("formula one", "sports"),
                           ("grand prix racing", "formula one"), ("celebrity", "culture"),
                           ("celebrity gossip", "celebrity"), ("drama", "culture"),
                           ("business business move", "business")):
        if phrase == "elections":
            store.owner_add(phrase, parent)
        else:
            store.mint(phrase, parent_id=parent, source="writer")


def test_the_preview_writes_nothing_and_the_run_does_it_once(store, tmp_path):
    path = _bundle(tmp_path)
    _old_tree(store)
    cache = _Cache({"k1": "american politics", "k2": "grand prix racing",
                    "k3": "business business move", "k4": "drama"})
    prefs = _Prefs({"u1": ("celebrity", "celebrity gossip", "sports"),
                    "u2": ("american politics",)})
    thumbs = _Thumbs({"formula one"})
    before = {n: (v.parent_id, v.label) for n, v in store.nodes().items()}

    plan = M.plan(store, cache, prefs, path)
    assert plan["ready"] and plan["unmapped"] == []
    assert plan["held_for_review"] == ["drama"]
    assert {n: (v.parent_id, v.label) for n, v in store.nodes().items()} == before
    assert cache.nodes["k1"] == "american politics" and not M.done(store)

    report = M.run(store, cache, prefs, thumbs, path)
    nodes = store.nodes()
    assert set(nodes) == {"news politics", "us politics", "elections", "europe",
                          "motorsport", "formula 1", "entertainment", "celebrities"}
    assert nodes["news politics"].parent_id == "world"
    assert nodes["europe"].parent_id == "world"          # World's own, under the facet
    assert nodes["entertainment"].parent_id == "culture"
    assert nodes["elections"].parent_id == "us politics"
    assert nodes["us politics"].label == "US politics"
    # Episodes moved; the removed one unfiled; the guessed one moved too.
    assert cache.nodes == {"k1": "us politics", "k2": "formula 1", "k3": "",
                           "k4": "entertainment"}
    # Follows: two that met are one.
    assert prefs.rows["u1"] == ("celebrities", "sports")
    assert prefs.rows["u2"] == ("us politics",)
    assert report["follows_deduplicated"] == 1
    # Old names read as the new; the guessed one does not; nothing grows back.
    assert "formula 1" in store.match("Formula One results")
    assert "formula 1" in store.match("the grand prix this weekend")
    assert store.alias_of("american politics") == "us politics"
    assert store.owner_decisions()["drama"][0] == "removed"
    assert not store.alias_of("the hill")
    assert store.mint("celebrity", parent_id="culture", source="writer") is None
    # The donor's picture has the new name; no new one was painted.
    assert thumbs.have == {"formula 1"} and report["pictures_moved"] == 1
    assert all(not found for found in report["checks"].values()), report["checks"]
    assert M.done(store)

    again = M.run(store, cache, prefs, thumbs, path)
    assert {k: v for k, v in again.items() if k != "checks"} == {
        k: 0 for k in again if k != "checks"}


def test_a_category_with_no_row_stops_the_run(store, tmp_path):
    path = _bundle(tmp_path)
    _old_tree(store)
    store.mint("cricket", parent_id="sports", source="writer")
    assert M.plan(store, path=path)["unmapped"] == ["cricket"]
    with pytest.raises(ValueError, match="cricket"):
        M.run(store, path=path)
    assert store.get("american politics") is not None


# --- the real bundle ---------------------------------------------------------

def test_the_reviewed_bundle_reads_under_the_eight():
    b = M.load()
    facets = set(T.FACETS)
    assert len(b.nodes) == 396        # 392 reviewed, four folded categories
    for key, t in b.nodes.items():
        assert t.parent in facets or t.parent in b.nodes, key
        assert t.depth <= 4, key
        assert C.normalise(t.name.replace("'", "")) == key, key
    assert all(v == "" or v in b.nodes or v in facets for v in b.where.values())


def test_every_reviewed_name_can_be_added(store):
    b = M.load()
    for key in b.order:
        store.owner_add(key, b.nodes[key].parent)
    assert set(store.nodes()) == set(b.nodes)


def test_no_new_picture_is_needed_for_a_renamed_node(tmp_path):
    held = th.ThumbnailStore(str(tmp_path / "t.db"))
    held.put(th.Thumb("formula one", th.STATUS_APPROVED, facet="sports",
                      mime="image/png"), b"x")
    assert held.rename("formula one", "formula 1")
    assert held.get("formula 1") is not None and held.get("formula one") is None
    held.put(th.Thumb("nascar", th.STATUS_APPROVED, facet="sports",
                      mime="image/png"), b"y")
    assert not held.rename("nascar", "formula 1")
