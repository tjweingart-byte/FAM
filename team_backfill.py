"""The episodes kept before the team checks, put through them (PROBLEMS.md §1033).

Since §1028-§1030 a new episode knows which team it means, is filed under it
and is not kept when its script is about a look-alike. The ones already on the
shelf were never asked. This reads each kept episode that names a team whose
name others share, and says what is wrong with it:

* `retire` - its script names a look-alike and never its own team, or uses
  words only the other level has (`team_gate.faults`): taken out of service
  (`cache.retire`). The next tap writes it again; whoever heard it, saved it or
  was sent it still replays what they had (rule:heard-is-kept).
* `refile` - it is filed under, or wears the picture of, a look-alike: moved to
  its own team's category, or its league's or sport's (`category_tag.retag`).
  The picture follows the category (rule:one-category); none is redrawn.
* `record` - nothing wrong, and its teams were never stored: they are.
* `look` - still wears a look-alike's picture, or it cannot be told whose it
  is. For a person; nothing is done to it.

A list first, as `refile_old.py` (§428): `propose` changes nothing, and `apply`
does only the list whose SHA-256 it is given, skipping any episode written
again since. In code: no model, no search, no cost - but a retired episode is
written again, at the usual price, when somebody next taps it. Private searches
are left alone and out of the list. An older version kept for the history
(`ARCHIVE_ORIGIN`) can be re-filed, and is already out of service.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import json
import logging
import pathlib
import types

import cache as cache_mod
import team_gate
import team_identity
import team_registry
import team_resolver

log = logging.getLogger("fam.team_backfill")

REASON = "backfill of the team checks (§1033)"
#: Words read off a script to say it is about sport at all.
_CONFIDENCE = 0.8


# --------------------------------------------------------------------------
# One episode
# --------------------------------------------------------------------------
def _stored(raw: str, reg) -> list:
    """The resolutions kept with an episode (§1028), or [] when there are
    none that still read whole against the registry as it is."""
    try:
        out = []
        for r in json.loads(raw or "[]"):
            ids = tuple(r.get("candidates") or ())
            if r.get("possible", len(ids)) != len(ids):
                return []                # the list was cut: work it out again
            if any(t not in reg.teams for t in (*ids, *filter(None, [r.get("team_id")]))):
                return []
            out.append(team_resolver.Resolution(
                r["mention"], r["status"], r.get("team_id", ""), r.get("club", ""),
                r.get("method", ""), r.get("confidence", 0.0),
                tuple(r.get("evidence") or ()), ids, bool(r.get("former")),
                r.get("leaning", "")))
        return out
    except (ValueError, TypeError, KeyError, AttributeError):
        return []


def _sources(raw: str) -> list:
    try:
        items = json.loads(raw or "{}").get("items") or []
        return [(i.get("title") or "", i.get("url") or "") for i in items
                if i.get("title") and i.get("kind", "article") == "article"
                and not str(i.get("tier") or "").startswith("reference")]
    except (ValueError, AttributeError):
        return []


def _by_script(found: list, script: str, reg) -> list:
    """What is still open, settled by the one team the script says by a name
    only it has. That is what the listener hears, so it is what the picture
    has to match - it is no evidence the script is right."""
    said = team_resolver._only_theirs(reg, script)  # noqa: SLF001
    out = []
    for r in found:
        mine = said & reg.clubs(r.candidates) if (
            r.status == team_resolver.AMBIGUOUS and not r.club) else set()
        if len(mine) != 1:
            out.append(r)
            continue
        club = next(iter(mine))
        sides = tuple(t for t in r.candidates if reg.teams[t].club == club)
        why = r.evidence + ("the script names it",)
        out.append(dataclasses.replace(
            r, club=club, evidence=why, candidates=() if len(sides) == 1 else sides,
            **({"status": team_resolver.RESOLVED, "team_id": sides[0], "method": "script",
                "confidence": _CONFIDENCE} if len(sides) == 1 else {})))
    return team_resolver._once(out)  # noqa: SLF001


def teams_of(row: dict, sentences: list, node: str, reg) -> list:
    """Which teams a kept episode means. Its stored answer, else worked out
    from its question, its articles' headlines and last its script. The
    category it is filed under is what is being checked, so it is evidence
    only that the episode is about sport, and only with the script's word."""
    script = " ".join(sentences)
    found = _stored(row.get("teams", ""), reg)
    if not found:
        words = team_registry.words_in(script)
        sport = _sporty(node) and bool(
            team_resolver._sports_in(words) or team_resolver._leagues_in(words))  # noqa: SLF001
        articles = _sources(row.get("sources", ""))
        for text in (row["query"], row["title"]):
            found = team_resolver.resolve_teams(text, sport=sport, registry=reg)
            if found:
                break
        found = team_resolver.with_evidence(found, articles, registry=reg)
    return _by_script(found, script, reg)


def _sporty(node: str) -> bool:
    import topics

    return node == "sports" or "sports" in topics.category_tree().ancestors(node)


def category_now(words: str, node: str) -> str:
    """Where the app files the episode today (`app._category_of`)."""
    import topics
    import refile_old

    if node and (node in topics.FACETS or topics.category_tree().get(node) is not None):
        return node
    return refile_old.current_node(words)


def picture_node(query: str, title: str, category: str) -> str:
    """The category whose picture the player draws (`app._player_picture`)."""
    import thumbnails

    return (thumbnails.pick_for_player(
        f"{query} {title}".strip(), key=cache_mod.normalize_query(query),
        category=category) or {}).get("node", "")


def _clubs_of(node: str, reg) -> set:
    """The club a category is, or nothing: a league's node, a state's."""
    key = team_registry.norm(node.split("#")[0])
    ids = reg.candidates(key)
    if not any(team_resolver._full_name(reg.teams[t], key) for t in ids):  # noqa: SLF001
        return set()
    return set(reg.clubs(ids))


def _others_named(teams, sentences: list) -> str:
    """The script names a team of the asked name that the question's own words
    rule out, and none it could be: "Bears QB enters the transfer portal"
    told as the Chicago Bears'."""
    reg = teams.reg
    said = team_resolver._only_theirs(reg, " ".join(sentences))  # noqa: SLF001
    for r in teams.open:
        possible = reg.clubs(r.candidates)
        wrong = said & (reg.clubs(reg.candidates(r.mention)) - possible)
        if wrong and not said & possible:
            who = " and ".join(sorted(f"the {team_gate._name(reg, c)}" for c in wrong))  # noqa: SLF001
            return f'other team: "{r.mention}" cannot be {who} here, and it names nobody else'
    return ""


def look(row: dict, sentences: list, reg=None) -> dict:
    """One episode's verdict: `{"do", "why", ...}`, or {} when it names no
    team whose name others share."""
    import topics

    reg = reg or team_registry.current()
    query, title = row["query"], row["title"]
    now = category_now(row["category"], row["category_node"])
    found = teams_of(row, sentences, now, reg)
    teams = team_identity.Teams(found, reg)
    if not teams or not (teams.alikes or teams.open):
        return {}
    notes = types.SimpleNamespace(teams=found, live_status="")
    kept = json.dumps([r.as_dict() for r in found], ensure_ascii=False)
    out = {"do": "", "why": "", "now": now, "to": now,
           "teams": "" if row.get("teams") == kept else kept,
           "means": ", ".join(dict.fromkeys(
               [t.display_name for t in teams.settled]
               + [r.club.split(":")[-1] for r in teams.sides]
               + [f"{r.mention} (open)" for r in teams.open]))}

    faults = [f"{f.what}: {f.detail}" for f in team_gate.faults(sentences, notes, query)]
    faults += [f for f in [_others_named(teams, sentences)] if f]
    if faults and row["origin"] != cache_mod.ARCHIVE_ORIGIN:
        return {**out, "do": "retire", "why": "; ".join(faults)}

    text = f"{query} {title}".strip()
    to = team_identity.category(now, notes, text, teams) if now else ""
    before = picture_node(query, title, now)
    wrong = _clubs_of(before, reg)
    wrong = bool(wrong and not wrong & teams.clubs and wrong & (teams.alikes | teams.maybe))
    if wrong and to == now:
        # Filed nowhere, or somewhere true, and the words still drew a
        # look-alike: its own category says whose it is.
        ids = [t.team_id for t in teams.settled] or [
            t for r in (*teams.sides, *teams.open) for t in r.candidates]
        tree = topics.category_tree()
        to = (team_identity._own_node(tree, reg.teams[ids[0]]) if len(ids) == 1  # noqa: SLF001
              else "") or team_identity._general(tree, reg, ids)  # noqa: SLF001
    after = picture_node(query, title, to) if to != now else before
    out.update(to=to, picture=before, picture_after=after)
    left = _clubs_of(after, reg)
    if left and not left & teams.clubs and left & (teams.alikes | teams.maybe):
        out["still"] = f"would still wear {after}"
    if to != now:
        why = f"filed under {now or 'nothing'}"
        return {**out, "do": "refile",
                "why": why + (f", wearing {before}" if wrong else "")}
    if out.get("still"):
        return {**out, "do": "look", "why": f"wears {before}, and filing cannot move it"}
    if faults:
        return {**out, "do": "look", "why": "an older version: " + "; ".join(faults)}
    return {**out, "do": "record" if out["teams"] else "", "why": ""}


# --------------------------------------------------------------------------
# All of them
# --------------------------------------------------------------------------
def propose(cache, page: int = 200) -> dict:
    """Every kept episode checked. Changes nothing."""
    reg = team_registry.current()
    out = {"scanned": 0, "shared": 0, "passed": 0, "failed": 0, "errors": 0,
           "changes": [], "look": []}
    after = ""
    while True:
        rows = cache.backfill_rows(after, page)
        if not rows:
            break
        after = rows[-1]["key"]
        for row in rows:
            out["scanned"] += 1
            try:
                found = look(row, row["sentences"], reg)
            except Exception:  # noqa: BLE001 - one row never stops the list
                log.exception("could not check %r", row["key"][:12])
                out["errors"] += 1
                continue
            if not found:
                continue
            out["shared"] += 1
            line = {**{k: row[k] for k in ("key", "query", "title", "origin", "sourced",
                                           "category", "category_node")}, **found}
            if found["do"] in ("retire", "refile", "look"):
                out["failed"] += 1
            else:
                out["passed"] += 1
            if found["do"] == "look":
                out["look"].append(line)
            elif found["do"]:
                out["changes"].append(line)
    # The ones a person reads first, first; numbered so one can be left out.
    order = {"retire": 0, "refile": 1, "record": 2}
    out["changes"].sort(key=lambda c: order[c["do"]])
    for n, change in enumerate(out["changes"], 1):
        change["n"] = n
    return out


def counts(proposal: dict) -> dict:
    done = {k: sum(1 for c in proposal["changes"] if c["do"] == k)
            for k in ("retire", "refile", "record")}
    return {k: proposal[k] for k in ("scanned", "shared", "passed", "failed", "errors")} | {
        **done, "look": len(proposal["look"])}


def write_report(proposal: dict, path) -> str:
    """The list as JSON at `path`, and to read beside it. Its SHA-256."""
    path = pathlib.Path(path)
    body = dict(proposal, reason=REASON, counts=counts(proposal),
                made=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    data = json.dumps(body, indent=1, sort_keys=True).encode("utf-8")
    path.write_bytes(data)
    path.with_suffix(".md").write_text(
        "# Episodes about the wrong team, to review\n\n" + "\n".join(lines(proposal)) + "\n",
        encoding="utf-8")
    return hashlib.sha256(data).hexdigest()


def lines(proposal: dict, show: int = 0) -> list:
    """The list as a person reads it; `show` cuts each part, 0 for all."""
    out = []
    for do, heading in (("retire", "TAKE OUT OF SERVICE (written again on the next tap)"),
                        ("refile", "MOVE TO THE RIGHT CATEGORY (the picture follows)"),
                        ("look", "FOR YOU TO LOOK AT (nothing is done to these)")):
        rows = proposal["look"] if do == "look" else [
            c for c in proposal["changes"] if c["do"] == do]
        if not rows:
            continue
        out += [f"{heading}: {len(rows)}", ""]
        for c in rows[:show or None]:
            number = f"{c['n']}. " if "n" in c else "- "
            move = f" -> {c['to']}" if do == "refile" else ""
            out += [f"{number}{c['query'][:110]!r}  [{c['title'][:80]}]",
                    f"    means {c['means']}; {c['why']}{move}"]
            if do == "refile" and c.get("still"):
                out.append(f"    {c['still']}")
        if show and len(rows) > show:
            out.append(f"    ... and {len(rows) - show} more in the file")
        out.append("")
    return out


def apply(cache, path, approve: str, skip=(), dry_run: bool = False) -> dict:
    """Do the reviewed list, only when `approve` is its SHA-256. `skip` is
    the numbers of the ones to leave as they are."""
    data = pathlib.Path(path).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    out = {"retired": 0, "refiled": 0, "recorded": 0, "left": 0, "skipped": [], "failed": []}
    if (approve or "").strip().lower() != digest:
        return {**out, "refused": "the approval does not name this list "
                                  f"(its SHA-256 is {digest}); nothing was changed"}
    import category_tag

    skip = {int(n) for n in skip}
    for change in json.loads(data).get("changes", []):
        key, did = change["key"], change["do"]
        if change["n"] in skip:
            out["left"] += 1
            continue
        why = _stale(cache, change)
        if why:
            out["skipped"].append({"n": change["n"], "why": why})
            continue
        if did == "retire":
            if not dry_run and not cache.retire(key):
                out["failed"].append({"n": change["n"], "why": "could not be retired"})
                continue
            out["retired"] += 1
            continue
        if did == "refile":
            result = category_tag.retag(
                cache, key, change["to"], reason=REASON, dry_run=dry_run,
                first_filing=True, was=change["now"])
            if result.get("failed"):
                out["failed"].append({"n": change["n"], "why": "; ".join(result["failed"])})
            else:
                out["refiled"] += 1
        else:
            out["recorded"] += 1
        if change.get("teams") and not dry_run:
            cache.set_teams(key, change["teams"])
    if not dry_run:
        log.info("teams: backfill applied: %s", {k: v if isinstance(v, int) else len(v)
                                                 for k, v in out.items()})
    return out


def _stale(cache, change: dict) -> str:
    """Why an episode is no longer the one reviewed, or ""."""
    sourced = cache.sourced_at(change["key"])
    if sourced is None:
        return "no longer kept"
    if int(sourced) != int(change["sourced"] or 0):
        return "written again since"
    if cache.category_pair(change["key"]) != (change["category"], change["category_node"]):
        return "filed again since"
    return ""
