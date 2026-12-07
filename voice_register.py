"""How much feeling an episode is read with, decided by code (§792).

Every sentence of every episode was read at one neutral setting
(`tts.CHATTERBOX_GENERATION`). This is the table that lets a match report be
read with more lift than a ruling on interest rates: an episode's category
names its **register**, and the register names the voice's settings.

Three things hold, and tests pin each:

- **No model chooses it.** The category is the one the episode already has
  (`one-category`); the table below and a word list are the whole decision.
- **Grave wins, and stays.** A death, an assault or a funeral in the question,
  the title or any sentence puts the episode in today's register from that
  sentence to its end. It never climbs back: a voice that brightens again two
  sentences after a death is worse than one that never brightened.
- **Off until heard** (`VOICE_REGISTER`, empty by default). Nobody has heard an
  episode at a livelier setting; the owner picks one on /admin's "How much
  feeling" card and names it here. Off, the voice is called exactly as before.

Kept audio needs no new key: an episode's audio is voiced once, whole, and
kept whole, so a replay is the one register it was made in. The register it
was made in is logged with the episode.
"""
from __future__ import annotations

import logging
import re

from config import settings

log = logging.getLogger(__name__)

#: Today's register: the settings every episode has always had.
PLAIN = "plain"
#: More lift, for what the table says can carry it.
LIVELY = "lively"

#: **The table.** A category node (or any node above it) to a register; the
#: nearest one named wins, and a category named nowhere is `PLAIN`. Sport is
#: the whole branch. Entertainment has no branch of its own - it sits under
#: culture beside religion, history and true crime - so its nodes are named
#: one by one, and culture itself is left plain.
BRANCH_REGISTER = {
    "sports": LIVELY,
    "film": LIVELY,
    "television": LIVELY,
    "music industry": LIVELY,
    "celebrity": LIVELY,
    "video games": LIVELY,
    "performing arts": LIVELY,
}

#: Words that make any episode grave, whole words only. Deliberately broad:
#: a false match costs one episode its lift, a miss reads a death brightly.
GRAVE_WORDS = (
    "dead", "death", "deaths", "die", "dies", "died", "dying", "killed",
    "killing", "killings", "murder", "murdered", "manslaughter", "homicide",
    "shootings", "gunman", "gunned", "massacre", "suicide", "overdose", "fatal",
    "fatally", "funeral", "obituary", "mourning", "mourns",
    "grief", "grieving", "tragedy", "tragic", "victim", "victims", "cancer",
    "cardiac", "paralysed", "paralyzed", "hospitalised",
    "hospitalized", "abuse", "abused", "assault", "assaulted", "rape",
    "raped", "trafficking", "molested", "drowned", "stillborn", "miscarriage",
    "bombing", "terrorist", "genocide", "famine",
)

#: Phrases a sports or film page says every week that are not grave. Taken
#: out before the words above are looked for.
NOT_GRAVE = (
    "sudden death", "dead heat", "dead ball", "dead rubber", "dead cap",
    "dead money", "group of death", "death overs", "killed the game",
    "killed off the game", "killing it", "drop dead gorgeous", "die-hard",
    "die hard", "dead last", "walking dead", "grateful dead", "red dead",
    "evil dead", "dead & company", "dead and company", "death star",
    "death stranding", "death metal", "death cab", "suicide squad",
)

#: Left out of `GRAVE_WORDS` on purpose, because sport and film say them
#: every day: "shooting" (a shooting percentage, shooting a film - the plural
#: and "gunman" are listed instead), "memorial" (the Memorial Tournament,
#: Memorial Stadium), "terminal", "crash" (every motor race), "injury".
DELIBERATELY_ABSENT = ("shooting", "memorial", "terminal", "crash", "injury")

_GRAVE = re.compile(r"\b(?:" + "|".join(GRAVE_WORDS) + r")\b", re.IGNORECASE)
_NOT_GRAVE = re.compile("|".join(re.escape(p) for p in NOT_GRAVE), re.IGNORECASE)


def grave(text: str) -> bool:
    """Whether these words name something no voice should brighten."""
    if not text:
        return False
    return bool(_GRAVE.search(_NOT_GRAVE.sub(" ", str(text))))


def step() -> str:
    """The trial step `VOICE_REGISTER` names, or "" when it is off or names
    nothing the trial offers. An unknown name is off, and says so once."""
    import expression_trial

    named = (getattr(settings, "voice_register", "") or "").strip().lower()
    if named in ("", "0", "off", "false"):
        return ""
    if named not in {s[0] for s in expression_trial.STEPS}:
        if named not in _WARNED:
            _WARNED.add(named)
            log.warning("VOICE_REGISTER=%r is not a step the listening trial "
                        "offers; every episode keeps today's register", named)
        return ""
    return named


_WARNED: set = set()


def generation(register: str) -> dict:
    """The voice's settings for a register: `{}` for today's, which is how
    the voice is called when nothing is asked of it."""
    named = step()
    if register != LIVELY or not named:
        return {}
    import expression_trial

    return expression_trial.generation_for(named)


def of_category(node: str) -> str:
    """The register the table gives a category node: its own, else the
    nearest node above it that the table names, else today's."""
    node = (node or "").strip().lower()
    if not node:
        return PLAIN
    if node in BRANCH_REGISTER:
        return BRANCH_REGISTER[node]
    try:
        import topics

        above = topics.category_tree().ancestors(node)
    except Exception:  # noqa: BLE001 - a tree that cannot be read is plain
        log.exception("the category tree could not be read; plain register")
        return PLAIN
    for name in above:
        if name in BRANCH_REGISTER:
            return BRANCH_REGISTER[name]
    return PLAIN


def for_episode(node: str, *words: str) -> str:
    """The register an episode starts in: the table's for its category,
    unless the question, the title or the subject is grave. Today's when the
    setting is off, whatever the category."""
    if not step():
        return PLAIN
    if any(grave(w) for w in words):
        return PLAIN
    return of_category(node)


def after(register: str, text: str) -> str:
    """The register once `text` is about to be voiced: today's from the
    first grave sentence on, and never back."""
    if register == LIVELY and grave(text):
        return PLAIN
    return register


def describe() -> dict:
    """What /admin draws: whether it is on, at which settings, and the table."""
    named = step()
    return {
        "on": bool(named),
        "step": named,
        "generation": generation(LIVELY),
        "lively": sorted(n for n, r in BRANCH_REGISTER.items() if r == LIVELY),
        "grave_words": len(GRAVE_WORDS),
    }
