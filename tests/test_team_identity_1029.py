"""§1029: every stage says the team the request means, by a name only it has."""
import asyncio
import dataclasses
import types

import pytest

import categories as C
import episode_intelligence as ei
import provenance
import research
import script_generator as sg
import team_identity as I
import team_resolver as T
import topics

CAL = "Cal QB Plans Transfer Portal Entry"


@pytest.fixture(autouse=True)
def tree(monkeypatch):
    """The deployed tree's shape: the teams the incident was between. And a
    swallowed error is a failed test: nothing here may fail in silence."""
    t = topics.category_tree()
    C.apply_seed(t)
    for full, parent in (("chicago bears", "nfl"), ("arizona cardinals", "nfl"),
                         ("cal golden bears", "college sports")):
        if t.get(full) is None:
            t.owner_add(full, parent, "test")
    t.reload()

    def fail(*a, **k):
        raise AssertionError(a)
    monkeypatch.setattr(I.log, "exception", fail)
    return t


def episode(query, **brief):
    notes = sg.ScriptNotes()
    plan = dataclasses.replace(sg.plan_episode(query, 3), brief=ei.Brief(query=query, **brief))
    T.at_request(plan, notes)
    return I.in_brief(plan, notes), notes


def article(title, *passages, url="https://x.com/a"):
    return types.SimpleNamespace(title=title, url=url, highlights=list(passages))


# -- the brief and the search -----------------------------------------------
def test_a_models_chicago_does_not_reach_the_search_for_cal():
    plan, _n = episode(CAL, search_query="Chicago Bears quarterback transfer portal",
                       subject="the Chicago Bears quarterback", live_entity="Chicago Bears",
                       search_angles=["Bears QB leaving"], category="chicago bears",
                       must_establish=["which Chicago Bears quarterback"])
    b = plan.brief
    assert b.search_query == "California Golden Bears quarterback transfer portal"
    assert b.live_entity == "California Golden Bears"
    assert b.search_angles == ["California Golden Bears QB leaving"]
    said = " ".join([b.subject, *b.must_establish, b.search_query, b.category]).lower()
    assert "chicago" not in said


def test_a_brief_that_has_the_team_keeps_whoever_else_it_names():
    query = "Cal quarterback signs a contract"
    plan, _n = episode(query, search_query="Cal quarterback Chicago Bears contract",
                       subject="the Cal quarterback the Chicago Bears drafted")
    assert "Chicago Bears" in plan.brief.search_query and "Chicago" in plan.brief.subject


def test_a_schools_search_says_the_sport():
    plan, _n = episode("Louisville Cardinals transfer portal, football",
                       search_query="Louisville Cardinals transfer portal")
    assert plan.brief.search_query.endswith("college football")


def test_an_open_name_is_searched_as_it_was_said():
    """Searching for Chicago finds Chicago, and its headlines would then
    settle whose Bears they are."""
    plan, notes = episode("Bears win", search_query="Chicago Bears win",
                          search_angles=["Chicago Bears score"], category="chicago bears")
    assert plan.brief.search_query == "Bears win"
    assert plan.brief.search_angles == ["Bears score"]
    assert plan.brief.category == "sports"
    assert notes.teams[0].leaning == "nfl-chicago-bears"


def test_a_story_with_no_team_is_untouched():
    plan = dataclasses.replace(sg.plan_episode("why is the sky blue", 3),
                               brief=ei.Brief(query="why is the sky blue", subject="light"))
    notes = sg.ScriptNotes()
    T.at_request(plan, notes)
    assert I.in_brief(plan, notes) is plan
    assert I.block(notes) == "" and I.title("The Sky", notes) == "The Sky"


# -- the articles -----------------------------------------------------------
def test_another_team_of_the_name_is_left_out_of_the_packet():
    _p, notes = episode(CAL)
    results = [article("Chicago Bears beat Packers"), article("Cal QB to enter portal"),
               article("Baylor Bears add a passer"), article("Transfer portal tracker"),
               article("Chicago Bears sign passer", "The former Cal quarterback signed."),
               article("Stanford beats Oregon")]
    with I.screening(notes):
        kept = [r.title for r in research.screen_results(results)]
    assert kept == ["Cal QB to enter portal", "Transfer portal tracker",
                    "Chicago Bears sign passer", "Stanford beats Oregon"]
    # Only while an episode's teams are in force.
    assert len(research.screen_results(results)) == len(results)


def test_an_open_name_screens_nothing():
    _p, notes = episode("Bears win")
    with I.screening(notes):
        assert len(research.screen_results([article("Chicago Bears win"),
                                            article("Baylor Bears win")])) == 2


# -- the writer and the script ----------------------------------------------
def test_the_writer_is_told_which_and_which_not():
    plan, notes = episode(CAL)
    told = I.block(notes)
    assert "California Golden Bears: a college football team" in told
    assert "Not the Chicago Bears" in told and 'say "Cal"' in told
    assert told in sg.build_prompt(dataclasses.replace(plan, teams=told))
    # Chicago's own episode is not taught to say Cal.
    _p, chicago = episode("Chicago Bears stadium vote")
    assert '"the Chicago Bears"' in I.block(chicago) and '"Cal"' not in I.block(chicago)


def test_an_open_name_is_said_to_be_open():
    _p, notes = episode("Bears win")
    assert "does not say which" in I.block(notes)
    _p, side = episode("Cal upsets Stanford")
    assert "say the sport" in I.block(side)


def test_a_name_nobody_shares_needs_no_words():
    _p, notes = episode("Boston Celtics win")
    assert I.block(notes) == ""


def read(notes, plan, text):
    reader = sg._ScriptReader(plan, notes)
    return [str(s) for s in reader.feed(text) + reader.finish()]


def test_the_first_time_a_script_names_a_team_it_says_whose():
    plan, notes = episode(CAL)
    said = read(notes, plan,
                "The Bears lost their starting quarterback on Tuesday. The Bears now have "
                "one passer with a start behind him.\n<<TITLE: Bears QB Plans Exit>>\n"
                "<<CATEGORY: chicago bears>>\n")
    assert said[0].startswith("The California Golden Bears lost")
    assert said[1].startswith("The Bears now have")
    assert notes.title == "Cal QB Plans Exit"
    assert notes.category == "cal golden bears"


def test_a_writer_who_did_it_right_is_left_alone():
    plan, notes = episode(CAL)
    text = "Cal lost its starting quarterback on Tuesday. The Bears have one passer left."
    assert " ".join(read(notes, plan, text)) == text


def test_the_city_said_first_is_enough():
    _p, notes = episode("Cardinals bullpen gives up lead in the ninth")
    namer = I.Namer(notes)
    first = "St. Louis led by two."
    namer.said(namer.say(first))
    assert namer.say("The Cardinals gave it back.") == "The Cardinals gave it back."


def test_two_teams_of_one_name_are_never_swapped():
    _p, notes = episode("Cal and Baylor football: which Bears are better?")
    namer = I.Namer(notes)
    assert namer.say("The Bears won.") == "The Bears won."


def test_a_lower_case_word_is_not_a_team():
    _p, notes = episode("Louisville Cardinals quarterback leaves")
    assert I.Namer(notes).say("Two cardinals sat on the goalpost.") \
        == "Two cardinals sat on the goalpost."


def test_a_title_that_names_the_other_team_stays_when_the_story_does():
    _p, notes = episode(CAL)
    assert I.title("Chicago Bears QB Leaves", notes, "Cal lost him.") == "Cal QB Leaves"
    assert I.title("Chicago Bears Want Him", notes, "The Chicago Bears called."
                   ) == "Chicago Bears Want Him"


# -- the category, and so the picture ----------------------------------------
@pytest.mark.parametrize("query,given,held", [
    (CAL, "chicago bears", "cal golden bears"),
    (CAL, "nfl", "cal golden bears"),
    (CAL, "college sports", "college sports"),
    (CAL, "sports business", "sports business"),
    ("Louisville Cardinals NFL draft prospects", "arizona cardinals", "college football"),
    ("Louisville Cardinals NFL draft prospects", "nfl", "nfl"),
    ("Bears win", "chicago bears", "sports"),
    ("Chicago Bears stadium vote", "chicago bears", "chicago bears"),
    ("Chicago Bears stadium vote", "cal golden bears", "chicago bears"),
    ("Cal upsets Stanford", "chicago bears", "college sports"),
])
def test_an_episode_is_never_filed_under_a_team_it_is_not_about(query, given, held):
    _p, notes = episode(query)
    assert I.category(given, notes, query) == held


def test_nandos_filing_is_held_to_it_too():
    from agents import categorizer

    _p, notes = episode(CAL)
    notes.category_placement = types.SimpleNamespace(
        node="chicago bears", how="code", confidence=0.9, ambiguous=())
    notes.category = "chicago bears"
    assert categorizer.settle(notes, CAL) == "cal golden bears"
    assert notes.category_settled["how"] == "team"


def test_a_filing_comes_back_when_the_articles_say_whose_it_is(tree):
    from agents import categorizer

    if tree.get("los angeles lakers") is None:
        tree.owner_add("los angeles lakers", "nba", "test")
        tree.reload()
    query = "Lakers beat Warriors"
    _p, notes = episode(query)
    placed = categorizer.Placement(node="los angeles lakers", how="code")
    notes.filed_before_teams = placed.node
    notes.category_placement = dataclasses.replace(
        placed, node=I.category(placed.node, notes, query))
    assert notes.category_placement.node == "sports"
    story = "Title: {}\nKey evidence:\nThe Los Angeles Lakers beat the Golden State Warriors.\n"
    titles = ("Lakers beat Warriors", "Warriors fall to Lakers")
    notes.provenance = provenance.Provenance(items=[
        provenance.Attribution(label=t, title=t) for t in titles])
    T.after_research(notes, "".join(f"SOURCE {i}\n" + story.format(t)
                                    for i, t in enumerate(titles, 1)))
    I.file_again(notes, query)
    assert notes.category_placement.node == "los angeles lakers"


# -- through `prepare` -------------------------------------------------------
def test_an_episode_is_prepared_with_one_team_throughout(monkeypatch):
    seen = {}

    async def understand(self, plan, notes=None):
        return plan

    async def look(self, plan, notes=None):
        seen["query"] = plan.brief.retrieval
        kept = research.screen_results([article("Chicago Bears beat Packers"),
                                        article("Cal QB enters portal")])
        seen["kept"] = [r.title for r in kept]
        notes.provenance = provenance.Provenance(items=[
            provenance.Attribution(label="a", title=r.title) for r in kept])
        return dataclasses.replace(plan, evidence="SOURCE 1\nTitle: x")

    monkeypatch.setattr(sg.ScriptGenerator, "understand", understand)
    monkeypatch.setattr(sg.ScriptGenerator, "_research", look)
    plan = dataclasses.replace(sg.plan_episode(CAL, 3), brief=ei.Brief(
        query=CAL, search_query="Chicago Bears quarterback transfer portal"))
    out = asyncio.run(sg.ScriptGenerator.__new__(sg.ScriptGenerator).prepare(
        plan, sg.ScriptNotes()))
    assert seen["query"].startswith("California Golden Bears")
    assert seen["kept"] == ["Cal QB enters portal"]
    assert "Not the Chicago Bears" in out.teams


def test_a_failure_hands_back_what_it_was_given(monkeypatch):
    plan, notes = episode(CAL)
    monkeypatch.setattr(I.log, "exception", lambda *a, **k: None)
    monkeypatch.setattr(I, "Teams", lambda *a, **k: 1 / 0)
    assert I.in_brief(plan, notes) is plan and I.block(notes) == ""
    assert I.title("Bears QB", notes) == "Bears QB"
    assert I.category("nfl", notes) == "nfl"
    assert I.Namer(notes).say("The Bears won.") == "The Bears won."
    with I.screening(notes):
        assert len(I.screen([1, 2])[0]) == 2
