"""§830: logos where the owner asked for them on 12.9.26, over ESPN's Browse page.

"For the sports logos, there are two places that they should be and haven't
been included yet. The first is in the score bugs on the explore page ...
and the second is in someone's category selection on their yourFAM page.
For the sports in the selections page, some of pictures don't match the
sport ... the logos of leagues should be used in this part of the app for
NFL, NBA, etc."

Pinned: a score card's logo is a picture the waitlist gate lets through (the
iPhone loads it with no session, and the gate's 403 drew the initials); a
league's mark is fetched by the league's own id, in the background, and
served from FAM; the follow tree names its leagues and wears their marks
(a copy - the tree is shared); a profile's interest pills carry a logo; the
picker's Sports tab is a page of circles, each sport its own drawing, on
both clients.
"""
from __future__ import annotations

from pathlib import Path

import pytest

import team_logos as T

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
DOOR = (ROOT / "ios" / "FAM" / "FAM" / "Views" / "Door.swift").read_text(encoding="utf-8")
ICONS = (ROOT / "ios" / "FAM" / "FAM" / "SubjectIcons.swift").read_text(encoding="utf-8")
SOCIAL = (ROOT / "ios" / "FAM" / "FAM" / "Views" / "SocialParts.swift").read_text(encoding="utf-8")
API = (ROOT / "ios" / "FAM" / "FAM" / "API.swift").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("THUMBNAILS_DB", str(tmp_path / "thumbnails.db"))
    T.forget()
    yield
    T.forget()
    while not T._QUEUE.empty():
        T._QUEUE.get_nowait()


# --- the score cards' logos reach the iPhone --------------------------------

def test_a_score_cards_logo_is_a_picture_the_gate_lets_through():
    import app as appmod

    assert "/api/team-logo/".startswith(appmod.PICTURE_PREFIXES)
    assert "/api/team-logo/nba-san-antonio-spurs.png".startswith(appmod.WAITLIST_OPEN_PREFIXES)


def test_a_guest_asking_for_a_logo_is_answered_not_refused(monkeypatch):
    import dataclasses

    from fastapi.testclient import TestClient

    import app as appmod

    monkeypatch.setattr(appmod, "settings", dataclasses.replace(appmod.settings, waitlist=True))
    with TestClient(appmod.app) as client:
        r = client.get("/api/team-logo/nba-nowhere-ghosts.png")
    # No logo kept: 404, so the card keeps its initials - never the 403 that
    # sent the iPhone (no cookie on an image load) to the initials for good.
    assert r.status_code == 404


# --- a league's mark ---------------------------------------------------------

def test_a_label_is_a_league_only_when_it_names_the_league():
    assert T.league_of("NFL") == "nfl"
    assert T.league_of("  premier   League ") == "epl"
    assert T.league_of("College Football") == "ncaaf"
    for not_a_league in ("Super Bowl", "Basketball", "American Football", "Stanley Cup", ""):
        assert T.league_of(not_a_league) == "", not_a_league


def test_every_league_has_an_id_and_its_labels_are_its_own():
    seen = {}
    for key, (league_id, labels) in T.LEAGUE_MARKS.items():
        assert league_id.isdigit(), key
        for label in labels:
            assert label == label.lower()
            assert seen.setdefault(label, key) == key, f"{label} names two leagues"


def test_without_the_key_a_mark_is_never_asked_for(monkeypatch):
    monkeypatch.setattr(T, "enabled", lambda: False)
    started = []
    monkeypatch.setattr(T, "_start", lambda: started.append(1))
    assert T.label_logo("NFL") == ("nfl", "")
    assert started == [] and T._QUEUE.empty()


def test_a_mark_is_queued_once_and_the_page_never_waits(monkeypatch):
    monkeypatch.setattr(T, "enabled", lambda: True)
    started = []
    monkeypatch.setattr(T, "_start", lambda: started.append(1))
    assert T.league_logo("nba") == ""
    assert T.league_logo("nba") == ""
    assert T._QUEUE.qsize() == 1 and started
    assert T._QUEUE.get_nowait() == ("league-nba", T.MARK, "nba")


def test_a_mark_is_fetched_by_the_leagues_id_and_served_from_fam():
    asked = []

    def get(url, json_body=True):
        asked.append(url)
        if json_body:
            return {"lookup": [{"idLeague": "4391", "strLeague": "NFL",
                                "strBadge": "https://r2.thesportsdb.com/images/media/league/badge/x.png"}]}
        return b"\x89PNG mark", "image/png"

    assert T.lookup_league("nfl", get=get) == "found"
    assert asked == [T.BASE + "/lookup/league/4391",
                     "https://r2.thesportsdb.com/images/media/league/badge/x.png/small"]
    assert T.image("league-nfl") == b"\x89PNG mark"
    assert T.league_logo("nfl").startswith("/api/team-logo/league-nfl.png?v=")


def test_a_league_without_a_badge_is_remembered_as_none():
    assert T.lookup_league("mls", get=lambda url, json_body=True: {"lookup": [{}]}) == "none"
    assert T.league_logo("mls") == ""


def test_the_tree_names_its_leagues_and_wears_their_marks_on_a_copy():
    T._states()["league-nfl"] = ("found", "abc", 0.0)
    tree = {"worlds": [{"id": "sports", "label": "Sports", "subtopics": [
        {"label": "NFL", "more": [{"label": "Philadelphia Eagles"}]},
        {"label": "American Football", "more": [{"label": "College Football"}, {"label": "Super Bowl"}]},
    ]}]}
    out = T.dress_follow_tree(tree)
    subs = out["worlds"][0]["subtopics"]
    assert subs[0]["league"] == "nfl"
    assert subs[0]["logo"] == "/api/team-logo/league-nfl.png?v=abc"
    assert "league" not in subs[0]["more"][0]
    assert "league" not in subs[1]
    assert subs[1]["more"][0]["league"] == "ncaaf"
    assert "league" not in subs[1]["more"][1]
    # The memoised tree is untouched.
    assert "league" not in tree["worlds"][0]["subtopics"][0]


def test_an_interest_wears_its_leagues_mark():
    import app as appmod

    T._states()["league-nba"] = ("found", "v1", 0.0)
    assert appmod._interest_logo("NBA") == "/api/team-logo/league-nba.png?v=v1"
    assert appmod._interest_logo("Technology") == ""


# --- the clients -------------------------------------------------------------

def _fn(name):
    return HTML.split("function " + name + "(", 1)[1].split("\n    }\n", 1)[0]


def test_the_web_sports_tab_is_circles_and_a_tap_opens_a_league():
    assert 'if(id === "sports") return sportsHTML(w);' in HTML
    assert 'sec("Leagues")' in _fn("sportsHTML") and 'sec("Sports")' in _fn("sportsHTML")
    cell = _fn("cell")
    assert "toggle(el)" in cell and "setLeague(" in cell
    assert "cell: cell" in HTML
    # A league's mark sits on the subject itself.
    assert "if(sub.logo && !map[sub.label.toLowerCase()])" in HTML


def test_each_sport_draws_its_own_picture_on_both_clients():
    for glyph in ("football", "boxing", "horse", "trophy", "rings", "swim", "shoe", "volleyball", "paddle"):
        assert f"    {glyph}:" in HTML, glyph
        assert f'"{glyph}"' in ICONS, glyph
    assert '"boxing"]' in HTML and '"boxing")' in DOOR
    # The NFL is American football's ball, never soccer's.
    assert '[/american football|\\bnfl\\b|super bowl|quarterback|college football/, "football"]' in HTML


def test_the_iphone_draws_the_circles_and_the_pills():
    assert "sportsView(w)" in DOOR and "struct SportCircle" in DOOR
    assert "var league: String? = nil" in API and "let interestLogos: [String]?" in API
    assert "struct InterestLogo" in SOCIAL and "var logo: String = \"\"" in SOCIAL


def test_the_web_pills_carry_their_logo():
    assert "interestLogoHTML(row) + escapeHtml(row.label)" in HTML
    assert "published.interest_logos" in HTML


# --- the review's fixes ------------------------------------------------------

def test_a_team_straight_under_a_league_subject_is_read_in_that_league(monkeypatch):
    """Production lists the NFL as a subject with its teams as its own
    children (no `under`): they still wear their approved logos."""
    import episode_logos as E

    asked = []
    monkeypatch.setattr(E, "enabled", lambda: True)
    monkeypatch.setattr(E, "_exists", lambda: True)

    class Held:
        def refresh_if_changed(self):
            pass

        def live(self):
            return True

    monkeypatch.setattr(E, "store", lambda: Held())
    monkeypatch.setattr(E, "for_team", lambda label, league="": asked.append((label, league)) or "/api/logo/x")
    tree = {"worlds": [{"id": "sports", "label": "Sports", "subtopics": [
        {"label": "NFL", "more": [{"label": "Philadelphia Eagles"}]},
        {"label": "Combat Sports", "more": [{"label": "Boxing"}]},
    ]}]}
    out = E.dress_follow_tree(tree)
    assert out["worlds"][0]["subtopics"][0]["more"][0]["logo"] == "/api/logo/x"
    # Under a subject that is no league nothing is asked: never guessed.
    assert asked == [("Philadelphia Eagles", "NFL")]


def test_a_bare_world_cup_is_no_leagues():
    assert T.league_of("World Cup") == ""
    assert T.league_of("FIFA World Cup") == "worldcup"


def test_health_counts_marks_apart_from_teams():
    before = T.describe()
    T.lookup_league("nhl", get=lambda url, json_body=True: {"lookup": [{}]})
    d = T.describe()
    assert d["kept"] == {} and d["since_boot"] == before["since_boot"]
    assert d["league_marks"]["kept"] == {"none": 1}
    assert d["league_marks"]["since_boot"]["asked"] == before["league_marks"]["since_boot"]["asked"] + 1


def test_a_preview_build_marks_leagues_without_opening_the_store(monkeypatch, tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "preview"))
    import build_preview as B

    monkeypatch.setenv("PREVIEW_LOGOS_DIR", str(tmp_path / "none"))
    monkeypatch.setattr(T, "store", lambda: (_ for _ in ()).throw(AssertionError("store opened")))
    tree = {"worlds": [{"id": "sports", "label": "Sports", "subtopics": [{"label": "NBA", "more": []}]}]}
    assert B.dress_follow_tree(tree)["worlds"][0]["subtopics"][0]["league"] == "nba"


def test_an_open_that_is_not_tennis_draws_no_tennis_ball():
    assert "open$" not in HTML.split("var WORD_ICONS", 1)[1].split("];", 1)[0]
    assert "open$" not in DOOR


def test_a_mark_sits_on_a_light_disc_inside_the_circle():
    assert ".ob-cell .ob-ico.ob-logo::before" in HTML
    assert "if lightDisc { Circle().fill(Color(hex: 0xF4EFE4)).padding(side * 0.09) }" in DOOR
    assert ".ob-cell.ob-on-dark .ob-ico.ob-logo::before{ display:none; }" in HTML


def test_a_pale_mark_keeps_the_dark_circle_and_a_dark_one_the_light_disc():
    import io

    from PIL import Image

    def png(colour):
        out = io.BytesIO()
        Image.new("RGBA", (20, 20), colour).save(out, "PNG")
        return out.getvalue()

    assert T.ground_for(png((255, 255, 255, 255))) == "dark"
    assert T.ground_for(png((10, 30, 90, 255))) == "light"
    assert T.ground_for(png((255, 255, 255, 0))) == "light"
    assert T.ground_for(b"not a png") == "light"


# --- §838: a sport opens, it is never followed whole ---------------------------

def test_a_circle_that_opens_has_no_check_and_a_sport_no_row_of_its_own():
    cell_html = _fn("cellHTML")
    assert '(opens ? "" : checkHTML())' in cell_html
    assert ".ob-check" not in _fn("cell")
    opened = _fn("openedHTML")
    # A sport followed before §838 keeps its row, so it can be let go.
    assert '(isLeague(w, label) || picked(label) ? rowHTML(label, w.label, w.id) : "")' in opened
    assert "if isLeague(w, league) || door.picked(league) { row(league, w.label, w.id) }" in DOOR
    assert "if !opens {" in DOOR.split("private func sportCell(", 1)[1].split("private var forYou", 1)[0]
