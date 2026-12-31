"""Kit Graduation Day: first-week checks for a shipped OffGrid kit.

The flow is product guidance only. Lesson text stays owned by the Learning
Center; this module stores topic ids as references and records real results
from the security report, the salvage passport, and a backup restore drill.
A learner graduates only when all three checks pass.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from . import data_safety, scavenger_route, teach
from .round6_common import Round6Error, load_state, now_iso, save_state

STATE_FILE = "kit_graduation.json"
SCHEMA = "offgrid.kit-graduation/1"

DAYS: List[Dict[str, Any]] = [
    {
        "id": "security-check",
        "day": 1,
        "title": "Security check",
        "task": "Run the OffGrid security report and confirm every self-check passes with no mismatches.",
        "lesson_refs": [],
        "how": "offgrid kit-graduation complete security-check",
    },
    {
        "id": "salvage-passport",
        "day": 2,
        "title": "First salvage passport",
        "task": "Add at least one legal salvage find to your salvage passport.",
        "lesson_refs": ["scavenging-safe-salvage", "scavenging-material-sorting"],
        "how": "offgrid scavenger-route add ... then offgrid scavenger-route passport-add ... then offgrid kit-graduation complete salvage-passport",
    },
    {
        "id": "backup-drill",
        "day": 3,
        "title": "Backup drill",
        "task": "Run a restore drill on an encrypted backup and get the plain 'Your data is safe.' verdict.",
        "lesson_refs": [],
        "how": "offgrid kit-graduation complete backup-drill --backup FILE --passphrase-file FILE",
    },
]

DAY_IDS = [item["id"] for item in DAYS]


class GraduationError(Round6Error):
    """A graduation check did not pass or was used in the wrong way."""


def _empty_state() -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "owner": "",
        "started_at": "",
        "days": {},
        "graduated": False,
        "graduated_at": "",
        "certificate": None,
        "updated_at": now_iso(),
    }


def _load(workspace: Any) -> Dict[str, Any]:
    data = load_state(workspace, STATE_FILE, _empty_state)
    if not data.get("days") or not isinstance(data.get("days"), dict):
        data["days"] = {}
    return data


def _save(workspace: Any, data: Dict[str, Any]) -> None:
    data["updated_at"] = now_iso()
    save_state(workspace, STATE_FILE, data)


def start(workspace: Any, *, owner: Any = "") -> Dict[str, Any]:
    data = _load(workspace)
    if not data.get("started_at"):
        data["started_at"] = now_iso()
        data["schema"] = SCHEMA
        data["owner"] = str(owner or "").strip()[:80]
        _save(workspace, data)
    elif owner and not data.get("owner"):
        data["owner"] = str(owner).strip()[:80]
        _save(workspace, data)
    return status(workspace)


def _lesson_reference_status(refs: List[str]) -> List[Dict[str, Any]]:
    known = {item.get("id") for item in teach.list_topics()}
    return [{"id": ref, "available": ref in known} for ref in refs]


def status(workspace: Any) -> Dict[str, Any]:
    data = _load(workspace)
    completed = data.get("days") or {}
    rows = []
    for item in DAYS:
        done = completed.get(item["id"]) if isinstance(completed.get(item["id"]), dict) else None
        rows.append(
            {
                **item,
                "status": "done" if done else "todo",
                "completed_at": done.get("completed_at", "") if done else "",
                "evidence": done.get("evidence", {}) if done else {},
                "lesson_reference_status": _lesson_reference_status(item["lesson_refs"]),
            }
        )
    done_count = sum(1 for row in rows if row["status"] == "done")
    graduated = bool(data.get("graduated")) and done_count == len(DAYS)
    next_row = next((row for row in rows if row["status"] == "todo"), None)
    if graduated:
        headline = "Kit Graduation Day complete. Your first-week checks passed."
        next_step = "Keep the certificate with your kit records and repeat the backup drill each season."
    elif not data.get("started_at"):
        headline = "Kit Graduation Day has not started yet."
        next_step = "Run: offgrid kit-graduation start"
    else:
        headline = f"Kit Graduation Day: {done_count} of {len(DAYS)} first-week days done."
        next_step = f"Next: {next_row['title']}. {next_row['how']}" if next_row else "Run: offgrid kit-graduation graduate"
    return {
        "schema": SCHEMA,
        "started": bool(data.get("started_at")),
        "started_at": data.get("started_at", ""),
        "owner": data.get("owner", ""),
        "days": rows,
        "done_count": done_count,
        "total_days": len(DAYS),
        "graduated": graduated,
        "graduated_at": data.get("graduated_at", "") if graduated else "",
        "certificate": data.get("certificate") if graduated else None,
        "headline": headline,
        "next_step": next_step,
        "note": "Lesson content stays in the Learning Center; this flow links topic ids and records real check results.",
    }


def _complete_security_check(workspace: Path) -> Dict[str, Any]:
    from .config import Config
    from . import security_report

    try:
        report = security_report.build_report(Config(workspace=str(workspace)), workspace)
    except Exception as exc:  # report failures become a plain failed check, never a pass
        raise GraduationError(f"The security check could not run: {exc}") from None
    checks = report.get("self_checks") or []
    failed = [item.get("id") for item in checks if isinstance(item, dict) and not item.get("ok")]
    mismatches = report.get("mismatches") or []
    if not checks or failed or mismatches:
        raise GraduationError(
            "The security check did not pass. Fix these first: "
            + ", ".join([*(failed or []), *[str(item) for item in mismatches[:2]]])
            + ". Then run the command again."
        )
    return {
        "self_checks_passed": len(checks),
        "mismatches": 0,
        "report_generated_at": report.get("generated_at", ""),
    }


def _complete_salvage_passport(workspace: Path) -> Dict[str, Any]:
    entries = scavenger_route.passport(workspace)
    if not entries:
        raise GraduationError(
            "The salvage passport is empty. Save a legal salvage source, add your first find with offgrid scavenger-route passport-add, then run this check again."
        )
    return {"passport_entries": len(entries), "latest_entry": entries[-1]["id"]}


def _complete_backup_drill(backup: Any, passphrase: str, workspace: Path) -> Dict[str, Any]:
    if not str(backup or "").strip():
        raise GraduationError("Give --backup FILE and --passphrase-file FILE (or OFFGRID_PASSPHRASE) for the backup drill.")
    if not str(passphrase or ""):
        raise GraduationError("A passphrase is required for the backup drill. It is not saved.")
    try:
        verdict = data_safety.run_drill(backup, passphrase, workspace_root=workspace)
    except Exception as exc:
        raise GraduationError(f"The backup drill could not run: {exc}") from None
    if verdict.get("verdict") != "safe":
        raise GraduationError(
            "The backup drill did not pass. "
            + str(verdict.get("detail") or "Make a new backup and try again.")
            + " Next step: "
            + str(verdict.get("next_step") or "Check the file and passphrase.")
        )
    return {
        "headline": verdict.get("headline", ""),
        "detail": verdict.get("detail", ""),
        "files": (verdict.get("drill") or {}).get("files", 0),
        "backup_file": Path(str(backup)).name,
    }


def complete(
    workspace: Any,
    day_id: Any,
    *,
    backup: Any = "",
    passphrase: str = "",
    note: Any = "",
    now: Optional[str] = None,
) -> Dict[str, Any]:
    root = Path(workspace).expanduser()
    data = _load(root)
    if not data.get("started_at"):
        data["started_at"] = now_iso()
        data["schema"] = SCHEMA
    key = str(day_id or "").strip()
    if key not in DAY_IDS:
        raise GraduationError("day must be one of: " + ", ".join(DAY_IDS))
    existing = data["days"].get(key)
    if isinstance(existing, dict) and existing.get("completed_at"):
        return {"ok": True, "already_complete": True, "day": key, "message": f"{key} was already complete at {existing['completed_at']}."}
    if key == "security-check":
        evidence = _complete_security_check(root)
    elif key == "salvage-passport":
        evidence = _complete_salvage_passport(root)
    else:
        evidence = _complete_backup_drill(backup, passphrase, root)
    if str(note or "").strip():
        evidence["note"] = str(note).strip()[:200]
    data["days"][key] = {"completed_at": now_iso(), "evidence": evidence}
    _save(root, data)
    report = status(root)
    return {
        "ok": True,
        "already_complete": False,
        "day": key,
        "evidence": evidence,
        "message": f"Day complete: {key}. You have finished {report['done_count']} of {report['total_days']} first-week days.",
        "status": report,
    }


def graduate(workspace: Any) -> Dict[str, Any]:
    root = Path(workspace).expanduser()
    data = _load(root)
    report = status(root)
    if report["done_count"] != len(DAYS):
        missing = [row["title"] for row in report["days"] if row["status"] != "done"]
        raise GraduationError("Cannot graduate yet. Finish: " + ", ".join(missing) + ".")
    if not data.get("graduated"):
        data["graduated"] = True
        data["graduated_at"] = now_iso()
        data["certificate"] = {
            "title": "OffGrid Kit Graduation",
            "owner": data.get("owner", ""),
            "issued_at": data["graduated_at"],
            "first_week_days": [{"id": row["id"], "title": row["title"], "completed_at": row["completed_at"]} for row in report["days"]],
            "note": "This records three completed first-week checks. It is not a license or a replacement for a qualified technician.",
        }
        data["certificate"]["fingerprint"] = __import__("hashlib").sha256(
            repr(sorted((row["id"], row["completed_at"]) for row in report["days"])).encode("utf-8")
        ).hexdigest()[:16]
        _save(root, data)
    return {
        "ok": True,
        "graduated": True,
        "graduated_at": data["graduated_at"],
        "certificate": data["certificate"],
        "message": "Kit Graduation Day complete. Your first-week checks passed and the record is saved locally.",
    }


def format_status(report: Dict[str, Any]) -> List[str]:
    lines = [report["headline"]]
    if report.get("owner"):
        lines.append(f"  Owner: {report['owner']}")
    for row in report["days"]:
        mark = "DONE" if row["status"] == "done" else "TODO"
        lines.append(f"  Day {row['day']} [{mark}] {row['title']}: {row['task']}")
        if row["status"] == "done":
            lines.append(f"     Completed: {row['completed_at']}")
            for reference in row.get("lesson_reference_status") or []:
                if not reference["available"]:
                    lines.append(f"     Lesson reference {reference['id']}: not found in the Learning Center.")
        else:
            lines.append(f"     How: {row['how']}")
            for reference in row.get("lesson_reference_status") or []:
                lines.append(
                    f"     Learning Center topic reference: {reference['id']} "
                    + ("(available)" if reference["available"] else "(not found)")
                )
    lines.append(f"  Next step: {report['next_step']}")
    lines.append(f"  {report['note']}")
    return lines
