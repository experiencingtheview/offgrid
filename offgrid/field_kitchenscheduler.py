"""Community Kitchen Scheduler: local kitchen slots with food-safety checks.

This tool schedules shared kitchen time and records a short food-safety check
before a slot can be marked done.  It does not inspect the kitchen, issue a
permit, hold a food inventory, take money or know local health rules.  Cooks
need explicit consent; revoking consent hides the cook and their slots and
keeps the stored history.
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
from .field_r13common import (
    clean,
    load_state as load_strict_state,
    minutes_since_midnight,
    parse_clock_time,
    parse_day,
    rows,
    today_date,
)
from .field_sources import source_records

STATE_FILENAME = "kitchenscheduler.json"
SCHEMA_VERSION = 1
MAX_COOKS = 200
MAX_SLOTS = 2000
MAX_CHECKS = 4000
MAX_NAME = 120
MAX_NOTE = 400
MAX_MEAL = 120
MAX_HEADCOUNT = 2000
MAX_SLOT_MINUTES = 12 * 60
HOT_HOLD_MIN_F = 140.0
COLD_HOLD_MAX_F = 40.0
THREE_STATES: Tuple[str, ...] = ("yes", "no", "unknown")
SERVICE_TYPES: Tuple[str, ...] = ("hot", "cold", "both", "none")

SOURCE_IDS: Tuple[str, ...] = (
    "fsis-community-meals",
    "fsis-food-safety",
    "usda-market-rules",
    "cdc-bleach-safety",
)

LIMITS = (
    "Community Kitchen Scheduler stores owner-entered slots and short food-safety "
    "checks only. It does not inspect the kitchen or food, issue a permit, "
    "replace the local health department, track inventory or take payment. A "
    "saved check does not make food safe. Safe-to-serve is true only when every "
    "required answer is known and in range. Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Cook names, slots, meal notes and safety checks stay on this machine. No "
    "account, cloud service, telemetry, messaging or payment is used. A cook "
    "needs explicit consent and can withdraw it; hidden records are kept."
)

SAFETY = safety_block(
    "community_kitchen_food_safety",
    why=(
        "Cooking for a group makes foodborne illness more likely when food is "
        "held at the wrong temperature, raw and cooked food touch, surfaces are "
        "not cleaned, or a sick person handles food. You cannot see, smell or "
        "taste harmful germs. Local health rules for community meals differ by "
        "place. Cleaning chemicals can also cause burns or poisoning if mixed "
        "or used wrongly."
    ),
    recognize=(
        "A cook with vomiting, diarrhea, fever or jaundice; bare hands touching "
        "ready-to-eat food; raw meat, poultry, eggs or seafood near cooked food; "
        "the same board or plate used for both; hot food below 140 F or cold "
        "food above 40 F; food left out more than 2 hours (1 hour above 90 F); "
        "dirty or crowded work surfaces; no clean water for washing; an "
        "unlabeled cleaner or bleach mixed with another product."
    ),
    safe_procedure=(
        "Plan enough space, refrigeration, cooking equipment and clean water. "
        "Wash hands with soap and warm water for at least 20 seconds before and "
        "after handling food, after the bathroom, and after touching pets. Keep "
        "raw and cooked food separate and use separate boards and utensils. Cook "
        "food to safe internal temperatures and check with a food thermometer. "
        "Keep hot food at 140 F or higher and cold food at 40 F or lower. "
        "Refrigerate or freeze perishable food within 2 hours, or 1 hour when "
        "the temperature is above 90 F. Clean and sanitize surfaces. Use "
        "unscented household bleach by the label and never mix bleach with "
        "ammonia or another cleaner. Ask the local health department about "
        "permit and food-safety rules for a community meal. Do not let a sick "
        "person prepare or serve food."
    ),
    stop_and_get_help=(
        "Call local emergency services for trouble breathing, swelling of the "
        "face or throat, fainting, severe dehydration, confusion or any medical "
        "emergency. Call the local health department or a clinician for "
        "suspected foodborne illness or an outbreak. Do not serve food you think "
        "may be unsafe. If a cleaner or bleach touches skin or eyes, rinse with "
        "running water for 15 to 20 minutes and call Poison Help if needed."
    ),
    source_ids=SOURCE_IDS,
)


class KitchenSchedulerError(ValueError):
    """A plain-language kitchen schedule input problem."""


class KitchenSchedulerRefused(KitchenSchedulerError):
    """An owner action was refused to keep consent, safety or caps honest."""


def _tri_state(value: Any, label: str) -> str:
    text = clean(value, 20).lower()
    if text not in THREE_STATES:
        raise KitchenSchedulerError(f"{label} must be yes, no or unknown")
    return text


def _service_type(value: Any) -> str:
    text = clean(value, 20).lower()
    if text not in SERVICE_TYPES:
        raise KitchenSchedulerError("service must be one of: " + ", ".join(SERVICE_TYPES))
    return text


def _hold_temp(value: Any, label: str) -> Optional[float]:
    if value is None or str(value).strip() == "":
        return None
    temp = finite_number(value, label, error_cls=KitchenSchedulerError)
    if temp < -50 or temp > 300:
        raise KitchenSchedulerError(f"{label} must be between -50 and 300 F")
    return round(temp, 1)


class KitchenScheduler:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {"version": SCHEMA_VERSION, "cooks": [], "slots": [], "checks": []}

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=KitchenSchedulerError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "cooks": rows(state, "cooks"),
            "slots": rows(state, "slots"),
            "checks": rows(state, "checks"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=KitchenSchedulerError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "kitchen-scheduler", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find_cook(self, state: Mapping[str, Any], cook_id: Any) -> Dict[str, Any]:
        ident = clean(cook_id, 60)
        for row in state["cooks"]:
            if row.get("id") == ident:
                return row
        raise KitchenSchedulerError("cook not found: " + (ident or "(missing)"))

    def _find_slot(self, state: Mapping[str, Any], slot_id: Any) -> Dict[str, Any]:
        ident = clean(slot_id, 60)
        for row in state["slots"]:
            if row.get("id") == ident:
                return row
        raise KitchenSchedulerError("slot not found: " + (ident or "(missing)"))

    @staticmethod
    def _cook_view(row: Mapping[str, Any]) -> Dict[str, Any]:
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

    def add_cook(
        self,
        name: Any,
        *,
        role: Any = "",
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        if consent is not True:
            raise KitchenSchedulerRefused(
                "Adding a cook or volunteer needs explicit consent. Add --consent and --consent-by."
            )
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise KitchenSchedulerError("cook name or label cannot be empty")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise KitchenSchedulerError("consent-by is required: name the person who gave consent")
        state = self._load()
        if len(state["cooks"]) >= MAX_COOKS:
            raise KitchenSchedulerRefused("cook list is full; no cooks were deleted")
        row = {
            "id": new_id("cook", [item.get("id") for item in state["cooks"]]),
            "name": clean_name,
            "role": clean(role, 80),
            "note": clean(note, MAX_NOTE),
            "consent": True,
            "consent_by": by,
            "consent_at": self._now(),
            "revoked_at": "",
            "created_at": self._now(),
        }
        state["cooks"].append(row)
        self._save(state)
        self._log("decision", "Kitchen cook consent recorded", clean_name, cook_id=row["id"])
        return {"ok": True, "cook": row, "limits": LIMITS, "privacy_note": PRIVACY_NOTE}

    def list_cooks(self, *, include_revoked: bool = False) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for row in self._load()["cooks"]:
            if row.get("consent") or include_revoked:
                out.append(self._cook_view(row))
        return out

    def revoke_cook(self, cook_id: Any) -> Dict[str, Any]:
        state = self._load()
        row = self._find_cook(state, cook_id)
        if not row.get("consent"):
            raise KitchenSchedulerRefused("that cook consent is already revoked")
        row["consent"] = False
        row["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Kitchen cook consent revoked", "", cook_id=row["id"])
        hidden_slots = sum(1 for slot in state["slots"] if slot.get("cook_id") == row["id"])
        return {
            "ok": True,
            "cook": self._cook_view(row),
            "hidden_slots": hidden_slots,
            "message": "Consent revoked. That cook and their slots are hidden and not deleted.",
        }

    def reconsent_cook(self, cook_id: Any, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        if consent is not True:
            raise KitchenSchedulerRefused("Renewing cook consent needs --consent and --consent-by.")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise KitchenSchedulerError("consent-by is required")
        state = self._load()
        row = self._find_cook(state, cook_id)
        row["consent"] = True
        row["consent_by"] = by
        row["consent_at"] = self._now()
        row["revoked_at"] = ""
        self._save(state)
        self._log("decision", "Kitchen cook consent renewed", "", cook_id=row["id"])
        return {"ok": True, "cook": dict(row)}

    def add_slot(
        self,
        cook_id: Any,
        *,
        on: Any,
        start: Any,
        end: Any,
        meal: Any = "",
        headcount: Any = 1,
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        cook = self._find_cook(state, cook_id)
        if not cook.get("consent"):
            raise KitchenSchedulerRefused("that cook consent is revoked; the slot cannot be added")
        if len(state["slots"]) >= MAX_SLOTS:
            raise KitchenSchedulerRefused("slot list is full; no slots were deleted")
        today = today_date(self.clock)
        day = parse_day(on, "date", KitchenSchedulerError)
        if day < today:
            raise KitchenSchedulerError("slot date cannot be in the past")
        start_text = parse_clock_time(start, "start", KitchenSchedulerError)
        end_text = parse_clock_time(end, "end", KitchenSchedulerError)
        start_min = minutes_since_midnight(start_text, "start", KitchenSchedulerError)
        end_min = minutes_since_midnight(end_text, "end", KitchenSchedulerError)
        if end_min <= start_min:
            raise KitchenSchedulerError("end time must be later than start time on the same day")
        if end_min - start_min > MAX_SLOT_MINUTES:
            raise KitchenSchedulerError("a kitchen slot can be at most 12 hours")
        count = finite_number(headcount, "headcount", error_cls=KitchenSchedulerError)
        if count < 1 or count > MAX_HEADCOUNT or int(count) != count:
            raise KitchenSchedulerError(f"headcount must be a whole number from 1 to {MAX_HEADCOUNT}")
        active_cook_ids = self._visible_cook_ids(state)
        for existing in state["slots"]:
            if existing.get("cook_id") not in active_cook_ids:
                continue
            if existing.get("status") != "scheduled" or existing.get("date") != day.isoformat():
                continue
            e_start = minutes_since_midnight(existing.get("start"), "start", KitchenSchedulerError)
            e_end = minutes_since_midnight(existing.get("end"), "end", KitchenSchedulerError)
            if start_min < e_end and end_min > e_start:
                raise KitchenSchedulerRefused(
                    "that time overlaps another kitchen slot. Choose a different time; nothing was changed."
                )
        row = {
            "id": new_id("slot", [item.get("id") for item in state["slots"]]),
            "cook_id": cook["id"],
            "date": day.isoformat(),
            "start": start_text,
            "end": end_text,
            "meal": clean(meal, MAX_MEAL),
            "headcount": int(count),
            "note": clean(note, MAX_NOTE),
            "status": "scheduled",
            "cancel_reason": "",
            "cancelled_at": "",
            "completed_at": "",
            "created_at": self._now(),
        }
        state["slots"].append(row)
        self._save(state)
        self._log("action", "Community kitchen slot saved", f"{row['date']} {row['start']}-{row['end']}", slot_id=row["id"])
        return {"ok": True, "slot": row, "limits": LIMITS}

    def _visible_cook_ids(self, state: Mapping[str, Any]) -> set:
        return {row.get("id") for row in state["cooks"] if row.get("consent")}

    def list_slots(
        self,
        *,
        on: Any = "",
        cook_id: Any = "",
        include_cancelled: bool = False,
        include_hidden: bool = False,
    ) -> List[Dict[str, Any]]:
        state = self._load()
        active_ids = self._visible_cook_ids(state)
        wanted_day = parse_day(on, "date", KitchenSchedulerError).isoformat() if clean(on, 10) else ""
        wanted_cook = clean(cook_id, 60)
        out: List[Dict[str, Any]] = []
        for row in state["slots"]:
            if wanted_day and row.get("date") != wanted_day:
                continue
            if wanted_cook and row.get("cook_id") != wanted_cook:
                continue
            if not include_cancelled and row.get("status") == "cancelled":
                continue
            visible = row.get("cook_id") in active_ids
            if visible:
                item = dict(row)
                cook = next((c for c in state["cooks"] if c.get("id") == row.get("cook_id")), {})
                item["cook_name"] = cook.get("name", "")
                item["content_hidden"] = False
                out.append(item)
            elif include_hidden:
                out.append(
                    {
                        "id": row.get("id"),
                        "cook_id": row.get("cook_id"),
                        "status": row.get("status"),
                        "content_hidden": True,
                    }
                )
        out.sort(key=lambda row: (str(row.get("date") or ""), str(row.get("start") or ""), str(row.get("id") or "")))
        return out

    def cancel_slot(self, slot_id: Any, *, reason: Any = "") -> Dict[str, Any]:
        state = self._load()
        row = self._find_slot(state, slot_id)
        cook = self._find_cook(state, row.get("cook_id"))
        if not cook.get("consent"):
            raise KitchenSchedulerRefused("that cook consent is revoked; the slot cannot be changed")
        if row.get("status") != "scheduled":
            raise KitchenSchedulerRefused("only a scheduled slot can be cancelled")
        row["status"] = "cancelled"
        row["cancel_reason"] = clean(reason, MAX_NOTE)
        row["cancelled_at"] = self._now()
        self._save(state)
        self._log("decision", "Community kitchen slot cancelled", row["cancel_reason"], slot_id=row["id"])
        return {"ok": True, "slot": row, "message": "Slot cancelled. The record is kept."}

    def add_prep_check(
        self,
        slot_id: Any,
        *,
        service: Any = "both",
        illness: Any = "unknown",
        handwash: Any = "unknown",
        separate: Any = "unknown",
        cleaning: Any = "unknown",
        hot_hold_f: Any = "",
        cold_hold_f: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        slot = self._find_slot(state, slot_id)
        cook = self._find_cook(state, slot.get("cook_id"))
        if not cook.get("consent"):
            raise KitchenSchedulerRefused("that cook consent is revoked; the check cannot be added")
        if slot.get("status") != "scheduled":
            raise KitchenSchedulerRefused("that slot is cancelled or done; no safety check can be added")
        if len(state["checks"]) >= MAX_CHECKS:
            raise KitchenSchedulerRefused("safety check log is full; no checks were deleted")
        service_type = _service_type(service)
        illness_state = _tri_state(illness, "illness")
        handwash_state = _tri_state(handwash, "handwash")
        separate_state = _tri_state(separate, "separate")
        cleaning_state = _tri_state(cleaning, "cleaning")
        hot = _hold_temp(hot_hold_f, "hot-hold-f")
        cold = _hold_temp(cold_hold_f, "cold-hold-f")
        reasons: List[str] = []
        unknown = False
        if illness_state == "yes":
            reasons.append("A cook reported illness. Do not prepare or serve food.")
        elif illness_state == "unknown":
            unknown = True
            reasons.append("Cook illness status is unknown.")
        if handwash_state == "no":
            reasons.append("Handwashing was not done. Wash hands with soap and warm water for 20 seconds.")
        elif handwash_state == "unknown":
            unknown = True
            reasons.append("Handwashing status is unknown.")
        if separate_state == "no":
            reasons.append("Raw and cooked food were not kept separate.")
        elif separate_state == "unknown":
            unknown = True
            reasons.append("Raw and cooked separation is unknown.")
        if cleaning_state == "no":
            reasons.append("Surfaces or utensils were not cleaned.")
        elif cleaning_state == "unknown":
            unknown = True
            reasons.append("Cleaning status is unknown.")
        if service_type in ("hot", "both"):
            if hot is None:
                unknown = True
                reasons.append("Hot-holding temperature is unknown. Check it with a food thermometer.")
            elif hot < HOT_HOLD_MIN_F:
                reasons.append(f"Hot food is below {HOT_HOLD_MIN_F:g} F. Reheat or hold it safely.")
        if service_type in ("cold", "both"):
            if cold is None:
                unknown = True
                reasons.append("Cold-holding temperature is unknown. Check it with a food thermometer.")
            elif cold > COLD_HOLD_MAX_F:
                reasons.append(f"Cold food is above {COLD_HOLD_MAX_F:g} F. Keep it cold or discard it per local rules.")
        safe = not reasons and not unknown
        if safe:
            status = "safe"
        elif unknown and not any(
            text
            for text in reasons
            if "unknown" not in text.lower()
        ):
            status = "unknown"
        else:
            status = "unsafe"
        row = {
            "id": new_id("prep", [item.get("id") for item in state["checks"]]),
            "slot_id": slot["id"],
            "service": service_type,
            "illness": illness_state,
            "handwash": handwash_state,
            "separate": separate_state,
            "cleaning": cleaning_state,
            "hot_hold_f": hot,
            "cold_hold_f": cold,
            "safe_to_serve": safe,
            "status": status,
            "reasons": reasons,
            "note": clean(note, MAX_NOTE),
            "at": self._now(),
        }
        state["checks"].append(row)
        self._save(state)
        if status == "unsafe":
            self._log("alert", "Community kitchen check is unsafe", "; ".join(reasons), slot_id=slot["id"], check_id=row["id"])
        else:
            self._log("observation", "Community kitchen check recorded", status, slot_id=slot["id"], check_id=row["id"])
        return {
            "ok": True,
            "check": row,
            "stop_line": status == "unsafe",
            "message": (
                "Do not serve yet. Fix each listed problem and run a new check."
                if status == "unsafe"
                else (
                    "Some answers are unknown. Safe-to-serve stays false until every required answer is known."
                    if status == "unknown"
                    else "Every required check passed. This is a local record, not an inspection."
                )
            ),
            "limits": LIMITS,
        }

    def list_checks(self, *, slot_id: Any = "", include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        active_slots = {row.get("id") for row in state["slots"] if row.get("cook_id") in self._visible_cook_ids(state)}
        wanted = clean(slot_id, 60)
        out: List[Dict[str, Any]] = []
        for row in state["checks"]:
            if wanted and row.get("slot_id") != wanted:
                continue
            if row.get("slot_id") in active_slots:
                item = dict(row)
                item["content_hidden"] = False
                out.append(item)
            elif include_hidden:
                out.append({"id": row.get("id"), "slot_id": row.get("slot_id"), "content_hidden": True})
        return out

    def complete_slot(self, slot_id: Any, *, note: Any = "") -> Dict[str, Any]:
        state = self._load()
        slot = self._find_slot(state, slot_id)
        cook = self._find_cook(state, slot.get("cook_id"))
        if not cook.get("consent"):
            raise KitchenSchedulerRefused("that cook consent is revoked; the slot cannot be changed")
        if slot.get("status") != "scheduled":
            raise KitchenSchedulerRefused("only a scheduled slot can be marked done")
        checks = [row for row in state["checks"] if row.get("slot_id") == slot["id"]]
        if not checks:
            raise KitchenSchedulerRefused(
                "record a food-safety prep check with prep-add before marking the slot done"
            )
        latest = checks[-1]
        if latest.get("safe_to_serve") is not True:
            raise KitchenSchedulerRefused(
                "the latest food-safety check is not safe to serve. Fix the problem and run a new check."
            )
        slot["status"] = "done"
        slot["completed_at"] = self._now()
        slot["completion_note"] = clean(note, MAX_NOTE)
        self._save(state)
        self._log("decision", "Community kitchen slot done", f"{slot['date']} {slot['start']}-{slot['end']}", slot_id=slot["id"])
        return {
            "ok": True,
            "slot": slot,
            "message": "Slot marked done. The check and slot history are kept.",
        }

    def status(self) -> Dict[str, Any]:
        state = self._load()
        today = today_date(self.clock)
        active_cooks = [row for row in state["cooks"] if row.get("consent")]
        active_ids = {row.get("id") for row in active_cooks}
        visible_slots = [row for row in state["slots"] if row.get("cook_id") in active_ids]
        scheduled = [row for row in visible_slots if row.get("status") == "scheduled"]
        next_slots = [
            row
            for row in scheduled
            if str(row.get("date") or "") >= today.isoformat()
        ]
        next_slots.sort(key=lambda row: (str(row.get("date") or ""), str(row.get("start") or "")))
        overlap_warnings: List[str] = []
        for index, first in enumerate(scheduled):
            for second in scheduled[index + 1 :]:
                if first.get("date") != second.get("date"):
                    continue
                try:
                    first_start = minutes_since_midnight(first.get("start"), "start", KitchenSchedulerError)
                    first_end = minutes_since_midnight(first.get("end"), "end", KitchenSchedulerError)
                    second_start = minutes_since_midnight(second.get("start"), "start", KitchenSchedulerError)
                    second_end = minutes_since_midnight(second.get("end"), "end", KitchenSchedulerError)
                except KitchenSchedulerError:
                    continue
                if first_start < second_end and second_start < first_end:
                    overlap_warnings.append(
                        f"{first.get('date')} {first.get('start')}-{first.get('end')} overlaps "
                        f"{second.get('start')}-{second.get('end')}; resolve the schedule before cooking."
                    )
        return {
            "ok": True,
            "today": today.isoformat(),
            "cook_count": len(active_cooks),
            "revoked_cook_count": len(state["cooks"]) - len(active_cooks),
            "scheduled_slot_count": len(scheduled),
            "cancelled_slot_count": sum(1 for row in visible_slots if row.get("status") == "cancelled"),
            "done_slot_count": sum(1 for row in visible_slots if row.get("status") == "done"),
            "hidden_slot_count": sum(1 for row in state["slots"] if row.get("cook_id") not in active_ids),
            "next_slots": next_slots[:10],
            "overlap_warnings": overlap_warnings,
            "safety_check_count": len(self.list_checks()),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_slots(self, slots: List[Dict[str, Any]]) -> str:
        lines = ["Community Kitchen Scheduler (no money, no inventory, not an inspection)"]
        if not slots:
            lines.append("No kitchen slots are visible.")
        for row in slots:
            if row.get("content_hidden"):
                lines.append(f"- {row.get('id')}  hidden (cook consent revoked)")
                continue
            lines.append(
                f"- {row.get('id')}  {row.get('date')} {row.get('start')}-{row.get('end')}  "
                f"{row.get('cook_name')}  {row.get('meal') or 'meal not named'}  "
                f"headcount {row.get('headcount')}  status={row.get('status')}"
            )
            if row.get("cancel_reason"):
                lines.append("  Cancel reason: " + str(row.get("cancel_reason")))
        lines.append(LIMITS)
        return "\n".join(lines)

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Community Kitchen Scheduler",
            f"Cooks with consent: {data.get('cook_count', 0)}  Scheduled slots: {data.get('scheduled_slot_count', 0)}  "
            f"Done: {data.get('done_slot_count', 0)}  Cancelled: {data.get('cancelled_slot_count', 0)}",
        ]
        for row in data.get("next_slots") or []:
            lines.append(
                f"- {row.get('id')}  {row.get('date')} {row.get('start')}-{row.get('end')}  "
                f"{row.get('meal') or 'meal not named'}  headcount {row.get('headcount')}"
            )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "cook-add",
            "cook-list",
            "cook-revoke",
            "cook-reconsent",
            "slot-add",
            "slot-list",
            "slot-cancel",
            "slot-done",
            "prep-add",
            "prep-list",
            "status",
            "safety",
            "sources",
        ],
        help="cook-add, cook-list, cook-revoke, cook-reconsent, slot-add, slot-list, slot-cancel, slot-done, prep-add, prep-list, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="cook name/id or slot id")
    parser.add_argument("--cook", default="", help="cook id")
    parser.add_argument("--slot", default="", help="slot id")
    parser.add_argument("--name", default="", help="cook-add: cook name or label")
    parser.add_argument("--role", default="", help="cook-add: role label")
    parser.add_argument("--consent", action="store_true", help="explicit consent for a cook")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--on", default="", help="slot-add or slot-list: date YYYY-MM-DD")
    parser.add_argument("--start", default="", help="slot-add: start time HH:MM")
    parser.add_argument("--end", default="", help="slot-add: end time HH:MM")
    parser.add_argument("--meal", default="", help="slot-add: meal or purpose")
    parser.add_argument("--headcount", default="1", help="slot-add: planned number of people")
    parser.add_argument("--reason", default="", help="slot-cancel: reason")
    parser.add_argument("--service", default="both", help="prep-add: " + ", ".join(SERVICE_TYPES))
    parser.add_argument("--illness", default="unknown", help="prep-add: yes, no or unknown")
    parser.add_argument("--handwash", default="unknown", help="prep-add: yes, no or unknown")
    parser.add_argument("--separate", default="unknown", help="prep-add: yes, no or unknown")
    parser.add_argument("--cleaning", default="unknown", help="prep-add: yes, no or unknown")
    parser.add_argument("--hot-hold-f", dest="hot_hold_f", default="", help="prep-add: hot-holding temperature in F")
    parser.add_argument("--cold-hold-f", dest="cold_hold_f", default="", help="prep-add: cold-holding temperature in F")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--all", dest="include_all", action="store_true", help="list: include hidden or cancelled records")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    scheduler = KitchenScheduler(workspace)
    try:
        if action == "cook-add":
            result = scheduler.add_cook(
                str(getattr(args, "name", "") or "").strip() or value,
                role=getattr(args, "role", ""),
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["cook"]
                print(f"Added cook {row['id']}  {row['name']}  consent by {row['consent_by']}")
            return 0
        if action == "cook-list":
            list_rows = scheduler.list_cooks(include_revoked=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "cooks": list_rows})
            elif not list_rows:
                print("No cooks with active consent are saved.")
            else:
                for row in list_rows:
                    if row.get("consent"):
                        print(f"{row['id']}  {row['name']}  role={row.get('role') or 'not set'}")
                    else:
                        print(f"{row['id']}  hidden (consent revoked)")
            return 0
        if action == "cook-revoke":
            ident = str(getattr(args, "cook", "") or "").strip() or value
            result = scheduler.revoke_cook(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "cook-reconsent":
            ident = str(getattr(args, "cook", "") or "").strip() or value
            result = scheduler.reconsent_cook(
                ident,
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for cook " + str(result["cook"]["id"]))
            return 0
        if action == "slot-add":
            ident = str(getattr(args, "cook", "") or "").strip() or value
            result = scheduler.add_slot(
                ident,
                on=getattr(args, "on", ""),
                start=getattr(args, "start", ""),
                end=getattr(args, "end", ""),
                meal=getattr(args, "meal", ""),
                headcount=getattr(args, "headcount", "1"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["slot"]
                print(f"Scheduled {row['id']}  {row['date']} {row['start']}-{row['end']}  headcount {row['headcount']}")
            return 0
        if action == "slot-list":
            list_rows = scheduler.list_slots(
                on=getattr(args, "on", ""),
                cook_id=str(getattr(args, "cook", "") or "").strip(),
                include_cancelled=bool(getattr(args, "include_all", False)),
                include_hidden=bool(getattr(args, "include_all", False)),
            )
            if as_json:
                print_json({"ok": True, "slots": list_rows})
            else:
                print(scheduler.format_slots(list_rows))
            return 0
        if action == "slot-cancel":
            ident = str(getattr(args, "slot", "") or "").strip() or value
            result = scheduler.cancel_slot(ident, reason=getattr(args, "reason", "") or getattr(args, "note", ""))
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "slot-done":
            ident = str(getattr(args, "slot", "") or "").strip() or value
            result = scheduler.complete_slot(ident, note=getattr(args, "note", ""))
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "prep-add":
            ident = str(getattr(args, "slot", "") or "").strip() or value
            result = scheduler.add_prep_check(
                ident,
                service=getattr(args, "service", "both"),
                illness=getattr(args, "illness", "unknown"),
                handwash=getattr(args, "handwash", "unknown"),
                separate=getattr(args, "separate", "unknown"),
                cleaning=getattr(args, "cleaning", "unknown"),
                hot_hold_f=getattr(args, "hot_hold_f", ""),
                cold_hold_f=getattr(args, "cold_hold_f", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["check"]
                print(f"Recorded check {row['id']}  status={row['status']}  safe_to_serve={row['safe_to_serve']}")
                print(result["message"])
                for reason in row.get("reasons") or []:
                    print("STOP: " + reason)
            return 0
        if action == "prep-list":
            ident = str(getattr(args, "slot", "") or "").strip()
            list_rows = scheduler.list_checks(slot_id=ident, include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "checks": list_rows})
            elif not list_rows:
                print("No food-safety checks are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (cook consent revoked)")
                    else:
                        print(f"{row['id']}  {row['at']}  {row['status']}  safe_to_serve={row['safe_to_serve']}")
            return 0
        if action == "status":
            data = scheduler.status()
            if as_json:
                print_json(data)
            else:
                print(scheduler.format_status(data))
            return 0
        if action == "safety":
            block = scheduler.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = scheduler.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Community Kitchen Scheduler could not finish", "unknown action", as_json)
        return 2
    except KitchenSchedulerError as exc:
        fail("Community Kitchen Scheduler could not finish", str(exc), as_json, refused=isinstance(exc, KitchenSchedulerRefused))
        return 1 if isinstance(exc, KitchenSchedulerRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Community Kitchen Scheduler could not finish", str(exc), as_json)
        return 2


__all__ = [
    "COLD_HOLD_MAX_F",
    "HOT_HOLD_MIN_F",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SERVICE_TYPES",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "KitchenScheduler",
    "KitchenSchedulerError",
    "KitchenSchedulerRefused",
    "add_arguments",
    "handle_cli",
]
