"""What one person opening the app costs the processor (§800).

On 12.7 one listener's launch held production's only processor for half a
minute: every college team became followable (§742, §768) and three
per-page scans grew sevenfold, and nothing measured what a launch cost
before it shipped. This opens the app as a realistic listener - every
league's catalogue held, a month of listening, a dozen follows - makes
every read the iPhone makes at launch (`ios/FAM/FAM/API.swift`,
`timedReads`) and measures the processor time each takes.

    python tools/launch_cost.py           # the table, cold and warm

`tests/test_launch_budget.py` holds a launch to `COLD_BUDGET_MS` and
`WARM_BUDGET_MS` in CI, so the next change that multiplies a page's work
fails there instead of on a phone.
"""
from __future__ import annotations

import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

#: The reads the iPhone makes when it opens (its `timedReads`, less the
#: health and client-status pings), as paths under /api/.
LAUNCH_READS = (
    "auth/me", "preferences", "myfam?minutes=1.5", "mixes", "mixes/fresh",
    "profile", "profile/stats", "circle", "friends", "friends/joined",
    "categories", "categories/episodes", "explore/live", "saved", "voices",
    "consent", "invite", "messages", "notifications", "topics", "live/now",
)

#: A whole launch, in milliseconds of processor, measured where CI runs.
#: Generous on purpose - CI machines are slower than a laptop and this is a
#: tripwire for a change that multiplies the work, not a benchmark. On 12.7,
#: before §798, the same listener's launch cost 12,900 ms cold and
#: 8,900 ms warm here; after, 380 and 200.
COLD_BUDGET_MS = 3000.0
WARM_BUDGET_MS = 1500.0

#: What a listener's month of listening reads like.
SUBJECTS = (
    "the Federal Reserve rate decision", "Taylor Swift's new album",
    "the Lakers game last night", "Nvidia earnings", "the Gaza ceasefire talks",
    "the Kansas City Chiefs playoff picture", "Bitcoin price swings",
    "the Supreme Court tariff case", "Duke basketball", "OpenAI's new model",
    "the Premier League title race", "the housing market in Boston",
    "climate talks in Brazil", "the Celtics trade rumours", "Apple's iPhone sales",
    "the Ohio State Buckeyes", "Ukraine peace negotiations", "the Oscars race",
    "SpaceX Starship launch", "the World Series", "inflation numbers",
)
FOLLOWS = ("Celtics", "Boston sports", "Gonzaga", "Arsenal", "technology",
           "Taylor Swift", "Kansas City Chiefs", "Duke Blue Devils", "markets",
           "politics", "Ohio State Buckeyes", "AI")


def hold_catalogues(rng: random.Random) -> None:
    """Every league's catalogue at production's size (982 college teams)."""
    import balldontlie_scores as bs

    words = ["North", "South", "East", "West", "State", "Tech", "Saint",
             "Valley", "Central", "Coastal", "Upper", "Mount"]
    mascots = ["Eagles", "Tigers", "Bears", "Wildcats", "Owls", "Rams",
               "Bulldogs", "Hawks", "Knights", "Spartans"]
    sizes = {"ncaab": 362, "ncaaf": 260, "ncaaw": 360, "nba": 30, "nfl": 32,
             "nhl": 32, "mlb": 30, "wnba": 13, "epl": 20}
    for league, n in sizes.items():
        teams = {}
        for i in range(n):
            mascot = rng.choice(mascots)
            teams[i] = {"id": i, "name": f"{mascot}{i}",
                        "full_name": f"{rng.choice(words)} {rng.choice(words)}{i} {mascot}"}
        bs.TEAMS[league] = (time.time(), teams)


def seed(client, appmod, rng: random.Random, listens: int = 400) -> str:
    """A signed-in listener with a month of listening and a dozen follows."""
    import topics as topics_mod

    client.post("/api/auth/signup", json={"email": f"launch{time.time_ns()}@fam.test",
                                          "password": "a-long-enough-password"})
    user = client.get("/api/auth/me").json().get("user_id", "")
    for topic in FOLLOWS:
        client.post("/api/follow", json={"topic": topic})
    now = time.time()
    for i in range(listens):
        text = f"{rng.choice(SUBJECTS)} {rng.choice(('explained', 'today', 'update', 'why it matters', ''))}".strip()
        at = now - rng.uniform(60, 30 * 86400)
        kind = rng.choice(("play", "play", "complete", "search"))
        appmod.EVENTS.record(topics_mod.Event(user, kind, f"t{i}", text, (), at))
        if kind != "search":
            appmod.EVENTS.mark_heard(user, text, at + 60)
    return user


def measure(client) -> dict:
    """`{read: processor ms}` for one launch, in order, plus `total`."""
    out: dict = {}
    for read in LAUNCH_READS:
        before = time.process_time()
        res = client.get(f"/api/{read}")
        out[read] = round((time.process_time() - before) * 1000.0, 1)
        if res.status_code >= 500:
            # Counted, not fatal: a test account is not on the waitlist, so
            # its invite read refuses. The time it took is still a cost.
            out.setdefault("failed", []).append(f"{read} {res.status_code}")
    out["total"] = round(sum(v for k, v in out.items() if k != "failed"), 1)
    return out


def main() -> int:
    import tempfile

    tmp = tempfile.mkdtemp(prefix="fam-launch-")
    os.environ.setdefault("FAM_HOME", tmp)
    for name in ("EVENTS_DB", "PREFS_DB", "ACCOUNTS_DB", "CATEGORIES_DB"):
        os.environ.setdefault(name, os.path.join(tmp, name.lower() + ".db"))
    from fastapi.testclient import TestClient

    import app as appmod

    appmod._rate_limit = lambda request: None  # noqa: SLF001
    rng = random.Random(7)
    hold_catalogues(rng)
    client = TestClient(appmod.app, raise_server_exceptions=False)
    seed(client, appmod, rng)
    cold, warm = measure(client), measure(client)
    print(f"{'read':28} {'cold ms':>9} {'warm ms':>9}")
    for read in LAUNCH_READS + ("total",):
        print(f"{read:28} {cold[read]:9.1f} {warm[read]:9.1f}")
    print(f"budget: cold {COLD_BUDGET_MS:.0f} ms, warm {WARM_BUDGET_MS:.0f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
