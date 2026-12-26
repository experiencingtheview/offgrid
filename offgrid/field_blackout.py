"""Blackout Town Square: a local neighborhood board on the convoy mesh.

Blackout Town Square uses the same kit as Convoy Telepathy: the existing
``offgrid convoy`` pairing, the encrypted ``tp-`` radio envelope and the local
store-and-forward outbox.  Nothing here talks to the internet or a cloud.

Plain limits and ethics:

* OffGrid is not an emergency service.  Posts are neighbor reports and are not
  verified by OffGrid.  For fire, a downed power line, a medical emergency or
  carbon monoxide, call local emergency services.
* False alarms waste neighbors' time.  Press the blackout button only for a
  real outage that you want neighbors to know about.
* Sending needs town sharing turned on with explicit consent, and it can be
  turned off again at any time.  Receiving and reading the board work without
  sharing anything.
* Drills are tagged as drills.  A real blackout report is refused while a drill
  is running, so practice traffic and real needs do not mix.
* Last-heard times come from the last valid radio packet received.  They are
  not live tracking, and a stale or missing time can mean a rig is out of range
  or off.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .field_telepathy import (
    COVERAGE_NOTE,
    LAST_HEARD_NOTE,
    STALE_AFTER_SECONDS,
    Telepathy,
    TelepathyError,
)
from .private_state import (
    parse_iso_stamp,
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "blackout.json"
SCHEMA_VERSION = 1

MAX_TEXT = 500
MAX_NAME = 120
MAX_NOTE = 500
MAX_OWN_POSTS = 200
MAX_DRILL_HISTORY = 20
MAX_BOARD = 300

EVENTS = ("blackout", "checkin", "status", "need", "offer", "help", "resolved", "drill")
EVENT_LABELS = {
    "blackout": "Blackout report",
    "checkin": "Check-in",
    "status": "Status",
    "need": "Need",
    "offer": "Offer",
    "help": "Help",
    "resolved": "Resolved",
    "drill": "Drill",
}

STATUS_NOTE = (
    "Posts are neighbor reports. OffGrid did not verify them and is not an "
    "emergency service. False alarms waste neighbors' time. For a fire, a "
    "downed power line, a medical emergency or carbon monoxide, call local "
    "emergency services."
)

DRILL_NOTE = (
    "This is a drill. Every message is tagged as a drill. No real blackout is "
    "active. End the drill before a real blackout report."
)

PRIVACY_NOTE = (
    "Town posts and drill history stay in local state on this machine. No "
    "account, cloud service or telemetry is used. Posts travel only over your "
    "paired convoy radio and can be queued for store-and-forward."
)

SOURCE_IDS: Tuple[str, ...] = (
    "ready-power-outages",
    "redcross-generator-safety",
    "cdc-co",
    "cpsc-generator",
    "cdc-water-safe",
    "cdc-water-advisory",
    "nws-cold",
    "nws-heat",
    "ready-plan",
)

SAFETY: Dict[str, str] = {
    "why": (
        "A blackout brings carbon monoxide, fire, electrical, food and water "
        "hazards. Generators and fuel-burning devices can kill with invisible "
        "carbon monoxide. Backfeeding house wiring can shock utility workers "
        "and start fires. Food can spoil and floodwater can carry germs or "
        "live wires."
    ),
    "recognize": (
        "Headache, dizziness, weakness, nausea or confusion while a generator "
        "or fuel heater is running; a generator near a door, window or garage; "
        "a generator plugged into a wall outlet; downed lines; food above 40 F "
        "for two hours or more; floodwater; unsafe or cloudy stored water; "
        "extreme heat or cold in the home."
    ),
    "safe_procedure": (
        "Call local emergency services for fire, a downed line, carbon "
        "monoxide signs or a medical emergency, and follow dispatcher "
        "instructions. Stay away from downed power lines and report them. "
        "Never walk or drive into floodwater. Keep freezers and refrigerators "
        "closed: a refrigerator holds cold about 4 hours and a full freezer "
        "about 48 hours. Throw out food at 40 F or higher for two hours or "
        "more, when in doubt throw it out. Use a generator only outdoors and "
        "at least 20 feet from windows, doors and attached garages. Keep it "
        "dry, let it cool before refueling, plug appliances directly into it "
        "or use a heavy-duty outdoor extension cord, and never plug it into a "
        "wall outlet or house wiring. A permanent house connection needs an "
        "electrician and a transfer switch installed to code. Install working "
        "carbon monoxide alarms on every level. Do not use a gas stove or oven "
        "to heat the home. Use flashlights, not candles. Treat uncertain water: "
        "follow local boil-water or do-not-drink notices, and do not use "
        "containers that held toxic chemicals."
    ),
    "stop_and_get_help": (
        "Stop and call local emergency services for fire, smoke, a downed or "
        "damaged power line, suspected carbon monoxide poisoning, a medical "
        "emergency or extreme heat or cold danger. Follow dispatcher "
        "instructions. If you are unsure whether it is safe, get out and call "
        "for help."
    ),
    "sources": source_records(SOURCE_IDS),
}

_SAFE_MESSAGE_RE = re.compile(r"\s+")


class BlackoutError(ValueError):
    """A plain-language town square problem that the user can fix."""


class BlackoutRefused(BlackoutError):
    """An action was refused for safety, consent or drill rules."""


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = _SAFE_MESSAGE_RE.sub(" ", str(value).replace("\x00", " ")).strip()
    return text[:limit]


def _now_seconds(clock: Optional[Callable[[], float]] = None) -> float:
    try:
        value = float(clock()) if callable(clock) else time.time()
        if value != value:
            return time.time()
        return value
    except Exception:  # noqa: BLE001 - keep timing usable if a clock fails
        return time.time()


def _format_age(seconds: int) -> str:
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    return f"{hours} h {minutes} min ago"


def _freshness(last_heard_at: Any, now: float) -> Dict[str, Any]:
    stamp = parse_iso_stamp(last_heard_at)
    if stamp is None:
        return {
            "last_heard_at": "",
            "last_heard_age_seconds": None,
            "last_heard_display": "unknown",
            "freshness": "unknown",
        }
    age = max(0, int(now - stamp))
    if age <= STALE_AFTER_SECONDS:
        freshness = "fresh"
        display = _format_age(age)
    else:
        freshness = "stale"
        display = _format_age(age) + " - may be old"
    return {
        "last_heard_at": _clean(last_heard_at, 40),
        "last_heard_age_seconds": age,
        "last_heard_display": display,
        "freshness": freshness,
    }


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_drill() -> Dict[str, Any]:
    return {
        "active": False,
        "name": "",
        "scenario": "",
        "started_at": "",
        "posts_count": 0,
        "participants": [],
    }


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "active_blackout": False,
        "blackout_started_at": "",
        "own_posts": [],
        "drill": _empty_drill(),
        "drill_history": [],
    }


def _normalize_own_post(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, Mapping):
        return None
    event = _clean(row.get("event"), 20).lower()
    if event not in EVENTS:
        return None
    message_id = _clean(row.get("message_id"), 80)
    if not message_id:
        return None
    return {
        "message_id": message_id,
        "event": event,
        "text": _clean(row.get("text"), MAX_TEXT),
        "need": _clean(row.get("need"), MAX_TEXT),
        "offer": _clean(row.get("offer"), MAX_TEXT),
        "origin_id": _clean(row.get("origin_id"), 80),
        "origin_label": _clean(row.get("origin_label"), MAX_NAME) or "This rig",
        "drill": bool(row.get("drill")),
        "sent_at": _clean(row.get("sent_at"), 40),
        "received_at": _clean(row.get("received_at"), 40),
        "sent": bool(row.get("sent")),
        "queued": bool(row.get("queued")),
        "message": _clean(row.get("message"), 200),
    }


def _normalize_drill(row: Any) -> Dict[str, Any]:
    base = _empty_drill()
    if not isinstance(row, Mapping):
        return base
    base["active"] = bool(row.get("active"))
    base["name"] = _clean(row.get("name"), MAX_NAME)
    base["scenario"] = _clean(row.get("scenario"), MAX_TEXT)
    base["started_at"] = _clean(row.get("started_at"), 40)
    try:
        base["posts_count"] = max(0, int(row.get("posts_count") or 0))
    except (TypeError, ValueError):
        base["posts_count"] = 0
    participants = row.get("participants") if isinstance(row.get("participants"), list) else []
    base["participants"] = [
        _clean(item, MAX_NAME) for item in participants if _clean(item, MAX_NAME)
    ][:32]
    return base


def _normalize_history(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, Mapping):
        return None
    participants = row.get("participants") if isinstance(row.get("participants"), list) else []
    try:
        posts_count = max(0, int(row.get("posts_count") or 0))
    except (TypeError, ValueError):
        posts_count = 0
    return {
        "name": _clean(row.get("name"), MAX_NAME),
        "scenario": _clean(row.get("scenario"), MAX_TEXT),
        "started_at": _clean(row.get("started_at"), 40),
        "ended_at": _clean(row.get("ended_at"), 40),
        "posts_count": posts_count,
        "participants": [
            _clean(item, MAX_NAME) for item in participants if _clean(item, MAX_NAME)
        ][:32],
    }


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, _state_path(root))
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    state["active_blackout"] = bool(raw.get("active_blackout"))
    state["blackout_started_at"] = _clean(raw.get("blackout_started_at"), 40)
    own = raw.get("own_posts") if isinstance(raw.get("own_posts"), list) else []
    state["own_posts"] = [
        item for item in (_normalize_own_post(row) for row in own[:MAX_OWN_POSTS]) if item
    ]
    state["drill"] = _normalize_drill(raw.get("drill"))
    history = raw.get("drill_history") if isinstance(raw.get("drill_history"), list) else []
    state["drill_history"] = [
        item
        for item in (_normalize_history(row) for row in history[-MAX_DRILL_HISTORY:])
        if item
    ]
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    path = _state_path(root)
    if not safe_state_path(root, path):
        raise BlackoutError("the town square state path is not safe to write")
    write_private_json(
        root,
        path,
        state,
        error_cls=BlackoutError,
        invalid_message="the town square state path is not safe to write",
        failure_prefix="the town square state could not be saved",
    )


class TownSquare:
    """One rig's Blackout Town Square, built on Convoy Telepathy."""

    def __init__(
        self,
        root: Any,
        *,
        transport: Any = None,
        radio_path: Optional[Path] = None,
        clock: Optional[Callable[[], float]] = None,
        telepathy: Optional[Telepathy] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self.telepathy = telepathy or Telepathy(
            self.root,
            transport=transport,
            radio_path=radio_path,
            clock=clock,
        )

    # -- timestamps and logging ------------------------------------------
    def _now(self) -> str:
        return utc_stamp(self.clock)

    def _now_seconds(self) -> float:
        return _now_seconds(self.clock)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        try:
            log_record(
                self.root,
                category,
                "blackout",
                title,
                detail,
                meta=meta,
                clock=self.clock,
            )
        except (FieldLogError, OSError):
            pass

    # -- sharing ----------------------------------------------------------
    def share(self, enabled: bool, *, consent: bool = False) -> Dict[str, Any]:
        if enabled and not consent:
            raise BlackoutRefused(
                "Turning on town sharing needs your consent. It sends your posts "
                "to your paired convoy over the radio. Add --consent."
            )
        try:
            result = self.telepathy.share("town", bool(enabled), consent=bool(consent))
        except TelepathyError as exc:
            raise BlackoutRefused(str(exc)) from None
        self._log(
            "decision",
            f"{'Enabled' if enabled else 'Stopped'} town square sharing",
            "Sharing is controlled on this rig and can be turned off at any time.",
            enabled=bool(enabled),
        )
        shares = result.get("shares") or self.telepathy.shares()
        return {
            "ok": True,
            "enabled": bool(enabled),
            "shares": shares,
            "town_sharing": bool(shares.get("town")),
            "status_note": STATUS_NOTE,
        }

    def shares(self) -> Dict[str, bool]:
        return self.telepathy.shares()

    def _require_town_sharing(self) -> None:
        if not self.telepathy.shares().get("town"):
            raise BlackoutRefused(
                "Town sharing is off. Turn it on first with consent: "
                "offgrid blackout share --on --consent"
            )

    def _pairing_ids(self) -> Tuple[str, str]:
        data = self.telepathy.status()
        if not data.get("paired"):
            raise BlackoutRefused(
                "This rig is not paired. Create or join a convoy first: "
                "offgrid convoy create NAME"
            )
        rig = data.get("rig") or {}
        return _clean(rig.get("id"), 80), _clean(rig.get("label"), MAX_NAME) or "This rig"

    # -- own posts --------------------------------------------------------
    def _state_save(self, state: Mapping[str, Any]) -> None:
        _save_state(self.root, state)

    def _send_own(
        self,
        state: Dict[str, Any],
        event: str,
        *,
        text: str = "",
        need: str = "",
        offer: str = "",
        drill: bool = False,
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Send one own post and store it. Returns (own_post, saved_state)."""
        self._require_town_sharing()
        origin_id, origin_label = self._pairing_ids()
        now = self._now()
        try:
            result = self.telepathy.send_town(
                event, text=text, need=need, offer=offer, drill=bool(drill)
            )
        except TelepathyError as exc:
            raise BlackoutRefused(str(exc)) from None
        sent = bool(result.get("sent"))
        queued = bool(result.get("queued"))
        message = _clean(
            result.get("message"),
            200,
        ) or (
            "Sent to the convoy."
            if sent
            else "Radio link unavailable. Saved for store-and-forward."
        )
        own = {
            "message_id": _clean(result.get("message_id"), 80) or f"local-{now}",
            "event": event,
            "text": _clean(text, MAX_TEXT),
            "need": _clean(need, MAX_TEXT),
            "offer": _clean(offer, MAX_TEXT),
            "origin_id": origin_id,
            "origin_label": origin_label,
            "drill": bool(drill),
            "sent_at": now,
            "received_at": now,
            "sent": sent,
            "queued": queued,
            "message": message,
        }
        state["own_posts"].append(own)
        state["own_posts"] = state["own_posts"][-MAX_OWN_POSTS:]
        if drill and state["drill"].get("active"):
            state["drill"]["posts_count"] = int(state["drill"].get("posts_count") or 0) + 1
            participants = list(state["drill"].get("participants") or [])
            if origin_label and origin_label not in participants:
                participants.append(origin_label)
            state["drill"]["participants"] = participants[:32]
        self._state_save(state)
        self._log(
            "alert" if event in ("blackout", "need", "help") else "action",
            f"Town {EVENT_LABELS.get(event, event)} posted",
            text or need or offer,
            event=event,
            drill=bool(drill),
            sent=sent,
            queued=queued,
        )
        return own, state

    # -- blackout button --------------------------------------------------
    def press(
        self,
        *,
        text: Any = "",
        need: Any = "",
        offer: Any = "",
        at: Any = None,
    ) -> Dict[str, Any]:
        """The one-button blackout report."""
        state = _load_state(self.root)
        if state["drill"].get("active"):
            raise BlackoutRefused(
                "A drill is running. End the drill before a real blackout report."
            )
        clean_text = _clean(text, MAX_TEXT)
        clean_need = _clean(need, MAX_TEXT)
        clean_offer = _clean(offer, MAX_TEXT)
        if at is not None:
            self._log("notice", "Blackout button note", "Owner supplied a time.")
        own, state = self._send_own(
            state, "blackout", text=clean_text, need=clean_need, offer=clean_offer
        )
        state["active_blackout"] = True
        state["blackout_started_at"] = _clean(at, 40) if at else own["sent_at"]
        self._state_save(state)
        return {
            "ok": True,
            "action": "press",
            "active_blackout": True,
            "started_at": state["blackout_started_at"],
            "post": own,
            "sent": own["sent"],
            "queued": own["queued"],
            "message": (
                "Blackout report sent to the convoy. Neighbors still need to be in "
                "radio range to hear it."
                if own["sent"]
                else "Radio link unavailable. Saved for store-and-forward."
            ),
            "coverage_note": COVERAGE_NOTE,
            "last_heard_note": LAST_HEARD_NOTE,
            "status_note": STATUS_NOTE,
            "safety": SAFETY,
        }

    def resolve(self, *, note: Any = "") -> Dict[str, Any]:
        """Mark this rig's blackout resolved and tell the convoy if sharing is on."""
        state = _load_state(self.root)
        clean_note = _clean(note, MAX_TEXT)
        if not state.get("active_blackout"):
            status = self.status()
            status["action"] = "resolve"
            status["message"] = "No blackout is active on this rig."
            return status
        state["active_blackout"] = False
        started = state.get("blackout_started_at") or ""
        state["blackout_started_at"] = ""
        share_on = bool(self.telepathy.shares().get("town"))
        own = None
        message = "Blackout marked resolved locally. Town sharing is off, so no resolved message was sent."
        if share_on:
            text = clean_note or "Power is back on for this rig."
            try:
                own, state = self._send_own(state, "resolved", text=text)
                if own["sent"]:
                    message = "Blackout marked resolved and sent to the convoy."
                else:
                    message = "Blackout marked resolved. Radio link unavailable; the resolved message is saved for store-and-forward."
            except BlackoutError:
                self._state_save(state)
                message = "Blackout marked resolved locally. The resolved message could not be sent."
        else:
            self._state_save(state)
        self._log(
            "decision",
            "Blackout resolved",
            clean_note,
            started_at=started,
            sent=bool(own and own.get("sent")),
        )
        return {
            "ok": True,
            "action": "resolve",
            "active_blackout": False,
            "started_at": started,
            "post": own,
            "sent": bool(own and own.get("sent")),
            "queued": bool(own and own.get("queued")),
            "message": message,
            "coverage_note": COVERAGE_NOTE,
            "status_note": STATUS_NOTE,
            "safety": SAFETY,
        }

    def is_blackout(self) -> bool:
        return bool(_load_state(self.root).get("active_blackout"))

    # -- general posts and drills ----------------------------------------
    def post(
        self,
        event: Any,
        *,
        text: Any = "",
        need: Any = "",
        offer: Any = "",
        drill: bool = False,
        at: Any = None,
    ) -> Dict[str, Any]:
        name = _clean(event, 20).lower()
        if name not in EVENTS:
            raise BlackoutError(
                "choose an event: " + ", ".join(EVENTS)
            )
        clean_text = _clean(text, MAX_TEXT)
        clean_need = _clean(need, MAX_TEXT)
        clean_offer = _clean(offer, MAX_TEXT)
        if not (clean_text or clean_need or clean_offer):
            raise BlackoutError("write text, a need or an offer for the post")
        state = _load_state(self.root)
        active_drill = bool(state["drill"].get("active"))
        if drill:
            if not active_drill:
                raise BlackoutRefused(
                    "No drill is running. Start one first: offgrid blackout drill-start"
                )
        else:
            if active_drill and name in ("blackout", "need", "offer", "help"):
                raise BlackoutRefused(
                    "A drill is running. Use --drill for a drill post or end the "
                    "drill before a real blackout, need, offer or help post."
                )
        if at is not None:
            self._log("notice", "Town post time note", "Owner supplied a time.")
        own, state = self._send_own(
            state,
            name,
            text=clean_text,
            need=clean_need,
            offer=clean_offer,
            drill=bool(drill),
        )
        return {
            "ok": True,
            "action": "post",
            "post": own,
            "sent": own["sent"],
            "queued": own["queued"],
            "message": (
                "Post sent to the convoy."
                if own["sent"]
                else "Radio link unavailable. Saved for store-and-forward."
            ),
            "drill": bool(drill),
            "coverage_note": COVERAGE_NOTE,
            "status_note": STATUS_NOTE,
        }

    def drill_start(self, name: Any = "", *, scenario: Any = "") -> Dict[str, Any]:
        state = _load_state(self.root)
        if state["drill"].get("active"):
            raise BlackoutRefused(
                "A drill is already running. End it first: offgrid blackout drill-end"
            )
        drill_name = _clean(name, MAX_NAME) or "Blackout drill"
        drill = _empty_drill()
        drill["active"] = True
        drill["name"] = drill_name
        drill["scenario"] = _clean(scenario, MAX_TEXT)
        drill["started_at"] = self._now()
        state["drill"] = drill
        self._state_save(state)
        self._log(
            "decision",
            "Blackout drill started",
            drill["scenario"],
            name=drill_name,
        )
        return {
            "ok": True,
            "action": "drill-start",
            "drill": dict(drill),
            "drill_active": True,
            "message": DRILL_NOTE,
            "status_note": STATUS_NOTE,
        }

    def drill_end(self) -> Dict[str, Any]:
        state = _load_state(self.root)
        drill = state["drill"]
        if not drill.get("active"):
            raise BlackoutRefused(
                "No drill is running. Start one with: offgrid blackout drill-start"
            )
        ended = dict(drill)
        ended["active"] = False
        ended["ended_at"] = self._now()
        history = list(state.get("drill_history") or [])
        history.append(ended)
        state["drill_history"] = history[-MAX_DRILL_HISTORY:]
        state["drill"] = _empty_drill()
        self._state_save(state)
        self._log(
            "decision",
            "Blackout drill ended",
            ended.get("name") or "Blackout drill",
            posts_count=ended.get("posts_count", 0),
        )
        summary = _normalize_history(ended)
        return {
            "ok": True,
            "action": "drill-end",
            "drill": summary,
            "drill_active": False,
            "history_count": len(state["drill_history"]),
            "message": "Drill ended. Real blackout reports are allowed again.",
            "status_note": STATUS_NOTE,
        }

    def drill_status(self) -> Dict[str, Any]:
        state = _load_state(self.root)
        drill = dict(state["drill"])
        return {
            "ok": True,
            "drill_active": bool(drill.get("active")),
            "drill": drill,
            "history": [dict(item) for item in state.get("drill_history") or []],
            "history_count": len(state.get("drill_history") or []),
            "drill_note": DRILL_NOTE,
            "status_note": STATUS_NOTE,
        }

    # -- receiving and flushing ------------------------------------------
    def receive(self) -> Dict[str, Any]:
        try:
            result = self.telepathy.receive()
        except TelepathyError as exc:
            raise BlackoutRefused(str(exc)) from None
        accepted = [
            dict(item) for item in (result.get("accepted") or []) if item.get("kind") == "town"
        ]
        state = _load_state(self.root)
        if accepted and state["drill"].get("active"):
            changed = False
            drill = state["drill"]
            for packet in accepted:
                if not packet.get("drill"):
                    continue
                drill["posts_count"] = int(drill.get("posts_count") or 0) + 1
                participants = list(drill.get("participants") or [])
                label = _clean(packet.get("origin_label"), MAX_NAME) or "Neighbor"
                if label not in participants:
                    participants.append(label)
                drill["participants"] = participants[:32]
                changed = True
            if changed:
                self._state_save(state)
        board_rows = self.board(include_drill=True)
        drill_active = bool(state["drill"].get("active"))
        message = (
            f"Received {len(accepted)} town post(s)."
            if accepted
            else "No new town posts were heard."
        )
        if result.get("queued"):
            message += f" {result.get('queued')} relay message(s) saved for later."
        if result.get("error"):
            message = str(result.get("error"))
        return {
            "ok": bool(result.get("ok", True)),
            "action": "receive",
            "accepted": accepted,
            "town_accepted": len(accepted),
            "rejected": result.get("rejected") or {},
            "duplicates": int(result.get("duplicates") or 0),
            "relayed": int(result.get("relayed") or 0),
            "queued": int(result.get("queued") or 0),
            "board_count": len([row for row in board_rows if not row.get("drill")]),
            "drill_active": drill_active,
            "message": message,
            "coverage_note": COVERAGE_NOTE,
            "last_heard_note": LAST_HEARD_NOTE,
            "status_note": STATUS_NOTE,
        }

    def flush(self) -> Dict[str, Any]:
        try:
            result = self.telepathy.flush()
        except TelepathyError as exc:
            raise BlackoutRefused(str(exc)) from None
        sent = 0
        if isinstance(result, Mapping):
            sent = int(result.get("sent") or result.get("sent_outbox") or 0)
        state = _load_state(self.root)
        remaining = {
            str(row.get("message_id") or "")
            for row in self.telepathy.outbox()
            if isinstance(row, Mapping)
        }
        updated = 0
        for own in state["own_posts"]:
            if own.get("queued") and own.get("message_id") not in remaining:
                own["queued"] = False
                own["sent"] = True
                own["message"] = "Sent after retry."
                updated += 1
        if updated:
            self._state_save(state)
            self._log(
                "action",
                "Flushed queued town posts",
                f"{updated} own post(s) sent after retry.",
            )
        return {
            "ok": True,
            "action": "flush",
            "sent": sent,
            "own_posts_updated": updated,
            "result": dict(result) if isinstance(result, Mapping) else {},
            "message": "Retried saved radio messages.",
            "coverage_note": COVERAGE_NOTE,
        }

    # -- board and status -------------------------------------------------
    def _neighbor_entry(
        self,
        packet: Mapping[str, Any],
        peers_by_id: Mapping[str, Mapping[str, Any]],
        now: float,
    ) -> Dict[str, Any]:
        fields = packet.get("fields") if isinstance(packet.get("fields"), Mapping) else {}
        event = _clean(fields.get("event"), 20).lower()
        if event not in EVENTS:
            event = "status"
        origin_id = _clean(packet.get("origin_id"), 80)
        peer = peers_by_id.get(origin_id)
        heard_at = ""
        if isinstance(peer, Mapping):
            heard_at = peer.get("last_heard_at") or ""
        if not heard_at:
            heard_at = packet.get("received_at") or ""
        timing = _freshness(heard_at, now)
        return {
            "message_id": _clean(packet.get("message_id"), 80),
            "event": event,
            "text": _clean(fields.get("text"), MAX_TEXT),
            "need": _clean(fields.get("need"), MAX_TEXT),
            "offer": _clean(fields.get("offer"), MAX_TEXT),
            "origin_id": origin_id,
            "origin_label": _clean(packet.get("origin_label"), MAX_NAME) or "Neighbor",
            "this_rig": False,
            "drill": bool(packet.get("drill")),
            "sent_at": _clean(packet.get("sent_at"), 40),
            "received_at": _clean(packet.get("received_at"), 40),
            **timing,
            "verified_by_offgrid": False,
            "note": "Neighbor report. OffGrid did not verify this post.",
        }

    def _own_entry(self, own: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "message_id": own.get("message_id", ""),
            "event": own.get("event", "status"),
            "text": own.get("text", ""),
            "need": own.get("need", ""),
            "offer": own.get("offer", ""),
            "origin_id": own.get("origin_id", ""),
            "origin_label": own.get("origin_label", "") or "This rig",
            "this_rig": True,
            "drill": bool(own.get("drill")),
            "sent_at": own.get("sent_at", ""),
            "received_at": own.get("received_at", ""),
            "last_heard_at": "",
            "last_heard_age_seconds": None,
            "last_heard_display": "this rig",
            "freshness": "this_rig",
            "sent": bool(own.get("sent")),
            "queued": bool(own.get("queued")),
            "verified_by_offgrid": False,
            "note": (
                "This rig's post. OffGrid did not verify the report."
                if not own.get("drill")
                else "This rig's drill post. This is a drill."
            ),
        }

    def board(self, *, include_drill: bool = False, limit: int = 100) -> List[Dict[str, Any]]:
        state = _load_state(self.root)
        now = self._now_seconds()
        peers_by_id = {str(peer.get("id")): peer for peer in self.telepathy.peers()}
        rows: List[Dict[str, Any]] = []
        seen: set = set()
        for own in state["own_posts"]:
            entry = self._own_entry(own)
            key = entry["message_id"]
            if key in seen:
                continue
            seen.add(key)
            rows.append(entry)
        for packet in self.telepathy.packets(kind="town", include_drill=True):
            entry = self._neighbor_entry(packet, peers_by_id, now)
            key = entry["message_id"]
            if not key or key in seen:
                continue
            seen.add(key)
            rows.append(entry)
        if not include_drill:
            rows = [row for row in rows if not row.get("drill")]
        rows.sort(
            key=lambda row: (str(row.get("sent_at") or ""), str(row.get("received_at") or "")),
            reverse=True,
        )
        try:
            count = max(1, min(MAX_BOARD, int(limit)))
        except (TypeError, ValueError):
            count = 100
        return rows[:count]

    def peers(self) -> List[Dict[str, Any]]:
        return self.telepathy.peers()

    def safety(self) -> Dict[str, Any]:
        return {
            "why": SAFETY["why"],
            "recognize": SAFETY["recognize"],
            "safe_procedure": SAFETY["safe_procedure"],
            "stop_and_get_help": SAFETY["stop_and_get_help"],
            "sources": source_records(SOURCE_IDS),
        }

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def outbox(self) -> List[Dict[str, Any]]:
        return self.telepathy.outbox()

    def status(self) -> Dict[str, Any]:
        state = _load_state(self.root)
        tele = self.telepathy.status()
        real_board = self.board(include_drill=False)
        counts: Dict[str, int] = {}
        for row in real_board:
            event = str(row.get("event") or "status")
            counts[event] = counts.get(event, 0) + 1
        drill = dict(state["drill"])
        active_drill = bool(drill.get("active"))
        return {
            "ok": True,
            "paired": bool(tele.get("paired")),
            "rig": tele.get("rig"),
            "convoy": tele.get("convoy"),
            "message": tele.get("message", ""),
            "shares": self.telepathy.shares(),
            "town_sharing": bool(self.telepathy.shares().get("town")),
            "active_blackout": bool(state.get("active_blackout")),
            "blackout_started_at": state.get("blackout_started_at", ""),
            "drill": drill,
            "drill_active": active_drill,
            "drill_history": [dict(item) for item in state.get("drill_history") or []],
            "drill_history_count": len(state.get("drill_history") or []),
            "board_count": len(real_board),
            "board_counts": counts,
            "board": real_board[:20],
            "own_posts": [dict(item) for item in state["own_posts"][-20:]],
            "peers": self.peers(),
            "outbox_count": len(self.telepathy.outbox()),
            "drill_note": DRILL_NOTE,
            "coverage_note": COVERAGE_NOTE,
            "last_heard_note": LAST_HEARD_NOTE,
            "status_note": STATUS_NOTE,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    # -- formatting -------------------------------------------------------
    def format_board(self, rows: Sequence[Mapping[str, Any]], *, include_drill: bool = False) -> str:
        if not rows:
            return "No town posts yet." + (" Drill posts are hidden unless you ask for them." if not include_drill else "")
        lines: List[str] = []
        if any(row.get("drill") for row in rows):
            lines.append("DRILL: " + DRILL_NOTE)
        for row in rows:
            tag = " [DRILL]" if row.get("drill") else ""
            who = "This rig" if row.get("this_rig") else str(row.get("origin_label") or "Neighbor")
            label = EVENT_LABELS.get(str(row.get("event") or "status"), str(row.get("event") or "status"))
            parts = [part for part in (row.get("text"), row.get("need"), row.get("offer")) if part]
            body = " | ".join(str(part) for part in parts) or "(no text)"
            heard = str(row.get("last_heard_display") or "unknown")
            if row.get("this_rig"):
                timing = "this rig"
            else:
                timing = f"last heard {heard}"
            lines.append(f"- {row.get('sent_at', '')} {who}{tag} [{label}]: {body} ({timing})")
        lines.append(
            "Neighbor reports are not verified by OffGrid. For fire, a downed line, "
            "a medical emergency or carbon monoxide, call local emergency services."
        )
        return "\n".join(lines)

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines: List[str] = []
        if not data.get("paired"):
            lines.append(str(data.get("message") or "This rig is not paired. Create or join a convoy first: offgrid convoy create NAME"))
            lines.append("Town sharing: " + ("on" if data.get("town_sharing") else "off"))
            lines.append(str(data.get("status_note") or STATUS_NOTE))
            return "\n".join(lines)
        convoy = data.get("convoy") or {}
        lines.append(f"Town square for {convoy.get('name', 'convoy')} (channel {convoy.get('channel', '')})")
        lines.append("Town sharing: " + ("on" if data.get("town_sharing") else "off"))
        if data.get("active_blackout"):
            lines.append(f"Blackout report: ACTIVE since {data.get('blackout_started_at', '')}")
        else:
            lines.append("Blackout report: not active on this rig")
        if data.get("drill_active"):
            drill = data.get("drill") or {}
            lines.append(f"DRILL ACTIVE: {drill.get('name', 'Blackout drill')} (posts: {drill.get('posts_count', 0)})")
            lines.append(DRILL_NOTE)
        else:
            lines.append("Drill: not active")
        counts = data.get("board_counts") or {}
        summary = ", ".join(f"{key}: {value}" for key, value in sorted(counts.items())) or "none"
        lines.append(f"Board posts (not drill): {data.get('board_count', 0)} ({summary})")
        board_rows = data.get("board") or []
        if board_rows:
            lines.append(self.format_board(board_rows))
        peers = data.get("peers") or []
        if peers:
            lines.append("Neighbors last heard:")
            for peer in peers:
                lines.append(
                    f"  - {peer.get('label', 'Neighbor')}: last heard "
                    f"{peer.get('last_heard_display', 'unknown')} ({peer.get('freshness', 'unknown')})"
                )
        lines.append(str(data.get("last_heard_note") or LAST_HEARD_NOTE))
        lines.append(str(data.get("status_note") or STATUS_NOTE))
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "share",
            "press",
            "resolve",
            "post",
            "board",
            "receive",
            "flush",
            "drill-start",
            "drill-end",
            "drill-status",
            "peers",
            "status",
            "safety",
            "sources",
        ],
        help="share, press, resolve, post, board, receive, flush, drill-start, drill-end, drill-status, peers, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="post text, share on/off or drill name")
    parser.add_argument("--event", "--kind", dest="event", default="status", help="post event: blackout, checkin, status, need, offer, help, resolved or drill")
    parser.add_argument("--text", default="", help="post text")
    parser.add_argument("--need", default="", help="what this rig needs")
    parser.add_argument("--offer", default="", help="what this rig can offer")
    parser.add_argument("--note", default="", help="short note for resolve or drill")
    parser.add_argument("--on", dest="share_on", action="store_true", help="share: turn town sharing on (needs --consent)")
    parser.add_argument("--off", dest="share_off", action="store_true", help="share: turn town sharing off")
    parser.add_argument("--consent", action="store_true", help="consent to send town posts over the radio")
    parser.add_argument("--drill", action="store_true", help="tag this post as a drill post")
    parser.add_argument("--scenario", default="", help="drill-start: scenario text")
    parser.add_argument("--include-drill", dest="include_drill", action="store_true", help="board: include drill posts")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")
    parser.add_argument(
        "--radio",
        default="",
        help="shared local radio file path for multi-rig testing or a local bridge",
    )


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _print_board(rows: Sequence[Mapping[str, Any]], *, include_drill: bool) -> None:
    if not rows:
        print("No town posts yet." + (" Drill posts are hidden unless you ask for them." if not include_drill else ""))
        return
    if any(row.get("drill") for row in rows):
        print("DRILL: " + DRILL_NOTE)
    for row in rows:
        tag = " [DRILL]" if row.get("drill") else ""
        who = "This rig" if row.get("this_rig") else str(row.get("origin_label") or "Neighbor")
        label = EVENT_LABELS.get(str(row.get("event") or "status"), str(row.get("event") or "status"))
        parts = [part for part in (row.get("text"), row.get("need"), row.get("offer")) if part]
        body = " | ".join(str(part) for part in parts) or "(no text)"
        timing = "this rig" if row.get("this_rig") else f"last heard {row.get('last_heard_display', 'unknown')}"
        print(f"- {row.get('sent_at', '')} {who}{tag} [{label}]: {body} ({timing})")
    print(
        "Neighbor reports are not verified by OffGrid. For fire, a downed line, "
        "a medical emergency or carbon monoxide, call local emergency services."
    )


def _print_peers(rows: Sequence[Mapping[str, Any]]) -> None:
    if not rows:
        print("No neighbors heard yet. Last heard is unknown until a valid packet arrives.")
        return
    for peer in rows:
        print(
            f"- {peer.get('label', 'Neighbor')}: last heard "
            f"{peer.get('last_heard_display', 'unknown')} ({peer.get('freshness', 'unknown')})"
        )
    print(LAST_HEARD_NOTE)


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    try:
        workspace.mkdir(parents=True, exist_ok=True)
        radio_path = Path(args.radio).expanduser() if str(getattr(args, "radio", "") or "").strip() else None
        square = TownSquare(workspace, radio_path=radio_path)
        action = getattr(args, "action", "status") or "status"
        as_json = bool(getattr(args, "json", False))
        value = _clean(getattr(args, "value", ""), MAX_TEXT)

        if action == "share":
            enabled: Optional[bool] = None
            if bool(getattr(args, "share_on", False)):
                enabled = True
            if bool(getattr(args, "share_off", False)):
                enabled = False
            if enabled is None and value:
                lowered = value.lower()
                if lowered == "on":
                    enabled = True
                elif lowered == "off":
                    enabled = False
            if enabled is None:
                print("Use: offgrid blackout share --on --consent | --off")
                return 2
            data = square.share(enabled, consent=bool(getattr(args, "consent", False)))
            if as_json:
                _print_json(data)
            else:
                print("Town sharing is " + ("on." if data["enabled"] else "off."))
                print(STATUS_NOTE)
            return 0

        if action == "press":
            data = square.press(
                text=getattr(args, "text", "") or value,
                need=getattr(args, "need", ""),
                offer=getattr(args, "offer", ""),
            )
            if as_json:
                _print_json(data)
            else:
                print(data["message"])
                if data.get("active_blackout"):
                    print("Blackout report is ACTIVE on this rig. Resolve it when power returns: offgrid blackout resolve")
                print(data["coverage_note"])
                print(STATUS_NOTE)
            return 0

        if action == "resolve":
            data = square.resolve(note=getattr(args, "note", "") or value)
            if as_json:
                _print_json(data)
            else:
                print(data.get("message") or "Blackout resolved.")
            return 0

        if action == "post":
            event = getattr(args, "event", "status") or "status"
            data = square.post(
                event,
                text=getattr(args, "text", "") or value,
                need=getattr(args, "need", ""),
                offer=getattr(args, "offer", ""),
                drill=bool(getattr(args, "drill", False)),
            )
            if as_json:
                _print_json(data)
            else:
                prefix = "DRILL: " if data.get("drill") else ""
                print(prefix + str(data.get("message") or "Posted."))
                print(STATUS_NOTE)
            return 0

        if action == "board":
            include_drill = bool(getattr(args, "include_drill", False))
            rows = square.board(include_drill=include_drill)
            if as_json:
                _print_json({"ok": True, "include_drill": include_drill, "posts": rows, "status_note": STATUS_NOTE})
            else:
                old_helper = square.format_board(rows, include_drill=include_drill)
                print(old_helper)
            return 0

        if action == "receive":
            data = square.receive()
            if as_json:
                _print_json(data)
            else:
                print(data["message"])
                if data.get("drill_active"):
                    print(DRILL_NOTE)
                print(data.get("last_heard_note") or LAST_HEARD_NOTE)
            return 0 if data.get("ok") else 1

        if action == "flush":
            data = square.flush()
            if as_json:
                _print_json(data)
            else:
                print(data.get("message") or "Retried saved radio messages.")
                print(f"Sent {data.get('sent', 0)} saved message(s).")
            return 0

        if action == "drill-start":
            data = square.drill_start(
                value or getattr(args, "note", ""),
                scenario=getattr(args, "scenario", ""),
            )
            if as_json:
                _print_json(data)
            else:
                drill = data.get("drill") or {}
                print(f"Drill started: {drill.get('name', 'Blackout drill')}")
                if drill.get("scenario"):
                    print(drill["scenario"])
                print(DRILL_NOTE)
            return 0

        if action == "drill-end":
            data = square.drill_end()
            if as_json:
                _print_json(data)
            else:
                drill = data.get("drill") or {}
                print(
                    f"Drill ended: {drill.get('name', 'Blackout drill')} "
                    f"({drill.get('posts_count', 0)} drill post(s))."
                )
                print(data["message"])
            return 0

        if action == "drill-status":
            data = square.drill_status()
            if as_json:
                _print_json(data)
            else:
                if data.get("drill_active"):
                    drill = data.get("drill") or {}
                    print(f"DRILL ACTIVE: {drill.get('name', 'Blackout drill')} ({drill.get('posts_count', 0)} post(s))")
                    print(DRILL_NOTE)
                else:
                    print("No drill is running.")
                history = data.get("history") or []
                print(f"Past drills kept: {len(history)}")
                for item in history[-5:]:
                    print(
                        f"  - {item.get('name', 'Blackout drill')} "
                        f"{item.get('started_at', '')} to {item.get('ended_at', '')} "
                        f"({item.get('posts_count', 0)} post(s))"
                    )
            return 0

        if action == "peers":
            rows = square.peers()
            if as_json:
                _print_json({"ok": True, "peers": rows, "last_heard_note": LAST_HEARD_NOTE})
            else:
                _print_peers(rows)
            return 0

        if action == "safety":
            data = square.safety()
            if as_json:
                _print_json(data)
            else:
                print("Why: " + data["why"])
                print("Recognize: " + data["recognize"])
                print("Safe procedure: " + data["safe_procedure"])
                print("Stop and get help: " + data["stop_and_get_help"])
                for source in data.get("sources") or []:
                    print(f"- {source.get('publisher')}: {source.get('title')} ({source.get('url')})")
            return 0

        if action == "sources":
            rows = square.sources()
            if as_json:
                _print_json({"ok": True, "sources": rows})
            else:
                for source in rows:
                    print(f"- {source.get('publisher')}: {source.get('title')} ({source.get('url')})")
            return 0

        data = square.status()
        if as_json:
            _print_json(data)
        else:
            print(square.format_status(data))
        return 0
    except BlackoutRefused as exc:
        print(f"Town square refused: {exc}")
        return 1
    except (BlackoutError, OSError) as exc:
        print(f"Town square could not finish: {exc}")
        return 2
