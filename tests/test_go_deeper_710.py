"""§710: Go Deeper goes down, not across - a narrower NEXT line, the
episode's other loose ends (`<<THREADS:>>`), the parent's own articles put
last in the follow-up's search, a check that drops a sentence telling the
parent again, and a tool that measures all of it."""
import asyncio
import dataclasses
import json
import pathlib
import time

import app as app_mod
import cache as cache_mod
import pipeline
import pipeline_errors
import research
import script_generator as sg
from tools import go_deeper_eval, writing_run

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGE = (ROOT / "static" / "index.html").read_text()

PARENT = ("The Federal Reserve held its benchmark rate at four and a half percent "
          "on Wednesday. Chair Powell said inflation was still too high for "
          "comfort. Markets had expected the hold.")


def _plan(**over):
    plan = sg.plan_episode("how the dot plot gets drawn", 2,
                           context="Why the Fed Held Rates Again", search=False)
    return dataclasses.replace(plan, **over)


# --- 1. the NEXT line is the way down ---------------------------------------

def test_the_next_line_asks_for_a_narrower_thing():
    for prompt in (sg.SYSTEM_PROMPT, sg.build_prompt(_plan())):
        assert "<<NEXT:" in prompt and "<<THREADS:" in prompt
        assert "never broader" in prompt
    assert "way down, not the way across" in sg.SYSTEM_PROMPT
    assert "Not the most obscure follow-up, the most likely one." not in sg.SYSTEM_PROMPT
    assert "Five lines after the script" in sg.SYSTEM_PROMPT


# --- 2. the other loose ends -------------------------------------------------

def test_threads_are_extracted_cleaned_and_never_spoken():
    text = ("Banks moved within a day. <<NEXT: how the dot plot gets drawn>>\n"
            "<<THREADS: who the two dissenting governors were | "
            "why the Fed held rates again | what a basis point is worth to a saver"
            " | who the two dissenting governors were | x>>")
    got = sg.extract_threads(text, "Why the Fed Held Rates Again")
    assert got == ("who the two dissenting governors were",
                   "what a basis point is worth to a saver")
    assert "THREADS" not in sg.clean_for_speech(text)
    assert "dissenting" not in sg.clean_for_speech(text)
    assert sg.extract_threads("no marker here") == ()


def test_at_most_three_threads_are_kept():
    line = " | ".join(f"what the {w} committee decided" for w in
                      ("budget", "housing", "energy", "farm", "water"))
    assert len(sg.extract_threads(f"<<THREADS: {line}>>")) == sg.MAX_THREADS


def test_the_reader_keeps_threads_apart_from_the_next_line():
    notes = sg.ScriptNotes()
    reader = sg._ScriptReader(_plan(), notes)
    reader.feed("Banks moved within a day. <<NEXT: who the two dissenters were>>"
                "<<THREADS: who the two dissenters were | how a saver's rate follows>>")
    reader.finish()
    assert notes.thread == "who the two dissenters were"
    assert notes.threads == ("how a saver's rate follows",)


def test_a_thread_takes_the_lead_when_the_next_line_circled_back():
    notes = sg.ScriptNotes()
    reader = sg._ScriptReader(_plan(), notes)
    reader.feed("Banks moved within a day. <<NEXT: why the Fed held rates again>>"
                "<<THREADS: how a saver's rate follows | who the dissenters were>>")
    reader.finish()
    assert notes.thread == "how a saver's rate follows"
    assert notes.threads == ("who the dissenters were",)


def test_threads_are_stored_beside_the_script(tmp_path):
    for store in (cache_mod.MemoryScriptCache(),
                  cache_mod.SqliteScriptCache(str(tmp_path / "s.db"))):
        store.put("k", ["One."], 3600, "q", "the lead",
                  threads=("a second way down", "a third"))
        assert store.thread("k") == "the lead"
        assert store.threads("k") == ("a second way down", "a third")
        store.put("k2", ["Two."], 3600, "q2", "lead")
        assert store.threads("k2") == ()
        assert store.threads("missing") == ()


def test_api_next_returns_threads(tmp_path):
    store = cache_mod.MemoryScriptCache()
    pipe = pipeline.PodcastPipeline.__new__(pipeline.PodcastPipeline)
    pipe.cache = store
    plan = sg.plan_episode("why the fed held", 2, search=False)
    key = asyncio.run(pipeline.key_for(plan))
    store.put(key, ["One."], 3600, plan.query, "lead", threads=("other",))

    async def _key(_plan):
        return key
    pipe._cache_key = _key
    out = asyncio.run(pipe.episode_meta(plan))
    assert out["thread"] == "lead" and out["threads"] == ["other"]


def test_the_go_deeper_sheet_offers_the_other_threads():
    assert 'id="goDeeperThreads"' in PAGE
    assert "episodeThreads = data.threads.slice(0, 3)" in PAGE
    assert "function useOtherThread(text)" in PAGE
    # Sent as FAM's own suggestion is - as written, not corrected as typed.
    assert "confirmGoDeeper(text);" in PAGE.split("function useOtherThread(text)")[1][:300]


# --- 3. the parent's articles last -------------------------------------------

class _R:
    def __init__(self, url):
        self.url = url


def test_the_parents_articles_go_last_when_little_is_new():
    # With fewer than `SEEN_DROP_AT` new ones they stay, last (§802 leaves
    # them out only when there is enough without them).
    assert research.SEEN_DROP_AT == 3
    results = [_R("https://www.a.com/x?utm=1"), _R("https://b.com/y"), _R("https://c.com/z/")]
    got = research.put_seen_last(results, ("http://a.com/x", "https://c.com/z"))
    assert [r.url for r in got] == ["https://b.com/y", "https://www.a.com/x?utm=1",
                                    "https://c.com/z/"]
    # Nothing new: the parent's articles are still used.
    assert len(research.put_seen_last(results[:1], ("https://a.com/x",))) == 1
    assert research.put_seen_last(results, ()) == results


def test_retrieve_passes_seen_to_the_search(monkeypatch):
    seen_by = []

    def fake(*args):
        seen_by.append(args[-1])
        return research.Packet(context="SOURCE 1\nTitle: t\n", backend="parallel")

    monkeypatch.setattr(research, "_retrieve_blocking", fake)
    monkeypatch.setattr(research, "settings", dataclasses.replace(
        research.settings, gdelt_cross_check=False))
    asyncio.run(research.retrieve("q", backend="parallel", seen=("https://a.com/x",)))
    assert seen_by and seen_by[0] == ("https://a.com/x",)


def test_heard_sources_are_never_in_the_key():
    a = asyncio.run(pipeline.key_for(_plan()))
    b = asyncio.run(pipeline.key_for(_plan(heard=PARENT, heard_sources=("https://a.com",))))
    assert a == b


def test_the_parent_episode_carries_its_articles(monkeypatch):
    prov = json.dumps({"items": [
        {"label": "a.com", "kind": "article", "url": "https://a.com/1"},
        {"label": "b.com", "kind": "article", "url": ""}], "retrievers": []})

    class Cache:
        def resolve_episode(self, episode):
            return "k1"

        def script(self, key):
            return ["One.", "Two."]

        def sources(self, key):
            return prov

    monkeypatch.setattr(app_mod, "parse_episode_id", lambda e: ("k", 1))
    monkeypatch.setattr(app_mod, "SCRIPT_CACHE", Cache())
    said, urls = app_mod._parent_episode("u", "t", "k1@5")
    assert said == "One. Two." and urls == ("https://a.com/1",)
    assert app_mod._heard_before("u", "t", "k1@5") == "One. Two."


# --- 5. the retell check ------------------------------------------------------

def test_a_sentence_telling_the_parent_again_is_dropped():
    guard = sg.RetellGuard(PARENT)
    assert not guard.allow("The Federal Reserve kept its benchmark rate at four "
                           "and a half percent on Wednesday.")
    # Building on it: named in a clause, then something new.
    assert guard.allow("Powell said inflation was still too high, which is why the "
                       "committee leaned on the dot plot projections nineteen "
                       "officials submit each quarter.")
    assert guard.allow("The dot plot is drawn from nineteen anonymous dots.")
    # Short sentences are a writer's choice.
    assert guard.allow("Markets had expected the hold.")
    # No parent: nothing is checked.
    assert sg.RetellGuard("").allow("The Federal Reserve held its benchmark rate "
                                    "at four and a half percent on Wednesday.")


def test_the_reader_drops_retold_sentences_and_reports_them(monkeypatch):
    recorded = []
    monkeypatch.setattr(pipeline_errors, "record",
                        lambda *a, **k: recorded.append(a))
    reader = sg._ScriptReader(_plan(heard=PARENT), sg.ScriptNotes())
    out = reader.feed("The Federal Reserve held its benchmark rate at four and a "
                      "half percent on Wednesday. The dot plot is drawn from "
                      "nineteen anonymous dots, one per official. ")
    out += reader.finish()
    spoken = " ".join(map(str, out))
    assert "dot plot" in spoken and "benchmark" not in spoken
    checks = [a[1] for a in recorded]
    assert any("retell check removed 1 sentence" in c for c in checks)
    assert any("mostly retold" in c for c in checks)


def test_a_follow_up_that_is_only_retelling_still_speaks():
    reader = sg._ScriptReader(_plan(heard=PARENT), sg.ScriptNotes())
    out = reader.feed("The Federal Reserve held its benchmark rate at four and a "
                      "half percent on Wednesday. ")
    out += reader.finish()
    assert out and "benchmark" in " ".join(map(str, out))


# --- 8. the measurement --------------------------------------------------------

def test_score_pair_tells_a_rephrasing_from_a_new_layer():
    rephrased = go_deeper_eval.score_pair(
        PARENT, "The Federal Reserve kept its benchmark rate at four and a half "
                "percent on Wednesday. Powell said inflation was still too high.",
        ["https://a.com/1"], ["https://a.com/1"])
    deeper = go_deeper_eval.score_pair(
        PARENT, "Each of the nineteen officials draws one dot, an anonymous guess "
                "at where rates end the year. The median dot becomes the headline.",
        ["https://a.com/1"], ["https://b.com/2", "https://a.com/1"])
    assert deeper["new_words"] > rephrased["new_words"]
    assert rephrased["near_retell"] > deeper["near_retell"]
    assert rephrased["new_articles"] == 0.0 and deeper["new_articles"] == 0.5
    empty = go_deeper_eval.score_pair(PARENT, "")
    assert empty["new_words"] is None and empty["new_articles"] is None


def test_the_eval_scores_files_for_nothing(tmp_path, capsys):
    (tmp_path / "p.txt").write_text(PARENT)
    (tmp_path / "c.txt").write_text("The dot plot is drawn from nineteen anonymous dots.")
    assert asyncio.run(go_deeper_eval.main(
        ["--score", str(tmp_path / "p.txt"), str(tmp_path / "c.txt")])) == 0
    assert '"new_words"' in capsys.readouterr().out


def test_the_eval_table_reads_its_records():
    text = go_deeper_eval.table([
        {"question": "q", "narrower": True, "threads": ["a", "b"], "new_words": 0.8,
         "near_retell": 0.0, "retell_drops": [], "new_articles": 1.0},
        {"question": "r", "error": "the episode wrote no NEXT line"}])
    assert "80%" in text and "no NEXT line" in text and "1/1" in text


def test_the_eval_is_offered_by_the_writing_run():
    assert "tools/go_deeper_eval.py" in writing_run.TOOLS
    assert "- tools/go_deeper_eval.py" in (
        ROOT / ".github/workflows/writing.yml").read_text()


# --- the iPhone app offers the other threads too ------------------------------

IOS = ROOT / "ios" / "FAM" / "FAM"


def test_the_iphone_decodes_and_keeps_the_threads():
    api = (IOS / "API.swift").read_text()
    assert "let threads: [String]?" in api.split("struct NextThread")[1][:400]
    now = (IOS / "NowPlaying.swift").read_text()
    assert "@Published private(set) var threads: [String] = []" in now
    assert "threads = Array((answer.threads ?? []).prefix(3))" in now


def test_the_iphone_go_deeper_sheet_offers_them_as_fams_own_words():
    sheet = (IOS / "Views" / "PlayerSheets.swift").read_text()
    assert "ForEach(otherThreads, id: \\.self) { line in otherThread(line) }" in sheet
    assert "$0 != thread" in sheet
    # Not the listener's words: the line it came from is what it is held to.
    assert "go(line, typed: false, offered: line)" in sheet
    assert "suggested: offered ?? chipLine" in sheet
    assert "let suggested = offered ?? chipLine" in sheet
    # A shared episode's own threads, off the same cached answer.
    assert "baseThreads = Array((next.threads ?? []).prefix(3))" in sheet


# --- the NEXT line names only what the episode said (the eval's finding) -----

def test_names_unsaid_finds_a_name_the_episode_never_gave():
    said = ("The Panama Canal opened in 1914. In 1977 the Carter-Torrijos "
            "treaties set a handover. Webb used NIRSpec on WASP-39 b.")
    # "John" opens the line and could be any word; "Stevens" is enough.
    assert sg.names_unsaid("John Stevens's sanitation campaign in Panama", said) \
        == ["Stevens"]
    assert sg.names_unsaid("The 1977 Carter-Torrijos treaties and their terms", said) == []
    assert sg.names_unsaid("how NIRSpec splits starlight", said) == []
    assert sg.names_unsaid("what the MIRI observation measured", said) == ["MIRI"]
    # An ordinary opening word is not a name; lower case names nothing.
    assert sg.names_unsaid("How the dual mandate is measured", said) == []


def test_the_reader_drops_a_next_line_naming_what_was_never_said():
    notes = sg.ScriptNotes()
    plan = sg.plan_episode("the history of the panama canal", 2, search=False)
    reader = sg._ScriptReader(plan, notes)
    reader.feed("The French failed at Panama. Gorgas cleared the mosquitoes. "
                "<<NEXT: John Stevens's sanitation campaign in Panama>>"
                "<<THREADS: how Gorgas cleared the mosquitoes | what Lesseps built at Suez>>")
    reader.finish()
    # The unsaid lead goes; the first thread that names only what was said leads.
    assert notes.thread == "how Gorgas cleared the mosquitoes"
    assert notes.threads == ()


def test_the_prompts_say_name_only_what_was_said():
    assert "named as you said it" in sg.SYSTEM_PROMPT.replace("\n", " ")
    assert "Name only what the script itself named" in sg.build_prompt(_plan())


def _restore_after(monkeypatch):
    """What `_watch_outcomes` wraps is put back when the test ends, so no
    other test runs on the eval's wrappers."""
    monkeypatch.setattr(sg, "_writer_outcome", sg._writer_outcome)
    monkeypatch.setattr(sg._ScriptReader, "finish", sg._ScriptReader.finish)


def test_the_eval_records_how_each_writer_call_ended(monkeypatch):
    _restore_after(monkeypatch)
    monkeypatch.setattr(sg, "_writer_outcome", lambda *a, **k: "over_budget")
    go_deeper_eval.OUTCOMES.clear()
    go_deeper_eval._watch_outcomes()
    assert sg._writer_outcome() == "over_budget"
    assert go_deeper_eval.OUTCOMES == ["over_budget"]
    text = go_deeper_eval.table([{"question": "q", "error": "the episode wrote no NEXT line",
                                  "parent_ended": ["over_budget"]}])
    assert "(writer: over_budget)" in text


def test_digits_in_a_name_are_not_looked_for():
    # Spoken scripts write numbers as words.
    said = "Webb watched WASP thirty nine b, and the COVID vaccines came after."
    assert sg.names_unsaid("what WASP-39 b's air holds", said) == []
    assert sg.names_unsaid("how COVID-19 vaccines were tested", said) == []


def test_the_eval_keeps_what_the_writer_wrote_after_the_script(monkeypatch):
    _restore_after(monkeypatch)
    go_deeper_eval._watch_outcomes()
    go_deeper_eval._watch_outcomes()   # twice: still one wrapper
    go_deeper_eval.MARKERS.clear()
    reader = sg._ScriptReader(_plan(), sg.ScriptNotes())
    reader.feed("Banks moved within a day.\n<<TITLE: A Title>>\n<<NEXT: how a saver's rate follows>>")
    reader.finish()
    assert go_deeper_eval.MARKERS == [["<<TITLE: A Title>>",
                                       "<<NEXT: how a saver's rate follows>>"]]


# --- a writer that skips its closing lines is on /admin (the eval) -----------

def test_a_script_ending_without_its_closing_lines_is_a_notice(monkeypatch):
    recorded = []
    monkeypatch.setattr(pipeline_errors, "record", lambda *a, **k: recorded.append(a))
    reader = sg._ScriptReader(_plan(), sg.ScriptNotes())
    reader.feed("Banks moved within a day. The cut reached savers by Friday. ")
    reader.finish()
    reader.note_if_short("ok")
    unclosed = [a for a in recorded if a[1] == "ended without its closing lines"]
    assert len(unclosed) == 1
    assert "missing: TITLE, SUMMARY, CATEGORY, NEXT, THREADS" in unclosed[0][2]
    assert unclosed[0][4] == pipeline_errors.NOTICE


def test_a_closed_script_or_one_stopped_for_a_reason_is_not(monkeypatch):
    recorded = []
    monkeypatch.setattr(pipeline_errors, "record", lambda *a, **k: recorded.append(a))
    closed = sg._ScriptReader(_plan(), sg.ScriptNotes())
    closed.feed("Banks moved within a day. <<TITLE: Banks Moved>>\n"
                "<<NEXT: how a saver's rate follows>>")
    closed.finish()
    closed.note_if_short("ok")
    # Stopped at its budget: counted elsewhere, not here.
    stopped = sg._ScriptReader(_plan(), sg.ScriptNotes())
    stopped.feed("Banks moved within a day. ")
    stopped.finish()
    stopped.note_if_short("over_budget")
    assert not [a for a in recorded if a[1] == "ended without its closing lines"]


# --- the third review (§710) ---------------------------------------------------

def test_names_unsaid_spares_what_a_script_says_another_way():
    said = ("The Federal Reserve held rates through the nineteen nineties. US "
            "growth slowed. Doctor Anthony Fauci warned.")
    for line in ("how the Fed's dot plot gets drawn",        # the prompt's own example
                 "what happened to rates in the 1990s",      # digits spelled out
                 "how U.S. growth compared",                 # short parts
                 "what Dr. Fauci warned",
                 "Explaining how the dot plot works",        # a verb opening
                 "I wonder how the hold ended"):
        assert sg.names_unsaid(line, said) == [], line
    assert sg.names_unsaid("how Gorgas fought mosquitoes", said) == ["Gorgas"]


def test_every_writer_stores_the_threads():
    """A live write, prefetch, Trending and the edition alike: a writer
    ahead of the tap that left them out wiped a live write's (review)."""
    for name in ("prefetch.py", "trending_bank.py", "daily_edition.py"):
        text = (ROOT / name).read_text()
        assert '["threads"] = tuple(notes.threads)' in text, name
    assert 'extra["threads"] = stats.threads' in (ROOT / "pipeline.py").read_text()


def test_both_caches_keep_threads_alike(tmp_path):
    long = tuple(f"way down number {i}\nsecond line" for i in range(6))
    mem = cache_mod.MemoryScriptCache()
    sql = cache_mod.SqliteScriptCache(str(tmp_path / "s.db"))
    for store in (mem, sql):
        store.put("k", ["One."], 3600, "q", "lead", threads=long)
    assert mem.threads("k") == sql.threads("k")
    assert len(mem.threads("k")) == 4 and "\n" not in mem.threads("k")[0]


def test_an_outlets_other_articles_are_kept_for_go_deeper(monkeypatch):
    import provenance

    prov = provenance.from_results([_R("https://a.com/1"), _R("https://a.com/2"),
                                    _R("https://b.com/1"), _R("https://a.com/1")])
    assert [i.label for i in prov.items] == ["a.com", "b.com"]   # the panel is unchanged
    assert prov.items[0].also == ["https://a.com/2"]
    back = provenance.Provenance.from_json(prov.to_json())
    assert back.items[0].also == ["https://a.com/2"]

    class Cache:
        def resolve_episode(self, episode):
            return "k1"

        def script(self, key):
            return ["One."]

        def sources(self, key):
            return prov.to_json()

    monkeypatch.setattr(app_mod, "parse_episode_id", lambda e: ("k", 1))
    monkeypatch.setattr(app_mod, "SCRIPT_CACHE", Cache())
    _, urls = app_mod._parent_episode("u", "t", "k1@5")
    assert urls == ("https://a.com/1", "https://a.com/2", "https://b.com/1")


def test_a_tapped_thread_is_never_left_in_the_box():
    body = PAGE.split("function useOtherThread(text)")[1][:500]
    assert 'getElementById("goDeeperInput").value = "";' in body
    assert "confirmGoDeeper(text);" in body
    # A card that carried its thread still asks for the others.
    on = PAGE.split("function openGoDeeperOn(")[1][:2200]
    assert "if(goDeeperThreadOverride) return;" not in on
    assert "goDeeperThreadsOverride = (d.threads || []).slice(0, 3);" in on


def test_a_retold_rescue_never_speaks_about_its_material():
    heard = ("I can't confirm the latest figure from the material I was given "
             "about the Federal Reserve benchmark rate decision on Wednesday.")
    reader = sg._ScriptReader(_plan(heard=heard), sg.ScriptNotes())
    out = reader.feed(heard + " ")
    out += reader.finish()
    assert "material" not in " ".join(map(str, out))


def test_the_eval_cuts_the_parent_as_the_app_does():
    assert go_deeper_eval.HEARD_CHARS == app_mod.HEARD_CHARS
