"""Daily digest: "What did you do while I was gone?"

This reads the local action record written by the Field tools and turns it into
one plain summary for a day.  Each line can be reviewed, accepted or dismissed
with a note, so the record is reviewable, not just readable.

It also shows a short "Drone rounds" list from the local drone log
(``.offgrid/command-center/drone-log.jsonl``) when a drone flew, simulated or
blocked a round that day.  Drone rounds are read-only here; review notes stay
in the Field action record.

The digest reads and writes only local files.  It never sends data anywhere and
never invents an entry that was not recorded.
"""

from __future__ import annotations

import json
import math
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from .field_log import (
    CATEGORIES,
    FieldLogError,
    entries_for_day,
    mark_reviewed,
    record as log_record,
)
from .path_safety import is_link_like
from .private_state import iso_stamp, parse_iso_stamp
from .security_center import redact_secrets

STATE_NOTE = (
    "This digest only shows actions OffGrid actually recorded on this machine."
)

DRONE_LOG_RELATIVE = Path(".offgrid") / "command-center" / "drone-log.jsonl"
MAX_DRONE_ROUNDS = 20
MAX_DRONE_DETAIL = 220
MAX_DRONE_LOG_LINES = 2000
_DRONE_KIND_LABELS = {
    "autofly": "AI auto-fly",
    "autofly_dry_run": "AI auto-fly dry run",
    "autofly_blocked": "AI auto-fly blocked",
    "autofly_failed": "AI auto-fly failed",
    "autofly_adapter": "AI auto-fly adapter",
    "execute_simulated": "Simulated flight",
    "execute_blocked": "Simulated flight blocked",
    "execute_failed": "Simulated flight failed",
    "execute_adapter": "Adapter flight",
}
_DRONE_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")

_lock = threading.Lock()


def _local_offset_minutes(now: float) -> int:
    try:
        offset = datetime.fromtimestamp(now).astimezone().utcoffset()
        if offset is not None:
            return int(offset.total_seconds() // 60)
    except (OSError, OverflowError, ValueError):
        pass
    return int(datetime.now(timezone.utc).astimezone().utcoffset().total_seconds() // 60)


def _plain_line(entry: Mapping[str, Any]) -> str:
    category = str(entry.get("category") or "action")
    source = str(entry.get("source") or "offgrid")
    stamp = str(entry.get("at") or "")
    when = stamp[11:16] + " UTC" if len(stamp) >= 16 else stamp
    review = entry.get("review") if isinstance(entry.get("review"), Mapping) else {}
    status = str(review.get("status") or "unreviewed")
    note = str(review.get("note") or "")
    bits = [f"{when} [{category}] {source}: {entry.get('title', '')}"]
    detail = str(entry.get("detail") or "")
    if detail:
        bits.append(detail)
    bits.append(f"(id {entry.get('id', '')}, {status})")
    if note:
        bits.append(f"note: {note}")
    return " | ".join(bits)


def _clean_drone_text(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = _DRONE_CONTROL_RE.sub(" ", str(value))
    text = " ".join(text.split())
    if not text:
        return ""
    return redact_secrets(text, limit)


def _drone_title(kind: str) -> str:
    label = _DRONE_KIND_LABELS.get(kind)
    if label:
        return label
    if kind.startswith("autofly"):
        return "AI auto-fly"
    if kind.startswith("execute"):
        return "Simulated flight"
    return "Drone round"


def _is_drone_round_kind(kind: str) -> bool:
    return kind in _DRONE_KIND_LABELS or kind.startswith("autofly")


def _drone_rounds(
    workspace: Path, start: float, end: float, *, limit: int = MAX_DRONE_ROUNDS
) -> List[Dict[str, Any]]:
    """Read drone rounds recorded between ``start`` and ``end`` (epoch seconds)."""
    path = workspace / DRONE_LOG_RELATIVE
    try:
        if is_link_like(path) or not path.is_file():
            return []
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    rounds: List[Dict[str, Any]] = []
    for line in raw.splitlines()[-MAX_DRONE_LOG_LINES:]:
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if not isinstance(item, Mapping):
            continue
        kind = str(item.get("kind") or "").strip().lower()[:40]
        if not _is_drone_round_kind(kind):
            continue
        raw_at = item.get("at")
        if isinstance(raw_at, bool) or raw_at is None:
            continue
        try:
            at = float(raw_at)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(at) or at < start or at > end:
            continue
        rounds.append(
            {
                "id": _clean_drone_text(item.get("id"), 48),
                "at": at,
                "at_utc": iso_stamp(at),
                "kind": kind,
                "title": _drone_title(kind),
                "detail": _clean_drone_text(item.get("detail"), MAX_DRONE_DETAIL),
                "ok": bool(item.get("ok")),
                "mission_id": _clean_drone_text(item.get("mission_id"), 80),
                "drone_id": _clean_drone_text(item.get("drone_id"), 80),
            }
        )
    rounds.sort(key=lambda row: row["at"], reverse=True)
    return rounds[: max(1, int(limit))]


def _plain_drone_line(item: Mapping[str, Any]) -> str:
    stamp = str(item.get("at_utc") or "")
    when = stamp[11:16] + " UTC" if len(stamp) >= 16 else stamp
    title = str(item.get("title") or "Drone round")
    detail = str(item.get("detail") or "")
    status = "ok" if item.get("ok") else "failed"
    bits = [f"{when} [drone] {title}" + (f": {detail}" if detail else "")]
    bits.append(status)
    bits.append(f"(id {item.get('id', '')})")
    return " | ".join(bits)


def digest(
    workspace: Any = ".",
    *,
    day: Optional[str] = None,
    tz_offset_minutes: Optional[int] = None,
    now: Optional[float] = None,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Build the reviewable summary for one local calendar day."""
    ws = Path(workspace).expanduser()
    current = float(now if now is not None else (clock() if clock else datetime.now(timezone.utc).timestamp()))
    offset = (
        _local_offset_minutes(current)
        if tz_offset_minutes is None
        else int(tz_offset_minutes)
    )
    try:
        day_data = entries_for_day(ws, day, tz_offset_minutes=offset, now=current)
    except FieldLogError as exc:
        raise
    entries = day_data["entries"]
    counts = {category: 0 for category in CATEGORIES}
    for entry in entries:
        category = str(entry.get("category") or "action")
        counts[category] = counts.get(category, 0) + 1
    unreviewed = [entry for entry in entries if entry["review"]["status"] == "unreviewed"]
    reviewed = [entry for entry in entries if entry["review"]["status"] != "unreviewed"]
    label = day_data["day"]
    start_ts = parse_iso_stamp(day_data.get("start_utc"))
    end_ts = parse_iso_stamp(day_data.get("end_utc"))
    drone_rounds = (
        _drone_rounds(ws, start_ts, end_ts)
        if start_ts is not None and end_ts is not None
        else []
    )
    drone_count = len(drone_rounds)
    drone_part = f"{drone_count} drone " + ("round" if drone_count == 1 else "rounds")
    if not entries and not drone_rounds:
        summary = (
            f"While you were gone on {label}, OffGrid did not record any actions, "
            "alerts or decisions."
        )
    elif not entries:
        summary = f"While you were gone on {label}, OffGrid recorded {drone_part}."
    else:
        parts = []
        for category in CATEGORIES:
            count = counts.get(category, 0)
            if count:
                word = category if count == 1 else category + "s"
                parts.append(f"{count} {word}")
        summary = (
            f"While you were gone on {label}, OffGrid recorded "
            + ", ".join(parts)
            + "."
        )
        if drone_count:
            summary += f" {drone_part} recorded too."
        summary += f" {len(unreviewed)} still need your review."
    return {
        "day": label,
        "tz_offset_minutes": offset,
        "counts": counts,
        "entries": entries,
        "unreviewed": len(unreviewed),
        "reviewed": len(reviewed),
        "summary": summary,
        "lines": [_plain_line(entry) for entry in entries],
        "drone_rounds": drone_rounds,
        "drone_count": drone_count,
        "drone_lines": [_plain_drone_line(item) for item in drone_rounds],
        "note": STATE_NOTE,
        "start_utc": day_data["start_utc"],
        "end_utc": day_data["end_utc"],
    }


def review(
    workspace: Any,
    entry_id: str,
    status: str = "reviewed",
    note: str = "",
    *,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Mark one digest entry reviewed, accepted or dismissed, with a note."""
    ws = Path(workspace).expanduser()
    with _lock:
        return mark_reviewed(ws, entry_id, status, note, clock=clock)


def record_manual(
    workspace: Any,
    title: str,
    *,
    category: str = "action",
    source: str = "person",
    detail: str = "",
    at: Any = None,
) -> Dict[str, Any]:
    """Add a note or decision to today's record so the digest can show it."""
    ws = Path(workspace).expanduser()
    return log_record(ws, category, source, title, detail, at=at)


def format_digest(report: Mapping[str, Any]) -> str:
    lines = [str(report.get("summary") or ""), str(report.get("note") or "")]
    entries = report.get("entries") or []
    if entries:
        lines.append("")
        for line in report.get("lines") or []:
            lines.append("  " + line)
    drone_lines = report.get("drone_lines") or []
    if drone_lines:
        lines.append("")
        lines.append("Drone rounds")
        for line in drone_lines:
            lines.append("  " + line)
    if entries:
        lines.append("")
        lines.append(
            "Review an entry with: offgrid digest review ID --status reviewed --note \"...\""
        )
    return "\n".join(lines).rstrip()


# ---------------------------------------------------------------------------
# CLI hooks
# ---------------------------------------------------------------------------
def add_arguments(parser: Any) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="show",
        choices=["show", "review", "record"],
        help="show: today's digest; review: mark an entry; record: add a note",
    )
    parser.add_argument("target", nargs="?", default="", help="entry id for review")
    parser.add_argument("--day", default="", help="local date, YYYY-MM-DD (default: today)")
    parser.add_argument(
        "--offset-minutes",
        dest="offset_minutes",
        type=int,
        default=None,
        help="local offset from UTC in minutes (default: this computer's offset)",
    )
    parser.add_argument(
        "--status",
        default="reviewed",
        choices=["reviewed", "accepted", "dismissed"],
        help="review: new state of the entry",
    )
    parser.add_argument("--note", default="", help="review or record: short note")
    parser.add_argument(
        "--category",
        default="action",
        choices=list(CATEGORIES),
        help="record: action, alert or decision",
    )
    parser.add_argument("--title", default="", help="record: short title")
    parser.add_argument("--source", default="person", help="record: who did it")
    parser.add_argument("--detail", default="", help="record: extra text")
    parser.add_argument("--json", action="store_true", help="machine-readable output")


def handle_cli(args: Any) -> int:
    import json as _json

    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "show") or "show"
    try:
        if action == "review":
            entry = review(
                workspace, args.target, args.status, getattr(args, "note", "")
            )
            if args.json:
                print(_json.dumps(entry, indent=2, sort_keys=True))
            else:
                print(
                    f"Entry {entry['id']} is now marked {entry['review']['status']}."
                )
            return 0
        if action == "record":
            if not str(args.title or "").strip():
                print("Add a short title with --title \"...\".")
                return 2
            entry = record_manual(
                workspace,
                args.title,
                category=args.category,
                source=args.source,
                detail=args.detail,
            )
            if args.json:
                print(_json.dumps(entry, indent=2, sort_keys=True))
            else:
                print(f"Recorded entry {entry['id']}: {entry['title']}")
            return 0
        report = digest(
            workspace,
            day=args.day or None,
            tz_offset_minutes=getattr(args, "offset_minutes", None),
        )
    except FieldLogError as exc:
        print(f"Digest could not finish: {exc}")
        return 2
    if args.json:
        print(_json.dumps(report, indent=2, sort_keys=True))
    else:
        print(format_digest(report))
    return 0
