"""§1028: which team a name means is decided once, on evidence, or left open."""
import asyncio
import dataclasses
import json
import types

import pytest

import cache as cache_mod
import episode_intelligence as ei
import provenance
import script_generator as sg
import team_registry as tr
import team_resolver as T

REG = tr.seed()
LEAGUE_SAID = {
    "nfl": "NFL", "nba": "NBA", "wnba": "WNBA", "mlb": "MLB", "nhl": "NHL",
    "ncaaf": "college football", "ncaab": "men's college basketball",
    "ncaaw": "women's college basketball", "epl": "Premier League", "laliga": "La Liga",
    "bundesliga": "Bundesliga", "mls": "MLS", "f1": "Formula 1", "nascar": "NASCAR",
    "indycar": "IndyCar", "ipl": "IPL", "euroleague": "EuroLeague",
}


def one(text, mention=None, **kw):
    found = [r for r in T.resolve_teams(text, registry=REG, **kw)
             if mention is None or r.mention == mention]
    assert len(found) == 1, (text, found)
    assert found[0].evidence
    return found[0]


# -- the plan's own cases ---------------------------------------------------
@pytest.mark.parametrize("text,mention,team", [
    ("Cal QB Plans Transfer Portal Entry", "cal", "ncaaf-california"),
    ("Bears place starting tackle on injured reserve", "bears", "nfl-chicago-bears"),
    ("Baylor reloads at receiver as Bears add two transfers", "baylor", "ncaaf-baylor"),
    ("Cardinals bullpen gives up lead in the ninth", "cardinals", "mlb-st-louis-cardinals"),
    ("Panthers one win from the Stanley Cup", "panthers", "nhl-florida-panthers"),
    ("Cal Poly quarterback enters portal", "cal poly", "ncaaf-cal-poly"),
])
def test_the_plans_edge_cases_that_resolve(text, mention, team):
    r = one(text, mention)
    assert (r.status, r.team_id) == (T.RESOLVED, team)


@pytest.mark.parametrize("text,mention", [
    ("Bears win", "bears"), ("Cardinals name starting quarterback for opener", "cardinals"),
    ("USC upsets Georgia", "usc"), ("Miami hires new head coach", "miami"),
])
def test_the_plans_edge_cases_that_stay_open(text, mention):
    r = one(text, mention)
    assert r.status == T.AMBIGUOUS and not r.team_id and not r.club and len(r.candidates) > 1


def test_a_school_whose_sport_is_not_said_is_known_as_a_school_and_no_more():
    """"Must resolve the sport, not only the school": never defaulted."""
    for text in ("UConn Huskies win national title", "Cal upsets Stanford"):
        for r in T.resolve_teams(text, registry=REG):
            assert r.status == T.AMBIGUOUS and r.club.startswith("school:")
    assert one("UConn women win national title").team_id == "ncaaw-uconn"
    assert one("Cal upsets Stanford", "cal", url="https://x.com/college-football/story"
               ).team_id == "ncaaf-california"


def test_baylors_bears_are_baylor():
    found = {r.mention: r for r in T.resolve_teams(
        "Baylor reloads at receiver as Bears add two transfers", registry=REG)}
    assert {r.team_id for r in found.values()} == {"ncaaf-baylor"}


# -- every shared name ------------------------------------------------------
SHARED = sorted({n for n in REG.index if REG.shared(n)})


def test_there_are_enough_of_them():
    assert len(SHARED) >= 60


@pytest.mark.parametrize("name", SHARED)
def test_a_shared_name_with_nothing_beside_it_is_never_decided(name):
    for text in (name, f"{name} win"):
        for r in T.resolve_teams(text, registry=REG):
            if r.mention == name:
                assert r.status == T.AMBIGUOUS and not r.club


@pytest.mark.parametrize("name", SHARED)
def test_a_shared_name_beside_its_own_teams_facts_is_that_team(name):
    """One story for every team the name may mean: its league and its whole
    name are said, and it is that team and no other."""
    for team_id in REG.candidates(name):
        team = REG.get(team_id)
        text = f"{LEAGUE_SAID[team.league]} preview: {team.display_name} ready, {name} win"
        found = T.resolve_teams(text, registry=REG)
        assert {r.team_id for r in found if r.status == T.RESOLVED} == {team_id}, (text, found)
        assert all(r.evidence for r in found)


# -- the rules, each where it could go wrong --------------------------------
def test_fame_decides_nothing():
    """The same headline, the famous team's and the other's, both open."""
    for text in ("Bears win", "Cardinals win", "Giants win", "Tigers win", "USC win"):
        assert one(text).status == T.AMBIGUOUS


def test_draft_is_on_neither_side():
    assert one("Cardinals win the draft", "cardinals").status == T.AMBIGUOUS
    assert one("Louisville Cardinals NFL draft prospects").team_id == "ncaaf-louisville"


def test_words_for_both_levels_say_neither():
    assert one("Bears receiver, a freshman, hears his name in free agency",
               "bears").status == T.AMBIGUOUS


@pytest.mark.parametrize("text,ids", [
    ("Bears beat Packers", {"nfl-chicago-bears", "nfl-green-bay-packers"}),
    ("Panthers beat Rangers", {"nhl-florida-panthers", "nhl-new-york-rangers"}),
    ("Penguins lose to Capitals", {"nhl-pittsburgh-penguins", "nhl-washington-capitals"}),
    ("Chiefs play Bills in Germany", {"nfl-kansas-city-chiefs", "nfl-buffalo-bills"}),
])
def test_an_opponent_says_the_league(text, ids):
    assert {r.team_id for r in T.resolve_teams(text, registry=REG)} == ids


def test_a_school_a_player_came_from_is_not_who_signed_him():
    assert one("Bears sign Baylor receiver", "bears").status == T.AMBIGUOUS
    cal = one("Former Cal QB signs with Raiders", "cal")
    assert cal.former and cal.team_id == "ncaaf-california"


@pytest.mark.parametrize("text", [
    "Georgia governor signs budget", "Jazz festival returns to Utah",
    "Kansas City council vote", "California wildfire spreads", "Stanford study on sleep",
    "Heat wave cancels NFL preseason game", "Mercedes wins lawsuit over patents",
    "Governors meet at White House", "Bald eagles win protection",
])
def test_a_story_that_is_not_about_a_team_names_none(text):
    assert T.resolve_teams(text, registry=REG) == []


@pytest.mark.parametrize("text", [
    "Twins born on New Year's Day win hearts", "Orlando wins bid for world expo",
    "Oklahoma City wins grant", "Liverpool wins heritage status",
    "Loss sparks basketball debate", "Magic night in the NBA", "NHL all-stars win",
    "Bills to pay before the NFL season", "Senators win vote on budget",
    "Fever outbreak cancels basketball game", "Lakers fire basketball coach",
    "Chelsea beats rent record", "Lightning strikes Orlando golf course",
])
def test_a_place_or_an_ordinary_word_is_not_a_team_on_the_strength_of_win(text):
    """Each names one team only, so nothing was left to choose between: "win"
    is not a reason to think the Minnesota Twins had them."""
    assert not [r for r in T.resolve_teams(text, registry=REG) if r.team_id]


@pytest.mark.parametrize("text,ids", [
    ("thunder game tonight", {"nba-oklahoma-city-thunder"}),
    ("Heat win NBA opener", {"nba-miami-heat"}),
    ("Liverpool beat Everton", {"soccer-liverpool", "soccer-everton"}),
    ("Nationals beat Mets", {"mlb-washington-nationals", "mlb-new-york-mets"}),
    ("Mercedes F1 upgrade", {"f1-mercedes"}),
    ("Oklahoma City Thunder win", {"nba-oklahoma-city-thunder"}),
])
def test_and_is_one_when_the_line_says_so(text, ids):
    assert {r.team_id for r in T.resolve_teams(text, registry=REG)} == ids


def test_headlines_prove_an_ordinary_word_too():
    start = T.resolve_teams("Liverpool win again", registry=REG)
    assert start[0].status == T.AMBIGUOUS
    found = T.with_evidence(start, art("Liverpool beat Everton", "Liverpool FC beat Everton"),
                            registry=REG)
    assert found[0].team_id == "soccer-liverpool"


def test_the_clash_table_says_which_readings_are_sport():
    import category_collisions

    for name, readings in category_collisions.COLLISIONS.items():
        for r in readings:
            sport = bool(T._SPORT_CUES & set(r.cues))
            assert sport == ("scores" in r.cues or "ncaa" in r.cues), (name, r.node)


def test_weather_beside_a_team_is_only_the_team():
    assert [r.team_id for r in T.resolve_teams("Storm delays Yankees game", registry=REG)
            ] == ["mlb-new-york-yankees"]


def test_the_feeds_id_wins_over_every_word(monkeypatch):
    monkeypatch.setitem(REG.provider, ("balldontlie", "ncaaf", "77"), "ncaaf-california")
    r = T.resolve_teams("Bears win NFL opener", feed=(("ncaaf", 77),), registry=REG)[0]
    assert (r.team_id, r.method, r.confidence) == ("ncaaf-california", "feed", 1.0)
    missing = T.resolve_teams("", feed=(("ncaaf", 1),), registry=REG)[0]
    assert missing.status == T.UNKNOWN and missing.evidence


def test_what_a_tap_is_filed_under_decides_and_is_said_so():
    r = one("Bears win", node="nfl")
    assert (r.team_id, r.method) == ("nfl-chicago-bears", "topic")
    # A filing that is not sport says the words are not either.
    assert T.resolve_teams("Bears win", node="health", registry=REG) == []
    # One this tree has never heard of says nothing.
    assert one("Bears win", node="a new thing").status == T.AMBIGUOUS


# -- with the headlines -----------------------------------------------------
def art(*titles):
    return [(t, "") for t in titles]


def test_headlines_that_agree_settle_it():
    found = T.with_evidence(T.resolve_teams("Bears win", registry=REG), art(
        "Chicago Bears beat Packers", "How the Chicago Bears won it", "Weather tomorrow"),
        registry=REG)
    r, = found
    assert (r.status, r.team_id, r.method) == (T.RESOLVED, "nfl-chicago-bears", "headlines")
    assert "2 headlines" in r.evidence[-1] and not r.candidates


def test_headlines_that_disagree_or_stand_alone_do_not():
    start = T.resolve_teams("Bears win", registry=REG)
    for titles in (("Chicago Bears beat Packers", "Baylor Bears football wins",
                    "Chicago Bears roll"),
                   ("Chicago Bears beat Packers",), ("Bears win again", "Bears roll")):
        assert T.with_evidence(start, art(*titles), registry=REG)[0].status == T.AMBIGUOUS


def test_a_page_address_says_the_sport():
    start = T.resolve_teams("Cal upsets Stanford", registry=REG)
    found = T.with_evidence(start, [
        ("Cal stuns Stanford", "https://a.com/college-football/1"),
        ("Cal shocks rival Stanford", "https://b.com/ncaaf/2")], registry=REG)
    assert {r.team_id for r in found} == {"ncaaf-california", "ncaaf-stanford"}


def test_a_bare_headline_is_read_with_its_own_article():
    start = T.resolve_teams("Lakers beat Warriors", registry=REG)
    assert {r.status for r in start} == {T.AMBIGUOUS}
    story = ("The Los Angeles Lakers beat the Golden State Warriors 112-105 on Tuesday.",)
    found = T.with_evidence(start, [("Lakers beat Warriors", "", *story),
                                    ("Warriors fall to Lakers", "", *story)], registry=REG)
    assert {r.team_id for r in found} == {"nba-los-angeles-lakers", "nba-golden-state-warriors"}
    # A story that names two of the name says neither.
    both = "The Chicago Bears and the Baylor Bears both won."
    left = T.with_evidence(T.resolve_teams("Bears win", registry=REG),
                           [("Bears win", "", both), ("Bears win", "", both)], registry=REG)
    assert left[0].status == T.AMBIGUOUS


def test_what_was_looked_up_by_the_guess_is_not_evidence():
    """The encyclopedia and the archive are asked for the brief's own name:
    "Chicago Bears" comes back because it was asked for."""
    n = notes()
    T.at_request(plan("Bears win", entity="Chicago Bears"), n)
    n.provenance = provenance.Provenance(items=[
        *provenance.from_reference(types.SimpleNamespace(
            title="Chicago Bears", url="https://en.wikipedia.org/wiki/x", qid="Q1", facts=["f"])),
        provenance.Attribution(label="a", title="Bears win"),
        provenance.Attribution(label="b", title="Bears hold on")])
    packet = ("SOURCE 1\nTitle: Bears win\nSource type: earlier reporting from FAM's archive\n"
              "Key evidence:\nThe Chicago Bears won.\n\nSOURCE 2\nTitle: Bears hold on\n"
              "Key evidence:\nThe Chicago Bears won.\n")
    T.after_research(n, packet)
    assert n.teams[0].status == T.AMBIGUOUS
    T.after_research(n, packet.replace("earlier reporting from FAM's archive", "wire"))
    assert n.teams[0].team_id == "nfl-chicago-bears"


def test_a_settled_name_is_never_reopened():
    start = T.resolve_teams("Chicago Bears stadium vote", registry=REG)
    assert T.with_evidence(start, art("Baylor Bears", "Baylor Bears win"),
                           registry=REG) == start


# -- on an episode ----------------------------------------------------------
def plan(query, **kw):
    brief = types.SimpleNamespace(live_entity=kw.pop("entity", ""), subject="")
    return types.SimpleNamespace(query=query, context="", brief=brief, reading="", **kw)


def notes():
    return types.SimpleNamespace(teams=[], provenance=None, category_prior=None)


def test_the_briefs_expansion_is_a_leaning_and_never_the_answer():
    n = notes()
    T.at_request(plan("Bears win", entity="Chicago Bears"), n)
    r, = n.teams
    assert r.status == T.AMBIGUOUS and r.leaning == "nfl-chicago-bears"


def test_the_reading_a_listener_chose_is_their_own_words():
    n = notes()
    p = plan("Bears win")
    p.reading = "the Baylor Bears football team"
    T.at_request(p, n)
    assert {r.team_id for r in n.teams if r.team_id} == {"ncaaf-baylor"}


def test_research_settles_it_and_a_private_source_is_not_read():
    n = notes()
    T.at_request(plan("Bears win"), n)
    items = [provenance.Attribution(label="a", title="Chicago Bears win", private=True),
             provenance.Attribution(label="b", title="Chicago Bears roll", private=True)]
    n.provenance = provenance.Provenance(items=items)
    T.after_research(n)
    assert n.teams[0].status == T.AMBIGUOUS
    n.provenance = provenance.Provenance(items=[
        provenance.Attribution(label="a", title="Chicago Bears win"),
        provenance.Attribution(label="b", title="Chicago Bears roll")])
    T.after_research(n)
    assert n.teams[0].team_id == "nfl-chicago-bears"


def test_nothing_here_can_cost_an_episode(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no")
    monkeypatch.setattr(T, "resolve_teams", boom)
    n = notes()
    T.at_request(plan("Bears win"), n)
    T.after_research(n)
    T.keep(None, "k", n)
    assert n.teams == []


@pytest.mark.parametrize("query,titles,first,last", [
    ("Bears win", ("Chicago Bears beat Packers", "Chicago Bears roll on"),
     (T.AMBIGUOUS, ""), (T.RESOLVED, "nfl-chicago-bears")),
    ("Cal QB Plans Transfer Portal Entry", ("Chicago Bears sign a quarterback",) * 3,
     (T.RESOLVED, "ncaaf-california"), (T.RESOLVED, "ncaaf-california")),
])
def test_an_episode_is_prepared_with_both(monkeypatch, query, titles, first, last):
    """Through `prepare` itself: the request first, then what research found,
    and what the words settled is not moved by the headlines."""
    seen = {}

    async def understand(self, plan, notes=None):
        return plan

    async def research(self, plan, notes=None):
        seen["first"] = [(r.status, r.team_id) for r in notes.teams]
        notes.provenance = provenance.Provenance(items=[
            provenance.Attribution(label=str(i), title=t) for i, t in enumerate(titles)])
        return dataclasses.replace(plan, evidence="SOURCE 1\nTitle: x")

    monkeypatch.setattr(sg.ScriptGenerator, "understand", understand)
    monkeypatch.setattr(sg.ScriptGenerator, "research", research)
    p = dataclasses.replace(sg.plan_episode(query, 3), brief=ei.Brief(query=query))
    n = sg.ScriptNotes()
    asyncio.run(sg.ScriptGenerator.__new__(sg.ScriptGenerator).prepare(p, n))
    assert seen["first"] == [first]
    assert [(r.status, r.team_id) for r in n.teams] == [last]


@pytest.fixture(params=["memory", "sqlite"])
def store(request, tmp_path):
    if request.param == "memory":
        return cache_mod.MemoryScriptCache()
    return cache_mod.SqliteScriptCache(str(tmp_path / "s.db"))


def test_the_answer_is_kept_with_the_script(store):
    n = notes()
    n.teams = T.resolve_teams("Cal QB Plans Transfer Portal Entry", registry=REG)
    store.put("k", ["One."], 60, "Cal QB", "", 1)
    T.keep(store, "k", n)
    row, = json.loads(store.teams("k"))
    assert row["team_id"] == "ncaaf-california" and row["evidence"]
    assert [r[0] for r in store.team_rows()] == ["Cal QB"]
    # The same words again keep it; new words are not described by it.
    store.put("k", ["One."], 60, "Cal QB", "", 1)
    assert store.teams("k")
    store.put("k", ["Two."], 60, "Cal QB", "", 1)
    assert store.teams("k") == ""


def test_a_private_search_is_not_in_the_report(store):
    store.put("p", ["One."], 60, "Cal QB", "", 1, origin=cache_mod.PRIVATE_ORIGIN)
    store.set_teams("p", "[{}]")
    assert store.team_rows() == []


def test_every_write_path_keeps_it():
    for name in ("pipeline.py", "daily_edition.py", "prefetch.py", "trending_bank.py"):
        text = open(name, encoding="utf-8").read()
        assert text.count("team_resolver.keep(") == text.count("categorizer.settle(") == 1, name


def test_the_report_counts_what_was_left_open():
    from tools import team_resolution_report as report

    rows = [("Bears win", json.dumps([r.as_dict() for r in T.resolve_teams(
                "Bears win", registry=REG)]), "search", 1.0),
            ("Cal", json.dumps([r.as_dict() for r in T.resolve_teams(
                "Cal upsets Stanford", registry=REG)]), "search", 1.0),
            ("Celtics", json.dumps([r.as_dict() for r in T.resolve_teams(
                "Celtics win", registry=REG)]), "search", 1.0)]
    found = report.summary(rows)
    assert (found["episodes"], found["open"], found["side_open"], found["resolved"]) == (3, 1, 2, 1)
    assert found["episodes_open"] == 1 and found["names"] == {"bears": 1}
