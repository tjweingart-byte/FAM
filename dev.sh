#!/usr/bin/env bash
# The whole loop in one command.
#
#   ./dev.sh          tests, checks, preview build, then serve on your LAN
#   ./dev.sh check    tests and checks only, no server
#   ./dev.sh preview  build the phone preview only
#
# The LAN address it prints is openable from a phone on the same wifi, with
# real audio and real generation. The preview file needs no server at all but
# has no model behind it - use it for layout and flow, the server for sound.
set -euo pipefail
cd "$(dirname "$0")"

PY=${PYTHON:-python3}
PORT=${PORT:-8000}
MODE=${1:-serve}

step() { printf '\n\033[1m== %s\033[0m\n' "$1"; }

# A fresh machine (or a fresh container) has none of this installed, and a
# bare "No module named pytest" reads like a broken repo rather than a missing
# step. Say the command instead.
if ! $PY -c "import pytest, fastapi, httpx" 2>/dev/null; then
  printf '\n\033[1m== Dependencies missing\033[0m\n'
  printf '  Run:  %s -m pip install -r requirements.txt\n' "$PY"
  printf '  Then: %s -m pip install playwright   (for the browser smoke test)\n' "$PY"
  exit 1
fi

if [ "$MODE" != "preview" ]; then
  # Before the tests, because tests/test_algorithm_docs.py fails while the
  # PDF and deck describe an older algorithm. Rebuilt only when it moved.
  step "Algorithm documents"
  if $PY -c "import reportlab, pptx" 2>/dev/null; then
    $PY tools/algorithm_docs.py --if-stale
  else
    printf '  \033[1mSKIPPED: reportlab or python-pptx is missing, so the algorithm PDF and deck were not rebuilt.\033[0m\n'
    printf '  Run:  %s -m pip install -r requirements-docs.txt\n' "$PY"
  fi

  step "Tests"
  # On every core when pytest-xdist is installed (§797): over an hour became
  # six minutes. A file's tests stay together on one worker, in order.
  if $PY -c "import xdist" 2>/dev/null; then
    $PY -m pytest tests/ -q -n auto --dist loadfile
  else
    printf '  (pytest-xdist is missing, so the tests run one at a time: %s -m pip install pytest-xdist)\n' "$PY"
    $PY -m pytest tests/ -q
  fi

  step "Interface parses"
  $PY tools/check_js.py

  step "Interface is styled"
  $PY tools/check_css.py

  # Speed without pitch. Needs node, and announces itself when it is missing
  # rather than passing in silence - the two properties it checks are exactly
  # the two that fail without anything erroring.
  step "Speed leaves the voice alone"
  if command -v node >/dev/null 2>&1; then
    node tools/check_stretch.js
  else
    printf '  \033[1mSKIPPED: node is missing, so the time-stretcher was not checked.\033[0m\n'
    printf '  Nothing verified that changing speed still leaves the pitch alone.\n'
  fi
fi

step "Phone preview"
$PY preview/build_preview.py
# The demo that actually gets published is the live one - the app driven by a
# real database, beside it. Leaving it out of "the whole loop in one command"
# is how a stale build gets shipped, and how the wrong file gets published.
$PY preview/build_live_preview.py

# The share landing page. Not part of either preview above: those ship
# `static/index.html`, and this is the one surface that is deliberately not
# the app - one episode, and every other control a door to the App Store.
$PY preview/build_share_preview.py
$PY tools/build_loading_demo.py
# Skipping the browser test silently is the failure this project has paid for
# twice: the run still ends "all checks passed" having never opened a browser.
# Every skip announces itself.
# A failing smoke test used to print its failure and let the run exit 0, so
# `./dev.sh check` said nothing was wrong and the shell agreed with it. That is
# the §101 shape - a check that exists is not a check that fails - and it hid a
# real failure during the change that added this line. The message stays; the
# exit code now carries it too.
smoke_failed=0
if command -v node >/dev/null 2>&1 && $PY -c "import playwright" 2>/dev/null; then
  $PY tools/smoke_preview.py \
    || { echo "  (smoke test failed - the preview still built)"; smoke_failed=1; }
  # Both previews are shipped, so both are driven. They are built from the
  # same interface but not by the same script, and only one of them is what
  # anyone is given a link to.
  $PY tools/smoke_preview.py preview/fam-live.html \
    || { echo "  (live-preview smoke test failed - the preview still built)"; smoke_failed=1; }
  # The landing page's whole value is a restriction - play works and nothing
  # else does - and a restriction passes every unit test while being broken on
  # the page. So it is pressed rather than read.
  $PY tools/smoke_landing.py \
    || { echo "  (landing smoke test failed - the preview still built)"; smoke_failed=1; }
  # Opus to the browser (§242): the decoding half only exists in a browser,
  # so one episode is played through FamAudio against a real server.
  $PY tools/smoke_opus.py \
    || { echo "  (Opus smoke test failed)"; smoke_failed=1; }
  # The activation step (§414): shown when owed, held through sign-up,
  # under 13 asked then deleted, Settings' rows and switch - a real browser
  # against a zero-spend server.
  $PY tools/smoke_activation.py \
    || { echo "  (activation smoke test failed)"; smoke_failed=1; }
  # The sealed invitation (§1007): the button fills and hands over once, and
  # coming back never sends anybody on again - a real browser, both modes.
  $PY tools/smoke_invite.py \
    || { echo "  (invitation smoke test failed)"; smoke_failed=1; }
  # A stream that breaks part-way (§685): asked again by the episode's id,
  # or what arrived played out before saying so - a real browser, no server.
  $PY tools/smoke_reconnect.py \
    || { echo "  (reconnect smoke test failed)"; smoke_failed=1; }
else
  printf '  \033[1mSKIPPED: the browser smoke test did not run.\033[0m\n'
  printf '  Nothing below was checked in a browser. To fix:\n'
  printf '    %s -m pip install playwright\n' "$PY"
  command -v node >/dev/null 2>&1 || printf '    and install node\n'
fi

# Non-zero when a browser check failed, so CI and a human read the same
# result. A skipped smoke test is still a zero - it announced itself above,
# and "not run" is a different thing from "run and failed".
[ "$MODE" = "check" ] && exit "$smoke_failed"
[ "$MODE" = "preview" ] && exit 0

# The address a phone can actually reach. localhost is useless from a phone,
# and hunting for it by hand is the manual step this removes.
LAN=$($PY - <<'PYEOF'
import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    s.connect(("8.8.8.8", 80))
    print(s.getsockname()[0])
except Exception:
    print("")
finally:
    s.close()
PYEOF
)

step "Server"
if [ -n "$LAN" ]; then
  printf '  On this machine   http://localhost:%s/app\n' "$PORT"
  printf '  \033[1mOn your phone     http://%s:%s/app\033[0m   (same wifi)\n' "$LAN" "$PORT"
else
  printf '  http://localhost:%s/app   (could not work out this machine'"'"'s LAN address)\n' "$PORT"
fi
printf '  Preview file      preview/fam-preview.html   (open anywhere, no server)\n\n'

[ -f .env ] && set -a && . ./.env && set +a
exec $PY -m uvicorn app:app --host 0.0.0.0 --port "$PORT"
