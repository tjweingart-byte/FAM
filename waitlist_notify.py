"""Telling somebody they are off the waitlist (§587).

Letting a person in used to change one column and tell Viral Loops; the
person found out only by trying to sign in. Now `Waitlist.grant` queues a
notice per channel the account has - `notify_email`, `notify_sms` - in the
waitlist outbox, and this drains them: an email to the address, a text to
the phone, each carrying `/claim/<code>`, the link that claims the free
month.

* **The month starts when the real app is published**, never in the beta:
  claiming stamps the same `free_month_earned_at` five friends earn, and the
  month runs from the admin-set launch day (`free_month_starts`). The words
  say so, and say the dates once they are set.
* **Never lost:** a send that fails (or a server with no mail or texting set
  up yet) is retried on the outbox's delays and stays counted on /admin.
* **Nothing about the account but its own name** goes in a message.
* **The iPhone beta** (§720, the owner 11.29: "change the 'you're off the
  waitlist' email to include the instructions and link to beta test
  TestFlight"): with `TESTFLIGHT_URL` set, the email says how to install
  TestFlight and join the beta, step by step, with the public link. Unset,
  it says nothing about an iPhone app - never a link that is not there,
  the rule `APP_STORE_URL` keeps.
"""
from __future__ import annotations

import logging
import threading
import time
from html import escape

import mail
import sms
import waitlist as waitlist_mod

log = logging.getLogger("fam.waitlist_notify")

SUBJECT = "You're off the FAM waitlist - you're in!"

#: TestFlight, Apple's own app for beta builds, on the App Store.
TESTFLIGHT_APP = "https://apps.apple.com/app/testflight/id899247664"

#: One drain at a time in this process: the drain kicked by a grant and the
#: five-minute timer would otherwise read the same due rows and both send.
_drain_lock = threading.Lock()


def claim_link(base: str, code: str) -> str:
    return f"{base.rstrip('/')}/claim/{code}"


def install_link(base: str, code: str) -> str:
    """The invite page in its let-in state (`/invite?c=`): once FAM is on
    the App Store, the email's install step goes there rather than to a raw
    store link, so one FAM page guides the install (phase 1)."""
    return f"{base.rstrip('/')}/invite?c={code}"


def _when(starts: float) -> str:
    if not starts:
        return "It starts the day the full FAM app is published."
    t = time.gmtime(starts)
    day = f"{time.strftime('%B', t)} {t.tm_mday}, {t.tm_year}"
    return f"It starts on {day}, the day the full FAM app is published."


def _sign_in_words(can_sign_in: bool) -> str:
    """Step three, the same on the iPhone and the web: both doors have
    Log In at the top right, beside Get Started, which would make a second
    account (§744: the owner's tester tapped the wrong one)."""
    if can_sign_in:
        return ("Open FAM and tap Log In at the top right - not Get "
                "Started, which is for new accounts. Sign in the way you "
                "joined.")
    return ("Open FAM and tap Log In at the top right - not Get Started, "
            "which is for new accounts. Sign in with this email address "
            "and leave the password empty; the first thing it asks is to "
            "set your password.")


def _app_sign_in_words(can_sign_in: bool) -> str:
    """The same step inside the iPhone app, whose first screen since phase 2
    of the beta invite spec is Continue with Apple and Log in with email,
    with Get Started a link under them - there is no Log In at the top
    right to point at."""
    if can_sign_in:
        return ("Open FAM and tap Continue with Apple or Log in with email - "
                "not Get Started, which is for new accounts - and sign in "
                "the way you joined.")
    return ("Open FAM and tap Log in with email - not Get Started, which is "
            "for new accounts. Sign in with this email address and leave "
            "the password empty; the first thing it asks is to set your "
            "password.")


def beta_steps(testflight: str, can_sign_in: bool = True) -> str:
    """How to get the iPhone beta, or "" with no TestFlight link (§720)."""
    if not testflight:
        return ""
    return ("GET FAM ON YOUR iPHONE (about two minutes)\n"
            "FAM is in beta on TestFlight, Apple's free app for trying apps "
            "before they reach the App Store. Do all three on your iPhone:\n\n"
            "1. On your iPhone, install TestFlight from the App Store "
            "(tap Get):\n"
            f"   {TESTFLIGHT_APP}\n\n"
            "2. On the same iPhone, open this link - TestFlight opens it. "
            "Tap Accept, then Install:\n"
            f"   {testflight}\n\n"
            f"3. {_app_sign_in_words(can_sign_in)}\n\n")


def store_steps(install: str, can_sign_in: bool = True) -> str:
    """How to get FAM from the App Store, or "" with no install link: the
    plain-text twin of `email_html`'s two steps (phase 1)."""
    if not install:
        return ""
    return ("GET FAM ON YOUR iPHONE\n"
            "1. On your iPhone, open this link and tap Get FAM:\n"
            f"   {install}\n\n"
            f"2. {_app_sign_in_words(can_sign_in)}\n\n")


def email_body(name: str, link: str, home: str, starts: float,
               can_sign_in: bool = True, testflight: str = "",
               install: str = "") -> str:
    """The let-in email's plain text, for a mail app that does not draw
    `email_html`. An account that joined with the email alone has no
    password (§606); it signs in with that email and the app's first
    screen sets one (§619) - the email is a notice, never a step."""
    hello = f"Hi {name}!" if name else "Hi!"
    # The App Store, once it is there, over the TestFlight beta.
    beta = (store_steps(install, can_sign_in) if install
            else beta_steps(testflight, can_sign_in))
    if beta:
        web = ("Not on an iPhone? FAM works in your browser too: open "
               f"{home} and tap Log In.\n\n")
    else:
        web = ("Open FAM in your browser:\n"
               f"{home}\n"
               f"{_sign_in_words(can_sign_in)}\n\n")
    return (f"{hello}\n\n"
            "Great news: you're off the waitlist. FAM is open to you now, "
            "and we can't wait for you to hear it.\n\n"
            f"{beta}{web}"
            "YOUR FREE MONTH OF FAM PLUS\n"
            "As one of the first in, you get a month of FAM Plus free. "
            f"Claim it here:\n{link}\n"
            f"{_when(starts)} Nothing to pay, and nothing is billed after.\n\n"
            "Welcome to FAM.\n- The FAM team\n")


# The let-in email, drawn (§744). Tables and inline styles only: that is what
# Gmail, Apple Mail and Outlook all draw alike. The pictures of what to tap
# are drawn the same way, never images, so a mail app that holds images back
# still shows them, and nothing is fetched from anywhere.
_INK = "#18151F"
_COPPER = "#E0B563"
_DEEP = "#A87520"
_MUTED = "#5E5770"
_PAGE = "#F4EFE4"
_FONT = ("-apple-system,BlinkMacSystemFont,'Helvetica Neue',Helvetica,"
         "Arial,sans-serif")
_BLUE = "#0A84FF"


def _button(href: str, label: str) -> str:
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" '
            f'border="0" style="margin:16px 0 0;"><tr><td style="border-radius:24px;'
            f'background:{_COPPER};"><a href="{escape(href)}" style="display:'
            f'inline-block;padding:13px 26px;font-family:{_FONT};font-size:16px;'
            f'font-weight:700;color:{_INK};text-decoration:none;border-radius:24px;">'
            f'{escape(label)}</a></td></tr></table>')


def _pill(label: str, filled: bool = True) -> str:
    """An iPhone button, drawn: what the step says to tap."""
    if filled:
        look = f"background:{_BLUE};color:#FFFFFF;"
    else:
        look = f"background:#E9EEF6;color:{_BLUE};"
    return (f'<span style="display:inline-block;{look}border-radius:16px;'
            f'padding:6px 16px;font-family:{_FONT};font-size:14px;'
            f'font-weight:700;">{escape(label)}</span>')


def _screen(inner: str, dark: bool = False) -> str:
    """A phone's screen, drawn small: a rounded frame round `inner`."""
    bg, edge = ("#2A2733", "#0A0912") if dark else ("#FFFFFF", "#1E1B27")
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" '
            f'border="0" width="100%" style="margin:14px 0 0;"><tr><td '
            f'style="background:{bg};border:5px solid {edge};border-radius:22px;'
            f'padding:14px 16px;">{inner}</td></tr></table>')


def _picture_testflight() -> str:
    """Step one: TestFlight's row in the App Store, and Get."""
    return _screen(
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        'width="100%"><tr>'
        f'<td width="52" style="width:52px;"><div style="width:48px;height:48px;'
        f'border-radius:12px;background:{_BLUE};"></div></td>'
        f'<td style="padding:0 10px;font-family:{_FONT};"><div style="font-size:15px;'
        f'font-weight:700;color:#1E1B27;">TestFlight</div><div style="font-size:12px;'
        f'color:#7D768C;">Apple &middot; free</div></td>'
        f'<td align="right">{_pill("Get", filled=False)}</td>'
        '</tr></table>')


def _picture_join() -> str:
    """Step two: the FAM beta in TestFlight - Accept, then Install."""
    arrow = (f'<span style="font-family:{_FONT};font-size:18px;color:{_MUTED};'
             f'padding:0 8px;">&rarr;</span>')
    return _screen(
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        'width="100%"><tr>'
        f'<td width="52" style="width:52px;"><div style="width:48px;height:48px;'
        f'border-radius:12px;background:{_INK};color:{_COPPER};font-family:{_FONT};'
        f'font-size:15px;font-weight:800;line-height:48px;text-align:center;">FAM</div></td>'
        f'<td style="padding:0 0 0 10px;font-family:{_FONT};"><div style="font-size:15px;'
        f'font-weight:700;color:#1E1B27;">FAM beta</div><div style="margin-top:8px;">'
        f'{_pill("Accept")}{arrow}{_pill("Install")}</div></td>'
        '</tr></table>')


def _picture_log_in() -> str:
    """Step three: FAM's door, Log In at the top right ringed."""
    return _screen(
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        'width="100%"><tr>'
        f'<td style="font-family:{_FONT};font-size:20px;font-weight:800;'
        f'letter-spacing:1px;color:{_COPPER};">FAM</td>'
        f'<td align="right"><span style="display:inline-block;border:2px solid '
        f'{_COPPER};border-radius:14px;padding:4px 12px;font-family:{_FONT};'
        f'font-size:14px;font-weight:700;color:#F4EFE4;">Log In &larr; tap here</span></td>'
        '</tr><tr><td colspan="2" style="padding-top:18px;">'
        f'<div style="border-radius:20px;background:#3A3546;color:#8A83A0;'
        f'font-family:{_FONT};font-size:13px;font-weight:700;text-align:center;'
        f'padding:9px 0;">Get Started (new accounts only)</div></td></tr></table>',
        dark=True)


def _picture_app_door() -> str:
    """The iPhone app's first screen (phase 2): Continue with Apple and Log
    in with email, ringed, with Get Started the small link under them."""
    pill = ('<div style="border-radius:20px;{look}font-family:' + _FONT + ';'
            'font-size:14px;font-weight:700;text-align:center;padding:9px 0;'
            'margin-top:{gap}px;">{label}</div>')
    return _screen(
        f'<div style="font-family:{_FONT};font-size:20px;font-weight:800;'
        f'letter-spacing:1px;color:{_COPPER};">FAM</div>'
        + pill.format(look=f"background:#FFFFFF;color:#000000;border:2px solid {_COPPER};",
                      gap=18, label="&#63743; Continue with Apple")
        + pill.format(look=f"background:#3A3546;color:#F4EFE4;border:2px solid {_COPPER};",
                      gap=8, label="Log in with email")
        + f'<div style="font-family:{_FONT};font-size:12px;color:#8A83A0;'
        f'text-align:center;margin-top:10px;">New to FAM? Get Started '
        f'(new accounts only)</div>',
        dark=True)


def _step(n: int, title: str, words: str, picture: str, button: str = "") -> str:
    return (f'<tr><td style="padding:0 0 14px;"><table role="presentation" '
            f'cellpadding="0" cellspacing="0" border="0" width="100%" style="'
            f'background:#FFFFFF;border-radius:18px;"><tr><td style="padding:20px;">'
            f'<table role="presentation" cellpadding="0" cellspacing="0" border="0">'
            f'<tr><td width="34" valign="top" style="width:34px;"><div style="width:'
            f'28px;height:28px;border-radius:14px;background:{_INK};color:{_COPPER};'
            f'font-family:{_FONT};font-size:15px;font-weight:800;line-height:28px;'
            f'text-align:center;">{n}</div></td><td style="font-family:{_FONT};'
            f'font-size:18px;font-weight:700;color:{_INK};line-height:28px;">'
            f'{escape(title)}</td></tr></table>'
            f'<div style="font-family:{_FONT};font-size:15px;line-height:1.5;'
            f'color:{_MUTED};margin-top:8px;">{words}</div>'
            f'{picture}{button}</td></tr></table></td></tr>')


def _app_sign_in_html(can_sign_in: bool) -> str:
    """`_app_sign_in_words`, drawn."""
    if can_sign_in:
        return ("Tap <b>Continue with Apple</b> or <b>Log in with email</b> "
                "&mdash; not Get Started, which is for new accounts &mdash; "
                "and sign in the way you joined.")
    return ("Tap <b>Log in with email</b> &mdash; not Get Started, which is "
            "for new accounts. Sign in with this email address and <b>leave "
            "the password empty</b>; the first thing it asks is to set your "
            "password.")


def email_html(name: str, link: str, home: str, starts: float,
               can_sign_in: bool = True, testflight: str = "",
               install: str = "") -> str:
    """The let-in email as people see it (§744, the owner 12.3: "more
    enthusiastic and have more clear directions on how to download
    TestFlight and the app"): what changed, then the three steps, each with
    a picture of what to tap and one button, then the free month. Without
    `TESTFLIGHT_URL` it names no iPhone app (§720) and sends them to the
    web app instead."""
    hello = f"Hi {escape(name)}!" if name else "Hi!"
    # `home` is the web app itself (`app._notice_bases`: `.../app`).
    app_url = home
    if can_sign_in:
        sign_in = ("Tap <b>Log In</b> at the top right &mdash; not Get Started, "
                   "which is for new accounts &mdash; and sign in the way you "
                   "joined.")
    else:
        sign_in = ("Tap <b>Log In</b> at the top right &mdash; not Get Started, "
                   "which is for new accounts. Sign in with this email address "
                   "and <b>leave the password empty</b>; the first thing it asks "
                   "is to set your password.")
    app_sign_in = _app_sign_in_html(can_sign_in)
    if install:
        # FAM is on the App Store (phase 1): one FAM page does the install,
        # then the app. The TestFlight steps below are the beta's.
        lede = ("Getting FAM on your iPhone takes a minute. Do both steps on "
                "your iPhone.")
        steps = (
            _step(1, "Get FAM",
                  "Tap the button below on your iPhone, then <b>Get FAM</b>.",
                  "", _button(install, "Get FAM"))
            + _step(2, "Open FAM and log in", app_sign_in, _picture_app_door()))
        web = (f'Not on an iPhone? FAM works in your browser too: '
               f'<a href="{escape(app_url)}" style="color:{_DEEP};">'
               f'{escape(app_url)}</a> &mdash; tap Log In.')
    elif testflight:
        lede = ("Getting FAM on your iPhone takes about two minutes. FAM is in "
                "beta, so it comes through <b>TestFlight</b>, Apple&rsquo;s free "
                "app for trying apps before they reach the App Store. Do all "
                "three steps on your iPhone.")
        steps = (
            _step(1, "Get TestFlight",
                  "Install TestFlight from the App Store: tap <b>Get</b>.",
                  _picture_testflight(), _button(TESTFLIGHT_APP, "Get TestFlight"))
            + _step(2, "Join the FAM beta",
                    "On the <b>same iPhone</b>, tap the button below. TestFlight "
                    "opens: tap <b>Accept</b>, then <b>Install</b>.",
                    _picture_join(), _button(testflight, "Join the FAM beta"))
            + _step(3, "Open FAM and log in", app_sign_in, _picture_app_door()))
        web = (f'Not on an iPhone? FAM works in your browser too: '
               f'<a href="{escape(app_url)}" style="color:{_DEEP};">'
               f'{escape(app_url)}</a> &mdash; tap Log In.')
    else:
        lede = "Here&rsquo;s how to get in:"
        steps = _step(1, "Open FAM and log in", sign_in, _picture_log_in(),
                      _button(app_url, "Open FAM"))
        web = ""
    month = (f'<tr><td style="padding:6px 0 14px;"><table role="presentation" '
             f'cellpadding="0" cellspacing="0" border="0" width="100%" style="'
             f'background:{_INK};border-radius:18px;"><tr><td style="padding:22px;">'
             f'<div style="font-family:{_FONT};font-size:12px;font-weight:700;'
             f'letter-spacing:2px;text-transform:uppercase;color:{_COPPER};">'
             f'A thank-you for waiting</div><div style="font-family:{_FONT};'
             f'font-size:21px;font-weight:700;color:#F4EFE4;margin-top:6px;">'
             f'A free month of FAM Plus</div><div style="font-family:{_FONT};'
             f'font-size:14px;line-height:1.5;color:#ABA3C4;margin-top:6px;">'
             f'{escape(_when(starts))} Nothing to pay, and nothing is billed after.'
             f'</div>{_button(link, "Claim my free month")}</td></tr></table></td></tr>')
    foot = (f'<tr><td style="padding:8px 4px 0;font-family:{_FONT};font-size:13px;'
            f'line-height:1.5;color:{_MUTED};">{web}{"<br><br>" if web else ""}'
            f'Welcome to FAM.<br>&mdash; The FAM team</td></tr>')
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{escape(SUBJECT)}</title></head>'
        f'<body style="margin:0;padding:0;background:{_PAGE};">'
        f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        f'width="100%" style="background:{_PAGE};"><tr><td align="center" '
        f'style="padding:24px 12px;"><table role="presentation" cellpadding="0" '
        f'cellspacing="0" border="0" width="100%" style="max-width:520px;">'
        f'<tr><td style="padding:0 4px 18px;font-family:{_FONT};font-size:26px;'
        f'font-weight:800;letter-spacing:2px;color:{_DEEP};">FAM</td></tr>'
        f'<tr><td style="padding:0 4px;font-family:{_FONT};"><div style="'
        f'font-size:30px;line-height:1.15;font-weight:800;color:{_INK};">'
        f'You&rsquo;re in! &#127881;</div><div style="font-size:16px;line-height:1.5;'
        f'color:{_INK};margin-top:12px;">{hello} Great news: you&rsquo;re off the '
        f'waitlist. FAM is open to you now, and we can&rsquo;t wait for you to '
        f'hear it.</div><div style="font-size:15px;line-height:1.5;color:{_MUTED};'
        f'margin:10px 0 20px;">{lede}</div></td></tr>'
        f'{steps}{month}{foot}'
        '</table></td></tr></table></body></html>')


# ---------------------------------------------------------------------------
# The reminder (beta-invite-onboarding-spec.md, phase 3)
# ---------------------------------------------------------------------------
#
# One email, a day after the let-in email, to an account that has neither
# opened the iPhone app nor started a listen anywhere since (`app.
# _queue_reminders` picks them; the drain asks again before it sends). Email
# only: the let-in text was the one text an account ever gets (§597). The
# same steps as the let-in email, nothing new to learn, and nothing about
# the account but its own name.

REMINDER_SUBJECT = "Your FAM is ready when you are"


def reminder_body(name: str, link: str, home: str, can_sign_in: bool = True,
                  testflight: str = "", install: str = "") -> str:
    """The reminder's plain text."""
    hello = f"Hi {name}!" if name else "Hi!"
    steps = (store_steps(install, can_sign_in) if install
             else beta_steps(testflight, can_sign_in))
    if steps:
        web = ("Not on an iPhone? FAM works in your browser too: open "
               f"{home} and tap Log In.\n\n")
    else:
        web = ("Open FAM in your browser:\n"
               f"{home}\n"
               f"{_sign_in_words(can_sign_in)}\n\n")
    return (f"{hello}\n\n"
            "You're in: your place in FAM is ready whenever you are. "
            "Getting in takes about a minute.\n\n"
            f"{steps}{web}"
            f"Your free month of FAM Plus is still yours to claim:\n{link}\n\n"
            "- The FAM team\n")


def reminder_html(name: str, link: str, home: str, can_sign_in: bool = True,
                  testflight: str = "", install: str = "") -> str:
    """The reminder, drawn as the let-in email is: the same steps and
    pictures, a shorter top, the free month as one line."""
    hello = f"Hi {escape(name)}!" if name else "Hi!"
    app_sign_in = _app_sign_in_html(can_sign_in)
    web = (f'Not on an iPhone? FAM works in your browser too: '
           f'<a href="{escape(home)}" style="color:{_DEEP};">'
           f'{escape(home)}</a> &mdash; tap Log In.')
    if install:
        steps = (_step(1, "Get FAM",
                       "Tap the button below on your iPhone, then <b>Get FAM</b>.",
                       "", _button(install, "Get FAM"))
                 + _step(2, "Open FAM and log in", app_sign_in, _picture_app_door()))
    elif testflight:
        steps = (_step(1, "Get TestFlight",
                       "Install TestFlight from the App Store: tap <b>Get</b>.",
                       _picture_testflight(), _button(TESTFLIGHT_APP, "Get TestFlight"))
                 + _step(2, "Join the FAM beta",
                         "On the <b>same iPhone</b>, tap the button below. "
                         "TestFlight opens: tap <b>Accept</b>, then <b>Install</b>.",
                         _picture_join(), _button(testflight, "Join the FAM beta"))
                 + _step(3, "Open FAM and log in", app_sign_in, _picture_app_door()))
    else:
        if can_sign_in:
            sign_in = ("Tap <b>Log In</b> at the top right &mdash; not Get "
                       "Started, which is for new accounts &mdash; and sign in "
                       "the way you joined.")
        else:
            sign_in = ("Tap <b>Log In</b> at the top right &mdash; not Get "
                       "Started, which is for new accounts. Sign in with this "
                       "email address and <b>leave the password empty</b>; the "
                       "first thing it asks is to set your password.")
        steps = _step(1, "Open FAM and log in", sign_in, _picture_log_in(),
                      _button(home, "Open FAM"))
        web = ""
    month = (f'Your free month of FAM Plus is still yours to claim: '
             f'<a href="{escape(link)}" style="color:{_DEEP};">claim it here</a>.')
    foot = (f'<tr><td style="padding:8px 4px 0;font-family:{_FONT};font-size:13px;'
            f'line-height:1.5;color:{_MUTED};">{web}{"<br><br>" if web else ""}'
            f'{month}<br><br>&mdash; The FAM team</td></tr>')
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{escape(REMINDER_SUBJECT)}</title></head>'
        f'<body style="margin:0;padding:0;background:{_PAGE};">'
        f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        f'width="100%" style="background:{_PAGE};"><tr><td align="center" '
        f'style="padding:24px 12px;"><table role="presentation" cellpadding="0" '
        f'cellspacing="0" border="0" width="100%" style="max-width:520px;">'
        f'<tr><td style="padding:0 4px 18px;font-family:{_FONT};font-size:26px;'
        f'font-weight:800;letter-spacing:2px;color:{_DEEP};">FAM</td></tr>'
        f'<tr><td style="padding:0 4px;font-family:{_FONT};"><div style="'
        f'font-size:28px;line-height:1.15;font-weight:800;color:{_INK};">'
        f'Your FAM is ready</div><div style="font-size:16px;line-height:1.5;'
        f'color:{_INK};margin:12px 0 20px;">{hello} You&rsquo;re in: your place in FAM '
        f'is ready whenever you are. Getting in takes about a minute.'
        f'</div></td></tr>{steps}{foot}'
        '</table></td></tr></table></body></html>')


def sms_body(link: str, starts: float, can_sign_in: bool = True) -> str:
    """One SMS segment (160 GSM characters) with today's link length."""
    t = time.gmtime(starts)
    when = "from launch day" if not starts else \
        f"from {time.strftime('%b', t)} {t.tm_mday}"
    if not can_sign_in:
        return (f"FAM: you're in! Sign in with your email. Free month "
                f"of Plus ({when}): {link} Reply STOP to opt out.")
    return (f"FAM: you're off the waitlist! Claim a free month of Plus "
            f"({when}): {link} Reply STOP to opt out.")


def _why(sender, otherwise: str) -> str:
    """Why a send did not go, in the sender's own words. A server that is
    not set up says so; one that is set up and was refused has Twilio's or
    the mail server's answer in `report()`, and that answer is the one the
    admin page needs - "Twilio refused it" alone names nothing to fix."""
    report = sender.report()
    return report["reason"] or report["last_error"] or otherwise


def drain(waitlist, base: str, home: str, limit: int = 50,
          testflight: str = "", app_store: str = "",
          still_owed=None) -> dict:
    """Send whatever notices are due. Never raises. Blocking (SMTP, HTTP):
    callers run it in a thread. A drain already running in this process
    is not joined: whatever it leaves is the next one's."""
    result = {"sent": 0, "failed": 0, "skipped": 0}
    if not _drain_lock.acquire(blocking=False):
        return result
    try:
        return _drain(waitlist, base, home, limit, result, testflight,
                      app_store, still_owed)
    finally:
        _drain_lock.release()


def _drain(waitlist, base: str, home: str, limit: int, result: dict,
           testflight: str = "", app_store: str = "", still_owed=None) -> dict:
    starts = waitlist.free_month_starts()
    for item in waitlist.due(limit=limit, actions=waitlist_mod.NOTIFY_ACTIONS):
        try:
            view = waitlist.notice_view(item["user_id"])
            if view is None or view["status"] != waitlist_mod.ACTIVE:
                # Deleted, or not in after all. A reminder is kept as
                # skipped, so the admin never reads it as sent.
                if item["action"] == waitlist_mod.NOTIFY_REMINDER \
                        and getattr(waitlist, "mark_skipped", None):
                    waitlist.mark_skipped(item["id"], "the account is not let in")
                else:
                    waitlist.mark_done(item["id"])
                result["skipped"] += 1
                continue
            code = view["claim_code"] or waitlist.ensure_claim_code(item["user_id"])
            link = claim_link(base, code)
            # With the App Store link set, the install step is the invite
            # page (`/invite?c=`), which shows the App Store button.
            install = install_link(base, code) if app_store else ""
            if item["action"] == waitlist_mod.NOTIFY_REMINDER:
                # Asked again at the send: somebody who opened the app since
                # it was queued is not reminded (`still_owed`, the app's).
                if not view["email"] or (still_owed is not None
                                         and not still_owed(item["user_id"])):
                    skip = getattr(waitlist, "mark_skipped", None)
                    if skip is not None:
                        skip(item["id"], "no longer owed when its turn came")
                    else:
                        waitlist.mark_done(item["id"])
                    result["skipped"] += 1
                    continue
                can = view.get("can_sign_in", True)
                ok = mail.send(view["email"], REMINDER_SUBJECT,
                               reminder_body(view["name"], link, home, can,
                                             testflight, install),
                               html=reminder_html(view["name"], link, home,
                                                  can, testflight, install))
                why = _why(mail, "the mail server refused it")
            elif item["action"] == waitlist_mod.NOTIFY_EMAIL:
                if not view["email"]:
                    waitlist.mark_done(item["id"])
                    result["skipped"] += 1
                    continue
                can = view.get("can_sign_in", True)
                ok = mail.send(view["email"], SUBJECT,
                               email_body(view["name"], link, home, starts,
                                          can, testflight, install),
                               html=email_html(view["name"], link, home,
                                               starts, can, testflight,
                                               install))
                why = _why(mail, "the mail server refused it")
            else:
                if not view["phone"]:
                    waitlist.mark_done(item["id"])
                    result["skipped"] += 1
                    continue
                # One text, ever (§597): taken on the account before it is
                # sent, so a retry, a second process or a second grant finds
                # it gone. Given back only when it certainly did not go.
                if not waitlist.take_text(item["user_id"]):
                    waitlist.mark_done(item["id"])
                    result["skipped"] += 1
                    continue
                outcome = sms.send(view["phone"], sms_body(
                    link, starts, view.get("can_sign_in", True)))
                if outcome is True or outcome == sms.SENT:
                    ok = True
                elif outcome == sms.UNKNOWN:
                    # Perhaps delivered: never risk a second one.
                    waitlist.mark_given_up(
                        item["id"], "no answer from Twilio; not retried, so "
                        "it is never sent twice")
                    result["failed"] += 1
                    continue
                else:
                    waitlist.give_text_back(item["user_id"])
                    ok = False
                why = _why(sms, "Twilio refused it")
            if ok:
                waitlist.mark_done(item["id"])
                result["sent"] += 1
            else:
                waitlist.mark_failed(item["id"], why)
                result["failed"] += 1
        except Exception as exc:  # noqa: BLE001 - one notice never stops the rest
            log.exception("waitlist notice %s failed", item["action"])
            waitlist.mark_failed(item["id"], f"{type(exc).__name__}: {exc}")
            result["failed"] += 1
    return result
