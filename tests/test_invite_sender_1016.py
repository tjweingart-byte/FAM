"""Inviting one friend on the iPhone (PROBLEMS.md §1016,
sealed-invitation-plan.md phase 3). The Swift is read as text: the iOS build
on CI compiles it, and `ios-recording.yml` sends an invite on a simulator.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import link_preview

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios" / "FAM"
ENVELOPE = (IOS / "FAM" / "SealedEnvelope.swift").read_text()
SENDER = (IOS / "FAM" / "Views" / "InviteSender.swift").read_text()
PAGE = (ROOT / "static" / "invite.html").read_text()


def _hex(rgb):
    return "0x%02X%02X%02X" % tuple(rgb)


def test_the_sealing_keeps_the_plans_times():
    beats = {n: (int(a), int(b)) for n, a, b in re.findall(
        r"static let (\w+) = SealBeat\(start: (\d+), length: (\d+)\)", ENVELOPE)}
    assert beats == {"rise": (0, 250), "slide": (250, 250), "flap": (450, 200), "stamp": (650, 150)}
    one = {n: int(v) for n, v in re.findall(r"static let (\w+): Double = (\d+)", ENVELOPE)}
    assert (one["sealed"], one["flyFrom"], one["flyLength"], one["fade"]) == (800, 700, 400, 300)
    assert one["flyFrom"] + one["flyLength"] == 1100


def test_it_is_the_envelope_the_friend_gets():
    # One object on every surface: the picture's papers, wax, seal and ink.
    names = dict(re.findall(r"(\w+) = Color\(hex: (0x\w+)\)", ENVELOPE))
    assert [names[n] for n in ("flap", "bottom", "left", "right")] == [_hex(p) for p in link_preview.PAPERS]
    assert names["writing"] == _hex(link_preview.WRITING)
    for wax in (link_preview.WAX_LIT, link_preview.WAX_DEEP, link_preview.WAX_RING):
        assert f"Color(hex: {_hex(wax)})" in ENVELOPE
    assert "CGSize(width: %d, height: %d)" % link_preview.ENVELOPE in ENVELOPE
    assert f"static let seal: CGFloat = {link_preview.SEAL}" in ENVELOPE
    assert "u(%d - Self.seal / 2), y: u(%d - Self.seal / 2)" % link_preview.SEAL_AT in ENVELOPE
    assert f"side * {link_preview.SEAL_LOGO} / FAMLetters.widthToCap" in ENVELOPE
    for hexed in ("923042", "541424", "D8C6A2", "E0D0B0"):
        assert "#" + hexed in PAGE and "0x" + hexed in ENVELOPE


def test_a_long_name_is_written_by_the_same_rules():
    sizes = link_preview.CARD_NAME_SIZES
    assert f"stride(from: CGFloat({sizes[0]}), through: {sizes[-1]}, by: -2)" in ENVELOPE
    assert f"<= {link_preview.CARD_NAME_ROOM}" in ENVELOPE
    assert "size > 18 && width(words, writing, size) > 236" in ENVELOPE


def test_the_handwriting_is_in_the_app():
    assert (IOS / "FAM" / "Fonts" / "Caveat-SemiBold.ttf").exists()
    assert "- Caveat-SemiBold.ttf" in (IOS / "project.yml").read_text()


def test_the_wordmark_on_the_wax_is_never_recoloured():
    # `FAMColor.copper` darkens in the light theme; the seal does not.
    assert "color: Color(hex: 0xE0B563)" in ENVELOPE and "FAMColor.copper" not in ENVELOPE
    theme = (IOS / "FAM" / "Theme.swift").read_text()
    width = re.search(r"widthToCap: CGFloat = \((.+)\) / 16\.9 \+ 1 \+ 0\.13 \+ 0\.22", theme).group(1)
    assert abs(sum(map(float, width.split(" + "))) / 16.9 + 1.35 - link_preview.wordmark_width(1.0)) < 0.01


def test_the_link_is_made_first_and_goes_alone():
    send = SENDER[SENDER.index("private func send()"):SENDER.index("private func reach")]
    # Asked for before any wait, and the envelope leaves only once it is in.
    assert send.index("try await make(friend)") < send.index("SealShow.flyFrom") < send.index("flight = 1")
    assert "Sharing(items: [link], invite: invite)" in send
    assert 'stamp(invite, "share_opened")' in SENDER and 'if sent, let invite' in SENDER


def test_every_way_in_asks_who_it_is_for():
    views = IOS / "FAM" / "Views"
    for name in ("FriendsView.swift", "Stories.swift", "FrontDoor.swift"):
        assert (views / name).read_text().count(".inviteSender(model, open: $") == 1, name
    # The waitlist's "Share your link" is still the member's own, as on the web.
    door = (views / "FrontDoor.swift").read_text()
    assert "Button { share = ownItems } label" in door and "invite: { inviting = true }" in door


def test_the_words_are_the_plans():
    for words in ("Who's it for?", "Invite a friend", "First name, or leave blank"):
        assert words in SENDER
    for words in ("EARLY ACCESS", "your spot is saved.", "Your spot is saved.", "Saved for you by ", "for you"):
        assert words in ENVELOPE


def test_the_recordings_way_in_is_not_in_the_app():
    project = (IOS / "project.yml").read_text()
    assert "InviteDemo" not in project and "path: Demo" not in project and "path: FAM\n" in project
    assert not list((IOS / "FAM").rglob("*Demo.swift"))


def test_the_handwriting_has_room_to_lean_out_of():
    # Without it the last letter is cut at the text's edge: "TJ" read "Tj"
    # on the first film.
    assert r'Text("\u{00A0}" + address.words + "\u{00A0}")' in ENVELOPE
