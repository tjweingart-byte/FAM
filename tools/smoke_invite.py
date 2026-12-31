#!/usr/bin/env python3
"""The sealed invitation's page, in a real browser (PROBLEMS.md §1008).

`tests/test_named_invites_1008.py` holds what the server writes. What only a
browser shows is the moving-on: that the button fills and hands over once,
that coming back never sends anybody on again, that a page nobody is looking
at stays put, and that nothing is cut off on a small phone. Two zero-spend
servers, one with the waitlist on and one with FAM open and an App Store
address, and an invite made for "TJ" on each:

* the opening (§1016): every move starts when the plan says, nothing but
  position, scale, rotation and opacity moves, the seal holds the wordmark, and
  the card comes to rest exactly where the finished page has it;
* motion switched off: no envelope, a fade, and the same hand-over;
* waitlist: the card, the filling button, the email step, a join, the events;
* back in the same tab: the plain button, and no second hand-over;
* open: forwarded once to the App Store, and the plain button on Back;
* a computer: the card and a code to scan, never forwarded;
* scripts off: the card, and a button that is a real link;
* the payoff (§1018): the sender's envelope opens beside the friend who came,
  once, on the waitlist's page and in the app; the open card carries a code;
* the plan's own test list (§1019): a slow 3G connection, what a screen reader
  is told, names that are short, long, accented or in another alphabet, and
  a page opened inside Instagram;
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
#: Instagram opens a link in a browser of its own, which may refuse the App
#: Store; the plain button is what is left.
INSTAGRAM = IPHONE.replace(" Version/18.1", "").replace(
    "Safari/604.1", "Instagram 360.0.0.30.109 (iPhone15,2; iOS 18_1; en_US)")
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

#: When the envelope is first on a frame, and whether the finished card was
#: on one before it.
ARRIVES = """(() => { window.__early = false;
    const look = () => { const e = document.querySelector('.part.front'), c = document.querySelector('.invite-card');
        if (e && e.getBoundingClientRect().width) { window.__came = performance.now(); return; }
        if (c && getComputedStyle(c).visibility === 'visible') window.__early = true;
        requestAnimationFrame(look); };
    requestAnimationFrame(look); })()"""
#: SMOKE_BROWSER=webkit runs it in Safari's engine, where Playwright's own
#: download is installed (.github/workflows/ios-recording.yml).
SAFARI = os.environ.get("SMOKE_BROWSER") == "webkit"

#: The plan's table (sealed-invitation-plan.md 6.1): animation -> its start
#: and length, in milliseconds from the first frame.
STORYBOARD = {"env-in": (0, 450), "seal": (500, 400), "ring": (650, 850), "dot": (700, 850),
              "flap": (750, 400), "lining": (750, 400), "card": (1100, 900), "over": (1550, 1),
              "drop": (1500, 500), "rise": (1700, 300), "fill": (2100, 1200)}
OPENING = """() => {
    const paint = (performance.getEntriesByType('paint')[0] || {}).startTime;
    const all = document.getAnimations();
    const props = new Set();
    all.forEach(a => a.effect.getKeyframes().forEach(k => Object.keys(k).forEach(p => props.add(p))));
    ['offset', 'computedOffset', 'easing', 'composite'].forEach(p => props.delete(p));
    return {paint, props: [...props].sort(),
            began: Math.max(...all.map(a => a.startTime)) - paint,
            rows: all.map(a => [a.animationName, a.effect.getTiming().delay, a.effect.getTiming().duration])}; }"""
AT = """t => { document.getAnimations().forEach(a => { a.pause(); a.currentTime = t; });
    const box = s => { const b = document.querySelector(s).getBoundingClientRect();
                       return [b.x, b.y, b.width, b.height].map(v => Math.round(v * 10) / 10); };
    return {card: box('.invite-card'), front: box('.part.front'), seal: box('.seal'), mark: document.querySelector('.seal .brand').offsetWidth / document.querySelector('.seal').offsetWidth,
            shown: parseFloat(getComputedStyle(document.querySelector('.part.front')).opacity)}; }"""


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
                browser = pw.webkit.launch() if SAFARI else launch_browser(pw)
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

                def still_at(page, t):
                    """Every move of the small envelope held at `t`: the
                    envelope's, its seal's and the face's opacity."""
                    return page.evaluate("""t => {
                        document.getAnimations().filter(a => /^em-/.test(a.animationName))
                            .forEach(a => { if (t !== null) { a.pause(); a.currentTime = t; } });
                        return ['.env-mini', '.em-seal', '.em-face'].map(s =>
                            Math.round(getComputedStyle(document.querySelector(s)).opacity)); }""", t)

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
                sender.wait_for_selector("#panelWaiting", state="visible", timeout=6000)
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
                check("the envelope is there at once, addressed and sealed",
                      page.is_visible(".part.front img") and page.is_visible(".seal .brand"))
                check("the card is there at once, with the friend's name",
                      "TJ," in page.inner_text(".invite-card"))
                check("the button says what it is doing",
                      page.text_content("#ctaLabel") == "Saving your spot…")
                check("the email step waits its turn", not page.is_visible("#email"))
                page.wait_for_selector("#email", state="visible", timeout=6000)
                took = page.evaluate("performance.now() - performance.getEntriesByType('paint')[0].startTime")
                check("it moves on when the button is full, 3.3 seconds in", 3150 < took < 4100, f"{took:.0f} ms")
                check("the card gives way to the email step", not page.is_visible(".invite-card"))
                page.wait_for_timeout(300)
                shot(page, "phone-claim")
                check("finished and forwarded are reported, once each",
                      steps == ["finished", "forwarded"], str(steps))
                page.reload(wait_until="domcontentloaded")
                check("coming back does not open the envelope again",
                      page.is_visible(".invite-card") and not page.is_visible(".part.front"))
                page.wait_for_timeout(3700)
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
                # --- the sender hears about it (§1018) --------------------
                sender.goto(base + "/waitlist", wait_until="domcontentloaded")
                sender.wait_for_selector("#famRow .env-mini", state="attached", timeout=6000)
                check("the sender is told who came, in Your FAM",
                      sender.inner_text("#famCame") == "TJ opened your invitation and joined the list."
                      and sender.inner_text("#famRow .nm") == "TJ", sender.inner_text("#famCame"))
                sender.wait_for_timeout(700)
                check("it waits, sealed, while it is further down than the screen",
                      sender.query_selector(".em-shut") and still_at(sender, None) == [1, 1, 0])
                sender.evaluate("document.getElementById('famRow').scrollIntoView({block: 'center'})")
                sender.wait_for_selector(".fam-person[data-came]:not(.em-shut)", timeout=3000)
                for t in (700, 1300):
                    still_at(sender, t)
                    shot(sender, f"payoff-waitlist-{t}")
                check("and it opens and is gone, the face behind it",
                      still_at(sender, 2100) == [0, 0, 1])
                shot(sender, "payoff-waitlist-2100")
                sender.wait_for_timeout(300)
                sender.reload(wait_until="domcontentloaded")
                sender.wait_for_selector("#famRow .av", timeout=6000)
                check("once: the next visit has the friend and no envelope",
                      not sender.query_selector(".env-mini") and sender.inner_text("#famCame") == ""
                      and sender.inner_text("#famRow .nm") == "TJ")
                bad = phone(base)
                bad.goto(base + "/i/nosuchinvite12345678", wait_until="domcontentloaded")
                check("a bad link is the nameless card, not an error",
                      "Your spot is saved." in bad.inner_text(".invite-card"))
                shot(bad, "phone-nameless")

                # --- the opening, held still at its moments ----------------
                def opened(email, name="TJ", width=390, height=844, **more):
                    show = phone(base, width, height, **more)
                    show.goto(base + invite(base, ["/api/waitlist/join", {"email": email}], name)[1],
                              wait_until="domcontentloaded")
                    return show

                show = opened("o1@fam.test")
                show.wait_for_function("performance.getEntriesByType('paint').length"
                                       " && document.getAnimations().every(a => a.startTime !== null)")
                told = show.evaluate(OPENING)
                late = [row for row in told["rows"]
                        if (row[1], row[2]) != STORYBOARD.get(row[0])
                        and not (row[0] in ("ring", "dot") and row[2] == 850)     # the second ring, 150 on
                        and not (row[0] == "rise" and row[1:] == [1900, 200])]    # the button's own
                check("every move starts and lasts as the plan says",
                      not late and {row[0] for row in told["rows"]} == set(STORYBOARD), str(late))
                check("and the clock starts with the first frame", told["began"] < 50, str(told["began"]))
                check("only position, scale, rotation and opacity move",
                      told["props"] == ["opacity", "transform", "visibility", "zIndex"], str(told["props"]))
                show.evaluate("for (let i = 0; i < 9999; i++) clearTimeout(i)")      # held here
                packed, risen, done = (show.evaluate(AT, t) for t in (480, 1549, 2100))
                front, card = packed["front"], packed["card"]
                check("the card starts inside its envelope",
                      card[0] >= front[0] and card[1] >= front[1]
                      and card[0] + card[2] <= front[0] + front[2] and card[1] + card[3] <= front[1] + front[3],
                      str(packed))
                check("the wordmark fills the seal as the picture's does",
                      0.62 < packed["mark"] < 0.66, str(packed))
                check("it has left the envelope before it comes forward",
                      risen["card"][1] + risen["card"][3] <= risen["front"][1] + 34, str(risen))
                check("the envelope is gone when the button fills", done["shown"] == 0, str(done))
                for t in (700, 1000, 1500, 2500):
                    show.evaluate(AT, t)
                    shot(show, f"opening-{t}")
                show.evaluate("document.documentElement.classList.remove('opens')")
                rest = show.evaluate("""() => { const b = document.querySelector('.invite-card').getBoundingClientRect();
                    return [b.x, b.y, b.width, b.height].map(v => Math.round(v * 10) / 10); }""")
                check("it comes to rest exactly where the finished card is",
                      all(abs(a - b) < 0.3 for a, b in zip(rest, done["card"])), f"{rest} {done['card']}")

                calm = opened("o2@fam.test", reduced_motion="reduce")
                check("motion off: the card, and no envelope",
                      calm.is_visible(".invite-card") and not calm.is_visible(".part.front")
                      and not calm.is_visible(".seal"))
                calm.wait_for_selector("#email", state="visible", timeout=4000)
                took = calm.evaluate("performance.now() - performance.getEntriesByType('paint')[0].startTime")
                check("and it moves on as it would, sooner", 1450 < took < 2500, f"{took:.0f} ms")

                # A browser still starting up shows its first frame late, and
                # the envelope opened behind a blank page (§1018).
                late = phone(base)
                late.add_init_script("""const soon = window.requestAnimationFrame.bind(window); let first = true;
                    window.requestAnimationFrame = f => { if (!first) return soon(f);
                        first = false; setTimeout(() => soon(f), 1500); return 0; };""")
                late.goto(base + invite(base, ["/api/waitlist/join", {"email": "slow@fam.test"}])[1],
                          wait_until="domcontentloaded")
                late.wait_for_timeout(1000)
                at = "Math.max(...document.getAnimations().map(a => a.currentTime))"
                check("nothing moves until a frame has been shown", late.evaluate(at) == 0, str(late.evaluate(at)))
                late.wait_for_function(at + " > 0", timeout=3000)
                late.wait_for_timeout(2600)
                check("and then it plays whole, the button with it",
                      late.is_visible("#cta") and not late.is_visible("#email"))
                late.wait_for_selector("#email", state="visible", timeout=2500)
                # Safari drops a post on a connection the server has closed.
                tries = []
                late.route("**/api/waitlist/join", lambda route: (
                    tries.append(1), route.abort() if len(tries) < 3 else route.continue_()))
                late.fill("#email", "slowfriend@fam.test")
                late.click("#claimBtn")
                late.wait_for_function("document.getElementById('claimSay').textContent.includes('go through')")
                check("a claim that never arrives is sent once more, then said plainly", len(tries) == 2,
                      str(tries))
                late.click("#claimBtn")
                late.wait_for_selector("#waitTitle", state="visible", timeout=4000)
                check("and the next tap claims it", "in line" in late.inner_text("#waitTitle"))

                # --- a slow connection, and a screen reader ----------------
                if not SAFARI:  # both are asked of Chromium's own tools
                    slow = phone(base)
                    slow.context.unroute("**/*")
                    line = slow.context.new_cdp_session(slow)
                    line.send("Network.enable")
                    line.send("Network.emulateNetworkConditions", {
                        "offline": False, "latency": 400,
                        "downloadThroughput": 50 * 1024, "uploadThroughput": 50 * 1024})
                    slow.add_init_script(ARRIVES)
                    slow.goto(base + invite(base, ["/api/waitlist/join", {"email": "s3g@fam.test"}])[1],
                              wait_until="commit")
                    slow.wait_for_function("window.__came", timeout=15000)
                    late_by = slow.evaluate("window.__came - performance.getEntriesByType('paint')[0].startTime")
                    check("on slow 3G the envelope follows the first painted frame at once",
                          late_by < 250, f"{late_by:.0f} ms")
                    check("and the finished card never shows before it", not slow.evaluate("window.__early"))
                    slow.wait_for_selector("#cta", state="visible", timeout=15000)
                    heard = [(n["role"]["value"], n["name"]["value"])
                             for n in line.send("Accessibility.getFullAXTree")["nodes"]
                             if not n.get("ignored") and n.get("name", {}).get("value")]
                    # This sender has given no name, so the card has none.
                    check("a screen reader is told the card in one sentence, and the button",
                          ("heading", "Invitation for TJ. Your spot is saved.") in heard
                          and any(role in ("link", "button") for role, _ in heard), str(heard))

                # --- a page nobody is looking at --------------------------
                away = phone(base)
                away.add_init_script("""window.__hidden = false;
                    Object.defineProperty(document, 'hidden', {get: () => window.__hidden});""")
                away.goto(base + invite(base, ["/api/waitlist/join", {"email": "b2@fam.test"}])[1],
                          wait_until="domcontentloaded")
                away.evaluate("window.__hidden = true;"
                              " document.dispatchEvent(new Event('visibilitychange'))")
                away.wait_for_timeout(3700)
                check("left part way, it stays on the finished card with the plain button",
                      away.is_visible(".invite-card") and not away.is_visible(".part.front")
                      and away.inner_text("#ctaLabel") == "Claim your spot")

                # --- a computer, and scripts off --------------------------
                desk = phone(base, 1280, 860, DESKTOP)
                desk.goto(base + path.replace(path, invite(
                    base, ["/api/waitlist/join", {"email": "b3@fam.test"}])[1]))
                desk.wait_for_timeout(1800)
                check("a computer shows the card and a code, and stays",
                      desk.is_visible(".invite-card") and desk.is_visible("#qr img")
                      and not desk.is_visible(".part.front")
                      and not desk.is_visible("#cta") and not desk.is_visible("#email"))
                shot(desk, "desktop")
                desk.click("#hereBtn")
                check("and can go on without a phone", desk.is_visible("#email"))
                still = phone(base, java_script_enabled=False)
                still.goto(base + invite(base, ["/api/waitlist/join", {"email": "b4@fam.test"}])[1])
                check("with scripts off the button is a real link",
                      still.is_visible("#cta") and not still.is_visible(".part.front")
                      and "/waitlist" in still.get_attribute("#cta", "href")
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
                fits = {}
                for name in ("J", "Jos\u00e9", "D'Angelo", "Nguy\u1ec5n", "\u674e\u96f7", "Mary Kate"):
                    small.goto(base + invite(base, ["/api/waitlist/join", {
                        "email": f"n{len(fits)}@fam.test"}], name)[1], wait_until="domcontentloaded")
                    told = small.evaluate(FITS)
                    fits[name] = (told["wide"] and told["name"]
                                  and small.text_content(".invite-card .n").strip(" ,") == name)
                check("one letter, an accent, an apostrophe, two words: each whole on the card",
                      all(fits.values()), str(fits))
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
                      page.text_content("#ctaLabel") == "Opening the App Store…")
                check("the card is signed with the sender's first name",
                      "Saved for you by Brady" in page.inner_text(".invite-card")
                      and page.text_content(".line") == "Brady sent this to you")
                page.wait_for_timeout(2600)
                shot(page, "phone-live")
                page.wait_for_timeout(2400)
                check("it forwards to the App Store once", left == [STORE], str(left))
                check("still here, it is the plain button",
                      page.inner_text("#ctaLabel") == "Open in the App Store")
                page.goto(base + path, wait_until="domcontentloaded")
                page.wait_for_timeout(3700)
                check("back again, it does not forward again", left == [STORE], str(left))

                inside = phone(base, agent=INSTAGRAM)
                inside.goto(base + invite(base, ["/api/auth/signup", {
                    "email": "ig@fam.test", "password": "correct horse battery",
                    "accept_terms": True}])[1], wait_until="domcontentloaded")
                inside.wait_for_timeout(5000)
                check("inside Instagram, which may refuse the App Store, the plain button is there",
                      inside.is_visible("#cta") and inside.inner_text("#ctaLabel") == "Open in the App Store")

                # The code on the card, typed in the app, is the same invite.
                code = page.inner_text(".invite-card .code")
                check("the card carries a code to type, and the page says where",
                      len(code) == 6 and code == code.upper()
                      and "I Have an Invite" in page.inner_text(".how"), code)
                friend = phone(base)
                friend.goto(base + "/privacy")
                status, who = friend.evaluate("async c => { const r = await fetch('/api/invite/' + c);"
                                              " return [r.status, await r.json()]; }", code)
                check("typed in the app it names who sent it", status == 200 and who["name"] == "Brady Fam", str(who))
                status, _made = friend.evaluate(POST, ["/api/auth/signup", {
                    "email": "tj@fam.test", "password": "correct horse battery",
                    "accept_terms": True, "referral_code": who["code"]}])
                _sender.evaluate(POST, ["/api/preferences", {"intro_done": True, "tour_done": True}])
                _sender.goto(base + "/app", wait_until="domcontentloaded")
                _sender.wait_for_function("typeof loadFriends === 'function' && AUTH.authenticated", timeout=10000)
                _sender.add_style_tag(content="#splashScreen, #activationOverlay{display:none !important}")
                _sender.evaluate("() => loadFriends().then(() => 1)")
                told = "TJ opened your invitation and joined FAM."
                said = _sender.evaluate("(friendsData.announce[0].invitation || {}).line")
                _sender.evaluate("""() => { closeFollowerPopup(); showFollowerPopup(friendsData.announce[0]); }""")
                check("the app says who came, not that a request was accepted",
                      status == 200 and said == told and _sender.text_content("#nfName") == told, str(said))
                shot(_sender, "payoff-popup")
                _sender.evaluate("() => { closeFollowerPopup(); openFriends(); }")
                _sender.wait_for_selector("#friendsBody .env-mini", state="attached", timeout=6000)
                check("and the envelope opens beside them on the Friends page",
                      _sender.text_content("#friendsBody .fr-from") == told)
                _sender.wait_for_timeout(500)
                for t in (0, 700, 1300, 2100):
                    still_at(_sender, t)
                    shot(_sender, f"payoff-friends-{t}")
                _sender.evaluate("renderFriends()")
                check("which a redraw does not start again",
                      _sender.evaluate("document.querySelectorAll('#friendsBody .env-mini').length") <= 1)
                _sender.evaluate("() => loadFriends()")
                _sender.wait_for_timeout(600)
                check("and which the server will not send twice",
                      not _sender.evaluate("friendsData.friends[0].invitation"))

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
