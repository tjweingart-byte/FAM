"""Company logos in the topic picker (PROBLEMS.md §927, COMPANY_LOGOS.md).

The owner, 2026-12-16: company logos in the picker only, from Wikimedia
Commons through Wikidata. Which item a company is comes from the committed
table, never a search; every file waits for a person; staging fetches
nothing; an episode never wears one. No network here: Wikidata's and
Commons' answers are recorded shapes, the files drawn with Pillow.
"""
from __future__ import annotations

import asyncio
import csv
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import categories as C
import company_logos as CL
import episode_logos as TL
import subject_icons
import topics as T

ROOT = Path(__file__).resolve().parent.parent


def _png(colour=(0, 0, 0, 255), size=512) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", (size, size), colour).save(out, "PNG")
    return out.getvalue()


def _entity(qid, label, *claims):
    return {"id": qid, "labels": {"en": {"value": label}},
            "claims": {"P154": list(claims)}}


def _claim(name, rank="normal", ended=False):
    c = {"rank": rank, "mainsnak": {"datavalue": {"value": name}}}
    if ended:
        c["qualifiers"] = {"P582": [{}]}
    return c


TABLE = [
    {"key": "apple", "label": "Apple", "heading": "Big Tech", "name": "Apple",
     "qid": "Q312", "status": "proposed"},
    {"key": "target", "label": "Target", "heading": "Retail E Commerce",
     "name": "Target", "qid": "Q1046951", "status": "proposed"},
    {"key": "nologo", "label": "Nologo", "heading": "Big Tech", "name": "Nologo",
     "qid": "Q9", "status": "no-logo"},
    {"key": "unsure", "label": "Unsure", "heading": "Big Tech", "name": "Unsure",
     "qid": "", "status": "check"},
    {"key": "hacking", "label": "Hacking", "heading": "Cybersecurity", "name": "Hacking",
     "qid": "", "status": "none"},
]
ENTITIES = {
    "Q312": _entity("Q312", "Apple Inc.", _claim("Apple logo black.svg")),
    "Q1046951": _entity("Q1046951", "Target Corporation", _claim("Target logo.svg")),
    "Q9": _entity("Q9", "Nologo Inc."),
}


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    import spend_guard
    import wikimedia

    path = tmp_path / "company_qids.csv"
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(TABLE[0]))
        w.writeheader()
        w.writerows(TABLE)
    monkeypatch.setattr(CL, "TABLE", path)
    monkeypatch.setattr(CL, "_TABLE", {})
    monkeypatch.setattr(CL, "_READ", [False])
    monkeypatch.setattr(wikimedia, "ENABLED_OVERRIDE", True)
    monkeypatch.setitem(spend_guard._STATE, "enabled", False)  # noqa: SLF001
    asked = {"wikidata": 0, "commons": 0, "files": [], "timeouts": set(), "fail": False}

    def send(method, url, params=None, timeout=None, **_):
        asked["timeouts"].add(timeout)
        if url == wikimedia.WIKIDATA_API:
            asked["wikidata"] += 1
            if asked["fail"]:
                return 503, None
            return 200, {"entities": {q: ENTITIES[q] for q in params["ids"].split("|")}}
        asked["commons"] += 1
        files = [t[5:] for t in params["titles"].split("|")]
        return 200, {"query": {"pages": {str(i): {
            "title": "File:" + f, "imageinfo": [{"extmetadata": {
                "LicenseShortName": {"value": "Public domain"}}}]}
            for i, f in enumerate(files)}}}

    async def download(url):
        asked["files"].append(url)
        return _png()

    monkeypatch.setattr(wikimedia, "_send", send)
    monkeypatch.setattr(CL, "_download", download)
    t = T.category_tree()
    C.apply_seed(t)
    return asked


def _run():
    return asyncio.run(CL.refresh(pause=0))


def test_only_a_row_with_an_id_a_person_can_approve_is_read():
    assert sorted(CL.table()) == ["apple", "nologo", "target"]


def test_the_logo_is_the_preferred_or_the_newest_current_file():
    assert CL.logo_file(_entity("Q", "x", _claim("old.svg"), _claim("new.svg"))) == "new.svg"
    assert CL.logo_file(_entity("Q", "x", _claim("a.svg", "preferred"),
                                _claim("b.svg"))) == "a.svg"
    assert CL.logo_file(_entity("Q", "x", _claim("now.svg"),
                                _claim("gone.svg", ended=True))) == "now.svg"
    assert CL.logo_file(_entity("Q", "x", _claim("bad.svg", "deprecated"))) == ""
    assert CL.logo_file({}) == ""


def test_a_refresh_stores_every_file_pending_and_nothing_live(world):
    done = _run()
    assert done["ran"] and done["leagues"][CL.GROUP]["stored"] == 2
    held = TL.store()
    apple = held.get(CL.GROUP, "apple")
    assert apple.status == TL.STATUS_PENDING
    # The approver sees which item and what licence.
    assert apple.sportsdb_id == "Q312"
    assert apple.sportsdb_name == "Apple Inc. · Public domain"
    assert apple.source_url == CL.file_url("Apple logo black.svg")
    assert "width=512" in apple.source_url
    assert TL.logo_for(CL.GROUP, "apple") is None
    # One Wikidata request for these ids, one Commons request for every
    # file, each given the background's time, not the reference look's 2 s.
    assert world["wikidata"] == 1 and world["commons"] == 1
    assert world["timeouts"] == {CL.TIMEOUT_SECONDS}


def test_no_logo_statement_is_missing_never_a_guess(world):
    _run()
    row = TL.store().get(CL.GROUP, "nologo")
    assert row.status == TL.STATUS_MISSING and not row.has_image
    assert row.reason == CL.NO_LOGO
    assert TL.store().get(CL.GROUP, "unsure") is None
    assert not any("nologo" in u for u in world["files"])


def test_an_unchanged_file_is_not_downloaded_again(world):
    _run()
    TL.store().decide(CL.GROUP, "apple", "approve")
    world["files"].clear()
    done = _run()
    assert world["files"] == []
    assert done["leagues"][CL.GROUP]["unchanged"] == 2


def test_a_blocked_company_is_never_fetched_again(world):
    _run()
    TL.store().decide(CL.GROUP, "apple", "block")
    ENTITIES["Q312"]["claims"]["P154"].append(_claim("Apple rebrand.svg"))
    try:
        world["files"].clear()
        _run()
    finally:
        ENTITIES["Q312"]["claims"]["P154"].pop()
    assert world["files"] == []
    assert TL.store().get(CL.GROUP, "apple").status == TL.STATUS_BLOCKED


def test_staging_fetches_nothing(world, monkeypatch):
    import spend_guard

    monkeypatch.setitem(spend_guard._STATE, "enabled", True)  # noqa: SLF001
    ok, why = CL.configured()
    assert not ok and "staging" in why
    assert _run() == {"ran": False, "why": why}
    assert world["wikidata"] == world["commons"] == 0 and world["files"] == []


def test_ids_are_asked_a_few_at_a_time(world, monkeypatch):
    monkeypatch.setattr(CL, "IDS_PER_CALL", 2)
    _run()
    assert world["wikidata"] == 2


def test_a_failed_read_is_tried_again_soon_not_in_a_week(world):
    world["fail"] = True
    done = _run()
    assert done["failed"] and done["errors"]
    held = TL.store()
    assert CL.due(held)
    assert held.get(CL.GROUP, "apple") is None
    world["fail"] = False
    _run()
    assert not CL.due(held)


def test_a_company_run_never_puts_the_teams_week_off(world):
    _run()
    held = TL.store()
    assert held.last_team_run() is None
    assert TL.due(held)
    assert CL.last_run(held) and not CL.due(held)


def test_the_picker_draws_an_approved_company_under_its_own_heading(world):
    import app

    _run()
    TL.store().decide(CL.GROUP, "apple", "approve")
    crc = TL.logo_for(CL.GROUP, "apple")["crc"]
    assert CL.for_company("Apple", "Big Tech") == TL.url_for(CL.GROUP, "apple", crc)
    # The same word under another heading is not the company.
    assert CL.for_company("Apple", "Agriculture Food Supply") == ""
    # Pending is never drawn.
    assert CL.for_company("Target", "Retail E Commerce") == ""
    # The follow tree, in production's two shapes: straight under the
    # heading (Big Tech's companies), and `under` an Industries heading.
    tree = {"worlds": [{"label": "Technology", "subtopics": [
        {"label": "Big Tech", "more": [{"label": "Apple"}, {"label": "Tech Earnings"}]}]},
        {"label": "Business", "subtopics": [{"label": "Industries", "more": [
            {"label": "Target", "under": "Retail E Commerce"},
            {"label": "Apple", "under": "Agriculture Food Supply"}]}]}]}
    TL.store().decide(CL.GROUP, "target", "approve")
    dressed = TL.dress_follow_tree(tree)
    more = [m for w in dressed["worlds"] for s in w["subtopics"] for m in s["more"]]
    assert [m.get("logo", "") for m in more] == [
        CL.for_company("Apple", "Big Tech"), "",
        CL.for_company("Target", "Retail E Commerce"), ""]
    assert all(more[i]["logo"] for i in (0, 2))
    with TestClient(app.app) as c:
        got = c.get(TL.url_for(CL.GROUP, "apple", crc))
        assert got.status_code == 200 and got.headers["content-type"] == "image/png"


def test_a_white_mark_sits_on_the_dark_disc(world, monkeypatch):
    async def white(url):
        return _png((255, 255, 255, 255))

    monkeypatch.setattr(CL, "_download", white)
    _run()
    TL.store().decide(CL.GROUP, "apple", "approve")
    assert CL.ground_of("Apple") == "dark"
    assert CL.ground_of("Target") == "light"     # pending: no ground asked
    tree = {"worlds": [{"label": "Technology", "subtopics": [
        {"label": "Big Tech", "more": [{"label": "Apple"}]}]}]}
    (apple,) = TL.dress_follow_tree(tree)["worlds"][0]["subtopics"][0]["more"]
    assert apple["logo"] and apple["logo_ground"] == "dark"


def test_no_episode_wears_a_company_logo(world):
    _run()
    TL.store().decide(CL.GROUP, "apple", "approve")
    for text, category in (("Apple's new iPhone sells out", "big tech"),
                           ("Target cuts prices before Christmas", "retail e commerce")):
        assert TL.for_episode(text, category) == []


def test_every_company_the_picker_lists_has_a_row_in_the_committed_table():
    """The guard (COMPANY_LOGOS.md step 4): a company added to the tree gets
    its row, with an id or the reason it has none."""
    with open(ROOT / "docs" / "icon-audit-after.csv", encoding="utf-8") as fh:
        audit = {subject_icons.norm(r["label"]) for r in csv.DictReader(fh)
                 if r["type"] == "company"}
    with open(ROOT / "data" / "company_qids.csv", encoding="utf-8") as fh:
        rows = {r["key"]: r for r in csv.DictReader(fh)}
    assert audit - set(rows) == set()
    for key, r in rows.items():
        assert r["status"] in ("proposed", "checked", "no-logo", "check", "none"), key
        assert bool(r["qid"]) == (r["status"] not in ("check", "none")), key
