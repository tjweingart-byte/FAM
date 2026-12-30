"""The ad agent, phase 1 (§1006): clips, the Judge, and a run's limits.

The two rules pinned hardest: a run stops at its hour or its token ceiling,
whichever comes first, saves, and is carried on without repeating a model
call; and the exclusion list comes before scoring, for every caller. Beside
them: who made a clip never reaches a model, a list is never padded, and
with no Judge the page ranks by numbers and says so.
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import ad_candidates as AC  # noqa: E402
import ad_judge as J  # noqa: E402
import ad_store  # noqa: E402
import app as appmod  # noqa: E402
import config  # noqa: E402
import run_budget as RB  # noqa: E402
from agents import models, names, roster, rulebooks  # noqa: E402

NOW = 1_798_600_000.0
RULES = ROOT / "docs" / "agent_rules"
PROPOSAL = ROOT / "docs" / "agent_rule_proposals" / "judge.md"


def setting(monkeypatch, **values):
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, **values))


@pytest.fixture
def held():
    return ad_store.store()


def put(held, code, **kw):
    base = dict(url=f"https://www.instagram.com/reel/{code}/", kind="attention",
                caption="A dog opens the fridge by itself", handle="clip.maker",
                likes="50K", shares="4,000", posted="2026-12", watched=True, who="b", now=NOW)
    base.update(kw)
    return AC.add(held, **base)


def scores(count, **kw):
    row = dict.fromkeys(J.QUESTIONS, "good")
    row.update(reason="A surprise anybody would stop for.", **kw)
    return J.Scores(scores=[J.Score(clip=f"c{i}", **row) for i in range(1, count + 1)])


def judge(value=None, status="ok", used=9000, sent=True):
    """A fake `models.ask`. `value` may be a function of the request."""
    seen = []

    async def ask(request):
        seen.append(request)
        count = len(re.findall(r"^c\d+$", request.material[0][1], re.M))
        out = value(request, len(seen)) if callable(value) else value or scores(count)
        return SimpleNamespace(ok=status == "ok", status=status, reason="why", sent=sent,
                               value=out if status == "ok" else None, model="m", cost_usd=0.003,
                               usage={"input_tokens": used} if used is not None else {})
    return ask, seen


def go(held, ask=None, clock=time.monotonic, steps=None, **take):
    """One press of the button: `(status, run row, why)`."""
    run, why = held.take_run(time.time(), **take)
    if run is None:
        return None, held.latest_run(), why
    status = asyncio.run(RB.carry(held, run["id"], run["claim"], run["state"],
                                  steps or J.steps(held, ask), used_seconds=run["seconds"],
                                  used_tokens=run["tokens"], clock=clock))
    return status, held.latest_run(), ""


def shortlist(row):
    return row["state"]["done"]["shortlist"]


# ------------------------------------------------- the hour and the ceiling

class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_a_run_stops_at_its_hour_says_what_is_left_and_carries_on(held):
    clock, ran = Clock(), []

    def step(name, minutes):
        async def do(run):
            ran.append(name)
            clock.now += minutes * 60
            return name
        return name, f"doing {name}", do

    steps = [step("one", 40), step("two", 25), step("three", 5)]
    status, row, _ = go(held, steps=steps, clock=clock)
    assert status == RB.STOPPED and ran == ["one", "two"]
    assert "60 minutes" in row["note"] and "doing three" in row["note"]
    assert "doing two" not in row["note"]
    # The next run: a fresh hour, and nothing done twice.
    status, row, _ = go(held, steps=steps, clock=clock)
    assert status == RB.FINISHED and ran == ["one", "two", "three"]
    assert row["sittings"] == 2 and row["earlier_seconds"] == pytest.approx(65 * 60)


def test_a_step_that_hangs_is_cut_off_at_the_hour(held, monkeypatch):
    setting(monkeypatch, ad_run_minutes=0.002)

    async def hangs(run):
        await asyncio.sleep(30)

    began = time.monotonic()
    status, row, _ = go(held, steps=[("one", "doing one", hangs)])
    assert status == RB.STOPPED and "doing one" in row["note"]
    assert time.monotonic() - began < 10


def test_a_steps_own_timeout_is_a_failure_not_the_hour(held):
    async def times_out(run):
        raise TimeoutError("its own")

    assert go(held, steps=[("one", "doing one", times_out)])[0] == RB.FAILED


def test_no_setting_makes_the_hour_longer(monkeypatch):
    for asked, got in ((60, 3600), (30, 1800), (600, 3600), (0, 3600), (float("nan"), 3600)):
        setting(monkeypatch, ad_run_minutes=asked)
        assert RB.limits()[0] == got


def test_a_call_that_does_not_fit_the_ceiling_is_never_sent(held, monkeypatch):
    put(held, "AAAAAA")
    setting(monkeypatch, ad_run_tokens=5000)
    ask, seen = judge()
    status, row, _ = go(held, ask)
    assert status == RB.STOPPED and not seen
    assert "5,000" in row["note"] and "the Judge's one call" in row["note"]
    assert row["tokens"] == 0
    # The next run, with room: the first step is not done again.
    setting(monkeypatch, ad_run_tokens=40_000)
    status, row, _ = go(held, ask)
    assert status == RB.FINISHED and len(seen) == 1 and row["tokens"] == 9000


def test_the_retry_is_held_to_the_ceiling_too(held, monkeypatch):
    put(held, "AAAAAA")
    setting(monkeypatch, ad_run_tokens=16_000)
    ask, seen = judge(lambda request, n: scores(2) if n == 1 else scores(1))
    status, row, _ = go(held, ask)
    assert status == RB.STOPPED and len(seen) == 1
    # Carried on with a fresh ceiling: the first answer is read, not re-asked.
    status, row, _ = go(held, ask)
    assert status == RB.FINISHED and len(seen) == 2 and shortlist(row)["judged"]


def test_a_call_never_outlasts_the_hour(held):
    put(held, "AAAAAA")
    clock = Clock()
    ask, seen = judge()
    steps = J.steps(held, ask)

    async def slow(run):
        clock.now += 3590
        return await steps[0][2](run)

    go(held, steps=[(steps[0][0], steps[0][1], slow)] + steps[1:], clock=clock)
    assert 0 < seen[0].timeout <= 10


def test_a_call_nobody_can_price_is_charged_at_its_worst(held):
    put(held, "AAAAAA")
    ask, seen = judge(status="timeout", used=None)
    status, row, _ = go(held, ask)
    assert status == RB.FINISHED and len(seen) == 2      # one call and one retry
    calls = row["state"]["calls"]
    assert row["tokens"] == calls["first"]["tokens"] \
        + calls["second"]["tokens"]
    assert row["tokens"] >= 2 * config.settings.ad_judge_max_tokens
    # One that never left costs nothing.
    b = RB.Budget(60, 100)
    b.reserve(80)
    b.settle(80, RB.tokens_used(SimpleNamespace(sent=False)))
    assert b.used_tokens == 0


def test_the_reservation_covers_everything_that_is_sent():
    for text in ("plain English words, forty of them or so", "数字と絵文字", "🙂🙂🙂", ""):
        # Never fewer than a tokenizer would count: about four letters each
        # in English, up to one a byte elsewhere.
        assert RB.most_tokens(text) >= len(text) / 4
    assert RB.most_tokens("🙂") >= 4
    # Marks and digits are a token each at worst, as in the schema's JSON.
    assert RB.most_tokens('{"a":[1,2]}') >= 10


# --------------------------------------------- cut off, and carried on

def test_killed_after_the_answer_it_is_read_back_never_asked_again(held):
    """The process dies the moment the answer is saved."""
    put(held, "AAAAAA")
    ask, seen = judge()
    steps = J.steps(held, ask)

    async def dies(run):
        raise SystemExit

    run, _ = held.take_run(time.time())
    broken = steps[:1] + [(steps[1][0], steps[1][1], _then(steps[1][2], dies))] + steps[2:]
    with pytest.raises(SystemExit):
        asyncio.run(RB.carry(held, run["id"], run["claim"], run["state"], broken))
    row = held.latest_run()
    assert row["status"] == RB.RUNNING and len(seen) == 1
    # Somebody else's until it has been quiet long enough.
    assert held.take_run(time.time())[0] is None
    later = time.time() + ad_store.QUIET_SECONDS + 1
    run, _ = held.take_run(later)
    assert run["tokens"] == 9000 and run["sittings"] == 1      # the same sitting
    assert asyncio.run(RB.carry(held, run["id"], run["claim"], run["state"], steps,
                                used_tokens=run["tokens"])) == RB.FINISHED
    assert len(seen) == 1 and shortlist(held.latest_run())["judged"]


def _then(step, after):
    async def do(run):
        await step(run)
        await after(run)
    return do


def test_killed_in_the_middle_of_a_call_it_waits_for_a_person(held):
    put(held, "AAAAAA")
    asked = []

    async def dies(request):
        asked.append(request)
        raise SystemExit

    run, _ = held.take_run(time.time())
    with pytest.raises(SystemExit):
        asyncio.run(RB.carry(held, run["id"], run["claim"], run["state"], J.steps(held, dies)))
    paid = held.latest_run()["tokens"]
    assert paid >= config.settings.ad_judge_max_tokens      # on the books already
    ask, seen = judge()
    later = time.time() + ad_store.QUIET_SECONDS + 1
    run, _ = held.take_run(later)
    assert asyncio.run(RB.carry(held, run["id"], run["claim"], run["state"], J.steps(held, ask),
                                used_tokens=run["tokens"])) == RB.WAITING
    assert not seen
    # Pressing the button again asks nothing either.
    status, _row, why = go(held, ask)
    assert status is None and "only when you say so" in why and not seen
    status, row, _ = go(held, ask, ask_again=True)
    assert status == RB.FINISHED and len(seen) == 1
    assert row["tokens"] == paid + 9000                     # the lost one stays paid for


def test_a_restart_says_so_at_once(held):
    put(held, "AAAAAA")

    async def scenario():
        run, _ = held.take_run(time.time())
        started = asyncio.Event()

        async def hangs(run_):
            started.set()
            await asyncio.sleep(60)

        task = asyncio.create_task(RB.carry(held, run["id"], run["claim"], run["state"],
                                            [("one", "doing one", hangs)]))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(scenario())
    assert held.latest_run()["status"] == RB.INTERRUPTED
    assert held.take_run(time.time())[0] is not None        # no wait


def test_the_page_offers_to_carry_on_a_run_whose_server_died(held):
    held.take_run(time.time())
    assert J.view(held)["run"]["status"] == RB.RUNNING
    dead = J.view(held, time.time() + ad_store.QUIET_SECONDS + 1)["run"]
    assert dead["status"] == RB.INTERRUPTED and "died" in dead["note"]


def test_a_run_taken_over_cannot_be_written_by_the_slow_one(held):
    first, _ = held.take_run(time.time())
    assert held.take_run(time.time())[0] is None
    second, _ = held.take_run(time.time() + ad_store.QUIET_SECONDS + 1)
    assert second["id"] == first["id"]
    args = dict(status=RB.FINISHED, state={}, seconds=1, tokens=1)
    assert held.save_run(first["id"], first["claim"], **args) is False
    assert held.save_run(second["id"], second["claim"], **args) is True


def test_a_live_run_is_never_taken_for_a_dead_one():
    """One call is the longest a run is silent, so it ends before the quiet does."""
    assert J.MOST_SECONDS < ad_store.QUIET_SECONDS


# ------------------------------------------- the exclusion list comes first

@pytest.mark.parametrize("key", list(AC.EXCLUSIONS))
def test_an_excluded_clip_never_reaches_the_judge(held, key):
    put(held, "GOODONE")
    put(held, "BADONE1", caption="The best clip of the year zebra", exclusions=[key],
        likes="90M", shares="9M")
    ask, seen = judge()
    _status, row, _ = go(held, ask)
    assert len(seen) == 1 and "zebra" not in seen[0].material[0][1]
    short = shortlist(row)
    assert [e["id"] for e in short["attention"]] == ["ig:GOODONE"]
    assert AC.EXCLUSIONS[key] in short["dropped"]["ig:BADONE1"]


def test_the_call_itself_refuses_a_clip_that_is_not_ready(held):
    bad = put(held, "BADONE1", exclusions=["injury"])
    unwatched = AC.add(held, url="instagram.com/p/NOBODY1", kind="attention", caption="x", now=NOW)
    for clip in (bad, unwatched):
        with pytest.raises(ValueError, match="may not be scored"):
            J.request([clip], NOW, {})


def test_a_clip_excluded_while_a_run_waits_is_gone_from_it(held, monkeypatch):
    put(held, "GOODONE")
    put(held, "LATEONE", caption="zebra")
    ask, seen = judge()
    setting(monkeypatch, ad_run_tokens=1000)
    assert go(held, ask)[0] == RB.STOPPED
    AC.check(held, "ig:LATEONE", ["children"], "b")
    setting(monkeypatch, ad_run_tokens=40_000)
    assert go(held, ask)[0] == RB.FINISHED
    assert "zebra" not in seen[0].material[0][1]
    # And one excluded after the run is not offered on the page.
    AC.check(held, "ig:GOODONE", ["politics"], "b")
    assert J.view(held)["shortlist"]["attention"] == []


def test_nobody_watched_it_so_it_is_held(held):
    clip = AC.add(held, url="https://instagram.com/p/NOBODY1/?igsh=abc", kind="attention",
                  caption="A dog", likes=90000, now=NOW)
    assert AC.state_of(clip)[0] == AC.HELD
    assert AC.choose([clip], NOW)[0] == []


def test_words_hold_a_clip_and_never_clear_one(held):
    clip = put(held, "WORDS01", caption="He was injured on the last run")
    assert AC.state_of(clip)[0] == AC.HELD and AC.suggests(clip) == ["injury"]
    clip = AC.check(held, "ig:WORDS01", [], "b")
    assert AC.state_of(clip)[0] == AC.READY
    # A new caption is looked at afresh, whatever was cleared in the old one.
    clip = put(held, "WORDS01", caption="Vote for the injured skier")
    assert AC.suggests(clip) == ["politics", "injury"] and AC.state_of(clip)[0] == AC.HELD
    # Even when they hint at what was cleared before: those words were not seen.
    AC.check(held, "ig:WORDS01", [], "b")
    clip = put(held, "WORDS01", caption="She was injured by the lift")
    assert AC.suggests(clip) == ["injury"] and AC.state_of(clip)[0] == AC.HELD
    # Part of a word is not a word.
    assert not AC.suggests({"caption": "A skilled deadline voter-free grandson"})


def test_pasting_an_excluded_clip_again_does_not_clear_it(held):
    put(held, "BADONE1", exclusions=["sexual"])
    clip = put(held, "BADONE1", likes="60K")
    assert AC.state_of(clip)[0] == AC.EXCLUDED and len(clip["readings"]) == 2


def test_a_clip_the_judge_calls_unsafe_is_dropped_not_marked_down(held):
    put(held, "AAAAAA")
    ask, _ = judge(scores(1, brand_safe="no"))
    short = shortlist(go(held, ask)[1])
    assert not short["attention"] and "not brand safe" in short["dropped"]["ig:AAAAAA"]


# ------------------------------------------------------- what the Judge reads

def test_who_made_a_clip_never_reaches_the_judge(held):
    put(held, "AAAAAA", handle="@jane.roe_ski", happens="Jane Roe falls over the finish line",
        caption="Jane Roe and jane.roe_ski does it again, follow @other.person or mail me@x.com, 415-555-0100")
    ask, seen = judge()
    go(held, ask)
    text = seen[0].material[0][1]
    for leaked in ("jane.roe", "Jane Roe", "other.person", "me@x.com", "555", "AAAAAA", "instagram"):
        assert leaked not in text, leaked
    assert "handle: on file" in text and "does it again" in text
    assert [tag for tag, _ in seen[0].material] == ["evidence"]


def test_unrecorded_is_never_zero(held):
    clip = put(held, "AAAAAA", comments="", posted="")
    text = J.block("c1", clip, NOW, {})
    assert "Comments: not recorded" in text and "Posted: not recorded" in text
    assert "only one reading" in text
    put(held, "AAAAAA", likes="60K", now=NOW + 2 * 86400)
    assert "+20% in 2 days" in J.block("c1", held.clip("ig:AAAAAA"), NOW, {})


def test_one_call_and_one_retry_when_it_misses_a_clip(held):
    for code in ("AAAAAA", "BBBBBB"):
        put(held, code)
    ask, seen = judge(lambda request, n: scores(1))
    _status, row, _ = go(held, ask)
    short = shortlist(row)
    assert len(seen) == 2 and not short["judged"] and "1 of 2" in short["why_not"]
    assert len(short["attention"]) == 2                     # ranked by numbers


def test_an_answer_that_cannot_change_is_asked_once(held):
    put(held, "AAAAAA")
    ask, seen = judge(status="refused")
    go(held, ask)
    assert len(seen) == 1


def test_a_reason_that_invents_a_figure_or_names_somebody_is_left_out(held):
    put(held, "AAAAAA", handle="jane.roe")
    clip = held.clip("ig:AAAAAA")
    for said in ("It has 9 million fans.", "@somebody made it.", "jane.roe is great."):
        assert "left out" in J._reason(said, clip, NOW), said
    for said in ("A 45 to 65 year old would stop.", "A TikTok trend anybody can copy."):
        assert J._reason(said, clip, NOW) == said


# ------------------------------------------------------------- the shortlist

def test_code_does_the_sums_and_the_ranking(held):
    for code, likes in (("AAAAAA", "50K"), ("BBBBBB", "900K"), ("CCCCCC", "20K")):
        put(held, code, likes=likes)

    def value(request, _n):
        blocks = request.material[0][1].split("\n\n")
        rows = []
        for i, b in enumerate(blocks, 1):
            word = "strong" if "20,000" in b else "unsure"
            rows.append(J.Score(clip=f"c{i}", reason="r", **dict.fromkeys(J.QUESTIONS, word)))
        return J.Scores(scores=rows)

    short = shortlist(go(held, judge(value)[0])[1])
    assert [e["id"][3:] for e in short["attention"]] == ["CCCCCC", "BBBBBB", "AAAAAA"]
    assert short["attention"][0]["score"] == 1.0 and not short["attention"][0]["ask"]
    assert short["attention"][1]["ask"] == list(J.QUESTIONS)


def test_at_most_nine_and_four_and_never_padded(held):
    for i in range(12):
        put(held, f"ATTEN{i:02d}")
    for i in range(6):
        put(held, f"PROBL{i:02d}", kind="problem", problem="screen-time")
    short = shortlist(go(held, judge()[0])[1])
    assert (len(short["attention"]), len(short["problem"])) == (9, 4)
    assert sum("Below the shortlist" in w for w in short["dropped"].values()) == 5


def test_a_weak_problem_clip_leaves_its_ad_to_a_statistic(held):
    put(held, "PROBL01", kind="problem", problem="screen-time")
    put(held, "ATTEN01")
    short = shortlist(go(held, judge(lambda r, n: J.Scores(scores=[
        J.Score(clip=f"c{i}", reason="r", **dict.fromkeys(J.QUESTIONS, "weak"))
        for i in (1, 2)]))[0])[1])
    assert not short["problem"] and "statistic" in short["dropped"]["ig:PROBL01"]
    assert len(short["attention"]) == 1


def test_the_numbers_come_before_the_judge(held, monkeypatch):
    put(held, "SMALL01", likes="9,999", shares="999")
    put(held, "SHARED1", likes="200", shares="1,000")
    put(held, "NOTHING", likes="", shares="")
    kept, dropped = AC.choose(held.clips(), NOW)
    assert [c["id"] for c in kept] == ["ig:SHARED1"]
    assert "Under 10,000 likes" in dropped["ig:SMALL01"]
    assert "No likes or shares" in dropped["ig:NOTHING"]


def test_the_cap_keeps_room_for_problem_clips(held, monkeypatch):
    setting(monkeypatch, ad_judge_limit=6)
    for i in range(8):
        put(held, f"ATTEN{i:02d}", likes="9M", shares="1M")
    for i in range(3):
        put(held, f"PROBL{i:02d}", kind="problem", problem="screen-time", likes="11K", shares="")
    kept, dropped = AC.choose(held.clips(), NOW)
    assert len(kept) == 6 and sum(c["kind"] == "problem" for c in kept) == 2
    assert len(dropped) == 5


def test_a_full_call_fits_the_ceiling_with_its_retry(held):
    """Thirty clips with the longest captions: the call and its retry fit one
    run's ceiling even when both are charged at their worst."""
    for i in range(30):
        put(held, f"ATTEN{i:02d}", caption="word " * 400, happens="Somebody does a thing " * 5)
    kept, _ = AC.choose(held.clips(), NOW)
    req = J.request(kept, NOW, {})
    system = PROPOSAL.read_text() + (RULES / "every-agent.md").read_text() + models.PREAMBLE
    worst = RB.worst_case(req) + RB.most_tokens(system)
    assert 2 * worst <= config.settings.ad_run_tokens, worst


# ------------------------------------------------------------------- intake

@pytest.mark.parametrize("url, clip_id", [
    ("https://www.instagram.com/p/AbCdEfGhIj1/", "ig:AbCdEfGhIj1"),
    ("instagram.com/reels/KlMnOpQrSt2/?igsh=x", "ig:KlMnOpQrSt2"),
    ("https://www.instagram.com/some.one/reel/Uv_Wx-YzAb3", "ig:Uv_Wx-YzAb3"),
    ("https://m.facebook.com/reel/1234567890", "fb:1234567890"),
    ("https://www.facebook.com/watch/?v=1234567890&t=3", "fb:1234567890"),
])
def test_a_reel_is_recognised(url, clip_id):
    assert AC.link_of(url)[0] == clip_id


@pytest.mark.parametrize("url", ["", "https://www.instagram.com/some.one/", "javascript:alert(1)",
                                 "https://instagram.com.evil.com/p/AAAAAA/", "https://[bad",
                                 "https://www.tiktok.com/@a/video/123456"])
def test_anything_else_is_not(url):
    with pytest.raises(AC.NotAClip):
        AC.link_of(url)


def test_counts_and_dates_as_people_write_them():
    assert [AC.number(t) for t in ("2.4M", "12.5K", "2,300", 7, "0")] == [2_400_000, 12_500, 2300, 7, 0]
    assert [AC.number(t) for t in ("", None, "many", "-3", float("nan"))] == [None] * 5
    assert [AC.posted_of(t) for t in ("May 2025", "2026-12-30", "2026-12", "Not recorded",
                                      "2026-13", "2026-02-31")] == \
        ["2025-05", "2026-12-30", "2026-12", "", "", ""]


def test_a_pasted_table_is_read_and_every_row_is_held(held):
    out = AC.table(held, """
| Link | Creator | Likes / shares | Posted | Fits |
| --- | --- | --- | --- | --- |
| https://www.instagram.com/p/TABLE01/ | one.maker | 2.4M / 2M | May 2025 | Problem: screen time |
| https://www.instagram.com/p/TABLE02/ | two_maker | 150K / 20.5K | Aug 2026 | Attention; recreate only |
| https://www.instagram.com/reels/TABLE03/ | a.b.c | 300K / 200K | Not recorded | Attention |
| https://example.com/x | z | 1 / 1 | | Attention |
""", "b", NOW)
    assert out["added"] == ["ig:TABLE01", "ig:TABLE02", "ig:TABLE03"] and len(out["refused"]) == 1
    one, two, three = (held.clip(i) for i in out["added"])
    assert (one["kind"], one["problem"], one["posted"]) == ("problem", "screen-time", "2025-05")
    assert AC.latest(one) == {"likes": 2_400_000, "comments": None, "shares": 2_000_000}
    assert two["recreate_only"] and two["handle"] == "two_maker"
    assert not three["recreate_only"] and three["posted"] == ""
    assert {AC.state_of(c)[0] for c in (one, two, three)} == {AC.HELD}


def test_a_clip_put_away_is_not_offered_again(held):
    put(held, "AAAAAA")
    AC.retire(held, "ig:AAAAAA", True)
    assert AC.choose(held.clips(), NOW) == ([], {})
    AC.retire(held, "ig:AAAAAA", False)
    assert len(AC.choose(held.clips(), NOW)[0]) == 1


# ------------------------------------------------- the agent, unsigned

def test_the_judge_waits_for_a_signature_and_holds_nobody():
    entry = ("Judge", "judge.md", "ad_judge_agent", ("ad_judge_model",))
    assert names.PROPOSED == {"ad_judge": entry} and "ad_judge" not in names.AGENTS
    assert roster.PROPOSED["ad_judge"].rule_book == "judge.md"
    assert not roster.PROPOSED["ad_judge"].sees_listener_words
    assert PROPOSAL.exists() and not (RULES / "judge.md").exists()
    rulebooks.reset()
    for role, (_n, book, _s, _m) in names.AGENTS.items():
        assert rulebooks.check(book).ok, role


def test_the_pending_manifest_is_the_signed_one_plus_its_book():
    signed = json.loads((RULES / rulebooks.MANIFEST).read_text())
    pending = json.loads((RULES / rulebooks.PENDING).read_text())
    assert pending["version"] == signed["version"] + 1
    assert {k: v for k, v in pending["books"].items() if k != "judge.md"} == signed["books"]
    paths = dict(rulebooks.book_paths(RULES), **{"judge.md": PROPOSAL})
    assert (RULES / rulebooks.PENDING).read_bytes() == \
        rulebooks.manifest_for(paths, pending["version"])


def test_the_real_layer_refuses_it_even_switched_on(held, monkeypatch):
    clip = put(held, "AAAAAA")
    setting(monkeypatch, agents=True, ad_judge_agent=True)
    result = asyncio.run(models.ask(J.request([clip], NOW, {})))
    assert result.status == models.MALFORMED and not result.sent
    _status, row, _ = go(held)
    short = shortlist(row)
    assert not short["judged"] and "signature" in short["why_not"]
    assert len(short["attention"]) == 1 and row["tokens"] == 0


def test_its_book_asks_what_the_code_asks():
    text = " ".join(PROPOSAL.read_text().split())
    assert "governing copy outside Claude" in text
    for word in ("Momentum", "Audience fit", "Bridge", "Recreatable", "Owner reachable",
                 "Sound usable", "Brand safe"):
        assert word in text
    assert "one retry only when FAM's code sends your answer back" in text


def test_nothing_here_reaches_a_platform_or_a_model_by_itself():
    for name in ("ad_candidates.py", "ad_judge.py", "ad_store.py", "run_budget.py"):
        src = (ROOT / name).read_text()
        for word in ("httpx", "requests.", "urlopen", "anthropic_client", "messages.create",
                     "graph.facebook", "ACCESS_TOKEN"):
            assert word not in src, (name, word)


# ------------------------------------------------------------------ the page

@pytest.fixture
def admin(monkeypatch):
    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "t")
    with TestClient(appmod.app) as client:
        client.headers["x-admin-token"] = "t"
        yield client


def body(**kw):
    return dict(dict(url="https://www.instagram.com/reel/AAAAAA/", kind="attention",
                     caption="A dog", likes="50K", watched=True), **kw)


def test_every_route_is_an_admins(monkeypatch):
    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "t")
    client = TestClient(appmod.app)
    assert client.get("/api/admin/ads").status_code == 404
    for path, sent in (("clip", body()), ("table", {"text": "x" * 20}), ("run", {}),
                       ("check", {"id": "ig:AAAAAA", "act": "check"}), ("problem", {"name": "abc"})):
        assert client.post(f"/api/admin/ads/{path}", json=sent).status_code == 404, path


def test_a_clip_nobody_watched_or_with_no_caption_is_refused(admin):
    assert admin.post("/api/admin/ads/clip", json=body(watched=False)).status_code == 422
    assert admin.post("/api/admin/ads/clip", json=body(caption="")).status_code == 422
    assert admin.post("/api/admin/ads/clip", json=body(exclusions=["nope"])).status_code == 422
    assert admin.post("/api/admin/ads/clip", json=body(likes="lots")).status_code == 422
    assert admin.post("/api/admin/ads/clip", json=body(kind="problem")).status_code == 422
    assert admin.get("/api/admin/ads").json()["clips"] == []


def test_the_page_from_a_paste_to_a_shortlist(admin):
    assert "Clips for FAM" in admin.get("/admin/ads").text
    assert admin.post("/api/admin/ads/clip", json=body()).status_code == 200
    assert admin.post("/api/admin/ads/run", json={}).json()["started"]
    for _ in range(100):
        page = admin.get("/api/admin/ads").json()
        if page["shortlist"]:
            break
        time.sleep(0.05)
    assert page["run"]["status"] == "finished" and "claim" not in page["run"]
    assert [e["id"] for e in page["shortlist"]["attention"]] == ["ig:AAAAAA"]
    assert not page["shortlist"]["judged"] and "signature" in page["judge"]["why_not"]
    assert page["limits"] == {"minutes": 60, "tokens": 40000, "likes": 10000, "shares": 1000,
                              "attention": 9, "problem": 4}
    assert admin.post("/api/admin/ads/check", json={"id": "ig:AAAAAA", "act": "away"}).status_code == 200
    assert admin.get("/api/admin/ads").json()["shortlist"]["attention"] == []
    assert admin.post("/api/admin/ads/check", json={"id": "ig:NOPE00", "act": "away"}).status_code == 404
