"""What the voice would cost a month: Chatterbox as run today, or ElevenLabs.

    python tools/voice_cost.py                       # the last 30 days, as recorded
    python tools/voice_cost.py --days 14 --json
    python tools/voice_cost.py --monthly-listens 20000   # the same habits, at scale
    python tools/voice_cost.py --what-if --episodes 3000 --listens-per-episode 2 \
        --share-heard 0.55 --unheard-share 0.4          # no stores: assumed inputs

A question asked before choosing a hosted voice (VOICE_OPTIONS.md: "choosing
one is a decision to rebuild the browse-surface plan around a per-play cost,
and that should be decided deliberately rather than discovered in a bill").
Reads, never creates: the written episodes and how far each listener got
(`episode_quality.db`), the voicings kept (`scripts.db`'s `episode_audio`) and
the script spend (`metering.db`). No key, no network, no person's id.

ElevenLabs bills characters, so three ways of running it are priced:

  as today     every episode voiced whole, the editions' ahead of any tap
               (`voice_ahead`), in as many voices as are kept per episode now
  on tap       only episodes somebody played, voiced whole, once
  stop early   only what was heard: per episode, the furthest any listener got
               plus a lookahead, voiced once and kept per sentence

Chatterbox is priced two ways: the always-on pod (a fixed bill, whatever is
voiced) and serverless flex (the card time the audio took).

Read the caveats it prints. A guest's listening is never logged
(`app._remembers`) and a private search keeps no row, so listens are a floor -
which makes the per-listen figures a ceiling.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass, field

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DAY = 86400.0
MONTH_DAYS = 30.0

#: ElevenLabs API, USD per 1,000 characters (elevenlabs.io/pricing/api,
#: 2026-12-05; third-party pages quote lower - verify before deciding).
ELEVENLABS_MODELS = {"flash": 0.05, "multilingual": 0.10}

#: ElevenLabs subscription plans: (name, USD a month, credits a month), as the
#: owner's screenshot of 2026-12-05 showed them. One credit per character is
#: assumed; Flash may bill half a credit per character on a plan.
ELEVENLABS_PLANS = (
    ("Starter", 6, 30_000), ("Creator", 22, 121_000), ("Pro", 99, 600_000),
    ("Scale", 299, 1_800_000), ("Business", 990, 6_000_000),
)

#: Characters a second of speech: VOICE_OPTIONS.md's 3-minute episode is
#: ~2,610 characters. Used only where an episode's real length is unknown.
CHARS_PER_SECOND = 2610 / 180.0

#: Seconds voiced past the furthest point heard, so a listener never waits on
#: the next sentence ("stop early").
LOOKAHEAD_SECONDS = 20.0

#: Origins voiced at a listener's tap even when no listen was logged (a
#: guest's, a private search's) - so "as today" never under-counts them.
TAP_ORIGINS = ("search", "tap", "")

#: Origins that write a script and never audio (`PREFETCH_LEVEL`).
SCRIPT_ONLY_ORIGINS = ("prefetch",)


@dataclass
class Episode:
    key: str
    sourced: int
    origin: str
    chars: int
    seconds: float = 0.0          # real length, 0 when no player reported one
    listens: int = 0
    furthest: float = 0.0         # largest share any listener reached, 0..1
    shares: list = field(default_factory=list)


def _share(heard: float, duration: float, minutes: int) -> float:
    length = float(duration or 0) or float(minutes or 0) * 60.0
    return min(1.0, float(heard or 0) / length) if length > 0 else 0.0


def _chars(sentences_json: str, words: int) -> int:
    try:
        sentences = json.loads(sentences_json or "[]")
    except (TypeError, ValueError):
        sentences = []
    text = " ".join(str(s) for s in sentences if s)
    return len(text) if text else int(words or 0) * 6


def gather(days: float, now: float) -> tuple[list, dict]:
    """Episodes written in the window with their listening, and the facts the
    prices need. Never creates a store."""
    from financials import NOT_EPISODES, _read

    since = now - days * DAY
    rows = _read("EPISODE_QUALITY_DB", "episode_quality.db",
                 "SELECT key, sourced, origin, sentences, words, minutes "
                 "FROM episodes WHERE at >= ?", (since,))
    episodes = {}
    stamps: dict = {}
    for key, sourced, origin, sentences, words, minutes in rows:
        ep = Episode(key=key, sourced=int(sourced), origin=origin or "",
                     chars=_chars(sentences, words))
        ep.seconds = float(minutes or 0) * 60.0  # replaced by a real length below
        episodes[(key, int(sourced))] = ep
        stamps.setdefault(key, []).append(int(sourced))
    for key, sourced, heard, duration, minutes in _read(
            "EPISODE_QUALITY_DB", "episode_quality.db",
            "SELECT key, sourced, heard, duration, minutes FROM listens "
            "WHERE at >= ?", (since,)):
        near = stamps.get(key)
        if not near:
            continue
        sourced = int(sourced or 0)
        match = min(near, key=lambda s: abs(s - sourced)) if sourced else max(near)
        if sourced and abs(match - sourced) > 5:
            continue
        ep = episodes[(key, match)]
        share = _share(heard, duration, minutes)
        ep.listens += 1
        ep.shares.append(share)
        ep.furthest = max(ep.furthest, share)
        if float(duration or 0) > 0:
            ep.seconds = float(duration)

    kept = _read("CACHE_PATH", "scripts.db",
                 "SELECT COUNT(*), COUNT(DISTINCT key) FROM episode_audio")
    rows_kept, keys_kept = (kept[0] if kept else (0, 0))
    spend = _read("METERING_DB", "metering.db",
                  "SELECT surface, cache_hit, claude_usd, web_search_usd "
                  "FROM usage WHERE at >= ?", (since,))
    written = [r for r in spend if r[0] not in NOT_EPISODES and not r[1]]
    script_total = sum(float(r[2] or 0) + float(r[3] or 0) for r in spend)
    facts = {
        "voices_per_episode": (rows_kept / keys_kept) if keys_kept else 1.0,
        "voices_measured": bool(keys_kept),
        "script_usd_per_episode": (script_total / len(written)) if written else None,
        "script_usd_total": script_total,
    }
    return list(episodes.values()), facts


def assumed(episodes: int, listens_per_episode: float, share_heard: float,
            unheard_share: float, minutes: float) -> list:
    """`--what-if`: a month of episodes from stated habits, not from the stores."""
    chars = int(minutes * 60 * CHARS_PER_SECOND)
    out = []
    heard_count = round(episodes * (1 - unheard_share))
    for i in range(episodes):
        ep = Episode(key=f"e{i}", sourced=0, origin="myfam", chars=chars,
                     seconds=minutes * 60)
        if i < heard_count:
            ep.listens = max(1, round(listens_per_episode))
            ep.furthest = min(1.0, share_heard + 0.15 * (ep.listens > 1))
            ep.shares = [share_heard] * ep.listens
        out.append(ep)
    return out


def _voiced_without_tap() -> tuple:
    try:
        from config import settings
        if not settings.voice_ahead:
            return ()
        return tuple(o.strip() for o in (settings.voice_ahead_origins or "").split(",")
                     if o.strip())
    except Exception:  # noqa: BLE001 - a report never fails on a setting
        return ("myfam", "dailyfam", "trending", "startup", "push")


def characters(episodes: list, voices: float, ahead: tuple,
               lookahead_seconds: float = LOOKAHEAD_SECONDS) -> dict:
    """Characters each way of running a hosted voice would be billed for."""
    today = tap = early = 0.0
    voiced_seconds = 0.0
    for ep in episodes:
        length = ep.seconds or ep.chars / CHARS_PER_SECOND
        heard = ep.listens > 0
        if heard or (ep.origin in ahead) or (
                ep.origin in TAP_ORIGINS and ep.origin not in SCRIPT_ONLY_ORIGINS):
            today += ep.chars * voices
            voiced_seconds += length * voices
        if heard:
            tap += ep.chars
            reach = ep.furthest + (lookahead_seconds / length if length else 1.0)
            early += ep.chars * min(1.0, reach)
    return {"as today": today, "on tap": tap, "stop early": early,
            "voiced_seconds_today": voiced_seconds}


def _plan_for(chars_month: float, credits_per_char: float) -> str:
    need = chars_month * credits_per_char
    for name, usd, credits in ELEVENLABS_PLANS:
        if need <= credits:
            return f"{name} ${usd}"
    return "Enterprise"


def _plans(chars_month: float) -> str:
    return (f"plan that covers it: {_plan_for(chars_month, 1.0)} at 1 credit/char, "
            f"{_plan_for(chars_month, 0.5)} at 0.5")


def project(episodes: list, facts: dict, days: float,
            monthly_listens: float | None = None) -> dict:
    """Monthly cost of each voice, from a window's episodes and facts."""
    import metering

    from financials import NEW_EPISODE_USD

    scale = MONTH_DAYS / days
    listens = sum(ep.listens for ep in episodes)
    heard_eps = sum(1 for ep in episodes if ep.listens)
    if monthly_listens and listens:
        # The same habits at another volume: variable costs follow listens;
        # the pod is a fixed bill and does not.
        scale = monthly_listens / listens
    voices = float(facts.get("voices_per_episode") or 1.0)
    chars = characters(episodes, voices, _voiced_without_tap())
    month_listens = listens * scale
    month_written = len(episodes) * scale
    script_each = facts.get("script_usd_per_episode") or NEW_EPISODE_USD
    script_month = script_each * month_written

    def line(name, usd, note="", chars_month=None):
        return {
            "voice": name, "usd_month": round(usd, 2),
            "usd_per_listen": round(usd / month_listens, 4) if month_listens else None,
            "vs_scripts": round(usd / script_month, 2) if script_month else None,
            "characters_month": round(chars_month) if chars_month is not None else None,
            "note": note,
        }

    lines = []
    for model, per_k in ELEVENLABS_MODELS.items():
        for way in ("as today", "on tap", "stop early"):
            c = chars[way] * scale
            lines.append(line(f"ElevenLabs {model}, {way}", c / 1000 * per_k,
                              _plans(c) if model == "flash" else "", c))
    pod = metering.GPU_USD_PER_HOUR * metering.GPU_HOURS_PER_DAY * MONTH_DAYS
    lines.append(line("Chatterbox, always-on pod", pod,
                      f"${metering.GPU_USD_PER_HOUR:.2f}/h x "
                      f"{metering.GPU_HOURS_PER_DAY:g} h/day; fixed whatever is voiced"))
    flex = metering.gpu_cost(chars["voiced_seconds_today"] * scale)
    lines.append(line("Chatterbox, serverless flex", flex,
                      f"card time at {metering.SYNTHESIS_REALTIME_FACTOR:g}x realtime;"
                      " cold starts, and no voicing ahead"))
    shares = [s for ep in episodes for s in ep.shares]
    return {
        "window_days": days,
        "measured": {
            "episodes_written": len(episodes),
            "episodes_heard": heard_eps,
            "listens_logged": listens,
            "listens_per_heard_episode": round(listens / heard_eps, 2) if heard_eps else None,
            "mean_share_heard": round(sum(shares) / len(shares), 3) if shares else None,
            "mean_chars_per_episode": round(sum(ep.chars for ep in episodes)
                                            / len(episodes)) if episodes else None,
            "voices_per_episode": round(voices, 2),
            "voices_measured": bool(facts.get("voices_measured")),
            "script_usd_per_episode": round(script_each, 4),
            "script_usd_measured": facts.get("script_usd_per_episode") is not None,
        },
        "month": {"episodes_written": round(month_written),
                  "listens": round(month_listens),
                  "script_usd": round(script_month, 2)},
        "lines": lines,
    }


CAVEATS = (
    "Listens are a floor: a guest's are never logged and a private search keeps no "
    "row, so per-listen figures are a ceiling.",
    "'stop early' assumes sentence-level audio kept and shared, which FAM does not "
    "do today (kept audio is whole episodes).",
    "ElevenLabs prices are list prices of 2026-12-05; volume pricing will be lower.",
    "The pod's line is the bill; serverless is card time (metering.gpu_cost), "
    "without cold starts or an active worker (~$343/mo, financials.py).",
)


def render(report: dict) -> str:
    m, mo = report["measured"], report["month"]
    out = [f"window: last {report['window_days']:g} days"]
    if not m["episodes_written"]:
        return out[0] + "\nno written episodes in the window (try --what-if)"
    out.append(
        f"  {m['episodes_written']} written, {m['episodes_heard']} heard by an account, "
        f"{m['listens_logged']} listens ({m['listens_per_heard_episode']} per heard episode), "
        f"mean share heard {m['mean_share_heard']}")
    out.append(
        f"  {m['mean_chars_per_episode']} characters an episode, "
        f"{m['voices_per_episode']} voices kept per episode"
        f"{'' if m['voices_measured'] else ' (assumed)'}, script "
        f"${m['script_usd_per_episode']} an episode"
        f"{'' if m['script_usd_measured'] else ' (financials.NEW_EPISODE_USD)'}")
    out.append(f"a month: {mo['episodes_written']} written, {mo['listens']} listens, "
               f"scripts ${mo['script_usd']}\n")
    out.append(f"  {'voice':40s} {'$/month':>10s} {'$/listen':>9s} {'x scripts':>9s}")
    for ln in report["lines"]:
        per = "-" if ln["usd_per_listen"] is None else f"{ln['usd_per_listen']:.4f}"
        vs = "-" if ln["vs_scripts"] is None else f"{ln['vs_scripts']:g}x"
        out.append(f"  {ln['voice']:40s} {ln['usd_month']:>10,.2f} {per:>9s} {vs:>9s}")
        if ln["note"]:
            out.append(f"  {'':40s} {ln['note']}")
    out.append("")
    out.extend(f"* {c}" for c in CAVEATS)
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=float, default=30.0)
    ap.add_argument("--monthly-listens", type=float, default=None,
                    help="project the window's habits to this many listens a month")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--what-if", action="store_true",
                    help="ignore the stores; price a month from the numbers below")
    ap.add_argument("--episodes", type=int, default=3000)
    ap.add_argument("--listens-per-episode", type=float, default=2.0,
                    help="listens per episode somebody played")
    ap.add_argument("--share-heard", type=float, default=0.55)
    ap.add_argument("--unheard-share", type=float, default=0.4,
                    help="share of written episodes nobody plays")
    ap.add_argument("--minutes", type=float, default=2.0)
    args = ap.parse_args(argv)

    if args.what_if:
        episodes = assumed(args.episodes, args.listens_per_episode, args.share_heard,
                           args.unheard_share, args.minutes)
        facts = {"voices_per_episode": 1.0}
        days = MONTH_DAYS
    else:
        episodes, facts = gather(args.days, time.time())
        days = args.days
    report = project(episodes, facts, days, args.monthly_listens)
    print(json.dumps(report, indent=2) if args.json else render(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
