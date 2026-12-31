"""Do the pictures of same-name teams show the right team? (PROBLEMS.md §1030)

    python tools/team_pictures.py                 # which pictures, and what a check costs. Free
    python tools/team_pictures.py --sheet out/    # and write them to a page to look at. Free
    python tools/team_pictures.py --check         # one model look at each. PAID, about $0.002 each

FAM draws one picture per category, so a team's picture is looked at once,
here, never once an episode. Only teams that share a nickname with another
("Chicago Bears", "Cal Golden Bears") are read: that is where a wrong one
goes unnoticed. The check is told whose picture it should be and which teams
it must not be. It changes nothing: retire a wrong picture on /admin. Run it
where the pictures are, and again after pictures are added.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import html
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ASK = """This picture stands for the {team} ({sport}). Other teams share the nickname: {others}.
Look at uniforms, colours, logos, words, the stadium and what sport it shows.
verdict is "wrong" when it plainly shows another team, another sport, or the other level (college or professional); "right" when it plainly shows the {team}; "plain" when it shows no team at all; "unsure" otherwise. why is one short sentence naming what you saw."""
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdict", "why"],
          "properties": {"verdict": {"type": "string",
                                     "enum": ["right", "wrong", "plain", "unsure"]},
                         "why": {"type": "string"}}}
DOLLARS_EACH = 0.002


def wanted(rows, reg) -> list:
    """`(row id, team, [names of its look-alikes])` for each approved picture
    of a team that shares its nickname."""
    import team_identity
    import team_registry
    import team_resolver
    import thumbnails

    out = []
    for row in rows:
        said = team_registry.norm(thumbnails.node_of(row))
        teams = [reg.teams[t] for t in reg.candidates(said)
                 if team_resolver._full_name(reg.teams[t], said)]  # noqa: SLF001
        if not teams:
            continue
        others = team_identity._alikes(reg, teams[0].team_id)  # noqa: SLF001
        if others:
            out.append((row, teams[0], team_identity._best_known(reg, others)))  # noqa: SLF001
    return out


async def look(client, model: str, image: tuple, team, others: list) -> dict:
    data, mime = image
    response = await client.messages.create(
        model=model, max_tokens=2000,
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": mime,
                                         "data": base64.b64encode(data).decode()}},
            {"type": "text", "text": ASK.format(
                team=team.display_name, sport=f"{team.level} {team.sport}",
                others=", ".join(others))}]}])
    import metering

    metering.count_call("photo check", model, getattr(response, "usage", None))
    return json.loads(next(b.text for b in response.content if b.type == "text"))


async def check(found: list, store) -> list:
    import credentials
    from anthropic_client import build_async_client
    from config import settings

    key = credentials.active("ANTHROPIC_API_KEY")
    if not key:
        raise SystemExit("no Anthropic key here: run it on the server")
    client, gate = build_async_client(key), asyncio.Semaphore(6)

    async def one(row, team, others):
        async with gate:
            try:
                image = store.image(row)
                said = (await look(client, settings.image_check_model, image, team, others)
                        if image else {"verdict": "unsure", "why": "the picture could not be read"})
            except Exception as exc:  # noqa: BLE001 - one picture is not the run
                said = {"verdict": "unsure", "why": f"not checked: {exc}"}
        return row, team.display_name, said["verdict"], said["why"]

    return list(await asyncio.gather(*(one(*f) for f in found)))


def sheet(found: list, store, folder: str) -> str:
    os.makedirs(folder, exist_ok=True)
    cells = []
    for row, team, others in found:
        image = store.image(row)
        src = (f"data:{image[1]};base64," + base64.b64encode(image[0]).decode()) if image else ""
        cells.append(f'<figure><img src="{src}" width="260"><figcaption><b>'
                     f"{html.escape(team.display_name)}</b><br>{html.escape(row)}<br>not: "
                     f"{html.escape(', '.join(others))}</figcaption></figure>")
    path = os.path.join(folder, "team_pictures.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write("<!doctype html><meta charset=utf-8><title>Team pictures</title><style>"
                "body{font:14px sans-serif;display:flex;flex-wrap:wrap}figure{width:260px}"
                "</style>" + "".join(cells))
    return path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--sheet", metavar="FOLDER")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    import team_registry
    import thumbnails

    store = thumbnails.store()
    found = wanted(sorted(store.approved()), team_registry.current())
    print(f"{len(found)} pictures of a team that shares its name; "
          f"checking them would cost about ${len(found) * DOLLARS_EACH:.2f}")
    if args.sheet:
        print("wrote", sheet(found, store, args.sheet))
    if args.check:
        rows = asyncio.run(check(found, store))
        for verdict in ("wrong", "unsure", "plain", "right"):
            these = [r for r in rows if r[2] == verdict]
            print(f"\n{verdict}: {len(these)}")
            for row, team, _v, why in these if verdict in ("wrong", "unsure") else ():
                print(f"  {row} ({team}): {why}")
    elif not args.sheet:
        for row, team, others in found:
            print(f"  {row}: {team.display_name}, not {', '.join(others)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
