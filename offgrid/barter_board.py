"""Barter Board: local offers and wants with revocable consent and local matching.

The board stores listings only on this device. It needs explicit consent before
saving a board name, listing, or contact method. It sends no messages, has no
prices, payments, or uploads, and keeps closed listings instead of deleting them.
Revoking consent hides details and blocks new listings while keeping records.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Optional

from . import round4_common as common
from . import safety_cards

FILENAME = "barter_board.json"
SCHEMA = "offgrid.barter-board/1"
KINDS = ("offer", "want")
STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "have", "need", "want", "offer",
    "offering", "looking", "good", "working", "used", "old", "new", "some", "any", "can",
    "will", "your", "you", "our", "are", "but", "not", "all", "one", "two", "into", "about",
}

BarterError = common.Round4Error


def _empty() -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "enabled": False,
        "consent_at": "",
        "revoked_at": "",
        "board_name": "",
        "listings": [],
        "next_listing": 1,
        "updated_at": "",
    }


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, _empty)


def _require_enabled(state: Dict[str, Any], action: str = "change this barter board") -> None:
    if state.get("enabled") is not True:
        raise BarterError(
            f"Explicit consent is needed before you can {action}. Run: offgrid barter-board start \"BOARD NAME\" --consent"
        )


def start(workspace: Any, name: Any, *, consent: bool = False, now: Optional[datetime] = None) -> Dict[str, Any]:
    if not consent:
        raise BarterError("Explicit consent is required to save a local barter board and contact details. Pass --consent.")
    board = common.clean_text(name, 100, "board name", required=True)
    state = _state(workspace)
    stamp = common.now_iso(now)
    state["enabled"] = True
    common.record_consent_event(state, enabled=True, moment=now)
    state["board_name"] = board
    state.setdefault("listings", [])
    state["updated_at"] = stamp
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Barter board enabled: {board}. Details stay local. OffGrid sends nothing and handles no money; consent can be revoked at any time.",
        "enabled": True,
        "board_name": board,
        "consent_at": state["consent_at"],
        "consent_events": list(state.get("consent_events") or []),
        "safety": safety_cards.get_card("community_watch"),
    }


def add_listing(
    workspace: Any,
    kind: Any,
    item: Any,
    *,
    details: Any = "",
    contact: Any = "",
    expires_on: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    _require_enabled(state, "add a listing")
    kind_key = str(kind or "").strip().lower()
    if kind_key not in KINDS:
        raise BarterError("listing kind must be offer or want")
    title = common.clean_text(item, 120, "item or service", required=True)
    detail_text = common.clean_text(details, 500, "details")
    contact_text = common.clean_text(contact, 120, "contact method", required=True)
    expires = ""
    if expires_on not in (None, ""):
        parsed = common.parse_date(expires_on, "expires on")
        if parsed < common.today(now):
            raise BarterError("expires-on date cannot be in the past")
        expires = parsed.isoformat()
    listing = {
        "id": f"listing-{int(state.get('next_listing', 1))}",
        "kind": kind_key,
        "item": title,
        "details": detail_text,
        "contact": contact_text,
        "expires_on": expires,
        "status": "open",
        "created_at": common.now_iso(now),
        "closed_at": "",
        "close_note": "",
    }
    state["next_listing"] = int(state.get("next_listing", 1)) + 1
    state.setdefault("listings", []).append(listing)
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Saved {kind_key} {listing['id']}: {title}. No message was sent and no price or payment is recorded.",
        "listing": listing,
        "safety": safety_cards.get_card("community_watch"),
    }


def _find(state: Dict[str, Any], listing_id: Any) -> Dict[str, Any]:
    key = str(listing_id or "").strip().lower()
    if not key:
        raise BarterError("give a listing id, for example listing-1")
    for row in state.get("listings") if isinstance(state.get("listings"), list) else []:
        if isinstance(row, dict) and str(row.get("id", "")).lower() == key:
            return row
    raise BarterError(f"unknown listing id: {listing_id}")


def _rows(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = state.get("listings") if isinstance(state.get("listings"), list) else []
    return [dict(row) for row in rows if isinstance(row, dict)]


def _state_for(row: Dict[str, Any], today: Any) -> str:
    if str(row.get("status") or "open") == "closed":
        return "closed"
    expires = str(row.get("expires_on") or "")
    if expires:
        try:
            if common.parse_date(expires, "expires on") < today:
                return "expired"
        except common.Round4Error:
            return "invalid"
    return "open"


def list_listings(workspace: Any, *, kind: str = "", now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    _require_enabled(state, "view the barter board")
    today = common.today(now)
    filter_kind = str(kind or "").strip().lower()
    if filter_kind and filter_kind not in KINDS:
        raise BarterError("kind filter must be offer or want")
    rows = []
    for row in _rows(state):
        item_state = _state_for(row, today)
        if filter_kind and str(row.get("kind") or "") != filter_kind:
            continue
        rows.append({**row, "state": item_state})
    card = safety_cards.get_card("community_watch")
    return {
        "schema": SCHEMA,
        "board_name": str(state.get("board_name") or ""),
        "count": len(rows),
        "listings": rows,
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Local listings only. No prices, money, payments, uploads, or messages. Meet in a public place, bring a friend if you can, inspect goods before trading, and keep personal details minimal.",
    }


def _words(text: str) -> List[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [word for word in words if len(word) >= 3 and word not in STOPWORDS]


def match(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    _require_enabled(state, "match listings")
    today = common.today(now)
    rows = [row for row in _rows(state) if _state_for(row, today) == "open"]
    offers = [row for row in rows if str(row.get("kind") or "") == "offer"]
    wants = [row for row in rows if str(row.get("kind") or "") == "want"]
    pairs: List[Dict[str, Any]] = []
    for offer in offers:
        offer_words = set(_words(str(offer.get("item") or "") + " " + str(offer.get("details") or "")))
        for want in wants:
            want_words = set(_words(str(want.get("item") or "") + " " + str(want.get("details") or "")))
            shared = sorted(offer_words & want_words)
            if not shared:
                continue
            pairs.append(
                {
                    "offer_id": offer.get("id", ""),
                    "offer_item": offer.get("item", ""),
                    "want_id": want.get("id", ""),
                    "want_item": want.get("item", ""),
                    "shared_words": shared,
                    "score": len(shared),
                    "next_step": "Possible local match. Look up contact details with list, then talk directly and agree the trade. OffGrid sent nothing.",
                }
            )
    pairs.sort(key=lambda row: (-row["score"], str(row["offer_id"]), str(row["want_id"])))
    limited = pairs[:20]
    card = safety_cards.get_card("community_watch")
    return {
        "schema": SCHEMA,
        "board_name": str(state.get("board_name") or ""),
        "open_offers": len(offers),
        "open_wants": len(wants),
        "match_count": len(limited),
        "matches": limited,
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Matches use shared words only, not proper matching or vetting. No messages are sent, no contacts are shared automatically, and no money or prices are involved. Check the people and goods yourself; meet in public if you can.",
    }


def close_listing(workspace: Any, listing_id: Any, *, note: Any = "", now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    _require_enabled(state, "close a listing")
    row = _find(state, listing_id)
    if str(row.get("status") or "open") == "closed":
        raise BarterError(f"listing {row.get('id')} is already closed. Closed listings are kept and never deleted.")
    row["status"] = "closed"
    row["closed_at"] = common.now_iso(now)
    row["close_note"] = common.clean_text(note, 300, "close note")
    row["updated_at"] = common.now_iso(now)
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Closed listing {row.get('id')}: {row.get('item')}. The record is kept; nothing was deleted or sent.",
        "listing": dict(row),
        "safety": safety_cards.get_card("community_watch"),
    }


def revoke(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    state["enabled"] = False
    common.record_consent_event(state, enabled=False, moment=now)
    state["updated_at"] = state["revoked_at"]
    common.save_state(workspace, FILENAME, state)
    return {
        "message": "Consent revoked. Board details and contacts are hidden and new listings are blocked. Saved listings stay on this device until you enable the board again with --consent.",
        "enabled": False,
        "revoked_at": state["revoked_at"],
        "consent_events": list(state.get("consent_events") or []),
        "safety": safety_cards.get_card("community_watch"),
    }


def status_report(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    enabled = state.get("enabled") is True
    card = safety_cards.get_card("community_watch")
    if not enabled:
        return {
            "schema": SCHEMA,
            "enabled": False,
            "redacted": True,
            "state": "REVOKED",
            "headline": "Barter board is disabled or revoked.",
            "board_name": "",
            "counts": None,
            "listing_count": None,
            "consent_at": state.get("consent_at", ""),
            "revoked_at": state.get("revoked_at", ""),
            "consent_events": list(state.get("consent_events") or []),
            "checked_at": common.now_iso(now),
            "safety": card,
            "sources": list(card["sources"]),
            "note": "Consent is revoked. Board details and contacts are hidden; saved listings stay on this device until you enable the board again with --consent. Nothing is uploaded or sent.",
        }
    today = common.today(now)
    rows = _rows(state)
    counts = {"open": 0, "closed": 0, "expired": 0, "invalid": 0}
    for row in rows:
        item_state = _state_for(row, today)
        counts[item_state] = counts.get(item_state, 0) + 1
    return {
        "schema": SCHEMA,
        "enabled": True,
        "redacted": False,
        "state": "OPEN" if counts["open"] else ("EXPIRED" if counts["expired"] else ("CLOSED" if counts["closed"] else "EMPTY")),
        "headline": "Barter board is enabled and local only.",
        "board_name": str(state.get("board_name") or ""),
        "counts": counts,
        "listing_count": len(rows),
        "consent_at": state.get("consent_at", ""),
        "revoked_at": "",
        "consent_events": list(state.get("consent_events") or []),
        "checked_at": common.now_iso(now),
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Local barter board only. No prices, money, payments, uploads, messages, or automatic deletion. Agree trades directly and safely; OffGrid does not vet people or goods.",
    }


def format_status(report: Dict[str, Any]) -> List[str]:
    lines = [f"Barter Board: {report['state']}", "  " + report["headline"]]
    if report.get("enabled"):
        counts = report.get("counts") or {}
        lines.append(f"  Board: {report.get('board_name') or 'unnamed'}  |  Listings: {report.get('listing_count', 0)} (open {counts.get('open', 0)}, closed {counts.get('closed', 0)}, expired {counts.get('expired', 0)})")
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines


def format_listing(listing: Dict[str, Any], state_name: str) -> List[str]:
    lines = [f"  - [{state_name.upper()}] {listing.get('id')} {str(listing.get('kind', '')).upper()}: {listing.get('item')}"]
    if listing.get("details"):
        lines.append(f"      Details: {listing.get('details')}")
    if listing.get("contact"):
        lines.append(f"      Contact: {listing.get('contact')}")
    if listing.get("expires_on"):
        lines.append(f"      Expires: {listing.get('expires_on')}")
    return lines


def format_listings(report: Dict[str, Any]) -> List[str]:
    lines = [f"Barter Board - {report.get('board_name') or 'unnamed'}: {report['count']} listing(s)"]
    if not report["listings"]:
        lines.append("  No listings recorded yet.")
    for row in report["listings"]:
        lines.extend(format_listing(row, row.get("state", "open")))
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines


def format_matches(report: Dict[str, Any]) -> List[str]:
    lines = [
        f"Barter Board matches - {report.get('board_name') or 'unnamed'}: {report['match_count']} possible match(es)",
        f"  Open offers: {report['open_offers']}  |  Open wants: {report['open_wants']}",
    ]
    if not report["matches"]:
        lines.append("  No shared-word matches yet. Add clear item words to listings.")
    for row in report["matches"]:
        lines.append(
            f"  - Offer {row['offer_id']} ({row['offer_item']}) <-> Want {row['want_id']} ({row['want_item']}); shared: {', '.join(row['shared_words'])}"
        )
        lines.append("      " + row["next_step"])
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines
