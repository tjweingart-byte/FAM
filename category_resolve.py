"""One resolver: text -> a node of the category tree (§826).

The handoff's audit (docs/fam-categories-handoff/, OPERATING-RULES section 4)
found six readers that each turned words into a node their own way, and the
tree full of the same subject under two names - `police investigation` beside
`police investigations`, `automotive` beside `automotive industry`, `labour`
beside `labor`. This module is the one place those names are compared.

The steps run in order and stop at the first hit:

1. **key** - the words as the tree stores them (US spelling) are a node, or a
   facet.
2. **alias** - they are another name for a node (the seed's aliases, a phrase
   the owner merged).
3. **variant** - the same words once each is made singular, US spelling,
   filler words like "industry" or "policy" dropped and the order ignored:
   `movies` = `movie`, `automotive industry` = `automotive`, `energy crude
   oil` = `crude oil energy`. Against keys and aliases alike.
4. **ambiguous** - a name that means two things (`giants`, `cardinals`,
   `jets`) is never settled silently: no node, and the readings it has.
5. **near** - only when asked: the closest node by meaning
   (`category_near`), above its threshold.
6. **none**.

Steps 1-3 are code and data (`category_normalization.json`), never a model.
**The resolver never creates a node.** It answers which step matched, so a
misfile can be traced to the rule that made it.
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Optional

log = logging.getLogger(__name__)

_HERE = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.path.join(_HERE, "category_normalization.json")

KEY, ALIAS, VARIANT, AMBIGUOUS, NEAR, NONE = (
    "key", "alias", "variant", "ambiguous", "near", "none")
STEPS = (KEY, ALIAS, VARIANT, AMBIGUOUS, NEAR, NONE)

#: Words that never decide what a name is about ("brexit and relations" is
#: `brexit relations`). Only dropped inside a variant key, never from a node.
_GLUE = frozenset({"a", "an", "and", "the", "of", "in", "on", "for", "to",
                   "with", "at", "by", "from", "about"})

#: Words that end in "s" and are not plurals. Taking the "s" off these would
#: make `news` the variant of `new` and `physics` of `physic`.
_NOT_PLURAL = frozenset({
    "news", "series", "species", "means", "physics", "economics", "politics",
    "mathematics", "athletics", "olympics", "genetics", "ethics", "aids",
    "gas", "bus", "texas", "paris", "kansas", "arkansas", "lens", "chess",
    "always", "sometimes", "christmas", "thanks", "diabetes", "measles",
    "tennis", "analysis", "crisis", "basis", "thesis", "emphasis", "us",
    "virus", "status", "campus", "bonus", "census", "focus", "corpus",
    "lexus", "atlas", "alias", "canvas", "bias", "yes", "this", "his",
    "its", "was", "has", "plus", "minus", "dallas", "vegas", "angeles",
})


@lru_cache(maxsize=1)
def rules() -> dict:
    """The matching rules as data. An unreadable file is an empty rule set:
    the resolver then compares keys and aliases exactly, as before."""
    try:
        with open(RULES_PATH, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        log.exception("category resolver: could not read %s", RULES_PATH)
        return {}


def _spelling() -> dict:
    return dict(rules().get("spelling_uk_to_us") or {})


@lru_cache(maxsize=1)
def _filler() -> frozenset:
    return frozenset(singular(w) for w in
                     rules().get("suffix_words_ignored_when_matching") or ())


def key_of(text: str) -> str:
    """The key rule (OPERATING-RULES 3.3) then US spelling: lower case,
    apostrophes dropped, every other run of non-letters one space."""
    raw = re.sub(r"['’]", "", str(text or "").lower())
    words = re.findall(r"[a-z0-9]+", raw)
    spelling = _spelling()
    return " ".join(spelling.get(w, w) for w in words)


def singular(word: str) -> str:
    """One word made singular, crudely and consistently: both sides of every
    comparison go through it, so `movies`/`movie` and `celebrities`/
    `celebrity` meet whatever the true singular is."""
    w = word
    if len(w) <= 3 or w in _NOT_PLURAL or w.endswith(("ss", "us", "is")):
        return w
    if w.endswith("ies"):
        return w[:-3] + "y"
    if w.endswith(("xes", "ches", "shes", "sses", "zes")):
        return w[:-2]
    if w.endswith("s"):
        w = w[:-1]
    if w.endswith("ie") and len(w) > 3:
        # `movie` and `movies` both land here, as do `celebrity`'s forms.
        return w[:-2] + "y"
    return w


def variant_key(text: str, loose: bool = False) -> str:
    """What two names have in common when they are the same subject: words
    singular, US spelling, glue words out, order ignored, each word once.
    "" for no words.

    `loose` also drops filler words ("industry", "policy", "news"; only
    while a word is left), so `automotive industry` meets `automotive`. A
    loose match is a strong hint, not a certainty - `local news` and
    `local business` meet there too - so the resolver takes it only when it
    names exactly one node, and the tree's health check reports it rather
    than refusing it."""
    words = [singular(w) for w in key_of(text).split() if w not in _GLUE]
    if not words:
        return ""
    bag = set(words)
    if loose:
        trimmed = bag - _filler()
        if trimmed:
            bag = trimmed
    return " ".join(sorted(bag))


@lru_cache(maxsize=1)
def _ambiguous() -> dict:
    """Names with two readings, each reading as the words that name it."""
    out: dict[str, list[str]] = {}
    data = rules()
    for name, ids in list((data.get("team_nickname_collisions") or {}).items()) + \
            list((data.get("nickname_conflicts_with_topics") or {}).items()):
        readings = []
        for node_id in ids:
            leaf = str(node_id).rsplit("/", 1)[-1]
            readings.append(leaf.replace("-", " "))
        out[key_of(name)] = readings
    return out


def never_standalone() -> frozenset:
    """Subjects covered inside a broader briefing, never offered alone
    (OPERATING-RULES 7)."""
    return frozenset(key_of(t) for t in rules().get("never_standalone_topics") or ())


@dataclass
class Resolution:
    """What a name resolved to, and by which step."""
    node: str = ""
    step: str = NONE
    readings: list = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.node)


def _facet(key: str) -> str:
    try:
        import topics
        if key in topics.FACETS:
            return key
        for facet, label in topics.TAG_LABELS.items():
            if key_of(label) == key:
                return facet
    except Exception:  # noqa: BLE001 - no facets, no facet match
        pass
    return ""


def resolve(term: str, tree=None, near: bool = False) -> Resolution:
    """The node a name means, and the step that found it. Never raises,
    never creates a node, and never calls a model."""
    try:
        if tree is None:
            import topics
            tree = topics.category_tree()
        key = key_of(term)
        if not key:
            return Resolution()
        # 1. key - the stored spelling and the US one.
        facet = _facet(key)
        if facet:
            return Resolution(facet, KEY)
        import categories
        plain = categories.normalise(term)
        for candidate in dict.fromkeys((key, plain)):
            if candidate and tree.get(candidate) is not None:
                return Resolution(candidate, KEY)
        # 2. alias.
        aliased = tree.alias_of(key) if hasattr(tree, "alias_of") else ""
        if not aliased and plain != key and hasattr(tree, "alias_of"):
            aliased = tree.alias_of(plain)
        if aliased:
            return Resolution(aliased, ALIAS)
        # 3. variant - unless the variant key itself is two subjects.
        if hasattr(tree, "variants_of"):
            found = tree.variants_of(term)
            if len(found) == 1:
                return Resolution(found[0], VARIANT)
            if len(found) > 1:
                return Resolution("", AMBIGUOUS, sorted(found))
            loose = tree.variants_of(term, loose=True)
            if len(loose) == 1:
                return Resolution(loose[0], VARIANT)
        # 4. ambiguous names are never picked silently.
        readings = _ambiguous().get(key)
        if readings:
            return Resolution("", AMBIGUOUS, list(readings))
        # 5. nearest by meaning, only when asked.
        if near:
            import category_near
            nearest = category_near.nearest(term, inline=0)
            if nearest:
                return Resolution(nearest, NEAR)
        return Resolution()
    except Exception:  # noqa: BLE001 - an unresolved name, never a failure
        log.exception("category resolver: could not resolve %r", term)
        return Resolution()


def is_variant(a: str, b: str, loose: bool = False) -> bool:
    """Whether two names are the same subject by step 3's rules."""
    ka, kb = variant_key(a, loose), variant_key(b, loose)
    return bool(ka) and ka == kb


def variant_clashes(names, loose: bool = False,
                    target=lambda name: name) -> list[tuple[str, ...]]:
    """Groups of names that are the same subject under the variant rules
    but stand for different nodes (`target` maps an alias to its node) - the
    tree-health check (OPERATING-RULES 9)."""
    groups: dict[str, set] = {}
    for name in names:
        vk = variant_key(name, loose)
        if vk:
            groups.setdefault(vk, set()).add(target(name))
    return sorted(tuple(sorted(g)) for g in groups.values() if len(g) > 1)
