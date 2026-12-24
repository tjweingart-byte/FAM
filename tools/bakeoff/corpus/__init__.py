"""The words every voice is given (the plan's section 6.4).

An episode is `{"id", "kind", "voice", "sections": [text, ...]}`; `voice` is
the part it is read in, `ellie` or `sinco`, half each. Three sources:

* `house.json`, six of FAM's own example scripts, frozen here so the test can
  start without production. Not re-read from `examples/`: that folder changes.
* `torture.json`, forty hard sentences: names, tickers, digits, money,
  percentages, dates, words spelled alike, acronyms.
* `freeze()`, real episodes from production's store, on its own shell.

Only scripts FAM wrote ahead are frozen, never one a listener asked for: a
company that has not been consented to is sent nothing of theirs
(`app-review-safety`). So the plan's Go Deeper answers come from the house's.
"""
from __future__ import annotations

import json
import re
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).parent
PARTS = ("ellie", "sinco")
#: The plan's mix; its four answers are the house's own.
WANTED = {"markets": 10, "sports": 8, "headlines": 8}
FACETS = {"business": "markets", "money": "markets", "sports": "sports",
          "world": "headlines", "health": "headlines", "science": "headlines",
          "tech": "headlines", "culture": "headlines"}


def house() -> list:
    return json.loads((HERE / "house.json").read_text(encoding="utf-8"))


def torture() -> list:
    """The forty sentences as items, read by both parts turn about."""
    rows = json.loads((HERE / "torture.json").read_text(encoding="utf-8"))
    return [{"id": f"t{n:02}-{r['kind']}", "kind": r["kind"], "voice": PARTS[n % 2],
             "sections": [r["text"]], "torture": True} for n, r in enumerate(rows)]


def load(path=None) -> list:
    """The frozen episodes and the forty sentences."""
    return (json.loads(Path(path).read_text(encoding="utf-8")) if path else house()) + torture()


@contextmanager
def switched(**flags):
    """FAM's settings changed inside this process and put back. Never the
    environment: nothing the server reads is touched."""
    import sys

    # Every module keeps the settings it imported. One missed here would be an
    # arm that says it has the packets on and does not. By name: once `config`
    # has been reloaded, the settings held from before are of another class
    # with the same one, and were passed over (CI, §992).
    held = {id(s): s for m in list(sys.modules.values())
            if (type(s := getattr(m, "settings", None)).__module__, type(s).__name__)
            == ("config", "Settings")}.values()
    before = [(s, k, getattr(s, k)) for s in held for k in flags]
    try:
        for s, k, _ in before:
            object.__setattr__(s, k, flags[k])
        yield
    finally:
        for s, k, v in before:
            object.__setattr__(s, k, v)


class NotSpeakable(ValueError):
    """A figure or symbol survived; sending it would test the wrong thing."""


def spoken(item: dict) -> str:
    """The one text every hosted voice is sent: figures as words, a script's
    own labels dropped, a blank line between sections. Without Chatterbox's
    respellings, which are written for that model and break a name another says
    correctly. Raises if a digit or symbol is left."""
    from script_generator import split_sentences
    from spoken_text import SPELLED_AS_SOUNDED, speakable, without_label

    out = []
    with switched(speakable_text=True):
        for section in item["sections"]:
            said = [without_label(s) for s in split_sentences(section)]
            out.append(" ".join(speakable(s) for s in said if s))
    text = "\n\n".join(s for s in out if s)
    for name, sounded in SPELLED_AS_SOUNDED.items():     # "Envidia" is one of them
        text = re.sub(rf"\b{sounded}\b", name.capitalize(), text)
    left = re.findall(r"\S*[\d$%&@#°€£¢]\S*", text)
    if left or not text:
        raise NotSpeakable(f"{item['id']}: not in words: {left[:5]}")
    return text


def freeze(store, wanted: dict = WANTED) -> list:
    """Real episodes FAM wrote ahead, newest first, a part turn about. A kind
    with too few is left short, and `run.py` says so."""
    import topics
    import voice_ahead

    left, out, seen = dict(wanted), [], set()
    for row in voice_ahead.candidates(store, 3000):
        node = row.get("category_node") or row.get("category") or ""
        kind = FACETS.get(str(topics.facet_of(node) or "").lower(), "")
        title = row.get("title") or row.get("query") or ""
        if not left.get(kind) or row.get("author") or title in seen:
            continue
        sentences = store.script(row["key"])
        if not 90 <= sum(len(s.split()) for s in sentences) <= 420:
            continue
        opens = set(store.sections(row["key"])) | {0}
        sections: list = []
        for n, sentence in enumerate(sentences):
            sections += [sentence] if n in opens else []
            if n not in opens:
                sections[-1] += " " + sentence
        item = {"id": f"{kind}-{wanted[kind] - left[kind]:02}", "kind": kind,
                "title": title, "voice": PARTS[len(out) % 2],
                "sections": [str(s) for s in sections]}
        try:
            spoken(item)
        except NotSpeakable:
            continue
        seen.add(title)
        left[kind] -= 1
        out.append(item)
    return out + [e for e in house() if e["kind"] == "answers"]
