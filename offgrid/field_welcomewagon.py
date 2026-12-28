"""Welcome Wagon: consent-based newcomer welcome visits and local checklist.

This is a local visit notebook, not a background check, emergency service,
publishing board, messaging tool or money program.  A newcomer needs explicit
consent; revoking consent hides the newcomer and visits and keeps the stored
history.  It refuses addresses, ZIP codes, coordinates and location hints.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

from .field_p5common import (
    fail,
    log_event,
    new_id,
    print_json,
    safety_block,
    safety_lines,
    save_state,
    stamp,
)
from .field_r13common import (
    clean,
    load_state as load_strict_state,
    parse_day,
    reject_location_text,
    rows,
    today_date,
)
from .field_sources import source_records

STATE_FILENAME = "welcomewagon.json"
SCHEMA_VERSION = 1
MAX_NEWCOMERS = 200
MAX_VISITS = 2000
MAX_NAME = 120
MAX_PREFERENCE = 200
MAX_NOTE = 500
VISIT_KINDS: Tuple[str, ...] = ("welcome", "followup", "checkin")
OUTCOMES: Tuple[str, ...] = ("connected", "declined", "needs-followup")

SOURCE_IDS: Tuple[str, ...] = (
    "ready-plan",
    "ftc-avoid-scam",
    "ready-kids",
)

LIMITS = (
    "Welcome Wagon is a local visit notebook and general checklist only. It "
    "does not run background checks, vet people, publish anything, send "
    "messages, take money or promise housing, medical, legal or financial help. "
    "It never stores addresses, ZIP codes, coordinates or location hints, and "
    "it cannot replace emergency services. For emergency info use "
    "offgrid emergency-card; for neighbor skills use offgrid neighbor-skills; "
    "for swaps use offgrid skill-swap. Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Newcomer names, general contact preferences, visit notes and consent "
    "records stay on this machine. No account, cloud service, telemetry, "
    "messaging, publishing or location sharing is used. A newcomer needs "
    "explicit consent and can withdraw it; hidden records are kept. Do not "
    "enter an address, ZIP code, coordinate or ID number."
)

SAFETY = safety_block(
    "welcome_visit_privacy_scam_and_personal_safety",
    why=(
        "Sharing a newcomer's name, contact details or location without consent "
        "can cause harm. Door-to-door visits can be used by scammers, and an "
        "unsolicited offer of repairs or money can be fraud. A welcome visitor "
        "can make promises they cannot keep or overstep a person's boundaries. "
        "Extreme weather, unsafe transport or a stranger in the home can put "
        "people at risk. OffGrid does not vet anyone or provide emergency help."
    ),
    recognize=(
        "A newcomer listed without consent; an address or phone number shared "
        "without permission; pressure for money, gift cards, bank details or a "
        "prize claim; a government or utility impersonator; an unsolicited repair "
        "or charity offer; a promise of housing, medical, legal or financial help; "
        "a visitor who will not leave or makes someone feel unsafe; ice, heat, "
        "flood water or no safe ride; a person who is confused, ill or in danger."
    ),
    safe_procedure=(
        "Ask for explicit consent before adding a newcomer and before sharing any "
        "detail. Record only a name, a general contact preference and a short "
        "note the person agreed to share; never record an address, ZIP code, "
        "coordinates, ID or bank details. Meet in a public place or with a known "
        "neighbor when you are not sure, tell someone where you are going, keep "
        "the visit short, and respect a no. Share only local information you "
        "have checked, and do not promise housing, medical, legal, financial or "
        "repair help. Do not sell, solicit or collect money. Watch for scam "
        "signs and report them to the FTC. Point families to Ready Kids "
        "preparedness tools and suggest the existing OffGrid tools for emergency "
        "cards and skills instead of copying them."
    ),
    stop_and_get_help=(
        "Call local emergency services now for a threat, violence, a break-in, a "
        "medical emergency, a fire or someone in immediate danger. Leave if you "
        "feel unsafe and do not argue or fight. Report scams and fraud to "
        "ReportFraud.ftc.gov. Stop a visit if the person withdraws consent or "
        "asks you to leave."
    ),
    source_ids=SOURCE_IDS,
)


class WelcomeWagonError(ValueError):
    """A plain-language welcome visit input problem."""


class WelcomeWagonRefused(WelcomeWagonError):
    """An owner action was refused to keep consent, privacy or caps honest."""


def _choice(value: Any, allowed: Tuple[str, ...], label: str) -> str:
    text = clean(value, 40).lower().replace("_", "-").replace(" ", "-")
    if text not in allowed:
        raise WelcomeWagonError(f"{label} must be one of: " + ", ".join(allowed))
    return text


class WelcomeWagon:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {"version": SCHEMA_VERSION, "newcomers": [], "visits": []}

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=WelcomeWagonError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "newcomers": rows(state, "newcomers"),
            "visits": rows(state, "visits"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=WelcomeWagonError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "welcome-wagon", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find_newcomer(self, state: Mapping[str, Any], newcomer_id: Any) -> Dict[str, Any]:
        ident = clean(newcomer_id, 60)
        for row in state["newcomers"]:
            if row.get("id") == ident:
                return row
        raise WelcomeWagonError("newcomer not found: " + (ident or "(missing)"))

    def _find_visit(self, state: Mapping[str, Any], visit_id: Any) -> Dict[str, Any]:
        ident = clean(visit_id, 60)
        for row in state["visits"]:
            if row.get("id") == ident:
                return row
        raise WelcomeWagonError("visit not found: " + (ident or "(missing)"))

    @staticmethod
    def _newcomer_view(row: Mapping[str, Any]) -> Dict[str, Any]:
        if row.get("consent"):
            item = dict(row)
            item["content_hidden"] = False
            return item
        return {
            "id": row.get("id"),
            "consent": False,
            "consent_at": row.get("consent_at", ""),
            "revoked_at": row.get("revoked_at", ""),
            "content_hidden": True,
        }

    def add_newcomer(
        self,
        name: Any,
        *,
        contact_preference: Any = "",
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        if consent is not True:
            raise WelcomeWagonRefused(
                "Adding a newcomer needs explicit consent. Add --consent and --consent-by."
            )
        clean_name = reject_location_text(name, "newcomer name", WelcomeWagonError)
        if not clean_name:
            raise WelcomeWagonError("newcomer name or label cannot be empty")
        clean_pref = reject_location_text(contact_preference, "contact preference", WelcomeWagonError)
        clean_note = reject_location_text(note, "note", WelcomeWagonError)
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise WelcomeWagonError("consent-by is required: name the person who gave consent")
        state = self._load()
        if len(state["newcomers"]) >= MAX_NEWCOMERS:
            raise WelcomeWagonRefused("newcomer list is full; no newcomers were deleted")
        row = {
            "id": new_id("newcomer", [item.get("id") for item in state["newcomers"]]),
            "name": clean_name,
            "contact_preference": clean_pref[:MAX_PREFERENCE],
            "note": clean_note,
            "consent": True,
            "consent_by": by,
            "consent_at": self._now(),
            "revoked_at": "",
            "created_at": self._now(),
        }
        state["newcomers"].append(row)
        self._save(state)
        self._log("decision", "Welcome Wagon newcomer consent recorded", clean_name, newcomer_id=row["id"])
        return {
            "ok": True,
            "newcomer": row,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def list_newcomers(self, *, include_revoked: bool = False) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for row in self._load()["newcomers"]:
            if row.get("consent") or include_revoked:
                out.append(self._newcomer_view(row))
        return out

    def revoke_newcomer(self, newcomer_id: Any) -> Dict[str, Any]:
        state = self._load()
        row = self._find_newcomer(state, newcomer_id)
        if not row.get("consent"):
            raise WelcomeWagonRefused("that newcomer consent is already revoked")
        row["consent"] = False
        row["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Welcome Wagon newcomer consent revoked", "", newcomer_id=row["id"])
        hidden = sum(1 for visit in state["visits"] if visit.get("newcomer_id") == row["id"])
        return {
            "ok": True,
            "newcomer": self._newcomer_view(row),
            "hidden_visits": hidden,
            "message": "Consent revoked. That newcomer and their visits are hidden and not deleted.",
        }

    def reconsent_newcomer(self, newcomer_id: Any, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        if consent is not True:
            raise WelcomeWagonRefused("Renewing newcomer consent needs --consent and --consent-by.")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise WelcomeWagonError("consent-by is required")
        state = self._load()
        row = self._find_newcomer(state, newcomer_id)
        row["consent"] = True
        row["consent_by"] = by
        row["consent_at"] = self._now()
        row["revoked_at"] = ""
        self._save(state)
        self._log("decision", "Welcome Wagon newcomer consent renewed", "", newcomer_id=row["id"])
        return {"ok": True, "newcomer": dict(row)}

    def add_visit(
        self,
        newcomer_id: Any,
        *,
        kind: Any = "welcome",
        on: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        visit_kind = _choice(kind, VISIT_KINDS, "kind")
        state = self._load()
        newcomer = self._find_newcomer(state, newcomer_id)
        if not newcomer.get("consent"):
            raise WelcomeWagonRefused("that newcomer consent is revoked; the visit cannot be added")
        if len(state["visits"]) >= MAX_VISITS:
            raise WelcomeWagonRefused("visit list is full; no visits were deleted")
        day = parse_day(on, "on", WelcomeWagonError, default=today_date(self.clock))
        clean_note = reject_location_text(note, "note", WelcomeWagonError)
        row = {
            "id": new_id("visit", [item.get("id") for item in state["visits"]]),
            "newcomer_id": newcomer["id"],
            "kind": visit_kind,
            "on": day.isoformat(),
            "status": "planned",
            "outcome": "",
            "note": clean_note,
            "completion_note": "",
            "completed_at": "",
            "created_at": self._now(),
        }
        state["visits"].append(row)
        self._save(state)
        self._log("action", "Welcome visit planned", f"{visit_kind} on {day.isoformat()}", newcomer_id=newcomer["id"], visit_id=row["id"])
        return {"ok": True, "visit": row, "limits": LIMITS, "safety": self.safety()}

    def list_visits(self, *, newcomer_id: Any = "", include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        active_ids = {row.get("id") for row in state["newcomers"] if row.get("consent")}
        wanted = clean(newcomer_id, 60)
        out: List[Dict[str, Any]] = []
        for row in state["visits"]:
            if wanted and row.get("newcomer_id") != wanted:
                continue
            if row.get("newcomer_id") in active_ids:
                item = dict(row)
                item["content_hidden"] = False
                out.append(item)
            elif include_hidden:
                out.append({"id": row.get("id"), "newcomer_id": row.get("newcomer_id"), "content_hidden": True})
        out.sort(key=lambda row: (str(row.get("on") or ""), str(row.get("id") or "")))
        return out

    def complete_visit(self, visit_id: Any, *, outcome: Any, note: Any = "") -> Dict[str, Any]:
        visit_outcome = _choice(outcome, OUTCOMES, "outcome")
        state = self._load()
        visit = self._find_visit(state, visit_id)
        newcomer = self._find_newcomer(state, visit.get("newcomer_id"))
        if not newcomer.get("consent"):
            raise WelcomeWagonRefused("that newcomer consent is revoked; the visit cannot be changed")
        if visit.get("status") != "planned":
            raise WelcomeWagonRefused("that visit is already marked done")
        visit["status"] = "done"
        visit["outcome"] = visit_outcome
        visit["completion_note"] = reject_location_text(note, "note", WelcomeWagonError)
        visit["completed_at"] = self._now()
        self._save(state)
        self._log("decision", "Welcome visit done", visit_outcome, newcomer_id=newcomer["id"], visit_id=visit["id"])
        message = {
            "connected": "Visit marked connected. The record is kept.",
            "declined": "Visit marked declined. Respect the no and do not keep asking. The record is kept.",
            "needs-followup": "Visit marked needs follow-up. Follow up only if the newcomer agreed.",
        }[visit_outcome]
        return {"ok": True, "visit": visit, "message": message}

    def checklist(self) -> Dict[str, Any]:
        steps = [
            "Ask what help is welcome and what is not. Respect a no the first time.",
            "Record only a name, a general contact preference and a short note the newcomer agreed to share. Never write an address, ZIP code, coordinates or ID number.",
            "Meet in a public place or with a known neighbor if you are not sure. Tell someone where you are going and keep the visit short.",
            "Share only local information you have checked, such as water, food, health, transport, library or community board contacts. Do not promise housing, medical, legal, financial or repair help.",
            "Do not sell, solicit or collect money. Watch for scam signs: pressure, prizes, payment requests and impersonation. Report scams to the FTC.",
            "Point families to Ready Kids preparedness tools. Suggest offgrid emergency-card for emergency info and offgrid neighbor-skills or skill-swap for skills.",
            "Mark the visit connected, declined or needs-followup. Follow up only if the newcomer agreed.",
        ]
        return {
            "ok": True,
            "steps": steps,
            "no_money": True,
            "no_publishing": True,
            "no_messaging": True,
            "no_location_storage": True,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def status(self) -> Dict[str, Any]:
        state = self._load()
        active = [row for row in state["newcomers"] if row.get("consent")]
        active_ids = {row.get("id") for row in active}
        visible_visits = [row for row in state["visits"] if row.get("newcomer_id") in active_ids]
        planned = [row for row in visible_visits if row.get("status") == "planned"]
        followups = [row for row in visible_visits if row.get("outcome") == "needs-followup"]
        return {
            "ok": True,
            "newcomer_count": len(active),
            "revoked_newcomer_count": len(state["newcomers"]) - len(active),
            "visit_count": len(visible_visits),
            "planned_visit_count": len(planned),
            "done_visit_count": sum(1 for row in visible_visits if row.get("status") == "done"),
            "needs_followup_count": len(followups),
            "hidden_visit_count": len(state["visits"]) - len(visible_visits),
            "newcomers": [self._newcomer_view(row) for row in state["newcomers"]],
            "no_money": True,
            "no_publishing": True,
            "no_messaging": True,
            "no_location_storage": True,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Welcome Wagon (local consent-based visit notebook; no money, messages or publishing)",
            f"Newcomers with consent: {data.get('newcomer_count', 0)}  Revoked: {data.get('revoked_newcomer_count', 0)}  "
            f"Visits: {data.get('visit_count', 0)}  Planned: {data.get('planned_visit_count', 0)}",
        ]
        for row in data.get("newcomers") or []:
            if row.get("consent"):
                lines.append(f"- {row.get('id')}  {row.get('name')}")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)

    def format_checklist(self, data: Mapping[str, Any]) -> str:
        lines = ["Welcome Wagon checklist (no money, messages or publishing)"]
        for index, step in enumerate(data.get("steps") or [], start=1):
            lines.append(f"{index}. {step}")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "newcomer-add",
            "newcomer-list",
            "newcomer-revoke",
            "newcomer-reconsent",
            "visit-add",
            "visit-list",
            "visit-done",
            "welcome",
            "status",
            "safety",
            "sources",
        ],
        help="newcomer-add, newcomer-list, newcomer-revoke, newcomer-reconsent, visit-add, visit-list, visit-done, welcome, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="newcomer name/id or visit id")
    parser.add_argument("--newcomer", default="", help="newcomer id")
    parser.add_argument("--visit", default="", help="visit id")
    parser.add_argument("--name", default="", help="newcomer-add: name or label")
    parser.add_argument("--contact-preference", dest="contact_preference", default="", help="newcomer-add: general contact preference, no address")
    parser.add_argument("--kind", default="welcome", help="visit-add: " + ", ".join(VISIT_KINDS))
    parser.add_argument("--on", default="", help="visit-add: date YYYY-MM-DD (default today UTC)")
    parser.add_argument("--outcome", default="", help="visit-done: " + ", ".join(OUTCOMES))
    parser.add_argument("--note", default="", help="short note without addresses or coordinates")
    parser.add_argument("--consent", action="store_true", help="explicit consent for a newcomer")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--all", dest="include_all", action="store_true", help="list: include hidden records")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    wagon = WelcomeWagon(workspace)
    try:
        if action == "newcomer-add":
            result = wagon.add_newcomer(
                str(getattr(args, "name", "") or "").strip() or value,
                contact_preference=getattr(args, "contact_preference", ""),
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["newcomer"]
                print(f"Added newcomer {row['id']}  {row['name']}  consent by {row['consent_by']}")
            return 0
        if action == "newcomer-list":
            list_rows = wagon.list_newcomers(include_revoked=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "newcomers": list_rows})
            elif not list_rows:
                print("No newcomers with active consent are saved.")
            else:
                for row in list_rows:
                    if row.get("consent"):
                        print(f"{row['id']}  {row['name']}  contact={row.get('contact_preference') or 'not set'}")
                    else:
                        print(f"{row['id']}  hidden (consent revoked)")
            return 0
        if action == "newcomer-revoke":
            ident = str(getattr(args, "newcomer", "") or "").strip() or value
            result = wagon.revoke_newcomer(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "newcomer-reconsent":
            ident = str(getattr(args, "newcomer", "") or "").strip() or value
            result = wagon.reconsent_newcomer(
                ident,
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for newcomer " + str(result["newcomer"]["id"]))
            return 0
        if action == "visit-add":
            ident = str(getattr(args, "newcomer", "") or "").strip() or value
            result = wagon.add_visit(
                ident,
                kind=getattr(args, "kind", "welcome"),
                on=getattr(args, "on", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["visit"]
                print(f"Planned visit {row['id']}  {row['kind']}  on {row['on']}  status={row['status']}")
            return 0
        if action == "visit-list":
            ident = str(getattr(args, "newcomer", "") or "").strip()
            list_rows = wagon.list_visits(newcomer_id=ident, include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "visits": list_rows})
            elif not list_rows:
                print("No welcome visits are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (newcomer consent revoked)")
                    else:
                        print(
                            f"{row['id']}  {row['on']}  {row['kind']}  status={row['status']}  "
                            f"outcome={row.get('outcome') or 'pending'}"
                        )
            return 0
        if action == "visit-done":
            ident = str(getattr(args, "visit", "") or "").strip() or value
            result = wagon.complete_visit(
                ident,
                outcome=getattr(args, "outcome", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "welcome":
            data = wagon.checklist()
            if as_json:
                print_json(data)
            else:
                print(wagon.format_checklist(data))
            return 0
        if action == "status":
            data = wagon.status()
            if as_json:
                print_json(data)
            else:
                print(wagon.format_status(data))
            return 0
        if action == "safety":
            block = wagon.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = wagon.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Welcome Wagon could not finish", "unknown action", as_json)
        return 2
    except WelcomeWagonError as exc:
        fail("Welcome Wagon could not finish", str(exc), as_json, refused=isinstance(exc, WelcomeWagonRefused))
        return 1 if isinstance(exc, WelcomeWagonRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Welcome Wagon could not finish", str(exc), as_json)
        return 2


__all__ = [
    "LIMITS",
    "OUTCOMES",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "VISIT_KINDS",
    "WelcomeWagon",
    "WelcomeWagonError",
    "WelcomeWagonRefused",
    "add_arguments",
    "handle_cli",
]
