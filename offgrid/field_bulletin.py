"""Community Bulletin Printer: consent-based local notices with printable copies.

This is a local bulletin notebook and printer only.  It does not publish
anything online, send messages, replace emergency alerts or official notices,
or verify facts.  It refuses addresses, ZIP codes, coordinates, phone numbers,
email addresses and web links so private details stay out of the sheet.

Consent
-------
The first saved bulletin needs explicit consent from the person or group who
gave it.  A bulletin can be withdrawn, and consent can be revoked.  Withdrawn
and revoked content is hidden, not deleted.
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
    load_state as load_strict_state,
    parse_day,
    reject_contact_text,
    renew_consent,
    require_consent,
    rows,
)
from .field_sources import source_records

STATE_FILENAME = "bulletin.json"
SCHEMA_VERSION = 1
MAX_BULLETINS = 200
MAX_TITLE = 120
MAX_BODY = 2000
MAX_AUTHOR = 120
KINDS: Tuple[str, ...] = ("notice", "event", "help-needed", "offer", "other")

SOURCE_IDS: Tuple[str, ...] = ("ftc-avoid-scam", "ready-plan")

LIMITS = (
    "Community Bulletin Printer is a local printable notebook only. It does "
    "not publish anything online, send messages, verify facts, take money or "
    "replace official notices or emergency alerts. It refuses addresses, ZIP "
    "codes, coordinates, phone numbers, email addresses and web links. Every "
    "bulletin needs explicit consent and can be withdrawn or hidden by revoked "
    "consent; records are kept, not deleted. Data stays local and unencrypted."
)

PRIVACY_NOTE = (
    "Bulletin text, author labels and consent records stay on this machine. "
    "No account, cloud service, telemetry, network or publishing service is "
    "used. Include only details people agreed to share. Contact details, "
    "addresses and links are refused before saving."
)

SAFETY = safety_block(
    "bulletin_privacy_scam_and_false_emergency",
    why=(
        "A bulletin can expose private details, spread a rumor or a scam, or be "
        "mistaken for an official emergency alert. People may act on a wrong "
        "time, place or safety claim. Posting a person's name or contact "
        "details without consent can cause harm, and scammers use urgent or "
        "official-looking notices to ask for money."
    ),
    recognize=(
        "A bulletin without consent; a home address, phone number, email "
        "address or private detail; an urgent evacuation or medical claim from "
        "an unknown source; a request for money, gift cards, bank details or "
        "cryptocurrency; a prize or government payment claim; pressure to act "
        "immediately; a fake official, charity or utility notice; facts nobody "
        "checked; a bulletin that threatens or harasses someone."
    ),
    safe_procedure=(
        "Get explicit consent from the author or group named. Post only checked "
        "facts and a general place such as 'community hall notice board'. Never "
        "put a street address, ZIP code, coordinate, phone number, email "
        "address, web link or ID number in this notebook. For an emergency, "
        "tell people to call local emergency services; this board is not an "
        "alert system. Do not post offers or requests for money, gift cards, "
        "bank details or prizes. Watch for scam signs: impersonation, urgency, "
        "payment demands and offers that seem too good. Keep the source and "
        "date in mind. Withdraw a bulletin if it is wrong or consent is "
        "revoked; the record stays hidden."
    ),
    stop_and_get_help=(
        "Call local emergency services now for a fire, medical emergency, "
        "crime in progress or immediate danger. Report scams and fraud to "
        "ReportFraud.ftc.gov. Stop and withdraw a bulletin that threatens or "
        "harasses someone, and get help if anyone is in danger."
    ),
    source_ids=SOURCE_IDS,
)


class BulletinError(ValueError):
    """A plain-language bulletin input problem."""


class BulletinRefused(BulletinError):
    """An owner action was refused to keep consent, privacy or caps honest."""


def _kind(value: Any) -> str:
    text = clean(value or "notice", 40).lower().replace("_", "-").replace(" ", "-")
    text = text or "notice"
    if text not in KINDS:
        raise BulletinError("kind must be one of: " + ", ".join(KINDS))
    return text


def _safe_text(value: Any, label: str, limit: int) -> str:
    try:
        return reject_contact_text(value, label, BulletinError, limit=limit)
    except BulletinError:
        raise
    except ValueError as exc:
        raise BulletinError(str(exc)) from None


class CommunityBulletin:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {"version": SCHEMA_VERSION, "consent": default_consent(), "bulletins": []}

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=BulletinError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "consent": load_consent(state, BulletinError),
            "bulletins": rows(state, "bulletins"),
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=BulletinError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "bulletin", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find_bulletin(self, state: Mapping[str, Any], ident: Any) -> Dict[str, Any]:
        key = clean(ident, 80)
        for row in state["bulletins"]:
            if row.get("id") == key:
                return row
        raise BulletinError("bulletin not found: " + (key or "(missing)"))

    def add_bulletin(
        self,
        title: Any,
        *,
        body: Any,
        author: Any = "",
        kind: Any = "notice",
        event_on: Any = "",
        consent: bool = False,
        consent_by: Any = "",
    ) -> Dict[str, Any]:
        clean_title = _safe_text(title, "title", MAX_TITLE)
        if not clean_title:
            raise BulletinError("bulletin title cannot be empty")
        clean_body = _safe_text(body, "body", MAX_BODY)
        if not clean_body:
            raise BulletinError("bulletin body cannot be empty")
        clean_author = _safe_text(author, "author", MAX_AUTHOR)
        clean_kind = _kind(kind)
        day_text = ""
        if event_on not in (None, "") and str(event_on).strip():
            day_text = parse_day(event_on, "event-on", BulletinError).isoformat()
        state = self._load()
        ensure_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=BulletinRefused,
            error_cls=BulletinError,
            now=self._now(),
            message="Adding a bulletin needs explicit consent. Add --consent and --consent-by.",
        )
        if len(state["bulletins"]) >= MAX_BULLETINS:
            raise BulletinRefused("bulletin list is full; no bulletins were deleted")
        row = {
            "id": new_id("bulletin", [item.get("id") for item in state["bulletins"]]),
            "title": clean_title,
            "body": clean_body,
            "author": clean_author,
            "kind": clean_kind,
            "event_on": day_text,
            "status": "active",
            "withdrawn": False,
            "withdrawn_at": "",
            "created_at": self._now(),
        }
        state["bulletins"].append(row)
        self._save(state)
        self._log("action", "Community bulletin added", clean_title, bulletin_id=row["id"])
        return {
            "ok": True,
            "bulletin": dict(row),
            "published": False,
            "sent": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    def list_bulletins(self, *, include_hidden: bool = False, kind: Any = "") -> List[Dict[str, Any]]:
        state = self._load()
        if not consent_active(state["consent"]):
            if not include_hidden:
                return []
            return [
                {"id": row.get("id"), "content_hidden": True}
                for row in state["bulletins"]
            ]
        clean_kind = _kind(kind) if kind not in (None, "") and str(kind).strip() else ""
        out: List[Dict[str, Any]] = []
        for row in state["bulletins"]:
            withdrawn = bool(row.get("withdrawn")) or row.get("status") == "withdrawn"
            if withdrawn:
                if include_hidden:
                    out.append({"id": row.get("id"), "content_hidden": True})
                continue
            if clean_kind and row.get("kind") != clean_kind:
                continue
            item = dict(row)
            item["content_hidden"] = False
            out.append(item)
        return out

    def withdraw_bulletin(self, ident: Any) -> Dict[str, Any]:
        state = self._load()
        require_consent(
            state["consent"],
            BulletinRefused,
            "Bulletin records are hidden by revoked consent; renew consent before withdrawing one.",
        )
        row = self._find_bulletin(state, ident)
        if row.get("withdrawn") or row.get("status") == "withdrawn":
            raise BulletinRefused("that bulletin is already withdrawn")
        row["status"] = "withdrawn"
        row["withdrawn"] = True
        row["withdrawn_at"] = self._now()
        self._save(state)
        self._log("decision", "Community bulletin withdrawn", "", bulletin_id=row["id"])
        return {
            "ok": True,
            "bulletin": {
                "id": row["id"],
                "status": "withdrawn",
                "withdrawn": True,
                "withdrawn_at": row["withdrawn_at"],
                "content_hidden": True,
            },
            "message": "Bulletin withdrawn. Its content is hidden and the record is kept.",
            "limits": LIMITS,
        }

    def revoke(self) -> Dict[str, Any]:
        state = self._load()
        if not consent_active(state["consent"]):
            raise BulletinRefused("bulletin consent is already revoked")
        state["consent"]["active"] = False
        state["consent"]["revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Bulletin consent revoked", "", hidden_bulletins=len(state["bulletins"]))
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "content_hidden": True,
            "hidden_bulletin_count": len(state["bulletins"]),
            "message": "Consent revoked. Bulletin content is hidden and not deleted.",
            "limits": LIMITS,
        }

    def reconsent(self, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        state = self._load()
        renew_consent(
            state,
            consent=consent,
            consent_by=consent_by,
            refused_cls=BulletinRefused,
            error_cls=BulletinError,
            now=self._now(),
        )
        self._save(state)
        self._log("decision", "Bulletin consent renewed", "")
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "message": "Consent renewed. Hidden bulletin content is visible again.",
            "limits": LIMITS,
        }

    def _export_rows(self, bulletin_id: Any = "") -> List[Dict[str, Any]]:
        state = self._load()
        require_consent(
            state["consent"],
            BulletinRefused,
            "Exporting bulletins needs active consent. Renew consent first.",
        )
        if bulletin_id not in (None, "") and str(bulletin_id).strip():
            row = self._find_bulletin(state, bulletin_id)
            if row.get("withdrawn") or row.get("status") == "withdrawn":
                raise BulletinRefused("that bulletin is withdrawn; it cannot be exported")
            return [dict(row)]
        return [
            dict(row)
            for row in state["bulletins"]
            if not row.get("withdrawn") and row.get("status", "active") == "active"
        ]

    def render_text(self, bulletin_id: Any = "") -> str:
        rows = self._export_rows(bulletin_id)
        lines = text_header(
            "COMMUNITY BULLETIN BOARD",
            24,
            "Local printable notices and offers with active consent.",
            f"Active bulletins: {len(rows)}",
        )
        if not rows:
            lines.append("- none")
        for row in rows:
            lines.extend(["", f"- [{row.get('kind')}] {row.get('title')}"])
            if row.get("event_on"):
                lines.append("  Event date: " + str(row.get("event_on")))
            if row.get("author"):
                lines.append("  From: " + str(row.get("author")))
            lines.append("  " + str(row.get("body") or ""))
        lines.extend(
            text_note_sections(
                (
                    ("Limits", LIMITS),
                    ("Privacy", PRIVACY_NOTE),
                )
            )
        )
        return "\n".join(lines).strip() + "\n"

    def render_html(self, bulletin_id: Any = "") -> str:
        rows = self._export_rows(bulletin_id)
        esc = html_escape
        parts = html_header(
            "Community Bulletin Board",
            "Local printable notices and offers with active consent.",
            f"<h2>Active bulletins ({len(rows)})</h2>",
        )
        if not rows:
            parts.append("<p>No active bulletins are saved.</p>")
        for row in rows:
            parts.append('<section class="item">')
            parts.append(f"<h3>{esc(row.get('title') or 'untitled bulletin')}</h3>")
            meta = [str(row.get("kind") or "notice")]
            if row.get("event_on"):
                meta.append("Event date: " + str(row.get("event_on")))
            if row.get("author"):
                meta.append("From: " + str(row.get("author")))
            parts.append(f'<p class="note">{esc(" | ".join(meta))}</p>')
            parts.append(f"<p>{esc(row.get('body') or '')}</p>")
            parts.append("</section>")
        parts.extend(
            html_note_sections(
                (
                    ("Limits", LIMITS),
                    ("Privacy", PRIVACY_NOTE),
                )
            )
        )
        return html_document("Community Bulletin Board", "\n".join(parts))

    def export(self, out_path: Any, *, fmt: Any = "text", bulletin_id: Any = "") -> Dict[str, Any]:
        return export_printable_copy(
            out_path,
            fmt=fmt,
            error_cls=BulletinError,
            refused_cls=BulletinRefused,
            render_text=lambda: self.render_text(bulletin_id),
            render_html=lambda: self.render_html(bulletin_id),
            log=self._log,
            log_title="Community bulletin sheet exported",
            subject="community bulletin sheet",
            limits=LIMITS,
            privacy_note=PRIVACY_NOTE,
        )

    def status(self) -> Dict[str, Any]:
        state = self._load()
        if not consent_active(state["consent"]):
            return {
                "ok": True,
                "consent": dict(state["consent"]),
                "content_hidden": True,
                "bulletin_count": 0,
                "withdrawn_count": 0,
                "hidden_bulletin_count": len(state["bulletins"]),
                "bulletins": [],
                "published": False,
                "sent": False,
                "limits": LIMITS,
                "privacy_note": PRIVACY_NOTE,
                "safety": self.safety(),
                "sources": self.sources(),
            }
        active = [
            dict(row)
            for row in state["bulletins"]
            if not row.get("withdrawn") and row.get("status", "active") == "active"
        ]
        withdrawn_count = sum(
            1
            for row in state["bulletins"]
            if row.get("withdrawn") or row.get("status") == "withdrawn"
        )
        for row in active:
            row["content_hidden"] = False
        return {
            "ok": True,
            "consent": dict(state["consent"]),
            "content_hidden": False,
            "bulletin_count": len(active),
            "withdrawn_count": withdrawn_count,
            "hidden_bulletin_count": 0,
            "bulletins": active,
            "published": False,
            "sent": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = ["Community Bulletin Printer (local only; not an emergency alert service)"]
        if data.get("content_hidden"):
            lines.append("Bulletin content is hidden by revoked consent (or no active consent).")
            lines.append(f"Hidden bulletins: {data.get('hidden_bulletin_count', 0)}")
        else:
            lines.append(
                f"Active bulletins: {data.get('bulletin_count', 0)}  "
                f"Withdrawn: {data.get('withdrawn_count', 0)}"
            )
            for row in data.get("bulletins") or []:
                event = f"  event={row.get('event_on')}" if row.get("event_on") else ""
                lines.append(f"- {row.get('id')}  [{row.get('kind')}]  {row.get('title')}{event}")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "bulletin-add",
            "bulletin-list",
            "bulletin-withdraw",
            "export",
            "revoke",
            "reconsent",
            "status",
            "safety",
            "sources",
        ],
        help="bulletin-add, bulletin-list, bulletin-withdraw, export, revoke, reconsent, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="bulletin title, bulletin id or output path")
    parser.add_argument("--title", default="", help="bulletin-add: title")
    parser.add_argument("--body", default="", help="bulletin-add: short body text without contact details")
    parser.add_argument("--author", default="", help="bulletin-add: author name or group")
    parser.add_argument("--kind", default="", help="bulletin-add: " + ", ".join(KINDS) + " (default: notice)")
    parser.add_argument("--event-on", dest="event_on", default="", help="bulletin-add: event date YYYY-MM-DD")
    parser.add_argument("--bulletin", default="", help="bulletin-withdraw or export: bulletin id")
    parser.add_argument("--format", default="text", help="export: text or html")
    parser.add_argument("--out", default="", help="export: local output file (must not exist)")
    parser.add_argument("--consent", action="store_true", help="bulletin-add or reconsent: explicit consent")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--all", dest="include_all", action="store_true", help="bulletin-list: include hidden record markers")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    bulletin = CommunityBulletin(workspace)
    try:
        if action == "bulletin-add":
            title = str(getattr(args, "title", "") or "").strip() or value
            result = bulletin.add_bulletin(
                title,
                body=getattr(args, "body", ""),
                author=getattr(args, "author", ""),
                kind=getattr(args, "kind", "") or "notice",
                event_on=getattr(args, "event_on", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["bulletin"]
                print(f"Added bulletin {row['id']}  [{row['kind']}]  {row['title']}")
                print("Saved locally only. Nothing was published or sent.")
            return 0
        if action == "bulletin-list":
            list_rows = bulletin.list_bulletins(
                include_hidden=bool(getattr(args, "include_all", False)),
                kind=getattr(args, "kind", ""),
            )
            if as_json:
                print_json({"ok": True, "bulletins": list_rows})
            elif not list_rows:
                print("No bulletins are visible.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden (withdrawn or consent revoked)")
                    else:
                        event = f"  event={row['event_on']}" if row.get("event_on") else ""
                        print(f"{row['id']}  [{row['kind']}]  {row['title']}{event}")
            return 0
        if action == "bulletin-withdraw":
            ident = str(getattr(args, "bulletin", "") or "").strip() or value
            result = bulletin.withdraw_bulletin(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "export":
            out = str(getattr(args, "out", "") or "").strip() or value
            result = bulletin.export(
                out,
                fmt=getattr(args, "format", "text"),
                bulletin_id=getattr(args, "bulletin", ""),
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "revoke":
            result = bulletin.revoke()
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "reconsent":
            result = bulletin.reconsent(
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "status":
            data = bulletin.status()
            if as_json:
                print_json(data)
            else:
                print(bulletin.format_status(data))
            return 0
        if action == "safety":
            block = bulletin.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = bulletin.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Community Bulletin Printer could not finish", "unknown action", as_json)
        return 2
    except BulletinError as exc:
        fail(
            "Community Bulletin Printer could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, BulletinRefused),
        )
        return 1 if isinstance(exc, BulletinRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Community Bulletin Printer could not finish", str(exc), as_json)
        return 2


__all__ = [
    "BulletinError",
    "BulletinRefused",
    "CommunityBulletin",
    "KINDS",
    "LIMITS",
    "MAX_AUTHOR",
    "MAX_BODY",
    "MAX_BULLETINS",
    "MAX_TITLE",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "add_arguments",
    "handle_cli",
]
