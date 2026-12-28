"""Fence Line Inspector: local fence checks, issue stop lines and repair notes.

This is an owner-entered inspection notebook for fences, gates and lanes.  It
does not locate fences, track animals or people, inspect an electric energizer
or replace a qualified technician.  A fence line needs explicit revocable
consent because its label and notes may describe a household or community
property.  Revoking consent hides the line and its inspections but keeps the
stored history.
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
from .field_r8common import (
    clean,
    default_consent,
    ensure_consent,
    load_consent,
    load_state,
    parse_day,
    reject_contact_text,
    renew_consent,
    require_consent,
    rows,
    today_date,
)
from .field_sources import source_records

STATE_FILENAME = "fenceline.json"
SCHEMA_VERSION = 1
MAX_LINES = 100
MAX_INSPECTIONS = 2000
MAX_NAME = 120
MAX_NOTE = 400
MAX_ISSUES = 20
LINE_KINDS: Tuple[str, ...] = ("wire", "wood", "electric", "woven", "other")
INSPECTION_STATUSES: Tuple[str, ...] = ("pass", "watch", "fault")
ISSUES: Tuple[str, ...] = (
    "loose-wire",
    "broken-post",
    "leaning-post",
    "gate-fault",
    "open-gate",
    "downed-wire",
    "electric-fault",
    "overgrowth",
    "washout",
    "other",
)
CRITICAL_ISSUES = ("downed-wire", "electric-fault")

SOURCE_IDS: Tuple[str, ...] = (
    "ready-animals",
    "cdc-rabies",
    "nws-lightning-tips",
)

LIMITS = (
    "Fence Line Inspector is a local owner-entered inspection notebook only. "
    "It does not locate fences, inspect an electric energizer, test voltage, "
    "track animals, verify ownership or make a repair safe. It refuses "
    "addresses, coordinates, email, phone numbers and web links. Data stays "
    "local and unencrypted; keep the device private."
)

PRIVACY_NOTE = (
    "Fence labels, issue notes and inspection records stay on this machine. "
    "Use a general label such as \"north pasture\" and never an address, GPS "
    "point, phone number or web link. No account, cloud service, telemetry, "
    "map or location service is used. Consent is explicit and can be revoked; "
    "hidden records stay in local state."
)

SAFETY = safety_block(
    "fence_line_electric_wildlife_livestock_and_weather",
    why=(
        "A damaged fence, downed wire or faulty electric energizer can cause "
        "electric shock, burns, fire or death. An open gate or broken fence "
        "can let livestock or pets onto a road, where they and drivers can be "
        "hurt. Sick or frightened animals can bite or attack. Thunderstorms, "
        "flood water, steep ground and unsafe gates add fall and lightning "
        "risk. OffGrid does not inspect, test or repair a fence."
    ),
    recognize=(
        "A wire on the ground, a damaged or sparking fence wire, a buzzing "
        "energizer, a broken insulator, a leaning post, a gate that will not "
        "latch, cut or rusty wire, a fence crossing a ditch or flood water, "
        "an animal that is limping, bleeding, panting heavily or acting "
        "aggressively, a wild animal that is sick or active at an unusual "
        "time, thunder or lightning, or a dark storm with strong wind."
    ),
    safe_procedure=(
        "Inspect from a safe distance in daylight and with another person "
        "when you can. Do not touch a downed wire, a damaged fence or an "
        "energizer; keep people and animals away and call the utility or a "
        "qualified electrician. Turn off an electric fence only from a dry, "
        "protected place if you know how and it is safe; never touch it with "
        "wet hands or while standing in water. Wear gloves, long sleeves and "
        "sturdy boots for ordinary repairs, and use eye protection when "
        "cutting wire. Repair or close a gate before moving animals. Do not "
        "chase an escaped animal onto a road; call neighbors, animal control "
        "or local emergency services for help. Keep distance from sick, "
        "injured or aggressive wildlife and call animal control. Stop work "
        "when thunder is heard or lightning, flood water or darkness makes "
        "the area unsafe. Record what you saw and get qualified help for "
        "electrical work, major fence damage or animal injuries."
    ),
    stop_and_get_help=(
        "Do not touch a downed wire or a person who is still in contact with "
        "it. Call local emergency services and the utility now. Call local "
        "emergency services for a shock, burn, fall, serious cut, fire, "
        "lightning risk or a person or animal in danger on a road. Call a "
        "veterinarian for a sick or injured animal and animal control for "
        "sick or aggressive wildlife. Wash bites or scratches with soap and "
        "water and get medical care urgently."
    ),
    source_ids=SOURCE_IDS,
)

ISSUE_ALERTS = {
    "downed-wire": (
        "critical",
        "A downed wire is recorded. Do not touch it or anything near it. Keep "
        "people and animals away and call the utility and local emergency services.",
    ),
    "electric-fault": (
        "critical",
        "An electric fence fault is recorded. Do not touch the fence or "
        "energizer. Keep away and get a qualified electrician or the utility.",
    ),
    "loose-wire": ("warning", "A loose wire is recorded. Secure it before animals can push through or get cut."),
    "broken-post": ("warning", "A broken post is recorded. Animals can push through a weak fence line."),
    "leaning-post": ("warning", "A leaning post is recorded. Check it before the fence falls or pulls loose."),
    "gate-fault": ("warning", "A gate fault is recorded. Repair or latch the gate before moving animals."),
    "open-gate": ("warning", "An open or unlatched gate is recorded. Close it and check for escaped animals."),
    "overgrowth": ("warning", "Overgrowth is recorded. Clear it so you can see the fence and check for damage."),
    "washout": ("warning", "A washout is recorded. Flood water can hide broken wire or unsafe ground."),
    "other": ("warning", "Another fence issue is recorded. Inspect from a safe distance and get help for hazards."),
}


class FenceLineError(ValueError):
    """A plain-language fence line input problem."""


class FenceLineRefused(FenceLineError):
    """An owner action was refused to keep consent, privacy or caps honest."""


def _choice(value: Any, allowed: Tuple[str, ...], label: str) -> str:
    text = clean(value, 30).lower().replace("_", "-").replace(" ", "-")
    if text not in allowed:
        raise FenceLineError(f"{label} must be one of: " + ", ".join(allowed))
    return text


def _issue_list(value: Any) -> List[str]:
    text = clean(value, 400)
    if not text:
        return []
    out: List[str] = []
    for raw in text.replace(";", ",").split(","):
        item = clean(raw, 30).lower().replace("_", "-").replace(" ", "-")
        if not item:
            continue
        if item not in ISSUES:
            raise FenceLineError("issues must be chosen from: " + ", ".join(ISSUES))
        if item not in out:
            out.append(item)
    if len(out) > MAX_ISSUES:
        raise FenceLineError(f"at most {MAX_ISSUES} issues can be recorded for one inspection")
    return out


def _clean_note(value: Any, label: str = "note") -> str:
    return reject_contact_text(value, label, FenceLineError, limit=MAX_NOTE)


class FenceLineInspector:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "consent": default_consent(),
            "lines": [],
            "inspections": [],
        }

    def _load(self) -> Dict[str, Any]:
        state = load_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=FenceLineError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "consent": load_consent(state, FenceLineError),
            "lines": rows(state, "lines"),
            "inspections": rows(state, "inspections"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=FenceLineError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "fence-line", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find_line(self, state: Mapping[str, Any], line_id: Any) -> Dict[str, Any]:
        ident = clean(line_id, 60)
        for row in state["lines"]:
            if row.get("id") == ident:
                return row
        raise FenceLineError("fence line not found: " + (ident or "(missing)"))

    def add_line(
        self,
        name: Any,
        *,
        kind: Any = "wire",
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        now = self._now()
        ensure_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=FenceLineRefused,
            error_cls=FenceLineError,
            now=now,
            message="Adding a fence line needs explicit consent. Add --consent and --consent-by.",
        )
        clean_name = reject_contact_text(name, "fence line name", FenceLineError, limit=MAX_NAME)
        if not clean_name:
            raise FenceLineError("fence line name cannot be empty")
        clean_kind = _choice(kind, LINE_KINDS, "kind")
        clean_note = _clean_note(note)
        if len(state["lines"]) >= MAX_LINES:
            raise FenceLineRefused("fence line list is full; no fence lines were deleted")
        row = {
            "id": new_id("line", [item.get("id") for item in state["lines"]]),
            "name": clean_name,
            "kind": clean_kind,
            "note": clean_note,
            "created_at": now,
        }
        state["lines"].append(row)
        self._save(state)
        self._log("action", "Fence line added", clean_name, line_id=row["id"])
        return {
            "ok": True,
            "line": row,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def _line_view(self, row: Mapping[str, Any], state: Mapping[str, Any]) -> Dict[str, Any]:
        inspections = [item for item in state["inspections"] if item.get("line_id") == row.get("id")]
        latest = inspections[-1] if inspections else None
        item = dict(row)
        item["inspection_count"] = len(inspections)
        item["latest_inspection"] = dict(latest) if latest else None
        item["latest_status"] = latest.get("status") if latest else "uninspected"
        item["content_hidden"] = False
        return item

    def list_lines(self, *, include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        if not state["consent"].get("active"):
            if not include_hidden:
                return []
            return [{"id": row.get("id"), "content_hidden": True} for row in state["lines"]]
        return [self._line_view(row, state) for row in state["lines"]]

    def _inspection_view(self, row: Mapping[str, Any], state: Mapping[str, Any]) -> Dict[str, Any]:
        line = next((item for item in state["lines"] if item.get("id") == row.get("line_id")), None)
        item = dict(row)
        item["line_name"] = line.get("name", "") if line else ""
        item["content_hidden"] = False
        return item

    def list_inspections(
        self,
        line_id: Any = "",
        *,
        include_hidden: bool = False,
    ) -> List[Dict[str, Any]]:
        state = self._load()
        wanted = clean(line_id, 60)
        if not state["consent"].get("active"):
            if not include_hidden:
                return []
            return [
                {"id": row.get("id"), "content_hidden": True}
                for row in state["inspections"]
                if not wanted or row.get("line_id") == wanted
            ]
        out = [
            self._inspection_view(row, state)
            for row in state["inspections"]
            if not wanted or row.get("line_id") == wanted
        ]
        out.sort(key=lambda row: (str(row.get("on") or ""), str(row.get("created_at") or ""), str(row.get("id") or "")))
        return out

    def add_inspection(
        self,
        line_id: Any,
        *,
        on: Any = "",
        status: Any = "pass",
        issues: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        require_consent(
            state["consent"],
            FenceLineRefused,
            "Fence line consent is not active. Add a fence line with --consent or renew consent first.",
        )
        line = self._find_line(state, line_id)
        day = parse_day(on, "on", FenceLineError, default=today_date(self.clock))
        chosen_status = _choice(status, INSPECTION_STATUSES, "status")
        chosen_issues = _issue_list(issues)
        clean_note = _clean_note(note)
        if len(state["inspections"]) >= MAX_INSPECTIONS:
            raise FenceLineRefused("inspection list is full; no inspections were deleted")
        critical = [item for item in chosen_issues if item in CRITICAL_ISSUES]
        effective = chosen_status
        if critical:
            effective = "fault"
        elif chosen_issues and effective == "pass":
            effective = "watch"
        alerts: List[Dict[str, str]] = []
        stop_lines: List[str] = []
        for issue in chosen_issues:
            level, message = ISSUE_ALERTS[issue]
            alerts.append({"type": "fence_issue", "issue": issue, "level": level, "message": message})
            if level == "critical":
                if message not in stop_lines:
                    stop_lines.append(message)
        stop_line = " ".join(stop_lines)
        row = {
            "id": new_id("inspection", [item.get("id") for item in state["inspections"]]),
            "line_id": line["id"],
            "on": day.isoformat(),
            "status": effective,
            "issues": chosen_issues,
            "note": clean_note,
            "alerts": alerts,
            "stop_line": stop_line,
            "created_at": self._now(),
        }
        state["inspections"].append(row)
        self._save(state)
        self._log(
            "alert" if alerts else "observation",
            "Fence line inspection recorded",
            f"{line['name']} on {day.isoformat()} status={effective}",
            line_id=line["id"],
            inspection_id=row["id"],
            alerts=len(alerts),
        )
        return {
            "ok": True,
            "inspection": row,
            "line": self._line_view(line, state),
            "alerts": alerts,
            "stop_line": stop_line,
            "limits": LIMITS,
            "safety": self.safety(),
        }

    def guide(self) -> Dict[str, Any]:
        steps = [
            "Inspect in daylight, with another person when you can, and stop if thunder is heard or lightning is near.",
            "Walk the line from a safe distance. Look for downed wire, broken or leaning posts, loose wire, open gates, washouts, overgrowth and damaged insulators. Never touch a downed wire or energizer.",
            "Keep people and animals away from a downed wire or faulty electric fence. Call the utility or local emergency services; turn off an electric fence only from a dry, protected place if you know how and it is safe.",
            "Repair or latch gates and fix ordinary physical damage before moving animals. Wear gloves, long sleeves, sturdy boots and eye protection for wire work.",
            "Do not chase an escaped animal onto a road. Call neighbors, animal control or local emergency services for help. Keep your distance from sick, injured or aggressive wildlife and call animal control.",
            "Record what you saw, the date and any issue. Get a qualified electrician for energizer or wiring faults, a veterinarian for a sick or injured animal, and animal control for wildlife.",
        ]
        return {
            "ok": True,
            "steps": steps,
            "travels_or_inspects": False,
            "hardware_control": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def revoke(self) -> Dict[str, Any]:
        state = self._load()
        if state["consent"].get("active") is not True:
            raise FenceLineRefused("fence line consent is already revoked")
        state["consent"]["active"] = False
        state["consent"]["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Fence line consent revoked", "", hidden_lines=len(state["lines"]))
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "hidden_lines": len(state["lines"]),
            "hidden_inspections": len(state["inspections"]),
            "content_hidden": True,
            "message": "Consent revoked. Fence lines and inspections are hidden and not deleted.",
            "limits": LIMITS,
        }

    def reconsent(self, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        state = self._load()
        renew_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=FenceLineRefused,
            error_cls=FenceLineError,
            now=self._now(),
        )
        self._save(state)
        self._log("decision", "Fence line consent renewed", "")
        return {"ok": True, "consent": dict(state["consent"]), "limits": LIMITS}

    def status(self) -> Dict[str, Any]:
        state = self._load()
        active = state["consent"].get("active") is True
        if not active:
            return {
                "ok": True,
                "content_hidden": True,
                "line_count": 0,
                "inspection_count": 0,
                "fault_count": 0,
                "watch_count": 0,
                "hidden_line_count": len(state["lines"]),
                "hidden_inspection_count": len(state["inspections"]),
                "lines": [],
                "alerts": [],
                "consent": dict(state["consent"]),
                "limits": LIMITS,
                "privacy_note": PRIVACY_NOTE,
                "safety": self.safety(),
                "sources": self.sources(),
            }
        lines = [self._line_view(row, state) for row in state["lines"]]
        fault_count = sum(1 for row in lines if row["latest_status"] == "fault")
        watch_count = sum(1 for row in lines if row["latest_status"] == "watch")
        alerts: List[Dict[str, Any]] = []
        for row in lines:
            latest = row.get("latest_inspection")
            if latest:
                for alert in latest.get("alerts") or []:
                    item = dict(alert)
                    item["line_id"] = row["id"]
                    item["line_name"] = row["name"]
                    alerts.append(item)
        return {
            "ok": True,
            "content_hidden": False,
            "line_count": len(lines),
            "inspection_count": len(state["inspections"]),
            "fault_count": fault_count,
            "watch_count": watch_count,
            "uninspected_count": sum(1 for row in lines if row["latest_status"] == "uninspected"),
            "hidden_line_count": 0,
            "hidden_inspection_count": 0,
            "lines": lines,
            "alerts": alerts,
            "consent": dict(state["consent"]),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = ["Fence Line Inspector (local notebook; no location, map or repair claim)"]
        if data.get("content_hidden"):
            lines.append("Fence lines and inspections are hidden by revoked consent (or no active consent).")
            lines.append(
                f"Hidden fence lines: {data.get('hidden_line_count', 0)}  "
                f"Hidden inspections: {data.get('hidden_inspection_count', 0)}"
            )
        else:
            lines.append(
                f"Fence lines: {data.get('line_count', 0)}  Inspections: {data.get('inspection_count', 0)}  "
                f"Faults: {data.get('fault_count', 0)}  Watch: {data.get('watch_count', 0)}"
            )
            for row in data.get("lines") or []:
                latest = row.get("latest_inspection") or {}
                detail = latest.get("on", "not inspected")
                lines.append(
                    f"- {row.get('name')}  kind={row.get('kind')}  latest={row.get('latest_status')} {detail}".rstrip()
                )
            for alert in data.get("alerts") or []:
                lines.append(f"  {alert.get('level', 'notice').upper()}: {alert.get('message', '')}")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)

    def format_guide(self, data: Mapping[str, Any]) -> str:
        lines = ["Fence line inspection guide (local checklist; no hardware control)"]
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
            "line-add",
            "line-list",
            "inspection-add",
            "inspection-list",
            "guide",
            "revoke",
            "reconsent",
            "status",
            "safety",
            "sources",
        ],
        help=(
            "line-add, line-list, inspection-add, inspection-list, guide, revoke, "
            "reconsent, status, safety or sources"
        ),
    )
    parser.add_argument("value", nargs="?", default="", help="fence line name/id or inspection filter")
    parser.add_argument("--line", default="", help="fence line id for inspection-add or inspection-list filter")
    parser.add_argument("--name", default="", help="line-add: fence line name")
    parser.add_argument("--kind", default="wire", help="line-add: " + ", ".join(LINE_KINDS))
    parser.add_argument("--on", default="", help="inspection-add: date YYYY-MM-DD (default today UTC)")
    parser.add_argument(
        "--status",
        default="pass",
        help="inspection-add: " + ", ".join(INSPECTION_STATUSES),
    )
    parser.add_argument(
        "--issues",
        default="",
        help="inspection-add: comma-separated issues (" + ", ".join(ISSUES) + ")",
    )
    parser.add_argument("--note", default="", help="short note without addresses or contact details")
    parser.add_argument("--consent", action="store_true", help="explicit consent for a fence line")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--all", dest="include_all", action="store_true", help="list: include hidden markers")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    inspector = FenceLineInspector(workspace)
    try:
        if action == "line-add":
            result = inspector.add_line(
                str(getattr(args, "name", "") or "").strip() or value,
                kind=getattr(args, "kind", "wire"),
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["line"]
                print(f"Added fence line {row['id']}  {row['name']}  kind={row['kind']}")
            return 0
        if action == "line-list":
            list_rows = inspector.list_lines(include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "lines": list_rows})
            elif not list_rows:
                print("No fence lines are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(
                            f"{row['id']}  {row['name']}  kind={row['kind']}  "
                            f"latest={row.get('latest_status')}  inspections={row.get('inspection_count', 0)}"
                        )
            return 0
        if action == "inspection-add":
            ident = str(getattr(args, "line", "") or "").strip() or value
            result = inspector.add_inspection(
                ident,
                on=getattr(args, "on", ""),
                status=getattr(args, "status", "pass"),
                issues=getattr(args, "issues", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["inspection"]
                print(
                    f"Recorded inspection {row['id']}  line={result['line']['name']}  "
                    f"on {row['on']}  status={row['status']}"
                )
                for alert in result["alerts"]:
                    print(f"{alert['level'].upper()}: {alert['message']}")
                if result["stop_line"]:
                    print("STOP: " + result["stop_line"])
            return 0
        if action == "inspection-list":
            ident = str(getattr(args, "line", "") or "").strip() or value
            list_rows = inspector.list_inspections(
                ident if ident else "",
                include_hidden=bool(getattr(args, "include_all", False)),
            )
            if as_json:
                print_json({"ok": True, "inspections": list_rows})
            elif not list_rows:
                print("No fence inspections are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(
                            f"{row['id']}  {row['on']}  {row.get('line_name', '')}  "
                            f"status={row['status']}  issues={','.join(row.get('issues') or []) or 'none'}"
                        )
            return 0
        if action == "guide":
            data = inspector.guide()
            if as_json:
                print_json(data)
            else:
                print(inspector.format_guide(data))
            return 0
        if action == "revoke":
            result = inspector.revoke()
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "reconsent":
            result = inspector.reconsent(
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for fence line records.")
            return 0
        if action == "status":
            data = inspector.status()
            if as_json:
                print_json(data)
            else:
                print(inspector.format_status(data))
            return 0
        if action == "safety":
            block = inspector.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = inspector.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Fence Line Inspector could not finish", "unknown action", as_json)
        return 2
    except FenceLineError as exc:
        fail(
            "Fence Line Inspector could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, FenceLineRefused),
        )
        return 1 if isinstance(exc, FenceLineRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Fence Line Inspector could not finish", str(exc), as_json)
        return 2


__all__ = [
    "INSPECTION_STATUSES",
    "ISSUES",
    "LIMITS",
    "LINE_KINDS",
    "MAX_INSPECTIONS",
    "MAX_LINES",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "FenceLineError",
    "FenceLineInspector",
    "FenceLineRefused",
    "add_arguments",
    "handle_cli",
]
