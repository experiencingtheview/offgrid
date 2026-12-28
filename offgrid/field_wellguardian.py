"""Well & Pump Guardian: local well and pump check log with safety stop lines.

This is a notebook, not a pump controller or water test.  The owner records
well checks and lab test results.  OffGrid never starts, stops or repairs a
pump, never reads a sensor and never declares water safe.  A well profile needs
explicit consent; revoking consent hides the well and its checks and tests, and
keeps the stored history.
"""

from __future__ import annotations

import argparse
import time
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
from .field_r13common import clean, load_state as load_strict_state, parse_day, parse_stamp, rows, today_date
from .field_sources import source_records

STATE_FILENAME = "wellguardian.json"
SCHEMA_VERSION = 1
MAX_WELLS = 20
MAX_CHECKS = 2000
MAX_TESTS = 500
MAX_NAME = 120
MAX_NOTE = 400
MAX_ANALYTES = 12
CHECK_KINDS: Tuple[str, ...] = (
    "pressure",
    "flow",
    "water-level",
    "power",
    "casing",
    "cap",
    "leak",
    "freeze",
    "sediment",
    "other",
)
CHECK_STATUSES: Tuple[str, ...] = ("ok", "watch", "problem", "unknown")
TEST_RESULTS: Tuple[str, ...] = ("pending", "pass", "fail")
ANNUAL_TEST_DAYS = 365

SOURCE_IDS: Tuple[str, ...] = (
    "cdc-well-testing",
    "cdc-well-emergency",
    "epa-private-well",
    "cdc-water-advisory",
    "cdc-water-safe",
)

LIMITS = (
    "Well & Pump Guardian is a local notebook only. It does not start, stop, "
    "switch or repair a pump, valve, breaker or pressure tank, does not read a "
    "sensor and does not test water. A check or a passed lab result does not "
    "make water safe. Test results are owner entries; follow the testing "
    "laboratory and local health department. Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Well names, check notes and test entries stay on this machine. No account, "
    "cloud service, telemetry, water utility connection or remote pump control "
    "is used. A well profile needs explicit consent and can be hidden by "
    "revoking it."
)

SAFETY = safety_block(
    "private_well_pump_electrical_water_safety",
    why=(
        "A well pump uses electricity near water. Wet wiring, a flooded well "
        "area or a damaged cable can cause shock or electrocution even when the "
        "pump seems off. Flood, fire or nearby contamination can make well water "
        "unsafe to drink, cook or wash with, and most germs and chemicals cannot "
        "be seen, smelled or tasted. Do not attempt pump or wiring repairs "
        "unless you are experienced with that work."
    ),
    recognize=(
        "Flood water around the well cap or pump; exposed, damaged or loose "
        "wiring; wet conduit or connections; a tripped breaker, sparking, "
        "buzzing or tingling shock; water that is cloudy, muddy, colored or "
        "smelly; sediment, air spurting from a faucet or low pressure; a cracked, "
        "corroded or missing well cap; recent flooding, wildfire or nearby "
        "spill; the annual water test is overdue or a test is pending or failed."
    ),
    safe_procedure=(
        "Before clearing debris or inspecting near the well after an emergency, "
        "turn off all electricity to the well area and keep other people away. "
        "Do not repair the pump, wiring or well yourself unless you are "
        "experienced; contact a qualified electrician, well contractor or pump "
        "contractor. Do not drink, cook with, brush teeth with or wash in water "
        "that may be unsafe; use bottled or treated water and follow local "
        "health advisories. Test well water at least once a year and after "
        "flooding, fire or a change in taste, color or flow, using a certified "
        "laboratory. Keep the well cap secure and keep surface water away from "
        "the well."
    ),
    stop_and_get_help=(
        "Call local emergency services now for a shock, downed power line, fire, "
        "smoke, someone in contact with electricity or anyone who is confused, "
        "fainting, has trouble breathing or is badly ill after drinking water. "
        "Do not touch a person who may still be in contact with electricity. "
        "Call the local health department or water authority for a water "
        "advisory or suspected contamination. Call a qualified electrician, well "
        "contractor or pump contractor for electrical, pump or well repairs."
    ),
    source_ids=SOURCE_IDS,
)


class WellGuardianError(ValueError):
    """A plain-language well log input problem."""


class WellGuardianRefused(WellGuardianError):
    """An owner action was refused to keep consent, safety or caps honest."""


def _analytes(value: Any) -> List[str]:
    out: List[str] = []
    seen = set()
    for raw in str(value or "").replace(";", ",").split(","):
        item = clean(raw, 60)
        if item and item.casefold() not in seen:
            seen.add(item.casefold())
            out.append(item)
    if len(out) > MAX_ANALYTES:
        raise WellGuardianError(f"at most {MAX_ANALYTES} test analytes can be listed")
    return out


class WellGuardian:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {"version": SCHEMA_VERSION, "wells": [], "checks": [], "tests": []}

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=WellGuardianError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "wells": rows(state, "wells"),
            "checks": rows(state, "checks"),
            "tests": rows(state, "tests"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=WellGuardianError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "well-guardian", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find_well(self, state: Mapping[str, Any], well_id: Any) -> Dict[str, Any]:
        ident = clean(well_id, 60)
        for row in state["wells"]:
            if row.get("id") == ident:
                return row
        raise WellGuardianError("well not found: " + (ident or "(missing)"))

    @staticmethod
    def _well_view(row: Mapping[str, Any]) -> Dict[str, Any]:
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

    def add_well(
        self,
        name: Any,
        *,
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        if consent is not True:
            raise WellGuardianRefused(
                "Saving a well profile needs explicit consent. Add --consent and --consent-by."
            )
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise WellGuardianError("well name or label cannot be empty")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise WellGuardianError("consent-by is required: name the person who gave consent")
        state = self._load()
        if len(state["wells"]) >= MAX_WELLS:
            raise WellGuardianRefused("well list is full; no wells were deleted")
        row = {
            "id": new_id("well", [item.get("id") for item in state["wells"]]),
            "name": clean_name,
            "note": clean(note, MAX_NOTE),
            "consent": True,
            "consent_by": by,
            "consent_at": self._now(),
            "revoked_at": "",
            "created_at": self._now(),
        }
        state["wells"].append(row)
        self._save(state)
        self._log("decision", "Well log consent recorded", clean_name, well_id=row["id"])
        return {"ok": True, "well": row, "limits": LIMITS, "privacy_note": PRIVACY_NOTE}

    def list_wells(self, *, include_revoked: bool = False) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for row in self._load()["wells"]:
            if row.get("consent") or include_revoked:
                out.append(self._well_view(row))
        return out

    def revoke_well(self, well_id: Any) -> Dict[str, Any]:
        state = self._load()
        row = self._find_well(state, well_id)
        if not row.get("consent"):
            raise WellGuardianRefused("that well consent is already revoked")
        row["consent"] = False
        row["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Well log consent revoked", "", well_id=row["id"])
        hidden_checks = sum(1 for item in state["checks"] if item.get("well_id") == row["id"])
        hidden_tests = sum(1 for item in state["tests"] if item.get("well_id") == row["id"])
        return {
            "ok": True,
            "well": self._well_view(row),
            "hidden_checks": hidden_checks,
            "hidden_tests": hidden_tests,
            "message": "Consent revoked. That well and its checks and tests are hidden and not deleted.",
        }

    def reconsent_well(self, well_id: Any, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        if consent is not True:
            raise WellGuardianRefused("Renewing well consent needs --consent and --consent-by.")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise WellGuardianError("consent-by is required")
        state = self._load()
        row = self._find_well(state, well_id)
        row["consent"] = True
        row["consent_by"] = by
        row["consent_at"] = self._now()
        row["revoked_at"] = ""
        self._save(state)
        self._log("decision", "Well log consent renewed", "", well_id=row["id"])
        return {"ok": True, "well": dict(row)}

    def add_check(
        self,
        well_id: Any,
        *,
        kind: Any = "pressure",
        status: Any = "unknown",
        note: Any = "",
        at: Any = "",
    ) -> Dict[str, Any]:
        limit_kind = clean(kind, 30).lower()
        if limit_kind not in CHECK_KINDS:
            raise WellGuardianError("kind must be one of: " + ", ".join(CHECK_KINDS))
        limit_status = clean(status, 20).lower()
        if limit_status not in CHECK_STATUSES:
            raise WellGuardianError("status must be one of: " + ", ".join(CHECK_STATUSES))
        state = self._load()
        well = self._find_well(state, well_id)
        if not well.get("consent"):
            raise WellGuardianRefused("that well consent is revoked; the check cannot be added")
        if len(state["checks"]) >= MAX_CHECKS:
            raise WellGuardianRefused("check log is full; no checks were deleted")
        default_seconds = float(self.clock()) if callable(self.clock) else time.time()
        at_seconds, at_stamp = parse_stamp(at, "at", WellGuardianError, default_seconds=default_seconds)
        if at_seconds > default_seconds + 60:
            raise WellGuardianError("check time cannot be in the future")
        row = {
            "id": new_id("check", [item.get("id") for item in state["checks"]]),
            "well_id": well["id"],
            "kind": limit_kind,
            "status": limit_status,
            "note": clean(note, MAX_NOTE),
            "at": at_stamp,
            "acknowledged_at": "",
            "acknowledged_note": "",
        }
        state["checks"].append(row)
        self._save(state)
        if limit_status == "problem":
            self._log("alert", "Well check needs attention", f"{limit_kind} problem recorded", well_id=well["id"], check_id=row["id"])
        else:
            self._log("observation", "Well check recorded", f"{limit_kind}: {limit_status}", well_id=well["id"], check_id=row["id"])
        return {
            "ok": True,
            "check": row,
            "stop_line": limit_status == "problem",
            "message": (
                "A problem was recorded. Keep people away from wet wiring and call a qualified "
                "well or pump professional. Do not repair it yourself."
                if limit_status == "problem"
                else "Well check recorded locally."
            ),
            "limits": LIMITS,
        }

    def list_checks(self, *, well_id: Any = "", include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        active = {row.get("id") for row in state["wells"] if row.get("consent")}
        wanted = clean(well_id, 60)
        out: List[Dict[str, Any]] = []
        for row in state["checks"]:
            if wanted and row.get("well_id") != wanted:
                continue
            visible = row.get("well_id") in active
            if visible:
                item = dict(row)
                item["content_hidden"] = False
                out.append(item)
            elif include_hidden:
                out.append({"id": row.get("id"), "well_id": row.get("well_id"), "content_hidden": True})
        return out

    def add_test(
        self,
        well_id: Any,
        *,
        on: Any = "",
        result: Any = "pending",
        analytes: Any = "coliform, nitrate, pH, total dissolved solids",
        lab: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        limit_result = clean(result, 20).lower()
        if limit_result not in TEST_RESULTS:
            raise WellGuardianError("result must be one of: " + ", ".join(TEST_RESULTS))
        state = self._load()
        well = self._find_well(state, well_id)
        if not well.get("consent"):
            raise WellGuardianRefused("that well consent is revoked; the test cannot be added")
        if len(state["tests"]) >= MAX_TESTS:
            raise WellGuardianRefused("test log is full; no tests were deleted")
        today = today_date(self.clock)
        day = parse_day(on, "on", WellGuardianError, default=today)
        if day > today:
            raise WellGuardianError("test date cannot be in the future")
        row = {
            "id": new_id("test", [item.get("id") for item in state["tests"]]),
            "well_id": well["id"],
            "on": day.isoformat(),
            "result": limit_result,
            "analytes": _analytes(analytes),
            "lab": clean(lab, MAX_NAME),
            "note": clean(note, MAX_NOTE),
            "acknowledged_at": "",
            "acknowledged_note": "",
            "created_at": self._now(),
        }
        state["tests"].append(row)
        self._save(state)
        if limit_result == "fail":
            self._log("alert", "Well water test reported a failure", f"test on {day.isoformat()}", well_id=well["id"], test_id=row["id"])
        else:
            self._log("observation", "Well water test recorded", f"{limit_result} on {day.isoformat()}", well_id=well["id"], test_id=row["id"])
        return {
            "ok": True,
            "test": row,
            "stop_line": limit_result == "fail",
            "message": (
                "A failed test was recorded. Use safe water and follow the laboratory and local "
                "health department instructions. Do not treat a failed test as safe."
                if limit_result == "fail"
                else "Well test recorded locally."
            ),
            "limits": LIMITS,
        }

    def list_tests(self, *, well_id: Any = "", include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        active = {row.get("id") for row in state["wells"] if row.get("consent")}
        wanted = clean(well_id, 60)
        out: List[Dict[str, Any]] = []
        for row in state["tests"]:
            if wanted and row.get("well_id") != wanted:
                continue
            if row.get("well_id") in active:
                item = dict(row)
                item["content_hidden"] = False
                out.append(item)
            elif include_hidden:
                out.append({"id": row.get("id"), "well_id": row.get("well_id"), "content_hidden": True})
        return out

    def acknowledge(self, item_id: Any, *, note: Any = "") -> Dict[str, Any]:
        state = self._load()
        ident = clean(item_id, 60)
        for key, label in (("checks", "check"), ("tests", "test")):
            for row in state[key]:
                if row.get("id") != ident:
                    continue
                well = self._find_well(state, row.get("well_id"))
                if not well.get("consent"):
                    raise WellGuardianRefused("that well consent is revoked; the item cannot be acknowledged")
                if row.get("acknowledged_at"):
                    raise WellGuardianRefused(f"that {label} is already acknowledged")
                clean_note = clean(note, MAX_NOTE)
                if not clean_note:
                    raise WellGuardianError("a short note is required to acknowledge a well alert")
                row["acknowledged_at"] = self._now()
                row["acknowledged_note"] = clean_note
                self._save(state)
                self._log("decision", f"Well {label} acknowledged", clean_note, well_id=well["id"], item_id=ident)
                return {
                    "ok": True,
                    "kind": label,
                    item_id: dict(row),
                    "message": f"The {label} is marked acknowledged. The record is kept.",
                }
        raise WellGuardianError("check or test not found: " + (ident or "(missing)"))

    def status(self) -> Dict[str, Any]:
        state = self._load()
        today = today_date(self.clock)
        active = [row for row in state["wells"] if row.get("consent")]
        active_ids = {row.get("id") for row in active}
        by_well: Dict[str, List[Dict[str, Any]]] = {}
        for row in active:
            by_well[row["id"]] = []
        alerts: List[Dict[str, Any]] = []
        warnings: List[str] = []
        for check in state["checks"]:
            if check.get("well_id") not in active_ids:
                continue
            if check.get("status") == "problem" and not check.get("acknowledged_at"):
                alerts.append(
                    {
                        "level": "critical",
                        "kind": "check",
                        "id": check.get("id"),
                        "well_id": check.get("well_id"),
                        "text": f"Well check reported a problem: {check.get('kind')}.",
                        "stop_and_get_help": SAFETY["stop_and_get_help"],
                    }
                )
        for well in active:
            wid = well["id"]
            checks = [row for row in state["checks"] if row.get("well_id") == wid]
            tests = [row for row in state["tests"] if row.get("well_id") == wid]
            checks.sort(key=lambda row: str(row.get("at") or ""))
            tests.sort(key=lambda row: (str(row.get("on") or ""), str(row.get("created_at") or "")))
            last_check = checks[-1] if checks else None
            last_test = tests[-1] if tests else None
            by_well[wid] = {
                "last_check": last_check,
                "last_test": last_test,
                "check_count": len(checks),
                "test_count": len(tests),
            }
            if not tests:
                warnings.append(f"{well.get('name')}: no water test is saved. Test at least once a year.")
            else:
                try:
                    last_day = parse_day(last_test.get("on"), "test date", WellGuardianError)
                except WellGuardianError:
                    last_day = today
                age = (today - last_day).days
                if age > ANNUAL_TEST_DAYS:
                    warnings.append(
                        f"{well.get('name')}: the last water test is {age} days old. Annual testing is due."
                    )
                if last_test.get("result") == "pending":
                    warnings.append(f"{well.get('name')}: the latest water test is pending.")
            for test in tests:
                if test.get("result") == "fail" and not test.get("acknowledged_at"):
                    alerts.append(
                        {
                            "level": "critical",
                            "kind": "test",
                            "id": test.get("id"),
                            "well_id": wid,
                            "text": f"{well.get('name')}: a water test on {test.get('on')} is marked failed.",
                            "stop_and_get_help": SAFETY["stop_and_get_help"],
                        }
                    )
            if last_check is None:
                warnings.append(f"{well.get('name')}: no well check is saved.")
            elif last_check.get("status") == "watch":
                warnings.append(f"{well.get('name')}: the latest check is marked watch ({last_check.get('kind')}).")
            elif last_check.get("status") == "unknown":
                warnings.append(f"{well.get('name')}: the latest check is unknown ({last_check.get('kind')}).")
        return {
            "ok": True,
            "today": today.isoformat(),
            "well_count": len(active),
            "revoked_well_count": len(state["wells"]) - len(active),
            "wells": [self._well_view(row) for row in state["wells"]],
            "by_well": by_well,
            "alerts": alerts,
            "open_alert_count": len(alerts),
            "warnings": warnings,
            "hardware_control": False,
            "water_test_performed": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Well & Pump Guardian (notebook only; no pump control and no water test)",
            f"Wells with consent: {data.get('well_count', 0)}  Revoked: {data.get('revoked_well_count', 0)}  "
            f"Open alerts: {data.get('open_alert_count', 0)}",
        ]
        for well in data.get("wells") or []:
            if not well.get("consent"):
                continue
            lines.append(f"- {well.get('id')}  {well.get('name')}")
        for alert in data.get("alerts") or []:
            lines.append("ALERT: " + str(alert.get("text")))
        for warning in data.get("warnings") or []:
            lines.append("WARNING: " + str(warning))
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "well-add",
            "well-list",
            "well-revoke",
            "well-reconsent",
            "check-add",
            "check-list",
            "test-add",
            "test-list",
            "ack",
            "status",
            "safety",
            "sources",
        ],
        help="well-add, well-list, well-revoke, well-reconsent, check-add, check-list, test-add, test-list, ack, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="well name/id or item id to acknowledge")
    parser.add_argument("--well", default="", help="well id")
    parser.add_argument("--name", default="", help="well-add: well name or label")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--consent", action="store_true", help="explicit consent for a well profile")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--kind", default="pressure", help="check-add: " + ", ".join(CHECK_KINDS))
    parser.add_argument("--status", default="unknown", help="check-add: " + ", ".join(CHECK_STATUSES))
    parser.add_argument("--at", default="", help="check-add: ISO UTC time (default now)")
    parser.add_argument("--on", default="", help="test-add: date YYYY-MM-DD (default today UTC)")
    parser.add_argument("--result", default="pending", help="test-add: " + ", ".join(TEST_RESULTS))
    parser.add_argument("--analytes", default="coliform, nitrate, pH, total dissolved solids", help="test-add: comma-separated tests")
    parser.add_argument("--lab", default="", help="test-add: laboratory name")
    parser.add_argument("--all", dest="include_all", action="store_true", help="list: include hidden records")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    guardian = WellGuardian(workspace)
    try:
        if action == "well-add":
            result = guardian.add_well(
                str(getattr(args, "name", "") or "").strip() or value,
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["well"]
                print(f"Added well {row['id']}  {row['name']}  consent by {row['consent_by']}")
            return 0
        if action == "well-list":
            list_rows = guardian.list_wells(include_revoked=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "wells": list_rows})
            elif not list_rows:
                print("No wells with active consent are saved.")
            else:
                for row in list_rows:
                    if row.get("consent"):
                        print(f"{row['id']}  {row['name']}  consent={row['consent']}")
                    else:
                        print(f"{row['id']}  hidden (consent revoked)")
            return 0
        if action == "well-revoke":
            ident = str(getattr(args, "well", "") or "").strip() or value
            result = guardian.revoke_well(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "well-reconsent":
            ident = str(getattr(args, "well", "") or "").strip() or value
            result = guardian.reconsent_well(
                ident,
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for well " + str(result["well"]["id"]))
            return 0
        if action == "check-add":
            ident = str(getattr(args, "well", "") or "").strip() or value
            result = guardian.add_check(
                ident,
                kind=getattr(args, "kind", "pressure"),
                status=getattr(args, "status", "unknown"),
                note=getattr(args, "note", ""),
                at=getattr(args, "at", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["check"]
                print(f"Recorded {row['id']}  {row['kind']}  {row['status']}  at {row['at']}")
                print(result["message"])
            return 0
        if action == "check-list":
            ident = str(getattr(args, "well", "") or "").strip()
            list_rows = guardian.list_checks(well_id=ident, include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "checks": list_rows})
            elif not list_rows:
                print("No well checks are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (well consent revoked)")
                    else:
                        print(f"{row['id']}  {row['kind']}  {row['status']}  {row['at']}  {row.get('note', '')}".rstrip())
            return 0
        if action == "test-add":
            ident = str(getattr(args, "well", "") or "").strip() or value
            result = guardian.add_test(
                ident,
                on=getattr(args, "on", ""),
                result=getattr(args, "result", "pending"),
                analytes=getattr(args, "analytes", ""),
                lab=getattr(args, "lab", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["test"]
                print(f"Recorded test {row['id']}  {row['on']}  result={row['result']}  lab={row.get('lab') or 'not named'}")
                print(result["message"])
            return 0
        if action == "test-list":
            ident = str(getattr(args, "well", "") or "").strip()
            list_rows = guardian.list_tests(well_id=ident, include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "tests": list_rows})
            elif not list_rows:
                print("No well tests are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (well consent revoked)")
                    else:
                        print(f"{row['id']}  {row['on']}  {row['result']}  {row.get('lab', '')}".rstrip())
            return 0
        if action == "ack":
            result = guardian.acknowledge(value or str(getattr(args, "well", "") or ""), note=getattr(args, "note", ""))
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "status":
            data = guardian.status()
            if as_json:
                print_json(data)
            else:
                print(guardian.format_status(data))
            return 0
        if action == "safety":
            block = guardian.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = guardian.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Well & Pump Guardian could not finish", "unknown action", as_json)
        return 2
    except WellGuardianError as exc:
        fail("Well & Pump Guardian could not finish", str(exc), as_json, refused=isinstance(exc, WellGuardianRefused))
        return 1 if isinstance(exc, WellGuardianRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Well & Pump Guardian could not finish", str(exc), as_json)
        return 2


__all__ = [
    "CHECK_KINDS",
    "CHECK_STATUSES",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "TEST_RESULTS",
    "WellGuardian",
    "WellGuardianError",
    "WellGuardianRefused",
    "add_arguments",
    "handle_cli",
]
