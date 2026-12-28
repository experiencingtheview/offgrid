"""Rain Barrel Network: local shared rain barrel levels and safety notes.

This is a local notebook for barrels, cisterns and owner readings.  It reads
no sensor, tests no water and gives no drinking-water approval.  Rain barrel
water is treated as non-potable only.  Records need explicit consent and can
be hidden by revoking it; hidden rows are kept, never deleted.  No account,
cloud service, telemetry or location service is used.
"""

from __future__ import annotations

import argparse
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
from .field_r8common import (
    clean,
    consent_active,
    default_consent,
    ensure_consent,
    load_consent,
    load_state as load_strict_state,
    renew_consent,
    reject_contact_text,
    require_consent,
    rows,
)
from .field_sources import source_records

STATE_FILENAME = "rainbarrels.json"
SCHEMA_VERSION = 1
MAX_BARRELS = 100
MAX_READINGS = 2000
MAX_NAME = 120
MAX_NOTE = 400
USES: Tuple[str, ...] = ("outdoor-plants", "garden", "toilet-flush", "other-nonpotable")
YES_NO: Tuple[str, ...] = ("yes", "no")
SCREENED_CHOICES: Tuple[str, ...] = ("yes", "no", "unknown")

SOURCE_IDS: Tuple[str, ...] = (
    "epa-rain-barrels",
    "epa-watering-tips",
    "epa-on-lot-treatment",
    "cdc-water-storage",
)

LIMITS = (
    "Rain Barrel Network is a local notebook and simple planning aid only. "
    "It reads no sensor, tests no water, controls no pump or valve and gives "
    "no drinking-water approval. Rain barrel water is never marked as "
    "potable in this tool; roof runoff can pick up germs and chemicals. "
    "Check state and local rules before collecting rainwater, keep barrels "
    "screened and sealed, and keep children and pets away from open water. "
    "Records need explicit consent; revoking it hides barrels and readings "
    "but keeps them. Data stays local and unencrypted; keep the device "
    "private."
)

PRIVACY_NOTE = (
    "Barrel labels, non-potable uses, notes and readings stay on this "
    "machine. No account, cloud service, telemetry, GPS or location sharing "
    "is used. Names and notes must not contain an address, ZIP code, "
    "coordinate, email, phone number or web link. Records need explicit "
    "consent and can be hidden by revoking it; hidden rows are kept."
)

SAFETY = safety_block(
    "rain_barrel_water_germs_chemicals_mosquitoes_and_drowning",
    why=(
        "Rain barrel water is not drinking water. Water that flows over a "
        "roof can pick up bacteria from birds and other animals and chemicals "
        "from roof materials. Stored standing water can breed mosquitoes when "
        "the barrel is not screened or sealed. An open barrel can also be a "
        "drowning risk, especially for children. Some places have laws that "
        "limit or prohibit rainwater collection."
    ),
    recognize=(
        "Any plan to drink, cook with or brush teeth with rain barrel water; "
        "a barrel with no screen, a loose lid or visible mosquito larvae; "
        "overflow running toward a foundation, path or neighbor; cracks, "
        "leaks or freezing weather; roof runoff from a treated, painted, "
        "mossy or unknown roof; an open barrel near children or pets."
    ),
    safe_procedure=(
        "Check your state and local water rules before you collect "
        "rainwater. Use rain barrel water only for non-potable outdoor uses "
        "such as watering lawns and ornamental plants unless a local health "
        "authority says otherwise. Use a screen or sealed inlet to keep "
        "mosquitoes and debris out, and remove standing water from lids and "
        "other containers. Direct overflow away from your foundation, paths "
        "and neighbors. Clean the barrel about once a year, check for leaks, "
        "cracks and freezing risk, and keep children and pets away from open "
        "water. Never connect a rain barrel to a drinking-water supply."
    ),
    stop_and_get_help=(
        "Call Poison Help or local emergency services if a person drinks rain "
        "barrel water and feels ill, or if someone has trouble breathing, "
        "swallowing or is confused. Call local emergency services if a child "
        "or anyone is in trouble in the water; do not enter unsafe water "
        "yourself. Stop using the barrel if you see a leak, a damaged roof "
        "drain or a smell or color that worries you."
    ),
    source_ids=SOURCE_IDS,
)


class RainBarrelError(ValueError):
    """A plain-language rain barrel input problem."""


class RainBarrelRefused(RainBarrelError):
    """An owner action was refused to keep consent, caps or safety honest."""


def _use(value: Any) -> str:
    text = clean(value, 40).lower().replace("_", "-").replace(" ", "-") or "garden"
    if text in ("drinking", "drink", "potable", "cooking", "food"):
        raise RainBarrelError(
            "rain barrel water must never be marked for drinking, cooking or a potable use. "
            "Use an outdoor non-potable use only."
        )
    if text not in USES:
        raise RainBarrelError("use must be one of: " + ", ".join(USES))
    return text


def _yes_no(value: Any, label: str, default: str = "no") -> str:
    text = clean(value, 10).lower() or default
    if text not in YES_NO:
        raise RainBarrelError(f"{label} must be yes or no")
    return text


def _screened(value: Any) -> str:
    text = clean(value, 10).lower() or "unknown"
    if text not in SCREENED_CHOICES:
        raise RainBarrelError("screened must be yes, no or unknown")
    return text


class RainBarrelNetwork:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "consent": default_consent(),
            "barrels": [],
            "readings": [],
        }

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=RainBarrelError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "consent": load_consent(state, RainBarrelError),
            "barrels": rows(state, "barrels"),
            "readings": rows(state, "readings"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=RainBarrelError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "rain-barrels", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find_barrel(self, state: Mapping[str, Any], barrel_id: Any) -> Dict[str, Any]:
        ident = clean(barrel_id, 60)
        for row in state["barrels"]:
            if row.get("id") == ident:
                return row
        raise RainBarrelError("barrel not found: " + (ident or "(missing)"))

    @staticmethod
    def _hidden(row: Mapping[str, Any]) -> Dict[str, Any]:
        return {"id": row.get("id"), "content_hidden": True}

    def add_barrel(
        self,
        name: Any,
        *,
        capacity_gal: Any,
        use: Any = "garden",
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        clean_name = reject_contact_text(name, "barrel name", RainBarrelError, limit=MAX_NAME)
        if not clean_name:
            raise RainBarrelError("barrel name cannot be empty")
        capacity = finite_number(capacity_gal, "capacity-gal", error_cls=RainBarrelError)
        if capacity <= 0 or capacity > 100000:
            raise RainBarrelError("capacity-gal must be greater than 0 and at most 100000")
        clean_use = _use(use)
        clean_note = reject_contact_text(note, "note", RainBarrelError, limit=MAX_NOTE)
        state = self._load()
        now = self._now()
        ensure_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=RainBarrelRefused,
            error_cls=RainBarrelError,
            now=now,
            message="Adding a rain barrel needs explicit consent. Add --consent and --consent-by.",
        )
        if len(state["barrels"]) >= MAX_BARRELS:
            raise RainBarrelRefused("barrel list is full; no barrels were deleted")
        barrel = {
            "id": new_id("barrel", [row.get("id") for row in state["barrels"]]),
            "name": clean_name,
            "capacity_gal": round(capacity, 2),
            "use": clean_use,
            "note": clean_note,
            "not_for_drinking": True,
            "created_at": now,
        }
        state["barrels"].append(barrel)
        self._save(state)
        self._log("action", "Rain barrel added", clean_name, barrel_id=barrel["id"])
        return {
            "ok": True,
            "barrel": barrel,
            "consent": dict(state["consent"]),
            "not_for_drinking": True,
            "potable_warning": "Rain barrel water is not drinking water. Use it only for approved non-potable outdoor uses.",
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def list_barrels(self, *, include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        if consent_active(state["consent"]):
            return [dict(row) for row in state["barrels"]]
        if include_hidden:
            return [self._hidden(row) for row in state["barrels"]]
        return []

    def add_reading(
        self,
        barrel_id: Any,
        *,
        level_pct: Any,
        screened: Any = "unknown",
        mosquito: Any = "no",
        overflow: Any = "no",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        require_consent(
            state["consent"],
            RainBarrelRefused,
            "Adding a rain barrel reading needs active consent. Add a barrel with --consent or renew consent first.",
        )
        barrel = self._find_barrel(state, barrel_id)
        level = finite_number(level_pct, "level-pct", error_cls=RainBarrelError)
        if level < 0 or level > 100:
            raise RainBarrelError("level-pct must be between 0 and 100")
        clean_screened = _screened(screened)
        clean_mosquito = _yes_no(mosquito, "mosquito")
        clean_overflow = _yes_no(overflow, "overflow")
        clean_note = reject_contact_text(note, "note", RainBarrelError, limit=MAX_NOTE)
        if len(state["readings"]) >= MAX_READINGS:
            raise RainBarrelRefused("reading list is full; no readings were deleted")
        alerts: List[Dict[str, str]] = []
        if clean_screened == "no":
            alerts.append(
                {
                    "type": "unscreened_inlet",
                    "level": "watch",
                    "message": "The inlet is not screened. Add a screen or seal it to keep debris and mosquitoes out.",
                }
            )
        elif clean_screened == "unknown":
            alerts.append(
                {
                    "type": "screen_unknown",
                    "level": "watch",
                    "message": "Screen status is unknown. Check that the inlet is screened or sealed.",
                }
            )
        if clean_mosquito == "yes":
            alerts.append(
                {
                    "type": "mosquitoes_reported",
                    "level": "watch",
                    "message": "Mosquitoes were reported. Check the screen, remove standing water and keep the barrel sealed.",
                }
            )
        if clean_overflow == "yes":
            alerts.append(
                {
                    "type": "overflow_reported",
                    "level": "watch",
                    "message": "Overflow was reported. Direct overflow away from your foundation, paths and neighbors, and check local rules.",
                }
            )
        now = self._now()
        estimated = round(float(barrel.get("capacity_gal") or 0) * level / 100, 2)
        row = {
            "id": new_id("reading", [item.get("id") for item in state["readings"]]),
            "barrel_id": barrel["id"],
            "at": now,
            "level_pct": round(level, 2),
            "estimated_available_gal": estimated,
            "screened": clean_screened,
            "mosquito": clean_mosquito,
            "overflow": clean_overflow,
            "note": clean_note,
            "alerts": alerts,
            "created_at": now,
        }
        state["readings"].append(row)
        self._save(state)
        self._log(
            "observation",
            "Rain barrel reading recorded",
            f"{barrel['name']}: level={row['level_pct']:g}%",
            barrel_id=barrel["id"],
            reading_id=row["id"],
            alerts=len(alerts),
        )
        return {
            "ok": True,
            "reading": row,
            "barrel_id": barrel["id"],
            "alerts": alerts,
            "not_for_drinking": True,
            "potable_warning": "Rain barrel water is not drinking water. Use it only for approved non-potable outdoor uses.",
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def list_readings(
        self,
        *,
        barrel_id: Any = "",
        include_hidden: bool = False,
    ) -> List[Dict[str, Any]]:
        state = self._load()
        if not consent_active(state["consent"]):
            if include_hidden:
                return [self._hidden(row) for row in state["readings"]]
            return []
        wanted = clean(barrel_id, 60)
        out: List[Dict[str, Any]] = []
        for row in state["readings"]:
            if wanted and row.get("barrel_id") != wanted:
                continue
            out.append(dict(row))
        return out

    def network(self) -> Dict[str, Any]:
        state = self._load()
        if not consent_active(state["consent"]):
            return {
                "ok": True,
                "content_hidden": True,
                "consent": dict(state["consent"]),
                "barrel_count": 0,
                "reading_count": 0,
                "hidden_barrel_count": len(state["barrels"]),
                "hidden_reading_count": len(state["readings"]),
                "barrels": [],
                "alerts": [],
                "total_capacity_gal": 0,
                "estimated_available_gal": 0,
                "barrels_without_reading": 0,
                "not_for_drinking": True,
                "limits": LIMITS,
                "privacy_note": PRIVACY_NOTE,
                "safety": self.safety(),
                "sources": self.sources(),
            }
        summaries: List[Dict[str, Any]] = []
        alerts: List[Dict[str, Any]] = []
        total_capacity = 0.0
        total_estimated = 0.0
        without_reading = 0
        for barrel in state["barrels"]:
            readings = [
                row for row in state["readings"] if row.get("barrel_id") == barrel.get("id")
            ]
            latest = readings[-1] if readings else None
            capacity = float(barrel.get("capacity_gal") or 0)
            total_capacity += capacity
            estimate = None
            if latest is not None:
                estimate = float(latest.get("estimated_available_gal") or 0)
                total_estimated += estimate
                for alert in latest.get("alerts") or []:
                    if isinstance(alert, Mapping):
                        item = dict(alert)
                        item["barrel_id"] = barrel.get("id")
                        item["barrel_name"] = barrel.get("name")
                        item["reading_id"] = latest.get("id")
                        alerts.append(item)
            else:
                without_reading += 1
            summaries.append(
                {
                    **dict(barrel),
                    "reading_count": len(readings),
                    "latest_reading": dict(latest) if latest else None,
                    "estimated_available_gal": estimate,
                }
            )
        return {
            "ok": True,
            "content_hidden": False,
            "consent": dict(state["consent"]),
            "barrel_count": len(state["barrels"]),
            "reading_count": len(state["readings"]),
            "hidden_barrel_count": 0,
            "hidden_reading_count": 0,
            "barrels": summaries,
            "alerts": alerts,
            "total_capacity_gal": round(total_capacity, 2),
            "estimated_available_gal": round(total_estimated, 2),
            "barrels_without_reading": without_reading,
            "not_for_drinking": True,
            "potable_warning": "Rain barrel water is not drinking water. Estimates are simple math on owner readings, not a sensor measurement.",
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def status(self) -> Dict[str, Any]:
        return self.network()

    def revoke(self) -> Dict[str, Any]:
        state = self._load()
        if not consent_active(state["consent"]):
            raise RainBarrelRefused("consent is already revoked")
        now = self._now()
        state["consent"]["active"] = False
        state["consent"]["revoked_at"] = now
        self._save(state)
        self._log("decision", "Rain barrel consent revoked", "")
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "content_hidden": True,
            "hidden_barrel_count": len(state["barrels"]),
            "hidden_reading_count": len(state["readings"]),
            "message": "Consent revoked. Barrels and readings are hidden and not deleted.",
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }

    def reconsent(self, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        state = self._load()
        now = self._now()
        renew_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=RainBarrelRefused,
            error_cls=RainBarrelError,
            now=now,
        )
        self._save(state)
        self._log("decision", "Rain barrel consent renewed", "")
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "message": "Consent renewed. Barrels and readings are visible again.",
        }

    def guide(self) -> Dict[str, Any]:
        steps = (
            "Check state and local water rules before collecting rainwater.",
            "Use rain barrel water only for non-potable outdoor uses such as ornamental plants and lawns unless a local health authority says otherwise. Never drink it or connect it to a drinking-water supply.",
            "Keep the inlet screened and the barrel sealed to keep mosquitoes and debris out. Remove standing water from lids and other containers.",
            "Direct overflow away from your foundation, paths and neighbors. Clean the barrel about once a year and check for leaks, cracks and freezing risk.",
            "Keep children and pets away from open water. A barrel is not a toy and can be a drowning risk.",
        )
        return {
            "ok": True,
            "uses": list(USES),
            "steps": list(steps),
            "not_for_drinking": True,
            "potable_warning": "Rain barrel water is not drinking water. This guide is not a sensor, water test or local rule lookup.",
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = ["Rain Barrel Network (local notes; rain barrel water is not drinking water)"]
        if data.get("content_hidden"):
            lines.append("Details are hidden by revoked consent (or no active consent).")
            lines.append(
                f"Hidden barrels: {data.get('hidden_barrel_count', 0)}  "
                f"Hidden readings: {data.get('hidden_reading_count', 0)}"
            )
        else:
            lines.append(
                f"Barrels: {data.get('barrel_count', 0)}  Readings: {data.get('reading_count', 0)}  "
                f"Total capacity gal: {data.get('total_capacity_gal', 0):g}  "
                f"Estimated available gal: {data.get('estimated_available_gal', 0):g}"
            )
            lines.append(
                f"Barrels without a reading: {data.get('barrels_without_reading', 0)}. "
                "Estimates are simple math on owner readings, not a sensor measurement."
            )
            for row in data.get("barrels") or []:
                lines.append(
                    f"- {row.get('id')}  {row.get('name')}  use={row.get('use')}  "
                    f"capacity_gal={row.get('capacity_gal'):g}  readings={row.get('reading_count', 0)}"
                )
                latest = row.get("latest_reading")
                if latest:
                    lines.append(
                        f"  latest: level={latest.get('level_pct'):g}%  screened={latest.get('screened')}  "
                        f"mosquito={latest.get('mosquito')}  overflow={latest.get('overflow')}  "
                        f"estimated_gal={latest.get('estimated_available_gal'):g}"
                    )
            for alert in data.get("alerts") or []:
                lines.append(f"  watch: {alert.get('barrel_name')}: {alert.get('message')}")
        lines.append("Rain barrel water is not drinking water. Use it only for approved non-potable outdoor uses.")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)

    def format_guide(self, data: Mapping[str, Any]) -> str:
        lines = ["Rain Barrel Network guide (non-potable use only)"]
        lines.append("Allowed uses: " + ", ".join(data.get("uses") or []))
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
            "barrel-add",
            "barrel-list",
            "reading-add",
            "reading-list",
            "network",
            "guide",
            "revoke",
            "reconsent",
            "status",
            "safety",
            "sources",
        ],
        help="barrel-add, barrel-list, reading-add, reading-list, network, guide, revoke, reconsent, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="barrel name/id or barrel id for readings")
    parser.add_argument("--barrel", default="", help="barrel id for reading-add or reading-list")
    parser.add_argument("--name", default="", help="barrel-add: barrel name or label")
    parser.add_argument("--capacity-gal", dest="capacity_gal", default="", help="barrel-add: capacity in gallons")
    parser.add_argument("--use", default="garden", help="barrel-add: " + ", ".join(USES))
    parser.add_argument("--level-pct", dest="level_pct", default="", help="reading-add: owner level percent (0-100)")
    parser.add_argument("--screened", default="unknown", help="reading-add: " + ", ".join(SCREENED_CHOICES))
    parser.add_argument("--mosquito", default="no", help="reading-add: yes or no")
    parser.add_argument("--overflow", default="no", help="reading-add: yes or no")
    parser.add_argument("--note", default="", help="short note without addresses or personal contact details")
    parser.add_argument("--consent", action="store_true", help="explicit consent for a rain barrel")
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
    network = RainBarrelNetwork(workspace)
    try:
        if action == "barrel-add":
            result = network.add_barrel(
                str(getattr(args, "name", "") or "").strip() or value,
                capacity_gal=getattr(args, "capacity_gal", ""),
                use=getattr(args, "use", "garden"),
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["barrel"]
                print(
                    f"Added rain barrel {row['id']}  {row['name']}  "
                    f"capacity_gal={row['capacity_gal']:g}  use={row['use']}"
                )
                print(result["potable_warning"])
            return 0
        if action == "barrel-list":
            list_rows = network.list_barrels(include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "barrels": list_rows})
            elif not list_rows:
                print("No rain barrels with active consent are saved.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(
                            f"{row['id']}  {row['name']}  capacity_gal={row['capacity_gal']:g}  "
                            f"use={row['use']}"
                        )
            return 0
        if action == "reading-add":
            ident = str(getattr(args, "barrel", "") or "").strip() or value
            result = network.add_reading(
                ident,
                level_pct=getattr(args, "level_pct", ""),
                screened=getattr(args, "screened", "unknown"),
                mosquito=getattr(args, "mosquito", "no"),
                overflow=getattr(args, "overflow", "no"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["reading"]
                print(
                    f"Recorded rain barrel reading {row['id']}  level={row['level_pct']:g}%  "
                    f"estimated_gal={row['estimated_available_gal']:g}"
                )
                for alert in result.get("alerts") or []:
                    print("Watch: " + str(alert.get("message")))
                print(result["potable_warning"])
            return 0
        if action == "reading-list":
            ident = str(getattr(args, "barrel", "") or "").strip() or value
            list_rows = network.list_readings(
                barrel_id=ident,
                include_hidden=bool(getattr(args, "include_all", False)),
            )
            if as_json:
                print_json({"ok": True, "readings": list_rows})
            elif not list_rows:
                print("No rain barrel readings are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(
                            f"{row['id']}  barrel={row.get('barrel_id')}  at={row.get('at')}  "
                            f"level={row.get('level_pct'):g}%  screened={row.get('screened')}"
                        )
            return 0
        if action in ("network", "status"):
            data = network.network() if action == "network" else network.status()
            if as_json:
                print_json(data)
            else:
                print(network.format_status(data))
            return 0
        if action == "guide":
            data = network.guide()
            if as_json:
                print_json(data)
            else:
                print(network.format_guide(data))
            return 0
        if action == "revoke":
            result = network.revoke()
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "reconsent":
            result = network.reconsent(
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "safety":
            block = network.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = network.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Rain Barrel Network could not finish", "unknown action", as_json)
        return 2
    except RainBarrelError as exc:
        fail("Rain Barrel Network could not finish", str(exc), as_json, refused=isinstance(exc, RainBarrelRefused))
        return 1 if isinstance(exc, RainBarrelRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Rain Barrel Network could not finish", str(exc), as_json)
        return 2


__all__ = [
    "LIMITS",
    "MAX_BARRELS",
    "MAX_READINGS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SCREENED_CHOICES",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "USES",
    "RainBarrelError",
    "RainBarrelNetwork",
    "RainBarrelRefused",
    "add_arguments",
    "handle_cli",
]
