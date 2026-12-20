"""Saved equipment and safe first-step diagnostic plans.

The mechanic is deliberately local and conservative.  It keeps a small
equipment registry (vehicle, generator, electrical equipment or appliance)
and turns a symptom into a checklist that starts with safety.  It does not
pretend to be a full service manual: the plan always points back to the
manufacturer's manual for the exact model, and it stops at work that needs a
qualified technician.

The registry lives in ``.offgrid/mechanic.json`` in the workspace.  It contains
model, serial and VIN data, so it is written with the same private-file care as
the other local OffGrid configuration files.
"""

from __future__ import annotations

import datetime
import http.client
import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .private import ensure_private_dir

REGISTRY_VERSION = 1
REGISTRY_PATH = ".offgrid/mechanic.json"
MAX_EQUIPMENT = 200
MAX_NAME = 80
MAX_FIELD = 120
MAX_NOTES = 2000
MAX_SYMPTOM = 1000
DISCLAIMER = (
    "This is a safe first plan, not the full service manual. Use the manual for "
    "your exact model. A qualified technician should do work that needs a fuel "
    "system, gas line, service panel, high voltage, or sealed refrigerant system."
)

NHTSA_VIN_API = (
    "https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/{vin}?format=json"
)
NHTSA_RECALLS_API = "https://api.nhtsa.gov/recalls/recallsByVehicle"
NHTSA_RECALLS_PAGE = "https://www.nhtsa.gov/recalls"
CPSC_RECALLS_API = "https://www.saferproducts.gov/RestWebServices/Recall"
CPSC_RECALLS_PAGE = "https://www.cpsc.gov/Recalls"
RECALL_TIMEOUT = 8.0
RECALL_MAX_BYTES = 4 * 1024 * 1024
RECALL_RESULT_LIMIT = 10
RECHECK_DAYS = 90
RECALL_NOTICE = (
    "This check uses public recall data. It is not a repair order. Results may "
    "cover a model range, not one exact unit. Recalls can change; confirm the "
    "result on the official agency page."
)

KINDS: Tuple[str, ...] = (
    "vehicle",
    "generator",
    "electrical",
    "appliance",
    "other",
)
KIND_LABELS = {
    "vehicle": "Vehicle",
    "generator": "Generator",
    "electrical": "Electrical",
    "appliance": "Appliance",
    "other": "Other equipment",
}
KIND_ALIASES = {
    "car": "vehicle",
    "truck": "vehicle",
    "van": "vehicle",
    "rv": "vehicle",
    "motorhome": "vehicle",
    "boat": "vehicle",
    "motorcycle": "vehicle",
    "gen": "generator",
    "genny": "generator",
    "genset": "generator",
    "electric": "electrical",
    "electricity": "electrical",
    "wiring": "electrical",
    "outlet": "electrical",
    "breaker": "electrical",
    "washer": "appliance",
    "dryer": "appliance",
    "fridge": "appliance",
    "refrigerator": "appliance",
    "freezer": "appliance",
    "dishwasher": "appliance",
    "oven": "appliance",
    "stove": "appliance",
    "range": "appliance",
    "hvac": "appliance",
    "furnace": "appliance",
    "water_heater": "appliance",
    "tool": "other",
    "pump": "other",
}

# Generic official lookup pages for each kind.  Brand-specific pages are in
# MANUAL_SOURCES_BY_MAKE below.  These are lookup pages, not copies of manuals;
# the user keeps the manual for their own model.
MANUAL_SOURCES: Dict[str, List[Dict[str, str]]] = {
    "vehicle": [
        {
            "label": "NHTSA VIN decoder",
            "url": "https://vpic.nhtsa.dot.gov/decoder/",
        },
    ],
    "generator": [
        {
            "label": "CDC generator safety",
            "url": "https://www.cdc.gov/carbon-monoxide/about/index.html",
        },
    ],
    "appliance": [],
    "electrical": [
        {
            "label": "OSHA lockout/tagout",
            "url": "https://www.osha.gov/control-hazardous-energy",
        },
        {
            "label": "OSHA electrical safety",
            "url": "https://www.osha.gov/electrical",
        },
    ],
    "other": [],
}

# Brand-specific official manual lookup pages.  A known make narrows the list
# so a Chevrolet owner is not sent to Ford, and an LG owner is not sent to
# Whirlpool.  Unknown makes keep only the generic safety/NHTSA sources.
MANUAL_SOURCES_BY_MAKE: Dict[str, Dict[str, List[Dict[str, str]]]] = {
    "vehicle": {
        "ford": [
            {
                "label": "Ford owner manuals",
                "url": "https://www.ford.com/support/owner-manuals",
            }
        ],
        "toyota": [
            {
                "label": "Toyota owner's manuals",
                "url": "https://www.toyota.com/owners/warranty-owners-manuals",
            }
        ],
        "chevrolet": [
            {
                "label": "Chevrolet owner manuals",
                "url": "https://www.chevrolet.com/support/vehicle/manuals-guides",
            }
        ],
        "gmc": [
            {
                "label": "GMC owner manuals",
                "url": "https://www.gmc.com/support/vehicle/manuals-guides",
            }
        ],
        "buick": [
            {
                "label": "Buick owner manuals",
                "url": "https://www.buick.com/support/vehicle/manuals-and-guides",
            }
        ],
        "cadillac": [
            {
                "label": "Cadillac owner manuals",
                "url": "https://www.cadillac.com/support/vehicle/manuals-guides",
            }
        ],
        "gm": [
            {
                "label": "GM owner manuals",
                "url": "https://experience.gm.com/support/vehicle/manuals-guides",
            }
        ],
        "honda": [
            {
                "label": "Honda owner's manuals",
                "url": "https://mygarage.honda.com/s/manuals-search?brand=honda",
            }
        ],
        "nissan": [
            {
                "label": "Nissan owner manuals",
                "url": "https://www.nissanusa.com/owners/manuals-guides.html",
            }
        ],
    },
    "generator": {
        "generac": [
            {
                "label": "Generac product manuals",
                "url": "https://www.generac.com/support/product-info-user-manuals",
            }
        ],
        "cummins": [
            {
                "label": "Cummins Onan RV generator manuals",
                "url": "https://www.cummins.com/generators/rv-generators/rv-generator-manuals",
            }
        ],
    },
    "appliance": {
        "whirlpool": [
            {
                "label": "Whirlpool manuals",
                "url": "https://www.whirlpool.com/services/manuals.html",
            }
        ],
        "ge": [
            {
                "label": "GE Appliances manuals",
                "url": "https://www.geappliances.com/ge/service-and-support/literature.htm",
            }
        ],
        "samsung": [
            {
                "label": "Samsung manuals",
                "url": "https://www.samsung.com/us/support/downloads",
            }
        ],
        "lg": [
            {
                "label": "LG manuals and documents",
                "url": "https://www.lg.com/us/support/manuals",
            }
        ],
    },
}

MAKE_ALIASES = {
    "chevy": "chevrolet",
    "general motors": "gm",
    "gm": "gm",
    "gmc": "gmc",
    "buick": "buick",
    "cadillac": "cadillac",
    "maytag": "whirlpool",
    "kitchenaid": "whirlpool",
    "amana": "whirlpool",
    "general electric": "ge",
    "cummins": "cummins",
    "onan": "cummins",
}

VEHICLE_RECALLS = [
    {
        "label": "NHTSA safety recalls",
        "url": "https://www.nhtsa.gov/recalls",
    }
]


def _make_key(make: Any) -> str:
    text = re.sub(r"[^a-z0-9]+", " ", _clean(make, MAX_FIELD).casefold()).strip()
    if not text:
        return ""
    for alias, canonical in MAKE_ALIASES.items():
        if re.search(r"\b" + re.escape(alias) + r"\b", text):
            return canonical
    for makes in MANUAL_SOURCES_BY_MAKE.values():
        for key in makes:
            if re.search(r"\b" + re.escape(key) + r"\b", text):
                return key
    return text.replace(" ", "")


def _recall_sources(kind: str) -> List[Dict[str, str]]:
    if kind == "vehicle":
        return [dict(item) for item in VEHICLE_RECALLS]
    return [
        {
            "label": "CPSC product recalls",
            "url": "https://www.cpsc.gov/Recalls",
        }
    ]


def _manual_sources(kind: str, make: Any = "") -> List[Dict[str, str]]:
    generic = [dict(item) for item in MANUAL_SOURCES.get(kind, [])]
    brands = MANUAL_SOURCES_BY_MAKE.get(kind, {})
    key = _make_key(make)
    if not key:
        rows = list(generic)
        for entries in brands.values():
            rows.extend(dict(item) for item in entries)
        return rows
    specific = [dict(item) for item in brands.get(key, [])]
    return specific + generic


class MechanicError(Exception):
    """A saved-equipment or diagnostic request that cannot be completed."""


class RecallUnavailable(MechanicError):
    """The official recall service did not return a usable answer."""


def _clean(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def _kind(value: Any) -> str:
    raw = _clean(value, 40).lower().replace(" ", "_").replace("-", "_")
    raw = KIND_ALIASES.get(raw, raw)
    if raw not in KINDS:
        raise MechanicError(
            "kind must be vehicle, generator, electrical, appliance or other"
        )
    return raw


def _vin(value: Any) -> str:
    text = re.sub(r"\s+", "", str(value or "")).upper()
    if not text:
        return ""
    if len(text) > 17 or not re.fullmatch(r"[A-HJ-NPR-Z0-9]{1,17}", text):
        raise MechanicError(
            "VIN must be up to 17 letters and digits, and cannot contain I, O or Q"
        )
    return text


def _year(value: Any) -> str:
    text = _clean(value, 4)
    if not text:
        return ""
    if not text.isdigit() or not 1886 <= int(text) <= 2100:
        raise MechanicError("year must be a whole number from 1886 to 2100")
    return text


def _manual_url(value: Any) -> str:
    text = _clean(value, 2048)
    if not text:
        return ""
    parsed = urllib.parse.urlsplit(text)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise MechanicError("manual must be an http or https link")
    return text


def _id_for(name: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "equipment"
    candidate = base
    number = 2
    while candidate in taken:
        candidate = f"{base}-{number}"
        number += 1
    return candidate


def _checked_date(value: Any) -> str:
    """Keep the saved date text so a bad value cannot block the list."""

    return _clean(value, 10)


def _record(row: Any) -> Dict[str, Any]:
    if not isinstance(row, dict):
        raise MechanicError("the equipment file contains an invalid record")
    ident = _clean(row.get("id"), 64)
    name = _clean(row.get("name"), MAX_NAME)
    kind = _kind(row.get("kind"))
    if not ident or not name:
        raise MechanicError("the equipment file contains an incomplete record")
    try:
        created = int(row.get("created") or 0)
        updated = int(row.get("updated") or 0)
    except (TypeError, ValueError) as exc:
        raise MechanicError("the equipment file contains an invalid timestamp") from exc
    return {
        "id": ident,
        "name": name,
        "kind": kind,
        "make": _clean(row.get("make"), MAX_FIELD),
        "model": _clean(row.get("model"), MAX_FIELD),
        "vin": _vin(row.get("vin")),
        "serial": _clean(row.get("serial"), MAX_FIELD),
        "year": _year(row.get("year")),
        "manual": _manual_url(row.get("manual")),
        "notes": _clean(row.get("notes"), MAX_NOTES),
        "last_checked": _checked_date(row.get("last_checked")),
        "created": created,
        "updated": updated,
    }


def recheck_info(
    item: Dict[str, Any], today: Optional[datetime.date] = None
) -> Dict[str, Any]:
    """Return a local-only recheck reminder for saved equipment."""

    current = today or datetime.date.today()
    last = str(item.get("last_checked") or "")
    if not last:
        return {
            "due": True,
            "last_checked": "",
            "next": "",
            "note": (
                "Last checked: never. Recheck when ready; nothing is sent "
                "without your consent."
            ),
        }
    try:
        checked = datetime.date.fromisoformat(last)
    except ValueError:
        return {
            "due": True,
            "last_checked": "",
            "next": "",
            "note": (
                "Last checked date is unreadable. Recheck when ready; nothing "
                "is sent without your consent."
            ),
        }
    try:
        due_date = checked + datetime.timedelta(days=RECHECK_DAYS)
    except OverflowError:
        return {
            "due": False,
            "last_checked": last,
            "next": "",
            "note": f"Last checked: {last}. Next recheck is past the calendar range.",
        }
    if current >= due_date:
        note = (
            f"Last checked: {last}. Recheck due; nothing is sent without your "
            "consent."
        )
    else:
        note = f"Last checked: {last}. Next recheck after {due_date.isoformat()}."
    return {
        "due": current >= due_date,
        "last_checked": last,
        "next": due_date.isoformat(),
        "note": note,
    }


def recall_banner(
    item: Dict[str, Any], today: Optional[datetime.date] = None
) -> Dict[str, Any]:
    """Return a local-only recall status for the diagnosis plan.

    No recall result is stored.  A browser can replace this banner with the
    transient result of a check made in the current session.
    """

    info = recheck_info(item, today)
    last = info["last_checked"]
    raw = str(item.get("last_checked") or "")
    if not last and raw:
        status, tone = "unreadable", "warn"
        title = "Recall check date is unreadable"
        note = (
            "The saved local date cannot be read. No recall result is stored. "
            "Run a check with your consent to save a new date."
        )
    elif not last:
        status, tone = "not_checked", "info"
        title = "Recall check: not run"
        note = (
            "No recall result is stored. Run a check with your consent to see "
            "the official result."
        )
    elif info["due"]:
        status, tone = "due", "warn"
        title = f"Recall check due — last local check {last}"
        note = (
            "No recall result is stored. Run a check with your consent to see "
            "the official result."
        )
    elif info["next"]:
        status, tone = "current", "ok"
        title = f"Recall check current — last local check {last}"
        note = f"Next recheck after {info['next']}. No recall result is stored."
    else:
        status, tone = "current", "ok"
        title = f"Recall check current — last local check {last}"
        note = "No recall result is stored."
    return {
        "status": status,
        "tone": tone,
        "title": title,
        "note": note,
        "last_checked": last,
        "next": info["next"],
    }


def _find_row(rows: List[Dict[str, Any]], ident: Any) -> Dict[str, Any]:
    needle = _clean(ident, MAX_NAME).casefold()
    if not needle:
        raise MechanicError("equipment id or name is required")
    for item in rows:
        if item["id"].casefold() == needle:
            return item
    matches = [item for item in rows if item["name"].casefold() == needle]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise MechanicError("more than one item has that name; use its id")
    raise MechanicError(f"no saved equipment matches {ident!r}")


def manual_sources(kind: str = "", make: Any = "") -> List[Dict[str, str]]:
    if kind:
        return _manual_sources(_kind(kind), make)
    return [item for name in KINDS for item in _manual_sources(name)]


def _manual_note(equipment: Dict[str, Any]) -> str:
    if equipment.get("manual"):
        return ""
    kind = equipment["kind"]
    if kind not in ("vehicle", "generator", "appliance"):
        return ""
    key = _make_key(equipment.get("make"))
    if key and key in MANUAL_SOURCES_BY_MAKE.get(kind, {}):
        return ""
    return (
        "No official manual lookup is known for this make. "
        "Add the exact manual link when you save the item."
    )


def _offline_recall_links(kind: str) -> List[Dict[str, str]]:
    rows = [dict(item) for item in _recall_sources(kind)]
    if kind == "vehicle":
        rows.extend(dict(item) for item in MANUAL_SOURCES.get("vehicle", []))
    seen = set()
    unique: List[Dict[str, str]] = []
    for row in rows:
        url = str(row.get("url") or "")
        if not url or url in seen:
            continue
        seen.add(url)
        unique.append(row)
    return unique


def _recall_fields(equipment: Dict[str, Any]) -> List[str]:
    if equipment.get("kind") == "vehicle":
        if len(equipment.get("vin") or "") == 17:
            return ["VIN"]
        return [
            label
            for key, label in (("year", "Year"), ("make", "Make"), ("model", "Model"))
            if equipment.get(key)
        ]
    return ["Model"] if equipment.get("model") else []


def recall_info(equipment: Dict[str, Any]) -> Dict[str, Any]:
    """Describe what an online check would send, without using the network."""

    kind = equipment["kind"]
    vehicle = kind == "vehicle"
    agency = "NHTSA" if vehicle else "CPSC"
    fields = _recall_fields(equipment)
    if vehicle:
        vin = equipment.get("vin") or ""
        if len(vin) == 17:
            ready = True
            summary = "VIN " + vin
            reason = ""
        elif equipment.get("year") and equipment.get("make") and equipment.get("model"):
            ready = True
            summary = " ".join(
                [equipment["year"], equipment["make"], equipment["model"]]
            )
            reason = ""
        else:
            ready = False
            summary = ""
            reason = (
                "Add a 17-character VIN, or the year, make and model, for a "
                "vehicle recall check."
            )
    else:
        if equipment.get("model"):
            ready = True
            summary = equipment["model"]
            reason = ""
        else:
            ready = False
            summary = ""
            reason = (
                "Add the model number for a CPSC recall check. A make alone is "
                "too broad to match safely."
            )
    if vehicle:
        consent_note = (
            "NHTSA decodes the VIN to year, make and model for the recall query."
            if len(equipment.get("vin") or "") == 17
            else "NHTSA uses the year, make and model for the recall query."
        )
    else:
        consent_note = (
            "CPSC searches its public recall data for this model. OffGrid uses "
            "the saved make only on this computer to hide other brands."
            if equipment.get("make")
            else "CPSC searches its public recall data for this model."
        )
    return {
        "agency": agency,
        "ready": ready,
        "fields": fields,
        "summary": _clean(summary, 160),
        "reason": reason,
        "consent_note": consent_note,
        "source": NHTSA_RECALLS_PAGE if vehicle else CPSC_RECALLS_PAGE,
        "links": _offline_recall_links(kind),
        "notice": (
            "A check sends only the listed fields. Serial numbers, notes and "
            "the manual link are not sent. Only the local check date is saved; "
            "results are not saved."
        ),
    }


def _consent_payload(info: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "required": True,
        "ready": info["ready"],
        "fields": info["fields"],
        "summary": info["summary"],
        "note": info["consent_note"],
    }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never let an official recall request move to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RecallUnavailable(
            "the official recall service tried to redirect; no check was made"
        )


# Recall checks carry a VIN or model number.  Do not let an environment proxy
# see that data, and do not follow a redirect away from the fixed agency host.
_RECALL_OPENER = urllib.request.build_opener(
    _NoRedirect(), urllib.request.ProxyHandler({})
)


def _fetch_json(url: str, host: str) -> Any:
    try:
        parsed = urllib.parse.urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise RecallUnavailable("the official recall address is invalid") from exc
    if (
        parsed.scheme != "https"
        or (parsed.hostname or "").lower() != host
        or port not in (None, 443)
        or parsed.username
        or parsed.password
    ):
        raise RecallUnavailable("the official recall address is not allowed")
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "OffGrid Mechanic recall check",
        },
    )
    try:
        with _RECALL_OPENER.open(request, timeout=RECALL_TIMEOUT) as response:
            if int(getattr(response, "status", 200) or 0) != 200:
                raise RecallUnavailable(
                    "the official recall service did not return a successful answer"
                )
            raw = response.read(RECALL_MAX_BYTES + 1)
    except RecallUnavailable:
        raise
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise RecallUnavailable(
                "the official recall service is busy; try again later"
            ) from None
        raise RecallUnavailable(
            "the official recall service did not answer; no online result"
        ) from None
    except (
        urllib.error.URLError,
        TimeoutError,
        OSError,
        http.client.HTTPException,
    ) as exc:
        raise RecallUnavailable(
            "the official recall service could not be reached; no online result"
        ) from None
    if len(raw) > RECALL_MAX_BYTES:
        raise RecallUnavailable("the official recall answer was too large")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise RecallUnavailable(
            "the official recall service returned an invalid answer"
        ) from exc


def _recall_token(text: Any) -> str:
    value = re.sub(r"[^a-z0-9]+", " ", str(text or "").casefold()).strip()
    return " " + value + " " if value else ""


def _recall_flag(value: Any) -> bool:
    """Read an NHTSA yes/no field without treating "false" as true."""

    if isinstance(value, str):
        return value.strip().casefold() in ("1", "true", "yes", "y")
    return value is True or value == 1


def _decode_vin(vin: str) -> Dict[str, str]:
    url = NHTSA_VIN_API.format(vin=urllib.parse.quote(vin, safe=""))
    payload = _fetch_json(url, "vpic.nhtsa.dot.gov")
    if not isinstance(payload, dict):
        raise RecallUnavailable("NHTSA returned an unexpected VIN answer")
    rows = payload.get("Results")
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        raise RecallUnavailable("NHTSA could not decode this VIN")
    row = rows[0]
    year = _clean(row.get("ModelYear"), 4)
    make = _clean(row.get("Make"), MAX_FIELD)
    model = _clean(row.get("Model"), MAX_FIELD)
    if not year.isdigit() or not 1886 <= int(year) <= 2100 or not make or not model:
        raise RecallUnavailable(
            "NHTSA could not decode this VIN. Check it, or remove the VIN and "
            "save the year, make and model instead."
        )
    return {"year": year, "make": make, "model": model}


def _vehicle_urgent_warning(rows: List[Any]) -> Optional[Dict[str, Any]]:
    """Summarize every NHTSA "do not drive" or "park outside" campaign.

    The result table shows only the first ``RECALL_RESULT_LIMIT`` rows.  Scan
    the full answer so an urgent campaign below that cut is still visible.
    """

    park_it = 0
    park_outside = 0
    count = 0
    first_campaign = ""
    for row in rows:
        if not isinstance(row, dict):
            continue
        it = _recall_flag(row.get("parkIt"))
        outside = _recall_flag(row.get("parkOutSide"))
        park_it += int(it)
        park_outside += int(outside)
        urgent = it or outside
        count += int(urgent)
        if urgent and not first_campaign:
            first_campaign = _clean(row.get("NHTSACampaignNumber"), 40)
    if not count:
        return None
    details: List[str] = []
    if park_it == 1:
        details.append("1 campaign says do not drive this vehicle.")
    elif park_it:
        details.append(f"{park_it} campaigns say do not drive this vehicle.")
    if park_outside == 1:
        details.append("1 campaign says park this vehicle outside.")
    elif park_outside:
        details.append(f"{park_outside} campaigns say park this vehicle outside.")
    noun = "campaign" if count == 1 else "campaigns"
    url = NHTSA_RECALLS_PAGE
    if count == 1 and first_campaign:
        url += "?nhtsaId=" + urllib.parse.quote(first_campaign, safe="")
    return {
        "count": count,
        "park_it": park_it,
        "park_outside": park_outside,
        "message": f"NHTSA marked {count} recall {noun} urgent. "
        + " ".join(details),
        "url": url,
    }


def _vehicle_recalls(equipment: Dict[str, Any]) -> Dict[str, Any]:
    vin = equipment.get("vin") or ""
    if vin:
        if len(vin) != 17:
            raise RecallUnavailable(
                "the saved VIN is not 17 characters. Check it, or remove the VIN "
                "and save the year, make and model instead."
            )
        vehicle = _decode_vin(vin)
    else:
        year = equipment.get("year") or ""
        make = equipment.get("make") or ""
        model = equipment.get("model") or ""
        if not (year and make and model):
            raise RecallUnavailable(
                "add a 17-character VIN, or the year, make and model, before checking"
            )
        vehicle = {"year": year, "make": make, "model": model}

    query_url = NHTSA_RECALLS_API + "?" + urllib.parse.urlencode(
        {
            "make": vehicle["make"],
            "model": vehicle["model"],
            "modelYear": vehicle["year"],
        }
    )
    payload = _fetch_json(query_url, "api.nhtsa.gov")
    if not isinstance(payload, dict):
        raise RecallUnavailable("NHTSA returned an unexpected recall answer")
    raw_results = payload.get("results")
    if not isinstance(raw_results, list):
        raise RecallUnavailable("NHTSA returned an unexpected recall answer")
    try:
        count = int(payload.get("Count") or 0)
    except (TypeError, ValueError):
        count = len(raw_results)
    if count < 0:
        count = len(raw_results)
    if count == 0 and raw_results:
        count = len(raw_results)
    if count > 0 and not raw_results:
        raise RecallUnavailable("NHTSA returned an incomplete recall answer")
    urgent_warning = _vehicle_urgent_warning(raw_results)

    results: List[Dict[str, Any]] = []
    for row in raw_results[:RECALL_RESULT_LIMIT]:
        if not isinstance(row, dict):
            continue
        campaign = _clean(row.get("NHTSACampaignNumber"), 40)
        component = _clean(row.get("Component"), 160)
        park_it = _recall_flag(row.get("parkIt"))
        park_outside = _recall_flag(row.get("parkOutSide"))
        urgent_note = ""
        if park_it:
            urgent_note = "NHTSA says: do not drive this vehicle."
        elif park_outside:
            urgent_note = "NHTSA says: park this vehicle outside."
        results.append(
            {
                "agency": "NHTSA",
                "id": campaign,
                "title": component or "Safety recall",
                "component": component,
                "date": _clean(row.get("ReportReceivedDate"), 40),
                "summary": _clean(row.get("Summary"), 700),
                "consequence": _clean(row.get("Consequence"), 400),
                "remedy": _clean(row.get("Remedy"), 400),
                "url": (
                    NHTSA_RECALLS_PAGE
                    + "?nhtsaId="
                    + urllib.parse.quote(campaign, safe="")
                    if campaign
                    else NHTSA_RECALLS_PAGE
                ),
                "urgent": park_it or park_outside,
                "urgent_note": urgent_note,
            }
        )
    if count:
        message = f"NHTSA returned {count} recall campaign(s)."
        if len(results) < count:
            message += f" Showing the first {len(results)}."
    else:
        message = (
            "NHTSA returned no recall campaigns for this vehicle. Recalls can be "
            "added later; check again."
        )
    all_campaigns = None
    if count > len(results):
        all_campaigns = {
            "label": "All campaigns on NHTSA",
            "url": NHTSA_RECALLS_PAGE,
        }
    return {
        "agency": "NHTSA",
        "source": query_url,
        "query": {
            "summary": " ".join(
                [vehicle["year"], vehicle["make"], vehicle["model"]]
            ),
            "url": query_url,
        },
        "urgent_warning": urgent_warning,
        "all_campaigns": all_campaigns,
        "count": count,
        "results": results,
        "message": message,
    }


def _safe_cpsc_url(value: Any) -> str:
    try:
        parsed = urllib.parse.urlsplit(str(value or ""))
    except ValueError:
        return CPSC_RECALLS_PAGE
    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme == "https"
        and (host == "cpsc.gov" or host.endswith(".cpsc.gov"))
        and not parsed.username
        and not parsed.password
    ):
        return str(value)
    return CPSC_RECALLS_PAGE


_CPSC_SUMMARY_FIELDS = ("Name", "Description", "Model", "Type")
_CPSC_BRAND_FIELDS = ("Name", "Model", "Type")

def _cpsc_brand_tokens(make: Any) -> List[str]:
    """Names to look for in a CPSC record, without the manual brand groups.

    ``_make_key()`` groups sister brands (KitchenAid, Maytag and Amana all map
    to Whirlpool) for manual lookup.  A recall must not do that: a Whirlpool
    microwave recall is not a KitchenAid recall.  Only true aliases belong
    here, such as GE and General Electric, or JennAir and Jenn-Air.
    """

    words = _recall_token(make).split()
    values = [make]
    if "ge" in words:
        values.append("general electric")
    if "general" in words and "electric" in words:
        values.append("ge")
    if "jennair" in words:
        values.append("jenn air")
    if "jenn" in words and "air" in words:
        values.append("jennair")
    tokens: List[str] = []
    for value in values:
        token = _recall_token(value)
        if token and token not in tokens:
            tokens.append(token)
    return tokens


def _cpsc_entry_parts(row: Dict[str, Any], fields: Tuple[str, ...]) -> List[str]:
    parts: List[str] = []
    for key in ("Products", "Manufacturers"):
        entries = row.get(key)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if isinstance(entry, dict):
                for field in fields:
                    if entry.get(field):
                        parts.append(str(entry[field]))
            elif isinstance(entry, str) and entry:
                parts.append(entry)
    return parts


def _cpsc_match_text(row: Dict[str, Any]) -> str:
    parts = [row.get("Title"), row.get("Description")]
    parts.extend(_cpsc_entry_parts(row, _CPSC_SUMMARY_FIELDS))
    return _recall_token(" ".join(str(part) for part in parts if part))


def _cpsc_make_text(row: Dict[str, Any]) -> str:
    """Brand evidence, without free-form description text.

    A description can say another brand is *not* involved, or name a
    compatible part.  Requiring the make in the title, a manufacturer name,
    or a structured product name/model/type avoids that false match.
    """

    parts = [row.get("Title")]
    parts.extend(_cpsc_entry_parts(row, _CPSC_BRAND_FIELDS))
    return _recall_token(" ".join(str(part) for part in parts if part))


def _cpsc_query(model: str) -> Tuple[str, List[Any]]:
    params = {"format": "json", "RecallDescription": model}
    query_url = CPSC_RECALLS_API + "?" + urllib.parse.urlencode(params)
    payload = _fetch_json(query_url, "www.saferproducts.gov")
    if not isinstance(payload, list):
        raise RecallUnavailable("CPSC returned an unexpected recall answer")
    return query_url, payload


def _cpsc_model_prefix(model: Any) -> str:
    """Return a shorter model prefix for a CPSC lookup.

    CPSC records often list only a prefix, such as ``DU1`` for a
    ``DU1055XTV`` dishwasher.  Three-letter prefixes without a digit are too
    broad, so those grow to four characters.  A prefix equal to the model is
    not a fallback.
    """

    raw = re.sub(r"[^A-Za-z0-9]+", "", str(model or ""))
    compact = raw.casefold()
    if len(compact) < 4:
        return ""
    prefix = raw[:3]
    if not any(character.isdigit() for character in prefix):
        prefix = raw[:4]
    return prefix if prefix.casefold() != compact else ""


def _cpsc_model_rows(
    payload: List[Any], needle: str, prefix: str = ""
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        blob = _cpsc_match_text(row)
        if prefix:
            if " " + prefix.casefold() not in blob:
                continue
        elif needle and needle not in blob:
            continue
        rows.append(row)
    return rows


def _cpsc_make_rows(
    rows: List[Dict[str, Any]], make_tokens: List[str]
) -> List[Dict[str, Any]]:
    if not make_tokens:
        return list(rows)
    return [
        row
        for row in rows
        if any(token in _cpsc_make_text(row) for token in make_tokens)
    ]


_CPSC_PAREN_MODELS = re.compile(
    r"\s*\([^)]*\bmodels?\b[^)]*\)", re.IGNORECASE
)
_CPSC_MODEL_TAIL = re.compile(
    r"(?:,\s*[^,]*\bmodels?\b.*|\s+\bmodels?\b.*|"
    r"\s+model\s+numbers?\b.*)$",
    re.IGNORECASE,
)
_CPSC_ALL_MODELS = re.compile(r"^\s*all\s+models?\s+of\s+", re.IGNORECASE)
_CPSC_REANNOUNCE_WORDS = re.compile(
    r"\b(?:reannounces?|re-announces?|announces?|expands?|recalls?|recalled|"
    r"additional|new|updated|update)\b",
    re.IGNORECASE,
)
_CPSC_PLURAL_EXCEPTIONS = {"series", "species"}


def _cpsc_singular(word: str) -> str:
    """Make a product noun singular without changing short words."""

    if len(word) <= 3 or word in _CPSC_PLURAL_EXCEPTIONS:
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("ches", "shes", "xes", "zes", "sses")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is", "as")):
        return word[:-1]
    return word


def _cpsc_product_name(value: Any) -> str:
    """Normalize a product name for grouping reannouncements.

    CPSC often adds a model list to a reannouncement, such as
    ``Agrish Adult Portable Bed Rails, models 12014, AG-12011 and 12016``,
    or changes a singular product noun to a plural one.  The base product
    name is the same as the original notice.  Leading ``All models of`` is
    also boilerplate, not part of the product name.
    """

    text = _CPSC_ALL_MODELS.sub("", str(value or ""))
    text = _CPSC_PAREN_MODELS.sub("", text)
    text = _CPSC_MODEL_TAIL.sub("", text)
    words = _recall_token(text).split()
    if words:
        words[-1] = _cpsc_singular(words[-1])
    return " ".join(words)


_CPSC_MAKER_NOISE = {
    "co",
    "company",
    "corp",
    "corporation",
    "inc",
    "incorporated",
    "industries",
    "international",
    "limited",
    "llc",
    "ltd",
    "manufacturing",
    "of",
    "power",
    "products",
    "systems",
    "the",
}


def _cpsc_maker_key(row: Dict[str, Any]) -> str:
    """Use the maker name without its location or company suffix."""

    makers: List[str] = []
    for entry in row.get("Manufacturers") or []:
        if not isinstance(entry, dict):
            continue
        raw = re.split(r"\s+of\s+", str(entry.get("Name") or ""), maxsplit=1)[0]
        raw = raw.split(",")[0]
        words = [
            word
            for word in _recall_token(raw).split()
            if word not in _CPSC_MAKER_NOISE
        ]
        if not words:
            words = _recall_token(entry.get("Name")).split()[:3]
        if not words:
            continue
        maker = " ".join(words)
        if maker not in makers:
            makers.append(maker)
    return "|".join(sorted(makers))


def _cpsc_model_key(row: Dict[str, Any]) -> str:
    models: List[str] = []
    for entry in row.get("Products") or []:
        if not isinstance(entry, dict):
            continue
        for field in ("Model", "ModelNumber"):
            model = _recall_token(entry.get(field))
            if model and model not in models:
                models.append(model)
    return "|".join(sorted(models))


def _cpsc_product_key(row: Dict[str, Any], require_model: bool = False) -> str:
    names: List[str] = []
    for entry in row.get("Products") or []:
        if not isinstance(entry, dict):
            continue
        name = _cpsc_product_name(entry.get("Name") or entry.get("Description"))
        if name and name not in names:
            names.append(name)
    maker = _cpsc_maker_key(row)
    model = _cpsc_model_key(row)
    if require_model and not model:
        model = "notice:" + _clean(row.get("RecallNumber"), 40)
    if names:
        return (
            "product:"
            + "|".join(sorted(names))
            + "|model:"
            + model
            + "|maker:"
            + maker
        )
    title = _CPSC_REANNOUNCE_WORDS.sub(" ", str(row.get("Title") or ""))
    return (
        "title:"
        + _recall_token(title).strip()
        + "|model:"
        + model
        + "|maker:"
        + maker
    )


def _cpsc_row_sort_key(row: Dict[str, Any]) -> Tuple[str, str]:
    return (
        _clean(row.get("RecallDate"), 10),
        _clean(row.get("RecallNumber"), 40),
    )


def _cpsc_notice(row: Dict[str, Any]) -> Dict[str, str]:
    return {
        "id": _clean(row.get("RecallNumber"), 40),
        "date": _clean(row.get("RecallDate"), 10),
        "title": _clean(row.get("Title"), 180),
        "url": _safe_cpsc_url(row.get("URL")),
    }


def _cpsc_groups(
    rows: List[Dict[str, Any]], require_model: bool = False
) -> List[List[Dict[str, Any]]]:
    """Group notices for the same product, newest notice first."""

    groups: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(
            _cpsc_product_key(row, require_model), []
        ).append(row)
    ordered: List[List[Dict[str, Any]]] = []
    for group in groups.values():
        group.sort(key=_cpsc_row_sort_key, reverse=True)
        ordered.append(group)
    ordered.sort(key=lambda group: _cpsc_row_sort_key(group[0]), reverse=True)
    return ordered


_CPSC_HAZARD_TEXT = re.compile(
    r"\b(?:fire|burn(?:s|ing|ed)?|shock(?:s|ing|ed)?)\b"
)
_CPSC_HAZARD_NOISE = re.compile(
    r"\b(?:fire (?:department|station|extinguisher|truck|alarm|pit)|"
    r"shock absorber)\b"
)


def _cpsc_urgent_text(row: Dict[str, Any]) -> str:
    parts = [row.get("Title"), row.get("Description")]
    for key in ("Hazards", "Remedies"):
        for entry in row.get(key) or []:
            if isinstance(entry, dict):
                parts.append(entry.get("Name"))
            elif isinstance(entry, str):
                parts.append(entry)
    return _recall_token(" ".join(str(part) for part in parts if part))


def _cpsc_urgent_note(row: Dict[str, Any]) -> str:
    """Return a safety note from the official CPSC text, if present."""

    text = _CPSC_HAZARD_NOISE.sub(" ", _cpsc_urgent_text(row))
    if not text.strip():
        return ""
    if " stop using " in text or " stop use " in text:
        return "Official text says stop using this product."
    if " do not use " in text or " should not be used " in text:
        return "Official text says do not use this product."
    hazard = _CPSC_HAZARD_TEXT.search(text)
    if hazard:
        word = hazard.group(0)
        if word == "fire":
            return "Official text warns of fire."
        if word.startswith("burn"):
            return "Official text warns of burns."
        return "Official text warns of electric shock."
    return ""


def _cpsc_urgent_warning(
    rows: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    notes: List[str] = []
    count = 0
    first_url = ""
    for row in rows:
        if not isinstance(row, dict):
            continue
        note = _cpsc_urgent_note(row)
        if not note:
            continue
        count += 1
        if note not in notes:
            notes.append(note)
        if not first_url:
            first_url = _safe_cpsc_url(row.get("URL"))
    if not count:
        return None
    noun = "notice" if count == 1 else "notices"
    if count == 1 and first_url:
        url = first_url
        label = "Official CPSC notice"
    else:
        url = CPSC_RECALLS_PAGE
        label = "Official CPSC page"
    return {
        "count": count,
        "message": f"CPSC marked {count} recall {noun} urgent. " + " ".join(notes),
        "url": url,
        "label": label,
    }


def _cpsc_result(notices: List[Dict[str, Any]]) -> Dict[str, Any]:
    row = notices[0]
    products = [
        _clean(entry.get("Name") or entry.get("Description"), 120)
        for entry in (row.get("Products") or [])
        if isinstance(entry, dict) and (entry.get("Name") or entry.get("Description"))
    ]
    hazards = [
        _clean(entry.get("Name"), 160)
        for entry in (row.get("Hazards") or [])
        if isinstance(entry, dict) and entry.get("Name")
    ]
    remedies = [
        _clean(entry.get("Name"), 160)
        for entry in (row.get("Remedies") or [])
        if isinstance(entry, dict) and entry.get("Name")
    ]
    urgent_note = _cpsc_urgent_note(row)
    return {
        "agency": "CPSC",
        "id": _clean(row.get("RecallNumber"), 40),
        "title": _clean(row.get("Title"), 180)
        or (products[0] if products else "CPSC recall"),
        "component": "",
        "date": _clean(row.get("RecallDate"), 10),
        "summary": _clean(row.get("Description"), 700),
        "consequence": hazards[0] if hazards else "",
        "remedy": remedies[0] if remedies else "",
        "url": _safe_cpsc_url(row.get("URL")),
        "urgent": bool(urgent_note),
        "urgent_note": urgent_note,
        "notices": [_cpsc_notice(notice) for notice in notices],
    }


def _cpsc_recalls(equipment: Dict[str, Any]) -> Dict[str, Any]:
    model = equipment.get("model") or ""
    make = equipment.get("make") or ""
    if not model:
        raise RecallUnavailable("add the model number before checking CPSC")
    # CPSC's Manufacturer filter drops some OEM and rebrand records: a
    # dehumidifier sold as General Electric can be listed only under LG.  Send
    # the model alone and keep the brand check on this computer.  A full model
    # may also be listed only by a short prefix, so retry with the prefix when
    # the exact model finds no match for this make.
    query_url, payload = _cpsc_query(model)
    needle = _recall_token(model)
    make_tokens = _cpsc_brand_tokens(make) if make else []
    matched = _cpsc_make_rows(_cpsc_model_rows(payload, needle), make_tokens)
    used_prefix = False
    if not matched:
        prefix = _cpsc_model_prefix(model)
        if prefix:
            used_prefix = True
            query_url, payload = _cpsc_query(prefix)
            matched = _cpsc_make_rows(
                _cpsc_model_rows(payload, needle, prefix), make_tokens
            )
    groups = _cpsc_groups(matched, require_model=used_prefix)
    results = [_cpsc_result(group) for group in groups]
    urgent_warning = _cpsc_urgent_warning(matched)
    count = len(groups)
    notice_count = len(matched)
    subject = "this make and model" if make else "this model"
    if count:
        notice_word = "notice" if notice_count == 1 else "notices"
        product_word = "product" if count == 1 else "products"
        message = (
            f"CPSC returned {notice_count} recall {notice_word} for "
            f"{count} {product_word} matching {subject}."
        )
    else:
        message = (
            f"CPSC returned no recall that matches {subject}. The CPSC "
            "database may not list every recall; check the official page."
        )
    return {
        "agency": "CPSC",
        "source": query_url,
        "query": {
            "summary": " ".join(value for value in (make, model) if value),
            "url": query_url,
        },
        "urgent_warning": urgent_warning,
        "count": count,
        "notice_count": notice_count,
        "results": results,
        "message": message,
    }


def _offline_result(
    equipment: Dict[str, Any],
    info: Dict[str, Any],
    message: str,
    *,
    sent: bool,
) -> Dict[str, Any]:
    return {
        "equipment": equipment,
        "agency": info["agency"],
        "online": False,
        "sent": bool(sent),
        "checked_at": (
            datetime.datetime.now(datetime.timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            if sent
            else ""
        ),
        "message": message,
        "count": 0,
        "results": [],
        "source": info["source"],
        "links": info["links"],
        "consent": _consent_payload(info),
        "notice": RECALL_NOTICE,
    }


def format_recall(result: Dict[str, Any]) -> str:
    equipment = result.get("equipment") or {}
    lines = [
        "",
        f"RECALL CHECK — {result.get('agency', '')}",
        f"Equipment: {equipment.get('name', '')}",
    ]
    warning = result.get("urgent_warning") or {}
    if warning.get("count"):
        lines.extend(
            [
                "",
                "  URGENT: "
                + (
                    warning.get("message")
                    or "NHTSA marked an urgent recall campaign."
                ),
                "     Official link: "
                + (warning.get("url") or NHTSA_RECALLS_PAGE),
            ]
        )
    if result.get("online"):
        lines.append(f"Checked: {result.get('checked_at', '')}")
    else:
        lines.append("No online result.")
        if equipment.get("last_checked"):
            lines.append(f"Last local check: {equipment['last_checked']}")
    query = result.get("query") or {}
    if query.get("summary"):
        lines.append(f"Query: {query['summary']} — {query.get('url', '')}")
    if result.get("message"):
        lines.append(str(result["message"]))
    all_campaigns = result.get("all_campaigns") or {}
    if all_campaigns.get("url"):
        lines.extend(
            [
                "  "
                + (all_campaigns.get("label") or "All campaigns on NHTSA")
                + ": "
                + all_campaigns["url"],
            ]
        )
    if not result.get("sent"):
        lines.append("No data was sent.")
    for index, row in enumerate(result.get("results") or [], 1):
        lines.extend(
            [
                "",
                f"  {index}. {row.get('id', '')} — {row.get('title', '')}",
            ]
        )
        if row.get("date"):
            lines.append(f"     Date: {row['date']}")
        if row.get("urgent_note"):
            lines.append(f"     {row['urgent_note']}")
        if row.get("summary"):
            lines.append(f"     {row['summary']}")
        if row.get("consequence"):
            lines.append(f"     Risk: {row['consequence']}")
        if row.get("remedy"):
            lines.append(f"     Remedy: {row['remedy']}")
        if row.get("url"):
            lines.append(f"     {row['url']}")
        notices = row.get("notices")
        if isinstance(notices, list):
            earlier = [
                notice
                for notice in notices
                if isinstance(notice, dict)
                and notice.get("id") != row.get("id")
            ]
            if earlier:
                lines.append("     Earlier official notices:")
                for notice in earlier:
                    label = notice.get("id") or "Notice"
                    date = notice.get("date") or ""
                    url = notice.get("url") or ""
                    line = f"       - {label}"
                    if date:
                        line += f" ({date})"
                    if url:
                        line += f": {url}"
                    lines.append(line)
    links = result.get("links") or []
    if links:
        lines.extend(["", "OFFICIAL LINKS:"])
        for row in links:
            lines.append(f"  - {row.get('label', '')}: {row.get('url', '')}")
    lines.extend(["", str(result.get("notice") or RECALL_NOTICE)])
    return "\n".join(lines)


def _vehicle_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Park on level ground. Set the parking brake and chock the wheels.",
            "Do not smoke or work near fuel vapor. If you smell fuel, stop and move away.",
            "Do not touch high-voltage cables, airbags, or brake lines. A qualified technician must service those.",
        ],
        [
            "Bright light and wheel chocks",
            "Digital multimeter (DVOM)",
            "Fuse puller and the fuse map from the owner's manual",
            "OBD-II scanner if the vehicle is 1996 or newer",
        ],
        [
            (
                "Write down the symptom",
                "Note when it happens, any warning lights, recent work, fuel or charge level, and whether the engine cranks.",
            ),
            (
                "Check the 12 V battery",
                "Use a DVOM. A rested lead-acid battery is usually about 12.6 V; below about 12.2 V it needs charging or testing. Check the terminals for tightness and corrosion. Use the vehicle manual for the exact test.",
            ),
            (
                "Check the fuses and relays",
                "Use the fuse map in the owner's manual. Replace only with the same rating. If a fuse blows again, stop and find the short.",
            ),
            (
                "Read the trouble codes",
                "If the vehicle is 1996 or newer, connect an OBD-II scanner and write down every code and freeze-frame value. Do not replace a part because of one code.",
            ),
            (
                "Check the basics",
                "Check fuel level, air intake, oil, coolant, and obvious loose hoses. For a no-crank condition, check the battery, starter relay, and neutral or clutch switch only if the manual names them.",
            ),
            (
                "Use the exact service manual",
                "Follow the diagnostic chart for your year, make, model, and engine. Do not guess torque, fuel pressure, or electrical values.",
            ),
        ],
        [
            "Fire, smoke, or a strong fuel smell",
            "Bare high-voltage cables, damaged battery pack, or airbag damage",
            "Brake or steering damage",
            "Work that needs a lift, a fuel system opening, or high-voltage tools",
        ],
    )


def _generator_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Only run a generator outdoors, more than 20 feet from doors, windows, and vents. Never run it in a garage, basement, crawlspace, or shed.",
            "Use a battery-powered carbon monoxide alarm. If it sounds or you feel dizzy or sick, get to fresh air and call for help.",
            "Let the generator cool before touching it. Do not refuel a running generator.",
            "Do not backfeed a house. A transfer switch must be installed by a qualified electrician.",
        ],
        [
            "Carbon monoxide alarm",
            "Digital multimeter (DVOM)",
            "Owner's or service manual for the exact model",
            "Fuel shutoff tool, oil, spark plug wrench, and air filter as listed in the manual",
        ],
        [
            (
                "Record the model, serial, and error code",
                "Photograph the data plate and the control panel. Write down the exact error code and when it appears.",
            ),
            (
                "Check fuel and fuel valve",
                "Confirm the fuel level and that the correct fuel valve is open. Do not drain or open the fuel system. If you smell fuel, stop.",
            ),
            (
                "Check oil and safety switches",
                "Many generators refuse to start when the oil is low. Check the oil level on a level surface and follow the manual for the low-oil switch.",
            ),
            (
                "Check the battery, air filter, and spark plug",
                "Check the battery voltage and connections. Inspect or replace the air filter only as the manual says. Remove the spark plug only after the engine is cool and the plug boot is removed.",
            ),
            (
                "Separate a start problem from an output problem",
                "If the engine runs but there is no power, turn off all loads and test one small safe load. Do not open the generator's electrical compartment.",
            ),
            (
                "Follow the manual's troubleshooting chart",
                "Use the exact chart for your model. A generator that hunts, surges, smokes, or trips its breaker needs a qualified small-engine or generator technician.",
            ),
        ],
        [
            "Carbon monoxide alarm sounds, or anyone has symptoms",
            "Fuel leak, fire, or smoke",
            "Shock, a hot cord, or a tripped main breaker",
            "A backfeed or transfer-switch question",
        ],
    )


def _electrical_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Treat every wire as live until you test it dead at the exact point of work.",
            "Switch off the breaker, lock the panel, tag it, and verify with a tester. Use lockout/tagout (OSHA 29 CFR 1910.147).",
            "Only a qualified electrician should open a service panel, work on fixed wiring, or touch service entrance cables. Do not work alone in a panel.",
            "Do not bypass a breaker, fuse, GFCI, or ground. Do not use a damaged cord or outlet.",
        ],
        [
            "Non-contact voltage tester and multimeter",
            "GFCI outlet tester",
            "Lockout/tagout kit",
            "Flashlight and insulated gloves",
        ],
        [
            (
                "Name the circuit and the load",
                "Write down which breaker, outlet, cord, or appliance is affected. Note whether the problem follows the appliance or stays with the outlet.",
            ),
            (
                "De-energize and verify",
                "Turn off the breaker, lock and tag it, and test the outlet or wire at the point of work. If you cannot prove it is dead, stop.",
            ),
            (
                "Check the outlet and GFCI",
                "Press the GFCI reset only after the load is unplugged. Test with a GFCI tester. A GFCI that will not reset or trips again needs an electrician.",
            ),
            (
                "Check the cord and plug",
                "Look for cuts, heat marks, a loose plug, or a bent pin. Replace a damaged cord; do not tape over damage.",
            ),
            (
                "Check the appliance on another circuit",
                "Use a safe, known-good outlet. If the appliance trips another circuit, stop using it and read its manual.",
            ),
            (
                "Call for fixed wiring",
                "A hot panel, burning smell, scorched wire, repeated trip, or a circuit that is still live after shutdown needs a qualified electrician.",
            ),
        ],
        [
            "Burning smell, smoke, scorch marks, or a hot panel",
            "Exposed live wires or water near electrical parts",
            "A breaker that trips again after reset",
            "Service entrance, generator transfer switch, or panel work",
        ],
    )


def _appliance_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Unplug the appliance or turn off its dedicated breaker. Pull the plug by the body, not the cord.",
            "For a gas appliance, shut off the gas and ventilate. Do not use a flame or make a spark. A qualified gas technician must repair gas piping or burners.",
            "For a water appliance, shut off the water and remove standing water carefully. Keep electrical parts dry.",
            "Let hot parts cool. Do not open a sealed refrigerant system, a gas valve, or a combustion chamber.",
        ],
        [
            "Owner's manual with the model and serial number",
            "Digital multimeter (DVOM)",
            "Screwdrivers and nut drivers listed in the manual",
            "Flashlight, towels, and a safe container for water",
        ],
        [
            (
                "Record the model, serial, and error code",
                "Photograph the data plate and the control panel. Write down the exact error code and when it appears.",
            ),
            (
                "Check power at the outlet",
                "Unplug the appliance and test the outlet with a known-good lamp or tester. Do not test a live appliance with wet hands.",
            ),
            (
                "Check the cord, plug, and door or lid switch",
                "Look for damage and make sure the door or lid closes fully. Many appliances will not start with a door switch open.",
            ),
            (
                "Check filters, drains, and vents",
                "Clean or replace a filter only as the manual says. Check that a drain hose is not kinked and that a dryer vent is clear.",
            ),
            (
                "Check the manual's error-code table",
                "Follow the exact diagnostic steps for your model. Do not replace a control board or sensor because of one code.",
            ),
            (
                "Know when to call a technician",
                "Gas leaks, sealed refrigerant, burned wiring, a control board, or a repair that needs the appliance moved need a qualified technician.",
            ),
        ],
        [
            "Gas smell, flame, smoke, or scorching",
            "Water touching electrical parts",
            "A sealed refrigerant or combustion system",
            "A repair that needs the appliance moved or the gas line opened",
        ],
    )


def _other_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Stop the equipment and remove its energy source before inspection.",
            "Use the owner's or service manual for the exact model. Do not open a sealed or pressurized part.",
            "Wear the eye, hand, and hearing protection the manual names.",
        ],
        [
            "Owner's or service manual",
            "Digital multimeter (DVOM)",
            "Basic hand tools",
            "Flashlight and personal protective equipment",
        ],
        [
            (
                "Record the model and serial number",
                "Write down the exact symptom, error code, and recent work.",
            ),
            (
                "Check the energy source",
                "Confirm power, fuel, air, or water is present and safe. Then isolate it before inspection.",
            ),
            (
                "Inspect for damage",
                "Look for loose connections, a damaged cord, a blocked vent, a leak, or a broken guard. Do not touch a damaged energized part.",
            ),
            (
                "Use the manual's chart",
                "Follow the manufacturer's diagnostic steps for your model. Do not guess settings or replace parts.",
            ),
        ],
        [
            "Fire, smoke, fuel, gas, or a strong chemical smell",
            "Exposed live wiring or a pressurized part",
            "Damage that could make the equipment fall or start unexpectedly",
        ],
    )


def _vehicle_brake_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Do not drive with a brake fault. A pedal that sinks, a hard pull, smoke, or metal-on-metal grinding needs a tow.",
            "Park on level ground, set the parking brake, and chock the wheels. Brake dust can be harmful; wear gloves and eye protection.",
            "Do not open a brake line, remove a caliper, or jack the vehicle without the manual and safe stands. Brake fluid damages paint and is toxic.",
        ],
        [
            "Flashlight and wheel chocks",
            "Tire pressure gauge",
            "Lug wrench and the owner's manual",
            "Gloves, eye protection, and brake fluid listed in the manual",
        ],
        [
            (
                "Record the brake symptom",
                "Note when the noise or vibration happens, how the pedal feels, any warning lights, tire pressure, and recent brake or tire work.",
            ),
            (
                "Check the brake warning light and fluid level",
                "With the vehicle off and level, read the reservoir against the manual's marks. Do not top off a low reservoir to hide a leak. Low fluid, a red brake light, or an ABS light with a red brake light means stop and get help.",
            ),
            (
                "Check tires and wheels",
                "Check pressure and tread, and look for a loose or damaged wheel. Do not remove a wheel or jack the vehicle unless the manual and safe stands are ready.",
            ),
            (
                "Look at the pads and rotors through the wheel",
                "With the vehicle parked and chocked, use a light to look for thin pads, deep rotor scoring, or rust. Do not remove the caliper or open the hydraulic system. Metal-on-metal means the vehicle should not be driven.",
            ),
            (
                "Do not road-test a brake fault",
                "A grinding, pulling, or soft pedal can fail suddenly. Have the vehicle towed to a qualified brake technician and give them your notes.",
            ),
            (
                "Use the exact service manual",
                "Follow the brake chart, torque values, and fluid specification for your year, make, model, and axle. Do not guess brake specifications.",
            ),
        ],
        [
            "A brake pedal that sinks or feels soft",
            "Metal-on-metal grinding or a wheel that will not turn",
            "The vehicle pulls hard or the steering shakes under braking",
            "Smoke, a fluid leak, or a red brake warning light",
        ],
    )


def _vehicle_overheat_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "If steam or smoke is coming out, stop safely, turn off the engine, and move away. Do not open the radiator cap or a hot hose.",
            "Let the engine cool completely before touching the cooling system. Coolant is toxic and can cause burns.",
            "Do not pour cold water on a hot engine. Do not remove the thermostat or bypass a fan.",
        ],
        [
            "Gloves and eye protection",
            "Flashlight",
            "Owner's manual",
            "Coolant listed in the manual, only after the engine is cool",
        ],
        [
            (
                "Record the overheat event",
                "Note the temperature gauge or warning, steam, coolant loss, recent work, and whether the fan runs. Do not restart a hot engine to test it.",
            ),
            (
                "Let it cool and check the reservoir",
                "Wait until the engine is cool. Read the coolant reservoir against the manual's marks. Do not open the pressurized radiator cap; a shop should pressure-test the system.",
            ),
            (
                "Look for a leak or a bad belt",
                "With the engine off and cool, look for coolant under the vehicle, a split hose, or a loose belt. Do not put your hands near the fan or belts while anything can start.",
            ),
            (
                "Check airflow through the radiator",
                "Look for leaves, a plastic bag, or a blocked grille. Clean only what the manual says is safe; do not bend fins or use high-pressure water.",
            ),
            (
                "Stop if it overheats again",
                "A repeat overheat, coolant loss, a milky oil level, or white exhaust can mean internal damage. Stop and have it towed to a technician.",
            ),
        ],
        [
            "Steam, smoke, or a temperature gauge in the red",
            "Coolant leaking onto the ground or into the engine bay",
            "Milky oil, white exhaust, or a repeat overheat",
            "The engine will not turn off or a belt is flapping loose",
        ],
    )


def _generator_output_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Only run a generator outdoors, more than 20 feet from doors, windows, and vents. Use a battery-powered carbon monoxide alarm.",
            "Turn off and unplug every load before checking output. Do not open the generator's electrical compartment or backfeed a house.",
            "Let the generator cool before touching it. Do not refuel a running generator.",
        ],
        [
            "Carbon monoxide alarm",
            "Digital multimeter (DVOM)",
            "Owner's or service manual for the exact model",
            "One small known-good lamp or safe test load",
        ],
        [
            (
                "Record the output symptom",
                "Note the model, serial, error code, whether the engine runs, and which outlets or circuits are dead.",
            ),
            (
                "Unplug all loads and check the breaker",
                "Turn off every connected load. Find the generator breaker in the manual and reset it once. If it trips again with no load, stop and get a technician.",
            ),
            (
                "Test one small safe load",
                "With the generator running outdoors, test one lamp or small tool in a working outlet. Do not touch damaged cords or wet equipment.",
            ),
            (
                "Check the cord and GFCI",
                "Inspect the cord for heat, cuts, or a loose plug. If the model has a GFCI, test and reset it only as the manual says. Do not open the outlet or generator wiring.",
            ),
            (
                "Follow the output chart in the manual",
                "Use the exact chart for your model. No output with a running engine, a hot cord, or a breaker that trips again needs a qualified generator technician.",
            ),
        ],
        [
            "Carbon monoxide alarm sounds, or anyone has symptoms",
            "A shock, a hot cord, smoke, or a burning smell",
            "A breaker that trips again with no load",
            "A backfeed or transfer-switch question",
        ],
    )


def _appliance_cooling_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Unplug the appliance before cleaning coils or removing a panel. Do not touch electrical parts with wet hands.",
            "Do not open a sealed refrigerant system, a compressor circuit, or a gas line. A qualified technician must do that work.",
            "If food has been above 40°F (4°C) for more than 2 hours, throw it away. When in doubt, throw it out.",
        ],
        [
            "Owner's manual with the model and serial number",
            "Flashlight",
            "Soft brush or vacuum with a brush attachment",
            "Thermometer for the fridge and freezer",
        ],
        [
            (
                "Record the temperature and error code",
                "Note the model, serial, fridge and freezer temperatures, how long it has been warm, and any error code. Do not unplug a fridge just to reset it unless the manual says so.",
            ),
            (
                "Check the door seal and controls",
                "Make sure the door closes fully and the gasket is clean and not torn. Check the temperature setting against the manual. A door left open is a common cause.",
            ),
            (
                "Clean the condenser coils",
                "Unplug the appliance first. Clean lint and dust from the coils and check that air can flow around them. Do not bend the coils or use a sharp tool.",
            ),
            (
                "Check airflow and the error table",
                "Keep vents clear and follow the manual's error-code table. Do not replace a control board or sensor because of one code.",
            ),
            (
                "Know when to call a technician",
                "A warm freezer, a compressor that will not start, a sealed-system leak, or a repeat error needs a qualified appliance technician.",
            ),
        ],
        [
            "A gas smell, smoke, scorching, or a hot plug",
            "Water touching electrical parts",
            "A sealed refrigerant or compressor repair",
            "Food safety is uncertain after a long warm period",
        ],
    )


def _appliance_leak_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Shut off the water supply if the appliance is connected to plumbing. Do not touch electrical parts or a wet plug.",
            "Unplug the appliance only if the plug and your hands are dry and it is safe to reach. If water is near a panel or outlet, stop and call an electrician.",
            "For a gas appliance, shut off the gas and ventilate. Do not use a flame or make a spark.",
        ],
        [
            "Owner's manual with the model and serial number",
            "Towels and a shallow pan",
            "Flashlight",
            "Gloves",
        ],
        [
            (
                "Record where the water appears",
                "Note the model, serial, whether the leak happens during fill, drain, or spin, and any error code.",
            ),
            (
                "Shut off the supply and contain the water",
                "Close the water valve and remove standing water with a towel or pan. Keep water away from outlets, cords, and the appliance control area.",
            ),
            (
                "Check the supply hose and drain hose",
                "Look for a loose connection, a split hose, or a kink. Tighten only a hand-tight connection named in the manual; do not overtighten.",
            ),
            (
                "Check the door seal and visible drain",
                "Clean the gasket and remove lint or debris from the visible drain filter only as the manual says. Do not open a pump housing or sealed part.",
            ),
            (
                "Use the manual and call for internal leaks",
                "A leak from inside the cabinet, a gas smell, or water near electrical parts needs a qualified technician.",
            ),
        ],
        [
            "Water near an outlet, panel, cord, or electrical part",
            "A gas smell or a gas appliance that will not shut off",
            "A leak from inside the appliance cabinet",
            "A hose that cannot be shut off",
        ],
    )


def _appliance_drain_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Unplug the appliance and keep water away from electrical parts. Do not stand in water to reach a plug.",
            "Do not open a pump housing, a sealed refrigerant system, or a gas line. Follow the manual for the filter or drain access.",
            "If the floor is wet near a panel or outlet, stop and call an electrician.",
        ],
        [
            "Owner's manual with the model and serial number",
            "Towels and a shallow pan",
            "Flashlight",
            "Gloves",
        ],
        [
            (
                "Record the drain symptom",
                "Note the model, serial, where the cycle stops, any standing water, and any error code.",
            ),
            (
                "Check the door or lid switch",
                "Make sure the door or lid closes fully. Many appliances will not drain or spin with the switch open.",
            ),
            (
                "Clean the accessible filter",
                "Unplug first. Open only the filter or coin trap the manual names, with a pan and towels ready. Do not force a stuck cap.",
            ),
            (
                "Check the drain hose",
                "Look for a kink, a clogged end, or a hose that is too high. Do not disconnect a hose under pressure.",
            ),
            (
                "Use the error table and call for a pump repair",
                "A pump that does not run, a repeat error, or water inside the cabinet needs a qualified technician.",
            ),
        ],
        [
            "Water near an outlet, panel, or electrical part",
            "A gas smell or a gas appliance",
            "A sealed refrigerant system or a pump repair",
            "A filter cap that will not open without force",
        ],
    )


def _electrical_trip_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Treat every wire as live until you test it dead at the exact point of work. Switch off the breaker, lock the panel, tag it, and verify with a tester.",
            "Only a qualified electrician should open a service panel, work on fixed wiring, or touch service entrance cables. Do not work alone in a panel.",
            "Do not reset a breaker repeatedly, bypass a protective device, or use a damaged cord or outlet.",
        ],
        [
            "Non-contact voltage tester and multimeter",
            "GFCI outlet tester",
            "Lockout/tagout kit",
            "Flashlight and insulated gloves",
        ],
        [
            (
                "Name the circuit and the load",
                "Write down which breaker, outlet, cord, or appliance is affected. Note whether the trip happens with everything unplugged.",
            ),
            (
                "De-energize and verify",
                "Turn off the breaker, lock and tag it, and test at the point of work. If you cannot prove it is dead, stop.",
            ),
            (
                "Unplug the loads and reset once",
                "Unplug every load on the circuit. Reset the breaker once with dry hands. If it trips with no load, stop and call an electrician.",
            ),
            (
                "Test the GFCI and one safe load",
                "Press the GFCI reset only with the load unplugged, then test it. Plug in one known-good lamp. A GFCI that will not reset or trips again needs an electrician.",
            ),
            (
                "Call for fixed wiring or a hot panel",
                "A hot panel, burning smell, scorched wire, shock, or a circuit that is still live after shutdown needs a qualified electrician.",
            ),
        ],
        [
            "Burning smell, smoke, scorch marks, or a hot panel",
            "A shock or exposed live wires",
            "Water near electrical parts",
            "A breaker that trips again after one reset",
        ],
    )


def _symptom_has(text: str, *terms: str) -> bool:
    lowered = text.casefold()
    return any(term in lowered for term in terms)


def _symptom_plan(kind: str, symptom: str) -> Any:
    if kind == "vehicle":
        if _symptom_has(symptom, "brake", "brakes", "grind", "squeal", "squeak", "pedal"):
            return _vehicle_brake_plan
        if _symptom_has(
            symptom,
            "overheat",
            "running hot",
            "gets hot",
            "coolant",
            "temperature",
            "steam",
        ):
            return _vehicle_overheat_plan
    if kind == "generator":
        if _symptom_has(
            symptom,
            "no power",
            "no output",
            "not generating",
            "won't power",
            "wont power",
            "breaker",
            "tripped",
        ):
            return _generator_output_plan
    if kind == "appliance":
        if _symptom_has(
            symptom,
            "not cooling",
            "no cooling",
            "won't cool",
            "wont cool",
            "too warm",
            "getting warm",
            "freezer is warm",
            "fridge is warm",
            "refrigerator is warm",
            "not cold",
            "no cold",
        ):
            return _appliance_cooling_plan
        if _symptom_has(
            symptom,
            "not draining",
            "won't drain",
            "wont drain",
            "standing water",
            "drain",
        ):
            return _appliance_drain_plan
        if _symptom_has(
            symptom,
            "leak",
            "drip",
            "puddle",
            "wet floor",
            "water on",
            "water under",
            "water leaking",
            "spraying water",
        ):
            return _appliance_leak_plan
    if kind == "electrical":
        if _symptom_has(
            symptom,
            "breaker",
            "trip",
            "fuse",
            "gfci",
            "outlet",
            "shock",
            "spark",
            "no power",
            "dead",
        ):
            return _electrical_trip_plan
    return None


PLAN_BUILDERS = {
    "vehicle": _vehicle_plan,
    "generator": _generator_plan,
    "electrical": _electrical_plan,
    "appliance": _appliance_plan,
    "other": _other_plan,
}


def format_equipment(item: Dict[str, Any]) -> str:
    details = [KIND_LABELS.get(item["kind"], item["kind"])]
    if item.get("year"):
        details.append(item["year"])
    if item.get("make"):
        details.append(item["make"])
    if item.get("model"):
        details.append("model " + item["model"])
    if item.get("vin"):
        details.append("VIN " + item["vin"])
    if item.get("serial"):
        details.append("serial " + item["serial"])
    lines = [f"{item['name']}  [{item['id']}]", "  " + " · ".join(details)]
    if item.get("manual"):
        lines.append("  manual: " + item["manual"])
    lines.append("  " + recheck_info(item)["note"])
    if item.get("notes"):
        lines.append("  notes: " + item["notes"])
    return "\n".join(lines)


def format_plan(plan: Dict[str, Any]) -> str:
    equipment = plan["equipment"]
    lines = [
        "",
        f"{equipment['name']} — {KIND_LABELS.get(equipment['kind'], equipment['kind'])}",
        f"Symptom: {plan['symptom']}",
    ]
    banner = plan.get("recall_banner") or {}
    if banner.get("title"):
        lines.extend(
            [
                "",
                "RECALL STATUS: " + str(banner["title"]),
                "  " + str(banner.get("note") or ""),
            ]
        )
    lines.extend(["", "STOP AND GET HELP IF:"])
    lines.extend("  - " + item for item in plan["stop"])
    lines.extend(["", "SAFETY FIRST:"])
    lines.extend("  - " + item for item in plan["safety"])
    lines.extend(["", "TOOLS:"])
    lines.extend("  - " + item for item in plan["tools"])
    lines.extend(["", "CHECKS:"])
    for index, step in enumerate(plan["steps"], 1):
        lines.append(f"  {index}. {step['title']}")
        lines.append("     " + step["detail"])
    if plan.get("manual"):
        lines.extend(["", "MANUAL: " + plan["manual"]])
    if plan.get("manual_note"):
        lines.extend(["", "MANUAL LOOKUP: " + plan["manual_note"]])
    if plan.get("references"):
        lines.extend(["", "OFFICIAL LOOKUPS:"])
        for item in plan["references"]:
            lines.append(f"  - {item['label']}: {item['url']}")
    lines.extend(["", plan.get("disclaimer", DISCLAIMER)])
    return "\n".join(lines)


class Mechanic:
    """Read and write the local equipment registry."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.path = self.root / REGISTRY_PATH
        self._lock = threading.Lock()

    def _read(self) -> Dict[str, Any]:
        if not self.path.is_file():
            return {"version": REGISTRY_VERSION, "equipment": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise MechanicError(f"could not read the equipment file: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("equipment"), list):
            raise MechanicError("the equipment file has an invalid shape")
        rows = [_record(row) for row in data["equipment"]]
        return {"version": REGISTRY_VERSION, "equipment": rows}

    def _write(self, data: Dict[str, Any]) -> None:
        ensure_private_dir(self.path.parent)
        payload = json.dumps(
            {"version": REGISTRY_VERSION, "equipment": data["equipment"]},
            indent=2,
            sort_keys=True,
        ) + "\n"
        descriptor, temporary = tempfile.mkstemp(
            prefix=".mechanic-", suffix=".json", dir=str(self.path.parent)
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.chmod(temporary, 0o600)
            except OSError:
                pass
            os.replace(temporary, self.path)
        finally:
            try:
                os.unlink(temporary)
            except OSError:
                pass

    def snapshot(self) -> Dict[str, Any]:
        data = self._read()
        equipment = [
            dict(item, recall=recall_info(item), recheck=recheck_info(item))
            for item in data["equipment"]
        ]
        return {
            "version": REGISTRY_VERSION,
            "count": len(equipment),
            "equipment": equipment,
            "kinds": [
                {"id": kind, "label": KIND_LABELS[kind]} for kind in KINDS
            ],
            "path": str(self.path),
        }

    def add(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        name = _clean(payload.get("name"), MAX_NAME)
        if not name:
            raise MechanicError("name is required")
        kind = _kind(payload.get("kind"))
        make = _clean(payload.get("make"), MAX_FIELD)
        model = _clean(payload.get("model"), MAX_FIELD)
        vin = _vin(payload.get("vin"))
        serial = _clean(payload.get("serial"), MAX_FIELD)
        year = _year(payload.get("year"))
        manual = _manual_url(payload.get("manual"))
        notes = _clean(payload.get("notes"), MAX_NOTES)

        with self._lock:
            data = self._read()
            if len(data["equipment"]) >= MAX_EQUIPMENT:
                raise MechanicError(
                    f"the equipment list is full (maximum {MAX_EQUIPMENT})"
                )
            if vin and any(item["vin"] == vin for item in data["equipment"]):
                raise MechanicError("that VIN is already saved")
            taken = {item["id"] for item in data["equipment"]}
            now = int(time.time())
            item = {
                "id": _id_for(name, taken),
                "name": name,
                "kind": kind,
                "make": make,
                "model": model,
                "vin": vin,
                "serial": serial,
                "year": year,
                "manual": manual,
                "notes": notes,
                "last_checked": "",
                "created": now,
                "updated": now,
            }
            data["equipment"].append(item)
            self._write(data)
            return item

    def find(self, ident: str) -> Dict[str, Any]:
        return _find_row(self._read()["equipment"], ident)

    def _mark_checked(self, ident: str, checked_on: str) -> Dict[str, Any]:
        with self._lock:
            data = self._read()
            target = _find_row(data["equipment"], ident)
            target["last_checked"] = checked_on
            self._write(data)
            return dict(target, recheck=recheck_info(target))

    def recall_preview(self, ident: str, message: str = "") -> Dict[str, Any]:
        """Return the offline recall card without touching the network."""

        equipment = self.find(ident)
        info = recall_info(equipment)
        return _offline_result(
            equipment,
            info,
            message or info["reason"] or "Online check not requested. No data was sent.",
            sent=False,
        )

    def check_recalls(
        self,
        ident: str,
        *,
        consent: bool,
        allow_network: bool = False,
    ) -> Dict[str, Any]:
        """Check one saved item against NHTSA or CPSC after clear consent.

        The default is offline.  A caller must pass both ``consent=True`` and
        ``allow_network=True``; no registry data is written and results are not
        stored.  Any service failure returns official links instead of a
        guessed result.
        """

        if consent is not True:
            raise MechanicError(
                "online recall checks need your one-time consent; no data was sent"
            )
        equipment = self.find(ident)
        info = recall_info(equipment)
        if not info["ready"]:
            return _offline_result(equipment, info, info["reason"], sent=False)
        if not allow_network:
            return _offline_result(
                equipment,
                info,
                "Online checks are off. No data was sent.",
                sent=False,
            )
        try:
            if equipment["kind"] == "vehicle":
                result = _vehicle_recalls(equipment)
            else:
                result = _cpsc_recalls(equipment)
        except RecallUnavailable as exc:
            return _offline_result(
                equipment,
                info,
                str(exc) or "the official recall service did not answer",
                sent=True,
            )
        checked_on = datetime.date.today().isoformat()
        equipment = self._mark_checked(equipment["id"], checked_on)
        result.update(
            {
                "equipment": equipment,
                "online": True,
                "sent": True,
                "last_checked": checked_on,
                "checked_at": datetime.datetime.now(datetime.timezone.utc)
                .replace(microsecond=0)
                .isoformat(),
                "links": info["links"],
                "consent": _consent_payload(info),
                "notice": RECALL_NOTICE,
            }
        )
        return result

    def remove(self, ident: str) -> Dict[str, Any]:
        with self._lock:
            data = self._read()
            target = _find_row(data["equipment"], ident)
            data["equipment"] = [
                item for item in data["equipment"] if item["id"] != target["id"]
            ]
            self._write(data)
            return target

    def diagnose(self, ident: str, symptom: Any = "") -> Dict[str, Any]:
        equipment = self.find(ident)
        text = _clean(symptom, MAX_SYMPTOM) or "general inspection"
        builder = _symptom_plan(equipment["kind"], text) or PLAN_BUILDERS[
            equipment["kind"]
        ]
        safety, tools, steps, stop = builder()
        return {
            "equipment": equipment,
            "symptom": text,
            "safety": safety,
            "tools": tools,
            "steps": [
                {"title": title, "detail": detail} for title, detail in steps
            ],
            "stop": stop,
            "manual": equipment.get("manual") or "",
            "manual_note": _manual_note(equipment),
            "recall": recall_info(equipment),
            "recall_banner": recall_banner(equipment),
            "references": _manual_sources(
                equipment["kind"], equipment.get("make")
            )
            + _recall_sources(equipment["kind"]),
            "disclaimer": DISCLAIMER,
        }
