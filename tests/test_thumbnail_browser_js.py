"""The thumbnail browser's logic (§923, `admin_ui/thumb_logic.js`), run in
node: branch roll-up, search, every sort, the seeded shuffle, the gate's
sentences (the same as the server's, word for word) and best matches."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import thumbnail_library as lib  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGIC = os.path.join(ROOT, "admin_ui", "thumb_logic.js")

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

#: Sport > american football > college football / nfl; Sport > basketball >
#: nba; Sport > college sports > college football conferences > acc;
#: Technology > ai.
TREE = {"facets": [
    {"id": "sports", "label": "Sport", "children": [
        {"id": "american football", "label": "american football", "children": [
            {"id": "college football", "label": "college football", "children": []},
            {"id": "nfl", "label": "nfl", "children": []}]},
        {"id": "basketball", "label": "basketball", "children": [
            {"id": "nba", "label": "nba", "children": []}]},
        {"id": "college sports", "label": "college sports", "children": [
            {"id": "conferences", "label": "conferences", "children": [
                {"id": "acc", "label": "acc", "children": []}]}]}]},
    {"id": "tech", "label": "Technology", "children": [
        {"id": "ai", "label": "ai", "children": []}]}]}


def run(body: str):
    prog = (f"const T = require({json.dumps(LOGIC)});\n"
            f"const TREE = {json.dumps(TREE)};\n"
            "const idx = T.index(TREE);\n"
            f"const out = (function () {{ {body} }})();\n"
            "process.stdout.write(JSON.stringify(out));")
    got = subprocess.run(["node", "-e", prog], capture_output=True, text=True)
    assert got.returncode == 0, got.stderr
    return json.loads(got.stdout)


def item(i, title, used=(), origin=None, created=None, hue=None, sat=None, light=None):
    return {"id": i, "title": title, "used_by": list(used), "origin_category_id": origin,
            "created_at": created, "hue": hue, "saturation": sat, "lightness": light}


def test_the_rail_is_facets_and_level_one_only():
    rail = run("return idx.rail;")
    assert rail == [{"id": "sports", "kids": ["american football", "basketball", "college sports"]},
                    {"id": "tech", "kids": ["ai"]}]


def test_a_level_three_picture_rolls_up_to_its_level_one_branch():
    items = [item("a", "img_0412", used=["acc"]),
             item("b", "old", origin="college football"),
             item("c", "lost"),
             item("d", "both", used=["nba", "ai"])]
    got = run(f"const it = {json.dumps(items)}; it.forEach(x => T.place(x, idx.info));"
              "return it.map(x => Object.keys(x._in).sort());")
    assert got == [["college sports", "sports"], ["american football", "sports"],
                   ["unused"], ["ai", "basketball", "sports", "tech"]]
    counts = run(f"const it = {json.dumps(items)}; it.forEach(x => T.place(x, idx.info));"
                 "return T.counts(it);")
    assert counts["sports"] == 3 and counts["unused"] == 1 and counts["all"] == 4


def test_search_finds_a_picture_by_the_name_of_who_wears_it():
    items = [item("a", "img_0412.png", used=["nba"]), item("b", "Stadium at night")]
    got = run(f"const it = {json.dumps(items)}; it.forEach(x => T.place(x, idx.info));"
              "const f = q => it.filter(x => T.matches(x, T.words(q))).map(x => x.id);"
              "return [f('NBA'), f('stad nig'), f('stadium nba'), f('')];")
    assert got == [["a"], ["b"], [], ["a", "b"]]


def test_a_to_z_puts_numbers_in_natural_order():
    items = [item("a", "Game 10"), item("b", "game 2"), item("c", "Apple")]
    got = run(f"return T.sort({json.dumps(items)}, 'az', 0).map(x => x.title);")
    assert got == ["Apple", "game 2", "Game 10"]


def test_dates_sort_both_ways_with_undated_last():
    items = [item("a", "a", created=100), item("b", "b"), item("c", "c", created=300)]
    got = run(f"const it = {json.dumps(items)};"
              "return [T.sort(it, 'new', 0).map(x => x.id), T.sort(it, 'old', 0).map(x => x.id)];")
    assert got == [["c", "a", "b"], ["a", "c", "b"]]


def test_colour_sorts_as_the_server_does():
    colours = [lib.colour_fields(*c) for c in
               ((128, 128, 128), (30, 30, 220), (110, 10, 10), (250, 250, 250), (220, 30, 30))]
    items = [dict(item(str(i), str(i)), **{k: c[k] for k in ("hue", "saturation", "lightness")})
             for i, c in enumerate(colours)] + [item("x", "no colour")]
    got = run(f"return T.sort({json.dumps(items)}, 'color', 0).map(x => x.id);")
    want = [str(i) for i, _ in sorted(enumerate(colours), key=lambda p: lib.colour_key(p[1]))] + ["x"]
    assert got == want
    assert got[:2] == ["4", "2"]          # red light to dark, then blue, then neutrals


def test_the_shuffle_is_stable_for_a_seed_and_differs_between_seeds():
    items = [item(f"id{i}", f"t{i}") for i in range(40)]
    got = run(f"const it = {json.dumps(items)};"
              "const o = s => T.sort(it, 'random', s).map(x => x.id);"
              "const sub = T.sort(it.filter((x, i) => i % 2), 'random', 7).map(x => x.id);"
              "return [o(7), o(7), o(8), sub];")
    assert got[0] == got[1] and got[0] != got[2]
    # Filtering keeps the order of what is left: searching never reshuffles.
    assert got[3] == [i for i in got[0] if int(i[2:]) % 2]


@pytest.mark.parametrize("code,measured", [
    ("too_large", {"bytes": int(9.2 * 1024 * 1024)}),
    ("wrong_type", {"type": "GIF"}),
    ("wrong_type", {"type": "SVG"}),
    ("wrong_type", {"type": "animated WebP"}),
    ("unreadable", {}),
    ("wrong_aspect", {"width": 1000, "height": 1000}),
    ("too_small", {"width": 320, "height": 240}),
])
def test_the_browser_says_exactly_what_the_server_says(code, measured):
    got = run(f"return T.message({json.dumps(code)}, {json.dumps(measured)}, {json.dumps(lib.SPEC)});")
    assert got == lib.message(code, measured)


def test_the_browser_sniffs_as_the_server_does():
    import io

    from PIL import Image

    samples = {}
    for fmt in ("PNG", "JPEG", "WEBP", "GIF", "BMP", "TIFF"):
        out = io.BytesIO()
        Image.new("RGB", (8, 6)).save(out, fmt)
        samples[fmt] = list(out.getvalue()[:1024])
    samples["SVG"] = list(b"<svg xmlns='http://www.w3.org/2000/svg'/>")
    samples["junk"] = list(b"hello")
    got = run(f"const s = {json.dumps(samples)}; const o = {{}};"
              "for (const k in s) o[k] = T.sniff(s[k]); return o;")
    assert got == {k: lib.sniff(bytes(v)) for k, v in samples.items()}


def test_best_matches_rank_by_closeness_with_a_reason():
    items = [
        item("parent", "Gridiron", used=["american football"]),
        item("sibling", "Pro", used=["nfl"]),
        item("history", "Old one"),
        item("facet", "Sport", used=["sports"]),
        item("name", "Football boots", used=["ai"]),
        item("branch", "Old college shot", origin="college football"),
        item("other", "Robots", used=["ai"]),
        item("current", "Now", used=["college football"]),
    ]
    history = [{"thumbnail_id": "current", "previous_thumbnail_id": "history"}]
    got = run(f"const it = {json.dumps(items)}; it.forEach(x => T.place(x, idx.info));"
              f"return T.best('college football', it, idx.info, {json.dumps(history)}, 'current')"
              ".map(p => [p.item.id, p.score, p.why]);")
    ids = [g[0] for g in got]
    assert "current" not in ids and "other" not in ids
    assert ids[0] == "parent"
    # A sibling's picture is also in the same branch and facet (+5 each),
    # so it ties "used here before" at 90; the tie goes to more wearers.
    scores = {g[0]: g[1] for g in got}
    assert scores["sibling"] == scores["history"] == 90
    assert ids[1:3] == ["sibling", "history"]
    reasons = {g[0]: g[2] for g in got}
    assert reasons["parent"] == "Parent: american football"
    assert reasons["sibling"] == "Sibling: nfl"
    assert reasons["name"] == "Name match: football"
    assert reasons["facet"] == "Ancestor: Sport"
    assert reasons["history"] == "Used here before"


def test_extra_reasons_add_five_and_ties_go_to_more_users():
    items = [
        item("sib", "Pro", used=["nfl"]),                               # sibling (+ branch + facet)
        item("sibname", "College pro", used=["nfl"]),                  # sibling + name + ...
        item("wide", "Pro", used=["nfl", "nba", "ai"], created=1),
    ]
    got = run(f"const it = {json.dumps(items)}; it.forEach(x => T.place(x, idx.info));"
              "return T.best('college football', it, idx.info, [], '').map(p => [p.item.id, p.score]);")
    scores = dict(got)
    assert scores["sibname"] == scores["sib"] + 5
    assert [g[0] for g in got][0] == "sibname"
    # Same score as "sib"; worn by more categories, so it goes first.
    assert scores["wide"] == scores["sib"]
    ids = [g[0] for g in got]
    assert ids.index("wide") < ids.index("sib")


def test_best_matches_show_at_most_eight_and_nothing_unrelated():
    items = [item(f"n{i}", f"nfl {i}", used=["nfl"]) for i in range(12)] + [item("x", "Robots", used=["ai"])]
    got = run(f"const it = {json.dumps(items)}; it.forEach(x => T.place(x, idx.info));"
              "return T.best('college football', it, idx.info, [], '').map(p => p.item.id);")
    assert len(got) == 8 and "x" not in got
