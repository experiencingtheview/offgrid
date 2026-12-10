#!/bin/sh
# Open the OffGrid Studio page after boot when the local hub answers.
set -u
umask 077

if [ -z "${TERMUX_VERSION:-}" ] && [ "${PREFIX:-}" != *com.termux* ]; then
  exit 0
fi
[ -n "${HOME:-}" ] || exit 0

PORT="${OFFGRID_HUB_PORT:-8099}"
URL="http://127.0.0.1:$PORT/"
STATE_DIR="${OFFGRID_HUB_STATE_DIR:-$HOME/.offgrid/termux-hub}"
LOG="$STATE_DIR/boot-open.log"
if ! mkdir -p "$STATE_DIR" 2>/dev/null; then
  LOG="${TMPDIR:-/tmp}/offgrid-boot-open.log"
fi

log() {
  printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S' 2>/dev/null || true)" "$*" >>"$LOG" 2>/dev/null || true
}

WAIT="${OFFGRID_BOOT_WAIT_SECONDS:-60}"
case "$WAIT" in
  ''|*[!0-9]*) WAIT=60 ;;
esac

probe() {
  if command -v curl >/dev/null 2>&1; then
    curl -fsS --max-time 2 "${URL}health" >/dev/null 2>&1
    return $?
  fi
  if command -v python3 >/dev/null 2>&1; then
    python3 - "$URL" <<'PY' >/dev/null 2>&1
import sys
import urllib.request

urllib.request.urlopen(sys.argv[1] + "health", timeout=2).read(16)
PY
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
