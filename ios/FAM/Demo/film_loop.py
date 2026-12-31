#!/usr/bin/env python3
"""The whole invitation on two iPhone simulators, filmed (§1018,
sealed-invitation-plan.md phase 4): send, receive, join, and the sender told.

One phone is the sender's: the app as it ships, talking to a zero-spend
server on this machine with the waitlist on. The other is the friend's:
Safari, opening the link. `LoopUITests.swift` does the tapping. The phones
take turns, one booted at a time, so neither slows the other's film.

    python film_loop.py <sender's udid> <friend's udid>   (from ios/FAM, after
    xcodebuild build-for-testing on loop.yml's project into build/)

Writes send.mov, join.mov and told.mov, and prints what the server recorded.
"""
import http.cookiejar
import json
import os
import pathlib
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from smoke_opus import server_said, start_server, store_variables  # noqa: E402

# The app is built to talk to this address (`loop.yml`).
PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
EMAIL, PASSWORD = "brady@fam.test", "correct horse battery"
SIMCTL = ["xcrun", "simctl"]


#: Half of all tokens hold a "-" or a "_", and the app once lost those (§1030):
#: every token this server makes holds both, so no run passes by luck.
TOKENS = """import secrets
_real = secrets.token_urlsafe
def token_urlsafe(nbytes=None):
    made = _real(nbytes)
    return made[:4] + "-" + made[5:8] + "_" + made[9:]
secrets.token_urlsafe = token_urlsafe
"""


def boot(device: str) -> None:
    subprocess.run([*SIMCTL, "boot", device], check=True)
    subprocess.run([*SIMCTL, "bootstatus", device], check=True, stdout=subprocess.DEVNULL)


def film(device: str, out: str) -> subprocess.Popen:
    """Recording, once it says so: it takes a while to begin, and a film
    waited on by the clock alone came out one frame long."""
    camera = subprocess.Popen([*SIMCTL, "io", device, "recordVideo", "--codec=h264", "--force", out],
                              stderr=subprocess.PIPE, text=True)
    for line in camera.stderr:
        print("camera:", line.strip(), flush=True)
        if "Recording started" in line:
            break
    return camera


def drive(device: str, test: str, out: str = "", **env) -> bool:
    camera = film(device, out) if out else None
    run = subprocess.run(
        ["xcodebuild", "test-without-building", "-project", "FAMDemo.xcodeproj", "-scheme", "InviteLoop",
         "-destination", f"id={device}", "-derivedDataPath", "build",
         f"-only-testing:InviteUITests/LoopUITests/{test}"],
        env=dict(os.environ, **{"TEST_RUNNER_" + k: v for k, v in env.items()}),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if camera:
        camera.send_signal(signal.SIGINT)
        camera.wait(timeout=60)
    print(f"{test}: {'passed' if run.returncode == 0 else 'FAILED'}", flush=True)
    if run.returncode:
        print("\n".join(run.stdout.splitlines()[-150:]), flush=True)
    return run.returncode == 0


def main(sender: str, friend: str) -> int:
    with tempfile.TemporaryDirectory() as home:
        env = dict(os.environ, FAM_ENV="staging", WAITLIST="1", READ_LIMIT_PER_WINDOW="0")
        stores = {var: os.path.join(home, name) for var, name in store_variables().items()}
        env.update(stores)
        pathlib.Path(home, "sitecustomize.py").write_text(TOKENS)
        env["PYTHONPATH"] = home
        server, log = start_server(env, PORT, home)
        web = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

        def post(path: str, body: dict) -> dict:
            ask = urllib.request.Request(BASE + path, json.dumps(body).encode(),
                                         {"Content-Type": "application/json", "Origin": BASE})
            return json.load(web.open(ask, timeout=20))

        def rows(table: str) -> list[dict]:
            for path in {p for p in stores.values() if os.path.exists(p)}:
                try:
                    found = sqlite3.connect(path).execute(f"SELECT * FROM {table}")
                except sqlite3.Error:
                    continue
                names = [c[0] for c in found.description]
                return [dict(zip(names, row)) for row in found]
            return []

        try:
            for _ in range(240):
                try:
                    urllib.request.urlopen(BASE + "/api/auth/me", timeout=2)
                    break
                except Exception:  # noqa: BLE001 - not up yet
                    time.sleep(0.5)
            post("/api/auth/signup", {"email": EMAIL, "password": PASSWORD, "accept_terms": True})
            post("/api/me", {"name": "Brady", "handle": "bradydemo"})

            boot(sender)
            ok = drive(sender, "testSignIn", EMAIL=EMAIL, PASSWORD=PASSWORD)
            ok = ok and drive(sender, "testSend", "send.mov")
            subprocess.run([*SIMCTL, "shutdown", sender])
            made = rows("named_invites")
            if not ok or not made:
                return 1
            boot(friend)
            ok = drive(friend, "testJoin", "join.mov", LINK=f"{BASE}/i/{made[0]['token']}", BASE=BASE)
            subprocess.run([*SIMCTL, "shutdown", friend])
            if not ok:
                server_said(server, log)
                return 1
            boot(sender)
            ok = drive(sender, "testTold", "told.mov")
            # The addresses are this run's own; the times are the point.
            start = made[0]["created_at"]
            for row in rows("named_invites") + rows("invite_visits"):
                print("SERVER", {k: round(v - start, 1) for k, v in row.items()
                                 if k.endswith("_at") and v})
            told = [step for step in ("share_opened_at", "seen_at") if not rows("named_invites")[0].get(step)]
            if told:
                print("the app never told the server:", ", ".join(told))
            return 0 if ok and not told else 1
        except BaseException:
            server_said(server, log)
            raise
        finally:
            server.terminate()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
