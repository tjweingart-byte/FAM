"""How often FAM's categorisers agree about an episode (§209).

An episode is categorised up to three times, by three things that never
consult each other:

* the **keyword map** (`topics.tags_for_text`) reads the question's words;
* the **composer** (`stories.compose`) names a live story's category from
  headlines, before anything is researched (§188);
* the **writer** names it on its `<<CATEGORY:>>` line, after the research
  (§189).

Every written episode logs what each said - `note`, called beside the cache
write on all four write paths (a tap, prefetch, the DailyFAM edition, the
Trending edition) - into the `category_audit` table of the category tree's
own database. `summary` turns that into the numbers: how often the writer's
category could be placed at all, and how often the writer agrees with the
composer and with the keywords on the facet. `python tools/categories_report.py
--audit` prints them with the commonest disagreements.

A log and nothing else. Nothing ranks on it, it costs one local insert per
written episode, and a failure records nothing rather than costing the
episode.
"""

from __future__ import annotations

import logging
import time
from typing import Optional

log = logging.getLogger("fam.category_audit")


def composer_category(query: str, now: Optional[float] = None) -> str:
    """The composer's category for the live story whose question is `query`,
    from the pool or the Trending edition, or "" when no story asks it.
    Local reads only."""
    want = (query or "").strip()
    if not want:
        return ""
    try:
        import stories

        held = list(stories.pool().held(now))
    except Exception:  # noqa: BLE001 - a log line's input, never a failure
        held = []
    try:
        import trending_bank

        held += list(trending_bank.stories_now(now))
    except Exception:  # noqa: BLE001
        pass
    for story in held:
        if (getattr(story, "query", "") or "").strip() == want:
            return getattr(story, "category", "") or ""
    return ""


def note(query: str, words: str, origin: str = "",
         composer: Optional[str] = None, at: float = 0.0,
         nando: Optional[dict] = None, key: str = "") -> dict:
    """Log what each categoriser said about one written episode, and return
    the row. `composer` is looked up when not given. `nando` is
    `ScriptNotes.category_settled` when Nando filed the episode (§371): his
    node at the request and after the writer, and how each was found.
    `key` is the episode's cache key, for the answer key (§381). Never
    raises."""
    row: dict = {}
    try:
        import stories
        import topics

        writer, step = (stories.resolve_category_step(words) if words
                        else ("", ""))
        if composer is None:
            composer = composer_category(query)
        keywords = topics.facets_only(topics.tags_for_text(query or ""))
        row = {
            "origin": origin or "",
            "query": query or "",
            "words": words or "",
            "writer": writer,
            "writer_step": step,
            "writer_facet": stories.facet_for(writer) if writer else "",
            "composer": composer or "",
            "composer_facet": (stories.facet_for(composer) if composer else ""),
            "keywords": " ".join(sorted(keywords)),
            "key": key or "",
        }
        if nando:
            row.update(nando_request=nando.get("request", "") or "",
                       nando_request_how=nando.get("request_how", "") or "",
                       nando=nando.get("node", "") or "",
                       nando_how=nando.get("how", "") or "",
                       nando_confidence=str(nando.get("confidence", "") or ""),
                       nando_ambiguous=nando.get("ambiguous", "") or "",
                       nando_prior=nando.get("prior", "") or "",
                       nando_prior_source=nando.get("prior_source", "") or "")
        topics.category_tree().note_written(row, at=at)
    except Exception:  # noqa: BLE001 - a log, never the episode
        log.exception("could not log a categorisation")
    if words and not row.get("writer"):
        _embed_now(words)
    return row


def _embed_now(words: str) -> None:
    """Embed the writer's words for the nearest-node reader now (§751).

    The readers of a written episode's category ask `category_near` with
    `inline=0` - nothing is embedded on a page load - so words no phrase
    places came back "" on the first tile, card and player drawn after the
    episode was stored, and were placed only on a later read: one episode
    could wear two pictures. Here the script is already stored, on a path
    nobody is waiting on, so the one text is embedded inline once and every
    reader after finds it. Only words the phrases do not place need it.
    Never raises; no model is no answer, as before."""
    try:
        import category_near

        category_near.lookup(words, inline=1)
    except Exception:  # noqa: BLE001 - a warm-up, never the episode
        log.exception("could not embed a written category")


def _nando_summary(rows: list, examples: int) -> dict:
    """Nando's numbers (§371): how many episodes he filed, how often the
    writer confirmed his request node, narrowed it or made him re-file, how
    each request node was found, and the re-files themselves."""
    filed = [r for r in rows if r.get("nando") or r.get("nando_request")]
    how: dict = {}
    found: dict = {}
    for r in filed:
        how[r.get("nando_how") or "?"] = how.get(r.get("nando_how") or "?", 0) + 1
        key = r.get("nando_request_how") or "unplaced"
        found[key] = found.get(key, 0) + 1
    refiled = [r for r in filed if r.get("nando_how") == "refiled"]
    # Where the picture and the category page would differ from the old
    # reader's: the writer's words placed by phrases (§209) against Nando's.
    moved = [r for r in filed if r.get("nando") and r.get("nando") != r.get("writer")]
    unsure = [r for r in filed if "~broader" in (r.get("nando_request_how") or "")]
    names: dict = {}
    for r in filed:
        for name in (r.get("nando_ambiguous") or "").split():
            names[name] = names.get(name, 0) + 1
    return {
        "filed": len(filed),
        # Every write path apart (§501): a search, prefetch, each edition.
        # The background paths are as much his work as a search, so how
        # often he files each is its own number, never one blended rate.
        "by_origin": _nando_by_origin(rows),
        "differs_from_writer_words": len(moved),
        # Filed under the parent because the placement was unsure (§373).
        "broader_when_unsure": len(unsure),
        # Names that meant two things and nothing decided, most common first.
        "undecided_names": dict(sorted(names.items(), key=lambda kv: -kv[1])),
        "after_the_writer": dict(sorted(how.items())),
        "at_the_request": dict(sorted(found.items())),
        "refiled_rate": _rate(len(refiled), len(filed)),
        "refiled": [{"query": r["query"], "request": r.get("nando_request", ""),
                     "after": r.get("nando", ""), "words": r["words"]}
                    for r in refiled[:examples]],
    }


def _nando_by_origin(rows: list) -> dict:
    """Per origin: episodes written, how many Nando filed (a node stored
    with the episode), and the rate - None, not 0, with no episodes."""
    out: dict = {}
    for r in rows:
        origin = r.get("origin") or "?"
        entry = out.setdefault(origin, {"episodes": 0, "filed": 0})
        entry["episodes"] += 1
        if r.get("nando"):
            entry["filed"] += 1
    for entry in out.values():
        entry["filed_rate"] = _rate(entry["filed"], entry["episodes"])
    return dict(sorted(out.items()))


def _answer_key(days: float, examples: int) -> dict:
    try:
        from agents import training

        return training.report(days, examples) if training.exists() else {}
    except Exception:  # noqa: BLE001 - a report line, never the report
        log.exception("could not compare nando with the answer key")
        return {}


def _rate(hits: int, of: int) -> Optional[float]:
    # None, not 0, when nothing was measured: "no data" and "never agrees"
    # are different facts (the rule prefetch's report keeps).
    return round(hits / of, 3) if of else None


def summary(days: float = 7.0, now: Optional[float] = None,
            examples: int = 10) -> dict:
    """The agreement numbers over the last `days`.

    * `placed` - the writer named a category and the tree could place it.
    * `writer_vs_composer` - same facet, over episodes both categorised.
    * `writer_vs_keywords` - the writer's facet is one the keyword map found,
      over episodes where both said something.
    * `disagreements` - the commonest (writer facet, other facet) pairs, and
      a few example questions for each kind.
    """
    import topics

    now = time.time() if now is None else now
    rows = topics.category_tree().audit_rows(since=now - days * 86400)
    worded = [r for r in rows if r["words"]]
    placed = [r for r in worded if r["writer"]]
    both = [r for r in placed if r["composer"]]
    with_keys = [r for r in placed if r["keywords"]]
    composer_agrees = [r for r in both
                       if r["writer_facet"] == r["composer_facet"]]
    keyword_agrees = [r for r in with_keys
                      if r["writer_facet"] in r["keywords"].split()]
    pairs: dict = {}
    for r in both:
        if r["writer_facet"] != r["composer_facet"]:
            pair = (r["composer_facet"] or "?", r["writer_facet"] or "?")
            pairs[pair] = pairs.get(pair, 0) + 1
    by_origin: dict = {}
    for r in rows:
        by_origin[r["origin"] or "?"] = by_origin.get(r["origin"] or "?", 0) + 1
    unplaced = [r for r in worded if not r["writer"]]
    return {
        "days": days,
        "episodes": len(rows),
        "by_origin": dict(sorted(by_origin.items())),
        "worded": len(worded),
        "placed": len(placed),
        "placed_rate": _rate(len(placed), len(worded)),
        "with_composer": len(both),
        "writer_vs_composer": _rate(len(composer_agrees), len(both)),
        "with_keywords": len(with_keys),
        "writer_vs_keywords": _rate(len(keyword_agrees), len(with_keys)),
        "nando": _nando_summary(rows, examples),
        # How his filings agree with the answer key (§381), once it has
        # graded anything; never creates the agents' store.
        "answer_key": _answer_key(days, examples),
        "composer_to_writer": [
            {"composer": a, "writer": b, "episodes": n}
            for (a, b), n in sorted(pairs.items(), key=lambda kv: -kv[1])],
        "examples": {
            "unplaced": [{"query": r["query"], "words": r["words"]}
                         for r in unplaced[:examples]],
            "composer_disagrees": [
                {"query": r["query"], "composer": r["composer"],
                 "writer": r["writer"]}
                for r in both if r["writer_facet"] != r["composer_facet"]
            ][:examples],
            "keywords_disagree": [
                {"query": r["query"], "keywords": r["keywords"],
                 "writer": r["writer"]}
                for r in with_keys
                if r["writer_facet"] not in r["keywords"].split()
            ][:examples],
        },
    }
