"""Guided Home Assistant setup for OffGrid Studio.

The device layer is deliberately explicit, but asking a non-programmer to
write JSON and export environment variables is not a setup flow.  This module
does the small, bounded amount of work behind the Studio form:

* test a local Home Assistant URL and long-lived token;
* show the entities OffGrid can safely understand;
* write the device registry and a private token file itself;
* enable a short, fixed set of safe-outcome automations.

It does not discover or control locks, covers, valves or climate devices from
the guided flow.  Those need the explicit, audited device configuration in
``docs/DEVICES.md``.  Reads are the default; control is a separate opt-in.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .devices import MAX_RESPONSE, DeviceError, DeviceManager, _HttpClient, _slug

DEFAULT_URL = "http://homeassistant.local:8123"
DEFAULT_NAME = "home"
TOKEN_DIR = ".offgrid"
UNDO_VERSION = 1
UNDO_FILENAME = "home-guided-undo.json"
RECIPE_VERSION = 1
RECIPE_FILENAME = "home-recipes.json"
RECIPE_MARKER_PREFIX = "OffGrid recipe:"
MAX_ENTITIES = 500
SAFE_DOMAINS = (
    "light",
    "switch",
    "fan",
    "input_boolean",
    "binary_sensor",
    "sensor",
    "number",
    "input_number",
)
GROUP_ORDER = ("Lights & switches", "Sensors", "Numbers")
STATES_WITHOUT_VALUE = ("unknown", "unavailable", "none", "")

# The first Home tab MVP deliberately ships a short, closed set of outcomes.
# Enabling one writes only this fixed Home Assistant automation; there is no
# recipe editor or arbitrary action surface.
HOME_RECIPES = (
    {
        "id": "freezer-too-warm",
        "title": "Freezer too warm",
        "action": "Create an alert in Home Assistant",
        "missing": "Connect a freezer temperature sensor to use this recipe.",
    },
    {
        "id": "porch-light-at-sunset",
        "title": "Porch light at sunset",
        "action": "Turn on the porch light at sunset",
        "missing": "Connect a porch light with control allowed to use this recipe.",
    },
    {
        "id": "leak-sensor-wet",
        "title": "Leak sensor wet",
        "action": "Create an alert in Home Assistant",
        "missing": "Connect a moisture or leak sensor to use this recipe.",
    },
)
RECIPE_BY_ID = {item["id"]: item for item in HOME_RECIPES}


def _automation_id(recipe_id: str) -> str:
    return "offgrid_" + recipe_id.replace("-", "_")


def _recipe_marker(recipe_id: str) -> str:
    return f"{RECIPE_MARKER_PREFIX} {recipe_id}"


def _is_http_status(exc: BaseException, code: int) -> bool:
    return f"http {code}" in str(exc).lower()


def _automation_marker_owner(config: Any) -> Optional[str]:
    """Return the recipe named by an OffGrid marker, or None if there is none."""
    if not isinstance(config, dict):
        return None
    description = config.get("description")
    if not isinstance(description, str):
        return None
    for line in description.splitlines():
        text = line.strip()
        if text.startswith(RECIPE_MARKER_PREFIX):
            return text[len(RECIPE_MARKER_PREFIX):].strip()
    return None


def _automation_owned_by(config: Any, spec: Dict[str, Any]) -> bool:
    """Whether an automation config belongs to this OffGrid recipe.

    New automations carry a description marker.  Automations written before
    ownership markers existed are still recognised by their exact OffGrid
    alias, so upgrading does not turn previously enabled recipes into foreign
    conflicts.
    """
    if not isinstance(config, dict):
        return False
    owner = _automation_marker_owner(config)
    if owner is not None:
        return owner == spec["id"]
    return config.get("alias") == f"OffGrid: {spec['title']}"


def _freezer_threshold(unit: str) -> Optional[Tuple[float, str]]:
    normalized = str(unit or "").strip().lower().replace(" ", "")
    if normalized in ("°f", "f", "fahrenheit"):
        return 8.0, "8°F"
    if normalized in ("°c", "c", "celsius"):
        return -13.0, "-13°C"
    return None


class HomeSetupError(Exception):
    """A guided setup step failed in a way the browser can explain."""


def _normalise_url(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        raw = DEFAULT_URL
    if "://" not in raw:
        raw = "http://" + raw
    raw = raw.rstrip("/")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HomeSetupError(
            "Enter the Home Assistant address, for example http://homeassistant.local:8123"
        )
    if len(raw) > 2048:
        raise HomeSetupError("that Home Assistant address is too long")
    return raw


def _clean_token(value: Any) -> str:
    token = str(value or "").strip()
    if not token:
        raise HomeSetupError(
            "Create a long-lived access token in Home Assistant: Profile → Security → "
            "Long-lived access tokens → Create token."
        )
    if len(token) > 8192:
        raise HomeSetupError("that access token is too long")
    if any(ord(character) < 32 or ord(character) > 126 for character in token):
        raise HomeSetupError("that access token contains invalid characters")
    return token


def _number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _friendly_name(entity_id: str, attributes: Dict[str, Any]) -> str:
    name = str(attributes.get("friendly_name") or "").strip()
    if not name:
        name = entity_id.split(".", 1)[-1].replace("_", " ").strip().title()
    return name[:100] or entity_id


def _point_spec(entity_id: str, state: str, attributes: Dict[str, Any]) -> Dict[str, Any]:
    """Turn one Home Assistant state into a safe OffGrid point."""
    domain = entity_id.split(".", 1)[0].lower()
    if domain not in SAFE_DOMAINS:
        return {}
    available = str(state or "").strip().lower() not in STATES_WITHOUT_VALUE
    unit = str(attributes.get("unit_of_measurement") or "").strip()[:24]
    device_class = str(attributes.get("device_class") or "").strip()[:48]
    kind = domain
    writable = domain in ("light", "switch", "fan", "input_boolean")
    minimum = maximum = None

    if domain == "input_boolean":
        kind = "switch"
    elif domain == "binary_sensor":
        kind = "binary_sensor"
        writable = False
    elif domain == "sensor":
        state_number = _number(state)
        kind = "gauge" if unit or state_number is not None else "sensor"
        writable = False
    elif domain in ("number", "input_number"):
        minimum = _number(attributes.get("min"))
        maximum = _number(attributes.get("max"))
        if minimum is None or maximum is None or minimum > maximum:
            # Without a declared safe range OffGrid cannot write this value.
            kind = "gauge" if unit or _number(state) is not None else "sensor"
            writable = False
            minimum = maximum = None
        else:
            kind = "number"
            writable = True
    elif domain in ("light", "switch", "fan"):
        kind = domain

    if not available:
        writable = False

    point: Dict[str, Any] = {
        "kind": kind,
        "entity": entity_id,
        "writable": writable,
    }
    if unit:
        point["unit"] = unit
    if device_class:
        point["device_class"] = device_class
    if minimum is not None and maximum is not None:
        point["min"] = minimum
        point["max"] = maximum
    if kind == "number":
        point["value_service"] = "set_value"
        point["value_field"] = "value"
    return point


def _group_for(kind: str) -> str:
    if kind in ("light", "switch", "fan"):
        return "Lights & switches"
    if kind == "number":
        return "Numbers"
    return "Sensors"


def _entity_options(states: List[Any]) -> Tuple[List[Dict[str, Any]], bool]:
    options: List[Dict[str, Any]] = []
    seen = set()
    truncated = False
    for item in states:
        if not isinstance(item, dict):
            continue
        entity_id = str(item.get("entity_id") or "").strip()
        if "." not in entity_id or entity_id in seen:
            continue
        domain = entity_id.split(".", 1)[0].lower()
        if domain not in SAFE_DOMAINS:
            continue
        seen.add(entity_id)
        if len(options) >= MAX_ENTITIES:
            truncated = True
            break
        attributes = item.get("attributes")
        attributes = attributes if isinstance(attributes, dict) else {}
        state = str(item.get("state") or "")[:80]
        spec = _point_spec(entity_id, state, attributes)
        if not spec:
            continue
        available = state.strip().lower() not in STATES_WITHOUT_VALUE
        kind = str(spec["kind"])
        options.append(
            {
                "entity_id": entity_id,
                "name": _friendly_name(entity_id, attributes),
                "domain": domain,
                "kind": kind,
                "group": _group_for(kind),
                "unit": str(spec.get("unit") or ""),
                "device_class": str(spec.get("device_class") or ""),
                "state": state,
                "available": available,
                "writable": bool(spec.get("writable")),
                "min": spec.get("min"),
                "max": spec.get("max"),
                # Safe entities are selected by default.  Unknown/unavailable
                # entities stay unchecked until Home Assistant reports a value.
                "selected": available,
            }
        )
    options.sort(key=lambda item: (GROUP_ORDER.index(item["group"]), item["name"].lower(), item["entity_id"]))
    return options, truncated


def _error_message(exc: DeviceError, url: str) -> str:
    text = str(exc)
    lowered = text.lower()
    if "http 401" in lowered or "http 403" in lowered:
        return (
            "Home Assistant rejected that access token. Create a new long-lived token "
            "in Profile → Security, then try again."
        )
    if "http 404" in lowered:
        return (
            "That address answered, but it does not look like Home Assistant. "
            "Check the address and port (usually 8123)."
        )
    if "public" in lowered or "private" in lowered:
        return (
            "OffGrid only connects to Home Assistant on your local network. "
            "Use its local address, not a cloud address."
        )
    if "failed" in lowered or "resolve" in lowered:
        return (
            f"Could not reach Home Assistant at {url}. Check that it is on, on the "
            "same network, and that the address is correct."
        )
    return text


class HomeSetup:
    """The small server-side engine behind the Studio home panel."""

    def __init__(
        self, config: Any, workspace: Path, *, clock: Any = None
    ) -> None:
        self.config = config
        self.workspace = Path(workspace).expanduser().resolve()
        self._clock = clock or time.time
        configured = str(
            getattr(config, "devices_file", ".offgrid/devices.json")
            or ".offgrid/devices.json"
        )
        path = Path(configured).expanduser()
        if not path.is_absolute():
            path = self.workspace / path
        try:
            path.resolve().relative_to(self.workspace)
        except ValueError as exc:
            raise HomeSetupError(
                "the device registry must stay inside the OffGrid workspace"
            ) from exc
        self.registry_path = path
        self.undo_path = self.registry_path.parent / UNDO_FILENAME
        self.recipe_path = self.registry_path.parent / RECIPE_FILENAME

    def _private_token_path(self, relative: str) -> Path:
        path = Path(str(relative or ""))
        if not path.is_absolute():
            path = self.workspace / path
        try:
            resolved = path.resolve()
            resolved.relative_to(self.workspace)
        except (OSError, RuntimeError, ValueError) as exc:
            raise HomeSetupError(
                "the private Home Assistant token file must stay inside the OffGrid "
                "workspace. Reconnect Home Assistant."
            ) from exc
        return resolved

    # -- status ----------------------------------------------------------
    def status(
        self,
        reconcile_recipes: bool = True,
        *,
        trusted_recipe: Optional[str] = None,
    ) -> Dict[str, Any]:
        manager = DeviceManager(self.workspace, self.config)
        devices = []
        tokens_present = []
        for device in manager.devices.values():
            if device.adapter != "homeassistant":
                continue
            token_file = str(device.config.get("token_file") or "")
            token_present = False
            if token_file:
                try:
                    token_present = self._private_token_path(token_file).is_file()
                except HomeSetupError:
                    pass
            tokens_present.append(token_present)
            devices.append(
                {
                    "name": device.name,
                    "adapter": device.adapter,
                    "points": len(device.points),
                    "url": str(device.config.get("url") or ""),
                    "has_private_token": token_present,
                }
            )
        return {
            "available": True,
            "connected": bool(devices),
            "policy": manager.policy,
            "devices": devices,
            "warnings": list(manager.warnings),
            "token_present": any(tokens_present),
            "undo": self._undo_status(),
            "recipes": self._recipe_status(
                manager,
                reconcile=reconcile_recipes,
                trusted_recipe=trusted_recipe,
            ),
            "defaults": {
                "url": DEFAULT_URL,
                "name": DEFAULT_NAME,
                "read_only": True,
            },
        }

    # -- connection test and discovery -----------------------------------
    def scan(self, url: Any, token: Any) -> Dict[str, Any]:
        target = _normalise_url(url)
        secret = _clean_token(token)
        states = self._states(target, secret)
        options, truncated = _entity_options(states)
        if not options:
            raise HomeSetupError(
                "Home Assistant answered, but no supported lights, switches, fans, "
                "sensors or numbers were found. Add a device in Home Assistant first."
            )
        return {
            "ok": True,
            "url": target,
            "entities": options,
            "count": len(options),
            "truncated": truncated,
            "note": (
                "Read-only is the default. Control of lights and switches is a separate "
                "opt-in on the next step."
            ),
        }

    # -- preview and save ------------------------------------------------
    def preview(
        self,
        url: Any,
        token: Any,
        name: Any,
        entities: Any,
        allow_control: bool = False,
    ) -> Dict[str, Any]:
        prepared = self._prepare_connection(
            url, token, name, entities, allow_control=allow_control
        )
        policy = prepared["actual_policy"]
        policy_allows_control = policy in ("ask", "auto")
        devices = []
        for point_name, point in prepared["points"].items():
            option = next(
                item
                for item in prepared["chosen"]
                if item["entity_id"] == point["entity"]
            )
            if point["writable"] and policy_allows_control:
                access = "ask" if policy == "ask" else "control"
            else:
                access = "read-only"
            devices.append(
                {
                    "entity_id": point["entity"],
                    "name": option["name"],
                    "point": point_name,
                    "kind": point["kind"],
                    "access": access,
                }
            )
        requested_control = bool(allow_control) and any(
            point["writable"] for point in prepared["points"].values()
        )
        changes = [
            f'Add "{prepared["device_name"]}" with {len(prepared["points"])} device(s).'
        ]
        if prepared["policy_action"] == "set":
            changes.append(f"Set the device policy to {policy}.")
        else:
            changes.append(f"Keep the existing device policy ({policy}).")
        if requested_control and not policy_allows_control:
            changes.append(
                "Control was requested, but the existing read-only policy will keep writes blocked."
            )
        elif requested_control:
            changes.append("Control will be available for the switchable devices above.")
        else:
            changes.append("No new device control will be enabled.")
        changes.append("Nothing is saved or enabled until you confirm.")
        return {
            "ok": True,
            "dry_run": True,
            "device": prepared["device_name"],
            "url": prepared["target"],
            "count": len(devices),
            "entities": devices,
            "policy": policy,
            "policy_before": prepared["policy_before"],
            "policy_action": prepared["policy_action"],
            "policy_preserved": prepared["policy_preserved"],
            "devices_before": prepared["entries_before"],
            "devices_after": len(prepared["registry"]["devices"]),
            "control": requested_control and policy_allows_control,
            "changes": changes,
            "writes": [
                self._relative_label(self.registry_path),
                prepared["token_relative"],
                self._relative_label(self.undo_path),
            ],
            "message": "Preview only. Nothing has been saved or enabled.",
        }

    def connect(
        self,
        url: Any,
        token: Any,
        name: Any,
        entities: Any,
        allow_control: bool = False,
    ) -> Dict[str, Any]:
        prepared = self._prepare_connection(
            url, token, name, entities, allow_control=allow_control
        )
        registry_path = self.registry_path
        token_path = prepared["token_path"]
        token_existed = token_path.is_file()
        token_before = None
        if token_existed:
            try:
                token_before = token_path.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                raise HomeSetupError(
                    "the existing private token file could not be read; it was not changed"
                ) from exc

        undo = {
            "version": UNDO_VERSION,
            "device": prepared["device_name"],
            "token_file": prepared["token_relative"],
            "token_sha256": hashlib.sha256(
                prepared["secret"].encode("utf-8")
            ).hexdigest(),
            "before_registry_text": prepared["before_text"],
            "after_registry": prepared["registry"],
        }
        try:
            self._write_private(token_path, prepared["secret"])
            self._write_json(registry_path, prepared["registry"])
            self._write_json(self.undo_path, undo)
        except Exception:
            self._restore_failed_connect(
                registry_path,
                prepared["before_text"],
                token_path,
                token_existed,
                token_before,
            )
            raise

        return {
            "ok": True,
            "dry_run": False,
            "device": prepared["device_name"],
            "points": len(prepared["points"]),
            "policy": prepared["actual_policy"],
            "policy_preserved": prepared["policy_preserved"],
            "undo": self._undo_status(),
            "message": (
                f"Connected {len(prepared['points'])} device(s) from Home Assistant."
                + (
                    " Existing device policy was kept."
                    if prepared["policy_preserved"]
                    else ""
                )
            ),
            "status": self.status(),
        }

    # -- recipes ---------------------------------------------------------
    def _recipe_candidates(self, manager: DeviceManager) -> List[Dict[str, Any]]:
        candidates: List[Dict[str, Any]] = []
        for device in sorted(manager.devices.values(), key=lambda item: item.name):
            if device.adapter != "homeassistant":
                continue
            for point_name, point in sorted(device.points.items()):
                entity = str(point.config.get("entity") or "").strip()
                if "." not in entity:
                    continue
                entity_domain = entity.split(".", 1)[0].strip().lower()
                description = str(point.description or "").strip()
                name = description or point_name.replace("_", " ").strip()
                candidates.append(
                    {
                        "device": device.name,
                        "entity": entity,
                        "entity_domain": entity_domain,
                        "name": name,
                        "kind": str(point.kind or ""),
                        "unit": str(point.config.get("unit") or "").strip(),
                        "device_class": str(
                            point.config.get("device_class") or ""
                        ).strip().lower(),
                        "writable": bool(point.writable),
                        "text": " ".join((point_name, description, entity)).lower(),
                    }
                )
        return candidates

    @staticmethod
    def _recipe_card(
        spec: Dict[str, Any],
        *,
        reason: str = "",
        preview: Optional[str] = None,
        home: str = "",
        entity: str = "",
        entity_name: str = "",
        candidates: Optional[List[Dict[str, Any]]] = None,
        selection_required: bool = False,
        **extra: Any,
    ) -> Dict[str, Any]:
        options = list(candidates or [])
        card = {
            "id": spec["id"],
            "title": spec["title"],
            "action": spec["action"],
            "preview": preview or "",
            "available": bool(home or (selection_required and options)),
            "reason": reason,
            "home": home,
            "entity": entity,
            "entity_id": entity,
            "entity_name": entity_name,
            "candidates": options,
            "selection_required": bool(selection_required),
            "automation_id": _automation_id(spec["id"]),
            "enabled": False,
        }
        card.update(extra)
        return card

    @staticmethod
    def _recipe_option(
        candidate: Dict[str, Any], *, preview: str, **extra: Any
    ) -> Dict[str, Any]:
        option = {
            "home": candidate["device"],
            "entity": candidate["entity"],
            "entity_id": candidate["entity"],
            "entity_name": candidate["name"],
            "preview": preview,
        }
        option.update(extra)
        return option

    @staticmethod
    def _unique_recipe_options(
        options: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        unique: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for option in options:
            unique.setdefault((option["home"], option["entity"]), option)
        return list(unique.values())

    def _selected_recipe_card(
        self,
        spec: Dict[str, Any],
        options: List[Dict[str, Any]],
        expected_home: Any = None,
        expected_entity: Any = None,
    ) -> Dict[str, Any]:
        options = self._unique_recipe_options(options)
        expected_home = str(expected_home or "").strip()[:100]
        expected_entity = str(expected_entity or "").strip()[:200]

        if len(options) == 1:
            option = options[0]
            if (
                (expected_home and expected_home != option["home"])
                or (expected_entity and expected_entity != option["entity"])
            ):
                return self._stale_recipe_card(
                    spec, options, expected_home, expected_entity
                )
            return self._recipe_card(
                spec,
                preview=option["preview"],
                home=option["home"],
                entity=option["entity"],
                entity_name=option["entity_name"],
                candidates=options,
                **{
                    key: option[key]
                    for key in ("threshold", "threshold_label")
                    if key in option
                },
            )

        if not expected_home or not expected_entity:
            return self._recipe_card(
                spec,
                reason=(
                    "Multiple matching entities were found. Choose a home and "
                    "the exact entity ID before enabling."
                ),
                preview=(
                    "Choose a home and entity to see exactly what this recipe "
                    "will do."
                ),
                candidates=options,
                selection_required=True,
            )

        for option in options:
            if option["home"] == expected_home and option["entity"] == expected_entity:
                return self._recipe_card(
                    spec,
                    preview=option["preview"],
                    home=option["home"],
                    entity=option["entity"],
                    entity_name=option["entity_name"],
                    candidates=options,
                    **{
                        key: option[key]
                        for key in ("threshold", "threshold_label")
                        if key in option
                    },
                )
        return self._stale_recipe_card(
            spec, options, expected_home, expected_entity
        )

    @staticmethod
    def _stale_recipe_card(
        spec: Dict[str, Any],
        options: List[Dict[str, Any]],
        expected_home: str,
        expected_entity: str,
    ) -> Dict[str, Any]:
        if len(options) == 1:
            option = options[0]
            target = f'"{option["home"]}"'
            if expected_entity and expected_entity != option["entity"]:
                target += f' / "{option["entity"]}"'
            reason = (
                f'"{spec["title"]}" now targets {target}, not '
                f'"{expected_home or expected_entity}". Refresh the Home panel '
                "and check the target before enabling."
            )
        else:
            reason = (
                "The selected home and entity are no longer available for "
                f'"{spec["title"]}". Refresh the Home panel and choose again.'
            )
        return HomeSetup._recipe_card(spec, reason=reason, candidates=options)

    def _select_recipe(
        self,
        recipe_id: str,
        manager: DeviceManager,
        expected_home: Any = None,
        expected_entity: Any = None,
    ) -> Dict[str, Any]:
        spec = RECIPE_BY_ID[recipe_id]
        candidates = self._recipe_candidates(manager)

        if recipe_id == "freezer-too-warm":
            options: List[Dict[str, Any]] = []
            for candidate in candidates:
                if candidate["kind"] not in ("sensor", "gauge"):
                    continue
                if candidate["entity_domain"] != "sensor":
                    continue
                if "freezer" not in candidate["text"]:
                    continue
                threshold = _freezer_threshold(candidate["unit"])
                if threshold is None:
                    continue
                value, label = threshold
                options.append(
                    self._recipe_option(
                        candidate,
                        preview=(
                            f'In "{candidate["device"]}", if '
                            f'"{candidate["name"]}" rises above {label} for 10 '
                            "minutes, Home Assistant will show a persistent "
                            'notification: "Freezer too warm."'
                        ),
                        threshold=value,
                        threshold_label=label,
                    )
                )
            if not options:
                return self._recipe_card(spec, reason=spec["missing"])
            return self._selected_recipe_card(
                spec, options, expected_home, expected_entity
            )

        if recipe_id == "porch-light-at-sunset":
            matches = [
                candidate
                for candidate in candidates
                if candidate["kind"] == "light"
                and candidate["entity_domain"] == "light"
                and "porch" in candidate["text"]
            ]
            if not matches:
                return self._recipe_card(spec, reason=spec["missing"])
            writable = [candidate for candidate in matches if candidate["writable"]]
            if not writable:
                return self._recipe_card(
                    spec,
                    reason=(
                        "The porch light is connected read-only. Reconnect Home "
                        "Assistant with light control allowed to use this recipe."
                    ),
                )
            if manager.policy != "auto":
                return self._recipe_card(
                    spec,
                    reason=(
                        "Automatic sunset control requires the home's write policy "
                        f"to be auto; it is currently {manager.policy}. Change it to "
                        "auto to use this recipe."
                    ),
                )
            options = [
                self._recipe_option(
                    candidate,
                    preview=(
                        f'In "{candidate["device"]}", at sunset, Home Assistant '
                        f'will turn on "{candidate["name"]}".'
                    ),
                )
                for candidate in writable
            ]
            return self._selected_recipe_card(
                spec, options, expected_home, expected_entity
            )

        leak_terms = ("leak", "moisture", "flood", "water leak", "water sensor")
        matches = [
            candidate
            for candidate in candidates
            if candidate["kind"] == "binary_sensor"
            and candidate["entity_domain"] == "binary_sensor"
            and (
                candidate["device_class"] in ("moisture", "water", "leak")
                or any(term in candidate["text"] for term in leak_terms)
            )
        ]
        if not matches:
            return self._recipe_card(spec, reason=spec["missing"])
        options = [
            self._recipe_option(
                candidate,
                preview=(
                    f'In "{candidate["device"]}", if "{candidate["name"]}" '
                    'reports wet, Home Assistant will show a persistent '
                    'notification: "Water leak detected."'
                ),
            )
            for candidate in matches
        ]
        return self._selected_recipe_card(
            spec, options, expected_home, expected_entity
        )

    @staticmethod
    def _automation_path(automation_id: str) -> str:
        return "/api/config/automation/config/" + urllib.parse.quote(
            automation_id, safe=""
        )

    def _check_recipe_automation(
        self, manager: DeviceManager, device: Any, automation_id: str
    ) -> Tuple[str, bool]:
        """Return the automation state and whether the URL should be skipped.

        A 404 is a definite missing automation; other failures (unreachable,
        refused token, malformed answer) are unverified.  Once a home has
        failed, the caller skips its remaining recipe checks so an offline
        Home Assistant costs one timeout rather than three.
        """

        try:
            client = _HttpClient(
                str(device.config.get("url") or ""),
                token=self._recipe_token(device),
                timeout=3.0,
                allow_public=bool(getattr(manager, "allow_public", False)),
            )
            client.json("GET", self._automation_path(automation_id))
        except DeviceError as exc:
            if _is_http_status(exc, 404):
                return "missing", False
            return "unverified", True
        except HomeSetupError:
            return "unverified", True
        return "active", False

    def _recipe_status(
        self,
        manager: DeviceManager,
        *,
        reconcile: bool = True,
        trusted_recipe: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        state = self._read_recipe_state()
        entries = state["recipes"]
        now = int(self._clock())
        home_devices = [
            device
            for device in manager.devices.values()
            if device.adapter == "homeassistant"
        ]
        only_home = home_devices[0] if len(home_devices) == 1 else None
        failed_urls: set[str] = set()
        changed = False
        result: List[Dict[str, Any]] = []

        for spec in HOME_RECIPES:
            identifier = spec["id"]
            item = self._select_recipe(identifier, manager)
            entry = entries.get(identifier)
            if isinstance(entry, dict):
                selected = self._select_recipe(
                    identifier,
                    manager,
                    entry.get("device"),
                    entry.get("entity"),
                )
                if selected["available"] and selected["home"]:
                    item = selected

            device = manager.devices.get(item["home"])
            home_url = (
                str(device.config.get("url") or "") if device else ""
            )
            locally_enabled = bool(
                item["available"]
                and isinstance(entry, dict)
                and entry.get("automation_id") == item["automation_id"]
                and entry.get("device") == item["home"]
                and entry.get("entity") == item["entity"]
                and entry.get("url") == home_url
            )

            target_device = device
            if target_device is None and isinstance(entry, dict):
                target_device = manager.devices.get(
                    str(entry.get("device") or "")
                )
            if target_device is None:
                target_device = only_home
            target_url = (
                str(target_device.config.get("url") or "")
                if target_device is not None
                else ""
            )

            automation_state = "unverified"
            last_checked: Optional[int] = None
            if not reconcile:
                # An already-enabled response skips rechecks and trusts the
                # exact local record written by a previous successful enable.
                if locally_enabled:
                    automation_state = "active"
                    last_checked = now
            elif identifier == trusted_recipe and locally_enabled:
                # A successful POST already proved this automation exists.
                # Re-reading it immediately can race Home Assistant's config
                # reload and wrongly trigger the 404 cleanup below.
                automation_state = "active"
                last_checked = now
            elif target_device is not None and target_url:
                if target_url in failed_urls:
                    automation_state = "unverified"
                    last_checked = now
                else:
                    automation_state, failed = self._check_recipe_automation(
                        manager, target_device, item["automation_id"]
                    )
                    last_checked = now
                    if failed:
                        failed_urls.add(target_url)
                    if (
                        automation_state == "missing"
                        and isinstance(entry, dict)
                        and entry.get("automation_id") == item["automation_id"]
                        and entry.get("device") == target_device.name
                        and entry.get("url") == target_url
                    ):
                        del entries[identifier]
                        changed = True

            item["automation_state"] = automation_state
            item["last_checked"] = last_checked
            item["enabled"] = bool(
                locally_enabled and automation_state != "missing"
            )
            if not item["available"] and isinstance(entry, dict):
                item["reason"] = (
                    item["reason"]
                    + " An automation enabled earlier may still be active in "
                    "Home Assistant."
                ).strip()
            result.append(item)

        if changed:
            try:
                self._write_json(self.recipe_path, state)
            except HomeSetupError:
                # The in-memory result still reports the definite 404; the next
                # status load will retry the cleanup.
                pass
        return result

    def _read_recipe_state(self) -> Dict[str, Any]:
        empty = {"version": RECIPE_VERSION, "recipes": {}}
        if not self.recipe_path.is_file():
            return empty
        try:
            raw = json.loads(self.recipe_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return empty
        if not isinstance(raw, dict) or raw.get("version") != RECIPE_VERSION:
            return empty
        recipes = raw.get("recipes")
        if not isinstance(recipes, dict):
            return empty
        return {"version": RECIPE_VERSION, "recipes": recipes}

    def _recipe_token(self, device: Any) -> str:
        relative = str(device.config.get("token_file") or "")
        if relative:
            path = self._private_token_path(relative)
            if not path.is_file():
                raise HomeSetupError(
                    "the private Home Assistant token file is missing or is not a "
                    "regular file. Reconnect Home Assistant."
                )
            try:
                token = path.read_text(encoding="utf-8").strip()
            except (OSError, UnicodeError) as exc:
                raise HomeSetupError(
                    "the private Home Assistant token could not be read. Reconnect Home Assistant."
                ) from exc
            if not token:
                raise HomeSetupError(
                    "the private Home Assistant token is empty. Reconnect Home Assistant."
                )
            try:
                return _clean_token(token)
            except HomeSetupError as exc:
                raise HomeSetupError(
                    "the private Home Assistant token is invalid. Reconnect Home Assistant."
                ) from exc

        env_name = str(device.config.get("token_env") or "").strip()
        if env_name:
            token = str(os.environ.get(env_name) or "").strip()
            if not token:
                raise HomeSetupError(
                    f"the Home Assistant token environment variable {env_name} is not set"
                )
            try:
                return _clean_token(token)
            except HomeSetupError as exc:
                raise HomeSetupError(
                    "the private Home Assistant token is invalid. Reconnect Home Assistant."
                ) from exc

        raise HomeSetupError(
            "the private Home Assistant token is missing. Reconnect Home Assistant."
        )

    def _recipe_error(self, exc: DeviceError, url: str) -> str:
        if _is_http_status(exc, 401) or _is_http_status(exc, 403):
            return (
                "Home Assistant rejected the recipe. Use an administrator long-lived "
                "token in Profile → Security, then reconnect."
            )
        if _is_http_status(exc, 404):
            return (
                "Home Assistant could not create the automation. Check that this token "
                "belongs to an administrator and that the configuration API is available."
            )
        return f"Home Assistant could not enable that recipe: {_error_message(exc, url)}"

    @staticmethod
    def _recipe_ownership_error(spec: Dict[str, Any], action: str) -> str:
        automation_id = _automation_id(spec["id"])
        return (
            f'OffGrid found an ownership conflict at "{automation_id}" in Home '
            "Assistant: an automation already exists there but is not confirmed "
            f"as OffGrid's \"{spec['title']}\" recipe, so OffGrid will not {action} "
            "it. Rename or remove that automation in Home Assistant first."
        )

    def _recipe_remove_error(self, exc: DeviceError, url: str) -> str:
        if _is_http_status(exc, 401) or _is_http_status(exc, 403):
            return (
                "Home Assistant rejected the recipe removal. Use an administrator "
                "long-lived token in Profile → Security, then reconnect."
            )
        if _is_http_status(exc, 404):
            return (
                "Home Assistant could not find that automation. Refresh the Home "
                "panel and try again."
            )
        return f"Home Assistant could not remove that recipe: {_error_message(exc, url)}"

    @staticmethod
    def _existing_automation(client: _HttpClient, path: str) -> Optional[Any]:
        """Fetch an automation config, treating only a definite 404 as absent."""
        try:
            config = client.json("GET", path)
        except DeviceError as exc:
            if _is_http_status(exc, 404):
                return None
            raise
        # A malformed successful answer is still an existing automation.  Do not
        # mistake it for a missing one and overwrite it.
        return {} if config is None else config

    @staticmethod
    def _automation_payload(
        spec: Dict[str, Any], selection: Dict[str, Any]
    ) -> Dict[str, Any]:
        recipe_id = spec["id"]
        automation_id = _automation_id(recipe_id)
        payload: Dict[str, Any] = {
            "id": automation_id,
            "alias": f"OffGrid: {spec['title']}",
            "description": (
                f"{selection['preview']}\n\n"
                f"{_recipe_marker(recipe_id)}\n"
                "Managed by OffGrid Studio. Remove this automation from the "
                "recipe card in OffGrid."
            ),
            "mode": "single",
            "condition": [],
        }
        if recipe_id == "freezer-too-warm":
            payload["trigger"] = [
                {
                    "platform": "numeric_state",
                    "entity_id": selection["entity"],
                    "above": selection["threshold"],
                    "for": {"minutes": 10},
                }
            ]
            payload["action"] = [
                {
                    "service": "persistent_notification.create",
                    "data": {
                        "title": spec["title"],
                        "message": (
                            f'{selection["entity_name"]} has been above '
                            f'{selection["threshold_label"]} for 10 minutes.'
                        ),
                        "notification_id": automation_id,
                    },
                }
            ]
        elif recipe_id == "porch-light-at-sunset":
            payload["trigger"] = [{"platform": "sun", "event": "sunset"}]
            payload["action"] = [
                {
                    "service": "light.turn_on",
                    "target": {"entity_id": selection["entity"]},
                }
            ]
        else:
            payload["trigger"] = [
                {
                    "platform": "state",
                    "entity_id": selection["entity"],
                    "to": "on",
                }
            ]
            payload["action"] = [
                {
                    "service": "persistent_notification.create",
                    "data": {
                        "title": spec["title"],
                        "message": (
                            f'{selection["entity_name"]} reports wet. '
                            "Check for water near the sensor."
                        ),
                        "notification_id": automation_id,
                    },
                }
            ]
        return payload

    def enable_recipe(
        self,
        recipe_id: Any,
        expected_home: Any = None,
        expected_entity: Any = None,
    ) -> Dict[str, Any]:
        identifier = str(recipe_id or "").strip()
        spec = RECIPE_BY_ID.get(identifier)
        if spec is None:
            raise HomeSetupError("unknown recipe")

        manager = DeviceManager(self.workspace, self.config)
        selection = self._select_recipe(
            identifier, manager, expected_home, expected_entity
        )
        if not selection["available"]:
            raise HomeSetupError(selection["reason"] or spec["missing"])
        if selection["selection_required"]:
            raise HomeSetupError(selection["reason"])

        expected = str(expected_home or "").strip()[:100]
        expected_id = str(expected_entity or "").strip()[:200]
        if expected and expected != selection["home"]:
            raise HomeSetupError(
                f'"{spec["title"]}" now targets "{selection["home"]}", not '
                f'"{expected}". Refresh the Home panel and check the target home '
                "before enabling."
            )
        if expected_id and expected_id != selection["entity"]:
            raise HomeSetupError(
                f'"{spec["title"]}" now targets {selection["entity"]!r}, not '
                f'{expected_id!r}. Refresh the Home panel and check the exact '
                "entity ID before enabling."
            )

        device = manager.devices.get(selection["home"])
        if device is None:
            raise HomeSetupError("the Home Assistant connection is no longer available")
        url = str(device.config.get("url") or "")

        state = self._read_recipe_state()
        existing = state["recipes"].get(identifier)
        already_enabled = bool(
            isinstance(existing, dict)
            and existing.get("automation_id") == selection["automation_id"]
            and existing.get("device") == selection["home"]
            and existing.get("entity") == selection["entity"]
            and existing.get("url") == url
        )
        if already_enabled:
            return {
                "ok": True,
                "already_enabled": True,
                "recipe": identifier,
                "message": (
                    f'"{spec["title"]}" is already enabled in '
                    f'"{selection["home"]}".'
                ),
                "status": self.status(reconcile_recipes=False),
            }

        token = self._recipe_token(device)
        payload = self._automation_payload(spec, selection)
        path = "/api/config/automation/config/" + urllib.parse.quote(
            selection["automation_id"], safe=""
        )
        try:
            client = _HttpClient(
                url,
                token=token,
                timeout=8.0,
                allow_public=bool(getattr(manager, "allow_public", False)),
            )
            existing_config = self._existing_automation(client, path)
            if existing_config is not None and not _automation_owned_by(
                existing_config, spec
            ):
                raise HomeSetupError(
                    self._recipe_ownership_error(spec, "overwrite")
                )
            client.json("POST", path, payload)
        except DeviceError as exc:
            raise HomeSetupError(self._recipe_error(exc, url)) from exc

        state["recipes"][identifier] = {
            "automation_id": selection["automation_id"],
            "device": selection["home"],
            "entity": selection["entity"],
            "url": url,
        }
        try:
            self._write_json(self.recipe_path, state)
        except HomeSetupError as exc:
            raise HomeSetupError(
                "Home Assistant enabled the recipe, but OffGrid could not save its "
                "enabled state. The automation is active; reconnect if the card does "
                "not show it as enabled."
            ) from exc

        return {
            "ok": True,
            "already_enabled": False,
            "recipe": identifier,
            "message": f'Enabled "{spec["title"]}" in "{selection["home"]}".',
            "status": self.status(trusted_recipe=identifier),
        }

    def remove_recipe(
        self,
        recipe_id: Any,
        expected_home: Any = None,
        expected_entity: Any = None,
    ) -> Dict[str, Any]:
        """Remove one OffGrid-owned recipe automation without touching others."""
        identifier = str(recipe_id or "").strip()
        spec = RECIPE_BY_ID.get(identifier)
        if spec is None:
            raise HomeSetupError("unknown recipe")

        manager = DeviceManager(self.workspace, self.config)
        state = self._read_recipe_state()
        existing = state["recipes"].get(identifier)
        if not isinstance(existing, dict):
            raise HomeSetupError(
                f'"{spec["title"]}" is not enabled by OffGrid, so there is no '
                "managed automation to remove."
            )

        automation_id = _automation_id(identifier)
        if existing.get("automation_id") != automation_id:
            raise HomeSetupError(
                "the saved recipe state is invalid; nothing was removed"
            )
        device_name = str(existing.get("device") or "")
        device = manager.devices.get(device_name)
        if device is None:
            raise HomeSetupError(
                "the Home Assistant connection for this recipe is no longer "
                "available; nothing was removed"
            )
        url = str(device.config.get("url") or "")
        if not url or existing.get("url") != url:
            raise HomeSetupError(
                "the Home Assistant connection changed since this recipe was "
                "enabled. Reconnect it or re-enable the recipe before removing it."
            )

        expected = str(expected_home or "").strip()[:100]
        expected_id = str(expected_entity or "").strip()[:200]
        if expected and expected != device_name:
            raise HomeSetupError(
                f'"{spec["title"]}" now uses "{device_name}", not "{expected}". '
                "Refresh the Home panel before removing it."
            )
        saved_entity = str(existing.get("entity") or "")
        if expected_id and expected_id != saved_entity:
            raise HomeSetupError(
                f'"{spec["title"]}" now uses {saved_entity!r}, not {expected_id!r}. '
                "Refresh the Home panel and check the target before removing it."
            )

        token = self._recipe_token(device)
        path = "/api/config/automation/config/" + urllib.parse.quote(
            automation_id, safe=""
        )
        try:
            client = _HttpClient(
                url,
                token=token,
                timeout=8.0,
                allow_public=bool(getattr(manager, "allow_public", False)),
            )
            config = self._existing_automation(client, path)
        except DeviceError as exc:
            raise HomeSetupError(self._recipe_remove_error(exc, url)) from exc

        if config is not None and not _automation_owned_by(config, spec):
            raise HomeSetupError(self._recipe_ownership_error(spec, "delete"))

        removed = config is not None
        if removed:
            try:
                client.request("DELETE", path)
            except DeviceError as exc:
                if not _is_http_status(exc, 404):
                    raise HomeSetupError(self._recipe_remove_error(exc, url)) from exc

        state["recipes"].pop(identifier, None)
        try:
            self._write_json(self.recipe_path, state)
        except HomeSetupError as exc:
            raise HomeSetupError(
                "OffGrid could not save its local recipe state. Refresh the Home "
                "panel; Home Assistant may already reflect the removal."
            ) from exc

        if removed:
            message = f'Removed "{spec["title"]}" from "{device_name}".'
        else:
            message = (
                f'"{spec["title"]}" was already absent from Home Assistant; '
                "OffGrid cleared its local record."
            )
        return {
            "ok": True,
            "removed": removed,
            "already_removed": not removed,
            "recipe": identifier,
            "message": message,
            "status": self.status(),
        }

    def disable_recipe(
        self,
        recipe_id: Any,
        expected_home: Any = None,
        expected_entity: Any = None,
    ) -> Dict[str, Any]:
        """Alias for remove_recipe, matching the UI's disable/remove wording."""
        return self.remove_recipe(recipe_id, expected_home, expected_entity)

    # -- undo ------------------------------------------------------------
    def undo(self) -> Dict[str, Any]:
        payload = self._undo_payload(required=True)
        device = payload.get("device")
        if not isinstance(device, str) or not device:
            raise HomeSetupError("the guided home undo data is invalid; nothing was undone")
        after = payload.get("after_registry")
        if not isinstance(after, dict):
            raise HomeSetupError("the guided home undo data is invalid; nothing was undone")
        if self._undo_device_entry(payload) is None:
            raise HomeSetupError("the guided home undo data is invalid; nothing was undone")
        before_text = payload.get("before_registry_text")
        if before_text is not None and not isinstance(before_text, str):
            raise HomeSetupError("the guided home undo data is invalid; nothing was undone")
        if before_text is not None:
            try:
                before = json.loads(before_text)
            except ValueError as exc:
                raise HomeSetupError(
                    "the guided home undo data is invalid; nothing was undone"
                ) from exc
            if not isinstance(before, dict):
                raise HomeSetupError(
                    "the guided home undo data is invalid; nothing was undone"
                )

        current = self._read_registry()
        if current != after:
            raise HomeSetupError(
                "the device registry changed after this guided connection, so it was not undone"
            )
        token_path = self._undo_token_path(payload)
        if token_path.exists():
            if not token_path.is_file():
                raise HomeSetupError(
                    "the private token path is not a file, so nothing was undone"
                )
            expected = payload.get("token_sha256")
            try:
                token_text = token_path.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                raise HomeSetupError(
                    "the private token file could not be read, so nothing was undone"
                ) from exc
            if not isinstance(expected, str) or hashlib.sha256(
                token_text.encode("utf-8")
            ).hexdigest() != expected:
                raise HomeSetupError(
                    "the private token file changed after this guided connection, so it was not undone"
                )

        try:
            if before_text is None:
                self.registry_path.unlink(missing_ok=True)
            else:
                self._write_private(self.registry_path, before_text)
        except OSError as exc:
            raise HomeSetupError(
                f"the previous device registry could not be restored: {exc}"
            ) from exc
        if token_path.exists():
            try:
                token_path.unlink()
            except OSError as exc:
                raise HomeSetupError(
                    "the device registry was restored, but the private token file could not be removed: "
                    + str(exc)
                ) from exc
        try:
            self.undo_path.unlink(missing_ok=True)
        except OSError:
            pass
        return {
            "ok": True,
            "device": device,
            "message": f"Undid the guided connection to {device}.",
            "status": self.status(),
        }

    def _prepare_connection(
        self,
        url: Any,
        token: Any,
        name: Any,
        entities: Any,
        allow_control: bool = False,
    ) -> Dict[str, Any]:
        target = _normalise_url(url)
        secret = _clean_token(token)
        try:
            device_name = _slug(name or DEFAULT_NAME, "home name")
        except DeviceError as exc:
            raise HomeSetupError(str(exc)) from exc
        if not isinstance(entities, list) or not entities:
            raise HomeSetupError("choose at least one device to connect")
        selected = []
        for item in entities[: MAX_ENTITIES + 1]:
            if not isinstance(item, str):
                raise HomeSetupError("the selected device list is invalid")
            if item not in selected:
                selected.append(item)
        if len(selected) > MAX_ENTITIES:
            raise HomeSetupError(f"choose at most {MAX_ENTITIES} devices")

        states = self._states(target, secret)
        options, _ = _entity_options(states)
        by_entity = {item["entity_id"]: item for item in options}
        unknown = [item for item in selected if item not in by_entity]
        if unknown:
            raise HomeSetupError(
                "some selected devices are no longer available in Home Assistant. "
                "Test the connection again and reselect them."
            )
        chosen = [by_entity[item] for item in selected]
        writable = any(item["writable"] for item in chosen)
        requested_policy = "auto" if allow_control and writable else "read-only"

        registry = self._read_registry()
        before_text = self._registry_text()
        policy_before_raw = registry.get("policy")
        policy_before = (
            str(policy_before_raw)
            if policy_before_raw in ("read-only", "ask", "auto")
            else "not set"
        )
        entries = registry.get("devices", [])
        if isinstance(entries, dict):
            entries = [dict(value, name=key) for key, value in entries.items()]
            registry["devices"] = entries
        if not isinstance(entries, list):
            raise HomeSetupError("the existing device registry is not valid; it was not changed")
        if any(isinstance(item, dict) and item.get("name") == device_name for item in entries):
            raise HomeSetupError(
                f'a home named "{device_name}" is already connected. Choose another name.'
            )
        entries_before = len(entries)

        points: Dict[str, Any] = {}
        for item in chosen:
            point_name = self._point_name(item, points)
            # Rebuild from the selected option so values that changed between
            # scan and save cannot change the meaning of the point.
            point = {
                "kind": item["kind"],
                "entity": item["entity_id"],
                # Even when an existing registry allows writes, a guided
                # connection that did not explicitly opt in stays read-only.
                "writable": bool(item["writable"]) and allow_control,
                "description": item["name"],
            }
            if item["unit"]:
                point["unit"] = item["unit"]
            if item.get("device_class"):
                point["device_class"] = item["device_class"]
            if item["min"] is not None and item["max"] is not None:
                point["min"] = item["min"]
                point["max"] = item["max"]
            if item["kind"] == "number":
                point["value_service"] = "set_value"
                point["value_field"] = "value"
            points[point_name] = point

        # One token file per home: adding a second Home Assistant must not
        # overwrite the credential used by the first.
        token_relative = f"{TOKEN_DIR}/home-assistant-{device_name}.token"
        token_path = self._private_token_path(token_relative)
        device = {
            "name": device_name,
            "adapter": "homeassistant",
            "url": target,
            "token_file": token_relative,
            "wait": 0.2,
            "points": points,
        }
        entries.append(device)
        registry["devices"] = entries
        policy_action = "preserved"
        if "policy" not in registry or registry.get("policy") not in ("read-only", "ask", "auto"):
            registry["policy"] = requested_policy
            policy_action = "set"
        actual_policy = str(registry.get("policy") or "read-only").lower()
        if actual_policy not in ("read-only", "ask", "auto"):
            actual_policy = "read-only"
            registry["policy"] = actual_policy
            policy_action = "set"
        return {
            "target": target,
            "secret": secret,
            "device_name": device_name,
            "chosen": chosen,
            "points": points,
            "registry": registry,
            "before_text": before_text,
            "entries_before": entries_before,
            "policy_before": policy_before,
            "policy_action": policy_action,
            "requested_policy": requested_policy,
            "actual_policy": actual_policy,
            "policy_preserved": actual_policy != requested_policy,
            "token_relative": token_relative,
            "token_path": token_path,
        }

    def _restore_failed_connect(
        self,
        registry_path: Path,
        before_text: Optional[str],
        token_path: Path,
        token_existed: bool,
        token_before: Optional[str],
    ) -> None:
        try:
            if before_text is None:
                registry_path.unlink(missing_ok=True)
            else:
                self._write_private(registry_path, before_text)
        except Exception:
            pass
        try:
            if token_existed and token_before is not None:
                self._write_private(token_path, token_before)
            elif not token_existed and token_path.exists():
                token_path.unlink()
        except Exception:
            pass

    def _undo_payload(self, required: bool = False) -> Optional[Dict[str, Any]]:
        if not self.undo_path.is_file():
            if required:
                raise HomeSetupError("there is no guided home connection to undo")
            return None
        try:
            payload = json.loads(self.undo_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            if required:
                raise HomeSetupError(
                    "the guided home undo data could not be read; nothing was undone"
                ) from exc
            return None
        if not isinstance(payload, dict) or payload.get("version") != UNDO_VERSION:
            if required:
                raise HomeSetupError(
                    "the guided home undo data is invalid; nothing was undone"
                )
            return None
        return payload

    def _undo_status(self) -> Dict[str, Any]:
        payload = self._undo_payload()
        if not payload:
            return {"available": False}
        device = payload.get("device")
        if not isinstance(device, str) or not device:
            return {"available": False}
        if self._undo_device_entry(payload) is None:
            return {"available": False}
        try:
            current = self._read_registry()
            if current != payload.get("after_registry"):
                return {"available": False}
            token_path = self._undo_token_path(payload)
            if token_path.exists():
                if not token_path.is_file():
                    return {"available": False}
                expected = payload.get("token_sha256")
                token_text = token_path.read_text(encoding="utf-8")
                if not isinstance(expected, str) or hashlib.sha256(
                    token_text.encode("utf-8")
                ).hexdigest() != expected:
                    return {"available": False}
        except (HomeSetupError, OSError, UnicodeError):
            return {"available": False}
        return {"available": True, "device": device}

    @staticmethod
    def _undo_device_entry(payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        device = payload.get("device")
        token_file = payload.get("token_file")
        after = payload.get("after_registry")
        if (
            not isinstance(device, str)
            or not device
            or not isinstance(token_file, str)
            or not isinstance(after, dict)
        ):
            return None
        entries = after.get("devices")
        if not isinstance(entries, list):
            return None
        for item in entries:
            if (
                isinstance(item, dict)
                and item.get("name") == device
                and item.get("token_file") == token_file
            ):
                return item
        return None

    def _undo_token_path(self, payload: Dict[str, Any]) -> Path:
        relative = payload.get("token_file")
        if not isinstance(relative, str) or not relative.strip():
            raise HomeSetupError("the guided home undo data is invalid; nothing was undone")
        try:
            return self._private_token_path(relative)
        except HomeSetupError as exc:
            raise HomeSetupError(
                "the guided home undo data points outside the workspace; nothing was undone"
            ) from exc

    def _registry_text(self) -> Optional[str]:
        if not self.registry_path.is_file():
            return None
        try:
            return self.registry_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise HomeSetupError(
                "the existing device registry could not be read; it was not changed"
            ) from exc

    def _relative_label(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.workspace).as_posix()
        except (OSError, ValueError):
            return str(path)

    # -- Home Assistant HTTP --------------------------------------------
    def _states(self, url: str, token: str) -> List[Any]:
        try:
            # A large Home Assistant install can have more entities than a
            # single device response; keep the cap bounded but generous.
            client = _HttpClient(
                url, token=token, timeout=8.0, max_response=8 * MAX_RESPONSE
            )
            states = client.json("GET", "/api/states")
        except DeviceError as exc:
            raise HomeSetupError(_error_message(exc, url)) from exc
        if not isinstance(states, list):
            raise HomeSetupError("Home Assistant returned an unexpected device list")
        return states

    # -- files -----------------------------------------------------------
    def _read_registry(self) -> Dict[str, Any]:
        if not self.registry_path.is_file():
            # No policy yet: connect() can choose the requested default.  An
            # existing policy is always preserved, never silently widened.
            return {"devices": []}
        try:
            raw = json.loads(self.registry_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise HomeSetupError(
                "the existing device registry could not be read; it was not changed"
            ) from exc
        if not isinstance(raw, dict):
            raise HomeSetupError("the existing device registry is not valid; it was not changed")
        return raw

    def _write_json(self, path: Path, payload: Dict[str, Any]) -> None:
        self._write_private(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")

    def _write_private(self, path: Path, text: str) -> None:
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
                    handle.write(text)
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
            raise HomeSetupError(f"OffGrid could not save the home setup: {exc}") from exc

    @staticmethod
    def _point_name(option: Dict[str, Any], used: Dict[str, Any]) -> str:
        entity_id = str(option["entity_id"])
        domain, object_id = entity_id.split(".", 1)
        base = object_id.replace("-", "_")
        try:
            candidate = _slug(base, "point name")
        except DeviceError:
            candidate = _slug(domain, "point name")
        if candidate not in used:
            return candidate
        candidate = _slug(f"{domain}_{base}", "point name")
        if candidate not in used:
            return candidate
        suffix = 2
        while f"{candidate}_{suffix}" in used:
            suffix += 1
        return f"{candidate}_{suffix}"
