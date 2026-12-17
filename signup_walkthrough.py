"""The admin sign-up walkthrough (PROBLEMS.md §722).

`/admin/signup` lets an admin click through the whole sign-up and sign-in
experience on the real pages - the waitlist's landing and status pages and
the app's own first-run screens - one step at a time, to examine it and to
see changes as they land.

Each step is drawn by the real page, served from an admin-only frame route
(`/admin/signup/frame/{page}`) with one script put in front of everything
else: `admin_ui/signup_frame.js`, which answers every API call the page makes
in the browser itself, with clearly-sample data. Nothing a step does reaches
the server's stores: no account is made, nobody joins the waitlist, no email
or text is sent, no preference is saved and no event is logged. The one
request it lets out is a read: the Made for you tiles the follow screen
previews (`/api/admin/signup/preview`), composed in code, admin-only.

The pages themselves carry no walkthrough code; a listener's page is the
same file without the script in front of it.
"""

from __future__ import annotations

import html
import json
from dataclasses import asdict, dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
SHIM_PATH = PROJECT_ROOT / "admin_ui" / "signup_frame.js"

#: The two real pages a step can be drawn on.
PAGES = {"waitlist": PROJECT_ROOT / "static" / "waitlist.html",
         "app": PROJECT_ROOT / "static" / "index.html"}


@dataclass(frozen=True)
class Step:
    id: str
    page: str        # "waitlist" or "app"
    group: str
    title: str
    caption: str


#: The flow, in the order a new member meets it. Sign Up on the app goes to
#: the waitlist (rule waitlist-gate); joining asks for the email and an
#: optional phone number (§791) - no password (§606), Terms or profile (§749).
#: Let in, the email's link opens the app signed in, with no password first
#: (§950); then who they are (the date of birth with it), the topics they
#: follow (§696), the wordmark's hand-off into DailyFAM (§201) and the tour
#: (§594). Free ears and alerts come after their first episode, from a card
#: on DailyFAM (§950).
STEPS: tuple[Step, ...] = (
    Step("landing", "waitlist", "Waitlist",
         "Landing page",
         "The website's front door: today's samples, the email box and an optional phone number (§749, §791)."),
    Step("ambassador", "waitlist", "Waitlist",
         "Ambassador code",
         "\u201cHave a FAM Ambassador code?\u201d opened under the join form."),
    Step("status", "waitlist", "Waitlist",
         "Place in line",
         "The status page: their place, the rail to full access, invites and the free month."),
    Step("granted", "waitlist", "Waitlist",
         "You\u2019re in",
         "Let in off the waitlist: the status page's \u201cYou\u2019re in\u201d card and Open FAM."),
    Step("welcome", "app", "App",
         "App front door",
         "The app signed out (§735, flow 01): FAM's opening, then the promise - Get Started, I Have an Invite, Log In."),
    Step("invite", "app", "App",
         "From an invite",
         "An invite link (flow 06): the inviter's face and topics, and Join on FAM."),
    Step("login", "app", "App",
         "Log in",
         "The log-in form. Leave the password empty to sign in as somebody just let in."),
    Step("login-error", "app", "App",
         "Log in: a mistake",
         "A wrong password, answered with the server's own words under the fields."),
    Step("reset-email", "app", "App",
         "Forgot password: the email",
         "Forgot password? asks for the address the code goes to."),
    Step("reset-code", "app", "App",
         "Forgot password: the code",
         "The emailed 6-digit code and a new password."),
    Step("account", "app", "App",
         "Create your account",
         "A fresh download's account, after topics, free ears and alerts: email, password, phone (optional), the Terms ticked."),
    Step("profile", "app", "First run",
         "Who are you?",
         "The first screen after the let-in link (§950): name, @handle, photo, date of birth, place - the same form as Edit profile. A phone or ambassador code already on the account is not asked."),
    Step("topics", "app", "First run",
         "Pick what you care about",
         "One list with tabs and a search; each pick flies into the tray and the count rolls."),
    Step("handoff", "app", "Into FAM",
         "Into dailyFAM",
         "The door fades out over dailyFAM; the Made for you tiles grow out of the tray."),
    Step("activation", "app", "Into FAM",
         "Your details",
         "Only for an account the profile step was not shown to (already named and placed): date of birth, place, gender."),
    Step("tour", "app", "Into FAM",
         "The tour",
         "The tour's first card, over the real screens."),
    Step("times-card", "app", "After the first episode",
         "Your listening times",
         "DailyFAM's first card once an episode is finished (§950): free ears and alerts, no longer asked at sign-up."),
    Step("moments", "app", "After the first episode",
         "When do you have a free ear?",
         "Opened from the card: the moments they listen; the daily reminder goes at the first."),
    Step("alerts", "app", "After the first episode",
         "Wake up briefed",
         "The lock screen drawn from their picks, and the browser's own question."),
)

STEP_IDS = tuple(s.id for s in STEPS)

#: The sample listener every step is drawn for. Plainly a sample: nobody's
#: real name, an address at the reserved example.com domain.
SAMPLE = {
    "name": "Sample Listener",
    "first": "Sample",
    "handle": "sample_listener",
    "email": "sample@example.com",
    "place": 1284,
    "total": 5120,
    "cutoff": 900,
}


def step(step_id: str) -> Step | None:
    for s in STEPS:
        if s.id == step_id:
            return s
    return None


def steps_payload() -> list[dict]:
    return [asdict(s) for s in STEPS]


def _script_json(value) -> str:
    """JSON safe to put inside a <script> element."""
    return (json.dumps(value, ensure_ascii=False)
            .replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("&", "\\u0026").replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029"))


def frame_html(page: str, step_id: str, *, data: dict | None = None,
               reduce_motion: bool = False, theme: str = "") -> str:
    """The real page, with the walkthrough script in front of everything in
    its head. `data` is what the script answers the page's reads with."""
    s = step(step_id)
    if page not in PAGES or s is None or s.page != page:
        raise ValueError(f"no step {step_id!r} on {page!r}")
    source = PAGES[page].read_text(encoding="utf-8")
    flag = {"page": page, "step": step_id, "steps": steps_payload(),
            "sample": SAMPLE, "data": data or {},
            "reduceMotion": bool(reduce_motion),
            "theme": theme if theme in ("light", "dark") else ""}
    head = ("<script>window.FAM_WALKTHROUGH = " + _script_json(flag) + ";</script>\n"
            "<script>\n" + SHIM_PATH.read_text(encoding="utf-8") + "\n</script>\n")
    marker = "<head>"
    at = source.find(marker)
    if at < 0:
        raise ValueError(f"{page} has no <head>")
    at += len(marker)
    title_note = ("<meta name=\"robots\" content=\"noindex\">\n"
                  f"<!-- Admin sign-up walkthrough: {html.escape(s.title)} -->\n")
    return source[:at] + "\n" + title_note + head + source[at:]
