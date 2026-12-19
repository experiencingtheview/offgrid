#!/bin/sh
# Open the OffGrid Studio page after boot when the local hub answers.
set -u
umask 077

if [ -z "${TERMUX_VERSION:-}" ] && [ "${PREFIX:-}" != *com.termux* ]; then
  exit 0
fi
[ -n "${HOME:-}" ] || exit 0

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PORT="${OFFGRID_HUB_PORT:-8099}"
STATE_DIR="${OFFGRID_HUB_STATE_DIR:-$HOME/.offgrid/termux-hub}"
case "$STATE_DIR" in
  /*) ;;
  *) STATE_DIR="$ROOT/$STATE_DIR" ;;
esac
hub_https() {
  case "${OFFGRID_HUB_HTTPS+x}" in
    x)
      case "$OFFGRID_HUB_HTTPS" in
        1|true|TRUE|True|yes|YES|Yes|on|ON|On) return 0 ;;
        *) return 1 ;;
      esac
      ;;
  esac
  if [ -f "$STATE_DIR/hub-https" ] && [ ! -L "$STATE_DIR/hub-https" ]; then
    value=""
    read -r value < "$STATE_DIR/hub-https" || value=""
    if [ "$value" = "1" ]; then
      return 0
    fi
  fi
  return 1
}
scheme=http
if hub_https; then
  scheme=https
fi
URL="$scheme://127.0.0.1:$PORT/"
LOG="$STATE_DIR/boot-open.log"
if ! mkdir -p "$STATE_DIR" 2>/dev/null; then
  LOG="${TMPDIR:-/tmp}/offgrid-boot-open.log"
fi

log() {
  printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S' 2>/dev/null || true)" "$*" >>"$LOG" 2>/dev/null || true
}

start_voice_helper() {
  [ -f "$ROOT/scripts/termux_voice.sh" ] || return 0
  case "${OFFGRID_HUB_VOICE_AUTOSTART:-1}" in
    0|false|FALSE|False|no|NO|No|off|OFF|Off) return 0 ;;
  esac
  if [ -s "$STATE_DIR/battery-pause" ]; then
    log "voice helper skipped while the battery guard is paused"
    return 0
  fi
  if sh "$ROOT/scripts/termux_voice.sh" --start >/dev/null 2>&1; then
    log "voice helper start requested"
  else
    log "voice helper did not start"
  fi
}

start_voice_helper

WAIT="${OFFGRID_BOOT_WAIT_SECONDS:-60}"
case "$WAIT" in
  ''|*[!0-9]*) WAIT=60 ;;
esac

probe() {
  if command -v curl >/dev/null 2>&1; then
    if [ "$scheme" = "https" ]; then
      curl -kfsS --max-time 2 "${URL}health" >/dev/null 2>&1
    else
      curl -fsS --max-time 2 "${URL}health" >/dev/null 2>&1
    fi
    return $?
  fi
  if command -v python3 >/dev/null 2>&1; then
    if [ "$scheme" = "https" ]; then
      python3 - "$URL" <<'PY' >/dev/null 2>&1
import ssl
import sys
import urllib.request

context = ssl._create_unverified_context()
urllib.request.urlopen(sys.argv[1] + "health", timeout=2, context=context).read(16)
PY
    else
      python3 - "$URL" <<'PY' >/dev/null 2>&1
import sys
import urllib.request

urllib.request.urlopen(sys.argv[1] + "health", timeout=2).read(16)
PY
    fi
    return $?
  fi
  return 1
}

i=0
while [ "$i" -lt "$WAIT" ]; do
  probe && break
  sleep 1
  i=$((i + 1))
done

if ! probe; then
  log "hub health did not answer at $URL after ${WAIT}s"
  exit 1
fi

if command -v termux-open-url >/dev/null 2>&1; then
  termux-open-url "$URL" >>"$LOG" 2>&1
  rc=$?
elif command -v am >/dev/null 2>&1; then
  am start -a android.intent.action.VIEW -d "$URL" >>"$LOG" 2>&1
  rc=$?
else
  log "no termux-open-url or am to open $URL"
  exit 1
fi

log "opened $URL (status $rc)"
exit "$rc"
