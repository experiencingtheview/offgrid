"""OffGrid Pen Pal: private local pen pal and letter notebook.

This is a local letter journal and printable copy tool.  It does not match
people, send, mail, publish or receive messages.  Personal names, interests
and letters need explicit consent; revoking consent hides them and keeps the
stored records.  Contact details such as addresses, phone numbers, emails and
web links are refused before saving.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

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
from .field_print import (
    export_printable_copy,
    html_document,
    html_escape,
    html_header,
    html_note_sections,
    text_header,
    text_note_sections,
)
from .field_r8common import (
    clean,
    consent_active,
    default_consent,
    ensure_consent,
    load_consent,
    load_state,
    parse_day,
    reject_contact_text,
    renew_consent,
    require_consent,
    rows,
    today_date,
)
from .field_sources import source_records

STATE_FILENAME = "penpal.json"
SCHEMA_VERSION = 1
MAX_PALS = 100
MAX_LETTERS = 2000
MAX_NAME = 120
MAX_INTERESTS = 500
MAX_PREFERENCE = 300
MAX_NOTE = 400
MAX_BODY = 3000
LETTER_DIRECTIONS: Tuple[str, ...] = ("sent", "received", "draft")

SOURCE_IDS: Tuple[str, ...] = (
    "ftc-avoid-scam",
    "ftc-romance-scams",
    "ready-plan",
)

LIMITS = (
    "OffGrid Pen Pal is a local letter notebook and printable copy tool only. "
    "It does not match people, verify identity or age, send, mail, publish or "
    "receive letters, and it gives no emergency service. It refuses addresses, "
    "ZIP codes, coordinates, email addresses, phone numbers and web links. "
    "Never send money, gift cards, wire transfers or cryptocurrency to a pen "
    "pal. Revoking consent hides pen pals and letters and keeps the records. "
    "Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Pen pal names, interests, general preferences and letters stay on this "
    "machine. Use only general labels and details people agreed to share. No "
    "account, cloud service, telemetry, tracking, sending or publishing is "
    "used. Contact details are refused before saving. Consent is explicit and "
    "can be revoked; hidden records stay in local state."
)

SAFETY = safety_block(
    "pen_pal_privacy_and_romance_scams",
    why=(
        "A pen pal can be a stranger. Sharing personal details or building "
        "trust too fast can lead to scams, impersonation, theft, stalking or an "
        "unsafe meeting. Scammers use fake profiles, rush affection, claim they "
        "cannot meet in person, and then ask for money for a travel ticket, a "
        "medical emergency or another urgent need. OffGrid does not verify "
        "anyone or send letters."
    ),
    recognize=(
        "A pen pal asks for money, gift cards, wire transfer, cryptocurrency or "
        "bank details; asks you to forward a check or package; rushes love or "
        "secrecy; says they cannot meet or video call; tells a story meant to "
        "gain sympathy; asks for your home address, phone, photos or financial "
        "details early; sends unknown links; threatens you or makes you feel "
        "unsafe; asks to meet alone in an isolated place."
    ),
    safe_procedure=(
        "Keep letters local and record only general labels and interests people "
        "agreed to share. Never send money, gifts, gift cards, wire transfers, "
        "cryptocurrency or bank details. Do not store or share a home address, "
        "phone number, email address or web link here. Use a local community "
        "hub for letter exchange when possible. Slow down, ask questions and "
        "listen to people you trust. Meet only in a public place, tell someone "
        "where you are going and bring another person when you can. End contact "
        "if a request feels wrong; never fight or confront a scammer."
    ),
    stop_and_get_help=(
        "Call local emergency services now for a threat, violence, stalking or "
        "immediate danger. Leave an unsafe meeting and go to a public place. "
        "Cut off contact if you suspect a scam and do not send money. Report "
        "scams and fraud to ReportFraud.ftc.gov. Use a trusted person and a "
        "local emergency plan for urgent help."
    ),
    source_ids=SOURCE_IDS,
)


class PenPalError(ValueError):
    """A plain-language pen pal input problem."""


class PenPalRefused(PenPalError):
    """An owner action was refused to keep consent or privacy honest."""


def _direction(value: Any) -> str:
    text = clean(value, 20).lower().replace("-", "_").replace(" ", "_")
    if text not in LETTER_DIRECTIONS:
        raise PenPalError("direction must be one of: " + ", ".join(LETTER_DIRECTIONS))
    return text


def _name_key(row: Mapping[str, Any]) -> Tuple[str, str]:
    return (str(row.get("name") or "").casefold(), str(row.get("id") or ""))


class PenPalNotebook:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "consent": default_consent(),
            "pals": [],
            "letters": [],
        }

    def _load(self) -> Dict[str, Any]:
        state = load_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=PenPalError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "consent": load_consent(state, PenPalError),
            "pals": rows(state, "pals"),
            "letters": rows(state, "letters"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=PenPalError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "pen-pal", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find_pal(self, state: Mapping[str, Any], pal_id: Any) -> Dict[str, Any]:
        ident = clean(pal_id, 60)
        for row in state["pals"]:
            if row.get("id") == ident:
                return row
        raise PenPalError("pen pal not found: " + (ident or "(missing)"))

    def _find_letter(self, state: Mapping[str, Any], letter_id: Any) -> Dict[str, Any]:
        ident = clean(letter_id, 60)
        for row in state["letters"]:
            if row.get("id") == ident:
                return row
        raise PenPalError("letter not found: " + (ident or "(missing)"))

    def add_pal(
        self,
        name: Any,
        *,
        interests: Any = "",
        contact_preference: Any = "",
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        ensure_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=PenPalRefused,
            error_cls=PenPalError,
            now=self._now(),
            message="Adding a pen pal needs explicit consent. Add --consent and --consent-by.",
        )
        clean_name = reject_contact_text(name, "pen pal name", PenPalError, limit=MAX_NAME)
        if not clean_name:
            raise PenPalError("pen pal name or label cannot be empty")
        clean_interests = reject_contact_text(
            interests, "interests", PenPalError, limit=MAX_INTERESTS
        )
        clean_preference = reject_contact_text(
            contact_preference, "contact preference", PenPalError, limit=MAX_PREFERENCE
        )
        clean_note = reject_contact_text(note, "note", PenPalError, limit=MAX_NOTE)
        if len(state["pals"]) >= MAX_PALS:
            raise PenPalRefused("pen pal list is full; no pen pals were deleted")
        row = {
            "id": new_id("pal", [item.get("id") for item in state["pals"]]),
            "name": clean_name,
            "interests": clean_interests,
            "contact_preference": clean_preference,
            "note": clean_note,
            "created_at": self._now(),
        }
        state["pals"].append(row)
        self._save(state)
        self._log("decision", "Pen pal consent recorded", clean_name, pal_id=row["id"])
        return {
            "ok": True,
            "pal": dict(row),
            "no_contact_details_stored": True,
            "no_sending": True,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def list_pals(self, *, include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        if consent_active(state["consent"]):
            out: List[Dict[str, Any]] = []
            for row in state["pals"]:
                item = dict(row)
                item["content_hidden"] = False
                out.append(item)
            return out
        if include_hidden:
            return [
                {"id": row.get("id"), "content_hidden": True}
                for row in state["pals"]
            ]
        return []

    def add_letter(
        self,
        pal_id: Any,
        *,
        direction: Any = "sent",
        body: Any,
        on: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        require_consent(
            state["consent"],
            PenPalRefused,
            "Add a pen pal with --consent before saving letters.",
        )
        pal = self._find_pal(state, pal_id)
        clean_direction = _direction(direction)
        clean_body = reject_contact_text(body, "letter body", PenPalError, limit=MAX_BODY)
        if not clean_body:
            raise PenPalError("letter body cannot be empty")
        clean_note = reject_contact_text(note, "note", PenPalError, limit=MAX_NOTE)
        day = parse_day(on, "on", PenPalError, default=today_date(self.clock))
        if len(state["letters"]) >= MAX_LETTERS:
            raise PenPalRefused("letter list is full; no letters were deleted")
        row = {
            "id": new_id("letter", [item.get("id") for item in state["letters"]]),
            "pal_id": pal["id"],
            "direction": clean_direction,
            "on": day.isoformat(),
            "body": clean_body,
            "note": clean_note,
            "created_at": self._now(),
        }
        state["letters"].append(row)
        self._save(state)
        self._log(
            "action",
            "Pen pal letter saved",
            f"{row['direction']} on {row['on']}",
            pal_id=pal["id"],
            letter_id=row["id"],
        )
        return {
            "ok": True,
            "letter": dict(row),
            "no_sending": True,
            "no_contact_details_stored": True,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    @staticmethod
    def _letter_summary(row: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "id": row.get("id"),
            "pal_id": row.get("pal_id"),
            "direction": row.get("direction"),
            "on": row.get("on"),
            "note": row.get("note", ""),
            "body_chars": len(str(row.get("body") or "")),
            "created_at": row.get("created_at", ""),
            "content_hidden": False,
        }

    def list_letters(
        self,
        pal_id: Any = "",
        *,
        include_hidden: bool = False,
    ) -> List[Dict[str, Any]]:
        state = self._load()
        wanted = clean(pal_id, 60) if pal_id else ""
        active = consent_active(state["consent"])
        rows_out: List[Dict[str, Any]] = []
        for row in state["letters"]:
            if wanted and row.get("pal_id") != wanted:
                continue
            if active:
                rows_out.append(self._letter_summary(row))
            elif include_hidden:
                rows_out.append({"id": row.get("id"), "content_hidden": True})
        rows_out.sort(
            key=lambda row: (
                str(row.get("on") or ""),
                str(row.get("created_at") or ""),
                str(row.get("id") or ""),
            )
        )
        return rows_out

    def show_letter(self, letter_id: Any) -> Dict[str, Any]:
        state = self._load()
        row = self._find_letter(state, letter_id)
        if not consent_active(state["consent"]):
            return {
                "ok": True,
                "letter": {"id": row.get("id"), "content_hidden": True},
                "content_hidden": True,
                "limits": LIMITS,
                "privacy_note": PRIVACY_NOTE,
            }
        item = dict(row)
        item["content_hidden"] = False
        return {
            "ok": True,
            "letter": item,
            "content_hidden": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }

    def _selected(self, letter_id: Any = "") -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
        state = self._load()
        if not consent_active(state["consent"]):
            raise PenPalRefused(
                "Export needs active consent. Add a pen pal with --consent first."
            )
        pals = {str(row.get("id")): dict(row) for row in state["pals"]}
        letters = [dict(row) for row in state["letters"]]
        if clean(letter_id, 60):
            selected_letter = self._find_letter(state, letter_id)
            if str(selected_letter.get("pal_id")) not in pals:
                raise PenPalError("the pen pal for that letter was not found")
            letters = [selected_letter]
        wanted_pals = {str(row.get("pal_id")) for row in letters}
        if clean(letter_id, 60):
            pals = {
                pal_id: row
                for pal_id, row in pals.items()
                if pal_id in wanted_pals
            }
        ordered = sorted(pals.values(), key=_name_key)
        pal_order = {str(row.get("id")): index for index, row in enumerate(ordered)}
        letters.sort(
            key=lambda row: (
                pal_order.get(str(row.get("pal_id")), 999999),
                str(row.get("on") or ""),
                str(row.get("id") or ""),
            )
        )
        return state, {str(row.get("id")): row for row in ordered}, letters

    def render_text(self, letter_id: Any = "") -> str:
        _state, pals, letters = self._selected(letter_id)
        ordered_pals = sorted(pals.values(), key=_name_key)
        lines = text_header(
            "OFFGRID PEN PAL LETTERS",
            26,
            "Private local letter drafts and notes. Nothing is sent, mailed or published.",
            f"Active pen pals: {len(ordered_pals)}  Letters: {len(letters)}",
        )
        if not ordered_pals:
            lines.append("- none")
        for pal in ordered_pals:
            lines.extend(["", f"- {pal.get('name')}"])
            if pal.get("interests"):
                lines.append("  Interests: " + str(pal.get("interests")))
            if pal.get("contact_preference"):
                lines.append("  Contact preference: " + str(pal.get("contact_preference")))
            if pal.get("note"):
                lines.append("  Note: " + str(pal.get("note")))
            pal_letters = [row for row in letters if row.get("pal_id") == pal.get("id")]
            if not pal_letters:
                lines.append("  Letters: none")
            for letter in pal_letters:
                lines.append(
                    f"  [{letter.get('direction')}] {letter.get('on')}  ({letter.get('id')})"
                )
                for body_line in str(letter.get("body") or "").splitlines():
                    lines.append("    " + body_line)
                if letter.get("note"):
                    lines.append("  Letter note: " + str(letter.get("note")))
        lines.extend(
            text_note_sections(
                (
                    ("Limits", LIMITS),
                    ("Privacy", PRIVACY_NOTE),
                )
            )
        )
        return "\n".join(lines).strip() + "\n"

    def render_html(self, letter_id: Any = "") -> str:
        _state, pals, letters = self._selected(letter_id)
        ordered_pals = sorted(pals.values(), key=_name_key)
        esc = html_escape
        parts = html_header(
            "OffGrid Pen Pal Letters",
            "Private local letter drafts and notes. Nothing is sent, mailed or published.",
            f'<p class="note">Active pen pals: {len(ordered_pals)}. Letters: {len(letters)}.</p>',
        )
        if not ordered_pals:
            parts.append("<p>No active pen pals are saved.</p>")
        for pal in ordered_pals:
            parts.append('<section class="item">')
            parts.append(f"<h2>{esc(pal.get('name') or 'unnamed pen pal')}</h2>")
            if pal.get("interests"):
                parts.append(f'<p class="note">Interests: {esc(pal.get("interests"))}</p>')
            if pal.get("contact_preference"):
                parts.append(
                    f'<p class="note">Contact preference: {esc(pal.get("contact_preference"))}</p>'
                )
            if pal.get("note"):
                parts.append(f'<p class="note">Note: {esc(pal.get("note"))}</p>')
            pal_letters = [row for row in letters if row.get("pal_id") == pal.get("id")]
            if not pal_letters:
                parts.append("<p>No letters are saved for this pen pal.</p>")
            for letter in pal_letters:
                parts.append('<div class="item">')
                parts.append(
                    f"<h3>{esc(letter.get('direction'))} letter - {esc(letter.get('on'))}</h3>"
                )
                parts.append(f"<pre>{esc(str(letter.get('body') or '').rstrip())}</pre>")
                if letter.get("note"):
                    parts.append(f'<p class="note">Letter note: {esc(letter.get("note"))}</p>')
                parts.append("</div>")
            parts.append("</section>")
        parts.extend(
            html_note_sections(
                (
                    ("Limits", LIMITS),
                    ("Privacy", PRIVACY_NOTE),
                )
            )
        )
        return html_document("OffGrid Pen Pal Letters", "\n".join(parts))

    def export(
        self,
        out_path: Any,
        *,
        fmt: Any = "text",
        letter_id: Any = "",
    ) -> Dict[str, Any]:
        selected = clean(letter_id, 60) if letter_id else ""
        return export_printable_copy(
            out_path,
            fmt=fmt,
            error_cls=PenPalError,
            refused_cls=PenPalRefused,
            render_text=lambda: self.render_text(selected),
            render_html=lambda: self.render_html(selected),
            log=self._log,
            log_title="Pen pal letter sheet exported",
            subject="pen pal letter sheet",
            limits=LIMITS,
            privacy_note=PRIVACY_NOTE,
        )

    def revoke(self) -> Dict[str, Any]:
        state = self._load()
        if not consent_active(state["consent"]):
            raise PenPalRefused("the pen pal consent is already revoked")
        state["consent"]["active"] = False
        state["consent"]["revoked_at"] = self._now()
        self._save(state)
        self._log(
            "decision",
            "Pen pal consent revoked",
            f"hidden pals={len(state['pals'])} letters={len(state['letters'])}",
        )
        return {
            "ok": True,
            "consent": {
                "active": False,
                "revoked_at": state["consent"]["revoked_at"],
                "content_hidden": True,
            },
            "hidden_pals": len(state["pals"]),
            "hidden_letters": len(state["letters"]),
            "message": "Consent revoked. Pen pals and letters are hidden and not deleted.",
            "limits": LIMITS,
        }

    def reconsent(self, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        state = self._load()
        renew_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=PenPalRefused,
            error_cls=PenPalError,
            now=self._now(),
        )
        self._save(state)
        self._log("decision", "Pen pal consent renewed", str(state["consent"].get("by") or ""))
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "pal_count": len(state["pals"]),
            "letter_count": len(state["letters"]),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }

    def guide(self) -> Dict[str, Any]:
        steps = [
            "Keep letters in a local community letter exchange when possible; OffGrid does not send or mail them.",
            "Record only general labels, interests and contact preferences people agreed to share. Never store a home address, phone number, email address, web link, ZIP code or coordinate.",
            "Go slowly. A real friend does not rush love, ask for secrecy or demand personal details early.",
            "Never send money, gifts, gift cards, wire transfers, cryptocurrency or bank details. Do not forward checks or packages for a pen pal.",
            "Cut off contact if a request feels wrong. Talk to someone you trust and report scams to ReportFraud.ftc.gov.",
            "If you ever meet in person, choose a public place, tell someone where you are going and bring another person when you can.",
            "Call local emergency services for a threat, violence, stalking or immediate danger.",
        ]
        return {
            "ok": True,
            "steps": steps,
            "no_sending": True,
            "no_publishing": True,
            "no_contact_details_stored": True,
            "no_money": True,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_guide(self, data: Mapping[str, Any]) -> str:
        lines = ["OffGrid Pen Pal safety checklist (local only; nothing is sent or mailed)"]
        for index, step in enumerate(data.get("steps") or [], start=1):
            lines.append(f"{index}. {step}")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)

    def status(self) -> Dict[str, Any]:
        state = self._load()
        active = consent_active(state["consent"])
        pals = state["pals"]
        letters = state["letters"]
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "content_hidden": not active,
            "pal_count": len(pals) if active else 0,
            "letter_count": len(letters) if active else 0,
            "hidden_pal_count": 0 if active else len(pals),
            "hidden_letter_count": 0 if active else len(letters),
            "pals": [
                {**dict(row), "content_hidden": False} for row in pals
            ]
            if active
            else [],
            "no_sending": True,
            "no_publishing": True,
            "no_contact_details_stored": True,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "OffGrid Pen Pal (private local letter notebook; nothing is sent or mailed)",
        ]
        if data.get("content_hidden"):
            lines.append("Pen pals and letters are hidden by revoked consent (or no active consent).")
            lines.append(
                f"Hidden pen pals: {data.get('hidden_pal_count', 0)}  "
                f"Hidden letters: {data.get('hidden_letter_count', 0)}"
            )
        else:
            lines.append(
                f"Pen pals with consent: {data.get('pal_count', 0)}  Letters: {data.get('letter_count', 0)}"
            )
            for row in data.get("pals") or []:
                lines.append(f"- {row.get('id')}  {row.get('name')}")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "pal-add",
            "pal-list",
            "letter-add",
            "letter-list",
            "letter-show",
            "export",
            "guide",
            "revoke",
            "reconsent",
            "status",
            "safety",
            "sources",
        ],
        help=(
            "pal-add, pal-list, letter-add, letter-list, letter-show, export, "
            "guide, revoke, reconsent, status, safety or sources"
        ),
    )
    parser.add_argument("value", nargs="?", default="", help="pal name/id, letter id or export path")
    parser.add_argument("--pal", dest="pal_id", default="", help="pen pal id")
    parser.add_argument("--letter", dest="letter_id", default="", help="letter id for letter-show or export")
    parser.add_argument("--name", default="", help="pal-add: name or label")
    parser.add_argument("--interests", default="", help="pal-add: general interests people agreed to share")
    parser.add_argument("--contact-preference", dest="contact_preference", default="", help="pal-add: general contact preference, no address or link")
    parser.add_argument("--direction", default="sent", help="letter-add: " + ", ".join(LETTER_DIRECTIONS))
    parser.add_argument("--body", default="", help="letter-add: letter text without contact details")
    parser.add_argument("--on", default="", help="letter-add: date YYYY-MM-DD (default today UTC)")
    parser.add_argument("--note", default="", help="short note without addresses or contact details")
    parser.add_argument("--out", default="", help="export: local output file (must not exist)")
    parser.add_argument("--format", default="text", help="export: text or html")
    parser.add_argument("--consent", action="store_true", help="explicit consent to save a pen pal")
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
    notebook = PenPalNotebook(workspace)
    try:
        if action == "pal-add":
            name = str(getattr(args, "name", "") or "").strip() or value
            result = notebook.add_pal(
                name,
                interests=getattr(args, "interests", ""),
                contact_preference=getattr(args, "contact_preference", ""),
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["pal"]
                print(f"Added pen pal {row['id']}  {row['name']}")
                print(PRIVACY_NOTE)
            return 0
        if action == "pal-list":
            list_rows = notebook.list_pals(include_hidden=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "pals": list_rows})
            elif not list_rows:
                print("No pen pals with active consent are saved.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(f"{row['id']}  {row['name']}  interests={row.get('interests') or 'not set'}")
            return 0
        if action == "letter-add":
            pal_id = str(getattr(args, "pal_id", "") or "").strip() or value
            result = notebook.add_letter(
                pal_id,
                direction=getattr(args, "direction", "sent"),
                body=getattr(args, "body", ""),
                on=getattr(args, "on", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["letter"]
                print(
                    f"Saved {row['direction']} letter {row['id']}  on {row['on']}  characters={len(row['body'])}"
                )
                print("Nothing was sent or mailed.")
            return 0
        if action == "letter-list":
            pal_id = str(getattr(args, "pal_id", "") or "").strip() or value
            list_rows = notebook.list_letters(
                pal_id, include_hidden=bool(getattr(args, "include_all", False))
            )
            if as_json:
                print_json({"ok": True, "letters": list_rows})
            elif not list_rows:
                print("No letters are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (consent revoked)")
                    else:
                        print(
                            f"{row['id']}  {row['direction']}  on {row['on']}  pal={row['pal_id']}  "
                            f"characters={row['body_chars']}"
                        )
            return 0
        if action == "letter-show":
            ident = str(getattr(args, "letter_id", "") or "").strip() or value
            result = notebook.show_letter(ident)
            if as_json:
                print_json(result)
            elif result.get("content_hidden"):
                print(f"{result['letter'].get('id')}  hidden (consent revoked)")
            else:
                row = result["letter"]
                print(f"{row['id']}  {row['direction']}  on {row['on']}  pal={row['pal_id']}")
                print(row.get("body", ""))
            return 0
        if action == "export":
            letter_id = str(getattr(args, "letter_id", "") or "").strip()
            out_path = str(getattr(args, "out", "") or "").strip()
            if not out_path and value and not letter_id:
                out_path = value
            result = notebook.export(
                out_path,
                fmt=getattr(args, "format", "text"),
                letter_id=letter_id,
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "guide":
            data = notebook.guide()
            if as_json:
                print_json(data)
            else:
                print(notebook.format_guide(data))
            return 0
        if action == "revoke":
            result = notebook.revoke()
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "reconsent":
            result = notebook.reconsent(
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for the pen pal notebook.")
            return 0
        if action == "status":
            data = notebook.status()
            if as_json:
                print_json(data)
            else:
                print(notebook.format_status(data))
            return 0
        if action == "safety":
            block = notebook.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = notebook.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("OffGrid Pen Pal could not finish", "unknown action", as_json)
        return 2
    except PenPalError as exc:
        fail(
            "OffGrid Pen Pal could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, PenPalRefused),
        )
        return 1 if isinstance(exc, PenPalRefused) else 2
    except (OSError, ValueError) as exc:
        fail("OffGrid Pen Pal could not finish", str(exc), as_json)
        return 2


__all__ = [
    "LETTER_DIRECTIONS",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "PenPalError",
    "PenPalNotebook",
    "PenPalRefused",
    "add_arguments",
    "handle_cli",
]
