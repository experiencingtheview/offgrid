#!/usr/bin/env sh
# Boot-into-OffGrid kiosk helper for Termux on Android.
#
# No root, no wipe, no bootloader unlock. This script writes one Termux:Boot
# hook, saves kiosk settings and the owner exit PIN/gesture hash, starts the
# Command Center full screen, and restarts it after a crash or hang. Kiosk exit
# goes only through the owner PIN or gesture. Uninstall removes the hook and
# turns kiosk mode off while keeping chats, models, keys and backups.
set -u
umask 077

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd) || exit 2
HUB_STATE="${OFFGRID_HUB_STATE_DIR:-${HOME:-}/.offgrid/termux-hub}"
WORKSPACE="${OFFGRID_KIOSK_WORKSPACE:-${HOME:-}}"
STATE_DIR="$WORKSPACE/.offgrid/kiosk"
HOOK="$HOME/.termux/boot/offgrid-kiosk"
HOOK_MARKER="OFFGRID-KIOSK-HOOK"
URL=""
PID_FILE="$STATE_DIR/kiosk.pid"
SUPERVISOR_PID_FILE="$STATE_DIR/supervisor.pid"
EXIT_MARKER="$STATE_DIR/exit-requested"
LOG="$STATE_DIR/kiosk.log"

say() {
  printf '%s\n' "$*"
}

die() {
  printf 'OffGrid kiosk: %s\n' "$*" >&2
  exit 2
}

usage() {
  cat <<'EOF'
Usage: sh scripts/termux_kiosk.sh <install|status|guide|allowlist|open|boot|exit|lock-setup|confirm-lockdown|uninstall|--help>

Phone kiosk mode for OffGrid on a DOOGEE/Termux phone. No root, no wipe, no
bootloader unlock.

  install    save kiosk settings, require the companion allowlist (Meshtastic,
             MeshCore, ATAK), set the exit PIN/gesture from OFFGRID_KIOSK_PIN
             or OFFGRID_KIOSK_GESTURE, and write the Termux:Boot hook
  status     show kiosk mode, allowlist, exit gate, thermal report and boot timing
  guide      guided first-boot setup (--experience beginner|experienced)
  allowlist  show the allowlist; add a safe extra app with --add NAME
  open       open the local Command Center full screen
  boot       boot hook entry: start Command Center, open it, and restart it
             after a crash or hang (battery/thermal guard uses termux_battery.py)
  exit       leave kiosk mode with the owner PIN or gesture (lockout applies)
  lock-setup show the Android device-owner lock-task and screen-pinning steps
  confirm-lockdown  after doing the lock-setup steps, record that Android lock
             task, the OffGrid home app and the escape-path blocks are set
  uninstall  stop kiosk supervision, remove the OffGrid boot hook, turn kiosk
             mode off, and keep chats, models, keys and backups
  --help     show this help

Environment:
  OFFGRID_KIOSK_WORKSPACE  folder for .offgrid/kiosk state (default: $HOME)
  OFFGRID_KIOSK_PIN        4-8 digit owner exit PIN (read at install/exit)
  OFFGRID_KIOSK_GESTURE    owner exit gesture, e.g. "up,up,down,tap"
  OFFGRID_KIOSK_START_CMD  command used to start the Command Center
                           (default: sh OffGrid.sh command --no-open)
  OFFGRID_KIOSK_START_TIMEOUT  seconds to wait for health at boot (default 90)
  OFFGRID_KIOSK_HANG_TIMEOUT   seconds of failed health before a restart (default 30)

Order of install:
  1. Install Termux:Boot from F-Droid and open it once.
  2. Set OFFGRID_KIOSK_PIN (or OFFGRID_KIOSK_GESTURE) in Termux.
  3. Run: sh scripts/termux_kiosk.sh install
  4. Run: sh scripts/termux_kiosk.sh lock-setup
  5. After those Android steps, run: sh scripts/termux_kiosk.sh confirm-lockdown
  6. Reboot and check: sh scripts/termux_kiosk.sh status

Uninstall is reversible. It removes only the OffGrid boot hook and turns kiosk
mode off. Use lock-setup to remove a device-owner admin or reset the home app.
EOF
}

termux_guard() {
  if [ -z "${TERMUX_VERSION:-}" ] && [ "${PREFIX:-}" != *com.termux* ]; then
    die "run this inside Termux on the phone, not in a desktop terminal."
  fi
}

run_kiosk() {
  command -v python3 >/dev/null 2>&1 || die "Python is missing; run: sh scripts/termux_setup.sh"
  PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}" python3 -m offgrid kiosk "$@" --workspace "$WORKSPACE"
}

config_value() {
  python3 - "$STATE_DIR/kiosk.json" "$1" <<'PY' 2>/dev/null || true
import json
import sys
from pathlib import Path

try:
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
except Exception:
    raise SystemExit(0)
parts = sys.argv[2].split(".")
value = data
for part in parts:
    if not isinstance(value, dict):
        value = ""
        break
    value = value.get(part, "")
if isinstance(value, (dict, list)):
    print("")
elif value is None:
    print("")
else:
    print(value)
PY
}

read_url() {
  URL=$(config_value phone.url)
  if [ -z "$URL" ]; then
    URL="http://127.0.0.1:8098/?kiosk=1"
  fi
}

url_port() {
  python3 - "$1" <<'PY' 2>/dev/null || printf '8098\n'
import sys
import urllib.parse

parsed = urllib.parse.urlsplit(sys.argv[1])
print(parsed.port or (443 if parsed.scheme == "https" else 80))
PY
}

health() {
  python3 - "$1" >/dev/null 2>&1 <<'PY'
import ssl
import sys
import urllib.parse
import urllib.request

url = urllib.parse.urlsplit(sys.argv[1])
health = "%s://%s/health" % (url.scheme or "http", url.netloc)
kwargs = {"timeout": 2}
if url.scheme == "https":
    kwargs["context"] = ssl._create_unverified_context()
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
with opener.open(health, **kwargs) as response:
    if not (200 <= int(response.status) < 300):
        raise SystemExit(1)
PY
}

open_url() {
  read_url
  if command -v am >/dev/null 2>&1; then
    am start -a android.intent.action.VIEW -d "$URL" >>"$LOG" 2>&1
    return $?
  fi
  if command -v termux-open-url >/dev/null 2>&1; then
    termux-open-url "$URL" >>"$LOG" 2>&1
    return $?
  fi
  say "No am or termux-open-url command found. Open $URL on the phone."
  return 1
}

write_hook() {
  force="${1:-0}"
  boot_dir="$HOME/.termux/boot"
  if [ -L "$HOME/.termux" ] || [ -L "$boot_dir" ]; then
    die "boot folder is a symlink; refusing to write the boot hook: $boot_dir"
  fi
  mkdir -p "$boot_dir" || die "could not create the boot folder: $boot_dir"
  if [ -e "$HOOK" ] || [ -L "$HOOK" ]; then
    if [ -L "$HOOK" ] || [ ! -f "$HOOK" ]; then
      die "boot hook path is not a regular file: $HOOK"
    fi
    if ! grep -q "$HOOK_MARKER" "$HOOK" 2>/dev/null; then
      if [ "$force" != "1" ]; then
        die "a different boot hook already exists at $HOOK. Back it up and re-run with --force."
      fi
      cp "$HOOK" "$STATE_DIR/boot-hook.backup" || die "could not back up the existing boot hook."
      chmod 600 "$STATE_DIR/boot-hook.backup" || true
    fi
  fi
  mkdir -p "$STATE_DIR" || die "could not create kiosk state: $STATE_DIR"
  tmp="$HOOK.tmp.$$"
  {
    printf '#!/data/data/com.termux/files/usr/bin/sh\n'
    printf '# %s\n' "$HOOK_MARKER"
    printf 'exec sh "%s/scripts/termux_kiosk.sh" boot >> "%s/boot.log" 2>&1\n' "$ROOT" "$STATE_DIR"
  } > "$tmp" || die "could not write the boot hook."
  chmod 700 "$tmp" || true
  mv "$tmp" "$HOOK" || die "could not install the boot hook: $HOOK"
  chmod 700 "$HOOK" || true
}

install_paths() {
  mkdir -p "$STATE_DIR" || die "could not create kiosk state: $STATE_DIR"
  chmod 700 "$STATE_DIR" 2>/dev/null || true
  write_hook "${1:-0}"
  {
    printf 'hook=%s\n' "$HOOK"
    printf 'marker=%s\n' "$HOOK_MARKER"
    printf 'root=%s\n' "$ROOT"
  } > "$STATE_DIR/installed"
  chmod 600 "$STATE_DIR/installed" || true
  if [ -f "$STATE_DIR/installed" ]; then
    return 0
  fi
  return 1
}

require_pin_or_gesture() {
  if [ -z "${OFFGRID_KIOSK_PIN:-}" ] && [ -z "${OFFGRID_KIOSK_GESTURE:-}" ]; then
    die "set OFFGRID_KIOSK_PIN to a 4-8 digit owner PIN, or OFFGRID_KIOSK_GESTURE to a gesture, then run install again."
  fi
}

# POSIX sh has no local arrays; parse the few install flags in a simple loop.
install_command() {
  url_arg=""
  component=""
  force=0
  extras=""
  confirm_flags=""
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --url)
        [ "$#" -ge 2 ] || die "--url needs a value"
        url_arg="$2"
        shift 2
        ;;
      --device-owner-component)
        [ "$#" -ge 2 ] || die "--device-owner-component needs a value"
        component="$2"
        shift 2
        ;;
      --allow-extra)
        [ "$#" -ge 2 ] || die "--allow-extra needs a value"
        extras="$extras$2
"
        shift 2
        ;;
          --confirm-lock-task|--confirm-home-launcher|--confirm-escape-paths)
        extras="$extras"
        confirm_flags="${confirm_flags:-} $1"
        shift
        ;;
      --force)
        force=1
        shift
        ;;
      *)
        die "unknown install option: $1"
        ;;
    esac
  done
  require_pin_or_gesture
  set -- setup-phone
  if [ -n "$url_arg" ]; then
    set -- "$@" --url "$url_arg"
  fi
  if [ -n "$component" ]; then
    set -- "$@" --device-owner-component "$component"
  fi
  if [ -n "$extras" ]; then
    old_ifs=$IFS
    IFS='
'
    for extra in $extras; do
      [ -n "$extra" ] || continue
      set -- "$@" --allow-extra "$extra"
    done
    IFS=$old_ifs
  fi
  if [ -n "$confirm_flags" ]; then
    old_ifs=$IFS
    IFS=' '
    for flag in $confirm_flags; do
      [ -n "$flag" ] || continue
      set -- "$@" "$flag"
    done
    IFS=$old_ifs
  fi
  if ! run_kiosk "$@"; then
    return 1
  fi
  if ! run_kiosk exit-set --pin-env OFFGRID_KIOSK_PIN --gesture-env OFFGRID_KIOSK_GESTURE; then
    return 1
  fi
  mkdir -p "$STATE_DIR" || die "could not create kiosk state: $STATE_DIR"
  run_kiosk allowlist > "$STATE_DIR/allowlist.txt" || die "could not write the allowlist record."
  chmod 600 "$STATE_DIR/allowlist.txt" 2>/dev/null || true
  install_paths "$force" || die "could not record the boot hook."
  say "OffGrid kiosk installed."
  say "Boot hook: $HOOK"
  say "Allowlist: $STATE_DIR/allowlist.txt"
  say "Next: sh scripts/termux_kiosk.sh lock-setup"
  say "Then reboot, or run: sh scripts/termux_kiosk.sh boot"
  return 0
}

stop_pid_file() {
  file="$1"
  pattern="${2:-}"
  [ -f "$file" ] || return 0
  pid=""
  read -r pid _ < "$file" 2>/dev/null || pid=""
  case "$pid" in
    ''|*[!0-9]*)
      rm -f "$file"
      return 0
      ;;
  esac
  if [ -n "$pattern" ] && [ -r "/proc/$pid/cmdline" ]; then
    if ! tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -q "$pattern"; then
      rm -f "$file"
      return 0
    fi
  fi
  if kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    waited=0
    while kill -0 "$pid" 2>/dev/null && [ "$waited" -lt 5 ]; do
      sleep 1
      waited=$((waited + 1))
    done
    kill -9 "$pid" 2>/dev/null || true
  fi
  rm -f "$file"
  return 0
}

stop_supervisor() {
  # Stop the boot supervisor first so it cannot restart the child, then the child.
  stop_pid_file "$SUPERVISOR_PID_FILE" "termux_kiosk.sh"
  stop_pid_file "$PID_FILE" ""
  rm -f "$STATE_DIR/battery-pause"
  return 0
}

child_pid=""
stop_child() {
  if [ -n "$child_pid" ] && kill -0 "$child_pid" 2>/dev/null; then
    kill "$child_pid" 2>/dev/null || true
    waited=0
    while kill -0 "$child_pid" 2>/dev/null && [ "$waited" -lt 5 ]; do
      sleep 1
      waited=$((waited + 1))
    done
    kill -9 "$child_pid" 2>/dev/null || true
  fi
  child_pid=""
}

cleanup_boot() {
  stop_child
  rm -f "$PID_FILE"
  if [ -f "$SUPERVISOR_PID_FILE" ]; then
    sup_pid=""
    read -r sup_pid _ < "$SUPERVISOR_PID_FILE" 2>/dev/null || sup_pid=""
    [ "${sup_pid:-}" = "$$" ] && rm -f "$SUPERVISOR_PID_FILE"
  fi
  rm -f "$EXIT_MARKER"
  if [ -f "$HUB_STATE/wakelock" ]; then
    rm -f "$HUB_STATE/wakelock"
  fi
  if command -v termux-wake-unlock >/dev/null 2>&1; then
    termux-wake-unlock 2>/dev/null || true
  fi
  exit 0
}

start_command() {
  read_url
  if ! command -v python3 >/dev/null 2>&1; then
    say "Python is missing; cannot start Command Center."
    return 1
  fi
  if [ -n "${OFFGRID_KIOSK_START_CMD:-}" ]; then
    sh -c "$OFFGRID_KIOSK_START_CMD" >>"$LOG" 2>&1 &
  else
    port=$(url_port "$URL")
    sh "$ROOT/OffGrid.sh" command --host 127.0.0.1 --port "$port" --no-open >>"$LOG" 2>&1 &
  fi
  child_pid=$!
  printf '%s\n' "$child_pid" > "$PID_FILE" 2>/dev/null || true
  chmod 600 "$PID_FILE" 2>/dev/null || true
  return 0
}

battery_pause_active() {
  if ! command -v python3 >/dev/null 2>&1 || [ ! -f "$ROOT/scripts/termux_battery.py" ]; then
    return 1
  fi
  paused=0
  [ -f "$STATE_DIR/battery-pause" ] && paused=1
  python3 "$ROOT/scripts/termux_battery.py" check "$paused" \
    "${OFFGRID_HUB_BATTERY_GUARD:-1}" \
    "${OFFGRID_HUB_BATTERY_MIN:-20}" \
    "${OFFGRID_HUB_BATTERY_RESUME:-30}" \
    "${OFFGRID_HUB_BATTERY_MAX:-80}" \
    "${OFFGRID_HUB_MAX_TEMP_C:-45}" \
    "${OFFGRID_HUB_RESUME_TEMP_C:-38}" \
    "${OFFGRID_HUB_BATTERY_INTERVAL:-60}" >/dev/null 2>&1
  code=$?
  if [ "$code" -eq 10 ]; then
    mkdir -p "$STATE_DIR" 2>/dev/null || true
    printf '%s\n' "battery or temperature guard" > "$STATE_DIR/battery-pause" 2>/dev/null || true
    return 0
  fi
  if [ "$code" -eq 0 ] && [ "$paused" = "1" ]; then
    rm -f "$STATE_DIR/battery-pause"
  fi
  return 1
}

wait_while_paused() {
  mkdir -p "$STATE_DIR" 2>/dev/null || true
  printf '%s\n' "battery or temperature guard" > "$STATE_DIR/battery-pause" 2>/dev/null || true
  say "Battery guard paused the Command Center. Waiting for a safe charge and temperature."
  sleep_for="${OFFGRID_HUB_BATTERY_INTERVAL:-60}"
  case "$sleep_for" in ''|*[!0-9]*) sleep_for=60 ;; esac
  [ "$sleep_for" -lt 1 ] && sleep_for=1
  while battery_pause_active; do
    sleep "$sleep_for"
  done
  rm -f "$STATE_DIR/battery-pause"
  say "Battery guard clear. Starting Command Center again."
}

boot_loop() {
  termux_guard
  read_url
  mkdir -p "$STATE_DIR" || die "could not create kiosk state: $STATE_DIR"
  chmod 700 "$STATE_DIR" 2>/dev/null || true
  printf '%s\n' "$$" > "$SUPERVISOR_PID_FILE" 2>/dev/null || true
  chmod 600 "$SUPERVISOR_PID_FILE" 2>/dev/null || true
  rm -f "$EXIT_MARKER"
  trap cleanup_boot TERM INT HUP
  if command -v termux-wake-lock >/dev/null 2>&1; then
    termux-wake-lock 2>/dev/null || true
  fi
  started_health=""
  while :; do
    if battery_pause_active; then
      wait_while_paused
    fi
    start_seconds=$(date +%s 2>/dev/null || echo 0)
    start_command || { sleep 5; continue; }
    started_health=0
    waited=0
    timeout="${OFFGRID_KIOSK_START_TIMEOUT:-90}"
    case "$timeout" in ''|*[!0-9]*) timeout=90 ;; esac
    while [ "$waited" -lt "$timeout" ]; do
      if [ -f "$EXIT_MARKER" ]; then
        say "Owner exited kiosk mode."
        stop_child
        cleanup_boot
      fi
      if ! kill -0 "$child_pid" 2>/dev/null; then
        break
      fi
      if health "$URL"; then
        started_health=1
        break
      fi
      sleep 1
      waited=$((waited + 1))
    done
    if [ "$started_health" = "1" ]; then
      finished=$(date +%s 2>/dev/null || echo 0)
      elapsed=$((finished - start_seconds))
      [ "$elapsed" -lt 0 ] && elapsed=0
      uptime_file="${OFFGRID_KIOSK_UPTIME_FILE:-/proc/uptime}"
      if [ -r "$uptime_file" ]; then
        uptime_now=$(cut -d' ' -f1 "$uptime_file" 2>/dev/null | cut -d. -f1)
        case "$uptime_now" in
          ''|*[!0-9]*) ;;
          *)
            if [ "$uptime_now" -gt "$elapsed" ]; then
              elapsed="$uptime_now"
            fi
            ;;
        esac
      fi
      boot_id=""
      if [ -r /proc/sys/kernel/random/boot_id ]; then
        boot_id=$(cat /proc/sys/kernel/random/boot_id 2>/dev/null || true)
      fi
      run_kiosk boot-timing --elapsed-seconds "$elapsed" --boot-id "$boot_id" >/dev/null 2>&1 || true
      open_url || say "Could not open the Command Center page automatically."
    else
      say "Command Center did not answer during startup; restarting."
    fi
    # Supervise the running child for a crash or a hang.
    hang_seconds="${OFFGRID_KIOSK_HANG_TIMEOUT:-30}"
    case "$hang_seconds" in ''|*[!0-9]*) hang_seconds=30 ;; esac
    fail_started=""
    while kill -0 "$child_pid" 2>/dev/null; do
      sleep 5
      if [ -f "$EXIT_MARKER" ]; then
        say "Owner exited kiosk mode."
        stop_child
        cleanup_boot
      fi
      if battery_pause_active; then
        say "Battery guard paused the Command Center while it was running."
        stop_child
        wait_while_paused
        break
      fi
      if health "$URL"; then
        fail_started=""
      else
        now=$(date +%s 2>/dev/null || echo 0)
        if [ -z "$fail_started" ]; then
          fail_started="$now"
        elif [ $((now - fail_started)) -ge "$hang_seconds" ]; then
          say "Command Center did not answer health checks; restarting it."
          stop_child
          break
        fi
      fi
    done
    if [ -n "$child_pid" ]; then
      wait "$child_pid" 2>/dev/null || true
      child_pid=""
      say "Command Center exited; restarting in 5 seconds."
      sleep 5
    fi
  done
}

show_lock_setup() {
  read_url
  component=$(config_value phone.device_owner_component)
  say "Android kiosk lock-task setup"
  say "  Command Center URL: $URL"
  say "  Allowlist: $STATE_DIR/allowlist.txt (OffGrid, Meshtastic, MeshCore, ATAK)"
  say "1. Install Termux:Boot and open it once. Keep Termux battery use set to Unrestricted."
  say "2. Set OffGrid as the home app: Android Settings > Apps > Default apps > Home app."
  say "3. If this phone has a device-owner admin app, set it and allow OffGrid,"
  say "   Meshtastic, MeshCore and ATAK in Lock task mode. Keep Settings, launchers,"
  say "   system UI, the notification shade and the store out of the allowlist."
  if [ -n "$component" ]; then
    say "   Device-owner component saved: $component"
    say "   Suggested command from a computer with USB debugging:"
    say "     adb shell dpm set-device-owner $component"
  else
    say "   No device-owner component is saved. Without one, enable Android screen pinning:"
    say "   Settings > Security > Screen pinning, then pin the OffGrid browser page."
  fi
  say "4. Reboot. OffGrid should open the Command Center full screen."
  say "5. After those steps, record them: sh scripts/termux_kiosk.sh confirm-lockdown"
  say "   OffGrid cannot verify Android lock task from Termux; confirm-lockdown records your check."
  say "6. Exit only with the owner PIN or gesture, then remove the lock-task admin"
  say "   in Settings or with: adb shell dpm remove-active-admin COMPONENT"
  say "7. To undo the OffGrid boot hook: sh scripts/termux_kiosk.sh uninstall"
}

do_uninstall() {
  stop_supervisor
  removed=0
  if [ -f "$HOOK" ] && [ ! -L "$HOOK" ] && grep -q "$HOOK_MARKER" "$HOOK" 2>/dev/null; then
    rm -f "$HOOK"
    removed=1
  fi
  if [ -f "$STATE_DIR/boot-hook.backup" ] && [ ! -L "$STATE_DIR/boot-hook.backup" ]; then
    mkdir -p "$HOME/.termux/boot" 2>/dev/null || true
    cp "$STATE_DIR/boot-hook.backup" "$HOOK" 2>/dev/null || true
    chmod 700 "$HOOK" 2>/dev/null || true
    rm -f "$STATE_DIR/boot-hook.backup"
  fi
  rm -f "$STATE_DIR/installed" "$STATE_DIR/battery-pause" "$EXIT_MARKER"
  run_kiosk phone-disable >/dev/null 2>&1 || true
  printf 'uninstalled=%s\n' "$(date +%s 2>/dev/null || echo 0)" > "$STATE_DIR/uninstalled" 2>/dev/null || true
  chmod 600 "$STATE_DIR/uninstalled" 2>/dev/null || true
  say "OffGrid kiosk mode is off."
  if [ "$removed" = "1" ]; then
    say "Removed the OffGrid boot hook: $HOOK"
  else
    say "No OffGrid boot hook was present."
  fi
  say "Chats, models, keys and backups were kept."
  say "Set the normal home app again in Android Settings > Home app."
  say "If you set a device-owner admin, remove it in Settings or with adb shell dpm remove-active-admin COMPONENT."
}

case "${1:-}" in
  --help|-h)
    usage
    exit 0
    ;;
  '')
    usage >&2
    exit 2
    ;;
  install)
    shift
    termux_guard
    [ -n "${HOME:-}" ] || die "HOME is not set; start this in Termux."
    install_command "$@"
    exit $?
    ;;
  boot)
    boot_loop
    ;;
  open)
    termux_guard
    read_url
    mkdir -p "$STATE_DIR" 2>/dev/null || true
    open_url
    exit $?
    ;;
  status)
    shift
    termux_guard
    run_kiosk status "$@"
    exit $?
    ;;
  guide)
    shift
    termux_guard
    run_kiosk guide "$@"
    exit $?
    ;;
  allowlist)
    shift
    termux_guard
    run_kiosk allowlist "$@"
    exit $?
    ;;
  exit)
    shift
    termux_guard
    [ "$#" -eq 0 ] || die "exit takes no arguments; set OFFGRID_KIOSK_PIN or OFFGRID_KIOSK_GESTURE."
    if run_kiosk exit; then
      stop_supervisor
      say "Kiosk mode exited. The owner can restart it with: sh scripts/termux_kiosk.sh boot"
      exit 0
    fi
    exit 1
    ;;
  lock-setup)
    shift
    [ "$#" -eq 0 ] || die "lock-setup takes no arguments."
    termux_guard
    show_lock_setup
    exit 0
    ;;
  confirm-lockdown)
    shift
    [ "$#" -eq 0 ] || die "confirm-lockdown takes no arguments."
    termux_guard
    run_kiosk confirm-lockdown
    exit $?
    ;;
  uninstall)
    shift
    [ "$#" -eq 0 ] || die "uninstall takes no arguments."
    termux_guard
    [ -n "${HOME:-}" ] || die "HOME is not set; start this in Termux."
    do_uninstall
    exit 0
    ;;
  *)
    printf 'OffGrid kiosk: unknown command: %s (try --help)\n' "$1" >&2
    exit 2
    ;;
esac
