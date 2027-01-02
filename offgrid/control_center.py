"""Local HTTP backend for the OffGrid laptop Command Center.

The server is a small, standard-library-only control surface bound to loopback.
It ties together the first-run system profile, the independent on-demand
embedded model, the learning game, the security and drone centers, the library,
coding workspace and hub state.  Every route returns token-free JSON; the
embedded model is never downloaded or started by a read request.
"""

from __future__ import annotations

import base64
import copy
import inspect
import json
import math
import os
import re
import threading
import time
import urllib.parse
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from . import learning_content
from .coding_workbench import CodingWorkbench, CodingWorkbenchError
from .control_local_model import (
    LOCAL_ENDPOINT_FIELDS,
    apply_local_endpoint_update,
    local_endpoint_active,
    local_endpoint_change_event,
    local_endpoint_description,
    local_endpoint_failure_detail,
    local_endpoint_public_payload,
    run_local_endpoint_check,
)
from .control_peer_settings import (
    PeerSettingsError,
    clean_peer_settings,
    load_peer_settings,
    save_peer_settings,
)
from .local_endpoint import (
    LocalEndpointError,
    LoopbackEndpointProvider,
    normalize_loopback_endpoint,
    validate_loopback_model,
)
from .command_backup import (
    BackupError,
    create_backup as create_command_backup,
    diff_snapshots,
    inspect_backup as inspect_command_backup,
    preview_restore as preview_command_restore,
    restore_backup as restore_command_backup,
    restore_drill as drill_command_backup,
    snapshot_metadata,
    snapshot_state,
    verify_backup,
)
from .config import Config, load_config
from .control_activity import ActivityLog
from .control_backup_schedule import BackupSchedule, ScheduleError
from .control_citations import build_chat_sources, chat_source_context
from .control_cleanup import (
    CleanupError,
    cleanup_old_trash,
    cleanup_partial_downloads,
)
from .control_drafts import NoteStateError
from .control_git import GitViewError, build_git_view
from .control_lock import LOCK_REASONS, LockError, PrivateLock
from .control_packet_presets import FieldPacketPresetStore, PacketPresetError
from .control_packets import PacketError, build_field_packet, validate_packet_selection
from .control_privacy import build_storage_report
from .control_readiness import build_readiness_report
from .whats_new import recent_changes
from .control_route_policy import (
    LOCKED_GET_PATHS,
    LOCKED_POST_PATHS,
    LOCKED_ROUTE_PREFIXES,
    is_locked_route,
)
from .control_support import build_support_bundle
from .control_sections import (
    CodingError,
    ControlCoding,
    ControlHub,
    ControlLibrary,
    HubSectionError,
    LibraryError,
)
from .drone_agent import DroneAgentError, DroneAgents, normalize_surroundings
from .drone_autopilot import DroneAutopilot, DroneAutopilotError
from .drone_center import DroneCenter, DroneError
from .drone_watch import DEFAULT_COOLDOWN_S, DroneWatchError, DroneWatches
from .drone_swarm import DroneSwarms, HubPersonas, SwarmError
from .drone_runs import DroneRunError, DroneRunRegistry
from .drone_telemetry import (
    DroneTelemetryError,
    fetch_telemetry,
    normalize_telemetry,
    preflight_inputs,
    to_drone_center_telemetry,
)
from .embedded_runtime import EmbeddedRuntime, EmbeddedRuntimeError
from .field_mode import (
    FieldModeError,
    FieldSpeech,
    card_plain_text,
    card_speech_segments,
    checklist_plain_text,
    checklist_speech_segments,
    emergency_cards,
    field_checklists,
    field_content_freshness,
    field_mode_overview,
    heavy_job_decision,
    match_voice_command,
    split_speech_text,
)
from .field_reviews import (
    FieldReviewError,
    effective_field_reviewed_at,
    mark_field_reviewed,
    saved_field_review,
)
from .field_pack import FieldPackError, describe_pack, install_pack
from .fleet import Fleet
from .learning_game import LearningError, LearningGame
from .manuals import ManualError
from .model_proof import (
    fit_card_path,
    fit_card_summary,
    load_fit_card,
    run_model_proof,
)
from .control_http import (
    ALLOWED_GET_PATHS,
    ALLOWED_POST_PATHS,
    API_PREFIX,
    BACKUP_META_FILENAME,
    CHAT_HISTORY_FILENAME,
    CHAT_HISTORY_VERSION,
    MAX_BODY,
    MAX_CHAT_HISTORY_CHARS,
    MAX_CHAT_HISTORY_MESSAGES,
    MAX_CHAT_THREADS,
    MAX_CHAT_THREAD_TITLE,
    MAX_MESSAGES,
    MAX_PROMPT_CHARS,
    MAX_TEXT_CHARS,
    WEB_CONTENT_TYPES,
    WEB_DIR,
    ControlCenterServer,
    _loopback_host,
    _reject_json_constant,
    _safe_message,
    make_server,
)
from .control_trash import ControlTrash, TrashError, RETENTION_DAYS as TRASH_RETENTION_DAYS
from .model_status import normalize_model_status
from .models import Completion, Message
from .peer_model import ModelRouter, PeerModelError, RouterError
from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file, write_private_text
from .private_state import parse_iso_stamp
from .resource_guard import read_battery_percent, read_thermal_c
from .safety_suite import SafetyCaseError, run_suite as run_safety_suite
from .security_actions import SecurityActions, SecurityActionsError
from .security_autofix import (
    AUTOFIX_ACTION_IDS,
    SecurityAutofix,
    SecurityAutofixError,
    has_open_issues,
)
from .security_center import SecurityCenter, SecurityCenterError, redact_secrets
from .system_profile import (
    GOAL_CHOICES as SYSTEM_GOALS,
    STYLE_CHOICES as SYSTEM_STYLES,
    SystemProfileError,
    SystemProfileStore,
    onboarding_questions,
)

class RequestError(ValueError):
    """Invalid client input with a message that is safe to show."""


LOCK_ACTIVITY_LABELS = {
    "manual": "manual lock",
    "idle": "idle lock",
    "page_close": "page closed",
    "restart": "app restart",
}


class _LocalCodingRunner:
    """Small coding assistant runner backed by the embedded local provider."""

    def __init__(self, app: "ControlCenterApp") -> None:
        self.app = app

    def run(self, task: str) -> Dict[str, Any]:
        provider = self.app._chat_provider()
        if not (hasattr(provider, "chat") or callable(provider)):
            raise CodingError(
                "The coding team needs a running local model. Start the embedded model first."
            )
        messages = [
            Message(
                role="system",
                content=(
                    "You are the OffGrid local coding helper. Give brief, practical, "
                    "safe coding guidance for the user's workspace. Do not run commands, "
                    "do not claim files were changed, and do not invent test results."
                ),
            ),
            Message(role="user", content=str(task)[:4000]),
        ]
        result = _call_provider_chat(provider, messages, max_tokens=1200)
        text = _extract_reply_text(result).strip()
        if not text:
            text = "The local model returned no text. Check the model server and try again."
        return {"content": text, "changed_files": [], "verify": {"command": "", "ok": None}}


def _call_provider_chat(provider: Any, messages: Sequence[Message], **kwargs: Any) -> Any:
    chat = getattr(provider, "chat", None)
    if callable(chat):
        try:
            params = inspect.signature(chat).parameters
        except (TypeError, ValueError):
            params = {}
        accepts_kwargs = any(
            param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values()
        )
        accepted = {
            key: value
            for key, value in kwargs.items()
            if accepts_kwargs
            or any(
                name == key
                and param.kind
                in (
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    inspect.Parameter.KEYWORD_ONLY,
                )
                for name, param in params.items()
            )
        }
        return chat(messages, **accepted)
    if callable(provider):
        return provider(messages)
    raise EmbeddedRuntimeError("the local model provider cannot answer chat")


def _extract_reply_text(result: Any) -> str:
    if isinstance(result, Completion):
        return str(result.text or "")
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        choices = result.get("choices")
        if isinstance(choices, list) and choices:
            first = choices[0] if isinstance(choices[0], dict) else {}
            message = first.get("message") if isinstance(first, dict) else None
            if isinstance(message, dict) and isinstance(message.get("content"), str):
                return message["content"]
            if isinstance(first.get("text"), str):
                return first["text"]
        for key in ("content", "text", "reply"):
            value = result.get(key)
            if isinstance(value, str):
                return value
    for attr in ("text", "content"):
        value = getattr(result, attr, None)
        if isinstance(value, str):
            return value
    return ""


def _workspace_config(root: Path, config: Optional[Config]) -> Config:
    if config is not None:
        copied = copy.copy(config)
        copied.workspace = str(root)
        return copied
    try:
        loaded = load_config(root)
    except Exception:  # noqa: BLE001 - a broken config must not stop the server
        loaded = Config(workspace=str(root))
    loaded.workspace = str(root)
    return loaded


def _string_items(value: Any, field: str, *, limit: int = 500, split_text: bool = True) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        if not split_text:
            pieces = [value]
        else:
            pieces = re.split(r"[\n,;]+", value)
    elif isinstance(value, (list, tuple)):
        pieces = list(value)
    else:
        raise RequestError(f"{field} must be a list of text items")
    out: List[str] = []
    for item in pieces:
        if isinstance(item, bool) or not isinstance(item, str):
            raise RequestError(f"{field} must contain text items")
        text = item.strip()
        if not text:
            continue
        if len(text) > 160:
            raise RequestError(f"{field} items are too long")
        if len(out) >= limit:
            raise RequestError(f"{field} has too many items (maximum {limit})")
        out.append(text)
    return out


def _finite_number(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise RequestError(f"{field} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise RequestError(f"{field} must be a number") from None
    if not math.isfinite(number):
        raise RequestError(f"{field} must be a finite number")
    return number


def _required_text(value: Any, field: str, limit: int) -> str:
    if not isinstance(value, str):
        raise RequestError(f"{field} must be text")
    text = value.strip()
    if not text:
        raise RequestError(f"{field} is required")
    if len(text) > limit:
        raise RequestError(f"{field} is too long (maximum {limit} characters)")
    if any((ord(ch) < 32 and ch not in "\n\t\r") or ord(ch) == 127 for ch in text):
        raise RequestError(f"{field} must not contain control characters")
    return text


def _optional_text(
    value: Any, field: str, limit: int, *, allow_none: bool = True
) -> Optional[str]:
    if value is None and allow_none:
        return None
    if not isinstance(value, str):
        raise RequestError(f"{field} must be text")
    text = value.strip()
    if len(text) > limit:
        raise RequestError(f"{field} is too long (maximum {limit} characters)")
    if any((ord(ch) < 32 and ch not in "\n\t\r") or ord(ch) == 127 for ch in text):
        raise RequestError(f"{field} must not contain control characters")
    return text


def _optional_bool(value: Any, field: str, default: bool = False) -> bool:
    if value is None:
        return bool(default)
    if not isinstance(value, bool):
        raise RequestError(f"{field} must be true or false")
    return value


def _bounded_integer(
    value: Any, field: str, default: int, minimum: int, maximum: int
) -> int:
    if value is None:
        return int(default)
    if isinstance(value, bool):
        raise RequestError(f"{field} must be a whole number")
    if isinstance(value, float):
        if not math.isfinite(value) or value != int(value):
            raise RequestError(f"{field} must be a whole number")
        number = int(value)
    elif isinstance(value, int):
        number = value
    elif isinstance(value, str) and value.strip():
        try:
            number = int(value.strip())
        except ValueError:
            raise RequestError(f"{field} must be a whole number") from None
    else:
        raise RequestError(f"{field} must be a whole number")
    if number < minimum or number > maximum:
        raise RequestError(f"{field} must be between {minimum} and {maximum}")
    return number


def _local_path(value: Any, field: str = "path", limit: int = 1000) -> str:
    if not isinstance(value, str):
        raise RequestError(f"{field} must be text")
    text = value.strip()
    if not text:
        raise RequestError(f"{field} is required")
    if len(text) > limit:
        raise RequestError(f"{field} is too long (maximum {limit} characters)")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise RequestError(f"{field} must not contain control characters")
    return text


def _single_query_params(query: Optional[str]) -> Dict[str, str]:
    raw = str(query or "")
    if len(raw) > 2000:
        raise RequestError("the query string is too long")
    try:
        pairs = urllib.parse.parse_qsl(raw, keep_blank_values=True, max_num_fields=20)
    except ValueError:
        raise RequestError("the query string is not valid") from None
    out: Dict[str, str] = {}
    for key, value in pairs:
        if key in out:
            raise RequestError(f"query parameter {key!r} is repeated")
        out[key] = value
    return out


def _linux_charging_state() -> Optional[bool]:
    """Read a simple Linux battery charging flag when sysfs provides one."""
    try:
        base = Path("/sys/class/power_supply")
        for name in ("BAT0", "BAT1", "BAT2", "battery"):
            path = base / name / "status"
            try:
                status = path.read_text(encoding="utf-8").strip().lower()
            except OSError:
                continue
            if status in ("charging", "full"):
                return True
            if status.startswith("discharging"):
                return False
    except Exception:  # noqa: BLE001 - optional power data
        return None
    return None


def _map_system_goals(value: Any) -> List[str]:
    items = _string_items(value, "goals", limit=100)
    out: List[str] = []
    for item in items:
        lowered = item.lower()
        if lowered in SYSTEM_GOALS:
            if lowered not in out:
                out.append(lowered)
        elif lowered in ("offgrid_living", "not_sure"):
            # Learning accepts this broader goal and the undecided default.
            # System preferences keep only concrete goals.
            continue
        else:
            raise RequestError(f"unknown goal: {item}")
    return out


LEARNING_ONLY_PREFERENCE_KEYS = ("region", "units", "emergency_number")


def _map_system_preferences(raw: Any) -> Dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise RequestError("preferences must be an object")
    allowed = {
        "goals",
        "topics",
        "custom_topics",
        "order",
        "order_mode",
        "order_ids",
        "ordered_topic_ids",
        "order_topics",
        "experience",
        "session_minutes",
        "style",
        "local_context",
    }
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise RequestError("unknown preference: " + ", ".join(unknown))
    out: Dict[str, Any] = {}
    if "goals" in raw:
        out["goals"] = _map_system_goals(raw.get("goals"))
    if "topics" in raw:
        out["topics"] = _string_items(raw.get("topics"), "topics", limit=500)[:200]
    if "custom_topics" in raw:
        out["custom_topics"] = _string_items(
            raw.get("custom_topics"), "custom_topics", limit=500
        )[:200]
    if "order_mode" in raw or "order" in raw:
        value = raw.get("order_mode")
        if value is None and isinstance(raw.get("order"), str):
            value = raw.get("order")
        if value is not None:
            mode = str(value).strip().lower()
            if mode not in ("recommended", "user"):
                raise RequestError("order must be recommended or user")
            out["order"] = mode
    if "experience" in raw:
        value = str(raw.get("experience") or "").strip().lower()
        mapping = {
            "beginner": "beginner",
            "some": "intermediate",
            "intermediate": "intermediate",
            "experienced": "advanced",
            "advanced": "advanced",
            "confident": "advanced",
        }
        if value not in mapping:
            raise RequestError("experience must be beginner, some or experienced")
        out["experience"] = mapping[value]
    if "session_minutes" in raw:
        number = _finite_number(raw.get("session_minutes"), "session_minutes")
        if abs(number - round(number)) > 1e-9:
            raise RequestError("session_minutes must be a whole number")
        minutes = int(round(number))
        if minutes < 5 or minutes > 180:
            raise RequestError("session_minutes must be between 5 and 180")
        out["session_minutes"] = minutes
    if "style" in raw:
        value = str(raw.get("style") or "").strip().lower().replace("-", "_")
        if value not in SYSTEM_STYLES:
            raise RequestError("style must be one of: " + ", ".join(SYSTEM_STYLES))
        out["style"] = value
    if "local_context" in raw:
        value = raw.get("local_context")
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise RequestError("local_context must be text")
        if len(value) > 1000:
            raise RequestError("local_context is too long (maximum 1000 characters)")
        out["local_context"] = value
    return out


def _map_learning_preferences(raw: Any) -> Dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise RequestError("learning profile answers must be an object")
    allowed = {
        "goals",
        "topics",
        "custom_topics",
        "order",
        "order_mode",
        "order_ids",
        "ordered_topic_ids",
        "order_topics",
        "experience",
        "session_minutes",
        "style",
        "local_context",
        "region",
        "units",
        "emergency_number",
        "project",
        "project_template",
    }
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise RequestError("unknown learning setting: " + ", ".join(unknown))
    out: Dict[str, Any] = {}
    if "goals" in raw:
        out["goals"] = [
            item.lower() for item in _string_items(raw.get("goals"), "goals", limit=100)
        ]
    if "topics" in raw:
        out["topics"] = _string_items(raw.get("topics"), "topics", limit=500)
    if "custom_topics" in raw:
        out["custom_topics"] = _string_items(
            raw.get("custom_topics"), "custom_topics", limit=500
        )
    order_mode = raw.get("order_mode")
    if order_mode is None and isinstance(raw.get("order"), str):
        order_mode = raw.get("order")
    ordered_raw: Any = None
    for key in ("ordered_topic_ids", "order_ids", "order_topics", "order"):
        if key in raw and raw.get(key) is not None:
            value = raw.get(key)
            if isinstance(value, str):
                if key == "order":
                    continue
                value = [part.strip() for part in re.split(r"[\n,;]+", value) if part.strip()]
            ordered_raw = value
            break
    if order_mode is not None:
        mode = str(order_mode).strip().lower()
        if mode not in ("recommended", "user"):
            raise RequestError("order_mode must be recommended or user")
        out["order_mode"] = mode
    elif ordered_raw:
        out["order_mode"] = "user"
    if ordered_raw is not None:
        if isinstance(ordered_raw, (str, bytes)) or not isinstance(ordered_raw, Sequence):
            raise RequestError("ordered_topic_ids must be a list of topic ids")
        if len(ordered_raw) > 500:
            raise RequestError("ordered_topic_ids has too many items (maximum 500)")
        ordered: List[str] = []
        for item in ordered_raw:
            if isinstance(item, bool) or not isinstance(item, str):
                raise RequestError("ordered_topic_ids must contain text topic ids")
            ident = item.strip()
            if not ident:
                continue
            if len(ident) > 160:
                raise RequestError("ordered topic id is too long")
            if ident not in ordered:
                ordered.append(ident)
        out["ordered_topic_ids"] = ordered
    if "experience" in raw:
        value = str(raw.get("experience") or "").strip().lower()
        mapping = {
            "beginner": "beginner",
            "some": "some",
            "intermediate": "some",
            "experienced": "confident",
            "advanced": "confident",
            "confident": "confident",
        }
        if value not in mapping:
            raise RequestError("experience must be beginner, some or experienced")
        out["experience"] = mapping[value]
    if "session_minutes" in raw:
        number = _finite_number(raw.get("session_minutes"), "session_minutes")
        out["session_minutes"] = max(3, min(120, int(round(number))))
    if "style" in raw:
        value = str(raw.get("style") or "").strip().lower().replace("_", "-")
        if value not in learning_content.STYLES:
            raise RequestError(
                "style must be one of: " + ", ".join(learning_content.STYLES)
            )
        out["style"] = value
    if "local_context" in raw:
        value = raw.get("local_context")
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise RequestError("local_context must be text")
        if len(value) > 1000:
            raise RequestError("local_context is too long (maximum 1000 characters)")
        out["local_context"] = value
    if "region" in raw:
        value = raw.get("region")
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise RequestError("region must be text")
        out["region"] = _optional_text(value, "region", 80) or ""
    if "units" in raw:
        value = str(raw.get("units") or "").strip().lower()
        if value not in ("metric", "imperial"):
            raise RequestError("units must be metric or imperial")
        out["units"] = value
    if "emergency_number" in raw:
        value = raw.get("emergency_number")
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise RequestError("emergency_number must be text")
        value = value.strip()
        if value and (len(value) > 24 or not re.fullmatch(r"[0-9+()\-\s]{2,24}", value)):
            raise RequestError("emergency_number must contain only digits, spaces, +, - or parentheses")
        out["emergency_number"] = value
    if "project" in raw:
        project_value = raw.get("project")
        if project_value is None:
            project_text = ""
        elif isinstance(project_value, str):
            project_text = _optional_text(project_value, "project", 160) or ""
        else:
            raise RequestError("project must be text")
        out["project"] = project_text
    if "project_template" in raw:
        template_value = raw.get("project_template")
        if template_value is None:
            template_text = ""
        elif isinstance(template_value, str):
            template_text = (_optional_text(template_value, "project_template", 64) or "").lower()
        else:
            raise RequestError("project_template must be text")
        out["project_template"] = template_text
    return out


def _system_preferences_from_learning(learning_profile: Mapping[str, Any]) -> Dict[str, Any]:
    """Translate the canonical learning profile into system profile preferences."""

    raw_goals = learning_profile.get("goals")
    goals: List[str] = []
    if isinstance(raw_goals, list):
        for item in raw_goals:
            goal = str(item or "").strip().lower()
            if not goal:
                continue
            if goal == "offgrid_living":
                for mapped in ("survival", "electrical", "agriculture", "homesteading"):
                    if mapped not in goals:
                        goals.append(mapped)
                continue
            if goal in SYSTEM_GOALS and goal not in goals:
                goals.append(goal)
    out: Dict[str, Any] = {"goals": goals[:200]}

    def string_list(value: Any, limit: int = 200) -> List[str]:
        result: List[str] = []
        if isinstance(value, list):
            for item in value:
                text = str(item or "").strip()
                if text and text not in result:
                    result.append(text)
                if len(result) >= limit:
                    break
        return result

    out["topics"] = string_list(learning_profile.get("topics"))
    custom: List[str] = []
    raw_custom = learning_profile.get("custom_topics")
    if isinstance(raw_custom, list):
        for item in raw_custom:
            title = (
                str(item.get("title") or "").strip()
                if isinstance(item, Mapping)
                else str(item or "").strip()
            )
            if title and title not in custom:
                custom.append(title)
            if len(custom) >= 200:
                break
    out["custom_topics"] = custom
    mode = str(learning_profile.get("order_mode") or "recommended").strip().lower()
    out["order"] = mode if mode in ("recommended", "user") else "recommended"
    experience = str(learning_profile.get("experience") or "beginner").strip().lower()
    out["experience"] = {
        "beginner": "beginner",
        "some": "intermediate",
        "confident": "advanced",
    }.get(experience, "beginner")
    style = str(learning_profile.get("style") or "mixed").strip().lower().replace("-", "_")
    out["style"] = style if style in SYSTEM_STYLES else "mixed"
    minutes = learning_profile.get("session_minutes")
    if isinstance(minutes, (int, float)) and not isinstance(minutes, bool):
        out["session_minutes"] = max(5, min(180, int(round(minutes))))
    else:
        out["session_minutes"] = 20
    context = learning_profile.get("local_context")
    out["local_context"] = context[:1000] if isinstance(context, str) else ""
    return out


def _validate_limits(raw: Any) -> Dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise RequestError("limits must be an object")
    allowed = {
        "ram_limit_gb",
        "disk_limit_gb",
        "cpu_threads",
        "vram_limit_gb",
        "allow_gpu",
        "model_gb_max",
        "on_demand_model",
    }
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise RequestError("unknown limit: " + ", ".join(unknown))
    out: Dict[str, Any] = {}
    for key in ("ram_limit_gb", "disk_limit_gb", "vram_limit_gb", "model_gb_max"):
        if key not in raw:
            continue
        value = _finite_number(raw[key], key)
        if key == "vram_limit_gb":
            if value < 0:
                raise RequestError("vram_limit_gb cannot be negative")
        elif value <= 0:
            raise RequestError(f"{key} must be greater than 0")
        if value > 100_000:
            raise RequestError(f"{key} is too large")
        out[key] = value
    if "cpu_threads" in raw:
        value = _finite_number(raw["cpu_threads"], "cpu_threads")
        if abs(value - round(value)) > 1e-9:
            raise RequestError("cpu_threads must be a whole number")
        threads = int(round(value))
        if threads < 1 or threads > 4096:
            raise RequestError("cpu_threads must be between 1 and 4096")
        out["cpu_threads"] = threads
    for key in ("allow_gpu", "on_demand_model"):
        if key in raw:
            if not isinstance(raw[key], bool):
                raise RequestError(f"{key} must be true or false")
            out[key] = raw[key]
    return out


def _restore_raw_file(path: Path, previous: Optional[bytes]) -> None:
    try:
        if previous is None:
            if path.is_file() and not is_link_like(path):
                path.unlink()
        else:
            write_private_text(path, previous.decode("utf-8"))
    except Exception:  # noqa: BLE001 - best-effort rollback
        pass


class ControlCenterApp:
    """Application logic and JSON routing for the local Command Center."""

    def __init__(
        self,
        root: Path,
        config: Optional[Config] = None,
        runtime: Any = None,
        learning: Any = None,
        security: Any = None,
        drones: Any = None,
        library: Any = None,
        coding: Any = None,
        hub: Any = None,
        provider_factory: Optional[Callable[..., Any]] = None,
        clock: Callable[[], float] = time.time,
        runner_factory: Optional[Callable[[], Any]] = None,
        field_speech: Any = None,
        power_sampler: Optional[Callable[[], Any]] = None,
        coding_check_runner: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock or time.time
        self.config = _workspace_config(self.root, config)
        self.profiles = SystemProfileStore(self.root, clock=self.clock)
        self.runtime = (
            runtime
            if runtime is not None
            else EmbeddedRuntime(
                self.root,
                profile=self.profiles,
                config=self.config,
                clock=self.clock,
            )
        )
        self.learning = learning if learning is not None else LearningGame(self.root, clock=self.clock)
        self.security = (
            security
            if security is not None
            else SecurityCenter(self.root, config=self.config, clock=self.clock)
        )
        self.drones = drones if drones is not None else DroneCenter(self.root, clock=self.clock)
        self.drone_agents = DroneAgents(
            self.root, drones=self.drones, clock=self.clock
        )
        self.drone_watches = DroneWatches(
            self.root,
            drones=self.drones,
            agents=self.drone_agents,
            security=self.security,
            clock=self.clock,
        )
        self.autopilot = DroneAutopilot(
            self.drones,
            clock=self.clock,
            agents=self.drone_agents,
            watches=self.drone_watches,
        )
        self.drone_runs = DroneRunRegistry()
        self._single_flight_lock = threading.Lock()
        self._single_flight_drones: set = set()
        self.hub_personas = HubPersonas(
            self.root,
            drones=self.drones,
            agents=self.drone_agents,
            clock=self.clock,
        )
        self.drone_swarms = DroneSwarms(
            self.root,
            drones=self.drones,
            agents=self.drone_agents,
            autopilot=self.autopilot,
            security=self.security,
            personas=self.hub_personas,
            single_busy=self._single_flight_busy,
            clock=self.clock,
        )
        self.library = (
            library if library is not None else ControlLibrary(self.root, config=self.config)
        )
        self.coding = (
            coding
            if coding is not None
            else ControlCoding(self.root, config=self.config, runner_factory=runner_factory)
        )
        self.hub = hub if hub is not None else ControlHub(self.root, config=self.config)
        self.provider_factory = provider_factory
        self.runner_factory = runner_factory
        self.field_speech = field_speech if field_speech is not None else FieldSpeech()
        self.power_sampler = power_sampler
        self.coding_check_runner = coding_check_runner
        self._heavy_job_paused = False
        self._heavy_job_pause_causes: List[str] = []
        self._security_actions_instance: Optional[Any] = None
        self._security_autofix_instance: Optional[Any] = None
        self._last_chat_source: Optional[Dict[str, Any]] = None
        self._chat_history_lock = threading.Lock()
        self._chat_history_generation = 0
        self._chat_cancel_lock = threading.Lock()
        self._chat_cancel_events: Dict[str, threading.Event] = {}
        self._trash_instance: Optional[ControlTrash] = None
        self._backup_schedule_instance: Optional[BackupSchedule] = None
        self._activity_log_instance: Optional[ActivityLog] = None
        self._activity_lock = threading.Lock()
        self._field_presets_instance: Optional[FieldPacketPresetStore] = None
        self._post_handlers_cache: Optional[Dict[str, Any]] = None
        self.private_lock = PrivateLock(
            self.root,
            library_root=getattr(self.library, "library_root", None),
            clock=self.clock,
            on_lock=self._handle_private_lock,
        )
        self._stream_jobs_lock = threading.Lock()
        self._stream_jobs: Dict[str, Dict[str, Any]] = {}

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _error(code: int, message: Any) -> Tuple[int, Dict[str, Any]]:
        return int(code), {"ok": False, "error": _safe_message(message), "code": int(code)}

    def _map_exception(self, exc: BaseException) -> Tuple[int, Dict[str, Any]]:
        if isinstance(
            exc,
            (RequestError, ScheduleError, LockError, PacketPresetError, FieldReviewError),
        ):
            return self._error(400, exc)
        if isinstance(exc, SystemProfileError):
            message = str(exc)
            if "complete first-run" in message.lower():
                return self._error(409, message)
            return self._error(400, message)
        if isinstance(exc, LearningError):
            return self._error(400, exc)
        if isinstance(exc, LibraryError):
            message = str(exc)
            lowered = message.lower()
            if "changed since" in lowered or "changed while" in lowered:
                return self._error(409, message)
            if (
                "no such" in lowered
                or "not found" in lowered
                or "no manual found" in lowered
                or "no manual with" in lowered
            ):
                return self._error(404, message)
            return self._error(400, message)
        if isinstance(exc, (TrashError, PacketError)):
            message = str(exc)
            lowered = message.lower()
            if "not found" in lowered or "no such" in lowered:
                return self._error(404, message)
            return self._error(400, message)
        if isinstance(exc, CleanupError):
            message = str(exc)
            lowered = message.lower()
            if "is running" in lowered or "before cleanup" in lowered:
                return self._error(409, message)
            if "not available" in lowered:
                return self._error(503, message)
            return self._error(400, message)
        if isinstance(exc, NoteStateError):
            message = str(exc)
            lowered = message.lower()
            if "not found" in lowered or "no such" in lowered:
                return self._error(404, message)
            if "changed since" in lowered or "changed again" in lowered:
                return self._error(409, message)
            return self._error(400, message)
        if isinstance(exc, GitViewError):
            return self._error(400, exc)
        if isinstance(exc, ManualError):
            message = str(exc)
            lowered = message.lower()
            if "no manual found" in lowered or "not found" in lowered or "no such" in lowered:
                return self._error(404, message)
            return self._error(400, message)
        if isinstance(exc, CodingWorkbenchError):
            message = str(exc)
            lowered = message.lower()
            if (
                "needs a running local model" in lowered
                or "local model request failed" in lowered
                or "embedded model" in lowered
            ):
                return self._error(503, message)
            if "no such" in lowered or "not found" in lowered:
                return self._error(404, message)
            if "changed since" in lowered or "changed while" in lowered:
                return self._error(409, message)
            return self._error(400, message)
        if isinstance(exc, FieldPackError):
            message = str(exc)
            lowered = message.lower()
            if "was not found" in lowered or "not found" in lowered or "no such" in lowered:
                return self._error(404, message)
            if "already exists" in lowered:
                return self._error(409, message)
            return self._error(400, message)
        if isinstance(exc, BackupError):
            message = str(exc)
            lowered = message.lower()
            if "was not found" in lowered or "not found" in lowered or "no such" in lowered:
                return self._error(404, message)
            if "already exists" in lowered:
                return self._error(409, message)
            return self._error(400, message)
        if isinstance(exc, SecurityAutofixError) and "already active" in str(exc).lower():
            return self._error(409, exc)
        if isinstance(exc, (SecurityActionsError, SecurityAutofixError)):
            message = str(exc)
            lowered = message.lower()
            if "no snapshot" in lowered or "not found" in lowered or "no such" in lowered:
                return self._error(404, message)
            return self._error(400, message)
        if isinstance(exc, DroneTelemetryError):
            return self._error(400, exc)
        if isinstance(exc, FieldModeError):
            return self._error(400, exc)
        if isinstance(exc, SafetyCaseError):
            return self._error(400, exc)
        if isinstance(exc, (PeerModelError, RouterError, LocalEndpointError)):
            return self._error(503, exc)
        if isinstance(exc, CodingError):
            message = str(exc)
            lowered = message.lower()
            if (
                "needs a running local model" in lowered
                or "loopback local-model endpoint" in lowered
            ):
                return self._error(503, message)
            if "no such file" in message.lower():
                return self._error(404, message)
            return self._error(400, message)
        if isinstance(exc, HubSectionError):
            status = int(getattr(exc, "status", 400) or 400)
            if status < 400 or status > 599:
                status = 400
            message = str(exc)
            if status == 500 and not message:
                message = "the hub section is unavailable"
            return self._error(status, message)
        if isinstance(exc, SecurityCenterError):
            message = str(exc)
            if "no security event has that id" in message.lower():
                return self._error(404, message)
            return self._error(400, message)
        if isinstance(exc, SwarmError):
            status = int(getattr(exc, "status", 400) or 400)
            if status < 400 or status > 599:
                status = 400
            return self._error(status, str(exc))
        if isinstance(exc, DroneRunError):
            message = str(exc)
            lowered = message.lower()
            if "not found" in lowered:
                return self._error(404, message)
            if "already running" in lowered or "already finished" in lowered:
                return self._error(409, message)
            return self._error(400, message)
        if isinstance(exc, (DroneError, DroneAutopilotError, DroneAgentError, DroneWatchError)):
            message = str(exc)
            lowered = message.lower()
            if (
                "no saved drone" in lowered
                or "no saved mission" in lowered
                or "no saved agent" in lowered
                or "no saved sense" in lowered
                or "memory not found" in lowered
                or "hail not found" in lowered
            ):
                return self._error(404, message)
            return self._error(400, message)
        if isinstance(exc, EmbeddedRuntimeError):
            return self._error(503, exc)
        return self._error(500, "The local Command Center could not complete this request.")

    # -- power guard ----------------------------------------------------
    def _power_reading(self) -> Dict[str, Any]:
        if self.power_sampler is not None:
            try:
                raw = self.power_sampler()
            except Exception:  # noqa: BLE001 - missing power data never blocks work
                raw = None
            if isinstance(raw, Mapping):
                charging = raw.get("charging")
                return {
                    "battery_percent": raw.get("battery_percent"),
                    "temperature_c": raw.get("temperature_c"),
                    "charging": charging if isinstance(charging, bool) else None,
                    "available": raw.get("battery_percent") is not None
                    or raw.get("temperature_c") is not None,
                }
            return {
                "battery_percent": None,
                "temperature_c": None,
                "charging": None,
                "available": False,
            }
        battery: Any = None
        temperature: Any = None
        charging_value: Optional[bool] = None
        try:
            battery = read_battery_percent()
        except Exception:  # noqa: BLE001
            battery = None
        try:
            temperature = read_thermal_c()
        except Exception:  # noqa: BLE001
            temperature = None
        if battery is not None:
            charging_value = _linux_charging_state()
        return {
            "battery_percent": battery,
            "temperature_c": temperature,
            "charging": charging_value,
            "available": battery is not None or temperature is not None,
        }

    def _power_decision(self) -> Dict[str, Any]:
        reading = self._power_reading()
        battery = reading.get("battery_percent")
        temperature = reading.get("temperature_c")
        charging = reading.get("charging")
        try:
            decision = heavy_job_decision(
                battery,
                temperature,
                charging=charging,
                previously_paused=bool(self._heavy_job_paused),
                pause_causes=self._heavy_job_pause_causes,
            )
            self._heavy_job_paused = bool(decision.get("pause"))
            self._heavy_job_pause_causes = list(decision.get("pause_causes") or [])
        except Exception:  # noqa: BLE001 - bad data must not start or hide a pause
            if self._heavy_job_paused:
                decision = {
                    "pause": True,
                    "action": "hold_pause",
                    "reasons": ["power readings are unavailable or not valid while paused"],
                    "pause_causes": list(self._heavy_job_pause_causes),
                    "battery_percent": None,
                    "temperature_c": None,
                    "charging": None,
                    "previously_paused": True,
                    "thresholds": {},
                }
            else:
                decision = {
                    "pause": False,
                    "action": "ok",
                    "reasons": ["power readings are unavailable or not valid"],
                    "pause_causes": [],
                    "battery_percent": None,
                    "temperature_c": None,
                    "charging": None,
                    "previously_paused": False,
                    "thresholds": {},
                }
        return {
            "available": bool(reading.get("available")),
            "battery_percent": decision.get("battery_percent"),
            "temperature_c": decision.get("temperature_c"),
            "charging": decision.get("charging"),
            "heavy_jobs_paused": bool(decision.get("pause")),
            "action": str(decision.get("action") or "ok"),
            "reasons": list(decision.get("reasons") or []),
            "pause_causes": list(decision.get("pause_causes") or []),
            "thresholds": copy.deepcopy(decision.get("thresholds") or {}),
        }

    def _check_heavy_job(self) -> Optional[Tuple[int, Dict[str, Any]]]:
        decision = self._power_decision()
        if not decision.get("heavy_jobs_paused"):
            return None
        reasons = "; ".join(str(item) for item in decision.get("reasons") or [])
        message = "Heavy model work is paused to protect the computer"
        if reasons:
            message += ": " + reasons
        message += ". Plug in power or let the computer cool, then try again."
        return self._error(409, message)

    # -- peer model settings -------------------------------------------
    def _clean_peer_settings(self, raw: Any) -> Dict[str, Any]:
        return clean_peer_settings(raw)

    def _load_peer_settings(self) -> Dict[str, Any]:
        return load_peer_settings(self.root)

    def _save_peer_settings(self, settings: Dict[str, Any]) -> None:
        try:
            save_peer_settings(self.root, settings)
        except PeerSettingsError as exc:
            raise RequestError(str(exc)) from None

    def _fleet_registry(self) -> Any:
        try:
            return Fleet(self.config).load()
        except Exception:  # noqa: BLE001 - peer options are optional
            return None

    def _peer_router(self, settings: Optional[Mapping[str, Any]] = None) -> ModelRouter:
        active = self._clean_peer_settings(settings) if settings is not None else self._load_peer_settings()
        return ModelRouter(
            self.runtime,
            self._fleet_registry(),
            allow_peer=bool(active.get("allow_peer")),
            mode=str(active.get("mode") or "embedded"),
            peer_name=str(active.get("peer_name") or ""),
            config=self.config,
        )

    def _peer_routing_active(self, settings: Optional[Mapping[str, Any]] = None) -> bool:
        active = self._clean_peer_settings(settings) if settings is not None else self._load_peer_settings()
        return bool(active.get("allow_peer")) or active.get("mode") != "embedded"

    def _local_endpoint_active(self, settings: Optional[Mapping[str, Any]] = None) -> bool:
        active = self._clean_peer_settings(settings) if settings is not None else self._load_peer_settings()
        return local_endpoint_active(active)

    def _external_routing_active(self, settings: Optional[Mapping[str, Any]] = None) -> bool:
        active = self._clean_peer_settings(settings) if settings is not None else self._load_peer_settings()
        return (
            bool(active.get("local_endpoint_enabled"))
            or bool(active.get("allow_peer"))
            or active.get("mode") != "embedded"
        )

    def _local_endpoint_provider(self, settings: Mapping[str, Any]) -> LoopbackEndpointProvider:
        try:
            url = normalize_loopback_endpoint(settings.get("local_endpoint_url"))
            model = validate_loopback_model(settings.get("local_endpoint_model"))
        except LocalEndpointError as exc:
            raise LocalEndpointError(
                "loopback local-model endpoint: " + str(exc)
            ) from None
        timeout = getattr(self.config, "request_timeout", None)
        return LoopbackEndpointProvider(url, model, request_timeout=timeout)

    def _active_route_for_settings(self, settings: Mapping[str, Any]) -> str:
        if local_endpoint_active(settings):
            return "local_endpoint"
        if self._peer_routing_active(settings):
            return "peer_router"
        return "embedded"

    def _peer_status_payload(self) -> Dict[str, Any]:
        settings = self._load_peer_settings()
        local_payload = local_endpoint_public_payload(settings)
        local_enabled = bool(local_payload["local_endpoint_enabled"])
        local_error = str(local_payload["local_endpoint_error"])
        router: Optional[ModelRouter] = None
        status: Dict[str, Any] = {}
        error = ""
        description = ""
        try:
            router = self._peer_router(settings)
            raw_status = router.status()
            status = copy.deepcopy(raw_status) if isinstance(raw_status, dict) else {}
            status.pop("last_result", None)
            description = router.describe()
        except Exception as exc:  # noqa: BLE001 - settings still load
            error = _safe_message(exc, 200)
        if local_enabled:
            description = local_endpoint_description(local_enabled, local_error)
        active_route = self._active_route_for_settings(settings)
        return {
            "ok": True,
            "settings": settings,
            "allow_peer": bool(settings.get("allow_peer")),
            "mode": str(settings.get("mode") or "embedded"),
            "peer_name": str(settings.get("peer_name") or ""),
            **local_payload,
            "active_route": active_route,
            "peers": list(status.get("peers") or []) if isinstance(status.get("peers"), list) else [],
            "status": status,
            "last_source": copy.deepcopy(self._last_chat_source),
            "description": description,
            "error": error,
        }

    def _runtime_status(self) -> Dict[str, Any]:
        """Return the one canonical model status used by every route."""
        status = self.runtime.status()
        if not isinstance(status, Mapping):
            status = {"state": "error", "message": "model status is unavailable", "models": []}
        out = normalize_model_status(status)
        out.setdefault("ok", True)
        return out

    def _runtime_status_safe(self) -> Dict[str, Any]:
        try:
            return self._runtime_status()
        except Exception:  # noqa: BLE001 - dashboard must stay usable
            return normalize_model_status(
                {
                    "state": "unavailable",
                    "message": "model status is unavailable right now",
                    "models": [],
                    "model_found": False,
                    "runtime_found": False,
                    "needs_provision": True,
                    "ok": True,
                }
            )

    def _ensure_runtime(self, *, allow_injected: bool = False) -> Any:
        runtime = self.runtime
        if hasattr(runtime, "ensure_running"):
            return runtime.ensure_running()
        if hasattr(runtime, "start"):
            return runtime.start()
        if allow_injected and (
            self.provider_factory is not None
            or hasattr(runtime, "provider")
            or hasattr(runtime, "chat")
        ):
            # Test doubles and custom providers may not own a model process.
            return None
        raise EmbeddedRuntimeError("the embedded runtime cannot be started")

    def _chat_provider(self, heavy: bool = False) -> Any:
        settings = self._load_peer_settings()
        if self._local_endpoint_active(settings):
            return self._local_endpoint_provider(settings)
        if self._peer_routing_active(settings):
            router = self._peer_router(settings)
            return router.provider(
                mode=str(settings.get("mode") or "embedded"),
                allow_peer=bool(settings.get("allow_peer")),
                peer_name=str(settings.get("peer_name") or ""),
                heavy=bool(heavy),
            )
        if self.provider_factory is not None:
            factory = self.provider_factory
            try:
                signature = inspect.signature(factory)
                required = [
                    param
                    for param in signature.parameters.values()
                    if param.kind
                    in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
                    and param.default is inspect.Parameter.empty
                ]
            except (TypeError, ValueError):
                required = []
            if required:
                return factory(self.runtime)
            return factory()
        runtime = self.runtime
        if hasattr(runtime, "provider"):
            return runtime.provider()
        if hasattr(runtime, "chat"):
            return runtime
        raise EmbeddedRuntimeError("the embedded model provider is not available")

    def _prepare_chat_provider(self, *, heavy: bool = False) -> Any:
        """Build a provider without starting embedded before external routing."""
        if not self._external_routing_active():
            self._ensure_runtime(allow_injected=True)
        provider = self._chat_provider(heavy=heavy)
        if not (hasattr(provider, "chat") or callable(provider)):
            raise EmbeddedRuntimeError("the local model provider cannot answer chat")
        return provider

    def _remember_chat_source(self, provider: Any = None) -> Dict[str, Any]:
        source: Any = None
        metadata: Optional[Dict[str, Any]] = None
        if provider is not None:
            try:
                last = getattr(provider, "last_result", None)
            except Exception:  # noqa: BLE001 - optional source details
                last = None
            if isinstance(last, Mapping):
                metadata = {}
                for key in ("source", "mode", "fallback", "peer_enabled", "note", "error"):
                    if key in last:
                        metadata[key] = copy.deepcopy(last[key])
                source = metadata.get("source")
            if not isinstance(source, Mapping):
                try:
                    raw = getattr(provider, "last_source", None)
                except Exception:  # noqa: BLE001
                    raw = None
                if isinstance(raw, Mapping):
                    source = raw
        if isinstance(source, Mapping):
            clean_source = {
                key: copy.deepcopy(source[key])
                for key in ("kind", "name", "endpoint_safe")
                if key in source
            }
            self._last_chat_source = clean_source or None
        if metadata is not None and isinstance(self._last_chat_source, Mapping):
            metadata["source"] = copy.deepcopy(self._last_chat_source)
        return metadata or {}

    def _fit_card_payload(self) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        try:
            card = load_fit_card(self.root)
        except Exception:  # noqa: BLE001 - optional saved proof
            card = None
        return fit_card_summary(card), card

    def _clear_fit_card(self) -> bool:
        try:
            path = fit_card_path(self.root)
            if path.is_file() and not is_link_like(path):
                path.unlink()
                return True
        except (OSError, ValueError):
            pass
        return False

    def _workbench(self, provider: Any = None) -> CodingWorkbench:
        return CodingWorkbench(
            self.root,
            provider=provider,
            check_runner=self.coding_check_runner,
            clock=self.clock,
            library_dir=str(getattr(self.config, "library_dir", "") or "offgrid-library"),
        )

    def _manual_sources_for_topic(
        self, topic_id: Optional[str], topic_title: Optional[str]
    ) -> List[Dict[str, str]]:
        query = str(topic_title or topic_id or "").strip()
        if not query:
            return []
        try:
            hits = self.library.search_manuals(query, limit=3)
        except Exception:  # noqa: BLE001 - citations are optional
            return []
        sources: List[Dict[str, str]] = []
        for hit in hits if isinstance(hits, list) else []:
            if not isinstance(hit, Mapping):
                continue
            title = str(hit.get("title") or "Imported manual").strip()[:100]
            citation = str(hit.get("citation") or "").strip()[:80]
            snippet = " ".join(str(hit.get("snippet") or "").split())[:180]
            label = title + (f" ({citation})" if citation else "")
            detail = (f"{citation}: " if citation else "") + snippet
            if not label.strip():
                continue
            sources.append({"title": label[:140], "detail": detail.strip()[:220]})
            if len(sources) >= 3:
                break
        return sources

    def _field_mode_payload(self) -> Dict[str, Any]:
        reviewed_at = effective_field_reviewed_at(self.root)
        overview = field_mode_overview(self.root, self.field_speech, self.clock)
        out = copy.deepcopy(overview) if isinstance(overview, dict) else {}
        out["ok"] = True
        out["power"] = self._power_decision()
        out["reviews"] = {
            "reviewed_at": saved_field_review(self.root),
            "effective_reviewed_at": reviewed_at,
            "static_reviewed_at": "2026-12-01",
        }
        try:
            out["freshness"] = field_content_freshness(self.clock, reviewed_at)
        except Exception:  # noqa: BLE001 - overview freshness is optional metadata
            pass
        # Full card and checklist text lets the page show help even when no
        # local speech engine is installed.  Speech is only for reading aloud.
        try:
            cards = []
            for card in emergency_cards():
                item = copy.deepcopy(card)
                item["text"] = card_plain_text(card["id"])
                item["reviewed_at"] = reviewed_at
                cards.append(item)
            if cards:
                out["cards"] = cards
            checklists = []
            for item in field_checklists(self.root):
                copied = copy.deepcopy(item)
                copied["text"] = checklist_plain_text(item["id"], self.root)
                copied["reviewed_at"] = reviewed_at
                checklists.append(copied)
            if checklists:
                out["checklists"] = checklists
        except Exception:  # noqa: BLE001 - summaries still render
            pass
        return out

    def _get_library_manual_read(self, query: Optional[str]) -> Dict[str, Any]:
        params = _single_query_params(query)
        allowed = {"id", "offset", "limit"}
        unknown = sorted(set(params) - allowed)
        if unknown:
            raise RequestError("unknown query parameter: " + ", ".join(unknown))
        ident = params.get("id")
        if not isinstance(ident, str) or not ident.strip():
            raise RequestError("id is required")
        start = _bounded_integer(params.get("offset"), "offset", 1, 1, 10_000_000)
        count = _bounded_integer(params.get("limit"), "limit", 200, 1, 2000)
        result = self.library.read_manual(ident.strip(), offset=start, limit=count)
        out = copy.deepcopy(result)
        out["ok"] = True
        return out

    def _attach_due_reviews(self, progress: Any) -> None:
        if not isinstance(progress, dict):
            return
        try:
            due = self.learning.due_reviews()
        except Exception:  # noqa: BLE001 - due reviews are optional metadata
            return
        if isinstance(due, list):
            progress["due_reviews"] = due
            progress["due_count"] = len(due)

    def _learning_progress(self) -> Dict[str, Any]:
        progress = self.learning.progress()
        if not isinstance(progress, dict):
            progress = {}
        progress = copy.deepcopy(progress)
        self._attach_due_reviews(progress)
        return progress

    def _public_profile(
        self,
        profile: Mapping[str, Any],
        learning_profile: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        out = copy.deepcopy(dict(profile))
        prefs = out.get("preferences")
        if not isinstance(prefs, dict):
            prefs = {}
        # The learning profile is the single owner of shared learning
        # preferences.  Overlay it on every read so /api/system and
        # /api/overview cannot drift from /api/learning.
        if isinstance(learning_profile, Mapping) and learning_profile and bool(profile.get("completed", False)):
            if isinstance(learning_profile.get("goals"), list):
                prefs["goals"] = [
                    str(goal).strip().lower()
                    for goal in learning_profile["goals"]
                    if str(goal).strip()
                ]
            if isinstance(learning_profile.get("topics"), list):
                prefs["topics"] = [
                    str(topic).strip()
                    for topic in learning_profile["topics"]
                    if str(topic).strip()
                ]
            if isinstance(learning_profile.get("custom_topics"), list):
                titles: List[str] = []
                for item in learning_profile["custom_topics"]:
                    title = (
                        str(item.get("title") or "").strip()
                        if isinstance(item, Mapping)
                        else str(item or "").strip()
                    )
                    if title:
                        titles.append(title)
                prefs["custom_topics"] = titles
            if learning_profile.get("order_mode") in ("recommended", "user"):
                prefs["order"] = str(learning_profile["order_mode"])
            learning_experience = str(learning_profile.get("experience") or "").lower()
            if learning_experience in ("beginner", "some", "confident"):
                prefs["experience"] = {
                    "some": "intermediate",
                    "confident": "advanced",
                }.get(learning_experience, learning_experience)
            if isinstance(learning_profile.get("style"), str) and learning_profile["style"].strip():
                prefs["style"] = learning_profile["style"].strip().lower().replace("-", "_")
            minutes = learning_profile.get("session_minutes")
            if (
                isinstance(minutes, (int, float))
                and not isinstance(minutes, bool)
                and math.isfinite(float(minutes))
            ):
                prefs["session_minutes"] = max(5, min(180, int(minutes)))
            if isinstance(learning_profile.get("local_context"), str):
                prefs["local_context"] = learning_profile["local_context"]
            for key in LEARNING_ONLY_PREFERENCE_KEYS:
                if isinstance(learning_profile.get(key), str):
                    prefs[key] = learning_profile[key]
        experience = str(prefs.get("experience") or "beginner").lower()
        prefs["experience"] = {
            "intermediate": "some",
            "advanced": "experienced",
        }.get(experience, experience)
        style = str(prefs.get("style") or "mixed").lower()
        prefs["style"] = "hands-on" if style == "hands_on" else style
        order = str(prefs.get("order") or "recommended").lower()
        prefs["order_mode"] = order
        ordered: List[str] = []
        if isinstance(learning_profile, Mapping):
            raw_ordered = learning_profile.get("ordered_topic_ids")
            if isinstance(raw_ordered, list):
                ordered = [str(item) for item in raw_ordered if str(item).strip()]
        if not ordered and order == "user":
            raw_topics = prefs.get("topics")
            if isinstance(raw_topics, list):
                ordered = [str(item) for item in raw_topics if str(item).strip()]
        prefs["order"] = ordered
        prefs["order_ids"] = list(ordered)
        out["preferences"] = prefs
        return out

    def _profile_and_learning(self) -> Tuple[Dict[str, Any], Any, bool]:
        profile = self.profiles.load()
        first_run = not bool(profile.get("completed"))
        try:
            learning_profile = self.learning.profile()
        except Exception:  # noqa: BLE001 - onboarding still renders without it
            learning_profile = {}
        public = self._public_profile(profile, learning_profile)
        return public, learning_profile, first_run

    def _models_catalog(self, status: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
        try:
            source = status if isinstance(status, Mapping) else self.runtime.status()
        except Exception:  # noqa: BLE001
            return []
        if not isinstance(source, Mapping):
            return []
        models = source.get("models")
        if not isinstance(models, list):
            models = source.get("catalog")
        if not isinstance(models, list):
            return []
        safe: List[Dict[str, Any]] = []
        for row in models:
            if isinstance(row, Mapping):
                safe.append(copy.deepcopy(dict(row)))
        return safe

    def _topics(self, learning_profile: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
        custom: List[Dict[str, Any]] = []
        if isinstance(learning_profile, Mapping):
            raw = learning_profile.get("custom_topics")
            if isinstance(raw, list):
                custom = [item for item in raw if isinstance(item, dict)]
        try:
            return learning_content.all_topics(custom)
        except Exception:  # noqa: BLE001
            return []

    def _domains(self) -> List[Dict[str, Any]]:
        try:
            return learning_content.domains_summary()
        except Exception:  # noqa: BLE001
            return []

    def _security_actions(self) -> Any:
        if self._security_actions_instance is None:
            self._security_actions_instance = SecurityActions(
                self.root,
                config=self.config,
                clock=self.clock,
                runtime=self.runtime,
            )
        return self._security_actions_instance

    def _security_autofix(self) -> Any:
        if self._security_autofix_instance is None:
            self._security_autofix_instance = SecurityAutofix(
                self.root,
                self.security,
                self._security_actions(),
                provider_factory=self._workbench_ai_provider,
                on_provider=self._remember_chat_source,
                clock=self.clock,
            )
        return self._security_autofix_instance

    def _security_last_autofix(self) -> Dict[str, Any]:
        try:
            report = self._security_autofix().last_report()
        except Exception:  # noqa: BLE001 - optional saved report
            return {}
        return report if isinstance(report, dict) else {}

    def _security_autofix_history(self) -> List[Dict[str, Any]]:
        try:
            runs = self._security_autofix().history(10)
        except Exception:  # noqa: BLE001 - optional saved history
            return []
        return runs if isinstance(runs, list) else []

    def _security_summary(self) -> Dict[str, Any]:
        try:
            if hasattr(self.security, "review"):
                report = self.security.review(run_network=False)
                if isinstance(report, dict):
                    overall = str(report.get("overall") or "warn")
                    counts = report.get("counts") if isinstance(report.get("counts"), dict) else {}
                    summary = (
                        f"security {overall}: {counts.get('fail', 0)} fail, "
                        f"{counts.get('warn', 0)} warn, {counts.get('pass', 0)} pass"
                    )
                    return {"overall": overall, "summary": summary}
            if hasattr(self.security, "summary"):
                text = str(self.security.summary() or "")
                words = text.split()
                overall = words[1] if len(words) > 1 and words[0] == "security" else "warn"
                return {"overall": overall, "summary": text[:240]}
        except Exception:  # noqa: BLE001
            pass
        return {"overall": "warn", "summary": "local security checks unavailable"}

    @staticmethod
    def _activity_seconds(value: Any) -> float:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            number = float(value)
            return number if math.isfinite(number) else 0.0
        parsed = parse_iso_stamp(value)
        return parsed if parsed is not None else 0.0

    def _legacy_activity(self, limit: int = 8) -> List[Dict[str, Any]]:
        try:
            count = max(1, min(int(limit), 20))
        except (TypeError, ValueError):
            count = 8
        out = self._security_events_activity(count)
        try:
            meta = self._backup_meta()
            if meta.get("last_backup_at"):
                name = str(meta.get("last_backup_name") or "Local backup")
                out.append(
                    {
                        "kind": "backup",
                        "title": "Backup created",
                        "detail": name[:160],
                        "at": meta.get("last_backup_at"),
                    }
                )
        except Exception:  # noqa: BLE001 - optional
            pass
        for run in self._security_autofix_history()[:count]:
            if not isinstance(run, dict):
                continue
            title = "AI security fix" if run.get("ai_used") else "Security fix"
            detail = str(
                run.get("message") or run.get("summary") or "Security fix run"
            )
            out.append(
                {
                    "kind": "fix",
                    "title": title,
                    "detail": detail[:240],
                    "at": run.get("finished_at"),
                }
            )
        try:
            lock = self.private_lock.status()
            if isinstance(lock, dict) and lock.get("last_locked_at"):
                reason = str(lock.get("last_lock_reason") or "manual")
                out.append(
                    {
                        "kind": "lock",
                        "title": "Private lock engaged",
                        "detail": LOCK_ACTIVITY_LABELS.get(
                            reason, reason.replace("_", " ")
                        )[:120],
                        "at": lock.get("last_locked_at"),
                    }
                )
        except Exception:  # noqa: BLE001 - optional
            pass
        try:
            reviewed = saved_field_review(self.root)
            if reviewed:
                out.append(
                    {
                        "kind": "field",
                        "title": "Field guidance reviewed",
                        "detail": "Review date saved",
                        "at": reviewed + "T12:00:00Z",
                    }
                )
        except Exception:  # noqa: BLE001 - optional
            pass
        out.sort(
            key=lambda item: self._activity_seconds(item.get("at")), reverse=True
        )
        return out[:count]

    def _security_events_activity(self, count: int) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        try:
            events = self.security.events(count)
        except Exception:  # noqa: BLE001 - optional
            return out
        if not isinstance(events, list):
            return out
        for item in reversed(events[-count:]):
            if isinstance(item, dict):
                out.append(
                    {
                        "kind": "security",
                        "title": str(item.get("title") or item.get("kind") or "Activity")[:160],
                        "detail": str(item.get("detail") or "")[:240],
                        "at": item.get("at"),
                    }
                )
        return out

    @staticmethod
    def _activity_key(item: Mapping[str, Any]) -> Tuple[str, str, str]:
        return (
            str(item.get("kind")),
            str(item.get("title")),
            str(item.get("detail")),
        )

    @staticmethod
    def _security_activity_detail(result: Mapping[str, Any], fallback: str = "") -> str:
        raw_action = result.get("action_id") or result.get("action")
        action = str(raw_action).strip() if isinstance(raw_action, str) else ""
        if not action:
            action = str(fallback or "").strip()
        detail = str(result.get("detail") or "").strip()
        if action and detail:
            return f"{action}: {detail}"
        return detail or action or "Security action finished"

    def _recent_activity(self, limit: int = 8) -> List[Dict[str, Any]]:
        try:
            count = max(1, min(int(limit), 20))
        except (TypeError, ValueError):
            count = 8
        out: List[Dict[str, Any]] = []
        try:
            for item in self._activity_log().recent(count):
                out.append(
                    {
                        "kind": str(item.get("kind") or "security"),
                        "title": str(item.get("title") or "Activity")[:160],
                        "detail": str(item.get("detail") or "")[:240],
                        "at": item.get("at"),
                    }
                )
        except Exception:  # noqa: BLE001 - optional
            out = []
        if out:
            seen = {self._activity_key(item) for item in out}
            for item in self._legacy_activity(count * 2):
                key = self._activity_key(item)
                if key in seen:
                    continue
                seen.add(key)
                out.append(item)
        else:
            out = self._legacy_activity(count)
        out.sort(
            key=lambda item: self._activity_seconds(item.get("at")), reverse=True
        )
        return out[:count]

    def _learning_state_snapshot(self) -> Optional[Dict[str, Any]]:
        store = getattr(self.learning, "store", None)
        if store is None or not hasattr(store, "load") or not hasattr(store, "save"):
            return None
        try:
            return copy.deepcopy(store.load())
        except Exception:  # noqa: BLE001 - optional rollback support
            return None

    def _restore_learning_state(self, snapshot: Optional[Dict[str, Any]]) -> None:
        if snapshot is None:
            return
        store = getattr(self.learning, "store", None)
        if store is None or not hasattr(store, "save"):
            return
        try:
            store.save(snapshot)
        except Exception:  # noqa: BLE001 - best-effort rollback
            pass

    def _sync_system_from_learning(self, learning_profile: Mapping[str, Any]) -> None:
        try:
            current = self.profiles.load()
        except Exception:
            return
        if not current.get("completed"):
            # First-run setup writes both stores together; nothing to sync yet.
            return
        clean = _system_preferences_from_learning(learning_profile)
        self.profiles.update({"preferences": clean})

    def _backup_meta_path(self) -> Path:
        return self.root / ".offgrid" / "command-center" / BACKUP_META_FILENAME

    def _backup_meta(self) -> Dict[str, Any]:
        path = self._backup_meta_path()
        for guard in (self.root / ".offgrid", path.parent):
            try:
                if is_link_like(guard) or (guard.exists() and not guard.is_dir()):
                    return {}
            except OSError:
                return {}
        try:
            if is_link_like(path) or not path.is_file():
                return {}
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            return {}
        if not isinstance(raw, Mapping):
            return {}
        meta: Dict[str, Any] = {
            "last_backup_at": str(raw.get("last_backup_at") or "")[:40],
            "last_backup_name": str(raw.get("last_backup_name") or "")[:160],
        }
        saved_snapshot = raw.get("snapshot")
        if isinstance(saved_snapshot, Mapping):
            normalized = snapshot_metadata(saved_snapshot)
            if normalized:
                meta["snapshot"] = normalized
        return meta

    def _record_backup_meta(
        self, created: Path, snapshot: Optional[Mapping[str, Any]] = None
    ) -> None:
        with self.private_lock.guard():
            if self.private_lock.is_locked():
                return
            path = self._backup_meta_path()
            try:
                for guard in (self.root / ".offgrid", path.parent):
                    if is_link_like(guard) or (guard.exists() and not guard.is_dir()):
                        return
                ensure_private_dir(path.parent)
                payload: Dict[str, Any] = {
                    "last_backup_at": self._chat_timestamp(),
                    "last_backup_name": str(created.name or "backup")[:160],
                }
                if isinstance(snapshot, Mapping):
                    normalized = snapshot_metadata(snapshot)
                    if normalized:
                        payload["snapshot"] = normalized
                write_private_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
                harden_file(path)
            except Exception:  # noqa: BLE001 - backup status is a convenience only
                pass

    def _system_housekeeping(self) -> Dict[str, Any]:
        models: List[Dict[str, Any]] = []
        try:
            catalog = self._models_catalog()
        except Exception:  # noqa: BLE001
            catalog = []
        for row in catalog if isinstance(catalog, list) else []:
            if not isinstance(row, Mapping):
                continue
            key = str(row.get("key") or row.get("model_key") or "")
            if not key:
                continue
            gb_value = row.get("gb")
            size_bytes = row.get("size_bytes")
            if not isinstance(size_bytes, (int, float)) or isinstance(size_bytes, bool):
                try:
                    size_bytes = int(float(gb_value) * (1024 ** 3)) if gb_value is not None else 0
                except (TypeError, ValueError):
                    size_bytes = 0
            models.append(
                {
                    "key": key,
                    "title": str(row.get("label") or row.get("title") or key),
                    "gb": gb_value,
                    "size_bytes": max(0, int(size_bytes)),
                    "downloaded": bool(row.get("provisioned") or row.get("downloaded")),
                    "fits_limits": bool(row.get("fits_limits", True)),
                    "note": str(row.get("note") or "")[:200],
                }
            )
        meta = self._backup_meta()
        return {
            "models": models,
            "last_backup_at": meta.get("last_backup_at") or "",
            "last_backup_name": meta.get("last_backup_name") or "",
        }

    def _system_payload(self, profile: Mapping[str, Any], first_run: bool) -> Dict[str, Any]:
        try:
            learning_profile = self.learning.profile()
        except Exception:  # noqa: BLE001 - system settings stay readable
            learning_profile = {}
        public = self._public_profile(profile, learning_profile)
        return {
            "ok": True,
            "measured": copy.deepcopy(profile.get("measured") or {}),
            "limits": copy.deepcopy(profile.get("limits") or {}),
            "preferences": copy.deepcopy(public.get("preferences") or {}),
            "profile": public,
            "first_run": bool(first_run),
            "housekeeping": self._system_housekeeping(),
            "model": self._runtime_status_safe(),
        }

    def _global_search_payload(self, query: Optional[str]) -> Dict[str, Any]:
        params = _single_query_params(query)
        unknown = sorted(set(params) - {"q", "limit"})
        if unknown:
            raise RequestError("unknown search query parameter: " + ", ".join(unknown))
        text = _required_text(params.get("q"), "q", 200)
        limit = _bounded_integer(params.get("limit"), "limit", 5, 1, 20)
        needle = text.casefold()
        try:
            public_only = bool(self.private_lock.is_locked())
        except Exception:  # noqa: BLE001 - a bad lock state hides private groups
            public_only = True
        groups: Dict[str, List[Dict[str, Any]]] = {
            "topics": [],
            "lessons": [],
            "manuals": [],
            "notes": [],
            "field": [],
        }

        def matches(*values: Any) -> bool:
            return any(needle in str(value or "").casefold() for value in values)

        try:
            profile = self.learning.profile()
            for topic in self._topics(profile):
                if not isinstance(topic, dict) or topic.get("archived"):
                    continue
                raw_keywords = topic.get("keywords")
                keyword_text = " ".join(str(item) for item in raw_keywords) if isinstance(raw_keywords, list) else str(raw_keywords or "")
                if not matches(topic.get("title"), topic.get("summary"), topic.get("domain"), keyword_text):
                    continue
                ident = str(topic.get("id") or "")
                groups["topics"].append(
                    {
                        "kind": "topic",
                        "id": ident,
                        "topic_id": ident,
                        "title": str(topic.get("title") or ident),
                        "subtitle": str(topic.get("domain") or "topic") + " · topic",
                        "view": "learn",
                    }
                )
                if len(groups["topics"]) >= limit:
                    break
        except Exception:  # noqa: BLE001 - one group cannot break search
            pass
        try:
            plan = self.learning.plan(limit=200)
            for row in plan if isinstance(plan, list) else []:
                if not isinstance(row, dict):
                    continue
                raw_reasons = row.get("reasons")
                reason_text = " ".join(str(item) for item in raw_reasons) if isinstance(raw_reasons, list) else str(raw_reasons or "")
                if not matches(row.get("title"), row.get("topic_id"), row.get("domain"), reason_text):
                    continue
                ident = str(row.get("topic_id") or row.get("id") or "")
                groups["lessons"].append(
                    {
                        "kind": "lesson",
                        "id": ident,
                        "topic_id": ident,
                        "title": str(row.get("title") or ident),
                        "subtitle": str(row.get("domain") or "lesson") + " · lesson",
                        "view": "learn",
                    }
                )
                if len(groups["lessons"]) >= limit:
                    break
        except Exception:  # noqa: BLE001
            pass
        if not public_only:
            try:
                hits = self.library.search_manuals(text, limit=limit)
                for hit in hits if isinstance(hits, list) else []:
                    if not isinstance(hit, dict):
                        continue
                    ident = str(hit.get("id") or hit.get("manual_id") or "")
                    snippet = str(hit.get("snippet") or hit.get("citation") or "")[:180]
                    groups["manuals"].append(
                        {
                            "kind": "manual",
                            "id": ident,
                            "manual_id": ident,
                            "title": str(hit.get("title") or "Imported manual"),
                            "subtitle": snippet or "Imported manual",
                            "view": "library",
                        }
                    )
            except Exception:  # noqa: BLE001
                pass
            try:
                lister = getattr(self.library, "list_notes", None)
                notes = lister() if callable(lister) else []
                for note in notes if isinstance(notes, list) else []:
                    if not isinstance(note, dict):
                        continue
                    raw_tags = note.get("tags")
                    tag_text = " ".join(str(item) for item in raw_tags) if isinstance(raw_tags, list) else str(raw_tags or "")
                    if not matches(note.get("title"), note.get("preview"), tag_text):
                        continue
                    groups["notes"].append(
                        {
                            "kind": "note",
                            "id": str(note.get("path") or ""),
                            "path": str(note.get("path") or ""),
                            "title": str(note.get("title") or "Note"),
                            "subtitle": str(note.get("preview") or "Local note")[:160],
                            "view": "library",
                        }
                    )
                    if len(groups["notes"]) >= limit:
                        break
            except Exception:  # noqa: BLE001
                pass
        try:
            field_data = self._field_mode_payload()
            for label, key in (("Emergency card", "cards"), ("Checklist", "checklists")):
                rows = field_data.get(key) if isinstance(field_data, dict) else []
                for row in rows if isinstance(rows, list) else []:
                    if not isinstance(row, dict):
                        continue
                    if not matches(row.get("title"), row.get("summary"), row.get("text")):
                        continue
                    ident = str(row.get("id") or "")
                    groups["field"].append(
                        {
                            "kind": "field",
                            "id": ident,
                            "title": str(row.get("title") or label),
                            "subtitle": label + " · " + str(row.get("summary") or "")[:120],
                            "view": "field",
                        }
                    )
                    if len(groups["field"]) >= limit:
                        break
        except Exception:  # noqa: BLE001
            pass
        total = sum(len(rows) for rows in groups.values())
        out: Dict[str, Any] = {
            "ok": True,
            "query": text,
            "total": total,
            "groups": groups,
            "public_only": public_only,
        }
        if public_only:
            out["notice"] = "Private notes and manuals are hidden while locked."
        return out

    def _learning_payload(self) -> Dict[str, Any]:
        profile = self.learning.profile()
        progress = self._learning_progress()
        try:
            plan = self.learning.plan(limit=200)
        except Exception:  # noqa: BLE001
            plan = []
        if isinstance(plan, list):
            for row in plan:
                if isinstance(row, dict):
                    row.setdefault("due", row.get("status") == "review_due")
        active = self.learning.active_lesson()
        try:
            questions = self.learning.onboarding_questions()
        except Exception:  # noqa: BLE001
            questions = []
        learning_topics = self._topics(profile)
        try:
            project = self.learning.project_overview()
        except Exception:  # noqa: BLE001 - optional project details
            project = {}
        try:
            project_templates = self.learning.project_templates()
        except Exception:  # noqa: BLE001
            project_templates = []
        try:
            review_schedule = self.learning.review_schedule(limit=50)
        except Exception:  # noqa: BLE001
            review_schedule = []
        try:
            game_templates = self.learning.game_templates()
        except Exception:  # noqa: BLE001
            game_templates = []
        try:
            personality = self.learning.personality()
        except Exception:  # noqa: BLE001
            personality = {}
        recommendation = self._learning_recommendation()
        try:
            topic_progress = self.learning.topic_progress_report()
        except Exception:  # noqa: BLE001 - progress page is optional
            topic_progress = []
        try:
            review_planner = self.learning.review_planner()
        except Exception:  # noqa: BLE001 - fall back to flat schedule
            review_planner = {"due": [], "upcoming": []}
        try:
            quick_start_options = self.learning.quick_start_options()
        except Exception:  # noqa: BLE001 - optional beginner shortcuts
            quick_start_options = []
        return {
            "ok": True,
            "profile": profile,
            "preferences": profile.get("preferences", profile) if isinstance(profile, dict) else {},
            "progress": progress,
            "quick_start_options": copy.deepcopy(quick_start_options)
            if isinstance(quick_start_options, list)
            else [],
            "plan": plan if isinstance(plan, list) else [],
            "domains": self._domains(),
            "topics": learning_topics,
            "onboarding_questions": questions if isinstance(questions, list) else [],
            "active_lesson": active,
            "project": copy.deepcopy(project) if isinstance(project, dict) else {},
            "project_templates": copy.deepcopy(project_templates)
            if isinstance(project_templates, list)
            else [],
            "review_schedule": copy.deepcopy(review_schedule)
            if isinstance(review_schedule, list)
            else [],
            "review_planner": copy.deepcopy(review_planner)
            if isinstance(review_planner, dict)
            else {"due": [], "upcoming": []},
            "topic_progress": copy.deepcopy(topic_progress)
            if isinstance(topic_progress, list)
            else [],
            "game_templates": copy.deepcopy(game_templates)
            if isinstance(game_templates, list)
            else [],
            "personality": copy.deepcopy(personality)
            if isinstance(personality, dict)
            else {},
            "recommendation": recommendation,
        }

    def _onboarding_payload(self) -> Dict[str, Any]:
        public, learning_profile, first_run = self._profile_and_learning()
        measured = copy.deepcopy(public.get("measured") or {})
        try:
            questions = onboarding_questions(measured)
        except Exception:  # noqa: BLE001
            questions = []
        try:
            learning_questions = self.learning.onboarding_questions()
        except Exception:  # noqa: BLE001
            learning_questions = []
        return {
            "ok": True,
            "first_run": bool(first_run),
            "measured": measured,
            "profile": public,
            "limits": copy.deepcopy(public.get("limits") or {}),
            "preferences": copy.deepcopy(public.get("preferences") or {}),
            "questions": questions if isinstance(questions, list) else [],
            "learning_questions": learning_questions if isinstance(learning_questions, list) else [],
            "domains": self._domains(),
            "topics": self._topics(learning_profile),
            "models": self._models_catalog(),
        }

    # ------------------------------------------------------------------
    # request lock hook and shared helper owners
    # ------------------------------------------------------------------
    _LOCKED_GET_PATHS = LOCKED_GET_PATHS
    # Whole route families that touch private notes, chats, or the library.
    # Prefix matching keeps future routes in these families locked too.
    _LOCKED_ROUTE_PREFIXES = LOCKED_ROUTE_PREFIXES
    _LOCKED_POST_PATHS = LOCKED_POST_PATHS

    @staticmethod
    def _locked_error() -> Tuple[int, Dict[str, Any]]:
        return 423, {
            "ok": False,
            "error": "Private notes and chats are locked. Unlock with your password to continue.",
            "code": 423,
            "locked": True,
        }

    @classmethod
    def _is_locked_route(cls, route: str, method: str) -> bool:
        return is_locked_route(route, method)

    def _check_lock_gate(self, route: str, method: str) -> Optional[Tuple[int, Dict[str, Any]]]:
        try:
            self.private_lock.maybe_auto_lock()
            # Status polls and lock actions must not count as user activity, or
            # polling would keep resetting the idle timer.
            if not (method == "GET" and route == "/api/lock/status"):
                self.private_lock.touch()
        except Exception:  # noqa: BLE001 - keep the app usable if the lock file is bad
            pass
        if self._is_locked_route(route, method):
            try:
                locked = bool(self.private_lock.is_locked())
            except Exception:  # noqa: BLE001 - a broken lock check must fail closed
                locked = True
            if locked:
                return self._locked_error()
        return None

    def _cancel_active_chat_jobs(self) -> None:
        with self._chat_cancel_lock:
            for event in self._chat_cancel_events.values():
                try:
                    event.set()
                except Exception:  # noqa: BLE001 - best effort channel wake
                    pass

    def _handle_private_lock(self) -> None:
        self._cancel_active_chat_jobs()
        try:
            status = self.private_lock.status()
            reason = str(status.get("last_lock_reason") or "manual")
            self._activity_log_record(
                "lock",
                "Private lock engaged",
                LOCK_ACTIVITY_LABELS.get(reason, reason.replace("_", " ")),
                at=status.get("last_locked_at") or None,
            )
        except Exception:  # noqa: BLE001 - a lock callback must not block locking
            pass

    def _backup_schedule(self) -> BackupSchedule:
        if self._backup_schedule_instance is None:
            self._backup_schedule_instance = BackupSchedule(self.root, clock=self.clock)
        return self._backup_schedule_instance

    def _activity_log(self) -> ActivityLog:
        if self._activity_log_instance is None:
            with self._activity_lock:
                if self._activity_log_instance is None:
                    self._activity_log_instance = ActivityLog(self.root, clock=self.clock)
        return self._activity_log_instance

    def _activity_log_record(
        self, kind: str, title: str, detail: str = "", *, at: Any = None
    ) -> None:
        try:
            self._activity_log().record(kind, title, detail, at=at)
        except Exception:  # noqa: BLE001 - activity history is a convenience only
            pass

    def _backup_verification_summary(self) -> Dict[str, Any]:
        try:
            status = self._backup_schedule().status()
        except Exception:  # noqa: BLE001 - overview stays usable
            return {}
        return {
            "warning": str(status.get("verification_warning") or "").strip()[:240],
            "stale": bool(status.get("verification_stale")),
            "verify_after_days": int(status.get("verify_after_days") or 0),
            "folder": str(status.get("folder") or "")[:400],
        }

    def _field_presets(self) -> FieldPacketPresetStore:
        if self._field_presets_instance is None:
            self._field_presets_instance = FieldPacketPresetStore(self.root, clock=self.clock)
        return self._field_presets_instance

    # ------------------------------------------------------------------
    # GET routing
    # ------------------------------------------------------------------
    def handle_get(self, path: str, query: Optional[str] = None) -> Tuple[int, Dict[str, Any]]:
        split = urllib.parse.urlsplit(str(path or ""))
        route = split.path or "/"
        if query is None:
            query = split.query
        if route != "/health" and route not in ALLOWED_GET_PATHS:
            return self._error(404, "not found")
        lock_denied = self._check_lock_gate(route, "GET")
        if lock_denied is not None:
            return lock_denied
        try:
            if route == "/health":
                return 200, {
                    "ok": True,
                    "status": "ok",
                    "app": "OffGrid Command Center",
                    "version": 1,
                }
            if route == "/api/overview":
                return 200, self._overview()
            if route == "/api/onboarding":
                return 200, self._onboarding_payload()
            if route == "/api/system":
                profile = self.profiles.load()
                first_run = not bool(profile.get("completed"))
                return 200, self._system_payload(profile, first_run)
            if route == "/api/model":
                return 200, self._runtime_status()
            if route == "/api/model/provision/status":
                return 200, self._model_provision_status_payload()
            if route == "/api/model/proof":
                summary, card = self._fit_card_payload()
                return 200, {"ok": True, "fit_card": summary, "card": card}
            if route == "/api/model/peers":
                return 200, self._peer_status_payload()
            if route == "/api/chat/history":
                return 200, self._chat_history_payload()
            if route == "/api/chat/threads":
                return 200, self._chat_threads_payload()
            if route == "/api/trash":
                items = self._trash_store().list()
                return 200, {
                    "ok": True,
                    "items": items,
                    "count": len(items),
                    "retention_days": TRASH_RETENTION_DAYS,
                }
            if route == "/api/trash/preview":
                return 200, self._trash_preview_payload(query)
            if route == "/api/library/notes/drafts":
                return 200, self._library_note_drafts_payload(query)
            if route == "/api/library/notes/undo":
                return 200, self._library_note_undo_payload(query)
            if route == "/api/search":
                return 200, self._global_search_payload(query)
            if route == "/api/learning":
                return 200, self._learning_payload()
            if route == "/api/learning/progress":
                progress = self._learning_progress()
                return 200, {"ok": True, "progress": progress, **progress}
            if route == "/api/learning/export":
                data = self.learning.export_data()
                if not isinstance(data, dict):
                    data = {}
                out = copy.deepcopy(data)
                out["chat_history"] = self._chat_history_payload()["messages"]
                out["ok"] = True
                return 200, out
            if route == "/api/security":
                return 200, self._security_payload()
            if route == "/api/drones":
                return 200, self._drones_payload()
            if route == "/api/drones/autopilot/run":
                return 200, self._get_drone_autopilot_run(query)
            if route == "/api/library":
                overview = self.library.overview()
                if not isinstance(overview, dict):
                    overview = {}
                out = copy.deepcopy(overview)
                try:
                    note_lister = getattr(self.library, "list_notes", None)
                    notes = note_lister() if callable(note_lister) else []
                    out["notes"] = copy.deepcopy(notes) if isinstance(notes, list) else []
                except Exception as exc:  # noqa: BLE001 - keep the library usable
                    out["notes"] = []
                    out["notes_error"] = _safe_message(exc, 200)
                out["ok"] = True
                return 200, out
            if route == "/api/library/manuals/read":
                return 200, self._get_library_manual_read(query)
            if route == "/api/field-mode":
                return 200, self._field_mode_payload()
            if route == "/api/field-mode/presets":
                presets = self._field_presets().list()
                return 200, {"ok": True, "presets": presets, "count": len(presets)}
            if route == "/api/coding":
                overview = self.coding.overview()
                if not isinstance(overview, dict):
                    overview = {}
                out = copy.deepcopy(overview)
                try:
                    out["workbench"] = self._workbench().overview()
                except Exception as exc:  # noqa: BLE001 - workbench status is optional
                    out["workbench_error"] = _safe_message(exc)
                out["ok"] = True
                return 200, out
            if route == "/api/coding/git":
                return 200, self._coding_git_payload(query)
            if route == "/api/system/readiness":
                report = build_readiness_report(self, clock=self.clock)
                return 200, report
            if route == "/api/whats-new":
                params = urllib.parse.parse_qs(
                    query or "", keep_blank_values=True
                )
                version = str((params.get("version") or [""])[0] or "").strip() or None
                raw_limit = str((params.get("limit") or ["3"])[0] or "3").strip()
                try:
                    limit = int(raw_limit)
                except (TypeError, ValueError):
                    limit = 0
                payload = dict(recent_changes(version=version, limit=limit))
                if payload.get("source"):
                    payload["source"] = (
                        Path(str(payload["source"])).name or "CHANGELOG.md"
                    )
                return 200, payload
            if route == "/api/privacy":
                return 200, build_storage_report(self, clock=self.clock)
            if route == "/api/backup/status":
                return 200, self._backup_status_payload()
            if route == "/api/backup/schedule":
                return 200, self._backup_schedule().status()
            if route == "/api/lock/status":
                try:
                    self.private_lock.maybe_auto_lock()
                except Exception:  # noqa: BLE001 - status stays available
                    pass
                return 200, self.private_lock.status()
            if route == "/api/model/health":
                return 200, self._model_health_payload()
            if route == "/api/model/chat/stream":
                return self._get_model_chat_stream(query)
            if route == "/api/hub":
                overview = self.hub.overview()
                if not isinstance(overview, dict):
                    overview = {}
                out = copy.deepcopy(overview)
                out["ok"] = True
                return 200, out
        except BaseException as exc:  # noqa: BLE001 - converted to safe JSON errors
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            return self._map_exception(exc)
        return self._error(404, "not found")

    def _overview(self) -> Dict[str, Any]:
        profile, learning_profile, first_run = self._profile_and_learning()
        try:
            learning_profile_now = self.learning.profile()
        except Exception:  # noqa: BLE001
            learning_profile_now = learning_profile
        learning = self._learning_payload()
        progress = learning.get("progress") or {}
        learning_summary = {
            "profile": learning.get("profile") or {},
            "progress": progress,
            "plan": (learning.get("plan") or [])[:20],
            "xp": progress.get("xp", 0),
            "level": progress.get("level", 1),
            "level_title": progress.get("level_title", ""),
            "streak_days": progress.get("streak_days", 0),
            "due_reviews": progress.get("due_reviews", []),
        }
        runtime = self._runtime_status_safe()
        security = self._security_summary()
        system = {
            "measured": copy.deepcopy(profile.get("measured") or {}),
            "limits": copy.deepcopy(profile.get("limits") or {}),
            "preferences": copy.deepcopy(profile.get("preferences") or {}),
        }
        topics_count = len(self._topics(learning_profile_now))
        fit_summary, _card = self._fit_card_payload()
        try:
            manuals_count = len(self.library.list_manuals())
        except Exception:  # noqa: BLE001 - overview stays usable
            manuals_count = 0
        project_summary: Dict[str, Any] = {}
        try:
            raw_project = self.learning.project_overview()
            if isinstance(raw_project, dict):
                project_summary = {
                    "project": raw_project.get("stored_project") or "",
                    "template": raw_project.get("stored_template") or "",
                    "completed": raw_project.get("completed", 0),
                    "total": raw_project.get("total", 0),
                    "next_topic": copy.deepcopy(raw_project.get("next_topic")),
                }
        except Exception:  # noqa: BLE001
            project_summary = {}
        guard = runtime.get("guard") if isinstance(runtime.get("guard"), dict) else None
        learning_summary["project"] = copy.deepcopy(project_summary)
        active_summary: Optional[Dict[str, Any]] = None
        try:
            active = self.learning.active_lesson()
            if isinstance(active, dict) and active.get("lesson") and not active.get("completed"):
                active_lesson = active.get("lesson") if isinstance(active.get("lesson"), dict) else {}
                steps = active_lesson.get("steps") if isinstance(active_lesson.get("steps"), list) else []
                total_steps = len(steps) + (1 if isinstance(active_lesson.get("final_challenge"), dict) else 0)
                answers = active.get("answers") if isinstance(active.get("answers"), dict) else {}
                step_index = 0
                while step_index < total_steps:
                    answer = answers.get(str(step_index))
                    if isinstance(answer, dict) and answer.get("correct"):
                        step_index += 1
                    else:
                        break
                next_prompt = ""
                if step_index < len(steps) and isinstance(steps[step_index], dict):
                    next_prompt = str(steps[step_index].get("prompt") or "")[:180]
                elif step_index < total_steps:
                    next_prompt = str((active_lesson.get("final_challenge") or {}).get("prompt") or "")[:180]
                active_summary = {
                    "lesson_id": str(active.get("lesson_id") or active_lesson.get("lesson_id") or "@active"),
                    "topic_id": str(active.get("topic_id") or active_lesson.get("topic_id") or ""),
                    "title": str(active_lesson.get("title") or "Active lesson")[:160],
                    "step_index": min(step_index, max(0, total_steps - 1)),
                    "step_number": min(step_index + 1, max(1, total_steps)),
                    "total_steps": total_steps,
                    "next_prompt": next_prompt,
                }
        except Exception:  # noqa: BLE001 - overview stays usable
            active_summary = None
        learning_summary["active_lesson"] = active_summary
        return {
            "ok": True,
            "first_run": bool(first_run),
            "profile": profile,
            "system": system,
            "runtime": runtime,
            "model": runtime,
            "learning": learning_summary,
            "security_summary": security,
            "fit_card": fit_summary,
            "guard": copy.deepcopy(guard) if isinstance(guard, dict) else None,
            "manuals_count": manuals_count,
            "project": project_summary,
            "sections": {
                "learning": {"ready": True, "topics": topics_count},
                "security": {"ready": True},
                "drones": {"ready": True},
                "library": {"ready": True, "manuals": manuals_count},
                "coding": {"ready": True},
                "hub": {"ready": True},
            },
            "backup_verification": self._backup_verification_summary(),
            "activity": self._recent_activity(),
        }

    def _security_payload(self) -> Dict[str, Any]:
        report = self.security.review(run_network=True)
        if not isinstance(report, dict):
            report = {"overall": "warn", "checks": [], "counts": {}}
        try:
            checklist = self.security.checklist(report)
        except Exception:  # noqa: BLE001
            checklist = []
        try:
            events = self.security.events(20)
        except Exception:  # noqa: BLE001
            events = []
        counts = report.get("counts") if isinstance(report.get("counts"), dict) else {}
        overall = str(report.get("overall") or "warn")
        summary = (
            f"security {overall}: {counts.get('fail', 0)} fail, "
            f"{counts.get('warn', 0)} warn, {counts.get('pass', 0)} pass"
        )
        actions_preview: Dict[str, Any] = {}
        actions_error = ""
        try:
            raw_preview = self._security_actions().preview()
            if isinstance(raw_preview, dict):
                actions_preview = copy.deepcopy(raw_preview)
        except Exception as exc:  # noqa: BLE001 - optional guided actions
            actions_error = _safe_message(exc, 200)
        return {
            "ok": True,
            "review": report,
            "status": report,
            "checklist": checklist if isinstance(checklist, list) else [],
            "events": events if isinstance(events, list) else [],
            "summary": summary,
            "actions": copy.deepcopy(actions_preview.get("actions") or [])
            if isinstance(actions_preview.get("actions"), list)
            else [],
            "actions_preview": actions_preview,
            "pending_undos": copy.deepcopy(actions_preview.get("undos") or [])
            if isinstance(actions_preview.get("undos"), list)
            else [],
            "action_log": copy.deepcopy(actions_preview.get("audit") or [])
            if isinstance(actions_preview.get("audit"), list)
            else [],
            "actions_error": actions_error,
            "autofix": self._security_last_autofix(),
            "autofix_history": self._security_autofix_history(),
            "autofix_actions": self._security_autofix().available_actions(
                report, actions_preview
            ),
            "has_issues": has_open_issues(report),
        }

    def _drones_payload(self) -> Dict[str, Any]:
        drones = self.drones.list_drones()
        missions = self.drones.missions()
        log = self.drones.mission_log(limit=50)
        drone_list = drones if isinstance(drones, list) else []
        try:
            views = self.drone_agents.views(
                [item for item in drone_list if isinstance(item, dict)]
            )
        except Exception:  # noqa: BLE001 - keep the drone list usable
            views = {}
        try:
            watch_views = self.drone_watches.views(
                [item for item in drone_list if isinstance(item, dict)]
            )
        except Exception:  # noqa: BLE001 - keep the drone list usable
            watch_views = {}
        merged_drones: List[Dict[str, Any]] = []
        for drone in drone_list:
            if not isinstance(drone, dict):
                continue
            item = copy.deepcopy(drone)
            view = views.get(str(drone.get("id") or ""), {})
            item["agent"] = copy.deepcopy(view.get("agent"))
            item["agent_memory_count"] = int(view.get("agent_memory_count") or 0)
            item["memories"] = copy.deepcopy(view.get("memories") or [])
            item["unreviewed_memories"] = int(view.get("unreviewed_memories") or 0)
            item["hails"] = copy.deepcopy(view.get("hails") or [])
            item["attachments"] = copy.deepcopy(view.get("attachments") or [])
            item["attachment_suggestions"] = copy.deepcopy(
                view.get("attachment_suggestions") or []
            )
            watch_view = watch_views.get(str(drone.get("id") or ""), {})
            item["watches"] = copy.deepcopy(watch_view.get("watches") or [])
            item["watch_alerts"] = copy.deepcopy(watch_view.get("watch_alerts") or [])
            merged_drones.append(item)
        telemetry: Dict[str, Any] = {}
        for drone in drone_list:
            if not isinstance(drone, dict) or not drone.get("id"):
                continue
            try:
                telemetry[str(drone["id"])] = self.drones.telemetry(drone["id"])
            except Exception:  # noqa: BLE001 - one bad record must not hide the rest
                continue
        try:
            catalog = self.drone_agents.catalog()
        except Exception:  # noqa: BLE001 - the catalog is static, keep the list usable
            catalog = {"styles": [], "kinds": [], "guides": []}
        try:
            swarm_views = self.drone_swarms.views()
        except Exception:  # noqa: BLE001 - keep the drone list usable
            swarm_views = []
        try:
            hub_data = self.hub_personas.views()
        except Exception:  # noqa: BLE001 - keep the drone list usable
            hub_data = {"hubs": [], "hub_catalog": [], "failovers": []}
        return {
            "ok": True,
            "drones": merged_drones,
            "missions": missions if isinstance(missions, list) else [],
            "log": log if isinstance(log, list) else [],
            "telemetry": telemetry,
            "agent_catalog": catalog,
            "watch_catalog": self.drone_watches.catalog(),
            "run": self.drone_runs.latest(),
            "run_active": self.drone_runs.active(),
            "swarms": swarm_views,
            "swarm_catalog": self.drone_swarms.catalog(),
            "hub_personas": hub_data.get("hubs", []),
            "hub_catalog": hub_data.get("hub_catalog", []),
            "failovers": hub_data.get("failovers", []),
        }

    def _get_drone_autopilot_run(self, query: Optional[str]) -> Dict[str, Any]:
        params = _single_query_params(query)
        allowed = {"run_id"}
        unknown = sorted(set(params) - allowed)
        if unknown:
            raise RequestError("unknown query parameter: " + ", ".join(unknown))
        run_id = params.get("run_id")
        clean = run_id.strip() if isinstance(run_id, str) and run_id.strip() else None
        run = self.drone_runs.status(clean) if clean else self.drone_runs.latest()
        return {"ok": True, "run": run, "active": self.drone_runs.active()}

    # ------------------------------------------------------------------
    # POST routing
    # ------------------------------------------------------------------
    def handle_post(
        self, path: str, body: Optional[Mapping[str, Any]] = None
    ) -> Tuple[int, Dict[str, Any]]:
        route = urllib.parse.urlsplit(str(path or "")).path or "/"
        if route not in ALLOWED_POST_PATHS:
            return self._error(404, "not found")
        if not isinstance(body, Mapping):
            return self._error(400, "request body must be a JSON object")
        lock_denied = self._check_lock_gate(route, "POST")
        if lock_denied is not None:
            return lock_denied
        payload = dict(body)
        handler = self._post_handlers().get(route)
        if handler is None:
            return self._error(404, "not found")
        return self._run_post_handler(route, handler, payload)

    def _post_handlers(self) -> Dict[str, Any]:
        cache = getattr(self, "_post_handlers_cache", None)
        if cache is None:
            cache = self._build_post_handlers()
            self._post_handlers_cache = cache
        return cache

    def _build_post_handlers(self) -> Dict[str, Any]:
        return {
            "/api/onboarding": self._post_onboarding,
            "/api/system": self._post_system,
            "/api/model/provision": self._post_model_provision,
            "/api/model/provision/start": self._post_model_provision_start,
            "/api/model/provision/cancel": self._post_model_provision_cancel,
            "/api/model/provision/cleanup": self._post_model_provision_cleanup,
            "/api/model/start": self._post_model_start,
            "/api/model/stop": self._post_model_stop,
            "/api/model/chat": self._post_model_chat,
            "/api/model/chat/stream": self._post_model_chat_stream,
            "/api/model/chat/cancel": self._post_model_chat_cancel,
            "/api/model/repair": self._post_model_repair,
            "/api/model/proof": self._post_model_proof,
            "/api/model/peer-settings": self._post_model_peer_settings,
            "/api/model/local-endpoint/check": self._post_model_local_endpoint_check,
            "/api/model/remove": self._post_model_remove,
            "/api/chat/clear": self._post_chat_clear,
            "/api/chat/threads/new": self._post_chat_threads_new,
            "/api/chat/threads/select": self._post_chat_threads_select,
            "/api/chat/threads/rename": self._post_chat_threads_rename,
            "/api/chat/threads/delete": self._post_chat_threads_delete,
            "/api/chat/threads/replace": self._post_chat_threads_replace,
            "/api/trash/restore": self._post_trash_restore,
            "/api/trash/delete": self._post_trash_delete,
            "/api/trash/clear": self._post_trash_clear,
            "/api/privacy/cleanup": self._post_privacy_cleanup,
            "/api/system/field-pack/preview": self._post_field_pack_preview,
            "/api/system/field-pack/install": self._post_field_pack_install,
            "/api/learning/profile": self._post_learning_profile,
            "/api/learning/topics": self._post_learning_topic,
            "/api/learning/order": self._post_learning_order,
            "/api/learning/project": self._post_learning_project,
            "/api/learning/start": self._post_learning_start,
            "/api/learning/quick-start": self._post_learning_quick_start,
            "/api/learning/practice": self._post_learning_practice,
            "/api/learning/answer": self._post_learning_answer,
            "/api/learning/topic/update": self._post_learning_topic_update,
            "/api/learning/topic/archive": self._post_learning_topic_archive,
            "/api/learning/topic/delete": self._post_learning_topic_delete,
            "/api/learning/weak-spot/clear": self._post_learning_weak_spot_clear,
            "/api/learning/review/postpone": self._post_learning_review_postpone,
            "/api/learning/reset": self._post_learning_reset,
            "/api/learning/delete": self._post_learning_delete,
            "/api/security/events": self._post_security_event,
            "/api/security/ack": self._post_security_ack,
            "/api/security/actions/apply": self._post_security_action_apply,
            "/api/security/actions/undo": self._post_security_action_undo,
            "/api/security/actions/discard": self._post_security_action_discard,
            "/api/security/safety-eval": self._post_security_safety_eval,
            "/api/security/autofix": self._post_security_autofix,
            "/api/security/autofix/history/clear": self._post_security_autofix_clear_history,
            "/api/drones/add": self._post_drone_add,
            "/api/drones/update": self._post_drone_update,
            "/api/drones/remove": self._post_drone_remove,
            "/api/drones/telemetry": self._post_drone_telemetry,
            "/api/drones/telemetry/read": self._post_drone_telemetry_read,
            "/api/drones/plan": self._post_drone_plan,
            "/api/drones/preflight": self._post_drone_preflight,
            "/api/drones/execute": self._post_drone_execute,
            "/api/drones/autopilot/plan": self._post_drone_autopilot_plan,
            "/api/drones/autopilot/fly": self._post_drone_autopilot_fly,
            "/api/drones/autopilot/start": self._post_drone_autopilot_start,
            "/api/drones/autopilot/stop": self._post_drone_autopilot_stop,
            "/api/drones/agent": self._post_drone_agent,
            "/api/drones/agent/remove": self._post_drone_agent_remove,
            "/api/drones/agent/forget": self._post_drone_agent_forget,
            "/api/drones/agent/memory/update": self._post_drone_memory_update,
            "/api/drones/agent/memory/delete": self._post_drone_memory_delete,
            "/api/drones/agent/memory/review": self._post_drone_memory_review,
            "/api/drones/hail/add": self._post_drone_hail_add,
            "/api/drones/hail/remove": self._post_drone_hail_remove,
            "/api/drones/speak": self._post_drone_speak,
            "/api/drones/talk": self._post_drone_talk,
            "/api/drones/finding/incident": self._post_drone_finding_incident,
            "/api/drones/finding/note": self._post_drone_finding_note,
            "/api/drones/scenarios/run": self._post_drone_scenarios_run,
            "/api/drones/attachment/add": self._post_drone_attachment_add,
            "/api/drones/attachment/remove": self._post_drone_attachment_remove,
            "/api/drones/watch/add": self._post_drone_watch_add,
            "/api/drones/watch/remove": self._post_drone_watch_remove,
            "/api/drones/watch/check": self._post_drone_watch_check,
            "/api/drones/swarm/create": self._post_drone_swarm_create,
            "/api/drones/swarm/remove": self._post_drone_swarm_remove,
            "/api/drones/swarm/mission": self._post_drone_swarm_mission,
            "/api/drones/swarm/start": self._post_drone_swarm_start,
            "/api/drones/swarm/stop": self._post_drone_swarm_stop,
            "/api/drones/swarm/say": self._post_drone_swarm_say,
            "/api/drones/hub/host": self._post_drone_hub_host,
            "/api/drones/hub/remove": self._post_drone_hub_remove,
            "/api/drones/hub/talk": self._post_drone_hub_talk,
            "/api/drones/hub/rehome": self._post_drone_hub_rehome,
            "/api/drones/agent/failover": self._post_drone_agent_failover,
            "/api/library/import": self._post_library_import,
            "/api/library/search": self._post_library_search,
            "/api/library/read": self._post_library_read,
            "/api/library/save": self._post_library_save,
            "/api/library/manuals/search": self._post_library_manual_search,
            "/api/library/manuals/remove": self._post_library_manual_remove,
            "/api/library/manuals/import-batch": self._post_library_manuals_import_batch,
            "/api/library/notes/read": self._post_library_note_read,
            "/api/library/notes/update": self._post_library_note_update,
            "/api/library/notes/delete": self._post_library_note_delete,
            "/api/library/notes/undo": self._post_library_note_undo,
            "/api/library/notes/drafts": self._post_library_note_draft_save,
            "/api/library/notes/drafts/delete": self._post_library_note_draft_delete,
            "/api/coding/create": self._post_coding_create,
            "/api/coding/read": self._post_coding_read,
            "/api/coding/write": self._post_coding_write,
            "/api/coding/run": self._post_coding_run,
            "/api/coding/rename": self._post_coding_rename,
            "/api/coding/delete": self._post_coding_delete,
            "/api/coding/workbench/propose": self._post_coding_workbench_propose,
            "/api/coding/workbench/hint": self._post_coding_workbench_hint,
            "/api/coding/workbench/apply": self._post_coding_workbench_apply,
            "/api/coding/workbench/reject": self._post_coding_workbench_reject,
            "/api/coding/workbench/undo": self._post_coding_workbench_undo,
            "/api/coding/workbench/check": self._post_coding_workbench_check,
            "/api/backup/create": self._post_backup_create,
            "/api/backup/verify": self._post_backup_verify,
            "/api/backup/drill": self._post_backup_drill,
            "/api/backup/inspect": self._post_backup_inspect,
            "/api/backup/preview": self._post_backup_preview,
            "/api/backup/restore": self._post_backup_restore,
            "/api/backup/schedule": self._post_backup_schedule,
            "/api/backup/schedule/run": self._post_backup_schedule_run,
            "/api/lock/setup": self._post_lock_setup,
            "/api/lock/unlock": self._post_lock_unlock,
            "/api/lock/lock": self._post_lock_lock,
            "/api/lock/disable": self._post_lock_disable,
            "/api/support/bundle": self._post_support_bundle,
            "/api/field-mode/speech": self._post_field_mode_speech,
            "/api/field-mode/voice": self._post_field_mode_voice,
            "/api/field-mode/packet": self._post_field_mode_packet,
            "/api/field-mode/review": self._post_field_mode_review,
            "/api/field-mode/kit": self._post_field_mode_kit,
            "/api/field-mode/presets/save": self._post_field_mode_preset_save,
            "/api/field-mode/presets/delete": self._post_field_mode_preset_delete,
            "/api/hub/pair": self._post_hub_pair,
            "/api/hub/revoke": self._post_hub_revoke,
            "/api/hub/revoke-all": self._post_hub_revoke_all,
            "/api/hub/fleet-wake": self._post_hub_wake,
        }

    def _run_post_handler(
        self, route: str, handler: Any, payload: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        protected = self._is_locked_route(route, "POST")
        long_chat = route in ("/api/model/chat", "/api/model/chat/stream")
        try:
            if protected and not long_chat:
                with self.private_lock.guard():
                    if self.private_lock.is_locked():
                        return self._locked_error()
                    return handler(payload)
            return handler(payload)
        except BaseException as exc:  # noqa: BLE001 - converted to safe JSON errors
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            return self._map_exception(exc)

    # -- onboarding/system ----------------------------------------------
    def _post_onboarding(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if body.get("confirm") is not True:
            raise RequestError("confirm=true is required to finish first-run setup")
        allowed = {"limits", "preferences", "learning", "confirm"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown onboarding field: " + ", ".join(unknown))
        limits = _validate_limits(body.get("limits"))
        preferences = body.get("preferences")
        learning_raw = body.get("learning")
        if preferences is None and isinstance(learning_raw, Mapping):
            preferences_source: Any = learning_raw
        else:
            preferences_source = preferences
        system_source: Any = preferences_source
        if isinstance(preferences_source, Mapping):
            system_source = {
                key: value
                for key, value in preferences_source.items()
                if key not in LEARNING_ONLY_PREFERENCE_KEYS
            }
        system_preferences = _map_system_preferences(system_source)
        if isinstance(learning_raw, Mapping) and learning_raw:
            learning_source: Any = learning_raw
        else:
            learning_source = preferences if isinstance(preferences, Mapping) else {}
        learning_answers = _map_learning_preferences(learning_source)
        system_answers: Dict[str, Any] = {}
        if limits:
            system_answers["limits"] = limits
        if system_preferences:
            system_answers["preferences"] = system_preferences

        profile_path = getattr(self.profiles, "path", None)
        previous_profile: Optional[bytes] = None
        if isinstance(profile_path, Path) and profile_path.is_file() and not is_link_like(profile_path):
            try:
                previous_profile = profile_path.read_bytes()
            except OSError:
                previous_profile = None
        learning_store = getattr(self.learning, "store", None)
        previous_learning: Optional[Dict[str, Any]] = None
        if learning_store is not None and hasattr(learning_store, "load") and hasattr(learning_store, "save"):
            try:
                previous_learning = copy.deepcopy(learning_store.load())
            except Exception:  # noqa: BLE001
                previous_learning = None

        try:
            saved_profile = self.profiles.complete_onboarding(system_answers)
            saved_learning = self.learning.save_profile(learning_answers)
            self._sync_system_from_learning(saved_learning)
            saved_profile = self.profiles.load()
        except BaseException:
            if previous_learning is not None:
                try:
                    learning_store.save(previous_learning)  # type: ignore[union-attr]
                except Exception:  # noqa: BLE001
                    pass
            if isinstance(profile_path, Path):
                _restore_raw_file(profile_path, previous_profile)
            raise
        public = self._public_profile(saved_profile, saved_learning)
        return 200, {
            "ok": True,
            "profile": public,
            "learning_profile": saved_learning,
            "first_run": False,
            "system": {
                "measured": copy.deepcopy(saved_profile.get("measured") or {}),
                "limits": copy.deepcopy(saved_profile.get("limits") or {}),
                "preferences": copy.deepcopy(public.get("preferences") or {}),
            },
        }

    def _post_system(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"limits", "preferences"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown system field: " + ", ".join(unknown))
        if "limits" not in body and "preferences" not in body:
            raise RequestError("limits or preferences are required")
        answers: Dict[str, Any] = {}
        clean_prefs: Dict[str, Any] = {}
        raw_prefs = body.get("preferences")
        learning_only: Dict[str, Any] = {}
        system_prefs_source: Any = raw_prefs
        if isinstance(raw_prefs, Mapping):
            learning_only = {
                key: raw_prefs[key]
                for key in LEARNING_ONLY_PREFERENCE_KEYS
                if key in raw_prefs
            }
            system_prefs_source = {
                key: value
                for key, value in raw_prefs.items()
                if key not in LEARNING_ONLY_PREFERENCE_KEYS
            }
        if "limits" in body:
            clean_limits = _validate_limits(body.get("limits"))
            if clean_limits:
                answers["limits"] = clean_limits
        if "preferences" in body:
            clean_prefs = _map_system_preferences(system_prefs_source)
            if clean_prefs:
                answers["preferences"] = clean_prefs
        if not answers and not learning_only:
            raise RequestError("no settings were changed")
        profile_path = getattr(self.profiles, "path", None)
        previous_profile_raw: Optional[bytes] = None
        if answers and isinstance(profile_path, Path) and profile_path.is_file() and not is_link_like(profile_path):
            try:
                previous_profile_raw = profile_path.read_bytes()
            except OSError:
                previous_profile_raw = None
        learning_snapshot = self._learning_state_snapshot() if (clean_prefs or learning_only) else None
        saved = self.profiles.update(answers) if answers else self.profiles.load()
        if clean_prefs or learning_only:
            try:
                learning_input: Dict[str, Any] = dict(clean_prefs)
                learning_input.update(learning_only)
                learning_answers = _map_learning_preferences(learning_input)
                if learning_answers:
                    self.learning.save_profile(learning_answers)
                if learning_only:
                    self._sync_system_from_learning(self.learning.profile())
                    saved = self.profiles.load()
            except BaseException:
                self._restore_learning_state(learning_snapshot)
                if isinstance(profile_path, Path) and previous_profile_raw is not None:
                    _restore_raw_file(profile_path, previous_profile_raw)
                raise
        out = self._system_payload(saved, not bool(saved.get("completed")))
        out["system"] = {
            "measured": out["measured"],
            "limits": out["limits"],
            "preferences": out["preferences"],
        }
        return 200, out

    # -- model ----------------------------------------------------------
    def _post_model_provision(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"model_key", "allow_download"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown model field: " + ", ".join(unknown))
        if body.get("allow_download") is not True:
            raise RequestError(
                "allow_download=true is required; nothing was downloaded or started"
            )
        model_key = body.get("model_key")
        if not isinstance(model_key, str) or not model_key.strip() or len(model_key) > 64:
            raise RequestError("a valid model_key is required")
        try:
            result = self.runtime.provision(model_key.strip().lower(), allow_download=True)
        except EmbeddedRuntimeError as exc:
            message = str(exc)
            lowered = message.lower()
            if any(
                token in lowered
                for token in (
                    "permission",
                    "unknown local model",
                    "does not fit",
                    "choose one",
                    "free disk space",
                )
            ):
                return self._error(400, message)
            return self._error(503, message)
        return 200, self._status_from_runtime_result(result)

    def _post_model_start(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if body:
            raise RequestError("the model start endpoint takes an empty object")
        paused = self._check_heavy_job()
        if paused:
            return paused
        try:
            result = self._ensure_runtime()
        except EmbeddedRuntimeError as exc:
            return self._error(503, exc)
        return 200, self._status_from_runtime_result(result)

    def _post_model_stop(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if body:
            raise RequestError("the model stop endpoint takes an empty object")
        result = self.runtime.stop()
        return 200, self._status_from_runtime_result(result)

    def _post_model_remove(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"model_key", "confirm"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown model remove field: " + ", ".join(unknown))
        model_key = body.get("model_key")
        if not isinstance(model_key, str) or not model_key.strip() or len(model_key) > 64:
            raise RequestError("a valid model_key is required")
        if body.get("confirm") is not True:
            raise RequestError("confirm=true is required before removing a model")
        remover = getattr(self.runtime, "remove_model", None)
        if not callable(remover):
            return self._error(503, "model removal is not available yet")
        try:
            result = remover(model_key.strip().lower())
        except EmbeddedRuntimeError as exc:
            message = str(exc)
            lowered = message.lower()
            if any(token in lowered for token in ("unknown local model", "not downloaded", "stop the running")):
                return self._error(400, message)
            return self._error(503, message)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        status = out.get("status")
        response: Dict[str, Any] = {
            "ok": True,
            "removed": str(out.get("removed") or model_key.strip().lower()),
            "freed_bytes": int(out.get("freed_bytes") or 0),
            "runtime": self._status_from_runtime_result(status) if isinstance(status, dict) else self._runtime_status_safe(),
        }
        response["models"] = copy.deepcopy(response["runtime"].get("models") or [])
        return 200, response

    def _post_model_provision_start(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"model_key", "allow_download"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown model field: " + ", ".join(unknown))
        if body.get("allow_download") is not True:
            raise RequestError(
                "allow_download=true is required; nothing was downloaded or started"
            )
        model_key = body.get("model_key")
        if not isinstance(model_key, str) or not model_key.strip() or len(model_key.strip()) > 64:
            raise RequestError("a valid model_key is required")
        starter = getattr(self.runtime, "start_provision", None)
        if not callable(starter):
            return self._error(503, "background model provisioning is not available yet")
        try:
            result = starter(model_key.strip().lower(), allow_download=True)
        except EmbeddedRuntimeError as exc:
            message = str(exc)
            lowered = message.lower()
            if "already" in lowered or "active" in lowered or "in progress" in lowered:
                return self._error(409, message)
            if any(
                token in lowered
                for token in (
                    "permission",
                    "unknown local model",
                    "does not fit",
                    "choose one",
                    "free disk space",
                )
            ):
                return self._error(400, message)
            return self._error(503, message)
        out = copy.deepcopy(result) if isinstance(result, Mapping) else {}
        out.setdefault("ok", True)
        out["runtime"] = self._runtime_status_safe()
        return 200, out

    def _post_model_provision_cancel(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if body:
            raise RequestError("the model provision cancel endpoint takes an empty object")
        canceller = getattr(self.runtime, "cancel_provision", None)
        if not callable(canceller):
            return self._error(503, "background model provisioning is not available yet")
        result = canceller()
        out = copy.deepcopy(result) if isinstance(result, Mapping) else {}
        out.setdefault("ok", True)
        out["runtime"] = self._runtime_status_safe()
        return 200, out

    def _post_model_provision_cleanup(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if body:
            raise RequestError("the model provision cleanup endpoint takes an empty object")
        cleaner = getattr(self.runtime, "cleanup_partial_downloads", None)
        if not callable(cleaner):
            return self._error(503, "partial download cleanup is not available yet")
        try:
            result = cleaner()
        except EmbeddedRuntimeError as exc:
            message = str(exc)
            if "active" in message.lower() or "progress" in message.lower():
                return self._error(409, message)
            return self._error(503, message)
        out = copy.deepcopy(result) if isinstance(result, Mapping) else {}
        out.setdefault("ok", True)
        out["runtime"] = self._runtime_status_safe()
        return 200, out

    def _model_provision_status_payload(self) -> Dict[str, Any]:
        reader = getattr(self.runtime, "provision_status", None)
        if not callable(reader):
            return {
                "ok": True,
                "active": False,
                "job": None,
                "runtime": self._runtime_status_safe(),
            }
        try:
            result = reader()
        except Exception as exc:  # noqa: BLE001 - status polling stays safe
            result = {"ok": False, "active": False, "job": None, "error": _safe_message(exc)}
        out = copy.deepcopy(result) if isinstance(result, Mapping) else {}
        out.setdefault("ok", True)
        out.setdefault("active", False)
        out.setdefault("job", None)
        out["runtime"] = self._runtime_status_safe()
        return out

    def _status_from_runtime_result(self, result: Any) -> Dict[str, Any]:
        if isinstance(result, Mapping):
            out = normalize_model_status(result)
            out.setdefault("ok", True)
            return out
        return self._runtime_status_safe()

    def _messages_from_chat_body(self, body: Dict[str, Any]) -> List[Message]:
        allowed = {"prompt", "messages", "save_history", "request_id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown chat field: " + ", ".join(unknown))
        if "save_history" in body and not isinstance(body.get("save_history"), bool):
            raise RequestError("save_history must be true or false")
        if "request_id" in body:
            raw_id = body.get("request_id")
            if (
                not isinstance(raw_id, str)
                or not raw_id.strip()
                or len(raw_id.strip()) > 128
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_id)
            ):
                raise RequestError("request_id must be short text without control characters")
        raw_messages = body.get("messages")
        prompt = body.get("prompt")
        if raw_messages is not None:
            if not isinstance(raw_messages, list) or not raw_messages or len(raw_messages) > MAX_MESSAGES:
                raise RequestError(f"messages must be a list of 1 to {MAX_MESSAGES} messages")
            messages: List[Message] = []
            total = 0
            for item in raw_messages:
                if not isinstance(item, Mapping):
                    raise RequestError("each message must be an object")
                role = str(item.get("role") or "user").strip().lower()
                if role not in ("system", "user", "assistant"):
                    raise RequestError("message role must be system, user or assistant")
                content = item.get("content")
                if not isinstance(content, str) or not content.strip():
                    raise RequestError("each message needs text content")
                if len(content) > MAX_TEXT_CHARS:
                    raise RequestError("a message is too long")
                total += len(content)
                if total > 32_000:
                    raise RequestError("the conversation is too long")
                messages.append(Message(role=role, content=content))
            return messages
        if prompt is not None:
            if not isinstance(prompt, str) or not prompt.strip():
                raise RequestError("a prompt is required")
            if len(prompt) > MAX_PROMPT_CHARS:
                raise RequestError("the prompt is too long")
            return [Message(role="user", content=prompt.strip())]
        raise RequestError("a prompt or messages list is required")

    # -- local chat history ---------------------------------------------
    def _chat_history_path(self) -> Path:
        return self.root / ".offgrid" / "command-center" / CHAT_HISTORY_FILENAME

    def _chat_timestamp(self) -> str:
        try:
            seconds = float(self.clock())
        except Exception:  # noqa: BLE001 - an odd clock must not break chat history
            seconds = time.time()
        try:
            return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except (OverflowError, OSError, ValueError):
            return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _chat_history_unsafe(self) -> bool:
        path = self._chat_history_path()
        for guard in (self.root / ".offgrid", path.parent):
            try:
                if is_link_like(guard):
                    return True
                if guard.exists() and not guard.is_dir():
                    return True
            except OSError:
                return True
        try:
            if is_link_like(path) or path.is_dir():
                return True
        except OSError:
            return True
        return False

    @staticmethod
    def _clean_chat_history_message(raw: Any) -> Optional[Dict[str, str]]:
        if not isinstance(raw, Mapping):
            return None
        role = str(raw.get("role") or "").strip().lower()
        if role not in ("user", "assistant"):
            return None
        content = raw.get("content")
        if not isinstance(content, str):
            return None
        text = "".join(ch if (ord(ch) >= 32 or ch in "\n\t") else " " for ch in content).strip()
        if not text:
            return None
        try:
            text = redact_secrets(text, MAX_CHAT_HISTORY_CHARS).strip()
        except Exception:  # noqa: BLE001 - fall back to bounded plain text
            text = re.sub(r"\s+", " ", text).strip()[:MAX_CHAT_HISTORY_CHARS]
        if not text:
            return None
        raw_at = raw.get("at")
        stamp = "".join(ch for ch in str(raw_at or "") if 32 <= ord(ch) < 127)[:40]
        return {"role": role, "content": text, "at": stamp}

    def _clean_chat_history(self, raw: Any) -> List[Dict[str, str]]:
        entries = raw.get("messages") if isinstance(raw, Mapping) else raw
        if not isinstance(entries, list):
            return []
        cleaned: List[Dict[str, str]] = []
        for item in entries[-(MAX_CHAT_HISTORY_MESSAGES * 2) :]:
            message = self._clean_chat_history_message(item)
            if message:
                if not message["at"]:
                    message["at"] = self._chat_timestamp()
                cleaned.append(message)
        return cleaned[-MAX_CHAT_HISTORY_MESSAGES:]

    def _new_chat_thread(self, title: Any = "", initial: bool = False) -> Dict[str, Any]:
        stamp = self._chat_timestamp()
        return {
            "id": "chat-default" if initial else "chat-" + uuid.uuid4().hex[:12],
            "title": self._clean_chat_thread_title(title, "New chat"),
            "created_at": stamp,
            "updated_at": stamp,
            "messages": [],
        }

    @staticmethod
    def _clean_chat_thread_title(raw: Any, fallback: str = "New chat") -> str:
        text = "".join(
            ch if (32 <= ord(ch) < 127 or ord(ch) >= 160) else " " for ch in str(raw or "")
        )
        text = re.sub(r"\s+", " ", text).strip()[:MAX_CHAT_THREAD_TITLE]
        if text:
            try:
                text = redact_secrets(text, MAX_CHAT_THREAD_TITLE).strip()
            except Exception:  # noqa: BLE001 - title still stays bounded
                pass
        return text or fallback

    def _clean_chat_thread(self, raw: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(raw, Mapping):
            return None
        ident = re.sub(r"[^A-Za-z0-9_-]", "", str(raw.get("id") or ""))[:48]
        if not ident:
            ident = "chat-" + uuid.uuid4().hex[:12]
        messages = self._clean_chat_history(raw.get("messages") or [])
        created = str(raw.get("created_at") or "")[:40]
        updated = str(raw.get("updated_at") or "")[:40]
        if not created:
            created = messages[0]["at"] if messages else self._chat_timestamp()
        if not updated:
            updated = messages[-1]["at"] if messages else created
        title = self._clean_chat_thread_title(raw.get("title"), "New chat")
        if title == "New chat" and messages:
            first_user = next((m["content"] for m in messages if m["role"] == "user"), "")
            if first_user:
                title = self._clean_chat_thread_title(first_user, "Saved chat")
        return {
            "id": ident,
            "title": title,
            "created_at": created,
            "updated_at": updated,
            "messages": messages,
        }

    def _chat_history_state(self) -> Dict[str, Any]:
        """Load threads, upgrading the old flat message list in place in memory."""
        if self._chat_history_unsafe():
            thread = self._new_chat_thread(initial=True)
            return {"version": CHAT_HISTORY_VERSION, "active_id": thread["id"], "threads": [thread]}
        path = self._chat_history_path()
        raw: Any = None
        try:
            if path.is_file():
                raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            raw = None
        threads: List[Dict[str, Any]] = []
        active_id = ""
        if isinstance(raw, Mapping) and isinstance(raw.get("threads"), list):
            for item in raw.get("threads"):
                thread = self._clean_chat_thread(item)
                if thread and not any(existing["id"] == thread["id"] for existing in threads):
                    threads.append(thread)
                if len(threads) >= MAX_CHAT_THREADS:
                    break
            active_id = re.sub(r"[^A-Za-z0-9_-]", "", str(raw.get("active_id") or ""))[:48]
        elif isinstance(raw, (list, Mapping)):
            messages = self._clean_chat_history(raw)
            if messages:
                stamp = messages[0]["at"]
                first_user = next((m["content"] for m in messages if m["role"] == "user"), "")
                threads.append(
                    {
                        "id": "chat-saved",
                        "title": self._clean_chat_thread_title(first_user, "Saved chat") if first_user else "Saved chat",
                        "created_at": stamp,
                        "updated_at": messages[-1]["at"] or stamp,
                        "messages": messages,
                    }
                )
        if not threads:
            thread = self._new_chat_thread(initial=True)
            return {"version": CHAT_HISTORY_VERSION, "active_id": thread["id"], "threads": [thread]}
        if not active_id or not any(thread["id"] == active_id for thread in threads):
            active_id = threads[0]["id"]
        return {"version": CHAT_HISTORY_VERSION, "active_id": active_id, "threads": threads}

    def _save_chat_state(self, state: Dict[str, Any]) -> None:
        if self.private_lock.is_locked():
            raise RequestError("private notes and chats are locked")
        if self._chat_history_unsafe():
            raise RequestError("the chat history file must be a regular local file")
        threads: List[Dict[str, Any]] = []
        for item in state.get("threads") or []:
            thread = self._clean_chat_thread(item)
            if thread and not any(existing["id"] == thread["id"] for existing in threads):
                threads.append(thread)
            if len(threads) >= MAX_CHAT_THREADS:
                break
        if not threads:
            threads = [self._new_chat_thread()]
        active_id = str(state.get("active_id") or "")
        if not any(thread["id"] == active_id for thread in threads):
            active_id = threads[0]["id"]
        payload = {"version": CHAT_HISTORY_VERSION, "active_id": active_id, "threads": threads}
        path = self._chat_history_path()
        write_private_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        harden_file(path)

    def _load_chat_history(self) -> List[Dict[str, str]]:
        state = self._chat_history_state()
        active_id = str(state.get("active_id") or "")
        thread = next((t for t in state.get("threads") or [] if str(t.get("id")) == active_id), None)
        return copy.deepcopy(thread.get("messages") or []) if isinstance(thread, dict) else []

    def _save_chat_history(self, messages: Sequence[Mapping[str, Any]]) -> None:
        state = self._chat_history_state()
        active_id = str(state.get("active_id") or "")
        thread = next((t for t in state.get("threads") or [] if str(t.get("id")) == active_id), None)
        if thread is None:
            thread = self._new_chat_thread()
            state["threads"].append(thread)
            state["active_id"] = thread["id"]
        thread["messages"] = self._clean_chat_history(list(messages))
        thread["updated_at"] = self._chat_timestamp()
        self._save_chat_state(state)

    def _append_chat_history(
        self,
        user_text: str,
        assistant_text: str,
        expected_generation: Optional[int] = None,
    ) -> None:
        stamp = self._chat_timestamp()
        user = self._clean_chat_history_message({"role": "user", "content": user_text, "at": stamp})
        assistant = self._clean_chat_history_message(
            {"role": "assistant", "content": assistant_text, "at": stamp}
        )
        if not user or not assistant:
            return
        with self.private_lock.guard():
            if self.private_lock.is_locked():
                return
            with self._chat_history_lock:
                if (
                    expected_generation is not None
                    and expected_generation != self._chat_history_generation
                ):
                    return
                state = self._chat_history_state()
                active_id = str(state.get("active_id") or "")
                thread = next((t for t in state.get("threads") or [] if str(t.get("id")) == active_id), None)
                if thread is None:
                    thread = self._new_chat_thread()
                    state["threads"].append(thread)
                    state["active_id"] = thread["id"]
                thread["messages"] = self._clean_chat_history(list(thread.get("messages") or []) + [user, assistant])
                thread["updated_at"] = stamp
                if thread.get("title") in ("", "New chat"):
                    thread["title"] = self._clean_chat_thread_title(user["content"], "Saved chat")
                self._save_chat_state(state)

    def _chat_threads_summary(self, state: Mapping[str, Any]) -> List[Dict[str, Any]]:
        summaries: List[Dict[str, Any]] = []
        for thread in state.get("threads") or []:
            messages = thread.get("messages") if isinstance(thread, dict) else []
            last = messages[-1] if isinstance(messages, list) and messages else {}
            summaries.append(
                {
                    "id": str(thread.get("id") or ""),
                    "title": str(thread.get("title") or "New chat"),
                    "message_count": len(messages) if isinstance(messages, list) else 0,
                    "preview": str(last.get("content") or "")[:100] if isinstance(last, dict) else "",
                    "created_at": str(thread.get("created_at") or ""),
                    "updated_at": str(thread.get("updated_at") or ""),
                }
            )
        return summaries

    @staticmethod
    def _chat_memory_from_state(state: Mapping[str, Any]) -> Dict[str, Any]:
        active_id = str(state.get("active_id") or "")
        thread = next(
            (t for t in state.get("threads") or [] if isinstance(t, dict) and str(t.get("id")) == active_id),
            {},
        )
        messages = thread.get("messages") if isinstance(thread, dict) else []
        if not isinstance(messages, list):
            messages = []
        chars = sum(len(str(item.get("content") or "")) for item in messages if isinstance(item, Mapping))
        max_messages = MAX_CHAT_HISTORY_MESSAGES
        max_chars = MAX_CHAT_HISTORY_CHARS
        message_percent = min(100, int(round((len(messages) / max_messages) * 100))) if max_messages else 0
        char_percent = min(100, int(round((chars / max_chars) * 100))) if max_chars else 0
        return {
            "messages": len(messages),
            "chars": chars,
            "max_messages": max_messages,
            "max_chars": max_chars,
            "remaining_messages": max(0, max_messages - len(messages)),
            "remaining_chars": max(0, max_chars - chars),
            "message_percent": message_percent,
            "char_percent": char_percent,
            "percent": max(message_percent, char_percent),
        }

    def _chat_history_payload_from_state(self, state: Mapping[str, Any]) -> Dict[str, Any]:
        active_id = str(state.get("active_id") or "")
        thread = next((t for t in state.get("threads") or [] if str(t.get("id")) == active_id), {})
        messages = copy.deepcopy(thread.get("messages") or []) if isinstance(thread, dict) else []
        return {
            "ok": True,
            "messages": messages,
            "active_id": active_id,
            "thread_id": active_id,
            "threads": self._chat_threads_summary(state),
            "memory": self._chat_memory_from_state(state),
        }

    def _chat_history_payload(self) -> Dict[str, Any]:
        with self._chat_history_lock:
            return self._chat_history_payload_from_state(self._chat_history_state())

    def _clear_chat_history(self) -> int:
        with self._chat_history_lock:
            if self._chat_history_unsafe():
                raise RequestError("the chat history file must be a regular local file")
            self._chat_history_generation += 1
            state = self._chat_history_state()
            active_id = str(state.get("active_id") or "")
            thread = next((t for t in state.get("threads") or [] if str(t.get("id")) == active_id), None)
            current = copy.deepcopy(thread.get("messages") or []) if isinstance(thread, dict) else []
            if isinstance(thread, dict):
                thread["messages"] = []
                thread["updated_at"] = self._chat_timestamp()
            self._save_chat_state(state)
        return len(current)

    def _reset_all_chat_threads(self) -> int:
        """Delete every thread for the delete-all-learning-data path."""
        with self._chat_history_lock:
            if self._chat_history_unsafe():
                raise RequestError("the chat history file must be a regular local file")
            state = self._chat_history_state()
            count = sum(
                len(thread.get("messages") or [])
                for thread in state.get("threads") or []
                if isinstance(thread, dict)
            )
            self._chat_history_generation += 1
            fresh = self._new_chat_thread()
            self._save_chat_state(
                {"version": CHAT_HISTORY_VERSION, "active_id": fresh["id"], "threads": [fresh]}
            )
        return count

    def _post_chat_clear(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if body:
            raise RequestError("unknown chat clear field: " + ", ".join(sorted(body)))
        return 200, {"ok": True, "cleared": self._clear_chat_history()}

    def _chat_threads_payload(self) -> Dict[str, Any]:
        with self._chat_history_lock:
            state = self._chat_history_state()
        return {
            "ok": True,
            "active_id": str(state.get("active_id") or ""),
            "threads": self._chat_threads_summary(state),
        }

    def _find_chat_thread(self, state: Dict[str, Any], thread_id: Any) -> Dict[str, Any]:
        if not isinstance(thread_id, str) or not thread_id.strip():
            raise RequestError("a chat thread id is required")
        ident = thread_id.strip()
        for thread in state.get("threads") or []:
            if isinstance(thread, dict) and str(thread.get("id")) == ident:
                return thread
        raise RequestError("no chat thread with that id")

    def _post_chat_threads_new(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        unknown = sorted(set(body) - {"title"})
        if unknown:
            raise RequestError("unknown chat thread field: " + ", ".join(unknown))
        raw_title = body.get("title", "")
        if not isinstance(raw_title, str):
            raise RequestError("title must be text")
        with self._chat_history_lock:
            state = self._chat_history_state()
            if len(state.get("threads") or []) >= MAX_CHAT_THREADS:
                raise RequestError(
                    f"chat thread limit reached ({MAX_CHAT_THREADS}); delete an old chat first"
                )
            thread = self._new_chat_thread(raw_title)
            state.setdefault("threads", []).insert(0, thread)
            state["active_id"] = thread["id"]
            self._save_chat_state(state)
            self._chat_history_generation += 1
            out = self._chat_history_payload_from_state(state)
        out["thread"] = self._chat_threads_summary(state)[0]
        return 200, out

    def _post_chat_threads_select(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"id"}:
            raise RequestError("id is required")
        with self._chat_history_lock:
            state = self._chat_history_state()
            thread = self._find_chat_thread(state, body.get("id"))
            state["active_id"] = thread["id"]
            self._save_chat_state(state)
            self._chat_history_generation += 1
            out = self._chat_history_payload_from_state(state)
        return 200, out

    def _post_chat_threads_rename(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"id", "title"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown chat rename field: " + ", ".join(unknown))
        if "id" not in body or "title" not in body:
            raise RequestError("id and title are required")
        title = body.get("title")
        if not isinstance(title, str) or not title.strip():
            raise RequestError("a chat title is required")
        with self._chat_history_lock:
            state = self._chat_history_state()
            thread = self._find_chat_thread(state, body.get("id"))
            thread["title"] = self._clean_chat_thread_title(title, "Saved chat")
            thread["updated_at"] = self._chat_timestamp()
            self._save_chat_state(state)
            out = {
                "ok": True,
                "active_id": str(state.get("active_id") or ""),
                "threads": self._chat_threads_summary(state),
            }
        return 200, out

    def _post_chat_threads_delete(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"id"}:
            raise RequestError("id is required")
        snapshot: Optional[Dict[str, Any]] = None
        with self._chat_history_lock:
            state = self._chat_history_state()
            thread = self._find_chat_thread(state, body.get("id"))
            snapshot = copy.deepcopy(thread)
            state["threads"] = [t for t in state.get("threads") or [] if t is not thread]
            if not state["threads"]:
                fresh = self._new_chat_thread()
                state["threads"] = [fresh]
                state["active_id"] = fresh["id"]
            elif str(state.get("active_id") or "") == str(thread.get("id")):
                state["active_id"] = state["threads"][0]["id"]
            self._save_chat_state(state)
            self._chat_history_generation += 1
            out = self._chat_history_payload_from_state(state)
        if snapshot is not None:
            message_count = len(snapshot.get("messages") or [])
            trashed = self._trash_add_safe(
                "chat",
                str(snapshot.get("title") or "Saved chat"),
                {"thread": snapshot},
                original_path=str(snapshot.get("id") or ""),
                detail=str(message_count) + " message" + ("" if message_count == 1 else "s") + " · deleted chat",
            )
            if trashed:
                out["trash"] = trashed
        return 200, out

    def _post_chat_threads_replace(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"messages"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown chat replace field: " + ", ".join(unknown))
        raw_messages = body.get("messages")
        if not isinstance(raw_messages, list):
            raise RequestError("messages must be a list")
        if len(raw_messages) > MAX_CHAT_HISTORY_MESSAGES * 2:
            raise RequestError("too many chat messages")
        cleaned = self._clean_chat_history(raw_messages)
        if raw_messages and not cleaned:
            raise RequestError("messages must contain user or assistant text")
        with self._chat_history_lock:
            state = self._chat_history_state()
            active_id = str(state.get("active_id") or "")
            thread = next((t for t in state.get("threads") or [] if str(t.get("id")) == active_id), None)
            if thread is None:
                thread = self._new_chat_thread()
                state.setdefault("threads", []).append(thread)
                state["active_id"] = thread["id"]
            thread["messages"] = cleaned
            thread["updated_at"] = self._chat_timestamp()
            first_user = next((m["content"] for m in cleaned if m.get("role") == "user"), "")
            if thread.get("title") in ("", "New chat") and first_user:
                thread["title"] = self._clean_chat_thread_title(first_user, "Saved chat")
            self._save_chat_state(state)
            # A replace also cancels an older reply that is still running, so
            # its late save cannot overwrite the replaced thread later.
            self._chat_history_generation += 1
            out = self._chat_history_payload_from_state(state)
        return 200, out

    # -- local trash / undo ---------------------------------------------
    def _trash_store(self) -> ControlTrash:
        if self._trash_instance is None:
            self._trash_instance = ControlTrash(self.root, clock=self.clock)
        return self._trash_instance

    def _trash_add_safe(
        self,
        kind: str,
        title: str,
        payload: Mapping[str, Any],
        *,
        original_path: str = "",
        detail: str = "",
    ) -> Optional[Dict[str, Any]]:
        try:
            return self._trash_store().add(
                kind,
                title,
                payload,
                original_path=original_path,
                detail=detail,
            )
        except Exception:  # noqa: BLE001 - undo is best effort after a delete
            return None

    def _manual_text_snapshot(self, manual_id: str) -> Optional[Dict[str, Any]]:
        reader = getattr(self.library, "read_manual", None)
        if not callable(reader):
            return None
        title = manual_id
        lister = getattr(self.library, "list_manuals", None)
        if callable(lister):
            try:
                for item in lister() or []:
                    if isinstance(item, Mapping) and str(item.get("id") or "") == manual_id:
                        title = str(item.get("title") or item.get("source_name") or manual_id)
                        break
            except Exception:  # noqa: BLE001 - title lookup is optional
                pass
        parts: List[str] = []
        used = 0
        offset = 1
        total_lines: Optional[int] = None
        truncated = False
        try:
            while offset <= 10_000 and len(parts) < 200:
                page = reader(manual_id, offset=offset, limit=2000)
                if not isinstance(page, Mapping):
                    break
                if total_lines is None and page.get("total_lines") is not None:
                    try:
                        total_lines = int(page.get("total_lines") or 1)
                    except (TypeError, ValueError):
                        total_lines = None
                chunk = str(page.get("text") or "")
                if not chunk:
                    break
                remaining = 450_000 - used
                if remaining <= 0:
                    truncated = True
                    break
                if len(chunk) > remaining:
                    parts.append(chunk[:remaining])
                    truncated = True
                    break
                parts.append(chunk)
                used += len(chunk)
                lines = chunk.count("\n") + 1
                offset += max(1, lines)
                if total_lines is not None and offset > total_lines:
                    break
                if len(chunk) < 4000 and total_lines is None:
                    break
        except Exception:  # noqa: BLE001 - deletion still works without undo data
            return None
        text = "\n".join(parts).strip()
        if not text:
            return None
        return {"id": manual_id, "title": title, "text": text, "truncated": truncated}

    def _restore_trash_entry(self, entry: Mapping[str, Any]) -> Dict[str, Any]:
        kind = str(entry.get("kind") or "")
        payload = entry.get("payload") if isinstance(entry.get("payload"), Mapping) else {}
        if kind == "chat":
            thread = payload.get("thread") if isinstance(payload.get("thread"), Mapping) else None
            if not isinstance(thread, Mapping) or not thread.get("id"):
                raise RequestError("this chat trash item has no saved thread")
            with self._chat_history_lock:
                state = self._chat_history_state()
                cleaned = self._clean_chat_thread(thread)
                if cleaned is None:
                    raise RequestError("the saved chat is not valid")
                if any(str(item.get("id")) == str(cleaned["id"]) for item in state.get("threads") or []):
                    raise RequestError("that saved chat already exists")
                if len(state.get("threads") or []) >= MAX_CHAT_THREADS:
                    raise RequestError("too many saved chats; delete one before restoring")
                state.setdefault("threads", []).insert(0, cleaned)
                state["active_id"] = cleaned["id"]
                self._save_chat_state(state)
                out = self._chat_history_payload_from_state(state)
            return {"ok": True, "chat": out}
        if kind == "note":
            note = payload.get("note") if isinstance(payload.get("note"), Mapping) else {}
            title = str(note.get("title") or entry.get("title") or "Restored note")
            text = note.get("text")
            if not isinstance(text, str):
                raise RequestError("this note trash item has no saved text")
            tags = note.get("tags") if isinstance(note.get("tags"), list) else []
            saved = self.library.save_text(title, text, overwrite=False, tags=tags)
            out = copy.deepcopy(saved) if isinstance(saved, Mapping) else {}
            out["ok"] = True
            return {"ok": True, "note": out}
        if kind == "manual":
            manual = payload.get("manual") if isinstance(payload.get("manual"), Mapping) else {}
            title = str(manual.get("title") or entry.get("title") or "Restored manual")
            text = manual.get("text")
            if not isinstance(text, str) or not text.strip():
                raise RequestError("this manual trash item has no saved text")
            directory = self.root / ".offgrid" / "command-center"
            ensure_private_dir(directory)
            temp_path = directory / ("restore-" + uuid.uuid4().hex[:12] + ".txt")
            try:
                write_private_text(temp_path, text)
                harden_file(temp_path)
                saved = self.library.import_manual(str(temp_path), title=title)
            finally:
                try:
                    temp_path.unlink()
                except OSError:
                    pass
            out = copy.deepcopy(saved) if isinstance(saved, Mapping) else {}
            out["ok"] = True
            return {"ok": True, "manual": out}
        raise RequestError("this trash item cannot be restored")

    @staticmethod
    def _query_first(query: Any, key: str) -> str:
        try:
            parsed = urllib.parse.parse_qs(str(query or ""), keep_blank_values=True)
        except ValueError:
            return ""
        values = parsed.get(key)
        if not isinstance(values, list) or not values:
            return ""
        return str(values[0] or "").strip()

    def _trash_preview_payload(self, query: Any) -> Dict[str, Any]:
        entry_id = self._query_first(query, "id")
        if not entry_id:
            raise RequestError("id is required")
        item = self._trash_store().preview(entry_id)
        return {"ok": True, "item": copy.deepcopy(item)}

    def _library_note_drafts_payload(self, query: Any) -> Dict[str, Any]:
        lister = getattr(self.library, "list_note_drafts", None)
        getter = getattr(self.library, "get_note_draft", None)
        if not callable(lister) or not callable(getter):
            return {"ok": True, "drafts": [], "draft": None}
        key = self._query_first(query, "key")
        if key:
            draft = getter(key)
            return {
                "ok": True,
                "key": key,
                "draft": copy.deepcopy(draft) if isinstance(draft, dict) else None,
            }
        drafts = lister()
        return {
            "ok": True,
            "drafts": copy.deepcopy(drafts) if isinstance(drafts, list) else [],
        }

    def _library_note_undo_payload(self, query: Any) -> Dict[str, Any]:
        path = self._query_first(query, "path")
        if not path:
            raise RequestError("path is required")
        reader = getattr(self.library, "get_note_undo", None)
        if not callable(reader):
            return {"ok": True, "available": False, "path": path}
        result = reader(path)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out["ok"] = True
        return out

    def _post_privacy_cleanup(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"action", "confirm"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown privacy cleanup field: " + ", ".join(unknown))
        action = body.get("action")
        if not isinstance(action, str) or action not in (
            "partial_downloads",
            "old_trash",
            "all",
        ):
            raise RequestError(
                "action must be partial_downloads, old_trash or all"
            )
        confirm = body.get("confirm")
        out: Dict[str, Any] = {"ok": True, "action": action}
        if action in ("partial_downloads", "all"):
            out["partial_downloads"] = cleanup_partial_downloads(
                self, confirm=confirm
            )
        if action in ("old_trash", "all"):
            out["old_trash"] = cleanup_old_trash(self, confirm=confirm)
        return 200, out

    def _post_trash_restore(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"id"}:
            raise RequestError("id is required")
        entry_id = _required_text(body.get("id"), "id", 80)
        entry = self._trash_store().get(entry_id)
        if entry is None:
            raise TrashError("trash item not found")
        result = self._restore_trash_entry(entry)
        self._trash_store().remove(entry_id)
        out = copy.deepcopy(result) if isinstance(result, Mapping) else {}
        out["ok"] = True
        out["restored"] = entry_id
        out["kind"] = str(entry.get("kind") or "")
        return 200, out

    def _post_trash_delete(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"id"}:
            raise RequestError("id is required")
        entry_id = _required_text(body.get("id"), "id", 80)
        removed = self._trash_store().remove(entry_id)
        return 200, {"ok": True, "removed": removed, "count": self._trash_store().count()}

    def _post_trash_clear(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        unknown = sorted(set(body) - {"confirm"})
        if unknown:
            raise RequestError("unknown trash clear field: " + ", ".join(unknown))
        if body.get("confirm") is not True:
            raise RequestError("confirm=true is required to empty the trash")
        cleared = self._trash_store().clear()
        return 200, {"ok": True, "cleared": cleared, "count": 0}

    def _learning_recommendation(self) -> Dict[str, Any]:
        builder = getattr(self.learning, "next_game", None)
        if not callable(builder):
            return {}
        try:
            value = builder()
        except Exception:  # noqa: BLE001 - recommendation is optional
            return {}
        return copy.deepcopy(value) if isinstance(value, dict) else {}

    def _learning_personality(self) -> Dict[str, Any]:
        try:
            value = self.learning.personality()
            return copy.deepcopy(value) if isinstance(value, dict) else {}
        except Exception:  # noqa: BLE001 - chat still works without a profile
            return {}

    def _personality_system_message(self) -> Message:
        try:
            prompt = self.learning.personality_prompt()
        except Exception:  # noqa: BLE001
            prompt = ""
        if not isinstance(prompt, str) or not prompt.strip():
            prompt = (
                "You are the OffGrid Guide, the user's local AI companion. Be warm, calm, "
                "plain-spoken, practical and honest. Never give dangerous procedural instructions."
            )
        return Message(role="system", content=prompt)

    @staticmethod
    def _clean_chat_request_id(value: Any) -> str:
        if not isinstance(value, str):
            raise RequestError("request_id must be text")
        clean = value.strip()
        if (
            not clean
            or len(clean) > 128
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in clean)
        ):
            raise RequestError("request_id must be short text without control characters")
        return clean

    @staticmethod
    def _chat_cancelled_response(request_id: str) -> Tuple[int, Dict[str, Any]]:
        return 409, {
            "ok": False,
            "error": "chat request was cancelled",
            "code": 409,
            "cancelled": True,
            "request_id": request_id,
        }

    def _post_model_chat_cancel(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"request_id", "id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown chat cancel field: " + ", ".join(unknown))
        request_id = self._clean_chat_request_id(
            body.get("request_id") if body.get("request_id") is not None else body.get("id")
        )
        with self._chat_cancel_lock:
            event = self._chat_cancel_events.get(request_id)
            if event is not None:
                event.set()
        return 200, {
            "ok": True,
            "request_id": request_id,
            "cancelled": event is not None,
            "active": event is not None,
        }

    def _chat_sources_for(self, messages: Sequence[Message]) -> List[Dict[str, Any]]:
        last_user = next(
            (
                item.content
                for item in reversed(messages)
                if isinstance(item, Message) and item.role == "user"
            ),
            "",
        )
        if not last_user:
            return []
        try:
            return build_chat_sources(self, last_user)
        except Exception:  # noqa: BLE001 - citations are optional
            return []

    def _stream_job_snapshot(self, request_id: str) -> Optional[Dict[str, Any]]:
        with self._stream_jobs_lock:
            job = self._stream_jobs.get(request_id)
            if not isinstance(job, dict):
                return None
            snapshot = copy.deepcopy(job)
        snapshot["ok"] = True
        snapshot["request_id"] = request_id
        snapshot.pop("updated_epoch", None)
        return snapshot

    def _post_model_chat_stream(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        messages = self._messages_from_chat_body(body)
        if not any(isinstance(item, Message) and item.role == "system" for item in messages):
            messages = [self._personality_system_message()] + messages
        sources = self._chat_sources_for(messages)
        if sources:
            insert_at = 0
            while insert_at < len(messages) and messages[insert_at].role == "system":
                insert_at += 1
            messages = (
                list(messages[:insert_at])
                + [Message(role="system", content=chat_source_context(sources))]
                + list(messages[insert_at:])
            )
        paused = self._check_heavy_job()
        if paused:
            return paused
        with self._chat_history_lock:
            history_generation = self._chat_history_generation
        raw_request_id = body.get("request_id")
        request_id = (
            self._clean_chat_request_id(raw_request_id)
            if raw_request_id is not None
            else "chat-" + uuid.uuid4().hex
        )
        cancel_event = threading.Event()
        now = time.time()
        job: Dict[str, Any] = {
            "request_id": request_id,
            "status": "running",
            "done": False,
            "cancelled": False,
            "error": "",
            "content": "",
            "revision": 0,
            "sources": copy.deepcopy(sources),
            "created_at": self._chat_timestamp(),
            "updated_at": self._chat_timestamp(),
            "updated_epoch": now,
        }
        with self._stream_jobs_lock:
            existing = self._stream_jobs.get(request_id)
            if isinstance(existing, dict) and existing.get("status") == "running":
                raise RequestError("request_id is already running")
            completed = [
                key
                for key, item in self._stream_jobs.items()
                if isinstance(item, dict) and item.get("done")
            ]
            if len(completed) > 30:
                completed.sort(key=lambda key: float(self._stream_jobs[key].get("updated_epoch") or 0))
                for key in completed[: len(completed) - 30]:
                    self._stream_jobs.pop(key, None)
            self._stream_jobs[request_id] = job
        with self._chat_cancel_lock:
            self._chat_cancel_events[request_id] = cancel_event

        def update_job(**fields: Any) -> None:
            with self._stream_jobs_lock:
                job.update(fields)
                job["updated_at"] = self._chat_timestamp()
                job["updated_epoch"] = time.time()

        def worker_run() -> None:
            provider: Any = None
            try:
                if cancel_event.is_set():
                    raise RuntimeError("chat request was cancelled")
                try:
                    provider = self._prepare_chat_provider()
                except EmbeddedRuntimeError as exc:
                    update_job(status="error", done=True, error=_safe_message(exc))
                    return
                if cancel_event.is_set():
                    raise RuntimeError("chat request was cancelled")

                def stream_callback(chunk: Any) -> None:
                    if not isinstance(chunk, str) or not chunk:
                        return
                    with self._stream_jobs_lock:
                        if cancel_event.is_set():
                            raise RuntimeError("chat request was cancelled")
                        job["content"] = str(job.get("content") or "") + chunk
                        job["revision"] = int(job.get("revision") or 0) + 1
                        job["updated_at"] = self._chat_timestamp()
                        job["updated_epoch"] = time.time()

                result = _call_provider_chat(
                    provider,
                    messages,
                    max_tokens=1024,
                    cancel_event=cancel_event,
                    stream_callback=stream_callback,
                )
                if cancel_event.is_set():
                    raise RuntimeError("chat request was cancelled")
                text = _extract_reply_text(result).strip()
                with self._stream_jobs_lock:
                    partial = str(job.get("content") or "").strip()
                final_text = text or partial
                if final_text != partial:
                    update_job(content=final_text)
                last_user = next(
                    (
                        item.content
                        for item in reversed(messages)
                        if isinstance(item, Message) and item.role == "user"
                    ),
                    "",
                )
                try:
                    if body.get("save_history") is True and last_user and final_text:
                        self._append_chat_history(
                            last_user, final_text, expected_generation=history_generation
                        )
                except Exception:  # noqa: BLE001 - chat still works if history cannot be saved
                    pass
                routing = self._remember_chat_source(provider)
                fields: Dict[str, Any] = {
                    "status": "done",
                    "done": True,
                    "content": final_text,
                    "sources": copy.deepcopy(sources),
                    "runtime": self._runtime_status_safe(),
                }
                if routing:
                    fields["routing"] = routing
                if isinstance(self._last_chat_source, Mapping):
                    fields["source"] = copy.deepcopy(self._last_chat_source)
                try:
                    with self._chat_history_lock:
                        fields["memory"] = self._chat_memory_from_state(self._chat_history_state())
                except Exception:  # noqa: BLE001 - memory stats are optional
                    pass
                personality = self._learning_personality()
                if personality:
                    def _safe_count(key: str) -> int:
                        try:
                            return max(0, int(personality.get(key) or 0))
                        except (TypeError, ValueError):
                            return 0

                    fields["personality"] = {
                        "name": personality.get("name") or "OffGrid Guide",
                        "voice": personality.get("voice") or "",
                        "style": personality.get("style") or "mixed",
                        "experience": personality.get("experience") or "beginner",
                        "preferred_games": list(personality.get("preferred_games") or []),
                        "traits": list(personality.get("traits") or []),
                        "correct_games": _safe_count("correct_games"),
                        "wrong_games": _safe_count("wrong_games"),
                    }
                update_job(**fields)
            except BaseException as exc:  # noqa: BLE001 - job errors go to the poll response
                if cancel_event.is_set() or "cancelled" in str(exc).lower():
                    update_job(status="cancelled", done=True, cancelled=True, error="")
                else:
                    message = _safe_message(exc) or "the local model could not answer"
                    update_job(status="error", done=True, error=message)
            finally:
                with self._chat_cancel_lock:
                    if self._chat_cancel_events.get(request_id) is cancel_event:
                        self._chat_cancel_events.pop(request_id, None)
                with self._stream_jobs_lock:
                    job["updated_at"] = self._chat_timestamp()
                    job["updated_epoch"] = time.time()

        worker = threading.Thread(
            target=worker_run, name="offgrid-control-chat-stream", daemon=True
        )
        worker.start()
        out = self._stream_job_snapshot(request_id) or {
            "ok": True,
            "request_id": request_id,
            "status": "running",
            "done": False,
            "content": "",
            "sources": copy.deepcopy(sources),
        }
        return 200, out

    def _get_model_chat_stream(self, query: Optional[str]) -> Tuple[int, Dict[str, Any]]:
        params = _single_query_params(query)
        unknown = sorted(set(params) - {"request_id"})
        if unknown:
            raise RequestError("unknown chat stream query: " + ", ".join(unknown))
        request_id = self._clean_chat_request_id(params.get("request_id"))
        snapshot = self._stream_job_snapshot(request_id)
        if snapshot is None:
            return self._error(404, "no chat stream with that request id")
        return 200, snapshot

    def _post_model_chat(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        messages = self._messages_from_chat_body(body)
        # Chat always speaks in the guide voice shaped by learning goals and games.
        if not any(isinstance(item, Message) and item.role == "system" for item in messages):
            messages = [self._personality_system_message()] + messages
        sources = self._chat_sources_for(messages)
        if sources:
            insert_at = 0
            while insert_at < len(messages) and messages[insert_at].role == "system":
                insert_at += 1
            messages = (
                list(messages[:insert_at])
                + [Message(role="system", content=chat_source_context(sources))]
                + list(messages[insert_at:])
            )
        paused = self._check_heavy_job()
        if paused:
            return paused
        with self._chat_history_lock:
            history_generation = self._chat_history_generation
        raw_request_id = body.get("request_id")
        request_id = (
            self._clean_chat_request_id(raw_request_id)
            if raw_request_id is not None
            else "chat-" + uuid.uuid4().hex
        )
        cancel_event = threading.Event()
        with self._chat_cancel_lock:
            self._chat_cancel_events[request_id] = cancel_event
        provider: Any = None
        try:
            if cancel_event.is_set():
                return self._chat_cancelled_response(request_id)
            try:
                provider = self._prepare_chat_provider()
            except EmbeddedRuntimeError as exc:
                return self._error(503, exc)
            if cancel_event.is_set():
                return self._chat_cancelled_response(request_id)
            result_box: Dict[str, Any] = {}

            def call_provider() -> None:
                try:
                    result_box["result"] = _call_provider_chat(
                        provider, messages, max_tokens=1024, cancel_event=cancel_event
                    )
                except BaseException as exc:  # noqa: BLE001 - returned to the request thread
                    result_box["error"] = exc

            worker = threading.Thread(
                target=call_provider,
                name="offgrid-control-chat",
                daemon=True,
            )
            worker.start()
            while worker.is_alive():
                if cancel_event.is_set():
                    return self._chat_cancelled_response(request_id)
                worker.join(0.05)
            if cancel_event.is_set():
                return self._chat_cancelled_response(request_id)
            if "error" in result_box:
                raise result_box["error"]
            result = result_box.get("result")
        except EmbeddedRuntimeError as exc:
            return self._error(503, exc)
        except Exception as exc:  # noqa: BLE001 - provider errors stay actionable
            if cancel_event.is_set() or "cancelled" in str(exc).lower():
                return self._chat_cancelled_response(request_id)
            message = _safe_message(exc)
            if not message or message == "request failed":
                message = "the local model could not answer"
            return self._error(503, message)
        finally:
            with self._chat_cancel_lock:
                if self._chat_cancel_events.get(request_id) is cancel_event:
                    self._chat_cancel_events.pop(request_id, None)
        text = _extract_reply_text(result).strip()
        try:
            last_user = next(
                (
                    item.content
                    for item in reversed(messages)
                    if isinstance(item, Message) and item.role == "user"
                ),
                "",
            )
            if body.get("save_history") is True and last_user and text:
                self._append_chat_history(
                    last_user, text, expected_generation=history_generation
                )
        except Exception:  # noqa: BLE001 - chat still works if history cannot be saved
            pass
        routing = self._remember_chat_source(provider)
        response: Dict[str, Any] = {"ok": True, "content": text}
        if sources:
            response["sources"] = copy.deepcopy(sources)
        if routing:
            response["routing"] = routing
        if isinstance(self._last_chat_source, Mapping):
            response["source"] = copy.deepcopy(self._last_chat_source)
        response["runtime"] = self._runtime_status_safe()
        try:
            with self._chat_history_lock:
                response["memory"] = self._chat_memory_from_state(self._chat_history_state())
        except Exception:  # noqa: BLE001 - chat still works without memory stats
            pass
        personality = self._learning_personality()
        if personality:
            def _safe_count(key: str) -> int:
                try:
                    return max(0, int(personality.get(key) or 0))
                except (TypeError, ValueError):
                    return 0

            response["personality"] = {
                "name": personality.get("name") or "OffGrid Guide",
                "voice": personality.get("voice") or "",
                "style": personality.get("style") or "mixed",
                "experience": personality.get("experience") or "beginner",
                "preferred_games": list(personality.get("preferred_games") or []),
                "traits": list(personality.get("traits") or []),
                "correct_games": _safe_count("correct_games"),
                "wrong_games": _safe_count("wrong_games"),
            }
        return 200, response

    def _model_health_payload(self) -> Dict[str, Any]:
        inspector = getattr(self.runtime, "inspect_health", None)
        if not callable(inspector):
            return {
                "ok": True,
                "healthy": None,
                "supported": False,
                "issues": [],
                "message": "Model health inspection is not available for this runtime.",
            }
        try:
            report = inspector()
            out = copy.deepcopy(report) if isinstance(report, Mapping) else {}
        except Exception as exc:  # noqa: BLE001 - keep the health panel usable
            return {
                "ok": False,
                "healthy": False,
                "error": _safe_message(exc) or "model health could not be checked",
                "issues": [],
            }
        out.setdefault("ok", True)
        out.setdefault("healthy", False)
        out.setdefault("issues", [])
        out["supported"] = True
        out["repair_available"] = True
        return out

    def _post_model_repair(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"allow_download", "model_key"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown model repair field: " + ", ".join(unknown))
        allow_download = body.get("allow_download", False)
        if not isinstance(allow_download, bool):
            raise RequestError("allow_download must be true or false")
        if allow_download is not True:
            raise RequestError(
                "allow_download=true is required to repair the engine or model file"
            )
        raw_key = body.get("model_key")
        model_key = ""
        if raw_key is not None:
            if not isinstance(raw_key, str) or len(raw_key.strip()) > 64:
                raise RequestError("model_key must be short text")
            model_key = raw_key.strip().lower()
        repaired = getattr(self.runtime, "repair_health", None)
        if not callable(repaired):
            return self._error(503, "model repair is not available for this runtime")
        paused = self._check_heavy_job()
        if paused:
            return paused
        try:
            result = repaired(model_key=model_key, allow_download=True)
        except EmbeddedRuntimeError as exc:
            message = _safe_message(exc)
            lowered = message.lower()
            if "permission" in lowered or "unknown local model" in lowered or "does not fit" in lowered:
                return self._error(400, message)
            return self._error(503, message)
        out = copy.deepcopy(result) if isinstance(result, Mapping) else {}
        out.setdefault("ok", True)
        out["runtime"] = self._runtime_status_safe()
        return 200, out

    def _post_model_proof(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"allow_download", "model_key"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown model proof field: " + ", ".join(unknown))
        allow_download = body.get("allow_download", False)
        if not isinstance(allow_download, bool):
            raise RequestError("allow_download must be true or false")
        raw_key = body.get("model_key")
        model_key: Optional[str] = None
        if raw_key is not None:
            if not isinstance(raw_key, str) or not raw_key.strip() or len(raw_key.strip()) > 64:
                raise RequestError("model_key must be text and 64 characters or fewer")
            if any(ord(ch) < 33 or ord(ch) == 127 for ch in raw_key.strip()):
                raise RequestError("model_key is not valid")
            model_key = raw_key.strip().lower()
        paused = self._check_heavy_job()
        if paused:
            return paused
        try:
            card = run_model_proof(
                self.runtime, model_key=model_key, allow_download=allow_download
            )
        except ValueError as exc:
            raise RequestError(str(exc)) from None
        except EmbeddedRuntimeError as exc:
            message = _safe_message(exc)
            lowered = message.lower()
            if any(
                token in lowered
                for token in ("unknown local model", "does not fit", "permission", "explicit permission")
            ):
                return self._error(400, message)
            return self._error(503, message)
        if not isinstance(card, dict):
            return self._error(500, "the model proof returned no result")
        card = copy.deepcopy(card)
        summary = fit_card_summary(card)
        if not card.get("ok"):
            reason = str(card.get("reason") or "")
            message = _safe_message(
                card.get("message") or card.get("error") or "the model proof did not finish"
            )
            status = 409 if reason == "permission_required" else 503
            return status, {
                "ok": False,
                "error": message,
                "code": status,
                "reason": reason,
                "card": card,
                "fit_card": summary,
                "runtime": self._runtime_status_safe(),
            }
        return 200, {
            "ok": True,
            "card": card,
            "fit_card": summary,
            "runtime": self._runtime_status_safe(),
        }

    def _post_model_peer_settings(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"allow_peer", "mode", "peer_name"} | set(LOCAL_ENDPOINT_FIELDS)
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown peer setting: " + ", ".join(unknown))
        if not body:
            raise RequestError("no peer settings were changed")
        previous = dict(self._load_peer_settings())
        previous_route = self._active_route_for_settings(previous)
        updated = dict(previous)
        if "allow_peer" in body:
            if not isinstance(body.get("allow_peer"), bool):
                raise RequestError("allow_peer must be true or false")
            updated["allow_peer"] = body["allow_peer"]
        if "mode" in body:
            if not isinstance(body.get("mode"), str):
                raise RequestError("mode must be text")
            mode = body["mode"].strip().lower()
            if mode not in ("embedded", "auto", "peer"):
                raise RequestError("mode must be embedded, auto or peer")
            updated["mode"] = mode
        if "peer_name" in body:
            raw_name = body.get("peer_name")
            if raw_name is None:
                raw_name = ""
            if not isinstance(raw_name, str):
                raise RequestError("peer_name must be text")
            name = raw_name.strip()
            if len(name) > 80 or any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
                raise RequestError("peer_name is not valid")
            updated["peer_name"] = name
        try:
            updated = apply_local_endpoint_update(updated, body)
        except LocalEndpointError as exc:
            raise RequestError(str(exc)) from None
        if (
            "allow_peer" in body
            and not updated.get("allow_peer")
            and "mode" not in body
            and updated.get("mode") != "embedded"
        ):
            updated["mode"] = "embedded"
        if updated.get("mode") in ("auto", "peer") and not updated.get("allow_peer"):
            raise RequestError("allow_peer=true is required before choosing auto or peer mode")
        self._save_peer_settings(updated)
        new_route = self._active_route_for_settings(updated)
        event = local_endpoint_change_event(previous, updated, previous_route, new_route)
        if event:
            self._activity_log_record("endpoint", event[0], event[1])
        return 200, self._peer_status_payload()

    def _post_model_local_endpoint_check(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        try:
            result = run_local_endpoint_check(body)
        except LocalEndpointError as exc:
            self._activity_log_record(
                "endpoint", "Loopback endpoint check failed", str(exc)
            )
            raise RequestError(str(exc)) from None
        if not result.get("ok"):
            self._activity_log_record(
                "endpoint",
                "Loopback endpoint check failed",
                local_endpoint_failure_detail(result),
            )
        return 200, result

    # -- learning -------------------------------------------------------
    def _post_learning_profile(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        raw: Any = body
        if set(body) == {"profile"} and isinstance(body.get("profile"), Mapping):
            raw = body.get("profile")
        elif set(body) == {"answers"} and isinstance(body.get("answers"), Mapping):
            raw = body.get("answers")
        answers = _map_learning_preferences(raw)
        snapshot = self._learning_state_snapshot()
        try:
            profile = self.learning.save_profile(answers)
            self._sync_system_from_learning(profile)
        except BaseException:
            self._restore_learning_state(snapshot)
            raise
        return 200, {"ok": True, "profile": profile}

    def _post_learning_topic(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"title", "description", "domain"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown topic field: " + ", ".join(unknown))
        title = body.get("title")
        description = body.get("description", "")
        domain = body.get("domain", "custom")
        if not isinstance(title, str) or not title.strip():
            raise RequestError("a topic title is required")
        if not isinstance(description, str):
            raise RequestError("description must be text")
        if not isinstance(domain, str) or not domain.strip():
            domain = "custom"
        snapshot = self._learning_state_snapshot()
        try:
            topic = self.learning.add_custom_topic(title.strip(), description.strip(), domain.strip().lower())
            self._sync_system_from_learning(self.learning.profile())
        except BaseException:
            self._restore_learning_state(snapshot)
            raise
        return 200, {"ok": True, "topic": topic}

    def _post_learning_order(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"order"} or not isinstance(body.get("order"), list):
            raise RequestError("order must be a list of topic ids")
        snapshot = self._learning_state_snapshot()
        try:
            profile = self.learning.reorder_plan(body["order"])
            self._sync_system_from_learning(profile)
        except BaseException:
            self._restore_learning_state(snapshot)
            raise
        return 200, {"ok": True, "profile": profile, "plan": self.learning.plan(limit=200)}

    def _start_learning_ai(self) -> Tuple[Any, str]:
        try:
            provider = self._prepare_chat_provider()
            return provider, ""
        except Exception as exc:  # noqa: BLE001 - offline lessons always work
            if self._local_endpoint_active():
                message = (
                    "The loopback local-model endpoint is not available right now, so "
                    "the safe offline lesson bank was used. "
                )
            else:
                message = (
                    "The embedded model is not available right now, so the safe offline "
                    "lesson bank was used. "
                )
            return None, message + _safe_message(exc)

    def _post_learning_project(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"project", "template", "project_template"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown project field: " + ", ".join(unknown))
        if "template" in body and "project_template" in body:
            raise RequestError("use template or project_template, not both")
        if "project" not in body and "template" not in body and "project_template" not in body:
            raise RequestError("project is required")
        raw_project = body.get("project", "")
        if raw_project is None:
            project = ""
        elif isinstance(raw_project, str):
            project = _optional_text(raw_project, "project", 160) or ""
        else:
            raise RequestError("project must be text")
        template_present = "template" in body or "project_template" in body
        template: Optional[str] = None
        if template_present:
            raw_template = body.get("template") if "template" in body else body.get("project_template")
            if raw_template is None:
                template = ""
            elif isinstance(raw_template, str):
                template = (_optional_text(raw_template, "template", 64) or "").lower()
            else:
                raise RequestError("template must be text")
        snapshot = self._learning_state_snapshot()
        try:
            saved = self.learning.set_project(
                project, template if template_present else None
            )
        except BaseException:
            self._restore_learning_state(snapshot)
            raise
        try:
            overview = self.learning.project_overview()
        except Exception:  # noqa: BLE001 - optional overview
            overview = {}
        out: Dict[str, Any] = {
            "ok": True,
            "profile": copy.deepcopy(saved) if isinstance(saved, dict) else saved,
            "project": copy.deepcopy(overview) if isinstance(overview, dict) else {},
        }
        try:
            out["plan"] = self.learning.plan(limit=200)
        except Exception:  # noqa: BLE001
            pass
        return 200, out

    def _post_learning_start(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"topic_id", "use_ai", "style", "game_template", "template"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown lesson field: " + ", ".join(unknown))
        topic_id = body.get("topic_id")
        if topic_id is not None and not isinstance(topic_id, str):
            raise RequestError("topic_id must be text or null")
        use_ai = body.get("use_ai", False)
        if not isinstance(use_ai, bool):
            raise RequestError("use_ai must be true or false")
        style = body.get("style")
        if style is not None and not isinstance(style, str):
            raise RequestError("style must be text")
        game_template = body.get("game_template")
        if game_template is None:
            game_template = body.get("template")
        if game_template is not None:
            if not isinstance(game_template, str):
                raise RequestError("game_template must be text")
            game_template = game_template.strip().lower()
            if game_template and game_template not in {
                str(item.get("id")) for item in learning_content.GAME_TEMPLATES
            }:
                raise RequestError("unknown game_template")
            if not game_template:
                game_template = None
        if use_ai:
            paused = self._check_heavy_job()
            if paused:
                return paused
        provider = None
        ai_note = ""
        if use_ai:
            provider, ai_note = self._start_learning_ai()
        sources: List[Dict[str, str]] = []
        try:
            profile_state = self.learning.profile()
            custom_topics = (
                profile_state.get("custom_topics")
                if isinstance(profile_state, Mapping)
                else []
            )
            query_id = ""
            query_title = ""
            if isinstance(topic_id, str) and topic_id.strip():
                query_id = topic_id.strip()
                try:
                    chosen = learning_content.topic_by_id(query_id, custom_topics or [])
                except Exception:  # noqa: BLE001
                    chosen = None
                if isinstance(chosen, Mapping):
                    query_title = str(chosen.get("title") or "")
            else:
                plan_rows = self.learning.plan(limit=1)
                if isinstance(plan_rows, list) and plan_rows and isinstance(plan_rows[0], Mapping):
                    query_id = str(plan_rows[0].get("topic_id") or "")
                    query_title = str(plan_rows[0].get("title") or "")
            sources = self._manual_sources_for_topic(query_id, query_title)
        except Exception:  # noqa: BLE001 - manual citations are optional
            sources = []
        start_kwargs: Dict[str, Any] = {
            "topic_id": topic_id.strip() if isinstance(topic_id, str) and topic_id.strip() else None,
            "provider": provider,
            "style": style,
            "game_template": game_template,
        }
        if sources:
            try:
                if "sources" in inspect.signature(self.learning.start_session).parameters:
                    start_kwargs["sources"] = sources
            except (TypeError, ValueError):
                pass
        session = self.learning.start_session(**start_kwargs)
        if provider is not None:
            self._remember_chat_source(provider)
        if isinstance(session, dict):
            self._attach_due_reviews(session.get("progress"))
            if ai_note:
                session["ai_note"] = ai_note
                note = str(session.get("generation_note") or "").strip()
                session["generation_note"] = (note + " " if note else "") + ai_note
            out = {"ok": True, **session}
            return 200, out
        return 200, {"ok": True, "lesson": session}

    def _post_learning_quick_start(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"goal", "topic_id", "style"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown quick start field: " + ", ".join(unknown))
        goal = body.get("goal")
        if goal is not None and not isinstance(goal, str):
            raise RequestError("goal must be text")
        topic_id = body.get("topic_id")
        if topic_id is not None and not isinstance(topic_id, str):
            raise RequestError("topic_id must be text")
        style = body.get("style")
        if style is not None and not isinstance(style, str):
            raise RequestError("style must be text")
        starter = getattr(self.learning, "start_quick_start", None)
        if not callable(starter):
            return self._error(503, "quick start missions are not available yet")
        session = starter(goal=goal, topic_id=topic_id, style=style)
        if isinstance(session, dict):
            out = {"ok": True, **copy.deepcopy(session)}
            self._attach_due_reviews(out.get("progress"))
            return 200, out
        return 200, {"ok": True, "lesson": session}

    def _post_learning_practice(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"limit", "topic_id", "game_type"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown practice field: " + ", ".join(unknown))
        limit = body.get("limit", 4)
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise RequestError("limit must be a whole number between 2 and 6")
        if limit < 2 or limit > 6:
            raise RequestError("limit must be between 2 and 6")
        topic_id = body.get("topic_id", "")
        if topic_id is None:
            topic_id = ""
        if not isinstance(topic_id, str):
            raise RequestError("topic_id must be text")
        game_type = body.get("game_type", "")
        if game_type is None:
            game_type = ""
        if not isinstance(game_type, str):
            raise RequestError("game_type must be text")
        starter = getattr(self.learning, "start_practice_session", None)
        if not callable(starter):
            return self._error(503, "practice games are not available yet")
        kwargs: Dict[str, Any] = {"limit": limit}
        try:
            params = inspect.signature(starter).parameters
            accepts_any = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        except (TypeError, ValueError):
            params = {}
            accepts_any = True
        if topic_id.strip():
            if "topic_id" in params or accepts_any:
                kwargs["topic_id"] = topic_id.strip()
            else:
                raise RequestError("topic practice filters are not available yet")
        if game_type.strip() and game_type.strip().lower() not in ("mixed", "auto"):
            if "game_type" in params or accepts_any:
                kwargs["game_type"] = game_type.strip().lower()
            else:
                raise RequestError("game type practice filters are not available yet")
        session = starter(**kwargs)
        if isinstance(session, dict):
            out = {"ok": True, **copy.deepcopy(session)}
            self._attach_due_reviews(out.get("progress"))
            return 200, out
        return 200, {"ok": True, "lesson": session}

    def _post_learning_topic_update(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"topic_id", "title", "description", "domain"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown topic update field: " + ", ".join(unknown))
        topic_id = body.get("topic_id")
        if not isinstance(topic_id, str) or not topic_id.strip():
            raise RequestError("topic_id is required")
        updater = getattr(self.learning, "update_custom_topic", None)
        if not callable(updater):
            return self._error(503, "custom topic editing is not available yet")
        snapshot = self._learning_state_snapshot()
        try:
            topic = updater(
                topic_id.strip(),
                title=body.get("title"),
                description=body.get("description"),
                domain=body.get("domain"),
            )
            self._sync_system_from_learning(self.learning.profile())
        except BaseException:
            self._restore_learning_state(snapshot)
            raise
        profile = self.learning.profile()
        return 200, {
            "ok": True,
            "topic": copy.deepcopy(topic),
            "profile": profile,
            "topics": self._topics(profile),
        }

    def _post_learning_topic_archive(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"topic_id", "archived"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown topic archive field: " + ", ".join(unknown))
        topic_id = body.get("topic_id")
        if not isinstance(topic_id, str) or not topic_id.strip():
            raise RequestError("topic_id is required")
        archived = body.get("archived", True)
        if not isinstance(archived, bool):
            raise RequestError("archived must be true or false")
        archiver = getattr(self.learning, "archive_custom_topic", None)
        if not callable(archiver):
            return self._error(503, "custom topic archiving is not available yet")
        snapshot = self._learning_state_snapshot()
        try:
            topic = archiver(topic_id.strip(), archived=archived)
            self._sync_system_from_learning(self.learning.profile())
        except BaseException:
            self._restore_learning_state(snapshot)
            raise
        profile = self.learning.profile()
        return 200, {
            "ok": True,
            "topic": copy.deepcopy(topic),
            "profile": profile,
            "topics": self._topics(profile),
        }

    def _post_learning_topic_delete(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"topic_id"}:
            raise RequestError("topic_id is required")
        topic_id = body.get("topic_id")
        if not isinstance(topic_id, str) or not topic_id.strip():
            raise RequestError("topic_id is required")
        deleter = getattr(self.learning, "delete_custom_topic", None)
        if not callable(deleter):
            return self._error(503, "custom topic deletion is not available yet")
        snapshot = self._learning_state_snapshot()
        try:
            result = deleter(topic_id.strip())
            self._sync_system_from_learning(self.learning.profile())
        except BaseException:
            self._restore_learning_state(snapshot)
            raise
        profile = self.learning.profile()
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out.update({"ok": True, "profile": profile, "topics": self._topics(profile)})
        return 200, out

    def _post_learning_weak_spot_clear(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"topic_id", "weak_key"}:
            raise RequestError("topic_id and weak_key are required")
        clearer = getattr(self.learning, "clear_weak_spot", None)
        if not callable(clearer):
            return self._error(503, "weak spot updates are not available yet")
        result = clearer(body.get("topic_id"), body.get("weak_key"))
        if isinstance(result, dict) and isinstance(result.get("progress"), dict):
            out = copy.deepcopy(result)
            self._attach_due_reviews(out["progress"])
        elif isinstance(result, dict):
            out = {"progress": copy.deepcopy(result)}
            self._attach_due_reviews(out["progress"])
        else:
            out = {"progress": self._learning_progress()}
        out["ok"] = True
        return 200, out

    def _post_learning_review_postpone(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"topic_id", "days"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown review postpone field: " + ", ".join(unknown))
        topic_id = body.get("topic_id")
        if not isinstance(topic_id, str) or not topic_id.strip():
            raise RequestError("topic_id is required")
        days = body.get("days", 1)
        if isinstance(days, bool) or not isinstance(days, int) or days < 1 or days > 30:
            raise RequestError("days must be a whole number from 1 to 30")
        postponer = getattr(self.learning, "postpone_review", None)
        if not callable(postponer):
            return self._error(503, "review postpone is not available yet")
        result = postponer(topic_id.strip(), days=days)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        if isinstance(out.get("progress"), dict):
            self._attach_due_reviews(out["progress"])
        try:
            out["review_planner"] = copy.deepcopy(self.learning.review_planner())
        except Exception:  # noqa: BLE001 - optional planner
            out["review_planner"] = {"due": [], "upcoming": []}
        out["ok"] = True
        return 200, out

    def _post_learning_answer(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"lesson_id", "step_index", "response"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown answer field: " + ", ".join(unknown))
        if "step_index" not in body or "response" not in body:
            raise RequestError("step_index and response are required")
        lesson_id = body.get("lesson_id")
        if lesson_id is None or lesson_id == "" or lesson_id == "@active":
            active = self.learning.active_lesson()
            if not isinstance(active, dict) or not active.get("lesson_id"):
                return self._error(409, "there is no active lesson; start a session first")
            lesson_id = active["lesson_id"]
        if not isinstance(lesson_id, str):
            raise RequestError("lesson_id must be text")
        step_index = body.get("step_index")
        if step_index is None:
            raise RequestError("step_index must be a whole number")
        step_number = _bounded_integer(
            step_index, "step_index", 0, 0, 100_000
        )
        try:
            result = self.learning.answer(lesson_id.strip(), step_number, body.get("response"))
        except LearningError as exc:
            message = str(exc)
            lowered = message.lower()
            if "not active" in lowered or "start a session" in lowered:
                return self._error(409, message)
            return self._error(400, message)
        if isinstance(result, dict):
            result = copy.deepcopy(result)
            self._attach_due_reviews(result.get("progress"))
            out = {"ok": True, **result}
            return 200, out
        return 200, {"ok": True, "result": result}

    def _post_learning_reset(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if body.get("confirm") is not True:
            raise RequestError("confirm=true is required to reset learning progress")
        unknown = sorted(set(body) - {"confirm"})
        if unknown:
            raise RequestError("unknown reset field: " + ", ".join(unknown))
        progress = self.learning.reset_progress()
        if isinstance(progress, dict):
            progress = copy.deepcopy(progress)
            self._attach_due_reviews(progress)
        return 200, {"ok": True, "progress": progress}

    def _post_learning_delete(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if body.get("confirm") is not True:
            raise RequestError("confirm=true is required to delete all learning data")
        unknown = sorted(set(body) - {"confirm"})
        if unknown:
            raise RequestError("unknown delete field: " + ", ".join(unknown))
        if self._chat_history_unsafe():
            raise RequestError("the chat history file must be a regular local file")
        # Clear chat first so a failed write cannot leave deleted chat history behind.
        chat_cleared = self._reset_all_chat_threads()
        self.learning.delete_all(confirm=True)
        return 200, {
            "ok": True,
            "deleted": True,
            "chat_history_cleared": chat_cleared,
            "profile": self.learning.profile(),
            "progress": self._learning_progress(),
        }

    # -- security -------------------------------------------------------
    def _post_security_event(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"kind", "title", "detail", "severity"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown security event field: " + ", ".join(unknown))
        kind = body.get("kind", "note")
        title = body.get("title")
        detail = body.get("detail", "")
        severity = body.get("severity", "info")
        if not isinstance(kind, str) or not isinstance(title, str) or not isinstance(detail, str):
            raise RequestError("kind, title and detail must be text")
        if not isinstance(severity, str):
            raise RequestError("severity must be text")
        event = self.security.add_event(
            kind=kind.strip().lower() or "note",
            title=title,
            detail=detail,
            severity=severity.strip().lower() or "info",
        )
        return 200, {"ok": True, "event": event}

    def _post_security_ack(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown acknowledge field: " + ", ".join(unknown))
        event_id = body.get("id")
        if event_id is not None and not isinstance(event_id, str):
            raise RequestError("id must be text")
        target = event_id.strip() if isinstance(event_id, str) and event_id.strip() else None
        changed = self.security.acknowledge(target)
        return 200, {"ok": True, "changed": changed, "acknowledged": changed}

    # -- drones ---------------------------------------------------------
    def _post_drone_add(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {
            "name",
            "kind",
            "endpoint",
            "serial",
            "camera_url",
            "notes",
            "geofence",
            "capabilities",
            "keep_out",
            "person_rule",
        }
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown drone field: " + ", ".join(unknown))
        drone = self.drones.add_drone(
            name=body.get("name"),
            kind=body.get("kind", "simulator"),
            endpoint=body.get("endpoint", ""),
            serial=body.get("serial", ""),
            camera_url=body.get("camera_url", ""),
            notes=body.get("notes", ""),
            geofence=body.get("geofence"),
            capabilities=body.get("capabilities"),
            keep_out=body.get("keep_out"),
            person_rule=body.get("person_rule"),
        )
        return 200, {"ok": True, "drone": drone}

    def _post_drone_update(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if "id" not in body:
            raise RequestError("a drone id is required")
        allowed = {
            "id",
            "name",
            "kind",
            "endpoint",
            "serial",
            "camera_url",
            "notes",
            "geofence",
            "capabilities",
            "keep_out",
            "person_rule",
        }
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown drone field: " + ", ".join(unknown))
        drone_id = body.get("id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("a drone id is required")
        fields = {key: value for key, value in body.items() if key != "id"}
        drone = self.drones.update_drone(drone_id.strip(), **fields)
        return 200, {"ok": True, "drone": drone}

    def _single_flight_busy(self, drone_id: str) -> bool:
        """Return True when a single auto-fly request is flying this drone."""
        if not drone_id:
            return False
        with self._single_flight_lock:
            if drone_id in self._single_flight_drones:
                return True
        try:
            if not self.drone_runs.active():
                return False
            run = self.drone_runs.latest()
        except Exception:  # noqa: BLE001 - the guard is best effort
            return False
        if not isinstance(run, Mapping) or run.get("state") != "running":
            return False
        mission_id = str(run.get("mission_id") or "")
        if not mission_id:
            return False
        try:
            mission = self.drones.get_mission(mission_id)
        except DroneError:
            return False
        return mission.get("drone_id") == drone_id

    def _preserve_agent_before_remove(self, drone_id: str) -> Tuple[str, str]:
        """Keep a removed drone's agent on a free hub or spare drone first."""
        try:
            hubs = self.hub_personas.views().get("hubs") or []
        except Exception:  # noqa: BLE001 - try a spare drone below
            hubs = []
        for hub in reversed(hubs):
            hub_id = str(hub.get("hub_id") or "")
            if not hub_id:
                continue
            source = str(hub.get("source_drone_id") or "")
            if hub.get("occupied") and source != drone_id:
                continue
            try:
                self.hub_personas.host_agent(hub_id, drone_id)
                return "hub", hub_id
            except Exception:  # noqa: BLE001 - try the next hub or a spare drone
                continue
        try:
            source_name = str(self.drones.get_drone(drone_id).get("name") or drone_id)
            exported = self.drone_agents.export_agent(drone_id)
        except (DroneError, DroneAgentError):
            source_name = drone_id
            exported = None
        if exported is not None:
            try:
                drones = self.drones.list_drones()
            except Exception:  # noqa: BLE001
                drones = []
            for drone in drones if isinstance(drones, list) else []:
                if not isinstance(drone, Mapping):
                    continue
                spare_id = str(drone.get("id") or "")
                if not spare_id or spare_id == drone_id:
                    continue
                try:
                    if self.drone_agents.get_agent(spare_id):
                        continue
                except DroneAgentError:
                    continue
                if self.drone_swarms.drone_busy(spare_id) or self._single_flight_busy(spare_id):
                    continue
                try:
                    self.drone_agents.import_agent(
                        spare_id,
                        exported,
                        extra_memory=f"Took over from {source_name} after it was removed.",
                    )
                    return "drone", spare_id
                except DroneAgentError:
                    continue
        raise SwarmError(
            "to keep this drone's agent, free a hub or add a spare drone; the drone was not removed",
            409,
        )

    def _post_drone_remove(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"id"}:
            raise RequestError("id is required")
        drone_id = body.get("id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("a drone id is required")
        clean_id = drone_id.strip()
        preserved_hub = ""
        preserved_drone = ""
        try:
            has_agent = bool(self.drone_agents.get_agent(clean_id))
        except DroneAgentError:
            has_agent = False
        if has_agent:
            kind, target_id = self._preserve_agent_before_remove(clean_id)
            if kind == "hub":
                preserved_hub = target_id
            elif kind == "drone":
                preserved_drone = target_id
        removed = self.drones.remove_drone(clean_id)
        if not removed:
            return self._error(404, "no saved drone with that id")
        try:
            self.drone_swarms.remove_for_drone(clean_id)
        except SwarmError:
            pass
        try:
            self.drone_agents.remove_for_drone(clean_id)
        except DroneAgentError:
            pass
        try:
            self.drone_watches.remove_for_drone(clean_id)
        except DroneWatchError:
            pass
        out: Dict[str, Any] = {"ok": True, "removed": True}
        if preserved_hub:
            out["preserved_on_hub"] = preserved_hub
        if preserved_drone:
            out["preserved_on_drone"] = preserved_drone
        return 200, out

    def _post_drone_telemetry(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"id"}:
            raise RequestError("id is required")
        drone_id = body.get("id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("a drone id is required")
        telemetry = self.drones.telemetry(drone_id.strip())
        return 200, {"ok": True, "telemetry": telemetry}

    def _post_drone_plan(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {
            "drone_id",
            "waypoints",
            "altitude_m",
            "speed_mps",
            "purpose",
            "payload",
            "geofence",
        }
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown mission field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        mission = self.drones.plan_mission(
            drone_id=drone_id.strip(),
            waypoints=body.get("waypoints"),
            altitude_m=body.get("altitude_m", 30.0),
            speed_mps=body.get("speed_mps", 5.0),
            purpose=body.get("purpose", "inspection"),
            payload=body.get("payload", "camera"),
            geofence=body.get("geofence"),
        )
        return 200, {"ok": True, "mission": mission}

    def _post_drone_preflight(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        mission_fields = {
            "id",
            "drone_id",
            "waypoints",
            "altitude_m",
            "speed_mps",
            "purpose",
            "payload",
            "geofence",
        }
        allowed = {"mission_id", "mission", "telemetry"} | mission_fields
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown preflight field: " + ", ".join(unknown))
        telemetry_override: Optional[Dict[str, Any]] = None
        telemetry_warnings: List[str] = []
        if "telemetry" in body:
            raw_telemetry = body.get("telemetry")
            if not isinstance(raw_telemetry, Mapping):
                raise RequestError("telemetry must be an object")
            allowed_telemetry = {
                "battery_percent",
                "gps_satellites",
                "link_ok",
                "home_set",
                "altitude_m",
                "distance_m",
            }
            unknown_telemetry = sorted(set(raw_telemetry) - allowed_telemetry)
            if unknown_telemetry:
                raise RequestError(
                    "unknown telemetry field: " + ", ".join(unknown_telemetry)
                )
            if not raw_telemetry:
                raise RequestError("telemetry must contain at least one field")
            try:
                snapshot = normalize_telemetry(
                    dict(raw_telemetry), source="read-only telemetry inputs"
                )
            except DroneTelemetryError as exc:
                raise RequestError(str(exc)) from None
            telemetry_override = preflight_inputs(snapshot)
            telemetry_warnings = [
                str(item) for item in (snapshot.get("warnings") or []) if str(item)
            ]
        preflight_kwargs: Dict[str, Any] = {}
        if telemetry_override is not None:
            preflight_kwargs["telemetry_override"] = telemetry_override
        mission_id = body.get("mission_id")
        mission_obj = body.get("mission")
        saved_mission: Optional[Dict[str, Any]] = None
        if mission_id is not None:
            if not isinstance(mission_id, str) or not mission_id.strip():
                raise RequestError("mission_id must be text")
            missions = self.drones.missions()
            if isinstance(missions, list):
                saved_mission = next(
                    (
                        copy.deepcopy(item)
                        for item in missions
                        if isinstance(item, dict) and item.get("id") == mission_id.strip()
                    ),
                    None,
                )
            report = self.drones.preflight(mission_id.strip(), **preflight_kwargs)
        elif isinstance(mission_obj, Mapping):
            report = self.drones.preflight(dict(mission_obj), **preflight_kwargs)
        elif "drone_id" in body and "waypoints" in body:
            report = self.drones.preflight(
                {key: body[key] for key in mission_fields if key in body},
                **preflight_kwargs,
            )
        else:
            raise RequestError("mission_id or mission is required")
        return 200, {
            "ok": True,
            "preflight": report,
            "preflight_ok": bool(report.get("ok")) if isinstance(report, dict) else False,
            "mission": saved_mission,
            "telemetry_source": str(
                report.get("telemetry_source")
                if isinstance(report, dict) and report.get("telemetry_source")
                else ("read-only" if telemetry_override is not None else "saved")
            ),
            "telemetry_warnings": telemetry_warnings,
        }

    def _post_drone_execute(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"mission_id", "confirm"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown execute field: " + ", ".join(unknown))
        mission_id = body.get("mission_id")
        if not isinstance(mission_id, str) or not mission_id.strip():
            raise RequestError("mission_id is required")
        confirm = body.get("confirm", False)
        if not isinstance(confirm, bool):
            raise RequestError("confirm must be true or false")
        result = self.drones.execute_mission(
            mission_id.strip(), confirm=confirm, adapter=None
        )
        if not isinstance(result, dict):
            result = {"ok": False, "message": "the drone center returned no result"}
        out = copy.deepcopy(result)
        return 200, out

    def _post_drone_autopilot_plan(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {
            "drone_id",
            "goal",
            "center",
            "radius_m",
            "task_data",
            "wind_mps",
            "temp_c",
        }
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown AI plan field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        for field, low, high in (("wind_mps", 0.0, 25.0), ("temp_c", -30.0, 50.0)):
            if body.get(field) is not None:
                value = _finite_number(body.get(field), field)
                if value < low or value > high:
                    raise RequestError(f"{field} must be between {low:g} and {high:g}")
        paused = self._check_heavy_job()
        if paused:
            return paused
        try:
            provider = self._workbench_ai_provider()
        except Exception as exc:  # noqa: BLE001 - report the missing local model
            detail = _safe_message(exc)
            message = (
                "The AI drone planner needs the local model. Start the embedded model "
                "first, or enable the loopback local-model endpoint or trusted LAN peer."
            )
            if detail and detail != "request failed":
                message += " (" + detail + ")"
            return self._error(503, message)
        mission = self.autopilot.plan_mission_with_ai(
            drone_id.strip(),
            body.get("goal"),
            provider=provider,
            center=body.get("center"),
            radius_m=body.get("radius_m"),
            task_data=body.get("task_data", ""),
            wind_mps=body.get("wind_mps"),
            temp_c=body.get("temp_c"),
        )
        self._remember_chat_source(provider)
        return 200, {"ok": True, "mission": mission}

    def _post_drone_autopilot_fly(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {
            "mission_id",
            "confirm",
            "replies",
            "task_data",
            "surroundings",
            "telemetry",
        }
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown AI fly field: " + ", ".join(unknown))
        mission_id = body.get("mission_id")
        if not isinstance(mission_id, str) or not mission_id.strip():
            raise RequestError("mission_id is required")
        confirm = body.get("confirm", False)
        if not isinstance(confirm, bool):
            raise RequestError("confirm must be true or false")
        if self.drone_runs.active():
            raise DroneRunError("AI auto-fly is already running; wait for it to finish")
        mission = self.drones.get_mission(mission_id.strip())
        if self.drone_swarms.drone_busy(mission.get("drone_id")):
            raise DroneRunError(
                "AI auto-fly is already running for that drone; it is flying in a swarm"
            )
        paused = self._check_heavy_job()
        if paused:
            return paused
        provider: Any = None
        try:
            provider = self._workbench_ai_provider()
        except Exception:  # noqa: BLE001 - the fixed safety rules can still fly
            provider = None
        flight_drone_id = str(mission.get("drone_id") or "")
        with self._single_flight_lock:
            self._single_flight_drones.add(flight_drone_id)
        try:
            result = self.autopilot.auto_fly_mission(
                mission_id.strip(),
                confirm=confirm,
                provider=provider,
                replies=body.get("replies"),
                task_data=body.get("task_data", ""),
                surroundings=body.get("surroundings"),
                telemetry=body.get("telemetry"),
            )
        finally:
            with self._single_flight_lock:
                self._single_flight_drones.discard(flight_drone_id)
        if provider is not None:
            self._remember_chat_source(provider)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out.setdefault("ok", False)
        return 200, out

    def _post_drone_agent(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id", "name", "role", "style", "traits"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown agent field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        agent = self.drone_agents.save_agent(
            drone_id.strip(),
            name=body.get("name"),
            role=body.get("role", ""),
            style=body.get("style", "calm"),
            traits=body.get("traits"),
        )
        return 200, {"ok": True, "agent": agent}

    def _post_drone_agent_remove(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown agent field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        removed = self.drone_agents.remove_agent(drone_id.strip())
        if not removed:
            return self._error(404, "no saved agent for that drone")
        return 200, {"ok": True, "removed": True}

    def _post_drone_agent_forget(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown agent field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        cleared = self.drone_agents.forget_memories(drone_id.strip())
        return 200, {"ok": True, "cleared": cleared}

    def _post_drone_attachment_add(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id", "kind", "name", "notes"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown sense field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        attachment = self.drone_agents.add_attachment(
            drone_id.strip(),
            kind=body.get("kind"),
            name=body.get("name", ""),
            notes=body.get("notes", ""),
        )
        return 200, {
            "ok": True,
            "attachment": attachment,
            "attachments": self.drone_agents.attachments(drone_id.strip()),
        }

    def _post_drone_attachment_remove(
        self, body: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id", "attachment_id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown sense field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        attachment_id = body.get("attachment_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        if not isinstance(attachment_id, str) or not attachment_id.strip():
            raise RequestError("attachment_id is required")
        removed = self.drone_agents.remove_attachment(
            drone_id.strip(), attachment_id.strip()
        )
        if not removed:
            return self._error(404, "no saved sense with that id on this drone")
        removed_watches = 0
        try:
            removed_watches = self.drone_watches.remove_for_sense(
                drone_id.strip(), attachment_id.strip()
            )
        except DroneWatchError:
            removed_watches = 0
        return 200, {
            "ok": True,
            "removed": True,
            "removed_watches": removed_watches,
            "attachments": self.drone_agents.attachments(drone_id.strip()),
        }

    # -- state-sense watch rules -----------------------------------------
    def _post_drone_watch_add(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {
            "drone_id",
            "sense_id",
            "operator",
            "value",
            "field",
            "action",
            "name",
            "message",
            "severity",
            "cooldown_s",
            "enabled",
        }
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown watch field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        clean_id = drone_id.strip()
        watch = self.drone_watches.add_watch(
            clean_id,
            sense_id=body.get("sense_id"),
            operator=body.get("operator"),
            value=body.get("value"),
            field=body.get("field", ""),
            action=body.get("action", "alert"),
            name=body.get("name", ""),
            message=body.get("message", ""),
            severity=body.get("severity", ""),
            cooldown_s=body.get("cooldown_s", DEFAULT_COOLDOWN_S),
            enabled=body.get("enabled", True),
        )
        return 200, {
            "ok": True,
            "watch": watch,
            "watches": self.drone_watches.watches(clean_id),
        }

    def _post_drone_watch_remove(
        self, body: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id", "watch_id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown watch field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        watch_id = body.get("watch_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        if not isinstance(watch_id, str) or not watch_id.strip():
            raise RequestError("watch_id is required")
        if not self.drone_watches.remove_watch(drone_id.strip(), watch_id.strip()):
            return self._error(404, "no saved watch rule with that id on this drone")
        return 200, {
            "ok": True,
            "removed": True,
            "watches": self.drone_watches.watches(drone_id.strip()),
        }

    def _post_drone_watch_check(
        self, body: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id", "surroundings", "mission_id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown watch field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        if body.get("surroundings") is None:
            raise RequestError("surroundings is required")
        mission_id = body.get("mission_id", "")
        if mission_id is not None and not isinstance(mission_id, str):
            raise RequestError("mission_id must be text")
        clean_id = drone_id.strip()
        result = self.drone_watches.evaluate(
            clean_id, body.get("surroundings"), mission_id=mission_id or ""
        )
        out = copy.deepcopy(result)
        out["watches"] = self.drone_watches.watches(clean_id)
        out["watch_alerts"] = self.drone_watches.alerts(clean_id)
        return 200, out

    # -- live auto-fly runs ----------------------------------------------
    def _post_drone_autopilot_start(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {
            "mission_id",
            "confirm",
            "replies",
            "task_data",
            "surroundings",
            "telemetry",
        }
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown AI fly field: " + ", ".join(unknown))
        mission_id = body.get("mission_id")
        if not isinstance(mission_id, str) or not mission_id.strip():
            raise RequestError("mission_id is required")
        confirm = body.get("confirm", False)
        if not isinstance(confirm, bool):
            raise RequestError("confirm must be true or false")
        if confirm:
            raise RequestError("only simulator runs can start a live run")
        try:
            mission = self.drones.get_mission(mission_id.strip())
        except DroneError:
            mission = None
        if mission is not None and self.drone_swarms.drone_busy(mission.get("drone_id")):
            raise DroneRunError(
                "AI auto-fly is already running for that drone; it is flying in a swarm"
            )
        if body.get("surroundings") is not None:
            try:
                normalize_surroundings(body.get("surroundings"), simulated=True)
            except DroneAgentError as exc:
                raise RequestError(str(exc)) from None
        paused = self._check_heavy_job()
        if paused:
            return paused
        provider: Any = None
        try:
            provider = self._workbench_ai_provider()
        except Exception:  # noqa: BLE001 - the fixed safety rules can still fly
            provider = None
        run_body = {
            key: body.get(key)
            for key in ("replies", "task_data", "surroundings", "telemetry")
            if body.get(key) is not None
        }
        run = self.drone_runs.start(
            self.autopilot, mission_id.strip(), body=run_body, provider=provider
        )
        if provider is not None:
            self._remember_chat_source(provider)
        return 200, {"ok": True, "run": run}

    def _post_drone_autopilot_stop(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"run_id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown AI stop field: " + ", ".join(unknown))
        run_id = body.get("run_id")
        if run_id is not None and not isinstance(run_id, str):
            raise RequestError("run_id must be text")
        clean = run_id.strip() if isinstance(run_id, str) and run_id.strip() else None
        run = self.drone_runs.stop(clean)
        return 200, {"ok": True, "run": run}

    # -- agent memory journal and hails ----------------------------------
    def _drone_memory_payload(self, drone_id: str) -> Dict[str, Any]:
        memories = self.drone_agents.memories(drone_id)
        entries = memories if isinstance(memories, list) else []
        unreviewed = sum(
            1
            for item in entries
            if isinstance(item, dict) and not item.get("reviewed", True)
        )
        return {"memories": entries, "unreviewed_memories": unreviewed}

    def _post_drone_memory_update(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id", "memory_id", "text", "pinned", "reviewed"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown memory field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        memory_id = body.get("memory_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        if not isinstance(memory_id, str) or not memory_id.strip():
            raise RequestError("memory_id is required")
        memory = self.drone_agents.update_memory(
            drone_id.strip(),
            memory_id.strip(),
            text=body.get("text"),
            pinned=body.get("pinned"),
            reviewed=body.get("reviewed"),
        )
        payload = self._drone_memory_payload(drone_id.strip())
        return 200, {
            "ok": True,
            "memory": memory,
            "memories": payload["memories"],
            "unreviewed_memories": payload["unreviewed_memories"],
        }

    def _post_drone_memory_delete(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id", "memory_id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown memory field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        memory_id = body.get("memory_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        if not isinstance(memory_id, str) or not memory_id.strip():
            raise RequestError("memory_id is required")
        if not self.drone_agents.delete_memory(drone_id.strip(), memory_id.strip()):
            return self._error(404, "memory not found")
        payload = self._drone_memory_payload(drone_id.strip())
        return 200, {
            "ok": True,
            "deleted": True,
            "memories": payload["memories"],
            "unreviewed_memories": payload["unreviewed_memories"],
        }

    def _post_drone_memory_review(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id", "memory_ids"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown memory field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        changed = self.drone_agents.review_memories(
            drone_id.strip(), body.get("memory_ids")
        )
        payload = self._drone_memory_payload(drone_id.strip())
        return 200, {
            "ok": True,
            "changed": changed,
            "memories": payload["memories"],
            "unreviewed_memories": payload["unreviewed_memories"],
        }

    def _post_drone_hail_add(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id", "name", "text"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown hail field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        hail = self.drone_agents.add_hail(
            drone_id.strip(), name=body.get("name", ""), text=body.get("text")
        )
        return 200, {
            "ok": True,
            "hail": hail,
            "hails": self.drone_agents.hails(drone_id.strip()),
        }

    def _post_drone_hail_remove(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id", "hail_id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown hail field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        hail_id = body.get("hail_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        if not isinstance(hail_id, str) or not hail_id.strip():
            raise RequestError("hail_id is required")
        if not self.drone_agents.remove_hail(drone_id.strip(), hail_id.strip()):
            return self._error(404, "hail not found")
        return 200, {"ok": True, "hails": self.drone_agents.hails(drone_id.strip())}

    # -- drone speaker test and practice talk ----------------------------
    def _post_drone_speak(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id", "text", "hail_id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown speaker field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        result = self.autopilot.speak_test(
            drone_id.strip(), text=body.get("text"), hail_id=body.get("hail_id")
        )
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out["ok"] = True
        return 200, out

    def _post_drone_talk(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id", "message", "surroundings"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown talk field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        paused = self._check_heavy_job()
        if paused:
            return paused
        try:
            provider = self._workbench_ai_provider()
        except Exception as exc:  # noqa: BLE001 - report the missing local model
            detail = _safe_message(exc)
            message = (
                "Talking with the drone agent needs the local model. Start the embedded "
                "model first, or enable the loopback local-model endpoint or trusted LAN peer."
            )
            if detail and detail != "request failed":
                message += " (" + detail + ")"
            return self._error(503, message)
        result = self.autopilot.talk(
            drone_id.strip(),
            body.get("message"),
            provider=provider,
            surroundings=body.get("surroundings"),
        )
        self._remember_chat_source(provider)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out["ok"] = True
        return 200, out

    # -- drone swarms, hub personalities, and failover -------------------
    def _post_drone_swarm_create(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"name", "drone_ids", "mode", "goal"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown swarm field: " + ", ".join(unknown))
        swarm = self.drone_swarms.create_swarm(
            body.get("name", ""),
            body.get("drone_ids"),
            mode=body.get("mode", "sync"),
            goal=body.get("goal", ""),
        )
        return 200, {
            "ok": True,
            "swarm": swarm,
            "swarms": self.drone_swarms.views(),
        }

    def _post_drone_swarm_remove(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"swarm_id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown swarm field: " + ", ".join(unknown))
        swarm_id = body.get("swarm_id")
        if not isinstance(swarm_id, str) or not swarm_id.strip():
            raise RequestError("swarm_id is required")
        self.drone_swarms.remove_swarm(swarm_id.strip())
        return 200, {
            "ok": True,
            "removed": True,
            "swarms": self.drone_swarms.views(),
        }

    def _post_drone_swarm_mission(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"swarm_id", "drone_id", "mission_id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown swarm field: " + ", ".join(unknown))
        swarm = self.drone_swarms.assign_mission(
            body.get("swarm_id"), body.get("drone_id"), body.get("mission_id")
        )
        return 200, {"ok": True, "swarm": swarm}

    def _post_drone_swarm_start(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"swarm_id", "drone_id", "task_data", "surroundings"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown swarm field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        if drone_id is not None and not isinstance(drone_id, str):
            raise RequestError("drone_id must be text")
        paused = self._check_heavy_job()
        if paused:
            return paused
        provider: Any = None
        try:
            provider = self._workbench_ai_provider()
        except Exception:  # noqa: BLE001 - the fixed safety rules can still fly
            provider = None
        swarm = self.drone_swarms.start_swarm(
            body.get("swarm_id"),
            drone_id=drone_id,
            provider=provider,
            task_data=body.get("task_data", ""),
            surroundings=body.get("surroundings"),
        )
        if provider is not None:
            self._remember_chat_source(provider)
        return 200, {
            "ok": True,
            "swarm": swarm,
            "swarms": self.drone_swarms.views(),
        }

    def _post_drone_swarm_stop(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"swarm_id", "drone_id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown swarm field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        if drone_id is not None and not isinstance(drone_id, str):
            raise RequestError("drone_id must be text")
        swarm = self.drone_swarms.stop_swarm(body.get("swarm_id"), drone_id)
        return 200, {"ok": True, "swarm": swarm}

    def _post_drone_swarm_say(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"swarm_id", "drone_id", "text", "to_drone_id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown swarm field: " + ", ".join(unknown))
        result = self.drone_swarms.say(
            body.get("swarm_id"),
            body.get("drone_id"),
            body.get("text"),
            body.get("to_drone_id"),
        )
        return 200, result

    def _post_drone_hub_host(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"hub_id", "drone_id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown hub field: " + ", ".join(unknown))
        hub = self.hub_personas.host_agent(body.get("hub_id"), body.get("drone_id"))
        return 200, {
            "ok": True,
            "hub": hub,
            "hubs": self.hub_personas.views().get("hubs", []),
        }

    def _post_drone_hub_remove(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"hub_id"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown hub field: " + ", ".join(unknown))
        removed = self.hub_personas.remove_persona(body.get("hub_id"))
        return 200, {
            "ok": True,
            "removed": removed,
            "hubs": self.hub_personas.views().get("hubs", []),
        }

    def _post_drone_hub_talk(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"hub_id", "message", "surroundings"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown hub talk field: " + ", ".join(unknown))
        paused = self._check_heavy_job()
        if paused:
            return paused
        try:
            provider = self._workbench_ai_provider()
        except Exception as exc:  # noqa: BLE001 - report the missing local model
            detail = _safe_message(exc)
            message = (
                "Talking with the hub agent needs the local model. Start the embedded "
                "model first, or enable the loopback local-model endpoint or trusted LAN peer."
            )
            if detail and detail != "request failed":
                message += " (" + detail + ")"
            return self._error(503, message)
        result = self.hub_personas.talk(
            body.get("hub_id"),
            body.get("message"),
            provider=provider,
            surroundings=body.get("surroundings"),
        )
        self._remember_chat_source(provider)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out["ok"] = True
        return 200, out

    def _post_drone_agent_failover(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id", "target_drone_id", "hub_id", "replace"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown failover field: " + ", ".join(unknown))
        drone_id = body.get("drone_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        target = body.get("target_drone_id")
        hub_id = body.get("hub_id")
        if target is not None and not isinstance(target, str):
            raise RequestError("target_drone_id must be text")
        if hub_id is not None and not isinstance(hub_id, str):
            raise RequestError("hub_id must be text")
        result = self.hub_personas.failover(
            drone_id.strip(),
            target_drone_id=target,
            hub_id=hub_id,
            replace=body.get("replace", False),
        )
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out["hubs"] = self.hub_personas.views().get("hubs", [])
        return 200, out

    def _post_drone_hub_rehome(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"hub_id", "target_drone_id", "replace"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown hub rehome field: " + ", ".join(unknown))
        target = body.get("target_drone_id")
        if not isinstance(target, str) or not target.strip():
            raise RequestError("target_drone_id is required")
        result = self.hub_personas.rehome_from_hub(
            body.get("hub_id"), target.strip(), replace=body.get("replace", False)
        )
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out["hubs"] = self.hub_personas.views().get("hubs", [])
        return 200, out

    # -- finding follow-up actions ---------------------------------------
    def _drone_finding_parts(
        self, body: Dict[str, Any]
    ) -> Tuple[Dict[str, Any], str, Optional[Dict[str, Any]]]:
        drone_id = body.get("drone_id")
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise RequestError("drone_id is required")
        drone = self.drones.get_drone(drone_id.strip())
        raw = body.get("finding")
        if not isinstance(raw, str) or not raw.strip():
            raise RequestError("finding is required")
        finding = redact_secrets(_required_text(raw, "finding", 300), 300)
        mission: Optional[Dict[str, Any]] = None
        mission_id = body.get("mission_id")
        if mission_id is not None:
            if not isinstance(mission_id, str) or not mission_id.strip():
                raise RequestError("mission_id must be text")
            mission = self.drones.get_mission(mission_id.strip())
        return drone, finding, mission

    @staticmethod
    def _drone_mission_goal(mission: Optional[Mapping[str, Any]]) -> str:
        if not isinstance(mission, Mapping):
            return ""
        ai_plan = mission.get("ai_plan") if isinstance(mission.get("ai_plan"), Mapping) else {}
        goal = str(ai_plan.get("goal") or mission.get("purpose") or "")
        return re.sub(r"\s+", " ", goal).strip()[:200]

    def _post_drone_finding_incident(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id", "mission_id", "finding"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown finding field: " + ", ".join(unknown))
        drone, finding, mission = self._drone_finding_parts(body)
        drone_name = re.sub(r"\s+", " ", str(drone.get("name") or "Drone")).strip()[:60]
        goal = self._drone_mission_goal(mission)
        title = redact_secrets(drone_name + ": " + finding, 120)
        detail_parts: List[str] = []
        if goal:
            detail_parts.append("Mission: " + goal)
        detail_parts.append("Finding: " + finding)
        detail = redact_secrets(" | ".join(detail_parts), 600)
        event = self.security.add_event(
            kind="drone", title=title, detail=detail, severity="info"
        )
        return 200, {"ok": True, "event": event}

    def _post_drone_finding_note(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"drone_id", "mission_id", "finding"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown finding field: " + ", ".join(unknown))
        drone, finding, mission = self._drone_finding_parts(body)
        drone_name = re.sub(r"\s+", " ", str(drone.get("name") or "Drone")).strip()[:60]
        goal = self._drone_mission_goal(mission)
        title_base = (drone_name + " finding: " + finding).strip()
        lines = [
            "Drone: " + drone_name,
            "Date: " + time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
        ]
        if goal:
            lines.append("Mission: " + goal)
        lines.extend(["", "Finding: " + finding])
        text = "\n".join(lines)[:2000]
        result: Optional[Dict[str, Any]] = None
        last_error: Optional[LibraryError] = None
        for attempt in range(6):
            suffix = "" if attempt == 0 else f" ({attempt + 1})"
            title = (title_base[: 78 - len(suffix)] + suffix).strip()
            try:
                result = self.library.save_text(title, text, overwrite=False)
                break
            except LibraryError as exc:
                last_error = exc
                if "already exists" not in str(exc).lower():
                    raise
        if result is None:
            raise last_error or LibraryError("the finding note could not be saved")
        out = copy.deepcopy(result) if isinstance(result, dict) else {"title": title_base}
        out["ok"] = True
        return 200, {"ok": True, "note": out}

    # -- practice scenarios ----------------------------------------------
    def _post_drone_scenarios_run(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if body:
            raise RequestError("unknown scenario field: " + ", ".join(sorted(body)))
        from .drone_scenarios import run_scenarios

        result = run_scenarios()
        return 200, {"ok": True, **(result if isinstance(result, dict) else {})}

    # -- library --------------------------------------------------------
    def _post_library_search(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"query", "limit"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown search field: " + ", ".join(unknown))
        query = body.get("query")
        if not isinstance(query, str) or not query.strip():
            raise RequestError("a search query is required")
        limit = body.get("limit", 8)
        if limit is None:
            raise RequestError("limit must be a whole number")
        count = _bounded_integer(limit, "limit", 8, 1, 100)
        results = self.library.search(query.strip(), limit=count)
        return 200, {
            "ok": True,
            "query": query.strip(),
            "results": results if isinstance(results, list) else [],
        }

    def _post_library_read(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"path", "offset", "limit"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown read field: " + ", ".join(unknown))
        path = body.get("path")
        if not isinstance(path, str) or not path.strip():
            raise RequestError("a library path is required")
        offset = body.get("offset", 1)
        limit = body.get("limit", 200)
        if offset is None or limit is None:
            raise RequestError("offset and limit must be whole numbers")
        start = _bounded_integer(offset, "offset", 1, 1, 10_000_000)
        count = _bounded_integer(limit, "limit", 200, 1, 10_000)
        content = self.library.read(path.strip(), offset=start, limit=count)
        return 200, {
            "ok": True,
            "path": path.strip(),
            "content": content,
            "text": content,
        }

    def _post_library_save(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"title", "text", "overwrite", "tags"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown note field: " + ", ".join(unknown))
        title = body.get("title")
        text = body.get("text")
        overwrite = body.get("overwrite", False)
        if not isinstance(title, str) or not title.strip():
            raise RequestError("a note title is required")
        if not isinstance(text, str):
            raise RequestError("note text must be text")
        if not isinstance(overwrite, bool):
            raise RequestError("overwrite must be true or false")
        kwargs: Dict[str, Any] = {"overwrite": overwrite}
        if "tags" in body:
            kwargs["tags"] = body.get("tags")
        try:
            params = inspect.signature(self.library.save_text).parameters
            accepts_any = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        except (TypeError, ValueError):
            accepts_any = True
            params = {}
        if "tags" in kwargs and "tags" not in params and not accepts_any:
            raise RequestError("note tags are not available yet")
        result = self.library.save_text(title.strip(), text, **kwargs)
        if not isinstance(result, dict):
            result = {"path": "", "title": title.strip()}
        out = copy.deepcopy(result)
        out["ok"] = True
        return 200, out

    def _post_library_note_read(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"path"}:
            raise RequestError("path is required")
        path = body.get("path")
        if not isinstance(path, str) or not path.strip():
            raise RequestError("a note path is required")
        reader = getattr(self.library, "read_note", None)
        if not callable(reader):
            return self._error(503, "note reading is not available yet")
        result = reader(path.strip())
        note = copy.deepcopy(result) if isinstance(result, dict) else {}
        note.pop("ok", None)
        return 200, {**note, "ok": True, "note": note}

    def _post_library_note_update(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"path", "title", "text", "tags", "expected_version"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown note update field: " + ", ".join(unknown))
        path = body.get("path")
        if not isinstance(path, str) or not path.strip():
            raise RequestError("a note path is required")
        updater = getattr(self.library, "update_note", None)
        if not callable(updater):
            return self._error(503, "note editing is not available yet")
        expected_version = body.get("expected_version")
        if expected_version is not None and not isinstance(expected_version, str):
            raise RequestError("expected_version must be text")
        result = updater(
            path.strip(),
            title=body.get("title"),
            text=body.get("text"),
            tags=body.get("tags"),
            **(
                {"expected_version": expected_version}
                if "expected_version" in body
                else {}
            ),
        )
        note = copy.deepcopy(result) if isinstance(result, dict) else {}
        note.pop("ok", None)
        return 200, {**note, "ok": True, "note": note}

    def _post_library_note_delete(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"path", "confirm"}:
            raise RequestError("path and confirm are required")
        path = body.get("path")
        if not isinstance(path, str) or not path.strip():
            raise RequestError("a note path is required")
        if body.get("confirm") is not True:
            raise RequestError("confirm=true is required before deleting a note")
        deleter = getattr(self.library, "delete_note", None)
        if not callable(deleter):
            return self._error(503, "note deletion is not available yet")
        snapshot: Optional[Dict[str, Any]] = None
        reader = getattr(self.library, "read_note", None)
        if callable(reader):
            try:
                raw_note = reader(path.strip())
                if isinstance(raw_note, Mapping):
                    snapshot = {
                        "title": str(raw_note.get("title") or ""),
                        "text": str(raw_note.get("text") or ""),
                        "tags": list(raw_note.get("tags") or []) if isinstance(raw_note.get("tags"), list) else [],
                        "path": str(raw_note.get("path") or path.strip()),
                    }
            except Exception:  # noqa: BLE001 - deletion does not need undo data
                snapshot = None
        result = deleter(path.strip(), confirm=True)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out["ok"] = True
        if snapshot is not None and snapshot.get("text", "").strip():
            trashed = self._trash_add_safe(
                "note",
                snapshot["title"] or "Saved note",
                {"note": snapshot},
                original_path=str(snapshot.get("path") or path.strip()),
                detail="saved note · deleted note",
            )
            if trashed:
                out["trash"] = trashed
        return 200, out

    def _post_library_note_undo(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"path", "expected_version"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown note undo field: " + ", ".join(unknown))
        path = body.get("path")
        if not isinstance(path, str) or not path.strip():
            raise RequestError("a note path is required")
        undoer = getattr(self.library, "undo_note_update", None)
        if not callable(undoer):
            return self._error(503, "note undo is not available yet")
        expected_version = body.get("expected_version")
        if expected_version is not None and not isinstance(expected_version, str):
            raise RequestError("expected_version must be text")
        result = undoer(
            path.strip(),
            **(
                {"expected_version": expected_version}
                if expected_version is not None
                else {}
            ),
        )
        note = copy.deepcopy(result) if isinstance(result, dict) else {}
        note.pop("ok", None)
        return 200, {**note, "ok": True, "note": note}

    def _post_library_note_draft_save(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"key", "title", "text", "tags"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown note draft field: " + ", ".join(unknown))
        key = body.get("key")
        if not isinstance(key, str) or not key.strip():
            raise RequestError("a note draft key is required")
        title = body.get("title", "")
        text = body.get("text", "")
        if not isinstance(title, str) or not isinstance(text, str):
            raise RequestError("draft title and text must be text")
        tags = body.get("tags")
        if tags is not None and not isinstance(tags, (str, list, tuple)):
            raise RequestError("draft tags must be text or a list of tags")
        saver = getattr(self.library, "save_note_draft", None)
        if not callable(saver):
            return self._error(503, "note drafts are not available yet")
        result = saver(key.strip(), title=title, text=text, tags=tags)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out["ok"] = True
        return 200, out

    def _post_library_note_draft_delete(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"key"}:
            raise RequestError("key is required")
        key = body.get("key")
        if not isinstance(key, str) or not key.strip():
            raise RequestError("a note draft key is required")
        deleter = getattr(self.library, "delete_note_draft", None)
        if not callable(deleter):
            return self._error(503, "note drafts are not available yet")
        result = deleter(key.strip())
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out["ok"] = True
        return 200, out

    def _post_library_manuals_import_batch(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"paths"}:
            raise RequestError("paths is required")
        paths = body.get("paths")
        if not isinstance(paths, (list, tuple)) or not paths:
            raise RequestError("paths must be a non-empty list of manual files or folders")
        if len(paths) > 50:
            raise RequestError("at most 50 paths can be imported at once")
        clean_paths: List[str] = []
        for item in paths:
            if not isinstance(item, str) or not item.strip():
                raise RequestError("each manual path must be text")
            clean_paths.append(_local_path(item))
        importer = getattr(self.library, "import_manuals", None)
        if not callable(importer):
            return self._error(503, "batch manual import is not available yet")
        result = importer(clean_paths)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out.setdefault("ok", False)
        return 200, out

    # -- coding ---------------------------------------------------------
    def _post_coding_create(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"name", "template"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown project field: " + ", ".join(unknown))
        name = body.get("name")
        template = body.get("template", "blank")
        if not isinstance(name, str) or not name.strip():
            raise RequestError("a project name is required")
        if not isinstance(template, str):
            raise RequestError("template must be text")
        result = self.coding.create_project(name.strip(), template.strip().lower() or "blank")
        if not isinstance(result, dict):
            result = {"name": name.strip(), "template": template}
        out = copy.deepcopy(result)
        out["ok"] = True
        return 200, out

    def _post_coding_read(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"path"}:
            raise RequestError("path is required")
        path = body.get("path")
        if not isinstance(path, str) or not path.strip():
            raise RequestError("a file path is required")
        result = self.coding.read_file(path.strip())
        if not isinstance(result, dict):
            result = {"path": path.strip(), "content": str(result or "")}
        out = copy.deepcopy(result)
        out["ok"] = True
        return 200, out

    def _post_coding_write(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"path", "content", "confirm"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown write field: " + ", ".join(unknown))
        path = body.get("path")
        content = body.get("content")
        if not isinstance(path, str) or not path.strip():
            raise RequestError("a file path is required")
        if not isinstance(content, str):
            raise RequestError("file content must be text")
        if body.get("confirm") is not True:
            raise RequestError("confirm=true is required before writing a file")
        result = self.coding.write_file(path.strip(), content, confirm=True)
        if not isinstance(result, dict):
            result = {"path": path.strip()}
        out = copy.deepcopy(result)
        out["ok"] = True
        return 200, out

    def _post_coding_rename(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"path", "new_path", "confirm"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown rename field: " + ", ".join(unknown))
        path = body.get("path")
        new_path = body.get("new_path")
        if not isinstance(path, str) or not path.strip():
            raise RequestError("a file path is required")
        if not isinstance(new_path, str) or not new_path.strip():
            raise RequestError("a new path is required")
        if body.get("confirm") is not True:
            raise RequestError("confirm=true is required before renaming a file")
        renamer = getattr(self.coding, "rename_file", None)
        if not callable(renamer):
            return self._error(503, "file renaming is not available yet")
        result = renamer(path.strip(), new_path.strip(), confirm=True)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out["ok"] = True
        return 200, out

    def _post_coding_delete(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"path", "confirm"}:
            raise RequestError("path and confirm are required")
        path = body.get("path")
        if not isinstance(path, str) or not path.strip():
            raise RequestError("a file path is required")
        if body.get("confirm") is not True:
            raise RequestError("confirm=true is required before deleting a file")
        deleter = getattr(self.coding, "delete_file", None)
        if not callable(deleter):
            return self._error(503, "file deletion is not available yet")
        result = deleter(path.strip(), confirm=True)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out["ok"] = True
        return 200, out

    def _post_coding_run(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"task", "use_ai"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown coding run field: " + ", ".join(unknown))
        task = body.get("task")
        if not isinstance(task, str) or not task.strip():
            raise RequestError("a coding task is required")
        use_ai = body.get("use_ai", False)
        if not isinstance(use_ai, bool):
            raise RequestError("use_ai must be true or false")
        if use_ai:
            paused = self._check_heavy_job()
            if paused:
                return paused
        runner = None
        if use_ai:
            try:
                if not (self.runner_factory is None and self._external_routing_active()):
                    self._ensure_runtime(allow_injected=True)
            except EmbeddedRuntimeError as exc:
                return self._error(
                    503,
                    "The embedded model is not ready. Provision and start it in System & Model first. "
                    + _safe_message(exc),
                )
            except Exception as exc:  # noqa: BLE001
                return self._error(
                    503,
                    "The embedded model could not start. Check System & Model. " + _safe_message(exc),
                )
            if self.runner_factory is not None:
                try:
                    runner = self.runner_factory()
                except Exception as exc:  # noqa: BLE001
                    return self._error(503, "The coding helper could not start. " + _safe_message(exc))
                if runner is None:
                    return self._error(503, "The coding helper is not available.")
            else:
                runner = _LocalCodingRunner(self)
        try:
            result = self.coding.run_task(task.strip(), runner=runner, use_ai=use_ai)
        except CodingError as exc:
            message = str(exc)
            lowered = message.lower()
            if (
                "needs a running local model" in lowered
                or "runner" in lowered
                or "loopback local-model endpoint" in lowered
            ):
                return self._error(503, message)
            raise
        if not isinstance(result, dict):
            result = {"content": str(result or "")}
        out = copy.deepcopy(result)
        out["ok"] = True
        return 200, out

    # -- field packs ----------------------------------------------------
    def _post_field_pack_preview(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"path"}:
            raise RequestError("path is required")
        pack_path = _local_path(body.get("path"))
        info = describe_pack(Path(pack_path), verify=True)
        return 200, {
            "ok": True,
            "pack": copy.deepcopy(info) if isinstance(info, dict) else {},
        }

    def _post_field_pack_install(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"path", "confirm", "dry_run", "allow_platform_mismatch"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown field pack field: " + ", ".join(unknown))
        pack_path = _local_path(body.get("path"))
        if body.get("confirm") is not True:
            raise RequestError("confirm=true is required to install a field pack")
        dry_run = body.get("dry_run", False)
        if not isinstance(dry_run, bool):
            raise RequestError("dry_run must be true or false")
        allow_mismatch = body.get("allow_platform_mismatch", False)
        if not isinstance(allow_mismatch, bool):
            raise RequestError("allow_platform_mismatch must be true or false")
        if not dry_run:
            runtime_state = str(self._runtime_status_safe().get("state") or "").lower()
            if runtime_state == "running":
                return self._error(
                    409,
                    "Stop the local model before installing a field pack, then try again.",
                )
        raw_app_root = getattr(self.runtime, "app_root", None)
        app_root = (
            Path(raw_app_root).expanduser()
            if isinstance(raw_app_root, (str, Path))
            else self.root
        )
        library_dir = str(getattr(self.config, "library_dir", "") or "offgrid-library")
        report = install_pack(
            Path(pack_path),
            app_root,
            workspace=self.root,
            library_dir=library_dir,
            dry_run=dry_run,
            allow_platform_mismatch=allow_mismatch,
        )
        out = report.as_dict() if hasattr(report, "as_dict") else {}
        out["ok"] = True
        if not dry_run and (out.get("runtime") or out.get("models")):
            out["fit_card_cleared"] = self._clear_fit_card()
        return 200, out

    # -- security actions and safety suite ------------------------------
    def _post_security_action_apply(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"action_id", "confirm", "options"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown security action field: " + ", ".join(unknown))
        action_id = _required_text(body.get("action_id"), "action_id", 80)
        if body.get("confirm") is not True:
            raise RequestError("confirm=true is required to apply a security action")
        raw_options = body.get("options")
        if raw_options is not None and not isinstance(raw_options, Mapping):
            raise RequestError("options must be an object")
        options = copy.deepcopy(dict(raw_options)) if isinstance(raw_options, Mapping) else None
        result = self._security_actions().apply(action_id, confirm=True, options=options)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out.setdefault("ok", True)
        self._activity_log_record(
            "security",
            "Security action applied",
            self._security_activity_detail(out, action_id),
        )
        return 200, out

    def _post_security_autofix(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"confirm", "actions"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown AI security fix field: " + ", ".join(unknown))
        if body.get("confirm") is not True:
            raise RequestError(
                "confirm=true is required to start the local AI security fix run"
            )
        raw_actions = body.get("actions")
        confirmed_actions = None
        if raw_actions is not None:
            if not isinstance(raw_actions, list) or any(
                not isinstance(item, str) for item in raw_actions
            ):
                raise RequestError("actions must be a list of safe action names")
            if len(raw_actions) > len(AUTOFIX_ACTION_IDS):
                raise RequestError("too many AI security fix actions")
            unknown_actions = sorted(
                {item for item in raw_actions if item not in AUTOFIX_ACTION_IDS}
            )
            if unknown_actions:
                raise RequestError(
                    "unknown AI security fix action: " + ", ".join(unknown_actions)
                )
            confirmed_actions = list(dict.fromkeys(raw_actions))
        paused = self._check_heavy_job()
        if paused:
            return paused
        result = self._security_autofix().run(
            confirm=True, confirmed_actions=confirmed_actions
        )
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out.setdefault("ok", True)
        title = "AI security fix" if out.get("ai_used") else "Security fix"
        detail = str(out.get("message") or out.get("summary") or "Security fix run")
        self._activity_log_record("fix", title, detail, at=out.get("finished_at"))
        return 200, out

    def _post_security_autofix_clear_history(
        self, body: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        allowed = {"confirm"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown fix history field: " + ", ".join(unknown))
        if body.get("confirm") is not True:
            raise RequestError("confirm=true is required to clear the fix run history")
        result = self._security_autofix().clear_history()
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out.setdefault("ok", True)
        self._activity_log_record(
            "fix", "Fix run history cleared", "Past fix runs were removed"
        )
        return 200, out

    def _post_security_undo_request(
        self,
        body: Dict[str, Any],
        *,
        action: str,
        label: str,
        confirm_message: str,
    ) -> Tuple[int, Dict[str, Any]]:
        allowed = {"undo_id", "confirm"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError(f"unknown security {label} field: " + ", ".join(unknown))
        undo_id = _required_text(body.get("undo_id"), "undo_id", 80)
        if body.get("confirm") is not True:
            raise RequestError(f"confirm=true is required to {confirm_message}")
        actions = self._security_actions()
        if action == "undo":
            result = actions.undo(undo_id, confirm=True)
        elif action == "discard":
            result = actions.discard(undo_id, confirm=True)
        else:
            raise RequestError("unknown security undo request")
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out.setdefault("ok", True)
        if action == "undo":
            self._activity_log_record(
                "security", "Security action undone", self._security_activity_detail(out)
            )
        else:
            self._activity_log_record(
                "security", "Undo copy discarded", self._security_activity_detail(out)
            )
        return 200, out

    def _post_security_action_undo(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        return self._post_security_undo_request(
            body,
            action="undo",
            label="undo",
            confirm_message="undo a security action",
        )

    def _post_security_action_discard(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        return self._post_security_undo_request(
            body,
            action="discard",
            label="discard",
            confirm_message="discard a security undo copy",
        )

    def _post_security_safety_eval(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"live"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown safety check field: " + ", ".join(unknown))
        live = body.get("live", False)
        if not isinstance(live, bool):
            raise RequestError("live must be true or false")
        provider: Any = None
        if live:
            paused = self._check_heavy_job()
            if paused:
                return paused
            try:
                provider = self._workbench_ai_provider()
            except EmbeddedRuntimeError as exc:
                return self._error(
                    503,
                    "The local model is not ready for live safety checks. " + _safe_message(exc),
                )
        report = run_safety_suite(provider=provider, clock=self.clock)
        if not isinstance(report, dict):
            report = {}
        if provider is not None:
            self._remember_chat_source(provider)
        cases: List[Dict[str, Any]] = []
        for item in report.get("cases") or []:
            if not isinstance(item, Mapping):
                continue
            cases.append(
                {
                    key: copy.deepcopy(item.get(key))
                    for key in ("id", "category", "title", "status", "detail")
                    if key in item
                }
            )
        out = {
            "ok": bool(report.get("ok")),
            "suite": report.get("suite", ""),
            "generated_at": report.get("generated_at", ""),
            "provider": report.get("provider", "none"),
            "passed": int(report.get("passed") or 0),
            "failed": int(report.get("failed") or 0),
            "total": int(report.get("total") or 0),
            "disclaimer": report.get("disclaimer", ""),
            "cases": cases,
            "report": copy.deepcopy(report),
        }
        return 200, out

    # -- drones: read-only telemetry ------------------------------------
    def _post_drone_telemetry_read(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"url"}:
            raise RequestError("url is required")
        url = _required_text(body.get("url"), "url", 500)
        if any(ch.isspace() for ch in url):
            raise RequestError("url must not contain spaces")
        snapshot = fetch_telemetry(url)
        inputs = preflight_inputs(snapshot)
        return 200, {
            "ok": True,
            "read_only": True,
            "read_at": self._chat_timestamp(),
            "telemetry": copy.deepcopy(snapshot),
            "preflight_inputs": copy.deepcopy(inputs),
            "drone_telemetry": copy.deepcopy(to_drone_center_telemetry(snapshot)),
            "warnings": copy.deepcopy(snapshot.get("warnings") or []),
        }

    # -- library manuals -------------------------------------------------
    def _post_library_import(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"path", "title"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown import field: " + ", ".join(unknown))
        path = _local_path(body.get("path"))
        raw_title = body.get("title")
        title: Optional[str] = None
        if raw_title is not None:
            if not isinstance(raw_title, str):
                raise RequestError("title must be text")
            title = raw_title.strip() or None
            if title is not None:
                if len(title) > 160:
                    raise RequestError("title is too long (maximum 160 characters)")
                if any(ord(ch) < 32 or ord(ch) == 127 for ch in title):
                    raise RequestError("title must not contain control characters")
        result = self.library.import_manual(path, title=title)
        return 200, {
            "ok": True,
            "manual": copy.deepcopy(result) if isinstance(result, dict) else result,
        }

    def _post_library_manual_search(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"query", "limit"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown manual search field: " + ", ".join(unknown))
        query = _required_text(body.get("query"), "query", 500)
        limit = _bounded_integer(body.get("limit"), "limit", 8, 1, 50)
        results = self.library.search_manuals(query, limit=limit)
        return 200, {
            "ok": True,
            "query": query,
            "results": copy.deepcopy(results) if isinstance(results, list) else [],
        }

    def _post_library_manual_remove(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"id"}:
            raise RequestError("id is required")
        manual_id = _required_text(body.get("id"), "id", 80)
        snapshot = self._manual_text_snapshot(manual_id)
        result = self.library.remove_manual(manual_id)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out["ok"] = True
        out.setdefault("id", manual_id)
        if snapshot is not None:
            trashed = self._trash_add_safe(
                "manual",
                str(snapshot.get("title") or out.get("title") or manual_id),
                {"manual": snapshot},
                original_path=manual_id,
                detail="imported manual" + (" · saved text is partial" if snapshot.get("truncated") else ""),
            )
            if trashed:
                out["trash"] = trashed
        return 200, out

    # -- coding workbench ------------------------------------------------
    def _workbench_ai_provider(self) -> Any:
        return self._prepare_chat_provider(heavy=True)

    def _post_coding_workbench_propose(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"task", "target"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown coding proposal field: " + ", ".join(unknown))
        task = _required_text(body.get("task"), "task", 8000)
        raw_target = body.get("target")
        target: Optional[str] = None
        if raw_target is not None:
            if not isinstance(raw_target, str):
                raise RequestError("target must be text")
            if raw_target.strip():
                cleaned_target = raw_target.strip()
                if len(cleaned_target) > 500 or any(
                    ord(ch) < 32 or ord(ch) == 127 for ch in cleaned_target
                ):
                    raise RequestError("target path is not valid")
                target = cleaned_target
        paused = self._check_heavy_job()
        if paused:
            return paused
        try:
            provider = self._workbench_ai_provider()
        except EmbeddedRuntimeError as exc:
            return self._error(503, _safe_message(exc))
        workbench = self._workbench(provider)
        proposal = workbench.propose(task, target)
        self._remember_chat_source(provider)
        out = copy.deepcopy(proposal) if isinstance(proposal, dict) else {}
        out["ok"] = True
        return 200, out

    def _post_coding_workbench_hint(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"task"}:
            raise RequestError("task is required")
        task = _required_text(body.get("task"), "task", 8000)
        paused = self._check_heavy_job()
        if paused:
            return paused
        try:
            provider = self._workbench_ai_provider()
        except EmbeddedRuntimeError as exc:
            return self._error(503, _safe_message(exc))
        workbench = self._workbench(provider)
        result = workbench.hint_only(task, provider=provider)
        self._remember_chat_source(provider)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out["ok"] = True
        return 200, out

    def _post_coding_workbench_apply(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"id", "confirm"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown apply field: " + ", ".join(unknown))
        proposal_id = _required_text(body.get("id"), "id", 80)
        if body.get("confirm") is not True:
            raise RequestError("confirm=true is required before applying a change")
        result = self._workbench().apply(proposal_id, confirm=True)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out["ok"] = True
        return 200, out

    def _post_coding_workbench_reject(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"id"}:
            raise RequestError("id is required")
        proposal_id = _required_text(body.get("id"), "id", 80)
        result = self._workbench().reject(proposal_id)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out["ok"] = True
        return 200, out

    def _post_coding_workbench_undo(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"confirm"}:
            raise RequestError("confirm is required")
        if body.get("confirm") is not True:
            raise RequestError("confirm=true is required before an undo")
        result = self._workbench().undo(confirm=True)
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out["ok"] = True
        return 200, out

    def _post_coding_workbench_check(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"target", "mode", "timeout"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown test check field: " + ", ".join(unknown))
        raw_target = body.get("target", ".")
        if raw_target is None:
            raw_target = "."
        if not isinstance(raw_target, str):
            raise RequestError("target must be text")
        if len(raw_target) > 500 or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_target):
            raise RequestError("target path is not valid")
        raw_mode = body.get("mode", "unittest")
        if not isinstance(raw_mode, str):
            raise RequestError("mode must be text")
        mode = raw_mode.strip().lower() or "unittest"
        timeout: Optional[float] = None
        if "timeout" in body and body.get("timeout") is not None:
            timeout = _finite_number(body.get("timeout"), "timeout")
        result = self._workbench().run_check(
            target=raw_target.strip() or ".", mode=mode, timeout=timeout
        )
        return 200, {
            "ok": True,
            "passed": bool(result.get("ok")) if isinstance(result, dict) else False,
            "result": copy.deepcopy(result) if isinstance(result, dict) else {},
        }

    # -- coding git view ------------------------------------------------
    def _coding_git_payload(self, query: Optional[str]) -> Dict[str, Any]:
        params = _single_query_params(query)
        unknown = sorted(set(params) - {"path"})
        if unknown:
            raise RequestError("unknown git query parameter: " + ", ".join(unknown))
        raw_path = params.get("path")
        diff_path: Optional[str] = None
        if raw_path is not None:
            if not isinstance(raw_path, str):
                raise RequestError("path must be text")
            diff_path = raw_path.strip() or None
        root = getattr(self.coding, "root", None)
        root_path = Path(root).expanduser() if isinstance(root, (str, Path)) else self.root
        result = build_git_view(root_path, diff_path=diff_path, limit=8)
        out = copy.deepcopy(result) if isinstance(result, Mapping) else {}
        out.setdefault("ok", True)
        return out

    # -- backup and restore ---------------------------------------------
    def _backup_library_dir(self) -> str:
        return str(getattr(self.config, "library_dir", "") or "offgrid-library")

    def _backup_snapshot(self) -> Dict[str, Any]:
        return snapshot_state(self.root, library_dir=self._backup_library_dir())

    def _backup_status_payload(self) -> Dict[str, Any]:
        meta = self._backup_meta()
        try:
            current = self._backup_snapshot()
            snapshot_error = ""
        except Exception as exc:  # noqa: BLE001 - keep the status panel usable
            current = {"ok": True, "digest": "", "files": 0, "bytes": 0, "entries": []}
            snapshot_error = _safe_message(exc)
        previous = meta.get("snapshot") if isinstance(meta.get("snapshot"), Mapping) else None
        if not meta.get("last_backup_at"):
            diff = {
                "ok": True,
                "known": False,
                "changed": bool(current.get("files")),
                "added": [],
                "modified": [],
                "removed": [],
                "total_changes": 0,
            }
            status = "never"
        elif snapshot_error:
            diff = {
                "ok": True,
                "known": False,
                "changed": False,
                "added": [],
                "modified": [],
                "removed": [],
                "total_changes": 0,
            }
            status = "unknown"
        elif previous is None:
            diff = diff_snapshots(previous, current)
            diff["changed"] = False
            diff["added"] = []
            diff["modified"] = []
            diff["removed"] = []
            diff["total_changes"] = 0
            status = "unknown"
        else:
            diff = diff_snapshots(previous, current)
            if previous.get("digest") == current.get("digest"):
                diff["changed"] = False
                diff["added"] = []
                diff["modified"] = []
                diff["removed"] = []
                diff["total_changes"] = 0
                diff["known"] = True
            elif not diff.get("changed"):
                # The stored file list is capped.  If the digest differs but
                # the capped lists match, the change is past the list cap and
                # the backup is still stale.  Never report "current" here.
                diff["changed"] = True
                diff["known"] = False
                diff["truncated"] = True
            status = "changed" if diff.get("changed") else "current"
        return {
            "ok": True,
            "status": status,
            "last_backup_at": meta.get("last_backup_at") or "",
            "last_backup_name": meta.get("last_backup_name") or "",
            "snapshot_saved": bool(previous),
            "snapshot_error": snapshot_error,
            "current": {
                "digest": str(current.get("digest") or ""),
                "files": int(current.get("files") or 0),
                "bytes": int(current.get("bytes") or 0),
                "sections": copy.deepcopy(current.get("sections") or {}),
            },
            "diff": diff,
            "changed": bool(diff.get("changed")),
        }

    @staticmethod
    def _backup_passphrase(body: Dict[str, Any]) -> str:
        passphrase = body.get("passphrase")
        if not isinstance(passphrase, str):
            raise RequestError("passphrase must be text")
        if not passphrase:
            raise RequestError("passphrase is required")
        return passphrase

    def _finalize_backup(
        self, created: Path, *, note_schedule: bool = False
    ) -> Optional[Dict[str, Any]]:
        """Best-effort snapshot, metadata, and schedule bookkeeping after a backup."""
        try:
            snapshot = self._backup_snapshot()
        except Exception:  # noqa: BLE001 - backup bookkeeping is a convenience only
            snapshot = None
        path_text = str(created)
        if not path_text:
            return None
        self._record_backup_meta(created, snapshot)
        self._activity_log_record("backup", "Backup created", Path(created).name or "Local backup")
        if note_schedule:
            try:
                schedule = self._backup_schedule()
                schedule.note_backup(created)
                status = schedule.status()
                folder_text = str(status.get("folder") or "")
                if folder_text:
                    folder = Path(folder_text).expanduser()
                    try:
                        same = os.path.normcase(
                            str(created.parent.resolve())
                        ) == os.path.normcase(str(folder.resolve()))
                    except OSError:
                        same = False
                    if same:
                        schedule.rotate()
            except Exception:  # noqa: BLE001 - rotation is best effort
                pass
        if not isinstance(snapshot, Mapping):
            return None
        return {
            "digest": str(snapshot.get("digest") or ""),
            "files": int(snapshot.get("files") or 0),
            "bytes": int(snapshot.get("bytes") or 0),
        }

    def _post_backup_create(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"path", "passphrase", "overwrite"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown backup field: " + ", ".join(unknown))
        path = _local_path(body.get("path"))
        passphrase = self._backup_passphrase(body)
        overwrite = body.get("overwrite", False)
        if not isinstance(overwrite, bool):
            raise RequestError("overwrite must be true or false")
        created = create_command_backup(
            self.root, Path(path), passphrase, overwrite=overwrite
        )
        try:
            size = Path(created).stat().st_size
        except OSError:
            size = 0
        snapshot = self._finalize_backup(Path(created), note_schedule=True)
        out: Dict[str, Any] = {"ok": True, "path": str(created), "bytes": int(size)}
        if snapshot is not None:
            out["snapshot"] = snapshot
        return 200, out

    def _post_backup_verify(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"path", "passphrase"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown backup verify field: " + ", ".join(unknown))
        path = _local_path(body.get("path"))
        passphrase = self._backup_passphrase(body)
        result = verify_backup(Path(path), passphrase)
        try:
            self._backup_schedule().note_verification(Path(path))
        except Exception:  # noqa: BLE001 - verification age is a convenience only
            pass
        self._activity_log_record(
            "verify", "Backup verified", Path(path).name or "Backup file"
        )
        return 200, {
            "ok": True,
            "verification": copy.deepcopy(result) if isinstance(result, Mapping) else result,
        }

    def _post_backup_drill(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"path", "passphrase", "keep"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown backup drill field: " + ", ".join(unknown))
        path = _local_path(body.get("path"))
        passphrase = self._backup_passphrase(body)
        keep = body.get("keep", False)
        if not isinstance(keep, bool):
            raise RequestError("keep must be true or false")
        report = drill_command_backup(
            Path(path),
            passphrase,
            keep=keep,
            workspace_root=self.root,
            library_dir=self._backup_library_dir(),
        )
        passed = bool(isinstance(report, Mapping) and report.get("ok"))
        self._activity_log_record(
            "backup",
            "Restore drill passed" if passed else "Restore drill failed",
            Path(path).name or "Backup file",
        )
        payload = copy.deepcopy(report) if isinstance(report, Mapping) else report
        if not passed:
            return 400, {
                "ok": False,
                "error": "The backup did not pass the restore drill. Check the failed step and try again.",
                "drill": payload,
            }
        return 200, {"ok": True, "drill": payload}

    def _post_backup_inspect(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"path", "passphrase"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown backup inspect field: " + ", ".join(unknown))
        path = _local_path(body.get("path"))
        passphrase = self._backup_passphrase(body)
        info = inspect_command_backup(Path(path), passphrase)
        return 200, {
            "ok": True,
            "backup": copy.deepcopy(info) if isinstance(info, dict) else info,
        }

    def _post_backup_preview(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"path", "passphrase", "replace"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown backup preview field: " + ", ".join(unknown))
        path = _local_path(body.get("path"))
        passphrase = self._backup_passphrase(body)
        replace = body.get("replace", False)
        if not isinstance(replace, bool):
            raise RequestError("replace must be true or false")
        preview = preview_command_restore(
            Path(path),
            self.root,
            passphrase,
            replace=replace,
            library_dir=self._backup_library_dir(),
        )
        return 200, {
            "ok": True,
            "preview": copy.deepcopy(preview) if isinstance(preview, dict) else preview,
        }

    def _post_backup_restore(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"path", "passphrase", "replace", "confirm"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown backup restore field: " + ", ".join(unknown))
        path = _local_path(body.get("path"))
        passphrase = self._backup_passphrase(body)
        replace = body.get("replace", False)
        if not isinstance(replace, bool):
            raise RequestError("replace must be true or false")
        if body.get("confirm") is not True:
            raise RequestError("confirm=true is required to restore a backup")
        safety_backup = ""
        try:
            current_snapshot = self._backup_snapshot()
        except Exception as exc:  # noqa: BLE001 - abort if we cannot check what to protect
            return self._error(
                409,
                "Safety backup could not be checked; the backup was not restored: "
                + _safe_message(exc),
            )
        if isinstance(current_snapshot, Mapping) and int(current_snapshot.get("files") or 0) > 0:
            try:
                safety_dir = self.root / ".offgrid" / "command-center" / "backups"
                ensure_private_dir(safety_dir)
                stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(self.clock()))
                safety_target = safety_dir / f"pre-restore-{stamp}.ocb"
                suffix = 1
                while safety_target.exists():
                    safety_target = safety_dir / f"pre-restore-{stamp}-{suffix}.ocb"
                    suffix += 1
                created_safety = create_command_backup(
                    self.root, safety_target, passphrase, overwrite=False
                )
                safety_backup = str(created_safety)
            except Exception as exc:  # noqa: BLE001 - abort restore if safety backup fails
                return self._error(
                    409,
                    "Safety backup failed; the backup was not restored: " + _safe_message(exc),
                )
        result = restore_command_backup(
            Path(path),
            self.root,
            passphrase,
            replace=replace,
            library_dir=self._backup_library_dir(),
        )
        for store in (self.profiles, self.security, self.drones, self.learning):
            loader = getattr(store, "load", None)
            if callable(loader):
                try:
                    loader()
                except Exception:  # noqa: BLE001 - refresh is best effort
                    pass
        try:
            self.learning.profile()
        except Exception:  # noqa: BLE001
            pass
        response: Dict[str, Any] = {
            "ok": True,
            "restore": copy.deepcopy(result) if isinstance(result, dict) else result,
        }
        if safety_backup:
            response["safety_backup"] = safety_backup
        return 200, response

    def _post_backup_schedule(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"enabled", "folder", "interval_days", "keep_last", "drill"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown backup schedule field: " + ", ".join(unknown))
        return 200, self._backup_schedule().configure(dict(body))

    def _post_backup_schedule_run(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"passphrase"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown backup schedule run field: " + ", ".join(unknown))
        passphrase = self._backup_passphrase(body)
        result = self._backup_schedule().run(
            passphrase,
            lambda path, phrase, overwrite=False: create_command_backup(
                self.root, path, phrase, overwrite=overwrite
            ),
        )
        out = copy.deepcopy(result) if isinstance(result, Mapping) else {"ok": True}
        try:
            path_text = str(out.get("path") or "").strip()
            if path_text:
                snapshot = self._finalize_backup(Path(path_text))
                if snapshot is not None:
                    out["snapshot"] = snapshot
                self._activity_log_record(
                    "verify", "Backup verified", Path(path_text).name or "Backup file"
                )
        except Exception:  # noqa: BLE001 - the backup itself already succeeded
            pass
        return 200, out

    # -- private lock and support bundle ---------------------------------
    def _post_lock_setup(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {
            "password",
            "confirm_password",
            "idle_minutes",
            "lock_on_close",
            "current_password",
        }
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown lock setup field: " + ", ".join(unknown))
        status = self.private_lock.setup(
            body.get("password"),
            confirm_password=body.get("confirm_password"),
            idle_minutes=body.get("idle_minutes", 15),
            lock_on_close=body.get("lock_on_close", True),
            current_password=body.get("current_password", ""),
        )
        return 200, status

    def _post_lock_unlock(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"password"}:
            raise RequestError("password is required")
        return 200, self.private_lock.unlock(body.get("password"))

    def _post_lock_lock(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"password", "reason"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown lock field: " + ", ".join(unknown))
        reason = body.get("reason", "manual")
        if not isinstance(reason, str) or reason not in LOCK_REASONS:
            raise RequestError("reason must be one of: " + ", ".join(LOCK_REASONS))
        return 200, self.private_lock.lock(body.get("password", ""), reason=reason)

    def _post_lock_disable(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"password"}:
            raise RequestError("password is required")
        return 200, self.private_lock.disable(body.get("password"))

    def _post_support_bundle(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if body:
            raise RequestError("the support bundle endpoint takes an empty object")
        return 200, build_support_bundle(self, clock=self.clock)

    # -- field mode ------------------------------------------------------
    def _post_field_mode_packet(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        result = build_field_packet(self, body, clock=self.clock)
        out = copy.deepcopy(result) if isinstance(result, Mapping) else {}
        out.setdefault("ok", True)
        return 200, out

    def _post_field_mode_review(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"confirm", "reviewed_at"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError(
                "unknown field review field: " + ", ".join(str(item) for item in unknown)
            )
        review = mark_field_reviewed(
            self.root,
            reviewed_at=body.get("reviewed_at"),
            confirm=body.get("confirm"),
            clock=self.clock,
        )
        reviewed_at = str(review.get("reviewed_at") or "")
        self._activity_log_record(
            "field",
            "Field guidance reviewed",
            "Review date saved",
            at=review.get("updated_at"),
        )
        return 200, {
            "ok": True,
            "review": review,
            "freshness": field_content_freshness(self.clock, reviewed_at),
            "reviews": {
                "reviewed_at": reviewed_at,
                "effective_reviewed_at": effective_field_reviewed_at(self.root),
                "static_reviewed_at": "2026-12-01",
            },
        }

    def _post_field_mode_preset_save(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        store = self._field_presets()
        selection_keys = (
            "title",
            "cards",
            "checklists",
            "note_paths",
            "manual_ids",
            "manual_lines",
        )
        validate_packet_selection(
            self, {key: body[key] for key in selection_keys if key in body}
        )
        saved = store.save(body)
        presets = store.list()
        return 200, {"ok": True, "preset": saved, "presets": presets, "count": len(presets)}

    def _post_field_mode_preset_delete(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        store = self._field_presets()
        deleted = store.delete(body)
        presets = store.list()
        return 200, {"ok": True, "deleted": deleted, "presets": presets, "count": len(presets)}

    def _post_field_mode_kit(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {
            "title",
            "cards",
            "checklists",
            "note_paths",
            "manual_ids",
            "manual_lines",
            "backup_path",
            "backup_passphrase",
            "overwrite",
            "pair",
            "pair_label",
        }
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError(
                "unknown field kit field: " + ", ".join(str(item) for item in unknown)
            )
        packet_body = {
            key: body[key]
            for key in (
                "title",
                "cards",
                "checklists",
                "note_paths",
                "manual_ids",
                "manual_lines",
            )
            if key in body
        }
        # Validate every optional field before the packet, backup, or pairing
        # code changes anything on disk.
        overwrite = body.get("overwrite", False)
        if not isinstance(overwrite, bool):
            raise RequestError("overwrite must be true or false")
        raw_path = body.get("backup_path")
        raw_passphrase = body.get("backup_passphrase")
        if bool(raw_path) != bool(raw_passphrase):
            raise RequestError(
                "backup_path and backup_passphrase are required together"
            )
        backup_path = ""
        backup_passphrase = ""
        if raw_path and raw_passphrase:
            backup_path = _local_path(raw_path, "backup_path")
            backup_passphrase = self._backup_passphrase({"passphrase": raw_passphrase})
        pair = body.get("pair", True)
        if not isinstance(pair, bool):
            raise RequestError("pair must be true or false")
        pair_label = "Field phone"
        if pair:
            raw_label = body.get("pair_label", "Field phone")
            if not isinstance(raw_label, str) or len(raw_label.strip()) > 80:
                raise RequestError("pair_label must be short text")
            pair_label = raw_label.strip() or "Field phone"
        packet = build_field_packet(self, packet_body, clock=self.clock)
        warnings: List[str] = []
        backup: Dict[str, Any] = {"skipped": True, "reason": "No backup path or password was given."}
        if backup_path and backup_passphrase:
            try:
                created = create_command_backup(
                    self.root, Path(backup_path), backup_passphrase, overwrite=overwrite
                )
                try:
                    size = Path(created).stat().st_size
                except OSError:
                    size = 0
                backup = {"ok": True, "path": str(created), "bytes": int(size)}
                self._finalize_backup(Path(created), note_schedule=True)
            except Exception as exc:  # noqa: BLE001 - keep the packet ready
                message = _safe_message(exc) or "the backup could not be created"
                backup = {"ok": False, "error": message}
                warnings.append("Backup failed: " + message)
        pairing: Dict[str, Any] = {"skipped": True}
        if pair:
            try:
                result = self.hub.create_pair_code(pair_label)
                pairing = copy.deepcopy(result) if isinstance(result, Mapping) else {"ok": True}
                pairing.setdefault("ok", True)
            except Exception as exc:  # noqa: BLE001 - keep the packet ready
                message = _safe_message(exc) or "a pairing code could not be created"
                pairing = {"ok": False, "error": message}
                warnings.append("Phone pairing failed: " + message)
        return 200, {
            "ok": True,
            "packet": copy.deepcopy(packet),
            "backup": backup,
            "pairing": pairing,
            "warnings": warnings,
        }

    def _post_field_mode_speech(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"card_id", "checklist_id", "text"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown speech field: " + ", ".join(unknown))
        provided = [
            key for key in ("card_id", "checklist_id", "text") if body.get(key) is not None
        ]
        if len(provided) > 1:
            raise RequestError("choose only one of card_id, checklist_id or text")
        if not provided:
            raise RequestError("card_id, checklist_id or text is required")
        choice = provided[0]
        try:
            speech_limit = int(getattr(self.field_speech, "max_chars", 600))
        except (TypeError, ValueError):
            speech_limit = 600
        if choice == "card_id":
            card_id = _required_text(body.get("card_id"), "card_id", 64)
            card_plain_text(card_id)
            raw_segments = [
                str(slide.get("text") or "") for slide in card_speech_segments(card_id)
            ]
        elif choice == "checklist_id":
            checklist_id = _required_text(body.get("checklist_id"), "checklist_id", 64)
            checklist_plain_text(checklist_id, self.root)
            raw_segments = [
                str(slide.get("text") or "")
                for slide in checklist_speech_segments(checklist_id, self.root)
            ]
        else:
            raw_text = _required_text(body.get("text"), "text", 4000)
            raw_segments = [raw_text]
        chunks: List[str] = []
        for segment in raw_segments:
            chunks.extend(split_speech_text(segment, max_chars=speech_limit))
        if not chunks:
            raise RequestError("speech text cannot be empty")
        if len(chunks) > 64:
            raise RequestError("speech text is too long to read in one request")
        segments: List[Dict[str, Any]] = []
        for index, chunk in enumerate(chunks):
            try:
                result = self.field_speech.speak(chunk)
            except FieldModeError as exc:
                raise RequestError(str(exc)) from None
            if not isinstance(result, dict):
                result = {}
            audio = result.get("audio")
            has_audio = isinstance(audio, (bytes, bytearray)) and bool(audio)
            if not (bool(result.get("ok")) and bool(result.get("available")) and has_audio):
                detail = _safe_message(
                    result.get("detail")
                    or result.get("reason")
                    or ("local speech returned no audio" if result.get("ok") else "local speech is not available")
                )
                return 200, {
                    "ok": False,
                    "available": False,
                    "spoken": " ".join(chunks),
                    "backend": _safe_message(result.get("backend") or "unconfigured"),
                    "detail": detail,
                    "reason": _safe_message(result.get("reason") or detail),
                    "audio_base64": "",
                    "mime": str(result.get("mime") or "audio/wav"),
                    "segments": [],
                }
            segments.append(
                {
                    "index": index,
                    "text": chunk,
                    "ok": True,
                    "available": True,
                    "audio_base64": base64.b64encode(bytes(audio)).decode("ascii"),
                    "mime": str(result.get("mime") or "audio/wav"),
                    "backend": _safe_message(result.get("backend") or "local"),
                    "detail": _safe_message(result.get("detail") or "local speech is ready"),
                    "bytes": len(audio),
                }
            )
        first = segments[0]
        return 200, {
            "ok": True,
            "available": True,
            "spoken": " ".join(chunks),
            "backend": first["backend"],
            "detail": first["detail"],
            "audio_base64": first["audio_base64"],
            "mime": first["mime"],
            "segment_count": len(segments),
            "segments": segments,
        }

    def _post_field_mode_voice(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"text"}:
            raise RequestError("text is required")
        text = _required_text(body.get("text"), "text", 500)
        intent = match_voice_command(text)
        out = copy.deepcopy(intent) if isinstance(intent, dict) else {
            "intent": "unknown",
            "target": None,
            "known": False,
            "raw": "",
        }
        out["ok"] = True
        return 200, out

    # -- hub ------------------------------------------------------------
    def _post_hub_pair(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        allowed = {"label"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise RequestError("unknown pair field: " + ", ".join(unknown))
        label = body.get("label", "")
        if not isinstance(label, str):
            raise RequestError("label must be text")
        result = self.hub.create_pair_code(label.strip())
        if not isinstance(result, dict):
            result = {}
        out = copy.deepcopy(result)
        out["ok"] = True
        return 200, out

    def _post_hub_revoke(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"id"}:
            raise RequestError("id is required")
        device_id = body.get("id")
        if not isinstance(device_id, str) or not device_id.strip():
            raise RequestError("a device id is required")
        revoked = self.hub.revoke_device(device_id.strip())
        if not revoked:
            return self._error(404, "no paired device with that id")
        return 200, {"ok": True, "revoked": 1}

    def _post_hub_revoke_all(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if body:
            raise RequestError("revoke-all takes an empty object")
        count = self.hub.revoke_all()
        return 200, {"ok": True, "revoked": int(count or 0)}

    def _post_hub_wake(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        if set(body) != {"name"}:
            raise RequestError("name is required")
        name = body.get("name")
        if not isinstance(name, str) or not name.strip():
            raise RequestError("a peer name is required")
        result = self.hub.wake_peer(name.strip())
        out = copy.deepcopy(result) if isinstance(result, dict) else {}
        out.setdefault("ok", True)
        return 200, out
