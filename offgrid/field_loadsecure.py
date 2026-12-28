"""Load Securing Coach: local tying-down checklist and simple capacity check.

This is a planning notebook for owner-entered load details, not a scale,
inspection or legal approval.  It compares only the numbers entered and gives
plain warnings from FMCSA cargo securement guidance.  No network, account,
telemetry or cloud service is used.

Consent
-------
The first saved load needs explicit consent from the person who gave it.
Consent can be revoked; revoked records are hidden, not deleted.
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
    consent_active,
    default_consent,
    ensure_consent,
    load_consent,
    load_state as load_strict_state,
    reject_contact_text,
    renew_consent,
    rows,
)
from .field_sources import source_records

STATE_FILENAME = "loadsecure.json"
SCHEMA_VERSION = 1
MAX_LOADS = 500
MAX_NAME = 120
MAX_NOTE = 400
KINDS: Tuple[str, ...] = ("boxes", "furniture", "lumber", "tools", "machinery", "other")
YES_NO: Tuple[str, ...] = ("yes", "no")
YES_NO_UNKNOWN: Tuple[str, ...] = ("yes", "no", "unknown")

SOURCE_IDS: Tuple[str, ...] = ("fmcsa-cargo-securement",)

LIMITS = (
    "Load Securing Coach is a local planning notebook only. It uses the "
    "numbers and answers you enter, does not weigh, inspect or certify a "
    "vehicle, tiedowns or load, and gives no legal or engineering approval. "
    "It cannot see damaged straps, hidden cracks, loose binders, weather, "
    "road conditions or local rules. Data stays local and unencrypted; keep "
    "the device private."
)

PRIVACY_NOTE = (
    "Load records and consent records stay on this machine. No account, cloud "
    "service, telemetry, location service or network is used. Do not enter "
    "addresses, phone numbers, email addresses, web links or coordinates."
)

SAFETY = safety_block(
    "cargo_shift_fall_and_tiedown_failure",
    why=(
        "Unsecured cargo can shift, slide, blow off or fall onto the road and "
        "hit people, vehicles or property. A tiedown can loosen, open, release "
        "or break when it is damaged, overloaded, placed poorly or rubbed "
        "against a sharp edge. A simple weight check cannot prove that a load "
        "is safe or legal."
    ),
    recognize=(
        "Loose, untied or covered items; no edge protection where a strap, "
        "chain or rope touches cargo; a cut, frayed, cracked, bent, rusted or "
        "damaged tiedown, binder, hook, anchor or ratchet; no marked working "
        "load limit; a load heavier than the combined tiedown capacity; a load "
        "that can roll, slide or tip; overhanging or unsecured ramps, tools or "
        "lumber; an overfilled truck or trailer; no recheck after starting out."
    ),
    safe_procedure=(
        "Use tiedowns, chains, straps, binders and anchors in proper working "
        "order with a marked working load limit. Use edge protection or corner "
        "protectors wherever a tiedown could rub, cut or crush against cargo. "
        "Block or brace items that can slide or roll, keep cargo firmly "
        "immobilized and evenly balanced, and follow the FMCSA cargo securement "
        "rules and your vehicle or trailer manual. Add more tiedowns or reduce "
        "the load when the combined working load limit is below the load "
        "weight. Check the load again after a short distance and at every stop. "
        "Ask a qualified person when you are not sure."
    ),
    stop_and_get_help=(
        "Do not drive an insecure load. Stop in a safe place away from traffic "
        "and fix it or get help. Call local emergency services for a crash, "
        "injury or a load in the roadway, and keep people away from cargo that "
        "has shifted or may fall."
    ),
    source_ids=SOURCE_IDS,
)


class LoadSecureError(ValueError):
    """A plain-language load record input problem."""


class LoadSecureRefused(LoadSecureError):
    """An owner action was refused to keep consent, caps or safety honest."""


def _kind(value: Any) -> str:
    text = clean(value or "other", 40).lower().replace("_", "-").replace(" ", "-")
    text = text or "other"
    if text not in KINDS:
        raise LoadSecureError("kind must be one of: " + ", ".join(KINDS))
    return text


def _yes_no(value: Any, label: str) -> str:
    text = clean(value or "", 20).lower()
    if text not in YES_NO:
        raise LoadSecureError(f"{label} must be yes or no")
    return text


def _edge_protection(value: Any) -> str:
    text = clean(value or "unknown", 20).lower()
    if text not in YES_NO_UNKNOWN:
        raise LoadSecureError("edge-protection must be yes, no or unknown")
    return text


def _tiedowns(value: Any) -> int:
    if isinstance(value, bool):
        raise LoadSecureError("tiedowns must be a whole number from 1 to 100")
    text = "" if value is None else str(value).strip()
    if not text.isdigit():
        raise LoadSecureError("tiedowns must be a whole number from 1 to 100")
    parsed = int(text)
    if parsed < 1 or parsed > 100:
        raise LoadSecureError("tiedowns must be a whole number from 1 to 100")
    return parsed


def _optional_weight(value: Any, label: str) -> Optional[float]:
    if value is None or str(value).strip() == "":
        return None
    parsed = finite_number(value, label, error_cls=LoadSecureError)
    if parsed <= 0 or parsed > 100000:
        raise LoadSecureError(f"{label} must be greater than 0 and at most 100000")
    return round(parsed, 2)


def _safe_text(value: Any, label: str, limit: int) -> str:
    try:
        return reject_contact_text(value, label, LoadSecureError, limit=limit)
    except LoadSecureError:
        raise
    except ValueError as exc:
        raise LoadSecureError(str(exc)) from None


def _row_alerts(row: Mapping[str, Any]) -> List[Dict[str, Any]]:
    raw = row.get("alerts")
    if not isinstance(raw, list):
        return []
    return [dict(alert) for alert in raw if isinstance(alert, Mapping)]


def _assess(
    *,
    kind: str,
    weight_lb: Optional[float],
    tiedowns: int,
    wll_lb: Optional[float],
    edge_protection: str,
    damaged: str,
) -> List[Dict[str, Any]]:
    alerts: List[Dict[str, Any]] = []
    if damaged == "yes":
        alerts.append(
            {
                "type": "damaged_securement_device",
                "level": "critical",
                "message": (
                    "A damaged or weakened tiedown or component was reported. "
                    "Do not drive until it is replaced or repaired by a qualified "
                    "person."
                ),
            }
        )
    if edge_protection == "no":
        alerts.append(
            {
                "type": "missing_edge_protection",
                "level": "critical",
                "message": (
                    "Edge protection is required where a tiedown can rub, cut or "
                    "crush against cargo. Do not drive until edge protection is "
                    "added."
                ),
            }
        )
    elif edge_protection == "unknown":
        alerts.append(
            {
                "type": "unknown_edge_protection",
                "level": "warning",
                "message": (
                    "Check every point where a tiedown touches cargo and add "
                    "edge protection if it can rub, cut or crush."
                ),
            }
        )
    total_wll = round(tiedowns * wll_lb, 2) if wll_lb is not None else None
    if weight_lb is None:
        alerts.append(
            {
                "type": "missing_weight",
                "level": "warning",
                "message": (
                    "Load weight was not entered, so tiedown capacity was not "
                    "compared with the load."
                ),
            }
        )
    if wll_lb is None:
        alerts.append(
            {
                "type": "missing_wll",
                "level": "warning",
                "message": (
                    "Working load limit was not entered, so tiedown capacity was "
                    "not compared with the load weight."
                ),
            }
        )
    if weight_lb is not None and total_wll is not None:
        if total_wll < weight_lb:
            alerts.append(
                {
                    "type": "aggregate_wll_below_weight",
                    "level": "critical",
                    "message": (
                        f"The combined working load limit of {total_wll:g} lb is "
                        f"below the entered load weight of {weight_lb:g} lb. Do "
                        "not drive; add tiedowns or reduce the load, and check "
                        "the FMCSA rules and vehicle manual."
                    ),
                }
            )
        else:
            alerts.append(
                {
                    "type": "capacity_values_entered",
                    "level": "warning",
                    "message": (
                        "The entered tiedown capacity is at or above the entered "
                        "weight. This simple comparison is not proof that the "
                        "load is secure or legal."
                    ),
                }
            )
    alerts.append(
        {
            "type": "not_legal_approval",
            "level": "warning",
            "message": (
                "This coach does not approve a load. Check tiedown condition, "
                "number and placement, working load limits, edge protection, "
                "blocking and bracing, and the vehicle manual, and follow the "
                "FMCSA cargo securement rules."
            ),
        }
    )
    return alerts


class LoadSecuringCoach:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {"version": SCHEMA_VERSION, "consent": default_consent(), "loads": []}

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=LoadSecureError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "consent": load_consent(state, LoadSecureError),
            "loads": rows(state, "loads"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=LoadSecureError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "load-secure", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def add_load(
        self,
        name: Any,
        *,
        kind: Any = "other",
        weight_lb: Any = "",
        tiedowns: Any = "1",
        wll_lb: Any = "",
        edge_protection: Any = "unknown",
        damaged: Any = "no",
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        clean_name = _safe_text(name, "load name", MAX_NAME)
        if not clean_name:
            raise LoadSecureError("load name cannot be empty")
        clean_kind = _kind(kind)
        clean_weight = _optional_weight(weight_lb, "weight-lb")
        clean_tiedowns = _tiedowns(tiedowns)
        clean_wll = _optional_weight(wll_lb, "wll-lb")
        clean_edge = _edge_protection(edge_protection)
        clean_damaged = _yes_no(damaged, "damaged")
        clean_note = _safe_text(note, "note", MAX_NOTE)
        state = self._load()
        ensure_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=LoadSecureRefused,
            error_cls=LoadSecureError,
            now=self._now(),
            message="Adding a load needs explicit consent. Add --consent and --consent-by.",
        )
        if len(state["loads"]) >= MAX_LOADS:
            raise LoadSecureRefused("load list is full; no loads were deleted")
        alerts = _assess(
            kind=clean_kind,
            weight_lb=clean_weight,
            tiedowns=clean_tiedowns,
            wll_lb=clean_wll,
            edge_protection=clean_edge,
            damaged=clean_damaged,
        )
        total_wll = round(clean_tiedowns * clean_wll, 2) if clean_wll is not None else None
        row = {
            "id": new_id("load", [item.get("id") for item in state["loads"]]),
            "name": clean_name,
            "kind": clean_kind,
            "weight_lb": clean_weight,
            "tiedowns": clean_tiedowns,
            "wll_lb": clean_wll,
            "total_wll_lb": total_wll,
            "edge_protection": clean_edge,
            "damaged": clean_damaged,
            "note": clean_note,
            "alerts": alerts,
            "approved": False,
            "legal_compliance_certified": False,
            "created_at": self._now(),
        }
        state["loads"].append(row)
        self._save(state)
        self._log("action", "Load record added", clean_name, load_id=row["id"])
        critical = any(alert.get("level") == "critical" for alert in alerts)
        return {
            "ok": True,
            "load": dict(row),
            "alerts": [dict(alert) for alert in alerts],
            "stop_line": str(SAFETY["stop_and_get_help"]) if critical else "",
            "approved": False,
            "legal_compliance_certified": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def list_loads(self, *, include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        if consent_active(state["consent"]):
            out: List[Dict[str, Any]] = []
            for row in state["loads"]:
                item = dict(row)
                item["alerts"] = _row_alerts(row)
                item["content_hidden"] = False
                out.append(item)
            return out
        if not include_hidden:
            return []
        return [
            {"id": row.get("id"), "content_hidden": True}
            for row in state["loads"]
        ]

    def _find_load(self, state: Mapping[str, Any], load_id: Any) -> Dict[str, Any]:
        ident = clean(load_id, 60)
        for row in state["loads"]:
            if row.get("id") == ident:
                return row
        raise LoadSecureError("load not found: " + (ident or "(missing)"))

    def guide(self) -> Dict[str, Any]:
        steps = [
            "Know the load weight and the marked working load limit of every tiedown, strap, chain, binder and anchor.",
            "Use only tiedowns and components in proper working order. Replace cut, frayed, cracked, bent, rusted or damaged parts.",
            "Use edge protection or corner protectors wherever a tiedown can rub, cut or crush against cargo.",
            "Block, brace or contain items that can slide, roll or tip. Spread the load evenly and stay within the vehicle limits.",
            "Add more tiedowns or reduce the load when the combined working load limit is below the load weight.",
            "Follow the FMCSA cargo securement rules and your vehicle or trailer manual for the cargo type you carry.",
            "Check the load again after a short distance and at every stop. Stop and fix anything loose, shifted or damaged in a safe place away from traffic.",
            "This guide is general safety coaching only, not legal approval or a vehicle inspection.",
        ]
        return {
            "ok": True,
            "steps": steps,
            "approved": False,
            "legal_compliance_certified": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def revoke(self) -> Dict[str, Any]:
        state = self._load()
        if not consent_active(state["consent"]):
            raise LoadSecureRefused("load record consent is already revoked")
        state["consent"]["active"] = False
        state["consent"]["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Load record consent revoked", "", hidden_loads=len(state["loads"]))
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "content_hidden": True,
            "hidden_load_count": len(state["loads"]),
            "message": "Consent revoked. Load records are hidden and not deleted.",
            "limits": LIMITS,
        }

    def reconsent(self, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        state = self._load()
        renew_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=LoadSecureRefused,
            error_cls=LoadSecureError,
            now=self._now(),
        )
        self._save(state)
        self._log("decision", "Load record consent renewed", "")
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "message": "Consent renewed. Hidden load records are visible again.",
            "limits": LIMITS,
        }

    def status(self) -> Dict[str, Any]:
        state = self._load()
        if not consent_active(state["consent"]):
            return {
                "ok": True,
                "consent": dict(state["consent"]),
                "content_hidden": True,
                "load_count": 0,
                "hidden_load_count": len(state["loads"]),
                "critical_load_count": 0,
                "warning_load_count": 0,
                "loads": [],
                "open_alerts": [],
                "approved": False,
                "legal_compliance_certified": False,
                "limits": LIMITS,
                "privacy_note": PRIVACY_NOTE,
                "safety": self.safety(),
                "sources": self.sources(),
            }
        loads = []
        open_alerts: List[Dict[str, Any]] = []
        for row in state["loads"]:
            item = dict(row)
            alerts = _row_alerts(row)
            item["alerts"] = alerts
            item["content_hidden"] = False
            loads.append(item)
            for alert in alerts:
                entry = dict(alert)
                entry["load_id"] = row.get("id")
                entry["load_name"] = row.get("name")
                open_alerts.append(entry)
        critical_loads = sum(
            1
            for row in loads
            if any(alert.get("level") == "critical" for alert in row.get("alerts") or [])
        )
        warning_loads = sum(
            1
            for row in loads
            if any(alert.get("level") == "warning" for alert in row.get("alerts") or [])
        )
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "content_hidden": False,
            "load_count": len(loads),
            "hidden_load_count": 0,
            "critical_load_count": critical_loads,
            "warning_load_count": warning_loads,
            "loads": loads,
            "open_alerts": open_alerts,
            "approved": False,
            "legal_compliance_certified": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = ["Load Securing Coach (owner entries only; not legal approval)"]
        if data.get("content_hidden"):
            lines.append("Load records are hidden by revoked consent (or no active consent).")
            lines.append(f"Hidden loads: {data.get('hidden_load_count', 0)}")
        else:
            lines.append(
                f"Loads: {data.get('load_count', 0)}  Critical: "
                f"{data.get('critical_load_count', 0)}  Warnings: "
                f"{data.get('warning_load_count', 0)}"
            )
            for row in data.get("loads") or []:
                weight = row.get("weight_lb")
                weight_text = f"{weight:g} lb" if isinstance(weight, (int, float)) else "not entered"
                lines.append(
                    f"- {row.get('id')}  {row.get('name')}  kind={row.get('kind')}  "
                    f"weight={weight_text}  tiedowns={row.get('tiedowns')}"
                )
                for alert in row.get("alerts") or []:
                    if isinstance(alert, Mapping):
                        prefix = "STOP: " if alert.get("level") == "critical" else "Warning: "
                        lines.append("  " + prefix + str(alert.get("message", "")))
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "load-add",
            "load-list",
            "guide",
            "revoke",
            "reconsent",
            "status",
            "safety",
            "sources",
        ],
        help="load-add, load-list, guide, revoke, reconsent, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="load name")
    parser.add_argument("--name", default="", help="load-add: load name")
    parser.add_argument("--kind", default="other", help="load-add: " + ", ".join(KINDS))
    parser.add_argument("--weight-lb", dest="weight_lb", default="", help="load-add: load weight in pounds")
    parser.add_argument("--tiedowns", default="1", help="load-add: number of tiedowns from 1 to 100")
    parser.add_argument("--wll-lb", dest="wll_lb", default="", help="load-add: working load limit per tiedown in pounds")
    parser.add_argument("--edge-protection", dest="edge_protection", default="unknown", help="load-add: yes, no or unknown")
    parser.add_argument("--damaged", default="no", help="load-add: yes or no for a damaged tiedown or component")
    parser.add_argument("--note", default="", help="short note without addresses or contact details")
    parser.add_argument("--consent", action="store_true", help="load-add: explicit consent to save a load record")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--all", dest="include_all", action="store_true", help="load-list: include hidden record markers")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    coach = LoadSecuringCoach(workspace)
    try:
        if action == "load-add":
            name = str(getattr(args, "name", "") or "").strip() or value
            result = coach.add_load(
                name,
                kind=getattr(args, "kind", "other"),
                weight_lb=getattr(args, "weight_lb", ""),
                tiedowns=getattr(args, "tiedowns", "1"),
                wll_lb=getattr(args, "wll_lb", ""),
                edge_protection=getattr(args, "edge_protection", "unknown"),
                damaged=getattr(args, "damaged", "no"),
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["load"]
                weight = row.get("weight_lb")
                weight_text = f"{weight:g} lb" if isinstance(weight, (int, float)) else "not entered"
                print(
                    f"Recorded load {row['id']}  {row['name']}  weight={weight_text}  "
                    f"tiedowns={row['tiedowns']}"
                )
                for alert in result["alerts"]:
                    prefix = "STOP: " if alert.get("level") == "critical" else "Warning: "
                    print(prefix + str(alert.get("message", "")))
                print("This is not legal approval. Check FMCSA rules and the vehicle manual.")
            return 0
        if action == "load-list":
            list_rows = coach.list_loads(include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "loads": list_rows})
            elif not list_rows:
                print("No load records are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(
                            f"{row['id']}  {row['name']}  kind={row['kind']}  "
                            f"tiedowns={row['tiedowns']}  alerts={len(row.get('alerts') or [])}"
                        )
            return 0
        if action == "guide":
            data = coach.guide()
            if as_json:
                print_json(data)
            else:
                print("Load securing guide (not legal approval)")
                for index, step in enumerate(data["steps"], start=1):
                    print(f"{index}. {step}")
                print(LIMITS)
            return 0
        if action == "revoke":
            result = coach.revoke()
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "reconsent":
            result = coach.reconsent(
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "status":
            data = coach.status()
            if as_json:
                print_json(data)
            else:
                print(coach.format_status(data))
            return 0
        if action == "safety":
            block = coach.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = coach.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Load Securing Coach could not finish", "unknown action", as_json)
        return 2
    except LoadSecureError as exc:
        fail(
            "Load Securing Coach could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, LoadSecureRefused),
        )
        return 1 if isinstance(exc, LoadSecureRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Load Securing Coach could not finish", str(exc), as_json)
        return 2


__all__ = [
    "KINDS",
    "LIMITS",
    "LoadSecureError",
    "LoadSecureRefused",
    "LoadSecuringCoach",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "add_arguments",
    "handle_cli",
]
