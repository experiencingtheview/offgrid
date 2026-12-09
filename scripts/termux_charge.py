#!/usr/bin/env python3
"""Limit charging with a switched charger, relay or writable phone control.

An unrooted Android app cannot stop the phone's own charger.  This helper does
the next best thing: at a high battery level it runs a trusted command that
turns the charger off, and at a lower level it runs the command that turns it
back on.  The command can drive a smart socket, a USB relay, a root-only sysfs
file, or any other switch that accepts a command.

The helper also works as a small library, so the hub and its tests share the
same hysteresis and state-file rules.

Commands:
    termux_charge.py run --stop 80 --resume 75 --off CMD --on CMD ...
    termux_charge.py restore --on CMD --state FILE --log FILE
    termux_charge.py status --state FILE
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence, Tuple

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_CONFIG = 2
EXIT_UNAVAILABLE = 3
DEFAULT_TIMEOUT = 15.0


class ChargeError(ValueError):
    """The charge settings or state file cannot be used safely."""


@dataclass(frozen=True)
class ChargeConfig:
    stop: int
    resume: int
    off_command: str
    on_command: str
    state_path: Path
    log_path: Path
    timeout: float = DEFAULT_TIMEOUT

    def validate(self) -> "ChargeConfig":
        if not 0 <= self.stop <= 100:
            raise ChargeError("charge stop level must be between 0 and 100.")
        if self.stop and not 1 <= self.resume < self.stop:
            raise ChargeError(
                "charge resume level must be at least 1 and below the stop level."
            )
        if not self.off_command.strip() or not self.on_command.strip():
            raise ChargeError("both charge switch commands are required.")
        if self.timeout <= 0 or self.timeout > 120:
            raise ChargeError("charge command timeout must be between 0 and 120 seconds.")
        return self


@dataclass(frozen=True)
class ChargeState:
    state: str = "on"
    battery: Optional[int] = None
    at: float = 0.0


@dataclass(frozen=True)
class ChargeResult:
    state: str
    message: str
    changed: bool = False
    failed: bool = False


def _read_state(path: Path) -> ChargeState:
    """Read the saved switch state.  A missing or damaged file means ``on``."""
    try:
        if path.is_symlink() or not path.is_file():
            return ChargeState()
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return ChargeState()
    if not isinstance(data, dict):
        return ChargeState()
    state = str(data.get("state") or "").lower()
    if state not in ("on", "off"):
        return ChargeState()
    battery = data.get("battery")
    try:
        battery_value = int(battery) if battery is not None else None
    except (TypeError, ValueError):
        battery_value = None
    at = data.get("at")
    try:
        at_value = float(at) if at is not None else 0.0
    except (TypeError, ValueError):
        at_value = 0.0
    return ChargeState(state=state, battery=battery_value, at=at_value)


def _write_private_json(path: Path, payload: dict) -> None:
    """Write JSON atomically with private permissions."""
    if path.is_symlink():
        raise ChargeError("charge state or config file is a symlink; refusing to write it.")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(payload, sort_keys=True) + "\n"
        temporary = path.with_name(path.name + ".tmp." + str(os.getpid()))
        descriptor = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(text)
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
        os.replace(temporary, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except OSError as exc:
        raise ChargeError("could not save a private charge file.") from exc


def _write_state(path: Path, state: str, battery: Optional[int]) -> None:
    _write_private_json(
        path,
        {"state": state, "battery": battery, "at": time.time()},
    )


def save_config(path: Path, config: ChargeConfig) -> None:
    """Persist switch commands and thresholds for later status and stop calls."""
    config.validate()
    _write_private_json(
        path,
        {
            "stop": config.stop,
            "resume": config.resume,
            "off": config.off_command,
            "on": config.on_command,
            "timeout": config.timeout,
        },
    )


def load_config(
    path: Path,
    state_path: Path,
    log_path: Path,
) -> Optional[ChargeConfig]:
    """Load private switch config without printing command text."""
    try:
        if path.is_symlink() or not path.is_file():
            return None
        if os.name == "posix" and path.stat().st_mode & 0o077:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        config = ChargeConfig(
            stop=int(data.get("stop")),
            resume=int(data.get("resume")),
            off_command=str(data.get("off") or ""),
            on_command=str(data.get("on") or ""),
            state_path=state_path,
            log_path=log_path,
            timeout=float(data.get("timeout", DEFAULT_TIMEOUT)),
        )
        return config.validate()
    except (ChargeError, TypeError, ValueError):
        return None


def _log(path: Path, message: str) -> None:
    """Append a short message to the private switch log.  Logging is optional."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(
            path,
            os.O_WRONLY | os.O_CREAT | os.O_APPEND,
            0o600,
        )
        with os.fdopen(descriptor, "a", encoding="utf-8") as handle:
            handle.write(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            handle.write(" ")
            handle.write(message.replace("\r", " ").replace("\n", " ")[:300])
            handle.write("\n")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except OSError:
        pass


def _run_command(
    command: str,
    label: str,
    config: ChargeConfig,
) -> Tuple[bool, str]:
    """Run one trusted command.  Never include the command text in a message."""
    try:
        result = subprocess.run(
            command,
            shell=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=config.timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        _log(config.log_path, f"{label} timed out after {config.timeout:g}s")
        return False, f"{label} command timed out"
    except (OSError, subprocess.SubprocessError):
        _log(config.log_path, f"{label} command could not start")
        return False, f"{label} command could not start"
    if result.returncode != 0:
        _log(config.log_path, f"{label} command failed with exit {result.returncode}")
        return False, f"{label} command failed (exit {result.returncode})"
    _log(config.log_path, f"{label} command succeeded")
    return True, ""


def _switch(
    config: ChargeConfig,
    action: str,
    battery: Optional[int],
) -> ChargeResult:
    command = config.off_command if action == "off" else config.on_command
    okay, error = _run_command(command, action, config)
    if not okay:
        return ChargeResult("failed", error, failed=True)
    try:
        _write_state(config.state_path, "off" if action == "off" else "on", battery)
    except ChargeError as exc:
        _log(config.log_path, f"{action} state could not be saved")
        if action == "off":
            # Do not leave charger power off without a state record.  Try to
            # turn it back on; if that fails the shell still reports the error.
            _run_command(config.on_command, "on", config)
        return ChargeResult("failed", str(exc), failed=True)
    if action == "off":
        percentage = f" at {battery}%" if battery is not None else ""
        return ChargeResult(
            "off",
            f"charger switched off{percentage}; resumes at {config.resume}%",
            changed=True,
        )
    return ChargeResult(
        "on",
        f"charger switched on at {battery}%; stops again at {config.stop}%",
        changed=True,
    )


def _is_charging(status: str, plugged: str) -> bool:
    status = (status or "").strip().upper()
    if status in ("CHARGING", "FULL"):
        return True
    plugged = (plugged or "").strip().upper()
    return plugged not in ("", "UNKNOWN", "UNPLUGGED", "NONE", "FALSE", "DISCHARGING")


def apply(
    config: ChargeConfig,
    percent: Optional[int],
    status: str = "",
    plugged: str = "",
) -> ChargeResult:
    """Apply the charge hysteresis once and return the resulting switch state."""
    config.validate()
    if config.stop == 0:
        return ChargeResult("on", "charge switch is disabled")
    if percent is None:
        return ChargeResult(
            "unavailable",
            "no battery reading; leaving the charger alone",
            failed=True,
        )
    if not 0 <= percent <= 100:
        return ChargeResult(
            "unavailable",
            "battery percentage is invalid; leaving the charger alone",
            failed=True,
        )

    state = _read_state(config.state_path)
    charging = _is_charging(status, plugged)

    if state.state == "off":
        if percent <= config.resume:
            return _switch(config, "on", percent)
        if status.strip().upper() in ("CHARGING", "FULL") and percent >= config.stop:
            return ChargeResult(
                "off-unconfirmed",
                f"switch is off, but Android still reports "
                f"{status.strip().upper()} at {percent}%",
            )
        return ChargeResult(
            "off",
            f"charger is off at {percent}%; resumes at {config.resume}%",
        )

    if charging and percent >= config.stop:
        return _switch(config, "off", percent)
    return ChargeResult(
        "on",
        f"battery is {percent}%; charging stops at {config.stop}%",
    )


def restore(config: ChargeConfig) -> ChargeResult:
    """Restore charger power after the hub stops."""
    config.validate()
    state = _read_state(config.state_path)
    if state.state != "off":
        return ChargeResult("on", "charger was already on")
    return _switch(config, "on", state.battery)


def status(path: Path) -> ChargeState:
    """Read the saved switch state without running a command."""
    return _read_state(path)


def _read_battery_from_termux() -> Tuple[Optional[int], str, str]:
    try:
        from termux_battery import read_battery
    except (ImportError, OSError):
        return None, "", ""
    reading = read_battery()
    if reading is None:
        return None, "", ""
    return reading.percentage, reading.status, reading.plugged


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run")
    run.add_argument("--stop", type=int)
    run.add_argument("--resume", type=int)
    run.add_argument("--off", default="")
    run.add_argument("--on", default="")
    run.add_argument("--config", default="")
    run.add_argument("--state", required=True)
    run.add_argument("--log", required=True)
    run.add_argument("--percent", type=int)
    run.add_argument("--status", default="")
    run.add_argument("--plugged", default="")
    run.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)

    restore = commands.add_parser("restore")
    restore.add_argument("--on", default="")
    restore.add_argument("--config", default="")
    restore.add_argument("--state", required=True)
    restore.add_argument("--log", required=True)
    restore.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)

    save = commands.add_parser("save-config")
    save.add_argument("--stop", type=int, required=True)
    save.add_argument("--resume", type=int, required=True)
    save.add_argument("--config", required=True)
    save.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)

    load = commands.add_parser("load-config")
    load.add_argument("--config", required=True)

    status_parser = commands.add_parser("status")
    status_parser.add_argument("--state", required=True)
    return parser


def _config_from_args(args: argparse.Namespace) -> ChargeConfig:
    if getattr(args, "config", ""):
        config = load_config(Path(args.config), Path(args.state), Path(args.log))
        if config is None:
            raise ChargeError("charge config is missing or invalid")
        return config
    if args.command == "restore":
        off_command = "true"
        stop = 80
        resume = 75
    else:
        off_command = args.off or os.environ.get("OFFGRID_HUB_CHARGE_OFF", "")
        stop = args.stop if args.stop is not None else 0
        resume = args.resume if args.resume is not None else 75
    on_command = args.on or os.environ.get("OFFGRID_HUB_CHARGE_ON", "")
    return ChargeConfig(
        stop=stop,
        resume=resume,
        off_command=off_command,
        on_command=on_command,
        state_path=Path(args.state),
        log_path=Path(args.log),
        timeout=args.timeout,
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parser().parse_args(list(argv) if argv is not None else None)
    if args.command == "status":
        state = status(Path(args.state))
        print(f"{state.state}|{state.battery if state.battery is not None else ''}|{state.at:.0f}")
        return EXIT_OK

    if args.command == "load-config":
        config = load_config(Path(args.config), Path("-"), Path("-"))
        if config is None:
            print("none")
            return EXIT_CONFIG
        enabled = 1 if config.stop else 0
        print(f"configured|{config.stop}|{config.resume}|{enabled}")
        return EXIT_OK

    try:
        if args.command == "save-config":
            off_command = os.environ.get("OFFGRID_HUB_CHARGE_OFF", "")
            on_command = os.environ.get("OFFGRID_HUB_CHARGE_ON", "")
            config = ChargeConfig(
                stop=args.stop,
                resume=args.resume,
                off_command=off_command,
                on_command=on_command,
                state_path=Path("-"),
                log_path=Path("-"),
                timeout=args.timeout,
            )
            save_config(Path(args.config), config)
            print(f"saved|{args.stop}|{args.resume}")
            return EXIT_OK

        config = _config_from_args(args)
        if args.command == "restore":
            result = restore(config)
        else:
            percent = args.percent
            battery_status = args.status
            plugged = args.plugged
            if percent is None:
                percent, detected_status, detected_plugged = _read_battery_from_termux()
                battery_status = battery_status or detected_status
                plugged = plugged or detected_plugged
            result = apply(config, percent, battery_status, plugged)
    except ChargeError as exc:
        print(f"config|{exc}", file=sys.stderr)
        return EXIT_CONFIG

    print(f"{result.state}|{result.message}")
    if result.failed:
        return EXIT_UNAVAILABLE
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())


