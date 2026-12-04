

def test_the_doors_dark_reaches_the_top_of_the_phone():
    # §776: the band above the screen is the frame's, and was white in the
    # light theme over the dark door.
    import pathlib
    import re

    html = (pathlib.Path(__file__).resolve().parent.parent / "static" / "index.html").read_text(encoding="utf-8")
    rule = re.search(r"  \.frame:has\(> \.screen\.ob\.active\), \.frame:has\(> \.screen\.auth-dark\.active\), "
                     r"html\.ob-boot \.frame\{[^}]*\}", html).group(0)
    assert "#2A2733" in rule and "radial-gradient(420px 320px at 85% 8%" in rule
    # Clear over it once landed, never while arriving over another screen.
    assert (".frame > .screen.ob.active:not(.arriving), .frame > .screen.auth-dark.active:not(.arriving)"
            "{ background:transparent; }") in html
