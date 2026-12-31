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
import unicodedata
from typing import Optional

import content_filter

#: The steps a visit records, in order (the spec's Measurement table).
STEPS = ("opened", "claimed", "install_tapped")

#: How long a visit id may be (the page sends it back).
VISIT_LENGTH = 22

#: What the sealed invitation's page adds to a visit (§1008): the card
#: finished arriving, the filling button moved the person on (to the App
#: Store, or to the claim step on the same page while the waitlist runs),
#: and the plain button was tapped instead. Beside `STEPS`, not in it: they
#: say how somebody moved through the page, never how far their invite got.
PAGE_STEPS = ("finished", "forwarded", "fallback")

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
            # The named invite it opened, and the page's own steps (§1008).
            # Added after the table shipped, so a file is widened.
            for column in ("token TEXT NOT NULL DEFAULT ''",
                           *(f"{step}_at REAL NOT NULL DEFAULT 0" for step in PAGE_STEPS)):
                try:
                    conn.execute(f"ALTER TABLE invite_visits ADD COLUMN {column}")
                except sqlite3.OperationalError:
                    pass  # already there
            conn.execute("CREATE INDEX IF NOT EXISTS invite_visits_code"
                         " ON invite_visits(code)")
            conn.execute("CREATE INDEX IF NOT EXISTS invite_visits_user"
                         " ON invite_visits(user_id)")
        #: The invites made for one person, by name (§1008).
        self.named = NamedInvites(accounts)
        # When this deployment's page began opening its envelope (§1019),
        # written once: the measures compare the visits before it and after.
        # In `FirstRun`'s table of such dates, whichever is made first.
        with self._conn() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS first_run_meta ("
                         " name TEXT PRIMARY KEY, value REAL NOT NULL)")
            conn.execute("INSERT INTO first_run_meta (name, value)"
                         " VALUES ('opening_since', ?) ON CONFLICT(name) DO NOTHING",
                         (time.time(),))

    def _conn(self):
        return self.accounts._conn()

    def opened(self, code: str, inviter: str, device: str = "",
               browser: str = "", at: float = 0.0, token: str = "") -> str:
        """Record an open and return its new visit id. `token` is the named
        invite it opened, which is stamped opened too."""
        visit = secrets.token_urlsafe(16)[:VISIT_LENGTH]
        at = at or time.time()
        token = clean_token(token)
        self._conn().execute(
            "INSERT INTO invite_visits (visit, code, inviter, device, browser,"
            " opened_at, token) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (visit, code, inviter, device[:16], browser[:24], at, token))
        self.named.stamp(token, "opened", at)
        return visit

    def page_step(self, visit: str, step: str, at: float = 0.0) -> bool:
        """Stamp one of the page's own steps (`PAGE_STEPS`), once. Moving on
        by either road marks the named invite forwarded."""
        visit = clean_visit(visit)
        if not visit or step not in PAGE_STEPS:
            return False
        at = at or time.time()
        cur = self._conn().execute(
            f"UPDATE invite_visits SET {step}_at = ?"
            f" WHERE visit = ? AND {step}_at = 0", (at, visit))
        if not getattr(cur, "rowcount", 0):
            return False
        if step in ("forwarded", "fallback"):
            self.named.stamp(self._token_of(visit), "forwarded", at)
        return True

    def _token_of(self, visit: str) -> str:
        row = self._conn().execute(
            "SELECT token FROM invite_visits WHERE visit = ?", (visit,)).fetchone()
        return (row[0] or "") if row else ""

    def claimed(self, visit: str, user_id: str, at: float = 0.0,
                joined: bool = True) -> bool:
        """Stamp the claim once, with the account it made or signed in.
        Only a new account (`joined`) uses a named invite. Returns whether a
        row was stamped."""
        visit = clean_visit(visit)
        if not visit or not user_id:
            return False
        cur = self._conn().execute(
            "UPDATE invite_visits SET user_id = ?, claimed_at = ?"
            " WHERE visit = ? AND claimed_at = 0",
            (user_id, at or time.time(), visit))
        if not getattr(cur, "rowcount", 0):
            return False
        if joined:
            self.named.joined(self._token_of(visit), user_id, at)
        return True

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
        self.named.forget(user_id)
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

    def page_counts(self) -> dict:
        """How many visits reached each of the page's own steps, for /admin."""
        row = self._conn().execute(
            "SELECT " + ", ".join(
                f"SUM(CASE WHEN {step}_at > 0 THEN 1 ELSE 0 END)" for step in PAGE_STEPS)
            + " FROM invite_visits").fetchone()
        return {step: int(row[i] or 0) for i, step in enumerate(PAGE_STEPS)}

    def measures(self, leave_out=(), now: float = 0.0) -> dict:
        """The sealed invitation's three measures (its plan, section 2;
        §1019), leaving out the invites these accounts sent (the demos).

        * `pages`: of the visits to an invite page, how many moved on and how
          many joined - on the page as it was, with the card standing still,
          and with the envelope opening, a member's own link and an invite by
          name apart. A visit joins when its claim made an account; signing
          in to an old one does not. Somebody who joined in the app by an
          invite's code is counted on that invite's last visit before it; a
          plain link's visitor who does that leaves nothing to count.
        * `weeks`: invites by name sent, and by how many people, in each of
          the last four weeks, newest first. Sent is what the phone reported.
        * `again`: the senders whose first friend joined, since invites by
          name began, more than a week ago, and how many of them sent
          another within the week. `waiting` are still inside theirs.
        * `browsers`: since the envelope opened, how each phone's browser
          moved on - by itself, or by a tap on the plain button.
        """
        now, week, conn = now or time.time(), 7 * 86400, self._conn()
        leave_out = set(leave_out)
        since = float(conn.execute("SELECT value FROM first_run_meta"
                                   " WHERE name = 'opening_since'").fetchone()[0])
        keys = ("token", "inviter", "device", "browser", "opened", "forwarded",
                "fallback", "finished", "claimed", "made")
        visits = [dict(zip(keys, r)) for r in conn.execute(
            "SELECT v.token, v.inviter, v.device, v.browser, v.opened_at, v.forwarded_at,"
            " v.fallback_at, v.finished_at, v.claimed_at, COALESCE(a.created, 0)"
            " FROM invite_visits v LEFT JOIN accounts a ON a.user_id = v.user_id"
            # No code: it named nobody who could invite when it was opened.
            " WHERE v.code != '' ORDER BY v.opened_at").fetchall()]
        keys = ("token", "inviter", "created", "shared", "joined")
        named = [dict(zip(keys, r)) for r in conn.execute(
            "SELECT token, inviter, created_at, shared_at, joined_at"
            " FROM named_invites").fetchall()]
        card = min([v["opened"] for v in visits
                    if v["forwarded"] or v["fallback"] or v["finished"]]
                   + [i["created"] for i in named] + [since])
        visits = [v for v in visits if v["inviter"] not in leave_out]
        named = [i for i in named if i["inviter"] not in leave_out]

        by_token: dict = {}
        for v in visits:
            # An account from before the visit was signed in to, not made.
            # One since deleted has no date, and did join.
            v["joined"] = v["claimed"] > 0 and not 0 < v["made"] < v["opened"]
            if v["token"]:
                by_token.setdefault(v["token"], []).append(v)
        for i in named:
            mine = by_token.get(i["token"], [])
            if i["joined"] and mine and not any(v["joined"] for v in mine):
                ([v for v in mine if v["opened"] <= i["joined"]] or mine)[-1]["joined"] = True

        def tally(rows: list) -> dict:
            return {"opened": len(rows),
                    "moved": sum(1 for v in rows if v["forwarded"] or v["fallback"]),
                    "itself": sum(1 for v in rows if v["forwarded"]),
                    "joined": sum(1 for v in rows if v["joined"])}

        pages = []
        for page, start, end in (("before", 0.0, card), ("card", card, since),
                                 ("opening", since, float("inf"))):
            for by_name in (False, True):
                rows = [v for v in visits if start <= v["opened"] < end
                        and bool(v["token"]) == by_name]
                if rows:
                    pages.append({"page": page, "by_name": by_name, **tally(rows)})
        phones: dict = {}
        for v in visits:
            if v["opened"] >= since and v["device"] in ("iphone", "ipad", "android"):
                phones.setdefault((v["device"], v["browser"]), []).append(v)

        weeks = []
        for back in range(4):
            sent = [i["inviter"] for i in named
                    if now - (back + 1) * week < i["shared"] <= now - back * week]
            weeks.append({"from": now - (back + 1) * week, "sent": len(sent),
                          # A sender since deleted has no name: one person.
                          "senders": len(set(sent))})
        first: dict = {}
        for who, at in ([(v["inviter"], v["claimed"]) for v in visits if v["joined"] and v["claimed"]]
                        + [(i["inviter"], i["joined"]) for i in named if i["joined"]]):
            if who:
                first[who] = min(at, first.get(who, at))
        first = {who: at for who, at in first.items() if at >= card}
        due = {who: at for who, at in first.items() if at + week <= now}
        return {"card_since": card, "opening_since": since, "read_on": since + 2 * week,
                "pages": pages, "weeks": weeks,
                "again": {"of": len(due), "waiting": len(first) - len(due),
                          "sent": sum(1 for who, at in due.items() if any(
                              i["inviter"] == who and at < i["shared"] <= at + week
                              for i in named))},
                "browsers": sorted(({"device": d, "browser": b, **tally(rows)}
                                    for (d, b), rows in phones.items()),
                                   key=lambda r: -r["opened"])}


def furthest(row: dict) -> str:
    """The latest step a visit reached."""
    best = ""
    for step in STEPS:
        if float(row.get(f"{step}_at") or 0) > 0:
            best = step
    return best


# ---------------------------------------------------------------------------
# The sealed invitation: an invite made for one person (§1008,
# sealed-invitation-plan.md)
# ---------------------------------------------------------------------------

#: The longest first name an invite carries. Past it the name is cut at a
#: word where there is one.
NAME_LENGTH = 20
#: What happens to a named invite, in order. `share_opened` and `shared` are
#: the sender's (the share sheet came up; the phone said it went); the rest
#: come from the page and the join, and `seen` is the sender's again: the
#: envelope opened beside their friend's name in Your FAM, once (§1018).
NAMED_STEPS = ("share_opened", "shared", "opened", "forwarded", "joined", "seen")
#: How long a token is: 16 random bytes, which nobody guesses.
TOKEN_LENGTH = 22
#: The invite as somebody types it into the app after installing it (§1018):
#: the App Store hands nothing on, so the card carries this. Shorter than a
#: member's own code (`waitlist.CODE_LENGTH`), so neither is ever the other.
SHORT_CODE_LENGTH = 6
_SHORT_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"

_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,32}$")
#: A link typed where a name goes, taken out whole: a scheme, `www.`, or a
#: word ending in a dot and two letters or more. "T.J." is not one.
_LINK_RE = re.compile(r"(?:https?://|www\.)\S+|\S+\.[^\W\d_]{2,}(?:/\S*)?(?=\s|$)", re.I)


class TooManyInvites(Exception):
    """This member has made as many invites this hour as one may."""


def clean_token(token: str) -> str:
    """An invite's token as a link carries it, or "" for anything else."""
    token = str(token or "").strip()
    return token if _TOKEN_RE.match(token) else ""


def clean_first_name(name: str) -> str:
    """A friend's first name as their invite shows it, or "" when nothing in
    it can be: letters of any alphabet, spaces, hyphens and apostrophes, at
    most `NAME_LENGTH` of them. It goes on a public page and a public picture
    that carries FAM's logo, so links go, and a name holding a slur
    (`content_filter`, the one filter FAM has) is no name at all."""
    text = unicodedata.normalize("NFC", str(name or ""))[:200]
    text = _LINK_RE.sub(" ", text)
    text = re.sub("[\u2018\u2019\u02bc`]", "'", text)
    text = re.sub("[\u2010\u2011\u2012\u2013\u2014]", "-", text)
    kept = "".join(c if c in " -'" or unicodedata.category(c)[0] in "LM"
                   else (" " if c.isspace() else "") for c in text)
    kept = " ".join(kept.split()).strip(" -'")
    if not any(unicodedata.category(c)[0] == "L" for c in kept):
        return ""
    if content_filter.has_slur([kept]):
        return ""
    if len(kept) > NAME_LENGTH:
        cut = kept[:NAME_LENGTH + 1]
        kept = (cut.rsplit(" ", 1)[0] if " " in cut else kept[:NAME_LENGTH]).strip(" -'")
    return kept


def first_name(name: str) -> str:
    """The first word of a member's display name, as an invite signs it:
    FAM keeps one name, not a first and a last. "" when they have none."""
    words = clean_first_name((str(name or "").split() or [""])[0])
    return words


class NamedInvites:
    """The `named_invites` table: one row per invite a member made for one
    person, by the first name they typed.

    The member's own code (`accounts.referral_code`) is still what a claim
    credits; the row says which invite brought it, so the member can be told
    "TJ joined" rather than "somebody did". The address holds the token and
    nothing else - no name, no id - because it sits in message threads and is
    forwarded. Beside the accounts, as `InviteVisits` is.
    """

    COLUMNS = ("token", "inviter", "first_name", "mode", "created_at",
               *(f"{step}_at" for step in NAMED_STEPS), "joined_user", "code")

    def __init__(self, accounts) -> None:
        self.accounts = accounts
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS named_invites (
                       token           TEXT PRIMARY KEY,
                       inviter         TEXT NOT NULL DEFAULT '',
                       first_name      TEXT NOT NULL DEFAULT '',
                       mode            TEXT NOT NULL DEFAULT '',
                       created_at      REAL NOT NULL DEFAULT 0,
                       share_opened_at REAL NOT NULL DEFAULT 0,
                       shared_at       REAL NOT NULL DEFAULT 0,
                       opened_at       REAL NOT NULL DEFAULT 0,
                       forwarded_at    REAL NOT NULL DEFAULT 0,
                       joined_at       REAL NOT NULL DEFAULT 0,
                       joined_user     TEXT NOT NULL DEFAULT ''
                   )"""
            )
            # §1018: added after the table shipped, so a file is widened.
            for column in ("seen_at REAL NOT NULL DEFAULT 0",
                           "code TEXT NOT NULL DEFAULT ''"):
                try:
                    conn.execute(f"ALTER TABLE named_invites ADD COLUMN {column}")
                except sqlite3.OperationalError:
                    pass  # already there
            conn.execute("CREATE INDEX IF NOT EXISTS named_invites_code"
                         " ON named_invites(code)")
            conn.execute("CREATE INDEX IF NOT EXISTS named_invites_inviter"
                         " ON named_invites(inviter, created_at)")

    def _conn(self):
        return self.accounts._conn()

    def create(self, inviter: str, name: str, mode: str, per_hour: int = 0,
               at: float = 0.0) -> dict:
        """Make an invite. `name` is already clean (`clean_first_name`).
        Raises `TooManyInvites` past `per_hour` in the last hour (0 = no
        limit): each one is a public page and a picture to draw."""
        at = at or time.time()
        if per_hour > 0:
            made = self._conn().execute(
                "SELECT COUNT(*) FROM named_invites WHERE inviter = ? AND created_at > ?",
                (inviter, at - 3600)).fetchone()[0]
            if int(made or 0) >= per_hour:
                raise TooManyInvites()
        token = secrets.token_urlsafe(16)[:TOKEN_LENGTH]
        self._conn().execute(
            "INSERT INTO named_invites (token, inviter, first_name, mode, created_at)"
            " VALUES (?, ?, ?, ?, ?)", (token, inviter, name, mode, at))
        return self.get(token)

    def get(self, token: str) -> Optional[dict]:
        token = clean_token(token)
        if not token:
            return None
        row = self._conn().execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM named_invites WHERE token = ?",
            (token,)).fetchone()
        return dict(zip(self.COLUMNS, row)) if row else None

    def code_for(self, token: str) -> str:
        """The invite's short code, made the first time a page shows it."""
        invite = self.get(token)
        if not invite or invite["code"]:
            return (invite or {}).get("code", "")
        for _ in range(8):
            code = "".join(secrets.choice(_SHORT_ALPHABET) for _ in range(SHORT_CODE_LENGTH))
            if self.by_code(code) is None:
                self._conn().execute("UPDATE named_invites SET code = ?"
                                     " WHERE token = ? AND code = ''", (code, invite["token"]))
                break
        return (self.get(token) or {}).get("code", "")

    def by_code(self, code: str) -> Optional[dict]:
        """The invite a typed short code names, whatever its case, or None."""
        code = str(code or "").strip().lower()
        if len(code) != SHORT_CODE_LENGTH or any(c not in _SHORT_ALPHABET for c in code):
            return None
        row = self._conn().execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM named_invites WHERE code = ?",
            (code,)).fetchone()
        return dict(zip(self.COLUMNS, row)) if row else None

    def brought(self, inviter: str) -> dict:
        """The accounts that joined by this member's invites, each with the
        invite it used."""
        if not inviter:
            return {}
        rows = self._conn().execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM named_invites"
            " WHERE inviter = ? AND joined_user != ''", (inviter,)).fetchall()
        return {row["joined_user"]: row for row in (dict(zip(self.COLUMNS, r)) for r in rows)}

    def stamp(self, token: str, step: str, at: float = 0.0) -> bool:
        """Set one step's time, once. False for no such invite or a second
        time."""
        token = clean_token(token)
        if not token or step not in NAMED_STEPS:
            return False
        cur = self._conn().execute(
            f"UPDATE named_invites SET {step}_at = ? WHERE token = ? AND {step}_at = 0",
            (at or time.time(), token))
        return bool(getattr(cur, "rowcount", 0))

    def joined(self, token: str, user_id: str, at: float = 0.0) -> bool:
        """The person joined: the invite is used, once, and is theirs."""
        token = clean_token(token)
        if not token or not user_id:
            return False
        cur = self._conn().execute(
            "UPDATE named_invites SET joined_at = ?, joined_user = ?"
            " WHERE token = ? AND joined_at = 0 AND inviter != ?",
            (at or time.time(), user_id, token, user_id))
        return bool(getattr(cur, "rowcount", 0))

    def forget(self, user_id: str) -> int:
        """Account deletion: the invites it made lose the friend's name and
        the sender, and one it joined by loses the account. The counts stay."""
        n = self._conn().execute(
            "UPDATE named_invites SET inviter = '', first_name = '' WHERE inviter = ?",
            (user_id,)).rowcount
        self._conn().execute(
            "UPDATE named_invites SET joined_user = '' WHERE joined_user = ?", (user_id,))
        return int(n or 0)

    def counts(self) -> dict:
        """How many invites were made and how many reached each step."""
        row = self._conn().execute(
            "SELECT COUNT(*), " + ", ".join(
                f"SUM(CASE WHEN {step}_at > 0 THEN 1 ELSE 0 END)" for step in NAMED_STEPS)
            + " FROM named_invites").fetchone()
        return {"made": int(row[0] or 0),
                **{step: int(row[i + 1] or 0) for i, step in enumerate(NAMED_STEPS)}}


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
