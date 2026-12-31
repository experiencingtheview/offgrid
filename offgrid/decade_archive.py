"""Decade Archive: local preservation plan and SHA-256 checksums.

Creates a read-only baseline of a folder, writes a manifest copy only to a new
file, tracks copy locations you record, and verifies files against the
baseline later. It never deletes, moves, or uploads files and makes no copies
by itself.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from . import round14_common as common

FILENAME = "decade_archive.json"
MAX_FILES = 5000
MAX_BYTES = 2_000_000_000
SOURCE_LINKS = [
    {"authority": "Library of Congress", "title": "Personal Digital Archiving", "url": "https://www.loc.gov/static/programs/digital-preservation/personal-digital-archiving", "checked_on": "2026-12-21"},
    {"authority": "Library of Congress", "title": "Preservation: Reformatting FAQ (how do I preserve my digital files?)", "url": "https://www.loc.gov/preservation/about/faqs/reformatting.html", "checked_on": "2026-12-21"},
]

PRESERVATION_STEPS = [
    "Keep at least three copies: the working copy plus two backups.",
    "Use at least two kinds of storage media, such as a USB drive and an external disk.",
    "Keep at least one copy in a separate safe place away from the computer.",
    "Keep a printed or off-device copy of the manifest and this checklist with the backups.",
    "Check checksums at least once a year and after any move or disk problem. Replace failing media.",
    "Move copies to a current storage medium about every five years, and keep files in common open formats where you can.",
    "Write a short plain-text README that says what the archive holds and who should keep it.",
    "Do not rely on one drive, one company, or one password. Store passwords safely and separately.",
]


ArchiveError = common.Round14Error


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"archives": {}, "next_archive": 1, "next_copy": 1})


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def scan_folder(source_dir: Any) -> Dict[str, Any]:
    root = Path(source_dir).expanduser()
    if root.is_symlink():
        raise ArchiveError("source folder must not be a symlink")
    if not root.is_dir():
        raise ArchiveError(f"source folder does not exist: {root}")
    root = root.resolve()
    files: Dict[str, Dict[str, Any]] = {}
    skipped_symlinks = 0
    total = 0
    for current, dirs, names in os.walk(root, followlinks=False):
        current_path = Path(current)
        dirs[:] = sorted(d for d in dirs if not (current_path / d).is_symlink())
        for name in sorted(names):
            path = current_path / name
            if path.is_symlink():
                skipped_symlinks += 1
                continue
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            size = path.stat().st_size
            total += size
            if len(files) >= MAX_FILES:
                raise ArchiveError(f"folder has more than {MAX_FILES} files; archive smaller folders in parts")
            if total > MAX_BYTES:
                raise ArchiveError("folder is larger than the 2 GB scan limit; archive smaller folders in parts")
            files[rel] = {"size": size, "sha256": _sha256(path)}
    if not files:
        raise ArchiveError("source folder has no regular files to archive")
    return {"files": files, "file_count": len(files), "total_bytes": total, "skipped_symlinks": skipped_symlinks}


def _manifest(archive: Mapping[str, Any]) -> Dict[str, Any]:
    rows = [{"path": rel, "size": info["size"], "sha256": info["sha256"]} for rel, info in sorted(archive["files"].items())]
    return {
        "schema": "offgrid.decade-archive-manifest/1",
        "archive_id": archive["id"],
        "name": archive["name"],
        "created_at": archive["created_at"],
        "file_count": archive["file_count"],
        "total_bytes": archive["total_bytes"],
        "skipped_symlinks": archive["skipped_symlinks"],
        "files": rows,
        "note": "Keep this manifest with every backup copy. Check SHA-256 hashes at least once a year. The manifest does not contain file contents.",
    }


def baseline(workspace: Any, source_dir: Any, *, name: str = "", output: Any = "", now: Optional[datetime] = None) -> Dict[str, Any]:
    out_path = None
    if output not in (None, ""):
        out_path = Path(output).expanduser()
        if out_path.exists():
            raise ArchiveError(f"refusing to overwrite existing manifest file: {out_path}")
    scan = scan_folder(source_dir)
    root = Path(source_dir).expanduser().resolve()
    state = _state(workspace)
    archive_id = f"archive-{int(state.get('next_archive', 1))}"
    state["next_archive"] = int(state.get("next_archive", 1)) + 1
    archive_name = common.clean_text(name, 100, "archive name") or root.name
    created = common.now_iso(now)
    archive = {
        "id": archive_id,
        "name": archive_name,
        "source_dir": str(root),
        "created_at": created,
        "file_count": scan["file_count"],
        "total_bytes": scan["total_bytes"],
        "skipped_symlinks": scan["skipped_symlinks"],
        "files": scan["files"],
        "copies": [],
    }
    state.setdefault("archives", {})[archive_id] = archive
    result: Dict[str, Any] = {
        "message": f"Decade archive baseline saved: {archive_id} ({archive['file_count']} files, {archive['total_bytes']} bytes). No files were changed or copied.",
        "archive": {key: archive[key] for key in ("id", "name", "source_dir", "created_at", "file_count", "total_bytes", "skipped_symlinks")},
        "note": "Keep at least three copies on two kinds of media, with one copy off site. Verify checksums at least once a year.",
    }
    if out_path is not None:
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(_manifest(archive), indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        except OSError as exc:
            raise ArchiveError(f"could not write manifest file: {exc}") from None
        result["manifest_file"] = str(out_path)
    common.save_state(workspace, FILENAME, state)
    return result


def _archive(state: Dict[str, Any], archive_id: str) -> Dict[str, Any]:
    key = str(archive_id or "").strip().lower()
    if key not in state.get("archives", {}):
        raise ArchiveError(f"unknown archive id: {archive_id}")
    return state["archives"][key]


def verify(workspace: Any, archive_id: str, *, source_dir: Any = "") -> Dict[str, Any]:
    state = _state(workspace)
    archive = _archive(state, archive_id)
    root = Path(source_dir).expanduser() if source_dir else Path(archive["source_dir"])
    scan = scan_folder(root)
    before = archive.get("files") or {}
    after = scan["files"]
    missing = sorted(rel for rel in before if rel not in after)
    new = sorted(rel for rel in after if rel not in before)
    changed = sorted(rel for rel in before if rel in after and (before[rel]["sha256"] != after[rel]["sha256"] or int(before[rel]["size"]) != int(after[rel]["size"])))
    unchanged = sum(1 for rel in before if rel in after and rel not in changed)
    ok = not missing and not changed
    if ok:
        message = f"Archive {archive['id']} verified: {unchanged} file(s) match. Keep copies off site and re-check yearly."
    else:
        message = f"Archive {archive['id']} does not match its baseline: {len(changed)} changed, {len(missing)} missing. Replace from a good backup copy."
    return {
        "schema": "offgrid.decade-archive-verify/1",
        "archive_id": archive["id"],
        "name": archive["name"],
        "source_dir": str(root),
        "checked_at": common.now_iso(),
        "ok": ok,
        "unchanged": unchanged,
        "changed": changed,
        "missing": missing,
        "new_files": new,
        "skipped_symlinks": scan["skipped_symlinks"],
        "message": message,
        "note": "Verification is read-only. New files are listed but not an error; add a new baseline to include them.",
    }


def format_verify(report: Mapping[str, Any]) -> List[str]:
    lines = [
        f"Decade Archive verify: {report['archive_id']} ({report['name']})",
        f"Folder: {report['source_dir']}",
        f"Result: {'OK' if report['ok'] else 'MISMATCH'} - {report['unchanged']} unchanged, {len(report['changed'])} changed, {len(report['missing'])} missing, {len(report['new_files'])} new",
        str(report["message"]),
    ]
    for rel in report["changed"]:
        lines.append("  CHANGED: " + rel)
    for rel in report["missing"]:
        lines.append("  MISSING: " + rel)
    for rel in report["new_files"]:
        lines.append("  NEW (not in baseline): " + rel)
    lines.append("  " + str(report["note"]))
    return lines


def add_copy(workspace: Any, archive_id: str, *, location: str, media: str, verified_on: Any = None, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    archive = _archive(state, archive_id)
    clean_location = common.clean_text(location, 160, "copy location", required=True)
    clean_media = common.clean_text(media, 60, "media type", required=True)
    day = common.parse_date(verified_on, "verified on") if verified_on not in (None, "") else (now.date() if isinstance(now, datetime) else (now or common.today()))
    current = now.date() if isinstance(now, datetime) else (now or common.today())
    if day > current:
        raise ArchiveError("verified on date cannot be in the future")
    copy_id = f"copy-{int(state.get('next_copy', 1))}"
    state["next_copy"] = int(state.get("next_copy", 1)) + 1
    record = {"id": copy_id, "location": clean_location, "media": clean_media, "verified_on": day.isoformat(), "recorded_at": common.now_iso()}
    archive.setdefault("copies", []).append(record)
    common.save_state(workspace, FILENAME, state)
    media_kinds = len({row["media"].strip().lower() for row in archive["copies"]})
    total_copies = len(archive["copies"]) + 1
    return {
        "message": f"Copy recorded for {archive['id']}: {clean_location} ({clean_media}). Backup copies recorded: {len(archive['copies'])}; total including working copy: {total_copies}; media kinds: {media_kinds}.",
        "copy": record,
        "copy_count": total_copies,
        "media_kinds": media_kinds,
        "note": "OffGrid does not copy the files by itself. Copy them with your normal file tool, then verify checksums on the copy.",
    }


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    today = now.date() if isinstance(now, datetime) else (now or common.today())
    rows: List[Dict[str, Any]] = []
    for key in sorted(state.get("archives", {})):
        archive = state["archives"][key]
        created = common.parse_date(str(archive.get("created_at") or "")[:10], "created at")
        next_verify = (created + timedelta(days=365)).isoformat()
        copies = archive.get("copies", [])
        media_kinds = len({row["media"].strip().lower() for row in copies})
        rows.append(
            {
                "id": archive["id"],
                "name": archive["name"],
                "source_dir": archive["source_dir"],
                "file_count": archive["file_count"],
                "total_bytes": archive["total_bytes"],
                "copies": copies,
                "copy_count": len(copies) + 1,
                "backup_copies_recorded": len(copies),
                "media_kinds": media_kinds,
                "next_verify": next_verify,
                "verify_due": today >= common.parse_date(next_verify, "next verify"),
                "missing_steps": [
                    step
                    for step, problem in (
                        ("Record at least two backup copies so there are three copies in total.", len(copies) < 2),
                        ("Use at least two kinds of media.", media_kinds < 2),
                        ("Record at least one copy kept in a separate place.", not any("off" in row["location"].lower() or "safe" in row["location"].lower() or "away" in row["location"].lower() for row in copies)),
                    )
                    if problem
                ],
            }
        )
    return {
        "archives": rows,
        "count": len(rows),
        "preservation_steps": list(PRESERVATION_STEPS),
        "sources": list(SOURCE_LINKS),
        "note": "OffGrid creates checksums and local manifests only. It does not copy, upload, or delete files.",
    }


def format_status(report: Mapping[str, Any]) -> List[str]:
    lines = ["Decade Archive preservation status", f"Archives: {report['count']}"]
    for row in report["archives"]:
        lines.append(f"  {row['id']}: {row['name']} ({row['file_count']} files, {row['total_bytes']} bytes)")
        lines.append(f"     Source: {row['source_dir']}  |  Backup copies recorded: {row['backup_copies_recorded']}  |  Media kinds: {row['media_kinds']}")
        lines.append(f"     Next checksum check: {row['next_verify']}" + (" (DUE NOW)" if row["verify_due"] else ""))
        for missing in row["missing_steps"]:
            lines.append("     Todo: " + missing)
    if not report["archives"]:
        lines.append("  None yet. Create one with: offgrid decade-archive baseline SOURCE_FOLDER --name \"Family photos\"")
    lines.append("Preservation steps:")
    lines.extend("  - " + step for step in report["preservation_steps"])
    lines.append("Sources (checked by OffGrid; pages are not fetched at runtime):")
    for source in report["sources"]:
        lines.append(f"  - {source['authority']}: {source['title']} - {source['url']}")
    lines.append("Note: " + report["note"])
    return lines
