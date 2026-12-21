"""Talk to Your House: prioritized plain-speech status narrator.

Collects status from real local modules, puts stop-now items first, and turns
them into short plain sentences for speech. It does not call the network. If
you ask it to speak, it uses the existing local voice engine and says plainly
when no local voice is available.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Dict, List, Mapping, Optional

from . import decade_archive, evac_drills, machine_first_aid, phone_hub, rig_watcher
from . import round15_common as common
from . import voice

FILENAME = "house_narrator.json"


def _item(priority: int, item_id: str, source: str, plain: str, next_step: str = "") -> Dict[str, Any]:
    return {
        "priority": priority,
        "priority_word": {0: "now", 1: "soon", 2: "later", 3: "routine"}.get(priority, "later"),
        "id": item_id,
        "source": source,
        "plain": plain,
        "next_step": next_step,
    }


def _health_items(health_report: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not health_report:
        return rows
    for check in health_report.get("checks") or []:
        status = str(check.get("status") or "").lower()
        if status not in ("red", "yellow"):
            continue
        label = str(check.get("label") or check.get("id") or "Health check").strip()
        plain = str(check.get("plain") or check.get("detail") or label).strip()
        next_step = str(check.get("next_step") or "").strip()
        rows.append(_item(0 if status == "red" else 1, f"health-{check.get('id') or label}", "health", f"{label}. {plain}", next_step))
    return rows


def _phone_items(phone_report: Mapping[str, Any]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not phone_report.get("configured"):
        return rows
    ready = phone_report.get("hub_mode") or {}
    if not ready.get("ready"):
        rows.append(_item(2, "phone-hub-mode", "phone_hub", "Phone hub mode is not ready on this phone model.", str(ready.get("reason") or "Run the unboxing hub test.")))
    battery = phone_report.get("battery")
    if battery:
        for index, finding in enumerate(battery.get("findings") or []):
            if finding.get("level") == "green":
                continue
            priority = 0 if finding.get("level") == "red" else 1
            plain = str(finding.get("plain") or finding.get("finding") or "Phone battery check")
            rows.append(_item(priority, f"phone-battery-{finding.get('topic')}-{index}", "phone_hub", "Phone. " + plain, str(finding.get("next_step") or "")))
    npu = phone_report.get("npu") or {}
    last = npu.get("last_reading")
    if last and last.get("action") in ("COOL_DOWN", "REST"):
        priority = 0 if last.get("action") == "COOL_DOWN" else 1
        plain = "The phone is too hot for camera and AI work. Pause and let it cool." if last.get("action") == "COOL_DOWN" else "The phone AI chip needs a rest before the next burst."
        rows.append(_item(priority, "phone-npu", "phone_hub", plain, f"Follow the NPU rest plan: {int(npu.get('work_seconds', 20))} s work and {int(npu.get('rest_seconds', 60))} s rest."))
    return rows


def _local_items(workspace: Any, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []

    def unavailable(source: str, label: str, exc: Exception) -> None:
        # Never treat an unknown source as all-clear.
        rows.append(
            _item(
                2,
                f"source-{source}",
                "narrator",
                f"Could not read {label} status, so that part is unknown.",
                f"Check the local {label} state or run the tool again. Details: {str(exc)[:120]}",
            )
        )

    try:
        labels = machine_first_aid.check_labels(workspace, now=now)
        counts = labels.get("counts") or {}
        if counts.get("expired"):
            rows.append(_item(0, "machine-expired", "machine_first_aid", "A temporary machine repair is past its review date. Stop using that machine.", "Run offgrid machine-first-aid check and have a qualified person inspect it."))
        if counts.get("review_soon"):
            rows.append(_item(1, "machine-review", "machine_first_aid", "A temporary machine repair needs a review soon.", "Run offgrid machine-first-aid check."))
    except Exception as exc:
        unavailable("machine_first_aid", "machine repair labels", exc)
    try:
        drills = evac_drills.status(workspace, now=now)
        for row in drills.get("drills") or []:
            if row.get("due"):
                rows.append(_item(2, f"drill-{row['kind']}", "evac_drills", f"Your {row['kind']} evacuation drill is due for practice.", f"Run offgrid evac-drills script {row['kind']} and plan a safe practice."))
    except Exception as exc:
        unavailable("evac_drills", "evacuation drill", exc)
    try:
        rig = rig_watcher.status(workspace, now=now)
        rig_stage = str(rig.get("stage") or "observe")
        if rig.get("configured") and rig_stage in ("alerts_light", "light_track") and not rig.get("law_check_current"):
            rows.append(_item(0, "rig-watch-law", "rig_watcher", "Your rig watcher has an active stage but its law check is not current. Active alerts, lights, and tracking are blocked.", "Check current local camera and privacy rules, then record a new law check, or turn the stage back to observe."))
    except Exception as exc:
        unavailable("rig_watcher", "rig watcher", exc)
    try:
        archive = decade_archive.status(workspace, now=now)
        for row in archive.get("archives") or []:
            if row.get("verify_due"):
                rows.append(_item(2, f"archive-{row['id']}", "decade_archive", f"Your {row['name']} archive is due for a checksum check.", f"Run offgrid decade-archive verify {row['id']}."))
    except Exception as exc:
        unavailable("decade_archive", "decade archive", exc)
    return rows


def _shorten_speech(text: str, limit: int = 700) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= limit:
        return clean
    head = clean[:limit]
    cut = head.rfind(". ")
    if cut >= limit // 2:
        return head[: cut + 1] + " The rest is on screen."
    cut = head.rfind(" ")
    return (head[:cut] if cut > 0 else head).rstrip(" ,;:") + ". The rest is on screen."


def collect_items(
    workspace: Any,
    *,
    health_report: Optional[Mapping[str, Any]] = None,
    phone_report: Optional[Mapping[str, Any]] = None,
    now: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    phone = phone_report if phone_report is not None else phone_hub.status(workspace)
    rows = _health_items(health_report) + _phone_items(phone) + _local_items(workspace, now=now)
    order = {"health": 0, "phone_hub": 1, "machine_first_aid": 2, "rig_watcher": 3, "evac_drills": 4, "decade_archive": 5, "narrator": 6}
    rows.sort(key=lambda row: (int(row["priority"]), order.get(row["source"], 9), row["id"]))
    seen = set()
    unique: List[Dict[str, Any]] = []
    for row in rows:
        if row["id"] in seen:
            continue
        seen.add(row["id"])
        unique.append(row)
    return unique


def narrate(
    workspace: Any,
    *,
    health_report: Optional[Mapping[str, Any]] = None,
    phone_report: Optional[Mapping[str, Any]] = None,
    max_items: Any = 3,
    speak: bool = False,
    speaker: Optional[Callable[[str], Any]] = None,
    now: Optional[datetime] = None,
    save: bool = True,
) -> Dict[str, Any]:
    limit = int(common.as_number(max_items, "max items", low=1, high=6))
    items = collect_items(workspace, health_report=health_report, phone_report=phone_report, now=now)
    urgent = sum(1 for row in items if row["priority"] == 0)
    soon = sum(1 for row in items if row["priority"] == 1)
    selected = items[:limit]
    if urgent:
        headline = "Something needs action now."
    elif soon or items:
        headline = "Some things need attention."
    else:
        headline = "Everything looks OK right now."
    sentences: List[str] = ["OffGrid house status.", headline]
    for index, row in enumerate(selected):
        word = {0: "First", 1: "Next"}.get(index, "Also")
        sentence = str(row["plain"]).strip()
        if not sentence.endswith("."):
            sentence += "."
        sentences.append(f"{word}: {sentence}")
    hidden = len(items) - len(selected)
    if hidden > 0:
        sentences.append(f"There are {hidden} more items in the app.")
    speech_text = _shorten_speech(" ".join(sentences))
    record: Dict[str, Any] = {
        "schema": "offgrid.house-narration/1",
        "created_at": common.now_iso(now),
        "headline": headline,
        "overall": "red" if urgent else ("amber" if (soon or items) else "green"),
        "counts": {"now": urgent, "soon": soon, "total": len(items)},
        "items": items,
        "speech_text": speech_text,
        "spoken": False,
        "speak_message": "",
        "safer_note": "Stop-now items are read first. If a source could not be read, it is listed as unknown, not all-clear. This narration is general guidance, not legal, medical, or emergency advice. For danger to life, call your local emergency number.",
    }
    if speak:
        runner = speaker or voice.speak
        try:
            result = runner(speech_text)
            if isinstance(result, tuple) and len(result) == 2:
                ok, message = bool(result[0]), str(result[1] or "")
            else:
                ok, message = bool(result), ""
        except Exception as exc:  # no voice engine must never crash narration
            ok, message = False, f"local speech could not run: {exc}"
        record["spoken"] = ok
        record["speak_message"] = message if ok else (message or "No local voice engine was found. The plain speech text is ready on screen.")
    if save:
        state = common.load_state(workspace, FILENAME, lambda: {"last": None, "history": []})
        state["last"] = {key: record[key] for key in ("created_at", "headline", "overall", "counts", "speech_text", "spoken", "speak_message")}
        history = list(state.get("history") or [])
        history.append(state["last"])
        state["history"] = history[-20:]
        common.save_state(workspace, FILENAME, state)
    return record


def status(workspace: Any) -> Dict[str, Any]:
    state = common.load_state(workspace, FILENAME, lambda: {"last": None, "history": []})
    if not state.get("last"):
        return {"configured": False, "message": "No house narration saved yet. Run: offgrid house-narrator", "last": None, "history": []}
    return {"configured": True, "last": state["last"], "history": list(state.get("history") or []), "note": "Plain speech text is saved locally. OffGrid does not upload it."}


def format_narration(record: Mapping[str, Any]) -> List[str]:
    counts = record["counts"]
    lines = [
        "Talk to Your House: status narrator",
        f"Summary: {record['headline']} (now: {counts['now']}, soon: {counts['soon']}, total: {counts['total']})",
        "Plain speech:",
        "  " + str(record["speech_text"]),
    ]
    if record.get("spoken"):
        lines.append("Spoken: yes - " + str(record.get("speak_message") or "local voice finished."))
    elif record.get("speak_message"):
        lines.append("Spoken: no - " + str(record["speak_message"]))
    lines.append("Prioritized items:")
    if not record["items"]:
        lines.append("  No action items right now.")
    for row in record["items"]:
        lines.append(f"  [{row['priority_word'].upper()}] {row['plain']}")
        if row.get("next_step"):
            lines.append("     Next: " + row["next_step"])
    lines.append("Note: " + record["safer_note"])
    return lines
