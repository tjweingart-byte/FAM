"""Fill the folder a preview build embeds team logos from (§822).

A published preview cannot reach `/api/logo/`, so `preview/build_preview.py`
embeds the logos it draws from `PREVIEW_LOGOS_DIR` (default
`~/.fam/preview-logos`). This fills that folder from TheSportsDB with the
owner's key (`SPORTSDB_API_KEY`; in a cloud session the proxy supplies it):
each league's list, matched to our teams by `episode_logos.match` - the
server's own matcher, so a preview never shows a logo the server would not
match - and each crest at TheSportsDB's `/tiny` size (and every league's own mark,
§830), kept at 96 px in a palette, which
keeps a page with every pro team to a few hundred kilobytes of logos.

    python tools/preview_logos.py              # NFL, NBA, MLB, NHL
    python tools/preview_logos.py nfl ncaaf    # just these

Nothing is approved by this: a preview is not the app, and the server's
logos stay behind the admin's review (`/admin/episode-logos`).
"""
from __future__ import annotations

import io
import json
import os
import pathlib
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import episode_logos  # noqa: E402

DEFAULT = ("nfl", "nba", "mlb", "nhl")


def _get(url: str, key: str) -> bytes:
    req = urllib.request.Request(url, headers={"X-API-KEY": key or "placeholder",
                                               "User-Agent": "fam-preview"})
    with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310 - fixed hosts
        return r.read()


#: The side a preview's logo is kept at, and its colours: a 58 px disc on a
#: phone's 2x screen, as a palette PNG of a few kilobytes.
SIDE = 96
COLOURS = 128


def _small(data: bytes) -> bytes:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        im = im.convert("RGBA")
        im.thumbnail((SIDE, SIDE), Image.LANCZOS)
        out = io.BytesIO()
        im.quantize(colors=COLOURS, method=Image.FASTOCTREE).save(out, "PNG", optimize=True)
        return out.getvalue()


def main(leagues) -> int:
    folder = pathlib.Path(os.environ.get("PREVIEW_LOGOS_DIR")
                          or pathlib.Path.home() / ".fam" / "preview-logos")
    folder.mkdir(parents=True, exist_ok=True)
    key = os.environ.get("SPORTSDB_API_KEY", "")
    ours = episode_logos.our_teams()
    manifest = []
    for league in leagues:
        rows = json.loads(_get(f"{episode_logos.BASE}/list/teams/{episode_logos.LEAGUES[league]}",
                               key)).get("list") or []
        got = 0
        for m in episode_logos.match(league, ours, rows):
            badge = (m.row or {}).get("strBadge") if not m.status else ""
            if not badge:
                continue
            name = f"{league}__{m.key.replace(' ', '-')}.png"
            try:
                (folder / name).write_bytes(_small(_get(badge + "/tiny", key)))
            except OSError as e:
                print(f"  {m.name}: {e}")
                continue
            manifest.append({"file": name, "team": m.name, "league": league, "key": m.key})
            got += 1
        print(f"{league}: {got} logos")
    # Every league's own mark (§830), for the picker's Leagues circles.
    import team_logos

    marks = 0
    for mark, (league_id, _labels) in team_logos.LEAGUE_MARKS.items():
        try:
            rows = json.loads(_get(f"{team_logos.BASE}/lookup/league/{league_id}", key)).get("lookup") or []
            badge = str((rows[0] if rows else {}).get("strBadge") or "")
            if not badge:
                continue
            name = f"mark__{mark}.png"
            (folder / name).write_bytes(_small(_get(badge + "/small", key)))
        except (OSError, ValueError) as e:
            print(f"  {mark}: {e}")
            continue
        manifest.append({"file": name, "team": "", "league": mark, "key": "", "mark": True})
        marks += 1
    print(f"{marks} league marks")
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=1))
    print(f"{len(manifest)} logos in {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or DEFAULT))
