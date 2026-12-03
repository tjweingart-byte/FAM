"""§754: Main's iOS build failed on a stored property in an extension."""
from __future__ import annotations

import pathlib

IOS = pathlib.Path(__file__).resolve().parent.parent / "ios" / "FAM" / "FAM"


def test_no_swift_extension_holds_a_stored_property():
    """§754: `@Published var linkedPublicMix` sat in an `extension AppModel`,
    which Swift refuses ("extensions must not contain stored properties"),
    and every iOS build on Main failed. Nothing here compiles Swift, so the
    shape is checked: a `var`/`let` with no body, at the top level of an
    extension, that is not `static`."""
    import re

    found = []
    for path in sorted(IOS.rglob("*.swift")):
        depth, inside = 0, False
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("//")[0]
            if depth == 0 and re.match(r"\s*(public\s+|private\s+|fileprivate\s+)?extension\s", code):
                inside = True
            if (inside and depth == 1 and "{" not in code and "static" not in code
                    and re.match(r"\s*(@\w+\s+)*((private|fileprivate|public)(\(set\))?\s+)*(var|let)\s+\w+", code)):
                found.append(f"{path.name}:{n}: {line.strip()}")
            depth += code.count("{") - code.count("}")
            if depth == 0 and "}" in code:
                inside = False
    assert not found, found
