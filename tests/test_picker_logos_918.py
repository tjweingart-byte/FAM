"""MLS and motorsport logos in the topic picker (PROBLEMS.md §918,
COMPANY_LOGOS.md step 1).

The same TheSportsDB pipeline as every team's (§819): four more leagues,
their sides matched by name in code, approved once on /admin/episode-logos.
Drawn in the picker only: "Ferrari", "Mercedes" and "Audi" are carmakers
before they are teams, so these leagues never reach an episode's words.
"""
from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import categories as C
import episode_logos as TL
import followable_teams as FT
import topics as T

#: TheSportsDB's team lists on 2026-12-16 (names only), as `list/teams/<id>`
#: returned them for the four league ids in `TL.LEAGUES`.
THEIRS = {
    "mls": ["Philadelphia Union", "Sporting Kansas City", "Houston Dynamo", "DC United",
            "FC Dallas", "Vancouver Whitecaps", "Toronto FC", "Seattle Sounders",
            "CF Montréal", "Columbus Crew", "LA Galaxy", "Chicago Fire", "Portland Timbers",
            "Red Bull New York", "San Jose Earthquakes", "Real Salt Lake",
            "New England Revolution", "New York City FC", "Colorado Rapids", "Orlando City",
            "Atlanta United", "Minnesota United", "Los Angeles FC", "FC Cincinnati",
            "Inter Miami", "Nashville SC", "Charlotte FC", "Austin FC", "St. Louis City SC",
            "San Diego FC"],
    "f1": ["Scuderia Ferrari HP", "McLaren Formula 1 Team",
           "Mercedes-AMG PETRONAS Formula One Team", "Oracle Red Bull Racing",
           "Williams Racing", "Aston Martin Aramco Formula One Team", "MoneyGram Haas F1 Team",
           "BWT Alpine Formula One Team", "Audi Revolut F1 Team",
           "Visa Cash App Racing Bulls Formula One Team", "Cadillac Formula 1 Team"],
    "indycar": ["A. J. Foyt Enterprises", "Andretti Global", "Dale Coyne Racing",
                "Rahal Letterman Lanigan Racing", "Arrow McLaren SP",
                "Chip Ganassi Indycar Racing", "Team Penske Indycar", "Ed Carpenter Racing",
                "Juncos Hollinger Racing", "Meyer Shank Racing", "Dreyer & Reinbold Racing"],
    "nascar": ["Team Penske NASCAR", "Hendrick Motorsports", "Hyak Motorsports",
               "Richard Childress Racing", "Front Row Motorsports", "Joe Gibbs Racing",
               "Wood Brothers Racing", "Rick Ware Racing", "Spire Sports", "Kaulig Racing",
               "Garage 66", "Live Fast Motorsports", "Trackhouse Racing Team", "23XI Racing",
               "Legacy Motor Club", "RFK Racing", "Beard Motorsports", "Haas Factory Team"],
}
#: Not in TheSportsDB's IndyCar list that day: waits on /admin, as any miss.
NOT_LISTED = {("indycar", "prema racing")}


@pytest.fixture(autouse=True)
def tree():
    t = T.category_tree()
    C.apply_seed(t)
    TL._INDEX.update(at=0.0, names={}, nodes={})
    return t


@pytest.fixture
def client():
    import app

    with TestClient(app.app) as c:
        yield c


def _rows(league):
    return [{"idTeam": str(1000 + i), "strTeam": n, "strBadge": f"https://x/{i}.png"}
            for i, n in enumerate(THEIRS[league])]


def _approve(league, key):
    out = io.BytesIO()
    Image.new("RGBA", (256, 256), (20, 40, 200, 255)).save(out, "PNG")
    held = TL.store()
    held.put_file(league, key, key, {"idTeam": "1", "strTeam": key},
                  f"https://r2.thesportsdb.com/{league}/{key}.png", out.getvalue(), "image/png")
    held.decide(league, key, "approve")
    return TL.logo_for(league, key)["crc"]


def test_the_four_leagues_are_read_by_their_live_ids():
    assert {k: TL.LEAGUES[k] for k in TL.PICKER_ONLY} == {
        "mls": "4346", "f1": "4370", "indycar": "4373", "nascar": "4393"}
    assert TL.PICKER_ONLY <= set(TL.GROUPS)


@pytest.mark.parametrize("league", sorted(THEIRS))
def test_every_side_the_picker_lists_matches_exactly_one_row(league):
    ours = TL.our_teams()
    listed = {TL._key(n) for n in FT.PICKER_SEEDED[league]}
    assert {k for lg, k in ours if lg == league} == listed
    for m in TL.match(league, ours, _rows(league)):
        if (league, m.key) in NOT_LISTED:
            assert m.status == TL.STATUS_MISSING
            continue
        assert len(m.candidates) == 1, (m.key, m.candidates)
        assert m.status != TL.STATUS_AMBIGUOUS, m.key


def test_one_name_in_two_series_is_two_entries():
    ours = TL.our_teams()
    indy = {c["name"] for m in TL.match("indycar", ours, _rows("indycar"))
            if m.key == "team penske" for c in m.candidates}
    cup = {c["name"] for m in TL.match("nascar", ours, _rows("nascar"))
           if m.key == "team penske" for c in m.candidates}
    assert indy == {"Team Penske Indycar"} and cup == {"Team Penske NASCAR"}


def test_a_picker_team_is_read_only_under_its_own_league():
    _approve("nascar", "team penske")
    assert TL.for_team("Team Penske", "NASCAR").startswith("/api/logo/nascar/")
    assert TL.for_team("Team Penske", "IndyCar") == ""
    assert TL.for_team("Team Penske", "") == ""


def test_no_episode_is_matched_to_a_carmaker_or_a_surname():
    for league, key in (("f1", "ferrari"), ("f1", "mercedes"), ("f1", "audi"),
                        ("f1", "williams"), ("mls", "inter miami")):
        _approve(league, key)
    for text, category in (("Ferrari's new road car costs more than a house", "autos"),
                           ("Mercedes and Audi cut prices in China", "electric vehicles"),
                           ("Ferrari win at Monza", "formula 1"),
                           ("Inter Miami sign another star", "mls")):
        assert TL.subjects(text, category) == [], text
        assert TL.for_episode(text, category) == [], text


def test_the_follow_tree_gives_a_picker_team_its_logo(client):
    crc = _approve("f1", "ferrari")
    tree = client.get("/api/follow/tree").json()
    found = [m for w in tree["worlds"] for s in w["subtopics"] for m in s.get("more", [])
             if m["label"] == "Ferrari"]
    assert found and all(m.get("logo") == TL.url_for("f1", "ferrari", crc) for m in found)
