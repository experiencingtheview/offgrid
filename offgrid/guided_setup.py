"""Guided first-run setup: pair one sensor in plain language.

The wizard adds one read-only sensor reading to ``.offgrid/devices.json``.  It
works without internet: the sample-sensor path uses the built-in simulator,
and the Home Assistant path only contacts a local network address.

Each step has a short plain explanation and an optional detail block.  A person
who already knows the terms can choose "I've got this" for concise steps, skip
ahead past explanations, or ask "Show me more" for extra detail.  The token is
kept in memory only until the connection is saved; it is never written to the
wizard state file.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .devices import DeviceError, DeviceManager
from .home import HomeSetup, HomeSetupError
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid"
STATE_FILENAME = "guided-setup.json"
SCHEMA_VERSION = 1
SOURCES = ("home_assistant", "demo")
SENSOR_KINDS = ("sensor", "gauge", "binary_sensor")
SAMPLE_DEVICE_BASE = "sample-sensor"
SAMPLE_VALUE_F = 68.5
FLOWS = {
    "": ("start", "source"),
    "home_assistant": ("start", "source", "connect", "pick", "pair", "verify", "done"),
    "demo": ("start", "source", "pair", "verify", "done"),
}
INFORMATIONAL = ("start",)


class GuidedSetupError(ValueError):
    """A guided setup problem that the page can explain in plain words."""


def _clean(value: Any, limit: int) -> str:
    return " ".join(str(value if value is not None else "").split())[:limit]


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "step": "start",
        "depth": "guided",
        "expanded": False,
        "source": "",
        "url": "",
        "entities": [],
        "selected": "",
        "sensor": {},
        "reading": {},
        "note": "",
        "completed": False,
        "started_at": "",
        "updated_at": "",
    }


def _normalize_state(raw: Any) -> Dict[str, Any]:
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    step = str(raw.get("step") or "start")
    if step not in ("start", "source", "connect", "pick", "pair", "verify", "done"):
        step = "start"
    state["step"] = step
    state["depth"] = "quick" if raw.get("depth") == "quick" else "guided"
    state["expanded"] = bool(raw.get("expanded"))
    source = str(raw.get("source") or "")
    state["source"] = source if source in SOURCES else ""
    state["url"] = _clean(raw.get("url"), 300)
    entities = raw.get("entities")
    if isinstance(entities, list):
        cleaned: List[Dict[str, Any]] = []
        for item in entities[:60]:
            if not isinstance(item, Mapping):
                continue
            entity_id = _clean(item.get("entity_id"), 120)
            if not entity_id:
                continue
            cleaned.append(
                {
                    "entity_id": entity_id,
                    "name": _clean(item.get("name"), 160),
                    "kind": _clean(item.get("kind"), 40),
                    "unit": _clean(item.get("unit"), 20),
                    "device_class": _clean(item.get("device_class"), 60),
                }
            )
        state["entities"] = cleaned
    state["selected"] = _clean(raw.get("selected"), 120)
    sensor = raw.get("sensor")
    if isinstance(sensor, Mapping):
        state["sensor"] = {
            "source": _clean(sensor.get("source"), 40),
            "device": _clean(sensor.get("device"), 80),
            "point": _clean(sensor.get("point"), 80),
            "name": _clean(sensor.get("name"), 160),
            "kind": _clean(sensor.get("kind"), 40),
            "unit": _clean(sensor.get("unit"), 20),
            "entity": _clean(sensor.get("entity"), 120),
        }
    reading = raw.get("reading")
    if isinstance(reading, Mapping):
        state["reading"] = {
            "ok": bool(reading.get("ok")),
            "value": _clean(reading.get("value"), 80),
            "unit": _clean(reading.get("unit"), 20),
            "detail": _clean(reading.get("detail"), 200),
        }
    state["note"] = _clean(raw.get("note"), 300)
    state["completed"] = bool(raw.get("completed"))
    state["started_at"] = _clean(raw.get("started_at"), 40)
    state["updated_at"] = _clean(raw.get("updated_at"), 40)
    return state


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


class GuidedSetup:
    """State machine behind the first-sensor guided setup."""

    def __init__(
        self,
        root: Any,
        config: Any = None,
        *,
        home_setup: Any = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.config = config
        self.clock = clock
        self._home_setup = home_setup
        self._token = ""
        self._lock = threading.RLock()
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
        return utc_stamp(self._now)

    def _load(self) -> Dict[str, Any]:
        return _normalize_state(read_private_json(self.root, self.path))

    def _save(self, state: Dict[str, Any]) -> None:
        state["updated_at"] = self._stamp()
        if not safe_state_path(self.root, self.path):
            raise GuidedSetupError("the guided setup path is not safe to write")
        write_private_json(
            self.root,
            self.path,
            state,
            error_cls=GuidedSetupError,
            invalid_message="the guided setup path is not safe to write",
            failure_prefix="the guided setup could not be saved",
        )

    def _home(self) -> Any:
        if self._home_setup is None:
            self._home_setup = HomeSetup(self.config, self.root, clock=self._now)
        return self._home_setup

    def _registry_path(self) -> Path:
        configured = str(
            getattr(self.config, "devices_file", ".offgrid/devices.json")
            or ".offgrid/devices.json"
        )
        path = Path(configured).expanduser()
        if not path.is_absolute():
            path = self.root / path
        try:
            resolved = path.resolve()
            resolved.relative_to(self.root.resolve())
        except (OSError, RuntimeError, ValueError) as exc:
            raise GuidedSetupError(
                "the device registry must stay inside the OffGrid workspace"
            ) from exc
        return resolved

    # -- copy ------------------------------------------------------------
    def _flow(self, state: Mapping[str, Any]) -> Tuple[str, ...]:
        source = str(state.get("source") or "")
        if source in FLOWS:
            return FLOWS[source]
        return FLOWS[""]

    def _step_copy(self, step: str, state: Mapping[str, Any]) -> Dict[str, Any]:
        quick = state.get("depth") == "quick"
        sensor = state.get("sensor") if isinstance(state.get("sensor"), Mapping) else {}
        reading = state.get("reading") if isinstance(state.get("reading"), Mapping) else {}
        name = _clean(sensor.get("name"), 160) or "This sensor"
        if step == "start":
            body = (
                ["Add one sensor to OffGrid and check its reading."]
                if quick
                else [
                    "A sensor is a small device that measures something, like room temperature.",
                    "We will add one sensor to OffGrid and check that its reading shows up.",
                    "This takes about two minutes. You can stop and come back later.",
                ]
            )
            return {
                "title": "Let's pair your first sensor.",
                "body": body,
                "detail": (
                    "OffGrid stores the sensor in .offgrid/devices.json on this "
                    "computer. It reads the sensor only; it does not change the "
                    "sensor itself."
                ),
                "informational": True,
            }
        if step == "source":
            body = (
                ["Choose Home Assistant on your Wi-Fi, or practice with the sample sensor."]
                if quick
                else [
                    "Choose Home Assistant if you already use it on your Wi-Fi. "
                    "It is a free home-control app that talks to many sensors.",
                    "No Home Assistant yet? Choose the sample sensor to practice. "
                    "It needs no hardware and no internet.",
                ]
            )
            return {
                "title": "Where is your sensor?",
                "body": body,
                "detail": (
                    "Home Assistant: enter its local address and a long-lived "
                    "access token. The token lets OffGrid read sensor states and "
                    "is saved only in a private file if you connect. The sample "
                    "sensor uses the built-in simulator on this computer."
                ),
                "informational": False,
                "choices": [
                    {
                        "value": "home_assistant",
                        "label": "Home Assistant on my Wi-Fi",
                        "note": "Use a sensor you already have in Home Assistant.",
                    },
                    {
                        "value": "demo",
                        "label": "Try a sample sensor (no hardware needed)",
                        "note": "Practice with a built-in temperature sensor. No internet.",
                    },
                ],
            }
        if step == "connect":
            body = (
                ["Enter the local Home Assistant address and a long-lived token."]
                if quick
                else [
                    "Type the local address of Home Assistant on this computer's network.",
                    "Then paste a long-lived access token. In Home Assistant, open "
                    "your profile, then Security, then Long-lived access tokens, "
                    "and create one.",
                ]
            )
            return {
                "title": "Connect to Home Assistant.",
                "body": body,
                "detail": (
                    "The address must be on your local network, such as "
                    "http://homeassistant.local:8123 or "
                    "http://192.168.1.20:8123. OffGrid checks the connection "
                    "before it saves anything. It never sends the token to the "
                    "internet."
                ),
                "informational": False,
                "fields": [
                    {
                        "name": "url",
                        "label": "Home Assistant address",
                        "placeholder": "http://homeassistant.local:8123",
                        "value": str(state.get("url") or ""),
                        "secret": False,
                    },
                    {
                        "name": "token",
                        "label": "Long-lived access token",
                        "placeholder": "",
                        "secret": True,
                    },
                ],
            }
        if step == "pick":
            entities = [
                {
                    "entity_id": item.get("entity_id", ""),
                    "name": item.get("name", ""),
                    "kind": item.get("kind", ""),
                    "unit": item.get("unit", ""),
                }
                for item in (state.get("entities") or [])
                if isinstance(item, Mapping)
            ]
            body = (
                ["Choose the sensor you want to see in OffGrid."]
                if quick
                else [
                    "Home Assistant answered. Choose the sensor you want to see in OffGrid."
                ]
            )
            return {
                "title": "Pick your first sensor.",
                "body": body,
                "detail": (
                    "Only read-only sensors, gauges and binary sensors are listed "
                    "here. You can add lights and switches later in the Home panel."
                ),
                "informational": False,
                "entities": entities,
            }
        if step == "pair":
            if state.get("source") == "demo":
                body = (
                    ["Add one practice temperature sensor?"]
                    if quick
                    else [
                        "OffGrid will add one practice temperature sensor called "
                        "\"Sample temperature\" with a reading of 68.5 F.",
                        "It is a pretend sensor on this computer. You can add a "
                        "real one later.",
                    ]
                )
            else:
                body = (
                    [f"Add {name} as a read-only sensor?"]
                    if quick
                    else [
                        f"OffGrid will add {name} from Home Assistant as a "
                        "read-only sensor.",
                        "Nothing is saved until you press the button.",
                    ]
                )
            return {
                "title": "Add this sensor?",
                "body": body,
                "detail": (
                    "OffGrid writes the device to .offgrid/devices.json and keeps "
                    "your other devices and policy unchanged."
                ),
                "informational": False,
            }
        if step == "verify":
            return {
                "title": "Check the reading.",
                "body": (
                    ["Press the button to read the sensor now."]
                    if quick
                    else [
                        "Press the button to read the sensor now.",
                        "A real number means it works. A problem is shown as a problem, not a success.",
                    ]
                ),
                "detail": (
                    "OffGrid reads the sensor once and shows the value and unit. "
                    "If the read fails, the sensor stays on this step."
                ),
                "informational": False,
            }
        unit = _clean(reading.get("unit") or sensor.get("unit"), 20)
        shown = _clean(reading.get("value"), 80)
        if shown:
            value_line = f"{name} reads {shown}{(' ' + unit) if unit else ''}."
            body = [value_line] if quick else [
                "Your first sensor is paired.",
                value_line,
                "Next, open the Phone companion in Command Center to use this on your phone.",
            ]
        else:
            body = ["Your first sensor is paired."] if quick else [
                "Your first sensor is paired.",
                "Next, open the Phone companion in Command Center to use this on your phone.",
            ]
        return {
            "title": "Your first sensor is paired.",
            "body": body,
            "detail": (
                "You can add more devices later in the Home panel, or run this "
                "guided setup again from System & Model."
            ),
            "informational": False,
        }

    # -- views -----------------------------------------------------------
    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            state = self._load()
            step = str(state.get("step") or "start")
            flow = self._flow(state)
            if state.get("source") and step not in flow:
                step = "source"
                state["step"] = step
            step_index = flow.index(step) + 1 if step in flow else 1
            copy = self._step_copy(step, state)
            detail = str(copy.get("detail") or "")
            quick = state.get("depth") == "quick"
            expanded = bool(state.get("expanded")) and not quick
            controls: List[Dict[str, str]] = []
            if detail and not expanded and not quick:
                controls.append({"action": "show_more", "label": "Show me more"})
            if state.get("depth") != "quick":
                controls.append({"action": "got_it", "label": "I've got this"})
            if copy.get("informational"):
                ahead = self._next_actionable(flow, step)
                if ahead != step:
                    controls.append({"action": "skip_ahead", "label": "Skip ahead"})
            payload: Dict[str, Any] = {
                "ok": True,
                "step": step,
                "step_index": step_index,
                "step_count": len(flow),
                "depth": "quick" if quick else "guided",
                "expanded": expanded,
                "title": copy["title"],
                "body": list(copy["body"]),
                "detail": detail if expanded else "",
                "has_more": bool(detail) and not expanded,
                "controls": controls,
                "informational": bool(copy.get("informational")),
                "choices": list(copy.get("choices") or []),
                "fields": list(copy.get("fields") or []),
                "entities": list(copy.get("entities") or []),
                "source": state.get("source", ""),
                "selected": state.get("selected", ""),
                "sensor": dict(state.get("sensor") or {}),
                "reading": dict(state.get("reading") or {}),
                "completed": bool(state.get("completed")),
                "note": str(state.get("note") or ""),
                "offline_safe": True,
                "privacy_note": (
                    "This wizard uses this computer and your local network only. "
                    "It needs no account, cloud service or internet."
                ),
            }
            return payload

    @staticmethod
    def _next_actionable(flow: Tuple[str, ...], step: str) -> str:
        if step not in flow:
            return flow[0] if flow else step
        for candidate in flow[flow.index(step) :]:
            if candidate not in INFORMATIONAL:
                return candidate
        return step

    # -- controls --------------------------------------------------------
    def begin(self) -> Dict[str, Any]:
        with self._lock:
            state = self._load()
            if not state["started_at"]:
                state["started_at"] = self._stamp()
            self._save(state)
            return self.snapshot()

    def show_more(self) -> Dict[str, Any]:
        with self._lock:
            state = self._load()
            copy = self._step_copy(str(state["step"]), state)
            if not str(copy.get("detail") or ""):
                raise GuidedSetupError("There is no more detail for this step.")
            state["expanded"] = True
            self._save(state)
            return self.snapshot()

    def got_it(self) -> Dict[str, Any]:
        with self._lock:
            state = self._load()
            state["depth"] = "quick"
            state["expanded"] = False
            flow = self._flow(state)
            if state["step"] in INFORMATIONAL:
                state["step"] = self._next_actionable(flow, str(state["step"]))
            self._save(state)
            return self.snapshot()

    def skip_ahead(self) -> Dict[str, Any]:
        with self._lock:
            state = self._load()
            step = str(state["step"])
            flow = self._flow(state)
            if step not in INFORMATIONAL:
                raise GuidedSetupError(
                    "This step needs your answer. Follow the prompt to continue."
                )
            target = self._next_actionable(flow, step)
            if target == step:
                raise GuidedSetupError("Nothing to skip ahead to on this step.")
            state["step"] = target
            state["expanded"] = False
            self._save(state)
            return self.snapshot()

    def restart(self) -> Dict[str, Any]:
        with self._lock:
            state = self._load()
            depth = state.get("depth", "guided")
            state = _empty_state()
            state["depth"] = depth
            state["started_at"] = self._stamp()
            self._token = ""
            self._save(state)
            return self.snapshot()

    # -- flow ------------------------------------------------------------
    def choose_source(self, source: Any) -> Dict[str, Any]:
        value = str(source or "").strip().lower()
        if value not in SOURCES:
            raise GuidedSetupError("Choose Home Assistant or the sample sensor.")
        with self._lock:
            state = self._load()
            if state["step"] not in ("start", "source"):
                raise GuidedSetupError(
                    "Choose where your sensor is before the wizard moves on."
                )
            state["source"] = value
            state["expanded"] = False
            state["note"] = ""
            state["reading"] = {}
            if value == "demo":
                state["entities"] = []
                state["selected"] = ""
                state["sensor"] = {
                    "source": "demo",
                    "device": SAMPLE_DEVICE_BASE,
                    "point": "temperature",
                    "name": "Sample temperature",
                    "kind": "gauge",
                    "unit": "F",
                    "entity": "",
                }
                state["step"] = "pair"
            else:
                state["entities"] = []
                state["selected"] = ""
                state["sensor"] = {}
                state["step"] = "connect"
            self._save(state)
            return self.snapshot()

    def connect_home_assistant(self, url: Any, token: Any) -> Dict[str, Any]:
        address = _clean(url, 300)
        secret = str(token or "").strip()
        if not address:
            raise GuidedSetupError("Enter the Home Assistant address first.")
        if not secret:
            raise GuidedSetupError("Enter the long-lived access token first.")
        with self._lock:
            state = self._load()
            if state["step"] != "connect":
                raise GuidedSetupError("Connect to Home Assistant from its setup step.")
            try:
                scan = self._home().scan(address, secret)
            except HomeSetupError as exc:
                raise GuidedSetupError(str(exc)) from None
            except DeviceError as exc:
                raise GuidedSetupError(str(exc)) from None
            except OSError as exc:
                raise GuidedSetupError(
                    "OffGrid could not reach Home Assistant on your local network. "
                    "Check that the computer and Home Assistant use the same Wi-Fi "
                    "or Ethernet, or choose the sample sensor to practice."
                ) from None
            entities = []
            for item in scan.get("entities") or []:
                if not isinstance(item, Mapping):
                    continue
                kind = str(item.get("kind") or "")
                if kind not in SENSOR_KINDS:
                    continue
                entities.append(
                    {
                        "entity_id": _clean(item.get("entity_id"), 120),
                        "name": _clean(item.get("name"), 160),
                        "kind": _clean(kind, 40),
                        "unit": _clean(item.get("unit"), 20),
                        "device_class": _clean(item.get("device_class"), 60),
                    }
                )
            if not entities:
                raise GuidedSetupError(
                    "Home Assistant answered, but it has no read-only sensors to "
                    "pair yet. Add a sensor in Home Assistant, or choose the "
                    "sample sensor to practice."
                )
            self._token = secret
            state["url"] = _clean(scan.get("url") or address, 300)
            state["entities"] = entities[:60]
            state["selected"] = ""
            state["sensor"] = {}
            state["note"] = ""
            state["step"] = "pick"
            state["expanded"] = False
            self._save(state)
            return self.snapshot()

    def pick_sensor(self, entity_id: Any) -> Dict[str, Any]:
        wanted = _clean(entity_id, 120)
        with self._lock:
            state = self._load()
            if state["step"] != "pick":
                raise GuidedSetupError("Pick a sensor from the list after connecting.")
            chosen = None
            for item in state.get("entities") or []:
                if item.get("entity_id") == wanted:
                    chosen = item
                    break
            if chosen is None:
                raise GuidedSetupError("Choose one of the sensors from the list.")
            state["selected"] = wanted
            state["sensor"] = {
                "source": "home_assistant",
                "device": "home",
                "point": "",
                "name": _clean(chosen.get("name"), 160) or wanted,
                "kind": _clean(chosen.get("kind"), 40),
                "unit": _clean(chosen.get("unit"), 20),
                "entity": wanted,
            }
            state["reading"] = {}
            state["step"] = "pair"
            state["expanded"] = False
            self._save(state)
            return self.snapshot()

    def pair(self) -> Dict[str, Any]:
        with self._lock:
            state = self._load()
            if state["step"] != "pair":
                raise GuidedSetupError("Choose a sensor before adding it.")
            if state.get("source") == "demo":
                name = self._add_sample_sensor()
                state["sensor"] = {
                    "source": "demo",
                    "device": name,
                    "point": "temperature",
                    "name": "Sample temperature",
                    "kind": "gauge",
                    "unit": "F",
                    "entity": "",
                }
                state["selected"] = ""
            else:
                entity_id = str(state.get("selected") or "")
                if not entity_id:
                    raise GuidedSetupError("Pick a sensor before adding it.")
                if not self._token:
                    raise GuidedSetupError(
                        "Enter the Home Assistant token again, then connect."
                    )
                device_name = self._choose_home_name()
                try:
                    preview = self._home().preview(
                        state["url"],
                        self._token,
                        device_name,
                        [entity_id],
                        allow_control=False,
                    )
                    connected = self._home().connect(
                        state["url"],
                        self._token,
                        device_name,
                        [entity_id],
                        allow_control=False,
                    )
                except HomeSetupError as exc:
                    raise GuidedSetupError(str(exc)) from None
                except DeviceError as exc:
                    raise GuidedSetupError(str(exc)) from None
                except OSError as exc:
                    raise GuidedSetupError(
                        "OffGrid could not save the Home Assistant connection. "
                        "Check the address and try again."
                    ) from None
                if not connected.get("ok"):
                    raise GuidedSetupError("Home Assistant did not accept the connection.")
                point_name = ""
                unit = ""
                sensor_name = str(state["sensor"].get("name") or entity_id)
                for entry in preview.get("entities") or []:
                    if entry.get("entity_id") == entity_id:
                        point_name = str(entry.get("point") or "")
                        sensor_name = str(entry.get("name") or sensor_name)
                        break
                if not point_name:
                    raise GuidedSetupError(
                        "The sensor was added, but its reading could not be found. "
                        "Open the Home panel to check it."
                    )
                state["sensor"] = {
                    "source": "home_assistant",
                    "device": device_name,
                    "point": point_name,
                    "name": sensor_name,
                    "kind": str(state["sensor"].get("kind") or "sensor"),
                    "unit": unit,
                    "entity": entity_id,
                }
            self._token = ""
            state["reading"] = {}
            state["note"] = ""
            state["step"] = "verify"
            state["expanded"] = False
            self._save(state)
            return self.snapshot()

    def verify(self) -> Dict[str, Any]:
        with self._lock:
            state = self._load()
            if state["step"] != "verify":
                raise GuidedSetupError("Add the sensor before checking its reading.")
            sensor = dict(state.get("sensor") or {})
            device = str(sensor.get("device") or "")
            point = str(sensor.get("point") or "")
            if not device or not point:
                raise GuidedSetupError("The sensor details are missing. Start over.")
            try:
                manager = DeviceManager(self.root, self.config)
                manager.load()
                readings = manager.read(device, point)
            except DeviceError as exc:
                readings = []
                detail = str(exc)
            except Exception as exc:  # noqa: BLE001 - show a plain problem
                readings = []
                detail = str(exc)
            else:
                detail = ""
            reading = next((item for item in readings if item.ok), None)
            if reading is None:
                reason = ""
                if readings:
                    reason = _clean(getattr(readings[0], "detail", ""), 160)
                elif detail:
                    reason = _clean(detail, 160)
                unit = str(sensor.get("unit") or "")
                state["reading"] = {
                    "ok": False,
                    "value": "",
                    "unit": unit,
                    "detail": reason or "No reading came back.",
                }
                state["note"] = (
                    "The sensor did not answer. Check that it is powered and "
                    "connected, then try again."
                )
                self._save(state)
                return self.snapshot()
            point_obj = None
            try:
                device_obj = manager.devices.get(device)
                point_obj = device_obj.points.get(point) if device_obj else None
            except Exception:  # noqa: BLE001 - the reading already succeeded
                point_obj = None
            unit = str(sensor.get("unit") or getattr(point_obj, "unit", "") or "")
            if not unit and point_obj is not None:
                unit = str(getattr(point_obj, "unit", "") or "")
            sensor["unit"] = unit
            state["sensor"] = sensor
            state["reading"] = {
                "ok": True,
                "value": _display_value(reading.value),
                "unit": unit,
                "detail": "",
            }
            state["note"] = "The reading worked."
            state["step"] = "done"
            state["completed"] = True
            state["expanded"] = False
            self._save(state)
            return self.snapshot()

    # -- sample registry -------------------------------------------------
    def _existing_device_names(self) -> List[str]:
        path = self._registry_path()
        raw: Any = None
        if path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeError) as exc:
                raise GuidedSetupError(
                    "The existing device list could not be read; it was not changed."
                ) from exc
        if raw is None:
            return []
        if not isinstance(raw, dict):
            raise GuidedSetupError(
                "The existing device list is not valid; it was not changed."
            )
        entries = raw.get("devices", [])
        if isinstance(entries, dict):
            entries = [dict(value, name=key) for key, value in entries.items()]
        if not isinstance(entries, list):
            raise GuidedSetupError(
                "The existing device list is not valid; it was not changed."
            )
        return [
            str(item.get("name"))
            for item in entries
            if isinstance(item, dict) and item.get("name")
        ]

    def _choose_home_name(self) -> str:
        names = set(self._existing_device_names())
        name = "home"
        counter = 2
        while name in names and counter <= 9:
            name = f"home-{counter}"
            counter += 1
        if name in names:
            raise GuidedSetupError(
                "There are too many Home Assistant connections in the device list. "
                "Remove one first."
            )
        return name

    def _add_sample_sensor(self) -> str:
        path = self._registry_path()
        raw: Any = None
        if path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeError) as exc:
                raise GuidedSetupError(
                    "The existing device list could not be read; it was not changed."
                ) from exc
        if raw is None:
            raw = {}
        if not isinstance(raw, dict):
            raise GuidedSetupError(
                "The existing device list is not valid; it was not changed."
            )
        registry = dict(raw)
        entries = registry.get("devices", [])
        if isinstance(entries, dict):
            entries = [dict(value, name=key) for key, value in entries.items()]
        if not isinstance(entries, list):
            raise GuidedSetupError(
                "The existing device list is not valid; it was not changed."
            )
        names = {
            str(item.get("name") or "")
            for item in entries
            if isinstance(item, dict)
        }
        name = SAMPLE_DEVICE_BASE
        counter = 2
        while name in names and counter <= 9:
            name = f"{SAMPLE_DEVICE_BASE}-{counter}"
            counter += 1
        if name in names:
            raise GuidedSetupError(
                "There are too many sample sensors in the device list. Remove one first."
            )
        sensor = {
            "name": name,
            "adapter": "simulator",
            "values": {"temperature": SAMPLE_VALUE_F},
            "points": {
                "temperature": {
                    "kind": "gauge",
                    "unit": "F",
                    "description": "Sample temperature",
                }
            },
        }
        entries = list(entries) + [sensor]
        registry["devices"] = entries
        if registry.get("policy") not in ("read-only", "ask", "auto"):
            registry["policy"] = "read-only"
        self._write_registry(path, registry)
        return name

    @staticmethod
    def _write_registry(path: Path, payload: Mapping[str, Any]) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                path.parent.chmod(0o700)
            except OSError:
                pass
            descriptor, temporary = tempfile.mkstemp(
                prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
            )
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                    handle.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                try:
                    os.chmod(temporary, 0o600)
                except OSError:
                    pass
                os.replace(temporary, path)
            finally:
                try:
                    if os.path.exists(temporary):
                        os.unlink(temporary)
                except OSError:
                    pass
        except OSError as exc:
            raise GuidedSetupError(
                f"OffGrid could not save the sample sensor: {exc}"
            ) from None


__all__ = [
    "GuidedSetup",
    "GuidedSetupError",
    "SENSOR_KINDS",
    "SOURCES",
]
