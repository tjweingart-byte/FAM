"""§724: the §701 rewrites of `/app` and `/` dropped `raw_path`, and uvicorn
0.55 reads it when it sends the response, so on a fresh install both pages
closed the connection with nothing sent (`KeyError: 'raw_path'`)."""
from __future__ import annotations

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as appmod  # noqa: E402


def _get(path: str) -> tuple[dict, int]:
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
             "method": "GET", "scheme": "http", "path": path,
             "raw_path": path.encode(), "root_path": "", "query_string": b"",
             "headers": [(b"host", b"testserver")], "client": ("127.0.0.1", 1),
             "server": ("testserver", 80)}
    status = {}

    async def run():
        done = asyncio.Event()
        asked = []

        async def receive():
            # As a real client: the request once, then nothing until the
            # response is over, then a disconnect. Answering the request on
            # every call never yields, and Starlette 1.10's disconnect
            # listener spun on it forever - this test hung CI for hours
            # (§729).
            if not asked:
                asked.append(1)
                return {"type": "http.request", "body": b"", "more_body": False}
            await done.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if message["type"] == "http.response.start":
                # What uvicorn 0.55 does as it sends: read raw_path.
                scope["raw_path"].decode("latin1")
                status["code"] = message["status"]
            if message["type"] == "http.response.body" and not message.get("more_body"):
                done.set()

        await asyncio.wait_for(appmod.app(scope, receive, send), timeout=30)

    asyncio.run(run())
    return scope, status.get("code", 0)


def test_the_app_and_the_bare_address_keep_a_raw_path():
    for asked in ("/app", "/"):
        scope, code = _get(asked)
        assert code and code < 500, (asked, code)
        assert scope["raw_path"] == scope["path"].encode(), (asked, scope["path"])


def test_rewrite_path_sets_both():
    scope = {"path": "/app", "raw_path": b"/app"}
    appmod._rewrite_path(scope, "/")
    assert scope == {"path": "/", "raw_path": b"/"}
