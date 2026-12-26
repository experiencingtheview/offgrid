"""Daily digest: "What did you do while I was gone?"

This reads the local action record written by the Field tools and turns it into
one plain summary for a day.  Each line can be reviewed, accepted or dismissed
with a note, so the record is reviewable, not just readable.

The digest reads and writes only local files.  It never sends data anywhere and
never invents an entry that was not recorded.
"""

from __future__ import annotations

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

STATE_NOTE = (
    "This digest only shows actions OffGrid actually recorded on this machine."
)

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
    if not entries:
        summary = (
            f"While you were gone on {label}, OffGrid did not record any actions, "
            "alerts or decisions."
        )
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
