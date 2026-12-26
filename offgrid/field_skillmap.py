"""Neighbor Skill Map: opt-in local list of neighbors and their skills.

No GPS, address lookup, geocoding or live location is used.  A neighbor is
shown on the local area board only when they gave explicit consent.  Consent
is recorded with the name of the person who gave it and can be revoked; a
revoked or withdrawn entry is hidden, not deleted.  Contact preference is
free text such as "knock after 09:00"; it is not a phone or address database.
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
from .field_print import html_document, html_escape, normalize_format, write_export
from .field_sources import source_records

STATE_FILENAME = "skillmap.json"
SCHEMA_VERSION = 1
MAX_NEIGHBORS = 200
MAX_NAME = 120
MAX_AREA = 100
MAX_GRID = 12
MAX_NOTE = 300
MAX_SKILLS = 20

SOURCE_IDS: Tuple[str, ...] = (
    "ready-plan",
    "cdc-older-adult-falls",
    "nws-heat",
    "nws-cold",
)

LIMITS = (
    "OffGrid does not verify identities, skills, licenses or locations. The "
    "map is a local area label and optional owner-entered grid cell, not GPS "
    "or a tracking map. A neighbor appears only with explicit consent and "
    "disappears when consent is revoked. Revoked entries show only an inactive "
    "marker in lists; their details stay in local state. Do not send untrained "
    "neighbors into hazards. Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Neighbor names, area labels, skills and consent records stay on this "
    "machine. Use only contact preferences people agree to share. No account, "
    "cloud service, telemetry or location service is used."
)

SAFETY = safety_block(
    "neighbor_help_and_privacy",
    why=(
        "Sharing names, skills or contact preferences without consent can harm "
        "someone. An untrained volunteer can be hurt by fire, electrical work, "
        "height, machinery, lifted loads or extreme weather. A skill label does "
        "not prove a person is trained, licensed or insured."
    ),
    recognize=(
        "A neighbor added without consent; pressure to share a phone number or "
        "address; an area label that reveals someone's home; a task with fire, "
        "electricity, gas, height, flood water, machinery or heavy lifting; a "
        "helper who seems unsure or unprepared; extreme heat or cold."
    ),
    safe_procedure=(
        "Record only a person who opted in and only the skills and contact "
        "preference they agreed to share. Revoke consent when asked and keep "
        "the entry hidden. Match simple, low-risk tasks such as a welfare "
        "check, a meal, a ride or pet care. For fire, gas, electrical, tree, "
        "roof, water rescue or medical work, call a qualified professional or "
        "local emergency services. Check on older adults and people who live "
        "alone, and plan for heat and cold."
    ),
    stop_and_get_help=(
        "Call local emergency services for fire, smoke, a gas leak, a downed "
        "power line, a medical emergency, a fall with injury or someone in "
        "flood water. Stop any task that feels unsafe. Do not share private "
        "details without consent."
    ),
    source_ids=SOURCE_IDS,
)


class SkillMapError(ValueError):
    """A plain-language skill map input problem."""


class SkillMapRefused(SkillMapError):
    """An owner action was refused to keep consent honest."""


def _items(value: Any, *, limit: int = MAX_SKILLS, item_limit: int = 60) -> List[str]:
    out: List[str] = []
    for raw in str(value or "").replace(";", ",").split(","):
        item = clean(raw, item_limit)
        if item and item not in out:
            out.append(item)
    return out[:limit]


class NeighborSkillMap:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return {"version": SCHEMA_VERSION, "neighbors": []}
        return {
            "version": SCHEMA_VERSION,
            "neighbors": [dict(row) for row in state.get("neighbors", []) if isinstance(row, dict)]
            if isinstance(state.get("neighbors"), list)
            else [],
        }

    def _save(self, state: Dict[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, state, error_cls=SkillMapError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "neighbor-skills", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def add_neighbor(
        self,
        name: Any,
        *,
        consent: bool = False,
        consent_by: Any = "",
        area: Any = "",
        skills: Any = "",
        grid: Any = "",
        contact_preference: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        if consent is not True:
            raise SkillMapRefused(
                "Adding a neighbor to the skill map needs explicit consent. Add --consent and --consent-by."
            )
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise SkillMapError("neighbor name or label cannot be empty")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise SkillMapError("consent-by is required: name the person who gave consent")
        clean_grid = clean(grid, MAX_GRID).upper()
        if clean_grid and not all(ch.isalnum() or ch in "-_" for ch in clean_grid):
            raise SkillMapError("grid is a short owner-entered cell label such as B3, not a GPS coordinate")
        clean_skills = _items(skills)
        if not clean_skills:
            raise SkillMapError("add at least one skill with --skills (comma-separated)")
        state = self._load()
        if len(state["neighbors"]) >= MAX_NEIGHBORS:
            raise SkillMapRefused("neighbor list is full; no neighbors were deleted")
        neighbor = {
            "id": new_id("neighbor", [row.get("id") for row in state["neighbors"]]),
            "name": clean_name,
            "consent": True,
            "consent_by": by,
            "consent_at": self._now(),
            "revoked_at": "",
            "area": clean(area, MAX_AREA) or "Unassigned",
            "grid": clean_grid,
            "skills": clean_skills,
            "contact_preference": clean(contact_preference, MAX_NOTE),
            "note": clean(note, MAX_NOTE),
            "created_at": self._now(),
        }
        state["neighbors"].append(neighbor)
        self._save(state)
        self._log("decision", "Neighbor skill map consent recorded", clean_name, neighbor_id=neighbor["id"])
        return {"ok": True, "neighbor": neighbor, "limits": LIMITS, "privacy_note": PRIVACY_NOTE}

    def _find(self, state: Mapping[str, Any], neighbor_id: Any) -> Dict[str, Any]:
        ident = clean(neighbor_id, 60)
        for row in state["neighbors"]:
            if row.get("id") == ident:
                return row
        raise SkillMapError("neighbor not found: " + (ident or "(missing)"))

    def revoke(self, neighbor_id: Any) -> Dict[str, Any]:
        state = self._load()
        row = self._find(state, neighbor_id)
        if not row.get("consent"):
            raise SkillMapRefused("that neighbor consent is already revoked")
        row["consent"] = False
        row["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Neighbor skill map consent revoked", row["name"], neighbor_id=row["id"])
        return {
            "ok": True,
            "neighbor": row,
            "message": "Consent revoked. That neighbor is hidden from the map and list and is not deleted.",
        }

    def reconsent(self, neighbor_id: Any, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        if consent is not True:
            raise SkillMapRefused("Renewing consent needs --consent and --consent-by.")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise SkillMapError("consent-by is required")
        state = self._load()
        row = self._find(state, neighbor_id)
        row["consent"] = True
        row["consent_by"] = by
        row["consent_at"] = self._now()
        row["revoked_at"] = ""
        self._save(state)
        self._log("decision", "Neighbor skill map consent renewed", row["name"], neighbor_id=row["id"])
        return {"ok": True, "neighbor": row}

    def list_neighbors(self, *, include_revoked: bool = False) -> List[Dict[str, Any]]:
        rows = self._load()["neighbors"]
        out: List[Dict[str, Any]] = []
        for row in rows:
            if row.get("consent"):
                item = dict(row)
                item["content_hidden"] = False
                out.append(item)
            elif include_revoked:
                out.append(
                    {
                        "id": row.get("id"),
                        "consent": False,
                        "consent_at": row.get("consent_at", ""),
                        "revoked_at": row.get("revoked_at", ""),
                        "created_at": row.get("created_at", ""),
                        "content_hidden": True,
                    }
                )
        return out

    def area_map(self, *, skill: str = "") -> Dict[str, Any]:
        want = clean(skill, 60).lower()
        rows = self.list_neighbors()
        if want:
            rows = [row for row in rows if any(want in str(item).lower() for item in row.get("skills") or [])]
        areas: Dict[str, List[Dict[str, Any]]] = {}
        for row in rows:
            areas.setdefault(str(row.get("area") or "Unassigned"), []).append(row)
        return {
            "ok": True,
            "skill_filter": want,
            "opt_in_count": len(rows),
            "areas": [
                {
                    "area": area,
                    "neighbors": sorted(
                        [
                            {
                                "name": row.get("name"),
                                "grid": row.get("grid", ""),
                                "skills": row.get("skills") or [],
                                "contact_preference": row.get("contact_preference", ""),
                            }
                            for row in members
                        ],
                        key=lambda item: (str(item.get("grid", "")), str(item.get("name", ""))),
                    ),
                }
                for area, members in sorted(areas.items())
            ],
            "note": "Local area labels and optional owner-entered grid cells only. No GPS or tracking.",
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def status(self) -> Dict[str, Any]:
        all_rows = self.list_neighbors(include_revoked=True)
        active = [row for row in all_rows if row.get("consent")]
        return {
            "ok": True,
            "neighbor_count": len(active),
            "revoked_count": len(all_rows) - len(active),
            "neighbors": active,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Neighbor Skill Map (opt-in only)",
            f"Opt-in neighbors: {data.get('neighbor_count', 0)}  Revoked: {data.get('revoked_count', 0)}",
        ]
        for row in data.get("neighbors") or []:
            lines.append(
                f"- {row['id']}  {row['name']}  area={row.get('area')}  grid={row.get('grid') or '-'}  "
                f"skills={', '.join(row.get('skills') or [])}"
            )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)

    def _export_rows(self) -> List[Dict[str, Any]]:
        rows = self.list_neighbors()
        return sorted(
            rows,
            key=lambda row: (
                str(row.get("area") or "Unassigned"),
                str(row.get("grid") or ""),
                str(row.get("name") or "").casefold(),
                str(row.get("id") or ""),
            ),
        )

    def render_text(self) -> str:
        rows = self._export_rows()
        lines = [
            "NEIGHBOR SKILL MAP (OPT-IN ONLY)",
            "=" * 32,
            "",
            "Local area labels and optional owner-entered grid cells only. No GPS or tracking.",
            "Generated locally on this computer. Nothing was uploaded, sent or published.",
            "",
            f"Opt-in neighbors: {len(rows)}",
        ]
        if not rows:
            lines.append("- none")
        current_area = None
        for row in rows:
            area = str(row.get("area") or "Unassigned")
            if area != current_area:
                current_area = area
                lines.extend(["", f"[{area}]"])
            grid = f" ({row.get('grid')})" if row.get("grid") else ""
            lines.append(f"- {row.get('name')}{grid}")
            lines.append("  Skills: " + (", ".join(str(item) for item in row.get("skills") or []) or "none listed"))
            if row.get("contact_preference"):
                lines.append("  Contact preference: " + str(row.get("contact_preference")))
            if row.get("note"):
                lines.append("  Note: " + str(row.get("note")))
        lines.extend(
            [
                "",
                "Limits:",
                LIMITS,
                "",
                "Privacy:",
                PRIVACY_NOTE,
            ]
        )
        return "\n".join(lines).strip() + "\n"

    def render_html(self) -> str:
        rows = self._export_rows()
        esc = html_escape
        parts = [
            "<h1>Neighbor Skill Map (opt-in only)</h1>",
            '<p class="generated">Local area labels and optional owner-entered grid cells only. No GPS or tracking. Generated locally on this computer. Nothing was uploaded, sent or published.</p>',
            f"<h2>Opt-in neighbors ({len(rows)})</h2>",
        ]
        if not rows:
            parts.append("<p>No opt-in neighbors are saved.</p>")
        areas: Dict[str, List[Dict[str, Any]]] = {}
        for row in rows:
            areas.setdefault(str(row.get("area") or "Unassigned"), []).append(row)
        for area, members in areas.items():
            parts.append(f'<section class="item"><h2>{esc(area)}</h2><ul>')
            for row in members:
                grid = f" ({esc(row.get('grid'))})" if row.get("grid") else ""
                skills = ", ".join(str(item) for item in row.get("skills") or []) or "none listed"
                extra = ""
                if row.get("contact_preference"):
                    extra += f'<div class="note">Contact preference: {esc(row.get("contact_preference"))}</div>'
                if row.get("note"):
                    extra += f'<div class="note">Note: {esc(row.get("note"))}</div>'
                parts.append(
                    f"<li><strong>{esc(row.get('name') or 'unnamed neighbor')}</strong>{grid}"
                    f'<div class="note">Skills: {esc(skills)}</div>{extra}</li>'
                )
            parts.append("</ul></section>")
        parts.extend(
            [
                "<h2>Limits</h2>",
                f'<p class="note">{esc(LIMITS)}</p>',
                "<h2>Privacy</h2>",
                f'<p class="note">{esc(PRIVACY_NOTE)}</p>',
            ]
        )
        return html_document("Neighbor Skill Map", "\n".join(parts))

    def export(self, out_path: Any, *, fmt: Any = "text") -> Dict[str, Any]:
        label = normalize_format(fmt, SkillMapError)
        body = self.render_text() if label == "text" else self.render_html()
        info = write_export(
            out_path,
            body,
            fmt=label,
            error_cls=SkillMapError,
            refused_cls=SkillMapRefused,
        )
        self._log(
            "action",
            "Neighbor skill map printable copy exported",
            str(info["path"]),
            format=label,
            bytes=info["bytes"],
        )
        return {
            "ok": True,
            "path": info["path"],
            "format": label,
            "bytes": info["bytes"],
            "uploaded": False,
            "message": f"Exported {label} neighbor skill sheet to {info['path']}. Nothing was uploaded or sent.",
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }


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
            "map",
            "export",
            "status",
            "safety",
            "sources",
        ],
        help="neighbor-add, neighbor-list, neighbor-revoke, neighbor-reconsent, map, export, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="neighbor name or id")
    parser.add_argument("--neighbor", default="", help="neighbor id")
    parser.add_argument("--name", default="", help="neighbor-add: neighbor name or label")
    parser.add_argument("--consent", action="store_true", help="neighbor-add or reconsent: explicit consent")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--area", default="", help="neighbor-add: local area label")
    parser.add_argument("--grid", default="", help="neighbor-add: short owner-entered cell label such as B3 (no GPS)")
    parser.add_argument("--skills", default="", help="neighbor-add: comma-separated skills")
    parser.add_argument("--contact-preference", dest="contact_preference", default="", help="how the neighbor agrees to be contacted")
    parser.add_argument("--skill", default="", help="map: filter by a skill word")
    parser.add_argument("--all", dest="include_all", action="store_true", help="neighbor-list: include revoked records")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--format", default="text", help="export: text or html")
    parser.add_argument("--out", default="", help="export: local output file (must not exist)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    skill_map = NeighborSkillMap(workspace)
    try:
        if action == "neighbor-add":
            result = skill_map.add_neighbor(
                str(getattr(args, "name", "") or "").strip() or value,
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
                area=getattr(args, "area", ""),
                skills=getattr(args, "skills", ""),
                grid=getattr(args, "grid", ""),
                contact_preference=getattr(args, "contact_preference", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["neighbor"]
                print(f"Added {row['id']}  {row['name']}  area={row['area']}  skills={', '.join(row['skills'])}")
                print(PRIVACY_NOTE)
            return 0
        if action == "neighbor-list":
            rows = skill_map.list_neighbors(include_revoked=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "neighbors": rows})
            elif not rows:
                print("No opt-in neighbors are saved.")
            else:
                for row in rows:
                    print(f"{row['id']}  {row['name']}  consent={row.get('consent')}  area={row.get('area')}  grid={row.get('grid') or '-'}")
            return 0
        if action == "neighbor-revoke":
            ident = str(getattr(args, "neighbor", "") or "").strip() or value
            result = skill_map.revoke(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "neighbor-reconsent":
            ident = str(getattr(args, "neighbor", "") or "").strip() or value
            result = skill_map.reconsent(
                ident,
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for " + str(result["neighbor"]["name"]))
            return 0
        if action == "map":
            data = skill_map.area_map(skill=getattr(args, "skill", ""))
            if as_json:
                print_json(data)
            else:
                print("Neighbor Skill Map (opt-in only)")
                for area in data.get("areas") or []:
                    print(f"[{area['area']}]")
                    for row in area.get("neighbors") or []:
                        grid = f" ({row['grid']})" if row.get("grid") else ""
                        print(
                            f"  {grid}{row['name']}: {', '.join(row.get('skills') or [])}"
                            + (f"  contact: {row['contact_preference']}" if row.get("contact_preference") else "")
                        )
                if not data.get("areas"):
                    print("No opt-in neighbors match.")
                print(str(data.get("limits", LIMITS)))
            return 0
        if action == "export":
            result = skill_map.export(
                str(getattr(args, "out", "") or "").strip() or value,
                fmt=getattr(args, "format", "text"),
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "status":
            data = skill_map.status()
            if as_json:
                print_json(data)
            else:
                print(skill_map.format_status(data))
            return 0
        if action == "safety":
            block = skill_map.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = skill_map.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Neighbor Skill Map could not finish", "unknown action", as_json)
        return 2
    except SkillMapError as exc:
        fail(
            "Neighbor Skill Map could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, SkillMapRefused),
        )
        return 1 if isinstance(exc, SkillMapRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Neighbor Skill Map could not finish", str(exc), as_json)
        return 2


__all__ = [
    "LIMITS",
    "NeighborSkillMap",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "SkillMapError",
    "SkillMapRefused",
    "add_arguments",
    "handle_cli",
]
