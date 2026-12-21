#!/usr/bin/env python3
"""OffGrid Doctor's Bag diagnostic helper.

This file is copied to a USB stick by OffGrid. It uses only the Python standard
library, works offline, and does not change, delete, or repair anything on the
checked computer. Save the report beside the bag or on the USB stick.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

VERSION = "1.0"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _check_target(target: Path) -> list:
    rows = []
    if not target.exists():
        rows.append({"id": "target_exists", "status": "fail", "detail": f"Folder not found: {target}", "next_step": "Check the drive path and try again."})
        return rows
    if not target.is_dir():
        rows.append({"id": "target_exists", "status": "fail", "detail": f"Not a folder: {target}", "next_step": "Point at the OffGrid workspace folder."})
        return rows
    rows.append({"id": "target_exists", "status": "ok", "detail": f"Folder found: {target}", "next_step": ""})
    try:
        listing = sorted(os.listdir(target))[:50]
        readable = True
    except OSError as exc:
        listing = []
        readable = False
        rows.append({"id": "target_readable", "status": "fail", "detail": f"Cannot list the folder: {exc}", "next_step": "Check drive permissions or try another USB port."})
    if readable:
        rows.append({"id": "target_readable", "status": "ok", "detail": f"Folder can be listed ({len(listing)} shown).", "next_step": ""})
    markers = []
    offgrid_dir = target / ".offgrid"
    if offgrid_dir.is_dir():
        markers.append(".offgrid state folder")
    for name in ("rv-hub", "CHANGELOG.md", "README.md"):
        if (target / name).exists():
            markers.append(name)
    if markers:
        rows.append({"id": "offgrid_markers", "status": "ok", "detail": "Found: " + ", ".join(markers), "next_step": ""})
    else:
        rows.append({"id": "offgrid_markers", "status": "warn", "detail": "No OffGrid workspace markers found in this folder.", "next_step": "Make sure you chose the OffGrid folder, or check a USB/field pack instead."})
    backups = sorted(target.glob("*.ogcb"))
    backups += sorted((target / "backups").glob("*.ogcb")) if (target / "backups").is_dir() else []
    if backups:
        rows.append({"id": "backups", "status": "ok", "detail": f"Found {len(backups)} backup file(s): " + ", ".join(p.name for p in backups[:5]), "next_step": "Verify a backup with: offgrid data-safety drill BACKUP --passphrase-file FILE"})
    else:
        rows.append({"id": "backups", "status": "warn", "detail": "No .ogcb backup files found in this folder.", "next_step": "Look for backups on another drive, or make a new backup when the computer runs."})
    return rows


def build_report(check_dir: str = "") -> dict:
    now = _now()
    rows = []
    rows.append({"id": "host", "status": "ok", "detail": f"{platform.node() or 'unknown host'} running {platform.system()} {platform.release()} ({platform.machine()})", "next_step": ""})
    py = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    rows.append({"id": "python", "status": "ok" if sys.version_info >= (3, 9) else "warn", "detail": f"Python {py} at {sys.executable}", "next_step": "" if sys.version_info >= (3, 9) else "OffGrid needs Python 3.9 or newer. Use a newer live system."})
    target = Path(check_dir).expanduser() if check_dir else Path.cwd()
    if check_dir:
        rows.extend(_check_target(target))
    try:
        usage_dir = target if target.is_dir() else Path.cwd()
        usage = shutil.disk_usage(str(usage_dir))
        free_gb = usage.free / (1024 ** 3)
        total_gb = usage.total / (1024 ** 3)
        rows.append({"id": "disk_space", "status": "ok" if free_gb >= 1 else "warn", "detail": f"{free_gb:.1f} GB free of {total_gb:.1f} GB", "next_step": "" if free_gb >= 1 else "Free some space on the drive before backups or updates."})
    except OSError as exc:
        rows.append({"id": "disk_space", "status": "warn", "detail": f"Could not read disk space: {exc}", "next_step": "Check the drive is mounted."})
    try:
        with tempfile.TemporaryDirectory(prefix="offgrid-doctor-") as temp_dir:
            probe = Path(temp_dir) / "probe.txt"
            probe.write_text("ok", encoding="utf-8")
            ok = probe.read_text(encoding="utf-8") == "ok"
        rows.append({"id": "temp_write", "status": "ok" if ok else "fail", "detail": "Temporary folder read/write test passed (no user files touched).", "next_step": "" if ok else "The system temp folder is not writable."})
    except OSError as exc:
        rows.append({"id": "temp_write", "status": "fail", "detail": f"Temporary folder test failed: {exc}", "next_step": "The live system may be read-only or full. Try another USB port or live system."})
    rows.append({"id": "network", "status": "ok", "detail": "No network test was run. The Doctor's Bag is offline by design.", "next_step": ""})
    counts = {"ok": 0, "warn": 0, "fail": 0}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {
        "schema": "offgrid.doctor-report/1",
        "version": VERSION,
        "generated_at": now,
        "checked_folder": str(target) if check_dir else "",
        "read_only": True,
        "counts": counts,
        "checks": rows,
        "note": "This report lists checks only. It does not repair, format, or delete anything.",
    }


def format_report(report: dict) -> str:
    counts = report["counts"]
    lines = [
        "OffGrid Doctor's Bag report",
        f"Generated: {report['generated_at']}",
        f"Read-only check. OK: {counts.get('ok', 0)}  WARN: {counts.get('warn', 0)}  FAIL: {counts.get('fail', 0)}",
    ]
    if report.get("checked_folder"):
        lines.append(f"Checked folder: {report['checked_folder']}")
    for row in report["checks"]:
        lines.append(f"[{row['status'].upper()}] {row['id']}: {row['detail']}")
        if row.get("next_step"):
            lines.append(f"   Next step: {row['next_step']}")
    lines.append("")
    lines.append(report["note"])
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="OffGrid Doctor's Bag offline read-only check")
    parser.add_argument("--check-dir", default="", help="OffGrid folder or drive to inspect (read-only)")
    parser.add_argument("--out", default="", help="save the plain report to this new file")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)
    report = build_report(args.check_dir)
    text = format_report(report)
    if args.out:
        output = Path(args.out).expanduser()
        if output.exists():
            print("Refusing to overwrite existing report file: " + str(output), file=sys.stderr)
            return 2
        try:
            output.write_text(text, encoding="utf-8")
        except OSError as exc:
            print("Could not save report: " + str(exc), file=sys.stderr)
            return 1
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(text, end="")
    return 0 if report["counts"].get("fail", 0) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
