"""Keep the voice's reference recording on the app, once (PROBLEMS.md §965).

Run on the machine that holds the full rights record (the owner's Mac):

    FAM_APP_URL=https://familiarize.net VOICE_REGISTRY_TOKEN=... \\
        python tools/upload_reference.py

It runs the same rights check as `tools/pack_for_pod.py` and sends the
recording with the **minimal** record - the three answers, nothing that
identifies the speaker. From then on a new pod with no voice fetches it from
the app at boot (`voice_worker/reference.py`), so the pod watchdog's pods and
every pod deployed by hand speak without a copy step.

`--reference PATH` names another recording; the default is the one the
engine clones. The token is read from the environment, never printed.
"""
from __future__ import annotations

import argparse
import base64
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--reference", help="the recording to keep")
    args = parser.parse_args(argv)

    import httpx

    import pack_for_pod

    app = (os.environ.get("FAM_APP_URL") or "").strip().rstrip("/")
    token = (os.environ.get("VOICE_REGISTRY_TOKEN") or "").strip()
    if not app or not token:
        print("Set FAM_APP_URL and VOICE_REGISTRY_TOKEN (the app's value).")
        return 2
    reference = (pathlib.Path(args.reference).expanduser() if args.reference
                 else pack_for_pod.reference_default())
    voice = pack_for_pod.check_reference(reference)  # refuses, with the reason
    body = {"name": reference.name,
            "recording": base64.b64encode(reference.read_bytes()).decode("ascii"),
            "rights": voice["minimal"]}
    resp = httpx.put(f"{app}/api/voice/reference", json=body, timeout=60.0,
                     headers={"Authorization": f"Bearer {token}"})
    if resp.status_code != 200:
        detail = ""
        try:
            detail = resp.json().get("detail", "")
        except ValueError:
            pass
        print(f"The app refused it: HTTP {resp.status_code} {detail}".strip())
        return 1
    kept = resp.json()
    print(f"Kept on the app: {kept.get('name')} ({kept.get('sha256', '')[:16]}…), "
          f"{kept.get('bytes')} bytes. A new pod fetches it at boot.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
