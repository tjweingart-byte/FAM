"""What the kept episodes actually say - read-only (PROBLEMS.md §921, P0.1).

The 12.15.26 episode-quality packet found three defects by reading code and
two screenshots: a pronunciation line spoken aloud ("S A Y: Sélestat =
say-lay-S T A H"), half a sentence spoken as the last line, and JSON
punctuation handed to the voice. How *often* each happened in production
could not be seen from the code. This counts them, in the scripts that are
kept and replayed, so a fix can be seen to work and the bad rows retired.

For every kept script written in the window (`cache.recent`, which never
lists a private search), by origin - search, go_deeper, myfam, dailyfam,
trending, startup, push, other:

- marker residue in a kept sentence: `SAY`, `<<`, `>>`, a respelling beside
  `=`, a bare `=`, a line break inside a sentence;
- a last sentence with no terminal punctuation (a fragment);
- what the voice is handed (`speakable(respell(sentence))`) holding anything
  but letters, apostrophes, in-word hyphens, spaces and `. , ? !`;
- sentences over 25 words, and a rough timeline flag: three or more
  sentences in a row opening on a rising year;
- the writer's notices on /admin for the same question: stopped at its word
  valve or its length, ran out of room, continued at the tap, ended without
  its close or its closing lines, a malformed marker, a lost place in the
  JSON, a sentence kept from the voice.

Then `tools/length_report.py`'s own join (reused, not copied) for words,
seconds and speaking rate by voice. The twenty worst keys per origin are
listed so they can be retired on /admin, or here:

    python tools/script_audit.py --days 14
    python tools/script_audit.py --days 7 --json
    python tools/script_audit.py --days 7 --retire          # lists, changes nothing
    python tools/script_audit.py --days 7 --retire --yes    # retires (§903's Retire)
    python tools/script_audit.py --days 14 --characters voiced_characters.txt

`--characters FILE` (§925, P2.4) writes every distinct character the voice
was handed in the window, one a line with its code point and count, for
`verify_voice.py --tokenizer FILE` on the worker to ask the model's
tokenizer which it does not know.

Never writes unless `--retire --yes` is given. Run where the production data
is (a Render shell); here it reports nothing. No model, no network.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402
import episode_length  # noqa: E402
from config import settings  # noqa: E402
from paths import data_path  # noqa: E402

# Appended, never put first: tools/ holds its own trending_bank.py and
# voice_bank.py, which would otherwise shadow the app's for whatever imports
# them after this (a test process, §925).
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parent))
import length_report  # noqa: E402

#: Origins reported, in this order; anything else is reported as itself.
ORDER = ("search", "go_deeper", "myfam", "dailyfam", "trending", "startup",
         "push", "prefetch", "other")
#: Prose episodes: their sentence length and timeline are counted.
PROSE = ("search", "go_deeper", "other", "prefetch")

#: What a kept sentence must never hold.
RESIDUE = {
    "say": re.compile(r"\bSAY\s*[:=]"),
    "open_marker": re.compile(r"<<|<\s*[A-Z]{2,}"),
    "close_marker": re.compile(r">>"),
    "respelling": re.compile(r"=\s*[A-Za-z]+(?:-[A-Za-z]+)+"),
    "equals": re.compile(r"="),
    "line_break": re.compile(r"\n"),
}
_TERMINATED = re.compile(r"[.!?…][\"'”’)\]]*\s*$")
#: What the voice may be handed: letters, apostrophes, in-word hyphens,
#: spaces and the four marks it performs.
_VOICE_BAD = re.compile(r"[^\w\s'’.,?!-]|_|\d|(?<![A-Za-z])-|-(?![A-Za-z])")
_YEAR_OPEN = re.compile(r"^\W*(?:In|By|On|From|Since|After|Until|Before)?\s*"
                        r"(?:the\s+)?(1[0-9]{3}|20[0-9]{2})s?\b", re.I)
LONG_SENTENCE = 25

#: The writer's notices on /admin that name a defect, by the words of their
#: kind (`pipeline_errors.record`'s second argument).
NOTICES = {
    "valve": "stopped at its word valve",
    "clock_cut": "stopped at its length before the script's end",
    "out_of_room": "ran out of room",
    "continued": "continued at the tap",
    "close_lost": "ended without its close",
    "no_closing_lines": "ended without its closing lines",
    "malformed_marker": "a malformed marker was removed",
    "lost_place": "the reader lost its place",
    "unknown_section": "named a section the reader does not know",
    "kept_from_voice": "a sentence that was not speech was kept from the voice",
    "mended": "a sentence was mended before the voice",
    "short": "script well under its length",
}


# --------------------------------------------------------------------------
# One script, pure (tested without a database)
# --------------------------------------------------------------------------
def voice_text(sentence: str) -> str:
    """What the voice is handed for `sentence`: the lexicon's respelling,
    then `spoken_text`. Never raises."""
    try:
        from pronunciation import respell
        from spoken_text import speakable

        return speakable(respell(sentence))
    except Exception:  # noqa: BLE001 - an audit never stops on one row
        return sentence


def timeline(sentences: list) -> bool:
    """Three or more sentences in a row opening on a rising year."""
    run, last = 0, None
    for sentence in sentences:
        m = _YEAR_OPEN.match(str(sentence))
        year = int(m.group(1)) if m else None
        if year is not None and (last is None or year > last):
            run = run + 1 if last is not None else 1
            if run >= 3:
                return True
            last = year
        else:
            run, last = (1, year) if year is not None else (0, None)
    return False


def audit_script(sentences: list) -> dict:
    """The defects one kept script holds, each with its sentences."""
    sentences = [str(s) for s in sentences or () if str(s).strip()]
    out: dict = {"sentences": len(sentences)}
    residue: dict = defaultdict(list)
    for s in sentences:
        for name, pattern in RESIDUE.items():
            if pattern.search(s):
                residue[name].append(s[:160])
    out["residue"] = dict(residue)
    out["fragment_end"] = bool(sentences) and not _TERMINATED.search(sentences[-1])
    if out["fragment_end"]:
        out["last"] = sentences[-1][-160:]
    voiced = []
    for s in sentences:
        said = voice_text(s)
        bad = sorted(set(_VOICE_BAD.findall(said)))
        if bad:
            voiced.append({"sentence": s[:160], "voiced": said[:200], "chars": bad})
    out["voice_residue"] = voiced
    long = [s for s in sentences if episode_length.count_words(s) > LONG_SENTENCE]
    out["long_sentences"] = len(long)
    out["timeline"] = timeline(sentences)
    # The one contract (§930), counted as on every other surface. A kept
    # script has no paragraph map, so only its sentence-level checks.
    import episode_contract

    out["contract"] = episode_contract.codes(episode_contract.check(
        episode_contract.from_sentences(sentences)))
    return out


def score(row: dict) -> int:
    """How bad a row is, for the worst-first list: a spoken defect counts
    most, then a notice, then the writing flags."""
    a = row["audit"]
    return (5 * (len(a["residue"]) + bool(a["fragment_end"]))
            + 3 * len(a["voice_residue"])
            + 2 * sum(row.get("notices", {}).values())
            + a["long_sentences"] // 3 + bool(a["timeline"]))


def summarise(rows: list, worst: int = 20) -> dict:
    by: dict = defaultdict(list)
    for row in rows:
        by[row["type"]].append(row)
    names = [t for t in ORDER if t in by] + sorted(set(by) - set(ORDER))
    out: dict = {"scripts": len(rows), "types": {}}
    for name in names:
        group = by[name]
        n = len(group)

        def count(test):
            return sum(1 for r in group if test(r))

        residue = Counter(k for r in group for k in r["audit"]["residue"])
        notices = Counter()
        for r in group:
            notices.update({k: 1 for k, v in r.get("notices", {}).items() if v})
        entry = {
            "scripts": n,
            "with_residue": count(lambda r: r["audit"]["residue"]),
            "residue": dict(residue),
            "fragment_end": count(lambda r: r["audit"]["fragment_end"]),
            "voice_residue": count(lambda r: r["audit"]["voice_residue"]),
            "notices": dict(notices),
            "contract": dict(sum((Counter(r["audit"].get("contract") or {})
                                  for r in group), Counter())),
        }
        if name in PROSE:
            entry["long_sentences"] = sum(r["audit"]["long_sentences"] for r in group)
            entry["sentences"] = sum(r["audit"]["sentences"] for r in group)
            entry["timeline"] = count(lambda r: r["audit"]["timeline"])
        ranked = sorted((r for r in group if score(r) > 0),
                        key=lambda r: (-score(r), -r.get("created", 0)))
        entry["worst"] = [{"key": r["key"], "query": r["query"][:80],
                           "score": score(r), "why": why(r)} for r in ranked[:worst]]
        out["types"][name] = entry
    return out


def why(row: dict) -> str:
    a = row["audit"]
    parts = [f"residue:{','.join(sorted(a['residue']))}"] if a["residue"] else []
    if a["fragment_end"]:
        parts.append("ends mid-sentence")
    if a["voice_residue"]:
        chars = sorted({c for v in a["voice_residue"] for c in v["chars"]})
        parts.append("voice handed " + " ".join(repr(c) for c in chars[:8]))
    parts += [k for k, v in row.get("notices", {}).items() if v]
    if a["timeline"]:
        parts.append("timeline")
    if a["long_sentences"]:
        parts.append(f"{a['long_sentences']} long")
    return "; ".join(parts)


# --------------------------------------------------------------------------
# Reading the stores
# --------------------------------------------------------------------------
def notices_by_query(errors_db: str, since: float) -> dict:
    """{query: Counter of NOTICES keys} from /admin's errors in the window."""
    out: dict = defaultdict(Counter)
    try:
        with closing(db.connect(errors_db)) as conn:
            rows = conn.execute("SELECT kind, query FROM errors WHERE at >= ?",
                                (since,)).fetchall()
    except Exception as exc:  # noqa: BLE001 - a machine with no errors store
        print(f"(no errors store: {exc})", file=sys.stderr)
        return {}
    for kind, query in rows:
        for name, words in NOTICES.items():
            if words in str(kind or ""):
                out[length_report._norm(query)][name] += 1
    return out


def collect(scripts_db: str, errors_db: str, days: float) -> list:
    """One dict per kept script written in the last `days`."""
    if not Path(scripts_db).exists() and not settings_has_database():
        print(f"(no script cache at {scripts_db})", file=sys.stderr)
        return []
    import cache as cache_mod

    since = time.time() - days * 86400 if days else 0
    try:
        store = cache_mod.SqliteScriptCache(scripts_db)
        entries = [e for e in store.recent(limit=1_000_000)
                   if float(e.get("created") or 0) >= since]
    except Exception as exc:  # noqa: BLE001
        print(f"(could not read the script cache: {exc})", file=sys.stderr)
        return []
    next_lines = {length_report._norm(e.get("thread")) for e in entries if e.get("thread")}
    notices = notices_by_query(errors_db, since)
    rows = []
    for e in entries:
        sentences = store.get(e["key"], current=False) or []
        rows.append({
            "key": e["key"], "query": str(e.get("query") or ""),
            "created": float(e.get("created") or 0),
            "type": length_report.episode_type(
                e.get("origin"), e.get("minutes"), e.get("query"), next_lines),
            "audit": audit_script(sentences),
            "notices": dict(notices.get(length_report._norm(e.get("query")), {})),
        })
    return rows


def voiced_characters(scripts_db: str, days: float) -> Counter:
    """Every character the voice was handed, over the kept scripts written
    in the last `days`, by count (§925, P2.4). Read-only."""
    found: Counter = Counter()
    if not Path(scripts_db).exists() and not settings_has_database():
        return found
    import cache as cache_mod

    since = time.time() - days * 86400 if days else 0
    try:
        store = cache_mod.SqliteScriptCache(scripts_db)
        for e in store.recent(limit=1_000_000):
            if float(e.get("created") or 0) < since:
                continue
            for sentence in store.get(e["key"], current=False) or ():
                found.update(voice_text(str(sentence)))
    except Exception as exc:  # noqa: BLE001
        print(f"(could not read the script cache: {exc})", file=sys.stderr)
    return found


def characters_text(found: Counter) -> str:
    """One line a character: "U+00E9\té\t12", most used first. A space and
    the other blanks are named, so a line is never empty."""
    lines = []
    for ch, n in sorted(found.items(), key=lambda kv: (-kv[1], kv[0])):
        shown = {" ": "SPACE", "\t": "TAB", "\n": "NEWLINE"}.get(ch, ch)
        lines.append(f"U+{ord(ch):04X}\t{shown}\t{n}")
    return "\n".join(lines) + ("\n" if lines else "")


def settings_has_database() -> bool:
    import os

    return bool(os.environ.get("DATABASE_URL"))


def render(report: dict) -> str:
    lines = [f"Kept scripts audited: {report['scripts']} "
             f"(last {report.get('days', '?')} days)"]
    if not report["types"]:
        lines.append("  no kept scripts in the window")
    for name, t in report["types"].items():
        lines.append(f"\n  {name}: {t['scripts']} script(s)")
        lines.append(f"    residue in a kept sentence: {t['with_residue']}  {t['residue']}")
        lines.append(f"    last sentence a fragment:   {t['fragment_end']}")
        lines.append(f"    voice handed non-speech:    {t['voice_residue']}")
        if "long_sentences" in t:
            lines.append(f"    sentences over {LONG_SENTENCE} words: {t['long_sentences']} of "
                         f"{t['sentences']}; timelines: {t['timeline']}")
        if t.get("contract"):
            lines.append(f"    the contract's checks (§930): {t['contract']}")
        if t["notices"]:
            lines.append(f"    notices for the same question: {t['notices']}")
        for w in t["worst"]:
            lines.append(f"      {w['score']:>3}  {w['key'][:16]}  {w['query'][:48]!r}  {w['why']}")
    length = report.get("length")
    if length:
        lines.append("\n" + length_report.render(length))
    return "\n".join(lines)


def weekly(report: dict, listening: Optional[dict] = None, day: str = "") -> str:
    """The week's audit as Markdown, to paste into PROBLEMS.md (§932, Phase
    6): one row per origin - scripts, residue, a fragment end, the voice
    handed non-speech, the contract's checks, a lost close - then the
    listening sheet's share of yes by surface, and the length line. The same
    numbers every week, so a week is read against the one before."""
    import datetime as _dt

    day = day or _dt.date.today().isoformat()
    lines = [f"### Weekly script audit, {day}", "",
             f"{report['scripts']} kept script(s), the last {report.get('days', 7):g} days. "
             "`python tools/script_audit.py --weekly` on production.", "",
             "| origin | scripts | residue | fragment end | voice non-speech | "
             "contract | close lost |", "|---|---|---|---|---|---|---|"]
    for name, t in report["types"].items():
        contract = ", ".join(f"{k} {v}" for k, v in sorted(t.get("contract", {}).items())) or "-"
        lost = t.get("notices", {}).get("close_lost", 0)
        lines.append(f"| {name} | {t['scripts']} | {t['with_residue']} | {t['fragment_end']} | "
                     f"{t['voice_residue']} | {contract} | {lost} |")
    if not report["types"]:
        lines.append("| - | 0 | | | | | |")
    if listening:
        lines += ["", "Listening sheet, share of yes (answered):", ""]
        for surface, metrics in sorted(listening.items()):
            cells = ", ".join(f"{m.replace('listen_', '')} {c['share']:.0%} ({c['answered']})"
                              for m, c in sorted(metrics.items()))
            lines.append(f"- {surface}: {cells}")
    kinds = (report.get("length") or {}).get("types") or {}
    if kinds:
        lines += ["", "| origin | episodes | median s | p90 s | median tail s | over cap |",
                  "|---|---|---|---|---|---|"]
        for name, t in kinds.items():
            secs, tail = t.get("seconds") or {}, t.get("tail_seconds") or {}
            over = t.get("over_cap")
            lines.append(f"| {name} | {t.get('episodes', 0)} | {secs.get('median', '-')} | "
                         f"{secs.get('p90', '-')} | {tail.get('median', '-')} | "
                         f"{'-' if over is None else f'{over:.0%}'} |")
    return "\n".join(lines) + "\n"


def weekly_from_databases(days: float = 7, scripts_db: str = "", quality_db: str = "",
                          errors_db: str = "") -> str:
    """`--weekly`'s Markdown from this server's own databases (/admin's
    Weekly audit button, §932). Read-only."""
    scripts_db = scripts_db or data_path("CACHE_PATH", "scripts.db", settings.cache_path)
    quality_db = quality_db or data_path("EPISODE_QUALITY_DB", "episode_quality.db", None)
    errors_db = errors_db or data_path("PIPELINE_ERRORS_DB", "pipeline_errors.db", None)
    report = summarise(collect(scripts_db, errors_db, days), 5)
    report["days"] = days
    limits = episode_length.limits_for("myfam")
    report["length"] = length_report.summarise(
        length_report.collect(scripts_db, quality_db, days),
        limits.ceiling_sec, limits.target_sec)
    listening = None
    try:
        import episode_quality

        if Path(quality_db).exists():
            listening = episode_quality.listening_summary(
                episode_quality.QualityStore(quality_db))
    except Exception:  # noqa: BLE001 - the audit stands without it
        listening = None
    return weekly(report, listening)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--days", type=float, default=14)
    parser.add_argument("--scripts-db", default="")
    parser.add_argument("--quality-db", default="")
    parser.add_argument("--errors-db", default="")
    parser.add_argument("--worst", type=int, default=20)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--weekly", action="store_true",
                        help="the last 7 days as Markdown to paste into "
                             "PROBLEMS.md, with the listening sheet (§932)")
    parser.add_argument("--retire", action="store_true",
                        help="list the kept rows with residue or a fragment; "
                             "with --yes, retire them")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--characters", default="", metavar="FILE",
                        help="write every character the voice was handed in "
                             "the window to FILE, for verify_voice.py --tokenizer")
    args = parser.parse_args(argv)
    if args.weekly and args.days == 14:
        args.days = 7
    scripts_db = args.scripts_db or data_path("CACHE_PATH", "scripts.db",
                                              settings.cache_path)
    quality_db = args.quality_db or data_path("EPISODE_QUALITY_DB",
                                              "episode_quality.db", None)
    errors_db = args.errors_db or data_path("PIPELINE_ERRORS_DB",
                                            "pipeline_errors.db", None)
    if args.characters:
        found = voiced_characters(scripts_db, args.days)
        Path(args.characters).write_text(characters_text(found), encoding="utf-8")
        print(f"wrote {len(found)} distinct character(s) to {args.characters}")
        return 0
    rows = collect(scripts_db, errors_db, args.days)
    report = summarise(rows, args.worst)
    report["days"] = args.days
    limits = episode_length.limits_for("myfam")
    episodes = length_report.collect(scripts_db, quality_db, args.days)
    report["length"] = length_report.summarise(episodes, limits.ceiling_sec,
                                               limits.target_sec)
    if args.retire:
        bad = [r for r in rows if r["audit"]["residue"] or r["audit"]["fragment_end"]
               or r["audit"]["voice_residue"]]
        report["retire"] = [{"key": r["key"], "query": r["query"], "why": why(r)}
                            for r in bad]
        if args.yes and bad:
            import cache as cache_mod

            store = cache_mod.SqliteScriptCache(scripts_db)
            report["retired"] = [r["key"] for r in bad if store.retire(r["key"])]
    if args.weekly:
        print(weekly_from_databases(args.days, scripts_db, quality_db, errors_db))
        return 0
    if args.json:
        print(json.dumps(report, indent=1, default=str))
    else:
        print(render(report))
        for r in report.get("retire", ()):
            print(f"  retire {r['key']}  {r['query'][:60]!r}  {r['why']}")
        if args.retire and not args.yes:
            print(f"\n  {len(report.get('retire', ()))} row(s) listed; nothing "
                  "changed. Add --yes to retire them.")
        elif "retired" in report:
            print(f"\n  retired {len(report['retired'])} row(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
