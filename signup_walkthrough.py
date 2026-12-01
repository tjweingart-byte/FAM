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
#: the waitlist (rule waitlist-gate); joining asks for the email alone, and
#: the password is the first thing the app asks once they are let in (§606);
#: then who they are, then the topics they follow (§696), the wordmark's
#: hand-off into DailyFAM (§201), the activation step it holds back until
#: then (§414), and the tour (§594).
STEPS: tuple[Step, ...] = (
    Step("landing", "waitlist", "Waitlist",
         "Landing page",
         "The website's front door: today's samples, the email box and the Terms tick."),
    Step("ambassador", "waitlist", "Waitlist",
         "Ambassador code",
         "\u201cHave a FAM Ambassador code?\u201d opened under the join form."),
    Step("setup", "waitlist", "Waitlist",
         "Joined: set up your profile",
         "Straight after joining: the profile page, with Skip for now at the top."),
    Step("status", "waitlist", "Waitlist",
         "Place in line",
         "The status page: their place, the rail to full access, invites and the free month."),
    Step("granted", "waitlist", "Waitlist",
         "You\u2019re in",
         "Let in off the waitlist: the status page's \u201cYou\u2019re in\u201d card and Open FAM."),
    Step("welcome", "app", "App",
         "App front door",
         "The app signed out: the samples, Sign Up (to the waitlist) and Log In."),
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
    Step("password-first", "app", "First run",
         "Set your password",
         "The first screen for somebody let in with the email alone: a password, typed twice."),
    Step("identity", "app", "First run",
         "Who are you?",
         "Name, @handle, photo, phone, ambassador code and place."),
    Step("topics", "app", "First run",
         "Follow topics",
         "The general topics; each one chosen builds the Made for you row in the dock."),
    Step("topics-specific", "app", "First run",
         "Get specific",
         "Each chosen topic opened into its subjects, leagues and teams."),
    Step("handoff", "app", "Into FAM",
         "Hand-off into DailyFAM",
         "Start listening: the wordmark folds into the chevron and slides away onto DailyFAM."),
    Step("activation", "app", "Into FAM",
         "Your details",
         "The activation step held back until sign-up's own steps are done: date of birth, place, gender."),
    Step("tour", "app", "Into FAM",
         "The tour",
         "The tour's first card, over the real screens."),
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
