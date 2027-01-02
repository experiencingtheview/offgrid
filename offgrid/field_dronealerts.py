"""Read-only alert rows for the drone repeater simulator."""

from __future__ import annotations

from typing import Any, Dict, List

from .field_dronecommon import clock_seconds
from .field_droneprivacy import redact_site_label
from .field_r13common import clean
from .private_state import parse_iso_stamp

CHECKIN_OVERDUE_SECONDS = 24 * 3600


def _format_age(seconds: int) -> str:
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    return f"{hours} h {minutes} min ago"


def checkin_freshness(last_heard_at: Any, now_seconds: float) -> Dict[str, Any]:
    """Return last-heard age, display text and stale flag for one node."""
    heard_seconds = parse_iso_stamp(last_heard_at)
    if heard_seconds is None:
        return {
            "last_heard_at": "",
            "last_heard_age_seconds": None,
            "last_heard_display": "unknown",
            "last_heard_stale": True,
            "stale": True,
        }
    age = max(0, int(now_seconds - heard_seconds))
    stale = age > CHECKIN_OVERDUE_SECONDS
    display = _format_age(age)
    if stale:
        display += " - stale, check the node"
    return {
        "last_heard_at": clean(last_heard_at, 40),
        "last_heard_age_seconds": age,
        "last_heard_display": display,
        "last_heard_stale": stale,
        "stale": stale,
    }


def alert_items(
    state: Dict[str, Any], *, clock: Any = None
) -> List[Dict[str, Any]]:
    """Return open drone alerts with last-heard age. Read-only."""
    now_seconds = clock_seconds(clock)
    runs = state.get("runs") or []
    runs_by_id = {str(row.get("id") or ""): row for row in runs}
    markers = state.get("markers") or []
    open_markers = [row for row in markers if row.get("status") == "open"]
    resolved_ids = set()
    for row in markers:
        if row.get("status") == "open":
            continue
        for key in ("run_id", "deploy_run_id"):
            value = str(row.get(key) or "")
            if value:
                resolved_ids.add(value)
    rows_out: List[Dict[str, Any]] = []
    for marker in open_markers:
        run_id = str(marker.get("run_id") or "")
        ref = runs_by_id.get(run_id) or {}
        last_heard = ref.get("last_checkin_at") or ref.get("created_at") or marker.get("created_at")
        fresh = checkin_freshness(last_heard, now_seconds)
        rows_out.append(
            {
                "source": "drone-repeater",
                "level": "warning",
                "alert_type": "open_retrieval_marker",
                "message": (
                    "Open retrieval marker for a simulated "
                    f"{marker.get('kind')} that landed away from launch at "
                    f"{redact_site_label(marker.get('site_label'))}."
                ),
                "marker_id": marker.get("id", ""),
                "run_id": run_id,
                "deploy_run_id": marker.get("deploy_run_id", ""),
                "site_label": redact_site_label(marker.get("site_label")),
                "kind": marker.get("kind", ""),
                "landed_at": marker.get("landed_at", ""),
                "node_status": marker.get("node_status", ""),
                **fresh,
            }
        )
    for run in runs:
        if run.get("landed_at") in (None, "", "launch"):
            continue
        if run.get("drone_home") is True:
            continue
        run_id = str(run.get("id") or "")
        if run_id in resolved_ids:
            continue
        last_heard = run.get("last_checkin_at") or run.get("created_at")
        fresh = checkin_freshness(last_heard, now_seconds)
        rows_out.append(
            {
                "source": "drone-repeater",
                "level": "warning",
                "alert_type": "drone_landed_away",
                "message": (
                    "Simulated drone landed away from launch at "
                    f"{redact_site_label(run.get('site_label'))}; check the "
                    "retrieval marker and recover it on foot."
                ),
                "run_id": run_id,
                "site_label": redact_site_label(run.get("site_label")),
                "kind": run.get("kind", ""),
                "landed_at": run.get("landed_at", ""),
                "node_status": run.get("node_status", ""),
                **fresh,
            }
        )
    for run in runs:
        if run.get("kind") != "deploy" or run.get("released") is not True:
            continue
        status = str(run.get("node_status") or "")
        if status not in ("deployed", "checked_in", "checkin_missed"):
            continue
        last_heard = run.get("last_checkin_at") or run.get("created_at")
        fresh = checkin_freshness(last_heard, now_seconds)
        if status == "checkin_missed":
            rows_out.append(
                {
                    "source": "drone-repeater",
                    "level": "warning",
                    "alert_type": "checkin_missed",
                    "message": (
                        "Simulated node check-in was missed at "
                        f"{redact_site_label(run.get('site_label'))}; a missed "
                        "check-in does not prove the node failed."
                    ),
                    "run_id": run.get("id", ""),
                    "site_label": redact_site_label(run.get("site_label")),
                    "node_status": status,
                    "last_checkin_missed_at": run.get("last_checkin_missed_at", ""),
                    **fresh,
                }
            )
        elif fresh["last_heard_stale"]:
            rows_out.append(
                {
                    "source": "drone-repeater",
                    "level": "warning",
                    "alert_type": "checkin_overdue",
                    "message": (
                        "Simulated node check-in is overdue at "
                        f"{redact_site_label(run.get('site_label'))}; last "
                        f"heard {fresh['last_heard_display']}."
                    ),
                    "run_id": run.get("id", ""),
                    "site_label": redact_site_label(run.get("site_label")),
                    "node_status": status,
                    **fresh,
                }
            )
    return rows_out
