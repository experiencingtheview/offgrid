"""Power Tool Battery Commons: shared battery records, loans and stop lines.

This is a local lending notebook for power tool batteries.  It records the
battery condition, who borrowed a battery and when it came back.  It does not
charge, test, discharge or control a battery, charger or tool.  Names need
explicit consent; revoking consent hides the records and keeps them stored.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .field_p5common import (
    fail,
    finite_number,
    log_event,
    new_id,
    print_json,
    safety_block,
    safety_lines,
    save_state,
    stamp,
)
from .field_r8common import (
    clean,
    default_consent,
    ensure_consent,
    load_consent,
    load_state as load_strict_state,
    parse_day,
    reject_contact_text,
    renew_consent,
    require_consent,
    rows,
)
from .field_sources import source_records

STATE_FILENAME = "batterycommons.json"
SCHEMA_VERSION = 1
MAX_BATTERIES = 200
MAX_LOANS = 2000
MAX_NAME = 120
MAX_NOTE = 400
CHEMISTRIES: Tuple[str, ...] = ("li-ion", "ni-cd", "ni-mh", "lead-acid", "other")
CONDITIONS: Tuple[str, ...] = ("good", "watch", "damaged")

SOURCE_IDS: Tuple[str, ...] = (
    "cpsc-lithium-battery",
    "cpsc-smoke-alarms",
    "usfa-smoke-alarms",
)

LIMITS = (
    "Power Tool Battery Commons is a local lending notebook only. It does not "
    "charge, test, balance, discharge, repair or control any battery, charger "
    "or tool, and it does not replace a smoke alarm or a fire alarm. A "
    "\"good\" or \"watch\" label is only the owner's note, not a safety "
    "certificate. Never use, charge or loan a damaged, swollen, hot, wet or "
    "modified battery. A battery record is hidden when consent is revoked and "
    "is not deleted. Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Battery details, borrower names, due dates and loan notes stay on this "
    "machine. Use only a name or label that the borrower agreed to share. Do "
    "not enter a phone number, email address, street address or web link. No "
    "account, cloud service or telemetry is used. Revoking consent hides the "
    "records and keeps the stored history."
)

SAFETY = safety_block(
    "battery_charging_fire_and_injury",
    why=(
        "Lithium-ion and other rechargeable batteries can overheat, catch "
        "fire or explode when they are damaged, swollen, wet, modified, "
        "charged with the wrong charger or shorted by metal objects. A battery "
        "fire can spread fast and release smoke and toxic gas. A damaged "
        "battery can ignite even when it is not charging. No app can inspect a "
        "battery or stop a fire."
    ),
    recognize=(
        "A swollen, bulging, cracked, dented, punctured, wet or overheated "
        "pack; hissing, popping, smoke, sparks or a sweet chemical smell; a "
        "pack that is hot after charging or use; a damaged cord, plug or "
        "charger; a non-approved, modified or repurposed pack or loose cells; "
        "charging while sleeping or while nobody is present; metal objects or "
        "water near a battery; a battery that keeps charging after it should "
        "be full."
    ),
    safe_procedure=(
        "Use only the supplied charger and an approved replacement battery "
        "pack. Follow the tool and charger instructions. Stay present while "
        "charging, do not charge while sleeping, and unplug the charger when "
        "the pack is full. Keep batteries away from metal objects, water, "
        "heat and direct sun. Inspect a pack before charging, using or "
        "loaning it. Do not open, modify, crush or repair a battery pack. Stop "
        "using a damaged, swollen or overheating pack; keep it away from "
        "combustibles and follow local hazardous waste or battery recycler "
        "rules. Do not throw a lithium battery in the trash or general "
        "recycling. Keep working smoke alarms on every level of the home and "
        "test them as directed."
    ),
    stop_and_get_help=(
        "Stop charging or using the battery right away and move away from it. "
        "If a battery is smoking, sparking, burning or swelling, move people "
        "away, call local emergency services and do not try to fight a large "
        "battery fire. Call Poison Help or local emergency services if someone "
        "swallows battery material or gets battery fluid on the skin or in the "
        "eyes. Get medical help for burns, smoke inhalation or trouble "
        "breathing."
    ),
    source_ids=SOURCE_IDS,
)


class BatteryCommonsError(ValueError):
    """A plain-language battery commons input problem."""


class BatteryCommonsRefused(BatteryCommonsError):
    """An owner action was refused to keep consent, safety or caps honest."""


def _choice(value: Any, allowed: Tuple[str, ...], label: str) -> str:
    text = clean(value, 40).lower().replace("_", "-").replace(" ", "-")
    if text not in allowed:
        raise BatteryCommonsError(f"{label} must be one of: " + ", ".join(allowed))
    return text


def _text(value: Any, label: str, limit: int) -> str:
    try:
        return reject_contact_text(value, label, BatteryCommonsError, limit=limit)
    except BatteryCommonsError:
        raise
    except ValueError as exc:
        raise BatteryCommonsError(str(exc)) from None


def _plain_text(value: Any, label: str, limit: int) -> str:
    try:
        return clean(value, limit)
    except ValueError as exc:
        raise BatteryCommonsError(str(exc)) from None


class BatteryCommons:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "consent": default_consent(),
            "batteries": [],
            "loans": [],
        }

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=BatteryCommonsError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "consent": load_consent(state, BatteryCommonsError),
            "batteries": rows(state, "batteries"),
            "loans": rows(state, "loans"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=BatteryCommonsError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "battery-commons", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    @staticmethod
    def _find_battery(state: Mapping[str, Any], battery_id: Any) -> Dict[str, Any]:
        ident = clean(battery_id, 60)
        for row in state["batteries"]:
            if row.get("id") == ident:
                return row
        raise BatteryCommonsError("battery not found: " + (ident or "(missing)"))

    @staticmethod
    def _find_loan(state: Mapping[str, Any], loan_id: Any) -> Dict[str, Any]:
        ident = clean(loan_id, 60)
        for row in state["loans"]:
            if row.get("id") == ident:
                return row
        raise BatteryCommonsError("loan not found: " + (ident or "(missing)"))

    @staticmethod
    def _open_loan(state: Mapping[str, Any], battery_id: Any) -> Optional[Dict[str, Any]]:
        for loan in state["loans"]:
            if loan.get("battery_id") == battery_id and loan.get("status") == "open":
                return loan
        return None

    def _battery_alerts(self, condition: str) -> List[Dict[str, Any]]:
        if condition != "damaged":
            return []
        return [
            {
                "type": "damaged_battery",
                "level": "critical",
                "message": (
                    "Battery is marked damaged. Do not charge, use or loan it. "
                    "Keep it away from combustibles and take it to a battery "
                    "recycler or hazardous waste site."
                ),
                "stop_and_get_help": SAFETY["stop_and_get_help"],
            }
        ]

    def _battery_view(self, row: Mapping[str, Any], state: Mapping[str, Any]) -> Dict[str, Any]:
        item = dict(row)
        open_loan = self._open_loan(state, row.get("id"))
        item["content_hidden"] = False
        item["on_loan"] = open_loan is not None
        item["open_loan_id"] = open_loan.get("id") if open_loan else ""
        item["safe_to_loan"] = row.get("condition") != "damaged" and open_loan is None
        return item

    def _hidden_battery(self, row: Mapping[str, Any]) -> Dict[str, Any]:
        return {"id": row.get("id"), "content_hidden": True}

    def _hidden_loan(self, row: Mapping[str, Any]) -> Dict[str, Any]:
        return {"id": row.get("id"), "content_hidden": True}

    def add_battery(
        self,
        name: Any,
        *,
        chemistry: Any = "li-ion",
        voltage_v: Any = "",
        condition: Any = "good",
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        clean_name = _text(name, "battery name", MAX_NAME)
        if not clean_name:
            raise BatteryCommonsError("battery name cannot be empty")
        chem = _choice(chemistry, CHEMISTRIES, "chemistry")
        state_condition = _choice(condition, CONDITIONS, "condition")
        clean_note = _text(note, "note", MAX_NOTE)
        voltage: Optional[float] = None
        if str(voltage_v or "").strip() != "":
            voltage = finite_number(voltage_v, "voltage-v", error_cls=BatteryCommonsError)
            if voltage <= 0 or voltage > 1000:
                raise BatteryCommonsError("voltage-v must be greater than 0 and at most 1000")
        state = self._load()
        ensure_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=BatteryCommonsRefused,
            error_cls=BatteryCommonsError,
            now=self._now(),
            message=(
                "Adding a shared battery needs explicit consent. Add --consent "
                "and --consent-by."
            ),
        )
        if len(state["batteries"]) >= MAX_BATTERIES:
            raise BatteryCommonsRefused("battery list is full; no batteries were deleted")
        row = {
            "id": new_id("battery", [item.get("id") for item in state["batteries"]]),
            "name": clean_name,
            "chemistry": chem,
            "voltage_v": round(voltage, 2) if voltage is not None else None,
            "condition": state_condition,
            "note": clean_note,
            "created_at": self._now(),
        }
        state["batteries"].append(row)
        self._save(state)
        self._log("action", "Shared battery added", clean_name, battery_id=row["id"])
        alerts = self._battery_alerts(state_condition)
        result: Dict[str, Any] = {
            "ok": True,
            "battery": self._battery_view(row, state),
            "alerts": alerts,
            "safe_to_loan": state_condition != "damaged",
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }
        if alerts:
            result["stop_line"] = SAFETY["stop_and_get_help"]
        return result

    def list_batteries(self, *, include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        if state["consent"].get("active"):
            return [self._battery_view(row, state) for row in state["batteries"]]
        if include_hidden:
            return [self._hidden_battery(row) for row in state["batteries"]]
        return []

    def add_loan(
        self,
        battery_id: Any,
        *,
        borrower: Any,
        due_on: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_borrower = _text(borrower, "borrower", MAX_NAME)
        if not clean_borrower:
            raise BatteryCommonsError("borrower name or label cannot be empty")
        clean_note = _text(note, "note", MAX_NOTE)
        state = self._load()
        require_consent(
            state["consent"],
            BatteryCommonsRefused,
            "Battery loan consent is revoked or not active. Renew consent before adding a loan.",
        )
        battery = self._find_battery(state, battery_id)
        if battery.get("condition") == "damaged":
            raise BatteryCommonsRefused(
                "that battery is marked damaged. Do not charge, use or loan it."
            )
        if self._open_loan(state, battery.get("id")) is not None:
            raise BatteryCommonsRefused("that battery is already on loan")
        if len(state["loans"]) >= MAX_LOANS:
            raise BatteryCommonsRefused("loan list is full; no loans were deleted")
        due = ""
        if str(due_on or "").strip():
            due = parse_day(due_on, "due-on", BatteryCommonsError).isoformat()
        loan = {
            "id": new_id("loan", [item.get("id") for item in state["loans"]]),
            "battery_id": battery.get("id"),
            "borrower": clean_borrower,
            "due_on": due,
            "note": clean_note,
            "status": "open",
            "borrowed_at": self._now(),
            "returned_at": "",
            "return_condition": "",
            "return_note": "",
        }
        state["loans"].append(loan)
        self._save(state)
        self._log(
            "action",
            "Battery loan recorded",
            clean_borrower,
            battery_id=battery.get("id"),
            loan_id=loan["id"],
        )
        return {
            "ok": True,
            "loan": dict(loan),
            "battery": self._battery_view(battery, state),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def return_loan(
        self,
        loan_id: Any,
        *,
        condition: Any = "good",
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_condition = _choice(condition, CONDITIONS, "condition")
        clean_note = _text(note, "note", MAX_NOTE)
        state = self._load()
        require_consent(
            state["consent"],
            BatteryCommonsRefused,
            "Battery loan consent is revoked or not active. Renew consent before returning a loan.",
        )
        loan = self._find_loan(state, loan_id)
        if loan.get("status") != "open":
            raise BatteryCommonsRefused("that loan is already marked returned")
        battery = self._find_battery(state, loan.get("battery_id"))
        returned_at = self._now()
        loan["status"] = "returned"
        loan["returned_at"] = returned_at
        loan["return_condition"] = clean_condition
        loan["return_note"] = clean_note
        battery["condition"] = clean_condition
        self._save(state)
        self._log(
            "decision",
            "Battery loan returned",
            clean_condition,
            battery_id=battery.get("id"),
            loan_id=loan["id"],
        )
        alerts = self._battery_alerts(clean_condition)
        result: Dict[str, Any] = {
            "ok": True,
            "loan": dict(loan),
            "battery": self._battery_view(battery, state),
            "alerts": alerts,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }
        if alerts:
            result["stop_line"] = SAFETY["stop_and_get_help"]
        return result

    def list_loans(
        self,
        *,
        battery_id: Any = "",
        open_only: bool = False,
        include_hidden: bool = False,
    ) -> List[Dict[str, Any]]:
        state = self._load()
        if not state["consent"].get("active"):
            if include_hidden:
                return [self._hidden_loan(row) for row in state["loans"]]
            return []
        wanted = clean(battery_id, 60)
        out: List[Dict[str, Any]] = []
        for row in state["loans"]:
            if wanted and row.get("battery_id") != wanted:
                continue
            if open_only and row.get("status") != "open":
                continue
            item = dict(row)
            item["content_hidden"] = False
            out.append(item)
        return out

    def revoke(self) -> Dict[str, Any]:
        state = self._load()
        if not state["consent"].get("active"):
            raise BatteryCommonsRefused("consent is already revoked")
        now = self._now()
        state["consent"]["active"] = False
        state["consent"]["revoked_at"] = now
        self._save(state)
        self._log("decision", "Battery commons consent revoked", "")
        open_loans = sum(1 for row in state["loans"] if row.get("status") == "open")
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "content_hidden": True,
            "hidden_batteries": len(state["batteries"]),
            "hidden_loans": len(state["loans"]),
            "hidden_open_loans": open_loans,
            "message": (
                "Consent revoked. Batteries, loans and borrower names are hidden "
                "and not deleted."
            ),
            "limits": LIMITS,
        }

    def reconsent(self, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        state = self._load()
        renew_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=BatteryCommonsRefused,
            error_cls=BatteryCommonsError,
            now=self._now(),
        )
        self._save(state)
        self._log("decision", "Battery commons consent renewed", str(state["consent"].get("by", "")))
        return {"ok": True, "consent": dict(state["consent"])}

    def guide(self) -> Dict[str, Any]:
        steps = [
            "Use only the charger supplied with the tool and an approved replacement battery pack.",
            "Stay present while charging, do not charge while sleeping, and unplug the charger when the pack is full.",
            "Check for swelling, cracks, dents, heat, a chemical smell, damaged cords or water before each loan and return.",
            "Keep batteries away from metal objects, water, heat and direct sun. Do not open, modify or repair a pack.",
            "Do not charge, use or loan a damaged, swollen, hot or wet battery. Keep it away from combustibles and call local emergency services for smoke or fire.",
            "Take worn-out lithium batteries to a local battery recycler or hazardous waste site, not the trash or general recycling.",
            "Keep working smoke alarms on every level of the home and test them as directed.",
            "Record a loan only with the borrower's agreement. Use a name or label the borrower agreed to share and keep contact details off the record.",
        ]
        return {
            "ok": True,
            "steps": steps,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def status(self) -> Dict[str, Any]:
        state = self._load()
        active = state["consent"].get("active")
        if not active:
            return {
                "ok": True,
                "consent": dict(state["consent"]),
                "content_hidden": True,
                "battery_count": 0,
                "hidden_battery_count": len(state["batteries"]),
                "available_count": 0,
                "damaged_count": 0,
                "loan_count": 0,
                "hidden_loan_count": len(state["loans"]),
                "open_loan_count": 0,
                "limits": LIMITS,
                "privacy_note": PRIVACY_NOTE,
                "safety": self.safety(),
                "sources": self.sources(),
            }
        batteries = [self._battery_view(row, state) for row in state["batteries"]]
        open_loans = [row for row in state["loans"] if row.get("status") == "open"]
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "content_hidden": False,
            "battery_count": len(batteries),
            "available_count": sum(1 for row in batteries if row.get("safe_to_loan")),
            "damaged_count": sum(1 for row in batteries if row.get("condition") == "damaged"),
            "loan_count": len(state["loans"]),
            "open_loan_count": len(open_loans),
            "batteries": batteries,
            "open_loans": [dict(row) for row in open_loans],
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = ["Power Tool Battery Commons (local lending notebook; no charging or testing)"]
        if data.get("content_hidden"):
            lines.append("Content is hidden by revoked consent (or no active consent).")
            lines.append(
                f"Hidden batteries: {data.get('hidden_battery_count', 0)}  "
                f"Hidden loans: {data.get('hidden_loan_count', 0)}"
            )
        else:
            lines.append(
                f"Batteries: {data.get('battery_count', 0)}  "
                f"Available: {data.get('available_count', 0)}  "
                f"Damaged: {data.get('damaged_count', 0)}  "
                f"Open loans: {data.get('open_loan_count', 0)}"
            )
            for row in data.get("batteries") or []:
                voltage = f"{row.get('voltage_v'):g}V " if row.get("voltage_v") else ""
                state = "on loan" if row.get("on_loan") else ("not loanable" if row.get("condition") == "damaged" else "available")
                lines.append(
                    f"- {row.get('id')}  {row.get('name')}  {voltage}{row.get('chemistry')}  "
                    f"condition={row.get('condition')}  {state}"
                )
            for row in data.get("open_loans") or []:
                due = f"  due={row.get('due_on')}" if row.get("due_on") else ""
                lines.append(
                    f"  loan {row.get('id')}  battery={row.get('battery_id')}  "
                    f"borrower={row.get('borrower')}{due}"
                )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)

    def format_guide(self, data: Mapping[str, Any]) -> str:
        lines = ["Power Tool Battery Commons guide (no charging or testing)"]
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
            "battery-add",
            "battery-list",
            "loan-add",
            "loan-return",
            "loan-list",
            "guide",
            "revoke",
            "reconsent",
            "status",
            "safety",
            "sources",
        ],
        help="battery-add, battery-list, loan-add, loan-return, loan-list, guide, revoke, reconsent, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="battery name/id or loan id")
    parser.add_argument("--battery", default="", help="battery id")
    parser.add_argument("--loan", default="", help="loan id")
    parser.add_argument("--name", default="", help="battery-add: battery name or label")
    parser.add_argument("--chemistry", default="li-ion", help="battery-add: " + ", ".join(CHEMISTRIES))
    parser.add_argument("--voltage-v", dest="voltage_v", default="", help="battery-add: nominal voltage")
    parser.add_argument("--condition", default="good", help="battery-add or loan-return: " + ", ".join(CONDITIONS))
    parser.add_argument("--borrower", default="", help="loan-add: borrower name or label, no contact details")
    parser.add_argument("--due-on", dest="due_on", default="", help="loan-add: due date YYYY-MM-DD")
    parser.add_argument("--note", default="", help="short note without contact details")
    parser.add_argument("--open", dest="open_only", action="store_true", help="loan-list: only open loans")
    parser.add_argument("--all", dest="include_all", action="store_true", help="list: include hidden record markers")
    parser.add_argument("--consent", action="store_true", help="explicit consent for a shared battery record")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    commons = BatteryCommons(workspace)
    try:
        if action == "battery-add":
            result = commons.add_battery(
                str(getattr(args, "name", "") or "").strip() or value,
                chemistry=getattr(args, "chemistry", "li-ion"),
                voltage_v=getattr(args, "voltage_v", ""),
                condition=getattr(args, "condition", "good"),
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["battery"]
                print(f"Added battery {row['id']}  {row['name']}  condition={row['condition']}")
                if result.get("stop_line"):
                    print("Stop: " + str(result["stop_line"]))
            return 0
        if action == "battery-list":
            list_rows = commons.list_batteries(include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "batteries": list_rows})
            elif not list_rows:
                print("No shared batteries are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        voltage = f"{row.get('voltage_v'):g}V " if row.get("voltage_v") else ""
                        print(
                            f"{row['id']}  {row['name']}  {voltage}{row['chemistry']}  "
                            f"condition={row['condition']}  available={row['safe_to_loan']}"
                        )
            return 0
        if action == "loan-add":
            ident = str(getattr(args, "battery", "") or "").strip() or value
            result = commons.add_loan(
                ident,
                borrower=getattr(args, "borrower", ""),
                due_on=getattr(args, "due_on", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["loan"]
                print(f"Loaned battery {row['battery_id']}  loan {row['id']}  borrower={row['borrower']}")
            return 0
        if action == "loan-return":
            ident = str(getattr(args, "loan", "") or "").strip() or value
            result = commons.return_loan(
                ident,
                condition=getattr(args, "condition", "good"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["loan"]
                print(f"Returned loan {row['id']}  condition={row['return_condition']}")
                if result.get("stop_line"):
                    print("Stop: " + str(result["stop_line"]))
            return 0
        if action == "loan-list":
            ident = str(getattr(args, "battery", "") or "").strip()
            list_rows = commons.list_loans(
                battery_id=ident,
                open_only=bool(getattr(args, "open_only", False)),
                include_hidden=bool(getattr(args, "include_all", False)),
            )
            if as_json:
                print_json({"ok": True, "loans": list_rows})
            elif not list_rows:
                print("No battery loans are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(
                            f"{row['id']}  battery={row['battery_id']}  status={row['status']}  "
                            f"borrower={row['borrower']}  due={row.get('due_on') or '-'}"
                        )
            return 0
        if action == "guide":
            data = commons.guide()
            if as_json:
                print_json(data)
            else:
                print(commons.format_guide(data))
            return 0
        if action == "revoke":
            result = commons.revoke()
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "reconsent":
            result = commons.reconsent(
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for shared battery records.")
            return 0
        if action == "status":
            data = commons.status()
            if as_json:
                print_json(data)
            else:
                print(commons.format_status(data))
            return 0
        if action == "safety":
            block = commons.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = commons.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Power Tool Battery Commons could not finish", "unknown action", as_json)
        return 2
    except BatteryCommonsError as exc:
        fail(
            "Power Tool Battery Commons could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, BatteryCommonsRefused),
        )
        return 1 if isinstance(exc, BatteryCommonsRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Power Tool Battery Commons could not finish", str(exc), as_json)
        return 2


__all__ = [
    "CHEMISTRIES",
    "CONDITIONS",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "BatteryCommons",
    "BatteryCommonsError",
    "BatteryCommonsRefused",
    "add_arguments",
    "handle_cli",
]
