"""§807: Go Deeper offers a way down, never the episode just heard.

The owner, 12.7: "the recommended go deeper prompt is very similar to the
first prompt, uses the same sources, and mostly just recycles old
information." The chip on screen was the clients' title-built stand-in, so:
(1) a script stored without its NEXT line gets one filled in, after the
store; (2) the stand-in is gone from the web and the iPhone; (3) the
parent's articles are left out when enough are new, and the brief and C3P0
are told where the way down lives; (4) the line is a headline.
"""
import asyncio
import pathlib
import types

import cache as cache_mod
import episode_intelligence as ei
import go_deeper
import research
import script_generator as sg
from agents import contextualizer

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGE = (ROOT / "static" / "index.html").read_text()
SWIFT = "\n".join(p.read_text() for p in (ROOT / "ios").rglob("*.swift"))

SCRIPT = ["Jake Dickert hired Nick Rolovich to run Cal's offense.",
          "Rolovich was fired at Washington State in 2021 over the vaccine mandate.",
          "His run-and-shoot offense set records at Hawaii."]


# --- 1. the missing lines, filled in ------------------------------------------

def _answer(next_line, threads=()):
    async def fake(script, title="", charge=None, **_):
        fake.seen = (script, title)
        return {"next": next_line, "threads": list(threads)}
    return fake


def test_a_missing_way_down_is_filled_and_held_to_the_writers_checks(monkeypatch, tmp_path):
    for store in (cache_mod.MemoryScriptCache(),
                  cache_mod.SqliteScriptCache(str(tmp_path / "s.db"))):
        store.put("k", SCRIPT, 3600, "rolovich cal", "")
        fake = _answer("The vaccine mandate that ended Rolovich at Washington State",
                       ["How the run-and-shoot offense set records at Hawaii",
                        "John Smith's coaching tree"])         # never named
        monkeypatch.setattr(go_deeper, "ask", fake)
        thread, threads = asyncio.run(go_deeper.fill(
            store, "k", SCRIPT, "rolovich cal", "", "Rolovich to Cal"))
        assert thread.startswith("The vaccine mandate")
        assert threads == ("How the run-and-shoot offense set records at Hawaii",)
        assert store.thread("k") == thread
        assert store.threads("k") == threads
        # Shown the script and the title, never the listener's words.
        assert fake.seen == (" ".join(SCRIPT), "Rolovich to Cal")


def test_a_filled_line_that_circles_back_leaves_no_chip(monkeypatch):
    store = cache_mod.MemoryScriptCache()
    store.put("k", SCRIPT, 3600, "Rolovich named Cal offensive coordinator", "")
    monkeypatch.setattr(go_deeper, "ask", _answer("Rolovich named Cal offensive coordinator"))
    assert asyncio.run(go_deeper.fill(
        store, "k", SCRIPT, "Rolovich named Cal offensive coordinator")) == ("", ())
    assert store.thread("k") == ""


def test_never_written_over_a_rewrite_or_the_writers_own_line(tmp_path):
    for store in (cache_mod.MemoryScriptCache(),
                  cache_mod.SqliteScriptCache(str(tmp_path / "s.db"))):
        store.put("k", SCRIPT, 3600, "q", "")
        # Another script under the key since: not this one's lines.
        assert not store.set_ways_down("k", ["something else"], "A way down here")
        store.put("w", SCRIPT, 3600, "q", "The writer's own way down")
        assert not store.set_ways_down("w", SCRIPT, "A filled way down")
        assert store.thread("w") == "The writer's own way down"
        assert store.set_ways_down("k", SCRIPT, "A way down here", ("Another one",))
        assert store.thread("k") == "A way down here"


def test_fill_after_store_asks_only_for_a_missing_line_with_a_key(monkeypatch):
    store = cache_mod.MemoryScriptCache()

    async def run(thread):
        return go_deeper.fill_after_store(store, "k", SCRIPT, thread, "q")

    monkeypatch.setattr(go_deeper, "will_call", lambda: True)
    monkeypatch.setattr(go_deeper, "ask", _answer(""))
    assert asyncio.run(run("The writer's own")) is None
    assert asyncio.run(run("")) is not None
    monkeypatch.setattr(go_deeper, "will_call", lambda: False)
    assert asyncio.run(run("")) is None
    # No loop (a sync caller in a thread): nothing, and no error.
    monkeypatch.setattr(go_deeper, "will_call", lambda: True)
    assert go_deeper.fill_after_store(store, "k", SCRIPT, "", "q") is None


def test_no_key_means_no_call(monkeypatch):
    import credentials

    monkeypatch.setattr(credentials, "active", lambda name: "")
    assert go_deeper.will_call() is False
    assert asyncio.run(go_deeper.ask("a script")) is None


def test_the_answer_becomes_the_writers_lines():
    lines = go_deeper.as_lines({"next": "A  way\ndown", "threads": ["one | two", 3, ""]})
    assert sg.extract_thread(lines) == "A way down"
    assert sg.extract_threads(lines) == ("one two",)
    assert go_deeper.as_lines({}) == "" and go_deeper.as_lines(None) == ""


def test_every_writer_path_fills_after_its_store():
    for name in ("pipeline.py", "prefetch.py", "trending_bank.py", "daily_edition.py"):
        text = (ROOT / name).read_text()
        assert "go_deeper.fill_after_store(" in text, name


def test_the_setting_is_copied():
    env = (ROOT / ".env.example").read_text()
    for name in ("GO_DEEPER_FILL=1", "GO_DEEPER_FILL_MODEL=claude-haiku-5-5",
                 "GO_DEEPER_FILL_MAX_TOKENS=600", "GO_DEEPER_FILL_TIMEOUT_SECONDS=30"):
        assert name in env


def test_the_writer_and_the_fill_share_one_check():
    lines = ("<<NEXT: Rolovich named Cal offensive coordinator>>\n"
             "<<THREADS: How the run-and-shoot offense set records at Hawaii>>")
    thread, threads = sg.settle_ways_down(
        lines, " ".join(SCRIPT), "Rolovich named Cal offensive coordinator")
    # The NEXT line circled back; the first clean thread leads.
    assert thread == "How the run-and-shoot offense set records at Hawaii"
    assert threads == ()


# --- 2. the title-built stand-in is gone ---------------------------------------

def test_no_client_offers_the_episode_just_heard():
    code = PAGE.replace('("What\'s the bigger story behind ...?")', "")
    assert "bigger story behind" not in code
    assert "bigger story behind \\(" not in SWIFT
    assert "Follow the thread" not in PAGE and '"Follow the thread"' not in SWIFT


def test_an_open_sheet_asks_again_for_a_filled_line():
    assert "askThreadWhileOpen(GO_DEEPER_ASKS);" in PAGE
    assert "for _ in 0..<4" in SWIFT.split("func lookAgain()")[1][:800]


# --- 3. sources ------------------------------------------------------------

class _R:
    def __init__(self, url):
        self.url = url


def test_the_parents_articles_are_left_out_when_enough_are_new():
    new = [_R(f"https://n{i}.com/a") for i in range(3)]
    old = [_R("https://old.com/a")]
    assert research.put_seen_last(old + new, ("https://old.com/a",)) == new
    # Two new: still there, last.
    assert research.put_seen_last(old + new[:2], ("https://old.com/a",)) == new[:2] + old


def test_the_brief_is_told_where_the_way_down_lives():
    text = ei.build_ei_prompt("The vaccine mandate that ended Rolovich", 2,
                              context="Rolovich to Cal", heard="He was hired.")
    assert "background, profiles and explainers" in text
    assert "leave the time window wide enough" in text
    # Not without a parent's script.
    assert "background, profiles" not in ei.build_ei_prompt("q", 2, context="c")


def test_c3p0_plans_the_search_knowing_what_was_said():
    text = contextualizer._moment("q", 2, "Rolovich to Cal", "now", (),
                                  heard="He was hired by Cal.")
    assert "He was hired by Cal." in text
    import inspect

    assert "heard=heard" in inspect.getsource(ei.understand)


# --- 4. a headline -----------------------------------------------------------

def test_the_line_is_a_headline():
    assert "sentence-case headline" in sg.SYSTEM_PROMPT
    assert "headline" in go_deeper.SYSTEM and "sentence case" in go_deeper.SYSTEM
    # A sentence-case headline names nothing the script did not say.
    assert sg.names_unsaid("The vaccine mandate that ended Rolovich at Washington State",
                           " ".join(SCRIPT)) == []


def test_the_eval_fills_a_missing_line_as_production_does(monkeypatch):
    from tools import go_deeper_eval

    monkeypatch.setattr(go_deeper, "ask", _answer(
        "The vaccine mandate that ended Rolovich at Washington State"))
    thread, _ = asyncio.run(go_deeper_eval.fill_missing(
        " ".join(SCRIPT), "rolovich cal", "Rolovich to Cal"))
    assert thread.startswith("The vaccine mandate")
    monkeypatch.setattr(go_deeper, "ask", _answer(""))
    assert asyncio.run(go_deeper_eval.fill_missing("x", "q", "t")) == ("", ())


def test_an_answer_with_brackets_or_separators_still_lands():
    lines = go_deeper.as_lines({"next": "Why x<y matters; for " + "z " * 120,
                                "threads": ["a <b> c; d", "one | two", "e", "f", "g"]})
    thread = sg.extract_thread(lines)
    assert thread.startswith("Why x y matters for") and len(thread) <= 160
    assert sg.extract_threads(lines)[:2] == ("a b c d", "one two")


def test_fills_are_limited_and_prefetch_pays_from_its_own_ceiling(monkeypatch):
    import prefetch

    assert go_deeper.CONCURRENCY == 4
    budget = prefetch.Budget(max_episodes=5, max_dollars=1.0)
    budget.add_dollars(0.25)
    # Dollars only: no episode counted against the ceiling.
    assert budget.remaining() == (5, 0.75)
    charged = []
    store = cache_mod.MemoryScriptCache()
    store.put("k", SCRIPT, 3600, "q", "")
    monkeypatch.setattr(go_deeper, "ask", lambda script, title="", charge=None, **_: _charged(charge))

    async def _charged(charge):
        charge(0.001)
        return {"next": "How the run-and-shoot offense set records at Hawaii",
                "threads": []}
    asyncio.run(go_deeper.fill(store, "k", SCRIPT, "q", charge=charged.append))
    assert charged == [0.001] and store.thread("k")


def test_house_episodes_are_filled_too():
    assert "go_deeper.fill_after_store(" in (ROOT / "house_episodes.py").read_text()
    assert "goDeeperAskRun" in PAGE
