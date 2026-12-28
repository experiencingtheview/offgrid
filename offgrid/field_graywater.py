"""Gray Water Guardian: safe gray water reuse notes and local-rule warnings.

OffGrid helps you record gently used water sources and check a reuse plan
against a few conservative safety rules taken from the U.S. EPA and CDC.
It does not know your state or local plumbing code, does not issue a permit
or approval, and does not calculate treatment doses or system designs.

Core limits, stated plainly:

* Gray water comes from showers, bathtubs, bathroom sinks, laundry and
  dehumidifiers.  Toilet water is blackwater.  Kitchen sink and dishwasher
  water are excluded from the EPA gray water definition and are blocked here.
* Treated gray water should be used within 24 hours of collection.
* For irrigation, gray water is applied below the surface and is never used
  on plants intended for human consumption or sprayed through sprinklers.
* Check with your local health department or building authority before you
  install or use a gray water system.  Local rules differ.
* Notes stay local and unencrypted.  No cloud, account, telemetry or network.
"""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "graywater.json"
SCHEMA_VERSION = 1
MAX_SOURCES = 200
MAX_USES = 500
MAX_NAME = 80
MAX_NOTE = 300

ALLOWED_SOURCE_KINDS = (
    "shower",
    "bathtub",
    "bathroom_sink",
    "laundry",
    "dehumidifier",
)
BLOCKED_SOURCE_KINDS = (
    "kitchen_sink",
    "dishwasher",
    "toilet",
    "unknown",
)
SOURCE_KINDS = ALLOWED_SOURCE_KINDS + BLOCKED_SOURCE_KINDS
SOURCE_LABELS = {
    "shower": "Shower",
    "bathtub": "Bathtub",
    "bathroom_sink": "Bathroom sink",
    "laundry": "Laundry",
    "dehumidifier": "Dehumidifier",
    "kitchen_sink": "Kitchen sink",
    "dishwasher": "Dishwasher",
    "toilet": "Toilet",
    "unknown": "Unknown source",
}

USES = (
    "subsurface_irrigation",
    "ornamental_irrigation",
    "toilet_flush",
    "edible_garden",
    "above_ground_spray",
    "drinking",
    "unknown",
)
USE_LABELS = {
    "subsurface_irrigation": "Subsurface drip irrigation (non-edible plants)",
    "ornamental_irrigation": "Ornamental irrigation (non-edible plants)",
    "toilet_flush": "Toilet flushing",
    "edible_garden": "Edible garden or food crops",
    "above_ground_spray": "Above-ground spray or sprinkler",
    "drinking": "Drinking or food preparation",
    "unknown": "Unknown use",
}
TREATMENTS = ("none", "filtered", "treated")
TREATMENT_LABELS = {
    "none": "No treatment",
    "filtered": "Coarse filtered",
    "treated": "Treated (local system)",
}
SAFETY_SOURCE_IDS = (
    "epa-graywater-reuse",
    "cdc-water-safe",
    "cdc-water-advisory",
    "ready-water",
)

LOCAL_RULES_NOTE = (
    "OffGrid does not know your state, county or city gray water rules or "
    "plumbing code. Rules differ by location, and some places ban or limit "
    "gray water reuse. Check with your local health department or building "
    "authority before you install, change or use a gray water system. This "
    "tool is a note keeper and safety checklist, not a permit or an approval."
)
PRIVACY_NOTE = (
    "Gray water notes stay on this machine in an unencrypted local file. "
    "OffGrid does not upload these notes to the cloud. Keep the device "
    "private if your notes include details about your home or household."
)


class GrayWaterError(ValueError):
    """A gray water record or setting was not valid."""


class GrayWaterRefused(ValueError):
    """A gray water reuse choice is unsafe or needs a local check first."""


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _number(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise GrayWaterError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise GrayWaterError(f"{label} must be a number") from None
    if number != number or number < minimum or number > maximum:
        raise GrayWaterError(
            f"{label} must be between {minimum:g} and {maximum:g}"
        )
    return number


def _safety(
    why: str,
    recognize: str,
    safe_procedure: str,
    stop_and_get_help: str,
    source_ids: Sequence[str] = SAFETY_SOURCE_IDS,
) -> Dict[str, Any]:
    return {
        "why": why,
        "recognize": recognize,
        "safe_procedure": safe_procedure,
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(source_ids),
    }


def general_safety() -> Dict[str, Any]:
    return _safety(
        "Gray water can carry bacteria and pathogens. Reusing it carelessly can "
        "spread illness or contaminate soil, wells and surface water. Local "
        "rules vary and OffGrid does not know your local code.",
        "Water from a toilet is blackwater. Kitchen sink and dishwasher water "
        "are not gray water. Stored gray water older than 24 hours, gray water "
        "on edible plants, or gray water sprayed into the air raises risk. "
        "Unclear sources or local rules are a stop sign.",
        "Collect only shower, bathtub, bathroom sink, laundry or dehumidifier "
        "water with no toilet, kitchen or diaper waste. Use treated gray water "
        "within 24 hours of collection. Apply it below the surface on non-edible "
        "plants only. Keep it away from wells, streams and food. Check with your "
        "local health department or building authority first. Wash hands after "
        "handling gray water. Never drink it.",
        "If local rules are unknown or reuse is not clearly allowed, do not "
        "reuse the water. Contact your local health department or a licensed "
        "plumber. If someone becomes ill after contact, call a doctor or "
        "poison control; call local emergency services for severe symptoms.",
    )


def _source_refusal(kind: str) -> Dict[str, Any]:
    if kind == "toilet":
        return _safety(
            "Toilet wastewater is blackwater, not gray water. It carries fecal "
            "pathogens and must go to a toilet or approved septic or sewer system.",
            "Any water that has touched toilet waste, a bidet, diapers or "
            "soiled underwear is blackwater.",
            "Never collect toilet water for reuse. Keep toilet plumbing separate "
            "from any gray water system. If a gray water system could receive "
            "toilet waste, stop and call a licensed plumber or your local "
            "building authority.",
            "Do not reuse this water. Call a licensed plumber or local health "
            "department before changing plumbing; call a doctor if someone is ill.",
        )
    if kind in ("kitchen_sink", "dishwasher"):
        return _safety(
            "The U.S. EPA gray water definition excludes kitchen sinks and "
            "dishwashers because food, grease and pathogens can be present.",
            "Water that carries food scraps, grease, dish soap or dishwasher "
            "wash water is not gray water for this tool.",
            "Do not send kitchen sink or dishwasher water into a gray water "
            "reuse system. Route it to the sewer or approved septic system, or "
            "ask your local health department what is allowed.",
            "Do not reuse this water. Contact your local health department or a "
            "licensed plumber if you want to change how it is routed.",
        )
    return _safety(
        "An unknown water source may be blackwater or carry chemicals, fuel or "
        "pathogens. OffGrid treats unknown water as unsafe to reuse.",
        "The source is not clearly a shower, bathtub, bathroom sink, laundry "
        "machine or dehumidifier, or it may carry toilet, kitchen or chemical "
        "waste.",
        "Do not reuse unknown water. Identify the source and any chemicals or "
        "waste it may touch. Keep it out of gardens, wells and containers for "
        "drinking water.",
        "Stop and do not reuse the water. Ask your local health department or a "
        "licensed plumber. Call poison control for chemical exposure.",
    )


def _use_refusal(reason: str) -> Dict[str, Any]:
    if reason == "drinking":
        return _safety(
            "OffGrid never treats gray water as drinking water. Untreated or "
            "poorly treated gray water can contain bacteria, viruses and "
            "pathogens that cause illness.",
            "Any plan to use gray water for drinking, cooking, washing dishes, "
            "brushing teeth or filling a drinking container.",
            "Never drink gray water. Use a safe drinking water source and treat "
            "water you are not sure about. Keep gray water containers clearly "
            "marked and separate from drinking water.",
            "Do not drink the water. If someone drank unsafe water and feels "
            "ill, call poison control or a doctor; call local emergency services "
            "for severe symptoms.",
        )
    if reason == "unknown_use":
        return _safety(
            "OffGrid cannot judge an unknown reuse plan. An unplanned use may "
            "put gray water on food, in the air or into drinking water.",
            "The use is not clearly subsurface or ornamental irrigation on "
            "non-edible plants.",
            "Stop and do not reuse the water for an unknown purpose. Pick a "
            "listed non-edible irrigation use or ask your local health "
            "department.",
            "Do not reuse the water until the use is clear and locally allowed. "
            "Call your local health department for guidance.",
        )
    if reason == "toilet_flush":
        return _safety(
            "Using gray water for toilet flushing needs more treatment and "
            "plumbing protection than OffGrid can verify, and local rules differ.",
            "Any plan to pipe gray water to a toilet tank or bowl, or to connect "
            "gray water plumbing to fixtures.",
            "Do not connect gray water to toilet plumbing yourself. Ask your "
            "local health department and a licensed plumber about allowed "
            "systems, treatment, backflow protection and permits.",
            "Stop and keep gray water out of toilet plumbing until a licensed "
            "plumber and local authority approve the system.",
        )
    if reason == "edible_garden":
        return _safety(
            "The EPA says gray water used for irrigation should never be applied "
            "to plants intended for human consumption.",
            "Any plan to water vegetables, herbs, fruit trees, berries or other "
            "food crops with gray water, including below the surface.",
            "Never use gray water on edible plants. Use it only below the "
            "surface on non-edible ornamentals where locally allowed, or use "
            "another safe irrigation water source.",
            "Do not put gray water on food crops. Contact your local health "
            "department or extension office for a safe watering plan.",
        )
    if reason == "above_ground_spray":
        return _safety(
            "The EPA says gray water should not be sprayed through conventional "
            "sprinkler heads where it could be inhaled.",
            "Any plan to spray gray water into the air, use a sprinkler, or "
            "apply it above ground where people can breathe droplets.",
            "Do not spray gray water. Apply it below the surface (subsurface "
            "drip) on non-edible plants where local rules allow.",
            "Stop and do not spray gray water. Ask your local health department "
            "about allowed subsurface systems.",
        )
    if reason == "treatment_for_ornamental":
        return _safety(
            "The EPA says more intensive treatment is needed for above-ground "
            "irrigation than for subsurface irrigation.",
            "A plan to irrigate ornamentals at or above the surface with only "
            "untreated gray water.",
            "Use gray water below the surface for non-edible plants, or ask "
            "your local health department and a qualified system designer what "
            "treatment and application method are allowed.",
            "Do not use untreated gray water above ground. Get local guidance "
            "before installing any treated reuse system.",
        )
    if reason == "local_not_checked":
        return _safety(
            "Gray water rules differ by state, county and city, and some places "
            "limit or ban reuse. OffGrid does not know your local rules.",
            "No local health department or building authority check has been "
            "recorded for this reuse plan.",
            "Call or check your local health department or building authority "
            "before using gray water. Record that you checked with "
            "--local-checked only after you have the local guidance.",
            "Do not reuse the water until local rules are checked. Call your "
            "local health department or building authority.",
        )
    if reason == "stored_too_long":
        return _safety(
            "The EPA says treated gray water should be used within 24 hours of "
            "collection because it can foster bacteria and pathogens.",
            "The plan says the gray water will be stored longer than one day "
            "before use.",
            "Use gray water within 24 hours of collection. Do not store it in "
            "open containers. If it has been stored longer, do not use it on "
            "plants or food; dispose of it as local rules allow.",
            "Do not use gray water stored longer than 24 hours. Ask your local "
            "health department how to dispose of it safely.",
        )
    return _safety(
        "OffGrid cannot approve this water source for reuse.",
        "The source is toilet, kitchen, dishwasher or unknown water.",
        "Do not reuse this water. Use only allowed gray water sources and "
        "check local rules first.",
        "Stop and ask your local health department or a licensed plumber.",
    )


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "sources": [], "uses": []}


def _load_state(root: Path) -> Dict[str, Any]:
    state = _empty_state()
    raw = read_private_json(Path(root).expanduser(), _state_path(root))
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    sources = raw.get("sources") if isinstance(raw.get("sources"), list) else []
    state["sources"] = [
        dict(item) for item in sources[:MAX_SOURCES] if isinstance(item, Mapping)
    ]
    uses = raw.get("uses") if isinstance(raw.get("uses"), list) else []
    state["uses"] = [
        dict(item) for item in uses[-MAX_USES:] if isinstance(item, Mapping)
    ]
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    base = Path(root).expanduser()
    path = _state_path(base)
    if not safe_state_path(base, path):
        raise GrayWaterError("the gray water state path is not safe to write")
    write_private_json(
        base,
        path,
        {
            "version": SCHEMA_VERSION,
            "sources": list(state.get("sources") or [])[:MAX_SOURCES],
            "uses": list(state.get("uses") or [])[-MAX_USES:],
        },
        error_cls=GrayWaterError,
        invalid_message="the gray water state path is not safe to write",
        failure_prefix="the gray water state could not be saved",
    )


def _log(root: Path, category: str, title: str, detail: str, **meta: Any) -> None:
    try:
        log_record(root, category, "graywater", title, detail, meta=meta)
    except FieldLogError:
        pass


def _new_id(taken: Sequence[Mapping[str, Any]]) -> str:
    existing = {str(row.get("id") or "") for row in taken}
    while True:
        ident = uuid.uuid4().hex[:8]
        if ident not in existing:
            return ident


class GrayWaterGuardian:
    """Local gray water source and reuse safety ledger."""

    def __init__(self, root: Any, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return utc_stamp(self.clock)

    # -- sources ----------------------------------------------------------
    def add_source(
        self,
        name: Any,
        kind: Any,
        *,
        daily_gallons: Any = 0.0,
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = _clean(name, MAX_NAME)
        if not clean_name:
            raise GrayWaterError("give the water source a short name")
        clean_kind = _clean(kind, 30).lower().replace(" ", "_").replace("-", "_")
        if clean_kind not in SOURCE_KINDS:
            raise GrayWaterError(
                "choose a source kind: " + ", ".join(SOURCE_KINDS)
            )
        gallons = _number(daily_gallons, "daily gallons", 0.0, 10000.0)
        allowed = clean_kind in ALLOWED_SOURCE_KINDS
        record: Dict[str, Any] = {
            "id": _new_id(_load_state(self.root)["sources"]),
            "name": clean_name,
            "kind": clean_kind,
            "daily_gallons": round(gallons, 2),
            "note": _clean(note, MAX_NOTE),
            "allowed_for_reuse": allowed,
            "refusal": None if allowed else _source_refusal(clean_kind),
            "added_at": self._now(),
        }
        state = _load_state(self.root)
        state["sources"].append(record)
        state["sources"] = state["sources"][-MAX_SOURCES:]
        _save_state(self.root, state)
        _log(
            self.root,
            "action" if allowed else "alert",
            f"Gray water source saved: {clean_name}",
            "Allowed for reuse planning." if allowed else "Blocked from reuse.",
            source_id=record["id"],
            kind=clean_kind,
            allowed=allowed,
        )
        return dict(record)

    def list_sources(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in _load_state(self.root)["sources"]]

    def show_source(self, source_id: Any) -> Dict[str, Any]:
        ident = _clean(source_id, 40)
        for row in _load_state(self.root)["sources"]:
            if row.get("id") == ident:
                return dict(row)
        raise GrayWaterError(f"No gray water source with id {ident!r} is saved")

    # -- reuse plans ------------------------------------------------------
    def add_use(
        self,
        source_id: Any,
        use: Any,
        *,
        days_stored: Any = 0.0,
        treatment: Any = "none",
        local_checked: bool = False,
        note: Any = "",
    ) -> Dict[str, Any]:
        state = _load_state(self.root)
        ident = _clean(source_id, 40)
        source = next((row for row in state["sources"] if row.get("id") == ident), None)
        if source is None:
            raise GrayWaterError(f"No gray water source with id {ident!r} is saved")
        clean_use = _clean(use, 40).lower().replace(" ", "_").replace("-", "_")
        if clean_use not in USES:
            raise GrayWaterError("choose a use: " + ", ".join(USES))
        clean_treatment = _clean(treatment, 20).lower() or "none"
        if clean_treatment not in TREATMENTS:
            raise GrayWaterError("treatment must be none, filtered or treated")
        stored = _number(days_stored, "days stored", 0.0, 365.0)

        reasons: List[str] = []
        if not source.get("allowed_for_reuse"):
            reasons.append("blocked_source")
        if clean_use == "drinking":
            reasons.append("drinking")
        elif clean_use == "unknown":
            reasons.append("unknown_use")
        elif clean_use == "toilet_flush":
            reasons.append("toilet_flush")
        elif clean_use == "edible_garden":
            reasons.append("edible_garden")
        elif clean_use == "above_ground_spray":
            reasons.append("above_ground_spray")
        elif clean_use == "ornamental_irrigation":
            if clean_treatment == "none":
                reasons.append("treatment_for_ornamental")
        elif clean_use == "subsurface_irrigation":
            pass
        if stored > 1.0:
            reasons.append("stored_too_long")
        if not bool(local_checked):
            reasons.append("local_not_checked")

        allowed = not reasons
        if allowed:
            refusal = None
            plan = [
                "Use only gray water with no toilet, kitchen, dishwasher or diaper waste.",
                "Use the water within 24 hours of collection; do not store it in open containers.",
                "Apply below the surface (subsurface drip) to non-edible plants only.",
                "Keep gray water away from wells, streams, food and drinking containers.",
                "Follow the local health department or building authority guidance you checked.",
                "Wash hands after handling gray water and keep children and pets away.",
            ]
            safety = general_safety()
        else:
            reason = reasons[0]
            refusal = (
                _source_refusal(str(source.get("kind") or "unknown"))
                if reason == "blocked_source"
                else _use_refusal(reason)
            )
            safety = refusal
            plan = [
                "Do not reuse this water for this plan.",
                refusal["safe_procedure"],
            ]
        record: Dict[str, Any] = {
            "id": _new_id(state["uses"]),
            "source_id": ident,
            "source_name": source.get("name", ""),
            "use": clean_use,
            "days_stored": round(stored, 2),
            "treatment": clean_treatment,
            "local_checked": bool(local_checked),
            "allowed": allowed,
            "refusal_reason": reasons[0] if reasons else "",
            "refusal": refusal,
            "safety": safety,
            "plan": plan,
            "note": _clean(note, MAX_NOTE),
            "added_at": self._now(),
        }
        state["uses"].append(record)
        state["uses"] = state["uses"][-MAX_USES:]
        _save_state(self.root, state)
        _log(
            self.root,
            "action" if allowed else "alert",
            f"Gray water reuse plan {'allowed' if allowed else 'refused'}",
            f"{source.get('name', '')}: {clean_use}",
            use_id=record["id"],
            source_id=ident,
            allowed=allowed,
            reason=record["refusal_reason"],
        )
        return dict(record)

    def list_uses(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in _load_state(self.root)["uses"]]

    def show_use(self, use_id: Any) -> Dict[str, Any]:
        ident = _clean(use_id, 40)
        for row in _load_state(self.root)["uses"]:
            if row.get("id") == ident:
                return dict(row)
        raise GrayWaterError(f"No gray water reuse plan with id {ident!r} is saved")

    # -- summaries and safety ---------------------------------------------
    def status(self) -> Dict[str, Any]:
        state = _load_state(self.root)
        sources = state["sources"]
        uses = state["uses"]
        allowed_sources = [row for row in sources if row.get("allowed_for_reuse")]
        allowed_uses = [row for row in uses if row.get("allowed")]
        return {
            "sources": len(sources),
            "allowed_sources": len(allowed_sources),
            "blocked_sources": len(sources) - len(allowed_sources),
            "uses": len(uses),
            "allowed_uses": len(allowed_uses),
            "refused_uses": len(uses) - len(allowed_uses),
            "potential_reuse_gallons_per_day": round(
                sum(float(row.get("daily_gallons") or 0.0) for row in allowed_sources), 2
            ),
            "estimate_note": (
                "This is only the sum of daily gallons you typed for allowed "
                "sources. It is not a measured supply or a guarantee."
            ),
            "local_rules_note": LOCAL_RULES_NOTE,
            "privacy_note": PRIVACY_NOTE,
            "safety": general_safety(),
            "sources_list": self.sources(),
        }

    def safety(self) -> Dict[str, Any]:
        return general_safety()

    def rules(self) -> Dict[str, Any]:
        return {
            "local_rules_note": LOCAL_RULES_NOTE,
            "permit_note": "OffGrid does not issue permits or approvals.",
            "safety": general_safety(),
            "sources": self.sources(),
        }

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SAFETY_SOURCE_IDS)

    # -- formatting -------------------------------------------------------
    def format_source(self, row: Mapping[str, Any]) -> str:
        lines = [
            f"Source {row.get('id', '')}: {row.get('name', '')} "
            f"({SOURCE_LABELS.get(str(row.get('kind')), row.get('kind'))})"
        ]
        lines.append(f"  Daily gallons (owner-entered): {row.get('daily_gallons', 0)}")
        if row.get("allowed_for_reuse"):
            lines.append("  Allowed for reuse planning: yes")
        else:
            lines.append("  Allowed for reuse planning: NO - blocked")
            refusal = row.get("refusal") or {}
            lines.append(f"  Why: {refusal.get('why', '')}")
        if row.get("note"):
            lines.append(f"  Note: {row['note']}")
        return "\n".join(lines)

    def format_use(self, row: Mapping[str, Any]) -> str:
        lines = [
            f"Reuse plan {row.get('id', '')}: {USE_LABELS.get(str(row.get('use')), row.get('use'))}"
        ]
        lines.append(f"  Source: {row.get('source_name', '')} [{row.get('source_id', '')}]")
        lines.append(
            f"  Stored days: {row.get('days_stored', 0)}; treatment: "
            f"{TREATMENT_LABELS.get(str(row.get('treatment')), row.get('treatment'))}; "
            f"local check recorded: {'yes' if row.get('local_checked') else 'no'}"
        )
        if row.get("allowed"):
            lines.append("  Decision: allowed by these checks, only if local rules agree.")
        else:
            lines.append("  Decision: REFUSED")
            refusal = row.get("refusal") or {}
            lines.append(f"  Why: {refusal.get('why', '')}")
            lines.append(f"  Stop and get help: {refusal.get('stop_and_get_help', '')}")
        for step in row.get("plan") or []:
            lines.append(f"  - {step}")
        lines.append(LOCAL_RULES_NOTE)
        return "\n".join(lines)

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            f"Gray water sources: {data.get('sources', 0)} "
            f"({data.get('blocked_sources', 0)} blocked)",
            f"Reuse plans: {data.get('uses', 0)} ({data.get('refused_uses', 0)} refused)",
            f"Potential reuse gallons per day (owner estimate): "
            f"{data.get('potential_reuse_gallons_per_day', 0)}",
        ]
        lines.append(str(data.get("estimate_note", "")))
        lines.append(LOCAL_RULES_NOTE)
        lines.append(PRIVACY_NOTE)
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "source-add",
            "source-list",
            "source-show",
            "use-add",
            "use-list",
            "use-show",
            "status",
            "rules",
            "safety",
            "sources",
        ],
        help="gray water action (default: status)",
    )
    parser.add_argument("value", nargs="?", default="", help="source name, source id, use id or use")
    parser.add_argument("--source", default="", help="source id for use-add or source-show")
    parser.add_argument("--name", default="", help="source name")
    parser.add_argument("--kind", default="", help="source kind")
    parser.add_argument("--gallons", type=float, default=0.0, help="owner-entered daily gallons")
    parser.add_argument(
        "--use",
        default="",
        help="reuse use: subsurface_irrigation, ornamental_irrigation, toilet_flush, edible_garden, above_ground_spray, drinking or unknown",
    )
    parser.add_argument("--days-stored", dest="days_stored", type=float, default=0.0, help="days stored before use")
    parser.add_argument("--treatment", choices=list(TREATMENTS), default="none", help="treatment level")
    parser.add_argument(
        "--local-checked",
        dest="local_checked",
        action="store_true",
        help="you checked local health department or building authority rules",
    )
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    try:
        workspace.mkdir(parents=True, exist_ok=True)
        guardian = GrayWaterGuardian(workspace)
        if action == "source-add":
            name = str(getattr(args, "name", "") or "").strip() or value
            kind = str(getattr(args, "kind", "") or "").strip()
            if not name or not kind:
                message = "Use: offgrid graywater source-add NAME --kind KIND [--gallons N]"
                if as_json:
                    _print_json({"ok": False, "error": message})
                else:
                    print(message)
                return 2
            row = guardian.add_source(name, kind, daily_gallons=args.gallons, note=args.note)
            if as_json:
                _print_json({"ok": True, **row})
            else:
                print(guardian.format_source(row))
            return 0
        if action == "source-list":
            rows = guardian.list_sources()
            if as_json:
                _print_json({"ok": True, "sources": rows, "local_rules_note": LOCAL_RULES_NOTE})
            else:
                if not rows:
                    print("No gray water sources are saved yet.")
                for row in rows:
                    print(guardian.format_source(row))
                print(LOCAL_RULES_NOTE)
            return 0
        if action == "source-show":
            ident = str(getattr(args, "source", "") or "").strip() or value
            if not ident:
                print("Use: offgrid graywater source-show SOURCE_ID")
                return 2
            row = guardian.show_source(ident)
            if as_json:
                _print_json({"ok": True, **row})
            else:
                print(guardian.format_source(row))
            return 0
        if action == "use-add":
            source_id = str(getattr(args, "source", "") or "").strip()
            use = str(getattr(args, "use", "") or "").strip() or value
            if not source_id or not use:
                message = "Use: offgrid graywater use-add --source SOURCE_ID --use USE [--local-checked]"
                if as_json:
                    _print_json({"ok": False, "error": message})
                else:
                    print(message)
                return 2
            row = guardian.add_use(
                source_id,
                use,
                days_stored=args.days_stored,
                treatment=args.treatment,
                local_checked=bool(args.local_checked),
                note=args.note,
            )
            if as_json:
                _print_json({"ok": bool(row["allowed"]), **row})
            else:
                print(guardian.format_use(row))
            return 0 if row["allowed"] else 1
        if action == "use-list":
            rows = guardian.list_uses()
            if as_json:
                _print_json({"ok": True, "uses": rows, "local_rules_note": LOCAL_RULES_NOTE})
            else:
                if not rows:
                    print("No gray water reuse plans are saved yet.")
                for row in rows:
                    print(guardian.format_use(row))
            return 0
        if action == "use-show":
            ident = str(getattr(args, "use", "") or "").strip() or value
            if not ident:
                print("Use: offgrid graywater use-show USE_ID")
                return 2
            row = guardian.show_use(ident)
            if as_json:
                _print_json({"ok": True, **row})
            else:
                print(guardian.format_use(row))
            return 0
        if action == "rules":
            data = guardian.rules()
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(data["local_rules_note"])
                print(data["permit_note"])
            return 0
        if action == "safety":
            data = guardian.safety()
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(f"Why: {data['why']}")
                print(f"Recognize: {data['recognize']}")
                print(f"Safe procedure: {data['safe_procedure']}")
                print(f"Stop and get help: {data['stop_and_get_help']}")
            return 0
        if action == "sources":
            rows = guardian.sources()
            if as_json:
                _print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        data = guardian.status()
        if as_json:
            _print_json({"ok": True, **data})
        else:
            print(guardian.format_status(data))
        return 0
    except (GrayWaterError, OSError) as exc:
        if as_json:
            _print_json({"ok": False, "error": str(exc)})
        else:
            print(f"Gray water tool could not finish: {exc}")
        return 2


__all__ = [
    "GrayWaterError",
    "GrayWaterGuardian",
    "GrayWaterRefused",
    "LOCAL_RULES_NOTE",
    "PRIVACY_NOTE",
    "SCHEMA_VERSION",
    "add_arguments",
    "general_safety",
    "handle_cli",
]
