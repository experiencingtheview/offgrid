"""CLI for boot-into-OffGrid kiosk mode (phone and home hub tiers)."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import kiosk_mode as kiosk
from .kiosk_mode import KioskError


def _emit(args: Any, payload: Dict[str, Any], lines: List[str]) -> None:
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        for line in lines:
            print(line)


def _fail(exc: Exception, as_json: bool, code: int = 2) -> int:
    if as_json:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
    else:
        print(f"OffGrid kiosk: {exc}", file=sys.stderr)
    return code


def _workspace(args: Any) -> Path:
    return Path(getattr(args, "workspace", ".") or ".").expanduser()


def _add_local(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--workspace", default=".", help="workspace or home folder for kiosk state")
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")


def _secret(env_name: str, label: str, *, secret: bool = True) -> Optional[str]:
    value = os.environ.get(env_name)
    if value:
        return value
    if sys.stdin is not None and sys.stdin.isatty():
        try:
            if secret:
                entered = getpass.getpass(f"{label}: ")
            else:
                entered = input(f"{label}: ")
        except (EOFError, KeyboardInterrupt):
            return None
        return entered.strip() or None
    return None


def add_parsers(subparsers: Any, add_common: Any = None) -> None:
    kiosk_parser = subparsers.add_parser(
        "kiosk",
        help="boot-into-OffGrid kiosk mode for phones and home hubs",
    )
    commands = kiosk_parser.add_subparsers(dest="kiosk_command", required=True)

    phone_setup = commands.add_parser("setup-phone", help="save phone kiosk mode and the companion allowlist")
    phone_setup.add_argument("--url", default=kiosk.DEFAULT_PHONE_URL, help="loopback Command Center URL")
    phone_setup.add_argument("--allow-extra", action="append", default=[], metavar="NAME", help="extra allowlisted app")
    phone_setup.add_argument("--device-owner-component", default="", help="optional device-owner admin component")
    phone_setup.add_argument("--confirm-lock-task", action="store_true", help="owner confirms Android lock task is configured")
    phone_setup.add_argument("--confirm-home-launcher", action="store_true", help="owner confirms OffGrid is the home app")
    phone_setup.add_argument("--confirm-escape-paths", action="store_true", help="owner confirms recents, shade, settings and browser are blocked")
    _add_local(phone_setup)

    phone_disable = commands.add_parser("phone-disable", help="turn off phone kiosk mode without deleting state")
    _add_local(phone_disable)

    confirm = commands.add_parser(
        "confirm-lockdown",
        help="record that the owner completed the Android lock-task and home-app steps",
    )
    _add_local(confirm)

    allowlist = commands.add_parser("allowlist", help="show or add to the phone kiosk allowlist")
    allowlist.add_argument("--add", action="append", default=[], metavar="NAME", help="add one allowed app")
    _add_local(allowlist)

    status = commands.add_parser("status", help="show phone kiosk, home hub, thermal and boot status")
    _add_local(status)

    exit_set = commands.add_parser("exit-set", help="set the owner PIN and/or gesture for kiosk exit")
    exit_set.add_argument("--pin-env", default="OFFGRID_KIOSK_PIN", help="environment variable holding the PIN")
    exit_set.add_argument("--gesture-env", default="OFFGRID_KIOSK_GESTURE", help="environment variable holding the gesture")
    _add_local(exit_set)

    exit_cmd = commands.add_parser("exit", help="exit kiosk mode with the owner PIN or gesture")
    exit_cmd.add_argument("--pin-env", default="OFFGRID_KIOSK_PIN", help="environment variable holding the PIN")
    exit_cmd.add_argument("--gesture-env", default="OFFGRID_KIOSK_GESTURE", help="environment variable holding the gesture")
    _add_local(exit_cmd)

    guard = commands.add_parser("guard", help="check charge-limit and thermal guardrails for 24/7 charging")
    guard.add_argument("--charge", required=True, type=float, help="battery charge percent")
    guard.add_argument("--temp", required=True, type=float, help="battery temperature in C")
    guard.add_argument("--charging", dest="charging", action="store_true", default=True, help="phone is charging (default)")
    guard.add_argument("--on-battery", dest="charging", action="store_false", help="phone is on battery")
    guard.add_argument("--charge-limit", type=float, default=80, help="charge limit percent (default 80)")
    guard.add_argument("--throttle-temp", type=float, default=40, help="throttle temperature C (default 40)")
    guard.add_argument("--pause-temp", type=float, default=45, help="pause temperature C (default 45)")
    guard.add_argument("--resume-temp", type=float, default=38, help="resume temperature C (default 38)")
    _add_local(guard)

    thermal = commands.add_parser("thermal-report", help="show the saved thermal guardrail report")
    _add_local(thermal)

    guide = commands.add_parser("guide", help="guided first-boot kiosk setup")
    guide.add_argument("--experience", default="beginner", help="beginner, some or experienced")
    guide.add_argument("--from", dest="start_step", default="", help="skip ahead to a step id")
    guide.add_argument("--done", action="append", default=[], metavar="STEP", help="mark a step complete")
    _add_local(guide)

    timing = commands.add_parser("boot-timing", help="record or show cold-boot to Command Center timing")
    timing.add_argument("--elapsed-seconds", type=float, default=None, help="record an observed cold-boot elapsed time")
    timing.add_argument("--target-seconds", type=float, default=kiosk.DEFAULT_TARGET_SECONDS, help="target boot seconds")
    timing.add_argument("--started-at", type=float, default=None, help="epoch seconds at boot start")
    timing.add_argument("--ready-at", type=float, default=None, help="epoch seconds when Command Center was healthy")
    timing.add_argument("--boot-id", default="", help="boot id for the timing record")
    _add_local(timing)

    home_setup = commands.add_parser("setup-home", help="save home hub Command Center settings")
    home_setup.add_argument("--url", default="", help="loopback Command Center URL")
    home_setup.add_argument("--port", type=int, default=8098, help="Command Center port (default 8098)")
    home_setup.add_argument("--no-display", action="store_true", help="do not open a full-screen browser on boot")
    home_setup.add_argument("--browser", default="", help="browser executable for the kiosk display")
    home_setup.add_argument("--no-autostart", action="store_true", help="write service files but do not claim autostart")
    _add_local(home_setup)

    home_install = commands.add_parser("home-install", help="write or install the autostart home hub service")
    home_install.add_argument("--apply", action="store_true", help="copy the service file and enable autostart")
    home_install.add_argument("--platform", default="", help="linux, darwin or win32 (default: this computer)")
    home_install.add_argument("--home", default="", help="home folder for service install paths (tests/recovery)")
    _add_local(home_install)

    home_run = commands.add_parser("home-run", help="run the supervised Command Center home hub service")
    home_run.add_argument("--no-open", action="store_true", help="never open a desktop browser (default; used in service files)")
    home_run.add_argument("--display", action="store_true", help="open a full-screen browser display when healthy")
    home_run.add_argument("--browser", default="", help="browser executable for the kiosk display")
    home_run.add_argument("--max-ticks", type=int, default=0, help="stop after this many checks (0 means run until stopped)")
    _add_local(home_run)

    recover = commands.add_parser("recover", help="recover the home hub after power loss and roll back bad config")
    recover.add_argument("--boot-id", default="", help="current boot id")
    _add_local(recover)

    rollback = commands.add_parser("rollback", help="restore the last-known-good home hub config")
    _add_local(rollback)

    uninstall = commands.add_parser("uninstall-plan", help="show the reversible phone kiosk uninstall steps")
    _add_local(uninstall)


def cmd_setup_phone(args: Any) -> int:
    try:
        payload = kiosk.setup_phone(
            _workspace(args),
            url=args.url,
            allow_extra=args.allow_extra,
            device_owner_component=args.device_owner_component,
            lock_task=bool(args.confirm_lock_task),
            home_launcher=bool(args.confirm_home_launcher),
            escape_paths_closed=bool(args.confirm_escape_paths),
        )
        lines = [
            payload["plain"],
            "Allowlist: " + ", ".join(payload["allowlist"]),
            "Exit: " + ("PIN set" if payload["exit_gate"]["has_pin"] else "PIN not set")
            + (", gesture set" if payload["exit_gate"]["has_gesture"] else ""),
        ]
        if payload["escape_paths"]:
            lines.append("Issues: " + "; ".join(payload["escape_paths"]))
        _emit(args, payload, lines)
        return 0
    except KioskError as exc:
        return _fail(exc, bool(getattr(args, "json", False)))


def cmd_phone_disable(args: Any) -> int:
    try:
        payload = kiosk.disable_phone_kiosk(_workspace(args))
        _emit(args, payload, ["Phone kiosk mode is off. State is kept for a later reinstall.", payload["plain"]])
        return 0
    except KioskError as exc:
        return _fail(exc, bool(getattr(args, "json", False)))


def cmd_confirm_lockdown(args: Any) -> int:
    try:
        payload = kiosk.confirm_lockdown(_workspace(args))
        lines = [payload["plain"], "Allowlist: " + ", ".join(payload["allowlist"])]
        if payload["escape_paths"]:
            lines.append("Issues: " + "; ".join(payload["escape_paths"]))
        _emit(args, payload, lines)
        return 0
    except KioskError as exc:
        return _fail(exc, bool(getattr(args, "json", False)))


def cmd_allowlist(args: Any) -> int:
    try:
        root = _workspace(args)
        state = kiosk._load_state(root)
        phone = state.get("phone") if isinstance(state.get("phone"), dict) else {}
        rows = list(phone.get("allowlist") or kiosk.default_allowlist())
        for extra in args.add:
            rows.append(kiosk._allowlist_entry(extra))
        validated = kiosk.validate_allowlist(rows)
        if args.add:
            if not phone:
                kiosk.setup_phone(root, url=kiosk.DEFAULT_PHONE_URL, allow_extra=args.add)
            else:
                phone["allowlist"] = validated
                state["phone"] = phone
                kiosk._save_state(root, state)
        payload = {
            "allowlist": [row["name"] for row in validated],
            "required_companions": list(kiosk.REQUIRED_COMPANIONS),
            "plain": "Allowlist: " + ", ".join(row["name"] for row in validated),
        }
        _emit(args, payload, [payload["plain"]])
        return 0
    except KioskError as exc:
        return _fail(exc, bool(getattr(args, "json", False)))


def cmd_status(args: Any) -> int:
    root = _workspace(args)
    phone = kiosk.phone_status(root)
    home = kiosk.home_status(root)
    timing = kiosk.boot_timing_report(root)
    thermal = kiosk.thermal_report(root)
    state = kiosk._load_state(root)
    payload = {
        "phone": phone,
        "home": home,
        "setup": state.get("setup"),
        "boot_timing": timing,
        "thermal": thermal,
        "plain": phone["plain"] + " " + home["plain"],
    }
    lines = [phone["plain"], home["plain"]]
    lines.append("Allowlist: " + (", ".join(phone["allowlist"]) if phone["allowlist"] else "(not configured)"))
    if phone["missing_companions"]:
        lines.append("Missing companion allowlist apps: " + ", ".join(phone["missing_companions"]))
    if phone["escape_paths"]:
        lines.append("Phone UI escape paths: " + "; ".join(phone["escape_paths"]))
    else:
        lines.append("Phone UI escape paths: none recorded")
    gate = phone["exit_gate"]
    lines.append(
        "Exit gate: "
        + ("configured" if gate["configured"] else "not configured")
        + (f"; locked for {gate['retry_after_seconds']} s" if gate["locked"] else "")
    )
    lines.extend(thermal["report"])
    lines.extend(timing["report"])
    _emit(args, payload, lines)
    return 0


def cmd_exit_set(args: Any) -> int:
    try:
        pin = _secret(args.pin_env, "Owner exit PIN")
        gesture = _secret(args.gesture_env, "Owner exit gesture", secret=False)
        if pin is None and gesture is None:
            raise KioskError(
                f"set {args.pin_env} to a 4-8 digit PIN or {args.gesture_env} to a gesture, or run in a terminal"
            )
        payload = kiosk.set_exit_credentials(_workspace(args), pin=pin, gesture=gesture)
        plain = "Owner exit code saved."
        if payload["has_pin"]:
            plain += " PIN is set."
        if payload["has_gesture"]:
            plain += " Gesture is set."
        _emit(args, {**payload, "plain": plain}, [plain])
        return 0
    except KioskError as exc:
        return _fail(exc, bool(getattr(args, "json", False)))


def cmd_exit(args: Any) -> int:
    try:
        pin = _secret(args.pin_env, "Owner exit PIN")
        gesture = _secret(args.gesture_env, "Owner exit gesture", secret=False)
        if pin is None and gesture is None:
            raise KioskError(
                f"set {args.pin_env} to the owner PIN or {args.gesture_env} to the gesture, or run in a terminal"
            )
        payload = kiosk.exit_kiosk(_workspace(args), pin=pin, gesture=gesture)
        if payload.get("ok"):
            payload["plain"] = "Owner code accepted. Kiosk mode can close."
            _emit(args, payload, [payload["plain"]])
            return 0
        _emit(args, payload, [payload["plain"]])
        return 1
    except KioskError as exc:
        return _fail(exc, bool(getattr(args, "json", False)))


def cmd_guard(args: Any) -> int:
    try:
        payload = kiosk.evaluate_guardrails(
            _workspace(args),
            args.charge,
            args.temp,
            charging=args.charging,
            charge_limit_pct=args.charge_limit,
            throttle_temp_c=args.throttle_temp,
            pause_temp_c=args.pause_temp,
            resume_temp_c=args.resume_temp,
        )
        _emit(args, payload, payload["report"])
        return 0
    except KioskError as exc:
        return _fail(exc, bool(getattr(args, "json", False)))


def cmd_thermal_report(args: Any) -> int:
    payload = kiosk.thermal_report(_workspace(args))
    _emit(args, payload, payload["report"])
    return 0


def cmd_guide(args: Any) -> int:
    try:
        payload = kiosk.guided_setup(
            _workspace(args),
            experience=args.experience,
            start_step=args.start_step or None,
            completed_steps=args.done,
        )
        _emit(args, payload, payload["lines"])
        return 0
    except KioskError as exc:
        return _fail(exc, bool(getattr(args, "json", False)))


def cmd_boot_timing(args: Any) -> int:
    try:
        root = _workspace(args)
        if args.elapsed_seconds is not None:
            now = time.time()
            entry = kiosk.record_boot_timing(
                root,
                now - float(args.elapsed_seconds),
                now,
                target_seconds=args.target_seconds,
                boot_id=args.boot_id,
            )
            report = kiosk.boot_timing_report(root)
            payload = {"entry": entry, **report}
            _emit(args, payload, report["report"])
            return 0
        if args.started_at is not None or args.ready_at is not None:
            if args.started_at is None or args.ready_at is None:
                raise KioskError("provide both --started-at and --ready-at, or use --elapsed-seconds")
            entry = kiosk.record_boot_timing(
                root,
                args.started_at,
                args.ready_at,
                target_seconds=args.target_seconds,
                boot_id=args.boot_id,
            )
            report = kiosk.boot_timing_report(root)
            payload = {"entry": entry, **report}
            _emit(args, payload, report["report"])
            return 0
        report = kiosk.boot_timing_report(root)
        _emit(args, report, report["report"])
        return 0
    except KioskError as exc:
        return _fail(exc, bool(getattr(args, "json", False)))


def cmd_setup_home(args: Any) -> int:
    try:
        payload = kiosk.setup_home(
            _workspace(args),
            url=args.url or None,
            port=args.port,
            display=not args.no_display,
            browser=args.browser,
            autostart=not args.no_autostart,
        )
        _emit(args, payload, [payload["plain"], "URL: " + payload["url"]])
        return 0
    except KioskError as exc:
        return _fail(exc, bool(getattr(args, "json", False)))


def cmd_home_install(args: Any) -> int:
    try:
        root = _workspace(args)
        payload = kiosk.install_home_hub(
            root,
            apply=bool(args.apply),
            platform=args.platform or None,
            home=Path(args.home).expanduser() if args.home else None,
        )
        lines = [payload["plain"]]
        lines.append("Service files: " + ", ".join(Path(item).name for item in payload["files"]))
        if not payload["applied"]:
            lines.append("Re-run with --apply to enable autostart. Target: " + payload["install_target"])
        for result in payload["command_results"]:
            argv = result.get("command") or []
            lines.append(f"  {' '.join(argv)} -> {result.get('returncode')}")
        _emit(args, payload, lines)
        return 0 if all(item.get("returncode", 0) == 0 for item in payload["command_results"]) else 1
    except KioskError as exc:
        return _fail(exc, bool(getattr(args, "json", False)))


def cmd_recover(args: Any) -> int:
    try:
        payload = kiosk.recover_after_power_loss(_workspace(args), boot_id=args.boot_id or None)
        _emit(args, payload, [payload["plain"]])
        return 0
    except KioskError as exc:
        return _fail(exc, bool(getattr(args, "json", False)))


def cmd_rollback(args: Any) -> int:
    try:
        payload = kiosk.rollback_to_last_good(_workspace(args))
        plain = "Restored the last-known-good home hub config."
        _emit(args, {**payload, "plain": plain}, [plain])
        return 0
    except KioskError as exc:
        return _fail(exc, bool(getattr(args, "json", False)))


def cmd_uninstall_plan(args: Any) -> int:
    steps = kiosk.uninstall_plan()
    payload = {"steps": steps, "plain": "Reversible kiosk uninstall steps."}
    _emit(args, payload, steps)
    return 0


def _loopback_probe(url: str) -> bool:
    checked = kiosk.validate_loopback_url(url)
    parsed = urllib.parse.urlsplit(checked)
    health = f"{parsed.scheme}://{parsed.netloc}/health"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(health, timeout=2) as response:
            return 200 <= int(response.status) < 300
    except Exception:  # noqa: BLE001 - a failed health probe is a hang signal
        return False


def _system_boot_id() -> str:
    try:
        value = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
        if value:
            return value
    except OSError:
        pass
    try:
        if sys.platform.startswith("win"):
            import ctypes

            ticks_ms = int(ctypes.windll.kernel32.GetTickCount64())
            return f"win-{int(time.time() - ticks_ms / 1000)}"
        if sys.platform == "darwin":
            import subprocess

            value = subprocess.check_output(
                ["sysctl", "-n", "kern.boottime"], text=True, encoding="utf-8", timeout=5
            ).strip()
            return "mac-" + "".join(ch for ch in value if ch.isdigit())[:20]
    except Exception:  # noqa: BLE001
        pass
    import socket

    return "host-" + socket.gethostname()


def cmd_home_run(args: Any) -> int:
    import subprocess

    root = _workspace(args)
    try:
        config = kiosk.load_home_config(root)
    except KioskError as exc:
        print(f"OffGrid home hub: {exc}", file=sys.stderr)
        return 1
    assert config is not None
    log_dir = root / kiosk.STATE_DIR / "home-hub"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "home-hub.log"
    child_box: Dict[str, Any] = {"process": None}
    display_box: Dict[str, Any] = {"process": None, "opened": False}
    config_box: Dict[str, Any] = {"config": config}
    interval = float(config["watchdog"]["probe_interval"])
    hang_timeout = float(config["watchdog"]["hang_timeout"])
    max_restarts = int(config["watchdog"]["max_restarts"])

    def start() -> None:
        handle = open(log_path, "a", encoding="utf-8")
        try:
            child_box["process"] = subprocess.Popen(
                config_box["config"]["command"],
                cwd=str(root),
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=subprocess.STDOUT,
            )
        finally:
            handle.close()
        runtime = kiosk._read_runtime(root)
        runtime["pid"] = getattr(child_box["process"], "pid", None)
        kiosk._write_runtime(root, runtime)

    def stop() -> None:
        process = child_box.get("process")
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=5)
        except Exception:  # noqa: BLE001
            process.kill()

    def alive() -> bool:
        process = child_box.get("process")
        return bool(process is not None and process.poll() is None)

    def rollback() -> None:
        kiosk.rollback_to_last_good(root)
        restored = kiosk.load_home_config(root)
        assert restored is not None
        config_box["config"] = restored

    watchdog = kiosk.HomeWatchdog(
        root,
        start=start,
        stop=stop,
        probe=lambda: _loopback_probe(config_box["config"]["url"]),
        alive=alive,
        rollback=rollback,
        boot_id=_system_boot_id(),
        target_seconds=kiosk.DEFAULT_TARGET_SECONDS,
        hang_timeout_seconds=hang_timeout,
        max_restarts=max_restarts,
        uptime_seconds=kiosk.system_uptime_seconds,
    )
    snapshot = watchdog.boot()
    print(snapshot["plain"], flush=True)
    last_plain = snapshot["plain"]
    ticks = 0
    try:
        while not args.max_ticks or ticks < args.max_ticks:
            snapshot = watchdog.tick()
            if snapshot["plain"] != last_plain:
                last_plain = snapshot["plain"]
                print(last_plain, flush=True)
            if snapshot["service"] == "running" and not display_box["opened"]:
                display_box["opened"] = True
                if args.display or config_box["config"].get("display"):
                    command = kiosk.kiosk_display_command(
                        config_box["config"]["url"],
                        args.browser or str(config_box["config"].get("browser") or ""),
                    )
                    if command:
                        try:
                            display_box["process"] = subprocess.Popen(
                                command,
                                cwd=str(root),
                                stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                            )
                        except OSError:
                            pass
            ticks += 1
            if snapshot["service"] == "failed":
                print(snapshot["plain"], flush=True)
                return 1
            if args.max_ticks and ticks >= args.max_ticks:
                break
            time.sleep(interval)
    except KeyboardInterrupt:
        print("OffGrid Command Center home hub stopped.", flush=True)
    finally:
        stop()
        display = display_box.get("process")
        if display is not None and getattr(display, "poll", lambda: None)() is None:
            try:
                display.terminate()
            except OSError:
                pass
        runtime = kiosk._read_runtime(root)
        runtime["service"] = "stopped"
        runtime["phase"] = "stopped"
        runtime["pid"] = None
        runtime["desired_running"] = False
        runtime["stopped_at"] = kiosk._iso(time.time())
        runtime["last_error"] = "OffGrid Command Center stopped cleanly."
        kiosk._write_runtime(root, runtime)
    return 0


HANDLERS = {
    "kiosk": lambda args: _dispatch(args),
}


def _dispatch(args: Any) -> int:
    action = getattr(args, "kiosk_command", "")
    handlers = {
        "setup-phone": cmd_setup_phone,
        "phone-disable": cmd_phone_disable,
        "confirm-lockdown": cmd_confirm_lockdown,
        "allowlist": cmd_allowlist,
        "status": cmd_status,
        "exit-set": cmd_exit_set,
        "exit": cmd_exit,
        "guard": cmd_guard,
        "thermal-report": cmd_thermal_report,
        "guide": cmd_guide,
        "boot-timing": cmd_boot_timing,
        "setup-home": cmd_setup_home,
        "home-install": cmd_home_install,
        "home-run": cmd_home_run,
        "recover": cmd_recover,
        "rollback": cmd_rollback,
        "uninstall-plan": cmd_uninstall_plan,
    }
    handler = handlers.get(action)
    if handler is None:
        print(f"OffGrid kiosk: unknown command: {action}", file=sys.stderr)
        return 2
    return handler(args)
