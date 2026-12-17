"""Plain-language home screen, place setup and local evidence ledger commands.

These functions live apart from the main CLI dispatch so `offgrid/cli.py`
stays readable. Most actions use local files and SQLite only. Two explicit
actions reach hardware or the local network: `offgrid home camera watch`
captures from a local camera through a locally installed ffmpeg, and
`offgrid home pair serve` serves a LAN-only pairing API and page until you
stop it. Neither runs by itself, and nothing here turns on a camera, drone,
microphone or controller, or shares anything unless you ask.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .homestead import (
    MODULES,
    PROFILES,
    PROFILE_KEYS,
    READY,
    build_plan,
    describe_plan,
    load_plan,
    save_plan,
)
from .ui import UI


def _home_plan_path(config: Any, workspace: Any) -> Path:
    raw = getattr(config, "home_file", ".offgrid/home.json") or ".offgrid/home.json"
    return Path(workspace.root) / raw


def _notices_path(config: Any, workspace: Any) -> Path:
    from .notices import notices_path

    return notices_path(workspace.root, config)


def _evidence_dir(config: Any, workspace: Any) -> Path:
    raw = getattr(config, "evidence_dir", ".offgrid/evidence") or ".offgrid/evidence"
    return Path(workspace.root) / raw


def _evidence_defaults(config: Any, plan: Any = None) -> Any:
    """New-ledger limits: the saved place plan if there is one, else config."""
    from .evidence import DEFAULT_MAX_AGE_DAYS, DEFAULT_MAX_BYTES

    sharing = bool(getattr(config, "evidence_sharing", False))
    if plan is not None:
        try:
            gb = int(getattr(plan, "footage_cycle_gb", 0) or 0)
            plan_days = float(getattr(plan, "footage_keep_days", 0) or 0)
        except (TypeError, ValueError):
            gb, plan_days = 0, 0.0
        if gb > 0 and math.isfinite(plan_days) and plan_days > 0:
            return gb * 1024 * 1024 * 1024, plan_days, sharing
    try:
        mb = float(getattr(config, "evidence_max_mb", DEFAULT_MAX_BYTES / (1024 * 1024)))
    except (TypeError, ValueError):
        mb = DEFAULT_MAX_BYTES / (1024 * 1024)
    if not math.isfinite(mb) or mb <= 0:
        mb = DEFAULT_MAX_BYTES / (1024 * 1024)
    try:
        days = float(getattr(config, "evidence_max_age_days", DEFAULT_MAX_AGE_DAYS))
    except (TypeError, ValueError):
        days = DEFAULT_MAX_AGE_DAYS
    if not math.isfinite(days) or days <= 0:
        days = DEFAULT_MAX_AGE_DAYS
    max_bytes = max(1, int(round(mb * 1024 * 1024)))
    return max_bytes, days, sharing


def _open_ledger(config: Any, workspace: Any, create: bool = True) -> Any:
    """Open the ledger without overwriting limits already stored in it."""
    from .evidence import EvidenceLedger, ledger_db_path

    directory = _evidence_dir(config, workspace)
    exists = ledger_db_path(directory).is_file()
    if not exists:
        if not create:
            return None
        plan = load_plan(_home_plan_path(config, workspace))
        max_bytes, max_age_days, sharing = _evidence_defaults(config, plan)
        return EvidenceLedger(
            directory,
            max_bytes=max_bytes,
            max_age_days=max_age_days,
            sharing_enabled=sharing,
        )
    return EvidenceLedger(directory)


def _cycle_existing_ledger(config: Any, workspace: Any) -> None:
    """Cycle an existing ledger on any OffGrid use; never creates one."""
    try:
        ledger = _open_ledger(config, workspace, create=False)
        if ledger is not None:
            ledger.close()
    except Exception:
        pass


def _apply_plan_limits(config: Any, workspace: Any, plan: Any) -> Optional[Dict[str, Any]]:
    """Copy the plan's footage limits into an existing ledger."""
    from .evidence import ledger_db_path

    if not ledger_db_path(_evidence_dir(config, workspace)).is_file():
        return None
    ledger = _open_ledger(config, workspace, create=True)
    try:
        return ledger.configure(
            max_bytes=int(plan.footage_cycle_gb) * 1024 * 1024 * 1024,
            max_age_days=float(plan.footage_keep_days),
        )
    finally:
        ledger.close()


def _home_snapshot(config: Any, workspace: Any) -> Dict[str, Any]:
    """Local, side-effect-light facts for the plain home dashboard."""
    root = Path(workspace.root)
    plan_path = _home_plan_path(config, workspace)
    plan = load_plan(plan_path)
    memory_counts = {"accepted": 0, "pending": 0, "quarantined": 0, "rejected": 0}
    memory_path = root / getattr(config, "memory_dir", ".offgrid") / "memory.db"
    if memory_path.is_file():
        try:
            from .memory import MemoryStore

            store = MemoryStore(memory_path)
            try:
                stats = store.stats()
            finally:
                store.close()
            memory_counts = {
                "accepted": int(stats.get("total", 0) or 0),
                "pending": int(stats.get("pending", 0) or 0),
                "quarantined": int(stats.get("quarantined", 0) or 0),
                "rejected": int(stats.get("rejected", 0) or 0),
            }
        except Exception:
            pass
    library_files = 0
    library_root = root / (getattr(config, "library_dir", "offgrid-library") or "offgrid-library")
    if library_root.is_dir():
        try:
            from .library import Library

            library_files = len(Library(library_root).downloaded())
        except Exception:
            library_files = 0
    hub_peers = 0
    try:
        from .hub import hub_peer_count

        hub_peers = int(hub_peer_count(config))
    except Exception:
        hub_peers = 0
    ledger_status: Dict[str, Any]
    ledger_error = ""
    try:
        from .evidence import empty_status

        ledger = _open_ledger(config, workspace, create=False)
        if ledger is None:
            max_bytes, max_age_days, sharing = _evidence_defaults(config, plan)
            ledger_status = empty_status(
                max_bytes=max_bytes,
                max_age_days=max_age_days,
                sharing_enabled=sharing,
                directory=_evidence_dir(config, workspace),
            )
        else:
            try:
                ledger_status = ledger.status()
            finally:
                ledger.close()
    except Exception as exc:
        ledger_error = str(exc)
        try:
            from .evidence import empty_status

            max_bytes, max_age_days, sharing = _evidence_defaults(config, plan)
            ledger_status = empty_status(
                max_bytes=max_bytes,
                max_age_days=max_age_days,
                sharing_enabled=sharing,
                directory=_evidence_dir(config, workspace),
            )
        except Exception:
            ledger_status = {}
    notices_info: Dict[str, Any] = {"unread": 0, "recent": [], "error": ""}
    try:
        from .notices import NoticeBoard

        board = NoticeBoard(_notices_path(config, workspace))
        notices_info = {
            "unread": board.unread_count(),
            "recent": board.list(include_read=False, limit=3),
            "error": "",
        }
    except Exception as exc:
        notices_info["error"] = str(exc)
    security_info: Dict[str, Any] = {
        "state_ok": True,
        "state_error": "",
        "generation": 0,
        "rotation_count": 0,
        "rotated_iso": "",
        "locked_down": False,
        "lockdown_reason": "",
        "blocked_count": 0,
        "decoys_active": 0,
        "decoys_retired": 0,
        "restart_required": False,
    }
    try:
        from .keyrotation import SecurityGuard

        security_info = SecurityGuard(config).summary()
    except Exception as exc:
        security_info["state_ok"] = False
        security_info["state_error"] = str(exc)
        security_info["locked_down"] = True
        security_info["lockdown_reason"] = "security state is unreadable; failing closed"
    pairing_info: Dict[str, Any] = {
        "state_ok": True,
        "devices": 0,
        "pending_codes": 0,
        "dictation": 0,
        "footage_sharing": False,
        "note": "",
    }
    try:
        from .pairing import PairingService

        pairing_info = PairingService(config, workspace=workspace).status()
    except Exception as exc:
        pairing_info = {
            "state_ok": False,
            "error": str(exc),
            "devices": 0,
            "pending_codes": 0,
            "dictation": 0,
            "footage_sharing": False,
            "note": "",
        }
    voice_info: Dict[str, Any] = {
        "enabled": bool(getattr(config, "voice_call", False)),
        "wake_word": getattr(config, "wake_word", "hey offgrid") or "hey offgrid",
        "hardware_validated": False,
        "recorded_calls": 0,
        "state_ok": True,
    }
    try:
        from .voice_call import voice_call_status

        voice_info = voice_call_status(config)
        voice_info["state_ok"] = True
    except Exception as exc:
        voice_info = {
            "enabled": bool(getattr(config, "voice_call", False)),
            "wake_word": getattr(config, "wake_word", "hey offgrid") or "hey offgrid",
            "hardware_validated": False,
            "recorded_calls": 0,
            "state_ok": False,
            "error": str(exc),
        }
    return {
        "plan": plan,
        "plan_path": plan_path,
        "memory": memory_counts,
        "library_files": library_files,
        "library_root": library_root,
        "hub_peers": hub_peers,
        "ledger": ledger_status,
        "ledger_error": ledger_error,
        "notices": notices_info,
        "security": security_info,
        "pairing": pairing_info,
        "voice_call": voice_info,
    }


def _home_dashboard_lines(
    config: Any, workspace: Any, snapshot: Optional[Dict[str, Any]] = None
) -> List[str]:
    snapshot = snapshot if snapshot is not None else _home_snapshot(config, workspace)
    plan = snapshot["plan"]
    counts = snapshot["memory"]
    ledger = snapshot.get("ledger") or {}
    notice_info = snapshot.get("notices") or {}
    security_info = snapshot.get("security") or {}
    pairing_info = snapshot.get("pairing") or {}
    voice_info = snapshot.get("voice_call") or {}
    notice_unread = int(notice_info.get("unread") or 0)
    lines: List[str] = []
    if plan is None:
        lines.extend(
            [
                "OffGrid home: not set up yet",
                "Choose the kind of place. Setup only saves a plan; it turns nothing on.",
                '  offgrid home setup --profile room --name "My room"',
                "Place types: "
                + ", ".join(f"{key} = {PROFILES[key].label}" for key in PROFILE_KEYS),
            ]
        )
    else:
        lines.extend(describe_plan(plan))
    lines.extend(
        [
            "",
            "What is here now:",
            f"  offline library: {snapshot['library_files']} document(s)",
            f"  memory: {counts['accepted']} accepted, {counts['pending']} pending, "
            f"{counts['quarantined']} quarantined",
            f"  linked friends: {snapshot['hub_peers']}",
            f"  paired devices: {pairing_info.get('devices', 0)}  |  pending codes: "
            f"{pairing_info.get('pending_codes', 0)}  |  dictation waiting: {pairing_info.get('dictation', 0)}",
            f"  voice call: {'on' if voice_info.get('enabled') else 'off (opt-in)'}  |  wake word: "
            f"\"{voice_info.get('wake_word', 'hey offgrid')}\"  |  recorded calls: "
            f"{voice_info.get('recorded_calls', 0)} (simulated backend ready; real mic needs hardware validation)",
            "  companion style: "
            + ("on for chat" if getattr(config, "companion", True) else "off"),
            f"  notices: {notice_unread} unread (local only)",
            "  keys: generation "
            + str(security_info.get("generation", 0))
            + "  |  rotations: "
            + str(security_info.get("rotation_count", 0))
            + "  |  decoys armed: "
            + str(security_info.get("decoys_active", 0))
            + "  |  lockdown: "
            + ("ON" if security_info.get("locked_down") else "off"),
            "",
            "Evidence ledger:",
            f"  incidents: {ledger.get('incidents', 0)}  |  saved clips: "
            f"{ledger.get('saved_clips', 0)}  |  disk used: {ledger.get('disk_used_text', '0 byte(s)')}",
            "  oldest kept clip: "
            + (str(ledger.get("oldest_kept_iso") or "none")),
            "  limits: " + str(ledger.get("limit_note", "")),
            "  sharing: "
            + (
                "opt-in ON for this system (each share still needs an explicit request)"
                if ledger.get("sharing_enabled")
                else "off by default (explicit opt-in required)"
            ),
            "  note: " + str(ledger.get("note", "")),
        ]
    )
    if snapshot.get("ledger_error"):
        lines.append("  ledger warning: " + str(snapshot["ledger_error"]))
    if pairing_info.get("error"):
        lines.append("  pairing warning: " + str(pairing_info["error"]))
    if security_info.get("locked_down"):
        reason = str(security_info.get("lockdown_reason") or "security state unreadable")
        lines.append("  SECURITY LOCKDOWN: " + reason)
    if notice_unread:
        lines.append("  Recent unread notices:")
        for notice in (notice_info.get("recent") or [])[:3]:
            when = _one_line(notice.get("created_iso"), 20).replace("T", " ")
            title = _one_line(notice.get("title"), 100)
            kind = _one_line(notice.get("kind"), 30)
            suffix = f" ({when})" if when else ""
            lines.append(
                f"    - [{kind}] #{_one_line(notice.get('id'), 40)} {title}{suffix}"
            )
    lines.extend(["", "Next steps:"])
    if security_info.get("locked_down"):
        lines.append(
            "  - security lockdown is active: offgrid security status ; then offgrid security unlock"
        )
    if plan is None:
        lines.append("  - set up this place: offgrid home setup")
    if snapshot["library_files"] == 0:
        targets = " ".join(plan.library_targets) if plan is not None else "survival coding"
        lines.append(
            f"  - add offline references: python3 scripts/fetch_library.py --get {targets}"
        )
        lines.append("  - add built-in starter guides offline: offgrid library guides --install")
    if counts["pending"]:
        lines.append("  - review new lessons: offgrid memory review")
    if counts["quarantined"]:
        lines.append("  - inspect flagged lessons: offgrid memory quarantine")
    if snapshot["hub_peers"] == 0:
        lines.append("  - link a friend or village (optional): offgrid hub invite NAME --url URL")
    if not ledger.get("incidents"):
        lines.append(
            '  - record an incident from any feed: offgrid home record SOURCE KIND "what happened" [--clip PATH]'
        )
    if notice_unread:
        lines.append("  - read local notices: offgrid home notices")
    lines.append("  - new here? take the guided tour: offgrid home welcome")
    lines.append("  - show the quickstart guide: offgrid home guide")
    lines.append("  - pair a phone or laptop: offgrid home pair code \"My phone\"")
    lines.append("  - talk with OffGrid: offgrid chat    simple menu: offgrid home menu")
    return lines


def _home_notice_lines(notice: Dict[str, Any]) -> List[str]:
    state = "read" if notice.get("read") else "unread"
    when = str(notice.get("created_iso") or notice.get("created") or "?")
    lines = [
        f"#{_one_line(notice.get('id'), 60)}  [{state}]  "
        f"{_one_line(notice.get('kind'), 40)}  at {when}"
    ]
    lines.append("  " + _one_line(notice.get("title"), 200))
    detail = str(notice.get("detail") or "")
    if detail:
        detail_lines = detail.splitlines()[:6]
        lines.extend("  " + _one_line(line, 300) for line in detail_lines)
        if len(detail.splitlines()) > len(detail_lines):
            lines.append("  ... (detail shortened)")
    if notice.get("source"):
        lines.append("  source: " + _one_line(notice.get("source"), 80))
    return lines


def _home_notices_command(
    config: Any,
    ui: UI,
    workspace: Any,
    terms: List[str],
    as_json: bool,
) -> int:
    from .notices import NoticeBoard

    board = NoticeBoard(_notices_path(config, workspace))
    mode = terms[0].strip().lower() if terms else ""
    if mode in ("ack", "read"):
        if len(terms) < 2:
            ui.error("usage: offgrid home notices ack ID")
            return 2
        notice = board.ack(terms[1])
        if notice is None:
            ui.error(f"no notice with id {terms[1]}")
            return 2
        unread = board.unread_count()
        if as_json:
            print(json.dumps({"acked": notice, "unread": unread}, indent=2))
        else:
            print(
                f"acknowledged notice {notice['id']}: "
                f"{_one_line(notice.get('title'), 160)}"
            )
        return 0
    if mode in ("ack-all", "ack_all", "acknowledge-all"):
        acked = board.ack_all()
        unread = board.unread_count()
        if as_json:
            print(json.dumps({"acked": acked, "unread": unread}, indent=2))
        else:
            print(f"acknowledged {acked} notice(s); {unread} unread remain")
        return 0
    include_read = mode in ("all", "history", "list")
    if mode and not include_read and mode != "unread":
        ui.error("usage: offgrid home notices [all|ack ID|ack-all]")
        return 2
    items = board.list(include_read=include_read)
    unread = board.unread_count()
    if as_json:
        print(
            json.dumps(
                {"notices": items, "count": len(items), "unread": unread},
                indent=2,
            )
        )
        return 0
    if not items:
        if not include_read and board.list(include_read=True):
            print("No unread notices. Use: offgrid home notices all")
        else:
            print(
                "No notices yet. Maintenance and learning changes will show up here."
            )
        return 0
    heading = (
        "Local notices (newest first):"
        if include_read
        else f"Unread local notices ({len(items)}):"
    )
    print(heading)
    for index, notice in enumerate(items):
        if index:
            print()
        print("\n".join(_home_notice_lines(notice)))
    print()
    print(
        "Local only: notices stay in this workspace; OffGrid sends no network alerts."
    )
    return 0


def _home_guide_command(as_json: bool, html_mode: bool) -> int:
    from .quickstart import quickstart_html, quickstart_text

    if html_mode:
        sys.stdout.write(quickstart_html())
        return 0
    text = quickstart_text()
    if as_json:
        print(json.dumps({"text": text, "printable_html": "offgrid home guide --html"}, indent=2))
        return 0
    sys.stdout.write(text)
    return 0


def _home_survey_command(
    config: Any,
    ui: UI,
    workspace: Any,
    terms: List[str],
    as_json: bool,
    save: bool,
) -> int:
    from .road_survey import (
        SurveyError,
        describe_survey,
        evaluate_survey,
        list_surveys,
        load_readings,
        save_survey,
    )

    directory = (
        Path(workspace.root)
        / (getattr(config, "session_dir", ".offgrid") or ".offgrid")
        / "road_survey"
    )
    if terms and terms[0].strip().lower() == "list":
        try:
            items = list_surveys(directory, limit=20)
        except SurveyError as exc:
            ui.error(str(exc))
            return 2
        if as_json:
            print(
                json.dumps(
                    {
                        "directory": str(directory),
                        "surveys": items,
                        "count": len(items),
                        "local_only": True,
                    },
                    indent=2,
                )
            )
            return 0
        if not items:
            print("No saved local road surveys yet.")
            print("  Save one with: offgrid home survey READINGS.json --save")
            return 0
        print(f"Saved local road surveys ({len(items)} shown, newest first):")
        for item in items:
            survey = item.get("survey") or {}
            verdict = _one_line(survey.get("verdict") or "unknown", 20)
            stamp = _one_line(survey.get("created_iso") or survey.get("created") or "?", 30)
            print(
                f"  {item.get('name')}  verdict={verdict}  created={stamp}  (local only)"
            )
        print("  Raw survey data stays on this system; nothing was sent or shared.")
        return 0
    if not terms:
        ui.error(
            "usage: offgrid home survey READINGS.json [--save] [--json]  or  "
            "offgrid home survey list"
        )
        return 2
    try:
        readings = load_readings(Path(terms[0]).expanduser())
        result = evaluate_survey(readings)
    except SurveyError as exc:
        ui.error(f"road survey: {exc}")
        return 2
    saved_path: Optional[Path] = None
    if save:
        try:
            saved_path = save_survey(result, directory)
        except SurveyError as exc:
            ui.error(str(exc))
            return 2
    if as_json:
        payload = dict(result)
        payload["saved_to"] = str(saved_path) if saved_path is not None else None
        print(json.dumps(payload, indent=2))
        return 0
    print("\n".join(describe_survey(result)))
    if saved_path is not None:
        print(f"saved local copy: {saved_path} (owner-only; nothing was sent)")
    else:
        print("not saved; add --save to keep a private local copy")
    print("local only: raw survey data stays on this system; nothing was sent or shared.")
    return 0


def _home_greenhouse_command(
    ui: UI,
    terms: List[str],
    args: argparse.Namespace,
    as_json: bool,
) -> int:
    from .greenhouse import (
        GreenhouseError,
        GreenhouseLimits,
        describe_report,
        evaluate_greenhouse,
        load_readings,
    )

    if not terms:
        ui.error(
            "usage: offgrid home greenhouse READINGS.json [--limits LIMITS.json] [--json]"
        )
        return 2
    try:
        readings = load_readings(terms[0])
    except GreenhouseError as exc:
        ui.error(f"greenhouse readings: {exc}")
        return 2
    limits_obj = None
    limits_path = str(getattr(args, "limits", "") or "").strip()
    if limits_path:
        target = Path(limits_path).expanduser()
        try:
            if not target.is_file() or target.is_symlink():
                raise OSError("limits file must be a regular local file")
            if target.stat().st_size > 64 * 1024:
                raise OSError("limits file is too large")
            raw_limits = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError) as exc:
            ui.error(f"could not read limits file: {exc}")
            return 2
        if not isinstance(raw_limits, dict):
            ui.error("limits file must be a JSON object")
            return 2
        try:
            limits_obj = GreenhouseLimits.from_dict(raw_limits)
        except GreenhouseError as exc:
            ui.error(str(exc))
            return 2
    try:
        report = evaluate_greenhouse(readings, limits=limits_obj)
    except GreenhouseError as exc:
        ui.error(f"greenhouse: {exc}")
        return 2
    if as_json:
        print(json.dumps(report, indent=2))
        return 0
    print("\n".join(describe_report(report)))
    print("local advice only: this build never switches hardware and has no remote control path.")
    return 0


def _home_argv(config: Any, workspace: Any, pieces: List[str]) -> List[str]:
    argv = list(pieces) + ["--workspace", str(workspace.root)]
    if getattr(config, "endpoint", ""):
        argv += ["--endpoint", str(config.endpoint)]
    if getattr(config, "model", ""):
        argv += ["--model", str(config.model)]
    if getattr(config, "allow_remote", False):
        argv += ["--allow-remote"]
    if getattr(config, "offline", False):
        argv += ["--offline"]
    if not getattr(config, "color", True):
        argv += ["--no-color"]
    if getattr(config, "library_dir", "offgrid-library") != "offgrid-library":
        argv += ["--library-dir", str(config.library_dir)]
    return argv


def _home_run(
    config: Any, workspace: Any, pieces: List[str], runner: Any = None
) -> int:
    argv = _home_argv(config, workspace, pieces)
    if runner is not None:
        return int(runner(argv) or 0)
    from .cli import main

    return main(argv)


def _home_setup_plan(
    config: Any,
    ui: UI,
    workspace: Any,
    profile: str = "",
    name: str = "",
    storage_gb: Any = None,
    keep_days: Any = None,
    interactive: bool = False,
    ask: Any = None,
) -> Any:
    plan_path = _home_plan_path(config, workspace)
    existing = load_plan(plan_path)
    if not profile:
        if not interactive:
            raise ValueError(
                "choose a place profile with --profile: " + ", ".join(PROFILE_KEYS)
            )
        ask = ask or input
        print("What kind of place is this?")
        for index, key in enumerate(PROFILE_KEYS, 1):
            info = PROFILES[key]
            print(f"  {index}. {key}: {info.label} — {info.summary}")
        choice = ask("Type a number or name (Enter = room): ").strip()
        if not choice:
            profile = "room"
        elif choice.isdigit() and 1 <= int(choice) <= len(PROFILE_KEYS):
            profile = PROFILE_KEYS[int(choice) - 1]
        else:
            profile = choice.lower()
        if not name:
            name = ask("What do you call this place? (optional): ").strip()
    profile = str(profile or "").strip().lower()
    if profile not in PROFILES:
        raise ValueError(
            f"unknown place profile '{profile}'; choose one of: " + ", ".join(PROFILE_KEYS)
        )
    plan = build_plan(
        profile,
        name=name,
        storage_gb=storage_gb,
        keep_days=keep_days,
        created=existing.created if existing is not None else 0.0,
    )
    save_plan(plan_path, plan)
    try:
        _apply_plan_limits(config, workspace, plan)
    except Exception as exc:
        ui.error(f"place saved, but the ledger limits were not updated: {exc}")
    return plan


def _home_library_search(config: Any, workspace: Any, query: str) -> List[str]:
    from .library import Library
    from .semantics import load_lexicon

    root = Path(workspace.root)
    lexicon = load_lexicon(
        root / (getattr(config, "lexicon_file", ".offgrid/lexicon.json") or ".offgrid/lexicon.json")
    )
    library = Library(
        root / (getattr(config, "library_dir", "offgrid-library") or "offgrid-library"),
        lexicon=lexicon,
    )
    return library.search(query, limit=6)


def _one_line(value: Any, limit: int = 200) -> str:
    text = " ".join(str(value or "").split())
    text = "".join(ch if ch.isprintable() else " " for ch in text)
    return text[:limit]


def _home_incident_lines(item: Dict[str, Any], verbose: bool = True) -> List[str]:
    when = item.get("timestamp_iso") or item.get("timestamp") or "?"
    lines = [
        f"#{item.get('id')}  {item.get('source')} / {item.get('kind')} / "
        f"{item.get('severity')}  at {when}"
    ]
    if item.get("text"):
        lines.append("  what: " + _one_line(item.get("text"), 500))
    if item.get("pinned"):
        lines.append("  saved mark: pinned; its clips stay past cycling until you clear it")
    else:
        lines.append("  saved mark: not pinned; clips cycle under the limits")
    if item.get("shared"):
        share_line = (
            f"shared to {item.get('shared_to')} at "
            f"{item.get('shared_at_iso') or item.get('shared_at')}"
        )
    else:
        share_line = "not shared"
    lines.append(
        f"  share: {share_line}  (incident share opt-in: "
        f"{'yes' if item.get('share_opt_in') else 'no'}; decision: "
        f"{item.get('share_decision', 'not_shared')})"
    )
    if not verbose:
        lines.append(
            f"  clips: {item.get('saved_clips', 0)} kept, "
            f"{item.get('pruned_clips', 0)} pruned; bytes kept: {item.get('bytes_saved', 0)}"
        )
        return lines
    if item.get("metadata"):
        lines.append(
            "  metadata: "
            + _one_line(json.dumps(item["metadata"], ensure_ascii=False, default=str), 500)
        )
    clips = item.get("clips") or []
    if not clips:
        lines.append("  clips: none recorded")
    else:
        for clip in clips:
            if clip.get("kept"):
                state = "kept at " + str(clip.get("path"))
            else:
                state = (
                    "pruned ("
                    + str(clip.get("pruned_reason") or "limit")
                    + ") at "
                    + str(clip.get("pruned_at_iso") or "?")
                )
            lines.append(
                f"  clip #{clip.get('id')}: {_one_line(clip.get('original_name'), 80)}  "
                f"{clip.get('bytes', 0)} byte(s)  {state}"
            )
    attempts = item.get("share_attempts") or []
    if attempts:
        lines.append("  share history:")
        for attempt in attempts:
            tail = ""
            if attempt.get("destination"):
                tail += " to " + _one_line(attempt["destination"], 200)
            if attempt.get("detail"):
                tail += " - " + _one_line(attempt["detail"], 200)
            lines.append(
                f"    {attempt.get('at_iso') or attempt.get('at')}: "
                f"{attempt.get('outcome')}{tail}"
            )
    return lines


def _home_evidence_command(
    config: Any,
    ui: UI,
    workspace: Any,
    action: str,
    terms: List[str],
    args: argparse.Namespace,
    as_json: bool,
) -> int:
    from .evidence import (
        EvidenceError,
        IncidentNotFound,
        SharingRefused,
        _size_text,
        empty_status,
    )

    if action == "unpin":
        action = "clear"
    ledger = None

    def empty_view() -> Dict[str, Any]:
        plan = load_plan(_home_plan_path(config, workspace))
        max_bytes, max_age_days, sharing = _evidence_defaults(config, plan)
        return empty_status(
            max_bytes=max_bytes,
            max_age_days=max_age_days,
            sharing_enabled=sharing,
            directory=_evidence_dir(config, workspace),
        )

    def print_json(payload: Any) -> int:
        print(json.dumps(payload, indent=2))
        return 0

    try:
        if action == "incidents":
            ledger = _open_ledger(config, workspace, create=False)
            if terms:
                if ledger is None:
                    ui.error(f"no incident with id {terms[0]}")
                    return 2
                try:
                    item = ledger.get_incident(terms[0])
                except IncidentNotFound as exc:
                    ui.error(str(exc))
                    return 2
                if as_json:
                    return print_json(item)
                print("\n".join(_home_incident_lines(item, verbose=True)))
                return 0
            limit = getattr(args, "limit", 20) or 20
            if ledger is None:
                items: List[Dict[str, Any]] = []
                status = empty_view()
            else:
                items = ledger.list_incidents(limit=limit)
                status = ledger.status(auto_prune=False)
            if as_json:
                return print_json(
                    {"incidents": items, "count": len(items), "ledger": status}
                )
            if not items:
                print("No incidents recorded yet.")
                print(
                    '  Record one with: offgrid home record SOURCE KIND "what happened" '
                    "[--clip PATH]"
                )
            else:
                print(f"Incidents ({len(items)} shown, newest first):")
                for index, item in enumerate(items):
                    if index:
                        print()
                    print("\n".join(_home_incident_lines(item, verbose=False)))
            print()
            print(
                f"  Ledger: {status['incidents']} incident(s), {status['saved_clips']} "
                f"saved clip(s), {status['disk_used_text']} used, oldest kept clip: "
                f"{status['oldest_kept_iso'] or 'none'}"
            )
            print("  " + str(status.get("limit_note") or ""))
            print(
                "  Sharing: "
                + (
                    "opt-in ON (each share still needs an explicit request)"
                    if status.get("sharing_enabled")
                    else "off by default (explicit opt-in required)"
                )
            )
            print("  " + str(status.get("note") or ""))
            return 0
        if action == "record":
            if len(terms) < 2:
                ui.error(
                    'usage: offgrid home record SOURCE KIND [TEXT] [--severity LEVEL] '
                    "[--clip PATH ...]"
                )
                return 2
            source, kind = terms[0], terms[1]
            text = " ".join(terms[2:])
            metadata: Dict[str, Any] = {}
            for raw in getattr(args, "meta", []) or []:
                pair = str(raw)
                if "=" not in pair:
                    ui.error("metadata must use KEY=VALUE")
                    return 2
                key, value = pair.split("=", 1)
                key = key.strip()
                if not key:
                    ui.error("metadata must use KEY=VALUE")
                    return 2
                metadata[key] = value.strip()
            clips = [str(item) for item in (getattr(args, "clip", []) or [])]
            for item in clips:
                if not Path(item).expanduser().is_file():
                    ui.error(f"media file does not exist: {item}")
                    return 2
            stamp = getattr(args, "at", None)
            if stamp is not None:
                try:
                    stamp_value = float(stamp)
                except (TypeError, ValueError):
                    ui.error("incident timestamp must be a number")
                    return 2
                if not math.isfinite(stamp_value) or stamp_value <= 0:
                    ui.error("incident timestamp must be a positive number")
                    return 2
            ledger = _open_ledger(config, workspace, create=True)
            item = ledger.record_incident(
                source,
                kind,
                str(getattr(args, "severity", "") or "info"),
                text,
                timestamp=getattr(args, "at", None),
                share_opt_in=bool(getattr(args, "share_opt_in", False)),
                media=clips,
                metadata=metadata or None,
            )
            status = ledger.status(auto_prune=False)
            if as_json:
                return print_json(item)
            print("recorded incident:")
            print("\n".join(_home_incident_lines(item, verbose=True)))
            print(
                f"  ledger now: {status['incidents']} incident(s), "
                f"{status['saved_clips']} saved clip(s), {status['disk_used_text']} used"
            )
            return 0
        if action in ("pin", "clear"):
            if not terms:
                ui.error(f"usage: offgrid home {action} ID")
                return 2
            ledger = _open_ledger(config, workspace, create=False)
            if ledger is None:
                ui.error(f"no incident with id {terms[0]}")
                return 2
            if action == "pin":
                try:
                    item = ledger.pin_incident(terms[0])
                except IncidentNotFound as exc:
                    ui.error(str(exc))
                    return 2
            else:
                try:
                    item = ledger.clear_pin(terms[0])
                except IncidentNotFound as exc:
                    ui.error(str(exc))
                    return 2
            if as_json:
                return print_json(item)
            if action == "pin":
                print(
                    f"saved incident #{item['id']}: its local clips now stay past "
                    "cycling until you clear the mark."
                )
            else:
                print(
                    f"cleared the saved mark on incident #{item['id']}; cycling ran "
                    "under the current limits."
                )
            print("\n".join(_home_incident_lines(item, verbose=True)))
            return 0
        if action == "clip":
            if len(terms) < 2:
                ui.error("usage: offgrid home clip ID PATH")
                return 2
            ledger = _open_ledger(config, workspace, create=False)
            if ledger is None:
                ui.error(f"no incident with id {terms[0]}")
                return 2
            try:
                item = ledger.add_media(terms[0], terms[1])
            except IncidentNotFound as exc:
                ui.error(str(exc))
                return 2
            if as_json:
                return print_json(item)
            print(f"attached clip to incident #{item['id']} and ran cycling:")
            print("\n".join(_home_incident_lines(item, verbose=True)))
            return 0
        if action == "share":
            if len(terms) < 2:
                ui.error(
                    "usage: offgrid home share ID DESTINATION_FOLDER [--share-opt-in]"
                )
                return 2
            ledger = _open_ledger(config, workspace, create=False)
            if ledger is None:
                ui.error(f"no incident with id {terms[0]}")
                return 2
            try:
                if getattr(args, "share_opt_in", False):
                    ledger.set_share_opt_in(terms[0], True)
                result = ledger.share_incident(terms[0], terms[1])
            except (SharingRefused, IncidentNotFound, EvidenceError) as exc:
                ui.error(str(exc))
                return 2
            if as_json:
                return print_json(result)
            print(
                f"shared incident #{result['incident']['id']}: "
                f"{result['clips_shared']} clip(s), {result['bytes_shared']} byte(s)"
            )
            print(f"  export folder: {result['export_dir']}")
            print(f"  manifest: {result['manifest']}")
            print(
                "  recorded on the incident: share_decision=shared, "
                f"shared_to={result['incident']['shared_to']}, "
                f"shared_at={result['incident']['shared_at_iso']}"
            )
            return 0
        if action == "sharing":
            mode = terms[0].strip().lower() if terms else "status"
            changed = False
            if mode in ("on", "enable", "yes", "true"):
                ledger = _open_ledger(config, workspace, create=True)
                ledger.configure(sharing_enabled=True, prune_now=False)
                changed = True
            elif mode in ("off", "disable", "no", "false"):
                ledger = _open_ledger(config, workspace, create=True)
                ledger.configure(sharing_enabled=False, prune_now=False)
                changed = True
            elif mode in ("status", "show"):
                ledger = _open_ledger(config, workspace, create=False)
            else:
                ui.error("usage: offgrid home sharing [on|off|status]")
                return 2
            status = (
                ledger.status(auto_prune=False) if ledger is not None else empty_view()
            )
            if as_json:
                return print_json(
                    {
                        "sharing_enabled": status["sharing_enabled"],
                        "changed": changed,
                        "ledger": status,
                    }
                )
            if status["sharing_enabled"]:
                print("Opt-in sharing for this system: ON")
                print(
                    "  Sharing still needs an explicit request: "
                    "offgrid home share ID DESTINATION_FOLDER"
                )
                print(
                    "  The decision, time, destination and exported manifest are "
                    "recorded per incident."
                )
            else:
                print("Opt-in sharing for this system: OFF (default)")
                print("  Sharing incidents or clips outside the ledger is refused.")
                print("  Turn it on only when you choose: offgrid home sharing on")
            return 0
        if action == "limits":
            raw_mb = getattr(args, "max_mb", None)
            raw_days = getattr(args, "max_age_days", None)
            kwargs: Dict[str, Any] = {}
            if raw_mb is not None:
                try:
                    mb = float(raw_mb)
                except (TypeError, ValueError):
                    ui.error("max-mb must be a positive number")
                    return 2
                if not math.isfinite(mb) or mb <= 0:
                    ui.error("max-mb must be a positive number")
                    return 2
                byte_limit = int(round(mb * 1024 * 1024))
                if byte_limit < 1:
                    ui.error("max-mb is too small; use at least 0.000001 MB")
                    return 2
                kwargs["max_bytes"] = byte_limit
            if raw_days is not None:
                try:
                    days = float(raw_days)
                except (TypeError, ValueError):
                    ui.error("max-age-days must be a positive number")
                    return 2
                if not math.isfinite(days) or days <= 0:
                    ui.error("max-age-days must be a positive number")
                    return 2
                kwargs["max_age_days"] = days
            if kwargs:
                ledger = _open_ledger(config, workspace, create=True)
                outcome = ledger.configure(**kwargs)
                if not as_json:
                    print(
                        f"updated ledger limits; cycling pruned "
                        f"{outcome['pruned']['pruned']} clip(s)"
                    )
                settings = ledger.settings()
                status = ledger.status(auto_prune=False)
            else:
                ledger = _open_ledger(config, workspace, create=False)
                if ledger is None:
                    status = empty_view()
                    settings = {
                        "max_bytes": status["max_bytes"],
                        "max_age_days": status["max_age_days"],
                        "sharing_enabled": status["sharing_enabled"],
                    }
                else:
                    settings = ledger.settings()
                    status = ledger.status(auto_prune=False)
            if as_json:
                return print_json({"settings": settings, "ledger": status})
            print("Local evidence limits:")
            print(
                f"  storage cap: {status['max_bytes']} byte(s) "
                f"({status['max_mb']:g} MB)"
            )
            print(f"  max clip age: {status['max_age_days']:g} day(s)")
            print(
                f"  used now: {status['disk_used_text']} in "
                f"{status['saved_clips']} saved clip(s)"
            )
            print(
                "  cycling runs automatically on record, clip, clear mark, limit "
                "change, prune, status and any offgrid command when a ledger exists"
            )
            return 0
        if action == "prune":
            ledger = _open_ledger(config, workspace, create=False)
            if ledger is None:
                status = empty_view()
                outcome = {
                    "pruned": 0,
                    "freed_bytes": 0,
                    "disk_used": 0,
                    "max_bytes": status["max_bytes"],
                    "max_age_days": status["max_age_days"],
                }
            else:
                outcome = ledger.prune()
                status = ledger.status(auto_prune=False)
            if as_json:
                return print_json(
                    {
                        "pruned": outcome["pruned"],
                        "freed_bytes": outcome["freed_bytes"],
                        "ledger": status,
                    }
                )
            print(
                f"pruned {outcome['pruned']} clip(s), freed "
                f"{_size_text(outcome['freed_bytes'])}; "
                f"{status['saved_clips']} kept clip(s), {status['disk_used_text']} used"
            )
            return 0
    except (SharingRefused, EvidenceError, IncidentNotFound) as exc:
        ui.error(str(exc))
        return 2
    except Exception as exc:
        ui.error(f"evidence ledger: {exc}")
        return 2
    finally:
        if ledger is not None:
            try:
                ledger.close()
            except Exception:
                pass
    return 2


def _home_lan_address() -> str:
    """Best-effort local address for printing a copyable pairing URL."""
    try:
        from .fleet import lan_address

        return lan_address() or "this-host"
    except Exception:
        return "this-host"


def _home_pair_command(
    config: Any,
    ui: UI,
    workspace: Any,
    terms: List[str],
    args: Any,
    as_json: bool,
) -> int:
    """Local LAN pairing: codes, devices, dictation inbox and the LAN server."""
    from .pairing import PAIRING_NOTE, PairingError, PairingServer, PairingService

    service = PairingService(config, workspace=workspace)
    sub = terms[0].strip().lower() if terms else "status"
    try:
        limit = max(1, min(int(getattr(args, "limit", 20) or 20), 200))
    except (TypeError, ValueError):
        limit = 20
    try:
        if sub == "status":
            status = service.status()
            if as_json:
                print(
                    json.dumps(
                        {"action": "pair", "subaction": "status", **status}, indent=2
                    )
                )
                return 0
            print("Local pairing (phone or laptop on the same local network):")
            print(
                f"  paired devices: {status.get('devices', 0)}  |  pending codes: "
                f"{status.get('pending_codes', 0)}  |  dictation waiting: "
                f"{status.get('dictation', 0)}"
            )
            print(
                "  shared footage to paired devices: "
                + (
                    "allowed only for incidents marked okay to share, when the server allows it"
                    if status.get("footage_sharing")
                    else "off (needs system sharing on, an incident marked share-opt-in, and pair serve --share-footage)"
                )
            )
            print("  server: off until you run `offgrid home pair serve`")
            print('  make a one-time code: offgrid home pair code "My phone"')
            print("  " + PAIRING_NOTE)
            return 0
        if sub == "code":
            name = " ".join(terms[1:]).strip()
            payload = service.create_code(name=name, ttl=getattr(args, "ttl", None))
            if as_json:
                print(
                    json.dumps(
                        {"action": "pair", "subaction": "code", **payload}, indent=2
                    )
                )
                return 0
            ui.ok(f"one-time pairing code for {payload['name'] or 'a device'} created")
            print()
            print(f"  {payload['code']}")
            print()
            ui.info(f"it expires in {payload['ttl']} second(s) and works once")
            address = _home_lan_address()
            ui.info(
                f"start the server: offgrid home pair serve   then open "
                f"http://{address}:8780/ on the device"
            )
            ui.info("if the server prints a different port, use that port in the address")
            ui.warn(
                "the pairing page uses HTTP on your local network; use it only on a "
                "network you trust"
            )
            return 0
        if sub == "devices":
            devices = service.devices()
            if as_json:
                print(
                    json.dumps(
                        {"action": "pair", "subaction": "devices", "devices": devices},
                        indent=2,
                    )
                )
                return 0
            if not devices:
                ui.info(
                    'no paired devices yet; make a code with: offgrid home pair code "My phone"'
                )
                return 0
            print("Paired devices (local network only):")
            for device in devices:
                seen = device.get("last_seen_iso") or "not seen yet"
                print(
                    f"  {device.get('id')}  {device.get('name')}  "
                    f"paired {device.get('created_iso') or '?'}  last seen {seen}"
                )
            print("  revoke one with: offgrid home pair revoke DEVICE_ID")
            return 0
        if sub == "revoke":
            if len(terms) < 2 or not terms[1].strip():
                ui.error("usage: offgrid home pair revoke DEVICE_ID")
                return 2
            device_id = terms[1].strip()
            removed = service.revoke(device_id)
            if as_json:
                print(
                    json.dumps(
                        {
                            "action": "pair",
                            "subaction": "revoke",
                            "device": device_id,
                            "revoked": bool(removed),
                        },
                        indent=2,
                    )
                )
                return 0 if removed else 1
            if removed:
                ui.ok(f"revoked paired device {device_id}; its token no longer works")
                return 0
            ui.error(f"no paired device with id {device_id}")
            return 1
        if sub == "dictation":
            if len(terms) > 1 and terms[1].strip().lower() in (
                "clear",
                "ack",
                "delete",
                "empty",
            ):
                removed = service.clear_dictation()
                if as_json:
                    print(
                        json.dumps(
                            {
                                "action": "pair",
                                "subaction": "dictation",
                                "cleared": removed,
                            },
                            indent=2,
                        )
                    )
                    return 0
                ui.ok(f"cleared {removed} dictation item(s)")
                return 0
            items = service.dictation(limit=limit)
            if as_json:
                print(
                    json.dumps(
                        {
                            "action": "pair",
                            "subaction": "dictation",
                            "items": items,
                            "count": len(items),
                        },
                        indent=2,
                    )
                )
                return 0
            if not items:
                ui.info("dictation inbox is empty")
                return 0
            print(
                f"Dictation from paired devices ({len(items)} shown, newest first; "
                "stored locally, nothing is executed):"
            )
            for item in items:
                text = _one_line(item.get("text"), 500)
                sender = item.get("device") or item.get("device_name") or "device"
                print(
                    f"  #{item.get('id')}  {item.get('created_iso') or '?'}  "
                    f"from {_one_line(sender, 80)}"
                )
                print(f"    {text}")
            print("  clear it with: offgrid home pair dictation clear")
            return 0
        if sub == "serve":
            from .keyrotation import SecurityGuard

            guard = SecurityGuard(config)
            if guard.locked_down():
                ui.error(
                    "security lockdown is active; run `offgrid security status`, then "
                    "`offgrid security unlock` before serving"
                )
                return 1
            share_footage = bool(getattr(args, "share_footage", False))
            server = PairingServer(
                service,
                port=getattr(args, "port", None),
                share_footage=share_footage,
            )
            try:
                bound = server.start(host="0.0.0.0")
            except OSError as exc:
                ui.error(f"could not listen for paired devices: {exc}")
                return 1
            address = _home_lan_address()
            ui.ok(
                f"pairing server listening on port {bound} (local network only, token required)"
            )
            ui.info(f"  open on the phone or laptop: http://{address}:{bound}/")
            ui.info(
                '  make a one-time code in another terminal: offgrid home pair code "My phone"'
            )
            ui.info(
                "  paired devices can read alerts and send dictation; nothing else is allowed"
            )
            if share_footage:
                if service.footage_shared():
                    ui.info(
                        "  shared footage downloads: only incidents marked share-opt-in are offered"
                    )
                else:
                    ui.warn(
                        "  --share-footage is set, but system sharing is off; "
                        "run `offgrid home sharing on` first"
                    )
            else:
                ui.info(
                    "  shared footage downloads: off (add --share-footage to allow "
                    "opted-in incidents)"
                )
            ui.warn(
                "  HTTP is not encrypted: use it only on a trusted private local network, "
                "never expose the port to the internet"
            )
            ui.info("  press Ctrl-C to stop")
            locked = False
            try:
                while not guard.locked_down():
                    time.sleep(1)
                locked = guard.locked_down()
            except KeyboardInterrupt:
                print()
                ui.info("pairing server stopped")
            finally:
                server.stop()
            if locked:
                ui.warn(
                    "security lockdown stopped the pairing server; inspect "
                    "`offgrid security status`, then run `offgrid security unlock`"
                )
            return 0
        ui.error(
            "usage: offgrid home pair [status|code NAME|devices|revoke ID|dictation [clear]|serve]"
        )
        return 2
    except PairingError as exc:
        ui.error(f"pairing: {exc}")
        return 1


def _home_camera_command(
    config: Any,
    ui: UI,
    workspace: Any,
    terms: List[str],
    args: Any,
    as_json: bool,
) -> int:
    """Local camera check and frame-change motion watch into the ledger."""
    from .camera import CAMERA_NOTE, CameraError, check_camera, watch_camera

    sub = terms[0].strip().lower() if terms else "check"
    if sub == "check":
        try:
            info = check_camera(config)
        except CameraError as exc:
            ui.error(f"camera: {exc}")
            return 2
        if as_json:
            print(
                json.dumps({"action": "camera", "subaction": "check", **info}, indent=2)
            )
            return 0 if info.get("ready") else 1
        print("Local camera check (motion capture only, no recognition):")
        print(f"  ffmpeg: {info.get('tool') or 'not found'}")
        print(f"  platform: {info.get('platform')}")
        if info.get("ready"):
            ui.ok("ffmpeg is available; a local camera is still needed")
        elif info.get("supported") is False:
            ui.warn("local camera capture is not available on this platform in this build")
        else:
            ui.warn("ffmpeg was not found on this computer")
        for line in info.get("next_steps") or []:
            print("  - " + _one_line(line, 300))
        print("  " + CAMERA_NOTE)
        return 0 if info.get("ready") else 1
    if sub == "watch":
        try:
            ledger = _open_ledger(config, workspace, create=True)
        except Exception as exc:
            ui.error(f"camera: could not open the local evidence ledger: {exc}")
            return 2
        ui.warn(
            "camera motion is a frame-change check only: it does not recognize "
            "people, animals or threats"
        )
        ui.info(
            "needs ffmpeg and a local camera; frames and clips stay on this machine; "
            "press Ctrl-C to stop"
        )
        if not as_json:
            print("  " + CAMERA_NOTE)
        try:
            summary = watch_camera(
                config,
                workspace,
                device=str(getattr(args, "device", "") or ""),
                width=getattr(args, "width", 640),
                height=getattr(args, "height", 480),
                interval=getattr(args, "interval", 1.0),
                seconds=getattr(args, "seconds", 300.0),
                max_events=getattr(args, "max_events", 20),
                threshold=getattr(args, "threshold", 0.02),
                cooldown=getattr(args, "cooldown", 10.0),
                record_seconds=getattr(args, "record_seconds", 5.0),
                ledger=ledger,
                notice=True,
            )
        except CameraError as exc:
            ui.error(f"camera: {exc}")
            return 2
        except KeyboardInterrupt:
            print()
            ui.info("camera watch stopped")
            return 130
        finally:
            try:
                ledger.close()
            except Exception:
                pass
        if as_json:
            print(
                json.dumps(
                    {"action": "camera", "subaction": "watch", **summary}, indent=2
                )
            )
        else:
            if summary.get("incidents"):
                ui.ok(
                    f"recorded {len(summary['incidents'])} motion incident(s) in the local evidence ledger"
                )
                for item in summary["incidents"]:
                    ui.info(
                        f"  incident #{item.get('id')} at {item.get('at')} "
                        f"clip={'yes' if item.get('clip') else 'no'}"
                    )
            else:
                ui.info("no motion recorded; no incident was added")
            ui.info(
                f"frames {summary.get('frames', 0)}, events {summary.get('events', 0)}, "
                f"stopped: {summary.get('stopped_reason', '?')}"
            )
            for error in summary.get("errors") or []:
                ui.warn(str(error))
            ui.info("review incidents: offgrid home incidents")
        if summary.get("stopped_reason") in ("capture_failures", "ledger_error"):
            return 1
        return 0
    ui.error("usage: offgrid home camera check   or   offgrid home camera watch [options]")
    return 2


def _home_pair_menu(
    config: Any, ui: UI, workspace: Any, ask: Any, runner: Any = None
) -> int:
    """Small numbered submenu for pairing inside the main home menu."""
    while True:
        print()
        print("Pair a phone or laptop (local network only):")
        print("  1. Make a one-time pairing code")
        print("  2. Start the pairing server")
        print("  3. List paired devices")
        print("  4. Show dictation from paired devices")
        print("  5. Revoke a paired device")
        print("  0. Back")
        try:
            pick = ask("Type a number: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return 0
        if pick in ("0", "", "q", "quit", "exit"):
            return 0
        if pick == "1":
            try:
                name = ask("Name for the device (optional): ").strip()
            except (EOFError, KeyboardInterrupt):
                return 0
            pieces = ["home", "pair", "code"]
            if name:
                pieces.append(name)
            _home_run(config, workspace, pieces, runner)
        elif pick == "2":
            try:
                share = ask(
                    "Allow downloads of incidents marked okay to share? (y/N): "
                ).strip().lower()
            except (EOFError, KeyboardInterrupt):
                return 0
            pieces = ["home", "pair", "serve"]
            if share in ("y", "yes", "1"):
                pieces.append("--share-footage")
            _home_run(config, workspace, pieces, runner)
        elif pick == "3":
            _home_run(config, workspace, ["home", "pair", "devices"], runner)
        elif pick == "4":
            _home_run(config, workspace, ["home", "pair", "dictation"], runner)
        elif pick == "5":
            try:
                device_id = ask("Device id to revoke: ").strip()
            except (EOFError, KeyboardInterrupt):
                return 0
            if device_id:
                _home_run(
                    config, workspace, ["home", "pair", "revoke", device_id], runner
                )
            else:
                print("  no device id entered")
        else:
            print("  please type a number from the list, or 0 to go back")


def _home_camera_menu(
    config: Any, ui: UI, workspace: Any, ask: Any, runner: Any = None
) -> int:
    """Check the camera tool and offer a bounded local motion watch."""
    _home_run(config, workspace, ["home", "camera", "check"], runner)
    try:
        watch = ask("Watch for local camera motion now? Enter = no, y = yes: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return 0
    if watch not in ("y", "yes", "1"):
        print("  no watch started")
        return 0
    try:
        seconds_text = ask("How many seconds should it watch? (Enter = 60): ").strip()
        record_text = ask("Clip length in seconds on motion? (Enter = 5): ").strip()
    except (EOFError, KeyboardInterrupt):
        return 0
    seconds = 60.0
    record_seconds = 5.0
    try:
        if seconds_text:
            seconds = float(seconds_text)
        if record_text:
            record_seconds = float(record_text)
    except ValueError:
        ui.error("seconds must be numbers; no watch started")
        return 2
    pieces = [
        "home",
        "camera",
        "watch",
        "--seconds",
        str(seconds),
        "--record-seconds",
        str(record_seconds),
    ]
    return _home_run(config, workspace, pieces, runner)


def _home_menu(
    config: Any,
    ui: UI,
    workspace: Any,
    ask: Any = None,
    runner: Any = None,
    search: Any = None,
) -> int:
    """A numbered, plain-language menu for people who do not want commands."""
    ask = ask or input
    while True:
        print()
        print("\n".join(_home_dashboard_lines(config, workspace)))
        print()
        print("What do you want to do?")
        print("  1. Talk with OffGrid or ask it to do something")
        print("  2. Search the offline library")
        print("  3. Set up or change this place")
        print("  4. Review new or flagged lessons")
        print("  5. Check local security")
        print("  6. List recorded incidents")
        print("  7. Record an incident")
        print("  8. Save an incident's clips (pin)")
        print("  9. Clear an incident's saved mark")
        print("  10. Share an incident outside this system")
        print("  11. Turn opt-in sharing on or off")
        print("  12. Show or change clip storage limits")
        print("  13. Show this screen again")
        print("  14. Check local notices and alerts")
        print("  15. Show the plain quickstart guide")
        print("  16. Rotate keys and reset local security")
        print("  17. Start the guided first-run tour")
        print("  18. Pair a phone or laptop (alerts, dictation, shared clips)")
        print("  19. Check or watch a local camera for motion")
        print("  20. Check the local wake-word voice call (opt-in)")
        print("  0. Close")
        try:
            choice = ask("Type a number: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if choice in ("0", "q", "quit", "exit"):
            return 0
        if choice == "1":
            _home_run(config, workspace, ["chat"], runner)
        elif choice == "2":
            try:
                query = ask("What do you want to look up? ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            if query:
                hits = (
                    search(query)
                    if search is not None
                    else _home_library_search(config, workspace, query)
                )
                if hits:
                    print()
                    print("\n".join("  " + hit for hit in hits))
                else:
                    print(
                        "  no matches. Add references with: "
                        "python3 scripts/fetch_library.py --get survival coding"
                    )
        elif choice == "3":
            try:
                plan = _home_setup_plan(
                    config, ui, workspace, interactive=True, ask=ask
                )
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            except (ValueError, OSError) as exc:
                ui.error(str(exc))
            else:
                if plan is not None:
                    ui.ok(f"saved place plan: {_home_plan_path(config, workspace)}")
        elif choice == "4":
            _home_run(config, workspace, ["memory", "review"], runner)
        elif choice == "5":
            _home_run(config, workspace, ["security", "review"], runner)
        elif choice == "6":
            _home_run(config, workspace, ["home", "incidents"], runner)
        elif choice == "7":
            try:
                source = ask("Source (camera, drone, sensor, manual): ").strip() or "manual"
                kind = ask("Kind (motion, fault, note, incident): ").strip() or "incident"
                severity = ask("Severity (info, warning, emergency; Enter = info): ").strip() or "info"
                text = ask("What happened? ").strip()
                clip = ask("Clip or media file to copy (optional, Enter = none): ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            pieces = ["home", "record", source, kind]
            if text:
                pieces.append(text)
            pieces += ["--severity", severity]
            if clip:
                pieces += ["--clip", clip]
            _home_run(config, workspace, pieces, runner)
        elif choice in ("8", "9"):
            verb = "save" if choice == "8" else "clear the saved mark on"
            try:
                number = ask(f"Incident number to {verb}: ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            if not number:
                print("  no incident number entered")
            else:
                _home_run(
                    config,
                    workspace,
                    ["home", "pin" if choice == "8" else "clear", number],
                    runner,
                )
        elif choice == "10":
            try:
                number = ask("Incident number to share: ").strip()
                destination = ask("Destination folder outside the ledger: ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            if not number or not destination:
                print("  sharing needs both an incident number and a destination folder")
            else:
                _home_run(
                    config,
                    workspace,
                    ["home", "share", number, destination],
                    runner,
                )
        elif choice == "11":
            try:
                toggle = ask(
                    "Type on or off for opt-in sharing (Enter = show current setting): "
                ).strip().lower()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            if toggle in ("on", "off"):
                _home_run(config, workspace, ["home", "sharing", toggle], runner)
            elif toggle in ("", "status", "show"):
                _home_run(config, workspace, ["home", "sharing", "status"], runner)
            else:
                print("  type on or off")
        elif choice == "12":
            try:
                limit_mb = ask("New storage cap in MB (Enter = keep): ").strip()
                limit_days = ask("New max clip age in days (Enter = keep): ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            pieces = ["home", "limits"]
            if limit_mb:
                pieces += ["--max-mb", limit_mb]
            if limit_days:
                pieces += ["--max-age-days", limit_days]
            _home_run(config, workspace, pieces, runner)
        elif choice == "13":
            continue
        elif choice == "14":
            _home_run(config, workspace, ["home", "notices"], runner)
        elif choice == "15":
            _home_run(config, workspace, ["home", "guide"], runner)
        elif choice == "16":
            _home_run(config, workspace, ["security", "rotate"], runner)
        elif choice == "17":
            _home_run(config, workspace, ["home", "welcome"], runner)
        elif choice == "18":
            _home_pair_menu(config, ui, workspace, ask, runner)
        elif choice == "19":
            _home_camera_menu(config, ui, workspace, ask, runner)
        elif choice == "20":
            _home_run(config, workspace, ["voice", "status"], runner)
        else:
            print("  please type a number from the list, or 0 to close")


def cmd_home(args: argparse.Namespace) -> int:
    from .cli import prepare

    config, ui, workspace = prepare(args)
    action = getattr(args, "action", None)
    as_json = bool(getattr(args, "json", False))
    terms = [str(term) for term in (getattr(args, "terms", []) or [])]
    plan_path = _home_plan_path(config, workspace)
    if action == "notices":
        return _home_notices_command(config, ui, workspace, terms, as_json)
    if action == "guide":
        return _home_guide_command(as_json, bool(getattr(args, "html", False)))
    if action == "welcome":
        from .welcome import run_welcome

        return run_welcome(config, workspace, ask=input, out=print)
    if action == "pair":
        return _home_pair_command(config, ui, workspace, terms, args, as_json)
    if action == "camera":
        return _home_camera_command(config, ui, workspace, terms, args, as_json)
    if action == "survey":
        return _home_survey_command(
            config,
            ui,
            workspace,
            terms,
            as_json,
            bool(getattr(args, "save", False)),
        )
    if action == "greenhouse":
        return _home_greenhouse_command(ui, terms, args, as_json)
    if action in (
        "incidents",
        "record",
        "pin",
        "clear",
        "unpin",
        "clip",
        "share",
        "sharing",
        "limits",
        "prune",
    ):
        return _home_evidence_command(
            config, ui, workspace, str(action), terms, args, as_json
        )
    if action == "setup":
        profile = str(getattr(args, "profile", "") or "").strip().lower()
        name = str(getattr(args, "name", "") or "")
        storage = getattr(args, "storage_gb", None)
        keep = getattr(args, "keep_days", None)
        interactive = not profile and sys.stdin.isatty() and not as_json
        if not profile and not interactive:
            ui.error("choose a place profile with --profile: " + ", ".join(PROFILE_KEYS))
            return 2
        try:
            if interactive:
                plan = _home_setup_plan(config, ui, workspace, interactive=True)
            else:
                plan = _home_setup_plan(
                    config,
                    ui,
                    workspace,
                    profile=profile,
                    name=name,
                    storage_gb=storage,
                    keep_days=keep,
                    interactive=False,
                )
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        except (ValueError, OSError) as exc:
            ui.error(str(exc))
            return 2
        if as_json:
            print(json.dumps(plan.as_dict(), indent=2))
            return 0
        ui.ok(f"saved place plan: {plan_path}")
        print()
        print("\n".join(_home_dashboard_lines(config, workspace)))
        return 0
    if action is None:
        action = "menu" if sys.stdin.isatty() and not as_json else "status"
    if action == "menu":
        return _home_menu(config, ui, workspace)
    snapshot = _home_snapshot(config, workspace)
    ledger = snapshot.get("ledger") or {}
    if as_json:
        plan = snapshot["plan"]
        payload = {
            "configured": plan is not None,
            "plan": plan.as_dict() if plan is not None else None,
            "ready_modules": [
                key for key, module in MODULES.items() if module.status == READY
            ],
            "wanted_planned_modules": list(plan.wanted_modules) if plan else [],
            "memory": snapshot["memory"],
            "library_files": snapshot["library_files"],
            "hub_peers": snapshot["hub_peers"],
            "companion": bool(getattr(config, "companion", True)),
            "notices": snapshot.get(
                "notices", {"unread": 0, "recent": [], "error": ""}
            ),
            "security": snapshot.get("security", {}),
            "pairing": snapshot.get("pairing", {}),
            "voice_call": snapshot.get("voice_call", {}),
            "ledger": ledger,
            "incidents": ledger.get("incidents", 0),
            "saved_clips": ledger.get("saved_clips", 0),
            "disk_used": ledger.get("disk_used", 0),
            "oldest_kept": ledger.get("oldest_kept"),
            "oldest_kept_iso": ledger.get("oldest_kept_iso"),
            "pinned_clips": ledger.get("pinned_clips", 0),
            "pinned_incidents": ledger.get("pinned_incidents", 0),
            "pruned_clips": ledger.get("pruned_clips", 0),
            "shared_incidents": ledger.get("shared_incidents", 0),
            "share_opted_in": ledger.get("share_opted_in", 0),
            "sharing_enabled": bool(ledger.get("sharing_enabled", False)),
        }
        if snapshot.get("ledger_error"):
            payload["ledger_error"] = snapshot["ledger_error"]
        print(json.dumps(payload, indent=2))
        return 0
    print("\n".join(_home_dashboard_lines(config, workspace, snapshot=snapshot)))
    return 0


