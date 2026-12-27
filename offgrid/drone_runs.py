"""Live run control for local AI auto-fly flights.

The Command Center can run auto-fly as one synchronous request, but that hides
the flight until it ends and gives the user no way to stop it.  This module
runs the same :meth:`DroneAutopilot.auto_fly_mission` call in a background
thread so the page can follow progress events and ask the flight to stop and
return home.

Everything here is local and bounded: no network, no cloud calls, and the run
records stay in memory only for the life of the process.
"""

from __future__ import annotations

import copy
import json
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Mapping, Optional

from .security_center import redact_secrets

MAX_RUNS = 10
MAX_EVENTS = 40
MAX_EVENT_CHARS = 4000
BODY_KEYS = ("replies", "task_data", "surroundings", "telemetry")
_AUDIO_KEYS = ("audio", "audio_base64")


class DroneRunError(ValueError):
    """A live auto-fly run request was refused with a reason."""


def _strip_audio(value: Any) -> Any:
    """Return a deep copy without raw audio payloads."""
    if isinstance(value, Mapping):
        return {
            str(key): _strip_audio(item)
            for key, item in value.items()
            if str(key) not in _AUDIO_KEYS
        }
    if isinstance(value, (list, tuple)):
        return [_strip_audio(item) for item in value]
    return copy.deepcopy(value)


def _trim_event(event: Any) -> Dict[str, Any]:
    """Keep a small, safe copy of a progress event."""
    if isinstance(event, Mapping):
        cleaned = _strip_audio(dict(event))
    else:
        cleaned = {"event": "update", "detail": str(event)[:300]}
    try:
        encoded = json.dumps(cleaned, ensure_ascii=False, default=str, sort_keys=True)
    except (TypeError, ValueError):
        return {"event": str(cleaned.get("event") or "update")[:40], "truncated": True}
    if len(encoded) > MAX_EVENT_CHARS:
        small: Dict[str, Any] = {
            "event": str(cleaned.get("event") or "update")[:40],
            "truncated": True,
        }
        for key in ("steps_count", "battery_percent", "stop", "status"):
            if key in cleaned and isinstance(cleaned[key], (str, int, float, bool)):
                small[key] = cleaned[key]
        return small
    return cleaned


class DroneRunRegistry:
    """Thread-safe in-memory registry of live auto-fly runs."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.time,
        max_runs: int = MAX_RUNS,
    ) -> None:
        self.clock = clock
        try:
            self.max_runs = max(1, min(int(max_runs), 50))
        except (TypeError, ValueError):
            self.max_runs = MAX_RUNS
        self._lock = threading.RLock()
        self._runs: List[Dict[str, Any]] = []
        self._events: Dict[str, threading.Event] = {}

    def _now(self) -> float:
        try:
            return float(self.clock())
        except (TypeError, ValueError):
            return time.time()

    def _find(self, run_id: str) -> Optional[Dict[str, Any]]:
        for record in self._runs:
            if record.get("run_id") == run_id:
                return record
        return None

    def _active_record(self) -> Optional[Dict[str, Any]]:
        for record in self._runs:
            if record.get("state") == "running":
                return record
        return None

    def _trim_history_locked(self) -> None:
        while len(self._runs) > self.max_runs:
            drop_index = None
            for index, record in enumerate(self._runs):
                if record.get("state") != "running":
                    drop_index = index
                    break
            if drop_index is None:
                break
            dropped = self._runs.pop(drop_index)
            self._events.pop(str(dropped.get("run_id") or ""), None)

    def active(self) -> bool:
        with self._lock:
            return self._active_record() is not None

    def latest(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            if not self._runs:
                return None
            return copy.deepcopy(self._runs[-1])

    def status(self, run_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Return the latest run, or a specific run by id."""
        with self._lock:
            if run_id is None:
                if not self._runs:
                    return None
                return copy.deepcopy(self._runs[-1])
            if not isinstance(run_id, str) or not run_id.strip():
                raise DroneRunError("a run id is required")
            record = self._find(run_id.strip())
            if record is None:
                raise DroneRunError("run not found")
            return copy.deepcopy(record)

    def stop(self, run_id: Optional[str] = None) -> Dict[str, Any]:
        """Ask the active run (or a given run id) to return home now."""
        with self._lock:
            if run_id is None:
                record = self._active_record()
                if record is None:
                    raise DroneRunError("no AI auto-fly run is active")
            else:
                if not isinstance(run_id, str) or not run_id.strip():
                    raise DroneRunError("a run id is required")
                record = self._find(run_id.strip())
                if record is None:
                    raise DroneRunError("run not found")
                if record.get("state") != "running":
                    raise DroneRunError("that run already finished")
            event = self._events.get(str(record.get("run_id") or ""))
            if event is None:
                raise DroneRunError("no AI auto-fly run is active")
            event.set()
            record["stopped"] = True
            return copy.deepcopy(record)

    def start(
        self,
        autopilot: Any,
        mission_id: Any,
        *,
        body: Optional[Mapping[str, Any]] = None,
        provider: Any = None,
    ) -> Dict[str, Any]:
        """Start one auto-fly run in a background thread and return its record."""
        if not isinstance(mission_id, str) or not mission_id.strip():
            raise DroneRunError("mission_id is required")
        if body is not None and not isinstance(body, Mapping):
            raise DroneRunError("body must be an object")
        kwargs: Dict[str, Any] = {}
        if isinstance(body, Mapping):
            for key in BODY_KEYS:
                if body.get(key) is not None:
                    kwargs[key] = copy.deepcopy(body.get(key))
        with self._lock:
            if self._active_record() is not None:
                raise DroneRunError(
                    "AI auto-fly is already running; wait for it to finish"
                )
            run_id = "run-" + uuid.uuid4().hex[:12]
            record: Dict[str, Any] = {
                "run_id": run_id,
                "mission_id": mission_id.strip()[:80],
                "state": "running",
                "started_at": self._now(),
                "finished_at": None,
                "stopped": False,
                "events": [],
                "result": None,
                "error": None,
                "ok": None,
            }
            stop_event = threading.Event()
            self._runs.append(record)
            self._events[run_id] = stop_event
            self._trim_history_locked()

            def record_event(event: Any) -> None:
                trimmed = _trim_event(event)
                with self._lock:
                    if record.get("state") != "running":
                        return
                    events = record.setdefault("events", [])
                    events.append(trimmed)
                    if len(events) > MAX_EVENTS:
                        del events[: len(events) - MAX_EVENTS]

            def worker() -> None:
                result: Any = None
                failed: Optional[str] = None
                try:
                    result = autopilot.auto_fly_mission(
                        record["mission_id"],
                        confirm=False,
                        provider=provider,
                        progress=record_event,
                        stop=stop_event.is_set,
                        **kwargs,
                    )
                except Exception as exc:  # noqa: BLE001 - report the failure to the page
                    failed = redact_secrets(str(exc), 300) or "the auto-fly run failed"
                with self._lock:
                    try:
                        if failed is not None:
                            record["state"] = "failed"
                            record["ok"] = False
                            record["error"] = failed
                        elif isinstance(result, dict):
                            clean = _strip_audio(result)
                            record["result"] = clean
                            record["ok"] = bool(clean.get("ok"))
                            record["state"] = "finished"
                        else:
                            record["result"] = {
                                "ok": False,
                                "message": "the autopilot returned no result",
                            }
                            record["ok"] = False
                            record["state"] = "finished"
                    finally:
                        record["finished_at"] = self._now()

            thread = threading.Thread(
                target=worker, name="offgrid-drone-" + run_id, daemon=True
            )
            try:
                thread.start()
            except Exception as exc:  # noqa: BLE001 - very rare thread start failure
                record["state"] = "failed"
                record["ok"] = False
                record["error"] = redact_secrets(
                    "the auto-fly run could not start: " + str(exc), 300
                )
                record["finished_at"] = self._now()
            return copy.deepcopy(record)


__all__ = ["DroneRunError", "DroneRunRegistry"]
