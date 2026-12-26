"""Emergency Card: printable/shareable household emergency information card.

This tool adds only the household information layer and print/export helpers.
It reuses the existing OffGrid emergency cards from :mod:`offgrid.field_mode`
directly: the first aid, water, fire and power guidance is read with
``field_mode.emergency_cards()``, ``get_emergency_card()`` and
``card_plain_text()``.  OffGrid does not keep a second copy of that guidance.

What you can save
-----------------
* Owner-entered household information: a name or label, household members,
  allergies, medicines, conditions, mobility needs, languages, doctor contact,
  meeting place and a short note.  Keep it short and plain.  Do not put
  passwords, banking details, government ID numbers or full insurance records
  on an emergency card.
* Contacts with explicit consent and the name of the person who gave it.
  Contacts can be revoked; a revoked contact is hidden, not deleted and comes
  back if consent is renewed.
* The owner profile can be hidden by revoking consent and shown again by
  renewing it.

Export writes a plain-text or HTML file only to a local path you choose.  It
never uploads, prints, sends or publishes anything by itself.  The HTML has
no scripts, forms, remote fonts or network calls.
"""

from __future__ import annotations

import argparse
import html
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import field_mode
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
from .path_safety import is_link_like

STATE_FILENAME = "emergencycard.json"
SCHEMA_VERSION = 1
MAX_CONTACTS = 20
MAX_NAME = 120
MAX_TEXT = 500
MAX_PHONE = 80
MAX_RELATIONSHIP = 80
ALLOWED_FORMATS = ("text", "html")

SOURCE_IDS: Tuple[str, ...] = (
    "ready-plan",
    "ready-water",
    "medlineplus-first-aid",
    "ready-power-outages",
)

LIMITS = (
    "An emergency card is a short local summary, not a medical record, legal "
    "document, advance directive or proof of identity. Keep it current and "
    "check it with the people named. Do not write passwords, banking details, "
    "government ID numbers or insurance records on it. Contacts need explicit "
    "consent and can be revoked; revoked contacts and a revoked owner profile "
    "are hidden, not deleted. Export writes only to the local path you choose; "
    "nothing is uploaded, sent or published. Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Household details, contacts and print files stay on this machine. Print "
    "or share the card only with people you choose. No account, cloud service, "
    "telemetry, messaging or upload is used."
)

SAFETY = safety_block(
    "emergency_card_privacy_and_printing",
    why=(
        "An emergency card can save time when someone cannot speak for "
        "themselves, but old, wrong or missing information can cause harm. "
        "Medicines and allergies change, contacts move and meeting places "
        "change. A paper card left in public can expose private information. "
        "A card never replaces calling local emergency services or a clinician."
    ),
    recognize=(
        "Medicines or doses that changed since the card was printed; a contact "
        "who did not agree to be listed or whose consent was revoked; no "
        "allergies, mobility needs or communication needs on the card; an old "
        "meeting place; a card with passwords, banking details or ID numbers; "
        "a card left on a windshield, mailbox or public board; a person who is "
        "confused, unresponsive, has chest pain, trouble breathing, severe "
        "bleeding, a new weakness or a severe allergic reaction."
    ),
    safe_procedure=(
        "Keep the card short and plain. List allergies, medicines, key "
        "conditions, mobility or communication needs and one or two trusted "
        "contacts with their consent. Update it after any change and print a "
        "new copy. Carry a copy in a wallet or bag and keep one where family "
        "or caregivers can find it. Give a copy only to people you trust. "
        "Follow the reused emergency cards for first aid, water, fire and "
        "power, and follow local emergency services."
    ),
    stop_and_get_help=(
        "Call local emergency services now for chest pain, trouble breathing, "
        "severe bleeding, a severe allergic reaction, a seizure, fainting, "
        "confusion, stroke signs or any medical emergency. Follow dispatcher "
        "instructions. If someone is in immediate danger from fire, smoke, "
        "gas fumes, a shock or flood water, move to safety and call for help."
    ),
    source_ids=SOURCE_IDS,
)


class EmergencyCardError(ValueError):
    """A plain-language emergency card input problem."""


class EmergencyCardRefused(EmergencyCardError):
    """An owner action was refused to keep consent or limits honest."""


def _card_ids(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = [part.strip() for part in value.split(",") if part.strip()]
    elif isinstance(value, (list, tuple)):
        parts = [str(part).strip() for part in value if str(part).strip()]
    else:
        raise EmergencyCardError("cards must be a comma-separated list of card ids")
    chosen: List[str] = []
    for part in parts:
        try:
            card = field_mode.get_emergency_card(part)
        except field_mode.FieldModeError as exc:
            raise EmergencyCardError(str(exc)) from None
        if card["id"] not in chosen:
            chosen.append(card["id"])
    return chosen


class HouseholdEmergencyCard:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "profile": None,
            "contacts": [],
        }

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return self._default()
        profile = state.get("profile") if isinstance(state.get("profile"), Mapping) else None
        contacts = state.get("contacts") if isinstance(state.get("contacts"), list) else []
        return {
            "version": SCHEMA_VERSION,
            "profile": dict(profile) if profile is not None else None,
            "contacts": [dict(row) for row in contacts if isinstance(row, dict)],
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=EmergencyCardError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "emergency-card", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def cards(self) -> List[Dict[str, Any]]:
        """Return the existing curated emergency cards without copying text."""
        out: List[Dict[str, Any]] = []
        for card in field_mode.emergency_cards():
            out.append(
                {
                    "id": card["id"],
                    "title": card["title"],
                    "intro": card["intro"],
                    "call_first": card["call_first"],
                    "reviewed_at": card.get("reviewed_at", ""),
                    "reviewed_by": "field_mode",
                    "not_duplicated": True,
                }
            )
        return out

    def card_text(self, card_id: Any) -> str:
        try:
            return field_mode.card_plain_text(card_id)
        except field_mode.FieldModeError as exc:
            raise EmergencyCardError(str(exc)) from None

    def set_profile(
        self,
        *,
        name: Any = "",
        household: Any = "",
        medications: Any = "",
        allergies: Any = "",
        conditions: Any = "",
        mobility: Any = "",
        languages: Any = "",
        doctor: Any = "",
        doctor_phone: Any = "",
        meeting_place: Any = "",
        notes: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        if consent is not True:
            raise EmergencyCardRefused(
                "Saving household emergency information needs explicit consent. "
                "Add --consent and --consent-by."
            )
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise EmergencyCardError("consent-by is required: name the person who gave consent")
        fields = {
            "name": clean(name, MAX_NAME),
            "household": clean(household, MAX_TEXT),
            "medications": clean(medications, MAX_TEXT),
            "allergies": clean(allergies, MAX_TEXT),
            "conditions": clean(conditions, MAX_TEXT),
            "mobility": clean(mobility, MAX_TEXT),
            "languages": clean(languages, MAX_TEXT),
            "doctor": clean(doctor, MAX_NAME),
            "doctor_phone": clean(doctor_phone, MAX_PHONE),
            "meeting_place": clean(meeting_place, MAX_TEXT),
            "notes": clean(notes, MAX_TEXT),
        }
        if not any(fields.values()):
            raise EmergencyCardError("add at least one household detail to save")
        state = self._load()
        previous = state.get("profile") if isinstance(state.get("profile"), Mapping) else {}
        row = {
            "id": new_id("profile", [previous.get("id")] if previous.get("id") else []),
            **fields,
            "consent": True,
            "consent_by": by,
            "consent_at": self._now(),
            "revoked_at": "",
            "updated_at": self._now(),
        }
        state["profile"] = row
        self._save(state)
        self._log("decision", "Emergency card household info saved", fields["name"] or "household card")
        return {
            "ok": True,
            "profile": dict(row),
            "message": "Household emergency info saved locally. Export a card only when you choose.",
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def revoke_profile(self) -> Dict[str, Any]:
        state = self._load()
        profile = state.get("profile")
        if not isinstance(profile, dict):
            raise EmergencyCardError("no household emergency info is saved")
        if not profile.get("consent"):
            raise EmergencyCardRefused("household info is already hidden by revoked consent")
        profile["consent"] = False
        profile["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Emergency card household consent revoked")
        return {
            "ok": True,
            "profile": {"consent": False, "revoked_at": profile["revoked_at"], "content_hidden": True},
            "message": "Household info hidden and not deleted. Reused emergency cards stay available.",
            "limits": LIMITS,
        }

    def reconsent_profile(self, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        if consent is not True:
            raise EmergencyCardRefused("Showing household info again needs --consent and --consent-by.")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise EmergencyCardError("consent-by is required")
        state = self._load()
        profile = state.get("profile")
        if not isinstance(profile, dict):
            raise EmergencyCardError("no household emergency info is saved")
        profile["consent"] = True
        profile["consent_by"] = by
        profile["consent_at"] = self._now()
        profile["revoked_at"] = ""
        self._save(state)
        self._log("decision", "Emergency card household consent renewed")
        return {"ok": True, "profile": dict(profile)}

    def _find_contact(self, state: Mapping[str, Any], contact_id: Any) -> Dict[str, Any]:
        ident = clean(contact_id, 60)
        for row in state["contacts"]:
            if row.get("id") == ident:
                return row
        raise EmergencyCardError("contact not found: " + (ident or "(missing)"))

    @staticmethod
    def _contact_view(row: Mapping[str, Any]) -> Dict[str, Any]:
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

    def add_contact(
        self,
        name: Any,
        *,
        phone: Any,
        relationship: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        if consent is not True:
            raise EmergencyCardRefused(
                "Listing an emergency contact needs that person's explicit consent. "
                "Add --consent and --consent-by."
            )
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise EmergencyCardError("contact name or label cannot be empty")
        clean_phone = clean(phone, MAX_PHONE)
        if not clean_phone:
            raise EmergencyCardError("contact phone is required")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise EmergencyCardError("consent-by is required: name the person who gave consent")
        state = self._load()
        if len(state["contacts"]) >= MAX_CONTACTS:
            raise EmergencyCardRefused("contact list is full; no contacts were deleted")
        row = {
            "id": new_id("contact", [item.get("id") for item in state["contacts"]]),
            "name": clean_name,
            "phone": clean_phone,
            "relationship": clean(relationship, MAX_RELATIONSHIP),
            "consent": True,
            "consent_by": by,
            "consent_at": self._now(),
            "revoked_at": "",
            "created_at": self._now(),
        }
        state["contacts"].append(row)
        self._save(state)
        self._log("decision", "Emergency contact consent recorded", clean_name, contact_id=row["id"])
        return {"ok": True, "contact": dict(row), "limits": LIMITS, "privacy_note": PRIVACY_NOTE}

    def list_contacts(self, *, include_revoked: bool = False) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for row in self._load()["contacts"]:
            if row.get("consent") or include_revoked:
                out.append(self._contact_view(row))
        return out

    def revoke_contact(self, contact_id: Any) -> Dict[str, Any]:
        state = self._load()
        row = self._find_contact(state, contact_id)
        if not row.get("consent"):
            raise EmergencyCardRefused("that contact consent is already revoked")
        row["consent"] = False
        row["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Emergency contact consent revoked", "", contact_id=row["id"])
        return {
            "ok": True,
            "contact": self._contact_view(row),
            "message": "Consent revoked. That contact is hidden and not deleted.",
        }

    def reconsent_contact(self, contact_id: Any, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        if consent is not True:
            raise EmergencyCardRefused("Renewing contact consent needs --consent and --consent-by.")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise EmergencyCardError("consent-by is required")
        state = self._load()
        row = self._find_contact(state, contact_id)
        row["consent"] = True
        row["consent_by"] = by
        row["consent_at"] = self._now()
        row["revoked_at"] = ""
        self._save(state)
        self._log("decision", "Emergency contact consent renewed", "", contact_id=row["id"])
        return {"ok": True, "contact": dict(row)}

    def _selected_cards(self, cards: Any = None) -> List[Dict[str, Any]]:
        wanted = _card_ids(cards)
        rows = field_mode.emergency_cards()
        if wanted:
            by_id = {row["id"]: row for row in rows}
            return [by_id[ident] for ident in wanted if ident in by_id]
        return rows

    def card_texts(self, cards: Any = None) -> List[Dict[str, str]]:
        selected = self._selected_cards(cards)
        out: List[Dict[str, str]] = []
        for card in selected:
            out.append(
                {
                    "id": card["id"],
                    "title": card["title"],
                    "text": field_mode.card_plain_text(card["id"]),
                }
            )
        return out

    def show(self, *, cards: Any = None) -> Dict[str, Any]:
        state = self._load()
        profile = state.get("profile") if isinstance(state.get("profile"), Mapping) else None
        if isinstance(profile, Mapping) and profile.get("consent"):
            profile_view: Optional[Dict[str, Any]] = dict(profile)
            profile_view["content_hidden"] = False
        elif isinstance(profile, Mapping):
            profile_view = {
                "consent": False,
                "revoked_at": profile.get("revoked_at", ""),
                "content_hidden": True,
            }
        else:
            profile_view = None
        active_contacts = self.list_contacts()
        selected = self.card_texts(cards)
        return {
            "ok": True,
            "profile": profile_view,
            "profile_visible": bool(profile_view and profile_view.get("consent")),
            "contacts": active_contacts,
            "revoked_contact_count": len(state["contacts"]) - len(active_contacts),
            "cards": selected,
            "cards_from": "offgrid.field_mode",
            "card_count": len(selected),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def _profile_lines(self, profile: Optional[Mapping[str, Any]]) -> List[str]:
        if not isinstance(profile, Mapping) or not profile.get("consent"):
            return ["Household info: hidden by revoked consent (or not saved)."]
        labels = (
            ("name", "Name or label"),
            ("household", "Household"),
            ("allergies", "Allergies"),
            ("medications", "Medicines"),
            ("conditions", "Key conditions"),
            ("mobility", "Mobility or communication needs"),
            ("languages", "Languages"),
            ("doctor", "Doctor or clinician"),
            ("doctor_phone", "Doctor phone"),
            ("meeting_place", "Meeting place"),
            ("notes", "Notes"),
        )
        lines = ["HOUSEHOLD EMERGENCY INFORMATION", "=" * 30, ""]
        found = False
        for key, label in labels:
            value = profile.get(key)
            if value:
                lines.append(f"{label}: {value}")
                found = True
        if not found:
            lines.append("No household details are saved.")
        return lines

    def _contact_lines(self, contacts: Sequence[Mapping[str, Any]]) -> List[str]:
        lines = ["", "EMERGENCY CONTACTS (with consent)", "=" * 30, ""]
        if not contacts:
            lines.append("No consented contacts are saved.")
            return lines
        for row in contacts:
            extra = f" ({row.get('relationship')})" if row.get("relationship") else ""
            lines.append(f"- {row.get('name')}{extra}: {row.get('phone')}")
        return lines

    def render_text(self, *, cards: Any = None) -> str:
        data = self.show(cards=cards)
        lines = [
            "EMERGENCY CARD",
            "==============",
            "",
            "In an emergency, call local emergency services. Follow dispatcher instructions.",
            "This card is a local summary, not a medical record or proof of identity.",
            "",
        ]
        lines.extend(self._profile_lines(data.get("profile")))
        lines.extend(self._contact_lines(data.get("contacts") or []))
        for card in data.get("cards") or []:
            lines.extend(["", "-" * 70, "", card["text"].rstrip()])
        lines.extend(["", "=" * 70, "", LIMITS, ""])
        return "\n".join(lines)

    def render_html(self, *, cards: Any = None) -> str:
        data = self.show(cards=cards)
        esc = html.escape
        parts: List[str] = [
            "<!doctype html>",
            '<html lang="en">',
            "<head>",
            '<meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            "<title>Emergency Card</title>",
            "<style>",
            "body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;line-height:1.45;margin:1.25rem;max-width:52rem;color:#111;background:#fff}",
            "h1{font-size:1.6rem;margin:0 0 .25rem}h2{font-size:1.2rem;margin:1.4rem 0 .4rem;border-bottom:1px solid #999;padding-bottom:.2rem}",
            "h3{font-size:1.05rem;margin:1rem 0 .3rem}.note{color:#333}.card{border:1px solid #777;border-radius:6px;padding:.8rem 1rem;margin:.8rem 0;break-inside:avoid}",
            "pre{white-space:pre-wrap;font-family:inherit;margin:.3rem 0}.small{font-size:.9rem}@media print{body{margin:.5in}a{color:inherit;text-decoration:none}}",
            "</style>",
            "</head>",
            "<body>",
            "<h1>Emergency Card</h1>",
            '<p class="note"><strong>In an emergency, call local emergency services.</strong> Follow dispatcher instructions. '
            "This card is a local summary, not a medical record or proof of identity.</p>",
            "<h2>Household information</h2>",
        ]
        profile = data.get("profile")
        if isinstance(profile, Mapping) and profile.get("consent"):
            labels = (
                ("name", "Name or label"),
                ("household", "Household"),
                ("allergies", "Allergies"),
                ("medications", "Medicines"),
                ("conditions", "Key conditions"),
                ("mobility", "Mobility or communication needs"),
                ("languages", "Languages"),
                ("doctor", "Doctor or clinician"),
                ("doctor_phone", "Doctor phone"),
                ("meeting_place", "Meeting place"),
                ("notes", "Notes"),
            )
            rows = [(label, profile.get(key)) for key, label in labels if profile.get(key)]
            if rows:
                parts.append("<ul>")
                for label, value in rows:
                    parts.append(f"<li><strong>{esc(str(label))}:</strong> {esc(str(value))}</li>")
                parts.append("</ul>")
            else:
                parts.append("<p>No household details are saved.</p>")
        else:
            parts.append("<p>Household info is hidden by revoked consent (or not saved).</p>")
        parts.append("<h2>Emergency contacts (with consent)</h2>")
        contacts = data.get("contacts") or []
        if contacts:
            parts.append("<ul>")
            for row in contacts:
                extra = f" ({row.get('relationship')})" if row.get("relationship") else ""
                parts.append(
                    f"<li><strong>{esc(str(row.get('name') or ''))}</strong>{esc(extra)}: "
                    f"{esc(str(row.get('phone') or ''))}</li>"
                )
            parts.append("</ul>")
        else:
            parts.append("<p>No consented contacts are saved.</p>")
        parts.append('<h2>Reused OffGrid emergency guidance</h2>')
        for card in data.get("cards") or []:
            parts.append('<div class="card">')
            parts.append(f"<h3>{esc(str(card.get('title') or ''))}</h3>")
            parts.append(f'<pre>{esc(str(card.get("text") or "").rstrip())}</pre>')
            parts.append("</div>")
        parts.extend(
            [
                f'<p class="note small">{esc(LIMITS)}</p>',
                f'<p class="note small">{esc(PRIVACY_NOTE)}</p>',
                "</body>",
                "</html>",
                "",
            ]
        )
        return "\n".join(parts)

    def export(self, out_path: Any, *, fmt: Any = "text", cards: Any = None) -> Dict[str, Any]:
        raw = str(out_path or "").strip()
        if not raw:
            raise EmergencyCardError("give a local output file with --out PATH")
        label = clean(fmt, 10).lower() or "text"
        if label not in ALLOWED_FORMATS:
            raise EmergencyCardError("format must be text or html")
        target = Path(raw).expanduser()
        if is_link_like(target):
            raise EmergencyCardError("the output file must not be a symbolic link")
        if not target.parent.is_dir():
            raise EmergencyCardError(f"the output parent folder was not found: {target.parent}")
        if target.exists():
            raise EmergencyCardRefused(
                "that output file already exists. Choose a new path; nothing was overwritten or deleted."
            )
        body = self.render_text(cards=cards) if label == "text" else self.render_html(cards=cards)
        data = body.encode("utf-8")
        try:
            with target.open("xb") as handle:
                handle.write(data)
        except FileExistsError:
            raise EmergencyCardRefused(
                "that output file already exists. Choose a new path; nothing was overwritten or deleted."
            ) from None
        self._log("action", "Emergency card exported locally", str(target), format=label, bytes=len(data))
        return {
            "ok": True,
            "path": str(target),
            "format": label,
            "bytes": len(data),
            "uploaded": False,
            "message": f"Exported {label} emergency card to {target}. Nothing was uploaded or sent.",
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }

    def status(self) -> Dict[str, Any]:
        state = self._load()
        profile = state.get("profile") if isinstance(state.get("profile"), Mapping) else None
        active_contacts = [row for row in state["contacts"] if row.get("consent")]
        return {
            "ok": True,
            "profile_saved": profile is not None,
            "profile_visible": bool(profile and profile.get("consent")),
            "contact_count": len(active_contacts),
            "revoked_contact_count": len(state["contacts"]) - len(active_contacts),
            "card_count": len(field_mode.emergency_cards()),
            "cards_from": "offgrid.field_mode",
            "not_duplicated": True,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Emergency Card (reuses existing OffGrid emergency cards)",
            f"Household info: {'visible' if data.get('profile_visible') else ('hidden by revoked consent' if data.get('profile_saved') else 'not saved')}  "
            f"Contacts: {data.get('contact_count', 0)}  Revoked contacts: {data.get('revoked_contact_count', 0)}  "
            f"Reused cards: {data.get('card_count', 0)}",
            "Show with: offgrid emergency-card show",
            "Export with: offgrid emergency-card export --format text --out card.txt",
            str(data.get("limits", LIMITS)),
        ]
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "profile-set",
            "profile-revoke",
            "profile-reconsent",
            "contact-add",
            "contact-list",
            "contact-revoke",
            "contact-reconsent",
            "show",
            "export",
            "cards",
            "card",
            "status",
            "safety",
            "sources",
        ],
        help="profile-set, profile-revoke, profile-reconsent, contact-add, contact-list, contact-revoke, contact-reconsent, show, export, cards, card, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="contact name/id or card id")
    parser.add_argument("--contact", default="", help="contact id")
    parser.add_argument("--name", default="", help="profile-set: name or label; contact-add: contact name")
    parser.add_argument("--household", default="", help="profile-set: household members")
    parser.add_argument("--medications", default="", help="profile-set: medicines")
    parser.add_argument("--allergies", default="", help="profile-set: allergies")
    parser.add_argument("--conditions", default="", help="profile-set: key conditions")
    parser.add_argument("--mobility", default="", help="profile-set: mobility or communication needs")
    parser.add_argument("--languages", default="", help="profile-set: languages")
    parser.add_argument("--doctor", default="", help="profile-set: doctor or clinician")
    parser.add_argument("--doctor-phone", dest="doctor_phone", default="", help="profile-set: doctor phone")
    parser.add_argument("--meeting-place", dest="meeting_place", default="", help="profile-set: meeting place")
    parser.add_argument("--notes", default="", help="profile-set: short notes")
    parser.add_argument("--relationship", default="", help="contact-add: relationship or role")
    parser.add_argument("--phone", default="", help="contact-add: phone number")
    parser.add_argument("--consent", action="store_true", help="explicit consent to save or list this information")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--card", default="", help="card: one existing emergency card id")
    parser.add_argument("--cards", default="", help="show/export: optional comma-separated subset of existing card ids")
    parser.add_argument("--format", default="text", help="export: text or html")
    parser.add_argument("--out", default="", help="export: local output file (must not exist)")
    parser.add_argument("--all", dest="include_all", action="store_true", help="contact-list: include revoked contacts")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_card(data: Mapping[str, Any]) -> None:
    profile = data.get("profile")
    if isinstance(profile, Mapping) and profile.get("consent"):
        for key, label in (
            ("name", "Name or label"),
            ("household", "Household"),
            ("allergies", "Allergies"),
            ("medications", "Medicines"),
            ("conditions", "Key conditions"),
            ("mobility", "Mobility or communication needs"),
            ("languages", "Languages"),
            ("doctor", "Doctor or clinician"),
            ("doctor_phone", "Doctor phone"),
            ("meeting_place", "Meeting place"),
            ("notes", "Notes"),
        ):
            if profile.get(key):
                print(f"{label}: {profile[key]}")
    else:
        print("Household info: hidden by revoked consent (or not saved).")
    print("Emergency contacts (with consent):")
    contacts = data.get("contacts") or []
    if not contacts:
        print("- none")
    for row in contacts:
        extra = f" ({row.get('relationship')})" if row.get("relationship") else ""
        print(f"- {row.get('name')}{extra}: {row.get('phone')}")
    for card in data.get("cards") or []:
        print("")
        print(card["text"].rstrip())


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    card = HouseholdEmergencyCard(workspace)
    try:
        if action == "profile-set":
            result = card.set_profile(
                name=getattr(args, "name", ""),
                household=getattr(args, "household", ""),
                medications=getattr(args, "medications", ""),
                allergies=getattr(args, "allergies", ""),
                conditions=getattr(args, "conditions", ""),
                mobility=getattr(args, "mobility", ""),
                languages=getattr(args, "languages", ""),
                doctor=getattr(args, "doctor", ""),
                doctor_phone=getattr(args, "doctor_phone", ""),
                meeting_place=getattr(args, "meeting_place", ""),
                notes=getattr(args, "notes", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "profile-revoke":
            result = card.revoke_profile()
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "profile-reconsent":
            result = card.reconsent_profile(
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Household emergency info is visible again.")
            return 0
        if action == "contact-add":
            result = card.add_contact(
                str(getattr(args, "name", "") or "").strip() or value,
                phone=getattr(args, "phone", ""),
                relationship=getattr(args, "relationship", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["contact"]
                print(f"Added contact {row['id']}  {row['name']}  {row['phone']}")
            return 0
        if action == "contact-list":
            rows = card.list_contacts(include_revoked=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "contacts": rows})
            elif not rows:
                print("No emergency contacts are saved.")
            else:
                for row in rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  [revoked; content hidden]")
                    else:
                        print(f"{row['id']}  {row['name']}  {row['phone']}  {row.get('relationship', '')}".rstrip())
            return 0
        if action == "contact-revoke":
            ident = str(getattr(args, "contact", "") or "").strip() or value
            result = card.revoke_contact(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "contact-reconsent":
            ident = str(getattr(args, "contact", "") or "").strip() or value
            result = card.reconsent_contact(
                ident,
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Contact consent renewed for " + str(result["contact"]["name"]))
            return 0
        if action == "show":
            data = card.show(cards=getattr(args, "cards", ""))
            if as_json:
                print_json(data)
            else:
                print(card.render_text(cards=getattr(args, "cards", "")).rstrip())
            return 0
        if action == "export":
            result = card.export(
                str(getattr(args, "out", "") or "").strip() or value,
                fmt=getattr(args, "format", "text"),
                cards=getattr(args, "cards", ""),
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "cards":
            rows = card.cards()
            if as_json:
                print_json({"ok": True, "cards": rows, "source": "offgrid.field_mode"})
            else:
                for row in rows:
                    print(f"- {row['id']}  {row['title']}  (reused from field_mode; not duplicated)")
            return 0
        if action == "card":
            ident = str(getattr(args, "card", "") or "").strip() or value
            text = card.card_text(ident)
            if as_json:
                print_json({"ok": True, "card": ident, "text": text, "source": "offgrid.field_mode"})
            else:
                print(text.rstrip())
            return 0
        if action == "status":
            data = card.status()
            if as_json:
                print_json(data)
            else:
                print(card.format_status(data))
            return 0
        if action == "safety":
            block = card.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = card.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Emergency Card could not finish", "unknown action", as_json)
        return 2
    except field_mode.FieldModeError as exc:
        fail("Emergency Card could not finish", str(exc), as_json)
        return 2
    except EmergencyCardError as exc:
        fail("Emergency Card could not finish", str(exc), as_json, refused=isinstance(exc, EmergencyCardRefused))
        return 1 if isinstance(exc, EmergencyCardRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Emergency Card could not finish", str(exc), as_json)
        return 2


__all__ = [
    "ALLOWED_FORMATS",
    "EmergencyCardError",
    "EmergencyCardRefused",
    "HouseholdEmergencyCard",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "add_arguments",
    "handle_cli",
]
