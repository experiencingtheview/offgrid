"""A small starting point for a local household hub.

OffGrid is meant to start small and grow: one room, a motorhome, a small
property, a business, a farm, a village or a convoy. This module stores the
choices for one place in a private plan file. It tells the truth about what
this build can already do, and keeps the privacy rules for modules that are
still planned.

Nothing here turns on a camera, drone, greenhouse controller or microphone.
Those need real hardware, local models and field tests first. The plan is the
place to keep their limits ready before they arrive.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .private import ensure_private_dir

DEFAULT_HOME_FILE = ".offgrid/home.json"
PLAN_VERSION = 1
MAX_NAME = 60
MAX_STORAGE_GB = 4096
MAX_KEEP_DAYS = 365

READY = "ready"
PLANNED = "planned"


@dataclass(frozen=True)
class Module:
    key: str
    label: str
    summary: str
    status: str = READY


MODULES: Dict[str, Module] = {
    "code": Module(
        "code",
        "Code and chat",
        "Multi-agent coding runs, chat, and honest reports.",
    ),
    "library": Module(
        "library",
        "Offline library",
        "Searchable references on disk, plus bundled MIT starter guides you install offline.",
    ),
    "memory": Module(
        "memory",
        "Memory and lesson scan",
        "Notes wait for review; questionable lessons are quarantined.",
    ),
    "learning": Module(
        "learning",
        "Learning sync, research and notices",
        "Share accepted lessons only; research cites sources and why; idle-gated maintenance and local notices.",
    ),
    "hub": Module(
        "hub",
        "Friend and village mesh",
        "Invite-linked hubs with sealed channels, alerts and help threads.",
    ),
    "security": Module(
        "security",
        "Local system security",
        "File review, connection-change watch, offline encryption, one-action key rotation, decoy keys and fail-closed lockdown.",
    ),
    "evidence": Module(
        "evidence",
        "Local evidence ledger",
        "Records incidents from any feed and cycles local clips under limits; local motion capture can feed it; no recognition.",
    ),
    "voice_out": Module(
        "voice_out",
        "Read replies aloud",
        "Offline system text-to-speech for final replies.",
    ),
    "companion": Module(
        "companion",
        "Companion style",
        "Warm, dry wit in chat without dressing up bad news.",
    ),
    "cameras": Module(
        "cameras",
        "Camera watch with smart recognition",
        "Local frame-change motion capture with ffmpeg is ready (offgrid home camera); smart recognition and person or threat identification are not built yet.",
        PLANNED,
    ),
    "drones": Module(
        "drones",
        "Local drones",
        "Local-only drones with lights for tracking and wildlife deterrence; not built yet.",
        PLANNED,
    ),
    "road_survey": Module(
        "road_survey",
        "Local road survey",
        "Manual local clearance calculator is ready (offgrid home survey); drone or sensor capture is not built yet.",
        PLANNED,
    ),
    "greenhouse": Module(
        "greenhouse",
        "Greenhouse and equipment monitoring",
        "Local reading advice with fail-safe defaults is ready (offgrid home greenhouse); hardware control is not built yet.",
        PLANNED,
    ),
    "voice_wake": Module(
        "voice_wake",
        "Wake word and voice call",
        "Opt-in local wake-word voice call with a configurable wake word, deterministic simulated audio backend and private local exchange log; real microphone capture needs hardware validation.",
    ),
    "phone_pairing": Module(
        "phone_pairing",
        "Phone and laptop pairing",
        "One-time LAN pairing code, phone browser page, read-only alerts and a local dictation inbox; no cloud and no native app.",
    ),
    "footage_share": Module(
        "footage_share",
        "Shared event footage",
        "Opt-in sharing of saved event clips with paired local systems over the LAN; needs system opt-in, per-incident opt-in and server permission.",
    ),
}


@dataclass(frozen=True)
class PlaceProfile:
    key: str
    label: str
    summary: str
    wanted_modules: Tuple[str, ...]
    library_targets: Tuple[str, ...]
    footage_gb: int
    keep_days: int


PROFILES: Dict[str, PlaceProfile] = {
    "room": PlaceProfile(
        key="room",
        label="One room or small home",
        summary="A laptop or small computer in one room. Start with chat, memory and the library.",
        wanted_modules=(),
        library_targets=("survival", "coding"),
        footage_gb=8,
        keep_days=3,
    ),
    "motorhome": PlaceProfile(
        key="motorhome",
        label="Motorhome, van, or vehicle",
        summary="A moving home. Plan security, local road survey and phone alerts together.",
        wanted_modules=(
            "cameras",
            "drones",
            "road_survey",
        ),
        library_targets=("survival", "coding"),
        footage_gb=32,
        keep_days=3,
    ),
    "property": PlaceProfile(
        key="property",
        label="Small property or homestead",
        summary="A house or homestead with room for security, greenhouse and shared learning.",
        wanted_modules=(
            "cameras",
            "drones",
            "greenhouse",
        ),
        library_targets=("survival", "coding"),
        footage_gb=64,
        keep_days=7,
    ),
    "business": PlaceProfile(
        key="business",
        label="Business, shop, or workshop",
        summary="A workplace that needs local security checks and clear alerts for the team.",
        wanted_modules=("cameras",),
        library_targets=("survival", "coding"),
        footage_gb=128,
        keep_days=14,
    ),
    "farm": PlaceProfile(
        key="farm",
        label="Large farm or ranch",
        summary="A large site with greenhouses, equipment, cameras and a wider local mesh.",
        wanted_modules=(
            "cameras",
            "drones",
            "greenhouse",
        ),
        library_targets=("survival", "coding"),
        footage_gb=256,
        keep_days=14,
    ),
    "village": PlaceProfile(
        key="village",
        label="Village or neighborhood",
        summary="Several homes linked by hubs. Shared alerts and opt-in shared learning matter most.",
        wanted_modules=(
            "cameras",
            "drones",
            "greenhouse",
        ),
        library_targets=("survival", "coding"),
        footage_gb=512,
        keep_days=30,
    ),
    "convoy": PlaceProfile(
        key="convoy",
        label="Convoy of nomads or vehicles",
        summary="A group on the move. Local road survey, mesh alerts and phone pairing matter most.",
        wanted_modules=(
            "cameras",
            "drones",
            "road_survey",
        ),
        library_targets=("survival", "coding"),
        footage_gb=128,
        keep_days=7,
    ),
}

PROFILE_KEYS: Tuple[str, ...] = tuple(PROFILES.keys())

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")


@dataclass
class HomePlan:
    """Stored choices for one local hub. Planned modules are wants, not active features."""

    profile: str = "room"
    name: str = ""
    wanted_modules: List[str] = field(default_factory=list)
    library_targets: List[str] = field(default_factory=list)
    footage_cycle_gb: int = 8
    footage_keep_days: int = 3
    footage_save_events: bool = True
    footage_share_default: bool = False
    road_survey_local_only: bool = True
    road_survey_share_security: bool = False
    wake_word_local_only: bool = True
    phone_pairing_local_only: bool = True
    learning_idle_only: bool = True
    learning_notify_changes: bool = True
    version: int = PLAN_VERSION
    created: float = 0.0
    updated: float = 0.0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "version": self.version,
            "profile": self.profile,
            "name": self.name,
            "created": self.created,
            "updated": self.updated,
            "wanted_modules": list(self.wanted_modules),
            "library_targets": list(self.library_targets),
            "limits": {
                "footage_cycle_gb": self.footage_cycle_gb,
                "footage_keep_days": self.footage_keep_days,
                "footage_save_events": self.footage_save_events,
                "footage_share_default": self.footage_share_default,
                "road_survey_local_only": self.road_survey_local_only,
                "road_survey_share_security": self.road_survey_share_security,
                "wake_word_local_only": self.wake_word_local_only,
                "phone_pairing_local_only": self.phone_pairing_local_only,
                "learning_idle_only": self.learning_idle_only,
                "learning_notify_changes": self.learning_notify_changes,
            },
        }


def clean_name(value: Any) -> str:
    """One readable line, with control characters removed and a hard cap."""
    text = _CONTROL_RE.sub(" ", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:MAX_NAME]


def ready_module_keys() -> List[str]:
    return [key for key, module in MODULES.items() if module.status == READY]


def planned_module_keys() -> List[str]:
    return [key for key, module in MODULES.items() if module.status == PLANNED]


def _bounded_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    if number < low or number > high:
        return default
    return number


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    return default


def build_plan(
    profile_key: str,
    name: str = "",
    storage_gb: Optional[int] = None,
    keep_days: Optional[int] = None,
    wanted: Optional[Sequence[str]] = None,
    created: float = 0.0,
) -> HomePlan:
    """Create a validated plan for one place. Never raises for a normal choice."""
    key = str(profile_key or "").strip().lower()
    if key not in PROFILES:
        raise ValueError(
            f"unknown place profile '{profile_key}'; choose one of: "
            + ", ".join(PROFILE_KEYS)
        )
    profile = PROFILES[key]
    if storage_gb is None:
        storage = profile.footage_gb
    else:
        try:
            storage = int(storage_gb)
        except (TypeError, ValueError):
            raise ValueError("storage limit must be a whole number of GB") from None
        if storage < 1 or storage > MAX_STORAGE_GB:
            raise ValueError(f"storage limit must be between 1 and {MAX_STORAGE_GB} GB")
    if keep_days is None:
        keep = profile.keep_days
    else:
        try:
            keep = int(keep_days)
        except (TypeError, ValueError):
            raise ValueError("keep days must be a whole number") from None
        if keep < 1 or keep > MAX_KEEP_DAYS:
            raise ValueError(f"keep days must be between 1 and {MAX_KEEP_DAYS}")
    wanted_keys = list(profile.wanted_modules if wanted is None else wanted)
    bad = [
        key
        for key in wanted_keys
        if key not in MODULES or MODULES[key].status != PLANNED
    ]
    if bad:
        raise ValueError("not planned module(s): " + ", ".join(str(item) for item in bad))
    now = time.time()
    return HomePlan(
        profile=key,
        name=clean_name(name),
        wanted_modules=wanted_keys,
        library_targets=list(profile.library_targets),
        footage_cycle_gb=storage,
        footage_keep_days=keep,
        version=PLAN_VERSION,
        created=float(created or now),
        updated=now,
    )


def save_plan(path: Path, plan: HomePlan) -> Path:
    """Write the private plan atomically with mode 0600."""
    path = Path(path)
    ensure_private_dir(path.parent)
    temp = path.with_name(path.name + ".tmp")
    text = json.dumps(plan.as_dict(), ensure_ascii=False, indent=2) + "\n"
    temp.write_text(text, encoding="utf-8")
    try:
        os.chmod(temp, 0o600)
    except OSError:
        pass
    os.replace(str(temp), str(path))
    return path


def load_plan(path: Path) -> Optional[HomePlan]:
    """Read a plan, or return None if it is missing or unreadable."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    key = str(data.get("profile") or "").strip().lower()
    if key not in PROFILES:
        return None
    profile = PROFILES[key]
    limits = data.get("limits") if isinstance(data.get("limits"), dict) else {}
    raw_wanted = data.get("wanted_modules")
    if isinstance(raw_wanted, list):
        wanted = [
            str(item)
            for item in raw_wanted
            if isinstance(item, str)
            and item in MODULES
            and MODULES[item].status == PLANNED
        ]
    else:
        wanted = list(profile.wanted_modules)
    raw_targets = data.get("library_targets")
    if isinstance(raw_targets, list):
        targets = [str(item) for item in raw_targets if isinstance(item, str) and item.strip()][:12]
    else:
        targets = list(profile.library_targets)
    try:
        created = float(data.get("created") or 0.0)
    except (TypeError, ValueError):
        created = 0.0
    try:
        updated = float(data.get("updated") or 0.0)
    except (TypeError, ValueError):
        updated = 0.0
    return HomePlan(
        profile=key,
        name=clean_name(data.get("name")),
        wanted_modules=wanted,
        library_targets=targets,
        footage_cycle_gb=_bounded_int(
            limits.get("footage_cycle_gb"), profile.footage_gb, 1, MAX_STORAGE_GB
        ),
        footage_keep_days=_bounded_int(
            limits.get("footage_keep_days"), profile.keep_days, 1, MAX_KEEP_DAYS
        ),
        footage_save_events=_as_bool(limits.get("footage_save_events"), True),
        footage_share_default=_as_bool(limits.get("footage_share_default"), False),
        # Hard rules: these stay local no matter what an edited file says.
        road_survey_local_only=True,
        road_survey_share_security=_as_bool(
            limits.get("road_survey_share_security"), False
        ),
        wake_word_local_only=True,
        phone_pairing_local_only=True,
        learning_idle_only=_as_bool(limits.get("learning_idle_only"), True),
        learning_notify_changes=_as_bool(
            limits.get("learning_notify_changes"), True
        ),
        version=PLAN_VERSION,
        created=created,
        updated=updated,
    )


def describe_plan(plan: HomePlan) -> List[str]:
    """Plain-language lines for the home screen. No claim of missing hardware."""
    profile = PROFILES.get(plan.profile, PROFILES["room"])
    title = plan.name or profile.label
    ready = [MODULES[key].label for key in ready_module_keys()]
    planned = [
        MODULES[key].label
        for key in planned_module_keys()
        if key in plan.wanted_modules
    ]
    road_share = (
        "security alerts may be shared only after you opt in"
        if plan.road_survey_share_security
        else "security alert sharing is opt-in"
    )
    footage_share = (
        "on when paired systems allow it"
        if plan.footage_share_default
        else "off by default"
    )
    return [
        f"OffGrid home: {title} ({profile.label})",
        f"  {profile.summary}",
        "",
        "  Ready in this build: " + ", ".join(ready),
        "  Wanted later (not active yet): " + (", ".join(planned) if planned else "none"),
        "  Planned modules are stored choices only; this build cannot switch them on.",
        "  The local evidence ledger and local frame-change camera motion capture (offgrid home camera)",
        "  can record incidents and clips from a local camera; smart recognition, drones and automatic",
        "  road survey hardware are planned and not active in this build.",
        "",
        "  Local rules kept for planned modules:",
        f"  - Road survey: this system only; {road_share}.",
        f"  - Footage: cycle within {plan.footage_cycle_gb} GB, keep saved event clips "
        f"{plan.footage_keep_days} day(s), sharing {footage_share}.",
        "  - Wake word voice call is opt-in and local only; no cloud audio or account. It uses a",
        "    deterministic simulated audio backend in this build; real microphone capture needs",
        "    hardware validation. Phone pairing uses a one-time code on your local network and",
        "    paired devices can read alerts and send dictation.",
        "  - Learning: `offgrid maintain --improve --idle-only` prepares pending improvements only",
        "    in free time and reports changes as local notices; nothing is applied without approval.",
        "  - Network: nothing leaves this system until you link a friend or turn on sync.",
    ]
