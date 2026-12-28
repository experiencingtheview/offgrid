"""Lightning Safety Coach: owner-logged thunder and lightning countdown.

The coach reads owner observations only.  It has no radar, lightning detector,
forecast feed or network call.  After a logged thunder or lightning sighting it
counts 30 minutes from the last event, the NWS waiting rule.  With no logged
storm it never shows an all-clear.  A shelter plan needs explicit consent and
can be hidden by revoking it; plan versions and observations are kept.
"""

from __future__ import annotations

import argparse
import math
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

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
    parse_stamp,
    reject_location_text,
    rows,
)
from .field_sources import source_records

STATE_FILENAME = "lightning.json"
SCHEMA_VERSION = 1
MAX_OBSERVATIONS = 4000
MAX_PLANS = 200
MAX_NAME = 120
MAX_NOTE = 400
CLEAR_WAIT_MINUTES = 30
CLEAR_WAIT_SECONDS = CLEAR_WAIT_MINUTES * 60

SOURCE_IDS: Tuple[str, ...] = (
    "nws-lightning-tips",
    "nws-lightning-overview",
    "nws-lightning-indoors",
    "medlineplus-cpr",
)

LIMITS = (
    "Lightning Safety Coach is an owner-log notebook with a 30-minute wait "
    "timer from the last logged thunder or lightning. It has no radar, "
    "lightning detector, weather forecast or network feed, and it cannot see "
    "or hear a storm. A countdown is not an official all-clear. Always check "
    "local NWS warnings, watches and forecasts and go indoors when thunder "
    "roars. Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Storm times, notes and shelter labels stay on this machine. No account, "
    "cloud service, telemetry, GPS or location sharing is used. A shelter plan "
    "needs explicit consent and can be hidden by revoking it; no plan is ever "
    "deleted."
)

SAFETY = safety_block(
    "lightning_safety_and_30_minute_wait",
    why=(
        "Lightning can kill or cause lasting injury. No place outside is safe "
        "when thunderstorms are in the area. If you can hear thunder, lightning "
        "is close enough to strike you. Lightning can travel through plumbing, "
        "wiring, corded phones and metal, so a porch, carport, picnic shelter or "
        "open garage is not safe shelter."
    ),
    recognize=(
        "Thunder at any distance; visible lightning; a dark storm cloud, sudden "
        "strong wind or heavy rain; an outdoor activity far from a sturdy "
        "building; a plan to shelter under a lone tree, in a dugout, carport, "
        "picnic shelter or small shed; someone using a corded phone, plumbing or "
        "electrical equipment during a storm; going back outside before 30 "
        "minutes have passed since the last thunder."
    ),
    safe_procedure=(
        "When thunder roars, go indoors. Move to a substantial building with "
        "electricity and plumbing, or an enclosed metal-topped vehicle with the "
        "windows up. Stay there at least 30 minutes after the last thunder or "
        "lightning before going outside again. Indoors, stay off corded phones, "
        "avoid computers and electrical equipment, do not shower, bathe, wash "
        "dishes or use sinks, and stay away from windows, doors, porches and "
        "concrete walls or floors. Unplug electrical equipment before a storm "
        "arrives if it is safe to do so; do not touch it during the storm. "
        "Outdoors with no shelter, get away from elevated ground, isolated "
        "trees, water, metal fences, power lines and open spaces. Never lie "
        "flat on the ground. If thunder or lightning returns, restart the "
        "30-minute wait."
    ),
    stop_and_get_help=(
        "Call local emergency services now for a lightning strike, trouble "
        "breathing, chest pain, a seizure, loss of consciousness or any medical "
        "emergency. Follow dispatcher instructions. Move to a safe shelter if it "
        "is safe to do so; do not delay emergency care. Start CPR if trained "
        "and the dispatcher directs you."
    ),
    source_ids=SOURCE_IDS,
)


class LightningCoachError(ValueError):
    """A plain-language lightning coach input problem."""


class LightningCoachRefused(LightningCoachError):
    """An owner action was refused to keep consent, safety or caps honest."""


def _flag(value: Any, label: str) -> bool:
    text = clean(value, 20).lower()
    if text in ("yes", "y", "true", "1"):
        return True
    if text in ("no", "n", "false", "0", ""):
        return False
    raise LightningCoachError(f"{label} must be yes or no")


class LightningCoach:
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
        return {"version": SCHEMA_VERSION, "plans": [], "observations": []}

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=LightningCoachError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "plans": rows(state, "plans"),
            "observations": rows(state, "observations"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=LightningCoachError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "lightning", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    @staticmethod
    def _plan_view(row: Mapping[str, Any]) -> Dict[str, Any]:
        if row.get("consent") and row.get("active"):
            item = dict(row)
            item["content_hidden"] = False
            return item
        return {
            "id": row.get("id"),
            "active": False,
            "consent": bool(row.get("consent")),
            "consent_at": row.get("consent_at", ""),
            "revoked_at": row.get("revoked_at", ""),
            "superseded_at": row.get("superseded_at", ""),
            "content_hidden": True,
        }

    def _current_plan(self, state: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        for row in reversed(state["plans"]):
            if row.get("consent") and row.get("active"):
                return row
        return None

    def plan_set(
        self,
        shelter: Any,
        *,
        alternate: Any = "",
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        if consent is not True:
            raise LightningCoachRefused(
                "Saving a shelter plan needs explicit consent. Add --consent and --consent-by."
            )
        clean_shelter = reject_location_text(shelter, "shelter", LightningCoachError)
        if not clean_shelter:
            raise LightningCoachError("shelter name or label cannot be empty")
        clean_alt = reject_location_text(alternate, "alternate", LightningCoachError)
        clean_note = reject_location_text(note, "note", LightningCoachError)
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise LightningCoachError("consent-by is required: name the person who gave consent")
        state = self._load()
        if len(state["plans"]) >= MAX_PLANS:
            raise LightningCoachRefused("plan history is full; no plans were deleted")
        for row in state["plans"]:
            if row.get("active"):
                row["active"] = False
                row["superseded_at"] = self._now()
        row = {
            "id": new_id("plan", [item.get("id") for item in state["plans"]]),
            "shelter": clean_shelter,
            "alternate": clean_alt,
            "note": clean_note,
            "consent": True,
            "consent_by": by,
            "consent_at": self._now(),
            "revoked_at": "",
            "superseded_at": "",
            "active": True,
            "created_at": self._now(),
        }
        state["plans"].append(row)
        self._save(state)
        self._log("decision", "Lightning shelter plan saved", "", plan_id=row["id"])
        return {
            "ok": True,
            "plan": row,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def list_plans(self, *, include_hidden: bool = False) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for row in self._load()["plans"]:
            if row.get("consent") and row.get("active"):
                out.append(self._plan_view(row))
            elif include_hidden:
                out.append(self._plan_view(row))
        return out

    def plan_revoke(self) -> Dict[str, Any]:
        state = self._load()
        current = self._current_plan(state)
        if current is None:
            raise LightningCoachRefused("no active shelter plan is saved; nothing was changed")
        current["consent"] = False
        current["active"] = False
        current["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Lightning shelter plan consent revoked", "", plan_id=current["id"])
        return {
            "ok": True,
            "plan": self._plan_view(current),
            "message": "Consent revoked. The shelter plan is hidden and not deleted.",
            "limits": LIMITS,
        }

    def plan_reconsent(self, *, plan_id: Any = "", consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        if consent is not True:
            raise LightningCoachRefused("Renewing plan consent needs --consent and --consent-by.")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise LightningCoachError("consent-by is required")
        state = self._load()
        target: Optional[Dict[str, Any]] = None
        if clean(plan_id, 60):
            ident = clean(plan_id, 60)
            target = next((row for row in state["plans"] if row.get("id") == ident), None)
            if target is None:
                raise LightningCoachError("plan not found: " + ident)
        elif state["plans"]:
            target = state["plans"][-1]
        if target is None:
            raise LightningCoachError("no shelter plan is saved")
        if target.get("consent") and target.get("active"):
            raise LightningCoachRefused("that shelter plan consent is already active")
        for row in state["plans"]:
            if row is not target and row.get("active"):
                row["active"] = False
                row["superseded_at"] = self._now()
        target["consent"] = True
        target["consent_by"] = by
        target["consent_at"] = self._now()
        target["revoked_at"] = ""
        target["superseded_at"] = ""
        target["active"] = True
        self._save(state)
        self._log("decision", "Lightning shelter plan consent renewed", "", plan_id=target["id"])
        return {"ok": True, "plan": target}

    def observe(
        self,
        *,
        heard: Any = "no",
        seen: Any = "no",
        at: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        heard_flag = _flag(heard, "heard")
        seen_flag = _flag(seen, "seen")
        now_seconds = self._now_seconds()
        at_seconds, at_stamp = parse_stamp(at, "at", LightningCoachError, default_seconds=now_seconds)
        if at_seconds > now_seconds + 60:
            raise LightningCoachError("observation time cannot be in the future")
        clean_note = reject_location_text(note, "note", LightningCoachError)
        state = self._load()
        if len(state["observations"]) >= MAX_OBSERVATIONS:
            raise LightningCoachRefused("observation log is full; no observations were deleted")
        is_storm = heard_flag or seen_flag
        row = {
            "id": new_id("obs", [item.get("id") for item in state["observations"]]),
            "at": at_stamp,
            "heard_thunder": heard_flag,
            "saw_lightning": seen_flag,
            "storm_logged": is_storm,
            "note": clean_note,
            "created_at": self._now(),
        }
        state["observations"].append(row)
        self._save(state)
        if is_storm:
            self._log("alert", "Thunder or lightning logged", "Go indoors and wait 30 minutes after the last thunder.", observation_id=row["id"])
        else:
            self._log("observation", "No thunder or lightning logged", "This is not an all-clear.", observation_id=row["id"])
        return {
            "ok": True,
            "observation": row,
            "clear_wait_minutes": CLEAR_WAIT_MINUTES,
            "message": (
                "Thunder or lightning logged. Go indoors now and start the 30-minute wait from this time."
                if is_storm
                else "No thunder or lightning was logged. This is not an all-clear; check local weather."
            ),
            "limits": LIMITS,
        }

    def list_observations(self, *, limit: int = 50) -> List[Dict[str, Any]]:
        parsed: List[Tuple[float, int, Dict[str, Any]]] = []
        for index, row in enumerate(self._load()["observations"]):
            try:
                seconds, _stamp = parse_stamp(row.get("at"), "at", LightningCoachError)
            except LightningCoachError:
                seconds = 0.0
            parsed.append((seconds, index, dict(row)))
        parsed.sort(key=lambda item: (item[0], item[1]), reverse=True)
        count = max(1, min(int(limit or 50), 200))
        return [item[2] for item in parsed[:count]]

    def status(self, *, at: Any = "") -> Dict[str, Any]:
        state = self._load()
        now_seconds = self._now_seconds()
        at_seconds, at_stamp = parse_stamp(at, "at", LightningCoachError, default_seconds=now_seconds)
        storm_times: List[float] = []
        for row in state["observations"]:
            if not row.get("storm_logged"):
                continue
            try:
                seconds, _stamp = parse_stamp(row.get("at"), "at", LightningCoachError)
            except LightningCoachError:
                continue
            if seconds > at_seconds:
                continue
            storm_times.append(seconds)
        last_storm = max(storm_times) if storm_times else None
        clear_at_seconds = last_storm + CLEAR_WAIT_SECONDS if last_storm is not None else None
        clear_at = ""
        minutes_remaining: Optional[int] = None
        wait_complete = False
        if clear_at_seconds is not None:
            clear_at = stamp_from_seconds(clear_at_seconds)
            if at_seconds >= clear_at_seconds:
                wait_complete = True
                minutes_remaining = 0
            else:
                minutes_remaining = int(math.ceil((clear_at_seconds - at_seconds) / 60.0))
        if last_storm is None:
            state_name = "no_observations"
            guidance = "No thunder or lightning is logged. This is not an all-clear. Check local weather and keep a safe shelter in mind."
            go_indoors = False
        elif not wait_complete:
            state_name = "shelter"
            guidance = f"Stay in a safe shelter for about {minutes_remaining} more minute(s) after the last thunder."
            go_indoors = True
        else:
            state_name = "clear_after_wait"
            guidance = (
                "Thirty minutes have passed since the last logged thunder or lightning. "
                "Check local weather; if thunder or lightning returns, go back indoors and restart the wait."
            )
            go_indoors = False
        current = self._current_plan(state)
        plan_view = self._plan_view(current) if current is not None else None
        hidden_plans = sum(1 for row in state["plans"] if not (row.get("consent") and row.get("active")))
        return {
            "ok": True,
            "state": state_name,
            "at": at_stamp,
            "last_storm_at": stamp_from_seconds(last_storm) if last_storm is not None else "",
            "clear_at": clear_at,
            "clear_wait_minutes": CLEAR_WAIT_MINUTES,
            "minutes_remaining": minutes_remaining,
            "wait_complete": wait_complete,
            "clear_after_last_thunder": bool(wait_complete and last_storm is not None),
            "official_all_clear": False,
            "go_indoors_now": go_indoors,
            "guidance": guidance,
            "plan": plan_view,
            "plan_visible": plan_view is not None,
            "hidden_plan_count": hidden_plans,
            "observation_count": len(state["observations"]),
            "storm_observation_count": len(storm_times),
            "recent_observations": self.list_observations(limit=10),
            "radar_or_sensor": False,
            "official_forecast": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Lightning Safety Coach (owner log only; no radar or official forecast)",
            f"State: {data.get('state')}  At: {data.get('at')}  Minutes remaining: {data.get('minutes_remaining')}",
            str(data.get("guidance") or ""),
        ]
        if data.get("last_storm_at"):
            lines.append(f"Last logged thunder or lightning: {data.get('last_storm_at')}  Clear after: {data.get('clear_at')}")
        plan = data.get("plan")
        if isinstance(plan, Mapping) and plan.get("consent") and plan.get("active"):
            alt = f"  Alternate: {plan.get('alternate')}" if plan.get("alternate") else ""
            lines.append(f"Shelter plan: {plan.get('shelter')}{alt}")
        else:
            lines.append("Shelter plan: none visible (or consent revoked).")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def stamp_from_seconds(seconds: float) -> str:
    from .private_state import iso_stamp

    return iso_stamp(seconds)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "observe",
            "observe-list",
            "plan-set",
            "plan-list",
            "plan-revoke",
            "plan-reconsent",
            "status",
            "safety",
            "sources",
        ],
        help="observe, observe-list, plan-set, plan-list, plan-revoke, plan-reconsent, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="unused")
    parser.add_argument("--heard", default="no", help="observe: heard thunder yes or no")
    parser.add_argument("--seen", default="no", help="observe: saw lightning yes or no")
    parser.add_argument("--at", default="", help="observe or status: ISO UTC time (default now)")
    parser.add_argument("--shelter", default="", help="plan-set: safe shelter label")
    parser.add_argument("--alternate", default="", help="plan-set: alternate shelter label")
    parser.add_argument("--plan", default="", help="plan-reconsent: plan id (default latest)")
    parser.add_argument("--consent", action="store_true", help="explicit consent to save a plan")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--all", dest="include_all", action="store_true", help="plan-list: include hidden or older plans")
    parser.add_argument("--limit", default="50", help="observe-list: number of rows (1 to 200)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    coach = LightningCoach(workspace)
    try:
        if action == "observe":
            result = coach.observe(
                heard=getattr(args, "heard", "no"),
                seen=getattr(args, "seen", "no"),
                at=getattr(args, "at", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["observation"]
                print(f"Logged {row['id']} at {row['at']}  heard={row['heard_thunder']}  seen={row['saw_lightning']}")
                print(result["message"])
            return 0
        if action == "observe-list":
            list_rows = coach.list_observations(limit=int(str(getattr(args, "limit", "50") or "50")))
            if as_json:
                print_json({"ok": True, "observations": list_rows})
            elif not list_rows:
                print("No lightning observations are saved.")
            else:
                for row in list_rows:
                    print(
                        f"{row['id']}  {row['at']}  heard={row['heard_thunder']}  "
                        f"seen={row['saw_lightning']}  storm={row['storm_logged']}  {row.get('note', '')}".rstrip()
                    )
            return 0
        if action == "plan-set":
            result = coach.plan_set(
                getattr(args, "shelter", ""),
                alternate=getattr(args, "alternate", ""),
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["plan"]
                print(f"Saved shelter plan {row['id']}  shelter={row['shelter']}  consent by {row['consent_by']}")
            return 0
        if action == "plan-list":
            list_rows = coach.list_plans(include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "plans": list_rows})
            elif not list_rows:
                print("No active shelter plan is visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row['id']}  hidden or superseded (consent={row.get('consent')})")
                    else:
                        alt = f"  alternate={row.get('alternate')}" if row.get("alternate") else ""
                        print(f"{row['id']}  {row['shelter']}{alt}")
            return 0
        if action == "plan-revoke":
            result = coach.plan_revoke()
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "plan-reconsent":
            result = coach.plan_reconsent(
                plan_id=getattr(args, "plan", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for shelter plan " + str(result["plan"]["id"]))
            return 0
        if action == "status":
            data = coach.status(at=getattr(args, "at", ""))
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
        fail("Lightning Safety Coach could not finish", "unknown action", as_json)
        return 2
    except LightningCoachError as exc:
        fail("Lightning Safety Coach could not finish", str(exc), as_json, refused=isinstance(exc, LightningCoachRefused))
        return 1 if isinstance(exc, LightningCoachRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Lightning Safety Coach could not finish", str(exc), as_json)
        return 2


__all__ = [
    "CLEAR_WAIT_MINUTES",
    "CLEAR_WAIT_SECONDS",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "LightningCoach",
    "LightningCoachError",
    "LightningCoachRefused",
    "add_arguments",
    "handle_cli",
]
