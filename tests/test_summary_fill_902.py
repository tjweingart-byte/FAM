"""§902: an episode stored without its one-line summary gets one filled in
after the store, by the same small call that fills a missing way down.

The summary eval (Writing run 49381766397) came back with no summary on 4 of
8 episodes under today's wording: two writers ended with no closing lines at
all (§710), and three wrote their title and NEXT lines but no SUMMARY.
Catalogue and history rows then drew the script's cut first sentence.
"""
import asyncio
import pathlib

import cache as cache_mod
import go_deeper
from startup import MAX_CARD_LINE

ROOT = pathlib.Path(__file__).resolve().parent.parent

SCRIPT = ["Jake Dickert hired Nick Rolovich to run Cal's offense.",
          "Rolovich was fired at Washington State in 2021 over the vaccine mandate.",
          "His run-and-shoot offense set records at Hawaii."]
WAY = "The vaccine mandate that ended Rolovich at Washington State"


def _answer(summary, next_line=WAY):
    async def fake(script, title="", charge=None, need=frozenset({go_deeper.WAYS})):
        fake.need = need
        out = {"next": next_line, "threads": []} if go_deeper.WAYS in need else {}
        if go_deeper.SUMMARY in need:
            out["summary"] = summary
        return out
    return fake


def _stores(tmp_path):
    return (cache_mod.MemoryScriptCache(),
            cache_mod.SqliteScriptCache(str(tmp_path / "s.db")))


def test_a_missing_summary_is_filled_alone(monkeypatch, tmp_path):
    for store in _stores(tmp_path):
        store.put("k", SCRIPT, 3600, "rolovich cal", "The writer's own way down")
        fake = _answer("Cal hands its offense to a coach Washington State fired")
        monkeypatch.setattr(go_deeper, "ask", fake)
        assert asyncio.run(go_deeper.fill(
            store, "k", SCRIPT, "rolovich cal", "", "Rolovich to Cal",
            need={go_deeper.SUMMARY})) == ("", ())
        assert fake.need == {go_deeper.SUMMARY}
        assert store.summary("k") == ("Cal hands its offense to a coach "
                                      "Washington State fired.")
        assert store.thread("k") == "The writer's own way down"


def test_both_missing_is_one_call(monkeypatch, tmp_path):
    for store in _stores(tmp_path):
        store.put("k", SCRIPT, 3600, "rolovich cal", "")
        fake = _answer("Cal hands its offense to a fired coach; Hawaii remembers")
        monkeypatch.setattr(go_deeper, "ask", fake)
        thread, _ = asyncio.run(go_deeper.fill(
            store, "k", SCRIPT, "rolovich cal", "", "Rolovich to Cal",
            need={go_deeper.WAYS, go_deeper.SUMMARY}))
        assert thread == WAY and store.thread("k") == WAY
        # The semicolon a way down may not keep, a summary keeps.
        assert ";" in store.summary("k")


def test_a_summary_that_says_the_title_again_is_refused(monkeypatch, tmp_path):
    for store in _stores(tmp_path):
        store.put("k", SCRIPT, 3600, "rolovich cal", "x")
        monkeypatch.setattr(go_deeper, "ask", _answer("Rolovich to Cal"))
        asyncio.run(go_deeper.fill(store, "k", SCRIPT, "rolovich cal", "",
                                   "Rolovich to Cal", need={go_deeper.SUMMARY}))
        assert store.summary("k") == ""


def test_never_written_over_a_rewrite_or_the_writers_own_summary(tmp_path):
    for store in _stores(tmp_path):
        store.put("k", SCRIPT, 3600, "q", "", summary="")
        assert not store.set_summary("k", ["something else"], "A filled line.")
        store.put("w", SCRIPT, 3600, "q", "", summary="The writer's own line.")
        assert not store.set_summary("w", SCRIPT, "A filled line.")
        assert store.summary("w") == "The writer's own line."
        assert store.set_summary("k", SCRIPT, "A filled line.")
        assert store.summary("k") == "A filled line."
        assert not store.set_summary("k", SCRIPT, "A second fill.")


def test_fill_after_store_asks_for_what_is_missing(monkeypatch):
    store = cache_mod.MemoryScriptCache()
    seen = []

    async def fake_fill(*a, need=frozenset(), **kw):
        seen.append(set(need))

    monkeypatch.setattr(go_deeper, "will_call", lambda: True)
    monkeypatch.setattr(go_deeper, "fill", fake_fill)

    async def run(thread, summary):
        task = go_deeper.fill_after_store(store, "k", SCRIPT, thread, "q",
                                          summary=summary)
        if task:
            await task
        return task

    assert asyncio.run(run("A way", "A line.")) is None
    assert asyncio.run(run("A way", None)) is None      # a caller that does not say
    asyncio.run(run("A way", ""))
    asyncio.run(run("", ""))
    asyncio.run(run("", "A line."))
    assert seen == [{"summary"}, {"ways", "summary"}, {"ways"}]


def test_the_call_is_told_the_writers_cap():
    text = go_deeper.system({go_deeper.SUMMARY})
    assert f"At most {MAX_CARD_LINE} characters" in text
    assert '"next"' not in text
    assert go_deeper.schema({go_deeper.SUMMARY})["required"] == ["summary"]
    # The way down alone is asked as before, with no summary.
    assert "summary" not in go_deeper.SCHEMA["properties"]
    assert '"summary"' not in go_deeper.SYSTEM


def test_every_writer_path_says_what_it_stored():
    for name in ("pipeline.py", "prefetch.py", "trending_bank.py",
                 "daily_edition.py", "house_episodes.py"):
        text = (ROOT / name).read_text()
        call = text[text.index("go_deeper.fill_after_store("):]
        call = call[:call.index(")\n")]
        assert "summary=" in call, name
