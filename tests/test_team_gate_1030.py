"""§1030: a script about the wrong team is not what everybody hears."""
import asyncio
import dataclasses
import json
import types

import pytest

import categories as C
import config
import script_generator as sg
import stories
import team_gate as G
import team_identity as I
import team_registry
import team_resolver as T
import topics

CAL = "Cal QB Plans Transfer Portal Entry"


@pytest.fixture(autouse=True)
def tree(monkeypatch):
    t = topics.category_tree()
    C.apply_seed(t)
    for full, parent in (("chicago bears", "nfl"), ("cal golden bears", "college sports")):
        if t.get(full) is None:
            t.owner_add(full, parent, "test")
    t.reload()

    def fail(*a, **k):
        raise AssertionError(a)          # a swallowed error is a failed test
    monkeypatch.setattr(G.log, "exception", fail)
    return t


def noted(query):
    notes = sg.ScriptNotes()
    notes.teams = T.resolve_teams(query)
    return notes


def judged(query, *lines, material=""):
    notes = noted(query)
    return [f.what for f in G.faults(G.settle(list(lines), notes), notes, query, material)]


# -- the faults ----------------------------------------------------------------
@pytest.mark.parametrize("query,lines,found", [
    # The plan's two, and what each must not catch.
    (CAL, ("The Chicago Bears lost their passer.", "The Bears need one."), ["other team"]),
    (CAL, ("Cal lost him.", "The Chicago Bears want him."), []),
    (CAL, ("Cal lost him.", "He was on the practice squad."), ["level"]),
    (CAL, ("Cal lost him.", "The Chicago Bears put him on the practice squad."), []),
    ("Chicago Bears stadium vote", ("The Chicago Bears won.", "The transfer portal opens."),
     ["level"]),
    ("Chicago Bears draft a passer",
     ("The Chicago Bears took him.", "He left Georgia through the transfer portal."), []),
    # A script's ordinary words say no level.
    ("Chicago Bears win", ("The Chicago Bears won.", "It is his sophomore season."), []),
    ("Clemson Tigers football", ("Clemson won.", "The teams traded touchdowns."), []),
    ("why is the sky blue", ("Light scatters.",), []),
])
def test_a_script_is_judged_by_the_team_it_means(query, lines, found):
    assert judged(query, *lines) == found


def test_a_name_left_open_is_not_settled_by_the_writer():
    said = "The Chicago Bears won."
    assert judged("Bears win", said, material="Bears hold on late") == ["guess"]
    assert judged("Bears win", said, material="Chicago held on late") == []
    assert judged("Bears win", "The Bears won.", material="Bears hold on") == []
    # The scoreboard it was given says whose they are (§1029).
    notes = noted("Bears win")
    notes.live_status = "final"
    assert G.faults([said], notes, "Bears win", "Bears hold on") == []


def test_a_rewrites_first_mention_is_made_whole():
    """A repair is read by a reader with no notes, so nothing had checked it."""
    notes = noted(CAL)
    out = G.settle([sg.SectionStart("The Bears lost him."), "The Bears have one left."], notes)
    assert out == ["The California Golden Bears lost him.", "The Bears have one left."]
    assert isinstance(out[0], sg.SectionStart)


def test_a_nickname_after_its_other_owner_is_left_to_them():
    notes = noted(CAL)
    lines = ["The Chicago Bears called.", "The Bears need a passer."]
    assert G.settle(lines, notes) == lines


# -- one rewrite, then held -----------------------------------------------------
def doc(name, lede=None):
    return {"angle": f"{name} lost its passer",
            "lede": lede or f"{name} lost its starting quarterback on Tuesday.",
            "nut_graf": "He started every game last season. One passer with a start is left.",
            "body_points": ["who is left"],
            "body": ["The backup threw forty passes last year. Two more are freshmen.",
                     "Spring practice opens in March. The staff wants a veteran by then."],
            "close": f"Practice opens with one quarterback who has started for {name}."}


class Usage:
    input_tokens, output_tokens = 100, 10
    cache_read_input_tokens = cache_creation_input_tokens = 0


def generator(right, other=""):
    """`other` answers every ask that is not the team check's."""
    asked = []

    class Messages:
        async def create(self, **kwargs):
            asked.append(kwargs)
            said = str(kwargs["messages"][0]["content"])
            answer = right if "wrong about its team" in said or not other else other
            return types.SimpleNamespace(usage=Usage(), stop_reason="end_turn", content=[
                types.SimpleNamespace(type="text", text=answer)])

    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    gen.client = types.SimpleNamespace(messages=Messages())
    return gen, asked


def written(script):
    plan = dataclasses.replace(sg.plan_episode(CAL, 1.5, search=False), structured=True,
                               length_kind="myfam", length_mode="content_driven",
                               evidence="SOURCE 1\nTitle: Cal QB enters portal")
    notes = noted(CAL)
    reader = sg._ScriptReader(plan, notes)
    return plan, notes, reader.feed(json.dumps(script)) + reader.finish()


@pytest.mark.before_ear
def test_a_script_about_the_wrong_team_is_rewritten_once():
    plan, notes, lines = written(doc("the Chicago Bears", "The Chicago Bears lost a passer."))
    gen, asked = generator(json.dumps(doc("Cal")), "no better")
    import script_edits

    with script_edits.using(False):
        out = asyncio.run(sg.settle_length(gen, plan, notes, lines))
    asks = [a["messages"][0]["content"] for a in asked]
    assert sum("wrong about its team" in a for a in asks) == 1
    assert "Chicago" not in " ".join(out) and out[0].startswith("Cal lost")
    assert notes.team_gate["rewritten"] and not notes.team_gate["held"]
    assert "wrong team" not in notes.incomplete


@pytest.mark.before_ear
def test_still_wrong_it_is_not_kept(monkeypatch):
    wrong = doc("the Chicago Bears", "The Chicago Bears lost a passer.")
    plan, notes, lines = written(wrong)
    gen, _asked = generator(json.dumps(wrong))
    asyncio.run(sg.settle_length(gen, plan, notes, lines))
    assert notes.incomplete.startswith("it is about the wrong team")
    said = []
    monkeypatch.setattr(sg.pipeline_errors, "record", lambda *a, **k: said.append(a))
    assert sg.not_kept(notes, CAL, "edition")
    assert "wrong team" in said[0][1]


@pytest.mark.before_ear
def test_a_right_one_costs_no_call():
    plan, notes, lines = written(doc("Cal"))
    gen, asked = generator("{}")
    out = asyncio.run(sg.settle_length(gen, plan, notes, lines))
    assert asked == [] and out == lines and not notes.team_gate


def test_a_failure_lets_the_episode_through(monkeypatch):
    monkeypatch.setattr(G.log, "exception", lambda *a, **k: None)
    monkeypatch.setattr(I, "Teams", lambda *a, **k: 1 / 0)
    notes = noted(CAL)
    assert G.faults(["The Chicago Bears won."], notes, CAL) == []
    assert G.held(sg.plan_episode(CAL, 3), notes, ["The Chicago Bears won."]) == ""


# -- what it is filed under, and the tile before it ------------------------------
def test_the_writers_words_are_held_like_the_node():
    """They are read against the tree each time the episode is drawn."""
    notes = noted(CAL)
    assert I.words("chicago bears news", notes, CAL) == "cal golden bears"
    assert I.words("college football", notes, CAL) == "college football"
    # Nothing in the tree says it: nearness of meaning knows no team apart.
    assert stories.resolve_category("signal caller moves") == ""
    assert I.words("signal caller moves", notes, CAL) == "college football"
    assert I.words("signal caller moves", noted("the sky"), "") == "signal caller moves"


HEADS = "12 articles in the last 12 hours. What they are saying: "


@pytest.mark.parametrize("heads,given,held", [
    ("Cal QB Plans Transfer Portal Entry; Bears QB leaving",
     ("Bears QB Plans Exit", "why the Chicago Bears quarterback is leaving", "chicago bears"),
     ("Cal QB Plans Exit", "why the Cal quarterback is leaving", "cal golden bears")),
    ("Bears win late", ("Chicago Bears Win", "how the Chicago Bears won", "chicago bears"),
     ("Bears Win", "how the Bears won", "sports")),
    ("Bears win late; Chicago Bears beat Packers",
     ("Bears Win", "how the Bears won", "chicago bears"),
     ("Chicago Bears Win", "how the Chicago Bears won", "chicago bears")),
    ("Fed holds rates", ("Fed Holds", "why the Fed held", "economy"),
     ("Fed Holds", "why the Fed held", "economy")),
])
def test_a_tile_is_held_to_its_own_headlines(heads, given, held):
    assert I.tile(*given, HEADS + heads) == held


def test_a_longer_name_never_cuts_a_title_in_half():
    long = "Bears " + "quarterback and three receivers plan to leave before the spring " + "ends now"
    assert len(long) <= I.TILE_TITLE < len(long) + 10
    chicago = "Chicago Bears quarterback plans to leave"
    assert I.tile(long, "q", "nfl", HEADS + chicago)[0] == long


def test_the_incident_composed_as_a_tile(monkeypatch):
    """Its category is what the picture is drawn from before anybody taps,
    and what the episode written for it is then filed under."""
    monkeypatch.setattr(stories, "settings",
                        dataclasses.replace(config.settings, stories_compose=True))
    client, _asked = generator(json.dumps({"stories": [{
        "n": 1, "title": "Bears QB Plans Exit", "angle": "Who is left to throw",
        "query": "why the Bears quarterback plans to leave", "category": "chicago bears"}]}))
    monkeypatch.setattr(stories, "build_async_client", lambda *_a: client.client)
    [story] = asyncio.run(stories.compose([stories.Signal(
        subject=CAL, observation=HEADS + CAL, tags=("sports",))]))
    assert story.title == "Cal QB Plans Exit" and story.category == "cal golden bears"
    assert "Cal quarterback" in story.query and "chicago bears" not in story.tags


# -- the pictures, looked at once ------------------------------------------------
def test_only_a_shared_names_picture_is_worth_a_look():
    from tools import team_pictures

    found = team_pictures.wanted(["chicago bears", "boston celtics", "economy"],
                                 team_registry.current())
    assert [(r, t.team_id) for r, t, _o in found] == [("chicago bears", "nfl-chicago-bears")]
    assert "California Golden Bears" in found[0][2]
