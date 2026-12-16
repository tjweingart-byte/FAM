"""Company logos for the topic picker (COMPANY_LOGOS.md, PROBLEMS.md §927).

The owner, 2026-12-16: company logos in the picker only, never on episode
pictures; Wikimedia Commons through Wikidata, not a paid logo API.

What this module keeps, and how, is `episode_logos`' rules for team badges:

* **Which company is which is decided by a person, once.** The committed
  table `data/company_qids.csv` (drafted by `tools/company_qids.py`) names
  each company's Wikidata item. Nothing here searches for one: a company
  with no id in the table has no logo.
* **The file is Commons'.** Wikidata's logo statement (P154) names a Commons
  file; Commons renders it as a 512 px PNG (`Special:FilePath`), so an SVG
  is never rasterised here. Never hotlinked: the bytes are stored, in the
  same `LogoStore` as the teams' badges under the group `companies`.
* **Every file waits for a person.** A new file is `pending` on
  /admin/episode-logos (its Companies group), and only `live` is read. The
  row shows the Wikidata label and the file's licence, so the approver sees
  which company and what licence they are approving. A changed logo waits
  beside the live one; `blocked` is a takedown.
* **Weekly, counted, polite.** One Wikidata request per 10 ids (a whole item
  can be a megabyte), one Commons
  request per 50 files for their licences, a download only when the file
  changed. Every request goes through `wikimedia._send` (counted in
  `provider_usage`, a User-Agent with a contact, a 429 honoured).
* **Production only.** Staging forces `WIKIPEDIA=0` (`spend_guard`), and
  this module does nothing then, nor with `EPISODE_LOGOS=0`.
* **The picker only.** `dress_follow_tree` gives a company entry its logo
  in the follow tree; `episode_logos.for_episode` never reads this group.
"""
from __future__ import annotations

import asyncio
import csv
import json
import logging
import time
from pathlib import Path
from typing import Optional
from urllib.parse import quote

log = logging.getLogger("company_logos")

#: The store's group for companies, beside the leagues and `leagues` (marks).
GROUP = "companies"
TABLE = Path(__file__).resolve().parent / "data" / "company_qids.csv"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
FILE_PATH = "https://commons.wikimedia.org/wiki/Special:FilePath/"
#: The width Commons renders a logo at: the teams' badges are 512 px too.
WIDTH = 512
#: A table row read: anything but these has an id a person can approve.
UNREAD = frozenset({"none", "check", ""})
#: Ids per `wbgetentities` call: a company's whole item (every statement)
#: can be a megabyte, so fewer than Wikidata's 50 a call.
IDS_PER_CALL = 10
#: Seconds one background request may take: no listener waits on it.
TIMEOUT_SECONDS = 30.0
REFRESH_DAYS = 7
CHECK_SECONDS = 6 * 3600.0
FIRST_SECONDS = 240.0
NO_LOGO = "Wikidata names no logo for it (P154)"

_TABLE: dict = {}
#: Whether `_TABLE` holds the committed file's reading (an empty one too).
_READ = [False]


def table(path: Optional[Path] = None) -> dict:
    """`{key: row}` from the committed table: companies with an id. A key
    is `subject_icons.norm` of the picker's label."""
    path = path or TABLE
    if path == TABLE and _READ[0]:
        return _TABLE
    out = {}
    try:
        with open(path, encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                qid = (row.get("qid") or "").strip()
                if qid and (row.get("status") or "").strip() not in UNREAD:
                    out[row["key"]] = row
    except FileNotFoundError:
        out = {}
    if path == TABLE:
        _TABLE.clear()
        _TABLE.update(out)
        _READ[0] = True
    return out


def configured() -> tuple:
    """(ok, why): whether a company refresh may run here."""
    import episode_logos
    import spend_guard
    import wikimedia

    if not episode_logos.enabled():
        return False, "EPISODE_LOGOS=0"
    if spend_guard.enabled():
        return False, "staging spends nothing and fetches nothing"
    if not wikimedia.enabled():
        return False, "WIKIPEDIA=0"
    if not table():
        return False, "no company ids in data/company_qids.csv"
    return True, ""


def logo_file(entity: dict) -> str:
    """P154's Commons file: a preferred statement first, else the last one
    with no end date (Wikidata lists a rebrand after the old mark), else ""."""
    claims = [c for c in ((entity.get("claims") or {}).get("P154") or ())
              if c.get("rank") != "deprecated"]
    current = [c for c in claims if not (c.get("qualifiers") or {}).get("P582")]
    preferred = [c for c in current if c.get("rank") == "preferred"]
    for c in preferred or list(reversed(current)):
        value = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def file_url(name: str) -> str:
    return f"{FILE_PATH}{quote(name.replace(' ', '_'))}?width={WIDTH}"


def _entities(qids: list) -> dict:
    import wikimedia

    out: dict = {}
    for at in range(0, len(qids), IDS_PER_CALL):
        status, got = wikimedia._send(  # noqa: SLF001 - its counted request
            "GET", wikimedia.WIKIDATA_API, timeout=TIMEOUT_SECONDS, params={
                "action": "wbgetentities", "format": "json",
                "ids": "|".join(qids[at:at + IDS_PER_CALL]),
                "props": "claims|labels", "languages": "en"})
        if status != 200 or not isinstance(got, dict):
            raise wikimedia.WikimediaError(f"wikidata answered HTTP {status}")
        out.update(got.get("entities") or {})
    return out


def _licences(files: list) -> dict:
    """`{file: licence}` from Commons' own page for each file: the short
    name its licence template gives ("Public domain", "CC BY-SA 4.0"),
    "" when Commons says nothing."""
    import wikimedia

    out: dict = {}
    for at in range(0, len(files), wikimedia.MAX_IDS):
        status, got = wikimedia._send(  # noqa: SLF001
            "GET", COMMONS_API, timeout=TIMEOUT_SECONDS, params={
            "action": "query", "format": "json", "prop": "imageinfo",
            "iiprop": "extmetadata", "iiextmetadatafilter": "LicenseShortName",
            "titles": "|".join("File:" + f for f in files[at:at + wikimedia.MAX_IDS])})
        if status != 200 or not isinstance(got, dict):
            continue
        query = got.get("query") or {}
        # Commons normalises "File:a_b.svg" to "File:A b.svg"; read both ways.
        back = {n.get("to"): n.get("from") for n in query.get("normalized") or ()}
        for page in (query.get("pages") or {}).values():
            title = page.get("title") or ""
            meta = ((page.get("imageinfo") or [{}])[0].get("extmetadata") or {})
            licence = ((meta.get("LicenseShortName") or {}).get("value") or "").strip()
            for name in (title, back.get(title) or ""):
                if name.startswith("File:"):
                    out[name[5:]] = licence
    return out


async def refresh(held=None, pause: float = 1.0) -> dict:
    """Read every company's logo statement and store a file that changed.
    Returns a summary; never raises."""
    import episode_logos

    ok, why = configured()
    if not ok:
        return {"ran": False, "why": why}
    held = held or episode_logos.store()
    rows = table()
    tally = {"teams": 0, "stored": 0, "unchanged": 0, "unusable": 0,
             episode_logos.STATUS_MISSING: 0}
    summary = {"ran": True, "leagues": {GROUP: tally}, "errors": [],
               GROUP: True}
    try:
        entities = await asyncio.to_thread(
            _entities, sorted({r["qid"] for r in rows.values()}))
    except Exception as exc:  # noqa: BLE001 - nothing read, nothing changed
        # Recorded for /admin, but not as the week's run: tried again in
        # `CHECK_SECONDS`, not in a week.
        summary["errors"].append(f"wikidata: {exc}")
        summary["failed"] = True
        held.remember_run(summary)
        return summary
    files = {key: logo_file(entities.get(row["qid"]) or {}) for key, row in rows.items()}
    try:
        licences = await asyncio.to_thread(_licences, sorted({f for f in files.values() if f}))
    except Exception as exc:  # noqa: BLE001 - shown as unknown, never guessed
        summary["errors"].append(f"commons: {exc}")
        licences = {}
    for key, row in sorted(rows.items()):
        tally["teams"] += 1
        name = row.get("name") or row.get("label") or key
        entity = entities.get(row["qid"]) or {}
        label = ((entity.get("labels") or {}).get("en") or {}).get("value", "")
        found = files[key]
        licence = licences.get(found, "") or "licence not read"
        their = {"idTeam": row["qid"],
                 "strTeam": f"{label or row['qid']} · {licence}" if found else label}
        current = held.get(GROUP, key)
        if current and current.status == episode_logos.STATUS_BLOCKED:
            tally["unchanged"] += 1
            continue
        if not found:
            held.note_unusable(GROUP, key, name, their, "", NO_LOGO)
            tally[episode_logos.STATUS_MISSING] += 1
            continue
        url = file_url(found)
        if current and current.has_image and (
                url in (current.source_url, current.pending_source)):
            tally["unchanged"] += 1
            continue
        try:
            data = await _download(url)
        except Exception as exc:  # noqa: BLE001 - one company costs one company
            summary["errors"].append(f"{key}: {type(exc).__name__}")
            continue
        mime, bad = episode_logos.check_image(data)
        if bad:
            held.note_unusable(GROUP, key, name, their, url, bad)
            tally["unusable"] += 1
        else:
            held.put_file(GROUP, key, name, their, url, data, mime)
            tally["stored"] += 1
        await asyncio.sleep(pause)
    summary["errors"] = summary["errors"][:20]
    held.remember_run(summary)
    held.reload()
    return summary


async def _download(url: str) -> bytes:
    """Commons' rendering of one file, through the counted request."""
    import httpx

    import places
    import provider_usage

    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        try:
            reply = await client.get(url, headers={"User-Agent": places.user_agent()
                                                   + " (company logos)"})
        except Exception as exc:
            provider_usage.record("wikidata", ok=False, detail="logo",
                                  why=type(exc).__name__)
            raise
    provider_usage.record("wikidata", ok=reply.is_success, detail="logo",
                          why=f"HTTP {reply.status_code}")
    reply.raise_for_status()
    return reply.content


def last_run(held) -> Optional[dict]:
    for at, result in held._conn().execute(  # noqa: SLF001
            "SELECT at, result FROM runs ORDER BY at DESC LIMIT 50").fetchall():
        try:
            done = json.loads(result)
        except ValueError:
            continue
        if done.get(GROUP) and not done.get("failed"):
            return dict(done, at=float(at))
    return None


def due(held, now: Optional[float] = None) -> bool:
    last = last_run(held)
    now = time.time() if now is None else now
    return not last or now - float(last.get("at") or 0) >= REFRESH_DAYS * 86400


async def run_forever(first: float = FIRST_SECONDS, every: float = CHECK_SECONDS) -> None:
    """The background job: a refresh whenever the last is a week old."""
    import episode_logos

    await asyncio.sleep(first)
    while True:
        try:
            if configured()[0]:
                held = await asyncio.to_thread(episode_logos.store)
                if due(held):
                    result = await refresh(held)
                    log.info("company logos: refreshed %s", json.dumps(result)[:400])
        except Exception:  # noqa: BLE001 - the loop outlives one bad run
            log.exception("company logos: refresh failed")
        await asyncio.sleep(every)


# ------------------------------------------------------------ the picker --

def for_company(label: str, heading: str) -> str:
    """The logo address of the company a picker label names under its
    heading, or "". The heading must be the table's: a "Target" under any
    other heading is not Target Corporation."""
    import episode_logos
    import subject_icons

    key = subject_icons.norm(label or "")
    row = table().get(key)
    if not row or subject_icons.norm(row.get("heading") or "") != subject_icons.norm(heading or ""):
        return ""
    found = episode_logos.logo_for(GROUP, key)
    return episode_logos.url_for(GROUP, key, found["crc"]) if found else ""


_GROUNDS: dict = {}


def ground_of(label: str) -> str:
    """"dark" for an approved company mark that is white or pale (a white
    Apple disappears on the light disc), else "light": `team_logos.ground_for`
    on the live file, memoised on its crc."""
    import episode_logos
    import subject_icons
    import team_logos

    key = subject_icons.norm(label or "")
    try:
        found = episode_logos.logo_for(GROUP, key)
        if not found:
            return "light"
        held = _GROUNDS.get(key)
        if held and held[0] == found["crc"]:
            return held[1]
        blob = episode_logos.store().live_blob(GROUP, key)
        ground = team_logos.ground_for(blob[0]) if blob else "light"
    except Exception:  # noqa: BLE001 - the light disc, as every logo
        return "light"
    _GROUNDS[key] = (found["crc"], ground)
    return ground
