"""Accounts: the first thing in FAM that is not anonymous.

Until now a listener was whatever id the browser sent. `famUserId()` made one
up with `Math.random()`, stored it in localStorage, and put it in the query
string of every request. Nothing checked it, so anyone who guessed or read an
id could fetch that listener's profile, rename them, delete their mixes and
echo as them. That was defensible while the app was stateless; it stopped being
defensible when a durable listener table was keyed on that id.

**The shape of the fix is the important part.** It would be easy to read
"accounts" as "put a login in front of the app", and that would be wrong twice
over - it breaks the one-sentence spec by putting a form in front of the first
word, and it throws away the history of everyone who has used it so far. So:

    An identity is a *session*, and an account is *credentials attached to a
    session's identity*.

Every request resolves a session from an HttpOnly cookie. If there is no
cookie, the server mints one - a `secrets.token_urlsafe` id, high-entropy and
never chosen by the client. That listener is anonymous, and everything works
for them exactly as it does now: search, myFAM, Go Deeper, mixes, all of it.

Signing up then *attaches* an email and password to the id they already have.
There is no migration and nothing to claim: it is the same `user_id`, so their
history, mixes and echoes are simply theirs now, on any device they log in
from. Logging out drops the session; the next request mints a fresh anonymous
one and they are a new listener.

That gets the property that actually matters - **an id can no longer be
forged** - without a login screen in front of anybody.

What is deliberately not here: password reset (needs email delivery, which the
app has no route to), and any notion of an admin. Both are honest gaps rather
than oversights, and are named in PROBLEMS.md.

Storage notes, because they are the parts worth getting right:

* Passwords go through `hashlib.scrypt` - memory-hard, in the standard library,
  so no new dependency. ~47 ms per attempt on this machine, which is the point.
* The session token is **never stored**. Only its SHA-256 goes in the table, so
  a leaked database yields no usable sessions. The token exists in the cookie
  and nowhere else.
* Comparisons use `hmac.compare_digest`, so a wrong password and a wrong email
  cost the same time.
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import logging
import re
import secrets
import sqlite3

import db as store_db
import threading
import time
from dataclasses import dataclass
from typing import Optional

# Tiers live in one place. `metering.PLANS` is the same tuple, re-exported
# there because the cost report is what splits on it - but what a plan
# *allows* is this module's business, so it asks entitlements directly.
import entitlements
from metering import PLANS
from paths import data_path

log = logging.getLogger(__name__)

#: scrypt parameters. n is the memory/time knob; 2**14 with r=8 needs ~16 MB
#: and ~47 ms per hash, which is cheap for one login and expensive for a
#: million. Stored alongside each hash so these can be raised later without
#: invalidating existing passwords.
SCRYPT_N = 2 ** 14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
SALT_BYTES = 16

#: 32 bytes of urlsafe base64. Guessing one is not a threat model.
TOKEN_BYTES = 32

#: How long a session lives, refreshed on use. Long, because this is a podcast
#: app and being logged out is a worse failure here than a stale session; the
#: cookie is HttpOnly and the token is revocable, which is what carries the
#: security rather than a short expiry.
SESSION_TTL = 90 * 86400
#: How often a session in use has its expiry pushed forward (`listener_for`).
SESSION_REFRESH_SECONDS = 3600.0

#: The cookie the whole scheme rests on.
COOKIE_NAME = "fam_session"
#: A table demo's session in a browser (§851): its own cookie, read only for
#: the demo's page, so the browser's own sign-in is never replaced by it.
DEMO_COOKIE_NAME = "fam_demo"

MAX_EMAIL = 254
MAX_PHONE = 20          # E.164 is at most 15 digits; the rest is the + and slack
MAX_DISPLAY_NAME = 60
MIN_PASSWORD = 8
MAX_PASSWORD = 1024  # scrypt on an unbounded string is a denial-of-service

# Deliberately permissive. Address validation by regex is a well-known way to
# reject real addresses; the only thing that proves an address is sending to it,
# which this app cannot do. So: something, an @, something with a dot.
_EMAIL_OK = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,189}\.[^@\s.]{2,}$")

# E.164 and nothing else: a leading +, a non-zero country digit, then digits.
# Strict where the email rule is permissive, and for the opposite reason - an
# address has one canonical form and a phone number has a dozen, so the only
# way two people cannot end up owning "the same" number in different notations
# is to store exactly one form. Everything else is normalised into it or
# refused, rather than being stored as typed and compared hopefully.
_PHONE_OK = re.compile(r"^\+[1-9]\d{7,14}$")

#: How an identity was established. "email" and "phone" are credentials this
#: server holds; "google" and "apple" are assertions it verifies and does not
#: store a secret for.
PROVIDERS = ("email", "phone", "google", "apple")


class AuthError(ValueError):
    """Something the person can fix, phrased so it can be shown to them."""


class AmbassadorError(AuthError):
    """A code that cannot be entered, in words for the listener (§648)."""


#: FAM Ambassador codes (§648): FAM-XXXX-XXXX from 31 letters and digits
#: that cannot be misread for one another (no 0/O, 1/I/L), about 8.5e11 of
#: them, and `AMBASSADOR_TRIES` wrong guesses an hour per account.
AMBASSADOR_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
AMBASSADOR_TRIES = 10
AMBASSADOR_NAME_MAX = 80
_AMBASSADOR_MISSES: dict = {}
_AMBASSADOR_LOCK = threading.Lock()


def _ambassador_code() -> str:
    pick = "".join(secrets.choice(AMBASSADOR_ALPHABET) for _ in range(8))
    return f"FAM-{pick[:4]}-{pick[4:]}"


def normalise_ambassador_code(code: str) -> str:
    """What was typed, as stored: case, spaces and dashes forgiven, the
    FAM prefix optional."""
    raw = "".join(ch for ch in str(code or "").upper() if ch.isalnum())
    if raw.startswith("FAM"):
        raw = raw[3:]
    if len(raw) != 8:
        return ""
    return f"FAM-{raw[:4]}-{raw[4:]}"


class NoPasswordYet(AuthError):
    """A sign-in to an account that has never had a password (§606): an
    email-only waitlist join, or Google or Apple. Its own class so the
    server can say how *that* account gets in - its email alone once let
    in (§619), or the provider - instead of "do not match", which sends somebody round
    "Forgot password?" for a password that never existed. The join form
    already says whether an address is registered, so this tells nothing
    new about who is on FAM."""

    def __init__(self, user_id: str):
        super().__init__("This account has no password yet.")
        self.user_id = user_id


@dataclass(frozen=True)
class Listener:
    """Who the server believes is making this request.

    Carries the tier because every generation asks for it, and resolving the
    session already touches the accounts table - a second query per episode to
    answer a question the first one could have would put a database round trip
    on the path the whole product is judged by.
    """

    user_id: str
    email: str = ""
    tier: str = "free"
    display_name: str = ""
    phone: str = ""
    #: Whether an account row exists for this id. Its own field rather than
    #: something inferred from the others, because an account created with Sign
    #: in with Apple may legitimately have no email and no phone at all - Apple
    #: sends an address on the first authorization only, and it may be a relay.
    #: Inferring from `email` called such a listener anonymous and offered them
    #: a sign-up screen on every open.
    has_account: bool = False
    #: 'active' or 'waitlisted' for an account, "" for a guest. Read in the
    #: same query that resolves the session, because the waitlist gate asks it
    #: on every request (WAITLIST.md).
    status: str = ""
    #: A FAM Ambassador (§648): entered a code an admin made. Its plan is
    #: already "unlimited" in `tier`; this is the badge.
    ambassador: bool = False
    #: A table demo's dummy account (§847): made by an admin, no
    #: credentials, erased when the demo ends.
    demo: bool = False

    @property
    def is_authenticated(self) -> bool:
        """Is there an account behind this session, by any route?"""
        return bool(self.has_account or self.email or self.phone)

    def as_dict(self) -> dict:
        return {
            "user_id": self.user_id,
            "email": self.email,
            "phone": self.phone,
            "display_name": self.display_name,
            "tier": self.tier,
            "authenticated": self.is_authenticated,
            "has_account": self.has_account,
            "status": self.status,
            "ambassador": self.ambassador,
            "demo": self.demo,
        }


#: Where Sign in with Apple's Hide My Email addresses live (§959, D10).
RELAY_DOMAIN = "privaterelay.appleid.com"


def is_relay_address(email: str) -> bool:
    """An Apple Hide My Email address: real, and the way mail reaches the
    account, but nobody's own address to be shown as "your email" (D10)."""
    return str(email or "").strip().lower().endswith("@" + RELAY_DOMAIN)


def clean_email(email: str) -> str:
    email = " ".join(str(email).split()).strip().lower()[:MAX_EMAIL]
    if not _EMAIL_OK.match(email):
        raise AuthError("That does not look like an email address.")
    return email


def clean_phone(phone: str) -> str:
    """Any way someone types a number, into the one form that is stored.

    Spaces, dashes, brackets and dots go; a leading `00` becomes `+`, which is
    how most of the world dials internationally. What is deliberately *not*
    done is guessing a country code for a bare national number: "(555) 123-4567"
    could be a dozen countries, and picking one silently would let two people
    own the same account. It is refused, with a message that says what to do.
    """
    raw = " ".join(str(phone).split()).strip()[:MAX_PHONE * 2]
    cleaned = re.sub(r"[\s().\-]", "", raw)
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    if not cleaned.startswith("+"):
        raise AuthError("Include the country code, starting with + "
                        "(for example +1 for the US).")
    if not _PHONE_OK.match(cleaned):
        raise AuthError("That does not look like a phone number.")
    return cleaned


def clean_display_name(name: str) -> str:
    """Whitespace-collapsed and bounded, and a slur becomes "a slur" (§224) -
    the one thing taken out of anything FAM shows somebody else. Not
    otherwise policed: a name is whatever somebody says it is, and a broader
    filter here is a filter that rejects real names."""
    import content_filter
    return content_filter.clean_line(name, MAX_DISPLAY_NAME)


def clean_birth_date(value: str, today: Optional[datetime.date] = None) -> str:
    """A date of birth as `YYYY-MM-DD`, or "" to remove it.

    Asked for on the waitlist's profile (10.2 packet) to personalise the
    app. Only checked for being a real day in the past within a human
    lifetime: nothing is gated on age, so nothing here infers one.
    """
    value = str(value or "").strip()
    if not value:
        return ""
    try:
        born = datetime.date.fromisoformat(value[:10])
    except ValueError as exc:
        raise AuthError("That does not look like a date.") from exc
    today = today or datetime.date.today()
    if born > today:
        raise AuthError("A date of birth cannot be in the future.")
    if born.year < today.year - 120:
        raise AuthError("That date of birth is too long ago.")
    return born.isoformat()


#: The activation step's gender choices (decided items 2 and 11; §410): a
#: choice, never words - "self-describe" has no text box (decision 4).
GENDERS = ("man", "woman", "non-binary", "self-describe", "prefer-not-to-say")

#: FAM is for people 13 and older (decided item 11).
MIN_AGE = 13


def clean_gender(value: str) -> str:
    """One of `GENDERS`, or "" to remove it. Anything else is refused."""
    value = str(value or "").strip().lower()
    if not value:
        return ""
    if value not in GENDERS:
        raise AuthError("Choose one of: man, woman, non-binary, self-describe, "
                        "prefer not to say.")
    return value


def age_on(birth_date: str, today: Optional[datetime.date] = None) -> Optional[int]:
    """Whole years old on `today`, or None without a date of birth."""
    if not birth_date:
        return None
    born = datetime.date.fromisoformat(birth_date[:10])
    today = today or datetime.date.today()
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def under_age(birth_date: str, today: Optional[datetime.date] = None) -> bool:
    """Whether a date of birth says the listener is under 13 (§411)."""
    age = age_on(birth_date, today)
    return age is not None and age < MIN_AGE


def check_password(password: str) -> str:
    password = str(password)
    if len(password) < MIN_PASSWORD:
        raise AuthError(f"Use at least {MIN_PASSWORD} characters.")
    if len(password) > MAX_PASSWORD:
        raise AuthError("That password is too long.")
    return password


def hash_password(password: str, salt: Optional[bytes] = None) -> str:
    """`scrypt$n$r$p$salt$hash`, all base64. Parameters travel with the hash so
    they can be raised later without locking anyone out."""
    salt = salt or secrets.token_bytes(SALT_BYTES)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt,
        n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=SCRYPT_DKLEN,
        maxmem=64 * 1024 * 1024,
    )
    b64 = lambda raw: base64.b64encode(raw).decode("ascii")  # noqa: E731
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${b64(salt)}${b64(digest)}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, hash_b64 = encoded.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(hash_b64)
        actual = hashlib.scrypt(
            password.encode("utf-8"), salt=base64.b64decode(salt_b64),
            n=int(n), r=int(r), p=int(p), dklen=len(expected),
            maxmem=64 * 1024 * 1024,
        )
    except Exception:
        # A malformed hash is not a reason to let anybody in.
        log.exception("could not verify a password hash")
        return False
    return hmac.compare_digest(expected, actual)


#: Password reset (§244). Six digits, fifteen minutes, five tries a code,
#: five codes an hour and one a minute.
RESET_CODE_DIGITS = 6
RESET_CODE_SECONDS = 15 * 60
RESET_MAX_ATTEMPTS = 5
RESET_RESEND_SECONDS = 60
RESET_MAX_CODES = 5
RESET_WINDOW_SECONDS = 3600


def _reset_hash(user_id: str, code: str) -> str:
    """Keyed on the account, so equal codes on two accounts hash differently.
    Six digits are cheap to brute-force from a stolen copy of this table; what
    protects a code is that it lives fifteen minutes and is then spent."""
    return hashlib.sha256(f"fam-reset:{user_id}:{code}".encode()).hexdigest()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_listener_id() -> str:
    """A fresh listener id, minted here and never accepted from a client."""
    return "anon_" + secrets.token_urlsafe(16)


class AccountStore:
    """Credentials and sessions.

    Its own database rather than a table in social.db, because this is the only
    store that holds secrets. It has a different sensitivity, a different
    backup story and a different blast radius, and mixing password hashes into
    the file that holds echoes would give the whole thing the strictest of
    those properties by accident rather than on purpose.
    """

    def __init__(self, path: str | None = None) -> None:
        self.path = data_path("ACCOUNTS_DB", "accounts.db", path)
        self._local = threading.local()
        self._pruned_at = 0.0
        #: What a newly created account starts as. 'active' unless the
        #: waitlist gate is on (app.py sets it from WAITLIST at import), and
        #: written in the INSERT itself rather than updated after it, so there
        #: is no moment in which a brand-new account is active by accident.
        self.new_account_status = "active"
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS accounts (
                       user_id    TEXT PRIMARY KEY,
                       email      TEXT NOT NULL,
                       password   TEXT NOT NULL,
                       created    REAL NOT NULL,
                       last_login REAL NOT NULL DEFAULT 0
                   )"""
            )
            # Case-folded on the way in, so this is the real uniqueness rule
            # rather than a near-miss that lets Alice@ and alice@ both exist.
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS accounts_email"
                         " ON accounts(email)")
            conn.execute(
                """CREATE TABLE IF NOT EXISTS sessions (
                       token_hash TEXT PRIMARY KEY,
                       user_id    TEXT NOT NULL,
                       created    REAL NOT NULL,
                       expires    REAL NOT NULL,
                       last_used  REAL NOT NULL
                   )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS sessions_user"
                         " ON sessions(user_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS sessions_expires"
                         " ON sessions(expires)")
            # Added after the table shipped, so an existing accounts file is
            # widened rather than recreated - the same trade topics.py makes.
            #
            # Nothing in this app sets it to "paid": there is no payment route
            # and nothing is gated on having an account (CLAUDE.md's open
            # question about what an account should entitle you to is still
            # open). It exists so that the day something does take payment, the
            # cost split by plan is available from that day forward instead of
            # being backfilled out of a log that never recorded it.
            for ddl in (
                "ALTER TABLE accounts ADD COLUMN plan TEXT NOT NULL DEFAULT 'free'",
                # Sign in with Apple can create an account with no address, and
                # phone sign-up creates one with no address on purpose. Both
                # need somewhere for a name to live that is not the email.
                "ALTER TABLE accounts ADD COLUMN display_name TEXT NOT NULL DEFAULT ''",
                "ALTER TABLE accounts ADD COLUMN phone TEXT NOT NULL DEFAULT ''",
                # The waitlist (WAITLIST.md). `status` defaults to 'active' so
                # that widening an existing file backfills every account that
                # already exists as active - they were let in before there was
                # a line to stand in. Only an account created while the gate
                # is on starts 'waitlisted' (`new_account_status`).
                "ALTER TABLE accounts ADD COLUMN status TEXT NOT NULL DEFAULT 'active'",
                # Who invited them: a listener id, set once at join and never
                # rewritten. Not a foreign key - SQLite would not enforce one
                # across the stores anyway, and a deleted inviter must not
                # delete the person they brought.
                "ALTER TABLE accounts ADD COLUMN referred_by TEXT NOT NULL DEFAULT ''",
                # Their own invite code, minted by FAM (never by the vendor, so
                # a link handed out before Viral Loops answered still works).
                "ALTER TABLE accounts ADD COLUMN referral_code TEXT NOT NULL DEFAULT ''",
                # Viral Loops' own code for them, needed to name them as the
                # referrer when somebody they invited is registered there.
                "ALTER TABLE accounts ADD COLUMN vl_referral_code TEXT NOT NULL DEFAULT ''",
                "ALTER TABLE accounts ADD COLUMN vl_participant_id TEXT NOT NULL DEFAULT ''",
                "ALTER TABLE accounts ADD COLUMN waitlist_joined_at REAL NOT NULL DEFAULT 0",
                "ALTER TABLE accounts ADD COLUMN access_granted_at REAL NOT NULL DEFAULT 0",
                # The waitlist's "personalize your experience" (10.2 packet):
                # YYYY-MM-DD, or "" when not given.
                "ALTER TABLE accounts ADD COLUMN birth_date TEXT NOT NULL DEFAULT ''",
                # The activation step's gender (§411): one of `GENDERS`, or "".
                # Never shown to anyone; counted only in groups of 100+.
                "ALTER TABLE accounts ADD COLUMN gender TEXT NOT NULL DEFAULT ''",
                # The free month (§577): when five friends had joined with
                # this account's link. Set once and never cleared, so a
                # friend deleting their account cannot take it back.
                "ALTER TABLE accounts ADD COLUMN free_month_earned_at REAL NOT NULL DEFAULT 0",
                # §587: the code in the "you're off the waitlist" notice's
                # free-month claim link, minted when the account is let in.
                "ALTER TABLE accounts ADD COLUMN claim_code TEXT NOT NULL DEFAULT ''",
                # §597: when FAM's one text to this account went (or was
                # handed to Twilio with no word back). Set once, before the
                # send, and never cleared but by a send that certainly
                # failed - so no account is ever texted twice.
                "ALTER TABLE accounts ADD COLUMN texted_at REAL NOT NULL DEFAULT 0",
                # §648: when this account entered a FAM Ambassador code an
                # admin made, 0 for everyone else. Read with the session, so
                # the badge and the unlimited plan cost no second query.
                "ALTER TABLE accounts ADD COLUMN ambassador_at REAL NOT NULL DEFAULT 0",
                # §847: when an admin started this as a table demo's dummy
                # account, 0 for everyone else. It has no credentials at
                # all, so nothing can sign in to it; read with the session.
                "ALTER TABLE accounts ADD COLUMN demo_at REAL NOT NULL DEFAULT 0",
            ):
                try:
                    conn.execute(ddl)
                except sqlite3.OperationalError:
                    pass  # already there

            # The email index shipped as a plain UNIQUE, which was right when
            # every account had an address. It is not any more: an account can
            # now be phone-only or Apple-only, and SQLite treats two empty
            # strings as equal - so the second such account would collide with
            # the first on a value that means "no email".
            #
            # Replaced with partial indexes that only constrain rows which
            # actually hold a value. Dropped by name and recreated, because an
            # existing accounts.db already has the old one.
            # §847: what a table demo's account is ended and handed over
            # with - the exit PIN and a one-use hand-off code, hashed like a
            # session token, never the values.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS demos (
                       user_id       TEXT PRIMARY KEY,
                       pin_hash      TEXT NOT NULL DEFAULT '',
                       claim_hash    TEXT NOT NULL DEFAULT '',
                       claim_expires REAL NOT NULL DEFAULT 0,
                       searched_at   REAL NOT NULL DEFAULT 0
                   )""")
            # §852: a demo's dummy friends are demo accounts of their own,
            # each naming the demo they were made for. '' is a demo itself.
            try:
                conn.execute("ALTER TABLE demos ADD COLUMN parent"
                             " TEXT NOT NULL DEFAULT ''")
            except Exception:  # noqa: BLE001 - already there
                pass
            conn.execute("DROP INDEX IF EXISTS accounts_email")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS accounts_email"
                         " ON accounts(email) WHERE email != ''")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS accounts_phone"
                         " ON accounts(phone) WHERE phone != ''")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS accounts_referral_code"
                         " ON accounts(referral_code) WHERE referral_code != ''")
            conn.execute("CREATE INDEX IF NOT EXISTS accounts_referred_by"
                         " ON accounts(referred_by) WHERE referred_by != ''")

            # How an account can be reached, one row per route. Separate from
            # `accounts` because it is many-to-one: the same person may sign in
            # with Apple on their phone and a password on the web, and both
            # must land on one listener rather than two.
            #
            # Keyed on (provider, subject) rather than on email. Apple sends an
            # address on the first authorization only, so an email-keyed table
            # would create a second account on the second sign-in - the single
            # most common way this gets built wrong.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS identities (
                       provider   TEXT NOT NULL,
                       subject    TEXT NOT NULL,
                       user_id    TEXT NOT NULL,
                       email      TEXT NOT NULL DEFAULT '',
                       created    REAL NOT NULL,
                       last_login REAL NOT NULL DEFAULT 0,
                       PRIMARY KEY (provider, subject)
                   )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS identities_user"
                         " ON identities(user_id)")
            # Sign in with Apple's refresh token and the client id it was
            # issued to, kept only so it can be revoked when the account is
            # deleted (App Store 5.1.1(v), `apple_tokens.py`). Never returned
            # by `identities_for`, never sent to a client.
            for ddl in (
                "ALTER TABLE identities ADD COLUMN token TEXT NOT NULL DEFAULT ''",
                "ALTER TABLE identities ADD COLUMN token_client TEXT NOT NULL DEFAULT ''",
                # §959: Apple's own `is_private_email` claim for `email`,
                # kept at sign-in; it travels with the address it describes.
                "ALTER TABLE identities ADD COLUMN private_email INTEGER NOT NULL DEFAULT 0",
            ):
                try:
                    conn.execute(ddl)
                except sqlite3.OperationalError:
                    pass  # already there

            # FAM Ambassadors (§648): one row per code an admin made. The
            # code is the key; `user_id` is "" until an account enters it,
            # and one account holds one code. `revoked` takes it back.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS ambassadors (
                       code        TEXT PRIMARY KEY,
                       name        TEXT NOT NULL DEFAULT '',
                       created     REAL NOT NULL,
                       user_id     TEXT NOT NULL DEFAULT '',
                       redeemed_at REAL NOT NULL DEFAULT 0,
                       revoked_at  REAL NOT NULL DEFAULT 0
                   )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS ambassadors_user"
                         " ON ambassadors(user_id) WHERE user_id != ''")
            # One live code per account, held by the database itself: two
            # codes entered at once by one account cannot both be taken.
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ambassadors_one_each"
                         " ON ambassadors(user_id) WHERE user_id != '' AND revoked_at = 0")

            # Password reset (§244): at most one live code per account, kept
            # only as a hash. `issued` counts the codes sent in the current
            # window, so asking again and again cannot buy unlimited guesses.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS password_resets (
                       user_id      TEXT PRIMARY KEY,
                       code_hash    TEXT NOT NULL,
                       created      REAL NOT NULL,
                       expires      REAL NOT NULL,
                       attempts     INTEGER NOT NULL DEFAULT 0,
                       issued       INTEGER NOT NULL DEFAULT 1,
                       window_start REAL NOT NULL
                   )"""
            )

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = store_db.connect(self.path, timeout=5.0, isolation_level=None)
            store_db.use_wal(conn)    # §721: never "database is locked" on open
            self._local.conn = conn
        return conn

    # --- sessions ---------------------------------------------------------

    def new_session(self, user_id: str = "", at: float = 0.0) -> tuple[str, str]:
        """Mint a session. Returns (token, user_id).

        With no `user_id` this is an anonymous listener, and the id is minted
        here rather than accepted from the client - which is the entire point.
        """
        now = at or time.time()
        token = secrets.token_urlsafe(TOKEN_BYTES)
        user_id = user_id or new_listener_id()
        self._conn().execute(
            "INSERT INTO sessions (token_hash, user_id, created, expires, last_used)"
            " VALUES (?, ?, ?, ?, ?)",
            (_token_hash(token), user_id, now, now + SESSION_TTL, now),
        )
        self._maybe_prune(now)
        return token, user_id

    def listener_for(self, token: str, at: float = 0.0) -> Optional[Listener]:
        """Who this token belongs to, or None if it is unknown or expired."""
        if not token:
            return None
        now = at or time.time()
        try:
            row = self._conn().execute(
                "SELECT s.user_id, COALESCE(a.email, ''), COALESCE(a.plan, 'free'),"
                "       COALESCE(a.display_name, ''), COALESCE(a.phone, ''),"
                "       a.user_id IS NOT NULL, COALESCE(a.status, ''),"
                "       COALESCE(a.free_month_earned_at, 0),"
                "       COALESCE(a.ambassador_at, 0),"
                "       COALESCE(a.created, 0),"
                "       COALESCE(s.last_used, 0),"
                "       COALESCE(a.demo_at, 0)"
                " FROM sessions s"
                " LEFT JOIN accounts a ON a.user_id = s.user_id"
                " WHERE s.token_hash = ? AND s.expires > ?",
                (_token_hash(token), now),
            ).fetchone()
        except Exception:
            log.exception("could not read session")
            return None
        if not row:
            return None
        # Sliding expiry: someone who uses the app keeps their session. Written
        # at most once an hour, because a write on every request would make a
        # read endpoint a writer for no benefit. The read above already says
        # when it was last written, so the statement is only *sent* when it
        # is due (§761): on Postgres even an UPDATE that matches no row is a
        # transaction under this store's writer lock, and this runs on every
        # request there is. The WHERE stays, so two requests at the hour
        # still write once.
        if float(row[10] or 0.0) < now - SESSION_REFRESH_SECONDS:
            try:
                self._conn().execute(
                    "UPDATE sessions SET last_used = ?, expires = ?"
                    " WHERE token_hash = ? AND last_used < ?",
                    (now, now + SESSION_TTL, _token_hash(token),
                     now - SESSION_REFRESH_SECONDS),
                )
            except Exception:
                log.exception("could not refresh session; continuing")
        return Listener(row[0], row[1],
                        self._with_ambassador(
                            self._with_free_month(row[2], row[7], now,
                                                  created=row[9] if row[5] else 0,
                                                  has_account=bool(row[5])),
                            row[8]),
                        row[3], row[4], bool(row[5]), row[6],
                        ambassador=bool(row[8]), demo=bool(row[11]))

    def end_session(self, token: str) -> bool:
        if not token:
            return False
        cur = self._conn().execute(
            "DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),)
        )
        return bool(cur.rowcount)

    def end_all_sessions(self, user_id: str) -> int:
        """Every session for one account. What a password change should do."""
        cur = self._conn().execute(
            "DELETE FROM sessions WHERE user_id = ?", (user_id,)
        )
        return cur.rowcount or 0

    def _maybe_prune(self, now: float) -> None:
        if now - self._pruned_at < 3600:
            return
        self._pruned_at = now
        try:
            self._conn().execute("DELETE FROM sessions WHERE expires < ?", (now,))
        except Exception:
            log.exception("could not prune sessions; continuing")

    # --- accounts ---------------------------------------------------------

    def account(self, user_id: str) -> Optional[dict]:
        try:
            row = self._conn().execute(
                "SELECT email, created, last_login, plan, display_name, phone,"
                " status, birth_date, gender, free_month_earned_at,"
                " COALESCE(ambassador_at, 0), COALESCE(demo_at, 0)"
                " FROM accounts WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        except Exception:
            log.exception("could not read account")
            return None
        if not row:
            return None
        return {"user_id": user_id, "email": row[0],
                "created": row[1], "last_login": row[2],
                "plan": self._with_ambassador(
                    self._with_free_month(row[3], row[9], created=row[1] or 0,
                                          has_account=True),
                    row[10]),
                "display_name": row[4], "phone": row[5], "status": row[6],
                "birth_date": row[7] or "", "gender": row[8] or "",
                "free_month_earned_at": float(row[9] or 0),
                "ambassador": bool(row[10]),
                "demo": bool(row[11])}

    # --- the free month (§577) --------------------------------------------

    #: How long the launch date is trusted before it is read again. It is read
    #: with the session on every request, so it is not a query per request;
    #: setting it here drops the copy at once, another process within a minute.
    FREE_MONTH_WINDOW_TTL = 60.0

    def _free_month_starts(self, now: float) -> float:
        cached = getattr(self, "_fm_window", None)
        if cached and now - cached[1] < self.FREE_MONTH_WINDOW_TTL:
            return cached[0]
        starts = 0.0
        try:
            row = self._conn().execute(
                "SELECT value FROM waitlist_settings"
                " WHERE name = 'free_month_starts'").fetchone()
            starts = max(0.0, float(row[0])) if row else 0.0
        except Exception:
            starts = 0.0  # no waitlist table in this store: no launch date
        self._fm_window = (starts, now)
        return starts

    def forget_free_month_window(self) -> None:
        self._fm_window = None

    def _with_free_month(self, plan, earned_at, now: float = 0.0,
                         created: float = 0.0, has_account: bool = False) -> str:
        """The plan, raised to "plus" while this account's free month runs.

        §656 (the owner, 11.18: "every user's free trial should start when
        the app is released, not just the beta"): **every account** has one
        month, starting on the day the whole app goes live
        (`waitlist_settings.free_month_starts`) - or, for an account made
        after that day, the day it was made. Before an admin sets the launch
        day nobody's month has started, so the beta never spends it.
        `earned_at` (§577, five friends) is still read so an account that
        earned it before an account row existed keeps it; it no longer
        decides anything else. Only ever raises a plan.
        """
        plan = entitlements.normalise(plan or "free")
        if not (has_account or earned_at):
            return plan
        from waitlist import FREE_MONTH_SECONDS
        now = now or time.time()
        starts = self._free_month_starts(now)
        if not starts:
            return plan
        begins = max(starts, float(created or 0))
        if begins <= now < begins + FREE_MONTH_SECONDS \
                and entitlements.rank(plan) < entitlements.rank("plus"):
            return "plus"
        return plan

    def free_month_window(self, created: float, now: float = 0.0) -> tuple[float, float]:
        """(begins, ends) of this account's free month, or (0, 0) before
        the launch day is set (§656)."""
        from waitlist import FREE_MONTH_SECONDS
        starts = self._free_month_starts(now or time.time())
        if not starts:
            return 0.0, 0.0
        begins = max(starts, float(created or 0))
        return begins, begins + FREE_MONTH_SECONDS

    @staticmethod
    def _with_ambassador(plan: str, ambassador_at) -> str:
        """An ambassador's plan is unlimited and free (§648): it only
        raises, and is gone the moment the code is revoked."""
        return "unlimited" if ambassador_at else plan

    # --- FAM Ambassadors (§648) -------------------------------------------

    def new_ambassador(self, name: str = "", at: float = 0.0) -> dict:
        """Mint a code for an admin to hand to an ambassador."""
        name = " ".join(str(name or "").split())[:AMBASSADOR_NAME_MAX]
        now = at or time.time()
        for _ in range(8):
            code = _ambassador_code()
            try:
                self._conn().execute(
                    "INSERT INTO ambassadors (code, name, created) VALUES (?, ?, ?)",
                    (code, name, now))
            except Exception:  # noqa: BLE001 - a collision; draw again
                continue
            return {"code": code, "name": name, "created": now}
        raise AuthError("Could not make a new code. Try again.")

    def ambassadors(self) -> list[dict]:
        """Every code, newest first, with the account that holds it."""
        rows = self._conn().execute(
            "SELECT m.code, m.name, m.created, m.user_id, m.redeemed_at, m.revoked_at,"
            "       COALESCE(a.email, ''), COALESCE(a.display_name, ''),"
            "       COALESCE(a.phone, '')"
            " FROM ambassadors m LEFT JOIN accounts a ON a.user_id = m.user_id"
            " ORDER BY m.created DESC").fetchall()
        return [{"code": r[0], "name": r[1], "created": r[2], "user_id": r[3],
                 "redeemed_at": r[4] or None, "revoked": bool(r[5]),
                 "email": r[6], "display_name": r[7], "phone": r[8]}
                for r in rows]

    def ambassador_code_for(self, user_id: str) -> str:
        row = self._conn().execute(
            "SELECT code FROM ambassadors WHERE user_id = ? AND revoked_at = 0",
            (user_id,)).fetchone() if user_id else None
        return row[0] if row else ""

    def redeem_ambassador(self, user_id: str, code: str, at: float = 0.0) -> str:
        """Enter a code: the account becomes an ambassador. Returns the
        code. Idempotent for the account that already holds it; refused
        (`AmbassadorError`, its words for the listener) for a code that is
        unknown, revoked or held by somebody else, and after
        `AMBASSADOR_TRIES` wrong codes in an hour."""
        if not user_id:
            raise AmbassadorError("Sign in to add an ambassador code.")
        now = at or time.time()
        with _AMBASSADOR_LOCK:
            # Pruned as it is read, so the table holds only the last hour.
            for who in [w for w, ts in _AMBASSADOR_MISSES.items()
                        if not any(now - t < 3600 for t in ts)]:
                _AMBASSADOR_MISSES.pop(who, None)
            tries = [t for t in _AMBASSADOR_MISSES.get(user_id, []) if now - t < 3600]
        if len(tries) >= AMBASSADOR_TRIES:
            raise AmbassadorError("Too many codes tried. Try again in an hour.")
        wanted = normalise_ambassador_code(code)
        held = self.ambassador_code_for(user_id)
        if held:
            if held == wanted:
                return held
            raise AmbassadorError("This account is already a FAM Ambassador.")
        row = self._conn().execute(
            "SELECT user_id, revoked_at FROM ambassadors WHERE code = ?",
            (wanted,)).fetchone() if wanted else None
        if not row or row[1]:
            with _AMBASSADOR_LOCK:
                _AMBASSADOR_MISSES[user_id] = tries + [now]
            raise AmbassadorError("That code isn\u2019t right. Check it and try again.")
        # Taken only if still free, so two accounts racing for one code
        # cannot both hold it.
        try:
            cur = self._conn().execute(
                "UPDATE ambassadors SET user_id = ?, redeemed_at = ?"
                " WHERE code = ? AND user_id = '' AND revoked_at = 0",
                (user_id, now, wanted))
        except Exception:  # noqa: BLE001 - `ambassadors_one_each`: a race
            raise AmbassadorError("This account is already a FAM Ambassador.")
        if not cur.rowcount:
            raise AmbassadorError("That code is already in use.")
        self._conn().execute("UPDATE accounts SET ambassador_at = ? WHERE user_id = ?",
                             (now, user_id))
        return wanted

    def revoke_ambassador(self, code: str) -> Optional[str]:
        """Take a code back: its account loses the badge and the plan.
        Returns the account that held it ("" for none), None if unknown."""
        wanted = normalise_ambassador_code(code)
        row = self._conn().execute("SELECT user_id FROM ambassadors WHERE code = ?",
                                   (wanted,)).fetchone() if wanted else None
        if not row:
            return None
        self._conn().execute("UPDATE ambassadors SET revoked_at = ? WHERE code = ?",
                             (time.time(), wanted))
        if row[0]:
            self._conn().execute("UPDATE accounts SET ambassador_at = 0 WHERE user_id = ?",
                                 (row[0],))
        return row[0]

    def is_ambassador(self, user_id: str) -> bool:
        account = self.account(user_id) if user_id else None
        return bool(account and account.get("ambassador"))

    # --- the table demo's dummy accounts (§847) ---------------------------

    def new_demo(self, at: float = 0.0) -> tuple[str, str]:
        """Make a demo account and a session for it. Returns (token, user_id).

        An account row with **no credentials**: no email, phone, password or
        provider identity, so there is nothing to sign in with and the only
        way in is the session minted here. `active` whatever the waitlist
        gate says - an admin made it - and on the plan with no ceiling, so
        nothing a visitor taps at the table is refused for a quota.
        """
        now = at or time.time()
        user_id = new_listener_id()
        self._conn().execute(
            "INSERT INTO accounts (user_id, email, password, created,"
            " last_login, display_name, status, plan, demo_at)"
            " VALUES (?, '', '', ?, ?, '', 'active', 'unlimited', ?)",
            (user_id, now, now, now))
        token, _ = self.new_session(user_id, now)
        with self._demo_lock:
            self._demo_ids = None
        return token, user_id

    def new_demo_friend(self, parent: str, at: float = 0.0) -> str:
        """One dummy friend for the demo `parent` (§852): a demo account
        with no credentials and **no session** - nobody is ever it - that
        names its demo, so it is erased with it and shown to nobody else."""
        now = at or time.time()
        user_id = new_listener_id()
        conn = self._conn()
        conn.execute(
            "INSERT INTO accounts (user_id, email, password, created,"
            " last_login, display_name, status, plan, demo_at)"
            " VALUES (?, '', '', ?, ?, '', 'active', 'unlimited', ?)",
            (user_id, now, now, now))
        conn.execute("INSERT INTO demos (user_id, parent) VALUES (?, ?)",
                     (user_id, parent))
        with self._demo_lock:
            self._demo_ids = None
        return user_id

    def demo_friends(self, parent: str) -> list[str]:
        """The dummy friends made for the demo `parent`. Never raises."""
        if not parent:
            return []
        try:
            return [r[0] for r in self._conn().execute(
                "SELECT user_id FROM demos WHERE parent = ?", (parent,)).fetchall()]
        except Exception:
            log.exception("could not read a demo's friends")
            return []

    def demo_family(self, user_id: str) -> frozenset:
        """A demo account, the demo it was made for and that demo's dummy
        friends: the only accounts any of them may see or reach. Empty for
        an account that is no demo."""
        if not self.is_demo(user_id):
            return frozenset()
        try:
            row = self._conn().execute(
                "SELECT parent FROM demos WHERE user_id = ?", (user_id,)).fetchone()
        except Exception:
            log.exception("could not read a demo's family")
            row = None
        parent = (row[0] if row and row[0] else user_id)
        return frozenset([parent, user_id] + self.demo_friends(parent))

    _demo_lock = threading.Lock()
    _demo_ids: Optional[frozenset] = None
    _demo_read_at = 0.0
    #: How long the set of demo ids is trusted by a process that did not
    #: make the demo itself (the worker beside the web service).
    DEMO_IDS_TTL = 30.0

    def demo_ids(self) -> frozenset:
        """Every demo account's id. Small, and asked by each place that
        leaves demos out (friend search, the watcher, pushes, counts), so it
        is read at most once per `DEMO_IDS_TTL`. Never raises."""
        now = time.time()
        with self._demo_lock:
            if self._demo_ids is not None and now - self._demo_read_at < self.DEMO_IDS_TTL:
                return self._demo_ids
        try:
            ids = frozenset(r[0] for r in self._conn().execute(
                "SELECT user_id FROM accounts WHERE demo_at > 0").fetchall())
        except Exception:
            log.exception("could not read the demo accounts")
            return self._demo_ids or frozenset()
        with self._demo_lock:
            self._demo_ids, self._demo_read_at = ids, now
        return ids

    def is_demo(self, user_id: str) -> bool:
        return bool(user_id) and user_id in self.demo_ids()

    def forget_demo_ids(self) -> None:
        with self._demo_lock:
            self._demo_ids = None

    def idle_demos(self, idle_seconds: float, at: float = 0.0) -> list[str]:
        """Demo accounts started more than `idle_seconds` ago whose sessions
        (if any are left) were last used before that too. A session's
        `last_used` is written at most hourly, so a demo in use can read as
        up to an hour idler than it is: with two hours' grace it goes no
        sooner than an hour after its last request."""
        cutoff = (at or time.time()) - float(idle_seconds)
        try:
            rows = self._conn().execute(
                "SELECT a.user_id, COALESCE(MAX(s.last_used), 0) FROM accounts a"
                " LEFT JOIN sessions s ON s.user_id = a.user_id"
                " WHERE a.demo_at > 0 AND a.demo_at < ?"
                # §852: a dummy friend has no session and goes with its
                # demo, not before it; one whose demo is gone goes alone.
                " AND NOT EXISTS (SELECT 1 FROM demos d JOIN accounts p"
                "   ON p.user_id = d.parent WHERE d.user_id = a.user_id"
                "   AND d.parent != '')"
                " GROUP BY a.user_id", (cutoff,)).fetchall()
        except Exception:
            log.exception("could not read the idle demo accounts")
            return []
        return [r[0] for r in rows if float(r[1] or 0) < cutoff]

    def set_demo_secrets(self, user_id: str, pin: str = "",
                         ttl: float = 900.0, at: float = 0.0) -> str:
        """Keep the demo's exit PIN and mint its hand-off code, which is
        returned once and stored only as a hash. The code opens the demo on
        one device, once, within `ttl` seconds (`claim_demo`)."""
        now = at or time.time()
        code = secrets.token_urlsafe(12)
        self._conn().execute(
            "INSERT INTO demos (user_id, pin_hash, claim_hash, claim_expires)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT(user_id) DO UPDATE SET pin_hash = excluded.pin_hash,"
            " claim_hash = excluded.claim_hash,"
            " claim_expires = excluded.claim_expires",
            (user_id, _token_hash(pin) if pin else "", _token_hash(code), now + ttl))
        return code

    def claim_demo(self, code: str, at: float = 0.0) -> tuple[str, str]:
        """Spend a hand-off code: (session token, user_id) for the demo it
        names, or ("", "") for a code that is unknown, used or too old."""
        if not code:
            return "", ""
        now = at or time.time()
        hashed = _token_hash(code)
        row = self._conn().execute(
            "SELECT user_id FROM demos WHERE claim_hash = ? AND claim_expires > ?",
            (hashed, now)).fetchone()
        if not row:
            return "", ""
        # One use: whoever clears it holds it, so two taps cannot both win.
        cur = self._conn().execute(
            "UPDATE demos SET claim_hash = '', claim_expires = 0"
            " WHERE user_id = ? AND claim_hash = ?", (row[0], hashed))
        if not cur.rowcount or not (self.account(row[0]) or {}).get("demo"):
            return "", ""
        return self.new_session(row[0], now)

    def note_demo_searched(self, user_id: str, at: Optional[float] = None) -> None:
        """This demo has sent its search (§849): from here its Go Deeper may
        write and speak."""
        now = time.time() if at is None else at
        with self._conn() as conn:
            conn.execute("UPDATE demos SET searched_at = ? WHERE user_id = ?"
                         " AND searched_at = 0", (now, user_id))

    def demo_searched(self, user_id: str) -> bool:
        row = self._conn().execute(
            "SELECT searched_at FROM demos WHERE user_id = ?", (user_id,)).fetchone()
        return bool(row and row[0])

    def demo_pin_ok(self, user_id: str, pin: str) -> bool:
        """Whether `pin` ends this demo. A demo started with no PIN is
        ended by anybody holding it."""
        row = self._conn().execute(
            "SELECT pin_hash FROM demos WHERE user_id = ?", (user_id,)).fetchone()
        held = (row[0] if row else "") or ""
        if not held:
            return True
        return hmac.compare_digest(held, _token_hash(pin or ""))

    def demographic_rows(self) -> list:
        """(user_id, birth_date, gender) for every account let into the app
        that has a date of birth - the aggregate totals' people (§415). Read
        in place and never copied anywhere a row per person survives."""
        try:
            return [(r[0], r[1], r[2] or "") for r in self._conn().execute(
                "SELECT user_id, birth_date, gender FROM accounts WHERE "
                "birth_date != '' AND status != 'waitlisted'"
                " AND COALESCE(demo_at, 0) = 0").fetchall()]
        except Exception:
            log.exception("could not read the accounts for the totals")
            return []

    def plan_for(self, user_id: str) -> str:
        """Which plan to stamp on this listener's usage rows.

        **An anonymous listener is "free", not "unknown".** They are a real
        listener costing real money, and a metering report that split them into
        a third bucket would answer "what does a free user cost" with a number
        that excluded most of them.
        """
        account = self.account(user_id) if user_id else None
        return entitlements.normalise((account or {}).get("plan") or "free")

    def user_id_for(self, who: str) -> str:
        """The account an admin means by `who`: a listener id, an email or a
        phone number, or "" when no account matches (§207).

        For `/api/admin/plan`, where an admin names a tester the way they
        know them. Never on a listener's own path: an id is never taken from
        the client there (`_listener`).
        """
        who = " ".join(str(who or "").split()).strip()
        if not who:
            return ""
        if self.account(who):
            return who
        try:
            if "@" in who:
                column, value = "email", clean_email(who)
            else:
                column, value = "phone", clean_phone(who)
        except AuthError:
            return ""
        row = self._conn().execute(
            f"SELECT user_id FROM accounts WHERE {column} = ?", (value,)
        ).fetchone()
        return row[0] if row else ""

    def match_contacts(self, phones, emails, home_code: str = "+1") -> dict:
        """Which accounts a listener's address book reaches: {user_id: index}.

        "Your contacts on FAM" (§665). `phones` and `emails` are what the
        phone's contact picker returned, each paired with the index of the
        contact it came from, so the screen can say "In your contacts as
        Mom" without the server keeping a name. **Nothing posted is stored or
        logged**: the lookup is a read, and what does not match is forgotten
        when this returns.

        A number saved without a country code is read as +1 when `home_code`
        is "+1" (the asker's own number's, or theirs has none) and skipped
        otherwise - for this lookup only. Storing one
        that way was refused (`clean_phone`) because it could make two people
        own one account; matching cannot.
        """
        wanted_phone: dict[str, int] = {}
        wanted_email: dict[str, int] = {}
        for raw, idx in phones:
            digits = re.sub(r"[^\d+]", "", str(raw or ""))[:MAX_PHONE * 2]
            if digits.startswith("00"):
                digits = "+" + digits[2:]
            if digits and not digits.startswith("+"):
                if home_code != "+1":
                    continue
                if len(digits) == 11 and digits.startswith("1"):
                    digits = digits[1:]
                if len(digits) != 10:
                    continue
                digits = "+1" + digits
            try:
                wanted_phone.setdefault(clean_phone(digits), idx)
            except AuthError:
                continue
        for raw, idx in emails:
            try:
                wanted_email.setdefault(clean_email(raw), idx)
            except AuthError:
                continue
        found: dict[str, int] = {}
        conn = self._conn()

        def look(sql: str, wanted: dict[str, int]) -> None:
            keys = list(wanted)
            for start in range(0, len(keys), 400):
                chunk = keys[start:start + 400]
                marks = ",".join("?" for _ in chunk)
                for user_id, value in conn.execute(sql.format(marks=marks), chunk).fetchall():
                    if user_id and value in wanted:
                        found.setdefault(user_id, wanted[value])

        look("SELECT user_id, phone FROM accounts WHERE phone IN ({marks})", wanted_phone)
        look("SELECT user_id, subject FROM identities WHERE provider = 'phone'"
             " AND subject IN ({marks})", wanted_phone)
        look("SELECT user_id, email FROM accounts WHERE email IN ({marks})", wanted_email)
        look("SELECT user_id, LOWER(email) FROM identities WHERE LOWER(email) IN ({marks})",
             wanted_email)
        return found

    def set_plan(self, user_id: str, plan: str) -> str:
        """Move an account between plans. Requires an account: a plan is a
        billing relationship, and there is nobody to bill without one."""
        # Compared against the raw names, not through `normalise` - which is
        # total and would turn a typo into "free" and report success. A caller
        # setting a plan is making a billing decision and has to be told it did
        # not land.
        if plan not in PLANS and plan not in entitlements.LEGACY_TIERS:
            raise AuthError(f"Unknown plan {plan!r}. One of: {', '.join(PLANS)}.")
        plan = entitlements.normalise(plan)
        if not self.account(user_id):
            raise AuthError("That listener has no account, so it has no plan.")
        self._conn().execute("UPDATE accounts SET plan = ? WHERE user_id = ?",
                             (plan, user_id))
        return plan

    def sign_up(self, user_id: str, email: str, password: str,
                phone: str = "", at: float = 0.0,
                waitlisted: bool = False,
                passwordless: bool = False) -> Listener:
        """Attach credentials to the identity this listener already has.

        Deliberately *not* "create a user". The listener exists already - they
        have a history, maybe mixes, maybe echoes - and this claims that
        identity rather than starting a second one beside it. That is why there
        is no migration step anywhere in this module.

        **Email and phone are one account, not two.** The sign-up screen asks
        for both and both are stored on the same row, so either one logs in
        later. This used to be an exclusive choice, which produced the bug
        where filling in the optional number after an address was refused with
        "send either an email address or a phone number, not both" - a rule
        about how the server stored things, told to somebody who was simply
        answering the fields in front of them.

        The number is still *not verified*; nothing here sends an SMS. Storing
        it buys a second way in and a way to reach somebody the day delivery
        exists, and it is not a second factor until then.

        `waitlisted` starts the account on the waitlist whatever
        `new_account_status` says: joining the waitlist is a waitlist join
        even on a server whose gate is off (10.2 packet).

        `passwordless` makes the account with no password at all - the
        waitlist's email-only join (PROBLEMS.md §296). The column holds '',
        as a Google-or-Apple account's does, so `log_in` can never match it
        and `set_password` or a reset (§244) adds the first one later.
        """
        if not user_id:
            raise AuthError("No listener to attach an account to.")
        email = clean_email(email)
        phone = clean_phone(phone) if phone else ""
        stored = "" if passwordless else hash_password(check_password(password))
        now = at or time.time()

        if self.account(user_id):
            raise AuthError("This listener already has an account. Log out first.")
        try:
            self._conn().execute(
                "INSERT INTO accounts (user_id, email, password, created,"
                " last_login, phone, status, waitlist_joined_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, email, stored, now, now, phone,
                 *self._new_status(now, waitlisted)),
            )
        except sqlite3.IntegrityError as exc:
            # Only tells them an identifier is taken, which they can already
            # discover by trying to sign up. Nothing else is disclosed. Which
            # of the two collided is worth saying, because otherwise somebody
            # whose number is already on another account is told to change
            # their email address.
            taken = "phone number" if phone and self._phone_taken(phone) else "email"
            raise AuthError(f"That {taken} is already registered.") from exc
        self._link(user_id, "email", email, email, now)
        if phone:
            self._link(user_id, "phone", phone, email, now)
        return self.listener_of(user_id)

    def _new_status(self, now: float, waitlisted: bool = False) -> tuple[str, float]:
        """(status, waitlist_joined_at) for an account being created now."""
        if waitlisted or self.new_account_status == "waitlisted":
            return "waitlisted", now
        return "active", 0.0

    def _phone_taken(self, phone: str) -> bool:
        row = self._conn().execute(
            "SELECT 1 FROM accounts WHERE phone = ?", (phone,)).fetchone()
        return bool(row)

    def log_in(self, email: str, password: str, at: float = 0.0) -> Listener:
        """Verify credentials. Raises the *same* error either way.

        A different message for "no such email" and "wrong password" turns the
        login form into an account-enumeration oracle.
        """
        now = at or time.time()
        try:
            email = clean_email(email)
        except AuthError:
            # Still pay the hashing cost, so a malformed address is not
            # instantly distinguishable from a real one that failed.
            verify_password(str(password), hash_password("dummy"))
            raise AuthError("That email and password do not match.") from None

        row = self._conn().execute(
            "SELECT user_id, password FROM accounts WHERE email = ?", (email,)
        ).fetchone()
        if not row:
            verify_password(str(password), hash_password("dummy"))
            raise AuthError("That email and password do not match.")
        if not row[1]:
            raise NoPasswordYet(row[0])
        if not verify_password(str(password), row[1]):
            raise AuthError("That email and password do not match.")

        self._conn().execute(
            "UPDATE accounts SET last_login = ? WHERE user_id = ?", (now, row[0])
        )
        return self.listener_of(row[0])

    def signed_in_by_email(self, user_id: str, at: float | None = None):
        """The account a passwordless let-in sign-in reaches (§619): the
        caller (`app.auth_login`) has already decided it may - let in, no
        password, no Google or Apple. Stamps `last_login` as `log_in` does."""
        self._conn().execute(
            "UPDATE accounts SET last_login = ? WHERE user_id = ?",
            (at or time.time(), user_id))
        return self.listener_of(user_id)

    def change_password(self, user_id: str, current: str, new: str) -> None:
        row = self._conn().execute(
            "SELECT password FROM accounts WHERE user_id = ?", (user_id,)
        ).fetchone()
        if not row or not verify_password(str(current), row[0]):
            raise AuthError("That is not your current password.")
        self._conn().execute(
            "UPDATE accounts SET password = ? WHERE user_id = ?",
            (hash_password(check_password(new)), user_id),
        )
        # Every other device is logged out. A password change that leaves old
        # sessions alive does not do the thing people believe it does.
        self.end_all_sessions(user_id)

    # --- password reset (§244) ---------------------------------------------
    #
    # What stops somebody resetting another person's password is that the
    # code goes to the account's own address and nowhere else: knowing an
    # address is not enough, you have to be able to read its mail. Around
    # that, every way of guessing or flooding is bounded:
    #
    # * the code is six random digits from `secrets`, stored only as a keyed
    #   hash, live for RESET_CODE_SECONDS and good for RESET_MAX_ATTEMPTS
    #   wrong tries, after which it is spent;
    # * RESET_MAX_CODES codes per account per RESET_WINDOW_SECONDS, and none
    #   sooner than RESET_RESEND_SECONDS after the last, so requesting new
    #   codes cannot multiply the guesses (5 tries x 5 codes = 25 in 10^6);
    # * every answer is the same whether or not the address has an account,
    #   and a wrong code, an expired one and no code at all read the same;
    # * a successful reset ends every session on the account, as a password
    #   change does, and the owner is told by email that it happened.

    def start_reset(self, email: str, at: float = 0.0) -> Optional[tuple[str, str, str]]:
        """Mint a reset code for the account at `email`.

        Returns (user_id, address, code) to send, or None when nothing should
        be sent - no such account, or the account has asked too often. The
        caller answers the same way in both cases.
        """
        now = at or time.time()
        try:
            email = clean_email(email)
        except AuthError:
            return None
        row = self._conn().execute(
            "SELECT user_id FROM accounts WHERE email = ?", (email,)).fetchone()
        if not row:
            return None
        user_id = row[0]
        live = self._conn().execute(
            "SELECT created, issued, window_start FROM password_resets"
            " WHERE user_id = ?", (user_id,)).fetchone()
        issued, window_start = 1, now
        if live:
            created, prior, started = live
            if now - created < RESET_RESEND_SECONDS:
                return None
            if now - started < RESET_WINDOW_SECONDS:
                if prior >= RESET_MAX_CODES:
                    return None
                issued, window_start = prior + 1, started
        code = f"{secrets.randbelow(10 ** RESET_CODE_DIGITS):0{RESET_CODE_DIGITS}d}"
        self._conn().execute(
            "INSERT INTO password_resets (user_id, code_hash, created, expires,"
            " attempts, issued, window_start) VALUES (?, ?, ?, ?, 0, ?, ?)"
            " ON CONFLICT (user_id) DO UPDATE SET code_hash = excluded.code_hash,"
            " created = excluded.created, expires = excluded.expires,"
            " attempts = 0, issued = excluded.issued,"
            " window_start = excluded.window_start",
            (user_id, _reset_hash(user_id, code), now,
             now + RESET_CODE_SECONDS, issued, window_start))
        return user_id, email, code

    def finish_reset(self, email: str, code: str, new: str,
                     at: float = 0.0) -> Listener:
        """Set a new password if `code` is the live one for `email`.

        One refusal for every failure that is about the code, so the form is
        not an oracle for which addresses have accounts or live codes. The
        password is checked first: a weak one should not spend an attempt.
        """
        now = at or time.time()
        new = check_password(new)
        refused = AuthError("That code is wrong or has expired. Ask for a new one.")
        try:
            email = clean_email(email)
        except AuthError:
            raise refused from None
        digits = "".join(ch for ch in str(code or "") if ch.isdigit())
        row = self._conn().execute(
            "SELECT a.user_id, r.code_hash, r.expires, r.attempts"
            " FROM accounts a JOIN password_resets r ON r.user_id = a.user_id"
            " WHERE a.email = ?", (email,)).fetchone()
        if not row:
            raise refused
        user_id, code_hash, _expires, _attempts = row
        # The attempt is counted before the code is compared, in one
        # conditional UPDATE: checking the count and then adding to it would
        # let guesses sent in parallel all pass the check before any of them
        # added one, and the 5-try limit would be no limit at all.
        spent = self._conn().execute(
            "UPDATE password_resets SET attempts = attempts + 1"
            " WHERE user_id = ? AND attempts < ? AND code_hash != ''"
            " AND expires >= ?", (user_id, RESET_MAX_ATTEMPTS, now))
        if spent.rowcount != 1:
            raise refused
        if not hmac.compare_digest(code_hash, _reset_hash(user_id, digits)):
            raise refused
        # Spent, not deleted: the row keeps the window's count, so a reset
        # followed by another request is still bounded.
        self._conn().execute(
            "UPDATE password_resets SET code_hash = '', expires = 0"
            " WHERE user_id = ?", (user_id,))
        self._conn().execute(
            "UPDATE accounts SET password = ?, last_login = ? WHERE user_id = ?",
            (hash_password(new), now, user_id))
        self.end_all_sessions(user_id)
        return self.listener_of(user_id)

    def why_missing(self, user_id: str) -> dict:
        """What each connection sees of an account a sign-up just wrote but a
        read could not find (§721). `this_connection` is the reading thread's
        own connection, `fresh_connection` a new one opened for the question:
        a row only the fresh one sees means the thread's connection was
        reading an old snapshot; a row neither sees was never written where
        this store reads. Never raises."""
        out = {"user_id": user_id, "path": self.path,
               "thread": threading.current_thread().name}
        try:
            out["this_connection"] = self._conn().execute(
                "SELECT COUNT(*) FROM accounts WHERE user_id = ?",
                (user_id,)).fetchone()[0]
        except Exception as exc:  # noqa: BLE001 - a diagnosis, never a crash
            out["this_connection"] = repr(exc)
        try:
            fresh = store_db.connect(self.path, timeout=5.0, isolation_level=None)
            try:
                out["fresh_connection"] = fresh.execute(
                    "SELECT COUNT(*) FROM accounts WHERE user_id = ?",
                    (user_id,)).fetchone()[0]
                if isinstance(fresh, sqlite3.Connection):
                    out["journal_mode"] = fresh.execute(
                        "PRAGMA journal_mode").fetchone()[0]
            finally:
                fresh.close()
        except Exception as exc:  # noqa: BLE001
            out["fresh_connection"] = repr(exc)
        return out

    def listener_of(self, user_id: str) -> Listener:
        """The Listener for an id, read straight from the account row.

        Used where a session has not been minted yet - the moment after a login
        succeeds, mostly. Everything else resolves through `listener_for`,
        which starts from a token; this one starts from an id that has already
        been proven.
        """
        account = self.account(user_id)
        if not account:
            return Listener(user_id)
        return Listener(user_id, account["email"], account["plan"],
                        account["display_name"], account["phone"], True,
                        account["status"], ambassador=account.get("ambassador", False),
                        demo=account.get("demo", False))

    # --- identities -------------------------------------------------------

    def _link(self, user_id: str, provider: str, subject: str, email: str,
              at: float, private_email: bool = False) -> None:
        """Record that this route reaches this listener. Idempotent."""
        self._conn().execute(
            "INSERT INTO identities (provider, subject, user_id, email,"
            " created, last_login, private_email) VALUES (?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (provider, subject) DO UPDATE SET"
            " last_login = excluded.last_login,"
            # Only fill an email in, never blank one out: Apple sends an
            # address on the first authorization and nothing afterwards, so
            # overwriting on every sign-in would erase it on the second one.
            " email = CASE WHEN excluded.email != '' THEN excluded.email"
            "              ELSE identities.email END,"
            # The relay flag describes the address, so it changes only with it.
            " private_email = CASE WHEN excluded.email != ''"
            "              THEN excluded.private_email ELSE identities.private_email END",
            (provider, subject, user_id, email or "", at, at,
             1 if (email and private_email) else 0),
        )

    def email_private_relay(self, user_id: str) -> bool:
        """Whether this account's email is an Apple relay address (§959,
        D10): Apple's own claim, kept at sign-in, where there is one; the
        address's suffix for accounts made before it was kept. Never raises:
        a store that fails says False, and the address is shown as before."""
        try:
            row = self._conn().execute(
                "SELECT email FROM accounts WHERE user_id = ?", (user_id,)).fetchone()
            email = (row[0] if row else "") or ""
            if not email:
                return False
            if is_relay_address(email):
                return True
            return bool(self._conn().execute(
                "SELECT 1 FROM identities WHERE user_id = ? AND email = ?"
                " AND private_email = 1", (user_id, email)).fetchone())
        except Exception:
            log.exception("could not read the relay flag")
            return False

    def relay_user_ids(self) -> set[str]:
        """Every account whose email is an Apple relay address, by the same
        test as `email_private_relay`: the admin's tags and counts (§959)."""
        rows = self._conn().execute(
            "SELECT a.user_id FROM accounts a WHERE a.email != '' AND"
            " (a.email LIKE ? OR EXISTS (SELECT 1 FROM identities i"
            "  WHERE i.user_id = a.user_id AND i.email = a.email"
            "  AND i.private_email = 1))",
            ("%@" + RELAY_DOMAIN,)).fetchall()
        return {r[0] for r in rows}

    def _fill_display_name(self, user_id: str, display_name: str) -> None:
        """A provider's name for an account that has none (§959, D9): never
        over one somebody already has, typed or sent before."""
        if display_name:
            self._conn().execute(
                "UPDATE accounts SET display_name = ?"
                " WHERE user_id = ? AND display_name = ''",
                (display_name, user_id))

    def identities_for(self, user_id: str) -> list[dict]:
        """Every way into this account. What the settings screen lists, and
        what `unlink_identity` refuses to empty."""
        try:
            rows = self._conn().execute(
                "SELECT provider, subject, email, created, last_login"
                " FROM identities WHERE user_id = ? ORDER BY created",
                (user_id,),
            ).fetchall()
        except Exception:
            log.exception("could not read identities")
            return []
        return [{"provider": r[0],
                 # Never returned in full. A Google or Apple subject is a
                 # stable per-person identifier, and there is no reason for it
                 # to leave the server - it is only here so the screen can tell
                 # two Google links apart.
                 "subject_hint": (r[1][-6:] if r[0] in ("google", "apple") else r[1]),
                 "email": r[2], "created": r[3], "last_login": r[4]}
                for r in rows]

    def keep_provider_token(self, provider: str, subject: str, token: str,
                            client_id: str) -> None:
        """Keep a provider's refresh token beside its identity, so it can be
        revoked later. A newer one replaces an older one."""
        if not token:
            return
        self._conn().execute(
            "UPDATE identities SET token = ?, token_client = ?"
            " WHERE provider = ? AND subject = ?",
            (token, client_id or "", provider, subject))

    def provider_tokens(self, user_id: str, provider: str = "") -> list[tuple[str, str]]:
        """(token, client_id) for every kept refresh token of this account -
        what must be revoked before its identities are deleted."""
        sql = ("SELECT token, token_client FROM identities"
               " WHERE user_id = ? AND token != ''")
        args: tuple = (user_id,)
        if provider:
            sql += " AND provider = ?"
            args += (provider,)
        try:
            rows = self._conn().execute(sql, args).fetchall()
        except Exception:
            log.exception("could not read provider tokens")
            return []
        return [(r[0], r[1]) for r in rows]

    def link_only(self, user_id: str) -> bool:
        """Whether the emailed one-tap link (§950) is this account's only way
        in (§960): an account with an address, no password, no Google or
        Apple, and not a table demo. Its status is not asked: a waitlisted
        account is reached the same way. Never raises: a store that fails
        says False, which links and moves nothing."""
        try:
            row = self._conn().execute(
                "SELECT email, password, COALESCE(demo_at, 0) FROM accounts"
                " WHERE user_id = ?", (user_id,)).fetchone()
            if not row or not (row[0] or "") or (row[1] or "") or row[2]:
                return False
            if self.is_demo(user_id):
                return False
            return not self._conn().execute(
                "SELECT 1 FROM identities WHERE user_id = ?"
                " AND provider IN ('apple', 'google')", (user_id,)).fetchone()
        except Exception:
            log.exception("could not read whether an account is link-only")
            return False

    def made_by_provider(self, user_id: str) -> bool:
        """Whether this account was made by Google or Apple (§960, D13): a
        provider identity and no password. The accounts "Find my account"
        is offered to. Never raises."""
        try:
            row = self._conn().execute(
                "SELECT password FROM accounts WHERE user_id = ?",
                (user_id,)).fetchone()
            if not row or (row[0] or ""):
                return False
            return bool(self._conn().execute(
                "SELECT 1 FROM identities WHERE user_id = ?"
                " AND provider IN ('apple', 'google')", (user_id,)).fetchone())
        except Exception:
            log.exception("could not read how an account was made")
            return False

    def account_for_email(self, email: str) -> str:
        """The account holding this address, or ""."""
        email = clean_email(email) if email else ""
        if not email:
            return ""
        row = self._conn().execute(
            "SELECT user_id FROM accounts WHERE email = ?", (email,)).fetchone()
        return row[0] if row else ""

    def move_identities(self, from_user: str, to_user: str,
                        providers: tuple = ("apple", "google")) -> int:
        """Move these providers' identities - their kept refresh tokens with
        them - from one account to another (§960, D13). What the move from
        an empty Apple account onto the person's older one does; the empty
        account is deleted after, with nothing left on it to revoke."""
        if not from_user or not to_user or from_user == to_user:
            return 0
        marks = ",".join("?" * len(providers))
        cur = self._conn().execute(
            f"UPDATE identities SET user_id = ? WHERE user_id = ?"
            f" AND provider IN ({marks})", (to_user, from_user, *providers))
        return cur.rowcount or 0

    def likely_second_accounts(self, profile_names=None,
                               limit: int = 200) -> list[dict]:
        """Each Apple-made account beside an older account that plausibly
        belongs to the same person (§960; the spec's Q4), for the owner to
        sort out by hand - read-only, nothing is joined. `profile_names` is
        a pair of callables from the social store, or None to leave profile
        names out: names -> {lower(name): [ids]} (`people_named`), and ids
        -> {id: profile name}.

        "same address Apple asserted" is near-certain; the rest are leads."""
        conn = self._conn()
        apple = conn.execute(
            "SELECT i.user_id, i.email, a.created, a.status, a.display_name,"
            " a.referred_by FROM identities i JOIN accounts a"
            " ON a.user_id = i.user_id WHERE i.provider = 'apple'"
            " ORDER BY a.created DESC LIMIT ?", (int(limit),)).fetchall()
        if not apple:
            return []
        named_ids, names_of = (profile_names or (None, None))
        own_names = names_of([r[0] for r in apple]) if names_of else {}
        same_name = named_ids(own_names.values()) if named_ids else {}
        out: list[dict] = []
        seen: set = set()

        def older(where: str, args: tuple, created: float) -> list:
            return conn.execute(
                "SELECT user_id, email, status, created FROM accounts"
                " WHERE created < ? AND " + where, (created, *args)).fetchall()

        for uid, ident_email, created, status, display, referred in apple:
            found: list[tuple[tuple, str]] = []
            if ident_email:
                found += [(r, "same address Apple asserted") for r in older(
                    "lower(email) = lower(?) AND user_id != ?",
                    (ident_email, uid), created)]
            name = (own_names.get(uid) or "").strip().lower()
            for other in (same_name.get(name, []) if name else []):
                if other != uid:
                    found += [(r, "same profile name") for r in older(
                        "user_id = ?", (other,), created)]
            if display:
                found += [(r, "same display name") for r in older(
                    "lower(display_name) = lower(?) AND user_id != ?",
                    (display, uid), created)]
            if referred:
                found += [(r, "same inviter, within a day") for r in older(
                    "referred_by = ? AND user_id != ? AND created > ?",
                    (referred, uid, created - 86400), created)]
            for row, why in found:
                if (uid, row[0]) in seen:
                    continue
                seen.add((uid, row[0]))
                out.append({"apple_account": uid, "apple_status": status,
                            "apple_created": created, "older_account": row[0],
                            "older_email": row[1], "older_status": row[2],
                            "older_created": row[3], "why": why})
        return out[:limit]

    def user_for_identity(self, provider: str, subject: str) -> str:
        row = self._conn().execute(
            "SELECT user_id FROM identities WHERE provider = ? AND subject = ?",
            (provider, subject),
        ).fetchone()
        return row[0] if row else ""

    def sign_in_with(self, provider: str, subject: str, *, email: str = "",
                     display_name: str = "", current_user_id: str = "",
                     at: float = 0.0, private_email: bool = False,
                     email_verified: bool = False) -> tuple[Listener, bool]:
        """Sign in - or sign up - with a verified provider identity.

        Returns (listener, is_new). The caller has already *verified* the
        token; this module never sees one, which keeps the crypto in `oauth.py`
        and the storage here.

        Three cases, and the third is the one with a decision in it:

        1. **Known identity** - log in as that account, whoever is holding the
           current session.
        2. **New identity, current listener already has an account** - link it.
           This is "add Google to my account", and it is why one person can
           have a password and two providers without three sets of history.
        3. **New identity, anonymous listener** - attach an account to the id
           they already have, exactly as `sign_up` does. Their listening so far
           is theirs, rather than being stranded on an id they just left.

        The email is stored **only if no other account holds it**. Linking on a
        matching address would let anyone who can get a provider to assert an
        address take over the account that owns it, and providers differ on how
        hard that is. So the address is a detail here, never a key: the account
        is reached by `(provider, subject)`, which is the only field either
        provider guarantees.

        **One exception** (§960, D12, the owner's yes): Apple, an address
        Apple says it verified (`email_verified`), not a relay address, and
        an existing account holding it whose only way in is the emailed
        one-tap link (`link_only`: no password, no Google or Apple). Then the
        identity is linked to that account and signs in to it. The bar does
        not drop: whoever reads that mailbox can already open the account
        with the link (§950), and Apple has verified the same mailbox. An
        account with a password is left alone - its owner logs in and links
        Apple in Settings - and Google is left out until asked for.

        The name (§959, D9) is the token's, or the one Apple handed the app on
        the first authorization: it names a new account, and an existing one
        only where it has no name yet - never over one somebody chose.
        `private_email` is Apple's claim that `email` is a relay address,
        kept beside it (`email_private_relay`).
        """
        if provider not in PROVIDERS:
            raise AuthError(f"Unknown sign-in provider {provider!r}.")
        subject = str(subject or "").strip()
        if not subject:
            raise AuthError("That sign-in carried no identity.")
        now = at or time.time()
        email = clean_email(email) if email else ""
        display_name = clean_display_name(display_name)

        existing = self.user_for_identity(provider, subject)
        if existing:
            self._link(existing, provider, subject, email, now, private_email)
            self._conn().execute(
                "UPDATE accounts SET last_login = ? WHERE user_id = ?",
                (now, existing))
            self._fill_display_name(existing, display_name)
            return self.listener_of(existing), False

        if not current_user_id:
            raise AuthError("No listener to attach an account to.")

        if not self.account(current_user_id):
            # D12 (§960): the one address that is a key - see the docstring.
            if (provider == "apple" and email and email_verified
                    and not private_email and not is_relay_address(email)):
                match = self.account_for_email(email)
                if match and match != current_user_id and self.link_only(match):
                    self._link(match, provider, subject, email, now, False)
                    self._conn().execute(
                        "UPDATE accounts SET last_login = ? WHERE user_id = ?",
                        (now, match))
                    self._fill_display_name(match, display_name)
                    return self.listener_of(match), False

            taken = bool(email) and bool(self._conn().execute(
                "SELECT 1 FROM accounts WHERE email = ?", (email,)).fetchone())
            self._conn().execute(
                "INSERT INTO accounts (user_id, email, password, created,"
                " last_login, display_name, status, waitlist_joined_at)"
                " VALUES (?, ?, '', ?, ?, ?, ?, ?)",
                (current_user_id, "" if taken else email, now, now, display_name,
                 *self._new_status(now)),
            )
        else:
            self._fill_display_name(current_user_id, display_name)
        self._link(current_user_id, provider, subject, email, now, private_email)
        return self.listener_of(current_user_id), True

    def unlink_identity(self, user_id: str, provider: str) -> int:
        """Remove a sign-in route, unless it is the last way in.

        The refusal is the point. An account whose only identity is Apple, with
        no password set, becomes unreachable the moment that link is dropped -
        and it would look like it worked.
        """
        rows = self.identities_for(user_id)
        has_password = bool((self._conn().execute(
            "SELECT password FROM accounts WHERE user_id = ?",
            (user_id,)).fetchone() or [""])[0])
        remaining = [r for r in rows if r["provider"] != provider]
        if not remaining and not has_password:
            raise AuthError(
                "That is the only way into this account. Add another sign-in "
                "method, or set a password, before removing it.")
        cur = self._conn().execute(
            "DELETE FROM identities WHERE user_id = ? AND provider = ?",
            (user_id, provider))
        return cur.rowcount or 0

    # --- phone ------------------------------------------------------------

    def sign_up_phone(self, user_id: str, phone: str, password: str,
                      at: float = 0.0) -> Listener:
        """The same attach-to-the-id-they-have as `sign_up`, keyed on a number.

        **The number is not verified.** Nothing here sends an SMS, so this
        proves possession of a password and no more - a phone number is an
        identifier, not a second factor, until something delivers a code to it.
        `ACCOUNTS.md` says so out loud, and the sign-up screen must too, on the
        same reasoning that made the missing password reset a stated gap rather
        than a surprise.
        """
        if not user_id:
            raise AuthError("No listener to attach an account to.")
        phone = clean_phone(phone)
        password = check_password(password)
        now = at or time.time()
        if self.account(user_id):
            raise AuthError("This listener already has an account. Log out first.")
        try:
            self._conn().execute(
                "INSERT INTO accounts (user_id, email, password, created,"
                " last_login, phone, status, waitlist_joined_at)"
                " VALUES (?, '', ?, ?, ?, ?, ?, ?)",
                (user_id, hash_password(password), now, now, phone,
                 *self._new_status(now)),
            )
        except sqlite3.IntegrityError as exc:
            raise AuthError("That phone number is already registered.") from exc
        self._link(user_id, "phone", phone, "", now)
        return self.listener_of(user_id)

    def log_in_phone(self, phone: str, password: str, at: float = 0.0) -> Listener:
        """As `log_in`, with the same single error for every failure."""
        now = at or time.time()
        try:
            phone = clean_phone(phone)
        except AuthError:
            verify_password(str(password), hash_password("dummy"))
            raise AuthError("That number and password do not match.") from None

        row = self._conn().execute(
            "SELECT user_id, password FROM accounts WHERE phone = ?", (phone,)
        ).fetchone()
        if not row or not row[1] or not verify_password(str(password), row[1]):
            # `not row[1]` is an account with no password - one created with
            # Google or Apple. It must cost the same time and give the same
            # message as a wrong password, or the response distinguishes "this
            # account exists and uses Apple" for anyone who asks.
            verify_password(str(password), hash_password("dummy"))
            raise AuthError("That number and password do not match.")
        self._conn().execute(
            "UPDATE accounts SET last_login = ? WHERE user_id = ?", (now, row[0]))
        return self.listener_of(row[0])

    # --- settings ---------------------------------------------------------

    def update_profile(self, user_id: str, *, display_name: Optional[str] = None,
                       email: Optional[str] = None,
                       phone: Optional[str] = None,
                       birth_date: Optional[str] = None,
                       gender: Optional[str] = None) -> dict:
        """Change what the account says about itself.

        Only the fields that were passed. `None` means "leave it alone" and an
        empty string means "remove it", which are different requests and would
        be the same one if absence were spelled `""`.
        """
        account = self.account(user_id)
        if not account:
            raise AuthError("That listener has no account.")

        sets, values = [], []
        if display_name is not None:
            sets.append("display_name = ?")
            values.append(clean_display_name(display_name))
        if email is not None:
            sets.append("email = ?")
            values.append(clean_email(email) if email else "")
        if phone is not None:
            sets.append("phone = ?")
            values.append(clean_phone(phone) if phone else "")
        if birth_date is not None:
            sets.append("birth_date = ?")
            values.append(clean_birth_date(birth_date))
        if gender is not None:
            sets.append("gender = ?")
            values.append(clean_gender(gender))
        if not sets:
            return account

        # Removing the last way in is refused here for the same reason
        # `unlink_identity` refuses it: an account nobody can reach is a
        # deletion that does not say it deleted anything.
        wanted_email = values[sets.index("email = ?")] if "email = ?" in sets else account["email"]
        wanted_phone = values[sets.index("phone = ?")] if "phone = ?" in sets else account["phone"]
        others = [i for i in self.identities_for(user_id)
                  if i["provider"] in ("google", "apple")]
        if not wanted_email and not wanted_phone and not others:
            raise AuthError("Removing that would leave no way to sign in.")

        values.append(user_id)
        try:
            self._conn().execute(
                f"UPDATE accounts SET {', '.join(sets)} WHERE user_id = ?",
                tuple(values))
        except sqlite3.IntegrityError as exc:
            raise AuthError("That email or phone number is already registered.") from exc

        # Keep the identity rows in step, so "how do I get back in" and "what
        # does my profile say" cannot drift apart.
        now = time.time()
        if email is not None and wanted_email:
            self._conn().execute(
                "DELETE FROM identities WHERE user_id = ? AND provider = 'email'",
                (user_id,))
            self._link(user_id, "email", wanted_email, wanted_email, now)
        if phone is not None and wanted_phone:
            self._conn().execute(
                "DELETE FROM identities WHERE user_id = ? AND provider = 'phone'",
                (user_id,))
            self._link(user_id, "phone", wanted_phone, "", now)
        return self.account(user_id)

    def set_password(self, user_id: str, new: str) -> None:
        """Set a password where there was none - the Google-or-Apple account
        adding a second way in. Separate from `change_password`, which requires
        the current one and would be impossible to satisfy here."""
        stored = hash_password(check_password(new))
        # One conditional UPDATE (§571): two "first" passwords sent at once
        # cannot both land, because only the one that finds '' writes.
        cur = self._conn().execute(
            "UPDATE accounts SET password = ? WHERE user_id = ? AND password = ''",
            (stored, user_id))
        if cur.rowcount:
            return
        row = self._conn().execute(
            "SELECT 1 FROM accounts WHERE user_id = ?", (user_id,)).fetchone()
        if not row:
            raise AuthError("That listener has no account.")
        raise AuthError("This account already has a password. Change it instead.")

    # --- sessions the listener can see ------------------------------------

    def sessions_for(self, user_id: str, current_token: str = "",
                     at: float = 0.0) -> list[dict]:
        """Where this account is signed in. No token is returned, only its
        age - a list of live credentials is not something to hand back over
        the wire, even to their owner."""
        now = at or time.time()
        try:
            rows = self._conn().execute(
                "SELECT token_hash, created, last_used, expires FROM sessions"
                " WHERE user_id = ? AND expires > ? ORDER BY last_used DESC",
                (user_id, now),
            ).fetchall()
        except Exception:
            log.exception("could not list sessions")
            return []
        current = _token_hash(current_token) if current_token else ""
        return [{"created": r[1], "last_used": r[2], "expires": r[3],
                 "current": bool(current) and r[0] == current}
                for r in rows]

    def end_other_sessions(self, user_id: str, keep_token: str) -> int:
        """"Sign out everywhere else." Keeps the one asking, which is the
        difference between this and `end_all_sessions` and the reason both
        exist: a password change should log this device out too."""
        cur = self._conn().execute(
            "DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
            (user_id, _token_hash(keep_token) if keep_token else ""))
        return cur.rowcount or 0

    # --- deletion ---------------------------------------------------------

    def delete_account(self, user_id: str) -> dict:
        """Erase the credentials, the identities and every session.

        This is the *credential* half of deleting a listener. The rest of what
        FAM knows about them lives in the other stores, and `app.py` walks them
        all - see `erase_listener` there, which is the whole operation and the
        one an endpoint should call.

        Deliberately unconditional: it does not ask for a password. The caller
        has already proved it is them by holding the session, and an account
        created with Sign in with Apple has no password to ask for - a
        confirmation step that only some accounts can satisfy is a deletion
        route that only some accounts have.
        """
        account = self.account(user_id) or {}
        identities = len(self.identities_for(user_id))
        sessions = self.end_all_sessions(user_id)
        self._conn().execute("DELETE FROM identities WHERE user_id = ?", (user_id,))
        self._conn().execute("DELETE FROM password_resets WHERE user_id = ?",
                             (user_id,))
        # Their ambassador code stays on the admin's list, spent: unheld,
        # revoked, its entered date kept - a code is used once, so a deleted
        # account never frees it for somebody else (§648).
        self._conn().execute("UPDATE ambassadors SET user_id = '',"
                             " revoked_at = CASE WHEN revoked_at = 0 THEN ? ELSE revoked_at END"
                             " WHERE user_id = ?", (time.time(), user_id))
        self._conn().execute("DELETE FROM demos WHERE user_id = ?", (user_id,))
        cur = self._conn().execute("DELETE FROM accounts WHERE user_id = ?",
                                   (user_id,))
        self.forget_demo_ids()
        return {"account": bool(cur.rowcount), "identities": identities,
                "sessions": sessions, "email": account.get("email", "")}
