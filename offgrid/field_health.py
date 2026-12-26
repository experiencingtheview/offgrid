"""One honest health score for an OffGrid workspace.

The score runs from 0 to 100 and uses five measured inputs: backup freshness,
sensor health, battery trend, free disk space, and tests/system status.  Every
input is measured or marked unknown.  An unknown input scores zero points and
says "unknown" in plain words; it is never shown as green.

A missing input lowers the score because the user asked for one honest number.
When any input is unknown the score is marked "provisional" so nobody mistakingly
treats it as a full check.

Nothing here sends data anywhere, calls a model, or installs anything.
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .field_log import FieldLogError, record as log_record
from .private_state import (
    iso_stamp,
    parse_iso_stamp,
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
BATTERY_FILE = "battery-history.json"
TEST_STATUS_FILE = "test-status.json"
SCHEMA_VERSION = 1
MAX_BATTERY_SAMPLES = 500
MAX_TEST_RECORDS = 10

# Weights add up to 100.  Sensors and backups matter most off grid.
WEIGHTS: Tuple[Tuple[str, str, int], ...] = (
    ("backups", "Backups", 20),
    ("sensors", "Sensors", 25),
    ("battery", "Battery trend", 20),
    ("disk", "Disk space", 15),
    ("system", "Tests and system", 20),
)

DISK_FAIL_GB = 1.0
DISK_WARN_GB = 5.0
DISK_FAIL_PERCENT = 98.0
DISK_WARN_PERCENT = 90.0
BATTERY_LOW_PERCENT = 20.0
BATTERY_FAIL_PERCENT = 10.0
BATTERY_WARN_DROP_PER_DAY = 15.0
BATTERY_FAIL_DROP_PER_DAY = 30.0
BATTERY_MAX_SAMPLE_AGE_DAYS = 30.0
# Official generator and pipe guidance is not needed here; these thresholds are
# conservative OffGrid defaults, not manufacturer limits.
BATTERY_TREND_NOTE = "Battery thresholds are OffGrid defaults, not a battery maker's limits."


class HealthError(ValueError):
    """Raised when a health input or saved record is not valid."""


def _points(status: str) -> float:
    return {"ok": 1.0, "warn": 0.5, "fail": 0.0, "unknown": 0.0}.get(status, 0.0)


def _check(
    ident: str,
    label: str,
    status: str,
    detail: str,
    fix: str,
    *,
    measured: Any = None,
) -> Dict[str, Any]:
    return {
        "id": ident,
        "label": label,
        "status": status,
        "value": measured,
        "points": _points(status),
        "detail": detail,
        "fix": fix,
    }


def _device_config() -> SimpleNamespace:
    return SimpleNamespace(
        devices_file=".offgrid/devices.json",
        device_policy="",
        device_timeout=2,
        allow_dangerous_devices=False,
        devices_audit=".offgrid/devices-audit.jsonl",
    )


def _load_devices(workspace: Path) -> Tuple[Any, List[Any]]:
    """Return (manager, readings) or raise for a missing registry."""
    from .devices import DeviceError, DeviceManager

    manager = DeviceManager(workspace, _device_config())
    if not manager.devices:
        raise DeviceError("no devices are configured")
    readings: List[Any] = []
    for name in manager.names():
        try:
            readings.extend(manager.read(name))
        except DeviceError as exc:
            readings.append(SimpleNamespace(device=name, point="", ok=False, detail=str(exc)))
    return manager, readings


# ---------------------------------------------------------------------------
# individual checks
# ---------------------------------------------------------------------------
def check_backups(workspace: Path, now: float) -> Dict[str, Any]:
    """Freshness of the newest Command Center backup, read from local files."""
    from .control_backup_schedule import BackupSchedule

    try:
        status = BackupSchedule(workspace).status()
    except Exception as exc:  # noqa: BLE001 - an unreadable schedule is unknown, not green
        return _check(
            "backups",
            "Backups",
            "unknown",
            f"The backup record could not be read ({type(exc).__name__}).",
            "Open the backup schedule and save it again.",
        )
    backups = status.get("backups") or []
    last_at = str(status.get("last_backup_at") or "")
    newest = backups[0] if backups else {}
    stamp = last_at or str(newest.get("modified_at") or "")
    seconds = parse_iso_stamp(stamp)
    if not backups and not last_at:
        return _check(
            "backups",
            "Backups",
            "unknown",
            "No backup record was found, so backup freshness is unknown.",
            "Create a backup, then check again.",
        )
    if seconds is None:
        return _check(
            "backups",
            "Backups",
            "unknown",
            "A backup is listed, but its date could not be read.",
            "Run a new backup so the date is recorded.",
        )
    age_days = max(0.0, (now - seconds) / 86400.0)
    try:
        interval = max(1, int(status.get("interval_days") or 7))
    except (TypeError, ValueError):
        interval = 7
    age_text = "today" if age_days < 1 else f"{int(age_days)} day(s) ago"
    verified = bool(str(newest.get("verified_at") or "")) if newest else False
    stale_verify = bool(newest.get("verification_stale")) if newest else True
    if age_days > interval * 2:
        return _check(
            "backups",
            "Backups",
            "fail",
            f"The newest backup is {age_text}; the schedule expects one every {interval} day(s).",
            "Run a new backup now.",
            measured=round(age_days, 1),
        )
    if age_days > interval:
        return _check(
            "backups",
            "Backups",
            "warn",
            f"The newest backup is overdue: it is {age_text}.",
            "Run a new backup now.",
            measured=round(age_days, 1),
        )
    if not verified or stale_verify:
        return _check(
            "backups",
            "Backups",
            "warn",
            f"The newest backup is {age_text}, but it has not been checked recently.",
            "Verify the newest backup so you know it can be restored.",
            measured=round(age_days, 1),
        )
    return _check(
        "backups",
        "Backups",
        "ok",
        f"The newest backup is {age_text} and was checked.",
        "No action needed.",
        measured=round(age_days, 1),
    )


def check_sensors(workspace: Path) -> Dict[str, Any]:
    """Every configured sensor answered its last read."""
    try:
        _manager, readings = _load_devices(workspace)
    except Exception as exc:  # noqa: BLE001
        return _check(
            "sensors",
            "Sensors",
            "unknown",
            "No sensors are set up, or the device list could not be read, so sensor health is unknown.",
            "Add your sensors to .offgrid/devices.json, or run offgrid devices to check the list.",
        )
    if not readings:
        return _check(
            "sensors",
            "Sensors",
            "unknown",
            "The device list has no readable points, so sensor health is unknown.",
            "Check the point names in .offgrid/devices.json.",
        )
    failed = [item for item in readings if not getattr(item, "ok", False)]
    if not failed:
        return _check(
            "sensors",
            "Sensors",
            "ok",
            f"All {len(readings)} sensor reading(s) answered.",
            "No action needed.",
            measured={"answered": len(readings), "total": len(readings)},
        )
    names = ", ".join(
        sorted({f"{item.device}.{item.point}".strip(".") for item in failed})[:4]
    )
    if len(failed) == len(readings):
        return _check(
            "sensors",
            "Sensors",
            "fail",
            f"No sensor answered ({len(failed)} reading(s) failed: {names}).",
            f"Check power and the connection for {names}.",
            measured={"answered": 0, "total": len(readings)},
        )
    return _check(
        "sensors",
        "Sensors",
        "warn",
        f"{len(failed)} of {len(readings)} sensor reading(s) did not answer ({names}).",
        f"Check power and the connection for {names}.",
        measured={"answered": len(readings) - len(failed), "total": len(readings)},
    )


def _battery_point(workspace: Path) -> Optional[Tuple[str, str, str]]:
    from .devices import NUMERIC_KINDS, DeviceManager

    try:
        manager = DeviceManager(workspace, _device_config())
    except Exception:  # noqa: BLE001
        return None
    for name in manager.names():
        device = manager.devices.get(name)
        if device is None:
            continue
        for point in device.points.values():
            if point.kind not in NUMERIC_KINDS:
                continue
            if point.name.lower() == "battery" or "battery" in point.name.lower():
                return name, point.name, point.unit or ""
    return None


def _battery_history_path(workspace: Path) -> Path:
    return workspace / STATE_DIRECTORY / BATTERY_FILE


def _read_battery_history(workspace: Path) -> List[Dict[str, Any]]:
    raw = read_private_json(workspace, _battery_history_path(workspace))
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return []
    rows = raw.get("samples")
    if not isinstance(rows, list):
        return []
    out: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        seconds = parse_iso_stamp(row.get("at"))
        try:
            value = float(row.get("value"))
        except (TypeError, ValueError):
            continue
        if seconds is None or value != value:
            continue
        out.append(
            {
                "at": str(row.get("at")),
                "seconds": seconds,
                "value": value,
                "unit": str(row.get("unit") or ""),
                "device": str(row.get("device") or ""),
                "point": str(row.get("point") or ""),
            }
        )
    out.sort(key=lambda item: item["seconds"])
    return out[-MAX_BATTERY_SAMPLES:]


def _append_battery_sample(
    workspace: Path, sample: Mapping[str, Any]
) -> List[Dict[str, Any]]:
    rows = _read_battery_history(workspace)
    rows.append(dict(sample))
    # Keep one sample per timestamp so repeated runs do not build a fake trend.
    deduped: Dict[int, Dict[str, Any]] = {}
    for row in rows:
        deduped[int(row["seconds"])] = row
    rows = [deduped[key] for key in sorted(deduped)][-MAX_BATTERY_SAMPLES:]
    payload = {
        "version": SCHEMA_VERSION,
        "samples": [
            {key: row[key] for key in ("at", "value", "unit", "device", "point")}
            for row in rows
        ],
    }
    path = _battery_history_path(workspace)
    if not safe_state_path(workspace, path):
        raise HealthError("the battery history path is not safe to write")
    write_private_json(
        workspace,
        path,
        payload,
        error_cls=HealthError,
        invalid_message="the battery history path is not safe to write",
        failure_prefix="the battery history could not be saved",
    )
    return rows


def check_battery(
    workspace: Path, now: float, *, record_sample: bool = True
) -> Dict[str, Any]:
    """Trend from saved battery readings; never invents a reading."""
    from .devices import DeviceError, DeviceManager

    point = _battery_point(workspace)
    if point is None:
        return _check(
            "battery",
            "Battery trend",
            "unknown",
            "No battery point is set up, so the battery trend is unknown.",
            "Add a battery point named battery with unit % to .offgrid/devices.json.",
        )
    device_name, point_name, unit = point
    try:
        manager = DeviceManager(workspace, _device_config())
        reading = manager.read(device_name, point_name)[0]
    except DeviceError as exc:
        return _check(
            "battery",
            "Battery trend",
            "unknown",
            f"The battery sensor did not answer ({exc}), so the trend is unknown.",
            f"Check the battery sensor {device_name}.{point_name}.",
        )
    if not getattr(reading, "ok", False):
        return _check(
            "battery",
            "Battery trend",
            "unknown",
            "The battery sensor did not answer, so the trend is unknown.",
            f"Check the battery sensor {device_name}.{point_name}.",
        )
    try:
        value = float(reading.value)
    except (TypeError, ValueError):
        return _check(
            "battery",
            "Battery trend",
            "unknown",
            "The battery reading is not a number, so the trend is unknown.",
            f"Check that {device_name}.{point_name} reports a number.",
        )
    unit = unit or str(getattr(reading, "unit", "") or "")
    rows = _read_battery_history(workspace)
    if record_sample:
        try:
            rows = _append_battery_sample(
                workspace,
                {
                    "at": iso_stamp(now),
                    "seconds": now,
                    "value": value,
                    "unit": unit,
                    "device": device_name,
                    "point": point_name,
                },
            )
        except (HealthError, OSError):
            pass
    fresh = [
        row
        for row in rows
        if row["device"] == device_name
        and row["point"] == point_name
        and now - row["seconds"] <= BATTERY_MAX_SAMPLE_AGE_DAYS * 86400.0
        and row["seconds"] <= now + 60
    ]
    suffix = f" {unit}" if unit else ""
    shown = f"{value:g}{suffix}"
    if len(fresh) < 2 or fresh[-1]["seconds"] <= fresh[0]["seconds"]:
        return _check(
            "battery",
            "Battery trend",
            "unknown",
            f"The battery reads {shown}, but there is not enough history for a trend yet.",
            "Run the health check again later so a trend can form.",
            measured=round(value, 2),
        )
    first, last = fresh[0], fresh[-1]
    span_days = (last["seconds"] - first["seconds"]) / 86400.0
    if span_days <= 0:
        return _check(
            "battery",
            "Battery trend",
            "unknown",
            "The battery history has no time span, so the trend is unknown.",
            "Run the health check again later so a trend can form.",
            measured=round(value, 2),
        )
    change_per_day = (last["value"] - first["value"]) / span_days
    drop_per_day = max(0.0, -change_per_day)
    is_percent = unit.strip() in ("%", "percent", "pct")
    if is_percent:
        trend_text = (
            f"down {drop_per_day:.1f} points a day"
            if change_per_day < -0.05
            else "flat or charging"
            if change_per_day <= 0.05
            else f"up {change_per_day:.1f} points a day"
        )
        if value <= BATTERY_FAIL_PERCENT or drop_per_day >= BATTERY_FAIL_DROP_PER_DAY:
            status = "fail"
            fix = "Charge the battery now and find what is using power."
            detail = f"The battery reads {shown} and is {trend_text}."
        elif value <= BATTERY_LOW_PERCENT or drop_per_day >= BATTERY_WARN_DROP_PER_DAY:
            status = "warn"
            fix = "Charge the battery soon and check what is using power."
            detail = f"The battery reads {shown} and is {trend_text}."
        else:
            status = "ok"
            fix = "No action needed."
            detail = f"The battery reads {shown} and is {trend_text}."
    else:
        base = abs(first["value"]) or 1.0
        drop_fraction = (drop_per_day / base) * 100.0
        trend_text = (
            f"down {drop_per_day:g}{suffix} a day"
            if change_per_day < 0
            else f"up {change_per_day:g}{suffix} a day"
            if change_per_day > 0
            else "flat"
        )
        if drop_fraction >= 25.0:
            status = "fail"
            fix = "Charge the battery now and find what is using power."
        elif drop_fraction >= 10.0:
            status = "warn"
            fix = "Charge the battery soon and check what is using power."
        else:
            status = "ok"
            fix = "No action needed."
        detail = (
            f"The battery reads {shown} and is {trend_text} "
            f"(units are not percent; check the reading in the device's own scale)."
        )
    return _check(
        "battery", "Battery trend", status, detail, fix, measured=round(value, 2)
    )


def check_disk(workspace: Path) -> Dict[str, Any]:
    """Free space where OffGrid keeps its work."""
    try:
        usage = shutil.disk_usage(str(workspace))
    except OSError as exc:
        return _check(
            "disk",
            "Disk space",
            "unknown",
            f"Free disk space could not be measured ({type(exc).__name__}).",
            "Check that the workspace folder is on a connected drive.",
        )
    free_gb = round(usage.free / (1024 ** 3), 1)
    total = usage.total or 0
    used_percent = round((usage.used / total) * 100.0, 1) if total else 0.0
    detail = f"{free_gb:g} GB free ({used_percent:g}% used)."
    if free_gb < DISK_FAIL_GB or used_percent >= DISK_FAIL_PERCENT:
        return _check(
            "disk",
            "Disk space",
            "fail",
            detail + " The disk is almost full.",
            "Free at least 5 GB by moving or deleting files you no longer need.",
            measured=free_gb,
        )
    if free_gb < DISK_WARN_GB or used_percent >= DISK_WARN_PERCENT:
        return _check(
            "disk",
            "Disk space",
            "warn",
            detail + " The disk is getting full.",
            "Free some space soon; keep at least 5 GB open.",
            measured=free_gb,
        )
    return _check(
        "disk", "Disk space", "ok", detail, "No action needed.", measured=free_gb
    )


def _test_status_path(workspace: Path) -> Path:
    return workspace / STATE_DIRECTORY / TEST_STATUS_FILE


def record_test_status(
    workspace: Path,
    *,
    passed: int = 0,
    failed: int = 0,
    note: str = "",
    at: Any = None,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Save the result of a test run so the health score can use it."""
    try:
        passed_i = int(passed)
        failed_i = int(failed)
    except (TypeError, ValueError):
        raise HealthError("test counts must be whole numbers") from None
    if passed_i < 0 or failed_i < 0:
        raise HealthError("test counts cannot be negative")
    if passed_i + failed_i == 0:
        raise HealthError("enter at least one passed or failed test")
    parsed = parse_iso_stamp(at)
    entry = {
        "at": iso_stamp(parsed) if parsed is not None else utc_stamp(clock),
        "passed": passed_i,
        "failed": failed_i,
        "ok": failed_i == 0 and passed_i > 0,
        "note": " ".join(str(note or "").split())[:200],
    }
    path = _test_status_path(workspace)
    previous = read_private_json(workspace, path)
    rows: List[Dict[str, Any]] = []
    if isinstance(previous, Mapping) and isinstance(previous.get("history"), list):
        rows = [row for row in previous["history"] if isinstance(row, Mapping)][
            -(MAX_TEST_RECORDS - 1):
        ]
    rows.append(entry)
    if not safe_state_path(workspace, path):
        raise HealthError("the test status path is not safe to write")
    write_private_json(
        workspace,
        path,
        {"version": SCHEMA_VERSION, "latest": entry, "history": rows},
        error_cls=HealthError,
        invalid_message="the test status path is not safe to write",
        failure_prefix="the test status could not be saved",
    )
    return dict(entry)


def check_system(workspace: Path, root: Path) -> Dict[str, Any]:
    """Saved test result plus local system state (runtime journal, imports)."""
    # 1. A failed or pending runtime swap is a real problem.
    try:
        from .runtime_update import runtime_status

        runtime = runtime_status(root, workspace=workspace)
        pending = bool(runtime.get("pending_marker")) if isinstance(runtime, Mapping) else False
        if not pending and isinstance(runtime, Mapping):
            kinds = runtime.get("kinds")
            if isinstance(kinds, Mapping):
                pending = any(
                    isinstance(item, Mapping) and item.get("pending_marker")
                    for item in kinds.values()
                )
        if pending:
            return _check(
                "system",
                "Tests and system",
                "fail",
                "A runtime update was interrupted and still needs recovery.",
                "Run offgrid runtime status and finish or roll back the update.",
            )
    except Exception:  # noqa: BLE001 - a non-managed workspace has no runtime state
        runtime = None

    # 2. The OffGrid package must still import and compile.
    try:
        import py_compile

        package = Path(__file__).resolve().parent
        py_compile.compile(str(package / "field_health.py"), doraise=True)
        import offgrid  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        return _check(
            "system",
            "Tests and system",
            "fail",
            f"OffGrid's own files did not load ({type(exc).__name__}).",
            "Reinstall or restore OffGrid from a good copy, then check again.",
        )

    # 3. Tests: use only a saved result; never claim tests passed when we did not run them.
    raw = read_private_json(workspace, _test_status_path(workspace))
    latest = raw.get("latest") if isinstance(raw, Mapping) else None
    if not isinstance(latest, Mapping):
        return _check(
            "system",
            "Tests and system",
            "unknown",
            "The program files load, but no test result is saved, so this check is unknown.",
            "Run the tests, then run: offgrid health --record-tests --passed N --failed 0",
        )
    if not latest.get("ok"):
        return _check(
            "system",
            "Tests and system",
            "fail",
            f"The saved test run had {int(latest.get('failed') or 0)} failure(s).",
            "Fix the failing tests and run them again.",
        )
    test_time = str(latest.get("at") or "")
    return _check(
        "system",
        "Tests and system",
        "ok",
        f"Program files load and the saved test run passed "
        f"({int(latest.get('passed') or 0)} passed, 0 failed at {test_time}).",
        "No action needed.",
    )


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------
def health_report(
    workspace: Any = ".",
    *,
    root: Optional[Any] = None,
    now: Optional[float] = None,
    clock: Optional[Callable[[], float]] = None,
    record_sample: bool = True,
    log: bool = False,
) -> Dict[str, Any]:
    """Measure the workspace and return the one score and top three fixes."""
    ws = Path(workspace).expanduser().resolve()
    app_root = Path(root).expanduser().resolve() if root else ws
    current = float(now if now is not None else (clock() if clock else time.time()))
    checks = [
        check_backups(ws, current),
        check_sensors(ws),
        check_battery(ws, current, record_sample=record_sample),
        check_disk(ws),
        check_system(ws, app_root),
    ]
    weights = {ident: weight for ident, _label, weight in WEIGHTS}
    total = sum(weights.values())
    earned = 0.0
    for check in checks:
        check["weight"] = weights.get(check["id"], 0)
        earned += check["weight"] * check["points"]
    score = int(round(max(0.0, min(100.0, earned))))
    unknown = [check for check in checks if check["status"] == "unknown"]
    provisional = bool(unknown)
    # Fixes are ranked by how many points they can recover.
    ranked = []
    for check in checks:
        if check["status"] == "ok":
            continue
        gain = check["weight"] * (1.0 - check["points"])
        ranked.append((gain, check["weight"], check["id"], check))
    ranked.sort(key=lambda row: (-row[0], -row[1], row[2]))
    top_fixes = [
        {
            "id": check["id"],
            "label": check["label"],
            "status": check["status"],
            "fix": check["fix"],
            "points": int(round(gain)),
        }
        for gain, _weight, _ident, check in ranked[:3]
    ]
    if provisional:
        score_line = (
            f"Health score: {score} of 100 (provisional: {len(unknown)} of "
            f"{len(checks)} checks are unknown)"
        )
    else:
        score_line = f"Health score: {score} of 100"
    summary = {
        "score": score,
        "max": total,
        "provisional": provisional,
        "unknown_count": len(unknown),
        "checks": checks,
        "top_fixes": top_fixes,
        "generated_at": utc_stamp(lambda: current),
        "workspace": str(ws),
        "summary": score_line,
        "battery_note": BATTERY_TREND_NOTE,
    }
    if log:
        try:
            log_record(
                ws,
                "action",
                "health",
                f"Health check score {score} of 100",
                score_line,
                meta={"score": score, "provisional": provisional},
            )
        except FieldLogError:
            pass
    return summary


def format_health(report: Mapping[str, Any]) -> str:
    lines = [str(report.get("summary") or "")]
    for check in report.get("checks") or []:
        status = str(check.get("status") or "unknown").upper()
        lines.append(f"  [{status}] {check['label']}: {check['detail']}")
    fixes = report.get("top_fixes") or []
    if fixes:
        lines.append("Top fixes:")
        for index, item in enumerate(fixes, 1):
            lines.append(f"  {index}. {item['fix']}")
    else:
        lines.append("No fixes are needed right now.")
    lines.append(
        "Unknown means no data was found. Unknown never counts as a pass. "
        + str(report.get("battery_note") or "")
    )
    return "\n".join(lines).rstrip()


# ---------------------------------------------------------------------------
# CLI hooks
# ---------------------------------------------------------------------------
def add_arguments(parser: Any) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="check",
        choices=["check", "record-tests"],
        help="check: show the score; record-tests: save a test run result",
    )
    parser.add_argument("--passed", type=int, default=0, help="record-tests: passed count")
    parser.add_argument("--failed", type=int, default=0, help="record-tests: failed count")
    parser.add_argument("--note", default="", help="record-tests: short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")


def handle_cli(args: Any) -> int:
    import json as _json

    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    action = getattr(args, "action", "check") or "check"
    try:
        if action == "record-tests":
            entry = record_test_status(
                workspace, passed=args.passed, failed=args.failed, note=args.note
            )
            if args.json:
                print(_json.dumps(entry, indent=2, sort_keys=True))
            else:
                state = "passed" if entry["ok"] else "had failures"
                print(
                    f"Saved test result: {entry['passed']} passed, "
                    f"{entry['failed']} failed. The run {state}."
                )
            return 0
        report = health_report(workspace)
        if args.json:
            print(_json.dumps(report, indent=2, sort_keys=True))
        else:
            print(format_health(report))
        # Unknown checks are honest gaps, not failures; exit 1 only on a failing check.
        return 1 if any(c["status"] == "fail" for c in report["checks"]) else 0
    except (HealthError, OSError) as exc:
        print(f"Health check could not finish: {exc}")
        return 2
