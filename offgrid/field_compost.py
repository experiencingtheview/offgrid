"""Compost Brain: local compost pile logs, observations and simple guidance.

This is a local notebook and a set of simple rules of thumb.  It reads no
sensor, tests no compost, and does not replace a local extension guide.  All
records need explicit consent and can be hidden by revoking it; hidden rows are
kept, never deleted.  No account, cloud service or telemetry is used.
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
    renew_consent,
    require_consent,
    rows,
)
from .field_sources import source_records

STATE_FILENAME = "compost.json"
SCHEMA_VERSION = 1
MAX_PILES = 60
MAX_OBSERVATIONS = 1000
MAX_NAME = 120
MAX_NOTE = 400
PILE_KINDS: Tuple[str, ...] = ("hot", "cold", "worm", "bokashi", "other")
TURNED_CHOICES: Tuple[str, ...] = ("yes", "no", "unknown")

SOURCE_IDS: Tuple[str, ...] = (
    "epa-composting-home",
    "iastate-composting",
    "illinois-manure-compost",
)

GREENS: Tuple[str, ...] = (
    "fruit and vegetable scraps",
    "grass clippings",
    "coffee grounds",
    "eggshells",
)
BROWNS: Tuple[str, ...] = (
    "dry leaves",
    "plant stalks and twigs",
    "shredded paper",
    "brown bags",
    "shredded cardboard",
    "untreated wood chips",
)
AVOID: Tuple[str, ...] = (
    "meat",
    "bones",
    "grease",
    "dairy products",
    "pet waste",
    "diseased plants",
    "weeds that have gone to seed",
    "charcoal ash",
    "coal ash",
    "pressure-treated wood",
    "plywood or pressed wood products",
)

LIMITS = (
    "Compost Brain is a local notebook and simple rules of thumb only. It "
    "reads no sensor, measures no temperature or moisture, tests no compost "
    "and does not guarantee finished compost or safe use. Browns-to-greens "
    "ratio and moisture notes are general rules of thumb, not a recipe or an "
    "official limit. It does not accept meat, bones, grease, dairy, pet waste, "
    "diseased plants, weeds with seeds, charcoal ash, coal ash or treated or "
    "pressed wood in its guide. Records need explicit consent; revoking it "
    "hides piles and observations but keeps them. Data stays local and "
    "unencrypted; keep the device private."
)

PRIVACY_NOTE = (
    "Compost pile names, notes and observations stay on this machine. No "
    "account, cloud service, telemetry or location sharing is used. Pile "
    "records need explicit consent and can be hidden by revoking it; hidden "
    "records are kept in local state. Do not write an address or personal "
    "contact details in a note."
)

SAFETY = safety_block(
    "compost_pathogens_pests_and_chemicals",
    why=(
        "Immature compost and raw manure can carry germs that make people "
        "sick. Touching them or breathing dust from immature compost can cause "
        "illness. Meat, bones, grease and dairy can attract pests and make "
        "odors. Some materials, such as pet waste, diseased plants, charcoal "
        "ash and pressure-treated or pressed wood, can spread disease or add "
        "harmful substances to compost. A warm pile is not proof that compost "
        "is finished or safe."
    ),
    recognize=(
        "Raw manure or immature compost; steam, a bad smell or visible mold; "
        "flies, rodents or other pests; meat, bones, grease, dairy or pet "
        "waste in the pile; diseased plants; weeds with seeds; charcoal ash, "
        "coal ash, pressure-treated wood, plywood or pressed wood; compost "
        "used on edible crops before it is finished; bare hands after handling "
        "raw material."
    ),
    safe_procedure=(
        "Use only the greens and browns in the local guide: fruit and "
        "vegetable scraps, grass clippings, coffee grounds and eggshells for "
        "greens, and dry leaves, plant stalks and twigs, shredded paper, "
        "brown bags, shredded cardboard and untreated wood chips for browns. "
        "Keep meat, bones, grease, dairy, pet waste, diseased plants, weeds "
        "that have gone to seed, charcoal ash, coal ash, pressure-treated wood "
        "and plywood or pressed wood out of the pile. Wear gloves when "
        "handling raw manure or immature compost, discard gloves properly and "
        "wash hands with soap for at least 20 seconds afterward. Keep children "
        "and pets away from the pile and from tools. Mix greens and browns, "
        "add water when the pile is dry, add browns when it is wet, and turn "
        "it with safe tools. A mature-looking pile is still not a test result; "
        "use local extension guidance for edible crops."
    ),
    stop_and_get_help=(
        "Stop and get fresh air if dust or fumes cause coughing, wheezing, eye "
        "irritation or trouble breathing. Call Poison Help or local emergency "
        "services if a person swallows raw manure, spoiled compost or unknown "
        "material, or if someone becomes very ill, confused, weak or has "
        "trouble breathing after contact. Do not use compost that contains an "
        "unknown material or chemical."
    ),
    source_ids=SOURCE_IDS,
)


class CompostError(ValueError):
    """A plain-language compost input problem."""


class CompostRefused(CompostError):
    """An owner action was refused to keep consent, caps or privacy honest."""


def _kind(value: Any) -> str:
    text = clean(value, 20).lower().replace("_", "-").replace(" ", "-") or "hot"
    if text not in PILE_KINDS:
        raise CompostError("kind must be one of: " + ", ".join(PILE_KINDS))
    return text


def _turned(value: Any) -> str:
    text = clean(value, 20).lower() or "unknown"
    if text not in TURNED_CHOICES:
        raise CompostError("turned must be one of: " + ", ".join(TURNED_CHOICES))
    return text


def _optional_number(value: Any, label: str, low: float, high: float) -> Optional[float]:
    if value is None or str(value).strip() == "":
        return None
    number = finite_number(value, label, error_cls=CompostError)
    if number < low or number > high:
        raise CompostError(f"{label} must be between {low:g} and {high:g}")
    return round(number, 2)


def _ratio_text(greens: float, browns: float) -> str:
    if greens <= 0:
        return "No greens were entered, so no browns-to-greens ratio was calculated."
    ratio = round(browns / greens, 2)
    return (
        f"Simple browns-to-greens ratio by parts: {ratio:g}:1 (browns to greens). "
        "This is a rule of thumb, not a recipe or official limit."
    )


class CompostBrain:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "consent": default_consent(),
            "piles": [],
            "observations": [],
        }

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=CompostError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "consent": load_consent(state, CompostError),
            "piles": rows(state, "piles"),
            "observations": rows(state, "observations"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=CompostError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "compost-brain", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find_pile(self, state: Mapping[str, Any], pile_id: Any) -> Dict[str, Any]:
        ident = clean(pile_id, 60)
        for row in state["piles"]:
            if row.get("id") == ident:
                return row
        raise CompostError("pile not found: " + (ident or "(missing)"))

    @staticmethod
    def _hidden(row: Mapping[str, Any]) -> Dict[str, Any]:
        return {"id": row.get("id"), "content_hidden": True}

    def add_pile(
        self,
        name: Any,
        *,
        kind: Any = "hot",
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise CompostError("pile name cannot be empty")
        clean_kind = _kind(kind)
        clean_note = clean(note, MAX_NOTE)
        state = self._load()
        now = self._now()
        ensure_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=CompostRefused,
            error_cls=CompostError,
            now=now,
            message="Adding a compost pile needs explicit consent. Add --consent and --consent-by.",
        )
        if len(state["piles"]) >= MAX_PILES:
            raise CompostRefused("pile list is full; no piles were deleted")
        pile = {
            "id": new_id("pile", [row.get("id") for row in state["piles"]]),
            "name": clean_name,
            "kind": clean_kind,
            "note": clean_note,
            "created_at": now,
        }
        state["piles"].append(pile)
        self._save(state)
        self._log("action", "Compost pile added", clean_name, pile_id=pile["id"])
        return {
            "ok": True,
            "pile": pile,
            "consent": dict(state["consent"]),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def list_piles(self, *, include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        if consent_active(state["consent"]):
            return [dict(row) for row in state["piles"]]
        if include_hidden:
            return [self._hidden(row) for row in state["piles"]]
        return []

    def add_observation(
        self,
        pile_id: Any,
        *,
        greens: Any,
        browns: Any,
        moisture_pct: Any = "",
        temp_c: Any = "",
        turned: Any = "unknown",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        require_consent(
            state["consent"],
            CompostRefused,
            "Adding a compost observation needs active consent. Add a pile with --consent or renew consent first.",
        )
        pile = self._find_pile(state, pile_id)
        green_parts = finite_number(greens, "greens", error_cls=CompostError)
        brown_parts = finite_number(browns, "browns", error_cls=CompostError)
        if green_parts < 0 or green_parts > 1000 or brown_parts < 0 or brown_parts > 1000:
            raise CompostError("greens and browns must each be between 0 and 1000 parts by volume")
        if green_parts == 0 and brown_parts == 0:
            raise CompostError("greens and browns cannot both be zero")
        moisture = _optional_number(moisture_pct, "moisture-pct", 0, 100)
        temperature = _optional_number(temp_c, "temp-c", -40, 90)
        clean_turned = _turned(turned)
        clean_note = clean(note, MAX_NOTE)
        if len(state["observations"]) >= MAX_OBSERVATIONS:
            raise CompostRefused("observation list is full; no observations were deleted")
        ratio = round(brown_parts / green_parts, 2) if green_parts > 0 else None
        alerts: List[Dict[str, str]] = []
        if moisture is not None and moisture < 30:
            alerts.append(
                {
                    "type": "dry_pile",
                    "level": "watch",
                    "message": "Owner-recorded moisture is below 30 percent. Add water and mix. This is a simple rule of thumb, not a recipe.",
                }
            )
        if moisture is not None and moisture > 70:
            alerts.append(
                {
                    "type": "wet_pile",
                    "level": "watch",
                    "message": "Owner-recorded moisture is above 70 percent. Add browns and turn the pile. This is a simple rule of thumb, not a recipe.",
                }
            )
        if green_parts > 0 and brown_parts < green_parts:
            alerts.append(
                {
                    "type": "many_greens",
                    "level": "watch",
                    "message": "More greens than browns were entered. Add browns and mix. This is a simple rule of thumb, not a recipe.",
                }
            )
        ratio_text = _ratio_text(green_parts, brown_parts)
        now = self._now()
        row = {
            "id": new_id("obs", [item.get("id") for item in state["observations"]]),
            "pile_id": pile["id"],
            "at": now,
            "greens": round(green_parts, 2),
            "browns": round(brown_parts, 2),
            "ratio": ratio,
            "moisture_pct": moisture,
            "temp_c": temperature,
            "turned": clean_turned,
            "note": clean_note,
            "alerts": alerts,
            "created_at": now,
        }
        state["observations"].append(row)
        self._save(state)
        self._log(
            "observation",
            "Compost observation recorded",
            f"{pile['name']}: greens={row['greens']:g} browns={row['browns']:g}",
            pile_id=pile["id"],
            observation_id=row["id"],
        )
        return {
            "ok": True,
            "observation": row,
            "pile_id": pile["id"],
            "ratio_text": ratio_text,
            "alerts": alerts,
            "not_recipe": True,
            "limits": LIMITS,
            "safety": self.safety(),
        }

    def list_observations(
        self,
        *,
        pile_id: Any = "",
        include_hidden: bool = False,
    ) -> List[Dict[str, Any]]:
        state = self._load()
        if not consent_active(state["consent"]):
            if include_hidden:
                return [self._hidden(row) for row in state["observations"]]
            return []
        wanted = clean(pile_id, 60)
        out: List[Dict[str, Any]] = []
        for row in state["observations"]:
            if wanted and row.get("pile_id") != wanted:
                continue
            out.append(dict(row))
        return out

    def _alert_rows(self, state: Mapping[str, Any]) -> List[Dict[str, Any]]:
        alerts: List[Dict[str, Any]] = []
        for pile in state["piles"]:
            for row in state["observations"]:
                if row.get("pile_id") != pile.get("id"):
                    continue
                for alert in row.get("alerts") or []:
                    if isinstance(alert, Mapping):
                        item = dict(alert)
                        item["pile_id"] = pile.get("id")
                        item["pile_name"] = pile.get("name")
                        item["observation_id"] = row.get("id")
                        alerts.append(item)
        return alerts

    def coach(self) -> Dict[str, Any]:
        state = self._load()
        if not consent_active(state["consent"]):
            return {
                "ok": True,
                "content_hidden": True,
                "consent": dict(state["consent"]),
                "pile_count": 0,
                "observation_count": 0,
                "hidden_pile_count": len(state["piles"]),
                "hidden_observation_count": len(state["observations"]),
                "piles": [],
                "alerts": [],
                "not_recipe": True,
                "limits": LIMITS,
                "privacy_note": PRIVACY_NOTE,
                "safety": self.safety(),
                "sources": self.sources(),
            }
        summaries: List[Dict[str, Any]] = []
        for pile in state["piles"]:
            observations = [
                row for row in state["observations"] if row.get("pile_id") == pile.get("id")
            ]
            latest = observations[-1] if observations else None
            summaries.append(
                {
                    **dict(pile),
                    "observation_count": len(observations),
                    "latest_observation": dict(latest) if latest else None,
                }
            )
        return {
            "ok": True,
            "content_hidden": False,
            "consent": dict(state["consent"]),
            "pile_count": len(state["piles"]),
            "observation_count": len(state["observations"]),
            "hidden_pile_count": 0,
            "hidden_observation_count": 0,
            "piles": summaries,
            "alerts": self._alert_rows(state),
            "not_recipe": True,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def status(self) -> Dict[str, Any]:
        return self.coach()

    def revoke(self) -> Dict[str, Any]:
        state = self._load()
        if not consent_active(state["consent"]):
            raise CompostRefused("consent is already revoked")
        now = self._now()
        state["consent"]["active"] = False
        state["consent"]["revoked_at"] = now
        self._save(state)
        self._log("decision", "Compost consent revoked", "")
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "content_hidden": True,
            "hidden_pile_count": len(state["piles"]),
            "hidden_observation_count": len(state["observations"]),
            "message": "Consent revoked. Piles and observations are hidden and not deleted.",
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
            refused_cls=CompostRefused,
            error_cls=CompostError,
            now=now,
        )
        self._save(state)
        self._log("decision", "Compost consent renewed", "")
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "message": "Consent renewed. Piles and observations are visible again.",
        }

    def guide(self) -> Dict[str, Any]:
        steps = (
            "Mix greens for nitrogen with browns for carbon. The ratio note is a simple rule of thumb, not a recipe or official limit.",
            "Add water when the pile is dry. Add browns and turn it when the pile is wet or smells bad.",
            "Use gloves for raw manure or immature compost, discard gloves properly and wash hands with soap for at least 20 seconds afterward.",
            "Keep meat, bones, grease, dairy, pet waste, diseased plants, weeds with seeds, charcoal ash, coal ash, pressure-treated wood and pressed or plywood out of the pile.",
            "Keep children and pets away from the pile and tools. A warm or mature-looking pile is not a test result; check local extension guidance before using compost on edible crops.",
        )
        return {
            "ok": True,
            "greens": list(GREENS),
            "browns": list(BROWNS),
            "avoid": list(AVOID),
            "steps": list(steps),
            "not_recipe": True,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = ["Compost Brain (local notes and simple rules of thumb, not a recipe)"]
        if data.get("content_hidden"):
            lines.append("Details are hidden by revoked consent (or no active consent).")
            lines.append(
                f"Hidden piles: {data.get('hidden_pile_count', 0)}  "
                f"Hidden observations: {data.get('hidden_observation_count', 0)}"
            )
        else:
            lines.append(
                f"Piles: {data.get('pile_count', 0)}  Observations: {data.get('observation_count', 0)}"
            )
            for row in data.get("piles") or []:
                lines.append(
                    f"- {row.get('id')}  {row.get('name')}  kind={row.get('kind')}  "
                    f"observations={row.get('observation_count', 0)}"
                )
                latest = row.get("latest_observation")
                if latest:
                    lines.append(
                        f"  latest: greens={latest.get('greens'):g} browns={latest.get('browns'):g} "
                        f"ratio={latest.get('ratio')} moisture={latest.get('moisture_pct')} "
                        f"temp_c={latest.get('temp_c')} turned={latest.get('turned')}"
                    )
            for alert in data.get("alerts") or []:
                lines.append(f"  watch: {alert.get('message')}")
            lines.append("Coaching notes are simple rules of thumb, not a recipe or official limit.")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)

    def format_guide(self, data: Mapping[str, Any]) -> str:
        lines = ["Compost Brain guide (simple rules of thumb, not a recipe)"]
        lines.append("Greens: " + ", ".join(data.get("greens") or []))
        lines.append("Browns: " + ", ".join(data.get("browns") or []))
        lines.append("Keep out: " + ", ".join(data.get("avoid") or []))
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
            "pile-add",
            "pile-list",
            "obs-add",
            "obs-list",
            "coach",
            "guide",
            "revoke",
            "reconsent",
            "status",
            "safety",
            "sources",
        ],
        help="pile-add, pile-list, obs-add, obs-list, coach, guide, revoke, reconsent, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="pile name/id or pile id for obs-add")
    parser.add_argument("--pile", default="", help="pile id for obs-add, obs-list or obs-add")
    parser.add_argument("--name", default="", help="pile-add: pile name or label")
    parser.add_argument("--kind", default="hot", help="pile-add: " + ", ".join(PILE_KINDS))
    parser.add_argument("--greens", default="", help="obs-add: greens parts by volume (0-1000)")
    parser.add_argument("--browns", default="", help="obs-add: browns parts by volume (0-1000)")
    parser.add_argument("--moisture-pct", dest="moisture_pct", default="", help="obs-add: owner moisture percent (0-100)")
    parser.add_argument("--temp-c", dest="temp_c", default="", help="obs-add: owner temperature in Celsius (-40 to 90)")
    parser.add_argument("--turned", default="unknown", help="obs-add: " + ", ".join(TURNED_CHOICES))
    parser.add_argument("--note", default="", help="short note without addresses or personal contact details")
    parser.add_argument("--consent", action="store_true", help="explicit consent for a compost pile")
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
    brain = CompostBrain(workspace)
    try:
        if action == "pile-add":
            result = brain.add_pile(
                str(getattr(args, "name", "") or "").strip() or value,
                kind=getattr(args, "kind", "hot"),
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["pile"]
                print(f"Added compost pile {row['id']}  {row['name']}  kind={row['kind']}")
            return 0
        if action == "pile-list":
            list_rows = brain.list_piles(include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "piles": list_rows})
            elif not list_rows:
                print("No compost piles with active consent are saved.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(f"{row['id']}  {row['name']}  kind={row['kind']}")
            return 0
        if action == "obs-add":
            ident = str(getattr(args, "pile", "") or "").strip() or value
            result = brain.add_observation(
                ident,
                greens=getattr(args, "greens", ""),
                browns=getattr(args, "browns", ""),
                moisture_pct=getattr(args, "moisture_pct", ""),
                temp_c=getattr(args, "temp_c", ""),
                turned=getattr(args, "turned", "unknown"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["observation"]
                print(
                    f"Recorded compost observation {row['id']}  greens={row['greens']:g}  "
                    f"browns={row['browns']:g}  ratio={row['ratio']}"
                )
                print(result["ratio_text"])
                for alert in result.get("alerts") or []:
                    print("Watch: " + str(alert.get("message")))
            return 0
        if action == "obs-list":
            ident = str(getattr(args, "pile", "") or "").strip() or value
            list_rows = brain.list_observations(
                pile_id=ident,
                include_hidden=bool(getattr(args, "include_all", False)),
            )
            if as_json:
                print_json({"ok": True, "observations": list_rows})
            elif not list_rows:
                print("No compost observations are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(
                            f"{row['id']}  pile={row.get('pile_id')}  at={row.get('at')}  "
                            f"greens={row.get('greens'):g}  browns={row.get('browns'):g}  "
                            f"ratio={row.get('ratio')}"
                        )
            return 0
        if action in ("coach", "status"):
            data = brain.coach() if action == "coach" else brain.status()
            if as_json:
                print_json(data)
            else:
                print(brain.format_status(data))
            return 0
        if action == "guide":
            data = brain.guide()
            if as_json:
                print_json(data)
            else:
                print(brain.format_guide(data))
            return 0
        if action == "revoke":
            result = brain.revoke()
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "reconsent":
            result = brain.reconsent(
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "safety":
            block = brain.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = brain.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Compost Brain could not finish", "unknown action", as_json)
        return 2
    except CompostError as exc:
        fail("Compost Brain could not finish", str(exc), as_json, refused=isinstance(exc, CompostRefused))
        return 1 if isinstance(exc, CompostRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Compost Brain could not finish", str(exc), as_json)
        return 2


__all__ = [
    "AVOID",
    "BROWNS",
    "GREENS",
    "LIMITS",
    "PILE_KINDS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "TURNED_CHOICES",
    "CompostBrain",
    "CompostError",
    "CompostRefused",
    "add_arguments",
    "handle_cli",
]
