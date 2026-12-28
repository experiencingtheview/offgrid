"""Goat & Chicken Coop Brain: small-flock housing, check and production log.

This tool is a local notebook for coop and barn chores, observed health signs
and egg or milk production.  It does not diagnose or treat animals, give drug
doses, control doors or equipment, or replace a veterinarian.  For fence,
trough, movement, coyote and heat alerts, use the existing ``offgrid livestock``
tool; this tool does not duplicate those checks.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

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
from .field_r13common import clean, load_state as load_strict_state, parse_day, parse_stamp, rows, today_date
from .field_sources import source_records

STATE_FILENAME = "coopbrain.json"
SCHEMA_VERSION = 1
MAX_GROUPS = 100
MAX_CHECKS = 5000
MAX_PRODUCTION = 5000
MAX_NAME = 120
MAX_NOTE = 400
MAX_COUNT = 500
MAX_PRODUCTION_AMOUNT = 1000000.0
SPECIES: Tuple[str, ...] = ("chicken", "goat")
CHECK_KINDS: Tuple[str, ...] = (
    "water",
    "feed",
    "bedding",
    "ventilation",
    "door",
    "fence",
    "predator",
    "health",
    "other",
)
CHECK_STATUSES: Tuple[str, ...] = ("ok", "watch", "problem", "unknown")
PRODUCT_KINDS: Tuple[str, ...] = ("eggs", "milk")
SPECIES_PRODUCT = {"chicken": "eggs", "goat": "milk"}

SOURCE_IDS: Tuple[str, ...] = (
    "aphis-poultry-biosecurity",
    "aphis-goat-biosecurity",
    "ready-animals",
    "cdc-heat-pets",
)

LIMITS = (
    "Goat & Chicken Coop Brain is a local record book only. It does not "
    "diagnose, treat or give medicine doses, and it cannot replace a "
    "veterinarian. It does not control doors, fans, waterers, feeders, heat or "
    "any hardware and it has no sensors or cameras. For fence, trough, movement, "
    "coyote and heat alerts, use offgrid livestock. No prices are recorded. Data "
    "stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Group names, animal counts, check notes and production totals stay on this "
    "machine. No account, cloud service, telemetry, farm map or location "
    "sharing is used."
)

SAFETY = safety_block(
    "small_flock_animal_health_and_handler_safety",
    why=(
        "Chickens and goats depend on people for clean water, feed, shelter and "
        "protection. Disease can spread quickly through a flock or herd, and "
        "some animal diseases can also make people sick. Wild birds, rodents, "
        "new animals and dirty boots can carry germs. Predators, broken fencing, "
        "wet bedding, heat and cold can hurt or kill animals. Handling a sick or "
        "frightened animal can cause bites, kicks, falls or lifting injuries. "
        "This tool cannot diagnose or prescribe treatment."
    ),
    recognize=(
        "Coughing, gasping, sneezing, nasal or eye discharge; swelling of the "
        "head, comb or joints; diarrhea, blood, unusual droppings or sudden "
        "weight loss; not eating or drinking; limping, weakness, inability to "
        "stand, bloating or lying on one side; a drop in eggs or milk; several "
        "sudden deaths; wild bird or rodent contact; broken wire, an open coop "
        "or gate, wet bedding, poor ventilation, a heat wave or a cold snap."
    ),
    safe_procedure=(
        "Provide clean water and fresh feed, dry bedding and good ventilation "
        "without cold drafts. Keep housing and fencing secure against predators, "
        "keep wild birds and rodents away from feed and water, and limit visitors "
        "around the animals. Wear clean, dedicated boots and clothing in the "
        "animal area, wash hands with soap and water after handling animals, eggs "
        "or manure, and keep sick animals apart from the group. Ask a "
        "veterinarian or extension office about quarantine and vaccination; USDA "
        "APHIS describes keeping new goats separate for at least 30 days. Record "
        "what you see and call a veterinarian for diagnosis and treatment. Do not "
        "give medicines or drug doses from this tool. Protect animals from heat "
        "and cold and do not lift a heavy animal alone."
    ),
    stop_and_get_help=(
        "Call a veterinarian for a sick or injured animal, severe signs, several "
        "sudden deaths or any question about diagnosis or medicine. Contact the "
        "state animal health official or veterinarian about unusual deaths in "
        "poultry or goats. Call local emergency services for a human bite or "
        "injury, fire, smoke, a downed power line or a person who is badly hurt "
        "or cannot get free. Do not chase an animal onto a road."
    ),
    source_ids=SOURCE_IDS,
)


class CoopBrainError(ValueError):
    """A plain-language coop log input problem."""


class CoopBrainRefused(CoopBrainError):
    """An owner action was refused to keep safety or caps honest."""


def _choice(value: Any, allowed: Tuple[str, ...], label: str) -> str:
    text = clean(value, 30).lower()
    if text not in allowed:
        raise CoopBrainError(f"{label} must be one of: " + ", ".join(allowed))
    return text


def _whole_count(value: Any, label: str, maximum: int) -> int:
    if isinstance(value, bool) or str(value).strip() == "":
        raise CoopBrainError(f"{label} must be a whole number from 1 to {maximum}")
    number = finite_number(value, label, error_cls=CoopBrainError)
    if number < 1 or number > maximum or int(number) != number:
        raise CoopBrainError(f"{label} must be a whole number from 1 to {maximum}")
    return int(number)


def _signs(value: Any) -> List[str]:
    out: List[str] = []
    seen = set()
    for raw in str(value or "").replace(";", ",").split(","):
        item = clean(raw, 60)
        if item and item.casefold() not in seen:
            seen.add(item.casefold())
            out.append(item)
    if len(out) > 12:
        raise CoopBrainError("at most 12 observed signs can be listed")
    return out


class CoopBrain:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now_seconds(self) -> float:
        try:
            return float(self.clock()) if callable(self.clock) else time.time()
        except Exception:  # noqa: BLE001 - keep timestamps usable with an odd clock
            return time.time()

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {"version": SCHEMA_VERSION, "groups": [], "checks": [], "production": []}

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=CoopBrainError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "groups": rows(state, "groups"),
            "checks": rows(state, "checks"),
            "production": rows(state, "production"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=CoopBrainError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "coop-brain", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find_group(self, state: Mapping[str, Any], group_id: Any) -> Dict[str, Any]:
        ident = clean(group_id, 60)
        for row in state["groups"]:
            if row.get("id") == ident:
                return row
        raise CoopBrainError("animal group not found: " + (ident or "(missing)"))

    def add_group(
        self,
        name: Any,
        *,
        species: Any,
        count: Any,
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise CoopBrainError("group name cannot be empty")
        clean_species = _choice(species, SPECIES, "species")
        number = _whole_count(count, "count", MAX_COUNT)
        state = self._load()
        if len(state["groups"]) >= MAX_GROUPS:
            raise CoopBrainRefused("group list is full; no groups were deleted")
        row = {
            "id": new_id("group", [item.get("id") for item in state["groups"]]),
            "name": clean_name,
            "species": clean_species,
            "count": number,
            "note": clean(note, MAX_NOTE),
            "active": True,
            "archived_at": "",
            "created_at": self._now(),
        }
        state["groups"].append(row)
        self._save(state)
        self._log("action", "Animal group added", f"{clean_name} ({clean_species}, {number})", group_id=row["id"])
        return {
            "ok": True,
            "group": row,
            "production_kind": SPECIES_PRODUCT[clean_species],
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }

    def list_groups(self, *, include_archived: bool = False) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for row in self._load()["groups"]:
            if row.get("active") or include_archived:
                out.append(dict(row))
        return out

    def archive_group(self, group_id: Any) -> Dict[str, Any]:
        state = self._load()
        row = self._find_group(state, group_id)
        if not row.get("active"):
            raise CoopBrainRefused("that group is already archived")
        row["active"] = False
        row["archived_at"] = self._now()
        self._save(state)
        self._log("decision", "Animal group archived", row["name"], group_id=row["id"])
        return {"ok": True, "group": dict(row), "message": "Group archived. Its checks and production are kept."}

    def restore_group(self, group_id: Any) -> Dict[str, Any]:
        state = self._load()
        row = self._find_group(state, group_id)
        if row.get("active"):
            raise CoopBrainRefused("that group is already active")
        row["active"] = True
        row["archived_at"] = ""
        self._save(state)
        self._log("decision", "Animal group restored", row["name"], group_id=row["id"])
        return {"ok": True, "group": dict(row)}

    def add_check(
        self,
        group_id: Any,
        *,
        kind: Any = "health",
        status: Any = "unknown",
        signs: Any = "",
        note: Any = "",
        at: Any = "",
    ) -> Dict[str, Any]:
        check_kind = _choice(kind, CHECK_KINDS, "kind")
        check_status = _choice(status, CHECK_STATUSES, "status")
        observed_signs = _signs(signs)
        state = self._load()
        group = self._find_group(state, group_id)
        if not group.get("active"):
            raise CoopBrainRefused("that group is archived; the check cannot be added")
        if len(state["checks"]) >= MAX_CHECKS:
            raise CoopBrainRefused("check log is full; no checks were deleted")
        now_seconds = self._now_seconds()
        at_seconds, at_stamp = parse_stamp(at, "at", CoopBrainError, default_seconds=now_seconds)
        if at_seconds > now_seconds + 60:
            raise CoopBrainError("check time cannot be in the future")
        vet_stop = check_kind == "health" and bool(observed_signs)
        stop_line = check_status == "problem" or vet_stop
        row = {
            "id": new_id("check", [item.get("id") for item in state["checks"]]),
            "group_id": group["id"],
            "kind": check_kind,
            "status": check_status,
            "signs": observed_signs,
            "vet_stop_line": vet_stop,
            "note": clean(note, MAX_NOTE),
            "at": at_stamp,
            "acknowledged_at": "",
            "acknowledged_note": "",
            "created_at": self._now(),
        }
        state["checks"].append(row)
        self._save(state)
        if stop_line:
            self._log("alert", "Animal check needs attention", f"{check_kind}: {check_status}", group_id=group["id"], check_id=row["id"])
        else:
            self._log("observation", "Animal check recorded", f"{check_kind}: {check_status}", group_id=group["id"], check_id=row["id"])
        if vet_stop:
            message = (
                "Signs were recorded. OffGrid does not diagnose or give medicine doses. "
                "Keep the animal apart if you can do so safely and call a veterinarian."
            )
        elif check_status == "problem":
            message = (
                "A problem was recorded. Check water, feed, shelter and fencing safely, "
                "and call a veterinarian for a sick or injured animal."
            )
        else:
            message = "Animal check recorded locally. This is not a diagnosis."
        return {
            "ok": True,
            "check": row,
            "stop_line": stop_line,
            "vet_stop_line": vet_stop,
            "message": message,
            "limits": LIMITS,
            "safety": self.safety(),
        }

    def list_checks(self, *, group_id: Any = "", include_archived: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        groups = {row.get("id"): row for row in state["groups"]}
        wanted = clean(group_id, 60)
        out: List[Dict[str, Any]] = []
        for row in state["checks"]:
            if wanted and row.get("group_id") != wanted:
                continue
            group = groups.get(row.get("group_id"), {})
            if not group.get("active") and not include_archived:
                continue
            item = dict(row)
            item["group_name"] = group.get("name", "")
            item["group_archived"] = not bool(group.get("active"))
            out.append(item)
        return out

    def acknowledge(self, check_id: Any, *, note: Any = "") -> Dict[str, Any]:
        state = self._load()
        ident = clean(check_id, 60)
        for row in state["checks"]:
            if row.get("id") != ident:
                continue
            if row.get("acknowledged_at"):
                raise CoopBrainRefused("that check is already acknowledged")
            row["acknowledged_at"] = self._now()
            row["acknowledged_note"] = clean(note, MAX_NOTE)
            self._save(state)
            self._log("decision", "Animal check acknowledged", clean(note, MAX_NOTE), check_id=ident)
            return {"ok": True, "check": dict(row), "message": "Check marked acknowledged. The record is kept."}
        raise CoopBrainError("check not found: " + (ident or "(missing)"))

    def add_production(
        self,
        group_id: Any,
        *,
        kind: Any,
        amount: Any,
        unit: Any = "",
        on: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        group = self._find_group(state, group_id)
        if not group.get("active"):
            raise CoopBrainRefused("that group is archived; production cannot be added")
        product_kind = _choice(kind, PRODUCT_KINDS, "kind")
        expected = SPECIES_PRODUCT.get(str(group.get("species")))
        if product_kind != expected:
            raise CoopBrainError(
                f"{group.get('name')} is recorded as {group.get('species')}; use production kind {expected}"
            )
        if len(state["production"]) >= MAX_PRODUCTION:
            raise CoopBrainRefused("production log is full; no production was deleted")
        value = finite_number(amount, "amount", error_cls=CoopBrainError)
        if value <= 0 or value > MAX_PRODUCTION_AMOUNT:
            raise CoopBrainError(f"amount must be greater than 0 and at most {MAX_PRODUCTION_AMOUNT:g}")
        clean_unit = clean(unit, 40) or ("eggs" if product_kind == "eggs" else "liters")
        today = today_date(self.clock)
        day = parse_day(on, "on", CoopBrainError, default=today)
        if day > today:
            raise CoopBrainError("production date cannot be in the future")
        row = {
            "id": new_id("prod", [item.get("id") for item in state["production"]]),
            "group_id": group["id"],
            "kind": product_kind,
            "amount": round(value, 2),
            "unit": clean_unit,
            "on": day.isoformat(),
            "note": clean(note, MAX_NOTE),
            "created_at": self._now(),
        }
        state["production"].append(row)
        self._save(state)
        self._log("observation", "Animal production logged", f"{row['kind']}: {row['amount']:g} {row['unit']}", group_id=group["id"], production_id=row["id"])
        return {"ok": True, "production": row, "limits": LIMITS}

    def list_production(self, *, group_id: Any = "", include_archived: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        groups = {row.get("id"): row for row in state["groups"]}
        wanted = clean(group_id, 60)
        out: List[Dict[str, Any]] = []
        for row in state["production"]:
            if wanted and row.get("group_id") != wanted:
                continue
            group = groups.get(row.get("group_id"), {})
            if not group.get("active") and not include_archived:
                continue
            item = dict(row)
            item["group_name"] = group.get("name", "")
            item["group_archived"] = not bool(group.get("active"))
            out.append(item)
        return out

    def status(self) -> Dict[str, Any]:
        state = self._load()
        groups = [row for row in state["groups"] if row.get("active")]
        active_ids = {row.get("id") for row in groups}
        alerts: List[Dict[str, Any]] = []
        for row in state["checks"]:
            if row.get("group_id") not in active_ids or row.get("acknowledged_at"):
                continue
            if row.get("status") == "problem" or row.get("vet_stop_line"):
                group = next((item for item in groups if item.get("id") == row.get("group_id")), {})
                alerts.append(
                    {
                        "level": "critical" if row.get("vet_stop_line") else "warning",
                        "id": row.get("id"),
                        "group_id": row.get("group_id"),
                        "text": (
                            f"{group.get('name')}: health signs were recorded. OffGrid does not diagnose; call a veterinarian."
                            if row.get("vet_stop_line")
                            else f"{group.get('name')}: a problem was recorded for {row.get('kind')}."
                        ),
                        "vet_stop_line": bool(row.get("vet_stop_line")),
                        "stop_and_get_help": SAFETY["stop_and_get_help"],
                    }
                )
        totals: Dict[Tuple[str, str, str], float] = {}
        group_names = {row.get("id"): row.get("name", "") for row in state["groups"]}
        for row in state["production"]:
            if row.get("group_id") not in active_ids:
                continue
            key = (str(row.get("group_id")), str(row.get("kind")), str(row.get("unit")))
            totals[key] = totals.get(key, 0.0) + float(row.get("amount") or 0.0)
        production_totals = [
            {
                "group_id": key[0],
                "group_name": group_names.get(key[0], ""),
                "kind": key[1],
                "unit": key[2],
                "amount": round(value, 2),
            }
            for key, value in sorted(totals.items())
        ]
        return {
            "ok": True,
            "group_count": len(groups),
            "archived_group_count": len(state["groups"]) - len(groups),
            "animal_count": sum(int(row.get("count") or 0) for row in groups),
            "check_count": len(self.list_checks()),
            "production_count": len(self.list_production()),
            "alerts": alerts,
            "open_alert_count": len(alerts),
            "vet_stop_line_count": sum(1 for alert in alerts if alert.get("vet_stop_line")),
            "production_totals": production_totals,
            "groups": [dict(row) for row in groups],
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Goat & Chicken Coop Brain (not veterinary advice; no hardware control)",
            f"Groups: {data.get('group_count', 0)}  Animals: {data.get('animal_count', 0)}  "
            f"Open alerts: {data.get('open_alert_count', 0)}  Vet flags: {data.get('vet_stop_line_count', 0)}",
        ]
        for group in data.get("groups") or []:
            lines.append(f"- {group.get('id')}  {group.get('name')}  {group.get('species')}  count={group.get('count')}")
        for alert in data.get("alerts") or []:
            lines.append("ALERT: " + str(alert.get("text")))
        for row in data.get("production_totals") or []:
            lines.append(
                f"Production: {row.get('group_name')}  {row.get('kind')}  "
                f"{float(row.get('amount') or 0):g} {row.get('unit')}"
            )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "group-add",
            "group-list",
            "group-archive",
            "group-restore",
            "check-add",
            "check-list",
            "ack",
            "production-add",
            "production-list",
            "status",
            "safety",
            "sources",
        ],
        help="group-add, group-list, group-archive, group-restore, check-add, check-list, ack, production-add, production-list, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="group name/id or check id")
    parser.add_argument("--group", default="", help="animal group id")
    parser.add_argument("--name", default="", help="group-add: group name")
    parser.add_argument("--species", default="", help="group-add: " + ", ".join(SPECIES))
    parser.add_argument("--count", default="", help="group-add: number of animals")
    parser.add_argument("--kind", default="health", help="check-add: " + ", ".join(CHECK_KINDS) + "; production-add: " + ", ".join(PRODUCT_KINDS))
    parser.add_argument("--status", default="unknown", help="check-add: " + ", ".join(CHECK_STATUSES))
    parser.add_argument("--signs", default="", help="check-add: comma-separated observed health signs")
    parser.add_argument("--at", default="", help="check-add: ISO UTC time (default now)")
    parser.add_argument("--amount", default="", help="production-add: amount produced")
    parser.add_argument("--unit", default="", help="production-add: unit label (default eggs or liters)")
    parser.add_argument("--on", default="", help="production-add: date YYYY-MM-DD (default today UTC)")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--all", dest="include_all", action="store_true", help="list: include archived groups or records")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    coop = CoopBrain(workspace)
    try:
        if action == "group-add":
            result = coop.add_group(
                str(getattr(args, "name", "") or "").strip() or value,
                species=getattr(args, "species", ""),
                count=getattr(args, "count", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["group"]
                print(f"Added {row['id']}  {row['name']}  {row['species']}  count={row['count']}  production={result['production_kind']}")
            return 0
        if action == "group-list":
            list_rows = coop.list_groups(include_archived=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "groups": list_rows})
            elif not list_rows:
                print("No animal groups are saved.")
            else:
                for row in list_rows:
                    print(f"{row['id']}  {row['name']}  {row['species']}  count={row['count']}  active={row['active']}")
            return 0
        if action == "group-archive":
            ident = str(getattr(args, "group", "") or "").strip() or value
            result = coop.archive_group(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "group-restore":
            ident = str(getattr(args, "group", "") or "").strip() or value
            result = coop.restore_group(ident)
            if as_json:
                print_json(result)
            else:
                print("Group restored: " + str(result["group"]["name"]))
            return 0
        if action == "check-add":
            ident = str(getattr(args, "group", "") or "").strip() or value
            result = coop.add_check(
                ident,
                kind=getattr(args, "kind", "health"),
                status=getattr(args, "status", "unknown"),
                signs=getattr(args, "signs", ""),
                note=getattr(args, "note", ""),
                at=getattr(args, "at", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["check"]
                print(f"Recorded check {row['id']}  {row['kind']}  {row['status']}  vet_stop_line={row['vet_stop_line']}")
                print(result["message"])
            return 0
        if action == "check-list":
            ident = str(getattr(args, "group", "") or "").strip()
            list_rows = coop.list_checks(group_id=ident, include_archived=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "checks": list_rows})
            elif not list_rows:
                print("No animal checks are saved.")
            else:
                for row in list_rows:
                    signs = (" signs=" + ", ".join(row.get("signs") or [])) if row.get("signs") else ""
                    print(f"{row['id']}  {row.get('group_name')}  {row['kind']}  {row['status']}{signs}  at {row['at']}")
            return 0
        if action == "ack":
            result = coop.acknowledge(value or str(getattr(args, "group", "") or ""), note=getattr(args, "note", ""))
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "production-add":
            ident = str(getattr(args, "group", "") or "").strip() or value
            result = coop.add_production(
                ident,
                kind=getattr(args, "kind", ""),
                amount=getattr(args, "amount", ""),
                unit=getattr(args, "unit", ""),
                on=getattr(args, "on", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["production"]
                print(f"Logged {row['id']}  {row['kind']}  {row['amount']:g} {row['unit']}  on {row['on']}")
            return 0
        if action == "production-list":
            ident = str(getattr(args, "group", "") or "").strip()
            list_rows = coop.list_production(group_id=ident, include_archived=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "production": list_rows})
            elif not list_rows:
                print("No animal production is logged.")
            else:
                for row in list_rows:
                    print(
                        f"{row['id']}  {row.get('group_name')}  {row['kind']}  "
                        f"{row['amount']:g} {row['unit']}  on {row['on']}"
                    )
            return 0
        if action == "status":
            data = coop.status()
            if as_json:
                print_json(data)
            else:
                print(coop.format_status(data))
            return 0
        if action == "safety":
            block = coop.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = coop.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Goat & Chicken Coop Brain could not finish", "unknown action", as_json)
        return 2
    except CoopBrainError as exc:
        fail("Goat & Chicken Coop Brain could not finish", str(exc), as_json, refused=isinstance(exc, CoopBrainRefused))
        return 1 if isinstance(exc, CoopBrainRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Goat & Chicken Coop Brain could not finish", str(exc), as_json)
        return 2


__all__ = [
    "CHECK_KINDS",
    "CHECK_STATUSES",
    "LIMITS",
    "PRIVACY_NOTE",
    "PRODUCT_KINDS",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "SPECIES",
    "STATE_FILENAME",
    "CoopBrain",
    "CoopBrainError",
    "CoopBrainRefused",
    "add_arguments",
    "handle_cli",
]
