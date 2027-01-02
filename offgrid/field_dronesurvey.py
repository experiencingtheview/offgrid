"""Site survey records and private hashed photo storage for drone repeater."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Callable, Dict, List

from .field_dronecommon import (
    MAX_NAME,
    MAX_NOTE,
    STATE_FILENAME,
    DroneRepeaterError,
    DroneRepeaterRefused,
    choice,
    log_drone_action,
    save_drone_state,
    text,
)
from .field_p5common import new_id, stamp
from .field_r13common import clean
from .field_r8common import reject_contact_text
from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file

MAX_SURVEYS = 200
SURVEY_HEALTH = ("good", "fair", "poor", "unknown")
PHOTO_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp")
MAX_PHOTO_BYTES = 10 * 1024 * 1024
PHOTO_SUBDIRECTORY = "drone-repeater/photos"


def store_survey_photo(root: Path, survey_id: str, photo: Any) -> Dict[str, Any]:
    """Validate, hash and copy one survey photo into private storage."""
    source = Path(str(photo)).expanduser()
    if is_link_like(source):
        raise DroneRepeaterError(
            "the survey photo must be a real file, not a symbolic link"
        )
    if not source.exists() or not source.is_file():
        raise DroneRepeaterError(f"the survey photo was not found: {source}")
    suffix = source.suffix.lower()
    if suffix not in PHOTO_EXTENSIONS:
        raise DroneRepeaterError(
            "the survey photo must be one of these types: "
            + ", ".join(PHOTO_EXTENSIONS)
        )
    try:
        size = source.stat().st_size
    except OSError as exc:
        raise DroneRepeaterError(f"the survey photo could not be read: {exc}") from None
    if size <= 0:
        raise DroneRepeaterError("the survey photo is empty")
    if size > MAX_PHOTO_BYTES:
        raise DroneRepeaterError(
            f"the survey photo is larger than {MAX_PHOTO_BYTES // (1024 * 1024)} MB"
        )
    try:
        data = source.read_bytes()
    except OSError as exc:
        raise DroneRepeaterError(f"the survey photo could not be read: {exc}") from None
    digest = hashlib.sha256(data).hexdigest()
    folder = root / ".offgrid" / "field" / PHOTO_SUBDIRECTORY
    for guard in (
        root / ".offgrid",
        root / ".offgrid" / "field",
        root / ".offgrid" / "field" / "drone-repeater",
        folder,
    ):
        if is_link_like(guard):
            raise DroneRepeaterError("the survey photo folder must not be a symbolic link")
        if guard.exists() and not guard.is_dir():
            raise DroneRepeaterError("the survey photo path is not a folder")
    try:
        ensure_private_dir(folder)
    except OSError as exc:
        raise DroneRepeaterError(
            f"the survey photo folder could not be made: {exc}"
        ) from None
    destination = folder / f"{survey_id}-{digest[:12]}{suffix}"
    if is_link_like(destination):
        raise DroneRepeaterError("the survey photo file must not be a symbolic link")
    if not destination.exists():
        try:
            temporary = destination.with_name(destination.name + ".tmp")
            if is_link_like(temporary):
                raise DroneRepeaterError(
                    "the survey photo file must not be a symbolic link"
                )
            temporary.write_bytes(data)
            temporary.replace(destination)
            harden_file(destination)
        except DroneRepeaterError:
            raise
        except OSError as exc:
            raise DroneRepeaterError(
                f"the survey photo could not be saved: {exc}"
            ) from None
    relative = destination.relative_to(root).as_posix()
    return {
        "name": clean(source.name, 160),
        "path": relative,
        "sha256": digest,
        "bytes": len(data),
        "analyzed_by_offgrid": False,
    }


def record_site_survey(
    root: Path,
    *,
    site_label: Any,
    structure_health: Any = "",
    access: Any = "",
    owner_permission: Any = "",
    hazards: Any = "",
    photos: Any = None,
    clock: Any = None,
    load_state: Callable[[], Dict[str, Any]],
    limits: str,
    privacy_note: str,
) -> Dict[str, Any]:
    """Save a site survey with hashed photo references and warnings."""
    site = reject_contact_text(
        site_label, "site label", DroneRepeaterError, limit=MAX_NAME
    )
    if not site:
        raise DroneRepeaterError("site label is required")
    health = choice(structure_health, "structure health", SURVEY_HEALTH)
    clean_access = text(access, "access", limit=MAX_NOTE)
    clean_hazards = text(hazards, "nearby hazards", limit=MAX_NOTE)
    permission = choice(
        owner_permission, "owner permission", ("yes", "no", "unknown")
    )
    state = load_state()
    if len(state["surveys"]) >= MAX_SURVEYS:
        raise DroneRepeaterRefused(
            "site survey history is full; no surveys were deleted"
        )
    survey_id = new_id("survey", [item.get("id") for item in state["surveys"]])
    if photos in (None, ""):
        photo_paths: List[Any] = []
    elif isinstance(photos, (list, tuple)):
        photo_paths = list(photos)
    else:
        photo_paths = [photos]
    clean_photos = [
        store_survey_photo(root, survey_id, path)
        for path in photo_paths
        if str(path).strip()
    ]
    warnings: List[str] = []
    if health == "poor":
        warnings.append(
            "tree or mast health is recorded as poor; choose another structure or get expert help"
        )
    if permission != "yes":
        warnings.append("landowner permission is not confirmed for this site")
    survey = {
        "id": survey_id,
        "site_label": site,
        "structure_health": health,
        "access": clean_access,
        "owner_permission": permission,
        "hazards": clean_hazards,
        "photos": clean_photos,
        "photo_count": len(clean_photos),
        "recorded_at": stamp(clock),
        "simulated_only": True,
    }
    state["surveys"].append(survey)
    save_drone_state(root, STATE_FILENAME, state)
    log_drone_action(
        root,
        clock,
        "decision",
        "Drone site survey recorded",
        f"photos={len(clean_photos)}",
        survey_id=survey_id,
    )
    return {
        "ok": True,
        "survey": dict(survey),
        "warnings": warnings,
        "message": (
            "Site survey recorded with hashed photo references. OffGrid does "
            "not analyze photos or replace a site visit by a qualified person."
        ),
        "simulation_only": True,
        "real_drone_flown": False,
        "limits": limits,
        "privacy_note": privacy_note,
    }
