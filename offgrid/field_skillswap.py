"""Skill Swap Board: neighbors offer and need skills, with a local ledger.

This is a local, consent-based board.  A neighbor appears only when they gave
explicit consent.  The ledger records swaps of skills and time.  It has no
prices, payments, money, accounts, cloud sync or telemetry, and it never sells
commons resources.  A skill label does not prove a person is trained, licensed
or insured.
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

STATE_FILENAME = "skillswap.json"
SCHEMA_VERSION = 1
MAX_NEIGHBORS = 200
MAX_SWAPS = 500
MAX_NAME = 120
MAX_AREA = 100
MAX_NOTE = 300
MAX_SKILLS = 20

SOURCE_IDS: Tuple[str, ...] = (
    "ready-plan",
    "osha-1910-133",
    "osha-1910-212",
    "cdc-older-adult-falls",
    "nws-heat",
    "nws-cold",
)

LIMITS = (
    "OffGrid does not verify identities, skills, licenses or insurance. No "
    "prices, payments, money or commons-resource sales are recorded. A "
    "neighbor appears only with explicit consent and can withdraw it; "
    "withdrawn entries and swaps are hidden, not deleted. This board is for "
    "simple, low-risk help. Fire, gas, electrical, tree, roof, water rescue "
    "and medical work needs a qualified professional or local emergency "
    "services. Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Neighbor names, area labels, skills, contact preferences and swap history "
    "stay on this machine. No account, cloud service, telemetry or location "
    "tracking is used."
)

SAFETY = safety_block(
    "skill_swap_consent_and_hazards",
    why=(
        "Sharing names, skills or contact preferences without consent can harm "
        "someone. An untrained volunteer can be hurt by fire, electricity, gas, "
        "height, machinery, lifted loads or extreme weather. A skill label does "
        "not prove a person is trained, licensed or insured. Pressure to trade "
        "or hidden payment can damage trust in a commons."
    ),
    recognize=(
        "A neighbor listed without consent; pressure to share a phone number, "
        "address or location; a task with fire, electricity, gas, height, flood "
        "water, machinery or heavy lifting; a helper who seems unsure or "
        "unprepared; a request for money, prices or payment; extreme heat or "
        "cold; someone who withdraws consent."
    ),
    safe_procedure=(
        "Record only a person who opted in and only the skills and contact "
        "preference they agreed to share. Keep the board free of money, prices "
        "and payments. Match simple, low-risk tasks such as a welfare check, a "
        "meal, a ride, pet care or basic tool help. For fire, gas, electrical, "
        "tree, roof, water rescue or medical work, call a qualified professional "
        "or local emergency services. Check on older adults and people who live "
        "alone, and plan for heat and cold. Revoke consent when asked and keep "
        "the record hidden."
    ),
    stop_and_get_help=(
        "Call local emergency services for fire, smoke, a gas leak, a downed "
        "power line, a medical emergency, a fall with injury or someone in "
        "flood water. Stop any task that feels unsafe. Do not share private "
        "details without consent or accept money for a commons resource."
    ),
    source_ids=SOURCE_IDS,
)


class SkillSwapError(ValueError):
    """A plain-language skill swap input problem."""


class SkillSwapRefused(SkillSwapError):
    """An owner action was refused to keep consent, safety or limits honest."""


def _items(value: Any, *, limit: int = MAX_SKILLS, item_limit: int = 60) -> List[str]:
    out: List[str] = []
    seen: set = set()
    for raw in str(value or "").replace(";", ",").split(","):
        item = clean(raw, item_limit)
        if item and item.casefold() not in seen:
            seen.add(item.casefold())
            out.append(item)
    if len(out) > limit:
        raise SkillSwapError(f"at most {limit} skills can be listed")
    return out


def _skill_key(value: Any) -> str:
    return clean(value, 80).casefold()


class SkillSwapBoard:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {"version": SCHEMA_VERSION, "neighbors": [], "swaps": []}

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return self._default()
        return {
            "version": SCHEMA_VERSION,
            "neighbors": [dict(row) for row in state.get("neighbors", []) if isinstance(row, dict)]
            if isinstance(state.get("neighbors"), list)
            else [],
            "swaps": [dict(row) for row in state.get("swaps", []) if isinstance(row, dict)]
            if isinstance(state.get("swaps"), list)
            else [],
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=SkillSwapError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "skill-swap", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find(self, state: Mapping[str, Any], neighbor_id: Any) -> Dict[str, Any]:
        ident = clean(neighbor_id, 60)
        for row in state["neighbors"]:
            if row.get("id") == ident:
                return row
        raise SkillSwapError("neighbor not found: " + (ident or "(missing)"))

    @staticmethod
    def _neighbor_view(row: Mapping[str, Any]) -> Dict[str, Any]:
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

    def add_neighbor(
        self,
        name: Any,
        *,
        offered: Any = "",
        needed: Any = "",
        area: Any = "",
        contact_preference: Any = "",
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        if consent is not True:
            raise SkillSwapRefused(
                "Listing a neighbor on the skill swap board needs explicit consent. "
                "Add --consent and --consent-by."
            )
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise SkillSwapError("neighbor name or label cannot be empty")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise SkillSwapError("consent-by is required: name the person who gave consent")
        clean_offered = _items(offered)
        clean_needed = _items(needed)
        if not clean_offered and not clean_needed:
            raise SkillSwapError("add at least one offered or needed skill")
        state = self._load()
        if len(state["neighbors"]) >= MAX_NEIGHBORS:
            raise SkillSwapRefused("neighbor list is full; no neighbors were deleted")
        neighbor = {
            "id": new_id("neighbor", [row.get("id") for row in state["neighbors"]]),
            "name": clean_name,
            "consent": True,
            "consent_by": by,
            "consent_at": self._now(),
            "revoked_at": "",
            "area": clean(area, MAX_AREA) or "Unassigned",
            "offered": clean_offered,
            "needed": clean_needed,
            "contact_preference": clean(contact_preference, MAX_NOTE),
            "note": clean(note, MAX_NOTE),
            "created_at": self._now(),
        }
        state["neighbors"].append(neighbor)
        self._save(state)
        self._log("decision", "Skill swap consent recorded", clean_name, neighbor_id=neighbor["id"])
        return {"ok": True, "neighbor": dict(neighbor), "limits": LIMITS, "privacy_note": PRIVACY_NOTE}

    def list_neighbors(self, *, include_revoked: bool = False) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for row in self._load()["neighbors"]:
            if row.get("consent") or include_revoked:
                out.append(self._neighbor_view(row))
        return out

    def revoke(self, neighbor_id: Any) -> Dict[str, Any]:
        state = self._load()
        row = self._find(state, neighbor_id)
        if not row.get("consent"):
            raise SkillSwapRefused("that neighbor consent is already revoked")
        row["consent"] = False
        row["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Skill swap consent revoked", "", neighbor_id=row["id"])
        return {
            "ok": True,
            "neighbor": self._neighbor_view(row),
            "message": "Consent revoked. That neighbor and their details are hidden and not deleted.",
        }

    def reconsent(self, neighbor_id: Any, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        if consent is not True:
            raise SkillSwapRefused("Renewing consent needs --consent and --consent-by.")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise SkillSwapError("consent-by is required")
        state = self._load()
        row = self._find(state, neighbor_id)
        row["consent"] = True
        row["consent_by"] = by
        row["consent_at"] = self._now()
        row["revoked_at"] = ""
        self._save(state)
        self._log("decision", "Skill swap consent renewed", "", neighbor_id=row["id"])
        return {"ok": True, "neighbor": dict(row)}

    def board(self) -> Dict[str, Any]:
        rows = [row for row in self.list_neighbors() if row.get("consent")]
        offered: Dict[str, List[Dict[str, Any]]] = {}
        needed: Dict[str, List[Dict[str, Any]]] = {}
        for row in rows:
            for skill in row.get("offered") or []:
                offered.setdefault(skill, []).append(
                    {"neighbor_id": row["id"], "name": row["name"], "area": row.get("area", ""),
                     "contact_preference": row.get("contact_preference", "")}
                )
            for skill in row.get("needed") or []:
                needed.setdefault(skill, []).append(
                    {"neighbor_id": row["id"], "name": row["name"], "area": row.get("area", "")}
                )
        offered_sorted = [
            {"skill": skill, "people": members}
            for skill, members in sorted(offered.items(), key=lambda item: item[0].casefold())
        ]
        needed_sorted = [
            {"skill": skill, "people": members}
            for skill, members in sorted(needed.items(), key=lambda item: item[0].casefold())
        ]
        return {
            "ok": True,
            "opt_in_count": len(rows),
            "offered": offered_sorted,
            "needed": needed_sorted,
            "money_involved": False,
            "prices_recorded": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def matches(self) -> List[Dict[str, Any]]:
        rows = [row for row in self._load()["neighbors"] if row.get("consent")]
        found: List[Dict[str, Any]] = []
        for giver in rows:
            for skill in giver.get("offered") or []:
                key = _skill_key(skill)
                for taker in rows:
                    if taker.get("id") == giver.get("id"):
                        continue
                    for wanted in taker.get("needed") or []:
                        if _skill_key(wanted) == key:
                            found.append(
                                {
                                    "skill": skill,
                                    "from_id": giver["id"],
                                    "from_name": giver["name"],
                                    "from_area": giver.get("area", ""),
                                    "to_id": taker["id"],
                                    "to_name": taker["name"],
                                    "to_area": taker.get("area", ""),
                                    "contact_preference": giver.get("contact_preference", ""),
                                }
                            )
        found.sort(key=lambda row: (str(row["skill"]).casefold(), row["from_name"].casefold(), row["to_name"].casefold()))
        return found

    def record_swap(self, from_id: Any, to_id: Any, skill: Any, *, note: Any = "") -> Dict[str, Any]:
        ident_from = clean(from_id, 60)
        ident_to = clean(to_id, 60)
        giver = self._find(self._load(), ident_from)
        taker = self._find(self._load(), ident_to)
        if not giver.get("consent") or not taker.get("consent"):
            raise SkillSwapRefused("both neighbors need active consent before a swap can be recorded")
        if giver["id"] == taker["id"]:
            raise SkillSwapError("choose two different neighbors for a swap")
        clean_skill = clean(skill, 80)
        if not clean_skill:
            raise SkillSwapError("swap skill cannot be empty")
        key = _skill_key(clean_skill)
        if key not in {_skill_key(item) for item in giver.get("offered") or []}:
            raise SkillSwapRefused(f"{giver['name']} did not list {clean_skill} as offered")
        if key not in {_skill_key(item) for item in taker.get("needed") or []}:
            raise SkillSwapRefused(f"{taker['name']} did not list {clean_skill} as needed")
        state = self._load()
        if len(state["swaps"]) >= MAX_SWAPS:
            raise SkillSwapRefused("swap ledger is full; no swaps were deleted")
        swap = {
            "id": new_id("swap", [row.get("id") for row in state["swaps"]]),
            "from_id": giver["id"],
            "from_name": giver["name"],
            "to_id": taker["id"],
            "to_name": taker["name"],
            "skill": clean_skill,
            "note": clean(note, MAX_NOTE),
            "status": "recorded",
            "created_at": self._now(),
        }
        state["swaps"].append(swap)
        self._save(state)
        self._log("action", "Skill swap recorded", f"{giver['name']} -> {taker['name']}: {clean_skill}", swap_id=swap["id"])
        return {
            "ok": True,
            "swap": dict(swap),
            "money_involved": False,
            "note": "Recorded locally. No money or payment is involved.",
            "limits": LIMITS,
        }

    def swaps(self) -> List[Dict[str, Any]]:
        state = self._load()
        active_ids = {row["id"] for row in state["neighbors"] if row.get("consent")}
        out: List[Dict[str, Any]] = []
        for row in state["swaps"]:
            visible = row.get("from_id") in active_ids and row.get("to_id") in active_ids
            if visible:
                item = dict(row)
                item["content_hidden"] = False
                out.append(item)
            else:
                out.append(
                    {
                        "id": row.get("id"),
                        "status": row.get("status", "recorded"),
                        "created_at": row.get("created_at", ""),
                        "content_hidden": True,
                    }
                )
        return out

    def status(self) -> Dict[str, Any]:
        neighbors = self.list_neighbors(include_revoked=True)
        active = [row for row in neighbors if row.get("consent")]
        swaps = self.swaps()
        return {
            "ok": True,
            "neighbor_count": len(active),
            "revoked_count": len(neighbors) - len(active),
            "swap_count": len(swaps),
            "money_involved": False,
            "prices_recorded": False,
            "matches": self.matches(),
            "neighbors": active,
            "swaps": swaps,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Skill Swap Board (no money)",
            f"Opt-in neighbors: {data.get('neighbor_count', 0)}  Revoked: {data.get('revoked_count', 0)}  "
            f"Matches: {len(data.get('matches') or [])}  Recorded swaps: {data.get('swap_count', 0)}",
        ]
        for row in data.get("neighbors") or []:
            lines.append(
                f"- {row['id']}  {row['name']}  area={row.get('area')}  "
                f"offered={', '.join(row.get('offered') or []) or '-'}  "
                f"needed={', '.join(row.get('needed') or []) or '-'}"
            )
        for match in data.get("matches") or []:
            lines.append(
                f"  Match: {match['from_name']} offers {match['skill']} -> {match['to_name']} needs it"
            )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "neighbor-add",
            "neighbor-list",
            "neighbor-revoke",
            "neighbor-reconsent",
            "match",
            "board",
            "swap-add",
            "swap-list",
            "status",
            "safety",
            "sources",
        ],
        help="neighbor-add, neighbor-list, neighbor-revoke, neighbor-reconsent, match, board, swap-add, swap-list, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="neighbor name or id")
    parser.add_argument("--neighbor", default="", help="neighbor id")
    parser.add_argument("--name", default="", help="neighbor-add: neighbor name or label")
    parser.add_argument("--offered", default="", help="neighbor-add: comma-separated skills offered")
    parser.add_argument("--needed", default="", help="neighbor-add: comma-separated skills needed")
    parser.add_argument("--area", default="", help="neighbor-add: coarse area label")
    parser.add_argument("--contact-preference", dest="contact_preference", default="", help="how the neighbor agrees to be contacted")
    parser.add_argument("--consent", action="store_true", help="explicit consent to list this neighbor")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--from", dest="from_id", default="", help="swap-add: neighbor offering the skill")
    parser.add_argument("--to", dest="to_id", default="", help="swap-add: neighbor needing the skill")
    parser.add_argument("--skill", default="", help="swap-add: skill swapped")
    parser.add_argument("--all", dest="include_all", action="store_true", help="neighbor-list: include revoked records")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    board = SkillSwapBoard(workspace)
    try:
        if action == "neighbor-add":
            result = board.add_neighbor(
                str(getattr(args, "name", "") or "").strip() or value,
                offered=getattr(args, "offered", ""),
                needed=getattr(args, "needed", ""),
                area=getattr(args, "area", ""),
                contact_preference=getattr(args, "contact_preference", ""),
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["neighbor"]
                print(
                    f"Added {row['id']}  {row['name']}  offered={', '.join(row['offered']) or '-'}  "
                    f"needed={', '.join(row['needed']) or '-'}"
                )
                print("No money is involved.")
            return 0
        if action == "neighbor-list":
            rows = board.list_neighbors(include_revoked=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "neighbors": rows})
            elif not rows:
                print("No opt-in neighbors are saved.")
            else:
                for row in rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  consent=False  (details hidden)")
                    else:
                        print(
                            f"{row.get('id')}  {row.get('name')}  area={row.get('area')}  "
                            f"offered={', '.join(row.get('offered') or []) or '-'}  "
                            f"needed={', '.join(row.get('needed') or []) or '-'}"
                        )
            return 0
        if action == "neighbor-revoke":
            ident = str(getattr(args, "neighbor", "") or "").strip() or value
            result = board.revoke(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "neighbor-reconsent":
            ident = str(getattr(args, "neighbor", "") or "").strip() or value
            result = board.reconsent(
                ident,
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for " + str(result["neighbor"]["name"]))
            return 0
        if action == "board":
            data = board.board()
            if as_json:
                print_json(data)
            else:
                print("Skill Swap Board (no money)")
                for group in data.get("offered") or []:
                    print(f"OFFERED {group['skill']}: " + ", ".join(row["name"] for row in group["people"]))
                for group in data.get("needed") or []:
                    print(f"NEEDED  {group['skill']}: " + ", ".join(row["name"] for row in group["people"]))
                if not data.get("offered") and not data.get("needed"):
                    print("No skills are on the board yet.")
                print(str(data.get("limits", LIMITS)))
            return 0
        if action == "match":
            rows = board.matches()
            if as_json:
                print_json({"ok": True, "matches": rows, "count": len(rows)})
            elif not rows:
                print("No offered and needed skills match yet.")
            else:
                for row in rows:
                    print(
                        f"{row['from_name']} offers {row['skill']} -> {row['to_name']} needs it"
                        + (f"  area={row['from_area']}" if row.get("from_area") else "")
                    )
                print("No money is involved.")
            return 0
        if action == "swap-add":
            result = board.record_swap(
                getattr(args, "from_id", ""),
                getattr(args, "to_id", ""),
                getattr(args, "skill", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["swap"]
                print(f"Recorded swap {row['id']}  {row['from_name']} -> {row['to_name']}  {row['skill']}")
                print(result["note"])
            return 0
        if action == "swap-list":
            rows = board.swaps()
            if as_json:
                print_json({"ok": True, "swaps": rows})
            elif not rows:
                print("No swaps are recorded yet.")
            else:
                for row in rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  content_hidden=True")
                    else:
                        print(f"{row['id']}  {row['from_name']} -> {row['to_name']}  {row['skill']}  {row['created_at']}")
            return 0
        if action == "status":
            data = board.status()
            if as_json:
                print_json(data)
            else:
                print(board.format_status(data))
            return 0
        if action == "safety":
            block = board.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = board.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Skill Swap Board could not finish", "unknown action", as_json)
        return 2
    except SkillSwapError as exc:
        fail("Skill Swap Board could not finish", str(exc), as_json, refused=isinstance(exc, SkillSwapRefused))
        return 1 if isinstance(exc, SkillSwapRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Skill Swap Board could not finish", str(exc), as_json)
        return 2


__all__ = [
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "SkillSwapBoard",
    "SkillSwapError",
    "SkillSwapRefused",
    "add_arguments",
    "handle_cli",
]
