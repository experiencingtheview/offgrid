"""Encrypted on-device medical vault with owner-controlled QR sharing.

This is a small local vault for medications, allergies, conditions, emergency
contacts and an advance directive or care wishes.  Everything medical is kept
inside one encrypted file, ``.offgrid/field/medical.vault``.  The file is
sealed with the same passphrase-based encryption used by Command Center
backups (PBKDF2 key derivation, ChaCha20 encryption and HMAC-SHA256
authentication).  The passphrase is never stored, never printed and never
accepted as a normal command-line argument.

Sharing is a separate, explicit owner action.  ``share_qr`` needs
``confirm=True`` from the owner, includes only the sections the owner selects,
and returns a readable summary plus a self-contained SVG QR code.  Nothing is
sent anywhere and nothing is shared until the owner asks for it and shows the
QR code to someone.

Honest limits:

* This is self-reported information from the owner, not a medical record and
  not medical advice.  Call local emergency services for an emergency.
* Encryption protects the vault file at rest.  It cannot protect a device that
  is already compromised, a screen that is left unlocked, or any plaintext the
  owner chooses to show, print or scan.
* If the passphrase is lost, the vault cannot be recovered.  There is no
  recovery key.
* The encryption uses OffGrid's existing stdlib-only code.  It has not had an
  independent security audit.
* A QR summary can be read by anyone who scans it.  Share only the sections
  needed and only with people you choose.
* OffGrid never contacts emergency services, doctors or responders, and this
  tool has not been tested with real responders.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from ._qrcodegen import QrCode
from .command_backup import BackupError, MAX_PASSPHRASE, MIN_PASSPHRASE
from .command_backup import decrypt_bytes, encrypt_bytes
from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file
from .private_state import safe_state_path, utc_stamp

STATE_DIRECTORY = ".offgrid/field"
VAULT_FILENAME = "medical.vault"
MAGIC = b"OFFGRID-MED-1\n"
SCHEMA_VERSION = 1
SECTIONS = ("medications", "allergies", "conditions", "contacts", "directive")
MAX_ENTRIES = 200
MAX_NAME = 120
MAX_SHORT = 200
MAX_NOTES = 600
MAX_DIRECTIVE = 4000
MAX_OWNER = 120
MAX_SHARE_NOTE = 300
MAX_QR_BYTES = 2200

DISCLAIMER = (
    "This is self-reported information shared by the owner, not a medical "
    "record and not medical advice. In an emergency, call local emergency "
    "services and follow dispatcher instructions."
)

SOURCE_IDS = ("ready-plan",)

LIMITS_NOTE = (
    "The vault is encrypted at rest only. It cannot protect a compromised "
    "device or an unlocked screen, the passphrase cannot be recovered, and "
    "the code has not had an independent security audit."
)


class MedicalError(ValueError):
    """A vault setting, passphrase source or action was not valid."""


class MedicalRefusal(MedicalError):
    """An action needs explicit owner consent, confirmation or a good passphrase."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    if len(text) > limit:
        raise MedicalError(f"the text is too long (maximum {limit} characters)")
    return text


def _need_text(value: Any, label: str, limit: int) -> str:
    text = _clean(value, limit)
    if not text:
        raise MedicalError(f"{label} is required")
    return text


def _check_passphrase(passphrase: Any) -> str:
    if not isinstance(passphrase, str) or not passphrase.strip():
        raise MedicalError("a passphrase is required")
    if len(passphrase) < MIN_PASSPHRASE:
        raise MedicalError(
            f"use a passphrase of at least {MIN_PASSPHRASE} characters"
        )
    if len(passphrase) > MAX_PASSPHRASE:
        raise MedicalError("the passphrase is too long")
    return passphrase


def vault_path(root: Any) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / VAULT_FILENAME


def sources() -> List[Dict[str, str]]:
    """Return the verified sources used by this tool."""
    return source_records(SOURCE_IDS)


def _log(root: Path, title: str, detail: str = "") -> None:
    try:
        log_record(root, "decision", "medical", title, detail)
    except (FieldLogError, OSError, ValueError):
        pass


def _write_bytes(root: Path, path: Path, payload: bytes) -> None:
    if not safe_state_path(root, path):
        raise MedicalError("the medical vault path is not safe to write")
    try:
        ensure_private_dir(path.parent)
        if is_link_like(path):
            raise MedicalError("the medical vault path must not be a symbolic link")
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            harden_file(temporary)
            os.replace(temporary, path)
            harden_file(path)
        except BaseException:
            try:
                if temporary.exists() and not is_link_like(temporary):
                    temporary.unlink()
            except OSError:
                pass
            raise
    except MedicalError:
        raise
    except OSError as exc:
        raise MedicalError(f"the medical vault could not be saved: {exc}") from None


def _read_raw(root: Any) -> Optional[bytes]:
    base = Path(root).expanduser()
    path = vault_path(base)
    if not safe_state_path(base, path):
        raise MedicalError("the medical vault path is not safe to read")
    if not path.is_file():
        return None
    if is_link_like(path):
        raise MedicalError("the medical vault path must not be a symbolic link")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise MedicalError(f"the medical vault could not be read: {exc}") from None
    if not raw.startswith(MAGIC):
        raise MedicalError("this file is not an OffGrid medical vault")
    return raw


def _empty_vault(clock: Optional[Callable[[], float]] = None, owner_name: str = "") -> Dict[str, Any]:
    stamp = utc_stamp(clock)
    return {
        "version": SCHEMA_VERSION,
        "created_at": stamp,
        "updated_at": stamp,
        "owner_name": owner_name,
        "medications": [],
        "allergies": [],
        "conditions": [],
        "contacts": [],
        "directive": "",
    }


def _normalise_vault(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        raise MedicalError("the medical vault has an unsupported format")
    vault = _empty_vault()
    for key in ("created_at", "updated_at", "owner_name", "directive"):
        if key in raw and isinstance(raw[key], str):
            vault[key] = raw[key]
    for section in ("medications", "allergies", "conditions", "contacts"):
        rows = raw.get(section)
        if isinstance(rows, list):
            vault[section] = [dict(row) for row in rows if isinstance(row, Mapping)][:MAX_ENTRIES]
    return vault


def _seal(root: Path, vault: Mapping[str, Any], passphrase: str) -> None:
    try:
        body = json.dumps(vault, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        sealed = encrypt_bytes(body, passphrase)
    except (BackupError, OSError, ValueError) as exc:
        raise MedicalError(f"the medical vault could not be encrypted: {exc}") from None
    _write_bytes(root, vault_path(root), MAGIC + sealed)


# ---------------------------------------------------------------------------
# vault operations
# ---------------------------------------------------------------------------
def create_vault(
    root: Any,
    passphrase: str,
    *,
    consent: bool = False,
    owner_name: str = "",
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Create an encrypted vault.  Needs explicit owner consent."""
    if consent is not True:
        raise MedicalRefusal(
            "Creating a medical vault needs explicit consent. Re-run with --consent "
            "after you agree to store this information encrypted on this device."
        )
    secret = _check_passphrase(passphrase)
    base = Path(root).expanduser()
    path = vault_path(base)
    if not safe_state_path(base, path):
        raise MedicalError("the medical vault path is not safe to write")
    if path.exists() or is_link_like(path):
        raise MedicalRefusal(
            "A medical vault already exists here. OffGrid will not overwrite it."
        )
    vault = _empty_vault(clock, _clean(owner_name, MAX_OWNER))
    _seal(base, vault, secret)
    _log(base, "Medical vault created", "Encrypted vault file was created after owner consent.")
    return {"created": True, "version": SCHEMA_VERSION, "limits": LIMITS_NOTE}


def unlock(root: Any, passphrase: str) -> Dict[str, Any]:
    """Decrypt and return the vault, or raise a plain error."""
    base = Path(root).expanduser()
    raw = _read_raw(base)
    if raw is None:
        raise MedicalError("no medical vault exists yet. Create one with: offgrid medical init --consent")
    secret = _check_passphrase(passphrase)
    try:
        body = decrypt_bytes(raw[len(MAGIC):], secret)
    except (BackupError, ValueError, OSError):
        raise MedicalRefusal(
            "The vault could not be unlocked. Check the passphrase; nothing was changed."
        ) from None
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeError, ValueError):
        raise MedicalError("the medical vault contents are damaged") from None
    return _normalise_vault(data)


def status(root: Any) -> Dict[str, Any]:
    """Report whether a vault exists without decrypting it or needing the passphrase."""
    base = Path(root).expanduser()
    path = vault_path(base)
    if not safe_state_path(base, path) or is_link_like(path):
        return {"exists": False, "locked": False, "safe_path": False, "updated_at": ""}
    exists = path.is_file()
    return {
        "exists": exists,
        "locked": bool(exists),
        "safe_path": True,
        "updated_at": "",
    }


def _add(root: Any, passphrase: str, section: str, entry: Dict[str, Any], clock: Optional[Callable[[], float]] = None) -> Dict[str, Any]:
    base = Path(root).expanduser()
    vault = unlock(base, passphrase)
    rows = vault[section]
    if len(rows) >= MAX_ENTRIES:
        raise MedicalError(f"the {section} list is full ({MAX_ENTRIES} entries)")
    entry = dict(entry)
    entry["id"] = _entry_id(rows)
    entry["added_at"] = utc_stamp(clock)
    rows.append(entry)
    vault["updated_at"] = utc_stamp(clock)
    _seal(base, vault, passphrase)
    _log(base, "Medical vault updated", f"Section updated: {section}.")
    return dict(entry)


def _entry_id(rows: Sequence[Mapping[str, Any]]) -> str:
    taken = {str(row.get("id") or "") for row in rows}
    index = len(rows) + 1
    while True:
        candidate = f"m{index:04d}"
        if candidate not in taken:
            return candidate
        index += 1


def add_entry(
    root: Any,
    passphrase: str,
    section: str,
    *,
    clock: Optional[Callable[[], float]] = None,
    **fields: Any,
) -> Dict[str, Any]:
    """Add one bounded entry to a vault section."""
    if section not in ("medications", "allergies", "conditions", "contacts"):
        raise MedicalError("section must be medications, allergies, conditions or contacts")
    if section == "medications":
        entry = {
            "name": _need_text(fields.get("name"), "medication name", MAX_NAME),
            "dose": _clean(fields.get("dose"), MAX_SHORT),
            "schedule": _clean(fields.get("schedule"), MAX_SHORT),
            "notes": _clean(fields.get("notes"), MAX_NOTES),
        }
    elif section == "allergies":
        substance = fields.get("substance") or fields.get("name")
        entry = {
            "substance": _need_text(substance, "allergy substance", MAX_NAME),
            "reaction": _clean(fields.get("reaction") or fields.get("detail"), MAX_SHORT),
            "notes": _clean(fields.get("notes"), MAX_NOTES),
        }
    elif section == "conditions":
        entry = {
            "name": _need_text(fields.get("name"), "condition name", MAX_NAME),
            "notes": _clean(fields.get("notes") or fields.get("detail"), MAX_NOTES),
        }
    else:
        entry = {
            "name": _need_text(fields.get("name"), "contact name", MAX_NAME),
            "relationship": _clean(fields.get("relationship"), MAX_SHORT),
            "phone": _clean(fields.get("phone"), MAX_SHORT),
            "notes": _clean(fields.get("notes"), MAX_NOTES),
        }
    return _add(root, passphrase, section, entry, clock=clock)


def add_medication(root: Any, passphrase: str, name: str, *, dose: str = "", schedule: str = "", notes: str = "", clock: Optional[Callable[[], float]] = None) -> Dict[str, Any]:
    return add_entry(root, passphrase, "medications", name=name, dose=dose, schedule=schedule, notes=notes, clock=clock)


def add_allergy(root: Any, passphrase: str, substance: str, *, reaction: str = "", notes: str = "", clock: Optional[Callable[[], float]] = None) -> Dict[str, Any]:
    return add_entry(root, passphrase, "allergies", substance=substance, reaction=reaction, notes=notes, clock=clock)


def add_condition(root: Any, passphrase: str, name: str, *, notes: str = "", clock: Optional[Callable[[], float]] = None) -> Dict[str, Any]:
    return add_entry(root, passphrase, "conditions", name=name, notes=notes, clock=clock)


def add_contact(root: Any, passphrase: str, name: str, *, relationship: str = "", phone: str = "", notes: str = "", clock: Optional[Callable[[], float]] = None) -> Dict[str, Any]:
    return add_entry(root, passphrase, "contacts", name=name, relationship=relationship, phone=phone, notes=notes, clock=clock)


def set_directive(root: Any, passphrase: str, text: str, *, clock: Optional[Callable[[], float]] = None) -> Dict[str, Any]:
    """Replace the owner's directive or care-wishes text."""
    base = Path(root).expanduser()
    vault = unlock(base, passphrase)
    cleaned = _clean(text, MAX_DIRECTIVE)
    if text is not None and len(" ".join(str(text).split())) > MAX_DIRECTIVE:
        raise MedicalError(f"the directive is too long (maximum {MAX_DIRECTIVE} characters)")
    vault["directive"] = cleaned
    vault["updated_at"] = utc_stamp(clock)
    _seal(base, vault, passphrase)
    _log(base, "Medical vault updated", "Directive text was updated by the owner.")
    return {"updated": True, "length": len(cleaned)}


# ---------------------------------------------------------------------------
# plain summary and owner-controlled sharing
# ---------------------------------------------------------------------------
def _section_lines(vault: Mapping[str, Any], section: str) -> List[str]:
    lines: List[str] = []
    if section == "directive":
        text = str(vault.get("directive") or "").strip()
        if text:
            lines.append(text)
        return lines
    rows = vault.get(section)
    if not isinstance(rows, list):
        return lines
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        if section == "medications":
            bits = [str(row.get("name") or "")]
            if row.get("dose"):
                bits.append(str(row["dose"]))
            if row.get("schedule"):
                bits.append(str(row["schedule"]))
            if row.get("notes"):
                bits.append(f"notes: {row['notes']}")
            lines.append("- " + ", ".join(part for part in bits if part))
        elif section == "allergies":
            bits = [str(row.get("substance") or "")]
            if row.get("reaction"):
                bits.append(f"reaction: {row['reaction']}")
            if row.get("notes"):
                bits.append(f"notes: {row['notes']}")
            lines.append("- " + ", ".join(part for part in bits if part))
        elif section == "conditions":
            bits = [str(row.get("name") or "")]
            if row.get("notes"):
                bits.append(f"notes: {row['notes']}")
            lines.append("- " + ", ".join(part for part in bits if part))
        elif section == "contacts":
            bits = [str(row.get("name") or "")]
            if row.get("relationship"):
                bits.append(str(row["relationship"]))
            if row.get("phone"):
                bits.append(str(row["phone"]))
            if row.get("notes"):
                bits.append(f"notes: {row['notes']}")
            lines.append("- " + ", ".join(part for part in bits if part))
    return lines


_HEADINGS = {
    "medications": "Medications",
    "allergies": "Allergies",
    "conditions": "Conditions",
    "contacts": "Emergency contacts",
    "directive": "Advance directive or care wishes",
}


def summary_text(vault: Mapping[str, Any]) -> str:
    """Plain private summary shown after the vault is unlocked."""
    lines: List[str] = ["MEDICAL VAULT SUMMARY (private, on this device)"]
    owner = str(vault.get("owner_name") or "").strip()
    lines.append(f"Owner: {owner or 'not set'}")
    for section in SECTIONS:
        lines.append("")
        lines.append(f"{_HEADINGS[section]}:")
        body = _section_lines(vault, section)
        if body:
            lines.extend(body)
        else:
            lines.append("- none recorded")
    lines.append("")
    lines.append(DISCLAIMER)
    lines.append(LIMITS_NOTE)
    return "\n".join(lines)


def _parse_sections(sections: Optional[Any]) -> List[str]:
    if sections is None or sections == "" or sections == []:
        return list(SECTIONS)
    if isinstance(sections, str):
        requested = [part.strip().lower() for part in sections.split(",") if part.strip()]
    elif isinstance(sections, Sequence):
        requested = [str(part).strip().lower() for part in sections if str(part).strip()]
    else:
        raise MedicalError("sections must be a comma-separated list")
    if not requested:
        return list(SECTIONS)
    unknown = [part for part in requested if part not in SECTIONS]
    if unknown:
        raise MedicalError(
            "unknown section(s): " + ", ".join(unknown) + ". Use medications, allergies, conditions, contacts or directive."
        )
    ordered: List[str] = []
    for part in SECTIONS:
        if part in requested and part not in ordered:
            ordered.append(part)
    return ordered


def build_share(
    vault: Mapping[str, Any],
    sections: Optional[Any] = None,
    *,
    owner_name: str = "",
    note: str = "",
    clock: Optional[Callable[[], float]] = None,
) -> str:
    """Build the exact compact text the owner chooses to show or scan."""
    chosen = _parse_sections(sections)
    owner = _clean(owner_name, MAX_OWNER) or str(vault.get("owner_name") or "").strip() or "not given"
    clean_note = _clean(note, MAX_SHARE_NOTE)
    lines: List[str] = [
        "MEDICAL SUMMARY SHARED BY OWNER",
        f"Owner: {owner}",
        f"Shared at: {utc_stamp(clock)}",
    ]
    if clean_note:
        lines.append(f"Owner note: {clean_note}")
    lines.append("")
    for section in chosen:
        lines.append(f"{_HEADINGS[section]}:")
        body = _section_lines(vault, section)
        if body:
            lines.extend(body)
        else:
            lines.append("- none recorded")
        lines.append("")
    lines.append(DISCLAIMER)
    return "\n".join(lines).strip()


def _qr_svg(value: str) -> str:
    try:
        code = QrCode.encode_text(value, QrCode.Ecc.MEDIUM)
    except Exception:  # noqa: BLE001 - keep the size problem plain to the owner
        raise MedicalError(
            "The selected summary is too long for one QR code. Select fewer sections or shorten the note."
        ) from None
    size = code.get_size()
    border = 4
    dimension = size + border * 2
    paths: List[str] = []
    for y in range(size):
        run = 0
        for x in range(size + 1):
            dark = x < size and code.get_module(x, y)
            if dark:
                run += 1
            elif run:
                paths.append(f"M{x - run + border} {y + border}h{run}v1h-{run}z")
                run = 0
    joined = "".join(paths)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {dimension} {dimension}" width="256" height="256" '
        'shape-rendering="crispEdges" role="img" aria-label="Medical summary QR code">'
        f'<rect width="{dimension}" height="{dimension}" fill="#ffffff"/>'
        f'<path d="{joined}" fill="#101114"/>'
        "</svg>"
    )


def share_qr(
    root: Any,
    passphrase: str,
    sections: Optional[Any] = None,
    *,
    owner_name: str = "",
    note: str = "",
    confirm: bool = False,
    svg_out: Optional[Any] = None,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Share a chosen summary as QR text only after an explicit owner action."""
    if confirm is not True:
        raise MedicalRefusal(
            "Sharing a medical summary needs explicit owner action. The owner must "
            "re-run with --confirm. Nothing was shared."
        )
    base = Path(root).expanduser()
    vault = unlock(base, passphrase)
    chosen = _parse_sections(sections)
    payload = build_share(vault, chosen, owner_name=owner_name, note=note, clock=clock)
    if len(payload.encode("utf-8")) > MAX_QR_BYTES:
        raise MedicalError(
            "The selected summary is too long for one QR code. Select fewer sections or shorten the note."
        )
    svg = _qr_svg(payload)
    if svg_out:
        target = Path(svg_out).expanduser()
        if is_link_like(target):
            raise MedicalError("the QR SVG output path must not be a symbolic link")
        if target.exists() and target.is_dir():
            raise MedicalError("the QR SVG output path is a folder, not a file")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(svg, encoding="utf-8")
        except OSError as exc:
            raise MedicalError(f"the QR SVG could not be saved: {exc}") from None
    _log(
        base,
        "Medical summary shared as QR by owner",
        "Owner confirmed sharing. Sections: " + ", ".join(chosen) + ".",
    )
    return {
        "payload": payload,
        "svg": svg,
        "sections": chosen,
        "created_at": utc_stamp(clock),
        "message": (
            "The QR summary is ready. Anyone who scans it can read it. Show it only "
            "to people you choose. Nothing was sent anywhere."
        ),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register the ``offgrid medical`` arguments on *parser*."""
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["init", "add", "show", "status", "set-directive", "share", "sources"],
        help="init, add, show, status, set-directive, share or sources",
    )
    parser.add_argument(
        "--section",
        choices=["medications", "allergies", "conditions", "contacts"],
        help="add: which list to add to",
    )
    parser.add_argument("--name", default="", help="medication, allergy, condition or contact name")
    parser.add_argument("--dose", default="", help="medication dose as printed on the label")
    parser.add_argument("--schedule", default="", help="medication schedule")
    parser.add_argument("--detail", default="", help="allergy reaction or short detail")
    parser.add_argument("--phone", default="", help="emergency contact phone")
    parser.add_argument("--relationship", default="", help="emergency contact relationship")
    parser.add_argument("--notes", default="", help="short notes")
    parser.add_argument("--text", default="", help="set-directive: directive or care-wishes text")
    parser.add_argument("--owner-name", dest="owner_name", default="", help="name to show on a shared summary")
    parser.add_argument(
        "--sections",
        default="",
        help="share: comma-separated sections to include (default: all)",
    )
    parser.add_argument("--note", default="", help="share: short owner note for responders")
    parser.add_argument("--confirm", action="store_true", help="share: explicit owner action to show the QR summary")
    parser.add_argument("--svg-out", dest="svg_out", default="", help="share: optional path to save the QR image as SVG")
    parser.add_argument("--svg", action="store_true", help="share: print the QR SVG to the terminal")
    parser.add_argument("--consent", action="store_true", help="init: explicit consent to store this vault encrypted on this device")
    parser.add_argument(
        "--passphrase-env",
        dest="passphrase_env",
        default="",
        help="read the passphrase from this environment variable (recommended)",
    )
    parser.add_argument(
        "--passphrase-file",
        dest="passphrase_file",
        default="",
        help="read the passphrase from the first line of this file",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _read_passphrase(args: Any) -> str:
    """Read the passphrase from env, a file or a hidden prompt. Never from argv."""
    env_name = str(getattr(args, "passphrase_env", "") or "").strip()
    if env_name:
        value = os.environ.get(env_name, "")
        if not value:
            raise MedicalError(
                f"the environment variable {env_name} is not set or is empty"
            )
        return value
    file_name = str(getattr(args, "passphrase_file", "") or "").strip()
    if file_name:
        path = Path(file_name).expanduser()
        if is_link_like(path):
            raise MedicalError("the passphrase file must not be a symbolic link")
        try:
            if not path.is_file():
                raise MedicalError("the passphrase file does not exist")
            value = path.read_text(encoding="utf-8").splitlines()[0]
        except MedicalError:
            raise
        except (OSError, UnicodeError, IndexError):
            raise MedicalError("the passphrase file could not be read") from None
        if not value:
            raise MedicalError("the passphrase file is empty")
        return value
    if sys.stdin is not None and sys.stdin.isatty():
        value = getpass.getpass("Medical vault passphrase: ")
        if not value:
            raise MedicalError("a passphrase is required")
        return value
    raise MedicalError(
        "No passphrase source. Use --passphrase-env NAME or --passphrase-file PATH. "
        "OffGrid never takes a passphrase as a normal argument."
    )


def handle_cli(args: argparse.Namespace) -> int:
    """Run one ``offgrid medical`` command and return an exit code."""
    import json as _json

    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "status") or "status"
    as_json = bool(getattr(args, "json", False))

    def show_json(payload: Any) -> None:
        print(_json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))

    try:
        if action == "sources":
            data = {"sources": sources(), "disclaimer": DISCLAIMER, "limits": LIMITS_NOTE}
            if as_json:
                show_json(data)
            else:
                print(DISCLAIMER)
                print(LIMITS_NOTE)
                for item in data["sources"]:
                    print(f"- {item['publisher']}, {item['title']} ({item['url']})")
            return 0
        if action == "status":
            data = status(workspace)
            data["limits"] = LIMITS_NOTE
            if as_json:
                show_json(data)
            elif data["exists"]:
                print("A medical vault exists and is locked. Use your passphrase to open it.")
            else:
                print("No medical vault exists here yet. Create one with: offgrid medical init --consent")
            return 0
        if action == "init":
            if not bool(getattr(args, "consent", False)):
                raise MedicalRefusal(
                    "Creating a medical vault needs explicit consent. Re-run with --consent "
                    "after you agree to store this information encrypted on this device."
                )
            phrase = _read_passphrase(args)
            data = create_vault(
                workspace,
                phrase,
                consent=bool(getattr(args, "consent", False)),
                owner_name=getattr(args, "owner_name", ""),
            )
            if as_json:
                show_json(data)
            else:
                print("Medical vault created and encrypted on this device.")
                print(LIMITS_NOTE)
            return 0
        if action == "add":
            section = str(getattr(args, "section", "") or "")
            if not section:
                raise MedicalError(
                    "Choose --section medications, allergies, conditions or contacts."
                )
            phrase = _read_passphrase(args)
            entry = add_entry(
                workspace,
                phrase,
                section,
                name=getattr(args, "name", ""),
                dose=getattr(args, "dose", ""),
                schedule=getattr(args, "schedule", ""),
                reaction=getattr(args, "detail", ""),
                relationship=getattr(args, "relationship", ""),
                phone=getattr(args, "phone", ""),
                notes=getattr(args, "notes", ""),
            )
            if as_json:
                show_json({"added": True, "section": section, "entry": entry})
            else:
                print(f"Added one entry to {section}. The vault was re-encrypted.")
            return 0
        if action == "show":
            phrase = _read_passphrase(args)
            vault = unlock(workspace, phrase)
            if as_json:
                show_json({"vault": vault, "disclaimer": DISCLAIMER})
            else:
                print(summary_text(vault))
            return 0
        if action == "set-directive":
            phrase = _read_passphrase(args)
            data = set_directive(workspace, phrase, getattr(args, "text", ""))
            if as_json:
                show_json(data)
            else:
                print("Directive text was saved and the vault was re-encrypted.")
            return 0
        if action == "share":
            phrase = _read_passphrase(args)
            data = share_qr(
                workspace,
                phrase,
                getattr(args, "sections", "") or None,
                owner_name=getattr(args, "owner_name", ""),
                note=getattr(args, "note", ""),
                confirm=bool(getattr(args, "confirm", False)),
                svg_out=(getattr(args, "svg_out", "") or None),
            )
            if as_json:
                show_json(data)
            else:
                print(data["payload"])
                print("")
                print(data["message"])
                if getattr(args, "svg", False):
                    print(data["svg"])
                elif getattr(args, "svg_out", ""):
                    print("QR SVG saved to the path you named.")
            return 0
        raise MedicalError("unknown medical action")
    except MedicalRefusal as exc:
        print(f"Medical vault: {exc}")
        return 1
    except (MedicalError, OSError) as exc:
        print(f"Medical vault: {exc}")
        return 2
