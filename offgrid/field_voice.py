"""Offline voice control: a local wake word and five plain commands.

OffGrid listens only when you turn voice control on.  Speech recognition and
speech output both stay on this machine.  This module never imports a network
library and never sends audio anywhere.

Five commands only:

* ``status``     - a short health summary
* ``lights``     - turn configured lights on or off, or read them
* ``water``      - water status, or close the water valve (never open it)
* ``alert me``   - write an alert into your daily digest
* ``quiet``      - stop spoken replies until you say "voice on"

Every phrase needs the wake word first (default "hey offgrid"), for example
"hey offgrid status".  A visible ``[listening]`` line shows while the
microphone is open.  Voice control is off by default.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .field_log import FieldLogError, record as log_record
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "voice.json"
GUARDIAN_STATE = ".offgrid/field/guardian-state.json"
SCHEMA_VERSION = 1
DEFAULT_WAKE_WORD = "hey offgrid"
DEFAULT_SECONDS = 8.0
MAX_RESULTS = 10

COMMANDS: Tuple[Dict[str, str], ...] = (
    {"name": "status", "example": "hey offgrid status", "help": "Give a short health summary."},
    {"name": "lights", "example": "hey offgrid lights on", "help": "Turn your lights on or off, or check them."},
    {"name": "water", "example": "hey offgrid water off", "help": "Check water, or close the water valve. It never opens the valve."},
    {"name": "alert me", "example": "hey offgrid alert me", "help": "Put an alert in your daily digest."},
    {"name": "quiet", "example": "hey offgrid quiet", "help": "Stop spoken replies. Say 'hey offgrid voice on' to undo it."},
)

REFUSED_MESSAGE = "Voice control is off. Turn it on with: offgrid voice enable"


class VoiceError(ValueError):
    """A user-facing problem with voice control settings or state."""


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _words(text: Any) -> str:
    """Lowercase words with punctuation turned into single spaces."""
    cleaned = re.sub(r"[^a-z0-9]+", " ", str(text or "").lower())
    return " ".join(cleaned.split())


def wake_word_detected(text: Any, wake_word: str = DEFAULT_WAKE_WORD) -> bool:
    """True when *text* contains *wake_word* as whole words."""
    words = _words(text)
    phrase = _words(wake_word)
    if not words or not phrase:
        return False
    return f" {phrase} " in f" {words} "


def strip_wake_word(text: Any, wake_word: str = DEFAULT_WAKE_WORD) -> str:
    """Remove the wake word and return the rest of the phrase as plain words."""
    words = _words(text)
    phrase = _words(wake_word)
    if not phrase:
        return words
    padded = f" {words} "
    needle = f" {phrase} "
    index = padded.find(needle)
    if index < 0:
        return words
    rest = padded[:index] + " " + padded[index + len(needle) :]
    return " ".join(rest.split())


def route_command(text: str) -> Tuple[str, str]:
    """Map a wake-word-stripped phrase to ``(command, argument)``.

    Returns ``("", "")`` when the phrase is not one of the five commands.
    Water can only be checked or closed.  Opening a valve by voice is not a
    command.
    """
    phrase = _words(text)
    if not phrase:
        return "", ""
    padded = f" {phrase} "
    # quiet / un-quiet
    if re.search(r"\b(stop quiet|voice on|unquiet|speak again|talk again)\b", phrase):
        return "unquiet", ""
    if re.search(r"\b(quiet|be quiet|stop talking|silence|mute)\b", phrase):
        return "quiet", ""
    # alert me
    if re.search(r"\b(alert me|send alert|send an alert|alert)\b", phrase):
        return "alert_me", ""
    # water: off/close is safe; opening the valve is not a command at all.
    if re.search(r"\b(water off|shut water|shut off water|close water|close the water|water shut off)\b", phrase):
        return "water_off", ""
    if re.search(r"\bwater\b", phrase) and re.search(r"\b(on|open|start|run)\b", phrase):
        return "", ""
    if re.search(r"\b(water|water status|check water)\b", phrase):
        return "water_status", ""
    # lights
    if re.search(r"\b(lights? on|turn on the lights?|turn the lights? on)\b", phrase):
        return "lights_on", ""
    if re.search(r"\b(lights? off|turn off the lights?|turn the lights? off)\b", phrase):
        return "lights_off", ""
    if re.search(r"\b(lights?|light status|check lights?)\b", phrase):
        return "lights_status", ""
    # status
    if re.search(r"\b(status|health|how are things|how is everything)\b", phrase):
        return "status", ""
    return "", ""


def _load_state(root: Path) -> Dict[str, Any]:
    path = Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME
    raw = read_private_json(Path(root).expanduser(), path)
    state: Dict[str, Any] = {
        "version": SCHEMA_VERSION,
        "enabled": False,
        "wake_word": DEFAULT_WAKE_WORD,
        "quiet": False,
        "last_results": [],
    }
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    state["enabled"] = bool(raw.get("enabled", False))
    wake = _clean(raw.get("wake_word"), 60).lower() or DEFAULT_WAKE_WORD
    state["wake_word"] = wake
    state["quiet"] = bool(raw.get("quiet", False))
    results = raw.get("last_results")
    if isinstance(results, list):
        state["last_results"] = [item for item in results[:MAX_RESULTS] if isinstance(item, Mapping)]
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    base = Path(root).expanduser()
    path = base / STATE_DIRECTORY / STATE_FILENAME
    if not safe_state_path(base, path):
        raise VoiceError("the voice settings path is not safe to write")
    write_private_json(
        base,
        path,
        {
            "version": SCHEMA_VERSION,
            "enabled": bool(state.get("enabled")),
            "wake_word": _clean(state.get("wake_word"), 60).lower() or DEFAULT_WAKE_WORD,
            "quiet": bool(state.get("quiet")),
            "last_results": list(state.get("last_results") or [])[:MAX_RESULTS],
        },
        error_cls=VoiceError,
        invalid_message="the voice settings path is not safe to write",
        failure_prefix="the voice settings could not be saved",
    )


class VoiceControl:
    """Local voice control with explicit opt-in and a visible indicator."""

    def __init__(
        self,
        root: Path,
        *,
        workspace: Optional[Path] = None,
        listener: Optional[Callable[..., Tuple[bool, str, Any]]] = None,
        speaker: Optional[Callable[..., Tuple[bool, Any]]] = None,
        devices: Any = None,
        health: Optional[Callable[..., Any]] = None,
        indicator: Optional[Callable[[bool], None]] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.workspace = Path(workspace).expanduser() if workspace is not None else self.root
        self.listener = listener
        self.speaker = speaker
        self.devices = devices
        self.health = health
        self.indicator = indicator
        self.clock = clock
        self.listening = False
        self._state = _load_state(self.root)

    # -- settings ---------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(self._state.get("enabled"))

    @property
    def quiet(self) -> bool:
        return bool(self._state.get("quiet"))

    @property
    def wake_word(self) -> str:
        return str(self._state.get("wake_word") or DEFAULT_WAKE_WORD)

    def set_wake_word(self, wake_word: str) -> str:
        phrase = _clean(wake_word, 60).lower()
        if not _words(phrase):
            raise VoiceError("the wake word must contain letters or numbers")
        self._state["wake_word"] = phrase
        _save_state(self.root, self._state)
        return phrase

    def enable(self) -> Dict[str, Any]:
        """Opt in.  Never called automatically."""
        self._state["enabled"] = True
        _save_state(self.root, self._state)
        return self.status_data()

    def disable(self) -> Dict[str, Any]:
        self._state["enabled"] = False
        self._state["quiet"] = False
        _save_state(self.root, self._state)
        return self.status_data()

    def set_quiet(self, value: bool) -> Dict[str, Any]:
        self._state["quiet"] = bool(value)
        _save_state(self.root, self._state)
        return {"ok": True, "quiet": self.quiet}

    def status_data(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "quiet": self.quiet,
            "wake_word": self.wake_word,
            "listening": self.listening,
            "indicator": "[listening]" if self.listening else "[not listening]",
            "commands": [dict(item) for item in COMMANDS],
            "last_results": [dict(item) for item in self._state.get("last_results") or []],
            "network": "none: voice stays on this machine",
        }

    def _remember(self, entry: Mapping[str, Any]) -> None:
        stamp = utc_stamp(self.clock)
        row = {"at": stamp, **dict(entry)}
        results = [row] + list(self._state.get("last_results") or [])
        self._state["last_results"] = results[:MAX_RESULTS]
        try:
            _save_state(self.root, self._state)
        except VoiceError:
            pass  # a read-only workspace still lets the command answer

    # -- indicator and speech ---------------------------------------------
    def _set_indicator(self, on: bool) -> None:
        self.listening = bool(on)
        if callable(self.indicator):
            try:
                self.indicator(self.listening)
            except Exception:  # noqa: BLE001 - the indicator must not stop listening
                pass

    def _default_listen(self, seconds: float) -> Tuple[bool, str, str]:
        # Imported lazily so this module never pulls audio code at import time.
        from .voice import listen as local_listen

        return local_listen(seconds=seconds)

    def _call_listener(self, seconds: float) -> Tuple[bool, str, str]:
        listener = self.listener or self._default_listen
        try:
            try:
                result = listener(seconds=seconds)
            except TypeError:
                result = listener()
        except Exception as exc:  # noqa: BLE001 - show the error, stay usable
            return False, "", f"The local microphone could not be used: {exc}"
        if not isinstance(result, tuple) or len(result) < 3:
            return False, "", "The local microphone returned an unexpected answer."
        ok, text, message = result[0], result[1], result[2]
        return bool(ok), str(text or ""), str(message or "")

    def _default_speak(self, text: str) -> Tuple[bool, str]:
        from .voice import speak as local_speak

        return local_speak(text)

    def speak_text(self, text: str) -> Tuple[bool, str]:
        """Speak through a local engine unless quiet mode is on."""
        message = _clean(text, 400)
        if not message:
            return True, ""
        if self.quiet:
            return False, "Quiet mode is on. Nothing was spoken."
        speaker = self.speaker or self._default_speak
        try:
            try:
                result = speaker(message)
            except TypeError:
                result = speaker(message, None)
        except Exception as exc:  # noqa: BLE001 - text is always shown
            return False, f"The local speaker could not be used: {exc}"
        if isinstance(result, tuple) and len(result) >= 2:
            ok, detail = result[0], result[1]
            if not ok and not detail:
                detail = "The local speaker did not work."
            return bool(ok), str(detail or "")
        return bool(result), ""

    def say(
        self, text: str, *, require_enabled: bool = True, bypass_quiet: bool = False
    ) -> Dict[str, Any]:
        if require_enabled and not self.enabled:
            return {"ok": False, "text": REFUSED_MESSAGE, "spoken": False}
        clean = _clean(text, 400)
        if not clean:
            return {"ok": False, "text": "Type the words to say.", "spoken": False}
        if bypass_quiet:
            was_quiet = self._state["quiet"]
            self._state["quiet"] = False
            try:
                ok, detail = self.speak_text(clean)
            finally:
                self._state["quiet"] = was_quiet
        else:
            ok, detail = self.speak_text(clean)
        return {
            "ok": True,
            "text": clean,
            "spoken": bool(ok),
            "speaker_message": detail,
        }

    # -- device helpers ---------------------------------------------------
    def _device_manager(self) -> Any:
        if self.devices is not None:
            return self.devices
        from .devices import DeviceManager

        manager = DeviceManager(self.workspace)
        self.devices = manager
        return manager

    def _light_points(self) -> List[Tuple[str, str]]:
        try:
            manager = self._device_manager()
            data = manager.list_data()
        except Exception:  # noqa: BLE001 - no device registry is a normal state
            return []
        found: List[Tuple[str, str]] = []
        for device in data.get("devices") or []:
            if not isinstance(device, Mapping):
                continue
            for point in device.get("points") or []:
                if not isinstance(point, Mapping):
                    continue
                kind = str(point.get("kind") or "").lower()
                name = str(point.get("name") or "")
                if kind == "light" or "light" in name.lower():
                    found.append((str(device.get("name") or ""), name))
        return found

    def _valve_points(self) -> List[Tuple[str, str]]:
        try:
            manager = self._device_manager()
            data = manager.list_data()
        except Exception:  # noqa: BLE001
            return []
        found: List[Tuple[str, str]] = []
        for device in data.get("devices") or []:
            if not isinstance(device, Mapping):
                continue
            for point in device.get("points") or []:
                if not isinstance(point, Mapping):
                    continue
                name = str(point.get("name") or "")
                kind = str(point.get("kind") or "").lower()
                if kind in ("switch", "binary_sensor") and "valve" in name.lower():
                    found.append((str(device.get("name") or ""), name))
        return found

    # -- commands ---------------------------------------------------------
    def _status_reply(self) -> str:
        report: Any = None
        try:
            if self.health is not None:
                report = self.health(self.workspace)
            else:
                from .field_health import health_report

                report = health_report(self.workspace)
        except Exception:  # noqa: BLE001 - never invent a score
            report = None
        if not isinstance(report, Mapping):
            return "Health status is not available right now. No score was made up."
        score = report.get("score")
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            return "Health status is not available right now. No score was made up."
        text = f"Health score: {int(round(float(score)))} out of 100."
        fixes = report.get("top_fixes")
        if isinstance(fixes, list) and fixes:
            first = fixes[0]
            if isinstance(first, Mapping):
                first = first.get("fix") or first.get("title") or ""
            if first:
                text += f" Top fix: {_clean(first, 180)}"
        if report.get("provisional"):
            text += " Some checks are unknown."
        return text

    def _lights_reply(self, command: str) -> Tuple[str, bool, str]:
        points = self._light_points()
        if not points:
            return "No lights are set up. Add a light point to your device list first.", True, ""
        try:
            manager = self._device_manager()
        except Exception:  # noqa: BLE001
            return "The device list could not be read.", False, ""
        if command == "lights_status":
            parts: List[str] = []
            for device_name, point_name in points:
                try:
                    readings = manager.read(device_name, point_name)
                    value = readings[0].text() if readings else "unknown"
                except Exception:  # noqa: BLE001
                    value = "unknown"
                parts.append(f"{device_name}.{point_name} is {value}")
            reply = "Lights: " + "; ".join(parts) + "."
            return reply, True, ""
        want = "on" if command == "lights_on" else "off"
        done: List[str] = []
        problems: List[str] = []
        for device_name, point_name in points:
            try:
                result = manager.set(device_name, point_name, want, source="voice")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{device_name}.{point_name}: {exc}")
                continue
            ok = bool(getattr(result, "ok", False))
            confirmed = bool(getattr(result, "confirmed", False))
            detail = _clean(getattr(result, "detail", ""), 160)
            if ok and confirmed:
                done.append(f"{device_name}.{point_name}")
            elif ok:
                problems.append(
                    f"{device_name}.{point_name}: the command was accepted but not confirmed"
                )
            else:
                problems.append(f"{device_name}.{point_name}: {detail or 'refused'}")
        if done and not problems:
            try:
                log_record(
                    self.root,
                    "action",
                    "voice",
                    f"Voice command turned lights {want}",
                    "Changed: " + ", ".join(done),
                    clock=self.clock,
                )
            except FieldLogError:
                pass
            return f"I turned the lights {want}.", True, ""
        if done:
            try:
                log_record(
                    self.root,
                    "action",
                    "voice",
                    f"Voice command turned some lights {want}",
                    "Changed: " + ", ".join(done) + ". Problems: " + "; ".join(problems),
                    clock=self.clock,
                )
            except FieldLogError:
                pass
            return (
                f"Lights changed: {', '.join(done)}. Some did not change: {'; '.join(problems)}.",
                False,
                "; ".join(problems),
            )
        try:
            log_record(
                self.root,
                "decision",
                "voice",
                f"Voice command could not turn lights {want}",
                "; ".join(problems),
                clock=self.clock,
            )
        except FieldLogError:
            pass
        return "I could not turn the lights " + want + ". " + "; ".join(problems) + ".", False, ""

    def _water_status_text(self) -> str:
        path = self.workspace / GUARDIAN_STATE
        raw = read_private_json(self.workspace, path)
        if not isinstance(raw, Mapping) or not raw:
            return "The water guardian is not set up yet. There is no water state to report."
        valve = ""
        for key in ("valve_state", "valve", "water_valve_state", "last_valve"):
            value = raw.get(key)
            if isinstance(value, bool):
                valve = "open" if value else "closed"
                break
            if value not in (None, ""):
                valve = _clean(value, 40)
                break
        level = _clean(raw.get("level") or raw.get("alert") or raw.get("state"), 40)
        override = raw.get("override")
        bits: List[str] = []
        bits.append(f"Water valve is {valve}." if valve else "Water valve state is unknown.")
        if level:
            bits.append(f"Guardian level: {level}.")
        if override:
            bits.append("Manual override is on.")
        return " ".join(bits)

    def _water_reply(self, command: str) -> Tuple[str, bool, str]:
        if command == "water_status":
            return self._water_status_text(), True, ""
        # Only the safe direction: close the valve.  Opening is not offered.
        points = self._valve_points()
        if not points:
            return "No water valve is set up. Close the main valve by hand if water is leaking.", False, ""
        try:
            manager = self._device_manager()
        except Exception:  # noqa: BLE001
            return "The device list could not be read. Close the main valve by hand.", False, ""
        done: List[str] = []
        problems: List[str] = []
        for device_name, point_name in points:
            try:
                result = manager.set(device_name, point_name, "off", source="voice")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{device_name}.{point_name}: {exc}")
                continue
            ok = bool(getattr(result, "ok", False))
            confirmed = bool(getattr(result, "confirmed", False))
            detail = _clean(getattr(result, "detail", ""), 160)
            if ok and confirmed:
                done.append(f"{device_name}.{point_name}")
            elif ok:
                problems.append(
                    f"{device_name}.{point_name}: accepted but not confirmed; close it by hand"
                )
            else:
                problems.append(f"{device_name}.{point_name}: {detail or 'refused'}; close it by hand")
        if done and not problems:
            try:
                log_record(
                    self.root,
                    "action",
                    "voice",
                    "Voice command closed the water valve",
                    "Closed: " + ", ".join(done),
                    clock=self.clock,
                )
            except FieldLogError:
                pass
            return "I closed the water valve.", True, ""
        try:
            log_record(
                self.root,
                "alert" if not done else "decision",
                "voice",
                "Voice command could not confirm the water valve closed",
                ("Closed: " + ", ".join(done) + ". " if done else "") + "; ".join(problems),
                clock=self.clock,
            )
        except FieldLogError:
            pass
        prefix = f"Closed: {', '.join(done)}. " if done else "I could not close the water valve. "
        return prefix + "Close the main valve by hand and check. " + "; ".join(problems), False, ""

    def _alert_reply(self) -> Tuple[str, bool, str]:
        try:
            entry = log_record(
                self.root,
                "alert",
                "voice",
                "You asked to be alerted",
                "Voice command: alert me.",
                clock=self.clock,
            )
        except FieldLogError as exc:
            return f"I could not save the alert: {exc}", False, ""
        return "Alert recorded. It will show in your daily digest.", True, str(entry.get("id") or "")

    def handle_command(
        self, transcript: str, *, require_wake_word: bool = True
    ) -> Dict[str, Any]:
        """Run one already-transcribed phrase and return a plain result."""
        if not self.enabled:
            return {
                "ok": False,
                "command": "",
                "reply": REFUSED_MESSAGE,
                "spoken": False,
                "listening": self.listening,
            }
        raw = _clean(transcript, 400)
        if not raw:
            return {
                "ok": False,
                "command": "",
                "reply": "I did not hear a command.",
                "spoken": False,
                "listening": self.listening,
            }
        if require_wake_word and not wake_word_detected(raw, self.wake_word):
            reply = f"Say the wake word first: '{self.wake_word} status'."
            return {
                "ok": False,
                "command": "",
                "reply": reply,
                "spoken": False,
                "listening": self.listening,
            }
        rest = strip_wake_word(raw, self.wake_word) if require_wake_word else _words(raw)
        command, argument = route_command(rest)
        if not command:
            reply = (
                "I only know five commands: status, lights on or off, water or water off, "
                "alert me, and quiet."
            )
            result = {"ok": False, "command": "", "reply": reply}
        elif command == "status":
            result = {"ok": True, "command": command, "reply": self._status_reply()}
        elif command in ("lights_on", "lights_off", "lights_status"):
            reply, ok, detail = self._lights_reply(command)
            result = {"ok": ok, "command": "lights", "reply": reply, "detail": detail}
        elif command in ("water_off", "water_status"):
            reply, ok, detail = self._water_reply(command)
            result = {"ok": ok, "command": "water", "reply": reply, "detail": detail}
        elif command == "alert_me":
            reply, ok, entry_id = self._alert_reply()
            result = {"ok": ok, "command": "alert me", "reply": reply, "alert_id": entry_id}
        elif command == "quiet":
            self.set_quiet(True)
            result = {
                "ok": True,
                "command": "quiet",
                "reply": (
                    "Quiet mode is on. I will not speak until you say "
                    f"'{self.wake_word} voice on'."
                ),
                "quiet": True,
            }
        elif command == "unquiet":
            self.set_quiet(False)
            result = {
                "ok": True,
                "command": "quiet",
                "reply": "Quiet mode is off. I can speak again.",
                "quiet": False,
            }
        else:  # pragma: no cover - route_command only returns known names
            result = {"ok": False, "command": "", "reply": "I did not understand that."}

        spoken = False
        speaker_message = ""
        # Quiet was just turned on: show the reply as text only.
        if not self.quiet:
            spoken, speaker_message = self.speak_text(result["reply"])
        result.update(
            {
                "spoken": bool(spoken),
                "speaker_message": speaker_message,
                "quiet": self.quiet,
                "listening": self.listening,
            }
        )
        self._remember(
            {
                "command": result.get("command", ""),
                "ok": bool(result.get("ok")),
                "reply": _clean(result.get("reply"), 240),
            }
        )
        return result

    def listen_once(
        self,
        *,
        seconds: float = DEFAULT_SECONDS,
        require_wake_word: bool = True,
    ) -> Dict[str, Any]:
        """Open the local microphone once, show the indicator, and run a command."""
        if not self.enabled:
            return {
                "ok": False,
                "command": "",
                "reply": REFUSED_MESSAGE,
                "spoken": False,
                "listening": False,
            }
        try:
            wait = max(1.0, min(float(seconds), 60.0))
        except (TypeError, ValueError):
            wait = DEFAULT_SECONDS
        self._set_indicator(True)
        try:
            ok, transcript, message = self._call_listener(wait)
        finally:
            self._set_indicator(False)
        if not ok:
            reply = message or "The local microphone did not work."
            return {
                "ok": False,
                "command": "",
                "reply": reply,
                "spoken": False,
                "listening": False,
            }
        if not _words(transcript):
            reply = "I did not hear any words."
            spoken, speaker_message = self.speak_text(reply)
            self._remember({"command": "", "ok": False, "reply": reply})
            return {
                "ok": False,
                "command": "",
                "reply": reply,
                "spoken": bool(spoken),
                "speaker_message": speaker_message,
                "listening": False,
            }
        return self.handle_command(transcript, require_wake_word=require_wake_word)


# ---------------------------------------------------------------------------
# CLI integration
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["status", "enable", "disable", "listen", "command", "say"],
        help="status, enable, disable, listen, command or say",
    )
    parser.add_argument(
        "text",
        nargs="*",
        help="phrase for 'command' or words for 'say'",
    )
    parser.add_argument(
        "--wake-word",
        dest="wake_word",
        default="",
        help="wake word to require (default: the saved wake word, 'hey offgrid')",
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=DEFAULT_SECONDS,
        help="how long to listen for one spoken command (default: 8)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")


def _print_voice(result: Mapping[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return
    reply = str(result.get("reply") or result.get("text") or "")
    if reply:
        print(reply)
    if result.get("listening") is not None:
        print("[listening]" if result.get("listening") else "[not listening]")
    if result.get("spoken"):
        print("(spoken locally)")
    elif result.get("speaker_message"):
        print(f"(speaker: {result['speaker_message']})")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    control = VoiceControl(workspace)
    action = str(getattr(args, "action", "status") or "status")
    as_json = bool(getattr(args, "json", False))

    if action == "enable":
        data = control.enable()
        if as_json:
            print(json.dumps(data, indent=2, sort_keys=True))
        else:
            print("Voice control is on. It stays on this machine.")
            print(
                f"Say '{control.wake_word} status', '{control.wake_word} lights on', "
                f"'{control.wake_word} water off', '{control.wake_word} alert me', "
                f"or '{control.wake_word} quiet'."
            )
            print("The microphone opens only when you run: offgrid voice listen")
        return 0

    if action == "disable":
        data = control.disable()
        if as_json:
            print(json.dumps(data, indent=2, sort_keys=True))
        else:
            print("Voice control is off. The microphone will not open.")
        return 0

    if action == "status":
        data = control.status_data()
        if as_json:
            print(json.dumps(data, indent=2, sort_keys=True))
        else:
            print("Voice control is " + ("ON" if data["enabled"] else "OFF") + ".")
            print("Wake word: " + str(data["wake_word"]))
            print("Quiet mode is " + ("ON" if data["quiet"] else "OFF") + ".")
            print("Indicator: " + str(data["indicator"]))
            print("Audio stays on this machine. No cloud voice is used.")
            if not data["enabled"]:
                print("Turn it on with: offgrid voice enable")
            for item in data["commands"]:
                print(f"  {item['example']:<32} {item['help']}")
        return 0

    if action == "listen":
        if getattr(args, "wake_word", ""):
            control.set_wake_word(args.wake_word)

        def show(on: bool) -> None:
            if not as_json:
                print("[listening]" if on else "[not listening]", flush=True)

        control.indicator = show
        result = control.listen_once(seconds=getattr(args, "seconds", DEFAULT_SECONDS))
        _print_voice(result, as_json)
        return 0 if result.get("ok") else 1

    if action == "command":
        phrase = " ".join(getattr(args, "text", []) or []).strip()
        if not phrase:
            print("Type a phrase, for example: offgrid voice command \"hey offgrid status\"")
            return 2
        if getattr(args, "wake_word", ""):
            control.set_wake_word(args.wake_word)
        result = control.handle_command(phrase)
        _print_voice(result, as_json)
        return 0 if result.get("ok") else 1

    if action == "say":
        phrase = " ".join(getattr(args, "text", []) or []).strip()
        if not phrase:
            print("Type the words to say, for example: offgrid voice say \"The generator is ready.\"")
            return 2
        result = control.say(phrase)
        _print_voice(result, as_json)
        return 0 if result.get("ok") else 1

    print("Unknown voice action.")
    return 2
