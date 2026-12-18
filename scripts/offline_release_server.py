#!/usr/bin/env python3
"""Run an offline release mirror and self-checking hardware server.

The server never downloads anything.  Point it at a source checkout, a local
directory of the six pinned Python archives, and optionally the signed release
files.  It verifies the mirror, repairs the digest table when the archives are
trustworthy, and serves a dashboard, health endpoint, notifications, and the
local files so another machine on the LAN can use them offline.

Examples:
    python3 scripts/offline_release_server.py --once \\
        --repo . --archives /srv/offgrid/archives

    python3 scripts/offline_release_server.py \\
        --repo /srv/offgrid/repo \\
        --archives /srv/offgrid/archives \\
        --artifacts /srv/offgrid/releases \\
        --state-dir /var/lib/offgrid-release-guard \\
        --host 0.0.0.0 --port 8790
"""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from offgrid.release_guard import (  # noqa: E402
    DEFAULT_MIN_FREE_GB,
    GuardError,
    Notification,
    NotificationStore,
    ReleaseGuard,
    ReleaseGuardServer,
)


def _announce(notification: Notification, command: str = "", *, quiet: bool = False) -> None:
    if not quiet:
        print(f"[{notification.level}] {notification.message}", flush=True)
        if notification.fix:
            print(f"       {notification.fix}", flush=True)
    if not command:
        return
    try:
        completed = subprocess.run(
            shlex.split(command),
            input=json.dumps(notification.as_dict(), ensure_ascii=True),
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
            stdout=sys.stderr if quiet else None,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"notification command failed: {exc}", file=sys.stderr, flush=True)
        return
    if completed.returncode != 0:
        print(
            f"notification command exited {completed.returncode}",
            file=sys.stderr,
            flush=True,
        )


def _output(report, new_notifications, as_json: bool) -> None:
    if as_json:
        payload = report.as_dict()
        payload["new_notifications"] = [
            item.as_dict() for item in new_notifications
        ]
        print(json.dumps(payload, indent=2, sort_keys=True))
        return
    print(report.as_text())
    if new_notifications:
        print()
        print(f"New notifications: {len(new_notifications)}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path("."),
        help="source checkout containing launch/ and offgrid/ (default: current directory)",
    )
    parser.add_argument(
        "--archives",
        type=Path,
        help="directory containing <platform>.tar.gz pinned archives (default: <repo>/archives)",
    )
    parser.add_argument(
        "--table",
        type=Path,
        help="digest table to repair (default: <repo>/launch/python-tree-digests.txt)",
    )
    parser.add_argument(
        "--artifacts",
        type=Path,
        help="directory containing signed portable release files to verify and serve",
    )
    parser.add_argument(
        "--state-dir",
        type=Path,
        help="state and notifications directory (default: <repo>/.offgrid/release-guard)",
    )
    parser.add_argument(
        "--notify-file",
        type=Path,
        help="JSONL notification log (default: <state-dir>/notifications.jsonl)",
    )
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8790, help="listen port (default: 8790)")
    parser.add_argument(
        "--interval",
        type=float,
        default=300.0,
        help="seconds between checks in server mode (default: 300)",
    )
    parser.add_argument(
        "--min-free-gb",
        type=float,
        default=DEFAULT_MIN_FREE_GB,
        help=f"minimum free disk before flagging the mirror (default: {DEFAULT_MIN_FREE_GB:g})",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="run one check and exit; use 0 for a healthy mirror and 1 for attention",
    )
    parser.add_argument(
        "--no-fix",
        action="store_true",
        help="report a stale digest table instead of repairing it",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output with --once")
    parser.add_argument(
        "--notify-command",
        default="",
        help=(
            "local command run for each new notification; it receives the event "
            "as JSON on stdin (for example: notify-send 'OffGrid release guard')"
        ),
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    repo = args.repo.resolve()
    archives = args.archives if args.archives is not None else repo / "archives"
    if not archives.is_absolute():
        archives = repo / archives
    table = args.table
    if table is not None and not table.is_absolute():
        table = repo / table
    artifacts = args.artifacts
    if artifacts is not None and not artifacts.is_absolute():
        artifacts = repo / artifacts
    state_dir = args.state_dir if args.state_dir is not None else repo / ".offgrid" / "release-guard"
    if not state_dir.is_absolute():
        state_dir = repo / state_dir
    notify_file = args.notify_file
    if notify_file is not None and not notify_file.is_absolute():
        notify_file = repo / notify_file
    if args.interval <= 0:
        print("--interval must be greater than zero", file=sys.stderr)
        return 2
    if args.port < 0 or args.port > 65535:
        print("--port must be between 0 and 65535", file=sys.stderr)
        return 2

    guard = ReleaseGuard(
        repo,
        archives,
        table=table,
        artifacts=artifacts,
        min_free_gb=args.min_free_gb,
        fix=not args.no_fix,
    )
    try:
        store = NotificationStore(state_dir, notifications=notify_file)
    except GuardError as exc:
        print(f"release guard state failed: {exc}", file=sys.stderr)
        return 2

    if args.once:
        try:
            report = guard.run()
            new = store.record(report)
        except (GuardError, OSError) as exc:
            print(f"release guard failed: {exc}", file=sys.stderr)
            return 2
        for notification in new:
            _announce(notification, args.notify_command, quiet=bool(args.json))
        _output(report, new, bool(args.json))
        return 0 if report.healthy else 1

    server = ReleaseGuardServer(
        guard,
        store=store,
        host=args.host,
        port=args.port,
        interval=args.interval,
        on_notification=lambda notification: _announce(
            notification, args.notify_command
        ),
    )
    try:
        server.start()
        print(f"OffGrid release guard: {server.url}", flush=True)
        print(f"Dashboard: {server.url}/", flush=True)
        print(f"Health:    {server.url}/health", flush=True)
        print(f"State:     {state_dir}", flush=True)
        print()
        print(server.report_text(), flush=True)
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nrelease guard stopped", flush=True)
        server.stop()
        return 130
    except (GuardError, OSError) as exc:
        print(f"release guard failed: {exc}", file=sys.stderr)
        server.stop()
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
