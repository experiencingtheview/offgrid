"""Certification Path: local skill milestones verified by a local person.

A path is an ordered list of milestones.  A learner is enrolled with explicit
consent, and a different local verifier records evidence when a milestone is
shown.  OffGrid has no central authority, does not issue a license or a
recognized certificate, and cannot check whether a verifier is qualified.  A
local verification is a record of one person's sign-off, nothing more.

Consent and history
-------------------
* A learner appears only with explicit consent and the name of the person who
  gave it.  Consent can be revoked; the learner and their verifications are
  hidden, not deleted, and return if consent is renewed.
* Milestones are verified in order.  A revoked verification stays in the local
  record with a revoked marker.  Revoking a verification hides that milestone
  and later progress until it is verified again.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .field_p5common import (
    clean,
    fail,
    load_state,
    log_event,
    new_id,
    print_json,
    safety_block,
    safety_lines,
    save_state,
    stamp,
)
from .field_sources import source_records

STATE_FILENAME = "certpath.json"
SCHEMA_VERSION = 1
MAX_PATHS = 100
MAX_MILESTONES = 500
MAX_ENROLLMENTS = 500
MAX_VERIFICATIONS = 2000
MAX_NAME = 120
MAX_TITLE = 150
MAX_TEXT = 800

SOURCE_IDS: Tuple[str, ...] = (
    "ready-plan",
    "osha-1910-133",
    "osha-1910-212",
    "osha-1910-106",
    "osha-fall-protection-1910-28",
)

LIMITS = (
    "OffGrid is not a central authority, school, licensing board or certifying "
    "body. A local verification records one named person's sign-off and cannot "
    "prove who they are or whether they are qualified. It is not a license, a "
    "recognized certificate or a safety sign-off. Milestones are verified in "
    "order. Learner consent is explicit and revocable; revoked records are "
    "hidden, not deleted. Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Paths, learner names, verifier names, evidence notes and verification "
    "history stay on this machine. No account, registry, cloud service or "
    "telemetry is used."
)

SAFETY = safety_block(
    "local_skill_verification",
    why=(
        "A checked milestone can make someone feel ready for hazardous work. "
        "Fire, electricity, gas, height, machinery, vehicles, water rescue and "
        "medical care can kill or injure people when a person is not trained. A "
        "local signature is not a license and does not make a task safe."
    ),
    recognize=(
        "A path that claims to be an official license or certificate; a verifier "
        "who has not seen the learner do the skill; evidence that is only a "
        "promise; a learner asked to sign off on themselves; missing protective "
        "gear or a missing stop line; pressure to skip a milestone; work that "
        "needs a licensed trade or emergency responder."
    ),
    safe_procedure=(
        "Write plain, observable criteria for each milestone. Practice low-risk "
        "steps first with the right protective gear and a qualified mentor "
        "nearby. Have a different local verifier watch the skill and record what "
        "they saw. Verify milestones in order. Stop and correct gaps before "
        "moving on. For fire, electrical, gas, roof, tree, water rescue, vehicle "
        "or medical work, use a qualified instructor and follow local rules. "
        "Call this a local record, not a certificate."
    ),
    stop_and_get_help=(
        "Stop for fire, smoke, fumes, a shock, deep cut, burn, eye injury, fall, "
        "chest pain or trouble breathing. Call local emergency services and "
        "follow dispatcher instructions. Do not do hazardous work without proper "
        "training and supervision."
    ),
    source_ids=SOURCE_IDS,
)


class CertPathError(ValueError):
    """A plain-language certification path input problem."""


class CertPathRefused(CertPathError):
    """An owner action was refused to keep consent, order or limits honest."""


class CertificationPath:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "paths": [],
            "milestones": [],
            "enrollments": [],
            "verifications": [],
        }

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return self._default()
        out = self._default()
        for key in ("paths", "milestones", "enrollments", "verifications"):
            raw = state.get(key)
            if isinstance(raw, list):
                out[key] = [dict(row) for row in raw if isinstance(row, dict)]
        return out

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=CertPathError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "certification-path", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find_path(self, state: Mapping[str, Any], path_id: Any) -> Dict[str, Any]:
        ident = clean(path_id, 60)
        for row in state["paths"]:
            if row.get("id") == ident:
                return row
        raise CertPathError("path not found: " + (ident or "(missing)"))

    def _find_milestone(self, state: Mapping[str, Any], path: Mapping[str, Any], milestone_id: Any) -> Dict[str, Any]:
        ident = clean(milestone_id, 60)
        for row in state["milestones"]:
            if row.get("id") == ident and row.get("path_id") == path["id"]:
                return row
        raise CertPathError("milestone not found on that path: " + (ident or "(missing)"))

    def _find_enrollment(self, state: Mapping[str, Any], path_id: str, learner: Any) -> Dict[str, Any]:
        name = clean(learner, MAX_NAME)
        for row in state["enrollments"]:
            if row.get("path_id") == path_id and str(row.get("learner", "")).casefold() == name.casefold():
                return row
        raise CertPathError("learner is not enrolled on that path: " + (name or "(missing)"))

    def _ordered_milestones(self, state: Mapping[str, Any], path_id: str) -> List[Dict[str, Any]]:
        rows = [row for row in state["milestones"] if row.get("path_id") == path_id]
        rows.sort(key=lambda row: (int(row.get("order") or 0), str(row.get("id") or "")))
        return rows

    def add_path(self, name: Any, *, description: Any = "") -> Dict[str, Any]:
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise CertPathError("path name cannot be empty")
        state = self._load()
        if len(state["paths"]) >= MAX_PATHS:
            raise CertPathRefused("path list is full; no paths were deleted")
        if any(str(row.get("name", "")).casefold() == clean_name.casefold() for row in state["paths"]):
            raise CertPathError("a path with that name already exists")
        row = {
            "id": new_id("path", [item.get("id") for item in state["paths"]]),
            "name": clean_name,
            "description": clean(description, MAX_TEXT),
            "created_at": self._now(),
        }
        state["paths"].append(row)
        self._save(state)
        self._log("decision", "Local certification path created", clean_name, path_id=row["id"])
        return {"ok": True, "path": row, "limits": LIMITS, "privacy_note": PRIVACY_NOTE}

    def add_milestone(self, path_id: Any, title: Any, *, criteria: Any = "") -> Dict[str, Any]:
        state = self._load()
        path = self._find_path(state, path_id)
        clean_title = clean(title, MAX_TITLE)
        if not clean_title:
            raise CertPathError("milestone title cannot be empty")
        clean_criteria = clean(criteria, MAX_TEXT)
        if not clean_criteria:
            raise CertPathError("milestone criteria cannot be empty; say what the learner must show")
        if len(state["milestones"]) >= MAX_MILESTONES:
            raise CertPathRefused("milestone list is full; no milestones were deleted")
        order = len(self._ordered_milestones(state, path["id"])) + 1
        row = {
            "id": new_id("milestone", [item.get("id") for item in state["milestones"]]),
            "path_id": path["id"],
            "title": clean_title,
            "criteria": clean_criteria,
            "order": order,
            "created_at": self._now(),
        }
        state["milestones"].append(row)
        self._save(state)
        self._log("action", "Certification milestone added", clean_title, milestone_id=row["id"])
        return {"ok": True, "milestone": row}

    def enroll(
        self,
        path_id: Any,
        learner: Any,
        *,
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        if consent is not True:
            raise CertPathRefused(
                "Enrolling a learner needs explicit consent. Add --consent and --consent-by."
            )
        clean_learner = clean(learner, MAX_NAME)
        if not clean_learner:
            raise CertPathError("learner name or label cannot be empty")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise CertPathError("consent-by is required: name the person who gave consent")
        state = self._load()
        path = self._find_path(state, path_id)
        for row in state["enrollments"]:
            if row.get("path_id") == path["id"] and str(row.get("learner", "")).casefold() == clean_learner.casefold():
                if row.get("consent"):
                    raise CertPathRefused("that learner is already enrolled on this path")
                raise CertPathRefused("that learner enrollment is revoked; use learner-reconsent")
        if len(state["enrollments"]) >= MAX_ENROLLMENTS:
            raise CertPathRefused("enrollment list is full; no enrollments were deleted")
        row = {
            "id": new_id("enroll", [item.get("id") for item in state["enrollments"]]),
            "path_id": path["id"],
            "learner": clean_learner,
            "consent": True,
            "consent_by": by,
            "consent_at": self._now(),
            "revoked_at": "",
            "created_at": self._now(),
        }
        state["enrollments"].append(row)
        self._save(state)
        self._log("decision", "Learner consent recorded for local path", clean_learner, path_id=path["id"])
        return {"ok": True, "enrollment": row, "limits": LIMITS}

    def revoke_learner(self, path_id: Any, learner: Any) -> Dict[str, Any]:
        state = self._load()
        path = self._find_path(state, path_id)
        row = self._find_enrollment(state, path["id"], learner)
        if not row.get("consent"):
            raise CertPathRefused("that learner consent is already revoked")
        row["consent"] = False
        row["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Learner consent revoked", "", path_id=path["id"], enrollment_id=row["id"])
        hidden = sum(
            1
            for item in state["verifications"]
            if item.get("enrollment_id") == row["id"] and item.get("status") == "verified"
        )
        return {
            "ok": True,
            "enrollment": {
                "id": row.get("id"),
                "path_id": row.get("path_id"),
                "consent": False,
                "revoked_at": row.get("revoked_at"),
                "content_hidden": True,
            },
            "hidden_verifications": hidden,
            "message": "Learner consent revoked. The learner and their verifications are hidden and not deleted.",
        }

    def reconsent_learner(
        self, path_id: Any, learner: Any, *, consent: bool = False, consent_by: Any = ""
    ) -> Dict[str, Any]:
        if consent is not True:
            raise CertPathRefused("Renewing consent needs --consent and --consent-by.")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise CertPathError("consent-by is required")
        state = self._load()
        path = self._find_path(state, path_id)
        row = self._find_enrollment(state, path["id"], learner)
        row["consent"] = True
        row["consent_by"] = by
        row["consent_at"] = self._now()
        row["revoked_at"] = ""
        self._save(state)
        self._log("decision", "Learner consent renewed", "", path_id=path["id"], enrollment_id=row["id"])
        return {"ok": True, "enrollment": row}

    def _active_verification(
        self,
        state: Mapping[str, Any],
        path_id: str,
        enrollment_id: str,
        milestone_id: str,
    ) -> Optional[Dict[str, Any]]:
        for row in state["verifications"]:
            if (
                row.get("path_id") == path_id
                and row.get("enrollment_id") == enrollment_id
                and row.get("milestone_id") == milestone_id
                and row.get("status") == "verified"
            ):
                return row
        return None

    def verify(
        self,
        path_id: Any,
        learner: Any,
        milestone_id: Any,
        *,
        verifier: Any,
        evidence: Any,
        confirm: bool = False,
    ) -> Dict[str, Any]:
        if confirm is not True:
            raise CertPathRefused(
                "A local verification needs --confirm: it records that the verifier watched the milestone."
            )
        state = self._load()
        path = self._find_path(state, path_id)
        enrollment = self._find_enrollment(state, path["id"], learner)
        if not enrollment.get("consent"):
            raise CertPathRefused("that learner consent is revoked; renew consent before verifying")
        milestone = self._find_milestone(state, path, milestone_id)
        clean_verifier = clean(verifier, MAX_NAME)
        if not clean_verifier:
            raise CertPathError("verifier is required: name the person who checked the milestone")
        if clean_verifier.casefold() == str(enrollment.get("learner", "")).casefold():
            raise CertPathRefused("a local verifier must be a different person from the learner")
        clean_evidence = clean(evidence, MAX_TEXT)
        if not clean_evidence:
            raise CertPathError("evidence is required: say what the verifier saw")
        existing = self._active_verification(state, path["id"], enrollment["id"], milestone["id"])
        if existing is not None:
            raise CertPathRefused("that milestone is already verified for this learner")
        ordered = self._ordered_milestones(state, path["id"])
        for row in ordered:
            if int(row.get("order") or 0) >= int(milestone.get("order") or 0):
                break
            if self._active_verification(state, path["id"], enrollment["id"], row["id"]) is None:
                raise CertPathRefused(
                    "verify milestones in order; complete '" + str(row.get("title")) + "' first"
                )
        if len(state["verifications"]) >= MAX_VERIFICATIONS:
            raise CertPathRefused("verification record is full; no verifications were deleted")
        record = {
            "id": new_id("verify", [item.get("id") for item in state["verifications"]]),
            "path_id": path["id"],
            "enrollment_id": enrollment["id"],
            "milestone_id": milestone["id"],
            "milestone_title": milestone["title"],
            "learner": enrollment["learner"],
            "verifier": clean_verifier,
            "evidence": clean_evidence,
            "status": "verified",
            "verified_at": self._now(),
            "revoked_at": "",
            "revoke_note": "",
        }
        state["verifications"].append(record)
        self._save(state)
        self._log(
            "observation",
            "Milestone locally verified",
            f"{enrollment['learner']}: {milestone['title']}",
            verification_id=record["id"],
        )
        return {
            "ok": True,
            "verification": record,
            "note": "Local verification recorded. This is not a certificate or a license.",
            "limits": LIMITS,
        }

    def revoke_verification(self, verification_id: Any, *, note: Any = "") -> Dict[str, Any]:
        ident = clean(verification_id, 60)
        state = self._load()
        for row in state["verifications"]:
            if row.get("id") != ident:
                continue
            if row.get("status") != "verified":
                raise CertPathRefused("that verification is already revoked")
            milestone = None
            for item in state["milestones"]:
                if item.get("id") == row.get("milestone_id"):
                    milestone = item
                    break
            milestone_order = int(milestone.get("order") or 0) if milestone else 0
            now = self._now()
            row["status"] = "revoked"
            row["revoked_at"] = now
            row["revoke_note"] = clean(note, MAX_TEXT)
            dependent: List[str] = []
            for other in state["verifications"]:
                if other is row or other.get("status") != "verified":
                    continue
                if (
                    other.get("path_id") != row.get("path_id")
                    or other.get("enrollment_id") != row.get("enrollment_id")
                ):
                    continue
                other_milestone = None
                for item in state["milestones"]:
                    if item.get("id") == other.get("milestone_id"):
                        other_milestone = item
                        break
                if other_milestone is None:
                    continue
                if int(other_milestone.get("order") or 0) > milestone_order:
                    other["status"] = "revoked"
                    other["revoked_at"] = now
                    other["revoke_note"] = "Earlier milestone verification revoked"
                    dependent.append(str(other.get("id") or ""))
            self._save(state)
            self._log("decision", "Local verification revoked", ident, verification_id=ident)
            return {
                "ok": True,
                "verification": row,
                "dependent_revoked": dependent,
                "message": (
                    "Verification revoked. The record is kept with a revoked marker. "
                    "Later milestones for this learner must be verified again in order."
                ),
            }
        raise CertPathError("verification not found: " + (ident or "(missing)"))

    def show(self, path_id: Any, *, learner: Any = "") -> Dict[str, Any]:
        state = self._load()
        path = self._find_path(state, path_id)
        milestones = self._ordered_milestones(state, path["id"])
        active_enrollments = [
            row for row in state["enrollments"] if row.get("path_id") == path["id"] and row.get("consent")
        ]
        wanted = clean(learner, MAX_NAME)
        if wanted:
            active_enrollments = [
                row for row in active_enrollments if str(row.get("learner", "")).casefold() == wanted.casefold()
            ]
            if not active_enrollments:
                raise CertPathRefused("no active consent for that learner on this path")
        learners: List[Dict[str, Any]] = []
        for enrollment in active_enrollments:
            rows: List[Dict[str, Any]] = []
            for milestone in milestones:
                verification = self._active_verification(state, path["id"], enrollment["id"], milestone["id"])
                rows.append(
                    {
                        **milestone,
                        "verified": verification is not None,
                        "verification": dict(verification) if verification else None,
                    }
                )
            learners.append(
                {
                    "enrollment_id": enrollment["id"],
                    "learner": enrollment["learner"],
                    "consent": True,
                    "completed": sum(1 for row in rows if row["verified"]),
                    "total": len(rows),
                    "milestones": rows,
                }
            )
        return {
            "ok": True,
            "path": dict(path),
            "milestone_count": len(milestones),
            "learners": learners,
            "authority": "none",
            "credential": "local record only",
            "not_a_certificate": True,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def status(self) -> Dict[str, Any]:
        state = self._load()
        active_enrollments = [row for row in state["enrollments"] if row.get("consent")]
        active_ids = {row.get("id") for row in active_enrollments}
        active_verifications = [
            row
            for row in state["verifications"]
            if row.get("status") == "verified" and row.get("enrollment_id") in active_ids
        ]
        return {
            "ok": True,
            "path_count": len(state["paths"]),
            "milestone_count": len(state["milestones"]),
            "active_learner_count": len(active_enrollments),
            "revoked_learner_count": len(state["enrollments"]) - len(active_enrollments),
            "active_verification_count": len(active_verifications),
            "revoked_verification_count": len(state["verifications"]) - len(active_verifications),
            "paths": [dict(row) for row in state["paths"]],
            "authority": "none",
            "credential": "local record only",
            "not_a_certificate": True,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Certification Path (local verification only, no central authority)",
            f"Paths: {data.get('path_count', 0)}  Milestones: {data.get('milestone_count', 0)}  "
            f"Active learners: {data.get('active_learner_count', 0)}  "
            f"Active verifications: {data.get('active_verification_count', 0)}",
        ]
        for row in data.get("paths") or []:
            lines.append(f"- {row['id']}  {row['name']}")
        lines.append("This is a local record, not a certificate, license or safety sign-off.")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "path-add",
            "milestone-add",
            "enroll",
            "learner-revoke",
            "learner-reconsent",
            "verify",
            "verify-revoke",
            "show",
            "status",
            "safety",
            "sources",
        ],
        help="path-add, milestone-add, enroll, learner-revoke, learner-reconsent, verify, verify-revoke, show, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="path name or id")
    parser.add_argument("--path", default="", help="path id")
    parser.add_argument("--name", default="", help="path-add: path name")
    parser.add_argument("--description", default="", help="path-add: short description")
    parser.add_argument("--milestone", default="", help="milestone id")
    parser.add_argument("--title", default="", help="milestone-add: milestone title")
    parser.add_argument("--criteria", default="", help="milestone-add: what the learner must show")
    parser.add_argument("--learner", default="", help="learner name or label")
    parser.add_argument("--verifier", default="", help="verify: local verifier name")
    parser.add_argument("--evidence", default="", help="verify: what the verifier saw")
    parser.add_argument("--consent", action="store_true", help="enroll or reconsent: learner consent")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--confirm", action="store_true", help="verify: confirm the verifier watched the milestone")
    parser.add_argument("--verification", default="", help="verify-revoke: verification id")
    parser.add_argument("--note", default="", help="verify-revoke: short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    paths = CertificationPath(workspace)
    try:
        if action == "path-add":
            result = paths.add_path(
                str(getattr(args, "name", "") or "").strip() or value,
                description=getattr(args, "description", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["path"]
                print(f"Added local path {row['id']}  {row['name']}")
                print("This is a local record, not a certificate.")
            return 0
        if action == "milestone-add":
            ident = str(getattr(args, "path", "") or "").strip() or value
            result = paths.add_milestone(
                ident,
                getattr(args, "title", ""),
                criteria=getattr(args, "criteria", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["milestone"]
                print(f"Added milestone {row['id']}  #{row['order']}  {row['title']}")
            return 0
        if action == "enroll":
            ident = str(getattr(args, "path", "") or "").strip() or value
            result = paths.enroll(
                ident,
                getattr(args, "learner", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["enrollment"]
                print(f"Enrolled {row['learner']} on {row['path_id']} with consent by {row['consent_by']}")
            return 0
        if action == "learner-revoke":
            ident = str(getattr(args, "path", "") or "").strip() or value
            result = paths.revoke_learner(ident, getattr(args, "learner", ""))
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "learner-reconsent":
            ident = str(getattr(args, "path", "") or "").strip() or value
            result = paths.reconsent_learner(
                ident,
                getattr(args, "learner", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for " + str(result["enrollment"]["learner"]))
            return 0
        if action == "verify":
            ident = str(getattr(args, "path", "") or "").strip() or value
            result = paths.verify(
                ident,
                getattr(args, "learner", ""),
                getattr(args, "milestone", ""),
                verifier=getattr(args, "verifier", ""),
                evidence=getattr(args, "evidence", ""),
                confirm=bool(getattr(args, "confirm", False)),
            )
            if as_json:
                print_json(result)
            else:
                row = result["verification"]
                print(f"Verified {row['milestone_title']} for {row['learner']} by {row['verifier']}.")
                print(result["note"])
            return 0
        if action == "verify-revoke":
            ident = str(getattr(args, "verification", "") or "").strip() or value
            result = paths.revoke_verification(ident, note=getattr(args, "note", ""))
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "show":
            ident = str(getattr(args, "path", "") or "").strip() or value
            data = paths.show(ident, learner=getattr(args, "learner", ""))
            if as_json:
                print_json(data)
            else:
                path = data["path"]
                print(f"{path['name']}  [{path['id']}]  (local record only; no central authority)")
                for learner in data.get("learners") or []:
                    print(f"Learner {learner['learner']}: {learner['completed']}/{learner['total']}")
                    for row in learner.get("milestones") or []:
                        mark = "verified" if row.get("verified") else "not verified"
                        print(f"  {row['order']}. {row['title']}  [{mark}]  criteria: {row['criteria']}")
                        if row.get("verification"):
                            v = row["verification"]
                            print(f"     by {v['verifier']}: {v['evidence']}")
                if not data.get("learners"):
                    print("No active learners on this path.")
                print("Not a certificate, license or safety sign-off.")
            return 0
        if action == "status":
            data = paths.status()
            if as_json:
                print_json(data)
            else:
                print(paths.format_status(data))
            return 0
        if action == "safety":
            block = paths.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = paths.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Certification Path could not finish", "unknown action", as_json)
        return 2
    except CertPathError as exc:
        fail("Certification Path could not finish", str(exc), as_json, refused=isinstance(exc, CertPathRefused))
        return 1 if isinstance(exc, CertPathRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Certification Path could not finish", str(exc), as_json)
        return 2


__all__ = [
    "CertificationPath",
    "CertPathError",
    "CertPathRefused",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "add_arguments",
    "handle_cli",
]
