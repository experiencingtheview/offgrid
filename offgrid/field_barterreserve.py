"""Emergency Cash & Barter Reserve Planner: private coverage bands and goods.

This planner stores a cash coverage band (never an exact cash amount or price),
barter goods with quantities, and skills to trade.  It refuses addresses, ZIP
codes, coordinates, hiding places and currency amounts so the record is less
useful to a thief.  No account, bank, payment or cloud service is used.  The
plan needs explicit consent; revoking consent hides all plan details and keeps
the stored records.
"""

from __future__ import annotations

import argparse
import re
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
from .field_r13common import clean, load_state as load_strict_state, reject_money_and_location, rows
from .field_sources import source_records

STATE_FILENAME = "barterreserve.json"
SCHEMA_VERSION = 1
MAX_PLANS = 100
MAX_ITEMS = 1000
MAX_SKILLS = 500
MAX_NAME = 120
MAX_NOTE = 300
MAX_UNIT = 30
MAX_QUANTITY = 1000000.0
COVERAGE_BANDS: Tuple[str, ...] = (
    "none",
    "under-3-days",
    "3-to-7-days",
    "1-to-4-weeks",
    "1-to-3-months",
    "over-3-months",
)
COVERAGE_NOTES = {
    "none": "No cash coverage band is set. This is a plan note, not financial advice.",
    "under-3-days": "Owner-set cash coverage band: under 3 days. This is not financial advice.",
    "3-to-7-days": "Owner-set cash coverage band: 3 to 7 days. This is not financial advice.",
    "1-to-4-weeks": "Owner-set cash coverage band: 1 to 4 weeks. This is not financial advice.",
    "1-to-3-months": "Owner-set cash coverage band: 1 to 3 months. This is not financial advice.",
    "over-3-months": "Owner-set cash coverage band: over 3 months. This is not financial advice.",
}
CATEGORIES: Tuple[str, ...] = (
    "water",
    "food",
    "fuel",
    "tools",
    "medical",
    "hygiene",
    "shelter",
    "other",
)
CURRENCY_UNIT_RE = re.compile(
    r"[$€£¥₹]|\b(?:usd|dollars?|eur|euros?|gbp|pounds?\s+sterling|cad|aud|nzd|"
    r"jpy|yen|inr|rupees?|chf|mxn|cash|money|bucks)\b",
    re.IGNORECASE,
)

SOURCE_IDS: Tuple[str, ...] = (
    "ready-financial",
    "ftc-avoid-scam",
    "ready-plan",
)

LIMITS = (
    "Emergency Cash & Barter Reserve Planner is a private planning notebook "
    "only. It gives no financial, legal or tax advice, no prices, valuations, "
    "accounts, payments or trades. It stores a cash coverage band, never an "
    "exact cash amount, balance, currency value, address, ZIP code, coordinate, "
    "hiding place or stash location. Refused text is not saved. Data stays "
    "local and unencrypted; keep the device private."
)

PRIVACY_NOTE = (
    "Reserve details stay on this machine. No account, bank, payment service, "
    "cloud service, telemetry or location sharing is used. The planner rejects "
    "exact cash amounts and location details before saving. The plan needs "
    "explicit consent and can be hidden by revoking it; hidden records are kept."
)

SAFETY = safety_block(
    "cash_and_barter_privacy_scam_and_personal_safety",
    why=(
        "Telling people about cash, valuable goods or where they are kept can "
        "make you a target for theft, robbery or violence. Emergency money "
        "pressure is also used by scammers. Showing large amounts of cash or "
        "meeting strangers alone raises risk. Bartered food, medicine, fuel or "
        "chemicals can be unsafe if the source, age or label is unknown. This "
        "tool cannot protect you or your property."
    ),
    recognize=(
        "Anyone asking for an exact cash amount, bank details or where reserves "
        "are kept; pressure to act immediately; a prize or government payment "
        "claim; a request for gift cards, wire transfer, cryptocurrency or a "
        "payment app; a deal that seems too good; an offer to meet in an isolated "
        "place; visible cash or goods; threats or a weapon; food, medicine, fuel "
        "or chemicals with no known source, label or date."
    ),
    safe_procedure=(
        "Keep only a small cash reserve in a safe place, and do not record the "
        "exact amount, hiding place or address here. Plan with a coverage band "
        "and a list of goods, not prices. Do not tell strangers what you have or "
        "where it is kept. Meet for a trade in a public place and bring another "
        "person when you can. Trust your instinct and leave if a deal feels "
        "wrong. Never fight a robber; give up property and get to safety. Check "
        "that food, medicine, fuel and chemicals are legal, known and safe before "
        "bartering. Report scams to the FTC. OffGrid records no prices and takes "
        "no payment."
    ),
    stop_and_get_help=(
        "Call local emergency services now if you are threatened, robbed, "
        "attacked or someone is hurt. Do not chase or confront a thief. Report "
        "scams and fraud to ReportFraud.ftc.gov. Call Poison Help or local "
        "emergency services for suspected poisoning or a bad reaction from "
        "unknown food, medicine or chemicals."
    ),
    source_ids=SOURCE_IDS,
)


class BarterReserveError(ValueError):
    """A plain-language reserve planner input problem."""


class BarterReserveRefused(BarterReserveError):
    """An owner action was refused to keep consent, privacy or caps honest."""


def _coverage(value: Any) -> str:
    text = clean(value, 40).lower().replace("_", "-").replace(" ", "-")
    if text not in COVERAGE_BANDS:
        raise BarterReserveError("coverage must be one of: " + ", ".join(COVERAGE_BANDS))
    return text


def _category(value: Any) -> str:
    text = clean(value, 40).lower()
    if text not in CATEGORIES:
        raise BarterReserveError("category must be one of: " + ", ".join(CATEGORIES))
    return text


def _safe_text(value: Any, label: str, limit: int) -> str:
    text = reject_money_and_location(value, label, BarterReserveError)
    if len(text) > limit:
        raise BarterReserveError(f"{label} is too long; the limit is {limit} characters and nothing was changed")
    return text


def _safe_note(value: Any, label: str = "note") -> str:
    text = _safe_text(value, label, MAX_NOTE)
    if text and re.fullmatch(r"\d[\d, .]*", text):
        raise BarterReserveError(
            f"{label} must not be only a number. Keep exact cash amounts out of notes."
        )
    return text


class BarterReservePlanner:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "consent": {
                "active": False,
                "by": "",
                "at": "",
                "revoked_at": "",
            },
            "plans": [],
            "items": [],
            "skills": [],
        }

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=BarterReserveError,
            make_default=self._default,
        )
        consent = state.get("consent")
        if not isinstance(consent, dict):
            raise BarterReserveError(
                "the saved state file has a malformed consent record. OffGrid left it "
                "unchanged. Inspect or move it before trying again."
            )
        return {
            "version": SCHEMA_VERSION,
            "consent": {
                "active": bool(consent.get("active")),
                "by": clean(consent.get("by"), MAX_NAME),
                "at": clean(consent.get("at"), 40),
                "revoked_at": clean(consent.get("revoked_at"), 40),
            },
            "plans": rows(state, "plans"),
            "items": rows(state, "items"),
            "skills": rows(state, "skills"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=BarterReserveError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "barter-reserve", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _require_consent(self, state: Mapping[str, Any], message: str) -> None:
        if not state["consent"].get("active"):
            raise BarterReserveRefused(message)

    def plan_set(
        self,
        *,
        coverage: Any,
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        if consent is not True:
            raise BarterReserveRefused(
                "Saving an emergency reserve plan needs explicit consent. Add --consent and --consent-by."
            )
        clean_band = _coverage(coverage)
        clean_note = _safe_note(note)
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise BarterReserveError("consent-by is required: name the person who gave consent")
        state = self._load()
        if len(state["plans"]) >= MAX_PLANS:
            raise BarterReserveRefused("plan history is full; no plans were deleted")
        for row in state["plans"]:
            if row.get("active"):
                row["active"] = False
                row["superseded_at"] = self._now()
        state["consent"] = {
            "active": True,
            "by": by,
            "at": self._now(),
            "revoked_at": "",
        }
        row = {
            "id": new_id("reserve", [item.get("id") for item in state["plans"]]),
            "cash_coverage": clean_band,
            "note": clean_note,
            "active": True,
            "created_at": self._now(),
            "superseded_at": "",
        }
        state["plans"].append(row)
        self._save(state)
        self._log("decision", "Emergency reserve plan saved", clean_band, plan_id=row["id"])
        return {
            "ok": True,
            "plan": row,
            "coverage_note": COVERAGE_NOTES[clean_band],
            "exact_cash_amounts_stored": False,
            "prices_recorded": False,
            "locations_stored": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def plan_revoke(self) -> Dict[str, Any]:
        state = self._load()
        if not state["consent"].get("active"):
            raise BarterReserveRefused("the reserve plan consent is already revoked")
        state["consent"]["active"] = False
        state["consent"]["revoked_at"] = self._now()
        for row in state["plans"]:
            if row.get("active"):
                row["active"] = False
                row["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Emergency reserve plan consent revoked", "")
        return {
            "ok": True,
            "consent": {"active": False, "revoked_at": state["consent"]["revoked_at"], "content_hidden": True},
            "message": "Consent revoked. The plan, items and skills are hidden and not deleted.",
            "limits": LIMITS,
        }

    def plan_reconsent(self, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        if consent is not True:
            raise BarterReserveRefused("Showing the reserve plan again needs --consent and --consent-by.")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise BarterReserveError("consent-by is required")
        state = self._load()
        if state["consent"].get("active"):
            raise BarterReserveRefused("the reserve plan consent is already active")
        if not state["plans"]:
            raise BarterReserveError("no reserve plan is saved")
        state["consent"] = {
            "active": True,
            "by": by,
            "at": self._now(),
            "revoked_at": "",
        }
        latest = state["plans"][-1]
        for row in state["plans"]:
            row["active"] = row is latest
            if row is latest:
                row["revoked_at"] = ""
                row["active"] = True
        latest["active"] = True
        self._save(state)
        self._log("decision", "Emergency reserve plan consent renewed", "", plan_id=latest["id"])
        return {"ok": True, "plan": dict(latest), "consent": dict(state["consent"])}

    def add_item(
        self,
        name: Any,
        *,
        category: Any = "other",
        quantity: Any = 1,
        unit: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        self._require_consent(
            state,
            "Add an emergency reserve plan with --consent before saving barter items.",
        )
        clean_name = _safe_text(name, "item name", MAX_NAME)
        if not clean_name:
            raise BarterReserveError("item name cannot be empty")
        clean_category = _category(category)
        value = finite_number(quantity, "quantity", error_cls=BarterReserveError)
        if value <= 0 or value > MAX_QUANTITY:
            raise BarterReserveError(f"quantity must be greater than 0 and at most {MAX_QUANTITY:g}")
        clean_unit = _safe_text(unit, "unit", MAX_UNIT)
        if CURRENCY_UNIT_RE.search(clean_unit):
            raise BarterReserveError(
                "unit must not be currency or cash. Record a quantity of goods instead of money."
            )
        clean_note = _safe_note(note)
        if len(state["items"]) >= MAX_ITEMS:
            raise BarterReserveRefused("barter item list is full; no items were deleted")
        row = {
            "id": new_id("item", [item.get("id") for item in state["items"]]),
            "name": clean_name,
            "category": clean_category,
            "quantity": round(value, 2),
            "unit": clean_unit,
            "note": clean_note,
            "created_at": self._now(),
        }
        state["items"].append(row)
        self._save(state)
        self._log("action", "Barter reserve item added", clean_name, item_id=row["id"])
        return {
            "ok": True,
            "item": row,
            "exact_cash_amounts_stored": False,
            "prices_recorded": False,
            "locations_stored": False,
            "limits": LIMITS,
        }

    def add_skill(self, name: Any, *, note: Any = "") -> Dict[str, Any]:
        state = self._load()
        self._require_consent(
            state,
            "Add an emergency reserve plan with --consent before saving trade skills.",
        )
        clean_name = _safe_text(name, "skill name", MAX_NAME)
        if not clean_name:
            raise BarterReserveError("skill name cannot be empty")
        clean_note = _safe_note(note)
        if len(state["skills"]) >= MAX_SKILLS:
            raise BarterReserveRefused("trade skill list is full; no skills were deleted")
        row = {
            "id": new_id("skill", [item.get("id") for item in state["skills"]]),
            "name": clean_name,
            "note": clean_note,
            "created_at": self._now(),
        }
        state["skills"].append(row)
        self._save(state)
        self._log("action", "Barter trade skill added", clean_name, skill_id=row["id"])
        return {"ok": True, "skill": row, "limits": LIMITS}

    def list_items(self, *, include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        if state["consent"].get("active"):
            return [dict(row) for row in state["items"]]
        if include_hidden:
            return [
                {"id": row.get("id"), "content_hidden": True, "created_at": row.get("created_at", "")}
                for row in state["items"]
            ]
        return []

    def list_skills(self, *, include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        if state["consent"].get("active"):
            return [dict(row) for row in state["skills"]]
        if include_hidden:
            return [
                {"id": row.get("id"), "content_hidden": True, "created_at": row.get("created_at", "")}
                for row in state["skills"]
            ]
        return []

    def _current_plan(self, state: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        for row in reversed(state["plans"]):
            if row.get("active"):
                return row
        return None

    def plan(self) -> Dict[str, Any]:
        state = self._load()
        active = bool(state["consent"].get("active"))
        if not active:
            return {
                "ok": True,
                "consent": {
                    "active": False,
                    "content_hidden": True,
                    "revoked_at": state["consent"].get("revoked_at", ""),
                },
                "content_hidden": True,
                "plan": None,
                "items": [],
                "skills": [],
                "item_count": len(state["items"]),
                "skill_count": len(state["skills"]),
                "hidden_item_count": len(state["items"]),
                "hidden_skill_count": len(state["skills"]),
                "exact_cash_amounts_stored": False,
                "prices_recorded": False,
                "locations_stored": False,
                "limits": LIMITS,
                "privacy_note": PRIVACY_NOTE,
                "safety": self.safety(),
                "sources": self.sources(),
            }
        current = self._current_plan(state)
        items = [dict(row) for row in state["items"]]
        skills = [dict(row) for row in state["skills"]]
        by_category: Dict[str, int] = {}
        for row in items:
            key = str(row.get("category") or "other")
            by_category[key] = by_category.get(key, 0) + 1
        coverage = current.get("cash_coverage", "none") if current else "none"
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "content_hidden": False,
            "plan": dict(current) if current else None,
            "coverage_note": COVERAGE_NOTES.get(str(coverage), COVERAGE_NOTES["none"]),
            "items": items,
            "skills": skills,
            "item_count": len(items),
            "skill_count": len(skills),
            "hidden_item_count": 0,
            "hidden_skill_count": 0,
            "items_by_category": by_category,
            "exact_cash_amounts_stored": False,
            "prices_recorded": False,
            "locations_stored": False,
            "privacy_checks": [
                "no exact cash amounts or prices stored",
                "no addresses, ZIP codes, coordinates or hiding places stored",
                "no account, bank or payment connection",
            ],
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def status(self) -> Dict[str, Any]:
        data = self.plan()
        data["plan_count"] = len(self._load()["plans"])
        return data

    def format_plan(self, data: Mapping[str, Any]) -> str:
        lines = ["Emergency Cash & Barter Reserve Planner (private; no prices, amounts or locations)"]
        if data.get("content_hidden"):
            lines.append("Plan details are hidden by revoked consent (or no active consent).")
            lines.append(f"Hidden items: {data.get('hidden_item_count', 0)}  Hidden skills: {data.get('hidden_skill_count', 0)}")
        else:
            plan = data.get("plan") or {}
            lines.append(f"Cash coverage band: {plan.get('cash_coverage', 'none')}")
            lines.append(str(data.get("coverage_note") or ""))
            lines.append(f"Barter items: {data.get('item_count', 0)}  Trade skills: {data.get('skill_count', 0)}")
            for row in data.get("items") or []:
                lines.append(
                    f"- {row.get('name')}  {row.get('quantity'):g} {row.get('unit') or ''}  "
                    f"category={row.get('category')}"
                )
            for row in data.get("skills") or []:
                lines.append(f"- skill: {row.get('name')}")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "plan-set",
            "plan-revoke",
            "plan-reconsent",
            "item-add",
            "item-list",
            "skill-add",
            "skill-list",
            "plan",
            "status",
            "safety",
            "sources",
        ],
        help="plan-set, plan-revoke, plan-reconsent, item-add, item-list, skill-add, skill-list, plan, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="item or skill name")
    parser.add_argument("--coverage", default="none", help="plan-set: " + ", ".join(COVERAGE_BANDS))
    parser.add_argument("--name", default="", help="item-add or skill-add: name")
    parser.add_argument("--category", default="other", help="item-add: " + ", ".join(CATEGORIES))
    parser.add_argument("--quantity", default="1", help="item-add: quantity of goods")
    parser.add_argument("--unit", default="", help="item-add: goods unit (not currency)")
    parser.add_argument("--note", default="", help="short note without amounts or locations")
    parser.add_argument("--consent", action="store_true", help="explicit consent for a reserve plan")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--all", dest="include_all", action="store_true", help="list: include hidden record markers")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    planner = BarterReservePlanner(workspace)
    try:
        if action == "plan-set":
            result = planner.plan_set(
                coverage=getattr(args, "coverage", "none"),
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["plan"]
                print(f"Saved reserve plan {row['id']}  cash coverage band={row['cash_coverage']}")
                print(result["coverage_note"])
                print("No exact cash amount, price or location was saved.")
            return 0
        if action == "plan-revoke":
            result = planner.plan_revoke()
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "plan-reconsent":
            result = planner.plan_reconsent(
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for reserve plan " + str(result["plan"]["id"]))
            return 0
        if action == "item-add":
            result = planner.add_item(
                str(getattr(args, "name", "") or "").strip() or value,
                category=getattr(args, "category", "other"),
                quantity=getattr(args, "quantity", "1"),
                unit=getattr(args, "unit", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["item"]
                print(f"Added barter item {row['id']}  {row['name']}  {row['quantity']:g} {row['unit'] or 'units'}")
            return 0
        if action == "item-list":
            list_rows = planner.list_items(include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "items": list_rows})
            elif not list_rows:
                print("No barter items are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(
                            f"{row['id']}  {row['name']}  {row['quantity']:g} {row['unit'] or ''}  "
                            f"category={row['category']}"
                        )
            return 0
        if action == "skill-add":
            result = planner.add_skill(
                str(getattr(args, "name", "") or "").strip() or value,
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                print(f"Added trade skill {result['skill']['id']}  {result['skill']['name']}")
            return 0
        if action == "skill-list":
            list_rows = planner.list_skills(include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "skills": list_rows})
            elif not list_rows:
                print("No trade skills are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(f"{row['id']}  {row['name']}  {row.get('note', '')}".rstrip())
            return 0
        if action in ("plan", "status"):
            data = planner.plan() if action == "plan" else planner.status()
            if as_json:
                print_json(data)
            else:
                print(planner.format_plan(data))
            return 0
        if action == "safety":
            block = planner.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = planner.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Emergency Cash & Barter Reserve Planner could not finish", "unknown action", as_json)
        return 2
    except BarterReserveError as exc:
        fail("Emergency Cash & Barter Reserve Planner could not finish", str(exc), as_json, refused=isinstance(exc, BarterReserveRefused))
        return 1 if isinstance(exc, BarterReserveRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Emergency Cash & Barter Reserve Planner could not finish", str(exc), as_json)
        return 2


__all__ = [
    "CATEGORIES",
    "COVERAGE_BANDS",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "BarterReserveError",
    "BarterReservePlanner",
    "BarterReserveRefused",
    "add_arguments",
    "handle_cli",
]
