"""One safe update flow for a field pack: check, verify, update, roll back.

This is a thin, beginner-proof layer over the verified field-pack update
engine in :mod:`offgrid.field_pack`.  It does four things in a fixed order:

1. check the pack files and the signature against trusted keys;
2. refuse a bad or untrusted pack before anything is written;
3. update the pack and keep the previous generation;
4. if the update or a health check fails, put the previous version back and
   say, in plain words, "The update did not work. You are back on the working
   version."

Nothing here uses the network.  Logging uses the shared local action record
(:mod:`offgrid.field_log`) so the daily digest can show the update later.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Sequence

from . import field_pack
from .field_log import FieldLogError, record as record_action

ROLLED_BACK_MESSAGE = "The update did not work. You are back on the working version."
NOT_TOUCHED_MESSAGE = "This update was not installed. Your current version was not touched."
ROLLBACK_FAILED_MESSAGE = (
    "The update did not work, and the automatic rollback also failed. "
    "Your files may be partly changed. Run this command to restore the previous version: "
    "offgrid update rollback PACK"
)


def _parser_keys(values: Optional[Sequence[str]]) -> Optional[Dict[str, str]]:
    """Turn ``KEYID=HEX`` command-line values into a trusted-key mapping."""
    if not values:
        return None
    keys: Dict[str, str] = {}
    for raw in values:
        text = str(raw or "").strip()
        if "=" not in text:
            raise field_pack.FieldPackError(
                "each --key must look like KEYID=HEXPUBLICKEY"
            )
        key_id, public = text.split("=", 1)
        key_id = key_id.strip()
        public = public.strip().lower()
        if not key_id or not public:
            raise field_pack.FieldPackError(
                "each --key must look like KEYID=HEXPUBLICKEY"
            )
        keys[key_id] = public
    return keys


def _root_for(pack_path: Path, workspace: Optional[Path]) -> Path:
    if workspace is not None:
        return Path(workspace).expanduser()
    return Path(pack_path).expanduser().parent


def _log(
    root: Path,
    category: str,
    title: str,
    detail: str,
    meta: Optional[Mapping[str, Any]] = None,
) -> None:
    """Write one entry to the local action record; never break the update."""
    try:
        record_action(root, category, "update", title, detail, meta=meta or {})
    except (FieldLogError, OSError, ValueError):
        pass


def check_update(
    pack_path: Path,
    *,
    trusted_keys: Optional[Mapping[str, Any]] = None,
    require_signature: bool = True,
) -> Dict[str, Any]:
    """Check pack files and signature without writing anything."""
    pack = Path(pack_path).expanduser()
    result: Dict[str, Any] = {
        "ok": False,
        "pack": str(pack),
        "version": "",
        "platform": "",
        "signed": False,
        "signature_verified": False,
        "signature_status": "unsigned",
        "signature_key_id": "",
        "plain_message": "",
    }
    try:
        report = field_pack.verify_pack(
            pack,
            trusted_keys=trusted_keys,
            require_signature=bool(require_signature),
        )
    except field_pack.FieldPackError as exc:
        result["error"] = str(exc)
        if require_signature and "signature" in str(exc).lower():
            result["plain_message"] = (
                "This update has no valid signature from a key you trust, so it was "
                "not installed. Your current version was not touched. Ask for a "
                "signed copy, or check you have the right signing key."
            )
        else:
            result["plain_message"] = (
                "This update did not pass its safety check, so it was not installed. "
                "Your current version was not touched. Detail: " + str(exc)
            )
        return result
    except Exception as exc:  # noqa: BLE001 - a broken pack must never crash the flow
        result["error"] = str(exc)
        result["plain_message"] = (
            "This update could not be checked, so it was not installed. "
            "Your current version was not touched. Detail: " + str(exc)
        )
        return result

    manifest = report.manifest
    signed = bool(report.signed)
    verified = bool(report.signature_verified)
    status = str(report.signature_status or ("trusted" if verified else "unsigned"))
    version = str(manifest.get("version") or "")
    platform = str(manifest.get("platform") or "")
    result.update(
        {
            "ok": True,
            "version": version,
            "platform": platform,
            "signed": signed,
            "signature_verified": verified,
            "signature_status": status,
            "signature_key_id": str(report.signature_key_id or ""),
            "files": int(manifest["totals"]["files"]),
            "bytes": int(manifest["totals"]["bytes"]),
        }
    )
    if signed and verified:
        result["plain_message"] = (
            f"This update is signed and matches a key you trust. It is version {version} "
            f"for {platform}. Nothing was changed yet."
        )
    else:
        result["plain_message"] = (
            f"This update has no signature. It is version {version} for {platform}. "
            "Use it only if you got it from someone you trust. Nothing was changed yet."
        )
    return result


def _rollback(
    pack: Path,
    *,
    trusted_keys: Optional[Mapping[str, Any]],
    require_signature: bool,
) -> field_pack.PackRollbackResult:
    return field_pack.rollback_pack(
        pack,
        trusted_keys=trusted_keys,
        require_signature=bool(require_signature),
    )


def _verify_after_update(
    pack: Path,
    *,
    trusted_keys: Optional[Mapping[str, Any]],
    health_check: Optional[Callable[[Path], Any]],
) -> None:
    """Verify the updated pack, then run the optional health check."""
    field_pack.verify_pack(pack, trusted_keys=trusted_keys, require_signature=False)
    if health_check is not None:
        outcome = health_check(pack)
        if outcome is False:
            raise field_pack.FieldPackError("the health check reported a problem")
        if isinstance(outcome, str) and outcome.strip():
            raise field_pack.FieldPackError(outcome.strip()[:300])


def apply_update(
    pack_path: Path,
    source_root: Path,
    *,
    workspace: Optional[Path] = None,
    dry_run: bool = False,
    trusted_keys: Optional[Mapping[str, Any]] = None,
    require_signature: bool = True,
    health_check: Optional[Callable[[Path], Any]] = None,
    library_dir: Optional[str] = None,
    include_runtime: bool = True,
    signing_key: Any = None,
    version: Optional[str] = None,
    models: Any = field_pack.KEEP_UNCHANGED,
    library_files: Any = field_pack.KEEP_UNCHANGED,
    include_readme: bool = True,
) -> Dict[str, Any]:
    """Check, verify, update, and roll back automatically on failure."""
    pack = Path(pack_path).expanduser()
    source = Path(source_root).expanduser()
    ws = Path(workspace).expanduser() if workspace is not None else None
    log_root = _root_for(pack, ws)

    checked = check_update(
        pack, trusted_keys=trusted_keys, require_signature=require_signature
    )
    if not checked["ok"]:
        return {
            "ok": False,
            "rolled_back": False,
            "changed": False,
            "dry_run": bool(dry_run),
            "error": checked.get("error", ""),
            "plain_message": checked["plain_message"],
            "check": checked,
        }

    old_version = checked["version"]
    candidate_signed = bool(checked["signed"])
    if dry_run:
        try:
            plan = field_pack.update_pack(
                pack,
                source,
                workspace=ws,
                library_dir=library_dir,
                include_runtime=include_runtime,
                version=version,
                models=models,
                library_files=library_files,
                include_readme=include_readme,
                dry_run=True,
                trusted_keys=trusted_keys,
                require_signature=False,
                allow_unsigned=candidate_signed and signing_key is None,
                signing_key=signing_key,
            )
        except field_pack.FieldPackError as exc:
            return {
                "ok": False,
                "rolled_back": False,
                "changed": False,
                "dry_run": True,
                "error": str(exc),
                "plain_message": (
                    "This was a dry run. The update cannot be applied as asked. "
                    "Nothing was changed. Detail: " + str(exc)
                ),
                "check": checked,
            }
        return {
            "ok": True,
            "rolled_back": False,
            "changed": False,
            "dry_run": True,
            "version": old_version,
            "new_version": str(plan.manifest.get("version") or ""),
            "plain_message": (
                "This was a dry run. Nothing was changed. "
                f"The pack would move from version {old_version} to "
                f"{plan.manifest.get('version')}."
            ),
            "check": checked,
        }

    # --- the write step ---------------------------------------------------
    try:
        updated = field_pack.update_pack(
            pack,
            source,
            workspace=ws,
            library_dir=library_dir,
            include_runtime=include_runtime,
            version=version,
            models=models,
            library_files=library_files,
            include_readme=include_readme,
            dry_run=False,
            trusted_keys=trusted_keys,
            require_signature=False,
            allow_unsigned=candidate_signed and signing_key is None,
            signing_key=signing_key,
            keep_previous=True,
        )
        new_version = str(updated.manifest.get("version") or "")
        _verify_after_update(
            pack, trusted_keys=trusted_keys, health_check=health_check
        )
    except Exception as exc:  # noqa: BLE001 - any failure goes through rollback
        detail = str(exc) or type(exc).__name__
        # Did the pack stay on the old version?  A refused update may leave it
        # completely untouched, and then there is nothing to roll back.
        current = check_update(
            pack, trusted_keys=trusted_keys, require_signature=False
        )
        if current["ok"] and current["version"] == old_version:
            _log(
                log_root,
                "alert",
                "Update stopped before it changed the pack",
                f"Tried to update {pack.name} from version {old_version}: {detail}",
                {"pack": str(pack), "version": old_version, "reason": detail},
            )
            return {
                "ok": False,
                "rolled_back": False,
                "changed": False,
                "version": old_version,
                "error": detail,
                "plain_message": (
                    "The update did not work, so it stopped before changing your pack. "
                    "You are still on the working version. Detail: " + detail
                ),
                "check": checked,
            }
        try:
            rolled = _rollback(
                pack,
                trusted_keys=trusted_keys,
                require_signature=False,
            )
        except Exception as rollback_exc:  # noqa: BLE001 - report honestly
            rollback_detail = str(rollback_exc) or type(rollback_exc).__name__
            _log(
                log_root,
                "alert",
                "Update failed and automatic rollback failed",
                f"Update error: {detail}. Rollback error: {rollback_detail}",
                {"pack": str(pack), "version": old_version, "reason": detail},
            )
            return {
                "ok": False,
                "rolled_back": False,
                "changed": True,
                "version": old_version,
                "error": detail,
                "rollback_error": rollback_detail,
                "manual_command": f"offgrid update rollback {pack}",
                "plain_message": ROLLBACK_FAILED_MESSAGE.replace("PACK", str(pack)),
                "check": checked,
            }
        restored = str(rolled.manifest.get("version") or old_version)
        _log(
            log_root,
            "alert",
            "Update failed and was rolled back",
            f"Tried to update {pack.name} from version {old_version}: {detail}. "
            f"Restored version {restored}.",
            {"pack": str(pack), "version": restored, "reason": detail},
        )
        return {
            "ok": False,
            "rolled_back": True,
            "changed": False,
            "version": restored,
            "attempted_from": old_version,
            "error": detail,
            "plain_message": ROLLED_BACK_MESSAGE,
            "detail": detail,
            "check": checked,
        }

    # --- success ----------------------------------------------------------
    signed_after = bool(updated.signed) and bool(updated.signature_verified)
    dropped_signature = candidate_signed and not signed_after
    message = f"The update is complete. You are now on version {new_version}."
    if dropped_signature:
        message += (
            " Note: the new pack is not signed because no signing key was given."
        )
    _log(
        log_root,
        "action",
        "Update installed",
        f"Updated {pack.name} from version {old_version} to version {new_version}.",
        {
            "pack": str(pack),
            "old_version": old_version,
            "new_version": new_version,
            "signed": signed_after,
        },
    )
    return {
        "ok": True,
        "rolled_back": False,
        "changed": True,
        "version": new_version,
        "previous_version": old_version,
        "previous_kept": bool(updated.previous or updated.previous_generations),
        "signed": signed_after,
        "signature_status": str(updated.signature_status or ""),
        "changed_paths": list(updated.changed),
        "removed_paths": list(updated.removed),
        "dry_run": False,
        "plain_message": message,
        "check": checked,
    }


def rollback_update(
    pack_path: Path,
    *,
    workspace: Optional[Path] = None,
    trusted_keys: Optional[Mapping[str, Any]] = None,
    require_signature: bool = False,
) -> Dict[str, Any]:
    """Put the previous version back, with the same plain words."""
    pack = Path(pack_path).expanduser()
    log_root = _root_for(pack, workspace)
    try:
        rolled = _rollback(
            pack,
            trusted_keys=trusted_keys,
            require_signature=require_signature,
        )
    except Exception as exc:  # noqa: BLE001 - report honestly, never crash
        detail = str(exc) or type(exc).__name__
        _log(
            log_root,
            "alert",
            "Manual rollback failed",
            f"Could not roll back {pack.name}: {detail}",
            {"pack": str(pack), "reason": detail},
        )
        return {
            "ok": False,
            "rolled_back": False,
            "error": detail,
            "plain_message": (
                "The rollback did not work, so your pack was not changed. "
                "Detail: " + detail
            ),
        }
    version = str(rolled.manifest.get("version") or "")
    _log(
        log_root,
        "action",
        "Previous version restored",
        f"Rolled back {pack.name} to version {version}.",
        {"pack": str(pack), "version": version},
    )
    return {
        "ok": True,
        "rolled_back": True,
        "version": version,
        "restored_from": rolled.restored_from,
        "failed_copy": rolled.failed_copy,
        "plain_message": f"You are back on the working version (version {version}).",
    }


# ---------------------------------------------------------------------------
# Command line hooks (wired into offgrid/cli.py)
# ---------------------------------------------------------------------------
def add_arguments(parser: Any) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="check",
        choices=["check", "apply", "rollback"],
        help="check: look at the pack; apply: install it; rollback: put the old one back",
    )
    parser.add_argument("pack", nargs="?", default="", help="path to the update pack")
    parser.add_argument(
        "--source", default="", help="apply only: folder with the new OffGrid files"
    )
    parser.add_argument("--workspace", default="", help="workspace folder (optional)")
    parser.add_argument(
        "--key",
        action="append",
        default=[],
        metavar="KEYID=HEX",
        help="trusted signing key (repeat for more than one)",
    )
    parser.add_argument(
        "--allow-unsigned",
        action="store_true",
        help="accept an update that has no signature (only if you trust where it came from)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="apply: show what would happen without changing anything",
    )
    parser.add_argument(
        "--yes", action="store_true", help="apply: approve the update without a prompt"
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")


def _print(args: Any, payload: Dict[str, Any], text: str) -> None:
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(text)


def handle_cli(args: Any) -> int:
    pack_text = str(getattr(args, "pack", "") or "").strip()
    if not pack_text:
        print("Say which update pack to use, for example: offgrid update check updates/field-pack.zip")
        return 2
    action = str(getattr(args, "action", "check") or "check")
    require_signature = not bool(getattr(args, "allow_unsigned", False))
    try:
        keys = _parser_keys(getattr(args, "key", None))
    except field_pack.FieldPackError as exc:
        print(str(exc))
        return 2
    workspace_text = str(getattr(args, "workspace", "") or "").strip()
    workspace = Path(workspace_text).expanduser() if workspace_text else None

    if action == "check":
        checked = check_update(
            Path(pack_text), trusted_keys=keys, require_signature=require_signature
        )
        _print(args, checked, checked["plain_message"])
        return 0 if checked["ok"] else 1

    if action == "rollback":
        result = rollback_update(
            Path(pack_text),
            workspace=workspace,
            trusted_keys=keys,
            require_signature=require_signature,
        )
        _print(args, result, result["plain_message"])
        return 0 if result["ok"] else 1

    # apply
    source_text = str(getattr(args, "source", "") or "").strip()
    if not source_text:
        print("To apply an update, also give the folder with the new files: --source DIR")
        return 2
    dry_run = bool(getattr(args, "dry_run", False))
    if not dry_run and not bool(getattr(args, "yes", False)):
        checked = check_update(
            Path(pack_text), trusted_keys=keys, require_signature=require_signature
        )
        _print(args, checked, checked["plain_message"])
        if checked["ok"]:
            print(
                "Nothing was changed. Run the same command with --yes to install this update."
            )
        return 1
    result = apply_update(
        Path(pack_text),
        Path(source_text),
        workspace=workspace,
        dry_run=dry_run,
        trusted_keys=keys,
        require_signature=require_signature,
    )
    _print(args, result, result["plain_message"])
    return 0 if result["ok"] else 1
