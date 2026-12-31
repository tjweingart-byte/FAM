#!/usr/bin/env python3
"""The invite page opening in Safari, on a booted iPhone simulator, filmed
(§1010). The page's own checks run in Chromium (`tools/smoke_invite.py`);
this is the engine an iPhone has. A zero-spend server with the waitlist on,
an invite made for "TJ", Safari opened on it, and the server asked what the
page reported: opened, finished, moved on.

    python film_page.py <simulator udid> <film.mov>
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
from smoke_opus import free_port, server_said, start_server, store_variables  # noqa: E402


def main(device: str, film: str) -> int:
    simctl = ["xcrun", "simctl"]
    with tempfile.TemporaryDirectory() as home:
        env = dict(os.environ, FAM_ENV="staging", WAITLIST="1", READ_LIMIT_PER_WINDOW="0")
        stores = {var: os.path.join(home, name) for var, name in store_variables().items()}
        env.update(stores)
        port = free_port()
        server, log = start_server(env, port, home)
        base = f"http://127.0.0.1:{port}"
        web = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

        def post(path: str, body: dict) -> dict:
            ask = urllib.request.Request(base + path, json.dumps(body).encode(),
                                         {"Content-Type": "application/json", "Origin": base})
            return json.load(web.open(ask, timeout=20))

        try:
            for _ in range(240):
                try:
                    urllib.request.urlopen(base + "/api/auth/me", timeout=2)
                    break
                except Exception:  # noqa: BLE001 - not up yet
                    time.sleep(0.5)
            post("/api/auth/signup", {"email": "brady@fam.test", "password": "correct horse battery",
                                      "accept_terms": True})
            post("/api/me", {"name": "Brady", "handle": "bradydemo"})
            link = base + "/i/" + post("/api/invite/named", {"first_name": "TJ"})["token"]
            # Safari first, on a page of ours, so the invite opens in front.
            subprocess.run([*simctl, "openurl", device, base + "/privacy"], check=True)
            time.sleep(12)
            camera = subprocess.Popen([*simctl, "io", device, "recordVideo", "--codec=h264", "--force", film])
            time.sleep(3)
            subprocess.run([*simctl, "openurl", device, link], check=True)
            time.sleep(9)
            camera.send_signal(signal.SIGINT)
            camera.wait(timeout=30)
            for path in {p for p in stores.values() if os.path.exists(p)}:
                try:
                    rows = sqlite3.connect(path).execute("SELECT * FROM invite_visits")
                except sqlite3.Error:
                    continue
                names = [c[0] for c in rows.description]
                visits = [dict(zip(names, row)) for row in rows]
                start = min((v["opened_at"] for v in visits), default=0)
                print("VISITS", [{k: (round(v - start, 2) if k.endswith("_at") and v else v)
                                  for k, v in visit.items()} for visit in visits])
                return 0 if visits and visits[0].get("forwarded_at") else 1
            return 1
        except BaseException:
            server_said(server, log)
            raise
        finally:
            server.terminate()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
