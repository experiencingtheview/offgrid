"""Wildfire Smoke Guardian: a local clean-room plan and owner smoke log.

This tool stores a household smoke plan, owner-entered AQI or smoke
observations and plain guidance.  It has no live air-quality, weather, fire or
evacuation feed, no GPS or location lookup, and gives no medical diagnosis.
The plan can include health needs, so it needs explicit consent; revoking
consent hides the plan and observations and keeps them stored.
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
    reject_contact_text,
    renew_consent,
    require_consent,
    rows,
)
from .field_sources import source_records

STATE_FILENAME = "smokeguardian.json"
SCHEMA_VERSION = 1
MAX_PLANS = 100
MAX_OBSERVATIONS = 2000
MAX_NAME = 120
MAX_NOTE = 400
MAX_PLAN_TEXT = 500
FILTER_CHOICES: Tuple[str, ...] = ("yes", "no", "unknown")
SMOKE_LEVELS: Tuple[str, ...] = ("none", "light", "heavy", "unknown")
SYMPTOMS: Tuple[str, ...] = ("none", "mild", "breathing-trouble")

SOURCE_IDS: Tuple[str, ...] = (
    "cdc-wildfire-smoke",
    "cdc-wildfire-chronic",
    "ready-wildfires",
    "airnow-aqi-basics",
)

LIMITS = (
    "Wildfire Smoke Guardian is a local plan and owner-entry notebook only. It "
    "has no live air-quality, weather, wildfire, smoke-sensor or evacuation "
    "feed, no location lookup and no medical diagnosis. It cannot tell you "
    "whether it is safe to go outside or to stay. Always follow local "
    "emergency management officials and evacuation orders. AQI entries and "
    "health notes are what the owner entered, not live measurements or medical "
    "records. Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Household health needs, clean-room notes, evacuation notes and smoke "
    "observations stay on this machine. No account, cloud service, telemetry, "
    "GPS, address lookup or location sharing is used. Do not enter a street "
    "address, phone number, email address or web link. The plan needs explicit "
    "consent and can be hidden by revoking it; hidden records are kept."
)

SAFETY = safety_block(
    "wildfire_smoke_breathing_and_evacuation",
    why=(
        "Wildfire smoke is a mix of gases and fine particles that irritates the "
        "eyes, nose, throat and lungs and can make it hard to breathe. Children, "
        "older adults, pregnant people and people with asthma, COPD, heart "
        "disease or other chronic conditions are at higher risk. Smoke can "
        "travel far from the fire, and conditions can change fast. A local "
        "notebook cannot see the fire, the air or your health."
    ),
    recognize=(
        "Smoke, ash or hazy air; a headache, stinging eyes, runny nose, "
        "scratchy throat, cough, wheeze or fast heartbeat; chest pain, severe "
        "trouble breathing, confusion, fainting or a child who will not eat or "
        "drink; an evacuation warning or order; a change in wind or weather; a "
        "home with no closed-off room or filter; a person with asthma or another "
        "chronic condition whose symptoms get worse."
    ),
    safe_procedure=(
        "Check local air quality and weather, and follow local emergency "
        "management instructions and evacuation orders. If smoke is heavy or "
        "officials tell you to stay inside, close windows and doors and choose "
        "a room that can be closed off from outside air. Use a portable air "
        "cleaner or a filter in that clean room if you have one. Follow your "
        "clinician's advice and asthma action plan. If you must go outdoors "
        "during smoke, wear a NIOSH-approved respirator such as an N95 that "
        "fits closely. Do not rely on a surgical mask, bandana or wet cloth. "
        "Think about evacuating if you have trouble breathing or symptoms do "
        "not get better. Keep medicines and a family communication plan ready."
    ),
    stop_and_get_help=(
        "Call local emergency services now for severe trouble breathing, chest "
        "pain, confusion, fainting or someone who cannot wake. Follow an "
        "evacuation order immediately and do not wait for this tool. If you "
        "are trapped or in danger from fire, call local emergency services and "
        "follow dispatcher instructions. Stop any plan that feels unsafe."
    ),
    source_ids=SOURCE_IDS,
)


class SmokeGuardianError(ValueError):
    """A plain-language smoke planner input problem."""


class SmokeGuardianRefused(SmokeGuardianError):
    """An owner action was refused to keep consent, safety or caps honest."""


def _choice(value: Any, allowed: Tuple[str, ...], label: str) -> str:
    text = clean(value, 40).lower().replace("_", "-").replace(" ", "-")
    if text not in allowed:
        raise SmokeGuardianError(f"{label} must be one of: " + ", ".join(allowed))
    return text


def _text(value: Any, label: str, limit: int) -> str:
    try:
        return reject_contact_text(value, label, SmokeGuardianError, limit=limit)
    except SmokeGuardianError:
        raise
    except ValueError as exc:
        raise SmokeGuardianError(str(exc)) from None


def _aqi_band(aqi: float) -> str:
    if aqi <= 50:
        return "Good"
    if aqi <= 100:
        return "Moderate"
    if aqi <= 150:
        return "Unhealthy for Sensitive Groups"
    if aqi <= 200:
        return "Unhealthy"
    if aqi <= 300:
        return "Very Unhealthy"
    return "Hazardous"


class WildfireSmokeGuardian:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "consent": default_consent(),
            "plans": [],
            "observations": [],
        }

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=SmokeGuardianError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "consent": load_consent(state, SmokeGuardianError),
            "plans": rows(state, "plans"),
            "observations": rows(state, "observations"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=SmokeGuardianError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "smoke-guardian", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    @staticmethod
    def _find_plan(state: Mapping[str, Any], plan_id: Any) -> Dict[str, Any]:
        ident = clean(plan_id, 60)
        for row in state["plans"]:
            if row.get("id") == ident:
                return row
        raise SmokeGuardianError("smoke plan not found: " + (ident or "(missing)"))

    @staticmethod
    def _find_observation(state: Mapping[str, Any], observation_id: Any) -> Dict[str, Any]:
        ident = clean(observation_id, 60)
        for row in state["observations"]:
            if row.get("id") == ident:
                return row
        raise SmokeGuardianError("smoke observation not found: " + (ident or "(missing)"))

    @staticmethod
    def _active_plan(state: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        for row in reversed(state["plans"]):
            if row.get("active"):
                return row
        return None

    def _alerts(
        self,
        aqi: float,
        smoke: str,
        symptoms: str,
        band: str,
    ) -> List[Dict[str, Any]]:
        alerts: List[Dict[str, Any]] = []
        if symptoms == "breathing-trouble":
            alerts.append(
                {
                    "type": "breathing_trouble",
                    "level": "critical",
                    "message": (
                        "Trouble breathing is recorded. Follow local emergency "
                        "services advice and get medical help now. Call emergency "
                        "services for severe trouble breathing, chest pain or "
                        "confusion. This tool cannot check your health."
                    ),
                    "stop_and_get_help": SAFETY["stop_and_get_help"],
                }
            )
        if smoke == "heavy":
            alerts.append(
                {
                    "type": "heavy_smoke",
                    "level": "critical",
                    "message": (
                        "Heavy smoke is recorded. Stay inside if it is safe to do "
                        "so, close windows and doors, use a clean room and follow "
                        "local officials. Be ready to evacuate if told."
                    ),
                    "stop_and_get_help": SAFETY["stop_and_get_help"],
                }
            )
        if aqi > 200:
            alerts.append(
                {
                    "type": "aqi_very_high",
                    "level": "critical",
                    "message": (
                        f"Entered AQI {aqi:g} is in the {band} range. Follow local "
                        "officials, stay inside if it is safe to do so and use a "
                        "clean room with a filter if you have one."
                    ),
                    "stop_and_get_help": SAFETY["stop_and_get_help"],
                }
            )
        elif aqi > 100:
            alerts.append(
                {
                    "type": "aqi_unhealthy",
                    "level": "warning",
                    "message": (
                        f"Entered AQI {aqi:g} is in the {band} range. Reduce smoke "
                        "exposure, follow local guidance and watch for symptoms."
                    ),
                    "stop_and_get_help": SAFETY["stop_and_get_help"],
                }
            )
        if symptoms == "mild":
            alerts.append(
                {
                    "type": "mild_symptoms",
                    "level": "warning",
                    "message": (
                        "Mild symptoms are recorded. Reduce smoke exposure and "
                        "follow your clinician's advice or asthma action plan. "
                        "Get help if symptoms get worse."
                    ),
                    "stop_and_get_help": SAFETY["stop_and_get_help"],
                }
            )
        return alerts

    def _steps(self, plan: Optional[Mapping[str, Any]]) -> List[str]:
        steps = [
            "Follow local emergency management instructions and evacuation orders.",
            "Check local air quality and weather. This tool has no live data.",
            "Stay indoors if air quality is poor or officials tell you to. Close windows and doors.",
            "Choose a clean room that can be closed off from outside air and use a portable air cleaner or filter if you have one.",
            "If you must go outside during smoke, wear a NIOSH-approved respirator such as an N95 that fits closely. A surgical mask or bandana will not protect you.",
            "People with asthma, COPD, heart disease, children, older adults and pregnant people should follow their clinician's advice and asthma action plan. Think about evacuating if breathing trouble or other symptoms do not get better.",
        ]
        if plan and plan.get("filter") == "no":
            steps.append(
                "Your plan records no filter. Set up a clean room and get a filter or air cleaner if you can."
            )
        if plan and plan.get("clean_room"):
            steps.append("Use your planned clean room: " + str(plan.get("clean_room")))
        return steps

    def _advice_payload(self, state: Mapping[str, Any]) -> Dict[str, Any]:
        if not state["consent"].get("active"):
            return {
                "ok": True,
                "content_hidden": True,
                "live_data": False,
                "medical_diagnosis": False,
                "active_plan": None,
                "latest_observation": None,
                "aqi_band": "",
                "alerts": [],
                "steps": [],
                "stop_and_get_help": "",
                "limits": LIMITS,
                "privacy_note": PRIVACY_NOTE,
                "safety": self.safety(),
                "sources": self.sources(),
            }
        plan = self._active_plan(state)
        latest = state["observations"][-1] if state["observations"] else None
        alerts = list(latest.get("alerts") or []) if latest else []
        critical = any(alert.get("level") == "critical" for alert in alerts)
        return {
            "ok": True,
            "content_hidden": False,
            "live_data": False,
            "medical_diagnosis": False,
            "active_plan": dict(plan) if plan else None,
            "latest_observation": dict(latest) if latest else None,
            "aqi_band": latest.get("aqi_band", "") if latest else "",
            "alerts": alerts,
            "steps": self._steps(plan),
            "stop_and_get_help": SAFETY["stop_and_get_help"] if critical else "",
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def set_plan(
        self,
        *,
        household: Any = "",
        clean_room: Any = "",
        filter_ok: Any = "unknown",
        evacuation_plan: Any = "",
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        clean_household = _text(household, "household", MAX_PLAN_TEXT)
        clean_room = _text(clean_room, "clean-room", MAX_NAME)
        clean_evac = _text(evacuation_plan, "evacuation-plan", MAX_PLAN_TEXT)
        clean_note = _text(note, "note", MAX_NOTE)
        clean_filter = _choice(filter_ok, FILTER_CHOICES, "filter")
        state = self._load()
        ensure_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=SmokeGuardianRefused,
            error_cls=SmokeGuardianError,
            now=self._now(),
            message=(
                "Saving a smoke plan needs explicit consent. Add --consent and "
                "--consent-by."
            ),
        )
        if len(state["plans"]) >= MAX_PLANS:
            raise SmokeGuardianRefused("smoke plan history is full; no plans were deleted")
        now = self._now()
        for row in state["plans"]:
            if row.get("active"):
                row["active"] = False
                row["superseded_at"] = now
        plan = {
            "id": new_id("smoke-plan", [item.get("id") for item in state["plans"]]),
            "household": clean_household,
            "clean_room": clean_room,
            "filter": clean_filter,
            "evacuation_plan": clean_evac,
            "note": clean_note,
            "active": True,
            "created_at": now,
            "superseded_at": "",
        }
        state["plans"].append(plan)
        self._save(state)
        self._log("decision", "Wildfire smoke plan saved", clean_room, plan_id=plan["id"])
        return {
            "ok": True,
            "plan": dict(plan),
            "consent": dict(state["consent"]),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def list_plans(self, *, include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        if state["consent"].get("active"):
            return [dict(row) for row in state["plans"]]
        if include_hidden:
            return [{"id": row.get("id"), "content_hidden": True} for row in state["plans"]]
        return []

    def add_observation(
        self,
        *,
        aqi: Any,
        smoke: Any = "unknown",
        symptoms: Any = "none",
        note: Any = "",
    ) -> Dict[str, Any]:
        value = finite_number(aqi, "aqi", error_cls=SmokeGuardianError)
        if value < 0 or value > 500:
            raise SmokeGuardianError("aqi must be between 0 and 500")
        clean_smoke = _choice(smoke, SMOKE_LEVELS, "smoke")
        clean_symptoms = _choice(symptoms, SYMPTOMS, "symptoms")
        clean_note = _text(note, "note", MAX_NOTE)
        state = self._load()
        require_consent(
            state["consent"],
            SmokeGuardianRefused,
            "Smoke guardian consent is revoked or not active. Renew consent before adding an observation.",
        )
        if len(state["observations"]) >= MAX_OBSERVATIONS:
            raise SmokeGuardianRefused("observation list is full; no observations were deleted")
        band = _aqi_band(value)
        alerts = self._alerts(value, clean_smoke, clean_symptoms, band)
        observation = {
            "id": new_id("smoke-obs", [item.get("id") for item in state["observations"]]),
            "at": self._now(),
            "aqi": round(value, 1),
            "aqi_band": band,
            "smoke": clean_smoke,
            "symptoms": clean_symptoms,
            "note": clean_note,
            "alerts": alerts,
        }
        state["observations"].append(observation)
        self._save(state)
        self._log(
            "alert" if alerts else "observation",
            "Wildfire smoke observation recorded",
            f"AQI {value:g} band={band} smoke={clean_smoke} symptoms={clean_symptoms}",
            observation_id=observation["id"],
            alerts=len(alerts),
        )
        advice = self._advice_payload(state)
        result: Dict[str, Any] = {
            "ok": True,
            "observation": dict(observation),
            "aqi_band": band,
            "alerts": alerts,
            "advice": advice,
            "live_data": False,
            "medical_diagnosis": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }
        if any(alert.get("level") == "critical" for alert in alerts):
            result["stop_line"] = SAFETY["stop_and_get_help"]
        return result

    def list_observations(self, *, include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        if state["consent"].get("active"):
            return [dict(row) for row in state["observations"]]
        if include_hidden:
            return [
                {"id": row.get("id"), "content_hidden": True}
                for row in state["observations"]
            ]
        return []

    def advice(self) -> Dict[str, Any]:
        return self._advice_payload(self._load())

    def revoke(self) -> Dict[str, Any]:
        state = self._load()
        if not state["consent"].get("active"):
            raise SmokeGuardianRefused("consent is already revoked")
        now = self._now()
        state["consent"]["active"] = False
        state["consent"]["revoked_at"] = now
        self._save(state)
        self._log("decision", "Wildfire smoke guardian consent revoked", "")
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "content_hidden": True,
            "hidden_plans": len(state["plans"]),
            "hidden_observations": len(state["observations"]),
            "message": (
                "Consent revoked. Smoke plans and observations are hidden and not deleted."
            ),
            "limits": LIMITS,
        }

    def reconsent(self, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        state = self._load()
        renew_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=SmokeGuardianRefused,
            error_cls=SmokeGuardianError,
            now=self._now(),
        )
        self._save(state)
        self._log("decision", "Wildfire smoke guardian consent renewed", str(state["consent"].get("by", "")))
        return {"ok": True, "consent": dict(state["consent"])}

    def status(self) -> Dict[str, Any]:
        state = self._load()
        if not state["consent"].get("active"):
            return {
                "ok": True,
                "consent": dict(state["consent"]),
                "content_hidden": True,
                "plan_count": 0,
                "hidden_plan_count": len(state["plans"]),
                "observation_count": 0,
                "hidden_observation_count": len(state["observations"]),
                "latest_alert_count": 0,
                "latest_critical_alert_count": 0,
                "live_data": False,
                "medical_diagnosis": False,
                "limits": LIMITS,
                "privacy_note": PRIVACY_NOTE,
                "safety": self.safety(),
                "sources": self.sources(),
            }
        plan = self._active_plan(state)
        latest = state["observations"][-1] if state["observations"] else None
        alerts = list(latest.get("alerts") or []) if latest else []
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "content_hidden": False,
            "plan_count": len(state["plans"]),
            "active_plan": dict(plan) if plan else None,
            "observation_count": len(state["observations"]),
            "latest_observation": dict(latest) if latest else None,
            "latest_aqi_band": latest.get("aqi_band", "") if latest else "",
            "latest_alert_count": len(alerts),
            "latest_critical_alert_count": sum(
                1 for alert in alerts if alert.get("level") == "critical"
            ),
            "live_data": False,
            "medical_diagnosis": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = ["Wildfire Smoke Guardian (local plan and owner log; no live data or diagnosis)"]
        if data.get("content_hidden"):
            lines.append("Content is hidden by revoked consent (or no active consent).")
            lines.append(
                f"Hidden plans: {data.get('hidden_plan_count', 0)}  "
                f"Hidden observations: {data.get('hidden_observation_count', 0)}"
            )
        else:
            plan = data.get("active_plan") or {}
            lines.append(
                f"Plans: {data.get('plan_count', 0)}  Observations: {data.get('observation_count', 0)}  "
                f"Latest alerts: {data.get('latest_alert_count', 0)}"
            )
            if plan:
                lines.append(
                    f"Clean room: {plan.get('clean_room') or 'not set'}  "
                    f"Filter: {plan.get('filter') or 'unknown'}"
                )
            latest = data.get("latest_observation")
            if latest:
                lines.append(
                    f"Latest AQI: {latest.get('aqi'):g}  band={latest.get('aqi_band')}  "
                    f"smoke={latest.get('smoke')}  symptoms={latest.get('symptoms')}"
                )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)

    def format_advice(self, data: Mapping[str, Any]) -> str:
        lines = ["Wildfire Smoke Guardian advice (no live data, no medical diagnosis)"]
        if data.get("content_hidden"):
            lines.append("Content is hidden by revoked consent (or no active consent).")
        else:
            if data.get("aqi_band"):
                lines.append(f"Latest entered AQI band: {data.get('aqi_band')}")
            for index, step in enumerate(data.get("steps") or [], start=1):
                lines.append(f"{index}. {step}")
            for alert in data.get("alerts") or []:
                lines.append(f"{str(alert.get('level', '')).upper()}: {alert.get('message')}")
            if data.get("stop_and_get_help"):
                lines.append("Stop and get help: " + str(data["stop_and_get_help"]))
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)

    def format_plan(self, plan: Mapping[str, Any]) -> str:
        lines = [f"Smoke plan {plan.get('id')}  active={plan.get('active')}"]
        lines.append(f"Household: {plan.get('household') or 'not set'}")
        lines.append(f"Clean room: {plan.get('clean_room') or 'not set'}")
        lines.append(f"Filter: {plan.get('filter') or 'unknown'}")
        lines.append(f"Evacuation plan: {plan.get('evacuation_plan') or 'not set'}")
        if plan.get("note"):
            lines.append(f"Note: {plan.get('note')}")
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "plan-set",
            "plan-list",
            "observation-add",
            "observation-list",
            "advice",
            "revoke",
            "reconsent",
            "status",
            "safety",
            "sources",
        ],
        help="plan-set, plan-list, observation-add, observation-list, advice, revoke, reconsent, status, safety or sources",
    )
    parser.add_argument("--household", default="", help="plan-set: household needs or labels")
    parser.add_argument("--clean-room", dest="clean_room", default="", help="plan-set: room to close off from smoke")
    parser.add_argument("--filter", default="unknown", help="plan-set: filter or air cleaner: " + ", ".join(FILTER_CHOICES))
    parser.add_argument("--evacuation-plan", dest="evacuation_plan", default="", help="plan-set: where to go and how to leave")
    parser.add_argument("--aqi", default="", help="observation-add: entered AQI from 0 to 500")
    parser.add_argument("--smoke", default="unknown", help="observation-add: " + ", ".join(SMOKE_LEVELS))
    parser.add_argument("--symptoms", default="none", help="observation-add: " + ", ".join(SYMPTOMS))
    parser.add_argument("--note", default="", help="short note without addresses or contact details")
    parser.add_argument("--consent", action="store_true", help="explicit consent for a smoke plan")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--all", dest="include_all", action="store_true", help="list: include hidden record markers")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    guardian = WildfireSmokeGuardian(workspace)
    try:
        if action == "plan-set":
            result = guardian.set_plan(
                household=getattr(args, "household", ""),
                clean_room=getattr(args, "clean_room", ""),
                filter_ok=getattr(args, "filter", "unknown"),
                evacuation_plan=getattr(args, "evacuation_plan", ""),
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                plan = result["plan"]
                print(
                    f"Saved smoke plan {plan['id']}  clean room={plan.get('clean_room') or 'not set'}  "
                    f"filter={plan.get('filter')}"
                )
            return 0
        if action == "plan-list":
            list_rows = guardian.list_plans(include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "plans": list_rows})
            elif not list_rows:
                print("No smoke plans are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(
                            f"{row['id']}  active={row.get('active')}  "
                            f"clean room={row.get('clean_room') or 'not set'}  filter={row.get('filter')}"
                        )
            return 0
        if action == "observation-add":
            result = guardian.add_observation(
                aqi=getattr(args, "aqi", ""),
                smoke=getattr(args, "smoke", "unknown"),
                symptoms=getattr(args, "symptoms", "none"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["observation"]
                print(
                    f"Recorded smoke observation {row['id']}  AQI={row['aqi']:g}  "
                    f"band={row['aqi_band']}  alerts={len(result['alerts'])}"
                )
                if result.get("stop_line"):
                    print("Stop: " + str(result["stop_line"]))
            return 0
        if action == "observation-list":
            list_rows = guardian.list_observations(
                include_hidden=bool(getattr(args, "include_all", False))
            )
            if as_json:
                print_json({"ok": True, "observations": list_rows})
            elif not list_rows:
                print("No smoke observations are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(
                            f"{row['id']}  {row.get('at')}  AQI={row.get('aqi'):g}  "
                            f"band={row.get('aqi_band')}  smoke={row.get('smoke')}  "
                            f"symptoms={row.get('symptoms')}"
                        )
            return 0
        if action == "advice":
            data = guardian.advice()
            if as_json:
                print_json(data)
            else:
                print(guardian.format_advice(data))
            return 0
        if action == "revoke":
            result = guardian.revoke()
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "reconsent":
            result = guardian.reconsent(
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for smoke plans and observations.")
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
        fail("Wildfire Smoke Guardian could not finish", "unknown action", as_json)
        return 2
    except SmokeGuardianError as exc:
        fail(
            "Wildfire Smoke Guardian could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, SmokeGuardianRefused),
        )
        return 1 if isinstance(exc, SmokeGuardianRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Wildfire Smoke Guardian could not finish", str(exc), as_json)
        return 2


__all__ = [
    "FILTER_CHOICES",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SMOKE_LEVELS",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "SYMPTOMS",
    "SmokeGuardianError",
    "SmokeGuardianRefused",
    "WildfireSmokeGuardian",
    "add_arguments",
    "handle_cli",
]
