"""Heritage Skills Archive: consent-based elder demonstration records.

This is a local archive, not a course, quiz or lesson plan.  It records an
elder's demonstration as text: the skill, steps, materials and safety notes.
No audio, photo or video upload is done, and nothing is sent over a network.

Consent rules
-------------
* An elder record needs explicit consent and the name of the person who gave
  it.  Revoking consent hides the elder and their demonstrations immediately.
* Each demonstration needs its own consent confirmation from the elder.
* Withdrawn or revoked records are kept in local state and marked inactive.
  Nothing is silently deleted.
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

STATE_FILENAME = "heritage.json"
SCHEMA_VERSION = 1
MAX_ELDERS = 100
MAX_DEMOS = 500
MAX_NAME = 120
MAX_TITLE = 150
MAX_TEXT = 1200
MAX_LIST = 20

SOURCE_IDS: Tuple[str, ...] = (
    "ready-plan",
    "osha-1910-133",
    "osha-1910-212",
    "osha-1910-147",
    "osha-1910-106",
)

LIMITS = (
    "OffGrid stores owner-entered text only. It does not record audio, video "
    "or photos, publish anything, or verify a skill or safety note. Consent is "
    "explicit and can be revoked; revoked records are hidden, not deleted. "
    "Hidden records show only an inactive marker in lists, and the text stays "
    "in local state. This is an archive, not a lesson, quiz or certification. "
    "Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Elder names, consent records and demonstrations stay on this machine. "
    "Share the device only with people you trust. No account, cloud service, "
    "telemetry or upload is used."
)

SAFETY = safety_block(
    "heritage_demonstration_safety",
    why=(
        "Heritage skills can involve sharp tools, machines, heat, fire, "
        "electricity, ladders, chemicals or heavy lifting. A demonstration "
        "record can be incomplete and is not hands-on training. A copied step "
        "can hurt someone when the tool, material or person is different."
    ),
    recognize=(
        "Missing eye, hand, hearing or breathing protection; a guard removed or "
        "broken; loose clothing or jewelry near a machine; a damaged cord, "
        "ladder or tool; fuel or chemicals near a flame or spark; a sealed "
        "container; a step that starts with 'just do it quickly'; an unsafe or "
        "unclear demonstration."
    ),
    safe_procedure=(
        "Ask the elder what can go wrong and watch from a safe distance. Wear "
        "the right eye, face, hand, hearing and breathing protection. Keep "
        "guards in place, disconnect and lock out power before adjustments, "
        "keep fuel and cleaners away from heat and sparks, and use a sturdy "
        "ladder with help. Do not record private or medical details without "
        "consent. Stop if a step feels unsafe; a record does not certify that "
        "a skill or setup is safe."
    ),
    stop_and_get_help=(
        "Stop for fire, smoke, fumes, a shock, deep cut, burn, eye injury, fall "
        "or chest pain. Call local emergency services and follow dispatcher "
        "instructions. Ask a qualified instructor or tradesperson before "
        "trying a hazardous skill yourself."
    ),
    source_ids=SOURCE_IDS,
)


class HeritageError(ValueError):
    """A plain-language archive input problem."""


class HeritageRefused(HeritageError):
    """An owner action was refused to keep consent honest."""


def _items(value: Any, *, limit: int = MAX_LIST, item_limit: int = MAX_NAME) -> List[str]:
    out: List[str] = []
    for raw in str(value or "").replace(";", ",").split(","):
        item = clean(raw, item_limit)
        if item and item not in out:
            out.append(item)
    return out[:limit]


class HeritageArchive:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return {"version": SCHEMA_VERSION, "elders": [], "demos": []}
        return {
            "version": SCHEMA_VERSION,
            "elders": [dict(row) for row in state.get("elders", []) if isinstance(row, dict)]
            if isinstance(state.get("elders"), list)
            else [],
            "demos": [dict(row) for row in state.get("demos", []) if isinstance(row, dict)]
            if isinstance(state.get("demos"), list)
            else [],
        }

    def _save(self, state: Dict[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, state, error_cls=HeritageError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "heritage", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def add_elder(self, name: Any, *, consent: bool = False, consent_by: Any = "", note: Any = "") -> Dict[str, Any]:
        if consent is not True:
            raise HeritageRefused("Archiving an elder needs explicit consent. Add --consent and --consent-by.")
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise HeritageError("elder name or label cannot be empty")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise HeritageError("consent-by is required: name the person who gave consent")
        state = self._load()
        if len(state["elders"]) >= MAX_ELDERS:
            raise HeritageRefused("elder list is full; no elders were deleted")
        elder = {
            "id": new_id("elder", [row.get("id") for row in state["elders"]]),
            "name": clean_name,
            "consent": True,
            "consent_by": by,
            "consent_at": self._now(),
            "revoked_at": "",
            "note": clean(note, MAX_TEXT),
            "created_at": self._now(),
        }
        state["elders"].append(elder)
        self._save(state)
        self._log("decision", "Elder archive consent recorded", clean_name, elder_id=elder["id"])
        return {"ok": True, "elder": elder, "limits": LIMITS, "privacy_note": PRIVACY_NOTE}

    def _find_elder(self, state: Mapping[str, Any], elder_id: Any) -> Dict[str, Any]:
        ident = clean(elder_id, 60)
        for row in state["elders"]:
            if row.get("id") == ident:
                return row
        raise HeritageError("elder not found: " + (ident or "(missing)"))

    def revoke_elder(self, elder_id: Any) -> Dict[str, Any]:
        state = self._load()
        elder = self._find_elder(state, elder_id)
        if not elder.get("consent"):
            raise HeritageRefused("that elder consent is already revoked")
        elder["consent"] = False
        elder["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Elder archive consent revoked", elder["name"], elder_id=elder["id"])
        return {
            "ok": True,
            "elder": elder,
            "hidden_demos": sum(
                1
                for row in state["demos"]
                if row.get("elder_id") == elder["id"] and row.get("status") == "active"
            ),
            "message": "Consent revoked. That elder and their demonstrations are hidden and not deleted.",
        }

    def reconsent_elder(self, elder_id: Any, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        if consent is not True:
            raise HeritageRefused("Renewing consent needs --consent and --consent-by.")
        state = self._load()
        elder = self._find_elder(state, elder_id)
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise HeritageError("consent-by is required")
        elder["consent"] = True
        elder["consent_by"] = by
        elder["consent_at"] = self._now()
        elder["revoked_at"] = ""
        self._save(state)
        self._log("decision", "Elder archive consent renewed", elder["name"], elder_id=elder["id"])
        return {"ok": True, "elder": elder}

    def add_demo(
        self,
        elder_id: Any,
        skill: Any,
        *,
        steps: Any = "",
        materials: Any = "",
        safety_note: Any = "",
        consent: bool = False,
    ) -> Dict[str, Any]:
        if consent is not True:
            raise HeritageRefused(
                "Recording an elder's demonstration needs the elder's explicit consent. Add --consent."
            )
        clean_skill = clean(skill, MAX_TITLE)
        if not clean_skill:
            raise HeritageError("skill title cannot be empty")
        clean_steps = clean(steps, MAX_TEXT)
        if not clean_steps:
            raise HeritageError("steps cannot be empty; write the elder's demonstration in plain text")
        state = self._load()
        elder = self._find_elder(state, elder_id)
        if not elder.get("consent"):
            raise HeritageRefused("that elder's consent is revoked; the demonstration cannot be added")
        if len(state["demos"]) >= MAX_DEMOS:
            raise HeritageRefused("demonstration list is full; no demonstrations were deleted")
        demo = {
            "id": new_id("demo", [row.get("id") for row in state["demos"]]),
            "elder_id": elder["id"],
            "elder_name": elder["name"],
            "skill": clean_skill,
            "steps": clean_steps,
            "materials": _items(materials),
            "safety_note": clean(safety_note, MAX_TEXT),
            "status": "active",
            "consent_at": self._now(),
            "created_at": self._now(),
            "withdrawn_at": "",
        }
        state["demos"].append(demo)
        self._save(state)
        self._log("observation", "Heritage demonstration archived", clean_skill, demo_id=demo["id"])
        return {
            "ok": True,
            "demo": demo,
            "safety": self.safety(),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }

    def withdraw_demo(self, demo_id: Any) -> Dict[str, Any]:
        state = self._load()
        ident = clean(demo_id, 60)
        for row in state["demos"]:
            if row.get("id") != ident:
                continue
            if row.get("status") != "active":
                raise HeritageRefused("that demonstration is already inactive")
            row["status"] = "withdrawn"
            row["withdrawn_at"] = self._now()
            self._save(state)
            self._log("decision", "Heritage demonstration withdrawn", ident, demo_id=ident)
            return {"ok": True, "demo": row}
        raise HeritageError("demonstration not found: " + (ident or "(missing)"))

    @staticmethod
    def _elder_view(row: Mapping[str, Any]) -> Dict[str, Any]:
        if row.get("consent"):
            item = dict(row)
            item["content_hidden"] = False
            return item
        return {
            "id": row.get("id"),
            "consent": False,
            "consent_at": row.get("consent_at", ""),
            "revoked_at": row.get("revoked_at", ""),
            "created_at": row.get("created_at", ""),
            "content_hidden": True,
        }

    @staticmethod
    def _demo_view(row: Mapping[str, Any], visible: bool) -> Dict[str, Any]:
        if visible:
            item = dict(row)
            item["visible"] = True
            item["content_hidden"] = False
            return item
        return {
            "id": row.get("id"),
            "elder_id": row.get("elder_id"),
            "status": row.get("status"),
            "visible": False,
            "consent_at": row.get("consent_at", ""),
            "created_at": row.get("created_at", ""),
            "withdrawn_at": row.get("withdrawn_at", ""),
            "content_hidden": True,
        }

    def list_elders(self, *, include_revoked: bool = False) -> List[Dict[str, Any]]:
        rows = self._load()["elders"]
        if not include_revoked:
            rows = [row for row in rows if row.get("consent")]
        return [self._elder_view(row) for row in rows]

    def list_demos(self, *, include_inactive: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        active_elders = {row.get("id") for row in state["elders"] if row.get("consent")}
        rows = []
        for row in state["demos"]:
            active = row.get("status") == "active" and row.get("elder_id") in active_elders
            if active or include_inactive:
                rows.append(self._demo_view(row, active))
        return rows

    def show_demo(self, demo_id: Any) -> Dict[str, Any]:
        state = self._load()
        ident = clean(demo_id, 60)
        active_elders = {row.get("id") for row in state["elders"] if row.get("consent")}
        for row in state["demos"]:
            if row.get("id") == ident:
                if row.get("status") != "active" or row.get("elder_id") not in active_elders:
                    raise HeritageRefused("that demonstration is withdrawn or its elder consent is revoked")
                return {"ok": True, "demo": dict(row), "safety": self.safety(), "limits": LIMITS}
        raise HeritageError("demonstration not found: " + (ident or "(missing)"))

    def status(self) -> Dict[str, Any]:
        elders = self.list_elders(include_revoked=True)
        demos = self.list_demos(include_inactive=True)
        return {
            "ok": True,
            "elder_count": sum(1 for row in elders if row.get("consent")),
            "revoked_elder_count": sum(1 for row in elders if not row.get("consent")),
            "demo_count": sum(1 for row in demos if row.get("visible")),
            "elders": elders,
            "demos": demos,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Heritage Skills Archive",
            f"Elders with consent: {data.get('elder_count', 0)}  Active demos: {data.get('demo_count', 0)}",
        ]
        for row in data.get("elders") or []:
            if not row.get("consent"):
                continue
            lines.append(f"- {row.get('id')}  {row.get('name')}  consent by {row.get('consent_by')}")
        for row in data.get("demos") or []:
            if not row.get("visible"):
                continue
            lines.append(f"  {row.get('id')}  {row.get('skill')}  elder={row.get('elder_name')}")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)

    def _export_rows(self) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        elders = [dict(row) for row in self.list_elders() if row.get("consent")]
        active_ids = {str(row.get("id")) for row in elders}
        demos = [
            dict(row)
            for row in self.list_demos()
            if row.get("visible") and str(row.get("elder_id")) in active_ids
        ]
        demos.sort(
            key=lambda row: (
                str(row.get("elder_name") or ""),
                str(row.get("skill") or ""),
                str(row.get("id") or ""),
            )
        )
        elders.sort(key=lambda row: (str(row.get("name") or "").casefold(), str(row.get("id") or "")))
        return elders, demos

    def render_text(self) -> str:
        elders, demos = self._export_rows()
        by_elder: Dict[str, List[Dict[str, Any]]] = {str(row.get("id")): [] for row in elders}
        for demo in demos:
            by_elder.setdefault(str(demo.get("elder_id")), []).append(demo)
        lines = [
            "HERITAGE SKILLS ARCHIVE",
            "=" * 24,
            "",
            "Text-only archive of elder demonstrations with active consent.",
            "Generated locally on this computer. Nothing was uploaded, sent or published.",
            "",
            f"Elders with active consent: {len(elders)}  Active demonstrations: {len(demos)}",
        ]
        if not elders:
            lines.append("- none")
        for elder in elders:
            lines.extend(["", f"- {elder.get('name')}"])
            if elder.get("note"):
                lines.append("  Note: " + str(elder.get("note")))
            rows = by_elder.get(str(elder.get("id")), [])
            if not rows:
                lines.append("  Demonstrations: none")
            for demo in rows:
                lines.append("  Skill: " + str(demo.get("skill") or ""))
                lines.append("  Steps:")
                for step_line in str(demo.get("steps") or "").splitlines():
                    lines.append("    " + step_line)
                materials = [str(item) for item in demo.get("materials") or []]
                if materials:
                    lines.append("  Materials: " + ", ".join(materials))
                if demo.get("safety_note"):
                    lines.append("  Elder safety note: " + str(demo.get("safety_note")))
                lines.append("")
        lines.extend(
            [
                "",
                "Stop and get help:",
                str(SAFETY["stop_and_get_help"]),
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
        elders, demos = self._export_rows()
        esc = html_escape
        by_elder: Dict[str, List[Dict[str, Any]]] = {str(row.get("id")): [] for row in elders}
        for demo in demos:
            by_elder.setdefault(str(demo.get("elder_id")), []).append(demo)
        parts = [
            "<h1>Heritage Skills Archive</h1>",
            '<p class="generated">Text-only archive of elder demonstrations with active consent. Generated locally on this computer. Nothing was uploaded, sent or published.</p>',
            f"<p class=\"note\">Elders with active consent: {len(elders)}. Active demonstrations: {len(demos)}.</p>",
        ]
        if not elders:
            parts.append("<p>No elders with active consent are saved.</p>")
        for elder in elders:
            parts.append('<section class="item">')
            parts.append(f"<h2>{esc(elder.get('name') or 'unnamed elder')}</h2>")
            if elder.get("note"):
                parts.append(f'<p class="note">Note: {esc(elder.get("note"))}</p>')
            rows = by_elder.get(str(elder.get("id")), [])
            if not rows:
                parts.append("<p>No active demonstrations are saved for this elder.</p>")
            for demo in rows:
                parts.append('<div class="item">')
                parts.append(f"<h3>{esc(demo.get('skill') or 'demonstration')}</h3>")
                parts.append(f"<pre>{esc(str(demo.get('steps') or '').rstrip())}</pre>")
                materials = [str(item) for item in demo.get("materials") or []]
                if materials:
                    parts.append(f'<p class="note">Materials: {esc(", ".join(materials))}</p>')
                if demo.get("safety_note"):
                    parts.append(f'<p class="note">Elder safety note: {esc(demo.get("safety_note"))}</p>')
                parts.append("</div>")
            parts.append("</section>")
        parts.extend(
            [
                "<h2>Stop and get help</h2>",
                f'<p class="note">{esc(SAFETY["stop_and_get_help"])}</p>',
                "<h2>Limits</h2>",
                f'<p class="note">{esc(LIMITS)}</p>',
                "<h2>Privacy</h2>",
                f'<p class="note">{esc(PRIVACY_NOTE)}</p>',
            ]
        )
        return html_document("Heritage Skills Archive", "\n".join(parts))

    def export(self, out_path: Any, *, fmt: Any = "text") -> Dict[str, Any]:
        label = normalize_format(fmt, HeritageError)
        body = self.render_text() if label == "text" else self.render_html()
        info = write_export(
            out_path,
            body,
            fmt=label,
            error_cls=HeritageError,
            refused_cls=HeritageRefused,
        )
        self._log(
            "action",
            "Heritage printable copy exported",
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
            "message": f"Exported {label} heritage sheet to {info['path']}. Nothing was uploaded or sent.",
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "elder-add",
            "elder-list",
            "elder-revoke",
            "elder-reconsent",
            "demo-add",
            "demo-list",
            "demo-show",
            "demo-withdraw",
            "export",
            "status",
            "safety",
            "sources",
        ],
        help="elder-add, elder-list, elder-revoke, elder-reconsent, demo-add, demo-list, demo-show, demo-withdraw, export, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="elder name or demo id")
    parser.add_argument("--elder", default="", help="elder id")
    parser.add_argument("--name", default="", help="elder-add: elder name or label")
    parser.add_argument("--consent", action="store_true", help="explicit consent for elder or demonstration")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--skill", default="", help="demo-add: skill title")
    parser.add_argument("--steps", default="", help="demo-add: demonstration steps in plain text")
    parser.add_argument("--materials", default="", help="demo-add: comma-separated materials or tools")
    parser.add_argument("--safety-note", dest="safety_note", default="", help="demo-add: the elder's safety note")
    parser.add_argument("--demo", default="", help="demo id")
    parser.add_argument("--all", dest="include_all", action="store_true", help="list: include hidden or revoked records")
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
    archive = HeritageArchive(workspace)
    try:
        if action == "elder-add":
            result = archive.add_elder(
                str(getattr(args, "name", "") or "").strip() or value,
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                elder = result["elder"]
                print(f"Elder {elder['id']}  {elder['name']}  consent by {elder['consent_by']}")
            return 0
        if action == "elder-list":
            rows = archive.list_elders(include_revoked=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "elders": rows})
            elif not rows:
                print("No elders with active consent are saved.")
            else:
                for row in rows:
                    print(f"{row['id']}  {row['name']}  consent={row.get('consent')}  by={row.get('consent_by')}")
            return 0
        if action == "elder-revoke":
            ident = str(getattr(args, "elder", "") or "").strip() or value
            result = archive.revoke_elder(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "elder-reconsent":
            ident = str(getattr(args, "elder", "") or "").strip() or value
            result = archive.reconsent_elder(
                ident,
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for " + str(result["elder"]["name"]))
            return 0
        if action == "demo-add":
            ident = str(getattr(args, "elder", "") or "").strip() or value
            result = archive.add_demo(
                ident,
                getattr(args, "skill", ""),
                steps=getattr(args, "steps", ""),
                materials=getattr(args, "materials", ""),
                safety_note=getattr(args, "safety_note", ""),
                consent=bool(getattr(args, "consent", False)),
            )
            if as_json:
                print_json(result)
            else:
                demo = result["demo"]
                print(f"Archived {demo['id']}  {demo['skill']}  elder={demo['elder_name']}")
                print("Safety: " + str(result["safety"]["stop_and_get_help"]))
            return 0
        if action == "demo-list":
            rows = archive.list_demos(include_inactive=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "demos": rows})
            elif not rows:
                print("No active demonstrations are saved.")
            else:
                for row in rows:
                    print(f"{row['id']}  {row['skill']}  elder={row['elder_name']}  visible={row.get('visible')}")
            return 0
        if action == "demo-show":
            ident = str(getattr(args, "demo", "") or "").strip() or value
            result = archive.show_demo(ident)
            if as_json:
                print_json(result)
            else:
                demo = result["demo"]
                print(f"{demo['id']}  {demo['skill']}  elder={demo['elder_name']}")
                print("Steps: " + demo["steps"])
                if demo.get("materials"):
                    print("Materials: " + ", ".join(demo["materials"]))
                if demo.get("safety_note"):
                    print("Elder safety note: " + demo["safety_note"])
                print("\n".join(safety_lines(result["safety"])))
            return 0
        if action == "demo-withdraw":
            ident = str(getattr(args, "demo", "") or "").strip() or value
            result = archive.withdraw_demo(ident)
            if as_json:
                print_json(result)
            else:
                print(f"Demonstration {result['demo']['id']} is withdrawn and hidden.")
            return 0
        if action == "export":
            result = archive.export(
                str(getattr(args, "out", "") or "").strip() or value,
                fmt=getattr(args, "format", "text"),
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "status":
            data = archive.status()
            if as_json:
                print_json(data)
            else:
                print(archive.format_status(data))
            return 0
        if action == "safety":
            block = archive.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = archive.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Heritage Archive could not finish", "unknown action", as_json)
        return 2
    except HeritageError as exc:
        fail(
            "Heritage Archive could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, HeritageRefused),
        )
        return 1 if isinstance(exc, HeritageRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Heritage Archive could not finish", str(exc), as_json)
        return 2


__all__ = [
    "HeritageArchive",
    "HeritageError",
    "HeritageRefused",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "add_arguments",
    "handle_cli",
]
