"""Scrap Metal Sorter: possible-match identification and cutting safety.

The identification table uses only owner-entered color, magnet test, spark
test and feel.  It gives possible matches, never proof: coatings, alloys,
mixed scrap and dirty surfaces can mislead.  Do not use it for selling,
engineering or disposal decisions.

Cutting safety
--------------
OffGrid gives no cutting settings, speeds or instructions.  It flags hazards
and refuses unsafe cutting plans: sealed containers, fuel tanks, unknown
contents, painted or coated metal with heat or sparks, and suspected lead,
mercury or radioactive contamination.  Cutting and grinding need training,
the right guards and PPE, ventilation and fire control.  When in doubt, do
not cut; ask a qualified scrap yard or tradesperson.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

from .field_p5common import (
    clean,
    fail,
    load_state,
    log_event,
    new_id,
    print_json,
    safety_block,
    safety_lines,
    save_state,
    stamp,
)
from .field_sources import source_records

STATE_FILENAME = "scrapmetal.json"
SCHEMA_VERSION = 1
MAX_ITEMS = 300
MAX_PLANS = 300
MAX_NAME = 150
MAX_NOTE = 500

MAGNET: Tuple[str, ...] = ("yes", "no", "weak", "unknown")
SPARK: Tuple[str, ...] = ("none", "short", "long", "unknown")
WEIGHT: Tuple[str, ...] = ("light", "medium", "heavy", "unknown")
METHODS: Tuple[str, ...] = ("none", "shears", "saw", "grinder", "torch")

SOURCE_IDS: Tuple[str, ...] = (
    "osha-1910-133",
    "osha-1910-212",
    "osha-1910-147",
    "osha-1910-106",
    "epa-hhw",
    "cdc-co",
)

LIMITS = (
    "Possible-match identification only; it is not proof of metal type or "
    "safety. Coating, alloy, dirt and mixed scrap can mislead. OffGrid gives "
    "no cutting settings or instructions and does not inspect scrap. Do not "
    "cut sealed containers, fuel tanks, cylinders or anything that held "
    "unknown chemicals. A cut plan also refuses items whose recorded tests "
    "suggest lead, and it needs a cutting method. Cutting needs training, "
    "guards, PPE, ventilation and "
    "fire control. Ask a qualified scrap yard or tradesperson when unsure. "
    "Data stays local."
)

PRIVACY_NOTE = (
    "Scrap items and cut plans stay on this machine. No account, cloud "
    "service, telemetry or marketplace is used."
)

SAFETY = safety_block(
    "scrap_sorting_and_cutting",
    why=(
        "Scrap can hide sealed pressure, fuel, chemicals, asbestos, lead or "
        "other hazards. Cutting or grinding makes flying sharp pieces, hot "
        "sparks, noise, metal fume and dust. Sparks and heat can ignite fuel, "
        "vapors, dust or coatings. Painted, coated or insulated scrap can "
        "release toxic fumes when heated. A sealed tank or drum can explode."
    ),
    recognize=(
        "A sealed drum, tank, cylinder, canister or container; a fuel or oil "
        "smell; unknown liquid or residue; a valve, cap or pipe stub; a "
        "battery, airbag or pressurized part; painted, plastic-coated or "
        "insulated metal; white or flaking dust; heavy soft dull metal that "
        "could be lead; a missing guard, wrong blade or no eye protection; "
        "sparks near fuel, rags or dust."
    ),
    safe_procedure=(
        "Sort by magnet, color and the spark test only in a safe, clear area "
        "with eye protection, and treat every match as a guess. Keep sealed "
        "containers, tanks, cylinders, batteries and unknown scrap out of the "
        "cut pile. Never cut sealed or fuel-bearing items, painted or coated "
        "material with heat, or scrap that may contain lead, mercury or "
        "asbestos. Cut only clean, solid, known scrap if you are trained and "
        "the machine has its guard. Wear eye and face protection, hearing "
        "protection, gloves and flame-resistant clothing; ventilate fumes; "
        "keep a fire extinguisher nearby; clear all fuel, rags and dust; and "
        "lock out power before changing blades. Take hazardous scrap to a "
        "household hazardous waste site or scrap yard that accepts it."
    ),
    stop_and_get_help=(
        "Do not cut if the item is sealed, holds fuel or unknown material, is "
        "painted or coated and would be heated, or may contain lead, mercury "
        "or asbestos. Stop for smoke, fire, sparks near fuel, fumes, eye or "
        "skin injury, a cut, or a trapped or swollen container. Get to fresh "
        "air and call local emergency services for fire, trouble breathing, "
        "an explosion risk or a serious injury."
    ),
    source_ids=SOURCE_IDS,
)

COLORS: Tuple[str, ...] = (
    "gray",
    "silver",
    "white",
    "black",
    "rust",
    "dark_gray",
    "dull_gray",
    "red",
    "orange",
    "yellow",
    "gold",
    "brown",
    "green",
    "unknown",
)

PROFILES: Tuple[Dict[str, Any], ...] = (
    {
        "metal": "iron or steel",
        "magnet": ("yes",),
        "colors": ("gray", "black", "rust", "dark_gray"),
        "sparks": ("short",),
        "note": "Magnetic and often rusts; may be painted or coated.",
    },
    {
        "metal": "cast iron",
        "magnet": ("yes",),
        "colors": ("dark_gray", "black", "rust"),
        "sparks": ("short", "none"),
        "note": "Magnetic, dark and often thick; can be brittle.",
    },
    {
        "metal": "stainless steel",
        "magnet": ("no", "weak"),
        "colors": ("silver", "gray"),
        "sparks": ("short", "none"),
        "note": "Often non-magnetic or weakly magnetic; some grades are magnetic.",
    },
    {
        "metal": "aluminum",
        "magnet": ("no",),
        "colors": ("silver", "white", "gray"),
        "sparks": ("none",),
        "note": "Non-magnetic and light; white dust or oxide is common.",
    },
    {
        "metal": "copper",
        "magnet": ("no",),
        "colors": ("red", "orange", "brown"),
        "sparks": ("none",),
        "note": "Non-magnetic; bare copper is reddish-orange, and wire may be insulated.",
    },
    {
        "metal": "brass or bronze",
        "magnet": ("no",),
        "colors": ("yellow", "gold", "brown"),
        "sparks": ("none",),
        "note": "Non-magnetic yellow or brown metal; coatings can look similar.",
    },
    {
        "metal": "lead",
        "magnet": ("no",),
        "colors": ("dull_gray", "gray", "white"),
        "sparks": ("none",),
        "note": "Non-magnetic, heavy and soft; treat unknown dull gray heavy scrap as a lead risk.",
    },
    {
        "metal": "zinc",
        "magnet": ("no",),
        "colors": ("dull_gray", "gray"),
        "sparks": ("none",),
        "note": "Non-magnetic dull gray; galvanized coatings can release fumes when heated.",
    },
)


class ScrapMetalError(ValueError):
    """A plain-language scrap sorter input problem."""


class ScrapMetalRefused(ScrapMetalError):
    """A cut plan was refused because a hazard was flagged."""


def _choice(value: Any, options: Tuple[str, ...], label: str) -> str:
    text = clean(value, 30).lower().replace(" ", "_").replace("-", "_")
    if text not in options:
        raise ScrapMetalError(f"{label} must be one of: " + ", ".join(options))
    return text


def _color(value: Any) -> str:
    text = clean(value, 30).lower().replace(" ", "_").replace("-", "_")
    if text == "grey":
        text = "gray"
    if text == "darkgrey":
        text = "dark_gray"
    if text == "dullgrey":
        text = "dull_gray"
    if text not in COLORS:
        raise ScrapMetalError("color must be one of: " + ", ".join(COLORS))
    return text


def _lead_suspect(item: Mapping[str, Any]) -> bool:
    """Return True when the item's recorded tests match the lead profile."""
    return (
        item.get("magnet") == "no"
        and item.get("weight") == "heavy"
        and item.get("spark") in ("none", "unknown")
        and item.get("color") in ("dull_gray", "gray", "white", "unknown")
    )


class ScrapMetalSorter:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return {"version": SCHEMA_VERSION, "items": [], "cut_plans": []}
        return {
            "version": SCHEMA_VERSION,
            "items": [dict(row) for row in state.get("items", []) if isinstance(row, dict)]
            if isinstance(state.get("items"), list)
            else [],
            "cut_plans": [dict(row) for row in state.get("cut_plans", []) if isinstance(row, dict)]
            if isinstance(state.get("cut_plans"), list)
            else [],
        }

    def _save(self, state: Dict[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, state, error_cls=ScrapMetalError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "scrap-metal", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def add_item(
        self,
        name: Any,
        *,
        color: Any = "unknown",
        magnet: Any = "unknown",
        spark: Any = "unknown",
        weight: Any = "unknown",
        description: Any = "",
    ) -> Dict[str, Any]:
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise ScrapMetalError("item name cannot be empty")
        chosen_color = _color(color)
        chosen_magnet = _choice(magnet, MAGNET, "magnet")
        chosen_spark = _choice(spark, SPARK, "spark")
        chosen_weight = _choice(weight, WEIGHT, "weight")
        state = self._load()
        if len(state["items"]) >= MAX_ITEMS:
            raise ScrapMetalRefused("item list is full; no items were deleted")
        item = {
            "id": new_id("scrap", [row.get("id") for row in state["items"]]),
            "name": clean_name,
            "color": chosen_color,
            "magnet": chosen_magnet,
            "spark": chosen_spark,
            "weight": chosen_weight,
            "description": clean(description, MAX_NOTE),
            "created_at": self._now(),
        }
        state["items"].append(item)
        self._save(state)
        self._log("observation", "Scrap item added", clean_name, item_id=item["id"])
        return {"ok": True, "item": item, "limits": LIMITS, "privacy_note": PRIVACY_NOTE}

    def _find_item(self, state: Mapping[str, Any], item_id: Any) -> Dict[str, Any]:
        ident = clean(item_id, 60)
        for row in state["items"]:
            if row.get("id") == ident:
                return row
        raise ScrapMetalError("scrap item not found: " + (ident or "(missing)"))

    def list_items(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._load()["items"]]

    def identify(
        self,
        item_id: Any = "",
        *,
        color: Any = None,
        magnet: Any = None,
        spark: Any = None,
        weight: Any = None,
    ) -> Dict[str, Any]:
        if item_id:
            item = self._find_item(self._load(), item_id)
        else:
            item = {
                "id": "",
                "name": "Unnamed scrap",
                "color": "unknown",
                "magnet": "unknown",
                "spark": "unknown",
                "weight": "unknown",
            }
        colors = _color(color) if color not in (None, "") else item.get("color", "unknown")
        mag = _choice(magnet, MAGNET, "magnet") if magnet not in (None, "") else item.get("magnet", "unknown")
        spk = _choice(spark, SPARK, "spark") if spark not in (None, "") else item.get("spark", "unknown")
        wgt = _choice(weight, WEIGHT, "weight") if weight not in (None, "") else item.get("weight", "unknown")
        matches: List[Dict[str, Any]] = []
        for profile in PROFILES:
            score = 0
            tested = 0
            if mag != "unknown":
                tested += 1
                if mag in profile["magnet"]:
                    score += 1
            if colors != "unknown":
                tested += 1
                if colors in profile["colors"]:
                    score += 1
            if spk != "unknown":
                tested += 1
                if spk in profile["sparks"]:
                    score += 1
            if wgt != "unknown":
                tested += 1
                if profile["metal"] == "lead" and wgt == "heavy":
                    score += 1
                if profile["metal"] == "aluminum" and wgt == "light":
                    score += 1
            if tested and score >= max(1, tested - 1):
                matches.append(
                    {
                        "metal": profile["metal"],
                        "score": score,
                        "tested": tested,
                        "note": profile["note"],
                        "possibility": "possible" if score >= 2 else "weak possible",
                    }
                )
        matches.sort(key=lambda row: (-int(row["score"]), str(row["metal"])))
        return {
            "ok": True,
            "item": {**item, "color": colors, "magnet": mag, "spark": spk, "weight": wgt},
            "matches": matches[:4],
            "note": (
                "Possible matches only, not proof of metal type. Coatings, alloys, "
                "dirt and mixed scrap can mislead. Do not use this for selling, "
                "engineering or disposal decisions."
            ),
            "limits": LIMITS,
            "safety": self.safety(),
        }

    def cut_plan(
        self,
        item_id: Any,
        *,
        method: Any = "none",
        sealed: bool = False,
        fuel: bool = False,
        unknown_contents: bool = False,
        coated: bool = False,
        painted: bool = False,
        lead_risk: bool = False,
        battery_or_pressure: bool = False,
        note: Any = "",
    ) -> Dict[str, Any]:
        if not clean(item_id, 60):
            raise ScrapMetalError("cut-plan needs an item id; add the item first with item-add and pass --item")
        state = self._load()
        item = self._find_item(state, item_id)
        chosen = _choice(method, METHODS, "method")
        refusals: List[str] = []
        warnings: List[str] = []
        hot_or_spark = chosen in ("grinder", "torch")
        if sealed or battery_or_pressure:
            refusals.append("Sealed container, pressure vessel, cylinder, battery or airbag part: do not cut or open.")
        if fuel:
            refusals.append("Fuel, oil or flammable residue: do not cut. Drain and clear fuel only through a qualified handler.")
        if unknown_contents:
            refusals.append("Unknown contents or residue: do not cut. Treat it as hazardous and ask a qualified scrap yard or hazardous waste site.")
        if lead_risk:
            refusals.append("Possible lead, mercury, asbestos or radioactive contamination: do not cut or grind. Get expert identification.")
        elif _lead_suspect(item):
            refusals.append(
                "Item tests (non-magnetic, heavy, dull gray and no sparks) suggest "
                "possible lead: do not cut or grind. Get expert identification."
            )
        if hot_or_spark and (coated or painted):
            refusals.append("Painted or coated metal with heat or sparks can release toxic fumes: do not torch or grind it.")
        if chosen == "torch":
            refusals.append("Torch cutting is refused by this coach. It needs trained hot-work controls and fire watch.")
        if chosen in ("saw", "grinder", "shears"):
            warnings.append("Cutting needs training, correct guards, PPE, ventilation and fire control. OffGrid gives no settings or instructions.")
        if chosen == "none":
            refusals.append(
                "No cutting method selected: this is not a cut plan. Choose a method "
                "only after the item passes safety checks."
            )
        allowed = not refusals
        plan = {
            "id": new_id("cut", [row.get("id") for row in state["cut_plans"]]),
            "item_id": item.get("id", ""),
            "item_name": item.get("name", ""),
            "method": chosen,
            "allowed": allowed,
            "refusals": refusals,
            "warnings": warnings,
            "note": clean(note, MAX_NOTE),
            "created_at": self._now(),
            "required_ppe": [
                "eye and face protection",
                "hearing protection",
                "cut-resistant gloves",
                "flame-resistant clothing where heat or sparks are possible",
            ],
            "fire_control": [
                "clear fuel, rags, cardboard and dust",
                "keep a suitable fire extinguisher nearby",
                "use a clear, ventilated area away from buildings and vegetation",
            ],
        }
        if len(state["cut_plans"]) >= MAX_PLANS:
            raise ScrapMetalRefused("cut plan list is full; no cut plans were deleted")
        state["cut_plans"].append(plan)
        self._save(state)
        self._log(
            "decision" if allowed else "alert",
            "Scrap cut plan " + ("allowed with warnings" if allowed else "refused"),
            item.get("name", "") + " method=" + chosen,
            plan_id=plan["id"],
        )
        return {
            "ok": True,
            "plan": plan,
            "allowed": allowed,
            "safety": self.safety(),
            "limits": LIMITS,
            "note": "A cut plan is safety coaching only. It is not permission to cut and gives no cutting settings.",
        }

    def status(self) -> Dict[str, Any]:
        state = self._load()
        return {
            "ok": True,
            "item_count": len(state["items"]),
            "cut_plan_count": len(state["cut_plans"]),
            "items": [dict(row) for row in state["items"]],
            "cut_plans": [dict(row) for row in state["cut_plans"]],
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Scrap Metal Sorter",
            f"Items: {data.get('item_count', 0)}  Cut plans: {data.get('cut_plan_count', 0)}",
        ]
        for row in data.get("items") or []:
            lines.append(
                f"- {row['id']}  {row['name']}  color={row['color']}  magnet={row['magnet']}  "
                f"spark={row['spark']}  weight={row['weight']}"
            )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["item-add", "item-list", "identify", "cut-plan", "status", "safety", "sources"],
        help="item-add, item-list, identify, cut-plan, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="item name or id")
    parser.add_argument("--item", default="", help="item id")
    parser.add_argument("--name", default="", help="item-add: scrap item name")
    parser.add_argument("--color", default="unknown", help="item-add or identify: " + ", ".join(COLORS))
    parser.add_argument("--magnet", default="unknown", help="item-add or identify: " + ", ".join(MAGNET))
    parser.add_argument("--spark", default="unknown", help="item-add or identify: " + ", ".join(SPARK))
    parser.add_argument("--weight", default="unknown", help="item-add or identify: " + ", ".join(WEIGHT))
    parser.add_argument("--method", default="none", help="cut-plan: " + ", ".join(METHODS))
    parser.add_argument("--sealed", action="store_true", help="cut-plan: sealed container or vessel")
    parser.add_argument("--fuel", action="store_true", help="cut-plan: fuel or flammable residue")
    parser.add_argument("--unknown-contents", dest="unknown_contents", action="store_true", help="cut-plan: unknown contents or residue")
    parser.add_argument("--coated", action="store_true", help="cut-plan: coated or plated metal")
    parser.add_argument("--painted", action="store_true", help="cut-plan: painted metal")
    parser.add_argument("--lead-risk", dest="lead_risk", action="store_true", help="cut-plan: possible lead, mercury, asbestos or radioactive contamination")
    parser.add_argument("--battery-or-pressure", dest="battery_or_pressure", action="store_true", help="cut-plan: battery, cylinder or airbag part")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    sorter = ScrapMetalSorter(workspace)
    try:
        if action == "item-add":
            result = sorter.add_item(
                str(getattr(args, "name", "") or "").strip() or value,
                color=getattr(args, "color", "unknown"),
                magnet=getattr(args, "magnet", "unknown"),
                spark=getattr(args, "spark", "unknown"),
                weight=getattr(args, "weight", "unknown"),
                description=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                item = result["item"]
                print(f"Added {item['id']}  {item['name']}  color={item['color']} magnet={item['magnet']} spark={item['spark']}")
                print(LIMITS)
            return 0
        if action == "item-list":
            rows = sorter.list_items()
            if as_json:
                print_json({"ok": True, "items": rows})
            elif not rows:
                print("No scrap items are saved yet.")
            else:
                for row in rows:
                    print(f"{row['id']}  {row['name']}  color={row['color']}  magnet={row['magnet']}  spark={row['spark']}")
            return 0
        if action == "identify":
            ident = str(getattr(args, "item", "") or "").strip() or value
            result = sorter.identify(
                ident,
                color=getattr(args, "color", None) if getattr(args, "color", "unknown") != "unknown" else None,
                magnet=getattr(args, "magnet", None) if getattr(args, "magnet", "unknown") != "unknown" else None,
                spark=getattr(args, "spark", None) if getattr(args, "spark", "unknown") != "unknown" else None,
                weight=getattr(args, "weight", None) if getattr(args, "weight", "unknown") != "unknown" else None,
            )
            if as_json:
                print_json(result)
            else:
                print(f"Possible matches for {result['item'].get('name', 'scrap')}:")
                for row in result.get("matches") or []:
                    print(f"- {row['metal']} ({row['possibility']}): {row['note']}")
                if not result.get("matches"):
                    print("- No close match. Treat the item as unknown and do not cut it.")
                print(result["note"])
            return 0
        if action == "cut-plan":
            ident = str(getattr(args, "item", "") or "").strip() or value
            result = sorter.cut_plan(
                ident,
                method=getattr(args, "method", "none"),
                sealed=bool(getattr(args, "sealed", False)),
                fuel=bool(getattr(args, "fuel", False)),
                unknown_contents=bool(getattr(args, "unknown_contents", False)),
                coated=bool(getattr(args, "coated", False)),
                painted=bool(getattr(args, "painted", False)),
                lead_risk=bool(getattr(args, "lead_risk", False)),
                battery_or_pressure=bool(getattr(args, "battery_or_pressure", False)),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                plan = result["plan"]
                print(("ALLOWED WITH WARNINGS" if plan["allowed"] else "REFUSED") + f"  {plan['item_name']}  method={plan['method']}")
                for refusal in plan["refusals"]:
                    print("REFUSED: " + refusal)
                for warning in plan["warnings"]:
                    print("WARNING: " + warning)
                print(result["note"])
                print("Stop: " + str(result["safety"]["stop_and_get_help"]))
            return 0 if result["allowed"] else 1
        if action == "status":
            data = sorter.status()
            if as_json:
                print_json(data)
            else:
                print(sorter.format_status(data))
            return 0
        if action == "safety":
            block = sorter.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = sorter.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Scrap Metal Sorter could not finish", "unknown action", as_json)
        return 2
    except ScrapMetalError as exc:
        fail(
            "Scrap Metal Sorter could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, ScrapMetalRefused),
        )
        return 1 if isinstance(exc, ScrapMetalRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Scrap Metal Sorter could not finish", str(exc), as_json)
        return 2


__all__ = [
    "COLORS",
    "LIMITS",
    "MAGNET",
    "METHODS",
    "PRIVACY_NOTE",
    "PROFILES",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "SPARK",
    "STATE_FILENAME",
    "ScrapMetalError",
    "ScrapMetalRefused",
    "ScrapMetalSorter",
    "WEIGHT",
    "add_arguments",
    "handle_cli",
]
