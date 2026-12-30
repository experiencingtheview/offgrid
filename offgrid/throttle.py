"""Plain-language thermal and battery throttling for heavy model work.

A phone hub gives every chat request the same reply budget, even when the
battery is low or the device is warm.  This module turns the measured battery
and temperature into one of three levels:

* ``ok``: normal replies;
* ``reduce``: keep heavy replies short (a small token cap) to use less power
  and make less heat;
* ``pause``: pause heavy model work until the battery recovers or the device
  cools.  Alerts and voice stay on because they are not heavy model work.

Thresholds match the existing Field Mode guard: pause at or below 20% battery
unless charging, or at or above 40 C; resume at 30% or below 35 C.  The
``reduce`` band is below 30% battery (not charging) or above 35 C.  Missing
readings never cause a pause and are stated plainly; OffGrid does not guess.

Thresholds are OffGrid defaults, not a battery maker's limits.  They are not
medical or hardware-safety certification.
"""

from __future__ import annotations

import copy
import glob
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from .field_mode import (
    HIGH_TEMPERATURE_PAUSE_C,
    HIGH_TEMPERATURE_RESUME_C,
    LOW_BATTERY_PAUSE_PERCENT,
    LOW_BATTERY_RESUME_PERCENT,
    FieldModeError,
    heavy_job_decision,
)
from .resource_guard import read_battery_percent, read_thermal_c

REDUCE_BATTERY_PERCENT = 30.0
WARM_TEMPERATURE_C = 35.0
DEFAULT_REDUCED_MAX_TOKENS = 96
PAUSE_RETRY_AFTER_SECONDS = 60


class ThrottleError(ValueError):
    """Raised when a throttle reading or setting is not valid."""


def _reading(value: Any, name: str, *, low: float, high: float) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ThrottleError(f"{name} must be a number or empty")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ThrottleError(f"{name} must be a number or empty") from exc
    if number != number or number in (float("inf"), float("-inf")):
        raise ThrottleError(f"{name} must be a finite number")
    if number < low or number > high:
        raise ThrottleError(f"{name} must be from {low:g} to {high:g}")
    return number


def _token_cap(value: Any, name: str, *, allow_none: bool = False) -> Optional[int]:
    if value is None:
        if allow_none:
            return None
        raise ThrottleError(f"{name} must be a positive whole number")
    if isinstance(value, bool):
        raise ThrottleError(f"{name} must be a positive whole number")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ThrottleError(f"{name} must be a positive whole number") from exc
    if number < 1 or (isinstance(value, float) and not value.is_integer()):
        raise ThrottleError(f"{name} must be a positive whole number")
    return number


def read_charging() -> Optional[bool]:
    """Best-effort charging state from Linux sysfs; ``None`` if unknown."""

    if not sys.platform.startswith("linux"):
        return None
    for pattern in (
        "/sys/class/power_supply/BAT*/status",
        "/sys/class/power_supply/battery/status",
    ):
        try:
            names = sorted(glob.glob(pattern))
        except Exception:
            continue
        for name in names[:4]:
            try:
                status_text = Path(name).read_text(encoding="utf-8").strip().lower()
            except OSError:
                continue
            if status_text in ("charging", "full"):
                return True
            if status_text in ("discharging", "not charging"):
                return False
    return None


def thresholds() -> Dict[str, float]:
    return {
        "low_battery_percent": float(LOW_BATTERY_PAUSE_PERCENT),
        "reduce_battery_percent": float(REDUCE_BATTERY_PERCENT),
        "resume_battery_percent": float(LOW_BATTERY_RESUME_PERCENT),
        "warm_temperature_c": float(WARM_TEMPERATURE_C),
        "high_temperature_c": float(HIGH_TEMPERATURE_PAUSE_C),
        "resume_temperature_c": float(HIGH_TEMPERATURE_RESUME_C),
    }


def _disabled_decision(reduced_max_tokens: int) -> Dict[str, Any]:
    return {
        "enabled": False,
        "throttled": False,
        "level": "ok",
        "action": "off",
        "pause": False,
        "reasons": [],
        "plain": ["Thermal and battery throttling is off on this device."],
        "max_tokens": None,
        "retry_after_seconds": 0,
        "metrics": {"battery_percent": None, "temperature_c": None, "charging": None},
        "thresholds": thresholds(),
        "measured": {"battery_percent": False, "temperature_c": False},
        "previously_paused": False,
        "pause_causes": [],
        "reduced_max_tokens": int(reduced_max_tokens),
        "checked_at": None,
    }


def evaluate(
    battery_percent: Any = None,
    temperature_c: Any = None,
    *,
    charging: Optional[bool] = None,
    previously_paused: bool = False,
    pause_causes: Optional[Sequence[str]] = None,
    reduced_max_tokens: Any = DEFAULT_REDUCED_MAX_TOKENS,
    base_max_tokens: Any = None,
) -> Dict[str, Any]:
    """Return the throttle level, token cap and plain-language explanation."""

    if charging is not None and not isinstance(charging, bool):
        raise ThrottleError("charging must be true, false, or empty")
    if not isinstance(previously_paused, bool):
        raise ThrottleError("previously_paused must be true or false")
    battery = _reading(battery_percent, "battery_percent", low=0.0, high=100.0)
    temperature = _reading(temperature_c, "temperature_c", low=-50.0, high=100.0)
    reduced = _token_cap(reduced_max_tokens, "reduced_max_tokens")
    assert reduced is not None
    base = _token_cap(base_max_tokens, "base_max_tokens", allow_none=True)
    limits = thresholds()

    try:
        pause_result = heavy_job_decision(
            battery,
            temperature,
            charging=charging,
            previously_paused=previously_paused,
            pause_causes=pause_causes,
            low_battery_percent=limits["low_battery_percent"],
            resume_battery_percent=limits["resume_battery_percent"],
            high_temperature_c=limits["high_temperature_c"],
            resume_temperature_c=limits["resume_temperature_c"],
        )
    except FieldModeError as exc:
        raise ThrottleError(str(exc)) from exc

    pause = bool(pause_result["pause"])
    causes = [str(item) for item in pause_result.get("pause_causes") or []]
    reasons: List[str] = []
    plain: List[str] = []
    level = "ok"
    action = str(pause_result.get("action") or "ok")

    if pause:
        level = "pause"
        if "battery" in causes:
            if battery is not None:
                reasons.append(
                    f"battery is {battery:g}%, at or below the "
                    f"{limits['low_battery_percent']:g}% pause level"
                )
            else:
                reasons.append("battery reading is missing while paused for battery")
        if "temperature" in causes:
            if temperature is not None:
                reasons.append(
                    f"device temperature is {temperature:g} C, at or above the "
                    f"{limits['high_temperature_c']:g} C pause level"
                )
            else:
                reasons.append("temperature reading is missing while paused for temperature")
        if not reasons:
            reasons.append("battery or heat is outside the safe pause levels")
        if "battery" in causes and "temperature" in causes:
            why = "to save power and reduce heat"
        elif "battery" in causes:
            why = "to save power"
        else:
            why = "to reduce heat"
        plain.append("; ".join(part[:1].upper() + part[1:] for part in reasons) + ".")
        plain.append(
            f"Heavy model work is paused {why}. Alerts and voice stay on."
        )
        plain.append(
            f"Heavy work resumes when the battery is at least "
            f"{limits['resume_battery_percent']:g}% (or charging) and the device "
            f"cools to {limits['resume_temperature_c']:g} C or below."
        )
        retry_after = PAUSE_RETRY_AFTER_SECONDS
        max_tokens: Optional[int] = 0
    else:
        battery_reduce = (
            battery is not None
            and charging is not True
            and battery < limits["reduce_battery_percent"]
            and battery > limits["low_battery_percent"]
        )
        temperature_reduce = (
            temperature is not None
            and temperature > limits["warm_temperature_c"]
            and temperature < limits["high_temperature_c"]
        )
        if battery_reduce:
            reasons.append(
                f"battery is {battery:g}%, below the "
                f"{limits['reduce_battery_percent']:g}% short-reply level"
            )
        if temperature_reduce:
            reasons.append(
                f"device temperature is {temperature:g} C, above the "
                f"{limits['warm_temperature_c']:g} C warm level"
            )
        if reasons:
            level = "reduce"
            action = "reduce"
            plain.append("; ".join(part[:1].upper() + part[1:] for part in reasons) + ".")
            plain.append(
                f"Replies are capped at {reduced} tokens to use less power and make "
                "less heat. Alerts and voice stay on."
            )
            plain.append(
                f"Full replies return when the battery is at least "
                f"{limits['reduce_battery_percent']:g}% (or charging) and the device "
                f"is at or below {limits['warm_temperature_c']:g} C."
            )
            retry_after = 0
            max_tokens = min(base, reduced) if base else reduced
        else:
            retry_after = 0
            max_tokens = base
            if pause_result.get("action") == "resume":
                action = "resume"
                plain.append(
                    "Battery and heat are back in the normal range. Full replies are on again."
                )
            elif battery is None and temperature is None:
                plain.append(
                    "Battery and temperature were not reported, so no throttle is applied."
                )
            elif battery is None:
                plain.append(
                    f"Battery was not reported, so power is not checked. Device "
                    f"temperature is {temperature:g} C; no throttle is applied."
                )
            elif temperature is None:
                plain.append(
                    f"Temperature was not reported, so heat is not checked. Battery is "
                    f"{battery:g}%" + (" and charging" if charging else "")
                    + "; no throttle is applied."
                )
            else:
                charging_note = " (charging)" if charging else ""
                plain.append(
                    f"Battery is {battery:g}%{charging_note} and device temperature is "
                    f"{temperature:g} C; both are in the normal range."
                )
                if charging and battery <= limits["low_battery_percent"]:
                    plain.append(
                        "The battery is low but charging, so heavy work can continue."
                    )

    return {
        "enabled": True,
        "throttled": level != "ok",
        "level": level,
        "action": action,
        "pause": pause,
        "reasons": reasons,
        "plain": plain,
        "max_tokens": max_tokens,
        "retry_after_seconds": retry_after,
        "metrics": {
            "battery_percent": battery,
            "temperature_c": temperature,
            "charging": charging,
        },
        "thresholds": limits,
        "measured": {
            "battery_percent": battery is not None,
            "temperature_c": temperature is not None,
        },
        "previously_paused": bool(previously_paused),
        "pause_causes": causes,
        "reduced_max_tokens": reduced,
        "checked_at": None,
    }


def auto_enabled() -> bool:
    """Throttle automatically on Termux/Android; opt in elsewhere by env."""

    raw = os.environ.get("OFFGRID_THROTTLE", "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    prefix = os.environ.get("PREFIX", "")
    return "com.termux" in prefix or os.environ.get("ANDROID_ROOT") is not None


class ThermalBatteryThrottle:
    """Thread-safe sampler with pause hysteresis for one server process."""

    def __init__(
        self,
        *,
        battery_sampler: Optional[Callable[[], Any]] = None,
        thermal_sampler: Optional[Callable[[], Any]] = None,
        charging_sampler: Optional[Callable[[], Any]] = None,
        enabled: Optional[bool] = None,
        clock: Callable[[], float] = time.time,
        reduced_max_tokens: Any = DEFAULT_REDUCED_MAX_TOKENS,
    ) -> None:
        self.enabled = auto_enabled() if enabled is None else bool(enabled)
        self.battery_sampler = battery_sampler or read_battery_percent
        self.thermal_sampler = thermal_sampler or read_thermal_c
        self.charging_sampler = charging_sampler or read_charging
        self.clock = clock or time.time
        reduced = _token_cap(reduced_max_tokens, "reduced_max_tokens")
        assert reduced is not None
        self.reduced_max_tokens = reduced
        self._lock = threading.Lock()
        self._previously_paused = False
        self._pause_causes: List[str] = []
        self._last: Optional[Dict[str, Any]] = None
        self._sampler_errors: List[str] = []

    def _sample(self, sampler: Callable[[], Any], name: str) -> Any:
        try:
            return sampler()
        except Exception as exc:  # noqa: BLE001 - keep chat working
            message = f"{name}: {type(exc).__name__}"
            if message not in self._sampler_errors:
                self._sampler_errors.append(message)
                del self._sampler_errors[:-5]
            return None

    def check(self) -> Dict[str, Any]:
        """Take one reading, apply hysteresis and return a copy of the decision."""

        with self._lock:
            if not self.enabled:
                decision = _disabled_decision(self.reduced_max_tokens)
                self._last = decision
                return copy.deepcopy(decision)
            battery = self._sample(self.battery_sampler, "battery")
            temperature = self._sample(self.thermal_sampler, "temperature")
            charging = self._sample(self.charging_sampler, "charging")
            try:
                decision = evaluate(
                    battery,
                    temperature,
                    charging=charging if isinstance(charging, bool) else None,
                    previously_paused=self._previously_paused,
                    pause_causes=list(self._pause_causes),
                    reduced_max_tokens=self.reduced_max_tokens,
                )
            except ThrottleError as exc:
                # A bad sampler reading is treated as missing, never a guessed
                # pause; keep the explanation visible in status.
                self._sampler_errors.append(str(exc)[:160])
                del self._sampler_errors[:-5]
                decision = evaluate(
                    None,
                    None,
                    previously_paused=self._previously_paused,
                    pause_causes=list(self._pause_causes),
                    reduced_max_tokens=self.reduced_max_tokens,
                )
            if decision["pause"]:
                self._previously_paused = True
                self._pause_causes = list(decision.get("pause_causes") or [])
            else:
                self._previously_paused = False
                self._pause_causes = []
            decision["plain"] = list(decision.get("plain") or [])
            decision["enabled"] = True
            decision["checked_at"] = round(float(self.clock()), 3)
            decision["sampler_errors"] = list(self._sampler_errors)
            self._last = decision
            return copy.deepcopy(decision)

    def status(self) -> Dict[str, Any]:
        """Return the current decision (fresh sample, same hysteresis)."""

        return self.check()
