"""The invite page's record of each visit (beta-invite-onboarding-spec.md,
phase 1).

An invite link (`/invite/<code>`) opens a FAM page that names the inviter,
plays a sample, and claims a place in the waitlist line. A friend's invite
puts somebody in line; it never lets them in (the owner, 12.16) - that stays
an admin's grant or an ambassador code (`waitlist-gate`).

**One row per visit, not per code.** A code is one inviter's, sent to many
people, and the page is opened before any account exists, so the thing the
funnel counts is a visit: minted when the page's own script reports the
open (never when the HTML is served, which crawlers do - the same reason
`/s/` pages count their own opens, `share-link`), then stamped as it moves.
Each step is a timestamp, 0 until it happens; the furthest step is the
latest one set. The visit id lives in the page's `sessionStorage` and is
sent back with the claim and the install tap.

**Beside the accounts, not a new store.** The rows sit on the accounts
store's connection, as the waitlist's own tables do (`waitlist.py`): the
account the claim makes is in the same database, so nothing is joined
across stores and `storage-durability`'s enumerated data path needs no new
entry. Nothing here is shown to anybody but an admin.
"""
from __future__ import annotations

import re
import secrets
import time
from typing import Optional

#: The steps a visit records, in order (the spec's Measurement table).
STEPS = ("opened", "claimed", "install_tapped")

#: How long a visit id may be (the page sends it back).
VISIT_LENGTH = 22

_VISIT_RE = re.compile(r"^[A-Za-z0-9_-]{8,32}$")

#: Apps whose own browser opens a link tapped inside them. Sign in with
#: Apple is unreliable there (developers report it falling back to a typed
#: Apple login form), so the page asks for Safari first. Matched on the
#: user agent's own words; Gmail on iPhone opens Safari's own view, which
#: is Safari, and is not listed.
IN_APP_BROWSERS = (
    ("instagram", "Instagram"),
    ("fban", "Facebook"), ("fbav", "Facebook"), ("fb_iab", "Facebook"),
    ("messenger", "Messenger"),
    ("tiktok", "TikTok"), ("musical_ly", "TikTok"), ("bytedancewebview", "TikTok"),
    ("snapchat", "Snapchat"),
    ("linkedinapp", "LinkedIn"),
    ("twitter", "X"),
    ("line/", "LINE"),
    ("gsa/", "Google"),
)


def classify(user_agent: str) -> dict:
    """What opened the page: `device` (iphone, ipad, android, desktop) and
    `browser` (safari, chrome, firefox, edge, other, or the app whose own
    browser it is), plus `in_app` - that app's name, or "".

    A guess from the user agent, used for two things only: which panel the
    page shows (Safari first, a QR code, "iPhone only for now") and the
    `invite_opened` row's device and browser. Nothing is refused on it.
    """
    ua = (user_agent or "").lower()
    if "iphone" in ua or "ipod" in ua:
        device = "iphone"
    elif "ipad" in ua:
        device = "ipad"
    elif "android" in ua:
        device = "android"
    else:
        device = "desktop"
    in_app = ""
    for needle, name in IN_APP_BROWSERS:
        if needle in ua:
            in_app = name
            break
    if in_app:
        browser = in_app.lower()
    elif "edg/" in ua or "edgios" in ua:
        browser = "edge"
    elif "crios" in ua or ("chrome/" in ua and "chromium" not in ua):
        browser = "chrome"
    elif "fxios" in ua or "firefox/" in ua:
        browser = "firefox"
    elif "safari/" in ua:
        browser = "safari"
    else:
        browser = "other"
    return {"device": device, "browser": browser, "in_app": in_app}


def clean_visit(visit: str) -> str:
    """A visit id as the page sent it, or "" for anything that is not one."""
    visit = (visit or "").strip()
    return visit if _VISIT_RE.match(visit) else ""


class InviteVisits:
    """The `invite_visits` table. See the module docstring."""

    def __init__(self, accounts) -> None:
        self.accounts = accounts
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS invite_visits (
                       visit          TEXT PRIMARY KEY,
                       code           TEXT NOT NULL,
                       inviter        TEXT NOT NULL DEFAULT '',
                       user_id        TEXT NOT NULL DEFAULT '',
                       device         TEXT NOT NULL DEFAULT '',
                       browser        TEXT NOT NULL DEFAULT '',
                       opened_at      REAL NOT NULL DEFAULT 0,
                       claimed_at     REAL NOT NULL DEFAULT 0,
                       install_tapped_at REAL NOT NULL DEFAULT 0
                   )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS invite_visits_code"
                         " ON invite_visits(code)")
            conn.execute("CREATE INDEX IF NOT EXISTS invite_visits_user"
                         " ON invite_visits(user_id)")

    def _conn(self):
        return self.accounts._conn()

    def opened(self, code: str, inviter: str, device: str = "",
               browser: str = "", at: float = 0.0) -> str:
        """Record an open and return its new visit id."""
        visit = secrets.token_urlsafe(16)[:VISIT_LENGTH]
        self._conn().execute(
            "INSERT INTO invite_visits (visit, code, inviter, device, browser,"
            " opened_at) VALUES (?, ?, ?, ?, ?, ?)",
            (visit, code, inviter, device[:16], browser[:24], at or time.time()))
        return visit

    def claimed(self, visit: str, user_id: str, at: float = 0.0) -> bool:
        """Stamp the claim once, with the account it made or signed in.
        Returns whether a row was stamped."""
        visit = clean_visit(visit)
        if not visit or not user_id:
            return False
        cur = self._conn().execute(
            "UPDATE invite_visits SET user_id = ?, claimed_at = ?"
            " WHERE visit = ? AND claimed_at = 0",
            (user_id, at or time.time(), visit))
        return bool(getattr(cur, "rowcount", 0))

    def install_tapped(self, visit: str, at: float = 0.0) -> bool:
        """Stamp the first tap on the install button."""
        visit = clean_visit(visit)
        if not visit:
            return False
        cur = self._conn().execute(
            "UPDATE invite_visits SET install_tapped_at = ?"
            " WHERE visit = ? AND install_tapped_at = 0",
            (at or time.time(), visit))
        return bool(getattr(cur, "rowcount", 0))

    def get(self, visit: str) -> Optional[dict]:
        visit = clean_visit(visit)
        if not visit:
            return None
        row = self._conn().execute(
            "SELECT visit, code, inviter, user_id, device, browser, opened_at,"
            " claimed_at, install_tapped_at FROM invite_visits WHERE visit = ?",
            (visit,)).fetchone()
        if row is None:
            return None
        keys = ("visit", "code", "inviter", "user_id", "device", "browser",
                "opened_at", "claimed_at", "install_tapped_at")
        out = dict(zip(keys, row))
        out["furthest"] = furthest(out)
        return out

    def forget(self, user_id: str) -> int:
        """Account deletion: the visits it claimed lose the account, and the
        visits to its own invite lose it as the inviter. The counts stay."""
        n = self._conn().execute(
            "UPDATE invite_visits SET user_id = '' WHERE user_id = ?",
            (user_id,)).rowcount
        self._conn().execute(
            "UPDATE invite_visits SET inviter = '' WHERE inviter = ?", (user_id,))
        return int(n or 0)

    def counts(self) -> dict:
        """How many visits reached each step - the funnel's top, for /admin
        and the spec's baseline."""
        row = self._conn().execute(
            "SELECT COUNT(*), SUM(CASE WHEN claimed_at > 0 THEN 1 ELSE 0 END),"
            " SUM(CASE WHEN install_tapped_at > 0 THEN 1 ELSE 0 END)"
            " FROM invite_visits").fetchone()
        return {"opened": int(row[0] or 0), "claimed": int(row[1] or 0),
                "install_tapped": int(row[2] or 0)}


def furthest(row: dict) -> str:
    """The latest step a visit reached."""
    best = ""
    for step in STEPS:
        if float(row.get(f"{step}_at") or 0) > 0:
            best = step
    return best
