"""Real-drone bridge and watchdog for OffGrid.

OffGrid never talks to a radio or flight controller by itself.  A real drone
needs a local *adapter*: a small Python object, written by the user or a vendor
bridge, that wraps the local radio link.  This module wraps that adapter with
strict safety rules so a real flight stays bounded and fail-safe:

* connecting needs a saved real drone (not the simulator), a confirmed call
  (``confirm=True``), an adapter with ``telemetry()`` and ``send()``, and one
  valid, fresh, linked reading.  Nothing is sent when any of these fail.
* the bridge can send only three commands: ``mission`` (the validated mission
  snapshot with its ``autofly`` block), ``hold`` and ``return_home``.  Any
  other command is refused before it reaches the adapter.
* a mission needs an explicit confirmation and a passing preflight that uses
  the adapter's own fresh telemetry, not stored simulator values.
* after a mission is handed over, the watchdog checks the link, telemetry
  freshness and validity, and (when a local model provider is given) the
  model's supervision decision.  The fixed auto-fly limits also apply: low
  battery, low GPS, a missing home point, or a distance past the geofence.
* on a telemetry or model fault the watchdog tells the adapter to ``hold``
  (hover in place and stop the route).  If the fault persists for
  ``hold_grace_s`` seconds, or the link is lost, or a fixed limit trips, it
  tells the adapter to ``return_home`` instead.  A hold never resumes by
  itself, and a watchdog that has tripped needs an explicit
  ``reset(confirm=True)`` after the drone is safe on the ground.

Adapter protocol
----------------
``adapter.telemetry()`` returns a mapping with the current reading.  The
bridge reads the same fields as the read-only telemetry snapshot: ``link_ok``
(or a ``link_quality`` value, or a nested ``link`` mapping, from which the
telemetry layer estimates it), ``battery_percent``, ``gps_satellites``,
``home_set``, and ``distance_m`` (distance from home), plus optional
``altitude_m``, ``lat``, ``lon``, and ``updated_at`` or ``timestamp``.  A
cached reading must include ``updated_at``; readings older than
``telemetry_max_age_s`` are stale.  ``adapter.send(action, payload)`` is
called only with ``"mission"``, ``"hold"``, or ``"return_home"``.  It should
return ``{"ok": True}`` when the adapter accepts the command, and
``{"ok": False, "error": "..."}`` when it refuses it.  An exception counts as
a failure, and any falsy ``ok`` value counts as a refusal.  Optional
``connect()`` and ``close()`` methods are called on bridge connect and
disconnect.

The bridge starts no background thread.  The caller must call ``tick()`` on a
timer (for example once a second) so the watchdog checks the link, telemetry,
and model.  The model call runs without the bridge state lock, so an operator
``hold()`` or ``return_home()`` from another thread does not wait for it.

Everything here is local: the bridge opens no network connection, keeps no raw
adapter text, redacts and bounds what it records, and writes only short,
redacted entries to the local drone log.
"""

from __future__ import annotations

import copy
import json
import math
import threading
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .drone_autopilot import DroneAutopilot, DroneAutopilotError
from .drone_center import DroneCenter, DroneError
from .drone_telemetry import (
    DroneTelemetryError,
    normalize_telemetry,
    preflight_inputs,
)
from .security_center import redact_secrets

DEFAULT_TELEMETRY_MAX_AGE_S = 5.0
MIN_TELEMETRY_MAX_AGE_S = 0.2
MAX_TELEMETRY_MAX_AGE_S = 60.0
DEFAULT_HOLD_GRACE_S = 15.0
MIN_HOLD_GRACE_S = 0.1
MAX_HOLD_GRACE_S = 300.0
MAX_BRIDGE_EVENTS = 30
MAX_WATCHDOG_EVENTS = 20
MAX_BRIDGE_DETAIL_CHARS = 240
MAX_COMMAND_RESULT_CHARS = 2000
ALLOWED_SEND_ACTIONS = ("mission", "hold", "return_home")
REQUIRED_TELEMETRY_FIELDS = (
    "link_ok",
    "battery_percent",
    "gps_satellites",
    "home_set",
    "distance_m",
)
TELEMETRY_SUMMARY_FIELDS = (
    "battery_percent",
    "gps_satellites",
    "link_ok",
    "home_set",
    "altitude_m",
    "distance_m",
    "lat",
    "lon",
)
_FIXED_STOPS = ("low_battery", "gps_low", "home_not_set", "geofence")


class BridgeError(ValueError):
    """A real-drone bridge or watchdog request was refused with a reason."""


def _clean(value: Any, limit: int = MAX_BRIDGE_DETAIL_CHARS) -> str:
    return redact_secrets(str(value or ""), limit)


def _bounded_number(value: Any, label: str, *, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or value is None:
        raise BridgeError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise BridgeError(f"{label} must be a number") from None
    if not math.isfinite(number) or number < minimum or number > maximum:
        raise BridgeError(f"{label} must be between {minimum:g} and {maximum:g}")
    return number


def _safe_result(value: Any) -> Any:
    """Return a small JSON-safe copy of an adapter result."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _clean(value, 300)
    try:
        encoded = json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)
    except (TypeError, ValueError):
        return _clean(str(value), 240)
    if len(encoded) > MAX_COMMAND_RESULT_CHARS:
        return {"truncated": True, "detail": _clean(encoded, 240)}
    try:
        return json.loads(encoded)
    except ValueError:
        return {"truncated": True}


def _is_refusal(value: Any) -> bool:
    """True when an adapter's ``ok`` value means the command was refused."""
    if isinstance(value, str):
        return value.strip().lower() in ("", "0", "false", "no", "off")
    return not value


def _send_command(adapter: Any, action: str, payload: Any = None) -> Tuple[bool, Any, str]:
    """Send one allowlisted command to an adapter; return (ok, result, error)."""
    if action not in ALLOWED_SEND_ACTIONS:
        raise BridgeError("the bridge cannot send this command: " + str(action)[:40])
    try:
        result = adapter.send(action, copy.deepcopy(payload))
    except Exception as exc:  # noqa: BLE001 - adapter errors are untrusted text
        return False, None, _clean(str(exc) or type(exc).__name__, 240)
    if isinstance(result, Mapping) and "ok" in result and _is_refusal(result.get("ok")):
        raw = (
            result.get("error")
            or result.get("detail")
            or result.get("message")
            or "the adapter refused the command"
        )
        return False, _safe_result(dict(result)), _clean(raw, 240)
    return True, _safe_result(result), ""


def read_adapter_telemetry(
    adapter: Any, now: float, max_age_s: float
) -> Dict[str, Any]:
    """Read and validate one telemetry snapshot from a drone adapter.

    Returns a dict with ``reading`` (a short summary or None), ``problem``
    (empty when the reading is usable, else ``telemetry_error``,
    ``telemetry_missing``, ``telemetry_invalid`` or ``telemetry_stale``),
    ``detail``, and ``link_ok`` (True or False only for a usable reading).
    """
    result: Dict[str, Any] = {
        "reading": None,
        "problem": "",
        "detail": "",
        "link_ok": None,
    }
    try:
        raw = adapter.telemetry()
    except Exception as exc:  # noqa: BLE001 - an adapter error is a telemetry fault
        result["problem"] = "telemetry_error"
        result["detail"] = _clean(
            "the adapter telemetry call failed: " + (str(exc) or type(exc).__name__), 200
        )
        return result
    if raw is None or not isinstance(raw, Mapping):
        result["problem"] = "telemetry_missing"
        result["detail"] = "the adapter did not return a telemetry object"
        return result
    try:
        snapshot = normalize_telemetry(dict(raw), source="adapter", clock=lambda: now)
    except DroneTelemetryError as exc:
        result["problem"] = "telemetry_invalid"
        result["detail"] = _clean(str(exc), 200)
        return result
    except Exception as exc:  # noqa: BLE001 - a broken snapshot shape is a telemetry fault
        result["problem"] = "telemetry_invalid"
        result["detail"] = _clean(
            "the adapter telemetry could not be read: " + type(exc).__name__, 200
        )
        return result
    reading: Dict[str, Any] = {
        key: snapshot[key] for key in TELEMETRY_SUMMARY_FIELDS if key in snapshot
    }
    updated_at = snapshot.get("updated_at")
    try:
        captured = float(updated_at)
    except (TypeError, ValueError):
        captured = now
    if not math.isfinite(captured):
        captured = now
    reading["updated_at"] = captured
    result["reading"] = reading
    missing = [field for field in REQUIRED_TELEMETRY_FIELDS if field not in snapshot]
    if missing:
        result["problem"] = "telemetry_invalid"
        result["detail"] = "telemetry is missing " + ", ".join(missing)
        return result
    warnings = [str(item) for item in snapshot.get("warnings") or []]
    if any("timestamp was not valid" in item for item in warnings):
        result["problem"] = "telemetry_invalid"
        result["detail"] = "the telemetry timestamp is not valid"
        return result
    age = now - captured
    if age > max_age_s:
        result["problem"] = "telemetry_stale"
        result["detail"] = f"telemetry is {age:.1f} s old; the limit is {max_age_s:g} s"
        return result
    if age < -max_age_s:
        result["problem"] = "telemetry_invalid"
        result["detail"] = "the telemetry timestamp is ahead of the local clock"
        return result
    result["link_ok"] = bool(snapshot["link_ok"])
    return result


class DroneWatchdog:
    """Deterministic flight watchdog: hold on a fault, return home if it persists.

    The watchdog is a pure state machine.  The bridge feeds it one check per
    ``evaluate`` call and sends the returned action to the adapter.  States are
    ``watching`` (no action yet), ``hold`` (hover in place, no auto-resume), and
    ``return_home`` (final until an explicit ``reset``).
    """

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.time,
        telemetry_max_age_s: Any = DEFAULT_TELEMETRY_MAX_AGE_S,
        hold_grace_s: Any = DEFAULT_HOLD_GRACE_S,
    ) -> None:
        self.clock = clock if callable(clock) else time.time
        self.telemetry_max_age_s = _bounded_number(
            telemetry_max_age_s,
            "telemetry_max_age_s",
            minimum=MIN_TELEMETRY_MAX_AGE_S,
            maximum=MAX_TELEMETRY_MAX_AGE_S,
        )
        self.hold_grace_s = _bounded_number(
            hold_grace_s,
            "hold_grace_s",
            minimum=MIN_HOLD_GRACE_S,
            maximum=MAX_HOLD_GRACE_S,
        )
        self._lock = threading.RLock()
        self._state = "watching"
        self._cause = ""
        self._detail = ""
        self._tripped_at: Optional[float] = None
        self._last_check_at: Optional[float] = None
        self._failure_active = False
        self._failure_cause = ""
        self._failure_detail = ""
        self._events: List[Dict[str, Any]] = []

    def _now(self, now: Any = None) -> float:
        value: Any = now
        if value is None:
            try:
                value = self.clock()
            except Exception:  # noqa: BLE001 - a broken clock must not break safety
                value = time.time()
        try:
            number = float(value)
        except (TypeError, ValueError):
            return time.time()
        if not math.isfinite(number) or number < 0:
            return time.time()
        return number

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    def _log_locked(
        self, at: float, action: str, cause: str, detail: str, escalated: bool
    ) -> None:
        self._events.append(
            {
                "at": at,
                "action": action,
                "cause": cause,
                "detail": _clean(detail, 200),
                "escalated": bool(escalated),
            }
        )
        if len(self._events) > MAX_WATCHDOG_EVENTS:
            del self._events[: len(self._events) - MAX_WATCHDOG_EVENTS]

    def evaluate(
        self,
        *,
        link_ok: Optional[bool] = None,
        telemetry_problem: str = "",
        telemetry_detail: str = "",
        model_ok: Optional[bool] = None,
        model_detail: str = "",
        safety_stop: str = "",
        safety_detail: str = "",
        now: Any = None,
    ) -> Optional[Dict[str, Any]]:
        """Check one reading and return an action to send, or None.

        The worst fault wins: a lost link or a fixed safety stop returns home
        at once; a telemetry problem or a model failure holds first and
        escalates to return home when the fault is still present after
        ``hold_grace_s``.  A tripped watchdog never resumes on its own.
        """
        at = self._now(now)
        clean_telemetry_detail = _clean(telemetry_detail, 200)
        clean_model_detail = _clean(model_detail, 200)
        clean_safety_detail = _clean(safety_detail, 200)
        stop = str(safety_stop or "")
        if stop and stop not in _FIXED_STOPS:
            # An unknown fixed stop still fails safe, but keep a short label.
            stop = stop[:40]
        with self._lock:
            self._last_check_at = at
            immediate = ""
            immediate_detail = ""
            failure = ""
            failure_detail = ""
            if link_ok is False:
                immediate = "link_lost"
                immediate_detail = "the control link is down"
            elif stop:
                immediate = stop
                immediate_detail = clean_safety_detail or "a fixed safety rule tripped"
            elif telemetry_problem:
                failure = str(telemetry_problem)[:40]
                failure_detail = clean_telemetry_detail or str(telemetry_problem)
            elif model_ok is False:
                failure = "model_failed"
                failure_detail = clean_model_detail or "the local model failed"
            self._failure_active = bool(immediate or failure)
            self._failure_cause = immediate or failure
            self._failure_detail = immediate_detail or failure_detail
            if self._state == "return_home":
                return None
            if not immediate and not failure:
                return None
            if self._state == "watching":
                self._tripped_at = at
                self._cause = immediate or failure
                self._detail = _clean(immediate_detail or failure_detail, 200)
                if immediate:
                    self._state = "return_home"
                    action = "return_home"
                else:
                    self._state = "hold"
                    action = "hold"
                self._log_locked(at, action, self._cause, self._detail, False)
                return {
                    "action": action,
                    "cause": self._cause,
                    "detail": self._detail,
                    "escalated": False,
                }
            # The watchdog is already holding.
            if immediate:
                self._state = "return_home"
                self._cause = immediate
                self._detail = _clean(immediate_detail, 200)
                self._log_locked(at, "return_home", self._cause, self._detail, True)
                return {
                    "action": "return_home",
                    "cause": self._cause,
                    "detail": self._detail,
                    "escalated": True,
                }
            if self._cause == "operator_hold":
                # A fault after a manual hold starts its own grace clock.
                self._cause = failure
                self._detail = _clean(failure_detail, 200)
                self._tripped_at = at
                return None
            tripped_at = self._tripped_at if self._tripped_at is not None else at
            if at - tripped_at >= self.hold_grace_s:
                detail = _clean(
                    self._detail
                    + "; the fault did not clear, so the watchdog is returning home",
                    200,
                )
                self._detail = detail
                self._state = "return_home"
                self._log_locked(at, "return_home", self._cause, detail, True)
                return {
                    "action": "return_home",
                    "cause": self._cause,
                    "detail": detail,
                    "escalated": True,
                }
            return None

    def force_hold(
        self, cause: str = "operator_hold", detail: str = "", *, now: Any = None
    ) -> Optional[Dict[str, Any]]:
        """Put the watchdog into hold from watching (for an operator hold)."""
        at = self._now(now)
        with self._lock:
            self._last_check_at = at
            if self._state != "watching":
                return None
            self._state = "hold"
            self._cause = _clean(cause, 60) or "operator_hold"
            self._detail = _clean(detail or "the drone was told to hold", 200)
            self._tripped_at = at
            self._log_locked(at, "hold", self._cause, self._detail, False)
            return {
                "action": "hold",
                "cause": self._cause,
                "detail": self._detail,
                "escalated": False,
            }

    def force_return_home(
        self,
        cause: str = "operator_return_home",
        detail: str = "",
        *,
        now: Any = None,
        escalated: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """Make the watchdog return home once; later checks do not repeat it."""
        at = self._now(now)
        with self._lock:
            self._last_check_at = at
            if self._state == "return_home":
                return None
            self._state = "return_home"
            self._cause = _clean(cause, 60) or "return_home"
            self._detail = _clean(detail or "the drone was told to return home", 200)
            if self._tripped_at is None:
                self._tripped_at = at
            self._log_locked(at, "return_home", self._cause, self._detail, escalated)
            return {
                "action": "return_home",
                "cause": self._cause,
                "detail": self._detail,
                "escalated": bool(escalated),
            }

    def reset(self, *, now: Any = None) -> Dict[str, Any]:
        """Re-arm the watchdog after the operator confirms the drone is safe."""
        at = self._now(now)
        with self._lock:
            self._state = "watching"
            self._cause = ""
            self._detail = ""
            self._tripped_at = None
            self._failure_active = False
            self._failure_cause = ""
            self._failure_detail = ""
            self._last_check_at = at
            self._log_locked(at, "reset", "", "the watchdog was reset", False)
            return self.status()

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "state": self._state,
                "cause": self._cause,
                "detail": self._detail,
                "tripped_at": self._tripped_at,
                "last_check_at": self._last_check_at,
                "failure_active": self._failure_active,
                "failure_cause": self._failure_cause,
                "failure_detail": self._failure_detail,
                "telemetry_max_age_s": self.telemetry_max_age_s,
                "hold_grace_s": self.hold_grace_s,
                "events": copy.deepcopy(self._events),
            }


class DroneBridge:
    """A safe, confirmed connection between one saved real drone and a local adapter."""

    def __init__(
        self,
        center: DroneCenter,
        *,
        autopilot: Optional[DroneAutopilot] = None,
        clock: Optional[Callable[[], float]] = None,
        telemetry_max_age_s: Any = DEFAULT_TELEMETRY_MAX_AGE_S,
        hold_grace_s: Any = DEFAULT_HOLD_GRACE_S,
    ) -> None:
        self.center = center
        self.clock = clock or getattr(center, "clock", time.time)
        if not callable(self.clock):
            self.clock = time.time
        self.autopilot = (
            autopilot if autopilot is not None else DroneAutopilot(center, clock=self.clock)
        )
        self.telemetry_max_age_s = _bounded_number(
            telemetry_max_age_s,
            "telemetry_max_age_s",
            minimum=MIN_TELEMETRY_MAX_AGE_S,
            maximum=MAX_TELEMETRY_MAX_AGE_S,
        )
        self.hold_grace_s = _bounded_number(
            hold_grace_s,
            "hold_grace_s",
            minimum=MIN_HOLD_GRACE_S,
            maximum=MAX_HOLD_GRACE_S,
        )
        self._lock = threading.RLock()
        self._tick_lock = threading.Lock()
        self._adapter: Optional[Any] = None
        self._adapter_name = ""
        self._connected = False
        self._drone_id = ""
        self._drone_name = ""
        self._drone_kind = ""
        self._mission_id = ""
        self._telemetry: Optional[Dict[str, Any]] = None
        self._telemetry_problem = ""
        self._telemetry_detail = ""
        self._telemetry_read_at: Optional[float] = None
        self._model: Dict[str, Any] = self._empty_model()
        self._command: Dict[str, Any] = self._empty_command()
        self._last_error = ""
        self._events: List[Dict[str, Any]] = []
        self.watchdog = self._new_watchdog()

    def _new_watchdog(self) -> DroneWatchdog:
        return DroneWatchdog(
            clock=self.clock,
            telemetry_max_age_s=self.telemetry_max_age_s,
            hold_grace_s=self.hold_grace_s,
        )

    @staticmethod
    def _empty_model() -> Dict[str, Any]:
        return {
            "used": False,
            "ok": None,
            "action": "",
            "reason": "",
            "note": "",
            "detail": "",
        }

    @staticmethod
    def _empty_command() -> Dict[str, Any]:
        return {
            "pending": "",
            "last_action": "",
            "sent": None,
            "attempts": 0,
            "error": "",
        }

    def _now(self) -> float:
        try:
            value = float(self.clock())
        except Exception:  # noqa: BLE001 - a broken clock must not break safety
            return time.time()
        return value if math.isfinite(value) else time.time()

    def _event_locked(self, event: str, detail: str = "", *, ok: bool = True) -> None:
        self._events.append(
            {
                "at": self._now(),
                "event": str(event)[:40],
                "detail": _clean(detail, MAX_BRIDGE_DETAIL_CHARS),
                "ok": bool(ok),
            }
        )
        if len(self._events) > MAX_BRIDGE_EVENTS:
            del self._events[: len(self._events) - MAX_BRIDGE_EVENTS]

    def _log_center_locked(
        self,
        kind: str,
        detail: str,
        *,
        ok: bool = True,
        mission_id: str = "",
    ) -> None:
        """Write one redacted drone-log entry; logging must never block safety."""
        if not self._drone_id:
            return
        try:
            self.center.log_event(
                self._drone_id,
                kind,
                detail,
                ok=bool(ok),
                mission_id=mission_id or self._mission_id,
                mode="bridge",
            )
        except Exception:  # noqa: BLE001 - the drone log is best effort only
            return

    @staticmethod
    def _check_adapter(adapter: Any) -> None:
        if adapter is None:
            raise BridgeError("a local drone adapter object is required")
        if not callable(getattr(adapter, "telemetry", None)):
            raise BridgeError("the drone adapter needs a callable telemetry() method")
        if not callable(getattr(adapter, "send", None)):
            raise BridgeError("the drone adapter needs a callable send(action, payload) method")
        for name in ("connect", "close"):
            value = getattr(adapter, name, None)
            if value is not None and not callable(value):
                raise BridgeError(f"the drone adapter {name} attribute must be callable")

    @staticmethod
    def _close_quietly(adapter: Any) -> str:
        close_fn = getattr(adapter, "close", None)
        if not callable(close_fn):
            return ""
        try:
            close_fn()
        except Exception as exc:  # noqa: BLE001 - report a short, redacted error
            return _clean("the adapter close failed: " + (str(exc) or type(exc).__name__), 200)
        return ""

    def status(self) -> Dict[str, Any]:
        with self._lock:
            now = self._now()
            telemetry: Optional[Dict[str, Any]] = None
            if self._telemetry is not None:
                telemetry = copy.deepcopy(self._telemetry)
                updated = telemetry.get("updated_at")
                if isinstance(updated, (int, float)) and not isinstance(updated, bool):
                    telemetry["age_s"] = round(max(0.0, now - float(updated)), 1)
            return {
                "ok": True,
                "connected": self._connected,
                "drone_id": self._drone_id,
                "drone_name": self._drone_name,
                "drone_kind": self._drone_kind,
                "adapter": self._adapter_name,
                "mission_id": self._mission_id,
                "watch": bool(self._connected and self._mission_id),
                "watchdog": self.watchdog.status(),
                "telemetry": telemetry,
                "telemetry_problem": self._telemetry_problem,
                "telemetry_detail": self._telemetry_detail,
                "telemetry_read_at": self._telemetry_read_at,
                "model": copy.deepcopy(self._model),
                "command": copy.deepcopy(self._command),
                "last_error": self._last_error,
                "events": copy.deepcopy(self._events),
            }

    # -- connection ------------------------------------------------------
    def connect(
        self, drone_id: Any, adapter: Any, *, confirm: bool = False
    ) -> Dict[str, Any]:
        """Connect one saved real drone to a local adapter, with confirmation."""
        if confirm is not True:
            raise BridgeError(
                "connecting a real drone adapter needs explicit confirmation (confirm=True)"
            )
        self._check_adapter(adapter)
        with self._lock:
            if self._connected:
                raise BridgeError(
                    "a real drone adapter is already connected; disconnect it first"
                )
            try:
                drone = self.center.get_drone(drone_id)
            except DroneError as exc:
                raise BridgeError(str(exc)) from None
            if drone.get("kind") == "simulator":
                raise BridgeError(
                    "the real-drone bridge only connects real drones; simulator drones fly locally"
                )
            adapter_name = type(adapter).__name__[:60] or "adapter"
            connect_fn = getattr(adapter, "connect", None)
            if callable(connect_fn):
                try:
                    connect_fn()
                except Exception as exc:  # noqa: BLE001 - adapter text is untrusted
                    detail = _clean(
                        "the drone adapter could not connect: "
                        + (str(exc) or type(exc).__name__),
                        200,
                    )
                    self._close_quietly(adapter)
                    self._last_error = detail
                    self._record_connect_failure(drone["id"], adapter_name, detail)
                    raise BridgeError(detail) from None
            now = self._now()
            poll = read_adapter_telemetry(adapter, now, self.telemetry_max_age_s)
            reason = ""
            if poll["problem"]:
                reason = "the adapter telemetry is not usable: " + poll["detail"]
            elif poll["link_ok"] is not True:
                reason = "the drone control link is down; the bridge did not connect"
            if reason:
                self._close_quietly(adapter)
                detail = _clean(reason, 200)
                self._last_error = detail
                self._telemetry = poll["reading"]
                self._telemetry_problem = poll["problem"] or "link_lost"
                self._telemetry_detail = poll["detail"] or detail
                self._record_connect_failure(drone["id"], adapter_name, detail)
                raise BridgeError(detail)
            reading = poll["reading"]
            self._adapter = adapter
            self._adapter_name = adapter_name
            self._connected = True
            self._drone_id = drone["id"]
            self._drone_name = str(drone.get("name") or "")
            self._drone_kind = str(drone.get("kind") or "")
            self._mission_id = ""
            self._telemetry = reading
            self._telemetry_problem = ""
            self._telemetry_detail = ""
            self._telemetry_read_at = now
            self._model = self._empty_model()
            self._command = self._empty_command()
            self._last_error = ""
            self.watchdog = self._new_watchdog()
            detail = (
                f"connected to {adapter_name}; link up, battery "
                f"{float(reading['battery_percent']):.1f}%, GPS {int(reading['gps_satellites'])}"
            )
            self._event_locked("connected", detail, ok=True)
            self._log_center_locked("bridge_connected", detail, ok=True)
            return self.status()

    def _record_connect_failure(
        self, drone_id: str, adapter_name: str, detail: str
    ) -> None:
        self._event_locked("connect_failed", detail, ok=False)
        try:
            self.center.log_event(
                drone_id,
                "bridge_connect_failed",
                detail,
                ok=False,
                mode="bridge",
            )
        except Exception:  # noqa: BLE001 - the drone log is best effort only
            return

    def disconnect(self, *, confirm: bool = False) -> Dict[str, Any]:
        """Close the adapter.  A live watch needs ``confirm=True`` to disconnect."""
        with self._lock:
            if not self._connected or self._adapter is None:
                raise BridgeError("no real drone adapter is connected")
            if self._mission_id and confirm is not True:
                raise BridgeError(
                    "the drone is still under watchdog watch; wait for it to land "
                    "and reset, or pass confirm=True to disconnect anyway"
                )
            adapter = self._adapter
            close_error = self._close_quietly(adapter)
            detail = "disconnected from " + self._adapter_name
            if close_error:
                detail += "; " + close_error
                self._last_error = close_error
            self._event_locked("disconnected", detail, ok=not close_error)
            self._log_center_locked("bridge_disconnected", detail, ok=not close_error)
            self._adapter = None
            self._connected = False
            self._mission_id = ""
            self._command["pending"] = ""
            return self.status()

    # -- commands --------------------------------------------------------
    def _deliver_locked(
        self, action: str, cause: str, detail: str, *, now: float
    ) -> Dict[str, Any]:
        """Send one watchdog action to the adapter and record the result."""
        payload = {
            "cause": _clean(cause, 60),
            "detail": _clean(detail, 200),
            "drone_id": self._drone_id,
            "mission_id": self._mission_id,
        }
        sent, raw_result, error = _send_command(self._adapter, action, payload)
        self._command["last_action"] = action
        self._command["sent"] = sent
        self._command["attempts"] = int(self._command.get("attempts") or 0) + 1
        self._command["error"] = error
        if sent:
            self._command["pending"] = ""
            self._last_error = ""
            text = f"{action} sent ({cause}): {detail}"
            self._event_locked("command_sent", text, ok=True)
            self._log_center_locked("bridge_" + action, text, ok=True)
            return {
                "action": action,
                "sent": True,
                "error": "",
                "result": raw_result,
                "at": now,
                "attempts": self._command["attempts"],
            }
        self._last_error = error
        failure_text = f"{action} command failed: {error}"
        self._event_locked("command_failed", failure_text, ok=False)
        self._log_center_locked("bridge_command_failed", failure_text, ok=False)
        if action == "hold":
            # A hold that cannot be sent falls back to return home at once.
            forced = self.watchdog.force_return_home(
                "hold_failed",
                "the hold command failed: " + error,
                now=now,
                escalated=True,
            )
            if forced is not None:
                fallback = self._deliver_locked(
                    "return_home", forced["cause"], forced["detail"], now=now
                )
                fallback["fallback"] = True
                fallback["hold_error"] = error
                return fallback
        self._command["pending"] = action
        return {
            "action": action,
            "sent": False,
            "error": error,
            "result": raw_result,
            "at": now,
            "attempts": self._command["attempts"],
        }

    def _arm_watch_locked(self, mission: Dict[str, Any]) -> str:
        """Put a delivered mission under watchdog watch and record it."""
        self._mission_id = mission["id"]
        self._command = self._empty_command()
        self._command["last_action"] = "mission"
        self._command["sent"] = True
        self._command["attempts"] = 1
        self._model = self._empty_model()
        detail = (
            f"mission {mission['id']} sent to {self._adapter_name}; "
            "the watchdog is watching"
        )
        self._event_locked("mission_sent", detail, ok=True)
        self._log_center_locked(
            "bridge_mission_sent", detail, ok=True, mission_id=mission["id"]
        )
        return detail

    def _report_failure_locked(
        self, mission: Dict[str, Any], detail: str
    ) -> Dict[str, Any]:
        """Arm the watch after handoff even when the autopilot report failed."""
        self._arm_watch_locked(mission)
        self._last_error = detail
        self._event_locked("bookkeeping_failed", detail, ok=False)
        return {
            "ok": True,
            "mode": "adapter",
            "bridge": True,
            "mission_id": mission["id"],
            "bookkeeping_error": detail,
            "watchdog": self.watchdog.status(),
            "message": (
                "Mission sent to the real drone adapter; the watchdog is watching. "
                "The autopilot report could not be saved: " + detail
            ),
        }

    def send_mission(
        self,
        mission_id: Any,
        *,
        confirm: bool = False,
        task_data: Any = "",
        surroundings: Any = None,
    ) -> Dict[str, Any]:
        """Preflight a mission with live adapter telemetry and send it, with confirmation."""
        if confirm is not True:
            raise BridgeError(
                "sending a mission to a real drone needs explicit confirmation (confirm=True)"
            )
        with self._lock:
            if not self._connected or self._adapter is None:
                raise BridgeError("connect a real drone adapter first")
            if self.watchdog.state != "watching":
                raise BridgeError(
                    "the watchdog is holding or returning home; reset the bridge after the drone is safe"
                )
            if self._mission_id:
                raise BridgeError(
                    "a mission is already under watchdog watch; reset the bridge first"
                )
            try:
                mission = self.center.get_mission(mission_id)
            except DroneError as exc:
                raise BridgeError(str(exc)) from None
            if mission.get("drone_id") != self._drone_id:
                raise BridgeError("the mission belongs to a different drone")
            now = self._now()
            poll = read_adapter_telemetry(self._adapter, now, self.telemetry_max_age_s)
            self._telemetry = poll["reading"]
            self._telemetry_problem = poll["problem"]
            self._telemetry_detail = poll["detail"]
            self._telemetry_read_at = now
            blocked = ""
            if poll["problem"]:
                blocked = "the adapter telemetry is not usable: " + poll["detail"]
            elif poll["link_ok"] is not True:
                blocked = "the drone control link is down; the mission was not sent"
            if blocked:
                detail = _clean(blocked, 200)
                self._last_error = detail
                self._event_locked("mission_blocked", detail, ok=False)
                self._log_center_locked(
                    "bridge_mission_blocked", detail, ok=False, mission_id=mission["id"]
                )
                raise BridgeError(detail)
            reading = poll["reading"]
            try:
                preflight = self.center.preflight(
                    mission["id"], telemetry_override=preflight_inputs(reading)
                )
            except DroneError as exc:
                raise BridgeError(str(exc)) from None
            if not preflight.get("ok"):
                detail = "preflight checks failed; the mission was not sent"
                self._event_locked("mission_blocked", detail, ok=False)
                self._log_center_locked(
                    "bridge_mission_blocked", detail, ok=False, mission_id=mission["id"]
                )
                return {
                    "ok": False,
                    "mode": "blocked",
                    "bridge": True,
                    "mission_id": mission["id"],
                    "preflight": preflight,
                    "watchdog": self.watchdog.status(),
                    "message": "Preflight checks failed; the mission was not sent.",
                }
            adapter = self._adapter
            delivered = {"done": False}

            def deliver(snapshot: Dict[str, Any]) -> Any:
                ok, result, error = _send_command(adapter, "mission", snapshot)
                if not ok:
                    raise BridgeError("the adapter refused the mission: " + error)
                delivered["done"] = True
                return result

            try:
                result = self.autopilot.auto_fly_mission(
                    mission["id"],
                    confirm=True,
                    adapter=deliver,
                    telemetry=preflight_inputs(reading),
                    task_data=task_data,
                    surroundings=surroundings,
                )
            except Exception as exc:  # noqa: BLE001 - untrusted adapter and report errors
                if delivered["done"]:
                    # The adapter has the mission: arm the watch before anything else.
                    return self._report_failure_locked(
                        mission, _clean(str(exc) or type(exc).__name__, 200)
                    )
                if isinstance(exc, DroneAutopilotError):
                    detail = _clean(str(exc), 240)
                else:
                    detail = _clean(
                        "the mission could not be sent: "
                        + (str(exc) or type(exc).__name__),
                        240,
                    )
                self._last_error = detail
                self._event_locked("mission_failed", detail, ok=False)
                raise BridgeError(detail) from None
            if not isinstance(result, dict) or not result.get("ok"):
                if delivered["done"]:
                    return self._report_failure_locked(
                        mission, "the autopilot returned no usable mission result"
                    )
                if not isinstance(result, dict):
                    raise BridgeError("the autopilot returned no mission result")
                out = copy.deepcopy(result)
                out["bridge"] = True
                detail = str(out.get("message") or "preflight blocked the mission")
                self._event_locked("mission_blocked", detail, ok=False)
                out["message"] = "Preflight checks failed; the mission was not sent."
                out["watchdog"] = self.watchdog.status()
                return out
            out = copy.deepcopy(result)
            out["bridge"] = True
            self._arm_watch_locked(mission)
            out["watchdog"] = self.watchdog.status()
            out["message"] = "Mission sent to the real drone adapter; the watchdog is watching."
            return out

    # -- watchdog checks -------------------------------------------------
    def tick(
        self,
        *,
        provider: Any = None,
        task_data: Any = "",
        surroundings: Any = None,
    ) -> Dict[str, Any]:
        """Run one watchdog check against live adapter telemetry.

        A healthy check sends nothing.  A telemetry or model fault sends
        ``hold`` first and ``return_home`` if the fault persists for
        ``hold_grace_s``.  A lost link or a fixed safety limit sends
        ``return_home`` at once.  The model is asked to supervise only while
        the watchdog is still watching and a mission is under watch.

        Call this on a timer; the bridge starts no background thread.  The
        model call runs outside the state lock, so an operator ``hold()`` or
        ``return_home()`` from another thread is sent at once and wins over
        the model decision.
        """
        if provider is not None and not (
            callable(getattr(provider, "chat", None)) or callable(provider)
        ):
            raise BridgeError("provider must be a local model provider or None")
        with self._tick_lock:
            with self._lock:
                if not self._connected or self._adapter is None:
                    raise BridgeError("connect a real drone adapter first")
                adapter = self._adapter
                now = self._now()
                previous_problem = self._telemetry_problem
                poll = read_adapter_telemetry(adapter, now, self.telemetry_max_age_s)
                self._telemetry = poll["reading"]
                self._telemetry_problem = poll["problem"]
                self._telemetry_detail = poll["detail"]
                self._telemetry_read_at = now
                reading = poll["reading"]
                if self._telemetry_problem and self._telemetry_problem != previous_problem:
                    self._event_locked(
                        "telemetry_problem",
                        self._telemetry_problem + ": " + self._telemetry_detail,
                        ok=False,
                    )
                elif previous_problem and not self._telemetry_problem:
                    self._event_locked("telemetry_ok", "telemetry is usable again", ok=True)
                mission_id = self._mission_id
                mission: Optional[Dict[str, Any]] = None
                fixed_stop = ""
                fixed_detail = ""
                if mission_id:
                    try:
                        mission = self.center.get_mission(mission_id)
                    except DroneError as exc:
                        mission = None
                        self._last_error = _clean(str(exc), 240)
                    if mission is None:
                        fixed_stop = "mission_missing"
                        fixed_detail = "the watched mission could not be read"
                    elif reading is not None and not self._telemetry_problem:
                        try:
                            fence = mission.get("geofence") or {}
                            radius = float(fence.get("radius_m") or 0.0)
                            speed = float(mission.get("speed_mps") or 5.0)
                            safety = DroneAutopilot._safety_stop(
                                link_ok=bool(reading["link_ok"]),
                                satellites=int(reading["gps_satellites"]),
                                home_set=bool(reading["home_set"]),
                                battery=float(reading["battery_percent"]),
                                home_m=float(reading["distance_m"]),
                                remaining_m=0.0,
                                radius=radius,
                                speed=speed,
                            )
                        except (TypeError, ValueError):
                            safety = (
                                "telemetry_invalid",
                                "the flight readings could not be checked",
                            )
                        if safety is not None:
                            fixed_stop, fixed_detail = safety
                supervise: Optional[Dict[str, Any]] = None
                if (
                    provider is not None
                    and mission is not None
                    and reading is not None
                    and not self._telemetry_problem
                    and self.watchdog.state == "watching"
                    and not fixed_stop
                ):
                    supervise = {
                        "mission_id": mission["id"],
                        "reading": dict(reading),
                    }
            # The model call runs outside the state lock, so an operator stop
            # from another thread is sent at once and wins over this decision.
            model = self._empty_model()
            model_ok: Optional[bool] = None
            model_detail = ""
            if supervise is not None and provider is not None:
                try:
                    decision = self.autopilot.supervise_flight(
                        self._drone_id,
                        supervise["mission_id"],
                        provider=provider,
                        reading=supervise["reading"],
                        task_data=task_data,
                        surroundings=surroundings,
                    )
                except Exception as exc:  # noqa: BLE001 - a model fault is a watchdog fault
                    model_ok = False
                    model_detail = _clean(str(exc) or type(exc).__name__, 200)
                    model.update(used=True, ok=False, detail=model_detail)
                else:
                    model_ok = True
                    model.update(
                        used=True,
                        ok=True,
                        action=str(decision.get("action") or ""),
                        reason=str(decision.get("reason") or "")[:160],
                        note=str(decision.get("note") or "")[:240],
                    )
            with self._lock:
                if not self._connected or self._adapter is not adapter:
                    raise BridgeError(
                        "the bridge was disconnected during the watchdog check"
                    )
                if supervise is not None:
                    if (
                        self._mission_id != supervise["mission_id"]
                        or self.watchdog.state != "watching"
                    ):
                        # An operator hold, return home, or reset ran during the
                        # model call; keep that state and drop the stale decision.
                        model = self._empty_model()
                        model_ok = None
                        model_detail = ""
                    elif model_ok is False:
                        self._event_locked("model_failed", model_detail, ok=False)
                self._model = model
                result: Dict[str, Any] = {
                    "ok": True,
                    "watch": bool(self._mission_id),
                    "action": None,
                    "decision": None,
                    "command": None,
                    "telemetry": copy.deepcopy(reading),
                    "telemetry_problem": self._telemetry_problem,
                    "telemetry_detail": self._telemetry_detail,
                    "model": copy.deepcopy(self._model),
                    "watchdog": self.watchdog.status(),
                }
                decision = None
                if self._mission_id or self.watchdog.state != "watching":
                    link_ok: Optional[bool] = None
                    if not self._telemetry_problem and reading is not None:
                        link_ok = bool(reading.get("link_ok"))
                    decision = self.watchdog.evaluate(
                        now=now,
                        link_ok=link_ok,
                        telemetry_problem=self._telemetry_problem,
                        telemetry_detail=self._telemetry_detail,
                        model_ok=model_ok,
                        model_detail=model_detail,
                        safety_stop=fixed_stop,
                        safety_detail=fixed_detail,
                    )
                # Log and send the decision under the same lock hold that
                # computed it, so an operator hold or return home from another
                # thread cannot be overwritten by a stale watchdog command.
                action: Optional[str] = None
                command_result: Optional[Dict[str, Any]] = None
                if decision is not None:
                    status = self.watchdog.status()
                    if (
                        status.get("state") != decision.get("action")
                        or status.get("cause") != decision.get("cause")
                    ):
                        # The watchdog state changed after the decision was
                        # computed; keep the newer state and send nothing.
                        decision = None
                    else:
                        self._event_locked(
                            "watchdog_" + decision["action"],
                            f"{decision['cause']}: {decision['detail']}",
                            ok=False,
                        )
                        command_result = self._deliver_locked(
                            decision["action"],
                            decision["cause"],
                            decision["detail"],
                            now=now,
                        )
                        action = command_result["action"]
                        if command_result.get("fallback"):
                            result["decision"] = {
                                "action": "return_home",
                                "cause": "hold_failed",
                                "detail": _clean(
                                    "the hold command failed: "
                                    + str(command_result.get("hold_error") or ""),
                                    200,
                                ),
                                "escalated": True,
                            }
                        else:
                            result["decision"] = decision
                if decision is None:
                    if (
                        model.get("ok") is True
                        and model.get("action") == "return_home"
                        and self.watchdog.state == "watching"
                    ):
                        reason = (
                            model.get("reason")
                            or "the local model chose to return home"
                        )
                        forced = self.watchdog.force_return_home(
                            "ai_return_home", reason, now=now, escalated=False
                        )
                        if forced is not None:
                            self._event_locked(
                                "ai_return_home", forced["detail"], ok=True
                            )
                            command_result = self._deliver_locked(
                                "return_home",
                                forced["cause"],
                                forced["detail"],
                                now=now,
                            )
                            action = command_result["action"]
                            result["decision"] = forced
                    elif self._command.get("pending") == "return_home":
                        # Keep trying to deliver a failed return-home command.
                        watchdog_status = self.watchdog.status()
                        command_result = self._deliver_locked(
                            "return_home",
                            str(watchdog_status.get("cause") or "return_home"),
                            str(watchdog_status.get("detail") or "returning home"),
                            now=now,
                        )
                        action = command_result["action"]
                result["action"] = action
                result["command"] = command_result
                result["model"] = copy.deepcopy(self._model)
                result["watchdog"] = self.watchdog.status()
                return result

    # -- operator actions ------------------------------------------------
    def hold(self, reason: Any = "") -> Dict[str, Any]:
        """Send an explicit hold command (stop the route and hover)."""
        with self._lock:
            if not self._connected or self._adapter is None:
                raise BridgeError("connect a real drone adapter first")
            now = self._now()
            detail = _clean(reason or "the operator asked the drone to hold", 200)
            forced = self.watchdog.force_hold("operator_hold", detail, now=now)
            if forced is None:
                if self.watchdog.state == "return_home":
                    raise BridgeError("the drone is already returning home")
                return {
                    "ok": True,
                    "action": None,
                    "command": None,
                    "watchdog": self.watchdog.status(),
                    "message": "the drone is already holding",
                }
            self._event_locked("operator_hold", detail, ok=True)
            command = self._deliver_locked("hold", forced["cause"], forced["detail"], now=now)
            if command.get("fallback"):
                message = (
                    "the hold command failed; return home sent to the drone adapter"
                    if command.get("sent")
                    else "the hold command failed; the return home fallback also failed"
                )
            elif command.get("sent"):
                message = "hold sent to the drone adapter"
            else:
                message = "the hold command failed"
            return {
                "ok": bool(command.get("sent")),
                "action": command["action"],
                "command": command,
                "watchdog": self.watchdog.status(),
                "message": message,
            }

    def return_home(self, reason: Any = "") -> Dict[str, Any]:
        """Send an explicit return-home command (stop the route and fly home)."""
        with self._lock:
            if not self._connected or self._adapter is None:
                raise BridgeError("connect a real drone adapter first")
            now = self._now()
            detail = _clean(reason or "the operator asked the drone to return home", 200)
            forced = self.watchdog.force_return_home(
                "operator_return_home", detail, now=now, escalated=False
            )
            if forced is None and self._command.get("pending") != "return_home":
                return {
                    "ok": True,
                    "action": None,
                    "command": None,
                    "watchdog": self.watchdog.status(),
                    "message": "the drone is already returning home",
                }
            watchdog_status = self.watchdog.status()
            cause = forced["cause"] if forced is not None else str(watchdog_status.get("cause") or "return_home")
            why = forced["detail"] if forced is not None else str(watchdog_status.get("detail") or detail)
            self._event_locked("operator_return_home", why, ok=True)
            command = self._deliver_locked("return_home", cause, why, now=now)
            return {
                "ok": bool(command.get("sent")),
                "action": "return_home",
                "command": command,
                "watchdog": self.watchdog.status(),
                "message": (
                    "return home sent to the drone adapter"
                    if command.get("sent")
                    else "the return home command failed; the watchdog will retry on the next check"
                ),
            }

    def reset(self, *, confirm: bool = False) -> Dict[str, Any]:
        """Re-arm the watchdog and clear the watched mission after a safe landing."""
        if confirm is not True:
            raise BridgeError("resetting the bridge needs explicit confirmation (confirm=True)")
        with self._lock:
            if not self._connected or self._adapter is None:
                raise BridgeError("connect a real drone adapter first")
            now = self._now()
            self._mission_id = ""
            self._model = self._empty_model()
            self._command = self._empty_command()
            self._last_error = ""
            self.watchdog.reset(now=now)
            detail = "the bridge was reset by the operator; the watchdog is watching again"
            self._event_locked("reset", detail, ok=True)
            self._log_center_locked("bridge_reset", detail, ok=True)
            return self.status()


__all__ = [
    "ALLOWED_SEND_ACTIONS",
    "BridgeError",
    "DEFAULT_HOLD_GRACE_S",
    "DEFAULT_TELEMETRY_MAX_AGE_S",
    "DroneBridge",
    "DroneWatchdog",
    "MAX_BRIDGE_EVENTS",
    "MAX_HOLD_GRACE_S",
    "MAX_TELEMETRY_MAX_AGE_S",
    "MAX_WATCHDOG_EVENTS",
    "MIN_HOLD_GRACE_S",
    "MIN_TELEMETRY_MAX_AGE_S",
    "REQUIRED_TELEMETRY_FIELDS",
    "read_adapter_telemetry",
]
