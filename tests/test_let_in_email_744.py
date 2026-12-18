"""§744, the owner 12.3: the let-in email "is also very confusing and should
be more enthusiastic and have more clear directions on how to download
TestFlight and the app" - a drawn version beside the text, three steps with
a picture of what to tap and one button each, and Log In named over Get
Started (a tester made a second account from the web door)."""
from __future__ import annotations

import email

import mail
import waitlist_notify as W

TF = "https://testflight.apple.com/join/AbCd1234"
CLAIM = "https://familiarize.net/claim/abc"
HOME = "https://familiarize.net/app"


def test_the_drawn_email_has_three_steps_each_with_its_button():
    # An account with a password, Google or Apple: Log In, as it joined.
    page = W.email_html("Sam", CLAIM, HOME, 0, True, TF)
    assert "You&rsquo;re in!" in page and "Hi Sam!" in page
    one, two, three = (page.index(t) for t in
                       ("Get TestFlight</td>", "Join the FAM beta</td>", "Open FAM and log in</td>"))
    assert one < two < three
    # Each button goes where its step says, in the order of the steps.
    assert page.index(f'href="{W.TESTFLIGHT_APP}"') < page.index(f'href="{TF}"') < page.index(f'href="{HOME}"')
    # What to tap, drawn - never an image, so nothing is held back or fetched.
    assert "<img" not in page and "url(" not in page
    for tap in (">Get<", ">Accept<", ">Install<"):
        assert tap in page
    # The app's first screen since phase 2 of the beta invite spec (§922):
    # Continue with Apple and Log in with email, no Log In at the top right.
    assert "Continue with Apple</div>" in page and "Log in with email</div>" in page
    assert "Log In &larr; tap here" not in page
    assert "not Get Started" in page
    assert "/app/app" not in page


def test_an_email_only_account_taps_one_button_and_is_in_950():
    """§950 (the owner 12.16): the last step's button is the let-in link,
    which opens the app signed in - no Log In, no empty password."""
    page = W.email_html("Sam", CLAIM, HOME, 0, False, TF)
    three = page.index("Open FAM</td>")
    assert page.index(f'href="{TF}"') < three < page.index(f'href="{CLAIM}"')
    assert "already signed in" in page and "no password needed" in page
    for gone in ("Log In", "leave the password empty", "Get Started"):
        assert gone not in page


def test_the_free_month_is_said_never_claimed_950():
    for can in (True, False):
        page = W.email_html("", CLAIM, HOME, 0, can, TF)
        text = W.email_body("", CLAIM, HOME, 0, can, TF)
        for body in (page, text):
            assert "Claim" not in body and "claim it" not in body.lower()
            assert "nothing to claim" in body
        assert ">Claim my free month<" not in page


def test_without_testflight_it_names_no_iphone_app():
    for can in (True, False):
        page = W.email_html("", CLAIM, HOME, 0, can, "")
        text = W.email_body("", CLAIM, HOME, 0, can, "")
        for body in (page, text):
            assert "TestFlight" not in body and "iPhone" not in body
            # The way in: the link for an email-only account, else the app.
            assert (CLAIM if not can else HOME) in body
        assert f'href="{CLAIM if not can else HOME}"' in page
        # The web door still has Log In at the top right (§922 changed the
        # iPhone's alone).
        assert ("Log In &larr; tap here" in page) == can


def test_no_password_yet_is_never_told_to_leave_it_empty():
    page = W.email_html("", CLAIM, HOME, 0, False, TF)
    assert "leave the password empty" not in page and "sign in the way you" not in page
    page = W.email_html("", CLAIM, HOME, 0, True, TF)
    assert "sign in the way you" in page


def test_a_name_is_escaped():
    page = W.email_html("<b>x</b>", CLAIM, HOME, 0, True, TF)
    assert "<b>x</b>" not in page and "&lt;b&gt;x&lt;/b&gt;" in page


def test_mail_sends_the_text_and_the_drawn_version_together(monkeypatch):
    monkeypatch.setattr(mail, "_settings", lambda: type("S", (), {"mail_from": "FAM <hi@fam.test>"})())
    msg = mail._message("a@fam.test", W.SUBJECT, "plain words", "<p>drawn</p>")
    parsed = email.message_from_bytes(msg.as_bytes())
    assert parsed.get_content_type() == "multipart/alternative"
    kinds = [p.get_content_type() for p in parsed.walk() if not p.is_multipart()]
    assert kinds == ["text/plain", "text/html"]
    # Without one it is plain text, as every other FAM email is.
    assert mail._message("a@fam.test", "s", "plain").get_content_type() == "text/plain"


def test_the_drain_sends_both(monkeypatch):
    seen = []
    monkeypatch.setattr(W.mail, "send", lambda to, subject, body, html="": seen.append(html) or True)

    class One:
        def free_month_starts(self): return 0
        def due(self, limit, actions): return [{"id": 1, "user_id": "u", "action": "notify_email"}]
        def notice_view(self, user):
            return {"status": "active", "claim_code": "abc", "email": "u@fam.test",
                    "name": "U", "phone": "", "can_sign_in": True}
        def mark_done(self, _id): pass

    assert W.drain(One(), "https://familiarize.net", HOME, testflight=TF)["sent"] == 1
    assert seen and TF in seen[0] and "<html>" in seen[0]
