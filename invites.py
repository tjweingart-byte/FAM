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
import sqlite3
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

    def recent(self, limit: int = 500) -> list[dict]:
        """The newest visits, each with its furthest step: the waitlist
        admin's rows for invites nobody has claimed yet (phase 3)."""
        keys = ("visit", "code", "inviter", "user_id", "device", "browser",
                "opened_at", "claimed_at", "install_tapped_at")
        rows = self._conn().execute(
            f"SELECT {', '.join(keys)} FROM invite_visits"
            " ORDER BY opened_at DESC LIMIT ?", (int(limit),)).fetchall()
        out = []
        for row in rows:
            item = dict(zip(keys, row))
            item["furthest"] = furthest(item)
            out.append(item)
        return out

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


# ---------------------------------------------------------------------------
# The first run in the app (beta-invite-onboarding-spec.md, phase 2)
# ---------------------------------------------------------------------------

#: The app's steps the funnel records per account, in order: the account
#: first seen signed in inside the iPhone app (`app_first_open`), its first
#: play starting (`first_listen_started`), and its first episode heard to
#: the end - 85%, FAM's meaning of finished (`op-friend-profile`) - as
#: `first_listen_completed`.
FIRST_RUN_STEPS = ("opened", "profile_saved", "topics_saved",
                   "listen_started", "listen_completed")
#: The two inside the app (signup-streamlining-spec.md phase 6, §963),
#: stamped from when this deployment began keeping them (`steps_since`).
INSIDE_STEPS = ("profile_saved", "topics_saved")


class FirstRun:
    """The `first_run` table: one row per account, one timestamp per step,
    each set once and never moved.

    **Per account, not per visit.** The headline measure is let-in accounts
    reaching a first listen, and most beta testers were let in by an admin
    without ever opening an invite page, so these cannot live on
    `invite_visits`. Kept out of `events` on purpose: those rows are taste
    signals the ranker reads (phase 0's measurement proposal). A timestamp
    names no episode, so nothing here shows anybody what was heard; only
    /admin reads it. Beside the accounts, as `InviteVisits` is.
    """

    def __init__(self, accounts) -> None:
        self.accounts = accounts
        #: Accounts already known to be stamped for a step, so the app's
        #: every `/api/auth/me` costs no write once its row is set.
        self._known: set = set()
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS first_run (
                       user_id              TEXT PRIMARY KEY,
                       opened_at            REAL NOT NULL DEFAULT 0,
                       listen_started_at    REAL NOT NULL DEFAULT 0,
                       listen_completed_at  REAL NOT NULL DEFAULT 0
                   )"""
            )
            # When this deployment began stamping (`since`), written once.
            conn.execute("CREATE TABLE IF NOT EXISTS first_run_meta ("
                         " name TEXT PRIMARY KEY, value REAL NOT NULL)")
            # Phase 6 (§963): "Who are you?" saved and the topics saved,
            # where inside the app people stop between first open and first
            # listen. Added after the table shipped, so a file is widened.
            for step in INSIDE_STEPS:
                try:
                    conn.execute(f"ALTER TABLE first_run ADD COLUMN {step}_at"
                                 " REAL NOT NULL DEFAULT 0")
                except sqlite3.OperationalError:
                    pass  # already there
        self._mark_since()
        # When these two began, written once: accounts let in before it may
        # have saved both with nothing stamped, so theirs are unknown.
        self._conn().execute(
            "INSERT INTO first_run_meta (name, value) VALUES ('steps_since', ?)"
            " ON CONFLICT(name) DO NOTHING", (time.time(),))

    def _mark_since(self) -> None:
        """Write `since` once: the earliest stamp already on record (a
        deployment that began stamping before this was added), else now."""
        conn = self._conn()
        if conn.execute("SELECT 1 FROM first_run_meta WHERE name = 'since'").fetchone():
            return
        row = conn.execute(
            "SELECT MIN(t) FROM (SELECT MIN(NULLIF(opened_at, 0)) AS t FROM first_run"
            " UNION ALL SELECT MIN(NULLIF(listen_started_at, 0)) FROM first_run"
            " UNION ALL SELECT MIN(NULLIF(listen_completed_at, 0)) FROM first_run) s"
        ).fetchone()
        at = float(row[0]) if row and row[0] else time.time()
        conn.execute("INSERT INTO first_run_meta (name, value) VALUES ('since', ?)"
                     " ON CONFLICT(name) DO NOTHING", (at,))

    def _conn(self):
        return self.accounts._conn()

    def stamp(self, user_id: str, step: str, at: float = 0.0) -> bool:
        """Set `step`'s time for this account if it is not set yet. Returns
        whether this call set it."""
        if step not in FIRST_RUN_STEPS or not user_id:
            return False
        if (user_id, step) in self._known:
            return False
        column = f"{step}_at"
        conn = self._conn()
        conn.execute("INSERT INTO first_run (user_id) VALUES (?)"
                     " ON CONFLICT(user_id) DO NOTHING", (user_id,))
        cur = conn.execute(
            f"UPDATE first_run SET {column} = ? WHERE user_id = ?"
            f" AND {column} = 0", (at or time.time(), user_id))
        self._known.add((user_id, step))
        return bool(getattr(cur, "rowcount", 0))

    def get(self, user_id: str) -> Optional[dict]:
        row = self._conn().execute(
            "SELECT " + ", ".join(f"{s}_at" for s in FIRST_RUN_STEPS)
            + " FROM first_run WHERE user_id = ?", (user_id,)).fetchone()
        if row is None:
            return None
        return dict(zip((f"{s}_at" for s in FIRST_RUN_STEPS), row))

    def forget(self, user_id: str) -> int:
        """Account deletion: the row goes with the account."""
        self._known = {k for k in self._known if k[0] != user_id}
        return int(self._conn().execute(
            "DELETE FROM first_run WHERE user_id = ?", (user_id,)).rowcount or 0)

    def since(self) -> float:
        """When this deployment began stamping first runs. Accounts let in
        before it have no row however far they got, so the headline counts
        only those let in after it, and the admin's baseline reads the older
        ones from `events`."""
        row = self._conn().execute(
            "SELECT value FROM first_run_meta WHERE name = 'since'").fetchone()
        return float(row[0]) if row else time.time()

    def steps_since(self) -> float:
        """When this deployment began stamping the two steps inside the app
        (`INSIDE_STEPS`, §963)."""
        row = self._conn().execute(
            "SELECT value FROM first_run_meta WHERE name = 'steps_since'").fetchone()
        return float(row[0]) if row else time.time()

    #: A release the admin marked (§963): the funnel's before and after.
    MARK_PREFIX = "release:"

    @staticmethod
    def _label(label) -> str:
        return " ".join(str(label or "").split())[:60]

    def mark_release(self, label: str, at: float) -> str:
        """Mark when a release reached people (a TestFlight build, a web
        deploy), so the funnel compares the accounts let in before and after
        it. The same label again moves its date."""
        label = self._label(label)
        if not label:
            raise ValueError("Name the release.")
        self._conn().execute(
            "INSERT INTO first_run_meta (name, value) VALUES (?, ?)"
            " ON CONFLICT(name) DO UPDATE SET value = excluded.value",
            (self.MARK_PREFIX + label, float(at)))
        return label

    def unmark_release(self, label: str) -> int:
        return int(self._conn().execute(
            "DELETE FROM first_run_meta WHERE name = ?",
            (self.MARK_PREFIX + self._label(label),)).rowcount or 0)

    def releases(self) -> list[dict]:
        """The marked releases, oldest first."""
        rows = self._conn().execute(
            "SELECT name, value FROM first_run_meta WHERE name LIKE ?"
            " ORDER BY value", (self.MARK_PREFIX + "%",)).fetchall()
        return [{"label": n[len(self.MARK_PREFIX):], "at": float(v)} for n, v in rows]

    def unopened_let_in(self, now: float, after: float, within: float,
                        told: str, reminded: str) -> list[str]:
        """Accounts let in between `within` and `after` seconds ago whose
        let-in email went (an outbox row of action `told`, finished with no
        error - never one still failing or refused), have not been
        reminded (`reminded`), and have neither opened the iPhone app nor
        started a listen anywhere. The reminder's candidates (phase 3); the
        caller still screens out the suspended, the demo accounts and anybody
        seen since they were let in."""
        rows = self._conn().execute(
            "SELECT a.user_id FROM accounts a"
            " LEFT JOIN first_run f ON f.user_id = a.user_id"
            " WHERE a.status = 'active' AND a.email != ''"
            " AND a.access_granted_at > 0"
            " AND a.access_granted_at <= ? AND a.access_granted_at >= ?"
            " AND COALESCE(f.opened_at, 0) = 0"
            " AND COALESCE(f.listen_started_at, 0) = 0"
            " AND EXISTS (SELECT 1 FROM waitlist_outbox o"
            "   WHERE o.user_id = a.user_id AND o.action = ?"
            "   AND o.done_at > 0 AND o.last_error = '')"
            " AND NOT EXISTS (SELECT 1 FROM waitlist_outbox o"
            "   WHERE o.user_id = a.user_id AND o.action = ?)"
            " ORDER BY a.access_granted_at",
            (now - after, now - within, told, reminded)).fetchall()
        return [r[0] for r in rows]

    def standing(self, user_id: str) -> Optional[dict]:
        """What the reminder asks of one account just before it is sent:
        its status, when it was let in and last signed in, and its first
        run's stamps. None when the account is gone."""
        row = self._conn().execute(
            "SELECT a.status, a.access_granted_at, a.last_login,"
            " COALESCE(f.opened_at, 0), COALESCE(f.listen_started_at, 0)"
            " FROM accounts a LEFT JOIN first_run f ON f.user_id = a.user_id"
            " WHERE a.user_id = ?", (user_id,)).fetchone()
        if row is None:
            return None
        return {"status": row[0], "let_in_at": float(row[1] or 0),
                "last_login": float(row[2] or 0), "opened_at": float(row[3] or 0),
                "listen_started_at": float(row[4] or 0)}

    def let_in(self, limit: int = 0) -> list[dict]:
        """Every account let in, newest first, with its first run's stamps
        (0 where none): the waitlist admin's funnel rows (phase 3)."""
        sql = ("SELECT a.user_id, a.email, a.display_name, a.access_granted_at,"
               " a.referred_by, "
               + ", ".join(f"COALESCE(f.{s}_at, 0)" for s in FIRST_RUN_STEPS)
               + " FROM accounts a LEFT JOIN first_run f ON f.user_id = a.user_id"
               " WHERE a.access_granted_at > 0 ORDER BY a.access_granted_at DESC")
        if limit:
            sql += f" LIMIT {int(limit)}"
        keys = ("user_id", "email", "name", "let_in_at", "inviter",
                *(f"{s}_at" for s in FIRST_RUN_STEPS))
        return [dict(zip(keys, r)) for r in self._conn().execute(sql).fetchall()]

    def counts(self) -> dict:
        """How many accounts reached each step."""
        row = self._conn().execute(
            "SELECT " + ", ".join(f"SUM(CASE WHEN {s}_at > 0 THEN 1 ELSE 0 END)"
                                  for s in FIRST_RUN_STEPS)
            + " FROM first_run").fetchone()
        return {step: int(row[i] or 0) for i, step in enumerate(FIRST_RUN_STEPS)}
