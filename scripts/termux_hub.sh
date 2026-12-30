#!/usr/bin/env sh
# Run OffGrid Studio as a keyed LAN hub inside Termux on Android.
#
# This is the no-root, no-wipe path: it installs nothing system-wide, does not
# unlock the bootloader or flash a ROM, and needs no Google account. It keeps
# Studio running on the phone for other devices on the same private network.
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

PORT="${OFFGRID_HUB_PORT:-8099}"
LAN_REPORTED_IP=""
LAN_NOTIFIED_IP=""
LAN_WARNED=0
LAN_NO_IP_CHECKS=0
LAN_WARN_AFTER=6
LAN_WATCH_PID=""
FLEET_WATCH_PID=""
CHAT_ONLY="${OFFGRID_HUB_CHAT_ONLY:-1}"
FLEET="${OFFGRID_HUB_FLEET:-0}"
# The phone-hub tier needs direct answers. Thinking models such as Qwen3.5-2B
# spend the whole reply budget on hidden reasoning without this.
OFFGRID_REASONING="${OFFGRID_REASONING:-off}"
export OFFGRID_REASONING
UPDATE_HEALTH_TIMEOUT="${OFFGRID_HUB_UPDATE_TIMEOUT:-30}"
FLEET_INTERVAL="${OFFGRID_HUB_FLEET_INTERVAL:-10}"
FLEET_LAST_STATE=""
LOCAL_ONLY="${OFFGRID_HUB_LOCAL_ONLY:-0}"
SESSION_IDLE_SECONDS="${OFFGRID_HUB_SESSION_IDLE_SECONDS:-}"
SESSION_TTL_SECONDS="${OFFGRID_HUB_SESSION_TTL_SECONDS:-}"
STAY_SIGNED_IN=0
LONG_SESSION_SECONDS=315360000
BATTERY_GUARD="${OFFGRID_HUB_BATTERY_GUARD:-1}"
BATTERY_MIN="${OFFGRID_HUB_BATTERY_MIN:-20}"
BATTERY_RESUME="${OFFGRID_HUB_BATTERY_RESUME:-30}"
BATTERY_MAX="${OFFGRID_HUB_BATTERY_MAX:-80}"
BATTERY_MAX_TEMP="${OFFGRID_HUB_MAX_TEMP_C:-45}"
BATTERY_RESUME_TEMP="${OFFGRID_HUB_RESUME_TEMP_C:-40}"
BATTERY_INTERVAL="${OFFGRID_HUB_BATTERY_INTERVAL:-60}"
BATTERY_HELPER="$ROOT/scripts/termux_battery.py"
BATTERY_WARNED=0
BATTERY_NOTICE_SHOWN=0
CHARGE_STOP="${OFFGRID_HUB_CHARGE_STOP:-80}"
CHARGE_RESUME="${OFFGRID_HUB_CHARGE_RESUME:-75}"
CHARGE_OFF="${OFFGRID_HUB_CHARGE_OFF:-}"
CHARGE_ON="${OFFGRID_HUB_CHARGE_ON:-}"
CHARGE_HELPER="$ROOT/scripts/termux_charge.py"
CHARGE_CONFIGURED=0
CHARGE_ENABLED=0
CHARGE_STATE_NOW=""
CHARGE_LAST_STATE=""
CHARGE_WARNED=0
CHILD=""
HUB_HTTPS=0
HTTPS_ENV_SET=0
case "${OFFGRID_HUB_HTTPS+x}" in
  x) HTTPS_ENV_SET=1 ;;
esac
case "${OFFGRID_HUB_HTTPS:-0}" in
  1|true|TRUE|True|yes|YES|Yes|on|ON|On) HUB_HTTPS=1 ;;
esac
GUARD_PAUSE_REASON=""
GUARD_UNAVAILABLE_REASON=""
umask 077

say() {
  printf '%s\n' "$*"
}

die() {
  printf 'OffGrid hub: %s\n' "$*" >&2
  exit 2
}

check_key_path() {
  case "$(key_mode)" in
    symlink) die "access key file is a symlink; remove it: $KEY_FILE" ;;
    other) die "access key path is not a regular file: $KEY_FILE" ;;
  esac
}

ensure_access_key() {
  check_key_path
  if [ ! -e "$KEY_FILE" ]; then
    say "Creating a private Studio access key..."
    python3 - "$KEY_FILE" <<'PY'
import os
import secrets
import sys

path = sys.argv[1]
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as handle:
    handle.write(secrets.token_urlsafe(32) + "\n")
PY
  fi
  chmod 600 "$KEY_FILE" || die "could not make the access key private: $KEY_FILE"
  [ -s "$KEY_FILE" ] || die "access key file is empty; remove it and start again: $KEY_FILE"
}

rotate_access_key() {
  check_key_path
  rm -f "$KEY_FILE" || die "could not remove the old access key: $KEY_FILE"
  ensure_access_key
}

guard_disabled() {
  case "${BATTERY_GUARD:-}" in
    0) return 0 ;;
    *) return 1 ;;
  esac
}

configure_charge() {
  CHARGE_CONFIGURED=0
  CHARGE_ENABLED=0
  if [ -n "$CHARGE_OFF$CHARGE_ON" ]; then
    if [ -z "$CHARGE_OFF" ] || [ -z "$CHARGE_ON" ]; then
      die "set both OFFGRID_HUB_CHARGE_OFF and OFFGRID_HUB_CHARGE_ON, or neither."
    fi
    [ -f "$CHARGE_HELPER" ] || die "charge helper is missing: $CHARGE_HELPER"
    case "$CHARGE_STOP" in
      ''|*[!0-9]*) die "OFFGRID_HUB_CHARGE_STOP must be a whole number." ;;
    esac
    case "$CHARGE_RESUME" in
      ''|*[!0-9]*) die "OFFGRID_HUB_CHARGE_RESUME must be a whole number." ;;
    esac
    if [ "$CHARGE_STOP" -lt 0 ] || [ "$CHARGE_STOP" -gt 100 ]; then
      die "OFFGRID_HUB_CHARGE_STOP must be between 0 and 100."
    fi
    if [ "$CHARGE_STOP" -gt 0 ] && [ "$CHARGE_RESUME" -lt 1 ]; then
      die "OFFGRID_HUB_CHARGE_RESUME must be at least 1."
    fi
    if [ "$CHARGE_STOP" -gt 0 ] && [ "$CHARGE_RESUME" -ge "$CHARGE_STOP" ]; then
      die "OFFGRID_HUB_CHARGE_RESUME must be below the stop level."
    fi
    mkdir -p "$STATE_DIR" 2>/dev/null || die "could not create the state directory: $STATE_DIR"
    chmod 700 "$STATE_DIR" 2>/dev/null || die "could not make the state directory private: $STATE_DIR"
    if ! python3 "$CHARGE_HELPER" save-config \
      --stop "$CHARGE_STOP" --resume "$CHARGE_RESUME" \
      --config "$CHARGE_CONFIG_FILE" >/dev/null 2>&1; then
      die "could not save the private charge switch settings: $CHARGE_CONFIG_FILE"
    fi
    CHARGE_CONFIGURED=1
    [ "$CHARGE_STOP" -eq 0 ] || CHARGE_ENABLED=1
    return 0
  fi

  [ -f "$CHARGE_CONFIG_FILE" ] || return 0
  config=$(python3 "$CHARGE_HELPER" load-config \
    --config "$CHARGE_CONFIG_FILE" 2>/dev/null) || config=none
  case "$config" in
    configured\|*)
      IFS='|' read -r _ loaded_stop loaded_resume loaded_enabled <<EOF
$config
EOF
      case "$loaded_stop$loaded_resume" in
        ''|*[!0-9]*) return 0 ;;
      esac
      CHARGE_STOP="$loaded_stop"
      CHARGE_RESUME="$loaded_resume"
      CHARGE_CONFIGURED=1
      [ "$loaded_enabled" = "1" ] && CHARGE_ENABLED=1
      ;;
    *)
      say "Warning: charge switch settings exist but cannot be read; switching is off."
      ;;
  esac
}

usage() {
  cat <<'EOF'
Usage: sh scripts/termux_hub.sh [--status|--stop|--https|--update <ZIP>|--sign-out-all [--yes]|--stay-signed-in|--self-test [ARGS]|--backup <FILE>|--restore <FILE>|--pair [LABEL]|--devices|--revoke <ID>|--revoke-all|--help]

Run OffGrid on this phone as a keyed hub for the local network. By default the
phone runs only the hub and the local AI: chat, with no coding team, tools,
file edits, commands, Home control, training or Phone gateway. Set
OFFGRID_HUB_CHAT_ONLY=0 to let the phone run the full team. The script asks
Termux for a wake lock and restarts Studio if it exits. A battery guard pauses
Studio before the battery gets too low or hot, releases the wake lock while
paused, and tries to resume when the phone is charged or cooler. If Android
suspends Termux during a long pause, start the hub again. Leave Termux open and
disable battery optimization for Termux if Android stops it.

  --status   show whether the hub is running, where to reach it, the saved
             sign-in limits, and battery state
  --stop     stop the hub, Studio, the local voice helper it started and the
             model server it started
  --https    start with local HTTPS. Also enabled by OFFGRID_HUB_HTTPS=1.
             The browser shows a certificate warning; compare the SHA-256
             fingerprint printed by Studio before you continue.
  --update <ZIP>
             check the signed release ZIP and the release manifest and signature
             beside it, keep state and models, then restart the hub. The mode
             saved in the state folder is restored. If the new hub does not
             answer, the old files are put back and the old hub starts again.
             The hub is started in the background after this command.
  --sign-out-all
             stop the hub, revoke all paired devices and pending pairing
             codes, sign out every device, and write a new access key.
             It first asks you to type "sign out all". Add --yes to skip the
             question in a script. Start the hub again after this.
  --stay-signed-in
             save ten-year sign-in limits in the private state folder and start
             the hub; later starts read them
  --self-test [ARGS]
             run the read-only phone self-test and print a shareable report
             with no keys or tokens (extra arguments go to termux_selftest.py)
  --backup <FILE>
             save chats, settings, memory, peers, guides and battery settings
             in one encrypted backup file (asks for a passphrase)
  --restore <FILE>
             stop a running hub, restore an encrypted backup into this folder
             and the state folder, then start the hub again if it was running
  --pair [LABEL]
             create a short-lived pairing code for one LAN device
  --devices  list paired devices without their tokens
  --revoke <ID>
             revoke one paired device by its ID; other sessions stay signed in
  --revoke-all
             revoke every paired device; access-key sessions stay signed in
  --help     show this help

Environment:
  OFFGRID_HUB_PORT       Studio port (default 8099)
  OFFGRID_HUB_STATE_DIR  private state directory
                         (default $HOME/.offgrid/termux-hub)
  OFFGRID_REASONING      reasoning mode passed to llama-server when the engine
                         supports it (default off: direct answers for thinking
                         models; set auto or on to keep thinking)
  OFFGRID_HUB_KEY_FILE   access-key file (default <state>/studio-key)
  OFFGRID_HUB_SESSION_IDLE_SECONDS
                         sign out after this many seconds without use
                         (default 604800, seven days)
  OFFGRID_HUB_SESSION_TTL_SECONDS
                         absolute sign-in lifetime in seconds
                         (default 2592000, thirty days)
  OFFGRID_HUB_CHAT_ONLY set to 0 to run the full coding team (default 1:
                         only the hub and AI chat; no code tools)
  OFFGRID_HUB_FLEET      set to 1 to send model calls to LAN peers started
                         with `offgrid fleet serve` and registered with
                         `offgrid fleet scan`. The phone model starts only
                         when no peer answers, so it stays off while a peer
                         does the work (default 0)
  OFFGRID_HUB_FLEET_INTERVAL
                         seconds between peer checks while the hub runs
                         (default 10)
  OFFGRID_HUB_UPDATE_TIMEOUT
                         seconds to wait for Studio health after --update
                         (default 30)
  OFFGRID_HUB_LOCAL_ONLY
                         set to 1 to bind Studio to 127.0.0.1 and skip the
                         LAN address (default 0: listen on the local network)
  OFFGRID_HUB_HTTPS     set to 1 (or true/yes/on) to serve Studio over local
                         HTTPS with a private self-signed certificate. A start
                         with --https saves this mode for later starts until
                         it is set back to 0 (default 0)
  OFFGRID_HUB_TLS_ADDRESS
                         private LAN or loopback IP to put on the HTTPS
                         certificate (default: this phone's LAN address)
  OFFGRID_HUB_VOICE_AUTOSTART
                         set to 0 to stop the hub from starting the local
                         voice helper with Studio (default 1: start it when
                         scripts/termux_voice.sh is present)
  OFFGRID_HUB_BATTERY_GUARD
                         set to 0 only to disable the battery/thermal guard
                         (default 1)
  OFFGRID_HUB_BATTERY_MIN
                         pause at or below this battery level (default 20)
  OFFGRID_HUB_BATTERY_RESUME
                         resume at or above this level (default 30)
  OFFGRID_HUB_BATTERY_MAX
                         remind you to unplug at this level while charging;
                         0 disables the notice (default 80)
  OFFGRID_HUB_MAX_TEMP_C pause at or above this battery temperature
                         (default 45)
  OFFGRID_HUB_RESUME_TEMP_C
                         remain paused until the battery cools to this
                         temperature (default 40)
  OFFGRID_HUB_BATTERY_INTERVAL
                         seconds between guard checks (default 60)
  OFFGRID_HUB_CHARGE_STOP
                         stop charger power at this level when a charge
                         switch is configured (default 80; 0 disables it;
                         settings are saved in <state>/charge-config.json)
  OFFGRID_HUB_CHARGE_RESUME
                         restore charger power at or below this level
                         (default 75)
  OFFGRID_HUB_CHARGE_OFF
                         trusted shell command that turns charger power off;
                         set both CHARGE_OFF and CHARGE_ON to enable it
  OFFGRID_HUB_CHARGE_ON   trusted shell command that turns charger power on
  OFFGRID_POWER_SUPPLY_PATH
                         vendor directory to use instead of
                         /sys/class/power_supply

Start once with --stay-signed-in to save ten-year limits in the private
<state>/session-limits file. Later manual and boot starts read it. The two
OFFGRID_HUB_SESSION_* variables above override the saved values.

The battery guard uses Termux:API's termux-battery-status when available and
falls back to Android's readable power_supply files. If neither exposes a
battery, the hub warns once and keeps running without the guard; it never
pretends a missing reading is healthy.

The optional charge switch turns charger power off at
OFFGRID_HUB_CHARGE_STOP and back on at OFFGRID_HUB_CHARGE_RESUME. Set both
commands to use a smart socket, relay, or root-only phone charging file. An
unrooted phone cannot stop its own charger. The hub restores power when it
stops, unless the switch command fails. The commands are saved in a private
charge-config.json, so --status and --stop work from a new shell. The switch
works even when OFFGRID_HUB_BATTERY_GUARD=0; it reads the battery separately.

The key is created on first start with mode 0600. Read it with:
  cat "$HOME/.offgrid/termux-hub/studio-key"

Set OFFGRID_HUB_LOCAL_ONLY=1 when the phone is the only client. Studio then
listens only on 127.0.0.1 and the hub does not print or watch a LAN address.
EOF
}

if [ "${1:-}" = "--help" ] || [ "${1:-}" = "-h" ]; then
  usage
  exit 0
fi

if [ -z "${HOME:-}" ]; then
  die "HOME is not set; start this from Termux."
fi

case "$LOCAL_ONLY" in
  0) HUB_HOST="0.0.0.0" ;;
  1) HUB_HOST="127.0.0.1" ;;
  *) die "OFFGRID_HUB_LOCAL_ONLY must be 0 or 1." ;;
esac

BOOT_ID=$(cat /proc/sys/kernel/random/boot_id 2>/dev/null || true)
[ -n "$BOOT_ID" ] || BOOT_ID=-

STATE_DIR="${OFFGRID_HUB_STATE_DIR:-$HOME/.offgrid/termux-hub}"
case "$STATE_DIR" in
  /*)
    ;;
  *)
    STATE_DIR="$ROOT/$STATE_DIR"
    ;;
esac

HTTPS_FILE="$STATE_DIR/hub-https"
if [ "$HTTPS_ENV_SET" = "0" ] && [ -f "$HTTPS_FILE" ] && [ ! -L "$HTTPS_FILE" ]; then
  saved_https=""
  read -r saved_https < "$HTTPS_FILE" || saved_https=""
  case "$saved_https" in
    1) HUB_HTTPS=1 ;;
    0) HUB_HTTPS=0 ;;
  esac
fi

KEY_FILE="${OFFGRID_HUB_KEY_FILE:-$STATE_DIR/studio-key}"
SESSION_FILE="$STATE_DIR/studio-sessions.json"
SESSION_LIMITS_FILE="$STATE_DIR/session-limits"
case "$KEY_FILE" in
  /*)
    ;;
  *)
    KEY_FILE="$ROOT/$KEY_FILE"
    ;;
esac

LOG="${OFFGRID_HUB_LOG:-$STATE_DIR/studio-hub.log}"
case "$LOG" in
  /*)
    ;;
  *)
    LOG="$ROOT/$LOG"
    ;;
esac

SUPERVISOR_PID_FILE="$STATE_DIR/supervisor.pid"
CHILD_PID_FILE="$STATE_DIR/studio.pid"
MODEL_PID_FILE="$STATE_DIR/llama.pid"
FLEET_START_PID_FILE="$STATE_DIR/fleet-model-start.pid"
FLEET_WATCH_PID_FILE="$STATE_DIR/fleet-watch.pid"
WAKELOCK_FILE="$STATE_DIR/wakelock"
PAUSE_FILE="$STATE_DIR/battery-pause"
STOPPED_FILE="$STATE_DIR/user-stopped"
CHARGE_STATE_FILE="$STATE_DIR/charge-state"
CHARGE_LOG_FILE="$STATE_DIR/charge-switch.log"
CHARGE_CONFIG_FILE="$STATE_DIR/charge-config.json"
MODE_FILE="$STATE_DIR/hub-mode"
FLEET_MODE_FILE="$STATE_DIR/fleet-mode"

if [ -L "$STATE_DIR" ]; then
  die "state directory is a symlink; remove it: $STATE_DIR"
fi

lan_ip() {
  command -v python3 >/dev/null 2>&1 || return 0
  python3 - <<'PY'
import json
import re
import socket
import subprocess


def usable(address):
    return bool(address) and not address.startswith(("127.", "0.", "169.254."))


def wifi_address():
    try:
        output = subprocess.check_output(
            ["termux-wifi-connectioninfo"],
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    try:
        data = json.loads(output)
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    address = str(data.get("ip") or "")
    return address if usable(address) else ""


def interface_address():
    try:
        output = subprocess.check_output(
            ["ip", "-4", "addr", "show", "wlan0"],
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    match = re.search(r"\binet\s+([0-9.]+)/", output)
    if not match:
        return ""
    address = match.group(1)
    return address if usable(address) else ""


address = wifi_address() or interface_address()
if address:
    print(address)
    raise SystemExit

# A phone with mobile data can make the default route 10.x, which other
# devices on the Wi-Fi cannot reach. The route fallback covers a hotspot or
# desktop only when it is on a normal LAN range.
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    sock.connect(("10.255.255.255", 1))
    address = sock.getsockname()[0]
    if re.match(r"^(192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)", address):
        print(address)
except OSError:
    pass
finally:
    sock.close()
PY
}

report_lan_url() {
  [ "${LOCAL_ONLY:-0}" = "1" ] && return 0
  scheme=http
  if [ "${HUB_HTTPS:-0}" = "1" ]; then
    scheme=https
  fi
  ip=$(lan_ip || true)
  if [ -z "$ip" ]; then
    if [ -n "$LAN_REPORTED_IP" ] || [ -n "$LAN_NOTIFIED_IP" ]; then
      LAN_REPORTED_IP=""
      LAN_NOTIFIED_IP=""
      LAN_WARNED=0
      LAN_NO_IP_CHECKS=$((LAN_WARN_AFTER - 1))
      say "LAN lost; waiting for Wi-Fi."
    fi
    LAN_NO_IP_CHECKS=$((LAN_NO_IP_CHECKS + 1))
    if [ "$LAN_WARNED" -eq 0 ] && [ "$LAN_NO_IP_CHECKS" -ge "$LAN_WARN_AFTER" ] &&
      command -v termux-notification >/dev/null 2>&1; then
      if timeout 10 termux-notification \
        --id offgrid-hub-lan \
        --title "OffGrid hub is on the phone only" \
        --content "Turn on Wi-Fi to use the LAN URL from another device. Open $scheme://127.0.0.1:$PORT on this phone." \
        >/dev/null 2>&1; then
        LAN_WARNED=1
      fi
    fi
    return 1
  fi
  LAN_NO_IP_CHECKS=0
  LAN_WARNED=0
  if [ "$ip" != "$LAN_REPORTED_IP" ]; then
    LAN_REPORTED_IP="$ip"
    LAN_NOTIFIED_IP=""
    say "LAN ready: $scheme://$ip:$PORT"
  fi
  if [ "$ip" != "$LAN_NOTIFIED_IP" ] &&
    command -v termux-notification >/dev/null 2>&1; then
    if timeout 10 termux-notification \
      --id offgrid-hub-lan \
      --title "OffGrid hub is ready" \
      --content "Open $scheme://$ip:$PORT from another device on this Wi-Fi." \
      >/dev/null 2>&1; then
      LAN_NOTIFIED_IP="$ip"
    fi
  fi
  return 0
}

watch_lan() {
  while :; do
    report_lan_url || true
    sleep 10
  done
}

# Keep the phone model in step with the LAN peers while Studio runs.  If a
# peer answers, the model is stopped when Studio is idle.  If no peer answers,
# the model is started again here, so the fallback does not wait for a restart.
watch_fleet() {
  WATCH_START_PID=""
  trap '[ -z "$WATCH_START_PID" ] || kill "$WATCH_START_PID" 2>/dev/null || true' EXIT
  trap 'exit 143' TERM
  trap 'exit 130' INT
  while :; do
    sleep "$FLEET_INTERVAL"
    if [ -n "$WATCH_START_PID" ] && ! pid_alive "$WATCH_START_PID"; then
      WATCH_START_PID=""
    fi
    child=$(live_pid "$CHILD_PID_FILE" || true)
    [ -n "$child" ] || continue
    if fleet_peer_awake; then
      model=$(live_pid "$MODEL_PID_FILE" || true)
      [ -n "$model" ] || continue
      # set -e would end the watcher when the idle check returns 1.
      if studio_busy; then
        busy=0
      else
        busy=$?
      fi
      case "$busy" in
        0)
          say "Peer answers, but a local chat is in progress; keeping the phone model for now."
          continue
          ;;
        1)
          ;;
        *)
          say "Could not check whether Studio is busy; keeping the phone model."
          continue
          ;;
      esac
      stop_pid "$model" "the model server"
      rm -f "$MODEL_PID_FILE"
      say "Peer answers; stopped the phone model to save RAM and battery."
    else
      model=$(live_pid "$MODEL_PID_FILE" || true)
      [ -z "$model" ] || continue
      [ -z "$WATCH_START_PID" ] || continue
      say "No peer answers; starting the phone model for fallback."
      OFFGRID_MODEL_PID_FILE="$MODEL_PID_FILE" sh "$ROOT/OffGrid.sh" __model-start >>"$LOG" 2>&1 &
      WATCH_START_PID=$!
      write_pid "$FLEET_START_PID_FILE" "$WATCH_START_PID" || true
    fi
  done
}

show_url() {
  scheme=http
  if [ "${HUB_HTTPS:-0}" = "1" ]; then
    scheme=https
  fi
  if [ "$LOCAL_ONLY" = "1" ]; then
    say "  open: $scheme://127.0.0.1:$PORT (this phone only)"
    say "  key:  $KEY_FILE"
    return 0
  fi
  ip=$(lan_ip || true)
  if [ -n "$ip" ]; then
    say "  open: $scheme://$ip:$PORT"
  else
    say "  open: $scheme://<this phone's Wi-Fi address>:$PORT"
  fi
  say "  key:  $KEY_FILE"
}

key_mode() {
  if [ -L "$KEY_FILE" ]; then
    printf 'symlink\n'
  elif [ ! -e "$KEY_FILE" ]; then
    printf 'missing\n'
  elif [ ! -f "$KEY_FILE" ]; then
    printf 'other\n'
  else
    mode=$(stat -c %a "$KEY_FILE" 2>/dev/null || stat -f %Lp "$KEY_FILE" 2>/dev/null || true)
    printf '%s\n' "${mode:-unknown}"
  fi
}

show_key_security() {
  mode=$(key_mode)
  case "$mode" in
    missing|600|0600) ;;
    symlink|other) say "  security: Studio key is not a regular file: $KEY_FILE" ;;
    unknown) say "  security: could not read key file mode; run chmod 600 $KEY_FILE" ;;
    *) say "  security: key file mode is $mode; run chmod 600 $KEY_FILE" ;;
  esac
}

pid_start_time() {
  stat=$(cat "/proc/$1/stat" 2>/dev/null) || return 1
  rest=${stat##*) }
  set -- $rest
  [ "$#" -ge 20 ] || return 1
  shift 19
  printf '%s\n' "$1"
}

pid_alive() {
  [ -n "${1:-}" ] || return 1
  kill -0 "$1" 2>/dev/null || return 1
  stat=$(cat "/proc/$1/stat" 2>/dev/null || true)
  rest=${stat##*) }
  case "$rest" in
    Z*|z*) return 1 ;;
  esac
  return 0
}

# PID files carry pid, process start time and boot ID. A reboot or PID reuse
# must never make --status or --stop trust an unrelated process.
read_pid() {
  [ -f "$1" ] || return 1
  read -r pid start stored_boot extra < "$1" || return 1
  case "$pid" in
    ''|*[!0-9]*) return 1 ;;
  esac
  [ -n "$start" ] && [ -n "$stored_boot" ] || return 1
  [ "$stored_boot" = "$BOOT_ID" ] || return 1
  current=$(pid_start_time "$pid" || true)
  [ -n "$current" ] && [ "$current" = "$start" ] || return 1
  printf '%s\n' "$pid"
}

write_pid() {
  file="$1"
  pid="$2"
  start=$(pid_start_time "$pid" || true)
  [ -n "$start" ] || return 1
  tmp="$file.tmp.$$"
  if printf '%s %s %s\n' "$pid" "$start" "$BOOT_ID" > "$tmp"; then
    mv "$tmp" "$file"
  else
    rm -f "$tmp"
    return 1
  fi
}

live_pid() {
  pid=$(read_pid "$1" || true)
  [ -n "$pid" ] || return 1
  pid_alive "$pid" || return 1
  printf '%s\n' "$pid"
}

stop_pid() {
  pid="${1:-}"
  label="${2:-process}"
  pid_alive "$pid" || return 0
  say "Stopping $label (pid $pid)..."
  kill "$pid" 2>/dev/null || true
  waited=0
  while pid_alive "$pid" && [ "$waited" -lt 5 ]; do
    sleep 1
    waited=$((waited + 1))
  done
  if pid_alive "$pid"; then
    say "$label did not stop; sending SIGKILL."
    kill -9 "$pid" 2>/dev/null || true
  fi
}

# Stop several processes together so one slow child cannot delay the others.
# Every process gets SIGTERM first, then the group shares one bounded wait and
# any survivor gets SIGKILL.
stop_pids() {
  pending=""
  for pid in "$@"; do
    pid_alive "$pid" || continue
    kill "$pid" 2>/dev/null || true
    pending="$pending $pid"
  done
  [ -n "$pending" ] || return 0
  waited=0
  while [ "$waited" -lt 5 ]; do
    alive=0
    for pid in $pending; do
      pid_alive "$pid" && alive=1
    done
    [ "$alive" -eq 1 ] || return 0
    sleep 1
    waited=$((waited + 1))
  done
  for pid in $pending; do
    if pid_alive "$pid"; then
      say "process $pid did not stop; sending SIGKILL."
      kill -9 "$pid" 2>/dev/null || true
    fi
  done
}

acquire_wakelock() {
  [ -f "$WAKELOCK_FILE" ] && return 0
  if command -v termux-wake-lock >/dev/null 2>&1; then
    if termux-wake-lock; then
      if : > "$WAKELOCK_FILE" 2>/dev/null; then
        chmod 600 "$WAKELOCK_FILE" 2>/dev/null || true
      else
        termux-wake-unlock 2>/dev/null || true
        say "Warning: could not record the wake lock; Android may stop the hub when the screen sleeps."
      fi
    else
      say "Warning: Termux could not acquire the wake lock; Android may stop the hub when the screen sleeps."
    fi
  else
    say "Warning: termux-wake-lock is missing; Android may stop the hub when the screen sleeps."
  fi
}

release_wakelock() {
  [ -f "$WAKELOCK_FILE" ] || return 0
  if command -v termux-wake-unlock >/dev/null 2>&1; then
    termux-wake-unlock 2>/dev/null || true
  fi
  rm -f "$WAKELOCK_FILE"
}

probe_studio() {
  command -v python3 >/dev/null 2>&1 || return 1
  if [ "${HUB_HTTPS:-0}" = "1" ]; then
    python3 - "$PORT" <<'PY' >/dev/null 2>&1
import ssl
import sys
import urllib.request

context = ssl._create_unverified_context()
urllib.request.urlopen(
    "https://127.0.0.1:%s/health" % sys.argv[1], timeout=2, context=context
).read(64)
PY
    return $?
  fi
  python3 - "$PORT" <<'PY' >/dev/null 2>&1
import sys
import urllib.request

urllib.request.urlopen("http://127.0.0.1:%s/health" % sys.argv[1], timeout=2).read(64)
PY
}

# Return 0 if Studio is busy, 1 if it is idle, and 2 if the check cannot
# run.  The fleet watcher keeps the phone model on 2 instead of treating
# Studio as idle when Python or the access key is missing.
studio_busy() {
  if ! command -v python3 >/dev/null 2>&1; then
    return 2
  fi
  if [ ! -f "$KEY_FILE" ]; then
    return 2
  fi
  studio_scheme=http
  if [ "${HUB_HTTPS:-0}" = "1" ]; then
    studio_scheme=https
  elif [ -n "${STATE_DIR:-}" ] && [ -f "${STATE_DIR}/hub-https" ] && [ ! -L "${STATE_DIR}/hub-https" ]; then
    saved_https=""
    read -r saved_https < "${STATE_DIR}/hub-https" 2>/dev/null || saved_https=""
    if [ "$saved_https" = "1" ]; then
      studio_scheme=https
    fi
  fi
  busy_code='
import json
import sys
import urllib.request

port, path = sys.argv[1], sys.argv[2]
scheme = sys.argv[3] if len(sys.argv) > 3 else "http"
try:
    with open(path, encoding="utf-8") as handle:
        key = handle.read().strip()
except OSError:
    raise SystemExit(2)
request = urllib.request.Request(
    "%s://127.0.0.1:%s/slots" % (scheme, port),
    headers={"Authorization": "Bearer " + key},
)
kwargs = {}
if scheme == "https":
    import ssl
    kwargs["context"] = ssl._create_unverified_context()
try:
    with urllib.request.urlopen(request, timeout=2, **kwargs) as response:
        data = json.load(response)
except Exception:
    raise SystemExit(2)
if not isinstance(data, list):
    raise SystemExit(2)
busy = any(isinstance(item, dict) and item.get("is_processing") for item in data)
raise SystemExit(0 if busy else 1)
'
  if command -v timeout >/dev/null 2>&1; then
    timeout 5 python3 -c "$busy_code" "$PORT" "$KEY_FILE" "$studio_scheme" >/dev/null 2>&1
  else
    python3 -c "$busy_code" "$PORT" "$KEY_FILE" "$studio_scheme" >/dev/null 2>&1
  fi
}

# The parser and policy live in scripts/termux_battery.py.  This shell keeps
# only the state-file decisions around the helper's pipe-separated snapshot.
battery_check() {
  paused="${1:-0}"
  BATTERY_CODE=0
  if guard_disabled; then
    BATTERY_CODE=12
    BATTERY_REASON="battery guard disabled"
    return 0
  fi
  BATTERY_PERCENT=""
  BATTERY_STATUS=""
  BATTERY_PLUGGED=""
  BATTERY_TEMP=""
  BATTERY_HEALTH=""
  BATTERY_REASON=""
  BATTERY_NOTICE=""
  if ! command -v python3 >/dev/null 2>&1; then
    BATTERY_CODE=12
    BATTERY_REASON="python3 is unavailable"
    return 0
  fi
  if [ ! -f "$BATTERY_HELPER" ]; then
    BATTERY_CODE=12
    BATTERY_REASON="battery helper is missing"
    return 0
  fi
  output=$(python3 "$BATTERY_HELPER" check "$paused" "$BATTERY_GUARD" \
    "$BATTERY_MIN" "$BATTERY_RESUME" "$BATTERY_MAX" \
    "$BATTERY_MAX_TEMP" "$BATTERY_RESUME_TEMP" "$BATTERY_INTERVAL" \
    2>/dev/null) || BATTERY_CODE=$?
  if [ -z "$output" ]; then
    BATTERY_CODE=12
    BATTERY_REASON="battery guard returned no state"
    return 0
  fi
  IFS='|' read -r BATTERY_PERCENT BATTERY_STATUS BATTERY_PLUGGED \
    BATTERY_TEMP BATTERY_HEALTH BATTERY_REASON BATTERY_NOTICE <<EOF
$output
EOF
}

charge_state() {
  CHARGE_STATE_NOW=""
  [ "$CHARGE_CONFIGURED" -eq 1 ] || return 0
  output=$(python3 "$CHARGE_HELPER" status --state "$CHARGE_STATE_FILE" 2>/dev/null) || output=""
  state=${output%%|*}
  case "$state" in
    off|on) ;;
    *) state=on ;;
  esac
  CHARGE_STATE_NOW="$state"
}

charge_summary() {
  if [ "$CHARGE_CONFIGURED" -ne 1 ]; then
    say "  charge limit: no switch configured; unrooted Android cannot stop its own charger"
    return 0
  fi
  if [ "$CHARGE_ENABLED" -ne 1 ]; then
    say "  charge limit: disabled by OFFGRID_HUB_CHARGE_STOP=0"
    charge_state
    return 0
  fi
  charge_state
  say "  charge limit: switch ${CHARGE_STATE_NOW:-unknown}; stop at $CHARGE_STOP%, resume at $CHARGE_RESUME%"
  if [ "$CHARGE_STATE_NOW" = "off" ]; then
    case "$BATTERY_STATUS" in
      CHARGING|FULL)
        say "  warning: phone still reports $BATTERY_STATUS; the switch may not control this charger"
        ;;
    esac
  fi
}

charge_control() {
  [ "$CHARGE_ENABLED" -eq 1 ] || return 0
  if [ -n "${BATTERY_PERCENT:-}" ]; then
    result=$(python3 "$CHARGE_HELPER" run \
      --config "$CHARGE_CONFIG_FILE" \
      --state "$CHARGE_STATE_FILE" --log "$CHARGE_LOG_FILE" \
      --percent "$BATTERY_PERCENT" --status "${BATTERY_STATUS:-}" \
      --plugged "${BATTERY_PLUGGED:-}" 2>/dev/null) || true
  else
    result=$(python3 "$CHARGE_HELPER" run \
      --config "$CHARGE_CONFIG_FILE" \
      --state "$CHARGE_STATE_FILE" --log "$CHARGE_LOG_FILE" 2>/dev/null) || true
  fi
  if [ -z "$result" ]; then
    result="failed|charge helper returned no state"
  fi
  state=${result%%|*}
  message=${result#*|}
  case "$state" in
    on|off)
      CHARGE_STATE_NOW="$state"
      CHARGE_WARNED=0
      if [ "$state" != "${CHARGE_LAST_STATE:-}" ]; then
        say "Charge switch $state: $message"
        CHARGE_LAST_STATE="$state"
      fi
      ;;
    off-unconfirmed)
      CHARGE_STATE_NOW="off"
      if [ "$CHARGE_WARNED" -eq 0 ]; then
        say "Warning: $message"
        CHARGE_WARNED=1
      fi
      ;;
    failed)
      if [ "$CHARGE_WARNED" -eq 0 ]; then
        say "Warning: charge switch: $message"
        CHARGE_WARNED=1
      fi
      ;;
    *)
      if [ "$CHARGE_WARNED" -eq 0 ]; then
        say "Warning: charge switch returned: $message"
        CHARGE_WARNED=1
      fi
      ;;
  esac
}

charge_restore() {
  [ "$CHARGE_CONFIGURED" -eq 1 ] || return 0
  if ! command -v python3 >/dev/null 2>&1; then
    say "Warning: Python is missing; charger power was not restored."
    return 0
  fi
  result=$(python3 "$CHARGE_HELPER" restore \
    --config "$CHARGE_CONFIG_FILE" \
    --state "$CHARGE_STATE_FILE" --log "$CHARGE_LOG_FILE" 2>/dev/null) || true
  state=${result%%|*}
  message=${result#*|}
  if [ "$state" = "on" ]; then
    CHARGE_STATE_NOW="on"
    CHARGE_LAST_STATE="on"
    CHARGE_WARNED=0
    case "$message" in
      *switched*) say "Charge switch on: $message" ;;
    esac
  elif [ -n "$result" ]; then
    say "Warning: charge switch: $message"
  fi
}

battery_summary() {
  if [ -s "$PAUSE_FILE" ]; then
    battery_check 1
  else
    battery_check 0
  fi
  if [ "$BATTERY_CODE" -eq 12 ]; then
    if guard_disabled; then
      say "  battery: guard disabled by OFFGRID_HUB_BATTERY_GUARD=0"
    else
      say "  battery: unavailable ($BATTERY_REASON)"
      if [ -s "$PAUSE_FILE" ]; then
        say "  guard:   paused: $(cat "$PAUSE_FILE")"
        say "           battery reading unavailable; keeping the pause"
      elif [ "$BATTERY_REASON" = "bad battery policy" ]; then
        say "  guard:   disabled; correct the battery settings and restart"
      else
        say "  guard:   disabled; supply Termux:API or readable power_supply data"
      fi
    fi
    charge_summary
    return 0
  fi
  detail="${BATTERY_PERCENT:-?}%"
  [ -z "$BATTERY_STATUS" ] || detail="$detail, $BATTERY_STATUS"
  [ -z "$BATTERY_PLUGGED" ] || detail="$detail, $BATTERY_PLUGGED"
  [ -z "$BATTERY_TEMP" ] || detail="$detail, ${BATTERY_TEMP} C"
  [ -z "$BATTERY_HEALTH" ] || detail="$detail, health $BATTERY_HEALTH"
  say "  battery: $detail"
  if [ "$BATTERY_CODE" -eq 0 ] && [ -z "$BATTERY_TEMP" ]; then
    say "  temperature: not exposed; low-battery guard only"
  fi
  if [ -n "$BATTERY_NOTICE" ] && [ "$CHARGE_ENABLED" -ne 1 ]; then
    say "  charge:  $BATTERY_NOTICE"
  fi
  if [ -s "$PAUSE_FILE" ]; then
    say "  guard:   paused: $(cat "$PAUSE_FILE")"
  elif [ "$BATTERY_CODE" -eq 10 ]; then
    say "  guard:   would pause: $BATTERY_REASON"
  else
    say "  guard:   allows the hub"
  fi
  charge_summary
}

wait_for_safe() {
  if guard_disabled; then
    charge_control
    return 0
  fi
  while :; do
    if [ -s "$PAUSE_FILE" ]; then
      battery_check 1
    else
      battery_check 0
    fi
    charge_control
    handle_charge_notice
    case "$BATTERY_CODE" in
      0)
        if [ -s "$PAUSE_FILE" ]; then
          say "Battery guard clear; resuming the hub."
        fi
        BATTERY_WARNED=0
        BATTERY_LAST_REASON=""
        GUARD_UNAVAILABLE_REASON=""
        guard_leave_pause
        return 0
        ;;
      10)
        if [ "$BATTERY_WARNED" -eq 0 ] || [ "$BATTERY_REASON" != "${BATTERY_LAST_REASON:-}" ]; then
          say "Battery guard paused: $BATTERY_REASON"
          BATTERY_WARNED=1
          BATTERY_LAST_REASON="$BATTERY_REASON"
        fi
        guard_enter_pause "$BATTERY_REASON"
        # Studio may have exited while its model was still loading.  A paused
        # hub must not leave that server running and draining the battery.
        model=$(live_pid "$MODEL_PID_FILE" || true)
        [ -z "$model" ] || stop_pid "$model" "the model server"
        rm -f "$MODEL_PID_FILE"
        release_wakelock
        sleep "$BATTERY_INTERVAL"
        ;;
      12)
        if [ -s "$PAUSE_FILE" ]; then
          guard_unavailable "$BATTERY_REASON" "hub stays paused until a safe reading returns"
          if [ "$BATTERY_WARNED" -eq 0 ]; then
            say "Warning: battery guard unavailable while paused: $BATTERY_REASON"
            say "Keeping the hub paused until a safe reading returns."
            BATTERY_WARNED=1
          fi
          sleep "$BATTERY_INTERVAL"
        else
          guard_unavailable "$BATTERY_REASON" "hub keeps running without battery protection"
          if [ "$BATTERY_WARNED" -eq 0 ]; then
            say "Warning: battery guard unavailable: $BATTERY_REASON"
            say "The hub will keep running without battery protection."
            BATTERY_WARNED=1
          fi
          rm -f "$PAUSE_FILE"
          return 0
        fi
        ;;
      *)
        if [ -s "$PAUSE_FILE" ]; then
          say "Warning: battery guard returned an unexpected state while paused; keeping the hub paused."
          BATTERY_WARNED=1
          sleep "$BATTERY_INTERVAL"
        else
          say "Warning: battery guard returned an unexpected state; continuing."
          BATTERY_WARNED=1
          rm -f "$PAUSE_FILE"
          return 0
        fi
        ;;
    esac
  done
}

notify_charge() {
  message="${1:-}"
  [ -n "$message" ] || return 1
  command -v termux-notification >/dev/null 2>&1 || return 1
  timeout 10 termux-notification \
    --id offgrid-hub-charge \
    --title "Unplug the phone" \
    --content "$message" \
    --priority high \
    >/dev/null 2>&1
}

clear_charge_notice() {
  command -v termux-notification-remove >/dev/null 2>&1 || return 0
  timeout 10 termux-notification-remove --id offgrid-hub-charge >/dev/null 2>&1 || true
}

notify_guard() {
  title="${1:-OffGrid battery guard}"
  message="${2:-}"
  priority="${3:-high}"
  [ -n "$message" ] || return 0
  command -v termux-notification >/dev/null 2>&1 || return 0
  timeout 10 termux-notification \
    --id offgrid-hub-guard \
    --title "$title" \
    --content "$message" \
    --priority "$priority" \
    >/dev/null 2>&1 || true
}

record_guard_event() {
  kind="${1:-}"
  reason="${2:-}"
  detail="${3:-}"
  [ -n "$kind" ] || return 0
  command -v python3 >/dev/null 2>&1 || return 0
  PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}" python3 - \
    "$STATE_DIR" "$kind" "$reason" "$detail" <<'PY' >/dev/null 2>&1 || true
import json
import os
import re
import sys
import time
from pathlib import Path

state_dir, kind, reason, detail = sys.argv[1:5]


def fallback():
    """Keep the last-event file working if the package import is unavailable."""
    try:
        root = Path(state_dir)
        os.makedirs(root, mode=0o700, exist_ok=True)
        path = root / "guard-events.json"
        events = []
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                raw = data.get("events") if isinstance(data, dict) else data
                if isinstance(raw, list):
                    events = [item for item in raw if isinstance(item, dict)]
            except Exception:
                events = []

        def clean(value, limit=240):
            text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()
            return text[:limit]

        events.append(
            {
                "kind": clean(kind, 40),
                "reason": clean(reason),
                "detail": clean(detail),
                "source": "hub",
                "at": time.time(),
            }
        )
        tmp = path.with_name(path.name + ".tmp.%d" % os.getpid())
        tmp.write_text(
            json.dumps(
                {"version": 1, "events": events[-50:]},
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    except Exception:
        pass


try:
    from offgrid.guard_events import GuardEventStore
except Exception:
    fallback()
else:
    try:
        GuardEventStore(Path(state_dir)).record(
            kind, reason=reason, detail=detail, source="hub"
        )
    except Exception:
        fallback()
PY
}

show_last_guard_event() {
  last_line=""
  if command -v python3 >/dev/null 2>&1; then
    last_line=$(
      PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}" python3 - "$STATE_DIR" <<'PY' 2>/dev/null || true
import json
import sys
from pathlib import Path

state_dir = Path(sys.argv[1])
try:
    from offgrid.guard_events import GuardEventStore

    print(GuardEventStore(state_dir).format_last_line())
except Exception:
    try:
        data = json.loads((state_dir / "guard-events.json").read_text(encoding="utf-8"))
        events = data.get("events") if isinstance(data, dict) else data
        event = events[-1] if isinstance(events, list) and events else None
        if not isinstance(event, dict) or not event.get("kind"):
            print("last event: none")
        else:
            detail = str(event.get("reason") or event.get("detail") or "")[:200]
            line = "last event: " + str(event.get("kind"))
            if detail:
                line += " (" + detail + ")"
            print(line)
    except Exception:
        print("last event: none")
PY
    )
  fi
  [ -n "$last_line" ] || last_line="last event: none"
  say "  $last_line"
}

guard_enter_pause() {
  reason="${1:-battery or temperature guard}"
  already=0
  if [ -s "$PAUSE_FILE" ]; then
    already=1
  fi
  printf '%s\n' "$reason" > "$PAUSE_FILE" 2>/dev/null || true
  if [ "$already" = "0" ]; then
    record_guard_event paused "$reason" "hub paused" || true
    notify_guard "OffGrid paused" "Battery guard paused the hub: $reason" high || true
  fi
  GUARD_PAUSE_REASON="$reason"
}

guard_leave_pause() {
  was_paused=0
  if [ -s "$PAUSE_FILE" ]; then
    was_paused=1
  fi
  rm -f "$PAUSE_FILE"
  GUARD_PAUSE_REASON=""
  GUARD_UNAVAILABLE_REASON=""
  if [ "$was_paused" = "1" ]; then
    record_guard_event resumed "battery and temperature are safe again" "hub resumed" || true
    notify_guard "OffGrid resumed" "Battery and temperature are safe again. OffGrid is resuming." normal || true
  fi
}

guard_unavailable() {
  reason="${1:-battery reading unavailable}"
  detail="${2:-}"
  if [ -n "${GUARD_UNAVAILABLE_REASON:-}" ] && [ "$reason" = "$GUARD_UNAVAILABLE_REASON" ]; then
    return 0
  fi
  GUARD_UNAVAILABLE_REASON="$reason"
  record_guard_event unavailable "$reason" "$detail" || true
  notify_guard "OffGrid guard unavailable" "$reason. $detail" high || true
}

voice_autostart_enabled() {
  case "${OFFGRID_HUB_VOICE_AUTOSTART:-1}" in
    0|false|FALSE|False|no|NO|No|off|OFF|Off) return 1 ;;
  esac
  return 0
}

start_voice_helper() {
  [ -f "$ROOT/scripts/termux_voice.sh" ] || return 0
  voice_autostart_enabled || return 0
  if ! sh "$ROOT/scripts/termux_voice.sh" --start >/dev/null 2>&1; then
    say "Warning: local voice helper did not start; run: sh $ROOT/scripts/termux_voice.sh --start"
  fi
  return 0
}

stop_voice_helper() {
  [ -f "$ROOT/scripts/termux_voice.sh" ] || return 0
  sh "$ROOT/scripts/termux_voice.sh" --stop >/dev/null 2>&1 || true
}

charge_switch_ok() {
  [ "$CHARGE_ENABLED" -eq 1 ] && [ "$CHARGE_WARNED" -eq 0 ] &&
    [ "${CHARGE_STATE_NOW:-}" = "off" ]
}

handle_charge_notice() {
  if guard_disabled; then
    return 0
  fi
  if [ -n "$BATTERY_NOTICE" ]; then
    if charge_switch_ok; then
      if [ "$BATTERY_NOTICE_SHOWN" -eq 1 ]; then
        clear_charge_notice
        BATTERY_NOTICE_SHOWN=0
      fi
      return 0
    fi
    if [ "$BATTERY_NOTICE_SHOWN" -eq 1 ]; then
      return 0
    fi
    say "Charge notice: $BATTERY_NOTICE"
    if notify_charge "$BATTERY_NOTICE"; then
      BATTERY_NOTICE_SHOWN=1
    fi
  else
    if [ "$BATTERY_NOTICE_SHOWN" -eq 1 ]; then
      clear_charge_notice
    fi
    BATTERY_NOTICE_SHOWN=0
  fi
}

monitor_child() {
  pid="$1"
  if guard_disabled && [ "$CHARGE_ENABLED" -ne 1 ]; then
    return 0
  fi
  elapsed=0
  tick=5
  [ "$BATTERY_INTERVAL" -lt "$tick" ] && tick="$BATTERY_INTERVAL"
  while pid_alive "$pid"; do
    # Wait on a background sleep so a trapped signal (INT, TERM, HUP) runs the
    # cleanup promptly instead of waiting for a foreground sleep to finish.
    sleep "$tick" &
    MONITOR_SLEEP_PID=$!
    wait "$MONITOR_SLEEP_PID" 2>/dev/null || true
    MONITOR_SLEEP_PID=""
    pid_alive "$pid" || return 0
    elapsed=$((elapsed + tick))
    [ "$elapsed" -ge "$BATTERY_INTERVAL" ] || continue
    elapsed=0
    if guard_disabled; then
      BATTERY_PERCENT=""
      BATTERY_STATUS=""
      BATTERY_PLUGGED=""
      BATTERY_CODE=12
      BATTERY_REASON="battery guard disabled"
    else
      battery_check 0
    fi
    charge_control
    if ! guard_disabled && [ "$BATTERY_CODE" -eq 10 ]; then
      guard_enter_pause "$BATTERY_REASON"
      say "Battery guard pausing the hub: $BATTERY_REASON"
      current=$(live_pid "$CHILD_PID_FILE" || true)
      if [ "$current" = "$pid" ]; then
        stop_pid "$pid" "Studio"
      else
        say "Studio already exited; not signaling a reused pid."
      fi
      model=$(live_pid "$MODEL_PID_FILE" || true)
      [ -z "$model" ] || stop_pid "$model" "the model server"
      rm -f "$MODEL_PID_FILE"
      release_wakelock
      stop_voice_helper
      say "Wake lock released while the hub is paused."
      return 0
    fi
    if ! guard_disabled && [ "$BATTERY_CODE" -eq 12 ]; then
      if [ -s "$PAUSE_FILE" ]; then
        guard_unavailable "$BATTERY_REASON" "hub stays paused until a safe reading returns"
      else
        guard_unavailable "$BATTERY_REASON" "hub keeps running without battery protection"
      fi
      if [ "$BATTERY_WARNED" -eq 0 ]; then
        say "Warning: battery guard unavailable: $BATTERY_REASON"
        BATTERY_WARNED=1
      fi
    else
      GUARD_UNAVAILABLE_REASON=""
    fi
    handle_charge_notice
  done
}

stop_all() {
  printf '%s\n' "$(date +%s)" > "$STOPPED_FILE" 2>/dev/null || true
  chmod 600 "$STOPPED_FILE" 2>/dev/null || true
  supervisor=$(live_pid "$SUPERVISOR_PID_FILE" || true)
  child=$(live_pid "$CHILD_PID_FILE" || true)
  model=$(live_pid "$MODEL_PID_FILE" || true)
  fleet_start=$(live_pid "$FLEET_START_PID_FILE" || true)
  watch=$(live_pid "$FLEET_WATCH_PID_FILE" || true)
  if [ -z "$supervisor$child$model$fleet_start$watch" ]; then
    say "OffGrid hub is not running."
  else
    [ -z "$watch" ] || stop_pid "$watch" "the fleet watcher"
    [ -z "$supervisor" ] || stop_pid "$supervisor" "the hub supervisor"
    [ -z "$fleet_start" ] || stop_pid "$fleet_start" "the model start"
    [ -z "$child" ] || stop_pid "$child" "Studio"
    [ -z "$model" ] || stop_pid "$model" "the model server"
  fi
  stop_voice_helper
  charge_restore
  rm -f "$SUPERVISOR_PID_FILE" "$CHILD_PID_FILE" "$MODEL_PID_FILE" \
    "$FLEET_START_PID_FILE" "$FLEET_WATCH_PID_FILE" "$PAUSE_FILE"
}

status_pids() {
  STATUS_SUPERVISOR=$(live_pid "$SUPERVISOR_PID_FILE" || true)
  STATUS_CHILD=$(live_pid "$CHILD_PID_FILE" || true)
  STATUS_MODEL=$(live_pid "$MODEL_PID_FILE" || true)
  STATUS_WATCH=$(live_pid "$FLEET_WATCH_PID_FILE" || true)
}

show_mode() {
  mode=""
  if [ -f "$MODE_FILE" ]; then
    read -r mode < "$MODE_FILE" || mode=""
  fi
  case "$mode" in
    chat-only)
      say "  mode:   chat only (hub and AI; no code tools)"
      ;;
    full-team)
      say "  mode:   full team"
      ;;
    *)
      case "$CHAT_ONLY" in
        0) say "  mode:   full team (not recorded yet)" ;;
        1) say "  mode:   chat only (hub and AI; no code tools) (not recorded yet)" ;;
        *) say "  mode:   invalid OFFGRID_HUB_CHAT_ONLY; expected 0 or 1" ;;
      esac
      ;;
  esac
}

# Ask the fleet registry directly instead of starting the full CLI.  The
# watcher runs this check every few seconds; `python3 -m offgrid` adds about a
# second of imports before it reaches the same peer request.  The helper caps
# its own peer search; the outer timeout only guards a wedged process.
fleet_peer_awake() {
  command -v python3 >/dev/null 2>&1 || return 1
  if command -v timeout >/dev/null 2>&1; then
    (cd "$ROOT" && PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}" \
      timeout 10 python3 -m offgrid.fleet_check --deadline 5) >/dev/null 2>&1
  else
    (cd "$ROOT" && PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}" \
      python3 -m offgrid.fleet_check --deadline 5) >/dev/null 2>&1
  fi
}

show_fleet_peers() {
  local peers code
  code=0
  peers=$(cd "$ROOT" && PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}" python3 -m offgrid fleet ping 2>&1) || code=$?
  if [ "$code" -eq 0 ]; then
    say "  peers:"
    printf '%s\n' "$peers" | sed 's/^/    /'
  elif [ "$code" -eq 1 ] && printf '%s' "$peers" | grep -q 'no peers configured'; then
    say "  peers:  none registered; chats use this phone"
  else
    say "  peers:  could not check; run python3 -m offgrid fleet ping"
  fi
}

show_fleet() {
  fleet=""
  if [ -f "$FLEET_MODE_FILE" ]; then
    read -r fleet < "$FLEET_MODE_FILE" || fleet=""
  fi
  case "$fleet" in
    fleet)
      say "  compute: fleet mode (LAN peers are tried first; the phone model runs only when no peer answers)"
      show_fleet_peers
      if fleet_peer_awake; then
        if [ -n "$STATUS_MODEL" ]; then
          say "  phone model: running (pid $STATUS_MODEL); it stops when a chat is idle and a peer answers"
        else
          say "  phone model: off while a peer answers"
        fi
      else
        if [ -n "$STATUS_MODEL" ]; then
          say "  phone model: running (pid $STATUS_MODEL); no peer answers"
        else
          say "  phone model: not running; no peer answers"
        fi
      fi
      ;;
    phone) say "  compute: this phone" ;;
    *) say "  compute: not recorded yet (start the hub once)" ;;
  esac
}

read_saved_limits() {
  SAVED_IDLE=""
  SAVED_TTL=""
  SAVED_LIMITS_ERROR=""
  if [ -L "$SESSION_LIMITS_FILE" ] || { [ -e "$SESSION_LIMITS_FILE" ] && [ ! -f "$SESSION_LIMITS_FILE" ]; }; then
    SAVED_LIMITS_ERROR="cannot read $SESSION_LIMITS_FILE (not a regular file)"
    return 1
  fi
  [ -f "$SESSION_LIMITS_FILE" ] || return 1
  if [ ! -r "$SESSION_LIMITS_FILE" ]; then
    SAVED_LIMITS_ERROR="cannot read $SESSION_LIMITS_FILE"
    return 1
  fi
  while IFS='=' read -r saved_name saved_value; do
    case "$saved_name" in
      idle) SAVED_IDLE="$saved_value" ;;
      ttl) SAVED_TTL="$saved_value" ;;
    esac
  done < "$SESSION_LIMITS_FILE"
  case "$SAVED_IDLE" in
    ''|*[!0-9]*) SAVED_LIMITS_ERROR="saved file is invalid: $SESSION_LIMITS_FILE" ; return 1 ;;
  esac
  case "$SAVED_TTL" in
    ''|*[!0-9]*) SAVED_LIMITS_ERROR="saved file is invalid: $SESSION_LIMITS_FILE" ; return 1 ;;
  esac
  if [ "$SAVED_IDLE" -lt 1 ] || [ "$SAVED_TTL" -lt 1 ] ||
    [ "$SAVED_TTL" -lt "$SAVED_IDLE" ]; then
    SAVED_LIMITS_ERROR="saved file is invalid: $SESSION_LIMITS_FILE"
    return 1
  fi
  return 0
}

show_session_limits() {
  if ! read_saved_limits; then
    if [ -n "$SAVED_LIMITS_ERROR" ]; then
      say "  sign-in limits: $SAVED_LIMITS_ERROR"
    else
      say "  sign-in limits: not saved (defaults: 7 days idle, 30 days total)"
    fi
    return
  fi
  say "  sign-in limits: $SAVED_IDLE s idle, $SAVED_TTL s total (saved)"
}

confirm_sign_out() {
  say "This will stop the hub, sign out every device, and replace the access key."
  say "The old key and sessions will stop working. Every device must enter the new key."
  if [ "${SIGN_OUT_ALL_YES:-0}" = "1" ]; then
    say "Confirmed with --yes."
    return 0
  fi
  if [ ! -t 0 ]; then
    die "refusing to sign out every device without a terminal; add --yes to confirm."
  fi
  printf 'Type "sign out all" to continue: '
  answer=""
  if ! IFS= read -r answer; then
    say ""
    say "Cancelled. Nothing changed."
    exit 1
  fi
  if [ "$answer" != "sign out all" ]; then
    say "Cancelled. Nothing changed."
    exit 1
  fi
  say "Confirmed."
}

remove_hub_access_file() {
  access_dir="$ROOT/.offgrid"
  access_file="$access_dir/hub-access.json"
  if [ -L "$access_dir" ]; then
    say "Warning: $access_dir is a symlink; refusing to follow it. Paired devices cannot sign in from this folder."
    return 1
  fi
  if [ -L "$access_file" ]; then
    rm -f "$access_file" || {
      say "Warning: could not remove the hub access link: $access_file"
      return 1
    }
    return 0
  fi
  if [ -e "$access_file" ] && [ ! -f "$access_file" ]; then
    say "Warning: hub access path is not a regular file: $access_file"
    return 1
  fi
  if [ -e "$access_file" ]; then
    rm -f "$access_file" || {
      say "Warning: could not remove the saved hub access: $access_file"
      return 1
    }
  fi
  return 0
}

revoke_paired_access() {
  pair_helper="$ROOT/scripts/termux_pair.py"
  pair_ok=0
  if command -v python3 >/dev/null 2>&1 && [ -f "$pair_helper" ]; then
    if python3 "$pair_helper" --root "$ROOT" revoke-all >/dev/null 2>&1 &&
      python3 "$pair_helper" --root "$ROOT" clear-codes >/dev/null 2>&1; then
      pair_ok=1
    fi
  fi
  if [ "$pair_ok" -ne 1 ]; then
    say "Warning: could not revoke paired devices with the pairing helper; removing the saved hub access instead."
  fi
  if ! remove_hub_access_file; then
    say "Warning: remove or rename $ROOT/.offgrid/hub-access.json by hand before starting the hub."
  fi
  return 0
}

sign_out_all() {
  confirm_sign_out
  stop_all
  release_wakelock
  waited=0
  while probe_studio && [ "$waited" -lt 3 ]; do
    sleep 1
    waited=$((waited + 1))
  done
  if probe_studio; then
    die "Studio still answers on 127.0.0.1:$PORT after the stop; stop it and run this again."
  fi
  if [ -L "$SESSION_FILE" ] || { [ -e "$SESSION_FILE" ] && [ ! -f "$SESSION_FILE" ]; }; then
    die "refusing to remove a non-regular session file: $SESSION_FILE"
  fi
  rm -f "$SESSION_FILE" || die "could not remove the saved sign-ins: $SESSION_FILE"
  mkdir -p "$STATE_DIR" "$(dirname "$KEY_FILE")" 2>/dev/null || die "could not create the state directory: $STATE_DIR"
  chmod 700 "$STATE_DIR" 2>/dev/null || die "could not make the state directory private: $STATE_DIR"
  revoke_paired_access
  if command -v python3 >/dev/null 2>&1; then
    rotate_access_key
    say "New access key file: $KEY_FILE"
  else
    check_key_path
    rm -f "$KEY_FILE" || die "could not remove the old access key: $KEY_FILE"
    say "Python is missing; removed the old access key. The next start creates a new key."
  fi
  say "Signed out every device."
  say "Start the hub again: sh $0"
}

# The update helper verifies, stages, swaps and restores files. The shell keeps
# the hub lifecycle: it stops the old hub only after staging succeeds, starts
# the new hub, and starts the previous hub again after a rollback.
update_cleanup_workspace() {
  [ -n "${UPDATE_WORKSPACE:-}" ] || return 0
  [ "${UPDATE_KEEP_WORKSPACE:-0}" = "0" ] || return 0
  update_parent=$(dirname "$UPDATE_WORKSPACE")
  update_base=$(basename "$UPDATE_WORKSPACE")
  [ "$update_parent" = "$(dirname "$ROOT")" ] || return 0
  case "$update_base" in
    .offgrid-update.*) rm -rf -- "$UPDATE_WORKSPACE" 2>/dev/null || true ;;
  esac
}

update_start_hub() {
  mkdir -p "$STATE_DIR" "$(dirname "$LOG")" 2>/dev/null || return 1
  chmod 700 "$STATE_DIR" 2>/dev/null || true
  touch "$LOG" 2>/dev/null || return 1
  chmod 600 "$LOG" 2>/dev/null || true
  if command -v nohup >/dev/null 2>&1; then
    if command -v setsid >/dev/null 2>&1; then
      setsid nohup sh "$ROOT/scripts/termux_hub.sh" >>"$LOG" 2>&1 </dev/null &
    else
      nohup sh "$ROOT/scripts/termux_hub.sh" >>"$LOG" 2>&1 </dev/null &
    fi
  else
    sh "$ROOT/scripts/termux_hub.sh" >>"$LOG" 2>&1 </dev/null &
  fi
  UPDATE_STARTED_PID=$!
  return 0
}

update_wait_health() {
  update_limit="${1:-$UPDATE_HEALTH_TIMEOUT}"
  update_waited=0
  while [ "$update_waited" -lt "$update_limit" ]; do
    sleep 1
    update_waited=$((update_waited + 1))
    status_pids
    if [ -n "$STATUS_SUPERVISOR" ] && [ -s "$PAUSE_FILE" ]; then
      UPDATE_PAUSED=1
      return 0
    fi
    if [ -n "$STATUS_SUPERVISOR" ] && probe_studio; then
      return 0
    fi
    if [ "$update_waited" -ge 3 ] && [ -z "$STATUS_SUPERVISOR" ]; then
      if [ -z "${UPDATE_STARTED_PID:-}" ] || ! pid_alive "$UPDATE_STARTED_PID"; then
        return 1
      fi
    fi
  done
  return 1
}

update_stop_started_hub() {
  stop_all || true
  update_tries=0
  while [ "$update_tries" -lt 5 ]; do
    if [ -n "${UPDATE_STARTED_PID:-}" ] && pid_alive "$UPDATE_STARTED_PID"; then
      stop_pid "$UPDATE_STARTED_PID" "the updated hub"
    fi
    status_pids
    if [ -z "$STATUS_SUPERVISOR$STATUS_CHILD$STATUS_MODEL$STATUS_WATCH" ]; then
      return 0
    fi
    stop_all || true
    update_tries=$((update_tries + 1))
    sleep 1
  done
  return 0
}

update_wait_down() {
  update_waited=0
  while probe_studio && [ "$update_waited" -lt 5 ]; do
    sleep 1
    update_waited=$((update_waited + 1))
  done
  if probe_studio; then
    return 1
  fi
  update_waited=0
  while [ "$update_waited" -lt 5 ]; do
    status_pids
    if [ -z "$STATUS_SUPERVISOR$STATUS_CHILD$STATUS_MODEL$STATUS_WATCH" ]; then
      return 0
    fi
    sleep 1
    update_waited=$((update_waited + 1))
  done
  status_pids
  [ -z "$STATUS_SUPERVISOR$STATUS_CHILD$STATUS_MODEL$STATUS_WATCH" ]
}

update_restart_previous() {
  if update_start_hub && update_wait_health; then
    say "The previous hub is running again."
  else
    say "The previous hub did not answer after rollback. Start it manually: sh $ROOT/scripts/termux_hub.sh"
  fi
}

update_run_rollback() {
  update_old_helper="$UPDATE_WORKSPACE/previous/scripts/termux_update.py"
  if [ -f "$update_old_helper" ] && [ ! -L "$update_old_helper" ]; then
    if python3 "$update_old_helper" rollback \
      --root "$ROOT" --workspace "$UPDATE_WORKSPACE"; then
      return 0
    fi
    say "The previous update helper could not finish rollback; trying the installed helper."
  fi
  [ -f "$ROOT/scripts/termux_update.py" ] || return 1
  python3 "$ROOT/scripts/termux_update.py" rollback \
    --root "$ROOT" --workspace "$UPDATE_WORKSPACE"
}

# One preflight for both a normal start and an update restart, so an update
# never stops a healthy hub for settings that the new hub cannot start with.
validate_startup_settings() {
  if [ -z "${TERMUX_VERSION:-}" ] && [ "${PREFIX:-}" != *com.termux* ]; then
    die "run this inside Termux on Android, not in a desktop terminal."
  fi
  command -v python3 >/dev/null 2>&1 || die "Python is missing; run 'sh scripts/termux_setup.sh' first."
  [ -f "$ROOT/OffGrid.sh" ] || die "OffGrid.sh is missing; extract the whole OffGrid folder."
  [ -f "$BATTERY_HELPER" ] || die "battery helper is missing: $BATTERY_HELPER"
  case "$PORT" in
    ''|*[!0-9]*) die "OFFGRID_HUB_PORT must be a number." ;;
  esac
  if [ "$PORT" -lt 1 ] || [ "$PORT" -gt 65535 ]; then
    die "OFFGRID_HUB_PORT must be between 1 and 65535."
  fi
  if [ -L "$SESSION_LIMITS_FILE" ]; then
    die "session limits file is a symlink; remove it: $SESSION_LIMITS_FILE"
  fi
  if [ -e "$SESSION_LIMITS_FILE" ] && [ ! -f "$SESSION_LIMITS_FILE" ]; then
    die "session limits path is not a regular file: $SESSION_LIMITS_FILE"
  fi
  if [ -f "$SESSION_LIMITS_FILE" ] && read_saved_limits; then
    [ -n "$SESSION_IDLE_SECONDS" ] || SESSION_IDLE_SECONDS="$SAVED_IDLE"
    [ -n "$SESSION_TTL_SECONDS" ] || SESSION_TTL_SECONDS="$SAVED_TTL"
  fi
  SESSION_IDLE_SECONDS="${SESSION_IDLE_SECONDS:-604800}"
  SESSION_TTL_SECONDS="${SESSION_TTL_SECONDS:-2592000}"
  case "$SESSION_IDLE_SECONDS" in
    ''|*[!0-9]*) die "OFFGRID_HUB_SESSION_IDLE_SECONDS must be a positive whole number." ;;
  esac
  case "$SESSION_TTL_SECONDS" in
    ''|*[!0-9]*) die "OFFGRID_HUB_SESSION_TTL_SECONDS must be a positive whole number." ;;
  esac
  if [ "$SESSION_IDLE_SECONDS" -lt 1 ]; then
    die "OFFGRID_HUB_SESSION_IDLE_SECONDS must be a positive whole number."
  fi
  if [ "$SESSION_TTL_SECONDS" -lt "$SESSION_IDLE_SECONDS" ]; then
    die "OFFGRID_HUB_SESSION_TTL_SECONDS must be at least the idle seconds."
  fi
  case "$CHAT_ONLY" in
    0|1) ;;
    *) die "OFFGRID_HUB_CHAT_ONLY must be 0 or 1." ;;
  esac
  case "$FLEET" in
    0|1) ;;
    *) die "OFFGRID_HUB_FLEET must be 0 or 1." ;;
  esac
  case "$FLEET_INTERVAL" in
    ''|*[!0-9]*) die "OFFGRID_HUB_FLEET_INTERVAL must be a positive whole number." ;;
  esac
  if [ "$FLEET_INTERVAL" -lt 1 ]; then
    die "OFFGRID_HUB_FLEET_INTERVAL must be a positive whole number."
  fi
  if ! battery_error=$(python3 "$BATTERY_HELPER" validate \
    "$BATTERY_GUARD" "$BATTERY_MIN" "$BATTERY_RESUME" "$BATTERY_MAX" \
    "$BATTERY_MAX_TEMP" "$BATTERY_RESUME_TEMP" "$BATTERY_INTERVAL" 2>&1); then
    die "${battery_error:-invalid battery settings}"
  fi
  for file in "$MODE_FILE" "$FLEET_MODE_FILE"; do
    if [ -L "$file" ]; then
      die "hub mode file is a symlink; remove it: $file"
    fi
  done
}

run_update() {
  update_zip="$1"
  [ -f "$ROOT/scripts/termux_update.py" ] || die "update helper is missing: $ROOT/scripts/termux_update.py"
  case "$UPDATE_HEALTH_TIMEOUT" in
    ''|*[!0-9]*) die "OFFGRID_HUB_UPDATE_TIMEOUT must be a positive whole number." ;;
  esac
  if [ "$UPDATE_HEALTH_TIMEOUT" -lt 1 ]; then
    die "OFFGRID_HUB_UPDATE_TIMEOUT must be a positive whole number."
  fi
  validate_startup_settings

  # Keep the saved chat-only and fleet modes unless the caller gave explicit
  # environment values for this start. The background hub inherits these.
  saved_mode=""
  saved_fleet=""
  if [ -f "$MODE_FILE" ] && [ ! -L "$MODE_FILE" ]; then
    read -r saved_mode < "$MODE_FILE" || saved_mode=""
  fi
  if [ -f "$FLEET_MODE_FILE" ] && [ ! -L "$FLEET_MODE_FILE" ]; then
    read -r saved_fleet < "$FLEET_MODE_FILE" || saved_fleet=""
  fi
  if [ -z "${OFFGRID_HUB_CHAT_ONLY:-}" ]; then
    case "$saved_mode" in
      chat-only) export OFFGRID_HUB_CHAT_ONLY=1 ;;
      full-team) export OFFGRID_HUB_CHAT_ONLY=0 ;;
    esac
  fi
  if [ -z "${OFFGRID_HUB_FLEET:-}" ]; then
    case "$saved_fleet" in
      fleet) export OFFGRID_HUB_FLEET=1 ;;
      phone) export OFFGRID_HUB_FLEET=0 ;;
    esac
  fi

  UPDATE_WORKSPACE=""
  UPDATE_KEEP_WORKSPACE=0
  UPDATE_STARTED_PID=""
  UPDATE_PAUSED=0
  trap update_cleanup_workspace EXIT
  workspace="$(dirname "$ROOT")/.offgrid-update.$$"
  update_suffix=1
  while [ -e "$workspace" ] || [ -L "$workspace" ]; do
    workspace="$(dirname "$ROOT")/.offgrid-update.$$-$update_suffix"
    update_suffix=$((update_suffix + 1))
  done
  UPDATE_WORKSPACE="$workspace"
  # Leave the app folder before the helper swaps it so no process keeps the
  # old folder as its working directory.
  cd "$(dirname "$ROOT")" 2>/dev/null || true

  say "Checking the signed release ZIP..."
  if ! python3 "$ROOT/scripts/termux_update.py" stage \
    --root "$ROOT" --zip "$update_zip" --workspace "$workspace"; then
    say "Update cancelled. The hub was not stopped and nothing changed."
    exit 1
  fi

  WAS_RUNNING=0
  status_pids
  if [ -n "$STATUS_SUPERVISOR$STATUS_CHILD$STATUS_MODEL$STATUS_WATCH" ]; then
    WAS_RUNNING=1
  fi
  if [ "$WAS_RUNNING" = "1" ]; then
    say "Stopping the hub for the update..."
    stop_all
    release_wakelock
    if ! update_wait_down; then
      say "Update cancelled: the hub is still using port $PORT. Nothing was replaced."
      if ! probe_studio; then
        status_pids
        if [ -z "$STATUS_SUPERVISOR$STATUS_CHILD$STATUS_MODEL$STATUS_WATCH" ]; then
          update_start_hub || true
          update_wait_health || true
        fi
      fi
      exit 1
    fi
  elif probe_studio; then
    say "Update cancelled: Studio already answers on port $PORT. Stop it before updating."
    exit 1
  fi

  UPDATE_KEEP_WORKSPACE=1
  say "Installing the verified release..."
  if ! python3 "$ROOT/scripts/termux_update.py" activate \
    --root "$ROOT" --workspace "$workspace"; then
    cd "$ROOT" 2>/dev/null || true
    if update_run_rollback >/dev/null 2>&1; then
      UPDATE_KEEP_WORKSPACE=0
      cd "$ROOT" 2>/dev/null || true
      say "Update failed; the previous files are restored."
      if [ "$WAS_RUNNING" = "1" ]; then
        update_restart_previous
      fi
    else
      say "Update failed and automatic rollback did not finish."
      say "The previous files are kept in: $workspace"
      say "Do not delete that folder. Check the error above."
    fi
    exit 1
  fi
  cd "$ROOT" 2>/dev/null || true

  say "Starting the updated hub..."
  update_failed=0
  if ! update_start_hub; then
    say "Could not start the updated hub; rolling back..."
    update_failed=1
  elif ! update_wait_health; then
    say "The updated hub did not become healthy; rolling back..."
    update_failed=1
  fi
  if [ "$update_failed" = "1" ]; then
    update_stop_started_hub
    release_wakelock
    update_wait_down || true
    if ! update_run_rollback; then
      say "Rollback failed. The previous files are kept in: $workspace"
      say "Do not delete that folder. Check the error above."
      exit 1
    fi
    UPDATE_KEEP_WORKSPACE=0
    cd "$ROOT" 2>/dev/null || true
    say "The previous version was restored."
    if [ "$WAS_RUNNING" = "1" ]; then
      update_restart_previous
    else
      say "The hub was not running before the update, so it is left stopped."
    fi
    exit 1
  fi

  if ! python3 "$ROOT/scripts/termux_update.py" commit \
    --root "$ROOT" --workspace "$workspace"; then
    UPDATE_KEEP_WORKSPACE=1
    say "Warning: the update is running, but the backup could not be removed from: $workspace"
  else
    UPDATE_KEEP_WORKSPACE=0
  fi
  if [ "$UPDATE_PAUSED" = "1" ]; then
    say "OffGrid updated. The battery guard has paused the hub until the phone is safe."
  else
    say "OffGrid updated and running."
  fi
  say "Check: sh scripts/termux_hub.sh --status"
  exit 0
}

# Read-only queries must not run setup or print setup warnings.
case "${1:-}" in
  --key-mode)
    key_mode
    exit 0
    ;;
  --status-code)
    status_pids
    if [ -n "$STATUS_SUPERVISOR" ]; then
      exit 0
    elif [ -n "$STATUS_CHILD$STATUS_MODEL$STATUS_WATCH" ]; then
      exit 3
    else
      exit 1
    fi
    ;;
  --self-test)
    shift
    command -v python3 >/dev/null 2>&1 || die "Python is missing; run 'sh scripts/termux_setup.sh' first."
    [ -f "$ROOT/scripts/termux_selftest.py" ] || die "self-test helper is missing: $ROOT/scripts/termux_selftest.py"
    exec python3 "$ROOT/scripts/termux_selftest.py" --root "$ROOT" --port "$PORT" "$@"
    ;;
  --pair)
    shift
    [ "$#" -le 1 ] || die "usage: sh scripts/termux_hub.sh --pair [LABEL]"
    command -v python3 >/dev/null 2>&1 || die "Python is missing; run 'sh scripts/termux_setup.sh' first."
    [ -f "$ROOT/scripts/termux_pair.py" ] || die "pairing helper is missing: $ROOT/scripts/termux_pair.py"
    if [ "$#" -eq 1 ]; then
      [ -n "${1:-}" ] || die "usage: sh scripts/termux_hub.sh --pair [LABEL]"
      exec python3 "$ROOT/scripts/termux_pair.py" --root "$ROOT" create --label "$1"
    fi
    exec python3 "$ROOT/scripts/termux_pair.py" --root "$ROOT" create
    ;;
  --devices)
    [ "$#" -eq 1 ] || die "usage: sh scripts/termux_hub.sh --devices"
    command -v python3 >/dev/null 2>&1 || die "Python is missing; run 'sh scripts/termux_setup.sh' first."
    [ -f "$ROOT/scripts/termux_pair.py" ] || die "pairing helper is missing: $ROOT/scripts/termux_pair.py"
    exec python3 "$ROOT/scripts/termux_pair.py" --root "$ROOT" devices
    ;;
  --revoke)
    [ "$#" -eq 2 ] || die "usage: sh scripts/termux_hub.sh --revoke <DEVICE_ID>"
    [ -n "${2:-}" ] || die "usage: sh scripts/termux_hub.sh --revoke <DEVICE_ID>"
    command -v python3 >/dev/null 2>&1 || die "Python is missing; run 'sh scripts/termux_setup.sh' first."
    [ -f "$ROOT/scripts/termux_pair.py" ] || die "pairing helper is missing: $ROOT/scripts/termux_pair.py"
    revoke_id="$2"
    exec python3 "$ROOT/scripts/termux_pair.py" --root "$ROOT" revoke "$revoke_id"
    ;;
  --revoke-all)
    [ "$#" -eq 1 ] || die "usage: sh scripts/termux_hub.sh --revoke-all"
    command -v python3 >/dev/null 2>&1 || die "Python is missing; run 'sh scripts/termux_setup.sh' first."
    [ -f "$ROOT/scripts/termux_pair.py" ] || die "pairing helper is missing: $ROOT/scripts/termux_pair.py"
    exec python3 "$ROOT/scripts/termux_pair.py" --root "$ROOT" revoke-all
    ;;
  --backup)
    [ "$#" -eq 2 ] || die "usage: sh scripts/termux_hub.sh --backup <FILE>"
    [ -n "${2:-}" ] || die "usage: sh scripts/termux_hub.sh --backup <FILE>"
    command -v python3 >/dev/null 2>&1 || die "Python is missing; run 'sh scripts/termux_setup.sh' first."
    [ -f "$ROOT/scripts/termux_backup.py" ] || die "backup helper is missing: $ROOT/scripts/termux_backup.py"
    backup_file="$2"
    exec python3 "$ROOT/scripts/termux_backup.py" backup \
      --root "$ROOT" --state-dir "$STATE_DIR" --out "$backup_file"
    ;;
  --restore)
    [ "$#" -eq 2 ] || die "usage: sh scripts/termux_hub.sh --restore <FILE>"
    [ -n "${2:-}" ] || die "usage: sh scripts/termux_hub.sh --restore <FILE>"
    command -v python3 >/dev/null 2>&1 || die "Python is missing; run 'sh scripts/termux_setup.sh' first."
    [ -f "$ROOT/scripts/termux_backup.py" ] || die "backup helper is missing: $ROOT/scripts/termux_backup.py"
    restore_file="$2"
    configure_charge
    restore_was_running=0
    status_pids
    if [ -n "$STATUS_SUPERVISOR$STATUS_CHILD$STATUS_MODEL$STATUS_WATCH" ]; then
      restore_was_running=1
      say "Stopping the hub for restore..."
      stop_all
      release_wakelock
      restore_waited=0
      while probe_studio && [ "$restore_waited" -lt 5 ]; do
        sleep 1
        restore_waited=$((restore_waited + 1))
      done
      if probe_studio; then
        say "Restore cancelled: Studio still answers on 127.0.0.1:$PORT."
        if update_start_hub; then
          update_wait_health || true
        fi
        exit 1
      fi
    elif probe_studio; then
      die "Studio already answers on port $PORT. Stop it before restoring."
    fi
    restore_code=0
    python3 "$ROOT/scripts/termux_backup.py" restore "$restore_file" \
      --root "$ROOT" --state-dir "$STATE_DIR" --replace || restore_code=$?
    if [ "$restore_code" -ne 0 ]; then
      say "Restore failed. Check the error above."
      if [ "$restore_was_running" = "1" ]; then
        if update_start_hub && update_wait_health; then
          say "The previous hub is running again."
        else
          say "The hub did not restart. Start it manually: sh $ROOT/scripts/termux_hub.sh"
        fi
      fi
      exit "$restore_code"
    fi
    say "Encrypted backup restored."
    if [ "$restore_was_running" = "1" ]; then
      if [ -z "${OFFGRID_HUB_CHAT_ONLY:-}" ] && [ -f "$MODE_FILE" ] && [ ! -L "$MODE_FILE" ]; then
        restored_mode=""
        read -r restored_mode < "$MODE_FILE" || restored_mode=""
        case "$restored_mode" in
          chat-only) export OFFGRID_HUB_CHAT_ONLY=1 ;;
          full-team) export OFFGRID_HUB_CHAT_ONLY=0 ;;
        esac
      fi
      if [ -z "${OFFGRID_HUB_FLEET:-}" ] && [ -f "$FLEET_MODE_FILE" ] && [ ! -L "$FLEET_MODE_FILE" ]; then
        restored_fleet=""
        read -r restored_fleet < "$FLEET_MODE_FILE" || restored_fleet=""
        case "$restored_fleet" in
          fleet) export OFFGRID_HUB_FLEET=1 ;;
          phone) export OFFGRID_HUB_FLEET=0 ;;
        esac
      fi
      if update_start_hub && update_wait_health; then
        say "The hub is running again."
      else
        say "Restore finished, but the hub did not answer. Start it manually: sh $ROOT/scripts/termux_hub.sh"
      fi
    else
      say "The hub was not running. Start it again with: sh $ROOT/scripts/termux_hub.sh"
    fi
    exit 0
    ;;
esac

configure_charge

case "${1:-}" in
  --https)
    HUB_HTTPS=1
    shift
    if [ "${1:-}" = "--stay-signed-in" ]; then
      STAY_SIGNED_IN=1
      shift
    fi
    [ "$#" -eq 0 ] || die "unknown option: $1 (try --help)"
    ;;
  --stay-signed-in)
    STAY_SIGNED_IN=1
    shift
    if [ "${1:-}" = "--https" ]; then
      HUB_HTTPS=1
      shift
    fi
    [ "$#" -eq 0 ] || die "unknown option: $1 (try --help)"
    ;;
  --status)
    status_pids
    show_key_security
    if [ -n "$STATUS_SUPERVISOR" ]; then
      say "OffGrid hub process is running (pid $STATUS_SUPERVISOR)."
      if probe_studio; then
        say "  health: Studio responds on 127.0.0.1:$PORT."
      else
        say "  health: no response yet (Studio may be starting or failed)."
      fi
      show_url
      show_mode
      show_fleet
      [ -z "$STATUS_CHILD" ] || say "  studio: pid $STATUS_CHILD"
      [ -z "$STATUS_MODEL" ] || say "  model:  pid $STATUS_MODEL"
      battery_summary
    elif [ -n "$STATUS_CHILD$STATUS_MODEL$STATUS_WATCH" ]; then
      say "OffGrid hub supervisor is not running."
      [ -z "$STATUS_CHILD" ] || say "  leftover Studio: pid $STATUS_CHILD"
      [ -z "$STATUS_MODEL" ] || say "  leftover model server: pid $STATUS_MODEL"
      [ -z "$STATUS_WATCH" ] || say "  leftover fleet watcher: pid $STATUS_WATCH"
      say "Run --stop to clean up."
    else
      say "OffGrid hub is not running."
      battery_summary
    fi
    show_last_guard_event
    show_session_limits
    exit 0
    ;;
  --stop)
    stop_all
    release_wakelock
    exit 0
    ;;
  --update)
    [ "$#" -eq 2 ] || die "usage: sh scripts/termux_hub.sh --update <release.zip>"
    [ -n "${2:-}" ] || die "usage: sh scripts/termux_hub.sh --update <release.zip>"
    run_update "$2"
    ;;
  --sign-out-all)
    SIGN_OUT_ALL_YES=0
    case "${2:-}" in
      "") ;;
      --yes) SIGN_OUT_ALL_YES=1 ;;
      *) die "unknown option: $2 (try --help)" ;;
    esac
    [ "$#" -le 2 ] || die "unexpected argument: $3"
    sign_out_all
    exit 0
    ;;
  "")
    ;;
  *)
    die "unknown option: $1 (try --help)"
    ;;
esac

if [ "$STAY_SIGNED_IN" = "1" ]; then
  SESSION_IDLE_SECONDS="$LONG_SESSION_SECONDS"
  SESSION_TTL_SECONDS="$LONG_SESSION_SECONDS"
fi

validate_startup_settings

mkdir -p "$STATE_DIR" "$(dirname "$KEY_FILE")" "$(dirname "$LOG")"
chmod 700 "$STATE_DIR" 2>/dev/null || die "could not make the state directory private: $STATE_DIR"
if [ "$STAY_SIGNED_IN" = "1" ]; then
  [ ! -L "$SESSION_LIMITS_FILE" ] || die "session limits file is a symlink; remove it: $SESSION_LIMITS_FILE"
  printf 'idle=%s\nttl=%s\n' "$SESSION_IDLE_SECONDS" "$SESSION_TTL_SECONDS" \
    > "$SESSION_LIMITS_FILE" || die "could not save the sign-in limits: $SESSION_LIMITS_FILE"
  chmod 600 "$SESSION_LIMITS_FILE" 2>/dev/null || die "could not make the sign-in limits private: $SESSION_LIMITS_FILE"
fi

for file in "$SUPERVISOR_PID_FILE" "$CHILD_PID_FILE" "$MODEL_PID_FILE" "$FLEET_START_PID_FILE" "$FLEET_WATCH_PID_FILE"; do
  pid=$(read_pid "$file" || true)
  if [ -n "$pid" ] && pid_alive "$pid"; then
    die "OffGrid hub or its child is already running (pid $pid). Use --status or --stop."
  fi
  rm -f "$file"
done

# A dead supervisor can leave its wake-lock marker behind. Release that stale
# claim before the new supervisor acquires its own lock.
release_wakelock
rm -f "$PAUSE_FILE" "$STOPPED_FILE"

if [ "$CHAT_ONLY" = "1" ]; then
  hub_mode=chat-only
else
  hub_mode=full-team
fi
printf '%s\n' "$hub_mode" > "$MODE_FILE" 2>/dev/null || die "could not record the hub mode: $MODE_FILE"
chmod 600 "$MODE_FILE" 2>/dev/null || true
if [ "$FLEET" = "1" ]; then
  fleet_mode=fleet
else
  fleet_mode=phone
fi
printf '%s\n' "$fleet_mode" > "$FLEET_MODE_FILE" 2>/dev/null || die "could not record the fleet mode: $FLEET_MODE_FILE"
chmod 600 "$FLEET_MODE_FILE" 2>/dev/null || true
printf '%s\n' "$HUB_HTTPS" > "$HTTPS_FILE" 2>/dev/null || die "could not record the HTTPS mode: $HTTPS_FILE"
chmod 600 "$HTTPS_FILE" 2>/dev/null || true
charge_restore

ensure_access_key

touch "$LOG"
chmod 600 "$LOG" 2>/dev/null || true
write_pid "$SUPERVISOR_PID_FILE" "$$" || die "could not record the supervisor process."

cleanup() {
  trap - EXIT INT TERM HUP
  if [ -n "${MONITOR_SLEEP_PID:-}" ]; then
    kill "$MONITOR_SLEEP_PID" 2>/dev/null || true
    MONITOR_SLEEP_PID=""
  fi
  if [ -n "${LAN_WATCH_PID:-}" ]; then
    kill "$LAN_WATCH_PID" 2>/dev/null || true
  fi
  if [ -n "${FLEET_WATCH_PID:-}" ]; then
    kill "$FLEET_WATCH_PID" 2>/dev/null || true
  fi
  watch=$(read_pid "$FLEET_WATCH_PID_FILE" || true)
  [ -z "$watch" ] || say "Stopping the fleet watcher (pid $watch)..."
  rm -f "$FLEET_WATCH_PID_FILE"
  fleet_start=$(read_pid "$FLEET_START_PID_FILE" || true)
  [ -z "$fleet_start" ] || say "Stopping the model start (pid $fleet_start)..."
  rm -f "$FLEET_START_PID_FILE"
  child=$(read_pid "$CHILD_PID_FILE" || true)
  if [ -z "$child" ] && [ -n "${CHILD:-}" ] && pid_alive "$CHILD"; then
    child="$CHILD"
  fi
  [ -z "$child" ] || say "Stopping Studio (pid $child)..."
  model=$(read_pid "$MODEL_PID_FILE" || true)
  [ -z "$model" ] || say "Stopping the model server (pid $model)..."
  stop_pids "$watch" "$fleet_start" "$child" "$model"
  stop_voice_helper
  release_wakelock
  charge_restore
  rm -f "$SUPERVISOR_PID_FILE" "$CHILD_PID_FILE" "$MODEL_PID_FILE" \
    "$PAUSE_FILE"
}
on_int() {
  printf '%s\n' "$(date +%s)" > "$STOPPED_FILE" 2>/dev/null || true
  exit 130
}
trap cleanup EXIT
trap on_int INT
trap 'exit 143' TERM
trap 'exit 129' HUP

if [ "$LOCAL_ONLY" = "1" ]; then
  say "Starting the OffGrid hub on this phone only (127.0.0.1)."
elif [ "$CHAT_ONLY" = "1" ]; then
  say "Starting the OffGrid hub and AI (chat only)."
else
  say "Starting OffGrid Studio as a keyed LAN hub."
fi
show_url
if [ "$HUB_HTTPS" = "1" ]; then
  say "  https: local HTTPS enabled; accept the certificate warning and compare the fingerprint shown by Studio."
fi
if [ "$FLEET" = "1" ]; then
  say "  model: fleet mode (LAN peers are tried first; the phone model runs only when no peer answers)"
else
  say "  model: this phone"
fi
say "  log:  $LOG"
say "  sign-in: ends after $SESSION_IDLE_SECONDS s idle or $SESSION_TTL_SECONDS s total."
say "Battery guard: pause at or below $BATTERY_MIN%, resume at $BATTERY_RESUME%, hot at $BATTERY_MAX_TEMP C."
if [ "$CHARGE_ENABLED" -eq 1 ]; then
  say "Charge switch: off at $CHARGE_STOP%, on at $CHARGE_RESUME%."
fi
say "Leave Termux open. Disable battery optimization for Termux if Android stops it."
say "Press Ctrl+C to stop; use --stop from another Termux session if needed."
say

if [ "$LOCAL_ONLY" != "1" ]; then
  watch_lan &
  LAN_WATCH_PID=$!
fi
if [ "$FLEET" = "1" ]; then
  watch_fleet &
  FLEET_WATCH_PID=$!
  write_pid "$FLEET_WATCH_PID_FILE" "$FLEET_WATCH_PID" || true
fi

while :; do
  wait_for_safe
  start_voice_helper
  peer_awake=0
  if [ "$FLEET" = "1" ] && fleet_peer_awake; then
    peer_awake=1
  fi
  if [ "$peer_awake" = "1" ]; then
    model=$(live_pid "$MODEL_PID_FILE" || true)
    if [ -n "$model" ]; then
      stop_pid "$model" "the model server"
      rm -f "$MODEL_PID_FILE"
    fi
  fi
  if [ "$FLEET" = "1" ] && [ "$peer_awake" != "${FLEET_LAST_STATE:-}" ]; then
    if [ "$peer_awake" = "1" ]; then
      say "Peer answers; starting Studio without the phone model."
    else
      say "No peer answers; starting the phone model as the fallback."
    fi
    FLEET_LAST_STATE="$peer_awake"
  fi
  acquire_wakelock
  rm -f "$CHILD_PID_FILE"
  set -- \
    --host "$HUB_HOST" \
    --port "$PORT" \
    --access-key-file "$KEY_FILE" \
    --session-file "$SESSION_FILE" \
    --session-idle-seconds "$SESSION_IDLE_SECONDS" \
    --session-ttl-seconds "$SESSION_TTL_SECONDS" \
    --no-open
  if [ "$FLEET" = "1" ]; then
    set -- "$@" --fleet
  fi
  if [ "$CHAT_ONLY" = "1" ]; then
    set -- "$@" --chat-only
  fi
  if [ "$HUB_HTTPS" = "1" ]; then
    set -- "$@" --https --tls-address "${OFFGRID_HUB_TLS_ADDRESS:-}"
  fi
  if [ "$peer_awake" = "1" ]; then
    OFFGRID_NO_SERVER=1 OFFGRID_MODEL_PID_FILE="$MODEL_PID_FILE" \
      OFFGRID_HUB_STATE_DIR="$STATE_DIR" \
      sh "$ROOT/OffGrid.sh" studio "$@" >>"$LOG" 2>&1 &
  else
    OFFGRID_MODEL_PID_FILE="$MODEL_PID_FILE" \
      OFFGRID_HUB_STATE_DIR="$STATE_DIR" \
      sh "$ROOT/OffGrid.sh" studio "$@" >>"$LOG" 2>&1 &
  fi
  CHILD=$!
  write_pid "$CHILD_PID_FILE" "$CHILD" || die "could not record the Studio process."
  monitor_child "$CHILD"
  if wait "$CHILD"; then
    status=0
  else
    status=$?
  fi
  CHILD=""
  rm -f "$CHILD_PID_FILE"
  # Studio can exit while its model server is still alive.  Keep that
  # record so the next start reuses the server and --stop can still find it;
  # remove it only when the model is already gone.
  model=$(live_pid "$MODEL_PID_FILE" || true)
  [ -n "$model" ] || rm -f "$MODEL_PID_FILE"
  if [ -s "$PAUSE_FILE" ]; then
    say "Hub paused for battery health: $(cat "$PAUSE_FILE")"
    say "It will try to resume when the phone is charged or cooler; if Android stops Termux, start it again."
    continue
  fi
  say "Studio exited (status $status); restarting in 5 seconds. Press Ctrl+C to stop."
  sleep 5
done
