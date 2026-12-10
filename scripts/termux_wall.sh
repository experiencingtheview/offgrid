#!/bin/sh
# OffGrid wall-phone helpers: open the page, restart the hub, check the setup.
set -u
umask 077

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd) || exit 1
HUB="$ROOT/scripts/termux_hub.sh"
PORT="${OFFGRID_HUB_PORT:-8099}"
URL="http://127.0.0.1:$PORT/"
STATE_DIR="${OFFGRID_HUB_STATE_DIR:-${HOME:-}/.offgrid/termux-hub}"
LOG="${OFFGRID_HUB_LOG:-$STATE_DIR/studio-hub.log}"

say() {
  printf '%s\n' "$*"
}

die() {
  printf '%s\n' "$*" >&2
  exit 1
}

usage() {
  cat <<'EOF'
Usage: sh scripts/termux_wall.sh <status|open|restart|doctor|--help>

  status   show the hub, battery and saved sign-in limits
  open     open the Studio page in the phone's browser
  restart  stop the hub, then start it again in the background
  doctor   check the hub, boot hook, browser tools, key file and disk
  --help   show this help

Run this inside Termux on the wall phone.
EOF
}

termux_guard() {
  if [ -z "${TERMUX_VERSION:-}" ] && [ "${PREFIX:-}" != *com.termux* ]; then
    die "run this inside Termux on the phone, not in a desktop terminal."
  fi
}

open_url() {
  if command -v termux-open-url >/dev/null 2>&1; then
    if termux-open-url "$URL"; then
      return 0
    fi
  fi
  if command -v am >/dev/null 2>&1; then
    am start -a android.intent.action.VIEW -d "$URL" >/dev/null
    return $?
  fi
  die "neither termux-open-url nor am is available; open $URL by hand."
}

case "${1:-}" in
  --help|-h)
    usage
    exit 0
    ;;
  "")
    usage >&2
    exit 2
    ;;
  status|open|restart|doctor)
    ;;
  *)
    usage >&2
    exit 2
    ;;
esac

termux_guard
[ -n "${HOME:-}" ] || die "HOME is not set."
[ -f "$HUB" ] || die "hub script is missing: $HUB"

case "$1" in
  status)
    exec sh "$HUB" --status
    ;;
  open)
    open_url
    ;;
  restart)
    sh "$HUB" --stop || die "the hub did not stop cleanly; check the output above."
    mkdir -p "$STATE_DIR" || die "could not create the state directory: $STATE_DIR"
    if command -v nohup >/dev/null 2>&1; then
      nohup sh "$HUB" >>"$LOG" 2>&1 </dev/null &
    else
      sh "$HUB" >>"$LOG" 2>&1 </dev/null &
    fi
    pid=$!
    say "Restarted the hub in the background (pid $pid)."
    say "Log: $LOG"
    say "Check: sh $0 status"
    ;;
  doctor)
    say "OffGrid wall-phone check"
    say "  root: $ROOT"
    if sh "$HUB" --status; then
      :
    else
      say "  warning: hub status failed."
    fi
    hook_found=0
    for hook in "$HOME/.termux/boot"/*; do
      [ -f "$hook" ] || continue
      if [ "$hook_found" -eq 0 ]; then
        say "  boot hook:"
        hook_found=1
      fi
      say "    $hook"
    done
    if [ "$hook_found" -eq 0 ]; then
      say "  boot hook: none (optional; see docs/TERMUX_HUB.md)"
    fi
    tools=""
    if command -v termux-open-url >/dev/null 2>&1; then
      tools="$tools termux-open-url"
    fi
    if command -v am >/dev/null 2>&1; then
      tools="$tools am"
    fi
    if [ -n "$tools" ]; then
      say "  open tools:$tools"
    else
      say "  open tools: missing (termux-open-url or am)"
    fi
    key="$STATE_DIR/studio-key"
    if [ -f "$key" ]; then
      mode=$(stat -c %a "$key" 2>/dev/null || stat -f %Lp "$key" 2>/dev/null || true)
      if [ "$mode" = "600" ]; then
        say "  key mode: 600"
      else
        say "  key mode: ${mode:-unknown} (expected 600)"
      fi
    else
      say "  key: not created yet"
    fi
    if command -v df >/dev/null 2>&1; then
      free=$(df -Pk "$HOME" 2>/dev/null | awk 'NR==2 {printf "%.1f GB", $4/1048576}')
      if [ -n "$free" ]; then
        say "  disk free: $free"
      fi
    fi
    if command -v python3 >/dev/null 2>&1; then
      say "  python3: $(python3 --version 2>&1)"
    else
      say "  python3: missing"
    fi
    ;;
esac
