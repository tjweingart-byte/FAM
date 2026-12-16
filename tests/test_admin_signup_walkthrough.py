"""The admin sign-up walkthrough (PROBLEMS.md §722).

`/admin/signup` shows every step of joining and signing in on the real
pages, drawn in a frame by an admin-only route that puts
`admin_ui/signup_frame.js` in front of the page. What these pin: the page
and its frames are an admin's only; the flag that switches the script on is
put there only by the admin route, never in the pages listeners get; the
script answers every write in the browser; and the functions it drives in
the app still exist, so a rename cannot quietly break a step.
"""
from __future__ import annotations

import os
import pathlib
import re
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import signup_walkthrough as sw
from tests.test_waitlist import world  # noqa: F401 (fixture)

ROOT = pathlib.Path(__file__).resolve().parent.parent
SHIM = (ROOT / "admin_ui" / "signup_frame.js").read_text(encoding="utf-8")
INDEX = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
WAITLIST = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
ADMIN = {"X-Admin-Token": "admin-secret"}


def test_the_steps_run_in_the_order_a_member_meets_them():
    ids = list(sw.STEP_IDS)
    assert len(ids) == len(set(ids))
    # The waitlist comes first, then the app's door, then the first run.
    assert ids.index("landing") < ids.index("status") < ids.index("granted")
    assert "setup" not in ids  # §749: no profile while waiting
    assert ids.index("granted") < ids.index("welcome") < ids.index("invite") < ids.index("login")
    # The two doors (§735): the account is the fresh door's; a member let
    # in by the link (§916) - no password first - says who they are, then
    # topics; free ears and alerts come after the first episode.
    assert "password-first" not in ids
    assert ids.index("reset-code") < ids.index("account") < ids.index("profile")
    assert ids.index("profile") < ids.index("topics") < ids.index("handoff")
    assert ids.index("handoff") < ids.index("activation") < ids.index("tour")
    assert ids.index("tour") < ids.index("times-card") < ids.index("moments") < ids.index("alerts")
    assert "topics-specific" not in ids
    assert {s.page for s in sw.STEPS} == {"waitlist", "app"}
    for s in sw.STEPS:
        assert s.title and s.caption


def test_the_page_and_its_frames_are_an_admins_only(world, monkeypatch):
    guest = TestClient(world.app)
    for path in ("/admin/signup/frame/app?step=welcome",
                 "/admin/signup/frame/waitlist?step=landing",
                 "/api/admin/signup/steps",
                 "/api/admin/signup/preview?interests=sports"):
        assert guest.get(path, follow_redirects=False).status_code == 404, path
    # The shell is a sign-in form with nothing in it, like /admin/waitlist.
    assert guest.get("/admin/signup").status_code == 200
    # With no admin configured, not even the shell.
    monkeypatch.setattr(world, "ADMIN_TOKEN", "")
    monkeypatch.delenv("FAM_ADMIN_ACCOUNTS", raising=False)
    assert guest.get("/admin/signup").status_code == 404


def test_an_admin_gets_each_real_page_with_the_script_in_front(world):
    admin = TestClient(world.app)
    steps = admin.get("/api/admin/signup/steps", headers=ADMIN).json()["steps"]
    assert [s["id"] for s in steps] == list(sw.STEP_IDS)
    for s in sw.STEPS:
        r = admin.get(f"/admin/signup/frame/{s.page}?step={s.id}", headers=ADMIN)
        assert r.status_code == 200, s.id
        assert r.headers["cache-control"] == "no-store"
        body = r.text
        assert "window.FAM_WALKTHROUGH = " in body
        # In front of everything else the page runs.
        assert body.index("window.FAM_WALKTHROUGH") < body.index("<body")
        assert f'"step": "{s.id}"' in body
    # A step on the wrong page, or no step, is not a page.
    assert admin.get("/admin/signup/frame/app?step=landing", headers=ADMIN).status_code == 404
    assert admin.get("/admin/signup/frame/other?step=landing", headers=ADMIN).status_code == 404
    assert admin.get("/admin/signup/frame/app", headers=ADMIN).status_code == 404


def test_the_preview_tiles_are_a_read(world):
    admin = TestClient(world.app)
    r = admin.get("/api/admin/signup/preview?interests=sports", headers=ADMIN)
    assert r.status_code == 200 and "topics" in r.json()


def test_listeners_pages_never_carry_the_walkthrough(world):
    guest = TestClient(world.app)
    for path in ("/", "/app", "/waitlist"):
        body = guest.get(path).text
        assert "FAM_WALKTHROUGH" not in body and "signup_frame" not in body, path
    assert "FAM_WALKTHROUGH" not in INDEX and "FAM_WALKTHROUGH" not in WAITLIST


def test_the_flag_is_safe_inside_a_script():
    body = sw.frame_html("app", "welcome", data={"x": "</script><b>"})
    flag = body[body.index("window.FAM_WALKTHROUGH"):]
    flag = flag[:flag.index("</script>")]
    assert "</script" not in flag and "<b>" not in flag


def test_every_write_is_answered_in_the_browser():
    # The script is inert without the flag...
    assert re.search(r"var W = window\.FAM_WALKTHROUGH;\s*if \(!W\) return;", SHIM)
    # ...and with it, every /api call goes to the pretend server: only a
    # non-/api request reaches `realFetch` unanswered, and the one /api
    # request let out is the admin-only preview read.
    assert "window.fetch = function" in SHIM
    outs = re.findall(r'realFetch\("([^"]+)', SHIM)
    assert outs == ["/api/admin/signup/preview?"]
    assert "navigator.sendBeacon = function" in SHIM
    assert "serviceWorker.register = function" in SHIM
    # Storage stays in memory, never the admin's own app's.
    assert 'defineProperty(window, "localStorage"' in SHIM
    assert 'defineProperty(window, "sessionStorage"' in SHIM


def test_the_app_functions_the_script_drives_still_exist():
    called = set(re.findall(
        r"\b(openAuth|submitAuthForm|openReset|sendResetCode|openPasswordFirst|"
        r"loadPrefChoices|openMyFamTab|"
        r"loadActivation|openActivation|forgetLocalPrefs|saveLocalPrefs)\(", SHIM))
    assert len(called) >= 10
    for name in called:
        assert re.search(r"\n  function " + name + r"\(", INDEX), name
    # The door's steps are driven through `Onboarding` (§735): each method
    # the script calls is one the module hands back.
    exported = re.search(r"return \{ boot: boot,(.*?)\};\n  \}\)\(\);", INDEX, re.S).group(1)
    for name in set(re.findall(r"Onboarding\.(\w+)\(", SHIM)):
        assert re.search(r"\b" + name + r":", exported), name
    for name in ("AUTH", "followPage", "introSelection", "chosenTopics",
                 "followOpen", "profileNow"):
        assert re.search(r"\n  var " + name + r"\b", INDEX), name
    assert re.search(r"\n  var Tour = ", INDEX)
    for el in ("authEmail", "authPassword", "resetEmail", "resetStep2", "authReset",
               "authError", "wsCard", "wsNote"):
        assert f'id="{el}"' in INDEX, el
    for el in ("ambOpen", "email", "grantedCard", "adminNote", "sampleCard", "sampleNote"):
        assert f'id="{el}"' in WAITLIST, el


def test_the_tracker_links_to_it():
    tracker = (ROOT / "admin_ui" / "tracker.html").read_text(encoding="utf-8")
    assert 'href="/admin/signup"' in tracker
