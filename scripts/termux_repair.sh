#!/usr/bin/env sh
# Check an OffGrid phone hub and print repair steps.
#
# This script is read-only for user data. It writes only one temporary doctor
# output file, then removes it. It never stops the hub, rotates the key, or
# deletes chats, models or logs.
set -u

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT" || {
  printf 'OffGrid repair: cannot enter %s\n' "$ROOT" >&2
  exit 2
}

usage() {
  cat <<'EOF'
Usage: sh scripts/termux_repair.sh [--help]

Check the OffGrid phone hub without changing user data. The checks cover the
repository, python3, the hub script syntax, the local model doctor, the hub
status, the Studio key mode, free disk space and the hub log.

Next steps are printed at the end. The full recovery steps are in
docs/PHONE_RECOVERY.md.
EOF
}

case "${1:-}" in
  "") ;;
  --help|-h)
    usage
    exit 0
    ;;
  *)
    printf 'OffGrid repair: unknown option: %s\n' "$1" >&2
    usage >&2
    exit 2
    ;;
esac

if [ -z "${HOME:-}" ]; then
  printf 'OffGrid repair: HOME is not set; run this inside Termux.\n' >&2
  exit 2
fi

STATE_DIR="${OFFGRID_HUB_STATE_DIR:-$HOME/.offgrid/termux-hub}"
KEY_FILE="${OFFGRID_HUB_KEY_FILE:-$STATE_DIR/studio-key}"
LOG_FILE="${OFFGRID_HUB_LOG:-$STATE_DIR/studio-hub.log}"
TMP_BASE="${TMPDIR:-/tmp}"
DOCTOR_OUT="$TMP_BASE/offgrid-doctor.$$.json"
DOCTOR_ERR="$TMP_BASE/offgrid-doctor.$$.err"
STATUS_OUT="$TMP_BASE/offgrid-status.$$.txt"
PROBLEMS=0

cleanup() {
  rm -f "$DOCTOR_OUT" "$DOCTOR_ERR" "$STATUS_OUT"
}
trap cleanup EXIT HUP INT TERM

say() {
  printf '%s\n' "$*"
}

ok() {
  say "  ok    $*"
}

info() {
  say "  info  $*"
}

warn() {
  say "  warn  $*"
}

fail() {
  say "  fail  $*"
  PROBLEMS=$((PROBLEMS + 1))
}

say "OffGrid phone repair check"
say "Repository: $ROOT"
say ""

# Repository files
missing=0
for required in OffGrid.sh offgrid scripts/termux_hub.sh; do
  if [ ! -e "$ROOT/$required" ]; then
    fail "missing: $required"
    missing=1
  fi
done
if [ "$missing" -eq 0 ]; then
  ok "OffGrid files are present"
fi

# Termux
if [ -n "${TERMUX_VERSION:-}" ] || [ "${PREFIX:-}" = *com.termux* ]; then
  ok "running in Termux"
else
  warn "not running in Termux; phone-only checks may be incomplete"
fi

# Python
if command -v python3 >/dev/null 2>&1; then
  PY_VERSION=$(python3 -c 'import sys; print(".".join(map(str, sys.version_info[:3])))' 2>/dev/null || true)
  ok "python3 ${PY_VERSION:-present}"
else
  fail "python3 is missing; run: sh scripts/termux_setup.sh"
fi

# Hub script syntax
if [ -f "$ROOT/scripts/termux_hub.sh" ]; then
  if sh -n "$ROOT/scripts/termux_hub.sh" 2>/dev/null; then
    ok "termux_hub.sh syntax is valid"
  else
    fail "termux_hub.sh has a syntax error"
  fi
fi

# Model doctor with a time limit
if command -v python3 >/dev/null 2>&1; then
  if command -v timeout >/dev/null 2>&1; then
    timeout 30 python3 -m offgrid doctor --json >"$DOCTOR_OUT" 2>"$DOCTOR_ERR"
    DOCTOR_RC=$?
  else
    python3 -m offgrid doctor --json >"$DOCTOR_OUT" 2>"$DOCTOR_ERR"
    DOCTOR_RC=$?
    warn "timeout is missing; doctor ran without a limit"
  fi
  case "$DOCTOR_RC" in
    0) ok "doctor finished" ;;
    124) warn "doctor timed out after 30 seconds" ;;
    *) warn "doctor needs attention (exit $DOCTOR_RC)" ;;
  esac
  if [ -s "$DOCTOR_ERR" ] && [ "$DOCTOR_RC" -ne 0 ]; then
    sed -n '1,3p' "$DOCTOR_ERR" | sed 's/^/    /'
  fi
  if [ -s "$DOCTOR_OUT" ]; then
    python3 - "$DOCTOR_OUT" <<'PY'
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        data = json.load(handle)
except Exception:
    print("  warn  doctor did not print JSON")
else:
    servers = data.get("servers") or []
    print(
        "  info  doctor: platform={} servers={} endpoint_answering={}".format(
            data.get("platform", "?"),
            len(servers),
            data.get("configured_endpoint_answering"),
        )
    )
    if not servers:
        print("  warn  doctor found no model server; run sh scripts/termux_setup.sh")
PY
  else
    warn "doctor printed no JSON output"
  fi
fi

# Hub status
if [ -f "$ROOT/scripts/termux_hub.sh" ]; then
  sh "$ROOT/scripts/termux_hub.sh" --status >"$STATUS_OUT" 2>&1
  STATUS_RC=$?
  if [ "$STATUS_RC" -ne 0 ]; then
    warn "termux_hub.sh --status exited $STATUS_RC"
  fi
  if [ -s "$STATUS_OUT" ]; then
    say "  hub status:"
    sed 's/^/    /' "$STATUS_OUT"
  fi
  if grep -q 'OffGrid hub is not running' "$STATUS_OUT" 2>/dev/null; then
    warn "the hub is not running; start it with: sh scripts/termux_hub.sh"
  elif grep -q 'leftover' "$STATUS_OUT" 2>/dev/null; then
    warn "leftover Studio or model process; run: sh scripts/termux_hub.sh --stop"
  fi
fi

# Studio key
if [ -L "$KEY_FILE" ]; then
  fail "the Studio key is a symlink: $KEY_FILE"
elif [ ! -e "$KEY_FILE" ]; then
  warn "the Studio key does not exist yet: $KEY_FILE"
elif [ ! -f "$KEY_FILE" ]; then
  fail "the Studio key is not a regular file: $KEY_FILE"
else
  KEY_MODE=$(stat -c %a "$KEY_FILE" 2>/dev/null || stat -f %Lp "$KEY_FILE" 2>/dev/null || true)
  case "$KEY_MODE" in
    600|0600) ok "Studio key mode is 600" ;;
    '') warn "could not read the Studio key mode" ;;
    *)
      fail "Studio key mode is $KEY_MODE; run: chmod 600 \"$KEY_FILE\""
      ;;
  esac
fi

# Free disk space
if command -v df >/dev/null 2>&1 && command -v awk >/dev/null 2>&1; then
  FREE_KB=$(df -Pk "$HOME" 2>/dev/null | awk 'NR==2 {print $4}')
  case "$FREE_KB" in
    ''|*[!0-9]*)
      warn "could not read free disk space"
      ;;
    *)
      FREE_MB=$((FREE_KB / 1024))
      if [ "$FREE_MB" -lt 512 ]; then
        fail "only ${FREE_MB} MB free; free space before a model download"
      elif [ "$FREE_MB" -lt 2048 ]; then
        warn "${FREE_MB} MB free; a model may need more"
      else
        ok "${FREE_MB} MB free"
      fi
      ;;
  esac
fi

# Hub log
if [ -f "$LOG_FILE" ]; then
  ok "hub log exists: $LOG_FILE"
  say "  last log lines:"
  if tail -n 3 "$LOG_FILE" 2>/dev/null | sed 's/^/    /'; then
    :
  else
    warn "could not read the end of the hub log"
  fi
else
  warn "no hub log yet: $LOG_FILE"
fi

# Optional helpers
for helper in scripts/termux_setup.sh scripts/termux_wall.sh scripts/termux_voice.sh; do
  if [ -f "$ROOT/$helper" ]; then
    ok "$helper is present"
  else
    warn "$helper is missing"
  fi
done

say ""
say "Next steps"
say "  1. Check the hub:      sh scripts/termux_hub.sh --status"
say "  2. Restart the hub:    sh scripts/termux_wall.sh restart"
say "  3. Sign out all:       sh scripts/termux_hub.sh --sign-out-all --yes"
say "  4. Repair the model:   sh scripts/termux_setup.sh; python3 -m offgrid doctor"
say "  5. Local voice:        sh scripts/termux_voice.sh"
say "  6. Wall mode:          tap Wall in Studio, or sh scripts/termux_wall.sh open"
say "  Full runbook:          docs/PHONE_RECOVERY.md"
say "  This check changes no chats, models, key, sessions or logs."
say ""

if [ "$PROBLEMS" -eq 0 ]; then
  say "Core checks passed. Review any warnings above before using the hub."
  exit 0
fi
say "Repair needed: $PROBLEMS core check(s) failed."
exit 1
