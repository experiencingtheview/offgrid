#!/usr/bin/env python3
"""Read Android battery state and apply the Termux hub's safety policy.

The shell launcher owns process supervision and wake locks.  This module owns
the parts that are easier to test in Python: reading Termux:API or power_supply
data, validating the hub's battery settings, and deciding whether Studio may
run.  It prints a pipe-separated snapshot consumed by ``termux_hub.sh``.

Commands:
    termux_battery.py validate GUARD MIN RESUME MAX MAX_TEMP RESUME_TEMP INTERVAL
    termux_battery.py check PAUSED GUARD MIN RESUME MAX MAX_TEMP RESUME_TEMP INTERVAL
    termux_battery.py probe [--paused]

``validate`` exits 2 and prints one diagnostic for an invalid policy.  ``check``
exits 0 when the hub may run, 10 when it must pause, and 12 when no policy or
reading is available; its stdout always has this shape:

    percentage|status|plugged|temperature|health|reason|notice

``probe`` is a read-only diagnostic for a real phone.  It prints the selected
source and raw value, percentage, temperature, charging state, active policy,
and guard decision.  It reads the same environment variables as the hub and
never writes state, sends notifications, or changes charging.  It exits 0 when
the guard allows or is disabled, 10 when it would pause, and 12 when the policy
is invalid or an enabled guard has no battery reading.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Mapping, Optional, Sequence, Tuple

EXIT_OK = 0
EXIT_PAUSE = 10
EXIT_UNAVAILABLE = 12
EXIT_POLICY = 2

DEFAULT_POWER_SUPPLY_PATH = "/sys/class/power_supply"
WHOLE_NUMBERS = "battery thresholds and interval must be whole numbers."
TEMPERATURE_RANGE = "battery temperatures must satisfy 0 < resume < pause <= 100 C."
DISABLED_REASON = "battery guard disabled"
BAD_POLICY_REASON = "bad battery policy"
NO_BATTERY_REASON = (
    "no readable battery; install Termux:API or keep power_supply readable"
)
# A reading above this is not a plausible battery temperature.  If a coarser
# vendor scale would put the same raw value in this range, the encoding is
# ambiguous and must not be reported as a comfortable temperature.
MAX_PLAUSIBLE_TEMPERATURE = 110.0

# Probe defaults mirror the environment defaults in scripts/termux_hub.sh.
# The probe reads the same names so it shows the policy the hub would use.
POLICY_ENV_DEFAULTS: Tuple[Tuple[str, str], ...] = (
    ("OFFGRID_HUB_BATTERY_GUARD", "1"),
    ("OFFGRID_HUB_BATTERY_MIN", "20"),
    ("OFFGRID_HUB_BATTERY_RESUME", "30"),
    ("OFFGRID_HUB_BATTERY_MAX", "80"),
    ("OFFGRID_HUB_MAX_TEMP_C", "45"),
    ("OFFGRID_HUB_RESUME_TEMP_C", "40"),
    ("OFFGRID_HUB_BATTERY_INTERVAL", "60"),
)


class PolicyError(ValueError):
    """The hub's battery settings are invalid."""


@dataclass(frozen=True)
class BatteryPolicy:
    """Validated battery settings from the hub environment."""

    guard: int
    minimum: int
    resume: int
    maximum: int
    max_temp: Optional[float]
    resume_temp: Optional[float]
    interval: int

    @property
    def enabled(self) -> bool:
        return self.guard == 1

    @classmethod
    def parse(
        cls,
        guard: str,
        minimum: str,
        resume: str,
        maximum: str,
        max_temp: str,
        resume_temp: str,
        interval: str,
    ) -> "BatteryPolicy":
        if guard not in ("0", "1"):
            raise PolicyError("OFFGRID_HUB_BATTERY_GUARD must be 0 or 1.")
        guard_value = int(guard)

        values = []
        for raw in (minimum, resume, maximum, interval):
            if (
                not raw
                or len(raw) > 9
                or any(character not in "0123456789" for character in raw)
            ):
                raise PolicyError(WHOLE_NUMBERS)
            try:
                values.append(int(raw))
            except ValueError as exc:
                # Python 3.11+ limits int() conversion length; a policy value
                # that large is invalid regardless of the interpreter.
                raise PolicyError(WHOLE_NUMBERS) from exc
        minimum_value, resume_value, maximum_value, interval_value = values

        if minimum_value < 1 or minimum_value >= 100:
            raise PolicyError(
                "OFFGRID_HUB_BATTERY_MIN must be between 1 and 99."
            )
        if resume_value <= minimum_value or resume_value > 100:
            raise PolicyError(
                "OFFGRID_HUB_BATTERY_RESUME must be greater than the minimum "
                "and at most 100."
            )
        if maximum_value != 0 and not (
            resume_value <= maximum_value <= 100
        ):
            raise PolicyError(
                "OFFGRID_HUB_BATTERY_MAX must be 0 or between the resume "
                "level and 100."
            )
        if interval_value < 1:
            raise PolicyError(
                "OFFGRID_HUB_BATTERY_INTERVAL must be at least 1 second."
            )

        high = _temperature(max_temp, "OFFGRID_HUB_MAX_TEMP_C")
        low = _temperature(resume_temp, "OFFGRID_HUB_RESUME_TEMP_C")
        if guard_value:
            if (
                high is None
                or low is None
                or not math.isfinite(high)
                or not math.isfinite(low)
                or not 0 < low < high <= 100
            ):
                raise PolicyError(TEMPERATURE_RANGE)

        return cls(
            guard=guard_value,
            minimum=minimum_value,
            resume=resume_value,
            maximum=maximum_value,
            max_temp=high,
            resume_temp=low,
            interval=interval_value,
        )


def _temperature(raw: str, name: str) -> Optional[float]:
    """Parse a temperature while preserving the launcher's old diagnostics.

    A value with an impossible character is a syntax error.  With the guard
    disabled a syntactically plausible but unparsable value is stored as None;
    the old launcher skipped the numeric comparison in that case.
    """
    if not raw or any(character not in "0123456789." for character in raw):
        raise PolicyError(f"{name} must be a number.")
    try:
        return float(raw)
    except ValueError:
        return None


@dataclass(frozen=True)
class BatteryReading:
    percentage: int
    status: str
    plugged: str
    temperature: Optional[float]
    health: str
    temperature_invalid: bool = False


@dataclass(frozen=True)
class BatterySample:
    """One raw battery reading and the source it came from."""

    source: str
    raw: str
    reading: BatteryReading


@dataclass(frozen=True)
class GuardDecision:
    safe: bool
    reason: str = ""
    notice: str = ""


def _number(value: object) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return None


def parse_termux_status(output: str) -> Optional[BatteryReading]:
    """Return a reading from ``termux-battery-status`` JSON, if valid."""
    try:
        data = json.loads(output)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    percentage = _number(data.get("percentage"))
    if percentage is None or not 0 <= percentage <= 100:
        return None
    raw_temperature = data.get("temperature")
    temperature_present = "temperature" in data
    temperature = _number(raw_temperature)
    # An absent key means this source has no temperature sensor; keep the
    # battery reading and let the low-battery guard work.  A present key that
    # is null, empty or malformed is an unusable sensor and must fail closed.
    invalid_temperature = temperature_present and (
        raw_temperature is None
        or temperature is None
        or not math.isfinite(temperature)
        or not 0 <= temperature <= 100
    )
    return BatteryReading(
        percentage=int(round(percentage)),
        status=str(data.get("status") or "UNKNOWN").upper(),
        plugged=str(data.get("plugged") or "UNKNOWN").upper(),
        temperature=None
        if temperature is None or invalid_temperature
        else round(temperature, 1),
        health=str(data.get("health") or "UNKNOWN").upper(),
        temperature_invalid=invalid_temperature,
    )


def sample_termux() -> Optional[BatterySample]:
    """Read ``termux-battery-status`` and keep its raw JSON for the probe."""
    executable = shutil.which("termux-battery-status")
    if not executable:
        return None
    try:
        result = subprocess.run(
            [executable],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None
    raw = result.stdout.strip()
    if result.returncode != 0 or not raw:
        return None
    reading = parse_termux_status(raw)
    if reading is None:
        return None
    return BatterySample(
        source="termux-battery-status",
        raw=" ".join(raw.splitlines()),
        reading=reading,
    )


def from_termux() -> Optional[BatteryReading]:
    sample = sample_termux()
    return sample.reading if sample is not None else None


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _norm_temperature(raw: object) -> Optional[float]:
    value = _number(raw)
    if value is None:
        return None
    # Android vendors report tenths, hundredths or millidegrees in ``temp``.
    # Pick the first scale that gives a plausible C value; 3200 must become
    # 32 C, not 3.2 C.  If the next coarser scale would also be a plausible
    # temperature, the raw value could be an overheat rather than the cool
    # reading we just found; refuse it instead of guessing.
    scales = (1, 10, 100, 1000, 10000)
    for index, scale in enumerate(scales):
        candidate = value / scale
        if not 0 <= candidate <= 100:
            continue
        if index:
            coarser = value / scales[index - 1]
            if 0 <= coarser <= MAX_PLAUSIBLE_TEMPERATURE:
                return None
        return round(candidate, 1)
    return None


def _raw_field(path: Path) -> str:
    """Show a raw sysfs field without hiding missing or empty files."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return "<unreadable>" if path.exists() else "<missing>"
    return text if text else "<empty>"


def _sysfs_bases(root: Optional[Path]) -> List[Path]:
    if root is None:
        root = Path(
            os.environ.get("OFFGRID_POWER_SUPPLY_PATH", DEFAULT_POWER_SUPPLY_PATH)
        )
    try:
        if not root.is_dir():
            return []
        entries = sorted(root.iterdir())
    except OSError:
        return []
    bases = []
    for base in entries:
        if _read_text(base / "type").lower() != "battery":
            continue
        if _read_text(base / "present") == "0":
            continue
        bases.append(base)
    return bases


def _sysfs_sample(base: Path) -> Optional[BatterySample]:
    percentage = _number(_read_text(base / "capacity"))
    if percentage is None or not 0 <= percentage <= 100:
        return None
    status = _read_text(base / "status") or "UNKNOWN"
    plugged = (
        "PLUGGED"
        if status.lower() in ("charging", "full")
        else "UNPLUGGED"
    )
    temp_path = base / "temp"
    raw_temperature = _read_text(temp_path)
    temperature = _norm_temperature(raw_temperature)
    reading = BatteryReading(
        percentage=int(round(percentage)),
        status=status.upper(),
        plugged=plugged,
        temperature=temperature,
        health=(_read_text(base / "health") or "UNKNOWN").upper(),
        # A missing temp file is a sensor that this phone does not expose;
        # an existing but empty/unreadable one is an unusable sensor.  Keep
        # the percentage and health either way so a low battery is visible.
        temperature_invalid=temp_path.exists() and temperature is None,
    )
    raw = " ".join(
        [
            "capacity=" + _raw_field(base / "capacity"),
            "status=" + _raw_field(base / "status"),
            "temp=" + _raw_field(temp_path),
            "health=" + _raw_field(base / "health"),
        ]
    )
    return BatterySample(source=str(base), raw=raw, reading=reading)


def sample_sysfs(root: Optional[Path] = None) -> Optional[BatterySample]:
    """Read the first present Android battery and keep its raw fields."""
    for base in _sysfs_bases(root):
        sample = _sysfs_sample(base)
        if sample is not None:
            return sample
    return None


def from_sysfs(root: Optional[Path] = None) -> Optional[BatteryReading]:
    sample = sample_sysfs(root)
    return sample.reading if sample is not None else None


def read_battery() -> Optional[BatteryReading]:
    sample = sample_battery()
    return sample.reading if sample is not None else None


def sample_battery(root: Optional[Path] = None) -> Optional[BatterySample]:
    """Return the raw sample from the same source order as the guard."""
    sample = sample_termux()
    if sample is not None:
        return sample
    return sample_sysfs(root)


def evaluate(
    battery: BatteryReading,
    policy: BatteryPolicy,
    paused: bool,
) -> GuardDecision:
    """Apply pause and resume thresholds, including hysteresis while paused."""
    if not policy.enabled:
        return GuardDecision(True)
    max_temp = policy.max_temp
    resume_temp = policy.resume_temp
    if max_temp is None or resume_temp is None:
        raise ValueError("enabled battery policy is missing temperatures")

    try:
        percentage = float(battery.percentage)
    except (TypeError, ValueError, OverflowError):
        percentage = None
    percentage_valid = (
        percentage is not None
        and math.isfinite(percentage)
        and 0 <= percentage <= 100
    )

    # The charging reminder is independent of pausing.  A phone can be both too
    # hot and nearly full, and the user still needs the unplug advice.
    charging = battery.status in ("CHARGING", "FULL") or battery.plugged not in (
        "",
        "UNKNOWN",
        "UNPLUGGED",
        "NONE",
        "FALSE",
    )
    notice = ""
    if (
        percentage_valid
        and policy.maximum
        and charging
        and percentage >= policy.maximum
    ):
        notice = (
            "battery is %d%% while charging; unplug near %d%% to limit time at full"
            % (percentage, policy.maximum)
        )

    reason = ""
    temperature_invalid = battery.temperature_invalid
    if battery.temperature is not None and not temperature_invalid:
        try:
            temperature_invalid = not (
                math.isfinite(battery.temperature)
                and 0 <= battery.temperature <= 100
            )
        except (TypeError, ValueError, OverflowError):
            temperature_invalid = True
    if temperature_invalid:
        reason = "battery temperature reading is invalid"
    elif not percentage_valid:
        reason = "battery percentage reading is invalid"
    elif battery.temperature is not None and battery.temperature >= max_temp:
        reason = "battery temperature %.1f C is at or above %.0f C" % (
            battery.temperature,
            max_temp,
        )
    elif battery.health in ("OVERHEAT", "COLD", "DEAD", "OVER_VOLTAGE"):
        reason = "battery health reports " + battery.health.lower()
    elif percentage <= policy.minimum:
        reason = "battery %d%% is at or below %d%%; waiting for %d%%" % (
            percentage,
            policy.minimum,
            policy.resume,
        )
    elif paused and percentage < policy.resume:
        reason = "waiting for battery to reach %d%% (now %d%%)" % (
            policy.resume,
            percentage,
        )
    elif (
        paused
        and battery.temperature is not None
        and battery.temperature > resume_temp
    ):
        reason = (
            "waiting for battery temperature to fall below %.0f C (now %.1f C)"
            % (resume_temp, battery.temperature)
        )
    if reason:
        return GuardDecision(False, reason, notice=notice)
    return GuardDecision(True, notice=notice)


def policy_from_env(
    environ: Optional[Mapping[str, str]] = None,
) -> BatteryPolicy:
    """Build the guard policy from the same variables as termux_hub.sh."""
    values = os.environ if environ is None else environ
    return BatteryPolicy.parse(
        *(values.get(name, default) for name, default in POLICY_ENV_DEFAULTS)
    )


def _format_threshold(value: Optional[float]) -> str:
    return "not set" if value is None else "%g" % value


def policy_summary(policy: BatteryPolicy) -> str:
    if not policy.enabled:
        return "disabled (OFFGRID_HUB_BATTERY_GUARD=0)"
    parts = [
        "pause at <= %d%%" % policy.minimum,
        "resume at >= %d%%" % policy.resume,
        "temperature pause >= %s C" % _format_threshold(policy.max_temp),
        "temperature resume <= %s C" % _format_threshold(policy.resume_temp),
    ]
    if policy.maximum:
        parts.append("unplug notice >= %d%% while charging" % policy.maximum)
    else:
        parts.append("unplug notice off")
    return "; ".join(parts)


def pause_marker() -> str:
    """Read the hub's pause marker, if any, without creating anything."""
    configured = os.environ.get("OFFGRID_HUB_STATE_DIR", "").strip()
    if configured:
        state_dir = Path(configured)
        if not state_dir.is_absolute():
            state_dir = Path(__file__).resolve().parents[1] / state_dir
    else:
        home = os.environ.get("HOME", "").strip() or str(Path.home())
        state_dir = Path(home) / ".offgrid" / "termux-hub"
    marker = state_dir / "battery-pause"
    try:
        if marker.is_symlink():
            return ""
        text = marker.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    return text[:500]


def _probe(args: argparse.Namespace) -> int:
    try:
        policy: Optional[BatteryPolicy] = policy_from_env()
        policy_error = ""
    except PolicyError as exc:
        policy = None
        policy_error = str(exc)
    sample = sample_battery()
    marker = pause_marker()
    paused = bool(args.paused or marker)

    if sample is None:
        print("source: unavailable")
        print("raw: none")
        print("percentage: unavailable")
        print("temperature: unavailable")
        print("charging state: unavailable")
        print("health: unavailable")
    else:
        reading = sample.reading
        print("source: " + sample.source)
        print("raw: " + (sample.raw or "<empty>"))
        if sample.source != "termux-battery-status":
            print(
                "note: termux-battery-status was not used "
                "(missing, failed, or invalid); reading power_supply files"
            )
        print("percentage: %d%%" % reading.percentage)
        if reading.temperature_invalid:
            print("temperature: invalid (sensor value is unusable)")
        elif reading.temperature is None:
            print("temperature: not exposed")
        else:
            print("temperature: %.1f C" % reading.temperature)
        print(
            "charging state: %s, plugged %s"
            % (reading.status or "UNKNOWN", reading.plugged or "UNKNOWN")
        )
        print("health: " + (reading.health or "UNKNOWN"))

    if policy is None:
        print("policy: invalid (%s)" % policy_error)
        print("guard decision: UNAVAILABLE (bad battery policy)")
        return EXIT_UNAVAILABLE
    print("policy: " + policy_summary(policy))
    if not policy.enabled:
        print("guard decision: ALLOW (guard disabled)")
        return EXIT_OK
    if marker:
        print("paused: yes (hub pause marker: %s)" % marker)
    elif args.paused:
        print("paused: yes (--paused)")
    else:
        print("paused: no")
    if sample is None:
        print("guard decision: UNAVAILABLE (%s)" % NO_BATTERY_REASON)
        return EXIT_UNAVAILABLE
    decision = evaluate(sample.reading, policy, paused)
    print("guard decision: " + ("ALLOW" if decision.safe else "WOULD PAUSE"))
    if decision.reason:
        print("reason: " + decision.reason)
    if decision.notice:
        print("notice: " + decision.notice)
    return EXIT_OK if decision.safe else EXIT_PAUSE


def unavailable_snapshot(reason: str) -> str:
    return "|".join(["", "unavailable", "", "", "", reason, ""])


def snapshot(battery: BatteryReading, decision: GuardDecision) -> str:
    return "|".join(
        [
            str(battery.percentage),
            battery.status or "UNKNOWN",
            battery.plugged or "UNKNOWN",
            ""
            if battery.temperature is None
            else ("%.1f" % battery.temperature),
            battery.health or "UNKNOWN",
            decision.reason,
            decision.notice,
        ]
    )


def _policy_from_args(args: argparse.Namespace) -> BatteryPolicy:
    return BatteryPolicy.parse(
        args.guard,
        args.minimum,
        args.resume,
        args.maximum,
        args.max_temp,
        args.resume_temp,
        args.interval,
    )


def _validate(args: argparse.Namespace) -> int:
    try:
        _policy_from_args(args)
    except PolicyError as exc:
        print(exc, file=sys.stderr)
        return EXIT_POLICY
    return EXIT_OK


def _check(args: argparse.Namespace) -> int:
    try:
        policy = _policy_from_args(args)
    except PolicyError:
        print(unavailable_snapshot(BAD_POLICY_REASON))
        return EXIT_UNAVAILABLE
    if not policy.enabled:
        print(unavailable_snapshot(DISABLED_REASON))
        return EXIT_UNAVAILABLE
    battery = read_battery()
    if battery is None:
        print(unavailable_snapshot(NO_BATTERY_REASON))
        return EXIT_UNAVAILABLE
    decision = evaluate(battery, policy, args.paused == "1")
    print(snapshot(battery, decision))
    return EXIT_OK if decision.safe else EXIT_PAUSE


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("validate", "check"):
        command = commands.add_parser(name)
        if name == "check":
            command.add_argument("paused")
        command.add_argument("guard")
        command.add_argument("minimum")
        command.add_argument("resume")
        command.add_argument("maximum")
        command.add_argument("max_temp")
        command.add_argument("resume_temp")
        command.add_argument("interval")
    probe = commands.add_parser(
        "probe", help="print raw battery data and the guard decision"
    )
    probe.add_argument(
        "--paused",
        action="store_true",
        help="use the resume thresholds as if the hub is paused",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parser().parse_args(list(argv) if argv is not None else None)
    if args.command == "validate":
        return _validate(args)
    if args.command == "probe":
        return _probe(args)
    return _check(args)


if __name__ == "__main__":
    raise SystemExit(main())
