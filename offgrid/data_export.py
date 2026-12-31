"""One-click export of the user's own data in open formats: CSV, JSON, Markdown.

Included: sensor history (CSV + raw JSON), latest sensor state JSON, notes and
guides (Markdown/text), learning progress, class progress, explainer record,
maintenance record, and non-secret settings.
Excluded on purpose: API keys, tokens, secrets, private signing keys, model
weights, encrypted backups, and map pack binaries.

The export is written to a new local folder. It never edits or deletes the
source data, needs no account, and uses no network.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
from dataclasses import fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from . import __version__

HISTORY_FIELDS = (
    "at",
    "simulated",
    "batteryPct",
    "solarW",
    "loadW",
    "freshPct",
    "greyPct",
    "blackPct",
    "cabinF",
    "bedroomF",
    "garageF",
    "outsideF",
    "batteryTempF",
)
SECRET_WORDS = ("key", "token", "secret", "password", "passphrase", "credential")
MAX_NOTES = 500
MAX_NOTE_BYTES = 2 * 1024 * 1024
MAX_HISTORY_BYTES = 50 * 1024 * 1024


class ExportError(ValueError):
    """A data export request is invalid, with a plain reason."""


def _now_iso(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_export_name(value: Any) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 80 or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-" for ch in text):
        return "export"
    return text


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _safe_settings(config: Any) -> tuple:
    safe: Dict[str, Any] = {}
    excluded: List[str] = []
    names = {f.name for f in fields(config)} if hasattr(config, "__dataclass_fields__") else set()
    for name in sorted(names):
        if name.startswith("_"):
            continue
        lowered = name.lower()
        if any(word in lowered for word in SECRET_WORDS):
            excluded.append(name)
            continue
        value = getattr(config, name, None)
        if isinstance(value, (str, int, float, bool)) or value is None:
            safe[name] = value
        elif isinstance(value, (list, tuple)):
            safe[name] = list(value)
        else:
            safe[name] = str(value)
    return safe, excluded


def _read_history(data_dir: Path) -> tuple:
    path = data_dir / "history.json"
    if not path.is_file() or path.is_symlink():
        return [], None
    try:
        if path.stat().st_size > MAX_HISTORY_BYTES:
            return [], "history.json is too large to export (over 50 MB); the newest part was skipped"
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [], f"history.json could not be read: {exc}"
    samples = raw.get("samples") if isinstance(raw, dict) else raw
    if not isinstance(samples, list):
        return [], "history.json did not contain a samples list"
    clean = []
    for item in samples:
        if not isinstance(item, dict):
            continue
        row = {"at": str(item.get("at") or ""), "simulated": bool(item.get("simulated", False))}
        for field in HISTORY_FIELDS:
            if field in ("at", "simulated"):
                continue
            value = item.get(field)
            row[field] = value if isinstance(value, (int, float)) and not isinstance(value, bool) else ""
        clean.append(row)
    return clean, None


def _write_history_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(HISTORY_FIELDS))
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in HISTORY_FIELDS})


def _copy_notes(workspace: Path, export_root: Path) -> List[str]:
    included: List[str] = []
    sources = [
        ("notes", workspace / "notes"),
        (".offgrid/notes", workspace / ".offgrid" / "notes"),
        (".offgrid/guides", workspace / ".offgrid" / "guides"),
        ("offgrid-library/notes", workspace / "offgrid-library" / "notes"),
    ]
    count = 0
    for label, folder in sources:
        if not folder.is_dir() or folder.is_symlink():
            continue
        for path in sorted(folder.rglob("*")):
            if count >= MAX_NOTES:
                break
            try:
                if path.is_symlink() or not path.is_file() or path.suffix.lower() not in (".md", ".txt", ".markdown"):
                    continue
                if path.stat().st_size > MAX_NOTE_BYTES:
                    continue
                relative = path.relative_to(folder)
                target = export_root / "notes" / label.replace("/", "_") / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
                included.append(str(target.relative_to(export_root)).replace("\\", "/"))
                count += 1
            except OSError:
                continue
    return included


def _copy_progress(workspace: Path, export_root: Path) -> List[str]:
    included: List[str] = []
    targets = [
        (workspace / ".offgrid" / "learning.json", "progress/learning.json"),
        (workspace / ".offgrid" / "explainer" / "records.jsonl", "progress/explainer-records.jsonl"),
        (workspace / ".offgrid" / "maintenance" / "state.json", "progress/maintenance.json"),
        (workspace / ".offgrid" / "alerts" / "routing.json", "settings/alert-routing.json"),
        (workspace / ".offgrid" / "alerts" / "state.json", "progress/alert-routing-state.json"),
    ]
    teach = workspace / ".offgrid" / "teach" / "classes"
    if teach.is_dir() and not teach.is_symlink():
        for path in sorted(teach.glob("*.json")):
            targets.append((path, f"progress/teach/{path.name}"))
    for source, relative in targets:
        try:
            if source.is_symlink() or not source.is_file() or source.stat().st_size > MAX_NOTE_BYTES:
                continue
            target = export_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            included.append(relative)
        except OSError:
            continue
    return included


def _readme_text(report: Mapping[str, Any]) -> str:
    lines = [
        "# OffGrid data export",
        "",
        f"Exported: {report.get('generated_at', '')}",
        f"OffGrid version: {report.get('app_version', '')}",
        "",
        "This folder is your data in open formats. No account is needed, and nothing here locks you in.",
        "",
        "## What is included",
        "",
        "- `sensor-history.csv` and `sensor-history.json`: RV sensor history (battery, solar, loads, tank levels, temperatures).",
        "- `sensor-state.json`: the latest saved RV Hub state, when present.",
        "- `notes/`: your notes and guides as Markdown or plain text.",
        "- `progress/`: learning progress, class progress, explainer record, maintenance record, and alert routing state.",
        "- `settings/settings.json` and `settings/settings.md`: non-secret OffGrid settings.",
        "- `manifest.json`: file sizes and SHA-256 hashes so you can check the copy later.",
        "",
        "## What is NOT included (on purpose)",
        "",
        "- API keys, access tokens, passwords, passphrases, and private signing keys.",
        "- Model files, runtime files, encrypted backups, map pack binaries, and the OffGrid program itself.",
        "- Anything from other computers or other people.",
        "",
        "## How to use it",
        "",
        "CSV files open in any spreadsheet. JSON files open in any text editor or data tool. Markdown files open in any text editor.",
        "Notes and settings are copied as they are; read them before sharing the folder with anyone.",
        "",
        "The export did not change or delete any source data.",
        "",
    ]
    return "\n".join(lines)


def _manifest(export_root: Path, extra: Dict[str, Any]) -> Dict[str, Any]:
    files = []
    for path in sorted(export_root.rglob("*")):
        if path.is_file() and path.name != "manifest.json":
            data = path.read_bytes()
            files.append(
                {
                    "path": str(path.relative_to(export_root)).replace("\\", "/"),
                    "size": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            )
    return {
        "schema": "offgrid.export/1",
        "generated_at": extra.get("generated_at"),
        "app_version": __version__,
        "files": files,
        "sections": extra.get("sections", {}),
        "excluded": extra.get("excluded", []),
    }


def export_user_data(
    workspace: Any,
    config: Any,
    *,
    output_dir: Any = None,
    rv_hub_data: Any = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Create a new export folder with the user's data. Never overwrites."""
    root = Path(workspace).expanduser()
    stamp = _now_iso(now)
    if output_dir:
        target = Path(output_dir).expanduser()
        if target.exists():
            raise ExportError(f"export folder already exists: {target}. Choose a new folder name; nothing was overwritten.")
    else:
        base_name = "offgrid-export-" + (now or datetime.now(timezone.utc)).strftime("%Y%m%d-%H%M%S")
        target = root / base_name
        suffix = 1
        while target.exists():
            suffix += 1
            target = root / f"{base_name}-{suffix}"
    try:
        target.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        raise ExportError(f"could not create the export folder: {exc}") from None

    sections: Dict[str, Any] = {}
    warnings: List[str] = []

    data_dir = Path(rv_hub_data).expanduser() if rv_hub_data else root / "rv-hub" / "data"
    rows, history_error = _read_history(data_dir)
    if history_error:
        warnings.append(history_error)
    _write_history_csv(target / "sensor-history.csv", rows)
    history_raw = data_dir / "history.json"
    if history_raw.is_file() and not history_raw.is_symlink() and history_raw.stat().st_size <= MAX_HISTORY_BYTES:
        try:
            shutil.copy2(history_raw, target / "sensor-history.json")
        except OSError as exc:
            warnings.append(f"could not copy raw history: {exc}")
    else:
        _write_json(target / "sensor-history.json", {"schema": "offgrid.export-history/1", "simulated": None, "samples": rows})
    sections["sensor_history"] = {"rows": len(rows), "source": str(data_dir / "history.json"), "found": history_raw.is_file()}

    state_raw = data_dir / "state.json"
    if state_raw.is_file() and not state_raw.is_symlink() and state_raw.stat().st_size <= MAX_NOTE_BYTES:
        try:
            shutil.copy2(state_raw, target / "sensor-state.json")
            sections["sensor_state"] = {"included": True, "source": str(state_raw)}
        except OSError as exc:
            warnings.append(f"could not copy sensor state: {exc}")
            sections["sensor_state"] = {"included": False}
    else:
        sections["sensor_state"] = {"included": False}

    notes = _copy_notes(root, target)
    sections["notes"] = {"files": len(notes), "list": notes[:50]}

    progress = _copy_progress(root, target)
    sections["progress"] = {"files": len(progress), "list": progress[:50]}

    settings, excluded = _safe_settings(config)
    _write_json(target / "settings" / "settings.json", settings)
    md_lines = ["# OffGrid settings export", "", "| Setting | Value |", "|---|---|"]
    for key in sorted(settings):
        md_lines.append(f"| {key} | {settings[key]} |")
    md_lines.extend(
        [
            "",
            "Sensitive settings left out on purpose: " + (", ".join(excluded) if excluded else "none found") + ".",
            "",
        ]
    )
    (target / "settings" / "settings.md").write_text("\n".join(md_lines), encoding="utf-8")
    sections["settings"] = {"fields": sorted(settings), "excluded_secret_fields": excluded}

    payload = {
        "generated_at": stamp,
        "app_version": __version__,
        "sections": sections,
        "excluded": [
            "API keys, tokens, passwords, passphrases, private signing keys",
            "models, runtime files, encrypted backups, map pack binaries, the program",
        ],
    }
    (target / "README.md").write_text(_readme_text({**payload}), encoding="utf-8")
    (target / "manifest.json").write_text(
        json.dumps(_manifest(target, payload), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    return {
        "ok": True,
        "export_dir": str(target),
        "file_count": len(manifest["files"]),
        "bytes": sum(item["size"] for item in manifest["files"]),
        "sections": sections,
        "warnings": warnings,
        "plain": [
            f"Your data export is ready: {target}",
            "  Included: sensor history (CSV + JSON), sensor state, notes, progress, and non-secret settings.",
            "  Not included: API keys, tokens, passwords, private keys, models, backups, and map packs.",
            "  Formats: open CSV, JSON, and Markdown. No account is needed. Read README.md in the folder for details.",
            "  Your source data was not changed or deleted.",
        ],
    }


def verify_export(export_dir: Any) -> Dict[str, Any]:
    """Check every file in an export against its manifest hashes."""
    root = Path(export_dir).expanduser()
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        raise ExportError("manifest.json was not found in that folder")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ExportError(f"manifest.json could not be read: {exc}") from None
    if not isinstance(manifest, dict) or manifest.get("schema") != "offgrid.export/1":
        raise ExportError("that folder does not contain an OffGrid export manifest")
    missing: List[str] = []
    mismatched: List[str] = []
    unsafe: List[str] = []
    resolved_root = root.resolve()
    for entry in manifest.get("files") or []:
        raw_name = str(entry.get("path") or "")
        path = root / raw_name
        try:
            resolved = path.resolve()
            resolved.relative_to(resolved_root)
        except (OSError, ValueError):
            unsafe.append(raw_name)
            continue
        if path.is_symlink() or not path.is_file():
            missing.append(raw_name)
            continue
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry.get("sha256"):
            mismatched.append(raw_name)
    return {
        "ok": not missing and not mismatched and not unsafe,
        "export_dir": str(root),
        "checked": len(manifest.get("files") or []),
        "missing": missing,
        "mismatched": mismatched,
        "unsafe": unsafe,
    }


def format_export(result: Mapping[str, Any]) -> List[str]:
    return list(result.get("plain") or [])
