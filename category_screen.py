"""The screen: an agent checks every proposed category; the owner decides (§826).

The owner, 2026-12-09: "the way we add and take away categories is not very
strategic. There's a lot of redundancy, nobody checks the changes (an agent
should do this), and there's not a lot of logic that goes into changes to
the tree. When a new topic is proposed, the category that it is put into
has to make more sense ... It should also be checked that the category
isn't already there but just worded a little differently or plural versus
nonplural." And on who decides: "The agent should screen each one, but
after the screening we should have the final say."

So nothing grows the tree at runtime any more (`CATEGORIES_GROW=0`). What
the sweep, the writer and the story pool would have minted is a *candidate*
(`CategoryStore.candidate_note`), and this module screens each one, cheapest
first:

1. **Code** (`code_screen`). The shared resolver's steps 1-3
   (`category_resolve`): the same name as a plural, another spelling,
   another order or with a filler word is **another name for the node that
   exists** - an alias, never a second node. A subject the rules never offer
   alone is not a topic. Code also notes what the agent should weigh: a
   loose likeness, a name inside another, the evidence against the bar.
2. **The agent** (`ask`). One batched call a sweep. Unlike the old placer,
   which saw only the eight top-level names and invented the levels between
   (`automotive` beside `automotive industry`), it is shown **the real tree**
   - every category under each top-level category the candidates point at,
   plus the nodes nearest each candidate by meaning - and must choose an
   **existing** parent, say why a listener would look there, and name the
   runner-up it rejected. Or say it is an alias of a node that exists, or
   not a topic.
3. **Code again** (`settle`). Whatever the agent said is checked: the
   parent exists and the new category sits no deeper than
   `CATEGORIES_MAX_DEPTH`; it would not be its parent's only child; a
   person or a company (outside seven) is an alias, never a node; the name
   the agent gives is not itself a variant of something there; and the
   evidence clears the bar (`CANDIDATE_MIN_EPISODES` episodes the writer
   filed under its words and `CANDIDATE_MIN_PEOPLE` people who searched it,
   within `CANDIDATE_WINDOW_DAYS`). Below the bar, a real topic *waits*.

**The screen changes nothing.** Every proposal waits on /admin, where the
owner approves it, changes its target, or refuses it (`decide`); an approval
is the owner's own edit (`owner_add`, `owner_alias`), so nothing grows it
back and nothing undoes it. What the owner did is kept beside each proposal
and `report` counts how often they agreed.

Only the candidate's words, its evidence counts and the writer's titles of
its episodes reach the model, never a listener's question
(`app-review-safety`). No key or `CATEGORIES_SCREEN=0`: candidates are still
listed, with code's screening alone.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Awaitable, Callable, Iterable, Optional

import categories
import category_resolve

log = logging.getLogger(__name__)

ALIAS, ADD, NOT_TOPIC, WAIT = "alias", "add", "not_topic", "wait"
PROPOSALS = (ALIAS, ADD, NOT_TOPIC, WAIT)

BY_CODE, BY_AGENT = "code", "agent"
#: Screened with no agent to ask (no key, or `CATEGORIES_SCREEN=0`): code's
#: notes only, so the agent screens it once there is one.
BY_NONE = "none"

KINDS = ("topic", "team", "company", "place", "person", "other")

#: The only companies that are categories (OPERATING-RULES 2); every other
#: company is another name on its sector.
COMPANIES = frozenset({"apple", "google", "microsoft", "meta", "amazon",
                       "nvidia", "tesla"})

#: How much of the tree one prompt carries.
MAX_LINES_PER_FACET = 400
MAX_TITLES = 3

#: A screened candidate is looked at again only when its evidence changed
#: and at least this long has passed.
RESCREEN_SECONDS = 86400.0

Screener = Callable[[str], Awaitable[Optional[list]]]

SCREEN_SYSTEM = (
    "You screen proposed categories for the category tree of a news-and-"
    "interests audio app. Listeners follow categories and every episode is "
    "filed under one. Each candidate below is a phrase the app saw - in what "
    "listeners searched, in the category a writer gave an episode, or as a "
    "live story's subject - that no category in the tree matches. The tree "
    "is kept small on purpose: one category per subject, other wordings are "
    "aliases, and a category must be able to carry a regular briefing of its "
    "own.\n\n"
    "For each candidate, answer one of:\n"
    "- alias: it is a subject the tree already holds under another name - a "
    "synonym, abbreviation, rewording, plural, narrower slice whose episodes "
    "belong there, a person (people are never categories: put them on the "
    "institution or topic they belong to), or a company other than Apple, "
    "Google, Microsoft, Meta, Amazon, Nvidia or Tesla (put it on its "
    "sector). `target` is that existing category, spelled exactly as in the "
    "tree.\n"
    "- add: it is a distinct, lasting subject people would follow that "
    "nothing in the tree covers, broad enough to carry a regular briefing "
    "of its own. The bar is high: most candidates are aliases or not "
    "topics, and when a candidate is a narrower slice, an angle on, or one "
    "story inside a category that exists, it is an alias of that category, "
    "not a new one. `target` is the EXISTING category it "
    "belongs directly under, spelled exactly as in the tree (a top-level "
    "name is allowed). Never invent a level that is not in the tree. Choose "
    "where a listener would look for it, by what it is about, not by a word "
    "it shares with a category. Give `runner_up`, the next-best parent you "
    "rejected, and `name`, its display name: US English, sentence case with "
    "proper nouns capitalized, plural for things followed as a class "
    "(Startups) and singular for fields (Physics), no filler words "
    "('industry', 'business', 'market', 'policy') unless they separate the "
    "business from the subject, at most four words, '&' to join two ideas.\n"
    "- not_topic: it is not a subject - an everyday word, a fragment of a "
    "question, or the wording of one passing story.\n"
    "- wait: it may be a real subject but the evidence does not settle it.\n\n"
    "`kind` is topic, team, company, place, person or other. Use the notes "
    "code made and the episode titles as evidence. `why` is one or two "
    "sentences about the category and its place in the tree, stating nothing "
    "about the world. Answer for every candidate, spelled exactly as given."
)

SCREEN_SCHEMA = {
    "type": "object",
    "properties": {
        "screens": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "candidate": {"type": "string"},
                    "verdict": {"type": "string", "enum": list(PROPOSALS)},
                    "target": {"type": "string"},
                    "runner_up": {"type": "string"},
                    "name": {"type": "string"},
                    "kind": {"type": "string", "enum": list(KINDS)},
                    "why": {"type": "string"},
                },
                "required": ["candidate", "verdict", "target", "runner_up",
                             "name", "kind", "why"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["screens"],
    "additionalProperties": False,
}


# --------------------------------------------------------------------------
# Who is screened
# --------------------------------------------------------------------------

def ready() -> bool:
    """Whether the agent will be asked: on, and a key to ask with."""
    from config import settings

    if not (settings.categories and settings.categories_screen):
        return False
    try:
        import credentials
        return bool(credentials.active("ANTHROPIC_API_KEY"))
    except Exception:  # noqa: BLE001 - no key is the answer
        return False


def _signature(c: dict) -> str:
    return f"{int(c.get('episodes') or 0)}/{int(c.get('people') or 0)}"


def moot(store, c: dict) -> bool:
    """Whether a candidate's phrase has since become a category or another
    name for one (the owner added it, the migration did): nothing is left to
    decide."""
    phrase = c["id"]
    return store.get(phrase) is not None or bool(store.alias_of(phrase))


def pending(store, limit: int, now: Optional[float] = None,
            ask: bool = False) -> list[dict]:
    """Open candidates to screen: never screened first, then those whose
    evidence changed since a screening older than a day, and - once there is
    an agent (`ask`) - those screened without one. Most evidence first. A
    candidate that is now in the tree is dropped."""
    now = time.time() if now is None else now
    fresh, again = [], []
    for c in store.candidates(open_only=True):
        if moot(store, c):
            store.candidate_drop(c["id"])
        elif not c["screened_at"] or (ask and c["judge"] == BY_NONE):
            fresh.append(c)
        elif (c["screened_on"] != _signature(c) and c["judge"] != BY_CODE
              and now - float(c["screened_at"]) >= RESCREEN_SECONDS):
            again.append(c)
    return (fresh + again)[:max(0, int(limit))]


def bar(c: dict) -> tuple[bool, str]:
    """Whether a candidate's evidence clears the bar for a new category, and
    the sentence that says how far."""
    from config import settings

    made, people = int(c.get("episodes") or 0), int(c.get("people") or 0)
    need_e, need_p = settings.candidate_min_episodes, settings.candidate_min_people
    days = settings.candidate_window_days
    ok = made >= need_e and people >= need_p
    return ok, (f"{made} of {need_e} episodes and {people} of {need_p} people "
                f"in {days} days")


# --------------------------------------------------------------------------
# Code first
# --------------------------------------------------------------------------

def code_screen(store, c: dict) -> tuple[Optional[dict], list[str]]:
    """Code's verdict, when code can give one, and what it noticed either
    way. A verdict only for what is certain: another name for a node that
    exists, or a subject never offered alone."""
    phrase = c["id"]
    notes: list[str] = []
    if category_resolve.key_of(phrase) in category_resolve.never_standalone():
        return ({"proposal": NOT_TOPIC, "target": "",
                 "reason": "covered inside a broader category, never offered "
                           "on its own (OPERATING-RULES 7)"}, notes)
    found = category_resolve.resolve(phrase, store)
    if found.node:
        how = {category_resolve.ALIAS: "already another name for",
               category_resolve.VARIANT: "the same name, worded differently, as",
               category_resolve.KEY: "already"}.get(found.step, "the same as")
        return ({"proposal": ALIAS, "target": found.node,
                 "reason": f"{how} '{found.node}'"}, notes)
    if found.step == category_resolve.AMBIGUOUS and found.readings:
        notes.append("names more than one thing: " + ", ".join(found.readings))
    loose = store.variants_of(phrase, loose=True)
    if len(loose) > 1:
        notes.append("close to " + ", ".join(f"'{n}'" for n in loose))
    words = set(phrase.split())
    inside = sorted(n for n in store.nodes()
                    if n != phrase and set(n.split()) < words)[:4]
    if inside:
        notes.append("contains " + ", ".join(f"'{n}'" for n in inside))
    if len(words) == 1:
        notes.append("a single word")
    ok, said = bar(c)
    notes.append(("clears the bar: " if ok else "below the bar: ") + said)
    return None, notes


# --------------------------------------------------------------------------
# The agent
# --------------------------------------------------------------------------

def _facet_of(store, node_id: str) -> str:
    try:
        import topics
        return topics._root_facet(node_id) or ""
    except Exception:  # noqa: BLE001
        return ""


def outline(store, facet: str, limit: int = MAX_LINES_PER_FACET) -> list[str]:
    """One top-level category's branch as indented lines, the whole of it
    up to `limit`."""
    children: dict[str, list[str]] = {}
    for n in store.nodes().values():
        children.setdefault(n.parent_id, []).append(n.id)
    lines = [facet]

    def walk(parent: str, depth: int) -> None:
        for child in sorted(children.get(parent, ())):
            if len(lines) >= limit:
                return
            lines.append("  " * depth + child)
            walk(child, depth + 1)

    walk(facet, 1)
    if len(lines) >= limit:
        lines.append("  ...")
    return lines


def _neighbours(phrase: str) -> list[str]:
    try:
        import category_near
        return category_near.neighbours(phrase)
    except Exception:  # noqa: BLE001 - context, never a need
        return []


def candidate_line(store, c: dict, notes: list[str], titles: list[str],
                   near: list[str]) -> str:
    parts = [c["id"],
             "seen in: " + (c.get("sources") or "unknown"),
             f"episodes filed under these words: {int(c.get('episodes') or 0)}",
             f"people who searched it: {int(c.get('people') or 0)}"]
    if c.get("facet"):
        parts.append(f"its episodes pointed at: {c['facet']}")
    if near:
        parts.append("closest categories by meaning: " + ", ".join(near))
    if titles:
        parts.append("episode titles: " + "; ".join(
            f'"{str(t)[:120]}"' for t in titles[:MAX_TITLES]))
    if notes:
        parts.append("code noted: " + "; ".join(notes))
    return " | ".join(parts)


def build_prompt(store, batch: list[dict], notes: dict, titles: dict,
                 near: dict) -> str:
    """The tree the candidates touch, then the candidates."""
    import topics

    facets: list[str] = []
    for c in batch:
        for f in [c.get("facet") or ""] + [_facet_of(store, n)
                                          for n in near.get(c["id"], ())]:
            if f in topics.FACETS and f not in facets:
                facets.append(f)
    tree_lines = []
    # Every top-level category with its first level, so a candidate can be
    # put anywhere; the whole branch of each one the candidates point at.
    for facet in sorted(topics.FACETS):
        if facet in facets:
            tree_lines.extend(outline(store, facet))
        else:
            first = sorted(n.id for n in store.nodes().values()
                           if n.parent_id == facet)
            tree_lines.append(facet + " (first level only): " + ", ".join(first))
    lines = [candidate_line(store, c, notes.get(c["id"], []),
                            titles.get(c["id"], []), near.get(c["id"], []))
             for c in batch]
    return ("<tree>\n" + "\n".join(tree_lines) + "\n</tree>\n"
            "<candidates>\nOne per line:\n" + "\n".join(lines)
            + "\n</candidates>")


async def claude_screen(prompt: str) -> Optional[list]:
    """One call for the batch. None for every way it can fail - no key, a
    timeout, a refusal, unreadable JSON - and then nothing is screened."""
    import credentials
    import metering
    from anthropic_client import build_async_client
    from config import settings

    why = metering.model_refusal(settings.category_screen_model)
    if why:
        log.warning("category screen: CATEGORY_SCREEN_MODEL refused (%s); "
                    "the batch waits", why)
        return None
    try:
        client = build_async_client(credentials.active("ANTHROPIC_API_KEY"))
        response = await asyncio.wait_for(
            client.messages.create(
                model=settings.category_screen_model,
                max_tokens=settings.categories_max_tokens,
                system=SCREEN_SYSTEM,
                output_config={
                    "effort": settings.categories_effort,
                    "format": {"type": "json_schema", "schema": SCREEN_SCHEMA},
                },
                messages=[{"role": "user", "content": prompt}],
            ),
            timeout=float(settings.categories_place_timeout_seconds))
    except asyncio.TimeoutError:
        log.warning("category screen: the agent did not answer in time; "
                    "the batch waits for the next sweep")
        return None
    except Exception as exc:  # noqa: BLE001 - availability outranks diagnosis
        log.warning("category screen: the agent failed (%s); the batch waits",
                    exc)
        return None
    import metering

    metering.count_call("category screen" + metering.NIGHTLY_SOURCE_SUFFIX, settings.category_screen_model,
                        getattr(response, "usage", None))
    if getattr(response, "stop_reason", "") == "refusal":
        log.warning("category screen: the agent declined the batch")
        return None
    try:
        text = next(b.text for b in response.content if b.type == "text")
        return list((json.loads(text) or {}).get("screens") or [])
    except (StopIteration, AttributeError, ValueError, TypeError) as exc:
        log.warning("category screen: nothing readable from the agent (%s)", exc)
        return None


# --------------------------------------------------------------------------
# Code again: what the agent said, held to the rules
# --------------------------------------------------------------------------

def _depth(store, node_id: str) -> int:
    import topics
    if node_id in topics.FACETS:
        return 0
    return int(store.depth_of(node_id))


def _is_place(store, node_id: str) -> bool:
    import topics
    return node_id in topics.FACETS or store.get(node_id) is not None


def settle(store, c: dict, answer: dict) -> dict:
    """The agent's answer as a proposal the rules allow. Never trusts a
    target it did not check; below the bar a new category waits."""
    from config import settings

    verdict = str(answer.get("verdict", "")).strip().lower()
    target = categories.normalise(answer.get("target", ""))
    runner = categories.normalise(answer.get("runner_up", ""))
    name = " ".join(str(answer.get("name", "")).split())[:80]
    kind = str(answer.get("kind", "")).strip().lower()
    why = " ".join(str(answer.get("why", "")).split())
    findings: list[str] = []
    out = {"proposal": verdict if verdict in PROPOSALS else WAIT,
           "target": target, "runner_up": runner if _is_place(store, runner) else "",
           "name": name, "kind": kind if kind in KINDS else "", "reason": why}

    if out["proposal"] == ALIAS:
        if store.get(target) is None:
            out.update(proposal=WAIT, target="")
            findings.append("the agent named no category in the tree to "
                            "make it another name of")
        return {**out, "findings": findings}

    if out["proposal"] != ADD:
        return {**out, "findings": findings}

    # A new category: everything code can check.
    if not _is_place(store, target):
        out.update(proposal=WAIT, target="")
        findings.append("the agent named no existing parent")
        return {**out, "findings": findings}
    key = categories.normalise(category_resolve.key_of(name or c["id"]))
    if key != c["id"]:
        twin = (store.get(key) and key) or category_resolve.resolve(key, store).node
        if twin:
            out.update(proposal=ALIAS, target=twin, name="")
            findings.append(f"its proposed name is '{twin}', already in the tree")
            return {**out, "findings": findings}
    if kind == "person" or (kind == "company" and key not in COMPANIES):
        out.update(proposal=WAIT)
        findings.append(f"a {kind} is another name on a category, never one")
    depth = _depth(store, target) + 1
    if depth > settings.categories_max_depth:
        out.update(proposal=WAIT)
        findings.append(f"would sit {depth} levels down; the most is "
                        f"{settings.categories_max_depth}")
    has_children = any(n.parent_id == target for n in store.nodes().values())
    import topics
    if target not in topics.FACETS and not has_children and kind != "place":
        out.update(proposal=WAIT)
        findings.append(f"would be the only category under '{target}'")
    if len(key.split()) > categories.MAX_PHRASE_WORDS:
        out.update(proposal=WAIT)
        findings.append("its name is longer than four words")
    ok, said = bar(c)
    if not ok:
        out.update(proposal=WAIT)
        findings.append("below the bar: " + said)
    return {**out, "findings": findings}


# --------------------------------------------------------------------------
# One pass
# --------------------------------------------------------------------------

async def run(store, titles: Optional[dict] = None,
              limit: Optional[int] = None,
              screener: Optional[Screener] = None,
              now: Optional[float] = None) -> dict:
    """One pass: code first, then one agent call for the rest. Never
    raises; a failed call screens nothing and the batch comes round again.
    Changes nothing in the tree."""
    from config import settings

    titles = titles or {}
    result = {"asked": 0, "code": 0, **{p: 0 for p in PROPOSALS}}
    try:
        if not hasattr(store, "candidates") or not settings.categories:
            return {**result, "off": True}
        size = settings.categories_screen_batch if limit is None else limit
        ask = screener is not None or ready()

        def _code_pass() -> tuple:
            batch = pending(store, size, now, ask=ask)
            to_ask, notes, near = [], {}, {}
            for c in batch:
                verdict, noted = code_screen(store, c)
                notes[c["id"]] = noted
                if verdict:
                    store.candidate_screen(
                        c["id"], proposal=verdict["proposal"],
                        target=verdict["target"], reason=verdict["reason"],
                        findings="; ".join(noted), judge=BY_CODE,
                        on=_signature(c), at=now or 0.0)
                    result["code"] += 1
                    result[verdict["proposal"]] += 1
                elif ask:
                    near[c["id"]] = _neighbours(c["id"])
                    to_ask.append(c)
                else:
                    # No agent: code's notes are the screening, for the owner.
                    store.candidate_screen(
                        c["id"], proposal=WAIT, reason="not screened by the "
                        "agent (no key or CATEGORIES_SCREEN=0)",
                        findings="; ".join(noted), judge=BY_NONE,
                        on="", at=now or 0.0)
            prompt = (build_prompt(store, to_ask, notes, titles, near)
                      if to_ask else "")
            return to_ask, notes, prompt

        to_ask, notes, prompt = await asyncio.to_thread(_code_pass)
        if not to_ask:
            return result
        result["asked"] = len(to_ask)
        rows = await (screener or claude_screen)(prompt)
        if rows is None:
            return {**result, "failed": True}

        def _apply() -> None:
            by_id = {c["id"]: c for c in to_ask}
            for row in rows:
                phrase = categories.normalise((row or {}).get("candidate", ""))
                c = by_id.pop(phrase, None)
                if c is None:
                    continue
                said = settle(store, c, row or {})
                store.candidate_screen(
                    phrase, proposal=said["proposal"], target=said["target"],
                    name=said["name"], kind=said["kind"],
                    reason=said["reason"], runner_up=said["runner_up"],
                    findings="; ".join(notes.get(phrase, []) + said["findings"]),
                    judge=BY_AGENT, on=_signature(c), at=now or 0.0)
                result[said["proposal"]] += 1

        await asyncio.to_thread(_apply)
        return result
    except Exception:  # noqa: BLE001 - never worth a failed sweep
        log.exception("category screen: the pass failed; nothing was screened")
        return {**result, "failed": True}


# --------------------------------------------------------------------------
# The owner's final say
# --------------------------------------------------------------------------

def report(store) -> dict:
    """Counts, and how often the owner agreed with the screen."""
    rows = store.candidates() if hasattr(store, "candidates") else []
    open_rows = [r for r in rows if not r["owner"] and not moot(store, r)]
    by = {p: 0 for p in PROPOSALS}
    for r in open_rows:
        if r["proposal"] in by:
            by[r["proposal"]] += 1
    decided = [r for r in rows if r["owner"] and r["proposal"]]
    agreed = sum(1 for r in decided if r["owner"] == r["proposal"]
                 and (r["owner"] in (NOT_TOPIC, WAIT) or not r["owner_target"]
                      or r["owner_target"] == r["target"]))
    return {"ready": ready(), "open": len(open_rows),
            "unscreened": sum(1 for r in open_rows if not r["screened_at"]),
            "proposals": by, "owner_decided": len(decided),
            "owner_agreed": agreed,
            "agreement": round(agreed / len(decided), 3) if decided else None}


def _path(store, node_id: str) -> str:
    if not node_id:
        return ""
    return " > ".join(list(reversed(store.ancestors(node_id))) + [node_id])


def queue(store, limit: int = 200, titles: Optional[dict] = None) -> dict:
    """What waits for the owner (§829): **only what would make sense to add**
    - a new category the agent placed under an existing parent and that
    cleared every check code holds it to (`settle`: the parent, the depth,
    no lone child, no person or company, no twin, the evidence bar). The
    owner, 2026-12-09: "These should be screened and should only show up if
    they actually make sense to add to the tree."

    Everything else the screen looked at is *screened out* - another name
    for a category already there, not a topic, waiting for evidence, or not
    yet seen by the agent - and is returned as counts and a short list for a
    folded panel, never in the queue. Nothing about it changes the tree:
    an other-name stays a proposal until the owner accepts it there."""
    if not hasattr(store, "candidates"):
        return {"report": report(store), "candidates": [], "screened_out": {}}
    titles = titles or {}
    adds, aliases = [], []
    others = {NOT_TOPIC: 0, WAIT: 0, BY_NONE: 0, BY_CODE: 0}
    for c in store.candidates(open_only=True):
        if not c["screened_at"] or moot(store, c):
            continue
        row = {**c, "target_path": _path(store, c["target"])
               if store.get(c["target"]) else c["target"],
               "titles": list(titles.get(c["id"], []))[:MAX_TITLES]}
        if c["proposal"] == ADD and c["judge"] == BY_AGENT and bar(c)[0]:
            adds.append(row)
        elif c["proposal"] == ALIAS and c["judge"] == BY_AGENT:
            # Code's other names already read as their node (the resolver);
            # only the agent's are a choice left to the owner.
            aliases.append(row)
        elif c["judge"] == BY_NONE:
            others[BY_NONE] += 1
        elif c["proposal"] == ALIAS:
            others[BY_CODE] += 1
        elif c["proposal"] == NOT_TOPIC:
            others[NOT_TOPIC] += 1
        else:
            # WAIT, or an agent's add whose evidence has since fallen below
            # the bar (the window moved on): waiting, either way.
            others[WAIT] += 1
    adds.sort(key=lambda r: (-int(r["people"]), -int(r["episodes"]), r["id"]))
    aliases.sort(key=lambda r: (r["target"], r["id"]))
    return {"report": report(store), "candidates": adds[:limit],
            "screened_out": {
                "aliases": [{k: r[k] for k in ("id", "target", "target_path",
                                               "reason", "episodes", "people")}
                            for r in aliases[:limit]],
                "alias_count": len(aliases),
                "not_topic": others[NOT_TOPIC], "waiting": others[WAIT],
                "no_agent": others[BY_NONE],
                "already_named": others[BY_CODE]}}


def decide(store, phrase: str, action: str, target: str = "", name: str = "",
           reason: str = "") -> dict:
    """The owner's answer on one candidate - final.

    `alias` makes the phrase another name for `target`; `add` makes a new
    category under `target`, named `name` (its key derived from the name,
    and the candidate's phrase then an alias of it if they differ);
    `reject` says it is not a category and never proposes it again. Both
    writes are the owner's own edits. Raises ValueError with a sentence an
    admin can act on."""
    if not hasattr(store, "candidate"):
        raise ValueError("the category tree is not available")
    phrase = categories.normalise(phrase)
    action = str(action or "").strip().lower()
    c = store.candidate(phrase)
    if c is None:
        raise ValueError(f"'{phrase}' is not a candidate")
    target = categories.normalise(target or c["target"])
    why = reason or "the owner, after the screen"
    if action == ALIAS:
        if not target:
            raise ValueError("say which category it is another name for")
        store.owner_alias(phrase, target, why)
        said = f"'{phrase}' now reads as '{target}'"
    elif action == ADD:
        if not target:
            raise ValueError("say which category it goes under")
        key = categories.normalise(category_resolve.key_of(name or c["name"] or phrase))
        twin = store.get(key) and key or category_resolve.resolve(key, store).node
        if twin:
            raise ValueError(f"'{key}' is already in the tree as '{twin}' - "
                             "make it another name instead")
        store.owner_add(key, target, why)
        if key != phrase:
            store.owner_alias(phrase, key, why)
        said = f"added '{key}' under '{target}'"
    elif action == "reject":
        store.owner_refuse(phrase, why)
        action, said = NOT_TOPIC, f"'{phrase}' will not be proposed again"
    else:
        raise ValueError(f"'{action}' is not alias, add or reject")
    store.candidate_decided(phrase, action, target if action != NOT_TOPIC else "")
    return {"ok": True, "said": said}
