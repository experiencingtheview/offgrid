"""Field Alerts: one local, read-only view of open Round 11 field alerts.

This view gathers open items that other local tools already saved:

* open ice and snow load alerts that were not acknowledged;
* open battery thermal or failure alerts that were not acknowledged;
* stale road or trail reports;
* road reports still queued for the mesh or failed by the radio link;
* open drone retrieval markers, simulated drones that landed away from launch,
  and overdue or missed simulated node check-ins with last-heard age.

It is a viewing aid only.  It does not read sensors, send radio messages,
acknowledge alerts, change records, use network services or replace the source
tools.  No account, cloud service or telemetry is used.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

from . import (
    field_batterywatch,
    field_dronerepeater,
    field_iceload,
    field_roadreport,
)
from .field_p5common import (
    clean,
    fail,
    print_json,
    safety_block,
    safety_lines,
    stamp,
)
from .field_sources import source_records
from .field_telepathy import TelepathyError

SOURCE_IDS: Tuple[str, ...] = tuple(
    dict.fromkeys(
        tuple(field_iceload.SOURCE_IDS)
        + tuple(field_batterywatch.SOURCE_IDS)
        + tuple(field_roadreport.SOURCE_IDS)
        + tuple(field_dronerepeater.SOURCE_IDS)
    )
)

LIMITS = (
    "This is a local read-only view of records the owner already saved. It is "
    "not a sensor, alarm, fire watch, road service, drone service or emergency "
    "service. It does not send, acknowledge, clear or change any record. A "
    "queued or failed road send was not delivered. A stale report or an old "
    "last-heard time may be out of date. A missed drone check-in does not prove "
    "the node failed, and a retrieval marker needs a person on foot. An empty "
    "list does not prove a roof, battery, road or simulated drone is safe. "
    "Check the source tool, the real conditions and official guidance before "
    "decisions."
)

PRIVACY_NOTE = (
    "Alert names, battery details, road locations, report notes and drone site "
    "labels stay on this machine; drone site labels are redacted in this "
    "summary. No account, cloud service, telemetry, network request or "
    "automatic upload is used."
)

SAFETY = safety_block(
    "field_alerts_review",
    why=(
        "Open alerts point to hazards that can hurt people: roof snow load, "
        "battery thermal failure, unsafe roads and undelivered reports. A "
        "summary can be incomplete or old, and one glance does not make a "
        "hazard safe."
    ),
    recognize=(
        "A critical ice-load alert, a battery alert for heat, swelling, smoke, "
        "hissing or odor, a stale or low-confidence road report, a road send "
        "marked queued or failed, an open drone retrieval marker, a simulated "
        "drone that landed away from launch, a missed or overdue simulated node "
        "check-in with a stale last-heard time, or a warning that a source file "
        "could not be read."
    ),
    safe_procedure=(
        "Read each open item and open its source tool for the full record and "
        "stop lines. A queued or failed road send means neighbors did not get "
        "it. A stale road report is a prompt to check official road and "
        "weather notices, not proof that a route is safe. Keep people away "
        "from roof hazards, damaged batteries and unsafe roads. For a drone "
        "retrieval marker, recover the simulated drone and node on foot and "
        "resolve the marker only after a person confirms recovery. This view "
        "never sends, acknowledges or changes anything."
    ),
    stop_and_get_help=(
        "For fire, smoke, sparks, a hot, swollen, hissing or smoking battery, "
        "a shock, downed power lines, fast-moving flood water, chest pain, "
        "trouble breathing, severe bleeding or immediate danger, keep people "
        "away and call local emergency services now. Do not enter flood water "
        "or approach a damaged roof or battery."
    ),
    source_ids=SOURCE_IDS,
)


class FieldAlertsError(ValueError):
    """A plain-language field alerts view problem."""


def _level(value: Any, default: str = "warning") -> str:
    text = clean(value, 20).lower()
    if text in ("critical", "warning", "info"):
        return text
    return default


def _alert(
    *,
    source: str,
    level: str,
    message: str,
    stop_and_get_help: str,
    **extra: Any,
) -> Dict[str, Any]:
    row: Dict[str, Any] = {
        "source": source,
        "level": _level(level),
        "message": clean(message, 500),
        "stop_and_get_help": clean(stop_and_get_help, 600),
    }
    row.update(extra)
    return row


class FieldAlerts:
    """Read-only view of open local field alerts across Round 11 tools."""

    def __init__(
        self,
        root: Any,
        *,
        radio_path: Any = None,
        clock: Any = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.radio_path = (
            Path(radio_path).expanduser()
            if radio_path not in (None, "")
            else None
        )
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _ice_alerts(self) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        monitor = field_iceload.IceLoadMonitor(self.root, clock=self.clock)
        for site in monitor.list_sites():
            site_id = clean(site.get("id"), 60)
            site_name = clean(site.get("name"), field_iceload.MAX_NAME)
            for alert in site.get("unresolved_alerts") or []:
                if not isinstance(alert, Mapping):
                    continue
                kind = clean(alert.get("type"), 60)
                level = "critical" if str(alert.get("level")) == "critical" else "warning"
                rows.append(
                    _alert(
                        source="ice-load",
                        level=level,
                        message=f"{site_name or site_id}: {clean(alert.get('message'), 400)}",
                        stop_and_get_help=field_iceload.SAFETY["stop_and_get_help"],
                        site_id=site_id,
                        site_name=site_name,
                        reading_id=clean(alert.get("reading_id"), 60),
                        at=clean(alert.get("at"), 40),
                        alert_type=kind,
                    )
                )
        return rows

    def _battery_alerts(self) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        watch = field_batterywatch.BatteryFireWatch(self.root, clock=self.clock)
        for pack in watch.list_packs():
            count = int(pack.get("unresolved_alert_count") or 0)
            if count <= 0 and not pack.get("has_critical"):
                continue
            pack_id = clean(pack.get("id"), 60)
            pack_name = clean(pack.get("name"), field_batterywatch.MAX_NAME)
            latest = pack.get("latest") if isinstance(pack.get("latest"), Mapping) else {}
            detail = f"{pack_name or pack_id}: {count} open battery alert(s)."
            if latest:
                detail += (
                    f" Latest reading {latest.get('temp_c')} C, "
                    f"event {clean(latest.get('event'), 30) or 'none'}."
                )
            rows.append(
                _alert(
                    source="battery-watch",
                    level="critical" if pack.get("has_critical") else "warning",
                    message=detail,
                    stop_and_get_help=field_batterywatch.SAFETY["stop_and_get_help"],
                    pack_id=pack_id,
                    pack_name=pack_name,
                    unresolved_alert_count=count,
                    reading_id=clean(latest.get("id"), 60) if latest else "",
                    at=clean(latest.get("at"), 40) if latest else "",
                    alert_type="battery_alert",
                )
            )
        return rows

    def _road_alerts(self) -> Tuple[List[Dict[str, Any]], bool, str]:
        rows: List[Dict[str, Any]] = []
        reporter = field_roadreport.RoadReporter(
            self.root,
            radio_path=self.radio_path,
            clock=self.clock,
        )
        try:
            data = reporter.status()
        except (field_roadreport.RoadReportError, TelepathyError, OSError, ValueError) as exc:
            return rows, False, clean(str(exc), 200) or "road report status could not be read"
        sharing = bool(data.get("sharing"))
        stop_line = field_roadreport.SAFETY["stop_and_get_help"]
        for row in data.get("reports") or []:
            if not isinstance(row, Mapping) or not row.get("stale"):
                continue
            report_id = clean(row.get("id"), 80)
            location = clean(row.get("location"), field_roadreport.MAX_LOCATION)
            condition = clean(row.get("condition"), 30)
            sender = clean(row.get("sender"), field_roadreport.MAX_SENDER)
            age = row.get("age_minutes")
            rows.append(
                _alert(
                    source="road-report",
                    level="warning",
                    message=(
                        f"Stale road report: {location} is {condition}. "
                        f"Observed {clean(row.get('observed_at'), 40)} by {sender or 'unknown'}"
                        + (f" ({age} min old)." if isinstance(age, int) and age >= 0 else ".")
                    ),
                    stop_and_get_help=stop_line,
                    report_id=report_id,
                    alert_type="stale_report",
                    location=location,
                    condition=condition,
                    observed_at=clean(row.get("observed_at"), 40),
                    age_minutes=age if isinstance(age, int) else None,
                    origin=clean(row.get("origin"), 20),
                )
            )
        try:
            outbox = reporter.telepathy.outbox()
        except (TelepathyError, OSError):
            outbox = []
        for row in outbox:
            if not isinstance(row, Mapping) or row.get("kind") != "road":
                continue
            message_id = clean(row.get("message_id"), 80)
            error = clean(row.get("error"), 200)
            fields = row.get("fields") if isinstance(row.get("fields"), Mapping) else {}
            location = clean(fields.get("location"), field_roadreport.MAX_LOCATION)
            condition = clean(fields.get("condition"), 30)
            failed = bool(error)
            label = "failed" if failed else "queued"
            detail = f"Road report send {label}: {location} is {condition}."
            if error:
                detail += f" Radio error: {error}."
            rows.append(
                _alert(
                    source="road-report",
                    level="warning",
                    message=detail,
                    stop_and_get_help=stop_line,
                    report_id=message_id,
                    message_id=message_id,
                    alert_type="road_send_failed" if failed else "road_send_queued",
                    queued=True,
                    failed=failed,
                    error=error,
                    location=location,
                    condition=condition,
                    created_at=clean(row.get("created_at"), 40),
                )
            )
        return rows, sharing, ""

    def _drone_alerts(self) -> Tuple[List[Dict[str, Any]], str]:
        state_path = (
            self.root
            / ".offgrid"
            / "field"
            / field_dronerepeater.STATE_FILENAME
        )
        try:
            if not state_path.exists():
                return [], ""
        except OSError as exc:
            return [], clean(str(exc), 200) or "drone-repeater state could not be read"
        simulator = field_dronerepeater.DroneRepeaterSimulator(
            self.root, clock=self.clock
        )
        try:
            items = simulator.alert_items()
        except (
            field_dronerepeater.DroneRepeaterError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
        ) as exc:
            return [], clean(str(exc), 200) or "drone-repeater alerts could not be read"
        stop_line = field_dronerepeater.SAFETY["stop_and_get_help"]
        rows_out: List[Dict[str, Any]] = []
        for item in items:
            extra = {
                key: value
                for key, value in item.items()
                if key not in ("source", "level", "message")
            }
            rows_out.append(
                _alert(
                    source="drone-repeater",
                    level=item.get("level", "warning"),
                    message=item.get("message", ""),
                    stop_and_get_help=stop_line,
                    **extra,
                )
            )
        return rows_out, ""

    def status(self) -> Dict[str, Any]:
        alerts: List[Dict[str, Any]] = []
        errors: List[str] = []
        road_sharing = False
        for label, reader in (
            ("ice-load", self._ice_alerts),
            ("battery-watch", self._battery_alerts),
        ):
            try:
                alerts.extend(reader())
            except (OSError, ValueError, KeyError, TypeError) as exc:
                errors.append(f"{label}: " + (clean(str(exc), 160) or "could not be read"))
        try:
            road_alerts, road_sharing, road_error = self._road_alerts()
            alerts.extend(road_alerts)
            if road_error:
                errors.append("road-report: " + road_error)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            errors.append("road-report: " + (clean(str(exc), 160) or "could not be read"))
        try:
            drone_alerts, drone_error = self._drone_alerts()
            alerts.extend(drone_alerts)
            if drone_error:
                errors.append("drone-repeater: " + drone_error)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            errors.append("drone-repeater: " + (clean(str(exc), 160) or "could not be read"))
        order = {"critical": 0, "warning": 1, "info": 2}
        alerts.sort(key=lambda row: (order.get(row.get("level"), 9), row.get("source", ""), row.get("message", "")))
        by_source = {"ice-load": 0, "battery-watch": 0, "road-report": 0, "drone-repeater": 0}
        for row in alerts:
            source = str(row.get("source") or "")
            if source in by_source:
                by_source[source] += 1
        return {
            "ok": True,
            "generated_at": self._now(),
            "read_only": True,
            "hardware_control": False,
            "no_cloud": True,
            "alerts": alerts,
            "total_count": len(alerts),
            "critical_count": sum(1 for row in alerts if row.get("level") == "critical"),
            "warning_count": sum(1 for row in alerts if row.get("level") == "warning"),
            "info_count": sum(1 for row in alerts if row.get("level") == "info"),
            "by_source": by_source,
            "road_sharing": road_sharing,
            "errors": errors,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = ["Field Alerts (local read-only view)"]
        lines.append(
            f"Open alerts: {data.get('total_count', 0)}  "
            f"Critical: {data.get('critical_count', 0)}  "
            f"Road sharing: {'on' if data.get('road_sharing') else 'off'}"
        )
        for error in data.get("errors") or []:
            lines.append("Could not read " + str(error))
        alerts = data.get("alerts") or []
        if not alerts:
            lines.append("No open field alerts were found in the saved local records.")
        for row in alerts:
            lines.append(
                f"- [{str(row.get('level', '')).upper()}] {row.get('source', '')}: "
                f"{row.get('message', '')}"
            )
            if row.get("stop_and_get_help"):
                lines.append("  Stop and get help: " + str(row["stop_and_get_help"]))
        lines.append(str(data.get("limits", LIMITS)))
        lines.append("Read-only: yes. Hardware control: no. No alert was changed.")
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["status", "safety", "sources"],
        help="status, safety or sources (default: status)",
    )
    parser.add_argument(
        "--radio-path",
        dest="radio_path",
        default="",
        help="local radio file for checking queued road reports (optional)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    # Read-only view: do not create folders or state on disk.
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    view = FieldAlerts(
        workspace,
        radio_path=getattr(args, "radio_path", "") or None,
    )
    try:
        if action == "safety":
            block = view.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = view.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        if action == "status":
            data = view.status()
            if as_json:
                print_json(data)
            else:
                print(view.format_status(data))
            return 0
        fail("Field Alerts could not finish", "unknown action", as_json)
        return 2
    except FieldAlertsError as exc:
        fail("Field Alerts could not finish", str(exc), as_json)
        return 2
    except (OSError, ValueError, KeyError, TypeError) as exc:
        fail("Field Alerts could not finish", clean(str(exc), 200), as_json)
        return 2


__all__ = [
    "FieldAlerts",
    "FieldAlertsError",
    "LIMITS",
    "PRIVACY_NOTE",
    "SAFETY",
    "SOURCE_IDS",
    "add_arguments",
    "handle_cli",
]
