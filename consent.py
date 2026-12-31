"""Asking before a listener's own words go to a third-party AI.

App Store guideline 5.1.2(i), since November 2025: an app must say, in the
app, where personal data is shared with a third-party AI, and get an explicit
yes before it goes. FAM sends a typed (or spoken) question, an attachment and
a Go Deeper question to Anthropic's API to write the episode. Those are the
listener's own words. Everything else FAM plays - a myFAM or DailyFAM tile, a
Trending story, an Explore replay - was written from FAM's own questions and
carries nothing of the person tapping it, so it needs no answer.

Three rules.

**The answer is the server's, keyed on the listener id**, guest or account,
because the server is what sends the words. A client asks once and posts the
answer; every client reads it back from `/api/consent`.

**The answer is kept with what was asked.** `VERSION` names the wording in
`AI_NOTICE`; a yes to an older wording is not a yes to a newer one, so
changing what is sent or who receives it means a new version and asking
again. A no is kept too, so withdrawing is as easy as agreeing.

**It costs no latency.** The question is asked once, before a first search,
never in front of an episode; the check on the generation path is a lookup in
memory after the first read.
"""
from __future__ import annotations

import sqlite3

import db as store_db
import threading
import time
from typing import Optional

from paths import data_path

#: What a listener can say yes to, each asked and kept on its own:
#:   ai    - their words going to the AI provider (5.1.2(i));
#:   terms - the Terms and the Privacy Policy, agreed with a checkbox at
#:           sign-up (clickwrap, §228) and again whenever they change.
#:   demographics - being counted, by age group, gender and region, in the
#:           totals of what groups of listeners hear (§411). **On by
#:           default** (the owner, §410): finishing the activation step, which
#:           shows `DEMOGRAPHICS_NOTICE`, records a yes; Settings' switch
#:           records a no. Only a yes to the current version is counted.
AI = "ai"
TERMS = "terms"
DEMOGRAPHICS = "demographics"
SCOPES = (AI, TERMS, DEMOGRAPHICS)

#: Bump when `DEMOGRAPHICS_NOTICE` changes what is counted or what for.
#: A bump stops counting everyone whose yes is to the old wording until they
#: say yes again: the activation step is not shown again and records a yes
#: only when none is held (§417). Showing the new notice is work of its own.
DEMOGRAPHICS_VERSION = 1

#: The activation screen's notice (docs/ACTIVATION_PRIVACY_DRAFT.md, the
#: wording the owner approved on 2026-11-03).
DEMOGRAPHICS_NOTICE = {
    "body": ("We use your age group, gender and region only to count what groups "
             "of listeners hear, in groups of at least 100 people. You are never "
             "picked out, and none of it is shown to anyone or sent to anyone. "
             "You can turn this off in Settings."),
    "switch": "Count me in FAM's totals",
    "privacy_url": "/privacy",
}

#: Bump when /terms or /privacy change in a way people must agree to again;
#: everybody signed in is asked once more (the web's `checkTerms`).
#: 2 (§295): the terms rewritten in full - AI, sharing, licences, arbitration.
TERMS_VERSION = 2

#: How many answers are held in memory before the map is dropped and read
#: again from disk; the lookup is a primary-key read either way.
CACHE_LIMIT = 50_000

#: Bump when `AI_NOTICE` changes what is sent or who receives it.
#: 2 (§258): the search goes to Parallel and Perplexity.
VERSION = 2

#: Who writes the episode from the words. Named in the notice because
#: 5.1.2(i) asks for the third party to be identified, not described. The
#: notice also names the search vendors, which receive the search the brief
#: writes from them (`research.py`) - PROBLEMS.md §223; Parallel and
#: Perplexity since §258.
PROVIDER = "Anthropic"

#: The model vendors `AI_NOTICE` names, as `agents/models.py` spells a
#: vendor (`vendor:model-id`). An agent request that carries a listener's
#: words is refused for any vendor not here, in code, before it is sent
#: (§347). Adding one is a new wording, a new `VERSION` and everybody asked
#: again - never a line here alone. The search vendors are not model
#: vendors: they receive a search, never the words.
MODEL_VENDORS = ("anthropic",)


def covers(vendor: str) -> bool:
    """Whether the consent listeners give names `vendor` as a receiver of
    their words."""
    return (vendor or "").strip().lower() in MODEL_VENDORS


#: What the listener is shown, in one place, so every client says the same
#: thing and the stored version always refers to these words.
AI_NOTICE = {
    "title": "FAM writes your episodes with AI",
    "body": ("To write an episode for something you ask, FAM sends what you "
             "type, say or attach, with the date and time where you are, to "
             "Anthropic, whose Claude model writes it, and a search drawn from "
             "it to Parallel and Perplexity to find sources. A suggestion "
             "about where you live "
             "sends the place you set. Anthropic does not use any of it to "
             "train its models. Your name, email and account are never sent."),
    "unaffected": ("Without this you can still listen to myFAM, DailyFAM and "
                   "Explore, which FAM writes ahead from its own questions."),
    "allow": "Allow",
    "decline": "Not now",
}


#: Added to `AI_NOTICE` before its last sentence, from `MISTRAL_NOTICE=1` on
#: (§1010): Mistral reads the finished words aloud. The owner switched it on
#: 2026-12-31 (§1014). It is not a model vendor above, because it is sent an
#: episode's words and never the listener's own.
MISTRAL_SENTENCE = ("Mistral reads the finished episode aloud, and may keep its words and "
                    "use them to improve its services{private}. ")
#: What is said of what is private, by `told_of_mistral`. Said either way: people
#: were told "never" for a while, and leaving that out would not tell them.
MISTRAL_ON_PRIVATE = {1: ", but is never sent a private search or a file",
                      2: ", private searches and attached files included"}


def told_of_mistral() -> int:
    """0 before listeners are told about Mistral; 1 once they are; 2 once it is
    also sent what is private. Each is a new wording, so everybody is asked
    again (`current_version`). Switched on without the notice, it is told anyway."""
    from mistral_voice import for_listeners, settings

    if not (settings.mistral_notice or for_listeners()):
        return 0
    return 2 if settings.mistral_private else 1


def ai_notice() -> dict:
    """What the listener is shown now."""
    told = told_of_mistral()
    if not told:
        return AI_NOTICE
    said = MISTRAL_SENTENCE.format(private=MISTRAL_ON_PRIVATE[told])
    last = "Your name, email"
    return {**AI_NOTICE, "body": AI_NOTICE["body"].replace(last, said + last, 1)}


class ConsentStore:
    def __init__(self, path: Optional[str] = None) -> None:
        self.path = data_path("CONSENT_DB", "consent.db", path)
        self._local = threading.local()
        self._cache: dict[tuple[str, str], Optional[dict]] = {}
        self._lock = threading.Lock()
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS consents (
                       user_id  TEXT NOT NULL,
                       scope    TEXT NOT NULL,
                       version  INTEGER NOT NULL,
                       allowed  INTEGER NOT NULL,
                       at       REAL NOT NULL,
                       client   TEXT NOT NULL DEFAULT '',
                       PRIMARY KEY (user_id, scope)
                   )""")

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = store_db.connect(self.path, timeout=5.0, isolation_level=None)
            store_db.use_wal(conn)
            self._local.conn = conn
        return conn

    def get(self, user_id: str, scope: str = AI) -> Optional[dict]:
        """The stored answer, or None when this listener was never asked."""
        if not user_id:
            return None
        key = (user_id, scope)
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        row = self._conn().execute(
            "SELECT version, allowed, at FROM consents WHERE user_id = ? AND scope = ?",
            (user_id, scope)).fetchone()
        answer = (None if row is None else
                  {"version": int(row[0]), "allowed": bool(row[1]), "at": float(row[2])})
        with self._lock:
            # Bounded (§226): a guest session that never answered is not
            # remembered at all, and the whole map is dropped past a size
            # rather than growing with every session ever minted.
            if answer is not None:
                if len(self._cache) >= CACHE_LIMIT:
                    self._cache.clear()
                self._cache[key] = answer
        return answer

    def given(self, user_id: str, scope: str = AI) -> bool:
        """A yes to the current wording of `scope`."""
        answer = self.get(user_id, scope)
        return bool(answer and answer["allowed"]
                    and answer["version"] >= current_version(scope))

    def record(self, user_id: str, allowed: bool, *, scope: str = AI,
               version: int = VERSION, client: str = "") -> dict:
        if scope not in SCOPES:
            raise ValueError("Unknown consent: %r." % scope)
        if not user_id:
            raise ValueError("No listener to record an answer for.")
        now = time.time()
        self._conn().execute(
            "INSERT INTO consents (user_id, scope, version, allowed, at, client)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(user_id, scope) DO UPDATE SET version = excluded.version,"
            " allowed = excluded.allowed, at = excluded.at, client = excluded.client",
            (user_id, scope, int(version), 1 if allowed else 0, now, client[:80]))
        answer = {"version": int(version), "allowed": bool(allowed), "at": now}
        with self._lock:
            if len(self._cache) >= CACHE_LIMIT:
                self._cache.clear()
            self._cache[(user_id, scope)] = answer
        return answer

    def allowed_users(self, scope: str) -> set:
        """Every listener with a yes to `scope`'s current wording (§415: who
        the totals may count)."""
        rows = self._conn().execute(
            "SELECT user_id FROM consents WHERE scope = ? AND allowed = 1 "
            "AND version >= ?", (scope, current_version(scope))).fetchall()
        return {r[0] for r in rows}

    def forget(self, user_id: str) -> int:
        """Account deletion (`app.erase_listener`)."""
        cur = self._conn().execute("DELETE FROM consents WHERE user_id = ?", (user_id,))
        with self._lock:
            for key in [k for k in self._cache if k[0] == user_id]:
                del self._cache[key]
        return cur.rowcount or 0


def current_version(scope: str) -> int:
    """The wording a yes must be to. Read at call time, so a bump applies at once."""
    if scope == DEMOGRAPHICS:
        return DEMOGRAPHICS_VERSION
    return (TERMS_VERSION if scope == TERMS else VERSION) + told_of_mistral()


def describe_demographics(answer: Optional[dict]) -> dict:
    """The `/api/consent` block for being counted (§411): whether this
    listener has been shown the notice (`asked`), and whether they are counted
    now (`counted` - a yes to the current version)."""
    return {
        "scope": DEMOGRAPHICS,
        "version": DEMOGRAPHICS_VERSION,
        "notice": DEMOGRAPHICS_NOTICE,
        "asked": answer is not None,
        "counted": bool(answer and answer["allowed"]
                        and answer["version"] >= DEMOGRAPHICS_VERSION),
        "at": answer["at"] if answer else None,
    }


def describe_terms(answer: Optional[dict]) -> dict:
    """The `/api/consent` block for the terms: whether this listener has
    agreed to the current Terms and Privacy Policy, and where they are."""
    return {
        "scope": TERMS,
        "version": current_version(TERMS),
        "accepted": bool(answer and answer["allowed"]
                         and answer["version"] >= current_version(TERMS)),
        "accepted_version": answer["version"] if answer else None,
        "at": answer["at"] if answer else None,
        "terms_url": "/terms",
        "privacy_url": "/privacy",
    }


def describe(answer: Optional[dict]) -> dict:
    """The `/api/consent` block for the AI scope."""
    return {
        "scope": AI,
        "provider": PROVIDER,
        "version": current_version(AI),
        "notice": ai_notice(),
        "asked": answer is not None,
        "given": bool(answer and answer["allowed"] and answer["version"] >= current_version(AI)),
        "answered_version": answer["version"] if answer else None,
        "at": answer["at"] if answer else None,
    }
