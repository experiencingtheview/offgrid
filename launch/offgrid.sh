#!/bin/sh
# OffGrid launcher (Linux / macOS).
#
# With no arguments it opens the one-click setup in the browser. Explicit
# commands still get the bundled model server started first. Works with a
# private or system Python, whichever exists first.

set -u

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)
PORT="${OFFGRID_PORT:-8089}"
BASE="http://127.0.0.1:$PORT/v1"

# ---- python ---------------------------------------------------------------
# The private runtime is shipped/downloaded code, so its canonical tree digest
# must match the shipped per-platform value before any of it is executed.  The
# verification is read-only and runs in the shell/PowerShell bootstrap helper.
verify_private_runtime() {
  if [ ! -f "$HERE/bootstrap.sh" ]; then
    echo "OffGrid: bootstrap.sh is missing; cannot verify the private Python runtime." >&2
    return 1
  fi
  sh "$HERE/bootstrap.sh" --verify-only "$ROOT/runtime/python"
}

PY=""
if [ -e "$ROOT/runtime/python" ] || [ -L "$ROOT/runtime/python" ]; then
  if ! verify_private_runtime; then
    echo "OffGrid: the private Python runtime failed its integrity check." >&2
    echo "Delete the runtime/python folder and run OffGrid again." >&2
    exit 1
  fi
  if [ -x "$ROOT/runtime/python/bin/python3" ]; then
    PY="$ROOT/runtime/python/bin/python3"
  elif [ -x "$ROOT/runtime/python/python.exe" ]; then
    PY="$ROOT/runtime/python/python.exe"
  fi
elif command -v python3 >/dev/null 2>&1; then
  PY=$(command -v python3)
elif command -v python >/dev/null 2>&1; then
  PY=$(command -v python)
fi

# Removing the Python-install step is the difference between "works" and
# "double-click does nothing" for most people. The runtime stays in this folder.
if [ -z "$PY" ]; then
  if [ -f "$HERE/bootstrap.sh" ]; then
    if ! sh "$HERE/bootstrap.sh"; then
      echo "OffGrid: setup could not install its private Python runtime." >&2
      exit 1
    fi
    if [ -x "$ROOT/runtime/python/bin/python3" ]; then
      if ! verify_private_runtime; then
        echo "OffGrid: the downloaded Python runtime failed its integrity check." >&2
        exit 1
      fi
      PY="$ROOT/runtime/python/bin/python3"
    fi
  fi
fi

if [ -n "$PY" ] && ! "$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
  # An old system Python is worse than no Python: setup would fail later with
  # a syntax error. Use the private runtime instead, exactly as if none existed.
  PY=""
  if [ -f "$HERE/bootstrap.sh" ] && sh "$HERE/bootstrap.sh" && [ -x "$ROOT/runtime/python/bin/python3" ]; then
    if ! verify_private_runtime; then
      echo "OffGrid: the downloaded Python runtime failed its integrity check." >&2
      exit 1
    fi
    PY="$ROOT/runtime/python/bin/python3"
  fi
fi

if [ -z "$PY" ]; then
  echo "OffGrid: setup could not find or install a compatible Python runtime." >&2
  echo "Check the internet connection and run this again." >&2
  exit 1
fi

export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"

# ---- helpers --------------------------------------------------------------
probe() {
  "$PY" - "$BASE" <<'PYEOF' >/dev/null 2>&1
import sys, urllib.request
try:
    urllib.request.urlopen(sys.argv[1] + "/models", timeout=2).read(64)
except Exception:
    raise SystemExit(1)
PYEOF
}

BOOT_ID=$(cat /proc/sys/kernel/random/boot_id 2>/dev/null || true)
[ -n "$BOOT_ID" ] || BOOT_ID=-

pid_start_time() {
  stat=$(cat "/proc/$1/stat" 2>/dev/null) || return 1
  rest=${stat##*) }
  set -- $rest
  [ "$#" -ge 20 ] || return 1
  shift 19
  printf '%s\n' "$1"
}

read_model_pid() {
  # A PID by itself is not enough: after a reboot or PID reuse it can point at
  # an unrelated process.  Only trust a record with this boot ID and a matching
  # process start time.
  [ -f "$1" ] || return 1
  read -r pid start stored_boot extra < "$1" || return 1
  case "$pid" in
    ''|*[!0-9]*) return 1 ;;
  esac
  [ "$pid" -gt 0 ] 2>/dev/null || return 1
  [ -n "$start" ] && [ -n "$stored_boot" ] || return 1
  [ "$stored_boot" = "$BOOT_ID" ] || return 1
  current=$(pid_start_time "$pid" || true)
  [ -n "$current" ] && [ "$current" = "$start" ] || return 1
  printf '%s\n' "$pid"
}

record_model_pid() {
  # The Termux hub validates this record against the boot ID and start time.
  pid="$1"
  file="$2"
  start=$(pid_start_time "$pid" || true)
  tmp="$file.tmp.$$"
  if printf '%s %s %s\n' "$pid" "${start:--}" "$BOOT_ID" > "$tmp"; then
    mv "$tmp" "$file"
  else
    rm -f "$tmp"
    return 1
  fi
}

mkdir -p "$ROOT/logs" "$ROOT/run"
# The Termux hub sets this so its private state can stop the model server it
# started; normal launches keep the existing run/llama.pid behavior.
MODEL_PID_FILE="${OFFGRID_MODEL_PID_FILE:-$ROOT/run/llama.pid}"

# ---- model server ---------------------------------------------------------
# The setup command starts and owns the model server itself. Starting a second
# copy here would make a double-click wait for the same model twice (and leave
# an orphan process when the setup window closes).
if [ "$#" -eq 0 ]; then
  exec "$PY" -m offgrid easy
fi
if [ "${1:-}" = "easy" ]; then
  shift
  exec "$PY" -m offgrid easy "$@"
fi

MODEL=$(find "$ROOT/models" -maxdepth 1 -name '*.gguf' 2>/dev/null | head -n 1)
SERVER=""
IS_TERMUX=0
if [ -n "${TERMUX_VERSION:-}" ]; then IS_TERMUX=1; fi
case "${PREFIX:-}" in
  *com.termux*) IS_TERMUX=1 ;;
esac
for candidate in "$ROOT/runtime/llama/llama-server" "$ROOT/runtime/llama/build/bin/llama-server"; do
  if [ -x "$candidate" ]; then SERVER="$candidate"; break; fi
done
if [ -z "$SERVER" ] && [ -d "$ROOT/runtime/llama" ]; then
  SERVER=$(find "$ROOT/runtime/llama" -name 'llama-server' -type f 2>/dev/null | head -n 1)
fi
if [ -z "$SERVER" ] && [ "$IS_TERMUX" = 1 ]; then
  # Android cannot execute the glibc desktop engine. Termux's llama-cpp
  # package installs a native Bionic llama-server under $PREFIX/bin.
  SERVER=$(command -v llama-server 2>/dev/null || true)
fi

# Only the hub asks this launcher to reuse a model across Studio restarts.
# Normal launches still write run/llama.pid, but do not trust a stale PID.
EXISTING_MODEL=""
if [ -n "${OFFGRID_MODEL_PID_FILE:-}" ]; then
  EXISTING_MODEL=$(read_model_pid "$MODEL_PID_FILE" || true)
fi

lock_holder() {
  if [ -L "$model_lock" ]; then
    readlink "$model_lock" 2>/dev/null || true
  elif [ -f "$model_lock/pid" ]; then
    cat "$model_lock/pid" 2>/dev/null || true
  fi
}

release_model_lock() {
  holder=$(readlink "$model_lock" 2>/dev/null || true)
  if [ "$holder" = "$$" ]; then
    rm -f "$model_lock" 2>/dev/null || true
  fi
}

acquire_model_lock() {
  if [ ! -e "$model_lock" ] && [ ! -L "$model_lock" ]; then
    if ln -s "$$" "$model_lock" 2>/dev/null; then
      return 0
    fi
  fi
  # An older lock can be a directory without a complete holder record. Give
  # a launcher that just created it a moment to write its PID first.
  holder=$(lock_holder)
  case "$holder" in
    ''|*[!0-9]*)
      sleep 1
      holder=$(lock_holder)
      ;;
  esac
  case "$holder" in
    ''|*[!0-9]*) ;;
    *)
      if kill -0 "$holder" 2>/dev/null; then
        return 1
      fi
      ;;
  esac
  guard="${model_lock}.reclaim"
  mkdir "$guard" 2>/dev/null || return 1
  # Re-read under the guard: another launcher may have replaced the lock.
  holder=$(lock_holder)
  case "$holder" in
    ''|*[!0-9]*) ;;
    *)
      if kill -0 "$holder" 2>/dev/null; then
        rmdir "$guard" 2>/dev/null || true
        return 1
      fi
      ;;
  esac
  if [ -d "$model_lock" ] && [ ! -L "$model_lock" ]; then
    rm -rf "$model_lock" 2>/dev/null || true
  else
    rm -f "$model_lock" 2>/dev/null || true
  fi
  if ln -s "$$" "$model_lock" 2>/dev/null; then
    rmdir "$guard" 2>/dev/null || true
    return 0
  fi
  rmdir "$guard" 2>/dev/null || true
  return 1
}

start_model_server() {
  # The hub can ask from two places: its Studio launcher and the fleet
  # watcher.  An atomic symlink lock keeps those starts from racing and
  # overwriting the same PID file.
  model_lock="${MODEL_PID_FILE}.lock"
  if ! acquire_model_lock; then
    echo "OffGrid: another model start is in progress."
    return 0
  fi
  trap 'release_model_lock 2>/dev/null || true' EXIT HUP INT TERM
  # Another launcher may have finished between our first PID read and the
  # lock.  Trust the PID file only after the lock is held.
  EXISTING_MODEL=$(read_model_pid "$MODEL_PID_FILE" || true)
  START_MODEL=1
  if [ -n "$EXISTING_MODEL" ] && kill -0 "$EXISTING_MODEL" 2>/dev/null; then
    # A previous Studio restart may still be loading this server. Wait for it
    # instead of starting a second copy and overwriting its PID.
    START_MODEL=0
    if ! probe; then
      echo "OffGrid: waiting for the model server already loading (pid $EXISTING_MODEL)..."
      waited=0
      while [ "$waited" -lt 60 ] && ! probe; do
        sleep 1
        waited=$((waited + 1))
      done
      if ! probe; then
        echo "OffGrid: the existing model server is not ready yet; continuing without starting a second copy." >&2
      fi
    fi
  fi

  if [ -n "$MODEL" ] && [ -x "$SERVER" ] && [ -z "${OFFGRID_NO_SERVER:-}" ] && [ "$START_MODEL" = 1 ]; then
    if ! probe; then
      echo "OffGrid: loading $(basename "$MODEL") on port $PORT (first token takes a moment)..."
      set -- -m "$MODEL" --host 127.0.0.1 --port "$PORT" \
        -c "${OFFGRID_CONTEXT:-8192}" --jinja
      # The Termux hub sets OFFGRID_REASONING=off so thinking models answer
      # short hub questions directly instead of spending the whole reply
      # budget on hidden reasoning. Older engines without the flag keep the
      # old behavior.
      if [ -n "${OFFGRID_REASONING:-}" ] &&
        "$SERVER" --help 2>&1 | grep -qE -- '(^|[[:space:]])--reasoning([[:space:]=]|$)'; then
        set -- "$@" --reasoning "$OFFGRID_REASONING"
      fi
      "$SERVER" "$@" >>"$ROOT/logs/llama.log" 2>&1 &
      record_model_pid "$!" "$MODEL_PID_FILE"
      waited=0
      while [ "$waited" -lt 180 ]; do
        if probe; then break; fi
        sleep 1
        waited=$((waited + 1))
      done
          if ! probe; then
      echo "OffGrid: the model server did not come up. Last log lines:" >&2
        tail -n 20 "$ROOT/logs/llama.log" >&2
        echo "Continuing anyway; run 'offgrid doctor' once it is fixed." >&2
      fi
    fi
  fi
  release_model_lock
  trap - EXIT HUP INT TERM
}

# The Termux hub runs this without Studio to bring the phone model up when a
# peer goes away. It shares the same PID record and log as a normal start.
if [ "${1:-}" = "__model-start" ]; then
  start_model_server
  exit 0
fi

start_model_server

# Studio is a separate process.  Point it at the model server this launcher
# starts when one is available.  When the phone hub skips the model because a
# peer answers, this still points a later fallback at the right port.
if [ -z "${OFFGRID_ENDPOINT:-}" ] && [ -n "$MODEL" ] && [ -x "$SERVER" ]; then
  # The hub needs this endpoint even when it skipped the model, so a later
  # fallback reaches the same port.  A normal launch only changes its endpoint
  # to a server that actually answers, so a failed start keeps the user's
  # configured endpoint instead of a dead local port.
  if [ -n "${OFFGRID_NO_SERVER:-}" ] || [ -n "${OFFGRID_MODEL_PID_FILE:-}" ] || probe; then
    export OFFGRID_ENDPOINT="$BASE"
  fi
fi

# ---- the agent ------------------------------------------------------------
exec "$PY" -m offgrid "$@"
