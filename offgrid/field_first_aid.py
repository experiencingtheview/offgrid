"""Hands-free first aid voice coach with strict, official sourcing only.

This is a local speaking guide you can step through by voice.  It reads one
short step at a time, lets you move with *next*, *previous*, *repeat* and
*stop*, and speaks through a local voice engine only.  Nothing is sent to a
cloud or network service.

Hard limits, stated plainly:

* This is general guidance only.  It is not a substitute for hands-on first aid
  or CPR training, and it never diagnoses.
* Call local emergency services first for severe signs and follow dispatcher
  instructions.  Reading or hearing steps is not the same as an accredited
  CPR or first aid course.
* Every step cites an official source from ``offgrid.field_sources``.  OffGrid
  does not add drug doses, tourniquet advice, or other steps that the cited
  sources do not support.
* The local speaker is optional.  If no local voice engine is installed, the
  steps still print and OffGrid says plainly that it could not speak.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "first_aid.json"
SCHEMA_VERSION = 1
DEFAULT_SECONDS = 8.0

DISCLAIMER = (
    "General guidance only, not a substitute for hands-on training or local "
    "emergency services. Call local emergency services first for severe signs "
    "and follow dispatcher instructions. Reading or hearing steps is not the "
    "same as an accredited CPR or first aid course. OffGrid never diagnoses."
)

CALL_FIRST = (
    "Call local emergency services first. Follow dispatcher instructions. "
    "If someone else is nearby, have them call while you help."
)

VOICE_HELP = (
    "Say next, previous, repeat, stop, or emergency. Voice commands only move "
    "through the current scenario; they never diagnose."
)

SOURCE_IDS = (
    "medlineplus-first-aid",
    "medlineplus-cpr",
    "redcross-hands-only-cpr",
    "aha-choking",
    "poisonhelp",
    "cdc-seizure-first-aid",
    "nws-cold",
    "nws-cold-during",
    "nws-hypothermia",
    "cdc-co",
)

# Each step is short enough to speak clearly and cites only the source ids
# whose ``supports`` text backs the words.
_SCENARIO_DATA: Tuple[Dict[str, Any], ...] = (
    {
        "id": "bleeding",
        "title": "Severe bleeding",
        "recognize": [
            "Blood soaks through clothing or a bandage.",
            "The wound is deep or gaping, or the person feels faint.",
        ],
        "steps": [
            (
                "Call local emergency services for severe bleeding and follow "
                "dispatcher instructions.",
                ["medlineplus-first-aid"],
            ),
            (
                "Rinse the wound with clean water.",
                ["medlineplus-first-aid"],
            ),
            (
                "Apply firm, steady pressure with clean gauze or a clean cloth.",
                ["medlineplus-first-aid"],
            ),
            (
                "If blood soaks through, add more gauze on top. Do not remove "
                "the first layer.",
                ["medlineplus-first-aid"],
            ),
            (
                "Seek medical care if bleeding does not stop after 10 minutes "
                "of firm pressure, or if the wound is deep, gaping, or caused "
                "by a dirty or rusty object.",
                ["medlineplus-first-aid"],
            ),
        ],
        "stop": (
            "Call local emergency services now for severe or spurting "
            "bleeding, or if the person feels faint or confused. Follow "
            "dispatcher instructions."
        ),
        "stop_sources": ["medlineplus-first-aid"],
    },
    {
        "id": "choking",
        "title": "Choking",
        "recognize": [
            "The person suddenly cannot speak, breathe, or cough.",
            "The person clutches their neck or chest, often while eating.",
        ],
        "steps": [
            ("Call 911 immediately.", ["aha-choking"]),
            (
                "If the person can cough, encourage them to cough.",
                ["aha-choking"],
            ),
            (
                "For a conscious adult or child, alternate 5 back blows and 5 "
                "abdominal thrusts until the object comes out or the person "
                "becomes unresponsive.",
                ["aha-choking"],
            ),
            (
                "For an infant, alternate 5 back blows and 5 chest thrusts. Do "
                "not use abdominal thrusts on an infant.",
                ["aha-choking"],
            ),
            (
                "If the person becomes unresponsive, start CPR and make sure "
                "911 has been called.",
                ["aha-choking", "medlineplus-cpr"],
            ),
        ],
        "stop": (
            "Call local emergency services now if the person cannot breathe "
            "or becomes unresponsive. Follow dispatcher instructions."
        ),
        "stop_sources": ["aha-choking"],
    },
    {
        "id": "cpr",
        "title": "CPR for an adult",
        "recognize": [
            "The person does not respond when you tap their shoulder and shout.",
            "The person is not breathing normally. Gasping or gurgling is not "
            "normal breathing.",
        ],
        "steps": [
            (
                "Call 911. If someone else is nearby, send them to call while "
                "you start CPR. Ask for an AED.",
                ["medlineplus-cpr", "redcross-hands-only-cpr"],
            ),
            (
                "Check the person: tap their shoulder, shout, and look for "
                "normal breathing. Gasping or gurgling is not normal breathing.",
                ["medlineplus-cpr"],
            ),
            (
                "Put the person on their back on a firm, flat surface.",
                ["redcross-hands-only-cpr"],
            ),
            (
                "Place the heel of one hand in the center of the chest and put "
                "the other hand on top. Keep your shoulders over your hands and "
                "your elbows straight.",
                ["redcross-hands-only-cpr"],
            ),
            (
                "Push hard and fast, about 2 inches deep, at 100 to 120 pushes "
                "per minute.",
                ["medlineplus-cpr", "redcross-hands-only-cpr"],
            ),
            (
                "Let the chest fully rise back up between each push.",
                ["medlineplus-cpr"],
            ),
            (
                "Reading or hearing these steps is not hands-on training. Take "
                "an accredited CPR course to be ready.",
                ["medlineplus-cpr"],
            ),
        ],
        "stop": (
            "Call local emergency services now if the person is unresponsive "
            "or not breathing normally. Follow dispatcher instructions. This "
            "coach cannot replace hands-on training."
        ),
        "stop_sources": ["medlineplus-cpr"],
    },
    {
        "id": "poisoning",
        "title": "Poisoning",
        "recognize": [
            "The person swallowed, inhaled, or got a poison on the skin or in "
            "the eyes.",
            "You found a container, chemical, or plant near the person.",
        ],
        "steps": [
            (
                "If the person is not breathing, call 911 now.",
                ["poisonhelp"],
            ),
            (
                "If poison was inhaled, get the person fresh air right away.",
                ["poisonhelp"],
            ),
            (
                "If poison is on the skin, take off clothing the poison "
                "touched and rinse the skin with running water for 15 to 20 "
                "minutes.",
                ["poisonhelp"],
            ),
            (
                "If poison is in the eyes, rinse the eyes with running water "
                "for 15 to 20 minutes.",
                ["poisonhelp"],
            ),
            (
                "Do not use activated charcoal when you think someone may have "
                "been poisoned.",
                ["poisonhelp"],
            ),
            (
                "Call Poison Help and follow their instructions.",
                ["poisonhelp"],
            ),
        ],
        "stop": (
            "Call local emergency services now if the person is not breathing "
            "or has trouble breathing. Otherwise call Poison Help and follow "
            "their instructions."
        ),
        "stop_sources": ["poisonhelp"],
    },
    {
        "id": "seizure",
        "title": "Seizure",
        "recognize": [
            "The person stares into space, acts confused, loses awareness, "
            "falls, or shakes.",
            "Most seizures last just a few minutes.",
        ],
        "steps": [
            (
                "Keep yourself and others calm. Stay with the person.",
                ["cdc-seizure-first-aid"],
            ),
            (
                "Remove anything near them that can cause an injury.",
                ["cdc-seizure-first-aid"],
            ),
            (
                "If the person is lying down, turn them gently on their side, "
                "with their mouth pointing to the ground, to keep the airway "
                "clear.",
                ["cdc-seizure-first-aid"],
            ),
            (
                "Time the seizure. If it lasts more than 5 minutes, call 911 "
                "or seek immediate medical attention.",
                ["cdc-seizure-first-aid"],
            ),
            (
                "When the seizure is over, help them sit in a safe place to "
                "recover. Once they are alert, comfort them and explain what "
                "happened.",
                ["cdc-seizure-first-aid"],
            ),
        ],
        "stop": (
            "Call local emergency services now if the seizure lasts more than "
            "5 minutes or the person is injured. Follow dispatcher "
            "instructions."
        ),
        "stop_sources": ["cdc-seizure-first-aid"],
    },
    {
        "id": "hypothermia",
        "title": "Hypothermia",
        "recognize": [
            "Body temperature below 95 F.",
            "Uncontrollable shivering, memory loss, disorientation, "
            "incoherence, slurred speech, drowsiness, or exhaustion.",
        ],
        "steps": [
            (
                "Get medical attention immediately. Call local emergency "
                "services.",
                ["nws-hypothermia"],
            ),
            (
                "Get indoors. Change into dry clothing if wet and put on extra "
                "layers of clothes or blankets.",
                ["nws-cold-during"],
            ),
            (
                "Warm the body core first, slowly. Do not warm the arms and "
                "legs first.",
                ["nws-hypothermia"],
            ),
            (
                "Do not give alcohol, drugs, coffee, or any hot beverage or "
                "food. Warm broth and warm food are better.",
                ["nws-hypothermia"],
            ),
            (
                "Get medical help. If skin turns blue or gray, is very "
                "swollen, blistered, or feels hard and numb, go to a hospital.",
                ["nws-cold-during"],
            ),
        ],
        "stop": (
            "Call local emergency services now for confusion, slurred speech, "
            "drowsiness, passing out, or a body temperature below 95 F. "
            "Follow dispatcher instructions."
        ),
        "stop_sources": ["nws-hypothermia"],
    },
    {
        "id": "frostbite",
        "title": "Frostbite",
        "recognize": [
            "Loss of feeling in fingers, toes, ear lobes, or the tip of the "
            "nose.",
            "Skin looks white or pale in the cold.",
        ],
        "steps": [
            (
                "Get indoors as quickly as possible.",
                ["nws-cold-during"],
            ),
            (
                "Do not rub or massage cold body parts.",
                ["nws-cold-during"],
            ),
            (
                "Put your hands in your armpits. Hold onto another person or "
                "animal.",
                ["nws-cold-during"],
            ),
            (
                "Put on extra layers of clothes or blankets. Remove rings, "
                "watches, and other tight jewelry.",
                ["nws-cold-during"],
            ),
            (
                "Once indoors, use a warm, not hot, bath and wrap your face "
                "and ears in a moist, warm, not hot, towel. Do not get near a "
                "hot stove or heater or use a heating pad.",
                ["nws-cold-during"],
            ),
            (
                "Do not walk on a frostbitten foot. Do not break blisters. Go "
                "to a hospital if skin turns blue or gray, is very swollen, "
                "blistered, or feels hard and numb.",
                ["nws-cold-during"],
            ),
        ],
        "stop": (
            "Get medical attention immediately for frostbite. Call local "
            "emergency services for severe signs and follow dispatcher "
            "instructions."
        ),
        "stop_sources": ["nws-cold-during", "nws-hypothermia"],
    },
)

SCENARIO_IDS: Tuple[str, ...] = tuple(row["id"] for row in _SCENARIO_DATA)


class FirstAidError(ValueError):
    """A plain-language first aid coach problem."""


def _scenario_record(row: Mapping[str, Any]) -> Dict[str, Any]:
    steps = [
        {"text": str(text), "source_ids": list(ids), "sources": source_records(ids)}
        for text, ids in row["steps"]
    ]
    used: List[str] = []
    for text, ids in row["steps"]:
        used.extend(ids)
    used.extend(row.get("stop_sources") or [])
    return {
        "id": row["id"],
        "title": row["title"],
        "recognize": list(row["recognize"]),
        "call_first": CALL_FIRST,
        "steps": steps,
        "stop_and_get_help": row["stop"],
        "stop_sources": list(row.get("stop_sources") or []),
        "sources": source_records(used),
        "disclaimer": DISCLAIMER,
    }


_SCENARIOS: Dict[str, Dict[str, Any]] = {
    row["id"]: _scenario_record(row) for row in _SCENARIO_DATA
}


def scenarios() -> List[Dict[str, Any]]:
    """Return short metadata for every scenario in a stable order."""
    return [
        {
            "id": row["id"],
            "title": row["title"],
            "step_count": len(row["steps"]),
            "recognize": list(row["recognize"]),
        }
        for row in _SCENARIO_DATA
    ]


def get_scenario(scenario_id: Any) -> Dict[str, Any]:
    """Return one complete scenario with sources, or raise a plain error."""
    key = str(scenario_id or "").strip().lower()
    if key not in _SCENARIOS:
        raise FirstAidError(
            "unknown first aid scenario. Choose one of: "
            + ", ".join(SCENARIO_IDS)
        )
    return json.loads(json.dumps(_SCENARIOS[key]))


def all_sources() -> List[Dict[str, str]]:
    """Return every unique official source used by the coach."""
    rows = source_records(SOURCE_IDS)
    return rows


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "scenario_id": "", "step_index": 0}


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(Path(root).expanduser(), _state_path(root))
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    scenario_id = str(raw.get("scenario_id") or "").strip().lower()
    if scenario_id not in _SCENARIOS:
        return state
    try:
        index = int(raw.get("step_index") or 0)
    except (TypeError, ValueError):
        index = 0
    total = len(_SCENARIOS[scenario_id]["steps"])
    state["scenario_id"] = scenario_id
    state["step_index"] = max(0, min(index, total - 1))
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    path = _state_path(root)
    if not safe_state_path(Path(root).expanduser(), path):
        raise FirstAidError("the first aid session path is not safe to write")
    write_private_json(
        Path(root).expanduser(),
        path,
        {
            "version": SCHEMA_VERSION,
            "scenario_id": str(state.get("scenario_id") or ""),
            "step_index": int(state.get("step_index") or 0),
        },
        error_cls=FirstAidError,
        invalid_message="the first aid session path is not safe to write",
        failure_prefix="the first aid session could not be saved",
    )


def _words(text: Any) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", " ", str(text or "").lower())
    return " ".join(cleaned.split())


def _route_command(text: Any) -> str:
    phrase = _words(text)
    if not phrase:
        return ""
    padded = f" {phrase} "
    if re.search(r"\b(next|forward|continue|go on)\b", phrase):
        return "next"
    if re.search(r"\b(previous|back|go back)\b", phrase):
        return "previous"
    if re.search(r"\b(repeat|again|say again|read again)\b", phrase):
        return "repeat"
    if re.search(r"\b(stop|quiet|silence|stop quiet)\b", phrase):
        return "stop"
    if re.search(r"\b(emergency|call 911|911|call an ambulance|ambulance)\b", phrase):
        return "emergency"
    if " help " in padded:
        return "emergency"
    return ""


class FirstAidCoach:
    """Step through one sourced first aid scenario with local speech."""

    def __init__(
        self,
        root: Any,
        *,
        speaker: Optional[Callable[..., Any]] = None,
        listener: Optional[Callable[..., Any]] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.speaker = speaker
        self.listener = listener
        self.clock = clock
        self._state = _load_state(self.root)

    # -- speech -----------------------------------------------------------
    def _call_speaker(self, text: str) -> Tuple[bool, str]:
        speaker = self.speaker or self._default_speak
        try:
            try:
                result = speaker(text)
            except TypeError:
                result = speaker(text, None)
        except Exception as exc:  # noqa: BLE001 - show the problem, keep usable
            return False, f"The local speaker could not be used: {exc}"
        if isinstance(result, tuple) and result:
            ok = bool(result[0])
            message = str(result[1]) if len(result) > 1 else ""
            return ok, message
        if isinstance(result, str):
            return True, result
        return bool(result), "" if result else "The local speaker did not work."

    def _default_speak(self, text: str) -> Tuple[bool, str]:
        # Imported lazily so importing this module never opens audio devices.
        from .voice import speak as local_speak

        return local_speak(text)

    def _speak_step(self, text: str, speak: bool) -> Tuple[bool, str]:
        if not speak:
            return False, "Speech is off for this step."
        return self._call_speaker(text)

    def _default_listen(self, seconds: float) -> Tuple[bool, str, str]:
        # Imported lazily so tests and CLI help never touch a microphone.
        from .voice import listen as local_listen

        return local_listen(seconds=seconds)

    def _call_listener(self, seconds: float) -> Tuple[bool, str, str]:
        listener = self.listener or self._default_listen
        try:
            try:
                result = listener(seconds=seconds)
            except TypeError:
                result = listener()
        except Exception as exc:  # noqa: BLE001 - plain message, stay usable
            return False, "", f"The local microphone could not be used: {exc}"
        if isinstance(result, str):
            return True, result, ""
        if not isinstance(result, tuple) or len(result) < 3:
            return False, "", "The local microphone returned an unexpected answer."
        return bool(result[0]), str(result[1] or ""), str(result[2] or "")

    # -- session ----------------------------------------------------------
    def _require_scenario(self) -> Tuple[Dict[str, Any], int]:
        scenario_id = str(self._state.get("scenario_id") or "")
        if not scenario_id or scenario_id not in _SCENARIOS:
            raise FirstAidError(
                "No first aid scenario is active. Start one with: "
                "offgrid first-aid start cpr"
            )
        scenario = get_scenario(scenario_id)
        index = int(self._state.get("step_index") or 0)
        index = max(0, min(index, len(scenario["steps"]) - 1))
        return scenario, index

    def _result(
        self,
        scenario: Mapping[str, Any],
        index: int,
        *,
        speak: bool,
        prefix: str = "",
    ) -> Dict[str, Any]:
        step = scenario["steps"][index]
        text = step["text"]
        if prefix:
            text = prefix + " " + text
        spoken, message = self._speak_step(text, speak)
        return {
            "scenario_id": scenario["id"],
            "title": scenario["title"],
            "step_index": index,
            "step_number": index + 1,
            "total_steps": len(scenario["steps"]),
            "text": step["text"],
            "spoken_text": text,
            "spoken": bool(spoken),
            "speaker_message": message,
            "call_first": scenario["call_first"],
            "stop_and_get_help": scenario["stop_and_get_help"],
            "sources": step["sources"],
            "disclaimer": scenario["disclaimer"],
        }

    def start(self, scenario_id: Any, *, speak: bool = True) -> Dict[str, Any]:
        """Start a scenario at step one and optionally speak it."""
        scenario = get_scenario(scenario_id)
        self._state = {
            "version": SCHEMA_VERSION,
            "scenario_id": scenario["id"],
            "step_index": 0,
        }
        _save_state(self.root, self._state)
        try:
            log_record(
                self.root,
                "decision",
                "first-aid",
                f"Started first aid steps: {scenario['title']}",
                "Follow local emergency dispatcher instructions.",
                meta={"scenario": scenario["id"]},
            )
        except FieldLogError:
            pass
        result = self._result(scenario, 0, speak=speak)
        result["call_first"] = scenario["call_first"]
        return result

    def next(self, *, speak: bool = True) -> Dict[str, Any]:
        scenario, index = self._require_scenario()
        index = min(index + 1, len(scenario["steps"]) - 1)
        self._state["step_index"] = index
        _save_state(self.root, self._state)
        result = self._result(scenario, index, speak=speak)
        result["at_end"] = index == len(scenario["steps"]) - 1
        return result

    def previous(self, *, speak: bool = True) -> Dict[str, Any]:
        scenario, index = self._require_scenario()
        index = max(index - 1, 0)
        self._state["step_index"] = index
        _save_state(self.root, self._state)
        result = self._result(scenario, index, speak=speak)
        result["at_start"] = index == 0
        return result

    def repeat(self, *, speak: bool = True) -> Dict[str, Any]:
        scenario, index = self._require_scenario()
        result = self._result(scenario, index, speak=speak)
        result["repeated"] = True
        return result

    def stop(self) -> Dict[str, Any]:
        """Clear the current scenario."""
        self._state = _empty_state()
        _save_state(self.root, self._state)
        return {
            "ok": True,
            "active": False,
            "message": "Stopped the first aid steps. Call local emergency services if you still need help.",
        }

    def status(self) -> Dict[str, Any]:
        state = _load_state(self.root)
        scenario_id = str(state.get("scenario_id") or "")
        if not scenario_id or scenario_id not in _SCENARIOS:
            return {
                "active": False,
                "scenario_id": "",
                "title": "",
                "step_index": 0,
                "step_number": 0,
                "total_steps": 0,
                "disclaimer": DISCLAIMER,
            }
        scenario = get_scenario(scenario_id)
        index = int(state.get("step_index") or 0)
        return {
            "active": True,
            "scenario_id": scenario_id,
            "title": scenario["title"],
            "step_index": index,
            "step_number": index + 1,
            "total_steps": len(scenario["steps"]),
            "disclaimer": DISCLAIMER,
        }

    # -- hands-free listening --------------------------------------------
    def listen_once(self, seconds: float = DEFAULT_SECONDS, *, speak: bool = True) -> Dict[str, Any]:
        """Listen once through the local microphone and follow a voice command."""
        ok, transcript, message = self._call_listener(seconds)
        if not ok:
            return {
                "ok": False,
                "text": "",
                "transcript": transcript,
                "message": message or "The local microphone is not available.",
                "spoken": False,
                "speaker_message": "",
                "voice_help": VOICE_HELP,
            }
        command = _route_command(transcript)
        if not command:
            reply = (
                "I did not understand that. Say next, previous, repeat, stop, "
                "or emergency."
            )
            spoken, speaker_message = self._speak_step(reply, speak)
            return {
                "ok": False,
                "text": reply,
                "transcript": transcript,
                "message": reply,
                "spoken": spoken,
                "speaker_message": speaker_message,
                "voice_help": VOICE_HELP,
            }
        if command == "emergency":
            scenario_id = str(self._state.get("scenario_id") or "")
            if scenario_id in _SCENARIOS:
                line = get_scenario(scenario_id)["call_first"]
            else:
                line = CALL_FIRST
            spoken, speaker_message = self._speak_step(line, speak)
            return {
                "ok": True,
                "command": command,
                "text": line,
                "transcript": transcript,
                "message": line,
                "spoken": spoken,
                "speaker_message": speaker_message,
                "voice_help": VOICE_HELP,
            }
        if command == "stop":
            result = self.stop()
            result.update(
                {
                    "command": command,
                    "transcript": transcript,
                    "text": result["message"],
                    "voice_help": VOICE_HELP,
                }
            )
            return result
        try:
            if command == "next":
                result = self.next(speak=speak)
            elif command == "previous":
                result = self.previous(speak=speak)
            else:
                result = self.repeat(speak=speak)
        except FirstAidError as exc:
            text = str(exc)
            spoken, speaker_message = self._speak_step(text, speak)
            return {
                "ok": False,
                "command": command,
                "transcript": transcript,
                "text": text,
                "message": text,
                "spoken": spoken,
                "speaker_message": speaker_message,
                "voice_help": VOICE_HELP,
            }
        result.update(
            {
                "ok": True,
                "command": command,
                "transcript": transcript,
                "message": result.get("speaker_message") or "",
                "voice_help": VOICE_HELP,
            }
        )
        return result


# ---------------------------------------------------------------------------
# CLI hooks
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=[
            "list",
            "start",
            "next",
            "previous",
            "repeat",
            "stop",
            "status",
            "listen",
            "sources",
        ],
        help="list, start, next, previous, repeat, stop, status, listen or sources",
    )
    parser.add_argument(
        "value", nargs="?", default="", help="scenario id for start"
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=DEFAULT_SECONDS,
        help="seconds to listen for a voice command (default 8)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--workspace", default=".", help="workspace folder (default: current folder)"
    )


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _format_sources(rows: List[Mapping[str, str]]) -> str:
    lines: List[str] = []
    for row in rows:
        lines.append(f"- {row['publisher']}, {row['title']} ({row['url']})")
    return "\n".join(lines) if lines else "No sources listed."


def _format_step(result: Mapping[str, Any], as_json: bool) -> None:
    if as_json:
        _print_json(result)
        return
    print(f"{result['title']} - step {result['step_number']} of {result['total_steps']}")
    print(result["call_first"])
    print("")
    print(result["text"])
    print("")
    print("Stop and get help: " + result["stop_and_get_help"])
    if not result.get("spoken"):
        message = result.get("speaker_message") or "No local voice engine was available."
        print(f"(speaker: {message})")
    print(f"Source: {result['sources'][0]['publisher']}, {result['sources'][0]['title']} ({result['sources'][0]['url']})")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "list") or "list"
    as_json = bool(getattr(args, "json", False))
    try:
        workspace.mkdir(parents=True, exist_ok=True)
        if action == "list":
            rows = scenarios()
            if as_json:
                _print_json({"scenarios": rows, "disclaimer": DISCLAIMER})
            else:
                for row in rows:
                    print(
                        f"{row['id']}: {row['title']} ({row['step_count']} steps)"
                    )
                print("")
                print(DISCLAIMER)
            return 0
        if action == "sources":
            rows = all_sources()
            if as_json:
                _print_json({"sources": rows})
            else:
                print(_format_sources(rows))
                print("")
                print("All sources are official publishers listed in field_sources.py.")
            return 0
        coach = FirstAidCoach(workspace)
        if action == "start":
            scenario_id = str(getattr(args, "value", "") or "").strip()
            if not scenario_id:
                raise FirstAidError(
                    "give a scenario id: " + ", ".join(SCENARIO_IDS)
                )
            result = coach.start(scenario_id)
            _format_step(result, as_json)
            return 0
        if action in ("next", "previous", "repeat"):
            result = getattr(coach, action)()
            _format_step(result, as_json)
            return 0
        if action == "stop":
            result = coach.stop()
            if as_json:
                _print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "status":
            result = coach.status()
            if as_json:
                _print_json(result)
            elif result["active"]:
                print(
                    f"Active: {result['title']} ({result['scenario_id']}), step "
                    f"{result['step_number']} of {result['total_steps']}."
                )
            else:
                print("No first aid scenario is active.")
            return 0
        if action == "listen":
            result = coach.listen_once(seconds=float(getattr(args, "seconds", DEFAULT_SECONDS) or DEFAULT_SECONDS))
            if as_json:
                _print_json(result)
            else:
                if result.get("transcript"):
                    print(f"Heard: {result['transcript']}")
                if result.get("text"):
                    print(result["text"])
                if result.get("message") and result.get("message") != result.get("text"):
                    print(result["message"])
                if result.get("ok") and result.get("scenario_id"):
                    print(
                        f"Step {result['step_number']} of {result['total_steps']} "
                        f"- {result['title']}"
                    )
                print(VOICE_HELP)
            return 0 if result.get("ok") else 1
        raise FirstAidError("unknown action")
    except FirstAidError as exc:
        print(f"First aid coach: {exc}")
        return 1
    except (OSError, ValueError) as exc:
        print(f"First aid coach could not finish: {exc}")
        return 2
