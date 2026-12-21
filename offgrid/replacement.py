"""Shared transactional directory replacement primitives.

This module owns the small, fail-closed filesystem operations used by the
runtime updater, easy setup and the full-bundle builder.  A candidate directory
is moved into place only after verification.  The previous directory stays at a
sibling backup slot until the final health check passes; a failed candidate is
kept in a sibling ``.failed`` slot for diagnosis and the previous directory is
restored.

Links are never followed when a tree is removed or replaced.  Callers wrap
:class:`ReplacementError` in their own public error type.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .path_safety import is_link_like


class ReplacementError(RuntimeError):
    """A directory replacement was refused or failed safely."""

    def __init__(
        self,
        message: str,
        *,
        stage: str = "replace",
        restore_error: str = "",
    ) -> None:
        super().__init__(message)
        self.stage = str(stage)
        self.restore_error = str(restore_error)


def _present(path: Path) -> bool:
    return path.exists() or path.is_symlink() or is_link_like(path)


def remove_tree(path: Path) -> bool:
    """Remove *path* without following links; return True when it is gone."""
    target = Path(path)
    if not _present(target):
        return True
    try:
        if is_link_like(target):
            if target.is_dir() and not target.is_symlink():
                # Windows junctions are removed as directories, without rmtree
                # walking through them.
                try:
                    os.rmdir(target)
                except OSError:
                    target.unlink()
            else:
                target.unlink()
        elif target.is_dir():
            import shutil

            shutil.rmtree(target)
        else:
            target.unlink()
    except OSError:
        return False
    return not _present(target)


def discard_tree(path: Path) -> None:
    """Best-effort tree removal used for staging and retired slots."""
    remove_tree(path)


def remove_file(path: Path) -> bool:
    """Remove one regular file or link without touching directories."""
    target = Path(path)
    if not _present(target):
        return True
    if is_link_like(target):
        if target.is_dir() and not target.is_symlink():
            return False
        try:
            target.unlink()
        except OSError:
            return False
        return True
    if not target.is_file():
        return False
    try:
        target.unlink()
    except OSError:
        return False
    return True


def move_replace(source: Path, target: Path) -> None:
    """Atomically rename *source* onto *target* and let OSError propagate."""
    os.replace(Path(source), Path(target))


def recover_backup(destination: Path, backup: Path) -> bool:
    """Restore *backup* when *destination* is missing after an interrupted swap.

    Returns True when a recovery move ran.  A linked or non-directory backup is
    refused instead of being followed.
    """
    dest = Path(destination)
    prev = Path(backup)
    if is_link_like(dest):
        raise ReplacementError(
            f"runtime destination must not be a symbolic link: {dest}",
            stage="path_unsafe",
        )
    if is_link_like(prev):
        raise ReplacementError(
            f"previous runtime backup must not be a symbolic link: {prev}",
            stage="path_unsafe",
        )
    if _present(dest):
        return False
    if prev.is_dir():
        try:
            move_replace(prev, dest)
        except OSError as exc:
            raise ReplacementError(
                f"could not recover previous runtime: {exc}", stage="recover"
            ) from exc
        return True
    if _present(prev):
        raise ReplacementError(
            f"previous runtime backup is not a folder: {prev}", stage="recover"
        )
    return False


def replace_tree(
    source: Path,
    destination: Path,
    *,
    verifier: Optional[Callable[[Path], Any]] = None,
    health_checker: Optional[Callable[[Path], Any]] = None,
    backup: Optional[Path] = None,
    failed: Optional[Path] = None,
    remover: Optional[Callable[[Path], bool]] = None,
    remove_backup: bool = True,
    recover: bool = True,
    label: str = "runtime",
) -> Dict[str, Any]:
    """Move *source* into *destination* with verification and rollback.

    The previous tree stays at *backup* until the candidate is active and its
    optional health check passes.  A failed check moves the candidate to
    *failed* and restores the previous tree.  A stale backup is recovered when
    the destination is missing, and otherwise removed before a new swap.

    Returns a report with ``backup_removed`` and ``had_destination``.  The
    candidate source is left in place when verification fails.
    """
    source = Path(source)
    destination = Path(destination)
    backup = (
        Path(backup)
        if backup is not None
        else destination.with_name(destination.name + ".old")
    )
    failed = (
        Path(failed)
        if failed is not None
        else destination.with_name(destination.name + ".failed")
    )
    remover = remover or remove_tree

    if is_link_like(source) or not source.is_dir():
        raise ReplacementError(
            f"staged {label} is not a real folder: {source}", stage="validate"
        )
    if is_link_like(destination):
        raise ReplacementError(
            f"{label} destination must not be a symbolic link: {destination}",
            stage="path_unsafe",
        )
    if is_link_like(backup):
        raise ReplacementError(
            f"previous {label} backup must not be a symbolic link: {backup}",
            stage="path_unsafe",
        )
    if is_link_like(failed):
        raise ReplacementError(
            f"failed {label} backup must not be a symbolic link: {failed}",
            stage="path_unsafe",
        )

    if verifier is not None:
        try:
            result = verifier(source)
        except ReplacementError:
            raise
        except Exception as exc:  # noqa: BLE001 - any verifier failure blocks the swap
            raise ReplacementError(
                f"staged {label} failed verification: {exc}", stage="verify"
            ) from exc
        if result is False:
            raise ReplacementError(
                f"staged {label} failed verification", stage="verify"
            )

    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ReplacementError(
            f"could not create the {label} parent folder: {exc}", stage="prepare"
        ) from exc

    if recover:
        try:
            recover_backup(destination, backup)
        except ReplacementError as exc:
            raise ReplacementError(str(exc), stage="recover") from exc

    if _present(backup):
        if not backup.is_dir():
            raise ReplacementError(
                f"previous {label} backup is not a folder: {backup}",
                stage="cleanup",
            )
        if not remover(backup):
            raise ReplacementError(
                f"previous {label} backup could not be cleaned up: {backup}",
                stage="cleanup",
            )

    had_destination = destination.is_dir() and not is_link_like(destination)
    if _present(destination) and not had_destination:
        raise ReplacementError(
            f"{label} destination is not a folder: {destination}", stage="validate"
        )

    moved_old = False
    try:
        if had_destination:
            move_replace(destination, backup)
            moved_old = True
        move_replace(source, destination)
    except OSError as exc:
        restore_note = ""
        restore_error = ""
        if moved_old and _present(backup) and not _present(destination):
            try:
                move_replace(backup, destination)
            except OSError as restore_exc:
                restore_error = str(restore_exc)
                restore_note = (
                    f"; automatic restore failed: {restore_exc}; "
                    f"previous {label} is at {backup}"
                )
        raise ReplacementError(
            f"could not replace {label} folder {destination}: {exc}{restore_note}",
            stage="activate",
            restore_error=restore_error,
        ) from exc

    if health_checker is not None:
        detail = ""
        healthy = True
        try:
            healthy = bool(health_checker(destination))
        except Exception as exc:  # noqa: BLE001 - any checker failure rolls back
            healthy = False
            detail = str(exc)
        if not healthy:
            if _present(failed):
                try:
                    remover(failed)
                except Exception:  # noqa: BLE001 - best effort cleanup
                    pass
            try:
                move_replace(destination, failed)
            except OSError:
                # If the candidate cannot be preserved, never leave it active.
                remover(destination)
            restored = False
            restore_error = ""
            if had_destination and backup.is_dir() and not is_link_like(backup):
                try:
                    move_replace(backup, destination)
                    restored = True
                except OSError as restore_exc:
                    restore_error = str(restore_exc)
            message = f"the installed {label} failed its health check"
            if detail:
                message += ": " + detail[:200]
            if had_destination:
                if restored:
                    message += f"; the previous {label} was restored"
                else:
                    message += (
                        f"; automatic restore failed: {restore_error}; "
                        f"previous {label} is at {backup}"
                    )
            raise ReplacementError(
                message, stage="health", restore_error=restore_error
            )

    backup_removed = True
    if had_destination and _present(backup) and remove_backup:
        try:
            backup_removed = bool(remover(backup))
        except Exception:  # noqa: BLE001 - report the cleanup failure instead
            backup_removed = False

    return {
        "ok": True,
        "changed": True,
        "source": str(source),
        "destination": str(destination),
        "backup": str(backup),
        "failed": str(failed),
        "had_destination": bool(had_destination),
        "backup_removed": bool(backup_removed),
        "replaced": True,
    }


__all__ = [
    "ReplacementError",
    "discard_tree",
    "move_replace",
    "recover_backup",
    "remove_file",
    "remove_tree",
    "replace_tree",
]
