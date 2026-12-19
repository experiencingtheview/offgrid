"""First-run system limits and preferences for the OffGrid command center.

A laptop has real limits: free disk, RAM, CPU threads and graphics memory.  The
command center asks for safe working limits on first start and keeps them in a
private profile next to the rest of the user's OffGrid state.  Model fitting,
learning preferences and later settings all read the same profile, so nothing
starts a model or downloads a file beyond the limits the person chose.

Everything here is local and stdlib-only.  Detection reuses the read-only
hardware observation helpers and never touches the network.
"""

from __future__ import annotations

import copy
import functools
import json
import math
import os
import platform
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import hardware
from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file, write_private_text

STATE_DIRECTORY = Path(".offgrid") / "command-center"
STATE_FILENAME = "profile.json"
PROFILE_VERSION = 1

GOAL_CHOICES: Tuple[str, ...] = (
    "coding",
    "survival",
    "scavenging",
    "mechanical",
    "electrical",
    "agriculture",
    "homesteading",
    "security",
    "other",
)
ORDER_CHOICES: Tuple[str, ...] = ("recommended", "user")
EXPERIENCE_CHOICES: Tuple[str, ...] = ("beginner", "intermediate", "advanced")
STYLE_CHOICES: Tuple[str, ...] = ("mixed", "story", "hands_on", "puzzle", "code")

LIMIT_KEYS: Tuple[str, ...] = (
    "ram_limit_gb",
    "disk_limit_gb",
    "cpu_threads",
    "vram_limit_gb",
    "allow_gpu",
    "model_gb_max",
    "on_demand_model",
)
PREFERENCE_KEYS: Tuple[str, ...] = (
    "goals",
    "topics",
    "order",
    "experience",
    "session_minutes",
    "style",
    "custom_topics",
    "local_context",
)
ALL_ANSWER_KEYS = frozenset(LIMIT_KEYS + PREFERENCE_KEYS)


class SystemProfileError(ValueError):
    """A profile or answer is invalid, with a reason a person can act on."""


def _now(clock: Any = None) -> float:
    try:
        return float((clock or time.time)())
    except Exception:
        return time.time()


def _finite(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise SystemProfileError(f"{field} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise SystemProfileError(f"{field} must be a number") from None
    if not math.isfinite(number):
        raise SystemProfileError(f"{field} must be a finite number")
    return number


def _positive(value: Any, field: str) -> float:
    number = _finite(value, field)
    if number <= 0:
        raise SystemProfileError(f"{field} must be greater than 0")
    return number


def _round2(value: float) -> float:
    return round(float(value), 2)


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(number) or number < 0:
        return default
    return number


def _safe_int(value: Any, default: int = 1) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(1, number)


def _bool(value: Any, field: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off"):
            return False
    raise SystemProfileError(f"{field} must be true or false")


def _existing_workspace(workspace: Path) -> Path:
    candidate = Path(workspace).expanduser()
    try:
        if candidate.is_file():
            candidate = candidate.parent
        candidate = candidate.resolve()
    except OSError:
        pass
    while not candidate.exists() and candidate != candidate.parent:
        candidate = candidate.parent
    return candidate


def detect_system(workspace: Path) -> Dict[str, Any]:
    """Measure this laptop without network access or state changes."""

    requested = Path(workspace).expanduser()
    existing = _existing_workspace(requested)
    measured: Dict[str, Any] = {}
    try:
        raw = hardware.observe(str(existing))
        if isinstance(raw, dict):
            measured = dict(raw)
    except Exception:
        measured = {}

    system = str(measured.get("os") or platform.system() or "Unknown")
    machine = str(measured.get("machine") or platform.machine() or "unknown")
    cpu_count = _safe_int(measured.get("cpu_count") or os.cpu_count() or 1)
    cpu_model = str(measured.get("cpu_model") or platform.processor() or "").strip()
    ram_gb = _safe_float(measured.get("ram_gb"), 0.0)
    disk_free_gb = _safe_float(measured.get("disk_free_gb"), 0.0)
    disk_total_gb = 0.0
    try:
        usage = shutil.disk_usage(existing)
        disk_total_gb = round(usage.total / (1024 ** 3), 2)
        disk_free_gb = round(usage.free / (1024 ** 3), 2)
    except OSError:
        pass
    vram_gb = _safe_float(measured.get("vram_gb"), 0.0)
    accelerators = measured.get("accelerators")
    gpus: List[str] = []
    if isinstance(accelerators, (list, tuple)):
        gpus = [str(item).strip() for item in accelerators if str(item).strip()]
    elif isinstance(accelerators, str) and accelerators.strip():
        gpus = [accelerators.strip()]

    return {
        "os": system,
        "arch": machine,
        "cpu_count": cpu_count,
        "cpu_model": cpu_model,
        "ram_gb": _round2(ram_gb),
        "disk_free_gb": _round2(disk_free_gb),
        "disk_total_gb": _round2(disk_total_gb),
        "gpus": gpus,
        "vram_gb": _round2(vram_gb),
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
        "workspace": str(requested),
        "android": bool(measured.get("android") or False),
    }


def _default_limits(measured: Mapping[str, Any]) -> Dict[str, Any]:
    """Conservative defaults that always fit inside the measured machine."""

    cpu_count = _safe_int(measured.get("cpu_count"), 1)
    ram = _safe_float(measured.get("ram_gb"), 0.0)
    free = _safe_float(measured.get("disk_free_gb"), 0.0)
    vram = _safe_float(measured.get("vram_gb"), 0.0)
    gpus = [str(item) for item in (measured.get("gpus") or [])]

    if ram > 0:
        ram_limit = max(0.1, _round2(ram * 0.5))
        if ram_limit > ram:
            ram_limit = _round2(ram)
    else:
        ram_limit = 0.5

    if free > 0:
        disk_limit = _round2(min(max(0.1, free * 0.25), 50.0))
        if disk_limit > free:
            disk_limit = _round2(free)
        if disk_limit <= 0:
            disk_limit = _round2(max(free, 0.01))
    else:
        disk_limit = 0.5

    threads = max(1, cpu_count // 2)
    if threads > cpu_count:
        threads = cpu_count
    vram_limit = _round2(max(0.0, vram * 0.8)) if vram > 0 else 0.0
    allow_gpu = bool(gpus) and (
        vram > 0 or any("apple" in item.lower() for item in gpus)
    )
    model_max = min(ram_limit * 0.5, disk_limit * 0.5, 20.0)
    model_max = _round2(max(min(0.1, disk_limit), model_max))
    if model_max > disk_limit:
        model_max = _round2(disk_limit)
    return {
        "ram_limit_gb": _round2(ram_limit),
        "disk_limit_gb": _round2(disk_limit),
        "cpu_threads": int(threads),
        "vram_limit_gb": _round2(vram_limit),
        "allow_gpu": bool(allow_gpu),
        "model_gb_max": _round2(model_max),
        "on_demand_model": True,
    }


def _default_preferences() -> Dict[str, Any]:
    return {
        "goals": [],
        "topics": [],
        "order": "recommended",
        "experience": "beginner",
        "session_minutes": 20,
        "style": "mixed",
        "custom_topics": [],
        "local_context": "",
    }


def _question(
    ident: str,
    label: str,
    help_text: str,
    kind: str,
    default: Any,
    **extra: Any,
) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "id": ident,
        "label": label,
        "help": help_text,
        "kind": kind,
        "default": default,
    }
    item.update(extra)
    return item


def onboarding_questions(measured: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Return the first-run questions, including measured upper limits."""

    data = dict(measured or {})
    defaults = _default_limits(data)
    freedom = _safe_float(data.get("disk_free_gb"), 0.0)
    ram = _safe_float(data.get("ram_gb"), 0.0)
    vram = _safe_float(data.get("vram_gb"), 0.0)
    cpu_count = _safe_int(data.get("cpu_count"), 1)

    def upper(value: float) -> Optional[float]:
        return round(value, 2) if value > 0 else None

    return [
        _question(
            "disk_limit_gb",
            "Disk space limit (GB)",
            "Most disk space OffGrid may use for models and data.",
            "number",
            defaults["disk_limit_gb"],
            min=0.1,
            max=upper(freedom),
            measured=freedom,
            unit="GB",
        ),
        _question(
            "ram_limit_gb",
            "Memory limit (GB)",
            "Most RAM the command center may plan to use.",
            "number",
            defaults["ram_limit_gb"],
            min=0.1,
            max=upper(ram),
            measured=ram,
            unit="GB",
        ),
        _question(
            "cpu_threads",
            "CPU threads",
            "How many CPU threads local work may use.",
            "number",
            defaults["cpu_threads"],
            min=1,
            max=cpu_count,
            measured=cpu_count,
        ),
        _question(
            "vram_limit_gb",
            "Graphics memory limit (GB)",
            "Most graphics memory local work may plan to use. Use 0 for CPU only.",
            "number",
            defaults["vram_limit_gb"],
            min=0.0,
            max=upper(vram) if vram > 0 else 0.0,
            measured=vram,
            unit="GB",
        ),
        _question(
            "allow_gpu",
            "Use the graphics chip when it helps",
            "Off if this computer has no usable graphics accelerator or you want CPU only.",
            "bool",
            defaults["allow_gpu"],
            measured=bool(data.get("gpus")),
        ),
        _question(
            "model_gb_max",
            "Largest model file (GB)",
            "OffGrid will refuse a model larger than this. It must fit the disk and memory limits.",
            "number",
            defaults["model_gb_max"],
            min=0.1,
            max=round(defaults["disk_limit_gb"], 2),
            measured=defaults["disk_limit_gb"],
            unit="GB",
        ),
        _question(
            "on_demand_model",
            "Load the model only when needed",
            "Keep on so first start and simple screens do not load or start a model.",
            "bool",
            defaults["on_demand_model"],
        ),
        _question(
            "goals",
            "What do you want to learn or build first?",
            "Pick any goals. You can add more later; no topic is locked.",
            "multi",
            [],
            choices=list(GOAL_CHOICES),
        ),
        _question(
            "topics",
            "Topics you want most",
            "Any topics, in your words, separated by commas or new lines. Unlimited.",
            "text",
            [],
        ),
        _question(
            "order",
            "How should the learning plan be ordered?",
            "Recommended uses your goals and progress. User order follows your chosen order first.",
            "choice",
            "recommended",
            choices=list(ORDER_CHOICES),
        ),
        _question(
            "experience",
            "Experience level",
            "This changes how much a lesson explains before asking you to try.",
            "choice",
            "beginner",
            choices=list(EXPERIENCE_CHOICES),
        ),
        _question(
            "session_minutes",
            "Minutes per learning session",
            "Lessons are broken into short interactive steps around this length.",
            "number",
            20,
            min=5,
            max=180,
            unit="minutes",
        ),
        _question(
            "style",
            "Preferred lesson style",
            "The AI lesson writer adapts to this style, while keeping hands-on practice.",
            "choice",
            "mixed",
            choices=list(STYLE_CHOICES),
        ),
        _question(
            "custom_topics",
            "Any other topics",
            "Add any topic at all, even one not listed. Unlimited.",
            "text",
            [],
        ),
        _question(
            "local_context",
            "Your local situation (optional)",
            "Example: rural cabin, small apartment, farm, workshop, school. Used only on this device.",
            "text",
            "",
            max=2000,
        ),
    ]


def _clean_text(value: Any, field: str, limit: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    cleaned = "".join(
        " " if ord(char) < 32 and char not in ("\n", "\t", "\r") else char
        for char in value
    )
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(cleaned) > limit:
        raise SystemProfileError(f"{field} is longer than {limit} characters")
    return cleaned


def _clean_list(value: Any, field: str) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        pieces = value.replace("\r", "\n").replace(",", "\n").split("\n")
    elif isinstance(value, (list, tuple, set)):
        pieces = []
        for item in value:
            if isinstance(item, str):
                pieces.extend(item.replace(",", "\n").split("\n"))
            elif item is not None:
                pieces.append(str(item))
    else:
        raise SystemProfileError(f"{field} must be a list or text")
    seen = set()
    out: List[str] = []
    for piece in pieces:
        cleaned = _clean_text(piece, field, 120)
        cleaned = " ".join(cleaned.split())
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
        if len(out) > 200:
            raise SystemProfileError(f"{field} has too many items (maximum 200)")
    return out


def _normalize_answers(answers: Any) -> Dict[str, Any]:
    if not isinstance(answers, Mapping):
        raise SystemProfileError("answers must be an object of settings")
    flat: Dict[str, Any] = {}
    nested_seen: set = set()
    for key, value in answers.items():
        if key in ("limits", "preferences"):
            if not isinstance(value, Mapping):
                raise SystemProfileError(f"{key} must be an object")
            nested_seen.add(key)
            for inner_key, inner_value in value.items():
                if inner_key == "order_mode":
                    inner_key = "order"
                if inner_key not in ALL_ANSWER_KEYS:
                    raise SystemProfileError(f"unknown setting: {inner_key}")
                flat[inner_key] = inner_value
            continue
        if key == "order_mode":
            key = "order"
        if key not in ALL_ANSWER_KEYS:
            raise SystemProfileError(f"unknown setting: {key}")
        flat[key] = value
    return flat


def _validate_answers(
    flat: Mapping[str, Any],
    measured: Mapping[str, Any],
    current_limits: Mapping[str, Any],
    current_preferences: Mapping[str, Any],
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    limits = dict(current_limits)
    preferences = copy.deepcopy(dict(current_preferences))

    ram = _safe_float(measured.get("ram_gb"), 0.0)
    free = _safe_float(measured.get("disk_free_gb"), 0.0)
    vram = _safe_float(measured.get("vram_gb"), 0.0)
    cpu_count = _safe_int(measured.get("cpu_count"), 1)

    if "ram_limit_gb" in flat:
        value = _positive(flat["ram_limit_gb"], "ram_limit_gb")
        if ram > 0 and value > ram + 1e-9:
            raise SystemProfileError(
                f"ram_limit_gb cannot exceed measured RAM ({_round2(ram):g} GB)"
            )
        limits["ram_limit_gb"] = _round2(value)
    if "disk_limit_gb" in flat:
        value = _positive(flat["disk_limit_gb"], "disk_limit_gb")
        if free > 0 and value > free + 1e-9:
            raise SystemProfileError(
                f"disk_limit_gb cannot exceed free disk space ({_round2(free):g} GB)"
            )
        limits["disk_limit_gb"] = _round2(value)
    if "cpu_threads" in flat:
        value = _positive(flat["cpu_threads"], "cpu_threads")
        if abs(value - round(value)) > 1e-9:
            raise SystemProfileError("cpu_threads must be a whole number")
        threads = int(round(value))
        if threads < 1:
            raise SystemProfileError("cpu_threads must be at least 1")
        if threads > cpu_count:
            raise SystemProfileError(
                f"cpu_threads cannot exceed this computer's {cpu_count} thread(s)"
            )
        limits["cpu_threads"] = threads
    if "vram_limit_gb" in flat:
        value = _finite(flat["vram_limit_gb"], "vram_limit_gb")
        if value < 0:
            raise SystemProfileError("vram_limit_gb cannot be negative")
        if vram > 0 and value > vram + 1e-9:
            raise SystemProfileError(
                f"vram_limit_gb cannot exceed measured graphics memory ({_round2(vram):g} GB)"
            )
        if vram <= 0 and value > 0:
            raise SystemProfileError(
                "vram_limit_gb must be 0 because no graphics memory was detected"
            )
        limits["vram_limit_gb"] = _round2(value)
    if "allow_gpu" in flat:
        enabled = _bool(flat["allow_gpu"], "allow_gpu")
        if enabled and not (measured.get("gpus") or vram > 0):
            raise SystemProfileError(
                "allow_gpu cannot be on because no graphics accelerator was detected"
            )
        limits["allow_gpu"] = enabled
    if "model_gb_max" in flat:
        value = _positive(flat["model_gb_max"], "model_gb_max")
        disk_limit = limits.get("disk_limit_gb")
        if isinstance(disk_limit, (int, float)) and value > float(disk_limit) + 1e-9:
            raise SystemProfileError(
                "model_gb_max cannot exceed the disk space limit"
            )
        limits["model_gb_max"] = _round2(value)
    if "on_demand_model" in flat:
        limits["on_demand_model"] = _bool(flat["on_demand_model"], "on_demand_model")

    if "goals" in flat:
        goals = _clean_list(flat["goals"], "goals")
        invalid = [goal for goal in goals if goal.lower() not in GOAL_CHOICES]
        if invalid:
            raise SystemProfileError(
                "goals must use these choices: " + ", ".join(GOAL_CHOICES)
            )
        preferences["goals"] = [goal.lower() for goal in goals]
    if "topics" in flat:
        preferences["topics"] = _clean_list(flat["topics"], "topics")
    if "custom_topics" in flat:
        preferences["custom_topics"] = _clean_list(
            flat["custom_topics"], "custom_topics"
        )
    if "order" in flat or "order_mode" in flat:
        value = str(flat.get("order", flat.get("order_mode")) or "").strip().lower()
        if value not in ORDER_CHOICES:
            raise SystemProfileError(
                "order must be one of: " + ", ".join(ORDER_CHOICES)
            )
        preferences["order"] = value
    if "experience" in flat:
        value = str(flat["experience"] or "").strip().lower()
        if value not in EXPERIENCE_CHOICES:
            raise SystemProfileError(
                "experience must be one of: " + ", ".join(EXPERIENCE_CHOICES)
            )
        preferences["experience"] = value
    if "session_minutes" in flat:
        value = _positive(flat["session_minutes"], "session_minutes")
        if abs(value - round(value)) > 1e-9:
            raise SystemProfileError("session_minutes must be a whole number")
        minutes = int(round(value))
        if minutes < 5 or minutes > 180:
            raise SystemProfileError("session_minutes must be between 5 and 180")
        preferences["session_minutes"] = minutes
    if "style" in flat:
        value = str(flat["style"] or "").strip().lower()
        if value not in STYLE_CHOICES:
            raise SystemProfileError(
                "style must be one of: " + ", ".join(STYLE_CHOICES)
            )
        preferences["style"] = value
    if "local_context" in flat:
        preferences["local_context"] = _clean_text(
            flat["local_context"], "local_context", 2000
        )

    # If the user lowers the disk cap without giving a new model cap, keep the
    # existing model cap inside the new disk cap.
    if "model_gb_max" not in flat:
        disk_limit = float(limits.get("disk_limit_gb") or 0.0)
        if disk_limit > 0 and float(limits.get("model_gb_max") or 0.0) > disk_limit + 1e-9:
            limits["model_gb_max"] = _round2(disk_limit)
    return limits, preferences


def _validate_loaded(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise SystemProfileError("the system profile is not a JSON object")
    raw_version = data.get("version")
    if isinstance(raw_version, bool):
        raise SystemProfileError("the system profile has an unsupported version")
    try:
        version = int(raw_version or 0)
    except (TypeError, ValueError, OverflowError):
        raise SystemProfileError("the system profile has an unsupported version") from None
    if version != PROFILE_VERSION:
        raise SystemProfileError("the system profile has an unsupported version")
    measured = data.get("measured")
    limits = data.get("limits")
    preferences = data.get("preferences")
    if not isinstance(measured, dict) or not isinstance(limits, dict) or not isinstance(preferences, dict):
        raise SystemProfileError("the system profile is missing required fields")
    for key in LIMIT_KEYS:
        if key not in limits:
            raise SystemProfileError(f"the system profile is missing limit: {key}")
    for key in PREFERENCE_KEYS:
        if key not in preferences:
            raise SystemProfileError(f"the system profile is missing preference: {key}")
    normalized_limits, normalized_preferences = _validate_answers(
        {key: limits[key] for key in LIMIT_KEYS if key in limits},
        measured,
        {key: limits[key] for key in LIMIT_KEYS if key in limits},
        {key: preferences[key] for key in PREFERENCE_KEYS if key in preferences},
    )
    # Validate preference values even if they were not in limits.
    normalized_limits, normalized_preferences = _validate_answers(
        {key: preferences[key] for key in PREFERENCE_KEYS if key in preferences},
        measured,
        normalized_limits,
        normalized_preferences,
    )
    profile = {
        "version": PROFILE_VERSION,
        "completed": bool(data.get("completed", False)),
        "created_at": _finite(data.get("created_at") or 0.0, "created_at"),
        "updated_at": _finite(data.get("updated_at") or 0.0, "updated_at"),
        "measured": copy.deepcopy(measured),
        "limits": normalized_limits,
        "preferences": normalized_preferences,
        "onboarding": copy.deepcopy(data.get("onboarding") or {}),
    }
    return profile


def _locked_profile(method: Any) -> Any:
    @functools.wraps(method)
    def wrapped(self: Any, *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapped


class SystemProfileStore:
    """Private first-run profile stored under ``.offgrid/command-center``."""

    def __init__(self, root: Path, clock: Any = time.time) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self.state_dir = self.root / STATE_DIRECTORY
        self.path = self.state_dir / STATE_FILENAME
        self._lock = threading.RLock()

    def _now(self) -> float:
        return _now(self.clock)

    def _check_paths(self) -> None:
        state_parent = self.root / ".offgrid"
        for item in (state_parent, self.state_dir, self.path):
            if is_link_like(item):
                raise SystemProfileError(
                    f"the system profile path is a link or junction: {item}"
                )

    def exists(self) -> bool:
        self._check_paths()
        return self.path.is_file()

    def is_first_run(self) -> bool:
        if not self.exists():
            return True
        return not bool(self.load().get("completed"))

    def _default_profile(self, measured: Mapping[str, Any]) -> Dict[str, Any]:
        data = copy.deepcopy(dict(measured))
        now = self._now()
        return {
            "version": PROFILE_VERSION,
            "completed": False,
            "created_at": now,
            "updated_at": now,
            "measured": data,
            "limits": _default_limits(data),
            "preferences": _default_preferences(),
            "onboarding": {},
        }

    @_locked_profile
    def load(self) -> Dict[str, Any]:
        self._check_paths()
        if not self.path.is_file():
            return self._default_profile(detect_system(self.root))
        try:
            raw = self.path.read_text(encoding="utf-8")
        except OSError as exc:
            raise SystemProfileError(f"could not read the system profile: {exc}") from None
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise SystemProfileError(
                "the system profile file is damaged and could not be read; "
                "use reset() to create a new profile"
            ) from exc
        profile = _validate_loaded(data)
        return copy.deepcopy(profile)

    @_locked_profile
    def save(self, profile: Mapping[str, Any]) -> Dict[str, Any]:
        self._check_paths()
        if not isinstance(profile, Mapping):
            raise SystemProfileError("the system profile must be an object")
        normalized = _validate_loaded(dict(profile))
        if not self.root.exists():
            ensure_private_dir(self.root)
        ensure_private_dir(self.state_dir)
        write_private_text(
            self.path,
            json.dumps(normalized, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        )
        harden_file(self.path)
        return copy.deepcopy(normalized)

    @_locked_profile
    def complete_onboarding(self, answers: Mapping[str, Any]) -> Dict[str, Any]:
        self._check_paths()
        flat = _normalize_answers(answers)
        measured = detect_system(self.root)
        now = self._now()
        existing: Optional[Dict[str, Any]] = None
        if self.path.is_file():
            existing = self.load()
        base = existing or self._default_profile(measured)
        limits, preferences = _validate_answers(
            flat,
            measured,
            base["limits"],
            base["preferences"],
        )
        # Re-check the model cap against the final disk limit.
        if float(limits["model_gb_max"]) > float(limits["disk_limit_gb"]) + 1e-9:
            raise SystemProfileError("model_gb_max cannot exceed the disk space limit")
        created = float(base.get("created_at") or now)
        profile = {
            "version": PROFILE_VERSION,
            "completed": True,
            "created_at": created,
            "updated_at": now,
            "measured": measured,
            "limits": limits,
            "preferences": preferences,
            "onboarding": {
                "completed_at": now,
                "answers": copy.deepcopy(flat),
            },
        }
        return self.save(profile)

    @_locked_profile
    def update(self, answers: Mapping[str, Any]) -> Dict[str, Any]:
        self._check_paths()
        current = self.load()
        if not current.get("completed"):
            raise SystemProfileError("complete first-run setup before changing the profile")
        flat = _normalize_answers(answers)
        limits, preferences = _validate_answers(
            flat,
            current["measured"],
            current["limits"],
            current["preferences"],
        )
        if float(limits["model_gb_max"]) > float(limits["disk_limit_gb"]) + 1e-9:
            raise SystemProfileError("model_gb_max cannot exceed the disk space limit")
        profile = copy.deepcopy(current)
        profile["limits"] = limits
        profile["preferences"] = preferences
        profile["updated_at"] = self._now()
        return self.save(profile)

    @_locked_profile
    def reset(self) -> bool:
        self._check_paths()
        if not self.path.exists():
            return False
        if is_link_like(self.path):
            raise SystemProfileError(
                f"the system profile path is a link or junction: {self.path}"
            )
        if not self.path.is_file():
            raise SystemProfileError("the system profile path is not a regular file")
        try:
            self.path.unlink()
        except OSError as exc:
            raise SystemProfileError(f"could not remove the system profile: {exc}") from None
        return True

    def limits(self) -> Dict[str, Any]:
        return copy.deepcopy(self.load()["limits"])

    def preferences(self) -> Dict[str, Any]:
        return copy.deepcopy(self.load()["preferences"])

    def measured(self) -> Dict[str, Any]:
        return copy.deepcopy(self.load()["measured"])

    def check_fit(
        self,
        required_ram_gb: Any,
        required_disk_gb: Any,
        model_gb: Any = None,
        required_vram_gb: Any = 0,
    ) -> Dict[str, Any]:
        """Check whether a job or model fits inside the saved limits."""

        limits = self.limits()
        reasons: List[str] = []
        try:
            ram = _finite(required_ram_gb, "required_ram_gb")
            disk = _finite(required_disk_gb, "required_disk_gb")
            vram = _finite(required_vram_gb, "required_vram_gb")
        except SystemProfileError as exc:
            return {"ok": False, "reasons": [str(exc)]}
        if ram < 0 or disk < 0 or vram < 0:
            return {
                "ok": False,
                "reasons": ["resource requirements cannot be negative"],
            }
        if ram > float(limits["ram_limit_gb"]) + 1e-9:
            reasons.append(
                f"needs {ram:g} GB RAM but the limit is {limits['ram_limit_gb']:g} GB"
            )
        if disk > float(limits["disk_limit_gb"]) + 1e-9:
            reasons.append(
                f"needs {disk:g} GB disk but the limit is {limits['disk_limit_gb']:g} GB"
            )
        if vram > 0:
            if not limits.get("allow_gpu"):
                reasons.append("needs graphics memory but GPU use is disabled")
            elif vram > float(limits["vram_limit_gb"]) + 1e-9:
                reasons.append(
                    f"needs {vram:g} GB graphics memory but the limit is "
                    f"{limits['vram_limit_gb']:g} GB"
                )
        if model_gb is not None:
            try:
                size = _finite(model_gb, "model_gb")
            except SystemProfileError as exc:
                reasons.append(str(exc))
            else:
                if size < 0:
                    reasons.append("model_gb cannot be negative")
                else:
                    if size > float(limits["model_gb_max"]) + 1e-9:
                        reasons.append(
                            f"model is {size:g} GB but model_gb_max is "
                            f"{limits['model_gb_max']:g} GB"
                        )
                    if size > float(limits["disk_limit_gb"]) + 1e-9:
                        reasons.append(
                            f"model is {size:g} GB but disk_limit_gb is "
                            f"{limits['disk_limit_gb']:g} GB"
                        )
        return {"ok": not reasons, "reasons": reasons}
