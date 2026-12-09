"""VIBE!'s text is typed the way Instagram's story editor types it (§838).

A tap on the story or Aa opens typing over the dimmed story; there is no
caption box at the bottom.
"""
import pathlib
import re

INDEX = (pathlib.Path(__file__).resolve().parent.parent / "static" / "index.html").read_text()
COMPOSER = INDEX.split('id="vibeComposer"', 1)[1].split('id="guestGateOverlay"', 1)[0]


def _fn(name):
    m = re.search(r"\n  function " + name + r"\(.*?\n  \}\n", INDEX, re.S)
    assert m, name
    return m.group(0)


def test_no_caption_box_at_the_bottom():
    css = re.search(r"\n  \.vcs-caption\{(.*?)\}", INDEX, re.S).group(1)
    assert "bottom:" not in css and "opacity:0" in css
    assert ".vcs.typing .vcs-caption{ opacity:1; pointer-events:auto; }" in INDEX
    # The words are typed in a textarea, Done and a shade end it.
    assert '<textarea class="vcs-caption" id="vcsCaption"' in COMPOSER
    assert 'id="vcsShade" onclick="vcsTextDone()"' in COMPOSER
    assert 'id="vcsDone" onclick="vcsTextDone()"' in COMPOSER


def test_typing_hides_the_tools_and_shows_done():
    for sel in (".vcs.typing .vcs-tools", ".vcs.typing .vcs-foot",
                ".vcs.typing #vcsCanvas .sc-cap", ".vcs.typing .vcs-done"):
        assert sel in INDEX, sel
    assert 'vcsTyping(tool === "text")' in _fn("vcsTool")


def test_a_tap_on_the_story_types():
    assert 'vcsTool("text", true)' in INDEX
    # A tap that only puts away a tool or a sticker does not type.
    assert 'dismiss: !!vcs.sel || !!(vcs.tool && vcs.tool !== "text")' in INDEX
    assert "wasTap && !wasTap.dismiss" in INDEX


def test_return_ends_typing_and_a_face_keeps_focus():
    key = _fn("vcsCaptionKey")
    assert 'e.key !== "Enter" || e.shiftKey || e.isComposing' in key and "vcsTextDone()" in key
    assert 'onpointerdown="event.preventDefault()"' in _fn("vcsPaintFonts")


IOS = (pathlib.Path(__file__).resolve().parent.parent / "ios" / "FAM" / "FAM" / "Views"
       / "StoryEditor.swift").read_text()


def test_ios_types_the_same_way():
    # A tap on the empty story types, unless it puts away a panel or a selection.
    assert "back.contentShape(Rectangle()).onTapGesture { ed.tappedCanvas() }" in IOS
    assert "let dismiss = !sel.isEmpty || panelOpen" in IOS
    assert "} else if !tapDismiss {\n            startTyping()" in IOS
    # The words are typed in the middle of the dimmed story; no box at the bottom.
    assert "private var box: some View" not in IOS
    assert "wordsField" in IOS and 'Button("Done") { ed.textDone() }' in IOS
    assert "hideWords: typingText" in IOS
    assert '"Tap to type, or Speak"' in IOS
