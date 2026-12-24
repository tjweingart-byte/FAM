"""The pages people listen on, and the short code that brings an answer back.

* `named()`: clips with their voices written beside them - choosing each
  provider's two voices, and Stage 1 (Brady, Ian and TJ, not blind).
* `blind()`: Stage 2. Six pairs of whole episodes a listener, every pairing of
  four voices once, order and sides shuffled.

A blind page holds clip numbers and nothing else: which voice a number is
stays in `key.json` beside it, which is never sent out. There is no server and
no name asked for. The page ends on a code of about eighty characters, longer
with comments, that a listener texts back; `report.py` reads a file of them.
"""
from __future__ import annotations

import base64
import binascii
import json
import random
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).parent
AGES = ("Under 28", "28 to 44", "45 to 75", "Over 75")
SEATS = 24                           # four rounds of the six-seat design
PAIRS = 6


def _write(folder: Path, template: str, data: dict, one_file: bool) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    if one_file:
        def inline(clip):
            path = folder / clip["src"]
            return {**clip, "src": "data:audio/mpeg;base64," + base64.b64encode(path.read_bytes()).decode()}
        data = json.loads(json.dumps(data), object_hook=lambda d: inline(d) if "src" in d else d)
    page = (HERE / template).read_text(encoding="utf-8")
    # `<` escaped so nothing in a title can close the script.
    blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    out = folder / "index.html"
    out.write_text(page.replace("/*DATA*/null", blob), encoding="utf-8")
    return out


def named(folder: Path, title: str, intro: str, groups: list, one_file: bool = False) -> Path:
    """`groups`: [{"title", "clips": [{"label", "src"}]}], src beside the page."""
    return _write(folder, "named.html", {"title": title, "intro": intro, "groups": groups}, one_file)


def schedule(arms: list, episodes: list, clips: dict, seed: int) -> list:
    """What each seat hears: `[[left, right] x 6]`, by clip number.

    Seat s hears pairing p on episode (p + s) mod 6, so each listener gets six
    different episodes and all six pairings, and over six seats every pairing
    is heard on every episode. Sides turn about, so neither voice of a pairing
    is mostly on the left."""
    pairings = list(combinations(arms, 2))
    if len(arms) != 4 or len(episodes) != PAIRS:
        raise ValueError("a blind test is four voices and six episodes")
    rng, seats = random.Random(seed), []
    for s in range(SEATS):
        mine = []
        for p, (a, b) in enumerate(pairings):
            episode = episodes[(p + s) % PAIRS]
            pair = [clips[a, episode], clips[b, episode]]
            mine.append(pair[::-1] if (s // PAIRS + s + p) % 2 else pair)
        rng.shuffle(mine)
        seats.append(mine)
    return seats


def blind(folder: Path, arms: list, episodes: list, made, seed: int = 0,
          one_file: bool = False) -> Path:
    """`made(arm, episode, path)` writes a levelled clip. The key goes beside
    the folder, not in it."""
    rng = random.Random(seed or random.SystemRandom().randrange(1, 2 ** 31))
    wanted = [(a, e) for e in episodes for a in arms]
    numbers = list(range(len(wanted)))
    rng.shuffle(numbers)
    clips = dict(zip(wanted, numbers))
    for (arm, episode), n in clips.items():
        made(arm, episode, folder / "clips" / f"{n:02}.mp3")
    test = f"{rng.randrange(36 ** 4):x}"
    seats = schedule(arms, episodes, clips, rng.randrange(2 ** 31))
    page = _write(folder, "blind.html", {
        "test": test, "ages": AGES, "seats": seats,
        "clips": [{"src": f"clips/{n:02}.mp3"} for n in range(len(wanted))]}, one_file)
    key = {"test": test, "arms": arms, "clips": {str(n): [a, e] for (a, e), n in clips.items()}}
    (folder.parent / f"{folder.name}-key.json").write_text(json.dumps(key, indent=1))
    return page


# --- the code a listener sends back -------------------------------------------
# FAM1.<test>.<seat>.<age>.<LLRRwlr x 6>.<comments>.<check>
# LL, RR: clip numbers; w: a (the first) or b; l, r: 1-5.

class BadCode(ValueError):
    pass


def checksum(body: str) -> str:
    return f"{binascii.crc_hqx(body.encode(), 0):04x}"


def read_code(code: str) -> dict:
    parts = "".join(code.split()).split(".")
    if len(parts) != 7 or parts[0] != "FAM1":
        raise BadCode("not a listening code, or part of it is missing")
    if checksum(".".join(parts[:-1])) != parts[-1].lower():
        raise BadCode("the code was changed or cut short on the way")
    _, test, seat, age, votes, notes, _ = parts
    rows = [votes[n:n + 7] for n in range(0, len(votes), 7)]
    if len(rows) != PAIRS or any(len(r) != 7 or r[4] not in "ab" or not r[5:].isdigit()
                                 or not r[:4].isdigit() for r in rows):
        raise BadCode("the votes in it cannot be read")
    said = json.loads(base64.urlsafe_b64decode(notes + "=" * (-len(notes) % 4))) if notes else [""] * PAIRS
    return {"test": test, "seat": int(seat), "age": AGES[int(age)], "votes": [
        {"left": int(r[:2]), "right": int(r[2:4]), "won": int(r[:2] if r[4] == "a" else r[2:4]),
         "scores": [int(r[5]), int(r[6])], "said": str(c)[:500]} for r, c in zip(rows, said)]}


def read_codes(text: str, key: dict) -> tuple:
    """(listeners, problems). The same code pasted twice counts once."""
    listeners, problems, seen = [], [], set()
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        at = line.find("FAM1.")
        code = line[at:].split()[0] if at >= 0 else line
        if code in seen:
            continue
        try:
            row = read_code(code)
            if row["test"] != key["test"]:
                raise BadCode("from another test")
            for v in row["votes"]:
                (a, e), (b, f) = key["clips"][str(v["left"])], key["clips"][str(v["right"])]
                if e != f or a == b:
                    raise BadCode("a pair in it was never offered")
                v.update(arms=[a, b], episode=e, winner=key["clips"][str(v["won"])][0])
        except (BadCode, KeyError, ValueError, IndexError) as exc:
            problems.append(f"line {n}: {exc}")
            continue
        seen.add(code)
        listeners.append(row)
    return listeners, problems
