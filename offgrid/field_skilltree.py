"""Skill Tree Visualizer: local learning map with prerequisite links.

This is a local planning notebook and text tree.  It is not a course, quiz,
certification or proof of skill.  Personal learning plans need explicit
consent; revoking consent hides nodes and links and keeps the stored records.
No account, cloud service, telemetry or network call is used.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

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
from .field_r8common import (
    clean,
    consent_active,
    default_consent,
    ensure_consent,
    load_consent,
    load_state,
    reject_contact_text,
    renew_consent,
    require_consent,
    rows,
)
from .field_sources import source_records

STATE_FILENAME = "skilltree.json"
SCHEMA_VERSION = 1
MAX_NODES = 300
MAX_LINKS = 1000
MAX_NAME = 120
MAX_NOTE = 400
CATEGORIES: Tuple[str, ...] = (
    "practical",
    "food",
    "water",
    "power",
    "building",
    "health",
    "community",
    "other",
)
NODE_STATUSES: Tuple[str, ...] = ("planned", "learning", "practiced", "taught")
DONE_STATUSES = ("practiced", "taught")

SOURCE_IDS: Tuple[str, ...] = (
    "osha-ladders-1910-23",
    "osha-1910-133",
    "cdc-mental-health-resources",
)

LIMITS = (
    "Skill Tree Visualizer is a local learning map only. It does not train or "
    "certify you, verify competence, check a teacher or replace hands-on "
    "instruction. A node or status is owner-entered text, not a license or "
    "safety approval. Hazardous skills need a qualified instructor and the "
    "right protective equipment. Revoking consent hides the tree and keeps "
    "the records. Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Skill names, categories, notes and progress stay on this machine. Do not "
    "store home addresses, phone numbers, emails or web links. No account, "
    "cloud service, telemetry or location sharing is used. Consent is explicit "
    "and can be revoked; hidden records stay in local state."
)

SAFETY = safety_block(
    "learning_plan_hazard_skills_and_wellbeing",
    why=(
        "A skill label or a checked node can make a person feel ready for work "
        "that is still dangerous. Electrical work, gas, power tools, ladders, "
        "vehicles, water rescue, sharp tools and medical care can cause serious "
        "injury, fire or death without supervised hands-on training. A plan "
        "does not prove that a teacher, method or setup is safe. Long study or "
        "practice can also cause stress, tiredness and mistakes."
    ),
    recognize=(
        "A plan lists a hazardous skill with no qualified instructor or "
        "supervision; protective equipment is missing or damaged; a step feels "
        "unsafe or unclear; someone is very tired, rushed or upset; pain, "
        "dizziness, breathing trouble or an injury; pressure to do a task alone "
        "before training is complete; severe stress, hopelessness or thoughts "
        "of self-harm."
    ),
    safe_procedure=(
        "Treat the tree as a simple plan, not as proof. Pick a low-risk first "
        "step and ask a qualified instructor or experienced tradesperson to "
        "supervise any hazardous skill. Wear the right eye, face, hand, hearing "
        "and breathing protection, keep guards in place, and stop when a step "
        "feels unsafe. Use short practice sessions and take breaks. Do not "
        "change a medicine or treat a health problem with this tool. Tell a "
        "trusted person about your plan and ask for help when a task is beyond "
        "your current training."
    ),
    stop_and_get_help=(
        "Call local emergency services for a fire, shock, fall, deep cut, burn, "
        "eye injury, breathing trouble or any serious injury. Stop using a "
        "damaged tool or equipment and do not try a hazardous repair alone. If "
        "you feel overwhelmed, hopeless or may hurt yourself, call or text 988 "
        "or use 988lifeline.org, and contact a trusted person or local crisis "
        "service now."
    ),
    source_ids=SOURCE_IDS,
)


class SkillTreeError(ValueError):
    """A plain-language skill tree input problem."""


class SkillTreeRefused(SkillTreeError):
    """An owner action was refused to keep consent or limits honest."""


def _choice(value: Any, allowed: Sequence[str], label: str) -> str:
    text = clean(value, 40).lower().replace("_", "-").replace(" ", "-")
    if text not in allowed:
        raise SkillTreeError(f"{label} must be one of: " + ", ".join(allowed))
    return text


def _name_key(row: Mapping[str, Any]) -> Tuple[str, str]:
    return (str(row.get("name") or "").casefold(), str(row.get("id") or ""))


class SkillTreeVisualizer:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "consent": default_consent(),
            "nodes": [],
            "links": [],
        }

    def _load(self) -> Dict[str, Any]:
        state = load_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=SkillTreeError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "consent": load_consent(state, SkillTreeError),
            "nodes": rows(state, "nodes"),
            "links": rows(state, "links"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=SkillTreeError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "skill-tree", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find_node(self, state: Mapping[str, Any], node_id: Any) -> Dict[str, Any]:
        ident = clean(node_id, 60)
        for row in state["nodes"]:
            if row.get("id") == ident:
                return row
        raise SkillTreeError("skill node not found: " + (ident or "(missing)"))

    @staticmethod
    def _find_link(state: Mapping[str, Any], link_id: Any) -> Dict[str, Any]:
        ident = clean(link_id, 60)
        for row in state["links"]:
            if row.get("id") == ident:
                return row
        raise SkillTreeError("skill link not found: " + (ident or "(missing)"))

    @staticmethod
    def _would_cycle(links: Sequence[Mapping[str, Any]], child_id: str, parent_id: str) -> bool:
        """Return True if parent already depends, directly or not, on child."""
        seen = set()
        stack = [parent_id]
        while stack:
            current = stack.pop()
            if current == child_id:
                return True
            if current in seen:
                continue
            seen.add(current)
            for link in links:
                if link.get("child_id") == current:
                    required = str(link.get("requires_id") or "")
                    if required:
                        stack.append(required)
        return False

    def add_node(
        self,
        name: Any,
        *,
        category: Any = "other",
        status: Any = "planned",
        prereq: Any = "",
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        ensure_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=SkillTreeRefused,
            error_cls=SkillTreeError,
            now=self._now(),
            message="Adding a skill node needs explicit consent. Add --consent and --consent-by.",
        )
        clean_name = reject_contact_text(name, "node name", SkillTreeError, limit=MAX_NAME)
        if not clean_name:
            raise SkillTreeError("node name cannot be empty")
        clean_category = _choice(category, CATEGORIES, "category")
        clean_status = _choice(status, NODE_STATUSES, "status")
        clean_note = reject_contact_text(note, "note", SkillTreeError, limit=MAX_NOTE)
        if len(state["nodes"]) >= MAX_NODES:
            raise SkillTreeRefused("skill node list is full; no nodes were deleted")
        parent: Optional[Dict[str, Any]] = None
        if clean(prereq, 60):
            parent = self._find_node(state, prereq)
        node_id = new_id("skill", [row.get("id") for row in state["nodes"]])
        now = self._now()
        node = {
            "id": node_id,
            "name": clean_name,
            "category": clean_category,
            "status": clean_status,
            "note": clean_note,
            "created_at": now,
            "status_updated_at": now,
        }
        state["nodes"].append(node)
        link: Optional[Dict[str, Any]] = None
        if parent is not None:
            if len(state["links"]) >= MAX_LINKS:
                raise SkillTreeRefused("skill link list is full; no links were deleted")
            link = {
                "id": new_id("link", [row.get("id") for row in state["links"]]),
                "child_id": node_id,
                "requires_id": parent["id"],
                "created_at": now,
            }
            state["links"].append(link)
        self._save(state)
        self._log(
            "action",
            "Skill node added",
            clean_name,
            node_id=node_id,
            requires_id=parent.get("id") if parent else "",
        )
        return {
            "ok": True,
            "node": dict(node),
            "link": dict(link) if link else None,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def set_node_status(self, node_id: Any, *, status: Any) -> Dict[str, Any]:
        state = self._load()
        require_consent(
            state["consent"],
            SkillTreeRefused,
            "Add a skill node with --consent before changing progress.",
        )
        row = self._find_node(state, node_id)
        clean_status = _choice(status, NODE_STATUSES, "status")
        row["status"] = clean_status
        row["status_updated_at"] = self._now()
        self._save(state)
        self._log(
            "action",
            "Skill node status changed",
            f"{row.get('name')}: {clean_status}",
            node_id=row["id"],
        )
        return {
            "ok": True,
            "node": dict(row),
            "certified": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def add_link(self, child_id: Any, requires_id: Any) -> Dict[str, Any]:
        state = self._load()
        require_consent(
            state["consent"],
            SkillTreeRefused,
            "Add a skill node with --consent before linking skills.",
        )
        child = self._find_node(state, child_id)
        parent = self._find_node(state, requires_id)
        if child["id"] == parent["id"]:
            raise SkillTreeError("a skill cannot require itself")
        for link in state["links"]:
            if link.get("child_id") == child["id"] and link.get("requires_id") == parent["id"]:
                raise SkillTreeError("that prerequisite link already exists")
        if self._would_cycle(state["links"], str(child["id"]), str(parent["id"])):
            raise SkillTreeError(
                "that prerequisite would create a cycle; a skill cannot depend on itself through other skills"
            )
        if len(state["links"]) >= MAX_LINKS:
            raise SkillTreeRefused("skill link list is full; no links were deleted")
        link = {
            "id": new_id("link", [row.get("id") for row in state["links"]]),
            "child_id": child["id"],
            "requires_id": parent["id"],
            "created_at": self._now(),
        }
        state["links"].append(link)
        self._save(state)
        self._log(
            "action",
            "Skill prerequisite link added",
            f"{child.get('name')} requires {parent.get('name')}",
            link_id=link["id"],
        )
        return {
            "ok": True,
            "link": dict(link),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def list_nodes(self, *, include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        if consent_active(state["consent"]):
            out: List[Dict[str, Any]] = []
            for row in state["nodes"]:
                item = dict(row)
                item["content_hidden"] = False
                out.append(item)
            return out
        if include_hidden:
            return [
                {"id": row.get("id"), "content_hidden": True}
                for row in state["nodes"]
            ]
        return []

    def list_links(self, *, include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        if consent_active(state["consent"]):
            out: List[Dict[str, Any]] = []
            for row in state["links"]:
                item = dict(row)
                item["content_hidden"] = False
                out.append(item)
            return out
        if include_hidden:
            return [
                {"id": row.get("id"), "content_hidden": True}
                for row in state["links"]
            ]
        return []

    @staticmethod
    def _valid_links(
        nodes: Mapping[str, Dict[str, Any]],
        links: Sequence[Mapping[str, Any]],
    ) -> List[Dict[str, Any]]:
        valid: List[Dict[str, Any]] = []
        seen = set()
        for link in links:
            child_id = str(link.get("child_id") or "")
            requires_id = str(link.get("requires_id") or "")
            if child_id not in nodes or requires_id not in nodes or child_id == requires_id:
                continue
            key = (child_id, requires_id)
            if key in seen:
                continue
            seen.add(key)
            valid.append(dict(link))
        return valid

    def tree(self) -> Dict[str, Any]:
        state = self._load()
        nodes = {str(row.get("id")): row for row in state["nodes"]}
        links = self._valid_links(nodes, state["links"])
        base = {
            "ok": True,
            "certified": False,
            "node_count": len(nodes),
            "edge_count": len(links),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }
        if not consent_active(state["consent"]):
            return {
                **base,
                "content_hidden": True,
                "text": "No active consent. Skill nodes and links are hidden and not deleted.",
                "roots": [],
                "cycle_detected": False,
                "hidden_node_count": len(nodes),
                "hidden_link_count": len(links),
            }
        children: Dict[str, List[str]] = {node_id: [] for node_id in nodes}
        has_parent = set()
        for link in links:
            child_id = str(link["child_id"])
            requires_id = str(link["requires_id"])
            children[requires_id].append(child_id)
            has_parent.add(child_id)
        roots = sorted((node_id for node_id in nodes if node_id not in has_parent), key=lambda ident: _name_key(nodes[ident]))
        for node_id in children:
            children[node_id].sort(key=lambda ident: _name_key(nodes[ident]))
        lines: List[str] = []
        visited = set()
        cycle_found = False

        def walk(node_id: str, depth: int, path: set) -> None:
            nonlocal cycle_found
            row = nodes[node_id]
            if node_id in path:
                cycle_found = True
            marker = " (cycle stopped)" if node_id in path else ""
            lines.append("  " * depth + f"- {row.get('name') or 'unnamed skill'} [{row.get('status') or 'planned'}]{marker}")
            if node_id in path:
                return
            visited.add(node_id)
            next_path = set(path)
            next_path.add(node_id)
            for child_id in children.get(node_id, []):
                walk(child_id, depth + 1, next_path)

        for root_id in roots:
            walk(root_id, 0, set())
        remaining = sorted((node_id for node_id in nodes if node_id not in visited), key=lambda ident: _name_key(nodes[ident]))
        cycle_detected = bool(remaining) or cycle_found
        if remaining:
            lines.append("")
            lines.append("Cycle or unreachable prerequisite found in saved links:")
            for node_id in remaining:
                if node_id not in visited:
                    walk(node_id, 0, set())
        text = "\n".join(lines).strip() or "No skill nodes are saved."
        return {
            **base,
            "content_hidden": False,
            "text": text,
            "roots": roots,
            "cycle_detected": cycle_detected,
            "hidden_node_count": 0,
            "hidden_link_count": 0,
        }

    def format_tree(self, data: Mapping[str, Any]) -> str:
        lines = ["Skill Tree (local learning map; not certification)"]
        if data.get("content_hidden"):
            lines.append(str(data.get("text") or "Skill nodes and links are hidden."))
        else:
            lines.append(f"Nodes: {data.get('node_count', 0)}  Links: {data.get('edge_count', 0)}")
            lines.append("")
            lines.append(str(data.get("text") or "No skill nodes are saved."))
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)

    def next_steps(self) -> Dict[str, Any]:
        state = self._load()
        nodes = {str(row.get("id")): row for row in state["nodes"]}
        links = self._valid_links(nodes, state["links"])
        prereqs: Dict[str, List[str]] = {node_id: [] for node_id in nodes}
        for link in links:
            prereqs[str(link["child_id"])].append(str(link["requires_id"]))
        base = {
            "ok": True,
            "not_certified": True,
            "node_count": len(nodes),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }
        if not consent_active(state["consent"]):
            return {
                **base,
                "content_hidden": True,
                "unlocked": [],
                "blocked": [],
                "learning": [],
                "hidden_node_count": len(nodes),
            }
        unlocked: List[Dict[str, Any]] = []
        blocked: List[Dict[str, Any]] = []
        learning: List[Dict[str, Any]] = []
        for node_id, row in nodes.items():
            status = str(row.get("status") or "planned")
            if status == "learning":
                learning.append(dict(row))
                continue
            if status != "planned":
                continue
            waiting = [
                parent_id
                for parent_id in prereqs.get(node_id, [])
                if str((nodes.get(parent_id) or {}).get("status") or "planned") not in DONE_STATUSES
            ]
            if waiting:
                blocked.append(
                    {
                        "node": dict(row),
                        "waiting_for": waiting,
                        "waiting_for_names": [
                            str((nodes.get(parent_id) or {}).get("name") or parent_id)
                            for parent_id in waiting
                        ],
                    }
                )
            else:
                unlocked.append(dict(row))
        unlocked.sort(key=_name_key)
        learning.sort(key=_name_key)
        blocked.sort(key=lambda item: _name_key(item["node"]))
        return {
            **base,
            "content_hidden": False,
            "unlocked": unlocked,
            "blocked": blocked,
            "learning": learning,
            "hidden_node_count": 0,
        }

    def format_next(self, data: Mapping[str, Any]) -> str:
        lines = ["Next skill steps (not certification)"]
        if data.get("content_hidden"):
            lines.append("Skill nodes are hidden by revoked consent (or no active consent).")
            lines.append(f"Hidden nodes: {data.get('hidden_node_count', 0)}")
        else:
            unlocked = data.get("unlocked") or []
            blocked = data.get("blocked") or []
            learning = data.get("learning") or []
            lines.append(f"Ready to start or practice: {len(unlocked)}  Learning: {len(learning)}  Blocked: {len(blocked)}")
            for row in unlocked:
                lines.append(f"- {row.get('name')}  category={row.get('category')}  status={row.get('status')}")
            for row in learning:
                lines.append(f"- learning: {row.get('name')}  category={row.get('category')}")
            for item in blocked:
                names = ", ".join(str(name) for name in item.get("waiting_for_names") or []) or "a prerequisite"
                lines.append(f"- blocked: {item['node'].get('name')}  needs: {names}")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)

    def revoke(self) -> Dict[str, Any]:
        state = self._load()
        if not consent_active(state["consent"]):
            raise SkillTreeRefused("the skill tree consent is already revoked")
        state["consent"]["active"] = False
        state["consent"]["revoked_at"] = self._now()
        self._save(state)
        self._log(
            "decision",
            "Skill tree consent revoked",
            f"hidden nodes={len(state['nodes'])} links={len(state['links'])}",
        )
        return {
            "ok": True,
            "consent": {
                "active": False,
                "revoked_at": state["consent"]["revoked_at"],
                "content_hidden": True,
            },
            "hidden_nodes": len(state["nodes"]),
            "hidden_links": len(state["links"]),
            "message": "Consent revoked. Skill nodes and links are hidden and not deleted.",
            "limits": LIMITS,
        }

    def reconsent(self, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        state = self._load()
        renew_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=SkillTreeRefused,
            error_cls=SkillTreeError,
            now=self._now(),
        )
        self._save(state)
        self._log("decision", "Skill tree consent renewed", str(state["consent"].get("by") or ""))
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "node_count": len(state["nodes"]),
            "link_count": len(state["links"]),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }

    def status(self) -> Dict[str, Any]:
        state = self._load()
        active = consent_active(state["consent"])
        nodes = state["nodes"]
        links = state["links"]
        by_status: Dict[str, int] = {name: 0 for name in NODE_STATUSES}
        by_category: Dict[str, int] = {name: 0 for name in CATEGORIES}
        if active:
            for row in nodes:
                status = str(row.get("status") or "planned")
                category = str(row.get("category") or "other")
                by_status[status] = by_status.get(status, 0) + 1
                by_category[category] = by_category.get(category, 0) + 1
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "content_hidden": not active,
            "node_count": len(nodes) if active else 0,
            "link_count": len(links) if active else 0,
            "hidden_node_count": 0 if active else len(nodes),
            "hidden_link_count": 0 if active else len(links),
            "nodes_by_status": by_status,
            "nodes_by_category": by_category,
            "certified": False,
            "not_certified": True,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = ["Skill Tree (local learning map; not certification)"]
        if data.get("content_hidden"):
            lines.append("Skill nodes and links are hidden by revoked consent (or no active consent).")
            lines.append(f"Hidden nodes: {data.get('hidden_node_count', 0)}  Hidden links: {data.get('hidden_link_count', 0)}")
        else:
            lines.append(f"Nodes: {data.get('node_count', 0)}  Links: {data.get('link_count', 0)}")
            counts = data.get("nodes_by_status") or {}
            lines.append(
                "  ".join(f"{name}={counts.get(name, 0)}" for name in NODE_STATUSES)
            )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "node-add",
            "node-status",
            "link-add",
            "node-list",
            "link-list",
            "tree",
            "next",
            "revoke",
            "reconsent",
            "status",
            "safety",
            "sources",
        ],
        help=(
            "node-add, node-status, link-add, node-list, link-list, tree, next, "
            "revoke, reconsent, status, safety or sources"
        ),
    )
    parser.add_argument("value", nargs="?", default="", help="node name/id or child id")
    parser.add_argument("--node", default="", help="node id for node-status")
    parser.add_argument("--child", default="", help="child node id for link-add")
    parser.add_argument("--requires", default="", help="prerequisite node id for link-add or node-add")
    parser.add_argument("--name", default="", help="node-add: skill name")
    parser.add_argument("--category", default="other", help="node-add: " + ", ".join(CATEGORIES))
    parser.add_argument("--status", default="planned", help="node status: " + ", ".join(NODE_STATUSES))
    parser.add_argument("--prereq", default="", help="node-add: optional prerequisite node id")
    parser.add_argument("--note", default="", help="short note without addresses or contact details")
    parser.add_argument("--consent", action="store_true", help="explicit consent to save a learning plan")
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
    visualizer = SkillTreeVisualizer(workspace)
    try:
        if action == "node-add":
            name = str(getattr(args, "name", "") or "").strip() or value
            result = visualizer.add_node(
                name,
                category=getattr(args, "category", "other"),
                status=getattr(args, "status", "planned"),
                prereq=str(getattr(args, "prereq", "") or "").strip()
                or str(getattr(args, "requires", "") or "").strip(),
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["node"]
                print(
                    f"Added skill node {row['id']}  {row['name']}  category={row['category']}  status={row['status']}"
                )
                print("This is a learning plan note, not certification.")
            return 0
        if action == "node-status":
            ident = str(getattr(args, "node", "") or "").strip() or value
            result = visualizer.set_node_status(ident, status=getattr(args, "status", "planned"))
            if as_json:
                print_json(result)
            else:
                row = result["node"]
                print(f"Skill node {row['id']}  {row['name']} is now {row['status']}.")
            return 0
        if action == "link-add":
            child = str(getattr(args, "child", "") or "").strip() or value
            requires = str(getattr(args, "requires", "") or "").strip()
            result = visualizer.add_link(child, requires)
            if as_json:
                print_json(result)
            else:
                print(f"Linked {result['link']['child_id']} requires {result['link']['requires_id']}.")
            return 0
        if action == "node-list":
            list_rows = visualizer.list_nodes(include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "nodes": list_rows})
            elif not list_rows:
                print("No skill nodes with active consent are saved.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(
                            f"{row['id']}  {row['name']}  category={row['category']}  status={row['status']}"
                        )
            return 0
        if action == "link-list":
            list_rows = visualizer.list_links(include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "links": list_rows})
            elif not list_rows:
                print("No skill links are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(f"{row['id']}  child={row['child_id']}  requires={row['requires_id']}")
            return 0
        if action == "tree":
            data = visualizer.tree()
            if as_json:
                print_json(data)
            else:
                print(visualizer.format_tree(data))
            return 0
        if action == "next":
            data = visualizer.next_steps()
            if as_json:
                print_json(data)
            else:
                print(visualizer.format_next(data))
            return 0
        if action == "revoke":
            result = visualizer.revoke()
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "reconsent":
            result = visualizer.reconsent(
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for the skill tree.")
            return 0
        if action == "status":
            data = visualizer.status()
            if as_json:
                print_json(data)
            else:
                print(visualizer.format_status(data))
            return 0
        if action == "safety":
            block = visualizer.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = visualizer.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Skill Tree Visualizer could not finish", "unknown action", as_json)
        return 2
    except SkillTreeError as exc:
        fail(
            "Skill Tree Visualizer could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, SkillTreeRefused),
        )
        return 1 if isinstance(exc, SkillTreeRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Skill Tree Visualizer could not finish", str(exc), as_json)
        return 2


__all__ = [
    "CATEGORIES",
    "LIMITS",
    "NODE_STATUSES",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "SkillTreeError",
    "SkillTreeRefused",
    "SkillTreeVisualizer",
    "add_arguments",
    "handle_cli",
]
