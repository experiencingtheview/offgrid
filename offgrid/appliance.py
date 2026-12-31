"""Software-only first-boot checks for a dedicated OffGrid computer.

This is the software slice of the Tier 3 preconfigured appliance work.  It
checks local software state and prints a first-boot checklist.  It does not
probe or claim anything about power, batteries, relays, sensors, radios,
cooling or other hardware.  It makes no network request and writes no files.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from . import __version__
from .config import CONFIG_FILENAMES, Config, load_config
from .install_manifest import (
    MANIFEST_NAME,
    ManifestError,
    load_manifest,
    verify_manifest,
)
from .setup_wizard import REQUIRED_PYTHON, python_too_old

SCHEMA_VERSION = 1
DISK_WARN_MB = 1024
DISK_FAIL_MB = 128
HARDWARE_NOTE = (
    "Software-only check. It does not test power, batteries, relays, sensors, "
    "radios, cooling or other hardware, and it does not claim this computer "
    "is a finished appliance."
)
PRIVACY_NOTE = (
    "This check reads local software state only. It makes no network request "
    "and writes no files."
)

STATUS_PASS = "pass"
STATUS_WARN = "warn"
STATUS_FAIL = "fail"
STATUS_OPTIONAL = "optional"


def _check(
    check_id: str,
    label: str,
    status: str,
    detail: str,
    fix: str = "",
    *,
    required: bool = True,
) -> Dict[str, Any]:
    return {
        "id": check_id,
        "label": label,
        "status": status,
        "required": bool(required),
        "detail": detail,
        "fix": fix,
    }


def _version_text(version_info: Optional[Sequence[int]]) -> str:
    info = sys.version_info if version_info is None else version_info
    return ".".join(str(part) for part in tuple(info)[:3])


def _check_python(version_info: Optional[Sequence[int]] = None) -> Dict[str, Any]:
    problem = python_too_old(version_info)
    required = f"{REQUIRED_PYTHON[0]}.{REQUIRED_PYTHON[1]} or newer"
    if problem:
        return _check(
            "python",
            "Python interpreter",
            STATUS_FAIL,
            problem,
            f"Install Python {required}, then run the check again.",
        )
    return _check(
        "python",
        "Python interpreter",
        STATUS_PASS,
        f"Python {_version_text(version_info)} meets the requirement ({required}).",
    )


def _check_workspace(root: Path) -> Dict[str, Any]:
    try:
        is_dir = root.is_dir()
    except OSError as exc:
        return _check(
            "workspace",
            "Workspace folder",
            STATUS_FAIL,
            f"The workspace folder could not be read: {exc}",
            "Check the folder path and permissions.",
        )
    if not is_dir:
        return _check(
            "workspace",
            "Workspace folder",
            STATUS_FAIL,
            f"Workspace folder does not exist: {root}",
            "Create the folder or pass --workspace DIR.",
        )
    if not os.access(root, os.R_OK | os.W_OK):
        return _check(
            "workspace",
            "Workspace folder",
            STATUS_FAIL,
            f"Workspace folder is not readable and writable: {root}",
            "Give the OffGrid user read and write access to this folder.",
        )
    return _check(
        "workspace",
        "Workspace folder",
        STATUS_PASS,
        f"Workspace folder is readable and writable: {root}",
    )


def _check_config(root: Path) -> Dict[str, Any]:
    if not root.is_dir():
        return _check(
            "config",
            "Workspace config",
            STATUS_OPTIONAL,
            "Workspace config check skipped because the workspace folder is not present.",
            required=False,
        )
    found: List[str] = []
    for name in CONFIG_FILENAMES:
        path = root / name
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return _check(
                "config",
                "Workspace config",
                STATUS_FAIL,
                f"{name} could not be read as JSON: {exc}",
                f"Fix or remove {name}, then run the check again.",
            )
        if not isinstance(data, dict):
            return _check(
                "config",
                "Workspace config",
                STATUS_FAIL,
                f"{name} must contain a JSON object.",
                f"Fix or remove {name}, then run the check again.",
            )
        found.append(name)
    if found:
        return _check(
            "config",
            "Workspace config",
            STATUS_PASS,
            "Workspace config is valid: " + ", ".join(found) + ".",
        )
    return _check(
        "config",
        "Workspace config",
        STATUS_OPTIONAL,
        "No workspace config file was found; built-in defaults are in use.",
        required=False,
    )


def _check_install(root: Path) -> Dict[str, Any]:
    manifest_path = root / MANIFEST_NAME
    try:
        is_link = manifest_path.is_symlink()
        exists = manifest_path.exists()
    except OSError as exc:
        return _check(
            "install",
            "Install files",
            STATUS_FAIL,
            f"Could not check {MANIFEST_NAME}: {exc}",
            "Check the folder permissions.",
        )
    if is_link:
        return _check(
            "install",
            "Install files",
            STATUS_FAIL,
            f"{MANIFEST_NAME} must be a regular file, not a symlink.",
            "Reinstall from a verified bundle.",
        )
    if not exists:
        return _check(
            "install",
            "Install files",
            STATUS_OPTIONAL,
            (
                f"No {MANIFEST_NAME} in this folder; the file-integrity check "
                "is skipped (source checkout or wheel)."
            ),
            required=False,
        )
    if not manifest_path.is_file():
        return _check(
            "install",
            "Install files",
            STATUS_FAIL,
            f"{MANIFEST_NAME} must be a regular file, not a folder.",
            "Reinstall from a verified bundle.",
        )
    try:
        manifest = load_manifest(manifest_path)
        report = verify_manifest(
            root,
            manifest,
            check_hashes=True,
            check_assets=False,
            check_extra=False,
            check_required_assets=False,
        )
    except (OSError, ManifestError, ValueError) as exc:
        return _check(
            "install",
            "Install files",
            STATUS_FAIL,
            f"{MANIFEST_NAME} could not be verified: {exc}",
            "Reinstall from a verified bundle or restore a recovery archive.",
        )
    if report.ok:
        return _check(
            "install",
            "Install files",
            STATUS_PASS,
            (
                f"Install manifest verified ({report.checked_files} install "
                "file(s) checked)."
            ),
        )
    shown = "; ".join(str(item) for item in report.errors[:3])
    if len(report.errors) > 3:
        shown += f"; and {len(report.errors) - 3} more error(s)"
    return _check(
        "install",
        "Install files",
        STATUS_FAIL,
        f"Install manifest verification failed: {shown}",
        "Reinstall from a verified bundle or restore a recovery archive with "
        "`offgrid protect --recover ARCHIVE`.",
    )


def _local_model_names(config: Config, root: Path) -> List[str]:
    try:
        from .primary import local_model_files
    except Exception:  # pragma: no cover - defensive import fallback
        return []
    try:
        files = local_model_files(config, root)
    except Exception:
        return []
    names: List[str] = []
    for path in files[:3]:
        try:
            relative = Path(path).resolve().relative_to(root.resolve())
            names.append(str(relative).replace("\\", "/"))
        except (OSError, ValueError):
            try:
                names.append(Path(path).name)
            except (OSError, ValueError):
                continue
    return names


def _check_model(workspace: Dict[str, Any], root: Path, config: Config) -> Dict[str, Any]:
    if not workspace.get("status") == STATUS_PASS:
        return _check(
            "local-model",
            "Local model",
            STATUS_WARN,
            "The local model was not checked because the workspace folder is not ready.",
            "Fix the workspace folder first, then run the check again.",
        )
    names = _local_model_names(config, root)
    if names:
        return _check(
            "local-model",
            "Local model",
            STATUS_PASS,
            "Local model file found: " + ", ".join(names) + ".",
        )
    return _check(
        "local-model",
        "Local model",
        STATUS_WARN,
        (
            "No non-empty .gguf or .safetensors model file was found in "
            "models/, the workspace root or the configured model path."
        ),
        "Run `offgrid setup`, put a model in models/, or point `.offgrid.json` "
        "at a local model server. This check does not contact a server.",
    )


def _check_disk(root: Path, disk_free_mb: Optional[float] = None) -> Dict[str, Any]:
    if disk_free_mb is None:
        if not root.is_dir():
            return _check(
                "disk",
                "Free disk space",
                STATUS_OPTIONAL,
                "Disk space check skipped because the workspace folder is not present.",
                required=False,
            )
        try:
            free_mb = shutil.disk_usage(root).free / (1024.0 * 1024.0)
        except OSError as exc:
            return _check(
                "disk",
                "Free disk space",
                STATUS_WARN,
                f"Could not read free disk space: {exc}",
                "Check free space on the workspace disk.",
                required=False,
            )
    else:
        try:
            free_mb = float(disk_free_mb)
        except (TypeError, ValueError, OverflowError):
            return _check(
                "disk",
                "Free disk space",
                STATUS_WARN,
                "Free disk space could not be read.",
                "Check free space on the workspace disk.",
                required=False,
            )
    detail = (
        f"{free_mb:.0f} MB free on the workspace disk "
        f"(warning below {DISK_WARN_MB} MB, fail below {DISK_FAIL_MB} MB)."
    )
    if free_mb < DISK_FAIL_MB:
        return _check(
            "disk",
            "Free disk space",
            STATUS_FAIL,
            detail,
            "Free disk space or move the workspace to a larger disk.",
        )
    if free_mb < DISK_WARN_MB:
        return _check(
            "disk",
            "Free disk space",
            STATUS_WARN,
            detail,
            "Free disk space before installing a model or an update.",
        )
    return _check("disk", "Free disk space", STATUS_PASS, detail)


def _check_home(root: Path, config: Config) -> Dict[str, Any]:
    raw = str(getattr(config, "devices_file", ".offgrid/devices.json") or ".offgrid/devices.json")
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    if root.is_dir() and candidate.is_file():
        display = Path(raw).name or "device registry"
        try:
            display = str(candidate.resolve().relative_to(root.resolve())).replace("\\", "/")
        except (OSError, ValueError):
            pass
        try:
            from .devices import load_device_manager

            manager = load_device_manager(root, config, resolve_hosts=False)
            try:
                warnings = list(manager.warnings)
                count = len(manager.devices)
                policy = manager.policy
            finally:
                manager.close()
        except Exception as exc:
            return _check(
                "home",
                "Home Assistant devices",
                STATUS_FAIL,
                f"Device registry {display} could not be loaded: {exc}",
                "Fix or remove the device registry, then run the check again.",
                required=False,
            )
        if warnings:
            shown = "; ".join(str(item) for item in warnings[:3])
            if len(warnings) > 3:
                shown += f"; and {len(warnings) - 3} more warning(s)"
            return _check(
                "home",
                "Home Assistant devices",
                STATUS_FAIL,
                f"Device registry {display} has problems: {shown}",
                "Fix or remove the device registry, then run the check again.",
                required=False,
            )
        return _check(
            "home",
            "Home Assistant devices",
            STATUS_PASS,
            f"Device registry {display} is valid ({count} device(s), policy {policy}).",
            required=False,
        )
    return _check(
        "home",
        "Home Assistant devices",
        STATUS_OPTIONAL,
        "No Home Assistant device registry is configured; this step is optional.",
        "Open Studio -> Home to connect Home Assistant.",
        required=False,
    )


def _first_boot_steps(checks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by_id = {item["id"]: item for item in checks}

    def ready(check_id: str) -> bool:
        item = by_id.get(check_id) or {}
        return item.get("status") in (STATUS_PASS, STATUS_OPTIONAL)

    software_ok = all(
        ready(check_id)
        for check_id in ("python", "workspace", "config", "install")
    )
    model_ok = (by_id.get("local-model") or {}).get("status") == STATUS_PASS
    home_status = (by_id.get("home") or {}).get("status")
    home_ok = home_status == STATUS_PASS
    home_state = "done" if home_ok else ("todo" if home_status == STATUS_FAIL else "optional")
    return [
        {
            "id": "software",
            "title": "Prepare the OffGrid software",
            "detail": (
                "Use Python 3.9 or newer, a writable workspace, a valid "
                "workspace config when present and a verified install manifest "
                "when one is present."
            ),
            "command": "offgrid appliance check",
            "required": True,
            "state": "done" if software_ok else "todo",
        },
        {
            "id": "model",
            "title": "Prepare a local model",
            "detail": (
                "Run the guided setup, put a model in models/, or point "
                ".offgrid.json at a local model file or localhost model server. "
                "This checklist does not contact a server."
            ),
            "command": "offgrid setup",
            "required": True,
            "state": "done" if model_ok else "todo",
        },
        {
            "id": "home",
            "title": "Connect Home Assistant (optional)",
            "detail": (
                "Open the Studio Home panel to connect Home Assistant with a "
                "private token. The three fixed cards remain the only "
                "automations OffGrid can write."
            ),
            "command": "offgrid studio",
            "required": False,
            "state": home_state,
        },
        {
            "id": "phone",
            "title": "Pair the phone companion (optional)",
            "detail": (
                "Start Studio and open the Phone companion panel to show a "
                "local-Wi-Fi pairing code."
            ),
            "command": "offgrid studio",
            "required": False,
            "state": "optional",
        },
    ]


def inspect(
    workspace: Any,
    config: Optional[Config] = None,
    *,
    disk_free_mb: Optional[float] = None,
    python_version: Optional[Sequence[int]] = None,
) -> Dict[str, Any]:
    """Return the software-only appliance checklist and health report."""
    root = Path(workspace).expanduser()
    try:
        root = root.resolve()
    except OSError:
        pass
    if config is None:
        if root.is_dir():
            try:
                config = load_config(root)
            except Exception:
                config = Config(workspace=str(root))
        else:
            config = Config(workspace=str(root))
    workspace_check = _check_workspace(root)
    checks = [
        _check_python(python_version),
        workspace_check,
        _check_config(root),
        _check_install(root),
        _check_model(workspace_check, root, config),
        _check_disk(root, disk_free_mb),
        _check_home(root, config),
    ]
    summary = {
        "passed": sum(1 for item in checks if item["status"] == STATUS_PASS),
        "warnings": sum(1 for item in checks if item["status"] == STATUS_WARN),
        "failed": sum(1 for item in checks if item["status"] == STATUS_FAIL),
        "optional": sum(1 for item in checks if item["status"] == STATUS_OPTIONAL),
    }
    if summary["failed"]:
        status = "blocked"
    elif summary["warnings"]:
        status = "attention"
    else:
        status = "healthy"
    steps = _first_boot_steps(checks)
    next_step = next(
        (
            dict(step)
            for step in steps
            if step["state"] == "todo" and step["required"]
        ),
        None,
    )
    return {
        "ok": summary["failed"] == 0,
        "schema_version": SCHEMA_VERSION,
        "version": __version__,
        "workspace": str(root),
        "software_only": True,
        "hardware_checked": False,
        "note": HARDWARE_NOTE,
        "privacy": PRIVACY_NOTE,
        "status": status,
        "summary": summary,
        "checks": checks,
        "first_boot": steps,
        "next_step": next_step,
        "writes": [],
    }


def _exit_code(report: Dict[str, Any], action: str, strict: bool) -> int:
    if action != "check":
        return 0
    if report["summary"]["failed"]:
        return 1
    if strict and report["summary"]["warnings"]:
        return 1
    return 0


def _print_text(payload: Dict[str, Any]) -> None:
    action = payload["action"]
    heading = "first-boot checklist" if action == "setup" else "health check"
    print(f"OffGrid appliance software {heading} ({payload['version']})")
    print(f"workspace: {payload['workspace']}")
    print(f"note: {payload['note']}")
    print(f"privacy: {payload['privacy']}")
    print("")
    if action == "setup":
        print("First-boot checklist (read-only; nothing was changed):")
        labels = {"done": "[done]", "todo": "[todo]", "optional": "[optional]"}
        for step in payload["first_boot"]:
            tag = labels.get(step.get("state"), "[?]")
            print(f"  {tag} {step['title']}")
            print(f"        {step['detail']}")
            if step.get("command") and step.get("state") != "done":
                print(f"        command: {step['command']}")
        print("")
    print("Software checks:")
    labels = {
        STATUS_PASS: "PASS",
        STATUS_WARN: "WARN",
        STATUS_FAIL: "FAIL",
        STATUS_OPTIONAL: "OPTIONAL",
    }
    for check in payload["checks"]:
        tag = labels.get(check["status"], check["status"].upper())
        print(f"  {tag:8} {check['label']}: {check['detail']}")
        if check["status"] in (STATUS_WARN, STATUS_FAIL) and check.get("fix"):
            print(f"           fix: {check['fix']}")
    summary = payload["summary"]
    print("")
    print(
        f"Status: {payload['status']} "
        f"({summary['passed']} passed, {summary['warnings']} warning(s), "
        f"{summary['failed']} failed, {summary['optional']} optional)"
    )
    next_step = payload.get("next_step")
    if next_step:
        print(f"Next: {next_step['title']} -> run `{next_step['command']}`")
    elif payload["status"] == "blocked":
        print("Next: fix the failed checks above, then run `offgrid appliance check`.")
    elif action == "setup":
        print("All required first-boot steps are done. Run `offgrid appliance check` next.")
    else:
        print("Next: run `offgrid appliance check` before each update.")
    if action == "check":
        print("Nothing was written or changed.")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="check",
        choices=["check", "setup", "first-boot"],
        help="check (default), or setup/first-boot for the read-only checklist",
    )
    parser.add_argument(
        "--json", action="store_true", help="machine-readable report on stdout"
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="check: exit 1 when there are warnings as well as failed checks",
    )


def handle_cli(
    args: argparse.Namespace,
    *,
    workspace: Any = None,
    config: Optional[Config] = None,
) -> int:
    action = str(getattr(args, "action", "check") or "check").strip().lower()
    if action == "first-boot":
        action = "setup"
    if action not in ("check", "setup"):
        action = "check"
    root = (
        Path(workspace).expanduser()
        if workspace is not None
        else Path(getattr(args, "workspace", ".") or ".").expanduser()
    )
    if config is None and root.is_dir():
        try:
            config = load_config(root)
        except Exception:
            config = Config(workspace=str(root))
    report = inspect(root, config=config)
    strict = bool(getattr(args, "strict", False))
    exit_code = _exit_code(report, action, strict)
    payload = dict(report)
    payload["action"] = action
    payload["strict"] = strict
    payload["exit_code"] = exit_code
    if bool(getattr(args, "json", False)):
        print(json.dumps(payload, indent=2))
    else:
        _print_text(payload)
    return exit_code


__all__ = [
    "DISK_FAIL_MB",
    "DISK_WARN_MB",
    "HARDWARE_NOTE",
    "PRIVACY_NOTE",
    "SCHEMA_VERSION",
    "add_arguments",
    "handle_cli",
    "inspect",
]
