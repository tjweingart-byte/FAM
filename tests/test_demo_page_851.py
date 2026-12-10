"""The table demo runs at /demo, on its own cookie (PROBLEMS.md §851).

The owner, 12.10, looking at `/app` showing the demo after starting one on
their laptop: "familiarize.net/app should be the full web version of the
app" and "make this page familiarize.net/demo". Starting a demo used to
replace the browser's own session; now the demo's session is a second
cookie, read only for the demo's page.
"""
from __future__ import annotations

import os
import pathlib
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import accounts as accounts_mod
from tests.test_table_demo_847 import ADMIN, TOPICS, WEB
from tests.test_waitlist import world  # noqa: F401 (fixture)

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEMO = {**WEB, "X-FAM-Demo": "1"}
MAIN, SIDE = accounts_mod.COOKIE_NAME, accounts_mod.DEMO_COOKIE_NAME


def _begin(world, client=None):
    client = client or TestClient(world.app)
    mine = client.get("/api/auth/me", headers=WEB).json()["user_id"]
    r = client.post("/api/admin/demo/start", json={"topics": TOPICS, "pin": "4321"},
                    headers=ADMIN)
    assert r.status_code == 200, r.text
    return client, mine, r


def test_starting_a_demo_leaves_the_browsers_own_session(world):
    client, mine, r = _begin(world)
    assert r.json()["app_url"] == "/demo"
    set_cookies = r.headers.get_list("set-cookie")
    assert any(c.startswith(SIDE + "=") for c in set_cookies)
    assert not any(c.startswith(MAIN + "=") for c in set_cookies)
    # `/app`'s requests are still this browser's own listener...
    me = client.get("/api/auth/me", headers=WEB).json()
    assert me["user_id"] == mine and not me.get("demo")
    # ...and the demo page's are the demo's.
    demo = client.get("/api/auth/me", headers=DEMO).json()
    assert demo["demo"] and demo["user_id"] != mine


def test_the_two_pages_each_serve_the_app_for_their_own_session(world):
    client, _mine, _r = _begin(world)
    page = client.get("/demo", follow_redirects=False)
    assert page.status_code == 200 and "table-demo" in page.text
    # `/app` is never sent to the demo because the browser also holds one.
    app = client.get("/app", follow_redirects=False)
    assert app.status_code != 303 or app.headers["location"] != "/demo"


def test_demo_without_a_demo_goes_where_one_is_started(world):
    nobody = TestClient(world.app)
    r = nobody.get("/demo", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin/demo"
    # And asking as the demo page mints nobody a session to overwrite with.
    r = nobody.get("/api/auth/me", headers=DEMO)
    assert not any(c.startswith(MAIN + "=") for c in r.headers.get_list("set-cookie"))


def test_what_the_browser_asks_for_the_page_is_the_demos_too(world):
    """Audio and beacons carry no script's header; the referrer names the
    page. Another site's referrer names nothing."""
    client, mine, _r = _begin(world)
    ours = client.get("/api/auth/me", headers={**WEB, "Referer": "http://testserver/demo"})
    assert ours.json().get("demo")
    theirs = client.get("/api/auth/me",
                        headers={**WEB, "Referer": "http://elsewhere.example/demo"})
    assert theirs.json()["user_id"] == mine
    deeper = client.get("/api/auth/me", headers={**WEB, "Referer": "http://testserver/demography"})
    assert deeper.json()["user_id"] == mine


def test_exit_ends_the_demo_and_keeps_the_browsers_own_sign_in(world):
    client, mine, _r = _begin(world)
    r = client.post("/api/demo/exit", json={"pin": "4321"}, headers=DEMO)
    assert r.status_code == 200 and r.json()["next"] == "/admin/demo"
    set_cookies = r.headers.get_list("set-cookie")
    assert any(c.startswith(SIDE + "=") for c in set_cookies)
    assert not any(c.startswith(MAIN + "=") for c in set_cookies)
    assert world.ACCOUNTS.demo_ids() == frozenset()
    assert client.get("/api/auth/me", headers=WEB).json()["user_id"] == mine


def test_the_next_demo_from_the_admin_page_erases_the_one_held(world):
    client, _mine, _r = _begin(world)
    first = client.get("/api/auth/me", headers=DEMO).json()["user_id"]
    _begin(world, client)  # from `/admin/demo`: no demo header, only the cookie
    second = client.get("/api/auth/me", headers=DEMO).json()["user_id"]
    assert second != first and world.ACCOUNTS.demo_ids() == world.ACCOUNTS.demo_family(second)


def test_a_demo_left_on_the_browsers_own_cookie_is_moved_off_it(world):
    """A demo started before §851 sits in the main cookie: `/app` hands it
    to the demo's cookie and frees the browser's own."""
    token, user = world.ACCOUNTS.new_demo()
    world.ACCOUNTS.set_demo_secrets(user, "4321")
    old = TestClient(world.app)
    old.cookies.set(MAIN, token)
    r = old.get("/app", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/demo"
    set_cookies = r.headers.get_list("set-cookie")
    assert any(c.startswith(f"{SIDE}={token}") for c in set_cookies)
    assert any(c.startswith(MAIN + "=") and "Max-Age=0" in c for c in set_cookies)


def test_the_clients_send_the_demo_to_its_page():
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert 'headers.set("X-FAM-Demo", "1")' in page
    admin = (ROOT / "admin_ui" / "demo.html").read_text(encoding="utf-8")
    assert 'location.assign(d.app_url || "/demo")' in admin
    assert 'location.replace("/demo")' in (ROOT / "app.py").read_text(encoding="utf-8")
