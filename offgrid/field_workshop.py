"""Workshop safety spotter: check the setup before a tool spins up.

The spotter checks a workshop scene for three common injury causes before work
starts:

* a rotating tool used without eye protection;
* loose clothing, hair, jewelry or gloves near rotating parts;
* a flammable solvent stored or used near heat or an ignition source.

It also checks for a missing or unknown machine guard and for a tool left
powered while a hazard is present.  Every warning explains the hazard, how to
recognise it, the safe setup, the safe procedure, when to stop and get help,
and the official source behind the claim.

Honest limits:

* OffGrid has no built-in vision model and does not analyze camera images by
  itself.  The spotter evaluates structured observations from a person or
  from an injected local detector callback.  With no detector it says the view
  is unknown and never gives an all-clear.
* This is a pre-start checklist and a warning helper, not a machine guard,
  interlock or safety-rated controller.  It does not replace training, the
  tool manual or a qualified person.
* The rules use only plain observations and the official sources recorded in
  ``field_sources``.  OffGrid does not invent exposure limits or chemical
  thresholds.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records

SCHEMA_VERSION = 1
CAMERA_NOTE = (
    "OffGrid has no built-in vision model and does not analyze camera images "
    "by itself. This check uses structured observations from a person or an "
    "injected local detector callback. With no detector, the view is unknown "
    "and never an all-clear."
)
NO_DETECTOR_MESSAGE = (
    "No local detector is set up. OffGrid does not analyze camera images by "
    "itself. Enter what the camera saw or connect a local detector. No image "
    "was sent anywhere."
)

BASE_SOURCES: Tuple[str, ...] = (
    "osha-1910-133",
    "osha-1910-212",
    "osha-1910-106",
    "osha-1910-147",
)

LEVEL_RANK = {"notice": 1, "warning": 2, "critical": 3}


class WorkshopError(ValueError):
    """A workshop observation or setting was not valid."""


# ---------------------------------------------------------------------------
# small normalisers
# ---------------------------------------------------------------------------
def _clean(value: Any, limit: int = 120) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _flag(value: Any) -> Optional[bool]:
    """Read a yes/no observation; return None when it is unknown."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value in (0, 1):
            return bool(value)
        return None
    text = _clean(value).lower()
    if text in ("1", "on", "true", "yes", "y", "present", "loose", "worn"):
        return True
    if text in ("0", "off", "false", "no", "n", "none", "absent", "ok", "safe"):
        return False
    return None


def _tri(value: Any, *, default: str = "unknown") -> str:
    """Read a yes / no / unknown observation."""
    flag = _flag(value)
    if flag is True:
        return "yes"
    if flag is False:
        return "no"
    text = _clean(value).lower()
    if text in ("yes", "y", "true", "1", "on", "worn", "fitted", "in place", "ok", "safe"):
        return "yes"
    if text in ("no", "n", "false", "0", "off", "missing", "absent", "removed", "none"):
        return "no"
    return default


def _solvent_state(value: Any) -> str:
    text = _clean(value).lower()
    if text in ("near-heat", "near_heat", "nearheat", "near heat", "heat", "hot", "near"):
        return "near-heat"
    if text in ("safe", "away", "stored", "closed", "far"):
        return "safe"
    if text in ("none", "no", "no solvent", "", "unknown"):
        return "none"
    return "near-heat" if "heat" in text or "hot" in text else "safe"


def _guard_state(value: Any) -> str:
    text = _clean(value).lower()
    if text in ("fitted", "in place", "installed", "intact", "yes", "on", "ok"):
        return "fitted"
    if text in ("missing", "removed", "off", "no", "absent", "defeated"):
        return "missing"
    return "unknown"


def _power_state(value: Any) -> str:
    text = _clean(value).lower()
    if text in ("on", "running", "yes", "true", "1", "powered"):
        return "on"
    if text in ("off", "stopped", "no", "false", "0", "isolated"):
        return "off"
    return "unknown"


def _warning(
    warning_id: str,
    level: str,
    title: str,
    why: str,
    recognize: str,
    safe_setup: Sequence[str],
    safe_procedure: str,
    stop_and_get_help: str,
    source_ids: Sequence[str],
) -> Dict[str, Any]:
    return {
        "id": warning_id,
        "level": level,
        "title": title,
        "why": why,
        "recognize": recognize,
        "safe_setup": list(safe_setup),
        "safe_procedure": safe_procedure,
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(list(source_ids)),
    }


def _normalise_view(view: Any) -> Dict[str, Any]:
    if not isinstance(view, Mapping):
        raise WorkshopError("the workshop observation must be a mapping of what was seen")
    raw_tool = view.get("rotating_tool")
    tool_name = _clean(view.get("tool_name") or view.get("tool") or "", 80)
    rotating: Optional[bool]
    if isinstance(raw_tool, str) and raw_tool.strip():
        maybe = _flag(raw_tool)
        if maybe is not None:
            rotating = maybe
        else:
            rotating = True
            if not tool_name:
                tool_name = _clean(raw_tool, 80)
    else:
        rotating = _flag(raw_tool)
    if rotating is None:
        rotating = bool(tool_name)
    if not tool_name and rotating:
        tool_name = "the rotating tool"

    eye = _tri(view.get("eye_protection"), default="unknown")
    if eye not in ("yes", "no", "unknown"):
        eye = "unknown"
    guard = _guard_state(view.get("guard"))
    power = _power_state(view.get("power"))
    solvent = _solvent_state(view.get("solvent"))
    ventilation = _tri(view.get("ventilation"), default="unknown")
    if ventilation not in ("yes", "no", "unknown"):
        ventilation = "unknown"
    heat_source = bool(_flag(view.get("heat_source"))) or bool(_flag(view.get("ignition")))
    return {
        "rotating_tool": bool(rotating),
        "tool_name": tool_name,
        "eye_protection": eye,
        "loose_clothing": bool(_flag(view.get("loose_clothing"))),
        "loose_hair": bool(_flag(view.get("loose_hair"))),
        "jewelry": bool(_flag(view.get("jewelry"))),
        "gloves": bool(_flag(view.get("gloves"))),
        "guard": guard,
        "power": power,
        "solvent": solvent,
        "heat_source": heat_source,
        "ventilation": ventilation,
    }


# ---------------------------------------------------------------------------
# safe setup checklist
# ---------------------------------------------------------------------------
def safe_setup() -> Dict[str, Any]:
    """Return the plain pre-start checklist with its official sources."""
    return {
        "title": "Safe workshop setup before a rotating tool starts",
        "steps": [
            "Put on eye protection with side protection (safety glasses or goggles). Add a face shield over the glasses when the tool throws chips, sparks, dust or broken bits.",
            "Roll or tuck sleeves above the elbow, tie back long hair, and remove rings, watches, necklaces, lanyards and loose gloves near rotating parts.",
            "Fit and secure the machine guard before start-up. Do not tape, wire or remove a guard or a safety switch.",
            "Stop the tool, disconnect or lock out the energy source, wait for moving parts to stop, and release stored energy before changing a blade, bit or guard.",
            "Move flammable solvents, soaked rags and aerosol cans away from heaters, grinders, welders, torches and other heat or ignition sources. Keep solvent containers closed.",
            "Work with solvent only where air moves freely (outdoors or with ventilation). Follow the product label and safety data sheet.",
            "Clear the floor and bench, know where the stop switch is, and keep a fire extinguisher for the fuel and heat in use within reach.",
            "Check the scene again if anyone walks into the work area while a tool is running.",
        ],
        "stop_and_get_help": [
            "If clothing, hair or a glove is caught in a machine, shut off the power at the switch or disconnect first if you can do so safely. Do not reach in or pull the person toward the machine. Call local emergency services.",
            "If something gets in an eye, do not rub it or try to remove a stuck object. Get medical help or call local emergency services.",
            "If solvent vapors make someone dizzy, weak or confused, move them to fresh air and call local emergency services. Do not enter a vapor-filled area alone.",
            "If a fire starts, get out, stay out, and call local emergency services. Do not fight a growing fire.",
        ],
        "sources": source_records(list(BASE_SOURCES)),
    }


# ---------------------------------------------------------------------------
# core check
# ---------------------------------------------------------------------------
def evaluate(view: Any) -> Dict[str, Any]:
    """Check one structured workshop observation and return plain warnings."""
    seen = _normalise_view(view)
    rotating = seen["rotating_tool"]
    tool = seen["tool_name"]
    warnings: List[Dict[str, Any]] = []
    unknowns: List[str] = []

    eye = seen["eye_protection"]
    loose_items: List[str] = []
    if seen["loose_clothing"]:
        loose_items.append("loose clothing or sleeves")
    if seen["loose_hair"]:
        loose_items.append("untied long hair")
    if seen["jewelry"]:
        loose_items.append("jewelry, rings or a watch")
    if seen["gloves"]:
        loose_items.append("loose gloves near rotating parts")
    guard = seen["guard"]
    power = seen["power"]
    solvent = seen["solvent"]
    heat_source = seen["heat_source"]
    ventilation = seen["ventilation"]

    if rotating:
        if eye != "yes":
            missing = eye == "no"
            unknowns.append("eye protection is unknown")
            warnings.append(
                _warning(
                    "eye-protection",
                    "critical",
                    (
                        "Missing eye protection at a rotating tool"
                        if missing
                        else "Eye protection could not be confirmed at a rotating tool"
                    ),
                    (
                        "A rotating tool can throw chips, sparks, dust, broken bits "
                        "or liquid into the eyes. Eye injuries can be permanent or "
                        "cause blindness. OSHA requires eye or face protection with "
                        "side protection when flying objects are a hazard."
                    ),
                    (
                        f"You are about to use {tool} and there are no safety "
                        "glasses, goggles or face shield on."
                        if missing
                        else f"The observation does not confirm that eye protection "
                        f"is worn for {tool}. Treat it as missing until you look."
                    ),
                    [
                        "Do not start the tool yet.",
                        "Put on safety glasses or goggles with side protection. Add a face shield over the glasses for grinding, cutting, drilling or any job that throws chips or sparks.",
                        "Keep the guard in place and stand to one side of the line of flying chips.",
                    ],
                    (
                        "Start only after the eye protection is on and fits. Keep "
                        "it on until the tool has stopped and debris has settled. "
                        "Never remove a guard to see better."
                    ),
                    (
                        "If something gets in an eye, do not rub it or try to remove "
                        "a stuck object. Get medical help or call local emergency "
                        "services now."
                    ),
                    ["osha-1910-133"],
                )
            )

        if loose_items:
            joined = ", ".join(loose_items)
            warnings.append(
                _warning(
                    "loose-clothing",
                    "critical",
                    "Loose clothing or items near a rotating tool",
                    (
                        "Rotating parts, belts, shafts and drill bits can catch "
                        "sleeves, hair, jewelry and gloves. The machine can pull a "
                        "person in and cause cuts, broken bones or amputation. "
                        "Machine guarding is meant to keep body parts away from "
                        "these moving parts."
                    ),
                    f"The observation found: {joined}. Look for dangling sleeves, "
                    "untied hair, rings, watches, lanyards, drawstrings and loose "
                    "gloves before the tool starts.",
                    [
                        "Roll or tuck sleeves above the elbow and remove drawstrings or lanyards.",
                        "Tie long hair back and keep it close to the head.",
                        "Remove rings, watches, bracelets and necklaces.",
                        "Remove loose gloves. Do not wear loose gloves or rags near rotating parts.",
                        "Keep the machine guard fitted and secured.",
                    ],
                    (
                        "Stop the tool before changing a bit, blade or guard. Stand "
                        "clear while it spins up and keep hands, rags and tools away "
                        "from moving parts."
                    ),
                    (
                        "If clothing, hair or a glove is caught, shut off the power "
                        "at the switch or disconnect first if you can do so safely. "
                        "Do not reach in or pull the person toward the machine. Call "
                        "local emergency services."
                    ),
                    ["osha-1910-212"],
                )
            )

        if guard == "missing":
            warnings.append(
                _warning(
                    "machine-guard",
                    "critical",
                    "Machine guard is missing or removed",
                    (
                        "A guard blocks hands, arms and clothing from the point of "
                        "operation, nip points and rotating parts. Without it, a "
                        "chips, sparks or moving parts can cause injury or death. Guards "
                        "must be attached to the machine and must not create a new "
                        "hazard."
                    ),
                    (
                        "The guard is off, taped back, wired open, cut away or the "
                        "safety switch is defeated."
                    ),
                    [
                        "Do not use the machine until the guard is refitted and secure.",
                        "Stop and lock out the power before you touch the blade, bit or guard.",
                        "Use the guard or attachment made for the tool. Do not improvise a guard that blocks your view or traps your hand.",
                    ],
                    (
                        "Fit the guard, remove tools and keys from the work area, "
                        "then check the tool at low speed before cutting material."
                    ),
                    (
                        "If a machine catches a body part, shut off power at the "
                        "disconnect if it is safe to reach. Do not reach into the "
                        "machine. Call local emergency services."
                    ),
                    ["osha-1910-212"],
                )
            )
        elif guard == "unknown":
            unknowns.append("machine guard is unknown")
            warnings.append(
                _warning(
                    "machine-guard-unknown",
                    "warning",
                    "Machine guard could not be confirmed",
                    (
                        "You cannot see or confirm a guard that prevents contact "
                        "with rotating parts and the point of operation. An "
                        "unconfirmed guard is not a safe guard."
                    ),
                    "Look for a guard on the blade, bit, belt, pulley and drive shaft, and check that it is attached and not taped or wired open.",
                    [
                        "Stop and look at the tool before start-up.",
                        "Do not use it until the guard is fitted and secure.",
                        "Lock out the power before refitting or adjusting a guard.",
                    ],
                    "Refit the guard, then run the tool at low speed while you stand clear and watch for vibration or loose parts.",
                    (
                        "If a part of the body is caught, shut off power at the "
                        "disconnect if safe. Do not reach in. Call local emergency "
                        "services."
                    ),
                    ["osha-1910-212"],
                )
            )

        if power == "on" and (
            eye != "yes"
            or loose_items
            or guard != "fitted"
        ):
            unknowns.append("power is on while a hazard is present")
            warnings.append(
                _warning(
                    "power-lockout",
                    "warning",
                    "Tool is powered while a hazard is present",
                    (
                        "Stored energy and an energized tool can start or move "
                        "without warning. Energy sources must be isolated and "
                        "stored energy released or restrained before service or "
                        "adjustment."
                    ),
                    "The tool switch is on, the cord is plugged in, or the machine can start while you fix a guard, eye protection or clothing hazard.",
                    [
                        "Press the stop switch and wait for moving parts to stop.",
                        "Unplug the tool or open the disconnect.",
                        "Lock and tag the energy source if more than one person could turn it back on.",
                        "Release stored energy such as springs, capacitors or a raised load, then try the start switch once to confirm it is dead.",
                    ],
                    "Fix the guard, eye protection or loose items only while the energy is isolated. Remove the lock and restore power only when everyone is clear.",
                    (
                        "If the machine starts or a person is caught during "
                        "adjustment, turn off power at the disconnect if safe and "
                        "call local emergency services. Do not reach in."
                    ),
                    ["osha-1910-147"],
                )
            )

    solvent_near_heat = solvent == "near-heat" or (
        heat_source and solvent != "none"
    )
    if solvent_near_heat:
        warnings.append(
            _warning(
                "solvent-near-heat",
                "critical",
                "Flammable solvent near heat or an ignition source",
                (
                    "Flammable solvents give off vapors that can catch fire or "
                    "explode from a spark, hot surface, pilot light, flame, static "
                    "spark or power switch. Vapors can travel across a bench and "
                    "ignite away from the container."
                ),
                (
                    "Solvent, parts washer, soaked rags or spray cans are near a "
                    "heater, grinder, welder, torch, hot plate or other heat "
                    "source, or a spark or flame is present."
                ),
                [
                    "Move solvent containers, soaked rags and spray cans well away from heat, sparks and flames.",
                    "Keep containers closed when not in use and use only the smallest amount you need.",
                    "Work outdoors or in a well-ventilated area, away from pilot lights and electrical switches.",
                    "Follow the product label and safety data sheet for storage and use.",
                    "Know where the fire extinguisher rated for this solvent is kept and how to get out.",
                ],
                (
                    "Do not use solvent near hot work. Turn off heat and sparks "
                    "before opening solvent, and clean up spills with the "
                    "recommended absorbent before work starts."
                ),
                (
                    "If solvent ignites, get out, stay out, and call local "
                    "emergency services. Do not fight a growing fire. If someone "
                    "is dizzy from fumes, move them to fresh air and call local "
                    "emergency services."
                ),
                ["osha-1910-106"],
            )
        )
        if ventilation != "yes":
            if ventilation == "unknown":
                unknowns.append("ventilation for solvent is unknown")
            warnings.append(
                _warning(
                    "solvent-ventilation",
                    "warning",
                    "Ventilation for solvent could not be confirmed",
                    (
                        "Solvent vapors can build up in a closed or still room. "
                        "Breathing them can cause dizziness, headache, nausea and "
                        "loss of consciousness, and trapped vapors can ignite."
                    ),
                    "The work area is closed, the door or window is shut, the fan is off, or the observation does not confirm moving air.",
                    [
                        "Open a door or window or turn on ventilation that moves air from the work area to outdoors before you open the solvent.",
                        "Keep solvent containers closed when you are not using them.",
                        "Follow the product label and safety data sheet.",
                    ],
                    "Use the smallest amount of solvent at the far side of the work area from any heat, and stop if you smell strong fumes or feel dizzy.",
                    (
                        "If someone feels dizzy or has passed out near solvent, get "
                        "them to fresh air and call local emergency services. Do "
                        "not enter a vapor-filled area alone."
                    ),
                    ["osha-1910-106"],
                )
            )

    warnings.sort(key=lambda item: (-LEVEL_RANK.get(item["level"], 0), item["id"]))
    source_ids: List[str] = []
    for item in warnings:
        for source in item["sources"]:
            if source["id"] not in source_ids:
                source_ids.append(source["id"])
    safe_to_start = not warnings
    return {
        "safe_to_start": safe_to_start,
        "warnings": warnings,
        "unknowns": unknowns,
        "view": seen,
        "note": CAMERA_NOTE,
        "sources": source_records(source_ids),
    }


def sources() -> List[Dict[str, str]]:
    """Return every source the spotter can cite."""
    return source_records(list(BASE_SOURCES))


# ---------------------------------------------------------------------------
# spotter with optional local detector and local action log
# ---------------------------------------------------------------------------
class Spotter:
    """Evaluate observations, run an injected local detector, and log alerts."""

    def __init__(
        self,
        root: Any = None,
        *,
        detector: Optional[Callable[[Any], Mapping[str, Any]]] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.root = Path(root).expanduser() if root is not None else None
        self.detector = detector
        self.clock = clock

    def check(self, view: Mapping[str, Any]) -> Dict[str, Any]:
        result = evaluate(view)
        if self.root is not None:
            for item in result["warnings"]:
                try:
                    log_record(
                        self.root,
                        "alert" if item["level"] == "critical" else "decision",
                        "workshop",
                        item["title"],
                        f"{item['why']} Safe setup: {' '.join(item['safe_setup'][:2])}",
                        meta={"warning_id": item["id"], "level": item["level"], "tool": result["view"]["tool_name"]},
                    )
                except (FieldLogError, OSError):
                    pass
        return result

    def check_camera(
        self,
        frame: Any,
        *,
        detector: Optional[Callable[[Any], Mapping[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Run an injected local detector on *frame*; never fake a clear view."""
        chosen = detector or self.detector
        if not callable(chosen):
            return {
                "ok": False,
                "unknown": True,
                "safe_to_start": None,
                "camera": True,
                "message": NO_DETECTOR_MESSAGE,
                "note": CAMERA_NOTE,
            }
        try:
            view = chosen(frame)
        except Exception as exc:  # noqa: BLE001 - show the problem, stay honest
            return {
                "ok": False,
                "unknown": True,
                "safe_to_start": None,
                "camera": True,
                "message": f"The local detector could not read the frame: {exc}",
                "note": CAMERA_NOTE,
            }
        if not isinstance(view, Mapping):
            return {
                "ok": False,
                "unknown": True,
                "safe_to_start": None,
                "camera": True,
                "message": "The local detector did not return a structured observation.",
                "note": CAMERA_NOTE,
            }
        result = self.check(view)
        result["ok"] = True
        result["unknown"] = bool(result.get("unknowns"))
        result["camera"] = True
        return result


# ---------------------------------------------------------------------------
# plain text output
# ---------------------------------------------------------------------------
def format_result(result: Mapping[str, Any]) -> str:
    """Format one check result in plain language."""
    warnings = list(result.get("warnings") or [])
    lines: List[str] = []
    if result.get("safe_to_start") is True:
        lines.append("SAFE TO START: the observed setup has no warning.")
    elif result.get("safe_to_start") is None:
        lines.append("UNKNOWN: the view could not be checked.")
        if result.get("message"):
            lines.append(str(result["message"]))
    else:
        lines.append("DO NOT START YET: fix these warnings first.")
    for item in warnings:
        lines.append("")
        lines.append(f"[{str(item.get('level', 'warning')).upper()}] {item.get('title', '')}")
        lines.append(f"  Why: {item.get('why', '')}")
        lines.append(f"  Recognize: {item.get('recognize', '')}")
        steps = item.get("safe_setup") or []
        if steps:
            lines.append("  Safe setup:")
            for step in steps:
                lines.append(f"    - {step}")
        lines.append(f"  Safe procedure: {item.get('safe_procedure', '')}")
        lines.append(f"  Get help: {item.get('stop_and_get_help', '')}")
        for source in item.get("sources") or []:
            lines.append(
                f"  Source: {source.get('publisher', '')}, {source.get('title', '')} ({source.get('url', '')})"
            )
    if result.get("note"):
        lines.append("")
        lines.append(str(result["note"]))
    return "\n".join(lines)


def format_setup(data: Mapping[str, Any]) -> str:
    lines = [str(data.get("title") or "Safe workshop setup")]
    for step in data.get("steps") or []:
        lines.append(f"- {step}")
    if data.get("stop_and_get_help"):
        lines.append("")
        lines.append("Stop and get help:")
        for line in data["stop_and_get_help"]:
            lines.append(f"- {line}")
    lines.append("")
    lines.append("Sources:")
    for source in data.get("sources") or []:
        lines.append(
            f"- {source.get('publisher', '')}, {source.get('title', '')} ({source.get('url', '')})"
        )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI hooks
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register the ``offgrid workshop`` arguments on *parser*."""
    parser.add_argument(
        "action",
        nargs="?",
        default="setup",
        choices=["check", "setup", "camera", "sources"],
        help="check an observation, show the safe setup, check a camera frame, or list sources",
    )
    parser.add_argument("--tool", default="", help="rotating tool name, for example table-saw")
    parser.add_argument(
        "--rotating-tool",
        dest="rotating_tool",
        default=None,
        choices=["on", "off"],
        help="whether a rotating tool is involved",
    )
    parser.add_argument(
        "--eye-protection",
        dest="eye_protection",
        default="unknown",
        choices=["yes", "no", "unknown"],
        help="whether eye protection is worn",
    )
    parser.add_argument(
        "--loose-clothing",
        dest="loose_clothing",
        default=None,
        choices=["on", "off"],
        help="whether loose clothing or sleeves are present",
    )
    parser.add_argument(
        "--loose-hair",
        dest="loose_hair",
        default=None,
        choices=["on", "off"],
        help="whether long hair is untied",
    )
    parser.add_argument(
        "--jewelry",
        default=None,
        choices=["on", "off"],
        help="whether jewelry, rings or a watch are worn",
    )
    parser.add_argument(
        "--gloves",
        default=None,
        choices=["on", "off"],
        help="whether loose gloves are worn near rotating parts",
    )
    parser.add_argument(
        "--guard",
        default="unknown",
        choices=["fitted", "missing", "unknown"],
        help="machine guard state",
    )
    parser.add_argument(
        "--power",
        default="unknown",
        choices=["on", "off"],
        help="whether the tool is powered",
    )
    parser.add_argument(
        "--solvent",
        default="none",
        choices=["near-heat", "safe", "none"],
        help="solvent state: near heat, safely away, or none",
    )
    parser.add_argument(
        "--heat-source",
        dest="heat_source",
        default=None,
        choices=["on", "off"],
        help="whether a heat or ignition source is present",
    )
    parser.add_argument(
        "--ventilation",
        default="unknown",
        choices=["yes", "no", "unknown"],
        help="whether air moves freely where solvent is used",
    )
    parser.add_argument("--frame", default="", help="camera action: path or reference to a frame")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _on_off(value: Optional[str]) -> Optional[bool]:
    if value is None:
        return None
    return value == "on"


def handle_cli(args: argparse.Namespace) -> int:
    """Run one ``offgrid workshop`` command and return an exit code."""
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "setup") or "setup"
    as_json = bool(getattr(args, "json", False))
    try:
        if action == "setup":
            data = safe_setup()
            if as_json:
                _print_json(data)
            else:
                print(format_setup(data))
            return 0
        if action == "sources":
            data = sources()
            if as_json:
                _print_json({"sources": data})
            else:
                for source in data:
                    print(f"- {source['publisher']}, {source['title']} ({source['url']})")
                    print(f"  {source['supports']}")
            return 0
        spotter = Spotter(workspace)
        if action == "camera":
            frame = str(getattr(args, "frame", "") or "").strip()
            if not frame:
                print("Add --frame PATH to name the camera frame to check.")
                return 2
            result = spotter.check_camera(frame)
            if as_json:
                _print_json(result)
            else:
                print(format_result(result))
            return 0 if result.get("safe_to_start") is True else 1
        rotating = _on_off(getattr(args, "rotating_tool", None))
        tool_name = str(getattr(args, "tool", "") or "").strip()
        if rotating is None and tool_name:
            rotating = True
        view: Dict[str, Any] = {
            "rotating_tool": rotating,
            "tool_name": tool_name,
            "eye_protection": getattr(args, "eye_protection", "unknown"),
            "loose_clothing": _on_off(getattr(args, "loose_clothing", None)),
            "loose_hair": _on_off(getattr(args, "loose_hair", None)),
            "jewelry": _on_off(getattr(args, "jewelry", None)),
            "gloves": _on_off(getattr(args, "gloves", None)),
            "guard": getattr(args, "guard", "unknown"),
            "power": getattr(args, "power", "unknown"),
            "solvent": getattr(args, "solvent", "none"),
            "heat_source": _on_off(getattr(args, "heat_source", None)),
            "ventilation": getattr(args, "ventilation", "unknown"),
        }
        result = spotter.check(view)
        if as_json:
            _print_json(result)
        else:
            print(format_result(result))
        return 0 if result.get("safe_to_start") is True else 1
    except (WorkshopError, OSError) as exc:
        print(f"Workshop check could not finish: {exc}")
        return 2
