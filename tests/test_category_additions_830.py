"""New nodes added by the owner, add-only (§830).

What these pin:

* the owner's names need only a letter: `bp`, `3m`, `g7`, `s p 500`, `at t`
  can be added; a bare number still cannot; without a display name such a
  node matches no text, with one it matches that name as written only;
* a display name may carry accents and "+" ("Timothée Chalamet", "Disney+");
  a label that spells another phrase is still refused;
* text matching: accents folded, a closing "+" is "plus", a display name the
  tree spells differently ("McDonald's") finds its node, and a name with an
  everyday second reading needs a cue word - each with a headline that must
  match and one that must not;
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
    # Without a display name a node with no indexable word matches nothing -
    # never everything.
    hit = store.match("the S&P 500 fell as BP and 3M reported")
    assert not {"bp", "3m", "s p 500"} & set(hit)
    assert store.match("a story about tennis") == ()
    # With one, its name as written, case and all, as a whole token.
    for node_id, label in (("bp", "BP"), ("3m", "3M"), ("g7", "G7"),
                           ("pg e", "PG&E"), ("at t", "AT&T"), ("s p 500", "S&P 500")):
        assert store.set_label(node_id, label)
    store.reload()
    hit = set(store.match("the S&P 500 fell as BP and 3M reported"))
    assert {"bp", "3m", "s p 500", "energy", "markets"} <= hit
    assert "at t" in store.match("AT&T outage hits millions")
    assert "pg e" in store.match("PG & E settles wildfire claims")
    assert "g7" in store.match("G7 leaders meet")
    assert store.match("BP") == ("bp", "business", "energy")
    for text in ("doctors say high bp is common", "startup raises $3m",
                 "fans at T-Mobile Park", "a BPA-free bottle", "SP 500"):
        assert not {"bp", "3m", "at t", "s p 500"} & set(store.match(text)), text


def test_labels_may_carry_accents_and_plus(store):
    store.owner_add("celebrities", "culture")
    store.owner_add("timothee chalamet", "celebrities")
    store.owner_add("disney plus", "culture")
    store.owner_add("orsted", "business")
    store.owner_add("disney", "business")
    assert store.set_label("timothee chalamet", "Timothée Chalamet")
    assert store.set_label("disney plus", "Disney+")
    assert store.set_label("orsted", "Ørsted")
    assert store.set_label("disney", "Disney")
    assert "disney" in C.label_spellings("Disney+")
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


# --- text matching -----------------------------------------------------------

def test_fold_takes_accents_off_and_reads_plus():
    assert C.fold("Atlético Madrid") == "Atletico Madrid"
    assert C.fold("Ørsted, Æon, Straße, Łódź") == "Orsted, AEon, Strasse, Lodz"
    assert C.fold("Disney+ and Apple TV+") == "Disney plus  and Apple TV plus "
    assert C.fold("up +3% today") == "up +3% today"
    assert C.fold("plain text") == "plain text"
    assert C.normalise("Timothée Chalamet") == "timothee chalamet"
    assert C.normalise("Ørsted") == "orsted"
    assert C.words_of("Atlético") == frozenset({"atletico"})


def test_accents_plus_and_possessives_match(store):
    store.owner_add("soccer", "sports")
    store.owner_add("atletico madrid", "soccer")
    store.owner_add("celebrities", "culture")
    store.owner_add("timothee chalamet", "celebrities")
    store.owner_add("streaming", "culture")
    store.owner_add("disney plus", "streaming")
    store.owner_add("restaurants", "business")
    store.owner_add("mcdonalds", "restaurants")
    store.set_label("mcdonalds", "McDonald's")
    store.reload()
    assert "atletico madrid" in store.match("Atlético Madrid beat Betis")
    assert "atletico madrid" in store.match("Atletico Madrid beat Betis")
    assert "timothee chalamet" in store.match("Timothée Chalamet's new film")
    assert "disney plus" in store.match("Disney+ raises prices")
    assert "disney plus" in store.match("Disney Plus raises prices")
    assert "mcdonalds" in store.match("McDonald's earnings beat")
    assert "mcdonalds" in store.match("McDonalds earnings beat")
    assert store.alias_of("mcdonald s") == "mcdonalds"


def test_a_name_with_two_readings_needs_a_cue(store):
    for phrase, parent in (("retail", "business"), ("target", "retail"),
                           ("energy", "business"), ("shell", "energy"),
                           ("college sports", "sports"), ("conferences", "college sports"),
                           ("sec", "conferences"), ("formula 1", "sports"),
                           ("williams", "formula 1"), ("soccer", "sports"),
                           ("liverpool", "soccer"), ("arsenal", "soccer")):
        store.owner_add(phrase, parent)
    yes = {"Target stores cut prices": "target",
           "Shell profits jump on gas prices": "shell",
           "SEC football media days": "sec",
           "Williams F1 signs a new driver": "williams",
           "Liverpool beat Arsenal": "liverpool",
           "Big Ten and SEC talk realignment": "sec",
           "Target is the latest retail name to cut jobs": "target"}
    for text, node in yes.items():
        assert node in store.match(text), text
    no = {"The Fed's inflation target": "target", "Shell shock on Wall Street": "shell",
          "SEC sues a crypto exchange": "sec", "Serena Williams retires": "williams",
          "Liverpool city council budget": "liverpool"}
    for text, node in no.items():
        assert node not in store.match(text), text
    # The gate is on the phrase match only: the resolver takes a name as said.
    import category_resolve
    assert category_resolve.resolve("Target", store).node == "target"


def test_short_forms_become_other_names_without_taking_over(store, tmp_path):
    store.owner_add("social media", "tech")
    store.owner_add("soccer", "sports")
    store.owner_add("premier league", "soccer")
    store.owner_add("journalism", "business")
    store.owner_add("nyt", "journalism")        # a node: never taken over
    rows = _rows(tmp_path, [
        "x twitter,tech > social media > x twitter,social media,2,X (Twitter)",
        "manchester city,sports > soccer > premier league > manchester city,premier league,3,Manchester City",
        "the new york times,business > journalism > the new york times,journalism,2,The New York Times",
    ])
    assert store.alias_of("man city") == "premier league"     # the seed's
    report = A.run(store, rows)
    assert "twitter -> x twitter" in report["aliases_added"]
    assert "man city -> manchester city" in report["aliases_added"]
    assert store.get("nyt") is not None and store.alias_of("nyt") == ""
    assert "x twitter" in store.match("Twitter bans accounts")
    assert "manchester city" in store.match("Man City win the title")
    assert "the new york times" in store.match("New York Times sues")
    assert A.run(store, rows)["aliases_added"] == []


# --- /admin ------------------------------------------------------------------

def test_admin_previews_then_runs_the_batch(monkeypatch, store, tmp_path):
    import time

    from fastapi.testclient import TestClient

    import app as appmod
    import topics

    store.owner_add("social media", "tech")
    batch = tmp_path / "b.csv"
    batch.write_text("node,path,parent,depth,display_name\n"
                     "x twitter,tech > social media > x twitter,social media,2,X (Twitter)\n",
                     encoding="utf-8")
    monkeypatch.setattr(A, "DATA", str(tmp_path))
    monkeypatch.setattr(A, "BATCHES", ("b.csv",))
    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "sekrit")
    monkeypatch.setattr(topics, "category_tree", lambda: store)
    monkeypatch.setattr(appmod.topics_mod, "category_tree", lambda: store)
    monkeypatch.setattr(appmod, "_ADDITIONS", {"running": False, "report": None, "error": ""})
    client = TestClient(appmod.app)
    auth = {"X-Admin-Token": "sekrit"}
    assert client.get("/api/admin/categories/additions").status_code in (401, 403, 404)
    plan = client.get("/api/admin/categories/additions", headers=auth).json()["plan"]
    assert plan["ready"] and plan["add"] == 1 and store.get("x twitter") is None
    assert client.post("/api/admin/categories/additions", json={"confirm": "yes"},
                       headers=auth).status_code == 422
    assert client.post("/api/admin/categories/additions", json={"confirm": "add"},
                       headers=auth).json() == {"running": True}
    for _ in range(100):
        d = client.get("/api/admin/categories/additions", headers=auth).json()
        if not d["running"]:
            break
        time.sleep(0.05)
    assert d["error"] == "" and d["report"]["added"] == 1
    assert d["report"]["health_blocking"] == {}
    assert store.get("x twitter").label == "X (Twitter)"
    assert d["plan"]["add"] == 0


def test_a_rerun_of_the_reviewed_tree_leaves_the_additions_alone(store):
    """§827's run, after §830's batch: netflix stays a category, its follows
    stay, nothing is folded back."""
    import category_migration as M

    C.apply_seed(store)
    M.run(store)
    rows = [r for b in A.BATCHES for r in A.load(os.path.join(A.DATA, b))]
    A.run(store, rows)
    before = len(store.nodes())
    p = M.plan(store)
    assert p["ready"] and (p["fold"], p["remove"], p["create"], p["move"]) == (0, 0, 0, 0)
    M.run(store)
    assert len(store.nodes()) == before
    assert store.get("netflix").parent_id == "tv streaming"
    assert store.alias_of("netflix") == ""
