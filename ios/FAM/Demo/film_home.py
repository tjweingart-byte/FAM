#!/usr/bin/env python3
"""dailyFAM on an iPhone simulator, photographed (§1048,
docs/dailyfam-landing-plan.md phase 5): the app as it ships against a
zero-spend server on this machine holding one listener with four playlists,
followed categories and friends. `HomeUITests.swift` does the tapping.

    python film_home.py <udid>       (from ios/FAM, after xcodebuild
                                      build-for-testing on home.yml's project)
    python film_home.py --serve      the same server alone, to put the web
                                      page beside it

Writes shots/*.png and home.mov.
"""
import http.cookiejar
import json
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from smoke_opus import server_said, start_server, store_variables  # noqa: E402

# The app is built to talk to this address (`home.yml`).
PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
EMAIL, PASSWORD = "home@fam.test", "correct horse battery"
SIMCTL = ["xcrun", "simctl"]
FRIENDS = [("Ana Ruiz", "anademo"), ("Ben Cole", "bendemo"), ("Christopher Day", "christodemo")]
PLAYLISTS = ["Leg day", "Morning commute", "Markets open", "Sunday reset", "Tech at lunch"]


def browser():
    web = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def ask(path: str, body: dict | None = None) -> dict:
        sent = urllib.request.Request(BASE + path, json.dumps(body).encode() if body is not None else None,
                                      {"Content-Type": "application/json", "Origin": BASE})
        return json.load(web.open(sent, timeout=30))

    return ask


def signed_in():
    ask = browser()
    ask("/api/auth/login", {"email": EMAIL, "password": PASSWORD})
    return ask


def person(email: str, name: str, handle: str):
    ask = browser()
    ask("/api/auth/signup", {"email": email, "password": PASSWORD, "accept_terms": True})
    ask("/api/me", {"name": name, "handle": handle})
    # Past the first run: nothing left to ask when the app signs in.
    ask("/api/activation", {"birth_date": "1990-01-01", "city": "Exton, PA"})
    ask("/api/preferences", {"intro_done": True, "tour_done": True})
    return ask


def seed() -> None:
    me = person(EMAIL, "Jordan Lee", "jordandemo")
    for i, name in enumerate(PLAYLISTS):
        made = me("/api/mixes", {"name": name, "topic_ids": []})
        if i < 4:
            me(f"/api/mixes/{made['id']}/open", {"played": True})
    # A name three teams have, for Settings to ask about (§1052).
    me("/api/preferences", {"topics": ["Giants"]})
    assert me("/api/preferences")["topics_unclear"], "the server asks nothing about Giants"
    known = {c["id"] for c in me("/api/categories")["all"]}
    me("/api/categories/mine", {"categories": [c for c in ("nfl", "ai", "money") if c in known or c == "money"]})
    for name, handle in FRIENDS:
        friend = person(handle + "@fam.test", name, handle)
        friend("/api/friends/follow", {"handle": "jordandemo"})
        me("/api/friends/follow", {"handle": handle})
        if handle != "christodemo":
            friend("/api/vibe", {"query": "Why airline seats keep shrinking", "title": "The Shrinking Seat",
                                 "minutes": 2})
    # Their "accepted your friend request" banners, already seen.
    for friend in me("/api/friends")["following"]:
        me("/api/friends/announced", {"user_id": friend["user_id"]})


def drive(device: str, test: str, **env) -> bool:
    run = subprocess.run(
        ["xcodebuild", "test-without-building", "-project", "FAMDemo.xcodeproj", "-scheme", "Home",
         "-destination", f"id={device}", "-derivedDataPath", "build",
         f"-only-testing:HomeUITests/HomeUITests/{test}"],
        env=dict(os.environ, **{"TEST_RUNNER_" + k: v for k, v in env.items()}),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    print(f"{test} {env.get('NAME', '')}: {'passed' if run.returncode == 0 else 'FAILED'}", flush=True)
    for line in run.stdout.splitlines():
        if line.startswith("FRAME"):
            print(line)
    if run.returncode:
        print("\n".join(run.stdout.splitlines()[-150:]), flush=True)
    return run.returncode == 0


def flew(device: str, times: int) -> bool:
    """Whether the face travelled there and back each time (§1053). The
    profile opens with or without it, so the walk alone passed on a build
    where it never moved."""
    log = subprocess.run(
        [*SIMCTL, "spawn", device, "log", "show", "--last", "10m", "--style", "compact",
         "--predicate", 'subsystem == "net.familiarize.fam" AND category == "face"'],
        stdout=subprocess.PIPE, text=True).stdout
    said = [line.split("face flight: ", 1)[1] for line in log.splitlines() if "face flight: " in line]
    print("\n".join("FLIGHT " + line for line in said), flush=True)
    there, back = said.count("landed on the profile"), said.count("landed at home")
    print(f"the face travelled there {there} and back {back} of {times} times", flush=True)
    return there == back == times


def film(device: str) -> bool:
    shots = pathlib.Path("shots").resolve()
    shots.mkdir(exist_ok=True)
    subprocess.run([*SIMCTL, "boot", device], check=True)
    subprocess.run([*SIMCTL, "bootstatus", device], check=True, stdout=subprocess.DEVNULL)
    subprocess.run([*SIMCTL, "status_bar", device, "override", "--time", "9:41"], check=False)
    ok = drive(device, "testSignIn", EMAIL=EMAIL, PASSWORD=PASSWORD)
    for service in ("microphone", "speech-recognition"):
        subprocess.run([*SIMCTL, "privacy", device, "grant", service, "net.familiarize.fam"], check=False)
    if not ok:
        return False
    camera = subprocess.Popen([*SIMCTL, "io", device, "recordVideo", "--codec=h264", "--force", "home.mov"],
                              stderr=subprocess.PIPE, text=True)
    for line in camera.stderr:
        if "Recording started" in line:
            break
    face = drive(device, "testFace", OUT=str(shots)) and flew(device, 3)
    ok = drive(device, "testWalk", OUT=str(shots)) and face
    camera.send_signal(signal.SIGINT)
    camera.wait(timeout=60)
    ok = drive(device, "testWhichGiants", OUT=str(shots)) and ok
    now = signed_in()("/api/preferences")
    said = [t["label"] for t in now["topics_chosen"]]
    print("follows after the question:", said, "still to ask:", now["topics_unclear"], flush=True)
    ok = said == ["New York Giants"] and not now["topics_unclear"] and ok
    ok = drive(device, "testLook", OUT=str(shots), NAME="dark", THEME="dark") and ok
    subprocess.run([*SIMCTL, "ui", device, "content_size", "accessibility-medium"], check=True)
    return drive(device, "testLook", OUT=str(shots), NAME="large", THEME="light") and ok


def main(device: str) -> int:
    with tempfile.TemporaryDirectory() as home:
        env = dict(os.environ, FAM_ENV="staging", WAITLIST="0", READ_LIMIT_PER_WINDOW="0",
                   RATE_LIMIT_BURST="100")
        env.update({var: os.path.join(home, name) for var, name in store_variables().items()})
        server, log = start_server(env, PORT, home)
        try:
            for _ in range(240):
                try:
                    urllib.request.urlopen(BASE + "/api/auth/me", timeout=2)
                    break
                except Exception:  # noqa: BLE001 - not up yet
                    time.sleep(0.5)
            seed()
            if device == "--serve":
                print("ready", flush=True)
                server.wait()
                return 0
            ok = film(device)
            if not ok:
                server_said(server, log)
            return 0 if ok else 1
        except BaseException:
            server_said(server, log)
            raise
        finally:
            server.terminate()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
