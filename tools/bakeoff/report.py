"""The votes counted, and the plan's decision rule applied (section 6.8).

It recommends; the owner decides. What code cannot judge is listed at the end
of every report instead of being assumed.
"""
from __future__ import annotations

import random
from collections import Counter, defaultdict
from math import comb

from tools.bakeoff.panel import AGES

OLDER = AGES[2:]
#: The plan's own size: fewer listeners than this and nothing is called.
LISTENERS, OLDER_LISTENERS = 15, 6


def two_sided(wins: int, votes: int) -> float:
    """The chance of a split at least this uneven if nobody preferred either."""
    if not votes:
        return 1.0
    top = max(wins, votes - wins)
    return min(1.0, 2 * sum(comb(votes, k) for k in range(top, votes + 1)) / 2 ** votes)


def pairings(listeners: list) -> dict:
    """{(a, b): {"wins": {a, b}, "votes", "p", "winner"}}, a before b.

    A winner needs a two-sided chance under one in twenty: 12 of 15, as the
    plan says. Fewer than ten votes never makes one."""
    count: dict = defaultdict(Counter)
    for person in listeners:
        for v in person["votes"]:
            count[tuple(sorted(v["arms"]))][v["winner"]] += 1
    out = {}
    for (a, b), wins in sorted(count.items()):
        n = wins[a] + wins[b]
        p = two_sided(wins[a], n)
        out[a, b] = {"wins": {a: wins[a], b: wins[b]}, "votes": n, "p": round(p, 4),
                     "winner": max((a, b), key=lambda x: wins[x]) if p < 0.05 and n >= 10 else None}
    return out


def _strengths(wins: dict, arms: list) -> dict:
    """Bradley-Terry by the usual iteration, as each arm's share of wins
    against an average one. Half a vote either way is added to each pairing, so
    a clean sweep is a large number and not an infinite one."""
    w = {(a, b): wins.get((a, b), 0) + 0.5 for a in arms for b in arms if a != b}
    s = {a: 1.0 for a in arms}
    for _ in range(200):
        new = {a: sum(w[a, b] for b in arms if b != a)
               / sum((w[a, b] + w[b, a]) / (s[a] + s[b]) for b in arms if b != a) for a in arms}
        total = sum(new.values())
        s = {a: v * len(arms) / total for a, v in new.items()}
    return {a: v / (1 + v) for a, v in s.items()}


def ranking(listeners: list, arms: list, again: int = 1000, seed: int = 980) -> dict:
    """{arm: (strength, low, high)}: 95% intervals from drawing whole
    listeners again, since one person's six votes are not six opinions."""
    def wins(people):
        out: Counter = Counter()
        for person in people:
            for v in person["votes"]:
                a, b = v["arms"]
                out[v["winner"], b if v["winner"] == a else a] += 1
        return out
    if not listeners:
        return {}
    rng, middle, draws = random.Random(seed), _strengths(wins(listeners), arms), defaultdict(list)
    for _ in range(again):
        for a, v in _strengths(wins(rng.choices(listeners, k=len(listeners))), arms).items():
            draws[a].append(v)
    return {a: (round(middle[a], 3), round(sorted(draws[a])[int(.025 * again)], 3),
                round(sorted(draws[a])[int(.975 * again)], 3)) for a in arms}


def one_story(listeners: list) -> dict:
    """The mean of "did this sound like one person telling one story?"."""
    scores = defaultdict(list)
    for person in listeners:
        for v in person["votes"]:
            for arm, score in zip(v["arms"], v["scores"]):
                scores[arm].append(score)
    return {a: round(sum(v) / len(v), 2) for a, v in scores.items()}


def older(listeners: list) -> list:
    return [p for p in listeners if p["age"] in OLDER]


def decide(cards: dict, listeners: list, monthly: dict) -> dict:
    """{"pick", "why": [...], "out": {arm: why}}. `monthly` is what each arm's
    voice would cost at FAM's size, which is how a tie is settled."""
    why, out = [], {}
    if len(listeners) < LISTENERS or len(older(listeners)) < OLDER_LISTENERS:
        why.append(f"{len(listeners)} listeners, {len(older(listeners))} of them 45 or older. The "
                   f"plan needs {LISTENERS} and {OLDER_LISTENERS}, so nothing is recommended yet.")
        return {"pick": None, "why": why, "out": out}
    beat = pairings(listeners)
    arms = sorted({a for pair in beat for a in pair})
    for arm in arms:
        gates = (cards.get(arm) or {}).get("gates") or {}
        failed = [g for g, v in gates.items() if v != "pass"]
        # FAM's own arms are what the others are held against, never dropped here.
        if (failed or not gates) and arm not in ("A0", "A1"):
            out[arm] = "gates: " + (", ".join(f"{g} ({gates[g]})" for g in failed) or "not measured")
    for (a, b), r in beat.items():
        loser = r["winner"] and (b if r["winner"] == a else a)
        if r["winner"] in ("A0", "A1") and loser not in ("A0", "A1"):
            out.setdefault(loser, f"lost to {r['winner']}")
    left = sorted((a for a in arms if a not in out), key=lambda a: monthly.get(a, float("inf")))
    if not left:
        return {"pick": None, "why": ["No voice is left."], "out": out}
    pick = left[0]
    for arm in left[1:]:
        r = beat.get(tuple(sorted((pick, arm)))) or {}
        if r.get("winner") == arm:
            why.append(f"{arm} clearly beat {pick}, {r['wins'][arm]} of {r['votes']}, so it is worth more.")
            pick = arm
        else:
            why.append(f"{arm} did not clearly beat {pick}, which costs less.")
    if pairings(older(listeners)) and ranking(older(listeners), arms, 1):
        first = lambda people: max(ranking(people, arms, 1).items(), key=lambda kv: kv[1][0])[0]  # noqa: E731
        young = [p for p in listeners if p["age"] not in OLDER]
        if young and first(older(listeners)) != first(young):
            why.append(f"The groups disagree: listeners of 45 and over put {first(older(listeners))} "
                       f"first, the rest {first(young)}.")
    return {"pick": pick, "why": why, "out": out}


def _table(head: list, rows: list) -> str:
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
                     + ["| " + " | ".join("-" if c is None else str(c) for c in r) + " |" for r in rows])


def _share(v):
    return None if v is None else f"{v:.1%}"


def write(names: dict, cards: dict, listeners: list, problems: list, monthly: dict) -> str:
    """The whole report, in Markdown."""
    arms = list(cards)
    out = ["# Bake-off report", "", f"{len(listeners)} listeners, "
           f"{len(older(listeners))} of them 45 or older.", "", "## What code measured", ""]
    out.append(_table(["", *(f"{a} {names[a]}" for a in arms)], [[label, *(show(cards[a]) for a in arms)]
        for label, show in (
            *((f"Gate: {g}", lambda c, g=g: c["gates"][g]) for g in next(iter(cards.values()))["gates"]),
            ("Takes, and failed", lambda c: f"{c['takes']}, {c['failed']}"),
            ("Endings cut off", lambda c: c["cut"]),
            ("Words wrong", lambda c: _share(c["wer"])),
            ("Names and figures right", lambda c: _share(c["figures"])),
            ("First audio, middle and slow (ms)", lambda c: f"{c['first_ms']} / {c['first_ms_p95']}"),
            ("Seconds of audio made a second, slowest", lambda c: c["speed_slowest"]),
            ("Would have stopped mid-story", lambda c: c["stalled"]),
            ("Words a minute", lambda c: c["wpm"]),
            ("Drift by thirds: dB / semitones / pace", lambda c:
                f"{c['level_drift']} / {c['pitch_drift']} / {_share(c['pace_drift'])}"),
            ("Jumps at a pause, an episode", lambda c: c["jumps"]),
            ("Length differs, run to run", lambda c: _share(c["length_varies"])),
            ("Cost an episode", lambda c: f"${c['cost_episode'] or 0:.4f}"),
        )] + [["The voice, a month", *(f"${monthly[a]:,.0f}" if a in monthly else None for a in arms)]]))
    kinds = sorted({k for c in cards.values() for k in c["torture"]})
    if kinds:
        out += ["", "## The hard sentences, read right", "", _table(["", *arms], [
            [k, *("/".join(map(str, cards[a]["torture"].get(k, ["-", "-"]))) for a in arms)] for k in kinds])]
    wrong = [(a, w) for a in arms for w in cards[a]["wrong"]]
    if wrong:
        out += ["", "The recogniser may be the one that is wrong. Settle these by ear:", ""]
        out += [f"- {a}, {w}" for a, w in wrong[:80]]
    for title, people in (("Everybody", listeners), ("45 and older", older(listeners))):
        if not people:
            continue
        voted = sorted({a for pair in pairings(people) for a in pair})
        story, rank = one_story(people), ranking(people, voted)
        out += ["", f"## What listeners chose: {title.lower()} ({len(people)})", "",
                _table(["Pairing", "Votes", "Chance", "Clear winner"], [
                    [f"{a} v {b}", f"{r['wins'][a]} to {r['wins'][b]}", r["p"], r["winner"] or "a tie"]
                    for (a, b), r in pairings(people).items()]), "",
                _table(["Voice", "Would beat an average one (95% interval)", "One person, one story (1-5)"], [
                    [f"{a} {names.get(a, '')}", f"{s:.0%} ({lo:.0%} to {hi:.0%})", story.get(a)]
                    for a, (s, lo, hi) in sorted(rank.items(), key=lambda kv: -kv[1][0])])]
    said = [(p["age"], v["arms"], v["said"]) for p in listeners for v in p["votes"] if v["said"].strip()]
    if said:
        out += ["", "## What they said", ""] + [f"- {age}, {a} then {b}: {' '.join(s.split())}" for age, (a, b), s in said]
    verdict = decide(cards, listeners, monthly)
    out += ["", "## By the plan's rule", "",
            f"**{names.get(verdict['pick'], verdict['pick'])}**" if verdict["pick"] else "**No recommendation.**", ""]
    out += [f"- {w}" for w in verdict["why"]] + [f"- {a} is out: {w}" for a, w in verdict["out"].items()]
    out += ["", "Not judged here, and to settle before any voice is adopted: how long the first word may "
            "take (D4), the provider's terms, where the words are sent and kept, its limits at FAM's busiest "
            "hour, whether the model is a preview, and a fallback in the same voice."]
    if problems:
        out += ["", "## Codes that could not be read", ""] + [f"- {p}" for p in problems]
    return "\n".join(out) + "\n"
