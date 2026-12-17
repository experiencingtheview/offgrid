"""Opt-in local wake-word voice calls with a deterministic simulated backend.

A local hub enables voice mode explicitly with ``voice_call`` config or
``offgrid voice call --enable-voice``. In voice mode this module waits for a
configurable wake word, opens a hands-free call, accepts a dictated task or
local command, sends the task to a handler, speaks the reply through the audio
backend, and records the exchange and result in a private local log
(``.offgrid/voice/calls.jsonl`` by default).

Honest limits (also returned by ``VOICE_CALL_NOTE`` and ``HARDWARE_NOTE``):

- Voice mode is off until the local operator turns it on.
- No cloud audio, account or telemetry is used.
- The simulated backend is deterministic: it reads scripted utterances in
  order and records spoken replies. It is local software with no microphone,
  built for tests and demos.
- Real microphone capture needs microphone hardware, a local speech-to-text
  engine and validation on real hardware. That backend is not enabled or
  validated in this build and raises a clear error instead of pretending.
- Dictated tasks follow the same command policy as chat (ask, auto or deny).
- The log can hold personal dictation, so it stays owner-only and local.
"""

from __future__ import annotations

import json
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .private import append_private_text, ensure_private_dir, write_private_text

DEFAULT_WAKE_WORD = "hey offgrid"
DEFAULT_CALL_TURNS = 4
DEFAULT_MAX_CALLS = 3
MAX_WAKE_WORD_CHARS = 64
MAX_UTTERANCE_CHARS = 4000
MAX_TASK_CHARS = 2000
MAX_REPLY_CHARS = 8000
MAX_SCRIPT_UTTERANCES = 200
MAX_SCRIPT_BYTES = 1024 * 1024
MAX_LOG_BYTES = 2 * 1024 * 1024
MAX_LOG_ENTRIES = 200
MAX_TURNS_CAP = 50
MAX_CALLS_CAP = 50

VOICE_CALL_NOTE = (
    "Voice call is opt-in and local only. No cloud audio, account or telemetry. "
    "The simulated backend is deterministic: it uses scripted text with no "
    "microphone and records spoken replies for tests and demos. Real microphone "
    "capture needs local audio hardware and a local speech-to-text engine and has "
    "not been validated on real hardware in this build. Dictated tasks follow the "
    "same command policy as chat. The transcript and result log stays private on "
    "this machine."
)

SIMULATED_NOTE = (
    "Deterministic simulated local audio backend: reads scripted utterances in "
    "order, records spoken replies, and needs no microphone, no cloud and no "
    "network. Use it for tests and demos; it is not real audio capture."
)

HARDWARE_NOTE = (
    "Real microphone capture needs a local microphone, a local speech-to-text "
    "engine and validation on real hardware. It is not enabled or validated in "
    "this build. Use --backend simulated with --script FILE or --utterance TEXT "
    "for deterministic CI and demo runs."
)

GREETING = (
    "I am listening. Tell me a task or command. Say goodbye, hang up or stop to "
    "end the call."
)

HELP_REPLY = (
    "Say a task for the local OffGrid team, for example plan a small garden or "
    "check the generator notes. Say help or what can you do for this message. "
    "Say goodbye, hang up or stop to end the call."
)

FAREWELL = "Call ended."
TURN_LIMIT_REPLY = (
    "That is the end of this call. Say the wake word again for another call."
)

END_PHRASES = frozenset(
    {
        "goodbye",
        "good bye",
        "bye",
        "bye bye",
        "end call",
        "hang up",
        "hangup",
        "that's all",
        "thats all",
        "stop listening",
        "cancel call",
        "stop",
        "cancel",
        "quit",
        "exit",
    }
)

HELP_PHRASES = frozenset(
    {
        "help",
        "commands",
        "voice help",
        "what can i say",
        "what can i do",
        "what can you do",
    }
)

END_STRIP = " \t\r\n,.;:!?-\u2014\u2013"


class VoiceCallError(Exception):
    """Raised for voice call usage, configuration or backend errors."""


class VoiceOptInError(VoiceCallError):
    """Raised when voice mode has not been enabled by the local operator."""


class VoiceBackendError(VoiceCallError):
    """Raised when the selected audio backend cannot listen or speak."""


def _clean_text(value: Any, limit: int) -> str:
    """Single-line UTF-8 text without control characters, capped in length."""
    if value is None:
        return ""
    text = str(value)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", "replace").decode("utf-8")
    cleaned = "".join(ch if ord(ch) >= 32 and ord(ch) != 127 else " " for ch in text)
    return " ".join(cleaned.split())[:limit]


def _iso(timestamp: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(timestamp))


def _word_tokens(text: str) -> List[Tuple[str, int, int]]:
    return [
        (match.group(0).casefold(), match.start(), match.end())
        for match in re.finditer(r"[\w']+", text, flags=re.UNICODE)
    ]


def normalise_wake_word(value: Any) -> str:
    """Validate and normalise a configurable wake word phrase."""
    text = _clean_text(value, MAX_WAKE_WORD_CHARS + 64).strip(END_STRIP)
    if not text:
        raise VoiceCallError("wake word must not be empty")
    tokens = [token for token, _start, _end in _word_tokens(text)]
    if not tokens:
        raise VoiceCallError("wake word needs at least one word")
    normalised = " ".join(tokens)
    if len(normalised) > MAX_WAKE_WORD_CHARS:
        raise VoiceCallError(
            f"wake word is too long; keep it to {MAX_WAKE_WORD_CHARS} characters or fewer"
        )
    return normalised


def detect_wake_word(text: Any, wake_word: Any) -> Tuple[bool, str]:
    """Return ``(matched, remainder)`` for a transcript and wake word.

    Matching ignores case and punctuation between words and requires whole
    words. Trailing text after the wake word is returned so a single utterance
    such as "Hey, OffGrid, check the gate" can open a call with a task.
    """
    cleaned = _clean_text(text, MAX_UTTERANCE_CHARS)
    if not cleaned:
        return False, ""
    phrase = normalise_wake_word(wake_word)
    phrase_tokens = [token for token, _start, _end in _word_tokens(phrase)]
    text_tokens = _word_tokens(cleaned)
    width = len(phrase_tokens)
    if not phrase_tokens or width > len(text_tokens):
        return False, ""
    for index in range(0, len(text_tokens) - width + 1):
        chunk = [token for token, _start, _end in text_tokens[index : index + width]]
        if chunk == phrase_tokens:
            end = text_tokens[index + width - 1][2]
            return True, cleaned[end:].lstrip(END_STRIP)
    return False, ""


def _normalise_phrase(text: Any) -> str:
    cleaned = _clean_text(text, 200).replace("\u2019", "'").casefold()
    return cleaned.strip(END_STRIP)


def is_end_phrase(text: Any) -> bool:
    """True when the utterance asks to end the call."""
    return _normalise_phrase(text) in END_PHRASES


def is_help_phrase(text: Any) -> bool:
    """True for a built-in local voice help command."""
    return _normalise_phrase(text) in HELP_PHRASES


@dataclass(frozen=True)
class Utterance:
    """One local transcript supplied by an audio backend."""

    text: str
    index: int = 0


class AudioBackend:
    """Local audio backend interface: listen for a transcript, speak a reply."""

    name = "base"

    def listen(self) -> Optional[Utterance]:
        raise NotImplementedError

    def speak(self, text: str) -> None:
        raise NotImplementedError

    def close(self) -> None:
        """Release backend resources. Safe to call more than once."""

    def status(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "available": False,
            "hardware_validated": False,
            "note": "",
        }


class SimulatedAudioBackend(AudioBackend):
    """Deterministic scripted audio backend with no microphone or network.

    Each scripted item is one local transcript. ``listen()`` returns the items
    in order and then ``None``. ``speak()`` records every spoken reply with a
    timestamp so tests can check what OffGrid said.
    """

    name = "simulated"

    def __init__(
        self,
        script: Sequence[Any],
        *,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        if isinstance(script, (str, bytes)) or script is None:
            raise VoiceCallError("simulated script must be a list of utterances")
        texts: List[str] = []
        for item in list(script):
            if isinstance(item, dict):
                raw = item.get("text", item.get("utterance", ""))
            else:
                raw = item
            if not isinstance(raw, str):
                raise VoiceCallError("each simulated utterance must be text")
            cleaned = _clean_text(raw, MAX_UTTERANCE_CHARS)
            if cleaned:
                texts.append(cleaned)
        if len(texts) > MAX_SCRIPT_UTTERANCES:
            raise VoiceCallError(
                f"simulated script is too long; keep it to {MAX_SCRIPT_UTTERANCES} utterances"
            )
        self._script: Tuple[str, ...] = tuple(texts)
        self._clock = clock or time.time
        self._index = 0
        self.spoken: List[Dict[str, Any]] = []

    @property
    def script(self) -> Tuple[str, ...]:
        return self._script

    @property
    def position(self) -> int:
        return self._index

    @property
    def remaining(self) -> int:
        return max(0, len(self._script) - self._index)

    def listen(self) -> Optional[Utterance]:
        if self._index >= len(self._script):
            return None
        index = self._index
        self._index += 1
        return Utterance(text=self._script[index], index=index)

    def speak(self, text: str) -> None:
        cleaned = _clean_text(text, MAX_REPLY_CHARS)
        if not cleaned:
            return
        now = float(self._clock())
        self.spoken.append(
            {"text": cleaned, "at": now, "at_iso": _iso(now)}
        )

    def status(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "available": True,
            "hardware_validated": False,
            "script_length": len(self._script),
            "remaining": self.remaining,
            "note": SIMULATED_NOTE,
        }


LOCAL_AUDIO_TOOLS = (
    "arecord",
    "ffmpeg",
    "whisper-cli",
    "whisper-cpp",
    "whisper",
    "vosk-transcriber",
)


def local_audio_status(
    which: Optional[Callable[[str], Optional[str]]] = None,
) -> Dict[str, Any]:
    """Read-only readiness check for the real-microphone backend.

    Finding tools does not make real capture available: it still needs a
    physical microphone and validation on real hardware. This never captures
    audio and never creates files.
    """
    finder = which or shutil.which
    found: List[str] = []
    for executable in LOCAL_AUDIO_TOOLS:
        try:
            if finder(executable):
                found.append(executable)
        except Exception:
            continue
    return {
        "name": "local_microphone",
        "available": False,
        "hardware_validated": False,
        "tools_found": found,
        "required": [
            "microphone hardware",
            "local speech-to-text engine",
            "local speaker output",
            "validation on real hardware",
        ],
        "note": HARDWARE_NOTE,
    }


class LocalMicrophoneBackend(AudioBackend):
    """Placeholder for real microphone capture; raises an honest error.

    Real capture needs hardware and a local speech-to-text engine that this
    build does not validate. It never records audio or falls back to the
    simulated backend without telling the operator.
    """

    name = "local_microphone"

    def __init__(self, which: Optional[Callable[[str], Optional[str]]] = None) -> None:
        self._which = which

    def listen(self) -> Optional[Utterance]:
        raise VoiceBackendError(HARDWARE_NOTE)

    def speak(self, text: str) -> None:
        raise VoiceBackendError(HARDWARE_NOTE)

    def status(self) -> Dict[str, Any]:
        return local_audio_status(which=self._which)


def voice_log_path(config: Any) -> Path:
    raw = str(getattr(config, "voice_call_dir", ".offgrid/voice") or ".offgrid/voice")
    workspace = str(getattr(config, "workspace", ".") or ".")
    return Path(workspace) / raw / "calls.jsonl"


class VoiceCallLog:
    """Private local JSONL log of voice calls, exchanges and results."""

    def __init__(self, config: Any) -> None:
        self.path = voice_log_path(config)

    def record(self, entry: Dict[str, Any]) -> Path:
        line = json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
        append_private_text(self.path, line)
        self._trim()
        return self.path

    def _trim(self) -> None:
        try:
            if self.path.is_symlink() or not self.path.is_file():
                return
            if self.path.stat().st_size <= MAX_LOG_BYTES:
                return
            raw = self.path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        lines = [line for line in raw.splitlines() if line.strip()]
        kept: List[str] = []
        total = 0
        budget = MAX_LOG_BYTES // 2
        for line in reversed(lines):
            size = len(line.encode("utf-8")) + 1
            if kept and (total + size > budget or len(kept) >= MAX_LOG_ENTRIES):
                break
            kept.append(line)
            total += size
        try:
            ensure_private_dir(self.path.parent)
            write_private_text(
                self.path, ("\n".join(reversed(kept)) + "\n") if kept else ""
            )
        except OSError:
            pass

    def read(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Read recent call records without creating any file or folder."""
        try:
            count = int(limit)
        except (TypeError, ValueError):
            count = 20
        if count <= 0:
            count = 20
        count = min(count, 1000)
        try:
            if self.path.is_symlink() or not self.path.is_file():
                return []
            raw = self.path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        calls: List[Dict[str, Any]] = []
        for line in raw.splitlines():
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                calls.append(item)
        return calls[-count:]

    def count(self) -> int:
        return len(self.read(limit=1000))


def load_simulated_script(path: Any) -> List[str]:
    """Load a deterministic script file: JSON list/dict or one line per utterance."""
    script_path = Path(str(path)).expanduser()
    try:
        if script_path.is_symlink() or not script_path.is_file():
            raise VoiceCallError(f"simulated script file not found: {script_path}")
        if script_path.stat().st_size > MAX_SCRIPT_BYTES:
            raise VoiceCallError("simulated script file is too large (limit 1 MB)")
        raw = script_path.read_text(encoding="utf-8")
    except VoiceCallError:
        raise
    except (OSError, UnicodeError) as exc:
        raise VoiceCallError(f"could not read simulated script: {exc}") from exc
    stripped = raw.lstrip()
    items: List[Any]
    if stripped.startswith("["):
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise VoiceCallError(f"simulated script JSON is invalid: {exc}") from exc
        if not isinstance(data, list):
            raise VoiceCallError("simulated script JSON must be a list of strings")
        items = data
    elif stripped.startswith("{"):
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise VoiceCallError(f"simulated script JSON is invalid: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("utterances"), list):
            raise VoiceCallError(
                "simulated script JSON object needs an 'utterances' list"
            )
        items = data["utterances"]
    else:
        items = raw.splitlines()
    cleaned: List[str] = []
    for item in items:
        if isinstance(item, dict):
            raw_text = item.get("text", item.get("utterance", ""))
        else:
            raw_text = item
        if not isinstance(raw_text, str):
            raise VoiceCallError("each simulated utterance must be text")
        text = _clean_text(raw_text, MAX_UTTERANCE_CHARS)
        if text:
            cleaned.append(text)
    if not cleaned:
        raise VoiceCallError("simulated script is empty")
    if len(cleaned) > MAX_SCRIPT_UTTERANCES:
        raise VoiceCallError(
            f"simulated script is too long; keep it to {MAX_SCRIPT_UTTERANCES} utterances"
        )
    return cleaned


def _normalise_handler_result(raw: Any) -> Tuple[str, Dict[str, Any], str]:
    """Turn a handler return value into ``(reply, result_meta, error)``."""
    if isinstance(raw, dict):
        error = _clean_text(raw.get("error") or "", 500)
        result: Dict[str, Any] = {}
        changed = raw.get("changed", raw.get("changed_files"))
        if isinstance(changed, (list, tuple)):
            result["changed"] = [
                _clean_text(item, 300) for item in changed if _clean_text(item, 300)
            ][:50]
        elif isinstance(changed, str) and changed.strip():
            result["changed"] = [_clean_text(changed, 300)]
        if "verify_ok" in raw and raw.get("verify_ok") is not None:
            result["verify_ok"] = bool(raw.get("verify_ok"))
        if raw.get("verify_command"):
            result["verify_command"] = _clean_text(raw.get("verify_command"), 300)
        if raw.get("command"):
            result["command"] = _clean_text(raw.get("command"), 80)
        if raw.get("model"):
            result["model"] = _clean_text(raw.get("model"), 120)
        if error:
            result["error"] = error
        reply = raw.get("reply", raw.get("summary", ""))
        reply_text = _clean_text(reply, MAX_REPLY_CHARS)
        if not reply_text:
            reply_text = (
                f"I could not complete that: {error}" if error else "Done."
            )
        return reply_text, result, error
    if raw is None:
        return "Done.", {}, ""
    return _clean_text(raw, MAX_REPLY_CHARS) or "Done.", {}, ""


class VoiceCallSession:
    """Listen for a wake word, run a hands-free call and record exchanges."""

    def __init__(
        self,
        config: Any,
        workspace: Any,
        backend: AudioBackend,
        handler: Callable[[str], Any],
        *,
        wake_word: Optional[str] = None,
        max_turns: int = DEFAULT_CALL_TURNS,
        max_calls: int = DEFAULT_MAX_CALLS,
        clock: Optional[Callable[[], float]] = None,
        log: Optional[VoiceCallLog] = None,
    ) -> None:
        if not callable(handler):
            raise VoiceCallError("voice call needs a task handler")
        self.config = config
        self.workspace = workspace
        self.backend = backend
        self.handler = handler
        raw_wake = (
            wake_word
            if wake_word is not None and str(wake_word).strip()
            else getattr(config, "wake_word", "") or DEFAULT_WAKE_WORD
        )
        self.wake_word = normalise_wake_word(raw_wake)
        try:
            self.max_turns = int(max_turns)
            self.max_calls = int(max_calls)
        except (TypeError, ValueError):
            raise VoiceCallError("call turn and call count limits must be whole numbers") from None
        if self.max_turns < 1 or self.max_calls < 1:
            raise VoiceCallError("call turn and call count limits must be at least 1")
        self.max_turns = min(self.max_turns, MAX_TURNS_CAP)
        self.max_calls = min(self.max_calls, MAX_CALLS_CAP)
        self._clock = clock or time.time
        self.log = log or VoiceCallLog(config)
        self.spoken: List[Dict[str, Any]] = []
        self._heard = 0
        self._ignored = 0

    def _say(self, call: Dict[str, Any], text: str, kind: str = "system") -> None:
        cleaned = _clean_text(text, MAX_REPLY_CHARS)
        if not cleaned:
            return
        now = float(self._clock())
        entry = {
            "text": cleaned,
            "kind": kind,
            "call": call.get("id", ""),
            "at": now,
            "at_iso": _iso(now),
        }
        try:
            self.backend.speak(cleaned)
        except Exception as exc:  # noqa: BLE001 - keep the transcript honest
            call.setdefault("warnings", []).append(
                "speak failed: " + _clean_text(exc, 300)
            )
        self.spoken.append(entry)
        call.setdefault("spoken", []).append(entry)

    def _handle_task(self, text: str) -> Dict[str, Any]:
        now = float(self._clock())
        task_text = _clean_text(text, MAX_TASK_CHARS)
        if is_help_phrase(task_text):
            return {
                "task": task_text,
                "kind": "command",
                "reply": HELP_REPLY,
                "result": {"command": "help"},
                "error": "",
                "at": now,
                "at_iso": _iso(now),
            }
        try:
            raw = self.handler(task_text)
        except Exception as exc:  # noqa: BLE001 - record one failed task
            message = _clean_text(str(exc) or exc.__class__.__name__, 500)
            return {
                "task": task_text,
                "kind": "task",
                "reply": f"I could not complete that: {message}",
                "result": {"error": message},
                "error": message,
                "at": now,
                "at_iso": _iso(now),
            }
        reply, result, error = _normalise_handler_result(raw)
        return {
            "task": task_text,
            "kind": "task",
            "reply": reply,
            "result": result,
            "error": error,
            "at": now,
            "at_iso": _iso(now),
        }

    def _run_call(
        self,
        wake_utterance: Utterance,
        remainder: str,
        call_number: int,
        stop_event: Any,
    ) -> Dict[str, Any]:
        now = float(self._clock())
        call: Dict[str, Any] = {
            "id": f"call-{int(now * 1000)}-{call_number}",
            "started": now,
            "started_iso": _iso(now),
            "ended": 0.0,
            "ended_iso": "",
            "wake_word": self.wake_word,
            "backend": self.backend.name,
            "wake_utterance": wake_utterance.text,
            "wake_remainder": remainder,
            "utterances": [wake_utterance.text],
            "exchanges": [],
            "spoken": [],
            "turns": 0,
            "end_reason": "",
            "warnings": [],
        }
        self._say(call, GREETING, "greeting")
        pending: Optional[str] = remainder or None
        while True:
            if stop_event is not None and getattr(stop_event, "is_set", lambda: False)():
                call["end_reason"] = "stop_requested"
                break
            if pending is not None:
                text = pending
                pending = None
            else:
                try:
                    item = self.backend.listen()
                except VoiceCallError as exc:
                    call["warnings"].append(_clean_text(exc, 500))
                    call["end_reason"] = "backend_unavailable"
                    break
                if item is None:
                    call["end_reason"] = "script_end"
                    break
                self._heard += 1
                call["utterances"].append(item.text)
                text = item.text
            matched, remainder_text = detect_wake_word(text, self.wake_word)
            if matched:
                if not remainder_text:
                    self._say(call, "I am already listening.", "system")
                    continue
                text = remainder_text
            if not text.strip():
                self._say(call, "I did not hear a task. Try again, or say goodbye.", "system")
                continue
            if is_end_phrase(text):
                self._say(call, FAREWELL, "system")
                call["end_reason"] = "user_hangup"
                break
            call["turns"] += 1
            exchange = self._handle_task(text)
            call["exchanges"].append(exchange)
            self._say(call, exchange["reply"], "reply")
            if call["turns"] >= self.max_turns:
                self._say(call, TURN_LIMIT_REPLY, "system")
                call["end_reason"] = "max_turns"
                break
        ended = float(self._clock())
        call["ended"] = ended
        call["ended_iso"] = _iso(ended)
        if not call["end_reason"]:
            call["end_reason"] = "script_end"
        return call

    def run(self, stop_event: Any = None) -> Dict[str, Any]:
        """Run the voice loop until the script ends, limits hit or stop is set."""
        if not bool(getattr(self.config, "voice_call", False)):
            raise VoiceOptInError(
                "voice mode is off; enable it with --enable-voice, set "
                "voice_call: true in config, or set OFFGRID_VOICE_CALL=1"
            )
        started = float(self._clock())
        self.spoken = []
        self._heard = 0
        self._ignored = 0
        calls: List[Dict[str, Any]] = []
        stop_reason = "script_end"
        backend_error = ""
        log_written = False
        log_error = ""
        try:
            while len(calls) < self.max_calls:
                if stop_event is not None and getattr(
                    stop_event, "is_set", lambda: False
                )():
                    stop_reason = "stop_requested"
                    break
                try:
                    item = self.backend.listen()
                except VoiceCallError as exc:
                    backend_error = _clean_text(exc, 500)
                    stop_reason = "backend_unavailable"
                    break
                if item is None:
                    stop_reason = "script_end"
                    break
                self._heard += 1
                matched, remainder = detect_wake_word(item.text, self.wake_word)
                if not matched:
                    self._ignored += 1
                    continue
                call = self._run_call(item, remainder, len(calls) + 1, stop_event)
                calls.append(call)
                entry = dict(call)
                entry["version"] = 1
                try:
                    self.log.record(entry)
                    log_written = True
                except OSError as exc:
                    log_error = _clean_text(exc, 500)
                if call["end_reason"] == "stop_requested":
                    stop_reason = "stop_requested"
                    break
                if len(calls) >= self.max_calls:
                    stop_reason = "max_calls"
                    break
        finally:
            try:
                self.backend.close()
            except Exception:
                pass
        ended = float(self._clock())
        exchanges = [
            exchange
            for call in calls
            for exchange in call.get("exchanges", [])
        ]
        backend_status: Dict[str, Any] = {}
        try:
            backend_status = dict(self.backend.status())
        except Exception:
            backend_status = {}
        return {
            "version": 1,
            "enabled": True,
            "wake_word": self.wake_word,
            "backend": self.backend.name,
            "backend_note": backend_status.get("note", ""),
            "simulated": self.backend.name == "simulated",
            "hardware_validated": False,
            "utterances_heard": self._heard,
            "wake_ignored": self._ignored,
            "calls": calls,
            "call_count": len(calls),
            "exchange_count": len(exchanges),
            "error_count": sum(1 for item in exchanges if item.get("error")),
            "stop_reason": stop_reason,
            "backend_error": backend_error,
            "log_path": str(self.log.path),
            "log_written": log_written,
            "log_error": log_error,
            "started": started,
            "started_iso": _iso(started),
            "ended": ended,
            "ended_iso": _iso(ended),
            "note": VOICE_CALL_NOTE,
            "hardware_note": HARDWARE_NOTE,
        }


def voice_call_status(
    config: Any,
    *,
    which: Optional[Callable[[str], Optional[str]]] = None,
) -> Dict[str, Any]:
    """Read-only voice call status. Never creates a log or directory."""
    raw_wake = getattr(config, "wake_word", "") or DEFAULT_WAKE_WORD
    wake_error = ""
    try:
        wake = normalise_wake_word(raw_wake)
    except VoiceCallError as exc:
        wake = DEFAULT_WAKE_WORD
        wake_error = str(exc)
    log = VoiceCallLog(config)
    return {
        "enabled": bool(getattr(config, "voice_call", False)),
        "wake_word": wake,
        "wake_word_error": wake_error,
        "backends": {
            "simulated": {
                "name": "simulated",
                "available": True,
                "hardware_validated": False,
                "note": SIMULATED_NOTE,
            },
            "local_microphone": local_audio_status(which=which),
        },
        "hardware_validated": False,
        "log_path": str(log.path),
        "recorded_calls": log.count(),
        "note": VOICE_CALL_NOTE,
        "hardware_note": HARDWARE_NOTE,
    }
