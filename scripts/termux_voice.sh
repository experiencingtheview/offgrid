#!/bin/sh
# Run the OffGrid local voice helper in the foreground (default), in the
# background, or check its health. Background mode writes a private pid file
# and log under ~/.offgrid/voice so the hub or boot hook can supervise it.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PY="${OFFGRID_VOICE_PYTHON:-}"
if [ -z "$PY" ] && [ -n "${HOME:-}" ] &&
  [ -x "$HOME/.offgrid/voice/venv/bin/python" ]; then
  PY="$HOME/.offgrid/voice/venv/bin/python"
fi
[ -n "$PY" ] || PY=python3

. "$ROOT/scripts/termux_voice_env.sh"
offgrid_voice_library_path "$PY"

STATE_DIR="${OFFGRID_VOICE_STATE_DIR:-${HOME:-$ROOT}/.offgrid/voice}"

case "${1:-}" in
  --background|--start)
    shift
    mkdir -p "$STATE_DIR" 2>/dev/null || {
      echo "Could not create the voice state folder: $STATE_DIR" >&2
      exit 1
    }
    chmod 700 "$STATE_DIR" 2>/dev/null || true
    PID_FILE="$STATE_DIR/helper.pid"
    LOG_FILE="$STATE_DIR/helper.log"
    if [ -f "$PID_FILE" ]; then
      old_pid=$(cat "$PID_FILE" 2>/dev/null || true)
      case "$old_pid" in
        ''|*[!0-9]*) ;;
        *)
          if kill -0 "$old_pid" 2>/dev/null; then
            echo "OffGrid local voice helper is already running (pid $old_pid)."
            exit 0
          fi
          ;;
      esac
    fi
    if command -v setsid >/dev/null 2>&1; then
      setsid nohup "$PY" "$ROOT/scripts/termux_voice.py" "$@" \
        >> "$LOG_FILE" 2>&1 < /dev/null &
    else
      nohup "$PY" "$ROOT/scripts/termux_voice.py" "$@" \
        >> "$LOG_FILE" 2>&1 < /dev/null &
    fi
    pid=$!
    printf '%s\n' "$pid" > "$PID_FILE"
    chmod 600 "$PID_FILE" 2>/dev/null || true
    echo "Started OffGrid local voice helper (pid $pid)."
    echo "Log: $LOG_FILE"
    exit 0
    ;;
  --stop)
    PID_FILE="$STATE_DIR/helper.pid"
    if [ ! -f "$PID_FILE" ]; then
      echo "OffGrid local voice helper is not running."
      exit 0
    fi
    pid=$(cat "$PID_FILE" 2>/dev/null || true)
    case "$pid" in
      ''|*[!0-9]*)
        echo "Invalid pid file: $PID_FILE" >&2
        rm -f "$PID_FILE"
        exit 1
        ;;
    esac
    if kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
      waited=0
      while [ "$waited" -lt 20 ] && kill -0 "$pid" 2>/dev/null; do
        sleep 0.1
        waited=$((waited + 1))
      done
      if kill -0 "$pid" 2>/dev/null; then
        kill -9 "$pid" 2>/dev/null || true
      fi
      echo "Stopped OffGrid local voice helper (pid $pid)."
    else
      echo "OffGrid local voice helper was not running."
    fi
    rm -f "$PID_FILE"
    exit 0
    ;;
  --status)
    exec "$PY" "$ROOT/scripts/termux_voice.py" --check
    ;;
esac

exec "$PY" "$ROOT/scripts/termux_voice.py" "$@"
