"""Recovery (beta-invite-onboarding-spec.md, phase 3).

One reminder email a day after being let in, to anybody who has not opened
the app, sent once; and the waitlist admin's funnel: each let-in account's
furthest step, each unclaimed invite visit's, the headline measure and its
baseline. Also the let-in email's sign-in step, which since phase 2 names
the iPhone app's own first screen.
"""
from __future__ import annotations

import os
import sys
import time

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import topics as topics_mod
import waitlist as waitlist_mod
import waitlist_notify
from test_entry_phase2 import PASSWORD, _signed_in, world  # noqa: F401 - the fixture

HOUR = 3600.0


def _let_in(world, handle, at, notify=True, email=True):
    """An account that joined the line and was let in at `at`."""
    acc = world.ACCOUNTS
    acc.new_account_status = "waitlisted"
    acc.sign_up(handle, f"{handle}@fam.test" if email else "", PASSWORD, at=at - 10 * HOUR)
    world.SOCIAL.set_person(handle, handle.title(), handle)
    # Making the profile stamps `last_seen`; these accounts have not been
    # seen since, unless a test says so.
    world.SOCIAL._conn().execute("UPDATE people SET last_seen = 0 WHERE user_id = ?", (handle,))
    world.WAITLIST.grant([handle], at=at, notify=notify)
    return handle


@pytest.fixture
def mailbox(world, monkeypatch):
    sent = []
    monkeypatch.setattr(waitlist_notify.mail, "send",
                        lambda to, subject, body, html="": sent.append((to, subject, html)) or True)
    monkeypatch.setattr(waitlist_notify.sms, "send", lambda *a, **k: True)
    return sent


def _drain(world):
    return world._drain_notices("https://fam.test", "https://fam.test/app")


# --- who is reminded -------------------------------------------------------

def test_one_reminder_a_day_after_being_let_in(world, mailbox):
    then = time.time() - 30 * HOUR
    _let_in(world, "ann", at=then)
    _drain(world)  # the let-in email
    assert [s for _, s, _ in mailbox] == [waitlist_notify.SUBJECT]
    # Not yet a day.
    assert world._queue_reminders(now=then + 5 * HOUR) == 0
    # A day on: queued once, sent once, and never again.
    assert world._queue_reminders() == 1
    assert world._queue_reminders() == 0
    _drain(world)
    assert [s for _, s, _ in mailbox][1:] == [waitlist_notify.REMINDER_SUBJECT]
    assert world._queue_reminders(now=then + 50 * HOUR) == 0
    assert world.WAITLIST.reminders()["ann"]["state"] == "sent"


def test_nobody_who_got_going_is_reminded(world, mailbox, monkeypatch):
    now = time.time()
    _let_in(world, "opened", at=now)
    world.FIRST_RUN.stamp("opened", "opened", at=now + HOUR)
    _let_in(world, "listened", at=now)
    world.FIRST_RUN.stamp("listened", "listen_started", at=now + HOUR)
    _let_in(world, "signedin", at=now - 2 * HOUR)
    world.ACCOUNTS._conn().execute(
        "UPDATE accounts SET access_granted_at = ? WHERE user_id = 'signedin'",
        (time.time() - HOUR,))

    _signed_in("signedin@fam.test")  # a sign-in since the grant (the web counts)
    _let_in(world, "seen", at=now)
    world.SOCIAL.seen("seen", at=now + HOUR)
    _let_in(world, "banned", at=now)
    monkeypatch.setattr(world.MODERATION, "is_suspended", lambda u: u == "banned")
    # An admin let in at sign-up was never sent the let-in email.
    _let_in(world, "admin", at=now, notify=False)
    # Let in long ago: a first deploy emails nobody from the past.
    _let_in(world, "old", at=now - 9 * 24 * HOUR)
    _let_in(world, "stalled", at=now)
    _drain(world)  # the let-in emails
    assert world._queue_reminders(now=now + 25 * HOUR) == 1
    assert set(world.WAITLIST.reminders()) == {"stalled"}


def test_the_reminder_is_asked_again_before_it_is_sent(world, mailbox):
    _let_in(world, "ann", at=time.time() - 30 * HOUR)
    _drain(world)
    assert world._queue_reminders() == 1
    # She opens the app before the drain comes round.
    world.FIRST_RUN.stamp("ann", "opened")
    _drain(world)
    assert waitlist_notify.REMINDER_SUBJECT not in [s for _, s, _ in mailbox]
    assert world.WAITLIST.reminders()["ann"]["state"] == "skipped"
    # A skip is no error on the admin page's notices.
    assert world.WAITLIST.outbox_summary(waitlist_mod.NOTIFY_ACTIONS)["refused"] == 0


# --- what it says ----------------------------------------------------------

def test_the_reminder_shows_the_steps_and_the_apps_first_screen():
    install = waitlist_notify.install_link("https://fam.test", "C1")
    page = waitlist_notify.reminder_html("<b>Ann</b>", "https://fam.test/claim/C1",
                                         "https://fam.test/app", True, "", install)
    text = waitlist_notify.reminder_body("Ann", "https://fam.test/claim/C1",
                                         "https://fam.test/app", True, "", install)
    for body in (page, text):
        assert install in body
        # The free month is said, never claimed (§950).
        assert "nothing to claim" in body and "claim it here" not in body
        assert "yesterday" not in body
    assert "&lt;b&gt;Ann" in page and "<b>Ann</b>" not in page
    assert "Continue with Apple</div>" in page and "Log in with email</div>" in page
    assert "Log In &larr; tap here" not in page
    assert "Continue with Apple or Log in with email" in text
    # With no iPhone link it names no iPhone app.
    web = waitlist_notify.reminder_html("", "L", "https://fam.test/app", True)
    assert "iPhone" not in web and "Log In &larr; tap here" in web


def test_the_let_in_email_names_the_apps_first_screen():
    install = waitlist_notify.install_link("https://fam.test", "C1")
    text = waitlist_notify.email_body("Ann", "L", "https://fam.test/app", 0, True, "", install)
    assert "Continue with Apple or Log in with email" in text
    assert "Log In at the top right" not in text.split("Not on an iPhone?")[0]
    # An account that joined with the email alone is signed in by the link
    # (§950): the email alone no longer signs in, so nothing says to type it.
    text = waitlist_notify.email_body("Ann", "L", "https://fam.test/app", 0, False, "", install)
    assert "already signed in" in text and "Open FAM:\nL" in text
    assert "leave the password empty" not in text and "Log in with email" not in text


def test_the_reminder_for_an_email_only_account_is_the_link_950():
    install = waitlist_notify.install_link("https://fam.test", "C1")
    for tf, inst in (("https://tf.test/x", ""), ("", install), ("", "")):
        page = waitlist_notify.reminder_html("", "https://fam.test/claim/C1",
                                             "https://fam.test/app", False, tf, inst)
        text = waitlist_notify.reminder_body("", "https://fam.test/claim/C1",
                                             "https://fam.test/app", False, tf, inst)
        assert 'href="https://fam.test/claim/C1"' in page
        for body in (page, text):
            assert "already signed in" in body
            assert "leave the password empty" not in body


# --- the admin's funnel ----------------------------------------------------

def test_the_funnel_shows_each_furthest_step(world, mailbox, monkeypatch, tmp_path):
    monkeypatch.setattr(world, "_require_admin", lambda request: None)
    events = topics_mod.EventStore(str(tmp_path / "events.db"))
    monkeypatch.setattr(world, "EVENTS", events)
    now = time.time()
    # Before the stamps began: let in, then played (the baseline).
    _let_in(world, "early", at=now - 100 * HOUR)
    events.record(topics_mod.Event("early", "play", "", "q", "", at=now - 98 * HOUR))
    _let_in(world, "early2", at=now - 100 * HOUR)
    # Since: one opened the app and listened, one has done nothing.
    _let_in(world, "ann", at=now - 10 * HOUR)
    world.FIRST_RUN.stamp("ann", "opened", at=now - 8 * HOUR)
    world.FIRST_RUN.stamp("ann", "listen_started", at=now - 6 * HOUR)
    _let_in(world, "bob", at=now - 9 * HOUR)
    # An invite opened and never claimed.
    world.INVITES.opened("CODE", "ann", device="iphone", browser="safari")

    # The stamps began 50 hours ago.
    monkeypatch.setattr(world.FIRST_RUN, "since", lambda: now - 50 * HOUR)
    body = TestClient(world.app).get("/api/admin/waitlist/funnel").json()
    head = body["headline"]
    assert (head["let_in"], head["app_opened"], head["listen_started"]) == (2, 1, 1)
    assert head["listen_pct"] == 50 and head["median_hours"] == 4.0
    base = body["baseline"]
    assert (base["let_in"], base["played"], base["played_pct"], base["median_hours"]) == (2, 1, 50, 2.0)
    rows = {r["name"] or r["kind"]: r for r in body["rows"]}
    assert rows["Ann"]["furthest"] == "listen_started"
    assert rows["Bob"]["furthest"] == "let_in" and not rows["Bob"]["untracked"]
    assert rows["Early"]["untracked"]
    visit = rows["visit"]
    assert visit["furthest"] == "invite_opened" and visit["inviter"] == "@ann"
    assert visit["device"] == "iphone"


def test_the_funnel_is_admin_only(world):
    assert TestClient(world.app).get("/api/admin/waitlist/funnel").status_code == 404


def test_the_stamps_start_is_written_once(tmp_path):
    import accounts as accounts_mod
    import invites as invites_mod
    acc = accounts_mod.AccountStore(str(tmp_path / "a.db"))
    acc._conn().execute("CREATE TABLE first_run (user_id TEXT PRIMARY KEY,"
                        " opened_at REAL NOT NULL DEFAULT 0,"
                        " listen_started_at REAL NOT NULL DEFAULT 0,"
                        " listen_completed_at REAL NOT NULL DEFAULT 0)")
    # A deployment that stamped before `since` was kept: its first stamp.
    acc._conn().execute("INSERT INTO first_run VALUES ('u', 0, 500, 900)")
    store = invites_mod.FirstRun(acc)
    assert store.since() == 500
    store.stamp("v", "opened", at=100)
    assert invites_mod.FirstRun(acc).since() == 500


def test_no_reminder_before_the_let_in_email_has_gone(world, mailbox, monkeypatch):
    _let_in(world, "ann", at=time.time() - 30 * HOUR)
    # Mail is down: the let-in email is still waiting to be retried.
    monkeypatch.setattr(waitlist_notify.mail, "send", lambda *a, **k: False)
    _drain(world)
    assert world._queue_reminders() == 0
    monkeypatch.setattr(waitlist_notify.mail, "send", lambda *a, **k: True)
    world.ACCOUNTS._conn().execute("UPDATE waitlist_outbox SET next_at = 0")
    _drain(world)
    assert world._queue_reminders() == 1


def test_a_reminder_for_an_account_no_longer_in_is_skipped_not_sent(world, mailbox):
    _let_in(world, "ann", at=time.time() - 30 * HOUR)
    _drain(world)
    assert world._queue_reminders() == 1
    world.ACCOUNTS._conn().execute(
        "UPDATE accounts SET status = 'waitlisted' WHERE user_id = 'ann'")
    _drain(world)
    assert world.WAITLIST.reminders()["ann"]["state"] == "skipped"
    assert waitlist_notify.REMINDER_SUBJECT not in [s for _, s, _ in mailbox]
