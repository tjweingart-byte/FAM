"""Drive the built preview in a real browser, with no server at all.

This is the check that catches what pytest cannot: a tab that renders nothing,
a feed that throws, a reel that will not advance, audio that never starts. All
three Explore bugs were found this way by hand; this runs it every push.

    python tools/smoke_preview.py [path-to-preview.html]
"""
from __future__ import annotations

import os
import re
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT = ROOT / "preview" / "fam-preview.html"

sys.path.insert(0, str(ROOT))
import topics as topics_mod  # noqa: E402  - the real bank, not a fixture copy


def main() -> int:
    from playwright.sync_api import sync_playwright

    target = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    if not target.exists():
        print(f"no preview at {target} - run python preview/build_preview.py", file=sys.stderr)
        return 1

    def launch_browser(pw):
        """Playwright's own download first; any installed Chromium after.

        Environments that ship a browser at a different version than the
        Playwright package expects are common enough that failing there would
        make this check something people skip.
        """
        candidates = [os.environ.get("PLAYWRIGHT_CHROMIUM")]
        try:
            return pw.chromium.launch()
        except Exception as first:
            for pattern in ("/opt/pw-browsers/chromium-*/chrome-linux/chrome",
                            "/opt/pw-browsers/chromium/chrome-linux/chrome"):
                candidates += sorted(str(p) for p in pathlib.Path("/").glob(pattern.lstrip("/")))
            for path in [c for c in candidates if c and pathlib.Path(c).exists()]:
                try:
                    return pw.chromium.launch(executable_path=path)
                except Exception:
                    continue
            raise first

    failures: list[str] = []
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = browser.new_page(viewport={"width": 430, "height": 900})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto("file://" + str(target.resolve()))
        page.wait_for_timeout(2500)
        page.evaluate("var s=document.getElementById('splash'); if(s)s.classList.add('hide');")

        def check(label: str, fn):
            try:
                fn()
                print(f"  ok    {label}")
            except Exception as exc:  # noqa: BLE001 - report, don't stop
                failures.append(f"{label}: {exc}")
                print(f"  FAIL  {label}: {exc}")
                # Leave the page clickable for whatever runs next.
                #
                # A behaviour that fails partway through can leave a modal
                # open, and an overlay swallows every click after it - so one
                # real failure was reported as six, five of which were the
                # harness tripping over its own wreckage. A report whose
                # failures have that blast radius is one nobody can read.
                #
                # **Only after a failure.** Doing it after every behaviour
                # dismissed state a passing one had deliberately left standing:
                # the weekly recap pops by itself on first run, and clearing it
                # made the very next check unable to find it. Tidying up after
                # a success is not tidying up, it is interference.
                try:
                    page.evaluate(
                        "document.querySelectorAll('.modal-overlay.active,"
                        " .sheet-overlay.active').forEach("
                        "  function(el){ el.classList.remove('active'); })")
                    # The tour takes every tap while it is up (§594).
                    page.evaluate("Tour.on() && Tour.skip()")
                except Exception:  # noqa: BLE001 - the page may be gone
                    pass

        def first_run_asks_before_it_shows_the_app():
            """The two doors (§735): a first open lands on the promise, and
            Get Started walks topics, free ears, alerts (where this browser
            can be told), the account and Who are you? into the app. Only the
            account and the profile have no Skip, so nobody reaches dailyFAM
            without an account and a name."""
            page.wait_for_selector("#screen-ob.active #obPrimary", timeout=10000)
            page.wait_for_timeout(1400)    # the opening, 01-S1
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-ob", \
                "a first open did not start on the door"
            assert (page.text_content("#obLabel") or "").strip() == "Get Started"
            assert "Invite" in (page.text_content("#obSecondary") or "")
            # "Continue as guest" is withdrawn until FAM is public (rule
            # account-gates-kept); the door has no guest path.
            assert "guest" not in (page.text_content("#screen-ob") or "").lower(), \
                "the door offers a guest path before FAM is public"
            page.click("#obPrimary")
            page.wait_for_selector("#obStage .ob-page.current[data-step='topics'] .ob-row",
                                   timeout=10000)
            assert page.get_attribute("#obPrimary", "aria-disabled") == "true", \
                "Continue was open before anything was picked"
            rows = page.query_selector_all("#obList .ob-row")
            rows[0].click()
            page.wait_for_timeout(200)
            rows[1].click()
            page.wait_for_timeout(600)
            assert page.evaluate("Onboarding.state().picks") == 2
            assert page.eval_on_selector_all("#obTray .ob-slot.filled", "e => e.length") == 2, \
                "the picks did not fill the tray"
            assert "2 picked" in (page.text_content("#obLabel") or ""), page.text_content("#obLabel")
            rows[1].click()
            page.wait_for_timeout(500)
            assert page.evaluate("Onboarding.state().picks") == 1, "unpicking kept the topic"
            # The whole tree is behind the search, a team included.
            page.fill("#obFind", "celtics")
            page.wait_for_timeout(500)
            assert page.query_selector("#obList .ob-row[data-label='Boston Celtics']"), \
                "the search did not find a team"
            page.fill("#obFind", "")
            page.wait_for_timeout(400)
            page.click("#obPrimary")
            page.wait_for_selector("[data-step='moments'] .ob-moment", timeout=5000)
            page.click(".ob-moment[data-id='coffee']")
            page.wait_for_timeout(300)
            assert page.is_visible(".ob-time[data-id='coffee']"), "a picked moment shows no time"
            page.click("#obPrimary")
            page.wait_for_timeout(500)
            if page.evaluate("Onboarding.state().steps.indexOf('alerts')") != -1:
                page.wait_for_selector("[data-step='alerts'] .ob-lock", timeout=5000)
                page.click("#obSecondary")
            page.wait_for_selector("[data-step='account'] #obEmail", timeout=5000)
            page.wait_for_timeout(400)
            assert page.is_hidden("#obSkip"), "the account step can be skipped"
            # The app's own sign-up (the owner, 12.2): email, a password, a
            # phone if they like, the Terms ticked.
            page.fill("#obEmail", "smoke@example.com")
            page.fill("#obPassword", "a-long-enough-password")
            # Every password field has its eye (§283), the door's too.
            page.click("[data-step='account'] .pw-eye[data-pw='obPassword']")
            assert page.get_attribute("#obPassword", "type") == "text", "the door's eye did not show the password"
            page.click("[data-step='account'] .pw-eye[data-pw='obPassword']")
            assert page.get_attribute("#obPassword", "type") == "password", "the door's eye did not hide it again"
            page.fill("#obPhone", "4155550142")
            assert page.input_value("#obPhone") == "(415) 555-0142", \
                "the phone field did not format what was typed into it"
            # Clickwrap (§228): an unticked box stops the step and says why.
            page.click("#obPrimary")
            page.wait_for_timeout(300)
            assert "terms" in (page.text_content("#obErr") or "").lower(), \
                "the account went ahead without the Terms box"
            page.check("#obTerms")
            page.click("#obPrimary")
            # Who are you? follows: the same form as Edit profile, hosted.
            page.wait_for_selector("#obProfileSlot #identityName", timeout=10000)
            page.wait_for_timeout(500)
            assert page.is_hidden("#obSkip"), "the profile step can be skipped"
            assert page.query_selector("#obProfileSlot #identityPic"), "no way to add a picture"
            # A number already on the account is not asked again (§950):
            # the sign-up's phone hides the profile's phone box.
            page.wait_for_function(
                "document.getElementById('identityPhoneField').hidden", timeout=5000)
            page.fill("#identityName", "Smoke Tester")
            page.fill("#identityHandle", "@Smoke.Tester")
            assert page.input_value("#identityHandle") == "smoketester", \
                "the handle field did not clean what was typed into it"
            page.click("#obPrimary")
            page.wait_for_function("document.querySelector('.screen.active').id === 'screen-myfam'",
                                   timeout=10000)
            assert page.evaluate("AUTH.authenticated"), "the account did not sign in"
            assert page.evaluate("profileNow && profileNow.handle") == "smoketester"
            # The form is back on its own screen, for Edit profile.
            page.wait_for_timeout(600)
            assert page.query_selector("#screen-identity .scroll > .entry-wrap"), \
                "the profile form did not go home"
            assert page.evaluate("localPrefs().intro") == "done"

        def the_tour_walks_the_app_and_can_be_skipped():
            """The first run ends in a tour of the real screens (§594): it
            opens by itself once sign-up's steps are done, every card can be
            skipped, Back goes back, a sheet opening part-way only pauses it,
            and once skipped it never comes back by itself."""
            # It waits behind anything else on screen. Signing up here also
            # raises "new followers", so the tour must not be up yet, and
            # comes once that is closed.
            page.wait_for_timeout(600)
            if page.evaluate("document.getElementById('followerOverlay').classList.contains('active')"):
                assert page.evaluate("document.getElementById('famTour').hidden"), \
                    "the tour opened on top of the new-followers popup"
                page.evaluate("closeFollowerPopup()")
            page.wait_for_selector("#famTour:not([hidden])", timeout=10000)
            page.wait_for_timeout(400)
            assert page.text_content("#tourTitle") == "Welcome to FAM", \
                "the tour did not open on its welcome"
            assert page.is_visible("#tourSkip"), "the first card cannot be skipped"
            seen = []
            for _ in range(4):
                page.click("#tourNext")
                page.wait_for_timeout(500)
                seen.append((page.text_content("#tourTitle"),
                             page.eval_on_selector(".screen.active", "e => e.id")))
                assert page.is_visible("#tourSkip"), f"no Skip on {seen[-1][0]!r}"
            assert ("Ask anything", "screen-home") in seen, \
                f"the tour never reached searchFAM's bar: {seen}"
            hole = page.eval_on_selector("#tourHole", "e => e.getBoundingClientRect().width")
            assert hole > 40, "the spotlight is not round the search bar"
            page.click("#tourBack")
            page.wait_for_timeout(500)
            assert page.text_content("#tourTitle") == seen[-2][0], "Back did not go back"
            page.evaluate("openLengthMenu()")
            page.wait_for_timeout(700)
            assert page.evaluate("document.getElementById('famTour').classList.contains('paused')"), \
                "the tour stayed on top of a sheet"
            page.evaluate("closeSheet ? closeSheet() : document.querySelectorAll("
                          "'.sheet-overlay.active').forEach(e => e.classList.remove('active'))")
            page.wait_for_timeout(700)
            assert not page.evaluate("document.getElementById('famTour').classList.contains('paused')"), \
                "the tour did not come back after the sheet closed"
            page.click("#tourSkip")
            page.wait_for_timeout(600)
            assert page.evaluate("document.getElementById('famTour').hidden"), "Skip left the tour up"
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-myfam", \
                "skipping the tour did not land on DailyFAM"
            assert page.evaluate("localPrefs().tour") == "done", "a skip was not remembered"
            page.evaluate("Tour.offerOnce()")
            page.wait_for_timeout(1500)
            assert page.evaluate("document.getElementById('famTour').hidden"), \
                "a skipped tour came back by itself"

        def dailyfams_header_is_the_wordmark_alone():
            """The owner took the magnifier away (§1050). The wordmark keeps
            its place and the header its height; Find, in the faces row, is
            the way to the Friends page."""
            ensure_account()
            page.evaluate("openMyFamTab()")
            page.wait_for_selector("#screen-myfam.active", timeout=10000)
            page.wait_for_selector("#myfamCircle [aria-label='Find friends']", timeout=10000)
            box = page.eval_on_selector("#screen-myfam .myfam-header", """h => {
                var r = h.getBoundingClientRect(), w = h.querySelector('.wordmark').getBoundingClientRect();
                return { height: r.height, buttons: h.querySelectorAll('button').length,
                         off: Math.abs((w.left + w.right) / 2 - (r.left + r.right) / 2),
                         up: w.top - r.top, down: r.bottom - w.bottom };
            }""")
            assert box["buttons"] == 0 and 47 <= box["height"] <= 49, box
            assert box["off"] <= 1 and box["up"] >= 0 and box["down"] >= 0, box
            page.click("#myfamCircle [aria-label='Find friends']")
            page.wait_for_timeout(1200)
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-friends", "Find did not open Friends"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def no_weekly_recap_pops_up():
            """The weekly recap popup is gone at the owner's direction.

            Checked as an absence because the failure it guards is the popup
            coming back: a recap that fires on the first open of a new week is
            an interruption in front of an app somebody opened to listen to
            something, and a rail is not.

            The follower popup is deliberately *not* in this net. "___ started
            following you" is an interruption somebody else caused and the
            listener wants; a summary of their own week is neither."""
            page.wait_for_timeout(1200)
            assert not page.query_selector("#recapOverlay"), \
                "the weekly recap popup came back"
            overlays = page.eval_on_selector_all(
                ".modal-overlay.active", "e => e.map(x => x.id)")
            unexpected = [o for o in overlays if o != "followerOverlay"]
            assert unexpected == [], f"something popped up unasked: {unexpected}"
            # And clear whatever is up, so the next behaviour is clickable.
            page.evaluate("closeFollowerPopup()")
            page.wait_for_timeout(300)

        def myfam():
            """One rail per signal, and the count comes from the code.

            Hard-coding it meant the number had to be edited by hand whenever a
            section moved, which is exactly when nobody remembers to. Explore
            New is checked by name because it is the one that has been removed
            from this page once already.
            """
            page.evaluate("openMyFamTab()")
            page.wait_for_selector(".feed-rail .seed-card", timeout=10000, state="attached")
            rails = page.eval_on_selector_all(".feed-section", "e => e.length")
            wanted = page.evaluate("HOME_RAILS")
            assert set(wanted) <= {k for k, _ in topics_mod.SECTIONS}, wanted
            assert rails == len(wanted), f"expected {len(wanted)} sections, saw {rails}"
            titles = page.eval_on_selector_all(".feed-title", "e => e.map(x => x.textContent)")
            # No "What users are searching" rail (10.5 packet #6), and since
            # the 11.3 packet no exploreFAM pill beside Made for you either.
            assert "What users are searching" not in titles, titles
            assert not page.query_selector("#myfamExploreBtn"), \
                "the exploreFAM pill is back beside Made for you"
            # Trending is second, in the slot Explore New used to hold. It was
            # last, where a row nobody scrolls to is a row nobody reads, and it
            # is the one rail here with a reason to be looked at *today*.
            assert any("Trending" in t for t in titles), \
                f"Trending is not on myFAM: {titles}"
            assert not any("Explore New" in t for t in titles), \
                f"Explore New is back on myFAM: {titles}"
            assert titles[1].strip() == "Trending", \
                f"Trending is not in the second slot: {titles}"
            # The order and the wording the personalisation packet asks for,
            # read off the page rather than off `topics.SECTIONS` - the point
            # of checking it here is that the interface has its own copy of
            # these strings (`SECTION_TITLE`) and the two have drifted before.
            # Two since §998 (the owner's screen reorganization): what you
            # missed, the most played and the friends' rail are off the page.
            assert [t.strip().replace("\n", " ") for t in titles[1:]] == [
                "Trending",
            ], f"the rails are not the ones the owner asked for: {titles}"
            # No rail ends in "View more" (§803): the eight tiles scroll
            # sideways and that is the whole rail.
            assert page.eval_on_selector_all(".feed-more", "e => e.length") == 0, \
                "a rail still ends in View more"

        def a_tile_is_a_headline_with_no_description():
            """The owner, 12.31.26: "Don't include the descriptions anymore.
            I think just have the headline" (§1027). Read off the drawn
            cards: every one has its title, and no tile's angle or subtitle
            is anywhere on the rails. And no clock on the page is UTC's.

            A build with no story pool behind it still has to say so: an
            empty rail with no explanation is the failure this rule exists
            to catch.
            """
            page.evaluate("openMyFamTab()")
            page.wait_for_selector(".feed-rail .seed-card", timeout=10000,
                                   state="attached")
            cards = page.eval_on_selector_all(
                "#myfamFeed .seed-card",
                """e => e.map(c => ({
                     title: (c.querySelector(".seed-card-title") || {}).textContent || "",
                     words: c.querySelector(".seed-card-body").textContent}))""")
            assert cards and all(c["title"].strip() for c in cards), cards[:3]
            said = page.evaluate(
                """() => Object.keys(myFamTopics).reduce(function(out, k){
                     var t = myFamTopics[k];
                     return out.concat([t.card_angle, t.angle, t.subtitle]);
                   }, []).filter(function(a){ return a && a.length > 20; })""")
            for c in cards:
                assert "UTC" not in c["words"], c
                drawn = [a for a in said if a.lower() in c["words"].lower()]
                assert not drawn, f"a tile still draws its description: {drawn[:2]}"
            if page.evaluate("() => Object.keys(myFamTopics).some(k => myFamTopics[k].angle)"):
                return
            # No pool on this build. Then the rail that is *only* the pool has
            # to be empty and has to say why - never "nothing is trending".
            empties = page.eval_on_selector_all(
                "#myfamFeed .feed-empty", "e => e.map(x => x.textContent.trim())")
            assert empties, (
                "this build has no live stories and no rail says so - either "
                "the pool reached the page without angles, or an empty rail "
                "is being drawn silently")
            assert not any("nothing is trending" in e.lower()
                           or "nothing is happening" in e.lower()
                           for e in empties), (
                f"an empty rail made a claim about the world: {empties}")

        def a_cold_start_rail_does_not_claim_to_be_personal():
            """"Made for you" is a claim, and a stranger has not earned it.

            A fresh viewer of this page has no account, no chosen interests
            and nothing played, so the first rail is ranked from what FAM's
            listeners play - real, and not theirs. The tiles stay; the
            heading stops claiming they were chosen for somebody the app has
            never met. Checked against whichever state this build is in,
            because the fixture build ships a feed and the live build starts
            empty - neither branch is a skip.
            """
            page.evaluate("openMyFamTab()")
            page.wait_for_selector(".feed-rail .seed-card", timeout=10000,
                                   state="attached")
            source = page.evaluate("() => myfamTasteSource")
            heading = page.eval_on_selector(
                "#myfamFeed .feed-section .feed-title", "e => e.textContent")
            if source == "startup":
                assert "Start here" in heading, heading
                assert "Made for you" not in heading, heading
                # The point of the exercise: it is filled, not explained away.
                cards = page.eval_on_selector_all(
                    "#myfamFeed .feed-section:first-child .seed-card"
                    " .seed-card-title", "e => e.length")
                assert cards >= 4, f"a cold start's first rail had {cards} tiles"
            else:
                assert "Made for you" in heading, heading

        def your_playlists_lead_dailyfam():
            """The shortcut grid at the top of dailyFAM (§998, §1045), its
            chips and every state it has: loading, some, none, failed, a
            guest. A tile opens its playlist and plays nothing."""
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(900)
            order = page.evaluate("""() => ['myfamCircle', 'homeMixes', 'myfamFeed'].map(
                id => document.getElementById(id).getBoundingClientRect().top)""")
            assert order == sorted(order), f"the page is out of order: {order}"
            assert not page.query_selector("#goDeeperBlock"), "Pick up is back on dailyFAM"
            pressed = """() => Array.from(document.querySelectorAll('#homeMixes .hg-chip'))
                .map(c => c.textContent + ':' + c.getAttribute('aria-pressed'))"""
            assert page.evaluate(pressed) == ["All:true", "Playlists:false", "Categories:false"], page.evaluate(pressed)
            page.evaluate("""() => {
                window.__hm = { mixes: mixes, state: homeMixesState, auth: AUTH.authenticated };
                AUTH.authenticated = true; homeMixesReq++;
                homeMixesState = 'ready';
                mixes = [5,2,1,4,3,6,7,8,9,10].map(n => ({ id: 'hm' + n, items: [], top: n > 4 ? 0 : n, created_at: n,
                    name: n === 1 ? 'A playlist whose name is a great deal longer than two lines of its tile will hold, whatever it is called' : 'Mix ' + n }));
                paintHomeMixes(); }""")
            tiles = lambda: page.eval_on_selector_all(  # noqa: E731
                "#homeMixes .hg-tile:not(.cat)", "e => e.map(x => x.dataset.mix || '')")
            assert tiles() == ["hm1", "hm2", "hm3", "hm4"], tiles()
            assert not page.query_selector("#homeMixes .hg-wide"), "All holds more than its tiles"
            box = page.evaluate("""() => { var e = document.querySelectorAll('#homeMixes .hg-tile');
                var r = Array.from(e).map(x => x.getBoundingClientRect()), n = e[0].querySelector('.hg-name');
                var chip = document.querySelector('#homeMixes .hg-chip'), c = chip.getBoundingClientRect();
                var mid = c.left + c.width / 2, at = y => document.elementFromPoint(mid, y);
                return { square: r[0].top === r[1].top && r[2].top === r[3].top && r[2].top > r[0].bottom,
                         gap: [r[1].left - r[0].right, r[2].top - r[0].bottom].map(Math.round),
                         low: r.some(x => x.height < 46),
                         pic: Array.from(document.querySelectorAll('#homeMixes .hg-art')).every(
                             x => x.getBoundingClientRect().width === 46 && x.getBoundingClientRect().height >= 46),
                         said: e[1].getAttribute('aria-label'),
                         lines: Math.round(n.clientHeight / parseFloat(getComputedStyle(n).lineHeight)),
                         chip: at(c.top - 6) === chip && at(c.bottom + 6) === chip && c.height + 12 >= 42,
                         under: Math.round(r[0].top - c.bottom),
                         wide: document.documentElement.scrollWidth > innerWidth }; }""")
            assert box["square"] and box["gap"] == [8, 8] and not box["low"] and box["lines"] == 2, box
            assert box["chip"] and box["under"] == 8 and not box["wide"], box
            assert box["pic"] and box["said"] == "Open playlist Mix 2", box
            # Larger text: one column before a name's words split (§1045).
            across = """scale => { const g = document.querySelector('#homeMixes .hg-grid');
                g.style.fontSize = 13 * scale + 'px';
                const n = getComputedStyle(g).gridTemplateColumns.split(' ').length;
                g.style.fontSize = ''; return n; }"""
            assert [page.evaluate(across, s) for s in (1, 1.7)] == [2, 1], "the columns do not follow the text's size"
            # In a computer's window the app is a phone 312 wide: still two
            # (§1051, one long column pushed the stories off the page).
            size = page.viewport_size
            page.set_viewport_size({"width": 1440, "height": 900})
            wide = page.evaluate("""() => { const g = document.querySelector('#homeMixes .hg-grid');
                return { cols: getComputedStyle(g).gridTemplateColumns.split(' ').length,
                    over: g.scrollWidth - g.clientWidth,
                    cut: Array.from(g.querySelectorAll('.hg-name')).slice(1).filter(n => n.scrollHeight > n.clientHeight + 1).length }; }""")
            page.set_viewport_size(size)
            assert wide == {"cols": 2, "over": 0, "cut": 0}, wide
            # Only what differs is drawn again: the same tiles, and the
            # keyboard's place on one of them, through a change beside it.
            kept = page.evaluate("""() => { const at = () => Array.from(document.querySelectorAll('#homeMixes .hg-tile'));
                const was = at(); was[0].focus(); paintHomeMixes();
                const same = at().every((x, i) => x === was[i]);
                const m = mixes.filter(x => x.id === 'hm2')[0]; m.name = 'Renamed'; paintHomeMixes();
                const now = at(), out = { same: same, others: now[0] === was[0] && now[2] === was[2],
                    renamed: now[1] !== was[1] && now[1].textContent === 'Renamed',
                    focus: document.activeElement === now[0] };
                m.name = 'Mix 2'; paintHomeMixes(); was[0].blur(); return out; }""")
            assert all(kept.values()), kept
            # Today's date (§1026) at the right of the chips, on no tile; the
            # longest day of the year is never cut, nor the page widened.
            said = page.evaluate("""() => { var d = new Date();
                var all = document.querySelectorAll('#homeMixes .hm-date'), x = all[0];
                var words = x.textContent.replace(/\u00a0/g, ' ');
                var want = ['weekday', 'month', 'day'].map(k => d.toLocaleDateString('en-US',
                    { [k]: k === 'day' ? 'numeric' : 'long' })).join(' ');
                x.textContent = todayWords(new Date(2026, 8, 30, 12));
                var row = document.querySelector('#homeMixes .hg-chips').getBoundingClientRect(), r = x.getBoundingClientRect();
                return { count: all.length, same: words === want, words: words, cut: x.scrollWidth > x.clientWidth,
                         right: Math.abs(r.right - row.right) < 1,
                         wide: document.documentElement.scrollWidth > innerWidth }; }""")
            assert said["count"] == 1 and said["same"] and said["right"], said
            assert not said["cut"] and not said["wide"], said
            page.evaluate("paintHomeMixes()")
            assert page.evaluate("""() => { const was = todayWords; todayWords = () => 'Friday January 1';
                paintHomeMixes(); const got = document.querySelector('#homeMixes .hm-date').textContent;
                todayWords = was; paintHomeMixes(); return got; }""") == "Friday January 1", "the date never turns"
            # Playlists: up to eight, the rest of them newest first, then the
            # way to them all. The chip keeps the keyboard, and All is a tap back.
            page.focus('#homeMixes .hg-chip[data-show="mixes"]')
            page.keyboard.press("Enter")
            assert tiles() == ["hm1", "hm2", "hm3", "hm4", "hm10", "hm9", "hm8", "hm7"], tiles()
            assert page.evaluate(pressed) == ["All:false", "Playlists:true", "Categories:false"]
            assert page.evaluate("document.activeElement.dataset.show") == "mixes", "the chip lost the keyboard"
            assert page.eval_on_selector("#homeMixes .hg-wide.all", "e => e.getBoundingClientRect().height") >= 44
            page.evaluate("mixes = mixes.filter(m => m.top === 1 || m.top === 2); paintHomeMixes()")
            assert tiles() == ["hm1", "hm2"], tiles()
            page.evaluate("homeMixesState = 'failed'; mixes = []; paintHomeMixes()")
            assert page.is_visible("#homeMixes .hg-wide.all"), "See all playlists went with the failure"
            page.click('#homeMixes .hg-chip[data-show="all"]')
            assert not page.query_selector("#homeMixes .hg-tile[data-mix]"), "tiles are drawn over a failure"
            assert "could not load" in page.text_content("#homeMixes .hg-wide.err")
            page.evaluate("homeMixesState = 'ready'; paintHomeMixes()")
            words = page.eval_on_selector_all("#homeMixes .hg-grid button:not(.cat)", "e => e.map(x => x.textContent.trim())")
            assert words == ["Create your first playlist"], words
            page.evaluate("homeMixesState = 'wait'; paintHomeMixes()")
            assert page.eval_on_selector_all("#homeMixes .hg-tile.wait", "e => e.length") == 4
            page.evaluate("AUTH.authenticated = false; homeMixesState = 'guest'; paintHomeMixes()")
            page.click("#homeMixes .hg-wide.make")
            page.wait_for_timeout(200)
            assert page.query_selector("#guestGateOverlay.active"), "a guest's Create your first playlist opens nothing"
            page.evaluate("closeGuestGate()")
            page.evaluate("""() => { AUTH.authenticated = window.__hm.auth; mixes = window.__hm.mixes;
                homeMixesState = window.__hm.state; showHomeGrid('mixes'); }""")
            page.click("#homeMixes .hg-wide.all")
            page.wait_for_timeout(500)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-playfam", "See all opened something else"
            assert page.evaluate("playfamTab") == "mixes", "See all playlists did not open Playlists"
            page.evaluate("showHomeGrid('all'); openMyFamTab()")
            page.wait_for_timeout(400)

        def categories_open_explore_from_dailyfam():
            """The categories in the grid (§1046): which, how many, every
            state; a tap opens Explore on that one, « and the drag from the
            left edge come back to where the page was; the tab still opens on
            Playlists."""
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(900)
            page.evaluate("""() => {
                window.__hc = { mixes: mixes, state: homeMixesState, auth: AUTH.authenticated,
                    cats: catData, kept: homeCatsKept, cs: homeCatsState, page: catPage, fetch: window.fetch, take: takeMixes };
                AUTH.authenticated = true; homeMixesReq++; catDataReq++; homeMixesState = 'ready';
                mixes = [1,2,3,4].map(n => ({ id: 'hm' + n, items: [], top: n, created_at: n, name: 'Mix ' + n }));
                const held = mixes; takeMixes = () => { mixes = held; };
                const mine = [{ id: 'nfl', label: 'NFL', facet: 'sports', icon: 'football', children: [], today: 0 },
                              { id: 'money', label: 'Money & markets', facet: 'money', icon: 'chart', children: [], today: 0 }];
                window.__answer = { facets: __hc.cats.facets, all: [], mine: mine, saved: true };
                window.fetch = function(u, o){
                    const say = d => Promise.resolve(new Response(JSON.stringify(d), { status: 200 }));
                    if(u === '/api/categories') return say(__answer);
                    if(u === '/api/categories/mine'){
                        __answer = Object.assign({}, __answer, { mine: JSON.parse(o.body).categories.map(id =>
                            Object.assign({ facet: id }, __answer.mine.concat(__answer.facets).filter(c => c.id === id)[0])) });
                        return say({});
                    }
                    return __hc.fetch.apply(window, arguments);
                };
                catPage = { root: '', node: '', episodes: [], empty: '' };
                takeCategories(__answer); }""")
            cats = lambda: page.eval_on_selector_all(  # noqa: E731
                "#homeMixes .hg-tile.cat", "e => e.map(x => (x.dataset.cat || 'friends') + (x.querySelector('.cat-star') ? '*' : ''))")
            assert cats() == ["friends", "nfl*", "money*", "sports"], cats()
            look = page.evaluate("""() => { const t = document.querySelector('#homeMixes [data-cat="nfl"]'),
                a = t.querySelector('.hg-art'), s = document.querySelector('#homeMixes [data-cat="sports"]');
                return { said: t.getAttribute('aria-label'), plain: s.getAttribute('aria-label'),
                    tone: getComputedStyle(a).backgroundColor, words: t.querySelector('.hg-words').innerText.split('\\n'),
                    drawn: !!a.querySelector('svg'),
                    high: Array.from(document.querySelectorAll('#homeMixes .hg-tile')).map(x => x.getBoundingClientRect().height) }; }""")
            assert look["said"] == "Open NFL in Explore, following" and look["plain"] == "Open Sport in Explore", look
            assert look["tone"] == "rgb(86, 64, 47)" and look["words"] == ["NFL", "TOP 10"] and look["drawn"], look
            assert set(look["high"]) == {46}, look
            page.evaluate("mixes.pop(); paintHomeMixes()")
            assert len(cats()) == 5, f"an odd number of playlists leaves a hole: {cats()}"
            page.click('#homeMixes .hg-chip[data-show="cats"]')
            assert len(cats()) == 8 and not page.query_selector("#homeMixes [data-mix]"), cats()
            assert page.text_content("#homeMixes .hg-wide.all") == "Explore"
            page.evaluate("showHomeGrid('all'); AUTH.authenticated = false; paintHomeMixes()")
            assert cats() == ["friends", "sports", "business", "money"], f"a guest's: {cats()}"
            # Waiting holds the places; a failure draws nothing and says
            # nothing; what this device last heard stands in for both.
            page.evaluate("""() => { AUTH.authenticated = true; mixes = []; homeMixesState = 'wait';
                catData = homeCatsKept = null; homeCatsState = 'wait'; paintHomeMixes(); }""")
            assert page.eval_on_selector_all("#homeMixes .hg-tile.wait", "e => e.length") == 7
            page.evaluate("homeMixesState = 'ready'; homeCatsState = 'failed'; paintHomeMixes()")
            assert page.eval_on_selector_all("#homeMixes .hg-grid > *", "e => e.length") == 2 and cats() == ["friends"], cats()
            page.evaluate("homeCatsKept = __answer; paintHomeMixes()")
            assert len(cats()) == 4, "the last answer does not stand in"
            page.evaluate("""() => { mixes = [1,2,3,4].map(n => ({ id: 'hm' + n, items: [], top: n, created_at: n, name: 'Mix ' + n }));
                const held = mixes; takeMixes = () => { mixes = held; }; takeCategories(__answer);
                document.querySelector('#screen-myfam > .scroll').scrollTop = 12; }""")
            where = """() => ({ on: document.querySelector('.screen.active').id, page: playfamTab, pick: catPage.root,
                shown: document.getElementById('explorePick').textContent.trim(),
                back: document.getElementById('playfamBack').checkVisibility(),
                tab: document.querySelector('.screen.active .tab.active').dataset.tab,
                top: document.querySelector('#screen-myfam > .scroll').scrollTop })"""
            top = page.evaluate(where)["top"]
            for again in (False, True):
                # The one already picked opens too, from the Playlists page.
                if again:
                    page.evaluate("showPlayfamTab('mixes')")
                page.click('#homeMixes [data-cat="sports"]')
                page.wait_for_timeout(600)
                got = page.evaluate(where)
                assert got["on"] == "screen-playfam" and got["page"] == "categories" and got["pick"] == "sports", (again, got)
                assert got["shown"].startswith("Sport") and got["back"] and got["tab"] == "playfam", (again, got)
                if again:
                    at = page.eval_on_selector("#screen-playfam", "e => { const r = e.getBoundingClientRect();"
                                               " return { x: r.left, y: r.top + 24, w: r.width }; }")
                    page.mouse.move(at["x"] + 6, at["y"])
                    page.mouse.down()
                    page.mouse.move(at["x"] + at["w"] * 0.7, at["y"], steps=8)
                    page.mouse.up()
                else:
                    # Followed here, it is a starred tile there, with no reload.
                    page.click("#catPanel .cat-follow")
                    page.click("#playfamBack")
                page.wait_for_timeout(700)
                got = page.evaluate(where)
                assert got["on"] == "screen-myfam" and got["tab"] == "myfam" and got["top"] == top, (again, got, top)
                assert "sports*" in cats(), cats()
            # What friends are listening to, one of the eight (§1048). Its
            # list lands under the finger and a row plays on a tap: the
            # second of a double tap reaches none (§1051).
            panel = "getComputedStyle(document.getElementById('catPanel')).pointerEvents"
            assert page.evaluate("document.querySelector('#homeMixes .hg-tile.friends').click(), " + panel) == "none"
            page.wait_for_timeout(600)
            assert page.evaluate(panel) == "auto", "Explore's rows stay dead"
            got = page.evaluate(where)
            assert got["pick"] == "friends" and got["shown"].startswith("What your friends") and got["back"], got
            page.click("#playfamBack")
            page.wait_for_timeout(500)
            page.click('#homeMixes .hg-chip[data-show="cats"]')
            page.click("#homeMixes .hg-wide.all")
            page.wait_for_timeout(500)
            got = page.evaluate(where)
            assert got["page"] == "categories" and got["pick"] == "" and got["back"], got
            page.evaluate("openPlayFAM()")
            page.wait_for_timeout(500)
            got = page.evaluate(where)
            assert got["page"] == "mixes" and not got["back"], f"the tab: {got}"
            page.evaluate("""() => { window.fetch = __hc.fetch; takeMixes = __hc.take; AUTH.authenticated = __hc.auth;
                mixes = __hc.mixes; homeMixesState = __hc.state; catDataReq++; catData = __hc.cats;
                homeCatsKept = __hc.kept; homeCatsState = __hc.cs; catPage = __hc.page;
                try { localStorage.removeItem('famLastCategories'); } catch(e){}
                renderExplorePick(); showHomeGrid('all'); openMyFamTab(); }""")
            page.wait_for_timeout(400)

        def the_categories_survive_a_bad_answer():
            """The grid's categories through the real request (§1046): held
            places while it is out, the kept copy drawn and named, nothing on
            a failure and asked again by the chip; a refused follow taken
            back; a follow out at sign-out touches nobody else's; the tab's
            dot goes only when the playlists are looked at."""
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(900)
            page.evaluate("""() => {
                window.__hc = { mixes: mixes, state: homeMixesState, auth: AUTH.authenticated, cats: catData, kept: homeCatsKept,
                    cs: homeCatsState, page: catPage, fetch: window.fetch, take: takeMixes, fresh: freshMixes, seen: mixDotSeenHere,
                    epoch: authEpoch };
                AUTH.authenticated = true; homeMixesReq++; homeMixesState = 'ready'; mixes = [];
                takeMixes = () => {};
                window.__answer = { facets: catData.facets, all: [], saved: true,
                    mine: [{ id: 'nfl', label: 'NFL', facet: 'sports', icon: 'football', children: [], today: 0 }] };
                window.__out = [];
                window.fetch = function(u, o){
                    if(u === '/api/categories' || u === '/api/categories/mine' || String(u).indexOf('/api/explore/ranked') === 0)
                        return new Promise((yes, no) => __out.push({ u: u, no: () => no(new TypeError('gone')),
                            say: (d, s) => yes(new Response(JSON.stringify(d), { status: s || 200 })) }));
                    return __hc.fetch.apply(window, arguments);
                };
                // The last one asked: an older answer is ignored.
                window.__take = u => { const i = __out.map(x => x.u.split('?')[0]).lastIndexOf(u); return __out.splice(i, 1)[0]; };
                try { localStorage.removeItem('famLastCategories'); } catch(e){}
                catPage = { root: '', node: '', episodes: [], empty: '' };
                catData = homeCatsKept = null; loadMyCategories(); }""")
            tiles = lambda q: page.eval_on_selector_all("#homeMixes " + q, "e => e.length")  # noqa: E731
            cats = lambda: page.eval_on_selector_all(  # noqa: E731
                "#homeMixes .hg-tile.cat", "e => e.map(x => (x.dataset.cat || 'friends') + (x.querySelector('.cat-star') ? '*' : ''))")
            assert tiles(".wait") == 3 and cats() == ["friends"], "no places held while the categories are asked for"
            page.evaluate("__take('/api/categories').no()")
            page.wait_for_timeout(60)
            assert tiles(".wait") == 0 and cats() == ["friends"], "a failure is not the playlists alone"
            page.click('#homeMixes .hg-chip[data-show="cats"]')
            assert page.evaluate("__out.length") == 1 and tiles(".wait") == 8, "the chip does not ask again"
            page.evaluate("__take('/api/categories').say(__answer)")
            page.wait_for_timeout(60)
            assert cats()[0] == "nfl*", cats()
            # The next open: what this device last heard, at once, by name.
            page.evaluate("showHomeGrid('all'); catData = homeCatsKept = null; loadMyCategories()")
            assert cats()[1] == "nfl*", f"the kept copy is not drawn: {cats()}"
            page.evaluate("freshMixes = { ids: ['x'], edition: 'smoke-1038' }; mixDotSeenHere = ''; localStorage.removeItem(MIX_DOT_SEEN); drawMixDot()")
            dot = lambda: page.evaluate("mixDotSeen() !== 'smoke-1038'")  # noqa: E731
            page.click('#homeMixes [data-cat="nfl"]')
            page.wait_for_timeout(100)
            page.evaluate("__take('/api/explore/ranked').say({ episodes: [], saved: true })")
            page.wait_for_timeout(700)
            assert page.text_content("#explorePick .ex-pick").strip() == "NFL", page.text_content("#explorePick")
            assert "NFL" in page.text_content("#catPanel") and "nfl" not in page.text_content("#catPanel"), page.text_content("#catPanel")
            assert dot(), "arriving on Explore cleared the playlists' dot"
            page.evaluate("__take('/api/categories').say(__answer)")
            page.wait_for_timeout(60)
            assert page.query_selector("#catPanel .cat-follow"), "no Follow once the categories came"
            page.focus("#pfTabCats")
            page.keyboard.press("ArrowLeft")
            assert not dot(), "turning to Playlists by the keys leaves the dot"
            # Refused: the tile goes back too.
            # The tree is some 70 KB: dailyFAM asks again only when what it
            # holds is old (§1051).
            asked = "__out.filter(x => x.u === '/api/categories').length"
            page.evaluate("__out = []; openMyFamTab()")
            page.wait_for_timeout(100)
            assert page.evaluate(asked) == 0, "dailyFAM read the whole tree again"
            page.evaluate("catDataAt -= CATEGORIES_FRESH_MS + 1; openPlayFAM(); __out = []; openMyFamTab()")
            page.wait_for_timeout(100)
            assert page.evaluate(asked) == 1, "categories never read again on dailyFAM"
            page.evaluate("__out = []; openHomeCategory('sports')")
            page.wait_for_timeout(100)
            page.evaluate("__take('/api/explore/ranked').say({ episodes: [], saved: true })")
            page.wait_for_timeout(700)
            page.click("#catPanel .cat-follow")
            page.click("#playfamBack")
            assert "sports*" in cats(), cats()
            page.evaluate("__take('/api/categories/mine').say({ detail: 'No' }, 400)")
            page.wait_for_timeout(60)
            assert "sports*" not in cats() and "nfl*" in cats(), f"a refused follow keeps its star: {cats()}"
            # Out at sign-out: the next person's are theirs.
            page.evaluate("openHomeCategory('sports')")
            page.wait_for_timeout(100)
            page.evaluate("__take('/api/explore/ranked').say({ episodes: [], saved: true })")
            page.wait_for_timeout(700)
            page.click("#catPanel .cat-follow")
            page.evaluate("""() => { authEpoch++; catFollowBusy = false;
                takeCategories(Object.assign({}, __answer, { mine: [{ id: 'f1', label: 'Formula 1', facet: 'sports', icon: 'flag' }] }));
                __take('/api/categories/mine').no(); }""")
            page.wait_for_timeout(60)
            assert cats()[1] == "f1*" and "nfl*" not in cats(), f"the last person's categories: {cats()}"
            page.evaluate("""() => { window.fetch = __hc.fetch; takeMixes = __hc.take; AUTH.authenticated = __hc.auth;
                mixes = __hc.mixes; homeMixesState = __hc.state; catDataReq++; catReq++; catData = __hc.cats; authEpoch = __hc.epoch;
                homeCatsKept = __hc.kept; homeCatsState = __hc.cs; catPage = __hc.page;
                freshMixes = __hc.fresh; mixDotSeenHere = __hc.seen; drawMixDot();
                try { localStorage.removeItem('famLastCategories'); localStorage.removeItem(MIX_DOT_SEEN); } catch(e){}
                renderExplorePick(); showHomeGrid('all'); openMyFamTab(); }""")
            page.wait_for_timeout(400)

        def dailyfam_has_a_door_to_search():
            """The search bar on dailyFAM (§1047): it stands between the grid
            and the rest, says searchFAM's own words, holds none, opens
            searchFAM with the caret in its box; its mic opens it listening,
            and is not there where speech cannot be read."""
            page.evaluate("""() => { openMyFamTab();
                window.__sr = { a: window.SpeechRecognition, b: window.webkitSpeechRecognition };
                window.SpeechRecognition = window.webkitSpeechRecognition = function(){ };
                SpeechRecognition.prototype.start = function(){ this.onstart && this.onstart(); };
                SpeechRecognition.prototype.stop = SpeechRecognition.prototype.abort = function(){ };
                paintVoiceMic(); }""")
            page.wait_for_timeout(700)
            got = page.evaluate("""() => { const r = q => document.querySelector(q).getBoundingClientRect();
                const bar = r('#homeSearch'), ask = r('.hg-ask'), mic = r('#homeSearchMic'), next = document.querySelector('#myfamFeed').firstElementChild;
                return { over: bar.top - r('#homeMixes').bottom, after: next.getBoundingClientRect().top >= bar.bottom,
                    high: bar.height, taps: [ask.height, mic.height, mic.width], whole: ask.width + mic.width + 2 - bar.width,
                    words: document.getElementById('homeSearchWords').textContent,
                    same: document.getElementById('homeSearchWords').textContent === document.getElementById('searchInput').placeholder,
                    names: Array.from(document.querySelectorAll('#homeSearch button')).map(b => b.getAttribute('aria-label')),
                    typed: document.querySelectorAll('#homeSearch input, #homeSearch textarea').length }; }""")
            assert got["over"] == 12 and got["after"] and got["high"] >= 46 and min(got["taps"]) >= 44, got
            assert abs(got["whole"]) < 1 and got["same"] and got["words"] and not got["typed"], got
            assert got["names"] == ["Search FAM", "Search by voice"], got
            where = """() => ({ on: document.querySelector('.screen.active').id, caret: document.activeElement.id,
                voice: !document.getElementById('voiceSearch').hidden, listening: VOICE.listening,
                tab: document.querySelector('.screen.active .tab.active').dataset.tab })"""
            page.click(".hg-ask")
            assert page.evaluate(where) == {"on": "screen-home", "caret": "searchInput", "voice": False,
                                            "listening": False, "tab": "home"}, page.evaluate(where)
            # The second of a double tap lands on a trending search or a
            # bubble, and a trending search plays on a tap.
            live = """() => ['.trend-searches', '.fam-controls'].map(q =>
                getComputedStyle(document.querySelector('#screen-home ' + q)).pointerEvents).join()"""
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(500)
            page.evaluate("document.getElementById('searchInput').value = 'half typed'")
            assert page.evaluate("document.querySelector('.hg-ask').click(), (%s)()" % live) == "none,none"
            assert page.input_value("#searchInput") == "half typed" and page.evaluate("stack.join()") == "home"
            page.wait_for_timeout(600)
            assert page.evaluate(live) == "auto,auto", "the trending searches stay dead"
            # Words in the box: the mic opens the box, as searchFAM has none then.
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(500)
            page.click("#homeSearchMic")
            assert page.evaluate(where)["caret"] == "searchInput" and not page.evaluate(where)["voice"]
            page.evaluate("document.getElementById('searchInput').value = ''; paintSearchBar(); openMyFamTab()")
            page.wait_for_timeout(500)
            page.click("#homeSearchMic")
            page.wait_for_timeout(400)
            got = page.evaluate(where)
            assert got["on"] == "screen-home" and got["voice"] and got["listening"], got
            page.evaluate("closeVoiceSearch('quiet')")
            assert page.evaluate(where)["on"] == "screen-home", "the voice sheet's X left searchFAM"
            page.evaluate("""() => { window.SpeechRecognition = window.webkitSpeechRecognition = undefined;
                paintVoiceMic(); openMyFamTab(); }""")
            page.wait_for_timeout(500)
            assert not page.is_visible("#homeSearchMic"), "a mic where speech cannot be read"
            page.evaluate("""() => { window.SpeechRecognition = __sr.a; window.webkitSpeechRecognition = __sr.b;
                paintVoiceMic(); }""")

        def dailyfam_keeps_its_spacing():
            """The landing page's gaps, measured (§1044): 16 over the strip
            and over what has no heading, 20 over a rail's heading, 10 from
            it to the rail, faces 52, and no name cut on its left."""
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(700)
            got = page.evaluate("""() => {
                const feed = document.getElementById('myfamFeed'), kept = feed.innerHTML;
                const box = e => e.getBoundingClientRect(), $ = q => feed.querySelector(q);
                const gap = (a, b) => Math.round((box(b).top - box(a).bottom) * 10) / 10;
                const over = document.getElementById('homeSearch'), out = {};
                const rail = '<div class="feed-section"><div class="feed-head"><div class="feed-title">T</div>'
                    + '<button class="feed-playall">Play all</button></div><div class="feed-rail"><p>x</p></div></div>';
                feed.innerHTML = '<div class="team-strip"><div class="team-strip-h">S</div>'
                    + '<div class="team-rail"><p>x</p></div></div>' + rail + rail;
                const heads = feed.querySelectorAll('.feed-title'), rails = feed.querySelectorAll('.feed-rail');
                out.strip = gap(over, $('.team-strip-h'));
                out.heading = gap($('.team-strip'), heads[0]);
                out.rail = gap($('.feed-playall'), rails[0]);
                out.next = gap(rails[0], heads[1]);
                feed.innerHTML = '<div class="sample-note">N</div>' + rail;
                out.note = gap(over, $('.sample-note')); out.underNote = gap($('.sample-note'), $('.feed-title'));
                feed.innerHTML = '<div class="feed-empty">E</div>'; out.failed = gap(over, $('.feed-empty'));
                feed.innerHTML = '<div class="feed-section"><div class="section-kicker">L</div></div>';
                out.loading = gap(over, $('.section-kicker'));
                feed.innerHTML = kept;
                const me = yfMe; yfMe = yfMe || { name: 'Jordan Lee', handle: 'jordan', avatar: '', stories: [] };
                paintMyFamCircle();
                const ring = document.querySelector('#myfamCircle .yf-ring');
                out.face = box(ring).width;
                out.nameRoom = box(ring).left - box(document.querySelector('#myfamCircle .yf-friends')).left;
                yfMe = me; paintMyFamCircle();
                return out; }""")
            want = {"strip": 16, "heading": 20, "rail": 10, "next": 20, "note": 16,
                    "underNote": 20, "failed": 16, "loading": 16, "face": 52}
            assert {k: got[k] for k in want} == want, got
            assert got["nameRoom"] >= 6, got

        def an_unfinished_episode_carries_on_from_the_history():
            """Recently listened on yourFAM (§998) opens the history, whose
            unfinished rows say how much is left and play on from there."""
            page.evaluate("""() => { navigate('history'); historyTab = ''; historyItems = [
                { query: 'half heard', title: 'Half heard', minutes: 3, surface: 'myfam',
                  at: Date.now() / 1000 - 60, seconds: 60, duration: 100, episode: 'k@1', context: '' },
                { query: 'all heard', title: 'All heard', minutes: 3, surface: 'myfam',
                  at: Date.now() / 1000 - 90, seconds: 0, duration: 0, episode: 'k@2', context: '' },
                { query: 'begun in explore', title: 'Begun in Explore', minutes: 3, surface: 'explore',
                  at: Date.now() / 1000 - 95, seconds: 30, duration: 90, episode: 'k@3', context: '' }];
                renderHistory(); }""")
            page.wait_for_timeout(200)
            rows = page.eval_on_selector_all("#histBody .sv-row",
                "e => e.map(x => [x.querySelector('.sv-meta').textContent, x.querySelectorAll('.hist-bar').length])")
            assert rows[0][0].startswith("0:40 LEFT") and rows[0][1] == 1, rows
            assert rows[1][0].startswith("3 MIN") and rows[1][1] == 0, rows
            assert rows[2][0].startswith("1:00 LEFT") and rows[2][0].endswith("Explore & more"), rows
            seek = page.evaluate("""() => { var real = generate, got = []; generate = function(key){ got.push(pendingResumeSeek);
                  replays.push([!!TOPICS[key].cachedOnly, historySurface(TOPICS[key])]); }, replays = [];
                try { playHistory(0); playHistory(1); playHistory(2); } finally { generate = real; }
                pendingResumeSeek = null; return { got: got, replays: replays }; }""")
            assert seek["got"] == [{"query": "half heard", "minutes": 3, "at": 60}, None,
                                   {"query": "begun in explore", "minutes": 3, "at": 30}], seek
            # One begun in Explore stays a replay, and is not written down (§1003).
            assert seek["replays"] == [[False, "myfam"], [False, "myfam"], [True, ""]], seek
            page.evaluate("goBack()")
            page.wait_for_timeout(300)

        def myfam_header_stays_put():
            """The wordmark, messages and the length control do not scroll
            with the rails (§127): they sit outside the scroller."""
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(1200)
            inside = page.evaluate(
                "() => !!document.querySelector('#screen-myfam .scroll .myfam-header')")
            assert not inside, "myFAM's header is inside the scrolling area"
            top_before = page.eval_on_selector(
                "#screen-myfam .myfam-header", "e => e.getBoundingClientRect().top")
            page.evaluate("document.querySelector('#screen-myfam .scroll').scrollTop = 600")
            page.wait_for_timeout(150)
            top_after = page.eval_on_selector(
                "#screen-myfam .myfam-header", "e => e.getBoundingClientRect().top")
            page.evaluate("document.querySelector('#screen-myfam .scroll').scrollTop = 0")
            assert abs(top_after - top_before) < 1, \
                f"the header moved from {top_before} to {top_after} on scroll"

        def the_loading_screen_can_be_cancelled():
            """A mis-tap used to hold the whole app behind the loading screen
            until audio started (§127). The X takes it down and goes back."""
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(500)
            page.evaluate(
                """() => {
                    var real = window.fetch;
                    window.__famRealFetch = real;
                    window.fetch = function(u, o){
                        if(String(u).indexOf("/api/audio") === 0){
                            return new Promise(function(){});   // never answers
                        }
                        return real(u, o);
                    };
                }""")
            page.evaluate("""() => {
                TOPICS['cancel_probe'] = { title: 'Cancel probe', source: 'myFAM',
                    caption: '', prompt: 'why do bonds move', titleOverridden: true };
                generate('cancel_probe');
            }""")
            page.wait_for_timeout(300)
            assert page.eval_on_selector("#famLoading", "e => e.classList.contains('active')"), \
                "the loading screen did not show"
            page.click("#famLoadingCancel")
            page.wait_for_timeout(300)
            assert not page.eval_on_selector(
                "#famLoading", "e => e.classList.contains('active')"), \
                "the X did not take the loading screen down"
            assert not page.eval_on_selector(
                "#screen-player", "e => e.classList.contains('active')"), \
                "cancelling left the listener on the player"
            page.evaluate("() => { window.fetch = window.__famRealFetch; }")

        def attachments():
            """A file becomes a chip, and the chip becomes an id on the request.

            Also pins the two rules the feature exists under: an attachment on
            its own is a summarise request rather than an error, and it is
            cleared once used so it cannot ride along on the next question.
            """
            page.evaluate("setTab('home')")
            page.wait_for_timeout(300)
            assert page.query_selector(".attach-btn"), "no way to attach anything"
            page.set_input_files("#attachFile", {
                "name": "q3-report.txt", "mimeType": "text/plain",
                "buffer": b"Revenue fell 12 percent.",
            })
            page.wait_for_timeout(800)
            chips = page.eval_on_selector_all(".attach-chip", "e => e.length")
            assert chips == 1, f"expected one chip, saw {chips}"
            name = page.text_content(".attach-chip .nm")
            assert "q3-report" in name, f"the chip does not name the file: {name!r}"
            assert page.evaluate("() => attachedIds()"), "the chip carries no id"

            # Nothing typed: the attachment itself is the request.
            page.evaluate("runSearch()")
            page.wait_for_timeout(600)
            asked = page.evaluate("() => TOPICS['_custom'] && TOPICS['_custom'].prompt")
            assert asked and "attached" in asked.lower(), \
                f"an attachment alone did not become a request: {asked!r}"
            carried = page.evaluate("() => TOPICS['_custom'].attach")
            assert carried, "the episode was generated without the attachment"
            assert page.eval_on_selector_all(".attach-chip", "e => e.length") == 0, \
                "the attachment stayed on screen and would ride along on the next search"
            page.reload()
            page.wait_for_timeout(1200)

        def your_fam_is_messages_and_only_messages():
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(500)
            page.click('#screen-myfam .tab[data-tab="messages"]')
            page.wait_for_timeout(600)
            # The two tiles that sat above the threads both came off at the
            # owner's direction: the weekly recap is gone entirely, and Save
            # for Later is on the profile, where a listener's shelves live.
            assert not page.query_selector(".yf-tile"), \
                "the Your FAM tiles came back"
            assert not page.query_selector("#recapOverlay"), \
                "the weekly recap popup came back"
            # Messages is its own screen now, titled for what it is - the
            # YourFAM mark moved to the hub the tab opens on.
            title = page.query_selector("#screen-messages .yf-title")
            assert title and title.text_content().strip() == "Messages", \
                "the Messages screen is not titled Messages"
            ensure_account()
            page.evaluate("openProfile()")
            page.wait_for_selector("#screen-profile.active .yf-head .wordmark",
                                   timeout=10000)
            # "your" in type (lower case since the 10.31 notebook), "FAM" as
            # the mark - the same three glyphs myFAM, DailyFAM and exploreFAM
            # all set.
            glyphs = page.eval_on_selector_all(
                "#screen-profile .yf-head .wordmark .wm-glyph,"
                " #screen-profile .yf-head .wordmark .wm-a",
                "e => e.length")
            assert glyphs == 3, f"the FAM mark drew {glyphs} glyphs, not three"
            assert page.text_content("#screen-profile .yf-head .wordmark").strip() == "your", \
                "the heading still spells FAM out in type"
            # And what came off the hub on purpose stays off it.
            assert not page.query_selector("#screen-profile .pf-time"), \
                "the This month card came back"
            assert not page.query_selector("#screen-profile .thread-row"), \
                "the conversation list came back onto the hub"
            # The old Explore New screen went with the reorganization (§1001).
            assert not page.query_selector("#screen-explorenew"), "Explore New came back"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def save_for_later_lists_the_shelf():
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)
            page.evaluate("openSavedAll()")
            page.wait_for_selector("#screen-saved.active .sv-row",
                                   timeout=10000, state="attached")
            rows = page.eval_on_selector_all(".sv-row", "e => e.length")
            assert rows >= 2, f"the shelf showed {rows} episodes"
            # One list of pointers. Downloads used to be a second view of this
            # shelf with a switch between them, and the folder chips a row
            # above that; both are gone with their features.
            assert not page.query_selector("#svSwitch"), \
                "the Downloads switch came back"
            assert not page.query_selector("#svDownloadBar"), \
                "the offline-capacity bar came back"
            assert not page.query_selector(".sv-chip"), \
                "the old fixture folder chips came back"
            # Folders are the listener's own since §161: none is made for them.
            names = page.eval_on_selector_all(
                "#svBody .shelf-chip", "e => e.map(x => x.textContent.trim())")
            assert names in ([], ["All", "+ New folder"]), \
                f"the shelf offered folders nobody made: {names}"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def the_shelf_comes_back_to_where_it_was_opened_from():
            """Opening it from the profile and pressing back landed on search,
            because `openSaved` unwound the Your FAM sheet whether or not that
            sheet was open - and a `goBack()` on the profile takes the profile
            off the stack."""
            # The Profile tab is a door without an account (§114), so this is
            # not a check that can be run as a guest - the shelf is behind it.
            ensure_account()
            page.evaluate("openProfile()")
            page.wait_for_selector("#screen-profile.active .yf-btn.cream",
                                   timeout=10000, state="attached")
            # Clicked in the page rather than by the mouse: the new-follower
            # popup can be over the hub, and what is under test is where the
            # button goes, not the popup.
            page.evaluate("document.querySelector('#screen-profile .yf-btn.cream').click()")
            page.wait_for_timeout(700)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-saved"
            page.evaluate("goBack()")
            page.wait_for_timeout(500)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-profile", \
                "back from the shelf did not return to the profile"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def saving_is_a_toggle_on_every_player():
            """Press save, the icon goes green, press it again and it does
            not. Saving used to raise a popup asking whether to download the
            audio to the device as well, which made the one-tap action in the
            player a two-tap action with a decision in the middle.

            Checked across every save control at once, the way VIBE! is: the
            main player went without a vibe button for a while because the
            function that drew that state listed ids, and a save control on a
            fifth player would hit exactly that wall."""
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)
            page.evaluate("showScreen('player')")
            page.evaluate("nowBarState = {query: 'why bonds move',"
                          " title: 'Bonds', minutes: 2}")

            controls = page.eval_on_selector_all("[data-save]", "e => e.length")
            # The player and play-all (exploreFAM's reel was a third until 11.3).
            assert controls >= 2, f"only {controls} save controls carry data-save"

            page.evaluate("saveForLater()")
            page.wait_for_timeout(800)
            assert not page.query_selector("#downloadOverlay"), \
                "the download popup came back"
            lit = page.eval_on_selector_all(
                "[data-save]",
                "e => e.filter(x => x.classList.contains('saved-on')).length")
            assert lit == controls, \
                f"saving lit {lit} of {controls} save controls"
            word = page.eval_on_selector("#playerSave .save-cap",
                                         "e => e.textContent").strip().lower()
            assert word == "saved", f"the save control still says {word!r}"

            page.evaluate("saveForLater()")
            page.wait_for_timeout(800)
            still = page.eval_on_selector_all(
                "[data-save]",
                "e => e.filter(x => x.classList.contains('saved-on')).length")
            assert still == 0, f"{still} save controls stayed lit after unsaving"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def live_captions_show_the_script_being_read():
            """The captions tab did nothing. It showed `t.caption` - a line of
            prototype copy ending in an em dash - so turning captions on
            produced a sentence about captions, and nothing was ever wired to
            the episode.

            The sentences come from `/api/transcript`, which reads the cache
            the script is already stored under and never generates: captions
            that could trigger a write would be a second full Claude call for
            every episode somebody chose to read along with."""
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)
            page.evaluate("showScreen('player')")
            page.evaluate("rememberEpisode('why bonds move', 2, '')")
            page.evaluate("resetCaptions()")

            before = page.text_content("#cc-text")
            assert "turned on" in before.lower(), \
                f"the panel said something other than 'off': {before!r}"

            page.evaluate("toggleCC()")
            page.wait_for_timeout(1500)
            assert page.eval_on_selector("#ccPanel", "e => e.classList.contains('on')"), \
                "the captions panel did not open"
            text = page.text_content("#cc-text")
            assert "\u2014" not in text or len(text) > 80, \
                f"the panel is still showing the prototype line: {text!r}"
            assert len(text.strip()) > 40, f"the panel stayed empty: {text!r}"
            # One sentence marked as the one being spoken. Without a highlight
            # it is a transcript, not captions.
            assert page.query_selector("#cc-text mark"), \
                "no sentence was marked as the one being read"

            page.evaluate("toggleCC()")
            page.wait_for_timeout(400)
            assert not page.eval_on_selector(
                "#ccPanel", "e => e.classList.contains('on')"), \
                "the captions panel did not close"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def go_deeper_keeps_the_mix_and_captions_are_a_pill():
            """The owner's 11.9 packet (§519): a Go Deeper on a myFAM
            playlist's episode used to end the playlist - the follow-up was
            "something else started", so `mixPlay` was dropped and the rest of
            the mix vanished from the queue. It is a detour now: the playlist
            waits behind it and carries on after. And captions are a CC pill
            beside the queue that opens them over the picture."""
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(300)
            page.evaluate("document.querySelectorAll('#myfamFeed .seed-card')[0].click()")
            page.wait_for_timeout(1200)
            page.evaluate(
                "mixPlay = { name:'Morning', id:'', pos:0, key:currentPlayingTopicKey,"
                " order:[{id:'a', title:'One'}, {id:'b', title:'NFL'}, {id:'c', title:'Pop'}] };"
                " startFollowUp('what happens next', currentPlayingTopicKey, 2)")
            page.wait_for_timeout(1200)
            assert page.evaluate("!!mixPlay && mixPlay.order.length === 3 && mixPlay.pos === 0"), \
                "the Go Deeper ended the playlist"
            assert page.evaluate("TOPICS[currentPlayingTopicKey].mixDetour === mixPlay.key"), \
                "the follow-up does not know which playlist episode it left"
            assert not page.eval_on_selector("#mixSkipBtn", "e => e.hidden"), \
                "the next button went with the playlist"
            page.evaluate("openQueue()")
            page.wait_for_timeout(300)
            text = page.text_content("#sheetCard")
            assert "Next from Morning" in text and "NFL" in text, \
                f"the queue lost the playlist's rest: {text!r}"
            page.evaluate("closeSheet()")
            # The owner's rule (§536): the detour over, the interrupted
            # episode comes back - the same playlist position, not the next.
            # The stand-in playlist episode is a DailyFAM tile; a real one is
            # a mix item, which is what keeps the playlist when it plays again.
            page.evaluate(
                "TOPICS[mixPlay.key].fromMix = true;"
                " mixPlay.resume = { key: mixPlay.key, at: 0, episode: '',"
                " query: nowBarState && nowBarState.query, minutes: nowBarState && nowBarState.minutes };"
                " skipMixItem()")
            page.wait_for_timeout(1200)
            assert page.evaluate("!!mixPlay && mixPlay.pos === 0"), \
                "skipping the follow-up moved the playlist past the interrupted episode"
            assert page.evaluate("currentPlayingTopicKey === mixPlay.key || (lastGenerate && lastGenerate.key === mixPlay.key)"), \
                "skipping the follow-up did not go back to the interrupted episode"
            assert page.evaluate("!mixPlay.resume"), "the resume point was not used up"
            page.evaluate("mixPlay = null; drawMixSkip(false)")
            # Captions: a labelled pill beside the queue, opening over the picture.
            pill = page.query_selector("#screen-player .pc-row2 #ccIcon")
            assert pill and "Captions" in pill.text_content(), "no CC pill on the player"
            assert page.query_selector("#playerStage #ccPanel"), \
                "the captions are not read over the picture"
            pill.click()
            page.wait_for_timeout(500)
            assert page.eval_on_selector("#ccPanel", "e => e.classList.contains('on')"), \
                "the pill did not turn captions on"
            assert page.eval_on_selector("#ccIcon", "e => e.getAttribute('aria-pressed')") == "true"
            pill.click()
            page.wait_for_timeout(300)
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(300)

        def the_sources_cluster_shows_three_in_the_corner():
            """It was fetched when an episode *ended* and when Go Deeper
            opened, and nowhere else - so the one moment it is for, somebody
            listening and wondering where this came from, was the one moment
            nothing asked for it."""
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)
            page.evaluate("showScreen('player')")
            page.evaluate("rememberEpisode('why bonds move', 2, '')")
            page.evaluate("fetchEpisodeSources()")
            page.wait_for_selector("#srcPanel:not([hidden])", timeout=8000)

            marks = page.eval_on_selector_all("#srcMarks .src-mark", "e => e.length")
            assert marks == 3, f"the corner showed {marks} publisher marks, not three"
            # Each mark carries the publisher's logo over its initials (§365),
            # asked for with no referrer, as the Sources popup does.
            logos = page.eval_on_selector_all(
                "#srcMarks .src-mark img",
                "e => e.map(i => [i.getAttribute('src'), i.referrerPolicy])")
            assert logos, "the corner's marks carry no publisher logo"
            for src, policy in logos:
                assert src.startswith("http") and src.endswith("/favicon.ico"), \
                    f"a mark's logo is not the publisher's icon: {src}"
                assert policy == "no-referrer", \
                    f"a mark's logo is asked for with referrer policy {policy!r}"
            # Overlapped, which is what makes it read as "these several"
            # rather than as a list somebody has to count.
            overlap = page.eval_on_selector(
                "#srcMarks .src-mark:nth-child(2)",
                "e => getComputedStyle(e).marginLeft")
            assert overlap.startswith("-"), \
                f"the marks are not overlapped: margin-left {overlap}"
            # Right of the title since §190, where Spotify's green button is
            # - not a strip across the player.
            box = page.eval_on_selector("#srcPanel", "e => {"
                                        " var r = e.getBoundingClientRect();"
                                        " var p = e.closest('.p-titlerow')"
                                        "   .getBoundingClientRect();"
                                        " var t = document.getElementById('p-title')"
                                        "   .getBoundingClientRect();"
                                        " return {w: r.width, pw: p.width,"
                                        "  right: p.right - r.right, tr: t.right,"
                                        "  left: r.left}; }")
            assert box["w"] < box["pw"] * 0.6, \
                "the sources panel is still a full-width strip"
            assert box["right"] < 24 and box["left"] >= box["tr"], \
                f"the sources panel is not right of the title: {box}"

            # And the whole list is one tap away, with the ones that are
            # hidden in the corner still in it.
            page.evaluate("openSources()")
            page.wait_for_selector("#sourcesOverlay.active", timeout=6000)
            rows = page.eval_on_selector_all("#srcList .src-row", "e => e.length")
            assert rows >= 4, f"the popup listed {rows} sources"
            page.evaluate("closeSources()")
            page.wait_for_timeout(300)
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def tapping_the_player_generates_nothing():
            """A tap anywhere on the stage that was not a button either jumped
            to the next episode in the album or, with no album, generated a
            random myFAM topic - an episode nobody asked for, costing a model
            call and a GPU, in place of whatever was playing."""
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)
            page.evaluate("showScreen('player')")
            page.wait_for_timeout(300)
            assert page.eval_on_selector(
                "#playerStage", "e => !e.getAttribute('onclick')"), \
                "the player stage still has a tap handler on it"
            assert page.evaluate("typeof playerTapAdvance") == "undefined", \
                "playerTapAdvance is still defined"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def an_episode_is_titled_by_what_it_is_about():
            """The title used to be whatever the listener typed. Somebody who
            asked "what happened with the fed yesterday" got an episode called
            exactly that - their own words handed back with capital letters.

            The model writes the title on a trailing marker line, so it is not
            known until the script is finished - after the first word is
            already playing. The player opens on a provisional title derived
            from the question and swaps in the real one when it lands, the way
            the Go Deeper chip fills."""
            typed = "what happened with the fed yesterday"
            provisional = page.evaluate(
                "q => deriveTitleFromPrompt(q)", typed)
            # Not the raw question, and not Title Case on every word either -
            # capitalising "With" and "The" reads as a transcript of a search
            # box rather than as a title.
            assert provisional != typed, "the provisional title is the question"
            assert " with " in provisional, \
                f"the small words were capitalised: {provisional!r}"
            assert provisional.startswith("What"), provisional

            page.evaluate("showScreen('player')")
            page.evaluate("currentPlayingTopicKey = '_titletest'")
            page.evaluate("""() => {
              TOPICS['_titletest'] = { title: 'Provisional', prompt: 'q',
                                       source: 'x', caption: '' };
              document.getElementById('p-title').textContent = 'Provisional';
              rememberEpisode('q', 2, '');
            }""")
            page.evaluate("fetchEpisodeThread()")
            page.wait_for_timeout(1200)
            shown = page.text_content("#p-title").strip()
            assert shown != "Provisional", \
                "the real title never replaced the provisional one"
            assert len(shown) > 4, f"the title came back as {shown!r}"

            # A title somebody typed themselves, or a bank tile's own
            # hand-written one, is not up for replacement.
            page.evaluate("""() => {
              TOPICS['_titletest'].titleOverridden = true;
              TOPICS['_titletest'].title = 'Mine';
              document.getElementById('p-title').textContent = 'Mine';
              applyEpisodeTitle('Something The Model Wrote');
            }""")
            assert page.text_content("#p-title").strip() == "Mine", \
                "a title the listener set was overwritten"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def friends_navigation_comes_back_to_your_own_profile():
            """The bug the packet describes, in four symptoms with one cause:
            a friend's profile was drawn into `screen-profile` with a variable
            deciding whose it was. So back from the friend popped to Friends,
            back again showed `screen-profile` still holding the *friend's*
            DOM, back again fell through to search, and the Profile tab
            flashed them. Two pages sharing one container is one bug, not a
            routing bug with four fixes - the friend's profile has its own
            screen now."""
            ensure_account()
            page.evaluate("openProfile()")
            page.wait_for_selector("#screen-profile.active .yf-stats",
                                   timeout=10000, state="attached")
            page.wait_for_timeout(600)
            mine = page.text_content("#profileBody")
            page.evaluate("openFriends()")
            page.wait_for_timeout(1200)
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-friends", "Friends did not open"

            # Opened by name rather than by tapping a row: the live build has
            # one listener in its database and so honestly no friends to tap,
            # and this is a check about the navigation, which is the same code
            # on both builds.
            page.evaluate("openPersonProfile('beth')")
            page.wait_for_timeout(900)
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-person", "a friend's profile is not its own screen"

            page.evaluate("goBack()")
            page.wait_for_timeout(500)
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-friends", "back from a friend did not reach Friends"

            page.evaluate("goBack()")
            page.wait_for_timeout(500)
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-profile", \
                "back from Friends did not reach your own profile"
            # And it is *yours*, not the last friend's left behind in the DOM.
            assert page.text_content("#profileBody") == mine, \
                "your own profile came back holding a friend's page"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def a_friends_picture_enlarges_on_tap():
            """A profile picture, a friend's or yours, pressed and held, grows
            in place to 2.25x - the same circle - and stays when the finger
            lifts; a tap anywhere else puts it back, pressing nothing under
            the finger. A quick tap does not enlarge it (the owner, 18.12.26)."""
            ensure_account()
            dot = ("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg'"
                   " width='8' height='8'><rect width='8' height='8' fill='%23c80'/></svg>")

            def centre(sel):
                r = page.eval_on_selector(sel, "e => { var b = e.getBoundingClientRect();"
                                               " return [b.x + b.width / 2, b.y + b.height / 2, b.width]; }")
                return r

            def hold_and_check(wrap, screen_id, who):
                x, y, before = centre(wrap)
                # A tap is not a hold.
                page.mouse.move(x, y)
                page.mouse.down()
                page.wait_for_timeout(80)
                page.mouse.up()
                page.wait_for_timeout(500)
                assert not page.eval_on_selector(wrap, "e => e.classList.contains('zoomed')"), \
                    "a quick tap enlarged %s picture" % who
                # On yours a tap still starts a note: put it away again.
                if who == "your":
                    assert page.evaluate("() => !document.getElementById('vibeComposer').hidden"), \
                        "a tap on your picture no longer starts a note"
                page.evaluate("""() => { var c = document.getElementById('vibeComposer');
                    if(c && !c.hidden) closeVibeComposer(); }""")
                page.wait_for_timeout(600)
                if page.eval_on_selector(".screen.active", "e => e.id") != screen_id:
                    page.evaluate("goBack()")
                    page.wait_for_timeout(500)
                # A hold is, and it stays once the finger lifts.
                page.mouse.move(x, y)
                page.mouse.down()
                page.wait_for_timeout(700)
                page.mouse.up()
                page.wait_for_timeout(700)
                after = page.eval_on_selector(wrap, "e => e.getBoundingClientRect().width")
                assert abs(after / before - 2.25) < 0.05, \
                    "%s picture grew %.2fx, not 2.25x" % (who, after / before)
                assert page.eval_on_selector(wrap + " .yf-photo",
                                             "e => getComputedStyle(e).borderRadius") == "50%", \
                    "%s enlarged picture is no longer a circle" % who
                assert page.eval_on_selector(".screen.active", "e => e.id") == screen_id, \
                    "letting go of %s held picture also pressed it" % who
                page.mouse.click(20, page.viewport_size["height"] - 40)
                page.wait_for_timeout(700)
                assert not page.eval_on_selector(wrap, "e => e.classList.contains('zoomed')"), \
                    "a tap outside did not put %s picture back" % who
                assert page.eval_on_selector(".screen.active", "e => e.id") == screen_id, \
                    "the closing tap on %s profile also pressed what was under it" % who

            page.evaluate("a => openPersonProfile('beth', {user_id: 'u-beth', name: 'Beth', avatar: a})", dot)
            page.wait_for_timeout(1400)
            # A new-follower notice may be up over the page; it is not this.
            page.evaluate("typeof closeFollowerPopup === 'function' && closeFollowerPopup()")
            page.wait_for_timeout(300)
            wrap = "#screen-person.active .yf-photo-wrap.can-zoom"
            page.wait_for_selector(wrap, timeout=4000)
            hold_and_check(wrap, "screen-person", "a friend's")
            page.evaluate("goBack()")
            page.wait_for_timeout(400)

            page.evaluate("openProfile()")
            page.wait_for_timeout(1200)
            page.evaluate("typeof closeFollowerPopup === 'function' && closeFollowerPopup()")
            page.evaluate("""a => { myStoryPerson = null;
                renderProfile(Object.assign({}, profileNow || {}, {avatar: a, stories: []})); }""", dot)
            page.wait_for_timeout(400)
            mine = "#screen-profile.active .yf-photo-wrap.can-zoom"
            page.wait_for_selector(mine, timeout=4000)
            hold_and_check(mine, "screen-profile", "your")
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def a_friends_profile_shows_what_they_published():
            """Public mixes, vibes and interest pills - and nothing else. What
            somebody has listened to is theirs; there is no endpoint that
            hands one listener another one's history, and a number invented
            here would be a promise to keep later."""
            ensure_account()
            page.evaluate("openFriends()")
            page.wait_for_timeout(1000)
            page.evaluate("openPersonProfile('beth')")
            page.wait_for_timeout(1400)
            body = page.text_content("#personBody") or ""
            assert "Vibes" in body, "no vibes section on a friend's profile"
            # The line that has to stay true of this screen, whether or not
            # there is anything on it.
            assert "stays private" in body, \
                "the profile stopped saying what it deliberately does not know"

            # The rest is about what a *filled* profile shows, and needs
            # somebody in the graph to have published something. The live
            # build has one listener in its database and so honestly nobody
            # else at all - which is a fact about that deployment, and the
            # reason this is a precondition rather than an assertion.
            if not page.evaluate("(friendsData.followers || []).length"):
                page.evaluate("goBack()")
                page.evaluate("openMyFamTab()")
                page.wait_for_timeout(400)
                return
            # The same hero and grid as your own YourFAM (§345).
            assert page.query_selector("#personBody .yf-hero"), "no hero on a friend's profile"
            assert page.eval_on_selector_all("#personBody .yf-stat", "e => e.length") == 3, \
                "a friend's profile lost its three numbers"
            assert page.eval_on_selector_all("#personGrid .yf-pic",
                                             "e => e.length") >= 1, \
                "their vibes are not on the grid"
            assert page.eval_on_selector_all("#personBody .yf-interests .yf-chips-line .yf-chip",
                                             "e => e.length") >= 1, \
                "no interest line on a friend's profile"
            assert "playlists" in body.lower(), "no playlists tab on their profile"
            # Message is the primary action and opens the chat with them.
            page.evaluate("document.querySelector('#personBody .yf-btn.gold').click()")
            page.wait_for_selector("#screen-thread.active", timeout=8000)
            page.evaluate("stopThreadPolling(); goBack()")
            page.wait_for_timeout(400)
            page.evaluate("goBack()")
            page.wait_for_timeout(400)
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def a_new_follower_is_announced_and_can_be_followed_back():
            """"___ started following you", with their picture, a Follow back
            button and an X.

            Driven with a synthetic follower rather than read off the graph,
            because the live build has one listener in its database and so
            honestly nobody to be one - the popup is the same code on both
            builds, and this checks the code."""
            ensure_account()
            page.evaluate("""() => {
              followerPopupShown = {};
              showFollowerPopup({ user_id: 'u_test', name: 'Nadia Okoro',
                                  handle: 'nadia', avatar: '',
                                  follows_back: false });
            }""")
            page.wait_for_selector("#followerOverlay.active", timeout=8000)
            said = page.text_content("#nfName").strip()
            # A follow is a friend request (§747).
            assert "Nadia Okoro" in said and "sent you a friend request" in said, \
                f"the popup says {said!r}"
            assert page.eval_on_selector("#nfAvatar", "e => e.innerHTML.length") > 0, \
                "no picture at the top of the popup"
            assert page.query_selector("#followerOverlay .modal-x"), \
                "the popup cannot be ignored"
            assert not page.eval_on_selector("#nfBack", "e => e.hidden"), \
                "no way to follow back"

            # Somebody already followed gets no button, because "Follow back"
            # there is a control that cannot do anything.
            page.evaluate("""() => {
              showFollowerPopup({ user_id: 'u_test2', name: 'Beth Solomon',
                                  handle: 'beth', avatar: '',
                                  follows_back: true });
            }""")
            page.wait_for_timeout(300)
            assert page.eval_on_selector("#nfBack", "e => e.hidden"), \
                "Confirm was offered to somebody already a friend"
            assert "accepted your friend request" in page.text_content("#nfName")
            page.evaluate("closeFollowerPopup()")
            page.wait_for_timeout(300)
            assert not page.query_selector("#followerOverlay.active"), \
                "the popup did not close"

            # Who is new clears on the Friends *screen* and never when a popup
            # is drawn - otherwise it is a fact nobody got to read. (The
            # count on a Friends tile went with the tile: YourFAM has no such
            # tile, and the popup and the banner are what announce a follow.)
            page.evaluate("""() => {
              newFollowers = [{ user_id: 'u_test', name: 'Nadia Okoro',
                                handle: 'nadia', avatar: '',
                                follows_back: false }];
            }""")
            page.evaluate("openFriends()")
            page.wait_for_timeout(1200)
            assert page.evaluate("newFollowers.length") == 0, \
                "opening the Friends tab did not clear the count"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def edit_profile_is_a_screen_with_everything_on_it():
            """The Edit profile pill used to open two chained modals - a name,
            then a handle - with no way back between them, no picture, and
            placeholders reading "e.g. Ian Solomon" and "iansolomon": a real
            name and handle offered to every listener in the app.

            It is one screen now, with the picture, the name, the username
            and the account rows.

            Which interests are *shared* used to be here too and is not any
            more (§114): that choice is on the profile, beside the row it
            changes. This screen is who you are, not what you show."""
            ensure_account()
            # Somebody with a profile to edit. A listener who has never set
            # one gets the same screen with empty fields, which is correct and
            # is not what this check is about.
            page.evaluate("""() => fetch('/api/me', { method: 'POST',
              headers: {'Content-Type': 'application/json'},
              body: JSON.stringify({ name: 'Smoke Tester',
                                     handle: 'smoketester' }) })""")
            page.wait_for_timeout(600)
            page.evaluate("openProfile()")
            page.wait_for_timeout(1100)
            page.evaluate("editIdentity()")
            page.wait_for_selector("#screen-identity.active", timeout=10000)

            assert page.query_selector("#identityPic"), "no picture to change"
            assert page.query_selector("#identityName"), "no name field"
            assert page.query_selector("#identityHandle"), "no username field"
            assert not page.eval_on_selector("#identityEditOnly", "e => e.hidden"), \
                "the editor's own rows are hidden in the editor"
            rows = page.text_content("#identityAccountRows") or ""
            assert "Change password" in rows, "no way to change a password"
            # §571: an account with no password is offered the first one.
            first = page.evaluate("""() => { var had = AUTH.has_password;
                AUTH.has_password = false; var row = passwordSettingsRow();
                AUTH.has_password = had; return row; }""")
            assert "Set a password" in first and "setFirstPassword()" in first, \
                "an account with no password is not offered one"
            assert not page.query_selector("#identityShared"), \
                "the old shared-interests block came back"
            assert not page.eval_on_selector("#identityInterests", "e => e.hidden"), \
                "Edit profile has no interests section"

            # Prefilled from what is stored, so an editor opens on the current
            # state rather than on empty fields somebody has to retype.
            assert page.input_value("#identityName").strip(), \
                "the editor opened with an empty name"

            # A handle under three characters is refused under the field
            # rather than in a toast that is gone before it is read.
            page.fill("#identityHandle", "ab")
            page.evaluate("saveIdentity()")
            page.wait_for_timeout(500)
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-identity", "a bad handle was saved anyway"
            assert page.eval_on_selector(
                "#identityHandleNote", "e => e.classList.contains('bad')"), \
                "the refusal was not shown under the field"

            page.evaluate("closeIdentity()")
            page.wait_for_timeout(400)
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-profile", "the X on Edit profile did not return"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def the_player_names_its_four_icons():
            """Share, vibe, save and captions. Unlabelled, a bookmark, a
            two-way arrow and a speech rectangle are three guesses - and the
            play-all sidebar and Explore's rail had always carried labels, so
            this row was the odd one out."""
            page.evaluate("showScreen('player')")
            page.wait_for_timeout(300)
            words = page.eval_on_selector_all(
                "#screen-player .p-side .pt-cap",
                "e => e.map(x => x.textContent.trim().toLowerCase())")
            # 10.2 packet: share, vibe and save stacked on the right above
            # the transport; the queue stays bottom right.
            assert words == ["share", "vibe", "save"], \
                f"the player's side icons are labelled {words}"
            row = page.eval_on_selector_all(
                "#screen-player .pc-row2 .pt-cap",
                "e => e.map(x => x.textContent.trim().toLowerCase())")
            assert row == ["queue"], f"the player's bottom row is labelled {row}"
            # GO DEEPER sits at the top where "Now playing" was.
            assert page.query_selector("#screen-player .player-top .go-deeper-pill"), \
                "GO DEEPER is not at the top of the player"
            assert "Now playing" not in page.inner_text("#screen-player .player-top"), \
                "the player still says Now playing"
            # The side column is above the play button, on the right.
            side = page.eval_on_selector("#playerSide", "e => e.getBoundingClientRect().toJSON()")
            play = page.eval_on_selector("#screen-player .mini-play-btn",
                                         "e => e.getBoundingClientRect().toJSON()")
            assert side["bottom"] <= play["top"] and side["left"] > play["right"], \
                f"the side icons are not above and right of play: {side} {play}"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def the_photo_editor_crops_what_it_shows():
            """The crop used to be a silent centre crop - a guess made on
            somebody's behalf about where their face is. What matters here is
            that the export reads the same numbers the preview is painted
            from: a preview computed one way and an export computed another is
            a crop that lies, and nobody finds out until afterwards.

            Driven with a synthetic image, because a file picker cannot be."""
            page.evaluate("openProfile()")
            page.wait_for_timeout(600)
            # A 400x200 image: wider than tall, so the crop has a real choice
            # to make and the clamp has something to clamp.
            page.evaluate(
                """() => {
                    var c = document.createElement('canvas');
                    c.width = 400; c.height = 200;
                    var x = c.getContext('2d');
                    x.fillStyle = '#123456'; x.fillRect(0, 0, 400, 200);
                    x.fillStyle = '#e0b563'; x.fillRect(0, 0, 40, 200);
                    window.__testPhoto = c.toDataURL('image/jpeg', 0.9);
                }""")
            page.evaluate("openPhotoEditor(window.__testPhoto)")
            page.wait_for_selector("#photoOverlay.active", timeout=8000)
            page.wait_for_timeout(500)
            state = page.evaluate(
                """() => ({ stage: photo.stage, base: photo.base,
                            ox: photo.ox, oy: photo.oy, w: photo.img.width })""")
            assert state["stage"] > 0, "the stage was measured before it had a size"
            # Covering, always: the image can never be dragged off the square.
            assert state["ox"] <= 0.01 and state["oy"] <= 0.01, state
            assert state["ox"] >= state["stage"] - state["w"] * state["base"] - 0.01, state
            # Dragged hard left, the clamp holds rather than letting the crop
            # run off the edge of the picture.
            page.evaluate("photo.ox = -99999; paintPhoto();")
            after = page.evaluate("() => photo.ox")
            assert after >= state["stage"] - state["w"] * state["base"] - 0.01, after
            # Zooming keeps the middle of the crop where it was.
            page.evaluate(
                """() => { document.getElementById('photoZoom').value = 220;
                           photoZoomed(); }""")
            zoomed = page.evaluate("() => photo.zoom")
            assert abs(zoomed - 2.2) < 0.01, zoomed
            page.evaluate("closePhotoEditor()")
            page.wait_for_timeout(300)
            assert not page.query_selector("#photoOverlay.active")
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def the_interest_catalogue_is_the_whole_list():
            """The follow screen offers the whole tree (§696): eight general
            topics up front, hundreds of subjects and every team behind
            them. It was an A to Z list of seventy-three (§142), and a wheel
            of six facets before that."""
            # The editor Settings opens (§735 moved the first run's picking
            # to the door's own list, which draws from the same tree).
            page.evaluate("openInterestsFromSettings()")
            page.wait_for_selector("#screen-intro.active .fw-world",
                                   timeout=10000, state="attached")
            assert not page.query_selector(".orbit-more, #orbitRing"), \
                "a wheel is standing in front of the topics again"
            assert not page.query_selector("#screen-catalog"), \
                "the topics have a second screen of their own again"
            # The whole tree is on offer (§696): hundreds of subjects and
            # every major-league team, where the list held seventy-three.
            offered = page.evaluate("followLabels().map(function(m){ return m.label; })")
            assert len(offered) > 500, f"the follow screen offered {len(offered)} topics"
            for wanted in ("Soccer", "Formula One", "K-pop", "Personal Finance",
                           "Boston Celtics", "New England Patriots"):
                assert wanted in offered, f"{wanted} is missing from what can be followed"
            # And the search finds across all of it.
            page.fill("#catalogSearch", "celtics")
            page.wait_for_timeout(400)
            found = page.eval_on_selector_all(
                "#followFound .cat-row", "e => e.map(x => x.dataset.label)")
            assert found == ["Boston Celtics"], found
            page.fill("#catalogSearch", "")
            page.wait_for_timeout(200)
            assert not page.query_selector("#followFound .cat-row"), \
                "an empty search still lists results"
            page.evaluate("cancelIntroFromSettings()")
            page.wait_for_timeout(700)

        def the_catalogue_saves_what_was_chosen():
            """From Settings the list is an editor: a tap changes the screen,
            Save keeps it, and the X leaves without keeping anything - which is
            what makes Save mean something (§107, and §142 for the screen)."""
            page.evaluate("openProfile()")
            page.wait_for_timeout(400)
            page.evaluate("openSettings()")
            page.wait_for_selector("#screen-settings.active", timeout=10000)
            page.evaluate("openInterestsFromSettings()")
            page.wait_for_selector("#screen-intro.active .fw-world",
                                   timeout=10000, state="attached")
            page.wait_for_timeout(300)
            before = page.evaluate("chosenTopics.length")
            assert not page.eval_on_selector("#introTop", "e => e.hidden") \
                and page.eval_on_selector("#introSkip", "e => e.hidden"), \
                "Settings opened the first run rather than an editor"

            page.evaluate("toggleCatalogTopic('Boston Celtics')")
            page.wait_for_timeout(300)
            assert page.evaluate("chosenTopics.length") == before + 1

            # Out by the X: nothing kept, because nothing was saved.
            page.evaluate("cancelIntroFromSettings()")
            page.wait_for_timeout(300)
            assert page.evaluate("chosenTopics.length") == before, \
                "the X kept a topic that was never saved"

            # And again, this time pressing Save, on the second page.
            page.evaluate("openInterestsFromSettings()")
            page.wait_for_selector("#screen-intro.active .fw-world",
                                   timeout=10000, state="attached")
            page.wait_for_timeout(300)
            page.evaluate("toggleCatalogTopic('Boston Celtics')")
            page.wait_for_timeout(200)
            page.evaluate("followPage = 2; renderIntro()")
            assert page.eval_on_selector("#introNextBtn", "e => e.textContent.trim()") \
                == "Save", "the editor's last page does not save"
            page.evaluate("introPrimary()")
            page.wait_for_timeout(500)
            assert page.evaluate("chosenTopics.length") == before + 1, \
                "Save kept nothing"
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-settings", "Save did not go back to Settings"

        def the_catalogue_search_can_add_what_it_did_not_find():
            """The search used to filter the list and nothing else, so
            searching for something absent produced an empty screen and a
            sentence telling the listener to go and ask somewhere else - a
            search that can only fail, on the screen whose whole job is
            collecting what somebody is interested in (§107, item 13)."""
            page.evaluate("openInterestsFromSettings()")
            page.wait_for_selector("#screen-intro.active", timeout=10000)
            page.wait_for_timeout(300)
            page.fill("#catalogSearch", "nineteenth century canals")
            page.wait_for_timeout(400)
            add = page.query_selector(".cat-add-typed")
            assert add, "a search that matched nothing offered no way forward"
            assert "nineteenth century canals" in add.inner_text()

            before = page.evaluate("chosenTopics.length")
            page.evaluate("addTypedInterest()")
            page.wait_for_timeout(300)
            assert page.evaluate("chosenTopics.length") == before + 1, \
                "adding what was typed kept nothing"
            labels = page.evaluate("chosenTopicLabels()")
            assert "nineteenth century canals" in labels, labels

            # Typing the name of something that *is* listed offers the listed
            # subject rather than a second one that reads the same.
            page.fill("#catalogSearch", "boston celtics")
            page.wait_for_timeout(300)
            assert not page.query_selector(".cat-add-typed"), \
                "offered to add a topic that is already on the list"
            page.evaluate("cancelIntroFromSettings()")
            page.wait_for_timeout(300)

        def the_app_opens_on_the_front_door_rather_than_flashing_myfam():
            """§107, items 1 and 9. myFAM was the screen marked `active` in the
            markup, so it was on screen from the moment the page parsed - and
            who the listener is is not known until `/api/auth/me` answers. A
            listener without an account saw myFAM flash and be replaced.

            Checked against the markup rather than by racing the boot, because
            that is where the bug was: a default screen is a guess at an
            answer that has not come back, and the fix is that there is no
            default."""
            import re as _re

            markup = target.read_text()
            active = _re.findall(r'<section class="screen([^"]*)" id="screen-([a-z]+)"',
                                 markup)
            lit = [name for cls, name in active if "active" in cls]
            assert not lit, f"a screen is active before the app knows who is here: {lit}"
            # And the decision itself: signed out lands on the front door.
            page.evaluate("AUTH = { authenticated: false }; bootToFirstScreen();")
            page.wait_for_timeout(1500)
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-ob", "a signed-out listener did not land on the door"
            # No guest door until FAM is public (rule account-gates-kept).
            assert "guest" not in (page.text_content("#screen-ob") or "").lower(), \
                "the front door offers a guest path before FAM is public"
            page.evaluate("AUTH = { authenticated: true }; bootToFirstScreen();")
            page.wait_for_timeout(600)
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-myfam", "a signed-in listener did not go straight in"

        def a_message_arrives_without_being_asked_for():
            """§107, item 3. Messages appeared only when the chat screen was
            opened, so two people talking had to leave and come back to see
            each other - and nothing at all announced one while you were
            elsewhere in the app.

            Driven through the poll rather than by calling the banner, because
            the bug being guarded against is the poll never reaching it: a
            test that drew the banner by hand would pass with the poll
            unplugged."""
            page.evaluate("startNotificationPolling()")
            page.wait_for_timeout(500)
            page.evaluate("""
                window.famPreviewNotify({
                  id: 9001, kind: "text", text: "are you hearing this",
                  from: { user_id: "u_beth", name: "Beth Solomon", handle: "beth" }
                });
                pollNotifications();
            """)
            page.wait_for_selector("#notifBanner.show", timeout=8000)
            assert "Beth" in page.text_content("#notifTitle")
            assert "are you hearing this" in page.text_content("#notifText")

            # Tapping it opens that conversation, which is the whole reason it
            # is a control rather than a toast.
            page.evaluate("openNotification()")
            page.wait_for_timeout(600)
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-thread", "tapping the banner did not open the chat"
            assert page.evaluate("currentThread && currentThread.user_id") == "u_beth"

            # Somebody already announced is never announced again (§142).
            # In the fixture build that is its follower, announced when the
            # app opened - so whatever announced it must have told the server.
            # The live build has no followers, so it is told directly. Either
            # way the page's own memory of it is cleared first, so what keeps
            # the banner down is the server's `unannounced` filter and not the
            # client remembering.
            page.evaluate("hideNotification()")
            page.wait_for_timeout(500)
            if "live" not in target.name:
                # By the popup or by the banner - they race at boot, and
                # whichever goes up first tells the server.
                assert page.evaluate(
                    "!!(followerPopupShown['u_nadia'] || notifAnnouncedFollows['u_nadia'])"), \
                    "the app opened without announcing the fixture's follower"
            else:
                page.evaluate("""fetch('/api/friends/announced', { method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({ user_id: 'u_nadia' }) })""")
                page.wait_for_timeout(300)
            page.evaluate("""
                delete notifAnnouncedFollows['u_nadia'];
                delete followerPopupShown['u_nadia'];
                window.famPreviewNotify({ follow: {
                  user_id: "u_nadia", name: "Nadia Okoro", handle: "nadia" } });
                pollNotifications();
            """)
            page.wait_for_timeout(1200)
            assert not page.query_selector("#notifBanner.show"), \
                "a follower who was already announced was announced again"

            # And a new follow goes to Friends, where following back lives.
            page.evaluate("""
                window.famPreviewNotify({ follow: {
                  user_id: "u_sam", name: "Sam Reed", handle: "sam" } });
                pollNotifications();
            """)
            page.wait_for_selector("#notifBanner.show", timeout=8000)
            assert "sent you a friend request" in page.text_content("#notifTitle")
            page.evaluate("openNotification()")
            page.wait_for_timeout(600)
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-friends", "tapping a follow did not reach Friends"
            page.evaluate("stopNotificationPolling(); openMyFamTab()")
            page.wait_for_timeout(400)

        def a_sent_message_appears_before_the_server_answers():
            """It used to wait for the POST and then re-fetch the whole
            conversation - two round trips before your own words appeared,
            which is where "a few seconds of latency when I send" came from."""
            page.evaluate("openMessages()")
            page.wait_for_timeout(500)
            page.evaluate("openThreadWith({user_id:'u_beth', name:'Beth Solomon', handle:'beth'})")
            page.wait_for_selector("#screen-thread.active", timeout=8000)
            page.wait_for_timeout(500)
            before = page.eval_on_selector_all(".msg-row", "e => e.length")
            page.fill("#threadInput", "typed and drawn at once")
            page.evaluate("sendThreadMessage()")
            # No wait: the point is that it is on screen in the same turn.
            rows = page.eval_on_selector_all(".msg-row", "e => e.length")
            assert rows == before + 1, \
                "a sent message waited for the server before appearing"
            assert "typed and drawn at once" in page.text_content("#thread-body")
            # And once acknowledged it stops being pending, and is not drawn
            # twice when the poll hands the same message back.
            page.wait_for_timeout(1200)
            assert not page.query_selector(".msg-row.pending"), \
                "an acknowledged message is still drawn as pending"
            page.wait_for_timeout(2500)
            after = page.eval_on_selector_all(".msg-row", "e => e.length")
            assert after == before + 1, \
                f"the poll drew the same message again: {before + 1} -> {after}"
            page.evaluate("stopThreadPolling(); openMyFamTab()")
            page.wait_for_timeout(400)

        def messages_show_faces_and_typing():
            """§127. The inbox drew initials for everybody, a friend with a
            photo included, and a conversation gave no sign the other person
            was writing back."""
            page.evaluate("openMessages()")
            page.wait_for_timeout(1500)
            # The fixture build has a friend with a picture; the live build
            # starts with an empty inbox, so only the dots can be asked of it.
            rows = page.eval_on_selector_all(".thread-row", "e => e.length")
            if rows:
                faces = page.eval_on_selector_all(".thread-row .av img", "e => e.length")
                assert faces >= 1, "the inbox drew initials for a friend with a picture"
            page.evaluate(
                """() => {
                    var real = window.fetch;
                    window.__famRealFetch = real;
                    window.fetch = function(u, o){
                        var url = String(u);
                        if(url.indexOf("/api/messages/thread") === 0
                           && url.indexOf("since=") !== -1){
                            return real(u, o).then(function(r){ return r.json(); })
                              .then(function(d){ d.typing = true; d.messages = [];
                                return { ok: true, json: function(){ return Promise.resolve(d); } }; });
                        }
                        return real(u, o);
                    };
                }""")
            page.evaluate("openThreadWith({user_id:'u_beth', name:'Beth Solomon', handle:'beth'})")
            page.wait_for_selector("#screen-thread.active", timeout=8000)
            page.wait_for_selector("#threadTypingRow", timeout=6000, state="attached")
            if rows:
                assert page.query_selector("#thread-av img"), \
                    "the conversation header drew initials for a friend with a picture"
            page.evaluate("stopThreadPolling(); window.fetch = window.__famRealFetch;"
                          " openMyFamTab()")
            page.wait_for_timeout(400)

        def an_interest_chip_opens_its_topic():
            """Your own YourFAM page shows its interests as one line under
            Edit profile and Saved for Later (9.30 #4): "Interests", then
            pills in a row that scrolls sideways rather than wrapping. It says
            "Find new friends" as a pill with a plus, which opens Friends.
            An interest is a door to the Topic screen, every episode on it
            two minutes (§147 took the length pill away), and the page
            generates nothing to fill itself."""
            ensure_account()
            page.evaluate("openProfile()")
            page.wait_for_selector("#screen-profile.active .yf-stats", timeout=10000)
            page.wait_for_timeout(600)
            line = page.query_selector("#screen-profile .yf-interests")
            assert line, "your interests are not on your own page"
            assert "Interests" in line.query_selector(".yf-label").text_content()
            assert page.evaluate(
                "getComputedStyle(document.querySelector('#screen-profile .yf-chips-line'))"
                ".flexWrap") == "nowrap", "the interests wrap instead of scrolling"
            assert page.evaluate(
                "document.querySelector('#screen-profile .yf-acts').compareDocumentPosition("
                "document.querySelector('#screen-profile .yf-interests'))"
                " & Node.DOCUMENT_POSITION_FOLLOWING"), \
                "the interests are not under Edit profile and Saved for Later"
            assert not page.query_selector("#screen-profile .pf-tags-edit"), \
                "the inline interests Edit came back"
            # The friends number is the door to the Friends page (§341).
            page.evaluate("document.querySelector('#screen-profile .yf-stat').click()")
            page.wait_for_selector("#screen-friends.active", timeout=8000)
            page.evaluate("goBack()")
            page.wait_for_selector("#screen-profile.active", timeout=8000)
            page.wait_for_timeout(300)
            # The Topic screen, as a friend's interest chip opens it.
            page.evaluate("openTopic('tech', 'Technology')")
            label = "Technology"
            page.wait_for_selector("#screen-topic.active .yf-topic-h", timeout=10000)
            page.wait_for_timeout(900)
            heading = page.text_content("#screen-topic .yf-topic-h").strip()
            assert heading.lower() == label.lower(), \
                f"the topic screen ({heading!r}) is not about the interest that opened it ({label!r})"
            page.wait_for_timeout(900)
            # No length control (§147): only searchFAM offers one, and every
            # card here is the browse length.
            assert not page.query_selector("#screen-topic .gd-len"), \
                "the Topic screen still offers an episode length"
            badges = page.eval_on_selector_all(
                "#screen-topic .yf-card-len", "e => e.map(x => x.textContent.trim())")
            assert all(b.lower() == "1.5 min" for b in badges), \
                f"card lengths {badges} are not the minute-and-a-half browse length"
            page.evaluate("setTopicFilter('friends')")
            page.wait_for_timeout(700)
            assert page.query_selector("#screen-topic .yf-filter.on:nth-child(2)"), \
                "Friends vibed did not become the active filter"
            page.evaluate("goBack()")
            page.wait_for_timeout(400)
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-profile", "back from a topic did not reach YourFAM"

        def a_phone_number_says_which_country(  ):
            """§107, item 7. Composed from the ISO code rather than drawn, so
            forty-five flags cost no assets - and the code and the letters stay
            beside it, because a platform with no flag font would otherwise
            leave a mystery box where the country was."""
            page.evaluate("fillCountryCodes('authPhoneCC')")
            page.wait_for_timeout(200)
            options = page.eval_on_selector_all(
                "#authPhoneCC option", "e => e.map(x => x.textContent)")
            assert options, "the country picker is empty"
            assert "\U0001F1FA\U0001F1F8" in options[0], \
                f"no flag on the first country: {options[0]!r}"
            assert "+1" in options[0] and "US" in options[0], \
                f"the dialling code or the letters went missing: {options[0]!r}"
            # The one that disagrees: dialled +44, written UK, ISO GB. Reading
            # the flag off the label would put the wrong flag beside it.
            uk = [o for o in options if "+44" in o][0]
            assert "\U0001F1EC\U0001F1E7" in uk, f"the UK flag is wrong: {uk!r}"
            assert "UK" in uk, f"the UK is labelled something else: {uk!r}"

        def an_episode_can_be_shared_outside_fam():
            """FAM posts nothing: the server writes the link and the wording,
            and the phone does the sending. What has to be on screen is a
            destination for each place somebody would send it."""
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)
            page.evaluate("showScreen('player')")
            page.evaluate("nowBarState = {query: 'why bonds move',"
                          " title: 'Bonds', minutes: 3}")
            page.evaluate("openShareModal()")
            page.wait_for_selector("#shareTargets .sh-target", timeout=8000)
            names = page.eval_on_selector_all(".sh-name", "e => e.map(x => x.textContent)")
            for wanted in ("Facebook", "LinkedIn", "Instagram", "Snapchat"):
                assert wanted in names, f"{wanted} was not offered: {names}"
            # Sharing inside FAM did not go away to make room for it: one
            # sheet, two halves, because "share this" is one intent.
            #
            # The people are the real follow graph now, so "how many" is a
            # fact about the database this preview is running on - the live
            # one has exactly one listener in it. What must never happen is
            # the half going *silent*: either it lists people or it says why
            # it cannot, and an empty space that explains nothing is the
            # failure. Which is also why this reads the section rather than
            # counting rows.
            inside = page.eval_on_selector(
                "#shareContacts", "e => e.textContent.trim()")
            people = page.eval_on_selector_all(".share-contact", "e => e.length")
            assert people > 0 or inside, \
                "the sheet's in-FAM half was empty and said nothing"
            assert not page.eval_on_selector("#shareNote", "e => e.hidden"), \
                "the preview link is not public and the sheet did not say so"
            # Groups, then Friends, then Anywhere else (§236): the Groups
            # heading is drawn only over groups the listener is in.
            page.wait_for_timeout(300)
            labels = page.eval_on_selector_all(
                "#shareOverlay .gc-label",
                "e => e.filter(x => x.offsetParent).map(x => x.textContent.trim())")
            assert "Friends" in labels and "People you follow" not in labels, labels
            groups = page.eval_on_selector_all("#shareGroups .share-contact", "e => e.length")
            groups_shown = not page.eval_on_selector("#shareGroupsSection", "e => e.hidden")
            assert groups_shown == (groups > 0), \
                f"Groups heading shown={groups_shown} over {groups} groups"
            # Each section's search filters only what it drew.
            page.evaluate("toggleShareFind('friends')")
            page.fill("#shareFindFriends", "zzzz-nobody")
            visible = page.eval_on_selector_all(
                "#shareContacts .share-contact", "e => e.filter(x => !x.hidden).length")
            assert visible == 0, f"{visible} friends survived a search matching nobody"
            page.evaluate("toggleShareFind('friends')")
            assert page.eval_on_selector("#shareFindFriends", "e => e.hidden && !e.value")
            page.evaluate("closeShareModal()")
            page.wait_for_timeout(300)
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def an_ended_episode_opens_go_deeper_and_waits_for_a_tap():
            """§886: one sheet, not two. An episode that ends on the player
            opens the Go Deeper sheet, its suggestion drawn as What's next's
            lead tile was. Nothing on it starts by itself (§686)."""
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)
            page.evaluate("showScreen('player')")
            page.evaluate("episodeThread = 'What does the Fed do next?'")
            page.evaluate("maybeOfferNextUp('what the fed did to interest rates', '')")
            page.wait_for_selector("#goDeeperOverlay.active #goDeeperSuggestion", timeout=10000)
            assert not page.query_selector("#nextUpOverlay"), "What's next's grid is still on the page"
            assert not page.query_selector("#goDeeperOverlay .nextup-tile"), \
                "the sheet draws more than Go Deeper's own tile"
            # The lead is Go Deeper's own suggestion, with the yellow pill.
            line = page.text_content("#goDeeperSuggestion .chip-line") or ""
            assert "Fed do next" in line, f"the tile is not Go Deeper's suggestion: {line!r}"
            pill_bg = page.eval_on_selector(
                "#goDeeperSuggestion .chip-pill", "e => getComputedStyle(e).backgroundColor")
            assert pill_bg == "rgb(255, 210, 63)", \
                f"the tile's GO DEEPER is not the yellow pill: {pill_bg!r}"
            # The same sheet the player's button opens: the box and lengths.
            assert page.is_visible("#goDeeperInput") and page.is_visible("#goDeeperLengths")
            page.wait_for_timeout(600)
            assert page.query_selector("#goDeeperOverlay.active"), "the sheet closed by itself"
            page.evaluate("episodeThread = ''")
            page.evaluate("closeGoDeeper()")
            page.wait_for_timeout(300)
            assert not page.query_selector("#goDeeperOverlay.active")
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def story_face():
            """The selector of a face on DailyFAM's row with stories up.

            The row's VIBE badge went in §297 (the ring says it now), and the
            story checks gated on it skipped without a word until §646. The
            fixture has Beth's two; the live build's database has nobody
            else's, so two are drawn into the row there. Never a skip: with
            no face the check fails."""
            find = "() => yfCircle.findIndex(function(p){ return hasStories(p); })"
            i = page.evaluate(find)
            if i < 0:
                page.evaluate("""() => { var now = Date.now() / 1000;
                    yfCircle = [{ user_id: "u_smoke_story", name: "Sam Story", handle: "samstory", avatar: "",
                      stories: [{ at: now - 600, title: "Why the tides turn", query: "why the tides turn", minutes: 1.5 },
                                { at: now - 300, title: "How bees vote", query: "how bees vote", minutes: 1.5 }] }]
                      .concat(yfCircle);
                    paintMyFamCircle(); }""")
                page.wait_for_timeout(200)
                i = page.evaluate(find)
            assert i >= 0, "no face on DailyFAM's row has stories to open"
            sel = f'#myfamCircle .yf-friend[data-i="{i}"]'
            assert page.query_selector(sel), f"the face with stories is not drawn: {sel}"
            return sel

        def ensure_account():
            """Sign up unless this browser already has an account.

            Needed because one check above clears localStorage on purpose, and
            on the live preview that is a real logout: the session token lives
            there. Mixes are account-gated, so anything below that touches them
            has to put an account back first. The email is unique per call -
            the store is durable and the same address twice is refused, exactly
            as the server refuses it.
            """
            if page.evaluate("() => AUTH && AUTH.authenticated"):
                return
            page.evaluate(
                """() => {
                    var who = "smoke-" + Math.random().toString(36).slice(2, 9)
                              + "@example.com";
                    return fetch("/api/auth/signup", {
                        method: "POST",
                        headers: {"Content-Type": "application/json"},
                        body: JSON.stringify({ email: who,
                                               password: "a-long-enough-password" })
                    }).then(function(){ return refreshAuth(); });
                }"""
            )
            page.wait_for_timeout(600)

        def the_account_gate_reads_as_a_choice():
            """Skipping the account step has to look like a decision, not a
            broken screen - and it has to offer the way out of itself."""
            page.evaluate("openPlayFAM()")
            # After the load settles, not with it: loadMixes writes the same
            # element asynchronously and would paint over this.
            page.wait_for_timeout(1200)
            page.evaluate("renderMixesLocked()")
            page.wait_for_selector("#screen-playfam .locked-note", timeout=10000)
            assert page.eval_on_selector_all("#screen-playfam .locked-acts .pf-btn",
                                             "e => e.length") == 2, \
                "the gate offered no way to sign up or log in"
            # It says what a mix is for. It used to promise that signing up
            # keeps the listening already done, which has not been true
            # since a guest's listening stopped being recorded (§127, §161).
            text = page.text_content("#screen-playfam .locked-note").lower()
            assert "every day" in text and "account" in text, \
                "the gate did not say what a mix is and that it needs an account"

        def signed_out():
            """Present as a guest without destroying the session.

            `AUTH` is what every gate in the app reads, and it is the server's
            answer rather than anything this page decides - so faking it is
            exactly the state a guest is in, and it is reversible. Actually
            logging out of the live preview would take the session token with
            it and every check below would have to sign up again.
            """
            page.evaluate(
                "AUTH = {user_id:'', email:'', authenticated:false}")

        def signed_back_in():
            """Put the real answer back. Asked of the server, not restored
            from a variable, so a check after this one sees the truth."""
            page.evaluate("() => refreshAuth()")
            page.wait_for_timeout(400)

        def the_profile_tab_is_a_door_until_there_is_an_account():
            """Not a profile with pieces missing.

            It used to draw the whole page for a guest - name, counts,
            shelves, vibes - with a note at the bottom offering an account.
            Everything on it was true, and that was the problem: a profile is
            the one screen that is *about* having an account, so drawing a
            full one for somebody without one invites them to furnish a room
            the app is about to say is not theirs.
            """
            signed_out()
            page.evaluate("openProfile()")
            page.wait_for_selector("#screen-profile .pf-gate", timeout=10000)
            assert not page.query_selector("#screen-profile .pf-id"), \
                "a guest was shown a profile"
            assert page.eval_on_selector_all("#screen-profile .pf-gate .pf-btn",
                                             "e => e.length") == 2, \
                "the gate offered no way to sign up or log in"
            signed_back_in()

        def an_account_gate_opens_the_real_sign_up_screen():
            """Every Sign up button in the app reaches the same screen.

            They used to open two chained modals asking for an address and
            then a password - a form that cannot offer a phone number, Google
            or Apple. So a listener who reached an account from DailyFAM and
            one who reached it from the front door were shown two different
            products, and only one of them was the product.

            Asserted by pressing it, not by reading the markup: §111 is that
            a control which is on screen and does somebody else's job is
            exactly what a presence check cannot see.
            """
            signed_out()
            page.evaluate("openProfile()")
            page.wait_for_selector("#screen-profile .pf-gate", timeout=10000)
            page.click("#screen-profile .pf-gate .pf-btn.primary")
            page.wait_for_selector("#screen-auth.active", timeout=10000)
            assert page.text_content("#authTitle").strip().lower() == "sign up"
            # And it knows where it came from, so the gate is simply working
            # when they get back to it.
            page.click("#screen-auth .back-row .back")
            page.wait_for_selector("#screen-profile.active", timeout=10000)
            signed_back_in()

        def edit_profile_chooses_up_to_twelve_interests():
            """Up to twelve, and the first five chosen are the ones on the
            profile (§1055). Those five are solid copper and the rest a tint;
            at twelve the others dim and a tap on one does nothing; a typed
            topic becomes a chip and is chosen if there is room; and after
            Save the profile shares five and keeps them all."""
            ensure_account()
            page.evaluate("""() => fetch('/api/me', { method: 'POST',
              headers: {'Content-Type': 'application/json'},
              body: JSON.stringify({ name: 'Smoke Tester',
                                     handle: 'smoketester' }) })""")
            page.wait_for_timeout(500)
            page.evaluate("openProfile()")
            page.wait_for_selector("#screen-profile.active .yf-stats", timeout=10000)
            page.wait_for_timeout(500)
            shown = page.evaluate("(profileNow.interests_shown || []).length")
            assert shown <= 5, f"the profile shares {shown} interests"
            page.evaluate("editIdentity()")
            page.wait_for_selector("#screen-identity.active #identityIntChips .yf-int",
                                   timeout=10000)
            # Clear, then choose until full.
            page.evaluate("""() => { identityIntPick = []; renderIdentityInterests(); }""")
            # Enough on offer to go past the limit, typed where the list is short.
            page.evaluate("""() => { for(var i = identityIntOptions.length; i < 14; i++)
                identityIntOptions.push({ id: 'Filler ' + i, label: 'Filler ' + i });
                renderIdentityInterests(); }""")
            n = page.eval_on_selector_all("#identityIntChips .yf-int", "e => e.length")
            for i in range(13):
                page.eval_on_selector_all("#identityIntChips .yf-int",
                                          "(e, i) => e[i] && e[i].click()", i)
                page.wait_for_timeout(60)
            on = page.eval_on_selector_all("#identityIntChips .yf-int.on", "e => e.length")
            assert on == 12, f"the editor let {on} interests be chosen"
            assert page.eval_on_selector_all("#identityIntChips .yf-int.dim",
                                             "e => e.length") == n - 12, \
                "a full set did not dim the rest"
            tint = ("e => e.map((c, i) => c.classList.contains('extra') ? i : -1)"
                    ".filter(i => i >= 0)")
            assert page.eval_on_selector_all("#identityIntChips .yf-int", tint) \
                == list(range(5, 12)), "the chips do not say which five show"
            page.wait_for_timeout(400)  # the count's digit rolls (§645)
            assert page.text_content("#identityIntCount").strip() == "12 OF 12"
            # Take one of the five off and the sixth takes its place.
            page.eval_on_selector_all("#identityIntChips .yf-int", "e => e[1].click()")
            assert page.eval_on_selector_all("#identityIntChips .yf-int", tint) \
                == list(range(6, 12)), "the sixth did not move up"
            page.evaluate("""() => { identityIntPick = identityIntPick.slice(0, 5); renderIdentityInterests(); }""")
            page.wait_for_timeout(100)
            # Room for a typed one: take one off, then add it.
            page.eval_on_selector_all("#identityIntChips .yf-int.on",
                                      "e => e[0] && e[0].click()")
            page.fill("#identityIntAdd", "Surfing")
            page.evaluate("addIdentityInterest()")
            page.wait_for_timeout(200)
            typed = page.eval_on_selector_all(
                "#identityIntChips .yf-int.on",
                "e => e.map(x => x.textContent.trim())")
            assert "Surfing" in typed, f"a typed topic was not chosen: {typed}"
            page.fill("#identityIntAdd", "Chess")
            page.evaluate("addIdentityInterest()")
            page.wait_for_timeout(200)
            page.evaluate("saveIdentity()")
            page.wait_for_selector("#screen-profile.active .yf-stats", timeout=10000)
            page.wait_for_timeout(900)
            # Not drawn on your own page (9.29 packet), but it is what the
            # profile shares - what a friend's view of it shows.
            hub = page.evaluate("(profileNow.interests_shown || []).map(r => r.label)")
            assert "Surfing" in hub, f"the profile did not share what was chosen: {hub}"
            # The sixth is kept, and is not on the profile.
            kept = page.evaluate("(profileNow.interests_chosen || []).map(r => r.label)")
            assert len(hub) == 5 and "Chess" not in hub and kept == hub + ["Chess"], (hub, kept)
            # Put it back: a typed topic is a real interest (it joins
            # `topics`), and a check further down asserts the catalogue starts
            # with nothing chosen.
            page.evaluate("""() => savePreferences({ topics: [], chosen_interests: [] })
                .then(function(){ return loadPrefChoices(); })""")
            page.wait_for_timeout(500)
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def the_bar_can_be_dragged_to_seek():
            """Sliding the bar is a seek, and it has to be a real one.

            Driven with the mouse rather than by calling FamAudio.seek: the
            thing under test is the gesture - pointer capture, the clamp at the
            buffered edge, the class that says the bar has been picked up -
            not the seek underneath it, which the transport already had.
            """
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(500)
            page.evaluate("startBankTopic(Object.keys(myFamTopics)[0])")
            page.wait_for_selector("#screen-player.active", timeout=15000)
            # Enough audio has to have arrived for there to be anywhere to
            # seek to: the bar clamps at what has been written.
            page.wait_for_timeout(4500)
            before = page.evaluate("() => FamAudio.position()")

            box = page.eval_on_selector(
                "#screen-player .progress-bar",
                "e => { var r = e.getBoundingClientRect();"
                " return {x: r.x, y: r.y, w: r.width}; }")
            page.mouse.move(box["x"] + 4, box["y"] + 2)
            page.mouse.down()
            page.mouse.move(box["x"] + box["w"] * 0.9, box["y"] + 2, steps=8)
            assert page.query_selector("#screen-player .progress-bar.scrubbing"), \
                "the bar did not say it had been picked up"
            page.mouse.up()
            page.wait_for_timeout(400)

            after = page.evaluate("() => FamAudio.position()")
            assert after > before + 0.5, \
                f"dragging the bar did not move playback ({before:.2f} -> {after:.2f})"
            assert not page.query_selector("#screen-player .progress-bar.scrubbing"), \
                "the bar stayed picked up after the drag ended"
            # And the two gestures still coexist: the buttons were the point of
            # "on top of", not a thing this replaced.
            page.evaluate("skipAudio(-15)")
            page.wait_for_timeout(300)
            assert page.evaluate("() => FamAudio.position()") < after, \
                "the 15-second button stopped working once the bar could be dragged"
            page.evaluate("goBack()")
            page.wait_for_timeout(400)

        def dailyfam():
            ensure_account()
            page.evaluate("openPlayFAM()")
            page.wait_for_selector("#mixList .pl-card", timeout=10000, state="attached")
            assert page.eval_on_selector_all("#mixList .pl-card", "e => e.length") >= 1

        def a_playlist_plays_through_and_then_stops():
            """§134. "Play all" used to play the first episode and stop, and
            the What's next popup then counted down into a recommendation. A
            playlist now plays every episode once, in order, with a skip on
            the player - and at the end nothing else starts: the screen says
            which playlist is done for today.

            Driven by the skip button rather than by waiting out each episode,
            because both paths go through the same `advanceMix` and a fixture
            episode's length is not what is being checked.
            """
            ensure_account()
            page.evaluate("openPlayFAM()")
            page.wait_for_selector("#mixList .pl-card", timeout=10000, state="attached")
            page.evaluate("() => openMix(mixes[0].id)")
            page.wait_for_timeout(400)
            name, count = page.evaluate(
                "() => [mixById(currentMixId).name, mixById(currentMixId).items.length]")
            assert count >= 2, f"the fixture mix has {count} episode(s); need two"
            page.evaluate("playMix()")
            page.wait_for_timeout(2500)
            assert page.evaluate("() => mixPlay && mixPlay.order.length") == count, \
                "Play all did not queue the whole playlist"
            assert page.eval_on_selector("#mixSkipBtn", "e => !e.hidden"), \
                "no skip-to-next on the DailyFAM player"
            for step in range(1, count):
                # A real click, not `skipMixItem()`: the button once jumped
                # half its height when pressed (a transform lost to
                # `.mini-ctrl-btn:active`), so the release missed it and every
                # tap did nothing while the function itself worked.
                page.click("#mixSkipBtn", timeout=3000)
                page.wait_for_timeout(1200)
                assert page.evaluate("() => mixPlay && mixPlay.pos") == step, \
                    f"skip did not move to episode {step + 1}"
            # Back one (§550), by a real click, and forward again.
            assert page.eval_on_selector("#mixPrevBtn", "e => !e.hidden"), \
                "no back-an-episode on the playlist's player"
            page.click("#mixPrevBtn", timeout=3000)
            page.wait_for_timeout(1200)
            assert page.evaluate("() => mixPlay && mixPlay.pos") == count - 2, \
                "back did not go to the episode before"
            page.click("#mixSkipBtn", timeout=3000)
            page.wait_for_timeout(1200)
            assert page.evaluate("() => mixPlay && mixPlay.pos") == count - 1
            page.evaluate("skipMixItem()")
            page.wait_for_timeout(600)
            assert page.evaluate(
                "() => document.getElementById('mixDoneOverlay')"
                ".classList.contains('active')"), "the end of the playlist was not shown"
            said = page.text_content("#mixDoneH") or ""
            assert name in said and "for today" in said, f"the end screen said {said!r}"
            assert not page.evaluate("goDeeperIsOpen()"), \
                "an ended episode's Go Deeper ran after a playlist"
            assert page.evaluate("() => mixPlay === null"), "the queue kept going"
            assert page.eval_on_selector("#mixSkipBtn", "e => e.hidden"), \
                "the skip button outlived its playlist"
            assert page.eval_on_selector("#mixPrevBtn", "e => e.hidden"), \
                "the back button outlived its playlist"
            page.evaluate("closeMixDone(true)")
            page.wait_for_timeout(300)

        def a_playlist_goes_past_an_episode_that_fails():
            """An episode of a playlist that would not play - an error from the
            server, or the 45-second give-up - used to toast and leave the
            queue where it was, so the playlist stopped there. It now names
            the failure and plays the next one; two failures in a row end it.
            """
            ensure_account()
            page.evaluate("openPlayFAM()")
            page.wait_for_selector("#mixList .pl-card", timeout=10000, state="attached")
            page.evaluate("() => openMix(mixes[0].id)")
            page.wait_for_timeout(400)
            count = page.evaluate("() => mixById(currentMixId).items.length")
            assert count >= 2, f"the fixture mix has {count} episode(s); need two"
            page.evaluate("""() => {
                window.__play = FamAudio.play;
                FamAudio.play = function(q, m, h){
                  setTimeout(function(){ h.onError(new Error("The voice did not answer.")); }, 50);
                };
            }""")
            try:
                page.evaluate("playMix()")
                page.wait_for_timeout(800)
                assert page.evaluate("() => mixPlay === null"), \
                    "two failures in a row did not end the playlist"
                said = page.text_content("#toast") or ""
                assert "playlist stopped" in said, f"the end was not said: {said!r}"
                # One failure, then an episode that plays: the queue goes on.
                page.evaluate("""() => {
                    var n = 0;
                    FamAudio.play = function(q, m, h){
                      n += 1;
                      if(n === 1){ setTimeout(function(){ h.onError(new Error("boom")); }, 50); return; }
                      return window.__play.apply(FamAudio, arguments);
                    };
                }""")
                page.evaluate("playMix()")
                page.wait_for_timeout(800)
                assert page.evaluate("() => mixPlay && mixPlay.pos") == 1, \
                    "a failed episode did not move the playlist on"
                said = page.text_content("#toast") or ""
                assert "playing the next one" in said, f"the skip was not said: {said!r}"
            finally:
                page.evaluate("() => { FamAudio.play = window.__play; cancelGeneration(); endMixQueue(); }")
                page.wait_for_timeout(300)

        def the_new_mix_button_waits_for_an_account():
            """A mix is one of the things an account is *for*, so the "+" is
            not offered to somebody who cannot keep one.

            It used to be in the markup unconditionally: tapping it opened a
            naming modal, then a whole topic picker, and refused only at the
            save. A control with nothing behind it is worse than no control,
            and this one took two screens to say so. The sign-up buttons the
            locked note already draws are the way in.
            """
            page.evaluate("openPlayFAM()")
            page.wait_for_timeout(1200)
            assert page.eval_on_selector("#newMixBtn", "e => !e.hidden"), \
                "the new-mix + is hidden from a listener who has an account"
            page.evaluate("renderMixesLocked()")
            page.wait_for_timeout(200)
            assert page.eval_on_selector("#newMixBtn", "e => e.hidden"), \
                "the new-mix + is offered to a listener who cannot keep a mix"
            page.evaluate("renderMixList()")
            page.wait_for_timeout(200)
            assert page.eval_on_selector("#newMixBtn", "e => !e.hidden"), \
                "the new-mix + did not come back with the mixes"

        def a_locked_mix_list_keeps_the_topic_bank():
            """A 401 from `/api/mixes` says something about the account. It
            says nothing about `/api/topics`, which is not gated and answered
            on its own promise.

            `loadMixes` used to return on the locked branch before taking the
            bank off that promise, so `topicBank` stayed empty - and the
            picker reads an empty bank as "Could not load the topic list".
            Searching it offered nothing, which is why the (+) after a search
            had nothing to add: a fact about the listener's account, reported
            as a fact about the server.
            """
            page.evaluate(
                """() => {
                    window.__realFetch = window.fetch;
                    window.fetch = function (input, init) {
                        var url = typeof input === "string"
                                ? input : ((input && input.url) || "");
                        if (url.indexOf("/api/mixes") === 0) {
                            return Promise.resolve(
                                new Response("{}", { status: 401 }));
                        }
                        return window.__realFetch(input, init);
                    };
                    topicBank = [];
                }""")
            try:
                page.evaluate("openPlayFAM()")
                page.wait_for_timeout(1000)
                assert page.query_selector("#screen-playfam .locked-note"), \
                    "the stubbed 401 did not reach the locked branch"
                assert page.evaluate("topicBank.length") > 0, \
                    "a locked mix list emptied the topic bank"
                # The picker this used to search went with the 11.7 packet;
                # what is left to hold is the bank itself.
            finally:
                # An arrow function with no return value: `window.fetch = ...`
                # as an expression hands Playwright the function itself to
                # serialise, and the failure it raises names fetch, so it
                # reads exactly like the thing this check is testing.
                page.evaluate("() => { window.fetch = window.__realFetch; }")
                page.evaluate("openPlayFAM()")
                page.wait_for_timeout(1000)

        def the_search_page_picks_its_voice_from_the_bank():
            """Search is the one surface with a voice (§147): a chip between
            the length and the attach button opens the bank, and a choice
            shows on the chip and in Settings."""
            page.evaluate("setTab('home')")
            page.wait_for_timeout(300)
            chip = page.query_selector("#screen-home #voiceBubble")
            assert chip, "the search page has no voice control"
            # §190: bubbles under the bar, Length then Voice, and the
            # choice is not printed on them; Private is the third (§282),
            # a lock and its word since the 11.24 packet (§690: "add the
            # word Private on the lock too"), a bare lock before it.
            order = page.evaluate(
                """() => Array.from(document.querySelectorAll(
                    '#screen-home .fam-controls .search-bubble'))
                    .map(e => e.textContent.trim() || e.getAttribute('aria-label'))""")
            assert order == ["Length", "Voice", "Private"], f"the bubbles read {order}"
            page.evaluate("openVoiceMenu()")
            page.wait_for_timeout(250)
            labels = page.evaluate(
                "() => Array.from(document.querySelectorAll('.sheet-item'))"
                ".map(e => e.textContent.trim())")
            assert any(l.startswith("Nova") for l in labels), \
                f"the voice menu does not list the bank: {labels}"
            page.evaluate(
                """() => {
                    var rows = document.querySelectorAll('.sheet-item');
                    for (var i = 0; i < rows.length; i++) {
                        if (rows[i].textContent.indexOf('Nova') === 0) {
                            rows[i].click(); return;
                        }
                    }
                }""")
            page.wait_for_timeout(350)
            assert page.evaluate("selectedVoice") == "remote:nova"
            shown = page.text_content("#voiceBubble").strip()
            assert shown == "Voice", f"the voice bubble prints the choice: {shown!r}"

        def voice_search_words_can_be_corrected():
            try:
                voice_search_correction_steps()
            finally:
                page.evaluate("() => { closeVoiceSearch(); VOICE_AUTO_SEND_MS = 5000;"
                              " if (window.__runSearch2) runSearch = window.__runSearch2;"
                              " document.getElementById('searchInput').value = '';"
                              " delete window.SpeechRecognition;"
                              " window.webkitSpeechRecognition = undefined; paintVoiceMic(); }")

        def voice_search_correction_steps():
            """What voice search heard can be corrected before it is searched
            (§165, the 28/09 packet). Tapping the words puts the caret in
            them, stops the microphone and the countdown - somebody fixing a
            word does not want it sent by itself - and Search now, or Enter,
            searches the corrected words."""
            page.evaluate(
                """() => {
                    window.__fakeRecs = [];
                    window.SpeechRecognition = function(){ window.__fakeRecs.push(this); };
                    SpeechRecognition.prototype.start = function(){
                        var r = this; setTimeout(function(){ r.onstart && r.onstart(); }, 0);
                    };
                    SpeechRecognition.prototype.stop = function(){
                        var r = this; setTimeout(function(){ r.onend && r.onend(); }, 0);
                    };
                    SpeechRecognition.prototype.abort = function(){ this.aborted = true; };
                    window.__say = function(text, final){
                        var r = window.__fakeRecs[window.__fakeRecs.length - 1];
                        var res = [{ transcript: text }]; res.isFinal = !!final;
                        r.onresult({ results: [res] });
                    };
                    window.__searched = 0; window.__runSearch2 = runSearch;
                    runSearch = function(){ window.__searched++;
                        window.__q = document.getElementById('searchInput').value; };
                    VOICE_AUTO_SEND_MS = 900;
                }""")
            page.evaluate("setTab('home'); paintVoiceMic()")
            page.wait_for_timeout(200)
            page.click("#screen-home #voiceMicBtn")
            page.wait_for_timeout(150)
            page.evaluate("__say('what was the score of the dodges game', true)")
            page.evaluate("VOICE.rec.stop()")
            page.wait_for_timeout(150)
            assert page.evaluate("!!VOICE.countdown"), "the countdown did not start"
            editable = page.get_attribute("#vsWords", "contenteditable")
            assert editable == "true", f"the heard words cannot be edited ({editable!r})"
            page.click("#vsWords")
            page.wait_for_timeout(100)
            assert page.evaluate("VOICE.editing"), "tapping the words did not start editing"
            assert page.evaluate("!VOICE.countdown"), "the countdown kept running while editing"
            assert page.evaluate("!VOICE.listening && !VOICE.rec"), \
                "the microphone stayed on while editing"
            assert page.is_visible("#vsSend"), "Search now went away while editing"
            page.evaluate("""() => {
                var el = document.getElementById('vsWords');
                var r = document.createRange(); r.selectNodeContents(el);
                var s = getSelection(); s.removeAllRanges(); s.addRange(r);
            }""")
            page.keyboard.type("what was the score of the dodgers game")
            page.wait_for_timeout(1300)
            assert page.evaluate("window.__searched") == 0, \
                "it searched by itself while the words were being corrected"
            page.keyboard.press("Enter")
            page.wait_for_timeout(150)
            assert page.evaluate("window.__searched") == 1, "Enter did not search"
            assert page.evaluate("window.__q") == "what was the score of the dodgers game", \
                f"the uncorrected words were searched: {page.evaluate('window.__q')!r}"
            assert not page.is_visible("#voiceSearch"), "the voice screen stayed up"

        def the_search_bar_is_one_line_with_its_buttons_on_the_right():
            """§190, modelled on Google: the mic and attach inside the bar on
            its right, two bubbles under it, trending searches under those
            whether or not the box is focused, and two minutes again on
            coming back into the app."""
            page.evaluate("stopSpeech(); clearGenOverlay(); setTab('home')")
            page.fill("#searchInput", "")
            page.evaluate("document.activeElement && document.activeElement.blur()")
            page.wait_for_selector("#trendSearches .trend-chip", timeout=3000)
            geo = page.evaluate("""() => {
                var bar = document.getElementById('searchBar').getBoundingClientRect();
                var box = document.getElementById('searchInput').getBoundingClientRect();
                var at = document.getElementById('attachBtn').getBoundingClientRect();
                var bub = document.getElementById('lengthBubble').getBoundingClientRect();
                return {inBar: at.top >= bar.top && at.bottom <= bar.bottom,
                        right: at.left > box.right - 1, under: bub.top >= bar.bottom};
            }""")
            assert geo["inBar"] and geo["right"], f"attach is not on the bar's right: {geo}"
            assert geo["under"], f"the bubbles are not under the bar: {geo}"
            assert not page.is_visible("#searchGoBtn"), "go shows with nothing typed"
            page.type("#searchInput", "x")
            assert page.is_visible("#searchGoBtn"), "go did not appear once typed"
            assert not page.is_visible("#trendSearches"), "typing did not hide them"
            page.fill("#searchInput", "")
            page.evaluate("paintTrendSearches()")
            page.evaluate("selectedLengthMinutes = 5")
            page.evaluate("""() => {
                Object.defineProperty(document, 'visibilityState',
                    { value: 'visible', configurable: true });
                document.dispatchEvent(new Event('visibilitychange'));
                delete document.visibilityState;
            }""")
            assert page.evaluate("selectedLengthMinutes") == 1.5, \
                "coming back into the app kept the old length"

        def the_player_menu_and_the_queue():
            """§190: the three dots open Spotify's menu; Add to Queue puts the
            episode in the queue, Go to Queue lists it, and a DailyFAM tile's
            dots offer the same."""
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(500)
            page.evaluate("QUEUE = []; showScreen('player')")
            page.wait_for_timeout(200)
            page.click("#playerMore")
            page.wait_for_timeout(250)
            rows = page.evaluate(
                "() => Array.from(document.querySelectorAll('#sheetCard .sheet-item'))"
                ".map(e => e.textContent.trim())")
            for want in ("Share", "Add to myFAM Playlist", "Add to Queue", "Go to Queue"):
                assert want in rows, f"the player's menu has no {want!r}: {rows}"
            assert any(r.startswith("Closed captions") for r in rows), rows
            assert "Remove from this playlist" not in rows, \
                "Remove from this playlist outside a myFAM playlist"
            page.evaluate("closeSheet()")
            page.evaluate("openMyFamTab()")
            page.wait_for_selector("#myfamFeed [data-tile-more]", timeout=8000)
            page.evaluate("document.querySelector('#myfamFeed [data-tile-more]').click()")
            page.wait_for_timeout(250)
            rows = page.evaluate(
                "() => Array.from(document.querySelectorAll('#sheetCard .sheet-item'))"
                ".map(e => e.textContent.trim())")
            assert "Add to Queue" in rows and "Go to Queue" in rows, rows
            page.evaluate("""() => {
                var rows = document.querySelectorAll('#sheetCard .sheet-item');
                for (var i = 0; i < rows.length; i++)
                    if (rows[i].textContent.trim() === 'Add to Queue') { rows[i].click(); return; }
            }""")
            page.wait_for_timeout(200)
            assert page.evaluate("QUEUE.length") == 1, "the tile was not queued"
            page.evaluate("openQueue()")
            page.wait_for_timeout(200)
            # Each queued row has the three-line handle in place of the x (§954).
            listed = page.eval_on_selector_all("#sheetCard .q-item .q-handle", "e => e.length")
            assert listed == 1, f"the queue sheet lists {listed}"
            assert page.eval_on_selector_all("#sheetCard .q-rm", "e => e.length") == 0, "the x is back"
            page.evaluate("removeFromQueue(0); closeSheet(); QUEUE = []; drawMixSkip(false)")

        def the_queue_moves_by_hand():
            """§954: the queue reorders by its handle, a row swiped left is
            gone at release, a short swipe springs back, and a history row
            swiped right is queued - each gesture once, with nothing left
            moved or held when it ends."""
            def drag(x, y, dx, dy, steps=15):
                page.mouse.move(x, y)
                page.mouse.down()
                for k in range(1, steps + 1):
                    page.mouse.move(x + dx * k / steps, y + dy * k / steps)
                    page.wait_for_timeout(16)
                page.mouse.up()
            page.evaluate("QUEUE = [{query: 'a', minutes: 2, title: 'A'}, {query: 'b', minutes: 2, title: 'B'},"
                          " {query: 'c', minutes: 2, title: 'C'}]; drawMixSkip(false); openQueue()")
            page.wait_for_timeout(400)
            h = page.query_selector_all("#sheetCard .q-handle")[0].bounding_box()
            drag(h["x"] + h["width"] / 2, h["y"] + h["height"] / 2, 0, 150, 20)
            page.wait_for_timeout(400)
            order = page.evaluate("QUEUE.map(e => e.query).join('')")
            assert order != "abc" and order[0] == "b", f"the handle did not move the row: {order}"
            moved = page.evaluate("Array.from(document.querySelectorAll('#sheetCard .q-item'))"
                                  ".filter(e => e.style.transform).length")
            assert moved == 0, f"{moved} rows were left shifted after the drop"
            r = page.query_selector_all("#sheetCard .q-item")[0].bounding_box()
            sx, sy = r["x"] + r["width"] * 0.6, r["y"] + r["height"] / 2
            drag(sx, sy, -50, 0, 7)
            page.wait_for_timeout(500)
            assert page.evaluate("QUEUE.length") == 3, "a short swipe removed the row"
            drag(sx, sy, -140, 0)
            page.wait_for_timeout(60)
            assert page.evaluate("QUEUE.length") == 2, "a long swipe left did not remove the row at release"
            page.wait_for_timeout(700)
            left = page.eval_on_selector_all("#sheetCard .q-item", "e => e.length")
            assert left == 2, f"the queue sheet shows {left} rows, not 2"
            page.evaluate("closeSheet(); QUEUE = []; drawMixSkip(false)")
            page.wait_for_timeout(400)
            page.evaluate("navigate('history'); historyTab = '';"
                          " historyItems = [{at: Date.now() / 1000, title: 'Heard', query: 'h', minutes: 3,"
                          " surface: 'search', episode: 'e1'}]; renderHistory()")
            page.wait_for_timeout(400)
            r = page.query_selector("#histBody .sw-row").bounding_box()
            drag(r["x"] + 60, r["y"] + r["height"] / 2, 60, 0)
            page.wait_for_timeout(450)
            assert page.evaluate("QUEUE.length") == 0, "a short swipe right queued the row"
            drag(r["x"] + 60, r["y"] + r["height"] / 2, 160, 0)
            page.wait_for_timeout(600)
            got = page.evaluate("QUEUE.map(e => e.episode).join(',')")
            assert got == "e1", f"a swipe right did not queue the heard episode: {got!r}"
            assert page.evaluate("document.querySelector('#histBody .sw-body').style.transform") in ("", "translateX(0px)"), \
                "the row did not spring back"
            page.evaluate("QUEUE = []; drawMixSkip(false)")

        def round_two_motion_holds_nothing():
            """§298: every round-two movement is drawn over a change that has
            already happened - the icon, the badge, the queue and the page are
            already what they will be on the frame the movement starts - and
            every copy drawn for it is gone once it ends."""
            page.evaluate("openMessages()")
            page.wait_for_timeout(400)
            page.evaluate("setNowBarPlaying(true)")
            assert page.evaluate("document.getElementById('nowPlay').innerHTML.indexOf('<rect') >= 0"), \
                "the mini player's button did not say pause at once"
            page.evaluate("setNowBarPlaying(false)")
            page.evaluate("paintMessageBadges(2)")
            shown = page.evaluate("Array.from(document.querySelectorAll('#screen-messages [data-msg-badge]'))"
                                  ".map(b => !b.hidden && b.textContent)")
            assert shown and all(t == "2" for t in shown), f"the badge did not show 2 at once: {shown}"
            page.wait_for_timeout(350)
            page.evaluate("paintMessageBadges(0)")
            hidden = page.evaluate("Array.from(document.querySelectorAll('[data-msg-badge]')).every(b => b.hidden)")
            assert hidden, "a cleared badge was still showing"
            QUEUE_TWO = ("QUEUE = [{query: 'a', minutes: 2, title: 'First'},"
                         " {query: 'b', minutes: 2, title: 'Second'}]; drawMixSkip(false); openQueue()")
            page.evaluate(QUEUE_TWO)
            page.wait_for_timeout(300)
            page.evaluate("removeFromQueue(0)")
            assert page.evaluate("QUEUE.length") == 1, "the queue still held the removed episode"
            # The row on its way out is an inert copy (aria-hidden); the list
            # itself already holds only what is left.
            live = page.eval_on_selector_all("#sheetCard .q-item:not([aria-hidden]) .q-handle", "e => e.length")
            assert live == 1, f"the queue sheet lists {live} with handles, not 1"
            page.wait_for_timeout(600)
            copies = page.eval_on_selector_all("#sheetCard .q-item[aria-hidden]", "e => e.length")
            assert copies == 0, f"{copies} copies of the removed row were left in the queue"
            page.evaluate("setTab('home')")
            page.wait_for_timeout(400)
            page.evaluate("setPrivateSearch(true)")
            assert page.evaluate("document.getElementById('screen-home').classList.contains('private-search')"), \
                "private search was not on at once"
            page.wait_for_timeout(700)
            homes = page.eval_on_selector_all("[id='screen-home']", "e => e.length")
            assert homes == 1, f"{homes} copies of the search page were left behind"
            page.evaluate("setPrivateSearch(false)")
            page.wait_for_timeout(700)
            left = page.evaluate("document.querySelectorAll('.motion-icon, .motion-copy, [id=\"screen-home\"] ~ [id=\"screen-home\"]').length")
            assert left == 0, f"{left} motion copies were left on the page"
            page.evaluate("closeSheet(); QUEUE = []; drawMixSkip(false)")

        def round_three_motion_holds_nothing():
            """§640: the shared round-three picks. Curves and times are the
            named tokens, read alike by CSS and script; a tab change leaves
            nothing of the old tab on its first frame; a sheet closes as a
            transition, inert while it goes, and is gone after; a drag from
            the left edge goes back and a drag from the middle does not;
            the mini player's line is scaled, never sized; a line with Undo
            stays five seconds; and nothing drawn for any of it is left."""
            tokens = page.evaluate("""() => {
                var css = getComputedStyle(document.documentElement);
                return {out: css.getPropertyValue('--ease-out').trim(),
                        js: Motion.EASE.OUT, page: Motion.DUR.page, sheet: Motion.DUR.sheetIn};
            }""")
            assert tokens["out"].replace(" ", "") == "cubic-bezier(.32,.72,0,1)", tokens
            assert tokens["js"] == tokens["out"], f"Motion does not read the CSS's curve: {tokens}"
            assert tokens["page"] == 340 and tokens["sheet"] == 280, tokens
            page.evaluate("stopSpeech(); clearGenOverlay(); setTab('home')")
            page.wait_for_timeout(400)
            page.evaluate("setTab('myfam')")
            leaving = page.evaluate("document.querySelectorAll('.screen.leaving').length")
            assert leaving == 0, "the old tab was still drawn on the new tab's first frame"
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-myfam"
            page.wait_for_timeout(400)
            # A sheet: open, then closed half way - it turns round, inert.
            page.evaluate("openLengthMenu()")
            page.wait_for_timeout(120)
            page.evaluate("closeSheet()")
            state = page.evaluate("""() => { var o = document.getElementById('sheetOverlay');
                return {closing: o.classList.contains('closing'), inert: o.inert,
                        active: o.classList.contains('active')}; }""")
            assert state["closing"] and state["inert"] and not state["active"], \
                f"a closing sheet was not held, inert, on its way out: {state}"
            page.wait_for_timeout(400)
            state = page.evaluate("""() => { var o = document.getElementById('sheetOverlay');
                return {closing: o.classList.contains('closing'), inert: o.inert,
                        shown: getComputedStyle(o).display}; }""")
            assert not state["closing"] and not state["inert"] and state["shown"] == "none", \
                f"the sheet was left behind: {state}"
            # Back by a drag from the left edge, under the finger.
            page.evaluate("setTab('profile'); openSettings()")
            page.wait_for_timeout(500)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-settings"
            frame = page.eval_on_selector(".screen.active", "e => { var r = e.getBoundingClientRect();"
                                          " return {x: r.left, y: r.top + 24, w: r.width}; }")
            # From the middle: a sideways drag is not a back.
            page.mouse.move(frame["x"] + frame["w"] / 2, frame["y"])
            page.mouse.down()
            page.mouse.move(frame["x"] + frame["w"] / 2 + 150, frame["y"], steps=6)
            page.mouse.up()
            page.wait_for_timeout(300)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-settings", \
                "a drag from the middle of the page went back"
            page.mouse.move(frame["x"] + 6, frame["y"])
            page.mouse.down()
            page.mouse.move(frame["x"] + 60, frame["y"], steps=4)
            moved = page.eval_on_selector("#screen-settings", "e => e.style.transform")
            assert "translateX" in moved, f"the page did not follow the finger: {moved!r}"
            page.mouse.move(frame["x"] + frame["w"] * 0.7, frame["y"], steps=4)
            page.mouse.up()
            page.wait_for_timeout(50)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-profile", \
                "a drag from the left edge past half way did not go back"
            page.wait_for_timeout(600)
            left = page.evaluate("""() => ({
                leaving: document.querySelectorAll('.screen.leaving, .screen.arriving').length,
                styled: document.getElementById('screen-settings').style.transform})""")
            assert left["leaving"] == 0 and not left["styled"], f"the drag left the page moved: {left}"
            # The mini player's line is scaled from its left edge, never sized.
            fill = page.eval_on_selector("#nowFill", "e => getComputedStyle(e).transformOrigin")
            assert fill.startswith("0px"), f"the mini player's line is not drawn from its left: {fill}"
            assert page.evaluate("SNACK_ACTION_MS") >= 5000, "an Undo line stays under five seconds"
            page.evaluate("setTheme(document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark')")
            assert page.evaluate("document.documentElement.classList.contains('theme-switching')"), \
                "a theme change did not turn transitions off while it happened"
            page.wait_for_timeout(300)
            left = page.evaluate("""() => document.documentElement.classList.contains('theme-switching')
                + document.querySelectorAll('.motion-ghost, .motion-icon, .motion-copy, .motion-lab,'
                + ' .motion-title, .motion-row, .motion-roll-old').length""")
            assert left == 0, f"{left} motion copies (or the theme switch) were left behind"
            page.evaluate("setTab('home')")
            page.wait_for_timeout(300)

        def dailyfam_motion_holds_nothing():
            """§641: dailyFAM's round-three picks. A tapped tile's picture
            grows into the loader and the loader's picture flies on into the
            player - never a second copy of the tile while the loader is up;
            View more opens on the rail's own tiles; Refresh does not flash
            its spinner; a save lights on the tap; Not interested and Pick
            up's X leave at once, offer Undo, and send nothing until the line
            goes; a story pulled down closes and one pulled sideways turns
            back; a reply's words rise out of the box - and nothing drawn for
            any of it is left behind."""
            ensure_account()
            page.evaluate("Tour.on() && Tour.skip(); document.querySelectorAll('.modal-overlay.active,"
                          " .sheet-overlay.active').forEach(function(e){ e.classList.remove('active'); })")
            page.evaluate("stopSpeech(); clearGenOverlay(); openMyFamTab()")
            page.wait_for_selector("#myfamFeed .feed-rail > .seed-card[data-topic]", timeout=10000)
            page.wait_for_timeout(500)
            # The fixture's tiles carry no pictures: the first one is given one.
            page.evaluate("""() => {
                var card = document.querySelector('#myfamFeed .feed-rail > .seed-card[data-topic]');
                var t = myFamTopics[card.getAttribute('data-topic')];
                t.thumb = 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg"'
                    + ' width="40" height="30"><rect width="40" height="30" fill="#b85"/></svg>');
                var th = card.querySelector('.seed-thumb');
                if (!th.querySelector('.seed-img')) {
                    var img = document.createElement('img');
                    img.className = 'seed-img'; img.src = t.thumb;
                    th.insertBefore(img, th.firstChild);
                }
                window.__pictured = card.getAttribute('data-topic');
            }""")
            page.wait_for_timeout(200)
            assert page.evaluate("Motion.DUR.loaderOut") == 340 and page.evaluate("Motion.DUR.arrive") == 350
            # One picture: a tile's own copy never flies over the loader.
            page.evaluate("""() => {
                var seen = window.__hand = { twice: false, into: false, out: false };
                var ld = document.getElementById("famLoading");
                if (window.__handWatch) window.__handWatch.disconnect();
                window.__handWatch = new MutationObserver(function () {
                    var up = ld.classList.contains("active");
                    if (up && document.querySelector(".frame > .motion-ghost")) seen.twice = true;
                    if (document.querySelector(".motion-loader-pic")) seen.into = true;
                    if (document.querySelector(".motion-loader-out")) seen.out = true;
                });
                window.__handWatch.observe(document.querySelector(".frame"), { childList: true });
            }""")
            # Clear of the card's own controls (save, the dots, friends' faces).
            page.click("#myfamFeed .seed-card[data-topic]:has(.seed-img) .seed-thumb",
                       position={"x": 12, "y": 34})
            page.wait_for_selector("#screen-player.active", timeout=15000)
            page.wait_for_timeout(900)
            seen = page.evaluate("() => { window.__handWatch.disconnect(); return window.__hand; }")
            assert not seen["twice"], "a copy of the tile flew while the loader was up"
            assert seen["into"], "the tile's picture did not grow into the loader"
            assert seen["out"], "the loader did not hand over to the player"
            page.evaluate("stopSpeech(); clearGenOverlay(); goBack()")
            page.wait_for_timeout(500)
            # View more opens on the rail's tiles, before any answer.
            drawn = page.evaluate("""() => { openSection('from_history');
                return [document.querySelectorAll('#sectionGrid .seed-card[data-topic]').length,
                        (railTiles.from_history || []).length]; }""")
            assert drawn[0] and drawn[0] == drawn[1], f"View more opened on {drawn[0]} of the rail's {drawn[1]}"
            page.wait_for_timeout(800)
            if page.is_visible("#sectionRefresh"):
                spun = page.evaluate("() => { refreshSection(); return document.getElementById('sectionRefresh')"
                                     ".classList.contains('spinning'); }")
                assert not spun, "Refresh's spinner showed on the press, before 300 ms"
                page.wait_for_timeout(900)
            page.evaluate("goBack()")
            page.wait_for_timeout(500)
            # A save lights on the tap, before the server has answered.
            lit = page.evaluate("""() => { var b = document.querySelector('#myfamFeed .seed-card[data-topic] .tile-save:not(.saved-on)');
                if (!b) return true; b.click(); return b.classList.contains('saved-on'); }""")
            assert lit, "a tile's save did not light on the tap"
            page.wait_for_timeout(1200)
            # Not interested: gone at once, Undo, and nothing sent until the line goes.
            page.evaluate("""() => { window.__notint = [];
                window.__realRecord = window.__realRecord || recordFamEvent;
                window.recordFamEvent = function (kind) { if (kind === 'not_interested') window.__notint.push(arguments[1]);
                    return window.__realRecord.apply(this, arguments); }; }""")
            tid = page.evaluate("() => document.querySelector('#myfamFeed .feed-rail > [data-topic]').getAttribute('data-topic')")
            page.evaluate("id => tileNotInterested(id)", tid)
            gone = page.evaluate("id => !document.querySelector('#myfamFeed [data-topic=\"' + id + '\"]')", tid)
            assert gone, "a tile waved off was still on the page"
            assert page.is_visible("#snackAct") and page.text_content("#snackAct") == "Undo", "no Undo on the line"
            assert page.evaluate("window.__notint.length") == 0, "not interested was sent before its Undo was over"
            page.click("#snackAct")
            page.wait_for_timeout(500)
            back = page.evaluate("id => !!document.querySelector('#myfamFeed .feed-rail > [data-topic=\"' + id + '\"]')", tid)
            assert back, "Undo did not put the tile back"
            assert page.evaluate("window.__notint.length") == 0, "an undone not interested was sent"
            page.evaluate("id => { tileNotInterested(id); hideSnack(); }", tid)
            assert page.evaluate("window.__notint.length") == 1, "not interested was not sent when its line went"
            page.evaluate("window.recordFamEvent = window.__realRecord")
            page.evaluate("Tour.on() && Tour.skip()")
            page.wait_for_timeout(500)
            # A story: pulled down it closes, pulled sideways it comes back.
            face = story_face()
            if face:
                def open_story():
                    page.click(face)
                    page.wait_for_selector("#storyOverlay:not([hidden])", timeout=5000)
                    page.wait_for_timeout(400)
                    return page.eval_on_selector("#storyOverlay", "e => { var r = e.getBoundingClientRect();"
                                                 " return {x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width}; }")
                at = open_story()
                fill = page.eval_on_selector("#storyBars .story-bar.on i", "e => getComputedStyle(e).transform")
                assert fill.startswith("matrix"), f"the story's bar is not drawn by scale: {fill}"
                page.mouse.move(at["x"] + 40, at["y"])
                page.mouse.down()
                page.mouse.move(at["x"] - 20, at["y"], steps=4)
                moved = page.eval_on_selector("#storyOverlay", "e => e.style.transform")
                assert moved, "a sideways drag did not move the story under the finger"
                page.wait_for_timeout(150)
                page.mouse.up()
                page.wait_for_timeout(700)
                left = page.evaluate("""() => ({ t: document.getElementById('storyOverlay').style.transform,
                    n: document.querySelectorAll('.motion-story-back, .motion-shade').length,
                    open: !document.getElementById('storyOverlay').hidden })""")
                assert left["open"] and not left["t"] and not left["n"], f"a short sideways drag was left: {left}"
                # The reply's words rise out of the box.
                if page.is_visible("#storyReplyInput"):
                    page.fill("#storyReplyInput", "Nice")
                    page.press("#storyReplyInput", "Enter")
                    assert page.evaluate("document.querySelectorAll('.motion-words').length") == 1, \
                        "the sent words did not rise out of the box"
                    assert page.input_value("#storyReplyInput") == "", "the reply box was not emptied at once"
                    page.wait_for_timeout(500)
                page.mouse.move(at["x"], at["y"] - 100)
                page.mouse.down()
                page.mouse.move(at["x"], at["y"] + 60, steps=6)
                pulled = page.eval_on_selector("#storyOverlay", "e => e.style.transform")
                assert "translateY" in pulled and "scale" in pulled, f"a drag down did not follow the finger: {pulled!r}"
                page.mouse.up()
                page.wait_for_timeout(100)
                assert page.eval_on_selector("#storyOverlay", "e => e.hidden"), "a story pulled down did not close"
                page.wait_for_timeout(600)
                # §646: a mouse turned to the next friend's and let go off the
                # story (over the turning copy, which takes no pointer) still
                # ends the turn - it was left half-turned, paused, for good.
                page.evaluate("""() => { var now = Date.now() / 1000, i = yfCircle.findIndex(hasStories);
                    yfCircle.splice(i + 1, 0, { user_id: "u_smoke_next", name: "Nia Next", handle: "nianext", avatar: "",
                      stories: [{ at: now - 120, title: "Why ice floats", query: "why ice floats", minutes: 1.5 }] });
                    paintMyFamCircle(); }""")
                at = open_story()
                page.mouse.move(at["x"] + 120, at["y"])
                page.mouse.down()
                page.mouse.move(at["x"] - 40, at["y"], steps=5)
                assert page.evaluate("document.querySelectorAll('.motion-story-back').length") == 1, \
                    "a sideways drag toward the next friend did not turn the cube"
                page.mouse.move(at["x"] - 150, at["y"] + 300, steps=5)
                page.mouse.up()
                page.wait_for_timeout(800)
                turned = page.evaluate("""() => ({ t: document.getElementById('storyOverlay').style.transform,
                    n: document.querySelectorAll('.motion-story-back, .motion-shade').length,
                    held: storyHeld, open: !document.getElementById('storyOverlay').hidden })""")
                assert not turned["t"] and not turned["n"] and not (turned["open"] and turned["held"]), \
                    f"a mouse let go off the story left the turn stuck: {turned}"
                # Closed mid-turn: nothing of the cube outlives the viewer.
                if not page.eval_on_selector("#storyOverlay", "e => e.hidden"):
                    page.evaluate("closeStory()")
                    page.wait_for_timeout(500)
                at = open_story()
                page.mouse.move(at["x"] + 40, at["y"])
                page.mouse.down()
                page.mouse.move(at["x"] - 30, at["y"], steps=4)
                page.evaluate("closeStory()")
                page.mouse.up()
                page.wait_for_timeout(600)
                assert page.evaluate("document.querySelectorAll('.motion-story-back, .motion-shade, .story[aria-hidden=true]').length") == 0, \
                    "a story closed mid-turn left its cube on screen"
                page.evaluate("yfCircle = yfCircle.filter(function(p){ return p.user_id !== 'u_smoke_next'; }); paintMyFamCircle()")
            left = page.evaluate("""() => document.querySelectorAll('.motion-loader-pic, .motion-loader-out,'
                + ' .motion-leave, .motion-words, .motion-shade, .motion-gold-was, .motion-dg, .motion-story-back,'
                + ' .motion-ghost, .motion-lab').length""")
            assert left == 0, f"{left} of dailyFAM's motion copies were left behind"
            page.evaluate("hideSnack(); setTab('home')")
            page.wait_for_timeout(300)

        def myfam_motion_holds_nothing():
            """§642: myFAM's round-three picks. The tabs' underline slides and
            the old list leaves as a copy; a category chip keeps its element
            and the X comes at once; a mix's switch changes on the tap and
            slides the knob that was there; Add topics' (+) flips its row on
            the tap; a refused reorder goes back; Back from a mix and from Add
            topics is a pop; the glide's pill and lit card are drawn by
            transform; a finished mix files its cards - and nothing drawn for
            any of it is left behind."""
            ensure_account()
            page.evaluate("Tour.on() && Tour.skip(); stopSpeech(); clearGenOverlay();"
                          " document.querySelectorAll('.modal-overlay.active, .sheet-overlay.active')"
                          ".forEach(function(e){ e.classList.remove('active'); })")
            page.evaluate("openPlayFAM()")
            page.wait_for_selector("#mixList .pl-card[data-mix]", timeout=10000)
            page.wait_for_timeout(600)
            assert page.evaluate("Motion.DUR.glide") == 300 and page.evaluate("Motion.DUR.knob") == 220
            # Tabs: one underline, slid; the old list leaves as a copy.
            page.click("#pfTabCats")
            moved = page.evaluate("""() => ({ cats: !document.querySelector('#screen-playfam .pf-tabs').classList.contains('first'),
                copy: document.querySelectorAll('.motion-panel').length })""")
            assert moved["cats"] and moved["copy"] == 1, f"the tab did not slide its underline and nudge: {moved}"
            page.wait_for_timeout(500)
            assert page.evaluate("document.querySelectorAll('.motion-panel').length") == 0, "the old tab's copy was left"
            # A list picked: its name on the tap, with no loading flash.
            page.click("#explorePick .ex-pick")
            page.evaluate("document.querySelector('#exMenu [role=group]:last-child .ex-opt').click()")
            assert page.inner_text("#explorePick .ex-pick") == page.evaluate("catData.facets[0].label"), \
                "the dropdown did not say the list picked"
            assert not page.query_selector("#catPanel .xp-wait"), "the waiting cards flashed on the tap"
            page.wait_for_timeout(900)
            page.evaluate("pickCategory('')")
            page.wait_for_timeout(500)
            page.click("#pfTabMixes")
            page.wait_for_timeout(500)
            # Cards not seen are dealt; a card whose stack changed reshuffles.
            dealt = page.evaluate("""() => { mixCardsSeen = {}; document.getElementById('mixList')._drawn = null;
                renderMixList(); return Array.prototype.filter.call(document.querySelectorAll('#mixList .pl-card[data-mix]'),
                  function(c){ return c.getAnimations().length; }).length; }""")
            assert dealt >= 1, "no mix card was dealt on first sight"
            page.wait_for_timeout(700)
            again = page.evaluate("""() => { renderMixList(); document.getElementById('mixList')._drawn = null; renderMixList();
                return document.querySelectorAll('#mixList .pl-card[data-mix]')[0].getAnimations().length; }""")
            assert again == 0, "a card seen before was dealt again"
            # Inside a mix: the switch changes on the tap, in place.
            page.evaluate("document.querySelector('#mixList .pl-card[data-mix]').click()")
            page.wait_for_selector("#screen-mixdetail.active", timeout=5000)
            page.wait_for_timeout(500)
            if page.query_selector("#mixBody .mix-vis"):
                lit = page.evaluate("""() => { var sw = document.querySelector('#mixBody .mix-switch');
                    window.__knob = sw; var was = sw.classList.contains('on');
                    document.querySelector('#mixBody .mix-vis').click();
                    return [was, sw.classList.contains('on')]; }""")
                assert lit[0] != lit[1], "the switch waited for the server"
                page.wait_for_timeout(900)
                assert page.evaluate("window.__knob.isConnected"), "the page was redrawn under the switch"
                page.evaluate("document.querySelector('#mixBody .mix-vis').click()")
                page.wait_for_timeout(700)
            # A refused reorder goes back where the server has it.
            if page.evaluate("document.querySelectorAll('#mixOrder > .mix-topic').length") >= 2:
                order = page.evaluate("""() => { window.__realFetch = window.__realFetch || window.fetch;
                    window.fetch = function(u, o){ if(o && o.method === 'PATCH')
                        return Promise.resolve(new Response(JSON.stringify({error: 'No'}), {status: 400}));
                      return window.__realFetch.apply(this, arguments); };
                    var keys = Array.prototype.map.call(document.querySelectorAll('#mixOrder > .mix-topic'),
                                                        function(r){ return r.getAttribute('data-key'); });
                    moveMixTopic(0, 1); return keys; }""")
                page.wait_for_timeout(900)
                back = page.evaluate("""() => { window.fetch = window.__realFetch;
                    return Array.prototype.map.call(document.querySelectorAll('#mixOrder > .mix-topic'),
                                                    function(r){ return r.getAttribute('data-key'); }); }""")
                assert back == order, f"a refused reorder stayed drawn: {order} -> {back}"
            # Add topics: the (+) flips on the tap; Back is a pop.
            depth = page.evaluate("stack.length")
            page.evaluate("openAddTopics()")
            page.wait_for_selector("#screen-addtopics.active", timeout=5000)
            page.wait_for_timeout(600)
            if page.query_selector("#addTopicsBody .mix-topic-act[data-id]"):
                flipped = page.evaluate("""() => { var b = document.querySelector('#addTopicsBody .mix-topic-act[data-id]');
                    var row = b.closest('.mix-topic'), was = row.classList.contains('chosen');
                    b.click(); return [was, row.classList.contains('chosen')]; }""")
                assert flipped[0] != flipped[1], "Add topics' (+) waited for the server"
                page.wait_for_timeout(700)
            page.evaluate("closeAddTopics()")
            page.wait_for_timeout(500)
            assert page.evaluate("stack.length") == depth and page.evaluate(
                "document.getElementById('screen-mixdetail').classList.contains('active')"), \
                "Back from Add topics pushed a second mix page"
            page.evaluate("closeMixPage()")
            assert page.evaluate("document.getElementById('screen-mixdetail').classList.contains('leaving')"), \
                "Back from a mix was not a pop"
            page.wait_for_timeout(500)
            assert page.evaluate("document.getElementById('screen-playfam').classList.contains('active')")
            # The glide: its pill and lit card by transform, never width.
            page.evaluate("document.querySelector('#mixList .pl-card[data-mix]').click()")
            page.wait_for_selector("#screen-mixdetail.active", timeout=5000)
            page.wait_for_timeout(400)
            if page.evaluate("(mixById(currentMixId).items || []).length") > 1:
                page.evaluate("""() => { window.__glide = null; var real = Motion.glide;
                    Motion.glide = function(el){ real.apply(this, arguments);
                      var c = el.querySelector('.fam-glide-card.on'), p = el.querySelector('.fam-glide-pill');
                      var moving = c ? c.getAnimations().length : 0;
                      if(c) c.getAnimations().forEach(function(a){ a.finish(); });
                      window.__glide = { t: c ? getComputedStyle(c).transform : '', pill: !!p,
                                         w: p ? p.offsetWidth : 0, moving: moving };
                      Motion.glide = real; };
                    playMix(); }""")
                page.wait_for_function("() => window.__glide", timeout=5000)
                pose = page.evaluate("window.__glide")
                assert pose["moving"], f"the lit card did not lift: {pose}"
                assert pose["t"].startswith("matrix(1.05"), f"the lit card is not lifted by scale: {pose}"
                assert pose["pill"] and pose["w"] == 18, f"the dot's pill is not drawn: {pose}"
                page.evaluate("stopSpeech(); clearGenOverlay(); endMixQueue()")
                page.wait_for_timeout(400)
            # Create: the mix's page takes the naming screen's place, the
            # folder flying to its cover; Back goes to the grid.
            page.evaluate("stopSpeech(); clearGenOverlay(); stack = ['playfam']; showScreen('playfam')")
            page.evaluate("openNewMix()")
            page.wait_for_selector("#screen-newmix.active", timeout=5000)
            page.wait_for_timeout(500)
            page.fill("#nmInput", "Smoke run club")
            page.evaluate("""() => { window.__cover = false; var o = new MutationObserver(function(){
                if (document.querySelector('.motion-cover')) window.__cover = true; });
                o.observe(document.querySelector('.frame'), { childList: true }); window.__coverWatch = o; }""")
            page.click("#nmCreate")
            page.wait_for_selector("#screen-mixdetail.active", timeout=5000)
            made = page.evaluate("() => { window.__coverWatch.disconnect(); return [stack.slice(), window.__cover]; }")
            assert "newmix" not in made[0], f"the naming screen stayed under the new mix: {made[0]}"
            assert made[1], "the folder did not fly to the new mix's cover"
            page.wait_for_timeout(700)
            # A mix played through files its cards and draws the check.
            page.evaluate("""() => { mixPlay = { name: 'Morning', id: '', pos: 1, key: '', played: {0: true, 1: true},
                order: [{ title: 'A' }, { title: 'B' }] }; finishMix(); }""")
            filed = page.evaluate("document.querySelectorAll('#mixDoneDeck .mixdone-c').length")
            assert filed == 2, f"the finished mix filed {filed} cards"
            page.wait_for_timeout(1300)
            page.evaluate("closeMixDone(false)")
            page.evaluate("stack = ['playfam']; setTab('home')")
            page.wait_for_timeout(500)
            left = page.evaluate("""() => document.querySelectorAll('.motion-panel, .motion-cover,'
                + ' .motion-name, .motion-copy, .motion-leave, .motion-line-was, .motion-loader-out').length""")
            assert left == 0, f"{left} of myFAM's motion copies were left behind"

        def search_motion_holds_nothing():
            """§643: search's round-three picks. Go takes the mic's slot; a
            changed length turns the stopwatch's hand; the loader opens on the
            press, over a FAM that glides into it, and a cancel leaves it as a
            copy and puts the question back, sending nothing; a step checks
            off with a ring on the chevrons' beat that stops with the loader;
            the loader opens onto the player through a hole; trending arrives
            once; Go Deeper's chip sends the line under the finger; the lock
            swaps; "type your own" swaps in one cell - and nothing drawn for
            any of it is left behind."""
            page.evaluate("Tour.on() && Tour.skip(); stopSpeech(); clearGenOverlay(); stack = ['home']; setTab('home');"
                          " document.querySelectorAll('.modal-overlay.active, .sheet-overlay.active')"
                          ".forEach(function(e){ e.classList.remove('active'); })")
            page.wait_for_timeout(400)
            assert page.evaluate("Motion.DUR.iris") == 340 and page.evaluate("Motion.DUR.beat") == 2400
            # Go takes the mic's slot, which never moves.
            page.fill("#searchInput", "")
            page.evaluate("paintSearchBar()")
            clip = page.evaluate("document.getElementById('attachBtn').getBoundingClientRect().left")
            page.type("#searchInput", "t")
            assert page.evaluate("document.getElementById('barSlot').classList.contains('typing')"), "go did not take the slot"
            assert page.is_visible("#searchGoBtn"), "go is not shown in the mic's slot"
            assert abs(page.evaluate("document.getElementById('attachBtn').getBoundingClientRect().left") - clip) < 1, \
                "the clip moved when go came"
            page.fill("#searchInput", "")
            page.evaluate("paintSearchBar()")
            # A changed length: the stopwatch's hand turns, the word is not printed.
            page.evaluate("selectedLengthMinutes = 1.5; openLengthMenu()")
            page.wait_for_timeout(350)
            page.evaluate("""() => { var it = Array.prototype.filter.call(document.querySelectorAll('#sheetCard .sheet-item'),
                function(e){ return e.textContent.indexOf('3 min') === 0; })[0]; it.click(); }""")
            turning = page.evaluate("document.querySelector('#lengthBubble .ack-hand').getAnimations().length")
            assert turning == 1, "the stopwatch's hand did not turn for a changed length"
            assert "3" not in page.text_content("#lengthBubble"), "the bubble printed the length"
            page.wait_for_timeout(800)
            page.evaluate("selectedLengthMinutes = 1.5; paintLengthControls()")
            # The loader opens on the press, while the speller is still out.
            page.evaluate("""() => { window.__gen = 0; window.__generate = generate; generate = function(){ window.__gen++; };
                window.__ac = acCorrectQuestion; AI_CONSENT = AI_CONSENT || {}; AI_CONSENT.given = true;
                acCorrectQuestion = function(t){ return new Promise(function(done){
                  setTimeout(function(){ done({ query: t, title: t }); }, 400); }); }; }""")
            page.fill("#searchInput", "how do tides work")
            opened = page.evaluate("""() => { runSearch(); var l = famLoadingEl();
                return { up: l.classList.contains('active') && l.classList.contains('stepped'),
                         mark: document.querySelectorAll('.motion-mark').length,
                         rows: l.querySelector('.fam-steps li').getAnimations().length }; }""")
            assert opened["up"], f"the loader waited for the speller: {opened}"
            assert opened["rows"] > 0, f"the five rows did not rise in: {opened}"
            # Cancel under it: a copy leaves, nothing is sent, the words stay.
            left = page.evaluate("""() => { document.getElementById('famLoadingCancel').click();
                return { up: famLoadingEl().classList.contains('active'),
                         copy: document.querySelectorAll('.motion-loader-out').length }; }""")
            assert not left["up"] and left["copy"] == 1, f"the loader did not leave as a copy: {left}"
            page.wait_for_timeout(700)
            assert page.evaluate("window.__gen") == 0, "a search cancelled under the loader was sent"
            assert page.input_value("#searchInput") == "how do tides work", "cancelling lost the question"
            page.evaluate("() => { generate = window.__generate; acCorrectQuestion = window.__ac; }")
            page.fill("#searchInput", "")
            page.evaluate("paintSearchBar()")
            # A step checks off; the next ring beats; it all stops with the loader.
            rings = page.evaluate("""() => { openGenOverlayNow(); paintGenSteps(1);
                var lis = document.querySelectorAll('#famLoading .fam-steps li');
                return { done: lis[0].classList.contains('done'),
                         ring: lis[1].querySelector('.fam-step-ring').getAnimations().length }; }""")
            assert rings["done"] and rings["ring"] == 1, f"a step did not check off with its ring: {rings}"
            page.wait_for_timeout(500)
            # It opens onto the player through a hole from the chevrons.
            hole = page.evaluate("""() => { handOffGenOverlay(); var c = document.querySelector('.motion-loader-out');
                return { up: famLoadingEl().classList.contains('active'), clip: c ? getComputedStyle(c).clipPath : '',
                         beats: Array.prototype.reduce.call(document.querySelectorAll('#famLoading .fam-step-ring'),
                           function(n, r){ return n + r.getAnimations().length; }, 0) }; }""")
            assert not hole["up"] and hole["clip"].startswith("path("), f"the loader did not open as an iris: {hole}"
            assert hole["beats"] == 0, "a step's ring kept beating after the loader went"
            page.wait_for_timeout(500)
            # Trending: a search not shown before arrives; a redraw moves nothing.
            arrived = page.evaluate("""() => { TREND_SEARCHES = [{ query: 'q-' + Date.now(), title: 'A new one' }];
                paintTrendSearches(); var c = document.querySelector('#trendList .trend-chip');
                var first = c ? c.getAnimations().length : -1; paintTrendSearches();
                return [first, document.querySelector('#trendList .trend-chip').getAnimations().length]; }""")
            assert arrived[0] > 0, f"a new trending search did not arrive: {arrived}"
            page.wait_for_timeout(400)
            assert page.evaluate("document.querySelector('#trendList .trend-chip').getAnimations().length") == 0
            # Go Deeper: the line under the finger is the line sent.
            sent = page.evaluate("""() => { window.__fu = startFollowUp; var got = null;
                startFollowUp = function(v){ got = v; };
                // A real way down on the chip: with none there is no chip, and
                // no line built from the title (§807).
                TOPICS['__gd'] = { title: 'Tides' }; currentPlayingTopicKey = '__gd';
                episodeThread = 'How the Moon pulls the spring tides';
                goDeeperBaseOverride = null; goDeeperThreadOverride = ''; showGoDeeperModal(1.5);
                var chip = document.getElementById('goDeeperSuggestion'), seen = chip.querySelector('.chip-line').textContent;
                chip.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
                episodeThread = 'Something else entirely'; showThreadSuggestion();
                var under = chip.querySelector('.chip-line').textContent;
                window.dispatchEvent(new PointerEvent('pointerup', { bubbles: true }));
                chip.click(); startFollowUp = window.__fu; episodeThread = '';
                return { seen: seen, under: under, got: got }; }""")
            assert sent["under"] == sent["seen"], f"the line swapped under the finger: {sent}"
            assert sent["got"] == sent["seen"], f"Go Deeper sent a line nobody read: {sent}"
            # A suggestion is drawn as a sentence (the owner, 12.8); the line
            # sent is the one as written.
            drawn = page.evaluate("""() => { goDeeperHold.until = 0; episodeThread = 'how the tides turn';
                episodeThreads = ['how the tides turn', 'why neap tides are weak'];
                showThreadSuggestion();
                var r = [document.querySelector('#goDeeperSuggestion .chip-line').textContent,
                         document.querySelector('#goDeeperThreads .deeper-thread').textContent];
                episodeThread = ''; episodeThreads = []; return r; }""")
            assert drawn == ["How the tides turn", "Why neap tides are weak"], drawn
            page.evaluate("closeGoDeeper(); delete TOPICS['__gd']; currentPlayingTopicKey = null;")
            page.wait_for_timeout(400)
            # The lock swaps on the icon spring, on the tap (one already
            # explained on this device: the first tap's sheet is §690's own
            # check below).
            page.evaluate("localStorage.setItem('fam.privateExplained', '1')")
            was = page.evaluate("privateSearch")
            swapped = page.evaluate("""() => { document.getElementById('privateBubble').click();
                return document.querySelectorAll('.motion-icon').length; }""")
            assert swapped >= 1, "the lock did not swap its icon"
            page.wait_for_timeout(500)
            page.evaluate("document.getElementById('privateBubble').click()")
            assert page.evaluate("privateSearch") == was
            page.wait_for_timeout(500)
            # "Type your own" becomes the field in the pill's own cell.
            own = page.evaluate("""() => { TOPICS['__r'] = { title: 'United', prompt: 'how did united do' };
                askReading('__r', null, ['Manchester United', 'DC United']); openReadingOwn();
                var cell = document.querySelector('.reading-own-cell');
                return { copy: cell.querySelectorAll('.motion-own').length,
                         focus: document.activeElement && document.activeElement.id }; }""")
            assert own["copy"] == 1 and own["focus"] == "readingOwnInput", f"the pill did not swap in place: {own}"
            page.evaluate("answerReading(''); delete TOPICS['__r'];")
            page.wait_for_timeout(500)
            left = page.evaluate("""() => document.querySelectorAll('.motion-mark, .motion-loader-out, .motion-left,'
                + ' .motion-own, .vs-ripple, .motion-icon').length""")
            assert left == 0, f"{left} of search's motion copies were left behind"
            page.evaluate("setTab('home')")

        def messages_motion_holds_nothing():
            """§644: Messages' round-three picks. The tab's count rolls with
            the new number in it from the first frame; a chat keeps the
            reader's place on a redraw and only follows when they were at the
            bottom, the column rising with no scale; their message grows out
            of the dots; a slow send says "Sending…" only past a second; a
            failed one stays, marked "Not sent · Tap to retry", and goes
            again; the chips' room is kept; a banner for another chat
            replaces it in place; a chat is read on the tap; Delete goes with
            Undo, sending nothing until the line goes; a reorder glides; the
            share sheet's bottom row turns into Share in its own cell; New
            message's faces gather - and nothing drawn for any of it is left
            behind."""
            ensure_account()
            page.evaluate("Tour.on() && Tour.skip(); stopSpeech(); clearGenOverlay();"
                          " document.querySelectorAll('.modal-overlay.active, .sheet-overlay.active')"
                          ".forEach(function(e){ e.classList.remove('active'); }); hideSnack();")
            assert page.evaluate("Motion.DUR.column") == 220 and page.evaluate("Motion.DUR.reorder") == 280
            page.evaluate("openMessages()")
            page.wait_for_timeout(700)
            # The count: the new number is the badge's from the first frame,
            # and a rise rolls under a clipped copy of the old.
            page.evaluate("paintMessageBadges(1)")
            page.wait_for_timeout(400)
            rolled = page.evaluate("""() => { paintMessageBadges(3);
                var b = document.querySelector('#screen-messages [data-msg-badge]');
                return { text: b.textContent, copy: document.querySelectorAll('.motion-badge').length }; }""")
            assert rolled == {"text": "3", "copy": 1}, f"the count did not roll with 3 in it at once: {rolled}"
            page.wait_for_timeout(450)
            page.evaluate("paintMessageBadges(0)")
            assert page.evaluate("document.querySelector('#screen-messages [data-msg-badge]').hidden")
            page.wait_for_timeout(300)
            # A chat: the reader's place is kept, and the column follows only
            # from the bottom.
            page.evaluate("openMessages()")
            page.wait_for_timeout(300)
            page.evaluate("openThreadWith({user_id:'u_beth', name:'Beth Solomon', handle:'beth'})")
            page.wait_for_selector("#screen-thread.active", timeout=8000)
            page.wait_for_timeout(900)
            room = page.evaluate("getComputedStyle(document.getElementById('threadChipsRoom')).gridTemplateRows")
            assert room in ("34px", "0px"), room
            page.evaluate("""() => { stopThreadPolling(); var now = Date.now() / 1000;
                for(var k = 0; k < 30; k++) threadMessages.push({ id: 900000 + k, mine: k % 2 === 0, kind: 'text',
                  text: 'filler ' + k, at: now }); renderThreadBody(); }""")
            page.wait_for_timeout(400)
            kept = page.evaluate("""() => { var b = document.getElementById('thread-body'); b.scrollTop = 0;
                renderThreadBody(); return b.scrollTop; }""")
            assert kept == 0, f"a redraw yanked the chat to the bottom: {kept}"
            rose = page.evaluate("""() => { var b = document.getElementById('thread-body'); b.scrollTop = b.scrollHeight;
                appendThreadMessages([{ id: 900100, mine: false, kind: 'text', text: 'rising', at: Date.now() / 1000 }]);
                var rows = b.querySelectorAll('.msg-row'), last = rows[rows.length - 1];
                var frames = last.getAnimations().map(function(a){ return JSON.stringify(a.effect.getKeyframes()); }).join();
                return { bottom: threadHeight(b) - b.scrollTop - b.clientHeight < 2, moving: !!frames.length,
                         scaled: frames.indexOf('scale') >= 0 }; }""")
            assert rose["bottom"] and rose["moving"] and not rose["scaled"], f"the column did not rise: {rose}"
            page.wait_for_timeout(400)
            # Their message grows out of the dots.
            grown = page.evaluate("""() => { threadTyping = true; paintTyping();
                var up = !!document.getElementById('threadTypingRow');
                threadTyping = false;
                appendThreadMessages([{ id: 900101, mine: false, kind: 'text', text: 'grown from the dots', at: Date.now() / 1000 }]);
                var rows = document.querySelectorAll('#thread-body .msg-row.in'), bub = rows[rows.length - 1].firstChild;
                var clip = bub.getAnimations().some(function(a){
                  return JSON.stringify(a.effect.getKeyframes()).indexOf('inset') >= 0; });
                return { up: up, gone: !document.getElementById('threadTypingRow'), clip: clip }; }""")
            assert grown == {"up": True, "gone": True, "clip": True}, f"the message did not grow from the dots: {grown}"
            page.wait_for_timeout(400)
            # A slow send: nothing for a second, then "Sending…".
            page.evaluate("""() => { window.__msgFetch = window.__msgFetch || window.fetch;
                window.fetch = function(u, o){ if(String(u) === '/api/messages' && o && o.method === 'POST'){
                    return new Promise(function(res){ setTimeout(function(){
                      res(new Response(JSON.stringify({ message: null }), { status: 200 })); }, 1600); }); }
                  return window.__msgFetch.apply(this, arguments); }; }""")
            page.fill("#threadInput", "slow one")
            page.evaluate("sendThreadMessage()")
            page.wait_for_timeout(500)
            assert not page.query_selector("#threadSending"), "Sending… came before a second"
            page.wait_for_timeout(800)
            assert page.query_selector("#threadSending"), "a slow send never said Sending…"
            page.wait_for_timeout(900)
            assert not page.query_selector("#threadSending"), "Sending… stayed after the answer"
            # A failed send stays, marked, and the box stays clear.
            page.evaluate("""() => { window.fetch = function(u, o){ if(String(u) === '/api/messages' && o && o.method === 'POST')
                    return Promise.resolve(new Response(JSON.stringify({ detail: 'No' }), { status: 400 }));
                  return window.__msgFetch.apply(this, arguments); }; }""")
            page.fill("#threadInput", "this one fails")
            page.evaluate("sendThreadMessage()")
            page.wait_for_timeout(400)
            failed = page.evaluate("""() => ({ row: document.querySelectorAll('#thread-body .msg-row.failed').length,
                line: (document.querySelector('#thread-body .msg-failed') || {}).textContent,
                box: document.getElementById('threadInput').value }) """)
            assert failed == {"row": 1, "line": "Not sent · Tap to retry", "box": ""}, f"a failed send: {failed}"
            page.evaluate("window.fetch = window.__msgFetch; document.querySelector('#thread-body .msg-failed').click()")
            page.wait_for_timeout(900)
            assert not page.query_selector("#thread-body .msg-row.failed"), "a retried message stayed Not sent"
            # A chat kept in memory reopens at its newest message.
            page.evaluate("stopThreadPolling(); goBack()")
            page.wait_for_timeout(500)
            page.evaluate("openThreadWith({user_id:'u_beth', name:'Beth Solomon', handle:'beth'})")
            page.wait_for_timeout(500)
            assert page.evaluate("""() => { var b = document.getElementById('thread-body');
                return threadHeight(b) - b.scrollTop - b.clientHeight < 2; }"""), \
                "a chat reopened from memory was not at its newest message"
            # A banner for another chat replaces this one in place.
            depth = page.evaluate("stack.filter(function(s){ return s === 'thread'; }).length")
            page.evaluate("openThreadWith({user_id:'u_nadia', name:'Nadia Okoro', handle:'nadia'})")
            page.wait_for_timeout(500)
            assert page.evaluate("stack.filter(function(s){ return s === 'thread'; }).length") == depth == 1, \
                "a second chat was pushed over the first"
            page.evaluate("stopThreadPolling(); goBack()")
            page.wait_for_timeout(600)
            # Read on the tap; Delete with Undo, nothing sent before the line goes.
            if page.evaluate("inboxThreads.length") >= 1:
                read = page.evaluate("""() => { inboxThreads[0].unread = 2; paintMessageBadges(2); openThread(0);
                    return [inboxThreads[0].unread, unreadTotal]; }""")
                assert read == [0, 0], f"the chat was not read on the tap: {read}"
                page.wait_for_timeout(700)
                page.evaluate("""() => { stopThreadPolling(); window.__deletes = 0;
                    window.fetch = function(u, o){ if(o && o.method === 'DELETE') window.__deletes++;
                      return window.__msgFetch.apply(this, arguments); }; }""")
                gone = page.evaluate("""() => { var id = currentThread.user_id; confirmDeleteChat();
                    return { id: id, screen: document.querySelector('.screen.active').id,
                             listed: inboxThreads.some(function(t){ return t['with'] === id; }),
                             leaving: document.querySelectorAll('#threadList .thread-row.leaving').length,
                             undo: document.getElementById('snackAct').textContent }; }""")
                assert gone["screen"] == "screen-messages" and not gone["listed"] and gone["undo"] == "Undo", \
                    f"Delete did not go back with an Undo: {gone}"
                assert gone["leaving"] == 1, f"the deleted chat was not drawn leaving: {gone}"
                page.wait_for_timeout(900)
                assert page.evaluate("document.querySelectorAll('#threadList .thread-row.leaving').length") == 0
                page.click("#snackAct")
                page.wait_for_timeout(400)
                back = page.evaluate("""(id) => ({ listed: inboxThreads.some(function(t){ return t['with'] === id; }),
                    drawn: !!document.querySelector('#threadList .thread-row[data-thread="' + id + '"]'),
                    deletes: window.__deletes }) """, gone["id"])
                assert back == {"listed": True, "drawn": True, "deletes": 0}, f"Undo did not put it back: {back}"
                page.evaluate("window.fetch = window.__msgFetch; 0")
            # A reorder off the network glides; the search box's does not.
            if page.evaluate("inboxThreads.length") >= 2:
                moved = page.evaluate("""() => { inboxThreads.unshift(inboxThreads.pop()); renderThreadRows({ fetched: true });
                    return Array.prototype.some.call(document.querySelectorAll('#threadList .thread-row'),
                      function(r){ return r.getAnimations().length; }); }""")
                assert moved, "a chat moving to the top jumped"
                page.wait_for_timeout(400)
                still = page.evaluate("""() => { inboxThreads.push(inboxThreads.shift()); renderThreadRows();
                    return Array.prototype.some.call(document.querySelectorAll('#threadList .thread-row'),
                      function(r){ return r.getAnimations().length; }); }""")
                assert not still, "a redraw from the keys moved the rows"
            # The share sheet: the bottom row becomes Share in its own cell.
            if "live" not in target.name:
                page.evaluate("showScreen('player'); nowBarState = {query: 'why bonds move', title: 'Bonds', minutes: 3};"
                              " openShareModal()")
                page.wait_for_selector("#shareContacts .share-contact", timeout=8000)
                page.wait_for_timeout(400)
                share = page.evaluate("""() => { var cell = document.getElementById('shareBottom'), h = cell.offsetHeight,
                    top = cell.getBoundingClientRect().top;
                    document.querySelector('#shareContacts .share-contact').click();
                    return { idle: document.getElementById('shareIdle').hidden,
                             confirm: !document.getElementById('shareConfirm').hidden,
                             same: Math.abs(cell.offsetHeight - h) < 1 && Math.abs(cell.getBoundingClientRect().top - top) < 1,
                             copy: cell.querySelectorAll('.motion-xfade').length }; }""")
                assert share == {"idle": True, "confirm": True, "same": True, "copy": 1}, \
                    f"the share sheet's bottom row did not turn into Share in place: {share}"
                page.wait_for_timeout(300)
                page.evaluate("cancelShareContact(); closeShareModal(); hideNowBar(); openMessages()")
                page.wait_for_timeout(500)
            # New message: the face is toggled, not redrawn, and gathers.
            page.evaluate("openNewChatModal()")
            page.wait_for_timeout(900)
            if page.evaluate("document.querySelectorAll('#newChatContacts .share-contact').length") >= 2:
                picked = page.evaluate("""() => { var f = document.querySelectorAll('#newChatContacts .share-contact');
                    window.__face = f[0]; f[0].click();
                    var one = { same: window.__face.isConnected, on: f[0].classList.contains('on'),
                                stack: document.querySelectorAll('#newChatStack .av').length,
                                flying: document.querySelectorAll('.motion-face').length };
                    f[1].click();
                    one.group = document.getElementById('newChatGo').classList.contains('group');
                    one.name = document.getElementById('newChatNameRoom').classList.contains('open');
                    return one; }""")
                assert picked == {"same": True, "on": True, "stack": 1, "flying": 1, "group": True, "name": True}, \
                    f"New message's faces did not gather: {picked}"
                page.wait_for_timeout(500)
                page.evaluate("document.querySelectorAll('#newChatContacts .share-contact')[1].click()")
                page.wait_for_timeout(400)
            page.evaluate("closeNewChatModal()")
            page.wait_for_timeout(500)
            left = page.evaluate("""() => document.querySelectorAll('.motion-msg, .motion-badge, .motion-face,'
                + ' .motion-xfade, .motion-row, #threadList .thread-row.leaving').length""")
            assert left == 0, f"{left} of Messages' motion copies were left behind"
            page.evaluate("hideSnack(); openMyFamTab()")
            page.wait_for_timeout(400)

        def yourfam_motion_holds_nothing():
            """§645: yourFAM's round-three picks. The hub is reconciled, not
            rebuilt; Vibes | Mixes slides its underline; Follow changes width
            by transform with no width animation; Settings' rows keep their
            elements and its switches flip on the tap; Edit profile rises as a
            page sheet; an interest floods in place; a saved row goes with
            Undo and nothing is deleted before the line goes; the story
            editor's panel slides; a post shrinks into the ring - and
            nothing drawn for any of it is left behind."""
            ensure_account()
            page.evaluate("Tour.on() && Tour.skip(); stopSpeech(); clearGenOverlay();"
                          " document.querySelectorAll('.modal-overlay.active, .sheet-overlay.active')"
                          ".forEach(function(e){ e.classList.remove('active'); }); hideSnack();")
            assert page.evaluate("Motion.DUR.follow") == 260 and page.evaluate("Motion.DUR.regroup") == 320
            page.evaluate("openProfile()")
            page.wait_for_selector('#profileBody [data-part="hero"]', timeout=8000)
            page.wait_for_timeout(700)
            # The hub: a second answer reconciles the same elements.
            same = page.evaluate("""() => { window.__hero = document.querySelector('#profileBody [data-part="hero"]');
                window.__stats = document.querySelector('#profileBody [data-part="stats"]');
                renderProfile(profileNow);
                return window.__hero === document.querySelector('#profileBody [data-part="hero"]')
                  && window.__stats === document.querySelector('#profileBody [data-part="stats"]'); }""")
            assert same, "the hub was rebuilt by an identical answer"
            rolled = page.evaluate("""() => { var p = Object.assign({}, profileNow);
                p.echo_count = (p.echo_count || 0) + 1; renderProfile(p);
                return { same: window.__stats === document.querySelector('#profileBody [data-part="stats"]'),
                         roll: document.querySelectorAll('#profileBody .motion-roll').length > 0 }; }""")
            assert rolled == {"same": True, "roll": True}, f"a changed count did not roll in place: {rolled}"
            page.wait_for_timeout(500)
            # Listening | Rankings (§727): one underline, slid by the bar's class.
            shelf = page.evaluate("""() => { showProfileStats('rankings');
                return document.querySelector('#screen-profile .yf-tabs').classList.contains('mixes'); }""")
            assert shelf, "the underline did not slide to Rankings"
            page.evaluate("showProfileStats('listening')")
            page.wait_for_timeout(400)
            # Follow: a transform, never a width; the tick in its markup.
            follow = page.evaluate("""() => { var row = document.createElement('div');
                row.className = 'yf-acts yf-acts-centre'; row.id = 'smokeFollow';
                row.innerHTML = '<button class="yf-btn gold">Message</button><button class="yf-btn follow-btn">Follow</button>';
                document.getElementById('profileBody').appendChild(row);
                var b = row.lastChild; Motion.followButton(b, true, '');
                var frames = [];
                row.querySelectorAll('*').forEach(function(e){ e.getAnimations().forEach(function(a){
                  frames.push(JSON.stringify(a.effect.getKeyframes())); }); });
                frames = frames.join();
                return { width: frames.indexOf('"width"') >= 0, scaled: frames.indexOf('scaleX') >= 0,
                         tick: !!b.querySelector('.motion-tick'), following: b.classList.contains('is-following') }; }""")
            assert follow == {"width": False, "scaled": True, "tick": True, "following": True}, \
                f"Follow was not built on transforms: {follow}"
            page.wait_for_timeout(450)
            assert page.evaluate("""() => { var r = document.getElementById('smokeFollow');
                var left = r.querySelectorAll('.motion-follow-paint').length; r.remove(); return left; }""") == 0
            # Settings: whole on its first frame, rows kept, switches flipped on the tap.
            page.evaluate("openSettings()")
            page.wait_for_selector("#screen-settings.active", timeout=8000)
            page.wait_for_timeout(900)
            kept = page.evaluate("""() => { var r = document.querySelector('#settingsBody [data-set="default-speed"]');
                renderSettings(); return r === document.querySelector('#settingsBody [data-set="default-speed"]'); }""")
            assert kept, "Settings rebuilt a row that had not changed"
            flipped = page.evaluate("""() => { var r = document.querySelector('#settingsBody [data-set="keep-the-voice-s-pitch"]');
                var was = r.getAttribute('aria-checked'); r.click();
                return { role: r.getAttribute('role'), arrow: !!r.querySelector('.set-go'),
                         flipped: r.getAttribute('aria-checked') !== was,
                         same: r === document.querySelector('#settingsBody [data-set="keep-the-voice-s-pitch"]'),
                         knob: r.querySelector('.mix-switch').classList.contains('on') === (r.getAttribute('aria-checked') === 'true') }; }""")
            assert flipped == {"role": "switch", "arrow": False, "flipped": True, "same": True, "knob": True}, \
                f"a setting did not switch in place: {flipped}"
            page.evaluate("document.querySelector('#settingsBody [data-set=\"keep-the-voice-s-pitch\"]').click()")
            page.wait_for_timeout(300)
            page.evaluate("goBack()")
            page.wait_for_timeout(500)
            # Edit profile rises as a page sheet; an interest floods in place.
            sheet = page.evaluate("""() => { editIdentity();
                var s = document.getElementById('screen-identity');
                return s.getAnimations().some(function(a){ return JSON.stringify(a.effect.getKeyframes()).indexOf('translateY(100%)') >= 0; }); }""")
            assert sheet, "Edit profile did not rise as a page sheet"
            page.wait_for_timeout(500)
            chip = page.evaluate("""() => { var c = document.querySelector('#identityIntChips .yf-int:not(.dim)');
                if(!c) return null; var w = c.offsetWidth, was = c.classList.contains('on');
                c.click();
                return { same: c.isConnected, on: c.classList.contains('on') !== was, width: Math.abs(c.offsetWidth - w) < 1,
                         flood: c.querySelector('.yf-int-fill').getAnimations().length > 0 }; }""")
            if chip is not None:
                assert chip == {"same": True, "on": True, "width": True, "flood": True}, f"an interest did not flood in place: {chip}"
                page.wait_for_timeout(400)
            page.evaluate("closeIdentity()")
            page.wait_for_timeout(500)
            assert page.evaluate("document.querySelector('.screen.active').id") == "screen-profile"
            # Save for Later: off on the tap with Undo, nothing deleted before the line goes.
            page.evaluate("""() => { window.__yfFetch = window.__yfFetch || window.fetch; window.__deletes = 0;
                window.fetch = function(u, o){ if(o && o.method === 'DELETE') window.__deletes++;
                  return window.__yfFetch.apply(this, arguments); }; }""")
            page.evaluate("openSaved()")
            page.wait_for_timeout(900)
            if page.evaluate("(savedCache.items || []).length") >= 1:
                gone_n = page.evaluate("document.querySelectorAll('#svBody .sv-row:not(.motion-row)').length")
                gone = page.evaluate("""() => { var n = document.querySelectorAll('#svBody .sv-row').length;
                    removeSaved(savedCache.items[0].id);
                    return { fewer: document.querySelectorAll('#svBody .sv-row:not(.motion-row)').length === n - 1,
                             undo: document.getElementById('snackAct').textContent, deletes: window.__deletes }; }""")
                assert gone == {"fewer": True, "undo": "Undo", "deletes": 0}, f"a saved row did not go with Undo: {gone}"
                page.wait_for_timeout(500)
                page.click("#snackAct")
                page.wait_for_timeout(400)
                # The row is back (§647: a count of DELETEs alone passed
                # whether or not Undo did anything), and nothing is deleted
                # once the line has gone either.
                back = page.evaluate("""() => { var id = savedCache.items[0] && savedCache.items[0].id;
                    hideSnack();
                    return { rows: document.querySelectorAll('#svBody .sv-row:not(.motion-row)').length,
                             row: document.querySelectorAll('#svBody .sv-row[data-key="s:' + id + '"]:not(.motion-row)').length,
                             deletes: window.__deletes }; }""")
                assert back == {"rows": gone_n, "row": 1, "deletes": 0}, \
                    f"Undo did not put the saved row back, or still deleted it: {back}"
            page.evaluate("window.fetch = window.__yfFetch; hideSnack(); goBack()")
            page.wait_for_timeout(500)
            # The story editor: a tool's panel slides; a post goes into the ring.
            page.evaluate("openNoteComposer()")
            page.wait_for_timeout(400)
            drawer = page.evaluate("""() => { vcsTool('bg'); var p = document.getElementById('vcsPanel');
                return !p.hidden && p.getAnimations().length > 0; }""")
            assert drawer, "the editor's panel did not slide up"
            page.wait_for_timeout(350)
            ring = page.evaluate("""() => { window.__ringDone = 0; markMyStoryUp();
                var face = myStoryFace();
                Motion.intoRing(document.getElementById('vcsCanvas'), face, function(){ window.__ringDone = 1; });
                closeVibeComposer(true);
                return { face: !!face, ring: document.querySelectorAll('.motion-story-ring').length,
                         shut: document.getElementById('vibeComposer').hidden, done: window.__ringDone }; }""")
            assert ring["shut"] and ring["done"] == 0 and (not ring["face"] or ring["ring"] == 1), \
                f"the post did not go into the ring: {ring}"
            page.wait_for_timeout(1000)
            assert page.evaluate("window.__ringDone") == 1, "the line never came after the ring"
            page.evaluate("refreshHub()")
            page.wait_for_timeout(500)
            left = page.evaluate("""() => document.querySelectorAll('.motion-copy, .motion-leave, .motion-row, .motion-panel,'
                + ' .motion-face, .motion-msg, .motion-story-ring, .motion-drawer, .motion-follow-paint').length""")
            assert left == 0, f"{left} of yourFAM's motion copies were left behind"
            page.evaluate("hideSnack(); openMyFamTab()")
            page.wait_for_timeout(400)

        def asks_before_words_go_to_ai():
            """App Store 5.1.2(i) (consent.py): with no yes on record a search
            shows the server's notice and sends nothing; Allow sends it."""
            page.evaluate("""() => fetch('/api/consent', {method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({allow: false})}).then(() => { AI_CONSENT = null; })""")
            page.wait_for_timeout(200)
            page.evaluate("setTab('home'); delete TOPICS['_custom']; sendSearch('how do tides work', '')")
            page.wait_for_timeout(500)
            assert page.eval_on_selector("#aiConsentOverlay", "e => e.classList.contains('active')"), \
                "a search went ahead without asking"
            body = page.text_content("#aiConsentBody") or ""
            assert "Anthropic" in body, f"the notice does not name the provider: {body!r}"
            assert not page.evaluate("() => !!TOPICS['_custom']"), "the search was sent before a yes"
            page.click("#aiConsentYes")
            page.wait_for_timeout(700)
            assert page.evaluate("() => !!(TOPICS['_custom'] && TOPICS['_custom'].prompt)"), \
                "Allow did not send the search"
            page.reload()
            page.wait_for_timeout(1200)

        def asks_which_reading_of_a_shared_name():
            """A name that means two things (§426): the server answers 300
            with the readings, the search asks which one, and the choice
            plays the same question with `reading=` - on the audio and on
            every request about that episode after it."""
            page.evaluate("""() => {
                window.__readingCalls = [];
                window.__readingInner = window.fetch;
                window.fetch = function (input, init) {
                    var url = typeof input === "string" ? input : (input && input.url) || "";
                    if (url.indexOf("/api/audio") === 0) {
                        window.__readingCalls.push(url);
                        if (url.indexOf("ask_reading=1") >= 0 && url.indexOf("&reading=") < 0) {
                            return Promise.resolve(new Response(JSON.stringify({
                                detail: "Which one do you mean?",
                                readings: ["United Airlines", "Manchester United"],
                                likeliest: "Manchester United"}),
                                {status: 300, headers: {"Content-Type": "application/json"}}));
                        }
                    }
                    return window.__readingInner(input, init);
                };
            }""")
            try:
                page.evaluate("stopSpeech(); clearGenOverlay(); setTab('home');"
                              " delete TOPICS['_custom']; sendSearch('how did United do', '')")
                page.wait_for_timeout(900)
                first = page.evaluate("() => window.__readingCalls[0] || ''")
                assert "ask_reading=1" in first, f"a search did not say it can ask: {first}"
                assert page.eval_on_selector(
                    "#readingOverlay", "e => e.classList.contains('active')"), \
                    "the readings were not asked"
                choices = page.evaluate(
                    "() => Array.from(document.querySelectorAll('#readingChoices button'))"
                    ".map(e => e.textContent.trim())")
                assert choices == ["United Airlines", "Manchester United"], choices
                page.click("#readingChoices button:nth-child(2)")
                page.wait_for_timeout(900)
                assert not page.eval_on_selector(
                    "#readingOverlay", "e => e.classList.contains('active')"), "the picker stayed"
                last = page.evaluate("() => window.__readingCalls[window.__readingCalls.length - 1]")
                assert "reading=Manchester%20United" in last, f"the choice was not sent: {last}"
                # And it joins the question (§432), so saves, shares and
                # history name this reading's episode.
                assert "q=how%20did%20United%20do%20(Manchester%20United)" in last \
                    or "q=how%20did%20United%20do%20%28Manchester%20United%29" in last, last
                assert page.evaluate("() => episodeStamp.split('|').pop()") == "Manchester United", \
                    "the episode's other requests would not carry the reading"
                assert page.evaluate("() => readingParam('Manchester United')") == \
                    "&reading=Manchester%20United"
                # "Type your own" (the 11.14 notes): the pill opens a field
                # in its place, and Return sends the typed words as the
                # reading, exactly like a choice.
                page.evaluate("stopSpeech(); clearGenOverlay(); setTab('home');"
                              " delete TOPICS['_custom']; sendSearch('how did United do', '')")
                page.wait_for_timeout(900)
                assert page.eval_on_selector(
                    "#readingOverlay", "e => e.classList.contains('active')"), \
                    "the readings were not asked a second time"
                assert page.is_visible("#readingOwnBtn") and not page.is_visible("#readingOwnRow")
                page.click("#readingOwnBtn")
                assert page.is_visible("#readingOwnRow") and not page.is_visible("#readingOwnBtn"), \
                    "the pill did not open the field"
                assert page.eval_on_selector("#readingOwnSend", "e => e.disabled"), \
                    "an empty field could be sent"
                page.fill("#readingOwnInput", "Utah United")
                page.press("#readingOwnInput", "Enter")
                page.wait_for_timeout(900)
                assert not page.eval_on_selector(
                    "#readingOverlay", "e => e.classList.contains('active')"), \
                    "Return did not send the typed reading"
                last = page.evaluate("() => window.__readingCalls[window.__readingCalls.length - 1]")
                assert "reading=Utah%20United" in last, f"the typed reading was not sent: {last}"
            finally:
                page.evaluate("() => { window.fetch = window.__readingInner; "
                              "stopSpeech(); clearGenOverlay(); answerReading(''); }")

        def report_and_block_are_in_the_menus():
            """App Store 1.2 (moderation.py): a profile has Report and Block,
            and a report offers the server's reasons. (Comments, and their
            Report, went with exploreFAM in the 11.3 packet.)"""
            page.evaluate("viewingProfile = {handle: 'ben', name: 'Ben'}; openPersonMenu()")
            page.wait_for_timeout(250)
            rows = page.evaluate(
                "() => Array.from(document.querySelectorAll('#sheetCard .sheet-item'))"
                ".map(e => e.textContent.trim())")
            assert "Report" in rows and "Block" in rows, f"the profile menu: {rows}"
            page.evaluate("""() => {
                var rows = document.querySelectorAll('#sheetCard .sheet-item');
                for (var i = 0; i < rows.length; i++)
                    if (rows[i].textContent.trim() === 'Report') { rows[i].click(); return; }
            }""")
            page.wait_for_timeout(400)
            reasons = page.evaluate(
                "() => Array.from(document.querySelectorAll('#sheetCard .sheet-item'))"
                ".map(e => e.textContent.trim())")
            assert "Harassment or bullying" in reasons, f"the reasons sheet: {reasons}"
            page.evaluate("closeSheet(); viewingProfile = null")

        def view_more_shows_sixteen_and_refreshes():
            """"View more" shows sixteen of the rail and Refresh replaces them
            with ones the screen has not shown (§165; sixteen since §363)."""
            page.evaluate("setTab('myfam'); openSection('from_history')")
            page.wait_for_timeout(700)
            first = page.evaluate(
                "Array.from(document.querySelectorAll('#sectionGrid .seed-card[data-topic]'))"
                ".map(function(e){ return e.getAttribute('data-topic'); })")
            assert 8 < len(first) <= 16, f"View more showed {len(first)} tiles, not sixteen"
            assert page.evaluate("sectionState.seen.length") == 16, \
                f"the screen asked for {page.evaluate('sectionState.seen.length')}, not sixteen"
            assert page.is_visible("#sectionRefresh"), "no Refresh on View more"
            page.click("#sectionRefresh")
            page.wait_for_timeout(700)
            second = page.evaluate(
                "Array.from(document.querySelectorAll('#sectionGrid .seed-card[data-topic]'))"
                ".map(function(e){ return e.getAttribute('data-topic'); })")
            assert second, "Refresh emptied the screen"
            assert not set(first) & set(second), \
                f"Refresh dealt tiles already shown: {sorted(set(first) & set(second))}"
            page.evaluate("goBack()")
            page.wait_for_timeout(200)

        def headings_centred_and_friends_listened():
            """The 10.31 notebook (§363): the three tab headings in lower case,
            drawn alike and centred, and "N friends listened" on a card."""
            ensure_account()
            seen = {}
            for opener, screen in (("setTab('myfam')", "myfam"),
                                   ("openPlayFAM()", "playfam"),
                                   ("openProfile()", "profile")):
                page.evaluate(opener)
                page.wait_for_selector(f"#screen-{screen}.active .wordmark",
                                       timeout=10000)
                page.wait_for_timeout(200)
                seen[screen] = page.evaluate(f"""() => {{
                    var w = document.querySelector('#screen-{screen} .wordmark');
                    var s = document.querySelector('#screen-{screen}');
                    var cs = getComputedStyle(w), r = w.getBoundingClientRect(),
                        p = s.getBoundingClientRect();
                    return {{ text: w.firstChild.textContent, size: cs.fontSize,
                             weight: cs.fontWeight,
                             off: Math.abs((r.left + r.right) / 2 - (p.left + p.right) / 2) }};
                }}""")
            words = [seen[k]["text"] for k in ("myfam", "playfam", "profile")]
            assert words == ["daily", "my", "your"], words
            faces = {(v["size"], v["weight"]) for v in seen.values()}
            assert len(faces) == 1, f"the headings are not one face: {seen}"
            for k, v in seen.items():
                assert v["off"] <= 2, f"{k}'s heading is {v['off']}px off centre"
            page.evaluate("setTab('myfam')")
            page.wait_for_timeout(500)
            # One chip per card the feed marked, and only those: the fixture
            # marks some; a live database with no friends' plays marks none.
            marked = page.evaluate(
                "(typeof FIXTURES === 'undefined' || !FIXTURES['/api/myfam']) ? null"
                " : FIXTURES['/api/myfam'].sections.reduce(function(n, sec){"
                " return n + sec.topics.filter(function(t){"
                " return t.friends_listened > 0; }).length; }, 0)")
            chips = page.eval_on_selector_all(
                "#myfamFeed .seed-friends",
                "e => e.map(x => ({faces: x.querySelectorAll('.src-mark').length,"
                " text: x.textContent.trim()}))")
            if marked is not None:
                assert len(chips) == marked, f"{len(chips)} chips for {marked} marked cards"
            # Faces like the sources pill (§393): at most three, then "+N";
            # the words only for a response that sent no faces.
            for chip in chips:
                if chip["faces"]:
                    assert 1 <= chip["faces"] <= 3, chip
                    assert re.fullmatch(r"[^+]{0,6}(\+[1-9]\d*)?", chip["text"]), chip
                else:
                    assert re.fullmatch(r"[1-9]\d* friends? listened", chip["text"]), chip
            if marked:
                assert any(c["faces"] for c in chips), chips

        def voice_search_counts_down_to_search_now():
            # Whatever happens, leave no overlay over the checks after this.
            try:
                voice_search_steps()
            finally:
                page.evaluate("() => { closeVoiceSearch(); VOICE_AUTO_SEND_MS = 5000;"
                              " if (window.__runSearch) runSearch = window.__runSearch; }")

        def voice_search_steps():
            """The mic under the search box (§151) opens a voice screen: the
            words appear at the top as they are heard, the lines around the
            mark move only while somebody is talking, and once they stop
            "Search now" appears centred with an X beside it (§159). It fills
            as it counts down and searches when full; the X stops the count
            and leaves a button that still searches when pressed. The screen's
            own X goes back to searchFAM with the box untouched.

            Headless Chromium has no speech recognition, so a stand-in is
            installed that fires the same events a real recogniser does."""
            page.evaluate(
                """() => {
                    window.__fakeRecs = [];
                    window.SpeechRecognition = function(){
                        this.started = false; window.__fakeRecs.push(this);
                    };
                    SpeechRecognition.prototype.start = function(){
                        this.started = true;
                        var r = this; setTimeout(function(){ r.onstart && r.onstart(); }, 0);
                    };
                    SpeechRecognition.prototype.stop = function(){
                        var r = this; setTimeout(function(){ r.onend && r.onend(); }, 0);
                    };
                    SpeechRecognition.prototype.abort = function(){ this.aborted = true; };
                    window.__say = function(text, final){
                        var r = window.__fakeRecs[window.__fakeRecs.length - 1];
                        var res = [{ transcript: text }]; res.isFinal = !!final;
                        r.onresult({ results: [res] });
                    };
                }""")
            page.evaluate("setTab('home'); paintVoiceMic()")
            page.wait_for_timeout(300)
            mic = page.query_selector("#screen-home #voiceMicBtn")
            assert mic and mic.is_visible(), "no voice search button on searchFAM"
            page.evaluate("document.getElementById('searchInput').value = ''")
            mic.click()
            page.wait_for_timeout(250)
            assert page.is_visible("#voiceSearch"), "the voice screen did not open"
            assert page.evaluate("VOICE.listening"), "it is not listening"
            assert not page.is_visible("#vsSend"), "send shows before anything was said"
            # A ring out of the mark for each word heard, and none while
            # nobody is talking (voice-waves: B, §643).
            assert page.evaluate("document.querySelectorAll('#voiceSearch .vs-ripple').length") == 0, \
                "the mark moves while nobody is talking"
            page.evaluate("__say('who won the', false)")
            page.wait_for_timeout(60)
            assert page.evaluate("document.querySelectorAll('#voiceSearch .vs-ripple').length") == 1, \
                "no ring went out when a word was heard"
            page.wait_for_timeout(500)
            assert page.evaluate("document.querySelectorAll('#voiceSearch .vs-ripple').length") == 0, \
                "a word's ring was left behind"
            words = page.text_content("#vsWords")
            assert "who won the" in words, f"the heard words are not shown: {words!r}"
            page.evaluate("__say('who won the ryder cup', true)")
            # Chrome on Android repeats earlier results inside later ones in
            # continuous mode; the question must still read once.
            page.evaluate(
                """() => {
                    var r = window.__fakeRecs[window.__fakeRecs.length - 1];
                    var a = [{ transcript: 'who won the' }]; a.isFinal = true;
                    var b = [{ transcript: 'who won the ryder cup' }]; b.isFinal = true;
                    r.onresult({ results: [a, b] });
                }""")
            words = page.text_content("#vsWords").strip()
            assert words == "who won the ryder cup", \
                f"repeated results were shown twice: {words!r}"
            assert not page.is_visible("#vsSend"), "send shows while they are still talking"
            # They stop talking: the recogniser is stopped after the silence
            # window and "Search now" appears, counting down, with its X.
            page.evaluate("() => { window.__searched = 0; window.__runSearch = runSearch;"
                          " runSearch = function(){ window.__searched++; }; }")
            page.wait_for_timeout(2000)
            assert not page.evaluate("VOICE.listening"), "it kept listening after silence"
            assert page.is_visible("#vsSend"), "no Search now button once they stopped"
            assert page.is_visible("#vsGoCancel"), "no X to stop the automatic search"
            assert page.evaluate("!!VOICE.countdown"), "the countdown did not start"
            go = page.evaluate("""() => {
                var b = document.getElementById('vsSend').getBoundingClientRect();
                var s = document.getElementById('voiceSearch').getBoundingClientRect();
                return { mid: b.left + b.width / 2 - (s.left + s.width / 2),
                         below: s.bottom - b.bottom,
                         fill: getComputedStyle(document.getElementById('vsGoFill')).transform };
            }""")
            assert abs(go["mid"]) < 40, f"Search now is not centred ({go['mid']:.0f}px off)"
            assert go["below"] < 60, f"Search now is not at the bottom ({go['below']:.0f}px up)"
            assert go["fill"] not in ("none", "matrix(0, 0, 0, 1, 0, 0)"), \
                f"Search now is not filling as it counts down: {go['fill']}"
            assert page.evaluate("window.__searched") == 0, "it searched before the count ran out"
            # The X stops the count: nothing searches by itself, and the
            # button is still there to press.
            # Stopped, the fill drains back and the X leaves as a copy
            # (search-now: B, §643).
            stopped = page.evaluate("""() => { document.getElementById('vsGoCancel').click();
                return { drain: document.getElementById('vsGoFill').getAnimations().length,
                         copy: document.querySelectorAll('#voiceSearch .motion-left').length }; }""")
            assert stopped["drain"] == 1 and stopped["copy"] == 1, f"stopping did not drain: {stopped}"
            page.wait_for_timeout(350)
            assert page.evaluate("document.querySelectorAll('#voiceSearch .motion-left').length") == 0
            assert page.evaluate("!VOICE.countdown"), "the X did not stop the countdown"
            assert not page.is_visible("#vsGoCancel"), "the X stayed after cancelling"
            assert page.is_visible("#vsSend"), "cancelling took Search now away"
            page.wait_for_timeout(5300)
            assert page.evaluate("window.__searched") == 0, "it searched after the X"
            # X: back to searchFAM, nothing put in the box.
            page.click("#voiceSearch .sheet-close")
            page.wait_for_timeout(150)
            assert not page.is_visible("#voiceSearch"), "the X did not close it"
            assert page.is_visible("#screen-home"), "the X did not return to searchFAM"
            assert page.input_value("#searchInput") == "", "closing typed into the box"
            assert page.evaluate("window.__fakeRecs[window.__fakeRecs.length-1].aborted") \
                or not page.evaluate("VOICE.rec"), "recognition outlived the screen"
            # Left alone, the count runs out and searches, once, with the
            # words said. Shortened here so the check is not five seconds.
            page.evaluate("VOICE_AUTO_SEND_MS = 900")
            mic.click()
            page.wait_for_timeout(150)
            page.evaluate("__say('who designed the eiffel tower', true)")
            page.evaluate("VOICE.rec.stop()")
            page.evaluate("() => { runSearch = function(){ window.__searched++;"
                          " window.__q = document.getElementById('searchInput').value; }; }")
            page.wait_for_timeout(1400)
            page.evaluate("VOICE_AUTO_SEND_MS = 5000")
            assert page.evaluate("window.__searched") == 1, \
                "the full countdown did not search by itself"
            assert page.evaluate("window.__q") == "who designed the eiffel tower", \
                f"the countdown searched {page.evaluate('window.__q')!r}"
            assert not page.is_visible("#voiceSearch"), "the voice screen stayed up"
            page.evaluate("() => { window.__searched = 0;"
                          " document.getElementById('searchInput').value = ''; }")
            # Again, and this time press Search now: one search, at once.
            mic.click()
            page.wait_for_timeout(150)
            page.evaluate("__say('what is a bogey', true)")
            page.evaluate("VOICE.rec.stop()")
            page.wait_for_timeout(150)
            page.evaluate("() => { runSearch = function(){ window.__searched++;"
                          " window.__q = document.getElementById('searchInput').value; }; }")
            page.click("#vsSend")
            page.wait_for_timeout(150)
            assert page.evaluate("window.__searched") == 1, "Search now did not search once"
            page.wait_for_timeout(5300)
            assert page.evaluate("window.__searched") == 1, \
                "the countdown searched again after Search now"
            assert page.evaluate("window.__q") == "what is a bogey", \
                f"send searched {page.evaluate('window.__q')!r}"
            assert not page.is_visible("#voiceSearch"), "the voice screen stayed up"
            page.evaluate("() => { runSearch = window.__runSearch;"
                          "document.getElementById('searchInput').value = '';"
                          "delete window.SpeechRecognition;"
                          "window.webkitSpeechRecognition = undefined; paintVoiceMic(); }")
            assert not page.is_visible("#voiceMicBtn"), \
                "a mic is offered in a browser that cannot recognise speech"

        def hey_fam_opens_voice_search():
            try:
                hey_fam_steps()
            finally:
                page.evaluate("() => { try { setWakePhrase(false); } catch(e) {}"
                              " closeVoiceSearch(); stopWake(); setTab('home');"
                              " document.getElementById('searchInput').value = '';"
                              " delete window.SpeechRecognition;"
                              " window.webkitSpeechRecognition = undefined; paintVoiceMic(); }")

        def hey_fam_steps():
            """Saying "hey FAM" or "what's up FAM" opens voice search (§158),
            from any tab, with whatever followed the phrase already in the
            words - and searches nothing. It is off until Settings turns it
            on, it does not listen over a playing episode, and an unrelated
            sentence or "family" does not wake it."""
            page.evaluate(
                """() => {
                    window.__recs = [];
                    window.SpeechRecognition = function(){ window.__recs.push(this); };
                    SpeechRecognition.prototype.start = function(){ this.started = true; };
                    SpeechRecognition.prototype.stop = function(){
                        var r = this; setTimeout(function(){ r.onend && r.onend(); }, 0);
                    };
                    SpeechRecognition.prototype.abort = function(){ this.aborted = true; };
                    window.__live = function(){
                        for (var i = window.__recs.length - 1; i >= 0; i--)
                            if (window.__recs[i].started && !window.__recs[i].aborted)
                                return window.__recs[i];
                        return null;
                    };
                    window.__hear = function(text){
                        var res = [{ transcript: text }]; res.isFinal = false;
                        window.__live().onresult({ resultIndex: 0, results: [res] });
                    };
                    window.__searched = 0; window.__rs = runSearch;
                    runSearch = function(){ window.__searched++; };
                }""")
            page.evaluate("syncWake()")
            assert page.evaluate("!WAKE.rec"), "it listens for the phrase before being asked"
            page.evaluate("setTab('myfam'); setWakePhrase(true)")
            page.wait_for_timeout(100)
            assert page.evaluate("!!WAKE.rec && !!__live()"), "turning it on did not listen"
            page.evaluate("__hear('my family is coming over')")
            page.evaluate("__hear('hey there')")
            page.wait_for_timeout(100)
            assert not page.is_visible("#voiceSearch"), "an ordinary sentence opened voice search"
            page.evaluate("__hear(\"what's up fam who won the ryder cup\")")
            page.wait_for_timeout(200)
            assert page.is_visible("#voiceSearch"), "\"what's up fam\" did not open voice search"
            assert page.is_visible("#screen-home"), "voice search did not open over searchFAM"
            assert page.evaluate("!WAKE.rec"), "the wake listener kept the microphone"
            words = page.text_content("#vsWords").strip()
            assert words == "who won the ryder cup", f"the rest of the sentence was lost: {words!r}"
            assert page.evaluate("window.__searched") == 0, "the wake phrase searched"
            page.click("#voiceSearch .sheet-close")
            page.wait_for_timeout(1800)
            assert page.evaluate("!!WAKE.rec"), "it stopped listening after voice search closed"
            page.evaluate("__hear('Hey FAM')")
            page.wait_for_timeout(200)
            assert page.is_visible("#voiceSearch"), "\"Hey FAM\" did not open voice search"
            assert "appear here" in page.text_content("#vsWords"), \
                "a bare wake phrase put words on the screen"
            page.evaluate("closeVoiceSearch(); stopWake()")
            # An episode playing: it stands aside.
            page.evaluate("() => { window.__ia = FamAudio.isActive;"
                          " FamAudio.isActive = function(){ return true; }; isPlaying = true; syncWake(); }")
            assert page.evaluate("!WAKE.rec"), "it listens over a playing episode"
            page.evaluate("() => { FamAudio.isActive = window.__ia; }")
            # Nor while an episode is being written: its audio is about to
            # start, and the microphone must not be open when it does.
            page.evaluate("() => { activeGenOverlay = document.body; syncWake(); }")
            assert page.evaluate("!WAKE.rec"), "it listens while an episode is being written"
            page.evaluate("activeGenOverlay = null")
            # A failure's backoff holds even against the two-second net.
            page.evaluate("() => { WAKE.notBefore = Date.now() + 60000; syncWake(); }")
            assert page.evaluate("!WAKE.rec"), "the interval undid the backoff"
            page.evaluate("() => { WAKE.notBefore = 0; syncWake(); }")
            assert page.evaluate("!!WAKE.rec"), "it did not listen again after the backoff"
            page.evaluate("stopWake()")
            # Put away mid-countdown, Search now stops counting (§159) and
            # stays pressable; nothing is searched unseen.
            page.evaluate("() => { openVoiceSearch('what is a birdie'); VOICE.rec.stop(); }")
            page.wait_for_timeout(200)
            assert page.evaluate("!!VOICE.countdown"), "a seeded question did not count down"
            page.evaluate("""() => {
                Object.defineProperty(document, 'visibilityState',
                    { value: 'hidden', configurable: true });
                document.dispatchEvent(new Event('visibilitychange'));
                delete document.visibilityState;
            }""")
            assert page.evaluate("!VOICE.countdown"), "the countdown ran on in the background"
            assert page.is_visible("#vsSend"), "going to the background took Search now away"
            page.evaluate("() => { closeVoiceSearch(); stopWake(); runSearch = window.__rs; }")
            assert page.evaluate("window.__searched") == 0, "the wake phrase searched"

        def the_search_page_opens_on_the_length_it_will_generate():
            """The number on the search chip and the number its own menu ticks
            are one setting, so they have to be one answer.

            They were not: `selectedLengthMinutes` was 2 and the markup
            printed "3 min" in five places, so search opened reading three
            minutes, its own menu showed two ticked, and a question typed
            without touching either generated two.

            The playback pills are deliberately not checked here. They name
            the length of the episode that is *playing*, which is a different
            question and may honestly differ from the default.
            """
            want = page.evaluate("selectedLengthMinutes")
            page.evaluate("setTab('home')")
            page.wait_for_timeout(300)
            # §190: the bubble says "Length" and no number; the menu ticks it.
            chip = page.text_content("#lengthBubble").strip()
            assert chip == "Length", f"the length bubble reads {chip!r}"
            assert want == 1.5, f"the search page opened on {want} min, not 1.5"
            # The player's Length row went with §693.
            assert not page.query_selector("#lengthModalVal"), \
                "the player offers a length again"
            # And the menu ticks the one the chip names, which is the pair
            # that disagreed.
            page.evaluate("openLengthMenu()")
            page.wait_for_timeout(250)
            ticked = page.evaluate(
                """() => {
                    var rows = document.querySelectorAll('.sheet-item');
                    for (var i = 0; i < rows.length; i++) {
                        if (rows[i].textContent.indexOf('\u2713') !== -1) {
                            return rows[i].textContent;
                        }
                    }
                    return "";
                }""")
            page.evaluate("closeSheet()")
            page.wait_for_timeout(200)
            assert ticked.strip().startswith("%g min" % want), \
                f"the menu ticks {ticked!r}, the chip says {chip!r}"

        def picker():
            """Typing a topic into a mix and tapping it puts it in the mix -
            on "Add topics to mix" (11.7 packet), where every (+) saves at once.

            This used to stop at "the offer is on screen", which is the half
            that worked once: the row rendered, the tap landed, and nothing
            happened, because two top-level functions shared a name. Asserting
            a control exists is not asserting it does anything - so the tap and
            its effect are checked, on the screen, the way a listener meets it.

            **A long prompt is never shown whole** (the owner's "most important
            thing"): it goes in under a short name."""
            page.evaluate("openPlayFAM()")
            page.wait_for_selector("#mixList .pl-card", timeout=10000, state="attached")
            page.evaluate("document.querySelectorAll('#mixList .pl-card')[0].click()")
            page.wait_for_selector("#screen-mixdetail.active", timeout=5000)
            page.click("#mixBody .mix-add-topics")
            page.wait_for_selector("#screen-addtopics.active .mix-topic",
                                   timeout=10000, state="attached")
            before = page.evaluate("mixById(addTopicsMixId).items.length")
            typed = "positive story of the day of things happening in the world"
            page.fill("#addTopicsSearch", typed)
            page.evaluate("renderAddTopics()")
            offer = page.query_selector("#addTopicsBody .typed-offer")
            assert offer, "typing offers no way to add it"
            assert "short name" in offer.inner_text(), offer.inner_text()
            offer.click()
            page.wait_for_timeout(500)
            items = page.evaluate("mixById(addTopicsMixId).items")
            assert len(items) == before + 1, "tapping a typed topic kept nothing"
            added = items[-1]
            assert added["query"] == typed, "what was typed is not what was asked"
            assert added["title"] == "Daily positive story", added["title"]
            assert page.eval_on_selector("#addTopicsSearch", "e => e.value") == "", \
                "adding a typed topic left the search box full"
            assert "Daily positive story" in (page.text_content("#toast") or ""), \
                page.text_content("#toast")

            # And on the mix itself, under its short name and never the prompt.
            page.click("#screen-addtopics .back")
            page.wait_for_selector("#screen-mixdetail.active", timeout=5000)
            rows = page.eval_on_selector_all(
                "#mixBody .pl-rows .pl-row-title", "els => els.map(e => e.textContent)")
            assert "Daily positive story" in rows and typed not in rows, rows
            # §953: a playlist with stories opens on its details; the
            # stories and Add topics come under them.
            assert page.evaluate("""() => {
              var hero = document.querySelector('#mixBody .mix-hero').getBoundingClientRect();
              var rows = document.querySelector('#mixBody .pl-rows').getBoundingClientRect();
              var add = document.querySelector('#mixBody .mix-add-topics').getBoundingClientRect();
              return hero.bottom <= rows.top && rows.bottom <= add.top; }"""), \
                "the playlist's picture and name are not above its stories"

        def a_new_mix_follows_narrowed_subjects():
            """The 11.7 flow end to end: name it on its own screen, Create
            makes it at once, empty, and opens it; "+ Add topics to mix" finds
            a team inside a subject; a recommendation's (+) adds a subject;
            and a play is today's edition narrowed to the team.

            Every step is a screen the listener meets, so every step is
            asserted on the screen rather than in a variable alone."""
            page.evaluate("openPlayFAM()")
            page.wait_for_selector("#mixList .pl-card", timeout=10000, state="attached")
            assert page.is_visible("#newMixBtn"), "no New playlist row"
            assert "New playlist" in page.inner_text("#newMixBtn")
            page.click("#newMixBtn")
            page.wait_for_selector("#screen-newmix.active", timeout=5000)
            assert "Step" not in page.inner_text("#screen-newmix"), \
                "the naming screen still counts steps"
            assert page.eval_on_selector("#nmCreate", "e => e.disabled"), \
                "Create is offered before the mix has a name"
            name = "Smoke %d" % int(time.time() * 1000 % 100000)
            page.fill("#nmInput", name)
            page.evaluate("onNewMixName()")
            assert not page.eval_on_selector("#nmCreate", "e => e.disabled"), \
                "a named mix still cannot be created"
            assert page.text_content("#nmPreview").strip() == name, \
                "the folder preview does not show the name"
            before = page.evaluate("mixes.length")
            page.click("#nmCreate")
            page.wait_for_selector("#screen-mixdetail.active", timeout=8000)
            assert page.evaluate("mixes.length") == before + 1, \
                "Create did not make the mix"
            assert page.text_content("#mixBody .mix-hero-t").strip() == name
            body = page.inner_text("#mixBody")
            assert "Add topics to playlist" in body and "Change" in body, body[:300]
            assert "Nothing in this playlist yet" in body, body[:300]
            # §694: on an empty playlist Add topics is under the picture and
            # the name, not above them.
            assert page.evaluate("""() => {
              var hero = document.querySelector('#mixBody .mix-hero').getBoundingClientRect();
              var add = document.querySelector('#mixBody .mix-add-topics').getBoundingClientRect();
              return add.top >= hero.bottom; }"""), "Add topics is above the playlist's picture and name"

            # Add topics: search reaches into the specifics - people think in
            # teams - and the (+) saves at once.
            page.click("#mixBody .mix-add-topics")
            page.wait_for_selector("#screen-addtopics.active", timeout=5000)
            page.fill("#addTopicsSearch", "eagles")
            page.evaluate("renderAddTopics()")
            page.wait_for_timeout(200)
            page.click("#addTopicsBody .mix-topic-act[data-id='f:nfl~Eagles']")
            page.wait_for_timeout(500)
            ids = page.evaluate("mixById(currentMixId).items.map(function(i){ return i.id; })")
            assert ids == ["f:nfl~Eagles"], ids
            assert page.query_selector(
                "#addTopicsBody .mix-topic.chosen .mix-topic-act[data-id='f:nfl~Eagles']"), \
                "an added team is not ticked"
            page.click("#screen-addtopics .back")
            page.wait_for_selector("#screen-mixdetail.active", timeout=5000)
            page.wait_for_timeout(300)
            rows = page.eval_on_selector_all(
                "#mixBody .pl-rows > .pl-row .pl-row-title",
                "els => els.map(e => e.textContent)")
            assert rows == ["NFL · Eagles"], rows
            # §694: the header's "NAME · NOV 24 · 1 STORY" line is gone.
            assert not page.query_selector("#screen-mixdetail .pl-head-sub"), \
                "the line under myFAM Playlist is back"

            # Recommendations: five subjects, one tap adds, shuffled.
            recs = page.eval_on_selector_all(
                "#mixBody .rec-list .mix-topic-title", "els => els.map(e => e.textContent)")
            assert len(recs) == 5, recs
            page.click("#mixBody .rec-list .mix-topic-act")
            page.wait_for_timeout(500)
            after = page.evaluate("mixById(currentMixId).items.map(function(i){ return i.title; })")
            assert after == ["NFL · Eagles", recs[0]], after
            left = page.eval_on_selector_all(
                "#mixBody .rec-list .mix-topic-title", "els => els.map(e => e.textContent)")
            assert recs[0] not in left and len(left) == 5, left
            page.click("#mixBody .rec-shuffle")
            page.wait_for_timeout(200)
            again = page.eval_on_selector_all(
                "#mixBody .rec-list .mix-topic-title", "els => els.map(e => e.textContent)")
            assert len(again) == 5 and again != left, (left, again)

            # A play is today's edition of the subject, narrowed to the team.
            prompt = page.evaluate("""() => {
                var real = generate, sent = null;
                generate = function(key){ sent = TOPICS[key]; };
                try { playMixItem(mixById(currentMixId).items[0], false); }
                finally { generate = real; }
                return sent && [sent.prompt, sent.title, sent.bankTopicId];
            }""")
            assert prompt, "playing a followed subject asked for nothing"
            text, title, bank = prompt
            assert "Cover only Eagles, not NFL in general" in text, text
            assert str(time.localtime().tm_year) in text and "{date}" not in text, text
            assert title.endswith("today") and bank == "", (title, bank)
            page.evaluate("openPlayFAM()")
            page.wait_for_timeout(300)

        def dailyfam_searches_other_peoples_mixes():
            """The bar at the top of DailyFAM: tapped, it lists every public
            mix; typed into, it narrows by mix name, topic or owner; and the
            (+) on a result adds that mix beside the listener's own.

            The live build's database has one listener in it, so there is
            nobody else's mix to find - there the check is that the bar opens
            and says so rather than showing a blank."""
            page.evaluate("openPlayFAM()")
            page.wait_for_selector("#screen-playfam.active", timeout=5000)
            page.click("#dailySearch")
            page.wait_for_timeout(600)
            assert page.is_visible("#dailyResults") and not page.is_visible("#mixList"), \
                "tapping the search bar did not swap the mixes for results"
            if not page.evaluate("publicResults.length"):
                assert "No public playlists yet" in page.inner_text("#dailyResults"), \
                    page.inner_text("#dailyResults")[:200]
                page.click("#dailySearchX")
                return
            names = lambda: page.eval_on_selector_all(
                "#dailyResults .mix-card .mix-name", "els => els.map(e => e.textContent)")
            assert len(names()) >= 3, names()
            for query, want in (("gym", ["Gym"]), ("AI updates", ["Gym"]),
                                ("@mike", ["Morning brief"])):
                page.fill("#dailySearch", query)
                page.wait_for_timeout(500)
                assert names() == want, (query, names())
            page.click("#dailyResults .mix-card .mix-add")
            page.wait_for_timeout(500)
            assert page.query_selector("#dailyResults .mix-add.on"), \
                "the (+) did not turn into added"
            page.click("#dailySearchX")
            page.wait_for_timeout(300)
            listed = page.inner_text("#mixList").lower()
            # The copy is in the list, drawn like any mix card: picture, name,
            # arrow - no "from @mike" on the card since §544.
            assert "morning brief" in listed and "from @mike" not in listed, listed[:400]
            # And on somebody's profile, the same (+).
            page.evaluate("openPersonProfile('beth', {name: 'Beth Solomon'})")
            page.wait_for_function("personMixes.length > 0", timeout=5000)
            page.evaluate("showPersonShelf('mixes')")
            page.wait_for_selector("#screen-person.active .yf-pic-wrap .mix-add",
                                   timeout=5000, state="attached")
            page.evaluate("openPlayFAM()")
            page.wait_for_timeout(300)

        def an_added_mix_is_removed_by_the_same_button():
            """The (+) that reads Added, tapped again, asks "Remove ... from
            your myFAM?" and on yes takes the copy back out. Runs after
            the add above; with nobody else's mix to find there is nothing
            to remove."""
            page.evaluate("openPlayFAM()")
            page.wait_for_selector("#screen-playfam.active", timeout=5000)
            page.click("#dailySearch")
            page.wait_for_timeout(600)
            if not page.evaluate("publicResults.length"):
                page.click("#dailySearchX")
                return
            page.fill("#dailySearch", "@mike")
            page.wait_for_timeout(500)
            page.click("#dailyResults .mix-add.on")
            page.wait_for_selector("#sheetOverlay.active", timeout=3000)
            sheet = page.inner_text("#sheetCard")
            # The group heading is drawn in capitals, which inner_text reports.
            assert "remove morning brief from your myfam?" in sheet.lower(), sheet[:200]
            page.click("#sheetCard .sheet-item.danger")
            page.wait_for_timeout(500)
            assert not page.query_selector("#dailyResults .mix-add.on"), \
                "the button still reads added after removing"
            page.click("#dailySearchX")
            page.wait_for_timeout(300)
            assert "morning brief" not in page.inner_text("#mixList").lower(), \
                "the removed mix is still in the list"

        def a_mix_is_shared_from_its_menu():
            """Share mix, in the mix's own menu, opens the same sheet an
            episode does - people and every destination - worded for a mix.
            A private mix asks before it goes public, since the link opens it
            for whoever follows it."""
            page.evaluate("openPlayFAM()")
            page.wait_for_selector("#mixList .pl-card", timeout=10000, state="attached")
            page.evaluate("openMix(mixes[0].id)")
            page.wait_for_selector("#screen-mixdetail.active", timeout=5000)
            page.evaluate("openMixMenu()")
            page.wait_for_timeout(200)
            labels = page.eval_on_selector_all(
                "#sheetCard .sheet-item", "els => els.map(e => e.textContent)")
            assert "Share playlist" in labels, labels
            page.click("#sheetCard .sheet-item:text-is('Share playlist')")
            page.wait_for_timeout(300)
            confirm = page.query_selector("#sheetOverlay.active .sheet-item:text-is('Make public and share')")
            if confirm:
                confirm.click()
            page.wait_for_selector("#shareOverlay.active #shareTargets .sh-target",
                                   timeout=8000)
            assert page.text_content("#shareTitle").strip() == "Share this playlist"
            # Every destination the server has: eleven since Reddit and
            # Threads joined (§558).
            assert len(page.query_selector_all("#shareTargets .sh-target")) == 11
            assert page.evaluate("mixById(currentMixId).public"), \
                "the shared mix is still private"
            page.evaluate("closeShareModal(); openPlayFAM()")
            page.wait_for_timeout(300)

        def a_cover_is_square_and_the_avatar_is_not():
            """A mix cover goes through the avatar's own editor, square; the
            avatar must come out of it still a circle."""
            page.evaluate("openNewMix()")
            page.wait_for_selector("#screen-newmix.active", timeout=5000)
            page.evaluate(
                """() => {
                    var c = document.createElement('canvas');
                    c.width = 300; c.height = 200;
                    c.getContext('2d').fillRect(0, 0, 300, 200);
                    window.__coverPhoto = c.toDataURL('image/jpeg', 0.9);
                    openPhotoEditor(window.__coverPhoto, { square: true, px: COVER_PX,
                        title: 'Position your cover',
                        onSave: function(d){ applyCover('new', d); } });
                }""")
            page.wait_for_selector("#photoOverlay.active.cover-mode", timeout=8000)
            page.wait_for_timeout(400)
            assert page.text_content("#photoTitle").strip() == "Position your cover", \
                "the cover editor kept the avatar title"
            page.evaluate("savePhotoCrop()")
            page.wait_for_timeout(300)
            assert page.evaluate("newMixCover.indexOf('data:image/jpeg') === 0"), \
                "the crop was not kept for the new mix"
            assert page.eval_on_selector("#nmFolder", "e => e.classList.contains('has-cover')"), \
                "the folder does not show the cover"
            page.evaluate("openPhotoEditor(window.__coverPhoto)")
            page.wait_for_selector("#photoOverlay.active", timeout=8000)
            assert not page.eval_on_selector(
                "#photoOverlay", "e => e.classList.contains('cover-mode')"), \
                "the avatar editor opened square after a cover"
            assert page.evaluate("photo.onSave === null"), \
                "the avatar crop would be handed to the cover"
            page.evaluate("closePhotoEditor()")
            page.evaluate("cancelNewMix()")
            page.wait_for_timeout(300)
            # Walking away from the naming screen walks away from its cover,
            # or the next mix made another way (a starter) would carry it.
            assert page.evaluate("newMixCover === ''"), \
                "an abandoned cover was kept for the next mix"

        def messages_sheet():
            # Messages is a tab since §181, where Explore was, and has to be
            # leavable by its own tab bar. myFAM's header button searches.
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(600)
            page.click('#screen-myfam .tab[data-tab="messages"]')
            page.wait_for_timeout(700)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-messages"
            page.click('#screen-messages .tab[data-tab="myfam"]')
            page.wait_for_timeout(700)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-myfam", \
                "the tab bar did not leave Messages for myFAM"
            # The library's bookshelf is on search since the 10.12 packet (#3).
            page.evaluate("setTab('home')")
            page.wait_for_timeout(400)
            page.click("#myfamSearchBtn")
            page.wait_for_timeout(500)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-myfamsearch", \
                "search's bookshelf does not open the library"
            page.evaluate("goBack()")
            page.wait_for_timeout(400)
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(600)
            # exploreFAM is gone (the 11.3 packet): no screen to open.
            assert not page.query_selector("#screen-explore"), "exploreFAM's reel is back"

        def profile():
            page.evaluate("openProfile()")
            page.wait_for_timeout(1200)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-profile"
            assert page.query_selector("#screen-profile .yf-name"), "no identity block"
            # The hero, three numbers, then Listening and Rankings (§727).
            assert page.query_selector("#screen-profile .yf-hero .yf-photo"), "no hero picture"
            labels = page.eval_on_selector_all(
                "#screen-profile .yf-stat", "e => e.map(x => x.textContent.replace(/[0-9]/g, '').trim())")
            assert len(labels) == 3 and labels[0].startswith("friend") \
                and labels[1].startswith("vibe") and labels[2].startswith("playlist"), \
                f"the numbers are not friends, vibes and playlists: {labels}"
            assert page.eval_on_selector_all("#screen-profile .yf-tab",
                                             "e => e.map(x => x.textContent.trim())") \
                == ["Listening", "Rankings"], "the tabs are not Listening and Rankings"
            assert page.query_selector("#screen-profile .yf-tab.on[data-shelf='listening']"), \
                "the page does not open on Listening"
            assert not page.query_selector("#yfGrid"), "the own-page grid is back"
            page.wait_for_selector("#yfStats .ps-seg", timeout=4000)
            page.wait_for_timeout(600)
            # The fixture listens, so the ring, the numbers and the bars draw;
            # a colour on the ring opens that category (L2) and the middle
            # closes it again.
            assert page.query_selector("#yfStats .ps-ring svg .ps-arc"), "no ring"
            assert len(page.query_selector_all("#yfStats .ps-num")) == 3, "not three numbers"
            assert page.query_selector_all("#yfStats .ps-row"), "no category bars"
            page.evaluate("document.querySelector('#yfStats .ps-arc').dispatchEvent(new MouseEvent('click', {bubbles:true}))")
            page.wait_for_timeout(200)
            assert page.query_selector("#yfStats .ps-chip.on"), "a ring colour did not open its category"
            assert page.query_selector("#yfStats .ps-card .ps-sub"), "the category card lists no subjects"
            page.evaluate("document.querySelector('#yfStats .ps-ring-mid').click()")
            page.wait_for_timeout(200)
            assert page.query_selector("#yfStats .ps-rows"), "the middle did not close the category"
            page.evaluate("showProfileStats('rankings')")
            page.wait_for_timeout(200)
            # The fixture ranks against a field of 1,200; the live build has
            # one listener in its database, under `MIN_FIELD`, so the honest
            # line is that there are not enough listeners to rank yet.
            if "live" not in target.name:
                assert page.query_selector("#yfStats .ps-big"), "Rankings drew no overall rank"
            else:
                head = page.inner_text("#yfStats .ps-rank-head")
                assert page.query_selector("#yfStats .ps-big") or "Not enough listeners" in head \
                    or "you are ranked here" in head, f"Rankings drew no overall line: {head!r}"
            assert page.query_selector_all("#yfStats .ps-crk"), "Rankings drew no category ranks"
            assert page.query_selector("#yfStats .ps-match"), "Rankings drew no taste match"
            page.evaluate("setProfileStatPeriod('week')")
            page.wait_for_timeout(600)
            assert page.query_selector("#yfStats .ps-seg button.on").text_content().strip() == "Week"
            page.evaluate("setProfileStatPeriod('month'); showProfileStats('listening')")
            # The faces stay at DailyFAM's top (10.11 packet).
            assert not page.query_selector("#screen-profile .yf-friends"), \
                "the faces row is still on YourFAM"
            for gone in (".yf-fam-pill", ".yf-msgcard", ".yf-shelf-tile"):
                assert not page.query_selector("#screen-profile " + gone), \
                    f"{gone} is still on YourFAM"
            assert page.text_content(
                "#screen-profile .tabbar .tab.active .lbl").strip() == "yourFAM", \
                "the last tab is not YourFAM"

        def location_is_collected_and_editable():
            """Where a listener says they are, on both surfaces it lives on.

            It reaches the ranker (`LOCAL_BOOST`, and the cold start's local
            question), so an editor that silently failed to save would be a
            feed quietly ranked as though nobody had a location - which looks
            from outside exactly like a location that is not worth much.

            Two things are checked rather than one: the **sign-up flow**
            carries the fields, and the **Settings row** round-trips. The
            second is the one worth the effort - it asserts the value comes
            back, not merely that a screen appeared, which is the weakness
            §111 names about a control that is on screen and inert.
            """
            # 1. The first run's identity step asks for it.
            page.evaluate("openIdentity('first-run', 'settings')")
            page.wait_for_selector("#screen-identity.active", timeout=10000)
            # One box (§704), where there were three.
            assert page.query_selector("#identityPlace"), \
                "the sign-up step is missing its place box"
            assert not page.query_selector("#identityRegion, #identityCountry"), \
                "the sign-up step still asks for a region and a country"

            # 2. Settings has a row for it, and it opens its own screen -
            #    not Edit profile, which would be the row asking one thing
            #    and the screen answering another.
            page.evaluate("openProfile()")
            page.wait_for_timeout(500)
            page.evaluate("openSettings()")
            page.wait_for_selector("#screen-settings.active", timeout=10000)
            rows = page.eval_on_selector_all(
                "#settingsBody .set-label", "els => els.map(e => e.textContent)")
            assert "Where you are" in rows, \
                f"no location row in Settings; rows were {rows}"

            page.evaluate("openLocationFromSettings()")
            page.wait_for_timeout(700)
            active = page.eval_on_selector(".screen.active", "e => e.id")
            if active != "screen-location":
                # A guest is sent to sign-up instead, which is the gate every
                # stored preference has. Nothing more to assert here.
                assert active == "screen-auth", \
                    f"the location row went to {active}"
                return

            # Typed and not picked: saved by its commas (§704).
            page.fill("#locPlace", "Cincinnati, Ohio, United States")
            page.evaluate("saveLocation()")
            page.wait_for_timeout(900)
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-settings", "Save did not come back to Settings"

            # It came back, which is the whole point of an editor.
            page.evaluate("openLocationFromSettings()")
            page.wait_for_timeout(700)
            assert page.eval_on_selector("#locPlace", "e => e.value") \
                == "Cincinnati, Ohio, United States", \
                "the place did not survive the round trip"
            page.evaluate("closeLocation()")
            page.wait_for_timeout(400)
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-settings", "the X did not return to Settings"

        def every_settings_screen_comes_back_to_settings():
            """A settings row is an editor, not the first run happening again.

            Interests and Language reuse the intro screen, and reusing the
            screen meant reusing the flow: Next chained on to the language page
            and "Start listening" ran `finishIntro`, which writes `intro: done`
            and drops the listener on myFAM. From Settings there has to be an X
            that goes back, and a Save that goes back.
            """
            page.evaluate("openProfile()")
            page.wait_for_timeout(700)
            page.evaluate("openSettings()")
            page.wait_for_selector("#screen-settings.active", timeout=10000)

            # One opener now: Language had no editor of its own worth having
            # and the page it opened is gone (§100).
            for opener in ("openInterestsFromSettings()",):
                page.evaluate(opener)
                page.wait_for_selector("#screen-intro.active", timeout=10000)
                assert not page.eval_on_selector("#introTop", "e => e.hidden"), (
                    f"{opener} gave no way out")
                assert page.query_selector("#introTop .sheet-close"), \
                    f"{opener} has no X at the top right"
                # The docked button is a save here, not a step in a setup.
                label = page.eval_on_selector(
                    "#introDockInterests[hidden] ~ .entry-dock:not([hidden])"
                    " .entry-btn, #introDockInterests:not([hidden]) .entry-btn",
                    "e => e.textContent.trim()")
                assert label == "Save", f"{opener} still says {label!r}"
                # The X comes back to Settings.
                page.evaluate("closeIntroToSettings()")
                page.wait_for_timeout(400)
                assert page.eval_on_selector(".screen.active", "e => e.id") \
                    == "screen-settings", f"the X after {opener} did not return"

            # And so does Save - the case the note is actually about, because
            # this is the one that used to end up on myFAM.
            page.evaluate("openInterestsFromSettings()")
            page.wait_for_selector("#screen-intro.active", timeout=10000)
            page.evaluate("introPrimary()")
            page.wait_for_timeout(600)
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-settings", "saving interests left Settings behind"

            # Edit profile is a screen now rather than two chained modals
            # that asked for a name and then a handle with no way back
            # between them - and it closes the way every other editor does.
            page.evaluate("openIdentity('edit', 'settings')")
            page.wait_for_selector("#screen-identity.active", timeout=10000)
            assert not page.eval_on_selector("#identityTop", "e => e.hidden"), \
                "the editor gave no way out"
            assert page.query_selector("#identityTop .sheet-close"), \
                "Edit profile has no X at the top right"
            assert page.eval_on_selector("#identityNextBtn",
                                         "e => e.textContent.trim()") == "Save", \
                "the editor's docked button is not a save"
            page.evaluate("closeIdentity()")
            page.wait_for_timeout(400)
            assert page.eval_on_selector(".screen.active", "e => e.id") \
                == "screen-settings", "the X on Edit profile did not return"

        def the_players_x_minimises_into_the_mini_bar():
            """The X on the full player used to be `goBack()`, which stopped
            the episode. It minimises now (§142): the audio carries on, the
            mini bar on the screen underneath is the same episode, its button
            still pauses it, and tapping it brings the player back. The mini
            bar's own X is the one control that stops it (§250)."""
            page.evaluate("setTab('home')")
            page.wait_for_timeout(300)
            page.evaluate("""
                TOPICS['_smoke_min'] = { title: 'Why bonds move', prompt: 'why bonds move',
                                         source: 'Your search', surface: 'search',
                                         caption: '' };
                generate('_smoke_min');
            """)
            page.wait_for_selector("#screen-player.active", timeout=15000)
            page.wait_for_function("FamAudio.isActive()", timeout=15000)
            page.wait_for_timeout(300)
            page.click("#screen-player #playerDown")
            page.wait_for_timeout(400)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-home", \
                "the down arrow did not go back to where the episode was started"
            assert page.evaluate("FamAudio.isActive()"), "the down arrow stopped the episode"
            bar = page.query_selector("#screen-home #nowBar")
            assert bar and bar.is_visible(), "no mini player under a minimised episode"
            # The same episode, and its button is the same transport.
            page.click("#nowPlay")
            page.wait_for_timeout(300)
            assert page.evaluate("FamAudio.isPaused()"), "the mini bar did not pause it"
            page.click("#nowPlay")
            page.wait_for_timeout(300)
            assert not page.evaluate("FamAudio.isPaused()"), "the mini bar did not resume it"
            # It follows the listener to another tab, and stays playing.
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(500)
            assert page.evaluate("FamAudio.isActive()"), "changing tab stopped the episode"
            assert page.query_selector("#screen-myfam #nowBar"), \
                "the mini player did not follow the listener to myFAM"
            # Tapping it opens the full player again, still going.
            page.click("#nowBar .nowbar-body")
            page.wait_for_timeout(400)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-player"
            assert page.evaluate("FamAudio.isActive()"), "reopening the player restarted nothing - it stopped"
            # The mini bar's X stops the episode as well as hiding the bar
            # (§250): with the bar gone nothing else could stop it.
            page.evaluate("stopSpeech(); hideNowBar(); clearGenOverlay(); setTab('home')")
            page.wait_for_timeout(300)
            page.evaluate("generate('_smoke_min')")
            page.wait_for_selector("#screen-player.active", timeout=15000)
            page.wait_for_function("FamAudio.isActive()", timeout=15000)
            page.click("#screen-player #playerDown")
            page.wait_for_timeout(400)
            page.click("#screen-home #nowBar .nowbar-x")
            page.wait_for_timeout(300)
            assert not page.evaluate("FamAudio.isActive()"), \
                "the mini bar's X hid the bar and left the episode playing"
            assert page.evaluate("nowBarState === null"), "the X left the bar's episode behind"
            assert not page.is_visible("#screen-home #nowBar"), "the X did not take the bar down"
            page.evaluate("stopSpeech(); hideNowBar(); clearGenOverlay(); openMyFamTab()")
            page.wait_for_timeout(300)

        def interests_from_settings_are_the_listeners_own_list():
            """Settings opens the same list, as an editor of what this
            listener chose (§107's rule, §142's screen): what they picked is
            ticked, a whole facet chosen on the old wheel is shown where it can
            be taken off, and Listening history is a row beside it."""
            page.evaluate("openProfile()")
            page.wait_for_timeout(600)
            page.evaluate("openSettings()")
            page.wait_for_selector("#screen-settings.active", timeout=10000)
            rows = page.eval_on_selector_all(
                ".set-row", "e => e.map(x => x.textContent)")
            assert not any("Language" in r for r in rows), \
                f"the Language row is back in Settings: {rows}"
            assert not any("More topics" in r for r in rows), \
                f"the More topics row is back in Settings: {rows}"
            assert not any("first run" in r.lower() for r in rows), \
                f"Replay the first run is back in Settings: {rows}"
            assert any("Subscription" in r for r in rows), \
                f"there is no way to the plans from Settings: {rows}"
            assert any("Listening history" in r for r in rows), \
                f"there is no Listening history row in Settings: {rows}"

            page.evaluate("openInterestsFromSettings()")
            page.wait_for_selector("#screen-intro.active .fw-world",
                                   timeout=10000, state="attached")
            page.wait_for_timeout(300)
            page.evaluate("""
                introSelection = ['tech'];
                chosenTopics = [{ id: 'soccer', label: 'Soccer', typed: false }];
                introSnapshot = { interests: introSelection.slice(),
                                  topics: chosenTopics.slice() };
                renderIntro();
            """)
            page.wait_for_timeout(300)
            assert not page.eval_on_selector("#introSub", "e => e.hidden"), \
                "the editor does not say what it is for"
            ticked = page.eval_on_selector_all(
                ".fw-world[aria-pressed='true']", "e => e.map(b => b.dataset.world)")
            assert ticked == ["tech"], f"the screen ticked {ticked}, not what was chosen"
            followed = page.eval_on_selector_all(
                "#followFollowing .intro-facet", "e => e.map(b => b.textContent.trim())")
            assert followed == ["Soccer"], f"what is followed reads {followed}"
            page.evaluate("document.querySelector('#followFollowing .intro-facet').click()")
            page.wait_for_timeout(200)
            assert page.evaluate("chosenTopics.length") == 0, \
                "tapping a followed topic did not take it off"
            page.evaluate("toggleFollowWorld('tech')")
            page.wait_for_timeout(200)
            assert page.evaluate("introSelection.length") == 0, \
                "tapping a general topic did not take it off"

            page.evaluate("cancelIntroFromSettings()")
            page.wait_for_timeout(300)
            assert page.evaluate("introSelection.length") == 1, \
                "the X kept a change that was never saved"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def sharing_to_a_person_asks_first():
            """Tapping a face used to send at once and close the sheet, so
            nobody knew whether it had gone (§142). Now the face lights up,
            "Share with @handle" and Cancel appear, and only Share sends.
            Since 12.15 several faces can be chosen and Share goes to each."""
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)
            page.evaluate("showScreen('player')")
            page.evaluate("nowBarState = {query: 'why bonds move',"
                          " title: 'Bonds', minutes: 3}")
            page.evaluate("openShareModal()")
            page.wait_for_timeout(800)
            assert page.eval_on_selector("#shareConfirm", "e => e.hidden"), \
                "the confirm step is showing before anybody was chosen"
            if "live" in target.name:
                # The live build's database has one listener in it, so there
                # is nobody to choose - and the sheet says so, which is what
                # `an_episode_can_be_shared_outside_fam` already checks. Only
                # there: the fixture always has people, and an empty row in
                # it is a failure, not a reason to skip.
                page.evaluate("closeShareModal(); hideNowBar(); openMyFamTab()")
                page.wait_for_timeout(300)
                return
            page.wait_for_selector("#shareContacts .share-contact", timeout=8000)
            page.click("#shareContacts .share-contact")
            page.wait_for_timeout(200)
            assert page.is_visible("#shareOverlay.active"), \
                "tapping a person closed the sheet - it sent without asking"
            assert page.eval_on_selector_all(".share-contact.selected", "e => e.length") == 1
            label = page.eval_on_selector("#shareConfirmBtn", "e => e.textContent")
            assert label.startswith("Share with @"), label
            # Cancel takes the choice back and sends nothing.
            page.click("#shareConfirm .modal-btn.ghost")
            page.wait_for_timeout(200)
            assert page.eval_on_selector_all(".share-contact.selected", "e => e.length") == 0
            assert page.eval_on_selector("#shareConfirm", "e => e.hidden")
            # Several at once (12.15): a second face joins the first, the
            # button names both, and one Share sends to each, then closes.
            faces = page.query_selector_all("#shareContacts .share-contact")
            faces[0].click()
            page.wait_for_timeout(150)
            if len(faces) > 1:
                faces[1].click()
                page.wait_for_timeout(200)
                assert page.eval_on_selector_all(".share-contact.selected", "e => e.length") == 2, \
                    "a second face replaced the first instead of joining it"
                label = page.eval_on_selector("#shareConfirmBtn", "e => e.textContent")
                assert label.startswith("Share with @") and " and " in label, label
            page.click("#shareConfirmBtn")
            page.wait_for_timeout(700)
            assert not page.query_selector("#shareOverlay.active"), \
                "the sheet stayed open after sending"
            page.evaluate("hideNowBar(); openMyFamTab()")
            page.wait_for_timeout(400)

        def listening_history_has_its_four_tabs():
            """Settings -> Listening history (§142): All, myFAM, dailyFAM and
            searchFAM, newest first, and an episode heard is on it."""
            page.evaluate("""
                noteListen({ query: 'smoke history bonds', minutes: 2, surface: 'myfam' }, 'Why Bonds Move');
                noteListen({ query: 'smoke history fed', minutes: 2, surface: 'search' }, 'The Fed');
            """)
            page.wait_for_timeout(400)
            page.evaluate("openHistory()")
            page.wait_for_selector("#screen-history.active", timeout=8000)
            tabs = page.eval_on_selector_all(
                "#histTabs .hist-tab", "e => e.map(x => x.textContent.trim())")
            assert tabs == ["All", "dailyFAM", "myFAM", "searchFAM"], tabs
            page.wait_for_selector("#histBody .sv-row", timeout=8000)
            titles = page.eval_on_selector_all(
                "#histBody .sv-title", "e => e.map(x => x.textContent)")
            assert titles[:2] == ["The Fed", "Why Bonds Move"], \
                f"history is not newest first: {titles}"
            page.click("#histTabs .hist-tab[data-hist='myfam']")
            page.wait_for_timeout(500)
            titles = page.eval_on_selector_all(
                "#histBody .sv-title", "e => e.map(x => x.textContent)")
            # Episodes the smoke run itself played on myFAM are here too -
            # which is the recording working - but nothing from search is.
            assert titles and titles[0] == "Why Bonds Move", f"the myFAM tab showed {titles}"
            assert "The Fed" not in titles, f"a search episode is under myFAM: {titles}"
            page.evaluate("goBack(); openMyFamTab()")
            page.wait_for_timeout(300)

        def a_chat_can_be_deleted_and_return_makes_a_new_line():
            """The chat menu offers Delete chat where Share an episode was
            (§142); the message box is multi-line - Shift+Return is a new line,
            and Return sends (11.12 notes); and a chat you only *sent* to is on the list the
            moment you come back to it."""
            page.evaluate("openMessages()")
            page.wait_for_timeout(600)
            page.evaluate("openThreadWith({ user_id: 'u_nadia', name: 'Nadia Okoro', handle: 'nadia' })")
            page.wait_for_selector("#screen-thread.active", timeout=8000)
            page.wait_for_timeout(400)
            tag = page.eval_on_selector("#threadInput", "e => e.tagName")
            assert tag == "TEXTAREA", f"the message box is an {tag}, so return cannot make a line"
            page.click("#threadInput")
            page.keyboard.type("first line")
            page.keyboard.press("Shift+Enter")
            page.keyboard.type("second line")
            value = page.input_value("#threadInput")
            assert value == "first line\nsecond line", \
                f"shift+return did not make a new line: {value!r}"
            # Return sends (11.12 notes, reversing §142).
            page.keyboard.press("Enter")
            page.wait_for_timeout(500)
            assert page.input_value("#threadInput") == "", "return did not send"
            bubble = page.eval_on_selector_all(
                "#thread-body .msg-row.out .msg-bubble", "e => e.map(x => x.textContent)")
            assert bubble and bubble[-1] == "first line\nsecond line", bubble
            # Back to the list: the chat that was only sent to is on it now.
            page.click("#screen-thread .yf-back")
            page.wait_for_timeout(600)
            listed = page.evaluate(
                "inboxThreads.map(function(t){ return t['with']; })")
            assert "u_nadia" in listed, f"a chat you sent to is not on the list: {listed}"
            rows = page.eval_on_selector_all("#threadList .thread-row", "e => e.length")
            assert rows == len(listed), "the list was read but not drawn"
            # The menu: View profile and Delete chat, no Share an episode -
            # then Report and Block (App Store 1.2, moderation.py).
            page.evaluate("openThreadWith({ user_id: 'u_nadia', name: 'Nadia Okoro', handle: 'nadia' })")
            page.wait_for_timeout(500)
            page.evaluate("openThreadMenu()")
            page.wait_for_timeout(200)
            items = page.eval_on_selector_all(
                "#sheetCard .sheet-item", "e => e.map(x => x.textContent)")
            assert items == ["View profile", "Delete chat", "Report Nadia Okoro",
                             "Block Nadia Okoro"], items
            page.evaluate("closeSheet(); deleteChat(currentThread)")
            page.wait_for_timeout(700)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-messages"
            page.wait_for_timeout(300)
            listed = page.evaluate(
                "inboxThreads.map(function(t){ return t['with']; })")
            assert "u_nadia" not in listed, f"the deleted chat is still on the list: {listed}"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        def mix_visibility():
            """Public/private has to be reachable, not buried in a menu - and
            it has to read the right way round.

            The switch means **public** (at the owner's direction): on is
            Public with an open lock, off is Private with a closed one."""
            page.evaluate("openPlayFAM()")
            page.wait_for_selector("#mixList .pl-card", timeout=10000, state="attached")
            page.wait_for_timeout(400)
            page.evaluate("document.querySelectorAll('#mixList .pl-card')[0].click()")
            page.wait_for_timeout(500)
            switch = page.query_selector(".mix-vis .mix-switch")
            assert switch, "no public/private switch inside a mix"

            def state():
                lit = "on" in (page.query_selector(".mix-vis .mix-switch")
                               .get_attribute("class") or "")
                word = page.text_content(".mix-vis-w.on .mix-vis-t").strip()
                note = page.text_content(".mix-vis-w.on .mix-vis-s").strip()
                # One lock rides the knob (§642): its shackle is lifted and
                # turned open while public, at rest - shut - while private.
                shackle = page.eval_on_selector(
                    ".mix-vis .mix-switch .lock-shackle", "e => getComputedStyle(e).transform")
                return lit, word, note, shackle

            lit, word, note, shackle = state()
            # On means public, off means private, and the word matches.
            assert (word == "Public") == lit, \
                f"the switch says {word!r} in its {'on' if lit else 'off'} position"
            if lit:
                assert "displayed on your profile" in note.lower(), \
                    f"the public note is missing: {note!r}"
            # A closed padlock closes: its shackle sits on the body.
            assert (shackle != "none") == lit, \
                f"the lock is {'open' if not lit else 'closed'} in the wrong position"

            page.click(".mix-vis")
            page.wait_for_timeout(900)
            after, word2, _note2, shackle2 = state()
            assert after != lit, "the visibility switch did not move"
            assert word2 != word, "the switch moved and the word did not"
            assert shackle2 != shackle, "the switch moved and the lock did not"

        #: Every screen a listener can control playback from. VIBE! belongs on
        #: all of them - checking two ids by name is what let the main player
        #: ship without one.
        #:
        #: `nowBar` is deliberately not here, and was: the mini bar had a VIBE
        #: button and it was taken off. It is a strip with three things
        #: competing for a thumb, and the only irreversible one of them was
        #: the one that posts to your friends.
        PLAYERS = ["screen-player", "screen-playall"]

        def the_mini_bar_offers_no_vibe():
            """Removed on purpose, so an absence is a decision and not a gap."""
            assert page.query_selector("#nowBar"), "no mini bar to check"
            assert not page.eval_on_selector_all(
                "#nowBar [data-echo]", "e => e.length"), (
                "VIBE! is back on the mini bar - see PLAYERS above")

        def one_transport_for_one_episode():
            """Pause anywhere and every control agrees, including the mini bar.

            Four surfaces pause the same audio. They used to keep four
            booleans, so the mini bar could draw a pause button over a stopped
            episode - and its own button returned early the moment the episode
            finished, which is when that bar is most often the only thing on
            screen.
            """
            page.evaluate("setPlayState(false)")
            paused = page.evaluate(
                """() => ({
                     player: document.getElementById("playIcon2").innerHTML,
                     playall: document.getElementById("paPlayIcon2").innerHTML,
                     bar: document.getElementById("nowPlay").innerHTML
                   })""")
            page.evaluate("setPlayState(true)")
            playing = page.evaluate(
                """() => ({
                     player: document.getElementById("playIcon2").innerHTML,
                     playall: document.getElementById("paPlayIcon2").innerHTML,
                     bar: document.getElementById("nowPlay").innerHTML
                   })""")
            for key in ("player", "playall", "bar"):
                assert paused[key] != playing[key], (
                    f"{key} drew the same thing paused and playing")
            # The mini bar's button must route through the same state rather
            # than moving the audio behind everyone else's back.
            page.evaluate("toggleNowBar()")
            after = page.evaluate("""() => document.getElementById("playIcon2").innerHTML""")
            page.evaluate("setPlayState(true)")
            assert after == paused["player"], (
                "the mini bar paused without telling the player")

        def echo_button():
            missing = page.evaluate(
                """(ids) => ids.filter(function(id){
                       var el = document.getElementById(id);
                       return !el || !el.querySelector("[data-echo]");
                   })""",
                PLAYERS,
            )
            assert not missing, f"no VIBE! control on: {missing}"

        def echo_state_reaches_every_player():
            """One vibe must light up all of them, not just the one tapped."""
            page.evaluate("setEchoed(true)")
            lit = page.evaluate(
                """() => Array.from(document.querySelectorAll("[data-echo]"))
                       .filter(function(el){ return el.classList.contains("echoed"); }).length"""
            )
            total = page.evaluate("""() => document.querySelectorAll("[data-echo]").length""")
            page.evaluate("setEchoed(false)")
            still = page.evaluate(
                """() => Array.from(document.querySelectorAll("[data-echo]"))
                       .filter(function(el){ return el.classList.contains("echoed"); }).length"""
            )
            assert total >= 2, f"expected an echo control on every player, found {total}"
            assert lit == total, f"only {lit} of {total} echo controls showed the echoed state"
            assert still == 0, f"{still} echo control(s) stayed lit after un-echoing"

        def loading_screen_on_a_search():
            """The listener must be able to tell the search was received.

            This is the check the old code could not have passed: the overlay
            was chosen by screen name and the home screen's id did not exist,
            so pressing search showed the search page again and nothing else.
            """
            page.evaluate("setTab('home')")
            page.wait_for_timeout(300)
            assert not page.evaluate(
                """() => document.getElementById("famLoading").classList.contains("active")"""
            ), "the loading screen was showing before anything was asked for"

            # Watched rather than sampled. The screen is up from the tap until
            # audio arrives, held for at least GEN_MIN_VISIBLE_MS - and the
            # preview's audio arrives almost at once, so it is on screen for
            # about that long and no longer. This used to look once, 400ms
            # after the tap: a 50ms margin that a loaded machine overshot, and
            # the check then reported a missing screen that had been shown and
            # correctly taken down. An observer installed before the tap sees
            # it come and go whatever the timing.
            page.evaluate("""() => {
                var el = document.getElementById("famLoading");
                var seen = window.__loadingSeen = { shown: 0, hidden: 0, held: 0, status: "" };
                if (window.__loadingWatch) window.__loadingWatch.disconnect();
                window.__loadingWatch = new MutationObserver(function () {
                    var on = el.classList.contains("active");
                    if (on && !seen.shown) {
                        seen.shown = performance.now();
                        seen.status = document.getElementById("famLoadingStatus").textContent;
                        seen.steps = el.classList.contains("stepped")
                            ? el.querySelectorAll(".fam-steps li").length : 0;
                    } else if (!on && seen.shown && !seen.hidden) {
                        seen.hidden = performance.now();
                        // Against the page's own clock, not this callback's:
                        // an observer runs only once the tap's synchronous
                        // work is done, tens of ms after the screen went up,
                        // so its own stamps under-read how long it was held.
                        seen.held = Date.now() - genShownAt;
                    }
                });
                window.__loadingWatch.observe(el, { attributes: true, attributeFilter: ["class"] });
            }""")
            page.fill("#searchInput", "what happened with the fed today")
            page.evaluate("runSearch()")
            try:
                page.wait_for_function("() => window.__loadingSeen.shown > 0", timeout=5000)
            except Exception:
                raise AssertionError("pressing search showed no loading screen")
            # The preview's audio is immediate, so the screen comes down on
            # its floor; give it that long and check the floor held. A server
            # that is still writing just leaves it up, which is not a failure.
            try:
                page.wait_for_function("() => window.__loadingSeen.hidden > 0", timeout=3000)
            except Exception:
                pass
            seen = page.evaluate("() => window.__loadingSeen")
            if seen["hidden"]:
                # The floor that stops a cache hit reading as a flicker.
                held = seen["held"]
                floor = page.evaluate("GEN_MIN_VISIBLE_MS")
                assert held >= floor, (
                    f"the loading screen was up for {held:.0f}ms, under its "
                    f"{floor}ms floor - that is a flicker, not a wait")
            page.evaluate("window.__loadingWatch.disconnect()")

            # PROBLEMS.md 55: the wait names itself. Since §148 it does so as
            # five steps checked off from the server's own marks, rather than
            # one line guessing a stage from the clock. A brand animation in
            # their place would be the filler problem in a nicer font.
            assert seen.get("steps") == 5, (
                "the loading screen did not show its five steps on a search "
                f"(saw {seen.get('steps')!r})")
            page.evaluate("clearGenOverlay()")
            page.wait_for_timeout(200)
            assert not page.evaluate(
                """() => document.getElementById("famLoading").classList.contains("active")"""
            ), "the loading screen did not go away"

        def the_loading_screen_checks_off_five_steps():
            """Each step is checked when the server says it finished, in order,
            and each is on screen for at least GEN_STEP_MIN_MS (§148).

            The preview writes a first-time question on a clock with uneven
            steps, the way a real episode does, and answers /api/progress from
            it. The audio is held until the fifth check: an episode that
            started playing behind the list would make the list a decoration.
            """
            page.evaluate("setTab('home')")
            page.wait_for_timeout(300)
            page.evaluate("""() => {
                window.famPreviewWrites = true;
                var el = document.getElementById("famLoading");
                var seen = window.__steps = { shown: 0, done: [], started: 0, hidden: 0 };
                var items = el.querySelectorAll(".fam-steps li");
                if (window.__stepWatch) window.__stepWatch.disconnect();
                window.__stepWatch = new MutationObserver(function () {
                    if (el.classList.contains("active") && !seen.shown) seen.shown = genShownAt;
                    if (!el.classList.contains("active") && seen.shown && !seen.hidden)
                        seen.hidden = Date.now();
                    items.forEach(function (li, i) {
                        if (li.classList.contains("done") && !seen.done[i]) seen.done[i] = Date.now();
                    });
                });
                window.__stepWatch.observe(el, { attributes: true, subtree: true,
                                                 attributeFilter: ["class"] });
                var real = window.onGenerationStarted;
                window.onGenerationStarted = function () {
                    if (!seen.started) seen.started = Date.now();
                    return real.apply(this, arguments);
                };
                window.__realStarted = real;
            }""")
            try:
                page.fill("#searchInput", "a question nobody has asked this page")
                page.evaluate("runSearch()")
                page.wait_for_function("() => window.__steps.hidden > 0", timeout=40000)
                seen = page.evaluate("() => window.__steps")
            finally:
                page.evaluate("""() => {
                    window.famPreviewWrites = false;
                    window.__stepWatch.disconnect();
                    window.onGenerationStarted = window.__realStarted;
                }""")
            floor = page.evaluate("GEN_STEP_MIN_MS")
            done = seen["done"]
            assert len(done) == 5 and all(done), f"not every step was checked: {done}"
            previous = seen["shown"]
            for i, at in enumerate(done):
                # 30ms of slack: these are the observer's stamps, taken a
                # moment after the page's own, and that moment varies.
                assert at - previous >= floor - 30, (
                    f"step {i + 1} was on screen for {at - previous}ms, "
                    f"under its {floor}ms floor")
                previous = at
            assert seen["started"] >= done[4], (
                "the episode started before the fifth step was checked")
            page.evaluate("stopSpeech(); clearGenOverlay()")

        def the_browse_waits_have_their_own_screens():
            """A DailyFAM tile's picture develops - or, when friends have
            listened, their faces gather on it and are named (§592) - and a
            mix's episode glides along the mix (§509); none shows or waits
            for the five steps. Search keeps them - checked above.
            """
            watch = """() => {
                var el = document.getElementById("famLoading");
                var seen = window.__alt = { develop: false, friends: 0, names: "", glide: "", stepped: false, played: 0 };
                if (window.__altWatch) window.__altWatch.disconnect();
                window.__altWatch = new MutationObserver(function () {
                    if (!el.classList.contains("active")) return;
                    if (el.classList.contains("stepped")) seen.stepped = true;
                    if (!el.classList.contains("alt")) return;
                    if (el.querySelector(".fam-dev.develop .fam-dev-pic")) seen.develop = true;
                    var faces = el.querySelectorAll(".fam-dev.friends .fam-dev-faces .src-mark").length;
                    if (faces) {
                        seen.friends = faces;
                        seen.names = (el.querySelector(".fam-dev-names") || {}).textContent || "";
                    }
                    var on = el.querySelector(".fam-glide-card.on");
                    if (on) {
                        seen.glide = el.querySelector(".fam-ld-kick").textContent;
                        seen.played = el.querySelectorAll(".fam-glide-card.played").length;
                    }
                });
                window.__altWatch.observe(el, { attributes: true, childList: true, subtree: true });
            }"""
            page.evaluate("stopSpeech(); clearGenOverlay()")
            # A guest's tap on an episode not yet made goes to the sign-up
            # gate, not the player (the live preview starts as a guest).
            ensure_account()
            page.evaluate("openMyFamTab()")
            page.wait_for_selector("#myfamFeed .seed-card[data-topic]", timeout=10000)
            # A tile nobody's friends have heard: its picture develops.
            plain = page.evaluate("""() => Object.keys(myFamTopics).filter(function (k) {
                return !(myFamTopics[k].friendKeys || []).length; })[0]""")
            page.evaluate(watch)
            page.evaluate("id => startBankTopic(id)", plain)
            page.wait_for_selector("#screen-player.active", timeout=15000)
            seen = page.evaluate("() => window.__alt")
            assert seen["develop"] and not seen["friends"], \
                f"a DailyFAM tile with no friends did not develop its picture: {seen!r}"
            assert not seen["stepped"], "a DailyFAM tile showed search's five steps"
            page.evaluate("stopSpeech(); clearGenOverlay()")

            # Two friends on a tile: their faces gather and are named.
            page.evaluate("""id => {
                FRIEND_FACE_BOOK["@smokemaya"] = { name: "Maya", handle: "smokemaya" };
                FRIEND_FACE_BOOK["@smokejordan"] = { name: "Jordan", handle: "smokejordan" };
                myFamTopics[id].friendKeys = ["@smokemaya", "@smokejordan"];
                myFamTopics[id].friends_listened = 5;
            }""", plain)
            page.evaluate(watch)
            page.evaluate("id => startBankTopic(id)", plain)
            page.wait_for_selector("#screen-player.active", timeout=15000)
            seen = page.evaluate("() => window.__alt")
            assert seen["friends"] == 2 and "Maya, Jordan and 3 others listened" in seen["names"], \
                f"a DailyFAM tile friends heard did not gather and name them: {seen!r}"
            page.evaluate("""id => { myFamTopics[id].friendKeys = []; myFamTopics[id].friends_listened = 0;
                                     stopSpeech(); clearGenOverlay(); }""", plain)

            page.evaluate("openPlayFAM()")
            page.wait_for_selector("#mixList .pl-card", timeout=10000, state="attached")
            page.evaluate("() => openMix(mixes[0].id)")
            page.wait_for_timeout(400)
            count = page.evaluate("() => mixById(currentMixId).items.length")
            page.evaluate(watch)
            page.evaluate("playMix()")
            page.wait_for_function("() => window.__alt.glide", timeout=10000)
            seen = page.evaluate("() => window.__alt")
            assert f"1 of {count}" in seen["glide"], \
                f"the mix's first episode did not say where it was: {seen['glide']!r}"
            assert not seen["stepped"], "a mix's episode showed search's five steps"
            page.wait_for_timeout(1500)
            page.evaluate(watch)
            page.evaluate("skipMixItem()")
            page.wait_for_function("() => window.__alt.glide", timeout=10000)
            seen = page.evaluate("() => window.__alt")
            assert f"2 of {count}" in seen["glide"] and seen["played"] == 1, (
                "the mix did not glide on to its second episode with the first "
                f"marked played: {seen!r}")
            page.evaluate("window.__altWatch.disconnect(); endMixQueue(); stopSpeech(); clearGenOverlay()")

        def every_sports_wait_is_its_two_teams():
            """Heard from its matchup page, a game waits on its two teams in
            the title's order whatever the sport, even when it has a picture
            and friends; a side with no logo is its short name; the X leaves
            nothing playing (§1026)."""
            ensure_account()
            page.evaluate("stopSpeech(); clearGenOverlay(); openMyFamTab()")
            page.wait_for_timeout(300)
            # With no key the status says the sample script is playing instead.
            page.evaluate("window.__smokeNote = genStatusNote; genStatusNote = ''")
            for league in ("NFL", "CFB", "NCAAB", "NCAAW", "NBA", "WNBA", "MLB", "NHL", "Premier League"):
                page.evaluate("""league => {
                    var pic = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='9' height='9'/%3E";
                    myFamTopics.smokegame = { id: "smokegame", title: "Bears and Heels clash", query: "smoke game " + league,
                        league: league, thumb: pic, friendKeys: ["@smokemaya"], friends_listened: 1, tags: ["sports"],
                        card: { state: "scheduled", home: "North Carolina Tar Heels", away: "California Golden Bears",
                                home_abbr: "UNC", away_abbr: "CAL", home_logo: pic, away_logo: "" } };
                    openMatchup("smokegame"); }""", league)
                seen = page.evaluate("""() => {
                    document.querySelector("#muBody .mu-play").click();
                    var el = document.getElementById("famLoading"), q = s => el.querySelector(s);
                    return { kick: q(".fam-ld-kick").textContent, title: q(".fam-ld-title").textContent,
                        status: q(".fam-ld-status").textContent,
                        sides: Array.from(el.querySelectorAll(".fam-dev-logos .sc-badge")).map(x => x.textContent),
                        photo: !!q("img.fam-dev-photo"), faces: !!q(".fam-dev-faces"), up: el.classList.contains("active") }; }""")
                assert seen == {"kick": "DailyFAM", "title": "North Carolina Tar Heels vs California Golden Bears",
                                "status": "Getting your episode ready", "sides": ["UNC", "CAL"],
                                "photo": False, "faces": False, "up": True}, (league, seen)
                page.evaluate("cancelGeneration()")
                left = page.evaluate("""() => [document.querySelector(".screen.active").id,
                    document.getElementById("famLoading").classList.contains("active"), currentPlayingTopicKey]""")
                assert left == ["screen-matchup", False, None], (league, left)
            page.evaluate("genStatusNote = window.__smokeNote; delete myFamTopics.smokegame; openMyFamTab()")

        def one_tap_is_one_request():
            """One episode, one /api/audio - however many times it is tapped.

            Production answered ordinary playback with 429 (PROBLEMS.md 70).
            The server side of that is fixed and tested in pytest; this is the
            other half. A duplicate request is not free even now: it is a
            second stream the server has to prime, and before the fix each one
            also spent an episode of a free listener's daily allowance. The
            player's own topic row invites exactly this - it says "tap to
            generate new episode" - and a listener watching the honest wait
            taps it again.
            """
            page.evaluate("stopSpeech(); clearGenOverlay()")
            page.evaluate("""() => {
                window.__audioCalls = [];
                if (!window.__countingFetch) {
                    window.__countingFetch = true;
                    var inner = window.fetch;
                    window.fetch = function (input, init) {
                        var url = typeof input === "string" ? input : (input && input.url) || "";
                        if (url.indexOf("/api/audio") === 0) window.__audioCalls.push(url);
                        return inner(input, init);
                    };
                }
            }""")
            page.evaluate("setTab('home')")
            page.wait_for_timeout(200)
            page.fill("#searchInput", "what the evidence says about longevity")
            # Typing asks the speller about each word as it is finished, so by
            # the send every word is known and the search goes out at once
            # (10.1 #4); `fill` types nothing, so the words are asked here.
            page.evaluate("Promise.resolve(acCorrectQuestion("
                          "'what the evidence says about longevity'))")
            # All three taps in one go, because that is the case: the second
            # and third land while the first is still in flight. The preview
            # answers instantly, so pausing between them would be measuring
            # the shim rather than the guard.
            page.evaluate("runSearch(); generate('_custom'); generate('_custom');")
            page.wait_for_timeout(600)
            calls = page.evaluate("() => window.__audioCalls.length")
            assert calls == 1, (
                f"one tap on one episode sent {calls} requests to /api/audio; "
                "every one past the first is a stream the server primes for "
                "nothing, and used to be an episode off the listener's day"
            )
            # And the boundary, so the guard is not mistaken for "one episode,
            # ever": once audio is playing, re-tapping is a replay and goes
            # through - it costs neither a model call nor a second episode.
            page.evaluate("generate('_custom')")
            page.wait_for_timeout(400)
            again = page.evaluate("() => window.__audioCalls.length")
            assert again == 2, (
                f"re-tapping an episode that is already playing sent {again - 1} "
                "request(s); a replay costs nothing and must not be blocked")
            page.evaluate("stopSpeech(); clearGenOverlay()")
            page.wait_for_timeout(150)
            # A private search (§282) goes out as a search marked private:
            # the server keeps it private only for surface=search, so a
            # private search sent as any other surface was an ordinary one.
            page.evaluate("setTab('home'); setPrivateSearch(true)")
            assert page.eval_on_selector(
                "#screen-home", "e => e.classList.contains('private-search')"), \
                "Private did not turn the search page charcoal"
            page.fill("#searchInput", "what the evidence says about sleep")
            page.evaluate("Promise.resolve(acCorrectQuestion("
                          "'what the evidence says about sleep'))")
            page.evaluate("runSearch()")
            page.wait_for_timeout(600)
            last = page.evaluate("() => window.__audioCalls[window.__audioCalls.length - 1] || ''")
            assert "private=1" in last and "surface=search" in last, \
                f"a private search was not sent as one: {last}"
            # §285: it stays on until turned off, and a Go Deeper sent while
            # it is on is private too.
            assert page.eval_on_selector(
                "#screen-home", "e => e.classList.contains('private-search')"), \
                "Private turned itself off after one search"
            page.evaluate("stopSpeech(); clearGenOverlay()")
            page.wait_for_timeout(150)
            page.evaluate("startFollowUp('why naps help memory', '_custom', 2)")
            page.wait_for_timeout(600)
            last = page.evaluate("() => window.__audioCalls[window.__audioCalls.length - 1] || ''")
            assert "private=1" in last, f"a Go Deeper with Private on went out public: {last}"
            page.evaluate("stopSpeech(); clearGenOverlay(); setPrivateSearch(false)")
            page.wait_for_timeout(150)
            assert not page.eval_on_selector(
                "#screen-home", "e => e.classList.contains('private-search')"), \
                "Private did not turn off"

        def a_search_is_corrected_when_it_is_sent():
            """10.1 #4: the last word of a search was never corrected, because
            the word-by-word pass waits for something after a word and a
            search is sent straight after its last one. And the title never
            shows a misspelling, even of a word the listener put back."""
            page.evaluate("stopSpeech(); clearGenOverlay(); setTab('home')")
            page.wait_for_timeout(200)
            # The title as the search hands it over, before the episode's own
            # title replaces it.
            page.evaluate("""() => {
                window.__sentTitles = [];
                if (!window.__titleSpy) {
                    window.__titleSpy = true;
                    var inner = window.generate;
                    window.generate = function (k) {
                        if (k === "_custom") window.__sentTitles.push(TOPICS._custom.title);
                        return inner.apply(this, arguments);
                    };
                }
            }""")
            page.fill("#searchInput", "the goverment and the leage")
            page.evaluate("runSearch()")
            page.wait_for_function(
                "TOPICS._custom && TOPICS._custom.prompt.indexOf('league') > -1",
                timeout=3000)
            t = page.evaluate("({p: TOPICS._custom.prompt, t: __sentTitles[0]})")
            assert t["p"] == "the government and the league", t
            assert "League" in t["t"] and "Leage" not in t["t"], t
            # Put back with a backspace: the question keeps it, the title not.
            page.evaluate("stopSpeech(); clearGenOverlay(); setTab('home');"
                          " AC_REVERTED['leage'] = true")
            page.fill("#searchInput", "the leage")
            page.evaluate("runSearch()")
            page.wait_for_function("TOPICS._custom.prompt === 'the leage'",
                                   timeout=3000)
            title = page.evaluate("__sentTitles[1]")
            assert title == "The League", title
            page.evaluate("delete AC_REVERTED['leage']; stopSpeech(); clearGenOverlay()")
            page.wait_for_timeout(150)

        def trending_searches_show_on_focus():
            """10.1 #3: tapping the empty search box shows what other people
            searched that would play now, and typing hides it."""
            page.evaluate("stopSpeech(); clearGenOverlay(); setTab('home')")
            page.fill("#searchInput", "")
            page.focus("#searchInput")
            page.wait_for_selector("#trendSearches .trend-chip", timeout=3000)
            n = page.evaluate("document.querySelectorAll('#trendSearches .trend-chip').length")
            assert 1 <= n <= 10, f"{n} trending searches"
            page.type("#searchInput", "x")
            assert not page.is_visible("#trendSearches"), "typing did not hide them"
            page.fill("#searchInput", "")
            page.evaluate("document.activeElement.blur()")

        def limit_screen_offers_an_upgrade():
            """Reaching a limit says which limit, and opens a way past it.

            The tier system ships switched off, so no amount of tapping in the
            preview will produce a refusal - the screen is driven from the
            server's verdict, and this feeds it the verdict a refused request
            carries. That is the honest way to check a screen you cannot reach
            yet: the shape of the data is the contract, and `quotas.Verdict`
            is where it comes from.
            """
            page.evaluate("""() => showLimitReached({
                allowed: false, resource: "episode", tier: "free", window: "day",
                used: 5, limit: 5, unlimited: false, remaining: 0,
                resets_at: (Date.now() / 1000) + 3600,
                service: "searches",
                title: "You've reached your daily limit for searches",
                message: "That is all 5 of your searches for today. You get more at 7:00 PM. A bigger plan lifts the limit."
            })""")
            page.wait_for_timeout(200)
            assert page.evaluate(
                """() => document.getElementById("limitOverlay").classList.contains("active")"""
            ), "reaching a limit showed nothing"

            title = page.text_content("#limitTitle") or ""
            assert "daily limit for searches" in title, (
                f"the limit screen does not name what they were doing: {title!r}")
            body = page.text_content("#limitBody") or ""
            assert "5" in body and "more at" in body, (
                f"the limit screen does not say the number or when it comes back: {body!r}")
            # The line under it says whose clock it is.
            when = page.text_content("#limitReset") or ""
            assert "in your time" in when, (
                f"the reset line does not say whose clock it is: {when!r}")
            # A limit with no way past it is a dead end; the whole point of the
            # screen is the next tap.
            assert page.evaluate(
                """() => !!document.querySelector('#limitOverlay .modal-btn.primary')"""
            ), "the limit screen offers no way to upgrade"

            page.evaluate("openPlansFromLimit()")
            page.wait_for_timeout(500)
            assert not page.evaluate(
                """() => document.getElementById("limitOverlay").classList.contains("active")"""
            ), "the limit screen stayed up behind the plans"
            assert page.evaluate(
                """() => document.getElementById("plansOverlay").classList.contains("active")"""
            ), "See plans opened nothing"

            rows = page.evaluate("""() => document.querySelectorAll("#plansList .plan-row").length""")
            assert rows >= 2, f"the plans sheet listed {rows} plan(s)"
            assert page.evaluate(
                """() => !!document.querySelector("#plansList .plan-row.current")"""
            ), "the plans sheet does not say which plan they are on"
            # Said out loud, not discovered by tapping: no checkout on this
            # deploy (§656: Stripe is not configured in a preview).
            note = page.text_content("#plansList .plan-note") or ""
            assert "aren\u2019t on sale yet" in note, (
                f"the plans sheet does not say upgrading is unavailable: {note!r}")

            page.evaluate("closePlans()")
            page.wait_for_timeout(150)

        def loading_screen_covers_every_surface():
            """One screen, not one per tab. Four overlays chosen by id is how
            the home screen ended up with none."""
            count = page.evaluate(
                """() => document.querySelectorAll(".fam-loading").length"""
            )
            assert count == 1, f"expected one loading screen, found {count}"
            leftovers = page.evaluate(
                """() => document.querySelectorAll(".generating").length"""
            )
            assert leftovers == 0, f"{leftovers} old per-screen overlay(s) survive"

        def explore_is_asked_for_ahead_and_drawn_at_once():
            """§740, the owner 12.2 ("always taking so long to load"):
            Explore's All is asked for once the dailyFAM page has drawn, so
            arriving on Explore draws its cards on the arrival's own frame -
            never "Loading today's stories…" - and a kept copy is drawn the
            same way after a reload."""
            ensure_account()
            page.evaluate("Tour.on() && Tour.skip(); stopSpeech(); clearGenOverlay();"
                          " document.querySelectorAll('.modal-overlay.active, .sheet-overlay.active')"
                          ".forEach(function(e){ e.classList.remove('active'); })")
            page.evaluate("exploreKept = null; exploreAheadAsked = false;"
                          " try { localStorage.removeItem('famLastRanked'); } catch(e){}")
            page.evaluate("setTab('myfam'); loadMyFamFeed()")
            page.wait_for_function("exploreKept && exploreKept.episodes.length > 0", timeout=8000)
            drawn = page.evaluate("""() => { openPlayFAM();
                document.getElementById('catPanel').innerHTML = '';
                showPlayfamTab('categories');
                var p = document.getElementById('catPanel');
                return { cards: p.querySelectorAll('.xp-card').length,
                         text: p.textContent, busy: p.getAttribute('aria-busy') }; }""")
            assert drawn["cards"] > 0, f"Explore was not drawn on its arrival: {drawn['text'][:80]!r}"
            assert "Loading" not in drawn["text"] and drawn["busy"] is None, \
                "Explore showed its loading line with an answer in hand"
            # A reload's first frame: only the device's copy, no answer yet.
            kept = page.evaluate("""() => { exploreKept = null;
                var k = JSON.parse(localStorage.getItem('famLastRanked') || 'null');
                return !!(k && k.data && k.data.episodes && k.data.episodes.length); }""")
            assert kept, "Explore's answer was not kept on the device"
            again = page.evaluate("""() => { openPlayFAM();
                document.getElementById('catPanel').innerHTML = '';
                showPlayfamTab('categories');
                return document.querySelectorAll('#catPanel .xp-card').length; }""")
            assert again > 0, "the kept Explore was not drawn on the arrival's frame"
            page.wait_for_timeout(600)
            assert page.query_selector("#catPanel .xp-card"), "the answer took the kept cards away"
            page.click("#pfTabMixes")
            page.wait_for_timeout(300)

        def your_fam_is_drawn_on_its_first_frame():
            """§750, the owner 12.3 ("the app side of the slow screens"):
            yourFAM's page is asked for behind dailyFAM and kept for the
            account, so an open draws it on the tap's own frame - even with
            the profile's answer held back - and with nothing kept the page
            still loads as before."""
            ensure_account()
            page.evaluate("Tour.on() && Tour.skip(); stopSpeech(); clearGenOverlay();"
                          " document.querySelectorAll('.modal-overlay.active, .sheet-overlay.active')"
                          ".forEach(function(e){ e.classList.remove('active'); })")
            page.evaluate("profileAheadAsked = false; profileAsking = null;"
                          " try { localStorage.removeItem('famLastProfile'); } catch(e){}")
            page.evaluate("setTab('myfam'); loadMyFamFeed()")
            page.wait_for_function("!!localStorage.getItem('famLastProfile')", timeout=10000)
            drawn = page.evaluate("""() => { profileNow = null;
                document.getElementById('profileBody').innerHTML = '';
                var real = window.fetch;
                window.fetch = function(u){
                  if(String(u).indexOf('/api/profile?') === 0)
                    return new Promise(function(res){ setTimeout(function(){ res(real.apply(window, [u])); }, 2000); });
                  return real.apply(window, arguments); };
                try { setTab('profile'); loadProfile();
                  return document.getElementById('profileBody').children.length; }
                finally { setTimeout(function(){ window.fetch = real; }, 2500); } }""")
            assert drawn > 0, "yourFAM was not drawn on its first frame from the kept page"
            page.wait_for_timeout(2700)
            assert page.evaluate("document.getElementById('profileBody').children.length") > 0, \
                "the answer took the drawn page away"
            page.evaluate("setTab('myfam')")
            page.wait_for_timeout(300)

        def explore_is_one_dropdown_of_numbered_lists():
            """§1000, the owner's screen reorganization: myFAM opens on
            Playlists with the scores and stocks on top; Explore is one
            dropdown - Most Played, friends, every category - over ten
            numbered cards and then the rest without a number; a swipe turns
            the page, except on a row that scrolls sideways itself."""
            ensure_account()
            page.evaluate("Tour.on() && Tour.skip(); stopSpeech(); clearGenOverlay();"
                          " document.querySelectorAll('.modal-overlay.active, .sheet-overlay.active')"
                          ".forEach(function(e){ e.classList.remove('active'); })")
            page.evaluate("openPlayFAM()")
            assert page.is_visible("#pfTabMixes.on"), "myFAM did not open on Playlists"
            tabs = page.eval_on_selector_all("#screen-playfam .pf-tab", "e => e.map(x => x.textContent)")
            assert tabs == ["Playlists", "Explore"], f"the pages read {tabs}"
            page.wait_for_selector("#liveRails .lr-rail", timeout=5000)
            page.wait_for_selector("#mixList .pl-card, #mixList .mix-empty", timeout=5000)
            order = page.evaluate("""() => ['liveRails', 'mixListHead', 'mixList'].map(
                id => document.getElementById(id).getBoundingClientRect().top)""")
            assert order == sorted(order), f"scores and stocks are not above the playlists: {order}"
            # A finger across the page turns it; across the scores it does not.
            swipe = """([sel, dx]) => { var el = document.querySelector(sel), r = el.getBoundingClientRect();
                var x = r.left + Math.min(200, r.width / 2), y = r.top + r.height / 2;
                var say = (type, at) => { var t = new Touch({ identifier: 1, target: el, clientX: at, clientY: y });
                  el.dispatchEvent(new TouchEvent(type, { bubbles: true, touches: type === 'touchend' ? [] : [t],
                                                          changedTouches: [t] })); };
                say('touchstart', x); for(var n = 1; n <= 6; n++) say('touchmove', x + dx * n / 6); say('touchend', x + dx);
                return playfamTab; }"""
            row = page.query_selector("#liveRails .lr-row")
            if row and row.evaluate("e => e.scrollWidth > e.clientWidth + 1"):
                assert page.evaluate(swipe, ["#liveRails .lr-row .lr-card", -120]) == "mixes", \
                    "a swipe on the scores turned the page"
            assert page.evaluate(swipe, ["#mixListHead", -120]) == "categories", "a swipe left did not open Explore"
            page.wait_for_selector("#catPanel:not([hidden]) .xp-card", timeout=5000)
            assert page.evaluate(swipe, ["#catPanel .xp-title", 120]) == "mixes", "a swipe right did not go back"
            page.wait_for_timeout(400)
            page.click("#pfTabCats")
            page.wait_for_selector("#catPanel:not([hidden]) .xp-card", timeout=5000)
            assert page.eval_on_selector("#mixesPane", "e => e.hidden"), "the playlists showed under Explore"
            assert page.inner_text("#explorePick .ex-pick") == "Most Played", "Explore did not open on Most Played"
            page.wait_for_timeout(400)
            seen = page.evaluate("""() => ({
                ranks: Array.from(document.querySelectorAll('#catPanel .xp-card')).map(
                  c => c.querySelector('.xp-rank') ? c.querySelector('.xp-rank').textContent : ''),
                more: !!document.querySelector('#catPanel .xp-more') })""")
            assert seen["ranks"][:10] == [str(n) for n in range(1, 11)], f"the ten read {seen['ranks']}"
            assert seen["more"] and len(seen["ranks"]) > 10 and not any(seen["ranks"][10:]), \
                f"what follows the ten is numbered or missing: {seen}"
            card = page.eval_on_selector("#catPanel .xp-card", """e => ({
                title: !!e.querySelector('.xp-title').textContent.trim(),
                kick: !!e.querySelector('.xp-kick').textContent.trim(),
                playText: e.querySelector('.xp-play').textContent.trim(),
                playWide: e.querySelector('.xp-play').offsetWidth,
                playTall: e.querySelector('.xp-play').offsetHeight,
                when: e.querySelector('.xp-when').textContent.trim(),
                say: e.querySelector('.xp-rank').getAttribute('aria-label'),
                add: e.querySelector('.xp-add').textContent.trim() })""")
            assert card["title"] and card["kick"] and card["add"] == "Add to playlist", \
                f"an Explore card is missing a part: {card}"
            assert card["playText"] == "" and card["playWide"] == card["playTall"] >= 44, \
                f"the play button is not a round play button: {card}"
            assert card["when"] and card["say"] == "Number 1", f"the card's day or place is not said: {card}"
            # The dropdown: the two lists first, then the server's categories.
            page.click("#explorePick .ex-pick")
            menu = page.evaluate("""() => { var o = Array.from(document.querySelectorAll('#exMenu .ex-opt'));
                return { names: o.map(x => x.textContent), want: catData.facets.map(f => f.label),
                         tall: Math.min.apply(null, o.map(x => x.offsetHeight)),
                         focus: document.activeElement.textContent }; }""")
            assert menu["names"] == ["Most Played", "What your friends are listening to"] + menu["want"], \
                f"the dropdown reads {menu['names']}"
            assert menu["tall"] >= 44 and menu["focus"] == "Most Played", f"a row is hard to press or reach: {menu}"
            page.keyboard.press("Escape")
            assert not page.query_selector("#exMenu"), "Escape left the dropdown open"
            page.click("#explorePick .ex-pick")
            target = page.evaluate("catData.facets[0].id")
            page.click(f'#exMenu .ex-opt[data-list="{target}"]')
            page.wait_for_selector("#catPanel .catp-play", timeout=5000)
            assert page.inner_text("#explorePick .ex-pick") == menu["want"][0]
            assert page.query_selector("#catPanel .cat-follow"), "a category has no Follow"
            # Away and back, the list picked is still the one on show.
            page.click("#pfTabMixes")
            page.wait_for_timeout(300)
            assert page.eval_on_selector("#catPanel", "e => e.hidden") and page.eval_on_selector("#explorePick", "e => e.hidden")
            page.evaluate("openPlayFAM(); showPlayfamTab('categories')")
            assert page.inner_text("#explorePick .ex-pick") == menu["want"][0], "Explore forgot the list picked"
            # Each quiet list says why, and a failure can be tried again.
            for pick, answer, words in (
                    ("friends", {"empty": "no_friends"}, "Add friends to see what they\u2019re listening to."),
                    ("friends", {"empty": "no_listens"}, "Your friends haven\u2019t listened to anything this week."),
                    (target, {"empty": "no_listens"}, f"No top stories in {menu['want'][0]} this week."),
                    ("", {"empty": "no_listens"}, "Nothing played yet this week. Check back soon."),
                    (target, None, "Could not load this list right now.")):
                said = page.evaluate("""([pick, answer]) => { var real = window.fetch;
                    window.fetch = function(u){ return String(u).indexOf('/api/explore/ranked') === 0
                      ? (answer ? Promise.resolve(new Response(JSON.stringify(answer))) : Promise.reject(new Error('down')))
                      : real.apply(window, arguments); };
                    catPage.root = 'x'; exploreKept = null; exploreAsking = null;
                    try { localStorage.removeItem('famLastRanked'); } catch(e){}
                    pickCategory(pick);
                    return new Promise(res => setTimeout(() => { window.fetch = real;
                      var n = document.querySelector('#catPanel .xp-none');
                      res({ text: n ? n.textContent : '', button: n && n.querySelector('button')
                            ? n.querySelector('button').textContent : '' }); }, 120)); }""", [pick, answer])
                assert said["text"].startswith(words), f"{pick or 'most played'} with {answer} says {said}"
                want = "Find friends" if answer == {"empty": "no_friends"} else "" if answer else "Try again"
                assert said["button"] == want, f"{said} should offer {want!r}"
            page.evaluate("exploreKept = null; pickCategory(''); showPlayfamTab('mixes')")
            page.wait_for_timeout(300)

        def a_playlists_page_follows_what_plays():
            """§691: a playlist's card is a row with a play button; its page
            says "myFAM Playlist", and while it plays the pill says where it
            has got to and the rows read heard, now playing, up next."""
            ensure_account()
            page.evaluate("openPlayFAM()")
            page.wait_for_selector("#mixList .pl-card[data-mix]", timeout=10000)
            card = page.eval_on_selector("#mixList .pl-card", """e => ({
                meta: e.querySelector('.pl-meta').textContent.toLowerCase(),
                topics: e.querySelector('.pl-topics').textContent.trim(),
                play: !!e.querySelector('.pl-play') })""")
            assert "briefing" in card["meta"] and "daily" in card["meta"] and card["topics"] and card["play"], \
                f"a playlist's card is missing a part: {card}"
            page.evaluate("document.querySelector('#mixList .pl-card[data-mix]').click()")
            page.wait_for_selector("#screen-mixdetail.active", timeout=5000)
            assert not page.query_selector("#screen-mixdetail .pl-head-sub")
            assert page.inner_text("#mixBody .pl-pill").startswith(("Play ", "Start with")), \
                "the pill does not offer to play the playlist"
            assert page.query_selector("#mixBody .pl-row .pl-heart"), "a story has no heart"
            assert not page.query_selector("#mixBody .mix-drag"), "the drag handle is outside Edit topics"
            state = page.evaluate("""() => { var m = mixById(currentMixId), order = todayOrder(m);
                if(order.length < 2) return null;
                mixPlay = { name: m.name, id: m.id, order: order, pos: 1, key: "smoke_mix" };
                refreshMixPlaying();
                var out = { pill: document.querySelector('#mixBody .pl-pill').textContent.trim(),
                  rows: Array.prototype.map.call(document.querySelectorAll('#mixBody .pl-row'),
                    function(r){ return r.classList.contains('heard') ? 'heard' : r.classList.contains('now') ? 'now' : 'next'; }) };
                mixPlay = null; refreshMixPlaying();
                return out; }""")
            if state:
                assert " 2 of " in state["pill"], f"the pill reads {state['pill']!r}"
                assert state["rows"][:2] == ["heard", "now"] and set(state["rows"][2:]) <= {"next"}, \
                    f"the rows read {state['rows']}"
            # A playlist's own cover photo (§691): the page still offers
            # it - the picture under the stories and the sliders' menu - and
            # the photo chosen is the one its card draws.
            assert page.eval_on_selector("#mixBody button.mix-hero-art",
                                         "e => /coverTapped/.test(e.getAttribute('onclick'))"), \
                "the playlist's picture no longer opens the cover chooser"
            page.click("#screen-mixdetail .pl-tune")
            page.wait_for_selector("#sheetOverlay.active", timeout=3000)
            labels = page.eval_on_selector_all("#sheetCard .sheet-item", "e => e.map(x => x.textContent.trim())")
            assert any("cover" in x.lower() for x in labels), f"the menu has no cover row: {labels}"
            page.evaluate("document.getElementById('sheetOverlay').classList.remove('active')")
            dot = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4"
                   "2mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
            mid = page.evaluate("currentMixId")
            page.evaluate("([id, d]) => applyCover(id, d)", [mid, dot])
            page.wait_for_timeout(600)
            assert page.evaluate("mixById(currentMixId).cover") == dot, "the cover was not kept"
            assert page.query_selector("#mixBody .mix-hero-art.has-cover"), "the page does not draw the cover"
            page.evaluate("closeMixPage()")
            page.wait_for_timeout(700)
            art = page.evaluate("""id => { var c = document.querySelector('#mixList .pl-card[data-mix="' + id + '"] .pl-art');
                return c ? c.style.backgroundImage : ''; }""", mid)
            assert "iVBORw0KGgo" in art, f"the card does not draw the playlist's own cover: {art[:60]}"
            page.evaluate("id => applyCover(id, '')", mid)
            page.wait_for_timeout(500)

        def not_interested_takes_a_tile_off_the_page():
            """The 11.3 packet #2: a tile's three dots end in Not interested,
            and choosing it takes that tile off the page at once."""
            page.evaluate("openMyFamTab()")
            page.wait_for_selector("#myfamFeed .seed-card[data-topic]", timeout=10000)
            tid = page.eval_on_selector("#myfamFeed .seed-card[data-topic]",
                                        "e => e.getAttribute('data-topic')")
            page.evaluate("id => openTileMenu(id)", tid)
            page.wait_for_selector("#sheetOverlay.active", timeout=3000)
            rows = page.eval_on_selector_all("#sheetCard .sheet-item",
                                             "e => e.map(x => x.textContent.trim())")
            assert rows and rows[-1] == "Not interested", f"the tile's menu ends {rows}"
            page.click("#sheetCard .sheet-item:last-child")
            page.wait_for_timeout(300)
            assert not page.query_selector(
                f'#myfamFeed .seed-card[data-topic="{tid}"]'), \
                "the tile stayed on the page after Not interested"

        def the_interests_list_is_alphabetical():
            """§696 replaced the A to Z list (28/09) with a tree: under an
            open subject its teams are listed, and typing narrows them."""
            page.evaluate("introMode = 'settings'; introSelection = ['sports'];"
                          " chosenTopics = []; followOpen = {}; followPage = 2;"
                          " showScreen('intro'); renderIntro()")
            page.wait_for_selector(".fw-sec[data-world='sports'] .fw-chip", timeout=5000)
            page.evaluate("tapFollowSubject('sports', 'Baseball')")
            page.wait_for_selector(".fw-drop[data-world='sports'] .fw-leaf", timeout=5000)
            page.fill(".fw-drop[data-world='sports'] .fw-filter", "red")
            page.wait_for_timeout(300)
            names = page.eval_on_selector_all(
                ".fw-drop .fw-leaf", "e => e.map(n => n.textContent.trim())")
            assert "Boston Red Sox" in names, names
            assert all("red" in n.lower() for n in names), \
                f"typing did not narrow what is under Baseball: {names}"
            page.evaluate("followOpen = {}; followPage = 1; cancelIntroFromSettings()")

        def following_reaches_dailyfam():
            """§696, as §886 left it: nothing asks to follow, no card says
            why it is there, and the followed teams' held games stand above
            the rails."""
            page.evaluate("openMyFamTab()")
            page.wait_for_selector("#myfamFeed .seed-card", timeout=10000)
            # §886: no "Follow X?" anywhere - the card is not on the page.
            assert not page.query_selector("#followAsk"), "a 'Follow X?' card is on the page"
            # A reason, and the strip, drawn from what the server sends.
            page.evaluate("""
                var first = Object.assign({}, railTiles.from_history[0] || railTiles.world_trending[0],
                                          { why: 'Boston Celtics' });
                myFamTeams = [{ id: 'st-game', title: 'Boston Celtics vs New York Knicks',
                                query: 'celtics knicks', live_line: 'Celtics 102, Knicks 99',
                                tags: ['sports'] }];
                renderMyFamFeed([{ key: 'from_history', title: 'Made for you', topics: [first] }]);
            """)
            # A followed topic's own card says nothing (the owner, 12.8)...
            assert not page.query_selector("#myfamFeed .seed-because"), \
                "a followed topic's own card says 'Because you follow'"
            # ...nor, since §886, one from the subject next door.
            page.evaluate("""
                var next = Object.assign({}, railTiles.from_history[0] || railTiles.world_trending[0],
                                         { why: '', related: 'Boston Celtics' });
                renderMyFamFeed([{ key: 'from_history', title: 'Made for you', topics: [next] }]);
            """)
            assert "Because you follow" not in (page.text_content("#myfamFeed") or ""), \
                "a related card still says 'Because you follow'"
            page.evaluate("""
                renderMyFamFeed([{ key: 'from_history', title: 'Made for you', topics: [first] }]);
            """)
            strip = page.text_content("#myfamFeed .team-strip") or ""
            assert "Boston Celtics vs New York Knicks" in strip and "102" in strip, strip
            # §720: a game as a score card, and a followed company's price.
            page.evaluate("""
                myFamTeams = [{ id: 'st-game2', title: 'Boston Celtics vs New York Knicks',
                                query: 'celtics knicks', tags: ['sports'],
                                card: { state: 'live', home: 'Boston Celtics', away: 'New York Knicks',
                                        home_score: 7, away_score: 38, detail: '5:21 - 3rd Quarter',
                                        clock: 'Q3 5:21', starts_utc: '' } }];
                myFamQuotes = [{ id: 'quote-NVDA', symbol: 'NVDA', name: 'Nvidia', price: 182.4,
                                 change: -2.13, open: true, as_of: Date.now() / 1000,
                                 title: 'Nvidia stock today', query: 'what is moving Nvidia stock today',
                                 tags: ['money'] }];
                renderMyFamFeed([{ key: 'from_history', title: 'Made for you', topics: [first] }]);
            """.replace("[first]", "[railTiles.from_history[0] || railTiles.world_trending[0]]"))
            strip = page.text_content("#myfamFeed .team-strip") or ""
            for said in ("Your teams and stocks", "Q3 5:21", "38", "NVDA", "182.40", "2.13%"):
                assert said in strip, (said, strip)
            page.evaluate("myFamQuotes = []")
            page.evaluate("myFamTeams = []; loadMyFamFeed()")
            page.wait_for_timeout(600)

        print(f"smoke test: {target.name}")
        def a_myfam_card_is_saved_and_never_waved_off():
            """27/09 packet: every myFAM card carries Save for later, and
            pressing it saves without playing the card. §171: there is no
            "not interested" button beside it, on any card."""
            ensure_account()
            page.evaluate("openMyFamTab(); loadMyFamFeed()")
            page.wait_for_selector("#myfamFeed .seed-card[data-topic] .tile-save",
                                   timeout=10000)
            page.click("#myfamFeed .seed-card[data-topic] .tile-save")
            page.wait_for_timeout(500)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-myfam", \
                "saving a card played it"
            assert page.eval_on_selector(
                "#myfamFeed .seed-card[data-topic] .tile-save",
                "e => e.classList.contains('saved-on')"), "the save button did not light"
            assert page.eval_on_selector_all(
                ".tile-hide, [aria-label^='Not interested']", "e => e.length") == 0, \
                "a not interested button is back"
            assert page.evaluate("typeof notInterested") == "undefined", \
                "notInterested() is back"

        def an_explicit_episode_carries_the_e():
            """§171: an episode that swears draws an E before its title on the
            player, and a new episode starts without one."""
            page.evaluate("rememberEpisode('why the tunnel flooded', 2, '', false);"
                          " episodeExplicit = true; paintExplicit()")
            assert page.eval_on_selector(
                "#p-title", "e => e.classList.contains('is-explicit')"), \
                "an explicit episode's title has no E"
            page.evaluate("rememberEpisode('what the fed did', 2, '', false)")
            assert not page.eval_on_selector(
                "#p-title", "e => e.classList.contains('is-explicit')"), \
                "the next episode kept the last one's E"

        def a_friends_vibes_play_as_stories():
            """27/09 packet: a face with the VIBE badge plays that friend's
            vibes of the last day as stories - bars, tap to advance, X."""
            ensure_account()
            # The faces are at the top of DailyFAM (10.2 #1), not on
            # YourFAM since the 10.11 packet.
            page.evaluate("openMyFamTab()")
            page.wait_for_selector("#screen-myfam.active", timeout=10000)
            page.wait_for_timeout(1200)
            # The fixture build has Beth's two; the live build's database has
            # nobody's, so story_face draws two (§646: this returned early,
            # unseen, from §297 on).
            face = story_face()
            page.click(face)
            page.wait_for_selector("#storyOverlay:not([hidden])", timeout=5000)
            bars = page.eval_on_selector_all("#storyBars .story-bar", "e => e.length")
            assert bars == 2, f"{bars} story bars for two vibes"
            first = page.text_content("#storyTitle").strip()
            # The tap zone itself: a story drawn without a layout (the live
            # build's, §646) lays its title over the zone's middle.
            page.evaluate("document.querySelector('#storyOverlay .story-tap.right').click()")
            page.wait_for_timeout(200)
            second = page.text_content("#storyTitle").strip()
            assert first and second and first != second, "tapping right did not advance"
            # Reply, like and share to your story (§282): a reply is a
            # message to them carrying the episode, and typing holds it.
            assert page.is_visible("#storyReplyInput"), "no reply box on a friend's vibe"
            page.evaluate("""() => { window.__sent = [];
                var real = window.fetch;
                window.fetch = function(u, o){
                  if(String(u).indexOf('/api/messages') === 0 && o && o.body) window.__sent.push(JSON.parse(o.body));
                  return real.apply(this, arguments); }; }""")
            page.click("#storyReplyInput")
            assert page.eval_on_selector("#storyOverlay", "e => e.classList.contains('paused')"), \
                "typing a reply did not hold the story"
            page.fill("#storyReplyInput", "Great one")
            page.press("#storyReplyInput", "Enter")
            page.wait_for_timeout(300)
            sent = page.evaluate("window.__sent")
            assert sent and sent[0]["text"] == "Great one" and sent[0]["query"], \
                f"the reply was not sent with its episode: {sent}"
            page.click("#storyLike")
            assert page.get_attribute("#storyLike", "aria-pressed") == "true", "the heart did not fill"
            page.click("#storyOverlay .story-x")
            page.wait_for_timeout(200)
            assert page.eval_on_selector("#storyOverlay", "e => e.hidden"), \
                "the X did not close the stories"
            assert page.eval_on_selector(
                face + " .yf-ring",
                "e => e.classList.contains('seen')"), "a watched ring did not go grey"

        def a_face_travels_to_its_profile():
            """§1037, the owner's option A: a face with no story lifts off
            its row and lands on their profile, already live under it; Back
            sends it home. With reduced motion neither moves."""
            ensure_account()
            page.evaluate("openMyFamTab()")
            page.wait_for_selector("#screen-myfam.active", timeout=10000)
            page.wait_for_timeout(700)
            travel = """async () => {
                var c = document.createElement("canvas"); c.width = c.height = 8;
                c.getContext("2d").fillRect(0, 0, 8, 8);
                var kept = yfCircle, pic = c.toDataURL();
                yfCircle = [{ user_id: "u_smoke_face", name: "Fay Travel", handle: "faytravel",
                              avatar: pic, stories: [] }];
                paintMyFamCircle();
                var wait = function(ms){ return new Promise(function(r){ setTimeout(r, ms); }); };
                var face = document.querySelector('#myfamCircle .yf-friend[data-i="0"]');
                await face.querySelector("img").decode();
                var here = function(){ return document.querySelector(".screen.active").id; };
                var flying = function(){ return document.querySelectorAll(".face-flight").length; };
                var mid = function(el){ var b = el.getBoundingClientRect();
                    return [b.x + b.width / 2, b.y + b.height / 2, b.width]; };
                var slot = mid(face.querySelector(".av")), out = { slot: slot };
                var tap = function(f){ f.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
                    f.dispatchEvent(new PointerEvent("pointerup", { bubbles: true })); f.click(); };
                tap(face);
                out.opened = here(); out.up = flying();
                out.start = out.up ? mid(document.querySelector(".face-flight .yf-photo")) : null;
                out.picture = !!document.querySelector("#personBody .yf-photo img");
                out.name = document.getElementById("personBody").textContent.indexOf("Fay Travel") >= 0;
                // To the end of its path, held there: exactly on the photo.
                var toEnd = function(){ var g = document.querySelector(".face-flight"), a = g && g.getAnimations()[0];
                    if(!a) return null;
                    a.pause(); a.currentTime = a.effect.getComputedTiming().endTime - 0.01;
                    var m = mid(g); a.play(); return m; };
                out.end = toEnd();
                out.photo = mid(document.querySelector("#personBody .yf-photo"));
                await wait(700);
                out.left = document.querySelectorAll(".face-flight, .face-flying").length;
                goBack();
                out.back = here(); out.home = flying();
                out.homeEnd = toEnd();
                await wait(600);
                out.after = document.querySelectorAll(".face-flight, .face-flying, .leaving").length;
                out.shown = getComputedStyle(face.querySelector(".av")).visibility;
                // Turned back half way, it goes on from where it is; somebody
                // else tapped meanwhile starts from their own place.
                yfCircle = yfCircle.concat([{ user_id: "u_smoke_two", name: "Cat Other", handle: "catother",
                                              avatar: pic, stories: [] }]);
                paintMyFamCircle();
                var two = document.querySelectorAll('#myfamCircle .yf-friend[data-i]');
                await Promise.all([two[0], two[1]].map(function(f){ return f.querySelector("img").decode(); }));
                var at = function(){ var g = document.querySelector(".face-flight"); return g ? mid(g) : null; };
                var other = mid(two[1].querySelector(".av"));
                tap(two[0]); await wait(90);
                out.before = at(); goBack(); out.turned = at();
                await wait(60);
                tap(two[1]); out.other = at(); out.otherSlot = other;
                out.otherPage = +getComputedStyle(document.getElementById("screen-person")).opacity;
                await wait(700); goBack(); await wait(600);
                yfCircle = kept; paintMyFamCircle();
                return out;
            }"""
            near = lambda a, b, by: all(abs(x - y) < by for x, y in zip(a, b))
            got = page.evaluate(travel)
            assert got["opened"] == "screen-person" and got["back"] == "screen-myfam", f"held by its movement: {got}"
            assert got["up"] == 1 and got["home"] == 1, f"the face did not travel: {got}"
            assert near(got["start"], got["slot"], 6), f"it did not leave from the face: {got}"
            assert near(got["end"], got["photo"], 1.5), f"it did not land on the profile's picture: {got}"
            assert near(got["homeEnd"], got["slot"], 1.5), f"it did not land back on the face: {got}"
            assert near(got["turned"], got["before"], 3), f"turned back, it jumped: {got}"
            assert near(got["other"], got["otherSlot"], 6) and got["otherPage"] < 0.1, \
                f"another person's picture started where the last one's was: {got}"
            assert got["picture"] and got["name"], f"initials on the way: {got}"
            assert got["left"] == 0 and got["after"] == 0 and got["shown"] == "visible", f"something was left behind: {got}"
            page.emulate_media(reduced_motion="reduce")
            try:
                got = page.evaluate(travel)
            finally:
                page.emulate_media(reduced_motion="no-preference")
            assert got["opened"] == "screen-person" and got["back"] == "screen-myfam", got
            assert got["up"] == 0 and got["home"] == 0, f"it moved with reduced motion on: {got}"
            assert got["picture"] and got["name"], got

        def offline_fades_what_is_not_on_the_device():
            """27/09 packet: offline, a card whose episode is on this device
            keeps full brightness and the rest are faded."""
            ensure_account()
            page.evaluate("openMyFamTab(); loadMyFamFeed()")
            page.wait_for_selector("#myfamFeed .seed-card[data-topic]", timeout=10000)
            kept = page.evaluate(
                """() => {
                    var card = document.querySelector('#myfamFeed .seed-card[data-topic]');
                    var t = myFamTopics[card.getAttribute('data-topic')];
                    return OfflineShelf.put(t.query, BROWSE_MINUTES, '', t.title,
                        { rate: 22050, samples: new Int16Array(22050 * 20) })
                      .then(function(){ return OfflineShelf.has(t.query, BROWSE_MINUTES, '')
                                               ? card.getAttribute('data-topic') : ''; });
                }""")
            page.evaluate("setOffline(true)")
            try:
                faded = page.eval_on_selector_all(
                    "#myfamFeed .seed-card.not-offline", "e => e.length")
                total = page.eval_on_selector_all(
                    "#myfamFeed .seed-card[data-topic]", "e => e.length")
                assert faded > 0, "offline, nothing was faded"
                assert not page.eval_on_selector("#offlineBar", "e => e.hidden"), \
                    "offline, nothing said so"
                if kept:
                    assert faded < total, "the card on this device was faded too"
                    assert page.eval_on_selector(
                        f"#myfamFeed .seed-card[data-topic='{kept}']",
                        "e => !e.classList.contains('not-offline')"), \
                        "the card on this device was faded"
                # §770: the card offers a way back, and "On this device"
                # only when something is (a dead control is worse than none).
                assert page.is_visible("#offlineRetry"), "offline, no Try again"
                assert page.is_visible("#offlineShelfBtn") == bool(
                    page.evaluate("OfflineShelf.count()")), \
                    "On this device did not match what is on the device"
                if kept:
                    page.click("#offlineShelfBtn")
                    page.wait_for_selector("#sheetOverlay.active", timeout=3000)
                    assert page.eval_on_selector_all(
                        "#sheetCard .q-row", "e => e.length") >= 1, \
                        "On this device listed nothing"
                    page.evaluate("closeSheet()")
                    page.wait_for_timeout(300)
                if kept:
                    # And it plays from here, with no request for it (§161's
                    # review: nothing had ever exercised this path).
                    page.evaluate("""() => {
                        window.__audioAsked = 0;
                        var real = window.fetch;
                        window.fetch = function (u, o) {
                          if (String(u).indexOf('/api/audio') === 0) window.__audioAsked++;
                          return real(u, o);
                        };
                    }""")
                    page.click(f"#myfamFeed .seed-card[data-topic='{kept}'] .seed-card-body")
                    page.wait_for_timeout(1500)
                    assert page.evaluate("FamAudio.isActive()"), \
                        "the episode on this device did not play offline"
                    assert page.evaluate("window.__audioAsked") == 0, \
                        "offline, the device's episode was asked of the server"
                    page.evaluate("stopSpeech()")
            finally:
                page.evaluate("setOffline(false); OfflineShelf.clear()")

        def episodes_are_filed_in_folders_on_both_shelves():
            """After §161: make a folder on each shelf, name it, put an episode
            in it from the row's folder button, and filter by it."""
            ensure_account()
            for kind, opener, body, row_btn in (
                    ("saved", "openSavedAll()", "#svBody", "#svBody .sv-row .shelf-fold"),
                    ("vibe", "openMyVibe()", "#myVibeBody", "#myVibeBody .vibe-row .shelf-fold")):
                page.evaluate(opener)
                page.wait_for_timeout(900)
                if not page.query_selector(row_btn):
                    # The live build may have nothing vibed yet.
                    assert kind == "vibe", f"no folder button on the {kind} shelf"
                    continue
                page.click(f"{body} .shelf-chip.add")
                page.wait_for_selector("#modalOverlay.active", timeout=3000)
                page.fill("#modalInput", "Smoke " + kind)
                page.click("#modalConfirmBtn")
                page.wait_for_timeout(700)
                chips = page.eval_on_selector_all(
                    f"{body} .shelf-chip", "e => e.map(x => x.textContent.trim())")
                assert any(c.startswith("Smoke " + kind) for c in chips), chips
                # The new folder is chosen and empty; back to All to file one.
                page.click(f"{body} .shelf-chip")
                page.wait_for_timeout(300)
                page.click(row_btn)
                page.wait_for_selector("#sheetOverlay.active", timeout=3000)
                page.click(f"#sheetCard .sheet-item:has-text('Smoke {kind}')")
                page.wait_for_timeout(800)
                page.click(f"{body} .shelf-chip:has-text('Smoke {kind}')")
                page.wait_for_timeout(400)
                rows = page.eval_on_selector_all(
                    f"{body} .sv-row, {body} .vibe-row", "e => e.length")
                assert rows == 1, f"the {kind} folder shows {rows} episodes, not the one filed"
                assert page.query_selector(f"{body} .shelf-folder-acts"), \
                    f"no rename or delete on the chosen {kind} folder"
                page.evaluate("shelfPick.saved = ''; shelfPick.vibe = ''")
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(300)

        def forgot_password_is_two_steps_on_the_log_in_screen():
            """§244: "Forgot password?" on the log-in screen only when the
            server can send email, an address first, then the emailed code
            and a new password - and the sign-up warning about having no
            reset is gone once there is one."""
            # The menus checked before this leave their sheets standing.
            page.evaluate("document.querySelectorAll('.modal-overlay.active,"
                          " .sheet-overlay.active').forEach("
                          "  function(el){ el.classList.remove('active'); })")
            page.evaluate("openAuth('login')")
            page.wait_for_selector("#authForgotRow:not([hidden])", timeout=5000)
            page.evaluate("openAuth('signup')")
            page.wait_for_timeout(300)
            assert not page.is_visible("#authForgotRow"), \
                "Forgot password? was offered on the sign-up form"
            assert not page.is_visible("#authNote"), \
                "sign-up still says there is no password reset"
            page.evaluate("openAuth('login')")
            page.wait_for_selector("#authForgotRow:not([hidden])", timeout=5000)
            page.click("#authForgotRow button")
            assert page.is_visible("#authReset") and not page.is_visible("#authForm"), \
                "Forgot password? did not open the reset form"
            assert not page.is_visible("#resetStep2"), \
                "the code was asked for before one was sent"
            # An account to reset: a check before this one may have logged
            # out, and on the live preview a reset needs a real account row.
            ensure_account()
            address = page.evaluate("AUTH.email")
            page.fill("#resetEmail", address)
            page.click("#resetSubmit")
            page.wait_for_selector("#resetStep2:not([hidden])", timeout=5000)
            assert "If that address has a FAM account" in (page.text_content("#resetNote") or ""), \
                "the reset said whether the address has an account"
            page.fill("#resetCode", "12")
            page.click("#resetSubmit")
            page.wait_for_timeout(200)
            assert "6-digit" in (page.text_content("#resetError") or ""), \
                "a short code was not refused under the fields"
            page.fill("#resetCode", "123456")
            page.fill("#resetPassword", "a-brand-new-password")
            page.click("#resetSubmit")
            try:
                page.wait_for_function("() => !document.getElementById('screen-auth')"
                                       ".classList.contains('active')", timeout=10000)
            except Exception:
                raise AssertionError("the reset stayed on the log-in screen: "
                                     + (page.text_content("#resetError") or "no error shown")
                                     + f" (for {address})")
            assert page.evaluate("AUTH.authenticated"), "a reset did not sign the device in"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(300)

        check("The first run asks, then lets you in", first_run_asks_before_it_shows_the_app)
        check("The tour walks the app and can be skipped", the_tour_walks_the_app_and_can_be_skipped)
        check("No weekly recap pops up", no_weekly_recap_pops_up)
        check("dailyFAM's header is the wordmark alone", dailyfams_header_is_the_wordmark_alone)
        check("myFAM renders a rail per signal", myfam)
        check("a tile is a headline with no description",
              a_tile_is_a_headline_with_no_description)
        check("a cold start's rail does not claim to be personal",
              a_cold_start_rail_does_not_claim_to_be_personal)
        check("A category on dailyFAM opens Explore on it, and comes back", categories_open_explore_from_dailyfam)
        check("dailyFAM's categories stand a slow, failed or refused answer", the_categories_survive_a_bad_answer)
        check("Your playlists lead dailyFAM, in every state", your_playlists_lead_dailyfam)
        check("dailyFAM has a door to searchFAM", dailyfam_has_a_door_to_search)
        check("dailyFAM keeps its spacing", dailyfam_keeps_its_spacing)
        check("An unfinished episode carries on from the history",
              an_unfinished_episode_carries_on_from_the_history)
        check("myFAM's header stays put while the rails scroll", myfam_header_stays_put)
        check("The loading screen can be cancelled", the_loading_screen_can_be_cancelled)
        check("DailyFAM's picture develops or gathers friends; a mix glides", the_browse_waits_have_their_own_screens)
        check("Every sport's wait from the score page is its two teams", every_sports_wait_is_its_two_teams)
        check("Messages show faces and typing", messages_show_faces_and_typing)
        check("A file can be attached to a search", attachments)
        check("Searching shows the loading screen", loading_screen_on_a_search)
        check("The loading screen checks off five steps",
              the_loading_screen_checks_off_five_steps)
        check("One tap sends one request", one_tap_is_one_request)
        check("A search is corrected when it is sent", a_search_is_corrected_when_it_is_sent)
        check("Trending searches show on focus", trending_searches_show_on_focus)
        check("A limit leads to the plans", limit_screen_offers_an_upgrade)
        check("One loading screen serves every surface", loading_screen_covers_every_surface)
        check("Save for Later lists the shelf", save_for_later_lists_the_shelf)
        check("The shelf comes back to where it was opened from",
              the_shelf_comes_back_to_where_it_was_opened_from)
        check("The photo editor crops what it shows",
              the_photo_editor_crops_what_it_shows)
        check("Saving is a toggle on every player", saving_is_a_toggle_on_every_player)
        check("The player names its four icons", the_player_names_its_four_icons)
        check("An episode is titled by what it is about",
              an_episode_is_titled_by_what_it_is_about)
        check("Friends navigation comes back to your own profile",
              friends_navigation_comes_back_to_your_own_profile)
        check("A friend's profile shows what they published",
              a_friends_profile_shows_what_they_published)
        check("A profile picture (a friend's, yours) enlarges when held and closes on a tap outside",
              a_friends_picture_enlarges_on_tap)
        check("A new follower is announced and can be followed back",
              a_new_follower_is_announced_and_can_be_followed_back)
        check("Edit profile is a screen with everything on it",
              edit_profile_is_a_screen_with_everything_on_it)
        check("Live captions show the script being read",
              live_captions_show_the_script_being_read)
        check("The sources cluster shows three in the corner",
              the_sources_cluster_shows_three_in_the_corner)
        check("Tapping the player generates nothing",
              tapping_the_player_generates_nothing)
        check("An episode can be shared outside FAM",
              an_episode_can_be_shared_outside_fam)
        check("Messages is its own screen, and the hub keeps its shape",
              your_fam_is_messages_and_only_messages)
        check("An ended episode opens Go Deeper, and nothing starts itself",
              an_ended_episode_opens_go_deeper_and_waits_for_a_tap)
        check("The bar can be dragged to seek", the_bar_can_be_dragged_to_seek)
        check("The account gate reads as a choice", the_account_gate_reads_as_a_choice)
        check("The profile tab is a door until there is an account",
              the_profile_tab_is_a_door_until_there_is_an_account)
        check("An account gate opens the real sign-up screen",
              an_account_gate_opens_the_real_sign_up_screen)
        check("Edit profile chooses up to twelve interests, and five show",
              edit_profile_chooses_up_to_twelve_interests)
        check("DailyFAM lists mixes", dailyfam)
        check("A playlist plays through, then stops", a_playlist_plays_through_and_then_stops)
        check("A playlist goes past an episode that fails", a_playlist_goes_past_an_episode_that_fails)
        check("Create new mix waits for an account",
              the_new_mix_button_waits_for_an_account)
        check("A locked mix list keeps the topic bank",
              a_locked_mix_list_keeps_the_topic_bank)
        check("Search opens on the length it will generate",
              the_search_page_opens_on_the_length_it_will_generate)
        check("Search picks its voice from the bank",
              the_search_page_picks_its_voice_from_the_bank)
        check("Voice search counts down to Search now, and X stops it",
              voice_search_counts_down_to_search_now)
        check("\"Hey FAM\" opens voice search", hey_fam_opens_voice_search)
        check("Add topics takes anything typed, under a short name", picker)
        check("A new mix is made by naming it, then filled", a_new_mix_follows_narrowed_subjects)
        check("A mix cover is square and the avatar is not",
              a_cover_is_square_and_the_avatar_is_not)
        check("DailyFAM searches other people's mixes, and (+) adds one",
              dailyfam_searches_other_peoples_mixes)
        check("Tapping Added again removes the mix", an_added_mix_is_removed_by_the_same_button)
        check("A mix is shared from its menu", a_mix_is_shared_from_its_menu)
        check("Typing narrows what is under a subject", the_interests_list_is_alphabetical)
        check("Follow this? after a search, a reason on a card, the teams strip",
              following_reaches_dailyfam)
        check("Not interested takes a tile off the page", not_interested_takes_a_tile_off_the_page)
        check("Explore is one dropdown of numbered lists", explore_is_one_dropdown_of_numbered_lists)
        check("Explore is asked for ahead and drawn at once", explore_is_asked_for_ahead_and_drawn_at_once)
        check("yourFAM is drawn on its first frame", your_fam_is_drawn_on_its_first_frame)
        check("A playlist's page follows what plays", a_playlists_page_follows_what_plays)
        check("Messages opens and closes", messages_sheet)
        check("YourFAM renders identity, friends, messages and shelf", profile)
        check("The player's X minimises into the mini bar",
              the_players_x_minimises_into_the_mini_bar)
        check("Interests from Settings are the listener's own list",
              interests_from_settings_are_the_listeners_own_list)
        check("Sharing to a person asks first",
              sharing_to_a_person_asks_first)
        check("Listening history has its four tabs",
              listening_history_has_its_four_tabs)
        check("A chat can be deleted, and return makes a new line",
              a_chat_can_be_deleted_and_return_makes_a_new_line)
        check("Mix visibility can be toggled", mix_visibility)
        check("Every settings screen comes back to Settings",
              every_settings_screen_comes_back_to_settings)
        check("Location is collected at sign-up and editable after",
              location_is_collected_and_editable)
        check("The interest catalogue is the whole list",
              the_interest_catalogue_is_the_whole_list)
        check("The catalogue saves what was chosen",
              the_catalogue_saves_what_was_chosen)
        check("The catalogue search adds what it did not find",
              the_catalogue_search_can_add_what_it_did_not_find)
        check("The app opens on the front door, not on myFAM",
              the_app_opens_on_the_front_door_rather_than_flashing_myfam)
        check("A message arrives without being asked for",
              a_message_arrives_without_being_asked_for)
        check("A sent message appears before the server answers",
              a_sent_message_appears_before_the_server_answers)
        check("An interest chip opens its topic",
              an_interest_chip_opens_its_topic)
        check("A phone number says which country",
              a_phone_number_says_which_country)
        check("VIBE! is on every real player", echo_button)
        check("The mini bar offers no VIBE", the_mini_bar_offers_no_vibe)
        check("One transport for one episode", one_transport_for_one_episode)
        check("VIBE! state reaches every player", echo_state_reaches_every_player)
        check("A myFAM card can be saved, never waved off",
              a_myfam_card_is_saved_and_never_waved_off)
        check("An explicit episode carries the E", an_explicit_episode_carries_the_e)
        check("A friend's vibes play as stories", a_friends_vibes_play_as_stories)
        check("A face travels to its profile and home", a_face_travels_to_its_profile)
        check("Offline fades what is not on the device",
              offline_fades_what_is_not_on_the_device)
        check("Episodes can be filed in folders on both shelves",
              episodes_are_filed_in_folders_on_both_shelves)
        check("Voice search's words can be corrected before searching",
              voice_search_words_can_be_corrected)
        check("View more shows sixteen and refreshes to new ones",
              view_more_shows_sixteen_and_refreshes)
        check("daily, my and your are one face, centred; friends listened shows",
              headings_centred_and_friends_listened)
        check("The search bar is one line with its buttons on the right",
              the_search_bar_is_one_line_with_its_buttons_on_the_right)
        check("The player's menu and the queue", the_player_menu_and_the_queue)
        check("The queue moves by hand", the_queue_moves_by_hand)
        check("Round-two motion holds nothing and leaves nothing behind",
              round_two_motion_holds_nothing)
        check("Round-three motion holds nothing and leaves nothing behind",
              round_three_motion_holds_nothing)
        check("dailyFAM's round-three motion holds nothing and leaves nothing behind",
              dailyfam_motion_holds_nothing)
        check("myFAM's round-three motion holds nothing and leaves nothing behind",
              myfam_motion_holds_nothing)
        check("search's round-three motion holds nothing and leaves nothing behind",
              search_motion_holds_nothing)
        check("Messages' round-three motion holds nothing and leaves nothing behind",
              messages_motion_holds_nothing)
        check("yourFAM's round-three motion holds nothing and leaves nothing behind",
              yourfam_motion_holds_nothing)

        def a_sent_undo_does_nothing():
            """§646, the first audit's stale Undo: a commit sent early (the
            page hidden) takes its line and its Undo with it; a shelf read
            again while a removal's Undo is up does not draw the row back,
            and Undo then puts back one row, not a second."""
            ensure_account()
            page.evaluate("Tour.on() && Tour.skip(); setTab('home')")
            r = page.evaluate("""() => { var log = [];
                snack('Removed', { label: 'Undo', run: function(){ log.push('run'); },
                                   done: function(){ log.push('done'); } });
                Object.defineProperty(document, 'hidden', { configurable: true, get: function(){ return true; } });
                document.dispatchEvent(new Event('visibilitychange'));
                delete document.hidden;
                var bar = document.getElementById('snack'), b = document.getElementById('snackAct');
                var up = bar.classList.contains('show') && !b.hidden;
                b.click();
                return { log: log, up: up }; }""")
            assert r == {"log": ["done"], "up": False}, f"an Undo outlived its sent request: {r}"
            # Saved for Later, reopened inside the five seconds.
            page.evaluate("openSaved()")
            page.wait_for_timeout(900)
            if not page.evaluate("(savedCache.items || []).length"):
                page.evaluate("""() => fetch('/api/saved', { method: 'POST', headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({ query: 'why the sky is blue', minutes: 3, title: 'Why the sky is blue' }) })""")
                page.evaluate("openSaved()")
                page.wait_for_timeout(900)
            sid = page.evaluate("savedCache.items[0].id")
            page.evaluate("id => removeSaved(id)", sid)
            page.wait_for_timeout(500)
            page.evaluate("goBack()")
            page.wait_for_timeout(400)
            page.evaluate("openSaved()")
            page.wait_for_timeout(900)
            rows = "id => document.querySelectorAll('#svBody .sv-row[data-key=\"s:' + id + '\"]:not(.motion-row)').length"
            assert page.evaluate(rows, sid) == 0, "a removed row came back when the shelf was read again"
            assert page.evaluate("document.getElementById('snack').classList.contains('show')"), "the Undo line went"
            page.click("#snackAct")
            page.wait_for_timeout(500)
            assert page.evaluate(rows, sid) == 1, "Undo after a reread drew the row twice, or not at all"
            page.evaluate("hideSnack(); goBack()")
            page.wait_for_timeout(300)

        def second_audit_holds():
            """§647, the second audit, driven rather than read: the source
            pins passed while a refused switch stayed on. A Settings switch
            the server refuses flips back; under reduced motion the bottom
            line and its dot do not move at all; a tile's save lit on the tap
            survives a shelf read that started before it."""
            ensure_account()
            page.evaluate("Tour.on() && Tour.skip(); stopSpeech(); clearGenOverlay(); hideSnack();")
            # A refused switch goes back to what the server has.
            page.evaluate("openSettings()")
            page.wait_for_selector("#screen-settings.active", timeout=8000)
            page.wait_for_timeout(900)
            row = '#settingsBody [data-set="private-mode"]'
            assert page.query_selector(row), "Settings has no Private mode switch"
            was = page.get_attribute(row, "aria-checked")
            page.evaluate("""() => { window.__a2Fetch = window.fetch;
                window.fetch = function(u, o){
                  if(String(u).indexOf('/api/preferences') === 0 && o && o.method === 'POST')
                    return Promise.resolve(new Response('no', { status: 500 }));
                  return window.__a2Fetch.apply(this, arguments); }; }""")
            try:
                # Read on the tap's own frame: the refusal answers before a
                # second round trip from here would.
                flipped = page.evaluate("""(sel) => { var r = document.querySelector(sel); r.click();
                    return r.getAttribute('aria-checked'); }""", row)
                page.wait_for_timeout(800)
                after = page.evaluate("""(sel) => { var r = document.querySelector(sel);
                    return { checked: r.getAttribute('aria-checked'),
                             knob: r.querySelector('.mix-switch').classList.contains('on') }; }""", row)
            finally:
                page.evaluate("window.fetch = window.__a2Fetch; hideSnack();")
            assert flipped != was, "the switch did not flip on the tap"
            assert after == {"checked": was, "knob": was == "true"}, \
                f"a refused Private mode stayed as tapped: was {was}, now {after}"
            page.evaluate("goBack()")
            page.wait_for_timeout(500)
            # Reduced motion: the line and its dot arrive with no transition.
            page.emulate_media(reduced_motion="reduce")
            try:
                moved = page.evaluate("""() => { var out = {};
                    toast('Reduced');
                    var t = document.getElementById('toast');
                    out.toast = getComputedStyle(t).transitionDuration;
                    out.toastDot = getComputedStyle(t, '::before').transitionDuration;
                    snack('Reduced', { label: 'Undo', run: function(){} });
                    var s = document.getElementById('snack');
                    out.snack = getComputedStyle(s).transitionDuration;
                    out.snackDot = getComputedStyle(s, '::before').transitionDuration;
                    out.running = s.getAnimations().length + t.getAnimations().length;
                    snackCommit = null; hideSnack();
                    return out; }""")
            finally:
                page.emulate_media(reduced_motion="no-preference")
            assert all(moved[k].split(",")[0].strip() == "0s" for k in ("toast", "toastDot", "snack", "snackDot")) \
                and moved["running"] == 0, f"the bottom line moved under reduced motion: {moved}"
            # A tile's save survives an older shelf read.
            page.evaluate("loadMyFamFeed(); setTab('myfam')")
            page.wait_for_timeout(2500)
            r = page.evaluate("""async () => {
                var real = window.fetch;
                window.fetch = function(u, o){
                  var pr = real.apply(this, arguments);
                  if(String(u).indexOf('/api/saved') === 0 && !(o && o.method))
                    return new Promise(function(res){ setTimeout(function(){ res(pr); }, 600); });
                  return pr; };
                try {
                  var btn = document.querySelector('#myfamFeed [data-tile-save]');
                  if(!btn) return null;
                  var id = btn.getAttribute('data-tile-save'), sel = '[data-tile-save="' + id + '"]';
                  var was = btn.classList.contains('saved-on');
                  loadTileSaves();
                  await new Promise(function(res){ setTimeout(res, 50); });
                  btn.click();
                  var lit = document.querySelector(sel).classList.contains('saved-on');
                  await new Promise(function(res){ setTimeout(res, 1200); });
                  var after = document.querySelector(sel).classList.contains('saved-on');
                  if(after !== was){ document.querySelector(sel).click();
                    await new Promise(function(res){ setTimeout(res, 600); }); }
                  return { flipped: lit !== was, kept: after === lit };
                } finally { window.fetch = real; hideSnack(); }
            }""")
            assert r is not None, "dailyFAM drew no tile with a save"
            assert r == {"flipped": True, "kept": True}, f"an older shelf read undid a tile's save: {r}"

        check("An Undo whose request has gone does nothing", a_sent_undo_does_nothing)
        check("A refused switch flips back; reduced motion moves no line; a tile's save holds",
              second_audit_holds)
        check("A search asks before its words go to the AI", asks_before_words_go_to_ai)
        check("A shared name asks which one, then plays the choice",
              asks_which_reading_of_a_shared_name)
        check("Report and Block are in the menus", report_and_block_are_in_the_menus)
        check("Forgot password is two steps on the log-in screen",
              forgot_password_is_two_steps_on_the_log_in_screen)
        check("Go Deeper keeps a playlist going; captions are a pill",
              go_deeper_keeps_the_mix_and_captions_are_a_pill)

        def the_owners_1116_notes():
            """§637, pressed rather than read: a mix's Edit topics takes a
            topic out with an X; Friends is two tabs; captions keep what was
            said, scroll back, and are off again on the next episode; Private
            is a lock that leaves the page's colours alone."""
            ensure_account()
            # Private: the lock is pressed and nothing is repainted.
            page.evaluate("setTab('home')")
            page.wait_for_timeout(300)
            ground = "getComputedStyle(document.getElementById('screen-home')).backgroundColor"
            before = page.evaluate(ground)
            # The first tap on a device says what the lock does and turns
            # nothing on (11.24 packet, §690); its own row turns it on.
            page.evaluate("localStorage.removeItem('fam.privateExplained')")
            page.click("#privateBubble")
            page.wait_for_selector("#sheetOverlay.active #privateExplain", timeout=3000)
            assert page.get_attribute("#privateBubble", "aria-pressed") == "false", \
                "the lock closed before anybody said yes"
            said = page.text_content("#privateExplain")
            assert "history" in said and "Friends" in said and "tap the lock again" in said, said
            page.click("#sheetCard .sheet-cancel")
            page.wait_for_timeout(200)
            assert page.get_attribute("#privateBubble", "aria-pressed") == "false", "Cancel turned it on"
            page.click("#privateBubble")
            page.wait_for_selector("#sheetOverlay.active #privateExplain", timeout=3000)
            page.click("#sheetCard .sheet-item")
            page.wait_for_timeout(200)
            assert page.get_attribute("#privateBubble", "aria-pressed") == "true"
            assert page.evaluate(ground) == before, "Private repainted the search page"
            assert page.eval_on_selector("#privateBubble .lock-shut", "e => getComputedStyle(e).display") != "none"
            page.click("#privateBubble")
            page.wait_for_timeout(200)
            assert page.get_attribute("#privateBubble", "aria-pressed") == "false"
            # Explained once: from here the lock is one tap either way.
            page.click("#privateBubble")
            page.wait_for_timeout(200)
            assert page.get_attribute("#privateBubble", "aria-pressed") == "true", \
                "an explained lock asked again"
            assert not page.eval_on_selector("#sheetOverlay", "e => e.classList.contains('active')")
            page.click("#privateBubble")
            page.wait_for_timeout(200)
            assert page.get_attribute("#privateBubble", "aria-pressed") == "false"

            # Friends: two tabs, Friends | Requests (§747), and Requests lists
            # the requests waiting and the ones sent.
            page.evaluate("openFriends()")
            page.wait_for_timeout(1200)
            tabs = page.eval_on_selector_all("#friendsBody .fr-tabs .pf-tab", "e => e.map(t => t.textContent.trim())")
            assert len(tabs) == 2 and tabs[0].startswith("Friends") and tabs[1].startswith("Requests"), tabs
            page.click("#friendsBody .fr-tabs .pf-tab:nth-child(2)")
            page.wait_for_timeout(200)
            rows = page.eval_on_selector_all("#friendsBody .fr-row", "e => e.length")
            assert rows == page.evaluate("(friendsData.requests || []).length + (friendsData.requested || []).length"), \
                "Requests does not list every request"
            page.evaluate("showFriendsTab('friends'); goBack()")

            # Captions: what was said stays above the sentence being read.
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)
            page.evaluate("document.querySelectorAll('#myfamFeed .seed-card')[0].click()")
            page.wait_for_timeout(1200)
            assert not page.evaluate("captionsOn()"), "captions were on as the episode started"
            page.evaluate("toggleCC()")
            page.wait_for_timeout(1500)
            if page.evaluate("captionSentences.length") >= 4:
                page.evaluate(
                    "window.__ccNow = captionIndexNow;"
                    " captionIndexNow = function(){ return captionSentences.length - 1; };"
                    " renderCaptions()")
                page.wait_for_timeout(200)
                said = page.eval_on_selector_all("#cc-text .cc-said", "e => e.length")
                assert said == page.evaluate("captionSentences.length - 1"), \
                    f"{said} spoken sentences are kept in the captions"
                assert page.evaluate("captionFollow"), "the captions stopped following the voice"
                if page.evaluate("var b = document.getElementById('cc-text'); b.scrollHeight > b.clientHeight + 40"):
                    page.evaluate("document.getElementById('cc-text').scrollTop = 0")
                    page.wait_for_timeout(250)
                    assert not page.evaluate("captionFollow"), \
                        "scrolling back did not hold the captions where the listener put them"
                page.evaluate("captionIndexNow = window.__ccNow")
            # The next episode starts with them off, whatever this one had.
            page.evaluate("document.querySelectorAll('#myfamFeed .seed-card')[1].click()")
            page.wait_for_timeout(1200)
            assert not page.evaluate("captionsOn()"), "captions carried over to the next episode"
            assert page.evaluate("localStorage.getItem('fam.captions')") is None
            page.evaluate("stopSpeech(); clearGenOverlay()")

            # Edit topics: an X on every topic, and one press removes it.
            page.evaluate("openPlayFAM()")
            page.wait_for_selector("#mixList .pl-card", timeout=10000, state="attached")
            mix = page.evaluate(
                "() => { var m = mixes.filter(function(x){ return (x.items || []).length >= 2; })[0];"
                " return m ? m.id : ''; }")
            if not mix:
                page.evaluate("openMyFamTab()")
                return
            page.evaluate("id => openMix(id)", mix)
            page.wait_for_timeout(400)
            assert not page.query_selector("#mixBody .mix-bubbles"), "the day bubbles are back"
            count = page.evaluate("mixById(currentMixId).items.length")
            page.evaluate("openMixMenu()")
            page.wait_for_timeout(300)
            page.click("#sheetCard >> text=Edit topics")
            page.wait_for_timeout(400)
            xs = page.eval_on_selector_all("#mixOrder .mix-topic-x", "e => e.length")
            assert xs == count, f"{xs} of {count} topics have an X"
            assert not page.query_selector("#mixBody .mix-play"), "Play is offered while editing"
            first = page.get_attribute("#mixOrder .mix-topic-x", "data-id")
            page.click("#mixOrder .mix-topic-x")
            page.wait_for_timeout(700)
            left = page.evaluate("mixById(currentMixId).items.map(function(i){ return i.id; })")
            assert len(left) == count - 1 and first not in left, f"the X did not remove {first}: {left}"
            page.click("#mixBody .mix-edit-done")
            page.wait_for_timeout(200)
            assert not page.query_selector("#mixOrder .mix-topic-x"), "Done left the X's on"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(300)

        check("The 11.16 notes: edit topics, two friends tabs, captions that scroll, a lock",
              the_owners_1116_notes)

        def a_swipe_down_puts_the_player_away():
            """The owner's 11.18 notes: swipe down on the player to collapse
            it into the mini player. It minimises, as the Home mark does, and
            never stops; a swipe on the scrubber is a seek, not a close."""
            page.evaluate("stopSpeech(); hideNowBar(); clearGenOverlay(); setTab('home')")
            page.wait_for_timeout(300)
            page.evaluate("""
                TOPICS['_smoke_swipe'] = { title: 'Why bonds move', prompt: 'why bonds move',
                                           source: 'Your search', surface: 'search',
                                           caption: '' };
                generate('_smoke_swipe');
            """)
            page.wait_for_selector("#screen-player.active", timeout=15000)
            page.wait_for_function("FamAudio.isActive()", timeout=15000)
            page.wait_for_timeout(300)
            swipe = """([sel, x, y0, y1]) => {
                var el = document.querySelector(sel);
                function t(y){ return new Touch({ identifier: 1, target: el, clientX: x, clientY: y }); }
                el.dispatchEvent(new TouchEvent('touchstart', { bubbles: true, touches: [t(y0)], changedTouches: [t(y0)] }));
                el.dispatchEvent(new TouchEvent('touchend', { bubbles: true, touches: [], changedTouches: [t(y1)] }));
            }"""
            page.evaluate(swipe, ["#screen-player .progress-wrap", 180, 300, 500])
            page.wait_for_timeout(300)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-player", \
                "a drag on the scrubber put the player away"
            # Nor a drag on the open captions card: that is the card's (it
            # closes captions) or reading back through its transcript.
            page.evaluate("toggleCC()")
            page.wait_for_timeout(200)
            page.evaluate("document.getElementById('cc-text').scrollTop = 40")
            page.evaluate(swipe, ["#ccPanel #cc-text", 180, 300, 500])
            page.wait_for_timeout(300)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-player", \
                "a drag in the captions put the player away"
            if page.evaluate("document.getElementById('ccPanel').classList.contains('on')"):
                page.evaluate("toggleCC()")
            page.wait_for_timeout(200)
            page.evaluate(swipe, ["#screen-player", 180, 200, 420])
            page.wait_for_timeout(400)
            assert page.eval_on_selector(".screen.active", "e => e.id") == "screen-home", \
                "a swipe down did not put the player away"
            assert page.evaluate("FamAudio.isActive()"), "the swipe stopped the episode"
            bar = page.query_selector("#screen-home #nowBar")
            assert bar and bar.is_visible(), "no mini player after the swipe"
            page.evaluate("stopSpeech(); hideNowBar(); clearGenOverlay(); openMyFamTab()")
            page.wait_for_timeout(300)

        check("The 11.18 notes: a swipe down puts the player away into the mini player",
              a_swipe_down_puts_the_player_away)

        def report_a_problem_from_the_player():
            """§653: the player's ⋯ menu has "Report a problem", beside and
            apart from Report, and it opens the report box carrying this
            episode."""
            page.evaluate("stopSpeech(); hideNowBar(); clearGenOverlay(); setTab('home')")
            page.wait_for_timeout(300)
            page.evaluate("""
                TOPICS['_smoke_problem'] = { title: 'Why bonds move', prompt: 'why bonds move',
                                             source: 'Your search', surface: 'search',
                                             caption: '' };
                generate('_smoke_problem');
            """)
            page.wait_for_selector("#screen-player.active", timeout=15000)
            page.wait_for_function("FamAudio.isActive()", timeout=15000)
            page.evaluate("openPlayerMenu()")
            page.wait_for_timeout(400)
            rows = page.evaluate(
                "() => Array.from(document.querySelectorAll('#sheetCard .sheet-item'))"
                ".map(e => e.textContent.trim())")
            assert "Report a problem" in rows, f"no Report a problem in the menu: {rows}"
            page.evaluate("""() => Array.from(document.querySelectorAll('#sheetCard .sheet-item'))
                .find(e => e.textContent.trim() === 'Report a problem').click()""")
            page.wait_for_timeout(500)
            assert page.is_visible("#feedbackOverlay"), "the report box did not open"
            ctx = page.text_content("#feedbackCtx") or ""
            assert "screen player" in ctx and "transcript" in ctx, \
                f"the report does not carry the episode: {ctx}"
            page.click("#feedbackCancel")
            page.wait_for_timeout(200)
            page.evaluate("stopSpeech(); hideNowBar(); clearGenOverlay(); openMyFamTab()")
            page.wait_for_timeout(300)

        check("§653: Report a problem on the player opens the report box with the episode",
              report_a_problem_from_the_player)

        def the_747_packet_picker_chips_and_requests():
            """§747: Settings' topics open the door's picker as an editor;
            the sports tab and the team search filter by league; the
            Friends page has a Requests tab."""
            page.evaluate("openSettings()")
            page.wait_for_timeout(500)
            page.evaluate("Onboarding.editTopics()")
            page.wait_for_selector("#screen-ob.active #obList .ob-row", timeout=10000)
            assert page.evaluate("document.getElementById('obBars').hidden"), \
                "editing topics showed the run's step bars"
            assert page.inner_text("#obLabel").strip() == "Save"
            page.evaluate("Onboarding.tab('sports')")
            # §830: the sports tab is ESPN's circles, Leagues first; a
            # league's circle opens its teams (it was a row of chips).
            page.wait_for_selector("#obList .ob-cell", timeout=5000)
            heads = page.eval_on_selector_all("#obList .ob-sec", "e => e.map(x => x.textContent.trim())")
            assert heads[:2] == ["Leagues", "Sports"], heads
            cells = page.eval_on_selector_all("#obList .ob-cell", "e => e.map(x => x.dataset.label)")
            assert "NFL" in cells and "Cycling" in cells, cells[:8]
            page.click('#obList .ob-cell[data-label="NFL"] .ob-cell-n')
            page.wait_for_timeout(200)
            assert page.query_selector("#obList .ob-back"), "an opened league has no way back"
            teams = page.eval_on_selector_all("#obList .ob-row", "e => e.map(x => x.dataset.label)")
            assert teams[0] == "NFL" and "Philadelphia Eagles" in teams, teams[:5]
            assert teams[1:] == sorted(teams[1:], key=str.lower), "the league's teams are not A to Z"
            # §894: every league opens, MLS too (it was tap-to-follow),
            # to rows A to Z under its own row - no grid.
            page.click("#obList .ob-back")
            page.wait_for_selector('#obList .ob-cell[data-label="Major League Soccer"]', timeout=5000)
            assert not page.query_selector('#obList .ob-cell[data-label="Major League Soccer"] .ob-check'), \
                "a league's circle is still tap-to-follow"
            page.click('#obList .ob-cell[data-label="Major League Soccer"] .ob-cell-n')
            page.wait_for_timeout(200)
            clubs = page.eval_on_selector_all("#obList .ob-row", "e => e.map(x => x.dataset.label)")
            assert clubs[0] == "Major League Soccer" and "Seattle Sounders" in clubs, clubs[:5]
            assert clubs[1:] == sorted(clubs[1:], key=str.lower), "a league's sides are not A to Z"
            assert not page.query_selector("#obList .ob-teams"), "an opened league is still a grid"
            # §841: a sport opens to what is under it and is never
            # followed whole - no check on its circle, no row of its own.
            page.click("#obList .ob-back")
            page.wait_for_selector('#obList .ob-cell[data-label="Baseball"]', timeout=5000)
            assert not page.query_selector('#obList .ob-cell[data-label="Baseball"] .ob-check'), \
                "a sport's circle can still be followed whole"
            page.click('#obList .ob-cell[data-label="Baseball"]')
            page.wait_for_timeout(200)
            under = page.eval_on_selector_all("#obList .ob-row", "e => e.map(x => x.dataset.label)")
            assert "Baseball" not in under and "MLB" in under, under[:6]
            page.click("#obList .ob-back")
            page.wait_for_timeout(150)
            page.evaluate("Onboarding.back()")
            page.wait_for_selector("#screen-settings.active", timeout=5000)
            page.evaluate("openLiveSearch('teams')")
            page.wait_for_selector("#lsBody .ls-league", timeout=5000)
            leagues = page.eval_on_selector_all("#lsBody .ls-league", "e => e.map(x => x.textContent)")
            assert leagues[:5] == ["All", "NFL", "NBA", "MLB", "NHL"], leagues
            page.evaluate("pickLiveLeague('NHL')")
            page.wait_for_timeout(150)
            shown = page.eval_on_selector_all("#lsBody .ls-row i", "e => e.map(x => x.textContent)")
            # The league's own row, on top since §769, says "Every NHL
            # score"; every team under it says its league.
            assert shown and set(shown) <= {"NHL", "Every NHL score"} and "NHL" in shown, shown[:5]
            page.evaluate("goBack()")
            page.wait_for_timeout(400)
            page.evaluate("openFriends && openFriends()")
            page.wait_for_timeout(600)
            assert "Requests" in page.inner_text("#screen-friends"), "no Requests tab on Friends"
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(400)

        check("§747/§830: the new picker from Settings, league circles, and friend requests",
              the_747_packet_picker_chips_and_requests)

        def college_sports_picker_920():
            """§920 (docs/college-sports/PLAN.md section 7): one College
            Sports circle; schools under conference headings; (+) opens a
            school's own sports and follows nothing; a count, then a check;
            one tray chip per school; search by nickname and by sport."""
            page.evaluate("openSettings()")
            page.wait_for_timeout(400)
            page.evaluate("Onboarding.editTopics()")
            page.wait_for_selector("#screen-ob.active #obList .ob-row", timeout=10000)
            page.evaluate("Onboarding.tab('sports')")
            page.wait_for_selector("#obList .ob-cell", timeout=5000)
            cells = page.eval_on_selector_all("#obList .ob-cell", "e => e.map(x => x.dataset.label)")
            assert cells.count("College Sports") == 1, cells
            assert "College Football" not in cells and "College Basketball" not in cells, cells
            page.click('#obList .ob-cell[data-label="College Sports"] .ob-cell-n')
            page.wait_for_selector("#obList .ob-cs-row", timeout=5000)
            heads = page.eval_on_selector_all("#obList .ob-sec", "e => e.map(x => x.textContent.trim())")
            assert heads[:11] == ["SEC", "Big Ten", "Big 12", "ACC", "Pac-12", "American", "Mountain West",
                                  "Sun Belt", "MAC", "Conference USA", "Big East"], heads[:11]
            picks = page.evaluate("Onboarding.state().picks")
            page.click('#obList .ob-cs-row[data-school="alabama"]')
            page.wait_for_timeout(250)
            assert page.evaluate("Onboarding.state().picks") == picks, "opening a school followed something"
            sports = page.eval_on_selector_all('#obList .ob-cs-drop[data-school="alabama"] .ob-cs-sport b',
                                               "e => e.map(x => x.textContent)")
            assert sports == ["All sports", "Football", "Men's Basketball", "Women's Basketball", "Baseball",
                              "Softball", "Women's Volleyball", "Women's Soccer", "Women's Gymnastics"], sports
            page.click('#obList .ob-cs-sport[data-label="Alabama softball"]')
            page.click('#obList .ob-cs-sport[data-label="Alabama baseball"]')
            page.wait_for_timeout(400)
            badge = page.inner_text('#obList .ob-cs-row[data-school="alabama"] .ob-cs-badge').strip()
            assert badge == "2", badge
            chips = page.eval_on_selector_all("#obTray .ob-slot.filled", "e => e.map(x => x.dataset.k)")
            assert chips.count("cs-alabama") == 1, chips
            # Every school's circle says something: a logo or its initials.
            assert page.evaluate("""() => Array.from(document.querySelectorAll('#obList .ob-cs-ico'))
                .every(e => e.querySelector('img') || e.textContent.trim())""")
            page.click('#obList .ob-cs-row[data-school="vanderbilt"]')
            page.wait_for_timeout(250)
            assert not page.query_selector('#obList .ob-cs-drop[data-school="alabama"]'), "two schools open"
            assert not page.query_selector('#obList .ob-cs-sport[data-label="Vanderbilt softball"]')
            page.click('#obList .ob-cs-row[data-school="ohio-state"]')
            page.wait_for_timeout(250)
            page.click('#obList .ob-cs-all[data-school="ohio-state"]')
            page.wait_for_timeout(400)
            assert page.get_attribute('#obList .ob-cs-row[data-school="ohio-state"]', "data-state") == "all"
            assert page.evaluate("Onboarding.state().picks") == picks + 16
            page.fill("#obFind", "crimson tide")
            page.wait_for_timeout(400)
            assert page.eval_on_selector_all("#obList .ob-cs-row", "e => e.map(x => x.dataset.school)")[:1] == ["alabama"]
            page.fill("#obFind", "alabama softball")
            page.wait_for_timeout(400)
            assert page.query_selector('#obList .ob-cs-drop[data-school="alabama"]'), \
                "a school and a sport did not open the school"
            page.fill("#obFind", "")
            page.wait_for_timeout(300)
            page.evaluate("Onboarding.back()")
            page.wait_for_timeout(500)
            page.evaluate("openMyFamTab()")
            page.wait_for_timeout(300)

        check("§920: College Sports - one circle, schools by conference, each school's own sports",
              college_sports_picker_920)

        def a_price_card_opens_its_stock_page():
            # §887: a price card grows into its own page - the chart, the
            # day's range and figures, one button - and nothing plays.
            page.evaluate("""() => { myFamTopics['quote-MRVL'] = { id: 'quote-MRVL', symbol: 'MRVL',
                name: 'Marvell Technology', price: 84.12, change: 3.41, open: true,
                as_of: Date.now() / 1000, closed_at: 0, title: 'Marvell Technology stock today' };
                askLiveCard('quote-MRVL'); }""")
            page.wait_for_selector("#screen-stock.active #stkBody .stk-chart svg", timeout=5000)
            body = page.inner_text("#stkBody")
            for words in ("Marvell Technology", "MRVL", "DAY\u2019S RANGE", "Prev close", "Volume",
                          "Hear what moved Marvell Technology", "Market data powered by Tiingo."):
                assert words.lower() in body.lower(), (words, body[:300])
            assert "Hear an episode about" not in (page.inner_text("#sheetCard") or ""), "the old popup opened"
            assert not page.query_selector("#screen-player.active"), "opening the page started an episode"
            page.evaluate("goBack()")
            page.wait_for_timeout(400)

        check("§887: a price card opens its stock page, and nothing plays",
              a_price_card_opens_its_stock_page)

        def the_stock_chart_picks_a_range_and_reads_a_moment():
            # §892: 1D 1W 1M 6M over the chart; dragging the dot reads the
            # price at that moment into a bubble and the header; a range
            # switch redraws the line ending at the shown price.
            page.evaluate("""() => askLiveCard('quote-MRVL')""")
            page.wait_for_selector("#screen-stock.active #stkPlot", timeout=5000)
            # The page is still sliding in: measured now, the chart sits
            # 240px right of where it lands, and the drag reads its last
            # point (§894). Wait until it has stopped moving.
            page.wait_for_function("""() => { const b = document.getElementById('stkPlot').getBoundingClientRect();
                const was = window.__stkX; window.__stkX = b.left; return was === b.left; }""",
                                   polling=100, timeout=5000)
            tabs = page.eval_on_selector_all(".stk-tabs button", "bs => bs.map(b => b.textContent)")
            assert tabs == ["1D", "1W", "1M", "6M"], tabs
            assert page.get_attribute('.stk-tabs [data-range="1D"]', "aria-pressed") == "true"
            assert page.inner_text("#stkPrice") == "84.12", page.inner_text("#stkPrice")
            assert len(page.query_selector_all("#stkPlot .stk-tick")) >= 6, "the axes are unlabelled"
            box = page.query_selector("#stkPlot").bounding_box()
            page.mouse.move(box["x"] + box["width"] * 0.3, box["y"] + box["height"] * 0.5)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] * 0.45, box["y"] + box["height"] * 0.5)
            page.mouse.up()
            moved = page.inner_text("#stkPrice")
            assert moved != "84.12" and moved in page.inner_text("#stkBub"), (moved, page.inner_text("#stkBub"))
            assert "since prev close" in page.inner_text("#stkAt"), page.inner_text("#stkAt")
            page.click('.stk-tabs [data-range="6M"]')
            assert page.get_attribute('.stk-tabs [data-range="6M"]', "aria-pressed") == "true"
            assert page.inner_text("#stkPrice") == "84.12"
            assert "past 6 months" in page.inner_text("#stkAt"), page.inner_text("#stkAt")
            page.focus("#stkPlot")
            page.keyboard.press("Home")
            assert page.inner_text("#stkPrice") != "84.12", "the arrow keys do not move the dot"
            assert not page.query_selector("#screen-player.active"), "reading the chart started an episode"
            page.evaluate("goBack()")
            page.wait_for_timeout(400)

        check("§892: the stock chart picks a range and reads a moment", the_stock_chart_picks_a_range_and_reads_a_moment)

        if errors:
            failures.append(f"page errors: {errors}")
            print(f"  FAIL  page errors: {errors}")
        browser.close()

    if failures:
        print(f"\n{len(failures)} check(s) failed", file=sys.stderr)
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
