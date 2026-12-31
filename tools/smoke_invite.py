#!/usr/bin/env python3
"""The sealed invitation's page, in a real browser (PROBLEMS.md §1008).

`tests/test_named_invites_1008.py` holds what the server writes. What only a
browser shows is the moving-on: that the button fills and hands over once,
that coming back never sends anybody on again, that a page nobody is looking
at stays put, and that nothing is cut off on a small phone. Two zero-spend
servers, one with the waitlist on and one with FAM open and an App Store
address, and an invite made for "TJ" on each:

* waitlist: the card, the filling button, the email step, a join, the events;
* back in the same tab: the plain button, and no second hand-over;
* open: forwarded once to the App Store, and the plain button on Back;
* a computer: the card and a code to scan, never forwarded;
* scripts off: the card, and a button that is a real link;
* 320 to 430 wide, and type at twice its size: nothing cut off, page scrolls.

    python tools/smoke_invite.py [folder for screenshots]
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from smoke_opus import (free_port, launch_browser, server_said,  # noqa: E402
                        start_server, store_variables)

STORE = "https://apps.apple.com/app/fam/id0000000001"
IPHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15"
          " (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1")
DESKTOP = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
           " (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
POST = """async ([path, body]) => {
    const r = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'},
                                 body: JSON.stringify(body)});
    return [r.status, await r.json().catch(() => ({}))]; }"""
#: Nothing wider than the screen, and everything reachable by scrolling.
FITS = """() => {
    const d = document.documentElement, c = document.getElementById('cta').getBoundingClientRect();
    const n = document.querySelector('.invite-card .n'), k = document.querySelector('.invite-card');
    const inside = n.getBoundingClientRect(), card = k.getBoundingClientRect();
    return {wide: d.scrollWidth <= d.clientWidth, button: Math.round(c.height),
            reach: c.bottom + window.scrollY <= Math.max(d.scrollHeight, d.clientHeight),
            name: n.scrollWidth <= n.clientWidth + 1 && inside.right <= card.right + 1,
            text: Math.min(...[...document.querySelectorAll('.invite-card .k, .invite-card .f, .line, .cta')]
                    .map(e => parseFloat(getComputedStyle(e).fontSize)))}; }"""


def main() -> int:
    from playwright.sync_api import sync_playwright

    shots = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None
    failures: list[str] = []
    ran = [0]

    def check(name: str, ok, detail: str = "") -> None:
        ran[0] += 1
        print(("  ok    " if ok else "  FAIL  ") + name
              + (f"  [{detail}]" if detail and not ok else ""))
        if not ok:
            failures.append(name)

    with tempfile.TemporaryDirectory() as data:
        servers = []
        for mode in ("waitlist", "live"):
            home = os.path.join(data, mode)
            os.makedirs(home)
            env = dict(os.environ, FAM_ENV="staging", READ_LIMIT_PER_WINDOW="0",
                       RATE_LIMIT_BURST="1000",
                       WAITLIST="1" if mode == "waitlist" else "0",
                       APP_STORE_URL="" if mode == "waitlist" else STORE)
            for var, name in store_variables().items():
                env[var] = os.path.join(home, name)
            port = free_port()
            server, log = start_server(env, port, home)
            servers.append((server, log, f"http://127.0.0.1:{port}"))
        try:
            for server, log, base in servers:
                for _ in range(120):
                    try:
                        urllib.request.urlopen(base + "/api/auth/me", timeout=2)
                        break
                    except Exception:
                        time.sleep(0.5)
                else:
                    print("  FAIL  the server did not start", file=sys.stderr)
                    server_said(server, log)
                    return 1

            with sync_playwright() as pw:
                browser = launch_browser(pw)
                errors: list[str] = []

                def phone(base, width=390, height=844, agent=IPHONE, **more):
                    # Web fonts are not fetched: a phone may not have them
                    # yet either, and the page must hold up without.
                    context = browser.new_context(viewport={"width": width, "height": height},
                                                  user_agent=agent, **more)
                    # The App Store answers 204, which leaves the page where it
                    # is, as an iPhone does when another app opens over it.
                    context.route("**/*", lambda route: route.continue_()
                                  if route.request.url.startswith(base)
                                  else route.fulfill(status=204)
                                  if route.request.url.startswith(STORE) else route.abort())
                    page = context.new_page()
                    page.on("pageerror", lambda e: errors.append(str(e)))
                    return page

                def shot(page, name):
                    if shots:
                        shots.mkdir(parents=True, exist_ok=True)
                        page.screenshot(path=str(shots / f"{name}.png"))

                def invite(base, join, name="TJ", signs=""):
                    sender = phone(base)
                    sender.goto(base + "/privacy")
                    status, body = sender.evaluate(POST, join)
                    assert status == 200, body
                    if signs:
                        status, body = sender.evaluate(POST, ["/api/me", {
                            "name": signs, "handle": "brady" + str(ran[0])}])
                        assert status == 200, body
                    status, made = sender.evaluate(POST, ["/api/invite/named", {"first_name": name}])
                    assert status == 200, made
                    return sender, "/i/" + made["token"]

                # --- while the waitlist runs ------------------------------
                base = servers[0][2]
                sender, path = invite(base, ["/api/waitlist/join", {"email": "brady@fam.test"}])
                sender.goto(base + path, wait_until="domcontentloaded")
                sender.wait_for_timeout(300)
                check("the sender sees the card their friend will",
                      sender.is_visible(".invite-card"))
                sender.wait_for_selector("#panelWaiting", state="visible", timeout=4000)
                check("and then where they stand themselves", not sender.is_visible("#email"))
                # The box on the sender's page: closed while the invite is
                # being made, nothing is shared.
                sender.route("**/api/invite/named", lambda route: (
                    time.sleep(0.4), route.continue_()))
                sender.add_init_script("window.__shared = [];"
                                       " navigator.share = d => { window.__shared.push(d); return Promise.resolve(); };")
                sender.goto(base + "/waitlist", wait_until="domcontentloaded")
                sender.wait_for_timeout(500)
                for close, shared in ((True, 0), (False, 1)):
                    sender.evaluate("invite()")
                    sender.fill("#whoName", "TJ")
                    sender.click("#whoBtn")
                    if close:
                        sender.evaluate("closeWho()")
                    sender.wait_for_timeout(1200)
                    said = sender.evaluate("window.__shared")
                    check("closing the box shares nothing" if close
                          else "the share sheet carries the link alone",
                          len(said) == shared and all(list(d) == ["url"] for d in said), str(said))
                page = phone(base)
                steps: list[str] = []
                page.on("request", lambda r: steps.append(json.loads(r.post_data)["step"])
                        if r.url.endswith("/step") else None)
                page.goto(base + path, wait_until="domcontentloaded")
                check("the card is there at once, with the friend's name",
                      "TJ," in page.inner_text(".invite-card"))
                check("the button says what it is doing",
                      page.inner_text("#ctaLabel") == "Saving your spot…")
                check("the email step waits its turn", not page.is_visible("#email"))
                page.wait_for_timeout(500)
                shot(page, "phone-filling")
                page.wait_for_selector("#email", state="visible", timeout=4000)
                check("the card gives way to the email step", not page.is_visible(".invite-card"))
                page.wait_for_timeout(300)
                shot(page, "phone-claim")
                check("finished and forwarded are reported, once each",
                      steps == ["finished", "forwarded"], str(steps))
                page.reload(wait_until="domcontentloaded")
                page.wait_for_timeout(1800)
                check("coming back shows the plain button", page.is_visible("#cta")
                      and page.inner_text("#ctaLabel") == "Claim your spot")
                shot(page, "phone-back")
                check("and moves nobody on again", steps == ["finished", "forwarded"], str(steps))
                page.click("#cta")
                page.fill("#email", "tj@fam.test")
                page.click("#claimBtn")
                page.wait_for_selector("#panelWaiting", state="visible", timeout=5000)
                check("the button leads to the claim, and the claim joins the line",
                      "in line" in page.inner_text("#panelWaiting"))
                check("the tap on the plain button is reported", steps[-1] == "fallback", str(steps))
                other = phone(base)
                other.goto(base + path, wait_until="domcontentloaded")
                check("a used invite is nameless to somebody else",
                      "Your spot is saved." in other.inner_text(".invite-card")
                      and "TJ" not in other.inner_text(".invite-card"))
                bad = phone(base)
                bad.goto(base + "/i/nosuchinvite12345678", wait_until="domcontentloaded")
                check("a bad link is the nameless card, not an error",
                      "Your spot is saved." in bad.inner_text(".invite-card"))
                shot(bad, "phone-nameless")

                # --- a page nobody is looking at --------------------------
                away = phone(base)
                away.add_init_script("""window.__hidden = false;
                    Object.defineProperty(document, 'hidden', {get: () => window.__hidden});""")
                away.goto(base + invite(base, ["/api/waitlist/join", {"email": "b2@fam.test"}])[1],
                          wait_until="domcontentloaded")
                away.evaluate("window.__hidden = true;"
                              " document.dispatchEvent(new Event('visibilitychange'))")
                away.wait_for_timeout(1800)
                check("left mid-fill, it stays on the card with the plain button",
                      away.is_visible(".invite-card")
                      and away.inner_text("#ctaLabel") == "Claim your spot")

                # --- a computer, and scripts off --------------------------
                desk = phone(base, 1280, 860, DESKTOP)
                desk.goto(base + path.replace(path, invite(
                    base, ["/api/waitlist/join", {"email": "b3@fam.test"}])[1]))
                desk.wait_for_timeout(1800)
                check("a computer shows the card and a code, and stays",
                      desk.is_visible(".invite-card") and desk.is_visible("#qr img")
                      and not desk.is_visible("#cta") and not desk.is_visible("#email"))
                shot(desk, "desktop")
                desk.click("#hereBtn")
                check("and can go on without a phone", desk.is_visible("#email"))
                still = phone(base, java_script_enabled=False)
                still.goto(base + invite(base, ["/api/waitlist/join", {"email": "b4@fam.test"}])[1])
                check("with scripts off the button is a real link",
                      still.is_visible("#cta") and "/waitlist" in still.get_attribute("#cta", "href")
                      and still.inner_text("#ctaLabel") == "Claim your spot")

                # --- small screens and large type -------------------------
                long_path = invite(base, ["/api/waitlist/join", {"email": "b5@fam.test"}],
                                   "Bartholomew")[1]
                for width, height in ((320, 480), (375, 553), (390, 664), (430, 932)):
                    small = phone(base, width, height)
                    small.goto(base + long_path, wait_until="domcontentloaded")
                    fits = small.evaluate(FITS)
                    check(f"nothing is cut off at {width}x{height}",
                          fits["wide"] and fits["reach"] and fits["name"]
                          and fits["button"] >= 60 and fits["text"] >= 16, str(fits))
                    shot(small, f"phone-{width}x{height}")
                big = phone(base, 375, 667)
                big.goto(base + long_path, wait_until="domcontentloaded")
                big.add_style_tag(content=".invite-card .k,.invite-card .f,.line{font-size:32px !important}"
                                          ".invite-card .t{font-size:46px !important}"
                                          ".cta{font-size:38px !important}")
                fits = big.evaluate(FITS)
                check("type at twice its size still fits and scrolls",
                      fits["wide"] and fits["reach"], str(fits))
                shot(big, "phone-large-type")

                # --- once FAM is open -------------------------------------
                base = servers[1][2]
                _sender, path = invite(base, ["/api/auth/signup", {
                    "email": "brady@fam.test", "password": "correct horse battery",
                    "accept_terms": True}], signs="Brady Fam")
                page = phone(base)
                left: list[str] = []
                page.on("request", lambda r: left.append(r.url)
                        if r.is_navigation_request() and r.url.startswith(STORE) else None)
                page.goto(base + path, wait_until="domcontentloaded")
                check("open, the button says it is opening the App Store",
                      page.inner_text("#ctaLabel") == "Opening the App Store…")
                check("the card is signed with the sender's first name",
                      "Saved for you by Brady" in page.inner_text(".invite-card")
                      and page.inner_text(".line") == "Brady sent this to you")
                page.wait_for_timeout(500)
                shot(page, "phone-live")
                page.wait_for_timeout(2500)
                check("it forwards to the App Store once", left == [STORE], str(left))
                check("still here, it is the plain button",
                      page.inner_text("#ctaLabel") == "Open in the App Store")
                page.goto(base + path, wait_until="domcontentloaded")
                page.wait_for_timeout(1800)
                check("back again, it does not forward again", left == [STORE], str(left))

                check("nothing on the pages throws", not errors, "; ".join(errors[:3]))
                browser.close()
        finally:
            for server, log, _base in servers:
                server.terminate()
                if failures:
                    server_said(server, log)
    if failures:
        print(f"\n{len(failures)} invitation behaviour(s) FAILED")
        return 1
    print(f"\nall {ran[0]} invitation behaviours passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
