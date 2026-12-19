#!/bin/sh
# Read-only proof check for the OffGrid phone hub in Termux.
#
# Runs only the hub status, the read-only self-test, and the battery probe.
# It starts nothing, stops nothing, changes no settings and writes no files.
set -u

ROOT=$(CDPATH= cd "$(dirname "$0")/.." 2>/dev/null && pwd) || {
  echo "termux_real_check: could not find the OffGrid folder" >&2
  exit 2
}
PY=${OFFGRID_REAL_CHECK_PYTHON:-python3}

usage() {
  cat <<'EOF'
Usage: sh scripts/termux_real_check.sh [--help]

Read-only phone hub proof check. Prints a shareable summary from:
  1. sh scripts/termux_hub.sh --status
  2. python3 scripts/termux_selftest.py
  3. python3 scripts/termux_battery.py probe

It starts nothing, stops nothing, writes no files and changes no settings.
The output has paths and health details, not keys, tokens, cookies or chat text.
Battery probe exit 10 means the guard would pause; exit 12 means no usable
battery reading or invalid policy. Those are readings, not script failures.

See docs/REAL_DEVICE_PROOF.md for the full one-phone checklist.
EOF
}

case "${1:-}" in
  --help|-h)
    [ "$#" -eq 1 ] || {
      echo "termux_real_check: unexpected argument: $2" >&2
      exit 2
    }
    usage
    exit 0
    ;;
  "")
    ;;
  *)
    echo "termux_real_check: unknown option: $1 (try --help)" >&2
    exit 2
    ;;
esac

cd "$ROOT" || {
  echo "termux_real_check: could not enter the OffGrid folder: $ROOT" >&2
  exit 2
}

if ! command -v "$PY" >/dev/null 2>&1; then
  echo "termux_real_check: $PY is not installed." >&2
  echo "Run: sh scripts/termux_setup.sh" >&2
  exit 2
fi

# Keep the read-only checks from writing Python bytecode caches.
PYTHONDONTWRITEBYTECODE=1
export PYTHONDONTWRITEBYTECODE

STATUS=0

printf 'OffGrid phone hub read-only proof check\n'
printf 'OffGrid folder: %s\n' "$ROOT"
printf 'This check only reads status and health. It changes nothing.\n'

run_capture() {
  label=$1
  shift
  printf '\n== %s ==\n' "$label"
  output=""
  code=0
  output=$("$@" 2>&1) || code=$?
  if [ -n "$output" ]; then
    printf '%s\n' "$output"
  else
    printf '(no output)\n'
  fi
  printf 'exit status: %s\n' "$code"
  return "$code"
}

if [ -f scripts/termux_hub.sh ]; then
  run_capture "Hub status" sh scripts/termux_hub.sh --status
  hub_code=$?
  if [ "$hub_code" -ne 0 ]; then
    STATUS=1
  fi
else
  printf '\n== Hub status ==\nscripts/termux_hub.sh is missing.\n'
  STATUS=1
fi

if [ -f scripts/termux_selftest.py ]; then
  run_capture "Read-only self-test" "$PY" scripts/termux_selftest.py
  selftest_code=$?
  if [ "$selftest_code" -ne 0 ]; then
    STATUS=1
  fi
else
  printf '\n== Read-only self-test ==\nscripts/termux_selftest.py is missing.\n'
  STATUS=1
fi

if [ -f scripts/termux_battery.py ]; then
  run_capture "Battery probe" "$PY" scripts/termux_battery.py probe
  battery_code=$?
  case "$battery_code" in
    0)
      printf 'Note: guard decision is ALLOW, or the guard is disabled.\n'
      ;;
    10)
      printf 'Note: the guard WOULD PAUSE on this reading. This is not a failed command.\n'
      ;;
    12)
      printf 'Note: no usable battery reading or invalid policy. Check Termux:API and guard settings.\n'
      ;;
    *)
      printf 'Note: the battery probe returned an unexpected status.\n'
      ;;
  esac
else
  printf '\n== Battery probe ==\nscripts/termux_battery.py is missing.\n'
  STATUS=1
fi

printf '\n== Result ==\n'
if [ "$STATUS" -eq 0 ]; then
  printf 'Status, self-test and battery probe ran. Read the lines above.\n'
else
  printf 'A check could not run, or the self-test reported a failure.\n'
fi
printf 'Record the result in docs/REAL_DEVICE_PROOF.md evidence notes.\n'
exit "$STATUS"
