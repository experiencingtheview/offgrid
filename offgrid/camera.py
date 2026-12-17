"""Local camera motion capture for the local evidence ledger.

This module watches one local camera device through a locally installed
``ffmpeg``. It reads single grayscale frames from the device, compares each
frame with the previous one, and when enough pixels change it records a motion
incident in the local evidence ledger. It can attach a short local clip.

Honest limits:

- It needs a local camera device and an installed ``ffmpeg``. Nothing in this
  build detects whether a camera is connected; the check is read-only.
- Motion is only a frame-to-frame brightness change. This is **not**
  recognition: it does not identify people, animals, objects or threats.
- Everything stays local. There is no network code here and no streaming or
  upload. Alerts stay local: an evidence-ledger incident and a local notice.
  Paired devices can read ledger incidents only through the pairing service
  when the operator runs it.
- This code is tested with injected synthetic frames only. It has not been
  field-tested on real camera hardware in this build.
"""

from __future__ import annotations

import math
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

CAMERA_NOTE = (
    "Local camera motion capture needs a local camera device and an installed ffmpeg. "
    "It reads frames from the local device only and never streams or uploads them. "
    "Motion is a frame-to-frame brightness change, not recognition: it does not "
    "identify people, animals, objects or threats. It is not field-tested on real "
    "camera hardware in this build. Alerts stay local: the evidence ledger and a "
    "local notice; paired devices can read ledger incidents only through the "
    "pairing service when you run it."
)

MIN_DIMENSION = 16
MAX_DIMENSION = 4096
MAX_DEVICE = 200
MAX_OUTPUT = 4096
MIN_INTERVAL = 0.2
MAX_INTERVAL = 3600.0
MIN_SECONDS = 1.0
MAX_SECONDS = 86400.0
MIN_RECORD_SECONDS = 0.0
MAX_RECORD_SECONDS = 120.0
MAX_EVENTS_LIMIT = 1000
MAX_MIN_FRAMES = 10000
MAX_FAILURES_LIMIT = 1000
MAX_ERRORS = 50
MAX_ERROR_TEXT = 400

_DEFAULT_DEVICES = {
    "linux": "/dev/video0",
    "darwin": "0:none",
    "windows": "video=Integrated Camera",
}


class CameraError(Exception):
    """A camera check, command or capture step was refused or failed."""


# ---------------------------------------------------------------------------
# small validators
# ---------------------------------------------------------------------------
def _finite_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CameraError(f"{label} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise CameraError(f"{label} must be a finite number")
    return number


def _bounded_number(
    value: Any, label: str, low: float, high: float
) -> float:
    number = _finite_number(value, label)
    if number < low or number > high:
        raise CameraError(f"{label} must be between {low:g} and {high:g}")
    return number


def _whole_number(value: Any, label: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise CameraError(f"{label} must be a whole number between {low} and {high}")
    if value < low or value > high:
        raise CameraError(f"{label} must be a whole number between {low} and {high}")
    return value


def _validate_dimensions(width: Any, height: Any) -> Tuple[int, int]:
    return (
        _whole_number(width, "width", MIN_DIMENSION, MAX_DIMENSION),
        _whole_number(height, "height", MIN_DIMENSION, MAX_DIMENSION),
    )


def _validate_threshold(value: Any) -> float:
    number = _finite_number(value, "threshold")
    if number <= 0 or number > 1:
        raise CameraError(
            "threshold must be greater than 0 and at most 1 (a fraction of the frame)"
        )
    return number


def _validate_pixel_delta(value: Any) -> int:
    return _whole_number(value, "pixel_delta", 1, 255)


def _validate_min_frames(value: Any) -> int:
    return _whole_number(value, "min_frames", 1, MAX_MIN_FRAMES)


def _validate_cooldown(value: Any) -> float:
    return _bounded_number(value, "cooldown", 0.0, MAX_SECONDS)


def _validate_interval(value: Any) -> float:
    return _bounded_number(value, "interval", MIN_INTERVAL, MAX_INTERVAL)


def _validate_seconds(value: Any) -> float:
    return _bounded_number(value, "seconds", MIN_SECONDS, MAX_SECONDS)


def _validate_record_seconds(value: Any) -> float:
    return _bounded_number(
        value, "record_seconds", MIN_RECORD_SECONDS, MAX_RECORD_SECONDS
    )


def _validate_max_events(value: Any) -> int:
    return _whole_number(value, "max_events", 1, MAX_EVENTS_LIMIT)


def _validate_max_failures(value: Any) -> int:
    return _whole_number(value, "max_failures", 1, MAX_FAILURES_LIMIT)


def _normalise_platform(platform_name: Optional[str]) -> str:
    raw = str(platform_name or sys.platform or "").strip().lower()
    if raw.startswith("linux"):
        return "linux"
    if raw == "darwin" or raw.startswith("macos"):
        return "darwin"
    if raw.startswith("win"):
        return "windows"
    raise CameraError(
        f"camera capture is not supported on this platform ({raw or 'unknown'}); "
        "this build supports Linux, macOS and Windows with ffmpeg installed"
    )


def _has_control(text: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in text)


def _validate_device(device: Any) -> str:
    if device is None:
        return ""
    if not isinstance(device, str):
        raise CameraError("camera device must be text")
    text = device.strip()
    if not text:
        return ""
    if len(text) > MAX_DEVICE:
        raise CameraError(f"camera device name must be {MAX_DEVICE} characters or fewer")
    if _has_control(text):
        raise CameraError(
            "camera device name must not contain control characters, including NUL, CR or LF"
        )
    if text.startswith("-"):
        raise CameraError("camera device name must not start with '-'")
    return text


def _resolve_device(device: Any, platform: str) -> str:
    cleaned = _validate_device(device)
    if not cleaned:
        cleaned = _DEFAULT_DEVICES[platform]
    elif platform == "linux" and cleaned.isdigit():
        cleaned = f"/dev/video{cleaned}"
    elif platform == "darwin" and cleaned.isdigit():
        cleaned = f"{cleaned}:none"
    elif platform == "windows" and "=" not in cleaned:
        cleaned = f"video={cleaned}"
    if len(cleaned) > MAX_DEVICE:
        raise CameraError(f"camera device name must be {MAX_DEVICE} characters or fewer")
    if _has_control(cleaned) or cleaned.startswith("-"):
        raise CameraError("camera device name is not safe to pass to the capture tool")
    return cleaned


def _validated_tool(tool: Any) -> str:
    if not isinstance(tool, str) or not tool.strip():
        raise CameraError("the ffmpeg tool path is empty")
    text = tool.strip()
    if len(text) > MAX_OUTPUT or _has_control(text):
        raise CameraError("the ffmpeg tool path is not safe to run")
    return text


def _validate_output(output: Any) -> str:
    if not isinstance(output, str):
        raise CameraError("clip output path must be text")
    text = output.strip()
    if not text:
        raise CameraError("clip output path is empty")
    if len(text) > MAX_OUTPUT:
        raise CameraError(f"clip output path must be {MAX_OUTPUT} characters or fewer")
    if _has_control(text):
        raise CameraError("clip output path must not contain control characters")
    return text


def _format_seconds(value: float) -> str:
    text = f"{value:g}"
    if "e" in text or "E" in text:
        text = f"{value:.3f}".rstrip("0").rstrip(".")
    return text


# ---------------------------------------------------------------------------
# tool check and command builders
# ---------------------------------------------------------------------------
def tool_status(
    platform_name: Optional[str] = None,
    which: Optional[Callable[[str], Optional[str]]] = None,
) -> Dict[str, Any]:
    """Read-only check for ffmpeg and the default local camera device.

    This never opens a camera and never runs ffmpeg. A missing ffmpeg or an
    unsupported platform is reported plainly with a fix line.
    """
    raw = str(platform_name or sys.platform or "")
    try:
        platform = _normalise_platform(raw)
        supported = True
    except CameraError:
        platform = raw.strip().lower() or "unknown"
        supported = False
    finder = which or shutil.which
    try:
        found = finder("ffmpeg") or ""
    except Exception:  # noqa: BLE001 - a broken lookup is reported as not found
        found = ""
    tool = str(found)
    available = bool(tool)
    suggested = _DEFAULT_DEVICES.get(platform, "") if supported else ""
    if not supported:
        note = (
            f"Camera capture is not supported on platform {platform!r}; "
            "this build supports Linux, macOS and Windows."
        )
        fix = "Run OffGrid on Linux, macOS or Windows with ffmpeg and a local camera."
    elif not available:
        note = (
            "No ffmpeg was found on this computer. Camera capture needs it to "
            "read frames from a local camera."
        )
        fix = (
            "Install ffmpeg for this computer, connect a local camera, then run "
            "the camera check again. Nothing was captured and nothing was saved."
        )
    else:
        note = (
            "ffmpeg is available. Capture still needs a connected local camera; "
            "nothing is recorded until you start a camera watch."
        )
        fix = ""
    return {
        "platform": platform,
        "supported": supported,
        "tool": tool,
        "available": available,
        "suggested_device": suggested,
        "note": note,
        "fix": fix,
    }


def camera_available(
    platform_name: Optional[str] = None,
    which: Optional[Callable[[str], Optional[str]]] = None,
) -> bool:
    """True when the platform is supported and ffmpeg is installed."""
    return bool(check_camera(platform_name=platform_name, which=which)["ready"])


def check_camera(
    config: Any = None,
    platform_name: Optional[str] = None,
    which: Optional[Callable[[str], Optional[str]]] = None,
) -> Dict[str, Any]:
    """Return the read-only camera check with plain next steps."""
    status = tool_status(platform_name=platform_name, which=which)
    if not status["supported"]:
        steps = [
            "Run OffGrid camera capture on Linux, macOS or Windows.",
            "A local camera and ffmpeg are needed; nothing was captured or saved.",
        ]
    elif not status["available"]:
        steps = [
            "Install ffmpeg for this computer (a local video tool).",
            "Connect a local camera, then run `offgrid home camera check` again.",
            "Nothing was captured and nothing was saved.",
        ]
    else:
        steps = [
            f"Default local camera device: {status['suggested_device']} "
            "(change it with --device if needed).",
            "Run `offgrid home camera watch --seconds 60` for a bounded local check.",
            "Motion is only a frame-change signal: no person, animal or object recognition.",
        ]
    status = dict(status)
    status["ready"] = bool(status["supported"] and status["available"])
    status["next_steps"] = steps
    status["privacy_note"] = CAMERA_NOTE
    return status


def _input_arguments(
    platform: str, device: str, width: int, height: int
) -> List[str]:
    size = f"{width}x{height}"
    if platform == "linux":
        return ["-f", "v4l2", "-video_size", size, "-i", device]
    if platform == "darwin":
        return ["-f", "avfoundation", "-video_size", size, "-i", device]
    return ["-f", "dshow", "-video_size", size, "-i", device]


def snapshot_command(
    tool: str,
    device: str,
    width: int,
    height: int,
    platform_name: Optional[str] = None,
) -> List[str]:
    """Build an argv list that writes one raw grayscale frame to stdout."""
    platform = _normalise_platform(platform_name)
    tool_path = _validated_tool(tool)
    parsed_width, parsed_height = _validate_dimensions(width, height)
    resolved = _resolve_device(device, platform)
    argv = [tool_path, "-hide_banner", "-loglevel", "error", "-nostdin"]
    argv += _input_arguments(platform, resolved, parsed_width, parsed_height)
    argv += ["-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    return argv


def record_command(
    tool: str,
    device: str,
    width: int,
    height: int,
    seconds: Any,
    output: Any,
    platform_name: Optional[str] = None,
) -> List[str]:
    """Build an argv list that records one short local clip to *output*."""
    platform = _normalise_platform(platform_name)
    tool_path = _validated_tool(tool)
    parsed_width, parsed_height = _validate_dimensions(width, height)
    resolved = _resolve_device(device, platform)
    duration = _bounded_number(seconds, "record seconds", 0.1, 3600.0)
    target = _validate_output(output)
    argv = [tool_path, "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
    argv += _input_arguments(platform, resolved, parsed_width, parsed_height)
    argv += ["-t", _format_seconds(duration), "-an", target]
    return argv


# ---------------------------------------------------------------------------
# motion detection
# ---------------------------------------------------------------------------
def _frame_bytes(value: Any, label: str) -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, (bytearray, memoryview)):
        return bytes(value)
    raise CameraError(f"{label} must be bytes")


def frame_difference(
    previous: bytes, current: bytes, pixel_delta: int = 18
) -> float:
    """Fraction of pixels whose absolute gray difference reaches *pixel_delta*."""
    delta = _validate_pixel_delta(pixel_delta)
    before = _frame_bytes(previous, "previous frame")
    after = _frame_bytes(current, "current frame")
    if not before or not after:
        raise CameraError("frames must not be empty")
    if len(before) != len(after):
        raise CameraError(
            f"frames must have the same size ({len(before)} and {len(after)} bytes)"
        )
    changed = sum(
        1 for left, right in zip(before, after) if abs(left - right) >= delta
    )
    return changed / len(before)


class MotionDetector:
    """Trigger after consecutive frames with enough changed grayscale pixels."""

    def __init__(
        self,
        width: int,
        height: int,
        threshold: float = 0.02,
        pixel_delta: int = 18,
        min_frames: int = 2,
        cooldown: float = 10.0,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.width, self.height = _validate_dimensions(width, height)
        self.threshold = _validate_threshold(threshold)
        self.pixel_delta = _validate_pixel_delta(pixel_delta)
        self.min_frames = _validate_min_frames(min_frames)
        self.cooldown = _validate_cooldown(cooldown)
        self._clock = clock or time.time
        self._size = self.width * self.height
        self._previous: Optional[bytes] = None
        self._run = 0
        self._last_trigger: Optional[float] = None
        self.frames = 0
        self.triggers = 0

    def reset(self) -> None:
        """Forget the previous frame, counts and cooldown."""
        self._previous = None
        self._run = 0
        self._last_trigger = None
        self.frames = 0
        self.triggers = 0

    def state(self) -> Dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "threshold": self.threshold,
            "pixel_delta": self.pixel_delta,
            "min_frames": self.min_frames,
            "cooldown": self.cooldown,
            "frames": self.frames,
            "triggers": self.triggers,
            "consecutive": self._run,
            "last_trigger": self._last_trigger,
        }

    def update(self, frame: bytes, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """Feed one grayscale frame. Return an event dict when motion triggers."""
        raw = _frame_bytes(frame, "camera frame")
        if len(raw) != self._size:
            raise CameraError(
                f"camera frame has {len(raw)} byte(s); expected "
                f"{self.width}x{self.height}={self._size} bytes of grayscale"
            )
        self.frames += 1
        if self._previous is None:
            self._previous = raw
            return None
        changed = frame_difference(self._previous, raw, self.pixel_delta)
        self._previous = raw
        if changed >= self.threshold:
            self._run += 1
        else:
            self._run = 0
        if self._run < self.min_frames:
            return None
        moment = self._clock() if now is None else _finite_number(now, "motion clock")
        moment = _finite_number(moment, "motion clock")
        if self._last_trigger is not None and moment - self._last_trigger < self.cooldown:
            self._run = 0
            return None
        self._last_trigger = moment
        self._run = 0
        self.triggers += 1
        return {
            "changed": True,
            "changed_fraction": changed,
            "threshold": self.threshold,
            "frames": self.frames,
            "at": moment,
        }


# ---------------------------------------------------------------------------
# capture helpers
# ---------------------------------------------------------------------------
def _default_runner(argv: List[str], timeout: float) -> Any:
    return subprocess.run(
        list(argv),
        shell=False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )


def _as_bytes(value: Any) -> bytes:
    if value is None:
        return b""
    if isinstance(value, bytes):
        return value
    if isinstance(value, (bytearray, memoryview)):
        return bytes(value)
    if isinstance(value, str):
        return value.encode("utf-8", errors="replace")
    raise CameraError("capture runner returned invalid output bytes")


def run_capture(
    argv: Sequence[str],
    timeout: float,
    runner: Optional[Callable[[List[str], float], Any]] = None,
) -> Tuple[int, bytes, bytes]:
    """Run one capture command without a shell and return (code, stdout, stderr)."""
    args = list(argv)
    if not args:
        raise CameraError("capture command is empty")
    clean_args: List[str] = []
    for item in args:
        if not isinstance(item, str) or not item:
            raise CameraError("capture command arguments must be non-empty text")
        if _has_control(item):
            raise CameraError("capture command contains an unsafe control character")
        clean_args.append(item)
    wait = _bounded_number(timeout, "capture timeout", 0.1, 3600.0)
    raw = (runner or _default_runner)(clean_args, wait)
    if isinstance(raw, (tuple, list)) and len(raw) == 3:
        returncode, stdout, stderr = raw
    else:
        returncode = getattr(raw, "returncode", None)
        stdout = getattr(raw, "stdout", b"")
        stderr = getattr(raw, "stderr", b"")
    if isinstance(returncode, bool) or not isinstance(returncode, int):
        raise CameraError("capture runner did not return an exit code")
    return int(returncode), _as_bytes(stdout), _as_bytes(stderr)


def _clean_text(value: Any, limit: int = MAX_ERROR_TEXT) -> str:
    if isinstance(value, bytes):
        text = value.decode("utf-8", errors="replace")
    else:
        text = str(value or "")
    text = "".join(" " if ord(ch) < 32 or ord(ch) == 127 else ch for ch in text)
    return " ".join(text.split())[:limit]


def _exception_text(exc: BaseException) -> str:
    detail = _clean_text(str(exc))
    name = type(exc).__name__
    return f"{name}: {detail}" if detail else name


def _add_error(errors: List[str], message: str) -> None:
    text = _clean_text(message)
    if not text:
        return
    errors.append(text)
    if len(errors) > MAX_ERRORS:
        del errors[:-MAX_ERRORS]


def _workspace_root(config: Any, workspace: Any) -> Path:
    if workspace is not None:
        return Path(str(getattr(workspace, "root", workspace)))
    raw = getattr(config, "workspace", "") if config is not None else ""
    return Path(str(raw or "."))


def _clock_now(clock_fn: Callable[[], float]) -> float:
    try:
        return _finite_number(clock_fn(), "clock")
    except CameraError:
        raise
    except Exception as exc:  # noqa: BLE001 - surface a plain error
        raise CameraError(f"the clock failed: {_exception_text(exc)}") from None


def _sleep_interruptible(
    sleep_fn: Callable[[float], None], seconds: float, stop_event: Any
) -> None:
    if stop_event is None:
        sleep_fn(seconds)
        return
    remaining = float(seconds)
    while remaining > 0:
        if stop_event.is_set():
            return
        chunk = min(0.25, remaining)
        sleep_fn(chunk)
        remaining -= chunk


# ---------------------------------------------------------------------------
# the bounded watcher
# ---------------------------------------------------------------------------
def watch_camera(
    config: Any,
    workspace: Any = None,
    *,
    device: str = "",
    width: int = 640,
    height: int = 480,
    interval: float = 1.0,
    seconds: float = 300.0,
    max_events: int = 20,
    threshold: float = 0.02,
    pixel_delta: int = 18,
    min_frames: int = 2,
    cooldown: float = 10.0,
    record_seconds: float = 5.0,
    evidence_dir: Any = None,
    ledger: Any = None,
    notice: bool = True,
    stop_event: Any = None,
    platform_name: Optional[str] = None,
    which: Optional[Callable[[str], Optional[str]]] = None,
    runner: Optional[Callable[[List[str], float], Any]] = None,
    clock: Optional[Callable[[], float]] = None,
    sleep: Optional[Callable[[float], None]] = None,
    max_failures: int = 5,
) -> Dict[str, Any]:
    """Watch a local camera for frame-change motion and record local incidents.

    The loop is bounded by *seconds*, *max_events* and *max_failures*. It does
    not use the network, does not run a shell, and only records an incident
    when motion is found. No ledger or notice file is created if nothing is
    recorded. A supplied *ledger* is used as-is and is not closed here.
    """
    width, height = _validate_dimensions(width, height)
    interval_value = _validate_interval(interval)
    seconds_value = _validate_seconds(seconds)
    max_events_value = _validate_max_events(max_events)
    record_value = _validate_record_seconds(record_seconds)
    max_failures_value = _validate_max_failures(max_failures)
    detector = MotionDetector(
        width,
        height,
        threshold=threshold,
        pixel_delta=pixel_delta,
        min_frames=min_frames,
        cooldown=cooldown,
        clock=clock,
    )
    platform = _normalise_platform(platform_name)
    finder = which or shutil.which
    try:
        found = finder("ffmpeg") or ""
    except Exception as exc:  # noqa: BLE001 - a broken lookup is a plain error
        raise CameraError(f"could not check for ffmpeg: {_exception_text(exc)}") from None
    tool = str(found)
    if not tool:
        raise CameraError(
            "ffmpeg was not found on this computer. Install ffmpeg (a local video "
            "tool), connect a local camera, then try again. No frames were captured "
            "and nothing was saved."
        )
    tool = _validated_tool(tool)
    resolved_device = _resolve_device(device, platform)
    snapshot_argv = snapshot_command(
        tool, resolved_device, width, height, platform_name=platform
    )

    clock_fn = clock or time.time
    sleep_fn = sleep or time.sleep
    root = _workspace_root(config, workspace)
    started = _clock_now(clock_fn)
    max_frames = int(seconds_value / interval_value) + 1

    errors: List[str] = []
    incidents: List[Dict[str, Any]] = []
    frames = 0
    events = 0
    notices = 0
    failures = 0
    consecutive_failures = 0
    stopped_reason = "time_limit"
    owned_ledger: Any = None
    ledger_created = False
    temp_dir: Optional[Path] = None

    def get_ledger() -> Any:
        nonlocal owned_ledger, ledger_created
        if ledger is not None:
            return ledger
        if owned_ledger is not None:
            return owned_ledger
        from .evidence import EvidenceLedger, ledger_db_path

        if evidence_dir is not None:
            raw_dir = getattr(evidence_dir, "root", evidence_dir)
            directory = Path(str(raw_dir)).expanduser()
        else:
            raw_dir = (
                getattr(config, "evidence_dir", ".offgrid/evidence")
                if config is not None
                else ".offgrid/evidence"
            )
            directory = root / str(raw_dir or ".offgrid/evidence")
        existed = ledger_db_path(directory).is_file()
        owned_ledger = EvidenceLedger(directory)
        ledger_created = not existed
        return owned_ledger

    def clip_path_for(index: int) -> Path:
        nonlocal temp_dir
        if temp_dir is None:
            temp_dir = Path(tempfile.mkdtemp(prefix="offgrid-camera-"))
            if os.name == "posix":
                try:
                    os.chmod(temp_dir, 0o700)
                except OSError:
                    pass
        return temp_dir / f"motion-{index}-{secrets.token_hex(4)}.mp4"

    try:
        while True:
            if stop_event is not None and stop_event.is_set():
                stopped_reason = "stop_requested"
                break
            if events >= max_events_value:
                stopped_reason = "max_events"
                break
            if frames >= max_frames or (_clock_now(clock_fn) - started) >= seconds_value:
                stopped_reason = "time_limit"
                break

            timeout = max(5.0, interval_value + 5.0)
            failure = ""
            frame = b""
            try:
                code, out, err = run_capture(snapshot_argv, timeout, runner=runner)
            except Exception as exc:  # noqa: BLE001 - report and retry up to the limit
                failure = "camera capture failed: " + _exception_text(exc)
            else:
                if code != 0:
                    detail = _clean_text(err)
                    failure = f"camera capture failed (ffmpeg exit {code})"
                    if detail:
                        failure += f": {detail}"
                elif len(out) != width * height:
                    failure = (
                        f"camera capture returned {len(out)} byte(s); expected "
                        f"{width * height} bytes of {width}x{height} grayscale"
                    )
                else:
                    frame = out

            if failure:
                failures += 1
                consecutive_failures += 1
                _add_error(errors, failure)
                if consecutive_failures >= max_failures_value:
                    _add_error(
                        errors,
                        f"stopped after {consecutive_failures} consecutive capture failures",
                    )
                    stopped_reason = "capture_failures"
                    break
                _sleep_interruptible(sleep_fn, interval_value, stop_event)
                continue

            consecutive_failures = 0
            frames += 1
            event = detector.update(frame)
            if event is None:
                _sleep_interruptible(sleep_fn, interval_value, stop_event)
                continue

            at = float(event["at"])
            changed_fraction = float(event["changed_fraction"])
            clip_path: Optional[Path] = None
            clip_ok = False
            if record_value > 0:
                candidate = clip_path_for(events + 1)
                argv = record_command(
                    tool,
                    resolved_device,
                    width,
                    height,
                    record_value,
                    str(candidate),
                    platform_name=platform,
                )
                problem = ""
                try:
                    code, _out, err = run_capture(
                        argv, record_value + 15.0, runner=runner
                    )
                except Exception as exc:  # noqa: BLE001 - incident still recorded
                    problem = "motion clip was not recorded: " + _exception_text(exc)
                else:
                    if code != 0:
                        detail = _clean_text(err)
                        problem = f"motion clip was not recorded (ffmpeg exit {code})"
                        if detail:
                            problem += f": {detail}"
                    elif (
                        candidate.is_symlink()
                        or not candidate.is_file()
                        or candidate.stat().st_size <= 0
                    ):
                        problem = (
                            "motion clip was not recorded: ffmpeg produced no clip file"
                        )
                    else:
                        clip_path = candidate
                        clip_ok = True
                if problem:
                    _add_error(
                        errors, problem + "; the incident is still recorded without a clip"
                    )

            events += 1
            text = "Camera motion detected (frame change only; no recognition)."
            if record_value > 0 and not clip_ok:
                text += " Clip recording failed; no clip was attached."
            metadata = {
                "device": resolved_device,
                "width": width,
                "height": height,
                "changed_fraction": round(changed_fraction, 6),
                "threshold": detector.threshold,
                "pixel_delta": detector.pixel_delta,
                "recorded_seconds": float(record_value) if clip_ok else 0.0,
                "recognition": "none",
                "automatic": True,
                "note": CAMERA_NOTE,
            }

            incident_id: Optional[Any] = None
            ledger_open_failed = False
            try:
                active = get_ledger()
            except Exception as exc:  # noqa: BLE001 - stop with a clear reason
                _add_error(
                    errors,
                    "could not open the evidence ledger: " + _exception_text(exc),
                )
                ledger_open_failed = True
            else:
                try:
                    incident = active.record_incident(
                        "camera",
                        "motion",
                        severity="warning",
                        text=text,
                        timestamp=at if at > 0 else None,
                        share_opt_in=False,
                        media=[clip_path] if (clip_ok and clip_path is not None) else None,
                        metadata=metadata,
                    )
                    incident_id = incident.get("id")
                except Exception as exc:  # noqa: BLE001 - report and continue bounded
                    _add_error(
                        errors,
                        "could not record camera incident: " + _exception_text(exc),
                    )
            finally:
                if clip_path is not None:
                    try:
                        clip_path.unlink()
                    except OSError:
                        pass

            if ledger_open_failed:
                stopped_reason = "ledger_error"
                break

            if incident_id is not None:
                incidents.append(
                    {
                        "id": incident_id,
                        "at": at,
                        "changed_fraction": round(changed_fraction, 6),
                        "clip": clip_ok,
                    }
                )
                if notice:
                    try:
                        from .notices import NoticeBoard, notices_path

                        board = NoticeBoard(notices_path(root, config))
                        _notice, created = board.add(
                            kind="camera",
                            key=f"camera:motion:{incident_id}",
                            title="Camera motion recorded",
                            detail=(
                                f"Incident #{incident_id} in the local evidence ledger. "
                                "Motion is a frame change, not recognition. Review it locally."
                            ),
                            source="camera",
                            dedupe_seconds=0,
                        )
                        if created:
                            notices += 1
                    except Exception as exc:  # noqa: BLE001 - notices never stop capture
                        _add_error(
                            errors,
                            "could not add a local camera notice: " + _exception_text(exc),
                        )

            if events >= max_events_value:
                stopped_reason = "max_events"
                break
            if stop_event is not None and stop_event.is_set():
                stopped_reason = "stop_requested"
                break
            _sleep_interruptible(sleep_fn, interval_value, stop_event)
    finally:
        if owned_ledger is not None:
            try:
                owned_ledger.close()
            except Exception:  # noqa: BLE001 - cleanup must not hide the result
                pass
        if temp_dir is not None:
            shutil.rmtree(str(temp_dir), ignore_errors=True)

    return {
        "tool": tool,
        "device": resolved_device,
        "platform": platform,
        "frames": frames,
        "events": events,
        "incidents": incidents,
        "notices": notices,
        "failures": failures,
        "stopped_reason": stopped_reason,
        "errors": list(errors),
        "note": CAMERA_NOTE,
        "ledger_created": bool(ledger_created),
    }
