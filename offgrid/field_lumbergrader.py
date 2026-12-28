"""Scavenged Lumber Grader: local defect screening for reclaimed lumber.

This is a screening log, not a lumber grade stamp, engineering report or
structural approval.  Reclaimed lumber must be regraded by a qualified grader
or engineer before structural use.  OffGrid records owner observations and
never calculates a load rating or declares a piece safe.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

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
from .field_r13common import clean, load_state as load_strict_state, rows
from .field_sources import source_records

STATE_FILENAME = "lumbergrader.json"
SCHEMA_VERSION = 1
MAX_PIECES = 500
MAX_DEFECTS = 5000
MAX_LABEL = 120
MAX_NOTE = 400
CONTEXTS: Tuple[str, ...] = ("nonstructural", "structural", "unknown")
DEFECT_KINDS: Tuple[str, ...] = (
    "knot",
    "crack",
    "split",
    "rot",
    "mold",
    "insect",
    "char",
    "fire",
    "paint",
    "chemical",
    "nail_holes",
    "warp",
    "delamination",
    "unknown",
)
SEVERITIES: Tuple[str, ...] = ("low", "medium", "high", "unknown")
REJECT_KINDS: Tuple[str, ...] = ("rot", "mold", "insect", "char", "fire", "paint", "chemical", "unknown")

SOURCE_IDS: Tuple[str, ...] = (
    "usfs-reclaimed-lumber",
    "usfs-wood-assessment",
    "osha-1910-133",
    "osha-1910-212",
)

LIMITS = (
    "Scavenged Lumber Grader is an owner screening log only. It is not a lumber "
    "grade stamp, qualified grader, engineer, building inspector or structural "
    "approval. OffGrid does not calculate load capacity, span or fastener "
    "sizes, and it never approves structural use. Reclaimed lumber must be "
    "regraded by a qualified grader or engineer before structural use. No "
    "prices are recorded. Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Piece labels, sizes, defect notes and screening results stay on this "
    "machine. No account, cloud service, telemetry or upload is used."
)

SAFETY = safety_block(
    "reclaimed_lumber_structural_and_tool_safety",
    why=(
        "Reclaimed lumber can hide rot, insect damage, deep cracks, large knots, "
        "embedded nails or staples, old paint and chemical treatments. "
        "Reclaimed lumber must be regraded before reuse, and existing grading "
        "rules do not cover many kinds of reuse damage. Using a weak or damaged "
        "piece for a beam, joist, wall, floor, roof, ladder or scaffold can "
        "cause a collapse. Cutting, sanding or pulling metal can cause deep "
        "cuts, eye injury, kickback, fire or exposure to lead, mold and "
        "chemicals."
    ),
    recognize=(
        "Soft, spongy or crumbly wood; insect tunnels or powder; deep cracks or "
        "splits; large or clustered knots; char or severe burn damage; twisted or "
        "warped boards; delamination; many nail holes; unknown paint, stain, "
        "treatment or chemical smell; nails, staples or wire left in the piece; "
        "mold or a musty smell; any beam, joist, load-bearing wall, floor, roof, "
        "ladder or scaffold use without a grade stamp and qualified review."
    ),
    safe_procedure=(
        "Inspect every face and end in good light. Treat any rot, insect damage, "
        "char, unknown paint or chemical treatment as a stop for structural use, "
        "food contact, animal bedding and indoor dust. Keep painted or treated "
        "wood out of sanding and cutting where dust could be breathed in. Look "
        "for and account for metal fasteners before any cut; wear eye protection "
        "and use guarded tools. Store lumber dry and off the ground. For any "
        "structural use, ask a qualified lumber grader or engineer to regrade the "
        "piece and ask the local building official what is allowed. OffGrid gives "
        "no load rating, span, fastener or structural approval."
    ),
    stop_and_get_help=(
        "Stop for a sagging or cracked structural member, a collapse risk, fire, "
        "smoke, a shock, a deep cut, an eye injury or trouble breathing from dust "
        "or fumes. Call local emergency services and follow dispatcher "
        "instructions. Contact a qualified grader, engineer or building official "
        "before using salvaged lumber where strength matters."
    ),
    source_ids=SOURCE_IDS,
)


class LumberGraderError(ValueError):
    """A plain-language lumber screening input problem."""


class LumberGraderRefused(LumberGraderError):
    """An owner action was refused to keep safety or caps honest."""


def _choice(value: Any, allowed: Tuple[str, ...], label: str) -> str:
    text = clean(value, 30).lower()
    if text not in allowed:
        raise LumberGraderError(f"{label} must be one of: " + ", ".join(allowed))
    return text


def _dimension(value: Any, label: str, maximum: float) -> float:
    number = finite_number(value, label, error_cls=LumberGraderError)
    if number <= 0 or number > maximum:
        raise LumberGraderError(f"{label} must be greater than 0 and at most {maximum:g}")
    return round(number, 2)


class LumberGrader:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {"version": SCHEMA_VERSION, "pieces": [], "defects": []}

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=LumberGraderError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "pieces": rows(state, "pieces"),
            "defects": rows(state, "defects"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=LumberGraderError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "lumber-grader", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find_piece(self, state: Mapping[str, Any], piece_id: Any) -> Dict[str, Any]:
        ident = clean(piece_id, 60)
        for row in state["pieces"]:
            if row.get("id") == ident:
                return row
        raise LumberGraderError("piece not found: " + (ident or "(missing)"))

    def add_piece(
        self,
        label: Any,
        *,
        length_ft: Any,
        thickness_in: Any,
        width_in: Any,
        context: Any = "unknown",
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_label = clean(label, MAX_LABEL)
        if not clean_label:
            raise LumberGraderError("piece label cannot be empty")
        ctx = _choice(context, CONTEXTS, "context")
        state = self._load()
        if len(state["pieces"]) >= MAX_PIECES:
            raise LumberGraderRefused("piece list is full; no pieces were deleted")
        row = {
            "id": new_id("piece", [item.get("id") for item in state["pieces"]]),
            "label": clean_label,
            "length_ft": _dimension(length_ft, "length-ft", 200.0),
            "thickness_in": _dimension(thickness_in, "thickness-in", 48.0),
            "width_in": _dimension(width_in, "width-in", 48.0),
            "context": ctx,
            "note": clean(note, MAX_NOTE),
            "created_at": self._now(),
        }
        state["pieces"].append(row)
        self._save(state)
        self._log("action", "Salvaged lumber piece added", clean_label, piece_id=row["id"])
        return {
            "ok": True,
            "piece": row,
            "grade_stamp": False,
            "structural_use_approved": False,
            "limits": LIMITS,
        }

    def list_pieces(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._load()["pieces"]]

    def add_defect(
        self,
        piece_id: Any,
        *,
        kind: Any,
        severity: Any = "unknown",
        note: Any = "",
    ) -> Dict[str, Any]:
        defect_kind = _choice(kind, DEFECT_KINDS, "kind")
        level = _choice(severity, SEVERITIES, "severity")
        state = self._load()
        piece = self._find_piece(state, piece_id)
        if len(state["defects"]) >= MAX_DEFECTS:
            raise LumberGraderRefused("defect list is full; no defects were deleted")
        row = {
            "id": new_id("defect", [item.get("id") for item in state["defects"]]),
            "piece_id": piece["id"],
            "kind": defect_kind,
            "severity": level,
            "note": clean(note, MAX_NOTE),
            "created_at": self._now(),
        }
        state["defects"].append(row)
        self._save(state)
        stop = defect_kind in REJECT_KINDS or level in ("high", "unknown")
        if stop:
            self._log("alert", "Salvaged lumber defect stop", f"{defect_kind} ({level})", piece_id=piece["id"], defect_id=row["id"])
        else:
            self._log("observation", "Salvaged lumber defect recorded", f"{defect_kind} ({level})", piece_id=piece["id"], defect_id=row["id"])
        return {
            "ok": True,
            "defect": row,
            "stop_line": stop,
            "message": (
                "Stop. Do not use this piece where strength, food contact or clean indoor air matters. "
                "Treat it as rejected until a qualified person inspects it."
                if stop
                else "Defect recorded. Screening is still needed; OffGrid does not grade lumber."
            ),
            "limits": LIMITS,
        }

    def list_defects(self, *, piece_id: Any = "") -> List[Dict[str, Any]]:
        wanted = clean(piece_id, 60)
        out: List[Dict[str, Any]] = []
        for row in self._load()["defects"]:
            if wanted and row.get("piece_id") != wanted:
                continue
            out.append(dict(row))
        return out

    def _screen_one(self, piece: Mapping[str, Any], defects: List[Dict[str, Any]]) -> Dict[str, Any]:
        stop_defects = [
            row
            for row in defects
            if row.get("kind") in REJECT_KINDS or row.get("severity") in ("high", "unknown")
        ]
        if not defects:
            screening = "not_assessed"
            accepted_for: List[str] = []
            message = (
                "No defects are recorded, so this piece is not assessed. Check every face and end "
                "before reuse. OffGrid does not grade or certify lumber."
            )
        elif stop_defects:
            screening = "rejected_stop"
            accepted_for = []
            message = (
                "Stop. One or more recorded defects rule out reuse where strength, food contact or "
                "clean indoor air matters. Ask a qualified grader or engineer before any further use."
            )
        elif piece.get("context") == "structural":
            screening = "needs_qualified_grader"
            accepted_for = ["nonstructural_or_workshop_use_only_until_regraded"]
            message = (
                "Structural use is not approved. Reclaimed lumber must be regraded by a qualified "
                "grader or engineer before structural use, and the local building official decides "
                "what is allowed."
            )
        elif piece.get("context") == "nonstructural":
            screening = "nonstructural_use_only"
            accepted_for = ["nonstructural_use_only"]
            message = (
                "Screened for nonstructural use only, based on owner notes. This is not a grade, "
                "certificate or structural approval."
            )
        else:
            screening = "needs_context"
            accepted_for = []
            message = (
                "Say how you plan to use the piece. No use is approved until the context is known, "
                "and structural use always needs a qualified grader or engineer."
            )
        return {
            "ok": True,
            "piece": dict(piece),
            "defects": [dict(row) for row in defects],
            "defect_count": len(defects),
            "stop_defects": [dict(row) for row in stop_defects],
            "screening": screening,
            "accepted_for": accepted_for,
            "message": message,
            "grade_stamp": False,
            "certified": False,
            "structural_use_approved": False,
            "structural_review_required": True,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def screen(self, piece_id: Any) -> Dict[str, Any]:
        state = self._load()
        piece = self._find_piece(state, piece_id)
        defects = [row for row in state["defects"] if row.get("piece_id") == piece["id"]]
        result = self._screen_one(piece, defects)
        result["sources"] = self.sources()
        return result

    def status(self) -> Dict[str, Any]:
        state = self._load()
        by_piece: Dict[str, List[Dict[str, Any]]] = {}
        for row in state["defects"]:
            by_piece.setdefault(str(row.get("piece_id")), []).append(row)
        counts: Dict[str, int] = {}
        rows_out: List[Dict[str, Any]] = []
        for piece in state["pieces"]:
            screened = self._screen_one(piece, by_piece.get(str(piece.get("id")), []))
            screening = str(screened["screening"])
            counts[screening] = counts.get(screening, 0) + 1
            rows_out.append(
                {
                    "id": piece.get("id"),
                    "label": piece.get("label"),
                    "context": piece.get("context"),
                    "defect_count": screened["defect_count"],
                    "screening": screening,
                    "structural_use_approved": False,
                }
            )
        return {
            "ok": True,
            "piece_count": len(state["pieces"]),
            "defect_count": len(state["defects"]),
            "screening_counts": counts,
            "pieces": rows_out,
            "grade_stamp": False,
            "structural_use_approved": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_screen(self, data: Mapping[str, Any]) -> str:
        piece = data.get("piece") or {}
        lines = [
            "Scavenged Lumber Grader (owner screening only; not a grade stamp or structural approval)",
            f"Piece: {piece.get('id')}  {piece.get('label')}  {piece.get('thickness_in')} x {piece.get('width_in')} in x {piece.get('length_ft')} ft",
            f"Context: {piece.get('context')}  Screening: {data.get('screening')}  Defects: {data.get('defect_count', 0)}",
            str(data.get("message") or ""),
        ]
        for row in data.get("defects") or []:
            lines.append(f"- {row.get('kind')}  severity={row.get('severity')}  {row.get('note', '')}".rstrip())
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Scavenged Lumber Grader",
            f"Pieces: {data.get('piece_count', 0)}  Defects: {data.get('defect_count', 0)}  "
            f"Structural approvals: 0",
        ]
        for row in data.get("pieces") or []:
            lines.append(
                f"- {row.get('id')}  {row.get('label')}  {row.get('context')}  "
                f"{row.get('screening')}  defects={row.get('defect_count')}"
            )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "piece-add",
            "piece-list",
            "defect-add",
            "defect-list",
            "screen",
            "status",
            "safety",
            "sources",
        ],
        help="piece-add, piece-list, defect-add, defect-list, screen, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="piece label or id")
    parser.add_argument("--piece", default="", help="piece id")
    parser.add_argument("--label", default="", help="piece-add: piece label")
    parser.add_argument("--length-ft", dest="length_ft", default="", help="piece-add: length in feet")
    parser.add_argument("--thickness-in", dest="thickness_in", default="", help="piece-add: thickness in inches")
    parser.add_argument("--width-in", dest="width_in", default="", help="piece-add: width in inches")
    parser.add_argument("--context", default="unknown", help="piece-add: " + ", ".join(CONTEXTS))
    parser.add_argument("--kind", default="", help="defect-add: " + ", ".join(DEFECT_KINDS))
    parser.add_argument("--severity", default="unknown", help="defect-add: " + ", ".join(SEVERITIES))
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    grader = LumberGrader(workspace)
    try:
        if action == "piece-add":
            result = grader.add_piece(
                str(getattr(args, "label", "") or "").strip() or value,
                length_ft=getattr(args, "length_ft", ""),
                thickness_in=getattr(args, "thickness_in", ""),
                width_in=getattr(args, "width_in", ""),
                context=getattr(args, "context", "unknown"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["piece"]
                print(f"Added piece {row['id']}  {row['label']}  {row['thickness_in']} x {row['width_in']} in x {row['length_ft']} ft  context={row['context']}")
                print("No grade stamp and no structural approval. Screen defects before reuse.")
            return 0
        if action == "piece-list":
            list_rows = grader.list_pieces()
            if as_json:
                print_json({"ok": True, "pieces": list_rows})
            elif not list_rows:
                print("No salvaged lumber pieces are saved.")
            else:
                for row in list_rows:
                    print(
                        f"{row['id']}  {row['label']}  {row['thickness_in']} x {row['width_in']} in x "
                        f"{row['length_ft']} ft  context={row['context']}"
                    )
            return 0
        if action == "defect-add":
            ident = str(getattr(args, "piece", "") or "").strip() or value
            result = grader.add_defect(
                ident,
                kind=getattr(args, "kind", ""),
                severity=getattr(args, "severity", "unknown"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["defect"]
                print(f"Recorded defect {row['id']}  {row['kind']}  severity={row['severity']}")
                print(result["message"])
            return 0
        if action == "defect-list":
            ident = str(getattr(args, "piece", "") or "").strip()
            list_rows = grader.list_defects(piece_id=ident)
            if as_json:
                print_json({"ok": True, "defects": list_rows})
            elif not list_rows:
                print("No lumber defects are saved for that piece.")
            else:
                for row in list_rows:
                    print(f"{row['id']}  piece={row['piece_id']}  {row['kind']}  severity={row['severity']}  {row.get('note', '')}".rstrip())
            return 0
        if action == "screen":
            ident = str(getattr(args, "piece", "") or "").strip() or value
            result = grader.screen(ident)
            if as_json:
                print_json(result)
            else:
                print(grader.format_screen(result))
            return 0
        if action == "status":
            data = grader.status()
            if as_json:
                print_json(data)
            else:
                print(grader.format_status(data))
            return 0
        if action == "safety":
            block = grader.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = grader.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Scavenged Lumber Grader could not finish", "unknown action", as_json)
        return 2
    except LumberGraderError as exc:
        fail("Scavenged Lumber Grader could not finish", str(exc), as_json, refused=isinstance(exc, LumberGraderRefused))
        return 1 if isinstance(exc, LumberGraderRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Scavenged Lumber Grader could not finish", str(exc), as_json)
        return 2


__all__ = [
    "CONTEXTS",
    "DEFECT_KINDS",
    "LIMITS",
    "PRIVACY_NOTE",
    "REJECT_KINDS",
    "SAFETY",
    "SCHEMA_VERSION",
    "SEVERITIES",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "LumberGrader",
    "LumberGraderError",
    "LumberGraderRefused",
    "add_arguments",
    "handle_cli",
]
