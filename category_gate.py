"""The gate: does the tree need this category? (PROBLEMS.md §779)

The tree grows from three places - what listeners search, what the writer
files an episode under, what a live story is about - and until this module
only the first was ever questioned (the placer, §599). A node went live the
moment it was minted and was painted a picture on the same sweep, so a word
that happened to turn up in two questions cost a painting and a place in the
vocabulary. The owner, 12.4: "a way to double check or audit a new category
creation to make sure it is actually a necessary category, and not a word
that happened to popup in multiple searches".

Three steps, cheapest first:

1. **Probation.** A grown node minted after the gate existed is *held*
   until something keeps it: episodes are still filed under it and it still
   ranks, but it is not painted (`thumbnails.wanted`). Holding costs a
   listener nothing - an unpainted node borrows its parent's picture.
2. **Code** (`findings`). A node whose words are another node's - a plural,
   the same words in another order - is a duplicate, and code says so with
   no model.
3. **The auditor** (`ask`). One batched model call a sweep, like the placer:
   each candidate with its place in the tree, its siblings, how many kept
   episodes are filed there and their titles. It answers keep, merge, reject
   or unsure, with a reason.

**The auditor removes nothing.** A keep makes a node live. Anything else
stays held and waits for the owner on /admin (`queue`, `decide`), where one
tap confirms it through the owner's own edit (`category_review.apply`, so
the episodes move with it, §600, and nothing grows the phrase back, §585) or
overrules it. What the owner did is kept beside each verdict, and `report`
counts how often the two agreed: the auditor earns the right to act alone
by that number, not by being built (`episode-quality`'s rule for a grader).

**The existing tree is audited too**, at the same pace after the new nodes.
A node that was already live is never held by having no verdict yet - only
by a verdict against it - so nothing changes for it until it is judged.

**No key, nothing held.** A layer that adds quality must not subtract
availability: with the gate off or no key to ask with, an unjudged node is
live as it always was. A verdict already given stands.

The seed, the owner's own nodes and any node the owner placed are never
judged. Only titles the writer wrote reach the model, never a listener's
question (`app-review-safety`).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Awaitable, Callable, Iterable, Optional

import categories

log = logging.getLogger(__name__)

KEEP, MERGE, REJECT, UNSURE = "keep", "merge", "reject", "unsure"
VERDICTS = (KEEP, MERGE, REJECT, UNSURE)

#: Who gave a verdict.
BY_CODE, BY_AUDITOR, BY_OWNER = "code", "auditor", "owner"

#: Sources nobody second-guesses: the declared scaffold and the owner's own.
EXEMPT_SOURCES = (categories.SOURCE_SEED, categories.SOURCE_OWNER)

#: How much of a candidate's surroundings the auditor is shown.
MAX_SIBLINGS = 14
MAX_TITLES = 3

Auditor = Callable[[str], Awaitable[Optional[list]]]

AUDITOR_SYSTEM = (
    "You review candidate categories for a news-and-interests audio app's "
    "category tree. Each category is a subject listeners follow and that "
    "many episodes are filed under. Candidates were created automatically - "
    "from words that recurred in searches, or from the words a writer filed "
    "one or two episodes under - and many are not needed.\n\n"
    "For each candidate decide whether the tree needs it:\n"
    "- keep: it names a particular, lasting subject people would follow or "
    "ask about again - a team, league, person, company, field, place, "
    "recurring event or established topic - and nothing already in the tree "
    "is that subject.\n"
    "- merge: it is the same subject as an existing category (a synonym, "
    "plural, abbreviation, rewording, or a slice so thin its episodes belong "
    "to that category). Give that category in `into`, spelled exactly as it "
    "appears in the candidate's path or siblings.\n"
    "- reject: it is not a subject at all - an everyday word or fragment "
    "('company', 'update', 'season'), a piece of a question, or the wording "
    "of one passing story that will not come up again.\n"
    "- unsure: the evidence does not settle it.\n\n"
    "A category with no episodes can still be a real subject; judge the "
    "phrase and its place, and use the episode titles as evidence of what "
    "was filed there. A category that only repeats its parent with an "
    "adjective is usually a merge. Prefer merge over reject when a real "
    "category for its episodes exists. One short reason each, about the "
    "category, stating nothing about the world. Answer for every candidate, "
    "spelled exactly as given."
)

AUDITOR_SCHEMA = {
    "type": "object",
    "properties": {
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "subject": {"type": "string"},
                    "verdict": {"type": "string", "enum": list(VERDICTS)},
                    "into": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["subject", "verdict", "into", "reason"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["verdicts"],
    "additionalProperties": False,
}


# --------------------------------------------------------------------------
# Who is judged, and who is held
# --------------------------------------------------------------------------

def ready() -> bool:
    """Whether the auditor will be asked: on, and a key to ask with."""
    from config import settings

    if not (settings.categories and settings.categories_gate):
        return False
    try:
        import credentials
        return bool(credentials.active("ANTHROPIC_API_KEY"))
    except Exception:  # noqa: BLE001 - no key is the answer
        return False


def exempt(store, node) -> bool:
    if node is None or node.source in EXEMPT_SOURCES:
        return True
    placed = getattr(store, "placed_by_owner", None)
    return bool(placed and placed(node.id))


def held(store, is_ready: Optional[bool] = None) -> frozenset:
    """Nodes on probation: not painted until something keeps them.

    A verdict against a node holds it whenever it was minted. No verdict
    holds only a node minted since the gate existed, and only while the
    auditor can be asked - with no key an unjudged node is live, as before."""
    gate = getattr(store, "gate", None)
    if gate is None:
        return frozenset()
    try:
        verdicts = gate()
        epoch = store.gate_epoch()
        nodes = store.nodes()
    except Exception:  # noqa: BLE001 - "nothing held" is the safe answer
        log.exception("could not read the category gate")
        return frozenset()
    if is_ready is None:
        is_ready = ready()
    out = set()
    for node_id, node in nodes.items():
        if exempt(store, node):
            continue
        verdict = verdicts.get(node_id, ("",))[0]
        if verdict == KEEP:
            continue
        if verdict or (is_ready and epoch and node.first_seen >= epoch):
            out.add(node_id)
    return frozenset(out)


def candidates(store, limit: int) -> list:
    """Unjudged grown nodes, newest first: a new node is the one being held,
    so it goes ahead of the tree that was already there."""
    verdicts = store.gate()
    pool = [n for n in store.nodes().values()
            if n.id not in verdicts and not exempt(store, n)]
    pool.sort(key=lambda n: (-n.first_seen, n.id))
    return pool[:max(0, int(limit))]


# --------------------------------------------------------------------------
# Code first
# --------------------------------------------------------------------------

def _stem(word: str) -> str:
    for end in ("ies", "es", "s"):
        if word.endswith(end) and len(word) - len(end) >= 3:
            return word[:-len(end)] + ("y" if end == "ies" else "")
    return word


def word_key(phrase: str) -> frozenset:
    """A phrase's words with plurals and order taken off."""
    return frozenset(_stem(w) for w in categories.normalise(phrase).split())


def duplicate_of(store, node) -> str:
    """Another node holding the same words (a plural, another order), when
    that one has the better claim: exempt, or older. '' when none."""
    key = word_key(node.id)
    best = None
    for other in store.nodes().values():
        if other.id == node.id or word_key(other.id) != key:
            continue
        if node.id in store.ancestors(other.id):
            continue  # cannot merge a node into its own branch
        claim = (0 if exempt(store, other) else 1, other.first_seen, other.id)
        if best is None or claim < best[0]:
            best = (claim, other.id)
    if best is None:
        return ""
    if best[0][0] == 0 or best[0][1] <= node.first_seen:
        return best[1]
    return ""


def findings(store, node, evidence: Optional[dict] = None) -> list[str]:
    """What code can say about a candidate, as short phrases the auditor
    and the owner both read. Never a verdict except through `duplicate_of`."""
    evidence = evidence or {}
    out = []
    twin = duplicate_of(store, node)
    if twin:
        out.append(f"same words as '{twin}'")
    made = int((evidence.get("counts") or {}).get(node.id, 0))
    if not made:
        out.append("no kept episode filed here")
    elif made == 1:
        out.append("one kept episode")
    if len(node.id.split()) == 1:
        out.append("a single word")
    parent_words = set(categories.normalise(node.parent_id).split())
    if parent_words and parent_words < set(node.id.split()):
        out.append("its parent's name plus a word")
    return out


# --------------------------------------------------------------------------
# The auditor
# --------------------------------------------------------------------------

def _path(store, node_id: str) -> str:
    return " > ".join(list(reversed(store.ancestors(node_id))) + [node_id])


def candidate_line(store, node, evidence: Optional[dict] = None) -> str:
    evidence = evidence or {}
    siblings = sorted(n.id for n in store.nodes().values()
                      if n.parent_id == node.parent_id and n.id != node.id)
    below = sum(1 for n in store.nodes().values() if n.parent_id == node.id)
    made = int((evidence.get("counts") or {}).get(node.id, 0))
    titles = [str(t)[:120] for t in
              (evidence.get("titles") or {}).get(node.id, ())][:MAX_TITLES]
    parts = [node.id, f"path: {_path(store, node.id)}",
             f"made from: {node.source or 'unknown'}",
             f"kept episodes: {made}"]
    if titles:
        parts.append("titles: " + "; ".join(f'"{t}"' for t in titles))
    if siblings:
        parts.append("siblings: " + ", ".join(siblings[:MAX_SIBLINGS]))
    if below:
        parts.append(f"categories below it: {below}")
    noted = findings(store, node, evidence)
    if noted:
        parts.append("noted: " + ", ".join(noted))
    return " | ".join(parts)


def build_prompt(store, nodes: list, evidence: Optional[dict] = None) -> str:
    lines = [candidate_line(store, n, evidence) for n in nodes]
    return ("<request>\nCandidate categories, one per line:\n"
            + "\n".join(lines) + "\n</request>")


async def claude_auditor(prompt: str) -> Optional[list]:
    """One call for the batch. None for every way it can fail - no key, a
    timeout, a refusal, unreadable JSON - and then nothing is judged."""
    import credentials
    import metering
    from anthropic_client import build_async_client
    from config import settings

    why = metering.model_refusal(settings.categories_model)
    if why:
        log.warning("category auditor: CATEGORIES_MODEL refused (%s); "
                    "nothing is judged", why)
        return None
    try:
        client = build_async_client(credentials.active("ANTHROPIC_API_KEY"))
        response = await asyncio.wait_for(
            client.messages.create(
                model=settings.categories_model,
                max_tokens=settings.categories_max_tokens,
                system=AUDITOR_SYSTEM,
                output_config={
                    "effort": settings.categories_effort,
                    "format": {"type": "json_schema", "schema": AUDITOR_SCHEMA},
                },
                messages=[{"role": "user", "content": prompt}],
            ),
            timeout=float(settings.categories_place_timeout_seconds))
    except asyncio.TimeoutError:
        log.warning("category gate: the auditor did not answer in time; "
                    "the batch waits for the next sweep")
        return None
    except Exception as exc:  # noqa: BLE001 - availability outranks diagnosis
        log.warning("category gate: the auditor failed (%s); the batch waits",
                    exc)
        return None
    import metering

    metering.count_call("category auditor", settings.categories_model,
                        getattr(response, "usage", None))
    if getattr(response, "stop_reason", "") == "refusal":
        log.warning("category gate: the auditor declined the batch")
        return None
    try:
        text = next(b.text for b in response.content if b.type == "text")
        return list((json.loads(text) or {}).get("verdicts") or [])
    except (StopIteration, AttributeError, ValueError, TypeError) as exc:
        log.warning("category gate: nothing readable from the auditor (%s)",
                    exc)
        return None


def _valid_target(store, node_id: str, target: str) -> str:
    target = categories.normalise(target)
    if not target or target == node_id or not categories.holds(store, target):
        return ""
    if node_id in store.ancestors(target):
        return ""
    return target


def apply_verdicts(store, rows: Iterable[dict], asked: Iterable[str],
                   noted: Optional[dict] = None,
                   now: Optional[float] = None) -> dict:
    """Record what the auditor said. Only about nodes it was shown; a merge
    into something the tree does not hold is recorded as unsure, never
    guessed. Changes nothing in the tree."""
    asked_set = {categories.normalise(a) for a in asked}
    noted = noted or {}
    out = {v: 0 for v in VERDICTS}
    seen = set()
    for row in rows or ():
        node_id = categories.normalise((row or {}).get("subject", ""))
        verdict = str((row or {}).get("verdict", "")).strip().lower()
        if (node_id not in asked_set or node_id in seen
                or verdict not in VERDICTS or store.get(node_id) is None):
            continue
        seen.add(node_id)
        reason = str((row or {}).get("reason", "")).strip()
        target = ""
        if verdict == MERGE:
            target = _valid_target(store, node_id, (row or {}).get("into", ""))
            if not target:
                verdict = UNSURE
                reason = (reason + " (named no category in the tree to merge "
                          "into)").strip()
        if store.gate_set(node_id, verdict, target, reason, BY_AUDITOR,
                          ", ".join(noted.get(node_id, ())), at=now or 0.0,
                          reload=False):
            out[verdict] += 1
    store.reload()
    return out


async def run(store, evidence: Optional[dict] = None,
              limit: Optional[int] = None,
              auditor: Optional[Auditor] = None,
              now: Optional[float] = None) -> dict:
    """One pass: code's duplicates, then one auditor call for the rest.
    Never raises; a failed call judges nothing and the batch comes round
    again."""
    from config import settings

    result = {"asked": 0, "code": 0, **{v: 0 for v in VERDICTS}}
    try:
        if not hasattr(store, "gate") or not settings.categories_gate:
            return {**result, "off": True}
        if auditor is None and not ready():
            return {**result, "skipped": "no key"}
        size = settings.categories_gate_batch if limit is None else limit

        def _code_pass() -> tuple:
            # Off the event loop: it walks the tree and writes verdicts.
            batch = candidates(store, size)
            noted = {n.id: findings(store, n, evidence) for n in batch}
            to_ask, by_code = [], 0
            for node in batch:
                twin = duplicate_of(store, node)
                if twin:
                    store.gate_set(node.id, MERGE, twin,
                                   f"the same words as '{twin}'", BY_CODE,
                                   ", ".join(noted[node.id]), at=now or 0.0,
                                   reload=False)
                    by_code += 1
                else:
                    to_ask.append(node)
            if by_code:
                store.reload()
            prompt = build_prompt(store, to_ask, evidence) if to_ask else ""
            return to_ask, noted, by_code, prompt

        to_ask, noted, by_code, prompt = await asyncio.to_thread(_code_pass)
        result["code"] = by_code
        result[MERGE] += by_code
        if to_ask:
            result["asked"] = len(to_ask)
            rows = await (auditor or claude_auditor)(prompt)
            if rows is None:
                result["failed"] = True
            else:
                said = await asyncio.to_thread(
                    apply_verdicts, store, rows, [n.id for n in to_ask],
                    noted, now)
                for verdict, n in said.items():
                    result[verdict] += n
        return result
    except Exception:  # noqa: BLE001 - never worth a failed sweep
        log.exception("category gate: the pass failed; nothing was judged")
        return {**result, "failed": True}


# --------------------------------------------------------------------------
# The owner's side
# --------------------------------------------------------------------------

def _card(store, row: dict, evidence: dict) -> dict:
    node = store.get(row["node"])
    return {**row,
            "path": _path(store, row["node"]) if node else row["node"],
            "source": node.source if node else "",
            "first_seen": node.first_seen if node else 0.0,
            "new": bool(node and node.first_seen >= store.gate_epoch()),
            "episodes": int((evidence.get("counts") or {}).get(row["node"], 0)),
            "titles": list((evidence.get("titles") or {}).get(row["node"], ())
                           )[:MAX_TITLES]}


def report(store) -> dict:
    """Counts, and how often the owner agreed with a verdict they acted on."""
    rows = store.gate_rows() if hasattr(store, "gate_rows") else []
    nodes = store.nodes()
    counts = {v: 0 for v in VERDICTS}
    for row in rows:
        if row["node"] in nodes and row["verdict"] in counts:
            counts[row["verdict"]] += 1
    grown = [n for n in nodes.values() if not exempt(store, n)]
    judged = {r["node"] for r in rows}
    decided = [r for r in rows if r["owner"] and r["first"]]
    agreed = sum(1 for r in decided if r["owner"] == r["first"])
    return {"ready": ready(), "grown": len(grown),
            "unjudged": sum(1 for n in grown if n.id not in judged),
            "held": len(held(store)), "verdicts": counts,
            "owner_decided": len(decided), "owner_agreed": agreed,
            "agreement": round(agreed / len(decided), 3) if decided else None}


def queue(store, evidence: Optional[dict] = None, kept_limit: int = 60) -> dict:
    """What waits for the owner (every verdict but keep on a node still in
    the tree, undecided), and the auditor's latest keeps to spot-check."""
    evidence = evidence or {}
    rows = store.gate_rows() if hasattr(store, "gate_rows") else []
    nodes = store.nodes()
    waiting, kept = [], []
    for row in rows:
        if row["node"] not in nodes or row["owner"]:
            continue
        if row["verdict"] == KEEP:
            if len(kept) < kept_limit:
                kept.append(_card(store, row, evidence))
        else:
            waiting.append(_card(store, row, evidence))
    order = {MERGE: 0, REJECT: 1, UNSURE: 2}
    waiting.sort(key=lambda r: (0 if r["new"] else 1,
                                order.get(r["verdict"], 3), -r["at"]))
    return {"report": report(store), "waiting": waiting, "kept": kept}


def decide(store, node: str, action: str, target: str = "", reason: str = "",
           cache=None) -> dict:
    """The owner's answer on one judged node: `keep`, `remove` or `merge`.

    Remove and merge are the owner's own edit (`category_review.apply`):
    the episodes go with the node and nothing grows the phrase back. Raises
    ValueError with a sentence an admin can act on."""
    import category_review

    node = categories.normalise(node)
    action = str(action or "").strip().lower()
    if store.get(node) is None:
        raise ValueError(f"'{node}' is not in the tree")
    was = store.gate().get(node, ("", ""))
    if action == KEEP:
        said = {"ok": True, "said": "kept"}
    elif action in ("remove", MERGE):
        target = target or (was[1] if action == MERGE else "")
        if action == MERGE and not target:
            raise ValueError("say which category to merge it into")
        said = category_review.apply(
            store, action, node, target if action == MERGE else "",
            reason or "the category gate", cache)
    else:
        raise ValueError(f"'{action}' is not keep, remove or merge")
    owner = {"remove": REJECT}.get(action, action)
    if action == KEEP or not was[0]:
        store.gate_set(node, owner, target if action == MERGE else "",
                       reason or "the owner's decision", BY_OWNER)
    store.gate_owner(node, owner)
    return said
