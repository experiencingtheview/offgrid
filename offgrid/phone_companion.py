"""Phone companion backend: local mode, alerts, report, talk and mesh fallback.

Everything here runs on the hub computer and stays on the local network.  The
companion has no account and no cloud service.  When the phone is away from the
local network, unacknowledged warning and critical alerts can be queued to the
convoy radio bridge (Meshtastic) and to the sealed encrypted phone link
(companion_link).  OffGrid does not claim that real radio hardware delivered a
message, and the sealed relay only confirms that the relay accepted a packet;
the bridge is local and delivery is not confirmed.
"""

from __future__ import annotations

import re
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .companion_apps import ChecklistError, ChecklistStore
from .devices import DeviceError, DeviceManager
from .field_convoy import Convoy, ConvoyError
from .field_digest import FieldLogError, digest
from .private_state import (
    iso_stamp,
    parse_iso_stamp,
    read_private_json,
    safe_state_path,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid"
STATE_FILENAME = "phone-companion.json"
SCHEMA_VERSION = 1
LEVELS = ("notice", "warning", "critical")
MODES = ("home", "leaving")
MODE_LABELS = {"home": "Home", "leaving": "Leaving"}
SAFE_CONTROL_KINDS = ("light", "switch", "fan")
MAX_ALERTS = 100
MAX_TALKS = 20
MAX_HISTORY = 50
MAX_FALLBACK_PER_RUN = 3
DEFAULT_REPORT_TIME = "21:00"
DEFAULT_FALLBACK_DELAY = 120
FALLBACK_NOTE = (
    "Meshtastic fallback queues unacknowledged alerts through the paired convoy "
    "radio bridge when the phone is off the local network. OffGrid does not "
    "test real radio hardware and does not confirm delivery."
)
PRIVACY_NOTE = (
    "This page stays on your local network. No account, cloud service or "
    "telemetry is used."
)


class CompanionError(ValueError):
    """A companion request that the phone page can explain."""


def _clean(value: Any, limit: int) -> str:
    return " ".join(str(value if value is not None else "").split())[:limit]


def _display_value(value: Any) -> str:
    if isinstance(value, bool):
        return "On" if value else "Off"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:.3f}".rstrip("0").rstrip(".")
    if value is None:
        return ""
    return _clean(value, 80)


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "mode": "home",
        "mode_changed_at": "",
        "mode_history": [],
        "alerts": [],
        "talks": [],
        "report": {
            "last": None,
            "schedule": DEFAULT_REPORT_TIME,
            "history": [],
        },
        "fallback": {
            "enabled": False,
            "delay_seconds": DEFAULT_FALLBACK_DELAY,
        },
        "link_marked": [],
        "updated_at": "",
    }


def _normalize_alert(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    level = str(raw.get("level") or "notice").strip().lower()
    if level not in LEVELS:
        level = "notice"
    ident = _clean(raw.get("id"), 60)
    if not ident:
        return None
    mesh = raw.get("mesh")
    mesh_clean: Dict[str, str] = {}
    if isinstance(mesh, Mapping) and mesh.get("status"):
        mesh_clean = {
            "status": _clean(mesh.get("status"), 30),
            "at": _clean(mesh.get("at"), 40),
            "message_id": _clean(mesh.get("message_id"), 80),
        }
    return {
        "id": ident,
        "level": level,
        "title": _clean(raw.get("title"), 140) or "Alert",
        "body": _clean(raw.get("body"), 400),
        "source": _clean(raw.get("source"), 40) or "companion",
        "key": _clean(raw.get("key"), 80),
        "created_at": _clean(raw.get("created_at"), 40),
        "read": bool(raw.get("read")),
        "ack_at": _clean(raw.get("ack_at"), 40),
        "mesh": mesh_clean,
    }


def _normalize_state(raw: Any) -> Dict[str, Any]:
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    mode = str(raw.get("mode") or "home")
    state["mode"] = mode if mode in MODES else "home"
    state["mode_changed_at"] = _clean(raw.get("mode_changed_at"), 40)
    history = raw.get("mode_history")
    if isinstance(history, list):
        cleaned = []
        for item in history[-MAX_HISTORY:]:
            if not isinstance(item, Mapping):
                continue
            item_mode = str(item.get("mode") or "")
            if item_mode in MODES:
                cleaned.append(
                    {"mode": item_mode, "at": _clean(item.get("at"), 40)}
                )
        state["mode_history"] = cleaned
    alerts = raw.get("alerts")
    if isinstance(alerts, list):
        cleaned_alerts = [
            item for item in (_normalize_alert(entry) for entry in alerts) if item
        ]
        state["alerts"] = cleaned_alerts[-MAX_ALERTS:]
    talks = raw.get("talks")
    if isinstance(talks, list):
        cleaned_talks = []
        for item in talks[-MAX_TALKS:]:
            if not isinstance(item, Mapping):
                continue
            cleaned_talks.append(
                {
                    "at": _clean(item.get("at"), 40),
                    "text": _clean(item.get("text"), 300),
                    "reply": _clean(item.get("reply"), 300),
                }
            )
        state["talks"] = cleaned_talks
    report = raw.get("report")
    if isinstance(report, Mapping):
        schedule = str(report.get("schedule") or DEFAULT_REPORT_TIME)
        if not _valid_hhmm(schedule):
            schedule = DEFAULT_REPORT_TIME
        state["report"]["schedule"] = schedule
        last = report.get("last")
        if isinstance(last, Mapping) and last.get("date"):
            state["report"]["last"] = {
                "date": _clean(last.get("date"), 20),
                "generated_at": _clean(last.get("generated_at"), 40),
                "text": _clean(last.get("text"), 6000),
                "summary": _clean(last.get("summary"), 500),
                "schedule": _clean(last.get("schedule"), 10),
                "scheduled_date": _clean(last.get("scheduled_date"), 20),
            }
        history = report.get("history")
        if isinstance(history, list):
            rows = []
            for item in history[-7:]:
                if isinstance(item, Mapping) and item.get("date"):
                    rows.append(
                        {
                            "date": _clean(item.get("date"), 20),
                            "generated_at": _clean(item.get("generated_at"), 40),
                            "summary": _clean(item.get("summary"), 500),
                        }
                    )
            state["report"]["history"] = rows
    fallback = raw.get("fallback")
    if isinstance(fallback, Mapping):
        state["fallback"]["enabled"] = bool(fallback.get("enabled"))
        try:
            delay = float(fallback.get("delay_seconds", DEFAULT_FALLBACK_DELAY))
            if delay != delay:
                delay = DEFAULT_FALLBACK_DELAY
        except (TypeError, ValueError):
            delay = DEFAULT_FALLBACK_DELAY
        state["fallback"]["delay_seconds"] = max(0.0, min(delay, 86400.0))
    marked = raw.get("link_marked")
    if isinstance(marked, list):
        cleaned_marked: List[str] = []
        for item in marked[-200:]:
            text = _clean(item, 60)
            if text and text not in cleaned_marked:
                cleaned_marked.append(text)
        state["link_marked"] = cleaned_marked
    state["updated_at"] = _clean(raw.get("updated_at"), 40)
    return state


def _valid_hhmm(value: Any) -> bool:
    text = str(value or "")
    match = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", text)
    return bool(match)


class PhoneCompanion:
    """Local companion state and actions for the phone PWA."""

    def __init__(
        self,
        root: Any,
        config: Any = None,
        *,
        clock: Optional[Callable[[], float]] = None,
        apps: Any = None,
        convoy: Any = None,
        link: Any = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.config = config
        self.clock = clock
        self._apps = apps
        self._convoy_instance = convoy
        self._link_instance = link
        self._lock = threading.RLock()
        self._panic_instance: Any = None
        self.path = self.root / STATE_DIRECTORY / STATE_FILENAME

    # -- storage ---------------------------------------------------------
    def _now(self) -> float:
        try:
            value = float(self.clock()) if callable(self.clock) else time.time()
            if value != value:
                value = time.time()
        except Exception:  # noqa: BLE001 - keep timestamps usable
            value = time.time()
        return value

    def _stamp(self) -> str:
        return iso_stamp(self._now())

    def _load(self) -> Dict[str, Any]:
        return _normalize_state(read_private_json(self.root, self.path))

    def _save(self, state: Dict[str, Any]) -> None:
        state["updated_at"] = self._stamp()
        if not safe_state_path(self.root, self.path):
            raise CompanionError("the companion state path is not safe to write")
        write_private_json(
            self.root,
            self.path,
            state,
            error_cls=CompanionError,
            invalid_message="the companion state path is not safe to write",
            failure_prefix="the companion state could not be saved",
        )

    def _app_store(self) -> Any:
        if self._apps is None:
            self._apps = ChecklistStore(self.root, clock=self.clock)
        return self._apps

    def _convoy(self) -> Any:
        if self._convoy_instance is None:
            self._convoy_instance = Convoy(self.root, clock=self.clock)
        return self._convoy_instance

    def companion_link(self) -> Any:
        """Return the sealed encrypted phone link backend (lazy)."""
        if self._link_instance is None:
            from .companion_link import CompanionLink

            self._link_instance = CompanionLink(self.root, clock=self.clock)
        return self._link_instance

    def link_status(self) -> Dict[str, Any]:
        """Public link state for the companion snapshot; never raises."""
        try:
            snapshot = self.companion_link().snapshot()
            if isinstance(snapshot, dict):
                return snapshot
        except Exception as exc:  # noqa: BLE001 - keep the companion page usable
            return {
                "ok": False,
                "paired": False,
                "path": "unknown",
                "message": _clean(f"Encrypted link state is not available: {exc}", 160),
            }
        return {"ok": False, "paired": False, "path": "unknown", "message": ""}

    def update_link(self, lan_up: Any, relay_up: Any) -> Dict[str, Any]:
        """Record the phone's path report and update reconnect state."""
        try:
            return self.companion_link().update_reachability(
                lan_up=lan_up, relay_up=relay_up
            )
        except CompanionError:
            raise
        except Exception as exc:  # noqa: BLE001 - explain a bad report plainly
            raise CompanionError(_clean(str(exc), 240)) from None

    def push_relay(self) -> Dict[str, Any]:
        """Push sealed packets from the local outbox to the alert relay."""
        try:
            result = self.companion_link().push_outbox()
        except Exception as exc:  # noqa: BLE001 - explain a relay problem plainly
            raise CompanionError(_clean(str(exc), 240)) from None
        out = dict(result) if isinstance(result, Mapping) else {}
        out["link"] = self.link_status()
        return out

    def queue_link_alerts(self, *, now: Optional[float] = None) -> Dict[str, Any]:
        """Queue unacknowledged warning and critical alerts when leaving."""
        state = self._load()
        if state["mode"] != "leaving":
            return {
                "ok": True,
                "queued": 0,
                "status": "home",
                "message": "Home mode is on. Alerts stay on the local network.",
            }
        try:
            snapshot = self.companion_link().snapshot(now=now)
        except Exception:  # noqa: BLE001 - no link state is not an error
            snapshot = {}
        if not snapshot.get("paired"):
            return {
                "ok": True,
                "queued": 0,
                "status": "not_paired",
                "message": "Encrypted phone link is not paired yet. Nothing was queued.",
            }
        queued = 0
        existing_marked = [str(item) for item in (state.get("link_marked") or [])]
        marked = set(existing_marked)
        newly_marked: List[str] = []
        for alert in state["alerts"]:
            if alert.get("read") or alert.get("level") not in ("warning", "critical"):
                continue
            ident = str(alert.get("id") or "")
            if not ident or ident in marked:
                continue
            try:
                result = self.companion_link().queue_alert(
                    {
                        "id": alert.get("id"),
                        "level": alert.get("level"),
                        "title": alert.get("title") or "Alert",
                        "body": alert.get("body") or "",
                        "created_at": alert.get("created_at") or "",
                    },
                    now=now,
                )
            except Exception:  # noqa: BLE001 - a link problem must not break alerts
                continue
            if isinstance(result, Mapping) and result.get("ok"):
                marked.add(ident)
                newly_marked.append(ident)
                if not result.get("duplicate"):
                    queued += 1
        if newly_marked:
            live = {str(alert.get("id") or "") for alert in state["alerts"]}
            state["link_marked"] = [
                item for item in existing_marked + newly_marked if item in marked and item in live
            ][-200:]
            self._save(state)
        return {
            "ok": True,
            "queued": queued,
            "status": "queued" if queued else "idle",
            "message": (
                f"Queued {queued} sealed alert(s) for your encrypted phone link."
                if queued
                else "Sealed alert queue is up to date."
            ),
        }

    # -- alerts ----------------------------------------------------------
    def add_alert(
        self,
        level: Any,
        title: Any,
        body: Any = "",
        *,
        source: Any = "companion",
        key: Any = "",
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        chosen_level = str(level or "").strip().lower()
        if chosen_level not in LEVELS:
            raise CompanionError("alert level must be notice, warning or critical")
        clean_title = _clean(title, 140)
        if not clean_title:
            raise CompanionError("write a short alert title first")
        current = float(now) if now is not None else self._now()
        clean_key = _clean(key, 80)
        with self._lock:
            state = self._load()
            if clean_key:
                for existing in state["alerts"]:
                    if existing.get("key") == clean_key and not existing.get("read"):
                        answer = dict(existing)
                        answer["duplicate"] = True
                        return answer
            alert = {
                "id": "alert-" + secrets.token_hex(6),
                "level": chosen_level,
                "title": clean_title,
                "body": _clean(body, 400),
                "source": _clean(source, 40) or "companion",
                "key": clean_key,
                "created_at": iso_stamp(current),
                "read": False,
                "ack_at": "",
                "mesh": {},
            }
            state["alerts"].append(alert)
            state["alerts"] = state["alerts"][-MAX_ALERTS:]
            self._save(state)
            if state["mode"] == "leaving" and alert["level"] in ("warning", "critical"):
                try:
                    self.queue_link_alerts()
                except Exception:  # noqa: BLE001 - relay queue must not break alerts
                    pass
            return dict(alert)

    def _alert_list(self, state: Mapping[str, Any]) -> List[Dict[str, Any]]:
        return [dict(item) for item in reversed(state.get("alerts") or [])]

    def ack(self, alert_id: Any) -> Dict[str, Any]:
        wanted = _clean(alert_id, 60)
        with self._lock:
            state = self._load()
            for alert in state["alerts"]:
                if alert["id"] == wanted:
                    alert["read"] = True
                    alert["ack_at"] = self._stamp()
                    self._save(state)
                    return {
                        "ok": True,
                        "id": wanted,
                        "alert": dict(alert),
                        "message": "Alert marked as seen.",
                    }
            raise CompanionError("That alert was not found.")

    # -- mode ------------------------------------------------------------
    def set_mode(self, mode: Any) -> Dict[str, Any]:
        chosen = str(mode or "").strip().lower()
        if chosen not in MODES:
            raise CompanionError("Mode must be home or leaving.")
        with self._lock:
            state = self._load()
            changed = state["mode"] != chosen or not state["mode_changed_at"]
            if changed:
                stamp = self._stamp()
                state["mode"] = chosen
                state["mode_changed_at"] = stamp
                state["mode_history"].append({"mode": chosen, "at": stamp})
                state["mode_history"] = state["mode_history"][-MAX_HISTORY:]
                self._save(state)
            fallback = self.meshtastic_status()
            link_paired = bool(self.link_status().get("paired"))
            if chosen == "leaving":
                if fallback["enabled"] and fallback["ready"]:
                    message = (
                        "Leaving mode is on. Unacknowledged alerts will also go to "
                        "your Meshtastic convoy bridge."
                    )
                    if link_paired:
                        message += " They also queue for your encrypted phone link."
                elif link_paired:
                    message = (
                        "Leaving mode is on. Unacknowledged alerts queue for your "
                        "encrypted phone link. Meshtastic fallback is not ready."
                    )
                else:
                    message = (
                        "Leaving mode is on. Meshtastic fallback is not ready, so "
                        "alerts stay on the local network only."
                    )
            else:
                message = "Home mode is on. Alerts stay on the local network."
            return {
                "ok": True,
                "mode": chosen,
                "mode_label": MODE_LABELS[chosen],
                "changed": changed,
                "alert_fallback": fallback,
                "message": message,
            }

    # -- home readings ---------------------------------------------------
    def _loaded_manager(self) -> Any:
        manager = DeviceManager(self.root, self.config)
        manager.load()
        return manager

    def home_status(self) -> Dict[str, Any]:
        try:
            manager = self._loaded_manager()
        except Exception as exc:  # noqa: BLE001 - show a plain problem
            return {
                "connected": False,
                "device_count": 0,
                "reading_count": 0,
                "failed": 0,
                "readings": [],
                "message": _clean(f"OffGrid could not read the home setup: {exc}", 200),
            }
        if not manager.devices:
            return {
                "connected": False,
                "device_count": 0,
                "reading_count": 0,
                "failed": 0,
                "readings": [],
                "message": "No home devices are connected yet. Use the guided setup first.",
            }
        try:
            results = manager.read()
        except Exception as exc:  # noqa: BLE001 - show a plain problem
            results = []
            failure = _clean(str(exc), 160)
        else:
            failure = ""
        by_key: Dict[Tuple[str, str], Any] = {}
        for reading in results:
            by_key[(str(reading.device), str(reading.point))] = reading
        rows: List[Dict[str, Any]] = []
        ok_count = 0
        failed_count = 0
        for device_name, device in manager.devices.items():
            for point_name, point in device.points.items():
                reading = by_key.get((device_name, point_name))
                label = _clean(point.description or point.name, 120)
                if reading is None:
                    failed_count += 1
                    rows.append(
                        {
                            "device": _clean(device_name, 80),
                            "point": _clean(point_name, 80),
                            "name": label,
                            "ok": False,
                            "value": "",
                            "unit": _clean(point.unit, 20),
                            "detail": failure or "No reading came back.",
                        }
                    )
                    continue
                unit = _clean(getattr(reading, "unit", "") or point.unit, 20)
                if reading.ok:
                    ok_count += 1
                    rows.append(
                        {
                            "device": _clean(device_name, 80),
                            "point": _clean(point_name, 80),
                            "name": label,
                            "ok": True,
                            "value": _display_value(reading.value),
                            "unit": unit,
                            "detail": "",
                        }
                    )
                else:
                    failed_count += 1
                    rows.append(
                        {
                            "device": _clean(device_name, 80),
                            "point": _clean(point_name, 80),
                            "name": label,
                            "ok": False,
                            "value": "",
                            "unit": unit,
                            "detail": _clean(getattr(reading, "detail", ""), 160)
                            or "No reading came back.",
                        }
                    )
        return {
            "connected": True,
            "device_count": len(manager.devices),
            "reading_count": ok_count,
            "failed": failed_count,
            "readings": rows[:16],
            "message": (
                f"{ok_count} readings OK"
                + (f", {failed_count} failed" if failed_count else "")
                + "."
            ),
        }

    # -- talk to the house -----------------------------------------------
    def _safe_controls(self, manager: Any) -> List[Dict[str, Any]]:
        controls: List[Dict[str, Any]] = []
        if manager.policy != "auto":
            return controls
        for device_name, device in manager.devices.items():
            for point_name, point in device.points.items():
                if (
                    point.writable
                    and not point.dangerous
                    and point.kind in SAFE_CONTROL_KINDS
                ):
                    controls.append(
                        {
                            "device": device_name,
                            "point": point_name,
                            "name": _clean(point.description or point.name, 80)
                            or point_name,
                            "words": [
                                word
                                for word in re.split(
                                    r"[^a-z0-9]+",
                                    f"{point_name} {point.description or ''}".lower(),
                                )
                                if len(word) >= 3
                            ],
                        }
                    )
        return controls

    def _control_intent(self, lower: str) -> Optional[bool]:
        if re.search(r"\b(turn|switch|set)\b.*\boff\b", lower) or lower.endswith(
            " off"
        ):
            return False
        if re.search(r"\b(turn|switch|set)\b.*\bon\b", lower) or lower.endswith(
            " on"
        ):
            return True
        return None

    def _apply_control(
        self,
        device: str,
        point: str,
        desired: bool,
        name: str,
        control: Optional[Callable[[Any, Any, Any], Any]],
    ) -> str:
        if callable(control):
            try:
                result = control(device, point, desired)
            except Exception as exc:  # noqa: BLE001 - show a plain problem
                return _clean(
                    f"The house did not switch {name}: {exc}", 220
                )
            if isinstance(result, Mapping) and result.get("ok"):
                return f"Turned {name} {'on' if desired else 'off'}."
            detail = ""
            if isinstance(result, Mapping):
                detail = _clean(result.get("detail"), 140)
            return (
                f"The house did not confirm {name} {'on' if desired else 'off'}"
                + (f": {detail}" if detail else ".")
            )
        try:
            manager = self._loaded_manager()
            result = manager.set(device, point, desired, source="phone")
        except Exception as exc:  # noqa: BLE001 - show a plain problem
            return _clean(f"The house did not switch {name}: {exc}", 220)
        if result.ok:
            return f"Turned {name} {'on' if desired else 'off'}."
        return f"The house did not confirm {name}: {_clean(result.detail, 120)}"

    def talk(
        self,
        text: Any,
        *,
        control: Optional[Callable[[Any, Any, Any], Any]] = None,
    ) -> Dict[str, Any]:
        clean = _clean(text, 300)
        if not clean:
            raise CompanionError("Type a message first.")
        lower = clean.lower().strip(" .!?")
        reply = ""
        if re.search(r"\b(i am leaving|i'm leaving|im leaving|leaving now|leaving)\b", lower) and not lower.startswith(
            "is "
        ):
            reply = str(self.set_mode("leaving")["message"])
        elif re.search(
            r"\b(i am home|i'm home|im home|back home|home now)\b", lower
        ) or lower in ("home", "we are home", "we're home"):
            reply = str(self.set_mode("home")["message"])
        elif "report" in lower or "nightly" in lower:
            report = self.nightly_report(force=True)
            reply = f"Nightly report for {report['date']} is ready. {report['summary']}"
        elif any(
            phrase in lower
            for phrase in (
                "status",
                "how is the house",
                "how's the house",
                "is the house ok",
                "is everything ok",
                "what is happening",
                "what's happening",
            )
        ):
            state = self._load()
            home = self.home_status()
            unread = sum(1 for alert in state["alerts"] if not alert["read"])
            reply = (
                f"Mode: {MODE_LABELS[state['mode']]}. "
                + (
                    f"{home['device_count']} devices connected, "
                    f"{home['reading_count']} readings OK, {home['failed']} failed. "
                    if home["connected"]
                    else "No home devices are connected yet. "
                )
                + f"{unread} unread alerts."
            )
        else:
            desired = self._control_intent(lower)
            controls: List[Dict[str, Any]] = []
            try:
                manager = self._loaded_manager()
                controls = self._safe_controls(manager)
            except Exception:  # noqa: BLE001 - a broken home setup must not kill talk
                controls = []
            if desired is not None:
                matched = None
                for item in controls:
                    if item["point"].lower() in lower or (
                        item["name"].lower() and item["name"].lower() in lower
                    ) or (
                        len(item["words"]) >= 2
                        and all(word in lower for word in item["words"])
                    ):
                        matched = item
                        break
                if matched is not None:
                    reply = self._apply_control(
                        matched["device"],
                        matched["point"],
                        desired,
                        matched["name"],
                        control,
                    )
                elif not controls:
                    reply = (
                        "House control is not available. Enable safe phone control "
                        "in Studio's Home panel first."
                    )
                else:
                    names = ", ".join(item["name"] for item in controls[:6])
                    reply = (
                        f"I can switch these safe controls: {names}. Say, for "
                        "example, turn off a light."
                    )
            else:
                reply = (
                    "I did not understand that. Try status, leaving, home, nightly "
                    "report, or turn off a light."
                )
        with self._lock:
            state = self._load()
            state["talks"].append(
                {"at": self._stamp(), "text": clean, "reply": _clean(reply, 300)}
            )
            state["talks"] = state["talks"][-MAX_TALKS:]
            self._save(state)
        return {
            "ok": True,
            "reply": reply,
            "mode": self._load()["mode"],
            "local_only": True,
        }

    # -- nightly report --------------------------------------------------
    def collect_alerts(
        self, home: Optional[Mapping[str, Any]] = None
    ) -> Dict[str, Any]:
        """Turn failed device readings into unread companion alerts once each."""
        status = dict(home) if isinstance(home, Mapping) else self.home_status()
        added = 0
        if not status.get("connected"):
            return {"ok": True, "added": 0, "source": "home"}
        with self._lock:
            state = self._load()
            existing = {
                str(alert.get("key") or "")
                for alert in state["alerts"]
                if alert.get("key")
            }
            failures = [
                row
                for row in status.get("readings") or []
                if isinstance(row, Mapping) and not row.get("ok")
            ]
            due = []
            for row in failures:
                key = _clean(
                    f"home-failure:{row.get('device') or ''}.{row.get('point') or ''}",
                    80,
                )
                if key in existing:
                    continue
                existing.add(key)
                title = _clean(row.get("name") or row.get("point") or "Sensor", 90)
                body = _clean(row.get("detail"), 200) or "No reading came back."
                due.append((key, f"{title} is not answering", body))
            for key, title, body in due:
                alert = {
                    "id": "alert-" + secrets.token_hex(6),
                    "level": "warning",
                    "title": title,
                    "body": body,
                    "source": "home",
                    "key": key,
                    "created_at": iso_stamp(self._now()),
                    "read": False,
                    "ack_at": "",
                    "mesh": {},
                }
                state["alerts"].append(alert)
                added += 1
            if added:
                state["alerts"] = state["alerts"][-MAX_ALERTS:]
                self._save(state)
                if state["mode"] == "leaving":
                    try:
                        self.queue_link_alerts()
                    except Exception:  # noqa: BLE001 - relay queue must not break alerts
                        pass
        return {"ok": True, "added": added, "source": "home"}

    def _build_report(
        self,
        state: Mapping[str, Any],
        current: float,
        home: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        local = datetime.fromtimestamp(current)
        today = local.strftime("%Y-%m-%d")
        mode = str(state.get("mode") or "home")
        status = dict(home) if isinstance(home, Mapping) else self.home_status()
        home = status
        unread = [alert for alert in state["alerts"] if not alert["read"]]
        lines = [f"OffGrid nightly report for {today}", ""]
        lines.append(f"House mode: {MODE_LABELS.get(mode, 'Home')}.")
        if home["connected"]:
            lines.append(
                f"Home devices: {home['device_count']} connected, "
                f"{home['reading_count']} readings OK, {home['failed']} failed."
            )
            for row in home["readings"][:8]:
                if row["ok"]:
                    suffix = f" {row['unit']}" if row["unit"] else ""
                    lines.append(f"  - {row['name']}: {row['value']}{suffix}")
                else:
                    lines.append(f"  - {row['name']}: not answering ({row['detail']})")
        else:
            lines.append("Home devices: none connected yet.")
        lines.append("")
        if unread:
            lines.append(f"Unread alerts ({len(unread)}):")
            for alert in list(reversed(unread))[:6]:
                line = f"  - [{alert['level']}] {alert['title']}"
                if alert.get("body"):
                    line += f": {alert['body']}"
                lines.append(line)
        else:
            lines.append("Unread alerts: none.")
        lines.append("")
        try:
            summary = digest(self.root, now=current).get("summary") or ""
        except (FieldLogError, OSError, ValueError):
            summary = ""
        lines.append("Activity: " + (summary or "No activity record is available yet."))
        lines.append("")
        lines.append("Built on this local network. Nothing was sent to the cloud.")
        text = "\n".join(lines)[:6000]
        if home["connected"]:
            parts = f"{home['device_count']} devices, {home['reading_count']} readings OK"
            if home["failed"]:
                parts += f", {home['failed']} failed"
        else:
            parts = "no home devices"
        summary_line = f"{today}: {parts}; {len(unread)} unread alerts."
        return {
            "date": today,
            "generated_at": iso_stamp(current),
            "text": text,
            "summary": summary_line,
            "schedule": str(state["report"].get("schedule") or DEFAULT_REPORT_TIME),
        }

    def nightly_report(
        self,
        *,
        force: Any = False,
        now: Optional[float] = None,
        home: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        current = float(now) if now is not None else self._now()
        local = datetime.fromtimestamp(current)
        today = local.strftime("%Y-%m-%d")
        hhmm = local.strftime("%H:%M")
        flag = bool(force) and not isinstance(force, str)
        with self._lock:
            state = self._load()
            schedule = str(state["report"].get("schedule") or DEFAULT_REPORT_TIME)
            last = state["report"].get("last")
            scheduled_today = (
                today
                if hhmm >= schedule
                else (
                    str(last.get("scheduled_date") or "")
                    if isinstance(last, Mapping) and last.get("date") == today
                    else ""
                )
            )
            due = hhmm >= schedule and (
                not isinstance(last, Mapping)
                or last.get("date") != today
                or last.get("scheduled_date") != today
            )
            if not flag and not due and isinstance(last, Mapping) and last.get("date"):
                return dict(last, due=False, schedule=schedule)
            report = self._build_report(state, current, home=home)
            report["scheduled_date"] = scheduled_today
            state["report"]["last"] = report
            history = list(state["report"].get("history") or [])
            history.append(
                {
                    "date": report["date"],
                    "generated_at": report["generated_at"],
                    "summary": report["summary"],
                }
            )
            state["report"]["history"] = history[-7:]
            self._save(state)
            return dict(report, due=True, schedule=schedule)

    # -- Meshtastic fallback ---------------------------------------------
    def meshtastic_status(self) -> Dict[str, Any]:
        try:
            raw = self._convoy().status()
        except Exception:  # noqa: BLE001 - show "not ready", never a key
            raw = {}
        in_convoy = bool(raw.get("in_convoy"))
        share_alerts = bool(raw.get("share_alerts")) if in_convoy else False
        convoy = raw.get("convoy") if isinstance(raw.get("convoy"), Mapping) else {}
        state = self._load()
        enabled = bool(state["fallback"].get("enabled"))
        return {
            "enabled": enabled,
            "ready": bool(in_convoy and share_alerts),
            "in_convoy": in_convoy,
            "alerts_shared": share_alerts,
            "convoy_name": _clean(convoy.get("name"), 80) if in_convoy else "",
            "delay_seconds": state["fallback"].get("delay_seconds", DEFAULT_FALLBACK_DELAY),
            "note": FALLBACK_NOTE,
        }

    def set_fallback(self, enabled: Any) -> Dict[str, Any]:
        if not isinstance(enabled, bool):
            raise CompanionError("enabled must be true or false")
        if enabled:
            status = self.meshtastic_status()
            if not (status["in_convoy"] and status["alerts_shared"]):
                raise CompanionError(
                    "Meshtastic fallback needs a paired convoy with alerts on "
                    "first. On the hub computer run: offgrid convoy create NAME, "
                    "then offgrid convoy share alerts on. OffGrid does not claim "
                    "Meshtastic works before that."
                )
        with self._lock:
            state = self._load()
            state["fallback"]["enabled"] = enabled
            self._save(state)
        status = self.meshtastic_status()
        return {
            "ok": True,
            "enabled": enabled,
            "message": (
                "Meshtastic fallback is on. Unacknowledged warning and critical "
                "alerts are queued to the convoy bridge after a delay."
                if enabled
                else "Meshtastic fallback is off. Alerts stay on the local network."
            ),
            "fallback": status,
        }

    def queue_meshtastic_fallback(
        self, *, now: Optional[float] = None, min_age: Optional[float] = None
    ) -> Dict[str, Any]:
        current = float(now) if now is not None else self._now()
        with self._lock:
            state = self._load()
            if not state["fallback"].get("enabled"):
                return {
                    "ok": True,
                    "sent": 0,
                    "status": "off",
                    "message": "Meshtastic fallback is off. Nothing was queued.",
                }
            status = self.meshtastic_status()
            if not (status["in_convoy"] and status["alerts_shared"]):
                return {
                    "ok": True,
                    "sent": 0,
                    "status": "not_configured",
                    "message": (
                        "Meshtastic fallback is on, but the convoy bridge is not "
                        "ready yet. Nothing was queued."
                    ),
                }
            try:
                delay = float(
                    state["fallback"].get("delay_seconds", DEFAULT_FALLBACK_DELAY)
                    if min_age is None
                    else min_age
                )
            except (TypeError, ValueError):
                delay = float(DEFAULT_FALLBACK_DELAY)
            sent = 0
            skipped = 0
            errors = 0
            changed = False
            for alert in state["alerts"]:
                if alert.get("read") or alert.get("mesh"):
                    continue
                if alert.get("level") not in ("warning", "critical"):
                    skipped += 1
                    continue
                created = parse_iso_stamp(alert.get("created_at"))
                if created is None or current - created < delay:
                    skipped += 1
                    continue
                text = (
                    f"OffGrid alert ({alert['level']}): {alert['title']}. "
                    f"{alert.get('body') or ''}"
                ).strip()
                try:
                    result = self._convoy().send_alert(text[:240])
                except Exception:  # noqa: BLE001 - honest failure
                    errors += 1
                    continue
                alert["mesh"] = {
                    "status": "queued",
                    "at": iso_stamp(current),
                    "message_id": _clean(
                        result.get("message_id") if isinstance(result, Mapping) else "",
                        80,
                    ),
                }
                sent += 1
                changed = True
                if sent >= MAX_FALLBACK_PER_RUN:
                    break
            if changed:
                self._save(state)
        return {
            "ok": True,
            "sent": sent,
            "skipped": skipped,
            "errors": errors,
            "status": "queued" if sent else "idle",
            "message": (
                f"Queued {sent} alert(s) to the local Meshtastic/Convoy radio "
                "bridge. Delivery is not confirmed and no real radio hardware "
                "is tested."
                if sent
                else "No alerts needed the Meshtastic bridge right now."
            ),
            "note": FALLBACK_NOTE,
        }

    # -- panic -----------------------------------------------------------
    def panic_backend(self) -> Any:
        if self._panic_instance is None:
            from .panic import PanicSystem

            self._panic_instance = PanicSystem(
                self.root, self.config, clock=self.clock, companion=self
            )
        return self._panic_instance

    def panic_snapshot(self) -> Dict[str, Any]:
        try:
            return self.panic_backend().snapshot()
        except Exception as exc:  # noqa: BLE001 - keep the companion page usable
            return {
                "ok": False,
                "status": "unavailable",
                "alert_active": False,
                "test_active": False,
                "message": _clean(f"Panic state is not available: {exc}", 160),
                "automatic_911": False,
                "who_alerted": {
                    "lines": [],
                    "deliveries": [],
                    "volunteer_lines": ["Volunteer list unavailable until the hub answers."],
                    "volunteer_surfacing": {
                        "available": False,
                        "count": 0,
                        "shown": 0,
                        "volunteers": [],
                        "alerted": False,
                        "mesh_ready": False,
                    },
                },
            }

    def panic_action(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        from .panic import PanicError

        try:
            return self.panic_backend().handle_action(body)
        except PanicError as exc:
            raise CompanionError(str(exc)) from None

    # -- snapshot --------------------------------------------------------
    def snapshot(
        self,
        *,
        platform: Any = "android",
        online: Any = True,
    ) -> Dict[str, Any]:
        chosen_platform = (
            str(platform or "android").strip().lower()
            if str(platform or "android").strip().lower() in ("android", "ios", "other")
            else "other"
        )
        if not isinstance(online, bool):
            raise CompanionError("online must be true or false")
        current = self._now()
        home = self.home_status()
        try:
            self.collect_alerts(home)
        except Exception:  # noqa: BLE001 - an alert problem must not break the page
            pass
        try:
            state = self._load()
        except Exception:  # noqa: BLE001 - keep a readable snapshot
            state = _empty_state()
        if state["mode"] == "leaving":
            # Leaving mode queues sealed alerts for the encrypted link even
            # when the Meshtastic bridge is off or not ready.
            try:
                self.queue_link_alerts(now=current)
            except Exception:  # noqa: BLE001 - a relay queue must not break the page
                pass
            if state["fallback"].get("enabled") and self.meshtastic_status()["ready"]:
                # Old unacknowledged alerts also go to the convoy bridge.
                try:
                    self.queue_meshtastic_fallback(now=current)
                except Exception:  # noqa: BLE001 - a bridge problem must not break the page
                    pass
            try:
                state = self._load()
            except Exception:  # noqa: BLE001 - keep a readable snapshot
                state = _empty_state()
        try:
            report = self.nightly_report(now=current, home=home)
        except Exception as exc:  # noqa: BLE001 - keep the page usable
            report = {
                "date": datetime.fromtimestamp(current).strftime("%Y-%m-%d"),
                "generated_at": iso_stamp(current),
                "text": "The nightly report is not available yet.",
                "summary": "Report not available.",
                "due": False,
                "error": _clean(str(exc), 160),
            }
        try:
            apps = self._app_store().snapshot(
                "companion", platform=chosen_platform, online=online
            )
        except ChecklistError as exc:
            apps = {
                "ok": False,
                "surface": "companion",
                "apps": [],
                "pending": [],
                "detail": _clean(str(exc), 160),
            }
        alerts = self._alert_list(state)
        unread = sum(1 for alert in alerts if not alert["read"])
        return {
            "ok": True,
            "app": "OffGrid Companion",
            "mode": state["mode"],
            "mode_label": MODE_LABELS.get(state["mode"], "Home"),
            "mode_changed_at": state["mode_changed_at"],
            "alerts": alerts[:20],
            "unread": unread,
            "report": report,
            "talks": [dict(item) for item in reversed(state["talks"][-10:])],
            "home": home,
            "fallback": self.meshtastic_status(),
            "link": self.link_status(),
            "panic": self.panic_snapshot(),
            "apps": apps,
            "privacy": PRIVACY_NOTE,
            "offline_note": (
                "The phone keeps a copy of the last screen. Actions wait until "
                "the phone is back on the local network."
            ),
            "updated_at": current,
        }


__all__ = [
    "CompanionError",
    "FALLBACK_NOTE",
    "LEVELS",
    "MODES",
    "MODE_LABELS",
    "PhoneCompanion",
    "PRIVACY_NOTE",
    "SAFE_CONTROL_KINDS",
]
