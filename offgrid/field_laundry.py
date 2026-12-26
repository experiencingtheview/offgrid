"""Community Laundry Commons: shared machines, slots and hygiene stop lines.

This is separate from the food commons.  It records shared laundry machines,
owner-entered reservations and simple hygiene reminders on one local machine.
There are no prices, payments, accounts, cloud sync or telemetry.

Honest limits
-------------
* OffGrid does not inspect machines, water temperature or laundry cleanliness.
* A reservation is a local note, not a lock or a guarantee that a machine is
  free in the physical world.
* Names are recorded only with explicit consent.  Cancelling a reservation
  marks it cancelled instead of deleting history.  A person can withdraw their
  name from a slot with ``reserve-revoke``; the slot record stays with a
  withdrawn label.
* Never mix bleach with ammonia or any other cleaner.  Wash hands, wash items
  with detergent at the warmest appropriate setting and dry them completely.
"""

from __future__ import annotations

import argparse
import re
from datetime import date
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

STATE_FILENAME = "laundry.json"
SCHEMA_VERSION = 1
MAX_MACHINES = 60
MAX_RESERVATIONS = 500
MAX_NAME = 120
MAX_LOCATION = 150
MAX_NOTE = 400
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

SOURCE_IDS: Tuple[str, ...] = (
    "cdc-laundry",
    "cdc-bleach-safety",
    "cdc-mold-tips",
    "epa-graywater-reuse",
)

LIMITS = (
    "OffGrid does not inspect machines, water or laundry and cannot promise "
    "laundry is clean or safe. Reservations are local notes, not physical "
    "locks. Names need explicit consent and can be withdrawn with "
    "reserve-revoke; the slot record stays with a withdrawn label. There "
    "are no prices or payments. Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Machines, reservations and names stay in local state on this machine. "
    "Use a name or label that people agree to share. No account, cloud sync "
    "or telemetry is used."
)

HYGIENE_NOTE = (
    "Wash hands with soap and water. Use detergent and the warmest water "
    "setting the fabric allows. Do not overload the machine. Dry items "
    "completely; damp laundry can grow mold. It is safe to wash a sick "
    "person's laundry with other people's items. Never mix bleach with "
    "ammonia or another cleaner. Use gloves and eye protection when handling "
    "bleach and keep the area ventilated."
)

SAFETY = safety_block(
    "laundry_hygiene_and_chemicals",
    why=(
        "Shared laundry can spread germs when items are not washed and dried "
        "properly. Damp laundry can grow mold. Bleach and other cleaners can "
        "burn skin and eyes, and mixing bleach with ammonia or acids can make "
        "toxic gas. Hot water and dryers can cause burns or fires."
    ),
    recognize=(
        "Musty or damp laundry left in a machine or basket; clothes still wet "
        "at the end of a cycle; a clogged lint filter; a machine that shakes, "
        "smells hot or will not drain; a strong chemical smell; gloves or eye "
        "protection missing; bleach or cleaners mixed together."
    ),
    safe_procedure=(
        "Wash hands with soap and water. Wear gloves for soiled laundry and "
        "wash hands after removing them. Use detergent, the warmest water "
        "setting the fabric allows and a full dry cycle. Do not pack the "
        "washer too full. Clean the dryer lint filter before each load and "
        "keep the dryer vent clear. Never mix bleach with ammonia or any other "
        "cleaner. Wear non-porous gloves and eye protection, ventilate the "
        "area, and follow the product label. Use unscented household bleach "
        "only where the fabric and label allow it. Do not send laundry water "
        "into a drinking water supply; check local rules before reusing "
        "gray water."
    ),
    stop_and_get_help=(
        "Stop and get fresh air if chemical fumes cause coughing, eye or "
        "throat irritation, chest pain or trouble breathing, then call the "
        "Poison Help line or local emergency services. Call emergency services "
        "for a machine fire, smoke, an electrical shock or a serious burn. "
        "Do not use a damaged or smoking machine."
    ),
    source_ids=SOURCE_IDS,
)


class LaundryError(ValueError):
    """A plain-language laundry input problem."""


class LaundryRefused(LaundryError):
    """An owner action was refused to keep consent or booking honest."""


def _hhmm(value: Any, label: str) -> str:
    text = clean(value, 5)
    if not _HHMM.match(text):
        raise LaundryError(f"{label} must use HH:MM with hours 00-23 and minutes 00-59")
    return text


def _overlap(a_start: str, a_end: str, b_start: str, b_end: str) -> bool:
    return a_start < b_end and b_start < a_end


def _day(value: Any, label: str) -> str:
    text = clean(value, 10)
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise LaundryError(f"{label} must use YYYY-MM-DD") from None


class LaundryCommons:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return {"version": SCHEMA_VERSION, "machines": [], "reservations": []}
        return {
            "version": SCHEMA_VERSION,
            "machines": [dict(row) for row in state.get("machines", []) if isinstance(row, dict)]
            if isinstance(state.get("machines"), list)
            else [],
            "reservations": [dict(row) for row in state.get("reservations", []) if isinstance(row, dict)]
            if isinstance(state.get("reservations"), list)
            else [],
        }

    def _save(self, state: Dict[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, state, error_cls=LaundryError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "laundry", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def add_machine(self, name: Any, *, location: Any = "", note: Any = "") -> Dict[str, Any]:
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise LaundryError("machine name cannot be empty")
        state = self._load()
        if len(state["machines"]) >= MAX_MACHINES:
            raise LaundryRefused("machine list is full; no machines were deleted")
        if any(str(row.get("name", "")).lower() == clean_name.lower() for row in state["machines"]):
            raise LaundryError("a machine with that name already exists")
        machine = {
            "id": new_id("washer", [row.get("id") for row in state["machines"]]),
            "name": clean_name,
            "location": clean(location, MAX_LOCATION),
            "note": clean(note, MAX_NOTE),
            "created_at": self._now(),
        }
        state["machines"].append(machine)
        self._save(state)
        self._log("action", "Laundry machine added", clean_name, machine_id=machine["id"])
        return {"ok": True, "machine": machine, "limits": LIMITS}

    def list_machines(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._load()["machines"]]

    def _find_machine(self, state: Mapping[str, Any], machine_id: Any) -> Dict[str, Any]:
        ident = clean(machine_id, 60)
        for row in state["machines"]:
            if row.get("id") == ident:
                return row
        raise LaundryError("machine not found: " + (ident or "(missing)"))

    def reserve(
        self,
        machine_id: Any,
        person: Any,
        *,
        date: Any = "",
        start: Any = "",
        end: Any = "",
        consent: bool = False,
        note: Any = "",
    ) -> Dict[str, Any]:
        if consent is not True:
            raise LaundryRefused(
                "Recording a person's name on a shared laundry slot needs explicit consent. Add --consent."
            )
        clean_person = clean(person, MAX_NAME)
        if not clean_person:
            raise LaundryError("person name or label cannot be empty")
        state = self._load()
        machine = self._find_machine(state, machine_id)
        if len(state["reservations"]) >= MAX_RESERVATIONS:
            raise LaundryRefused("reservation list is full; no reservations were deleted")
        day = _day(date, "date") if clean(date, 10) else self._now()[:10]
        start_text = _hhmm(start, "start")
        end_text = _hhmm(end, "end")
        if end_text <= start_text:
            raise LaundryError("end time must be after start time on the same day")
        for row in state["reservations"]:
            if row.get("status") != "active":
                continue
            if row.get("machine_id") != machine["id"] or row.get("date") != day:
                continue
            if _overlap(start_text, end_text, str(row.get("start")), str(row.get("end"))):
                raise LaundryRefused(
                    f"That slot overlaps an active reservation for {row.get('person')} "
                    f"at {row.get('start')}-{row.get('end')}."
                )
        reservation = {
            "id": new_id("slot", [row.get("id") for row in state["reservations"]]),
            "machine_id": machine["id"],
            "machine_name": machine["name"],
            "person": clean_person,
            "date": day,
            "start": start_text,
            "end": end_text,
            "note": clean(note, MAX_NOTE),
            "status": "active",
            "consent_at": self._now(),
            "created_at": self._now(),
        }
        state["reservations"].append(reservation)
        self._save(state)
        self._log(
            "action",
            "Laundry slot reserved",
            f"{machine['name']} {day} {start_text}-{end_text}",
            reservation_id=reservation["id"],
        )
        return {"ok": True, "reservation": reservation, "hygiene_note": HYGIENE_NOTE, "limits": LIMITS}

    def _update_reservation(self, reservation_id: Any, status: str) -> Dict[str, Any]:
        state = self._load()
        ident = clean(reservation_id, 60)
        for row in state["reservations"]:
            if row.get("id") != ident:
                continue
            if row.get("status") != "active":
                raise LaundryRefused("that reservation is not active")
            row["status"] = status
            row["updated_at"] = self._now()
            self._save(state)
            self._log("action", f"Laundry slot marked {status}", ident, reservation_id=ident)
            return {"ok": True, "reservation": dict(row)}
        raise LaundryError("reservation not found: " + (ident or "(missing)"))

    def cancel(self, reservation_id: Any) -> Dict[str, Any]:
        return self._update_reservation(reservation_id, "cancelled")

    def finish(self, reservation_id: Any) -> Dict[str, Any]:
        return self._update_reservation(reservation_id, "done")

    def withdraw_name(self, reservation_id: Any) -> Dict[str, Any]:
        """Withdraw a person's name from a slot while keeping the bounded record."""
        state = self._load()
        ident = clean(reservation_id, 60)
        for row in state["reservations"]:
            if row.get("id") != ident:
                continue
            if row.get("person_withdrawn"):
                raise LaundryRefused("that reservation name is already withdrawn")
            row["person"] = "withdrawn"
            row["person_withdrawn"] = True
            row["name_withdrawn_at"] = self._now()
            self._save(state)
            self._log("decision", "Laundry reservation name withdrawn", ident, reservation_id=ident)
            return {
                "ok": True,
                "reservation": dict(row),
                "message": "Name withdrawn. The slot record is kept with a withdrawn label.",
            }
        raise LaundryError("reservation not found: " + (ident or "(missing)"))

    def reservations(self, *, include_inactive: bool = True) -> List[Dict[str, Any]]:
        rows = self._load()["reservations"]
        if not include_inactive:
            rows = [row for row in rows if row.get("status") == "active"]
        return [dict(row) for row in rows]

    def status(self) -> Dict[str, Any]:
        state = self._load()
        active = [row for row in state["reservations"] if row.get("status") == "active"]
        return {
            "ok": True,
            "machine_count": len(state["machines"]),
            "reservation_count": len(state["reservations"]),
            "active_reservation_count": len(active),
            "machines": [dict(row) for row in state["machines"]],
            "active_reservations": [dict(row) for row in active],
            "hygiene_note": HYGIENE_NOTE,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Community Laundry Commons",
            f"Machines: {data.get('machine_count', 0)}  Active slots: {data.get('active_reservation_count', 0)}",
        ]
        for machine in data.get("machines") or []:
            lines.append(f"- {machine.get('id')}  {machine.get('name')}  {machine.get('location', '')}".rstrip())
        for row in data.get("active_reservations") or []:
            lines.append(
                f"  {row.get('id')}  {row.get('machine_name')}  {row.get('date')} "
                f"{row.get('start')}-{row.get('end')}  {row.get('person')}"
            )
        lines.append(HYGIENE_NOTE)
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)

    @staticmethod
    def _person_label(row: Mapping[str, Any]) -> str:
        if row.get("person_withdrawn") or str(row.get("person") or "").strip().lower() == "withdrawn":
            return "name withdrawn"
        return str(row.get("person") or "unnamed")

    def _export_rows(self) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        data = self.status()
        machines = [dict(row) for row in data.get("machines") or [] if isinstance(row, Mapping)]
        slots = [dict(row) for row in data.get("active_reservations") or [] if isinstance(row, Mapping)]
        slots.sort(
            key=lambda row: (
                str(row.get("date") or ""),
                str(row.get("start") or ""),
                str(row.get("machine_name") or ""),
                str(row.get("id") or ""),
            )
        )
        return machines, slots

    def render_text(self) -> str:
        machines, slots = self._export_rows()
        lines = [
            "COMMUNITY LAUNDRY COMMONS",
            "=" * 25,
            "",
            "Shared laundry slots on one local machine.",
            "Generated locally on this computer. Nothing was uploaded, sent or published.",
            "",
            f"Machines ({len(machines)}):",
        ]
        if not machines:
            lines.append("- none")
        for machine in machines:
            line = "- " + str(machine.get("name") or "unnamed machine")
            if machine.get("location"):
                line += f" ({machine.get('location')})"
            if machine.get("note"):
                line += f": {machine.get('note')}"
            lines.append(line)
        lines.extend(["", f"Active slots ({len(slots)}):"])
        if not slots:
            lines.append("- none")
        for row in slots:
            line = (
                f"- {row.get('date')} {row.get('start')}-{row.get('end')}  "
                f"{row.get('machine_name')}  {self._person_label(row)}"
            )
            if row.get("note"):
                line += f"  note: {row.get('note')}"
            lines.append(line)
        lines.extend(
            [
                "",
                "Hygiene:",
                HYGIENE_NOTE,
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
        machines, slots = self._export_rows()
        esc = html_escape
        parts = [
            "<h1>Community Laundry Commons</h1>",
            '<p class="generated">Shared laundry slots on one local machine. Generated locally on this computer. Nothing was uploaded, sent or published.</p>',
            f"<h2>Machines ({len(machines)})</h2>",
        ]
        if machines:
            parts.append('<ul class="item">')
            for machine in machines:
                detail = ""
                if machine.get("location"):
                    detail += f" ({esc(machine.get('location'))})"
                note = (
                    f'<div class="note">{esc(machine.get("note"))}</div>'
                    if machine.get("note")
                    else ""
                )
                parts.append(
                    f"<li><strong>{esc(machine.get('name') or 'unnamed machine')}</strong>{detail}{note}</li>"
                )
            parts.append("</ul>")
        else:
            parts.append("<p>No laundry machines are saved.</p>")
        parts.append(f"<h2>Active slots ({len(slots)})</h2>")
        if slots:
            parts.append('<ul class="item">')
            for row in slots:
                note = f' <span class="note">Note: {esc(row.get("note"))}</span>' if row.get("note") else ""
                parts.append(
                    f"<li><strong>{esc(row.get('date'))} {esc(row.get('start'))}-{esc(row.get('end'))}</strong> "
                    f"{esc(row.get('machine_name'))} - {esc(self._person_label(row))}{note}</li>"
                )
            parts.append("</ul>")
        else:
            parts.append("<p>No active laundry slots are saved.</p>")
        parts.extend(
            [
                "<h2>Hygiene</h2>",
                f'<p class="note">{esc(HYGIENE_NOTE)}</p>',
                "<h2>Limits</h2>",
                f'<p class="note">{esc(LIMITS)}</p>',
                "<h2>Privacy</h2>",
                f'<p class="note">{esc(PRIVACY_NOTE)}</p>',
            ]
        )
        return html_document("Community Laundry Commons", "\n".join(parts))

    def export(self, out_path: Any, *, fmt: Any = "text") -> Dict[str, Any]:
        label = normalize_format(fmt, LaundryError)
        body = self.render_text() if label == "text" else self.render_html()
        info = write_export(
            out_path,
            body,
            fmt=label,
            error_cls=LaundryError,
            refused_cls=LaundryRefused,
        )
        self._log(
            "action",
            "Laundry printable copy exported",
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
            "message": f"Exported {label} laundry sheet to {info['path']}. Nothing was uploaded or sent.",
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "machine-add",
            "machine-list",
            "reserve",
            "reserve-cancel",
            "reserve-done",
            "reserve-revoke",
            "reservation-list",
            "export",
            "status",
            "safety",
            "sources",
        ],
        help="machine-add, machine-list, reserve, reserve-cancel, reserve-done, reserve-revoke, reservation-list, export, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="machine name or id")
    parser.add_argument("--machine", default="", help="machine id (reserve) or reservation id (legacy cancel/done)")
    parser.add_argument("--reservation", default="", help="reservation id for reserve-cancel, reserve-done or reserve-revoke")
    parser.add_argument("--name", default="", help="machine-add: machine name")
    parser.add_argument("--location", default="", help="machine location")
    parser.add_argument("--person", default="", help="reserve: person name or label")
    parser.add_argument("--date", default="", help="reserve: date YYYY-MM-DD (default today UTC)")
    parser.add_argument("--start", default="", help="reserve: start time HH:MM")
    parser.add_argument("--end", default="", help="reserve: end time HH:MM")
    parser.add_argument("--consent", action="store_true", help="reserve: person agreed to be named")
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
    commons = LaundryCommons(workspace)
    try:
        if action == "machine-add":
            result = commons.add_machine(
                str(getattr(args, "name", "") or "").strip() or value,
                location=getattr(args, "location", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                machine = result["machine"]
                print(f"Added {machine['id']}  {machine['name']}  {machine.get('location', '')}".rstrip())
            return 0
        if action == "machine-list":
            rows = commons.list_machines()
            if as_json:
                print_json({"ok": True, "machines": rows})
            elif not rows:
                print("No laundry machines are saved yet.")
            else:
                for row in rows:
                    print(f"{row['id']}  {row['name']}  {row.get('location', '')}".rstrip())
            return 0
        if action == "reserve":
            result = commons.reserve(
                str(getattr(args, "machine", "") or "").strip() or value,
                getattr(args, "person", ""),
                date=getattr(args, "date", ""),
                start=getattr(args, "start", ""),
                end=getattr(args, "end", ""),
                consent=bool(getattr(args, "consent", False)),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["reservation"]
                print(
                    f"Reserved {row['id']}  {row['machine_name']}  {row['date']} "
                    f"{row['start']}-{row['end']}  {row['person']}"
                )
                print(HYGIENE_NOTE)
            return 0
        if action in ("reserve-cancel", "reserve-done"):
            ident = (
                str(getattr(args, "reservation", "") or "").strip()
                or str(getattr(args, "machine", "") or "").strip()
                or value
            )
            result = commons.cancel(ident) if action == "reserve-cancel" else commons.finish(ident)
            if as_json:
                print_json(result)
            else:
                row = result["reservation"]
                print(f"Reservation {row['id']} is now {row['status']}.")
            return 0
        if action == "reserve-revoke":
            ident = (
                str(getattr(args, "reservation", "") or "").strip()
                or str(getattr(args, "machine", "") or "").strip()
                or value
            )
            result = commons.withdraw_name(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "reservation-list":
            rows = commons.reservations()
            if as_json:
                print_json({"ok": True, "reservations": rows})
            elif not rows:
                print("No laundry reservations are saved yet.")
            else:
                for row in rows:
                    print(
                        f"{row['id']}  {row['status']}  {row['machine_name']}  {row['date']} "
                        f"{row['start']}-{row['end']}  {row['person']}"
                    )
            return 0
        if action == "export":
            result = commons.export(
                str(getattr(args, "out", "") or "").strip() or value,
                fmt=getattr(args, "format", "text"),
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "status":
            data = commons.status()
            if as_json:
                print_json(data)
            else:
                print(commons.format_status(data))
            return 0
        if action == "safety":
            block = commons.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = commons.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Laundry Commons could not finish", "unknown action", as_json)
        return 2
    except LaundryError as exc:
        fail(
            "Laundry Commons could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, LaundryRefused),
        )
        return 1 if isinstance(exc, LaundryRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Laundry Commons could not finish", str(exc), as_json)
        return 2


__all__ = [
    "HYGIENE_NOTE",
    "LIMITS",
    "LaundryCommons",
    "LaundryError",
    "LaundryRefused",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "add_arguments",
    "handle_cli",
]
