"""Mental Health Check-In: private local self check-in with crisis resources.

This is a plain self-reflection log, not a diagnosis, risk score, therapy,
medical record or crisis service.  OffGrid never contacts a crisis line,
clinician or emergency service for the owner.  Each check-in needs explicit
consent; revoking consent hides the entry and keeps the record.  Check-ins are
stored locally and unencrypted, so the device must be kept private.
"""

from __future__ import annotations

import argparse
import time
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
from .field_r13common import clean, load_state as load_strict_state, parse_stamp, rows
from .field_sources import source_records

STATE_FILENAME = "mindcheck.json"
SCHEMA_VERSION = 1
MAX_CHECKINS = 4000
MAX_NAME = 120
MAX_NOTE = 400
MIN_SCORE = 1
MAX_SCORE = 5

SOURCE_IDS: Tuple[str, ...] = (
    "988-lifeline",
    "samhsa-crisis",
    "cdc-mental-health-resources",
)

CRISIS_RESOURCES: Dict[str, str] = {
    "us_call_or_text": "988",
    "us_chat": "https://988lifeline.org/",
    "emergency": "911",
    "note": (
        "In the United States, call or text 988 or chat at 988lifeline.org for the "
        "988 Suicide & Crisis Lifeline. Call 911 or go to the nearest emergency room "
        "if you or someone else is in immediate danger. Outside the United States, "
        "call your local emergency number and a local crisis line."
    ),
}

LIMITS = (
    "Mental Health Check-In is a private self-reflection log only. It is not a "
    "diagnosis, medical advice, therapy, risk score or crisis service. Scores "
    "are self-reported and can miss danger. OffGrid never contacts a crisis "
    "line, clinician, family member or emergency service, and it does not "
    "monitor you. In the United States, call or text 988 or call 911 in an "
    "emergency; outside the United States, use local crisis and emergency "
    "numbers. Data stays local and unencrypted; keep the device private."
)

PRIVACY_NOTE = (
    "Check-in scores, notes and times stay on this machine. No account, cloud "
    "service, telemetry, messaging or crisis-line connection is used. Each "
    "check-in needs explicit consent and can be hidden by revoking it; hidden "
    "records are kept. Action log entries never include scores or notes."
)

SAFETY = safety_block(
    "mental_health_crisis_resources_and_no_diagnosis",
    why=(
        "A mental health crisis can be life-threatening. Distress, hopelessness "
        "or thoughts of suicide can feel impossible to carry alone, and help is "
        "available right away. A self check-in cannot diagnose a condition, "
        "predict risk or replace a trained person. Some people may not show "
        "warning signs, and self-reported scores can miss danger."
    ),
    recognize=(
        "Thoughts of suicide or self-harm; a plan or access to means; feeling "
        "unable to stay safe; extreme hopelessness, panic or agitation; feeling "
        "trapped or like a burden; sudden withdrawal from people; stopping food, "
        "water or needed care; substance use to cope; someone else who seems in "
        "immediate danger."
    ),
    safe_procedure=(
        "If you are in immediate danger, call 911 or your local emergency number "
        "or go to the nearest emergency room. In the United States, call or text "
        "988 or chat at 988lifeline.org any time, day or night. Outside the "
        "United States, call your local crisis line and local emergency number. "
        "Tell a trusted person how you feel and ask them to stay with you or "
        "check on you. Move away from things that could cause harm. Avoid using "
        "alcohol or drugs to cope. Keep taking prescribed medicines as directed "
        "and talk with a clinician or pharmacist before any change. This tool is "
        "not a diagnosis or therapy; no one is contacted by OffGrid."
    ),
    stop_and_get_help=(
        "Call local emergency services now if you or someone else is in "
        "immediate danger, has thoughts of suicide or self-harm, or cannot stay "
        "safe. In the United States, call or text 988 or chat at "
        "988lifeline.org. Stay with the person or ask someone to stay with you. "
        "Do not wait alone."
    ),
    source_ids=SOURCE_IDS,
)


class MindCheckError(ValueError):
    """A plain-language mental health check-in input problem."""


class MindCheckRefused(MindCheckError):
    """An owner action was refused to keep consent, privacy or caps honest."""


def _flag(value: Any, label: str) -> bool:
    text = clean(value, 20).lower()
    if text in ("yes", "y", "true", "1"):
        return True
    if text in ("no", "n", "false", "0", ""):
        return False
    raise MindCheckError(f"{label} must be yes or no")


def _score(value: Any, label: str) -> int:
    if isinstance(value, bool) or str(value).strip() == "":
        raise MindCheckError(f"{label} must be a whole number from {MIN_SCORE} to {MAX_SCORE}")
    number = finite_number(value, label, error_cls=MindCheckError)
    if number < MIN_SCORE or number > MAX_SCORE or int(number) != number:
        raise MindCheckError(f"{label} must be a whole number from {MIN_SCORE} to {MAX_SCORE}")
    return int(number)


def _optional_sleep(value: Any) -> Optional[float]:
    if value is None or str(value).strip() == "":
        return None
    hours = finite_number(value, "sleep-hours", error_cls=MindCheckError)
    if hours < 0 or hours > 24:
        raise MindCheckError("sleep-hours must be between 0 and 24")
    return round(hours, 1)


class MindCheck:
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
        return {"version": SCHEMA_VERSION, "checkins": []}

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=MindCheckError,
            make_default=self._default,
        )
        return {"version": SCHEMA_VERSION, "checkins": rows(state, "checkins")}

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=MindCheckError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "mind-check", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def crisis_resources(self) -> Dict[str, str]:
        return dict(CRISIS_RESOURCES)

    def _find(self, state: Mapping[str, Any], checkin_id: Any) -> Dict[str, Any]:
        ident = clean(checkin_id, 60)
        for row in state["checkins"]:
            if row.get("id") == ident:
                return row
        raise MindCheckError("check-in not found: " + (ident or "(missing)"))

    @staticmethod
    def _view(row: Mapping[str, Any]) -> Dict[str, Any]:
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

    def add_checkin(
        self,
        *,
        mood: Any,
        energy: Any,
        stress: Any = "",
        sleep_hours: Any = "",
        note: Any = "",
        danger_now: Any = "no",
        at: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        if consent is not True:
            raise MindCheckRefused(
                "Saving a mental health check-in needs explicit consent. Add --consent and --consent-by."
            )
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise MindCheckError("consent-by is required: name the person who gave consent")
        mood_score = _score(mood, "mood")
        energy_score = _score(energy, "energy")
        stress_score = _score(stress, "stress") if str(stress or "").strip() else None
        sleep = _optional_sleep(sleep_hours)
        danger = _flag(danger_now, "danger-now")
        now_seconds = self._now_seconds()
        at_seconds, at_stamp = parse_stamp(at, "at", MindCheckError, default_seconds=now_seconds)
        if at_seconds > now_seconds + 60:
            raise MindCheckError("check-in time cannot be in the future")
        state = self._load()
        if len(state["checkins"]) >= MAX_CHECKINS:
            raise MindCheckRefused("check-in log is full; no check-ins were deleted")
        row = {
            "id": new_id("checkin", [item.get("id") for item in state["checkins"]]),
            "at": at_stamp,
            "mood": mood_score,
            "energy": energy_score,
            "stress": stress_score,
            "sleep_hours": sleep,
            "note": clean(note, MAX_NOTE),
            "danger_now": danger,
            "consent": True,
            "consent_by": by,
            "consent_at": self._now(),
            "revoked_at": "",
            "created_at": self._now(),
        }
        state["checkins"].append(row)
        self._save(state)
        if danger:
            self._log("alert", "Mental health check-in marked immediate danger", "", checkin_id=row["id"])
        else:
            self._log("observation", "Mental health check-in saved", "", checkin_id=row["id"])
        if danger:
            message = (
                "You marked immediate danger. Call local emergency services now. In the United States, "
                "call or text 988 or call 911. Tell a trusted person and ask them to stay with you. "
                "OffGrid has not contacted anyone."
            )
        else:
            message = (
                "Check-in saved locally. This is not a diagnosis. If you feel unsafe or need support, "
                "call or text 988 in the United States or use local crisis and emergency numbers."
            )
        return {
            "ok": True,
            "checkin": row,
            "urgent": danger,
            "message": message,
            "crisis_resources": self.crisis_resources(),
            "not_a_diagnosis": True,
            "diagnosis_claimed": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def list_checkins(self, *, include_revoked: bool = False) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for row in self._load()["checkins"]:
            if row.get("consent") or include_revoked:
                out.append(self._view(row))
        return out

    def show(self, checkin_id: Any) -> Dict[str, Any]:
        row = self._find(self._load(), checkin_id)
        if not row.get("consent"):
            raise MindCheckRefused("that check-in is hidden by revoked consent")
        return {
            "ok": True,
            "checkin": dict(row),
            "crisis_resources": self.crisis_resources(),
            "not_a_diagnosis": True,
            "diagnosis_claimed": False,
            "safety": self.safety(),
            "limits": LIMITS,
        }

    def revoke(self, checkin_id: Any) -> Dict[str, Any]:
        state = self._load()
        row = self._find(state, checkin_id)
        if not row.get("consent"):
            raise MindCheckRefused("that check-in consent is already revoked")
        row["consent"] = False
        row["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Mental health check-in consent revoked", "", checkin_id=row["id"])
        return {
            "ok": True,
            "checkin": self._view(row),
            "message": "Consent revoked. That check-in is hidden and not deleted.",
            "crisis_resources": self.crisis_resources(),
            "safety": self.safety(),
        }

    def reconsent(self, checkin_id: Any, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        if consent is not True:
            raise MindCheckRefused("Showing a check-in again needs --consent and --consent-by.")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise MindCheckError("consent-by is required")
        state = self._load()
        row = self._find(state, checkin_id)
        row["consent"] = True
        row["consent_by"] = by
        row["consent_at"] = self._now()
        row["revoked_at"] = ""
        self._save(state)
        self._log("decision", "Mental health check-in consent renewed", "", checkin_id=row["id"])
        return {
            "ok": True,
            "checkin": dict(row),
            "crisis_resources": self.crisis_resources(),
            "not_a_diagnosis": True,
            "diagnosis_claimed": False,
        }

    def summary(self) -> Dict[str, Any]:
        state = self._load()
        visible = [row for row in state["checkins"] if row.get("consent")]
        visible.sort(key=lambda row: str(row.get("at") or ""))
        count = len(visible)

        def _avg(key: str) -> Optional[float]:
            values = [float(row[key]) for row in visible if row.get(key) is not None]
            return round(sum(values) / len(values), 2) if values else None

        low_mood = sum(1 for row in visible if int(row.get("mood") or 0) <= 2)
        high_stress = sum(1 for row in visible if row.get("stress") is not None and int(row.get("stress") or 0) >= 4)
        danger_count = sum(1 for row in visible if row.get("danger_now"))
        support_prompt = ""
        if low_mood or high_stress or danger_count:
            support_prompt = (
                "Some check-ins show low mood or high stress. This is not a diagnosis. "
                "Consider talking with a trusted person, counselor or clinician, and use "
                "the crisis resources if you feel unsafe."
            )
        return {
            "ok": True,
            "checkin_count": count,
            "revoked_count": len(state["checkins"]) - count,
            "average_mood": _avg("mood"),
            "average_energy": _avg("energy"),
            "average_stress": _avg("stress"),
            "average_sleep_hours": _avg("sleep_hours"),
            "low_mood_count": low_mood,
            "high_stress_count": high_stress,
            "danger_now_count": danger_count,
            "latest_at": visible[-1].get("at", "") if visible else "",
            "support_prompt": support_prompt,
            "crisis_resources": self.crisis_resources(),
            "not_a_diagnosis": True,
            "diagnosis_claimed": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def status(self) -> Dict[str, Any]:
        data = self.summary()
        data["recent"] = [self._view(row) for row in self._load()["checkins"][-5:]][::-1]
        return data

    def format_summary(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Mental Health Check-In (private self-check; not a diagnosis or crisis service)",
            f"Visible check-ins: {data.get('checkin_count', 0)}  Hidden by revoked consent: {data.get('revoked_count', 0)}",
        ]
        for label, key in (("Mood", "average_mood"), ("Energy", "average_energy"), ("Stress", "average_stress"), ("Sleep hours", "average_sleep_hours")):
            value = data.get(key)
            if value is not None:
                lines.append(f"{label} average: {value}")
        if data.get("support_prompt"):
            lines.append("SUPPORT: " + str(data["support_prompt"]))
        lines.append("Crisis resources: call or text 988 (US), chat 988lifeline.org, or call 911 for immediate danger.")
        lines.append("Outside the US, call your local emergency number and a local crisis line.")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "checkin-add",
            "checkin-list",
            "checkin-show",
            "checkin-revoke",
            "checkin-reconsent",
            "summary",
            "status",
            "safety",
            "sources",
        ],
        help="checkin-add, checkin-list, checkin-show, checkin-revoke, checkin-reconsent, summary, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="check-in id")
    parser.add_argument("--checkin", default="", help="check-in id")
    parser.add_argument("--mood", default="", help="checkin-add: whole number from 1 to 5")
    parser.add_argument("--energy", default="", help="checkin-add: whole number from 1 to 5")
    parser.add_argument("--stress", default="", help="checkin-add: optional whole number from 1 to 5")
    parser.add_argument("--sleep-hours", dest="sleep_hours", default="", help="checkin-add: optional hours slept (0 to 24)")
    parser.add_argument("--danger-now", dest="danger_now", default="no", help="checkin-add: yes or no; show urgent crisis steps")
    parser.add_argument("--at", default="", help="checkin-add: ISO UTC time (default now)")
    parser.add_argument("--note", default="", help="short private note")
    parser.add_argument("--consent", action="store_true", help="explicit consent to save a check-in")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--all", dest="include_all", action="store_true", help="checkin-list: include hidden check-ins")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    checkin = MindCheck(workspace)
    try:
        if action == "checkin-add":
            result = checkin.add_checkin(
                mood=getattr(args, "mood", ""),
                energy=getattr(args, "energy", ""),
                stress=getattr(args, "stress", ""),
                sleep_hours=getattr(args, "sleep_hours", ""),
                note=getattr(args, "note", ""),
                danger_now=getattr(args, "danger_now", "no"),
                at=getattr(args, "at", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["checkin"]
                print(f"Saved check-in {row['id']} at {row['at']}  mood={row['mood']}  energy={row['energy']}")
                print(result["message"])
                print("Crisis resources: call or text 988 (US), chat 988lifeline.org, or call 911.")
            return 0
        if action == "checkin-list":
            list_rows = checkin.list_checkins(include_revoked=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "checkins": list_rows})
            elif not list_rows:
                print("No check-ins with active consent are saved.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(f"{row['id']}  {row['at']}  mood={row['mood']}  energy={row['energy']}  stress={row.get('stress')}")
            return 0
        if action == "checkin-show":
            ident = str(getattr(args, "checkin", "") or "").strip() or value
            result = checkin.show(ident)
            if as_json:
                print_json(result)
            else:
                row = result["checkin"]
                print(f"{row['id']}  {row['at']}  mood={row['mood']}  energy={row['energy']}  stress={row.get('stress')}  sleep={row.get('sleep_hours')}")
                if row.get("note"):
                    print("Note: " + row["note"])
                print("This is not a diagnosis. Crisis resources: 988 (US), 988lifeline.org, 911.")
            return 0
        if action == "checkin-revoke":
            ident = str(getattr(args, "checkin", "") or "").strip() or value
            result = checkin.revoke(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
                print("Crisis resources remain available: call or text 988 (US), chat 988lifeline.org, or call 911.")
            return 0
        if action == "checkin-reconsent":
            ident = str(getattr(args, "checkin", "") or "").strip() or value
            result = checkin.reconsent(
                ident,
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for check-in " + str(result["checkin"]["id"]))
            return 0
        if action == "summary":
            data = checkin.summary()
            if as_json:
                print_json(data)
            else:
                print(checkin.format_summary(data))
            return 0
        if action == "status":
            data = checkin.status()
            if as_json:
                print_json(data)
            else:
                print(checkin.format_summary(data))
            return 0
        if action == "safety":
            block = checkin.safety()
            if as_json:
                print_json({"ok": True, **block, "crisis_resources": checkin.crisis_resources()})
            else:
                print("\n".join(safety_lines(block)))
                print("Crisis resources: call or text 988 (US), chat 988lifeline.org, or call 911.")
            return 0
        if action == "sources":
            list_rows = checkin.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Mental Health Check-In could not finish", "unknown action", as_json)
        return 2
    except MindCheckError as exc:
        fail("Mental Health Check-In could not finish", str(exc), as_json, refused=isinstance(exc, MindCheckRefused))
        return 1 if isinstance(exc, MindCheckRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Mental Health Check-In could not finish", str(exc), as_json)
        return 2


__all__ = [
    "CRISIS_RESOURCES",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "MindCheck",
    "MindCheckError",
    "MindCheckRefused",
    "add_arguments",
    "handle_cli",
]
