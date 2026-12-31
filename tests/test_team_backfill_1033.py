"""§1033: the episodes kept before the team checks are put through them."""
import json

import pytest

import cache as cache_mod
import categories as C
import category_tag
import team_backfill as B
import team_registry
import team_resolver as T
import thumbnails
import topics

CAL = "Cal QB Plans Transfer Portal Entry"
PAINTED = ("chicago bears", "sports", "nfl", "college sports", "texas rangers",
           "new york rangers", "philadelphia eagles", "arizona cardinals")


@pytest.fixture(autouse=True)
def world(monkeypatch):
    t = topics.category_tree()
    C.apply_seed(t)
    for full, parent in (("chicago bears", "nfl"), ("cal golden bears", "college sports")):
        if t.get(full) is None:
            t.owner_add(full, parent, "test")
    t.reload()
    category_tag.reset()

    def fail(*a, **k):
        raise AssertionError(a)          # a swallowed error is a failed test
    monkeypatch.setattr(B.log, "exception", fail)

    # The real picture rule is `thumbnails`' own test: here, the nearest
    # painted category above the one the episode is filed under, and the
    # Chicago Bears for "Bears" when it is filed nowhere, as it was.
    def pick(text, key="", category="", tags=None):
        for up in (category, *(t.ancestors(category) if category else ())):
            if up in PAINTED:
                return {"node": up}
        return {"node": "chicago bears"} if "Bears" in text else None
    monkeypatch.setattr(thumbnails, "pick_for_player", pick)
    return t


@pytest.fixture(params=["memory", "sqlite"])
def cache(request, tmp_path):
    return (cache_mod.MemoryScriptCache() if request.param == "memory"
            else cache_mod.SqliteScriptCache(str(tmp_path / "s.db")))


def key(n) -> str:
    return f"{n:064x}"


def keep(cache, n, query, node, *lines, title="", sources="", origin="search", words=""):
    cache.put(key(n), list(lines), 3600, query, "", 2, "", sources, "", title,
              origin=origin, category=words, category_node=node)
    return key(n)


def the(proposal, do):
    return [c for c in proposal["changes"] if c["do"] == do]


def approved(cache, tmp_path, **kw):
    proposal = B.propose(cache)
    path = tmp_path / "list.json"
    return B.apply(cache, path, B.write_report(proposal, path), **kw), proposal


# -- what is wrong with one ----------------------------------------------------
def test_the_incident_is_moved_to_its_own_team(cache):
    keep(cache, 1, CAL, "chicago bears", "Cal's quarterback is leaving.",
         "The Golden Bears start over.", title="Bears QB Plans Exit")
    (c,) = B.propose(cache)["changes"]
    assert (c["do"], c["now"], c["to"]) == ("refile", "chicago bears", "cal golden bears")
    assert (c["picture"], c["picture_after"]) == ("chicago bears", "college sports")
    assert c["means"] == "California Golden Bears"


@pytest.mark.parametrize("query,lines,do", [
    (CAL, ("The Chicago Bears lost their passer.", "The Bears need one."), "retire"),
    # The question rules Chicago out, and the script is about nobody else.
    ("Bears QB enters transfer portal", ("The Chicago Bears passer is leaving.",
                                         "It is a football move."), "retire"),
    (CAL, ("Cal lost him.", "He was on the practice squad."), "retire"),
    # Naming another team is not being about it.
    (CAL, ("Cal lost him.", "The Chicago Bears want him."), "refile"),
])
def test_a_script_about_another_team_is_retired(cache, query, lines, do):
    keep(cache, 1, query, "chicago bears", *lines)
    (c,) = B.propose(cache)["changes"]
    assert c["do"] == do, c


def test_an_open_name_takes_the_team_its_script_says(cache):
    """The listener hears Chicago, so Chicago's picture is the right one."""
    keep(cache, 1, "Bears win", "chicago bears", "The Chicago Bears won an NFL game.",
         "The Bears are nine and three.")
    keep(cache, 2, "Bears hold on", "chicago bears", "The Bears won the football game.",
         "They scored late.")
    by = {c["query"]: c for c in B.propose(cache)["changes"]}
    assert by["Bears win"]["do"] == "record"
    assert json.loads(by["Bears win"]["teams"])[0]["method"] == "script"
    assert (by["Bears hold on"]["do"], by["Bears hold on"]["to"]) == ("refile", "sports")


def test_its_articles_settle_it_before_its_script(cache):
    items = [{"label": h, "kind": "article", "title": f"Chicago Bears {w}", "url": f"https://{h}/a"}
             for h, w in (("a.com", "beat the Packers"), ("b.com", "win at home"))]
    keep(cache, 1, "Bears win", "chicago bears", "The Bears won the football game.",
         sources=json.dumps({"items": items}))
    (c,) = B.propose(cache)["changes"]
    assert c["do"] == "record" and json.loads(c["teams"])[0]["method"] == "headlines"


def test_what_names_no_shared_team_is_passed_over(cache):
    keep(cache, 1, "how do tides work", "science", "The moon pulls.")
    keep(cache, 2, "Eagles reunion tour dates", "music", "The Eagles are touring.",
         "Don Henley sings.")
    p = B.propose(cache)
    assert p["scanned"] == 2 and not p["changes"] and not p["look"]


def test_an_episode_filed_nowhere_that_drew_a_look_alike_is_filed(cache):
    keep(cache, 1, CAL, "", "Cal's quarterback is leaving.", title="Bears QB Plans Exit")
    (c,) = B.propose(cache)["changes"]
    assert (c["do"], c["now"], c["to"]) == ("refile", "", "cal golden bears")


def test_a_picture_filing_cannot_move_is_left_for_a_person(cache, monkeypatch):
    monkeypatch.setattr(thumbnails, "pick_for_player", lambda *a, **k: {"node": "chicago bears"})
    keep(cache, 1, CAL, "cal golden bears", "Cal's quarterback is leaving.")
    p = B.propose(cache)
    assert not p["changes"] and [c["query"] for c in p["look"]] == [CAL]


def test_a_kept_answer_is_used_and_a_cut_one_worked_out_again():
    reg = team_registry.current()
    found = T.resolve_teams(CAL)
    raw = json.dumps([r.as_dict() for r in found])
    assert [r.team_id for r in B._stored(raw, reg)] == [r.team_id for r in found]
    many = [dict(mention="tigers", status="ambiguous", evidence=[], candidates=[], possible=40)]
    assert B._stored(json.dumps(many), reg) == []
    assert B._stored("not json", reg) == [] == B._stored("", reg)


# -- doing it ------------------------------------------------------------------
def test_nothing_is_done_without_the_list_being_named(cache, tmp_path):
    k = keep(cache, 1, CAL, "chicago bears", "Cal's quarterback is leaving.")
    path = tmp_path / "list.json"
    digest = B.write_report(B.propose(cache), path)
    assert B.apply(cache, path, "")["refused"] and B.apply(cache, path, "0" * 64)["refused"]
    assert B.apply(cache, path, digest, dry_run=True)["refiled"] == 1
    assert cache.category_node(k) == "chicago bears" and cache.teams(k) == ""


def test_the_list_is_done_and_a_second_look_finds_nothing(cache, tmp_path):
    moved = keep(cache, 1, CAL, "chicago bears", "Cal's quarterback is leaving.")
    gone = keep(cache, 2, "Cal quarterback leaves for the portal", "chicago bears",
                "The Chicago Bears lost their passer.")
    fine = keep(cache, 3, "Chicago Bears win", "chicago bears", "The Chicago Bears won.")
    episode = cache_mod.episode_id(gone, cache.sourced_at(gone))
    out, _ = approved(cache, tmp_path)
    assert (out["retired"], out["refiled"], out["recorded"]) == (1, 1, 1), out
    assert not out["failed"] and not out["skipped"]
    assert cache.category_node(moved) == "cal golden bears"
    assert T.json.loads(cache.teams(moved)) and cache.teams(fine)
    # The next tap writes it; whoever heard it can still replay it.
    assert cache.get(gone, current=False) is None
    held = cache.resolve_episode(episode)
    assert held and held != gone and cache.script(held)
    again = B.propose(cache)
    assert not again["changes"] or {c["do"] for c in again["changes"]} == {"refile"}
    assert {c["origin"] for c in again["changes"]} <= {cache_mod.ARCHIVE_ORIGIN}


def test_an_older_version_is_moved_and_never_retired(cache, tmp_path):
    k = keep(cache, 1, CAL, "chicago bears", "The Chicago Bears lost their passer.")
    old = cache.retire(k)
    p = B.propose(cache)
    assert [(c["key"], c["do"]) for c in p["changes"]] == [(old, "refile")]
    approved(cache, tmp_path)
    assert cache.category_node(old) == "cal golden bears"
    p = B.propose(cache)
    assert not p["changes"] and [c["key"] for c in p["look"]] == [old]


def test_one_can_be_left_and_one_changed_since_is_not_touched(cache, tmp_path):
    a = keep(cache, 1, CAL, "chicago bears", "Cal's quarterback is leaving.")
    b = keep(cache, 2, CAL + " again", "chicago bears", "Cal's quarterback is leaving.")
    p = B.propose(cache)
    path = tmp_path / "list.json"
    digest = B.write_report(p, path)
    n = next(c["n"] for c in p["changes"] if c["key"] == a)
    cache.set_category_node(b, "sports")
    out = B.apply(cache, path, digest, skip=[n])
    assert out["left"] == 1 and out["skipped"][0]["why"] == "filed again since"
    assert cache.category_node(a) == "chicago bears" and cache.category_node(b) == "sports"


def test_a_private_search_is_neither_listed_nor_changed(cache):
    keep(cache, 1, CAL, "chicago bears", "The Chicago Bears lost.",
         origin=cache_mod.PRIVATE_ORIGIN)
    assert B.propose(cache)["scanned"] == 0


def test_every_page_is_read(cache):
    for n in range(1, 8):
        keep(cache, n, f"{CAL} {n}", "chicago bears", "Cal's quarterback is leaving.")
    p = B.propose(cache, page=3)
    assert p["scanned"] == 7 and [c["n"] for c in p["changes"]] == list(range(1, 8))


# -- the command ---------------------------------------------------------------
def test_the_command_lists_then_does_what_it_printed(tmp_path, monkeypatch, capsys):
    from tools import team_backfill as tool

    store = cache_mod.SqliteScriptCache(str(tmp_path / "s.db"))
    k = keep(store, 1, CAL, "chicago bears", "Cal's quarterback is leaving.")
    monkeypatch.setattr(cache_mod, "SqliteScriptCache", lambda *a: store)
    path = str(tmp_path / "list.json")
    assert tool.main(["--out", path]) == 0
    said = capsys.readouterr().out
    assert "Nothing was changed" in said and "cal golden bears" in said
    command = said.split("python tools/team_backfill.py ")[-1].split()
    assert tool.main(["--apply", path, "--approve", "no"]) == 2
    assert tool.main(command) == 0
    assert "1 moved" in capsys.readouterr().out and store.category_node(k) == "cal golden bears"
