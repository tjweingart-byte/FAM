"""iOS build 19 (PROBLEMS.md §809): the audit of Main since build 18 (#423-#451).
What the iPhone lacked: the waitlist join's optional phone number (§791). The
Swift is read as text: nothing here compiles it - the iOS build on CI does."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios" / "FAM" / "FAM"
WEB_WAITLIST = (ROOT / "static" / "waitlist.html").read_text()


def _swift(name: str) -> str:
    return (IOS / name).read_text()


def test_the_build_number():
    project = (ROOT / "ios" / "FAM" / "project.yml").read_text()
    assert int(re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"', project).group(1)) >= 19


def test_the_join_sends_a_phone_number_when_one_is_given():
    api = _swift("API.swift")
    join = api.split("func joinWaitlist(", 1)[1].split("\n    }\n", 1)[0]
    assert 'phone: String = ""' in join
    assert 'if !phone.isEmpty { body["phone"] = String(phone.prefix(32)) }' in join
    model = _swift("AppModel.swift")
    assert "phone: phone)" in model.split("func joinWaitlist(", 1)[1].split("\n    }\n", 1)[0]


def test_sign_up_has_the_box_the_consent_line_and_the_webs_reading():
    auth = _swift("Views/AuthView.swift")
    fields = auth.split("private var joinFields: some View {", 1)[1].split("\n    }\n", 1)[0]
    assert '"Phone number (optional)"' in fields and ".keyboardType(.phonePad)" in fields
    assert fields.index("emailField(") < fields.index("Phone number (optional)") < fields.index("Join the waitlist")
    # The consent line is the web's, word for word.
    web = re.search(r'id="smsConsent">(.*?)<a', WEB_WAITLIST).group(1)
    web = web.replace("&rsquo;", "\\u{2019}").replace("&amp;", "&").strip()
    assert web in fields and "[Privacy Policy](https://familiarize.net/privacy)" in fields
    # `typedPhone`, rule for rule.
    typed = auth.split("static func typedPhone(", 1)[1].split("\n    }\n", 1)[0]
    for rule in ('raw.hasPrefix("+")', "(8...15)", 'raw.hasPrefix("00")', "(10...17)",
                 'digits.count == 10 { return "+1" + digits }',
                 'digits.count == 11 && digits.hasPrefix("1")'):
        assert rule in typed, rule
    join = auth.split("private func join() async {", 1)[1].split("\n    }\n", 1)[0]
    assert "Outside the US, start with + and your country code." in join
    assert 'model.joinWaitlist(email: address, password: "", phone: number)' in join
    # A refusal about the number stays on the join; only a taken email signs in.
    assert join.index('"phone|number|country code"') < join.index('"already registered"')


def test_the_door_asks_for_the_number_on_the_join_too():
    door = _swift("Views/Door.swift")
    assert "Your email, and a phone number if you like. You\\u{2019}ll join the waitlist" in door
    assert "if !logIn {\n                    field(\"Phone \\u{00B7} optional\")" in door
    assert 'phone: digits.isEmpty ? "" : country + digits)' in door.split("} else if joining {", 1)[1]
    assert "By adding your number, you agree FAM may text you once" in door


def test_the_story_waits_while_the_viewers_list_is_read():
    """A tap before the list arrived (the web's `openStoryViewers`): the story
    pauses, and a failed read says so rather than leaving a dead button."""
    stories = _swift("Views/Stories.swift")
    assert "watchersOpen || askingWatchers { return true }" in stories
    opened = stories.split("private func openWatchers() {", 1)[1].split("\n    }\n", 1)[0]
    assert "askingWatchers = true" in opened and "askingWatchers = false" in opened
    assert 'model.nowPlaying.say("Could not load who has seen this")' in opened
    assert "try?" not in opened
    # The web's toast, word for word.
    web = (ROOT / "static" / "index.html").read_text()
    assert 'toast("Could not load who has seen this")' in web


def test_no_rail_end_is_watched_once_view_more_is_gone():
    daily = _swift("Views/DailyView.swift")
    for gone in ("RailEndKey", "markEnd(", "atEnd", "VIEW MORE"):
        assert gone not in daily, gone
