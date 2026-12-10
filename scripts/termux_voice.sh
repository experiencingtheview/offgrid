#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PY="${OFFGRID_VOICE_PYTHON:-}"
if [ -z "$PY" ] && [ -n "${HOME:-}" ] &&
  [ -x "$HOME/.offgrid/voice/venv/bin/python" ]; then
  PY="$HOME/.offgrid/voice/venv/bin/python"
fi
[ -n "$PY" ] || PY=python3
exec "$PY" "$ROOT/scripts/termux_voice.py" "$@"
