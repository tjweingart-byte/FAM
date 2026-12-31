"""What an episode costs, against the owner's plan (§492, decided items 21, 27).

keith.md "always" 10: "Watch what the agents cost per episode, and email the
owner when it runs well above the plan. Never switch an agent off because of
cost." The owner (2026-11-06) asked for two figures:

* **(a) the agents per episode** - every agent call made for an episode (the
  `search` and `ahead` surfaces, `metering`'s `agent_calls`), divided by the
  episodes written - against `IT_COST_PLAN_AGENTS_CENTS` (0.45: the Cost
  table, §460). The nightly jobs (the `background` surface: Mclovin's review,
  Nando's answer key, Consuela's runs) are the same whatever the volume, so
  they are shown beside it as dollars a month, never folded into a
  per-episode figure that would read huge on a quiet week.
* **(b) all of Claude per episode** - every Claude answer the day's spend
  counted (§481), agents included, divided by the same episodes - against
  `IT_COST_PLAN_CLAUDE_CENTS` (1.0: the owner's pricing estimate). The
  agents' nightly jobs are taken out of it (§495), as they are out of (a):
  at low volume they alone would read well above the plan.

Over the last `IT_COST_DAYS` (7), from the start of that UTC day (§495):
Claude's spend is kept by day, so the episodes and the agents' calls are
counted over the same whole days. "Well above" is `IT_COST_WELL_ABOVE` (1.5x)
the plan: an urgent incident, so it is emailed (§489) and in the pop-up. Below
`MIN_EPISODES` written, no figure is read (a handful of episodes is noise).
**Watched, never capped**: nothing here stops, holds or slows anything.

Episodes are those written to the shared cache (`episode_quality`'s rows: a
tap, prefetch, both editions); a private search's or an attachment's are
never recorded there, so their cost is in the total and not in the count -
the figure reads slightly high, never low.
"""
from __future__ import annotations

import logging
import time
from typing import Optional

import listener_clock

log = logging.getLogger("cost_watch")

DAY = 86400.0
#: Episodes in the window before a per-episode figure is read.
MIN_EPISODES = 50

#: Tests hand in their own stores; production opens the deployment's.
LEDGER: list = [None]


def _settings():
    from config import settings

    return settings


def _ledger():
    if LEDGER[0] is not None:
        return LEDGER[0]
    import db as store_db
    import metering
    from paths import data_path

    if not store_db.has_tables(data_path("METERING_DB", "metering.db")):
        return None
    LEDGER[0] = metering.MeterStore()
    return LEDGER[0]


def _episode_rows(since: float) -> Optional[list]:
    try:
        import episode_quality

        if not episode_quality.exists():
            return []
        return list(episode_quality.store().episodes_since(since))
    except Exception as exc:  # noqa: BLE001
        log.warning("could not count the episodes: %s", exc)
        return None


def _agent_spend(since: float) -> Optional[dict]:
    ledger = _ledger()
    if ledger is None:
        return {"episode": 0.0, "nightly": 0.0}
    try:
        rows = ledger._conn().execute(
            "SELECT surface, COALESCE(SUM(cost_usd), 0) FROM agent_calls "
            "WHERE at >= ? AND cost_usd IS NOT NULL GROUP BY surface", (since,)).fetchall()
    except Exception as exc:  # noqa: BLE001
        log.warning("could not read the agents' spend: %s", exc)
        return None
    out = {"episode": 0.0, "nightly": 0.0}
    for surface, usd in rows:
        out["nightly" if surface == "background" else "episode"] += float(usd or 0)
    return out


def _claude_spend(since: float) -> Optional[float]:
    try:
        import provider_usage

        if not provider_usage.exists():
            return 0.0
        provider_usage.flush()
        day = time.strftime("%Y-%m-%d", time.gmtime(since))
        return sum(float(r["usd"]) for r in provider_usage.store().spend_since(day)
                   if provider_usage.is_claude(r["model"]))
    except Exception as exc:  # noqa: BLE001
        log.warning("could not read Claude's spend: %s", exc)
        return None


def _day(at: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(at))


def _nightly_by_day(since: float) -> dict:
    """The agents' nightly jobs' dollars by UTC day, to take out of Claude's."""
    ledger = _ledger()
    out: dict = {}
    if ledger is None:
        return out
    try:
        rows = ledger._conn().execute(
            "SELECT at, cost_usd FROM agent_calls WHERE at >= ? AND "
            "surface = 'background' AND cost_usd IS NOT NULL", (since,)).fetchall()
    except Exception as exc:  # noqa: BLE001
        log.warning("could not read the agents' nightly spend: %s", exc)
        return out
    for at, usd in rows:
        day = _day(float(at))
        out[day] = out.get(day, 0.0) + float(usd or 0)
    return out


def _is_nightly_source(source: str) -> bool:
    import metering

    return str(source or "").endswith(metering.NIGHTLY_SOURCE_SUFFIX)


def _nightly(ledger_usd: float, spend_usd: float) -> float:
    """A day's nightly jobs, to take out of Claude's (§840). The spend table
    counts them under their own source as it counts every other Claude
    answer, so the figure taken out comes from the same ledger as the figure
    it is taken out of. The agents' ledger is the other witness - a separate
    table, written later on a thread of its own - and the only one for days
    before the source existed; the larger of the two is what is taken out, so
    a row the agents' ledger lost can no longer leave a day's nightly dollars
    in its cents."""
    return max(float(ledger_usd or 0.0), float(spend_usd or 0.0))


def by_day(now: Optional[float] = None, days: Optional[float] = None,
           rows: Optional[list] = None) -> dict:
    """Claude per episode, day by day, and what spent it (the owner,
    2026-11-18: "the per episode costs of claude have been going up").

    For each UTC day of the window: the episodes written to the cache and
    which surface wrote them (`origin`), Claude's dollars by spend source
    (`metering.spend_source`: `episodes` is a listener's tap or search,
    `prefetch`, `edition:*`, and the small calls beside them), the agents'
    nightly jobs taken out as `report` takes them out, and the cents an
    episode that leaves. A rise is then read as a source that grew or a
    count that fell, which the 7-day figure alone cannot tell apart. A day
    under `MIN_EPISODES / days` episodes still shows its cents: it is a row
    in a table, never an alert. `rows` are `report`'s episode rows, so the
    store is read once a draw. Never raises."""
    now = time.time() if now is None else now
    s = _settings()
    days = max(1.0, float(days or getattr(s, "it_cost_days", 7) or 7))
    since = now - days * DAY
    since -= since % DAY
    out_days: dict = {}
    order = []
    at = since
    while at <= now:
        day = _day(at)
        order.append(day)
        out_days[day] = {"day": day, "episodes": 0, "origins": {}, "sources": {},
                         "claude_usd": 0.0, "nightly_usd": 0.0,
                         "cents_per_episode": None}
        at += DAY
    if rows is None:
        rows = _episode_rows(since)
    for row in rows or []:
        written = row.get("at") if isinstance(row, dict) else None
        if written is None:
            continue
        d = out_days.get(_day(float(written)))
        if d is None:
            continue
        d["episodes"] += 1
        origin = str(row.get("origin") or "other")
        d["origins"][origin] = d["origins"].get(origin, 0) + 1
    totals: dict = {}
    nightly_spend: dict = {}
    try:
        import provider_usage

        if provider_usage.exists():
            provider_usage.flush()
            for r in provider_usage.store().spend_since(_day(since)):
                if not provider_usage.is_claude(r["model"]):
                    continue
                d = out_days.get(r["day"])
                if d is None:
                    continue
                usd = float(r["usd"] or 0)
                d["sources"][r["source"]] = d["sources"].get(r["source"], 0.0) + usd
                d["claude_usd"] += usd
                if _is_nightly_source(r["source"]):
                    nightly_spend[r["day"]] = nightly_spend.get(r["day"], 0.0) + usd
                totals[r["source"]] = totals.get(r["source"], 0.0) + usd
    except Exception as exc:  # noqa: BLE001
        log.warning("could not read Claude's spend by day: %s", exc)
    nightly_ledger = _nightly_by_day(since)
    for day, d in out_days.items():
        d["nightly_usd"] = _nightly(nightly_ledger.get(day, 0.0),
                                    nightly_spend.get(day, 0.0))
    for d in out_days.values():
        net = max(0.0, d["claude_usd"] - d["nightly_usd"])
        if d["episodes"]:
            d["cents_per_episode"] = round(net * 100 / d["episodes"], 4)
        d["claude_usd"] = round(d["claude_usd"], 4)
        d["nightly_usd"] = round(d["nightly_usd"], 4)
        d["sources"] = {k: round(v, 4) for k, v in d["sources"].items()}
    sources = [k for k, _ in sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))]
    return {"days": [out_days[d] for d in order], "sources": sources,
            "note": "Claude's dollars by spend source and the episodes written, "
                    "per day (a day ends at 7 PM Eastern, 8 PM in summer); "
                    "the nightly jobs (agents' and the category "
                    "screen's, §900) are counted in their "
                    "source and taken out of the cents, as in the 7-day figure"}


#: A slow rise is one week against the week before it, in whole UTC days.
RISE_DAYS = 7
#: And the dollars a day have to be up by a tenth: with most of the bill
#: fixed, a few fewer episodes and a cent of noise is not a rise.
RISE_DOLLARS = 1.1


def trend(now: Optional[float] = None) -> dict:
    """Claude per episode, the last 7 whole days against the 7 before, and
    which sources grew (§1037). Never raises.

    The plan's alert waits for 1.5x a fixed figure, so a slow climb is quiet
    for a long time. `rising` needs the cents up and the dollars a day up a tenth:
    cents alone rise when fewer episodes are written, which is volume and not
    drift, and dollars alone rise when more are. Today is left out, being
    unfinished, and so are the nightly jobs, as in the figure itself."""
    now = time.time() if now is None else now
    out = {"rising": False, "ready": False, "ratio": None, "grew": [],
           "rise_at": float(getattr(_settings(), "it_cost_rise", 1.2) or 0),
           "week": None, "before": None}
    try:
        today = now - now % DAY
        days = by_day(now, 2 * RISE_DAYS)["days"]
        ended = [d for d in days if d["day"] < _day(today)][-2 * RISE_DAYS:]
        if len(ended) < 2 * RISE_DAYS:
            return out

        def week(rows: list) -> dict:
            sources: dict = {}
            for d in rows:
                for name, usd in d["sources"].items():
                    if not _is_nightly_source(name):
                        sources[name] = sources.get(name, 0.0) + usd / RISE_DAYS
            usd = sum(max(0.0, d["claude_usd"] - d["nightly_usd"]) for d in rows)
            episodes = sum(d["episodes"] for d in rows)
            return {"episodes": episodes, "usd_a_day": round(usd / RISE_DAYS, 4),
                    "cents_per_episode": (round(usd * 100 / episodes, 4)
                                          if episodes >= MIN_EPISODES else None),
                    "sources": sources}

        before, this = week(ended[:RISE_DAYS]), week(ended[RISE_DAYS:])
        grew = sorted(((name, usd - before["sources"].get(name, 0.0))
                       for name, usd in this["sources"].items()),
                      key=lambda kv: (-kv[1], kv[0]))
        out["grew"] = [{"source": name, "usd_a_day": round(more, 4)}
                       for name, more in grew[:3] if more >= 0.005]
        for w in (before, this):
            w.pop("sources")
        out.update(week=this, before=before)
        was, is_ = before["cents_per_episode"], this["cents_per_episode"]
        # A day that wrote episodes and spent nothing is a day whose spend was
        # not kept, and would read as a rise.
        kept = all(d["claude_usd"] > 0 for d in ended if d["episodes"])
        if was and is_ is not None and kept:
            out["ready"] = True
            out["ratio"] = round(is_ / was, 3)
            out["rising"] = bool(out["rise_at"] > 0
                                 and is_ >= was * out["rise_at"]
                                 and this["usd_a_day"]
                                 >= before["usd_a_day"] * RISE_DOLLARS)
    except Exception as exc:  # noqa: BLE001 - a reading never costs the page
        log.warning("could not compare the weeks' cost: %s", exc)
    return out


def _grew_words(t: dict) -> str:
    """What grew against the week before, in a sentence, or ""."""
    if not t.get("grew"):
        return ""
    return ("Grew most against the week before: " + ", ".join(
        f"{g['source']} +${g['usd_a_day']:.2f} a day" for g in t["grew"]) + ".")


def report(now: Optional[float] = None) -> dict:
    """Both figures, the plan, and the nightly jobs. Never raises."""
    now = time.time() if now is None else now
    s = _settings()
    days = max(1.0, float(getattr(s, "it_cost_days", 7) or 7))
    # From the start of the first UTC day: the spend table's own grain.
    since = now - days * DAY
    since -= since % DAY
    span = (now - since) / DAY
    rows = _episode_rows(since)
    episodes = None if rows is None else len(rows)
    agents = _agent_spend(since)
    claude = _claude_spend(since)
    daily = by_day(now, days, rows=rows)
    # The nightly jobs as the day table takes them out (§840): per day, the
    # larger of the spend table's nightly sources and the agents' ledger.
    nightly = round(sum(d["nightly_usd"] for d in daily["days"]), 6)
    if agents is not None:
        agents = dict(agents, nightly=nightly)
    if claude is not None:
        claude = max(0.0, claude - nightly)
    well_above = float(getattr(s, "it_cost_well_above", 1.5) or 1.5)
    well_below = float(getattr(s, "it_cost_well_below", 0.25) or 0)

    def per(usd, plan_cents) -> dict:
        ready = bool(episodes) and episodes >= MIN_EPISODES and usd is not None
        cents = round(usd * 100 / episodes, 4) if ready else None
        return {"cents_per_episode": cents, "plan_cents": plan_cents,
                "ratio": round(cents / plan_cents, 3) if cents is not None and plan_cents else None,
                "well_above": bool(cents is not None and plan_cents
                                   and cents > plan_cents * well_above),
                "usd": round(usd, 4) if usd is not None else None}

    agent_figure = per(agents["episode"] if agents else None,
                       float(getattr(s, "it_cost_plan_agents_cents", 0.45) or 0))
    # Well below (§810), the agents' figure only: with AGENTS on, a figure
    # far under the plan means agents held or failing, not a saving.
    cents, plan = agent_figure["cents_per_episode"], agent_figure["plan_cents"]
    agent_figure["well_below"] = bool(
        getattr(s, "agents", False) and well_below > 0 and cents is not None
        and plan and cents < plan * well_below)
    return {
        "days": days, "span_days": round(span, 2), "episodes": episodes, "min_episodes": MIN_EPISODES,
        "well_above_at": well_above, "well_below_at": well_below,
        "agents": agent_figure,
        "claude": per(claude, float(getattr(s, "it_cost_plan_claude_cents", 1.0) or 0)),
        "nightly_usd_per_month": (round(agents["nightly"] / span * 30, 2)
                                  if agents else None),
        "since": since,
        "trend": trend(now),
        "by_day": daily,
        "note": "episodes written to the cache; private searches' cost is in "
                "the total, not the count, so it reads slightly high; the "
                "nightly jobs (agents' and the category screen's) are apart "
                "from both figures",
    }


def findings(now: Optional[float] = None) -> list:
    """An urgent incident for each figure well above its plan, and a warning
    for a slow rise below it (§1037)."""
    import incidents as INC

    out = []
    r = report(now)
    since_at = listener_clock.house(r["since"], day=True)
    for key, label, setting in (("agents", "The agents", "IT_COST_PLAN_AGENTS_CENTS"),
                                ("claude", "Claude", "IT_COST_PLAN_CLAUDE_CENTS")):
        f = r[key]
        if not f["well_above"]:
            continue
        out.append(INC.finding(
            f"cost:{key}", "cost", INC.URGENT,
            f"{label} cost {f['cents_per_episode']:.2f}¢ an episode since "
            f"{since_at} - {f['ratio']:.1f}x the plan's {f['plan_cents']:g}¢",
            detail={**f, "episodes": r["episodes"], "days": r["days"],
                    "since": r["since"]},
            # Whole UTC days (§495), so 7 to 8 of them, from the start of the
            # first: said on the edition's clock (§1027).
            problem=f"${f['usd']:,.2f} over {r['episodes']:,} episodes written since "
                    f"{since_at} ({r['span_days']:.1f} days), against "
                    f"{f['plan_cents']:g}¢ ({setting}). {_grew_words(r['trend'])}".strip(),
            heard="Nothing: cost is watched, never capped - no agent is held "
                  "or slowed for it (decided item 21).",
            recommended="Look at Claude's spend by source and model on /admin "
                        "(claude_spend) for what grew.",
            cost_risk="Each figure is this deployment's own count, priced at "
                      "metering.PRICES.",
            needs="Your decision: a lever from the Cost table, or a new plan figure."))
    t = r["trend"]
    # The plan's own alert already says it, and names what grew.
    if t["rising"] and not r["claude"]["well_above"]:
        this, before = t["week"], t["before"]
        out.append(INC.finding(
            "cost:rising", "cost", INC.WARN,
            f"Claude per episode is rising: {this['cents_per_episode']:.2f}¢ in the "
            f"last 7 days, {before['cents_per_episode']:.2f}¢ the 7 before",
            detail=t,
            problem=f"${this['usd_a_day']:.2f} a day over {this['episodes']:,} episodes, "
                    f"from ${before['usd_a_day']:.2f} a day over "
                    f"{before['episodes']:,}. {_grew_words(t)}".strip(),
            heard="Nothing: cost is watched, never capped (decided item 21).",
            recommended="Look at what grew in the day table under Cost per "
                        "episode on /admin, and at what shipped that week.",
            cost_risk="Each figure is this deployment's own count, priced at "
                      "metering.PRICES.",
            needs="A look before it reaches the plan's alert (IT_COST_RISE "
                  "sets how much is a rise)."))
    f = r["agents"]
    if f.get("well_below"):
        out.append(INC.finding(
            "cost:agents_below", "cost", INC.URGENT,
            f"The agents cost {f['cents_per_episode']:.2f}¢ an episode since "
            f"{since_at} - {f['ratio']:.2f}x the plan's {f['plan_cents']:g}¢: "
            "are they working?",
            detail={**f, "episodes": r["episodes"], "days": r["days"],
                    "since": r["since"], "well_below_at": r["well_below_at"]},
            problem=f"${f['usd']:,.4f} of agent calls over {r['episodes']:,} episodes "
                    f"written since {since_at}, under {r['well_below_at']:g}x the "
                    "plan (IT_COST_WELL_BELOW). With AGENTS on, that is agents held, "
                    "failing or switched off, not a saving (§810).",
            heard="Episodes are made as they were before the agents: their work is "
                  "skipped, never the episode.",
            recommended="Look at /admin's Agents table: who is held (press Release "
                        "if the failure was passing), who is off, and why each fell back.",
            cost_risk="None from the alert; released agents spend their plan again.",
            needs="Your look at the Agents table."))
    return out
