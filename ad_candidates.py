"""The clips the ad agent chooses from: intake, exclusions, numbers (§1006).

The Scout's half that needs no platform's API: a person looks through
Instagram's and Facebook's own trend screens and pastes what they find on
`/admin/ads`. Why a person: those screens have no API, and FAM signs in to no
platform and scrapes none ([community-outreach]). Nothing here fetches a link,
downloads a clip or calls a model.

**A person watches a clip before anything scores it.** The exclusion list -
deaths and disasters, politics, medical claims, children as the subject,
injuries, anything sexual, mocking a private person - is applied before the
Judge ever sees a clip (rule:ad-agent). Code cannot see a video, so the person
who pasted it says which of the seven it is, or that it is none. Until they
have, it is held. Words in the caption that suggest one hold it too, for a
second look: they never clear a clip, only stop one.
"""
from __future__ import annotations

import datetime
import math
import re
import time
from typing import Iterable, Optional
from urllib.parse import parse_qs, urlsplit

import communities
import config

ATTENTION, PROBLEM = "attention", "problem"
KINDS = (ATTENTION, PROBLEM)

READY, HELD, EXCLUDED, RETIRED = "ready", "held", "excluded", "retired"

#: The exclusion list, whole, from the plan. Why each clip is dropped before
#: scoring rather than marked down: a high score must never buy one back.
EXCLUSIONS = {
    "death": "News of a death or a disaster",
    "politics": "Politics",
    "medical": "A medical claim",
    "children": "Children are the subject",
    "injury": "Somebody is hurt",
    "sexual": "Anything sexual",
    "mocking": "Its appeal is mocking a private person",
}

#: Words that hold a clip for a second look, by the exclusion they suggest.
#: Whole words. A hint for a person, never a verdict: "injured" in a caption
#: may be a joke, and most clips on the list say nothing at all.
WORDS = {
    "death": "dead died dies death deaths killed fatal funeral rip earthquake "
             "hurricane wildfire tornado flood tsunami shooting plane-crash",
    "politics": "election president senator congress democrat democrats republican "
                "republicans trump biden parliament protest vote voters",
    "medical": "cure cures cured cancer diagnosis diabetes vaccine symptoms "
               "medication treatment therapy ozempic detoxes",
    "children": "kid kids child children toddler toddlers baby babies student "
                "students schoolboy schoolgirl daughter son",
    "injury": "injured injury injuries hurt broken-leg broken-arm concussion "
              "hospital ambulance stitches",
    "sexual": "sexy nude nudes nsfw onlyfans porn",
}
_WORDS = {key: re.compile(r"(?<![\w-])(?:" + "|".join(
    re.escape(w).replace(r"\-", r"[\s-]") for w in words.split()) + r")(?![\w-])", re.I)
    for key, words in WORDS.items()}

MAX_CAPTION, MAX_HAPPENS = 2200, 400


class NotAClip(ValueError):
    """What was pasted cannot be used, in words for the page."""


# --------------------------------------------------------------------------
# A link


_INSTAGRAM = re.compile(r"^/(?:[\w.]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]{5,40})/?$")
_FACEBOOK = re.compile(r"^/(?:reel|share/r|share/v|[\w.-]+/videos(?:/[\w.%-]+)?)/([A-Za-z0-9_-]{5,40})/?$")


def link_of(text: str) -> tuple[str, str, str]:
    """`(id, platform, link)` of one public reel, without its tracking."""
    raw = (text or "").strip()
    if raw and "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
    except ValueError:
        host = ""
    for prefix in ("www.", "m.", "web."):
        host = host.removeprefix(prefix)
    if host == "instagram.com":
        found = _INSTAGRAM.match(parts.path)
        if found:
            code = found.group(1)
            return f"ig:{code}", "instagram", f"https://www.instagram.com/reel/{code}/"
    if host == "facebook.com":
        found = _FACEBOOK.match(parts.path)
        if found:
            return (f"fb:{found.group(1)}", "facebook",
                    f"https://www.facebook.com{parts.path.rstrip('/')}")
        watch = parse_qs(parts.query).get("v", [""])[0]
        if parts.path.rstrip("/") == "/watch" and re.fullmatch(r"\d{5,25}", watch):
            return f"fb:{watch}", "facebook", f"https://www.facebook.com/watch/?v={watch}"
    raise NotAClip("That is not a link to one Instagram or Facebook reel.")


def number(text) -> Optional[int]:
    """"2.4M", "12.5K", "2,300" or 2300 as a count; None when it is not one."""
    if text is None or isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        return int(text) if math.isfinite(text) and text >= 0 else None
    found = re.fullmatch(r"\s*(\d[\d,]*(?:\.\d+)?)\s*([kKmMbB])?\s*", str(text))
    if not found:
        return None
    scale = {"": 1, "k": 1_000, "m": 1_000_000, "b": 1_000_000_000}
    return int(round(float(found.group(1).replace(",", "")) * scale[(found.group(2) or "").lower()]))


_MONTHS = {m: i for i, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


def posted_of(text: str) -> str:
    """When it was posted, as `YYYY-MM-DD` or `YYYY-MM`; "" when unknown."""
    text = (text or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        try:
            return datetime.date.fromisoformat(text).isoformat()
        except ValueError:
            return ""
    found = re.fullmatch(r"(\d{4})-(\d{2})", text)
    if found:
        return text if 1 <= int(found.group(2)) <= 12 else ""
    found = re.fullmatch(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{4})", text)
    if found and found.group(1).lower() in _MONTHS:
        return f"{found.group(2)}-{_MONTHS[found.group(1).lower()]:02d}"
    return ""


def age_days(clip: dict, now: float) -> Optional[int]:
    """Days since it was posted (a month alone counts from its middle)."""
    posted = clip.get("posted") or ""
    if not posted:
        return None
    day = datetime.date.fromisoformat(posted if len(posted) == 10 else posted + "-15")
    today = datetime.datetime.fromtimestamp(now, datetime.timezone.utc).date()
    return max(0, (today - day).days)


# --------------------------------------------------------------------------
# The gate before scoring


def suggests(clip: dict) -> list[str]:
    """The exclusions its words suggest, less those a person looked at and
    cleared."""
    text = f"{clip.get('caption') or ''} {clip.get('happens') or ''}"
    cleared = set(clip.get("words_cleared") or ())
    return [key for key, words in _WORDS.items() if key not in cleared and words.search(text)]


def state_of(clip: dict) -> tuple[str, str]:
    """`(state, why)`. Only `READY` may be filtered or scored, and only a
    person's look makes a clip ready."""
    if clip.get("retired_at"):
        return RETIRED, "Put away by the team."
    if clip.get("exclusions"):
        return EXCLUDED, "; ".join(EXCLUSIONS.get(k, k) for k in clip["exclusions"]) + "."
    if not clip.get("checked_at"):
        return HELD, "Nobody has checked it against the exclusion list."
    if not (clip.get("caption") or "").strip():
        return HELD, "It has no caption yet; the Judge reads nothing else about it."
    hints = suggests(clip)
    if hints:
        return HELD, ("Its words suggest: " + "; ".join(EXCLUSIONS[k].lower() for k in hints)
                      + ". Watch it again, then clear or exclude it.")
    return READY, ""


# --------------------------------------------------------------------------
# Intake


def _text(value, limit: int) -> str:
    """A person's paste, kept without a phone number or an email address."""
    return communities.scrub(str(value or "").strip())[:limit]


def _handle(value: str) -> str:
    found = re.fullmatch(r"@?([\w.]{1,30})", (value or "").strip())
    return found.group(1) if found else ""


def ticks(values: Iterable[str]) -> list[str]:
    values = list(dict.fromkeys(values or ()))
    unknown = [v for v in values if v not in EXCLUSIONS]
    if unknown:
        raise NotAClip(f"Unknown exclusion: {unknown[0]}.")
    return values


def add(held, *, url: str, kind: str, problem: str = "", handle: str = "", caption: str = "",
        happens: str = "", likes=None, comments=None, shares=None, posted: str = "",
        recreate_only: bool = False, watched: bool = False,
        exclusions: Iterable[str] = (), who: str = "", now: float = 0.0) -> dict:
    """Keep one pasted clip, or a second look at one already kept: its new
    numbers become a new reading. What was said about an exclusion stands -
    pasting a clip again never clears it."""
    now = now or time.time()
    clip_id, platform, link = link_of(url)
    if kind not in KINDS:
        raise NotAClip("Say whether it is an attention clip or a problem clip.")
    if kind == PROBLEM and problem not in {p["id"] for p in held.problems()}:
        raise NotAClip("Say which problem it is about.")
    marked = ticks(exclusions)
    counts = {}
    for name, value in (("likes", likes), ("comments", comments), ("shares", shares)):
        counts[name] = number(value)
        if counts[name] is None and str(value if value is not None else "").strip():
            raise NotAClip(f"{str(value)[:20]!r} is not a number of {name}. "
                           "Write 2300, 2,300, 12.5K or 2.4M, or leave it empty.")
    when = posted_of(posted)
    if posted and not when:
        raise NotAClip("Write the posted date as 2026-12-30, or 2026-12 for the month.")
    before = held.clip(clip_id)
    clip = dict(before or {"id": clip_id, "added_by": who, "added_at": now,
                           "exclusions": [], "words_cleared": []})
    said = clip.get("caption", ""), clip.get("happens", "")
    clip.update(platform=platform, url=link, kind=kind,
                problem=problem if kind == PROBLEM else "",
                handle=_handle(handle) or clip.get("handle", ""),
                caption=_text(caption, MAX_CAPTION) or clip.get("caption", ""),
                happens=_text(happens, MAX_HAPPENS) or clip.get("happens", ""),
                posted=when or clip.get("posted", ""),
                recreate_only=bool(recreate_only or clip.get("recreate_only")),
                exclusions=sorted(set(clip["exclusions"]) | set(marked)))
    if before and said != (clip["caption"], clip["happens"]):
        # Somebody cleared the old words, not these.
        clip["words_cleared"] = []
    if (watched or marked) and not clip.get("checked_at"):
        clip.update(checked_by=who, checked_at=now)
    held.put_clip(clip, now)
    if any(v is not None for v in counts.values()):
        held.add_reading(clip_id, now, counts["likes"], counts["comments"], counts["shares"])
    return held.clip(clip_id)


def check(held, clip_id: str, exclusions: Iterable[str], who: str, now: float = 0.0,
          caption: str = "") -> Optional[dict]:
    """A person watched it: the exclusions it is, or none. Their look also
    settles the words its caption suggested."""
    clip = held.clip(clip_id)
    if clip is None:
        return None
    now = now or time.time()
    clip["exclusions"] = ticks(exclusions)
    if caption.strip():
        clip["caption"] = _text(caption, MAX_CAPTION)
    clip["words_cleared"] = []
    clip["words_cleared"] = suggests(clip)
    clip.update(checked_by=who, checked_at=now)
    held.put_clip(clip, now)
    return held.clip(clip_id)


def retire(held, clip_id: str, away: bool, now: float = 0.0) -> Optional[dict]:
    """Put a clip away - used, or not wanted - so no later run offers it."""
    clip = held.clip(clip_id)
    if clip is None:
        return None
    now = now or time.time()
    clip["retired_at"] = now if away else 0.0
    held.put_clip(clip, now)
    return held.clip(clip_id)


def add_problem(held, name: str, now: float = 0.0) -> list[dict]:
    name = " ".join((name or "").split())[:60]
    pid = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not pid:
        raise NotAClip("Name the problem.")
    held.add_problem(pid, name, now or time.time())
    return held.problems()


def table(held, text: str, who: str, now: float = 0.0) -> dict:
    """A pasted table of clips (Link, Creator, Likes / shares, Posted, Fits),
    as a pilot writes one: Markdown, or cells apart by tabs. Every row is
    held, because a table says nothing about who watched what."""
    added, refused = [], []
    names = {p["name"].lower(): p["id"] for p in held.problems()}
    for line in (text or "").splitlines():
        cells = [c.strip() for c in (line.strip().strip("|").split("|") if "|" in line
                                     else line.split("\t"))]
        if len(cells) < 2 or "." not in cells[0] or "/" not in cells[0]:
            continue                                   # a heading or a rule
        cells += [""] * (5 - len(cells))
        likes, _, shares = cells[2].partition("/")
        fits = cells[4].lower()
        problem = next((pid for name, pid in names.items() if name in fits), "")
        try:
            clip = add(held, url=cells[0], kind=PROBLEM if fits.startswith("problem") else ATTENTION,
                       problem=problem, handle=cells[1], likes=number(likes),
                       shares=number(shares), posted=posted_of(cells[3]),
                       recreate_only="recreate only" in fits, who=who, now=now)
            added.append(clip["id"])
        except NotAClip as exc:
            refused.append(f"{cells[0][:80]}: {exc}")
    return {"added": added, "refused": refused}


# --------------------------------------------------------------------------
# The numbers


def latest(clip: dict) -> dict:
    """Its newest number of each kind; None where nobody recorded one."""
    out = {"likes": None, "comments": None, "shares": None}
    for reading in clip.get("readings") or ():
        for name in out:
            if reading.get(name) is not None:
                out[name] = reading[name]
    return out


def growth(clip: dict) -> Optional[tuple[int, float]]:
    """`(percent, days)` its likes grew between the first and the last
    reading that hold them, or None with fewer than two half a day apart."""
    seen = [r for r in clip.get("readings") or () if r.get("likes") is not None]
    if len(seen) < 2 or not seen[0]["likes"]:
        return None
    days = (seen[-1]["at"] - seen[0]["at"]) / 86400
    if days < 0.5:
        return None
    return round(100 * (seen[-1]["likes"] - seen[0]["likes"]) / seen[0]["likes"]), round(days, 1)


def pull(clip: dict, now: float) -> float:
    """0-1 from numbers alone: what orders the cap, breaks the Judge's ties,
    and ranks when there is no Judge. Shares count most, because an ad has to
    be passed on; both on a log scale, so one giant does not flatten the
    rest; and a clip loses half its freshness every 30 days."""
    n = latest(clip)
    shares = min(1.0, math.log10((n["shares"] or 0) + 1) / 6)
    likes = min(1.0, math.log10((n["likes"] or 0) + 1) / 7)
    days = age_days(clip, now)
    fresh = 0.5 ** (days / 30) if days is not None else 0.0
    return round(0.5 * shares + 0.3 * likes + 0.2 * fresh, 4)


def too_small(clip: dict) -> str:
    """Why its numbers are not enough, or ""."""
    s, n = config.settings, latest(clip)
    if n["likes"] is None and n["shares"] is None:
        return "No likes or shares were recorded."
    if (n["likes"] or 0) >= s.ad_min_likes or (n["shares"] or 0) >= s.ad_min_shares:
        return ""
    return f"Under {s.ad_min_likes:,} likes and under {s.ad_min_shares:,} shares."


def choose(clips: list[dict], now: float) -> tuple[list[dict], dict[str, str]]:
    """`(clips for the Judge, why each other one is not)`: ready clips only,
    past the numbers, at most `AD_JUDGE_LIMIT`. Why a filter and a cap before
    any model: most search results are small, and the call's cost is set by
    how many clips are in it. A third of the places are kept for problem
    clips, which are smaller than viral ones and would all be crowded out."""
    good, dropped = [], {}
    for clip in clips:
        state, why = state_of(clip)
        if state == RETIRED:
            continue
        why = why if state != READY else too_small(clip)
        if why:
            dropped[clip["id"]] = why
        else:
            good.append(clip)
    good.sort(key=lambda c: (-pull(c, now), c["id"]))
    limit = max(1, int(config.settings.ad_judge_limit))
    problems = [c for c in good if c["kind"] == PROBLEM]
    first = problems[:max(1, limit // 3)]
    kept = {c["id"] for c in first}
    for clip in good:
        if len(kept) >= limit:
            break
        kept.add(clip["id"])
    for clip in good:
        if clip["id"] not in kept:
            dropped[clip["id"]] = f"Past the {limit} clips one run scores."
    return [c for c in good if c["id"] in kept], dropped
