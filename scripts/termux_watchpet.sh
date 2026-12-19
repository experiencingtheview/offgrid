#!/usr/bin/env sh
# Keep the Termux hub alive after the hub or Termux stops.
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
HUB="$ROOT/scripts/termux_hub.sh"
PORT="${OFFGRID_HUB_PORT:-8099}"
JOB_ID="${OFFGRID_WATCHDOG_JOB_ID:-8099}"
PERIOD_MS=900000
STATE_DIR="${OFFGRID_HUB_STATE_DIR:-$HOME/.offgrid/termux-hub}"
case "$STATE_DIR" in
  /*) ;;
  *) STATE_DIR="$ROOT/$STATE_DIR" ;;
esac
RESULT_FILE="$STATE_DIR/watchpet-last"
JOB_FILE="$STATE_DIR/watchpet-job"
WRAPPER="$STATE_DIR/watchpet-job.sh"
LOG="$STATE_DIR/watchpet.log"
PAUSE_FILE="$STATE_DIR/battery-pause"
STOPPED_FILE="$STATE_DIR/user-stopped"
MODE_FILE="$STATE_DIR/hub-mode"
umask 077

say() {
  printf '%s\n' "$*"
}

die() {
  printf 'OffGrid watchpet: %s\n' "$*" >&2
  exit 2
}

usage() {
  cat <<'EOF'
Usage: sh scripts/termux_watchpet.sh [--check|--install|--remove|--status|--help]

  --check    check the hub now, alert and restart it when it is down (default)
  --install  schedule the check with Termux:API every 15 minutes
  --remove   cancel the scheduled check
  --status   show the job and the last check
  --help     show this help

The check posts a high-priority Termux notification and starts the hub again.
If Termux was killed, Android runs the scheduled job and the hub returns.
EOF
}

require_termux() {
  if [ -z "${TERMUX_VERSION:-}" ] && [ "${PREFIX:-}" != *com.termux* ]; then
    die "run this inside Termux on Android."
  fi
}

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

healthy() {
  command -v python3 >/dev/null 2>&1 || return 1
  if hub_https; then
    python3 - "$PORT" <<'PY' >/dev/null 2>&1
import ssl
import sys
import urllib.request

context = ssl._create_unverified_context()
urllib.request.urlopen(
    "https://127.0.0.1:%s/health" % sys.argv[1], timeout=5, context=context
).read(64)
PY
    return $?
  fi
  python3 - "$PORT" <<'PY' >/dev/null 2>&1
import sys
import urllib.request

urllib.request.urlopen("http://127.0.0.1:%s/health" % sys.argv[1], timeout=5).read(64)
PY
}

notify() {
  command -v termux-notification >/dev/null 2>&1 || return 0
  timeout 10 termux-notification \
    --id offgrid-hub-watchpet \
    --title "$1" \
    --content "$2" \
    --priority high \
    >/dev/null 2>&1 || true
}

record() {
  mkdir -p "$STATE_DIR" 2>/dev/null || true
  printf 'status=%s\nchecked=%s\nport=%s\n' "$1" "$(date +%s)" "$PORT" \
    > "$RESULT_FILE" 2>/dev/null || true
  chmod 600 "$RESULT_FILE" 2>/dev/null || true
}

hub_running() {
  [ -f "$HUB" ] || return 1
  sh "$HUB" --status-code >/dev/null 2>&1
}

start_voice_helper() {
  [ -f "$ROOT/scripts/termux_voice.sh" ] || return 0
  case "${OFFGRID_HUB_VOICE_AUTOSTART:-1}" in
    0|false|FALSE|False|no|NO|No|off|OFF|Off) return 0 ;;
  esac
  sh "$ROOT/scripts/termux_voice.sh" --start >/dev/null 2>&1 || true
}

start_hub() {
  [ -f "$HUB" ] || return 1
  mkdir -p "$STATE_DIR" 2>/dev/null || return 1
  chat_only=1
  if [ -f "$MODE_FILE" ]; then
    mode=""
    read -r mode < "$MODE_FILE" || mode=""
    if [ "$mode" = "full-team" ]; then
      chat_only=0
    fi
  fi
  if command -v setsid >/dev/null 2>&1; then
    TERMUX_VERSION="${TERMUX_VERSION:-watchpet}" \
      OFFGRID_HUB_CHAT_ONLY="$chat_only" \
      OFFGRID_HUB_PORT="$PORT" \
      OFFGRID_HUB_STATE_DIR="$STATE_DIR" \
      setsid nohup sh "$HUB" >> "$LOG" 2>&1 < /dev/null &
  else
    TERMUX_VERSION="${TERMUX_VERSION:-watchpet}" \
      OFFGRID_HUB_CHAT_ONLY="$chat_only" \
      OFFGRID_HUB_PORT="$PORT" \
      OFFGRID_HUB_STATE_DIR="$STATE_DIR" \
      nohup sh "$HUB" >> "$LOG" 2>&1 < /dev/null &
  fi
  start_voice_helper
}

wait_healthy() {
  limit="${OFFGRID_WATCHDOG_WAIT_SECONDS:-60}"
  waited=0
  while [ "$waited" -lt "$limit" ]; do
    if healthy; then return 0; fi
    sleep 2
    waited=$((waited + 2))
  done
  return 1
}

check() {
  require_termux
  if healthy; then
    record up
    exit 0
  fi
  running=0
  if hub_running; then
    running=1
  fi
  if [ -s "$PAUSE_FILE" ]; then
    # The hub supervisor may also have exited while the battery guard was
    # paused. A pause is not a crash: do not alert or restart until the hub
    # starts again and clears the marker.
    record paused
    exit 0
  fi
  if [ -e "$STOPPED_FILE" ] && [ "$running" = "0" ]; then
    record stopped
    exit 0
  fi
  waited=0
  if [ "$running" = "1" ]; then
    while [ "$waited" -lt 60 ]; do
      sleep 2
      if healthy; then
        record up
        exit 0
      fi
      waited=$((waited + 2))
    done
  fi
  notify "OffGrid hub is down" "The hub did not answer on port $PORT. I am restarting it."
  if [ -f "$HUB" ]; then
    sh "$HUB" --stop >/dev/null 2>&1 || true
    rm -f "$STOPPED_FILE"
    start_hub || true
  fi
  if wait_healthy; then
    record restarted
    notify "OffGrid hub is back" "The hub was down and is running again on port $PORT."
    exit 0
  fi
  record failed
  notify "OffGrid hub is still down" "The automatic restart failed. Open Termux and run: sh $HUB"
  exit 1
}

install_job() {
  require_termux
  command -v termux-job-scheduler >/dev/null 2>&1 || die "termux-job-scheduler is missing; install Termux:API."
  command -v python3 >/dev/null 2>&1 || die "Python is missing; run 'sh scripts/termux_setup.sh' first."
  [ -f "$HUB" ] || die "the hub script is missing: $HUB"
  mkdir -p "$STATE_DIR" 2>/dev/null || die "could not create the state directory: $STATE_DIR"
  chmod 700 "$STATE_DIR" 2>/dev/null || die "could not make the state directory private: $STATE_DIR"
  prefix="${PREFIX:-/data/data/com.termux/files/usr}"
  {
    printf '#!%s/bin/sh\n' "$prefix"
    printf 'HOME="%s"\n' "$HOME"
    printf 'PATH="%s/bin:$PATH"\n' "$prefix"
    printf 'TERMUX_VERSION="%s"\n' "${TERMUX_VERSION:-job}"
    printf 'OFFGRID_HUB_PORT="%s"\n' "$PORT"
    printf 'OFFGRID_HUB_STATE_DIR="%s"\n' "$STATE_DIR"
    printf 'export HOME PATH TERMUX_VERSION OFFGRID_HUB_PORT OFFGRID_HUB_STATE_DIR\n'
    printf 'exec sh "%s" --check\n' "$ROOT/scripts/termux_watchpet.sh"
  } > "$WRAPPER" || die "could not write the job script: $WRAPPER"
  chmod 700 "$WRAPPER" || die "could not make the job script private: $WRAPPER"
  if ! termux-job-scheduler \
    --job-id "$JOB_ID" \
    --period-ms "$PERIOD_MS" \
    --script "$WRAPPER" \
    --network none \
    --persisted true; then
    die "could not schedule the watchpet job."
  fi
  printf 'job=%s\nperiod_ms=%s\nwrapper=%s\n' "$JOB_ID" "$PERIOD_MS" "$WRAPPER" \
    > "$JOB_FILE" 2>/dev/null || true
  chmod 600 "$JOB_FILE" 2>/dev/null || true
  say "Watchpet installed: checks every 15 minutes (job $JOB_ID)."
  say "Run it now: sh $0 --check"
}

remove_job() {
  command -v termux-job-scheduler >/dev/null 2>&1 || die "termux-job-scheduler is missing; install Termux:API."
  termux-job-scheduler --cancel --job-id "$JOB_ID" >/dev/null 2>&1 || true
  rm -f "$WRAPPER" "$JOB_FILE"
  say "Watchpet job $JOB_ID removed."
}

status() {
  if [ -f "$JOB_FILE" ]; then
    say "Watchpet job $JOB_ID is installed (every 15 minutes)."
  else
    say "Watchpet job $JOB_ID is not installed."
  fi
  if [ -f "$RESULT_FILE" ]; then
    say "Last check:"
    while IFS= read -r line; do
      say "  $line"
    done < "$RESULT_FILE"
  else
    say "Last check: none yet."
  fi
}

action="${1:-}"
[ -n "$action" ] || action=--check
case "$action" in
  --check)
    check
    ;;
  --install)
    install_job
    ;;
  --remove)
    remove_job
    ;;
  --status)
    status
    ;;
  --help|-h)
    usage
    ;;
  *)
    die "unknown option: $action (try --help)"
    ;;
esac
