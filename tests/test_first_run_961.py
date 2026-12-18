"""§961 - Phase 5 of the sign-up streamlining: "Who are you?" is the one screen.

D15: owed Terms are a tick on the step, above Next; Next refuses without it
and sends the accept before the step is left; the Terms card is held while
the first run is under way. D16: one avatar, the order name, @handle, date
of birth, place, the ambassador code behind a link. D17/D18: the date on
wheels in a small sheet, the help and the counting notice directly under the
field in the server's words. Swift cannot be compiled here: these are
contract checks on the source, as the other iOS tests are.
"""
from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
IOS = ROOT / "ios" / "FAM" / "FAM"
EDIT = (IOS / "Views" / "ProfileEdit.swift").read_text()
MODEL = (IOS / "AppModel.swift").read_text()
YOURFAM = (IOS / "YourFAM.swift").read_text()
DOOR = (IOS / "Views" / "FrontDoor.swift").read_text()
INDEX = (ROOT / "static" / "index.html").read_text()


def _swift_func(src: str, head: str) -> str:
    i = src.index(head)
    return src[i:].split("\n    func ", 1)[0].split("\n    private func ", 1)[0]


def _js_func(name: str) -> str:
    i = INDEX.index("function " + name + "(")
    return INDEX[i:INDEX.index("\n  }\n", i)]


# --- iOS: D15, the tick ------------------------------------------------------

def test_the_tick_is_on_the_step_above_next():
    assert "private var termsTick: some View" in EDIT
    assert "if termsOwed { termsTick }" in EDIT
    # The words are the Terms card's own.
    tick = EDIT[EDIT.index("private var termsTick: some View"):]
    assert "TermsSentence()" in tick[:2500]
    # Only on the first run, only while owed.
    assert re.search(r"var termsOwed: Bool \{ !editing && model\.termsOwed != nil \}", EDIT)


def test_next_refuses_without_the_tick_and_accepts_before_leaving():
    save = _swift_func(EDIT, "private func save()")
    assert "(termsOwed && !termsTicked)" in save
    assert save.index("model.acceptTerms()") < save.index("model.entry = .interests")
    assert save.index("model.acceptTerms()") < save.index("setMe(")
    # A failed accept stops the step where it is.
    assert "guard await model.acceptTerms() else" in save
    skip = _swift_func(EDIT, "private func skip()")
    assert "(termsOwed && !termsTicked)" in skip
    assert skip.index("model.acceptTerms()") < skip.index("model.entry = .interests")


def test_accept_reports_whether_it_held():
    accept = _swift_func(MODEL, "func acceptTerms()")
    assert "@discardableResult" in MODEL[MODEL.index("func acceptTerms()") - 80:MODEL.index("func acceptTerms()")]
    assert "async -> Bool" in accept[:200]


def test_the_terms_card_is_held_during_the_first_run():
    layer = DOOR[DOOR.index("struct TermsLayer: View"):]
    assert "if let owed = model.termsOwed, !model.inFirstRun" in layer[:1200]


def test_terms_are_read_before_the_run_is_decided():
    for head in ("private func afterSignIn(", "func joinWaitlist("):
        body = _swift_func(MODEL, head)
        assert body.index("await checkTerms()") < body.index("await beginEntry()"), head
    # A relaunch that resumes the run, too.
    launch = MODEL[MODEL.index("|| listener?.passwordNeeded == true) {"):]
    assert launch.index("await checkTerms()") < launch.index("await beginEntry(handoff: false)")
    # Owed Terms keep "Who are you?" in the run.
    assert "termsOwed == nil) ? .interests : .identity" in YOURFAM


# --- iOS: D16, D17, D18 ------------------------------------------------------

def test_one_avatar_the_cards_face():
    assert "if !editing { idCard } else { pictureRow }" in EDIT
    card = EDIT[EDIT.index("private var idCard: some View"):]
    assert "flow.start(hasPicture:" in card[:4400]


def test_the_ambassador_code_sits_behind_a_link():
    assert 'Text("Have a FAM Ambassador code?")' in EDIT
    assert "Button { ambassadorOpen = true }" in EDIT
    # The same field and the same save behind it.
    assert "ambassadorField" in EDIT and "saveAmbassador()" in EDIT


def test_the_date_is_on_wheels_in_a_small_sheet():
    sheet = EDIT[EDIT.index("struct BirthWheelSheet: View"):]
    assert ".datePickerStyle(.wheel)" in sheet
    assert "static let openingAge = 30" in sheet
    assert "in: ...Date()" in sheet
    assert ".presentationDetents([.height(360)])" in EDIT


def test_the_counting_notice_is_the_servers_words():
    # Drawn from `/api/activation`'s `counting.notice`, never a literal.
    assert "you.activation?.counting?.notice" in EDIT
    assert "birthNotice?.body" in EDIT
    for swift in IOS.rglob("*.swift"):
        text = swift.read_text()
        assert "counted toward" not in text.lower(), swift


def test_the_field_order_is_name_handle_birth_place():
    body = EDIT[EDIT.index("struct IdentityView"):]
    body = body[body.index("                    nameField\n"):]
    order = [body.index(x) for x in ("nameField\n", "handleField\n", "{ birthBlock }",
                                     "placeBlock\n", "{ ambassadorBlock }")]
    assert order == sorted(order)


# --- the web -----------------------------------------------------------------

def test_the_web_tick_is_above_next():
    dock = INDEX[INDEX.index('<div class="entry-dock">\n          <!-- Owed Terms'):]
    assert dock.index('id="identityTerms"') < dock.index('id="identityNextBtn"')
    # The same sentence as the Terms card.
    sentence = "I agree to FAM&rsquo;s terms and I&rsquo;m 13 or older."
    assert INDEX.count(sentence) >= 2


def test_the_web_refuses_without_the_tick_and_accepts_before_the_profile():
    assert "identityTermsAgree" in _js_func("identityMissing")
    save = _js_func("saveIdentity")
    assert save.index("saveIdentityTerms") < save.index('fetch("/api/me"')
    skip = _js_func("skipIdentity")
    assert "saveIdentityTerms" in skip
    terms = _js_func("saveIdentityTerms")
    assert 'scope: "terms", allow: true, version: TERMS ? TERMS.version' in terms


def test_the_web_card_is_held_during_the_first_run():
    check = _js_func("checkTerms")
    assert 'hold === "hold" || holdsTerms()' in check
    assert "termsHeld = true" in check
    assert "releaseTerms(id);" in INDEX
    # The door reads them before choosing its steps, and keeps the profile.
    assert 'checkTerms("hold")]' in INDEX
    assert "!(AUTH && AUTH.activation_needed) && !termsOwed()" in INDEX


def test_the_web_order_avatar_and_link():
    form = INDEX[INDEX.index('<section class="screen" id="screen-identity">'):]
    form = form[:form.index("</section>")]
    i = [form.index(x) for x in ('id="identityName"', 'id="identityHandle"',
                                 'id="identityBirth"', 'id="identityPlace"')]
    assert i == sorted(i)
    assert 'id="identityCardFace" role="button"' in form
    assert 'onclick="openIdentityAmbassador()"' in form
    assert 'document.getElementById("identityPicRow").hidden = !editing;' in INDEX


def test_no_lede_while_the_date_is_owed():
    # The owner: "Hide lede when date owed" - its room is the notice's.
    assert "private var ledeShown: Bool { editing || !birthOwed }" in EDIT
    assert "if ledeShown {" in EDIT
    assert 'document.getElementById("identityLede").hidden = identityAsksBirth();' in INDEX


def test_no_card_label_and_a_shorter_card_while_the_date_is_owed():
    # The owner: "Drop the card's label" - with a shorter card, the notice
    # fits above the dock at 375x667 on the web.
    card = EDIT[EDIT.index("private var idCard: some View"):]
    card = card[:card.index("    private var screen: some View")]
    assert card.index("if ledeShown {") < card.index('Text("How friends will see you")')
    assert ".frame(minHeight: ledeShown ? 76 : 68)" in card
    assert ".id-card-kicker\").hidden = editing || identityAsksBirth();" in INDEX
    assert ".id-card.id-card-tight{ min-height:68px;" in INDEX
