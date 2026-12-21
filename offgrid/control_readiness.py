"""Read-only readiness self-check for the OffGrid Command Center.

The report uses only local, read-only status methods on the app.  It never
starts the model, downloads files, touches the network, or changes state.
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from .control_privacy import mask_private_text

try:
    from .model_status import normalize_model_status
except Exception:  # pragma: no cover - fall back only when imported standalone
    def normalize_model_status(raw: Any) -> Dict[str, Any]:
        return dict(raw) if isinstance(raw, Mapping) else {}


def _now(clock: Optional[Callable[[], float]]) -> float:
    if callable(clock):
        try:
            value = float(clock())
            if math.isfinite(value):
                return value
        except Exception:  # noqa: BLE001 - a bad clock must not break the check
            pass
    return time.time()


def _iso_utc(seconds: float) -> str:
    try:
        return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, OSError, ValueError):
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_stamp(value: Any) -> Optional[float]:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        return number if math.isfinite(number) and number > 0 else None
    text = str(value or "").strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except ValueError:
        return None


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _check(
    ident: str,
    label: str,
    status: str,
    detail: str,
    action: str = "",
) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "id": ident,
        "label": label,
        "status": status,
        "detail": mask_private_text(detail),
    }
    if action:
        item["action"] = mask_private_text(action)
    return item


def _load_profile(app: Any) -> tuple[Optional[Mapping[str, Any]], str]:
    profiles = getattr(app, "profiles", None)
    loader = getattr(profiles, "load", None)
    if not callable(loader):
        return None, "The system profile store is not available."
    try:
        raw = loader()
    except Exception as exc:  # noqa: BLE001 - report the problem, do not change state
        return None, f"The system profile could not be read: {exc}"
    if not isinstance(raw, Mapping):
        return None, "The system profile has an unexpected format."
    return raw, ""


def _limits_check(profile: Mapping[str, Any]) -> Dict[str, Any]:
    limits = profile.get("limits") if isinstance(profile.get("limits"), Mapping) else {}
    required_numbers = (
        ("ram_limit_gb", "RAM limit"),
        ("disk_limit_gb", "disk limit"),
        ("cpu_threads", "CPU threads"),
        ("model_gb_max", "max model size"),
    )
    missing: List[str] = []
    for key, label in required_numbers:
        if _number(limits.get(key)) is None:
            missing.append(label)
    if missing:
        return _check(
            "limits",
            "Working limits",
            "fail",
            "Missing or invalid limits: " + ", ".join(missing) + ".",
            "Finish guided setup or save limits in System & Model.",
        )
    return _check("limits", "Working limits", "pass", "Memory, disk, CPU and model limits are saved.")


def _disk_check(profile: Mapping[str, Any]) -> Dict[str, Any]:
    limits = profile.get("limits") if isinstance(profile.get("limits"), Mapping) else {}
    measured = profile.get("measured") if isinstance(profile.get("measured"), Mapping) else {}
    disk_limit = _number(limits.get("disk_limit_gb"))
    model_max = _number(limits.get("model_gb_max"))
    free = _number(measured.get("disk_free_gb"))
    if free is None:
        return _check(
            "disk",
            "Disk space",
            "warn",
            "Free disk space was not measured.",
            "Refresh System & Model on this computer.",
        )
    if free <= 0:
        return _check(
            "disk",
            "Disk space",
            "warn",
            "The computer reports no free disk space.",
            "Free some disk space before downloading a model.",
        )
    problems: List[str] = []
    if disk_limit is not None and disk_limit > free:
        problems.append(
            f"the saved disk limit ({disk_limit:g} GB) is larger than free space ({free:g} GB)"
        )
    if model_max is not None and disk_limit is not None and model_max > disk_limit:
        problems.append("the max model size is larger than the disk limit")
    if problems:
        return _check(
            "disk",
            "Disk space",
            "warn",
            "; ".join(problems).capitalize() + ".",
            "Lower the limits or free disk space.",
        )
    return _check(
        "disk",
        "Disk space",
        "pass",
        f"{free:g} GB free" + (f" with a {disk_limit:g} GB disk limit." if disk_limit is not None else "."),
    )


def _runtime_check(app: Any, key: str, label: str, missing_action: str) -> tuple[Optional[Mapping[str, Any]], Dict[str, Any]]:
    runtime = getattr(app, "runtime", None)
    status_fn = getattr(runtime, "status", None)
    if not callable(status_fn):
        return None, _check(
            key, label, "warn", "Runtime status is not available.", missing_action
        )
    try:
        raw = status_fn()
    except Exception as exc:  # noqa: BLE001 - one bad service must not stop the report
        return None, _check(
            key, label, "warn", f"Runtime status could not be read: {exc}", missing_action
        )
    if not isinstance(raw, Mapping):
        return None, _check(
            key, label, "warn", "Runtime status has an unexpected format.", missing_action
        )
    # Readiness must describe the same canonical status as /api/model and
    # /api/system, so normalize the runtime snapshot through the shared helper.
    normalized = normalize_model_status(raw)
    if key == "engine":
        found = bool(normalized.get("runtime_found"))
        if found:
            detail = "The local model engine is installed."
            integrity = str(raw.get("runtime_integrity") or "").strip().lower()
            if integrity in ("invalid", "incomplete", "damaged"):
                return normalized, _check(
                    key,
                    label,
                    "warn",
                    f"The local engine is present but reports {integrity} integrity.",
                    missing_action,
                )
        else:
            detail = "The local model engine is not installed."
        return normalized, _check(key, label, "pass" if found else "warn", detail, "" if found else missing_action)
    found = bool(normalized.get("model_found"))
    detail = (
        "A verified local model is on disk."
        if found
        else "No local model file is installed yet."
    )
    return normalized, _check(key, label, "pass" if found else "warn", detail, "" if found else missing_action)


def _model_mode_check(runtime: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    if not isinstance(runtime, Mapping):
        return _check(
            "model_mode",
            "Model start mode",
            "warn",
            "Model run state could not be checked.",
            "Open System & Model and refresh.",
        )
    state = str(runtime.get("state") or "").strip().lower()
    running = bool(runtime.get("running")) or state == "running"
    on_demand = runtime.get("on_demand")
    if running:
        return _check("model_mode", "Model start mode", "pass", "The local model is running on loopback.")
    if on_demand is False:
        return _check(
            "model_mode",
            "Model start mode",
            "warn",
            "The model is stopped and on-demand loading is off.",
            "Start the model in System & Model, or turn on-demand loading back on.",
        )
    return _check(
        "model_mode",
        "Model start mode",
        "pass",
        "The model is stopped and will start only when you ask.",
    )


def _manuals_check(app: Any) -> Dict[str, Any]:
    library = getattr(app, "library", None)
    lister = getattr(library, "list_manuals", None)
    if not callable(lister):
        return _check(
            "manuals",
            "Imported manuals",
            "warn",
            "The manual library is not available.",
            "Add a manual in Library.",
        )
    try:
        manuals = lister()
    except Exception as exc:  # noqa: BLE001
        return _check(
            "manuals",
            "Imported manuals",
            "warn",
            f"Manual status could not be read: {exc}",
            "Check the Manuals section in Library.",
        )
    count = len(manuals) if isinstance(manuals, (list, tuple)) else 0
    if count:
        return _check(
            "manuals",
            "Imported manuals",
            "pass",
            f"{count} local manual{'s' if count != 1 else ''} available offline.",
        )
    return _check(
        "manuals",
        "Imported manuals",
        "warn",
        "No local manuals are imported yet.",
        "Import one in Library for offline field references.",
    )


def _backup_meta(app: Any) -> Dict[str, Any]:
    getter = getattr(app, "_backup_meta", None)
    if callable(getter):
        try:
            raw = getter()
            if isinstance(raw, Mapping):
                return dict(raw)
        except Exception:  # noqa: BLE001 - try housekeeping fallback
            pass
    housekeeping = getattr(app, "_system_housekeeping", None)
    if callable(housekeeping):
        try:
            raw = housekeeping()
            if isinstance(raw, Mapping):
                return {
                    "last_backup_at": raw.get("last_backup_at") or "",
                    "last_backup_name": raw.get("last_backup_name") or "",
                }
        except Exception:  # noqa: BLE001
            pass
    return {}


def _backup_check(app: Any, now: float) -> Dict[str, Any]:
    try:
        meta = _backup_meta(app)
    except Exception as exc:  # noqa: BLE001
        return _check(
            "backup",
            "Recent backup",
            "warn",
            f"Backup status could not be read: {exc}",
            "Create a backup in System & Model.",
        )
    stamp = _parse_stamp(meta.get("last_backup_at"))
    if stamp is None:
        return _check(
            "backup",
            "Recent backup",
            "warn",
            "No local backup is recorded yet.",
            "Create one under Backup and move in System & Model.",
        )
    age_days = (now - stamp) / 86400.0
    name = str(meta.get("last_backup_name") or "").strip()
    suffix = f" ({name})" if name else ""
    if age_days > 7:
        return _check(
            "backup",
            "Recent backup",
            "warn",
            f"The last backup is {int(age_days)} days old{suffix}.",
            "Make a new backup so recent work is protected.",
        )
    if age_days >= 0:
        detail = f"Last backup is {age_days:.1f} days old{suffix}."
    else:
        detail = f"Last backup timestamp is in the future{suffix}; check the system clock."
        return _check(
            "backup",
            "Recent backup",
            "warn",
            detail,
            "Create a new backup.",
        )
    return _check("backup", "Recent backup", "pass", detail)


def _security_check(app: Any) -> Dict[str, Any]:
    summary = ""
    overall = ""
    try:
        helper = getattr(app, "_security_summary", None)
        if callable(helper):
            raw = helper()
            if isinstance(raw, Mapping):
                overall = str(raw.get("overall") or "").strip().lower()
                summary = str(raw.get("summary") or "").strip()
        if not overall:
            security = getattr(app, "security", None)
            reviewer = getattr(security, "review", None)
            if callable(reviewer):
                report = reviewer(run_network=False)
                if isinstance(report, Mapping):
                    overall = str(report.get("overall") or "").strip().lower()
                    counts = report.get("counts") if isinstance(report.get("counts"), Mapping) else {}
                    summary = (
                        f"security {overall}: {counts.get('fail', 0)} fail, "
                        f"{counts.get('warn', 0)} warn, {counts.get('pass', 0)} pass"
                    )
    except Exception as exc:  # noqa: BLE001
        return _check(
            "security",
            "Security review",
            "warn",
            f"Security status could not be read: {exc}",
            "Run the local security review in Security & Drones.",
        )
    if not overall:
        return _check(
            "security",
            "Security review",
            "warn",
            "No security summary is available yet.",
            "Run the local checks in Security & Drones.",
        )
    if overall == "fail":
        return _check(
            "security",
            "Security review",
            "fail",
            summary or "The local security review reports a failure.",
            "Open Security & Drones and review the failing check.",
        )
    if overall in ("warn", "warning"):
        return _check(
            "security",
            "Security review",
            "warn",
            summary or "The local security review reports a warning.",
            "Open Security & Drones to review the warning.",
        )
    return _check(
        "security",
        "Security review",
        "pass",
        summary or "No local security failures were reported.",
    )


def _power_check(app: Any) -> Dict[str, Any]:
    helper = getattr(app, "_power_decision", None)
    if not callable(helper):
        return _check(
            "power",
            "Power and heat guard",
            "warn",
            "Power status is not available.",
            "Check the battery and temperature on this computer.",
        )
    try:
        decision = helper()
    except Exception as exc:  # noqa: BLE001
        return _check(
            "power",
            "Power and heat guard",
            "warn",
            f"Power status could not be read: {exc}",
            "Try again after the system readings settle.",
        )
    if not isinstance(decision, Mapping):
        return _check(
            "power",
            "Power and heat guard",
            "warn",
            "Power status has an unexpected format.",
        )
    if decision.get("heavy_jobs_paused"):
        reasons = [str(item) for item in decision.get("reasons") or [] if str(item)]
        detail = "Heavy model work is paused to protect the computer."
        if reasons:
            detail += " " + "; ".join(reasons) + "."
        return _check(
            "power",
            "Power and heat guard",
            "warn",
            detail,
            "Plug in power or let the computer cool, then try again.",
        )
    return _check(
        "power",
        "Power and heat guard",
        "pass",
        "Heavy model work is not paused by the battery or heat guard.",
    )


def _update_health_check(app: Any, runtime: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    runtime_service = getattr(app, "runtime", None)
    root = (
        getattr(runtime_service, "app_root", None)
        if runtime_service is not None
        else None
    )
    if not root:
        root = getattr(app, "root", None) or getattr(app, "workspace_root", None)
    if not root:
        return None
    root_path = Path(root)
    has_layout = (root_path / "runtime").is_dir() or (
        root_path / "install-manifest.json"
    ).is_file()
    if not has_layout:
        return _check(
            "runtime_update",
            "Runtime update health",
            "pass",
            "No private runtime folder was found for this app; there is no runtime swap to recover.",
        )
    try:
        from . import runtime_update

        report = runtime_update.runtime_status(root=root_path)
    except Exception as exc:  # noqa: BLE001 - keep the report honest and read-only
        return _check(
            "runtime_update",
            "Runtime update health",
            "warn",
            f"Runtime update status could not be read: {exc}",
            "Run offgrid runtime status to inspect the private runtime.",
        )
    if not isinstance(report, Mapping):
        return _check(
            "runtime_update",
            "Runtime update health",
            "warn",
            "Runtime update status has an unexpected format.",
            "Run offgrid runtime status to inspect the private runtime.",
        )
    health = runtime_update.runtime_health(report)
    if health.get("status") == "fail":
        problems = [str(item) for item in (health.get("problems") or [])]
        return _check(
            "runtime_update",
            "Runtime update health",
            "fail",
            "; ".join(problems).capitalize() + ".",
            "Run offgrid runtime status, recover the pending swap, or roll back the runtime before updating.",
        )
    if health.get("status") == "warn":
        warnings = [str(item) for item in (health.get("warnings") or [])]
        return _check(
            "runtime_update",
            "Runtime update health",
            "warn",
            "; ".join(warnings).capitalize() + ".",
            "Inspect offgrid runtime status and remove or reinstall the affected runtime when convenient.",
        )
    return _check(
        "runtime_update",
        "Runtime update health",
        "pass",
        "No pending runtime swap, unresolved install transaction, or failed runtime copy was found.",
    )


def build_readiness_report(
    app: Any, *, clock: Optional[Callable[[], float]] = None
) -> Dict[str, Any]:
    """Return a read-only readiness report with per-area checks."""
    now = _now(clock)
    profile, profile_error = _load_profile(app)
    checks: List[Dict[str, Any]] = []

    if profile is None:
        checks.append(
            _check(
                "setup",
                "First-run setup",
                "fail",
                profile_error or "The system profile could not be read.",
                "Run guided setup in System & Model.",
            )
        )
        checks.append(
            _check(
                "limits",
                "Working limits",
                "fail",
                "Limits could not be checked because the profile is unavailable.",
                "Fix or reset the system profile, then run guided setup.",
            )
        )
        checks.append(
            _check(
                "disk",
                "Disk space",
                "warn",
                "Disk space could not be checked because the profile is unavailable.",
            )
        )
    else:
        completed = bool(profile.get("completed"))
        checks.append(
            _check(
                "setup",
                "First-run setup",
                "pass" if completed else "fail",
                "First-run setup is complete."
                if completed
                else "First-run setup is not complete yet.",
                "" if completed else "Finish guided setup in System & Model.",
            )
        )
        checks.append(_limits_check(profile))
        checks.append(_disk_check(profile))

    runtime, engine_check = _runtime_check(
        app,
        "engine",
        "Local model engine",
        "Open System & Model and provision the local engine.",
    )
    checks.append(engine_check)
    _, model_check = _runtime_check(
        app,
        "model",
        "Local model",
        "Open System & Model and provision a model that fits your limits.",
    )
    checks.append(model_check)
    checks.append(_model_mode_check(runtime))
    checks.append(_manuals_check(app))
    checks.append(_backup_check(app, now))
    checks.append(_security_check(app))
    checks.append(_power_check(app))
    update_check = _update_health_check(app, runtime)
    if update_check is not None:
        checks.append(update_check)

    counts = {"pass": 0, "warn": 0, "fail": 0}
    for item in checks:
        status = str(item.get("status") or "warn")
        if status not in counts:
            status = "warn"
            item["status"] = status
        counts[status] += 1

    if counts["fail"] > 0:
        status = "blocked"
    elif counts["warn"] > 0:
        status = "attention"
    else:
        status = "ready"
    report: Dict[str, Any] = {
        "ok": True,
        "generated_at": _iso_utc(now),
        "status": status,
        "ready": status == "ready",
        "counts": counts,
        "checks": checks,
        "private_paths_masked": True,
    }
    report["report_text"] = readiness_report_text(report)
    return report


def readiness_report_text(report: Any) -> str:
    """Render a masked plain-text readiness report for copying or support."""
    value = report if isinstance(report, Mapping) else {}
    status = str(value.get("status") or "unknown")
    labels = {
        "ready": "Ready",
        "attention": "Needs attention",
        "blocked": "Blocked",
    }
    counts = value.get("counts") if isinstance(value.get("counts"), Mapping) else {}
    lines = ["OffGrid Command Center readiness report"]
    generated = str(value.get("generated_at") or "").strip()
    if generated:
        lines.append("Generated: " + generated)
    lines.append(
        f"Status: {labels.get(status, status)} "
        f"({int(counts.get('pass') or 0)} ready, "
        f"{int(counts.get('warn') or 0)} check, "
        f"{int(counts.get('fail') or 0)} blocked)"
    )
    for check in value.get("checks") or []:
        if not isinstance(check, Mapping):
            continue
        mark = {"pass": "PASS", "fail": "FAIL"}.get(
            str(check.get("status") or "warn"), "CHECK"
        )
        label = mask_private_text(check.get("label") or check.get("id") or "Check")
        detail = mask_private_text(check.get("detail") or "")
        line = f"- [{mark}] {label}: {detail}"
        action = mask_private_text(check.get("action") or "")
        if action:
            line += f" Next: {action}"
        lines.append(line)
    return mask_private_text("\n".join(lines)).strip() + "\n"
