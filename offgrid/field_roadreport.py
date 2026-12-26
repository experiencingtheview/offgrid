"""Trail & Road Condition Reporter: local reports with mesh times and confidence.

Reports are owner-entered observations of a trail or road.  They are never
verified by OffGrid and are not live traffic, GPS or a safety guarantee.

Sharing uses the existing ``offgrid convoy`` pairing and encrypted radio
channel through Convoy Telepathy (the same mesh kit as blackout posts).  A
report is sealed in an authenticated envelope with the convoy channel key and
can be relayed by members for up to three hops.  Sharing is off by default,
needs explicit consent, needs a paired convoy, and can be turned off at any
time; turning it off drops queued unsent reports and stops relaying peer road
reports.  Telepathy owns the received road packets, dedupe set, outbox and
relay queue so road-report does not keep a second copy.  No internet is used.

The default radio link is a local radio file so tests, a local bridge or a
demo can run several rigs on one machine.  That file holds only encrypted
envelopes, never plain report text.  No real Meshtastic radio has been tested.
Receiving stores each report once and shows the sender, when the report was
observed, when the radio received it, the reporter's confidence, whether the
report is stale under the owner-set limit and whether its time is in the future.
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
)
from .field_sources import source_records
from .field_telepathy import (
    COVERAGE_NOTE,
    MAX_PACKETS,
    Telepathy,
    TelepathyError,
    TelepathyRefused,
)
from .private_state import parse_iso_stamp, utc_stamp

STATE_FILENAME = "roadreport.json"
SCHEMA_VERSION = 2
# Received road reports live in Telepathy's packets list, so they share its
# cap.  RoadReporter still refuses at this cap without trimming stored rows.
MAX_REPORTS = MAX_PACKETS
MAX_OWN = 100
MAX_TEXT = 500
MAX_LOCATION = 160
MAX_SENDER = 80
DEFAULT_STALE_MINUTES = 120

CONDITIONS: Tuple[str, ...] = (
    "dry",
    "wet",
    "snow",
    "ice",
    "flooded",
    "washout",
    "debris",
    "downed_lines",
    "closed",
    "unknown",
)
CONFIDENCE: Tuple[str, ...] = ("low", "medium", "high")

SOURCE_IDS: Tuple[str, ...] = (
    "nws-flood",
    "nws-snow",
    "nws-wind",
    "nws-cold",
    "ready-plan",
)

LIMITS = (
    "Reports are neighbor observations, not verified conditions. OffGrid has "
    "no GPS, traffic feed or live road sensor and cannot promise a route is "
    "safe. Confidence is the reporter's own label. A stale time means the "
    "report may be out of date, and a future time is flagged as a clock "
    "mismatch. Do not stop in a traffic lane or enter flood water to make a "
    "report. Sharing needs a paired convoy and explicit consent, uses "
    "encrypted envelopes on the convoy radio channel, and can be turned off "
    "at any time; turning it off drops queued sends and stops relaying peer "
    "road reports. The sending rig label is "
    "visible in the envelope header while report text is encrypted. The default local radio "
    "file simulates the radio link for tests, a local bridge or a demo. "
    "Coverage depends on radios in range."
)

PRIVACY_NOTE = (
    "Reports, sender labels and share settings stay in local state. Shared "
    "reports travel as encrypted, authenticated convoy envelopes over the "
    "radio mesh; the local radio file holds only envelopes, not plain report "
    "text, and the sending rig label is visible in the envelope header. "
    "No account, cloud service or telemetry is used."
)

SAFETY = safety_block(
    "road_and_trail_reporting",
    why=(
        "Flood water, ice, snow, washouts, debris and downed power lines can "
        "kill or injure people. Stopping in a traffic lane or walking onto a "
        "damaged road or trail to look can put the reporter and others in "
        "danger. A neighbor report can be wrong or out of date."
    ),
    recognize=(
        "Water flowing over a road or trail; a washout, missing pavement or "
        "new crack; ice, deep snow or drifting; downed or low power lines; "
        "fallen trees, rocks or debris; a road closure sign; a report with an "
        "old timestamp or low confidence; a report that conflicts with what "
        "you can see."
    ),
    safe_procedure=(
        "Report from a safe place off the road and away from water, debris and "
        "power lines. Never enter flood water on foot or in a vehicle: turn "
        "around, do not drown. Treat every downed line as energized and stay "
        "far away. Do not drive around barricades. Use the reporter's "
        "confidence and the observed time; a stale or low-confidence report "
        "is a prompt to check with local officials, not proof of danger or "
        "safety. Check official weather and road notices when available."
    ),
    stop_and_get_help=(
        "Call local emergency services for a crash, injury, someone trapped, "
        "a downed power line, fire or fast-moving flood water. Do not stop in "
        "a traffic lane. If you are unsure whether a route is safe, do not "
        "travel it."
    ),
    source_ids=SOURCE_IDS,
)


class RoadReportError(ValueError):
    """A plain-language road report input problem."""


class RoadReportRefused(RoadReportError):
    """An owner action was refused to keep sharing or timing honest."""


def _confidence(value: Any) -> str:
    text = clean(value, 20).lower()
    if text not in CONFIDENCE:
        raise RoadReportError("confidence must be one of: " + ", ".join(CONFIDENCE))
    return text


def _condition(value: Any) -> str:
    text = clean(value, 30).lower().replace("-", "_").replace(" ", "_")
    if text not in CONDITIONS:
        raise RoadReportError("condition must be one of: " + ", ".join(CONDITIONS))
    return text


def _iso_or_now(value: Any, clock: Any = None) -> str:
    text = clean(value, 40)
    if not text:
        return utc_stamp(clock)
    if parse_iso_stamp(text) is None:
        raise RoadReportError("time must be an ISO timestamp such as 2026-12-25T14:00:00Z")
    return text


def _freshness(report: Mapping[str, Any], now: float, stale_minutes: int) -> Tuple[bool, int, bool]:
    """Return (stale, age_minutes, future_time) for one report."""
    observed = parse_iso_stamp(report.get("observed_at"))
    if observed is None:
        return True, -1, False
    delta = now - observed
    if delta < -60:
        return False, 0, True
    age = max(0, int(delta // 60))
    return age > stale_minutes, age, False


class RoadReporter:
    def __init__(
        self,
        root: Any,
        *,
        radio_path: Any = None,
        clock: Any = None,
        transport: Any = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self.telepathy = Telepathy(
            self.root,
            transport=transport,
            radio_path=radio_path,
            clock=clock,
        )

    def _now(self) -> str:
        return utc_stamp(self.clock)

    def _now_seconds(self) -> float:
        parsed = parse_iso_stamp(self._now())
        return parsed if parsed is not None else 0.0

    def _sharing_enabled(self) -> bool:
        try:
            return bool(self.telepathy.shares().get("road", False))
        except (TelepathyError, OSError):
            return False

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") not in (1, SCHEMA_VERSION):
            state = {}
        stale = state.get("stale_minutes")
        try:
            stale_minutes = int(stale) if stale is not None else DEFAULT_STALE_MINUTES
        except (TypeError, ValueError):
            stale_minutes = DEFAULT_STALE_MINUTES
        if stale_minutes < 1 or stale_minutes > 10080:
            stale_minutes = DEFAULT_STALE_MINUTES
        # Version 1 kept a second copy of received reports.  Keep those rows
        # readable, but new received reports live only in Telepathy.
        legacy_raw = state.get("legacy_reports")
        if not isinstance(legacy_raw, list):
            legacy_raw = state.get("reports") if isinstance(state.get("reports"), list) else []
        legacy_reports = [dict(row) for row in legacy_raw if isinstance(row, dict)]
        return {
            "version": SCHEMA_VERSION,
            "share_consent_at": clean(state.get("share_consent_at"), 40),
            "stale_minutes": stale_minutes,
            "own_reports": [dict(row) for row in state.get("own_reports", []) if isinstance(row, dict)]
            if isinstance(state.get("own_reports"), list)
            else [],
            "legacy_reports": legacy_reports,
        }

    def _outbox_road_ids(self) -> set:
        try:
            return {
                str(row.get("message_id") or "")
                for row in self.telepathy.outbox()
                if row.get("kind") == "road" and row.get("message_id")
            }
        except (TelepathyError, OSError):
            return set()

    def _save(self, state: Dict[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, state, error_cls=RoadReportError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "road-report", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def share(self, enabled: bool, *, consent: bool = False) -> Dict[str, Any]:
        state = self._load()
        cleared = 0
        cleared_relay = 0
        relaying = False
        if enabled:
            if consent is not True:
                raise RoadReportRefused(
                    "Turning on road report sharing sends reports to your paired convoy "
                    "over the radio mesh. Add --consent to agree."
                )
            if not self.telepathy.status().get("paired"):
                raise RoadReportRefused(
                    "This rig is not paired. Create or join a convoy first: "
                    "offgrid convoy create NAME"
                )
            try:
                result = self.telepathy.share("road", True, consent=True)
            except TelepathyRefused as exc:
                raise RoadReportRefused(str(exc)) from None
            except TelepathyError as exc:
                raise RoadReportError(str(exc)) from None
            relaying = bool(result.get("relaying"))
            state["share_consent_at"] = self._now()
        else:
            outbox_before = self._outbox_road_ids()
            cleared = sum(
                1
                for row in state["own_reports"]
                if not row.get("sent")
                and row.get("message_id")
                and str(row.get("message_id")) in outbox_before
            )
            try:
                result = self.telepathy.share("road", False)
            except TelepathyError as exc:
                raise RoadReportError(str(exc)) from None
            if self._sharing_enabled():
                raise RoadReportError("road report sharing is still on; try again")
            state["share_consent_at"] = ""
            cleared_relay = int(result.get("dropped_relay") or 0)
            relaying = bool(result.get("relaying"))
            # Queued state is derived from Telepathy's outbox.  Mark reports
            # whose queued rows were dropped so a later flush cannot call them
            # sent.
            for row in state["own_reports"]:
                mid = str(row.get("message_id") or "")
                if not row.get("sent") and mid and mid in outbox_before:
                    row["delivery"] = "dropped"
        self._save(state)
        self._log(
            "decision",
            "Road report sharing " + ("enabled" if enabled else "disabled"),
            f"cleared_queued={cleared} cleared_relay={cleared_relay}",
        )
        return {
            "ok": True,
            "sharing": self._sharing_enabled(),
            "relaying": relaying,
            "share_consent_at": state["share_consent_at"],
            "cleared_queued": cleared,
            "cleared_relay": cleared_relay,
            "privacy_note": PRIVACY_NOTE,
            "coverage_note": COVERAGE_NOTE,
        }

    def set_stale_minutes(self, minutes: Any) -> Dict[str, Any]:
        try:
            value = int(minutes)
        except (TypeError, ValueError):
            raise RoadReportError("stale-minutes must be a whole number") from None
        if value < 1 or value > 10080:
            raise RoadReportError("stale-minutes must be between 1 and 10080 (7 days)")
        state = self._load()
        state["stale_minutes"] = value
        self._save(state)
        return {"ok": True, "stale_minutes": value}

    def report(
        self,
        location: Any,
        condition: Any,
        *,
        confidence: Any = "medium",
        observed_at: Any = "",
        notes: Any = "",
        sender: Any = "",
    ) -> Dict[str, Any]:
        clean_location = clean(location, MAX_LOCATION)
        if not clean_location:
            raise RoadReportError("location cannot be empty")
        cond = _condition(condition)
        conf = _confidence(confidence)
        observed = _iso_or_now(observed_at, self.clock)
        state = self._load()
        if len(state["own_reports"]) >= MAX_OWN:
            raise RoadReportRefused("own report list is full; no reports were deleted")
        clean_notes = clean(notes, MAX_TEXT)
        fields = {
            "location": clean_location,
            "condition": cond,
            "confidence": conf,
            "observed_at": observed,
            "notes": clean_notes,
        }
        sent = False
        queued = False
        message_id = ""
        message = "Saved locally. Sharing is off; nothing was sent."
        sharing_on = self._sharing_enabled()
        if sharing_on:
            try:
                result = self.telepathy.send_raw("road", fields)
            except TelepathyRefused as exc:
                # Refuse at a cap before saving a local row.  Telepathy owns
                # the outbox cap, so a full outbox changes nothing here.
                raise RoadReportRefused(
                    "convoy mesh refused it: " + clean(str(exc), 160)
                ) from None
            except TelepathyError as exc:
                message = "Saved locally. The convoy mesh did not send it: " + clean(str(exc), 160)
            else:
                sent = bool(result.get("sent"))
                queued = bool(result.get("queued"))
                message_id = clean(result.get("message_id"), 80)
                if sent:
                    message = "Sent to the paired convoy mesh."
                elif queued:
                    message = "Radio link unavailable; report saved for a later flush."
                else:
                    message = "Saved locally; the report was not sent."
        known_ids = [row.get("id") for row in state["own_reports"]] + [
            row.get("id") for row in state["legacy_reports"]
        ]
        own_id = message_id or new_id("road", known_ids)
        report = {
            "id": own_id,
            "message_id": message_id,
            "location": clean_location,
            "condition": cond,
            "confidence": conf,
            "observed_at": observed,
            "sent_at": self._now() if sent else "",
            "received_at": "",
            "notes": clean_notes,
            "sender": clean(sender, MAX_SENDER) or "This rig",
            "origin": "own",
            "sent": sent,
            # "queued" is derived from Telepathy's outbox, never trusted from
            # saved road-report state.  "delivery" records only what happened.
            "delivery": "sent" if sent else ("queued" if queued else "local"),
            "stale": False,
            "age_minutes": 0,
            "future": False,
        }
        state["own_reports"].append(report)
        self._save(state)
        self._log(
            "observation",
            "Road or trail report recorded",
            f"{clean_location}: {cond} ({conf})",
            report_id=own_id,
            sent=sent,
            queued=queued,
        )
        view = dict(report)
        view["queued"] = queued
        return {
            "ok": True,
            "report": view,
            "sent": sent,
            "queued": queued,
            "sharing": sharing_on,
            "message": message,
            "limits": LIMITS,
            "coverage_note": COVERAGE_NOTE,
        }

    def flush(self) -> Dict[str, Any]:
        state = self._load()
        if not self._sharing_enabled():
            return {
                "ok": True,
                "sent": 0,
                "failed": 0,
                "dropped": 0,
                "sharing": False,
                "cleared_queued": 0,
                "message": "Sharing is off. Queued reports were not sent.",
            }
        try:
            outbox_before = self._outbox_road_ids()
            outcome = self.telepathy.flush("road")
            remaining = self._outbox_road_ids()
        except TelepathyRefused as exc:
            raise RoadReportRefused(str(exc)) from None
        except TelepathyError as exc:
            raise RoadReportError(str(exc)) from None
        sent_ids = {str(item) for item in (outcome.get("sent_outbox_ids") or [])}
        failed_ids = {str(item) for item in (outcome.get("failed_outbox_ids") or [])}
        sent = 0
        failed = 0
        dropped = 0
        changed = False
        now_text = self._now()
        for row in state["own_reports"]:
            if row.get("sent"):
                continue
            mid = str(row.get("message_id") or "")
            delivery = str(row.get("delivery") or "")
            was_queued = bool(
                mid
                and (
                    mid in outbox_before
                    or delivery == "queued"
                    or row.get("queued") is True
                )
            )
            if not was_queued:
                continue
            if mid and mid in sent_ids:
                row["sent"] = True
                row["sent_at"] = now_text
                row["delivery"] = "sent"
                sent += 1
                changed = True
            elif mid and (mid in remaining or mid in failed_ids):
                if delivery != "queued":
                    row["delivery"] = "queued"
                    changed = True
                failed += 1
            else:
                # Telepathy did not report this id as sent.  A missing outbox
                # row is dropped, never claimed as sent.
                row["delivery"] = "dropped"
                dropped += 1
                changed = True
        if changed:
            self._save(state)
            if sent:
                self._log("action", "Queued road reports flushed", f"sent={sent}")
        return {
            "ok": failed == 0,
            "sent": sent,
            "failed": failed,
            "dropped": dropped,
            "sharing": True,
            "coverage_note": COVERAGE_NOTE,
        }

    def receive(self) -> Dict[str, Any]:
        state = self._load()
        legacy_ids = {
            str(row.get("message_id") or row.get("id") or "")
            for row in state["legacy_reports"]
            if row.get("message_id") or row.get("id")
        }
        # Telepathy owns stored packets and enforces both the total packet cap
        # and this per-kind limit.  It refuses before reading or mutating when
        # either cap is already full, and never trims stored packets.
        limit = max(0, MAX_REPORTS - len(legacy_ids))
        try:
            result = self.telepathy.receive(kind_limits={"road": limit})
        except TelepathyRefused as exc:
            text = str(exc)
            if "packet list is full" in text:
                raise RoadReportRefused(
                    "received report list is full; no reports were deleted"
                ) from None
            raise RoadReportRefused(text) from None
        except TelepathyError as exc:
            raise RoadReportRefused("convoy mesh unavailable: " + clean(str(exc), 160)) from None
        if not result.get("ok"):
            raise RoadReportRefused(
                clean(result.get("error"), 160) or "the radio link is unavailable"
            )
        accepted = [
            packet
            for packet in (result.get("accepted") or [])
            if isinstance(packet, Mapping) and packet.get("kind") == "road"
        ]
        added = 0
        skipped = int(result.get("duplicates") or 0)
        for packet in accepted:
            message_id = clean(packet.get("message_id"), 80)
            if not message_id or message_id in legacy_ids:
                skipped += 1
                continue
            added += 1
        overflow = int(result.get("over_limit") or 0)
        if added:
            self._log("observation", "Received road reports", f"added={added}", added=added)
        message = f"Received {added} new road or trail report(s)."
        if overflow:
            message += (
                f" {overflow} more report(s) were heard but not stored because the list "
                "is full; no reports were deleted."
            )
        return {
            "ok": True,
            "added": added,
            "skipped": skipped,
            "overflow": overflow,
            "relayed": int(result.get("relayed") or 0),
            "queued": int(result.get("queued") or 0),
            "reports": self.board(),
            "message": message,
            "limits": LIMITS,
            "coverage_note": COVERAGE_NOTE,
        }

    def board(self) -> List[Dict[str, Any]]:
        state = self._load()
        rows: List[Dict[str, Any]] = []
        seen_ids: set = set()
        now_seconds = self._now_seconds()
        stale_minutes = int(state["stale_minutes"])
        sharing = self._sharing_enabled()
        outbox_ids = self._outbox_road_ids() if sharing else set()
        now_text = self._now()
        # Legacy version 1 rows stay readable.  New received reports come only
        # from Telepathy's road packets.
        for row in state["legacy_reports"]:
            item = dict(row)
            message_id = str(item.get("message_id") or item.get("id") or "")
            if message_id:
                item["message_id"] = message_id
                item["id"] = str(item.get("id") or message_id)
                if message_id in seen_ids:
                    continue
                seen_ids.add(message_id)
            item.setdefault("origin", "received")
            stale, age, future = _freshness(item, now_seconds, stale_minutes)
            item["stale"] = stale
            item["age_minutes"] = age
            item["future"] = future
            rows.append(item)
        try:
            packets = self.telepathy.packets(kind="road")
        except (TelepathyError, OSError):
            packets = []
        for packet in packets:
            message_id = str(packet.get("message_id") or "")
            if not message_id or message_id in seen_ids:
                continue
            fields = packet.get("fields")
            if not isinstance(fields, Mapping):
                continue
            location = clean(fields.get("location"), MAX_LOCATION)
            cond = clean(fields.get("condition"), 30).lower()
            conf = clean(fields.get("confidence"), 20).lower()
            if not location or cond not in CONDITIONS or conf not in CONFIDENCE:
                continue
            observed = clean(fields.get("observed_at"), 40)
            if parse_iso_stamp(observed) is None:
                observed = clean(packet.get("sent_at"), 40)
            if parse_iso_stamp(observed) is None:
                observed = now_text
            item = {
                "id": message_id,
                "message_id": message_id,
                "location": location,
                "condition": cond,
                "confidence": conf,
                "observed_at": observed,
                "sent_at": clean(packet.get("sent_at"), 40),
                "received_at": clean(packet.get("received_at"), 40) or now_text,
                "notes": clean(fields.get("notes"), MAX_TEXT),
                "sender": clean(packet.get("origin_label"), MAX_SENDER) or "Convoy member",
                "origin": "received",
                "hops": int(packet.get("hops") or 0),
            }
            stale, age, future = _freshness(item, now_seconds, stale_minutes)
            item["stale"] = stale
            item["age_minutes"] = age
            item["future"] = future
            seen_ids.add(message_id)
            rows.append(item)
        for row in state["own_reports"]:
            item = dict(row)
            stale, age, future = _freshness(item, now_seconds, stale_minutes)
            item["stale"] = stale
            item["age_minutes"] = age
            item["future"] = future
            mid = str(item.get("message_id") or "")
            item["queued"] = bool(
                not item.get("sent") and sharing and mid and mid in outbox_ids
            )
            rows.append(item)
        rows.sort(
            key=lambda row: (parse_iso_stamp(row.get("observed_at")) or 0.0, str(row.get("id", ""))),
            reverse=True,
        )
        return rows

    def status(self) -> Dict[str, Any]:
        state = self._load()
        rows = self.board()
        tele = self.telepathy.status()
        shares = tele.get("shares") or {}
        sharing = bool(shares.get("road"))
        relay = tele.get("relay") or {}
        relaying = bool(relay.get("road")) if "road" in relay else sharing
        return {
            "ok": True,
            "paired": bool(tele.get("paired")),
            "rig": tele.get("rig"),
            "convoy": tele.get("convoy"),
            "sharing": sharing,
            "relaying": relaying,
            "relaying_road_reports": relaying,
            "share_consent_at": state["share_consent_at"] if sharing else "",
            "stale_minutes": state["stale_minutes"],
            "report_count": len(rows),
            "stale_count": sum(1 for row in rows if row.get("stale")),
            "future_count": sum(1 for row in rows if row.get("future")),
            "reports": rows,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "coverage_note": COVERAGE_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        if data.get("paired"):
            rig = data.get("rig") or {}
            convoy = data.get("convoy") or {}
            mesh = f"paired as {rig.get('label', 'This rig')} in {convoy.get('name', 'convoy')}"
        else:
            mesh = "not paired (run offgrid convoy create NAME to share)"
        relay_text = "on" if data.get("relaying") else "off"
        if not data.get("sharing"):
            relay_text += " (road sharing is off)"
        lines = [
            "Trail & Road Condition Reporter",
            f"Mesh: {mesh}  Sharing: {'on' if data.get('sharing') else 'off'}  "
            f"Relaying peer road reports: {relay_text}  "
            f"Stale after {data.get('stale_minutes')} min  Reports: {data.get('report_count', 0)}",
        ]
        for row in data.get("reports") or []:
            flags = []
            if row.get("stale"):
                flags.append("STALE")
            if row.get("future"):
                flags.append("FUTURE TIME")
            if row.get("origin") == "own" and row.get("queued"):
                flags.append("QUEUED")
            flags.append(str(row.get("confidence", "")).upper() + " confidence")
            lines.append(
                f"- {row.get('id')}  {row.get('location')}  {row.get('condition')}  "
                f"observed {row.get('observed_at')}  received {row.get('received_at') or '-'}  "
                f"by {row.get('sender')}  [{' / '.join(flags)}]"
            )
        lines.append(str(data.get("limits", LIMITS)))
        lines.append(COVERAGE_NOTE)
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["share", "stale-set", "report", "receive", "flush", "board", "status", "safety", "sources"],
        help="share, stale-set, report, receive, flush, board, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="report location or share on/off")
    parser.add_argument("--on", dest="share_on", action="store_true", help="share: turn sharing on (needs --consent and a paired convoy)")
    parser.add_argument("--off", dest="share_off", action="store_true", help="share: turn sharing off and drop queued sends")
    parser.add_argument("--consent", action="store_true", help="share: agree to share reports on the convoy mesh")
    parser.add_argument("--location", default="", help="report: road or trail location")
    parser.add_argument("--condition", default="unknown", help="report: " + ", ".join(CONDITIONS))
    parser.add_argument("--confidence", default="medium", help="report: " + ", ".join(CONFIDENCE))
    parser.add_argument("--observed-at", dest="observed_at", default="", help="report: ISO observation time (default now UTC)")
    parser.add_argument("--notes", default="", help="report: short note")
    parser.add_argument("--sender", default="", help="report: local label for your own copy (the mesh uses your convoy rig label)")
    parser.add_argument("--stale-minutes", dest="stale_minutes", default="", help="stale-set: minutes before a report is stale")
    parser.add_argument("--radio-path", dest="radio_path", default="", help="local radio file for the simulated radio link (encrypted envelopes)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    reporter = RoadReporter(
        workspace,
        radio_path=getattr(args, "radio_path", "") or None,
    )
    try:
        if action == "share":
            if bool(getattr(args, "share_on", False)) == bool(getattr(args, "share_off", False)):
                fail(
                    "Road Report could not finish",
                    "Use: offgrid road-report share --on --consent | --off",
                    as_json,
                )
                return 2
            result = reporter.share(
                bool(getattr(args, "share_on", False)),
                consent=bool(getattr(args, "consent", False)),
            )
            if as_json:
                print_json(result)
            else:
                line = "Sharing is " + ("on." if result["sharing"] else "off.")
                line += " Relaying peer road reports is " + (
                    "on." if result.get("relaying") else "off."
                )
                print(line)
                print(PRIVACY_NOTE)
                print(COVERAGE_NOTE)
            return 0
        if action == "stale-set":
            result = reporter.set_stale_minutes(getattr(args, "stale_minutes", "") or value)
            if as_json:
                print_json(result)
            else:
                print(f"Reports become stale after {result['stale_minutes']} minutes.")
            return 0
        if action == "report":
            result = reporter.report(
                str(getattr(args, "location", "") or "").strip() or value,
                getattr(args, "condition", "unknown"),
                confidence=getattr(args, "confidence", "medium"),
                observed_at=getattr(args, "observed_at", ""),
                notes=getattr(args, "notes", ""),
                sender=getattr(args, "sender", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["report"]
                print(
                    f"Report {row['id']}  {row['location']}  {row['condition']}  "
                    f"confidence={row['confidence']}  observed={row['observed_at']}"
                )
                print(result["message"])
            return 1 if result.get("queued") or (result.get("sharing") and not result.get("sent")) else 0
        if action == "flush":
            result = reporter.flush()
            if as_json:
                print_json(result)
            elif result.get("message"):
                print(result["message"])
            else:
                line = f"Sent {result['sent']} queued report(s); {result['failed']} failed."
                if result.get("dropped"):
                    line += f" {result['dropped']} queued report(s) were no longer in the mesh outbox and were not sent."
                print(line)
            return 0 if result["failed"] == 0 else 1
        if action in ("receive", "board"):
            result = reporter.receive() if action == "receive" else {"ok": True, "reports": reporter.board()}
            if action == "receive" and not as_json:
                print(result["message"])
            if as_json:
                print_json(result)
            else:
                for row in result.get("reports") or []:
                    if action == "receive" and row.get("origin") != "received":
                        continue
                    flags = []
                    if row.get("stale"):
                        flags.append("STALE")
                    if row.get("future"):
                        flags.append("FUTURE TIME")
                    flags.append(str(row.get("confidence", "")).upper() + " confidence")
                    print(
                        f"{row.get('id')}  {row.get('location')}  {row.get('condition')}  "
                        f"observed={row.get('observed_at')}  received={row.get('received_at') or '-'}  "
                        f"by={row.get('sender')}  [{' / '.join(flags)}]"
                    )
            return 0
        if action == "status":
            data = reporter.status()
            if as_json:
                print_json(data)
            else:
                print(reporter.format_status(data))
            return 0
        if action == "safety":
            block = reporter.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = reporter.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Road Report could not finish", "unknown action", as_json)
        return 2
    except RoadReportError as exc:
        fail(
            "Road Report could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, RoadReportRefused),
        )
        return 1 if isinstance(exc, RoadReportRefused) else 2
    except (TelepathyError, OSError, ValueError) as exc:
        fail("Road Report could not finish", str(exc), as_json)
        return 2


__all__ = [
    "CONDITIONS",
    "CONFIDENCE",
    "LIMITS",
    "PRIVACY_NOTE",
    "RoadReportError",
    "RoadReporter",
    "RoadReportRefused",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "add_arguments",
    "handle_cli",
]
