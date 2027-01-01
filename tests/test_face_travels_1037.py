"""PROBLEMS.md §1037: a face travels to its profile (the owner's option A).

"Build option A", 12.31.26, from the deck of five. The picture that was tapped
flies to the top of the profile; Back sends it home. The movement itself is
checked in a browser (`tools/smoke_preview.py`); this holds the pieces it
stands on, and the iPhone's half, which nothing here can run.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = (ROOT / "static" / "index.html").read_text()
IOS = ROOT / "ios" / "FAM" / "FAM"
FLIGHT = (IOS / "FaceFlight.swift").read_text()
MOTION = (IOS / "Motion.swift").read_text()
SOCIAL = (IOS / "Social.swift").read_text()
PERSON = (IOS / "Views" / "PersonView.swift").read_text()
DAILY = (IOS / "Views" / "DailyView.swift").read_text()

#: Web token -> iPhone token: one movement, one set of times.
TIMES = {"face": "face", "face-back": "faceBack", "face-page": "facePage",
         "face-page-back": "facePageBack", "face-part": "facePart",
         "face-part-at": "facePartAt", "face-stagger": "faceStagger"}


def _web(name: str) -> int:
    return int(re.search(rf"--dur-{name}:(\d+)ms", INDEX).group(1))


def test_both_apps_move_it_at_the_same_times():
    for web, app in TIMES.items():
        ms = _web(web)
        assert f'msToken("--dur-{web}", {ms})' in INDEX, web
        assert float(re.search(rf"\b{app} = ([\d.]+)", MOTION).group(1)) == ms / 1000, web
    assert "controlPoints: 0.32, 0.72, 0, 1" in FLIGHT


def test_the_way_home_is_shorter_and_the_parts_are_in_soon_after():
    assert _web("face-back") < _web("face") <= 450
    last = _web("face-part-at") + 4 * _web("face-stagger") + _web("face-part")
    assert last <= 450


def test_the_flying_picture_has_a_class_of_its_own():
    """`.motion-face` is the small faces' and scales from a corner: the copy
    landed up and left of its place while it wore that name."""
    fly = INDEX[INDEX.index("function flyFace("):]
    assert 'g.className = "face-flight"' in fly[:400]
    assert "motion-face" not in fly[:1600]


def test_a_profile_is_drawn_with_the_name_and_picture_that_were_tapped():
    start = INDEX.index("  async function openPersonProfile(") if "  async function openPersonProfile(" in INDEX \
        else INDEX.index("  function openPersonProfile(")
    body = INDEX[start:start + 3500]
    assert "rowPeople[handle]" in body and "Motion.pressedFace()" in body
    assert body.index("Object.assign({}, viewingProfile, { name: name") < body.index("showScreen(")
    # Read off the first frame, so nothing waits for the server.
    assert body.index("showScreen(") < body.index("renderFriendProfile(viewingProfile)")


def test_the_people_drawn_as_rows_go_with_the_account():
    """Their names and pictures were still there for the next listener."""
    out = INDEX[INDEX.index("a friends list left in a variable is the previous listener's data"):][:400]
    assert "rowPeople = Object.create(null);" in out
    assert "var rowPeople = Object.create(null);" in INDEX, "a handle may be `constructor`"


def test_iphone_home_is_where_the_face_is_now():
    """The outside review: it flew to where the face had been, though the row
    had gone (unfriended from the profile) or held somebody else."""
    home = FLIGHT[FLIGHT.index("func home(_ id"):FLIGHT.index("// MARK: Drawing it")]
    after = home[home.index("close()"):]
    assert "spot.present && Self.same(spot.handle, handle)" in after
    assert "self.fade(f, for:" in after
    assert "spot.present = false" in FLIGHT


def test_iphone_one_persons_flight_is_not_carried_on_as_anothers():
    assert "Self.same(f.handle, handle) ? now : nil" in FLIGHT


def test_iphone_reduced_motion_opens_it_as_any_other_screen():
    for name in ("func leave(for", "func home(_ id"):
        body = FLIGHT[FLIGHT.index(name):]
        assert "guard !Motion.reduced," in body[:700], name


def test_iphone_faces_keep_their_picture():
    """The recording's flash of initials: `AsyncImage` asked again."""
    face = DAILY[DAILY.index("struct Face: View"):]
    face = face[:face.index("\n}\n")]
    assert "FaceDrawing(" in face and "FaceSpotReader(" in face and "AsyncImage(" not in face
    assert "FacePictures.held(url)" in FLIGHT


def test_iphone_the_copy_takes_no_touches_and_always_comes_down():
    assert "over.isUserInteractionEnabled = false" in FLIGHT
    done = FLIGHT[FLIGHT.index("private func finish("):]
    for line in ("f.spot?.away = false", "f.landed?()", "f.window.isHidden = true"):
        assert line in done[:300], line
    # A profile that never answers is not left under a still copy.
    assert "if !f.moving { self?.finish(f) }" in FLIGHT


def test_iphone_the_page_opens_and_closes_without_a_movement_of_its_own():
    assert "still.disablesAnimations = person.flight != 0" in SOCIAL
    assert SOCIAL.count("ScreenStill.next()") == 2
    assert "let stays = ScreenStill.take()" in MOTION


def test_iphone_nothing_flies_from_a_sheet_or_a_story():
    after = SOCIAL[SOCIAL.index("func openAfterClose("):]
    assert after.index("FaceFlight.shared.forget()") < after.index("self?.open(route)")
    chat = (IOS / "Views" / "ChatView.swift").read_text()
    assert "FaceFlight.shared.forget()" in chat


def test_iphone_the_profile_is_whole_when_no_face_brought_it():
    assert "_risen = State(initialValue: open.flight == 0)" in PERSON
    assert "_landed = State(initialValue: open.flight == 0)" in PERSON
    assert "SocialBackButton { goBack() }" in PERSON


def test_iphone_a_quick_tap_flies_too():
    """§1053: a quick tap in a scrolling row runs the button's action before
    SwiftUI has redrawn it pressed, so the press was empty and the profile
    slid in like any other screen. The window says where the finger landed."""
    dismiss = (IOS / "KeyboardDismiss.swift").read_text()
    offered = dismiss[dismiss.index("shouldReceive touch: UITouch"):]
    assert offered.index("FaceFlight.shared.touched(") < offered.index("guard let top = keyboardTop")
    found = FLIGHT[FLIGHT.index("private func pressedFace(of"):FLIGHT.index("private static func said(")]
    assert "contains(touch.at)" in found and "touch.when) < 1.5" in found
    assert "touch = nil" in FLIGHT[FLIGHT.index("func forget()"):][:80]
    # The walk on the simulator fails when the face did not move.
    film = (ROOT / "ios" / "FAM" / "Demo" / "film_home.py").read_text()
    assert "flew(device, 3)" in film
