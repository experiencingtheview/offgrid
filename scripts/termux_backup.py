#!/usr/bin/env python3
"""Encrypted backup and restore for OffGrid hub state on a phone.

This is the command-line front end for ``offgrid.phone_backup``.  Pass the
passphrase through ``OFFGRID_BACKUP_PASSWORD`` (or another variable named by
``--password-env``) for scripts, or type it at the hidden prompt.  The
passphrase is never accepted as a command-line argument, so it does not end up
in shell history.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from offgrid.phone_backup import (  # noqa: E402
    BackupError,
    create_backup,
    inspect_backup,
    restore_backup,
)

DEFAULT_PASSWORD_ENV = "OFFGRID_BACKUP_PASSWORD"


def _passphrase(args: argparse.Namespace, *, confirm: bool = False) -> str:
    env_name = str(getattr(args, "password_env", "") or DEFAULT_PASSWORD_ENV)
    value = os.environ.get(env_name)
    if value:
        return value
    if not sys.stdin.isatty():
        raise BackupError(
            f"no backup passphrase: set {env_name} or run this command in a terminal"
        )
    first = getpass.getpass("Backup passphrase: ")
    if confirm:
        second = getpass.getpass("Repeat passphrase: ")
        if first != second:
            raise BackupError("the passphrases did not match")
    return first


def _default_out() -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    candidate = Path.cwd() / f"offgrid-backup-{stamp}.ogbackup"
    counter = 1
    while candidate.exists() or candidate.is_symlink():
        candidate = Path.cwd() / f"offgrid-backup-{stamp}-{counter}.ogbackup"
        counter += 1
    return candidate


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="termux_backup.py",
        description=(
            "Make or restore one encrypted backup of OffGrid hub user state "
            "(chats, settings, memory, peers, guides, battery settings). "
            "Models and app files are not included."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)

    backup = commands.add_parser("backup", help="create an encrypted backup file")
    backup.add_argument("--root", default=".", help="workspace/state root to back up")
    backup.add_argument("--out", default="", help="output .ogbackup file")
    backup.add_argument(
        "--state-dir",
        default="",
        help="Termux hub state folder (default: <root>/.offgrid/termux-hub if present)",
    )
    backup.add_argument(
        "--include",
        action="append",
        default=[],
        metavar="PATH",
        help="extra file or folder inside --root to include (repeatable)",
    )
    backup.add_argument("--force", action="store_true", help="replace an existing backup file")
    backup.add_argument(
        "--password-env",
        default=DEFAULT_PASSWORD_ENV,
        metavar="NAME",
        help=f"environment variable that holds the passphrase (default {DEFAULT_PASSWORD_ENV})",
    )
    backup.add_argument("--json", action="store_true", help="print a small JSON result")

    restore = commands.add_parser("restore", help="restore an encrypted backup")
    restore.add_argument("archive", help=".ogbackup file to restore")
    restore.add_argument("--root", default=".", help="destination workspace root")
    restore.add_argument(
        "--state-dir",
        default="",
        help="destination Termux hub state folder (default: <root>/.offgrid/termux-hub)",
    )
    restore.add_argument(
        "--replace",
        action="store_true",
        help="allow a non-empty destination; save replaced files beside it first",
    )
    restore.add_argument(
        "--password-env",
        default=DEFAULT_PASSWORD_ENV,
        metavar="NAME",
        help=f"environment variable that holds the passphrase (default {DEFAULT_PASSWORD_ENV})",
    )
    restore.add_argument("--json", action="store_true", help="print a JSON result")

    listing = commands.add_parser(
        "list", aliases=["inspect"], help="verify and list an encrypted backup"
    )
    listing.add_argument("archive", help=".ogbackup file to inspect")
    listing.add_argument(
        "--password-env",
        default=DEFAULT_PASSWORD_ENV,
        metavar="NAME",
        help=f"environment variable that holds the passphrase (default {DEFAULT_PASSWORD_ENV})",
    )
    listing.add_argument("--json", action="store_true", help="print the manifest as JSON")
    return parser


def _cmd_backup(args: argparse.Namespace) -> int:
    passphrase = _passphrase(args, confirm=True)
    root = Path(args.root).expanduser()
    out = Path(args.out).expanduser() if str(args.out).strip() else _default_out()
    state = Path(args.state_dir).expanduser() if str(args.state_dir).strip() else None
    includes: List[Path] = [Path(item).expanduser() for item in (args.include or [])]
    path = create_backup(
        root,
        out,
        passphrase,
        state_dir=state,
        extra_paths=includes,
        overwrite=bool(args.force),
    )
    try:
        size = path.stat().st_size
    except OSError:
        size = 0
    if args.json:
        print(json.dumps({"backup": str(path), "bytes": size}, indent=2))
    else:
        print(f"Encrypted backup written: {path} ({size} bytes)")
        print("Keep the passphrase safe; it cannot be recovered from this file.")
    return 0


def _cmd_restore(args: argparse.Namespace) -> int:
    passphrase = _passphrase(args)
    root = Path(args.root).expanduser()
    state = Path(args.state_dir).expanduser() if str(args.state_dir).strip() else None
    result = restore_backup(
        Path(args.archive).expanduser(),
        root,
        passphrase,
        state_dir=state,
        replace=bool(args.replace),
    )
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print("Encrypted backup restored.")
    print(f"  files: {result['files']}")
    print(f"  workspace: {result['workspace']}")
    if result.get("state_dir"):
        print(f"  hub state: {result['state_dir']}")
    for snapshot in result.get("pre_restore_backups", []):
        print(f"  previous files saved in: {snapshot}")
    print("Start the hub again to use the restored state.")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    passphrase = _passphrase(args)
    data: Dict[str, Any] = inspect_backup(Path(args.archive).expanduser(), passphrase)
    if args.json:
        print(json.dumps(data, indent=2))
        return 0
    print(f"Backup format: {data.get('schema', '')}")
    print(f"Created: {data.get('created_at', 'unknown')}")
    print(f"Source platform: {data.get('source_platform', 'unknown')}")
    print(f"Files: {data.get('file_count', 0)} ({data.get('total_bytes', 0)} bytes)")
    sections = data.get("sections") or {}
    for name in sorted(sections):
        print(f"  {name}: {sections[name]} file(s)")
    for item in data.get("files", []):
        print(
            f"  {item.get('section', '')}/{item.get('path', '')}"
            f"  {item.get('size', 0)} bytes"
        )
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "backup":
            return _cmd_backup(args)
        if args.command == "restore":
            return _cmd_restore(args)
        if args.command in ("list", "inspect"):
            return _cmd_list(args)
        parser.error("unknown command")
        return 2
    except BackupError as exc:
        print(f"OffGrid backup: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"OffGrid backup: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("OffGrid backup: stopped", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
