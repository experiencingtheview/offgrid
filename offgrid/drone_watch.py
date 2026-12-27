"""State-sense watch rules for drone agents in OffGrid.

A drone agent can watch one of its saved senses (camera, Wi-Fi, sonar, lidar,
or a custom sensor).  A watch rule matches one reading condition and then
raises an alert or logs an incident:

* the rule store is local and private
  (``.offgrid/command-center/drone-watches.json``);
* a rule needs a saved sense, a supported operator, and a short value;
* a match raises a private security event (``alert`` or ``incident``), adds a
  short entry to the drone's recent watch alerts, writes a line to the local
  drone log, and saves a short memory note when the drone has an agent;
* a per-rule cooldown stops repeated alerts while a reading stays matched;
* readings and rule text are cleaned, redacted, and bounded; no network or
  sensor is contacted here, and a match never commands the drone.
"""

from __future__ import annotations

import copy
import json
import math
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from .drone_agent import DroneAgentError, normalize_surroundings
from .drone_center import DroneCenter, DroneError, contains_harmful_text
from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file, write_private_text
from .security_center import SecurityCenter, redact_secrets

STATE_DIRECTORY = Path(".offgrid") / "command-center"
STATE_FILENAME = "drone-watches.json"
SCHEMA_VERSION = 1
MAX_STATE_RECORDS = 64
WATCH_ACTIONS = ("alert", "incident")
WATCH_OPERATORS = ("above", "below", "equals", "contains", "not_contains")
WATCH_SEVERITIES = ("info", "low", "medium", "high", "critical")
NUMERIC_KINDS = ("sonar", "lidar", "custom")
FIELD_KINDS = ("sonar", "lidar")
DEFAULT_SEVERITY = {"alert": "medium", "incident": "high"}
MAX_WATCHES = 12
MAX_WATCH_ALERTS = 10
MAX_WATCH_NAME_CHARS = 60
MAX_WATCH_MESSAGE_CHARS = 200
MAX_WATCH_VALUE_CHARS = 100
MAX_WATCH_DETAIL_CHARS = 240
MIN_COOLDOWN_S = 0.0
MAX_COOLDOWN_S = 3600.0
DEFAULT_COOLDOWN_S = 60.0
_OPERATOR_WORDS = {
    "above": "above",
    "below": "below",
    "equals": "equals",
    "contains": "contains",
    "not_contains": "does not contain",
}
_SNAPSHOT_KEYS = {
    "camera",
    "wifi",
    "sonar",
    "lidar",
    "custom",
    "notes",
    "nearest_m",
    "simulated",
    "summary",
}
_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")
_LABEL_RE = re.compile(r"[a-z][a-z0-9_]{0,19}")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


class DroneWatchError(ValueError):
    """A state-sense watch rule request or check was refused with a reason."""


def _clean_text(
    value: Any,
    label: str,
    *,
    limit: int,
    allow_empty: bool = True,
    harmless: bool = False,
) -> str:
    if value is None:
        text = ""
    elif isinstance(value, str):
        text = value
    else:
        raise DroneWatchError(f"{label} must be text")
    if _CONTROL_RE.search(text):
        raise DroneWatchError(f"{label} must not contain control characters")
    text = re.sub(r"\s+", " ", text).strip()
    if not text and not allow_empty:
        raise DroneWatchError(f"{label} is required")
    if len(text) > limit:
        raise DroneWatchError(f"{label} is too long (maximum {limit} characters)")
    text = redact_secrets(text, limit)
    if harmless and contains_harmful_text(text):
        raise DroneWatchError(f"{label} contains harmful words")
    return text


def _reading_text(value: Any, limit: int = 200) -> str:
    text = value if isinstance(value, str) else ("" if value is None else str(value))
    text = _CONTROL_RE.sub(" ", text)
    return redact_secrets(re.sub(r"\s+", " ", text).strip(), limit)


def _finite_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or value is None:
        raise DroneWatchError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise DroneWatchError(f"{label} must be a number") from None
    if not math.isfinite(number):
        raise DroneWatchError(f"{label} must be a finite number")
    return number


def _bounded_number(value: Any, label: str, *, minimum: float, maximum: float) -> float:
    number = _finite_number(value, label)
    if number < minimum or number > maximum:
        raise DroneWatchError(f"{label} must be between {minimum:g} and {maximum:g}")
    return number


def _value_text(value: Any) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{float(value):g}"
    return str(value)


def _first_number(text: str) -> Optional[float]:
    match = _NUMBER_RE.search(text or "")
    if not match:
        return None
    try:
        number = float(match.group(0))
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _sense_reading(
    snapshot: Mapping[str, Any], kind: str, sense_name: str, field: str
) -> Optional[Dict[str, Any]]:
    """Return the reading text and numeric value for one sense, or None."""
    if kind in ("camera", "wifi"):
        lines = [str(item) for item in snapshot.get(kind) or [] if str(item)]
        if not lines:
            return None
        joined = "; ".join(lines)
        return {"text": joined, "pieces": lines, "value": _first_number(joined)}
    if kind in ("sonar", "lidar"):
        block = snapshot.get(kind) if isinstance(snapshot.get(kind), Mapping) else {}
        lines = [str(item) for item in block.get("lines") or [] if str(item)]
        raw_distances = (
            block.get("distances") if isinstance(block.get("distances"), Mapping) else {}
        )
        distances: Dict[str, float] = {}
        for key, raw in raw_distances.items():
            try:
                number = float(raw)
            except (TypeError, ValueError):
                continue
            if math.isfinite(number):
                distances[str(key).lower()] = number
        pieces = list(lines) + [
            f"{key} {value:g} m" for key, value in distances.items()
        ]
        if not pieces:
            return None
        value: Optional[float] = None
        match_pieces = list(pieces)
        if field:
            wanted = field.lower()
            if wanted.endswith("_m"):
                wanted = wanted[:-2]
            if wanted in distances:
                value = distances[wanted]
                match_pieces = [f"{wanted} {distances[wanted]:g} m"]
            else:
                match_pieces = []
        elif distances:
            value = min(distances.values())
        else:
            text_values = []
            for item in block.get("text_distances") or []:
                if isinstance(item, (int, float)) and not isinstance(item, bool):
                    if math.isfinite(float(item)):
                        text_values.append(float(item))
            if text_values:
                value = min(text_values)
        return {"text": "; ".join(pieces), "pieces": match_pieces, "value": value}
    if kind == "custom":
        items = [
            item for item in snapshot.get("custom") or [] if isinstance(item, Mapping)
        ]
        if not items:
            return None
        wanted_name = sense_name.strip().casefold()
        chosen: Optional[Mapping[str, Any]] = None
        for item in items:
            item_name = str(item.get("name") or "").strip().casefold()
            if wanted_name and item_name and (
                wanted_name == item_name
                or wanted_name in item_name
                or item_name in wanted_name
            ):
                chosen = item
                break
        if chosen is None and len(items) == 1:
            chosen = items[0]
        if chosen is None:
            return None
        text = str(chosen.get("reading") or "").strip()
        if not text:
            return None
        raw_distance = chosen.get("distance_m")
        value: Optional[float] = None
        if isinstance(raw_distance, (int, float)) and not isinstance(raw_distance, bool):
            if math.isfinite(float(raw_distance)):
                value = float(raw_distance)
        if value is None:
            value = _first_number(text)
        return {"text": text, "pieces": [text], "value": value}
    return None


def _matches(rule: Mapping[str, Any], reading: Mapping[str, Any]) -> bool:
    operator = str(rule.get("operator") or "")
    value = rule.get("value")
    pieces = [
        str(piece).strip().casefold() for piece in reading.get("pieces") or []
    ]
    if operator in ("above", "below"):
        number = reading.get("value")
        if number is None or isinstance(value, bool):
            return False
        try:
            threshold = float(value)
        except (TypeError, ValueError):
            return False
        return number > threshold if operator == "above" else number < threshold
    if operator == "equals":
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            number = reading.get("value")
            if number is None:
                return False
            return math.isclose(
                float(number), float(value), rel_tol=1e-9, abs_tol=1e-9
            )
        needle = str(value).strip().casefold()
        return bool(needle) and needle in pieces
    needle = str(value).strip().casefold()
    if not needle:
        return False
    if operator == "contains":
        return any(needle in piece for piece in pieces)
    if operator == "not_contains":
        return bool(pieces) and not any(needle in piece for piece in pieces)
    return False


class DroneWatches:
    """Private local store for state-sense watch rules and recent alerts."""

    def __init__(
        self,
        root: Path,
        *,
        drones: DroneCenter,
        agents: Any,
        security: Optional[Any] = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.root = Path(root)
        self.drones = drones
        self.agents = agents
        self.security = security
        self.clock = clock if callable(clock) else time.time
        self.state_dir = self.root / STATE_DIRECTORY
        self.state_file = self.state_dir / STATE_FILENAME
        self._lock = threading.RLock()

    # -- storage ---------------------------------------------------------
    def _now(self, value: Any = None) -> float:
        candidate: Any = value
        if candidate is None:
            try:
                candidate = self.clock()
            except Exception:  # noqa: BLE001 - a broken clock must not break safety
                candidate = time.time()
        try:
            number = float(candidate)
        except (TypeError, ValueError):
            return time.time()
        return number if math.isfinite(number) else time.time()

    def _check_paths(self) -> None:
        for path in (self.root / ".offgrid", self.state_dir, self.state_file):
            if is_link_like(path):
                raise DroneWatchError(
                    f"drone watch state path is a link or junction; remove it first: {path}"
                )

    @staticmethod
    def _empty_state() -> Dict[str, Any]:
        return {"version": SCHEMA_VERSION, "drones": {}}

    @staticmethod
    def _bounded_text(value: Any, limit: int) -> str:
        return _reading_text(value, limit)

    @classmethod
    def _normalize_loaded_alert(
        cls, item: Mapping[str, Any]
    ) -> Optional[Dict[str, Any]]:
        ident = item.get("id")
        if not isinstance(ident, str) or not ident.startswith("alert-"):
            return None
        action = str(item.get("action") or "alert").strip().lower()
        if action not in WATCH_ACTIONS:
            action = "alert"
        severity = str(item.get("severity") or DEFAULT_SEVERITY[action]).strip().lower()
        if severity not in WATCH_SEVERITIES:
            severity = DEFAULT_SEVERITY[action]
        raw_at = item.get("at")
        at = 0.0
        if isinstance(raw_at, (int, float)) and not isinstance(raw_at, bool):
            if math.isfinite(float(raw_at)):
                at = float(raw_at)
        return {
            "id": ident.strip()[:40],
            "at": at,
            "watch_id": cls._bounded_text(item.get("watch_id"), 40),
            "watch_name": cls._bounded_text(item.get("watch_name"), MAX_WATCH_NAME_CHARS),
            "action": action,
            "severity": severity,
            "title": cls._bounded_text(item.get("title"), 120),
            "detail": cls._bounded_text(item.get("detail"), MAX_WATCH_DETAIL_CHARS),
            "event_id": cls._bounded_text(item.get("event_id"), 40),
            "sense_id": cls._bounded_text(item.get("sense_id"), 80),
            "sense_name": cls._bounded_text(item.get("sense_name"), 60),
            "reading": cls._bounded_text(item.get("reading"), 160),
            "mission_id": cls._bounded_text(item.get("mission_id"), 80),
            "agent": cls._bounded_text(item.get("agent"), 40),
        }

    @classmethod
    def _normalize_loaded_watch(
        cls, item: Mapping[str, Any], drone_id: str
    ) -> Optional[Dict[str, Any]]:
        ident = item.get("id")
        operator = str(item.get("operator") or "").strip().lower()
        action = str(item.get("action") or "").strip().lower()
        sense_id = item.get("sense_id")
        if (
            not isinstance(ident, str)
            or not ident.startswith("watch-")
            or operator not in WATCH_OPERATORS
            or action not in WATCH_ACTIONS
            or not isinstance(sense_id, str)
            or not sense_id.strip()
        ):
            return None
        value = item.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            return None
        if operator in ("above", "below") and not isinstance(value, (int, float)):
            return None
        severity = str(item.get("severity") or DEFAULT_SEVERITY[action]).strip().lower()
        if severity not in WATCH_SEVERITIES:
            severity = DEFAULT_SEVERITY[action]
        try:
            cooldown = _bounded_number(
                item.get("cooldown_s", DEFAULT_COOLDOWN_S),
                "cooldown_s",
                minimum=MIN_COOLDOWN_S,
                maximum=MAX_COOLDOWN_S,
            )
        except DroneWatchError:
            cooldown = DEFAULT_COOLDOWN_S
        raw_fired = item.get("last_fired_at")
        last_fired: Optional[float] = None
        if isinstance(raw_fired, (int, float)) and not isinstance(raw_fired, bool):
            if math.isfinite(float(raw_fired)):
                last_fired = float(raw_fired)
        try:
            fires = max(0, min(int(item.get("fires") or 0), 1_000_000))
        except (TypeError, ValueError):
            fires = 0
        clean_value: Any
        if isinstance(value, str):
            clean_value = cls._bounded_text(value, MAX_WATCH_VALUE_CHARS)
        else:
            clean_value = float(value)
        return {
            "id": ident.strip()[:40],
            "drone_id": drone_id,
            "name": cls._bounded_text(
                item.get("name") or "Watch rule", MAX_WATCH_NAME_CHARS
            ) or "Watch rule",
            "sense_id": sense_id.strip()[:80],
            "sense_kind": cls._bounded_text(item.get("sense_kind"), 20),
            "sense_name": cls._bounded_text(item.get("sense_name"), 60),
            "field": cls._bounded_text(item.get("field"), 20),
            "operator": operator,
            "value": clean_value,
            "action": action,
            "severity": severity,
            "message": cls._bounded_text(item.get("message"), MAX_WATCH_MESSAGE_CHARS),
            "cooldown_s": cooldown,
            "enabled": bool(item.get("enabled", True)),
            "created_at": item.get("created_at"),
            "updated_at": item.get("updated_at"),
            "last_fired_at": last_fired,
            "last_matched": bool(item.get("last_matched", False)),
            "fires": fires,
            "last_event_id": cls._bounded_text(item.get("last_event_id"), 40),
            "last_detail": cls._bounded_text(
                item.get("last_detail"), MAX_WATCH_DETAIL_CHARS
            ),
            "last_reading": cls._bounded_text(item.get("last_reading"), 160),
        }

    def _load_locked(self) -> Dict[str, Any]:
        self._check_paths()
        if not self.state_file.exists():
            return self._empty_state()
        try:
            raw = self.state_file.read_text(encoding="utf-8")
        except OSError as exc:
            raise DroneWatchError(f"drone watch state could not be read: {exc}") from exc
        try:
            data = json.loads(raw)
        except ValueError:
            backup = self.state_file.with_name(self.state_file.name + ".corrupt")
            try:
                if is_link_like(backup):
                    raise DroneWatchError(
                        "drone watch corrupt-state backup is a link or junction"
                    )
                write_private_text(backup, raw)
                self.state_file.unlink()
            except OSError as exc:
                raise DroneWatchError(
                    "drone watch state is not valid JSON and could not be backed up: "
                    f"{exc}"
                ) from exc
            return self._empty_state()
        if not isinstance(data, dict) or data.get("version") != SCHEMA_VERSION:
            raise DroneWatchError("drone watch state has an unexpected format or version")
        state = self._empty_state()
        records = data.get("drones")
        if isinstance(records, dict):
            clean: Dict[str, Dict[str, Any]] = {}
            for key, record in list(records.items())[:MAX_STATE_RECORDS]:
                if not isinstance(record, dict):
                    continue
                ident = str(key)[:80]
                watches: List[Dict[str, Any]] = []
                for item in record.get("watches") or []:
                    if not isinstance(item, Mapping):
                        continue
                    watch = self._normalize_loaded_watch(item, ident)
                    if watch is not None:
                        watches.append(watch)
                alerts: List[Dict[str, Any]] = []
                for item in record.get("alerts") or []:
                    if not isinstance(item, Mapping):
                        continue
                    alert = self._normalize_loaded_alert(item)
                    if alert is not None:
                        alerts.append(alert)
                alerts = alerts[-MAX_WATCH_ALERTS:]
                clean[ident] = {
                    "watches": watches[:MAX_WATCHES],
                    "alerts": alerts,
                    "updated_at": record.get("updated_at"),
                }
            state["drones"] = clean
        return state

    def _save_locked(self, state: Dict[str, Any]) -> None:
        self._check_paths()
        ensure_private_dir(self.state_dir)
        records = state.get("drones")
        if not isinstance(records, dict):
            records = {}
        state["drones"] = dict(list(records.items())[:MAX_STATE_RECORDS])
        payload = json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        write_private_text(self.state_file, payload)
        harden_file(self.state_file)

    @staticmethod
    def _key(drone_id: Any) -> str:
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise DroneWatchError("a drone id is required")
        return drone_id.strip()[:80]

    def _require_drone(self, drone_id: Any) -> Dict[str, Any]:
        key = self._key(drone_id)
        try:
            return self.drones.get_drone(key)
        except DroneError as exc:
            raise DroneWatchError(str(exc)) from None

    def _record_locked(
        self, state: Dict[str, Any], drone_id: str, *, create: bool = False
    ) -> Optional[Dict[str, Any]]:
        record = state["drones"].get(drone_id)
        if record is not None:
            return record
        if not create:
            return None
        if len(state["drones"]) >= MAX_STATE_RECORDS:
            raise DroneWatchError(
                f"drone watch store is full (maximum {MAX_STATE_RECORDS} drones)"
            )
        record = {
            "watches": [],
            "alerts": [],
            "created_at": self._now(),
            "updated_at": self._now(),
        }
        state["drones"][drone_id] = record
        return record

    def _security_center(self) -> Any:
        if self.security is None:
            self.security = SecurityCenter(self.root, clock=self.clock)
        return self.security

    # -- rules -----------------------------------------------------------
    @staticmethod
    def _clean_rule_value(operator: str, value: Any, kind: str) -> Any:
        if operator in ("above", "below"):
            return _finite_number(value, "watch value")
        if isinstance(value, bool) or value is None:
            raise DroneWatchError("watch value is required")
        if isinstance(value, (int, float)):
            number = _finite_number(value, "watch value")
            if operator == "equals" and kind in NUMERIC_KINDS:
                return number
            raise DroneWatchError("watch value must be text")
        text = _clean_text(
            value, "watch value", limit=MAX_WATCH_VALUE_CHARS, allow_empty=False
        )
        if operator == "equals" and kind in NUMERIC_KINDS:
            try:
                number = float(text)
            except ValueError:
                return text
            if math.isfinite(number):
                return number
        return text

    @staticmethod
    def rule_text(watch: Mapping[str, Any]) -> str:
        operator = str(watch.get("operator") or "")
        word = _OPERATOR_WORDS.get(operator, operator)
        field = str(watch.get("field") or "")
        sense = str(watch.get("sense_name") or watch.get("sense_kind") or "sense")
        target = sense + (f" {field}" if field else "")
        return f"{target} {word} {_value_text(watch.get('value'))}"

    def add_watch(
        self,
        drone_id: Any,
        *,
        sense_id: Any,
        operator: Any,
        value: Any,
        field: Any = "",
        action: Any = "alert",
        name: Any = "",
        message: Any = "",
        severity: Any = "",
        cooldown_s: Any = DEFAULT_COOLDOWN_S,
        enabled: Any = True,
    ) -> Dict[str, Any]:
        """Save one state-sense watch rule on a drone that has the sense."""
        drone = self._require_drone(drone_id)
        try:
            senses = self.agents.attachments(drone["id"])
        except DroneAgentError as exc:
            raise DroneWatchError(str(exc)) from None
        if not isinstance(sense_id, str) or not sense_id.strip():
            raise DroneWatchError("a saved sense id is required")
        wanted_sense = sense_id.strip()[:80]
        sense = next(
            (
                item
                for item in senses
                if isinstance(item, Mapping)
                and str(item.get("id") or "") == wanted_sense
            ),
            None,
        )
        if sense is None:
            raise DroneWatchError("no saved sense with that id on this drone")
        kind = str(sense.get("kind") or "")
        sense_name = str(sense.get("name") or kind)[:60]
        operator_value = (
            operator.strip().lower() if isinstance(operator, str) else ""
        )
        if operator_value not in WATCH_OPERATORS:
            raise DroneWatchError(
                "watch operator must be one of: " + ", ".join(WATCH_OPERATORS)
            )
        if operator_value in ("above", "below") and kind not in NUMERIC_KINDS:
            raise DroneWatchError(
                "above and below rules need a sonar, lidar, or custom sense"
            )
        clean_field = ""
        if field not in (None, ""):
            if not isinstance(field, str):
                raise DroneWatchError("watch field must be text")
            clean_field = field.strip().lower()
            if clean_field.endswith("_m"):
                clean_field = clean_field[:-2]
            if kind not in FIELD_KINDS:
                raise DroneWatchError(
                    "watch field is only for sonar and lidar senses"
                )
            if not _LABEL_RE.fullmatch(clean_field):
                raise DroneWatchError(
                    "watch field must be a short label such as front or nearest"
                )
        clean_value = self._clean_rule_value(operator_value, value, kind)
        action_value = action.strip().lower() if isinstance(action, str) else ""
        if action_value not in WATCH_ACTIONS:
            raise DroneWatchError(
                "watch action must be one of: " + ", ".join(WATCH_ACTIONS)
            )
        severity_value = ""
        if severity not in (None, ""):
            if not isinstance(severity, str):
                raise DroneWatchError("watch severity must be text")
            severity_value = severity.strip().lower()
        if not severity_value:
            severity_value = DEFAULT_SEVERITY[action_value]
        if severity_value not in WATCH_SEVERITIES:
            raise DroneWatchError(
                "watch severity must be one of: " + ", ".join(WATCH_SEVERITIES)
            )
        clean_name = _clean_text(
            name,
            "watch name",
            limit=MAX_WATCH_NAME_CHARS,
            allow_empty=True,
            harmless=True,
        )
        if not clean_name:
            default_name = (
                f"{sense_name} {_OPERATOR_WORDS[operator_value]} "
                f"{_value_text(clean_value)}"
            )
            clean_name = redact_secrets(
                re.sub(r"\s+", " ", default_name).strip(), MAX_WATCH_NAME_CHARS
            )
        clean_message = _clean_text(
            message,
            "watch message",
            limit=MAX_WATCH_MESSAGE_CHARS,
            allow_empty=True,
            harmless=True,
        )
        cooldown = _bounded_number(
            cooldown_s,
            "cooldown_s",
            minimum=MIN_COOLDOWN_S,
            maximum=MAX_COOLDOWN_S,
        )
        if not isinstance(enabled, bool):
            raise DroneWatchError("enabled must be true or false")
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"], create=True)
            assert record is not None
            if len(record["watches"]) >= MAX_WATCHES:
                raise DroneWatchError(
                    f"a drone can have at most {MAX_WATCHES} watch rules"
                )
            now = self._now()
            watch = {
                "id": "watch-" + uuid.uuid4().hex[:10],
                "drone_id": drone["id"],
                "name": clean_name,
                "sense_id": str(sense["id"])[:80],
                "sense_kind": kind[:20],
                "sense_name": sense_name,
                "field": clean_field,
                "operator": operator_value,
                "value": clean_value,
                "action": action_value,
                "severity": severity_value,
                "message": clean_message,
                "cooldown_s": cooldown,
                "enabled": enabled,
                "created_at": now,
                "updated_at": now,
                "last_fired_at": None,
                "last_matched": False,
                "fires": 0,
                "last_event_id": "",
                "last_detail": "",
                "last_reading": "",
            }
            record["watches"].append(watch)
            record["updated_at"] = now
            self._save_locked(state)
            return copy.deepcopy(watch)

    def remove_watch(self, drone_id: Any, watch_id: Any) -> bool:
        """Remove one watch rule by id."""
        drone = self._require_drone(drone_id)
        if not isinstance(watch_id, str) or not watch_id.strip():
            raise DroneWatchError("a watch id is required")
        ident = watch_id.strip()[:80]
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if record is None:
                return False
            kept = [
                item for item in record["watches"] if item.get("id") != ident
            ]
            if len(kept) == len(record["watches"]):
                return False
            record["watches"] = kept
            record["updated_at"] = self._now()
            self._save_locked(state)
            return True

    def remove_for_sense(self, drone_id: Any, sense_id: Any) -> int:
        """Drop every rule that watches a removed sense; return the count."""
        if not isinstance(drone_id, str) or not drone_id.strip():
            return 0
        key = drone_id.strip()[:80]
        ident = str(sense_id or "").strip()[:80]
        if not ident:
            return 0
        with self._lock:
            state = self._load_locked()
            record = state["drones"].get(key)
            if not isinstance(record, dict):
                return 0
            watches = record.get("watches") or []
            kept = [
                item for item in watches if item.get("sense_id") != ident
            ]
            removed = len(watches) - len(kept)
            if removed:
                record["watches"] = kept
                record["updated_at"] = self._now()
                self._save_locked(state)
            return removed

    def remove_for_drone(self, drone_id: Any) -> bool:
        """Drop every rule and recent alert for a removed drone."""
        if not isinstance(drone_id, str) or not drone_id.strip():
            return False
        key = drone_id.strip()[:80]
        with self._lock:
            state = self._load_locked()
            if key not in state["drones"]:
                return False
            del state["drones"][key]
            self._save_locked(state)
            return True

    # -- views -----------------------------------------------------------
    def watches(self, drone_id: Any) -> List[Dict[str, Any]]:
        drone = self._require_drone(drone_id)
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if record is None:
                return []
            return copy.deepcopy(
                [item for item in record.get("watches") or [] if isinstance(item, dict)]
            )

    def alerts(self, drone_id: Any, limit: int = MAX_WATCH_ALERTS) -> List[Dict[str, Any]]:
        """Return recent watch alerts for one drone, newest last."""
        drone = self._require_drone(drone_id)
        try:
            bound = max(0, min(int(limit), MAX_WATCH_ALERTS))
        except (TypeError, ValueError):
            bound = MAX_WATCH_ALERTS
        if bound == 0:
            return []
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if record is None:
                return []
            alerts = [
                copy.deepcopy(item)
                for item in record.get("alerts") or []
                if isinstance(item, dict)
            ]
            return alerts[-bound:]

    def views(self, drones: Sequence[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
        """Return watch rules and recent alerts for each drone for the page."""
        result: Dict[str, Dict[str, Any]] = {}
        try:
            with self._lock:
                state = self._load_locked()
        except DroneWatchError:
            state = self._empty_state()
        for drone in drones:
            if not isinstance(drone, Mapping) or not drone.get("id"):
                continue
            ident = str(drone["id"])
            record = state["drones"].get(ident) or {}
            result[ident] = {
                "watches": copy.deepcopy(
                    [
                        item
                        for item in record.get("watches") or []
                        if isinstance(item, dict)
                    ]
                ),
                "watch_alerts": copy.deepcopy(
                    [
                        item
                        for item in record.get("alerts") or []
                        if isinstance(item, dict)
                    ][-MAX_WATCH_ALERTS:]
                ),
            }
        return result

    @staticmethod
    def catalog() -> Dict[str, Any]:
        return {
            "actions": list(WATCH_ACTIONS),
            "operators": list(WATCH_OPERATORS),
            "severities": list(WATCH_SEVERITIES),
            "numeric_kinds": list(NUMERIC_KINDS),
            "field_kinds": list(FIELD_KINDS),
            "max_watches": MAX_WATCHES,
            "max_alerts": MAX_WATCH_ALERTS,
            "default_cooldown_s": DEFAULT_COOLDOWN_S,
            "default_severity": dict(DEFAULT_SEVERITY),
        }

    # -- evaluation ------------------------------------------------------
    @staticmethod
    def _snapshot(value: Any, simulated: Any = None) -> Optional[Dict[str, Any]]:
        if value is None:
            return None
        if (
            isinstance(value, Mapping)
            and "summary" in value
            and set(value) <= _SNAPSHOT_KEYS
            and isinstance(value.get("summary"), str)
        ):
            snapshot = dict(value)
            if simulated is not None:
                snapshot["simulated"] = bool(simulated) or bool(
                    snapshot.get("simulated")
                )
            return snapshot
        try:
            return normalize_surroundings(value, simulated=bool(simulated))
        except DroneAgentError as exc:
            raise DroneWatchError(str(exc)) from None

    def _fire_locked(
        self,
        drone: Mapping[str, Any],
        drone_name: str,
        watch: Dict[str, Any],
        sense_name: str,
        reading: Mapping[str, Any],
        agent_name: str,
        mission_id: str,
        at: float,
    ) -> Dict[str, Any]:
        action = str(watch.get("action") or "alert")
        severity = str(watch.get("severity") or DEFAULT_SEVERITY.get(action, "medium"))
        reading_text = _reading_text(reading.get("text"))
        rule_text = self.rule_text(watch)
        title = redact_secrets(
            drone_name + ": " + str(watch.get("name") or rule_text), 120
        )
        parts = ["Rule: " + rule_text, "Reading: " + reading_text]
        if watch.get("message"):
            parts.append("Message: " + str(watch["message"]))
        if agent_name:
            parts.append("Agent: " + agent_name)
        if mission_id:
            parts.append("Mission: " + mission_id)
        detail = redact_secrets(" | ".join(parts), 600)
        kind_event = "alert" if action == "alert" else "incident"
        security = self._security_center()
        try:
            event = security.add_event(
                kind=kind_event, title=title, detail=detail, severity=severity
            )
        except Exception as exc:  # noqa: BLE001 - keep the failure short and local
            raise DroneWatchError(
                "the watch event could not be recorded: "
                + redact_secrets(str(exc) or type(exc).__name__, 160)
            ) from None
        event_id = ""
        if isinstance(event, Mapping):
            event_id = str(event.get("id") or "")
        short_detail = redact_secrets(detail, MAX_WATCH_DETAIL_CHARS)
        alert = {
            "id": "alert-" + uuid.uuid4().hex[:10],
            "at": at,
            "watch_id": str(watch.get("id") or ""),
            "watch_name": str(watch.get("name") or ""),
            "action": action,
            "severity": severity,
            "title": title,
            "detail": short_detail,
            "event_id": event_id,
            "sense_id": str(watch.get("sense_id") or ""),
            "sense_name": sense_name,
            "reading": reading_text[:160],
            "mission_id": mission_id,
            "agent": agent_name,
        }
        try:
            self.drones.log_event(
                drone["id"],
                "watch_" + action,
                title + ": " + detail,
                ok=True,
                mission_id=mission_id or "",
                mode="watch",
            )
        except Exception:  # noqa: BLE001 - the drone log is best effort only
            pass
        if agent_name:
            try:
                self.agents.remember(
                    drone["id"],
                    kind="watch",
                    text=f"Watch {action}: {title}; {reading_text}",
                )
            except Exception:  # noqa: BLE001 - a memory note is best effort only
                pass
        return alert

    def evaluate(
        self,
        drone_id: Any,
        surroundings: Any,
        *,
        mission_id: Any = "",
        simulated: Any = None,
        now: Any = None,
    ) -> Dict[str, Any]:
        """Check one sense reading against the drone's enabled watch rules.

        Returns a dict with ``evaluated`` (enabled rules checked), ``matched``,
        ``fired`` (new alert or incident entries), ``suppressed`` (matches
        inside the rule cooldown), and ``skipped`` (rules with no reading for
        their sense).
        """
        drone = self._require_drone(drone_id)
        snapshot = self._snapshot(surroundings, simulated)
        if mission_id is None:
            mission_id = ""
        if not isinstance(mission_id, str):
            raise DroneWatchError("mission_id must be text")
        clean_mission = mission_id.strip()[:80]
        if clean_mission:
            try:
                mission = self.drones.get_mission(clean_mission)
            except DroneError as exc:
                raise DroneWatchError(str(exc)) from None
            if mission.get("drone_id") != drone["id"]:
                raise DroneWatchError("the mission belongs to a different drone")
        at = self._now(now)
        result: Dict[str, Any] = {
            "ok": True,
            "drone_id": drone["id"],
            "evaluated": 0,
            "matched": 0,
            "fired": [],
            "suppressed": 0,
            "skipped": 0,
        }
        if snapshot is None:
            return result
        fired: List[Dict[str, Any]] = []
        changed = False
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if record is None or not record.get("watches"):
                return result
            try:
                senses = self.agents.attachments(drone["id"])
                agent = self.agents.get_agent(drone["id"])
            except DroneAgentError as exc:
                raise DroneWatchError(str(exc)) from None
            senses_by_id = {
                str(item.get("id") or ""): item
                for item in senses
                if isinstance(item, Mapping)
            }
            agent_name = (
                str(agent.get("name") or "")[:40]
                if isinstance(agent, Mapping)
                else ""
            )
            drone_name = (
                re.sub(r"\s+", " ", str(drone.get("name") or "Drone")).strip()[:60]
                or "Drone"
            )
            for watch in record["watches"]:
                if not isinstance(watch, dict) or not watch.get("enabled", True):
                    continue
                result["evaluated"] += 1
                sense = senses_by_id.get(str(watch.get("sense_id") or ""))
                if sense is None:
                    result["skipped"] += 1
                    continue
                kind = str(sense.get("kind") or watch.get("sense_kind") or "")
                sense_name = str(sense.get("name") or kind)
                field = str(watch.get("field") or "")
                reading = _sense_reading(snapshot, kind, sense_name, field)
                if reading is None or not str(reading.get("text") or ""):
                    result["skipped"] += 1
                    continue
                if field and reading.get("value") is None:
                    result["skipped"] += 1
                    continue
                if not _matches(watch, reading):
                    if watch.get("last_matched"):
                        watch["last_matched"] = False
                        watch["updated_at"] = at
                        changed = True
                    continue
                result["matched"] += 1
                last_fired = watch.get("last_fired_at")
                cooldown = float(watch.get("cooldown_s") or 0.0)
                recent = (
                    isinstance(last_fired, (int, float))
                    and not isinstance(last_fired, bool)
                    and 0 <= at - float(last_fired) < cooldown
                )
                if recent:
                    result["suppressed"] += 1
                    if not watch.get("last_matched"):
                        watch["last_matched"] = True
                        watch["updated_at"] = at
                        changed = True
                    continue
                alert = self._fire_locked(
                    drone,
                    drone_name,
                    watch,
                    sense_name,
                    reading,
                    agent_name,
                    clean_mission,
                    at,
                )
                fired.append(alert)
                alerts = record.setdefault("alerts", [])
                alerts.append(alert)
                record["alerts"] = alerts[-MAX_WATCH_ALERTS:]
                watch["last_matched"] = True
                watch["last_fired_at"] = at
                watch["fires"] = int(watch.get("fires") or 0) + 1
                watch["last_event_id"] = alert["event_id"]
                watch["last_detail"] = alert["detail"]
                watch["last_reading"] = alert["reading"]
                watch["updated_at"] = at
                changed = True
            if changed:
                record["updated_at"] = at
                self._save_locked(state)
        result["fired"] = copy.deepcopy(fired)
        return result


__all__ = [
    "DEFAULT_COOLDOWN_S",
    "DEFAULT_SEVERITY",
    "DroneWatchError",
    "DroneWatches",
    "FIELD_KINDS",
    "MAX_COOLDOWN_S",
    "MAX_WATCHES",
    "MAX_WATCH_ALERTS",
    "MAX_WATCH_DETAIL_CHARS",
    "MAX_WATCH_MESSAGE_CHARS",
    "MAX_WATCH_NAME_CHARS",
    "MAX_WATCH_VALUE_CHARS",
    "MIN_COOLDOWN_S",
    "NUMERIC_KINDS",
    "WATCH_ACTIONS",
    "WATCH_OPERATORS",
    "WATCH_SEVERITIES",
]
