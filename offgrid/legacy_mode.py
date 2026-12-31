"""Legacy Mode: owner-configured death and incapacity instructions.

This is a private local handover plan, not a will, advance directive, or
medical order. It is off until the owner configures and activates it, can be
revoked at any time, and never deletes saved stories. Secrets and passphrases
are never stored in the plan; only a note about where they are kept.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import safety_cards
from .private import ensure_private_dir, harden_file
from .round6_common import (
    Round6Error,
    clean_long_text,
    clean_text,
    load_state,
    now_iso,
    parse_date,
    save_state,
    today,
)

STATE_FILE = "legacy_mode.json"
SCHEMA = "offgrid.legacy-mode/1"
INCLUDE_CHOICES = ("notes", "progress", "settings_non_secret", "stories")
EXCLUDED_ALWAYS = ["API keys and passwords", "Pairing tokens and device secrets", "Camera images and private media unless you add them separately"]


class LegacyError(Round6Error):
    """Legacy Mode action was refused, with a plain reason."""


def _empty_state() -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "active": False,
        "owner_name": "",
        "helper_contact": "",
        "incapacity_instructions": "",
        "data_recipient": "",
        "backup_location": "",
        "phrase_location": "",
        "include": list(INCLUDE_CHOICES),
        "system_transfer_notes": "",
        "transfer_items": [],
        "stories": [],
        "configured_at": "",
        "activated_at": "",
        "revoked_at": "",
        "updated_at": now_iso(),
    }


def _load(workspace: Any) -> Dict[str, Any]:
    data = load_state(workspace, STATE_FILE, _empty_state)
    return {
        **data,
        "schema": SCHEMA,
        "active": data.get("active") is True,
        "include": [item for item in data.get("include", INCLUDE_CHOICES) if item in INCLUDE_CHOICES] or list(INCLUDE_CHOICES),
        "transfer_items": data.get("transfer_items") if isinstance(data.get("transfer_items"), list) else [],
        "stories": data.get("stories") if isinstance(data.get("stories"), list) else [],
    }


def _save(workspace: Any, data: Mapping[str, Any]) -> None:
    save_state(workspace, STATE_FILE, {**data, "schema": SCHEMA, "updated_at": now_iso()})


def _require_owner(owner_confirmed: bool, action: str = "change Legacy Mode") -> None:
    if not owner_confirmed:
        raise LegacyError(f"Explicit owner confirmation is required to {action}. Pass --i-am-the-owner.")


def configure(
    workspace: Any,
    *,
    owner_name: Any = "",
    helper_contact: Any = "",
    incapacity_instructions: Any = "",
    data_recipient: Any = "",
    backup_location: Any = "",
    phrase_location: Any = "",
    include: Any = "",
    system_transfer_notes: Any = "",
    owner_confirmed: bool = False,
) -> Dict[str, Any]:
    _require_owner(owner_confirmed, "configure Legacy Mode")
    data = _load(workspace)
    updates = {
        "owner_name": clean_text(owner_name, 80, "owner name"),
        "helper_contact": clean_text(helper_contact, 160, "trusted contact"),
        "incapacity_instructions": clean_long_text(incapacity_instructions, 2000, "incapacity instructions"),
        "data_recipient": clean_text(data_recipient, 120, "data recipient"),
        "backup_location": clean_text(backup_location, 240, "backup location"),
        "phrase_location": clean_text(phrase_location, 240, "phrase location"),
        "system_transfer_notes": clean_long_text(system_transfer_notes, 2000, "system transfer notes"),
    }
    changed = False
    for key, value in updates.items():
        if value:
            data[key] = value
            changed = True
    if str(include or "").strip():
        choices = [part.strip() for part in str(include).split(",") if part.strip()]
        unknown = [item for item in choices if item not in INCLUDE_CHOICES]
        if unknown:
            raise LegacyError("include must use: " + ", ".join(INCLUDE_CHOICES))
        data["include"] = choices
        changed = True
    if not changed and not data.get("configured_at"):
        raise LegacyError("Give at least one instruction or contact to configure Legacy Mode.")
    data["active"] = True
    data["configured_at"] = data.get("configured_at") or now_iso()
    data["activated_at"] = data.get("activated_at") or now_iso()
    data["revoked_at"] = ""
    _save(workspace, data)
    return {
        "ok": True,
        "active": True,
        "message": "Legacy Mode saved locally and active. It stays private to this workspace. Revoke it at any time; saved stories are not deleted.",
        "safety": safety_cards.get_card("legacy"),
    }


def revoke(workspace: Any) -> Dict[str, Any]:
    data = _load(workspace)
    data["active"] = False
    data["revoked_at"] = now_iso()
    _save(workspace, data)
    return {
        "ok": True,
        "active": False,
        "message": "Legacy Mode is revoked. Handover view and export are blocked until the owner activates it again. Nothing was deleted.",
    }


def activate(workspace: Any, *, owner_confirmed: bool = False) -> Dict[str, Any]:
    _require_owner(owner_confirmed, "activate Legacy Mode")
    data = _load(workspace)
    if not data.get("configured_at"):
        raise LegacyError("Configure Legacy Mode first with at least one instruction.")
    data["active"] = True
    data["activated_at"] = now_iso()
    data["revoked_at"] = ""
    _save(workspace, data)
    return {"ok": True, "active": True, "message": "Legacy Mode is active again."}


def add_story(
    workspace: Any,
    title: Any,
    body: Any,
    *,
    told_on: Any = None,
    owner_confirmed: bool = False,
) -> Dict[str, Any]:
    _require_owner(owner_confirmed, "add a story")
    data = _load(workspace)
    if not data.get("active"):
        raise LegacyError("Legacy Mode is not active. Configure or activate it first.")
    entry = {
        "id": f"story-{len(data['stories']) + 1}",
        "title": clean_text(title, 100, "story title", required=True),
        "body": clean_long_text(body, 5000, "story", required=True),
        "told_on": (parse_date(told_on, "told on") if told_on else today()).isoformat(),
        "saved_at": now_iso(),
    }
    data["stories"].append(entry)
    _save(workspace, data)
    return {"ok": True, "story": entry, "message": "Story saved locally. It is not published or shared."}


def add_transfer_item(
    workspace: Any,
    *,
    system: Any,
    handover_to: Any,
    notes: Any = "",
    owner_confirmed: bool = False,
) -> Dict[str, Any]:
    _require_owner(owner_confirmed, "add a system transfer item")
    data = _load(workspace)
    if not data.get("active"):
        raise LegacyError("Legacy Mode is not active. Configure or activate it first.")
    entry = {
        "id": f"transfer-{len(data['transfer_items']) + 1}",
        "system": clean_text(system, 80, "system", required=True),
        "handover_to": clean_text(handover_to, 80, "handover to", required=True),
        "notes": clean_text(notes, 300, "notes"),
        "added_at": now_iso(),
    }
    data["transfer_items"].append(entry)
    _save(workspace, data)
    return {"ok": True, "transfer_item": entry, "message": "System handover note saved locally."}


def _restore_steps() -> List[str]:
    return [
        "Find the backup file and the passphrase where the owner wrote they are kept.",
        "Check the backup with: offgrid data-safety drill BACKUP --passphrase-file PASSFILE",
        "Read the plain handover notes and only the sections the owner included.",
        "Use offgrid export or Command Center restore on a computer you trust.",
        "After the handover, follow a media sanitization guide for devices that leave your hands (see the safety card sources).",
    ]


def _missing(data: Mapping[str, Any]) -> List[str]:
    missing = []
    if not data.get("helper_contact"):
        missing.append("trusted contact")
    if not data.get("incapacity_instructions"):
        missing.append("incapacity instructions")
    if not data.get("data_recipient"):
        missing.append("data recipient")
    if not data.get("backup_location"):
        missing.append("backup location")
    if not data.get("phrase_location"):
        missing.append("where the passphrase is kept")
    if not data.get("stories"):
        missing.append("at least one story")
    return missing


def build_handover(workspace: Any, *, trusted: bool = False, owner_confirmed: bool = False) -> Dict[str, Any]:
    if not trusted and not owner_confirmed:
        raise LegacyError("Viewing the handover needs --for-trusted-person or --i-am-the-owner. This keeps the plan deliberate.")
    data = _load(workspace)
    if not data.get("active"):
        raise LegacyError("Legacy Mode is not active. The owner must configure or activate it before a handover can be viewed.")
    if not data.get("configured_at"):
        raise LegacyError("Legacy Mode has not been configured yet.")
    return {
        "schema": SCHEMA,
        "title": f"Legacy handover for {data.get('owner_name') or 'the owner'}",
        "privacy": "Private local handover notes. Do not publish. Passwords and passphrases are not included; only their storage location is noted.",
        "owner_name": data.get("owner_name", ""),
        "helper_contact": data.get("helper_contact", ""),
        "incapacity_instructions": data.get("incapacity_instructions", ""),
        "data_inheritance": {
            "recipient": data.get("data_recipient", ""),
            "backup_location": data.get("backup_location", ""),
            "phrase_location": data.get("phrase_location", ""),
            "include": list(data.get("include") or []),
            "excluded_always": list(EXCLUDED_ALWAYS),
            "restore_steps": _restore_steps(),
            "note": "No data is transferred or deleted automatically. A trusted person does the restore by hand.",
        },
        "system_transfer": {
            "notes": data.get("system_transfer_notes", ""),
            "items": [dict(item) for item in data.get("transfer_items") or []],
            "note": "Before handing a device to another person, copy what is needed and sanitize the rest.",
        },
        "stories": [dict(item) for item in data.get("stories") or []],
        "legal_caveat": "This is not a legal will, advance directive, or medical order. Have a qualified local professional check legal and medical wishes, and tell a trusted person where this plan is kept.",
        "safety": safety_cards.get_card("legacy"),
    }


def _handover_markdown(handover: Mapping[str, Any]) -> str:
    lines = [
        f"# {handover['title']}",
        "",
        f"> {handover['privacy']}",
        "",
        f"Trusted contact: {handover['helper_contact'] or 'not set'}",
        "",
        "## If I cannot make decisions",
        "",
        handover["incapacity_instructions"] or "Not set.",
        "",
        "## Data inheritance",
        "",
        f"- Data recipient: {handover['data_inheritance']['recipient'] or 'not set'}",
        f"- Backup location: {handover['data_inheritance']['backup_location'] or 'not set'}",
        f"- Where the passphrase is kept: {handover['data_inheritance']['phrase_location'] or 'not set'}",
        f"- Included: {', '.join(handover['data_inheritance']['include']) or 'not set'}",
        f"- Never included: {', '.join(handover['data_inheritance']['excluded_always'])}",
        "",
        "Steps:",
    ]
    for index, step in enumerate(handover["data_inheritance"]["restore_steps"], 1):
        lines.append(f"{index}. {step}")
    lines += ["", "## System transfer", "", handover["system_transfer"]["notes"] or "No extra notes."]
    for item in handover["system_transfer"]["items"]:
        lines.append(f"- {item['system']} -> {item['handover_to']}" + (f": {item['notes']}" if item.get("notes") else ""))
    lines += ["", "## Stories", ""]
    for story in handover["stories"]:
        lines.append(f"### {story['title']} ({story['told_on']})")
        lines.append("")
        lines.append(story["body"])
        lines.append("")
    lines += ["", "## Important limits", "", handover["legal_caveat"], "", handover["safety"]["stop_line"], ""]
    return "\n".join(lines)


def export_handover(
    workspace: Any,
    output_dir: Any,
    *,
    trusted: bool = False,
    owner_confirmed: bool = False,
) -> Dict[str, Any]:
    handover = build_handover(workspace, trusted=trusted, owner_confirmed=owner_confirmed)
    target = Path(output_dir).expanduser()
    if target.exists():
        raise LegacyError(f"Refusing to overwrite existing folder {target}. Choose a new folder.")
    try:
        target.mkdir(parents=True, exist_ok=False)
        ensure_private_dir(target)
        files = {
            "HANDOVER.md": _handover_markdown(handover),
            "handover.json": json.dumps(handover, indent=2, ensure_ascii=False) + "\n",
        }
        story_lines = [f"# Stories from {handover['owner_name'] or 'the owner'}", ""]
        for story in handover["stories"]:
            story_lines += [f"## {story['title']} ({story['told_on']})", "", story["body"], ""]
        files["stories.md"] = "\n".join(story_lines)
        files["README.txt"] = (
            "Private handover folder. Keep it with an encrypted backup and a trusted person.\n"
            "No passwords are included. This is not a legal will or medical order.\n"
        )
        for name, text in files.items():
            path = target / name
            path.write_text(text, encoding="utf-8")
            harden_file(path)
    except OSError as exc:
        raise LegacyError(f"Could not write the handover folder: {exc}") from None
    return {
        "ok": True,
        "export_dir": str(target),
        "files": ["HANDOVER.md", "handover.json", "stories.md", "README.txt"],
        "message": "Private handover folder written. It was not published or sent anywhere.",
        "safety": safety_cards.get_card("legacy"),
    }


def status(workspace: Any) -> Dict[str, Any]:
    data = _load(workspace)
    missing = _missing(data)
    if not data.get("configured_at"):
        headline = "Legacy Mode is not configured."
        next_step = "Run: offgrid legacy configure --i-am-the-owner --owner-name NAME --trusted-contact CONTACT ..."
    elif not data.get("active"):
        headline = "Legacy Mode is configured but revoked."
        next_step = "Run: offgrid legacy activate --i-am-the-owner when you want handover access again."
    elif missing:
        headline = "Legacy Mode is active, with a few details still open."
        next_step = "Add: " + ", ".join(missing) + "."
    else:
        headline = "Legacy Mode is active and the main handover details are set."
        next_step = "Tell a trusted person where the plan and backup are, and review it each season."
    return {
        "schema": SCHEMA,
        "active": data.get("active") is True,
        "configured": bool(data.get("configured_at")),
        "owner_name": data.get("owner_name", ""),
        "counts": {"transfer_items": len(data.get("transfer_items") or []), "stories": len(data.get("stories") or [])},
        "include": list(data.get("include") or []),
        "missing": missing,
        "configured_at": data.get("configured_at", ""),
        "revoked_at": data.get("revoked_at", ""),
        "headline": headline,
        "next_step": next_step,
        "note": "Private local plan. Passwords and passphrases are never stored in Legacy Mode. Saved stories are never deleted.",
        "safety": safety_cards.get_card("legacy"),
    }


def format_status(report: Mapping[str, Any]) -> List[str]:
    lines = [
        f"Legacy Mode: {report['headline']}",
        f"  Active: {'yes' if report['active'] else 'no'} | configured: {'yes' if report['configured'] else 'no'}",
        f"  Stories saved: {report['counts']['stories']} | system transfer notes: {report['counts']['transfer_items']}",
        f"  Data included: {', '.join(report['include'])}",
    ]
    if report["missing"]:
        lines.append(f"  Still open: {', '.join(report['missing'])}")
    lines.append(f"  Next step: {report['next_step']}")
    lines.append(f"  {report['note']}")
    lines.extend(safety_cards.format_card(report["safety"]))
    return lines


def format_handover(handover: Mapping[str, Any]) -> List[str]:
    lines = [
        handover["title"],
        f"  {handover['privacy']}",
        f"  Trusted contact: {handover['helper_contact'] or 'not set'}",
        f"  If I cannot make decisions: {handover['incapacity_instructions'] or 'not set'}",
        "  Data inheritance:",
        f"    Recipient: {handover['data_inheritance']['recipient'] or 'not set'}",
        f"    Backup location: {handover['data_inheritance']['backup_location'] or 'not set'}",
        f"    Passphrase location: {handover['data_inheritance']['phrase_location'] or 'not set'}",
        f"    Included: {', '.join(handover['data_inheritance']['include']) or 'not set'}",
        f"    Never included: {', '.join(handover['data_inheritance']['excluded_always'])}",
    ]
    for index, step in enumerate(handover["data_inheritance"]["restore_steps"], 1):
        lines.append(f"    {index}. {step}")
    lines.append("  System transfer:")
    lines.append(f"    {handover['system_transfer']['notes'] or 'No extra notes.'}")
    for item in handover["system_transfer"]["items"]:
        lines.append(f"    - {item['system']} -> {item['handover_to']}" + (f": {item['notes']}" if item.get("notes") else ""))
    if handover["stories"]:
        lines.append("  Stories:")
        for story in handover["stories"]:
            lines.append(f"    - {story['title']} ({story['told_on']}): {story['body']}")
    else:
        lines.append("  Stories: none saved yet.")
    lines.append(f"  {handover['legal_caveat']}")
    lines.extend(safety_cards.format_card(handover["safety"]))
    return lines
