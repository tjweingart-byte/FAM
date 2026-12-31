#!/usr/bin/env python3
"""The App Store screenshot for people an invite sends there (§1016,
sealed-invitation-plan.md 7.9): "OPEN YOURS", and the envelope they have just
opened, its card standing out of it.

Drawn from the invite page itself, held still at the moment the card is out,
so it is the same object a third time. The card is the one without a name:
one picture is shown to everybody.

    python tools/invite_store_art.py [folder]     (store-art/ by default)

Two PNGs, no alpha, at the sizes App Store Connect takes: 1320x2868 for a
6.9-inch iPhone and 1284x2778 for a 6.5-inch one.
"""
from __future__ import annotations

import base64
import io
import os
import pathlib
import sys
import tempfile
import time
import urllib.request

from smoke_invite import AT, IPHONE, POST
from smoke_opus import free_port, launch_browser, start_server, store_variables

HEADLINE = "OPEN YOURS"
#: Width and height in points; three pixels to a point.
SIZES = {"iphone-6.9": (440, 956), "iphone-6.5": (428, 926)}
#: The card is out and still in front of nothing; the envelope starts to
#: leave after this.
MOMENT = 1500
FONTS = pathlib.Path(__file__).resolve().parent.parent / "ios" / "FAM" / "FAM" / "Fonts"
#: FAM's own faces from the app's files, not from the network: (family,
#: weight, file).
FACES = [("Bricolage Grotesque", 700, "BricolageGrotesque-Bold"), ("Geist", 400, "Geist-Regular"),
         ("Geist", 700, "Geist-Bold")]
CSS = """
  .after, .invite > *:not(.show), .show > .mark, .show > div:not(.env){ visibility:hidden !important; }
  .stage:not(.past) .invite{ padding-top:46vh; }
  #art{ position:fixed; left:0; right:0; top:12%; margin:0; text-align:center; z-index:9;
        font:700 62px/1 'Bricolage Grotesque', sans-serif; letter-spacing:-0.01em; color:#F4EFE3; }
"""


def main() -> int:
    from PIL import Image
    from playwright.sync_api import sync_playwright

    out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "store-art")
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as home:
        env = dict(os.environ, FAM_ENV="staging", READ_LIMIT_PER_WINDOW="0", WAITLIST="1")
        for var, name in store_variables().items():
            env[var] = os.path.join(home, name)
        port = free_port()
        server, _log = start_server(env, port, home)
        base = f"http://127.0.0.1:{port}"
        try:
            for _ in range(120):
                try:
                    urllib.request.urlopen(base + "/api/auth/me", timeout=2)
                    break
                except Exception:  # noqa: BLE001 - not up yet
                    time.sleep(0.5)
            with sync_playwright() as pw:
                browser = launch_browser(pw)
                sender = browser.new_context(user_agent=IPHONE).new_page()
                sender.goto(base + "/privacy")
                sender.evaluate(POST, ["/api/waitlist/join", {"email": "art@fam.test"}])
                for size, (width, height) in SIZES.items():
                    status, made = sender.evaluate(POST, ["/api/invite/named", {"first_name": "TJ"}])
                    assert status == 200, made
                    page = browser.new_context(viewport={"width": width, "height": height},
                                               user_agent=IPHONE, device_scale_factor=3).new_page()
                    # Nobody's name: the card a link with no name shows.
                    page.goto(base + "/i/nobodysinvite12345678", wait_until="domcontentloaded")
                    card = page.inner_html(".invite-card")
                    to = page.inner_html(".part.front")
                    page.goto(base + "/i/" + made["token"], wait_until="domcontentloaded")
                    page.evaluate("for (let i = 0; i < 9999; i++) clearTimeout(i)")
                    page.evaluate("""([card, to, words]) => {
                        document.querySelector('.part.front').innerHTML = to;
                        document.querySelector('.invite-card').innerHTML = card;
                        const h = document.createElement('p'); h.id = 'art'; h.textContent = words;
                        document.querySelector('main').appendChild(h); }""", [card, to, HEADLINE])
                    page.add_style_tag(content=CSS)
                    page.evaluate("""faces => Promise.all(faces.map(async ([family, weight, data]) => {
                        const f = new FontFace(family, `url(data:font/ttf;base64,${data})`, {weight});
                        document.fonts.add(await f.load()); }))""",
                        [[family, str(weight), base64.b64encode((FONTS / f"{file}.ttf").read_bytes()).decode()]
                         for family, weight, file in FACES])
                    page.evaluate(AT, MOMENT)
                    picture = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
                    path = out / f"open-yours-{size}.png"
                    picture.save(path)
                    print(path, "x".join(map(str, picture.size)))
                browser.close()
        finally:
            server.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
