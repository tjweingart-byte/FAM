"""How long episodes really run, by type - read-only (rule:content-driven-length).

The distribution the structured-script work is judged on: for every episode
whose audio was kept, its true length (the kept PCM's frames over its sample
rate, never an estimate), its words, its voice's speaking rate and the quiet
after its last sentence, split by episode type, each with median, p90 and max.
Content-driven episodes (myFAM, DailyFAM, Trending, Start here, push) add what
their length record says - the planned budget, whether a repair fired - and
episodes with a selected length (searchFAM, Go Deeper) are checked against the
time the listener chose.

Three stores, joined by the episode's key:
- `episode_audio` (scripts.db): frames, sample rate, sentences, starts, voice.
- `scripts` (scripts.db): origin (where it was asked for), minutes, query, and
  `thread` and `threads` - the NEXT and THREADS lines, which is how a Go
  Deeper is told from a search: a row asked in another row's way down was
  asked from it.
- `episodes` (episode_quality.db): words, budget and `measures.length`.
With DATABASE_URL set, `db.connect` reads the same tables in Postgres.

    python tools/length_report.py                    # last 14 days
    python tools/length_report.py --days 3 --json    # machine-readable
    python tools/length_report.py --cap 135 --target 90
    python tools/length_report.py --since 2026-12-11  # before/after a change

`--since` splits every share by when the script was written (§918), so
"over 2:15" can be read for episodes written under §882's cap alone. Each
episode also says how many times its kept script was voiced, and in which
voices, so a cut can be told from a re-voicing of the same script.

Run where the production data is (a Render shell); here it reports nothing.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import defaultdict
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402
import episode_length  # noqa: E402
from config import settings  # noqa: E402
from paths import data_path  # noqa: E402

#: The types reported, in this order; anything else is reported as itself.
ORDER = ("myfam", "dailyfam", "trending", "startup", "push", "search",
         "go_deeper", "prefetch", "other")
#: Types whose length the listener chose (searchFAM's Length bubble).
SELECTED = ("search", "go_deeper")
#: Speaking rates outside this band are a broken row, not a voice.
WPM_BAND = (60, 260)


# --------------------------------------------------------------------------
# Per-episode measures, pure (tested without a database)
# --------------------------------------------------------------------------
def audio_seconds(frames, sample_rate) -> float | None:
    """The kept audio's true length, or None when the row cannot say (rows
    kept before `frames` existed)."""
    try:
        frames, sample_rate = int(frames or 0), int(sample_rate or 0)
    except (TypeError, ValueError):
        return None
    if frames <= 0 or sample_rate <= 0:
        return None
    return frames / sample_rate


def speaking_rate(sentences: list, starts: list) -> float | None:
    """Words per minute: every sentence but the last over the last one's
    start - the same measure as `tools/length_calibrate.py`, so the tail is
    left out."""
    if len(sentences) < 3 or len(starts) != len(sentences):
        return None
    spoken_until = float(starts[-1])
    if spoken_until <= 5:
        return None
    words = episode_length.count_words(" ".join(str(s) for s in sentences[:-1]))
    wpm = words / (spoken_until / 60.0)
    return wpm if WPM_BAND[0] <= wpm <= WPM_BAND[1] else None


def tail_seconds(sentences: list, starts: list, seconds: float,
                 wpm: float | None) -> float | None:
    """The audio after the last sentence is said: the room tone `_finish`
    pads with (non-script audio). The last sentence's own length is
    estimated at this episode's rate; None when there is no rate."""
    if not sentences or not starts or not wpm or seconds is None:
        return None
    last = episode_length.count_words(str(sentences[-1])) * 60.0 / wpm
    return max(0.0, seconds - float(starts[-1]) - last)


def episode_type(origin: str, minutes, query: str, next_lines: set) -> str:
    """The reported type. A Go Deeper is a row asked in another row's NEXT
    words (its origin is the surface it was tapped on); a stored origin
    otherwise; "" (rows written before origins were kept) is "other"."""
    origin = str(origin or "").strip().lower()
    if _norm(query) in next_lines and origin not in episode_length.COVERED_KINDS:
        return "go_deeper"
    if origin in ("", "tap", "share", "explore"):
        return "other"
    return origin


def _norm(text: str) -> str:
    return " ".join(str(text or "").lower().split())


# --------------------------------------------------------------------------
# Summaries
# --------------------------------------------------------------------------
def spread(values: list) -> dict:
    """n, median, p90, max - or n alone when empty."""
    values = sorted(v for v in values if v is not None)
    if not values:
        return {"n": 0}
    p90 = (statistics.quantiles(values, n=10)[-1] if len(values) >= 10
           else values[-1])
    return {"n": len(values), "median": round(statistics.median(values), 1),
            "p90": round(p90, 1), "max": round(values[-1], 1)}


def share(values: list, test) -> float | None:
    values = [v for v in values if v is not None]
    if not values:
        return None
    return round(sum(1 for v in values if test(v)) / len(values), 3)


def _frame_held(structure: dict) -> bool:
    """Whether the lede, nut graf and close were written within their
    sentence limits (§882), read from the config the writer was given."""
    s = episode_length.structure("myfam")
    for name in ("lede", "nut_graf", "close"):
        limit = s.section(name)
        written = (structure.get(name) or {}).get("sentences")
        if written is None or not (limit.min_sentences <= written <= limit.max_sentences):
            return False
    return True


def summarise(episodes: list, cap: float, target: float) -> dict:
    """The report, from per-episode dicts (`collect`'s rows)."""
    by_type: dict = defaultdict(list)
    for ep in episodes:
        by_type[ep["type"]].append(ep)
    out: dict = {"cap_seconds": cap, "target_seconds": target, "types": {}}
    names = [t for t in ORDER if t in by_type] + sorted(set(by_type) - set(ORDER))
    for name in names:
        rows = by_type[name]
        secs = [r["seconds"] for r in rows]
        entry = {
            "episodes": len(rows),
            "seconds": spread(secs),
            "words": spread([r["words"] for r in rows]),
            "wpm": spread([r["wpm"] for r in rows]),
            "tail_seconds": spread([r["tail"] for r in rows]),
            "over_cap": share(secs, lambda s: s > cap),
            "over_2m45": share(secs, lambda s: s > 165),
            "under_1m50": share(secs, lambda s: s < 110),
        }
        if name in SELECTED:
            over = [r["seconds"] - r["minutes"] * 60 for r in rows
                    if r["seconds"] is not None and r["minutes"]]
            entry["over_selected"] = share(over, lambda d: d > 1.0)
            entry["over_selected_seconds"] = spread([d for d in over if d > 1.0])
            entry["minutes"] = dict(sorted(
                {str(m): sum(1 for r in rows if r["minutes"] == m)
                 for m in {r["minutes"] for r in rows}}.items()))
            entry["from_browse_script"] = sum(1 for r in rows if r.get("length"))
        lengths = [r["length"] for r in rows if r.get("length")]
        if lengths:
            entry["content_driven"] = {
                "with_record": len(lengths),
                "budget_words": spread([lr.get("budget_words") for lr in lengths]),
                "final_words": spread([lr.get("final_words") for lr in lengths]),
                "repaired": share(lengths, lambda lr: bool(lr.get("repairs"))),
                "repair_rejected": share(lengths,
                                         lambda lr: bool(lr.get("repair_rejected"))),
                "statuses": dict(sorted(
                    _count(lr.get("status") or "?" for lr in lengths).items())),
            }
        shaped = [lr["structure"] for lr in lengths
                  if isinstance(lr.get("structure"), dict)]
        if shaped:
            revised = [lr for lr in lengths if "revised" in lr]
            entry["structured"] = {
                "with_structure": len(shaped),
                "prose": share(shaped, lambda st: st.get("mode") == "prose"),
                "frame_held": share(shaped, _frame_held),
                "long_sentences": share(shaped, lambda st: bool(st.get("long_sentences"))),
                "trimmed": share(shaped, lambda st: bool(st.get("trimmed"))),
                "revised": share(revised, lambda lr: bool(lr.get("revised"))),
                "body_paragraphs": spread([(st.get("body") or {}).get("spoken_paragraphs")
                                           for st in shaped]),
                "spoken_words": spread([st.get("spoken_words") for st in shaped]),
            }
        out["types"][name] = entry
    voices: dict = defaultdict(list)
    for ep in episodes:
        if ep["wpm"]:
            voices[ep["voice"] or "?"].append(ep["wpm"])
    out["wpm_by_voice"] = {v: spread(r) for v, r in sorted(voices.items())}
    # One kept script voiced in several voices is several rows here (§918):
    # a cut in one voice and a whole reading in another is one script.
    per_key: dict = {}
    for ep in episodes:
        per_key.setdefault(ep.get("key") or id(ep), set()).add(ep.get("voice") or "?")
    out["voicings"] = {
        "scripts": len(per_key), "audio_rows": len(episodes),
        "voiced_more_than_once": sum(1 for v in per_key.values() if len(v) > 1),
        "voices_per_script": spread([len(v) for v in per_key.values()]),
    }
    out["configured_wpm"] = episode_length.config()["voice_wpm"]
    return out


def split_since(episodes: list, date: str, cap: float, target: float) -> dict:
    """The report twice: scripts written before `date` (UTC) and from it on
    (§918). A row whose script has no written time counts as before."""
    import datetime as _dt

    at = _dt.datetime.strptime(date, "%Y-%m-%d").replace(
        tzinfo=_dt.timezone.utc).timestamp()
    after = [e for e in episodes if (e.get("written") or 0) >= at]
    before = [e for e in episodes if (e.get("written") or 0) < at]
    return {"date": date, "before": summarise(before, cap, target),
            "after": summarise(after, cap, target)}


def _count(items) -> dict:
    counts: dict = defaultdict(int)
    for item in items:
        counts[item] += 1
    return counts


# --------------------------------------------------------------------------
# Reading the stores
# --------------------------------------------------------------------------
def collect(scripts_db: str, quality_db: str, days: float) -> list:
    """One dict per kept episode audio written in the last `days`."""
    since = time.time() - days * 86400 if days else 0
    try:
        with closing(db.connect(scripts_db)) as conn:
            audio = conn.execute(
                "SELECT key, voice, sample_rate, frames, sentences, starts"
                " FROM episode_audio WHERE created >= ?", (since,)).fetchall()
            meta = {r[0]: r[1:] for r in conn.execute(
                "SELECT key, origin, minutes, query, thread, threads FROM scripts"
            ).fetchall()}
            # When each script was written (§918's `--since`).
            written = dict(conn.execute("SELECT key, created FROM scripts").fetchall())
    except Exception as exc:  # noqa: BLE001 - a machine with no episodes
        print(f"(no kept episodes here: {exc})", file=sys.stderr)
        return []
    # Every way down a stored episode offered: its NEXT line and its
    # THREADS lines (newline-joined in the row).
    next_lines = {_norm(line) for row in meta.values()
                  for line in [row[3], *str(row[4] or "").split("\n")] if line}
    quality: dict = {}
    try:
        with closing(db.connect(quality_db)) as conn:
            for key, words, budget, measures in conn.execute(
                    "SELECT key, words, word_budget, measures FROM episodes"
                    " WHERE at >= ? ORDER BY at", (since - 86400,)).fetchall():
                quality[key] = (words, budget, measures)  # newest wins
    except Exception as exc:  # noqa: BLE001 - the audio still reports
        print(f"(no quality rows: {exc})", file=sys.stderr)
    episodes = []
    for key, voice, rate_hz, frames, sentences, starts in audio:
        try:
            sentences, starts = json.loads(sentences), json.loads(starts)
        except (TypeError, ValueError):
            continue
        origin, minutes, query, _thread, _threads = meta.get(key, ("", 0, "", "", ""))
        seconds = audio_seconds(frames, rate_hz)
        if seconds is None:
            continue  # kept before frames existed: no true length
        wpm = speaking_rate(sentences, starts)
        words, _budget, measures = quality.get(key, (None, 0, "{}"))
        try:
            length = (json.loads(measures or "{}") or {}).get("length") or {}
        except (TypeError, ValueError):
            length = {}
        episodes.append({
            "key": key, "voice": voice, "seconds": seconds, "wpm": wpm,
            "minutes": float(minutes or 0),
            "words": words if words else episode_length.count_words(
                " ".join(str(s) for s in sentences)),
            "tail": tail_seconds(sentences, starts, seconds, wpm),
            "type": episode_type(origin, minutes, query, next_lines),
            "length": length,
            "written": written.get(key),
        })
    return episodes


def _mmss(seconds) -> str:
    if seconds is None:
        return "-"
    seconds = int(round(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


def _row(label: str, s: dict, clock: bool = False) -> str:
    if not s.get("n"):
        return f"    {label:<14} -"
    fmt = _mmss if clock else (lambda v: f"{v:g}")
    return (f"    {label:<14} median {fmt(s['median']):>6}  p90 {fmt(s['p90']):>6}"
            f"  max {fmt(s['max']):>6}  (n={s['n']})")


def _pct(value) -> str:
    return "-" if value is None else f"{value * 100:.0f}%"


def render(report: dict) -> str:
    cap = report["cap_seconds"]
    lines = [f"Episode length by type (cap {_mmss(cap)}, target "
             f"{_mmss(report['target_seconds'])}; configured voice_wpm "
             f"{report['configured_wpm']})"]
    if not report["types"]:
        lines.append("  no kept episode audio in the window")
    for name, t in report["types"].items():
        lines.append(f"\n  {name}: {t['episodes']} episode(s)")
        lines.append(_row("duration", t["seconds"], clock=True))
        lines.append(_row("words", t["words"]))
        lines.append(_row("wpm", t["wpm"]))
        lines.append(_row("tail (s)", t["tail_seconds"]))
        lines.append(f"    over {_mmss(cap)}: {_pct(t['over_cap'])}   over 2:45: "
                     f"{_pct(t['over_2m45'])}   under 1:50: {_pct(t['under_1m50'])}")
        if "over_selected" in t:
            lines.append(f"    over the selected length: {_pct(t['over_selected'])}"
                         f"  by {t['over_selected_seconds'].get('median', '-')}s median"
                         f"; minutes chosen {t['minutes']}; played a browse"
                         f" script: {t['from_browse_script']}")
        cd = t.get("content_driven")
        if cd:
            lines.append(f"    planned budget words: median "
                         f"{cd['budget_words'].get('median', '-')}, final "
                         f"{cd['final_words'].get('median', '-')}; repaired "
                         f"{_pct(cd['repaired'])} (still over after: "
                         f"{_pct(cd['repair_rejected'])}); {cd['statuses']}")
        st = t.get("structured")
        if st:
            lines.append(f"    structured: {st['with_structure']}; frame held "
                         f"{_pct(st['frame_held'])}; a sentence over the limit "
                         f"{_pct(st['long_sentences'])}; trimmed {_pct(st['trimmed'])}; "
                         f"revised ahead {_pct(st['revised'])}; prose "
                         f"{_pct(st['prose'])}; body paragraphs median "
                         f"{st['body_paragraphs'].get('median', '-')}")
    if report["wpm_by_voice"]:
        lines.append("\n  speaking rate by voice:")
        for voice, s in report["wpm_by_voice"].items():
            lines.append(_row(voice[:14], s))
    v = report.get("voicings") or {}
    if v.get("scripts"):
        lines.append(f"\n  voicings: {v['audio_rows']} kept audio rows from "
                     f"{v['scripts']} scripts; {v['voiced_more_than_once']} "
                     "script(s) voiced in more than one voice")
    split = report.get("since")
    if split:
        lines.append(f"\n  written before / after {split['date']}:")
        names = list(dict.fromkeys(list(split["before"]["types"])
                                   + list(split["after"]["types"])))
        for name in names:
            b = split["before"]["types"].get(name) or {}
            a = split["after"]["types"].get(name) or {}
            lines.append(
                f"    {name:<10} n {b.get('episodes', 0)} / {a.get('episodes', 0)}"
                f"   over {_mmss(cap)} {_pct(b.get('over_cap'))} / {_pct(a.get('over_cap'))}"
                f"   under 1:50 {_pct(b.get('under_1m50'))} / {_pct(a.get('under_1m50'))}"
                f"   median {_mmss((b.get('seconds') or {}).get('median'))} / "
                f"{_mmss((a.get('seconds') or {}).get('median'))}")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--days", type=float, default=14)
    parser.add_argument("--scripts-db", default="", help="scripts.db (default: the app's)")
    parser.add_argument("--quality-db", default="",
                        help="episode_quality.db (default: the app's)")
    limits = episode_length.limits_for("myfam")
    parser.add_argument("--cap", type=float, default=limits.ceiling_sec)
    parser.add_argument("--target", type=float, default=limits.target_sec)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--since", default="",
                        help="YYYY-MM-DD: split every share by scripts written "
                             "before and after it (UTC)")
    args = parser.parse_args(argv)
    scripts_db = args.scripts_db or data_path("CACHE_PATH", "scripts.db",
                                              settings.cache_path)
    quality_db = args.quality_db or data_path("EPISODE_QUALITY_DB",
                                              "episode_quality.db", None)
    episodes = collect(scripts_db, quality_db, args.days)
    report = summarise(episodes, args.cap, args.target)
    if args.since:
        report["since"] = split_since(episodes, args.since, args.cap, args.target)
    print(json.dumps(report, indent=1) if args.json else render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
